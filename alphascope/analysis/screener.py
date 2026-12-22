"""每日觀察名單的篩選規則（純函式）。三種型態，規則寫死且全部攤在畫面上，不是黑盒子。

輸出是「符合條件的清單」加上理由與風險，不是買賣指令。
所有指標只用到資料最後一天以前的資料。
"""
from __future__ import annotations

import numpy as np

from alphascope.analysis import indicators as ind

LISTS = {
    "trend": ("趨勢偏強", "收盤在月線、季線、半年線之上且均線依序排列，近三個月上漲，RSI 45–75（還沒過熱），最新月營收比去年同月成長。"),
    "pullback": ("多頭中回檔", "長期趨勢向上（在半年線上、季線往上），短線拉回：RSI 45 以下且靠近季線。"),
    "breakout": ("放量創新高", "收盤創 60 日新高，成交量超過前 20 日均量 1.5 倍，RSI 85 以下。"),
}
# 名單出現之後怎麼看：觀察單位（型態性質的一般抓法，不是算出來的最佳天數）與失效價
PLANS = {
    "trend": ("中期型，以 1～3 個月為觀察單位，每週看一次", "季線"),
    "pullback": ("反彈型，約 1 個月內沒有轉強就重新評估", "半年線"),
    "breakout": ("短期型，突破後 1～4 週最關鍵", "突破價（前 60 日最高收盤）"),
}
# 各清單目前的規則版本：條件或排序一改就要 +1，追蹤紀錄才不會把新舊成績混在一起
RULES = {"trend": "v2", "pullback": "v1", "breakout": "v1"}
OLD_TREND = "trend_v1"      # 趨勢偏強的舊規則（不看營收）：不上畫面，只記錄下來跟新規則對照
TITLES = {"trend": "趨勢偏強 v2", "pullback": "多頭中回檔", "breakout": "放量創新高", OLD_TREND: "趨勢偏強 v1"}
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
        "prior_high60": float(c[-61:-1].max()),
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


def exit_level(key: str, f: dict) -> float:
    """收盤跌破這個價位，就代表當初上榜的理由不成立了。"""
    return f[{"trend": "ma60", "pullback": "ma120", "breakout": "prior_high60"}[key]]


def plan(key: str, f: dict) -> dict:
    watch, what = PLANS[key]
    level = exit_level(key, f)
    return {"watch": watch, "exit_price": level,
            "exit": f"收盤跌破 {level:,.2f} 元（{what}，比現價低 {1 - level / f['close']:.1%}），上榜理由就不成立了"}


def allowed(key: str, yoy: float | None) -> bool:
    """股價型態以外的條件。yoy：最新月營收年增率（%），查不到是 None。"""
    return key != "trend" or (yoy is not None and yoy > 0)


def reasons(key: str, f: dict, inst: tuple[float, float] | None, inst_days: int, yoy: float | None = None) -> list[str]:
    """上榜理由：把這個型態的每個條件連同實際數字列出來，使用者可以自己核對。"""
    c = f["close"]
    if key == "trend":
        out = [f"均線排列：收盤 {c:,.2f} ＞ 月線 {f['ma20']:,.2f} ＞ 季線 {f['ma60']:,.2f} ＞ 半年線 {f['ma120']:,.2f}",
               f"近三個月 {f['r3m']:+.0%}（條件：要上漲）",
               f"RSI {f['rsi']:.0f}（條件：45–75）",
               f"距 60 日高點 {f['from_high60']:+.1%}（條件：回落不到 10%）"]
        if yoy is not None:
            out.append(f"最新月營收比去年同月 {yoy:+.0f}%（條件：要成長）")
    elif key == "pullback":
        out = [f"長期向上：收盤 {c:,.2f} ＞ 半年線 {f['ma120']:,.2f}，且季線比 10 天前高",
               f"RSI {f['rsi']:.0f}（條件：低於 45）",
               f"距季線 {c / f['ma60'] - 1:+.1%}、月線 {f['ma20']:,.2f}（條件：季線上下 6% 內，或跌到月線下）"]
    else:
        out = [f"收盤 {c:,.2f} 是 60 日最高",
               f"成交量是前 20 日均量的 {f['vol_ratio']:.1f} 倍（條件：1.5 倍以上）",
               f"RSI {f['rsi']:.0f}（條件：低於 85）"]
    if inst:
        foreign, trust = inst
        span = "當日" if inst_days <= 1 else f"近 {inst_days} 日"
        for who, shares in (("外資", foreign), ("投信", trust)):
            if shares >= 100_000:          # 100 張以上才提
                out.append(f"{who}{span}買超 {shares / 1000:,.0f} 張")
    return out


