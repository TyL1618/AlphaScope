"""圖表元件（pyqtgraph），霓虹曲線風格：
深色圖底、淡格線（alpha 0.18）、霓虹曲線 = 2.2px 核心線 + 8px 半透明光暈（shadowPen）、虛線十字游標、
上方一排可勾選的色標（不用 pyqtgraph 內建圖例）。主題切換時全部重新上色。

X 軸一律用「第幾根 K 棒」（整數），DateAxis 再翻成日期：這樣假日不會在圖上留空白。
"""
from __future__ import annotations

import math

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen, QPicture, QBrush, QFont
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from alphascope.theme import Colors, Fonts, register_theme_callback

pg.setConfigOptions(antialias=True)


def _glow(color: str, alpha: int = 70) -> QColor:
    c = QColor(color)
    c.setAlpha(alpha)
    return c


def neon_pens(color: str, width: float = 2.2, glow: bool = True, dash: bool = False):
    pen = pg.mkPen(color, width=width)
    if dash:
        pen.setStyle(Qt.PenStyle.DashLine)
    shadow = pg.mkPen(_glow(color), width=width * 3.6) if glow else None
    return pen, shadow


def style_plot(pw: pg.PlotWidget, left_label: str = "", bottom_label: str = ""):
    pw.setBackground(Colors.CHART_BG)
    pi = pw.getPlotItem()
    pi.setMenuEnabled(False)
    pi.showGrid(x=True, y=True, alpha=0.18)
    pi.hideButtons()
    for ax_name in ("left", "bottom", "right"):
        ax = pi.getAxis(ax_name)
        ax.setTextPen(Colors.TEXT_SECONDARY)
        ax.setPen(pg.mkPen(Colors.BORDER))
    if left_label:
        pi.setLabel("left", left_label, color=Colors.TEXT_SECONDARY)
    if bottom_label:
        pi.setLabel("bottom", bottom_label, color=Colors.TEXT_SECONDARY)


class DateAxis(pg.AxisItem):
    """把整數 x（第幾根 K 棒）顯示成日期；跨度大顯示年、中等顯示年/月、小顯示月/日。"""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.dates: list[str] = []

    def set_dates(self, dates):
        self.dates = [str(d) for d in dates]

    def tickStrings(self, values, scale, spacing):
        out = []
        n = len(self.dates)
        for v in values:
            i = int(round(v))
            if n == 0 or i < 0 or i >= n:
                out.append("")
                continue
            d = self.dates[i]
            if spacing >= 400:
                out.append(d[:4])
            elif spacing >= 40:
                out.append(d[:7].replace("-", "/"))
            else:
                out.append(d[5:].replace("-", "/"))
        return out


class MonthAxis(pg.AxisItem):
    """x = 第幾個月 -> 顯示「第 N 年」。"""

    def tickStrings(self, values, scale, spacing):
        out = []
        for v in values:
            m = int(round(v))
            if m < 0:
                out.append("")
            elif m % 12 == 0:
                out.append(f"{m // 12} 年")
            else:
                out.append(f"{m // 12}年{m % 12}月")
        return out

    def tickValues(self, minVal, maxVal, size):
        span = max(1.0, maxVal - minVal)
        step = 12 if span <= 12 * 12 else 24 if span <= 12 * 25 else 60
        if span <= 24:
            step = 3
        start = math.ceil(minVal / step) * step
        return [(step, list(np.arange(start, maxVal + 1, step)))]


class MoneyAxis(pg.AxisItem):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.enableAutoSIPrefix(False)      # 刻度自己寫萬 / 億，不要再加 SI 倍率

    def tickStrings(self, values, scale, spacing):
        out = []
        for v in values:
            a = abs(v)
            if a >= 1e8:
                out.append(f"{v / 1e8:.1f}億")
            elif a >= 1e4:
                out.append(f"{v / 1e4:.0f}萬")
            else:
                out.append(f"{v:,.0f}")
        return out


class PctAxis(pg.AxisItem):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        # 不要 pyqtgraph 自動加「(x0.001)」之類的倍率字樣：刻度本身已經格式化成 %
        self.enableAutoSIPrefix(False)

    def tickStrings(self, values, scale, spacing):
        return [f"{v * 100:.0f}%" for v in values]


