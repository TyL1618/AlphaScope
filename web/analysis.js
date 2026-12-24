"use strict";
// 個股分析與績效試算：資料直接向 FinMind 抓（它允許瀏覽器讀取），計算交給 worker.js 裡的同一套 Python。
const FINMIND = "https://api.finmindtrade.com/api/v4/data";
const fmCache = new Map();
let symbols = [];
let worker = null;
let seq = 0;
const pending = new Map();
let statusNode = null;

function startEngine() {
  if (!worker) {
    worker = new Worker("worker.js", { type: "module" });
    worker.onmessage = ({ data }) => {
      if (data.status) { if (statusNode) statusNode.textContent = data.status; return; }
      const p = pending.get(data.id);
      if (!p) return;
      pending.delete(data.id);
      if (data.ok) p.resolve(JSON.parse(data.result)); else p.reject(new Error(data.error));
    };
    worker.onerror = () => {
      pending.forEach((p) => p.reject(new Error("計算引擎載入失敗，請確認網路後重新整理")));
      pending.clear();
      worker = null;
    };
    worker.postMessage({ id: 0, fn: null, args: [] });       // 一開分頁就先下載引擎，跟抓資料同時進行
  }
}

function py(fn, ...args) {
  startEngine();
  return new Promise((resolve, reject) => {
    pending.set(++seq, { resolve, reject });
    worker.postMessage({ id: seq, fn, args });
  });
}

async function finmind(dataset, id, start) {
  const key = `${dataset}|${id}|${start}`;
  const hit = fmCache.get(key);
  if (hit && Date.now() - hit.at < 30 * 60 * 1000) return hit.rows;
  const token = getSettings().token;          // 選填：自己的 FinMind token，只會送給 FinMind
  const res = await fetch(`${FINMIND}?dataset=${dataset}&data_id=${encodeURIComponent(id)}&start_date=${start}` +
    (token ? "&token=" + encodeURIComponent(token) : ""));
  const body = await res.json().catch(() => ({}));
  if (res.status === 402 || body.status === 402) throw new Error("資料源的免費額度用完了（每小時有上限），請晚一點再試");
  if (!res.ok || (body.status && body.status !== 200)) throw new Error("資料源回報錯誤：" + (body.msg || res.status));
  fmCache.set(key, { at: Date.now(), rows: body.data || [] });
  return body.data || [];
}

const taipeiToday = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Taipei" });
// 往回 N 天再對齊到月初（跟桌面版抓的範圍一樣，百分位數字才會一致）
const monthStart = (daysBack) => new Date(Date.parse(taipeiToday()) - daysBack * 864e5).toISOString().slice(0, 8) + "01";

async function priceData(id) {
  const [price, dividend, split] = await Promise.all([
    finmind("TaiwanStockPrice", id, "1990-01-01"),
    finmind("TaiwanStockDividendResult", id, "1990-01-01"),
    finmind("TaiwanStockSplitPrice", id, "1990-01-01"),
  ]);
  if (!price.length) throw new Error(`查不到 ${id} 的價格資料，請確認代號`);
  return { price, dividend, split };
}

async function stockData(id) {
  const raw = await priceData(id);
  const extra = [["per", "TaiwanStockPER", 400], ["revenue", "TaiwanStockMonthRevenue", 800],
    ["margin", "TaiwanStockMarginPurchaseShortSale", 60], ["inst", "TaiwanStockInstitutionalInvestorsBuySell", 45]];
  const failed = [];
  await Promise.all(extra.map(async ([key, dataset, days]) => {
    try { raw[key] = await finmind(dataset, id, monthStart(days)); }
    catch (e) { raw[key] = []; failed.push(e.message); }
  }));
  return { raw, failed };
}

/* ───── 股票搜尋 ───── */
async function loadSymbols() {
  try {
    const res = await fetch("data/symbols.json", { cache: "no-cache" });
    if (res.ok) symbols = await res.json();
  } catch (e) { /* 沒有清單時仍可直接輸入代號 */ }
}

