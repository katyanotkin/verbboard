const CACHE = "vb-v127";
const PRECACHE = [
  "/static/offline.html",
  "/static/common.css",
  "/static/home.css",
  "/static/learn.css",
  "/static/verbs.css",
  "/static/privacy.css",
  "/static/auth.js",
  "/static/signin_error.js",
  "/static/progress.js",
  "/static/storage.js",
  "/static/srs.js",
  "/static/nav_urls.js",
  "/static/share.js",
  "/static/practice_loop.js",
  "/static/rate_nudge.js",
  "/static/verbs_filters.js",
  "/static/pwa.js",
  "/static/help_hint.js",
  "/static/plus_request.js",
  "/static/audio_report.js",
  "/static/learn.js",
  "/static/learn_practice.js",
  "/static/practice_fill.css",
  "/static/fill_grade.js",
  "/static/speech_fill.js",
  "/static/fill_practice.js",
  "/static/fill_inline.js",
  "/static/fill_inline.css",
  "/static/privacy.js",
  "/static/snail.svg",
  "/static/snail-logo.svg",
  "/static/arrow.svg",
  "/static/icons/icon-192x192.png",
  "/static/icons/icon-512x512.png"
];

self.addEventListener("install", e =>
  e.waitUntil(
    caches.open(CACHE)
      .then(c => c.addAll(PRECACHE))
      .then(() => self.skipWaiting())
      .catch(err => { console.error("SW precache failed:", err); self.skipWaiting(); })
  )
);

self.addEventListener("activate", e =>
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    // clients.claim() intentionally omitted -- claiming open pages mid-session
    // triggers Firebase Auth's controllerchange listener and cancels in-progress
    // signInWithPopup calls. The SW takes control naturally on the next navigation.
  )
);

self.addEventListener("fetch", e => {
  if (e.request.mode === "navigate") {
    // network-first: pages are server-rendered/dynamic, so never cache-serve
    // them -- only fall back to the offline page when the network is down
    e.respondWith(
      fetch(e.request).catch(() => caches.match("/static/offline.html"))
    );
    return;
  }

  const url = new URL(e.request.url);

  const isStaticAsset =
    url.pathname.startsWith("/static/") ||
    url.pathname.startsWith("/icons/") ||
    url.pathname.endsWith(".css") ||
    url.pathname.endsWith(".js") ||
    url.pathname.endsWith(".svg") ||
    url.pathname.endsWith(".png");

  if (!isStaticAsset) {
    return; // bypass SW for API/auth
  }

  e.respondWith(
    caches.match(e.request).then(r => r || fetch(e.request))
  );
});
