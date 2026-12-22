"""外部資料來源的薄封裝。每個函式只負責「抓 + 轉成乾淨的 Python 結構」，不碰資料庫。

| 來源 | 用途 | 備註 |
|---|---|---|
| Yahoo Finance chart API | 個股 / ETF / 指數 / 匯率的日 K 歷史與配息事件 | 非官方 API，偶爾會改；失敗時改用 FinMind |
| FinMind | 股票清單、本益比、月營收、融資券、法人、期貨（含夜盤）、法人期貨部位 | 免費額度有限，可在設定填 token 提高上限 |

Yahoo 的 close 已做分割調整、沒做配息調整；配息另外從 events.dividends 拿，由 analysis 層自己算還原。
"""
from __future__ import annotations

import datetime as dt

from alphascope.data.net import NetError, get_json

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
FINMIND_API = "https://api.finmindtrade.com/api/v4/data"


def _ts_to_date(ts: int, gmtoffset: int) -> str:
    return (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=int(ts) + int(gmtoffset))).strftime("%Y-%m-%d")


def parse_yahoo_chart(payload: dict) -> dict:
    """Yahoo chart JSON -> {meta, rows:[(date,o,h,l,c,v)], dividends:[(date,amt)], splits:[(date,ratio)]}。

    同一天出現兩筆（盤中即時那筆）時保留最後一筆；close 是 None 的列（停牌 / 資料洞）丟掉。
    """
    chart = (payload or {}).get("chart") or {}
    if chart.get("error"):
        raise NetError(f"Yahoo 回報錯誤：{chart['error'].get('description', chart['error'])}")
    results = chart.get("result") or []
    if not results:
        raise NetError("Yahoo 沒有回傳資料（代號可能不存在）")
    r = results[0]
    meta = r.get("meta") or {}
    off = int(meta.get("gmtoffset") or 0)
    ts = r.get("timestamp") or []
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    o, h, l, c, v = (q.get(k) or [] for k in ("open", "high", "low", "close", "volume"))
    by_date: dict[str, tuple] = {}
    for i, t in enumerate(ts):
        try:
            close = c[i]
        except IndexError:
            continue
        if close is None:
            continue
        def g(arr, default):
            try:
                x = arr[i]
            except IndexError:
                return default
            return default if x is None else float(x)
        d = _ts_to_date(t, off)
        by_date[d] = (d, g(o, close), g(h, close), g(l, close), float(close), g(v, 0.0))
    rows = [by_date[k] for k in sorted(by_date)]
    ev = r.get("events") or {}
    divs = sorted((_ts_to_date(int(x["date"]), off), float(x["amount"]))
                  for x in (ev.get("dividends") or {}).values() if x.get("amount"))
    splits = []
    for x in (ev.get("splits") or {}).values():
        num, den = x.get("numerator"), x.get("denominator")
        if num and den:
            splits.append((_ts_to_date(int(x["date"]), off), float(num) / float(den)))
    splits.sort()
    return {"meta": meta, "rows": rows, "dividends": divs, "splits": splits}


def yahoo_chart(symbol: str, range_: str | None = "max", start: dt.date | None = None,
                interval: str = "1d") -> dict:
    params = {"interval": interval, "events": "div,split", "includeAdjustedClose": "true"}
    if start is not None:
        params["period1"] = int(dt.datetime(start.year, start.month, start.day).timestamp())
        params["period2"] = int(dt.datetime.now().timestamp()) + 86400
    else:
        params["range"] = range_ or "max"
    payload = get_json(YAHOO_CHART.format(symbol=symbol), params, timeout=25)
    return parse_yahoo_chart(payload)


def finmind(dataset: str, data_id: str | None = None, start_date: str | None = None,
            end_date: str | None = None, token: str | None = None) -> list[dict]:
    params = {"dataset": dataset}
    if data_id:
        params["data_id"] = data_id
    if start_date:
        params["start_date"] = start_date
    if end_date:
        params["end_date"] = end_date
    headers = {"Authorization": f"Bearer {token}"} if token else None
    payload = get_json(FINMIND_API, params, timeout=30, headers=headers)
    status = payload.get("status")
    if status not in (200, None):
        msg = payload.get("msg") or status
        if status == 402:
            raise NetError(f"FinMind 免費額度用完了（{msg}）。可到設定填入 FinMind token，或一小時後再試。")
        raise NetError(f"FinMind 回報錯誤：{msg}")
    return payload.get("data") or []


def parse_stock_info(rows: list[dict]) -> list[dict]:
    """FinMind TaiwanStockInfo -> 每個代號一筆 {id, name, market, industry, kind}。

    同一代號可能有多列（不同產業分類 / 舊資料），取 date 最新的一列。
    kind：etf（00 開頭）/ stock；market：twse 上市 / tpex 上櫃 / emerging 興櫃。
    """
    best: dict[str, dict] = {}
    for r in rows:
        sid = str(r.get("stock_id") or "").strip()
        if not sid:
            continue
        prev = best.get(sid)
        if prev is None or str(r.get("date") or "") >= prev["_date"]:
            best[sid] = {
                "id": sid,
                "name": str(r.get("stock_name") or "").strip(),
                "market": str(r.get("type") or "").strip(),
                "industry": str(r.get("industry_category") or "").strip(),
                "kind": "etf" if sid.startswith("00") else "stock",
                "_date": str(r.get("date") or ""),
            }
    out = []
    for v in best.values():
        v.pop("_date", None)
        out.append(v)
    out.sort(key=lambda x: x["id"])
    return out


def yahoo_symbol(stock_id: str, market: str) -> str:
    """台股代號 -> Yahoo 代號：上市 .TW、上櫃 / 興櫃 .TWO。"""
    return f"{stock_id}.TWO" if market in ("tpex", "emerging") else f"{stock_id}.TW"
