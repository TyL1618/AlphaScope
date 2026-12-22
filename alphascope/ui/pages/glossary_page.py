"""名詞百科：搜尋 + 分類瀏覽，每個名詞五層解釋（一句話、比喻、說明、怎麼用、常見誤會）。"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from alphascope import glossary
from alphascope.theme import Colors, register_theme_callback
from alphascope.ui import widgets as W


class GlossaryPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._term_id = "stock"
        self.setMinimumSize(940, 600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(10)
        lay.addWidget(W.PageHeader("名詞百科", f"共 {len(glossary.TERMS)} 個名詞。每個都有一句話解釋、生活比喻、怎麼看、常見誤會。"))
        body = QHBoxLayout()
        body.setSpacing(14)
        left = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜尋：例如 本益比、RSI、回撤、ETF…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        left.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(260)
        self.tree.currentItemChanged.connect(self._picked)
        left.addWidget(self.tree, 1)
        wrap = QWidget()
        wrap.setLayout(left)
        wrap.setFixedWidth(290)
        body.addWidget(wrap)
        card = W.Card()
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(lambda url: self.show_term(url.toString().replace("term:", "")))
        self.browser.setMinimumHeight(460)
        card.add(self.browser, 1)
        body.addWidget(card, 1)
        lay.addLayout(body, 1)
        self._filter("")
        register_theme_callback(self, self._render)

    def _filter(self, text: str):
        found = {t.id for t in glossary.search(text)}
        self.tree.blockSignals(True)
        self.tree.clear()
        first = None
        for cat in glossary.CATS:
            terms = [t for t in glossary.TERMS if t.cat == cat and t.id in found]
            if not terms:
                continue
            parent = QTreeWidgetItem([f"{cat}（{len(terms)}）"])
            parent.setFlags(parent.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.tree.addTopLevelItem(parent)
            for t in terms:
                it = QTreeWidgetItem([f"{t.name}　{t.en}" if t.en and t.en != t.name else t.name])
                it.setData(0, Qt.ItemDataRole.UserRole, t.id)
                parent.addChild(it)
                first = first or it
            parent.setExpanded(True)
        self.tree.blockSignals(False)
        if text and first is not None:
            self.tree.setCurrentItem(first)

    def _picked(self, cur, _prev):
        if cur is None:
            return
        tid = cur.data(0, Qt.ItemDataRole.UserRole)
        if tid:
            self._term_id = tid
            self._render()

    def _render(self):
        t = glossary.get(self._term_id)
        if t:
            self.browser.setHtml(glossary.to_html(t, Colors))

    def show_term(self, term_id: str):
        if glossary.get(term_id) is None:
            return
        self._term_id = term_id
        self._render()
        it = self._find_item(term_id)
        if it is None and self.search.text():
            self.search.clear()
            it = self._find_item(term_id)
        if it is not None:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(it)
            self.tree.scrollToItem(it)
            self.tree.blockSignals(False)

    def _find_item(self, term_id: str):
        for i in range(self.tree.topLevelItemCount()):
            p = self.tree.topLevelItem(i)
            for j in range(p.childCount()):
                if p.child(j).data(0, Qt.ItemDataRole.UserRole) == term_id:
                    return p.child(j)
        return None

    def on_show(self, term: str | None = None, **kw):
        self.show_term(term or self._term_id)
