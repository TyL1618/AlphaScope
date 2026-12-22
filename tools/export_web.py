"""產生手機版（PWA）用的資料檔 web/data/{market,picks,events}.json。GitHub Actions 每天跑幾次（.github/workflows/pages.yml）。

用法：python tools/export_web.py [輸出資料夾]
只依賴 numpy 與本專案的 data / analysis 模組（不需要 Qt），所以能在無介面的 Linux 上跑。
資料庫放暫存資料夾，每次重新下載；環境變數 FINMIND_TOKEN 可選。

抓到的資料太少（多半是資料源限流）會以非 0 結束，讓部署中止、網站保留上一版。
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alphascope import daily, glossary                             # noqa: E402
from alphascope.analysis import events, replay, screener           # noqa: E402
from alphascope.data import exchange, sources                      # noqa: E402
from alphascope.analysis import market as mk                       # noqa: E402
from alphascope.data.service import GLOBAL_SYMBOLS, DataService, now_tpe  # noqa: E402
from alphascope.data.store import Store                            # noqa: E402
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
    if isinstance(obj, (list, tuple)):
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
    return clean({
        "version": APP_VERSION,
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
                  "method": screener.method_steps(scan.get("market_total"), scan.get("universe", daily.UNIVERSE_SIZE)),
                  "lists": [{"key": k, "title": title, "rule": rule, "items": scan["lists"].get(k, []),
                             "watch": screener.PLANS[k][0], "history": replay.summary(history, k)}
                            for k, (title, rule) in screener.LISTS.items()]})


def build_events(today, exdiv: list[dict], holidays: list[dict], days: int = 45) -> dict:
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
          "alphascope/analysis/indicators.py", "alphascope/analysis/insights.py",
          "alphascope/backtest/__init__.py", "alphascope/backtest/costs.py", "alphascope/backtest/invest.py",
          "alphascope/backtest/metrics.py",
          "alphascope/data/__init__.py", "alphascope/data/adjust.py", "alphascope/data/prices.py"]


def build_bundle(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "py.zip"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        for name in BUNDLE:
            z.write(ROOT / name, name)
    return p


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
    optional(out, "symbols.json", lambda: build_symbols(sources.parse_stock_info(
        sources.finmind("TaiwanStockInfo", token=os.environ.get("FINMIND_TOKEN") or None))))
    optional(out, "picks.json", lambda: build_picks(daily.run_scan()))
    optional(out, "events.json",
             lambda: build_events(now_tpe().date(), exchange.ex_dividends(), exchange.holidays()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
