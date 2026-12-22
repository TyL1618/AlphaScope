"""共用小元件：卡片、名詞連結、說明框、數字磚、白話體檢卡、頁首、股票搜尋框。

「小白模式」：ExplainLabel 在小白模式顯示、進階模式隱藏（設定頁切換，全程式即時生效）。
"""
from __future__ import annotations

import math
import weakref

from PyQt6.QtCore import QObject, QStringListModel, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import (QCompleter, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget)

from alphascope import glossary
from alphascope.theme import Colors, Fonts, change_color, register_theme_callback, register_themed


# ───────────────── 小白模式 ─────────────────
class _Novice(QObject):
    changed = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.on = True

    def set(self, on: bool):
        self.on = bool(on)
        self.changed.emit(self.on)


novice = _Novice()


def repolish(w: QWidget) -> None:
    """改了動態屬性（role / cls）之後要重新套 QSS。"""
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def label(text: str = "", role: str | None = None, wrap: bool = False, bold: bool = False,
          size: int | None = None, mono: bool = False, sel: bool = False) -> QLabel:
    lb = QLabel(text)
    if role:
        lb.setProperty("role", role)
    if wrap:
        lb.setWordWrap(True)
    if bold or size or mono:
        f = lb.font()
        if bold:
            f.setBold(True)
        if size:
            f.setPointSize(size)
        if mono:
            f.setFamily(Fonts.MONO)
        lb.setFont(f)
    if sel:
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lb


def hline() -> QFrame:
    f = QFrame()
    f.setObjectName("hline")
    return f


class ExplainLabel(QLabel):
    """白話說明框：小白模式顯示、進階模式隱藏。"""

    def __init__(self, text: str = "", role: str = "explain", always: bool = False):
        super().__init__(text)
        self.setProperty("role", role)
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setOpenExternalLinks(False)
        self.linkActivated.connect(_open_term_link)
        self._always = always
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        if not always:
            ref = weakref.ref(self)

            def _apply(on):
                w = ref()
                if w is not None:
                    try:
                        w._set_shown(on and bool(w.text()))
                    except RuntimeError:
                        pass
            novice.changed.connect(_apply)
            self.destroyed.connect(lambda *_: _safe_disc_novice(_apply))
            self._apply_novice = _apply
        self._set_shown((novice.on or always) and bool(text))

    def _set_shown(self, want: bool):
        """還沒放進版面（沒有 parent）時絕不能 setVisible(True)：沒有 parent 的 widget 一 show 就變成獨立小視窗，
        啟動時會在螢幕上閃一下（2026-12 實測）。沒 parent 時只做「隱藏」，要顯示的等加進版面後自然出現。"""
        if want:
            if self.parentWidget() is not None:
                self.setVisible(True)
            else:
                # 先前被明確隱藏過的話，清掉「明確隱藏」旗標，加進版面後才會跟著 parent 顯示
                self.setAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide, False)
        else:
            self.setVisible(False)

    def set_role(self, role: str):
        self.setProperty("role", role)
        repolish(self)

    def setText(self, text: str):
        super().setText(text)
        self._set_shown((novice.on or self._always) and bool(text))


def _safe_disc_novice(fn):
    """程式結束時 novice 可能比 widget 先被銷毀，存取 novice.changed 會丟 RuntimeError，一起吞掉。"""
    try:
        novice.changed.disconnect(fn)
    except (TypeError, RuntimeError):
        pass


