"""避開容易大跌的股票（照 prereg.md）。

用法：python research/2026-12-avoid/test.py check|explore|confirm
check：用假報酬確認統計程式，不看真的報酬。explore：2022-10～2026-11，四種剔除法。confirm：2009～2015，只跑挑中的那一種。
需要 tools/.cache/prices.pkl（tools/experiment_rules.py 產生）與 tools/.cache/accel/（research/2026-12-accel 產生）。
"""
from __future__ import annotations

import bisect
import collections
import datetime as dt
import hashlib
import json
import math
import pickle
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CACHE = ROOT / "tools" / ".cache"
sys.path.insert(0, str(ROOT))

from alphascope.analysis import replay, screener                # noqa: E402
from alphascope.analysis.tracking import ROUND_TRIP_COST        # noqa: E402
from alphascope.data import revenue                             # noqa: E402

RULES = {"V": "波動最大", "M": "三個月漲最多", "B": "離月線最遠", "C": "三項綜合"}
HORIZONS = (20, 5, 10, 60)
MIN_DAY, LAG, BIG = 9, 40, 0.15


# ── 候選股 ──
def feature_row(h, i):
    w = slice(max(0, i + 1 - replay.WINDOW), i + 1)
    f = screener.features(h["close"][w], h["volume"][w])
    if f is None or screener.value20(h["close"][w], h["volume"][w]) < screener.MIN_VALUE20:
        return None
    return f


def pack(day, sid, i, kinds, f):
    return {"day": day, "sid": sid, "i": i, "kinds": kinds, "V": f["vol_ann"], "M": f["r3m"], "B": f["close"] / f["ma20"] - 1}


def load_explore():
    d = pickle.loads((CACHE / "prices.pkl").read_bytes())
    path = CACHE / "avoid" / "explore.pkl"
    if path.exists():
        rows = pickle.loads(path.read_bytes())
    else:
        starts = [p[0] for p in d["periods"]]
        yoy = revenue.as_of(revenue.series(dt.date(2022, 8, 1), dt.date(2026, 12, 22), progress=lambda m: None, cache=CACHE / "revenue"))
        index = {s: {x: i for i, x in enumerate(h["dates"])} for s, h in d["hist"].items()}
        rows = []
        for day in (x for x in d["bench"]["dates"] if x > starts[0]):
            for s in d["periods"][bisect.bisect_left(starts, day) - 1][1]:
                i = index.get(s, {}).get(day)
                f = feature_row(d["hist"][s], i) if i is not None else None
                kinds = [k for k in screener.match(f) if screener.allowed(k, yoy(s, day))] if f else []
                if kinds:
                    rows.append(pack(day, s, i, kinds, f))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(pickle.dumps(rows))
    return rows, d["hist"], d["bench"], "2026-12-01"


def load_confirm():
    get = lambda n: pickle.loads((CACHE / "accel" / f"{n}.pkl").read_bytes())
    hist, bench = get("prices"), get("bench")
    for h in [*hist.values(), bench]:
        for k in ("open", "high", "low", "close", "volume"):
            h[k] = np.array(h[k], float)
    rows = [pack(r["day"], r["sid"], r["i"], r["kinds"], feature_row(hist[r["sid"]], r["i"])) for r in get("rows")]
    return rows, hist, bench, "2015-12-25"


def drop_flags(rows, day):
    """每種剔除法 -> 要剔除的（每天數值最高的 ceil(n/3) 檔）；以及候選夠多、要列入的日子。"""
    out = {k: np.zeros(len(rows), bool) for k in RULES}
    use = np.zeros(len(rows), bool)
    x = {k: np.array([r[k] for r in rows]) for k in "VMB"}
    order = np.argsort(day, kind="stable")
    for idx in np.split(order, np.flatnonzero(np.diff(day[order])) + 1):
        if len(idx) < MIN_DAY:
            continue
        use[idx] = True
        ranks = {k: np.argsort(np.argsort(x[k][idx], kind="stable"), kind="stable").astype(float) for k in "VMB"}
        ranks["C"] = ranks["V"] + ranks["M"] + ranks["B"]
        for k in RULES:
            out[k][idx[np.argsort(-ranks[k], kind="stable")[:math.ceil(len(idx) / 3)]]] = True
    return out, use


# ── 報酬 ──
def paid(h, buy, sell):
    return sum(a for d, a in h.get("dividends", ()) if buy < d <= sell)


def trade(h, i, n, alive):
    c, o, d = h["close"], h["open"], h["dates"]
    if i + 1 >= len(c):
        return "下市或停牌"
    limit = 1.095 if d[i + 1] >= "2015-06-01" else 1.065
    if o[i + 1] >= c[i] * limit and h["low"][i + 1] >= o[i + 1] * 0.999:
        return "鎖漲停買不到"
    if i + n >= len(c) and d[-1] >= alive:
        return "還沒到期"
    j = min(i + n, len(c) - 1)
    seg = c[i:j + 1]
    if np.any(np.abs(np.diff(seg) / seg[:-1]) > 0.11):
        return "跳動超過 11%"
    return float((c[j] + paid(h, d[i + 1], d[j])) / o[i + 1] - 1 - ROUND_TRIP_COST), d[i + 1], d[j]


