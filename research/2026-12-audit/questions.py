"""回答第二輪審查問題：因子 IC / 分組、市場曝險、配對檢定、日曆時間組合、CSV 檢查、檢定力。

用法：python questions.py <AlphaScope 專案資料夾> <輸出資料夾> <暫存資料夾>（要先跑過 audit.py）
只做分析，不改任何選股參數。
"""
from __future__ import annotations

import collections
import csv
import json
import math
import pickle

import numpy as np

import audit as a
from alphascope.analysis import replay

FACT = {"vol": -1, "value": 1, "yoy": 1, "eps_ratio": 1}          # 正負號：分數越高越好
NAMES = {"vol": "低波動", "value": "高成交值", "yoy": "營收成長", "eps_ratio": "EPS成長", "score": "綜合分"}
R: dict = {}

data = a.ex.load_data(False)
hist, bench = data["hist"], data["bench"]
data["_index"] = {s: {d: i for i, d in enumerate(h["dates"])} for s, h in hist.items()}
days = pickle.loads((a.TMP / "days.pkl").read_bytes())
# 修掉分割前視偏差（見 leak_check.py）：EPS 增減要除以當時的股價
splits = pickle.loads((a.TMP / "splits.pkl").read_bytes())
for day, rows in days:
    for r in rows:
        factor = float(np.prod([x for d, x in splits.get(r["sid"], []) if d > day]))
        if factor != 1.0 and r["eps_up"] is not None:
            r["eps_ratio"] = r["eps_up"] / (r["f"]["close"] * factor)
industry = a.er.industries()
bpos = {d: i for i, d in enumerate(bench["dates"])}
bclose = np.array(bench["close"], float)
bret = np.concatenate([[0.0], bclose[1:] / bclose[:-1] - 1])
rng = np.random.default_rng(11)

live = a.select(days)
pool = [(d, [r for r in rows if r["value"] >= 1e8]) for d, rows in days]


def beta(sid, i, n=120):
    h = hist[sid]
    c = np.array(h["close"][max(0, i - n):i + 1], float)
    d = h["dates"][max(0, i - n):i + 1]
    x = np.array([bret[bpos[k]] for k in d[1:] if k in bpos])
    y = np.array([c[j] / c[j - 1] - 1 for j in range(1, len(c)) if d[j] in bpos])
    if len(x) < 40:
        return 1.0
    return float(np.cov(x, y)[0, 1] / np.var(x, ddof=1))


FWD: dict = {}


def fwd(sid, i, h_):
    key = (sid, i, h_)
    if key not in FWD:
        h = hist[sid]
        t = replay.trade(h, i, h_) if i + h_ < len(h["close"]) else None
        if t is None:
            FWD[key] = None
        else:
            idx = replay._index_return(bench, h["dates"][i + 1], t[1])
            FWD[key] = None if idx is None else (t[0], t[0] - idx)
    return FWD[key]


def ranks(v):
    v = np.asarray(v, float)
    order = v.argsort(kind="stable")
    r = np.empty(len(v))
    r[order] = np.arange(len(v))
    for u in np.unique(v):                      # 同值取平均名次
        m = v == u
        if m.sum() > 1:
            r[m] = r[m].mean()
    return r


def z(v):
    s = v.std()
    return (v - v.mean()) / s if s > 0 else v * 0


def nw(x, lag):
    """平均值與 Newey-West t 值（持有期重疊造成自相關）。"""
    x = np.asarray(x, float)
    n, m = len(x), x.mean()
    e = x - m
    var = e @ e / n
    for k in range(1, min(lag, n - 1) + 1):
        var += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    se = math.sqrt(max(var, 0) / n)
    return float(m), float(m / se) if se > 0 else 0.0


def factor_value(r, name):
    if name == "score":
        return r["score"]
    v = r[name]
    return -1e18 if v is None else FACT[name] * v