const nameOf = (id) => (symbols.find((s) => s[0] === id) || [])[1] || id;

function matches(text) {
  const t = text.trim().toUpperCase();
  if (!t) return [];
  const exact = [], prefix = [], named = [];
  for (const s of symbols) {
    if (s[0] === t) exact.push(s);
    else if (s[0].startsWith(t)) prefix.push(s);
    else if (s[1].toUpperCase().includes(t)) named.push(s);
  }
  prefix.sort((a, b) => a[0].length - b[0].length || a[0].localeCompare(b[0]));
  return exact.concat(prefix, named).slice(0, 8);
}

function resolveId(text) {
  const t = text.trim().toUpperCase().split(/\s+/)[0] || "";
  const hit = matches(t)[0];
  if (hit && (hit[0] === t || !/^\d/.test(t))) return hit[0];
  return /^\d[0-9A-Z]{3,5}$/.test(t) ? t : null;
}

function searchBox(value, onPick) {
  const input = el("input", { type: "search", value, placeholder: "代號或名稱，例如 2330、台積電", autocomplete: "off", enterkeyhint: "search" });
  const list = el("div", { class: "suggest" });
  list.hidden = true;
  const pick = (id) => { input.value = id; list.hidden = true; input.blur(); if (onPick) onPick(id); };
  input.addEventListener("input", () => {
    list.replaceChildren(...matches(input.value).map((s) =>
      el("button", { type: "button", text: `${s[0]}　${s[1]}`, pointerdown: (e) => e.preventDefault(), click: () => pick(s[0]) })));
    list.hidden = !list.children.length;
  });
  input.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const id = resolveId(input.value);
    if (id) pick(id);
  });
  input.addEventListener("blur", () => { list.hidden = true; });
  return { node: el("div", { class: "search" }, input, list), input };
}

/* ───── 共用小元件 ───── */
const money = (v) => {
  if (!isNum(v)) return "—";
  const a = Math.abs(v);
  return (a >= 1e8 ? fmt(v / 1e8, 2) + " 億" : a >= 1e4 ? fmt(v / 1e4, 1) + " 萬" : fmt(v, 0)) + " 元";
};
const pc = (x, d = 1) => (isNum(x) ? (x > 0 ? "+" : "") + (x * 100).toFixed(d) + "%" : "—");
const share = (x, d = 0) => (isNum(x) ? (x * 100).toFixed(d) + "%" : "—");

const tile = (title, term, value, note, cls) => el("div", { class: "card tile" },
  el("div", { class: "muted" }, title, term ? help(term) : null),
  el("div", { class: "big num " + (cls || ""), text: value }),
  note ? el("div", { class: "muted", text: note }) : null);

const tiles = (...kids) => el("div", { class: "grid tiles" }, ...kids);

function table(headers, rows) {
  return el("div", { class: "scroll" }, el("table", { class: "num" },
    el("thead", {}, el("tr", {}, ...headers.map((h) => el("th", { text: h })))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((c) =>
      (Array.isArray(c) ? el("td", { class: c[1], text: c[0] }) : el("td", { text: c }))))))));
}

function chips(options, current, onChange) {
  const box = el("div", { class: "chips" });
  for (const [value, label] of options) {
    box.append(el("button", {
      type: "button", text: label, "aria-pressed": String(value === current),
      click: (e) => {
        for (const b of box.children) b.setAttribute("aria-pressed", String(b === e.currentTarget));
        onChange(value);
      },
    }));
  }
  return box;
}

/* ───── 個股分析 ───── */
let stockRun = 0;
let stockShown = null;

