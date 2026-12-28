"""主動式 ETF 加碼測試（照 prereg.md）。

用法：python research/2026-12-etf/test.py <持股資料夾 etf-backfill> <快取資料夾> check|run
check：抓股價、資料完整性、加碼判斷的例子，加上用「假的報酬」確認統計程式；不看真的報酬。
run：算真的結果，寫 result.json。
"""
from __future__ import annotations

import bisect
import collections
import datetime as dt
import hashlib
import json
import math
import pickle
import statistics
import sys
from pathlib import Path

import numpy as np

HOLDINGS, CACHE = (Path(a).resolve() for a in sys.argv[1:3])
MODE = sys.argv[3]
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from alphascope import daily                                    # noqa: E402
from alphascope.analysis import replay, screener                # noqa: E402
from alphascope.analysis.tracking import ROUND_TRIP_COST        # noqa: E402
from alphascope.data import net, revenue, sources               # noqa: E402

START, END, SPLIT_DAY = "2023-06-01", "2026-12-24", "2026-03-01"
BACK, WARMUP, CHANGE, WEIGHT = 5, 20, 0.10, 0.2
SPLIT_WAIT = 65
HORIZONS = (20, 5, 10, 60)
MIN_GROUP, LAG, PERMS = 3, 40, 500


# ── 資料 ──
def yahoo(sym):
    r = sources.yahoo_chart(sym, range_=None, start=dt.date.fromisoformat(START))
    rows = [x for x in r["rows"] if x[0] <= END and x[4] > 0 and x[1] > 0]
    if len(rows) < 30 or rows[-1][0] < "2026-11-01":          # 換過上市櫃的，舊代號只剩舊資料
        raise net.NetError(f"{sym} 沒有近期資料")
    d, *cols = zip(*rows)
    return {"dates": list(d), **{k: np.array(x, float) for k, x in zip(("open", "high", "low", "close", "volume"), cols)},
            "splits": r["splits"], "dividends": [x for x in r["dividends"] if x[0] <= END]}


def load_funds():
    return {p.stem: {k: {r[0]: r for r in h["rows"]} for k, h in json.loads(p.read_text(encoding="utf-8"))["days"].items()}
            for p in sorted(HOLDINGS.glob("*.json"))}


def clean(h, days):
    """拿掉沒開市或沒成交的假資料列（Yahoo 會補，例如 2026-10-23、0050 分割停牌期間）。"""
    ok = np.array([d in days for d in h["dates"]]) & (h["volume"] > 0)
    return {**h, "dates": [d for d, k in zip(h["dates"], ok) if k],
            **{k: h[k][ok] for k in ("open", "high", "low", "close", "volume")}}


def load_market(ids):
    """({代號: 日 K}, 0050 日 K, 交易日曆)。交易日曆用台積電，不能用 0050（分割停牌 5 天）。"""
    path = CACHE / "calendar.json"
    if not path.exists():
        rows = sources.finmind("TaiwanStockPrice", data_id="2330", start_date=START)
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(sorted({r["date"] for r in rows if r["date"] <= END and r["Trading_Volume"] > 0})), encoding="utf-8")
    calendar = json.loads(path.read_text(encoding="utf-8"))
    hist, bench = load_prices(ids)
    days = set(calendar)
    return {s: clean(h, days) for s, h in hist.items()}, clean(bench, days), calendar


def load_prices(ids):
    path = CACHE / "prices.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    hist = daily.fetch_histories({s: s + ".TW" for s in ids}, fetch=yahoo)
    hist.update(daily.fetch_histories({s: s + ".TWO" for s in ids if s not in hist}, fetch=yahoo))
    data = hist, yahoo("0050.TW")
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pickle.dumps(data))
    return data


# ── 加碼 / 減碼 ──
def fund_moves(old, new):
    """兩天持股 -> {代號: +1 加碼 / -1 減碼 / 0}，以及 {新買進的代號}。"""
    both = [new[s][2] / old[s][2] for s in new if s in old and old[s][2] > 0 and new[s][2] > 0]
    if not both:
        return {}, set()
    m = statistics.median(both)
    out, fresh = {}, set()
    for s in old.keys() | new.keys():
        s0, s1 = m * old[s][2] if s in old else 0.0, new[s][2] if s in new else 0.0
        move = 0
        if s1 > 0 and s1 >= s0 * (1 + CHANGE) and new[s][3] * (1 - s0 / s1) >= WEIGHT:
            move = 1
            if s0 == 0:
                fresh.add(s)
        elif s0 > 0 and s1 <= s0 * (1 - CHANGE) and old[s][3] * (1 - s1 / s0) >= WEIGHT:
            move = -1
        out[s] = move
    return out, fresh


