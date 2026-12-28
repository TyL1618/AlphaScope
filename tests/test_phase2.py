"""第 2 階段：全市場資料解析、篩選規則、績效追蹤、事件日曆、持股體檢。不連網。"""
import datetime as dt

import numpy as np
import pytest

from alphascope import daily
from alphascope.analysis import events, portfolio, screener, tracking
from alphascope.data import exchange
from alphascope.data.net import ssl_context
from alphascope.data.store import PriceData
from alphascope.data.userdata import UserData

TPE = dt.timezone(dt.timedelta(hours=8))


def test_roc_date_and_numbers():
    assert exchange.roc_date("1151221") == "2026-12-21"
    assert exchange.roc_date("115/12/21") == "2026-12-21"
    assert exchange.roc_date("") == ""
    assert exchange.num("1,444,020") == 1444020
    assert exchange.num("--") is None


def test_parse_day_keeps_only_common_stocks():
    rows = [{"Code": c, "Name": "x", "ClosingPrice": "50", "TradeValue": "2e8", "Date": "1151221"}
            for c in ("2330", "0050", "00878", "2881A", "030001")]
    assert [r["id"] for r in exchange.parse_day(rows, "twse")] == ["2330"]


def test_parse_t86_and_tpex_insti():
    payload = {"stat": "OK", "fields": ["證券代號", "外陸資買賣超股數(不含外資自營商)", "投信買賣超股數"],
               "data": [["2330", "1,000", "-2,000"]]}
    assert exchange.parse_t86(payload) == {"2330": (1000, -2000)}
    assert exchange.parse_t86({"stat": "很抱歉，沒有符合條件的資料!"}) == {}
    rows = [{"SecuritiesCompanyCode": "6488",
             "ForeignInvestorsInclude MainlandAreaInvestors-Difference": "300",
             "SecuritiesInvestmentTrustCompanies-Difference": "5"}]
    assert exchange.parse_tpex_insti(rows) == {"6488": (300, 5)}


def test_only_exchange_hosts_relax_strict_x509():
    import ssl
    strict = ssl.create_default_context().verify_flags & ssl.VERIFY_X509_STRICT
    relaxed = ssl_context("openapi.twse.com.tw")
    assert not relaxed.verify_flags & ssl.VERIFY_X509_STRICT
    assert relaxed.check_hostname and relaxed.verify_mode == ssl.CERT_REQUIRED      # 仍然驗證憑證
    assert ssl_context("api.finmindtrade.com").verify_flags & ssl.VERIFY_X509_STRICT == strict
    assert ssl_context("eviltwse.com.tw").verify_flags & ssl.VERIFY_X509_STRICT == strict


def _series(n=250, drift=0.003, seed=1):
    r = np.random.default_rng(seed).normal(drift, 0.008, n)
    return 100 * np.cumprod(1 + r), np.full(n, 1e6)


def test_features_reject_short_or_broken_data():
    c, v = _series()
    assert screener.features(c[:100], v[:100]) is None
    broken = c.copy()
    broken[-10:] *= 0.5                     # 像是沒調整的分割
    assert screener.features(broken, v) is None
    assert screener.features(c, v) is not None


def test_breakout_needs_new_high_and_volume():
    c, v = _series()
    c[-1] = c[-61:-1].max() * 1.02
    c[-1] = min(c[-1], c[-2] * 1.099)
    v[-1] = 3e6
    f = screener.features(c, v)
    assert f["new_high60"] and "breakout" in screener.match(f)
    v[-1] = 1e6
    assert "breakout" not in screener.match(screener.features(c, v))


def test_universe_filters_illiquid():
    snap = [{"id": "1", "value": 5e7, "close": 100}, {"id": "2", "value": 5e8, "close": 5},
            {"id": "3", "value": 2e8, "close": 50}, {"id": "4", "value": 9e8, "close": 50}]
    assert [s["id"] for s in daily.pick_universe(snap, 10)] == ["4", "3"]


def test_session_and_rescan_rules():
    mon = lambda h, m=0: dt.datetime(2026, 12, 21, h, m, tzinfo=TPE)
    assert [daily.session_name(mon(h)) for h in (8, 10, 15)] == ["盤前", "盤中", "盤後"]
    assert not daily.is_complete("2026-12-21", mon(10))
    assert daily.is_complete("2026-12-21", mon(15))
    assert daily.is_complete("2026-12-18", mon(8))
    scan = {"scanned_at": mon(8).isoformat(), "session": "盤前", "complete": True, "rules": {}, "lists": {"top": []}}
    assert not daily.needs_rescan(scan, mon(8, 50))
    assert daily.needs_rescan(scan, mon(9, 30))                     # 換場次
    scan = {"scanned_at": mon(10).isoformat(), "session": "盤中", "complete": False, "rules": {}, "lists": {"top": []}}
    assert not daily.needs_rescan(scan, mon(10, 20)) and daily.needs_rescan(scan, mon(10, 40))
    sat = dt.datetime(2026, 12, 26, 10, tzinfo=TPE)
    assert not daily.needs_rescan(scan, sat) and daily.needs_rescan(None, sat)


