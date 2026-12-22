"use strict";
// 策略實驗室。策略清單、回測與防呆檢查都來自 alphascope/backtest（跟桌面版同一套）。

const LAB_COLOR = { LINE0: "--l0", LINE1: "--l1", LINE3: "--l2" };
const WARN_ICON = { danger: ["✖", "down-strong"], warn: ["⚠", "warn"], good: ["✔", "good"], info: ["ℹ", "muted"] };
let labMeta = null;
let labSearch = null;
let labBusy = false;

const labSettings = () => {                 // 交易成本（回測、試算用）；不含 token
  const s = getSettings();
  return { discount: s.discount, min_fee: s.min_fee, odd_min_fee: s.odd_min_fee, slippage: s.slippage };
};

const current = () => labMeta.strategies.find((s) => s.id === $("labStrategy").value);

function labParams(values) {
  const st = current();
  $("labDesc").replaceChildren(
    el("p", {}, el("strong", { text: st.one_liner })),
    fold("策略說明", el("p", { class: "muted", text: st.logic }), el("p", { class: "muted", text: "適合：" + st.good_for }),
      el("p", { class: "muted", text: "弱點：" + st.weakness })));
  $("labParams").replaceChildren(...(st.params.length ? st.params.map((p) => el("label", {},
    el("span", {}, p.label, help(p.term)),
    el("input", { type: "number", name: p.key, min: p.lo, max: p.hi, step: p.step,
      value: values && p.key in values ? values[p.key] : p.default, inputmode: "decimal" }))) : [el("p", { class: "muted", text: "這個策略沒有參數。" })]));
}

/* ───── 積木策略 ───── */
let draft = null;                                   // 正在編輯的積木策略（null = 內建策略）
const loadBlocks = () => { try { return JSON.parse(localStorage.getItem("blocks") || "[]"); } catch (e) { return []; } };
const saveBlocks = (list) => localStorage.setItem("blocks", JSON.stringify(list));
const blockDef = (id) => labMeta.blocks.find((b) => b.id === id);
const newCond = (id) => ({ type: id, params: Object.fromEntries(blockDef(id).params.map((p) => [p.key, p.default])) });
const copy = (x) => JSON.parse(JSON.stringify(x));
const BLANK = () => ({ name: "我的積木策略", entry: [newCond("close_above_ma")], entry_mode: "all",
  exit: [newCond("close_below_ma")], exit_mode: "any", stop_loss: 10, take_profit: 0, max_days: 0 });

function strategyOptions(value) {
  const option = (v, text) => el("option", { value: v, text });
  $("labStrategy").replaceChildren(
    el("optgroup", { label: "內建策略" }, ...labMeta.strategies.map((s) => option(s.id, s.name))),
    el("optgroup", { label: "積木策略" },
      ...loadBlocks().map((s, i) => option("saved:" + i, "我的：" + s.name)),
      ...labMeta.presets.map((s, i) => option("preset:" + i, "範例：" + s.name)),
      option("new", "＋ 自己組一個")));
  $("labStrategy").value = value;
}

function pickStrategy() {
  const [kind, i] = $("labStrategy").value.split(":");
  draft = kind === "saved" ? copy(loadBlocks()[i]) : kind === "preset" ? copy(labMeta.presets[i]) : kind === "new" ? BLANK() : null;
  if (draft) drawEditor(); else labParams();
}

function condRow(side, i) {
  const cond = draft[side][i];
  const def = blockDef(cond.type);
  const pick = el("select", { "aria-label": "條件", change: (e) => { draft[side][i] = newCond(e.target.value); drawEditor(); } },
    ...labMeta.blocks.map((b) => el("option", { value: b.id, text: b.label })));
  pick.value = cond.type;
  return el("div", { class: "cond" }, el("div", { class: "condhead" }, pick, help(def.term),
    el("button", { type: "button", text: "✕", "aria-label": "移除這個條件", click: () => { draft[side].splice(i, 1); drawEditor(); } })),
  ...def.params.map((p) => el("label", {}, el("span", { text: p.label }),
    el("input", { type: "number", min: p.lo, max: p.hi, step: p.step, value: cond.params[p.key], inputmode: "decimal",
      change: (e) => { cond.params[p.key] = Number(e.target.value); } }))));
}

