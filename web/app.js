"use strict";
// 網頁版。市場 / 名單 / 日曆：GitHub Actions 每天算好放在 data/*.json，這裡只負責顯示；
// 其他分頁（個股、試算、模擬、持股、回測、名詞、設定）：見 analysis.js 與各自的 .js。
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

const tabHooks = {};          // 分頁名稱 -> 切到該頁時要做的事（各功能的 .js 註冊）

const SETTINGS_DEFAULT = { discount: 10, min_fee: 20, odd_min_fee: 1, slippage: 0.05, token: "", scale: 100 };
function getSettings() {
  try { return { ...SETTINGS_DEFAULT, ...JSON.parse(localStorage.getItem("settings") || "{}") }; }
  catch (e) { return { ...SETTINGS_DEFAULT }; }
}

function download(name, text) {
  const a = el("a", { href: URL.createObjectURL(new Blob([text || ""], { type: "application/json" })), download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

function pickFile(onText) {
  const input = el("input", { type: "file", accept: ".json,application/json" });
  input.addEventListener("change", async () => { if (input.files[0]) onText(await input.files[0].text()); });
  input.click();
}

function applySettings() {
  const s = getSettings();
  document.documentElement.style.fontSize = s.scale + "%";          // 版面用 rem，字和欄位一起放大
  document.dispatchEvent(new Event("themechange"));                 // 圖表重畫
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
    class: "help", type: "button", text: "?",
    click: () => {
      $("sheet").dataset.term = id;
      $("sheetName").textContent = t.name;
      $("sheetShort").textContent = t.short;
      $("sheetAnalogy").textContent = t.analogy;
      $("sheetPitfall").textContent = t.pitfall ? "常見誤會：" + t.pitfall : "";
      $("sheet").showModal();
    },
  });
}

// 次要說明收合起來（▶ 點開變 ▼）
function fold(label, ...kids) {
  const body = kids.flat().filter(Boolean);
  if (!body.length) return null;
  return el("details", { class: "fold" }, el("summary", { text: label }), ...body);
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
      fold("依據與說明", el("p", { class: "muted", text: v.notes.length ? "依據：" + v.notes.join("、") : "國際資料不足" }),
        el("p", { class: "explain", text: "這是「今天開盤大概的氣氛」，不是預測收盤漲跌。" }))));
  }

  const r = d.regime;
  if (r && r.ok) {
    app.append(card("大盤狀態", "bull_bear",
      el("div", { class: "big " + r.tone, text: r.label }),
      el("p", { class: "muted num", text: `加權 ${fmt(r.close, 0)}｜200 日均線 ${fmt(r.ma200, 0)}｜距一年高點 ${pct(r.from_high)}` }),
      fold("這代表什麼", el("p", { class: "explain", text: r.desc }))));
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
  const tw = d.taiex;
  if (tw) {
    const chart = card("台灣加權指數（近一年，含 200 日均線）", "taiex", lineChart({ x: tw.dates,
      series: [{ name: "加權指數", y: tw.close, color: "--accent", width: 2 }, { name: "200 日均線", y: tw.ma200, color: "--amber" }],
      readout: (i) => `${tw.dates[i]}　收盤 ${fmt(tw.close[i], 0)}　均線 ${fmt(tw.ma200[i], 0)}` }));
    chart.classList.add("wide");
    app.append(chart);
  }
  app.append(el("h2", { text: "國際行情" }), el("div", { class: "grid" }, ...tiles));
}

function pastBlock(h) {
  return el("details", { class: "past" },
    el("summary", { text: "要抱多久？" }),
    el("p", { text: h.verdict }),
    el("p", { class: "muted", text: h.title }),
    el("div", { class: "scroll" }, el("table", { class: "num" },
      el("thead", {}, el("tr", {}, ...h.columns.map((c) => el("th", { text: c })))),
      el("tbody", {}, ...h.rows.map((r) => el("tr", {}, ...r.map((c) => el("td", { text: c }))))))),
    el("p", { class: "muted", text: "如果改成「收盤跌破失效價就隔天賣掉」：" }),
    ...h.stops.map((t) => el("div", { class: "muted", text: "・" + t })),
    el("p", { class: "muted", text: h.note }));
}

