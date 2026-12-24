"""主視窗：左側導覽 + 頁面堆疊 + 狀態列。

視窗規則（使用者要求）：
- 標題列與外框用 DWM 染成程式配色，暗色 / 亮色切換時一起變。
- 客戶區固定 16:9（拖邊框時即時校正，見 winstyle.handle_sizing）；最小尺寸 = 版面設計基準 × 介面倍率，
  螢幕放不下時改成「頁面出現捲軸」而不是把元件擠扁（每頁都包在 QScrollArea 裡、內容有最小尺寸）。
- 介面大小 100 / 125 / 150%：QT_SCALE_FACTOR 等比放大（main.py 在建立 QApplication 前套用）。
"""
from __future__ import annotations

import sys

from PyQt6.QtCore import QPoint, QEvent, QSize, Qt, QTimer
from PyQt6.QtGui import QFont, QGuiApplication, QIcon, QPainter, QColor, QLinearGradient
from PyQt6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QMainWindow, QPushButton, QScrollArea,
                             QStackedWidget, QStatusBar, QVBoxLayout, QWidget)

import settings as app_settings
from alphascope import winstyle
from alphascope.backtest.costs import CostModel
from alphascope.data.service import DataService
from alphascope.data.store import Store
from alphascope.data.userdata import UserData
from alphascope.theme import Colors, Fonts, register_theme_callback, theme_manager
from alphascope.ui import widgets as W
from alphascope.ui.worker import run_async


class Ctx:
    """頁面共用的環境：資料服務、設定、導覽、狀態列。"""

    def __init__(self, win: "MainWindow", service: DataService, cfg: dict):
        self.win = win
        self.service = service
        self.cfg = cfg
        self.symbols: list[dict] = []
        self.userdata = UserData(service.store.path.with_name("userdata.db"))

    def costs(self) -> CostModel:
        return CostModel.from_settings(self.cfg)

    def save(self):
        app_settings.save_settings(self.cfg)

    def status(self, text: str, ms: int = 0):
        self.win.statusBar().showMessage(text, ms)

    def go(self, page_id: str, **kwargs):
        self.win.navigate(page_id, **kwargs)


class Logo(QWidget):
    def __init__(self, title: str, version: str):
        super().__init__()
        self._title, self._ver = title, version
        self.setFixedHeight(64)
        register_theme_callback(self, self.update)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(Fonts.UI)
        f.setPointSize(Fonts.XL)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(self._title)
        g = QLinearGradient(16, 0, 16 + max(1, w), 0)
        g.setColorAt(0, QColor(Colors.HOLO_1))
        g.setColorAt(0.5, QColor(Colors.HOLO_2))
        g.setColorAt(1, QColor(Colors.HOLO_3))
        p.setPen(QColor(Colors.HOLO_1))
        from PyQt6.QtGui import QPen
        p.setPen(QPen(g, 1))
        p.drawText(16, 30, self._title)
        f2 = QFont(Fonts.UI)
        f2.setPointSize(Fonts.SM)
        p.setFont(f2)
        p.setPen(QColor(Colors.TEXT_MUTED))
        p.drawText(17, 50, f"量化研究室　v{self._ver}")
        p.end()