function sideEditor(side, title, modes) {
  const mode = el("select", { change: (e) => { draft[side + "_mode"] = e.target.value; } },
    ...modes.map(([v, t]) => el("option", { value: v, text: t })));
  mode.value = draft[side + "_mode"];
  return el("div", {}, el("h2", { text: title }),
    draft[side].length > 1 ? el("label", {}, el("span", { text: "多個條件時" }), mode) : null,
    ...draft[side].map((_, i) => condRow(side, i)),
    draft[side].length < 6 ? el("div", { class: "chips" }, el("button", { type: "button", text: "＋ 加條件",
      click: () => { draft[side].push(newCond(side === "entry" ? "rsi_below" : "rsi_above")); drawEditor(); } })) : null);
}

function drawEditor() {
  const [kind, i] = $("labStrategy").value.split(":");
  const num = (label, key, max) => el("label", {}, el("span", { text: label }),
    el("input", { type: "number", min: 0, max, value: draft[key], inputmode: "decimal", change: (e) => { draft[key] = Number(e.target.value) || 0; } }));
  $("labDesc").replaceChildren(fold("積木怎麼用", el("p", { class: "muted", text: "用條件積木組出自己的買賣規則。停損、停利、天數填 0 代表不使用。停損停利看收盤價，隔天開盤才賣。" })));
  $("labParams").replaceChildren(
    el("label", {}, el("span", { text: "策略名稱" }),
      el("input", { type: "text", maxlength: 30, value: draft.name, change: (e) => { draft.name = e.target.value; } })),
    sideEditor("entry", "什麼時候買", [["all", "全部成立才買"], ["any", "任一成立就買"]]),
    sideEditor("exit", "什麼時候賣", [["any", "任一成立就賣"], ["all", "全部成立才賣"]]),
    num("停損 %（賠多少就砍）", "stop_loss", 90), num("停利 %（賺多少就收）", "take_profit", 500),
    num("最多抱幾個交易日", "max_days", 1000),
    el("div", { class: "chips" },
      el("button", { type: "button", text: "儲存策略", click: saveDraft }),
      kind === "saved" ? el("button", { type: "button", text: "刪除", click: () => {
        if (!confirm("刪除這個積木策略？")) return;
        saveBlocks(loadBlocks().filter((_, k) => k !== Number(i)));
        strategyOptions("ma_cross");
        pickStrategy();
      } }) : null));
}

async function saveDraft() {
  try {
    statusNode = $("labMsg");
    const { spec } = await py("check_blocks", JSON.stringify(draft));
    const list = loadBlocks().filter((s) => s.name !== spec.name);      // 同名就覆蓋
    list.push(spec);
    saveBlocks(list);
    strategyOptions("saved:" + (list.length - 1));
    pickStrategy();
    $("labMsg").textContent = `「${spec.name}」已儲存。`;
  } catch (e) {
    $("labMsg").textContent = e.message;
  }
}

async function runLab() {
  if (labBusy) return;
  const msg = $("labMsg");
  const id = resolveId(labSearch.input.value);
  if (!id) { msg.textContent = "找不到這個代號或名稱"; return; }
  const params = {};
  if (!draft) for (const input of $("labParams").querySelectorAll("input")) params[input.name] = Number(input.value);
  const opts = { strategy: draft ? "blocks" : current().id, params, spec: draft, start: $("labStart").value || "2005-01-01",
    capital: Number($("labCapital").value), settings: labSettings() };
  labBusy = true;
  $("labRun").disabled = true;
  statusNode = msg;
  try {
    msg.textContent = `下載 ${nameOf(id)} 的歷史資料…`;
    const raw = await priceData(id);
    msg.textContent = "回測中…（含 300 次隨機對照、樣本外與參數熱圖，手機上可能要十幾秒）";
    const d = await py("lab_run", id, JSON.stringify(raw), JSON.stringify(opts));
    Object.assign(terms, d.terms);
    renderLab(d, nameOf(id));
    msg.textContent = "";
    if (window.innerWidth < 900) $("labBody").scrollIntoView({ behavior: "smooth" });
  } catch (e) {
    msg.textContent = "回測失敗：" + e.message;
  } finally {
    labBusy = false;
    $("labRun").disabled = false;
  }
}

