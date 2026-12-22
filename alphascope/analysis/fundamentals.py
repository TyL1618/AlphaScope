"""基本面 / 籌碼面資料整理（FinMind 原始列 -> 頁面要顯示的數字）。純函式。"""
from __future__ import annotations

from collections import defaultdict

import numpy as np

INST_GROUP = {
    "Foreign_Investor": "外資", "Foreign_Dealer_Self": "外資",
    "Investment_Trust": "投信",
    "Dealer_self": "自營商", "Dealer_Hedging": "自營商",
}


def valuation(per_rows: list[dict]) -> dict:
    """最新本益比 / 股價淨值比 / 殖利率，以及它們在近一年的百分位（越高 = 相對越貴 / 殖利率越高）。"""
    rows = sorted((r for r in per_rows if r.get("date")), key=lambda r: r["date"])
    if not rows:
        return {}
    last = rows[-1]

    def pct(key):
        arr = np.array([float(r.get(key) or 0) for r in rows], dtype=float)
        arr = arr[arr > 0]
        v = float(last.get(key) or 0)
        if len(arr) < 20 or v <= 0:
            return float("nan")
        return float((arr < v).mean() * 100)

    return {"date": last["date"], "per": float(last.get("PER") or 0), "pbr": float(last.get("PBR") or 0),
            "yield": float(last.get("dividend_yield") or 0) / 100,
            "per_pct": pct("PER"), "pbr_pct": pct("PBR"), "yield_pct": pct("dividend_yield")}


def revenue_table(rows: list[dict], months: int = 13) -> list[dict]:
    """月營收：最近 months 個月，附年增率（跟去年同月比）與月增率。"""
    by = {}
    for r in rows:
        try:
            y, m = int(r["revenue_year"]), int(r["revenue_month"])
            by[(y, m)] = float(r["revenue"])
        except (KeyError, TypeError, ValueError):
            continue
    keys = sorted(by)
    out = []
    for y, m in keys[-months:]:
        rev = by[(y, m)]
        prev_y = by.get((y - 1, m))
        pm = (y, m - 1) if m > 1 else (y - 1, 12)
        prev_m = by.get(pm)
        out.append({"ym": f"{y}/{m:02d}", "revenue": rev,
                    "yoy": rev / prev_y - 1 if prev_y else float("nan"),
                    "mom": rev / prev_m - 1 if prev_m else float("nan")})
    return out


def institutional(rows: list[dict], days: int = 10) -> dict:
    """三大法人每日買賣超（張）與近 days 日合計。"""
    per_day: dict[str, dict[str, float]] = defaultdict(lambda: {"外資": 0.0, "投信": 0.0, "自營商": 0.0})
    for r in rows:
        g = INST_GROUP.get(str(r.get("name")))
        if not g:
            continue
        try:
            per_day[str(r["date"])][g] += (float(r.get("buy") or 0) - float(r.get("sell") or 0)) / 1000
        except (TypeError, ValueError):
            continue
    dates = sorted(per_day)[-days:]
    table = [{"date": d, **per_day[d], "合計": sum(per_day[d].values())} for d in dates]
    sums = {g: sum(t[g] for t in table) for g in ("外資", "投信", "自營商", "合計")}
    streak = {g: _streak([t[g] for t in table]) for g in ("外資", "投信")}
    return {"table": table, "sums": sums, "streak": streak}


def _streak(vals: list[float]) -> int:
    """從最後一天往回數，連續同方向幾天：+3 = 連 3 買、-2 = 連 2 賣、0 = 最後一天持平。"""
    s = 0
    for v in reversed(vals):
        sign = 1 if v > 0 else -1 if v < 0 else 0
        if sign == 0 or (s != 0 and (s > 0) != (sign > 0)):
            break
        s += sign
    return s


def margin(rows: list[dict]) -> dict:
    rows = sorted((r for r in rows if r.get("date")), key=lambda r: r["date"])
    if not rows:
        return {}
    last, first = rows[-1], rows[0]
    mb = float(last.get("MarginPurchaseTodayBalance") or 0)
    sb = float(last.get("ShortSaleTodayBalance") or 0)
    lim = float(last.get("MarginPurchaseLimit") or 0)
    return {"date": last["date"], "margin": mb, "short": sb,
            "margin_chg": mb - float(first.get("MarginPurchaseTodayBalance") or 0),
            "short_chg": sb - float(first.get("ShortSaleTodayBalance") or 0),
            "since": first["date"], "usage": mb / lim if lim else float("nan"),
            "short_ratio": sb / mb if mb else float("nan")}
