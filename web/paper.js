"use strict";
// 模擬交易＋交易日記。帳戶存在這台裝置的瀏覽器裡；成交與損益由 alphascope/analysis/paper.py 計算（跟桌面版同一套）。

const SIDE = { buy: "買進", sell: "賣出" };
const PAPER_STATUS = { pending: "等待成交", filled: "已成交", rejected: "沒有成交", cancelled: "已取消" };
let paperView = null;          // 最近一次算出來的結果
let paperBusy = false;
const paperForm = { symbol: "", side: "buy", shares: 1000, mood: "", reason: "" };

async function paperRaws(stateText, extra) {
  let ids = [], since = taipeiToday();
  if (stateText) {
    let state = null;
    try { state = JSON.parse(stateText); } catch (e) { /* 格式錯誤交給 Python 回報 */ }
    for (const o of (state && state.orders) || []) {
      if (o.status === "pending" || o.status === "filled") ids.push(o.symbol);
      if (String(o.placed).slice(0, 10) < since) since = String(o.placed).slice(0, 10);
    }
  }
  if (extra) ids.push(extra);
  const failed = [], out = {};
  await Promise.all([...new Set(ids)].map(async (id) => {
    try { out[id] = await priceData(id); } catch (e) { failed.push(`${id}（${e.message}）`); }
  }));
  const bench = await finmind("TaiwanStockPrice", "TAIEX", since.slice(0, 8) + "01").catch(() => []);
  return { raws: { symbols: out, bench }, failed };
}

async function runPaper(action = {}, extra = "") {
  if (paperBusy) return false;
  paperBusy = true;
  const msg = $("paperMsg");
  statusNode = msg;
  msg.textContent = "抓股價中…";
  try {
    const stored = localStorage.getItem("paper") || "";
    const stateText = action.type === "import" ? action.text : stored;
    const { raws, failed } = await paperRaws(stateText, extra);
    const res = await py("paper_run", stateText, JSON.stringify(raws),
      JSON.stringify(action.type === "import" ? { type: "import" } : action), JSON.stringify(labSettings()));
    localStorage.setItem("paper", res.state);
    paperView = res;
    renderPaper();
    $("paperMsg").textContent = [res.note, failed.length ? "抓不到股價：" + failed.join("、") : ""].filter(Boolean).join("　");
    return true;
  } catch (e) {
    $("paperMsg").textContent = e.message;
    return false;
  } finally {
    paperBusy = false;
  }
}

function initPaper() {
  const search = searchBox(paperForm.symbol, (id) => { paperForm.symbol = id; });
  search.input.id = "paperSymbol";
  search.input.addEventListener("input", () => { paperForm.symbol = search.input.value; });
  const side = el("select", { id: "paperSide" }, ...Object.entries(SIDE).map(([v, t]) => el("option", { value: v, text: t })));
  const shares = el("input", { id: "paperShares", type: "number", min: "1", step: "1", value: paperForm.shares, inputmode: "numeric" });
  const mood = el("select", { id: "paperMood" });
  const reason = el("input", { id: "paperReason", placeholder: "必填，例如：跌到季線附近", value: paperForm.reason, maxlength: "200" });
  const form = el("form", { class: "card form", submit: async (e) => {
    e.preventDefault();
    const id = resolveId(search.input.value);
    if (!id) { $("paperMsg").textContent = "找不到這個代號或名稱"; return; }
    const ok = await runPaper({ type: "place", symbol: id, name: nameOf(id), side: side.value,
      shares: Number(shares.value), mood: mood.value, reason: reason.value }, id);
    if (ok) reason.value = paperForm.reason = "";
  } },
    el("h2", {}, "下單"),
    el("label", {}, el("span", { text: "股票" }), search.node),
    el("label", {}, el("span", { text: "買賣" }), side),
    el("label", {}, el("span", { text: "股數（1 張 = 1000）" }), shares),
    el("label", {}, el("span", { text: "下單時的心情" }), mood),
    el("label", {}, el("span", { text: "理由" }), reason),
    el("button", { type: "submit", class: "primary", text: "送出委託" }),
    fold("什麼時候成交？", el("p", { class: "muted", text: "早上 9 點前下的單用當天開盤價成交，之後下的用下一個交易日開盤價。網頁版等收盤資料出來後才看得到成交。" })));
  $("paper").replaceChildren(el("p", { id: "paperMsg", class: "warn" }), el("div", { id: "paperTop" }), form, el("div", { id: "paperBody" }));
}

function reviewBox(order) {
  const area = el("textarea", { rows: "3", maxlength: "500", placeholder: "現在回頭看：當初想得對嗎？下次怎麼做？" });
  area.value = order.review;
  return el("details", { class: "review" }, el("summary", { text: order.review ? "修改檢討" : "寫檢討" }), area,
    el("button", { type: "button", text: "存檢討", click: () => runPaper({ type: "review", id: order.id, text: area.value }) }));
}

