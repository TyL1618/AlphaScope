"""歷史回算：交易算法、不偷看未來、顯示內容。不連網。"""
import datetime as dt

import numpy as np
import pytest

from alphascope.analysis import replay, screener
from alphascope.analysis.tracking import ROUND_TRIP_COST


def hist(close, volume=None, start=dt.date(2023, 1, 2)):
    c = np.asarray(close, float)
    days, d = [], start
    while len(days) < len(c):
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += dt.timedelta(days=1)
    return {"dates": days, "open": c.copy(), "close": c, "volume": np.asarray(volume if volume is not None else np.full(len(c), 1e6), float)}


def test_trade_buys_next_open_and_charges_cost():
    h = hist([100, 101, 102, 103, 104, 105])
    r, sold, stopped = replay.trade(h, 0, 3)
    assert r == pytest.approx(103 / 101 - 1 - ROUND_TRIP_COST) and sold == h["dates"][3] and not stopped
    assert replay.trade(h, 3, 3) is None                       # 還沒到期


def test_stop_exits_next_open_after_close_breaks_level():
    h = hist([100, 100, 95, 92, 99, 110])
    r, sold, stopped = replay.trade(h, 0, 5, stop=96)
    assert stopped and sold == h["dates"][3] and r == pytest.approx(92 / 100 - 1 - ROUND_TRIP_COST)


def test_unadjusted_split_is_thrown_out():
    assert replay.trade(hist([100, 100, 25, 26]), 0, 3) is None


def test_no_lookahead():
    """後面的價格改掉，之前的上榜紀錄一筆都不能變。"""
    rng = np.random.default_rng(5)
    make = lambda: 100 * np.exp(np.cumsum(rng.normal(0.001, 0.015, 400)))
    a = {f"{i}": hist(make(), rng.integers(1, 6, 400) * 1e6) for i in range(1000, 1012)}
    days = a["1000"]["dates"][150:300]
    periods = [(a["1000"]["dates"][100], list(a))]
    events, pool = replay.signals(periods, a, days)
    b = {k: {**v, "close": v["close"].copy(), "volume": v["volume"].copy()} for k, v in a.items()}
    for v in b.values():
        v["close"][300:] *= 3
        v["volume"][300:] *= 9
    assert events and replay.signals(periods, b, days) == (events, pool)


def test_universe_only_applies_after_its_date():
    h = {"1000": hist(np.linspace(100, 200, 300))}
    days = h["1000"]["dates"]
    _events, pool = replay.signals([(days[200], ["1000"])], h, days[150:260])
    assert pool and min(i for _s, i in pool) == 201


def test_bundled_history_is_complete():
    history = replay.load_history()
    assert history, "先跑 python tools/backtest_picks.py"
    for key in screener.LISTS:
        s = replay.summary(history, key)
        assert [r[0] for r in s["rows"]] == ["5 天", "20 天", "60 天"] and s["verdict"] and len(s["stops"]) == 2
        assert all(len(r) == len(s["columns"]) for r in s["rows"])
    assert replay.headline(history).startswith("要抱多久")


def test_missing_history_is_not_invented(tmp_path):
    assert replay.load_history(tmp_path / "none.json") is None
    assert replay.summary(None, "trend") is None
    assert "沒有歷史回算資料" in replay.headline(None)


def test_every_list_has_a_plan():
    f = {"close": 110.0, "ma60": 100.0, "ma120": 90.0, "prior_high60": 108.0}
    for key in screener.LISTS:
        p = screener.plan(key, f)
        assert p["watch"] and p["exit_price"] < f["close"] and "收盤跌破" in p["exit"]


def test_experiment_helpers_do_not_peek_ahead():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import experiment_rules as ex
    from alphascope.data import revenue as ex_rev

    assert ex.filters  # 匯入得起來
    ex = ex_rev
    assert ex.usable_from(2024, 1) == "2024-02-12" and ex.usable_from(2024, 12) == "2025-01-12"
    html = "<tr><td>2330</td><td>x</td><td>1</td><td>1</td><td>1</td><td>2.0</td><td>-7.86</td></tr><tr><td>合計</td></tr>"
    assert ex.parse(html) == {"2330": -7.86}


