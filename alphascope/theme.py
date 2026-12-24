"""主題：暗色（預設）/ 亮色即時切換。色盤集中管理，切換時就地改寫。

- `Colors` 是「當前」色盤：切換時就地改寫屬性，所有 `from alphascope.theme import Colors` 的模組立刻看到新值。
- 需要跟著主題重上色的 widget 用 `register_themed()`（換 QSS）或 `register_theme_callback()`（圖表這類要重設 pen 的）。
- 台股慣例「紅漲綠跌」：UP = 紅、DOWN = 綠（跟美股相反），全程式統一從這裡取色。
"""
from __future__ import annotations

import weakref

from PyQt6.QtCore import QObject, pyqtSignal


class _DarkPalette:
    BG_BASE = "#080d14"
    BG_SURFACE = "#0d1520"
    BG_ELEVATED = "#152030"
    BG_HOVER = "#1c2d42"
    BG_DARKER = "#0a1220"
    BG_SIDEBAR = "#070b11"

    ACCENT = "#00e5ff"
    ACCENT_DIM = "#00aad4"
    ACCENT_DARK = "#005577"

    AMBER = "#ffbb00"
    SUCCESS = "#00ff99"
    WARNING = "#ffbb00"
    DANGER = "#ff3355"

    TEXT_PRIMARY = "#ddeeff"
    TEXT_SECONDARY = "#99c0dd"
    TEXT_MUTED = "#6b8299"
    TEXT_DISABLED = "#3d5064"

    BORDER = "#1e3a5f"
    BORDER_BRIGHT = "#2a5080"
    BORDER_SUBTLE = "#0d1f30"
    SELECT_BG = "#0f4a66"

    NEON_PINK = "#ff2d78"
    NEON_PURPLE = "#9d4edd"
    HOLO_1 = "#4d9fff"
    HOLO_2 = "#a855f7"
    HOLO_3 = "#ff5fa2"

    # 台股紅漲綠跌
    UP = "#ff4060"
    DOWN = "#1fd67f"
    FLAT = "#99c0dd"

    CHART_BG = "#050b12"
    CHART_GRID = "#0d1a28"
    # 曲線色（依序取用）：青、琥珀、粉、紫、綠、藍
    CHART_LINES = ["#00e5ff", "#ffbb00", "#ff5fa2", "#a855f7", "#00ff99", "#4d9fff"]
    FAN_OUTER = "#00e5ff"
    FAN_INNER = "#00e5ff"


class _LightPalette:
    # 調柔後的「深灰藍 Deep Slate」：降亮度、框線約 3:1，長時間看不刺眼
    BG_BASE = "#c8cfd9"
    BG_SURFACE = "#dce1e8"
    BG_ELEVATED = "#b3bdc9"
    BG_HOVER = "#a3afbd"
    BG_DARKER = "#bcc5d1"
    BG_SIDEBAR = "#b9c2ce"

    ACCENT = "#005fa3"
    ACCENT_DIM = "#004880"
    ACCENT_DARK = "#003366"

    AMBER = "#b85c00"
    SUCCESS = "#007a38"
    WARNING = "#b85c00"
    DANGER = "#cc1133"

    TEXT_PRIMARY = "#12202e"
    TEXT_SECONDARY = "#2a4055"
    TEXT_MUTED = "#4a5e72"
    TEXT_DISABLED = "#6f8196"

    BORDER = "#667d94"
    BORDER_BRIGHT = "#44596e"
    BORDER_SUBTLE = "#8fa0b2"
    SELECT_BG = "#b7d3ee"

    NEON_PINK = "#880044"
    NEON_PURPLE = "#553399"
    HOLO_1 = "#1d4ed8"
    HOLO_2 = "#7c3aed"
    HOLO_3 = "#be185d"

    UP = "#c8102e"
    DOWN = "#00853e"
    FLAT = "#2a4055"

    CHART_BG = "#d6dce4"
    CHART_GRID = "#8b99a9"
    CHART_LINES = ["#0066aa", "#b85500", "#be185d", "#6d28d9", "#007a38", "#1d4ed8"]
    FAN_OUTER = "#005fa3"
    FAN_INNER = "#005fa3"


