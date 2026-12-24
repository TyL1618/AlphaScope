"""個股分析：輸入代號 -> 走勢圖、白話體檢、相似歷史情境、基本面與籌碼、配息紀錄。"""
from __future__ import annotations

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                             QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from alphascope.analysis import analog, fundamentals as fd, indicators as ind, insights, reach
from alphascope.data.service import is_trading_hours, now_tpe
from alphascope.theme import Colors, change_color, register_theme_callback
from alphascope.ui import widgets as W
from alphascope.ui.charts import HistChart, PriceChart
from alphascope.ui.worker import run_async

QUICK = [("0050", "0050"), ("0056", "0056"), ("00878", "00878"), ("2330", "台積電"), ("2317", "鴻海"), ("大盤", "大盤")]


def table(headers: list[str], min_h: int = 160, fit: bool = False) -> QTableWidget:
    """fit=True：欄寬依內容（日期、價格不被截成「202...」），多出的空間給最後一欄。"""
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    if fit:
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setStretchLastSection(True)
    else:
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.setMinimumHeight(min_h)
    return t


def cell(text: str, color: str | None = None, align_right: bool = True) -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    if align_right:
        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if color:
        from PyQt6.QtGui import QColor
        it.setForeground(QColor(color))
    return it


class StockPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.info = None
        self.pd = None
        self.setMinimumSize(940, 860)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(10)
        lay.addWidget(W.PageHeader("個股分析", "輸入任何台股、ETF 代號或名稱，馬上看懂它最近在幹嘛。"))

        bar = QHBoxLayout()
        self.search = W.SymbolSearch()
        self.search.submitted.connect(self.load)
        bar.addWidget(self.search, 1)
        go = QPushButton("分析")
        go.setProperty("cls", "primary")
        go.clicked.connect(lambda: self.load(W.SymbolSearch._code(self.search.text())))
        bar.addWidget(go)
        for code, name in QUICK:
            b = QPushButton(name)
            b.setProperty("cls", "chip")
            b.clicked.connect(lambda _=False, c=code: (self.search.setText(c), self.load(c)))
            bar.addWidget(b)
        lay.addLayout(bar)

        # 名稱 + 價格列
        hrow = QHBoxLayout()
        self.name = W.label("—", bold=True, size=18)
        hrow.addWidget(self.name)
        self.meta = W.label("", "muted")
        hrow.addWidget(self.meta)
        hrow.addStretch(1)
        self.price = W.label("", bold=True, size=20, mono=True)
        hrow.addWidget(self.price)
        self.chg = W.label("", bold=True, size=13, mono=True)
        hrow.addWidget(self.chg)
        lay.addLayout(hrow)
        self.sub = W.label("", "muted", wrap=True)
        lay.addWidget(self.sub)

        # 關鍵數字
        self.t_pos = W.StatTile("一年高低位置", "hi52")
        self.t_r1m = W.StatTile("近 1 個月", "change_pct")
        self.t_r1y = W.StatTile("近 1 年（未含息）", "change_pct")
        self.t_yield = W.StatTile("近一年殖利率", "yield")
        self.t_per = W.StatTile("本益比 / 淨值比", "per")
        self.t_vol = W.StatTile("年化波動度", "volatility")
        lay.addLayout(W.grid([self.t_pos, self.t_r1m, self.t_r1y, self.t_yield, self.t_per, self.t_vol], 6))

        # 圖
        chart_card = W.Card("走勢圖（滾輪縮放、拖曳平移；點上方色標開關均線）", term="candle")
        rng = QHBoxLayout()
        rng.addWidget(W.label("顯示範圍：", "muted"))
        self.range_group = QButtonGroup(self)
        for k, txt in ((60, "3 個月"), (125, "半年"), (250, "1 年"), (750, "3 年"), (1250, "5 年"), (0, "全部")):
            b = QPushButton(txt)
            b.setProperty("cls", "chip")
            b.setCheckable(True)
            b.setChecked(k == 250)
            b.clicked.connect(lambda _=False, n=k: self.chart.show_last(n))
            self.range_group.addButton(b)
            rng.addWidget(b)
        rng.addStretch(1)
        self.to_calc = QPushButton("用這支去試算 →")
        self.to_calc.setProperty("cls", "ghost")
        self.to_calc.clicked.connect(lambda: self.info and self.ctx.go("calc", symbol=self.info["id"]))
        self.to_lab = QPushButton("用這支去回測 →")
        self.to_lab.setProperty("cls", "ghost")
        self.to_lab.clicked.connect(lambda: self.info and self.ctx.go("lab", symbol=self.info["id"]))
        self.to_paper = QPushButton("模擬買進 →")
        self.to_paper.setProperty("cls", "ghost")
        self.to_paper.clicked.connect(
            lambda: self.info and self.info["kind"] != "index" and self.ctx.go("paper", symbol=self.info["id"]))
        rng.addWidget(self.to_paper)
        rng.addWidget(self.to_calc)
        rng.addWidget(self.to_lab)
        chart_card.add(rng)
        self.chart = PriceChart()
        self.chart.setMinimumHeight(330)
        chart_card.add(self.chart, 1)
        lay.addWidget(chart_card, 3)

        # 分頁
        self.tabs = QTabWidget()
        self.tabs.setMinimumHeight(330)
        self.tab_health = QWidget()
        self.health_grid = QGridLayout(self.tab_health)
        self.health_grid.setContentsMargins(10, 10, 10, 10)
        self.health_grid.setSpacing(10)
        self.tabs.addTab(self.tab_health, "白話體檢")
        self.tabs.addTab(self._build_reach_tab(), "價位機率")
        self.tabs.addTab(self._build_analog_tab(), "相似歷史情境")
        self.tabs.addTab(self._build_fund_tab(), "基本面與籌碼")
        self.tabs.addTab(self._build_div_tab(), "配息與事件")
        lay.addWidget(self.tabs, 4)

    # ───── 分頁內容 ─────
    def _build_reach_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(W.label("買進後多久內：", "muted"))
        self.reach_group = QButtonGroup(self)
        for k, txt in reach.HORIZONS.items():
            b = QPushButton(txt)
            b.setProperty("cls", "chip")
            b.setCheckable(True)
            b.setChecked(k == 15)
            b.clicked.connect(lambda _=False: self._show_reach())
            self.reach_group.addButton(b, k)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(W.label("「機率」＝期間內價格曾經到過這個價的機率，不代表收盤還在那裡。", "muted", wrap=True))
        tables = QHBoxLayout()
        self.up_table = table(["漲到", "價位", "機率"], 205)
        self.down_table = table(["跌到", "價位", "機率"], 205)
        tables.addWidget(self.up_table, 1)
        tables.addWidget(self.down_table, 1)
        v.addLayout(tables)
        self.compare_btn = QPushButton("▶ 該掛多少賣？比較一下")
        self.compare_btn.setProperty("cls", "chip")
        self.compare_btn.setCheckable(True)
        self.compare_btn.toggled.connect(self._toggle_compare)
        v.addWidget(self.compare_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.compare_box = QWidget()
        cv = QVBoxLayout(self.compare_box)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.addWidget(W.label("買進後掛著這個價賣，到了就成交，沒到就在期滿時賣掉。「最後有賺」＝照這樣做，賣掉時是賺錢的比例；"
                             "「平均每次」＝賺的賠的全部平均，已扣手續費、證交稅與滑價。幾乎到不了的價位不列。", "muted", wrap=True))
        self.compare_table = table(["掛賣在", "最後有賺", "平均每次"], 205)
        cv.addWidget(self.compare_table)
        self.reach_hold = W.label("", wrap=True)
        cv.addWidget(self.reach_hold)
        self.compare_box.setVisible(False)
        v.addWidget(self.compare_box)
        self.reach_note = W.label("", "muted", wrap=True)
        v.addWidget(self.reach_note)
        v.addStretch(1)
        self.reach_data = {"ok": False}
        return w

    def _toggle_compare(self, on: bool):
        self.compare_btn.setText(("▼" if on else "▶") + " 該掛多少賣？比較一下")
        self.compare_box.setVisible(on)

    def _show_reach(self):
        d = self.reach_data
        self.up_table.setRowCount(0)
        self.down_table.setRowCount(0)
        self.compare_table.setRowCount(0)
        rows = {r["days"]: r for r in d.get("rows", [])}
        r = rows.get(self.reach_group.checkedId())
        if not r:
            self.reach_hold.setText("這檔資料不足，無法統計。")
            self.reach_note.setText("")
            return
        for t, items, sign in ((self.up_table, r["up"], 1), (self.down_table, r["down"], -1)):
            for x in items:
                i = t.rowCount()
                t.insertRow(i)
                t.setItem(i, 0, cell(f"{'+' if sign > 0 else '-'}{x['pct']:.0%}", change_color(sign), align_right=False))
                t.setItem(i, 1, cell(f"{x['price']:,.2f}"))
                t.setItem(i, 2, cell(x["chance"]))
        compare = [(f"+{x['pct']:.0%}", x["win"], x["mean"]) for x in r["up"] if not x["rare"]]
        compare.append(("不掛，抱到期", r["hold"]["win"], r["hold"]["mean"]))
        for i, (name, win, mean) in enumerate(compare):
            self.compare_table.insertRow(i)
            self.compare_table.setItem(i, 0, cell(name, align_right=False))
            self.compare_table.setItem(i, 1, cell(f"{win:.0%}"))
            self.compare_table.setItem(i, 2, cell(f"{mean:+.1%}", change_color(mean)))
        self.reach_hold.setText(r["verdict"])
        self.reach_note.setText(d["note"])

    def _build_analog_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(W.label("往後看：", "muted"))
        self.h_group = QButtonGroup(self)
        for k, txt in ((5, "1 週"), (20, "1 個月"), (60, "3 個月"), (120, "半年")):
            b = QPushButton(txt)
            b.setProperty("cls", "chip")
            b.setCheckable(True)
            b.setChecked(k == 20)
            b.clicked.connect(lambda _=False, n=k: self._run_analog(n))
            self.h_group.addButton(b)
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(W.TermButton("analog", "這是什麼？"))
        v.addLayout(row)
        tiles = QHBoxLayout()
        self.a_win = W.StatTile("相似情境之後上漲的比例", "win_rate", big=False)
        self.a_med = W.StatTile("報酬中位數", "percentile", big=False)
        self.a_rng = W.StatTile("常見範圍（P10 ~ P90）", "percentile", big=False)
        self.a_edge = W.StatTile("跟「隨便挑一天」比", "benchmark", big=False)
        for t in (self.a_win, self.a_med, self.a_rng, self.a_edge):
            tiles.addWidget(t)
        v.addLayout(tiles)
        body = QHBoxLayout()
        self.a_hist = HistChart(170)
        body.addWidget(self.a_hist, 3)
        self.a_text = W.ExplainLabel("")
        self.a_text.setMinimumWidth(300)
        body.addWidget(self.a_text, 2)
        v.addLayout(body, 1)
        return w

    def _build_fund_tab(self) -> QWidget:
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(12, 10, 12, 10)
        g.setSpacing(10)
        self.f_val = W.label("—", wrap=True)
        self.f_val.setTextFormat(Qt.TextFormat.RichText)
        self.f_val.linkActivated.connect(W._open_term_link)
        c1 = W.Card("估值（跟自己過去一年比）", term="per")
        c1.add(self.f_val)
        c1.outer.addStretch(1)
        g.addWidget(c1, 0, 0)
        self.f_margin = W.label("—", wrap=True)
        c2 = W.Card("融資融券", term="margin")
        c2.add(self.f_margin)
        c2.outer.addStretch(1)
        g.addWidget(c2, 1, 0)
        c3 = W.Card("三大法人買賣超（張）", term="institutional")
        self.f_inst_sum = W.label("", wrap=True)
        self.f_inst_sum.setTextFormat(Qt.TextFormat.RichText)
        c3.add(self.f_inst_sum)
        self.inst_table = table(["日期", "外資", "投信", "自營商", "合計"], 150)
        c3.add(self.inst_table, 1)
        g.addWidget(c3, 0, 1, 2, 1)
        c4 = W.Card("月營收（年增率 = 跟去年同月比）", term="revenue")
        self.rev_table = table(["月份", "營收（億）", "年增率", "月增率"], 150)
        c4.add(self.rev_table, 1)
        g.addWidget(c4, 0, 2, 2, 1)
        g.setColumnStretch(0, 3)
        g.setColumnStretch(1, 4)
        g.setColumnStretch(2, 4)
        self.f_note = W.label("", "muted", wrap=True)
        g.addWidget(self.f_note, 2, 0, 1, 3)
        return w

    def _build_div_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 10, 12, 10)
        v.addWidget(W.ExplainLabel(
            f"{W.term_link('ex_dividend', '除息')}當天股價會扣掉股利，這是左手換右手。下表金額已依之後的"
            f"分割 / 配股調整成「現在每一股」的金額，所以跟當年公告的數字可能不同。報酬計算一律用"
            f"{W.term_link('adjusted_price', '含息還原')}，不會把除息誤判成下跌。"))
        row = QHBoxLayout()
        self.div_table = table(["除息日", "每股現金股利（調整後）", "當時殖利率"], 180)
        row.addWidget(self.div_table, 3)
        self.evt_table = table(["日期", "股數調整", "原因"], 180)
        row.addWidget(self.evt_table, 2)
        v.addLayout(row, 1)
        return w

    # ───── 載入 ─────
    def on_symbols(self, symbols):
        self.search.set_symbols(symbols)

    def on_show(self, symbol: str | None = None, **kw):
        if symbol:
            self.search.setText(symbol)
            self.load(symbol)
        elif self.pd is None:
            sym = self.ctx.cfg.get("last_symbol") or "0050"
            self.search.setText(sym)
            self.load(sym)

    def load(self, text: str):
        text = (text or "").strip()
        if not text:
            return
        info = self.ctx.service.resolve(text)
        if info is None:
            self.ctx.status(f"找不到「{text}」，請輸入股票代號（例如 2330）或名稱", 8000)
            return
        self.info = info
        self.name.setText(f"{info['name']}")
        self.meta.setText(f"　{info['id']}｜{ {'twse': '上市', 'tpex': '上櫃', 'emerging': '興櫃', 'index': '指數'}.get(info['market'], info['market'])}｜{info['industry'] or ('ETF' if info['kind'] == 'etf' else '')}")
        self.price.setText("載入中…")
        self.chg.setText("")
        self.ctx.status(f"下載 {info['name']} 的歷史資料…（第一次會比較久）")
        run_async(self, self.ctx.service.get_prices, info["yahoo"], on_done=self._show, on_error=self._fail, key="px")
        if info["kind"] != "index":
            run_async(self, self.ctx.service.fundamentals, info["id"], on_done=self._show_fund,
                      on_error=lambda m: self.f_note.setText("基本面資料載入失敗：" + m.splitlines()[0]), key="fund")
        else:
            self._clear_fund("指數沒有基本面與籌碼資料。")

    def _fail(self, msg):
        self.price.setText("")
        self.sub.setText("資料載入失敗：" + msg.splitlines()[0])
        self.ctx.status("資料載入失敗：" + msg.splitlines()[0], 10000)

    def _show(self, pd):
        if pd is None or len(pd) < 30:
            self._fail("資料太少（可能是剛上市或代號有誤）")
            return
        self.pd = pd
        info = self.info
        self.ctx.cfg["last_symbol"] = info["id"] if info["kind"] != "index" else "大盤"
        snap = insights.snapshot(pd)
        intraday = is_trading_hours() and snap["date"] == now_tpe().date().isoformat()
        digits = 2
        self.price.setText(f"{snap['close']:,.{digits}f}")
        self.chg.setText(f"{snap['change']:+,.2f}（{snap['change_pct']:+.2%}）")
        col = change_color(snap["change"])
        self.price.setStyleSheet(f"color: {col};")
        self.chg.setStyleSheet(f"color: {col};")
        src = self.ctx.service.price_source(info["yahoo"])
        self.sub.setText(f"資料日期 {snap['date']}{'（盤中即時，尚未收盤）' if intraday else ''}｜"
                         f"共 {len(pd):,} 個交易日（{pd.dates[0]} 起）｜來源：{src}")
        self.t_pos.set(f"{snap['pos52']:.0%}", f"低 {snap['lo52']:,.2f}｜高 {snap['hi52']:,.2f}")
        self.t_r1m.set(W.fmt_pct(snap["r1m"]), "", color_by=snap["r1m"])
        self.t_r1y.set(W.fmt_pct(snap["r1y"]), "", color_by=snap["r1y"])
        if info["kind"] == "index":
            self.t_yield.set("—", "指數不配息")
        else:
            self.t_yield.set(W.fmt_pct(snap["yield_1y"], 2, sign=False), f"近一年配 {snap['div_1y']:.2f} 元")
        vol = ind.last_valid(ind.volatility(pd.close, 20))
        self.t_vol.set(W.fmt_pct(vol, 0, sign=False), f"一天約 ±{vol / np.sqrt(252):.1%}")
        c = pd.close
        mid, up, dn = ind.bollinger(c, 20, 2)
        self.chart.set_data(pd, [("MA20 月線", ind.sma(c, 20), "LINE0", True),
                                 ("MA60 季線", ind.sma(c, 60), "LINE1", True),
                                 ("MA240 年線", ind.sma(c, 240), "LINE2", True),
                                 ("布林上軌", up, "LINE3", False), ("布林下軌", dn, "LINE3", False)],
                            show_last=self._current_range())
        # 白話體檢
        W.clear_layout(self.health_grid)
        cards = insights.build(pd, info["kind"], intraday=intraday)
        for i, ins in enumerate(cards):
            self.health_grid.addWidget(W.InsightCard(ins), i // 3, i % 3)
        for col in range(3):
            self.health_grid.setColumnStretch(col, 1)
        # 價位機率
        self.reach_data = reach.lookup(reach.load_table(), pd.close) if info["kind"] != "index" else {"ok": False}
        self._show_reach()
        # 相似情境
        self._run_analog(self._current_h())
        # 配息
        self._fill_div(pd)
        self.ctx.status(f"{info['name']} 分析完成", 5000)

    def _current_range(self) -> int:
        b = self.range_group.checkedButton()
        mapping = {"3 個月": 60, "半年": 125, "1 年": 250, "3 年": 750, "5 年": 1250, "全部": 0}
        return mapping.get(b.text(), 250) if b else 250

    def _current_h(self) -> int:
        b = self.h_group.checkedButton()
        return {"1 週": 5, "1 個月": 20, "3 個月": 60, "半年": 120}.get(b.text(), 20) if b else 20

    def _run_analog(self, h: int):
        if self.pd is None:
            return
        res = analog.find_analogs(self.pd.close, self.pd.dates, horizon=h, high=self.pd.high)
        if not res.get("ok"):
            for t in (self.a_win, self.a_med, self.a_rng, self.a_edge):
                t.set("—")
            self.a_text.setText(res.get("reason", "無法比對"))
            self.a_hist.set_data([])
            return
        wr, bwr = res["win_rate"], res["base_win_rate"]
        self.a_win.set(f"{wr:.0%}", f"平常（任何一天）是 {bwr:.0%}", color_by=wr - bwr)
        self.a_med.set(W.fmt_pct(res["median"]), f"平常是 {W.fmt_pct(res['base_median'])}", color_by=res["median"])
        self.a_rng.set(f"{res['p10']:+.1%} ~ {res['p90']:+.1%}", "10 次裡大約 8 次落在這裡")
        edge = res["edge"]
        self.a_edge.set(W.fmt_pct(edge), "中位數差距", color_by=edge)
        span = {5: "1 週", 20: "1 個月", 60: "3 個月", 120: "半年"}.get(h, f"{h} 天")
        f = res["current_features"]
        verdict = analog.verdict(res)
        self.a_text.setText(
            f"現在的狀態：近 5 日 {f['r5']:+.1%}、近 20 日 {f['r20']:+.1%}、近 60 日 {f['r60']:+.1%}，"
            f"距季線 {f['ma60_gap']:+.1%}，距一年高點 {f['from_high']:+.1%}。<br><br>"
            f"找到 {len(res['returns'])} 個最像的歷史日子（彼此錯開，避免同一段行情重複算），它們之後 {span}："
            f"<b>{wr:.0%}</b> 上漲，中位數 <b>{res['median']:+.1%}</b>。<br>{verdict}<br><br>"
            f"柱狀 = 相似情境的結果分布；虛線外框 = 隨便挑一天的分布。樣本只有幾十個，請當參考。")
        self.a_hist.set_data(res["returns"], res["base_returns"],
                             marks=[(0.0, "TEXT_MUTED", ""), (res["median"], "ACCENT", "中位數")])

    def _fill_div(self, pd):
        self.div_table.setRowCount(0)
        divs = list(reversed(pd.dividends[-24:]))
        dates = pd.dates.astype(str)
        for d, amt in divs:
            i = int(np.searchsorted(dates, str(d)))
            px = pd.close[i - 1] if 0 < i <= len(pd.close) else float("nan")
            r = self.div_table.rowCount()
            self.div_table.insertRow(r)
            self.div_table.setItem(r, 0, cell(str(d), align_right=False))
            self.div_table.setItem(r, 1, cell(f"{amt:,.4f}"))
            self.div_table.setItem(r, 2, cell(f"{amt / px:.2%}" if px == px and px else "—"))
        self.evt_table.setRowCount(0)
        for e in reversed(pd.splits[-12:]):
            d, f = e[0], e[1]
            why = e[2] if len(e) > 2 else ""
            r = self.evt_table.rowCount()
            self.evt_table.insertRow(r)
            self.evt_table.setItem(r, 0, cell(str(d), align_right=False))
            self.evt_table.setItem(r, 1, cell(f"× {f:.4f}"))
            reason = {"event": "分割 / 配股（官方參考價）", "gap": "自動偵測的跳空（減資等）"}.get(why, why)
            self.evt_table.setItem(r, 2, cell(reason, align_right=False))
        if not pd.splits:
            self.evt_table.insertRow(0)
            self.evt_table.setItem(0, 0, cell("沒有股數調整事件", align_right=False))

    def _clear_fund(self, note: str):
        self.f_val.setText("—")
        self.f_margin.setText("—")
        self.f_inst_sum.setText("")
        self.inst_table.setRowCount(0)
        self.rev_table.setRowCount(0)
        self.f_note.setText(note)
        self.t_per.set("—", "")

    def _show_fund(self, data):
        val = fd.valuation(data.get("per", []))
        if val and val.get("per"):
            pct_txt = lambda p: "—" if p != p else f"{p:.0f}%"
            self.t_per.set(f"{val['per']:.1f} / {val['pbr']:.2f}", f"本益比一年百分位 {pct_txt(val['per_pct'])}")
            self.f_val.setText(
                f"{W.term_link('per', '本益比')} <b>{val['per']:.1f}</b> 倍（比近一年 {pct_txt(val['per_pct'])} 的日子貴）<br>"
                f"{W.term_link('pbr', '股價淨值比')} <b>{val['pbr']:.2f}</b>（近一年百分位 {pct_txt(val['pbr_pct'])}）<br>"
                f"{W.term_link('yield', '殖利率')} <b>{val['yield']:.2%}</b>（近一年百分位 {pct_txt(val['yield_pct'])}）<br>"
                f"<span style='color:{Colors.TEXT_MUTED}'>百分位越高 = 跟自己過去一年比越貴（殖利率則是越高越便宜）。資料日 {val['date']}</span>")
        else:
            self.t_per.set("—", "ETF 沒有本益比" if self.info and self.info["kind"] == "etf" else "")
            self.f_val.setText("沒有估值資料（ETF 或資料源未提供）。")
        mg = fd.margin(data.get("margin", []))
        if mg:
            self.f_margin.setText(
                f"融資餘額 {mg['margin']:,.0f} 張（{mg['since'][5:]} 以來 {mg['margin_chg']:+,.0f}）\n"
                f"融券餘額 {mg['short']:,.0f} 張（{mg['short_chg']:+,.0f}）\n"
                f"券資比 {mg['short_ratio']:.1%}　融資使用率 {mg['usage']:.1%}\n"
                "融資大增 = 散戶借錢買變多，過熱時要小心。")
        else:
            self.f_margin.setText("沒有融資融券資料。")
        inst = fd.institutional(data.get("inst", []))
        self.inst_table.setRowCount(0)
        for t in reversed(inst["table"]):
            r = self.inst_table.rowCount()
            self.inst_table.insertRow(r)
            self.inst_table.setItem(r, 0, cell(t["date"][5:], align_right=False))
            for j, g in enumerate(("外資", "投信", "自營商", "合計"), start=1):
                self.inst_table.setItem(r, j, cell(f"{t[g]:+,.0f}", change_color(t[g])))
        if inst["table"]:
            s, st = inst["sums"], inst["streak"]
            def streak_txt(v):
                return f"連 {abs(v)} 日{'買超' if v > 0 else '賣超'}" if v else "持平"
            self.f_inst_sum.setText(
                f"近 {len(inst['table'])} 日合計：外資 <span style='color:{change_color(s['外資'])}'>{s['外資']:+,.0f}</span>、"
                f"投信 <span style='color:{change_color(s['投信'])}'>{s['投信']:+,.0f}</span>、"
                f"自營商 <span style='color:{change_color(s['自營商'])}'>{s['自營商']:+,.0f}</span> 張<br>"
                f"外資 {streak_txt(st['外資'])}、投信 {streak_txt(st['投信'])}")
        rev = fd.revenue_table(data.get("revenue", []))
        self.rev_table.setRowCount(0)
        for t in reversed(rev):
            r = self.rev_table.rowCount()
            self.rev_table.insertRow(r)
            self.rev_table.setItem(r, 0, cell(t["ym"], align_right=False))
            self.rev_table.setItem(r, 1, cell(f"{t['revenue'] / 1e8:,.2f}"))
            self.rev_table.setItem(r, 2, cell(W.fmt_pct(t["yoy"]), change_color(t["yoy"])))
            self.rev_table.setItem(r, 3, cell(W.fmt_pct(t["mom"]), change_color(t["mom"])))
        errs = data.get("errors") or []
        self.f_note.setText(("部分資料抓取失敗：" + "；".join(e[:80] for e in errs)) if errs else
                            "資料來源：FinMind（整理自證交所、櫃買中心、公開資訊觀測站）。")
