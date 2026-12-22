"""積木策略編輯視窗（策略實驗室用）。積木定義與檢查都在 backtest/blocks.py。"""
from __future__ import annotations

import copy

from PyQt6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLineEdit, QPushButton,
                             QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from alphascope.backtest import blocks
from alphascope.ui import widgets as W

BLANK = {"name": "我的積木策略", "entry": [{"type": "close_above_ma", "params": {"n": 60}}], "entry_mode": "all",
         "exit": [{"type": "close_below_ma", "params": {"n": 60}}], "exit_mode": "any",
         "stop_loss": 10, "take_profit": 0, "max_days": 0}
SIDES = (("entry", "什麼時候買", (("all", "全部成立才買"), ("any", "任一成立就買")), "rsi_below"),
         ("exit", "什麼時候賣", (("any", "任一成立就賣"), ("all", "全部成立才賣")), "rsi_above"))


def new_condition(kind: str) -> dict:
    return {"type": kind, "params": {p.key: p.default for p in blocks.BLOCKS[kind].params}}


def spin(value, lo, hi, step, is_int, on_change) -> QSpinBox:
    box = QSpinBox() if is_int else QDoubleSpinBox()
    if not is_int:
        box.setDecimals(1)
    box.setRange(int(lo) if is_int else lo, int(hi) if is_int else hi)
    box.setSingleStep(int(step) if is_int else step)
    box.setValue(int(value) if is_int else float(value))
    box.valueChanged.connect(on_change)
    return box


class BlockDialog(QDialog):
    """exec() 回傳 Accepted 時：self.result_spec 是整理過的 spec（deleted=True 表示使用者按了刪除）。"""

    def __init__(self, parent, spec: dict, can_delete: bool = False):
        super().__init__(parent)
        self.setWindowTitle("積木策略")
        self.resize(720, 620)
        self.spec = copy.deepcopy(spec)
        self.result_spec = None
        self.save = self.deleted = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)
        lay.addWidget(W.label("用條件積木組出自己的買賣規則。停損停利看收盤價，隔天開盤才賣；填 0 代表不使用。", "muted", wrap=True))
        name_row = QHBoxLayout()
        name_row.addWidget(W.label("策略名稱"))
        self.name = QLineEdit(self.spec.get("name", ""))
        self.name.setMaxLength(30)
        name_row.addWidget(self.name, 1)
        lay.addLayout(name_row)

        self.body = QVBoxLayout()
        self.body.setSpacing(6)
        holder = QWidget()
        holder.setLayout(self.body)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(holder)
        lay.addWidget(area, 1)

        stops = QHBoxLayout()
        for key, text in (("stop_loss", "停損 %"), ("take_profit", "停利 %"), ("max_days", "最多抱幾天")):
            stops.addWidget(W.label(text))
            lo, hi = blocks.LIMITS[key]
            stops.addWidget(spin(self.spec.get(key, 0), lo, hi, 1, True,
                                 lambda v, k=key: self.spec.__setitem__(k, v)), 1)
        lay.addLayout(stops)
        self.error = W.label("", "muted", wrap=True)
        lay.addWidget(self.error)

        row = QHBoxLayout()
        if can_delete:
            rm = QPushButton("刪除這個策略")
            rm.setProperty("cls", "ghost")
            rm.clicked.connect(self._delete)
            row.addWidget(rm)
        row.addStretch(1)
        for text, save, cls in (("取消", None, "ghost"), ("只套用", False, "ghost"), ("儲存並套用", True, "primary")):
            b = QPushButton(text)
            b.setProperty("cls", cls)
            b.clicked.connect(self.reject if save is None else (lambda _=False, s=save: self._done(s)))
            row.addWidget(b)
        lay.addLayout(row)
        self._draw()

    def _draw(self):
        W.clear_layout(self.body)
        for side, title, modes, extra in SIDES:
            head = QHBoxLayout()
            head.addWidget(W.label(title, "section"))
            head.addStretch(1)
            mode = QComboBox()
            for key, text in modes:
                mode.addItem(text, key)
            mode.setCurrentIndex(max(0, mode.findData(self.spec.get(f"{side}_mode"))))
            mode.currentIndexChanged.connect(lambda _i, m=mode, s=side: self.spec.__setitem__(f"{s}_mode", m.currentData()))
            mode.setVisible(len(self.spec[side]) > 1)
            head.addWidget(mode)
            self.body.addLayout(head)
            for i, cond in enumerate(self.spec[side]):
                self.body.addWidget(self._row(side, i, cond))
            add = QPushButton("＋ 加條件")
            add.setProperty("cls", "ghost")
            add.setEnabled(len(self.spec[side]) < blocks.MAX_BLOCKS)
            add.clicked.connect(lambda _=False, s=side, k=extra: self._add(s, k))
            line = QHBoxLayout()
            line.addWidget(add)
            line.addStretch(1)
            self.body.addLayout(line)
        self.body.addStretch(1)

    def _row(self, side: str, i: int, cond: dict) -> QWidget:
        block = blocks.BLOCKS[cond["type"]]
        card = W.Card()
        top = QHBoxLayout()
        pick = QComboBox()
        for key, b in blocks.BLOCKS.items():
            pick.addItem(b.label, key)
        pick.setCurrentIndex(pick.findData(cond["type"]))
        pick.currentIndexChanged.connect(lambda _i, c=pick, s=side, n=i: self._change(s, n, c.currentData()))
        top.addWidget(pick, 1)
        if block.term:
            top.addWidget(W.HelpButton(block.term))
        for p in block.params:
            top.addWidget(W.label(p.label, "secondary"))
            top.addWidget(spin(cond["params"][p.key], p.lo, p.hi, p.step, p.is_int,
                               lambda v, c=cond, k=p.key: c["params"].__setitem__(k, v)))
        rm = QPushButton("✕")
        rm.setProperty("cls", "ghost")
        rm.setToolTip("移除這個條件")
        rm.clicked.connect(lambda _=False, s=side, n=i: self._remove(s, n))
        top.addWidget(rm)
        card.add(top)
        return card

    def _later(self, fn):
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, lambda: (fn(), self._draw()))     # 別在元件自己的訊號裡把它刪掉

    def _change(self, side, i, kind):
        self._later(lambda: self.spec[side].__setitem__(i, new_condition(kind)))

    def _add(self, side, kind):
        self._later(lambda: self.spec[side].append(new_condition(kind)))

    def _remove(self, side, i):
        self._later(lambda: self.spec[side].pop(i))

    def _done(self, save: bool):
        self.spec["name"] = self.name.text()
        try:
            self.result_spec = blocks.clean(self.spec)
        except ValueError as e:
            self.error.setText(str(e))
            return
        self.save = save
        self.accept()

    def _delete(self):
        self.deleted = True
        self.accept()
