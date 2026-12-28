"""網頁版計算入口：合法 JSON、跟桌面版同一套數字、打包清單自給自足。不連網。"""
import datetime as dt
import json
import subprocess
import sys
import zipfile

import numpy as np
import pytest

from alphascope import webapi
from alphascope.analysis import indicators as ind
from alphascope import glossary
from alphascope.analysis import paper, portfolio, tracking
from alphascope.backtest import strategies
from alphascope.backtest import invest
from alphascope.backtest.costs import CostModel
from alphascope.data import adjust
from alphascope.data.service import DataService
from alphascope.data.store import Store
from tools import export_web


def fake_raw(n=900):
    rng = np.random.default_rng(3)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.012, n)))
    days, d = [], dt.date(2022, 1, 3)
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += dt.timedelta(days=1)
    price = [{"date": day, "open": float(c), "max": float(c * 1.01), "min": float(c * 0.99), "close": float(c),
              "Trading_Volume": 1_000_000} for day, c in zip(days, close)]
    dividend = [{"date": days[i], "stock_or_cache_dividend": "息", "stock_and_cache_dividend": 1.5,
                 "before_price": float(close[i - 1]), "after_price": float(close[i - 1] - 1.5)}
                for i in (100, 360, 620)]
    split = [{"date": days[500], "before_price": 200.0, "after_price": 50.0}]
    return {"price": price, "dividend": dividend, "split": split}


def test_analyse_returns_strict_json():
    text = webapi.analyse("2330", json.dumps(fake_raw()))
    assert "NaN" not in text and "Infinity" not in text
    d = json.loads(text)
    assert d["bars"] == 900 and len(d["chart"]["c"]) == 900 and d["health"]
    assert set(d["analog"]) == {"5", "20", "60", "120"} and d["analog"]["20"]["verdict"]
    assert d["terms"]["per"]["short"] and d["dividends"] and d["splits"]
    assert d["valuation"] == {} and d["revenue"] == []          # 沒有基本面資料也不能壞


def test_every_web_term_exists():
    assert set(webapi.TERMS) == set(webapi._terms())


def test_same_prices_as_desktop(tmp_path):
    """同一批 FinMind 原始資料：桌面版（經資料庫）與網頁版調整出來的日 K 要一模一樣。"""
    raw = fake_raw()
    store = Store(tmp_path / "p.db")
    store.upsert_prices("2330.TW", adjust.parse_finmind_prices(raw["price"]))
    cash, factor = adjust.parse_dividend_result(raw["dividend"])
    store.replace_events("2330.TW", cash, factor + adjust.parse_split_price(raw["split"]))
    store.set_meta("src:2330.TW", "finmind")
    desktop = DataService(store).load_prices("2330.TW")
    web = webapi.prepare("2330", raw)
    assert np.allclose(desktop.close, web.close) and np.allclose(desktop.volume, web.volume)
    assert desktop.dividends == web.dividends and desktop.splits == web.splits


def test_calculate_matches_engine():
    raw = fake_raw()
    params = {"mode": "dca", "monthly": 5000, "day": 6, "future": 5, "hold": 1, "discount": 10}
    d = json.loads(webapi.calculate("2330", json.dumps(raw), json.dumps(params)))
    pd = webapi.prepare("2330", raw)
    sim = invest.simulate(pd, invest.InvestPlan(monthly=5000), CostModel(), "stock")
    mc = invest.monte_carlo(ind.total_return_index(pd.close, pd.dividend_array()), 5, 0, 5000)
    assert d["past"]["final"] == pytest.approx(sim["final"])
    assert d["future"]["p"]["50"] == pytest.approx(mc["p"][50])
    assert len(d["past"]["dates"]) <= webapi.SERIES_POINTS and d["past"]["dates"][-1] == sim["dates"][-1]
    assert d["stress"]["ok"] and d["stress"]["other"]


def test_calculate_rejects_empty_plan():
    with pytest.raises(ValueError):
        webapi.calculate("2330", json.dumps(fake_raw()), json.dumps({"mode": "dca", "monthly": 0}))


