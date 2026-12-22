"use strict";
// 網頁版。市場 / 名單 / 日曆：GitHub Actions 每天算好放在 data/*.json，這裡只負責顯示；
// 個股 / 試算：見 analysis.js。
// 一律用 textContent 塞資料（不用 innerHTML），資料內容不會被當成 HTML 執行。

const $ = (id) => document.getElementById(id);

function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (typeof v === "function") node.addEventListener(k, v);
    else node.setAttribute(k, v);
  }
  node.append(...kids.filter(Boolean));
  return node;
}

const isNum = (x) => typeof x === "number" && Number.isFinite(x);
const fmt = (x, d = 2) => (isNum(x) ? x.toLocaleString("zh-TW", { minimumFractionDigits: d, maximumFractionDigits: d }) : "—");
const signed = (x, d = 2) => (isNum(x) ? (x > 0 ? "+" : "") + fmt(x, d) : "—");
const pct = (x) => (isNum(x) ? signed(x * 100, 2) + "%" : "—");
// 台股慣例：紅漲綠跌。VIX 與美元兌台幣上漲是壞消息，反過來上色。
const tone = (x, invert = false) => (!isNum(x) || x === 0 ? "neutral" : (x > 0) !== invert ? "up" : "down");

const terms = {};

function help(id) {
  const t = terms[id];
  if (!t) return null;
  return el("button", {
    class: "help", text: "?",
    click: () => {
      $("sheetName").textContent = t.name;
      $("sheetShort").textContent = t.short;
      $("sheetAnalogy").textContent = t.analogy;
      $("sheetPitfall").textContent = t.pitfall ? "常見誤會：" + t.pitfall : "";
      $("sheet").showModal();
    },
  });
}

const card = (title, termId, ...kids) =>
  el("section", { class: "card" }, el("h2", {}, title, help(termId)), ...kids);

function spark(values, cls) {
  const v = (values || []).filter(isNum);
  if (v.length < 2) return null;
  const min = Math.min(...v), span = Math.max(...v) - min || 1;
  const pts = v.map((y, i) => `${(i / (v.length - 1)) * 100},${32 - ((y - min) / span) * 30}`).join(" ");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 100 34");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("class", "spark " + cls);
  const line = document.createElementNS(ns, "polyline");
  line.setAttribute("points", pts);
  line.setAttribute("fill", "none");
  line.setAttribute("stroke", "currentColor");
  line.setAttribute("stroke-width", "1.5");
  line.setAttribute("vector-effect", "non-scaling-stroke");
  svg.append(line);
  return svg;
}

function render(d) {
  Object.assign(terms, d.terms);
  const app = $("app");
  app.replaceChildren();
  const when = new Date(d.generated_at);
  const hours = (Date.now() - when.getTime()) / 36e5;
  $("updated").textContent =
    `更新於 ${when.toLocaleString("zh-TW", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Taipei" })}（台北時間）` +
    (hours > 80 ? "　資料已經過舊，可能是自動更新停了" : "");

  const v = d.verdict;
  if (v) {
    app.append(card("盤前氣氛", "change_pct",
      el("div", { class: "big " + v.tone, text: v.mood }),
      el("p", { class: "muted", text: v.notes.length ? "依據：" + v.notes.join("、") : "國際資料不足" }),
      el("p", { class: "explain", text: "這是「今天開盤大概的氣氛」，不是預測收盤漲跌。" })));
  }

  const r = d.regime;
  if (r && r.ok) {
    app.append(card("大盤狀態", "bull_bear",
      el("div", { class: "big " + r.tone, text: r.label }),
      el("p", { class: "explain", text: r.desc }),
      el("p", { class: "muted num", text: `加權 ${fmt(r.close, 0)}｜200 日均線 ${fmt(r.ma200, 0)}｜距一年高點 ${pct(r.from_high)}` })));
  }

  const f = d.futures;
  if (f && f.ok) {
    const lines = [el("div", { class: "row num" },
      el("span", { text: `日盤 ${f.day_date.slice(5)}　${fmt(f.day_close, 0)}` }),
      el("span", { class: tone(f.day_chg), text: signed(f.day_chg, 0) + " 點" }))];
    if (isNum(f.night_close)) {
      lines.push(el("div", { class: "row num" },
        el("span", { text: `夜盤 ${f.night_date.slice(5)}　${fmt(f.night_close, 0)}` }),
        el("span", { class: tone(f.night_chg), text: `${signed(f.night_chg, 0)} 點（${pct(f.night_chg_pct)}）` })));
    }
    app.append(card("台指期", "night_session", ...lines));
    if (isNum(f.foreign_oi)) {
      app.append(card("外資台指期淨部位", "foreign_oi",
        el("div", { class: "big num " + tone(f.foreign_oi), text: signed(f.foreign_oi, 0) + " 口" }),
        el("p", { class: "muted num", text: "較前一日 " + signed(f.foreign_oi_chg, 0) + " 口" }),
        spark(f.foreign_oi_series, tone(f.foreign_oi))));
    }
  }

  const tiles = (d.quotes || []).map((q) => {
    const invert = q.sym === "^VIX" || q.sym === "TWD=X";
    const cls = tone(q.chg_pct, invert);
    return el("div", { class: "card" },
      el("div", { class: "muted" }, q.name, help(q.term)),
      el("div", { class: "big num", text: fmt(q.last) }),
      el("div", { class: "num " + cls, text: `${signed(q.chg)}　${pct(q.chg_pct)}` }),
      spark(q.spark, cls),
      el("div", { class: "muted", text: q.date ? "資料日期 " + q.date.slice(5) : "暫時抓不到" }));
  });
  app.append(el("h2", { text: "國際行情" }), el("div", { class: "grid" }, ...tiles));
}

