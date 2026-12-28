"""營收加速：計算、快取、標記與分組追蹤。不連網。"""
import json
import sqlite3

import numpy as np
import pytest

from alphascope.analysis import screener, tracking
from alphascope.data import revenue
from alphascope.data.userdata import UserData


def test_amounts_are_read_from_the_same_page_as_growth():
    page = ("<tr><td>1101</td><td>甲</td><td>1,200</td><td>900</td><td>1,000</td><td>33.3</td><td>20.00</td></tr>"
            "<tr><td>1102</td><td>乙</td><td>5</td><td>5</td><td>不適用</td><td>0</td><td>不適用</td></tr>"
            "<tr><td>合計</td><td></td><td>1</td><td>1</td><td>1</td><td>1</td><td>1</td></tr>")
    assert revenue.parse(page) == {"1101": 20.0} and revenue.parse_amounts(page) == {"1101": [1200.0, 1000.0]}


def test_growth_sums_months_and_needs_all_twelve():
    months = [{"A": [110, 100], "B": [110, 100], "C": [1, 0]} for _ in range(9)] + [{"A": [150, 100], "C": [1, 0]} for _ in range(3)]
    g = revenue.growth(months)
    assert set(g) == {"A"}                                    # B 缺三個月、C 去年沒營收
    assert g["A"] == pytest.approx((0.5, (9 * 110 + 450) / 1200 - 1))
    with pytest.raises(ValueError):
        revenue.growth(months[1:])


def test_past_months_are_stored_once_but_the_latest_is_always_refetched(tmp_path):
    calls = []

    def fetch(y, m):
        calls.append((y, m))
        return {"A": [m, 1]}

    revenue.recent_growth("2026-12-24", tmp_path, fetch=fetch)
    assert calls[0] == (2026, 11) and calls[-1] == (2025, 12) and len(calls) == 12
    assert len(list(tmp_path.iterdir())) == 11 and not (tmp_path / "2026-11.json").exists()
    old = tmp_path / "2026-10.json"
    old.write_text(json.dumps({"A": [99, 1]}), encoding="utf-8")
    calls.clear()
    revenue.recent_growth("2026-12-28", tmp_path, fetch=fetch)
    assert calls == [(2026, 11)] and json.loads(old.read_text(encoding="utf-8")) == {"A": [99, 1]}      # 不覆寫
    calls.clear()
    revenue.recent_growth("2027-01-12", tmp_path, fetch=fetch)                       # 換新的一期，上一期才存
    assert calls == [(2026, 12), (2026, 11)] and (tmp_path / "2026-11.json").exists()


def test_mark_never_changes_lists_or_ranking():
    close = 100 * np.cumprod(np.tile([1.012, 0.996], 100))
    hist = {s: (close, np.full(200, 1e6 * k)) for k, s in enumerate(("1101", "1102", "1103"), 2)}
    stocks = [{"id": s, "name": s, "market": "twse"} for s in hist]
    yoy = {"1101": 5.0, "1102": 9.0, "1103": 7.0}
    plain = screener.screen(stocks, hist, {}, {}, {}, revenue=yoy)
    marked = screener.screen(stocks, hist, {}, {}, {}, revenue=yoy, growth={"1101": (0.3, 0.1), "1102": (0.1, 0.1)})
    drop = lambda lists: {k: [{n: v for n, v in p.items() if n not in ("accel", "accel_text")} for p in rows] for k, rows in lists.items()}
    assert drop(plain) == drop(marked) and all(p["accel"] is None for p in plain["top"])
    got = {p["id"]: p for p in marked["top"]}
    assert {s: p["accel"] for s, p in got.items()} == {"1101": True, "1102": False, "1103": False}     # 相等不算、沒資料不算
    assert "+30.0%" in got["1101"]["accel_text"] and "無法判斷" in got["1103"]["accel_text"]
    assert screener.ACCEL_NOTE in screener.method_steps(1800, 150) and "沒有贏過直接買 0050" in screener.ACCEL_NOTE


def test_tracking_splits_by_mark_and_counts_each_stock_once():
    base = {"data_date": "2026-12-28", "r20": None, "r60": None, "x20": None, "x60": None}
    row = lambda sid, key, accel, r: {**base, "symbol": sid, "list": key, "accel": accel, "r5": r, "x5": r - 0.01}
    rows = [row("A", "top", True, 0.05), row("A", "trend", True, 0.05), row("B", "trend", False, -0.02),
            row("C", "trend_v1", True, 0.9), {**row("D", "trend", None, 0.9), "data_date": "2026-12-24"}]
    s = {x["list"]: x for x in tracking.summarize(rows)}
    assert s["accel_on"]["n"] == 1 and s["accel_on"]["mean"] == pytest.approx(0.05)
    assert s["accel_off"]["n"] == 1 and s["trend"]["n"] == 3
    assert [x["list"] for x in tracking.summarize(rows)][-2:] == ["accel_on", "accel_off"]
    assert all(k in screener.TITLES for k in s)
    old = [{k: v for k, v in r.items() if k != "accel"} for r in rows]                 # 舊紀錄沒有這一欄
    assert not {x["list"] for x in tracking.summarize(old)} & {"accel_on", "accel_off"}


def test_mark_is_recorded_on_both_sides(tmp_path):
    pick = {"name": "甲", "market": "twse", "close": 10.0, "reasons": []}
    scan = {"complete": True, "data_date": "2026-12-28", "rules": {},
            "lists": {"trend": [{**pick, "id": "1101", "accel": True}, {**pick, "id": "1102", "accel": False}, {**pick, "id": "1103"}]}}
    want = {"1101": True, "1102": False, "1103": None}
    assert {r["symbol"]: r["accel"] for r in tracking.append_log([], scan)} == want
    db = tmp_path / "userdata.db"
    with sqlite3.connect(db) as c:                            # v0.10.0 以前的資料庫沒有這一欄
        c.execute("CREATE TABLE picks (data_date TEXT, list TEXT, symbol TEXT, name TEXT, market TEXT, price REAL, "
                  "reasons TEXT, rules TEXT NOT NULL DEFAULT 'v1', PRIMARY KEY (data_date, list, symbol))")
        c.execute("INSERT INTO picks VALUES ('2026-12-24','trend','1101','a','twse',9.0,'[]','v4')")
    c.close()
    ud = UserData(db)
    ud.record_scan(scan)
    rows = ud.picks()
    assert {r["symbol"]: r["accel"] for r in rows if r["data_date"] == "2026-12-28"} == want
    assert [r["accel"] for r in rows if r["data_date"] == "2026-12-24"] == [None]
