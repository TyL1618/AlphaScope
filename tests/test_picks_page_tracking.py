"""桌面版績效追蹤：自訂天數、批次選單、到期日。不連網、不碰使用者資料。"""
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication                        # noqa: E402

from alphascope.analysis import tracking                        # noqa: E402
from alphascope.backtest.costs import CostModel                 # noqa: E402


APP = QApplication.instance() or QApplication([])               # 要一直留著：被回收的話，後面的視窗測試會壞掉


def test_custom_days_switches_columns_and_keeps_the_chosen_batch():
    from alphascope.ui.pages.picks_page import PicksPage
    ctx = SimpleNamespace(cfg={}, save=lambda: None, costs=CostModel, go=lambda *a, **k: None)
    page = PicksPage(ctx)
    price = np.arange(100.0, 112.0)
    hist = {"dates": [f"2026-03-{d:02d}" for d in range(1, 13)], "open": price, "close": price + 0.5, "volume": np.ones(12)}
    picks = [{"symbol": "2330", "name": "甲", "price": 1.0, "data_date": d, "list": "pullback", "rules": "v2"}
             for d in ("2026-03-10", "2026-03-08", "2026-03-02")]
    page._show_tracking((tracking.evaluate(picks, {"2330": hist}, hist), tracking.upcoming("2026-03-12", ["2026-12-25"]), tracking.LIVE_NOTE))
    assert tracking.LIVE_NOTE in page.track_note.text()
    t = page.detail_table
    heads = lambda: [t.horizontalHeaderItem(i).text() for i in range(t.columnCount())]
    row = lambda i: [t.item(i, c).text() for c in range(t.columnCount())]
    assert page.batch_box.currentData() == "2026-03-08"                       # 最近一批已滿 3 天的
    assert heads()[3:] == ["目前", "3 天", "5 天", "20 天", "60 天"] and t.rowCount() == 3
    assert row(2)[0] == "2330 甲" and row(2)[4].endswith("%") and row(2)[5] == "3/13 後"
    page.batch_box.setCurrentIndex(0)
    page.days_spin.setValue(5)
    assert page.batch_box.currentData() == "2026-03-10" and heads()[3:] == ["目前", "5 天", "20 天", "60 天"]
    assert ctx.cfg["track_days"] == 5 and page.sum_table.rowCount() > 0       # 3/2 那批已滿 5 天，統計照舊
    page.deleteLater()
    APP.processEvents()