# ───── 一、因子 ─────
for horizon in (10, 20):
    for uni_name, sel in (("候選股", live), ("股票池全部", pool)):
        ic = collections.defaultdict(list)
        ic_beta, ic_neutral = collections.defaultdict(list), collections.defaultdict(list)
        quint = collections.defaultdict(lambda: [[] for _ in range(5)])
        fm = []
        for day, rows in sel:
            rows = [r for r in rows if fwd(r["sid"], r["i"], horizon)]
            if len(rows) < 10:
                continue
            if uni_name == "股票池全部":
                sc = a.composite(rows)
                rows = [{**r, "score": sc[r["sid"]]} for r in rows]
            y = np.array([fwd(r["sid"], r["i"], horizon)[0] for r in rows])
            b = np.array([beta(r["sid"], r["i"]) for r in rows])
            move = np.array([fwd(r["sid"], r["i"], horizon)[0] - fwd(r["sid"], r["i"], horizon)[1] for r in rows])
            resid = y - b * move                                     # 扣掉「beta × 同期大盤」
            ind = np.array([industry.get(r["sid"], "") for r in rows])
            ry = ranks(y)
            for name in (*FACT, "score"):
                x = ranks([factor_value(r, name) for r in rows])
                ic[name].append(float(np.corrcoef(x, ry)[0, 1]))
                ic_beta[name].append(float(np.corrcoef(x, ranks(resid))[0, 1]))
                xn, yn = x.copy(), ry.copy()
                for g in np.unique(ind):
                    m = ind == g
                    xn[m] -= x[m].mean()
                    yn[m] -= ry[m].mean()
                if xn.std() > 0 and yn.std() > 0:
                    ic_neutral[name].append(float(np.corrcoef(xn, yn)[0, 1]))
                order = np.argsort(x, kind="stable")
                for q, part in enumerate(np.array_split(order, 5)):
                    quint[name][q].append(float(y[part].mean() - y.mean()))
            X = np.column_stack([np.ones(len(rows))] + [z(ranks([factor_value(r, n) for r in rows])) for n in FACT]
                                + [z(b), z(np.array([r["r3m"] for r in rows]))])
            fm.append(np.linalg.lstsq(X, y, rcond=None)[0])
        fm = np.array(fm)
        res = {}
        for name in (*FACT, "score"):
            m, t = nw(ic[name], horizon)
            qm = [float(np.mean(q)) for q in quint[name]]
            spread = np.array(quint[name][4]) - np.array(quint[name][0])
            res[NAMES[name]] = {"ic": m, "t": t, "icir_daily": float(m / np.std(ic[name])),
                                "ic_beta_adj": nw(ic_beta[name], horizon), "ic_industry_neutral": nw(ic_neutral[name], horizon),
                                "quintile_excess": qm, "q5_q1": nw(spread, horizon),
                                "monotonic": bool(all(qm[k] <= qm[k + 1] for k in range(4)))}
        coef = {n: nw(fm[:, k + 1], horizon) for k, n in enumerate([NAMES[n] for n in FACT] + ["beta", "近三月漲幅"])}
        R[f"factor_{horizon}_{uni_name}"] = {"days": len(fm), "factors": res, "fama_macbeth": coef}
    print("因子", horizon, flush=True)

# 排名 1～10 名各自的表現（每天、不去重）
for horizon in (10, 20):
    by = collections.defaultdict(list)
    for day, rows in live:
        day_vals = [fwd(r["sid"], r["i"], horizon) for r in rows]
        day_vals = [v for v in day_vals if v]
        if len(day_vals) < 10:
            continue
        base = np.mean([v[0] for v in day_vals])
        for r in rows[:10]:
            v = fwd(r["sid"], r["i"], horizon)
            if v:
                by[r["rank"]].append((v[0], v[1], v[0] - base))
    R[f"rank_{horizon}"] = {k: {"n": len(v), "ret": float(np.mean([x[0] for x in v])),
                                "median_excess": float(np.median([x[1] for x in v])),
                                "vs_candidates": nw([x[2] for x in v], horizon)} for k, v in sorted(by.items())}


