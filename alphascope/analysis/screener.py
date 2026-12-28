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
RULES = {"trend": "v4", "pullback": "v3", "breakout": "v3", "top": "v2"}
OLD_TREND = "trend_v1"      # 趨勢偏強的舊規則（不看營收）：不上畫面，只記錄下來跟新規則對照
TITLES = {"top": "推薦排行前 5", "trend": "趨勢偏強", "pullback": "多頭中回檔", "breakout": "放量創新高",
          OLD_TREND: "趨勢偏強（舊版）",
          "accel_on": "有營收加速（合計）", "accel_off": "無營收加速（合計）"}      # 後兩個是績效追蹤的分組，不是名單
MIN_BARS = 130
MIN_VALUE20 = 1e8           # 20 日平均成交值低於這個不推薦：平常沒量，想賣可能賣不掉
PICKS_PER_LIST = 8
TOP_SIZE = 10               # 推薦排行列幾檔
TRACKED = {"top": 5}        # 追蹤紀錄只記排行前幾名（持續累積上線後的實際成績）
TOP_TITLE = "推薦排行"
TOP_RULE = "三種型態符合的股票合在一起，照綜合分數排：波動小、成交熱絡、營收年增高、EPS 比去年同期成長多。"
# 排名的歷史驗證結果（research/2026-12-audit/）。改排序之前，這兩段文字不能拿掉。
TOP_WARNING = "⚠ 排名未通過歷史驗證：名次高低不代表股票好壞，請當觀察清單用。"
# 簡易版（給沒接觸過股市的人）：桌面版與網頁版共用的文字
LITE_COUNT = 5
LITE_DAYS = 15                  # 預設看 3 週
LITE_WARNING = "這是照固定條件整理的觀察清單，不保證會漲；排列順序沒有通過歷史驗證。"
LITE_ODDS_SHORT = "幾次中幾次是「走勢類似的股票」過去的紀錄，不是預測。"
LITE_ODDS_DETAIL = ("統計的是波動程度差不多的股票，在這段時間內「曾經」漲到或跌到的比例，不是期滿時的價格，也不是預測這一家公司。"
                    "資料多來自 2022 年以後偏多頭的行情，漲的那邊可能偏樂觀。兩件事可能都發生（例如先跌後漲），"
                    "所以兩個數字加起來不會是 10。")
TOP_HISTORY = ("驗證方式：用沒拿來挑過條件的 2016～2022 年 9 月資料跑一次（扣成本）。分數高的股票沒有明顯比較好，"
               "前 5 名也沒有明顯贏過同一批候選股。抱 10 天持續換股：前 5 名年化 -5.1%、最大跌幅 58%；"
               "同期加權指數年化 +7.8%、最大跌幅 29%。抱 20 天：前 5 名年化 +7.5%、最大跌幅 51%。")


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


def value20(close, volume) -> float:
    """近 20 天平均每天成交多少元。"""
    c, v = np.asarray(close, float)[-20:], np.asarray(volume, float)[-20:]
    return float(np.nanmean(c * v)) if len(c) else 0.0


def allowed(key: str, yoy: float | None) -> bool:
    """股價型態以外的條件。yoy：最新月營收年增率（%），查不到是 None。"""
    return key != "trend" or (yoy is not None and yoy > 0)


ACCEL_TAG = "營收加速"
ACCEL_NOTE = ("標「營收加速」的是近 3 個月營收年增率高於近 12 個月的股票。只是標記，不影響上榜和排名。"
              "用 2009～2015 年的資料驗證，抱 20 天比沒加速的平均多 1.1%，但沒有贏過直接買 0050。")


def acceleration(g: tuple[float, float] | None) -> tuple[bool, str]:
    """(是否營收加速, 說明)。g 是 revenue.growth() 的 (近 3 個月, 近 12 個月) 年增率；沒資料算沒加速（跟驗證時相同）。"""
    if g is None:
        return False, "營收加速：營收資料不滿 12 個月，無法判斷"
    on = g[0] > g[1]
    return on, (f"{'營收加速' if on else '營收沒有加速'}：近 3 個月年增 {g[0]:+,.1%}，"
                f"{'高於' if on else '沒有高於'}近 12 個月的 {g[1]:+,.1%}")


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


