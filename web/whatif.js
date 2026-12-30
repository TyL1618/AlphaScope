"use strict";
// 「如果當時買了」：選一批名單、勾股票、填買進價與股數，看抱到某一天賺賠多少。資料在 tracking.json。
// 計算跟 CostModel.held()、tracking.what_if() 同一份（tests/test_what_if.py 會比對兩邊）。

function heldResult(shares, buyAt, sellAt, cash) {
  const s = getSettings();
  const slip = s.slippage / 100, rate = 0.001425 * s.discount / 10;
  const fee = (amount) => Math.floor(Math.max(amount * rate, shares >= 1000 ? s.min_fee : s.odd_min_fee));
  const buy = shares * (buyAt * (1 + slip)), sell = shares * (sellAt * (1 - slip));
  const paid = buy + fee(buy), back = sell + shares * cash - fee(sell) - Math.floor(sell * 0.003);
  return { paid, back, profit: back - paid, rate: back / paid - 1 };
}

function whatIf(batch, items, choice, n) {
  const rows = {};
  for (const it of items) {
    const c = choice[it.symbol];
    if (c && it.close.length >= n && c.price > 0 && c.shares > 0) {
      rows[it.symbol] = heldResult(c.shares, c.price, it.close[n - 1], it.cash ? it.cash[n - 1] : 0);
    }
  }
  const sum = (k) => Object.values(rows).reduce((a, r) => a + r[k], 0);
  const every = items.filter((it) => it.path.length >= n).map((it) => it.path[n - 1]);
  const paid = sum("paid"), back = sum("back");
  return { rows, paid, back, profit: back - paid, rate: paid > 0 ? back / paid - 1 : null,
    batch: every.length ? every.reduce((a, v) => a + v, 0) / every.length : null, batch_count: every.length,
    market: batch.market.length >= n ? batch.market[n - 1] : null };
}

function whatIfItems(batch, lite) {
  const items = batch.items.filter((it) => !it.old && it.entry).sort((a, b) => (a.rank || 999) - (b.rank || 999));
  const top = items.filter((it) => it.top);
  return lite && top.length ? top : items;
}

const rankText = (rank, ranked, top) => (rank ? `第 ${rank} 名` : ranked ? `${top} 名外` : "");
const rankNote = (items, info) => (!items.some((it) => it.rank) ? info.rank_none
  : info.rank_note + (items.every((it) => it.rank) ? "" : info.rank_part));

