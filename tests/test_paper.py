"""紙上交易：不偷看、成本、股利與分割、備份檔。不連網。"""
import pytest

from alphascope.analysis import paper
from alphascope.backtest.costs import CostModel
from alphascope.data.prices import PriceData

COST = CostModel(slippage=0.0)
DATES = ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06"]


def px(opens, closes=None, dates=DATES, **kw):
    closes = closes or opens
    return PriceData("2330", dates, opens, opens, opens, closes, [1] * len(dates), **kw)


def buy(state, prices, shares=1000, now="2026-03-02T13:00", side="buy", ref=100.0, mood="冷靜分析過"):
    return paper.place(state, symbol="2330", name="台積電", kind="stock", side=side, shares=shares, ref_price=ref,
                       reason="測試", mood=mood, now=now, costs=COST, prices=prices)


def test_fill_uses_a_price_unknown_when_ordering():
    assert paper.eligible_date("2026-03-02T08:30") == "2026-03-02"
    assert paper.eligible_date("2026-03-02T09:00") == "2026-03-03"
    prices = {"2330": px([100, 110, 120, 130, 140])}
    s = paper.new_account(1_000_000)
    buy(s, prices)
    assert paper.settle(s, prices, COST) == 1
    assert s["orders"][0]["fill"]["date"] == "2026-03-03" and s["orders"][0]["fill"]["price"] == 110


def test_order_waits_until_a_bar_exists():
    prices = {"2330": px([100], dates=DATES[:1])}
    s = paper.new_account(1_000_000)
    buy(s, prices)
    assert paper.settle(s, prices, COST) == 0 and s["orders"][0]["status"] == "pending"
    paper.cancel(s, 1)
    with pytest.raises(ValueError):
        paper.cancel(s, 1)


def test_round_trip_costs_and_comparison_with_index():
    prices = {"2330": px([100, 100, 100, 120, 120])}
    bench = px([1000, 1000, 1000, 1100, 1100])
    s = paper.new_account(1_000_000)
    buy(s, prices)
    paper.settle(s, prices, COST)
    buy(s, prices, side="sell", now="2026-03-04T10:00", mood="害怕、想趕快跑")
    paper.settle(s, prices, COST)
    r = paper.report(s, prices, bench)
    cost, net = 100_000 + 142, 120_000 - 171 - 360           # 手續費 0.1425%、證交稅 0.3%
    assert r["cash"] == pytest.approx(1_000_000 - cost + net)
    assert r["positions"] == [] and r["stats"]["wins"] == 1
    assert r["history"][0]["result"]["ret"] == pytest.approx(net / cost - 1)
    assert r["history"][0]["result"]["excess"] == pytest.approx(net / cost - 1 - 0.10)
    assert r["by_mood"][0]["mood"] == "害怕、想趕快跑" and r["curve"]["equity"][-1] == pytest.approx(r["equity"])


def test_cannot_overspend_or_short_and_needs_a_reason():
    prices = {"2330": px([100, 100, 100, 100, 100])}
    s = paper.new_account(150_000)
    buy(s, prices)
    with pytest.raises(ValueError, match="現金不足"):
        buy(s, prices)                                        # 掛單中的錢要先扣住
    with pytest.raises(ValueError, match="不能放空"):
        buy(s, prices, side="sell")
    with pytest.raises(ValueError, match="理由"):
        paper.place(s, symbol="2330", name="x", kind="stock", side="buy", shares=1, ref_price=1, reason="  ",
                    mood="", now="2026-03-02T10:00", costs=COST, prices=prices)


def test_gap_up_beyond_cash_is_rejected():
    prices = {"2330": px([100, 200, 200, 200, 200])}
    s = paper.new_account(150_000)
    buy(s, prices)
    paper.settle(s, prices, COST)
    assert s["orders"][0]["status"] == "rejected" and paper.report(s, prices)["cash"] == 150_000


def test_dividend_and_split_change_holdings_not_history():
    """03-04 除息 2 元、03-05 一股拆兩股：成交價是當天實際價格，不是調整後價格。"""
    adj = px([50, 50, 49, 49, 49], dividends=[("2026-03-04", 1.0)], splits=[("2026-03-05", 0.5, "event")])
    s = paper.new_account(1_000_000)
    buy(s, {"2330": adj})
    paper.settle(s, {"2330": adj}, COST)
    assert s["orders"][0]["fill"]["price"] == 100
    r = paper.report(s, {"2330": adj})
    assert r["stats"]["dividends"] == pytest.approx(2000)
    assert r["positions"][0]["shares"] == 2000 and r["positions"][0]["value"] == pytest.approx(98_000)


def test_backup_round_trip_and_rejects_garbage():
    prices = {"2330": px([100, 100, 100, 100, 100])}
    s = paper.new_account(1_000_000)
    buy(s, prices)
    paper.set_review(s, 1, " 下次等拉回 ")
    again = paper.load(paper.dump(s))
    assert again == s and again["orders"][0]["review"] == "下次等拉回"
    for bad in ("", "{}", '{"version":1,"cash0":1,"orders":[{"side":"x"}]}'):
        with pytest.raises(ValueError):
            paper.load(bad)
