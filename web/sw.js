/* FocusMate service worker: app-shell cache + web push handling.
   Data is never cached — presence is time-sensitive by nature. */
const SHELL_CACHE = "fm-shell-v1";
const SHELL = [
  "./", "./index.html", "./styles.css", "./app.js", "./scene.js",
  "./manifest.webmanifest",
  "./icons/icon-192.png", "./icons/icon-512.png", "./icons/apple-touch-icon.png",
  "./vendor/three/three.module.js", "./vendor/three/three.core.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL_CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== SHELL_CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // never cache data/api/demo-json — always network, fall back to nothing
  if (url.pathname.includes("/api/") || url.pathname.includes("/data/")) return;
  // shell: cache-first with network refresh
  event.respondWith(
    caches.match(event.request).then((cached) => {
      const fresh = fetch(event.request).then((resp) => {
        if (resp && resp.ok && event.request.method === "GET") {
          const clone = resp.clone();
          caches.open(SHELL_CACHE).then((c) => c.put(event.request, clone));
        }
        return resp;
      }).catch(() => cached);
      return cached || fresh;
    })
  );
});

/* ---- web push ---- */
self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { title: "FocusMate", body: event.data ? event.data.text() : "" }; }
  const title = data.title || "FocusMate";
  const options = {
    body: data.body || "",
    icon: "icons/icon-192.png",
    badge: "icons/icon-192.png",
    tag: data.tag || "fm-event",
    renotify: !!data.renotify,
    data: { url: data.url || "./" },
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.url) || "./";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      for (const client of clients) { if ("focus" in client) return client.focus(); }
      return self.clients.openWindow(target);
    })
  );
});
