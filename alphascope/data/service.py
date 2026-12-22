"""資料服務：GUI 與分析層唯一的資料入口。負責「先看本機、過期才連網、連網失敗用舊資料頂著」。

所有方法都可能做網路 I/O，GUI 一律在背景執行緒呼叫（見 alphascope/ui/worker.py）。

日 K 的來源（2026-12 定案，原因見 adjust.py 開頭）：
- 台股（.TW / .TWO）：FinMind 官方「原始」日 K ＋ 除權息結果 ＋ 分割參考價，載入時由 adjust.apply_events 自己調整。
  盤中 FinMind 還沒有今天的資料，用 Yahoo 的即時 K 棒暫時補在最後（不寫進資料庫）。
  FinMind 失敗（額度用完等）才退回 Yahoo 整段（品質較差，meta 記 src=yahoo）。
- 指數 / 國際行情 / 匯率：Yahoo。
"""
from __future__ import annotations

import datetime as dt
import threading
import time

from alphascope.data import adjust, sources
from alphascope.data.net import NetError
from alphascope.data.store import PriceData, Store

TPE = dt.timezone(dt.timedelta(hours=8))
FULL_HISTORY_START = dt.date(1995, 1, 1)

# 市場總覽用的國際 / 指數商品（Yahoo 代號, 顯示名, 分組, 名詞百科 id）
GLOBAL_SYMBOLS = [
    ("^TWII", "台灣加權指數", "tw", "taiex"),
    ("^GSPC", "美股 S&P 500", "us", "sp500"),
    ("^IXIC", "那斯達克", "us", "nasdaq"),
    ("^DJI", "道瓊工業", "us", "dow"),
    ("^SOX", "費城半導體", "us", "sox"),
    ("TSM", "台積電 ADR", "us", "adr"),
    ("^VIX", "VIX 恐慌指數", "risk", "vix"),
    ("TWD=X", "美元兌台幣", "fx", "usdtwd"),
    ("^N225", "日經 225", "asia", "nikkei"),
    ("^KS11", "韓國綜合", "asia", "kospi"),
]

# 名稱 -> 代號 的常見別名（使用者打中文也找得到指數）
INDEX_ALIASES = {"大盤": "^TWII", "加權": "^TWII", "加權指數": "^TWII", "台股": "^TWII"}


def now_tpe() -> dt.datetime:
    return dt.datetime.now(TPE)


def last_close_moment(now: dt.datetime | None = None) -> dt.datetime:
    """最近一次「台股盤後資料應該已經出來」的時間點（平日 14:30）。週末回推到週五。"""
    now = now or now_tpe()
    t = now.replace(hour=14, minute=30, second=0, microsecond=0)
    if now < t:
        t -= dt.timedelta(days=1)
    while t.weekday() >= 5:
        t -= dt.timedelta(days=1)
    return t


def is_trading_hours(now: dt.datetime | None = None) -> bool:
    now = now or now_tpe()
    if now.weekday() >= 5:
        return False
    m = now.hour * 60 + now.minute
    return 9 * 60 <= m <= 13 * 60 + 35


def is_price_stale(last_fetch_ts: float | None, now: dt.datetime | None = None) -> bool:
    """行情要不要重抓：盤中 15 分鐘一次；盤後只要在「最近收盤時刻」之後抓過就不用再抓。"""
    if not last_fetch_ts:
        return True
    now = now or now_tpe()
    fetched = dt.datetime.fromtimestamp(last_fetch_ts, TPE)
    if is_trading_hours(now):
        return (now - fetched).total_seconds() > 15 * 60
    return fetched < last_close_moment(now)


def is_tw(ysym: str) -> bool:
    return ysym.endswith((".TW", ".TWO"))


