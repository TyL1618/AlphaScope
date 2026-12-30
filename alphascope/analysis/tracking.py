"""推薦績效追蹤（純函式）：名單出現後，照「隔天開盤買、持有 N 個交易日收盤賣」算實際結果。

扣掉一次買賣的手續費、證交稅與滑價，並跟「同期間買 0050」比，兩邊都含現金股利。只用名單日之後的價格，不會偷看。
對照不用加權指數：指數不含股利、也買不到，門檻比實際的替代選擇（直接買 0050）低。0050 不扣交易成本，因為它的替代做法是一直抱著。
"""
from __future__ import annotations

import datetime as dt

import numpy as np

from alphascope.analysis.screener import OLD_TREND, TRACKED
from alphascope.backtest.costs import CostModel

HORIZONS = (5, 20, 60)
# 一買一賣的成本（手續費未打折 + 股票證交稅 + 滑價），跟回測引擎用同一個函式
ROUND_TRIP_COST = CostModel().round_trip_rate("stock")
BENCH, BENCH_YAHOO = "0050", "0050.TW"       # 績效對照：同一天開盤買、同一天收盤賣
METHOD = (f"推薦隔天開盤買、持有 N 個交易日收盤賣，扣手續費、證交稅與滑價（約 {ROUND_TRIP_COST:.2%}），再跟同一段期間買 0050 比，"
          "兩邊都含現金股利。「贏 0050」是贏過的比例，「比 0050」是平均差距；這兩欄比賺錢比例重要，"
          "因為大盤大漲時隨便挑也容易賺錢。「平均賺／平均賠」要一起看：賺的次數多但每次賠比較大，合起來還是賠。")
MAX_DAYS = 60                               # 自訂天數最多看幾天
BATCHES = 65                                # 逐批紀錄列最近幾批；要比 60 多，抱 60 天的結果才看得到
CUSTOM_NOTE = ("自訂天數與「目前」只用來看狀況，不列入上面的統計：每個天數都試一遍，總會碰巧有一個特別好看，多半是運氣，"
               f"不能拿來決定要抱幾天。買賣一次的成本約 {ROUND_TRIP_COST:.2%} 已經扣掉，天數越短影響越大。")
BATCH_NOTE = ("名單隔天開盤買進算第 1 天，已扣手續費與稅。「12/31 後」是那天收盤後才有結果。"
              "名稱後面有 * 的是舊規則挑的對照組，當天沒有推薦，不算進平均。")
WHAT_IF_SHARES = 100                        # 每檔預設股數
WHAT_IF_INTRO = "選一天的推薦，假設隔天開盤就買，看到現在是賺還是賠。"
WHAT_IF_MONEY = 10000                       # 改用金額買時，每檔預設最多花多少
WHAT_IF_ALL = "整批都買（{} 檔，每檔一樣多錢）"
WHAT_IF_WARN = "事後挑股票很容易只挑到漲的。這份推薦準不準，要看「整批都買」那一行。"
WHAT_IF_HOW = ("買進價先帶入名單隔天的開盤價，可以改成你自己的價格。選「用金額」時，每檔買不超過這個金額（含手續費）的最多股數。「花多少」含手續費，「現在拿回」是用那天的收盤價賣掉、"
               "扣掉手續費與證交稅、加上期間領到的現金股利。「整批都買」是每檔各買一樣多錢，也扣買賣成本；"
               "「都買 0050」沒有扣買賣成本，因為它是拿來長期放著的替代選擇。過去的結果不代表以後。")
RANK_NOTE = "名次是當天推薦排行的順序，沒有通過歷史驗證：名次高不代表比較會漲。"
RANK_PART = f"這一天只存了前 {TRACKED['top']} 名，其他的不知道是第幾名。"
RANK_NONE = "這一天還沒有推薦排行，所以沒有名次。"
LIVE_NOTE = "更新時今天還沒收盤：「目前」、逐批紀錄和試算用的是當時的盤中價；統計只算已經收盤的日子。"
LOG_DAYS = 330                              # 網頁版紀錄保留天數（歷史股價抓一年）