def test_bundle_is_self_contained(tmp_path):
    """瀏覽器裡只有打包清單內的檔案和 numpy：解壓到空資料夾、禁掉 sqlite3 / Qt / 網路模組後要能 import。"""
    zipfile.ZipFile(export_web.build_bundle(tmp_path)).extractall(tmp_path / "py")
    code = ("import sys; sys.path.insert(0, '.');"
            "[sys.modules.__setitem__(m, None) for m in ('sqlite3', 'PyQt6', 'urllib.request')];"
            "import alphascope.webapi as w; print(w.__file__)")
    res = subprocess.run([sys.executable, "-I", "-c", code], cwd=tmp_path / "py", capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert str(tmp_path) in res.stdout


def test_symbol_list_is_compact_and_guarded():
    rows = [{"id": f"{1000 + i}", "name": "x", "market": "twse", "industry": "y"} for i in range(600)]
    rows.append({"id": "IDX0001", "name": "x", "market": "index", "industry": ""})
    assert len(export_web.build_symbols(rows)) == 600
    with pytest.raises(ValueError):
        export_web.build_symbols(rows[:10])


def test_paper_run_goes_through_a_whole_round():
    raw = fake_raw()
    raws = json.dumps({"symbols": {"2330": raw}, "bench": raw["price"]})
    opened = json.loads(webapi.paper_run("", raws, json.dumps({"type": "reset", "cash": 500_000}), "{}"))
    assert opened["report"]["cash"] == 500_000 and opened["symbols"] == []
    placed = json.loads(webapi.paper_run(opened["state"], raws, json.dumps(
        {"type": "place", "symbol": "2330", "name": "台積電", "side": "buy", "shares": 10, "reason": "測試",
         "mood": "冷靜分析過"}), json.dumps({"discount": 6, "min_fee": 20, "slippage": 0.05})))
    assert placed["report"]["pending"] and placed["symbols"] == ["2330"] and "開盤價成交" in placed["note"]
    gone = json.loads(webapi.paper_run(placed["state"], raws, json.dumps({"type": "cancel", "id": 1}), "{}"))
    assert gone["report"]["pending"] == []
    with pytest.raises(ValueError, match="不能放空"):
        webapi.paper_run(gone["state"], raws, json.dumps(
            {"type": "place", "symbol": "2330", "side": "sell", "shares": 1, "reason": "x"}), "{}")


def test_portfolio_run_and_backup_format():
    raw = fake_raw()
    holdings = [{"symbol": "2330", "name": "台積電", "industry": "半導體", "shares": 1000, "cost": 100},
                {"symbol": "9999", "name": "x", "industry": "", "shares": 1, "cost": None}]
    d = json.loads(webapi.portfolio_run(json.dumps(holdings), json.dumps(
        {"symbols": {"2330": raw}, "bench": raw["price"]})))
    assert d["ok"] and d["failed"] == ["9999"] and d["warnings"] and "beta" in d
    text = portfolio.dump_holdings(holdings[:1])
    assert json.loads(webapi.check_holdings(text)) == [{"symbol": "2330", "shares": 1000, "cost": 100}]
    for bad in ("{}", '{"type":"alphascope-holdings","holdings":[{"symbol":"2330","shares":-1}]}'):
        with pytest.raises(ValueError):
            webapi.check_holdings(bad)


def test_tracking_log_and_export():
    scan = {"data_date": "2026-03-03", "complete": True,
            "lists": {"trend": [{"id": "2330", "name": "台積電", "market": "twse", "close": 100.0}]}}
    log = tracking.append_log([{"data_date": "2024-01-02", "list": "trend", "symbol": "1101", "name": "x",
                                "market": "twse", "price": 1}], scan)
    assert [r["symbol"] for r in log] == ["2330"]                       # 太舊的丟掉
    assert tracking.append_log(log, scan) == log                        # 同一天只記一次
    assert tracking.append_log(log, {**scan, "data_date": "2026-03-04", "complete": False}) == log
    days = [f"2026-03-{d:02d}" for d in range(2, 12)]
    hist = {"dates": days, "open": np.arange(100, 110.0), "close": np.arange(100, 110.0), "volume": np.ones(10)}
    out = export_web.build_tracking(log, fetch=lambda syms: {s: hist for s in syms})
    assert out["count"] == 1 and out["matured"] == 1 and out["summary"][0]["title"] == "趨勢偏強（舊版）"
    b, = out["batches"]
    assert b["days"] == 8 and len(b["items"][0]["path"]) == 8 and "lists" not in b["items"][0]
    assert out["last"] == "2026-03-11" and len(out["future"]) == tracking.MAX_DAYS and out["future"][0].startswith("約")
    assert export_web.build_tracking([])["count"] == 0


def test_lab_run_matches_shared_flow():
    meta = json.loads(webapi.lab_meta())
    assert [s["id"] for s in meta["strategies"]] == [s.id for s in strategies.STRATEGIES]
    raw = json.dumps(fake_raw())
    for sid in ("ma_cross", "bollinger", "buy_hold"):
        d = json.loads(webapi.lab_run("2330", raw, json.dumps({"strategy": sid, "start": "1990-01-01"})))
        assert len(d["dates"]) == len(d["equity"]) == len(d["bh_equity"]) == len(d["close"]) <= webapi.SERIES_POINTS
        assert d["summary"]["end_value"] == pytest.approx(d["equity"][-1])
        assert all(0 <= m["i"] < len(d["dates"]) for m in d["markers"]) and d["warnings"]
    assert d["sens"] is None and d["random"] == {"ok": False}
    with pytest.raises(ValueError, match="短天期"):
        webapi.lab_run("2330", raw, json.dumps({"strategy": "ma_cross", "params": {"fast": 100, "slow": 50}}))


def test_full_backup_works_everywhere():
    state = paper.dump(paper.new_account(500_000, "2026-09-01T08:00"))
    text = json.dumps({"type": "alphascope-backup", "holdings": [{"symbol": "2330", "shares": 1, "cost": None}],
                       "paper": state, "settings": {"discount": 2.8, "scale": 125, "token": "x",
                                                    "min_fee": 99999}})
    d = json.loads(webapi.check_backup(text))
    assert d["settings"] == {"discount": 2.8, "scale": 125}      # token 與超出範圍的值丟掉
    assert paper.load(d["paper"])["cash0"] == 500_000 and d["holdings"][0]["symbol"] == "2330"
    assert portfolio.load_holdings(text) == d["holdings"] and paper.load(text)["cash0"] == 500_000   # 桌面版匯入
    for bad in ("{}", "[]", '{"type":"alphascope-backup","holdings":[{"symbol":"2330"}]}'):
        with pytest.raises(ValueError):
            webapi.check_backup(bad)


def test_glossary_export_has_every_term():
    g = export_web.build_glossary()
    assert len(g["terms"]) == len(glossary.TERMS) and {t["cat"] for t in g["terms"]} <= set(g["cats"])
    json.dumps(g, allow_nan=False)