function renderPaper() {
  const r = paperView.report;
  const mood = $("paperMood");
  if (!mood.options.length) mood.append(...paperView.moods.map((m) => el("option", { value: m, text: m })));

  $("paperTop").replaceChildren(tiles(
    tile("帳戶總值", null, money(r.equity), `起始 ${money(r.cash0)}`),
    tile("可用現金", null, money(r.cash)),
    tile("總損益", null, money(r.gain), pc(r.return, 2), tone(r.gain)),
    tile("同期大盤", "benchmark", pc(r.index_return, 2), r.since ? `${r.since} 起` : "成交第一筆後開始比", tone(r.index_return))));

  const positions = r.positions.map((p) => el("div", {},
    el("div", { class: "row" }, el("strong", { text: `${p.symbol}　${p.name}` }),
      el("span", { class: "num " + tone(p.gain), text: `${signed(p.gain, 0)}（${pc(p.gain_pct)}）` })),
    el("div", { class: "muted num", text: `${fmt(p.shares, 0)} 股｜均價 ${fmt(p.avg_cost)}｜現價 ${fmt(p.price)}｜市值 ${fmt(p.value, 0)}｜比大盤 ${pc(p.excess)}` }),
    el("button", { type: "button", text: "賣出這檔", click: () => {
      $("paperSymbol").value = paperForm.symbol = p.symbol;
      $("paperSide").value = "sell";
      $("paperShares").value = Math.max(1, Math.floor(p.shares));
      $("paperReason").focus();
    } })));
  const pending = r.pending.map((o) => el("div", {},
    el("div", { class: "row" }, el("strong", { text: `${SIDE[o.side]} ${o.symbol} ${o.name}` }),
      el("span", { class: "num", text: `${fmt(o.shares, 0)} 股` })),
    el("div", { class: "muted", text: `${o.placed.replace("T", " ")} 下單，等待開盤價` }),
    el("button", { type: "button", text: "取消掛單", click: () => runPaper({ type: "cancel", id: o.id }) })));

  const s = r.stats;
  const stats = s.closed
    ? [`已賣出 ${s.closed} 筆，賺錢 ${s.wins} 筆，平均報酬 ${pc(s.avg_return)}，平均比大盤 ${pc(s.avg_excess)}。手續費＋稅 ${fmt(s.fees, 0)} 元。`,
      ...r.by_mood.map((m) => `${m.mood}：${m.n} 筆，賺 ${m.wins} 筆，平均 ${pc(m.avg_return)}`),
      s.closed < 20 ? "不到 20 筆之前，這些數字多半是運氣。" : ""].filter(Boolean)
    : ["還沒有賣出紀錄。賣出之後會統計勝率，並按下單時的心情分類。"];

  const journal = r.history.map((o) => el("div", {},
    el("div", { class: "row" }, el("strong", { text: `${SIDE[o.side]} ${o.symbol} ${o.name}` }),
      o.result ? el("span", { class: "num " + tone(o.result.gain), text: pc(o.result.ret) }) : el("span", { class: "muted", text: PAPER_STATUS[o.status] })),
    el("div", { class: "muted num", text: `${o.placed.replace("T", " ")}｜${fmt(o.shares, 0)} 股` +
      (o.fill ? `｜${o.fill.date.slice(5)} 成交 ${fmt(o.fill.price)}` : o.note ? "｜" + o.note : "") }),
    el("div", { text: `${o.mood}：${o.reason}` }),
    o.review ? el("div", { class: "explain keep", text: o.review }) : null,
    reviewBox(o)));

  const body = [
    card("模擬持股", null, positions.length ? el("div", { class: "list" }, ...positions) : el("p", { class: "muted", text: "目前沒有持股。" })),
    pending.length ? card("等待成交", null, el("div", { class: "list" }, ...pending)) : null,
  ];
  const c = r.curve;
  if (c.dates.length > 1) {
    const series = [{ name: "帳戶", y: c.equity, color: "--accent", width: 2 }];
    if (c.index.length) series.push({ name: "大盤", y: c.index, color: "--muted", dash: true });
    body.push(card("帳戶走勢（虛線 = 全部買大盤）", "benchmark", lineChart({
      x: c.dates, series, readout: (i) => `${c.dates[i]}　帳戶 ${money(c.equity[i])}` + (c.index.length ? `　大盤 ${money(c.index[i])}` : ""),
    })));
  }
  body.push(card("交易日記", "sample_size", fold("統計", ...stats.map((t) => el("p", { class: "muted", text: t }))),
    journal.length ? el("div", { class: "list" }, ...journal) : null));

  const cash = el("input", { type: "number", min: "10000", step: "10000", value: r.cash0, inputmode: "numeric" });
  body.push(card("帳戶", null,
    el("label", { class: "field" }, el("span", { text: "重新開始時的起始資金" }), cash),
    el("div", { class: "chips" },
      el("button", { type: "button", text: "匯出備份", click: () => download(`alphascope-paper-${taipeiToday()}.json`, localStorage.getItem("paper")) }),
      el("button", { type: "button", text: "匯入備份", click: () => pickFile((text) => {
        if (!r.history.length || confirm("匯入會取代目前的模擬帳戶和日記，繼續嗎？")) runPaper({ type: "import", text });
      }) }),
      el("button", { type: "button", text: "重新開始", click: () => {
        if (confirm("清掉目前所有模擬交易和日記？清掉之後無法復原（可以先匯出備份）。")) runPaper({ type: "reset", cash: Number(cash.value) });
      } })),
    fold("資料存在哪？", el("p", { class: "muted", text: "只存在這台裝置的瀏覽器裡。清除瀏覽器資料會一起清掉，重要的話定期匯出備份；備份檔跟桌面版通用。" }))));
  $("paperBody").replaceChildren(...body.filter(Boolean));
}

tabHooks.paper = async () => {
  startEngine();
  await symbolsReady;
  if (!$("paperBody")) initPaper();
  if (navigator.storage && navigator.storage.persist) navigator.storage.persist();   // 請瀏覽器不要自動清掉
  runPaper();
};

window.openPaper = async (id) => {
  await symbolsReady;
  if (!$("paperBody")) initPaper();
  $("paperSymbol").value = paperForm.symbol = id;
  $("paperSide").value = "buy";
  showTab("paper");
};
