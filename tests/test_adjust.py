"""除權息 / 分割調整（data/adjust.py）。"""
import numpy as np

from alphascope.data import adjust


def _series(closes):
    d = [f"2020-01-{i + 1:02d}" for i in range(len(closes))]
    c = np.array(closes, float)
    return d, c.copy(), c * 1.01, c * 0.99, c.copy(), np.full(len(c), 1000.0)


def test_split_factor_scales_history_before_event():
    # 1 拆 4：事件日之前的價格要乘 0.25、成交量要乘 4
    d, o, h, l, c, v = _series([100, 100, 25, 25])
    ao, ah, al, ac, av, cash, applied = adjust.apply_events(d, o, h, l, c, v, [], [(d[2], 0.25)], kind="etf")
    assert np.allclose(ac, [25, 25, 25, 25])
    assert np.allclose(av[:2], 4000) and np.allclose(av[2:], 1000)
    assert applied == [(d[2], 0.25, "event")]


def test_event_on_non_trading_day_maps_to_next_trading_day():
    d, o, h, l, c, v = _series([100, 100, 50, 50])
    _, _, _, ac, *_rest, applied = adjust.apply_events(d, o, h, l, c, v, [], [("2020-01-02T12", 0.5)], kind="etf")
    assert applied[0][0] == d[2]
    assert np.allclose(ac, 50)


def test_gap_detection_only_for_stocks_and_beyond_limit():
    closes = [100] * 6 + [60, 60]          # 一天 -40%：遠超過 10% 漲跌幅 -> 視為減資之類的股數事件
    d, o, h, l, c, v = _series(closes)
    o[6] = 60
    *_x, applied = adjust.apply_events(d, o, h, l, c, v, [], [], kind="stock")
    assert [a[2] for a in applied] == ["gap"]
    *_x, applied_etf = adjust.apply_events(d, o, h, l, c, v, [], [], kind="etf")
    assert applied_etf == []


def test_normal_limit_move_is_not_a_gap():
    closes = [100] * 6 + [90.5, 90]        # -9.5%：在漲跌幅內，是真的下跌
    d, o, h, l, c, v = _series(closes)
    *_x, applied = adjust.apply_events(d, o, h, l, c, v, [], [], kind="stock")
    assert applied == []


def test_cash_dividend_is_rescaled_by_later_split():
    d, o, h, l, c, v = _series([100, 100, 100, 25, 25])
    _, _, _, _, _, cash, _ = adjust.apply_events(d, o, h, l, c, v, [(d[1], 4.0)], [(d[3], 0.25)], kind="etf")
    assert cash == [(d[1], 1.0)]          # 分割前每股 4 元 = 現在每股 1 元


def test_price_limit_changed_2015():
    assert adjust.price_limit("2015-05-29") == 0.07
    assert adjust.price_limit("2015-06-01") == 0.10


def test_parse_dividend_result_kinds():
    rows = [
        {"date": "2024-07-18", "stock_or_cache_dividend": "息", "stock_and_cache_dividend": 4.0,
         "before_price": 100, "after_price": 96},
        {"date": "2023-08-01", "stock_or_cache_dividend": "權息", "stock_and_cache_dividend": 1.5,
         "before_price": 50, "after_price": 45},
    ]
    cash, factor = adjust.parse_dividend_result(rows)
    assert cash == [("2024-07-18", 4.0)]
    assert factor == [("2023-08-01", 0.9)]
