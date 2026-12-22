"""台股價格事件調整（純函式，可測試）。

輸入官方「原始」日 K（沒調整過）＋ 公司事件，輸出「股數調整後」的價格與「每調整股」的現金股利：

- 現金股利（除息）：保留成現金事件，由試算 / 回測引擎自己發錢（才能算「領了多少股利」「要不要再投入」）。
- 股數變動事件（股票分割、反分割、配股除權、權息、減資）：用 f = 事件後參考價 ÷ 事件前參考價，
  把事件「之前」的價格全部乘上 f、成交量除以 f。效果跟「現在的股數結構一路回推」一樣，價格曲線不會出現假的斷崖。
- 沒有對應事件、卻超過漲跌幅限制的跳空（減資、面額變更等 FinMind 免費版拿不到的事件）：
  一般股票才處理（ETF 有些追蹤國外指數沒有漲跌幅限制），用「開盤價 ÷ 前日收盤」當 f，保留當天盤中的真實漲跌。

2026-12 起因：Yahoo 的 0050 在 2014 年以前沒做分割調整（2013-12-31→2014-01-02 出現假的 -75%），
分割停牌期間還塞了成交量 0 的假 K 棒；舊股利也缺漏、沒調整。改用官方原始價 + 這裡自己算。
"""
from __future__ import annotations

import numpy as np

LIMIT_CHANGE_DATE = "2015-06-01"     # 台股漲跌幅限制 7% -> 10% 的日期


def price_limit(date: str) -> float:
    return 0.07 if date < LIMIT_CHANGE_DATE else 0.10


def apply_events(dates, o, h, l, c, v, cash_events, factor_events, kind: str = "stock",
                 detect_gaps: bool = True, ipo_days: int = 5):
    """回傳 (o, h, l, c, v, cash_adj, applied)。

    cash_events：[(日期, 每股現金股利)]；factor_events：[(日期, f)]（f = 事件後 / 事件前，分割 1 拆 4 時 f = 0.25）。
    日期若不是交易日，掛到之後最近的交易日。applied：實際套用的股數事件清單 [(日期, f, 來源)]，給 UI 顯示。
    """
    d = np.asarray(dates).astype(str)
    o, h, l, c, v = (np.asarray(x, dtype=float).copy() for x in (o, h, l, c, v))
    n = len(d)
    mult = np.ones(n)
    applied: list[tuple[str, float, str]] = []
    event_idx: set[int] = set()

    for date, f in sorted(factor_events):
        if not (f and f > 0) or abs(f - 1) < 1e-9:
            continue
        t = int(np.searchsorted(d, str(date)))
        if 0 < t < n:
            mult[:t] *= f
            event_idx.add(t)
            applied.append((d[t], float(f), "event"))
    cash_idx = {int(np.searchsorted(d, str(date))) for date, _ in cash_events}

    if detect_gaps and kind == "stock" and n > ipo_days + 1:
        for t in range(max(1, ipo_days), n):
            if t in event_idx or t in cash_idx or c[t - 1] <= 0:
                continue
            r = c[t] / c[t - 1] - 1
            if abs(r) > price_limit(d[t]) + 0.006:
                f = (o[t] / c[t - 1]) if o[t] > 0 else (c[t] / c[t - 1])
                mult[:t] *= f
                event_idx.add(t)
                applied.append((d[t], float(f), "gap"))

    o, h, l, c = o * mult, h * mult, l * mult, c * mult
    with np.errstate(divide="ignore", invalid="ignore"):
        v = np.where(mult > 0, v / mult, v)
    cash_adj = []
    for date, amt in sorted(cash_events):
        t = int(np.searchsorted(d, str(date)))
        if t < n and amt and amt > 0:
            cash_adj.append((d[t], float(amt) * float(mult[t])))
    applied.sort()
    return o, h, l, c, v, cash_adj, applied


def parse_dividend_result(rows: list[dict]) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    """FinMind TaiwanStockDividendResult -> (現金事件, 股數事件)。

    「息」：純現金股利 -> 現金事件（金額 = stock_and_cache_dividend）。
    「權」「權息」：含配股 -> 用前後參考價算 f 當股數事件（權息的現金部分一併折進 f，總報酬仍正確）。
    """
    cash, factor = [], []
    for r in rows:
        date = str(r.get("date") or "")[:10]
        kind = str(r.get("stock_or_cache_dividend") or "")
        try:
            before = float(r.get("before_price") or 0)
            after = float(r.get("after_price") or 0)
            amt = float(r.get("stock_and_cache_dividend") or 0)
        except (TypeError, ValueError):
            continue
        if not date:
            continue
        if kind == "息":
            if amt > 0:
                cash.append((date, amt))
            elif before > 0 and after > 0 and before > after:
                cash.append((date, before - after))
        elif before > 0 and after > 0:
            factor.append((date, after / before))
    return cash, factor


def parse_split_price(rows: list[dict]) -> list[tuple[str, float]]:
    """FinMind TaiwanStockSplitPrice（分割 / 反分割）-> 股數事件。"""
    out = []
    for r in rows:
        try:
            before, after = float(r.get("before_price") or 0), float(r.get("after_price") or 0)
        except (TypeError, ValueError):
            continue
        date = str(r.get("date") or "")[:10]
        if date and before > 0 and after > 0:
            out.append((date, after / before))
    return out


def parse_finmind_prices(rows: list[dict]) -> list[tuple]:
    """FinMind TaiwanStockPrice -> [(d,o,h,l,c,v)]，丟掉沒成交 / 價格為 0 的列。"""
    out = []
    for r in rows:
        try:
            d = str(r["date"])[:10]
            o, h, l, c = (float(r[k]) for k in ("open", "max", "min", "close"))
            v = float(r.get("Trading_Volume") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if c > 0 and v > 0:
            out.append((d, o if o > 0 else c, h if h > 0 else c, l if l > 0 else c, c, v))
    out.sort()
    return out
