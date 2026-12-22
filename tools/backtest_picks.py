"""重算「每日推薦規則的歷史表現」→ alphascope/picks_history.json，以及價位機率表 → alphascope/reach_table.json
（兩者桌面版打包附帶、網頁版一起放上去）。

用法：python tools/backtest_picks.py        （約 5 分鐘，需連網；建議每季更新一次）
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alphascope import daily                                  # noqa: E402
from alphascope.analysis import reach, replay, screener       # noqa: E402
from alphascope.data import exchange, revenue, sources        # noqa: E402

import numpy as np                                            # noqa: E402

OUT = ROOT / "alphascope" / "picks_history.json"
FIRST_YEAR = 2023


def quarter_starts(today: dt.date):
    for year in range(FIRST_YEAR - 1, today.year + 1):
        for month in (1, 4, 7, 10):
            d = dt.date(year, month, 1)
            if dt.date(FIRST_YEAR - 1, 10, 1) <= d < today:
                yield d


def snapshot_on_or_after(d: dt.date) -> tuple[str, list[dict]]:
    for k in range(12):
        day = d + dt.timedelta(days=k)
        if day.weekday() >= 5:
            continue
        rows = exchange.historical_snapshot(day)
        if rows:
            return day.isoformat(), rows
    raise RuntimeError(f"{d} 之後找不到交易日")


def history(sym: str) -> dict:
    """五年日 K（機率表需要最高 / 最低價）。"""
    rows = sources.yahoo_chart(sym, range_="5y")["rows"]
    if not rows:
        raise sources.NetError(f"{sym} 沒有資料")
    dates, *cols = zip(*rows)
    return {"dates": list(dates), **{k: np.array(x, float) for k, x in zip(("open", "high", "low", "close", "volume"), cols)}}


def main() -> int:
    today = dt.date.today()
    periods, markets = [], {}
    for q in quarter_starts(today):
        day, rows = snapshot_on_or_after(q)
        uni = daily.pick_universe(rows)
        periods.append((day, [s["id"] for s in uni]))
        for s in uni:
            markets[s["id"]] = s["market"]
        print(f"股票池 {day}: {len(uni)} 檔", flush=True)

    print(f"下載 {len(markets)} 檔的五年日 K…", flush=True)
    hist = daily.fetch_histories({s: sources.yahoo_symbol(s, m) for s, m in markets.items()}, fetch=history)
    other = {s: sources.yahoo_symbol(s, "tpex" if m == "twse" else "twse")        # 之後換過上市櫃的
             for s, m in markets.items() if s not in hist}
    hist.update(daily.fetch_histories(other, fetch=history))
    missing = sorted(set(markets) - set(hist))
    print(f"缺 {len(missing)} 檔（多半已下市）：{missing[:20]}", flush=True)

    bench = history("^TWII")
    days = [d for d in bench["dates"] if d > periods[0][0]]
    print(f"逐日套規則 {days[0]} ~ {days[-1]}…", flush=True)
    start = dt.date.fromisoformat(periods[0][0])
    monthly = revenue.series(dt.date(start.year, start.month - 2, 1), today,
                             progress=lambda m: print(m, flush=True), cache=ROOT / "tools" / ".cache" / "revenue")
    events, pool = replay.signals(periods, hist, days, yoy=revenue.as_of(monthly))
    result = replay.evaluate(events, pool, hist, bench)
    result.update(generated=today.isoformat(), start=days[0], end=days[-1], tickers=len(markets),
                  missing=len(missing), cost=replay.ROUND_TRIP_COST,
                  verdict={k: replay.verdict(result, k) for k in screener.LISTS})
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    table = reach.build(hist, pool, replay.ROUND_TRIP_COST)
    table.update(generated=today.isoformat(), start=days[0], end=days[-1])
    reach.TABLE_FILE.write_text(json.dumps(table, separators=(",", ":")), encoding="utf-8")
    print(f"價位機率表：校準平均差 {table['gap_mean']:.1%}、最大 {table['gap_max']:.1%}", flush=True)
    for key, (title, _r) in screener.LISTS.items():
        for n, v in result["lists"][key].items():
            h, s, b = v["hold"], v["stop"], result["baseline"][n]
            print(f"{title} {n}日: n={h['n']} 賺錢{h['win']:.0%} 中位{h['median']:+.1%} P10 {h['p10']:+.1%} 超額{h.get('excess', 0):+.1%}"
                  f" | 停損版 賺錢{s['win']:.0%} 中位{s['median']:+.1%} P10 {s['p10']:+.1%} 觸發{v['stopped']:.0%}"
                  f" | 任意日 賺錢{b['win']:.0%} 中位{b['median']:+.1%} P10 {b['p10']:+.1%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