function heatTable(s) {
  const cell = (v, on) => {
    const td = el("td", { class: on ? "current" : "", text: isNum(v) ? (v * 100).toFixed(0) : "—" });
    if (isNum(v)) td.style.background = `color-mix(in srgb, var(${v >= 0 ? "--up" : "--down"}) ${Math.min(60, Math.abs(v) * 300).toFixed(0)}%, transparent)`;
    return td;
  };
  const on = (ix, iy) => s.current && s.current[0] === ix && s.current[1] === iy;
  return el("div", { class: "scroll" }, el("table", { class: "num heat" },
    el("thead", {}, el("tr", {}, el("th", { text: "縱＼橫" }), ...s.xs.map((x) => el("th", { text: String(x) })))),
    el("tbody", {}, ...s.ys.map((y, iy) => el("tr", {}, el("th", { text: String(y) }),
      ...s.grid[iy].map((v, ix) => cell(v, on(ix, iy))))))));
}

function renderLab(d, name) {
  const s = d.summary, b = d.bh_summary;
  const t = tiles(
    tile("年化報酬", "cagr", pc(s.cagr), `買進持有 ${pc(b.cagr)}`, tone(s.cagr)),
    tile("最大回撤", "drawdown", pc(s.mdd), `買進持有 ${pc(b.mdd)}`, "down"),
    tile("夏普值", "sharpe", isNum(s.sharpe) ? s.sharpe.toFixed(2) : "—", `買進持有 ${isNum(b.sharpe) ? b.sharpe.toFixed(2) : "—"}`),
    tile("交易次數", "win_rate", `${s.n_trades} 次`, s.n_trades ? `勝率 ${share(s.win_rate)}，平均持有 ${fmt(s.avg_hold, 0)} 天` : "沒有完成的交易"),
    tile("持股時間比例", "exposure", share(d.exposure), "其餘時間抱現金"),
    tile("最後資產", null, money(s.end_value), `手續費 ${fmt(d.fees, 0)}、稅 ${fmt(d.tax, 0)}`));

  const ddText = `最慘的一段是 ${s.mdd_peak} 到 ${s.mdd_trough}，資產從高點掉了 ${share(Math.abs(s.mdd))}` +
    (s.recover_days !== null ? `，花了 ${s.recover_days} 個交易日才回到高點。` : "，到現在還沒回到高點。");
  const equity = card("資產走勢", null,
    lineChart({ x: d.dates, series: [{ name: d.strategy, y: d.equity, color: "--accent", width: 2 },
      { name: "買進持有", y: d.bh_equity, color: "--amber" }],
      readout: (i) => `${d.dates[i]}　策略 ${money(d.equity[i])}　買進持有 ${money(d.bh_equity[i])}` }),
    fold("白話解讀", el("p", { class: "explain", text: `從 ${s.start} 到 ${s.end}（${s.years.toFixed(1)} 年）用「${d.strategy}」操作 ${name}：年化 ${pc(s.cagr)}，同期什麼都不做抱著是 ${pc(b.cagr)}。${ddText}` })));

  const warnings = d.warnings.map((w) => el("div", { class: "card" },
    el("div", {}, el("span", { class: WARN_ICON[w.level][1], text: WARN_ICON[w.level][0] + "　" }), el("strong", { text: w.title }), help(w.term)),
    fold("為什麼", el("p", { class: "muted", text: w.text }))));

  const body = [t, equity, el("h2", { text: "防呆警報：這個結果可不可信" }), ...warnings];

  if (d.random.ok) {
    body.push(card("隨機對照：策略 vs 300 個亂買版本", "random_test",
      histChart(d.random.hist, [{ v: d.random.real, color: "--accent" }, { v: d.random.median, color: "--amber" }]),
      el("p", { class: "muted", text: `贏過 ${d.random.pct.toFixed(0)}% 的亂買版本` }),
      fold("怎麼看這張圖", el("p", { class: "muted", text: `柱子是「持有天數一樣、但進出時間隨機」的版本的年化報酬分布。藍線是你的策略（${pc(d.random.real)}），黃線是隨機中位數。` }))));
  }
  if (d.oos.ok) {
    body.push(card("樣本外測試", "out_of_sample",
      table(["期間", "策略年化", "買進持有"], [["前段（樣本內）", [pc(d.oos.in), tone(d.oos.in)], pc(d.oos.bh_in)],
        ["後段（樣本外）", [pc(d.oos.out), tone(d.oos.out)], pc(d.oos.bh_out)]]),
      fold("怎麼看", el("p", { class: "muted", text: `以 ${d.oos.cut_date} 切成兩段。後段就像「沒看過的未來」；只有前段好看、後段不行，代表規則是照著過去量身訂做的。` }))));
  }
  if (d.sens) {
    body.push(card("參數熱圖（年化報酬 %）", "overfitting",
      el("p", { class: "muted", text: `橫軸：${d.sens.lx}；縱軸：${d.sens.ly}` }),
      heatTable(d.sens),
      fold("怎麼看熱圖",
        el("p", { class: "muted", text: "框起來的是目前參數。好策略是一大片顏色差不多的區域，只有一格特別亮代表是剛好調出來的。" }),
        el("p", { class: "muted", text: `附近組合有 ${share(d.sens.share_positive)} 年化為正；最好的一格比中位數高 ${fmt(d.sens.spread * 100, 1)} 個百分點。` }))));
  }

  body.push(card("買賣點", null, lineChart({ x: d.dates,
    series: [{ name: "收盤價", y: d.close, color: "--text" },
      ...d.overlays.map((o) => ({ name: o.name, y: o.y, color: LAB_COLOR[o.color] }))],
    markers: d.markers,
    readout: (i) => `${d.dates[i]}　收盤 ${fmt(d.close[i])}` }),
  el("p", { class: "muted", text: "紅三角買、綠三角賣" })));

  body.push(card("逐年報酬", null, table(["年度", "策略", "買進持有"],
    d.years.map(([y, v, bh]) => [String(y), [pc(v), tone(v)], [pc(bh), tone(bh)]]))));

  if (d.trades.length) {
    body.push(card(`交易明細（${d.trade_total > d.trades.length ? `最近 ${d.trades.length} 筆 / 共 ${d.trade_total} 筆` : `共 ${d.trade_total} 筆`}）`, null,
      el("details", {}, el("summary", { text: "展開" }), table(["買進日", "買價", "賣出日", "賣價", "天數", "報酬"],
        d.trades.map((x) => [x.entry_date, fmt(x.entry_px), x.open ? "持有中" : x.exit_date, fmt(x.exit_px), String(x.days), [pc(x.ret), tone(x.ret)]])))));
  }
  $("labBody").replaceChildren(...body);
  redraws.forEach((r) => r());
}

