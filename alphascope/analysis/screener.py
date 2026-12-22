"""每日觀察名單的篩選規則（純函式）。三種型態，規則寫死且全部攤在畫面上，不是黑盒子。

輸出是「符合條件的清單」加上理由與風險，不是買賣指令。
所有指標只用到資料最後一天以前的資料。
"""
from __future__ import annotations

import numpy as np

from alphascope.analysis import indicators as ind

LISTS = {
    "trend": ("趨勢偏強", "收盤在月線、季線、半年線之上且均線依序排列，近三個月上漲，RSI 45–75（還沒過熱）。"),
    "pullback": ("多頭中回檔", "長期趨勢向上（在半年線上、季線往上），短線拉回：RSI 45 以下且靠近季線。"),
    "breakout": ("放量創新高", "收盤創 60 日新高，成交量超過前 20 日均量 1.5 倍。"),
}
MIN_BARS = 130
PICKS_PER_LIST = 8


def features(close, volume) -> dict | None:
    """從一年日 K 算出篩選要用的數字；資料不足或有異常跳動回傳 None。"""
    c = np.asarray(close, float)
    v = np.asarray(volume, float)
    if len(c) < MIN_BARS or not np.all(np.isfinite(c[-MIN_BARS:])):
        return None
    r = np.diff(c[-MIN_BARS:]) / c[-MIN_BARS:-1]
    if np.abs(r).max() > 0.11:        # 超過漲跌幅限制：資料錯誤或減資 / 分割沒調整，指標不可信
        return None
    ma = {n: ind.sma(c, n) for n in (20, 60, 120)}
    avg_v = float(v[-21:-1].mean())
    return {
        "close": float(c[-1]), "chg_pct": float(c[-1] / c[-2] - 1),
        "ma20": float(ma[20][-1]), "ma60": float(ma[60][-1]), "ma120": float(ma[120][-1]),
        "ma60_up": bool(ma[60][-1] > ma[60][-11]),
        "rsi": float(ind.rsi(c, 14)[-1]),
        "r3m": float(c[-1] / c[-64] - 1),
        "from_high60": float(c[-1] / c[-60:].max() - 1),
        "new_high60": bool(c[-1] >= c[-61:-1].max()),
        "vol_ratio": float(v[-1] / avg_v) if avg_v > 0 else 0.0,
        "vol_ann": float(np.std(r[-20:], ddof=1) * np.sqrt(252)),
    }


def match(f: dict) -> dict[str, float]:
    """回傳符合的清單 -> 分數（同清單內排序用，越高越前面）。"""
    out = {}
    c = f["close"]
    if c > f["ma20"] > f["ma60"] > f["ma120"] and f["r3m"] > 0 and 45 <= f["rsi"] <= 75 and f["from_high60"] > -0.10:
        out["trend"] = f["r3m"] / max(f["vol_ann"], 0.1)          # 漲得穩的排前面
    if c > f["ma120"] and f["ma60_up"] and f["rsi"] < 45 and (abs(c / f["ma60"] - 1) <= 0.06 or c < f["ma20"]):
        out["pullback"] = (45 - f["rsi"]) / 45 - abs(c / f["ma60"] - 1)
    if f["new_high60"] and f["vol_ratio"] >= 1.5 and f["rsi"] < 85:
        out["breakout"] = min(f["vol_ratio"], 5.0)
    return out


def reasons(key: str, f: dict, inst: tuple[float, float] | None, inst_days: int) -> list[str]:
    c = f["close"]
    if key == "trend":
        out = [f"股價在月線、季線、半年線之上，均線依序排列", f"近三個月 {f['r3m']:+.0%}，RSI {f['rsi']:.0f}"]
    elif key == "pullback":
        out = [f"長期仍在半年線上、季線往上", f"短線拉回：RSI {f['rsi']:.0f}，距季線 {c / f['ma60'] - 1:+.1%}"]
    else:
        out = [f"收盤創 60 日新高", f"成交量是前 20 日均量的 {f['vol_ratio']:.1f} 倍"]
    if inst:
        foreign, trust = inst
        span = "當日" if inst_days <= 1 else f"近 {inst_days} 日"
        for who, shares in (("外資", foreign), ("投信", trust)):
            if shares >= 100_000:          # 100 張以上才提
                out.append(f"{who}{span}買超 {shares / 1000:,.0f} 張")
    return out


def risks(f: dict, val: dict | None, inst: tuple[float, float] | None) -> list[str]:
    out = []
    if f["vol_ann"] >= 0.45:
        out.append(f"波動大（年化 {f['vol_ann']:.0%}），一天上下幾個百分點很常見")
    if f["rsi"] >= 70:
        out.append(f"RSI {f['rsi']:.0f}，短線偏熱")
    if f.get("r3m", 0) >= 1.0:
        out.append(f"三個月已經漲了 {f['r3m']:.0%}，漲多之後回落通常又快又深")
    if f["chg_pct"] >= 0.07:
        out.append(f"今天已大漲 {f['chg_pct']:+.1%}，追高風險高")
    if val and val.get("per") and val["per"] > 40:
        out.append(f"本益比 {val['per']:.0f}，價格反映了很高的期待")
    if inst and inst[0] + inst[1] <= -500_000:
        out.append(f"外資＋投信合計賣超 {-(inst[0] + inst[1]) / 1000:,.0f} 張")
    return out


def screen(candidates: list[dict], history: dict[str, tuple], inst: dict[str, tuple], inst_days: dict[str, int],
           valuations: dict[str, dict], per_list: int = PICKS_PER_LIST) -> dict[str, list[dict]]:
    """candidates：全市場行情列；history：{id: (close陣列, volume陣列)}。"""
    out = {k: [] for k in LISTS}
    for s in candidates:
        h = history.get(s["id"])
        f = features(*h) if h else None
        if f is None:
            continue
        i = inst.get(s["id"])
        for key, score in match(f).items():
            if i and i[0] + i[1] > 0:
                score += 0.1
            out[key].append({"id": s["id"], "name": s["name"], "market": s["market"], "score": float(score),
                             "close": f["close"], "chg_pct": f["chg_pct"], "rsi": f["rsi"], "r3m": f["r3m"],
                             "reasons": reasons(key, f, i, inst_days.get(s["id"], 1)),
                             "risks": risks(f, valuations.get(s["id"]), i)})
    for key in out:
        out[key] = sorted(out[key], key=lambda x: -x["score"])[:per_list]
    return out