# ───── 二、平均 / 中位數 / 截尾、配對檢定 ─────
def trimmed(x, p=0.1):
    x = np.sort(np.asarray(x))
    k = int(len(x) * p)
    return float(x[k:len(x) - k].mean())


def block_ci(x, block, stat=np.mean, n=4000):
    x = np.asarray(x)
    k = math.ceil(len(x) / block)
    out = []
    for _ in range(n):
        s = rng.integers(0, len(x) - block, k)
        out.append(stat(np.concatenate([x[j:j + block] for j in s])[:len(x)]))
    return [float(np.percentile(out, 2.5)), float(np.percentile(out, 97.5))]


power = {}
for horizon in (10, 20):
    top_all, cand_all, diff, diff_med, bench_diff = [], [], [], [], []
    for day, rows in live:
        v = [fwd(r["sid"], r["i"], horizon) for r in rows]
        t5 = [x for x in v[:5] if x]
        al = [x for x in v if x]
        if len(t5) < 3 or len(al) < 10:
            continue
        top_all += [x[1] for x in t5]
        cand_all += [x[1] for x in al]
        diff.append(np.mean([x[0] for x in t5]) - np.mean([x[0] for x in al]))
        diff_med.append(np.median([x[0] for x in t5]) - np.median([x[0] for x in al]))
        bench_diff.append(np.mean([x[1] for x in t5]))
    diff, bench_diff = np.array(diff), np.array(bench_diff)
    offs = [diff[o::horizon] for o in range(horizon)]
    sig = float(np.mean([s.std(ddof=1) for s in offs]))
    R[f"paired_{horizon}"] = {
        "top5_excess": {"mean": float(np.mean(top_all)), "median": float(np.median(top_all)), "trimmed10": trimmed(top_all)},
        "cand_excess": {"mean": float(np.mean(cand_all)), "median": float(np.median(cand_all)), "trimmed10": trimmed(cand_all)},
        "top5_minus_cand": {"mean_t": nw(diff, horizon), "ci": block_ci(diff, 2 * horizon), "median_of_daily": float(np.median(diff)),
                            "trimmed10": trimmed(diff), "daily_median_diff": nw(diff_med, horizon)},
        "top5_minus_bench": {"mean_t": nw(bench_diff, horizon), "ci": block_ci(bench_diff, 2 * horizon)},
        "nonoverlap": {"periods": int(np.mean([len(s) for s in offs])), "sigma": sig,
                       "mean_range": [float(min(s.mean() for s in offs)), float(max(s.mean() for s in offs))],
                       "t_range": [float(min(s.mean() / s.std(ddof=1) * math.sqrt(len(s)) for s in offs)),
                                   float(max(s.mean() / s.std(ddof=1) * math.sqrt(len(s)) for s in offs))]}}
    need = {}
    for delta in (0.0025, 0.005, 0.01):
        n = (1.645 + 0.842) ** 2 * sig ** 2 / delta ** 2
        need[str(delta)] = {"periods": int(math.ceil(n)), "years": float(n * horizon / 245)}
    power[horizon] = {"sigma": sig, "need": need}
R["power"] = power


# 日曆時間組合：每天開一個 1/H 資金的批次，消除起始日運氣
def calendar(sel, horizon, top):
    cb, cs = 0.001425 + 0.0005, 0.001425 + 0.003 + 0.0005
    dates = [d for d, _ in sel]
    pos = {d: k for k, d in enumerate(dates)}
    acc, cnt = np.zeros(len(dates)), np.zeros(len(dates))
    for day, rows in sel:
        picks = rows if top is None else rows[:top]
        paths = []
        for r in picks:
            h, i = hist[r["sid"]], r["i"]
            if i + 1 >= len(h["close"]) or not h["open"][i + 1] > 0:
                continue
            path = {}
            for k in range(1, horizon + 1):
                j = i + k
                if j >= len(h["close"]):
                    break
                v = h["close"][j] / h["open"][i + 1] / (1 + cb)
                if k == horizon:
                    v *= 1 - cs
                path[h["dates"][j]] = float(v)
            paths.append(path)
        if not paths:
            continue
        last = [1.0] * len(paths)
        prev = 1.0
        start = pos[day] + 1
        for k in range(start, min(start + horizon, len(dates))):
            for n, p in enumerate(paths):
                last[n] = p.get(dates[k], last[n])
            if k == start + horizon - 1:             # 個股缺一天資料時，最後一天仍要結算（含賣出成本）
                last = [p[list(p)[-1]] for p in paths]
            now = float(np.mean(last))
            acc[k] += now / prev - 1
            cnt[k] += 1
            prev = now
    ok = cnt > 0
    return [d for d, o in zip(dates, ok) if o], acc[ok] / cnt[ok]