def rank_note(key: str, f: dict, bonus: bool) -> str:
    """同一個名單裡為什麼排這個順位。"""
    if key == "trend":
        text = f"排序看「漲得穩不穩」：三個月漲幅 {f['r3m']:+.0%} ÷ 年化波動 {f['vol_ann']:.0%}"
    elif key == "pullback":
        text = "排序看「拉回得多、又貼近季線」：RSI 越低、離季線越近越前面"
    else:
        text = f"排序看「量放得多大」：量比 {f['vol_ratio']:.1f} 倍（超過 5 倍以 5 倍計）"
    return text + ("；外資＋投信合計買超，再加 0.1 分" if bonus else "")


def method_steps(market_total: int | None, universe: int) -> list[str]:
    """「這份名單怎麼挑出來的」——桌面版與手機版共用同一份說明。"""
    total = f"{market_total:,} 檔" if market_total else "全部"
    return [
        "只看四種資料：股價、成交量、三大法人買賣超、月營收（只有趨勢偏強用）。不讀新聞，也沒有使用 AI。",
        f"第一步：上市櫃普通股 {total}，只留股價 10 元以上、單日成交金額 1 億元以上的。",
        f"第二步：依成交金額取前 {universe} 檔。冷門股不在掃描範圍。",
        "第三步：抓每檔一年的日 K。半年內有單日漲跌超過 11% 的（資料錯誤或減資、分割）整檔剔除。",
        f"第四步：套三種型態的條件，符合的依分數排序，每類最多列 {PICKS_PER_LIST} 檔。",
        "限制：利多利空消息、財報內容、產業變化都不在判斷範圍，上榜前後請自己查一下這家公司最近發生什麼事。",
    ]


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
           valuations: dict[str, dict], per_list: int = PICKS_PER_LIST,
           revenue: dict[str, float] | None = None) -> dict[str, list[dict]]:
    """candidates：全市場行情列；history：{id: (close陣列, volume陣列)}；revenue：{id: 月營收年增%}。

    有給 revenue 才套營收條件，同時多回傳一份 OLD_TREND（舊規則）供追蹤對照；None＝抓不到，照舊規則。
    """
    out = {k: [] for k in LISTS}
    old: list[dict] = []
    for s in candidates:
        h = history.get(s["id"])
        f = features(*h) if h else None
        if f is None:
            continue
        i = inst.get(s["id"])
        for key, score in match(f).items():
            bonus = bool(i and i[0] + i[1] > 0)
            if bonus:
                score += 0.1
            yoy = revenue.get(s["id"]) if revenue is not None else None
            row = ({"id": s["id"], "name": s["name"], "market": s["market"], "score": float(score),
                             "close": f["close"], "chg_pct": f["chg_pct"], "rsi": f["rsi"], "r3m": f["r3m"],
                             "reasons": reasons(key, f, i, inst_days.get(s["id"], 1), yoy if key == "trend" else None),
                             "risks": risks(f, valuations.get(s["id"]), i),
                             "rank_note": rank_note(key, f, bonus), "plan": plan(key, f)})
            if revenue is not None and key == "trend":
                old.append(row)
            if revenue is None or allowed(key, yoy):
                out[key].append(row)
    if revenue is not None:
        out[OLD_TREND] = old
    for key in out:
        out[key] = sorted(out[key], key=lambda x: -x["score"])[:per_list]
    return out
