"""績效試算：一次投入 / 定期定額的「過去實績」、「未來可能範圍」（蒙地卡羅）、「歷史任一天開始」壓力測試。"""
from __future__ import annotations

import datetime as dt

import numpy as np
from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QFormLayout,
                             QHBoxLayout, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from alphascope.analysis import indicators as ind
from alphascope.backtest import invest
from alphascope.theme import Colors
from alphascope.ui import widgets as W
from alphascope.ui.charts import HistChart, LineChart
from alphascope.ui.worker import run_async


def money_spin(v: float, step: float = 1000, maxv: float = 1e9) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setDecimals(0)
    s.setRange(0, maxv)
    s.setSingleStep(step)
    s.setGroupSeparatorShown(True)
    s.setValue(v)
    s.setSuffix(" 元")
    return s


class CalcPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.pd = None
        self.info = None
        self.setMinimumSize(940, 600)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(10)
        outer.add = outer.addWidget
        outer.addWidget(W.PageHeader("績效試算", "如果我當年開始存，現在會怎樣？如果現在開始存，未來大概會落在哪裡？"))
        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        # ── 左：表單 ──
        form_card = W.Card("試算條件")
        form_card.setFixedWidth(318)
        f = QFormLayout()
        f.setSpacing(8)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.sym = W.SymbolSearch("代號或名稱，例如 0050")
        self.sym.setText("0050")
        f.addRow("標的", self.sym)
        self.mode = QComboBox()
        self.mode.addItems(["定期定額", "一次投入", "一次投入 + 定期定額"])
        self.mode.currentIndexChanged.connect(self._mode_changed)
        f.addRow("方式", self.mode)
        self.initial = money_spin(100_000, 10_000)
        f.addRow("一次投入", self.initial)
        self.monthly = money_spin(5_000, 1_000)
        f.addRow("每月扣款", self.monthly)
        self.day = QSpinBox()
        self.day.setRange(1, 28)
        self.day.setValue(6)
        self.day.setSuffix(" 號")
        f.addRow("扣款日", self.day)
        self.step = QDoubleSpinBox()
        self.step.setRange(0, 30)
        self.step.setDecimals(0)
        self.step.setSuffix(" %")
        self.step.setToolTip("每年把每月扣款調高幾 %（例如加薪後多存一點）")
        f.addRow("每年加碼", self.step)
        self.start = QDateEdit()
        self.start.setCalendarPopup(True)
        self.start.setDisplayFormat("yyyy-MM-dd")
        self.start.setDate(QDate.currentDate().addYears(-10))
        f.addRow("開始日期", self.start)
        chips = QHBoxLayout()
        chips.setSpacing(4)
        for yrs in (3, 5, 10, 20):
            b = QPushButton(f"{yrs}年")
            b.setProperty("cls", "chip")
            b.setStyleSheet("padding: 3px 4px;")        # 表單欄位窄，chip 預設左右留白會把「10年」擠成「0年」
            b.clicked.connect(lambda _=False, y=yrs: self.start.setDate(QDate.currentDate().addYears(-y)))
            chips.addWidget(b)
        f.addRow("", chips)
        self.reinvest = QCheckBox("股利自動再投入")
        self.reinvest.setChecked(True)
        f.addRow("", self.reinvest)
        self.future = QSpinBox()
        self.future.setRange(1, 40)
        self.future.setValue(10)
        self.future.setSuffix(" 年")
        f.addRow("預測未來", self.future)
        self.hold = QSpinBox()
        self.hold.setRange(1, 20)
        self.hold.setValue(5)
        self.hold.setSuffix(" 年")
        f.addRow("壓力測試持有", self.hold)
        form_card.add(f)
        self.run_btn = QPushButton("開始試算")
        self.run_btn.setProperty("cls", "primary")
        self.run_btn.clicked.connect(self.run)
        form_card.add(self.run_btn)
        self.cost_note = W.label("", "muted", wrap=True)
        form_card.add(self.cost_note)
        form_card.add(W.ExplainLabel(
            f"小提醒：{W.term_link('dca', '定期定額')}最適合長期向上的大盤型 ETF（例如 0050、006208）。"
            "個股可能長期下跌，定期定額一樣會虧。"))
        form_card.outer.addStretch(1)
        body.addWidget(form_card)

        # ── 右：結果分頁 ──
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_past(), "過去實績")
        self.tabs.addTab(self._build_future(), "未來可能範圍")
        self.tabs.addTab(self._build_stress(), "歷史壓力測試")
        body.addWidget(self.tabs, 1)
        self._mode_changed()

    def _mode_changed(self):
        m = self.mode.currentIndex()
        self.initial.setEnabled(m in (1, 2))
        self.monthly.setEnabled(m in (0, 2))
        self.day.setEnabled(m in (0, 2))
        self.step.setEnabled(m in (0, 2))

    def _tab(self) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)
        return w, v

    def _build_past(self) -> QWidget:
        w, v = self._tab()
        self.p_tiles = {k: W.StatTile(t, term, big=False) for k, t, term in (
            ("in", "總共投入", "dca"), ("final", "現在價值", None), ("profit", "賺 / 賠", "total_return"),
            ("xirr", "年化報酬（XIRR）", "xirr"), ("div", "領到的股利", "dividend"), ("worst", "最慘的時候", "drawdown"))}
        v.addLayout(W.grid(list(self.p_tiles.values()), 3, 8))
        self.p_chart = LineChart("dates", "money")
        self.p_chart.setMinimumHeight(260)
        v.addWidget(self.p_chart, 1)
        self.p_text = W.ExplainLabel("")
        v.addWidget(self.p_text)
        return w

    def _build_future(self) -> QWidget:
        w, v = self._tab()
        self.f_tiles = {k: W.StatTile(t, term, big=False) for k, t, term in (
            ("p10", "倒楣的情況（P10）", "percentile"), ("p50", "中間的情況（P50）", "percentile"),
            ("p90", "幸運的情況（P90）", "percentile"), ("loss", "最後還是賠錢的機率", "monte_carlo"),
            ("double", "翻倍以上的機率", "monte_carlo"), ("in", "總共會投入", "dca"))}
        v.addLayout(W.grid(list(self.f_tiles.values()), 3, 8))
        self.f_chart = LineChart("months", "money")
        self.f_chart.setMinimumHeight(260)
        v.addWidget(self.f_chart, 1)
        self.f_text = W.ExplainLabel("")
        v.addWidget(self.f_text)
        return w

    def _build_stress(self) -> QWidget:
        w, v = self._tab()
        self.s_tiles = {k: W.StatTile(t, term, big=False) for k, t, term in (
            ("worst", "史上最倒楣的開始", "rolling"), ("median", "一般情況（中位數）", "percentile"),
            ("best", "史上最幸運的開始", "rolling"), ("loss", "持有期滿仍賠錢的機率", "rolling"))}
        v.addLayout(W.grid(list(self.s_tiles.values()), 4, 8))
        self.s_hist = HistChart(220)
        v.addWidget(self.s_hist, 1)
        self.s_text = W.ExplainLabel("")
        v.addWidget(self.s_text)
        return w

    # ───── 互動 ─────
    def on_symbols(self, symbols):
        self.sym.set_symbols(symbols)

    def on_show(self, symbol: str | None = None, **kw):
        c = self.ctx.costs()
        self.cost_note.setText(f"成本：手續費 {c.fee_rate * c.discount:.4%}（{c.discount * 10:g} 折）、零股最低 {c.odd_min_fee:g} 元、"
                               f"滑價 {c.slippage:.2%}。可到「系統設定」修改。")
        if symbol:
            self.sym.setText(symbol)
            self.run()
        elif self.pd is None:
            self.run()

    def run(self):
        info = self.ctx.service.resolve(W.SymbolSearch._code(self.sym.text()))
        if info is None:
            self.ctx.status("找不到這個代號", 6000)
            return
        if info["kind"] == "index":
            self.ctx.status("指數不能直接買，請改用追蹤大盤的 ETF（例如 0050、006208）", 8000)
            return
        self.info = info
        m = self.mode.currentIndex()
        plan = invest.InvestPlan(
            initial=self.initial.value() if m in (1, 2) else 0.0,
            monthly=self.monthly.value() if m in (0, 2) else 0.0,
            day=self.day.value(), start=self.start.date().toString("yyyy-MM-dd"),
            reinvest=self.reinvest.isChecked(), step_up=self.step.value() / 100 if m in (0, 2) else 0.0)
        if plan.initial <= 0 and plan.monthly <= 0:
            self.ctx.status("請輸入投入金額", 5000)
            return
        self.run_btn.setEnabled(False)
        self.ctx.status(f"試算 {info['name']}…")
        costs, kind = self.ctx.costs(), info["kind"]
        years_future, hold = self.future.value(), self.hold.value()

        def work():
            pd = self.ctx.service.get_prices(info["yahoo"])
            sim = invest.simulate(pd, plan, costs, kind)
            tri = ind.total_return_index(pd.close, pd.dividend_array())
            mc = invest.monte_carlo(tri, years_future, plan.initial, plan.monthly, step_up=plan.step_up)
            ro_lump = invest.rolling_outcomes(tri, pd.dates, hold, monthly=False)
            ro_dca = invest.rolling_outcomes(tri, pd.dates, hold, monthly=True)
            return pd, plan, sim, mc, ro_lump, ro_dca, years_future, hold

        run_async(self, work, on_done=self._show, on_error=self._fail)

    def _fail(self, msg):
        self.run_btn.setEnabled(True)
        self.ctx.status("試算失敗：" + msg.splitlines()[0], 10000)
        self.p_text.setText("試算失敗：" + msg.splitlines()[0])

    def _show(self, res):
        pd, plan, sim, mc, ro_lump, ro_dca, years_future, hold = res
        self.run_btn.setEnabled(True)
        self.pd = pd
        name = self.info["name"]
        # 過去
        t = self.p_tiles
        t["in"].set(W.fmt_money(sim["total_in"]), f"買了 {sim['buys']} 次，手續費 {sim['fees']:,.0f} 元")
        t["final"].set(W.fmt_money(sim["final"]), f"持有 {sim['shares_final']:,} 股")
        t["profit"].set(W.fmt_money(sim["profit"]), W.fmt_pct(sim["return"]), color_by=sim["profit"])
        t["xirr"].set(W.fmt_pct(sim["xirr"]), f"期間 {sim['years']:.1f} 年", color_by=sim["xirr"])
        t["div"].set(W.fmt_money(sim["dividends"]), "已再投入" if plan.reinvest else "領現金放著")
        t["worst"].set(W.fmt_pct(sim["worst_gain"]), f"{sim['worst_date']} 帳面最低點", color_by=sim["worst_gain"])
        self.p_chart.set_series([
            {"name": "資產價值", "y": sim["value"], "color": "ACCENT", "width": 2.2},
            {"name": "累計投入本金", "y": sim["invested"], "color": "AMBER", "width": 1.6, "dash": True, "glow": False},
        ], dates=sim["dates"])
        start = sim["dates"][0]
        how = []
        if plan.initial:
            how.append(f"一開始投入 {plan.initial:,.0f} 元")
        if plan.monthly:
            how.append(f"每月 {plan.day} 號扣 {plan.monthly:,.0f} 元")
        self.p_text.setText(
            f"如果你從 {start} 開始買 {name}（{'、'.join(how)}），到 {sim['dates'][-1]} 總共投入 "
            f"<b>{sim['total_in']:,.0f}</b> 元，現在價值 <b>{sim['final']:,.0f}</b> 元"
            f"（{'賺' if sim['profit'] >= 0 else '賠'} {abs(sim['profit']):,.0f} 元）。<br>"
            f"換算{W.term_link('xirr', '年化報酬')}約 <b>{sim['xirr']:+.1%}</b>。過程中最慘的時候（{sim['worst_date']}）"
            f"帳面是 <b>{sim['worst_gain']:+.1%}</b>——能不能撐過那段時間繼續扣款，才是長期投資真正的關卡。"
            f"<br>藍線高於黃色虛線 = 賺錢，低於 = 帳面虧損。")
        # 未來
        f = self.f_tiles
        p = mc["p"]
        f["p10"].set(W.fmt_money(p[10]), W.fmt_pct(p[10] / mc["total_in"] - 1) if mc["total_in"] else "", color_by=p[10] - mc["total_in"])
        f["p50"].set(W.fmt_money(p[50]), W.fmt_pct(p[50] / mc["total_in"] - 1) if mc["total_in"] else "", color_by=p[50] - mc["total_in"])
        f["p90"].set(W.fmt_money(p[90]), W.fmt_pct(p[90] / mc["total_in"] - 1) if mc["total_in"] else "", color_by=p[90] - mc["total_in"])
        f["loss"].set(W.fmt_pct(mc["loss_prob"], 0, sign=False), "最後價值低於投入本金", color="DOWN" if mc["loss_prob"] > 0.2 else None)
        f["double"].set(W.fmt_pct(mc["double_prob"], 0, sign=False), "最後價值 ≥ 投入本金 2 倍")
        f["in"].set(W.fmt_money(mc["total_in"]), f"{years_future} 年")
        b = mc["bands"]
        x = mc["months"]
        self.f_chart.set_series([
            {"name": "中間情況 P50", "y": b[50], "color": "ACCENT", "width": 2.4},
            {"name": "幸運 P90", "y": b[90], "color": "UP", "width": 1.2, "glow": False},
            {"name": "倒楣 P10", "y": b[10], "color": "DOWN", "width": 1.2, "glow": False},
            {"name": "投入本金", "y": mc["invested"], "color": "AMBER", "width": 1.4, "dash": True, "glow": False},
        ], x=x)
        self.f_chart.add_band(b[5], b[95], "ACCENT", 22)
        self.f_chart.add_band(b[25], b[75], "ACCENT", 45)
        self.f_text.setText(
            f"用 {name} 過去 {mc['sample_years']:.0f} 年的漲跌「性格」（年化約 {mc['hist_cagr']:+.1%}、"
            f"{W.term_link('volatility', '波動度')} {mc['hist_vol']:.0%}），隨機拼出 1,000 種未來 {years_future} 年的走法。"
            f"深色帶 = 一半的情況落在這裡，淺色帶 = 九成的情況落在這裡。<br>"
            f"<b>重點不是 P90 有多好，而是 P10（倒楣時）你能不能接受。</b>"
            f"這是{W.term_link('monte_carlo', '蒙地卡羅模擬')}，假設未來跟過去性格相似，不是預言。")
        # 壓力測試
        ro = ro_dca if plan.monthly > 0 and plan.initial <= 0 else ro_lump
        st = self.s_tiles
        if ro.get("n"):
            st["worst"].set(W.fmt_pct(ro["worst"]), f"從 {ro['worst_start']} 開始", color_by=ro["worst"])
            st["median"].set(W.fmt_pct(ro["median"]), f"共 {ro['n']:,} 種開始時間點", color_by=ro["median"])
            st["best"].set(W.fmt_pct(ro["best"]), f"從 {ro['best_start']} 開始", color_by=ro["best"])
            st["loss"].set(W.fmt_pct(ro["loss_prob"], 0, sign=False), f"持有 {hold} 年後", color="DOWN" if ro["loss_prob"] > 0.2 else None)
            self.s_hist.set_data(ro["total"], marks=[(0.0, "TEXT_MUTED", ""), (ro["median"], "ACCENT", "中位數")])
            mode_txt = "每月定期定額" if ro.get("monthly") else "一次投入"
            other = ro_lump if ro.get("monthly") else ro_dca
            cmp = ""
            if other.get("n"):
                cmp = (f"<br>對照：如果改成{'一次投入' if ro.get('monthly') else '每月定期定額'}，"
                       f"持有 {hold} 年賠錢的機率是 {other['loss_prob']:.0%}、最慘 {other['worst']:+.0%}。")
            self.s_text.setText(
                f"把歷史上「每一天」都當成開始日，{mode_txt}買 {name}、持有 {hold} 年，總報酬的分布如上。<br>"
                f"最倒楣的人（{ro['worst_start']} 開始）{ro['worst']:+.0%}，最幸運的人 {ro['best']:+.0%}，"
                f"持有期滿還賠錢的機率 <b>{ro['loss_prob']:.0%}</b>。試著把「壓力測試持有」調長，通常賠錢機率會下降。{cmp}")
        else:
            for tile in st.values():
                tile.set("—")
            self.s_text.setText(f"歷史資料不足 {hold} 年，無法做壓力測試。請把持有年數調短。")
            self.s_hist.set_data([])
        self.ctx.status(f"{name} 試算完成", 5000)
