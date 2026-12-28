"""研究紀錄用的公開揭露資料：主動式 ETF 每日持股（各投信官網）與集保戶股權分散表（集保結算所）。

只負責「抓 + 轉成乾淨的 Python 結構」，存檔在 tools/research_log.py。目前只收集，不影響名單、排名與畫面。

- 主動式 ETF 依規定每個交易日收盤後公布完整持股。來源一律用投信自己的公告頁；
  MoneyDJ 之類的彙整網站不用（robots.txt 禁止資料探勘）。富邦、聯博的持股網址 robots.txt 也禁止，所以沒收。
- 集保的整批檔案只有「最近一週」，錯過就補不回來。
"""
from __future__ import annotations

import csv
import datetime as dt
import html
import http.cookiejar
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
    ("00406A", "主動中信台灣收益", "ctbc", "E0038"),
    ("00995A", "主動中信台灣卓越", "ctbc", "E0036"),
    ("00984A", "主動安聯台灣高息", "allianz", "E0001"),
    ("00993A", "主動安聯台灣", "allianz", "E0002"),
    ("00987A", "主動台新優勢成長", "taishin", "00987A"),
    ("00416A", "主動台新臺灣中小", "taishin", "00416A"),
    ("00400A", "主動國泰動能高息", "cathay", "EA"),
    ("00401A", "主動摩根台灣鑫收", "jpm", "TW00000401A1"),
    ("00407A", "主動凱基台灣", "kgi", "J024"),
    ("00410A", "主動永豐科技趨勢", "sinopac", "00410A"),
    ("00413A", "主動玉山關鍵科技", "esun", "54"),
    ("00419A", "主動施羅德AI台股", "schroder", "TW00000419A3/SCHDR_F00002KHVY"),
    ("00996A", "主動兆豐台灣豐收", "mega", "23"),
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


def _code(x) -> str:
    """2330 TT、2330.TW、6223.TWO -> 2330；國外股票（AAPL US）保持原樣。"""
    return re.sub(r"^(\d{4,6}[A-Z]?)(?: TT|\.TWO?)$", r"\1", str(x).strip())


def _holding(date, nav, units, rows) -> dict:
    """rows：(代號, 名稱, 股數, 權重%)。檢查過才回傳，避免網站改版時把壞資料記成正式紀錄。"""
    out = [[_code(c), str(n).strip(), int(_num(s)), round(_num(w), 4)] for c, n, s, w in rows]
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


def _text(x) -> str:
    """HTML 片段 -> 純文字（空白縮成一格）。"""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(x)))).strip()


def _find(pattern: str, text: str) -> str:
    m = re.search(pattern, text)
    if not m:
        raise ValueError(f"頁面找不到：{pattern}")
    return m.group(1)


def _table(page: str, *headers: str) -> list[list[str]]:
    """第一張「表頭剛好是 headers」的表格內容。表頭對不上就當作改版，不猜欄位。"""
    for t in re.findall(r"<table.*?</table>", page, re.S):
        if tuple(_text(h) for h in re.findall(r"<th\b.*?</th>", t, re.S)) == headers:
            rows = [[_text(c) for c in re.findall(r"<td\b.*?</td>", r, re.S)]
                    for r in re.findall(r"<tr\b.*?</tr>", t, re.S)]
            return [r for r in rows if len(r) == len(headers)]
    raise ValueError(f"頁面沒有表頭為 {headers} 的表格")


_N = r"\D{0,12}?([\d,]+)"       # 數字前面的幣別（NT$、TWD$、TWD）


def parse_ctbc(d: dict) -> dict:
    a = d["Data"]["FundAssets"][0]
    rows = next(x["Data"] for x in d["Data"]["FundAssetsDetail"] if x["Code"] == "STOCK")
    return _holding(a["資料日期"], a["基金淨資產"], a["基金在外流通單位數"],
                    [(r["code_"], r["name_"], r["qty_"], r["weights_"]) for r in rows])


def parse_allianz(d: dict) -> dict:
    """跟野村同一套系統，但表名帶合計（股票 (97.46%)）、每列多一個序號；NavDate＝持股日，PCFDate＝適用申購日。"""
    data = d["Entries"]["Data"]
    t = next(t for t in data["Table"] if t["TableTitle"].startswith("股票"))
    if [c["Name"] for c in t["Columns"]] != ["序號", "股票代號", "股票名稱", "股數", "權重(%)"]:
        raise ValueError("安聯的持股欄位變了")
    fund = data["FundAsset"]
    return _holding(fund["NavDate"], fund["Aum"], fund["Units"], [r[1:5] for r in t["Rows"]])


