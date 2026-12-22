"""SQLite 儲存（標準庫，單檔、免伺服器）。位置：app_paths.data_dir()/alphascope.db。

- 每個執行緒自己一條連線（背景抓資料、主執行緒讀資料互不干擾），WAL 模式讓讀寫可並行。
- prices 以「Yahoo 代號」當鍵（2330.TW / 6488.TWO / ^TWII / TWD=X），個股、指數、匯率同一張表。
- cache 存 FinMind 等 JSON 回應，附抓取時間，由 service 決定多久算過期。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS symbols (
    id TEXT PRIMARY KEY, name TEXT, market TEXT, industry TEXT, kind TEXT
);
CREATE TABLE IF NOT EXISTS prices (
    sym TEXT NOT NULL, d TEXT NOT NULL,
    o REAL, h REAL, l REAL, c REAL, v REAL,
    PRIMARY KEY (sym, d)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS dividends (
    sym TEXT NOT NULL, d TEXT NOT NULL, amount REAL, PRIMARY KEY (sym, d)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS splits (
    sym TEXT NOT NULL, d TEXT NOT NULL, ratio REAL, PRIMARY KEY (sym, d)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, fetched_at REAL, payload TEXT);
"""


class PriceData:
    """一檔商品的日 K（numpy 陣列）＋配息。dates 是 'YYYY-MM-DD' 字串陣列。"""
    __slots__ = ("sym", "dates", "open", "high", "low", "close", "volume", "dividends", "splits")

    def __init__(self, sym, dates, o, h, l, c, v, dividends=None, splits=None):
        self.sym = sym
        self.dates = np.asarray(dates, dtype=object)
        self.open = np.asarray(o, dtype=float)
        self.high = np.asarray(h, dtype=float)
        self.low = np.asarray(l, dtype=float)
        self.close = np.asarray(c, dtype=float)
        self.volume = np.asarray(v, dtype=float)
        self.dividends = list(dividends or [])   # [(date, amount)]
        self.splits = list(splits or [])

    def __len__(self):
        return len(self.close)

    @property
    def empty(self) -> bool:
        return len(self.close) == 0

    def slice(self, start: int, end: int | None = None) -> "PriceData":
        s = slice(start, end)
        d0 = self.dates[start] if len(self.dates) and start < len(self.dates) else "9999"
        d1 = self.dates[(end or len(self.dates)) - 1] if len(self.dates) else "0000"
        return PriceData(self.sym, self.dates[s], self.open[s], self.high[s], self.low[s],
                         self.close[s], self.volume[s],
                         [x for x in self.dividends if d0 <= x[0] <= d1],
                         [x for x in self.splits if d0 <= x[0] <= d1])

    def dividend_array(self) -> np.ndarray:
        """每個交易日的每股現金股利（除息日當天有值，其他為 0）。

        配息日若剛好不是交易日（資料源偶爾會這樣），掛到之後最近的交易日。
        """
        out = np.zeros(len(self.close))
        if not self.dividends or self.empty:
            return out
        idx = np.searchsorted(self.dates.astype(str), np.array([d for d, _ in self.dividends], dtype=str))
        for (d, amt), i in zip(self.dividends, idx):
            if i < len(out):
                out[i] += amt
        return out


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.path), timeout=30)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        return conn

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    # ───── symbols ─────
    def replace_symbols(self, rows: list[dict]) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM symbols")
            c.executemany("INSERT OR REPLACE INTO symbols(id,name,market,industry,kind) VALUES (?,?,?,?,?)",
                          [(r["id"], r["name"], r["market"], r["industry"], r["kind"]) for r in rows])

    def symbols(self) -> list[dict]:
        cur = self._conn().execute("SELECT id,name,market,industry,kind FROM symbols ORDER BY id")
        return [dict(zip(("id", "name", "market", "industry", "kind"), r)) for r in cur.fetchall()]

    def symbol(self, sid: str) -> dict | None:
        r = self._conn().execute("SELECT id,name,market,industry,kind FROM symbols WHERE id=?", (sid,)).fetchone()
        return dict(zip(("id", "name", "market", "industry", "kind"), r)) if r else None

    def symbol_count(self) -> int:
        return int(self._conn().execute("SELECT COUNT(*) FROM symbols").fetchone()[0])

    # ───── prices ─────
    def upsert_prices(self, sym: str, rows: list[tuple]) -> int:
        if not rows:
            return 0
        with self._conn() as c:
            c.executemany("INSERT OR REPLACE INTO prices(sym,d,o,h,l,c,v) VALUES (?,?,?,?,?,?,?)",
                          [(sym, *r) for r in rows])
        return len(rows)

    def replace_events(self, sym: str, dividends: list[tuple], splits: list[tuple]) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM dividends WHERE sym=?", (sym,))
            c.executemany("INSERT OR REPLACE INTO dividends(sym,d,amount) VALUES (?,?,?)",
                          [(sym, d, a) for d, a in dividends])
            c.execute("DELETE FROM splits WHERE sym=?", (sym,))
            c.executemany("INSERT OR REPLACE INTO splits(sym,d,ratio) VALUES (?,?,?)",
                          [(sym, d, r) for d, r in splits])

    def merge_dividends(self, sym: str, dividends: list[tuple]) -> None:
        with self._conn() as c:
            c.executemany("INSERT OR REPLACE INTO dividends(sym,d,amount) VALUES (?,?,?)",
                          [(sym, d, a) for d, a in dividends])

    def last_price_date(self, sym: str) -> str | None:
        r = self._conn().execute("SELECT MAX(d) FROM prices WHERE sym=?", (sym,)).fetchone()
        return r[0] if r and r[0] else None

    def delete_prices(self, sym: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM prices WHERE sym=?", (sym,))

    def load_prices(self, sym: str, start: str | None = None) -> PriceData:
        conn = self._conn()
        if start:
            cur = conn.execute("SELECT d,o,h,l,c,v FROM prices WHERE sym=? AND d>=? ORDER BY d", (sym, start))
        else:
            cur = conn.execute("SELECT d,o,h,l,c,v FROM prices WHERE sym=? ORDER BY d", (sym,))
        rows = cur.fetchall()
        divs = conn.execute("SELECT d,amount FROM dividends WHERE sym=? ORDER BY d", (sym,)).fetchall()
        spl = conn.execute("SELECT d,ratio FROM splits WHERE sym=? ORDER BY d", (sym,)).fetchall()
        if not rows:
            return PriceData(sym, [], [], [], [], [], [], divs, spl)
        cols = list(zip(*rows))
        return PriceData(sym, cols[0], cols[1], cols[2], cols[3], cols[4], cols[5], divs, spl)

    # ───── meta / cache ─────
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        r = self._conn().execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else default

    def set_meta(self, key: str, value: str) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)", (key, value))

    def get_cache(self, key: str, max_age: float | None = None):
        """回傳 (payload, fetched_at)；不存在或超過 max_age 秒回傳 (None, fetched_at|None)。"""
        r = self._conn().execute("SELECT fetched_at,payload FROM cache WHERE key=?", (key,)).fetchone()
        if not r:
            return None, None
        fetched_at, payload = r
        if max_age is not None and time.time() - fetched_at > max_age:
            return None, fetched_at
        try:
            return json.loads(payload), fetched_at
        except ValueError:
            return None, fetched_at

    def get_cache_any_age(self, key: str):
        r = self._conn().execute("SELECT fetched_at,payload FROM cache WHERE key=?", (key,)).fetchone()
        if not r:
            return None, None
        try:
            return json.loads(r[1]), r[0]
        except ValueError:
            return None, r[0]

    def set_cache(self, key: str, payload) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO cache(key,fetched_at,payload) VALUES (?,?,?)",
                      (key, time.time(), json.dumps(payload, ensure_ascii=False)))

    def clear_cache(self) -> int:
        """清掉所有暫存（基本面、期貨、除權息、盤中即時價）；股價表不動。回傳刪了幾筆。"""
        with self._conn() as c:
            n = c.execute("DELETE FROM cache").rowcount
            c.execute("DELETE FROM meta WHERE key LIKE 'px_fetched:%'")   # 讓股價下次也重新檢查更新
        return n
