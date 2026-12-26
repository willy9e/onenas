/* OneNAS offline: keeps the app itself, the files you chose "Keep offline" for, and the last copy
   of a few pages (the emergency binder, your settings) so they open without a connection.
   Plain JavaScript (not built from app/web): browsers load a service worker on its own. */
const SHELL = "onenas-shell-v3";      // the page, scripts and styles, and the logo (v3: the new squid)
const FILES = "onenas-offline";       // files kept offline (offline.ts puts them here)
const PAGES = "onenas-pages-v1";      // last good copy of a few replies

// Replies kept for when there's no connection (the newest one wins while online)
const KEEP = [/^\/api\/config$/, /^\/api\/prefs$/, /^\/api\/binder(\/.*)?$/, /^\/api\/offline-ok$/];

self.addEventListener("install", e => {
  // The page, for a first time without a connection. A new version of this file can be installed while nobody is signed
  // in: the NAS then answers "go to the sign-in page", which is asked for by hand here too (see fetch below) and not kept.
  e.waitUntil(fetch(new Request("/", { redirect: "manual" })).then(async r => { if (r.ok) await (await caches.open(SHELL)).put("/", r); })
    .catch(() => {}).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith("onenas-shell-") && k !== SHELL).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

async function networkFirst(req, cacheName) {
  try {
    const r = await fetch(req);
    if (r.ok) { const c = await caches.open(cacheName); c.put(req, r.clone()); }
    return r;
  } catch (err) {
    const hit = await caches.match(req, { cacheName });
    if (hit) return hit;
    throw err;
  }
}

async function cacheFirst(req) {
  const hit = await caches.match(req, { cacheName: SHELL });
  if (hit) return hit;
  const r = await fetch(req);
  if (r.ok) { const c = await caches.open(SHELL); c.put(req, r.clone()); }
  return r;
}

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  const p = url.pathname;
  // The page itself: the newest when online, the kept one when not. When nobody is signed in the NAS answers
  // "go to the sign-in page": that is passed on as it is (redirect: "manual") for the browser to follow. One
  // followed here can't be handed to a page load, and would be kept as if the sign-in page were the app.
  if (req.mode === "navigate" && (p === "/" || p === "/index.html")) { e.respondWith(networkFirst(new Request("/", { redirect: "manual" }), SHELL)); return; }
  // Scripts and styles named by their contents (?v=…) never change: keep them
  if ((p.startsWith("/static/") || (p.startsWith("/addons/") && p.endsWith("/web.js"))) && url.searchParams.has("v")) { e.respondWith(cacheFirst(req)); return; }
  if (p.startsWith("/static/fonts/") || p.startsWith("/static/brand/")) { e.respondWith(cacheFirst(req)); return; }
  // A file kept offline: from the network when there is one, else the kept copy
  const m = p.match(/^\/api\/(file|thumb)\/(\d+)$/);
  if (m) {
    e.respondWith(fetch(req).catch(async err => {
      const hit = await caches.match(`/api/${m[1]}/${m[2]}`, { cacheName: FILES, ignoreSearch: true });
      if (hit) return hit;
      throw err;
    }));
    return;
  }
  if (KEEP.some(rx => rx.test(p))) { e.respondWith(networkFirst(req, PAGES)); return; }
});

self.addEventListener("message", e => {
  if (e.data === "signed-out") e.waitUntil(Promise.all([caches.delete(FILES), caches.delete(PAGES)]));
});