class Colors(_DarkPalette):
    """當前色盤（預設暗色）。不要直接改，用 theme_manager.switch()。"""
    CHART_LINES = list(_DarkPalette.CHART_LINES)


def _apply_palette(palette) -> None:
    for key in [k for k in vars(palette) if not k.startswith("_")]:
        val = getattr(palette, key)
        if isinstance(val, list):
            getattr(Colors, key)[:] = val      # 同一個 list 物件就地換內容
        else:
            setattr(Colors, key, val)


class Fonts:
    UI = "Microsoft JhengHei UI"
    MONO = "Consolas"
    # 字級（pt）。整體放大由 QT_SCALE_FACTOR 處理（100/125/150%），這裡只定基準
    XS = 8
    SM = 9
    MD = 10
    LG = 12
    XL = 15
    XXL = 20
    HERO = 28


class ThemeManager(QObject):
    theme_changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._theme = "dark"
        self._app = None

    @property
    def theme(self) -> str:
        return self._theme

    @property
    def is_dark(self) -> bool:
        return self._theme == "dark"

    def set_app(self, app) -> None:
        self._app = app

    def switch(self, name: str) -> None:
        if name not in ("dark", "light"):
            return
        _apply_palette(_LightPalette if name == "light" else _DarkPalette)
        self._theme = name
        if self._app is not None:
            self._app.setStyleSheet(get_stylesheet())
        self.theme_changed.emit(name)


theme_manager = ThemeManager()


def _connect_weak(widget, attr: str, apply) -> None:
    """把 apply 接到 theme_changed；widget 銷毀時自動斷開（單例的 slot 只增不減會越跑越慢）。"""
    def _safe_disconnect(*_):
        try:
            theme_manager.theme_changed.disconnect(apply)
        except (TypeError, RuntimeError):
            pass

    prev = getattr(widget, attr, None)
    if prev is not None:
        try:
            theme_manager.theme_changed.disconnect(prev)
        except (TypeError, RuntimeError):
            pass
    setattr(widget, attr, apply)
    theme_manager.theme_changed.connect(apply)
    try:
        widget.destroyed.connect(_safe_disconnect)
    except AttributeError:
        pass


def register_themed(widget, style_fn):
    """style_fn() 回傳 QSS（內部讀當前 Colors）；立即套用一次，之後每次切主題自動重套。"""
    ref = weakref.ref(widget)

    def _apply(_=None):
        w = ref()
        if w is None:
            return
        try:
            w.setStyleSheet(style_fn())
        except RuntimeError:
            pass

    _apply()
    _connect_weak(widget, "_themed_cb", _apply)
    return widget


def register_theme_callback(widget, callback):
    """給不是單純換 QSS 的 widget（圖表重設 pen / 自繪元件 update）。callback 只透過 weakref 保存。"""
    import types
    ref = weakref.ref(widget)
    meth = None
    if isinstance(callback, types.MethodType):
        meth = weakref.WeakMethod(callback)
    elif getattr(callback, "__self__", None) is widget:      # Qt 內建方法（例如 widget.update）
        name = callback.__name__
        callback = lambda: getattr(ref(), name)()

    def _apply(_=None):
        if ref() is None:
            return
        fn = meth() if meth is not None else callback
        if fn is None:
            return
        try:
            fn()
        except RuntimeError:
            pass

    _connect_weak(widget, "_theme_cb", _apply)
    return widget


def rgba(hexcolor: str, a: float) -> str:
    """'#00e5ff', 0.3 -> 'rgba(0,229,255,0.3)'。QSS 不吃 8 位 hex。"""
    h = hexcolor.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{a})"


def change_color(v: float | None) -> str:
    """漲跌值 -> 顏色（紅漲綠跌）。"""
    if v is None or v != v or abs(v) < 1e-12:
        return Colors.FLAT
    return Colors.UP if v > 0 else Colors.DOWN


