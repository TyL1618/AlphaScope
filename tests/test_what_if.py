"""「如果當時買了」：賺賠算法、整批與 0050 對照、網頁版跟 Python 算出來一樣。"""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from alphascope.analysis import tracking as tk
from alphascope.backtest.costs import CostModel
from tools import export_web

WEB = Path(__file__).resolve().parent.parent / "web"


def _hist(start, step=1.0, n=12, dividends=()):
    price = start + step * np.arange(n)
    return {"dates": [f"2026-03-{d:02d}" for d in range(1, n + 1)], "open": price, "close": price + 0.5,
            "volume": np.ones(n), "dividends": list(dividends)}


def _log():
    pick = lambda s, key: {"symbol": s, "name": s, "market": "twse", "price": 1.0, "data_date": "2026-03-08", "list": key, "rules": "v2"}
    return [pick("A", "breakout"), pick("A", "top"), pick("B", "pullback"), pick("C", "breakout"), pick("D", tk.OLD_TREND)]


HIST = {"A": _hist(100), "B": _hist(50, -0.8, dividends=[("2026-03-10", 1.5)]), "C": _hist(30, n=9), "D": _hist(10), tk.BENCH: _hist(80)}


def test_holding_costs_and_dividends():
    cm = CostModel(slippage=0.0)
    got = cm.held(1000, 100, 110, 2.0)                      # 手續費 142、156，證交稅 330，股利 2000
    assert got["paid"] == 100_142 and got["back"] == 110_000 - 156 - 330 + 2000
    assert got["profit"] == got["back"] - got["paid"] and got["rate"] == pytest.approx(got["back"] / got["paid"] - 1)
    assert CostModel().held(100, 50, 60)["profit"] == pytest.approx(CostModel().profit(100, 50, 60))


def test_choice_is_compared_with_the_whole_batch_and_0050():
    b, = tk.batches(tk.evaluate(_log(), HIST, HIST[tk.BENCH]))
    items = tk.what_if_items(b, False)
    assert [i["symbol"] for i in items] == ["A", "B", "C"]                    # 對照組不能勾：當天沒有推薦
    assert [i["symbol"] for i in tk.what_if_items(b, True)] == ["A"]          # 簡易版只給推薦排行那幾檔
    r = tk.what_if(b, items, {"A": (108.0, 100), "B": (44.0, 200)}, 4, CostModel())
    assert set(r["rows"]) == {"A", "B"} and r["paid"] == pytest.approx(sum(x["paid"] for x in r["rows"].values()))
    assert r["batch_count"] == 2 and r["batch"] == pytest.approx(np.mean([i["path"][3] for i in items if len(i["path"]) >= 4]))
    assert r["market"] == b["market"][3]
    assert tk.what_if(b, items, {"C": (38.0, 100)}, 4, CostModel())["rate"] is None      # C 停牌，第 4 天沒有價格
    assert tk.what_if(b, items, {"A": (0, 100), "B": (44.0, 0)}, 1, CostModel())["rows"] == {}


def test_web_gives_the_same_answer():
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    t = export_web.build_tracking(_log(), fetch=lambda syms: {s: HIST[s] for s in syms})
    choice = {"A": (108.0, 100), "B": (43.21, 2000), "C": (38.0, 7)}
    src = (WEB / "whatif.js").read_text(encoding="utf-8")
    code = src[src.index("function heldResult("):src.index("function whatIfCard(")]
    script = ("const getSettings = () => ({discount: 10, min_fee: 20, odd_min_fee: 1, slippage: 0.05});" + code +
              f"const b = {json.dumps(t['batches'][0])}, c = {json.dumps({s: {'price': p, 'shares': n} for s, (p, n) in choice.items()})};"
              "const out = [1, 4].map((n) => whatIf(b, whatIfItems(b, false), c, n));"
              "console.log(JSON.stringify([out, whatIfItems(b, true).map((i) => i.symbol)]));")
    web, lite = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    b, = tk.batches(tk.evaluate(_log(), HIST, HIST[tk.BENCH]))
    assert lite == ["A"]
    for n, got in zip((1, 4), web):
        want = tk.what_if(b, tk.what_if_items(b, False), choice, n, CostModel())
        assert set(got["rows"]) == set(want["rows"]) and got["batch_count"] == want["batch_count"]
        for k in ("paid", "back", "profit"):
            assert got[k] == pytest.approx(want[k], abs=0.02)
        for k in ("rate", "batch", "market"):
            assert got[k] == pytest.approx(want[k], abs=2e-5)


def test_exported_items_have_what_the_page_needs():
    t = export_web.build_tracking(_log(), fetch=lambda syms: {s: HIST[s] for s in syms})
    a, b = t["batches"][0]["items"][:2]
    assert a["top"] is True and b["top"] is False and "held" not in a and "lists" not in a
    assert a["entry"] == 108 and a["close"] == [108.5, 109.5, 110.5, 111.5] and "cash" not in a
    assert b["cash"] == [0, 1.5, 1.5, 1.5] and t["what_if"]["shares"] == tk.WHAT_IF_SHARES


def test_desktop_card_updates_with_the_choice():
    pytest.importorskip("PyQt6")
    from types import SimpleNamespace

    from PyQt6.QtWidgets import QApplication
    global APP
    APP = QApplication.instance() or QApplication([])            # 要一直留著，不然後面的視窗測試會壞掉
    from alphascope.ui.pages.whatif_card import WhatIfCard
    ctx = SimpleNamespace(costs=CostModel)
    batches = tk.batches(tk.evaluate(_log(), HIST, HIST[tk.BENCH]))
    card = WhatIfCard(ctx)
    card.set_batches(batches)
    assert set(card.fields) == {"A", "B", "C"} and card.day_box.currentData() == 4
    assert set(card.result["rows"]) == {"A", "B"} and "第 4 個交易日" in card.day_box.currentText()
    card.fields["B"][0].setChecked(False)
    card.fields["A"][1].setValue(100.0)
    card.all_shares.setValue(10)
    want = CostModel().held(10, 100.0, 111.5)
    assert card.result["profit"] == pytest.approx(want["profit"]) and f"{want['rate']:+.1%}" in card.total.text()
    assert card.grid.item(1, 5).text() == "" and card.grid.item(0, 5).text() == f"{want['profit']:+,.0f} 元"
    card.set_batches(batches)                                      # 重新整理：改過的都還在
    assert card.result["profit"] == pytest.approx(want["profit"]) and not card.fields["B"][0].isChecked()
    card.day_box.setCurrentIndex(3)                                # 抱 1 天
    assert card.result["rows"]["A"]["back"] == pytest.approx(CostModel().held(10, 100.0, 108.5)["back"])
    card._select_all(False)
    assert "先勾" in card.total.text()
    lite = WhatIfCard(ctx, lite=True)
    lite.set_batches(batches)
    assert set(lite.fields) == {"A"}
    lite.set_batches([])
    assert not lite.grid.isEnabled() and "還沒有紀錄" in lite.intro.text()
    for w in (card, lite):
        w.deleteLater()
    APP.processEvents()
