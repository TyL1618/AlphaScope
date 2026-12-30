"""「如果當時買了」：選一批名單、勾股票、填買進價與股數，看抱到某一天賺賠多少。簡易版與完整版共用。

計算在 tracking.what_if()；結果固定跟「整批都買」和「都買 0050」放在一起，避免只看自己挑中的。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QHeaderView, QPushButton,
                             QSpinBox)

from alphascope.analysis import tracking
from alphascope.theme import Colors, change_color, register_themed
from alphascope.ui import widgets as W
from alphascope.ui.pages.calc_page import money_spin
from alphascope.ui.pages.stock_page import cell, table

HEADS = ["買", "名次", "股票", "買進價", "股數", "股價", "賺賠", "漲跌"]


class WhatIfCard(W.Card):
    def __init__(self, ctx, lite: bool = False):
        super().__init__("如果當時買了")
        self.ctx, self.lite = ctx, lite
        self.batches, self.items, self.fields = [], [], {}
        self._filling = False
        self.intro = W.label(tracking.WHAT_IF_INTRO, "secondary", wrap=True)
        self.add(self.intro)

        bar = QHBoxLayout()
        self.batch_box, self.day_box = QComboBox(), QComboBox()
        self.batch_box.setMinimumWidth(170)
        self.day_box.setMinimumWidth(210)
        self.batch_box.currentIndexChanged.connect(lambda _i: self._load())
        self.day_box.currentIndexChanged.connect(lambda _i: self._update())
        bar.addWidget(self.batch_box)
        bar.addWidget(self.day_box)
        bar.addSpacing(16)
        for text, on in (("全選", True), ("全不選", False)):
            b = QPushButton(text)
            b.setProperty("cls", "ghost")
            b.clicked.connect(lambda _=False, v=on: self._select_all(v))
            bar.addWidget(b)
        self.mode = QComboBox()
        self.mode.addItem("每檔買", "shares")
        self.mode.addItem("每檔最多花", "money")
        self.mode.setMinimumWidth(130)
        bar.addWidget(self.mode)
        self.all_shares = self._shares_spin(tracking.WHAT_IF_SHARES)
        self.all_shares.valueChanged.connect(self._set_all_shares)
        bar.addWidget(self.all_shares)
        cfg = getattr(ctx, "cfg", {})
        self.all_money = money_spin(float(cfg.get("what_if_money", tracking.WHAT_IF_MONEY)), 1000)
        self.all_money.setMinimum(1)
        self.all_money.setMinimumWidth(130)
        self.all_money.valueChanged.connect(lambda v: self._remember("what_if_money", v))
        bar.addWidget(self.all_money)
        self.mode.setCurrentIndex(1 if cfg.get("what_if_mode") == "money" else 0)
        self.mode.currentIndexChanged.connect(lambda _i: self._remember("what_if_mode", self.mode.currentData()))
        self._show_mode()
        bar.addStretch(1)
        self.add(bar)

        self.total = W.label("", wrap=True, bold=True, size=13)
        self.add(self.total)
        self.compare = QGridLayout()
        self.compare.setHorizontalSpacing(26)
        self.compare.setColumnStretch(3, 1)
        self.add(self.compare)
        warn = W.label("⚠ " + tracking.WHAT_IF_WARN, wrap=True, bold=True)
        register_themed(warn, lambda: f"color: {Colors.WARNING};")
        self.add(warn)
        self.grid = table(HEADS, 240, fit=True)
        self.grid.horizontalHeader().setStretchLastSection(False)
        self.grid.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.ranks = W.label("", "muted", wrap=True)
        self.add(self.ranks)
        self.add(self.grid)
        self.add(W.label(tracking.WHAT_IF_HOW, "muted", wrap=True))
        self._show_body(False)

    @staticmethod
    def _shares_spin(value: int) -> QSpinBox:
        s = QSpinBox()
        s.setRange(0, 100_000_000)                 # 0：金額不夠買 1 股
        s.setGroupSeparatorShown(True)
        s.setSuffix(" 股")
        s.setValue(value)
        s.setMinimumWidth(110)
        return s

    def _show_body(self, on: bool):
        for w in (self.batch_box, self.day_box, self.mode, self.all_shares, self.all_money, self.grid, self.total):
            w.setEnabled(on)

    def set_batches(self, batches: list[dict]):
        """重新整理資料；使用者選的那一批還在就留著，連同改過的勾選、價格與股數。"""
        chosen = self.batch_box.currentData()
        edited = {s: (on.isChecked(), p.value(), q.value()) for s, (on, p, q) in self.fields.items()}
        self.batches = [b for b in batches if b["days"] and tracking.what_if_items(b, self.lite)]
        self._show_body(bool(self.batches))
        if not self.batches:
            self.intro.setText("最早的名單還沒到買進那天，明天再來看。" if batches else "還沒有紀錄。收盤後掃描一次，名單就會存下來。")
            return
        self.intro.setText(tracking.WHAT_IF_INTRO)
        self.batch_box.blockSignals(True)
        self.batch_box.clear()
        for b in self.batches:
            self.batch_box.addItem(f"{b['date'][5:].replace('-', '/')} 的推薦", b["date"])
        k = self.batch_box.findData(chosen) if chosen else -1
        if k < 0:                                   # 最近一批滿 5 天的；都還沒滿就看最早的那批
            k = next((i for i, b in enumerate(self.batches) if b["days"] >= 5), len(self.batches) - 1)
        self.batch_box.setCurrentIndex(k)
        self.batch_box.blockSignals(False)
        self._load()
        if self.batch_box.currentData() == chosen:
            self._filling = True
            for s, (on, p, q) in self.fields.items():
                if s in edited:
                    on.setChecked(edited[s][0])
                    p.setValue(edited[s][1])
                    q.setValue(edited[s][2])
            self._filling = False
            self._update()

    def _load(self):
        k = self.batch_box.currentIndex()
        if not 0 <= k < len(self.batches):
            return
        self._filling = True
        batch = self.batches[k]
        self.items = tracking.what_if_items(batch, self.lite)
        self.ranks.setText(tracking.rank_note(self.items))
        ranked = any(it["rank"] for it in self.items)
        self.day_box.clear()
        for n in range(batch["days"], 0, -1):
            self.day_box.addItem(f"到現在（第 {n} 個交易日）" if n == batch["days"] else f"抱 {n} 個交易日", n)
        self.fields = {}
        self.grid.setRowCount(0)
        self.grid.setRowCount(len(self.items))
        for i, it in enumerate(self.items):
            on, price, shares = QCheckBox(), QDoubleSpinBox(), self._shares_spin(self._shares_for(it["held"]["entry"]))
            on.setChecked(True)
            price.setRange(0.01, 1_000_000)
            price.setDecimals(2)
            price.setGroupSeparatorShown(True)
            price.setMinimumWidth(110)
            price.setValue(it["held"]["entry"])
            on.toggled.connect(lambda _v: self._update())
            price.valueChanged.connect(lambda v, q=shares: self._price_changed(v, q))
            shares.valueChanged.connect(lambda _v: self._update())
            self.fields[it["symbol"]] = (on, price, shares)
            for col, w in ((0, on), (3, price), (4, shares)):
                self.grid.setCellWidget(i, col, w)
            self.grid.setItem(i, 1, cell(tracking.rank_text(it["rank"], ranked) or "—"))
            self.grid.setItem(i, 2, cell(f"{it['symbol']} {it['name']}", align_right=False))
            self.grid.setRowHeight(i, 38)
        self.grid.setFixedHeight(self.grid.horizontalHeader().sizeHint().height() + 38 * min(len(self.items), 8) + 6)
        self._filling = False
        self._update()

    def _select_all(self, on: bool):
        self._filling = True
        for box, _p, _s in self.fields.values():
            box.setChecked(on)
        self._filling = False
        self._update()

    def _by_money(self) -> bool:
        return self.mode.currentData() == "money"

    def _shares_for(self, price: float) -> int:
        """用金額：不超過這個金額（含手續費）最多幾股。"""
        return self.ctx.costs().max_shares(self.all_money.value(), price) if self._by_money() else self.all_shares.value()

    def _show_mode(self):
        self.all_shares.setVisible(not self._by_money())
        self.all_money.setVisible(self._by_money())

    def _remember(self, key: str, value):
        if hasattr(self.ctx, "cfg"):
            self.ctx.cfg[key] = value
            self.ctx.save()
        self._show_mode()
        self._refill()

    def _price_changed(self, price: float, shares: QSpinBox):
        if self._filling:
            return
        if self._by_money():
            self._filling = True
            shares.setValue(self._shares_for(price))
            self._filling = False
        self._update()

    def _set_all_shares(self, _n: int):
        self._refill()

    def _refill(self):
        self._filling = True
        for _b, price, shares in self.fields.values():
            shares.setValue(self._shares_for(price.value()))
        self._filling = False
        self._update()

    def _update(self):
        n = self.day_box.currentData()
        if self._filling or not n or not self.fields:
            return
        batch = self.batches[self.batch_box.currentIndex()]
        choice = {s: (p.value(), q.value()) for s, (on, p, q) in self.fields.items() if on.isChecked()}
        r = tracking.what_if(batch, self.items, choice, n, self.ctx.costs())
        self.result = r
        for i, it in enumerate(self.items):
            close, x = it["held"]["close"], r["rows"].get(it["symbol"])
            self.grid.setItem(i, 5, cell(f"{close[n - 1]:,.2f}" if len(close) >= n else "沒有資料"))
            self.grid.setItem(i, 6, cell(f"{x['profit']:+,.0f} 元" if x else "買不到 1 股" if choice.get(it["symbol"], (0, 1))[1] == 0 else "", change_color(x["profit"]) if x else None))
            self.grid.setItem(i, 7, cell(f"{x['rate']:+.1%}" if x else "", change_color(x["rate"]) if x else None))
        W.clear_layout(self.compare)
        if not r["rows"]:
            self.total.setText("勾的股票都買不到，請調高金額或股數。" if choice else "先勾一檔以上的股票。")
            self.total.setStyleSheet("")
            return
        when = "現在" if n == batch["days"] else "那時"
        self.total.setText(f"花 {r['paid']:,.0f} 元，{when}拿回 {r['back']:,.0f} 元　"
                           f"{'賺' if r['profit'] >= 0 else '賠'} {abs(r['profit']):,.0f} 元（{r['rate']:+.1%}）")
        self.total.setStyleSheet(f"color: {change_color(r['profit'])};")
        for row, (name, rate) in enumerate((("你選的", r["rate"]), (tracking.WHAT_IF_ALL.format(r["batch_count"]), r["batch"]),
                                            ("都買 0050", r["market"]))):
            self.compare.addWidget(W.label(name, bold=not row), row, 0)
            for col, text in ((1, "—" if rate is None else f"{r['paid'] * rate:+,.0f} 元"), (2, "—" if rate is None else f"{rate:+.1%}")):
                lb = W.label(text, mono=True, bold=not row)
                lb.setAlignment(Qt.AlignmentFlag.AlignRight)
                if rate is not None:
                    lb.setStyleSheet(f"color: {change_color(rate)};")
                self.compare.addWidget(lb, row, col)
