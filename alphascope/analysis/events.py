"""事件日曆（純函式）：除權息預告、休市、固定期限（月營收 / 財報 / 台指期結算）、美國聯準會利率決議。"""
from __future__ import annotations

import datetime as dt

# 利率決議日（兩天會議的第二天，美國時間）。來源：federalreserve.gov/monetarypolicy/fomccalendars.htm
# （2026-12-22 抓取，頁面最後更新 2026-12-09）。2028 年起要更新這張表。
FOMC = ["2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15",
        "2027-10-27", "2027-11-17"]

CATEGORIES = {"exdiv": "除權息", "holiday": "休市", "deadline": "公布期限", "futures": "期貨結算", "fed": "美國利率"}


def third_wednesday(year: int, month: int) -> dt.date:
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(2 - first.weekday()) % 7 + 14)


def next_business_day(d: dt.date, closed: set[str]) -> dt.date:
    while d.weekday() >= 5 or d.isoformat() in closed:
        d += dt.timedelta(days=1)
    return d


def fixed_events(start: dt.date, end: dt.date, closed: set[str]) -> list[dict]:
    """依法規 / 交易所規則推得出來的日子。期限遇假日順延；實際公布可能更早。"""
    out = []
    months, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    reports = {3: (31, "年報（去年全年）"), 5: (15, "第 1 季財報"), 8: (14, "第 2 季財報"), 11: (14, "第 3 季財報")}
    for y, m in months:
        d = next_business_day(dt.date(y, m, 10), closed)
        out.append({"date": d.isoformat(), "cat": "deadline", "title": "上月營收公布期限",
                    "note": "上市櫃公司最晚這天公布上個月營收", "term": "revenue"})
        if m in reports:
            day, name = reports[m]
            d = next_business_day(dt.date(y, m, day), closed)
            out.append({"date": d.isoformat(), "cat": "deadline", "title": f"{name}公布期限",
                        "note": "一般公司的期限；金融業等另有規定", "term": "eps"})
        d = next_business_day(third_wednesday(y, m), closed)
        out.append({"date": d.isoformat(), "cat": "futures", "title": "台指期結算日",
                    "note": "月合約結算，尾盤容易震盪", "term": "settlement"})
    for iso in FOMC:
        out.append({"date": iso, "cat": "fed", "title": "美國聯準會利率決議",
                    "note": "台灣時間隔天凌晨公布，影響全球股市", "term": "fomc"})
    return out


def build(start: dt.date, days: int, exdiv: list[dict], holidays: list[dict],
          mine: set[str] = frozenset()) -> list[dict]:
    """合併成一張依日期排序的清單。mine：使用者持股代號（會標記出來）。"""
    end = start + dt.timedelta(days=days)
    closed = {h["date"] for h in holidays}
    out = fixed_events(start, end, closed)
    for h in holidays:
        out.append({"date": h["date"], "cat": "holiday", "title": h["name"], "note": "台股休市或不交割", "term": None})
    for x in exdiv:
        parts = []
        if x.get("cash"):
            parts.append(f"現金股利 {x['cash']:g} 元")
        if x.get("stock"):
            parts.append(f"配股率 {x['stock']:g}")
        out.append({"date": x["date"], "cat": "exdiv", "symbol": x["id"], "mine": x["id"] in mine,
                    "title": f"{x['id']} {x['name']} 除{x['kind'] or '息'}",
                    "note": "、".join(parts) or "金額尚未公告", "term": "ex_dividend"})
    a, b = start.isoformat(), end.isoformat()
    return sorted((e for e in out if a <= e["date"] <= b), key=lambda e: (e["date"], e["cat"], e["title"]))
