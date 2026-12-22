"""市場總覽：盤前氣氛、台指期日夜盤、外資期貨部位、大盤多空、國際行情。"""
from __future__ import annotations

import datetime as dt

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget, QFrame

from alphascope.analysis import indicators as ind
from alphascope.analysis import market as mk
from alphascope.data.service import GLOBAL_SYMBOLS, is_trading_hours, now_tpe
from alphascope.theme import Colors, change_color, register_theme_callback
from alphascope.ui import widgets as W
from alphascope.ui.charts import PriceChart, Sparkline
from alphascope.ui.worker import run_async


class QuoteTile(QFrame):
    def __init__(self, q: mk.Quote):
        super().__init__()
        self.setObjectName("card")
        self.q = q
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 8)
        lay.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(4)
        top.addWidget(W.label(q.name, "secondary", bold=True))
        top.addWidget(W.HelpButton(q.term))
        top.addStretch(1)
        self.date = W.label(q.date[5:].replace("-", "/") if q.date else "", "muted")
        top.addWidget(self.date)
        lay.addLayout(top)
        row = QHBoxLayout()
        digits = 3 if q.sym == "TWD=X" else 2
        self.last = W.label(W.fmt_num(q.last, digits), bold=True, size=14, mono=True)
        row.addWidget(self.last)
        row.addStretch(1)
        self.chg = W.label(f"{W.fmt_num(q.chg, digits)}\n{W.fmt_pct(q.chg_pct, 2)}", bold=True, mono=True)
        self.chg.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.chg)
        lay.addLayout(row)
        self.spark = Sparkline(40)
        self.spark.set_data(q.spark)
        lay.addWidget(self.spark)
        register_theme_callback(self, self._recolor)
        self._recolor()

    def _recolor(self):
        # 美元兌台幣：數字變大 = 台幣貶值，對台股偏不利，所以顏色反過來（漲用綠）
        v = -self.q.chg if self.q.sym == "TWD=X" else self.q.chg
        if self.q.sym == "^VIX":
            v = -self.q.chg               # VIX 上升 = 市場更緊張
        self.chg.setStyleSheet(f"color: {change_color(v)};")


class MarketPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._loaded_at = None
        self.setMinimumSize(940, 600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(12)

        head = QHBoxLayout()
        self.header = W.PageHeader("市場總覽", "國際行情、台指期夜盤與大盤狀態，幫你在開盤前抓到今天的氣氛。")
        head.addWidget(self.header, 1)
        self.refresh_btn = QPushButton("重新整理")
        self.refresh_btn.setProperty("cls", "primary")
        self.refresh_btn.clicked.connect(lambda: self.reload(force=True))
        head.addWidget(self.refresh_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)

        self.intro = W.ExplainLabel(
            "這一頁像「出門前看天氣」：台股收盤後美股才開盤，所以早上開盤前最重要的線索是"
            f"昨晚的{W.term_link('sox', '費城半導體')}、{W.term_link('adr', '台積電 ADR')}和"
            f"{W.term_link('night_session', '台指期夜盤')}。這些只能告訴你「開盤時的氣氛」，不能預測收盤。")
        lay.addWidget(self.intro)

        # 盤前氣氛
        self.verdict = W.Card("今日盤前氣氛", accent=True)
        vrow = QHBoxLayout()
        self.mood = W.label("載入中…", bold=True, size=18)
        vrow.addWidget(self.mood)
        vrow.addStretch(1)
        self.session = W.label("", "muted")
        vrow.addWidget(self.session)
        self.verdict.add(vrow)
        self.notes = W.label("", "secondary", wrap=True)
        self.verdict.add(self.notes)
        self.verdict_explain = W.ExplainLabel(
            "計算方式：費半、台積電 ADR、那斯達克、S&P 500 與台指期夜盤的漲跌加權加總。"
            "分數越高代表國際盤越偏多；它只描述「開盤可能的方向」，盤中走勢常常會反轉。")
        self.verdict.add(self.verdict_explain)
        lay.addWidget(self.verdict)

        # 三張卡：期貨 / 外資 / 大盤狀態
        row = QHBoxLayout()
        row.setSpacing(12)
        self.fut_card = W.Card("台指期", term="futures")
        self.fut_day = W.label("—", mono=True, wrap=True)
        self.fut_night = W.label("—", mono=True, wrap=True)
        self.fut_card.add(self.fut_day)
        self.fut_card.add(self.fut_night)
        self.fut_explain = W.ExplainLabel(
            f"{W.term_link('night_session', '夜盤')}在昨晚美股交易時段進行，它的漲跌已經反映了美股，"
            "是今天開盤最直接的參考。")
        self.fut_card.add(self.fut_explain)
        self.fut_card.outer.addStretch(1)
        row.addWidget(self.fut_card, 1)

        self.oi_card = W.Card("外資台指期淨部位", term="foreign_oi")
        self.oi_val = W.label("—", bold=True, size=15, mono=True)
        self.oi_card.add(self.oi_val)
        self.oi_chg = W.label("", mono=True)
        self.oi_card.add(self.oi_chg)
        self.oi_spark = Sparkline(40)
        self.oi_card.add(self.oi_spark)
        self.oi_explain = W.ExplainLabel(
            "負數 = 淨空單。外資手上有大量台股現貨，空單常常是「買保險（避險）」，不一定是看空。"
            "比較值得注意的是「突然大增或大減」。")
        self.oi_card.add(self.oi_explain)
        self.oi_card.outer.addStretch(1)
        row.addWidget(self.oi_card, 1)

        self.reg_card = W.Card("大盤長期狀態", term="bull_bear")
        self.reg_label = W.label("—", bold=True, size=15)
        self.reg_card.add(self.reg_label)
        self.reg_desc = W.label("", "secondary", wrap=True)
        self.reg_card.add(self.reg_desc)
        self.reg_nums = W.label("", "muted", wrap=True, mono=True)
        self.reg_card.add(self.reg_nums)
        self.reg_card.outer.addStretch(1)
        row.addWidget(self.reg_card, 1)
        lay.addLayout(row)

        # 國際行情
        lay.addWidget(W.label("國際行情（點「?」看每個指標代表什麼）", "section"))
        self.tiles_grid = QGridLayout()
        self.tiles_grid.setSpacing(10)
        lay.addLayout(self.tiles_grid)

        # 加權指數圖
        self.chart_card = W.Card("台灣加權指數（近一年，含 200 日均線）", term="taiex")
        self.chart = PriceChart(show_volume=False)
        self.chart.setMinimumHeight(300)
        self.chart_card.add(self.chart, 1)
        lay.addWidget(self.chart_card, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(15 * 60 * 1000)        # 盤中每 15 分鐘自動更新
        self._timer.timeout.connect(lambda: self.reload() if is_trading_hours() else None)
        self._timer.start()

    def on_show(self, **kw):
        if self._loaded_at is None:
            self.reload()

    # ───── 資料 ─────
    def _fetch(self):
        svc = self.ctx.service
        prices, errors = {}, []
        for sym, *_ in GLOBAL_SYMBOLS:
            try:
                prices[sym] = svc.get_prices(sym)
            except Exception as e:
                errors.append(f"{sym}: {e}")
        fut = svc.futures_overview()
        errors += fut.get("errors", [])
        return prices, fut, errors

    def reload(self, force: bool = False):
        self.refresh_btn.setEnabled(False)
        self.ctx.status("更新市場資料中…（國際行情、台指期、外資部位）")
        if force:
            for sym, *_ in GLOBAL_SYMBOLS:
                self.ctx.service.store.set_meta(f"px_fetched:{sym}", "0")
        run_async(self, self._fetch, on_done=self._show, on_error=self._fail)

    def _fail(self, msg):
        self.refresh_btn.setEnabled(True)
        self.mood.setText("資料載入失敗")
        self.notes.setText(msg.splitlines()[0])
        self.ctx.status("市場資料更新失敗：" + msg.splitlines()[0], 10000)

    def _show(self, res):
        prices, fut_raw, errors = res
        self.refresh_btn.setEnabled(True)
        self._loaded_at = now_tpe()
        quotes = {}
        for sym, name, group, term in GLOBAL_SYMBOLS:
            quotes[sym] = mk.quote_from_prices(sym, name, group, term, prices.get(sym))
        fut = mk.futures_summary(fut_raw.get("tx", []), fut_raw.get("tx_inst", []))
        v = mk.premarket_verdict(quotes, fut)
        self.mood.setText(v["mood"])
        self.mood.setStyleSheet(f"color: {change_color(v['score'])};")
        self.notes.setText("依據：" + "、".join(v["notes"]) if v["notes"] else "國際資料不足")
        now = now_tpe()
        sess = "盤中" if is_trading_hours(now) else ("盤前" if now.hour < 9 else "盤後")
        self.session.setText(f"{sess}｜更新於 {now:%m/%d %H:%M}")

        if fut.get("ok"):
            dc = fut["day_chg"]
            self.fut_day.setText(f"日盤 {fut['day_date'][5:].replace('-', '/')}　收 {fut['day_close']:,.0f}　"
                                 f"<span style='color:{change_color(dc)}'>{dc:+,.0f} 點</span>")
            self.fut_day.setTextFormat(Qt.TextFormat.RichText)
            if "night_close" in fut:
                nc = fut["night_chg"]
                tag = "（最新，已反映昨晚美股）" if fut.get("night_is_latest") else ""
                self.fut_night.setText(f"夜盤 {fut['night_date'][5:].replace('-', '/')}　收 {fut['night_close']:,.0f}　"
                                       f"<span style='color:{change_color(nc)}'>{nc:+,.0f} 點 ({fut['night_chg_pct']:+.2%})</span>{tag}")
                self.fut_night.setTextFormat(Qt.TextFormat.RichText)
        else:
            self.fut_day.setText("台指期資料暫時抓不到")
        if "foreign_oi" in fut:
            oi, ch = fut["foreign_oi"], fut["foreign_oi_chg"]
            self.oi_val.setText(f"{oi:+,} 口")
            self.oi_val.setStyleSheet(f"color: {change_color(oi)};")
            self.oi_chg.setText(f"{fut['foreign_oi_date'][5:].replace('-', '/')}　較前一日 "
                                f"<span style='color:{change_color(ch)}'>{ch:+,} 口</span>")
            self.oi_chg.setTextFormat(Qt.TextFormat.RichText)
            self.oi_spark.set_data([x[1] for x in fut["foreign_oi_series"]])
        reg = mk.regime(prices.get("^TWII"))
        if reg.get("ok"):
            self.reg_label.setText(reg["label"])
            self.reg_label.setStyleSheet(f"color: {change_color({'up': 1, 'down': -1}.get(reg['tone'], 0))};")
            self.reg_desc.setText(reg["desc"])
            self.reg_nums.setText(f"加權 {reg['close']:,.0f}｜200 日均線 {reg['ma200']:,.0f}\n"
                                  f"距一年高點 {reg['from_high']:+.1%}｜波動百分位 {reg['vol_pct']:.0f}")
        # 國際行情磚
        W.clear_layout(self.tiles_grid)
        order = [s for s, *_ in GLOBAL_SYMBOLS if s != "^TWII"]
        for i, sym in enumerate(order):
            self.tiles_grid.addWidget(QuoteTile(quotes[sym]), i // 3, i % 3)
        for c in range(3):
            self.tiles_grid.setColumnStretch(c, 1)
        tw = prices.get("^TWII")
        if tw is not None and len(tw) > 260:
            self.chart.set_data(tw, [("MA200", ind.sma(tw.close, 200), "AMBER", True),
                                     ("MA60", ind.sma(tw.close, 60), "LINE2", False)], show_last=250)
        msg = f"市場資料已更新（{now:%H:%M}）"
        if errors:
            msg += f"；{len(errors)} 項抓取失敗，已用本機舊資料：{errors[0][:60]}"
        self.ctx.status(msg, 12000)
