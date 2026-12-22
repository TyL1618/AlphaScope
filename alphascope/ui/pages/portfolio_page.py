"""持股體檢：輸入持股，看集中度、相關性、波動與歷史上最慘會虧多少。資料只存在這台電腦。"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QDoubleSpinBox, QFileDialog, QHBoxLayout, QMessageBox, QPushButton, QSpinBox,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from alphascope.analysis import portfolio
from alphascope.theme import Colors, change_color, register_theme_callback
from alphascope.ui import widgets as W
from alphascope.ui.pages.stock_page import cell, table
from alphascope.ui.worker import run_async

LEVEL = {"bad": ("✖", "DANGER"), "warn": ("⚠", "WARNING"), "good": ("✔", "SUCCESS")}


def analyse_holdings(service, holdings: list[dict]) -> dict:
    """抓股價並分析（在背景執行緒呼叫；持股體檢頁與 Telegram 推播共用）。"""
    rows, failed = [], []
    for h in holdings:
        info = service.resolve(h["symbol"])
        try:
            pd = service.get_prices(info["yahoo"])
        except Exception:
            pd = None
            failed.append(h["symbol"])
        industry = "ETF" if info["kind"] == "etf" else info.get("industry", "")
        rows.append({**h, "name": info["name"], "industry": industry, "pd": pd})
    try:
        bench = service.get_prices("^TWII")
    except Exception:
        bench = None
    res = portfolio.analyse(rows, bench)
    res["failed"] = failed
    return res


class PortfolioPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.result = None
        self.setMinimumSize(940, 1040)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(10)
        lay.addWidget(W.PageHeader("持股體檢", "輸入你手上的股票，看風險集中在哪裡、壞的時候大概會虧多少。"))

        card = W.Card("我的持股", "concentration")
        bar = QHBoxLayout()
        self.search = W.SymbolSearch("股票代號或名稱")
        bar.addWidget(self.search, 1)
        self.shares = QSpinBox()
        self.shares.setRange(1, 100_000_000)
        self.shares.setValue(1000)
        self.shares.setSuffix(" 股")
        bar.addWidget(self.shares)
        self.cost = QDoubleSpinBox()
        self.cost.setRange(0, 100_000)
        self.cost.setDecimals(2)
        self.cost.setPrefix("成本 ")
        self.cost.setSpecialValueText("成本（可不填）")
        bar.addWidget(self.cost)
        add = QPushButton("新增 / 更新")
        add.setProperty("cls", "primary")
        add.clicked.connect(self.add_holding)
        bar.addWidget(add)
        rm = QPushButton("刪除選取")
        rm.clicked.connect(self.remove_selected)
        bar.addWidget(rm)
        for text, slot in (("匯出", self.export_file), ("匯入", self.import_file)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bar.addWidget(b)
        card.add(bar)
        self.msg = W.label("1 張 = 1000 股。持股只存在這台電腦，不會上傳。", "muted", wrap=True)
        card.add(self.msg)
        self.pos_table = table(["代號", "名稱", "股數", "現價", "市值", "占比", "損益"], 190, fit=True)
        card.add(self.pos_table)
        lay.addWidget(card)

        self.tiles = {
            "total": W.StatTile("總市值"),
            "eff": W.StatTile("等效檔數", "concentration"),
            "vol": W.StatTile("年化波動", "volatility"),
            "dd": W.StatTile("歷史最大回撤", "drawdown"),
            "beta": W.StatTile("Beta", "beta"),
            "var": W.StatTile("壞月份風險值", "value_at_risk"),
        }
        lay.addLayout(W.grid(list(self.tiles.values()), 3))
        self.warn_box = QVBoxLayout()
        lay.addLayout(self.warn_box)

        row = QHBoxLayout()
        ind_card = W.Card("產業分布")
        self.ind_table = table(["產業", "占比"], 170)
        ind_card.add(self.ind_table)
        row.addWidget(ind_card, 2)
        corr_card = W.Card("相關係數（越紅越常一起漲跌）", "correlation")
        self.corr_table = table([""], 170)
        corr_card.add(self.corr_table)
        row.addWidget(corr_card, 3)
        lay.addLayout(row)
        lay.addStretch(1)
        register_theme_callback(self, self._rerender)

    def on_symbols(self, symbols):
        self.search.set_symbols(symbols)

    def on_show(self, **kw):
        self.analyse()

    # ───── 持股增刪 ─────
    def add_holding(self):
        info = self.ctx.service.resolve(W.SymbolSearch._code(self.search.text()))
        if not info or info["kind"] == "index":
            self.msg.setText("找不到這檔股票（指數不能當持股，請改用 ETF）。")
            return
        self.ctx.userdata.set_holding(info["id"], self.shares.value(), self.cost.value() or None)
        self.search.clear()
        self.cost.setValue(0)
        self.analyse()

    def export_file(self):
        path, _ = QFileDialog.getSaveFileName(self, "匯出持股", "alphascope-holdings.json", "JSON (*.json)")
        if path:
            Path(path).write_text(portfolio.dump_holdings(self.ctx.userdata.holdings()), encoding="utf-8")
            self.msg.setText(f"已匯出到 {path}（可以到網頁版匯入）")

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "匯入持股", "", "JSON (*.json)")
        if not path:
            return
        try:
            rows = portfolio.load_holdings(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as e:
            self.msg.setText(f"匯入失敗：{e}")
            return
        old = self.ctx.userdata.holdings()
        if old and QMessageBox.question(self, "匯入持股", "匯入會取代目前的持股清單，繼續嗎？") != QMessageBox.StandardButton.Yes:
            return
        for h in old:
            self.ctx.userdata.remove_holding(h["symbol"])
        for h in rows:
            self.ctx.userdata.set_holding(h["symbol"], h["shares"], h["cost"])
        self.analyse()

    def remove_selected(self):
        rows = {i.row() for i in self.pos_table.selectedIndexes()}
        for r in rows:
            item = self.pos_table.item(r, 0)
            if item:
                self.ctx.userdata.remove_holding(item.text())
        if rows:
            self.analyse()

    # ───── 分析 ─────
    def analyse(self):
        holdings = self.ctx.userdata.holdings()
        if not holdings:
            self._show({"ok": False, "reason": "還沒有持股。在上面輸入代號和股數就會開始體檢。"})
            return
        self.msg.setText("分析中…")

        run_async(self, analyse_holdings, self.ctx.service, holdings, on_done=self._show,
                  on_error=lambda m: self.msg.setText("分析失敗：" + m.splitlines()[0]))

    def _rerender(self):
        if self.result:
            self._show(self.result)

    def _show(self, a: dict):
        self.result = a
        self.pos_table.setRowCount(0)
        self.ind_table.setRowCount(0)
        self.corr_table.setRowCount(0)
        self.corr_table.setColumnCount(0)
        W.clear_layout(self.warn_box)
        for t in self.tiles.values():
            t.set("—")
        if not a.get("ok"):
            self.msg.setText(a.get("reason", ""))
            return
        failed = a.get("failed")
        self.msg.setText("1 張 = 1000 股。持股只存在這台電腦，不會上傳。"
                         + (f"　抓不到股價、未納入分析：{'、'.join(failed)}" if failed else ""))
        for p in a["positions"]:
            i = self.pos_table.rowCount()
            self.pos_table.insertRow(i)
            gain = p["gain"]
            values = [cell(p["symbol"], align_right=False), cell(p["name"], align_right=False),
                      cell(f"{p['shares']:,.0f}"), cell(f"{p['price']:,.2f}"), cell(f"{p['value']:,.0f}"),
                      cell(f"{p['weight']:.1%}"),
                      cell("—" if gain is None else f"{gain:+,.0f}（{p['gain_pct']:+.1%}）",
                           None if gain is None else change_color(gain))]
            for c, item in enumerate(values):
                self.pos_table.setItem(i, c, item)
        for name, weight in a["industries"]:
            i = self.ind_table.rowCount()
            self.ind_table.insertRow(i)
            self.ind_table.setItem(i, 0, cell(name, align_right=False))
            self.ind_table.setItem(i, 1, cell(f"{weight:.1%}"))

        self.tiles["total"].set(W.fmt_money(a["total"]), f"{len(a['positions'])} 檔")
        self.tiles["eff"].set(f"{a['effective_n']:.1f}", f"最大一檔 {a['top_weight']:.0%}")
        if a.get("ok_history"):
            self.tiles["vol"].set(f"{a['vol']:.0%}", "最近一年")
            self.tiles["dd"].set(f"{a['max_dd']:.0%}", f"{a['since'][:7]} 起回看", color="DANGER")
            self.tiles["var"].set(f"{a['var_month']:.0%}", f"最慘的一個月 {a['worst_month']:.0%}")
            if "beta" in a:
                self.tiles["beta"].set(f"{a['beta']:.2f}",
                                       f"大盤跌 20% 估計虧 {W.fmt_money(-a['shock_loss'])}")
            self._show_corr(a)
        else:
            self.tiles["vol"].set("—", "共同的歷史資料不足 60 天")

        for w in portfolio.warnings(a):
            icon, color = LEVEL[w["level"]]
            card = W.Card()
            row = QHBoxLayout()
            mark = W.themed_label(icon, color, bold=True)
            row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout()
            head = QHBoxLayout()
            head.addWidget(W.label(w["title"], bold=True))
            head.addWidget(W.HelpButton(w["term"]))
            head.addStretch(1)
            col.addLayout(head)
            col.addWidget(W.label(w["text"], "secondary", wrap=True))
            row.addLayout(col, 1)
            card.add(row)
            self.warn_box.addWidget(card)

    def _show_corr(self, a: dict):
        if "corr" not in a:
            return
        names = a["symbols"]
        self.corr_table.setColumnCount(len(names))
        self.corr_table.setRowCount(len(names))
        self.corr_table.setHorizontalHeaderLabels(names)
        self.corr_table.verticalHeader().setVisible(True)
        self.corr_table.setVerticalHeaderLabels(names)
        for i, row in enumerate(a["corr"]):
            for j, v in enumerate(row):
                item = QTableWidgetItem(f"{v:.2f}")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                base = QColor(Colors.UP if v >= 0 else Colors.DOWN)
                base.setAlphaF(min(1.0, abs(v)) * 0.55)
                item.setBackground(base)
                self.corr_table.setItem(i, j, item)
