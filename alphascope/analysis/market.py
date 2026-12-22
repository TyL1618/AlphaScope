"""市場總覽判讀：國際行情、台指期（日盤 / 夜盤）、外資期貨部位、大盤多空狀態 -> 白話摘要。

FinMind 台指期日期語意（2026-12 用實際資料比對確認）：
  trading_session = "after_market" 且 date = D 的那筆，是「前一交易日晚上 15:00 開盤、D 日清晨 05:00 收盤」的夜盤，
  它的漲跌（spread）是對前一個日盤的結算價。所以 D 日早上開盤前最該看的就是 date = D 的夜盤。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from alphascope.analysis import indicators as ind
from alphascope.data.store import PriceData


@dataclass
class Quote:
    sym: str
    name: str
    group: str
    term: str
    last: float = float("nan")
    chg: float = float("nan")
    chg_pct: float = float("nan")
    date: str = ""
    spark: list = field(default_factory=list)
    r1m: float = float("nan")


def quote_from_prices(sym, name, group, term, pd: PriceData | None) -> Quote:
    q = Quote(sym, name, group, term)
    if pd is None or len(pd) < 2:
        return q
    c = pd.close
    q.last, q.date = float(c[-1]), str(pd.dates[-1])
    q.chg = float(c[-1] - c[-2])
    q.chg_pct = float(c[-1] / c[-2] - 1) if c[-2] else float("nan")
    q.spark = [float(x) for x in c[-60:]]
    q.r1m = float(c[-1] / c[-22] - 1) if len(c) > 22 and c[-22] else float("nan")
    return q


def _near_month(rows: list[dict], session: str) -> dict[str, dict]:
    """每個日期取成交量最大的那個月份合約（排除價差單 202612/202701 這種）。"""
    best: dict[str, dict] = {}
    for r in rows:
        if r.get("trading_session") != session or "/" in str(r.get("contract_date", "")):
            continue
        d = str(r.get("date"))
        if d not in best or (r.get("volume") or 0) > (best[d].get("volume") or 0):
            best[d] = r
    return best


def futures_summary(tx_rows: list[dict], inst_rows: list[dict]) -> dict:
    out = {"ok": False}
    day = _near_month(tx_rows, "position")
    night = _near_month(tx_rows, "after_market")
    if day:
        dd = sorted(day)
        last = day[dd[-1]]
        prev = day[dd[-2]] if len(dd) > 1 else None
        out.update({
            "ok": True, "day_date": dd[-1], "day_close": float(last["close"]),
            "day_chg": float(last["close"] - prev["close"]) if prev else float(last.get("spread") or 0),
            "day_contract": str(last["contract_date"]), "day_volume": int(last.get("volume") or 0),
            "day_settle": float(last.get("settlement_price") or 0) or float(last["close"]),
            "day_oi": int(last.get("open_interest") or 0),
        })
    if night:
        nd = sorted(night)
        n_last = night[nd[-1]]
        out.update({
            "night_date": nd[-1], "night_close": float(n_last["close"]),
            "night_chg": float(n_last.get("spread") or 0),
            "night_chg_pct": float(n_last.get("spread_per") or 0) / 100,
            "night_contract": str(n_last["contract_date"]),
            "night_volume": int(n_last.get("volume") or 0),
            # 夜盤比最近一次日盤晚：代表已經反映了昨晚美股
            "night_is_latest": nd[-1] > out.get("day_date", ""),
        })
    fo = [r for r in inst_rows if str(r.get("institutional_investors", "")).startswith("外資")]
    fo.sort(key=lambda r: str(r.get("date")))
    if fo:
        nets = [(str(r["date"]), int(r["long_open_interest_balance_volume"]) - int(r["short_open_interest_balance_volume"]))
                for r in fo]
        out["foreign_oi"] = nets[-1][1]
        out["foreign_oi_date"] = nets[-1][0]
        out["foreign_oi_chg"] = nets[-1][1] - nets[-2][1] if len(nets) > 1 else 0
        out["foreign_oi_series"] = nets
    return out


def regime(pd: PriceData | None) -> dict:
    """大盤狀態：用 200 日均線（方向 + 位置）與波動度百分位判斷。"""
    if pd is None or len(pd) < 260:
        return {"ok": False}
    c = pd.close
    ma200 = ind.sma(c, 200)
    slope = ma200[-1] / ma200[-21] - 1 if ma200[-21] == ma200[-21] else 0.0
    above = c[-1] > ma200[-1]
    vol = ind.volatility(c, 20)
    vr = ind.pct_rank(vol[-2520:], ind.last_valid(vol))
    dd = float(c[-1] / c[-252:].max() - 1)
    if above and slope > 0:
        label, tone = "多頭", "up"
        desc = "大盤站在 200 日均線之上，而且均線往上走。長期趨勢向上。"
    elif not above and slope < 0:
        label, tone = "空頭", "down"
        desc = "大盤在 200 日均線之下，而且均線往下走。長期趨勢向下，防守為主。"
    else:
        label, tone = "盤整 / 轉折", "neutral"
        desc = "股價與 200 日均線方向不一致，趨勢正在轉換或沒有方向。"
    if vr >= 80:
        desc += f" 另外最近波動非常大（比過去十年 {vr:.0f}% 的時間還晃），容易大起大落。"
    return {"ok": True, "label": label, "tone": tone, "desc": desc, "ma200": float(ma200[-1]),
            "ma200_slope": float(slope), "vol_pct": vr, "from_high": dd, "close": float(c[-1])}


def premarket_verdict(quotes: dict[str, Quote], fut: dict) -> dict:
    """盤前氣氛：美股 / 費半 / 台積電 ADR / 夜盤 綜合成一句話。只是「今天開盤可能的氣氛」，不是預測收盤。"""
    score, notes = 0.0, []

    def add(sym, w, label):
        nonlocal score
        q = quotes.get(sym)
        if q and q.chg_pct == q.chg_pct:
            score += w * np.clip(q.chg_pct / 0.01, -3, 3)
            notes.append(f"{label} {q.chg_pct:+.2%}")

    add("^SOX", 1.0, "費半")
    add("TSM", 1.2, "台積電 ADR")
    add("^IXIC", 0.6, "那斯達克")
    add("^GSPC", 0.4, "S&P 500")
    if fut.get("night_is_latest") and fut.get("night_chg_pct") == fut.get("night_chg_pct"):
        score += 1.5 * np.clip(fut["night_chg_pct"] / 0.01, -3, 3)
        notes.append(f"台指期夜盤 {fut['night_chg_pct']:+.2%}")
    vix = quotes.get("^VIX")
    if vix and vix.last == vix.last and vix.last >= 25:
        notes.append(f"VIX {vix.last:.1f} 偏高（市場緊張）")
    if score >= 3:
        mood, tone = "偏多開出機率較高", "up"
    elif score <= -3:
        mood, tone = "偏空開出機率較高", "down"
    elif abs(score) < 1:
        mood, tone = "國際盤平淡，開盤氣氛中性", "neutral"
    else:
        mood, tone = ("小幅偏多" if score > 0 else "小幅偏空"), ("up" if score > 0 else "down")
    return {"mood": mood, "tone": tone, "score": float(score), "notes": notes}