function initStock() {
  const search = searchBox(stockShown || localStorage.getItem("symbol") || "0050", (id) => loadStock(id));
  const go = el("button", { type: "button", text: "分析", click: () => {
    const id = resolveId(search.input.value);
    if (id) loadStock(id); else $("stockMsg").textContent = "找不到這個代號或名稱";
  } });
  const quick = el("div", { class: "chips" }, ...["0050", "0056", "00878", "2330", "2317"].map((id) =>
    el("button", { type: "button", text: id, click: () => { search.input.value = id; loadStock(id); } })));
  $("stock").replaceChildren(
    el("div", { class: "searchrow" }, search.node, go), quick,
    el("p", { id: "stockMsg", class: "muted" }), el("div", { id: "stockBody" }));
  search.input.id = "stockInput";
}

async function loadStock(id) {
  const run = ++stockRun;
  stockShown = id;
  localStorage.setItem("symbol", id);
  $("stockInput").value = id;
  statusNode = $("stockMsg");
  statusNode.textContent = `下載 ${nameOf(id)} 的歷史資料…`;
  $("stockBody").replaceChildren();
  try {
    const { raw, failed } = await stockData(id);
    if (run !== stockRun) return;
    const d = await py("analyse", id, JSON.stringify(raw));
    if (run !== stockRun) return;
    Object.assign(terms, d.terms);
    renderStock(d);
    $("stockMsg").textContent = failed.length ? "部分基本面資料抓取失敗：" + failed[0] : "";
  } catch (e) {
    if (run === stockRun) $("stockMsg").textContent = "分析失敗：" + e.message;
  }
}