def _traded(hist: dict) -> dict:
    """拿掉沒開市的假資料列：Yahoo 偶爾會補一根零成交量、價格照抄前一天的 K 棒（例如 2026-10-23），會多算一天。"""
    vol = hist.get("volume")
    if vol is None or len(vol) < 2:
        return hist
    close = np.asarray(hist["close"], float)
    fake = np.zeros(len(close), bool)
    fake[1:] = (np.asarray(vol, float)[1:] == 0) & (close[1:] == close[:-1])
    if not fake.any():
        return hist
    return {**hist, "dates": [d for d, x in zip(hist["dates"], fake) if not x],
            **{k: np.asarray(hist[k], float)[~fake] for k in ("open", "close", "volume")}}


def holding(pick_date: str, hist: dict, days: int = MAX_DAYS) -> dict | None:
    """名單日的下一個交易日開盤買：買進價 entry、第 1、2、…、days 個交易日的日期、收盤 close 與到那天為止每股領到的現金 cash。

    除息日當天才買的領不到股利，所以只算進場日「之後」除息的。還沒買進就是 None。
    """
    hist = _traded(hist)
    dates = hist["dates"]
    i = int(np.searchsorted(np.array(dates, dtype=str), pick_date, side="right"))
    if i >= len(dates) or not float(hist["open"][i]) > 0:
        return None
    held = [str(d) for d in dates[i:i + days]]
    cash = np.zeros(len(held))
    for d, amt in hist.get("dividends", ()):
        if held[0] < d <= held[-1]:
            cash[int(np.searchsorted(held, d)):] += amt
    return {"entry": float(hist["open"][i]), "dates": held, "close": [float(x) for x in hist["close"][i:i + days]], "cash": [float(x) for x in cash]}


def path(pick_date: str, hist: dict, days: int = MAX_DAYS) -> list[float]:
    """抱到第 1、2、…、days 個交易日收盤的毛報酬（含期間領到的現金股利）；只到目前有資料的那天。"""
    h = holding(pick_date, hist, days)
    return [(c + d) / h["entry"] - 1 for c, d in zip(h["close"], h["cash"])] if h else []


def calendar(histories: dict[str, dict]) -> list[str]:
    """過半數股票都有的日期＝有開市的日子。Yahoo 偶爾某一檔某天是空值（2026-12-29 的 0050），只看自己的日期會少算一天。

    不到 3 檔分不出是休市還是缺資料，回傳空的。
    """
    if len(histories) < 3:
        return []
    count: dict[str, int] = {}
    for h in histories.values():
        for d in _traded(h)["dates"]:
            count[str(d)] = count.get(str(d), 0) + 1
    return sorted(d for d, n in count.items() if n * 2 > len(histories))


def market_path(pick_date: str, bench: dict, days: list[str]) -> list[float | None]:
    """同期 0050 的 path()，照開市日 days 對齊；0050 缺資料的那天是 None，不可以拿隔天的來頂。"""
    if not days:
        return path(pick_date, bench)
    want = [d for d in days if d > pick_date][:MAX_DAYS]
    h = holding(pick_date, bench)
    if not h or not want or h["dates"][0] != want[0]:            # 買進那天就缺：沒有買進價，整段都不能算
        return [None] * len(want)
    got = {d: (c + x) / h["entry"] - 1 for d, c, x in zip(h["dates"], h["close"], h["cash"])}
    return [got.get(d) for d in want]


def outcome(pick_date: str, hist: dict, horizon: int) -> float | None:
    """抱到第 horizon 個交易日收盤的毛報酬；還沒到期回傳 None。"""
    p = path(pick_date, hist, horizon)
    return p[-1] if len(p) == horizon else None


