"""績效指標。輸入每日資產曲線（與日期），輸出小白版也看得懂的數字。"""
from __future__ import annotations

import datetime as dt
import math

import numpy as np

TRADING_DAYS = 252
RISK_FREE = 0.015         # 無風險利率（約台灣定存），算夏普值用


def years_between(d0: str, d1: str) -> float:
    a, b = dt.date.fromisoformat(str(d0)[:10]), dt.date.fromisoformat(str(d1)[:10])
    return max((b - a).days / 365.25, 1e-9)


def cagr(start_value: float, end_value: float, years: float) -> float:
    if start_value <= 0 or end_value <= 0 or years <= 0:
        return float("nan") if end_value > 0 else -1.0
    return (end_value / start_value) ** (1 / years) - 1


def max_drawdown(equity: np.ndarray):
    """回傳 (最大回撤 <=0, 高點 index, 低點 index, 回到高點的 index 或 None)。"""
    e = np.asarray(equity, dtype=float)
    if len(e) == 0:
        return 0.0, 0, 0, None
    peak = np.maximum.accumulate(e)
    dd = e / np.where(peak > 0, peak, np.nan) - 1
    dd = np.nan_to_num(dd)
    trough = int(np.argmin(dd))
    peak_i = int(np.argmax(e[:trough + 1])) if trough > 0 else 0
    rec = None
    after = np.where(e[trough:] >= e[peak_i])[0]
    if len(after):
        rec = trough + int(after[0])
    return float(dd[trough]), peak_i, trough, rec


def yearly_returns(dates, equity) -> list[tuple[int, float]]:
    d = np.asarray(dates).astype(str)
    e = np.asarray(equity, dtype=float)
    if len(e) < 2:
        return []
    years = np.array([int(x[:4]) for x in d])
    out = []
    prev_end = e[0]
    for y in np.unique(years):
        idx = np.where(years == y)[0]
        end = e[idx[-1]]
        if prev_end > 0:
            out.append((int(y), float(end / prev_end - 1)))
        prev_end = end
    return out


def sharpe_ratio(returns) -> float:
    """夏普值：每日超額報酬的平均 ÷ 標準差 × √252。無風險利率先換成日利率；缺值略過。"""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 3:
        return float("nan")
    excess = r - ((1 + RISK_FREE) ** (1 / TRADING_DAYS) - 1)
    sd = float(excess.std(ddof=1))
    return float(excess.mean() / sd * math.sqrt(TRADING_DAYS)) if sd > 1e-12 else float("nan")


def summarize(dates, equity, trades: list | None = None, exposure: float | None = None) -> dict:
    d = np.asarray(dates).astype(str)
    e = np.asarray(equity, dtype=float)
    out = {"start": d[0] if len(d) else "", "end": d[-1] if len(d) else ""}
    if len(e) < 2 or e[0] <= 0:
        return out | {"total_return": float("nan"), "cagr": float("nan"), "vol": float("nan"),
                      "sharpe": float("nan"), "mdd": 0.0, "years": 0.0}
    yrs = years_between(d[0], d[-1])
    r = e[1:] / e[:-1] - 1
    r = r[np.isfinite(r)]
    vol = float(r.std(ddof=0) * math.sqrt(TRADING_DAYS)) if len(r) > 2 else float("nan")
    c = cagr(e[0], e[-1], yrs)
    sharpe = sharpe_ratio(r)
    mdd, pi, ti, ri = max_drawdown(e)
    yr = yearly_returns(d, e)
    out.update({
        "years": yrs,
        "start_value": float(e[0]), "end_value": float(e[-1]),
        "total_return": float(e[-1] / e[0] - 1),
        "cagr": c, "vol": vol, "sharpe": sharpe,
        "mdd": mdd, "mdd_peak": d[pi], "mdd_trough": d[ti],
        "mdd_recover": d[ri] if ri is not None else None,
        "mdd_days": int(ti - pi),
        "recover_days": int(ri - ti) if ri is not None else None,
        "calmar": (c / abs(mdd)) if mdd < 0 and c == c else float("nan"),
        "yearly": yr,
        "best_year": max(yr, key=lambda x: x[1]) if yr else None,
        "worst_year": min(yr, key=lambda x: x[1]) if yr else None,
        "pct_up_years": (sum(1 for _, v in yr if v > 0) / len(yr)) if yr else float("nan"),
    })
    if exposure is not None:
        out["exposure"] = exposure
    if trades is not None:
        out.update(trade_stats(trades))
    return out


def trade_stats(trades: list) -> dict:
    n = len(trades)
    if n == 0:
        return {"n_trades": 0, "win_rate": float("nan"), "avg_win": float("nan"), "avg_loss": float("nan"),
                "payoff": float("nan"), "expectancy": float("nan"), "avg_hold": float("nan")}
    rets = np.array([t["ret"] for t in trades], dtype=float)
    wins, losses = rets[rets > 0], rets[rets <= 0]
    avg_win = float(wins.mean()) if len(wins) else 0.0
    avg_loss = float(losses.mean()) if len(losses) else 0.0
    return {
        "n_trades": n,
        "win_rate": float(len(wins) / n),
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "payoff": (avg_win / abs(avg_loss)) if avg_loss < 0 else float("inf") if avg_win > 0 else float("nan"),
        "expectancy": float(rets.mean()),
        "avg_hold": float(np.mean([t["days"] for t in trades])),
    }


def xirr(cashflows: list[tuple[str, float]]) -> float:
    """資金加權年化報酬（XIRR）。cashflows：[(日期, 金額)]，投入為負、拿回為正。二分法求解。"""
    if len(cashflows) < 2:
        return float("nan")
    t0 = dt.date.fromisoformat(str(cashflows[0][0])[:10])
    ts = np.array([(dt.date.fromisoformat(str(d)[:10]) - t0).days / 365.25 for d, _ in cashflows])
    cf = np.array([a for _, a in cashflows], dtype=float)
    if not (cf > 0).any() or not (cf < 0).any():
        return float("nan")

    def npv(rate):
        return float(np.sum(cf / (1 + rate) ** ts))

    lo, hi = -0.9999, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return float("nan")
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-7:
            break
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2
