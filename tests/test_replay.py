"""歷史回算：交易算法、不偷看未來、顯示內容。不連網。"""
import datetime as dt

import numpy as np
import pytest

from alphascope.analysis import replay, screener
from alphascope.analysis.tracking import ROUND_TRIP_COST


def hist(close, volume=None, start=dt.date(2023, 1, 2)):
    c = np.asarray(close, float)
    days, d = [], start
    while len(days) < len(c):
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += dt.timedelta(days=1)
    return {"dates": days, "open": c.copy(), "close": c, "volume": np.asarray(volume if volume is not None else np.full(len(c), 1e6), float)}


def test_trade_buys_next_open_and_charges_cost():
    h = hist([100, 101, 102, 103, 104, 105])
    r, sold, stopped = replay.trade(h, 0, 3)
    assert r == pytest.approx(103 / 101 - 1 - ROUND_TRIP_COST) and sold == h["dates"][3] and not stopped
    assert replay.trade(h, 3, 3) is None                       # 還沒到期


def test_stop_exits_next_open_after_close_breaks_level():
    h = hist([100, 100, 95, 92, 99, 110])
    r, sold, stopped = replay.trade(h, 0, 5, stop=96)
    assert stopped and sold == h["dates"][3] and r == pytest.approx(92 / 100 - 1 - ROUND_TRIP_COST)


def test_unadjusted_split_is_thrown_out():
    assert replay.trade(hist([100, 100, 25, 26]), 0, 3) is None


def test_no_lookahead():
    """後面的價格改掉，之前的上榜紀錄一筆都不能變。"""
    rng = np.random.default_rng(5)
    make = lambda: 100 * np.exp(np.cumsum(rng.normal(0.001, 0.015, 400)))
    a = {f"{i}": hist(make(), rng.integers(1, 6, 400) * 1e6) for i in range(1000, 1012)}
    days = a["1000"]["dates"][150:300]
    periods = [(a["1000"]["dates"][100], list(a))]
    events, pool = replay.signals(periods, a, days)
    b = {k: {**v, "close": v["close"].copy(), "volume": v["volume"].copy()} for k, v in a.items()}
    for v in b.values():
        v["close"][300:] *= 3
        v["volume"][300:] *= 9
    assert events and replay.signals(periods, b, days) == (events, pool)


def test_universe_only_applies_after_its_date():
    h = {"1000": hist(np.linspace(100, 200, 300))}
    days = h["1000"]["dates"]
    _events, pool = replay.signals([(days[200], ["1000"])], h, days[150:260])
    assert pool and min(i for _s, i in pool) == 201


def test_bundled_history_is_complete():
    history = replay.load_history()
    assert history, "先跑 python tools/backtest_picks.py"
    for key in screener.LISTS:
        s = replay.summary(history, key)
        assert [r[0] for r in s["rows"]] == ["5 天", "20 天", "60 天"] and s["verdict"] and len(s["stops"]) == 2
        assert all(len(r) == len(s["columns"]) for r in s["rows"])
    assert replay.headline(history).startswith("要抱多久")


def test_missing_history_is_not_invented(tmp_path):
    assert replay.load_history(tmp_path / "none.json") is None
    assert replay.summary(None, "trend") is None
    assert "沒有歷史回算資料" in replay.headline(None)


def test_every_list_has_a_plan():
    f = {"close": 110.0, "ma60": 100.0, "ma120": 90.0, "prior_high60": 108.0}
    for key in screener.LISTS:
        p = screener.plan(key, f)
        assert p["watch"] and p["exit_price"] < f["close"] and "收盤跌破" in p["exit"]