def parse_taishin(page: str) -> dict:
    text = _text(page)                       # 頁面上的「日期」是適用申購日；持股日看「某日每基數實際申購總價金」
    return _holding(_find(r"(\d{4}/\d\d/\d\d)\s*每基數實際申購總價金", text),
                    _find(r"基金淨資產價值\(元\)" + _N, text), _find(r"已發行受益權單位總數" + _N, text),
                    _table(page, "代號", "名稱", "股數", "持股權重"))


def parse_cathay(assets: dict, stocks: dict) -> dict:
    a = assets["result"]
    return _holding(a["preDate"], a["fundNav"], a["fundOutstandingShares"],
                    [(r["stockCode"], r["stockName"], r["volumn"], r["weights"]) for r in stocks["result"]])


def parse_jpm(d: dict) -> dict:
    fund = d["fundData"]
    h = fund["holdings"]["pcfEquityHoldings"]
    facts = " ".join(f"{x['name']} {x['displayValue']}" for x in fund["breakdowns"]["m12Details"]["data"])
    return _holding(h["effectiveDate"], _find(r"基金淨資產價值\(元\)" + _N, facts),
                    _find(r"已發行受益權單位總數" + _N, facts),
                    [(r["securityTicker"], r["securityDescription"], r["shares"], r["marketValuePercent"])
                     for r in h["data"]])


def parse_kgi(page: str) -> dict:
    text = _text(page)                       # 跟台新一樣：公告日是適用申購日，持股日看淨值那一列
    return _holding(_find(r"\((\d{4}/\d\d/\d\d)\)每受益權單位淨資產價值", text),
                    _find(r"基金淨資產價值\(元\)" + _N, text), _find(r"已發行受益權單位總數" + _N, text),
                    _table(page, "股票代號", "股票名稱", "股數", "權重(%)"))


def parse_sinopac(page: str) -> dict:
    text = _text(page)
    return _holding(_find(r"資料日期：\s*(\d{4}/\d\d/\d\d)", text), _find(r"基金淨資產價值\(元\)" + _N, text),
                    _find(r"基金在外流通單位數" + _N, text),
                    _table(page, "證券代碼", "證券名稱", "股數", "佔基金淨資產之權重(%)"))


def parse_schroder(d: dict) -> dict:
    d = d["fxPcfSubscriptionRedemptionSection"]
    facts = {x["attribute"]: x for x in d["subscriptionRedemption"]["items"]}
    g = next(g for g in d["holdings"]["groups"] if _text(g["title"]) == "股票")
    if [_text(c) for c in g["columns"]] != ["股票代號", "股票名稱", "股數", "總金額", "權重 (%)"]:
        raise ValueError("施羅德的持股欄位變了")
    day, month, year = facts["netAssets"]["asOfDate"].split(".")
    return _holding(f"{year}-{month}-{day}", _find(r"([\d,.]+)", _text(facts["netAssets"]["value"])),
                    _find(r"([\d,.]+)", _text(facts["totalOutstandingUnits"]["value"])),
                    [(r[0], _text(r[1]), _text(r[2]), _text(r[4])) for r in g["rows"]])


def parse_mega(page: str) -> dict:
    """股票表是用 div 排的；後面依序是期貨、基金、ETF、債券，只取第一塊。"""
    text = _text(page)
    block = _find(r'(?s)id="fund_content_list_1"(.*?)id="fund-content-2"', page)
    heads = [_text(x) for x in re.findall(r'class="filed-name[^"]*">(.*?)</div>', block, re.S)]
    if heads[:4] != ["股票代號", "股票名稱", "股數", "持股權重"]:
        raise ValueError("兆豐的持股欄位變了")
    rows = [[_text(c) for c in re.findall(r'class="fund-content[^"]*">(.*?)</div>', r, re.S)]
            for r in block.split('class="fund-info content-list-1"')[1:]]
    return _holding(_find(r"資料來源：兆豐投信，\s*(\d{4}/\d\d/\d\d)", text), _find(r"淨資產價值" + _N, text),
                    _find(r"在外流通單位數" + _N, text), [r[:4] for r in rows])


def _fetch_ctbc(fund_id: str, day: dt.date | None = None) -> dict:
    """官網給每個訪客一個臨時 token，後面的查詢都要帶。日期給今天會回最近一期。"""
    base = "https://www.ctbcinvestments.com.tw/API/"
    token = get_json(base + "home/AuthToken", {"token": ""}, retries=1, body={"token": ""})["Data"]["token"]
    return parse_ctbc(get_json(base + "etf/ETFHoldingWeight", {"token": token}, retries=1,
                               body={"token": token, "FID": fund_id, "StartDate": f"{day or now_tpe():%Y-%m-%d}"}))


def _fetch_allianz(fund_id: str) -> dict:
    """要先拿防偽 token，並帶著同一組 cookie 查詢。"""
    base, jar = "https://etf.allianzgi.com.tw/webapi/api/", http.cookiejar.CookieJar()
    token = get_json(base + "AntiForgery/GetAntiForgeryToken", retries=1, cookies=jar)["token"]
    return parse_allianz(get_json(base + "Fund/GetFundAssets", retries=1, cookies=jar,
                                  headers={"X-XSRF-TOKEN": token}, body={"FundID": fund_id, "SearchDate": None}))