class CandleItem(pg.GraphicsObject):
    """K 線（台股紅漲綠跌）。資料量大時由 PriceChart 自動改畫收盤折線。"""

    def __init__(self):
        super().__init__()
        self._pic = QPicture()
        self._data = None
        self._rect = QRectF()

    def set_data(self, x, o, h, l, c):
        self._data = (np.asarray(x, float), np.asarray(o, float), np.asarray(h, float),
                      np.asarray(l, float), np.asarray(c, float))
        self.rebuild()

    def rebuild(self):
        self.prepareGeometryChange()
        self._pic = QPicture()
        if self._data is None or len(self._data[0]) == 0:
            self._rect = QRectF()
            self.update()
            return
        x, o, h, l, c = self._data
        p = QPainter(self._pic)
        up, dn, flat = QColor(Colors.UP), QColor(Colors.DOWN), QColor(Colors.FLAT)
        w = 0.36
        for i in range(len(x)):
            col = up if c[i] > o[i] else dn if c[i] < o[i] else flat
            pen = QPen(col)
            pen.setWidthF(0)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawLine(QPointF(x[i], l[i]), QPointF(x[i], h[i]))
            top, bot = max(o[i], c[i]), min(o[i], c[i])
            p.setBrush(QBrush(col))
            if top - bot <= 0:
                p.drawLine(QPointF(x[i] - w, c[i]), QPointF(x[i] + w, c[i]))
            else:
                p.drawRect(QRectF(x[i] - w, bot, 2 * w, top - bot))
        p.end()
        self._rect = QRectF(float(x.min()) - 1, float(np.nanmin(l)), float(x.max() - x.min()) + 2,
                            float(np.nanmax(h) - np.nanmin(l)) or 1.0)
        self.update()

    def paint(self, p, *args):
        p.drawPicture(0, 0, self._pic)

    def boundingRect(self):
        return self._rect


class SeriesToggles(QWidget):
    """上方色標列：每條線一個勾選框，顏色跟線一樣。"""

    def __init__(self, on_toggle):
        super().__init__()
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(12)
        self._lay.addStretch(1)
        self._on_toggle = on_toggle
        self._boxes: dict[str, tuple[QCheckBox, str]] = {}

    def set_items(self, items: list[tuple[str, str, bool]]):
        """items：[(名稱, Colors 屬性名或色碼, 預設是否勾選)]"""
        for cb, _ in self._boxes.values():
            cb.setParent(None)
            cb.deleteLater()
        self._boxes.clear()
        for name, color, on in items:
            cb = QCheckBox(name, self)
            cb.setChecked(on)
            cb.toggled.connect(lambda v, n=name: self._on_toggle(n, v))
            self._lay.insertWidget(self._lay.count() - 1, cb)
            self._boxes[name] = (cb, color)
        self.restyle()

    def restyle(self):
        for name, (cb, color) in self._boxes.items():
            c = _color(color)
            cb.setStyleSheet(
                f"QCheckBox {{ color: {c}; font-weight: bold; }}"
                f"QCheckBox::indicator {{ width: 12px; height: 12px; border-radius: 2px; }}"
                f"QCheckBox::indicator:checked {{ background: {c}; border: 1px solid {c}; }}"
                f"QCheckBox::indicator:unchecked {{ background: transparent; border: 1px solid {c}; }}")

    def is_on(self, name: str) -> bool:
        b = self._boxes.get(name)
        return b[0].isChecked() if b else True


def _color(token: str) -> str:
    if isinstance(token, str) and token.startswith("#"):
        return token
    if isinstance(token, str) and token.startswith("LINE"):
        i = int(token[4:]) if token[4:].isdigit() else 0
        return Colors.CHART_LINES[i % len(Colors.CHART_LINES)]
    return getattr(Colors, token, Colors.ACCENT)


