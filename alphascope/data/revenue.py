"""月營收年增率（公開資訊觀測站的彙總表，一個市場一個月一頁）。名單規則與歷史回算共用。"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import numpy as np

from alphascope.data import net

URL = "https://mopsov.twse.com.tw/nas/t21/{market}/t21sc03_{roc}_{month}_{kind}.html"
PUBLISHED_DAY = 12          # 月營收法定次月 10 日前公告，遇假日順延；保守抓 12 日起才算看得到


def parse(html: str) -> dict[str, float]:
    """彙總表 → {代號: 去年同月增減%}。"""
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = [re.sub(r"<[^>]+>|&nbsp;", "", x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        if len(cells) > 6 and re.fullmatch(r"\d{4}", cells[0]):
            try:
                out[cells[0]] = float(cells[6].replace(",", ""))
            except ValueError:
                pass                                                 # 去年沒有營收：沒有年增率
    return out


def usable_from(year: int, month: int) -> str:
    """某月營收最早可以拿來用的日期（回算時不偷看未來，實際掃描也照同一條）。"""
    y, m = (year + 1, 1) if month == 12 else (year, month + 1)
    return f"{y}-{m:02d}-{PUBLISHED_DAY:02d}"


def month(year: int, month_: int) -> dict[str, float]:
    """某一個月、上市櫃全部公司。"""
    out: dict[str, float] = {}
    for market in ("sii", "otc"):
        for kind in (0, 1):                                          # 0 本國公司、1 外國公司（KY）
            url = URL.format(market=market, roc=year - 1911, month=month_, kind=kind)
            out.update(parse(net.get_bytes(url, timeout=60).decode("cp950", "replace")))
    if len(out) < 1000:
        raise net.NetError(f"{year}/{month_} 月營收只讀到 {len(out)} 家，網頁格式可能改了")
    return out


def latest(day: str, fetch=month) -> tuple[str, dict[str, float]]:
    """day 當天看得到的最新一期：("2026/11", {代號: 年增%})。"""
    d = dt.date.fromisoformat(day)
    y, m = d.year, d.month
    while True:
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        if usable_from(y, m) <= day:
            return f"{y}/{m:02d}", fetch(y, m)


def series(first: dt.date, last: dt.date, progress=lambda msg: None, cache: Path | None = None,
           fetch=month) -> list[tuple[str, dict[str, float]]]:
    """回算用：[(可用日, {代號: 年增%})]，依可用日排序。

    cache：每個月存一個檔，抓過的不再抓（短時間抓太多頁，觀測站會切斷連線）。
    """
    out, y, m = [], first.year, first.month
    while usable_from(y, m) <= last.isoformat():
        path = cache / f"{y}-{m:02d}.json" if cache else None
        if path and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            data = fetch(y, m)
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data), encoding="utf-8")
        out.append((usable_from(y, m), data))
        progress(f"月營收 {y}/{m:02d}：{len(data)} 家")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def as_of(data: list[tuple[str, dict[str, float]]]):
    """回傳 yoy(代號, 日期)：那一天看得到的最新年增率，沒有就是 None。"""
    dates = [d for d, _ in data]

    def yoy(sid: str, day: str) -> float | None:
        k = int(np.searchsorted(dates, day, side="right")) - 1
        return data[k][1].get(sid) if k >= 0 else None

    return yoy