function renderStock(d) {
  const s = d.snap, info = symbols.find((x) => x[0] === d.sid);
  const market = info ? { twse: "上市", tpex: "上櫃", emerging: "興櫃" }[info[2]] : "";
  const val = d.valuation || {};
  const head = el("section", { class: "card wide" },
    el("div", { class: "row" },
      el("div", {}, el("div", { class: "big", text: nameOf(d.sid) }),
        el("div", { class: "muted", text: [d.sid, market, info && info[3]].filter(Boolean).join("｜") })),
      el("div", { class: "right num " + tone(s.change) },
        el("div", { class: "price", text: fmt(s.close) }),
        el("div", { text: `${signed(s.change)}（${pct(s.change_pct)}）` }))),
    el("div", { class: "muted", text: `收盤資料 ${s.date}` }),
    fold("資料範圍", el("div", { class: "muted", text: `沒有盤中價。共 ${fmt(d.bars, 0)} 個交易日，${d.first_date} 起。` })),
    el("div", { class: "chips" },
      el("button", { type: "button", text: "用這支去試算 →", click: () => openCalc(d.sid) }),
      el("button", { type: "button", text: "模擬買進 →", click: () => openPaper(d.sid) })));

  const facts = tiles(
    tile("一年高低位置", "hi52", share(s.pos52), `低 ${fmt(s.lo52)}｜高 ${fmt(s.hi52)}`),
    tile("近 1 個月", "change_pct", pc(s.r1m), "", tone(s.r1m)),
    tile("近 1 年（未含息）", "change_pct", pc(s.r1y), "", tone(s.r1y)),
    tile("近一年殖利率", "yield", share(s.yield_1y, 2), `近一年配 ${fmt(s.div_1y)} 元`),
    tile("本益比 / 淨值比", "per", val.per ? `${val.per.toFixed(1)} / ${val.pbr.toFixed(2)}` : "—",
      val.per ? `本益比一年百分位 ${isNum(val.per_pct) ? val.per_pct.toFixed(0) + "%" : "—"}` : d.kind === "etf" ? "ETF 沒有本益比" : ""),
    tile("年化波動度", "volatility", share(d.vol), isNum(d.vol) ? `一天約 ±${(d.vol / Math.sqrt(252) * 100).toFixed(1)}%` : ""));
  facts.classList.add("wide");

  // 走勢圖
  const chartBox = el("div");
  const drawRange = (bars) => {
    const cut = (a) => a.slice(-bars);
    const c = d.chart, x = cut(c.dates), candles = bars <= 130;
    const series = [{ name: "MA20", y: cut(c.ma20), color: "--l0" }, { name: "MA60", y: cut(c.ma60), color: "--l1" },
      { name: "MA240", y: cut(c.ma240), color: "--l2" }];
    if (!candles) series.unshift({ name: "收盤", y: cut(c.c), color: "--accent", width: 1.8 });
    const close = cut(c.c), vol = cut(c.v);
    chartBox.replaceChildren(lineChart({
      x, series, height: 320, volume: vol,
      candles: candles ? { o: cut(c.o), h: cut(c.h), l: cut(c.l), c: close } : null,
      readout: (i) => `${x[i]}　收 ${fmt(close[i])}　量 ${fmt(vol[i] / 1000, 0)} 張`,
    }));
  };
  const chart = el("section", { class: "card wide" }, el("h2", {}, "走勢圖", help("candle")),
    chips([[60, "3 個月"], [125, "半年"], [250, "1 年"], [750, "3 年"], [1250, "5 年"]], 250, drawRange), chartBox);
  drawRange(250);

  const health = d.health.map((h) => el("section", { class: "card" },
    el("h2", {}, h.title, help(h.terms[0])),
    el("div", { class: "big num " + h.tone, text: h.value }),
    el("div", { class: h.tone, text: h.headline }),
    fold("白話說明", el("p", { class: "muted", text: h.detail }))));

  // 相似歷史情境
  const analogBox = el("div");
  const drawAnalog = (h) => {
    const a = d.analog[h];
    if (!a.ok) { analogBox.replaceChildren(el("p", { class: "muted", text: a.reason })); return; }
    const f = a.current_features;
    analogBox.replaceChildren(
      tiles(
        tile("之後上漲的比例", "win_rate", share(a.win_rate), `平常是 ${share(a.base_win_rate)}`, tone(a.win_rate - a.base_win_rate)),
        tile("報酬中位數", "percentile", pc(a.median), `平常是 ${pc(a.base_median)}`, tone(a.median)),
        tile("常見範圍 P10 ~ P90", "percentile", `${pc(a.p10)} ~ ${pc(a.p90)}`, "10 次裡大約 8 次"),
        tile("跟隨便挑一天比", "benchmark", pc(a.edge), "中位數差距", tone(a.edge))),
      histChart(a.hist, [{ v: 0, color: "--muted" }, { v: a.median, color: "--accent" }]),
      fold("結論與圖的看法",
        el("p", { text: `找到 ${a.count} 個最像的歷史日子，它們之後 ${a.span}：${share(a.win_rate)} 上漲，中位數 ${pc(a.median)}。${a.verdict}` }),
        el("p", { class: "muted", text: `現在的狀態：近 5 日 ${pc(f.r5)}、近 20 日 ${pc(f.r20)}、近 60 日 ${pc(f.r60)}，距季線 ${pc(f.ma60_gap)}，距一年高點 ${pc(f.from_high)}。` }),
        el("p", { class: "muted", text: "柱狀 = 相似情境的結果分布；虛線框 = 隨便挑一天。樣本只有幾十個，請當參考。" })));
  };
  const analog = el("section", { class: "card wide" }, el("h2", {}, "相似歷史情境：往後看", help("analog")),
    chips([[5, "1 週"], [20, "1 個月"], [60, "3 個月"], [120, "半年"]], 20, drawAnalog), analogBox);
  drawAnalog(20);

  const body = [head, facts, chart, ...reachCards(d), ...health, analog, ...fundamentalCards(d), ...dividendCards(d)];
  $("stockBody").replaceChildren(...body);
}