def rank_note(key: str, f: dict) -> str:
    """同一個名單裡為什麼排這個順位。"""
    if key == "trend":
        text = f"排序看「漲得穩不穩」：三個月漲幅 {f['r3m']:+.0%} ÷ 年化波動 {f['vol_ann']:.0%}"
    elif key == "pullback":
        text = "排序看「拉回得多、又貼近季線」：RSI 越低、離季線越近越前面"
    else:
        text = f"排序看「量放得多大」：量比 {f['vol_ratio']:.1f} 倍（超過 5 倍以 5 倍計）"
    return text


def composite(rows: dict[str, dict]) -> dict[str, float]:
    """{代號: {vol, value, yoy, eps_ratio}} → {代號: 0～1 綜合分數}。

    每一項算「贏過多少比例的其他候選股」再平均；沒資料的那項算最低。

    四個因子是看 2023～2026 的回算挑的；之後用 2016～2022 驗證沒有通過（research/2026-12-audit/）。
    """
    ids = list(rows)
    if len(ids) == 1:
        return {ids[0]: 1.0}
    total = dict.fromkeys(ids, 0.0)
    keys = (("vol", -1), ("value", 1), ("yoy", 1), ("eps_ratio", 1))
    for name, sign in keys:
        values = np.array([-np.inf if rows[i][name] is None else sign * rows[i][name] for i in ids], float)
        for sid, v in zip(ids, values):
            total[sid] += float(np.sum(values < v)) / max(1, len(ids) - 1) / len(keys)
    return total


