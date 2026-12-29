"""使用者自己的資料（持股、歷史名單、模擬交易）：userdata.db。跟股價快取分開，刪快取資料庫不會弄丟。"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from alphascope.analysis.screener import TRACKED

SCHEMA = """
CREATE TABLE IF NOT EXISTS holdings (symbol TEXT PRIMARY KEY, shares REAL NOT NULL, cost REAL);
CREATE TABLE IF NOT EXISTS picks (
    data_date TEXT NOT NULL, list TEXT NOT NULL, symbol TEXT NOT NULL,
    name TEXT, market TEXT, price REAL, reasons TEXT, rules TEXT NOT NULL DEFAULT 'v1', accel INTEGER, rank INTEGER,
    PRIMARY KEY (data_date, list, symbol)
);
CREATE TABLE IF NOT EXISTS docs (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class UserData:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as c, c:
            c.executescript(SCHEMA)
            have = {r[1] for r in c.execute("PRAGMA table_info(picks)")}                 # 舊資料庫補欄位
            for name, kind in (("rules", "TEXT NOT NULL DEFAULT 'v1'"), ("accel", "INTEGER"), ("rank", "INTEGER")):
                if name not in have:
                    c.execute(f"ALTER TABLE picks ADD COLUMN {name} {kind}")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.path), timeout=30)     # 操作很少，每次開一條，跨執行緒最單純

    # ───── 持股 ─────
    def holdings(self) -> list[dict]:
        with closing(self._conn()) as c:
            rows = c.execute("SELECT symbol,shares,cost FROM holdings ORDER BY symbol").fetchall()
        return [{"symbol": s, "shares": n, "cost": k} for s, n, k in rows]

    def set_holding(self, symbol: str, shares: float, cost: float | None = None) -> None:
        with closing(self._conn()) as c, c:
            c.execute("INSERT OR REPLACE INTO holdings(symbol,shares,cost) VALUES (?,?,?)", (symbol, shares, cost))

    def remove_holding(self, symbol: str) -> None:
        with closing(self._conn()) as c, c:
            c.execute("DELETE FROM holdings WHERE symbol=?", (symbol,))

    # ───── 名單紀錄 ─────
    def record_scan(self, scan: dict) -> int:
        """收盤定案的掃描才記；同一個資料日只記第一次（避免多掃幾次挑好看的）。回傳新增筆數。"""
        if not scan.get("complete"):
            return 0
        with closing(self._conn()) as c, c:
            if c.execute("SELECT 1 FROM picks WHERE data_date=? LIMIT 1", (scan["data_date"],)).fetchone():
                return 0
            rules = scan.get("rules", {})
            rows = [(scan["data_date"], key, p["id"], p["name"], p["market"], p["close"],
                     json.dumps(p["reasons"], ensure_ascii=False), rules.get(key, "v1"), p.get("accel"), p.get("rank"))
                    for key, items in scan["lists"].items() for p in items[:TRACKED.get(key)]]
            c.executemany("INSERT OR IGNORE INTO picks(data_date,list,symbol,name,market,price,reasons,rules,accel,rank) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
            return len(rows)

    def picks(self, since: str = "") -> list[dict]:
        """照記錄的順序（rowid）：推薦排行是照名次記的，2026-12-29 以前沒存名次，要靠這個順序。"""
        with closing(self._conn()) as c:
            rows = c.execute("SELECT data_date,list,symbol,name,market,price,rules,accel,rank FROM picks "
                             "WHERE data_date>=? ORDER BY data_date DESC, rowid", (since,)).fetchall()
        keys = ("data_date", "list", "symbol", "name", "market", "price", "rules", "accel", "rank")
        return [{**dict(zip(keys, r)), "accel": None if r[7] is None else bool(r[7])} for r in rows]

    # ───── JSON 文件（模擬交易帳戶、自組策略） ─────
    def doc(self, key: str) -> str | None:
        with closing(self._conn()) as c:
            row = c.execute("SELECT value FROM docs WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_doc(self, key: str, value: str) -> None:
        with closing(self._conn()) as c, c:
            c.execute("INSERT OR REPLACE INTO docs(key,value) VALUES (?,?)", (key, value))