def test_tracking_log_records_rule_version(tmp_path):
    import sqlite3

    from alphascope.analysis import screener, tracking
    from alphascope.data.userdata import UserData

    scan = {"complete": True, "data_date": "2026-12-22",
            "lists": {"trend": [{"id": "1101", "name": "a", "market": "twse", "close": 10.0, "reasons": []}]}}
    old = {"data_date": "2026-12-21", "list": "trend", "symbol": "1102", "name": "b", "market": "twse", "price": 9.0}
    assert [r["rules"] for r in tracking.append_log([old], scan)] == ["v1", "v1"]
    db = tmp_path / "userdata.db"
    with sqlite3.connect(db) as c:                       # 舊版資料庫沒有版本欄位
        c.execute("CREATE TABLE picks (data_date TEXT, list TEXT, symbol TEXT, name TEXT, market TEXT, price REAL, "
                  "reasons TEXT, PRIMARY KEY (data_date, list, symbol))")
        c.execute("INSERT INTO picks VALUES ('2026-12-01','trend','1102','b','twse',9.0,'[]')")
    c.close()
    ud = UserData(db)
    assert ud.record_scan(scan) == 1
    assert [r["rules"] for r in ud.picks()] == ["v1", "v1"]


def test_latest_revenue_month_waits_until_published():
    from alphascope.data import revenue

    seen = lambda y, m: {}
    assert revenue.latest("2026-12-22", seen)[0] == "2026/11" and revenue.latest("2026-12-11", seen)[0] == "2026/10"
    assert revenue.latest("2027-01-05", seen)[0] == "2026/11"
    yoy = revenue.as_of([("2024-02-12", {"1101": 5.0}), ("2024-03-12", {"1101": -2.0})])
    assert yoy("1101", "2024-02-11") is None and yoy("1101", "2024-03-01") == 5.0 and yoy("1101", "2024-03-12") == -2.0


def test_trend_needs_revenue_growth_and_old_rule_is_kept_aside():
    from alphascope.analysis import screener, tracking

    assert screener.allowed("trend", 0.1) and not screener.allowed("trend", -1) and not screener.allowed("trend", None)
    assert screener.allowed("breakout", None)
    close = 100 * np.cumprod(np.tile([1.012, 0.996], 100))       # 穩定往上、RSI 不過熱
    hist = {s: (close, np.full(200, 1e6)) for s in ("1101", "1102")}
    stocks = [{"id": s, "name": s, "market": "twse"} for s in hist]
    lists = screener.screen(stocks, hist, {}, {}, {}, revenue={"1101": 12.0, "1102": -3.0})
    assert [p["id"] for p in lists["trend"]] == ["1101"] and len(lists[screener.OLD_TREND]) == 2
    assert any("月營收" in r for r in lists["trend"][0]["reasons"])
    plain = screener.screen(stocks, hist, {}, {}, {})             # 抓不到營收：照舊規則、沒有對照組
    assert len(plain["trend"]) == 2 and screener.OLD_TREND not in plain

    scan = {"complete": True, "data_date": "2026-12-23", "lists": lists, "rules": screener.RULES}
    log = tracking.append_log([], scan)
    assert {(r["list"], r["rules"]) for r in log} == {("trend", "v4"), ("top", "v2"), ("trend_v1", "v1")}
    old = {"data_date": "2026-12-22", "list": "trend", "symbol": "1101", "market": "twse", "rules": "v1"}
    assert {r["list"] for r in tracking.evaluate(log + [old], {}, None)} == {"trend", "top", "trend_v1"}
    assert tracking.evaluate([old], {}, None)[0]["list"] == "trend_v1"
    assert all(k in screener.TITLES for k in lists)


def test_revenue_months_are_fetched_once(tmp_path):
    import datetime as dt

    from alphascope.data import revenue

    calls = []
    fetch = lambda y, m: calls.append((y, m)) or {"1101": float(m)}
    for _ in range(2):
        out = revenue.series(dt.date(2024, 1, 1), dt.date(2024, 4, 20), cache=tmp_path, fetch=fetch)
    assert calls == [(2024, 1), (2024, 2), (2024, 3)] and [d for d, _ in out] == ["2024-02-12", "2024-03-12", "2024-04-12"]