class _Crosshair:
    def __init__(self, plots: list[pg.PlotWidget]):
        self.lines = []
        for pw in plots:
            pen = pg.mkPen(Colors.TEXT_SECONDARY, width=0.8)
            pen.setStyle(Qt.PenStyle.DashLine)
            v = pg.InfiniteLine(angle=90, movable=False, pen=pen)
            pw.addItem(v, ignoreBounds=True)
            v.setVisible(False)
            self.lines.append(v)
        self.h = None
        if plots:
            pen = pg.mkPen(Colors.TEXT_SECONDARY, width=0.8)
            pen.setStyle(Qt.PenStyle.DashLine)
            self.h = pg.InfiniteLine(angle=0, movable=False, pen=pen)
            plots[0].addItem(self.h, ignoreBounds=True)
            self.h.setVisible(False)

    def move(self, x, y=None):
        for v in self.lines:
            v.setVisible(True)
            v.setPos(x)
        if self.h is not None and y is not None:
            self.h.setVisible(True)
            self.h.setPos(y)

    def hide(self):
        for v in self.lines:
            v.setVisible(False)
        if self.h is not None:
            self.h.setVisible(False)

    def restyle(self):
        pen = pg.mkPen(Colors.TEXT_SECONDARY, width=0.8)
        pen.setStyle(Qt.PenStyle.DashLine)
        for v in self.lines + ([self.h] if self.h else []):
            v.setPen(pen)


