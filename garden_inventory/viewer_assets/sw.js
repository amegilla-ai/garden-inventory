// Offline phone viewer service worker (REQ-048).
// __CACHE_NAME__, __CORE__, and __IMAGES__ are substituted by the exporter so a
// re-export busts the old cache and precaches the current file set.
const CACHE = "__CACHE_NAME__";
// The app shell + data + fonts. These MUST all cache for the app to work, so
// they use an atomic addAll - if the first load is interrupted, install fails
// and retries rather than leaving a half-populated cache.
const CORE = __CORE__;
// Every plant/zone image. Cached individually and best-effort: one failed
// request (or an interrupted first load) must not discard the others, and a
// partial set is fine because the fetch handler below also caches images as
// they are viewed and the client shows a placeholder for any that are missing.
const IMAGES = __IMAGES__;

async function precache() {
  const cache = await caches.open(CACHE);
  await cache.addAll(CORE);
  // Fetch images one at a time and ignore individual failures.
  await Promise.allSettled(
    IMAGES.map((url) =>
      fetch(url).then((r) => (r.ok ? cache.put(url, r) : null)).catch(() => null))
  );
}

self.addEventListener("install", (e) => {
  e.waitUntil(precache().then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// Cache-first for everything. On a cache miss, fetch and - for images - save the
// response, so any image viewed while online is available offline afterwards.
self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET") return;
  e.respondWith(
    caches.match(e.request).then((hit) => {
      if (hit) return hit;
      return fetch(e.request).then((resp) => {
        if (resp.ok && /\/img\/.+\.webp$/.test(e.request.url)) {
          const copy = resp.clone();
          caches.open(CACHE).then((c) => c.put(e.request, copy));
        }
        return resp;
      }).catch(() => hit);
    })
  );
});
