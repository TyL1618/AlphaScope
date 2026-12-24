"""資料完整性檢查（不算任何績效）。用法：python datacheck.py <AlphaScope> <快取>"""
import collections, json, pickle, sys
from pathlib import Path
ROOT, CACHE = (Path(a).resolve() for a in sys.argv[1:3])
sys.path.insert(0, str(ROOT))
hist = pickle.loads((CACHE / "prices.pkl").read_bytes())
periods = pickle.loads((CACHE / "periods.pkl").read_bytes())
bench = pickle.loads((CACHE / "bench.pkl").read_bytes())
days = bench["dates"]
have = {s: set(h["dates"]) for s, h in hist.items()}
total = miss = 0
bad = collections.Counter()
for k, (start, uni) in enumerate(periods):
    end = periods[k + 1][0] if k + 1 < len(periods) else "2022-09-30"
    span = [d for d in days if start < d <= end and d <= "2022-09-30"]
    for s in uni:
        total += len(span)
        n = sum(d not in have[s] for d in span)
        miss += n
        if span and n / len(span) > 0.2:
            bad[s] += n
print("大盤交易日", sum("2016-01-01" <= d <= "2022-09-30" for d in days), "首末", days[0], days[-1])
print("股票池 股-日", total, "缺", miss, f"{miss/total:.2%}", "缺超過兩成的股票", len(bad))
print([(s, n, hist[s]["source"], hist[s]["dates"][0], hist[s]["dates"][-1]) for s, n in bad.most_common(20)])
fm = sorted(s for s, h in hist.items() if h["source"] == "finmind")
print("FinMind", len(fm), fm)