def evaluate(picks: list[dict], histories: dict[str, dict], bench: dict | None, live_day: str = "") -> list[dict]:
    """每筆名單加上 r5 / r20 / r60（扣成本）與 x5 / x20 / x60（比同期買 0050 多賺多少；bench 是 0050 的歷史）。

    path 是抱 1、2、3…天的報酬（扣成本），market 是同期 0050 的；給 batches() 顯示自訂天數與目前漲跌用。
    live_day：還沒收盤的那天（daily.live_day()），盤中價只留在 path，不算進 r / x，不然統計會先出現不準的數字。
    """
    out, market = [], {}
    opened = calendar(histories)
    for p in picks:
        row = dict(p, control=p["list"] == OLD_TREND)        # 記的時候就是對照組；當天真的推薦過的舊規則名單不算
        if row["list"] == "trend" and row.get("rules", "v1") == "v1":      # 舊規則挑的歸到 v1 那一組
            row["list"] = OLD_TREND
        day, h = p["data_date"], histories.get(p["symbol"])
        if day not in market:
            market[day] = market_path(day, bench, opened) if bench else []
        row["path"] = [r - ROUND_TRIP_COST for r in path(day, h)] if h else []
        row["held"] = holding(day, h) if h else None
        row["market"] = market[day]
        settled = sum(d != live_day for d in row["held"]["dates"]) if row["held"] else 0
        for n in HORIZONS:
            r, b = (v[n - 1] if len(v) >= n and n <= settled else None for v in (row["path"], row["market"]))
            row[f"r{n}"] = r
            row[f"x{n}"] = None if r is None or b is None else r - b
        out.append(row)
    return out


def batches(rows: list[dict], limit: int = BATCHES) -> list[dict]:
    """逐批紀錄（新的在前）：同一天的名單一批，同一檔出現在好幾份名單只列一次。給「看第 N 天」用，不進正式統計。

    days：到目前過了幾個交易日；market：同期 0050；mean：這批抱 1、2、3…天的平均。
    rank：當天推薦排行的名次；2026-12-29 以前只記了前 5 名（照名次順序記的），其他的是 None。
    old：只在舊規則對照組裡、當天沒有推薦的，不算進平均；舊規則還在用的那幾天（12-22，或抓不到月營收）是真的名單，要算。
    """
    groups: dict[str, dict[str, dict]] = {}
    tops: dict[str, int] = {}
    for r in rows:
        items = groups.setdefault(r["data_date"], {})
        item = items.setdefault(r["symbol"], {"symbol": r["symbol"], "name": r["name"], "price": r["price"],
                                              "lists": [], "rank": None, "old": True, "path": r["path"], "held": r.get("held"),
                                              "market": r["market"]})
        item["lists"].append(r["list"])
        if r["list"] == "top":
            tops[r["data_date"]] = tops.get(r["data_date"], 0) + 1
        item["rank"] = item["rank"] or r.get("rank") or (tops[r["data_date"]] if r["list"] == "top" else None)
        item["old"] = item["old"] and bool(r.get("control"))
    out = []
    for day in sorted(groups, reverse=True)[:limit]:
        items = list(groups[day].values())
        items.sort(key=lambda it: it["old"])                 # 對照組放最後
        market = items[0]["market"]
        count = max([len(market)] + [len(it["path"]) for it in items])
        mean = []
        for n in range(count):
            vals = [it["path"][n] for it in items if len(it["path"]) > n and not it["old"]]
            mean.append(float(np.mean(vals)) if vals else None)
        out.append({"date": day, "days": count, "market": market, "mean": mean,
                    "items": [{k: v for k, v in it.items() if k != "market"} for it in items]})
    return out


def what_if(batch: dict, items: list[dict], choice: dict[str, tuple[float, int]], n: int, costs: CostModel) -> dict:
    """「如果當時買了」：choice 是 {代號: (買進價, 股數)}，抱到第 n 個交易日。

    rate 是你選的（照填的價格與股數）；batch 是 items 這幾檔各買一樣多錢；market 是同期 0050。web/whatif.js 有同一份。
    """
    rows = {}
    for it in items:
        h = it.get("held")
        if it["symbol"] in choice and h and len(h["close"]) >= n:
            price, shares = choice[it["symbol"]]
            if price > 0 and shares > 0:
                rows[it["symbol"]] = costs.held(shares, price, h["close"][n - 1], h["cash"][n - 1])
    paid, back = sum(r["paid"] for r in rows.values()), sum(r["back"] for r in rows.values())
    every = [it["path"][n - 1] for it in items if len(it["path"]) >= n]
    return {"rows": rows, "paid": paid, "back": back, "profit": back - paid, "rate": back / paid - 1 if paid > 0 else None,
            "batch": float(np.mean(every)) if every else None, "batch_count": len(every),
            "market": batch["market"][n - 1] if len(batch["market"]) >= n else None}


