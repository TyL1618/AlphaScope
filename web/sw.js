// 一律先連網（跳過瀏覽器的 HTTP 快取，GitHub Pages 會快取 10 分鐘），沒網路才用上次存的。
// 所以 push 之後重新載入就是新版；何時自動重新載入見 shell.js。
const CACHE = "alphascope-v8";
const SHELL = ["./", "index.html", "app.css", "app.js", "lite.js", "whatif.js", "charts.js", "analysis.js", "paper.js", "portfolio.js", "lab.js", "glossary.js", "settings.js", "shell.js", "worker.js", "manifest.json", "icons/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL.map((u) => new Request(u, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    const old = (await caches.keys()).filter((k) => k.startsWith("alphascope-") && k !== CACHE);
    await Promise.all(old.map((k) => caches.delete(k)));
    await self.clients.claim();
    // 從舊版升級：舊頁面可能是舊快取給的，讓它重新載入一次（只在升級那一次）
    if (old.length) for (const c of await self.clients.matchAll({ type: "window" })) c.navigate(c.url).catch(() => {});
  })());
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  e.respondWith(fetch(e.request.url, { cache: "no-cache" })
    .then((res) => {
      if (res.ok) {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
      }
      return res;
    })
    .catch(async () => (await caches.match(e.request, { ignoreSearch: true })) || Response.error()));
});
