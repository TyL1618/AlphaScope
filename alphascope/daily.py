"""每日掃描的流程：全市場行情 → 取成交金額最大的前 N 檔 → 抓一年日 K → 套篩選規則。

不需要 Qt、不寫資料庫，桌面版與 GitHub Actions 共用。
歷史價格這裡用 Yahoo（一次一檔、快，一年內資料夠用；超過漲跌幅的異常跳動會在 screener 裡剔除）。
"""
from __future__ import annotations

import datetime as dt
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from alphascope.analysis import reach, screener, tracking
from alphascope.data import adjust, earnings, exchange, revenue, sources
from alphascope.data.net import NetError
from alphascope.data.service import now_tpe

UNIVERSE_SIZE = 150          # 只掃成交金額最大的這麼多檔（流動性夠、也不會把資料源打爆）
MIN_VALUE = 1e8              # 成交金額低於 1 億不看
INST_DAYS = 5


def session_name(now: dt.datetime | None = None) -> str:
    now = now or now_tpe()
    m = now.hour * 60 + now.minute
    if now.weekday() >= 5:
        return "休市"
    if m < 9 * 60:
        return "盤前"
    return "盤中" if m <= 13 * 60 + 35 else "盤後"


def is_complete(data_date: str, now: dt.datetime | None = None) -> bool:
    """這一天的 K 棒是否已經收盤定案（只有定案的名單才列入績效追蹤）。"""
    now = now or now_tpe()
    today = now.date().isoformat()
    return bool(data_date) and (data_date < today or (data_date == today and now.hour * 60 + now.minute >= 14 * 60 + 30))


def live_day(now: dt.datetime | None = None) -> str:
    """今天還沒收盤定案就回傳今天的日期（這天的價格不能進正式統計），否則是空字串。"""
    now = now or now_tpe()
    today = now.date().isoformat()
    return "" if is_complete(today, now) else today


def keep_newer(old: dict | None, new: dict) -> dict:
    """新掃描的資料日比手上的還舊就留著舊的那份（只更新掃描時間，免得一直重掃）。

    Yahoo 半夜整理資料時，個股會暫時少掉最近一天（2026-12-29 凌晨名單因此從 12-28 退回 12-24）。
    """
    if old and old.get("data_date", "") > new["data_date"]:
        return {**old, "scanned_at": new["scanned_at"], "session": new["session"]}
    return new


def needs_rescan(scan: dict | None, now: dt.datetime | None = None) -> bool:
    """盤前 / 盤中 / 盤後各掃一次；盤中每 30 分鐘更新；週末沿用上次。"""
    if not scan or "top" not in scan.get("lists", {}):      # 舊版程式留下的結果（還沒有推薦排行）
        return True
    if any("odds" not in row for row in scan["lists"]["top"]):        # 舊版結果沒有漲跌機率
        return True
    now = now or now_tpe()
    if now.weekday() >= 5:
        return False
    at = dt.datetime.fromisoformat(scan["scanned_at"])
    session = session_name(now)
    if at.date() != now.date() or scan.get("session") != session:
        return True
    age = (now - at).total_seconds()
    if session == "盤中":
        return age > 30 * 60
    # 盤後剛收盤時資料可能還沒定案：14:30 以後再掃一次
    return session == "盤後" and not scan.get("complete") and is_complete(now.date().isoformat(), now) and age > 30 * 60


def pick_universe(snapshot: list[dict], size: int = UNIVERSE_SIZE) -> list[dict]:
    liquid = [s for s in snapshot if s["value"] >= MIN_VALUE and s["close"] >= 10]
    return sorted(liquid, key=lambda s: -s["value"])[:size]


def yahoo_history(sym: str, range_: str = "1y") -> dict:
    """{dates, open, close, volume, splits, dividends}，失敗丟 NetError。

    一年的資料會多抓一年再截掉：比較 EPS 需要知道「去年同期季報之後」的分割，那超過一年。
    """
    chart = sources.yahoo_chart(sym, range_="2y" if range_ == "1y" else range_)
    rows = chart["rows"]
    if not rows:
        raise NetError(f"{sym} 沒有資料")
    if range_ == "1y":
        cut = (dt.date.fromisoformat(rows[-1][0]) - dt.timedelta(days=365)).isoformat()
        rows = [r for r in rows if r[0] >= cut]
    d, o, _h, _l, c, v = zip(*rows)
    return {"dates": list(d), "open": np.array(o, float), "close": np.array(c, float), "volume": np.array(v, float),
            "splits": chart.get("splits", []), "dividends": chart.get("dividends", [])}


