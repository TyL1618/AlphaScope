"""持股風險體檢（純函式）：集中度、相關性、波動、對大盤的敏感度、歷史上最慘會虧多少。

假設「用現在的權重持有」去回看歷史；是在描述風險大小，不是預測。
"""
from __future__ import annotations

import json

import numpy as np

from alphascope.analysis import indicators as ind

VOL_WINDOW = 250          # 波動、相關、beta 用最近約一年
HISTORY_WINDOW = 1250     # 最大回撤、最慘一個月用最近約五年（以共同有資料的期間為準）
MARKET_SHOCK = -0.20
MA_EXIT = 60              # 跌破這條均線就提醒
LOSS_ALERT = -0.10        # 帳面虧損超過這個就提醒


def _returns(dates, tri) -> dict[str, float]:
    return {str(d): float(b / a - 1) for d, a, b in zip(dates[1:], tri[:-1], tri[1:]) if a > 0}


def aligned(series: list[dict[str, float]]) -> tuple[list[str], np.ndarray]:
    """取所有序列都有資料的日期 -> (日期, [天數 × 檔數])。"""
    common = sorted(set.intersection(*(set(s) for s in series))) if series else []
    return common, np.array([[s[d] for s in series] for d in common], float).reshape(len(common), len(series))


def analyse(holdings: list[dict], bench=None) -> dict:
    """holdings：[{symbol, name, industry, shares, cost, pd}]（pd 為 PriceData）；bench：大盤 PriceData。"""
    items = [h for h in holdings if h["pd"] is not None and len(h["pd"]) > 30 and h["shares"] > 0]
    if not items:
        return {"ok": False, "reason": "沒有可分析的持股"}
    values = np.array([h["shares"] * float(h["pd"].close[-1]) for h in items])
    total = float(values.sum())
    w = values / total

    positions = []
    for h, v, weight in zip(items, values, w):
        price, cost = float(h["pd"].close[-1]), h.get("cost")
        positions.append({"symbol": h["symbol"], "name": h["name"], "industry": h.get("industry") or "其他",
                          "shares": h["shares"], "price": price, "value": float(v), "weight": float(weight),
                          "gain_pct": price / cost - 1 if cost else None,
                          "gain": (price - cost) * h["shares"] if cost else None,
                          "below_ma60": len(h["pd"]) >= MA_EXIT and price < float(np.mean(h["pd"].close[-MA_EXIT:]))})
    industries: dict[str, float] = {}
    for p in positions:
        industries[p["industry"]] = industries.get(p["industry"], 0.0) + p["weight"]

    series = [_returns(h["pd"].dates, ind.total_return_index(h["pd"].close, h["pd"].dividend_array()))
              for h in items]
    dates, R = aligned(series)
    out = {"ok": True, "total": total, "positions": sorted(positions, key=lambda p: -p["value"]),
           "industries": sorted(industries.items(), key=lambda kv: -kv[1]),
           "effective_n": float(1 / np.sum(w ** 2)), "top_weight": float(w.max()),
           "symbols": [h["symbol"] for h in items], "history_days": len(dates)}
    if len(dates) < 60:
        out["ok_history"] = False
        return out
    out["ok_history"] = True
    out["since"] = dates[-HISTORY_WINDOW:][0]

    recent = R[-VOL_WINDOW:]
    port_recent = recent @ w
    out["vol"] = float(np.std(port_recent, ddof=1) * np.sqrt(252))
    if len(items) > 1:
        with np.errstate(invalid="ignore", divide="ignore"):
            corr = np.nan_to_num(np.corrcoef(recent, rowvar=False))
        out["corr"] = corr.tolist()
        out["avg_corr"] = float(corr[np.triu_indices(len(items), 1)].mean())

    port = R[-HISTORY_WINDOW:] @ w
    equity = np.cumprod(1 + port)
    out["max_dd"] = float(ind.drawdown(np.concatenate([[1.0], equity])).min())
    month = equity[20:] / equity[:-20] - 1
    out["worst_month"] = float(month.min())
    out["var_day"] = float(np.percentile(port, 5))
    out["var_month"] = float(np.percentile(month, 5))

    if bench is not None and len(bench) > 60:
        b = _returns(bench.dates, bench.close)
        d2, M = aligned([dict(zip(dates, port_recent_all(R, w))), b])
        m = M[-VOL_WINDOW:]
        if len(m) >= 60 and np.var(m[:, 1]) > 0:
            beta = float(np.cov(m[:, 0], m[:, 1])[0, 1] / np.var(m[:, 1], ddof=1))
            out["beta"] = beta
            out["shock_loss"] = beta * MARKET_SHOCK * total
    return out


