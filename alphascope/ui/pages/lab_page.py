"""策略實驗室：選模板 -> 自動長出參數欄位 -> 回測 -> 防呆警報（隨機對照、樣本外、參數熱圖）。"""
from __future__ import annotations

import copy
import json

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import (QComboBox, QDateEdit, QDoubleSpinBox, QFormLayout, QHBoxLayout, QPushButton,
                             QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from alphascope.backtest import blocks, guards, lab, strategies
from alphascope.theme import Colors, change_color, register_theme_callback
from alphascope.ui import widgets as W
from alphascope.ui.block_dialog import BLANK, BlockDialog
from alphascope.ui.charts import HeatmapChart, HistChart, LineChart, PriceChart
from alphascope.ui.pages.stock_page import cell, table
from alphascope.ui.worker import run_async


class WarningCard(W.Card):
    ICON = {"danger": "✖", "warn": "⚠", "good": "✔", "info": "ℹ"}
    COLOR = {"danger": "DANGER", "warn": "WARNING", "good": "SUCCESS", "info": "TEXT_SECONDARY"}

    def __init__(self, w: guards.Warning_):
        super().__init__()
        self.w = w
        row = QHBoxLayout()
        self.icon = W.label(self.ICON.get(w.level, "•"), bold=True, size=14)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        head = QHBoxLayout()
        self.title = W.label(w.title, bold=True)
        head.addWidget(self.title)
        if w.term:
            head.addWidget(W.HelpButton(w.term))
        head.addStretch(1)
        col.addLayout(head)
        col.addWidget(W.label(w.text, "secondary", wrap=True))
        row.addLayout(col, 1)
        self.add(row)
        register_theme_callback(self, self._recolor)
        self._recolor()

    def _recolor(self):
        c = getattr(Colors, self.COLOR.get(self.w.level, "TEXT_SECONDARY"))
        self.icon.setStyleSheet(f"color: {c};")
        self.title.setStyleSheet(f"color: {c};")
        self.setStyleSheet(f"QFrame#card {{ border-left: 3px solid {c}; }}")


class LabPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.pd = None
        self.info = None
        self.param_widgets: dict[str, QSpinBox | QDoubleSpinBox] = {}
        self.setMinimumSize(940, 600)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(10)
        outer.addWidget(W.PageHeader("策略實驗室", "用過去的資料測試一套買賣規則，並自動檢查「好看的結果是不是只是運氣」。"))
        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        # ── 左：設定 ──
        form_card = W.Card("回測設定", term="backtest")
        form_card.setFixedWidth(318)
        f = QFormLayout()
        f.setSpacing(8)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.sym = W.SymbolSearch("代號或名稱，例如 0050")
        self.sym.setText("0050")
        f.addRow("標的", self.sym)
        self.draft = None                      # 目前的積木策略 spec（None = 內建策略）
        self._last_key = strategies.STRATEGIES[0].id
        self.strat = QComboBox()
        self._fill_strategies(self._last_key)
        self.strat.activated.connect(self._picked)
        f.addRow("策略", self.strat)
        self.start = QDateEdit()
        self.start.setCalendarPopup(True)
        self.start.setDisplayFormat("yyyy-MM-dd")
        self.start.setDate(QDate(2005, 1, 1))
        f.addRow("開始日期", self.start)
        self.capital = QDoubleSpinBox()
        self.capital.setDecimals(0)
        self.capital.setRange(10_000, 1e9)
        self.capital.setSingleStep(10_000)
        self.capital.setGroupSeparatorShown(True)
        self.capital.setSuffix(" 元")
        self.capital.setValue(100_000)
        f.addRow("初始資金", self.capital)
        form_card.add(f)
        self.desc = W.label("", "secondary", wrap=True)
        self.desc.setTextFormat(Qt.TextFormat.RichText)
        form_card.add(self.desc)
        form_card.add(W.label("參數", "section"))
        self.param_form = QFormLayout()
        self.param_form.setSpacing(6)
        self.param_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form_card.add(self.param_form)
        row = QHBoxLayout()
        self.reset_btn = QPushButton("恢復預設")
        self.reset_btn.setProperty("cls", "ghost")
        self.reset_btn.clicked.connect(lambda: self._picked())
        self.run_btn = QPushButton("開始回測")
        self.run_btn.setProperty("cls", "primary")
        self.run_btn.clicked.connect(self.run)
        row.addWidget(self.reset_btn)
        row.addWidget(self.run_btn, 1)
        form_card.add(row)
        self.cost_note = W.label("", "muted", wrap=True)
        form_card.add(self.cost_note)
        form_card.add(W.ExplainLabel(
            f"規則：每天收盤後判斷訊號，<b>隔天開盤</b>才買賣（不偷看未來）；整股 / 零股都算手續費與證交稅，"
            f"股利入帳。全部資金進出，不加槓桿、不放空。"))
        form_card.outer.addStretch(1)
        body.addWidget(form_card)

        # ── 右：結果 ──
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_result(), "績效")
        self.tabs.addTab(self._build_guard(), "防呆警報")
        self.tabs.addTab(self._build_heat(), "參數熱圖")
        self.tabs.addTab(self._build_trades(), "買賣點與明細")
        body.addWidget(self.tabs, 1)
        self._strategy_changed()

    # ───── 分頁 ─────
    def _tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)
        return w, v

    def _build_result(self):
        w, v = self._tab()
        self.r_tiles = {k: W.StatTile(t, term, big=False) for k, t, term in (
            ("cagr", "年化報酬", "cagr"), ("mdd", "最大回撤", "drawdown"), ("sharpe", "夏普值", "sharpe"),
            ("trades", "交易次數 / 勝率", "win_rate"), ("exposure", "持股時間比例", "exposure"),
            ("final", "最後資產", None))}
        v.addLayout(W.grid(list(self.r_tiles.values()), 3, 8))
        self.r_chart = LineChart("dates", "money")
        self.r_chart.setMinimumHeight(250)
        v.addWidget(self.r_chart, 1)
        self.r_text = W.ExplainLabel("")
        v.addWidget(self.r_text)
        return w

    def _build_guard(self):
        w, v = self._tab()
        self.g_list = QVBoxLayout()
        self.g_list.setSpacing(6)
        v.addLayout(self.g_list)
        row = QHBoxLayout()
        c1 = W.Card("隨機對照：策略 vs 300 個亂買版本", term="random_test")
        self.g_hist = HistChart(180)
        c1.add(self.g_hist, 1)
        self.g_rnd = W.label("", "muted", wrap=True)
        c1.add(self.g_rnd)
        row.addWidget(c1, 3)
        c2 = W.Card("樣本外測試", term="out_of_sample")
        self.g_oos = W.label("—", wrap=True)
        self.g_oos.setTextFormat(Qt.TextFormat.RichText)
        c2.add(self.g_oos)
        c2.outer.addStretch(1)
        row.addWidget(c2, 2)
        v.addLayout(row, 1)
        return w

    def _build_heat(self):
        w, v = self._tab()
        v.addWidget(W.ExplainLabel(
            "把兩個參數各換 9 種數字、全部組合都回測一次，格子裡是年化報酬（%）。<b>好策略是一大片顏色差不多的區域</b>；"
            "如果只有你選的那一格特別紅、旁邊都很普通，代表參數是「剛好調出來的」，換一段時間很可能失靈。"))
        self.heat = HeatmapChart(320)
        v.addWidget(self.heat, 1)
        self.heat_note = W.label("", "muted", wrap=True)
        v.addWidget(self.heat_note)
        return w

    def _build_trades(self):
        w, v = self._tab()
        # 上：買賣點圖（左）＋逐年報酬（右，固定寬度：用比例分配時 3 欄會被壓成「+44....」）
        # 下：逐筆交易明細佔滿整寬（6 欄，日期與價格不被截斷）
        top = QHBoxLayout()
        self.t_chart = PriceChart(show_volume=False)
        self.t_chart.setMinimumHeight(260)
        top.addWidget(self.t_chart, 1)
        self.year_table = table(["年度", "策略", "買進持有"], 170)
        self.year_table.setFixedWidth(260)
        top.addWidget(self.year_table, 0)
        v.addLayout(top, 3)
        self.trade_table = table(["買進日", "買價", "賣出日", "賣價", "持有天數", "報酬"], 170, fit=True)
        v.addWidget(self.trade_table, 2)
        return w

    # ───── 策略選單與積木策略 ─────
    def _saved(self) -> list[dict]:
        try:
            return [blocks.clean(s) for s in json.loads(self.ctx.userdata.doc("blocks") or "[]")]
        except (ValueError, TypeError):
            return []

    def _fill_strategies(self, key: str):
        self.strat.blockSignals(True)
        self.strat.clear()
        for s in strategies.STRATEGIES:
            self.strat.addItem(s.name, s.id)
        self.strat.insertSeparator(self.strat.count())
        for i, s in enumerate(self._saved()):
            self.strat.addItem("積木：" + s["name"], f"saved:{i}")
        for i, s in enumerate(blocks.PRESETS):
            self.strat.addItem("積木範例：" + s["name"], f"preset:{i}")
        self.strat.addItem("＋ 自己組一個積木策略", "new")
        self.strat.setCurrentIndex(max(0, self.strat.findData(key)))
        self.strat.blockSignals(False)

    def _picked(self, *_):
        key = self.strat.currentData()
        kind, _sep, n = key.partition(":")
        if kind == "new":
            if not self._edit(copy.deepcopy(BLANK)):
                self.strat.setCurrentIndex(self.strat.findData(self._last_key))
            return
        saved = self._saved()
        self.draft = saved[int(n)] if kind == "saved" else copy.deepcopy(blocks.PRESETS[int(n)]) if kind == "preset" else None
        self._last_key = key
        self._strategy_changed()

    def _edit(self, spec: dict | None = None) -> bool:
        key = self.strat.currentData()
        dlg = BlockDialog(self, spec or self.draft, can_delete=key.startswith("saved:"))
        if not dlg.exec():
            return False
        saved = self._saved()
        if dlg.deleted:
            saved.pop(int(key.split(":")[1]))
            self.ctx.userdata.set_doc("blocks", json.dumps(saved, ensure_ascii=False))
            self.draft, self._last_key = None, "ma_cross"
        else:
            self.draft = dlg.result_spec
            if dlg.save:
                saved = [s for s in saved if s["name"] != self.draft["name"]] + [self.draft]     # 同名就覆蓋
                self.ctx.userdata.set_doc("blocks", json.dumps(saved, ensure_ascii=False))
                self._last_key = f"saved:{len(saved) - 1}"
            else:
                self._last_key = key
        self._fill_strategies(self._last_key)
        self._strategy_changed()
        return True

    # ───── 參數欄位 ─────
    def _current(self) -> strategies.Strategy:
        return blocks.make(self.draft) if self.draft else strategies.BY_ID[self._last_key]

    def _strategy_changed(self, *_):
        st = self._current()
        W.clear_layout(self.param_form)
        self.param_widgets.clear()
        self.desc.setText(
            f"<b>{st.one_liner}</b><br>{st.logic}<br>"
            f"<span style='color:{Colors.SUCCESS}'>適合：</span>{st.good_for}<br>"
            f"<span style='color:{Colors.WARNING}'>弱點：</span>{st.weakness}<br>"
            + ("看懂：" + "、".join(W.term_link(t) for t in st.terms) if st.terms else ""))
        try:
            self.desc.linkActivated.disconnect()
        except TypeError:
            pass
        self.desc.linkActivated.connect(W._open_term_link)
        if self.draft:                                      # 積木策略的數字在編輯視窗裡改
            edit = QPushButton("編輯條件…")
            edit.clicked.connect(lambda: self._edit())
            self.param_form.addRow(edit)
            return
        if not st.params:
            self.param_form.addRow(W.label("這個策略沒有參數。", "muted"))
        for p in st.params:
            if p.is_int:
                sp = QSpinBox()
                sp.setRange(int(p.lo), int(p.hi))
                sp.setSingleStep(int(p.step))
                sp.setValue(int(p.default))
            else:
                sp = QDoubleSpinBox()
                sp.setDecimals(1)
                sp.setRange(p.lo, p.hi)
                sp.setSingleStep(p.step)
                sp.setValue(p.default)
            self.param_widgets[p.key] = sp
            lab = W.label(p.label)
            self.param_form.addRow(lab, sp)

    def _params(self) -> dict:
        return {k: w.value() for k, w in self.param_widgets.items()}

    # ───── 執行 ─────
    def on_symbols(self, symbols):
        self.sym.set_symbols(symbols)

    def on_show(self, symbol: str | None = None, **kw):
        c = self.ctx.costs()
        self.cost_note.setText(f"成本：手續費 {c.fee_rate * c.discount:.4%}（{c.discount * 10:g} 折）、"
                               f"證交稅 股票 0.3% / ETF 0.1%、滑價 {c.slippage:.2%}。")
        if symbol:
            self.sym.setText(symbol)
            self.run()

    def run(self):
        info = self.ctx.service.resolve(W.SymbolSearch._code(self.sym.text()))
        if info is None:
            self.ctx.status("找不到這個代號", 6000)
            return
        params = self._params()
        if not guards.valid_params(params):
            self.ctx.status("參數不合理：短天期要小於長天期、買進門檻要低於賣出門檻", 8000)
            return
        self.info = info
        st = self._current()
        costs = self.ctx.costs()
        kind = "etf" if info["kind"] == "index" else info["kind"]
        capital = self.capital.value()
        start_date = self.start.date().toString("yyyy-MM-dd")
        self.run_btn.setEnabled(False)
        self.ctx.status(f"回測 {info['name']}「{st.name}」中…（含隨機對照、樣本外與參數熱圖）")

        def work():
            prices = self.ctx.service.get_prices(info["yahoo"])
            return lab.run(prices, st, params, start_date, capital, costs, kind)

        run_async(self, work, on_done=self._show, on_error=self._fail)

    def _fail(self, msg):
        self.run_btn.setEnabled(True)
        self.ctx.status("回測失敗：" + msg.splitlines()[0], 10000)
        self.r_text.setText("回測失敗：" + msg.splitlines()[0])

    def _show(self, res):
        sub, s0, st, params, r, sm, bh, bh_sm, rnd, oos, sens, warns = (res[k] for k in (
            "sub", "s0", "strat", "params", "result", "summary", "bh", "bh_summary", "random", "oos", "sens", "warnings"))
        self.run_btn.setEnabled(True)
        name = self.info["name"]
        t = self.r_tiles
        t["cagr"].set(W.fmt_pct(sm["cagr"]), f"買進持有 {W.fmt_pct(bh_sm['cagr'])}", color_by=sm["cagr"])
        t["mdd"].set(W.fmt_pct(sm["mdd"]), f"買進持有 {W.fmt_pct(bh_sm['mdd'])}", color="DOWN")
        t["sharpe"].set(W.fmt_num(sm["sharpe"]), f"買進持有 {W.fmt_num(bh_sm['sharpe'])}")
        n_tr = sm.get("n_trades", 0)
        wr = sm.get("win_rate", float("nan"))
        t["trades"].set(f"{n_tr} 次", f"勝率 {W.fmt_pct(wr, 0, sign=False)}，平均持有 {sm.get('avg_hold', float('nan')):.0f} 天"
                        if n_tr else "沒有完成的交易")
        t["exposure"].set(W.fmt_pct(r["exposure"], 0, sign=False), "其餘時間抱現金")
        t["final"].set(W.fmt_money(sm["end_value"]), f"手續費 {r['fees']:,.0f}、稅 {r['tax']:,.0f}")
        d = sub.dates[s0:]
        self.r_chart.set_series([
            {"name": st.name, "y": r["equity"][s0:], "color": "ACCENT", "width": 2.2},
            {"name": "買進持有", "y": bh["equity"][s0:], "color": "AMBER", "width": 1.6},
        ], dates=d)
        dd_txt = (f"最慘的一段是 {sm['mdd_peak']} 到 {sm['mdd_trough']}，資產從高點掉了 {abs(sm['mdd']):.0%}"
                  + (f"，花了 {sm['recover_days']} 個交易日才回到高點。" if sm.get("recover_days") is not None else "，到現在還沒回到高點。"))
        self.r_text.setText(
            f"從 {d[0]} 到 {d[-1]}（{sm['years']:.1f} 年）用「{st.name}」操作 {name}："
            f"年化 <b>{sm['cagr']:+.1%}</b>，同期什麼都不做抱著是 <b>{bh_sm['cagr']:+.1%}</b>。<br>{dd_txt}<br>"
            f"報酬高不一定好：也要看{W.term_link('drawdown', '最大回撤')}你撐不撐得住。到「防呆警報」分頁看這個結果可不可信。")
        # 防呆
        W.clear_layout(self.g_list)
        for w in warns:
            self.g_list.addWidget(WarningCard(w))
        if rnd.get("ok"):
            self.g_hist.set_data(rnd["sims"], neutral=True,
                                 marks=[(rnd["real"], "ACCENT", " 你的策略"), (rnd["median"], "AMBER", " 隨機中位數")])
            self.g_rnd.setText(f"灰柱 = 300 個「持有天數一樣、但進出時間隨機」的版本的年化報酬分布。"
                               f"你的策略 {rnd['real']:+.1%}，贏過 {rnd['pct']:.0f}% 的隨機版本。")
        else:
            self.g_hist.set_data([])
            self.g_rnd.setText("交易次數太少（或買進持有），無法做隨機對照。")
        if oos.get("ok"):
            col = lambda v: change_color(v)
            self.g_oos.setText(
                f"以 <b>{oos['cut_date']}</b> 切成兩段：<br><br>"
                f"前段（樣本內）：策略 <span style='color:{col(oos['in'])}'>{oos['in']:+.1%}</span>　"
                f"買進持有 {oos['bh_in']:+.1%}<br>"
                f"後段（樣本外）：策略 <span style='color:{col(oos['out'])}'>{oos['out']:+.1%}</span>　"
                f"買進持有 {oos['bh_out']:+.1%}<br><br>"
                f"<span style='color:{Colors.TEXT_MUTED}'>後段就像「沒看過的未來」。如果策略只在前段好看、後段就不行，"
                f"代表規則是照著過去量身訂做的。</span>")
        else:
            self.g_oos.setText("資料太短，無法切成兩段比較。")
        # 熱圖
        if sens:
            self.heat.set_data(sens)
            self.heat_note.setText(f"框起來的是目前參數。附近組合有 {sens['share_positive']:.0%} 年化為正；"
                                   f"最好的一格比中位數高 {sens['spread'] * 100:.1f} 個百分點。")
        else:
            self.heat.set_data(None)
            self.heat_note.setText("這個策略參數少於兩個，沒有熱圖。可以手動改參數重跑，看結果變化大不大。")
        # 買賣點
        self.t_chart.set_data(sub, [(n, y, c, True) for n, y, c in lab.overlays(st, params, sub.close)],
                              show_last=len(sub) - s0)
        trades = list(r["trades"]) + ([r["open_trade"]] if r.get("open_trade") else [])
        self.t_chart.add_markers(trades)
        self.trade_table.setRowCount(0)
        for tr in reversed(trades):
            row = self.trade_table.rowCount()
            self.trade_table.insertRow(row)
            self.trade_table.setItem(row, 0, cell(str(tr["entry_date"]), align_right=False))
            self.trade_table.setItem(row, 1, cell(f"{tr['entry_px']:,.2f}"))
            self.trade_table.setItem(row, 2, cell("持有中" if tr.get("open") else str(tr["exit_date"]), align_right=False))
            self.trade_table.setItem(row, 3, cell(f"{tr['exit_px']:,.2f}"))
            self.trade_table.setItem(row, 4, cell(f"{tr['days']}"))
            self.trade_table.setItem(row, 5, cell(W.fmt_pct(tr["ret"]), change_color(tr["ret"])))
        self.year_table.setRowCount(0)
        bh_year = dict(bh_sm.get("yearly", []))
        for y, v in reversed(sm.get("yearly", [])):
            row = self.year_table.rowCount()
            self.year_table.insertRow(row)
            self.year_table.setItem(row, 0, cell(str(y), align_right=False))
            self.year_table.setItem(row, 1, cell(W.fmt_pct(v), change_color(v)))
            b = bh_year.get(y, float("nan"))
            self.year_table.setItem(row, 2, cell(W.fmt_pct(b), change_color(b)))
        self.ctx.status(f"{name}「{st.name}」回測完成：年化 {sm['cagr']:+.1%}", 8000)
