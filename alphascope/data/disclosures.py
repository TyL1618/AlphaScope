"""研究紀錄用的公開揭露資料：主動式 ETF 每日持股（各投信官網）與集保戶股權分散表（集保結算所）。

只負責「抓 + 轉成乾淨的 Python 結構」，存檔在 tools/research_log.py。目前只收集，不影響名單、排名與畫面。

- 主動式 ETF 依規定每個交易日收盤後公布完整持股。來源一律用投信自己的公告頁；
  MoneyDJ 之類的彙整網站不用（robots.txt 禁止資料探勘）。
- 集保的整批檔案只有「最近一週」，錯過就補不回來。
"""
from __future__ import annotations

import csv
import datetime as dt
import html
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor

from alphascope.data.net import NetError, get_bytes, get_json
from alphascope.data.service import now_tpe

# (ETF 代號, 名稱, 投信, 投信網站的內部代號)。只收主要投資台股的；新掛牌的要自己加。
FUNDS = [
    ("00981A", "主動統一台股增長", "uni", "49YTW"),
    ("00403A", "主動統一升級50", "uni", "63YTW"),
    ("00982A", "主動群益台灣強棒", "capital", "399"),
    ("00992A", "主動群益科技創新", "capital", "500"),
    ("00415A", "主動群益核心50", "capital", "504"),
    ("00980A", "主動野村臺灣優選", "nomura", "00980A"),
    ("00985A", "主動野村台灣50", "nomura", "00985A"),
    ("00999A", "主動野村臺灣高息", "nomura", "00999A"),
    ("00991A", "主動復華未來50", "fuhwa", "ETF23"),
    ("00418A", "主動復華台灣新星", "fuhwa", "ETF27"),
    ("00994A", "主動第一金台股優", "first", "182"),
    ("00408A", "主動第一金優股息", "first", "183"),
]
MIN_ROWS = 10               # 少於這個檔數就當作頁面改版、解析錯誤
TDCC_URL = "https://opendata.tdcc.com.tw/getOD.ashx"
TDCC_LEVELS = 17            # 1～15 是持股級距（15＝1,000 張以上），16＝差異數調整，17＝合計
TDCC_MIN_STOCKS = 1500


def _num(x) -> float:
    return float(str(x).replace(",", "").replace("%", "").strip())


def _day(x) -> str:
    """2026/12/24、2026-12-24T00:00:00、20261224 -> 2026-12-24"""
    s = re.sub(r"\D", "", str(x)[:10])
    if len(s) != 8:
        raise ValueError(f"看不懂的日期：{x!r}")
    return f"{s[:4]}-{s[4:6]}-{s[6:]}"


def _holding(date, nav, units, rows) -> dict:
    """rows：(代號, 名稱, 股數, 權重%)。檢查過才回傳，避免網站改版時把壞資料記成正式紀錄。"""
    out = [[str(c).strip(), str(n).strip(), int(_num(s)), round(_num(w), 4)] for c, n, s, w in rows]
    total = sum(r[3] for r in out)
    if len(out) < MIN_ROWS or not 30 <= total <= 130 or len({r[0] for r in out}) != len(out):
        raise ValueError(f"持股資料不合理：{len(out)} 檔、權重合計 {total:.1f}%")
    return {"date": _day(date), "nav": _num(nav), "units": _num(units), "rows": out}


def parse_uni(page: str) -> dict:
    m = re.search(r'id="DataAsset"[^>]*data-content="([^"]*)"', page)
    if not m:
        raise ValueError("統一投信頁面沒有 DataAsset")
    assets = {a["AssetCode"]: a for a in json.loads(html.unescape(m.group(1)))}
    rows = assets["ST"]["Details"]
    return _holding(rows[0]["TranDate"], assets["NAV"]["Value"], assets["OUT_UNIT"]["Value"],
                    [(r["DetailCode"], r["DetailName"], r["Share"], r["NavRate"]) for r in rows])


def parse_capital(d: dict) -> dict:
    pcf = d["data"]["pcf"]                    # date1＝適用的申購日，date2＝持股的資料日
    return _holding(pcf["date2"], pcf["nav"], pcf["totUnit"],
                    [(r["stocNo"], r["stocName"], r["share"], r["weight"]) for r in d["data"]["stocks"]])


def parse_nomura(d: dict) -> dict:
    data = d["Entries"]["Data"]
    rows = next(t["Rows"] for t in data["Table"] if t["TableTitle"] == "股票")
    fund = data["FundAsset"]
    return _holding(fund["NavDate"], fund["Aum"], fund["Units"], [r[:4] for r in rows])