// 跟 CostModel 的 position / ladder（alphascope/backtest/costs.py）同一套算法：改一邊要改另一邊
function position(budget, price, exitPrice, withCosts = true) {
  const s = getSettings();
  const slip = s.slippage / 100, rate = 0.001425 * s.discount / 10;
  const fee = (amount, n) => Math.floor(Math.max(amount * rate, n >= 1000 ? s.min_fee : s.odd_min_fee));
  const buy = price * (1 + slip);
  let n = Math.max(0, Math.floor(budget / (buy * (1 + rate))));
  while (n > 0 && n * buy + fee(n * buy, n) > budget) n -= 1;
  const cost = !n ? 0 : withCosts ? n * buy + fee(n * buy, n) : n * price;
  const profit = (sellAt) => {
    if (!withCosts) return n * (sellAt - price);
    const back = n * sellAt * (1 - slip);
    return back - fee(back, n) - Math.floor(back * 0.003) - cost;
  };
  const loss = n && exitPrice && exitPrice < price ? -profit(exitPrice) : null;
  return { shares: n, cost, loss, profit };
}

const LADDER = [0.30, 0.20, 0.10, 0.05, -0.05, -0.10, -0.20, -0.30];

function ladder(budget, price, withCosts = true) {
  const p = position(budget, price, null, withCosts);
  if (!p.shares) return [];
  return LADDER.map((c) => ({ change: c, price: price * (1 + c), profit: p.profit(price * (1 + c)) }));
}

const getBudget = () => Number(localStorage.getItem("budget") || 10000);
const getWithCosts = () => localStorage.getItem("withCosts") !== "0";
const yuan = (v) => Math.round(v).toLocaleString("en-US");

function sizeText(price, exitPrice) {
  const p = position(getBudget(), price, exitPrice, getWithCosts());
  if (!p.shares) return "這個預算買不到 1 股";
  return `可買 ${p.shares.toLocaleString("en-US")} 股（約 ${yuan(p.cost)} 元）` +
    (p.loss === null ? "" : `，跌到失效價約賠 ${yuan(p.loss)} 元`);
}

function ladderBody(price) {
  const rows = ladder(getBudget(), price, getWithCosts());
  if (!rows.length) return [el("p", { class: "muted", text: "這個預算買不到 1 股" })];
  const signed = (v) => (Math.round(v) > 0 ? "+" : "") + yuan(v);
  return [
    el("table", { class: "num ladder" },
      el("thead", {}, el("tr", {}, ...["漲跌", "股價", "賺賠（元）"].map((t) => el("th", { text: t })))),
      el("tbody", {}, ...rows.map((r) => el("tr", {},
        el("td", { text: `${r.change > 0 ? "+" : ""}${Math.round(r.change * 100)}%` }),
        el("td", { text: fmt(r.price) }),
        el("td", { class: tone(r.profit), text: signed(r.profit) }))))),
    el("p", { class: "muted", text: (getWithCosts() ? "已扣手續費、證交稅與滑價" : "只算價差，未扣手續費與稅") +
      "；不含股利。只是換算，不代表到得了那個價位。" }),
  ];
}

