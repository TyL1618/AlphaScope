"""把用 FinMind 原始價補的股票做除權 / 減資還原，並補上 Yahoo 歷史被截短的股票。

用法：python adjust.py <AlphaScope> <快取>。輸出 prices_adj.pkl（原檔不動）。不算任何績效。
還原方式比照 Yahoo：股數變動（除權、權息、減資）往前調整，純除息不調。對外只送股票代號與日期。
"""
from __future__ import annotations

import datetime as dt
import pickle
import sys
import time
from pathlib import Path

ROOT, CACHE = (Path(a).resolve() for a in sys.argv[1:3])
sys.path[:0] = [str(ROOT), str(ROOT / "tools"), str(Path(__file__).resolve().parent)]

from alphascope.data import net, sources                      # noqa: E402

START, END = "2014-07-01", "2022-12-31"


def fm(dataset, sid):
    for k in range(5):
        try:
            time.sleep(1)
            return sources.finmind(dataset, sid, START, END)
        except net.NetError as e:
            if k == 4:
                raise
            print(f"  重試：{e}", flush=True)
            time.sleep(60)


def bars(sid):
    rows = [x for x in fm("TaiwanStockPrice", sid) if x.get("close", 0) > 0 and x.get("open", 0) > 0]
    return {"dates": [x["date"] for x in rows], "open": [x["open"] for x in rows], "high": [x["max"] for x in rows],
            "low": [x["min"] for x in rows], "close": [x["close"] for x in rows],
            "volume": [x["Trading_Volume"] for x in rows], "splits": [], "source": "finmind"}


def events(sid):
    """[(生效日, 股數倍數)]"""
    out = []
    for x in fm("TaiwanStockDividendResult", sid):
        if "權" in x["stock_or_cache_dividend"] and x["before_price"] > 0 and x["after_price"] > 0:
            out.append((x["date"], x["before_price"] / x["after_price"]))
    for x in fm("TaiwanStockCapitalReductionReferencePrice", sid):
        before, after = x.get("ClosingPriceonTheLastTradingDay"), x.get("PostReductionReferencePrice")
        if before and after:
            out.append((x["date"], before / after))
    return sorted(out)


def adjust(h, evs):
    for day, ratio in evs:
        for i, d in enumerate(h["dates"]):
            if d < day:
                for k in ("open", "high", "low", "close"):
                    h[k][i] /= ratio
                h["volume"][i] *= ratio
    h["splits"] = evs
    return h


def main():
    hist = pickle.loads((CACHE / "prices.pkl").read_bytes())
    periods = pickle.loads((CACHE / "periods.pkl").read_bytes())
    late = []
    for s, h in hist.items():
        if h["source"] == "yahoo" and h["dates"][0] > "2014-07-10":
            first = min(d for d, u in periods if s in u)
            if sum(d <= first for d in h["dates"]) < 250:
                late.append(s)
    replaced = []
    for s in sorted(late):
        other = bars(s)
        a, b = dt.date.fromisoformat(other["dates"][0]), dt.date.fromisoformat(hist[s]["dates"][0])
        print(f"{s}: Yahoo {b} / FinMind {a}", flush=True)
        if (b - a).days > 30:
            hist[s] = other
            replaced.append(s)
    print("改用 FinMind：", replaced, flush=True)
    applied = {}
    for s, h in sorted(hist.items()):
        if h["source"] != "finmind":
            continue
        evs = events(s)
        adjust(h, evs)
        if evs:
            applied[s] = [(d, round(r, 4)) for d, r in evs]
    print(f"FinMind 股票 {sum(h['source'] == 'finmind' for h in hist.values())} 檔，有還原事件 {len(applied)} 檔", flush=True)
    for s, evs in applied.items():
        print(" ", s, evs)
    (CACHE / "prices_adj.pkl").write_bytes(pickle.dumps(hist))


if __name__ == "__main__":
    main()
