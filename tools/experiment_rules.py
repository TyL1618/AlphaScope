"""名單規則實驗：同一段歷史上比較「只看股價的 v1 規則」和「多加一個條件」的版本。只印結果，不改程式裡的任何規則。

用法：python tools/experiment_rules.py          （第一次要下載資料，約 10 分鐘；之後讀 tools/.cache，--refresh 重抓）

過關標準（跑之前就定好，不看結果再改；以持有 20 天為準）：
  1. 分年看（2023～2026，2022 第四季併入 2023），「比大盤」中位數至少 3 年贏原規則，而且最近一年也要贏
  2. 全期平均報酬不比原規則差，且全期「比大盤」中位數至少進步 0.3 個百分點
  3. 每年至少 30 筆
  另外，全期「比大盤」中位數要大於 0，才能說它贏過大盤。
這些條件沒有可調的參數，分年比較就是檢查「換一段時間還成不成立」。
限制：想法是看過原規則成績之後才提的，不算完全沒看過的資料；最後仍要靠上線後的追蹤紀錄確認。
"""
from __future__ import annotations

import datetime as dt
import pickle
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import numpy as np                                                       # noqa: E402

import backtest_picks as bp                                              # noqa: E402
from alphascope import daily                                             # noqa: E402
from alphascope.analysis import replay, screener                         # noqa: E402
from alphascope.data import revenue, sources                             # noqa: E402

CACHE = ROOT / "tools" / ".cache"
HORIZON = "20"
MIN_GAIN = 0.003


def cached(name: str, refresh: bool, build):
    path = CACHE / f"{name}.pkl"
    if path.exists() and not refresh:
        return pickle.loads(path.read_bytes())
    data = build()
    CACHE.mkdir(exist_ok=True)
    path.write_bytes(pickle.dumps(data))
    return data


def fetch_prices() -> dict:
    periods, markets = [], {}
    for q in bp.quarter_starts(dt.date.today()):
        day, rows = bp.snapshot_on_or_after(q)
        uni = daily.pick_universe(rows)
        periods.append((day, [s["id"] for s in uni]))
        markets.update({s["id"]: s["market"] for s in uni})
    print(f"下載 {len(markets)} 檔的五年日 K…", flush=True)
    hist = daily.fetch_histories({s: sources.yahoo_symbol(s, m) for s, m in markets.items()}, fetch=bp.history)
    hist.update(daily.fetch_histories({s: sources.yahoo_symbol(s, "tpex" if m == "twse" else "twse")
                                       for s, m in markets.items() if s not in hist}, fetch=bp.history))
    return {"periods": periods, "hist": hist, "bench": bp.history("^TWII")}


def load_data(refresh: bool) -> dict:
    data = cached("prices", refresh, fetch_prices)
    start = dt.date.fromisoformat(data["periods"][0][0])
    data["revenue"] = revenue.series(dt.date(start.year, start.month - 2, 1), dt.date.today(), progress=print,
                                     cache=CACHE / "revenue")
    return data


def filters(data: dict) -> dict:
    bench = data["bench"]
    close = np.asarray(bench["close"], float)
    ma = np.convolve(close, np.ones(200) / 200, "valid")
    strong = {d: bool(c > a) for d, c, a in zip(bench["dates"][199:], close[199:], ma)}
    yoy = revenue.as_of(data["revenue"])

    def market_ok(_sid, day):
        return strong.get(day, False)

    def revenue_ok(sid, day):
        v = yoy(sid, day)
        return v is not None and v > 0

    return {"原規則": None,
            "大盤在200日線上": market_ok,
            "月營收年增": revenue_ok,
            "兩個都加": lambda s, d: market_ok(s, d) and revenue_ok(s, d)}


def yearly(events: list, data: dict, key: str, horizon: int) -> dict[str, dict]:
    """{年度 / "全期": {n, win, mean, median, excess}}。"""
    buckets: dict[str, tuple[list, list]] = {}
    for k, sid, i, _stop in events:
        if k != key:
            continue
        h = data["hist"][sid]
        t = replay.trade(h, i, horizon)
        if t is None:
            continue
        idx = replay._index_return(data["bench"], h["dates"][i + 1], t[1])
        year = max(h["dates"][i][:4], "2023")
        for name in (year, "全期"):
            r, x = buckets.setdefault(name, ([], []))
            r.append(t[0])
            if idx is not None:
                x.append(t[0] - idx)
    return {name: replay._stats(r, x) for name, (r, x) in buckets.items()}


def judge(base: dict, new: dict) -> tuple[bool, str]:
    years = sorted(y for y in base if y != "全期")
    if any(y not in new or new[y]["n"] < 30 for y in years):
        return False, "某些年度不到 30 筆"
    wins = [y for y in years if new[y]["excess"] > base[y]["excess"]]
    gain = new["全期"]["excess"] - base["全期"]["excess"]
    ok = len(wins) >= 3 and years[-1] in wins and new["全期"]["mean"] >= base["全期"]["mean"] and gain >= MIN_GAIN
    why = f"中位數 {gain * 100:+.1f} 點、{len(years)} 年贏 {len(wins)} 年、最近一年{'贏' if years[-1] in wins else '輸'}、平均 {new['全期']['mean']:+.1%} 對 {base['全期']['mean']:+.1%}"
    return ok, why


def main() -> int:
    data = load_data("--refresh" in sys.argv)
    hist, bench = data["hist"], data["bench"]
    days = [d for d in bench["dates"] if d > data["periods"][0][0]]
    runs = {}
    for name, allow in filters(data).items():
        runs[name], _pool = replay.signals(data["periods"], hist, days, allow=allow)
        print(f"{name}：完成", flush=True)
    print(f"\n資料 {days[0]} ~ {days[-1]}，{len(hist)} 檔；扣成本，持有 {HORIZON} 天")
    for key, (title, _rule) in screener.LISTS.items():
        base = yearly(runs["原規則"], data, key, int(HORIZON))
        print(f"\n【{title}】")
        for name, events in runs.items():
            stats = base if name == "原規則" else yearly(events, data, key, int(HORIZON))
            line = " | ".join(f"{y} 比大盤{s['excess']:+.1%}({s['n']})" for y, s in sorted(stats.items()))
            total = stats.get("全期")
            tail = f"  賺錢{total['win']:.0%} 平均{total['mean']:+.1%}" if total else ""
            if name != "原規則":
                ok, why = judge(base, stats)
                tail += f"  → {'過關' if ok else '不過'}（{why}）"
            print(f"  {name}: {line}{tail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