def test_full_scan_applies_revenue_and_survives_its_failure(monkeypatch):
    from alphascope import daily
    from alphascope.data import exchange, revenue
    from alphascope.data.net import NetError

    close = 100 * np.cumprod(np.tile([1.012, 0.996], 100))
    days = [str(d) for d in np.arange(np.datetime64("2026-06-05"), np.datetime64("2026-12-22"))][-200:]
    hist = {"dates": days, "open": close, "close": close, "volume": np.full(200, 1e6)}
    rows = [{"id": s, "name": s, "market": "twse", "close": 100.0, "value": 2e8} for s in ("1101", "1102")]
    monkeypatch.setattr(exchange, "market_snapshot", lambda: rows)
    monkeypatch.setattr(exchange, "trading_warnings", lambda today: ({}, []))
    from alphascope.data import earnings
    monkeypatch.setattr(earnings, "latest", lambda day, splits=None: ("2026Q3", {"1101": (2.0, 0.5), "1102": (-1.0, -2.0)}))
    monkeypatch.setattr(daily, "fetch_histories", lambda syms: {s: hist for s in syms})
    for name in ("institutional_twse", "institutional_tpex", "valuations"):
        monkeypatch.setattr(exchange, name, lambda *a: {})
    monkeypatch.setattr(exchange, "holidays", lambda: [{"date": "2026-12-22", "name": "休市"}])

    monkeypatch.setattr(revenue, "latest", lambda day: ("2026/11", {"1101": 8.0, "1102": -8.0}))
    monkeypatch.setattr(revenue, "recent_growth", lambda day, cache, progress: {"1101": (0.3, 0.2)})
    seen = lambda s, key, day="2026-12-18": {"data_date": day, "symbol": s, "list": key}
    scan = daily.run_scan(log=[seen("1101", "breakout"), seen("1102", "trend_v1"), seen("1102", "trend", "2026-12-17")])
    assert scan["next_open"] == "12/23" and scan["data_date"] == "2026-12-21"              # 12-22 休市
    assert all(scan["lists"][k][0]["again"].startswith("前次 12/18 也上榜：12/19 開盤 ") for k in ("trend", "top"))
    assert ["again" in r for r in scan["lists"]["trend_v1"] if r["id"] == "1102"] == [False]      # 前次只在對照組：不算上榜
    assert scan["lists"]["trend"][0]["accel"] is True and scan["lists"]["top"][0]["accel"] is True
    assert {r["id"]: (r["accel"], r["rev3"]) for r in scan["pool"]} == {"1101": (True, 0.3), "1102": (False, None)}
    assert scan["rules"]["trend"] == "v4" and scan["revenue_month"] == "2026/11"
    assert [p["id"] for p in scan["lists"]["trend"]] == ["1101"] and len(scan["lists"]["trend_v1"]) == 2
    assert not daily.needs_rescan(scan, daily.dt.datetime.fromisoformat(scan["scanned_at"]))

    def broken(day):
        raise NetError("連線失敗")

    monkeypatch.setattr(revenue, "recent_growth", lambda day, cache, progress: broken(day))
    marked = scan
    scan = daily.run_scan()                                                # 只有加速抓不到：名單照常、不標
    assert [p["id"] for p in scan["lists"]["trend"]] == ["1101"] and scan["lists"]["trend"][0]["accel"] is None
    assert [p["id"] for p in scan["lists"]["top"]] == [p["id"] for p in marked["lists"]["top"]]
    assert any(e.startswith("營收加速：") for e in scan["errors"])
    monkeypatch.setattr(revenue, "latest", broken)
    scan = daily.run_scan()
    assert scan["rules"]["trend"] == "v1" and len(scan["lists"]["trend"]) == 2 and "trend_v1" not in scan["lists"]
    assert "連線失敗" in scan["errors"]
    assert daily.needs_rescan({**scan, "lists": {}})                       # 沒有排行的舊結果要重掃


def test_institutional_experiment_helpers():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import experiment_inst as ei

    row = ["6488", "x", "0", "0", "575,221", "0", "0", "0", "0", "0", "575,221", "0", "323,000", "-323,000", "0"]
    assert ei.parse_tpex_hist({"tables": [{"data": [row]}]}) == {"6488": (575221.0, -323000.0)}
    day = lambda tw, tp: {"twse": {"1101": [tw, 0]}, "tpex": {"6488": [tp, 0]}}
    buy = ei.buying({"2026-01-02": day(900, 50), "2026-01-05": day(-100, -5)})
    assert buy("1101", "2026-01-05") and not buy("6488", "2026-01-05")      # 上市看 5 日合計、上櫃只看當天
    assert not buy("9999", "2026-01-05") and not buy("1101", "2025-12-31")