# ───────────────── 名詞彈窗 ─────────────────
class TermDialog(QDialog):
    """名詞的五層解釋。全程式共用一個（單例），可在裡面點相關名詞跳轉。"""
    _inst = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("名詞解釋")
        self.setModal(False)
        self.resize(560, 440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(lambda url: self.show_term(url.toString().replace("term:", "")))
        lay.addWidget(self.browser)
        row = QHBoxLayout()
        self.more = QPushButton("在名詞百科打開")
        self.more.setProperty("cls", "ghost")
        self.more.clicked.connect(self._open_in_glossary)
        close = QPushButton("關閉")
        close.clicked.connect(self.close)
        row.addWidget(self.more)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self._term_id = ""
        register_theme_callback(self, self._rerender)

    @classmethod
    def instance(cls, parent=None) -> "TermDialog":
        if cls._inst is None:
            cls._inst = TermDialog(parent)
        return cls._inst

    def show_term(self, term_id: str):
        t = glossary.get(term_id)
        if t is None:
            return
        self._term_id = term_id
        self.setWindowTitle(f"名詞解釋：{t.name}")
        self.browser.setHtml(glossary.to_html(t, Colors))
        self.show()
        self.raise_()
        self.activateWindow()

    def _rerender(self):
        if self._term_id:
            t = glossary.get(self._term_id)
            if t:
                self.browser.setHtml(glossary.to_html(t, Colors))

    def _open_in_glossary(self):
        from PyQt6.QtWidgets import QApplication
        for w in QApplication.topLevelWidgets():
            if hasattr(w, "open_glossary"):
                w.open_glossary(self._term_id)
                break
        self.close()


def show_term(term_id: str, parent=None):
    TermDialog.instance(parent).show_term(term_id)


def _open_term_link(href: str):
    if href.startswith("term:"):
        show_term(href[5:])


def term_link(term_id: str, text: str | None = None) -> str:
    """給 RichText 用的名詞超連結：<a href='term:rsi'>RSI</a>。"""
    t = glossary.get(term_id)
    return f"<a href='term:{term_id}' style='color:{Colors.ACCENT}'>{text or (t.name if t else term_id)}</a>"


class TermButton(QPushButton):
    """看起來像底線文字的名詞按鈕，點了跳出解釋。"""

    def __init__(self, term_id: str, text: str | None = None):
        t = glossary.get(term_id)
        super().__init__(text or (t.name if t else term_id))
        self.setProperty("cls", "term")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if t:
            self.setToolTip(f"{t.name}：{t.short}\n（點一下看完整解釋）")
        self.clicked.connect(lambda: show_term(term_id, self.window()))


class HelpButton(QPushButton):
    """小圓圈「?」：點了跳出名詞解釋。"""

    def __init__(self, term_id: str):
        super().__init__("?")
        self.setProperty("cls", "help")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        t = glossary.get(term_id)
        if t:
            self.setToolTip(f"{t.name}：{t.short}")
        self.clicked.connect(lambda: show_term(term_id, self.window()))


# ───────────────── 卡片 / 頁首 ─────────────────
class Card(QFrame):
    def __init__(self, title: str = "", term: str | None = None, accent: bool = False, spacing: int = 8):
        super().__init__()
        self.setObjectName("card")
        if accent:
            self.setProperty("accent", "true")
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(14, 12, 14, 12)
        self.outer.setSpacing(spacing)
        if title:
            row = QHBoxLayout()
            row.setSpacing(6)
            self.title_label = label(title, "cardTitle")
            row.addWidget(self.title_label)
            if term:
                row.addWidget(HelpButton(term))
            row.addStretch(1)
            self.header_row = row
            self.outer.addLayout(row)
        self.body = self.outer

    def add(self, w, stretch: int = 0):
        if isinstance(w, QWidget):
            self.outer.addWidget(w, stretch)
        else:
            self.outer.addLayout(w, stretch)
        return w


class PageHeader(QWidget):
    """頁首：全息漸層大標題（藍→紫→粉）＋副標。"""

    def __init__(self, title: str, subtitle: str = ""):
        super().__init__()
        self._title = title
        self.setMinimumHeight(54)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 0, 0, 0)
        lay.setSpacing(0)
        self._spacer = QWidget()
        self._spacer.setFixedHeight(32)
        lay.addWidget(self._spacer)
        self.sub = label(subtitle, "muted", wrap=True)
        lay.addWidget(self.sub)
        register_theme_callback(self, self.update)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(Fonts.UI)
        f.setPointSize(Fonts.XL + 2)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(self._title)
        g = QLinearGradient(0, 0, max(1, w), 0)
        g.setColorAt(0, QColor(Colors.HOLO_1))
        g.setColorAt(0.5, QColor(Colors.HOLO_2))
        g.setColorAt(1, QColor(Colors.HOLO_3))
        p.setPen(QPen(g, 1))
        p.drawText(2, fm.ascent() + 2, self._title)
        p.end()


# ───────────────── 數字磚 ─────────────────
def fmt_num(v: float, digits: int = 2) -> str:
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "—"
    return f"{v:,.{digits}f}"


def fmt_pct(v: float, digits: int = 1, sign: bool = True) -> str:
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "—"
    return f"{v * 100:+.{digits}f}%" if sign else f"{v * 100:.{digits}f}%"


def fmt_money(v: float) -> str:
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "—"
    a = abs(v)
    if a >= 1e8:
        s = f"{v / 1e8:,.2f} 億"
    elif a >= 1e4:
        s = f"{v / 1e4:,.1f} 萬"
    else:
        s = f"{v:,.0f}"
    return s + " 元"


