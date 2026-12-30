"""推薦個股：三種型態的觀察名單（附理由與風險）＋過去名單的實際表現。"""
from __future__ import annotations

import datetime as dt

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QPushButton, QSizePolicy,
                             QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from alphascope import daily
from alphascope.analysis import market as mk
from alphascope.analysis import replay, screener, tracking
from alphascope.data import exchange, sources
from alphascope.data.service import now_tpe
from alphascope.theme import Colors, change_color, register_themed
from alphascope.ui import notify
from alphascope.ui import widgets as W
from alphascope.ui.pages.calc_page import money_spin
from alphascope.ui.pages.stock_page import cell, table
from alphascope.ui.pages.whatif_card import WhatIfCard
from alphascope.ui.worker import run_async
from app_paths import data_dir, log_error

CACHE_KEY = "daily:scan"
TERMS = {"trend": "trend", "pullback": "mean_reversion", "breakout": "breakout"}


class PickRow(QFrame):
    def __init__(self, pick: dict, go, costs, budget: float, with_costs: bool, rank: int | None = None,
                 detail: bool = False):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(3)
        head = QHBoxLayout()
        head.addWidget(W.label((f"第 {rank} 名　" if rank else "") + f"{pick['id']}　{pick['name']}", bold=True))
        head.addStretch(1)
        price = W.label(f"{pick['close']:,.2f}　當天 {pick['chg_pct']:+.2%}", mono=True, bold=True)
        register_themed(price, lambda v=pick["chg_pct"]: f"color: {change_color(v)};")
        head.addWidget(price)
        lay.addLayout(head)
        if pick.get("again"):
            lay.addWidget(W.label(pick["again"], "secondary", wrap=True))
        if rank:
            lay.addWidget(W.label("型態：" + "、".join(pick.get("kinds", [])), "muted", wrap=True))
        if pick.get("accel"):
            tag = W.label("▲ " + screener.ACCEL_TAG, bold=True)
            register_themed(tag, lambda: f"color: {Colors.ACCENT};")
            lay.addWidget(tag)
        self.pick = pick
        self.size = W.label("", "secondary", wrap=True, bold=True)
        lay.addWidget(self.size)
        self.money = QPushButton()
        self.money.setProperty("cls", "ghost")
        self.money.setCheckable(True)
        self.money.toggled.connect(self._show_ladder)
        folds = QHBoxLayout()                  # 兩個收合鈕並排，內容在下面
        folds.addWidget(self.money)
        self.ladder = QWidget()
        self.ladder_grid = QGridLayout(self.ladder)
        self.ladder_grid.setContentsMargins(0, 0, 0, 0)
        self.ladder_grid.setHorizontalSpacing(18)
        self.ladder_grid.setVerticalSpacing(1)
        self.ladder_grid.setColumnStretch(3, 1)
        self.set_budget(costs, budget, with_costs)
        self._show_ladder(False)
        self.more = QWidget()
        body = QVBoxLayout(self.more)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(3)
        body.addWidget(W.label("為什麼上榜", "muted", bold=True))
        for text in pick["reasons"]:
            body.addWidget(W.label("✔ " + text, "secondary", wrap=True))
        for text in pick["risks"]:
            warn = W.label("⚠ " + text, wrap=True)
            register_themed(warn, lambda: f"color: {Colors.WARNING};")
            body.addWidget(warn)
        if pick.get("accel_text"):
            body.addWidget(W.label(pick["accel_text"], "muted", wrap=True))
        if pick.get("rank_note"):
            body.addWidget(W.label(pick["rank_note"], "muted", wrap=True))
        if pick.get("plan"):
            body.addWidget(W.label("什麼情況理由失效", "muted", bold=True))
            body.addWidget(W.label(pick["plan"]["exit"], "secondary", wrap=True))
        fold = QPushButton()
        fold.setProperty("cls", "ghost")
        fold.setCheckable(True)
        tail = f"（風險 {len(pick['risks'])} 項）" if pick["risks"] else ""

        def show(on: bool):
            fold.setText(("▾ " if on else "▸ ") + "理由與風險" + tail)
            self.more.setVisible(on)

        fold.toggled.connect(show)
        folds.addWidget(fold)
        folds.addStretch(1)
        lay.addLayout(folds)
        if detail:                               # 右側明細：試算和理由左右並排，預設打開
            body_row = QHBoxLayout()
            body_row.setSpacing(28)
            body_row.addWidget(self.ladder, 0, Qt.AlignmentFlag.AlignTop)
            body_row.addWidget(self.more, 1, Qt.AlignmentFlag.AlignTop)
            lay.addLayout(body_row)
        else:
            lay.addWidget(self.ladder)
            lay.addWidget(self.more)
        show(False)
        if detail:
            self.money.setChecked(True)
            fold.setChecked(True)
        row = QHBoxLayout()
        row.addStretch(1)
        btn = QPushButton("看分析 →")
        btn.setProperty("cls", "ghost")
        btn.clicked.connect(lambda: go("stock", symbol=pick["id"]))
        sim = QPushButton("模擬買進 →")
        sim.setProperty("cls", "ghost")
        sim.clicked.connect(lambda: go("paper", symbol=pick["id"]))
        row.addWidget(sim)
        row.addWidget(btn)
        lay.addLayout(row)

    def set_budget(self, costs, budget: float, with_costs: bool):
        self.args = (costs, budget, with_costs)
        exit_price = (self.pick.get("plan") or {}).get("exit_price")
        p = costs.position(budget, self.pick["close"], exit_price, with_costs=with_costs)
        if not p["shares"]:
            text = "這個預算買不到 1 股"
        else:
            text = f"可買 {p['shares']:,} 股（約 {p['cost']:,.0f} 元）"
            if p["loss"] is not None:
                text += f"，跌到失效價約賠 {p['loss']:,.0f} 元"
        self.size.setText(text)
        self.money.setVisible(bool(p["shares"]))
        if self.money.isChecked():
            self._show_ladder(True)

    def _show_ladder(self, on: bool):
        """打開才建表格：一次掃描有三十幾張卡片。"""
        self.money.setText(("▾ " if on else "▸ ") + "賺賠試算")
        W.clear_layout(self.ladder_grid)
        costs, budget, with_costs = self.args
        rows = costs.ladder(budget, self.pick["close"], with_costs=with_costs) if on else []
        self.ladder.setVisible(bool(rows))
        if not rows:
            return

        def put(row: int, col: int, text: str, cls: str = "secondary", value: float | None = None):
            item = W.label(text, cls, mono=True)
            item.setAlignment(Qt.AlignmentFlag.AlignRight)
            if value is not None:
                register_themed(item, lambda v=value: f"color: {change_color(v)};")
            self.ladder_grid.addWidget(item, row, col)

        for col, title in enumerate(("漲跌", "股價", "賺賠（元）")):
            put(0, col, title, "muted")
        for i, r in enumerate(rows, 1):
            put(i, 0, f"{r['change']:+.0%}")
            put(i, 1, f"{r['price']:,.2f}")
            put(i, 2, f"{r['profit']:+,.0f}", value=r["profit"])
        note = "已扣手續費、證交稅與滑價" if with_costs else "只算價差，未扣手續費與稅"
        self.ladder_grid.addWidget(W.label(note + "；不含股利。只是換算，不代表到得了那個價位。", "muted", wrap=True),
                                   len(rows) + 1, 0, 1, 4)


