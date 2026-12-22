"use strict";
// 設定：外觀、交易成本、FinMind token、全部資料的備份。都只存在這台裝置的瀏覽器裡。

function saveSettings(patch) {
  localStorage.setItem("settings", JSON.stringify({ ...getSettings(), ...patch }));
  applySettings();
}

/* ───── Telegram（手動傳送；token 只存在這台裝置、只傳給 Telegram） ───── */
async function telegramCall(method, body) {
  const token = (getSettings().tgToken || "").trim();
  if (!/^\d+:[A-Za-z0-9_-]{20,}$/.test(token)) throw new Error("Bot token 格式不對（從 @BotFather 取得）");
  let res;
  try {
    res = await fetch(`https://api.telegram.org/bot${token}/${method}`, { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  } catch (e) { throw new Error("連不上 Telegram，請確認網路"); }
  const data = await res.json().catch(() => ({}));
  if (!data.ok) throw new Error("Telegram 回報錯誤：" + (data.description || res.status));
  return data.result;
}

async function telegramSend(text) {
  const chat = (getSettings().tgChat || "").trim();
  if (!chat) throw new Error("還沒填 chat id");
  await telegramCall("sendMessage", { chat_id: chat, text: text.slice(0, 4000) });
}

async function telegramDigest(msg) {
  const res = await fetch("data/picks.json", { cache: "no-cache" });
  if (!res.ok) throw new Error("今天的推薦個股還沒準備好");
  const picks = await res.text();
  let report = null;
  statusNode = msg;
  if (getSettings().tgHoldings && loadHoldings().length) {
    await symbolsReady;
    report = await analyseHoldings(loadHoldings().map((h) => ({ ...h, ...symbolInfo(h.symbol) })), msg);
  }
  const { text } = await py("digest_text", picks, JSON.stringify(report));
  await telegramSend(text);
}

function telegramCard() {
  const s = getSettings();
  const msg = el("p", { class: "muted" });
  const input = (key, type, placeholder) => el("input", { type, value: s[key] || "", placeholder, autocomplete: "off",
    change: (e) => saveSettings({ [key]: e.target.value.trim() }) });
  const chat = input("tgChat", "text", "按「幫我找」自動填");
  const act = (label, fn) => el("button", { type: "button", text: label, click: async () => {
    msg.textContent = "連線中…";
    try { msg.textContent = await fn(); } catch (e) { msg.textContent = e.message; }
  } });
  const holdings = el("input", { type: "checkbox", change: (e) => saveSettings({ tgHoldings: e.target.checked }) });
  holdings.checked = !!s.tgHoldings;
  return el("section", { class: "card form" }, el("h2", { text: "Telegram 推播" }),
    el("label", {}, el("span", { text: "Bot token" }), input("tgToken", "password", "從 @BotFather 取得")),
    el("label", {}, el("span", { text: "chat id" }), chat),
    el("label", {}, el("span", { text: "附上我的持股提醒" }), holdings),
    el("div", { class: "chips" },
      act("幫我找", async () => {
        const found = (await telegramCall("getUpdates")).map((u) => (u.message || u.channel_post || u.my_chat_member || {}).chat).filter(Boolean);
        if (!found.length) return "找不到。請先在 Telegram 對你的機器人傳一則訊息，再按一次。";
        const last = found[found.length - 1];
        chat.value = String(last.id);
        saveSettings({ tgChat: chat.value });
        return `找到了：${last.title || last.first_name || last.username || "未命名"}（${last.id}）`;
      }),
      act("傳測試訊息", async () => { await telegramSend("AlphaScope 測試訊息：推播設定成功。"); return "已送出，看一下 Telegram。"; }),
      act("傳今天的推薦", async () => { await telegramDigest(msg); return "已送出，看一下 Telegram。"; })),
    msg,
    fold("怎麼設定？", el("p", { class: "muted", text: "Telegram 找 @BotFather → /newbot → 複製 token 貼上 → 對你的新機器人傳任意訊息 → 按「幫我找」。" }),
      el("p", { class: "muted", text: "網頁關掉後沒辦法自動推播；要自動的話用桌面版（程式開著），或由網站管理者設定排程推播公開名單。" })));
}

function exportAll() {
  const { token, tgToken, tgChat, ...settings } = getSettings();      // token 是私人的，不放進備份檔
  download("alphascope-backup.json", JSON.stringify({ type: "alphascope-backup", holdings: loadHoldings(),
    paper: localStorage.getItem("paper"), blocks: JSON.parse(localStorage.getItem("blocks") || "[]"), settings }));
}

async function importAll(text) {
  const msg = $("settingsMsg");
  try {
    msg.textContent = "檢查備份檔中…";
    statusNode = msg;
    const data = await py("check_backup", text);
    if (!confirm("匯入會取代這台裝置上的持股、模擬帳戶、積木策略和設定，繼續嗎？")) { msg.textContent = ""; return; }
    saveHoldings(data.holdings);
    if (data.paper) localStorage.setItem("paper", data.paper);
    localStorage.setItem("blocks", JSON.stringify(data.blocks));
    saveSettings(data.settings);
    initSettings();
    $("settingsMsg").textContent = "匯入完成。";
  } catch (e) {
    msg.textContent = e.message;
  }
}

function initSettings() {
  const s = getSettings();
  const row = (label, node) => el("label", {}, el("span", {}, label), node);
  const choice = (options, value, onPick) => el("div", { class: "chips" }, ...options.map(([v, label]) =>
    el("button", { type: "button", text: label, "aria-pressed": String(v === value), click: () => { onPick(v); initSettings(); } })));
  const num = (key, min, max, step) => el("input", { type: "number", value: getSettings()[key], min, max, step, inputmode: "decimal",
    change: (e) => {
      const v = Number(e.target.value);
      if (e.target.value !== "" && v >= min && v <= max) saveSettings({ [key]: v });
      else e.target.value = getSettings()[key];
    } });
  const token = el("input", { type: "password", value: s.token, placeholder: "選填", autocomplete: "off",
    change: (e) => { saveSettings({ token: e.target.value.trim() }); fmCache.clear(); } });

  $("settings").replaceChildren(
    el("p", { id: "settingsMsg", class: "warn" }),
    el("section", { class: "card form" }, el("h2", { text: "外觀" }),
      row("主題", choice([["dark", "暗色"], ["light", "亮色"]], document.documentElement.dataset.theme,
        (v) => { localStorage.setItem("theme", v); applyTheme(v); })),
      row("介面大小", choice([[100, "100%"], [125, "125%"], [150, "150%"]], s.scale, (v) => saveSettings({ scale: v }))),
      row("說明", choice([[true, "小白模式（顯示白話說明）"], [false, "進階模式（只看數字）"]], s.novice, (v) => saveSettings({ novice: v })))),
    el("section", { class: "card form" }, el("h2", {}, "交易成本（回測、試算、模擬用）", help("fee")),
      row("手續費幾折（10 = 原價）", num("discount", 0.5, 10, 0.1)),
      row("整股最低手續費（元）", num("min_fee", 0, 100, 1)),
      row("零股最低手續費（元）", num("odd_min_fee", 0, 100, 1)),
      row("滑價（%）", num("slippage", 0, 1, 0.01)),
      fold("這些怎麼填？", el("p", { class: "explain", text: "手續費牌價 0.1425%，多數網路券商有折扣（2.8 折就填 2.8）。滑價是「想買 100 元、實際成交 100.05 元」的那點差距。證交稅固定：股票 0.3%、ETF 0.1%。" }))),
    el("section", { class: "card form" }, el("h2", { text: "資料來源" }),
      row("FinMind token", token),
      fold("要填嗎？", el("p", { class: "muted", text: "不填也能用。查很多檔時若出現「額度用完」，到 finmindtrade.com 免費註冊取得 token 貼上即可提高額度。token 只存在這台裝置、只會傳給 FinMind。" }))),
    telegramCard(),
    el("section", { class: "card" }, el("h2", { text: "換裝置 / 備份" }),
      fold("怎麼搬到別台？", el("p", { class: "muted", text: "網頁版沒有帳號，持股、模擬帳戶、積木策略和設定只存在這台裝置。要搬到別台：在這裡匯出，到另一台匯入。桌面版的「持股體檢」和「模擬交易」也能匯入這個檔。" })),
      el("div", { class: "chips" },
        el("button", { type: "button", text: "匯出全部資料", click: exportAll }),
        el("button", { type: "button", text: "匯入全部資料", click: () => pickFile(importAll) }))),
    fold("聲明與開源元件", el("p", { class: "muted", text: "所有分析都是用歷史資料算出的參考值，不保證未來結果；投資決定與盈虧由自己負責。" }),
      el("p", { class: "muted", text: "使用的開源元件：Pyodide（MPL-2.0）、NumPy（BSD）。" })));
}

tabHooks.settings = () => { startEngine(); initSettings(); };
