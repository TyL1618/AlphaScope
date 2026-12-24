"""AlphaScope 獨立審查用腳本（不屬於程式本體、不改任何規則）。

用法：python audit.py <AlphaScope 專案資料夾> <輸出資料夾> <暫存資料夾>
只讀 tools/.cache 裡已下載的資料（股價截至 2026-12-22）與 FinMind 股票名稱清單。

重要：投資組合模擬的「資金分配、持股檔數、持有天數、停利停損」是本腳本為了回答審查問題而假設的，
AlphaScope 本身沒有這些交易規則。
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import pickle
import sys
from pathlib import Path

ROOT, OUT, TMP = (Path(a).resolve() for a in sys.argv[1:4])
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import numpy as np                                                            # noqa: E402

import experiment_rank as er                                                  # noqa: E402
import experiment_rules as ex                                                 # noqa: E402
import fetch_factors as ff                                                    # noqa: E402
from alphascope.analysis import replay, screener                              # noqa: E402
from alphascope.backtest import metrics                                       # noqa: E402
from alphascope.backtest.costs import CostModel                               # noqa: E402
from alphascope.data import revenue, sources                                  # noqa: E402

FACTORS = ("vol", "value", "yoy", "eps_ratio")
LIST_NAMES = {"trend": "趨勢偏強", "pullback": "多頭中回檔", "breakout": "放量創新高"}
R: dict = {}


# ───────────────────────── 資料 ─────────────────────────
def build_days(data: dict, eps_at, margin_at, industry) -> list[tuple[str, list[dict]]]:
    """每個交易日、股票池裡每檔的特徵（只用到當天為止的資料）。"""
    hist, periods = data["hist"], data["periods"]
    yoy = revenue.as_of(data["revenue"])
    days = [d for d in data["bench"]["dates"] if d > periods[0][0]]
    starts = [p[0] for p in periods]
    index_of = {s: {d: i for i, d in enumerate(h["dates"])} for s, h in hist.items()}
    out = []
    for day in days:
        k = int(np.searchsorted(starts, day, side="left")) - 1
        rows = []
        for order, sid in enumerate(periods[k][1]):
            i = index_of.get(sid, {}).get(day)
            if i is None:
                continue
            h = hist[sid]
            s = slice(max(0, i + 1 - replay.WINDOW), i + 1)
            f = screener.features(h["close"][s], h["volume"][s])
            if f is None:
                continue
            eps, up = eps_at(sid, day)
            rows.append({"sid": sid, "i": i, "f": f, "order": order, "yoy": yoy(sid, day),
                         "vol": f["vol_ann"], "value": screener.value20(h["close"][s], h["volume"][s]),
                         "eps": eps, "eps_up": up, "eps_ratio": None if up is None else up / f["close"],
                         "price": f["close"], "r3m": f["r3m"], "margin": margin_at(sid, day),
                         "r6m": float(h["close"][i] / h["close"][i - 120] - 1) if i >= 120 else er.LOW,
                         "industry": industry.get(sid, "")})
        strength: dict = {}
        for r in rows:
            strength.setdefault(r["industry"], []).append(r["r3m"])
        market = float(np.mean([r["r3m"] for r in rows])) if rows else 0.0
        for r in rows:
            peers = strength[r["industry"]]
            r["sector"] = float(np.mean(peers)) if len(peers) >= 3 else market
        out.append((day, rows))
    return out


def composite(rows: list[dict], names=FACTORS) -> dict[str, float]:
    sign = {"vol": -1, "value": 1, "yoy": 1, "eps_ratio": 1}
    total = {r["sid"]: 0.0 for r in rows}
    if len(rows) == 1:
        return {rows[0]["sid"]: 1.0}
    for name in names:
        values = np.array([-np.inf if r[name] is None else sign[name] * r[name] for r in rows], float)
        for r, v in zip(rows, values):
            total[r["sid"]] += float(np.sum(values < v)) / max(1, len(rows) - 1) / len(names)
    return total


def select(days, match=screener.match, names=FACTORS, value_filter=True, size=150, keys=None):
    """[(day, 依排名排好的候選列)]。預設值＝程式上線的規則（處置股 / 全額交割沒有歷史資料，無法套）。"""
    out = []
    for day, rows in days:
        cand = []
        for r in rows:
            if r["order"] >= size or (value_filter and r["value"] < screener.MIN_VALUE20):
                continue
            kinds = [k for k in match(r["f"]) if screener.allowed(k, r["yoy"]) and (keys is None or k in keys)]
            if kinds:
                cand.append({**r, "kinds": kinds})
        if cand:
            score = composite(cand, names) if names else {c["sid"]: 0.0 for c in cand}
            cand.sort(key=lambda c: -score[c["sid"]])
            for n, c in enumerate(cand):
                c["rank"], c["score"] = n + 1, score[c["sid"]]
        out.append((day, cand))
    return out


# ───────────────────────── 訊號層級回測（跟專案 replay.trade 同一套） ─────────────────────────
def signal_trades(sel, data, horizon=20, top=5) -> list[dict]:
    """每天前 top 名（top=None 全部）；同一檔 REPEAT_GAP 天內不重複。"""
    seen, out = {}, []
    for n, (day, rows) in enumerate(sel):
        for r in rows[:top]:
            sid = r["sid"]
            if sid not in seen or n - seen[sid] > replay.REPEAT_GAP:
                h, i = data["hist"][sid], r["i"]
                t = replay.trade(h, i, horizon) if i + 1 < len(h["dates"]) else None
                if t is not None:
                    idx = replay._index_return(data["bench"], h["dates"][i + 1], t[1])
                    out.append({"signal_date": day, "sid": sid, "i": i, "rank": r["rank"], "score": r["score"],
                                "kinds": r["kinds"], "entry_date": h["dates"][i + 1], "entry": float(h["open"][i + 1]),
                                "exit_date": t[1], "exit": float(h["close"][i + horizon]), "ret": t[0],
                                "bench": idx, "excess": None if idx is None else t[0] - idx})
            seen[sid] = n
    return out


def tstats(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0}
    r = np.array([t["ret"] for t in trades], float)
    x = np.array([t["excess"] for t in trades if t.get("excess") is not None], float)
    win, loss = r[r > 0], r[r <= 0]
    streak = best = 0
    for t in sorted(trades, key=lambda t: (t.get("exit_date"), t.get("entry_date"))):
        streak = streak + 1 if t["ret"] <= 0 else 0
        best = max(best, streak)
    return {"n": len(r), "win": float((r > 0).mean()), "mean": float(r.mean()), "median": float(np.median(r)),
            "avg_win": float(win.mean()) if len(win) else 0.0, "avg_loss": float(loss.mean()) if len(loss) else 0.0,
            "pf": float(win.sum() / -loss.sum()) if loss.sum() < 0 else None,
            "p10": float(np.percentile(r, 10)), "worst": float(r.min()), "best": float(r.max()),
            "excess_median": float(np.median(x)) if len(x) else None,
            "excess_mean": float(x.mean()) if len(x) else None, "loss_streak": best}


def by_year(trades):
    out = {}
    for t in trades:
        out.setdefault(max(t["signal_date"][:4], "2023"), []).append(t)
    return {y: tstats(v) for y, v in sorted(out.items())}


# ───────────────────────── 投資組合模擬（假設規則） ─────────────────────────
def simulate(sel, data, hold=10, max_pos=5, tp=None, sl=None, capital=100_000, pick_top=5,
             costs: CostModel | None = None, start=0, rng=None) -> dict:
    """收盤後選股 → 隔天開盤買（零股）→ 持有 hold 天收盤賣，或停利 / 停損（買進隔天起生效，同一天都碰到先算停損）。

    漲停鎖死買不到、跌停鎖死賣不掉（順延）都有處理。rng 有給＝在候選裡亂數挑（隨機對照）。
    """
    costs = costs or CostModel()
    hist = data["hist"]
    days = [d for d, _ in sel][start:]
    picks = dict(sel)
    idx = data["_index"]
    cash, positions, trades, equity, invested, held_n = float(capital), {}, [], [], [], []
    pending: list = []
    fees = 0.0
    last_equity = float(capital)

    def close_pos(sid, price, day, reason):
        nonlocal cash, fees
        p = positions.pop(sid)
        sp = costs.sell_price(price)
        amt = p["shares"] * sp
        fee, tax = costs.fee(amt, p["shares"]), costs.tax(amt, "stock")
        proceeds = amt - fee - tax
        cash += proceeds
        fees += fee + tax
        trades.append({**p, "exit_date": day, "exit": sp, "reason": reason, "pnl": proceeds - p["cost"],
                       "ret": proceeds / p["cost"] - 1})

    for day in days:
        # 開盤：買進昨天選的
        for r in pending:
            sid = r["sid"]
            j = idx[sid].get(day)
            if len(positions) >= max_pos:
                break
            if sid in positions or j is None or j == 0:
                continue
            h = hist[sid]
            prev, o = h["close"][j - 1], h["open"][j]
            if not o > 0 or h["low"][j] >= prev * 1.095:                      # 漲停鎖死
                continue
            budget = min(cash, last_equity / max_pos)
            k = costs.max_shares(budget, o)
            if k <= 0:
                continue
            bp = costs.buy_price(o)
            amt = k * bp
            fee = costs.fee(amt, k)
            cash -= amt + fee
            fees += fee
            positions[sid] = {"sid": sid, "signal_date": r["_day"], "rank": r["rank"], "score": r["score"],
                              "kinds": r["kinds"], "entry_date": day, "entry": bp, "raw_entry": float(o),
                              "shares": k, "cost": amt + fee, "days": 0, "mark": float(o)}
        # 盤中 / 收盤：出場
        for sid in list(positions):
            p, j = positions[sid], idx[sid].get(day)
            if j is None:
                continue
            h = hist[sid]
            o, hi, lo, c, prev = (float(h["open"][j]), float(h["high"][j]), float(h["low"][j]),
                                  float(h["close"][j]), float(h["close"][j - 1]))
            p["days"] += 1
            p["mark"] = c
            if hi <= prev * 0.905:                                            # 跌停鎖死
                continue
            if p["days"] > 1:
                stop = p["raw_entry"] * (1 + sl) if sl else None
                take = p["raw_entry"] * (1 + tp) if tp else None
                if stop and o <= stop:
                    close_pos(sid, o, day, "停損(跳空)")
                    continue
                if stop and lo <= stop:
                    close_pos(sid, stop, day, "停損")
                    continue
                if take and o >= take:
                    close_pos(sid, o, day, "停利(跳空)")
                    continue
                if take and hi >= take:
                    close_pos(sid, take, day, "停利")
                    continue
            if p["days"] >= hold:
                close_pos(sid, c, day, "到期")
        value = sum(p["shares"] * p["mark"] for p in positions.values())
        last_equity = cash + value
        equity.append(last_equity)
        invested.append(value / last_equity if last_equity else 0.0)
        held_n.append(len(positions))
        # 收盤後選股
        cand = picks[day]
        if rng is not None and cand:
            cand = [cand[k] for k in rng.permutation(len(cand))]
        pending = [{**r, "_day": day} for r in (cand if pick_top is None else cand[:pick_top])]
    return {"dates": days, "equity": np.array(equity), "trades": trades, "open": list(positions.values()),
            "util": float(np.mean(invested)), "max_held": max(held_n), "avg_held": float(np.mean(held_n)),
            "fees": fees}


def perf(sim: dict, capital=100_000) -> dict:
    e = np.concatenate([[capital], sim["equity"]])
    d = [sim["dates"][0]] + sim["dates"]
    s = metrics.summarize(d, e)
    r = e[1:] / e[:-1] - 1
    down = np.sqrt(np.mean(np.minimum(r - metrics.RISK_FREE / 252, 0.0) ** 2)) * math.sqrt(252)
    t = sim["trades"]
    out = {k: s[k] for k in ("total_return", "cagr", "vol", "sharpe", "mdd", "mdd_peak", "mdd_trough", "mdd_recover", "calmar")}
    out["sortino"] = float((s["cagr"] - metrics.RISK_FREE) / down) if down > 0 else None
    out["end_value"] = float(e[-1])
    out["yearly"] = s["yearly"]
    st = tstats(t)
    out.update({k: st.get(k) for k in ("n", "win", "avg_win", "avg_loss", "pf", "loss_streak", "worst", "best")})
    out["expectancy"] = st.get("mean")
    out["expectancy_twd"] = float(np.mean([x["pnl"] for x in t])) if t else None
    out["avg_hold"] = float(np.mean([x["days"] for x in t])) if t else None
    out["util"], out["max_held"], out["avg_held"], out["fees_twd"] = sim["util"], sim["max_held"], sim["avg_held"], sim["fees"]
    out["open_positions"] = len(sim["open"])
    return out


def bench_perf(data, days) -> dict:
    b = data["bench"]
    pos = {d: i for i, d in enumerate(b["dates"])}
    c = np.array([b["close"][pos[d]] for d in days], float)
    e = np.concatenate([[b["open"][pos[days[0]]]], c])
    s = metrics.summarize([days[0]] + days, e)
    r = e[1:] / e[:-1] - 1
    down = np.sqrt(np.mean(np.minimum(r - metrics.RISK_FREE / 252, 0.0) ** 2)) * math.sqrt(252)
    out = {k: s[k] for k in ("total_return", "cagr", "vol", "sharpe", "mdd", "mdd_peak", "mdd_trough", "mdd_recover", "calmar")}
    out["sortino"] = float((s["cagr"] - metrics.RISK_FREE) / down)
    out["yearly"] = s["yearly"]
    return out


def regimes(data, days) -> dict[str, tuple[str, str]]:
    b = data["bench"]
    c = np.array(b["close"], float)
    ma = np.full(len(c), np.nan)
    ma[199:] = np.convolve(c, np.ones(200) / 200, "valid")
    ret = np.concatenate([[0.0], c[1:] / c[:-1] - 1])
    vol = np.array([np.std(ret[max(0, i - 19):i + 1], ddof=1) * math.sqrt(252) if i >= 20 else np.nan for i in range(len(c))])
    pos = {d: i for i, d in enumerate(b["dates"])}
    med = float(np.nanmedian([vol[pos[d]] for d in days]))
    R["vol_median"] = med
    out = {}
    for d in days:
        i = pos[d]
        if i < 219 or np.isnan(ma[i - 20]):
            trend = "年線資料不足"
        elif c[i] > ma[i] and ma[i] > ma[i - 20]:
            trend = "多頭"
        elif c[i] < ma[i] and ma[i] < ma[i - 20]:
            trend = "空頭"
        else:
            trend = "盤整/轉折"
        out[d] = (trend, "高波動" if vol[i] > med else "低波動")
    return out


def regime_table(sim, data, reg) -> dict:
    e = np.concatenate([[100_000], sim["equity"]])
    daily = e[1:] / e[:-1] - 1
    b = data["bench"]
    pos = {d: i for i, d in enumerate(b["dates"])}
    out = {}
    for label, k in (("多頭", 0), ("空頭", 0), ("盤整/轉折", 0), ("年線資料不足", 0), ("高波動", 1), ("低波動", 1)):
        mask = np.array([reg[d][k] == label for d in sim["dates"]])
        if not mask.any():
            out[label] = {"days": 0}
            continue
        curve = np.cumprod(1 + daily[mask])
        bret = np.array([b["close"][pos[d]] / b["close"][pos[d] - 1] - 1 for d in sim["dates"]])[mask]
        t = [x for x in sim["trades"] if reg.get(x["signal_date"], ("", ""))[k] == label]
        st = tstats(t)
        out[label] = {"days": int(mask.sum()), "n": st["n"], "win": st.get("win"), "mean": st.get("mean"),
                      "ret": float(curve[-1] - 1), "bench_ret": float(np.prod(1 + bret) - 1),
                      "mdd": float(metrics.max_drawdown(np.concatenate([[1.0], curve]))[0])}
    return out


def month_bootstrap(trades_a, trades_b, key="excess", stat=np.median, n=3000, seed=7):
    """以「訊號月份」為單位重抽（同月的交易彼此高度相關），回傳 a-b 差的 95% 區間。"""
    months = sorted({t["signal_date"][:7] for t in trades_a} | {t["signal_date"][:7] for t in trades_b})

    def group(ts):
        g = {m: [] for m in months}
        for t in ts:
            if t[key] is not None:
                g[t["signal_date"][:7]].append(t[key])
        return g

    ga, gb = group(trades_a), group(trades_b)
    rng = np.random.default_rng(seed)
    va, vd = [], []
    for _ in range(n):
        pick = [months[k] for k in rng.integers(0, len(months), len(months))]
        a = np.array([v for m in pick for v in ga[m]])
        b = np.array([v for m in pick for v in gb[m]])
        va.append(stat(a))
        vd.append(stat(a) - stat(b))
    q = lambda v: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]
    return {"self": q(va), "diff": q(vd), "months": len(months)}


def walk_forward(days, data) -> dict:
    """每一年只用「之前」的資料挑排名因子（單項前 5 名比全部候選的超額中位數好 0.3 點以上），再拿去跑那一年。"""
    base_sel = select(days, names=(), value_filter=False)                     # 全部候選（不排名）
    names = [n for n in er.RANKS]
    ranked = {n: [(d, sorted(rows, key=er.RANKS[n], reverse=True)) for d, rows in base_sel] for n in names}
    every = {n: signal_trades(v, data, top=5) for n, v in ranked.items()}
    base = signal_trades(base_sel, data, top=None)
    out = {}
    for year in ("2024", "2025", "2026"):
        cut = f"{year}-01-01"
        train = lambda ts: [t for t in ts if t["exit_date"] < cut]             # 出場日也要在切點前
        b = tstats(train(base))["excess_median"]
        chosen = [n for n in names if tstats(train(every[n]))["excess_median"] - b >= 0.003]

        def combo(rows):
            key = er.combo_key(rows, tuple(chosen))
            return sorted(rows, key=key, reverse=True)

        sel = [(d, combo(rows) if rows and chosen else rows) for d, rows in base_sel if d.startswith(year)]
        test = signal_trades(sel, data, top=5)
        test_base = [t for t in base if t["signal_date"].startswith(year)]
        a, c = tstats(test), tstats(test_base)
        out[year] = {"chosen": chosen, "train_n": len(train(base)), "n": a["n"], "excess": a["excess_median"],
                     "mean": a["mean"], "win": a["win"], "base_excess": c["excess_median"], "base_mean": c["mean"]}
    return out


def data_quality(data, days_used) -> dict:
    cal = data["bench"]["dates"]
    out = {"stocks": 0, "bars": 0, "gap_days": 0, "zero_volume": 0, "jumps": 0, "ohlc_bad": 0, "nonpositive": 0,
           "ends_early": [], "stocks_with_jumps": 0}
    for sid, h in data["hist"].items():
        o, hi, lo, c, v = (np.array(h[k], float) for k in ("open", "high", "low", "close", "volume"))
        have = set(h["dates"])
        out["stocks"] += 1
        out["bars"] += len(c)
        out["gap_days"] += sum(1 for d in cal if h["dates"][0] <= d <= h["dates"][-1] and d not in have)
        out["zero_volume"] += int((v == 0).sum())
        j = int((np.abs(np.diff(c) / c[:-1]) > 0.11).sum())
        out["jumps"] += j
        out["stocks_with_jumps"] += j > 0
        out["ohlc_bad"] += int(((lo > np.minimum(o, c) + 1e-6) | (hi < np.maximum(o, c) - 1e-6)).sum())
        out["nonpositive"] += int((~(c > 0) | ~(o > 0)).sum())
        if h["dates"][-1] < cal[-1]:
            out["ends_early"].append((sid, h["dates"][-1]))
    return out


def lookahead_test(data, days, eps_table, margin, industry) -> dict:
    cut = "2025-06-30"
    hist = {}
    for sid, h in data["hist"].items():
        n = int(np.searchsorted(h["dates"], cut, side="right"))
        if n:
            hist[sid] = {k: v[:n] for k, v in h.items()}
    n = int(np.searchsorted(data["bench"]["dates"], cut, side="right"))
    cut_data = {"hist": hist, "bench": {k: v[:n] for k, v in data["bench"].items()},
                "periods": [p for p in data["periods"] if p[0] <= cut],
                "revenue": [r for r in data["revenue"] if r[0] <= cut]}
    part = build_days(cut_data, er.eps_growth([r for r in eps_table if r[0] <= cut]),
                      er.margin_change({k: v for k, v in margin.items() if k <= cut}), industry)
    a, b = select(part), select([d for d in days if d[0] <= cut])
    diff = sum(1 for (da, ra), (db, rb) in zip(a, b)
               if da != db or [(r["sid"], r["rank"]) for r in ra] != [(r["sid"], r["rank"]) for r in rb])
    return {"cut": cut, "days_compared": len(a), "days_different": diff + abs(len(a) - len(b))}


def variant_match(vol_ratio=1.5, rsi_lo=45, rsi_hi=75, pull_rsi=45, dd=-0.10):
    def match(f):
        out = {}
        c = f["close"]
        if c > f["ma20"] > f["ma60"] > f["ma120"] and f["r3m"] > 0 and rsi_lo <= f["rsi"] <= rsi_hi and f["from_high60"] > dd:
            out["trend"] = 0.0
        if c > f["ma120"] and f["ma60_up"] and f["rsi"] < pull_rsi and (abs(c / f["ma60"] - 1) <= 0.06 or c < f["ma20"]):
            out["pullback"] = 0.0
        if f["new_high60"] and f["vol_ratio"] >= vol_ratio and f["rsi"] < 85:
            out["breakout"] = 0.0
        return out
    return match


def write_csv(path, rows, cols):
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        w.writerows([[r.get(c, "") for c in cols] for r in rows])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    data = ex.load_data(False)
    data["_index"] = {s: {d: i for i, d in enumerate(h["dates"])} for s, h in data["hist"].items()}
    info = TMP / "names.pkl"
    if info.exists():
        names = pickle.loads(info.read_bytes())
    else:
        names = {s["id"]: s["name"] for s in sources.parse_stock_info(sources.finmind("TaiwanStockInfo"))}
        info.write_bytes(pickle.dumps(names))
    industry = er.industries()
    before = ff.trading_days(data, 25)
    margin = ff.load_margin(before)
    eps_table = ff.load_eps(dt.date(2026, 12, 23))
    cache = TMP / "days.pkl"
    if cache.exists():
        days = pickle.loads(cache.read_bytes())
    else:
        days = build_days(data, er.eps_growth(eps_table), er.margin_change(margin), industry)
        cache.write_bytes(pickle.dumps(days))
    dates = [d for d, _ in days]
    ids = set(s for _, u in data["periods"] for s in u)
    R["meta"] = {"start": dates[0], "end": dates[-1], "days": len(dates), "universe_ids": len(ids),
                 "with_data": len(ids & set(data["hist"])), "missing": sorted(ids - set(data["hist"])),
                 "periods": [p[0] for p in data["periods"]],
                 "avg_candidates": None}
    live = select(days)
    R["meta"]["avg_candidates"] = float(np.mean([len(r) for _, r in live]))
    R["meta"]["days_no_candidate"] = sum(1 for _, r in live if not r)
    print("候選完成", flush=True)

    # 自我核對：專案公布的數字（實驗版：沒有 20 日均量值過濾）要能重現
    official = select(days, value_filter=False)
    R["reproduce"] = {"top5_no_value_filter": tstats(signal_trades(official, data, top=5)),
                      "all_no_value_filter": tstats(signal_trades(official, data, top=None))}
    same = all(abs(composite(rows)[r["sid"]] - screener.composite({x["sid"]: x for x in rows})[r["sid"]]) < 1e-12
               for _, rows in live[::50] for r in rows)
    R["reproduce"]["composite_equals_app"] = bool(same)

    # 訊號層級
    sig = {}
    for h in (5, 10, 15, 20, 60):
        sig[h] = {"top5": tstats(signal_trades(live, data, h, 5)), "all": tstats(signal_trades(live, data, h, None))}
        for k in screener.LISTS:
            sig[h][k] = tstats(signal_trades(select(days, keys=(k,)), data, h, None))
    R["signal"] = sig
    top20 = signal_trades(live, data, 20, 5)
    all20 = signal_trades(live, data, 20, None)
    R["signal_year"] = {"top5": by_year(top20), "all": by_year(all20)}
    R["bootstrap"] = {"excess_median": month_bootstrap(top20, all20),
                      "excess_mean": month_bootstrap(top20, all20, stat=np.mean),
                      "ret_mean": month_bootstrap(top20, all20, key="ret", stat=np.mean)}
    print("訊號回測完成", flush=True)

    # 投資組合
    base = simulate(live, data, hold=10)
    R["portfolio"] = perf(base)
    R["bench"] = bench_perf(data, base["dates"])
    holds = {}
    for h in (5, 10, 15, 20):
        holds[h] = perf(simulate(live, data, hold=h))
    R["by_hold"] = holds
    R["by_positions"] = {n: perf(simulate(live, data, max_pos=n, pick_top=n)) for n in (3, 5, 10)}
    grid = []
    for h in (5, 10, 15):
        for tp in (None, 0.05, 0.10, 0.15, 0.20):
            for sl in (None, -0.05, -0.08, -0.10):
                p = perf(simulate(live, data, hold=h, tp=tp, sl=sl))
                grid.append({"hold": h, "tp": tp, "sl": sl, **{k: p[k] for k in ("n", "win", "cagr", "mdd", "sharpe", "pf", "expectancy")}})
    R["tp_sl_grid"] = grid
    R["offsets"] = [{k: p[k] for k in ("cagr", "mdd", "sharpe", "total_return")}
                    for p in (perf(simulate(live, data, start=s)) for s in range(20))]
    R["costs"] = {
        "免交易成本": perf(simulate(live, data, costs=CostModel(fee_rate=0, tax_stock=0, slippage=0, min_fee=0, odd_min_fee=0))),
        "手續費2.8折+滑價0.05%": perf(simulate(live, data, costs=CostModel(discount=0.28))),
        "基準(不打折+滑價0.05%)": R["portfolio"],
        "滑價0.3%": perf(simulate(live, data, costs=CostModel(slippage=0.003))),
    }
    print("投資組合完成", flush=True)

    # 市況
    reg = regimes(data, dates)
    R["regime"] = regime_table(base, data, reg)
    R["regime_signal"] = {}
    for label, k in (("多頭", 0), ("空頭", 0), ("盤整/轉折", 0), ("高波動", 1), ("低波動", 1)):
        R["regime_signal"][label] = tstats([t for t in top20 if reg[t["signal_date"]][k] == label])

    # 穩健性
    R["universe"] = {}
    for size in (50, 100, 150):
        s = select(days, size=size)
        R["universe"][size] = {"signal20": tstats(signal_trades(s, data, 20, 5)), "port": perf(simulate(s, data))}
    variants = {"原規則": {}, "量比1.2": {"vol_ratio": 1.2}, "量比2.0": {"vol_ratio": 2.0},
                "RSI 40-80": {"rsi_lo": 40, "rsi_hi": 80}, "RSI 50-70": {"rsi_lo": 50, "rsi_hi": 70},
                "回檔RSI<40": {"pull_rsi": 40}, "回檔RSI<50": {"pull_rsi": 50},
                "高點回落<5%": {"dd": -0.05}, "高點回落<15%": {"dd": -0.15}}
    R["entry_variants"] = {}
    for name, kw in variants.items():
        s = select(days, match=variant_match(**kw))
        R["entry_variants"][name] = {"signal20": tstats(signal_trades(s, data, 20, 5)), "port": perf(simulate(s, data))}
    R["factor_variants"] = {}
    for name, fs in [("四項（原版）", FACTORS)] + [(f"拿掉 {f}", tuple(x for x in FACTORS if x != f)) for f in FACTORS] + [(f"只用 {f}", (f,)) for f in FACTORS]:
        s = select(days, names=fs)
        R["factor_variants"][name] = {"signal20": tstats(signal_trades(s, data, 20, 5)), "port": perf(simulate(s, data))}
    R["walk_forward"] = walk_forward(days, data)
    print("穩健性完成", flush=True)

    # Monte Carlo
    rng = np.random.default_rng(2026)
    pool = []
    for d, rows in days:
        pool.append((d, [{**r, "rank": 0, "score": 0.0, "kinds": []} for r in rows if r["value"] >= screener.MIN_VALUE20]))
    mc = {}
    for name, sel in (("股票池亂選", pool), ("候選股亂選", live)):
        res = [perf(simulate(sel, data, pick_top=None, rng=rng)) for _ in range(300)]
        mc[name] = {k: [float(np.percentile([x[k] for x in res], q)) for q in (5, 50, 95)] for k in ("cagr", "mdd", "sharpe")}
        mc[name]["beaten_cagr"] = float(np.mean([x["cagr"] < R["portfolio"]["cagr"] for x in res]))
        mc[name]["beaten_sharpe"] = float(np.mean([x["sharpe"] < R["portfolio"]["sharpe"] for x in res]))
    R["mc_random"] = mc
    # 其他持有天數：起始日敏感度與隨機對照（避免只看一種天數下結論）
    R["by_hold_robust"] = {}
    for h in (5, 10, 15, 20):
        off = [perf(simulate(live, data, hold=h, start=s))["cagr"] for s in range(20)]
        mine = holds[h]["cagr"]
        rnd = [perf(simulate(live, data, hold=h, pick_top=None, rng=rng))["cagr"] for _ in range(200)]
        R["by_hold_robust"][h] = {"offset_cagr": [float(min(off)), float(np.median(off)), float(max(off))],
                                  "random_candidate_cagr": [float(np.percentile(rnd, q)) for q in (5, 50, 95)],
                                  "beats_random": float(np.mean([x < mine for x in rnd]))}
    # 訊號層級：同樣候選裡亂挑 5 檔，排名到底有沒有用
    R["mc_signal"] = {}
    for h in (5, 10, 15, 20):
        meds, means = [], []
        for _ in range(300):
            sh = [(day, [rows[k] for k in rng.permutation(len(rows))]) for day, rows in live]
            st = tstats(signal_trades(sh, data, h, 5))
            meds.append(st["excess_median"])
            means.append(st["mean"])
        R["mc_signal"][h] = {"excess_median": [float(np.percentile(meds, q)) for q in (5, 50, 95)],
                             "mean": [float(np.percentile(means, q)) for q in (5, 50, 95)],
                             "beats_excess": float(np.mean([v < sig[h]["top5"]["excess_median"] for v in meds])),
                             "beats_mean": float(np.mean([v < sig[h]["top5"]["mean"] for v in means]))}
    e = np.concatenate([[100_000], base["equity"]])
    d = e[1:] / e[:-1] - 1
    ends, mdds = [], []
    for _ in range(5000):
        path = np.concatenate([d[s:s + 20] for s in rng.integers(0, len(d) - 20, 13)])[:252]
        curve = np.concatenate([[1.0], np.cumprod(1 + path)])
        ends.append(curve[-1] - 1)
        mdds.append(metrics.max_drawdown(curve)[0])
    R["mc_boot"] = {"ret": {q: float(np.percentile(ends, q)) for q in (5, 25, 50, 75, 95)},
                    "mdd": {q: float(np.percentile(mdds, q)) for q in (5, 50, 95)},
                    "loss_prob": float(np.mean(np.array(ends) < 0))}
    print("Monte Carlo 完成", flush=True)

    # 資料品質與漏洞檢查
    R["quality"] = data_quality(data, dates)
    lock_up = gap_big = 0
    for t in top20:
        h, i = data["hist"][t["sid"]], t["i"]
        lock_up += h["low"][i + 1] >= h["close"][i] * 1.095
        gap_big += h["open"][i + 1] >= h["close"][i] * 1.05
    R["fill"] = {"signals": len(top20), "limit_up_locked": int(lock_up), "gap_up_5pct": int(gap_big)}
    dropped, total, seen = 0, 0, {}
    for n, (_day, rows) in enumerate(live):
        for r in rows[:5]:
            if r["sid"] not in seen or n - seen[r["sid"]] > replay.REPEAT_GAP:
                h, i = data["hist"][r["sid"]], r["i"]
                if i + 20 < len(h["close"]):
                    total += 1
                    dropped += replay.trade(h, i, 20) is None
            seen[r["sid"]] = n
    R["fill"]["dropped_by_jump_filter"] = [int(dropped), int(total)]
    R["lookahead"] = lookahead_test(data, days, eps_table, margin, industry)

    # CSV
    def decorate(t):
        t["name"] = names.get(t["sid"], "")
        t["lists"] = "、".join(LIST_NAMES[k] for k in t["kinds"])
        t["market_trend"], t["market_vol"] = reg.get(t["signal_date"], ("", ""))
        for k in ("entry", "exit", "ret", "bench", "excess", "score", "cost", "pnl"):
            if isinstance(t.get(k), float):
                t[k] = round(t[k], 5)
        return t

    write_csv(OUT / "trades_signal_top5_20d.csv", [decorate(t) for t in top20],
              ["signal_date", "sid", "name", "lists", "rank", "score", "entry_date", "entry", "exit_date", "exit",
               "ret", "bench", "excess", "market_trend", "market_vol"])
    pt = [decorate(t) for t in base["trades"]]
    write_csv(OUT / "trades_portfolio_100k_10d.csv", pt,
              ["signal_date", "sid", "name", "lists", "rank", "score", "entry_date", "entry", "shares", "cost",
               "exit_date", "exit", "reason", "days", "pnl", "ret", "market_trend", "market_vol"])
    write_csv(OUT / "equity_portfolio_100k_10d.csv",
              [{"date": d, "equity": round(float(v), 1)} for d, v in zip(base["dates"], base["equity"])], ["date", "equity"])
    write_csv(OUT / "tp_sl_grid.csv", grid, ["hold", "tp", "sl", "n", "win", "expectancy", "pf", "cagr", "mdd", "sharpe"])
    R["worst10"] = [{k: t[k] for k in ("signal_date", "sid", "name", "entry_date", "exit_date", "ret", "pnl", "market_trend")}
                    for t in sorted(pt, key=lambda t: t["ret"])[:10]]
    R["worst10_signal"] = [{k: t[k] for k in ("signal_date", "sid", "name", "ret", "excess")}
                           for t in sorted(top20, key=lambda t: t["ret"])[:10]]
    conc: dict = {}
    for t in pt:
        conc[t["sid"]] = conc.get(t["sid"], 0) + t["pnl"]
    total_pnl = sum(conc.values())
    top = sorted(conc.items(), key=lambda kv: -kv[1])[:5]
    best = sorted(pt, key=lambda t: -t["pnl"])
    R["concentration"] = {"total_pnl": total_pnl, "top5_stocks": [(s, names.get(s, ""), v) for s, v in top],
                          "best10_trades_pnl": sum(t["pnl"] for t in best[:10]),
                          "best_5pct_trades_pnl": sum(t["pnl"] for t in best[:max(1, len(best) // 20)]),
                          "stocks": len(conc)}
    (OUT / "results.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print("完成", flush=True)


if __name__ == "__main__":
    main()