def _hist(n=80):
    dates = [str(np.datetime64("2026-01-01") + i) for i in range(n)]
    price = np.arange(100.0, 100.0 + n)
    return {"dates": dates, "open": price, "close": price + 0.5}


def test_tracking_enters_next_open_and_waits_for_maturity():
    h = _hist()
    pick_day = h["dates"][10]
    # 進場 = 第 11 根開盤 111，持有 5 天 = 第 15 根收盤 115.5
    assert abs(tracking.outcome(pick_day, h, 5) - (115.5 / 111 - 1)) < 1e-12
    assert tracking.outcome(h["dates"][-3], h, 5) is None
    assert tracking.outcome(h["dates"][-1], h, 5) is None
    rows = tracking.evaluate([{"symbol": "A", "data_date": pick_day, "list": "trend"}], {"A": h}, h)
    assert abs(rows[0]["x5"] + tracking.ROUND_TRIP_COST) < 1e-12    # 跟 0050 一樣 -> 只差成本
    s = tracking.summarize(rows)
    assert {x["horizon"] for x in s} == {5, 20, 60} and s[0]["n"] == 1


def test_tracking_counts_dividends_paid_while_holding():
    h, day = _hist(), _hist()["dates"]
    plain = tracking.outcome(day[10], h, 5)                          # 進場第 11 根、出場第 15 根
    paid = {**h, "dividends": [(day[11], 9.0), (day[12], 1.11), (day[15], 2.22), (day[16], 9.0)]}
    # 進場當天才除息的領不到、出場後除息的也不算
    assert tracking.outcome(day[10], paid, 5) == pytest.approx(plain + 3.33 / 111)
    row = tracking.evaluate([{"symbol": "A", "data_date": day[10], "list": "trend"}], {"A": h}, paid)[0]
    assert row["x5"] == pytest.approx(-tracking.ROUND_TRIP_COST - 3.33 / 111)    # 0050 的股利算在對照那邊


def test_tracking_summary_shows_size_of_wins_and_losses():
    base = {"list": "top", "r20": None, "r60": None, "x20": None, "x60": None}
    rows = [{**base, "r5": r, "x5": x} for r, x in ((0.02, -0.01), (0.04, 0.01), (-0.09, -0.10), (0.01, None))]
    s, = tracking.summarize(rows)
    assert s["win"] == 0.75 and s["avg_win"] == pytest.approx(0.07 / 3) and s["avg_loss"] == pytest.approx(-0.09)
    assert s["mean"] < 0 and s["beat"] == pytest.approx(1 / 3) and s["excess"] == pytest.approx(-0.10 / 3)
    only_wins, = tracking.summarize(rows[3:])
    assert only_wins["avg_loss"] is None and only_wins["beat"] is None and only_wins["excess"] is None


def test_scan_history_is_written_once_and_only_when_complete(tmp_path):
    u = UserData(tmp_path / "u.db")
    pick = {"id": "2330", "name": "台積電", "market": "twse", "close": 1000.0, "reasons": ["a"]}
    scan = {"complete": False, "data_date": "2026-12-21", "lists": {"trend": [pick]}}
    assert u.record_scan(scan) == 0
    scan["complete"] = True
    assert u.record_scan(scan) == 1
    scan["lists"] = {"trend": [dict(pick, id="2317")]}
    assert u.record_scan(scan) == 0                                 # 同一天不能再改
    assert [p["symbol"] for p in u.picks()] == ["2330"]
    u.set_holding("2330", 1000, 900)
    u.set_holding("2330", 2000)
    assert u.holdings() == [{"symbol": "2330", "shares": 2000, "cost": None}]
    u.remove_holding("2330")
    assert u.holdings() == []


def test_events_calendar():
    assert events.third_wednesday(2027, 1) == dt.date(2027, 1, 20)
    ex = exchange.parse_exdiv([{"Date": "1160107", "Code": "2330", "Name": "台積電", "Exdividend": "息",
                                "CashDividend": "6"}], "twse")
    out = events.build(dt.date(2027, 1, 1), 40, ex, [{"date": "2027-01-11", "name": "假日"}], {"2330"})
    mine = next(e for e in out if e["cat"] == "exdiv")
    assert mine["mine"] and "6 元" in mine["note"]
    assert [e["date"] for e in out if e["cat"] == "fed"] == ["2027-01-27"]
    assert out == sorted(out, key=lambda e: (e["date"], e["cat"], e["title"]))
    # 1/10 是週日、1/11 休市 -> 營收期限順延到 1/12
    assert any(e["date"] == "2027-01-12" and "營收" in e["title"] for e in out)