function pastBlock(h) {
  return el("details", { class: "past" },
    el("summary", { text: "要抱多久？" + h.verdict }),
    el("p", { class: "muted", text: h.title }),
    el("div", { class: "scroll" }, el("table", { class: "num" },
      el("thead", {}, el("tr", {}, ...h.columns.map((c) => el("th", { text: c })))),
      el("tbody", {}, ...h.rows.map((r) => el("tr", {}, ...r.map((c) => el("td", { text: c }))))))),
    el("p", { class: "muted", text: "如果改成「收盤跌破失效價就隔天賣掉」：" }),
    ...h.stops.map((t) => el("div", { class: "muted", text: "・" + t })),
    el("p", { class: "muted", text: h.note }));
}

function renderPicks(d) {
  const box = $("picks");
  box.replaceChildren(
    el("p", { class: "muted", text: `${d.session}掃描｜資料日 ${d.data_date}｜分析成交最熱的 ${d.analysed} 檔` }),
    el("p", { class: "explain", text: "這是照固定規則篩出的觀察名單，不是買賣建議。只看股價、成交量、法人，不看新聞、沒用 AI。" }),
    d.headline ? el("p", { class: "warn", text: d.headline }) : null,
    el("details", { class: "card" },
      el("summary", { text: "這份名單怎麼挑的？" }),
      ...(d.method || []).map((t) => el("p", { class: "muted", text: t }))));
  for (const list of d.lists) {
    const rows = list.items.map((p) => el("div", {},
      el("div", { class: "row" },
        el("strong", { text: `${p.id}　${p.name}` }),
        el("span", { class: "num " + tone(p.chg_pct), text: `${fmt(p.close)}　${pct(p.chg_pct)}` })),
      ...p.reasons.map((t) => el("div", { class: "muted", text: "✔ " + t })),
      ...p.risks.map((t) => el("div", { class: "warn", text: "⚠ " + t })),
      p.rank_note ? el("div", { class: "muted rank", text: p.rank_note }) : null,
      p.plan ? el("div", { class: "rank", text: "理由失效：" + p.plan.exit }) : null,
      el("button", { type: "button", text: "看分析 →", click: () => openStock(p.id) })));
    box.append(el("section", { class: "card" },
      el("h2", { text: list.title }), el("p", { class: "muted", text: list.rule }),
      list.watch ? el("p", { text: "觀察期：" + list.watch }) : null,
      list.history ? pastBlock(list.history) : null,
      rows.length ? el("div", { class: "list" }, ...rows) : el("p", { class: "muted", text: "目前沒有符合條件的股票。" })));
  }
}

function renderEvents(d) {
  const rows = d.items.map((e) => el("div", {},
    el("div", { class: "row" },
      el("strong", { text: e.title }), el("span", { class: "muted num", text: e.date.slice(5) })),
    el("div", { class: "muted", text: `${e.label}｜${e.note}` })));
  $("events").replaceChildren(el("section", { class: "card" },
    el("h2", { text: `接下來 ${d.days} 天` }), el("div", { class: "list" }, ...rows)));
}

async function loadExtra(id, file, draw) {
  try {
    const res = await fetch("data/" + file, { cache: "no-cache" });
    if (!res.ok) throw new Error(res.status);
    draw(await res.json());
  } catch (e) {
    $(id).replaceChildren(el("p", { class: "muted", text: "這次沒有抓到資料，下次更新時再看。" }));
  }
}

function showTab(name) {
  for (const btn of document.querySelectorAll("nav button")) {
    const on = btn.dataset.tab === name;
    btn.setAttribute("aria-pressed", String(on));
    $(btn.dataset.tab).hidden = !on;
  }
  $("updated").hidden = name === "stock" || name === "calc";      // 那是每日資料檔的時間，跟個股 / 試算無關
  if (window.onTab) window.onTab(name);
}
for (const btn of document.querySelectorAll("nav button")) btn.addEventListener("click", () => showTab(btn.dataset.tab));

async function load() {
  loadExtra("picks", "picks.json", renderPicks);
  loadExtra("events", "events.json", renderEvents);
  try {
    const res = await fetch("data/market.json", { cache: "no-cache" });
    if (!res.ok) throw new Error(res.status);
    render(await res.json());
  } catch (e) {
    $("updated").textContent = "目前抓不到資料，請確認網路後重新整理。";
  }
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]').content = theme === "light" ? "#eef2f7" : "#080c14";
  document.dispatchEvent(new Event("themechange"));
}

applyTheme(localStorage.getItem("theme") || (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"));
$("themeBtn").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  localStorage.setItem("theme", next);
  applyTheme(next);
});
// 從背景切回來時重抓（手機 PWA 常常好幾天沒有真的關掉）
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js");
load();