def curve_stats(dates, r):
    e = np.concatenate([[1.0], np.cumprod(1 + r)])
    s = a.metrics.summarize([dates[0]] + dates, e)
    m = np.array([bret[bpos[d]] for d in dates])
    X = np.column_stack([np.ones(len(r)), m])
    coef = np.linalg.lstsq(X, r, rcond=None)[0]
    res = r - X @ coef
    _m, t = nw(res + coef[0], 10)
    return {"cagr": s["cagr"], "vol": s["vol"], "sharpe": s["sharpe"], "mdd": s["mdd"], "beta": float(coef[1]),
            "alpha_ann": float(coef[0] * 245), "alpha_t": t, "years": s["yearly"]}


for horizon in (10, 20):
    series = {name: calendar(live, horizon, top) for name, top in (("前5名", 5), ("全部候選", None))}
    series["股票池全部"] = calendar(pool, horizon, None)
    out = {k: curve_stats(*v) for k, v in series.items()}
    d = series["前5名"][0]
    bm = np.array([bret[bpos[x]] for x in d])
    out["加權指數"] = curve_stats(d, bm)
    diff = series["前5名"][1] - series["全部候選"][1]
    m, t = nw(diff, 10)
    out["前5名減全部候選"] = {"ann": m * 245, "t": t, "ci_ann": [x * 245 for x in block_ci(diff, 2 * horizon)]}
    diff = series["前5名"][1] - bm
    m, t = nw(diff, 10)
    out["前5名減指數"] = {"ann": m * 245, "t": t, "ci_ann": [x * 245 for x in block_ci(diff, 2 * horizon)]}
    R[f"calendar_{horizon}"] = out
    print("組合", horizon, flush=True)

# ───── 四、CSV ─────
with (a.OUT / "trades_portfolio_100k_10d.csv").open(encoding="utf-8-sig") as fh:
    T = list(csv.DictReader(fh))
for t in T:
    for k in ("rank", "shares", "days"):
        t[k] = int(t[k])
    for k in ("cost", "pnl", "ret"):
        t[k] = float(t[k])
total = sum(t["pnl"] for t in T)
C = {"n": len(T), "total_pnl": total}
C["by_rank"] = {}
for k in range(1, 6):
    g = [t for t in T if t["rank"] == k]
    C["by_rank"][k] = {"n": len(g), "mean": float(np.mean([t["ret"] for t in g])), "median": float(np.median([t["ret"] for t in g])),
                       "se": float(np.std([t["ret"] for t in g], ddof=1) / math.sqrt(len(g))),
                       "pnl": sum(t["pnl"] for t in g), "money_weighted": sum(t["pnl"] for t in g) / sum(t["cost"] for t in g)}