def _pd(close, sym="x"):
    n = len(close)
    dates = [str(np.datetime64("2024-01-01") + i) for i in range(n)]
    return PriceData(sym, dates, close, close, close, close, np.ones(n))


def test_portfolio_concentration_correlation_and_beta():
    base, _ = _series(400, 0.0005, 7)
    bench = _pd(base)
    holdings = [{"symbol": s, "name": s, "industry": "半導體業", "shares": n, "cost": 90, "pd": _pd(base, s)}
                for s, n in (("A", 900), ("B", 100))]
    a = portfolio.analyse(holdings, bench)
    assert abs(a["top_weight"] - 0.9) < 1e-9 and a["effective_n"] < 1.3
    assert a["avg_corr"] > 0.999 and abs(a["beta"] - 1) < 1e-6 and a["shock_loss"] < 0
    assert a["max_dd"] <= 0 and a["var_day"] < 0
    titles = [w["title"] for w in portfolio.warnings(a)]
    assert "單一持股太重" in titles and "產業集中" in titles


def test_portfolio_handles_missing_and_short_data():
    assert not portfolio.analyse([])["ok"]
    c, _ = _series(40)
    a = portfolio.analyse([{"symbol": "A", "name": "A", "shares": 1, "pd": _pd(c)},
                           {"symbol": "B", "name": "B", "shares": 1, "pd": None}])
    assert a["ok"] and not a["ok_history"] and a["symbols"] == ["A"]
    portfolio.warnings(a)


def test_picks_explain_why_with_real_numbers():
    c, v = _series()
    c[-1] = min(c[-61:-1].max() * 1.02, c[-2] * 1.099)
    v[-1] = 3e6
    out = screener.screen([{"id": "A", "name": "A", "market": "twse"}], {"A": (c, v)},
                          {"A": (500_000, 0)}, {"A": 5}, {})
    pick = out["breakout"][0]
    assert any("3.0 倍" in r for r in pick["reasons"]) and any("外資近 5 日買超 500 張" in r for r in pick["reasons"])
    assert "綜合分" in pick["rank_note"] and "放量創新高" in out["top"][0]["kinds"] and out["top"][0]["rank"] == 1
    steps = screener.method_steps(1900, 150)
    assert any("不讀新聞" in x for x in steps) and any("1,900 檔" in x for x in steps)


def test_pool_records_every_scanned_stock_without_changing_lists():
    c, v = _series()
    c[-1] = min(c[-61:-1].max() * 1.02, c[-2] * 1.099)
    v[-1] = 3e6
    thin_c, thin_v = _series(seed=2)
    stocks = [{"id": i, "name": i, "market": "twse"} for i in ("A", "THIN", "SHORT", "NONE")]
    hist = {"A": (c, v), "THIN": (thin_c, np.full(250, 10.0)), "SHORT": (c[:50], v[:50])}
    args = (stocks, hist, {"A": (500_000, 0)}, {"A": 5}, {})
    pool: list[dict] = []
    with_pool = screener.screen(*args, revenue={"A": 12.0}, eps={"A": (3.0, 0.5)}, pool=pool)
    assert with_pool == screener.screen(*args, revenue={"A": 12.0}, eps={"A": (3.0, 0.5)})   # 記錄不影響名單
    rows = {r["id"]: r for r in pool}
    assert list(rows) == ["A", "THIN", "SHORT", "NONE"] and [r["turnover_rank"] for r in pool] == [1, 2, 3, 4]
    a = rows["A"]
    assert "breakout" in a["lists"] and "breakout" in a["matched"] and a["rank"] == 1 and a["score"] == 1.0
    assert a["foreign"] == 500_000 and a["inst_days"] == 5 and a["yoy"] == 12.0 and a["eps_ratio"] == round(0.5 / c[-1], 6)
    assert {"close", "rsi", "r3m", "vol_ann", "vol_ratio", "value20", "ma60_up"} <= set(a) and "skip" not in a
    assert rows["THIN"]["skip"] == "illiquid" and rows["THIN"]["rank"] is None and rows["THIN"]["lists"] == []
    assert rows["SHORT"]["skip"] == "bad_data" and rows["NONE"]["skip"] == "no_history"
