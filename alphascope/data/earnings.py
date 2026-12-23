"""公開資訊觀測站的季報每股盈餘（EPS）。上市與上櫃各一頁，數字是「年初累計」。

季報有法定公告期限，過了期限隔天才當作看得到（跟回算用同一套日期，不偷看）。
"""
from __future__ import annotations

import re
import time

from alphascope.data.net import NetError, get_bytes

URL = "https://mopsov.twse.com.tw/mops/web/ajax_t163sb04"
AVAILABLE = {1: (0, "05-16"), 2: (0, "08-15"), 3: (0, "11-15"), 4: (1, "04-01")}     # 季: (隔幾年, 月-日)
MIN_ROWS = 1000
_cache: dict[tuple, dict] = {}


def parse(html: str) -> dict[str, float]:
    """綜合損益彙總表（分產業很多張）：第一欄代號、最後一欄基本每股盈餘。"""
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = [re.sub(r"<[^>]+>|&nbsp;", "", x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        if len(cells) > 5 and re.fullmatch(r"\d{4}", cells[0]):
            try:
                out[cells[0]] = float(cells[-1].replace(",", ""))
            except ValueError:
                pass
    return out


def season(year: int, q: int) -> dict[str, float]:
    if (year, q) not in _cache:
        out: dict[str, float] = {}
        for market in ("sii", "otc"):
            raw = get_bytes(URL, {"encodeURIComponent": 1, "step": 1, "firstin": 1, "off": 1, "TYPEK": market,
                                  "year": year - 1911, "season": f"{q:02d}"}, timeout=60)
            out.update(parse(raw.decode("utf-8", "replace")))
            time.sleep(2)
        if len(out) < MIN_ROWS:
            raise NetError(f"{year} 年第 {q} 季只讀到 {len(out)} 家 EPS")
        _cache[(year, q)] = out
    return _cache[(year, q)]


def latest_season(day: str) -> tuple[int, int]:
    """day（YYYY-MM-DD）當天看得到的最新一季。"""
    year = int(day[:4])
    for y in (year, year - 1, year - 2):
        for q in (4, 3, 2, 1):
            add, md = AVAILABLE[q]
            if f"{y + add}-{md}" <= day:
                return y, q
    raise ValueError(day)


def latest(day: str) -> tuple[str, dict[str, tuple[float, float | None]]]:
    """(季別標籤, {代號: (累計 EPS, 比去年同期多幾元或 None)})。"""
    y, q = latest_season(day)
    now, old = season(y, q), season(y - 1, q)
    return f"{y}Q{q}", {sid: (v, v - old[sid] if sid in old else None) for sid, v in now.items()}
