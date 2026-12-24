"""價位機率表：「買進後 N 個交易日內，漲到 / 跌到某個幅度的歷史機率」，以及「到價就賣」跟抱著不動的比較。

不是預測某一家公司：依「目前波動程度相近的股票」過去的實際走勢統計（波動是少數延續性高、估得準的東西，漲跌方向不是）。
表格由 tools/backtest_picks.py 產生（alphascope/reach_table.json），桌面版與網頁版共用。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

TABLE_FILE = Path(__file__).resolve().parent.parent / "reach_table.json"
HORIZONS = {5: "1 週", 15: "3 週", 60: "3 個月"}
UP = (0.05, 0.10, 0.20, 0.30, 0.40)
DOWN = (0.05, 0.10, 0.20, 0.30)
VOL_EDGES = (0.0, 0.30, 0.45, 0.60, 0.80, 99.0)
VOL_DAYS = 20
SPLIT = "2025-01-01"                  # 校準檢查：這天以前估機率、以後驗證
RARE = 0.05                           # 碰到機率低於這個，「到價就賣」幾乎等於抱到期，不另外列數字


def volatility(close: np.ndarray) -> float:
    """最近 20 天的年化波動（跟觀察名單同一種算法）。"""
    c = np.asarray(close, float)[-(VOL_DAYS + 1):]
    if len(c) <= VOL_DAYS or not np.all(c > 0):
        return float("nan")
    return float(np.std(np.diff(c) / c[:-1], ddof=1) * np.sqrt(252))


def windows(h: dict, idx: np.ndarray, horizon: int, cost: float) -> dict | None:
    """單一股票：idx 是「當天收盤後買」的日子；隔天開盤買進，看之後 horizon 天。"""
    o, hi, lo, c = (np.asarray(h[k], float) for k in ("open", "high", "low", "close"))
    n = len(c)
    idx = idx[(idx >= VOL_DAYS + 1) & (idx + horizon < n)]
    if not len(idx):
        return None
    r = np.diff(c) / c[:-1]
    bad = ~np.isfinite(r) | (np.abs(r) > 0.11)                        # 超過漲跌幅限制：減資 / 分割沒調整
    bad_sum = np.concatenate([[0], np.cumsum(bad)])
    idx = idx[(bad_sum[idx + horizon] - bad_sum[idx - VOL_DAYS] == 0) & (o[idx + 1] > 0)]
    if not len(idx):
        return None
    vol = sliding_window_view(r, VOL_DAYS).std(axis=1, ddof=1)[idx - VOL_DAYS] * np.sqrt(252)
    entry = o[idx + 1]
    future = idx[:, None] + np.arange(1, horizon + 1)
    hi_w, lo_w, op_w = hi[future], lo[future], o[future]
    end = c[idx + horizon] / entry - 1 - cost
    best, worst = np.nanmax(hi_w, axis=1) / entry - 1, np.nanmin(lo_w, axis=1) / entry - 1
    take = []
    for x in UP:
        target = entry * (1 + x)
        hit = hi_w >= target[:, None]
        first = np.argmax(hit, axis=1)
        price = np.maximum(op_w[np.arange(len(idx)), first], target)  # 跳空開高就用開盤價
        take.append(np.where(hit.any(axis=1), price / entry - 1 - cost, end))
    return {"idx": idx, "vol": vol, "best": best, "worst": worst, "end": end, "take": np.array(take).T}


def build(histories: dict[str, dict], pool: list[tuple[str, int]], cost: float) -> dict:
    """pool：[(代號, index)]，用跟名單回算相同的股票池（避免事後挑贏家）。"""
    days: dict[str, list[int]] = {}
    for sid, i in pool:
        days.setdefault(sid, []).append(i)
    out, gaps = {}, []
    for horizon in HORIZONS:
        parts = {k: [] for k in ("vol", "best", "worst", "end", "take", "date")}
        for sid, idx in days.items():
            w = windows(histories[sid], np.array(idx), horizon, cost)
            if w is None:
                continue
            for k in ("vol", "best", "worst", "end", "take"):
                parts[k].append(w[k])
            parts["date"].append(np.asarray(histories[sid]["dates"], dtype=str)[w["idx"]])
        if not parts["vol"]:
            raise ValueError("沒有可用的樣本")
        data = {k: np.concatenate(v) for k, v in parts.items()}
        buckets = []
        for a, b in zip(VOL_EDGES, VOL_EDGES[1:]):
            m = (data["vol"] >= a) & (data["vol"] < b)
            if not m.any():
                buckets.append(None)
                continue
            stat = lambda r: {"win": round(float((r > 0).mean()), 4), "mean": round(float(r.mean()), 4)}
            early, late = m & (data["date"] < SPLIT), m & (data["date"] >= SPLIT)
            if early.sum() >= 1000 and late.sum() >= 1000:
                for key, levels, sign in (("best", UP, 1), ("worst", DOWN, -1)):
                    for x in levels:
                        p, q = ((data[key][s] * sign >= x).mean() for s in (early, late))
                        gaps.append(abs(float(p - q)))
            buckets.append({"n": int(m.sum()),
                            "up": [round(float((data["best"][m] >= x).mean()), 4) for x in UP],
                            "down": [round(float((data["worst"][m] <= -x).mean()), 4) for x in DOWN],
                            "take": [stat(data["take"][m, k]) for k in range(len(UP))],
                            "hold": stat(data["end"][m])})
        out[str(horizon)] = buckets
    return {"horizons": out, "split": SPLIT,
            "gap_mean": round(float(np.mean(gaps)), 4) if gaps else None,
            "gap_max": round(float(np.max(gaps)), 4) if gaps else None}


def load_table(path: Path = TABLE_FILE) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _verdict(b: dict) -> str:
    hold = b["hold"]["mean"]
    better = [x for x, t in zip(UP, b["take"]) if t["mean"] > hold + 0.003]
    if not better:
        return ("在這組股票的歷史裡，不管停利價設多少，平均報酬都沒有明顯比抱著不動好。"
                "停利價設得低，賺錢的次數會變多，代價是錯過少數大漲的那幾次。")
    return (f"在這組股票的歷史裡，漲 {better[0]:.0%} 就賣的平均報酬略高於抱著不動，但差距不大，"
            "換一段時間可能就不同。")


def chance(p: float) -> str:
    return "<1%" if p < 0.01 else f"{p:.0%}"


ODDS_PCT = 0.10                       # 簡易版只講「漲 10%」和「跌 10%」


def in_ten(p: float) -> str:
    """機率改成小白看得懂的說法。"""
    if p < 0.05:
        return "很少（10 次不到 1 次）"
    return f"10 次約 {min(10, int(p * 10 + 0.5))} 次"


def odds(table: dict | None, close: np.ndarray, pct: float = ODDS_PCT) -> list[dict]:
    """每個期間裡「曾經漲到 / 跌到 pct」的歷史比例；算不出來回傳空清單。"""
    r = lookup(table, close)
    if not r["ok"]:
        return []
    out = []
    for row in r["rows"]:
        up = next(u["prob"] for u in row["up"] if u["pct"] == pct)
        down = next(d["prob"] for d in row["down"] if d["pct"] == pct)
        out.append({"days": row["days"], "label": row["label"], "up": up, "down": down,
                    "up_text": in_ten(up), "down_text": in_ten(down)})
    return out


def lookup(table: dict | None, close: np.ndarray) -> dict:
    """給畫面用的資料。close：到最新一天的收盤價。"""
    vol = volatility(close)
    if not table or not np.isfinite(vol):
        return {"ok": False}
    k = int(np.searchsorted(VOL_EDGES, vol, side="right")) - 1
    price = float(close[-1])
    rows = []
    for horizon, label in HORIZONS.items():
        b = table["horizons"][str(horizon)][k]
        if not b:
            continue
        rows.append({"days": horizon, "label": label, "n": b["n"], "hold": b["hold"], "verdict": _verdict(b),
                     "up": [{"pct": x, "price": price * (1 + x), "prob": p, "chance": chance(p), "rare": p < RARE, **t}
                            for x, p, t in zip(UP, b["up"], b["take"])],
                     "down": [{"pct": x, "price": price * (1 - x), "prob": p, "chance": chance(p)}
                              for x, p in zip(DOWN, b["down"])]})
    lo, hi = VOL_EDGES[k], VOL_EDGES[k + 1]
    group = f"{lo:.0%} 以上" if hi > 10 else f"{hi:.0%} 以下" if lo == 0 else f"{lo:.0%}～{hi:.0%}"
    note = (f"這檔最近的年化波動是 {vol:.0%}，表格用的是波動 {group} 的股票過去的實際走勢，不是預測這家公司。")
    if table.get("gap_mean") is not None:
        note += (f"準度檢查：只用 {table['split'][:4]} 年以前估、拿之後驗證，機率平均差 {table['gap_mean'] * 100:.0f} 個百分點，"
                 f"最大差 {table['gap_max'] * 100:.0f} 個百分點。")
    return {"ok": bool(rows), "price": price, "vol": vol, "rows": rows, "note": note}
