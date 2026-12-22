r"""路徑工具：打包後內嵌資源在哪、使用者可變的資料放哪。

規範（全域 CLAUDE.md）：
- 內嵌資源（icon.ico 等）：onefile 打包後解壓在 sys._MEIPASS，開發時就在腳本旁 -> resource_path()
- 使用者可變資料（config.json、log、DB）不放 exe 旁：exe 模式放 %AppData%\<APP_NAME>\，
  開發模式放專案資料夾 -> user_data_dir()
"""
import os
import sys
from datetime import datetime
from pathlib import Path

from version import APP_NAME

_ROOT = Path(__file__).resolve().parent


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_path(name: str) -> Path:
    """內嵌資源的絕對路徑（打包後是 sys._MEIPASS，開發時是專案資料夾）。"""
    base = Path(getattr(sys, "_MEIPASS", _ROOT)) if is_frozen() else _ROOT
    return base / name


def user_data_dir() -> Path:
    """使用者可變資料夾（會自動建立）。exe 模式 = %AppData%\\<APP_NAME>，開發模式 = 專案資料夾。"""
    if is_frozen():
        appdata = os.environ.get("APPDATA") or str(Path.home())
        d = Path(appdata) / APP_NAME
        d.mkdir(parents=True, exist_ok=True)
        return d
    return _ROOT


def log_error(text: str) -> None:
    """附加寫進使用者資料夾的 error.log；寫不進去就算了。"""
    try:
        with open(user_data_dir() / "error.log", "a", encoding="utf-8") as f:
            f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n{text}\n")
    except OSError:
        pass


def data_dir() -> Path:
    """行情資料庫 / 快取所在資料夾（會自動建立）。測試設 ALPHASCOPE_DATA 指到暫存資料夾，不碰真實資料。"""
    override = os.environ.get("ALPHASCOPE_DATA")
    d = Path(override) if override else user_data_dir() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def exe_dir() -> Path:
    """exe 所在資料夾（開發模式 = 專案資料夾）。只用來找舊版留在 exe 旁的檔案，不要在這裡寫資料。"""
    return Path(sys.executable).resolve().parent if is_frozen() else _ROOT
