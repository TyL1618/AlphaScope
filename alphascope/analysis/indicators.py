"""技術指標（純 numpy）。所有函式輸入 / 輸出等長陣列，資料不足的前段填 NaN。

重點：每個指標在第 t 天的值「只用到第 t 天收盤（含）以前的資料」，回測不會偷看未來。
"""
from __future__ import annotations

import numpy as np

TRADING_DAYS = 252


def _nan(n: int) -> np.ndarray:
    return np.full(n, np.nan)


def sma(x: np.ndarray, n: int) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    out = _nan(len(x))
    if n <= 0 or len(x) < n:
        return out
    c = np.cumsum(np.insert(x, 0, 0.0))
    out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def ema(x: np.ndarray, n: int) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    out = _nan(len(x))
    if n <= 0 or len(x) < n:
        return out
    a = 2.0 / (n + 1)
    out[n - 1] = x[:n].mean()
    for i in range(n, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def wilder(x: np.ndarray, n: int) -> np.ndarray:
    """Wilder 平滑（RSI / ATR 用）：第一個值是前 n 期平均，之後 prev + (x - prev) / n。"""
    x = np.asarray(x, dtype=float)
    out = _nan(len(x))
    if len(x) < n:
        return out
    out[n - 1] = x[:n].mean()
    for i in range(n, len(x)):
        out[i] = out[i - 1] + (x[i] - out[i - 1]) / n
    return out


def rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    c = np.asarray(close, dtype=float)
    out = _nan(len(c))
    if len(c) <= n:
        return out
    d = np.diff(c)
    up = wilder(np.where(d > 0, d, 0.0), n)
    dn = wilder(np.where(d < 0, -d, 0.0), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = up / dn
        r = 100 - 100 / (1 + rs)
    r = np.where((dn == 0) & (up > 0), 100.0, r)
    r = np.where((dn == 0) & (up == 0), 50.0, r)
    out[1:] = r
    return out


def macd(close: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9):
    """回傳 (DIF, MACD 訊號線, 柱狀體 OSC)。台灣看盤軟體慣用名稱：DIF / MACD / OSC。"""
    c = np.asarray(close, dtype=float)
    dif = ema(c, fast) - ema(c, slow)
    sig = _nan(len(c))
    valid = ~np.isnan(dif)
    if valid.sum() >= signal:
        first = int(np.argmax(valid))
        sig[first:] = ema(dif[first:], signal)
    return dif, sig, dif - sig


def kd(high, low, close, n: int = 9, k_smooth: int = 3, d_smooth: int = 3):
    """台灣常用的 KD（隨機指標）：RSV 用 n 日高低，K、D 以 1/3 權重遞迴平滑，初值 50。"""
    h, l, c = (np.asarray(a, dtype=float) for a in (high, low, close))
    N = len(c)
    k, d = _nan(N), _nan(N)
    if N < n:
        return k, d
    hh = np.array([h[max(0, i - n + 1):i + 1].max() for i in range(N)])
    ll = np.array([l[max(0, i - n + 1):i + 1].min() for i in range(N)])
    with np.errstate(divide="ignore", invalid="ignore"):
        rsv = np.where(hh > ll, (c - ll) / (hh - ll) * 100, 50.0)
    pk, pd = 50.0, 50.0
    for i in range(n - 1, N):
        pk = pk * (k_smooth - 1) / k_smooth + rsv[i] / k_smooth
        pd = pd * (d_smooth - 1) / d_smooth + pk / d_smooth
        k[i], d[i] = pk, pd
    return k, d


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    out = _nan(len(x))
    if len(x) < n or n < 2:
        return out
    from numpy.lib.stride_tricks import sliding_window_view
    out[n - 1:] = sliding_window_view(x, n).std(axis=1, ddof=0)
    return out


def bollinger(close: np.ndarray, n: int = 20, k: float = 2.0):
    """回傳 (中軌, 上軌, 下軌)。"""
    mid = sma(close, n)
    sd = rolling_std(close, n)
    return mid, mid + k * sd, mid - k * sd


def atr(high, low, close, n: int = 14) -> np.ndarray:
    h, l, c = (np.asarray(a, dtype=float) for a in (high, low, close))
    prev = np.concatenate([[c[0]], c[:-1]]) if len(c) else c
    tr = np.maximum.reduce([h - l, np.abs(h - prev), np.abs(l - prev)]) if len(c) else c
    return wilder(tr, n)


def returns(close: np.ndarray) -> np.ndarray:
    """日報酬（第 0 天為 NaN）。"""
    c = np.asarray(close, dtype=float)
    r = _nan(len(c))
    if len(c) > 1:
        with np.errstate(divide="ignore", invalid="ignore"):
            r[1:] = c[1:] / c[:-1] - 1
    return r


def total_return_index(close: np.ndarray, dividends: np.ndarray) -> np.ndarray:
    """含息報酬指數（還原股價的概念）：除息日的報酬 = (當日收盤 + 股利) / 前日收盤 - 1。

    從 1 開始累乘；拿來算「如果股利都再投入」的真實報酬，不會被除息缺口誤判成下跌。
    """
    c = np.asarray(close, dtype=float)
    dv = np.asarray(dividends, dtype=float)
    if len(c) == 0:
        return c
    g = np.ones(len(c))
    with np.errstate(divide="ignore", invalid="ignore"):
        g[1:] = (c[1:] + dv[1:]) / c[:-1]
    g = np.where(np.isfinite(g) & (g > 0), g, 1.0)
    return np.cumprod(g)


def adjusted_close(close: np.ndarray, dividends: np.ndarray) -> np.ndarray:
    """還原股價（往回調整）：最新一天等於實際收盤，過去的價格依之後發的股利等比例調低。"""
    tri = total_return_index(close, dividends)
    if len(tri) == 0:
        return tri
    return tri / tri[-1] * close[-1]


def volatility(close: np.ndarray, n: int = 20) -> np.ndarray:
    """年化波動度（n 日日報酬標準差 × √252）。"""
    r = returns(close)
    r[0] = 0.0
    return rolling_std(r, n) * np.sqrt(TRADING_DAYS)


def drawdown(series: np.ndarray) -> np.ndarray:
    """每天距離「歷史最高點」跌了多少（0 ~ -1）。"""
    s = np.asarray(series, dtype=float)
    if len(s) == 0:
        return s
    peak = np.maximum.accumulate(np.where(np.isnan(s), -np.inf, s))
    with np.errstate(divide="ignore", invalid="ignore"):
        dd = s / peak - 1
    return np.where(np.isfinite(dd), dd, 0.0)


def rolling_max(x: np.ndarray, n: int) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    out = _nan(len(x))
    if len(x) < n:
        return out
    from numpy.lib.stride_tricks import sliding_window_view
    out[n - 1:] = sliding_window_view(x, n).max(axis=1)
    return out


def rolling_min(x: np.ndarray, n: int) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    out = _nan(len(x))
    if len(x) < n:
        return out
    from numpy.lib.stride_tricks import sliding_window_view
    out[n - 1:] = sliding_window_view(x, n).min(axis=1)
    return out


def pct_rank(history: np.ndarray, value: float) -> float:
    """value 在 history 裡的百分位（0~100）。NaN 不算。"""
    h = np.asarray(history, dtype=float)
    h = h[~np.isnan(h)]
    if len(h) == 0 or value != value:
        return float("nan")
    return float((h < value).mean() * 100)


def last_valid(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    ok = np.where(~np.isnan(x))[0]
    return float(x[ok[-1]]) if len(ok) else float("nan")
