"""回測股價快取（Yahoo）的品質檢查，並抽樣跟 FinMind 官方原始價交叉比對。

用法：python check_data.py <AlphaScope 專案資料夾> <輸出資料夾>
對外只送股票代號與日期。
"""
from __future__ import annotations

import collections
import csv
import json
import sys
from pathlib import Path

ROOT, OUT = (Path(a).resolve() for a in sys.argv[1:3])
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import numpy as np                                        # noqa: E402

import experiment_rules as ex                             # noqa: E402
from alphascope.data import sources                       # noqa: E402

data = ex.load_data(False)
hist, bench = data["hist"], data["bench"]
start = data["periods"][0][0]
zero, jumps = collections.Counter(), []
for sid, h in hist.items():
    c, v = np.array(h["close"], float), np.array(h["volume"], float)
    for i, d in enumerate(h["dates"]):
        if d <= start:
            continue
        if v[i] == 0:
            zero[d] += 1
        if i and abs(c[i] / c[i - 1] - 1) > 0.11:
            jumps.append((d, sid, float(c[i] / c[i - 1] - 1)))
res = {"zero_volume_top_dates": zero.most_common(6), "zero_volume_total": sum(zero.values()),
       "jumps_in_test_period": len(jumps), "jump_samples": sorted(jumps, key=lambda x: -abs(x[2]))[:8]}

used = collections.Counter()
with (OUT / "trades_portfolio_100k_10d.csv").open(encoding="utf-8-sig") as fh:
    for row in csv.DictReader(fh):
        used[row["sid"]] += 1
sample = [s for s, _ in used.most_common(15)] + ["TAIEX"]
checks = []
for sid in sample:
    official = {r["date"]: r for r in sources.finmind("TaiwanStockPrice", sid, start)}
    h = bench if sid == "TAIEX" else hist[sid]
    mine = {d: (float(o), float(c)) for d, o, c in zip(h["dates"], h["open"], h["close"]) if d >= start}
    both = [d for d in mine if d in official and official[d]["close"] > 0 and official[d]["open"] > 0]
    dc = np.array([mine[d][1] / official[d]["close"] - 1 for d in both])
    do = np.array([mine[d][0] / official[d]["open"] - 1 for d in both])
    checks.append({"sid": sid, "days": len(both), "official_days": len(official),
                   "only_official": len([d for d in official if d not in mine and d <= max(mine)]),
                   "only_cache": len([d for d in mine if d not in official]),
                   "close_diff_gt_0.5pct": float(np.mean(np.abs(dc) > 0.005)),
                   "open_diff_gt_0.5pct": float(np.mean(np.abs(do) > 0.005))})
    print(checks[-1], flush=True)
res["cross_check"] = checks
(OUT / "data_check.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in res.items() if k != "cross_check"}, ensure_ascii=False))
