"""網頁版的計算入口：瀏覽器（Pyodide）抓好 FinMind 原始資料後丟進來，算完回傳 JSON 字串。

跟桌面版共用同一套 adjust / indicators / insights / analog / invest，兩邊數字才會一致。
只能依賴 numpy 與純 Python 模組（不可 import sqlite3、urllib、Qt）。打包清單見 tools/export_web.py。
"""
from __future__ import annotations

import datetime as dt
import json
import math
from dataclasses import asdict

import numpy as np

from alphascope import glossary
from alphascope.analysis import analog, digest, fundamentals as fd, indicators as ind, insights, paper, portfolio, reach
from alphascope.backtest import blocks, guards, invest, lab, strategies
from alphascope.backtest.costs import CostModel
from alphascope.data import adjust
from alphascope.data.prices import PriceData

CHART_BARS = 1250                     # 走勢圖最多 5 年
SERIES_POINTS = 400                   # 試算曲線抽樣點數（手機畫得動）
ANALOG_HORIZONS = {5: "1 週", 20: "1 個月", 60: "3 個月", 120: "半年"}
TERMS = ["candle", "hi52", "change_pct", "yield", "per", "pbr", "volatility", "margin", "institutional", "revenue",
         "analog", "win_rate", "percentile", "benchmark", "ex_dividend", "adjusted_price", "dca", "total_return",
         "xirr", "dividend", "drawdown", "monte_carlo", "rolling", "ma", "trend", "rsi", "volume", "kd", "macd",
         "backtest", "sharpe", "cagr", "exposure", "sample_size", "random_test", "out_of_sample", "overfitting",
         "lookahead", "survivorship", "concentration", "correlation", "beta", "value_at_risk", "stop_loss",
         "golden_cross", "breakout", "bollinger", "momentum", "mean_reversion", "buy_hold"]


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


def prepare(sid: str, raw: dict, min_rows: int = 30) -> PriceData:
    """FinMind 原始列 -> 調整過股數的日 K（跟 DataService.load_prices 同一套算法）。"""
    rows = adjust.parse_finmind_prices(raw.get("price") or [])
    if len(rows) < min_rows:
        raise ValueError("這個代號的價格資料太少（代號打錯、剛上市，或資料源沒有）")
    rows = list({r[0]: r for r in rows}.values())
    cash, factor = adjust.parse_dividend_result(raw.get("dividend") or [])
    factor += adjust.parse_split_price(raw.get("split") or [])
    dates, o, h, l, c, v = (list(x) for x in zip(*rows))
    ao, ah, al, ac, av, cash_adj, applied = adjust.apply_events(
        dates, o, h, l, c, v, sorted(dict(cash).items()), sorted(dict(factor).items()), kind=kind_of(sid))
    return PriceData(sid, dates, ao, ah, al, ac, av, cash_adj, applied)


# ───────────── 多檔資料（模擬交易、持股體檢、績效追蹤共用） ─────────────
def _now() -> str:
    """台北時間（瀏覽器在哪個時區都一樣）。"""
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat()


def _costs(settings: dict) -> CostModel:
    """網頁版設定：discount 手續費幾折（10 = 原價）、min_fee 元、slippage %。"""
    return CostModel.from_settings({"fee_discount": float(settings.get("discount") or 10) / 10,
                                    "min_fee": settings.get("min_fee", 20),
                                    "odd_min_fee": settings.get("odd_min_fee", 1),
                                    "slippage": float(settings.get("slippage", 0.05)) / 100})


def _prices(raws: dict) -> dict:
    out = {}
    for sid, raw in raws.items():
        try:
            out[sid] = prepare(sid, raw, min_rows=1)
        except ValueError:
            pass
    return out


def _bench(rows: list[dict]) -> PriceData | None:
    """加權指數（FinMind 的 TAIEX），不做任何調整。"""
    parsed = adjust.parse_finmind_prices(rows or [])
    return PriceData("TAIEX", *(list(x) for x in zip(*parsed))) if parsed else None