def method_steps(market_total: int | None, universe: int) -> list[str]:
    """「這份名單怎麼挑出來的」——桌面版與手機版共用同一份說明。"""
    total = f"{market_total:,} 檔" if market_total else "全部"
    return [
        "挑股看股價、成交量、月營收；排名再加上波動大小與 EPS。三大法人買賣超列出來參考，不影響排名。不讀新聞，也沒有使用 AI。",
        f"第一步：上市櫃普通股 {total}，只留股價 10 元以上、單日成交金額 1 億元以上的。",
        f"第二步：依成交金額取前 {universe} 檔。冷門股不在掃描範圍。",
        "第三步：抓每檔一年的日 K。半年內有單日漲跌超過 11% 的（資料錯誤或減資、分割）整檔剔除。",
        f"第四步：剔除處置股、全額交割股，以及 20 日平均成交值不到 1 億元的。",
        f"第五步：套三種型態的條件，符合的照綜合分數排序。{TOP_RULE}這個排序沒有通過歷史驗證。",
        ACCEL_NOTE,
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


def pool_row(s: dict, turnover_rank: int, f: dict, liquidity: float, inst: tuple[float, float] | None,
             inst_days: int | None, yoy: float | None, profit: float | None, up: float | None,
             matched: dict[str, float]) -> dict:
    """研究紀錄的一列：當天看得到的全部因子原始值。

    之後要算 Rank IC、測新因子都靠它；欄位只能加不能改意思（改了就要在 DEVDOC 記下從哪天起）。
    lists＝符合哪些名單的全部條件（含營收條件；不管有沒有排進每份名單的前幾名）；matched＝只看股價型態符合哪些；score / rank＝綜合分與名次（候選股才有）。
    """
    r = lambda x: None if x is None else round(float(x), 6)
    return {"id": s["id"], "market": s["market"], "turnover_rank": turnover_rank,
            **{k: (v if isinstance(v, bool) else r(v)) for k, v in f.items()},
            "value20": r(liquidity), "yoy": r(yoy), "eps": r(profit), "eps_up": r(up),
            "eps_ratio": None if up is None else r(up / f["close"]),
            "foreign": r(inst[0]) if inst else None, "trust": r(inst[1]) if inst else None,
            "inst_days": inst_days if inst else None,
            "matched": sorted(matched), "lists": [], "score": None, "rank": None}


def screen(candidates: list[dict], history: dict[str, tuple], inst: dict[str, tuple], inst_days: dict[str, int],
           valuations: dict[str, dict], per_list: int = PICKS_PER_LIST,
           revenue: dict[str, float] | None = None,
           eps: dict[str, tuple] | None = None,
           pool: list[dict] | None = None,
           growth: dict[str, tuple[float, float]] | None = None) -> dict[str, list[dict]]:
    """candidates：全市場行情列；history：{id: (close陣列, volume陣列)}；revenue：{id: 月營收年增%}。

    有給 revenue 才套營收條件，同時多回傳一份 OLD_TREND（舊規則）供追蹤對照；None＝抓不到，照舊規則。
    growth：revenue.growth() 的結果，只用來標「營收加速」（accel / accel_text），不影響上榜與排名；None＝抓不到，不標。
    pool：給一個空 list 就把「每一檔掃過的股票」當天的因子值、符合哪些型態、綜合分與名次填進去
    （研究用的完整紀錄，見 pool_row()；不影響名單本身）。
    """
    out = {k: [] for k in LISTS}
    old: list[dict] = []
    factors: dict[str, dict] = {}
    pooled: dict[str, dict] = {}
    for n, s in enumerate(candidates, 1):
        h = history.get(s["id"])
        f = features(*h) if h else None
        if f is None:
            if pool is not None:
                pool.append({"id": s["id"], "market": s["market"], "turnover_rank": n,
                             "skip": "no_history" if not h else "bad_data"})
            continue
        liquidity = value20(*h)
        i = inst.get(s["id"])
        yoy = revenue.get(s["id"]) if revenue is not None else None
        profit, up = (eps or {}).get(s["id"], (None, None))
        matched = match(f)
        g = (growth or {}).get(s["id"])
        accel, accel_text = acceleration(g) if growth is not None else (None, "")
        if pool is not None:
            prow = pool_row(s, n, f, liquidity, i, inst_days.get(s["id"]), yoy, profit, up, matched)
            prow.update(rev3=round(g[0], 6) if g else None, rev12=round(g[1], 6) if g else None, accel=accel)
            if liquidity < MIN_VALUE20:
                prow["skip"] = "illiquid"
            pool.append(prow)
            pooled[s["id"]] = prow
        if liquidity < MIN_VALUE20:
            continue
        for key, score in matched.items():
            row = ({"id": s["id"], "name": s["name"], "market": s["market"], "score": float(score),
                             "close": f["close"], "chg_pct": f["chg_pct"], "rsi": f["rsi"], "r3m": f["r3m"],
                             "reasons": reasons(key, f, i, inst_days.get(s["id"], 1), yoy if key == "trend" else None),
                             "risks": risks(f, valuations.get(s["id"]), i),
                             "rank_note": rank_note(key, f), "plan": plan(key, f),
                             "accel": accel, "accel_text": accel_text})
            if revenue is not None and key == "trend":
                old.append(row)
            if profit is not None:
                trend_text = "" if up is None else f"，比去年同期{'多' if up >= 0 else '少'} {abs(up):.2f} 元"
                if profit < 0:
                    row["risks"].append(f"今年累計虧損（EPS {profit:.2f} 元{trend_text}）")
                elif up is not None and up < 0:
                    row["risks"].append(f"獲利衰退（累計 EPS {profit:.2f} 元{trend_text}）")
                else:
                    row["reasons"].append(f"累計 EPS {profit:.2f} 元{trend_text}")
            if revenue is None or allowed(key, yoy):
                out[key].append(row)
                if s["id"] in pooled:
                    pooled[s["id"]]["lists"].append(key)
                factors[s["id"]] = {"vol": f["vol_ann"], "value": liquidity, "yoy": yoy,
                                    "eps_ratio": None if up is None else up / f["close"]}
    total = composite(factors)
    order = sorted(total, key=lambda sid: -total[sid])
    for rank, sid in enumerate(order, 1):
        if sid in pooled:
            pooled[sid].update(score=round(total[sid], 6), rank=rank)
    first: dict[str, dict] = {}                       # 每檔股票在三個型態裡第一次出現的那列
    kinds: dict[str, list[str]] = {}
    for key in LISTS:
        for row in out[key]:
            fx = factors[row["id"]]
            row["score"] = total[row["id"]]
            row["rank"] = order.index(row["id"]) + 1
            row["rank_note"] = (f"綜合分 {total[row['id']] * 100:.0f}（候選 {len(order)} 檔中第 {row['rank']} 名）："
                                f"年化波動 {fx['vol']:.0%}、平均每天成交 {fx['value'] / 1e8:,.0f} 億"
                                + ("" if fx["yoy"] is None else f"、營收年增 {fx['yoy']:+.0f}%")
                                + ("" if fx["eps_ratio"] is None else f"、EPS 增減佔股價 {fx['eps_ratio']:+.1%}"))
            first.setdefault(row["id"], row)
            kinds.setdefault(row["id"], []).append(TITLES[key])
    if revenue is not None:
        out[OLD_TREND] = old                          # 舊規則照舊排序，只拿來對照
    for key in out:
        out[key] = sorted(out[key], key=lambda x: -x["score"])[:per_list]
    out["top"] = [{**first[sid], "kinds": kinds[sid]} for sid in order[:TOP_SIZE]]
    return out
