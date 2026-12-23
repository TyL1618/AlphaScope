"""證交所 / 櫃買中心的公開資料：全市場當日行情、估值、三大法人、除權息預告、休市日。

每個資料集分成「parse_*」（純函式，好測）與抓取函式。日期一律轉成 YYYY-MM-DD。
"""
from __future__ import annotations

import re

from alphascope.data.net import NetError, get_json

TWSE_HIST = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
TPEX_HIST = "https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes"
TWSE_DAY = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX_DAY = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
TWSE_PER = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
TWSE_T86 = "https://www.twse.com.tw/rwd/zh/fund/T86"
TPEX_INSTI = "https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading"
TWSE_EXDIV = "https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL"
TPEX_EXDIV = "https://www.tpex.org.tw/openapi/v1/tpex_exright_prepost"
TWSE_HOLIDAY = "https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule"
TWSE_PUNISH = "https://openapi.twse.com.tw/v1/announcement/punish"                  # 處置股
TPEX_PUNISH = "https://www.tpex.org.tw/openapi/v1/tpex_disposal_information"
TWSE_ALTERED = "https://openapi.twse.com.tw/v1/exchangeReport/TWT85U"               # 變更交易（全額交割）
TPEX_ALTERED = "https://www.tpex.org.tw/openapi/v1/tpex_cmode"

COMMON_STOCK = re.compile(r"[1-9]\d{3}")      # 四碼、非 0 開頭：普通股（排除 ETF、權證、特別股）


def roc_date(s: str) -> str:
    """民國日期 '1151221' 或 '115/12/21' -> '2026-12-21'；認不得回傳空字串。"""
    digits = re.sub(r"\D", "", str(s or ""))
    if len(digits) != 7:
        return ""
    return f"{int(digits[:3]) + 1911}-{digits[3:5]}-{digits[5:]}"


def num(s) -> float | None:
    """'1,444,020' / '0.1700' / '' / '--' -> float 或 None。"""
    try:
        return float(str(s).replace(",", "").strip())
    except ValueError:
        return None


def parse_day(rows: list[dict], market: str) -> list[dict]:
    if market == "twse":
        keys = ("Code", "Name", "ClosingPrice", "OpeningPrice", "TradeValue", "TradeVolume")
    else:
        keys = ("SecuritiesCompanyCode", "CompanyName", "Close", "Open", "TransactionAmount", "TradingShares")
    k_id, k_name, k_close, k_open, k_value, k_vol = keys
    out = []
    for r in rows:
        sid = str(r.get(k_id, "")).strip()
        close = num(r.get(k_close))
        if not COMMON_STOCK.fullmatch(sid) or close is None:
            continue
        out.append({"id": sid, "name": str(r.get(k_name, "")).strip(), "market": market, "close": close,
                    "open": num(r.get(k_open)), "value": num(r.get(k_value)) or 0.0,
                    "volume": num(r.get(k_vol)) or 0.0, "date": roc_date(r.get("Date"))})
    return out


def _from_table(table: dict, market: str, names: tuple) -> list[dict]:
    fields = table.get("fields") or []
    try:
        i_id, i_name, i_close, i_value, i_vol = (fields.index(n) for n in names)
    except ValueError:
        return []
    out = []
    for r in table.get("data") or []:
        sid, close = str(r[i_id]).strip(), num(r[i_close])
        if COMMON_STOCK.fullmatch(sid) and close is not None:
            out.append({"id": sid, "name": str(r[i_name]).strip(), "market": market, "close": close,
                        "value": num(r[i_value]) or 0.0, "volume": num(r[i_vol]) or 0.0})
    return out


def parse_hist_twse(payload: dict) -> list[dict]:
    """證交所某一天的每日收盤行情。假日回傳 stat 非 OK -> 空。"""
    if (payload or {}).get("stat") != "OK":
        return []
    for t in payload.get("tables") or []:
        rows = _from_table(t, "twse", ("證券代號", "證券名稱", "收盤價", "成交金額", "成交股數"))
        if rows:
            return rows
    return []


def parse_hist_tpex(payload: dict) -> list[dict]:
    tables = (payload or {}).get("tables") or [{}]
    return _from_table(tables[0], "tpex", ("代號", "名稱", "收盤", "成交金額(元)", "成交股數"))


def historical_snapshot(day) -> list[dict]:
    """某個過去交易日的上市 + 上櫃普通股行情；非交易日回傳空。回算股票池用。"""
    twse = parse_hist_twse(get_json(TWSE_HIST, {"date": day.strftime("%Y%m%d"), "type": "ALLBUT0999", "response": "json"}))
    if not twse:
        return []
    return twse + parse_hist_tpex(get_json(TPEX_HIST, {"date": day.strftime("%Y/%m/%d"), "response": "json"}))


def parse_per(rows: list[dict]) -> dict[str, dict]:
    return {str(r.get("Code", "")).strip(): {"per": num(r.get("PEratio")), "pbr": num(r.get("PBratio")),
                                             "yield": num(r.get("DividendYield"))} for r in rows}


def parse_t86(payload: dict) -> dict[str, tuple[float, float]]:
    """證交所三大法人 -> {代號: (外資買賣超股數, 投信買賣超股數)}。假日回傳 stat 非 OK -> 空。"""
    if (payload or {}).get("stat") != "OK":
        return {}
    fields = payload.get("fields") or []
    try:
        i_f = fields.index("外陸資買賣超股數(不含外資自營商)")
        i_t = fields.index("投信買賣超股數")
    except ValueError:
        return {}
    return {str(r[0]).strip(): (num(r[i_f]) or 0.0, num(r[i_t]) or 0.0) for r in payload.get("data") or []}


