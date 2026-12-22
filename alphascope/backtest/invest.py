"""績效試算：一次投入 / 定期定額（DCA）的逐日模擬，含手續費、零股、股利領現或再投入。

跟回測引擎不同，這裡不是「策略」而是「存錢買進」：每月固定日期買一次（遇假日順延到下一個交易日），
用整數股（零股）成交，買不完的零頭留著下個月一起用。
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np

from alphascope.backtest.costs import CostModel
from alphascope.backtest.metrics import xirr
from alphascope.data.prices import PriceData


@dataclass
class InvestPlan:
    initial: float = 0.0            # 第一天一次投入
    monthly: float = 5000.0         # 每月定期定額（0 = 不定期定額）
    day: int = 6                    # 每月幾號扣款
    start: str = ""                 # YYYY-MM-DD；空字串 = 資料第一天
    end: str = ""                   # 空字串 = 資料最後一天
    reinvest: bool = True           # 股利再投入（False = 領現金放著）
    step_up: float = 0.0            # 每年把月扣款調高幾 %（例如 0.05 = 每年加 5%）


def _schedule(dates: np.ndarray, day: int) -> set[int]:
    """每月第一個 >= day 號的交易日 index。"""
    out, seen = set(), set()
    for i, d in enumerate(dates):
        ym = d[:7]
        if ym in seen:
            continue
        if int(d[8:10]) >= day:
            out.add(i)
            seen.add(ym)
    return out


def simulate(pd: PriceData, plan: InvestPlan, costs: CostModel | None = None, kind: str = "stock") -> dict:
    costs = costs or CostModel()
    dates_all = pd.dates.astype(str)
    s = int(np.searchsorted(dates_all, plan.start)) if plan.start else 0
    e = int(np.searchsorted(dates_all, plan.end, side="right")) if plan.end else len(dates_all)
    sub = pd.slice(s, e)
    n = len(sub)
    if n < 2:
        raise ValueError("選的期間太短（少於 2 個交易日）")
    dates = sub.dates.astype(str)
    o = np.where(sub.open > 0, sub.open, sub.close)
    c = sub.close
    div = sub.dividend_array()
    buy_days = _schedule(dates, max(1, min(28, plan.day))) if plan.monthly > 0 else set()

    cash = 0.0
    shares = 0
    invested = np.zeros(n)
    value = np.zeros(n)
    shares_arr = np.zeros(n)
    cash_arr = np.zeros(n)
    flows: list[tuple[str, float]] = []
    total_in = fees = div_cash = div_total = 0.0
    buys = 0
    first_year = int(dates[0][:4])
    pending_reinvest = False

    def buy(i: int, budget: float) -> None:
        nonlocal cash, shares, fees, buys
        k = costs.max_shares(budget, o[i])
        if k <= 0:
            return
        amt = k * costs.buy_price(o[i])
        fee = costs.fee(amt, k)
        cash -= amt + fee
        shares += k
        fees += fee
        buys += 1

    for i in range(n):
        if shares and div[i] > 0:
            got = shares * div[i]
            div_total += got
            cash += got
            if plan.reinvest:
                pending_reinvest = True
            else:
                div_cash += got
        add = 0.0
        if i == 0 and plan.initial > 0:
            add += plan.initial
        if i in buy_days:
            yrs = int(dates[i][:4]) - first_year
            add += plan.monthly * ((1 + plan.step_up) ** yrs)
        if add > 0:
            cash += add
            total_in += add
            flows.append((dates[i], -add))
        if add > 0 or pending_reinvest:
            budget = cash - (0.0 if plan.reinvest else div_cash)
            buy(i, budget)
            pending_reinvest = False
        invested[i] = total_in
        shares_arr[i] = shares
        cash_arr[i] = cash
        value[i] = cash + shares * c[i]

    final = value[-1]
    flows_x = flows + [(dates[-1], final)]
    with np.errstate(divide="ignore", invalid="ignore"):
        gain_pct = np.where(invested > 0, value / invested - 1, 0.0)
    worst_i = int(np.argmin(gain_pct))
    return {
        "dates": dates, "invested": invested, "value": value, "shares": shares_arr, "cash": cash_arr,
        "close": c,
        "total_in": total_in, "final": final, "profit": final - total_in,
        "return": final / total_in - 1 if total_in > 0 else float("nan"),
        "xirr": xirr(flows_x) if total_in > 0 else float("nan"),
        "fees": fees, "dividends": div_total, "div_cash": div_cash, "buys": buys,
        "shares_final": shares, "avg_cost": (total_in - cash) / shares if shares else float("nan"),
        "worst_gain": float(gain_pct[worst_i]), "worst_date": dates[worst_i],
        "years": (dt.date.fromisoformat(dates[-1]) - dt.date.fromisoformat(dates[0])).days / 365.25,
    }


def rolling_outcomes(tri: np.ndarray, dates: np.ndarray, hold_years: float, monthly: bool = False) -> dict:
    """「如果在歷史上任何一天開始，持有 hold_years 年，結果會怎樣？」（壓力測試）

    tri：含息報酬指數。monthly=False 看一次投入；True 看每月定期定額（每月第一個交易日買等額）。
    回傳每個起點的總報酬、年化報酬，以及最好 / 最差 / 中位數與賠錢機率。
    """
    tri = np.asarray(tri, dtype=float)
    d = np.asarray(dates).astype(str)
    hold = int(round(hold_years * 252))
    n = len(tri)
    if n <= hold + 1 or hold < 5:
        return {"n": 0}
    if not monthly:
        starts = np.arange(0, n - hold)
        tot = tri[starts + hold] / tri[starts] - 1
    else:
        month_first = np.array([i for i in range(n) if i == 0 or d[i][:7] != d[i - 1][:7]])
        tot_list, st = [], []
        for k, s in enumerate(month_first):
            end = s + hold
            if end >= n:
                break
            buys = month_first[(month_first >= s) & (month_first < end)]
            units = (1.0 / tri[buys]).sum()
            tot_list.append(units * tri[end] / len(buys) - 1)
            st.append(s)
        starts = np.array(st, dtype=int)
        tot = np.array(tot_list)
    if len(tot) == 0:
        return {"n": 0}
    ann = (1 + tot) ** (1 / hold_years) - 1 if not monthly else tot   # 定期定額不換算年化（資金不是一開始全投入）
    order = np.argsort(tot)
    return {
        "n": int(len(tot)), "hold_years": hold_years, "monthly": monthly,
        "starts": d[starts], "total": tot, "annual": ann,
        "worst": float(tot[order[0]]), "worst_start": d[starts[order[0]]],
        "best": float(tot[order[-1]]), "best_start": d[starts[order[-1]]],
        "median": float(np.median(tot)),
        "p10": float(np.percentile(tot, 10)), "p90": float(np.percentile(tot, 90)),
        "loss_prob": float((tot < 0).mean()),
    }


def monte_carlo(tri: np.ndarray, years: float, initial: float, monthly: float, n_sims: int = 1000,
                block: int = 20, lookback_years: float | None = None, seed: int = 7,
                step_up: float = 0.0) -> dict:
    """未來可能的獲益範圍（區塊自助法 block bootstrap）。

    從歷史日報酬裡「一段一段（每段 block 天）隨機抽」拼出很多條可能的未來路徑；
    一段一段抽是為了保留「連續大跌 / 連續上漲」這種真實市場的黏性。
    不是預言：它假設未來的漲跌「性格」跟過去差不多。
    """
    tri = np.asarray(tri, dtype=float)
    lr = np.diff(np.log(tri))
    lr = lr[np.isfinite(lr)]
    if lookback_years:
        lr = lr[-int(lookback_years * 252):]
    if len(lr) < block * 3:
        raise ValueError("歷史資料太短，無法模擬（至少要半年以上）")
    months = max(1, int(round(years * 12)))
    days = months * 21
    n_blocks = int(np.ceil(days / block))
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, len(lr) - block, size=(n_sims, n_blocks))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(n_sims, -1)[:, :days]
    paths = lr[idx].astype(np.float32)                       # (sims, days)
    monthly_lr = paths.reshape(n_sims, months, 21).sum(axis=2)
    growth = np.exp(monthly_lr.astype(float))                 # (sims, months)
    value = np.full(n_sims, float(initial))
    vals = np.empty((n_sims, months + 1))
    vals[:, 0] = value
    invested = np.empty(months + 1)
    invested[0] = initial
    contrib = float(monthly)
    for m in range(months):
        cm = contrib * ((1 + step_up) ** (m // 12))
        value = (value + cm) * growth[:, m]
        vals[:, m + 1] = value
        invested[m + 1] = invested[m] + cm
    pcts = (5, 10, 25, 50, 75, 90, 95)
    bands = {p: np.percentile(vals, p, axis=0) for p in pcts}
    final = vals[:, -1]
    total_in = invested[-1]
    return {
        "months": np.arange(months + 1), "bands": bands, "invested": invested,
        "final": final, "total_in": total_in,
        "loss_prob": float((final < total_in).mean()) if total_in > 0 else float("nan"),
        "double_prob": float((final >= 2 * total_in).mean()) if total_in > 0 else float("nan"),
        "p": {p: float(np.percentile(final, p)) for p in pcts},
        "hist_cagr": float(np.exp(lr.mean() * 252) - 1),
        "hist_vol": float(lr.std() * np.sqrt(252)),
        "sample_years": len(lr) / 252,
    }
