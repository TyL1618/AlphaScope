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


def _columns(html: str, *columns: int) -> dict[str, list[float]]:
    """彙總表 → {代號: 指定欄位的數字}；任何一欄不是數字的公司略過。"""
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = [re.sub(r"<[^>]+>|&nbsp;", "", x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        if len(cells) > 6 and re.fullmatch(r"\d{4}", cells[0]):
            try:
                out[cells[0]] = [float(cells[k].replace(",", "")) for k in columns]
            except ValueError:
                pass                                                 # 去年沒有營收：沒有年增率
    return out


def parse(html: str) -> dict[str, float]:
    """彙總表 → {代號: 去年同月增減%}。"""
    return {sid: v[0] for sid, v in _columns(html, 6).items()}


def parse_amounts(html: str) -> dict[str, list[float]]:
    """彙總表 → {代號: [當月營收, 去年當月營收]}（千元）。"""
    return _columns(html, 2, 4)


def usable_from(year: int, month: int) -> str:
    """某月營收最早可以拿來用的日期（回算時不偷看未來，實際掃描也照同一條）。"""
    y, m = (year + 1, 1) if month == 12 else (year, month + 1)
    return f"{y}-{m:02d}-{PUBLISHED_DAY:02d}"


def month(year: int, month_: int, parse=parse) -> dict:
    """某一個月、上市櫃全部公司。parse 決定要年增率還是營收金額。"""
    out: dict = {}
    for market in ("sii", "otc"):
        for kind in (0, 1):                                          # 0 本國公司、1 外國公司（KY）
            url = URL.format(market=market, roc=year - 1911, month=month_, kind=kind)
            out.update(parse(net.get_bytes(url, timeout=60).decode("cp950", "replace")))
    if len(out) < 1000:
        raise net.NetError(f"{year}/{month_} 月營收只讀到 {len(out)} 家，網頁格式可能改了")
    return out


def previous(year: int, month_: int) -> tuple[int, int]:
    return (year - 1, 12) if month_ == 1 else (year, month_ - 1)


def latest_month(day: str) -> tuple[int, int]:
    """day 當天看得到的最新一期營收是哪個月。"""
    d = dt.date.fromisoformat(day)
    y, m = previous(d.year, d.month)
    while usable_from(y, m) > day:
        y, m = previous(y, m)
    return y, m


def latest(day: str, fetch=month) -> tuple[str, dict[str, float]]:
    """day 當天看得到的最新一期：("2026/11", {代號: 年增%})。"""
    y, m = latest_month(day)
    return f"{y}/{m:02d}", fetch(y, m)


def growth(months: list[dict[str, list[float]]]) -> dict[str, tuple[float, float]]:
    """連續 12 個月的營收（舊到新）→ {代號: (近 3 個月合計年增率, 近 12 個月合計年增率)}，單位是比例。

    12 個月缺任何一個月、或去年合計不大於 0 的公司不列入。定義跟 research/2026-12-accel/ 驗證時相同，不要改。
    """
    if len(months) != 12:
        raise ValueError(f"要連續 12 個月的營收，拿到 {len(months)} 個月")
    out = {}
    for sid in set(months[0]).intersection(*months[1:]):
        rows = [m[sid] for m in months]
        (now3, old3), (now12, old12) = ([sum(c) for c in zip(*part)] for part in (rows[-3:], rows))
        if old3 > 0 and old12 > 0:
            out[sid] = (now3 / old3 - 1, now12 / old12 - 1)
    return out


def recent_growth(day: str, cache: Path | None = None, progress=lambda msg: None,
                  fetch=lambda y, m: month(y, m, parse_amounts)) -> dict[str, tuple[float, float]]:
    """day 當天看得到的 growth()。

    cache：過去的月份一個月存一個檔，存了就不再抓、也不覆寫。最新一期還會有公司補申報，所以每次重抓、不存，
    等下一期出來、它變成過去的月份才存。
    """
    y, m = latest_month(day)
    months = []
    for back in range(12):
        path = cache / f"{y}-{m:02d}.json" if cache and back else None
        if path and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            progress(f"抓月營收 {y}/{m:02d}…")
            data = fetch(y, m)
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")                       # 寫到一半中斷，不會留下壞掉的快取
                tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
                tmp.replace(path)
        months.append(data)
        y, m = previous(y, m)
    return growth(months[::-1])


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