def port_recent_all(R: np.ndarray, w: np.ndarray) -> list[float]:
    return [float(x) for x in R @ w]


def warnings(a: dict) -> list[dict]:
    """白話提醒。level：bad / warn / good。"""
    if not a.get("ok"):
        return []
    out = []
    top = a["positions"][0]
    names = lambda items: "、".join(f"{p['symbol']} {p['name']}" for p in items)
    below = [p for p in a["positions"] if p.get("below_ma60")]
    if below:
        out.append({"level": "warn", "term": "ma", "title": "跌破季線",
                    "text": f"{names(below)} 收盤在 {MA_EXIT} 日均線之下。如果當初是看它走勢向上才買，理由已經不在。"})
    losing = [p for p in a["positions"] if p["gain_pct"] is not None and p["gain_pct"] <= LOSS_ALERT]
    if losing:
        out.append({"level": "bad", "term": "stop_loss", "title": "虧損超過 10%",
                    "text": f"{names(losing)}。回頭確認當初買進的理由還在不在。"})
    if a["top_weight"] >= 0.4:
        out.append({"level": "bad", "term": "concentration", "title": "單一持股太重",
                    "text": f"{top['symbol']} {top['name']} 佔了 {a['top_weight']:.0%}。它出事，整個組合就出事。"})
    elif a["effective_n"] < 3:
        out.append({"level": "warn", "term": "concentration", "title": "分散程度偏低",
                    "text": f"雖然持有 {len(a['positions'])} 檔，實際分散效果約等於 {a['effective_n']:.1f} 檔。"})
    else:
        out.append({"level": "good", "term": "concentration", "title": "部位沒有過度集中",
                    "text": f"分散效果約等於 {a['effective_n']:.1f} 檔等權重持股。"})
    ind_name, ind_w = a["industries"][0]
    if ind_w >= 0.6 and len(a["positions"]) > 1 and ind_name not in ("ETF", "其他"):
        out.append({"level": "warn", "term": "concentration", "title": "產業集中",
                    "text": f"{ind_name}佔 {ind_w:.0%}，同產業的壞消息會一起打到。"})
    if a.get("avg_corr", 0) >= 0.7:
        out.append({"level": "warn", "term": "correlation", "title": "持股常常一起漲跌",
                    "text": f"平均相關係數 {a['avg_corr']:.2f}。看起來買了很多檔，大跌時可能全部一起跌。"})
    if a.get("vol", 0) >= 0.35:
        out.append({"level": "warn", "term": "volatility", "title": "波動很大",
                    "text": f"最近一年的年化波動 {a['vol']:.0%}，帳面大幅上下是常態，先確認自己受得了。"})
    if a.get("max_dd", 0) <= -0.3:
        out.append({"level": "bad", "term": "drawdown", "title": "歷史上曾經大幅回落",
                    "text": f"照現在的配置回看（{a['since'][:7]} 起），最深曾從高點跌 {-a['max_dd']:.0%}，"
                            f"以目前市值約是 {-a['max_dd'] * a['total']:,.0f} 元。"})
    return out


# ───────────── 備份檔（桌面版與網頁版通用） ─────────────
def dump_holdings(holdings: list[dict]) -> str:
    rows = [{"symbol": h["symbol"], "shares": h["shares"], "cost": h.get("cost")} for h in holdings]
    return json.dumps({"type": "alphascope-holdings", "holdings": rows}, ensure_ascii=False)


def load_holdings(text: str) -> list[dict]:
    try:
        data = json.loads(text)
        assert data["type"] in ("alphascope-holdings", "alphascope-backup")   # 網頁版的全部備份也能匯入
        out = []
        for h in data["holdings"]:
            symbol, shares = str(h["symbol"]).strip().upper(), float(h["shares"])
            cost = None if h.get("cost") in (None, "") else float(h["cost"])
            assert symbol.isalnum() and 0 < shares < 1e9 and (cost is None or 0 <= cost < 1e6)
            out.append({"symbol": symbol, "shares": shares, "cost": cost or None})
    except (ValueError, KeyError, TypeError, AssertionError) as e:
        raise ValueError("這不是持股備份檔，或內容已損壞") from e
    return out