def bench_return(b, buy, sell):
    i, j = bisect.bisect_left(b["dates"], buy), bisect.bisect_right(b["dates"], sell) - 1
    return float((b["close"][j] + paid(b, b["dates"][i], b["dates"][j])) / b["open"][i] - 1)


# ── 統計 ──
def nw(x, lag=LAG):
    x = np.asarray(x, float)
    n, m = len(x), x.mean()
    e = x - m
    var = e @ e / n
    for k in range(1, min(lag, n - 1) + 1):
        var += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    return float(m), float(m / math.sqrt(max(var, 1e-18) / n))


def by_day(day, flag, value, n_days):
    """每天（留下平均, 剔除平均, 全部平均）；任一組沒有股票的日子不算。"""
    n1, n0 = np.bincount(day[~flag], minlength=n_days), np.bincount(day[flag], minlength=n_days)
    s1, s0 = np.bincount(day[~flag], value[~flag], n_days), np.bincount(day[flag], value[flag], n_days)
    ok = (n1 > 0) & (n0 > 0)
    return ok, s1[ok] / n1[ok], s0[ok] / n0[ok], (s1 + s0)[ok] / (n1 + n0)[ok]


def side(v, m):
    return {"n": len(v), "mean": float(v.mean()), "median": float(np.median(v)), "win": float((v > 0).mean()),
            "avg_win": float(v[v > 0].mean()), "avg_loss": float(v[v <= 0].mean()), "big_loss": float((v <= -BIG).mean()),
            "big_gain": float((v >= BIG).mean()), "vs_market": float((v - m).mean()), "beat_market": float((v > m).mean())}


def compare(names, day, flag, value, market):
    big = (value <= -BIG).astype(float)
    ok, bk, bd, _ = by_day(day, flag, big, len(names))
    _, mk, md, ma = by_day(day, flag, value, len(names))
    _, xk, _, xa = by_day(day, flag, value - market, len(names))
    years = np.array([d[:4] for d in names[ok]])
    yearly = {y: [float((bk - bd)[years == y].mean()), float((mk - ma)[years == y].mean())] for y in sorted(set(years))}
    neg = sum(v[0] < 0 for v in yearly.values()) / len(yearly)
    R = {"days": int(ok.sum()), "big_diff": nw(bk - bd), "mean_diff": nw(mk - md), "kept_minus_all": nw(mk - ma),
         "kept_vs_market": nw(xk), "all_vs_market": nw(xa), "years": yearly, "years_fewer_big_loss": neg,
         "kept": side(value[~flag], market[~flag]), "dropped": side(value[flag], market[flag]), "all": side(value, market)}
    R["gate_big"] = R["big_diff"][1] <= -2 and neg >= 0.8
    R["gate_mean"] = R["kept_minus_all"][0] >= 0
    R["gate_better"] = R["mean_diff"][0] > 0 and R["mean_diff"][1] >= 2
    return R


def placebo(names, day, value, real, rng, perms=500):
    """同一天隨機剔除三分之一：大賠比例差有幾次不輸真的。"""
    big, count = (value <= -BIG).astype(float), np.bincount(day)
    start = np.concatenate([[0], np.cumsum(count)[:-1]])
    out = []
    for _ in range(perms):
        order = np.lexsort((rng.random(len(day)), day))
        pos = np.empty(len(day), int)
        pos[order] = np.arange(len(day)) - start[day[order]]
        _, k, d, _ = by_day(day, pos < np.ceil(count[day] / 3), big, len(names))
        out.append((k - d).mean())
    return float((1 + np.sum(np.array(out) <= real)) / (perms + 1))


def evaluate(rows, hist, bench, alive, n):
    day_all = np.unique([r["day"] for r in rows], return_inverse=True)[1]
    flags, use = drop_flags(rows, day_all)                       # 先依當天全部候選決定剔除誰，再算報酬
    keep, value, market, skipped, cache = [], [], [], collections.Counter(), {}
    for k in np.flatnonzero(use):
        t = trade(hist[rows[k]["sid"]], rows[k]["i"], n, alive)
        if isinstance(t, str):
            skipped[t] += 1
            continue
        keep.append(k)
        value.append(t[0])
        if t[1:] not in cache:
            cache[t[1:]] = bench_return(bench, *t[1:])
        market.append(cache[t[1:]])
    names, day = np.unique([rows[k]["day"] for k in keep], return_inverse=True)
    return names, day, {r: f[keep] for r, f in flags.items()}, np.array(value), np.array(market), dict(skipped), np.array(keep)


