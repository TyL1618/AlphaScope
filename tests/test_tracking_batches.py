"""逐批紀錄：自訂天數、目前漲跌、哪天到期。"""
import numpy as np
import pytest

from alphascope.analysis import tracking as tk


def _hist(start=100.0, n=12):
    price = np.arange(start, start + n)
    return {"dates": [f"2026-03-{d:02d}" for d in range(1, n + 1)], "open": price, "close": price + 0.5,
            "volume": np.ones(n)}


def _pick(symbol, day, key="pullback", rules="v2"):
    return {"symbol": symbol, "name": symbol, "price": 1.0, "data_date": day, "list": key, "rules": rules}


def test_every_day_matches_the_official_calculation():
    h = {**_hist(), "dividends": [("2026-03-04", 9.0), ("2026-03-05", 2.0), ("2026-03-12", 1.0)]}   # 3/4 是進場當天
    p = tk.path("2026-03-03", h)
    assert len(p) == 9 and p[0] == pytest.approx(103.5 / 103 - 1)
    assert p[1] == pytest.approx((104.5 + 2) / 103 - 1) and p[8] == pytest.approx((111.5 + 3) / 103 - 1)
    assert [tk.outcome("2026-03-03", h, n) for n in (1, 5, 9, 10)] == [p[0], p[4], p[8], None]
    assert tk.path("2026-03-12", h) == []


def test_fake_bar_on_a_closed_day_is_not_counted():
    h = _hist()
    dates = h["dates"][:5] + ["2026-03-05x"] + h["dates"][5:]
    add = lambda a, x: np.insert(a, 5, x)
    fake = {"dates": dates, "open": add(h["open"], h["close"][4]), "close": add(h["close"], h["close"][4]),
            "volume": add(h["volume"], 0)}
    assert tk.path("2026-03-03", fake) == tk.path("2026-03-03", h)
    real = {**fake, "close": add(h["close"], 90.0)}                       # 價格有變就不是照抄的，不能丟
    assert len(tk.path("2026-03-03", real)) == 10


def test_batches_list_each_stock_once_and_keep_old_rule_out_of_the_mean():
    hist = {"A": _hist(100), "B": _hist(50), "C": _hist(10)}
    picks = [_pick("C", "2026-03-08", tk.OLD_TREND, "v1"), _pick("A", "2026-03-08"), _pick("A", "2026-03-08", "breakout"),
             _pick("B", "2026-03-08"), _pick("A", "2026-03-12")]
    new, old = tk.batches(tk.evaluate(picks, hist, _hist(80)))
    assert (new["date"], new["days"], new["mean"]) == ("2026-03-12", 0, [])          # 還沒買進
    assert [(i["symbol"], i["old"]) for i in old["items"]] == [("A", False), ("B", False), ("C", True)]
    a, b = old["items"][0]["path"], old["items"][1]["path"]
    assert old["days"] == 4 and old["mean"] == pytest.approx([(x + y) / 2 for x, y in zip(a, b)])
    assert a[0] == pytest.approx(108.5 / 108 - 1 - tk.ROUND_TRIP_COST) and old["market"][0] == pytest.approx(88.5 / 88 - 1)


def test_old_rule_counts_when_it_was_the_real_list_that_day():
    """12-22 當天推薦的就是舊規則挑的，全部賠錢；排除掉會讓平均看起來比實際好。"""
    hist = {"A": _hist(100), "B": _hist(50)}
    b, = tk.batches(tk.evaluate([_pick("A", "2026-03-08", "trend", "v1"), _pick("B", "2026-03-08", "breakout")], hist, _hist(80)))
    assert [i["old"] for i in b["items"]] == [False, False]
    assert b["mean"][0] == pytest.approx(sum(i["path"][0] for i in b["items"]) / 2)
    both = [_pick("A", "2026-03-08", tk.OLD_TREND, "v1"), _pick("A", "2026-03-08", "breakout")]      # 新舊都挑到：算名單
    assert tk.batches(tk.evaluate(both, hist, _hist(80)))[0]["items"][0]["old"] is False


def test_price_before_the_close_never_enters_the_official_numbers():
    picks = [_pick("A", "2026-03-07"), _pick("A", "2026-03-06")]                # 到 3/12 分別是第 5、第 6 天
    live, done = (tk.evaluate(picks, {"A": _hist()}, _hist(80), d) for d in ("2026-03-12", ""))
    assert [r["r5"] is None for r in live] == [True, False] and [r["r5"] is None for r in done] == [False, False]
    assert live[0]["x5"] is None and len(live[0]["path"]) == 5                    # 「目前」照樣看得到
    assert live[1]["r5"] == done[1]["r5"]
    assert [s["n"] for s in tk.summarize(live)] == [1] and [s["n"] for s in tk.summarize(done)] == [2]


def test_batches_keep_enough_days_to_see_the_60_day_result():
    rows = [{**_pick("A", f"d{i:03d}"), "path": [], "market": []} for i in range(100)]
    got = tk.batches(rows)
    assert len(got) == tk.BATCHES > max(tk.HORIZONS) and got[0]["date"] == "d099"


def test_due_date_skips_holidays_and_marks_unknown_years():
    days = tk.upcoming("2026-12-28", ["2026-12-25", "2027-01-01"], 300)
    assert days[:5] == ["12/29", "12/30", "12/31", "1/4", "1/5"]
    assert next(d for d in days if d.startswith("約")) == "約 1/3"          # 2028 年還沒公布
    batch = {"days": 2}                                                       # 12-23 的名單：12/24、12/28 已過
    assert [tk.due(batch, n, days) for n in (2, 3, 5)] == ["—", "12/29 後", "12/31 後"]
    assert tk.upcoming("2026-12-28", [], 1) == ["約 12/29"]