class PriceChart(QWidget):
    """K 線 + 均線 + 成交量（上下兩張圖 X 連動）。滑鼠移動顯示當天數值；滾輪縮放、拖曳平移。"""
    CANDLE_MAX_VISIBLE = 420        # 畫面上超過這麼多根就改畫收盤折線（K 棒太密看不清楚）

    def __init__(self, show_volume: bool = True):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.readout = QLabel(" ")
        self.readout.setProperty("role", "secondary")
        f = self.readout.font()
        f.setFamily(Fonts.MONO)
        self.readout.setFont(f)
        top.addWidget(self.readout, 1)
        self.toggles = SeriesToggles(self._toggle)
        top.addWidget(self.toggles)
        lay.addLayout(top)

        self.axis = DateAxis(orientation="bottom")
        self.pw = pg.PlotWidget(axisItems={"bottom": self.axis})
        style_plot(self.pw)
        self.pw.getPlotItem().getAxis("left").setWidth(62)
        lay.addWidget(self.pw, 4)
        self.vol_pw = None
        if show_volume:
            self.vaxis = DateAxis(orientation="bottom")
            self.vol_pw = pg.PlotWidget(axisItems={"bottom": self.vaxis, "left": MoneyAxis(orientation="left")})
            style_plot(self.vol_pw)
            self.vol_pw.getPlotItem().getAxis("left").setWidth(62)
            self.vol_pw.setXLink(self.pw)
            self.vol_pw.setMaximumHeight(110)
            self.vol_pw.setMinimumHeight(70)
            self.pw.getPlotItem().hideAxis("bottom")
            lay.addWidget(self.vol_pw, 1)
        self.candles = CandleItem()
        self.pw.addItem(self.candles)
        pen, shadow = neon_pens(Colors.ACCENT, 1.6)
        self.close_line = pg.PlotDataItem(pen=pen, shadowPen=shadow)
        self.close_line.setDownsampling(auto=True, method="peak")
        self.pw.addItem(self.close_line)
        self.vol_bars = None
        self.overlays: dict[str, tuple[pg.PlotDataItem, str]] = {}
        self.markers: list = []
        self.cross = _Crosshair([self.pw] + ([self.vol_pw] if self.vol_pw else []))
        self.pd = None
        self._x = np.array([])
        self.pw.getViewBox().sigXRangeChanged.connect(self._on_xrange)
        self.pw.scene().sigMouseMoved.connect(self._on_mouse)
        if self.vol_pw:
            self.vol_pw.scene().sigMouseMoved.connect(lambda pos: self._on_mouse(pos, self.vol_pw))
        register_theme_callback(self, self.restyle)

    # ── 資料 ──
    def set_data(self, pd, overlays: list[tuple[str, np.ndarray, str, bool]] | None = None, show_last: int = 250):
        """overlays：[(名稱, 等長陣列, 顏色 token, 預設顯示)]，例如均線。"""
        self.pd = pd
        n = len(pd)
        self._x = np.arange(n, dtype=float)
        self.axis.set_dates(pd.dates)
        if self.vol_pw:
            self.vaxis.set_dates(pd.dates)
        self.candles.set_data(self._x, pd.open, pd.high, pd.low, pd.close)
        self.close_line.setData(self._x, pd.close)
        for item, _ in self.overlays.values():
            self.pw.removeItem(item)
        self.overlays.clear()
        items = []
        for name, arr, color, on in overlays or []:
            col = _color(color)
            pen, shadow = neon_pens(col, 1.6)
            it = pg.PlotDataItem(self._x, np.asarray(arr, float), pen=pen, shadowPen=shadow, connect="finite")
            it.setDownsampling(auto=True, method="peak")
            it.setVisible(on)
            self.pw.addItem(it)
            self.overlays[name] = (it, color)
            items.append((name, color, on))
        self.toggles.set_items(items)
        if self.vol_pw is not None:
            if self.vol_bars is not None:
                self.vol_pw.removeItem(self.vol_bars)
            up = pd.close >= pd.open
            brushes = [pg.mkBrush(_glow(Colors.UP, 170) if u else _glow(Colors.DOWN, 170)) for u in up]
            self.vol_bars = pg.BarGraphItem(x=self._x, height=pd.volume / 1000.0, width=0.7, brushes=brushes,
                                            pen=pg.mkPen(None))
            self.vol_pw.addItem(self.vol_bars)
            self.vol_pw.getPlotItem().setLabel("left", "張", color=Colors.TEXT_MUTED)
        self.clear_markers()
        self.show_last(show_last)

    def show_last(self, k: int):
        n = len(self._x)
        if n == 0:
            return
        k = n if k <= 0 else min(k, n)
        self.pw.setXRange(n - k - 0.5, n - 0.5 + max(2, k * 0.02), padding=0)

    def add_markers(self, trades: list[dict]):
        """回測買賣點：買 = 紅色向上三角形（在 K 棒下方）、賣 = 綠色向下三角形（在上方）。"""
        self.clear_markers()
        if self.pd is None or not trades:
            return
        bx, by, sx, sy = [], [], [], []
        for t in trades:
            i = t["entry_i"]
            bx.append(i)
            by.append(self.pd.low[i] * 0.985)
            if not t.get("open"):
                j = t["exit_i"]
                sx.append(j)
                sy.append(self.pd.high[j] * 1.015)
        b = pg.ScatterPlotItem(bx, by, symbol="t1", size=11, brush=pg.mkBrush(Colors.UP), pen=pg.mkPen(None))
        s = pg.ScatterPlotItem(sx, sy, symbol="t", size=11, brush=pg.mkBrush(Colors.DOWN), pen=pg.mkPen(None))
        for it in (b, s):
            self.pw.addItem(it)
            self.markers.append(it)

    def clear_markers(self):
        for it in self.markers:
            self.pw.removeItem(it)
        self.markers.clear()

    def _toggle(self, name: str, on: bool):
        it = self.overlays.get(name)
        if it:
            it[0].setVisible(on)

    # ── 互動 ──
    def _on_xrange(self, *_):
        if self.pd is None or len(self._x) == 0:
            return
        x0, x1 = self.pw.getViewBox().viewRange()[0]
        i0, i1 = max(0, int(math.floor(x0))), min(len(self._x), int(math.ceil(x1)) + 1)
        if i1 <= i0:
            return
        many = (i1 - i0) > self.CANDLE_MAX_VISIBLE
        self.candles.setVisible(not many)
        self.close_line.setVisible(many)
        lo = np.nanmin(self.pd.low[i0:i1])
        hi = np.nanmax(self.pd.high[i0:i1])
        for name, (it, _) in self.overlays.items():
            if it.isVisible():
                _, y = it.getData()
                if y is not None and len(y) >= i1:
                    seg = y[i0:i1]
                    seg = seg[np.isfinite(seg)]
                    if len(seg):
                        lo, hi = min(lo, seg.min()), max(hi, seg.max())
        pad = (hi - lo) * 0.06 or hi * 0.02 or 1
        self.pw.setYRange(lo - pad, hi + pad, padding=0)
        if self.vol_pw is not None:
            vmax = np.nanmax(self.pd.volume[i0:i1]) / 1000.0
            self.vol_pw.setYRange(0, max(vmax * 1.1, 1), padding=0)

    def _on_mouse(self, pos, src=None):
        if self.pd is None or len(self._x) == 0:
            return
        pw = src or self.pw
        if not pw.sceneBoundingRect().contains(pos):
            self.cross.hide()
            return
        mp = pw.getViewBox().mapSceneToView(pos)
        i = int(round(mp.x()))
        if i < 0 or i >= len(self._x):
            self.cross.hide()
            return
        self.cross.move(i, mp.y() if pw is self.pw else None)
        p = self.pd
        chg = (p.close[i] / p.close[i - 1] - 1) if i > 0 and p.close[i - 1] else float("nan")
        col = Colors.UP if chg > 0 else Colors.DOWN if chg < 0 else Colors.TEXT_SECONDARY
        parts = [f"{p.dates[i]}", f"開 {p.open[i]:,.2f}", f"高 {p.high[i]:,.2f}", f"低 {p.low[i]:,.2f}",
                 f"<span style='color:{col}'>收 {p.close[i]:,.2f} ({chg * 100:+.2f}%)</span>",
                 f"量 {p.volume[i] / 1000:,.0f} 張"]
        for name, (it, color) in self.overlays.items():
            if it.isVisible():
                _, y = it.getData()
                if y is not None and i < len(y) and np.isfinite(y[i]):
                    parts.append(f"<span style='color:{_color(color)}'>{name} {y[i]:,.2f}</span>")
        self.readout.setText("　".join(parts))

    def restyle(self):
        style_plot(self.pw)
        if self.vol_pw:
            style_plot(self.vol_pw)
        self.candles.rebuild()
        pen, shadow = neon_pens(Colors.ACCENT, 1.6)
        self.close_line.setPen(pen)
        self.close_line.setShadowPen(shadow)
        for name, (it, color) in self.overlays.items():
            pen, shadow = neon_pens(_color(color), 1.6)
            it.setPen(pen)
            it.setShadowPen(shadow)
        if self.pd is not None and self.vol_bars is not None:
            up = self.pd.close >= self.pd.open
            self.vol_bars.setOpts(brushes=[pg.mkBrush(_glow(Colors.UP, 170) if u else _glow(Colors.DOWN, 170)) for u in up])
        self.toggles.restyle()
        self.cross.restyle()


