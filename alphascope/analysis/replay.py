"""歷史回算：把每日推薦的三條規則套到過去每一天，看名單出現後的實際表現（純函式）。

避免偷看未來：每一段期間的股票池，用「該期間開始之前」那天的成交金額排行決定，
不是拿今天的熱門股回放（那會事後挑贏家，數字漂亮但是假的）。
跟實際追蹤（tracking.py）一樣：隔天開盤買、扣一次買賣成本；另外算「收盤跌破失效價就隔天開盤出場」的版本。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from alphascope.analysis import screener
from alphascope.analysis.tracking import HORIZONS, ROUND_TRIP_COST

WINDOW = 250            # 每天只看最近一年的 K 棒，跟實際掃描相同
REPEAT_GAP = 10         # 同一檔要離開名單超過幾個交易日，再上榜才算新的一次
HISTORY_FILE = Path(__file__).resolve().parent.parent / "picks_history.json"


def trade(h: dict, i: int, horizon: int, stop: float | None = None) -> tuple[float, str, bool] | None:
    """第 i 天收盤上榜 -> 隔天開盤買、第 i+horizon 天收盤賣。回傳 (扣成本報酬, 出場日, 是否提早出場)。"""
    c, o = h["close"], h["open"]
    last = i + horizon
    if last >= len(c) or not o[i + 1] > 0:
        return None
    exit_i, price, stopped = last, float(c[last]), False
    if stop is not None:
        for j in range(i + 1, last):
            if c[j] < stop and o[j + 1] > 0:
                exit_i, price, stopped = j + 1, float(o[j + 1]), True
                break
    seg = c[i:exit_i + 1]
    if np.any(np.abs(np.diff(seg) / seg[:-1]) > 0.11):     # 超過漲跌幅限制：減資 / 分割沒調整，報酬是假的
        return None
    return price / float(o[i + 1]) - 1 - ROUND_TRIP_COST, h["dates"][exit_i], stopped


def _index_return(bench: dict, buy_date: str, sell_date: str) -> float | None:
    d = bench["dates"]
    a, b = np.searchsorted(d, buy_date), np.searchsorted(d, sell_date)
    if a >= len(d) or b >= len(d) or not bench["open"][a] > 0:
        return None
    return float(bench["close"][b] / bench["open"][a] - 1)


def signals(periods: list[tuple[str, list[str]]], histories: dict[str, dict], days: list[str],
            per_list: int = screener.PICKS_PER_LIST, allow=None, yoy=None,
            bonus=None):
    """逐日重跑規則。periods：[(股票池決定日, [代號])]，依日期遞增；只套用在決定日「之後」的日子。

    allow(代號, 日期)：實驗用的額外過濾條件，只影響能不能上榜，不影響 pool（比較基準要一樣）。

    yoy(代號, 日期)：月營收年增；有給就套名單現行的營收條件（screener.allowed），沒給就是只看股價的舊規則。

    bonus(代號, 日期)：排序加分（實驗法人加分用）。

    回傳 (events, pool)。events：[(清單, 代號, 在該股資料中的 index, 失效價)]；pool：所有可比較的 (代號, index)。
    """
    events, pool = [], []
    last_seen: dict[tuple[str, str], int] = {}
    starts = [p[0] for p in periods]
    index_of = {sid: {d: i for i, d in enumerate(h["dates"])} for sid, h in histories.items()}
    for n_day, day in enumerate(days):
        k = int(np.searchsorted(starts, day, side="left")) - 1      # 決定日當天不算
        if k < 0:
            continue
        found: dict[str, list] = {key: [] for key in screener.LISTS}
        for sid in periods[k][1]:
            i = index_of.get(sid, {}).get(day)
            if i is None or i + 1 >= len(histories[sid]["dates"]):
                continue
            h = histories[sid]
            s = slice(max(0, i + 1 - WINDOW), i + 1)
            f = screener.features(h["close"][s], h["volume"][s])
            if f is None:
                continue
            pool.append((sid, i))
            if allow is not None and not allow(sid, day):
                continue
            for key, score in screener.match(f).items():
                if yoy is not None and not screener.allowed(key, yoy(sid, day)):
                    continue
                if bonus is not None:
                    score += bonus(sid, day)
                found[key].append((score, sid, i, screener.exit_level(key, f)))
        for key, rows in found.items():
            for _score, sid, i, stop in sorted(rows, key=lambda r: -r[0])[:per_list]:
                seen = last_seen.get((key, sid))
                if seen is None or n_day - seen > REPEAT_GAP:
                    events.append((key, sid, i, stop))
                last_seen[(key, sid)] = n_day
    return events, pool


def _stats(returns: list[float], excess: list[float] | None = None) -> dict | None:
    if not returns:
        return None
    r = np.asarray(returns)
    out = {"n": len(r), "win": float((r > 0).mean()), "median": float(np.median(r)), "mean": float(r.mean()),
           "p10": float(np.percentile(r, 10))}
    if excess:
        out["excess"] = float(np.median(excess))
    return out


def evaluate(events: list, pool: list, histories: dict[str, dict], bench: dict) -> dict:
    """彙總成 {清單: {持有天數: {hold, stop}}, baseline: {持有天數: …}}。"""
    lists: dict = {}
    for key in screener.LISTS:
        rows = [e for e in events if e[0] == key]
        lists[key] = {}
        for n in HORIZONS:
            hold, excess, stopped, stop_r, hit = [], [], [], [], 0
            for _k, sid, i, stop in rows:
                h = histories[sid]
                plain = trade(h, i, n)
                if plain is None:
                    continue
                hold.append(plain[0])
                idx = _index_return(bench, h["dates"][i + 1], plain[1])
                if idx is not None:
                    excess.append(plain[0] - idx)
                early = trade(h, i, n, stop)
                if early is None:
                    continue
                stop_r.append(early[0])
                hit += early[2]
            lists[key][str(n)] = {"hold": _stats(hold, excess), "stop": _stats(stop_r),
                                  "stopped": hit / len(stop_r) if stop_r else None}
    baseline = {}
    for n in HORIZONS:
        vals = [t[0] for t in (trade(histories[sid], i, n) for sid, i in pool) if t is not None]
        baseline[str(n)] = _stats(vals)
    return {"lists": lists, "baseline": baseline}


def verdict(history: dict, key: str) -> str:
    """一句白話：過去這條規則跟「任意一天買同一批股票」比起來如何。"""
    h = str(20)
    mine, base = (history["lists"].get(key, {}).get(h) or {}).get("hold"), history["baseline"].get(h)
    if not mine or not base or mine["n"] < 30:
        return "歷史樣本太少，看不出這條規則有沒有用。"
    dw, dm = mine["win"] - base["win"], mine["median"] - base["median"]
    if dw > 0.03 and dm > 0.005:
        return "過去持有 20 天：比隨便挑一天買稍好，但賠錢的次數仍然很多。"
    if dw < -0.03 or dm < -0.005:
        return "過去持有 20 天：沒有比隨便挑一天買好，甚至更差。把名單當研究清單就好，不要照著買。"
    return "過去持有 20 天：跟隨便挑一天買差不多，看不出明顯優勢。"


def load_history(path: Path = HISTORY_FILE) -> dict | None:
    """隨程式附帶的回算結果（tools/backtest_picks.py 產生）；沒有或壞掉回傳 None。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def summary(history: dict | None, key: str) -> dict | None:
    """桌面版與網頁版共用的顯示內容：表格列、照失效條件出場的結果、結論。"""
    if not history or key not in history.get("lists", {}):
        return None
    rows, stops = [], []
    for n in HORIZONS:
        v, base = history["lists"][key].get(str(n)), history["baseline"].get(str(n))
        h = v and v.get("hold")
        if not h or not base:
            continue
        rows.append([f"{n} 天", f"{h['win']:.0%}", f"{base['win']:.0%}", f"{h['median']:+.1%}", f"{h['p10']:+.1%}",
                     f"{h['excess']:+.1%}" if "excess" in h else "—"])
        s = v.get("stop")
        if s and n > 5:
            stops.append(f"{n} 天：賺錢比例 {h['win']:.0%} → {s['win']:.0%}，最差一成 {h['p10']:+.1%} → {s['p10']:+.1%}，"
                         f"{v['stopped']:.0%} 的情況會提早出場")
    if not rows:
        return None
    return {"title": f"歷史回算（{history['start'][:7]} ～ {history['end'][:7]}，上榜 {history['lists'][key]['20']['hold']['n']:,} 次）",
            "columns": ["持有", "賺錢比例", "任意日", "一般結果", "最差一成", "比大盤"],
            "rows": rows, "stops": stops, "verdict": history["verdict"][key],
            "note": "名單隔天開盤買、持有滿天數收盤賣，已扣手續費、證交稅與滑價，不含股利。「任意日」是同一批股票隨便挑一天買；"
                    "「一般結果」是中位數；「最差一成」是十次裡最糟那一次的水準；「比大盤」是跟同期加權指數的差距。"
                    "已下市的股票缺資料，實際只會更難。過去不代表未來。"}


