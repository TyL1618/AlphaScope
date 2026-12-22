"""回測防呆：自動找出「這個好看的結果可能只是運氣」的跡象，用白話警告。

量化回測最常見的自我欺騙：
1. 樣本太少：只交易 5 次，賺錢可能純屬巧合。
2. 過度擬合：把參數調到剛好吻合過去，換一段時間就失靈 -> 樣本外測試 + 參數熱圖。
3. 運氣：隨機亂買亂賣也可能賺 -> 隨機對照（同樣的持有天數，隨機挑進出時間）。
4. 前視偏差：用到未來資料 -> 引擎設計上已杜絕（收盤決定、隔天開盤成交），這裡只列出說明。
5. 倖存者偏差：只回測「現在還活著」的股票 -> 本平台的股票清單只有現存股票，提醒使用者。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from alphascope.backtest import engine
from alphascope.backtest.metrics import TRADING_DAYS
from alphascope.backtest.strategies import Strategy
from alphascope.data.prices import PriceData


@dataclass
class Warning_:
    level: str      # "danger" / "warn" / "good" / "info"
    title: str
    text: str
    term: str = ""


def _ann(r: np.ndarray) -> float:
    r = np.asarray(r, dtype=float)
    if len(r) < 2:
        return float("nan")
    g = np.prod(1 + r)
    return g ** (TRADING_DAYS / len(r)) - 1 if g > 0 else -1.0


def _segments(pos: np.ndarray) -> list[tuple[int, int]]:
    """把 0/1 部位切成 (值, 長度) 的連續段。"""
    segs, cur, length = [], int(pos[0]) if len(pos) else 0, 0
    for v in pos.astype(int):
        if v == cur:
            length += 1
        else:
            segs.append((cur, length))
            cur, length = v, 1
    if length:
        segs.append((cur, length))
    return segs


def valid_params(p: dict) -> bool:
    """快線要比慢線短、買進門檻要比賣出門檻低（均線交叉、MACD、RSI、KD 共用）。"""
    for k in p:                                   # 積木策略的參數名稱有前綴，例如 entry0_fast
        if k.endswith("fast") and k[:-4] + "slow" in p and p[k] >= p[k[:-4] + "slow"]:
            return False
    if "low" in p and "high" in p and p["low"] >= p["high"]:
        return False
    return True


def random_baseline(pd: PriceData, pos: np.ndarray, cost_rate: float, start: int,
                    n_sims: int = 300, seed: int = 11) -> dict:
    """隨機對照：把策略的「持有段 / 空手段」長度打亂重排，等於「一樣的持有時間、一樣的交易次數，但進出時間亂挑」。
    看策略的年化報酬贏過幾 % 的隨機版本。"""
    p = np.nan_to_num(pos[start:], nan=0.0) > 0.5
    sub = pd.slice(start)
    real = _ann(engine.fast_returns(sub, p.astype(float), cost_rate))
    segs = _segments(p)
    holds = [l for v, l in segs if v == 1]
    flats = [l for v, l in segs if v == 0]
    if len(holds) < 2:
        return {"ok": False}
    rng = np.random.default_rng(seed)
    sims = np.empty(n_sims)
    n = len(p)
    for k in range(n_sims):
        h = rng.permutation(holds)
        f = rng.permutation(flats) if flats else np.array([], dtype=int)
        arr = np.zeros(n)
        i, fi = 0, 0
        lead = int(f[0]) if len(f) else 0
        i = lead if rng.random() < 0.5 else 0
        fi = 1 if i else 0
        for hl in h:
            arr[i:i + hl] = 1.0
            i += hl
            if fi < len(f):
                i += int(f[fi])
                fi += 1
            if i >= n:
                break
        sims[k] = _ann(engine.fast_returns(sub, arr, cost_rate))
    sims = sims[np.isfinite(sims)]
    pct = float((sims < real).mean() * 100) if len(sims) else float("nan")
    return {"ok": True, "real": real, "sims": sims, "pct": pct,
            "median": float(np.median(sims)) if len(sims) else float("nan")}


def out_of_sample(pd: PriceData, strat: Strategy, params: dict, cost_rate: float, split: float = 0.7) -> dict:
    """樣本內 / 樣本外：前 70% 當「調參數用的過去」，後 30% 當「沒看過的未來」，比較兩段表現。"""
    n = len(pd)
    cut = int(n * split)
    warm = strat.warmup(strat.defaults() | params)
    if cut - warm < 120 or n - cut < 120:
        return {"ok": False}
    pos = strat.signal(pd, params)
    r = engine.fast_returns(pd, pos, cost_rate)
    bh = engine.fast_returns(pd, np.ones(n), cost_rate)
    return {"ok": True, "cut_date": str(pd.dates[cut]),
            "in": _ann(r[warm:cut]), "out": _ann(r[cut:]),
            "bh_in": _ann(bh[warm:cut]), "bh_out": _ann(bh[cut:])}


def sensitivity(pd: PriceData, strat: Strategy, params: dict, cost_rate: float,
                kx: str, ky: str, nx: int = 9, ny: int = 9) -> dict:
    """參數熱圖：兩個參數各取一排值，全部組合都跑一遍，看年化報酬怎麼變。
    好策略應該是一大片「還不錯」的區域；只有一個格子特別亮 = 孤峰 = 很可能是過度擬合。"""
    spec = {p.key: p for p in strat.params}
    px, py = spec[kx], spec[ky]

    def axis(p, center, k):
        lo, hi = p.lo, p.hi
        span = (hi - lo)
        vals = np.linspace(max(lo, center - span * 0.35), min(hi, center + span * 0.35), k)
        if p.is_int:
            vals = np.unique(np.round(vals).astype(int))
        return vals

    base = strat.defaults() | params
    xs, ys = axis(px, base[kx], nx), axis(py, base[ky], ny)
    grid = np.full((len(ys), len(xs)), np.nan)
    for iy, vy in enumerate(ys):
        for ix, vx in enumerate(xs):
            pr = dict(base)
            pr[kx], pr[ky] = vx, vy
            if not valid_params(pr):
                continue
            warm = strat.warmup(pr)
            pos = strat.signal(pd, pr)
            grid[iy, ix] = _ann(engine.fast_returns(pd, pos, cost_rate)[warm:])
    finite = grid[np.isfinite(grid)]
    cur = None
    try:
        cx = int(np.argmin(np.abs(xs - base[kx])))
        cy = int(np.argmin(np.abs(ys - base[ky])))
        cur = (cx, cy)
    except Exception:
        pass
    return {"xs": xs, "ys": ys, "grid": grid, "kx": kx, "ky": ky,
            "lx": px.label, "ly": py.label, "current": cur,
            "share_positive": float((finite > 0).mean()) if len(finite) else float("nan"),
            "spread": float(np.nanmax(finite) - np.nanmedian(finite)) if len(finite) else float("nan")}


def review(summary: dict, bh_summary: dict, rnd: dict, oos: dict, sens: dict | None) -> list[Warning_]:
    """把各項檢查變成白話警告清單（嚴重的排前面）。"""
    w: list[Warning_] = []
    n_tr = summary.get("n_trades", 0)
    yrs = summary.get("years", 0)
    if yrs < 3:
        w.append(Warning_("danger", "回測期間太短", f"只有 {yrs:.1f} 年資料，可能剛好遇到單一種行情（例如一路多頭）。至少看 5 年以上、最好包含一次大跌。", "backtest"))
    if 0 < n_tr < 10:
        w.append(Warning_("danger", "交易次數太少", f"只交易了 {n_tr} 次。樣本這麼少，賺或賠都很可能是運氣，不能當成策略有效的證據。", "sample_size"))
    elif n_tr >= 10 and n_tr < 30:
        w.append(Warning_("warn", "交易次數偏少", f"交易 {n_tr} 次，統計上還不夠穩，結論要打折。", "sample_size"))
    c, bc = summary.get("cagr", float("nan")), bh_summary.get("cagr", float("nan"))
    if c == c and bc == bc:
        if c < bc:
            w.append(Warning_("warn", "輸給「買進持有」", f"策略年化 {c:.1%}，什麼都不做抱著反而有 {bc:.1%}。多數花俏策略都打不贏這條線，這很正常，也很重要。", "benchmark"))
        else:
            dd, bdd = summary.get("mdd", 0), bh_summary.get("mdd", 0)
            w.append(Warning_("good", "贏過買進持有", f"年化 {c:.1%} 對 {bc:.1%}；最大回撤 {dd:.0%} 對 {bdd:.0%}。接著看下面的隨機對照與樣本外測試，確認不是運氣。", "benchmark"))
    if rnd.get("ok"):
        p = rnd["pct"]
        if p >= 90:
            w.append(Warning_("good", "隨機對照：明顯勝出", f"贏過 {p:.0f}% 的「隨機進出」版本，進出時機看起來真的有用。", "random_test"))
        elif p >= 60:
            w.append(Warning_("warn", "隨機對照：小幅勝出", f"只贏過 {p:.0f}% 的隨機版本，優勢不明顯，可能只是運氣好。", "random_test"))
        else:
            w.append(Warning_("danger", "隨機對照：跟亂買差不多", f"只贏過 {p:.0f}% 的隨機版本，進出時機沒有比亂挑好。", "random_test"))
    if oos.get("ok"):
        i, o = oos["in"], oos["out"]
        if i == i and o == o:
            if i > 0 and o < i * 0.4:
                w.append(Warning_("danger", "樣本外明顯失靈", f"{oos['cut_date']} 以前年化 {i:.1%}，之後只剩 {o:.1%}。典型的過度擬合症狀：對過去很準、對未來不準。", "out_of_sample"))
            elif o < i * 0.7:
                w.append(Warning_("warn", "樣本外表現變差", f"前段年化 {i:.1%}、後段 {o:.1%}，有退化跡象。", "out_of_sample"))
            else:
                w.append(Warning_("good", "樣本外表現穩定", f"前段年化 {i:.1%}、後段（沒參與調整的資料）{o:.1%}，沒有明顯退化。", "out_of_sample"))
    if sens:
        sp = sens.get("share_positive", float("nan"))
        if sp == sp:
            if sp < 0.5:
                w.append(Warning_("danger", "參數很敏感", f"附近的參數組合只有 {sp:.0%} 是賺錢的。參數稍微一動就失效，很可能是過度擬合。", "overfitting"))
            elif sp < 0.8:
                w.append(Warning_("warn", "參數有點敏感", f"附近的參數組合有 {sp:.0%} 是賺錢的，穩定度普通。", "overfitting"))
            else:
                w.append(Warning_("good", "參數穩定", f"附近 {sp:.0%} 的參數組合都賺錢，不是剛好調出來的孤峰。", "overfitting"))
    w.append(Warning_("info", "已防止偷看未來", "所有訊號都在收盤後才決定、隔天開盤才成交，回測不會用到當下還不知道的資訊。", "lookahead"))
    w.append(Warning_("info", "倖存者偏差提醒", "股票清單只有「現在還在交易」的公司；下市、被併購的股票不在裡面，所以回測整體會偏樂觀。", "survivorship"))
    order = {"danger": 0, "warn": 1, "good": 2, "info": 3}
    w.sort(key=lambda x: order.get(x.level, 9))
    return w
