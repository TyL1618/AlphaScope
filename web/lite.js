"use strict";
// 簡易版：給沒接觸過股市的人。只有今天的清單、投入金額、賺賠與漲跌機率；其他都在完整版。

const getMode = () => (localStorage.getItem("mode") === "full" ? "full" : "lite");
// 網址沒有 # 而且選的是簡易版，才顯示簡易版（「看詳細」進去的頁面按返回就回清單）
const isLite = () => !location.hash && getMode() === "lite";
const liteDays = (fallback) => Number(localStorage.getItem("liteDays") || fallback);

let liteData = null;

// 外框：簡易版沒有選單，右上角是切換鈕
function setShell(lite) {
  $("lite").hidden = !lite;
  $("menuBtn").hidden = lite;
  $("modeBtn").textContent = lite ? "完整版" : "簡易版";
}

function showLite() {
  for (const btn of document.querySelectorAll("nav button")) $(btn.dataset.tab).hidden = true;
  $("tracking").hidden = true;
  $("updated").hidden = false;
  $("pageName").textContent = "今日清單";
  setShell(true);
  if (liteData) renderLite(liteData);          // 預算可能在完整版改過
}

function route() {
  if (isLite()) showLite();
  else showTab(tabFromHash(), false);
}

function goHome() {
  if (getMode() === "full") { showTab("app"); return; }
  if (location.hash) history.pushState(null, "", location.pathname);
  route();
}

function toggleMode() {
  if (isLite()) {
    localStorage.setItem("mode", "full");
    if (liteData) renderPicks(liteData);
    showTab("picks");
    return;
  }
  localStorage.setItem("mode", "lite");
  if (location.hash) history.pushState(null, "", location.pathname);
  route();
}

// 看詳細：到完整版的推薦個股頁並選中這一檔（不改使用者選的版本，按返回就回清單）
function openDetail(id) {
  picked = id;
  if (liteData) renderPicks(liteData);
  showTab("picks");
  const node = document.querySelector(`#picks .split .list > div[data-id="${id}"]`);
  if (node && !wide()) {                       // 手機：打開這一檔的理由和風險並捲過去
    for (const d of node.querySelectorAll("details")) d.open = true;
    node.scrollIntoView({ block: "start" });
  }
  else window.scrollTo(0, 0);
}

function liteCard(p, days) {
  const budget = getBudget();
  const q = position(budget, p.close, null, getWithCosts());
  const rows = ladder(budget, p.close, getWithCosts());
  const odds = (p.odds || []).find((o) => o.days === days);
  const line = (label, change, text) => {
    const row = rows.find((r) => r.change === change);
    const money = row ? (change > 0 ? `約賺 ${yuan(row.profit)} 元` : `約賠 ${yuan(-row.profit)} 元`) : "";
    return el("div", { class: "lite-line num" }, el("span", { text: label }),
      el("span", { class: change > 0 ? "up" : "down", text: money }), el("strong", { text }));
  };
  return el("section", { class: "card lite-card" },
    el("div", { class: "row" },
      el("strong", { text: `${p.name}　${p.id}` }),
      el("span", { class: "num " + tone(p.chg_pct), text: `${fmt(p.close)} 元　當天 ${pct(p.chg_pct)}` })),
    p.again ? el("p", { class: "again num", text: p.again }) : null,
    el("p", { class: "lite-buy num", text: q.shares
      ? `${yuan(budget)} 元可買 ${q.shares.toLocaleString("en-US")} 股（約 ${yuan(q.cost)} 元）` : "這個預算買不到 1 股" }),
    odds ? line("漲到 +10%", 0.10, odds.up_text) : el("p", { class: "muted", text: "這次沒有機率資料" }),
    odds ? line("跌到 -10%", -0.10, odds.down_text) : null,
    el("div", { class: "row lite-foot" },
      el("span", { class: "warn", text: p.risks.length ? `⚠ 有 ${p.risks.length} 個風險要注意` : "" }),
      el("button", { type: "button", text: "看詳細 →", click: () => openDetail(p.id) })));
}

function renderLite(d) {
  liteData = d;
  const info = d.lite || {};
  const top = d.lists.find((x) => x.key === "top");
  const items = top ? top.items.slice(0, info.count || 5) : [];
  let days = liteDays(info.days || 15);
  const cards = el("div", { class: "lite-cards" });
  const draw = () => cards.replaceChildren(...(items.length ? items.map((p) => liteCard(p, days))
    : [el("p", { class: "muted", text: "今天沒有符合條件的股票。沒有機會也是一種訊息，不用硬找。" })]));
  const budget = el("input", { type: "number", min: 0, step: 1000, inputmode: "numeric", value: getBudget() });
  budget.addEventListener("input", () => { localStorage.setItem("budget", budget.value || "0"); draw(); });
  const chips = [[5, "1 週"], [15, "3 週"], [60, "3 個月"]].map(([n, label]) => {
    const b = el("button", { type: "button", text: label, "aria-pressed": String(n === days), click: () => {
      days = n;
      localStorage.setItem("liteDays", String(n));
      for (const c of chips) c.setAttribute("aria-pressed", String(c === b));
      draw();
    } });
    return b;
  });
  draw();
  $("lite").replaceChildren(
    el("p", { class: "warn", text: "⚠ " + (info.warning || "這是觀察清單，不保證會漲。") }),
    d.timing ? el("p", { class: "explain", text: d.timing }) : el("span"),
    d.warnings_ok === false ? el("p", { class: "warn", text: "⚠ 處置股清單沒抓齊，請自行確認" }) : el("span"),
    el("div", { class: "lite-controls" },
      el("label", { class: "budget" }, el("span", { text: "想投入（元）" }), budget),
      el("div", { class: "chips" }, el("span", { class: "muted", text: "看多久內" }), ...chips)),
    cards,
    el("p", { class: "muted", text: `${info.odds_short || ""}金額${getWithCosts() ? "已扣手續費與稅" : "未扣手續費與稅"}。資料日 ${d.data_date}。` }),
    fold("這些數字怎麼來的？", el("p", { class: "muted", text: info.odds_detail || "" })) || el("span"),
    whatIfBox.lite);
}