class MainWindow(QMainWindow):
    PAGES = [
        ("market", "市場總覽", "盤前 / 盤後一眼看懂"),
        ("picks", "推薦個股", "盤前 / 盤中 / 盤後觀察名單"),
        ("stock", "個股分析", "輸入代號，白話體檢"),
        ("portfolio", "持股體檢", "風險集中在哪裡"),
        ("paper", "模擬交易", "假錢練習 + 交易日記"),
        ("calc", "績效試算", "定期定額 / 未來區間"),
        ("lab", "策略回測", "回測 + 防呆警報"),
        ("events", "事件日曆", "除權息 / 財報 / 休市"),
        ("glossary", "名詞百科", "看不懂就查這裡"),
        ("settings", "系統設定", "主題 / 字級 / 手續費"),
    ]

    def __init__(self, cfg: dict | None = None, service: DataService | None = None, scale: float = 1.0):
        super().__init__()
        from app_paths import data_dir, resource_path
        from version import APP_TITLE, APP_VERSION
        self.setWindowTitle(f"{APP_TITLE} v{APP_VERSION}")
        self.setWindowIcon(QIcon(str(resource_path("icon.ico"))))
        self.cfg = cfg if cfg is not None else app_settings.load_settings()
        self.scale = scale
        if service is None:
            service = DataService(Store(data_dir() / "alphascope.db"), lambda: self.cfg.get("finmind_token", ""))
        self.ctx = Ctx(self, service, self.cfg)

        root = QWidget()
        root.setObjectName("appRoot")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(188)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 8, 0, 10)
        sv.setSpacing(2)
        sv.addWidget(Logo("AlphaScope", APP_VERSION))
        nav_box = QWidget()
        nav_box.setObjectName("navBox")
        nv = QVBoxLayout(nav_box)
        nv.setContentsMargins(0, 0, 0, 0)
        nv.setSpacing(2)
        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.nav_btns: dict[str, QPushButton] = {}
        for pid, name, tip in self.PAGES:
            b = QPushButton(name)
            b.setProperty("cls", "nav")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, p=pid: self.navigate(p))
            self.nav.addButton(b)
            self.nav_btns[pid] = b
            nv.addWidget(b)
        nv.addStretch(1)
        nav_scroll = QScrollArea()          # 視窗很矮（高倍率縮放）時導覽列可捲動，不會疊到標題
        nav_scroll.setObjectName("navScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_scroll.setWidget(nav_box)
        sv.addWidget(nav_scroll, 1)
        self.theme_btn = QPushButton()
        self.theme_btn.setProperty("cls", "ghost")
        self.theme_btn.clicked.connect(self.toggle_theme)
        self.mode_btn = QPushButton("切換簡易版")
        self.mode_btn.setProperty("cls", "ghost")
        self.mode_btn.clicked.connect(lambda: self.set_simple(True))
        for b in (self.theme_btn, self.mode_btn):
            wrap = QHBoxLayout()
            wrap.setContentsMargins(12, 0, 12, 0)
            wrap.addWidget(b)
            sv.addLayout(wrap)
        self.side = side
        h.addWidget(side)

        self.stack = QStackedWidget()
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.setStatusBar(QStatusBar())

        self.pages: dict[str, QWidget] = {}
        self._scrolls: dict[str, QScrollArea] = {}
        self._build_pages()
        self._build_lite()
        self._sync_side_buttons()
        self._apply_min_size()
        self._restore_geometry()
        self._started = False             # 第一次顯示時才開始連網（測試只建視窗不 show，就不會連網）
        self.nav_btns["market"].setChecked(True)
        register_theme_callback(self, lambda: winstyle.apply_window_chrome(self))

    # ───── 頁面 ─────
    def _build_pages(self):
        from alphascope.ui.pages.calc_page import CalcPage
        from alphascope.ui.pages.events_page import EventsPage
        from alphascope.ui.pages.picks_page import PicksPage
        from alphascope.ui.pages.portfolio_page import PortfolioPage
        from alphascope.ui.pages.glossary_page import GlossaryPage
        from alphascope.ui.pages.paper_page import PaperPage
        from alphascope.ui.pages.lab_page import LabPage
        from alphascope.ui.pages.market_page import MarketPage
        from alphascope.ui.pages.settings_page import SettingsPage
        from alphascope.ui.pages.stock_page import StockPage
        classes = {"market": MarketPage, "stock": StockPage, "calc": CalcPage, "lab": LabPage,
                   "glossary": GlossaryPage, "settings": SettingsPage,
                   "picks": PicksPage, "portfolio": PortfolioPage, "paper": PaperPage, "events": EventsPage}
        for pid, _, _ in self.PAGES:
            page = classes[pid](self.ctx)
            page.setObjectName("page")
            sc = QScrollArea()
            sc.setObjectName("pageScroll")
            sc.setWidgetResizable(True)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            sc.setWidget(page)
            self.stack.addWidget(sc)
            self.pages[pid] = page
            self._scrolls[pid] = sc

    # ───── 簡易版 / 完整版 ─────
    def _build_lite(self):
        from alphascope.ui.pages.lite_page import LitePage
        self.lite = LitePage(self.ctx, self.pages["picks"], lambda: self.set_simple(False),
                             self.toggle_theme, self.show_detail)
        self.lite.setObjectName("page")
        self._lite_scroll = QScrollArea()
        self._lite_scroll.setObjectName("pageScroll")
        self._lite_scroll.setWidgetResizable(True)
        self._lite_scroll.setWidget(self.lite)
        self.stack.addWidget(self._lite_scroll)

    def show_lite(self):
        self.side.setVisible(False)
        self.stack.setCurrentWidget(self._lite_scroll)
        self.lite.render()

    def set_simple(self, on: bool):
        """使用者按了切換鈕：記住下次打開要看哪一版。"""
        self.cfg["simple"] = on
        self.ctx.save()
        if on:
            self.show_lite()
        else:
            self.navigate("picks")

    def show_detail(self, symbol: str):
        """簡易版的「看詳細」：到完整版的推薦個股看那一檔；不改下次打開的版本。"""
        self.pages["picks"].select(symbol)
        self.navigate("picks")

    def navigate(self, pid: str, **kwargs):
        if pid not in self.pages:
            return
        self.side.setVisible(True)
        self.nav_btns[pid].setChecked(True)
        self.stack.setCurrentWidget(self._scrolls[pid])
        page = self.pages[pid]
        if hasattr(page, "on_show"):
            page.on_show(**kwargs)

    def open_glossary(self, term_id: str):
        self.navigate("glossary", term=term_id)

    def _load_symbols(self):
        self.ctx.status("載入股票清單…")

        def done(n):
            self.ctx.symbols = self.ctx.service.store.symbols()
            self.ctx.status(f"股票清單：{n} 檔（上市、上櫃、興櫃、ETF）", 6000)
            for p in self.pages.values():
                if hasattr(p, "on_symbols"):
                    p.on_symbols(self.ctx.symbols)

        def fail(msg):
            self.ctx.symbols = self.ctx.service.store.symbols()
            self.ctx.status(f"股票清單更新失敗（{msg.splitlines()[0]}），先用本機資料", 10000)
            for p in self.pages.values():
                if hasattr(p, "on_symbols"):
                    p.on_symbols(self.ctx.symbols)

        run_async(self, self.ctx.service.ensure_symbols, on_done=done, on_error=fail, key="symbols")

    # ───── 主題 ─────
    def toggle_theme(self):
        name = "light" if theme_manager.is_dark else "dark"
        theme_manager.switch(name)
        self.cfg["theme"] = name
        self.ctx.save()
        self._sync_side_buttons()

    def _sync_side_buttons(self):
        self.theme_btn.setText("切換為亮色模式" if theme_manager.is_dark else "切換為暗色模式")
        if hasattr(self, "lite"):
            self.lite.theme_btn.setText(self.theme_btn.text())
        if "settings" in getattr(self, "pages", {}):
            self.pages["settings"].sync_from_cfg()

    # ───── 視窗大小：16:9 + 最小尺寸 ─────
    def _available(self) -> QSize:
        scr = self.screen() or QGuiApplication.primaryScreen()
        return scr.availableGeometry().size() if scr else QSize(1920, 1040)

    def _frame_extra(self) -> tuple[int, int]:
        """標題列 + 外框佔掉的邏輯像素（還沒顯示時用估計值）。"""
        fg, g = self.frameGeometry(), self.geometry()
        dw, dh = fg.width() - g.width(), fg.height() - g.height()
        return (dw, dh) if dh > 0 else (16, 39)

    def _apply_min_size(self):
        """最小客戶區 = 1152×648（已含介面倍率，因為 QT_SCALE_FACTOR 下邏輯像素本來就會被放大）。
        螢幕放不下時縮到螢幕能放的最大 16:9，此時頁面改用捲軸，元件不擠壓。"""
        av = self._available()
        fw, fh = self._frame_extra()
        w, h = winstyle.fit_16_9(av.width() - fw, av.height() - fh, winstyle.BASE_MIN_W, winstyle.BASE_MIN_H)
        self.setMinimumSize(w, h)
        self._min_client_w = w

    def _restore_geometry(self):
        av = self._available()
        fw, fh = self._frame_extra()
        geo = self.cfg.get("window")
        if isinstance(geo, list) and len(geo) == 4:
            x, y, w, h = (int(v) for v in geo)
            w, h = winstyle.fit_16_9(av.width() - fw, av.height() - fh, max(w, self.minimumWidth()), 10 ** 6)
            self.resize(w, h)
            scr = QGuiApplication.screenAt(QPoint(x + 40, y + 20))
            if scr:                                 # 整個視窗（含外框）要留在螢幕內，不能只看左上角
                g = scr.availableGeometry()
                self.move(max(g.left(), min(x, g.right() + 1 - w - fw)), max(g.top(), min(y, g.bottom() + 1 - h - fh)))
            return
        w, h = winstyle.fit_16_9(int((av.width() - fw) * 0.86), int((av.height() - fh) * 0.86), 1600, 900)
        w, h = max(w, self.minimumWidth()), max(h, self.minimumHeight())
        self.resize(w, h)
        scr = self.screen() or QGuiApplication.primaryScreen()
        if scr:
            c = scr.availableGeometry().center()
            self.move(c.x() - (w + fw) // 2, c.y() - (h + fh) // 2)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        compact = "true" if self.height() < 620 else "false"
        for b in self.nav_btns.values():
            if b.property("compact") != compact:
                b.setProperty("compact", compact)
                W.repolish(b)

    def showEvent(self, ev):
        super().showEvent(ev)
        winstyle.apply_window_chrome(self)
        QTimer.singleShot(0, self._apply_min_size)
        if not self._started:
            self._started = True
            QTimer.singleShot(0, self._first_page)
            QTimer.singleShot(50, self._load_symbols)
            self.pages["picks"].start_auto()      # 盤前 / 盤中 / 盤後自動掃描

    def _first_page(self):
        if self.cfg.get("simple", True):
            self.show_lite()
            self.pages["picks"].on_show()      # 讀上次結果、需要就重掃
        else:
            self.navigate("market")

    def nativeEvent(self, event_type, message):
        if sys.platform == "win32" and event_type == b"windows_generic_MSG":
            try:
                import ctypes.wintypes
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == winstyle.WM_SIZING:
                    ratio = self.devicePixelRatioF()
                    if winstyle.handle_sizing(int(msg.hWnd), msg.wParam, msg.lParam,
                                              int(round(self.minimumWidth() * ratio))):
                        return True, 1
            except Exception:
                pass
        # 不呼叫 super().nativeEvent()：PyQt6 6.11 從 Python 呼叫它會 access violation 閃退（2026-12 實測）。
        # QWidget 預設實作本來就只回傳 False，直接回傳等價。
        return False, 0

    def closeEvent(self, ev):
        if not self.isMaximized():
            g = self.geometry()
            self.cfg["window"] = [g.x(), g.y(), g.width(), g.height()]
        self.ctx.save()
        super().closeEvent(ev)


def create_app_window(cfg: dict, scale: float) -> MainWindow:
    return MainWindow(cfg, scale=scale)