def what_if_items(batch: dict, lite: bool) -> list[dict]:
    """可以勾的股票：當天真的推薦過的，照名次排；簡易版只給推薦排行那幾檔（當天還沒有排行就全部給）。"""
    items = [it for it in batch["items"] if not it["old"] and it.get("held")]
    items.sort(key=lambda it: it["rank"] or 999)
    top = [it for it in items if "top" in it["lists"]]
    return top if lite and top else items


def rank_text(rank: int | None, ranked: bool) -> str:
    """ranked：這批有沒有任何一檔有名次。"""
    return f"第 {rank} 名" if rank else f"{TRACKED['top']} 名外" if ranked else ""


def rank_note(items: list[dict]) -> str:
    have = [bool(it["rank"]) for it in items]
    return RANK_NONE if not any(have) else RANK_NOTE + ("" if all(have) else RANK_PART)


def upcoming(last: str, holidays: list[str], count: int = MAX_DAYS) -> list[str]:
    """last（最後一個有資料的交易日）之後的交易日。超出休市表年份的前面加「約」。颱風假無法預知，遇到會往後延。"""
    closed, known = set(holidays), max((h[:4] for h in holidays), default="")
    day, out = dt.date.fromisoformat(last), []
    while len(out) < count:
        day += dt.timedelta(days=1)
        if day.weekday() < 5 and day.isoformat() not in closed:
            out.append(("" if str(day.year) <= known else "約 ") + f"{day.month}/{day.day}")
    return out


def timing_note(scan: dict) -> str:
    """推薦清單上方的說明：用哪天的價格挑的、最早哪天能買。漲跌是挑選前就發生的，常被誤會成推薦後的成績。"""
    day = f"{int(scan['data_date'][5:7])}/{int(scan['data_date'][8:10])}"
    if scan.get("complete"):
        head = f"依 {day} 收盤價挑選" + (f"，最早 {scan['next_open']} 開盤才能買。" if scan.get("next_open") else "。")
    else:
        head = f"依 {day} 還沒收盤的價格挑選，名單可能會變，收盤後才定案。"
    note = head + "「當天」的漲跌在挑選前就發生了，不是推薦後的成績。"
    if any(r.get("again") for r in (scan.get("lists") or {}).get("top", ())):         # 只看得到還在榜上的，會偏好看
        note += "「前次也上榜」只列得出還留在清單上的，掉出去的看不到；整批成績請看「如果當時買了」。"
    return note


def mark_previous(lists: dict[str, list[dict]], hist: dict[str, dict], log: list[dict], data_date: str) -> None:
    """前一批（紀錄裡 data_date 之前最近的那天）也上榜的，加上 again：隔天開盤買到現在的漲跌。舊規則對照組不算上榜。"""
    before = [r for r in log if r["data_date"] < data_date and r["list"] != OLD_TREND]
    last = max((r["data_date"] for r in before), default="")
    symbols = {r["symbol"] for r in before if r["data_date"] == last}
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"
    for key, rows in lists.items():
        for row in rows if key != OLD_TREND else ():
            h = holding(last, hist[row["id"]], 1) if row["id"] in symbols and row["id"] in hist else None
            if h:
                row["again"] = (f"前次 {md(last)} 也上榜：{md(h['dates'][0])} 開盤 {h['entry']:,.2f} → 現在 {row['close']:,.2f}"
                                f"（{row['close'] / h['entry'] - 1:+.1%}，未扣買賣成本）")