class LineChart(QWidget):
    """多條折線（資產曲線、比較圖）。x 軸可選：dates（日期）/ months（第幾年）/ 數字。"""

    def __init__(self, x_mode: str = "dates", y_mode: str = "money", height: int | None = None):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.readout = QLabel(" ")
        self.readout.setProperty("role", "secondary")
        f = self.readout.font()
        f.setFamily(Fonts.MONO)
        self.readout.setFont(f)
        top.addWidget(self.readout, 1)
        self.toggles = SeriesToggles(self._toggle)
        top.addWidget(self.toggles)
        lay.addLayout(top)
        self.x_mode, self.y_mode = x_mode, y_mode
        axes = {}
        if x_mode == "dates":
            self.axis = DateAxis(orientation="bottom")
            axes["bottom"] = self.axis
        elif x_mode == "months":
            axes["bottom"] = MonthAxis(orientation="bottom")
        if y_mode == "money":
            axes["left"] = MoneyAxis(orientation="left")
        elif y_mode == "pct":
            axes["left"] = PctAxis(orientation="left")
        self.pw = pg.PlotWidget(axisItems=axes)
        style_plot(self.pw)
        self.pw.getPlotItem().getAxis("left").setWidth(62)
        if height:
            self.pw.setMinimumHeight(height)
        lay.addWidget(self.pw, 1)
        self.series: dict[str, tuple[pg.PlotDataItem, str, dict]] = {}
        self.fills: list = []
        self.extra: list = []
        self.dates: list[str] = []
        self.cross = _Crosshair([self.pw])
        self.pw.scene().sigMouseMoved.connect(self._on_mouse)
        register_theme_callback(self, self.restyle)

    def clear(self):
        for it, *_ in self.series.values():
            self.pw.removeItem(it)
        for it in self.fills + self.extra:
            self.pw.removeItem(it)
        self.series.clear()
        self.fills.clear()
        self.extra.clear()

    def set_series(self, series: list[dict], dates=None, x=None):
        """series：[{name, y, color, width=2.2, dash=False, glow=True, on=True, fmt='money'}]"""
        self.clear()
        n = len(series[0]["y"]) if series else 0
        self._x = np.asarray(x, float) if x is not None else np.arange(n, dtype=float)
        if dates is not None and self.x_mode == "dates":
            self.dates = [str(d) for d in dates]
            self.axis.set_dates(self.dates)
        items = []
        for s in series:
            col = _color(s["color"])
            pen, shadow = neon_pens(col, s.get("width", 2.2), s.get("glow", True), s.get("dash", False))
            it = pg.PlotDataItem(self._x, np.asarray(s["y"], float), pen=pen, shadowPen=shadow, connect="finite")
            it.setDownsampling(auto=True, method="peak")
            it.setVisible(s.get("on", True))
            self.pw.addItem(it)
            self.series[s["name"]] = (it, s["color"], s)
            items.append((s["name"], s["color"], s.get("on", True)))
        self.toggles.set_items(items)
        self.pw.getPlotItem().enableAutoRange()
        self.pw.autoRange(padding=0.04)

    def add_band(self, lo, hi, color: str, alpha: int = 40):
        a = pg.PlotDataItem(self._x, np.asarray(lo, float), pen=pg.mkPen(None))
        b = pg.PlotDataItem(self._x, np.asarray(hi, float), pen=pg.mkPen(None))
        fill = pg.FillBetweenItem(a, b, brush=pg.mkBrush(_glow(_color(color), alpha)))
        fill._color_token, fill._alpha = color, alpha
        self.pw.addItem(fill)
        self.fills.append(fill)
        self.extra += [a, b]

    def add_hline(self, y: float, color: str = "TEXT_MUTED", label: str = ""):
        pen = pg.mkPen(_color(color), width=1)
        pen.setStyle(Qt.PenStyle.DashLine)
        ln = pg.InfiniteLine(pos=y, angle=0, pen=pen,
                             label=label or None,
                             labelOpts={"position": 0.02, "color": _color(color), "anchors": [(0, 1), (0, 1)]})
        self.pw.addItem(ln)
        self.extra.append(ln)

    def add_vline(self, x: float, color: str = "TEXT_MUTED", label: str = ""):
        pen = pg.mkPen(_color(color), width=1)
        pen.setStyle(Qt.PenStyle.DotLine)
        ln = pg.InfiniteLine(pos=x, angle=90, pen=pen, label=label or None,
                             labelOpts={"position": 0.92, "color": _color(color)})
        self.pw.addItem(ln)
        self.extra.append(ln)

    def _toggle(self, name, on):
        s = self.series.get(name)
        if s:
            s[0].setVisible(on)

    def _fmt(self, v, mode):
        if not np.isfinite(v):
            return "—"
        if mode == "pct":
            return f"{v * 100:+.1f}%"
        if mode == "money":
            return f"{v:,.0f}"
        return f"{v:,.2f}"

    def _on_mouse(self, pos):
        if not self.series or not self.pw.sceneBoundingRect().contains(pos):
            self.cross.hide()
            return
        mp = self.pw.getViewBox().mapSceneToView(pos)
        i = int(np.clip(np.searchsorted(self._x, mp.x()), 0, len(self._x) - 1))
        if i > 0 and abs(self._x[i - 1] - mp.x()) < abs(self._x[i] - mp.x()):
            i -= 1
        self.cross.move(self._x[i], mp.y())
        if self.x_mode == "dates" and self.dates:
            head = self.dates[i] if i < len(self.dates) else ""
        elif self.x_mode == "months":
            m = int(self._x[i])
            head = f"第 {m // 12} 年 {m % 12} 個月"
        else:
            head = f"{self._x[i]:g}"
        parts = [head]
        for name, (it, color, s) in self.series.items():
            if it.isVisible():
                y = s["y"]
                if i < len(y):
                    parts.append(f"<span style='color:{_color(color)}'>{name} {self._fmt(float(y[i]), s.get('fmt', self.y_mode))}</span>")
        self.readout.setText("　".join(parts))

    def restyle(self):
        style_plot(self.pw)
        for name, (it, color, s) in self.series.items():
            pen, shadow = neon_pens(_color(color), s.get("width", 2.2), s.get("glow", True), s.get("dash", False))
            it.setPen(pen)
            it.setShadowPen(shadow)
        for f in self.fills:
            f.setBrush(pg.mkBrush(_glow(_color(f._color_token), f._alpha)))
        self.toggles.restyle()
        self.cross.restyle()


