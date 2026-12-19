// MassAction service worker: caches the app shell + map libraries + recently viewed
// map tiles so walk lists keep working with no signal. Voter data itself lives in
// IndexedDB (see canvass.js), never in this cache.
const VERSION = "ma-v3";
const SHELL = [
  "/static/css/app.css", "/static/js/app.js", "/static/js/canvass.js",
  "/static/icons/icon-192.png", "/manifest.webmanifest",
  "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css",
  "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js",
];
const TILE_CACHE = "ma-tiles";
const MAX_TILES = 1500;

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(
    keys.filter((k) => k !== VERSION && k !== TILE_CACHE).map((k) => caches.delete(k))
  )).then(() => self.clients.claim()));
});

async function trimTiles() {
  const c = await caches.open(TILE_CACHE);
  const keys = await c.keys();
  for (let i = 0; i < keys.length - MAX_TILES; i++) await c.delete(keys[i]);
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);

  // Map tiles (any provider using the usual /z/x/y.png layout): cache-first.
  if (url.origin !== self.location.origin && /\/\d+\/\d+\/\d+(@2x)?\.(png|jpg|webp)$/.test(url.pathname)) {
    e.respondWith(caches.open(TILE_CACHE).then(async (c) => {
      const hit = await c.match(req);
      if (hit) return hit;
      const res = await fetch(req);
      if (res.ok) { c.put(req, res.clone()); trimTiles(); }
      return res;
    }));
    return;
  }
  // Static + CDN: serve the cached copy instantly, refresh it in the background
  // (so app updates reach phones on the next open, and it still works offline).
  if (url.pathname.startsWith("/static/") || url.hostname === "cdnjs.cloudflare.com") {
    e.respondWith(caches.open(VERSION).then(async (c) => {
      const hit = await c.match(req);
      const fresh = fetch(req).then((res) => { if (res.ok) c.put(req, res.clone()); return res; }).catch(() => hit);
      return hit || fresh;
    }));
    return;
  }
  // Walk-list pages: network-first, fall back to the last copy (data comes from IndexedDB).
  if (req.mode === "navigate" && url.pathname.startsWith("/canvass/")) {
    e.respondWith(fetch(req).then((res) => {
      if (res.ok) { const copy = res.clone(); caches.open(VERSION).then((c) => c.put(req, copy)); }
      return res;
    }).catch(() => caches.match(req)));
  }
});
