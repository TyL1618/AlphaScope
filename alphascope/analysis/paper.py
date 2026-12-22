"""紙上交易（模擬下單）＋交易日記。純函式，只依賴 numpy：桌面版與網頁版共用。

帳戶是一個可直接存成 JSON 的 dict（桌面版存 userdata.db、網頁版存瀏覽器，匯出檔兩邊通用）。
不偷看未來：09:00 前下的單用當天開盤價成交，之後下的用下一個交易日開盤價；成交紀錄不能修改，只能補寫檢討。
價格輸入是「股數調整後」的日 K（PriceData），這裡換回當天的實際價格，分割 / 配股另外反映在持股股數上。
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np

from alphascope.backtest.costs import CostModel

VERSION = 1
DEFAULT_CASH = 1_000_000
MARKET_OPEN = "09:00"
MOODS = ("照原定計畫", "冷靜分析過", "興奮、怕錯過", "害怕、想趕快跑", "想把虧的賺回來", "聽別人說的")
CURVE_POINTS = 300


# ───────────── 帳戶 ─────────────
def new_account(cash: float = DEFAULT_CASH, now: str = "") -> dict:
    cash = float(cash)
    if not 10_000 <= cash <= 100_000_000:
        raise ValueError("起始資金請設在 1 萬到 1 億之間")
    return {"version": VERSION, "cash0": cash, "created": now[:16], "next_id": 1, "orders": []}


def load(text: str) -> dict:
    """讀匯出檔 / 儲存內容；格式不對丟 ValueError。"""
    try:
        s = json.loads(text)
        if s.get("type") == "alphascope-backup":                  # 網頁版的全部備份：取出裡面的模擬帳戶
            s = json.loads(s["paper"])
        assert s["version"] == VERSION and float(s["cash0"]) > 0 and isinstance(s["orders"], list)
        for o in s["orders"]:
            assert o["side"] in ("buy", "sell") and int(o["shares"]) > 0 and str(o["symbol"]) and str(o["placed"])
            assert o["status"] in ("pending", "filled", "rejected", "cancelled")
            assert o["status"] != "filled" or (o["fill"]["date"] and float(o["fill"]["price"]) > 0)
    except (ValueError, KeyError, TypeError, AttributeError, AssertionError) as e:
        raise ValueError("這不是模擬交易的備份檔，或內容已損壞") from e
    s["next_id"] = max([int(o["id"]) for o in s["orders"]], default=0) + 1
    return s


def dump(state: dict) -> str:
    return json.dumps(state, ensure_ascii=False, separators=(",", ":"))


def symbols(state: dict) -> list[str]:
    """需要股價的代號（掛單中或有成交過的）。"""
    return sorted({o["symbol"] for o in state["orders"] if o["status"] in ("pending", "filled")})


def _find(state: dict, order_id: int) -> dict:
    for o in state["orders"]:
        if o["id"] == order_id:
            return o
    raise ValueError("找不到這筆委託")


def place(state: dict, *, symbol: str, name: str, kind: str, side: str, shares: int, ref_price: float,
          reason: str, mood: str, now: str, costs: CostModel, prices: dict) -> dict:
    """新增一筆委託（直接改 state 並回傳該筆）。ref_price 是目前最後收盤價，只用來先擋明顯不足的現金。"""
    shares = int(shares)
    if side not in ("buy", "sell"):
        raise ValueError("只能買進或賣出")
    if shares < 1:
        raise ValueError("股數至少 1 股（1 張 = 1000 股）")
    if not reason.strip():
        raise ValueError("寫一句理由再下單：之後檢討時，才知道當初在想什麼")
    acct = _replay(state, prices)
    pending = [o for o in state["orders"] if o["status"] == "pending"]
    if side == "buy":
        def need(n, px):
            gross = costs.buy_price(px) * n
            return gross + costs.fee(gross, n)
        free = acct["cash"] - sum(need(o["shares"], o["ref_price"]) for o in pending if o["side"] == "buy")
        total = need(shares, ref_price)
        if total > free:
            raise ValueError(f"可用現金不足：這筆大約要 {total:,.0f} 元，可用 {max(free, 0):,.0f} 元")
    else:
        held = acct["holdings"].get(symbol, {}).get("shares", 0)
        free = held - sum(o["shares"] for o in pending if o["side"] == "sell" and o["symbol"] == symbol)
        if shares > free + 1e-9:
            raise ValueError(f"可賣股數不足：目前可賣 {max(free, 0):,.0f} 股（不能放空）")
    order = {"id": state["next_id"], "symbol": symbol, "name": name, "kind": kind, "side": side, "shares": shares,
             "placed": now[:16], "ref_price": float(ref_price), "reason": reason.strip(), "mood": mood,
             "review": "", "status": "pending", "fill": None, "note": ""}
    state["next_id"] += 1
    state["orders"].append(order)
    return order


def cancel(state: dict, order_id: int) -> None:
    o = _find(state, order_id)
    if o["status"] != "pending":
        raise ValueError("只有還沒成交的委託可以取消")
    o["status"] = "cancelled"


def set_review(state: dict, order_id: int, text: str) -> None:
    _find(state, order_id)["review"] = text.strip()


# ───────────── 成交 ─────────────
def eligible_date(placed: str) -> str:
    """最早可以成交的日期。"""
    day, clock = placed[:10], placed[11:16]
    if clock and clock < MARKET_OPEN:
        return day
    return (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()


def _mult(pd, date: str) -> float:
    """date 當天的「調整後價格 ÷ 實際價格」：之後發生的股數事件連乘。"""
    m = 1.0
    for ev in pd.splits:
        if ev[0] > date:
            m *= ev[1]
    return m


def settle(state: dict, prices: dict, costs: CostModel) -> int:
    """把已經等得到開盤價的掛單成交（直接改 state），回傳這次處理的筆數。"""
    done = 0
    while True:
        ready = []
        for o in state["orders"]:
            pd = prices.get(o["symbol"])
            if o["status"] != "pending" or pd is None or pd.empty:
                continue
            i = int(np.searchsorted(pd.dates.astype(str), eligible_date(o["placed"])))
            if i < len(pd) and pd.open[i] > 0:
                ready.append((str(pd.dates[i]), o["side"] == "buy", o["id"], o, pd, i))
        if not ready:
            return done
        date, _b, _i, order, pd, i = min(ready, key=lambda r: r[:3])
        raw = float(pd.open[i]) / _mult(pd, date)
        acct = _replay(state, prices, upto=date)
        n = order["shares"]
        price = costs.buy_price(raw) if order["side"] == "buy" else costs.sell_price(raw)
        amount = price * n
        fee = costs.fee(amount, n)
        tax = costs.tax(amount, order["kind"]) if order["side"] == "sell" else 0.0
        if order["side"] == "buy" and amount + fee > acct["cash"] + 1e-6:
            order["status"], order["note"] = "rejected", f"{date} 開盤 {raw:,.2f}，現金不足，沒有成交"
        elif order["side"] == "sell" and n > acct["holdings"].get(order["symbol"], {}).get("shares", 0) + 1e-6:
            order["status"], order["note"] = "rejected", f"{date} 持股不足，沒有成交"
        else:
            order["status"] = "filled"
            order["fill"] = {"date": date, "price": round(price, 4), "fee": fee, "tax": tax}
        done += 1


def _events(state: dict, prices: dict) -> list[tuple]:
    """(日期, 順序, id, 種類, 內容)。同一天：股數事件 -> 除息 -> 賣出 -> 買進。"""
    out = []
    fills = [o for o in state["orders"] if o["status"] == "filled"]
    first = {}
    for o in fills:
        d = o["fill"]["date"]
        first[o["symbol"]] = min(d, first.get(o["symbol"], d))
        out.append((d, 2 if o["side"] == "sell" else 3, o["id"], "fill", o))
    for sym, start in first.items():
        pd = prices.get(sym)
        if pd is None:
            continue
        for ev in pd.splits:
            if ev[0] > start:
                out.append((ev[0], 0, 0, "split", (sym, ev[1])))
        for date, amount in pd.dividends:
            if date > start:
                out.append((date, 1, 0, "dividend", (sym, amount / _mult(pd, date))))
    out.sort(key=lambda e: e[:3])
    return out


def _apply(acct: dict, event: tuple) -> None:
    date, _rank, _id, what, data = event
    hold = acct["holdings"]
    if what == "split":
        sym, f = data
        if sym in hold and f > 0:
            hold[sym]["shares"] = round(hold[sym]["shares"] / f, 4)
    elif what == "dividend":
        sym, per_share = data
        if sym in hold:
            got = hold[sym]["shares"] * per_share
            acct["cash"] += got
            acct["dividends"] += got
            hold[sym]["income"] += got
    else:
        o, f, sym = data, data["fill"], data["symbol"]
        amount = f["price"] * o["shares"]
        acct["fees"] += f["fee"] + f["tax"]
        if o["side"] == "buy":
            acct["cash"] -= amount + f["fee"]
            h = hold.setdefault(sym, {"shares": 0.0, "cost": 0.0, "income": 0.0, "since": date, "name": o["name"]})
            h["shares"] += o["shares"]
            h["cost"] += amount + f["fee"]
            return
        h = hold.get(sym)
        if not h or h["shares"] <= 0:
            return
        part = min(1.0, o["shares"] / h["shares"])
        net = amount - f["fee"] - f["tax"]
        cost, income = h["cost"] * part, h["income"] * part
        acct["cash"] += net
        acct["closed"].append({"id": o["id"], "symbol": sym, "name": o["name"], "buy_date": h["since"],
                               "sell_date": date, "gain": net + income - cost,
                               "ret": (net + income) / cost - 1 if cost > 0 else 0.0})
        h["shares"] = round(h["shares"] - o["shares"], 4)
        h["cost"] -= cost
        h["income"] -= income
        if h["shares"] <= 1e-6:
            del hold[sym]


def _empty(state: dict) -> dict:
    return {"cash": float(state["cash0"]), "holdings": {}, "closed": [], "dividends": 0.0, "fees": 0.0}


def _replay(state: dict, prices: dict, upto: str = "9999") -> dict:
    acct = _empty(state)
    for ev in _events(state, prices):
        if ev[0] > upto:
            break
        _apply(acct, ev)
    return acct


# ───────────── 報告 ─────────────
def _index_return(bench, buy: str, sell: str | None = None) -> float | None:
    """同一段期間買大盤：buy 日開盤 -> sell 日開盤（還沒賣就算到最後收盤）。"""
    if bench is None or bench.empty:
        return None
    d = bench.dates.astype(str)
    a = int(np.searchsorted(d, buy))
    if a >= len(d) or not bench.open[a] > 0:
        return None
    if sell is None:
        return float(bench.close[-1] / bench.open[a] - 1)
    b = int(np.searchsorted(d, sell))
    return float(bench.open[b] / bench.open[a] - 1) if b < len(d) else None


def _curve(state: dict, prices: dict, bench, since: str) -> dict:
    """每天的帳戶總值，以及「同一天把全部起始資金買大盤」的對照。"""
    series = {s: {str(d): float(c) / _mult(pd, str(d)) for d, c in zip(pd.dates, pd.close)}
              for s, pd in prices.items() if pd is not None}
    days = sorted({d for table in series.values() for d in table if d >= since})
    events, acct, k, last, dates, equity = _events(state, prices), _empty(state), 0, {}, [], []
    for day in days:
        while k < len(events) and events[k][0] <= day:
            _apply(acct, events[k])
            k += 1
        value = acct["cash"]
        for sym, h in acct["holdings"].items():
            if day in series.get(sym, {}):
                last[sym] = series[sym][day]
            value += h["shares"] * last.get(sym, h["cost"] / h["shares"])
        dates.append(day)
        equity.append(value)
    index = []
    if bench is not None and not bench.empty and dates:
        d = bench.dates.astype(str)
        a = int(np.searchsorted(d, since))
        if a < len(d) and bench.open[a] > 0:
            for day in dates:
                j = int(np.searchsorted(d, day, side="right")) - 1
                index.append(float(state["cash0"] * bench.close[max(j, a)] / bench.open[a]))
    if len(dates) > CURVE_POINTS:
        keep = np.unique(np.linspace(0, len(dates) - 1, CURVE_POINTS).astype(int))
        dates = [dates[i] for i in keep]
        equity = [equity[i] for i in keep]
        index = [index[i] for i in keep] if index else []
    return {"dates": dates, "equity": equity, "index": index}


def report(state: dict, prices: dict, bench=None) -> dict:
    acct = _replay(state, prices)
    positions = []
    for sym, h in acct["holdings"].items():
        pd = prices.get(sym)
        price = float(pd.close[-1]) if pd is not None and not pd.empty else h["cost"] / h["shares"]
        value = price * h["shares"]
        ret = (value + h["income"]) / h["cost"] - 1 if h["cost"] > 0 else 0.0
        idx = _index_return(bench, h["since"])
        positions.append({"symbol": sym, "name": h["name"], "shares": h["shares"], "avg_cost": h["cost"] / h["shares"],
                          "price": price, "value": value, "gain": value + h["income"] - h["cost"], "gain_pct": ret,
                          "since": h["since"], "excess": None if idx is None else ret - idx})
    positions.sort(key=lambda p: -p["value"])
    closed = {c["id"]: c for c in acct["closed"]}
    for c in closed.values():
        idx = _index_return(bench, c["buy_date"], c["sell_date"])
        c["excess"] = None if idx is None else c["ret"] - idx

    equity = acct["cash"] + sum(p["value"] for p in positions)
    filled = [o for o in state["orders"] if o["status"] == "filled"]
    since = min((o["fill"]["date"] for o in filled), default="")
    idx = _index_return(bench, since) if since else None
    results = list(closed.values())
    stats = {"closed": len(results), "fees": acct["fees"], "dividends": acct["dividends"]}
    by_mood = []
    if results:
        ex = [c["excess"] for c in results if c["excess"] is not None]
        stats.update(wins=sum(c["gain"] > 0 for c in results),
                     avg_return=float(np.mean([c["ret"] for c in results])),
                     avg_excess=float(np.mean(ex)) if ex else None)
        moods = {o["id"]: o["mood"] for o in state["orders"]}
        for mood in MOODS:
            rows = [c for c in results if moods.get(c["id"]) == mood]
            if rows:
                by_mood.append({"mood": mood, "n": len(rows), "wins": sum(c["gain"] > 0 for c in rows),
                                "avg_return": float(np.mean([c["ret"] for c in rows]))})
    history = [{**o, "result": closed.get(o["id"])} for o in reversed(state["orders"])]
    return {"cash0": state["cash0"], "cash": acct["cash"], "equity": equity, "gain": equity - state["cash0"],
            "return": equity / state["cash0"] - 1, "since": since, "index_return": idx, "positions": positions,
            "pending": [o for o in state["orders"] if o["status"] == "pending"], "history": history,
            "stats": stats, "by_mood": by_mood,
            "curve": _curve(state, prices, bench, since) if since else {"dates": [], "equity": [], "index": []}}