class HistChart(QWidget):
    """報酬分布直方圖：主分布（實心柱）＋基準分布（外框線）＋中位數 / 0 的直線。"""

    def __init__(self, height: int = 200):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.pw = pg.PlotWidget(axisItems={"bottom": PctAxis(orientation="bottom"), "left": PctAxis(orientation="left")})
        style_plot(self.pw)
        self.pw.setMinimumHeight(height)
        self.pw.setMaximumHeight(max(height, 300))
        self.pw.getPlotItem().getAxis("left").setWidth(44)
        lay.addWidget(self.pw)
        self._args = None
        register_theme_callback(self, self._redraw)

    def set_data(self, values, base=None, bins: int = 24, marks: list[tuple[float, str, str]] | None = None,
                 neutral: bool = False):
        """neutral=True：柱子不分漲跌一律灰色（例如「隨機對照」的分布，重點是你的策略那條線落在哪）。"""
        self._args = (np.asarray(values, float), None if base is None else np.asarray(base, float), bins,
                      marks or [], neutral)
        self._redraw()

    def _redraw(self):
        style_plot(self.pw)
        self.pw.clear()
        if self._args is None:
            return
        v, base, bins, marks, neutral = self._args
        v = v[np.isfinite(v)]
        if len(v) == 0:
            return
        allv = np.concatenate([v, base[np.isfinite(base)]]) if base is not None else v
        lo, hi = np.percentile(allv, 1), np.percentile(allv, 99)
        if hi <= lo:
            hi = lo + 1e-3
        edges = np.linspace(lo, hi, bins + 1)
        cnt, _ = np.histogram(np.clip(v, lo, hi), edges)
        share = cnt / max(1, len(v))
        centers = (edges[:-1] + edges[1:]) / 2
        width = (edges[1] - edges[0]) * 0.85
        if neutral:
            brushes = [pg.mkBrush(_glow(Colors.TEXT_MUTED, 170)) for _ in centers]
        else:
            brushes = [pg.mkBrush(_glow(Colors.UP if c > 0 else Colors.DOWN, 190)) for c in centers]
        self.pw.addItem(pg.BarGraphItem(x=centers, height=share, width=width, brushes=brushes, pen=pg.mkPen(None)))
        if base is not None and len(base[np.isfinite(base)]):
            b = base[np.isfinite(base)]
            bc, _ = np.histogram(np.clip(b, lo, hi), edges)
            bs = bc / max(1, len(b))
            pen = pg.mkPen(Colors.TEXT_SECONDARY, width=1.4)
            pen.setStyle(Qt.PenStyle.DashLine)
            self.pw.plot(np.repeat(edges, 2)[1:-1], np.repeat(bs, 2), pen=pen)
        for k, (x, color, text) in enumerate(marks):
            pen = pg.mkPen(_color(color), width=1.5)
            pen.setStyle(Qt.PenStyle.DashLine)
            # 標籤高度錯開、放在線的右側，兩條線很近時文字才不會疊在一起
            self.pw.addItem(pg.InfiniteLine(pos=x, angle=90, pen=pen, label=text or None,
                                            labelOpts={"position": 0.93 - 0.12 * k, "color": _color(color),
                                                       "anchors": [(0, 0.5), (0, 0.5)]}))
        self.pw.getPlotItem().getAxis("left").setLabel("佔比", color=Colors.TEXT_MUTED)


