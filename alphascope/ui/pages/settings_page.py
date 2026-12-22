"""設定：外觀（主題、介面大小、小白模式）、交易成本、資料來源、資料夾。"""
from __future__ import annotations

import os
import subprocess
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QButtonGroup, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLineEdit, QPushButton,
                             QRadioButton, QVBoxLayout, QWidget, QMessageBox)

import settings as app_settings
from alphascope.theme import theme_manager
from alphascope.ui import widgets as W


class SettingsPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._syncing = False
        self.setMinimumSize(940, 600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(12)
        lay.addWidget(W.PageHeader("設定", "外觀、交易成本與資料來源。修改後立即儲存。"))
        row = QHBoxLayout()
        row.setSpacing(14)
        col1, col2 = QVBoxLayout(), QVBoxLayout()
        col1.setSpacing(12)
        col2.setSpacing(12)
        row.addLayout(col1, 1)
        row.addLayout(col2, 1)
        lay.addLayout(row)

        # 外觀
        look = W.Card("外觀")
        f = QFormLayout()
        f.setSpacing(10)
        self.theme_group = QButtonGroup(self)
        tr = QHBoxLayout()
        for key, txt in (("dark", "暗色"), ("light", "亮色")):
            rb = QRadioButton(txt)
            rb.setProperty("key", key)
            self.theme_group.addButton(rb)
            tr.addWidget(rb)
        tr.addStretch(1)
        self.theme_group.buttonClicked.connect(self._theme_clicked)
        f.addRow("主題", tr)
        self.scale_group = QButtonGroup(self)
        sr = QHBoxLayout()
        for s in app_settings.UI_SCALES:
            rb = QRadioButton(f"{int(s * 100)}%")
            rb.setProperty("scale", s)
            self.scale_group.addButton(rb)
            sr.addWidget(rb)
        sr.addStretch(1)
        self.scale_group.buttonClicked.connect(self._scale_clicked)
        f.addRow("介面大小", sr)
        self.scale_note = W.label("字體、按鈕、圖表一起等比放大，不會擠壓變形。重新啟動程式後生效。", "muted", wrap=True)
        f.addRow("", self.scale_note)
        self.novice_group = QButtonGroup(self)
        nr = QHBoxLayout()
        for on, txt in ((True, "小白模式（顯示白話說明）"), (False, "進階模式（只看數字）")):
            rb = QRadioButton(txt)
            rb.setProperty("on", on)
            self.novice_group.addButton(rb)
            nr.addWidget(rb)
        nr.addStretch(1)
        self.novice_group.buttonClicked.connect(self._novice_clicked)
        f.addRow("說明", nr)
        look.add(f)
        col1.addWidget(look)

        # 成本
        cost = W.Card("交易成本（回測與試算用）", term="fee")
        f2 = QFormLayout()
        f2.setSpacing(10)
        self.discount = QDoubleSpinBox()
        self.discount.setRange(0.1, 10)
        self.discount.setDecimals(2)
        self.discount.setSingleStep(0.1)
        self.discount.setSuffix(" 折")
        self.discount.valueChanged.connect(lambda v: self._set("fee_discount", round(v / 10, 4)))
        f2.addRow("手續費折扣", self.discount)
        self.min_fee = QDoubleSpinBox()
        self.min_fee.setRange(0, 100)
        self.min_fee.setDecimals(0)
        self.min_fee.setSuffix(" 元")
        self.min_fee.valueChanged.connect(lambda v: self._set("min_fee", v))
        f2.addRow("整股最低手續費", self.min_fee)
        self.odd_min = QDoubleSpinBox()
        self.odd_min.setRange(0, 100)
        self.odd_min.setDecimals(0)
        self.odd_min.setSuffix(" 元")
        self.odd_min.valueChanged.connect(lambda v: self._set("odd_min_fee", v))
        f2.addRow("零股最低手續費", self.odd_min)
        self.slip = QDoubleSpinBox()
        self.slip.setRange(0, 1)
        self.slip.setDecimals(2)
        self.slip.setSingleStep(0.01)
        self.slip.setSuffix(" %")
        self.slip.valueChanged.connect(lambda v: self._set("slippage", round(v / 100, 6)))
        f2.addRow("滑價", self.slip)
        cost.add(f2)
        cost.add(W.ExplainLabel(
            f"{W.term_link('fee', '手續費')}牌價 0.1425%，多數網路券商有折扣（例如 2.8 折就填 2.8；沒折扣填 10）。"
            f"{W.term_link('slippage', '滑價')}是「想買 100 元，實際成交 100.05 元」的那一點差距，用來讓回測保守一點。"
            "證交稅固定：股票 0.3%、ETF 0.1%（賣出時收）。"))
        col1.addWidget(cost)
        col1.addStretch(1)

        # 資料
        data = W.Card("資料來源")
        f3 = QFormLayout()
        f3.setSpacing(10)
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("選填：FinMind API token")
        self.token.editingFinished.connect(lambda: self._set("finmind_token", self.token.text().strip()))
        f3.addRow("FinMind token", self.token)
        data.add(f3)
        data.add(W.label(
            "台股日 K、除權息、基本面、法人、期貨：FinMind（整理自證交所、櫃買中心）。\n"
            "國際指數、盤中即時價：Yahoo Finance。\n"
            "不填 token 也能用；查很多檔時若出現「額度用完」，到 finmindtrade.com 免費註冊取得 token 貼上即可提高額度。",
            "muted", wrap=True))
        col2.addWidget(data)

        folder = W.Card("資料夾")
        from app_paths import data_dir, user_data_dir
        self.dir_label = W.label(f"設定檔：{user_data_dir()}\n資料庫：{data_dir() / 'alphascope.db'}",
                                 "secondary", wrap=True, sel=True)
        folder.add(self.dir_label)
        folder.add(W.label("資料庫可以放心刪除（關閉程式後），下次會重新下載。發生錯誤時，詳細內容會寫在設定檔資料夾的 error.log。",
                           "muted", wrap=True))
        br = QHBoxLayout()
        open_btn = QPushButton("開啟資料夾")
        open_btn.setProperty("cls", "ghost")
        open_btn.clicked.connect(lambda: self._open_dir(user_data_dir()))
        clear_btn = QPushButton("清除快取")
        clear_btn.setProperty("cls", "ghost")
        clear_btn.setToolTip("清除基本面 / 期貨等暫存資料（股價不刪），下次重新抓")
        clear_btn.clicked.connect(self._clear_cache)
        br.addWidget(open_btn)
        br.addWidget(clear_btn)
        br.addStretch(1)
        folder.add(br)
        col2.addWidget(folder)

        about = W.Card("關於")
        from version import APP_TITLE, APP_VERSION
        about.add(W.label(f"{APP_TITLE} v{APP_VERSION}", bold=True))
        about.add(W.label("所有分析都是用歷史資料算出的參考值，不保證未來結果；投資決定與盈虧由自己負責。", "muted", wrap=True))
        about.add(W.label("使用的開源元件：PyQt6（GPL v3）、pyqtgraph（MIT）、NumPy（BSD）。", "muted", wrap=True))
        col2.addWidget(about)
        col2.addStretch(1)
        lay.addStretch(1)
        self.sync_from_cfg()

    def sync_from_cfg(self):
        cfg = self.ctx.cfg
        self._syncing = True
        try:
            for b in self.theme_group.buttons():
                b.setChecked(b.property("key") == ("dark" if theme_manager.is_dark else "light"))
            cur = app_settings.ui_scale(cfg)
            for b in self.scale_group.buttons():
                b.setChecked(abs(float(b.property("scale")) - cur) < 1e-6)
            for b in self.novice_group.buttons():
                b.setChecked(bool(b.property("on")) == bool(cfg.get("novice", True)))
            self.discount.setValue(float(cfg.get("fee_discount", 1.0)) * 10)
            self.min_fee.setValue(float(cfg.get("min_fee", 20)))
            self.odd_min.setValue(float(cfg.get("odd_min_fee", 1)))
            self.slip.setValue(float(cfg.get("slippage", 0.0005)) * 100)
            self.token.setText(str(cfg.get("finmind_token", "")))
        finally:
            self._syncing = False

    def _set(self, key, value):
        if self._syncing:
            return
        self.ctx.cfg[key] = value
        self.ctx.save()

    def _theme_clicked(self, b):
        want = b.property("key")
        if (want == "dark") != theme_manager.is_dark:
            self.ctx.win.toggle_theme()

    def _novice_clicked(self, b):
        if bool(b.property("on")) != bool(self.ctx.cfg.get("novice", True)):
            self.ctx.win.toggle_novice()

    def _scale_clicked(self, b):
        s = float(b.property("scale"))
        if abs(app_settings.ui_scale(self.ctx.cfg) - s) < 1e-6:
            return
        self._set("ui_scale", s)
        r = QMessageBox.question(self, "介面大小", f"介面大小改為 {int(s * 100)}%，需要重新啟動程式才會生效。\n要現在重新啟動嗎？")
        if r == QMessageBox.StandardButton.Yes:
            self._restart()

    def _restart(self):
        from PyQt6.QtWidgets import QApplication
        self.ctx.win.close()
        args = [sys.executable] + ([] if getattr(sys, "frozen", False) else [os.path.abspath(sys.argv[0])]) + sys.argv[1:]
        env = dict(os.environ)
        env.pop("QT_SCALE_FACTOR", None)               # 新的倍率由新程序自己從設定讀
        for k in list(env):
            if k.startswith("_PYI") or k == "_MEIPASS2":  # 讓 onefile exe 重新解壓，不沿用舊程序的暫存資料夾
                env.pop(k, None)
        subprocess.Popen(args, env=env, close_fds=True)
        QApplication.quit()

    def _open_dir(self, path):
        if sys.platform == "win32":
            os.startfile(str(path))

    def _clear_cache(self):
        n = self.ctx.service.store.clear_cache()
        self.ctx.status(f"已清除 {n} 筆暫存資料", 6000)
