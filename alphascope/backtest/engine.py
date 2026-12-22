"""回測引擎（只做多、全進全出、整數股含零股）。

時序規則（防止偷看未來）：
  第 t 天收盤後，策略根據「第 t 天收盤以前」的資料決定 target[t]（要不要持有）；
  實際下單在第 t+1 天「開盤價」成交（再加滑價）。所以策略永遠拿不到隔天的資訊。

股利：除息日那天開盤前仍持有的股數，可以領到現金股利（實際入帳約晚一個月，這裡簡化成當天入帳）。
"""
from __future__ import annotations

import numpy as np

from alphascope.backtest.costs import CostModel
from alphascope.data.prices import PriceData


def run(pd: PriceData, target: np.ndarray, capital: float = 100_000, costs: CostModel | None = None,
        kind: str = "stock", start: int = 0) -> dict:
    """target：每天收盤後的目標部位（0 / 1，NaN 當 0）。start：從第幾根 K 棒開始允許交易。"""
    costs = costs or CostModel()
    n = len(pd)
    tgt = np.nan_to_num(np.asarray(target, dtype=float), nan=0.0)
    div = pd.dividend_array()
    o, c = pd.open, pd.close
    cash, shares = float(capital), 0
    equity = np.empty(n)
    held = np.zeros(n, dtype=bool)
    trades, fees_total, tax_total, div_total = [], 0.0, 0.0, 0.0
    entry = None
    for i in range(n):
        # 1) 除息：開盤前持有的股數領股利
        if shares and div[i] > 0:
            got = shares * div[i]
            cash += got
            div_total += got
            if entry is not None:
                entry["div"] += got
        # 2) 依「前一天收盤」的決定，今天開盤執行
        want = tgt[i - 1] > 0.5 if i - 1 >= start else False
        px = o[i] if o[i] > 0 else c[i]
        if want and shares == 0 and i >= start + 1:
            bp = costs.buy_price(px)
            k = costs.max_shares(cash, px)
            if k > 0:
                amt = k * bp
                fee = costs.fee(amt, k)
                cash -= amt + fee
                shares = k
                fees_total += fee
                entry = {"entry_i": i, "entry_date": pd.dates[i], "entry_px": bp, "shares": k,
                         "cost": amt + fee, "div": 0.0}
        elif not want and shares > 0:
            sp = costs.sell_price(px)
            amt = shares * sp
            fee, tax = costs.fee(amt, shares), costs.tax(amt, kind)
            cash += amt - fee - tax
            fees_total += fee
            tax_total += tax
            if entry is not None:
                proceeds = amt - fee - tax + entry["div"]
                trades.append({**entry, "exit_i": i, "exit_date": pd.dates[i], "exit_px": sp,
                               "ret": proceeds / entry["cost"] - 1, "days": i - entry["entry_i"]})
            shares, entry = 0, None
        held[i] = shares > 0
        equity[i] = cash + shares * c[i]
    open_trade = None
    if entry is not None and shares > 0:
        val = shares * costs.sell_price(c[-1])
        val -= costs.fee(val, shares) + costs.tax(val, kind)
        open_trade = {**entry, "exit_i": n - 1, "exit_date": pd.dates[-1], "exit_px": c[-1],
                      "ret": (val + entry["div"]) / entry["cost"] - 1, "days": n - 1 - entry["entry_i"],
                      "open": True}
    active = slice(start, n)
    return {
        "dates": pd.dates, "equity": equity, "held": held, "trades": trades, "open_trade": open_trade,
        "fees": fees_total, "tax": tax_total, "dividends": div_total, "capital": capital,
        "exposure": float(held[active].mean()) if n > start else 0.0, "start": start,
    }


def fast_returns(pd: PriceData, target: np.ndarray, cost_rate: float) -> np.ndarray:
    """向量化近似回測：回傳每日報酬（給參數熱圖、隨機對照這種要跑上百次的場合）。

    跟 run() 用同一套時序（t 收盤決定、t+1 開盤成交），但用比例計算、成本攤成每邊 cost_rate/2，
    不處理整股與最低手續費。只拿來「互相比較」，不拿來顯示實際金額。
    """
    n = len(pd)
    o, c = pd.open, pd.close
    o = np.where(o > 0, o, c)
    div = pd.dividend_array()
    p = np.zeros(n)
    tgt = np.nan_to_num(np.asarray(target, dtype=float), nan=0.0) > 0.5
    p[1:] = tgt[:-1]                         # p[t] = 第 t 天是否持有（開盤執行前一天的決定）
    prev = np.concatenate([[0.0], p[:-1]])
    c_prev = np.concatenate([[c[0]], c[:-1]])
    r = np.zeros(n)
    hold = (p == 1) & (prev == 1)
    enter = (p == 1) & (prev == 0)
    exit_ = (p == 0) & (prev == 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(hold, (c + div) / c_prev - 1, r)
        r = np.where(enter, c / o - 1 - cost_rate / 2, r)
        r = np.where(exit_, (o + div) / c_prev - 1 - cost_rate / 2, r)
    return np.nan_to_num(r)


def equity_from_returns(r: np.ndarray, start_value: float = 1.0) -> np.ndarray:
    return start_value * np.cumprod(1 + np.asarray(r, dtype=float))