def headline(history: dict | None) -> str:
    """「要抱多久」的總回答：有沒有任何一個名單、任何一種持有天數明顯贏過任意日買進。"""
    if not history:
        return "這份名單要抱多久：還沒有歷史回算資料，不提供天數。"
    pairs = []
    for key in screener.LISTS:
        for n in HORIZONS:
            h, base = (history["lists"][key].get(str(n)) or {}).get("hold"), history["baseline"].get(str(n))
            if h and base:
                pairs.append((key, n, h, base))
    better = [(k, n) for k, n, h, b in pairs if h["win"] - b["win"] > 0.03 and h["median"] - b["median"] > 0.005]
    if better:
        key, n = better[0]
        return (f"要抱多久：回算中「{screener.LISTS[key][0]}」持有 {n} 天比任意日買進稍好，其他組合看「要抱多久？」分頁。"
                "賺錢比例仍然有限，先看最差一成能不能接受。")
    text = "要抱多久：歷史回算裡沒有哪個天數特別好——三個名單不管抱 5、20、60 天，都沒有明顯贏過隨便挑一天買"
    if pairs and all(h.get("excess", 0) < 0 for _k, _n, h, _b in pairs):
        text += "，一般結果還落後大盤"
    return text + "。名單適合拿來找研究對象，不適合照著買。"