class PickItem(QPushButton):
    """排行左側清單的一列：名次、代號名稱、價格與可買股數。"""

    def __init__(self, pick: dict, rank: int):
        super().__init__()
        self.pick = pick
        self.setProperty("cls", "pick")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QGridLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setVerticalSpacing(1)
        name = W.label(f"{rank}. {pick['id']}　{pick['name']}", bold=True)
        price = W.label(f"{pick['close']:,.2f}　當天 {pick['chg_pct']:+.2%}", mono=True)
        price.setAlignment(Qt.AlignmentFlag.AlignRight)
        register_themed(price, lambda v=pick["chg_pct"]: f"color: {change_color(v)};")
        self.shares = W.label("", "muted")
        lay.addWidget(name, 0, 0)
        lay.addWidget(price, 0, 1)
        lay.addWidget(self.shares, 1, 0, 1, 2)
        for child in (name, price, self.shares):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def sizeHint(self):                  # QPushButton 預設只看自己的文字，裡面的排版會被壓扁
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()

    def set_budget(self, costs, budget: float, with_costs: bool):
        p = costs.position(budget, self.pick["close"], None, with_costs=with_costs)
        self.shares.setText((f"可買 {p['shares']:,} 股" if p["shares"] else "買不到 1 股")
                            + (f"｜▲ {screener.ACCEL_TAG}" if self.pick.get("accel") else ""))