function renderPicks(d) {
  const box = $("picks");
  const sizes = [];
  const budget = el("input", { type: "number", min: 0, step: 1000, inputmode: "numeric", value: getBudget() });
  const withCosts = el("input", { type: "checkbox" });
  withCosts.checked = getWithCosts();
  const refresh = () => {
    for (const [node, table, price, exitPrice] of sizes) {
      node.textContent = sizeText(price, exitPrice);
      table.replaceChildren(...ladderBody(price));
    }
  };
  const refreshList = () => { for (const b of box.querySelectorAll(".pick-item")) b.fill(); };
  budget.addEventListener("input", () => { localStorage.setItem("budget", budget.value || "0"); refresh(); refreshList(); });
  withCosts.addEventListener("change", () => { localStorage.setItem("withCosts", withCosts.checked ? "1" : "0"); refresh(); refreshList(); });
  const sizeParts = (p) => {
    const exitPrice = p.plan ? p.plan.exit_price : null;
    const node = el("div", { class: "size num", text: sizeText(p.close, exitPrice) });
    const table = el("div", {}, ...ladderBody(p.close));
    sizes.push([node, table, p.close, exitPrice]);
    return [node, table];
  };
  box.replaceChildren(
    el("p", { class: "muted", text: `${d.session}掃描｜資料日 ${d.data_date}｜分析成交最熱的 ${d.analysed} 檔` +
      (d.excluded ? `｜剔除處置／全額交割股 ${d.excluded} 檔` : "") }),
    d.warnings_ok === false ? el("p", { class: "warn", text: "⚠ 處置股清單沒抓齊，請自行確認" }) : el("span"),
    fold("怎麼挑的？（不是買賣建議）",
      el("p", { class: "explain", text: "這是照固定規則篩出的研究清單，不是買賣建議。看股價、成交量、月營收、EPS，不看新聞、沒用 AI。" }),
      ...(d.method || []).map((t) => el("p", { class: "muted", text: t }))),
    d.headline ? fold("⚠ 過去回算：沒有比隨便挑一天買好", el("p", { class: "warn", text: d.headline })) : el("span"),
    el("div", { class: "controls" },
      el("label", { class: "budget" }, el("span", { text: "一筆預算（元）" }), budget),
      el("label", { class: "budget" }, el("span", { text: "計入手續費與稅" }), withCosts)));
  for (const list of d.lists) {
    const ranked = list.key === "top";
    const rows = list.items.map((p, n) => {
      const [size, table] = sizeParts(p);
      return el("div", { "data-id": p.id },
      el("div", { class: "row" },
        el("strong", { text: (ranked ? `${n + 1}. ` : "") + `${p.id}　${p.name}` }),
        el("span", { class: "num " + tone(p.chg_pct), text: `${fmt(p.close)}　當天 ${pct(p.chg_pct)}` })),
      p.again ? el("div", { class: "again num", text: p.again }) : null,
      p.accel ? el("div", { class: "accel", text: "▲ 營收加速" }) : null,
      p.plan ? el("div", { class: "muted num", text: `理由失效價 ${fmt(p.plan.exit_price)}` }) : null,
      size,
      ranked && p.kinds ? el("div", { class: "muted", text: "型態：" + p.kinds.join("、") }) : null,
      el("div", { class: "folds" },
        fold("賺賠試算", table),
        fold("上榜理由", ...p.reasons.map((t) => el("div", { class: "muted", text: "✔ " + t })),
          p.accel_text ? el("div", { class: "muted rank", text: p.accel_text }) : null,
          p.rank_note ? el("div", { class: "muted rank", text: p.rank_note }) : null,
          p.plan ? el("div", { class: "muted rank", text: "理由失效：" + p.plan.exit }) : null),
        p.risks.length ? fold(`⚠ 風險 ${p.risks.length} 項`, ...p.risks.map((t) => el("div", { class: "warn", text: t }))) : null),
      el("div", { class: "chips" },
        el("button", { type: "button", text: "看分析 →", click: () => openStock(p.id) }),
        el("button", { type: "button", text: "模擬買進 →", click: () => openPaper(p.id) })));
    });
    box.append(el("section", { class: ranked ? "card ranked" : "card" },
      el("h2", { text: list.title }),
      ranked && d.timing ? el("p", { class: "explain", text: d.timing }) : null,
      list.warning ? el("p", { class: "warn", text: list.warning }) : null,
      fold(ranked ? "怎麼排的、過去表現" : "篩選條件與觀察期",
        list.note ? el("p", { class: "muted", text: list.note }) : null, el("p", { class: "muted", text: list.rule }),
        list.watch ? el("p", { class: "muted", text: "觀察期：" + list.watch }) : null),
      list.history ? pastBlock(list.history) : null,
      !rows.length ? el("p", { class: "muted", text: "目前沒有符合條件的股票。" })
        : ranked ? splitView(list.items, rows)
          : fold(`看 ${rows.length} 檔`, el("div", { class: "list" }, ...rows))));
  }
}

