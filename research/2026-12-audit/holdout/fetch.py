"""抓保留期驗證需要的資料（只印筆數，不算任何績效）。可中斷後重跑。

用法：python fetch.py <AlphaScope 專案資料夾> <快取資料夾>
對外只送股票代號與日期。
"""
from __future__ import annotations

import datetime as dt
import json
import pickle
import sys
import time
from pathlib import Path

ROOT, CACHE = (Path(a).resolve() for a in sys.argv[1:3])
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import backtest_picks as bp                                   # noqa: E402
from alphascope import daily                                  # noqa: E402
from alphascope.data import earnings, exchange, net, revenue, sources   # noqa: E402

START = dt.date(2014, 7, 1)
END = "2022-12-31"
CACHE.mkdir(parents=True, exist_ok=True)


def retry(fn, *args, tries=5, wait=45):
    for k in range(tries):
        try:
            return fn(*args)
        except net.NetError as e:
            if k == tries - 1:
                raise
            print(f"  重試：{e}", flush=True)
            time.sleep(wait)


def saved(name, build):
    path = CACHE / f"{name}.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    data = build()
    path.write_bytes(pickle.dumps(data))
    return data


def quarters():
    for y in range(2015, 2023):
        for m in (1, 4, 7, 10):
            if (2015, 10) <= (y, m) <= (2022, 7):
                yield dt.date(y, m, 1)


def snapshot(q):
    def build():
        day, rows = retry(bp.snapshot_on_or_after, q)
        uni = daily.pick_universe(rows)
        time.sleep(2)
        print(f"股票池 {day}: 全市場 {len(rows)}、上櫃 {sum(r['market'] == 'tpex' for r in rows)}、入選 {len(uni)}", flush=True)
        return day, len(rows), [(s["id"], s["market"]) for s in uni]
    return saved(f"snap_{q}", build)


def yahoo(sym):
    r = sources.yahoo_chart(sym, range_=None, start=START)
    rows = [x for x in r["rows"] if x[0] <= END]
    if len(rows) < 30:
        raise net.NetError(f"{sym} 沒有資料")
    d, o, h, l, c, v = zip(*rows)
    return {"dates": list(d), "open": list(o), "high": list(h), "low": list(l), "close": list(c),
            "volume": list(v), "splits": r["splits"], "source": "yahoo"}


def finmind(sid):
    rows = [x for x in retry(sources.finmind, "TaiwanStockPrice", sid, START.isoformat(), END)
            if x.get("close", 0) > 0 and x.get("open", 0) > 0]
    if len(rows) < 30:
        return None
    return {"dates": [x["date"] for x in rows], "open": [x["open"] for x in rows], "high": [x["max"] for x in rows],
            "low": [x["min"] for x in rows], "close": [x["close"] for x in rows],
            "volume": [x["Trading_Volume"] for x in rows], "splits": [], "source": "finmind"}


def prices(markets):
    def build():
        got = daily.fetch_histories({s: sources.yahoo_symbol(s, m) for s, m in markets.items()}, fetch=yahoo)
        got.update(daily.fetch_histories(
            {s: sources.yahoo_symbol(s, "tpex" if m == "twse" else "twse") for s, m in markets.items() if s not in got},
            fetch=yahoo))
        missing = sorted(set(markets) - set(got))
        print(f"Yahoo 抓到 {len(got)}，缺 {len(missing)}，改用 FinMind 補", flush=True)
        for sid in missing:
            h = finmind(sid)
            if h:
                got[sid] = h
            time.sleep(1)
        print(f"補完後 {len(got)} / {len(markets)}", flush=True)
        return got
    return saved("prices", build)


def main():
    periods, markets = [], {}
    for q in quarters():
        day, _n, uni = snapshot(q)
        periods.append((day, [s for s, _ in uni]))
        markets.update(dict(uni))
    saved("periods", lambda: periods)
    print(f"股票池 {len(periods)} 期、{len(markets)} 檔", flush=True)

    hist = prices(markets)
    print("缺：", sorted(set(markets) - set(hist)), flush=True)
    saved("bench", lambda: yahoo("^TWII"))

    rev = None
    for _attempt in range(12):
        try:
            rev = revenue.series(dt.date(2015, 7, 1), dt.date(2022, 12, 31), progress=lambda m: None,
                                 cache=CACHE / "revenue")
            break
        except net.NetError as e:
            print(f"月營收中斷（{e}），休息後接著抓", flush=True)
            time.sleep(90)
    if rev is None:
        raise SystemExit("月營收抓不齊，晚點再跑一次")
    saved("revenue", lambda: rev)
    print(f"月營收 {len(rev)} 個月", flush=True)

    folder = CACHE / "eps"
    folder.mkdir(exist_ok=True)
    for year in range(2014, 2023):
        for q in (1, 2, 3, 4):
            path = folder / f"{year}Q{q}.json"
            if path.exists():
                continue
            data = retry(earnings.season, year, q, tries=8, wait=60)
            path.write_text(json.dumps(data), encoding="utf-8")
            print(f"EPS {year}Q{q}: {len(data)}", flush=True)
            time.sleep(2)
    print("資料齊了", flush=True)


if __name__ == "__main__":
    main()
