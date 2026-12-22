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
    w = main.MainWindow(dict(settings.DEFAULTS))
    yield w
    w.close()
    w.deleteLater()


def test_main_window_builds(win):
    assert APP_VERSION in win.windowTitle()
    assert not win.windowIcon().isNull(), "視窗左上角圖示沒載入（icon.ico 缺或 resource_path 錯）"
    assert set(win.pages) == {"market", "picks", "stock", "portfolio", "calc", "lab", "events", "glossary", "settings"}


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
