"use strict";
// 名詞百科。內容由 tools/export_web.py 從 alphascope/glossary.py 匯出（data/glossary.json），不需要計算引擎。

let book = null;              // { cats, terms }

async function loadGlossary() {
  if (book) return;
  try {
    const res = await fetch("data/glossary.json", { cache: "no-cache" });
    if (!res.ok) return;
    book = await res.json();
    for (const t of book.terms) terms[t.id] = t;
  } catch (e) { /* 沒抓到就只是少了「?」，不影響其他功能 */ }
}

const termById = (id) => book.terms.find((t) => t.id === id);

function termNode(t, open) {
  const section = (label, text) => (text ? el("p", {}, el("strong", { text: label + "　" }), text) : null);
  const links = (t.related || []).map(termById).filter(Boolean)
    .map((r) => el("button", { type: "button", text: r.name, click: () => showTerm(r.id) }));
  const node = el("details", { class: "term", id: "term-" + t.id },
    el("summary", {}, el("strong", { text: t.name }), t.en && t.en !== t.name ? el("span", { class: "muted", text: "　" + t.en }) : null,
      el("div", { class: "muted", text: t.short })),
    section("生活比喻", t.analogy), section("說明", t.detail), section("怎麼看", t.howto), section("常見誤會", t.pitfall),
    links.length ? el("div", { class: "chips links" }, el("span", { class: "muted", text: "延伸：" }), ...links) : null);
  node.open = !!open;
  return node;
}

function drawGlossary(focus) {
  const q = $("glossarySearch").value.trim().toLowerCase();
  const hit = (t) => !q || [t.name, t.en, t.short].some((s) => (s || "").toLowerCase().includes(q));
  const cards = book.cats.map((cat) => {
    const items = book.terms.filter((t) => t.cat === cat && hit(t));
    return items.length ? card(`${cat}（${items.length}）`, null, ...items.map((t) => termNode(t, t.id === focus))) : null;
  }).filter(Boolean);
  $("glossaryList").replaceChildren(...(cards.length ? cards : [el("p", { class: "muted", text: "找不到這個名詞。" })]));
}

function initGlossary() {
  $("glossary").replaceChildren(
    el("p", { class: "muted", text: `共 ${book.terms.length} 個名詞，每個都有一句話解釋、生活比喻、怎麼看、常見誤會。` }),
    el("input", { type: "search", id: "glossarySearch", class: "wide-input", placeholder: "搜尋：例如 本益比、RSI、回撤、ETF…", input: () => drawGlossary() }),
    el("div", { id: "glossaryList" }));
  drawGlossary();
}

function showTerm(id) {
  showTab("glossary");
  if (!$("glossaryList")) return;
  $("glossarySearch").value = "";
  drawGlossary(id);
  const node = $("term-" + id);
  if (node) node.scrollIntoView({ block: "center" });
}

tabHooks.glossary = async () => {
  await loadGlossary();
  if (!book) { $("glossary").replaceChildren(el("p", { class: "warn", text: "名詞資料載入失敗，請確認網路後重新整理。" })); return; }
  if (!$("glossaryList")) initGlossary();
};

$("sheetMore").addEventListener("click", () => showTerm($("sheet").dataset.term));