def parse_tpex_insti(rows: list[dict]) -> dict[str, tuple[float, float]]:
    out = {}
    for r in rows:
        flat = {k.replace(" ", ""): v for k, v in r.items()}      # 欄位名裡的空格不固定
        sid = str(flat.get("SecuritiesCompanyCode", "")).strip()
        if sid:
            out[sid] = (num(flat.get("ForeignInvestorsIncludeMainlandAreaInvestors-Difference")) or 0.0,
                        num(flat.get("SecuritiesInvestmentTrustCompanies-Difference")) or 0.0)
    return out


def parse_exdiv(rows: list[dict], market: str) -> list[dict]:
    out = []
    for r in rows:
        if market == "twse":
            date, sid, name = r.get("Date"), r.get("Code"), r.get("Name")
            kind, cash, stock = r.get("Exdividend"), r.get("CashDividend"), r.get("StockDividendRatio")
        else:
            date, sid = r.get("ExRrightsExDividendDate"), r.get("SecuritiesCompanyCode")
            name, kind = r.get("CompanyName"), r.get("ExRrightsExDividend")
            cash, stock = r.get("CashDividend"), r.get("StockDividendRatio")
        d = roc_date(date)
        if d:
            out.append({"date": d, "id": str(sid or "").strip(), "name": str(name or "").strip(),
                        "kind": str(kind or "").replace("除", ""), "cash": num(cash), "stock": num(stock)})
    return out


def parse_holidays(rows: list[dict]) -> list[dict]:
    """只留真正休市的日子（清單裡也包含「開始交易日」「最後交易日」這類提示）。"""
    out = []
    for r in rows:
        name, d = str(r.get("Name", "")), roc_date(r.get("Date"))
        if d and "開始交易" not in name and "最後交易" not in name:
            out.append({"date": d, "name": name})
    return out


def parse_disposition(rows: list[dict], today: str) -> dict[str, str]:
    """處置股公告 → {代號: 原因}；處置期間已經結束的不算。兩個交易所欄位名不同。"""
    out = {}
    for r in rows:
        sid = str(r.get("Code") or r.get("SecuritiesCompanyCode") or "").strip()
        days = re.findall(r"\d{3}/?\d{2}/?\d{2}", str(r.get("DispositionPeriod", "")))
        if COMMON_STOCK.fullmatch(sid) and days and roc_date(days[-1]) >= today:
            out[sid] = "處置股（限制交易中）"
    return out


def parse_altered(rows: list[dict]) -> dict[str, str]:
    """變更交易方法（全額交割、停止買賣）清單 → {代號: 原因}。這類公司多半有財務問題。"""
    out = {}
    for r in rows:
        sid = str(r.get("Code") or r.get("SecuritiesCompanyCode") or "").strip()
        if COMMON_STOCK.fullmatch(sid):
            out[sid] = "變更交易（全額交割等，下市風險高）"
    return out


# ───────────────── 抓取 ─────────────────
def trading_warnings(today: str) -> tuple[dict[str, str], list[str]]:
    """不該推薦的股票 → ({代號: 原因}, 抓失敗的訊息)。"""
    out: dict[str, str] = {}
    errors: list[str] = []
    for url, parse in ((TWSE_PUNISH, parse_disposition), (TPEX_PUNISH, parse_disposition),
                       (TWSE_ALTERED, parse_altered), (TPEX_ALTERED, parse_altered)):
        try:
            rows = get_json(url, timeout=30)
            out.update(parse(rows, today) if parse is parse_disposition else parse(rows))
        except NetError as e:
            errors.append(str(e))
    return out, errors


def market_snapshot() -> list[dict]:
    """上市＋上櫃普通股最近一個交易日的行情。兩邊都失敗才丟 NetError。"""
    out, errors = [], []
    for url, market in ((TWSE_DAY, "twse"), (TPEX_DAY, "tpex")):
        try:
            out += parse_day(get_json(url, timeout=40), market)
        except NetError as e:
            errors.append(str(e))
    if not out:
        raise NetError("；".join(errors) or "全市場行情是空的")
    return out


def valuations() -> dict[str, dict]:
    return parse_per(get_json(TWSE_PER, timeout=30))


def institutional_twse(date: str) -> dict[str, tuple[float, float]]:
    return parse_t86(get_json(TWSE_T86, {"date": date.replace("-", ""), "selectType": "ALLBUT0999",
                                         "response": "json"}, timeout=30))


def institutional_tpex() -> dict[str, tuple[float, float]]:
    return parse_tpex_insti(get_json(TPEX_INSTI, timeout=30))


def ex_dividends() -> list[dict]:
    out, errors = [], []
    for url, market in ((TWSE_EXDIV, "twse"), (TPEX_EXDIV, "tpex")):
        try:
            out += parse_exdiv(get_json(url, timeout=30), market)
        except NetError as e:
            errors.append(str(e))
    if not out and errors:
        raise NetError("；".join(errors))
    return out


def holidays() -> list[dict]:
    return parse_holidays(get_json(TWSE_HOLIDAY, timeout=30))
