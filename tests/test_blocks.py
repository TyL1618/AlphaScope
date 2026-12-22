import numpy as np
import pytest

from alphascope.backtest import blocks, guards, lab
from alphascope.backtest.costs import CostModel
from alphascope.data.prices import PriceData


def prices(close):
    close = np.asarray(close, float)
    days = (np.datetime64("2000-01-01") + np.arange(len(close))).astype(str)
    return PriceData("T", days, close, close * 1.01, close * 0.99, close, np.full(len(close), 1e6))


def walk(n=800, seed=5):
    return 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0.0004, 0.015, n)))


def test_every_block_is_usable_and_never_peeks():
    full = walk()
    for kind in blocks.BLOCKS:
        st = blocks.make({"entry": [{"type": kind}]})
        a = st.signal(prices(full))
        b = st.signal(prices(full[:600]))
        assert np.array_equal(a[:600], b), kind              # 後面的資料不能改變前面的訊號
        assert blocks.sentence(blocks.clean({"entry": [{"type": kind}]})["entry"][0])


def test_stop_and_target_exit_then_wait_for_rearm():
    up = prices(np.concatenate([np.full(30, 100.0), np.linspace(100, 200, 60)]))
    spec = {"entry": [{"type": "close_above_ma", "params": {"n": 20}}], "take_profit": 20}
    pos = blocks.make(spec).signal(up)
    assert pos.any() and pos[-1] == 0
    assert int((np.diff(pos) == 1).sum()) == 1               # 停利後條件一直成立，不會馬上買回
    down = prices(np.concatenate([np.full(30, 100.0), [101, 101], np.linspace(90, 60, 20)]))
    held = blocks.make({**spec, "take_profit": 0, "stop_loss": 5}).signal(down)
    assert held[31] == 1 and held[32] == 0


def test_clean_rejects_bad_input_and_clamps():
    for bad in ({}, {"entry": []}, {"entry": [{"type": "nope"}]}, None,
                {"entry": [{"type": "ma_above", "params": {"fast": 100, "slow": 50}}]},
                {"entry": [{"type": "macd_up"}] * 7}):
        with pytest.raises(ValueError):
            blocks.clean(bad)
    s = blocks.clean({"entry": [{"type": "rsi_below", "params": {"n": 999, "x": "abc"}}], "stop_loss": -5})
    assert s["entry"][0]["params"] == {"n": 40, "x": 30} and s["stop_loss"] == 0
    assert not guards.valid_params({"entry0_fast": 60, "entry0_slow": 20})


@pytest.mark.parametrize("spec", blocks.PRESETS, ids=lambda s: s["name"])
def test_presets_run_through_the_lab(spec):
    st = blocks.make(spec)
    res = lab.run(prices(walk(1500)), st, {}, "1990-01-01", 100_000, CostModel(), "stock")
    assert res["warnings"] and res["sens"] is not None and res["summary"]["end_value"] > 0
    assert spec["name"] == st.name and "進場" in st.logic
