// 外殼：先給快取、背景更新（下次開啟就是新版）。資料 data/*：先連網，失敗才用上次的。
const CACHE = "alphascope-v7";
const SHELL = ["./", "index.html", "app.css", "app.js", "charts.js", "analysis.js", "paper.js", "portfolio.js", "lab.js", "glossary.js", "settings.js", "worker.js", "manifest.json", "icons/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k.startsWith("alphascope-") && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  const fromNet = fetch(e.request).then((res) => {
    if (res.ok) {
      const copy = res.clone();
      caches.open(CACHE).then((c) => c.put(e.request, copy));
    }
    return res;
  });
  if (url.pathname.includes("/data/")) {
    e.respondWith(fromNet.catch(() => caches.match(e.request)));
  } else {
    e.respondWith(caches.match(e.request).then((hit) => hit || fromNet));
    e.waitUntil(fromNet.catch(() => {}));
  }
});
