"""抓營收加速驗證的資料（只印筆數，不算任何報酬）。可中斷後重跑。

用法：python fetch.py <AlphaScope 專案資料夾> <快取資料夾>
對外只送股票代號與日期。
"""
from __future__ import annotations

import datetime as dt
import json
import pickle
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT, CACHE = (Path(a).resolve() for a in sys.argv[1:3])
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import backtest_picks as bp                                   # noqa: E402
from alphascope import daily                                  # noqa: E402
from alphascope.data import net, sources                      # noqa: E402

START, END = "2007-07-01", "2015-12-31"
CACHE.mkdir(parents=True, exist_ok=True)


def retry(fn, *args, tries=6, wait=30):
    for k in range(tries):
        try:
            return fn(*args)
        except net.NetError as e:
            if k == tries - 1:
                raise
            print(f"  重試：{str(e)[:100]}", flush=True)
            time.sleep(wait * (k + 1))


def saved(name, build):
    path = CACHE / f"{name}.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    data = build()
    path.write_bytes(pickle.dumps(data))
    return data


# ── 月營收：{代號: [當月, 去年當月]} ──
def revenue_month(y, m):
    path = CACHE / "revenue" / f"{y}-{m:02d}.json"
    if path.exists():
        return
    out = {}
    for market in ("sii", "otc"):
        for suffix in (("",) if y < 2013 else ("_0", "_1")):
            url = f"https://mopsov.twse.com.tw/nas/t21/{market}/t21sc03_{y - 1911}_{m}{suffix}.html"
            html = retry(net.get_bytes, url).decode("cp950", "replace")
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
                cells = [re.sub(r"<[^>]+>|&nbsp;", "", x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
                if len(cells) > 6 and re.fullmatch(r"\d{4}", cells[0]):
                    try:
                        value = [float(cells[k].replace(",", "")) for k in (2, 4)]
                    except ValueError:
                        continue
                    if out.setdefault(cells[0], value) != value:
                        print(f"  {y}/{m} {cells[0]} 重複列數字不同：{out[cells[0]]} / {value}", flush=True)
    if len(out) < 1000:
        raise SystemExit(f"{y}/{m} 只讀到 {len(out)} 家")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out), encoding="utf-8")
    print(f"月營收 {y}/{m:02d}：{len(out)} 家", flush=True)


def revenues():
    y, m = 2007, 12
    while (y, m) <= (2015, 10):
        revenue_month(y, m)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    print("月營收齊了", flush=True)


# ── 股票池 ──
def snapshot(q):
    def build():
        day, rows = retry(bp.snapshot_on_or_after, q)
        uni = daily.pick_universe(rows)
        time.sleep(1.5)
        print(f"股票池 {day}: 全市場 {len(rows)}、上櫃 {sum(r['market'] == 'tpex' for r in rows)}、入選 {len(uni)}", flush=True)
        return day, [(s["id"], s["market"]) for s in uni]
    return saved(f"snap_{q}", build)


# ── 日 K ──
def yahoo(sym):
    r = sources.yahoo_chart(sym, range_=None, start=dt.date.fromisoformat(START))
    rows = [x for x in r["rows"] if x[0] <= END]
    if len(rows) < 30:
        raise net.NetError(f"{sym} 沒有資料")
    d, o, h, l, c, v = zip(*rows)
    return {"dates": list(d), "open": list(o), "high": list(h), "low": list(l), "close": list(c), "volume": list(v),
            "splits": r["splits"], "dividends": [x for x in r["dividends"] if x[0] <= END], "source": "yahoo"}


def fm(dataset, sid):
    for _ in range(12):                              # 免費額度每小時重算：用完就等，不換方法繞過
        try:
            time.sleep(1)
            return sources.finmind(dataset, sid, START, END)
        except net.NetError as e:
            print(f"  FinMind 等 8 分鐘：{str(e)[-60:]}", flush=True)
            time.sleep(480)
    raise SystemExit("FinMind 額度一直沒回來，晚點再跑")


