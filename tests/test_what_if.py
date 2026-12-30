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
    assert card.grid.item(1, 6).text() == "" and card.grid.item(0, 6).text() == f"{want['profit']:+,.0f} 元"
    card.set_batches(batches)                                      # 重新整理：改過的都還在
    assert card.result["profit"] == pytest.approx(want["profit"]) and not card.fields["B"][0].isChecked()
    card.day_box.setCurrentIndex(3)                                # 抱 1 天
    assert card.result["rows"]["A"]["back"] == pytest.approx(CostModel().held(10, 100.0, 108.5)["back"])
    card.mode.setCurrentIndex(1)                                    # 用金額：含手續費不超過、再多 1 股就超過
    card.all_money.setValue(1000)
    n, cm = card.fields["A"][2].value(), CostModel()
    assert cm.held(n, 100.0, 1)["paid"] <= 1000 < cm.held(n + 1, 100.0, 1)["paid"]
    card.fields["A"][1].setValue(199.0)
    assert card.fields["A"][2].value() == 5                         # 1,000 元買 199 元的股票：5 股
    card.fields["C"][0].setChecked(False)
    card.all_money.setValue(100)
    assert card.fields["A"][2].value() == 0 and "買不到" in card.total.text() and card.grid.item(0, 6).text() == "買不到 1 股"
    card.mode.setCurrentIndex(0)
    assert card.fields["A"][2].value() == 10                        # 換回股數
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


def _ranked_log():
    row = lambda s, key, **kw: {"symbol": s, "name": s, "market": "twse", "price": 1.0, "data_date": "2026-03-08", "list": key, "rules": "v2", **kw}
    return [row("C", "breakout"), row("A", "breakout"), row("B", "pullback"), row("B", "top"), row("A", "top"), row("D", tk.OLD_TREND)]


def test_rank_comes_from_the_order_of_the_day_and_gaps_are_not_guessed():
    b, = tk.batches(tk.evaluate(_ranked_log(), HIST, HIST[tk.BENCH]))
    items = tk.what_if_items(b, False)
    assert [(i["symbol"], i["rank"]) for i in items] == [("B", 1), ("A", 2), ("C", None)]      # 照名次排，沒存的放最後
    assert [tk.rank_text(i["rank"], True) for i in items] == ["第 1 名", "第 2 名", "5 名外"]
    assert tk.RANK_PART in tk.rank_note(items) and tk.RANK_PART not in tk.rank_note(items[:2])
    none, = tk.batches(tk.evaluate([r for r in _ranked_log() if r["list"] != "top"], HIST, HIST[tk.BENCH]))
    assert tk.rank_note(tk.what_if_items(none, True)) == tk.RANK_NONE


def test_old_ranks_are_filled_only_when_the_record_matches_that_day():
    pool = lambda **ranks: {"data_date": "2026-03-08", "pool": [{"id": s, "rank": n} for s, n in ranks.items()]}
    log = _ranked_log()
    assert tk.fill_ranks(log, pool(A=1, B=2, C=3)) == 0 and not any(r.get("rank") for r in log)       # 前幾名對不上：不是那天的掃描
    assert tk.fill_ranks(log, pool(B=1, A=2, C=7, D=4)) == 5
    assert {r["symbol"]: r.get("rank") for r in log} == {"A": 2, "B": 1, "C": 7, "D": None}
    assert tk.fill_ranks(log, pool(B=1, A=2, C=9)) == 0 and log[0]["rank"] == 7                       # 補過就不再改


def test_new_records_keep_the_rank(tmp_path):
    from alphascope.data.userdata import UserData
    pick = lambda s, n: {"id": s, "name": s, "market": "twse", "close": 1.0, "reasons": [], "rank": n}
    scan = {"complete": True, "data_date": "2026-03-08", "rules": {}, "lists": {"breakout": [pick("A", 2), pick("C", 9)], "top": [pick("Z", 1), pick("A", 2)]}}
    want = {"A": 2, "C": 9, "Z": 1}
    assert {r["symbol"]: r["rank"] for r in tk.append_log([], scan)} == want
    ud = UserData(tmp_path / "u.db")
    ud.record_scan(scan)
    assert {r["symbol"]: r["rank"] for r in ud.picks()} == want
    assert [r["symbol"] for r in ud.picks() if r["list"] == "top"] == ["Z", "A"]                      # 照名次，不是照代號


def test_web_orders_and_labels_ranks_like_python():
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    t = export_web.build_tracking(_ranked_log(), fetch=lambda syms: {s: HIST[s] for s in syms})
    src = (WEB / "whatif.js").read_text(encoding="utf-8")
    code = src[src.index("function whatIfItems("):src.index("function whatIfCard(")]
    script = (code + f"const t = {json.dumps(t)}, i = whatIfItems(t.batches[0], false);"
              "console.log(JSON.stringify([i.map((x) => [x.symbol, rankText(x.rank, true, t.what_if.top)]), rankNote(i, t.what_if)]));")
    got, note = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True, encoding="utf-8").stdout)
    b, = tk.batches(tk.evaluate(_ranked_log(), HIST, HIST[tk.BENCH]))
    items = tk.what_if_items(b, False)
    assert got == [[i["symbol"], tk.rank_text(i["rank"], True)] for i in items] and note == tk.rank_note(items)


def test_list_says_when_the_numbers_are_from():
    note = tk.timing_note({"data_date": "2026-12-29", "complete": True, "next_open": "12/30"})
    assert note.startswith("依 12/29 收盤價挑選，最早 12/30 開盤才能買。") and "不是推薦後的成績" in note
    live = tk.timing_note({"data_date": "2026-12-30", "complete": False, "next_open": "12/31"})
    assert "還沒收盤" in live and "12/31" not in live and "不是推薦後的成績" in live
    assert "掉出去的看不到" not in note
    assert "掉出去的看不到" in tk.timing_note({"data_date": "2026-12-29", "lists": {"top": [{"again": "x"}]}})
    assert "最早" not in tk.timing_note({"data_date": "2026-12-29", "complete": True})        # 舊版存下來的掃描沒有這一欄


def test_previous_batch_result_starts_from_the_next_open():
    log = [{"data_date": d, "symbol": s, "list": k} for d, s, k in
           (("2026-03-11", "A", "top"), ("2026-03-11", "D", tk.OLD_TREND), ("2026-03-10", "B", "trend"), ("2026-03-12", "B", "top"))]
    rows = lambda: {"top": [{"id": s, "close": 111.5} for s in "ABD"]}
    lists = rows()
    tk.mark_previous(lists, HIST, log, "2026-03-12")                                         # 同一天的紀錄不算「前次」
    assert [r.get("again") for r in lists["top"]] == ["前次 3/11 也上榜：3/12 開盤 111.00 → 現在 111.50（+0.5%，未扣買賣成本）", None, None]
    lists = rows()
    tk.mark_previous(lists, HIST, [], "2026-03-12")
    assert not any("again" in r for r in lists["top"])