/* 價位機率：買進後碰到各價位的歷史機率（表格由 alphascope/analysis/reach.py 提供） */
function reachCards(d) {
  const data = d.reach;
  if (!data || !data.ok) return [];
  const box = el("div");
  const draw = (days) => {
    const r = data.rows.find((x) => x.days === days) || data.rows[0];
    const chance = (items, head, sign, cls) => table([head, "價位", "機率"],
      items.map((x) => [[sign + share(x.pct), cls], fmt(x.price), x.chance]));
    const compare = r.up.filter((x) => !x.rare).map((x) => ["+" + share(x.pct), share(x.win), [pc(x.mean), tone(x.mean)]]);
    compare.push(["不掛，抱到期", share(r.hold.win), [pc(r.hold.mean), tone(r.hold.mean)]]);
    box.replaceChildren(
      el("h2", { text: "漲到" }), chance(r.up, "漲幅", "+", "up"),
      el("h2", { text: "跌到" }), chance(r.down, "跌幅", "-", "down"),
      fold("「機率」是什麼？", el("p", { class: "muted", text: "期間內價格曾經到過這個價的機率，不代表收盤還在那裡。各列不能相加。" }),
        el("p", { class: "muted", text: data.note })),
      fold("該掛多少賣？比較一下",
        el("p", { class: "muted", text: "買進後掛著這個價賣，到了就成交，沒到就在期滿時賣掉：" }),
        table(["掛賣在", "最後有賺", "平均每次"], compare),
        el("p", { class: "muted", text: "「最後有賺」＝照這樣做，賣掉時是賺錢的比例。「平均每次」＝賺的賠的全部平均，已扣手續費、證交稅與滑價。幾乎到不了的價位不列。" }),
        el("p", { text: r.verdict })));
  };
  const node = el("section", { class: "card wide" }, el("h2", {}, "買進後碰到各價位的機率"),
    chips(data.rows.map((r) => [r.days, r.label + "內"]), 15, draw), box);
  draw(15);
  return [node];
}

function fundamentalCards(d) {
  const cards = [];
  const val = d.valuation || {}, mg = d.margin || {};
  const p = (x) => (isNum(x) ? x.toFixed(0) + "%" : "—");
  if (val.per) {
    cards.push(card("估值（跟自己過去一年比）", "per",
      el("p", { text: `本益比 ${val.per.toFixed(1)} 倍（比近一年 ${p(val.per_pct)} 的日子貴）` }),
      el("p", { text: `股價淨值比 ${val.pbr.toFixed(2)}（百分位 ${p(val.pbr_pct)}）` }),
      el("p", { text: `殖利率 ${share(val.yield, 2)}（百分位 ${p(val.yield_pct)}）` }),
      fold("怎麼看", el("p", { class: "muted", text: `百分位越高 = 越貴（殖利率越高 = 越便宜）。資料日 ${val.date}` }))));
  }
  if (mg.date) {
    cards.push(card("融資融券", "margin",
      el("p", { class: "num", text: `融資餘額 ${fmt(mg.margin, 0)} 張（${mg.since.slice(5)} 以來 ${signed(mg.margin_chg, 0)}）` }),
      el("p", { class: "num", text: `融券餘額 ${fmt(mg.short, 0)} 張（${signed(mg.short_chg, 0)}）` }),
      el("p", { class: "num", text: `券資比 ${share(mg.short_ratio, 1)}｜融資使用率 ${share(mg.usage, 1)}` }),
      fold("怎麼看", el("p", { class: "muted", text: "融資大增 = 散戶借錢買變多，過熱時要小心。" }))));
  }
  const inst = d.inst;
  if (inst.table.length) {
    const who = ["外資", "投信", "自營商", "合計"];
    cards.push(card("三大法人買賣超（張）", "institutional",
      el("p", { class: "muted num", text: `近 ${inst.table.length} 日合計：` + who.map((g) => `${g} ${signed(inst.sums[g], 0)}`).join("、") }),
      table(["日期", ...who], [...inst.table].reverse().map((t) => [t.date.slice(5), ...who.map((g) => [signed(t[g], 0), tone(t[g])])]))));
  }
  if (d.revenue.length) {
    cards.push(card("月營收", "revenue", table(["月份", "營收（億）", "年增率", "月增率"],
      [...d.revenue].reverse().map((r) => [r.ym, fmt(r.revenue / 1e8), [pc(r.yoy), tone(r.yoy)], [pc(r.mom), tone(r.mom)]]))));
  }
  return cards;
}

