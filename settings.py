"""使用者設定（config.json）讀寫：放在 user_data_dir()，不放 exe 旁。"""
import json
import os
import shutil
from pathlib import Path

from app_paths import exe_dir, is_frozen, user_data_dir

CONFIG_NAME = "config.json"

DEFAULTS = {
    "theme": "dark",            # dark / light
    "ui_scale": 1.0,            # 1.0 / 1.25 / 1.5（重新啟動生效）
    "simple": True,             # 打開時顯示簡易版（只有今天的清單、金額試算與漲跌機率）
    "lite_days": 15,            # 簡易版看多久內（交易日）：5 / 15 / 60
    "fee_discount": 1.0,        # 手續費折扣（0.28 = 2.8 折）
    "min_fee": 20,              # 整股最低手續費
    "odd_min_fee": 1,           # 零股最低手續費
    "slippage": 0.0005,         # 滑價
    "finmind_token": "",        # FinMind API token（選填，提高免費額度）
    "telegram_token": "",       # Telegram Bot token（選填，推播用）
    "telegram_chat": "",        # 推播對象的 chat id
    "telegram_auto": False,     # 收盤定案後自動推一次名單
    "telegram_portfolio": False,  # 推播附上持股提醒
    "telegram_last": "",        # 最後一次自動推播的資料日
    "last_symbol": "0050",
    "budget": 10000,            # 推薦個股用：一筆打算投入多少
    "include_costs": True,      # 推薦個股的金額要不要扣手續費、稅、滑價
    "window": None,             # [x, y, w, h]
    "launch_count": 0,
}

UI_SCALES = (1.0, 1.25, 1.5)


def config_path() -> Path:
    return user_data_dir() / CONFIG_NAME


def migrate_legacy_config() -> bool:
    """舊版把 config.json 放在 exe 旁：exe 模式第一次啟動時搬到 user_data_dir()。回傳是否有搬。"""
    if not is_frozen():
        return False
    old = exe_dir() / CONFIG_NAME
    new = config_path()
    if old.is_file() and not new.exists():
        shutil.move(str(old), str(new))
        return True
    return False


def load_settings(default: dict | None = None) -> dict:
    """讀設定；檔案不存在或壞掉就回傳 default（不丟例外，避免啟動就掛）。缺的欄位用 DEFAULTS 補。"""
    base = dict(DEFAULTS)
    base.update(default or {})
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            base.update(data)
    except (OSError, ValueError):
        pass
    return base


def save_settings(data: dict) -> None:
    """先寫暫存檔再換名，避免寫到一半當機把設定弄壞。"""
    p = config_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def ui_scale(data: dict | None) -> float:
    """設定裡的介面倍率；沒設或亂填就 1.0，不在清單裡的值取最接近的一個。"""
    try:
        v = float((data or {}).get("ui_scale", 1.0))
    except (TypeError, ValueError):
        return 1.0
    if v != v or v <= 0:
        return 1.0
    return min(UI_SCALES, key=lambda x: abs(x - v))


def apply_ui_scale(data: dict | None) -> float:
    """在建立 QApplication「之前」呼叫：用 Qt 內建的 QT_SCALE_FACTOR 把字體、按鈕、間距、
    圖表一起等比放大，所以不會有「字變大但框沒變大」的擠壓變形。需重新啟動才生效。
    倍率 1.0 時不碰環境變數（使用者自己設的 QT_SCALE_FACTOR 仍然有效）。"""
    s = ui_scale(data)
    if s != 1.0:
        os.environ["QT_SCALE_FACTOR"] = repr(s)
    return s
