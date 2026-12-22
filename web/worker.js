"use strict";
// 計算放在 Web Worker：Pyodide（瀏覽器裡的 Python）載入與蒙地卡羅都不會卡住畫面。
// 跑的是跟桌面版同一套 alphascope 模組（data/py.zip 由 tools/export_web.py 打包）。
const BASE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
let ready = null;

async function boot() {
  postMessage({ status: "下載計算引擎（第一次約 10 MB，之後會快取）…" });
  const { loadPyodide } = await import(BASE + "pyodide.mjs");     // 此版 Pyodide 只支援模組式 worker
  const py = await loadPyodide({ indexURL: BASE });
  postMessage({ status: "載入數值運算套件…" });
  // 套件下載失敗不會丟例外、只會呼叫 errorCallback；實測偶爾第一次被瀏覽器中止，重試就好。
  for (let attempt = 1; ; attempt++) {
    const errors = [];
    await py.loadPackage("numpy", { errorCallback: (m) => errors.push(m) });
    if (!errors.length) break;
    if (attempt >= 3) throw new Error("運算套件下載失敗，請確認網路後再試一次");
    await new Promise((r) => setTimeout(r, 1000 * attempt));
  }
  const res = await fetch("data/py.zip", { cache: "no-cache" });
  if (!res.ok) throw new Error("抓不到分析程式，請稍後重新整理");
  py.unpackArchive(await res.arrayBuffer(), "zip");
  return py.pyimport("alphascope.webapi");
}

onmessage = async ({ data: { id, fn, args } }) => {
  try {
    if (!ready) ready = boot().catch((e) => { ready = null; throw e; });
    const api = await ready;
    if (!fn) return;                                    // 只是預先啟動引擎
    postMessage({ status: "計算中…" });
    postMessage({ id, ok: true, result: api[fn](...args) });
  } catch (e) {
    // Python 例外是整段 traceback，只留最後一行的訊息
    const last = String((e && e.message) || e).trim().split("\n").pop();
    postMessage({ id, ok: false, error: last.replace(/^\w*(Error|Exception):\s*/, "") });
  }
};
