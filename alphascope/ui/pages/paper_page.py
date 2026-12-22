"""模擬交易：用假錢下單練習，記下理由和心情，事後檢討。計算在 analysis/paper.py（跟網頁版同一套）。"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QInputDialog, QLineEdit,
                             QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from alphascope.analysis import paper
from alphascope.data.service import now_tpe
from alphascope.theme import change_color, register_theme_callback
from alphascope.ui import widgets as W
from alphascope.ui.charts import LineChart
from alphascope.ui.pages.stock_page import cell, table
from alphascope.ui.worker import run_async

DOC_KEY = "paper"
SIDE = {"buy": "買進", "sell": "賣出"}
STATUS = {"pending": "等待成交", "filled": "已成交", "rejected": "沒有成交", "cancelled": "已取消"}


class PaperPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.report = None
        self.state = self._load_state()
        self._busy = False
        self.setMinimumSize(940, 1500)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(10)
        lay.addWidget(W.PageHeader("模擬交易", "用假錢練習下單，寫下理由，事後回頭看自己哪裡做得好、哪裡衝動。"))
        lay.addWidget(W.ExplainLabel(
            "下單後不會馬上成交：早上 9 點前下的單用當天開盤價，之後下的用下一個交易日開盤價，"
            "所以你沒辦法看到價格才決定。手續費、證交稅和滑價照設定頁計算；賣出紀錄和理由不能事後改，只能補寫檢討。"))

        self.tiles = {"equity": W.StatTile("帳戶總值"), "cash": W.StatTile("可用現金"),
                      "gain": W.StatTile("總損益"), "index": W.StatTile("同期大盤", "benchmark")}
        lay.addLayout(W.grid(list(self.tiles.values()), 4))

        order = W.Card("下單")
        row = QHBoxLayout()
        self.search = W.SymbolSearch("股票代號或名稱")
        row.addWidget(self.search, 1)
        self.side = QComboBox()
        for key, text in SIDE.items():
            self.side.addItem(text, key)
        row.addWidget(self.side)
        self.shares = QSpinBox()
        self.shares.setRange(1, 10_000_000)
        self.shares.setValue(1000)
        self.shares.setSuffix(" 股")
        row.addWidget(self.shares)
        self.mood = QComboBox()
        self.mood.addItems(paper.MOODS)
        row.addWidget(self.mood)
        order.add(row)
        row2 = QHBoxLayout()
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("為什麼要做這筆交易？（必填，例如：跌到季線附近、我覺得營收會成長）")
        self.reason.returnPressed.connect(self.place)
        row2.addWidget(self.reason, 1)
        self.btn = QPushButton("送出委託")
        self.btn.setProperty("cls", "primary")
        self.btn.clicked.connect(self.place)
        row2.addWidget(self.btn)
        order.add(row2)
        self.msg = W.label("1 張 = 1000 股；可以只買幾股（零股）。", "muted", wrap=True)
        order.add(self.msg)
        lay.addWidget(order)

        hold = W.Card("模擬持股")
        self.pos_table = table(["代號", "名稱", "股數", "均價", "現價", "市值", "損益", "比大盤"], 180, fit=True)
        hold.add(self.pos_table)
        bar = QHBoxLayout()
        bar.addStretch(1)
        sell = QPushButton("賣出選取的股票")
        sell.clicked.connect(self.prefill_sell)
        bar.addWidget(sell)
        hold.add(bar)
        lay.addWidget(hold)

        chart = W.Card("帳戶走勢（虛線 = 同一天把全部資金買大盤）", "benchmark")
        self.chart = LineChart(height=220)
        chart.add(self.chart)
        lay.addWidget(chart)

        journal = W.Card("交易日記", "sample_size")
        self.stats = W.label("", "secondary", wrap=True)
        journal.add(self.stats)
        self.log_table = table(["下單時間", "股票", "買賣", "股數", "狀態 / 成交", "心情", "理由", "結果", "檢討"],
                               300, fit=True)
        journal.add(self.log_table)
        bar = QHBoxLayout()
        bar.addStretch(1)
        for text, slot in (("取消選取的掛單", self.cancel_order), ("寫檢討", self.write_review)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bar.addWidget(b)
        journal.add(bar)
        lay.addWidget(journal)

        data = W.Card("帳戶")
        row = QHBoxLayout()
        row.addWidget(W.label("重新開始時的起始資金", "secondary"))
        self.cash0 = QDoubleSpinBox()
        self.cash0.setRange(10_000, 100_000_000)
        self.cash0.setDecimals(0)
        self.cash0.setGroupSeparatorShown(True)
        self.cash0.setSingleStep(100_000)
        self.cash0.setValue(self.state["cash0"])
        self.cash0.setSuffix(" 元")
        row.addWidget(self.cash0)
        row.addStretch(1)
        for text, slot in (("匯出備份", self.export_file), ("匯入備份", self.import_file), ("重新開始", self.reset)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        data.add(row)
        data.add(W.label("備份檔跟網頁版通用：在這裡匯出，可以到手機網頁匯入接著玩（兩邊不會自動同步）。", "muted", wrap=True))
        lay.addWidget(data)
        lay.addStretch(1)
        register_theme_callback(self, lambda: self.report and self._show(self.report))

    def _load_state(self) -> dict:
        text = self.ctx.userdata.doc(DOC_KEY)
        if text:
            try:
                return paper.load(text)
            except ValueError:
                self.ctx.userdata.set_doc(DOC_KEY + ":broken", text)      # 壞掉的內容留底，不覆蓋掉
        return paper.new_account(now=now_tpe().isoformat())

    # ───── 對外 ─────
    def on_symbols(self, symbols):
        self.search.set_symbols(symbols)

    def on_show(self, symbol: str = "", **kw):
        if symbol:
            self.search.setText(symbol)
            self.side.setCurrentIndex(0)
            self.reason.setFocus()
        self.run()

    # ───── 動作 ─────
    def place(self):
        info = self.ctx.service.resolve(W.SymbolSearch._code(self.search.text()))
        if not info or info["kind"] == "index":
            self.msg.setText("找不到這檔股票（指數不能買，請改用 ETF，例如 0050）。")
            return
        side, shares = self.side.currentData(), self.shares.value()
        reason, mood = self.reason.text(), self.mood.currentText()

        def action(state, prices, costs):
            pd = prices.get(info["id"])
            if pd is None or pd.empty:
                raise ValueError("抓不到這檔股票的價格，稍後再試。")
            o = paper.place(state, symbol=info["id"], name=info["name"], kind=info["kind"], side=side, shares=shares,
                            ref_price=float(pd.close[-1]), reason=reason, mood=mood,
                            now=now_tpe().isoformat(), costs=costs, prices=prices)
            return (f"已送出：{SIDE[side]} {info['name']} {shares:,} 股。"
                    f"{paper.eligible_date(o['placed'])} 起第一個交易日的開盤價成交。")

        self.run(action, extra=info["id"], on_ok=lambda: self.reason.clear())

    def prefill_sell(self):
        rows = {i.row() for i in self.pos_table.selectedIndexes()}
        if not rows or not self.report:
            self.msg.setText("先在持股表格點選要賣的股票。")
            return
        p = self.report["positions"][min(rows)]
        self.search.setText(p["symbol"])
        self.side.setCurrentIndex(1)
        self.shares.setValue(max(1, int(p["shares"])))
        self.reason.setFocus()

    def _selected_order(self) -> dict | None:
        rows = {i.row() for i in self.log_table.selectedIndexes()}
        if not rows or not self.report:
            self.msg.setText("先在交易日記點選一筆。")
            return None
        return self.report["history"][min(rows)]

    def cancel_order(self):
        o = self._selected_order()
        if o:
            self.run(lambda state, prices, costs: paper.cancel(state, o["id"]) or "已取消掛單。")

    def write_review(self):
        o = self._selected_order()
        if not o:
            return
        text, ok = QInputDialog.getMultiLineText(
            self, "寫檢討", f"{o['symbol']} {o['name']}｜{SIDE[o['side']]} {o['shares']:,} 股\n"
                            f"當時的理由：{o['reason']}\n\n現在回頭看：", o["review"])
        if ok:
            self.run(lambda state, prices, costs: paper.set_review(state, o["id"], text) or "檢討已存。")

    def reset(self):
        cash = self.cash0.value()
        ok = QMessageBox.question(self, "重新開始", f"清掉目前所有模擬交易和日記，用 {cash:,.0f} 元重新開始？\n"
                                                    "清掉之後無法復原（可以先匯出備份）。")
        if ok != QMessageBox.StandardButton.Yes:
            return
        self.state = paper.new_account(cash, now_tpe().isoformat())
        self.ctx.userdata.set_doc(DOC_KEY, paper.dump(self.state))
        self.msg.setText("已重新開始。")
        self.run()

    def export_file(self):
        path, _ = QFileDialog.getSaveFileName(self, "匯出模擬交易", f"alphascope-paper-{now_tpe():%Y%m%d}.json",
                                              "JSON (*.json)")
        if path:
            Path(path).write_text(paper.dump(self.state), encoding="utf-8")
            self.msg.setText(f"已匯出到 {path}")

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "匯入模擬交易", "", "JSON (*.json)")
        if not path:
            return
        try:
            state = paper.load(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as e:
            self.msg.setText(f"匯入失敗：{e}")
            return
        if self.state["orders"] and QMessageBox.question(
                self, "匯入", "匯入會取代目前的模擬帳戶和日記，繼續嗎？") != QMessageBox.StandardButton.Yes:
            return
        self.state = state
        self.ctx.userdata.set_doc(DOC_KEY, paper.dump(state))
        self.msg.setText("已匯入。")
        self.run()

    # ───── 計算 ─────
    def run(self, action=None, extra: str = "", on_ok=None):
        """背景抓價格 → 成交掛單 → 執行動作 → 存檔 → 重畫。一次只跑一個，避免互相覆蓋。"""
        if self._busy:
            self.msg.setText("上一個動作還在處理，稍等一下。")
            return
        self._busy = True
        self.btn.setEnabled(False)
        state = paper.load(paper.dump(self.state))           # 副本：失敗就丟掉

        def work():
            svc = self.ctx.service
            costs = self.ctx.costs()
            prices, failed = {}, []
            for sym in set(paper.symbols(state)) | ({extra} if extra else set()):
                info = svc.resolve(sym)
                try:
                    prices[sym] = svc.get_prices(info["yahoo"])
                except Exception:
                    failed.append(sym)
            try:
                bench = svc.get_prices("^TWII")
            except Exception:
                bench = None
            paper.settle(state, prices, costs)
            note = action(state, prices, costs) if action else ""
            paper.settle(state, prices, costs)
            return state, paper.report(state, prices, bench), note, failed

        run_async(self, work, on_done=lambda res: self._done(res, on_ok), on_error=self._fail, key="paper")

    def _done(self, res, on_ok):
        self._busy = False
        self.btn.setEnabled(True)
        self.state, report, note, failed = res
        self.ctx.userdata.set_doc(DOC_KEY, paper.dump(self.state))
        if failed:
            note = (note or "") + f"　抓不到股價：{'、'.join(failed)}（先用成本價估算）"
        if note:
            self.msg.setText(note)
        if on_ok:
            on_ok()
        self._show(report)

    def _fail(self, msg):
        self._busy = False
        self.btn.setEnabled(True)
        last = msg.strip().splitlines()
        text = next((ln.split("Error: ", 1)[1] for ln in reversed(last) if "ValueError: " in ln), last[0])
        self.msg.setText(text)

    # ───── 顯示 ─────
    def _show(self, r: dict):
        self.report = r

        def pct(v):
            return cell("—" if v is None else f"{v:+.1%}", None if v is None else change_color(v))

        self.tiles["equity"].set(W.fmt_money(r["equity"]), f"起始 {W.fmt_money(r['cash0'])}")
        self.tiles["cash"].set(W.fmt_money(r["cash"]))
        self.tiles["gain"].set(W.fmt_money(r["gain"]), f"{r['return']:+.2%}", color_by=r["gain"])
        idx = r["index_return"]
        self.tiles["index"].set("—" if idx is None else f"{idx:+.2%}",
                                f"{r['since']} 起" if r["since"] else "成交第一筆後開始比", color_by=idx)

        self.pos_table.setRowCount(0)
        for p in r["positions"]:
            i = self.pos_table.rowCount()
            self.pos_table.insertRow(i)
            values = [cell(p["symbol"], align_right=False), cell(p["name"], align_right=False),
                      cell(f"{p['shares']:,.0f}"), cell(f"{p['avg_cost']:,.2f}"), cell(f"{p['price']:,.2f}"),
                      cell(f"{p['value']:,.0f}"),
                      cell(f"{p['gain']:+,.0f}（{p['gain_pct']:+.1%}）", change_color(p["gain"])), pct(p["excess"])]
            for c, item in enumerate(values):
                self.pos_table.setItem(i, c, item)

        curve = r["curve"]
        if len(curve["dates"]) > 1:
            series = [{"name": "帳戶", "y": curve["equity"], "color": "ACCENT"}]
            if curve["index"]:
                series.append({"name": "大盤", "y": curve["index"], "color": "TEXT_SECONDARY", "dash": True,
                               "glow": False, "width": 1.6})
            self.chart.set_series(series, dates=curve["dates"])
        else:
            self.chart.clear()

        s = r["stats"]
        if s["closed"]:
            text = (f"已賣出 {s['closed']} 筆，賺錢 {s['wins']} 筆，平均報酬 {s['avg_return']:+.1%}"
                    + (f"，平均比同期大盤 {s['avg_excess']:+.1%}" if s["avg_excess"] is not None else "")
                    + f"。手續費＋稅共 {s['fees']:,.0f} 元。")
            if r["by_mood"]:
                text += "\n按下單時的心情：" + "；".join(
                    f"{m['mood']} {m['n']} 筆（賺 {m['wins']}，平均 {m['avg_return']:+.1%}）" for m in r["by_mood"])
            if s["closed"] < 20:
                text += "\n不到 20 筆之前，這些數字多半是運氣，先別下結論。"
        else:
            text = "還沒有賣出紀錄。賣出之後，這裡會統計勝率，並按下單時的心情分類。"
        self.stats.setText(text)

        self.log_table.setRowCount(0)
        for o in r["history"]:
            i = self.log_table.rowCount()
            self.log_table.insertRow(i)
            status = (f"{o['fill']['date'][5:]} @ {o['fill']['price']:,.2f}" if o["status"] == "filled"
                      else o["note"] or STATUS[o["status"]])
            res = o["result"]
            values = [cell(o["placed"].replace("T", " ")[5:], align_right=False),
                      cell(f"{o['symbol']} {o['name']}", align_right=False), cell(SIDE[o["side"]], align_right=False),
                      cell(f"{o['shares']:,}"), cell(status, align_right=False), cell(o["mood"], align_right=False),
                      cell(o["reason"], align_right=False),
                      cell(f"{res['ret']:+.1%}", change_color(res["gain"])) if res else cell("—"),
                      cell(o["review"].replace("\n", " "), align_right=False)]
            for c, item in enumerate(values):
                item.setToolTip(o["reason"] if c == 6 else o["review"] if c == 8 else "")
                self.log_table.setItem(i, c, item)