class DataService:
    FULL_REFRESH_DAYS = 30          # 每隔多久整段重抓一次（吸收資料源回溯修正）

    def __init__(self, store: Store, finmind_token=lambda: ""):
        self.store = store
        self._token = finmind_token
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def _lock_for(self, key: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(key, threading.Lock())

    # ───────────────── 股票清單 ─────────────────
    def ensure_symbols(self, max_age_days: float = 7) -> int:
        """股票清單（上市 / 上櫃 / 興櫃 / ETF）。一週更新一次；抓不到就沿用舊的。"""
        last = float(self.store.get_meta("symbols_fetched_at", "0") or 0)
        if self.store.symbol_count() and time.time() - last < max_age_days * 86400:
            return self.store.symbol_count()
        with self._lock_for("symbols"):
            try:
                rows = sources.parse_stock_info(sources.finmind("TaiwanStockInfo", token=self._token() or None))
            except NetError:
                if self.store.symbol_count():
                    return self.store.symbol_count()
                raise
            if rows:
                self.store.replace_symbols(rows)
                self.store.set_meta("symbols_fetched_at", str(time.time()))
        return self.store.symbol_count()

    def search(self, text: str, limit: int = 30) -> list[dict]:
        """依代號前綴或名稱關鍵字找股票（ETF、指數也算）。代號完全符合的排最前面。"""
        t = (text or "").strip().upper()
        if not t:
            return []
        out = []
        if t in INDEX_ALIASES or t == "^TWII":
            out.append({"id": "^TWII", "name": "台灣加權指數", "market": "index", "industry": "指數", "kind": "index"})
        exact, prefix, name_hit = [], [], []
        for s in self.store.symbols():
            sid, name = s["id"].upper(), s["name"]
            if sid == t:
                exact.append(s)
            elif sid.startswith(t):
                prefix.append(s)
            elif t in name.upper():
                name_hit.append(s)
        prefix.sort(key=lambda s: (len(s["id"]), s["id"]))
        out += exact + prefix + name_hit
        return out[:limit]

    def resolve(self, text: str) -> dict | None:
        """使用者輸入（2330 / 2330.TW / 台積電 / 大盤）-> 商品資訊 dict，含 yahoo 代號。"""
        t = (text or "").strip()
        if not t:
            return None
        if t in INDEX_ALIASES or t.upper() == "^TWII":
            return {"id": "^TWII", "name": "台灣加權指數", "market": "index", "industry": "指數",
                    "kind": "index", "yahoo": "^TWII"}
        base = t.upper().replace(".TWO", "").replace(".TW", "")
        info = self.store.symbol(base)
        if info is None:
            hits = [h for h in self.search(t, limit=5) if h["kind"] != "index"]
            info = hits[0] if hits else None
        if info is None:
            if base.isalnum() and 4 <= len(base) <= 6:   # 清單還沒載入：先當上市股試試
                return {"id": base, "name": base, "market": "twse", "industry": "", "kind":
                        "etf" if base.startswith("00") else "stock", "yahoo": f"{base}.TW"}
            return None
        info = dict(info)
        info["yahoo"] = sources.yahoo_symbol(info["id"], info["market"])
        return info

    # ───────────────── 日 K ─────────────────
    def get_prices(self, ysym: str, refresh: bool = True, force_full: bool = False) -> PriceData:
        """取得一檔商品的完整日 K（台股已做除權息 / 分割調整）。連網失敗就回本機現有的。"""
        if refresh:
            try:
                self.update_prices(ysym, force_full=force_full)
            except NetError:
                if self.store.last_price_date(ysym) is None:
                    raise
        return self.load_prices(ysym)

    def load_prices(self, ysym: str) -> PriceData:
        """只讀本機：台股套用事件調整並接上盤中即時 K 棒。"""
        raw = self.store.load_prices(ysym)
        if raw.empty or not is_tw(ysym):
            return raw
        live, _ = self.store.get_cache_any_age(f"live:{ysym}")
        dates, o, h, l, c, v = (list(raw.dates), list(raw.open), list(raw.high), list(raw.low),
                                list(raw.close), list(raw.volume))
        if live and str(live[0]) > dates[-1]:
            d, lo_, lh, ll, lc, lv = live
            dates.append(str(d)); o.append(lo_); h.append(lh); l.append(ll); c.append(lc); v.append(lv)
        if self.store.get_meta(f"src:{ysym}") == "yahoo":
            return PriceData(ysym, dates, o, h, l, c, v, raw.dividends, raw.splits)
        info = self.store.symbol(ysym.split(".")[0])
        kind = info["kind"] if info else ("etf" if ysym.startswith("00") else "stock")
        ao, ah, al, ac, av, cash, applied = adjust.apply_events(
            dates, o, h, l, c, v, raw.dividends, raw.splits, kind=kind)
        return PriceData(ysym, dates, ao, ah, al, ac, av, cash, applied)

    def update_prices(self, ysym: str, force_full: bool = False) -> bool:
        with self._lock_for("px:" + ysym):
            last_fetch = float(self.store.get_meta(f"px_fetched:{ysym}", "0") or 0)
            if not force_full and not is_price_stale(last_fetch):
                return False
            if is_tw(ysym):
                try:
                    self._update_tw(ysym, force_full)
                    self.store.set_meta(f"src:{ysym}", "finmind")
                except NetError:
                    if self.store.get_meta(f"src:{ysym}") == "finmind" and self.store.last_price_date(ysym):
                        raise                         # 已有官方資料：這次失敗就先用舊的
                    self._update_yahoo(ysym, force_full)
                    self.store.set_meta(f"src:{ysym}", "yahoo")
                self._update_live_bar(ysym)
            else:
                self._update_yahoo(ysym, force_full)
            self.store.set_meta(f"px_fetched:{ysym}", str(time.time()))
            return True

    def _need_full(self, ysym: str, force_full: bool) -> bool:
        last_full = float(self.store.get_meta(f"px_full:{ysym}", "0") or 0)
        return force_full or self.store.last_price_date(ysym) is None or \
            time.time() - last_full > self.FULL_REFRESH_DAYS * 86400

    def _update_tw(self, ysym: str, force_full: bool) -> None:
        sid = ysym.split(".")[0]
        tok = self._token() or None
        if self.store.get_meta(f"src:{ysym}") == "yahoo":
            force_full = True                     # 之前是 Yahoo 的資料：整段換成官方的
        if self._need_full(ysym, force_full):
            rows = adjust.parse_finmind_prices(sources.finmind("TaiwanStockPrice", sid, "1990-01-01", token=tok))
            if not rows:
                raise NetError(f"FinMind 沒有 {sid} 的日 K")
            self.store.delete_prices(ysym)
            self.store.upsert_prices(ysym, rows)
            self.store.set_meta(f"px_full:{ysym}", str(time.time()))
        else:
            start = (dt.date.fromisoformat(self.store.last_price_date(ysym)) - dt.timedelta(days=10)).isoformat()
            rows = adjust.parse_finmind_prices(sources.finmind("TaiwanStockPrice", sid, start, token=tok))
            self.store.upsert_prices(ysym, rows)
        # 除權息 / 分割：整段抓（資料很小），半天更新一次
        div_rows = self.finmind_cached("TaiwanStockDividendResult", sid, "1990-01-01", max_age=12 * 3600)
        split_rows = self.finmind_cached("TaiwanStockSplitPrice", sid, "1990-01-01", max_age=12 * 3600)
        cash, factor = adjust.parse_dividend_result(div_rows)
        factor += adjust.parse_split_price(split_rows)
        self.store.replace_events(ysym, cash, factor)

    def _update_live_bar(self, ysym: str) -> None:
        """盤中 / 盤後資料還沒進 FinMind 時，用 Yahoo 最近一根 K 棒暫時補上（只放快取，不進資料庫）。"""
        try:
            data = sources.yahoo_chart(ysym, range_="5d")
        except NetError:
            return
        rows = [r for r in data["rows"] if r[5] > 0]
        if rows:
            self.store.set_cache(f"live:{ysym}", list(rows[-1]))
        meta = data.get("meta") or {}
        name = meta.get("longName") or meta.get("shortName")
        if name:
            self.store.set_meta(f"name:{ysym}", str(name))

    def _update_yahoo(self, ysym: str, force_full: bool) -> None:
        if not self._need_full(ysym, force_full):
            start = dt.date.fromisoformat(self.store.last_price_date(ysym)) - dt.timedelta(days=12)
            data = sources.yahoo_chart(ysym, start=start)
            if not self._overlap_mismatch(ysym, data["rows"]):
                self.store.upsert_prices(ysym, data["rows"])
                self.store.merge_dividends(ysym, data["dividends"])
                self._save_name(ysym, data)
                return
        # 不能用 range=max：Yahoo 會自動把日 K 降成月 K。改用起始時間戳強制拿日 K。
        data = sources.yahoo_chart(ysym, start=FULL_HISTORY_START)
        rows = data["rows"]
        if is_tw(ysym):                            # 停牌期間塞的假 K 棒（量 0、四價相同）
            rows = [r for r in rows if r[5] > 0]
        self.store.delete_prices(ysym)
        self.store.upsert_prices(ysym, rows)
        self.store.replace_events(ysym, data["dividends"], [])
        self.store.set_meta(f"px_full:{ysym}", str(time.time()))
        self._save_name(ysym, data)

    def _save_name(self, ysym: str, data: dict) -> None:
        meta = data.get("meta") or {}
        name = meta.get("longName") or meta.get("shortName")
        if name:
            self.store.set_meta(f"name:{ysym}", str(name))

    def _overlap_mismatch(self, ysym: str, rows: list[tuple]) -> bool:
        if not rows:
            return False
        have = self.store.load_prices(ysym, start=rows[0][0])
        if have.empty:
            return False
        local = dict(zip(have.dates, have.close))
        for d, _o, _h, _l, c, _v in rows[:-1]:          # 最後一筆可能是盤中即時價，不比
            lc = local.get(d)
            if lc and c and abs(lc - c) / lc > 0.005:
                return True
        return False

    def price_fetched_at(self, ysym: str) -> float:
        return float(self.store.get_meta(f"px_fetched:{ysym}", "0") or 0)

    def price_source(self, ysym: str) -> str:
        if not is_tw(ysym):
            return "Yahoo Finance"
        return "證交所 / 櫃買官方（經 FinMind）" if self.store.get_meta(f"src:{ysym}") == "finmind" \
            else "Yahoo Finance（備援）"

    # ───────────────── FinMind 資料集（含快取） ─────────────────
    def finmind_cached(self, dataset: str, data_id: str | None, start_date: str,
                       max_age: float = 6 * 3600) -> list[dict]:
        key = f"fm:{dataset}:{data_id or ''}:{start_date}"
        payload, _ = self.store.get_cache(key, max_age=max_age)
        if payload is not None:
            return payload
        try:
            rows = sources.finmind(dataset, data_id, start_date, token=self._token() or None)
        except NetError:
            old, _ = self.store.get_cache_any_age(key)
            if old is not None:
                return old
            raise
        self.store.set_cache(key, rows)
        return rows

    def fundamentals(self, sid: str) -> dict:
        """個股基本面 / 籌碼面（抓不到的欄位就是空 list，不讓整頁失敗）。

        start_date 對齊到月初：快取鍵才會在同一個月內固定，不會每天換一個鍵重抓。
        """
        today = now_tpe().date()

        def month_start(days_back: int) -> str:
            d = today - dt.timedelta(days=days_back)
            return d.replace(day=1).isoformat()

        out = {"errors": []}
        jobs = {
            "per": ("TaiwanStockPER", month_start(400), 12 * 3600),
            "revenue": ("TaiwanStockMonthRevenue", month_start(800), 24 * 3600),
            "margin": ("TaiwanStockMarginPurchaseShortSale", month_start(60), 6 * 3600),
            "inst": ("TaiwanStockInstitutionalInvestorsBuySell", month_start(45), 6 * 3600),
        }
        for k, (ds, start, age) in jobs.items():
            try:
                out[k] = self.finmind_cached(ds, sid, start, max_age=age)
            except NetError as e:
                out[k] = []
                out["errors"].append(f"{k}: {e}")
        return out

    def futures_overview(self) -> dict:
        """台指期（日盤 + 夜盤）與外資台指期未平倉。"""
        d = now_tpe().date() - dt.timedelta(days=21)
        start = d.replace(day=1).isoformat() if d.day < 15 else d.replace(day=15).isoformat()
        out = {"errors": []}
        try:
            out["tx"] = self.finmind_cached("TaiwanFuturesDaily", "TX", start, max_age=1800)
        except NetError as e:
            out["tx"] = []
            out["errors"].append(str(e))
        try:
            out["tx_inst"] = self.finmind_cached("TaiwanFuturesInstitutionalInvestors", "TX", start, max_age=3600)
        except NetError as e:
            out["tx_inst"] = []
            out["errors"].append(str(e))
        return out

    def display_name(self, ysym: str) -> str:
        for s, name, *_ in GLOBAL_SYMBOLS:
            if s == ysym:
                return name
        base = ysym.split(".")[0]
        info = self.store.symbol(base)
        if info:
            return info["name"]
        return self.store.get_meta(f"name:{ysym}") or ysym