def parse_fuhwa(d: dict) -> dict:
    x = d["result"][0]
    return _holding(x["dDate"], x["pcf_FundNav"], x["pcf_FundQissue"],
                    [(r["stockid"], r["stockname"], r["qshare"], r["prate_addaccint"])
                     for r in x["detail"] if r["ftype"] == "股票"])


def _latest_fuhwa(fund_id: str, today: dt.date, fetch=get_json) -> dict:
    """復華一定要指定日期，沒公布的日子回空的：從今天往回找最近一期（春節連假最長約 11 天）。"""
    for back in range(13):
        day = today - dt.timedelta(days=back)
        if day.weekday() >= 5:
            continue
        d = fetch("https://www.fhtrust.com.tw/api/assets", {"fundID": fund_id, "qDate": f"{day:%Y/%m/%d}"}, retries=1)
        if (d.get("result") or [{}])[0].get("detail"):
            return parse_fuhwa(d)
    raise ValueError("最近 13 天都沒有持股資料")


def parse_first(d: dict) -> dict:
    rows = [r for r in json.loads(d["d"]) if r["group"] == "1"]
    out = _holding(rows[0]["sdate"], 0, 0, [(r["A"], r["B"], r["D"], r["C"]) for r in rows])
    return {**out, "nav": None, "units": None}                # 這個介面沒有規模與單位數


def fetch_holding(issuer: str, fund_id: str) -> dict:
    """最新一期持股。格式不對丟 ValueError / KeyError，連不上丟 NetError。"""
    if issuer == "uni":                       # 第一次連會先給 cookie 再轉址，不帶 cookie 會一直繞圈
        return parse_uni(get_bytes("https://www.ezmoney.com.tw/ETF/Fund/Info", {"fundCode": fund_id},
                                   retries=1, cookies=True).decode("utf-8"))
    if issuer == "capital":
        return parse_capital(get_json("https://www.capitalfund.com.tw/CFWeb/api/etf/buyback", retries=1,
                                      body={"fundId": fund_id, "date": None}))
    if issuer == "nomura":
        return parse_nomura(get_json("https://www.nomurafunds.com.tw/API/ETFAPI/api/Fund/GetFundAssets", retries=1,
                                     body={"FundID": fund_id, "SearchDate": None}))
    if issuer == "fuhwa":
        return _latest_fuhwa(fund_id, now_tpe().date())
    if issuer == "first":
        return parse_first(get_json("https://www.fsitc.com.tw/WebAPI.aspx/Get_hd", retries=1,
                                    body={"pStrFundID": fund_id, "pStrDate": ""}))
    raise ValueError(f"沒有這家投信：{issuer}")


def fetch_holdings(fetch=fetch_holding) -> tuple[dict[str, dict], list[str]]:
    """{ETF 代號: 持股}, 失敗訊息。各檔互不影響。"""
    def one(fund):
        code, name, issuer, fund_id = fund
        try:
            return code, {"id": code, "name": name, **fetch(issuer, fund_id)}, ""
        except (NetError, ValueError, KeyError, IndexError, TypeError, StopIteration) as e:
            return code, None, f"{code} {name}：{type(e).__name__} {e}"

    with ThreadPoolExecutor(max_workers=5) as pool:
        got = list(pool.map(one, FUNDS))
    return {c: h for c, h, _ in got if h}, [msg for _, _, msg in got if msg]


def parse_tdcc(text: str) -> dict:
    """集保戶股權分散表 CSV -> {date, rows: {代號: [各級距人數, 各級距股數]}}，只留四碼普通股。"""
    dates, rows = set(), {}
    for r in list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))[1:]:
        code = r[1].strip() if len(r) >= 5 else ""
        if not re.fullmatch(r"[1-9]\d{3}", code):
            continue
        dates.add(r[0].strip())
        people, shares = rows.setdefault(code, [[0] * TDCC_LEVELS, [0] * TDCC_LEVELS])
        i = int(r[2]) - 1
        people[i], shares[i] = int(r[3]), int(r[4])
    if len(dates) != 1 or len(rows) < TDCC_MIN_STOCKS:
        raise ValueError(f"集保資料不合理：{len(dates)} 個日期、{len(rows)} 檔")
    return {"date": _day(dates.pop()), "rows": rows}


def fetch_tdcc() -> dict:
    return parse_tdcc(get_bytes(TDCC_URL, {"id": "1-5"}, timeout=60).decode("utf-8-sig"))