// 左邊一列一檔、右邊是選中那檔的明細（寬螢幕）；手機上左邊清單藏起來，全部卡片照舊
const wide = () => matchMedia("(min-width: 900px)").matches;
let picked = null;

function splitView(items, details) {
  const buttons = items.map((p, n) => {
    const size = el("span", { class: "muted num pick-size" });
    const b = el("button", { type: "button", class: "pick-item", "data-id": p.id, click: () => choose(p.id) },
      el("strong", { text: `${n + 1}. ${p.id}　${p.name}` }),
      el("span", { class: "num " + tone(p.chg_pct), text: `${fmt(p.close)}　當天 ${pct(p.chg_pct)}` }),
      size);
    b.fill = () => {
      const q = position(getBudget(), p.close, null, getWithCosts());
      size.textContent = q.shares ? `可買 ${q.shares.toLocaleString("en-US")} 股` : "買不到 1 股";
      if (p.accel) size.append("｜▲ 營收加速");
    };
    b.fill();
    return b;
  });
  const view = el("div", { class: "split" },
    el("div", { class: "master" }, ...buttons),
    el("div", { class: "list" }, ...details));
  mark(view, items.some((p) => p.id === picked) ? picked : items[0].id);
  return view;
}

function mark(view, id) {
  for (const b of view.querySelectorAll(".pick-item")) b.setAttribute("aria-pressed", String(b.dataset.id === id));
  for (const node of view.querySelectorAll(".list > div")) {
    const on = node.dataset.id === id;
    node.classList.toggle("sel", on);
    if (on && wide()) for (const d of node.querySelectorAll("details")) d.open = true;
  }
}

function choose(id) {
  picked = id;
  const view = document.querySelector("#picks .split");
  if (view) mark(view, id);
}

let eventData = null;

function renderEvents(d) {
  eventData = d;
  const off = JSON.parse(localStorage.getItem("eventOff") || "[]");
  const mineOnly = localStorage.getItem("eventMine") === "1";
  const mine = new Set(JSON.parse(localStorage.getItem("holdings") || "[]").map((h) => h.symbol));
  const cats = [...new Map(d.items.map((e) => [e.cat, e.label]))];
  const filters = el("div", { class: "chips" }, ...cats.map(([cat, label]) => el("button", {
    type: "button", text: label, "aria-pressed": String(!off.includes(cat)),
    click: () => {
      localStorage.setItem("eventOff", JSON.stringify(off.includes(cat) ? off.filter((c) => c !== cat) : [...off, cat]));
      renderEvents(d);
    } })),
  el("button", { type: "button", text: "除權息只看我的持股", "aria-pressed": String(mineOnly),
    click: () => { localStorage.setItem("eventMine", mineOnly ? "0" : "1"); renderEvents(d); } }));
  const shown = d.items.filter((e) => !off.includes(e.cat) && !(mineOnly && e.cat === "exdiv" && !mine.has(e.symbol)));
  const rows = shown.map((e) => el("div", {},
    el("div", { class: "row" },
      el("strong", { text: (e.cat === "exdiv" && mine.has(e.symbol) ? "★ " : "") + e.title }),
      el("span", { class: "muted num", text: e.date.slice(5) })),
    (e.note || "").length > 18 ? fold(e.label, el("div", { class: "muted", text: e.note }))
      : el("div", { class: "muted", text: `${e.label}｜${e.note}` })));
  $("events").replaceChildren(el("section", { class: "card" },
    el("h2", { text: `接下來 ${d.days} 天` }), filters,
    rows.length ? el("div", { class: "list" }, ...rows) : el("p", { class: "muted", text: "沒有符合篩選的事件。" })));
}