def due(batch: dict, n: int, future: list[str]) -> str:
    """這一批第 n 天的結果哪天收盤後會有；已經過了（個股停牌或抓不到資料）就是「—」。"""
    k = n - batch["days"] - 1
    return f"{future[k]} 後" if 0 <= k < len(future) else "—"


def by_acceleration(rows: list[dict]) -> list[dict]:
    """名單上的股票改成依「有沒有營收加速」分組；同一天同一檔出現在好幾份名單只算一次。

    開始標記以前的紀錄（accel 是 None）不列入，也不事後補：當天沒記下的不能當證據。舊規則對照組不算名單。
    """
    out = {}
    for r in rows:
        if r.get("accel") is not None and r["list"] != OLD_TREND:
            out.setdefault((r["data_date"], r["symbol"]), {**r, "list": "accel_on" if r["accel"] else "accel_off"})
    return list(out.values())


def summarize(rows: list[dict]) -> list[dict]:
    """依清單 × 持有天數彙總，最後附上「有 / 沒有營收加速」兩組：筆數、賺錢比例、平均、中位數、平均賺、平均賠、贏 0050 的比例、平均比 0050 多賺多少。

    avg_win / avg_loss 沒有賺（賠）的紀錄時是 None；beat / excess 抓不到 0050 時是 None。
    """
    out = []
    groups = by_acceleration(rows)
    names = sorted({r["list"] for r in rows}) + sorted({r["list"] for r in groups}, reverse=True)      # 有加速的在前
    rows = rows + groups
    for key in names:
        for n in HORIZONS:
            vals = [r[f"r{n}"] for r in rows if r["list"] == key and r[f"r{n}"] is not None]
            if not vals:
                continue
            ex = [r[f"x{n}"] for r in rows if r["list"] == key and r[f"x{n}"] is not None]
            gains, losses = [v for v in vals if v > 0], [v for v in vals if v <= 0]
            out.append({"list": key, "horizon": n, "n": len(vals),
                        "win": float(np.mean([v > 0 for v in vals])), "mean": float(np.mean(vals)),
                        "median": float(np.median(vals)),
                        "avg_win": float(np.mean(gains)) if gains else None,
                        "avg_loss": float(np.mean(losses)) if losses else None,
                        "beat": float(np.mean([v > 0 for v in ex])) if ex else None,
                        "excess": float(np.mean(ex)) if ex else None})
    return out


def fill_ranks(log: list[dict], record: dict) -> int:
    """2026-12-29 以前的紀錄沒存名次：用研究紀錄補。前幾名的順序要跟當天記的完全一樣才補（12-24 那份是 3 天後才掃的，對不上）。"""
    rows = [r for r in log if r["data_date"] == record["data_date"] and r["list"] != OLD_TREND]
    ranks = {p["id"]: p["rank"] for p in record["pool"] if p.get("rank")}
    top = [r["symbol"] for r in rows if r["list"] == "top"]
    todo = [r for r in rows if not r.get("rank") and r["symbol"] in ranks]
    if not top or not todo or [ranks.get(s) for s in top] != list(range(1, len(top) + 1)):
        return 0
    for r in todo:
        r["rank"] = ranks[r["symbol"]]
    return len(todo)


def append_log(log: list[dict], scan: dict) -> list[dict]:
    """網頁版的名單紀錄（桌面版存在 userdata.db）：收盤定案才記、同一資料日只記第一次、太舊的丟掉。"""
    cut = (dt.date.fromisoformat(scan["data_date"]) - dt.timedelta(days=LOG_DAYS)).isoformat()
    log = [{"rules": "v1", **r} for r in log if r["data_date"] >= cut]        # 加版本欄位之前記的都是 v1
    if scan.get("complete") and not any(r["data_date"] == scan["data_date"] for r in log):
        rules = scan.get("rules", {})
        log += [{"data_date": scan["data_date"], "list": key, "symbol": p["id"], "name": p["name"],
                 "market": p["market"], "price": p["close"], "rules": rules.get(key, "v1"),
                 "accel": p.get("accel"), "rank": p.get("rank")}
                for key, items in scan["lists"].items() for p in items[:TRACKED.get(key)]]
    return log
