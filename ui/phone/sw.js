// Keeps the page itself on the phone, so TRAVO opens without internet. Answers and documents are never kept here.
const KEEP = "travo-page-1", PAGE = ["/phone", "/phone/app.webmanifest", "/phone/icon.svg", "/phone/icon.png"];
self.addEventListener("install", (e) => e.waitUntil(caches.open(KEEP).then((c) => c.addAll(PAGE)).then(() => self.skipWaiting())));
self.addEventListener("activate", (e) => e.waitUntil(caches.keys().then((all) => Promise.all(all.filter((k) => k !== KEEP).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", (e) => {
  const path = new URL(e.request.url).pathname;
  if (e.request.method !== "GET" || !PAGE.includes(path)) return;
  e.respondWith((async () => {
    const kept = await caches.open(KEEP);
    try {
      const fresh = await fetch(e.request, { signal: AbortSignal.timeout(4000) });
      if (fresh.ok && !(await fresh.clone().text()).includes('action="/login"')) await kept.put(path, fresh.clone());
      return fresh;
    } catch { return (await kept.match(path)) || Response.error(); }
  })());
});