// 逐批紀錄：自訂天數只是從算好的每日報酬裡挑第 N 個，不在這裡重算（計算在 tracking.py）
const trackDays = (max) => Math.min(max, Math.max(1, Math.round(Number(localStorage.getItem("trackDays")) || 3)));

function trackBatches(t) {
  const pct = (v) => (v > 0 ? "+" : "") + (v * 100).toFixed(1) + "%";
  const box = el("div", {});
  const input = el("input", { type: "number", min: "1", max: String(t.max_days), step: "1", inputmode: "numeric", id: "trackDays", value: String(trackDays(t.max_days)) });
  const open = new Set();
  const cell = (path, n, b) => {
    const v = path[n - 1];
    if (isNum(v)) return el("td", { class: tone(v), text: pct(v) });
    return el("td", { class: "due", text: n > b.days && t.future[n - b.days - 1] ? t.future[n - b.days - 1] + " 後" : "—" });
  };
  const fill = (b, n) => {
    const days = [...new Set([n, 5, 20, 60])];
    const line = (name, price, path, cls) => el("tr", { class: cls }, el("td", { text: name }), el("td", { text: price }),
      cell(path, path.length || 1, b), ...days.map((d) => cell(path, d, b)));
    return el("div", { class: "scroll" }, el("table", { class: "num" },
      el("thead", {}, el("tr", {}, ...["股票", "當時價", "目前", ...days.map((d) => d + " 天")].map((h) => el("th", { text: h })))),
      el("tbody", {}, line("這批平均", "", b.mean, "avg"), line("同期 0050", "", b.market, "avg"),
        ...b.items.map((r) => line(`${r.symbol} ${r.name}${r.old ? "*" : ""}`, fmt(r.price), r.path, "")))));
  };
  const draw = () => {
    const n = trackDays(t.max_days);
    box.replaceChildren(...t.batches.map((b) => {
      const at = b.days >= n ? n : b.days, avg = b.mean[at - 1], market = b.market[at - 1];
      const state = !b.days ? `還沒買進（${t.future[0]} 開盤買）`
        : `${b.days >= n ? `抱 ${n} 天` : `目前第 ${b.days} 天`}　平均 ${isNum(avg) ? pct(avg) : "—"}，0050 ${isNum(market) ? pct(market) : "—"}`;
      const d = el("details", { class: "batch" }, el("summary", { text: `${b.date.slice(5)} 名單（${b.items.length} 檔）　${state}` }));
      const show = () => { if (d.open && d.children.length === 1) d.append(fill(b, n)); };
      d.open = open.has(b.date);
      d.addEventListener("toggle", () => { open[d.open ? "add" : "delete"](b.date); show(); });      // 點開才畫，批次多也不會卡
      show();
      return d;
    }));
  };
  input.addEventListener("input", () => { if (Number(input.value) >= 1) { localStorage.setItem("trackDays", String(Math.min(t.max_days, Math.round(Number(input.value))))); draw(); } });
  input.addEventListener("change", () => { input.value = String(trackDays(t.max_days)); });
  open.add((t.batches.find((b) => b.days >= trackDays(t.max_days)) || t.batches[0]).date);
  draw();
  return [el("h3", { text: "逐批紀錄" }),
    el("label", { class: "trackdays", for: "trackDays" }, el("span", { text: "看抱" }), input, el("span", { text: `天的結果（1～${t.max_days}）` })),
    el("p", { class: "muted", text: t.batch_note }),
    fold("為什麼不列入統計？", el("p", { class: "muted", text: t.custom_note })), box];
}

