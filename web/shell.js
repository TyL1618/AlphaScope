"use strict";
// 外殼行為：漢堡選單、返回鍵、禁止選取複製、有新版自動重新載入。最後載入。

/* ───── 漢堡選單（用 dialog：Esc / Android 返回鍵會直接關掉它） ───── */
const menu = $("menu");
$("menuBtn").addEventListener("click", () => menu.showModal());
menu.addEventListener("click", (e) => { if (e.target === menu) menu.close(); });      // 點旁邊關閉
for (const btn of menu.querySelectorAll("nav button")) btn.addEventListener("click", () => menu.close());
$("homeBtn").addEventListener("click", () => { goHome(); window.scrollTo(0, 0); });
$("modeBtn").addEventListener("click", () => { toggleMode(); window.scrollTo(0, 0); });

window.addEventListener("popstate", () => route());

/* ───── 只有按鈕與欄位有反應：不能選字、長按不跳選單、圖片拖不走 ───── */
const editable = (node) => node instanceof Element && node.closest("input:not([type=checkbox]), textarea, select");
for (const type of ["contextmenu", "selectstart", "dragstart", "copy", "cut"]) {
  document.addEventListener(type, (e) => { if (!editable(e.target)) e.preventDefault(); });
}

/* ───── 自動更新：push 後部署完成，開著的頁面自己換新版 ───── */
const CHECK_MS = 60 * 1000;
let loadedCode = null;

async function fetchCode() {
  try {
    const res = await fetch("data/version.json", { cache: "no-store" });
    return res.ok ? (await res.json()).code : null;
  } catch (e) { return null; }
}

// 正在打字、開著視窗或計算中：先不要重新載入，下一輪再看
function busy() {
  const active = document.activeElement;
  return !!document.querySelector("dialog[open]") || (editable(active) && active.type !== "search") ||
    [...document.querySelectorAll("[data-dirty]")].some((n) => n.value) || pending.size > 0 || labBusy || paperBusy || portfolioBusy;
}

document.addEventListener("input", (e) => {          // 還沒存的文字（檢討、理由、積木條件）
  if (e.target.matches("textarea, #paperReason") || (draft && e.target.closest("#labParams"))) e.target.dataset.dirty = "1";
});

async function checkUpdate() {
  const code = await fetchCode();
  if (!code) return;
  if (!loadedCode) loadedCode = code;
  else if (code !== loadedCode && !busy()) location.reload();
}

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js", { updateViaCache: "none" }).then((reg) => {
    setInterval(() => reg.update().catch(() => {}), CHECK_MS);
  }).catch(() => {});
}
checkUpdate();
setInterval(checkUpdate, CHECK_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) checkUpdate(); });
