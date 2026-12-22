import numpy as np

from alphascope.analysis import reach


def flat(n=300):
    days = (np.datetime64("2024-01-01") + np.arange(n)).astype(str)
    one = np.full(n, 100.0)
    return {"dates": list(days), "open": one.copy(), "high": one.copy(), "low": one.copy(), "close": one.copy()}


def test_touch_and_take_profit_are_measured_from_next_open():
    h = flat()
    h["high"][105] = 112                     # 第 105 天盤中碰到 +12%
    h["low"][106] = 94                       # 第 106 天盤中跌到 -6%
    w = reach.windows(h, np.array([100, 101]), 15, cost=0.0)
    assert np.allclose(w["best"], 0.12) and np.allclose(w["worst"], -0.06) and np.allclose(w["end"], 0)
    assert np.allclose(w["take"][0], [0.05, 0.10, 0, 0, 0])      # +5%、+10% 有賣到，其他抱到期
    h["open"][105], h["high"][105] = 115, 116                    # 跳空開高：用開盤價成交
    assert np.allclose(reach.windows(h, np.array([100]), 15, 0.0)["take"][0][:2], 0.15)


def test_build_and_lookup():
    rng = np.random.default_rng(1)
    hist, pool = {}, []
    for k in range(12):
        n = 700
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01 + 0.002 * k, n)).clip(-2, 2))
        days = (np.datetime64("2024-01-01") + np.arange(n)).astype(str)
        hist[f"s{k}"] = {"dates": list(days), "open": c, "high": c * 1.01, "low": c * 0.99, "close": c}
        pool += [(f"s{k}", i) for i in range(n)]
    table = reach.build(hist, pool, 0.0058)
    assert set(table["horizons"]) == {"5", "15", "60"} and table["gap_max"] >= table["gap_mean"] >= 0
    for b in filter(None, table["horizons"]["15"]):
        assert b["up"] == sorted(b["up"], reverse=True) and b["down"] == sorted(b["down"], reverse=True)
    d = reach.lookup(table, hist["s3"]["close"])
    assert d["ok"] and [r["days"] for r in d["rows"]] == [5, 15, 60]
    row = d["rows"][1]
    assert row["up"][1]["price"] == d["price"] * 1.10 and row["verdict"] and "不是預測" in d["note"]
    far = d["rows"][0]["up"][-1]                       # 一週內漲 40%：幾乎不可能，畫面顯示「—」
    assert far["rare"] and far["chance"] == "<1%" and reach.chance(0.34) == "34%"
    assert reach.lookup(table, np.ones(5))["ok"] is False and reach.lookup(None, hist["s3"]["close"])["ok"] is False


def test_shipped_table_is_present_and_sane():
    table = reach.load_table()
    assert table and len(table["horizons"]["15"]) == len(reach.VOL_EDGES) - 1
    assert table["gap_max"] < 0.25
    for buckets in table["horizons"].values():
        for b in buckets:
            assert b and b["n"] > 1000 and all(0 <= p <= 1 for p in b["up"] + b["down"])