def fetch_histories(syms: dict[str, str], fetch=yahoo_history) -> dict[str, dict]:
    """{代號: yahoo代號} -> {代號: history}；個別失敗略過。"""
    def one(item):
        sid, sym = item
        try:
            return sid, fetch(sym)
        except (NetError, ValueError, KeyError):
            return sid, None

    with ThreadPoolExecutor(max_workers=4) as pool:
        return {sid: h for sid, h in pool.map(one, syms.items()) if h is not None}


def same_day(hist: dict[str, dict]) -> tuple[str, dict[str, dict]]:
    """這次掃描的資料日：至少一半股票都有的最新日期。更新的 K 棒先不看，那天沒有資料的（停牌、還沒更新）不列入。

    不能用「最新的那一檔」：Yahoo 半夜整理資料時，150 檔可能只剩 1 檔有最近一天（2026-12-31 凌晨名單因此變空的）。
    """
    last = sorted((h["dates"][-1] for h in hist.values()), reverse=True)
    day = last[(len(last) - 1) // 2]
    out = {}
    for sid, h in hist.items():
        n = int(np.searchsorted(np.array(h["dates"], dtype=str), day, side="right"))
        if n and h["dates"][n - 1] == day:
            out[sid] = h if n == len(h["dates"]) else {**h, "dates": h["dates"][:n], **{k: h[k][:n] for k in ("open", "close", "volume")}}
    return day, out


MAX_GAP_FILLS = 8            # 一次最多替幾檔補缺的日子（停牌的也會來問一次，不要把 FinMind 額度用光）


def fill_gaps(hist: dict[str, dict], since: str, token: str | None = None, prices=sources.finmind) -> int:
    """別檔都有、這檔卻沒有的日子（since 之後），用 FinMind 補進 hist。回傳補了幾天。

    補之前先確認 FinMind 前一天的收盤價跟手上的一致（分割後 Yahoo 會調整過去的價格，混在一起會出錯）。補不到就維持原樣。
    """
    days = [d for d in tracking.calendar(hist) if d > since]
    order = sorted(hist, key=lambda s: s != tracking.BENCH)                     # 0050 影響每一批，先補
    todo = [(s, m) for s in order if (m := [d for d in days if d not in set(hist[s]["dates"]) and d > hist[s]["dates"][0]])]
    filled = 0
    for sid, missing in todo[:MAX_GAP_FILLS]:
        h = hist[sid]
        k = int(np.searchsorted(np.array(h["dates"], dtype=str), missing[0])) - 1
        try:
            got = {r[0]: r for r in adjust.parse_finmind_prices(
                prices("TaiwanStockPrice", sid, h["dates"][k], token=token or os.environ.get("FINMIND_TOKEN") or None))}
        except (NetError, ValueError, KeyError):
            continue
        same = got.get(h["dates"][k])
        if not same or abs(same[4] / float(h["close"][k]) - 1) > 0.002:
            continue
        for d in missing:
            if d in got:
                at = int(np.searchsorted(np.array(h["dates"], dtype=str), d))
                h["dates"] = [*h["dates"][:at], d, *h["dates"][at:]]
                for key, col in (("open", 1), ("close", 4), ("volume", 5)):
                    h[key] = np.insert(np.asarray(h[key], float), at, got[d][col])
                filled += 1
    return filled


def tracking_histories(syms: dict[str, str], since: str, token: str | None = None) -> dict[str, dict]:
    """績效追蹤用的歷史股價：抓完再補缺的日子。since：最早一批名單的日期。"""
    hist = fetch_histories(syms)
    fill_gaps(hist, since, token)
    return hist


def run_scan(progress=lambda msg: None, size: int = UNIVERSE_SIZE, revenue_cache: Path | None = None,
             log: list[dict] | tuple = ()) -> dict:
    """revenue_cache：過去各月營收存放的資料夾（算營收加速要 12 個月）；沒給就每次重抓。log：過去的名單紀錄，用來標「前次也上榜」。"""
    errors: list[str] = []
    progress("抓全市場行情…")
    snapshot = exchange.market_snapshot()
    universe = pick_universe(snapshot, size)

    progress("查處置股與全額交割股…")
    blocked, warn_errors = exchange.trading_warnings(now_tpe().date().isoformat())
    errors += warn_errors
    excluded = [{"id": s["id"], "name": s["name"], "why": blocked[s["id"]]} for s in universe if s["id"] in blocked]
    universe = [s for s in universe if s["id"] not in blocked]

    progress(f"抓 {len(universe)} 檔的一年日 K…")
    syms = {s["id"]: sources.yahoo_symbol(s["id"], s["market"]) for s in universe}
    hist = fetch_histories(syms)
    if len(hist) < len(universe) // 2:
        raise NetError(f"歷史股價只抓到 {len(hist)} / {len(universe)} 檔，資料源可能限流，請稍後再試")

    data_date, hist = same_day(hist)

    progress("抓三大法人…")
    inst: dict[str, tuple] = {}
    inst_days: dict[str, int] = {}
    trade_dates = sorted({d for h in hist.values() for d in h["dates"][-INST_DAYS - 2:]}, reverse=True)
    got = 0
    for d in trade_dates:
        if got >= INST_DAYS:
            break
        try:
            day = exchange.institutional_twse(d)
        except NetError as e:
            errors.append(str(e))
            break
        if not day:
            continue
        got += 1
        for sid, (f, t) in day.items():
            a, b = inst.get(sid, (0.0, 0.0))
            inst[sid] = (a + f, b + t)
            inst_days[sid] = got
    try:
        for sid, v in exchange.institutional_tpex().items():
            inst[sid], inst_days[sid] = v, 1
    except NetError as e:
        errors.append(str(e))

    try:
        vals = exchange.valuations()
    except NetError as e:
        vals = {}
        errors.append(str(e))

    progress("抓月營收…")
    try:
        month, yoy = revenue.latest(data_date)
    except NetError as e:
        month, yoy = None, None                       # 抓不到就照舊規則挑，畫面與紀錄都會標明
        errors.append(str(e))

    try:
        growth = revenue.recent_growth(data_date, revenue_cache, progress)
    except (NetError, OSError, ValueError) as e:
        growth = None                                 # 只影響「營收加速」標記，名單照常
        errors.append(f"營收加速：{e}")

    progress("抓季報 EPS…")
    try:
        eps_season, eps = earnings.latest(data_date, {k: h.get("splits", []) for k, h in hist.items()})
    except NetError as e:
        eps_season, eps = None, None                  # 抓不到：排名少一項，其他照常
        errors.append(str(e))

    pool: list[dict] = []
    lists = screener.screen(universe, {k: (h["close"], h["volume"]) for k, h in hist.items()},
                            inst, inst_days, vals, revenue=yoy, eps=eps, pool=pool, growth=growth)
    table = reach.load_table()
    for row in lists["top"]:
        row["odds"] = reach.odds(table, hist[row["id"]]["close"])
    tracking.mark_previous(lists, hist, list(log), data_date)
    try:
        closed = [h["date"] for h in exchange.holidays()]
    except (NetError, ValueError, KeyError) as e:
        closed = []                                   # 只影響「最早哪天能買」，會標「約」
        errors.append(f"休市日：{e}")
    rules = dict(screener.RULES, **({} if yoy is not None else {"trend": "v1"}))
    now = now_tpe()
    return {"scanned_at": now.isoformat(timespec="minutes"), "session": session_name(now),
            "data_date": data_date, "complete": is_complete(data_date, now),
            "next_open": tracking.upcoming(data_date, closed, 1)[0],
            "market_total": len(snapshot), "universe": len(universe), "analysed": len(hist), "lists": lists, "rules": rules, "revenue_month": month,
            "eps_season": eps_season,
            "excluded": excluded, "warnings_ok": not warn_errors,
            "pool": pool, "errors": errors}
