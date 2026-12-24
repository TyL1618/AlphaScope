"""保留期驗證（照 prereg.md）。

用法：python test.py <AlphaScope 專案資料夾> <快取資料夾> <暫存資料夾> check|holdout
check：用探索期（2022-10～2026-12）資料跑同一套程式，應重現 10 天 IC 0.066（t 4.5）。
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
import pickle
import sys
from pathlib import Path

ROOT, CACHE, TMPDIR = (Path(a).resolve() for a in sys.argv[1:4])
MODE = sys.argv[4]
HERE = Path(__file__).resolve().parent
sys.argv = [sys.argv[0], str(ROOT), str(HERE), str(TMPDIR)]        # audit.py 讀這三個
sys.path.insert(0, str(HERE.parent))

import numpy as np                                               # noqa: E402

import audit as a                                                # noqa: E402
from alphascope.analysis import replay                           # noqa: E402
from alphascope.analysis.tracking import ROUND_TRIP_COST          # noqa: E402

FACT = {"vol": -1, "value": 1, "yoy": 1, "eps_ratio": 1}


def eps_restated(table, splits):
    """(代號, 日期) → (累計 EPS, 比去年同期多幾元)。

    兩年的 EPS 之間若有股數變動，先把去年的換到今年的股數基準；結果再換到還原股價的基準。
    """
    dates = [row[0] for row in table]
    by_season = {(y, q): (d_avail, values) for d_avail, y, q, values in table}

    def factor(sid, after, upto="9999"):
        return float(np.prod([x for d, x in splits.get(sid, []) if after < d <= upto]))

    def at(sid, day):
        k = int(np.searchsorted(dates, day, side="right")) - 1
        if k < 0:
            return None, None
        avail, y, q, now = table[k]
        v = now.get(sid)
        old_avail, old_values = by_season.get((y - 1, q), (None, {}))
        old = old_values.get(sid)
        if v is None or old is None:
            return v, None
        up = v - old / factor(sid, old_avail, avail)
        return v, up / factor(sid, avail)

    return at


def load():
    if MODE == "check":
        data = a.ex.load_data(False)
        splits = pickle.loads((TMPDIR / "splits.pkl").read_bytes())
        eps = a.ff.load_eps(a.dt.date(2026, 12, 23))
        first, last = "2022-10-01", "2026-12-31"
    else:
        hist = pickle.loads((CACHE / "prices_adj.pkl").read_bytes())
        data = {"periods": pickle.loads((CACHE / "periods.pkl").read_bytes()), "hist": hist,
                "bench": pickle.loads((CACHE / "bench.pkl").read_bytes()),
                "revenue": pickle.loads((CACHE / "revenue.pkl").read_bytes())}
        splits = {s: h["splits"] for s, h in hist.items()}
        data["hist"] = {s: {"dates": h["dates"], **{k: np.array(h[k], float) for k in
                                                    ("open", "high", "low", "close", "volume")}}
                        for s, h in hist.items()}
        data["bench"] = {"dates": data["bench"]["dates"],
                         **{k: np.array(data["bench"][k], float) for k in ("open", "high", "low", "close")}}
        eps = []
        for year in range(2014, 2023):
            for q in (1, 2, 3, 4):
                add, md = a.ff.AVAILABLE[q]
                eps.append((f"{year + add}-{md}", year, q,
                            json.loads((CACHE / "eps" / f"{year}Q{q}.json").read_text(encoding="utf-8"))))
        eps.sort()
        first, last = "2016-01-01", "2022-09-30"
    days = a.build_days(data, eps_restated(eps, splits), a.er.margin_change({}), {})
    days = [(d, rows) for d, rows in days if first <= d <= last]
    data["_index"] = {s: {d: i for i, d in enumerate(h["dates"])} for s, h in data["hist"].items()}
    return data, days


def ranks(v):
    v = np.asarray(v, float)
    r = np.empty(len(v))
    r[v.argsort(kind="stable")] = np.arange(len(v))
    for u in np.unique(v):
        m = v == u
        if m.sum() > 1:
            r[m] = r[m].mean()
    return r


def nw(x, lag):
    x = np.asarray(x, float)
    n, m = len(x), x.mean()
    e = x - m
    var = e @ e / n
    for k in range(1, lag + 1):
        var += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    return float(m), float(m / math.sqrt(var / n))


def fillable(h, i):
    """隔天有開盤、且不是整天鎖在漲停（買不到）。"""
    if i + 1 >= len(h["close"]) or not h["open"][i + 1] > 0:
        return False
    o = h["open"][i + 1]
    return not (o >= h["close"][i] * 1.095 and h["low"][i + 1] >= o * 0.999)


def trade(h, i, horizon, data_end):
    """隔天開盤買、第 i+horizon 天收盤賣；期間下市就用最後一個收盤價出場（不丟掉）。"""
    c = h["close"]
    if i + horizon >= len(c) and h["dates"][-1] >= data_end:
        return None                                              # 還沒到期，不是下市
    exit_i = min(i + horizon, len(c) - 1)
    seg = c[i:exit_i + 1]
    if np.any(np.abs(np.diff(seg) / seg[:-1]) > 0.11):
        return None
    return float(c[exit_i] / h["open"][i + 1] - 1 - ROUND_TRIP_COST), h["dates"][exit_i], exit_i < i + horizon


def sharpe(r):
    ex = np.asarray(r, float) - (1.015 ** (1 / 252) - 1)
    return float(ex.mean() / ex.std(ddof=1) * math.sqrt(252))


def calendar(data, sel, horizon, top):
    cb, cs = 0.001425 + 0.0005, 0.001425 + 0.003 + 0.0005
    dates = [d for d, _ in sel]
    acc, cnt = np.zeros(len(dates)), np.zeros(len(dates))
    for start, (_day, rows) in enumerate(sel, 1):
        paths = []
        for r in (rows if top is None else rows[:top]):
            h, i = data["hist"][r["sid"]], r["i"]
            if not fillable(h, i):
                continue
            path = {}
            for k in range(1, horizon + 1):
                if i + k >= len(h["close"]):
                    break
                v = h["close"][i + k] / h["open"][i + 1] / (1 + cb)
                sold = k == horizon or i + k == len(h["close"]) - 1
                path[h["dates"][i + k]] = float(v * (1 - cs) if sold else v)
            paths.append(path)
        if not paths:
            continue
        last, prev = [1.0] * len(paths), 1.0
        for k in range(start, min(start + horizon, len(dates))):
            last = [p.get(dates[k], x) for p, x in zip(paths, last)]
            if k == start + horizon - 1:
                last = [p[list(p)[-1]] for p in paths]
            now = float(np.mean(last))
            acc[k] += now / prev - 1
            cnt[k] += 1
            prev = now
    ok = cnt > 0
    return [d for d, o in zip(dates, ok) if o], acc[ok] / cnt[ok]


def main():
    data, days = load()
    sel = a.select(days)
    bench = data["bench"]
    R = {"mode": MODE, "first": days[0][0], "last": days[-1][0], "days": len(days),
         "avg_candidates": float(np.mean([len(r) for _, r in sel]))}
    cache: dict = {}
    skipped = collections.Counter()

    def fwd(sid, i, h_):
        key = (sid, i, h_)
        if key not in cache:
            h, value = data["hist"][sid], None
            if not fillable(h, i):
                skipped[f"{h_}天 買不到"] += 1
            else:
                t = trade(h, i, h_, bench["dates"][-1])
                if t is None:
                    skipped[f"{h_}天 異常跳動或未到期"] += 1
                else:
                    idx = replay._index_return(bench, h["dates"][i + 1], t[1])
                    if idx is not None:
                        value = (t[0], t[0] - idx)
                        skipped[f"{h_}天 提早下市出場"] += int(t[2])
            cache[key] = value
        return cache[key]

    for horizon in (10, 20):
        ic = collections.defaultdict(list)
        ic_days, quint, diff, top_x, low = [], [[] for _ in range(5)], [], [], []
        for day, rows in sel:
            rows = [r for r in rows if fwd(r["sid"], r["i"], horizon)]
            if len(rows) < 10:
                continue
            y = np.array([fwd(r["sid"], r["i"], horizon)[0] for r in rows])
            ry = ranks(y)
            for name in (*FACT, "score"):
                v = [r["score"] if name == "score" else (-1e18 if r[name] is None else FACT[name] * r[name]) for r in rows]
                x = ranks(v)
                ic[name].append(float(np.corrcoef(x, ry)[0, 1]))
                if name == "score":
                    for q, part in enumerate(np.array_split(np.argsort(x, kind="stable"), 5)):
                        quint[q].append(float(y[part].mean() - y.mean()))
                        if q == 0:
                            low.append(float(y[part].mean() - np.delete(y, part).mean()))
            ic_days.append(day)
            diff.append(float(y[:5].mean() - y.mean()))                   # rows 已依綜合分排好
            top_x += [fwd(r["sid"], r["i"], horizon)[1] for r in rows[:5]]
        res = {"days": len(ic_days), "ic": {n: nw(v, horizon) for n, v in ic.items()},
               "ic_by_year": {}, "quintiles": [float(np.mean(q)) for q in quint],
               "top5_minus_candidates": nw(diff, horizon),
               "bottom20_minus_rest": nw(low, horizon),
               "top5_excess": {"mean": float(np.mean(top_x)), "median": float(np.median(top_x))}}
        for y_ in sorted({d[:4] for d in ic_days}):
            m = [v for v, d in zip(ic["score"], ic_days) if d[:4] == y_]
            res["ic_by_year"][y_] = {"ic": float(np.mean(m)), "days": len(m)}
        bpos = {d: i for i, d in enumerate(bench["dates"])}
        out = {}
        series = {"前5名": calendar(data, sel, horizon, 5), "全部候選": calendar(data, sel, horizon, None)}
        dates = series["前5名"][0]
        c = bench["close"]
        series["加權指數"] = (dates, np.array([c[bpos[d]] / c[bpos[d] - 1] - 1 for d in dates]))
        for name, (d, r) in series.items():
            s = a.metrics.summarize([d[0]] + d, np.concatenate([[1.0], np.cumprod(1 + r)]))
            out[name] = {"cagr": s["cagr"], "mdd": s["mdd"], "sharpe": sharpe(r), "sharpe_old": s["sharpe"]}
        for name, other in (("前5減候選", "全部候選"), ("前5減指數", "加權指數")):
            m, t = nw(series["前5名"][1] - series[other][1], 10)
            out[name] = {"ann": m * 245, "t": t}
        res["calendar"] = out
        R[str(horizon)] = res

    ids = {s for _, u in data["periods"] for s in u}
    missing = sorted(ids - set(data["hist"]))
    R["universe"] = {"ids": len(ids), "missing": len(missing), "missing_share": len(missing) / len(ids)}
    main_res = R["10"]
    ic, t = main_res["ic"]["score"]
    positive = sum(v["ic"] > 0 for v in main_res["ic_by_year"].values())
    R["verdict"] = {"ic": ic, "t": t, "positive_years": positive, "years": len(main_res["ic_by_year"]),
                    "result": "成立" if ic >= 0.03 and t >= 2 and positive >= 5
                    else "放棄" if ic <= 0 or t < 1 else "不下結論"}
    low_m, low_t = main_res["bottom20_minus_rest"]
    top_m, top_t = main_res["top5_minus_candidates"]
    R["gate_filter"] = {"diff": low_m, "t": low_t, "result": "過關" if low_m < 0 and low_t <= -2 else "未過"}
    R["gate_top5"] = {"diff": top_m, "t": top_t, "result": "過關" if top_m > 0 and top_t >= 2 else "未過"}
    R["skipped"] = dict(skipped)
    R["hashes"] = {n: hashlib.sha256((HERE / n).read_bytes()).hexdigest()[:16]
                   for n in ("prereg.md", "test.py", "adjust.py", "fetch.py")}
    (HERE / f"result_{MODE}.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(R, ensure_ascii=False))


if __name__ == "__main__":
    main()