def build_rows(funds, hist, calendar):
    """每個（持股日, 股票）一列：各 ETF 的動作。"""
    moves = {}
    for code, days in funds.items():
        ready = set(sorted(days)[WARMUP:])
        moves[code] = {t: fund_moves(days[p], days[t]) for p, t in zip(calendar, calendar[BACK:]) if t in ready and p in ready}
    index = {s: {d: i for i, d in enumerate(h["dates"])} for s, h in hist.items()}
    rows, dropped = [], collections.Counter()
    for t in calendar[BACK:]:
        by_stock = collections.defaultdict(dict)
        fresh = collections.Counter()
        for code, m in moves.items():
            if t in m:
                for s, x in m[t][0].items():
                    by_stock[s][code] = x
                fresh.update(m[t][1])
        since = str(dt.date.fromisoformat(t) - dt.timedelta(days=SPLIT_WAIT))
        for s, acts in sorted(by_stock.items()):
            i = index.get(s, {}).get(t)
            if i is None or i < 20:
                dropped["沒有股價"] += 1
                continue
            h = hist[s]
            if any(since <= d <= t for d, _ in h["splits"]):
                dropped["剛配股或分割"] += 1
                continue
            w = slice(max(0, i + 1 - replay.WINDOW), i + 1)
            if screener.value20(h["close"][w], h["volume"][w]) < screener.MIN_VALUE20:
                dropped["成交值太小"] += 1
                continue
            rows.append({"day": t, "sid": s, "i": i, "acts": acts, "fresh": fresh[s], "mom": h["close"][i] / h["close"][i - 20] - 1})
    return rows, dict(dropped), {c: len(m) for c, m in moves.items()}


def net_adds(rows, skip=None):
    return np.array([sum(x for c, x in r["acts"].items() if c != skip) for r in rows])


# ── 報酬 ──
def paid(h, buy, sell):
    return sum(a for d, a in h["dividends"] if buy < d <= sell)


def trade(h, i, n, delay=1):
    """(扣成本報酬含現金股利, 進場日, 出場日) 或剔除原因。"""
    c, o, d, b, j = h["close"], h["open"], h["dates"], i + delay, i + n
    if j >= len(c):
        return "還沒到期"
    if o[b] >= c[b - 1] * 1.095 and h["low"][b] >= o[b] * 0.999:
        return "鎖漲停買不到"
    seg = c[i:j + 1]
    if np.any(np.abs(np.diff(seg) / seg[:-1]) > 0.11):
        return "跳動超過 11%"
    return float((c[j] + paid(h, d[b], d[j])) / o[b] - 1 - ROUND_TRIP_COST), d[b], d[j]


def bench_return(b, buy, sell):
    i, j = bisect.bisect_left(b["dates"], buy), bisect.bisect_right(b["dates"], sell) - 1
    return float((b["close"][j] + paid(b, b["dates"][i], b["dates"][j])) / b["open"][i] - 1)


# ── 統計 ──
def nw(x, lag=LAG):
    x = np.asarray(x, float)
    n = len(x)
    if n < 60:
        return None
    m = x.mean()
    e = x - m
    var = e @ e / n
    for k in range(1, min(lag, n - 1) + 1):
        var += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    return float(m), float(m / math.sqrt(max(var, 1e-18) / n))


def daily_diff(day, flag, value, n_days, low=MIN_GROUP):
    n1, n0 = np.bincount(day[flag], minlength=n_days), np.bincount(day[~flag], minlength=n_days)
    ok = (n1 >= low) & (n0 >= low)
    s1, s0 = np.bincount(day[flag], value[flag], n_days), np.bincount(day[~flag], value[~flag], n_days)
    return ok, s1[ok] / n1[ok], s0[ok] / n0[ok]


