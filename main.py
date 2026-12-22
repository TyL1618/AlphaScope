"""AlphaScope 量化研究室 -- 進入點。

啟動順序有講究：
  1. SetCurrentProcessExplicitAppUserModelID：要在建立任何視窗之前，否則工作列會顯示 python.exe 的圖示。
  2. 介面大小（QT_SCALE_FACTOR）：要在建立 QApplication 之前設定。
  3. 建立 QApplication -> 套主題 -> 建主視窗。

圖示三處都要生效（全域 CLAUDE.md 規範）：
  1. exe 檔案本身  -> AlphaScope.spec 的 EXE(icon='icon.ico')
  2. 視窗左上角    -> MainWindow.setWindowIcon(QIcon(resource_path("icon.ico")))
  3. 工作列        -> 上面第 1 步
"""
import os
import sys

os.environ.setdefault("PYQTGRAPH_QT_LIB", "PyQt6")

from version import APP_ID


def main() -> int:
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
    install_excepthook()
    import settings as app_settings
    app_settings.migrate_legacy_config()
    cfg = app_settings.load_settings()
    cfg["launch_count"] = int(cfg.get("launch_count", 0)) + 1
    scale = app_settings.apply_ui_scale(cfg)

    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication

    from app_paths import resource_path
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(resource_path("icon.ico"))))
    from alphascope.theme import Fonts, apply_theme
    from PyQt6.QtGui import QFont
    f = QFont(Fonts.UI)
    f.setPointSize(Fonts.MD)
    app.setFont(f)
    apply_theme(app, "light" if cfg.get("theme") == "light" else "dark")

    from alphascope.ui.app import MainWindow
    win = MainWindow(cfg, scale=scale)
    app_settings.save_settings(cfg)
    win.show()
    _close_splash()
    return app.exec()


def install_excepthook():
    """PyQt6 遇到 slot 內未處理的例外會直接結束程式；改成寫進 error.log 並在狀態列提示，程式繼續跑。"""
    import traceback
    import datetime as dt

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            from app_paths import user_data_dir
            with open(user_data_dir() / "error.log", "a", encoding="utf-8") as f:
                f.write(f"\n===== {dt.datetime.now():%Y-%m-%d %H:%M:%S} =====\n{text}")
        except Exception:
            pass
        sys.stderr.write(text) if sys.stderr else None
        try:
            from PyQt6.QtWidgets import QApplication
            for w in QApplication.topLevelWidgets():
                if hasattr(w, "statusBar") and hasattr(w, "open_glossary"):
                    w.statusBar().showMessage(f"發生錯誤：{value}（詳細內容已寫入 error.log）", 15000)
        except Exception:
            pass

    sys.excepthook = hook


def _close_splash():
    """onefile 打包時 spec 若有 Splash，在主視窗出來後關掉。開發模式沒有 pyi_splash，直接略過。"""
    try:
        import pyi_splash  # type: ignore
        pyi_splash.close()
    except Exception:
        pass


# 給測試 / 其他模組用：from main import MainWindow
def __getattr__(name):
    if name == "MainWindow":
        from alphascope.ui.app import MainWindow
        return MainWindow
    raise AttributeError(name)


if __name__ == "__main__":
    sys.exit(main())
