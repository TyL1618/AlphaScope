"""簡易版：給沒接觸過股市的人。只有今天的清單、投入金額、賺賠與漲跌機率；其他都在完整版。

資料和完整版同一份：掃描、預算、手續費設定都借用推薦個股頁，這裡只負責換個看法。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from alphascope.analysis import screener, tracking
from alphascope.theme import Colors, change_color, register_themed
from alphascope.ui import widgets as W
from alphascope.ui.pages.calc_page import money_spin
from alphascope.ui.pages.whatif_card import WhatIfCard

COLUMNS = 3
HORIZONS = ((5, "1 週"), (15, "3 週"), (60, "3 個月"))


def _warning_label(text: str):
    item = W.label(text, wrap=True, bold=True)
    register_themed(item, lambda: f"color: {Colors.WARNING};")
    return item


class LiteCard(QFrame):
    def __init__(self, pick: dict, costs, budget: float, with_costs: bool, days: int, on_detail):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(W.label(f"{pick['name']}　{pick['id']}", bold=True))
        head.addStretch(1)
        price = W.label(f"{pick['close']:,.2f} 元　當天 {pick['chg_pct']:+.2%}", mono=True)
        register_themed(price, lambda v=pick["chg_pct"]: f"color: {change_color(v)};")
        head.addWidget(price)
        lay.addLayout(head)
        if pick.get("again"):
            lay.addWidget(W.label(pick["again"], "secondary", wrap=True))

        p = costs.position(budget, pick["close"], None, with_costs=with_costs)
        buy = (f"{budget:,.0f} 元可買 {p['shares']:,} 股（約 {p['cost']:,.0f} 元）" if p["shares"]
               else "這個預算買不到 1 股")
        lay.addWidget(W.label(buy, "secondary", wrap=True))

        odds = next((o for o in pick.get("odds") or [] if o["days"] == days), None)
        if odds is None:
            lay.addWidget(W.label("這次沒有機率資料", "muted"))
        else:
            rows = {round(r["change"], 2): r for r in costs.ladder(budget, pick["close"], with_costs=with_costs)}
            grid = QGridLayout()
            grid.setHorizontalSpacing(12)
            grid.setColumnStretch(1, 1)
            for i, (label, change, text) in enumerate((("漲到 +10%", 0.10, odds["up_text"]),
                                                       ("跌到 -10%", -0.10, odds["down_text"]))):
                grid.addWidget(W.label(label), i, 0)
                row = rows.get(change)
                if row:
                    word = "約賺" if change > 0 else "約賠"
                    money = W.label(f"{word} {abs(row['profit']):,.0f} 元", mono=True)
                    register_themed(money, lambda v=change: f"color: {change_color(v)};")
                    grid.addWidget(money, i, 1)
                chance = W.label(text, bold=True)
                chance.setAlignment(Qt.AlignmentFlag.AlignRight)
                grid.addWidget(chance, i, 2)
            lay.addLayout(grid)

        foot = QHBoxLayout()
        if pick["risks"]:
            foot.addWidget(_warning_label(f"⚠ 有 {len(pick['risks'])} 個風險要注意"), 1)
        else:
            foot.addStretch(1)
        btn = QPushButton("看詳細 →")
        btn.setProperty("cls", "ghost")
        btn.clicked.connect(lambda: on_detail(pick["id"]))
        foot.addWidget(btn)
        lay.addLayout(foot)


class LitePage(QWidget):
    def __init__(self, ctx, picks, on_full, on_theme, on_detail):
        super().__init__()
        self.ctx, self.picks, self.on_detail = ctx, picks, on_detail
        self.days = int(ctx.cfg.get("lite_days", screener.LITE_DAYS))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 16, 28, 16)
        lay.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(W.PageHeader("AlphaScope", "今日清單"), 1)
        full = QPushButton("完整版")
        full.setProperty("cls", "primary")
        full.clicked.connect(lambda: on_full())
        self.theme_btn = QPushButton()
        self.theme_btn.setProperty("cls", "ghost")
        self.theme_btn.clicked.connect(lambda: on_theme())
        for b in (full, self.theme_btn):
            top.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)
        lay.addWidget(_warning_label("⚠ " + screener.LITE_WARNING))
        self.timing = W.ExplainLabel()
        lay.addWidget(self.timing)

        bar = QHBoxLayout()
        bar.addWidget(W.label("想投入", "secondary"))
        self.budget = money_spin(float(ctx.cfg.get("budget", 10000)), 1000)
        self.budget.setFixedWidth(150)
        self.budget.valueChanged.connect(self._budget_changed)
        bar.addWidget(self.budget)
        bar.addSpacing(28)
        bar.addWidget(W.label("看多久內", "muted"))
        self.horizon = QButtonGroup(self)
        for days, text in HORIZONS:
            b = QPushButton(text)
            b.setProperty("cls", "chip")
            b.setCheckable(True)
            b.setChecked(days == self.days)
            self.horizon.addButton(b, days)
            bar.addWidget(b)
        self.horizon.idClicked.connect(self._days_changed)
        bar.addStretch(1)
        lay.addLayout(bar)

        self.note = _warning_label("")
        lay.addWidget(self.note)
        self.grid = QGridLayout()
        self.grid.setSpacing(12)
        for col in range(COLUMNS):
            self.grid.setColumnStretch(col, 1)
        lay.addLayout(self.grid)
        self.foot = W.label("", "muted", wrap=True)
        lay.addWidget(self.foot)
        how = QPushButton("▸ 這些數字怎麼來的？")
        how.setProperty("cls", "ghost")
        how.setCheckable(True)
        detail = W.label(screener.LITE_ODDS_DETAIL, "secondary", wrap=True)
        detail.setVisible(False)

        def show(on: bool):
            how.setText(("▾ " if on else "▸ ") + "這些數字怎麼來的？")
            detail.setVisible(on)

        how.toggled.connect(show)
        lay.addWidget(how, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(detail)

        # 要抓每一檔的股價，點開才算
        self.try_btn = QPushButton("▸ 如果當時買了會怎樣？試算以前的推薦")
        self.try_btn.setProperty("cls", "ghost")
        self.try_btn.setCheckable(True)
        self.what_if = WhatIfCard(ctx, lite=True)
        self.what_if.setVisible(False)
        self.try_btn.toggled.connect(self._toggle_what_if)
        picks.tracked.connect(self.what_if.set_batches)
        lay.addWidget(self.try_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.what_if)
        lay.addStretch(1)
        picks.changed.connect(self.render)

    def _toggle_what_if(self, on: bool):
        self.try_btn.setText(("▾ " if on else "▸ ") + "如果當時買了會怎樣？試算以前的推薦")
        self.what_if.setVisible(on)
        if on:
            if not self.what_if.batches:
                self.what_if.intro.setText("抓股價中，大約需要半分鐘…")
            self.picks.load_tracking()

    def _budget_changed(self, value: float):
        self.picks.budget.setValue(value)          # 預算兩版共用；存檔與完整版卡片由推薦個股頁處理
        self.render()

    def _days_changed(self, days: int):
        self.days = self.ctx.cfg["lite_days"] = days
        self.ctx.save()
        self.render()

    def render(self):
        self.budget.blockSignals(True)
        self.budget.setValue(self.picks.budget.value())
        self.budget.blockSignals(False)
        W.clear_layout(self.grid)
        scan = self.picks.scan
        if not scan or "top" not in scan.get("lists", {}):
            self.grid.addWidget(W.label(self.picks.info.text(), "muted", wrap=True), 0, 0, 1, COLUMNS)
            self.note.setVisible(False)
            self.timing.setText("")
            self.foot.setText("")
            return
        self.timing.setText(tracking.timing_note(scan))
        self.note.setText("⚠ 處置股清單沒抓齊，請自行確認" if scan.get("warnings_ok") is False else "")
        self.note.setVisible(bool(self.note.text()))
        items = scan["lists"]["top"][:screener.LITE_COUNT]
        if not items:
            self.grid.addWidget(W.label("今天沒有符合條件的股票。沒有機會也是一種訊息，不用硬找。", "muted", wrap=True),
                                0, 0, 1, COLUMNS)
        with_costs = self.picks.with_costs.isChecked()
        for n, pick in enumerate(items):
            card = LiteCard(pick, self.ctx.costs(), self.budget.value(), with_costs, self.days, self.on_detail)
            self.grid.addWidget(card, n // COLUMNS, n % COLUMNS, Qt.AlignmentFlag.AlignTop)
        self.foot.setText(screener.LITE_ODDS_SHORT + ("金額已扣手續費與稅。" if with_costs else "金額未扣手續費與稅。")
                          + f"資料日 {scan['data_date']}。")