def _arrow_files(color: str) -> tuple[str, str]:
    """下拉 / 微調鈕的小三角形。QSS 不支援 CSS 的「透明邊框畫三角形」技巧（會畫成實心方塊），
    所以執行時用 QPainter 畫成 PNG（4 倍解析度，高 DPI 也清楚）放暫存資料夾，再用 image: url() 引用。"""
    import tempfile
    from pathlib import Path
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QColor, QImage, QPainter, QPolygonF
    d = Path(tempfile.gettempdir()) / "AlphaScope_ui"
    d.mkdir(exist_ok=True)
    key = color.lstrip("#")
    up, down = d / f"up_{key}.png", d / f"down_{key}.png"
    for path, pts in ((up, [(0, 20), (16, 0), (32, 20)]), (down, [(0, 0), (32, 0), (16, 20)])):
        if path.exists():
            continue
        img = QImage(32, 20, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
        p.end()
        img.save(str(path))
    return up.as_posix(), down.as_posix()


def get_stylesheet() -> str:
    c, f = Colors, Fonts
    arrow_up, arrow_down = _arrow_files(c.ACCENT_DIM)
    return f"""
QWidget {{
    background-color: transparent;
    color: {c.TEXT_PRIMARY};
    font-family: "{f.UI}";
    font-size: {f.MD}pt;
    selection-background-color: {c.SELECT_BG};
    selection-color: {c.TEXT_PRIMARY};
}}
QMainWindow, QDialog {{ background-color: {c.BG_BASE}; }}
QWidget#appRoot {{ background-color: {c.BG_BASE}; }}
QWidget#sidebar {{ background-color: {c.BG_SIDEBAR}; border-right: 1px solid {c.BORDER}; }}
QWidget#page, QScrollArea#pageScroll, QScrollArea#pageScroll > QWidget > QWidget {{ background-color: {c.BG_BASE}; }}
QScrollArea {{ border: none; }}
QScrollArea#navScroll, QWidget#navBox {{ background: transparent; }}

QToolTip {{
    background-color: {c.BG_ELEVATED}; color: {c.TEXT_PRIMARY};
    border: 1px solid {c.ACCENT}; border-radius: 6px; padding: 6px 10px; font-size: {f.SM}pt;
}}

QFrame#card {{
    background-color: {c.BG_SURFACE};
    border: 1px solid {c.BORDER};
    border-radius: 10px;
}}
QFrame#card[accent="true"] {{ border-top: 2px solid {c.NEON_PINK}; }}
QFrame#hline {{ background-color: {c.BORDER}; max-height: 1px; min-height: 1px; border: none; }}

QLabel {{ background: transparent; }}
QLabel[role="muted"] {{ color: {c.TEXT_MUTED}; }}
QLabel[role="secondary"] {{ color: {c.TEXT_SECONDARY}; }}
QLabel[role="cardTitle"] {{ color: {c.ACCENT}; font-weight: bold; font-size: {f.LG}pt; }}
QLabel[role="section"] {{ color: {c.TEXT_SECONDARY}; font-weight: bold; font-size: {f.MD}pt; }}
QLabel[role="explain"] {{
    color: {c.TEXT_SECONDARY}; background-color: {rgba(c.ACCENT, 0.06)};
    border-left: 3px solid {c.ACCENT_DIM}; border-radius: 4px; padding: 6px 10px;
}}
QLabel[role="warn"] {{
    color: {c.TEXT_PRIMARY}; background-color: {rgba(c.WARNING, 0.12)};
    border-left: 3px solid {c.WARNING}; border-radius: 4px; padding: 6px 10px;
}}
QLabel[role="danger"] {{
    color: {c.TEXT_PRIMARY}; background-color: {rgba(c.DANGER, 0.12)};
    border-left: 3px solid {c.DANGER}; border-radius: 4px; padding: 6px 10px;
}}
QLabel[role="good"] {{
    color: {c.TEXT_PRIMARY}; background-color: {rgba(c.SUCCESS, 0.10)};
    border-left: 3px solid {c.SUCCESS}; border-radius: 4px; padding: 6px 10px;
}}

QPushButton {{
    background-color: {c.BG_ELEVATED}; color: {c.TEXT_PRIMARY};
    border: 1px solid {c.BORDER_BRIGHT}; border-radius: 6px; padding: 6px 14px; min-height: 22px;
}}
QPushButton:hover {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {rgba(c.NEON_PINK, 0.22)}, stop:1 {c.BG_HOVER});
    border: 1px solid {c.ACCENT}; border-left: 2px solid {c.NEON_PINK};
}}
QPushButton:pressed {{ background-color: {c.ACCENT_DIM}; color: {c.BG_BASE}; }}
QPushButton:disabled {{ background-color: {c.BG_SURFACE}; color: {c.TEXT_DISABLED}; border-color: {c.BORDER_SUBTLE}; }}
QPushButton[cls="primary"] {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c.ACCENT_DIM}, stop:1 {c.ACCENT_DARK});
    border: 1px solid {c.ACCENT}; color: #f0f8ff; font-weight: bold;
}}
QPushButton[cls="primary"]:hover {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c.ACCENT}, stop:1 {c.ACCENT_DIM});
    border-left: 2px solid {c.NEON_PINK};
}}
QPushButton[cls="primary"]:disabled {{ background-color: {c.BG_SURFACE}; color: {c.TEXT_DISABLED}; border-color: {c.BORDER_SUBTLE}; }}
QPushButton[cls="ghost"] {{ background: transparent; border: 1px solid {c.BORDER}; color: {c.TEXT_SECONDARY}; }}
QPushButton[cls="ghost"]:hover {{ border: 1px solid {c.ACCENT}; color: {c.TEXT_PRIMARY}; }}
QPushButton[cls="chip"] {{
    background-color: {c.BG_DARKER}; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 13px;
    padding: 3px 14px; color: {c.TEXT_SECONDARY};
}}
QPushButton[cls="chip"]:hover {{ border: 1px solid {c.ACCENT}; color: {c.TEXT_PRIMARY}; }}
QPushButton[cls="chip"]:checked {{ background-color: {c.ACCENT_DARK}; border: 1px solid {c.ACCENT}; color: #ffffff; font-weight: bold; }}
QPushButton[cls="term"] {{
    background: transparent; border: none; color: {c.ACCENT}; padding: 0 2px; min-height: 0;
    text-decoration: underline;
}}
QPushButton[cls="term"]:hover {{ color: {c.NEON_PINK}; border: none; background: transparent; }}
QPushButton[cls="help"] {{
    background: {rgba(c.ACCENT, 0.10)}; border: 1px solid {c.ACCENT_DIM}; color: {c.ACCENT};
    border-radius: 9px; min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px;
    padding: 0; font-size: {f.XS}pt; font-weight: bold;
}}
QPushButton[cls="help"]:hover {{ background: {c.ACCENT_DIM}; color: {c.BG_BASE}; border-left: 1px solid {c.ACCENT_DIM}; }}

QPushButton[cls="chip"] {{ background: transparent; border: 1px solid {c.BORDER}; border-radius: 14px; color: {c.TEXT_SECONDARY}; padding: 4px 14px; }}
QPushButton[cls="chip"]:checked {{ border: 1px solid {c.ACCENT}; color: {c.ACCENT}; }}
QPushButton[cls="pick"] {{ background: transparent; border: 1px solid {c.BORDER}; border-radius: 8px; padding: 0; }}
QPushButton[cls="pick"]:hover {{ border: 1px solid {c.ACCENT}; }}
QPushButton[cls="pick"]:checked {{ background: {rgba(c.ACCENT, 0.12)}; border: 1px solid {c.ACCENT}; }}

QPushButton[cls="nav"] {{
    background: transparent; border: none; border-left: 3px solid transparent; border-radius: 0;
    color: {c.TEXT_SECONDARY}; text-align: left; padding: 10px 16px; font-size: {f.MD}pt; min-height: 24px;
}}
QPushButton[cls="nav"][compact="true"] {{ padding: 3px 16px; min-height: 20px; }}
QPushButton[cls="nav"]:hover {{ background: {c.BG_HOVER}; color: {c.TEXT_PRIMARY}; border-left: 3px solid {c.BORDER_BRIGHT}; }}
QPushButton[cls="nav"]:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {rgba(c.ACCENT, 0.22)}, stop:1 transparent);
    color: {c.ACCENT}; border-left: 3px solid {c.ACCENT}; font-weight: bold;
}}

QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser {{
    background-color: {c.BG_DARKER}; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 6px;
    padding: 4px 8px; color: {c.TEXT_PRIMARY};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border: 1px solid {c.ACCENT}; border-bottom: 2px solid {c.NEON_PINK}; }}
QTextBrowser {{ padding: 10px 14px; }}

QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit {{
    background-color: {c.BG_DARKER}; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 6px;
    padding: 3px 8px; min-height: 22px; color: {c.TEXT_PRIMARY};
}}
QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QDateEdit:hover {{ border-color: {c.ACCENT_DIM}; }}
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus {{ border-color: {c.ACCENT}; }}
QComboBox::drop-down {{ width: 22px; border: none; }}
QComboBox::down-arrow {{ image: url({arrow_down}); width: 10px; height: 6px; }}
QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QDateEdit:disabled, QLineEdit:disabled {{
    background-color: {c.BG_SURFACE}; color: {c.TEXT_DISABLED}; border-color: {c.BORDER_SUBTLE};
}}
QComboBox QAbstractItemView {{
    background-color: {c.BG_ELEVATED}; border: 1px solid {c.ACCENT}; outline: none;
    selection-background-color: {c.SELECT_BG}; selection-color: {c.TEXT_PRIMARY};
}}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button,
QDateEdit::up-button, QDateEdit::down-button {{ width: 16px; border: none; background: transparent; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow, QDateEdit::up-arrow {{ image: url({arrow_up}); width: 8px; height: 5px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QDateEdit::down-arrow {{ image: url({arrow_down}); width: 8px; height: 5px; }}
QDateEdit::drop-down {{ width: 20px; border: none; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background-color: {c.BG_ELEVATED}; }}
QCalendarWidget QToolButton {{ color: {c.TEXT_PRIMARY}; background: transparent; border: none; padding: 2px 8px; }}
QCalendarWidget QToolButton:hover {{ color: {c.ACCENT}; }}
QCalendarWidget QAbstractItemView {{
    background-color: {c.BG_SURFACE}; color: {c.TEXT_PRIMARY};
    selection-background-color: {c.SELECT_BG}; selection-color: {c.TEXT_PRIMARY}; outline: none;
}}
QCalendarWidget QMenu, QCalendarWidget QSpinBox {{ background-color: {c.BG_ELEVATED}; }}

QCheckBox, QRadioButton {{ spacing: 6px; background: transparent; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {c.BORDER_BRIGHT}; border-radius: 3px; background: {c.BG_DARKER}; }}
QCheckBox::indicator:checked {{ background: {c.ACCENT_DIM}; border-color: {c.ACCENT}; }}
QRadioButton::indicator {{ width: 14px; height: 14px; border: 2px solid {c.BORDER_BRIGHT}; border-radius: 8px; background: {c.BG_DARKER}; }}
QRadioButton::indicator:checked {{
    border: 2px solid {c.ACCENT};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
        stop:0 {c.ACCENT}, stop:0.45 {c.ACCENT}, stop:0.5 {c.BG_DARKER}, stop:1 {c.BG_DARKER});
}}

QTableWidget, QTableView {{
    background-color: {c.BG_BASE}; gridline-color: transparent; border: 1px solid {c.BORDER};
    border-radius: 8px; outline: none;
}}
QTableWidget::item, QTableView::item {{ padding: 4px 6px; background-color: {c.BG_SURFACE}; }}
QTableWidget::item:alternate, QTableView::item:alternate {{ background-color: {c.BG_ELEVATED}; }}
QTableWidget::item:hover, QTableView::item:hover {{ background-color: {c.BG_HOVER}; }}
QTableWidget::item:selected, QTableView::item:selected,
QTableWidget::item:selected:!active, QTableView::item:selected:!active {{ background-color: {c.SELECT_BG}; color: {c.TEXT_PRIMARY}; }}
QHeaderView::section {{
    background-color: {c.BG_ELEVATED}; color: {c.ACCENT_DIM}; border: none; border-bottom: 1px solid {c.BORDER};
    padding: 5px 8px; font-weight: bold;
}}
QTableCornerButton::section {{ background-color: {c.BG_ELEVATED}; border: none; }}

QListWidget {{ background-color: {c.BG_SURFACE}; border: 1px solid {c.BORDER}; border-radius: 8px; outline: none; }}
QListWidget::item {{ padding: 6px 8px; border-bottom: 1px solid {c.BORDER_SUBTLE}; }}
QListWidget::item:hover {{ background-color: {c.BG_HOVER}; }}
QListWidget::item:selected, QListWidget::item:selected:!active {{
    background-color: {c.SELECT_BG}; border-left: 3px solid {c.ACCENT}; color: {c.TEXT_PRIMARY};
}}

QTabWidget::pane {{ border: 1px solid {c.BORDER}; border-top: 2px solid {c.ACCENT_DIM}; background-color: {c.BG_SURFACE}; border-radius: 0 0 8px 8px; }}
QTabBar::tab {{
    background-color: {c.BG_BASE}; border: 1px solid {c.BORDER}; border-bottom: none;
    padding: 6px 16px; color: {c.TEXT_SECONDARY}; min-width: 70px;
}}
QTabBar::tab:selected {{ background-color: {c.BG_SURFACE}; color: {c.ACCENT}; border-top: 2px solid {c.ACCENT}; font-weight: bold; }}
QTabBar::tab:hover:!selected {{ color: {c.TEXT_PRIMARY}; background-color: {c.BG_ELEVATED}; }}

QMenu {{ background-color: {c.BG_ELEVATED}; border: 1px solid {c.ACCENT_DIM}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background-color: {c.SELECT_BG}; }}

QProgressBar {{
    background-color: {c.BG_DARKER}; border: 1px solid {c.BORDER}; border-radius: 5px;
    text-align: center; color: {c.TEXT_PRIMARY}; max-height: 12px; font-size: {f.XS}pt;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c.NEON_PINK}, stop:0.5 {c.NEON_PURPLE}, stop:1 {c.ACCENT});
    border-radius: 4px;
}}

QStatusBar {{ background-color: {c.BG_SIDEBAR}; color: {c.TEXT_SECONDARY}; border-top: 1px solid {c.BORDER}; font-size: {f.SM}pt; }}
QStatusBar::item {{ border: none; }}

QSplitter::handle {{ background: {c.BORDER}; }}
QSplitter::handle:horizontal {{ width: 2px; }}
QSplitter::handle:vertical {{ height: 2px; }}

QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {c.NEON_PINK}, stop:0.5 {c.NEON_PURPLE}, stop:1 {c.ACCENT_DIM});
    border-radius: 4px; min-height: 28px; margin: 2px 3px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; width: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c.NEON_PINK}, stop:0.5 {c.NEON_PURPLE}, stop:1 {c.ACCENT_DIM});
    border-radius: 4px; min-width: 28px; margin: 3px 2px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; height: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
"""


def apply_theme(app, name: str = "dark") -> None:
    theme_manager.set_app(app)
    if name == "light":
        theme_manager.switch("light")
    else:
        app.setStyleSheet(get_stylesheet())