def study(data, rules):
    rows, hist, bench, alive = data
    R = {}
    for n in HORIZONS:
        names, day, flags, v, m, skipped, keep = evaluate(rows, hist, bench, alive, n)
        R[str(n)] = {"skipped": skipped, "first": names[0], "last": names[-1], **{r: compare(names, day, flags[r], v, m) for r in rules}}
        if n != 20:
            continue
        for r in rules:
            x = R["20"][r]
            x["placebo"] = placebo(names, day, v, x["big_diff"][0], np.random.default_rng(20261229))
            x["kinds"] = {}
            for kind in screener.LISTS:
                on = np.array([kind in rows[k]["kinds"] for k in keep])
                nm, dd = np.unique(names[day[on]], return_inverse=True)
                c = compare(nm, dd, flags[r][on], v[on], m[on])
                x["kinds"][kind] = {q: c[q] for q in ("days", "big_diff", "mean_diff", "kept_minus_all")}
    return R


def self_test(rows):
    """假報酬：波動固定、跟剔除無關；再讓被剔除的波動變大，看抓不抓得到大賠變多。"""
    rng = np.random.default_rng(7)
    names, day = np.unique([r["day"] for r in rows], return_inverse=True)
    flags, use = drop_flags(rows, day)
    sid = np.unique([r["sid"] for r in rows], return_inverse=True)[1]
    f = flags["V"][use]

    def fake():
        shock = rng.normal(0, 0.025, (len(names) + 19, sid.max() + 1)) + rng.normal(0, 0.01, (len(names) + 19, 1))
        c = np.vstack([np.zeros(sid.max() + 1), np.cumsum(shock, 0)])
        return (c[20:] - c[:-20])[day, sid][use]

    def big_t(v):
        _, a, b, _ = by_day(day[use], f, (v <= -BIG).astype(float), len(names))
        return nw(a - b)

    null = [big_t(fake())[1] for _ in range(100)]
    v = fake()
    return {"dropped_share": float(f.mean()), "null_t_mean": float(np.mean(null)), "null_t_sd": float(np.std(null)),
            "null_t_under_-2": float(np.mean(np.array(null) <= -2)), "planted": big_t(np.where(f, v * 1.4, v))}


def main():
    mode = sys.argv[1]
    if mode == "check":
        for name, load in (("explore", load_explore), ("confirm", load_confirm)):
            rows = load()[0]
            print(name, len(rows), json.dumps(self_test(rows), ensure_ascii=False))
        return
    path = HERE / "result.json"
    R = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if mode == "explore":
        R["explore"] = study(load_explore(), list(RULES))
        ok = [r for r in RULES if R["explore"]["20"][r]["gate_big"] and R["explore"]["20"][r]["gate_mean"]]
        R["chosen"] = max(ok, key=lambda r: R["explore"]["20"][r]["kept_minus_all"][0]) if ok else None
    else:
        if not R.get("chosen"):
            raise SystemExit("探索沒有一種過關，依約定不看確認期")
        R["confirm"] = study(load_confirm(), [R["chosen"]])
    R["hashes"] = {n: hashlib.sha256((HERE / n).read_bytes()).hexdigest()[:16] for n in ("prereg.md", "test.py")}
    path.write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
    pct = lambda x: f"{x * 100:+.2f}%"
    part = R["explore" if mode == "explore" else "confirm"]
    print("挑中", R["chosen"], part["20"]["first"], part["20"]["last"], part["20"]["skipped"])
    for n in HORIZONS:
        for r in [k for k in RULES if k in part[str(n)]]:
            x = part[str(n)][r]
            print(f"\n{n}天 剔除{RULES[r]} 天數{x['days']}｜大賠差 {pct(x['big_diff'][0])} t{x['big_diff'][1]:.1f} 年度{x['years_fewer_big_loss']:.0%}"
                  f"｜留下−剔除 {pct(x['mean_diff'][0])} t{x['mean_diff'][1]:.1f}｜留下−全部 {pct(x['kept_minus_all'][0])} t{x['kept_minus_all'][1]:.1f}"
                  f"｜留下比大盤 {pct(x['kept_vs_market'][0])} t{x['kept_vs_market'][1]:.1f} 全部比大盤 {pct(x['all_vs_market'][0])}"
                  f"｜關卡 {x['gate_big']} {x['gate_mean']} {x['gate_better']} 安慰劑 {x.get('placebo')}")
            for g in ("kept", "dropped", "all") if n == 20 else ():
                print("   ", g, {k: round(v, 4) for k, v in x[g].items()})
            if n == 20:
                print("    分年[大賠差, 留下−全部]", {y: [round(a * 100, 1) for a in v] for y, v in x["years"].items()})
                print("    型態", {k: {q: [round(a, 4) for a in w] if isinstance(w, list | tuple) else w for q, w in v.items()} for k, v in x["kinds"].items()})


if __name__ == "__main__":
    main()
