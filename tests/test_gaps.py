"""Yahoo 某一檔某天是空值（2026-12-29 的 0050）：比較要照開市日對齊，能補就補，補不到就空著。"""
import numpy as np
import pytest

from alphascope import daily
from alphascope.analysis import tracking as tk
from alphascope.data.net import NetError

DAYS = [f"2026-03-{d:02d}" for d in range(1, 13)]


def _hist(start, skip=()):
    keep = [i for i, d in enumerate(DAYS) if d not in skip]
    price = start + np.arange(len(DAYS), dtype=float)[keep]
    return {"dates": [DAYS[i] for i in keep], "open": price, "close": price + 0.5, "volume": np.ones(len(keep)), "dividends": []}


def _hists(skip=()):
    return {"A": _hist(100), "B": _hist(50), "C": _hist(30), tk.BENCH: _hist(80, skip)}


def _pick(day="2026-03-05"):
    return {"symbol": "A", "name": "A", "market": "twse", "price": 1.0, "data_date": day, "list": "trend", "rules": "v2"}


def test_missing_day_does_not_shift_the_market():
    full, gap = _hists(), _hists(skip=("2026-03-08",))
    good, bad = (tk.evaluate([_pick()], h, h[tk.BENCH])[0] for h in (full, gap))
    assert good["market"][2] is not None and bad["market"][2] is None
    assert [v for i, v in enumerate(bad["market"]) if i != 2] == [v for i, v in enumerate(good["market"]) if i != 2]
    assert bad["x5"] == good["x5"]                                     # 第 5 天不受中間缺一天影響
    first = _hists(skip=("2026-03-06",))
    row = tk.evaluate([_pick()], first, first[tk.BENCH])[0]
    assert set(row["market"]) == {None} and row["x5"] is None and row["r5"] == good["r5"]      # 買進那天就缺：不能比


def _finmind(close_shift=0.0):
    def get(dataset, sid, start, token=None):
        h = _hist(80)
        return [{"date": d, "open": o, "max": c, "min": o, "close": c + close_shift, "Trading_Volume": 5}
                for d, o, c in zip(h["dates"], h["open"], h["close"]) if d >= start]
    return get


def test_gap_is_filled_from_the_second_source():
    h, want = _hists(skip=("2026-03-08",)), _hists()[tk.BENCH]
    assert daily.fill_gaps(h, "2026-03-05", prices=_finmind()) == 1
    assert h[tk.BENCH]["dates"] == want["dates"] and np.array_equal(h[tk.BENCH]["close"], want["close"])
    assert daily.fill_gaps(h, "2026-03-05", prices=_finmind()) == 0


def test_gap_stays_when_the_second_source_disagrees_or_fails():
    def broken(*a, **k):
        raise NetError("連線失敗")

    for prices in (_finmind(close_shift=-40), broken):                    # 價格對不上：可能剛分割，不能混用
        h = _hists(skip=("2026-03-08",))
        assert daily.fill_gaps(h, "2026-03-05", prices=prices) == 0 and "2026-03-08" not in h[tk.BENCH]["dates"]
    called = []
    daily.fill_gaps(_hists(skip=("2026-03-03",)), "2026-03-05", prices=lambda *a, **k: called.append(a))
    assert called == []                                                   # 名單之前的缺日跟績效無關


def test_calendar_needs_enough_stocks():
    assert tk.calendar({"A": _hist(1), "B": _hist(1)}) == [] and tk.calendar(_hists(skip=("2026-03-08",))) == DAYS
