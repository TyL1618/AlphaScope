"""技術指標（analysis/indicators.py）。"""
import numpy as np

from alphascope.analysis import indicators as ind


def test_sma_warmup_is_nan_then_mean():
    x = np.arange(1, 11, dtype=float)
    s = ind.sma(x, 3)
    assert np.isnan(s[:2]).all()
    assert np.allclose(s[2:], np.arange(2, 10))


def test_rsi_bounds_and_extremes():
    up = np.arange(1, 60, dtype=float)
    r = ind.rsi(up, 14)
    assert np.nanmax(r) <= 100 and np.nanmin(r) >= 0
    assert ind.last_valid(r) > 99                     # 只漲不跌 -> RSI 接近 100
    assert ind.last_valid(ind.rsi(up[::-1], 14)) < 1  # 只跌不漲 -> 接近 0


def test_indicator_never_uses_future():
    """第 t 天的指標值只能用到第 t 天以前的資料：改動未來的價格，過去的值不能變。"""
    rng = np.random.default_rng(1)
    c = 100 * np.cumprod(1 + rng.normal(0, 0.01, 300))
    c2 = c.copy()
    c2[200:] *= 1.5
    for fn in (lambda x: ind.sma(x, 20), lambda x: ind.ema(x, 20), lambda x: ind.rsi(x, 14),
               lambda x: ind.macd(x)[0], lambda x: ind.bollinger(x, 20, 2)[1]):
        a, b = fn(c), fn(c2)
        assert np.allclose(a[:200], b[:200], equal_nan=True)


def test_total_return_index_includes_dividend():
    c = np.array([100, 100, 96, 96], float)          # 第 2 天除息 4 元
    div = np.array([0, 0, 4, 0], float)
    tri = ind.total_return_index(c, div)
    assert abs(tri[-1] / tri[0] - 1) < 1e-9           # 除息不是虧損


def test_drawdown():
    eq = np.array([100, 120, 60, 90, 130], float)
    dd = ind.drawdown(eq)
    assert abs(dd.min() + 0.5) < 1e-12