def matched_diff(day, flag, value, mom, n_days):
    """同一天依過去 20 天漲幅分三等份，每份裡加碼 − 其餘，再平均。份內任一組沒有股票就不算那份。"""
    third = np.zeros(len(day), int)
    for d in range(n_days):
        k = np.flatnonzero(day == d)
        third[k[np.argsort(mom[k], kind="stable")]] = np.arange(len(k)) * 3 // max(len(k), 1)
    ok, a, b = daily_diff(day * 3 + third, flag, value, n_days * 3, low=1)
    full = np.full(n_days * 3, np.nan)
    full[ok] = a - b
    full = full.reshape(n_days, 3)
    valid = daily_diff(day, flag, value, n_days)[0] & ~np.isnan(full).all(1)
    return np.nanmean(full[valid], axis=1)


def placebo(rows, day, flag, value, real_t, rng, perms=PERMS):
    """整條加碼紀錄換給別檔（列入天數相近的三分之一裡互換）。回傳 (p, 假 t 平均, 假 t 標準差)。"""
    names, sid = np.unique([r["sid"] for r in rows], return_inverse=True)
    n_days = day.max() + 1
    table = np.zeros((len(names), n_days), bool)
    table[sid[flag], day[flag]] = True
    groups = np.array_split(np.argsort(np.bincount(sid), kind="stable"), 3)
    ts = []
    for _ in range(perms):
        swap = np.arange(len(names))
        for g in groups:
            swap[g] = rng.permutation(g)
        _, a, b = daily_diff(day, table[swap[sid], day], value, n_days)
        t = nw(a - b)
        if t:
            ts.append(t[1])
    return float((1 + np.sum(np.array(ts) >= real_t)) / (len(ts) + 1)), float(np.mean(ts)), float(np.std(ts))


def side(v, x):
    return {"n": len(v), "mean": float(v.mean()), "median": float(np.median(v)), "win": float((v > 0).mean()),
            "avg_win": float(v[v > 0].mean()), "avg_loss": float(v[v <= 0].mean()),
            "beat0050": float((x > 0).mean()), "vs0050": float(x.mean())}


def compare(names, day, flag, value, market):
    ok, a, b = daily_diff(day, flag, value, len(names))
    if ok.sum() < 60:
        return {"days": int(ok.sum()), "note": "天數太少"}
    _, xa, xb = daily_diff(day, flag, value - market, len(names))
    _, wa, wb = daily_diff(day, flag, (value > 0).astype(float), len(names))
    used, d = names[ok], a - b
    late = used >= SPLIT_DAY
    return {"days": int(ok.sum()), "diff": nw(d), "vs0050": nw(xa), "other_vs0050": nw(xb), "win_diff": nw(wa - wb),
            "early": float(d[~late].mean()) if (~late).any() else None, "late": float(d[late].mean()) if late.any() else None,
            "add": side(value[flag], (value - market)[flag]), "other": side(value[~flag], (value - market)[~flag])}


def self_test(rows, flag, day):
    """假報酬：市場共同波動＋每檔自己的連續走勢，跟加碼無關；再種 2% 的效果看抓不抓得到。"""
    rng = np.random.default_rng(7)
    n_days = day.max() + 1
    names, sid = np.unique([r["sid"] for r in rows], return_inverse=True)

    def fake():
        shock = rng.normal(0, 0.025, (n_days + 19, len(names))) + rng.normal(0, 0.012, (n_days + 19, 1))
        c = np.vstack([np.zeros(len(names)), np.cumsum(shock, 0)])
        return (c[20:] - c[:-20])[day, sid]

    null = [nw(np.subtract(*daily_diff(day, flag, fake(), n_days)[1:]))[1] for _ in range(300)]
    v = fake() + 0.02 * flag
    m, t = nw(np.subtract(*daily_diff(day, flag, v, n_days)[1:]))
    return {"null_t_mean": float(np.mean(null)), "null_t_sd": float(np.std(null)), "null_t_over_2": float(np.mean(np.array(null) >= 2)),
            "planted_2%": {"diff": m, "t": t, "placebo": placebo(rows, day, flag, v, t, rng, 200)}}


def evaluate(rows, hist, bench, n, delay=1):
    keep, value, market, skipped = [], [], [], collections.Counter()
    for k, r in enumerate(rows):
        t = trade(hist[r["sid"]], r["i"], n, delay)
        if isinstance(t, str):
            skipped[t] += 1
            continue
        keep.append(k)
        value.append(t[0])
        market.append(bench_return(bench, t[1], t[2]))
    names, day = np.unique([rows[k]["day"] for k in keep], return_inverse=True)
    return np.array(keep), names, day, np.array(value), np.array(market), dict(skipped)