function renderTracking(t) {
  const pctOr = (v) => (v === null || v === undefined ? "—" : (v > 0 ? "+" : "") + (v * 100).toFixed(1) + "%");
  const tbl = (head, rows) => el("div", { class: "scroll" }, el("table", { class: "num" },
    el("thead", {}, el("tr", {}, ...head.map((h) => el("th", { text: h })))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((c) => el("td", { text: c })))))));
  const body = [el("h2", { text: "績效追蹤：這些名單後來怎麼了" })];
  if (!t.count) {
    body.push(el("p", { class: "muted", text: "還沒有紀錄。" }),
      fold("什麼時候會有？", el("p", { class: "muted", text: "每個交易日收盤後記下當天的推薦個股，滿 5 個交易日後開始看得到結果。" })));
  } else {
    body.push(el("p", { class: "muted", text: `${t.since} 起 ${t.count} 筆，${t.matured} 筆滿 5 個交易日` }),
      t.live_note ? el("p", { class: "muted", text: t.live_note }) : el("span"),
      fold("怎麼算的？", el("p", { class: "muted", text: `${t.method} 統計表的「舊版」是趨勢偏強舊規則 v1（不看營收）挑的。${t.matured < 30 ? "樣本少於 30 筆時，數字參考價值很低。" : ""}` })));
    if (t.summary.length) {
      const share = (v) => (v === null || v === undefined ? "—" : (v * 100).toFixed(0) + "%");
      body.push(tbl(["名單", "持有", "筆數", "賺錢比例", "平均報酬", "平均賺", "平均賠", "贏 0050", "比 0050"],
        t.summary.map((s) => [s.title, s.horizon + " 天", String(s.n), share(s.win), pctOr(s.mean), pctOr(s.avg_win), pctOr(s.avg_loss), share(s.beat), pctOr(s.excess)])));
    }
    body.push(...trackBatches(t));
  }
  renderWhatIf(t);
  $("tracking").replaceChildren(whatIfBox.full, el("section", { class: "card past" }, ...body));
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

const tabFromHash = () => (document.querySelector(`nav button[data-tab="${location.hash.slice(1)}"]`) ? location.hash.slice(1) : "app");

// remember：寫進瀏覽紀錄（返回鍵回上一頁、重新載入後停在同一頁）
function showTab(name, remember = true) {
  // 簡易版的「沒有 # 網址」是清單本身，所以從簡易版點進市場總覽要寫成 #app
  const hash = name === "app" && getMode() === "full" ? "" : "#" + name;
  if (remember && location.hash !== hash) history.pushState(null, "", hash || location.pathname);
  setShell(false);
  for (const btn of document.querySelectorAll("nav button")) {
    const on = btn.dataset.tab === name;
    btn.setAttribute("aria-pressed", String(on));
    $(btn.dataset.tab).hidden = !on;
    if (on) $("pageName").textContent = btn.textContent;
  }
  $("tracking").hidden = name !== "picks";
  $("updated").hidden = !["app", "picks", "events"].includes(name);   // 那是每日資料檔的時間，只跟這三頁有關
  if (name === "events" && eventData) renderEvents(eventData);    // 持股可能改過
  if (tabHooks[name]) tabHooks[name]();
}
for (const btn of document.querySelectorAll("nav button")) btn.addEventListener("click", () => { showTab(btn.dataset.tab); window.scrollTo(0, 0); });

async function load() {
  await loadGlossary();                       // 先載名詞，各頁畫面上的「?」才會出現
  loadExtra("picks", "picks.json", renderPicks);
  loadExtra("lite", "picks.json", renderLite);
  loadExtra("tracking", "tracking.json", renderTracking);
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
applySettings();
window.addEventListener("DOMContentLoaded", () => {         // 等其他 .js 都載完
  load();
  route();
});
