const CACHE_NAME = "multi-signal-pwa-v6.1";
const APP_SHELL = [
  "./",
  "./index.html",
  "./manifest.webmanifest",
  "./icon.svg"
];
const LIVE_API_HOSTS = ["bybit.com", "bytick.com", "okx.com", "binance.com"];
const NETWORK_FIRST_PATHS = ["/", "/index.html"];

// Halaman dashboard harus selalu diambil dari jaringan agar update GitHub Pages
// langsung terpakai. Cache hanya dipakai sebagai fallback saat offline.
function isNetworkFirst(request, url) {
  if (request.mode === "navigate") {
    return true;
  }
  return url.origin === self.location.origin && NETWORK_FIRST_PATHS.includes(url.pathname.replace(/\/+$/, "") || "/");
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (LIVE_API_HOSTS.some((h) => url.hostname.includes(h)) || event.request.method !== "GET") {
    return;
  }

  const canCache = url.origin === self.location.origin;

  if (isNetworkFirst(event.request, url)) {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          if (response && response.ok && canCache) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
          }
          return response;
        })
        .catch(() =>
          caches.match(event.request).then((cached) => cached || caches.match("./index.html"))
        )
    );
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => {
      const fetchPromise = fetch(event.request)
        .then((response) => {
          if (response && response.ok && canCache) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
          }
          return response;
        })
        .catch(() => cached);
      return cached || fetchPromise;
    })
  );
});
