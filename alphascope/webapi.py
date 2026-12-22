"""網頁版的計算入口：瀏覽器（Pyodide）抓好 FinMind 原始資料後丟進來，算完回傳 JSON 字串。

跟桌面版共用同一套 adjust / indicators / insights / analog / invest，兩邊數字才會一致。
只能依賴 numpy 與純 Python 模組（不可 import sqlite3、urllib、Qt）。打包清單見 tools/export_web.py。
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict

import numpy as np

from alphascope import glossary
from alphascope.analysis import analog, fundamentals as fd, indicators as ind, insights
from alphascope.backtest import invest
from alphascope.backtest.costs import CostModel
from alphascope.data import adjust
from alphascope.data.prices import PriceData

CHART_BARS = 1250                     # 走勢圖最多 5 年
SERIES_POINTS = 400                   # 試算曲線抽樣點數（手機畫得動）
ANALOG_HORIZONS = {5: "1 週", 20: "1 個月", 60: "3 個月", 120: "半年"}
TERMS = ["candle", "hi52", "change_pct", "yield", "per", "pbr", "volatility", "margin", "institutional", "revenue",
         "analog", "win_rate", "percentile", "benchmark", "ex_dividend", "adjusted_price", "dca", "total_return",
         "xirr", "dividend", "drawdown", "monte_carlo", "rolling", "ma", "trend", "rsi", "volume", "kd", "macd"]


def kind_of(sid: str) -> str:
    return "etf" if sid.startswith("00") else "stock"


def clean(obj):
    """轉成合法 JSON：NaN / Inf -> null，numpy 型別 -> Python 型別。"""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [clean(v) for v in obj.tolist()]
    if isinstance(obj, np.generic):
        return clean(obj.item())
    return obj


def _dumps(obj) -> str:
    return json.dumps(clean(obj), ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def prepare(sid: str, raw: dict) -> PriceData:
    """FinMind 原始列 -> 調整過股數的日 K（跟 DataService.load_prices 同一套算法）。"""
    rows = adjust.parse_finmind_prices(raw.get("price") or [])
    if len(rows) < 30:
        raise ValueError("這個代號的價格資料太少（代號打錯、剛上市，或資料源沒有）")
    rows = list({r[0]: r for r in rows}.values())
    cash, factor = adjust.parse_dividend_result(raw.get("dividend") or [])
    factor += adjust.parse_split_price(raw.get("split") or [])
    dates, o, h, l, c, v = (list(x) for x in zip(*rows))
    ao, ah, al, ac, av, cash_adj, applied = adjust.apply_events(
        dates, o, h, l, c, v, sorted(dict(cash).items()), sorted(dict(factor).items()), kind=kind_of(sid))
    return PriceData(sid, dates, ao, ah, al, ac, av, cash_adj, applied)


def _terms() -> dict:
    out = {}
    for tid in TERMS:
        t = glossary.get(tid)
        if t:
            out[tid] = {"name": t.name, "short": t.short, "analogy": t.analogy, "pitfall": t.pitfall}
    return out


def _hist(values: np.ndarray, base: np.ndarray | None = None, bins: int = 30) -> dict:
    """直方圖（比例）。範圍取 1%～99%，極端值併到最邊邊那一格。"""
    pool = values if base is None else np.concatenate([values, base])
    lo, hi = np.percentile(pool, [1, 99])
    if hi - lo < 1e-9:
        lo, hi = lo - 0.01, hi + 0.01
    edges = np.linspace(lo, hi, bins + 1)
    share = lambda a: np.histogram(np.clip(a, lo, hi), edges)[0] / max(len(a), 1)
    return {"lo": float(lo), "hi": float(hi), "values": share(values), "base": None if base is None else share(base)}


def _analog(pd: PriceData, horizon: int) -> dict:
    res = analog.find_analogs(pd.close, pd.dates, horizon=horizon, high=pd.high)
    if not res.get("ok"):
        return {"ok": False, "reason": res.get("reason", "無法比對")}
    out = {k: res[k] for k in ("win_rate", "median", "p10", "p90", "base_win_rate", "base_median", "edge",
                               "current_features")}
    out.update(ok=True, count=len(res["returns"]), span=ANALOG_HORIZONS[horizon], verdict=analog.verdict(res),
               hist=_hist(res["returns"], res["base_returns"]))
    return out


def analyse(sid: str, raw_json: str) -> str:
    raw = json.loads(raw_json)
    pd = prepare(sid, raw)
    kind = kind_of(sid)
    c = pd.close
    tail = slice(max(0, len(pd) - CHART_BARS), None)
    chart = {"dates": list(pd.dates[tail])}
    for k, arr in (("o", pd.open), ("h", pd.high), ("l", pd.low), ("c", c), ("v", pd.volume),
                   ("ma20", ind.sma(c, 20)), ("ma60", ind.sma(c, 60)), ("ma240", ind.sma(c, 240))):
        chart[k] = np.round(arr[tail], 2)
    dates = pd.dates.astype(str)
    divs = []
    for d, amt in reversed(pd.dividends[-24:]):
        i = int(np.searchsorted(dates, str(d)))
        px = c[i - 1] if 0 < i <= len(c) else float("nan")
        divs.append({"date": str(d), "amount": amt, "yield": amt / px if px else float("nan")})
    why = {"event": "分割 / 配股（官方參考價）", "gap": "自動偵測的跳空（減資等）"}
    return _dumps({
        "sid": sid, "kind": kind, "bars": len(pd), "first_date": str(pd.dates[0]),
        "snap": insights.snapshot(pd),
        "vol": ind.last_valid(ind.volatility(c, 20)),
        "chart": chart,
        "health": [asdict(i) for i in insights.build(pd, kind)],
        "analog": {h: _analog(pd, h) for h in ANALOG_HORIZONS},
        "valuation": fd.valuation(raw.get("per") or []),
        "margin": fd.margin(raw.get("margin") or []),
        "inst": fd.institutional(raw.get("inst") or []),
        "revenue": fd.revenue_table(raw.get("revenue") or []),
        "dividends": divs,
        "splits": [{"date": str(e[0]), "factor": e[1], "why": why.get(e[2] if len(e) > 2 else "", "")}
                   for e in reversed(pd.splits[-12:])],
        "terms": _terms(),
    })


def _thin(n: int) -> np.ndarray:
    """抽樣用的索引：最多 SERIES_POINTS 點，一定包含頭尾。"""
    return np.unique(np.linspace(0, n - 1, min(n, SERIES_POINTS)).round().astype(int))


def calculate(sid: str, raw_json: str, params_json: str) -> str:
    """params：mode（dca / lump / both）、initial、monthly、day、start、reinvest、step_up(%)、
    future(年)、hold(年)、discount（手續費折數，10 = 不打折）。"""
    pd = prepare(sid, json.loads(raw_json))
    p = json.loads(params_json)
    kind = kind_of(sid)
    mode = p.get("mode", "dca")
    dca = mode in ("dca", "both")
    plan = invest.InvestPlan(
        initial=float(p.get("initial") or 0) if mode in ("lump", "both") else 0.0,
        monthly=float(p.get("monthly") or 0) if dca else 0.0,
        day=int(p.get("day") or 6), start=str(p.get("start") or ""), reinvest=bool(p.get("reinvest", True)),
        step_up=float(p.get("step_up") or 0) / 100 if dca else 0.0)
    if plan.initial <= 0 and plan.monthly <= 0:
        raise ValueError("請輸入投入金額")
    costs = CostModel()
    costs.discount = min(1.0, max(0.05, float(p.get("discount") or 10) / 10))
    future = min(30, max(1, int(p.get("future") or 10)))
    hold = min(20, max(1, int(p.get("hold") or 5)))

    sim = invest.simulate(pd, plan, costs, kind)
    idx = _thin(len(sim["dates"]))
    past = {k: sim[k] for k in ("total_in", "final", "profit", "return", "xirr", "fees", "dividends", "buys",
                                "shares_final", "worst_gain", "worst_date", "years")}
    past.update(start=str(sim["dates"][0]), end=str(sim["dates"][-1]),
                dates=list(sim["dates"][idx]), value=np.round(sim["value"][idx]),
                invested=np.round(sim["invested"][idx]))
    tri = ind.total_return_index(pd.close, pd.dividend_array())

    try:
        mc = invest.monte_carlo(tri, future, plan.initial, plan.monthly, step_up=plan.step_up)
        fut = {k: mc[k] for k in ("total_in", "loss_prob", "double_prob", "hist_cagr", "hist_vol", "sample_years")}
        fut.update(ok=True, years=future, p={k: mc["p"][k] for k in (10, 50, 90)}, months=mc["months"],
                   bands={k: np.round(v) for k, v in mc["bands"].items()}, invested=np.round(mc["invested"]))
    except ValueError as e:
        fut = {"ok": False, "reason": str(e)}

    lump = invest.rolling_outcomes(tri, pd.dates, hold, monthly=False)
    regular = invest.rolling_outcomes(tri, pd.dates, hold, monthly=True)
    ro, other = (regular, lump) if plan.monthly > 0 and plan.initial <= 0 else (lump, regular)
    if ro.get("n"):
        stress = {k: ro[k] for k in ("n", "monthly", "worst", "worst_start", "best", "best_start", "median",
                                     "loss_prob")}
        stress.update(ok=True, hold=hold, hist=_hist(ro["total"]))
        if other.get("n"):
            stress["other"] = {k: other[k] for k in ("worst", "loss_prob")}
    else:
        stress = {"ok": False, "reason": f"歷史資料不足 {hold} 年，請把持有年數調短。"}
    return _dumps({"sid": sid, "plan": {"initial": plan.initial, "monthly": plan.monthly, "day": plan.day,
                                        "reinvest": plan.reinvest},
                   "past": past, "future": fut, "stress": stress, "terms": _terms()})