class StatTile(QFrame):
    """一格關鍵數字：標題（可連名詞）＋大字數值＋一行小字說明。"""

    def __init__(self, title: str, term: str | None = None, big: bool = True):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.t = label(title, "secondary")
        row.addWidget(self.t)
        if term:
            row.addWidget(HelpButton(term))
        row.addStretch(1)
        lay.addLayout(row)
        self.v = label("—", bold=True, size=Fonts.XL if big else Fonts.LG, mono=True)
        lay.addWidget(self.v)
        self.s = label("", "muted", wrap=True)
        self.s.setVisible(False)
        lay.addWidget(self.s)
        self._color_key = None
        self._value_for_color = None
        register_theme_callback(self, self._recolor)
        # Minimum：小字換行時磚塊會長高（不會被壓扁裁切）；同一列的磚塊由 grid 撐成一樣高
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay.addStretch(1)

    def set(self, value: str, sub: str = "", color_by: float | None = None, color: str | None = None):
        self.v.setText(value)
        self.s.setText(sub)
        self.s.setVisible(bool(sub))
        self._value_for_color = color_by
        self._color_key = color
        self._recolor()

    def _recolor(self):
        if self._color_key:
            c = getattr(Colors, self._color_key, self._color_key)
        elif self._value_for_color is not None:
            c = change_color(self._value_for_color)
        else:
            c = Colors.TEXT_PRIMARY
        self.v.setStyleSheet(f"color: {c};")


class InsightCard(QFrame):
    """白話體檢卡：標題＋數值＋一句話結論（顏色依多空）＋小白說明＋相關名詞。"""

    def __init__(self, ins):
        super().__init__()
        self.setObjectName("card")
        self.ins = ins
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.addWidget(label(ins.title, "secondary", bold=True))
        top.addStretch(1)
        self.val = label(ins.value, bold=True, mono=True)
        top.addWidget(self.val)
        lay.addLayout(top)
        self.head = label(ins.headline, wrap=True, bold=True)
        lay.addWidget(self.head)
        self.detail = ExplainLabel(ins.detail)
        lay.addWidget(self.detail)
        # 同一列的卡片會被拉成一樣高：多出來的空間集中在這裡，標題 / 結論 / 說明保持緊貼，「看懂」留在底部
        lay.addStretch(1)
        if ins.terms:
            row = QHBoxLayout()
            row.setSpacing(2)
            row.addWidget(label("看懂：", "muted"))
            for t in ins.terms:
                row.addWidget(TermButton(t))
            row.addStretch(1)
            lay.addLayout(row)
        register_theme_callback(self, self._recolor)
        self._recolor()

    def _recolor(self):
        c = {"up": Colors.UP, "down": Colors.DOWN}.get(self.ins.tone, Colors.TEXT_PRIMARY)
        self.head.setStyleSheet(f"color: {c};")
        self.setStyleSheet(f"QFrame#card {{ border-left: 3px solid {c if self.ins.tone != 'neutral' else Colors.BORDER_BRIGHT}; }}")


# ───────────────── 股票搜尋 ─────────────────
class SymbolSearch(QLineEdit):
    """輸入代號或名稱，下拉自動完成（例如打「台積」或「0050」）。按 Enter 送出。"""
    submitted = pyqtSignal(str)

    def __init__(self, placeholder: str = "輸入股票代號或名稱，例如 2330、0050、台積電、大盤"):
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self._model = QStringListModel([])
        comp = QCompleter(self._model, self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setMaxVisibleItems(12)
        comp.activated.connect(self._picked)
        self.setCompleter(comp)
        self.returnPressed.connect(lambda: self.submitted.emit(self._code(self.text())))

    @staticmethod
    def _code(text: str) -> str:
        t = text.strip()
        if "　" in t:
            return t.split("　")[0].strip()
        return t.split()[0] if t else t

    def set_symbols(self, symbols: list[dict]):
        items = ["大盤　台灣加權指數"] + [f"{s['id']}　{s['name']}" for s in symbols if s.get("kind") != "index"]
        self._model.setStringList(items)

    def _picked(self, text: str):
        code = text.split("　")[0].strip()
        self.setText(code)
        self.submitted.emit(code)


def grid(widgets: list[QWidget], cols: int, spacing: int = 10) -> QGridLayout:
    g = QGridLayout()
    g.setSpacing(spacing)
    for i, w in enumerate(widgets):
        g.addWidget(w, i // cols, i % cols)
    for c in range(cols):
        g.setColumnStretch(c, 1)
    return g


def clear_layout(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def themed_label(text: str, color_key: str, bold: bool = False) -> QLabel:
    lb = label(text, bold=bold)
    register_themed(lb, lambda: f"color: {getattr(Colors, color_key)};")
    return lb