function initLab() {
  labSearch = searchBox("0050", null);
  const select = el("select", { id: "labStrategy", change: pickStrategy });
  const form = el("form", { class: "card form", id: "labForm", submit: (e) => { e.preventDefault(); runLab(); } },
    el("h2", {}, "回測設定", help("backtest")),
    el("label", {}, el("span", { text: "標的" }), labSearch.node),
    el("label", {}, el("span", { text: "策略" }), select),
    el("label", {}, el("span", { text: "開始日期" }), el("input", { type: "date", id: "labStart", value: "2005-01-01" })),
    el("label", {}, el("span", { text: "初始資金" }), el("input", { type: "number", id: "labCapital", value: "100000", min: "10000", step: "10000", inputmode: "numeric" })),
    el("div", { id: "labDesc" }),
    el("div", { id: "labParams" }),
    el("button", { type: "submit", class: "primary", id: "labRun", text: "開始回測" }),
    fold("回測的規則", el("p", { class: "muted", text: "每天收盤後判斷訊號、隔天開盤才買賣（不偷看未來）；手續費、證交稅、滑價與股利都算進去。全部資金進出，不加槓桿、不放空。" })));
  $("lab").replaceChildren(el("p", { id: "labMsg", class: "warn" }), form, el("div", { id: "labBody" }));
  draft = null;
  strategyOptions("ma_cross");
  labParams();
}

tabHooks.lab = async () => {
  startEngine();
  await symbolsReady;
  if ($("labForm")) return;
  $("lab").replaceChildren(el("p", { class: "muted", text: "載入計算引擎中…" }));
  statusNode = $("lab").firstChild;
  try {
    if (!labMeta) labMeta = await py("lab_meta");
    Object.assign(terms, labMeta.terms);
    if (!$("labForm")) initLab();
  } catch (e) {
    $("lab").replaceChildren(el("p", { class: "warn", text: e.message }));
  }
};