def finmind(sid, before="9999"):
    """FinMind 原始價，股數變動（除權、減資）往前還原，現金股利另列。before：開頭沒有比這天早就不用了。"""
    rows = [x for x in fm("TaiwanStockPrice", sid) if x.get("close", 0) > 0 and x.get("open", 0) > 0]
    if len(rows) < 30 or rows[0]["date"] >= before:
        return None
    h = {"dates": [x["date"] for x in rows], "open": [x["open"] for x in rows], "high": [x["max"] for x in rows],
         "low": [x["min"] for x in rows], "close": [x["close"] for x in rows],
         "volume": [x["Trading_Volume"] for x in rows], "source": "finmind"}
    splits, cash = [], []
    for x in fm("TaiwanStockDividendResult", sid):
        kind, before, after = x["stock_or_cache_dividend"], x["before_price"], x["after_price"]
        if before > 0 and after > 0:
            if "權" in kind:                         # 權息拆不開時整筆當成還原倍數，報酬已含息
                splits.append((x["date"], before / after))
            else:
                cash.append((x["date"], before - after))
    for x in fm("TaiwanStockCapitalReductionReferencePrice", sid):
        before, after = x.get("ClosingPriceonTheLastTradingDay"), x.get("PostReductionReferencePrice")
        if before and after:
            splits.append((x["date"], before / after))
    for day, ratio in sorted(splits):
        for i, d in enumerate(h["dates"]):
            if d < day:
                for k in ("open", "high", "low", "close"):
                    h[k][i] /= ratio
                h["volume"][i] *= ratio
        cash = [(d, a / ratio if d < day else a) for d, a in cash]
    return {**h, "splits": sorted(splits), "dividends": sorted(cash)}


def prices(markets, firsts):
    def build():
        got = saved("yahoo", lambda: from_yahoo(markets))
        missing = sorted(set(markets) - set(got))
        short = sorted(s for s, h in got.items() if h["dates"][0] > "2007-07-10"
                       and sum(d <= firsts[s] for d in h["dates"]) < 250)
        print(f"Yahoo {len(got)} 檔、缺 {len(missing)}、開頭太短 {len(short)}，後兩者查 FinMind", flush=True)
        for sid in missing + short:
            before = got[sid]["dates"][0][:8] + "00" if sid in got else "9999"
            h = saved(f"fm_{sid}", lambda: finmind(sid, before))
            if h and h["dates"][0] < before:
                got[sid] = h
        print(f"補完 {len(got)} / {len(markets)}，其中 FinMind {sum(h['source'] == 'finmind' for h in got.values())}；"
              f"還是缺：{sorted(set(markets) - set(got))}", flush=True)
        return got
    return saved("prices", build)


def from_yahoo(markets):
    got = daily.fetch_histories({s: sources.yahoo_symbol(s, m) for s, m in markets.items()}, fetch=yahoo)
    got.update(daily.fetch_histories(
        {s: sources.yahoo_symbol(s, "tpex" if m == "twse" else "twse") for s, m in markets.items() if s not in got},
        fetch=yahoo))
    return got


def stocks():
    periods, markets, firsts = [], {}, {}
    for y in range(2008, 2016):
        for m in (1, 4, 7, 10):
            if (2008, 10) <= (y, m) <= (2015, 10):
                day, uni = snapshot(dt.date(y, m, 1))
                periods.append((day, [s for s, _ in uni]))
                for s, market in uni:
                    markets[s] = market
                    firsts.setdefault(s, day)
    saved("periods", lambda: periods)
    print(f"股票池 {len(periods)} 期、{len(markets)} 檔", flush=True)
    prices(markets, firsts)


def main():
    saved("bench", lambda: finmind("0050"))
    with ThreadPoolExecutor(2) as pool:
        for f in [pool.submit(revenues), pool.submit(stocks)]:
            f.result()
    print("資料齊了", flush=True)


if __name__ == "__main__":
    main()