def paper_run(state_json: str, raws_json: str, action_json: str, settings_json: str) -> str:
    """讀帳戶 → 成交掛單 → 執行一個動作 → 回傳新的帳戶內容與報告。state_json 空字串代表還沒開戶。"""
    action = json.loads(action_json or "{}")
    settings = json.loads(settings_json or "{}")
    kind_ = action.get("type", "")
    now = _now()
    if kind_ == "reset" or not state_json:
        state = paper.new_account(float(action.get("cash") or settings.get("cash0") or paper.DEFAULT_CASH), now)
    else:
        state = paper.load(state_json)
    raws = json.loads(raws_json or "{}")
    prices, bench, costs, note = _prices(raws.get("symbols") or {}), _bench(raws.get("bench")), _costs(settings), ""
    paper.settle(state, prices, costs)
    if kind_ == "place":
        sid = str(action["symbol"])
        pd = prices.get(sid)
        if pd is None or pd.empty:
            raise ValueError("抓不到這檔股票的價格，稍後再試")
        order = paper.place(state, symbol=sid, name=str(action.get("name") or sid), kind=kind_of(sid),
                            side=action["side"], shares=int(action.get("shares") or 0), ref_price=float(pd.close[-1]),
                            reason=str(action.get("reason") or ""), mood=str(action.get("mood") or ""), now=now,
                            costs=costs, prices=prices)
        note = f"已送出委託。{paper.eligible_date(order['placed'])} 起第一個交易日的開盤價成交。"
    elif kind_ == "cancel":
        paper.cancel(state, int(action["id"]))
        note = "已取消掛單。"
    elif kind_ == "review":
        paper.set_review(state, int(action["id"]), str(action.get("text") or ""))
        note = "檢討已存。"
    paper.settle(state, prices, costs)
    return _dumps({"state": paper.dump(state), "report": paper.report(state, prices, bench), "note": note,
                   "symbols": paper.symbols(state), "moods": paper.MOODS})


def portfolio_run(holdings_json: str, raws_json: str) -> str:
    """holdings：[{symbol, name, industry, shares, cost}]；raws：{symbols: {代號: 原始資料}, bench: TAIEX 列}。"""
    holdings = json.loads(holdings_json)
    raws = json.loads(raws_json)
    prices = _prices(raws.get("symbols") or {})
    res = portfolio.analyse([{**h, "pd": prices.get(h["symbol"])} for h in holdings], _bench(raws.get("bench")))
    res["failed"] = [h["symbol"] for h in holdings if h["symbol"] not in prices]
    res["warnings"] = portfolio.warnings(res)
    return _dumps(res)


def digest_text(picks_json: str, portfolio_json: str) -> str:
    """推播文字。portfolio_json：portfolio_run 的結果，不附持股就給 "null"。"""
    return _dumps({"text": digest.compose(json.loads(picks_json), json.loads(portfolio_json))})


def check_holdings(text: str) -> str:
    return _dumps(portfolio.load_holdings(text))


SETTING_KEYS = {"discount": (0.1, 10), "min_fee": (0, 100), "odd_min_fee": (0, 100), "slippage": (0, 2),
                "scale": (100, 150)}


def check_backup(text: str) -> str:
    """網頁版「全部備份」匯入前的檢查。只放行認得的欄位。"""
    try:
        data = json.loads(text)
        assert data["type"] == "alphascope-backup"
        settings = {k: float(data["settings"][k]) for k, (lo, hi) in SETTING_KEYS.items()
                    if k in data.get("settings", {}) and lo <= float(data["settings"][k]) <= hi}
        if "novice" in data.get("settings", {}):
            settings["novice"] = bool(data["settings"]["novice"])
    except (ValueError, KeyError, TypeError, AssertionError) as e:
        raise ValueError("這不是 AlphaScope 網頁版的備份檔，或內容已損壞") from e
    holdings = portfolio.load_holdings(text)
    state = paper.dump(paper.load(data["paper"])) if data.get("paper") else None
    saved = data.get("blocks") or []
    if not isinstance(saved, list):
        raise ValueError("備份裡的積木策略格式不對")
    return _dumps({"holdings": holdings, "paper": state, "settings": settings,
                   "blocks": [blocks.clean(s) for s in saved[:50]]})


def check_blocks(spec_json: str) -> str:
    """儲存積木策略前的檢查，回傳整理過的內容與白話描述。"""
    spec = blocks.clean(json.loads(spec_json))
    return _dumps({"spec": spec, "text": blocks.describe(spec)})