def _fetch_cathay(fund_id: str, day: dt.date | None = None) -> dict:
    """持股一定要指定日期：沒指定就先問最近一期是哪天。"""
    base = "https://cwapi.cathaysite.com.tw/api/ETF/"
    assets = get_json(base + "GetETFAssets", {"FundCode": fund_id, **({"SearchDate": str(day)} if day else {})},
                      retries=1)
    found = _day((assets["result"] or {}).get("preDate"))
    return parse_cathay(assets, get_json(base + "GetETFDetailStockList", {"FundCode": fund_id, "SearchDate": found},
                                         retries=1))


def _page(url: str, params: dict | None = None) -> str:
    return get_bytes(url, params, retries=1).decode("utf-8")


# 可以查過去的投信：True＝查詢日就是持股日；False＝查詢日是公告日，回的是前一個交易日的持股
HISTORY = {"nomura": True, "fuhwa": True, "ctbc": True, "cathay": True,
           "capital": False, "first": False, "kgi": False}


def fetch_holding(issuer: str, fund_id: str, day: dt.date | None = None) -> dict:
    """最新一期持股；給 day 就查過去（只有 HISTORY 裡的投信可以）。格式不對丟 ValueError / KeyError，連不上丟 NetError。"""
    if day and issuer not in HISTORY:
        raise ValueError(f"{issuer} 官網不能查過去的持股")
    iso = str(day) if day else None
    if issuer == "uni":                       # 第一次連會先給 cookie 再轉址，不帶 cookie 會一直繞圈
        return parse_uni(get_bytes("https://www.ezmoney.com.tw/ETF/Fund/Info", {"fundCode": fund_id},
                                   retries=1, cookies=True).decode("utf-8"))
    if issuer == "capital":
        return parse_capital(get_json("https://www.capitalfund.com.tw/CFWeb/api/etf/buyback", retries=1,
                                      body={"fundId": fund_id, "date": iso}))
    if issuer == "nomura":
        return parse_nomura(get_json("https://www.nomurafunds.com.tw/API/ETFAPI/api/Fund/GetFundAssets", retries=1,
                                     body={"FundID": fund_id, "SearchDate": iso}))
    if issuer == "fuhwa":
        if day:
            return parse_fuhwa(get_json("https://www.fhtrust.com.tw/api/assets",
                                        {"fundID": fund_id, "qDate": f"{day:%Y/%m/%d}"}, retries=1))
        return _latest_fuhwa(fund_id, now_tpe().date())
    if issuer == "first":
        return parse_first(get_json("https://www.fsitc.com.tw/WebAPI.aspx/Get_hd", retries=1,
                                    body={"pStrFundID": fund_id, "pStrDate": iso or ""}))
    if issuer == "ctbc":
        return _fetch_ctbc(fund_id, day)
    if issuer == "allianz":
        return _fetch_allianz(fund_id)
    if issuer == "cathay":
        return _fetch_cathay(fund_id, day)
    if issuer == "taishin":
        return parse_taishin(_page("https://www.tsit.com.tw/ETF/Home/ETFSeriesDetail/" + fund_id))
    if issuer == "jpm":
        return parse_jpm(get_json("https://am.jpmorgan.com/FundsMarketingHandler/product-data",
                                  {"cusip": fund_id, "country": "tw", "role": "twetf", "language": "zh",
                                   "userLoggedIn": "false"}, retries=1))
    if issuer == "kgi":
        return parse_kgi(_page("https://www.kgifund.com.tw/Fund/RedemptionVC", {"fundID": fund_id, "queryDate": f"{day:%Y/%m/%d}" if day else ""}))
    if issuer == "sinopac":
        return parse_sinopac(_page("https://sitc.sinopac.com/SinopacEtfs/Etfs/SinglePcf/" + fund_id))
    if issuer == "esun":                      # 跟野村同一套系統、同樣的格式
        return parse_nomura(get_json("https://www.esunam.com/ETFAPI/GetFundAssets", retries=1,
                                     body={"FundID": fund_id}))
    if issuer == "schroder":                  # 官網的基金頁由這個主機供應資料
        isin, ext = fund_id.split("/")
        return parse_schroder(get_json(
            "https://fev2-vite.schdr.eu-central-1.isgdigital.com/api/v1/getEtfPcfAndFundHoldings",
            {"isin": isin, "externalId": ext, "location": "tw", "channel": "etf", "language": "zh-tw"}, retries=1))
    if issuer == "mega":
        return parse_mega(_page("https://www.megafunds.com.tw/MEGA/etf/etf_product.aspx", {"id": fund_id}))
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
