"""回測引擎時序、交易成本、XIRR、定期定額、防呆。"""
import numpy as np
import pytest

from alphascope.backtest import engine, guards, invest, metrics, strategies
from alphascope.backtest.costs import CostModel
from alphascope.data.store import PriceData


def make_pd(closes, opens=None, dividends=None, start="2020-01-01"):
    import datetime as dt
    d0 = dt.date.fromisoformat(start)
    dates, k, day = [], 0, d0
    while len(dates) < len(closes):
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day += dt.timedelta(days=1)
    c = np.array(closes, float)
    o = np.array(opens if opens is not None else closes, float)
    return PriceData("TEST", dates, o, np.maximum(o, c), np.minimum(o, c), c, np.full(len(c), 1e6), dividends or [])


def test_signal_on_day_t_executes_at_open_of_t_plus_1():
    closes = [10, 10, 10, 20, 20]
    opens = [10, 10, 15, 20, 20]
    pd = make_pd(closes, opens)
    target = np.array([0, 1, 1, 1, 1], float)    # 第 1 天收盤決定買
    r = engine.run(pd, target, 10_000, CostModel(slippage=0, min_fee=0, odd_min_fee=0, fee_rate=0), "stock")
    t = r["open_trade"]
    assert t["entry_i"] == 2 and t["entry_px"] == 15     # 第 2 天開盤價 15 成交，不是第 1 天收盤 10


def test_fee_minimums_and_tax():
    cm = CostModel(discount=0.28)
    assert cm.fee(10_000, 1000) == 20               # 整股最低 20 元
    assert cm.fee(10_000, 100) == max(1, int(10_000 * 0.001425 * 0.28))   # 零股最低 1 元
    assert abs(cm.tax(100_000, "stock") - 300) < 1e-9
    assert abs(cm.tax(100_000, "etf") - 100) < 1e-9


def test_dividend_paid_to_holder():
    pd = make_pd([100] * 6, dividends=[(None, 0)][:0])
    pd.dividends = [(pd.dates[3], 5.0)]
    r = engine.run(pd, np.ones(6), 10_000, CostModel(slippage=0, fee_rate=0, min_fee=0, odd_min_fee=0), "etf")
    assert r["dividends"] == 100 * 5.0             # 第 1 天開盤買 100 股，第 3 天除息


def test_xirr_known_value():
    flows = [("2020-01-01", -1000.0), ("2021-01-01", 1100.0)]
    assert abs(metrics.xirr(flows) - 0.0997) < 0.002   # 366 天賺 10% ≈ 年化 9.97%


def test_dca_total_invested_and_monthly_buys():
    pd = make_pd([50.0] * 260)
    plan = invest.InvestPlan(initial=0, monthly=5000, day=6)
    sim = invest.simulate(pd, plan, CostModel(slippage=0), "etf")
    months = len({d[:7] for d in pd.dates.astype(str) if int(d[8:]) >= 6})
    assert sim["total_in"] == 5000 * months
    assert sim["final"] <= sim["total_in"]          # 價格不動：只會因手續費少一點


def test_monte_carlo_deterministic_and_ordered():
    rng = np.random.default_rng(3)
    tri = 100 * np.cumprod(1 + rng.normal(0.0004, 0.01, 2000))
    a = invest.monte_carlo(tri, 5, 100_000, 1000)
    b = invest.monte_carlo(tri, 5, 100_000, 1000)
    assert a["p"][50] == b["p"][50]                 # 固定 seed，同樣輸入同樣結果
    assert a["p"][10] <= a["p"][50] <= a["p"][90]
    assert a["total_in"] == 100_000 + 1000 * 60


def test_all_strategies_run_and_respect_warmup():
    rng = np.random.default_rng(5)
    pd = make_pd(list(100 * np.cumprod(1 + rng.normal(0.0003, 0.012, 900))))
    for st in strategies.STRATEGIES:
        pos = st.signal(pd)
        assert len(pos) == len(pd)
        assert set(np.unique(np.nan_to_num(pos))) <= {0.0, 1.0}
        r = engine.run(pd, pos, 100_000, CostModel(), "stock", start=st.warmup(st.defaults()))
        assert np.isfinite(r["equity"]).all()


def test_valid_params():
    assert guards.valid_params({"fast": 5, "slow": 20})
    assert not guards.valid_params({"fast": 30, "slow": 20})
    assert not guards.valid_params({"low": 70, "high": 30})


def test_sharpe_uses_daily_excess_returns():
    rf = 1.015 ** (1 / 252) - 1
    r = np.array([0.01, -0.005, 0.002, 0.007, -0.003])
    ex = r - rf
    want = ex.mean() / ex.std(ddof=1) * np.sqrt(252)
    assert metrics.sharpe_ratio(r) == pytest.approx(want)
    assert metrics.sharpe_ratio(np.append(r, np.nan)) == pytest.approx(want)          # 缺值略過
    assert metrics.sharpe_ratio(-np.abs(r)) < 0
    assert np.isnan(metrics.sharpe_ratio(np.full(10, 0.001)))                         # 沒有波動
    assert np.isnan(metrics.sharpe_ratio(r[:2]))
    equity = np.cumprod(np.concatenate([[100.0], 1 + r]))
    dates = ["2026-01-0%d" % n for n in range(1, 7)]
    assert metrics.summarize(dates, equity)["sharpe"] == pytest.approx(want)