def test_factor_parsers_do_not_peek_ahead():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import experiment_rank as er
    import fetch_factors as ff

    html = "<tr><td>2330</td><td>a</td><td>1</td><td>2</td><td>3</td><td>8.70</td></tr><tr><td>1101</td><td>b</td></tr>"
    assert ff.parse_eps(html) == {"2330": 8.7}
    row = ["2330", "x", "1", "2", "3", "29,269", "29,198"]
    assert ff.rows_margin_twse({"stat": "OK", "tables": [{"data": [row]}]}) == {"2330": 29198.0}
    at = er.eps_growth([("2023-05-16", 2023, 1, {"1101": 1.0}), ("2024-05-16", 2024, 1, {"1101": 1.5})])
    assert at("1101", "2024-05-15") == (1.0, None) and at("1101", "2024-05-16") == (1.5, 0.5)
    chg = er.margin_change({"d1": {"1101": 1000}, "d2": {"1101": 1200}}, days=1)
    assert abs(chg("1101", "d2") - 0.2) < 1e-9 and chg("1101", "d1") is None


def test_dangerous_and_illiquid_stocks_are_left_out():
    from alphascope.analysis import screener
    from alphascope.data import exchange

    punish = [{"Code": "1101", "DispositionPeriod": "115/12/21～115/12/28"},
              {"SecuritiesCompanyCode": "4198", "DispositionPeriod": "1151201~1151208"},
              {"Code": "059664", "DispositionPeriod": "115/12/21～115/12/28"}]
    assert list(exchange.parse_disposition(punish, "2026-12-23")) == ["1101"]
    assert list(exchange.parse_altered([{"Code": "1213"}, {"SecuritiesCompanyCode": "2067"}])) == ["1213", "2067"]
    close = 100 * np.cumprod(np.tile([1.012, 0.996], 100))
    stocks = [{"id": s, "name": s, "market": "twse"} for s in ("1101", "1102")]
    spike = np.full(200, 1e4)
    spike[-1] = 5e6                                              # 只有今天爆量
    out = screener.screen(stocks, {"1101": (close, np.full(200, 1e6)), "1102": (close, spike / 10)}, {}, {}, {})
    assert [p["id"] for p in out["trend"]] == ["1101"]


def test_position_size_and_exit_warnings():
    from alphascope.analysis import portfolio
    from alphascope.backtest.costs import CostModel
    from alphascope.data.prices import PriceData

    cm = CostModel()
    p = cm.position(10_000, 100, 90)
    assert p["shares"] == 99 and p["cost"] <= 10_000 and 990 < p["loss"] < 1100
    assert cm.position(50, 100)["shares"] == 0 and cm.position(10_000, 100, 120)["loss"] is None

    n = 100
    close = np.concatenate([np.full(70, 100.0), np.linspace(99, 80, 30)])
    dates = [str(d) for d in np.arange(np.datetime64("2026-01-01"), np.datetime64("2026-01-01") + n)]
    pd = PriceData("1101", dates, close, close, close, close, np.full(n, 1e6))
    a = portfolio.analyse([{"symbol": "1101", "name": "甲", "shares": 100, "cost": 100, "pd": pd}])
    titles = [w["title"] for w in portfolio.warnings(a)]
    assert "跌破季線" in titles and "虧損超過 10%" in titles


def test_composite_ranking_and_earnings_dates():
    from alphascope.analysis import screener
    from alphascope.data import earnings

    rows = {"穩": {"vol": 0.2, "value": 9e9, "yoy": 30.0, "eps_ratio": 0.02},
            "中": {"vol": 0.4, "value": 5e9, "yoy": 10.0, "eps_ratio": 0.0},
            "差": {"vol": 0.9, "value": 1e8, "yoy": None, "eps_ratio": None}}
    score = screener.composite(rows)
    assert score["穩"] == 1.0 and score["穩"] > score["中"] > score["差"] == 0.0
    assert screener.composite({"x": rows["差"]}) == {"x": 1.0}
    assert earnings.latest_season("2026-11-14") == (2026, 2) and earnings.latest_season("2026-11-15") == (2026, 3)
    assert earnings.latest_season("2027-03-31") == (2026, 3) and earnings.latest_season("2027-04-01") == (2026, 4)


