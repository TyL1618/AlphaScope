"""相似歷史情境比對：找出歷史上「技術面長得跟現在很像」的日子，統計它們之後 N 天怎麼走。

為什麼這樣做：與其說「RSI 70 代表會跌」（常常不準），不如直接看「這支股票過去處在類似狀態時，
後來實際漲跌的分布」。同時跟「隨便挑一天」的基準比，誠實告訴使用者這個情境到底有沒有比較特別。

特徵（都只用當天以前的資料）：近 5 / 20 / 60 日漲跌、距 60 日均線、20 日波動度相對自己的歷史、距一年高點。
"""
from __future__ import annotations

import numpy as np

from alphascope.analysis import indicators as ind


def features(close: np.ndarray, high: np.ndarray | None = None) -> np.ndarray:
    c = np.asarray(close, dtype=float)
    n = len(c)

    def ret(k):
        out = np.full(n, np.nan)
        if n > k:
            out[k:] = c[k:] / c[:-k] - 1
        return out

    ma60 = ind.sma(c, 60)
    vol20 = ind.volatility(c, 20)
    base = ind.sma(np.nan_to_num(vol20, nan=0.0), 250)      # cumsum 遇 NaN 會整串變 NaN，先補 0
    base[:min(n, 20 + 250)] = np.nan                          # 前段混到補的 0，不可信
    with np.errstate(divide="ignore", invalid="ignore"):
        vol_rel = vol20 / base
    hi250 = ind.rolling_max(c if high is None else np.asarray(high, dtype=float), 250)
    with np.errstate(divide="ignore", invalid="ignore"):
        f = np.column_stack([ret(5), ret(20), ret(60), c / ma60 - 1, vol_rel, c / hi250 - 1])
    return f


def find_analogs(close: np.ndarray, dates, horizon: int = 20, k: int = 40, high: np.ndarray | None = None,
                 min_gap: int | None = None) -> dict:
    """回傳最像現在的 k 個歷史日期，以及它們之後 horizon 個交易日的報酬分布。

    min_gap：被選中的日子彼此至少隔幾天（避免挑到同一段行情的連續好幾天，假裝樣本很多）。
    """
    c = np.asarray(close, dtype=float)
    d = np.asarray(dates).astype(str)
    n = len(c)
    f = features(c, high)
    fwd = np.full(n, np.nan)
    if n > horizon:
        fwd[:-horizon] = c[horizon:] / c[:-horizon] - 1
    cur = f[-1]
    if not np.isfinite(cur).all():
        return {"ok": False, "reason": "資料不足一年，無法比對"}
    usable = np.isfinite(f).all(axis=1) & np.isfinite(fwd)
    usable[-horizon:] = False
    idx = np.where(usable)[0]
    if len(idx) < k * 3:
        return {"ok": False, "reason": "歷史資料太少，比對不出有意義的結果"}
    mu, sd = f[idx].mean(axis=0), f[idx].std(axis=0)
    sd = np.where(sd > 1e-12, sd, 1.0)
    z = (f[idx] - mu) / sd
    zc = (cur - mu) / sd
    dist = np.sqrt(((z - zc) ** 2).sum(axis=1))
    order = idx[np.argsort(dist)]
    gap = min_gap if min_gap is not None else max(5, horizon // 2)
    picked: list[int] = []
    for i in order:
        if all(abs(i - j) >= gap for j in picked):
            picked.append(int(i))
            if len(picked) >= k:
                break
    picked_arr = np.array(sorted(picked))
    out = fwd[picked_arr]
    base = fwd[idx]
    return {
        "ok": True, "horizon": horizon, "dates": d[picked_arr], "returns": out,
        "win_rate": float((out > 0).mean()), "median": float(np.median(out)),
        "p10": float(np.percentile(out, 10)), "p90": float(np.percentile(out, 90)),
        "mean": float(out.mean()),
        "base_win_rate": float((base > 0).mean()), "base_median": float(np.median(base)),
        "base_returns": base,
        "edge": float(np.median(out) - np.median(base)),
        "current_features": {"r5": cur[0], "r20": cur[1], "r60": cur[2], "ma60_gap": cur[3],
                             "vol_rel": cur[4], "from_high": cur[5]},
    }


def verdict(res: dict) -> str:
    """一句話結論：跟「隨便挑一天」比有沒有差。桌面版與網頁版共用。"""
    if abs(res["edge"]) < 0.01 and abs(res["win_rate"] - res["base_win_rate"]) < 0.06:
        return "跟平常差不多——現在這個技術面狀態，歷史上沒有特別的意義。"
    return "歷史上類似情境之後表現「比平常好」。" if res["edge"] > 0 else "歷史上類似情境之後表現「比平常差」。"
