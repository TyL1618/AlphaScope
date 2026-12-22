"""事件日曆：接下來 60 天會影響股價的日子。"""
from __future__ import annotations

import datetime as dt

from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from alphascope.analysis import events
from alphascope.data import exchange
from alphascope.data.net import NetError
from alphascope.data.service import now_tpe
from alphascope.theme import Colors
from alphascope.ui import widgets as W
from alphascope.ui.pages.stock_page import cell, table
from alphascope.ui.worker import run_async

DAYS = 60
CACHE_KEY = "events:raw"
WEEKDAY = "一二三四五六日"


def fetch_raw(store) -> dict:
    """除權息預告與休市日，12 小時快取；連不上就用上次的。"""
    cached, _ = store.get_cache(CACHE_KEY, max_age=12 * 3600)
    if cached:
        return cached
    raw, errors = {"exdiv": [], "holidays": []}, []
    for key, fn in (("exdiv", exchange.ex_dividends), ("holidays", exchange.holidays)):
        try:
            raw[key] = fn()
        except NetError as e:
            errors.append(str(e))
    if errors:
        old, _ = store.get_cache_any_age(CACHE_KEY)
        if old:
            return old
    else:
        store.set_cache(CACHE_KEY, raw)
    raw["errors"] = errors
    return raw


class EventsPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.raw = None
        self.setMinimumSize(940, 700)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(10)
        lay.addWidget(W.PageHeader("事件日曆", f"接下來 {DAYS} 天：除權息、休市、財報與營收期限、台指期結算、美國利率決議。"))
        lay.addWidget(W.ExplainLabel(
            "事件前後股價容易有波動。自己持股（在「持股體檢」輸入過的）的除權息會標上 ★。"
            "法說會與美國 CPI 公布日目前沒有收錄。"))

        bar = QHBoxLayout()
        self.checks: dict[str, QCheckBox] = {}
        for key, name in events.CATEGORIES.items():
            cb = QCheckBox(name)
            cb.setChecked(True)
            cb.toggled.connect(lambda _=False: self.render())
            self.checks[key] = cb
            bar.addWidget(cb)
        bar.addSpacing(16)
        self.mine_only = QCheckBox("除權息只看我的持股")
        self.mine_only.toggled.connect(lambda _=False: self.render())
        bar.addWidget(self.mine_only)
        bar.addStretch(1)
        btn = QPushButton("重新整理")
        btn.clicked.connect(lambda: self.load(force=True))
        bar.addWidget(btn)
        lay.addLayout(bar)

        self.note = W.label("", "muted", wrap=True)
        lay.addWidget(self.note)
        self.table = table(["日期", "還有", "類別", "事件", "說明"], 420, fit=True)
        lay.addWidget(self.table, 1)

    def on_show(self, **kw):
        if self.raw is None:
            self.load()
        else:
            self.render()

    def load(self, force: bool = False):
        store = self.ctx.service.store
        if force:
            store.set_cache(CACHE_KEY, None)
        self.note.setText("讀取中…")
        run_async(self, fetch_raw, store, on_done=self._done,
                  on_error=lambda m: self.note.setText("讀取失敗：" + m.splitlines()[0]))

    def _done(self, raw):
        self.raw = raw
        self.render()

    def render(self):
        if self.raw is None:
            return
        mine = {h["symbol"] for h in self.ctx.userdata.holdings()}
        today = now_tpe().date()
        items = events.build(today, DAYS, self.raw["exdiv"], self.raw["holidays"], mine)
        items = [e for e in items if self.checks[e["cat"]].isChecked()
                 and not (self.mine_only.isChecked() and e["cat"] == "exdiv" and not e.get("mine"))]
        errs = self.raw.get("errors")
        self.note.setText(f"共 {len(items)} 件。除權息資料來自證交所 / 櫃買預告，金額可能尚未公告。"
                          + ("　部分資料抓取失敗，請稍後重新整理。" if errs else ""))
        self.table.setRowCount(0)
        for e in items:
            i = self.table.rowCount()
            self.table.insertRow(i)
            d = dt.date.fromisoformat(e["date"])
            left = (d - today).days
            color = Colors.ACCENT if e.get("mine") else None
            self.table.setItem(i, 0, cell(f"{d:%m/%d}（{WEEKDAY[d.weekday()]}）", align_right=False))
            self.table.setItem(i, 1, cell("今天" if left == 0 else f"{left} 天"))
            self.table.setItem(i, 2, cell(events.CATEGORIES[e["cat"]], align_right=False))
            self.table.setItem(i, 3, cell(("★ " if e.get("mine") else "") + e["title"], color, align_right=False))
            self.table.setItem(i, 4, cell(e["note"], align_right=False))