# ───────────── 策略實驗室 ─────────────
def lab_meta() -> str:
    """給網頁版長出策略選單與參數欄位。"""
    return _dumps({"strategies": [{"id": s.id, "name": s.name, "one_liner": s.one_liner, "logic": s.logic,
                                   "good_for": s.good_for, "weakness": s.weakness,
                                   "params": [asdict(p) for p in s.params]} for s in strategies.STRATEGIES],
                   "blocks": [{"id": k, "label": b.label, "term": b.term, "params": [asdict(p) for p in b.params]}
                              for k, b in blocks.BLOCKS.items()],
                   "presets": blocks.PRESETS,
                   "terms": _terms()})


def _markers(trades: list, idx: np.ndarray) -> list[dict]:
    """買賣點落在抽樣後的第幾格。"""
    out = []
    for t in trades:
        out.append({"i": int(np.searchsorted(idx, t["entry_i"])), "type": "buy"})
        if not t.get("open"):
            out.append({"i": int(np.searchsorted(idx, t["exit_i"])), "type": "sell"})
    return out


def lab_run(sid: str, raw_json: str, params_json: str) -> str:
    """params：strategy、params{}、start、capital、settings{discount, min_fee, slippage}。"""
    p = json.loads(params_json)
    strat = blocks.make(p.get("spec")) if p.get("strategy") == "blocks" else strategies.BY_ID.get(p.get("strategy") or "")
    if strat is None:
        raise ValueError("找不到這個策略")
    params = {}
    for prm in strat.params:
        v = float((p.get("params") or {}).get(prm.key, prm.default))
        params[prm.key] = min(prm.hi, max(prm.lo, v if math.isfinite(v) else prm.default))
    capital = float(p.get("capital") or 100_000)
    if not 10_000 <= capital <= 1e9:
        raise ValueError("初始資金要在 1 萬到 10 億之間")
    res = lab.run(prepare(sid, json.loads(raw_json)), strat, params, str(p.get("start") or "2005-01-01"),
                  capital, _costs(p.get("settings") or {}), kind_of(sid))
    sub, s0, r, sens, rnd = res["sub"], res["s0"], res["result"], res["sens"], res["random"]
    n = len(sub) - s0
    idx = _thin(n)
    trades = list(r["trades"]) + ([r["open_trade"]] if r.get("open_trade") else [])
    local = [{**t, "entry_i": t["entry_i"] - s0, "exit_i": t["exit_i"] - s0} for t in trades]
    bh_year = dict(res["bh_summary"].get("yearly", []))
    out = {
        "sid": sid, "strategy": strat.name, "dates": sub.dates[s0:][idx], "close": sub.close[s0:][idx],
        "equity": r["equity"][s0:][idx], "bh_equity": res["bh"]["equity"][s0:][idx],
        "overlays": [{"name": name, "color": color, "y": y[s0:][idx]}
                     for name, y, color in lab.overlays(strat, res["params"], sub.close)],
        "markers": _markers(local[-100:], idx),
        "summary": res["summary"], "bh_summary": res["bh_summary"], "fees": r["fees"], "tax": r["tax"],
        "exposure": r["exposure"], "warnings": [asdict(w) for w in res["warnings"]],
        "random": {"ok": False} if not rnd.get("ok") else
                  {"ok": True, "real": rnd["real"], "pct": rnd["pct"], "median": rnd["median"],
                   "hist": _hist(rnd["sims"])},
        "oos": res["oos"],
        "sens": None if not sens else {k: sens[k] for k in ("xs", "ys", "grid", "lx", "ly", "current",
                                                            "share_positive", "spread")},
        "trades": [{k: t.get(k) for k in ("entry_date", "entry_px", "exit_date", "exit_px", "days", "ret", "open")}
                   for t in reversed(trades[-100:])],
        "trade_total": len(trades),
        "years": [[y, v, bh_year.get(y)] for y, v in reversed(res["summary"].get("yearly", []))],
        "terms": _terms(),
    }
    return _dumps(out)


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
        "reach": reach.lookup(reach.load_table(), c),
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
    costs = _costs({**(p.get("settings") or {}), "discount": p.get("discount") or 10})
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