function whatIfCard(t, lite) {
  const info = t.what_if, batches = t.batches.filter((b) => b.days > 0 && whatIfItems(b, lite).length);
  const head = [el("h2", { text: "如果當時買了" }), el("p", { class: "muted", text: info.intro })];
  if (!batches.length) return el("section", { class: "card whatif" }, ...head, el("p", { class: "muted", text: "最早的名單還沒到買進那天，明天再來看。" }));
  const percent = (v) => (v > 0 ? "+" : "") + (v * 100).toFixed(1) + "%";
  const option = (value, text) => el("option", { value: String(value), text });
  const batchSel = el("select", { "aria-label": "哪一天的推薦" }, ...batches.map((b, i) => option(i, `${b.date.slice(5).replace("-", "/")} 的推薦`)));
  const daySel = el("select", { "aria-label": "抱到哪一天" });
  const byMoney = () => mode.value === "money";
  const mode = el("select", { "aria-label": "用股數還是用金額買" }, option("shares", "每檔買"), option("money", "每檔最多花"));
  mode.value = localStorage.getItem("wiMode") === "money" ? "money" : "shares";
  const amount = { shares: info.shares, money: Number(localStorage.getItem("wiMoney")) || info.money };
  const allShares = el("input", { type: "number", min: "1", inputmode: "numeric", "aria-label": "每檔的股數或金額" }), unit = el("span", {});
  // 用金額：不超過這個金額（含手續費）最多幾股，跟預算試算同一套
  const sharesFor = (price) => (byMoney() ? (price > 0 ? position(amount.money, price, null).shares : 0) : amount.shares);
  const showMode = () => { allShares.value = String(amount[mode.value]); allShares.step = byMoney() ? "1000" : "1"; unit.textContent = byMoney() ? "元" : "股"; };
  const list = el("div", { class: "wi-list" }), result = el("div", { "aria-live": "polite" });
  const count = el("summary", {}), ranks = el("p", { class: "muted" });
  let batch, items, fields;

  const update = () => {
    const n = Number(daySel.value), choice = {};
    for (const it of items) {
      const f = fields[it.symbol];
      if (f.on.checked) choice[it.symbol] = { price: Number(f.price.value), shares: Math.floor(Number(f.shares.value)) };
    }
    const r = whatIf(batch, items, choice, n);
    for (const it of items) {
      const f = fields[it.symbol], x = r.rows[it.symbol];
      f.out.textContent = x ? `${x.profit > 0 ? "+" : ""}${yuan(x.profit)} 元（${percent(x.rate)}）` : !f.on.checked ? "" : byMoney() && !(Number(f.shares.value) >= 1) ? "金額不夠買 1 股" : "這天沒有資料，或價格股數沒填";
      f.out.className = "num " + (x ? tone(x.profit) : "muted");
      f.now.textContent = it.close.length >= n ? `${n === batch.days ? "現在" : "那天收盤"} ${fmt(it.close[n - 1])}` : "";
    }
    const picked = Object.keys(r.rows).length;
    count.textContent = `選股票、改價格和股數（已選 ${picked}／${items.length} 檔）`;
    if (!picked) { result.replaceChildren(el("p", { class: "muted", text: items.some((it) => fields[it.symbol].on.checked) ? "勾的股票都買不到，請調高金額或股數。" : "先勾一檔以上的股票。" })); return; }
    const line = (name, rate, main) => el("tr", { class: main ? "avg" : "" }, el("td", { text: name }),
      ...(isNum(rate) ? [el("td", { class: tone(rate), text: (rate > 0 ? "+" : "") + yuan(r.paid * rate) + " 元" }), el("td", { class: tone(rate), text: percent(rate) })]
        : [el("td", { text: "—" }), el("td", { text: "—" })]));
    result.replaceChildren(
      el("p", { class: "wi-big num" }, el("span", { text: `花 ${yuan(r.paid)} 元，${n === batch.days ? "現在" : "那時"}拿回 ${yuan(r.back)} 元　` }),
        el("strong", { class: tone(r.profit), text: `${r.profit >= 0 ? "賺" : "賠"} ${yuan(Math.abs(r.profit))} 元（${percent(r.rate)}）` })),
      el("div", { class: "scroll" }, el("table", { class: "num" },
        el("thead", {}, el("tr", {}, ...["同樣的錢", "賺賠", "漲跌"].map((h) => el("th", { text: h })))),
        el("tbody", {}, line("你選的", r.rate, true), line(`整批都買（${r.batch_count} 檔，每檔一樣多錢）`, r.batch), line("都買 0050", r.market)))));
  };

  const load = () => {
    batch = batches[Number(batchSel.value)];
    items = whatIfItems(batch, lite);
    daySel.replaceChildren(...Array.from({ length: batch.days }, (_, i) => batch.days - i)
      .map((n) => option(n, n === batch.days ? `到現在（第 ${n} 個交易日）` : `抱 ${n} 個交易日`)));
    const ranked = items.some((it) => it.rank);
    ranks.textContent = rankNote(items, info);
    fields = {};
    list.replaceChildren(...items.map((it) => {
      const f = fields[it.symbol] = {
        on: el("input", { type: "checkbox", "aria-label": `選 ${it.name}` }),
        price: el("input", { type: "number", min: "0", step: "any", inputmode: "decimal", value: String(it.entry), "aria-label": `${it.name} 買進價` }),
        shares: el("input", { type: "number", min: "0", step: "1", inputmode: "numeric", value: String(sharesFor(it.entry)), "aria-label": `${it.name} 股數` }),
        out: el("span", {}), now: el("span", { class: "muted num" }) };
      f.on.checked = true;
      f.price.addEventListener("input", () => { if (byMoney()) f.shares.value = String(sharesFor(Number(f.price.value))); });
      for (const k of ["on", "price", "shares"]) f[k].addEventListener("input", update);
      return el("div", { class: "wi-row" },
        el("label", { class: "wi-name" }, f.on, el("span", { class: "wi-title" },
          ranked ? el("span", { class: "wi-rank num", text: rankText(it.rank, ranked, info.top) }) : null,
          el("strong", { text: `${it.name}　${it.symbol}` }))), f.out,
        el("div", { class: "wi-edit" }, el("label", {}, el("span", { text: "買進價" }), f.price), el("label", {}, el("span", { text: "股數" }), f.shares), f.now));
    }));
    update();
  };

  const setAll = (on) => { for (const f of Object.values(fields)) f.on.checked = on; update(); };
  batchSel.addEventListener("change", load);
  daySel.addEventListener("change", update);
  const refill = () => { for (const f of Object.values(fields)) f.shares.value = String(sharesFor(Number(f.price.value))); update(); };
  allShares.addEventListener("input", () => {
    const v = Math.floor(Number(allShares.value));
    if (!(v >= 1)) return;
    amount[mode.value] = v;
    if (byMoney()) localStorage.setItem("wiMoney", String(v));
    refill();
  });
  mode.addEventListener("change", () => { localStorage.setItem("wiMode", mode.value); showMode(); refill(); });
  showMode();
  // 預設看抱得夠久的：最近一批滿 5 天的，都還沒滿就看最早的那批
  const start = batches.findIndex((b) => b.days >= 5);
  batchSel.value = String(start < 0 ? batches.length - 1 : start);
  const body = el("details", {}, count,
    el("div", { class: "chips" }, el("button", { type: "button", text: "全選", click: () => setAll(true) }), el("button", { type: "button", text: "全不選", click: () => setAll(false) }),
      el("div", { class: "trackdays wi-mode" }, mode, allShares, unit)), ranks, list);
  body.open = lite;
  load();
  return el("section", { class: "card whatif" }, ...head, el("div", { class: "wi-top" }, batchSel, daySel), result,
    el("p", { class: "warn", text: "⚠ " + info.warn }), body, fold("怎麼算的？", el("p", { class: "muted", text: info.how })));
}

// 完整版放在績效追蹤最上面，簡易版放在今日清單下面；重畫清單時不重建，填到一半的數字才不會不見
const whatIfBox = { full: el("div", {}), lite: el("div", {}) };

function renderWhatIf(t) {
  const ok = t.what_if && t.count;
  whatIfBox.full.replaceChildren(...(ok ? [whatIfCard(t, false)] : []));
  whatIfBox.lite.replaceChildren(...(ok ? [whatIfCard(t, true)] : []));
}