class HeatmapChart(QWidget):
    """參數熱圖：格子顏色 = 年化報酬（紅 = 賺、綠 = 賠，台股配色），每格標數字，目前參數加框。"""

    def __init__(self, height: int = 300):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.pw = pg.PlotWidget()
        style_plot(self.pw)
        self.pw.setMinimumHeight(height)
        self.pw.getPlotItem().showGrid(x=False, y=False)
        self.pw.setMouseEnabled(x=False, y=False)
        lay.addWidget(self.pw)
        self._sens = None
        register_theme_callback(self, self._redraw)

    def set_data(self, sens: dict):
        self._sens = sens
        self._redraw()

    def _redraw(self):
        style_plot(self.pw)
        self.pw.getPlotItem().showGrid(x=False, y=False)
        self.pw.clear()
        s = self._sens
        if not s:
            return
        g = s["grid"]
        ny, nx = g.shape
        finite = g[np.isfinite(g)]
        amp = max(0.02, float(np.nanmax(np.abs(finite)))) if len(finite) else 0.1
        up, dn, mid = QColor(Colors.UP), QColor(Colors.DOWN), QColor(Colors.BG_ELEVATED)
        f = QFont(Fonts.MONO)
        f.setPointSize(Fonts.SM)
        f.setBold(True)
        # 邊框一律用 cosmetic pen（寬度以螢幕像素計）：非 cosmetic 的寬度 1 是「1 個資料單位」= 一整格，會把格子蓋掉
        grid_pen = QPen(QColor(Colors.CHART_BG))
        grid_pen.setCosmetic(True)
        grid_pen.setWidthF(2)
        texts = []
        for iy in range(ny):
            for ix in range(nx):
                v = g[iy, ix]
                if not np.isfinite(v):
                    col = QColor(Colors.BG_DARKER)
                else:
                    t = min(1.0, abs(v) / amp)
                    tgt = up if v > 0 else dn
                    col = QColor(int(mid.red() + (tgt.red() - mid.red()) * t),
                                 int(mid.green() + (tgt.green() - mid.green()) * t),
                                 int(mid.blue() + (tgt.blue() - mid.blue()) * t))
                rect = pg.QtWidgets.QGraphicsRectItem(ix, iy, 1, 1)
                rect.setBrush(QBrush(col))
                rect.setPen(grid_pen)
                self.pw.addItem(rect)
                if np.isfinite(v):
                    texts.append((ix, iy, f"{v * 100:.1f}"))
        for ix, iy, txt in texts:            # 文字最後才加，才不會被後面的格子蓋住
            ti = pg.TextItem(txt, color=Colors.TEXT_PRIMARY, anchor=(0.5, 0.5))
            ti.setFont(f)
            ti.setPos(ix + 0.5, iy + 0.5)
            self.pw.addItem(ti)
        cur = s.get("current")
        if cur:
            r = pg.QtWidgets.QGraphicsRectItem(cur[0], cur[1], 1, 1)
            pen = QPen(QColor(Colors.ACCENT))
            pen.setCosmetic(True)
            pen.setWidthF(3)
            r.setPen(pen)
            r.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            self.pw.addItem(r)
        pi = self.pw.getPlotItem()
        xs, ys = s["xs"], s["ys"]
        pi.getAxis("bottom").setTicks([[(i + 0.5, f"{xs[i]:g}") for i in range(nx)]])
        pi.getAxis("left").setTicks([[(i + 0.5, f"{ys[i]:g}") for i in range(ny)]])
        pi.setLabel("bottom", s["lx"], color=Colors.TEXT_SECONDARY)
        pi.setLabel("left", s["ly"], color=Colors.TEXT_SECONDARY)
        self.pw.setXRange(0, nx, padding=0.02)
        self.pw.setYRange(0, ny, padding=0.02)


class Sparkline(pg.PlotWidget):
    """市場總覽卡片裡的小走勢圖（無座標軸）。"""

    def __init__(self, height: int = 44):
        super().__init__()
        self.setFixedHeight(height)
        self.setBackground(None)
        pi = self.getPlotItem()
        pi.hideAxis("left")
        pi.hideAxis("bottom")
        pi.setMenuEnabled(False)
        pi.hideButtons()
        self.setMouseEnabled(x=False, y=False)
        self._y = None
        register_theme_callback(self, self._redraw)

    def set_data(self, y):
        self._y = np.asarray(y, float)
        self._redraw()

    def _redraw(self):
        self.clear()
        self.setBackground(None)
        if self._y is None or len(self._y) < 2:
            return
        col = Colors.UP if self._y[-1] >= self._y[0] else Colors.DOWN
        pen, shadow = neon_pens(col, 1.6)
        self.plot(self._y, pen=pen, shadowPen=shadow)
        self.autoRange(padding=0.08)
