// Keeps the phone app, the map library and the map tiles on the phone, so saved trips show and navigate with
// no internet. Answers and documents are never kept here.
const PAGE_CACHE = "travo-page-2", TILE_CACHE = "travo-tiles-1";
const PAGE = ["/phone", "/phone/app.webmanifest", "/phone/icon.svg", "/phone/icon.png",
              "/phone/map/leaflet.js", "/phone/map/leaflet.css",
              "/phone/map/marker-icon.png", "/phone/map/marker-icon-2x.png", "/phone/map/marker-shadow.png"];

self.addEventListener("install", (e) => e.waitUntil(caches.open(PAGE_CACHE).then((c) => c.addAll(PAGE)).then(() => self.skipWaiting())));
self.addEventListener("activate", (e) => e.waitUntil(
  caches.keys().then((all) => Promise.all(all.filter((k) => k !== PAGE_CACHE && k !== TILE_CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())));

self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET") return;
  const path = new URL(e.request.url).pathname;

  // map tiles: serve from cache first (offline), fetch and keep otherwise. Capped so it cannot grow forever.
  if (path.startsWith("/phone/tiles/")) {
    e.respondWith((async () => {
      const cache = await caches.open(TILE_CACHE);
      const hit = await cache.match(e.request);
      if (hit) return hit;
      try {
        const fresh = await fetch(e.request);
        if (fresh.ok) { cache.put(e.request, fresh.clone()); trimTiles(cache); }
        return fresh;
      } catch { return Response.error(); }
    })());
    return;
  }

  // the app shell + map library: cache-first so it opens offline; refresh in the background when online.
  if (PAGE.includes(path)) {
    e.respondWith((async () => {
      const cache = await caches.open(PAGE_CACHE);
      try {
        const fresh = await fetch(e.request, { signal: AbortSignal.timeout(4000) });
        if (fresh.ok && !(path === "/phone" && (await fresh.clone().text()).includes('action="/login"'))) await cache.put(path, fresh.clone());
        return fresh;
      } catch { return (await cache.match(path)) || Response.error(); }
    })());
  }
});

async function trimTiles(cache) {  // keep the newest ~4000 tiles (plenty for several trips)
  const keys = await cache.keys();
  if (keys.length > 4000) for (const k of keys.slice(0, keys.length - 4000)) await cache.delete(k);
}