srt = sorted(T, key=lambda t: -t["pnl"])
C["drop"] = {f"最賺 {n} 筆": {"removed": sum(t["pnl"] for t in srt[:n]), "left": total - sum(t["pnl"] for t in srt[:n])} for n in (1, 5, 10)}
C["drop"].update({f"最賠 {n} 筆": {"removed": sum(t["pnl"] for t in srt[-n:]), "left": total - sum(t["pnl"] for t in srt[-n:])} for n in (5, 10)})
C["drop"]["最賺與最賠各 10 筆"] = {"left": sum(t["pnl"] for t in srt[10:-10])}
C["top5_trades"] = [{"sid": t["sid"], "name": t["name"], "entry": t["entry_date"], "ret": t["ret"], "pnl": t["pnl"]} for t in srt[:5]]
cost = np.array([t["cost"] for t in T])
ret = np.array([t["ret"] for t in T])
C["size_return_corr"] = float(np.corrcoef(cost, ret)[0, 1])
C["size_return_rank_corr"] = float(np.corrcoef(ranks(cost), ranks(ret))[0, 1])
C["size_quintile"] = [{"cost": float(cost[p].mean()), "ret": float(ret[p].mean())} for p in np.array_split(np.argsort(cost), 5)]
ind_pnl = collections.defaultdict(lambda: [0, 0.0])
for t in T:
    g = ind_pnl[industry.get(t["sid"], "未分類")]
    g[0] += 1
    g[1] += t["pnl"]
C["industry_pnl"] = sorted(((k, v[0], v[1]) for k, v in ind_pnl.items()), key=lambda x: -x[1])[:8]
with (a.OUT / "equity_portfolio_100k_10d.csv").open(encoding="utf-8-sig") as fh:
    eq_days = [row["date"] for row in csv.DictReader(fh)]
same = collections.Counter()
for d in eq_days:
    held = [industry.get(t["sid"], "") for t in T if t["entry_date"] <= d < t["exit_date"]]
    if len(held) >= 3:
        same[max(collections.Counter(held).values())] += 1
C["held_max_same_industry"] = {k: v / sum(same.values()) for k, v in sorted(same.items())}

# 同一天前 5 名彼此的相關性與產業集中
def pair_corr(groups, n=60):
    out = []
    for rows in groups:
        rs = []
        for r in rows:
            h, i = hist[r["sid"]], r["i"]
            if i < n:
                continue
            m = {h["dates"][j]: h["close"][j] / h["close"][j - 1] - 1 for j in range(i - n + 1, i + 1)}
            rs.append(m)
        for x in range(len(rs)):
            for y in range(x + 1, len(rs)):
                common = [d for d in rs[x] if d in rs[y]]
                if len(common) > 30:
                    out.append(np.corrcoef([rs[x][d] for d in common], [rs[y][d] for d in common])[0, 1])
    return float(np.mean(out))


sample = list(range(0, len(live), 5))
C["corr_trailing60"] = {
    "前5名": pair_corr([live[k][1][:5] for k in sample]),
    "候選股亂抽5": pair_corr([[live[k][1][j] for j in rng.permutation(len(live[k][1]))[:5]] for k in sample]),
    "股票池亂抽5": pair_corr([[pool[k][1][j] for j in rng.permutation(len(pool[k][1]))[:5]] for k in sample])}
for horizon in (10,):
    means, single = [], []
    for _d, rows in live:
        v = [fwd(r["sid"], r["i"], horizon) for r in rows[:5]]
        v = [x[1] for x in v if x]
        if len(v) == 5:
            means.append(np.mean(v))
            single += v
    rho = (5 * np.var(means, ddof=1) / np.var(single, ddof=1) - 1) / 4
    C["realized_rho_10d"] = float(rho)
    C["effective_bets"] = float(5 / (1 + 4 * rho))
    all_down = [m for m in means]
    C["basket_10d"] = {"p5": float(np.percentile(all_down, 5)), "p1": float(np.percentile(all_down, 1)), "worst": float(min(all_down))}


def concentration(groups):
    c = collections.Counter()
    for g in groups:
        if len(g) == 5:
            c[max(collections.Counter(industry.get(r["sid"], "") for r in g).values())] += 1
    s = sum(c.values())
    return {"至少2檔同產業": sum(v for k, v in c.items() if k >= 2) / s, "至少3檔同產業": sum(v for k, v in c.items() if k >= 3) / s}


C["same_day_industry"] = {
    "前5名": concentration([rows[:5] for _d, rows in live]),
    "候選股亂抽5": concentration([[rows[j] for j in rng.permutation(len(rows))[:5]] for _d, rows in live])}
R["csv"] = C
(a.OUT / "questions.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
print("完成", flush=True)
