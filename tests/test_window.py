"""主視窗冒煙測試（offscreen，不會真的彈視窗；不 show 就不會連網）。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PyQt6")

import pytest
from PyQt6.QtWidgets import QApplication

import settings
from version import APP_VERSION


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)   # 不污染專案資料夾的 config.json
    monkeypatch.setenv("ALPHASCOPE_DATA", str(tmp_path / "data"))
    from alphascope.theme import apply_theme
    apply_theme(qapp, "dark")
    import main
    from alphascope import daily
    from alphascope.data.net import NetError

    def offline(*args, **kwargs):                      # 名單頁一顯示就會自動掃描：不擋的話測試真的連網，結束時還要等它跑完
        raise NetError("測試不連網")

    monkeypatch.setattr(daily, "run_scan", offline)
    w = main.MainWindow(dict(settings.DEFAULTS))
    yield w
    w.close()
    w.deleteLater()


def test_main_window_builds(win):
    assert APP_VERSION in win.windowTitle()
    assert not win.windowIcon().isNull(), "視窗左上角圖示沒載入（icon.ico 缺或 resource_path 錯）"
    assert set(win.pages) == {"market", "picks", "stock", "portfolio", "paper", "calc", "lab", "events", "glossary", "settings"}


def test_window_is_16_9_and_has_minimum(win):
    w, h = win.minimumWidth(), win.minimumHeight()
    assert w > 0 and abs(w / h - 16 / 9) < 0.01
    assert abs(win.width() / win.height() - 16 / 9) < 0.01


def test_theme_toggle_and_save(win, tmp_path):
    from alphascope.theme import theme_manager
    win.toggle_theme()
    assert not theme_manager.is_dark
    win.toggle_theme()
    assert theme_manager.is_dark
    assert (tmp_path / settings.CONFIG_NAME).is_file()


def test_glossary_navigation(win):
    win.open_glossary("rsi")
    assert win.stack.currentWidget() is win._scrolls["glossary"]
    assert "RSI" in win.pages["glossary"].browser.toPlainText()


def test_main_sets_launch_count(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "user_data_dir", lambda: tmp_path)
    cfg = settings.load_settings()
    assert cfg["launch_count"] == 0 and cfg["theme"] == "dark"


def test_block_strategy_in_lab(win, monkeypatch):
    from alphascope.backtest import blocks
    from alphascope.ui.block_dialog import BLANK, BlockDialog
    lab_page = win.pages["lab"]
    dlg = BlockDialog(lab_page, BLANK)
    dlg._done(True)
    assert dlg.result_spec["entry"] and dlg.save
    lab_page.strat.setCurrentIndex(lab_page.strat.findData("preset:0"))
    lab_page._picked()
    assert lab_page._current().name == blocks.PRESETS[0]["name"] and lab_page._params() == {}

    def fake_exec(self):                       # 不跳出視窗，直接當作按了「儲存並套用」
        self._done(True)
        return True

    monkeypatch.setattr(BlockDialog, "exec", fake_exec)
    lab_page.strat.setCurrentIndex(lab_page.strat.findData("new"))
    lab_page._picked()
    assert lab_page.strat.currentData().startswith("saved:") and lab_page._current().id == "blocks"
    assert [s["name"] for s in lab_page._saved()] == ["我的積木策略"]


def test_restored_window_stays_on_screen(win):
    from PyQt6.QtGui import QGuiApplication
    area = QGuiApplication.primaryScreen().availableGeometry()
    win.setMinimumSize(320, 180)
    win.cfg["window"] = [area.left(), area.bottom() - 100, 640, 360]      # 存的位置太靠下
    win._restore_geometry()
    assert win.y() + win.height() <= area.bottom() + 1 and win.x() >= area.left()