def app_kinds(rows, hist):
    """這一列符不符合 App 三種型態（含營收條件）。"""
    monthly = revenue.series(dt.date(2025, 1, 1), dt.date(2026, 12, 24), progress=lambda m: None,
                             cache=ROOT / "tools" / ".cache" / "revenue")
    yoy = revenue.as_of(monthly)
    out = []
    for r in rows:
        h, i = hist[r["sid"]], r["i"]
        w = slice(max(0, i + 1 - replay.WINDOW), i + 1)
        f = screener.features(h["close"][w], h["volume"][w])
        out.append(f is not None and any(screener.allowed(k, yoy(r["sid"], r["day"])) for k in screener.match(f)))
    return np.array(out)


def main():
    funds = load_funds()
    ids = sorted({s for days in funds.values() for h in days.values() for s in h})
    hist, bench, calendar = load_market(ids)
    rows, dropped, fund_days = build_rows(funds, hist, calendar)
    net_all = net_adds(rows)
    names, day = np.unique([r["day"] for r in rows], return_inverse=True)
    flag = net_all > 0
    n1 = np.bincount(day[flag], minlength=len(names))
    R = {"data": {"funds": len(funds), "stocks": len(ids), "missing_prices": sorted(set(ids) - set(hist)), "rows": len(rows),
                  "dropped": dropped, "fund_days": fund_days, "days": len(names), "first": names[0], "last": names[-1],
                  "days_with_3_adds": int((n1 >= MIN_GROUP).sum()), "adds_per_day_median": float(np.median(n1)),
                  "pool_per_day_median": float(np.median(np.bincount(day))), "add_share": float(flag.mean()),
                  "reduce_share": float((net_all < 0).mean())}}
    if MODE == "check":
        R["self_test"] = self_test(rows, flag, day)
        print(json.dumps(R, ensure_ascii=False, indent=1))
        return
    for n in HORIZONS:
        keep, nm, d, v, mk, skipped = evaluate(rows, hist, bench, n)
        f = flag[keep]
        R[str(n)] = {**compare(nm, d, f, v, mk), "skipped": skipped, "first": nm[0], "last": nm[-1]}
        if n != 20:
            continue
        x = R["20"]
        sub = [rows[k] for k in keep]
        mom = np.array([r["mom"] for r in sub])
        x["placebo"] = placebo(sub, d, f, v, x["diff"][1], np.random.default_rng(20261228))
        x["matched"] = nw(matched_diff(d, f, v, mom, len(nm)))
        x["mom_add"], x["mom_other"] = float(mom[f].mean()), float(mom[~f].mean())
        x["without"] = {}
        for c in funds:                                         # 只有這檔 ETF 持有的股票也一起拿掉
            left = np.array([any(k != c for k in r["acts"]) for r in sub])
            x["without"][c] = float(np.subtract(*daily_diff(d[left], (net_adds(sub, c) > 0)[left], v[left], len(nm))[1:]).mean())
        net20, fresh = net_all[keep], np.array([r["fresh"] for r in sub]) > 0
        only = net20 != 0
        x["add_vs_reduce"] = compare(nm, d[only], f[only], v[only], mk[only])
        x["fresh"] = compare(nm, d, f & fresh, v, mk)
        x["two_funds"] = compare(nm, d, net20 >= 2, v, mk)
        app = app_kinds(sub, hist)
        x["app_kinds"] = compare(nm, d[app], f[app], v[app], mk[app])
        keep2, nm2, d2, v2, mk2, _ = evaluate(rows, hist, bench, 20, delay=2)
        x["one_day_later"] = compare(nm2, d2, flag[keep2], v2, mk2)
    x = R["20"]
    R["verdict"] = {
        "A": x["diff"][0] >= 0.005 and x["diff"][1] >= 2 and x["early"] > 0 and x["late"] > 0 and x["placebo"][0] < 0.05,
        "B": x["matched"][0] > 0 and x["matched"][1] >= 2, "C": x["vs0050"][0] > 0 and x["vs0050"][1] >= 2,
        "D": all(v > 0 for v in x["without"].values())}
    R["hashes"] = {n: hashlib.sha256((HERE / n).read_bytes()).hexdigest()[:16] for n in ("prereg.md", "test.py")}
    (HERE / "result.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(R, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
