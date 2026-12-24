"""簡易版與排行左右分欄：機率文字、掃描結果畫得出來、切換版本。"""
import numpy as np

from alphascope.analysis import reach
from test_window import qapp, win  # noqa: F401  （共用主視窗 fixture）


def _pick(sym: str, risks=()):
    return {"id": sym, "name": "測試" + sym, "close": 100.0, "chg_pct": 0.01, "kinds": ["趨勢偏強"], "reasons": ["理由"],
            "risks": list(risks), "plan": None,
            "odds": [{"days": d, "label": "", "up": 0.5, "down": 0.2, "up_text": "10 次約 5 次",
                      "down_text": "10 次約 2 次"} for d in (5, 15, 60)]}


def _scan():
    return {"scanned_at": "2026-12-24T15:00:00+08:00", "session": "盤後", "data_date": "2026-12-24", "analysed": 150,
            "lists": {"top": [_pick(str(n), ["風險"] if n == 1001 else []) for n in range(1001, 1008)]}}


def _texts(widget) -> str:
    from PyQt6.QtWidgets import QLabel
    return "\n".join(w.text() for w in widget.findChildren(QLabel))


def test_in_ten_wording():
    assert reach.in_ten(0.01) == "很少（10 次不到 1 次）"
    assert reach.in_ten(0.25) == "10 次約 3 次" and reach.in_ten(0.999) == "10 次約 10 次"


def test_odds_cover_every_horizon():
    close = 100 * np.cumprod(1 + np.random.default_rng(1).normal(0, 0.02, 60))
    got = reach.odds(reach.load_table(), close)
    assert [o["days"] for o in got] == [5, 15, 60]
    assert all(0 <= o["up"] <= 1 and o["up_text"] for o in got)
    assert reach.odds(None, close) == []


def test_lite_view_shows_five_without_rank(win):
    from alphascope.ui.pages.lite_page import LiteCard
    win.pages["picks"].render(_scan())
    win.show_lite()
    assert win.side.isHidden() and len(win.lite.findChildren(LiteCard)) == 5
    text = _texts(win.lite)
    assert "約賺" in text and "約賠" in text and "10 次約 5 次" in text and "第 1 名" not in text


def test_detail_selects_stock_without_changing_preference(win):
    picks = win.pages["picks"]
    picks.render(_scan())
    win.show_detail("1003")
    assert not win.side.isHidden() and win.cfg["simple"] is True
    assert picks.selected == "1003"
    item, _, _, row = picks.rows["1003"]
    assert item.isChecked() and row is not None and row.money.isChecked()


def test_switch_remembers_version(win):
    win.set_simple(False)
    assert win.cfg["simple"] is False and not win.side.isHidden()
    win.set_simple(True)
    assert win.cfg["simple"] is True and win.side.isHidden()
