"use strict";
// 持股體檢。持股清單存在這台裝置的瀏覽器裡；分析由 alphascope/analysis/portfolio.py 計算（跟桌面版同一套）。

const LEVEL = { bad: ["✖", "down-strong"], warn: ["⚠", "warn"], good: ["✔", "good"] };
let portfolioBusy = false;
let portfolioDirty = false;

const loadHoldings = () => {
  try { return JSON.parse(localStorage.getItem("holdings") || "[]"); } catch (e) { return []; }
};
const saveHoldings = (rows) => localStorage.setItem("holdings", JSON.stringify(rows));

const symbolInfo = (id) => {
  const s = symbols.find((x) => x[0] === id);
  return { name: s ? s[1] : id, industry: id.startsWith("00") ? "ETF" : (s && s[3]) || "" };
};

// 抓股價並分析（持股頁與 Telegram 推播共用）
async function analyseHoldings(holdings, msg) {
  const out = {};
  await Promise.all(holdings.map(async (h) => {
    try { out[h.symbol] = await priceData(h.symbol); } catch (e) { msg.textContent = e.message; }
  }));
  const bench = await finmind("TaiwanStockPrice", "TAIEX", monthStart(2200)).catch(() => []);
  return py("portfolio_run", JSON.stringify(holdings), JSON.stringify({ symbols: out, bench }));
}

async function runPortfolio() {
  if (portfolioBusy) { portfolioDirty = true; return; }
  portfolioBusy = true;
  const msg = $("portfolioMsg");
  statusNode = msg;
  try {
    const holdings = loadHoldings().map((h) => ({ ...h, ...symbolInfo(h.symbol) }));
    if (!holdings.length) {
      msg.textContent = "";
      $("portfolioBody").replaceChildren(el("p", { class: "muted", text: "還沒有持股。填上代號和股數就會開始體檢。" }));
      return;
    }
    msg.textContent = "抓股價中…";
    renderPortfolio(await analyseHoldings(holdings, msg));
  } catch (e) {
    msg.textContent = e.message;
  } finally {
    portfolioBusy = false;
    if (portfolioDirty) { portfolioDirty = false; runPortfolio(); }
  }
}

function renderPortfolio(a) {
  $("portfolioMsg").textContent = a.failed && a.failed.length ? "抓不到股價、未納入分析：" + a.failed.join("、") : "";
  if (!a.ok) {
    $("portfolioBody").replaceChildren(el("p", { class: "muted", text: a.reason }));
    return;
  }
  const rows = a.positions.map((p) => el("div", {},
    el("div", { class: "row" }, el("strong", { text: `${p.symbol}　${p.name}` }),
      el("span", { class: "num " + tone(p.gain), text: p.gain === null ? "" : `${signed(p.gain, 0)}（${pc(p.gain_pct)}）` })),
    el("div", { class: "muted num", text: `${fmt(p.shares, 0)} 股｜現價 ${fmt(p.price)}｜市值 ${fmt(p.value, 0)}｜占 ${share(p.weight, 1)}` }),
    el("button", { type: "button", text: "刪除", click: () => {
      saveHoldings(loadHoldings().filter((h) => h.symbol !== p.symbol));
      runPortfolio();
    } })));

  const t = [tile("總市值", null, money(a.total), `${a.positions.length} 檔`),
    tile("等效檔數", "concentration", a.effective_n.toFixed(1), `最大一檔 ${share(a.top_weight)}`)];
  if (a.ok_history) {
    t.push(tile("年化波動", "volatility", share(a.vol), "最近一年"),
      tile("歷史最大回撤", "drawdown", share(a.max_dd), `${a.since.slice(0, 7)} 起回看`, "down"),
      tile("壞月份風險值", "value_at_risk", share(a.var_month), `最慘的一個月 ${share(a.worst_month)}`));
    if (isNum(a.beta)) t.push(tile("Beta", "beta", a.beta.toFixed(2), `大盤跌 20% 估計虧 ${money(-a.shock_loss)}`));
  } else {
    t.push(tile("年化波動", "volatility", "—", "共同的歷史資料不足 60 天"));
  }

  const warnings = a.warnings.map((w) => el("div", { class: "card" },
    el("div", {}, el("span", { class: LEVEL[w.level][1], text: LEVEL[w.level][0] + "　" }), el("strong", { text: w.title }), help(w.term)),
    fold("說明", el("p", { class: "muted", text: w.text }))));

  const body = [card("持股明細", "concentration", el("div", { class: "list" }, ...rows)), tiles(...t), ...warnings,
    card("產業分布", null, table(["產業", "占比"], a.industries.map(([n, w]) => [n, share(w, 1)])))];
  if (a.corr) {
    body.push(card("相關係數（越高越常一起漲跌）", "correlation",
      table(["", ...a.symbols], a.corr.map((row, i) => [a.symbols[i], ...row.map((v) => [v.toFixed(2), v >= 0.7 ? "up" : ""])]))));
  }
  $("portfolioBody").replaceChildren(...body);
}

function initPortfolio() {
  const search = searchBox("", null);
  const shares = el("input", { type: "number", min: "1", step: "1", value: "1000", inputmode: "numeric" });
  const cost = el("input", { type: "number", min: "0", step: "0.01", placeholder: "可不填", inputmode: "decimal" });
  const form = el("form", { class: "card form", id: "holdingForm", submit: (e) => {
    e.preventDefault();
    const id = resolveId(search.input.value);
    if (!id) { $("portfolioMsg").textContent = "找不到這個代號或名稱"; return; }
    const n = Number(shares.value);
    if (!(n > 0)) { $("portfolioMsg").textContent = "股數要大於 0"; return; }
    const rows = loadHoldings().filter((h) => h.symbol !== id);
    rows.push({ symbol: id, shares: n, cost: Number(cost.value) > 0 ? Number(cost.value) : null });
    saveHoldings(rows);
    search.input.value = cost.value = "";
    runPortfolio();
  } },
    el("h2", {}, "我的持股", help("concentration")),
    el("label", {}, el("span", { text: "股票" }), search.node),
    el("label", {}, el("span", { text: "股數（1 張 = 1000）" }), shares),
    el("label", {}, el("span", { text: "平均成本" }), cost),
    el("button", { type: "submit", class: "primary", text: "新增 / 更新" }),
    el("div", { class: "chips" },
      el("button", { type: "button", text: "匯出備份", click: () =>
        download("alphascope-holdings.json", JSON.stringify({ type: "alphascope-holdings", holdings: loadHoldings() })) }),
      el("button", { type: "button", text: "匯入備份", click: () => pickFile(async (text) => {
        try {
          const rows = await py("check_holdings", text);
          if (loadHoldings().length && !confirm("匯入會取代目前的持股清單，繼續嗎？")) return;
          saveHoldings(rows);
          runPortfolio();
        } catch (e) { $("portfolioMsg").textContent = e.message; }
      }) })),
    fold("資料存在哪？", el("p", { class: "muted", text: "持股只存在這台裝置的瀏覽器裡，不會上傳。備份檔跟桌面版通用。" })));
  $("portfolio").replaceChildren(el("p", { id: "portfolioMsg", class: "warn" }), form, el("div", { id: "portfolioBody" }));
}

tabHooks.portfolio = async () => {
  startEngine();
  await symbolsReady;
  if (!$("portfolioBody")) initPortfolio();
  runPortfolio();
};