function dividendCards(d) {
  const cards = [];
  if (d.dividends.length) {
    cards.push(card("配息紀錄", "ex_dividend",
      table(["除息日", "每股股利（調整後）", "殖利率"], d.dividends.map((x) => [x.date, fmt(x.amount, 4), share(x.yield, 2)]))));
  }
  if (d.splits.length) {
    cards.push(card("股數調整", "adjusted_price",
      table(["日期", "倍率", "原因"], d.splits.map((x) => [x.date, "× " + x.factor.toFixed(4), x.why]))));
  }
  return cards;
}

/* ───── 績效試算 ───── */
let calcRun = 0;

function initCalc() {
  if ($("calcForm")) return;
  const saved = JSON.parse(localStorage.getItem("calc") || "{}");
  const yearsAgo = (y) => `${Number(taipeiToday().slice(0, 4)) - y}${taipeiToday().slice(4).replace("02-29", "02-28")}`;
  const v = { symbol: "0050", mode: "dca", initial: 100000, monthly: 5000, day: 6, step_up: 0, start: yearsAgo(10),
    reinvest: true, future: 10, hold: 5, ...saved, discount: getSettings().discount };
  const search = searchBox(v.symbol);
  const num = (name, min, max, step) => el("input", { type: "number", name, value: v[name], min, max, step, inputmode: "decimal" });
  const mode = el("select", { name: "mode" }, el("option", { value: "dca", text: "定期定額" }),
    el("option", { value: "lump", text: "一次投入" }), el("option", { value: "both", text: "一次投入 + 定期定額" }));
  mode.value = v.mode;
  const start = el("input", { type: "date", name: "start", value: v.start });
  const reinvest = el("input", { type: "checkbox", name: "reinvest" });
  reinvest.checked = v.reinvest;
  const fields = { initial: num("initial", 0, 1e9, 1000), monthly: num("monthly", 0, 1e9, 1000), day: num("day", 1, 28, 1),
    step_up: num("step_up", 0, 30, 1), discount: num("discount", 0.5, 10, 0.1), future: num("future", 1, 30, 1), hold: num("hold", 1, 20, 1) };
  const row = (label, node) => el("label", {}, el("span", { text: label }), node);
  const enable = () => {
    fields.initial.disabled = mode.value === "dca";
    for (const k of ["monthly", "day", "step_up"]) fields[k].disabled = mode.value === "lump";
  };
  mode.addEventListener("change", enable);
  enable();

  const run = el("button", { type: "submit", class: "primary", text: "開始試算" });
  const form = el("form", { id: "calcForm", class: "card" }, el("h2", {}, "試算條件", help("dca")),
    row("標的", search.node), row("方式", mode), row("一次投入（元）", fields.initial), row("每月扣款（元）", fields.monthly),
    row("扣款日（號）", fields.day), row("每年加碼（%）", fields.step_up), row("開始日期", start),
    el("div", { class: "chips" }, ...[3, 5, 10, 20].map((y) => el("button", { type: "button", text: y + "年", click: () => { start.value = yearsAgo(y); } }))),
    row("股利自動再投入", reinvest), row("手續費幾折（10 = 原價）", fields.discount),
    row("預測未來（年）", fields.future), row("壓力測試持有（年）", fields.hold),
    run, el("p", { id: "calcMsg", class: "muted" }),
    fold("適合買什麼？", el("p", { class: "muted", text: "定期定額最適合長期向上的大盤型 ETF（例如 0050、006208）。個股可能長期下跌，定期定額一樣會虧。" })));

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = resolveId(search.input.value);
    const params = { mode: mode.value, start: start.value, reinvest: reinvest.checked };
    for (const [k, node] of Object.entries(fields)) params[k] = Number(node.value) || 0;
    params.settings = labSettings();
    if (!id) { $("calcMsg").textContent = "找不到這個代號或名稱"; return; }
    localStorage.setItem("calc", JSON.stringify({ ...params, symbol: id }));
    const mine = ++calcRun;
    statusNode = $("calcMsg");
    statusNode.textContent = `下載 ${nameOf(id)} 的歷史資料…`;
    run.disabled = true;
    try {
      const raw = await priceData(id);
      const d = await py("calculate", id, JSON.stringify(raw), JSON.stringify(params));
      if (mine !== calcRun) return;
      Object.assign(terms, d.terms);
      renderCalc(d);
      $("calcMsg").textContent = "";
      if (window.innerWidth < 900) $("calcBody").scrollIntoView({ behavior: "smooth" });
    } catch (err) {
      $("calcMsg").textContent = "試算失敗：" + err.message;
    } finally {
      run.disabled = false;
    }
  });
  $("calc").replaceChildren(form, el("div", { id: "calcBody" },
    el("p", { class: "muted", text: "填好左邊（手機是上面）的條件，按「開始試算」。" })));
}

