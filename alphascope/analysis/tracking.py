"""推薦績效追蹤（純函式）：名單出現後，照「隔天開盤買、持有 N 個交易日收盤賣」算實際結果。

扣掉一次買賣的手續費、證交稅與滑價，並跟「同期間買 0050」比，兩邊都含現金股利。只用名單日之後的價格，不會偷看。
對照不用加權指數：指數不含股利、也買不到，門檻比實際的替代選擇（直接買 0050）低。0050 不扣交易成本，因為它的替代做法是一直抱著。
"""
from __future__ import annotations

import datetime as dt

import numpy as np

from alphascope.analysis.screener import OLD_TREND, TRACKED
from alphascope.backtest.costs import CostModel

HORIZONS = (5, 20, 60)
# 一買一賣的成本（手續費未打折 + 股票證交稅 + 滑價），跟回測引擎用同一個函式
ROUND_TRIP_COST = CostModel().round_trip_rate("stock")
BENCH, BENCH_YAHOO = "0050", "0050.TW"       # 績效對照：同一天開盤買、同一天收盤賣
METHOD = (f"推薦隔天開盤買、持有 N 個交易日收盤賣，扣手續費、證交稅與滑價（約 {ROUND_TRIP_COST:.2%}），再跟同一段期間買 0050 比，"
          "兩邊都含現金股利。「贏 0050」是贏過的比例，「比 0050」是平均差距；這兩欄比賺錢比例重要，"
          "因為大盤大漲時隨便挑也容易賺錢。「平均賺／平均賠」要一起看：賺的次數多但每次賠比較大，合起來還是賠。")
LOG_DAYS = 330                              # 網頁版紀錄保留天數（歷史股價抓一年）


def outcome(pick_date: str, hist: dict, horizon: int) -> float | None:
    """名單日的下一個交易日開盤 -> 第 horizon 個交易日收盤 的毛報酬（含期間領到的現金股利）；還沒到期回傳 None。

    除息日當天才買的領不到股利，所以只算進場日「之後」除息的。
    """
    dates = hist["dates"]
    i = int(np.searchsorted(np.array(dates, dtype=str), pick_date, side="right"))
    j = i + horizon - 1
    if i >= len(dates) or j >= len(dates):
        return None
    entry = float(hist["open"][i])
    if not entry > 0:
        return None
    cash = sum(amt for d, amt in hist.get("dividends", ()) if str(dates[i]) < d <= str(dates[j]))
    return (float(hist["close"][j]) + cash) / entry - 1


def evaluate(picks: list[dict], histories: dict[str, dict], bench: dict | None) -> list[dict]:
    """每筆名單加上 r5 / r20 / r60（扣成本）與 x5 / x20 / x60（比同期買 0050 多賺多少；bench 是 0050 的歷史）。"""
    out = []
    for p in picks:
        row = dict(p)
        if row["list"] == "trend" and row.get("rules", "v1") == "v1":      # 舊規則挑的歸到 v1 那一組
            row["list"] = OLD_TREND
        h = histories.get(p["symbol"])
        for n in HORIZONS:
            r = outcome(p["data_date"], h, n) if h else None
            b = outcome(p["data_date"], bench, n) if bench else None
            row[f"r{n}"] = None if r is None else r - ROUND_TRIP_COST
            row[f"x{n}"] = None if r is None or b is None else r - ROUND_TRIP_COST - b
        out.append(row)
    return out


def by_acceleration(rows: list[dict]) -> list[dict]:
    """名單上的股票改成依「有沒有營收加速」分組；同一天同一檔出現在好幾份名單只算一次。

    開始標記以前的紀錄（accel 是 None）不列入，也不事後補：當天沒記下的不能當證據。舊規則對照組不算名單。
    """
    out = {}
    for r in rows:
        if r.get("accel") is not None and r["list"] != OLD_TREND:
            out.setdefault((r["data_date"], r["symbol"]), {**r, "list": "accel_on" if r["accel"] else "accel_off"})
    return list(out.values())


def summarize(rows: list[dict]) -> list[dict]:
    """依清單 × 持有天數彙總，最後附上「有 / 沒有營收加速」兩組：筆數、賺錢比例、平均、中位數、平均賺、平均賠、贏 0050 的比例、平均比 0050 多賺多少。

    avg_win / avg_loss 沒有賺（賠）的紀錄時是 None；beat / excess 抓不到 0050 時是 None。
    """
    out = []
    groups = by_acceleration(rows)
    names = sorted({r["list"] for r in rows}) + sorted({r["list"] for r in groups}, reverse=True)      # 有加速的在前
    rows = rows + groups
    for key in names:
        for n in HORIZONS:
            vals = [r[f"r{n}"] for r in rows if r["list"] == key and r[f"r{n}"] is not None]
            if not vals:
                continue
            ex = [r[f"x{n}"] for r in rows if r["list"] == key and r[f"x{n}"] is not None]
            gains, losses = [v for v in vals if v > 0], [v for v in vals if v <= 0]
            out.append({"list": key, "horizon": n, "n": len(vals),
                        "win": float(np.mean([v > 0 for v in vals])), "mean": float(np.mean(vals)),
                        "median": float(np.median(vals)),
                        "avg_win": float(np.mean(gains)) if gains else None,
                        "avg_loss": float(np.mean(losses)) if losses else None,
                        "beat": float(np.mean([v > 0 for v in ex])) if ex else None,
                        "excess": float(np.mean(ex)) if ex else None})
    return out


def append_log(log: list[dict], scan: dict) -> list[dict]:
    """網頁版的名單紀錄（桌面版存在 userdata.db）：收盤定案才記、同一資料日只記第一次、太舊的丟掉。"""
    cut = (dt.date.fromisoformat(scan["data_date"]) - dt.timedelta(days=LOG_DAYS)).isoformat()
    log = [{"rules": "v1", **r} for r in log if r["data_date"] >= cut]        # 加版本欄位之前記的都是 v1
    if scan.get("complete") and not any(r["data_date"] == scan["data_date"] for r in log):
        rules = scan.get("rules", {})
        log += [{"data_date": scan["data_date"], "list": key, "symbol": p["id"], "name": p["name"],
                 "market": p["market"], "price": p["close"], "rules": rules.get(key, "v1"),
                 "accel": p.get("accel")}
                for key, items in scan["lists"].items() for p in items[:TRACKED.get(key)]]
    return log
