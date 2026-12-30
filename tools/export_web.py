"""產生手機版（PWA）用的資料檔 web/data/{market,picks,events}.json。GitHub Actions 每天跑幾次（.github/workflows/pages.yml）。

有設環境變數 POOL_LOG_DIR 時，另外把研究紀錄寫到那裡：當天完整候選（save_pool()）、主動式 ETF 持股與集保股權分散
（tools/research_log.py）。見 DEVDOC 2.6。

用法：python tools/export_web.py [輸出資料夾]
只依賴 numpy 與本專案的 data / analysis 模組（不需要 Qt），所以能在無介面的 Linux 上跑。
資料庫放暫存資料夾，每次重新下載；環境變數 FINMIND_TOKEN 可選。

抓到的資料太少（多半是資料源限流）會以非 0 結束，讓部署中止、網站保留上一版。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import tempfile
from dataclasses import asdict
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alphascope import daily, glossary                             # noqa: E402
from alphascope.analysis import digest, events, indicators as ind, replay, screener, tracking # noqa: E402
from alphascope.data import exchange, sources                      # noqa: E402
from alphascope.analysis import market as mk                       # noqa: E402
from alphascope.data.service import GLOBAL_SYMBOLS, DataService, now_tpe  # noqa: E402
from alphascope.data.store import Store                            # noqa: E402
from tools import research_log                                     # noqa: E402
from version import APP_VERSION                                    # noqa: E402

# 手機版畫面上有「?」可以點開的名詞
TERM_IDS = ["taiex", "sp500", "nasdaq", "dow", "sox", "adr", "vix", "usdtwd", "nikkei", "kospi",
            "futures", "night_session", "foreign_oi", "bull_bear", "ma", "volatility", "change_pct"]


def clean(obj):
    """NaN / Inf 不是合法 JSON（瀏覽器的 JSON.parse 會整份失敗），一律換成 null。"""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)) or getattr(obj, "ndim", 0):
        return [clean(v) for v in obj]
    if hasattr(obj, "item"):          # numpy 純量
        return clean(obj.item())
    return obj


def build_payload(service) -> dict:
    prices, errors = {}, []
    for sym, *_ in GLOBAL_SYMBOLS:
        try:
            prices[sym] = service.get_prices(sym)
        except Exception as e:                    # 單一商品失敗不拖垮整份
            errors.append(f"{sym}: {e}")
    fut_raw = service.futures_overview()
    errors += fut_raw.get("errors", [])

    quotes = {s: mk.quote_from_prices(s, n, g, t, prices.get(s)) for s, n, g, t in GLOBAL_SYMBOLS}
    fut = mk.futures_summary(fut_raw.get("tx", []), fut_raw.get("tx_inst", []))
    if "foreign_oi_series" in fut:
        fut["foreign_oi_series"] = [v for _, v in fut["foreign_oi_series"]]
    terms = {}
    for tid in TERM_IDS:
        t = glossary.get(tid)
        if t:
            terms[tid] = {"name": t.name, "short": t.short, "analogy": t.analogy, "pitfall": t.pitfall}
    taiex = None
    tw = prices.get("^TWII")
    if tw is not None and len(tw) > 200:                      # 市場頁的大盤走勢：近一年 + 200 日均線
        taiex = {"dates": [str(d) for d in tw.dates[-250:]], "close": np.round(tw.close[-250:], 0),
                 "ma200": np.round(ind.sma(tw.close, 200)[-250:], 0)}
    return clean({
        "version": APP_VERSION,
        "taiex": taiex,
        "generated_at": now_tpe().isoformat(timespec="minutes"),
        "verdict": mk.premarket_verdict(quotes, fut),
        "regime": mk.regime(prices.get("^TWII")),
        "futures": fut,
        "quotes": [vars(q) for q in quotes.values()],
        "terms": terms,
        "errors": errors,
    })


def build_picks(scan: dict) -> dict:
    history = replay.load_history()
    return clean({"headline": replay.headline(history),
                  **{k: scan[k] for k in ("scanned_at", "session", "data_date", "analysed")},
                  "timing": tracking.timing_note(scan),
                  "method": screener.method_steps(scan.get("market_total"), scan.get("universe", daily.UNIVERSE_SIZE)),
                  "excluded": len(scan.get("excluded") or []), "warnings_ok": scan.get("warnings_ok", True),
                  "lite": {"count": screener.LITE_COUNT, "days": screener.LITE_DAYS, "warning": screener.LITE_WARNING,
                           "odds_short": screener.LITE_ODDS_SHORT, "odds_detail": screener.LITE_ODDS_DETAIL},
                  "lists": [{"key": "top", "title": screener.TOP_TITLE, "items": scan["lists"].get("top", []),
                             "rule": screener.TOP_RULE, "warning": screener.TOP_WARNING, "note": screener.TOP_HISTORY,
                             "watch": "", "history": None}]
                           + [{"key": k, "title": title, "items": scan["lists"].get(k, []),
                             "rule": ("⚠ 這次抓不到月營收，以下沒有套用營收條件（舊規則）。" if k == "trend"
                                      and scan.get("rules", {}).get(k) == "v1" else "") + rule,
                             "watch": screener.PLANS[k][0], "history": replay.summary(history, k)}
                            for k, (title, rule) in screener.LISTS.items()]})


def previous_log(out: Path, site: str) -> list[dict]:
    """上一次部署的名單紀錄。網站上沒有（404）就從空的開始；其他錯誤直接丟出去，讓這次部署失敗、保留舊版。"""
    return published(out, site, "picks_log.json", [])


def previous_page(out: Path, site: str, name: str) -> dict | None:
    """上一次部署的頁面資料，拿來在這次抓到的比較舊時頂著用；抓不到就當作沒有。"""
    try:
        return published(out, site, name, None)
    except Exception as e:
        print("WARN previous", name, type(e).__name__, e)
        return None


def newer_picks(scan: dict | None, old: dict | None) -> dict:
    """這次的名單；掃描失敗、或資料日比網站上的還舊（Yahoo 半夜會暫時少最近一天）就沿用網站上那份。"""
    if scan and not (old and old.get("data_date", "") > scan["data_date"]):
        return build_picks(scan)
    if not old:
        raise ValueError("掃描失敗，網站上也沒有上一份名單")
    print(f"WARN picks 沿用上一份名單（資料日 {old.get('data_date')}；這次 {scan['data_date'] if scan else '掃描失敗'}）")
    return old


def newer_tracking(new: dict, old: dict | None) -> dict:
    """個股股價比網站上的還舊、名單又沒有增加，就沿用上一份，免得已經有的漲跌又變回空白。"""
    if old and old.get("batches") and new["stocks_last"] < old["last"] and new["count"] <= old["count"]:
        print(f"WARN tracking 沿用上一份（股價到 {old['last']}；這次只到 {new['stocks_last'] or '沒抓到'}）")
        return old
    return new


def published(out: Path, site: str, name: str, empty):
    if not site:                                              # 本機執行：接續輸出資料夾裡的
        p = out / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else empty
    req = urllib.request.Request(f"{site.rstrip('/')}/data/{name}", headers={"Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return empty
        raise


def build_tracking(log: list[dict], fetch=None, holidays: tuple | list = ()) -> dict:
    live_day = daily.live_day()                              # 抓股價之前就先看時間：抓到一半才過 14:30 也不能當成收盤價
    syms = {r["symbol"]: sources.yahoo_symbol(r["symbol"], r["market"]) for r in log}
    syms[tracking.BENCH] = tracking.BENCH_YAHOO
    since = min((r["data_date"] for r in log), default="")
    hist = (fetch(syms) if fetch else daily.tracking_histories(syms, since)) if log else {}
    rows = tracking.evaluate(log, hist, hist.get(tracking.BENCH), live_day)
    batches = tracking.batches(rows)
    for b in batches:                                        # 五位小數就夠顯示，檔案小很多
        for x in (b, *b["items"]):
            x.update({k: [None if v is None else round(v, 5) for v in x[k]] for k in ("market", "mean", "path") if k in x})
        for x in b["items"]:
            x["top"] = "top" in x.pop("lists")
            held = x.pop("held")
            if held:                                         # 「如果當時買了」用：買進價、每天收盤、領到的股利（沒有就省略）
                x["entry"], x["close"] = round(held["entry"], 2), [round(v, 2) for v in held["close"]]
                if any(held["cash"]):
                    x["cash"] = [round(v, 4) for v in held["cash"]]
    bench = hist.get(tracking.BENCH)
    last = str(bench["dates"][-1]) if bench else max((r["data_date"] for r in rows), default=now_tpe().date().isoformat())
    return clean({"since": min((r["data_date"] for r in rows), default=""),
                  "days": len({r["data_date"] for r in rows}), "count": len(rows),
                  "method": tracking.METHOD,
                  "matured": sum(r["r5"] is not None for r in rows),
                  "summary": [{**s, "title": screener.TITLES[s["list"]]} for s in tracking.summarize(rows)],
                  "stocks_last": max((str(h["dates"][-1]) for s, h in hist.items() if s != tracking.BENCH), default=""),
                  "batches": batches, "last": last, "max_days": tracking.MAX_DAYS, "custom_note": tracking.CUSTOM_NOTE,
                  "batch_note": tracking.BATCH_NOTE, "live_note": tracking.LIVE_NOTE if last == live_day else "",
                  "what_if": {"shares": tracking.WHAT_IF_SHARES, "money": tracking.WHAT_IF_MONEY, "intro": tracking.WHAT_IF_INTRO,
                              "warn": tracking.WHAT_IF_WARN, "how": tracking.WHAT_IF_HOW, "top": screener.TRACKED["top"],
                              "rank_note": tracking.RANK_NOTE, "rank_part": tracking.RANK_PART,
                              "rank_none": tracking.RANK_NONE},
                  "future": tracking.upcoming(last, [h["date"] for h in holidays])})


POOL_FORMAT = 1      # 研究紀錄的格式版本：欄位意思改了就 +1，並在 DEVDOC 2.6 記下


def build_pool_record(scan: dict) -> dict | None:
    """研究紀錄：這個資料日掃過的每一檔股票與當天的因子值（收盤定案才有，沒定案回傳 None）。"""
    if not scan.get("complete") or not scan.get("pool"):
        return None
    return clean({"format": POOL_FORMAT, "data_date": scan["data_date"], "scanned_at": scan["scanned_at"],
                  "app_version": APP_VERSION, "commit": os.environ.get("GITHUB_SHA", ""),
                  "rules": scan.get("rules", {}), "revenue_month": scan.get("revenue_month"),
                  "eps_season": scan.get("eps_season"), "market_total": scan.get("market_total"),
                  "universe": scan.get("universe"), "analysed": scan.get("analysed"),
                  "excluded": scan.get("excluded") or [], "errors": scan.get("errors") or [],
                  "pool": scan["pool"]})


def save_pool(record: dict | None, root: Path) -> Path | None:
    """寫成 root/年/日期.json。同一個資料日只寫第一次（已經有檔案就不動），跟名單追蹤同一個原則。"""
    if record is None:
        return None
    d = record["data_date"]
    p = root / d[:4] / f"{d}.json"
    if p.exists():
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n",
                 encoding="utf-8")
    return p


def build_glossary() -> dict:
    return {"cats": glossary.CATS, "terms": [asdict(t) for t in glossary.TERMS]}


def push_telegram(scan: dict, send=None) -> None:
    """網站排程的推播（選用）：有在 GitHub 設定密鑰才會送，只含公開名單。"""
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return
    from alphascope.data import telegram
    try:
        (send or telegram.send)(token, chat, digest.compose(scan))
        print("Telegram 已推播")
    except telegram.TelegramError as e:                      # 訊息不含 token
        print("WARN telegram", e)


def build_events(today, exdiv: list[dict], holidays: list[dict], days: int = 60) -> dict:
    items = events.build(today, days, exdiv, holidays)
    return clean({"days": days, "items": [{**e, "label": events.CATEGORIES[e["cat"]]} for e in items]})


def optional(out: Path, name: str, build) -> None:
    """觀察名單 / 事件是加分內容：失敗只警告，不擋市場總覽的部署。"""
    try:
        p = write(build(), out, name)
        print(f"{p}  ({p.stat().st_size / 1024:.1f} KB)")
    except Exception as e:
        print("WARN", name, type(e).__name__, e)


# 網頁版在瀏覽器裡跑的 Python 模組（只能依賴 numpy；tests/test_webapi.py 會驗證清單完整）
BUNDLE = ["alphascope/__init__.py", "alphascope/glossary.py", "alphascope/webapi.py",
          "alphascope/analysis/__init__.py", "alphascope/analysis/analog.py", "alphascope/analysis/fundamentals.py",
          "alphascope/analysis/indicators.py", "alphascope/analysis/insights.py", "alphascope/analysis/paper.py", "alphascope/analysis/digest.py", "alphascope/analysis/screener.py",
          "alphascope/analysis/portfolio.py", "alphascope/analysis/reach.py", "alphascope/reach_table.json",
          "alphascope/backtest/__init__.py", "alphascope/backtest/costs.py", "alphascope/backtest/invest.py",
          "alphascope/backtest/metrics.py", "alphascope/backtest/engine.py", "alphascope/backtest/guards.py",
          "alphascope/backtest/strategies.py", "alphascope/backtest/lab.py", "alphascope/backtest/blocks.py",
          "alphascope/data/__init__.py", "alphascope/data/adjust.py", "alphascope/data/prices.py"]


def build_bundle(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "py.zip"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        for name in BUNDLE:
            z.write(ROOT / name, name)
    return p


def build_version() -> dict:
    """網頁版靠這個知道要不要自動重新載入：只看程式（網頁外殼＋計算模組），每天更新資料不算新版。"""
    files = sorted(p for p in (ROOT / "web").rglob("*") if p.is_file() and "data" not in p.relative_to(ROOT / "web").parts)
    digest_ = hashlib.sha1()
    for p in files + [ROOT / name for name in BUNDLE]:
        digest_.update(p.relative_to(ROOT).as_posix().encode() + b"\0" + p.read_bytes())
    return {"code": digest_.hexdigest()[:16]}


def build_symbols(rows: list[dict]) -> list[list[str]]:
    """股票清單壓成 [代號, 名稱, 市場, 產業]，只留上市櫃與興櫃。"""
    if len(rows) < 500:
        raise ValueError(f"股票清單只有 {len(rows)} 筆")
    return [[r["id"], r["name"], r["market"], r["industry"]] for r in rows
            if r["market"] in ("twse", "tpex", "emerging") and r["id"].isalnum() and len(r["id"]) <= 6]


def usable(payload: dict) -> bool:
    got = sum(1 for q in payload["quotes"] if q["last"] is not None)
    return got >= len(payload["quotes"]) // 2


def write(payload: dict, out_dir: Path, name: str = "market.json") -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / name
    p.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                 encoding="utf-8")
    return p


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else ROOT / "web" / "data"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        store = Store(Path(tmp) / "export.db")
        service = DataService(store, lambda: os.environ.get("FINMIND_TOKEN", ""))
        payload = build_payload(service)
    for e in payload["errors"]:
        print("WARN", e)
    if not usable(payload):
        print("資料不足，放棄這次輸出（網站保留上一版）")
        return 1
    p = write(payload, out)
    print(f"{p}  ({p.stat().st_size / 1024:.1f} KB)  {payload['generated_at']}")
    print(build_bundle(out))
    write(build_glossary(), out, "glossary.json")
    write(build_version(), out, "version.json")
    optional(out, "symbols.json", lambda: build_symbols(sources.parse_stock_info(
        sources.finmind("TaiwanStockInfo", token=os.environ.get("FINMIND_TOKEN") or None))))
    pool_dir = os.environ.get("POOL_LOG_DIR")                # GitHub Actions：research-log 分支的工作目錄
    site = os.environ.get("SITE_URL", "")
    log = previous_log(out, site)
    old_picks, old_tracking = (previous_page(out, site, n) for n in ("picks.json", "tracking.json"))
    scan = None
    try:
        scan = daily.run_scan(revenue_cache=Path(pool_dir) / "revenue" if pool_dir else None, log=log)
        fresh = scan.get("complete") and not any(r["data_date"] == scan["data_date"] for r in log)
        log = tracking.append_log(log, scan)
        if fresh:                                            # 每個資料日只推一次
            push_telegram(scan)
    except Exception as e:
        print("WARN scan", type(e).__name__, e)
    if scan and pool_dir:
        try:
            saved = save_pool(build_pool_record(scan), Path(pool_dir))
            print(f"研究紀錄 {saved}" if saved else "研究紀錄：這個資料日已經有了或還沒收盤定案，不寫")
        except Exception as e:
            print("WARN pool", type(e).__name__, e)
    if pool_dir:                                             # 跟掃描成敗無關：集保資料錯過一週就補不回來
        research_log.collect(Path(pool_dir))
        for day in sorted({r["data_date"] for r in log if r["list"] == "top" and not r.get("rank")}):
            try:
                p = Path(pool_dir) / day[:4] / f"{day}.json"
                n = tracking.fill_ranks(log, json.loads(p.read_text(encoding="utf-8"))) if p.exists() else 0
                print(f"名次 {day}：補 {n} 筆")
            except Exception as e:
                print("WARN rank", day, type(e).__name__, e)
    write(log, out, "picks_log.json")                        # 就算今天掃描失敗，舊紀錄也要帶到新版網站
    optional(out, "picks.json", lambda: newer_picks(scan, old_picks))
    try:
        holidays = exchange.holidays()
    except Exception as e:                                   # 只影響「哪天會有」的估計，不要連累績效追蹤
        print("WARN holidays", type(e).__name__, e)
        holidays = []
    optional(out, "tracking.json", lambda: newer_tracking(build_tracking(log, holidays=holidays), old_tracking))
    optional(out, "events.json",
             lambda: build_events(now_tpe().date(), exchange.ex_dividends(), holidays or exchange.holidays()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