function renderCalc(d) {
  const name = nameOf(d.sid), past = d.past, plan = d.plan;
  const how = [plan.initial ? `一開始投入 ${fmt(plan.initial, 0)} 元` : "", plan.monthly ? `每月 ${plan.day} 號扣 ${fmt(plan.monthly, 0)} 元` : ""]
    .filter(Boolean).join("、");
  const cards = [card(`過去實績｜${d.sid} ${name}`, "total_return",
    tiles(
      tile("總共投入", "dca", money(past.total_in), `買了 ${past.buys} 次，手續費 ${fmt(past.fees, 0)} 元`),
      tile("現在價值", null, money(past.final), `持有 ${fmt(past.shares_final, 0)} 股`),
      tile("賺 / 賠", "total_return", money(past.profit), pc(past.return), tone(past.profit)),
      tile("年化報酬 XIRR", "xirr", pc(past.xirr), `期間 ${past.years.toFixed(1)} 年`, tone(past.xirr)),
      tile("領到的股利", "dividend", money(past.dividends), plan.reinvest ? "已再投入" : "領現金放著"),
      tile("最慘的時候", "drawdown", pc(past.worst_gain), `${past.worst_date} 帳面最低點`, tone(past.worst_gain))),
    lineChart({
      x: past.dates, series: [{ name: "資產價值", y: past.value, color: "--accent", width: 2 },
        { name: "累計投入本金", y: past.invested, color: "--amber", dash: true }],
      readout: (i) => `${past.dates[i]}　價值 ${money(past.value[i])}　投入 ${money(past.invested[i])}`,
    }),
    fold("白話解讀", el("p", { class: "explain", text: `如果你從 ${past.start} 開始買 ${name}（${how}），到 ${past.end} 總共投入 ${fmt(past.total_in, 0)} 元，現在價值 ${fmt(past.final, 0)} 元。過程中最慘的時候帳面是 ${pc(past.worst_gain)}——撐不撐得過那段時間，才是長期投資真正的關卡。` })))];

  const f = d.future;
  if (f.ok) {
    const x = f.months.map((m) => (m % 12 === 0 ? `第 ${m / 12} 年` : `${m} 個月`));
    cards.push(card(`未來 ${f.years} 年可能範圍`, "monte_carlo",
      tiles(
        ...[[10, "倒楣（P10）"], [50, "中間（P50）"], [90, "幸運（P90）"]].map(([k, label]) =>
          tile(label, "percentile", money(f.p[k]), f.total_in ? pc(f.p[k] / f.total_in - 1) : "", tone(f.p[k] - f.total_in))),
        tile("最後還是賠錢的機率", "monte_carlo", share(f.loss_prob), "低於投入本金", f.loss_prob > 0.2 ? "down" : ""),
        tile("翻倍以上的機率", "monte_carlo", share(f.double_prob), "≥ 本金 2 倍"),
        tile("總共會投入", "dca", money(f.total_in), `${f.years} 年`)),
      lineChart({
        x, series: [{ name: "中間 P50", y: f.bands[50], color: "--accent", width: 2 }, { name: "幸運 P90", y: f.bands[90], color: "--up" },
          { name: "倒楣 P10", y: f.bands[10], color: "--down" }, { name: "投入本金", y: f.invested, color: "--amber", dash: true }],
        bands: [{ lo: f.bands[5], hi: f.bands[95], alpha: 0.08 }, { lo: f.bands[25], hi: f.bands[75], alpha: 0.18 }],
        readout: (i) => `${x[i]}　P10 ${money(f.bands[10][i])}　P50 ${money(f.bands[50][i])}　P90 ${money(f.bands[90][i])}`,
      }),
      fold("白話解讀", el("p", { class: "explain", text: `用 ${name} 過去 ${f.sample_years.toFixed(0)} 年的漲跌「性格」（年化約 ${pc(f.hist_cagr)}、波動度 ${share(f.hist_vol)}）隨機拼出 1,000 種走法。重點不是 P90 有多好，而是 P10 你能不能接受。這是模擬，不是預言。` }))));
  } else {
    cards.push(card("未來可能範圍", "monte_carlo", el("p", { class: "muted", text: f.reason })));
  }

  const s = d.stress;
  if (s.ok) {
    const how2 = s.monthly ? "每月定期定額" : "一次投入";
    const compare = s.other ? `對照：改成${s.monthly ? "一次投入" : "每月定期定額"}，賠錢機率 ${share(s.other.loss_prob)}、最慘 ${pc(s.other.worst)}。` : "";
    cards.push(card(`歷史壓力測試（持有 ${s.hold} 年）`, "rolling",
      tiles(
        tile("最倒楣的開始", "rolling", pc(s.worst), `從 ${s.worst_start}`, tone(s.worst)),
        tile("中位數", "percentile", pc(s.median), `${fmt(s.n, 0)} 種開始時間`, tone(s.median)),
        tile("最幸運的開始", "rolling", pc(s.best), `從 ${s.best_start}`, tone(s.best)),
        tile("期滿仍賠錢", "rolling", share(s.loss_prob), `持有 ${s.hold} 年後`, s.loss_prob > 0.2 ? "down" : "")),
      histChart(s.hist, [{ v: 0, color: "--muted" }, { v: s.median, color: "--accent" }]),
      fold("白話解讀", el("p", { class: "explain", text: `把歷史上每一天都當成開始日，${how2}、持有 ${s.hold} 年的總報酬分布。${compare}` }))));
  } else {
    cards.push(card("歷史壓力測試", "rolling", el("p", { class: "muted", text: s.reason })));
  }
  $("calcBody").replaceChildren(...cards);
}

/* ───── 分頁切換 ───── */
const symbolsReady = loadSymbols();
tabHooks.stock = async () => {
  startEngine();
  await symbolsReady;
  if (!$("stockBody")) {
    initStock();
    loadStock(stockShown || localStorage.getItem("symbol") || "0050");
  }
};
tabHooks.calc = async () => {
  startEngine();
  await symbolsReady;
  initCalc();
};

window.openStock = async (id) => {
  await symbolsReady;
  if (!$("stockBody")) initStock();
  stockShown = id;
  showTab("stock");
  loadStock(id);
};

window.openCalc = (id) => {
  showTab("calc");
  symbolsReady.then(() => {
    initCalc();
    $("calc").querySelector("input[type=search]").value = id;
    $("calcForm").requestSubmit();
  });
};