class FitTabs(QTabWidget):
    """換行文字的高度只算目前這一頁：Qt 預設拿最高的那一頁，短的分頁下面會拖一大塊空白。"""

    def heightForWidth(self, width: int) -> int:
        page = self.currentWidget()
        if page is None or not page.hasHeightForWidth():
            return super().heightForWidth(width)
        return page.heightForWidth(width) + self.tabBar().sizeHint().height() + 4


class PicksPage(QWidget):
    changed = pyqtSignal()          # 掃描結果或狀態變了（簡易版跟著重畫）
    tracked = pyqtSignal(list)      # 逐批紀錄算好了（簡易版的「如果當時買了」也用）

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.scan = None
        self.history = replay.load_history()
        self._busy = False
        self.selected = None
        self.setMinimumSize(940, 760)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(10)
        lay.addWidget(W.PageHeader("推薦個股", "照固定規則掃描成交最熱的 150 檔，列出符合型態的股票、理由和風險。"))

        bar = QHBoxLayout()
        self.info = W.label("尚未掃描", "secondary", wrap=True)
        bar.addWidget(self.info, 1)
        bar.addWidget(W.label("一筆預算", "secondary"))
        self.budget = money_spin(float(ctx.cfg.get("budget", 10000)), 1000)
        self.budget.setFixedWidth(150)
        self.budget.valueChanged.connect(self._budget_changed)
        bar.addWidget(self.budget)
        self.with_costs = QCheckBox("計入手續費與稅")
        self.with_costs.setChecked(bool(ctx.cfg.get("include_costs", True)))
        self.with_costs.toggled.connect(self._costs_toggled)
        bar.addWidget(self.with_costs)
        self.btn = QPushButton("重新掃描")
        self.btn.setProperty("cls", "primary")
        self.btn.clicked.connect(lambda: self.run_scan())
        bar.addWidget(self.btn)
        lay.addLayout(bar)

        self.banner = W.label("", wrap=True, bold=True)
        register_themed(self.banner, lambda: f"color: {Colors.WARNING};")
        self.banner.setVisible(False)
        lay.addWidget(self.banner)
        answer = W.label(replay.headline(self.history), wrap=True, bold=True)
        register_themed(answer, lambda: f"color: {Colors.WARNING};")
        lay.addWidget(answer)
        lay.addWidget(W.ExplainLabel(
            "這是「符合條件的觀察名單」，不是買賣建議。先看理由和風險，再到個股分析確認，"
            "也到「績效追蹤」看看這套規則過去到底準不準。"))

        self.method_btn = QPushButton()
        self.method_btn.setProperty("cls", "ghost")
        self.method_btn.setCheckable(True)
        self.method_btn.toggled.connect(self._toggle_method)
        lay.addWidget(self.method_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.method = W.ExplainLabel()
        lay.addWidget(self.method)
        self._set_method({})
        self._toggle_method(False)

        self.tabs = FitTabs()
        self.tabs.addTab(self._build_top(), "推薦排行")
        self.tabs.addTab(self._build_lists(), "依型態分類")
        self.tabs.addTab(self._build_history(), "要抱多久？")
        track = self._build_track()
        self.tabs.addTab(track, "績效追蹤")
        self.tabs.currentChanged.connect(lambda _i: self.tabs.currentWidget() is track and self.load_tracking())
        self.tabs.currentChanged.connect(lambda _i: self._fit_tabs())
        self._fit_tabs()
        lay.addWidget(self.tabs, 1)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.auto_scan)

    def _fit_tabs(self):
        """高度只跟目前這個分頁走，不然短的分頁下面會拖一大塊空白。"""
        for i in range(self.tabs.count()):
            policy = QSizePolicy.Policy.Preferred if i == self.tabs.currentIndex() else QSizePolicy.Policy.Ignored
            self.tabs.widget(i).setSizePolicy(QSizePolicy.Policy.Preferred, policy)
            self.tabs.widget(i).updateGeometry()

    # ───── 篩選方式說明 ─────
    def _set_method(self, scan: dict):
        steps = screener.method_steps(scan.get("market_total"), scan.get("universe", daily.UNIVERSE_SIZE))
        self.method.setText("<br>".join(steps))
        self.method.setVisible(self.method_btn.isChecked())

    def _toggle_method(self, on: bool):
        self.method_btn.setText(("▾ " if on else "▸ ") + "這份名單怎麼挑的？（看股價、量、月營收、EPS；不看新聞、沒用 AI）")
        self.method.setVisible(on)

    def _budget_changed(self, value: float):
        self.ctx.cfg["budget"] = value
        self._refresh_sizes()

    def _costs_toggled(self, on: bool):
        self.ctx.cfg["include_costs"] = on
        self._refresh_sizes()

    def _refresh_sizes(self):
        self.ctx.save()
        for row in self.findChildren(PickRow) + self.findChildren(PickItem):
            row.set_budget(self.ctx.costs(), self.budget.value(), self.with_costs.isChecked())

    # ───── 版面 ─────
    def _build_top(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        self.timing = W.ExplainLabel()
        v.addWidget(self.timing)
        warn = W.label(screener.TOP_WARNING, bold=True, wrap=True)
        register_themed(warn, lambda: f"color: {Colors.WARNING};")
        v.addWidget(warn)
        how = QPushButton("▸ 怎麼排的、過去表現")
        how.setProperty("cls", "ghost")
        how.setCheckable(True)
        rule = W.label(screener.TOP_RULE + "<br>" + screener.TOP_HISTORY, "secondary", wrap=True)
        rule.setVisible(False)

        def show(on: bool):
            how.setText(("▾ " if on else "▸ ") + "怎麼排的、過去表現")
            rule.setVisible(on)

        how.toggled.connect(show)
        v.addWidget(how, 0, Qt.AlignmentFlag.AlignLeft)
        v.addWidget(rule)
        split = QHBoxLayout()                  # 左邊一列一檔，右邊是選中那檔的明細
        split.setSpacing(14)
        master = QWidget()
        master.setFixedWidth(330)
        self.top_items = QVBoxLayout(master)
        self.top_items.setContentsMargins(0, 0, 0, 0)
        self.top_items.setSpacing(4)
        self.top_detail = QVBoxLayout()
        split.addWidget(master, 0, Qt.AlignmentFlag.AlignTop)
        split.addLayout(self.top_detail, 1)
        v.addLayout(split)
        v.addStretch(1)
        return w

    def _build_lists(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setSpacing(10)
        self.columns: dict[str, QVBoxLayout] = {}
        for key, (title, rule) in screener.LISTS.items():
            card = W.Card(title, TERMS[key])
            card.add(W.label(rule, "muted", wrap=True))
            card.add(W.label("觀察期：" + screener.PLANS[key][0], "secondary", wrap=True))
            past = replay.summary(self.history, key)
            if past:
                card.add(W.label(past["verdict"], "secondary", wrap=True, bold=True))
            col = QVBoxLayout()
            col.setSpacing(8)
            card.add(col)
            card.outer.addStretch(1)
            self.columns[key] = col
            h.addWidget(card, 1)
        return w

    def _build_history(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(10)
        shown = False
        for key, (title, _rule) in screener.LISTS.items():
            past = replay.summary(self.history, key)
            if not past:
                continue
            shown = True
            card = W.Card(f"{title}｜{past['title']}", TERMS[key])
            card.add(W.label(past["verdict"], wrap=True, bold=True))
            grid = table(past["columns"], 0)
            for row in past["rows"]:
                i = grid.rowCount()
                grid.insertRow(i)
                for col, text in enumerate(row):
                    grid.setItem(i, col, cell(text, align_right=col > 0))
            grid.setFixedHeight(grid.horizontalHeader().sizeHint().height()
                                + len(past["rows"]) * grid.verticalHeader().defaultSectionSize() + 6)
            card.add(grid)
            card.add(W.label("如果改成「收盤跌破失效價就隔天賣掉」：", "secondary", wrap=True))
            for line in past["stops"]:
                card.add(W.label("・" + line, "secondary", wrap=True))
            v.addWidget(card)
        if shown:
            v.addWidget(W.label(past["note"], "muted", wrap=True))
            v.addWidget(W.ExplainLabel(
                "怎麼看：先比「賺錢比例」和「任意日」，差不多就代表挑這份名單沒有比亂挑好；"
                "再看「最差一成」，那是運氣差時要承受的虧損。照失效價出場通常讓大賠變少，"
                "但小賠的次數變多，整體賺錢比例反而下降——它是控制虧損的方法，不是賺錢的方法。"))
        else:
            v.addWidget(W.label("沒有回算資料。", "muted"))
        v.addStretch(1)
        return w

    def _build_track(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.what_if = WhatIfCard(self.ctx)
        self.tracked.connect(self.what_if.set_batches)
        v.addWidget(self.what_if)
        self.track_note = W.label("", "secondary", wrap=True)
        v.addWidget(self.track_note)
        v.addWidget(W.ExplainLabel("算法：" + tracking.METHOD + "只有收盤定案後的第一次掃描會記錄下來，事後不能修改。"))
        self.sum_table = table(["名單", "持有天數", "筆數", "賺錢比例", "平均報酬", "平均賺", "平均賠", "贏 0050", "比 0050"], 200)
        v.addWidget(self.sum_table, 2)
        bar = QHBoxLayout()
        bar.addWidget(W.label("逐批紀錄", bold=True))
        self.batch_box = QComboBox()
        self.batch_box.setMinimumWidth(430)
        self.batch_box.currentIndexChanged.connect(lambda _i: self._show_batch())
        bar.addWidget(self.batch_box, 1)
        bar.addWidget(W.label("看抱", "secondary"))
        self.days_spin = QSpinBox()
        self.days_spin.setRange(1, tracking.MAX_DAYS)
        self.days_spin.setSuffix(" 天")
        self.days_spin.setFixedWidth(100)
        self.days_spin.setValue(int(self.ctx.cfg.get("track_days", 3)))
        self.days_spin.valueChanged.connect(self._days_changed)
        bar.addWidget(self.days_spin)
        bar.addWidget(W.label(f"的結果（1～{tracking.MAX_DAYS}）", "secondary"))
        v.addLayout(bar)
        v.addWidget(W.label(tracking.BATCH_NOTE + tracking.CUSTOM_NOTE, "muted", wrap=True))
        self.detail_table = table(["股票", "名單", "當時價", "目前", "3 天", "5 天", "20 天", "60 天"], 260, fit=True)
        v.addWidget(self.detail_table, 3)
        self.detail_table.horizontalHeader().setStretchLastSection(False)
        self.batches, self.future = [], []
        self.sum_table.setVisible(False)                     # 還沒有滿 5 天的就不佔位置
        return w

    # ───── 掃描 ─────
    def on_show(self, **kw):
        if self.scan is None:
            cached, _ = self.ctx.service.store.get_cache_any_age(CACHE_KEY)
            if cached:
                self.render(cached)
        self.auto_scan()

    def start_auto(self):
        """主視窗顯示後呼叫：之後每 10 分鐘看一次要不要重掃（盤前 / 盤中 / 盤後）。"""
        self.timer.start(10 * 60 * 1000)
        QTimer.singleShot(8000, self.auto_scan)

    def auto_scan(self):
        if self.scan is None:
            self.scan, _ = self.ctx.service.store.get_cache_any_age(CACHE_KEY)
            if self.scan:
                self.render(self.scan)
        stale = not self.scan or "market_total" not in self.scan or any(      # 舊版快取沒有說明欄位
            "plan" not in p for items in self.scan["lists"].values() for p in items)
        if stale or daily.needs_rescan(self.scan):
            self.run_scan()

    def run_scan(self):
        if self._busy:
            return
        self._busy = True
        self.btn.setEnabled(False)
        self.info.setText("掃描中，大約需要一分鐘…（抓全市場行情、150 檔日 K、三大法人、營收與 EPS）")
        self.changed.emit()
        run_async(self, self._work, on_done=self._done, on_error=self._fail, key="scan")

    def _work(self):
        scan = daily.run_scan(revenue_cache=data_dir() / "revenue", log=self.ctx.userdata.picks())
        try:
            twii = self.ctx.service.get_prices("^TWII")
        except Exception:
            twii = None
        reg = mk.regime(twii)
        scan["regime"] = reg.get("label", "") if reg.get("ok") else ""
        return scan

    def _done(self, scan):
        self._busy = False
        self.btn.setEnabled(True)
        added = self.ctx.userdata.record_scan(scan)
        scan = daily.keep_newer(self.scan, scan)
        self.ctx.service.store.set_cache(CACHE_KEY, scan)
        self.render(scan)
        notify.auto_send(self, self.ctx, scan)
        self.ctx.status(f"每日掃描完成（{scan['analysed']} 檔）" + (f"，已記錄 {added} 筆供追蹤" if added else ""), 8000)

    def _fail(self, msg):
        self._busy = False
        self.btn.setEnabled(True)
        self.info.setText("掃描失敗：" + msg.splitlines()[0])
        self.changed.emit()
        log_error("每日掃描失敗\n" + msg)

    def render(self, scan: dict):
        self.scan = scan
        self._set_method(scan)
        at = dt.datetime.fromisoformat(scan["scanned_at"])
        note = "盤中資料尚未收盤，成交量是累計到現在" if scan["session"] == "盤中" else (
            "名單以最近一個收盤日為準")
        self.info.setText(f"{scan['session']}掃描｜{at:%m/%d %H:%M}｜資料日 {scan['data_date']}｜"
                          f"分析 {scan['analysed']} 檔｜{note}")
        dropped = scan.get("excluded") or []
        if dropped:
            self.info.setText(self.info.text() + f"｜已剔除處置／全額交割股 {len(dropped)} 檔")
        if scan.get("warnings_ok") is False:
            self.info.setText(self.info.text() + "｜⚠ 處置股清單沒抓齊，請自行確認")
        bear = scan.get("regime") == "空頭"
        self.banner.setText("大盤目前偏空：順勢和突破型態失敗的機率比平常高，寧可少做。" if bear else "")
        self.banner.setVisible(bear)
        self.timing.setText(tracking.timing_note(scan))
        self._render_top(scan["lists"].get("top", []))
        for key, col in self.columns.items():
            W.clear_layout(col)
            items = scan["lists"].get(key, [])
            if key == "trend" and scan.get("rules", {}).get(key) == "v1":
                col.addWidget(W.label("⚠ 這次抓不到月營收，名單沒有套用營收條件（舊規則）。", "muted", wrap=True))
            if not items:
                col.addWidget(W.label("今天沒有符合條件的股票。沒有機會也是一種訊息，不用硬找。", "muted", wrap=True))
            for pick in items:
                col.addWidget(PickRow(pick, self.ctx.go, self.ctx.costs(), self.budget.value(), self.with_costs.isChecked()))
        self.changed.emit()

    def _render_top(self, top: list):
        W.clear_layout(self.top_items)
        W.clear_layout(self.top_detail)
        self.rows: dict[str, tuple] = {}
        if not top:
            self.top_detail.addWidget(W.label("今天沒有符合條件的股票。", "muted", wrap=True))
            return
        for n, pick in enumerate(top):
            item = PickItem(pick, n + 1)
            item.set_budget(self.ctx.costs(), self.budget.value(), self.with_costs.isChecked())
            item.clicked.connect(lambda _=False, s=pick["id"]: self.select(s))
            self.top_items.addWidget(item)
            self.rows[pick["id"]] = (item, pick, n + 1, None)
        self.select(self.selected if self.selected in self.rows else top[0]["id"])

    def select(self, symbol: str):
        """選中一檔並顯示明細（明細第一次看到才建）。清單還沒畫好就先記著。"""
        self.selected = symbol
        rows = getattr(self, "rows", {})
        if symbol not in rows:
            return
        for key, (item, pick, rank, row) in rows.items():
            item.setChecked(key == symbol)
            if key == symbol and row is None:
                row = PickRow(pick, self.ctx.go, self.ctx.costs(), self.budget.value(), self.with_costs.isChecked(),
                              rank=rank, detail=True)
                self.top_detail.addWidget(row, 0, Qt.AlignmentFlag.AlignTop)
                rows[key] = (item, pick, rank, row)
            if row is not None:
                row.setVisible(key == symbol)

    # ───── 績效追蹤 ─────
    def load_tracking(self):
        since = (now_tpe().date() - dt.timedelta(days=360)).isoformat()
        picks = self.ctx.userdata.picks(since)
        if not picks:
            self.track_note.setText("還沒有紀錄。收盤後（14:30 以後）掃描一次，名單就會存下來；"
                                    "滿 5 個交易日後開始看得到結果。")
            self.tracked.emit([])
            return
        self.track_note.setText(f"計算中…（{len(picks)} 筆紀錄）")

        def work():
            live_day = daily.live_day()
            syms = {p["symbol"]: sources.yahoo_symbol(p["symbol"], p["market"]) for p in picks}
            syms[tracking.BENCH] = tracking.BENCH_YAHOO
            hist = daily.tracking_histories(syms, min(p["data_date"] for p in picks), self.ctx.cfg.get("finmind_token") or None)
            bench = hist.get(tracking.BENCH)
            try:
                holidays = [h["date"] for h in exchange.holidays()]
            except Exception as e:                           # 只影響「哪天會有」的估計
                log_error(f"休市日抓取失敗：{e}")
                holidays = []
            last = str(bench["dates"][-1]) if bench else now_tpe().date().isoformat()
            return (tracking.evaluate(picks, hist, bench, live_day), tracking.upcoming(last, holidays),
                    tracking.LIVE_NOTE if last == live_day else "")

        run_async(self, work, on_done=self._show_tracking,
                  on_error=lambda m: self.track_note.setText("計算失敗：" + m.splitlines()[0]), key="track")

    def _days_changed(self, n: int):
        self.ctx.cfg["track_days"] = n
        self.ctx.save()
        self._fill_batches()

    def _fill_batches(self):
        """批次選單；第一次停在最近一批「已經滿自訂天數」的，之後保留使用者選的那批。"""
        n, chosen = self.days_spin.value(), self.batch_box.currentData()
        self.batch_box.blockSignals(True)
        self.batch_box.clear()
        for b in self.batches:
            at = min(b["days"], n)
            if at:
                avg, market = (f"{v[at - 1]:+.1%}" if len(v) >= at and v[at - 1] is not None else "—" for v in (b["mean"], b["market"]))
                state = (f"抱 {n} 天" if b["days"] >= n else f"目前第 {at} 天") + f"　平均 {avg}，0050 {market}"
            else:
                state = f"還沒買進（{self.future[0]} 開盤買）"
            self.batch_box.addItem(f"{b['date']}（{len(b['items'])} 檔）　{state}", b["date"])
        k = self.batch_box.findData(chosen) if chosen else -1
        if k < 0:
            k = next((i for i, b in enumerate(self.batches) if b["days"] >= n), 0)
        self.batch_box.setCurrentIndex(k)
        self.batch_box.blockSignals(False)
        self._show_batch()

    def _show_batch(self):
        k = self.batch_box.currentIndex()
        if not 0 <= k < len(self.batches):
            return
        b = self.batches[k]
        days = list(dict.fromkeys([self.days_spin.value(), *tracking.HORIZONS]))
        heads = ["股票", "名單", "當時價", "目前"] + [f"{n} 天" for n in days]
        t = self.detail_table
        t.setRowCount(0)
        t.setColumnCount(len(heads))
        t.setHorizontalHeaderLabels(heads)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)      # 多的寬度給「名單」欄

        def add(name, lists, price, path):
            i = t.rowCount()
            t.insertRow(i)
            t.setItem(i, 0, cell(name, align_right=False))
            t.setItem(i, 1, cell(lists, align_right=False))
            t.setItem(i, 2, cell(price))
            for col, n in enumerate([max(len(path), 1), *days], 3):
                v = path[n - 1] if len(path) >= n else None
                t.setItem(i, col, cell(tracking.due(b, n, self.future), Colors.TEXT_MUTED) if v is None
                          else cell(f"{v:+.1%}", change_color(v)))

        add("這批平均", "", "", b["mean"])
        add("同期 0050", "", "", b["market"])
        for it in b["items"]:
            add(f"{it['symbol']} {it['name']}{'*' if it['old'] else ''}",
                "、".join(screener.TITLES[x] for x in it["lists"]), f"{it['price']:,.2f}", it["path"])

    def _show_tracking(self, result):
        rows, self.future, live_note = result
        self.batches = tracking.batches(rows)
        self.tracked.emit(self.batches)
        days = len({r["data_date"] for r in rows})
        matured = sum(1 for r in rows if r["r5"] is not None)
        self.track_note.setText(f"共 {days} 天、{len(rows)} 筆紀錄，其中 {matured} 筆已滿 5 個交易日。"
                                + ("　樣本少於 30 筆時，數字參考價值很低。" if matured < 30 else "")
                                + (f"\n{live_note}" if live_note else ""))

        def pct(v):
            return cell("—" if v is None else f"{v:+.1%}", None if v is None else change_color(v))

        self.sum_table.setRowCount(0)
        for s in tracking.summarize(rows):
            i = self.sum_table.rowCount()
            self.sum_table.insertRow(i)
            self.sum_table.setItem(i, 0, cell(screener.TITLES[s["list"]], align_right=False))
            self.sum_table.setItem(i, 1, cell(f"{s['horizon']} 日"))
            self.sum_table.setItem(i, 2, cell(str(s["n"])))
            self.sum_table.setItem(i, 3, cell(f"{s['win']:.0%}"))
            self.sum_table.setItem(i, 4, pct(s["mean"]))
            self.sum_table.setItem(i, 5, pct(s["avg_win"]))
            self.sum_table.setItem(i, 6, pct(s["avg_loss"]))
            self.sum_table.setItem(i, 7, cell("—" if s["beat"] is None else f"{s['beat']:.0%}"))
            self.sum_table.setItem(i, 8, pct(s["excess"]))
        self.sum_table.setVisible(self.sum_table.rowCount() > 0)
        self._fill_batches()
