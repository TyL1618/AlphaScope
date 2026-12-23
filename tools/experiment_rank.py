"""推薦排名實驗：每天的候選股用哪一種排序，前 5 名比較好？順便看幾個過濾條件和股價高低。只印結果。

先跑過 tools/experiment_rules.py 與 tools/fetch_factors.py。過關標準沿用 experiment_rules.judge（跑之前就定好），
比較對象是「當天全部候選股」。一次比很多種，難免有一兩個碰巧過關：只挑四年都穩的。
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import numpy as np                                                       # noqa: E402

import experiment_rules as ex                                            # noqa: E402
import fetch_factors as ff                                               # noqa: E402
from alphascope.analysis import replay, screener                         # noqa: E402
from alphascope.data import revenue, sources                             # noqa: E402

TOP = 5
HORIZON = 20
LOW = -1e18                  # 沒資料的排最後


def industries() -> dict[str, str]:
    return ex.cached("industry", False, lambda: {
        s["id"]: s["industry"] for s in sources.parse_stock_info(sources.finmind("TaiwanStockInfo")) if s["industry"]})


def eps_growth(table: list):
    """(代號, 日期) → (累計 EPS, 比去年同期多幾元)；沒資料是 (None, None)。"""
    dates = [row[0] for row in table]
    by_season = {(y, q): d for _u, y, q, d in table}

    def at(sid: str, day: str):
        k = int(np.searchsorted(dates, day, side="right")) - 1
        if k < 0:
            return None, None
        _u, y, q, now = table[k]
        v, old = now.get(sid), by_season.get((y - 1, q), {}).get(sid)
        return v, (None if v is None or old is None else v - old)

    return at


def margin_change(margin: dict, days: int = 20):
    """(代號, 日期) → 融資餘額跟 days 個交易日前比的變化；沒資料是 None。"""
    order = sorted(margin)
    pos = {d: i for i, d in enumerate(order)}

    def at(sid: str, day: str):
        i = pos.get(day)
        if i is None or i < days:
            return None
        now, old = margin[day].get(sid), margin[order[i - days]].get(sid)
        return None if now is None or not old or old < 200 else now / old - 1      # 餘額太少的變化沒意義

    return at


def candidates(data: dict, eps_at, margin_at) -> list[tuple[str, list[dict]]]:
    hist, periods, industry = data["hist"], data["periods"], industries()
    yoy = revenue.as_of(data["revenue"])
    days = [d for d in data["bench"]["dates"] if d > periods[0][0]]
    starts = [p[0] for p in periods]
    index_of = {s: {d: i for i, d in enumerate(h["dates"])} for s, h in hist.items()}
    out = []
    for day in days:
        k = int(np.searchsorted(starts, day, side="left")) - 1
        rows, strength = [], {}
        for sid in periods[k][1]:
            i = index_of.get(sid, {}).get(day)
            if i is None or i + 1 >= len(hist[sid]["dates"]):
                continue
            h = hist[sid]
            s = slice(max(0, i + 1 - replay.WINDOW), i + 1)
            f = screener.features(h["close"][s], h["volume"][s])
            if f is None:
                continue
            strength.setdefault(industry.get(sid, ""), []).append(f["r3m"])
            growth = yoy(sid, day)
            keys = [key for key in screener.match(f) if screener.allowed(key, growth)]
            if not keys:
                continue
            eps, up = eps_at(sid, day)
            chg = margin_at(sid, day)
            rows.append({"sid": sid, "i": i, "price": f["close"], "r3m": f["r3m"], "vol": f["vol_ann"],
                         "r6m": float(h["close"][i] / h["close"][i - 120] - 1) if i >= 120 else LOW,
                         "value": float(np.mean(h["close"][i - 19:i + 1] * h["volume"][i - 19:i + 1])),
                         "yoy": growth, "eps": eps, "eps_ratio": None if up is None else up / f["close"], "eps_up": up, "margin": chg, "industry": industry.get(sid, "")})
        market = float(np.mean([v for vs in strength.values() for v in vs])) if strength else 0.0
        for r in rows:
            peers = strength.get(r["industry"], [])
            r["sector"] = float(np.mean(peers)) if len(peers) >= 3 else market
        out.append((day, rows))
    return out


RANKS = {
    "60 天漲幅大": lambda r: r["r3m"],
    "120 天漲幅大": lambda r: r["r6m"],
    "產業強": lambda r: r["sector"],
    "股價低": lambda r: -r["price"],
    "股價高": lambda r: r["price"],
    "波動小": lambda r: -r["vol"],
    "波動大": lambda r: r["vol"],
    "成交熱絡": lambda r: r["value"],
    "營收年增高": lambda r: LOW if r["yoy"] is None else r["yoy"],
    "EPS 成長多": lambda r: LOW if r["eps_up"] is None else r["eps_up"] / r["price"],
    "融資增加少": lambda r: LOW if r["margin"] is None else -r["margin"],
}
FILTERS = {
    "20 日均量值 1 億以上": lambda r: r["value"] >= 1e8,
    "EPS 是正的": lambda r: r["eps"] is not None and r["eps"] > 0,
    "EPS 比去年同期多": lambda r: r["eps_up"] is not None and r["eps_up"] > 0,
    "融資 20 天沒增超過 10%": lambda r: r["margin"] is None or r["margin"] <= 0.10,
    "強勢產業（高於全體平均）": lambda r: r["sector"] > r["market"],
}


# 單項過關之後才組的綜合分數：同一份資料挑出來的，結果會偏樂觀
COMBOS = {
    "綜合四項（波動小＋熱絡＋營收＋EPS）": ("波動小", "成交熱絡", "營收年增高", "EPS 成長多"),
    "綜合兩項（波動小＋熱絡）": ("波動小", "成交熱絡"),
}


def combo_key(rows: list[dict], names: tuple):
    """各項在當天候選裡的百分位（0～1）平均。沒資料的那項算最低。"""
    n = max(1, len(rows) - 1)
    total = {r["sid"]: 0.0 for r in rows}
    for name in names:
        key = RANKS[name]
        values = np.array([key(r) for r in rows])
        for r, v in zip(rows, values):
            total[r["sid"]] += float(np.sum(values < v)) / n / len(names)
    return lambda r: total[r["sid"]]


def events(cands: list, pick) -> list[tuple]:
    """pick(當天候選) → 選中的；同一檔 REPEAT_GAP 天內不重複算。"""
    out, seen = [], {}
    for n, (_day, rows) in enumerate(cands):
        for r in pick(rows):
            if r["sid"] not in seen or n - seen[r["sid"]] > replay.REPEAT_GAP:
                out.append(("x", r["sid"], r["i"], None))
            seen[r["sid"]] = n
    return out


def line(name: str, stats: dict) -> str:
    total = stats["全期"]
    years = " ".join(f"{s['excess']:+.1%}" for y, s in sorted(stats.items()) if y != "全期")
    return (f"  {name}: 比大盤{total['excess']:+.1%}（{years}）賺錢{total['win']:.0%} 平均{total['mean']:+.1%} "
            f"最差一成{total['p10']:+.1%} n={total['n']}")


def main() -> int:
    data = ex.load_data(False)
    before = ff.trading_days(data, 25)
    no_margin = "--no-margin" in sys.argv                                # 融資資料還沒抓完時先跑其他的
    margin = {} if no_margin else ff.load_margin(before)
    cands = candidates(data, eps_growth(ff.load_eps(dt.date.today())), margin_change(margin))
    for _day, rows in cands:
        market = float(np.mean([r["sector"] for r in rows])) if rows else 0.0
        for r in rows:
            r["market"] = market
    stats = lambda ev: ex.yearly(ev, data, "x", HORIZON)
    base = stats(events(cands, lambda rows: rows))
    print(f"持有 {HORIZON} 天，扣成本；括號是 2023～2026 各年的「比大盤」中位數")
    print(line("全部候選", base))

    def report(name, new):
        ok, why = ex.judge(base, new)
        print(line(name, new) + f"  → {'過關' if ok else '不過'}（{why}）")

    print(f"\n【排序：每天取前 {TOP} 名】")
    for name, key in RANKS.items():
        if no_margin and name.startswith("融資"):
            continue
        report(name, stats(events(cands, lambda rows: sorted(rows, key=key, reverse=True)[:TOP])))
    print("\n【綜合分數】")
    for name, names in COMBOS.items():
        for top in (3, 5, 10):
            report(f"{name} 前 {top} 名",
                   stats(events(cands, lambda rows: sorted(rows, key=combo_key(rows, names), reverse=True)[:top])))
    def live(rows):                                  # 程式實際用的排名，數字應該跟「綜合四項」一樣
        score = screener.composite({r["sid"]: {"vol": r["vol"], "value": r["value"], "yoy": r["yoy"],
                                               "eps_ratio": r["eps_ratio"]} for r in rows})
        return sorted(rows, key=lambda r: score[r["sid"]], reverse=True)[:TOP]

    report(f"程式用的排名 前 {TOP} 名", stats(events(cands, live)))
    print("\n【過濾條件】")
    for name, keep in FILTERS.items():
        if no_margin and name.startswith("融資"):
            continue
        report(name, stats(events(cands, lambda rows: [r for r in rows if keep(r)])))
    print("\n【股價高低】")
    for name, lo, hi in (("50 元以下", 0, 50), ("50～100 元", 50, 100), ("100～500 元", 100, 500), ("500 元以上", 500, 1e9)):
        print(line(name, stats(events(cands, lambda rows: [r for r in rows if lo <= r["price"] < hi]))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
