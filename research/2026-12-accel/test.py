"""營收加速驗證（照 prereg.md）。

用法：python test.py <AlphaScope 專案資料夾> <快取資料夾> check|run
check：資料完整性，加上用「假的報酬」確認統計程式（沒效果時不亂過關、種進去的效果抓得到）；不看真的報酬。
run：算真的結果，寫 result.json。
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
import pickle
import sys
from pathlib import Path

import numpy as np

ROOT, CACHE = (Path(a).resolve() for a in sys.argv[1:3])
MODE = sys.argv[3]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from alphascope.analysis import replay, screener                # noqa: E402
from alphascope.analysis.tracking import ROUND_TRIP_COST        # noqa: E402

FIRST, LAST, DATA_END = "2009-01-05", "2015-11-30", "2015-12-31"
HORIZONS = (20, 5, 10, 60)
MIN_GROUP, LAG, PERMS = 3, 40, 500


def usable_from(y, m):
    if (y, m) == (2013, 1):
        return "2013-02-20"
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y}-{m:02d}-12"


def load_revenue():
    """[(可用日, {代號: (最新月年增, 是否加速 或 None)})]"""
    files = sorted((CACHE / "revenue").glob("*.json"))
    months = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    out = []
    for k in range(len(files)):
        y, m = map(int, files[k].stem.split("-"))
        now = {}
        for sid, (cur, old) in months[k].items():
            yoy = cur / old - 1 if old > 0 else None
            accel = None
            if k >= 11 and all(sid in x for x in months[k - 11:k + 1]):
                pairs = np.array([x[sid] for x in months[k - 11:k + 1]])
                (c3, o3), (c12, o12) = pairs[-3:].sum(0), pairs.sum(0)
                if o3 > 0 and o12 > 0:
                    accel = bool(c3 / o3 > c12 / o12)
            now[sid] = (yoy, accel)
        out.append((usable_from(y, m), now))
    return out


def load():
    get = lambda n: pickle.loads((CACHE / f"{n}.pkl").read_bytes())
    hist = get("prices")
    bench = get("bench")
    for h in [*hist.values(), bench]:
        for k in ("open", "high", "low", "close", "volume"):
            h[k] = np.array(h[k], float)
    return get("periods"), hist, bench


def candidates(periods, hist, bench, rev):
    """每個訊號日符合現行名單規則的候選股。"""
    starts, rev_dates = [p[0] for p in periods], [d for d, _ in rev]
    index_of = {s: {d: i for i, d in enumerate(h["dates"])} for s, h in hist.items()}
    rows = []
    for day in (d for d in bench["dates"] if FIRST <= d <= LAST):
        k = int(np.searchsorted(starts, day, side="left")) - 1
        month = int(np.searchsorted(rev_dates, day, side="right")) - 1
        for sid in periods[k][1]:
            i = index_of.get(sid, {}).get(day)
            if i is None:
                continue
            h = hist[sid]
            s = slice(max(0, i + 1 - replay.WINDOW), i + 1)
            f = screener.features(h["close"][s], h["volume"][s])
            if f is None or screener.value20(h["close"][s], h["volume"][s]) < screener.MIN_VALUE20:
                continue
            yoy, accel = rev[month][1].get(sid, (None, None))
            kinds = [key for key in screener.match(f) if screener.allowed(key, None if yoy is None else yoy * 100)]
            if kinds:
                rows.append({"day": day, "sid": sid, "i": i, "month": month, "yoy": yoy, "accel": accel, "kinds": kinds})
    return rows


def trade(h, i, n):
    """(扣成本報酬含現金股利, 進場日, 出場日) 或剔除原因。"""
    c, o, d = h["close"], h["open"], h["dates"]
    if i + 1 >= len(c):
        return "下市或停牌"
    limit = 1.095 if d[i + 1] >= "2015-06-01" else 1.065
    if o[i + 1] >= c[i] * limit and h["low"][i + 1] >= o[i + 1] * 0.999:
        return "鎖漲停買不到"
    if i + n >= len(c) and d[-1] >= "2015-12-25":
        return "還沒到期"
    j = min(i + n, len(c) - 1)
    seg = c[i:j + 1]
    if np.any(np.abs(np.diff(seg) / seg[:-1]) > 0.11):
        return "跳動超過 11%"
    return float((c[j] + paid(h, d[i + 1], d[j])) / o[i + 1] - 1 - ROUND_TRIP_COST), d[i + 1], d[j]


def paid(h, buy, sell):
    return sum(a for d, a in h["dividends"] if buy < d <= sell)


def bench_return(bench, buy, sell):
    a = int(np.searchsorted(bench["dates"], buy))
    b = int(np.searchsorted(bench["dates"], sell, side="right")) - 1
    return float((bench["close"][b] + paid(bench, bench["dates"][a], bench["dates"][b])) / bench["open"][a] - 1)


def nw(x, lag=LAG):
    x = np.asarray(x, float)
    n, m = len(x), x.mean()
    e = x - m
    var = e @ e / n
    for k in range(1, min(lag, n - 1) + 1):
        var += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    return float(m), float(m / math.sqrt(max(var, 1e-18) / n))


def daily_diff(day, flag, value, n_days):
    """每天 flag 組平均 − 其餘平均；任一組不到 MIN_GROUP 檔的日子不算。"""
    n1, n0 = np.bincount(day[flag], minlength=n_days), np.bincount(day[~flag], minlength=n_days)
    ok = (n1 >= MIN_GROUP) & (n0 >= MIN_GROUP)
    s1 = np.bincount(day[flag], value[flag], n_days)
    s0 = np.bincount(day[~flag], value[~flag], n_days)
    return ok, s1[ok] / n1[ok], s0[ok] / n0[ok]


def placebo(rows, value, real_t, rng, perms=PERMS):
    """把整條加速紀錄換給別檔股票，回傳 (p, 假 t 值的標準差)。"""
    ids = {s: k for k, s in enumerate(sorted({r["sid"] for r in rows}))}
    sid, month = np.array([ids[r["sid"]] for r in rows]), np.array([r["month"] for r in rows])
    table = np.zeros((len(ids), month.max() + 1), bool)
    for s, k in ids.items():
        for m in range(table.shape[1]):
            table[k, m] = REV[m][1].get(s, (None, None))[1] is True
    days = np.unique([r["day"] for r in rows], return_inverse=True)[1]
    ts = []
    for _ in range(perms):
        flag = table[rng.permutation(len(ids))][sid, month]
        _ok, a, b = daily_diff(days, flag, value, days.max() + 1)
        ts.append(nw(a - b)[1])
    return float((1 + np.sum(np.array(ts) >= real_t)) / (perms + 1)), float(np.std(ts))


def compare(rows, value, market):
    """加速組對沒加速組的完整比較。market：同期 0050。"""
    names, day = np.unique([r["day"] for r in rows], return_inverse=True)
    flag = np.array([r["accel"] is True for r in rows])
    ok, a, b = daily_diff(day, flag, value, len(names))
    if ok.sum() < 60:
        return {"days": int(ok.sum()), "note": "天數太少"}
    _, wa, wb = daily_diff(day, flag, (value > 0).astype(float), len(names))
    _, xa, xb = daily_diff(day, flag, value - market, len(names))
    _, ba, bb = daily_diff(day, flag, (value > market).astype(float), len(names))
    used = names[ok]
    out = {"days": int(ok.sum()), "n_accel": int(flag.sum()), "n_other": int((~flag).sum()),
           "diff": nw(a - b), "win_diff": nw(wa - wb), "vs0050": nw(xa), "other_vs0050": nw(xb),
           "years": {y: float((a - b)[[d[:4] == y for d in used]].mean()) for y in sorted({d[:4] for d in used})}}
    for name, m in (("accel", flag), ("other", ~flag)):
        v, x = value[m], value[m] - market[m]
        out[name] = {"mean": float(v.mean()), "median": float(np.median(v)), "win": float((v > 0).mean()),
                     "avg_win": float(v[v > 0].mean()), "avg_loss": float(v[v <= 0].mean()),
                     "beat0050": float((x > 0).mean()), "vs0050": float(x.mean())}
    return out


def data_check(periods, hist, rows):
    ids = {s for _, u in periods for s in u}
    none = sum(r["accel"] is None for r in rows)
    per_day = collections.Counter(r["day"] for r in rows)
    acc = collections.Counter(r["day"] for r in rows if r["accel"])
    both = sum(acc[d] >= MIN_GROUP and per_day[d] - acc[d] >= MIN_GROUP for d in per_day)
    return {"stocks": len(ids), "missing": sorted(ids - set(hist)), "missing_share": len(ids - set(hist)) / len(ids),
            "finmind": sum(h["source"] == "finmind" for h in hist.values()),
            "candidate_rows": len(rows), "candidate_days": len(per_day), "per_day": float(np.mean(list(per_day.values()))),
            "usable_days": both, "accel_share": float(np.mean([r["accel"] is True for r in rows])),
            "accel_unknown": none, "accel_unknown_share": none / len(rows)}


def self_test(rows):
    """假報酬：市場共同波動＋每檔股票自己的連續走勢，長得像真的重疊 20 天報酬，但跟營收無關。"""
    rng = np.random.default_rng(7)
    days = sorted({r["day"] for r in rows})
    pos = {d: k for k, d in enumerate(days)}
    day = np.array([pos[r["day"]] for r in rows])
    sids = sorted({r["sid"] for r in rows})
    col = np.array([sids.index(r["sid"]) for r in rows])
    flag = np.array([r["accel"] is True for r in rows])
    box = np.ones(20)

    def fake():
        shock = rng.normal(0, 0.02, (len(days) + 19, len(sids))) + rng.normal(0, 0.012, (len(days) + 19, 1))
        total = np.apply_along_axis(lambda x: np.convolve(x, box, "valid"), 0, shock)
        return total[day, col]

    null = [nw(np.subtract(*daily_diff(day, flag, fake(), len(days))[1:]))[1] for _ in range(100)]
    v = fake() + 0.015 * flag
    _, a, b = daily_diff(day, flag, v, len(days))
    m, t = nw(a - b)
    p, sd = placebo(rows, v, t, rng, 200)
    return {"null_t_mean": float(np.mean(null)), "null_t_sd": float(np.std(null)),
            "null_t_over_2": float(np.mean(np.array(null) >= 2)), "planted_1.5%": {"diff": m, "t": t, "placebo_p": p, "placebo_sd": sd}}


def main():
    global REV
    REV = load_revenue()
    periods, hist, bench = load()
    path = CACHE / "rows.pkl"
    if path.exists():
        rows = pickle.loads(path.read_bytes())
    else:
        rows = candidates(periods, hist, bench, REV)
        path.write_bytes(pickle.dumps(rows))
    R = {"data": data_check(periods, hist, rows)}
    if MODE == "check":
        R["self_test"] = self_test(rows)
        print(json.dumps(R, ensure_ascii=False, indent=1))
        return
    for n in HORIZONS:
        skipped, keep, value, market = collections.Counter(), [], [], []
        for r in rows:
            t = trade(hist[r["sid"]], r["i"], n)
            if isinstance(t, str):
                skipped[t] += 1
                continue
            keep.append(r)
            value.append(t[0])
            market.append(bench_return(bench, t[1], t[2]))
        value, market = np.array(value), np.array(market)
        res = compare(keep, value, market)
        res["skipped"] = dict(skipped)
        if n == 20:
            p, sd = placebo(keep, value, res["diff"][1], np.random.default_rng(20261228))
            res["placebo"] = {"p": p, "t_sd": sd}
            subsets = {k: [k in r["kinds"] for r in keep] for k in screener.LISTS}
            subsets["只看年增>0"] = [r["yoy"] is not None and r["yoy"] > 0 for r in keep]
            subsets["不含2013"] = [r["day"][:4] != "2013" for r in keep]
            res["subsets"] = {}
            for name, m in subsets.items():
                m = np.array(m)
                res["subsets"][name] = compare([r for r, x in zip(keep, m) if x], value[m], market[m])
        R[str(n)] = res
    x = R["20"]
    years = sum(v > 0 for v in x["years"].values())
    R["verdict"] = {
        "A": x["diff"][0] >= 0.005 and x["diff"][1] >= 2 and years >= 5 and x["placebo"]["p"] < 0.05,
        "B": x["win_diff"][0] > 0 and x["win_diff"][1] >= 2, "C": x["vs0050"][0] > 0 and x["vs0050"][1] >= 2,
        "positive_years": years}
    R["hashes"] = {n: hashlib.sha256((HERE / n).read_bytes()).hexdigest()[:16] for n in ("prereg.md", "fetch.py", "test.py")}
    (HERE / "result.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(R, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
