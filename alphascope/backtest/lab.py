"""策略實驗室的計算流程。桌面版（ui/pages/lab_page.py）與網頁版（webapi.lab_run）共用，兩邊數字才會一致。
只能依賴 numpy（網頁版在瀏覽器裡執行）。"""
from __future__ import annotations

import numpy as np

from alphascope.analysis import indicators as ind
from alphascope.backtest import engine, guards, metrics
from alphascope.backtest.costs import CostModel
from alphascope.backtest.strategies import Strategy
from alphascope.data.prices import PriceData

MIN_BARS = 120                      # 開始日期之後至少要有半年


def run(prices: PriceData, strat: Strategy, params: dict, start_date: str, capital: float,
        costs: CostModel, kind: str) -> dict:
    full = strat.defaults() | params
    if not guards.valid_params(full):
        raise ValueError("參數不合理：短天期要小於長天期、買進門檻要低於賣出門檻")
    warm = strat.warmup(full)
    s_req = int(np.searchsorted(prices.dates.astype(str), start_date))
    pre = max(0, s_req - warm)                        # 往前多留 warmup 天讓指標算好
    sub = prices.slice(pre)
    s0 = min(len(sub) - 1, max(warm, s_req - pre))
    if len(sub) - s0 < MIN_BARS:
        raise ValueError("開始日期之後的資料不到半年，請把開始日期往前調")
    pos = strat.signal(sub, params)
    r = engine.run(sub, pos, capital, costs, kind, start=s0)
    sm = metrics.summarize(sub.dates[s0:], r["equity"][s0:], r["trades"], r["exposure"])
    bh = engine.run(sub, np.ones(len(sub)), capital, costs, kind, start=s0)
    bh_sm = metrics.summarize(sub.dates[s0:], bh["equity"][s0:], bh["trades"], bh["exposure"])
    rate = costs.round_trip_rate(kind)
    rnd = guards.random_baseline(sub, pos, rate, s0) if strat.id != "buy_hold" else {"ok": False}
    oos = guards.out_of_sample(sub, strat, params, rate)
    sens = None
    if len(strat.params) >= 2:
        sens = guards.sensitivity(sub, strat, params, rate, strat.params[0].key, strat.params[1].key)
    return {"sub": sub, "s0": s0, "strat": strat, "params": full, "result": r, "summary": sm,
            "bh": bh, "bh_summary": bh_sm, "random": rnd, "oos": oos, "sens": sens,
            "warnings": guards.review(sm, bh_sm, rnd, oos, sens)}


def overlays(strat: Strategy, params: dict, close: np.ndarray) -> list[tuple[str, np.ndarray, str]]:
    """買賣點圖上要疊的指標線：(名稱, 數列, 色票代號)。"""
    if strat.id == "ma_cross":
        return [(f"MA{int(params['fast'])}", ind.sma(close, int(params["fast"])), "LINE0"),
                (f"MA{int(params['slow'])}", ind.sma(close, int(params["slow"])), "LINE1")]
    if strat.id == "trend":
        return [(f"MA{int(params['n'])}", ind.sma(close, int(params["n"])), "LINE1")]
    if strat.id == "blocks":                              # 畫出條件裡用到的均線
        spans = sorted({int(v) for k, v in params.items() if k.endswith(("fast", "slow"))})
        return [(f"MA{n}", ind.sma(close, n), f"LINE{i}") for i, n in zip((0, 1, 3), spans)]
    if strat.id == "bollinger":
        mid, up, dn = ind.bollinger(close, int(params["n"]), params["k"])
        return [("中軌", mid, "LINE1"), ("上軌", up, "LINE3"), ("下軌", dn, "LINE3")]
    return []