def test_profit_ladder_with_and_without_costs():
    from alphascope.backtest.costs import LADDER, CostModel

    cm = CostModel()
    gross = cm.ladder(10_000, 100, with_costs=False)
    net = cm.ladder(10_000, 100)
    shares = cm.max_shares(10_000, 100)
    assert [r["change"] for r in gross] == list(LADDER)
    assert gross[2]["profit"] == pytest.approx(shares * 10)            # +10%：只算價差
    assert all(n["profit"] < g["profit"] for n, g in zip(net, gross))  # 扣成本一定比較少
    assert cm.ladder(50, 100) == []


def test_web_position_matches_python():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    from alphascope.backtest.costs import CostModel

    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    src = (Path(__file__).resolve().parent.parent / "web" / "app.js").read_text(encoding="utf-8")
    code = src[src.index("function position("):src.index("const getBudget")]
    cases = [(10000, 100, 90, True), (10000, 23.45, 20.1, True), (500000, 612, 540, True), (50, 100, 90, True),
             (10000, 23.45, 20.1, False)]
    script = ("const getSettings = () => ({discount: 10, min_fee: 20, odd_min_fee: 1, slippage: 0.05});" + code +
              f"console.log(JSON.stringify({json.dumps(cases)}.map((c) => [position(...c), ladder(c[0], c[1], c[3])])));")
    web = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    for (budget, price, exit_price, with_costs), (got, steps) in zip(cases, web):
        want = CostModel().position(budget, price, exit_price, with_costs=with_costs)
        ladder = CostModel().ladder(budget, price, with_costs=with_costs)
        assert [s["profit"] for s in steps] == pytest.approx([s["profit"] for s in ladder])
        assert got["shares"] == want["shares"] and got["cost"] == pytest.approx(want["cost"])
        assert got["loss"] == (None if want["loss"] is None else pytest.approx(want["loss"]))


def test_eps_is_restated_to_the_current_share_basis():
    from alphascope.data import earnings

    # 2026Q3（11/15 公告）比 2025Q3；中間 2026-09-02 一股拆三股 -> 去年的 9 元等於現在的 3 元
    split = [("2026-09-02", 3.0)]
    assert earnings.restate(4.0, 9.0, split, 2026, 3) == pytest.approx((4.0, 1.0))
    assert earnings.restate(4.0, 9.0, [], 2026, 3) == pytest.approx((4.0, -5.0))
    # 分割發生在本期公告之後：兩期都要換算
    assert earnings.restate(12.0, 9.0, [("2026-12-01", 3.0)], 2026, 3) == pytest.approx((4.0, 1.0))
    # 去年公告之前的分割跟這次比較無關
    assert earnings.restate(4.0, 3.0, [("2025-08-01", 2.0)], 2026, 3) == pytest.approx((4.0, 1.0))
    assert earnings.restate(6.0, None, split + [("2026-12-01", 2.0)], 2026, 3) == (3.0, None)


def test_one_year_history_still_carries_older_splits(monkeypatch):
    from alphascope import daily
    from alphascope.data import sources

    asked = []
    rows = [((dt.date(2024, 12, 24) + dt.timedelta(days=n)).isoformat(), 1.0, 1.0, 1.0, 1.0, 1.0) for n in range(731)]
    monkeypatch.setattr(sources, "yahoo_chart",
                        lambda sym, range_=None: asked.append(range_) or {"rows": rows, "splits": [("2025-11-20", 2.0)]})
    h = daily.yahoo_history("1101.TW")
    assert asked == ["2y"] and h["dates"][-1] == rows[-1][0] and h["dates"][0] == "2025-12-24"
    assert h["splits"] == [("2025-11-20", 2.0)] and len(h["close"]) == len(h["dates"])


def test_tracking_cost_matches_backtest_cost_model():
    from alphascope.backtest.costs import CostModel

    assert ROUND_TRIP_COST == CostModel().round_trip_rate("stock") == pytest.approx(0.00685)


def test_ranking_is_labelled_as_unverified():
    from alphascope.analysis import digest

    assert "未通過" in screener.TOP_WARNING
    pick = {"id": "1101", "name": "台泥", "close": 30.0, "chg_pct": 0.01}
    text = digest.compose({"data_date": "2026-12-24", "lists": {"top": [pick]}})
    assert screener.TOP_WARNING in text
