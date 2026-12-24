"""量化「股價被事後分割調整、EPS 沒調整」造成的前視偏差。

回測用的 Yahoo 股價已按之後發生的分割 / 配股往回調整，但排名用的「EPS 增減 ÷ 股價」拿的是當年公布的 EPS。
之後分割過的股票（多半是漲很多的），歷史上的分母被縮小、分數被灌高。這裡把分母還原成當時的股價再重跑。

用法：python leak_check.py <AlphaScope 專案資料夾> <輸出資料夾> <暫存資料夾>（要先跑過 audit.py）
"""
from __future__ import annotations

import json
import pickle

import numpy as np

import audit as a
from alphascope import daily
from alphascope.data import sources

data = a.ex.load_data(False)
data["_index"] = {s: {d: i for i, d in enumerate(h["dates"])} for s, h in data["hist"].items()}
days = pickle.loads((a.TMP / "days.pkl").read_bytes())

cache = a.TMP / "splits.pkl"
if cache.exists():
    splits = pickle.loads(cache.read_bytes())
else:
    def events(sym):
        r = sources.yahoo_chart(sym, range_="5y")
        if not r["rows"]:
            raise sources.NetError(sym)
        return {"splits": r["splits"]}

    got = daily.fetch_histories({s: f"{s}.TW" for s in data["hist"]}, fetch=events)
    got.update(daily.fetch_histories({s: f"{s}.TWO" for s in data["hist"] if s not in got}, fetch=events))
    splits = {s: v["splits"] for s, v in got.items()}
    cache.write_bytes(pickle.dumps(splits))

fixed, changed = [], set()
for day, rows in days:
    out = []
    for r in rows:
        factor = float(np.prod([x for d, x in splits.get(r["sid"], []) if d > day]))
        if factor != 1.0 and r["eps_up"] is not None:
            changed.add(r["sid"])
            r = {**r, "eps_ratio": r["eps_up"] / (r["f"]["close"] * factor)}
        out.append(r)
    fixed.append((day, out))

res = {"stocks_with_later_split": len(changed), "splits_fetched_for": len(splits), "before": {}, "after": {}}
for name, d in (("before", days), ("after", fixed)):
    sel = a.select(d)
    for h in (5, 10, 15, 20):
        st = a.tstats(a.signal_trades(sel, data, h, 5))
        p = a.perf(a.simulate(sel, data, hold=h))
        res[name][h] = {"excess_median": st["excess_median"], "mean": st["mean"], "win": st["win"], "pf": st["pf"],
                        "port_cagr": p["cagr"], "port_mdd": p["mdd"], "port_total": p["total_return"]}
(a.OUT / "leak_check.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(res, ensure_ascii=False))
