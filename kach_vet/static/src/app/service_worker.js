// Offline shell: remember the app page and its bundle; always try the network first for pages.
const CACHE = "kach_vet_shell_v4";
const SHELL = "/app/offline-shell"; // names nobody; the app fills it from the device when offline

// Run at install and after each page load, so the offline page follows every update of the app.
async function precache() {
    const cache = await caches.open(CACHE);
    const response = await fetch(SHELL, { credentials: "omit" });
    if (!response.ok) return;
    const bundles = (await response.clone().text()).match(/\/web\/assets\/[^"']+/g) || [];
    const missing = [];
    for (const url of bundles) if (!(await cache.match(url))) missing.push(url);
    await cache.addAll(missing); // the old shell stays until its replacement is complete
    await cache.put(SHELL, response);
    for (const request of await cache.keys()) {
        const path = new URL(request.url).pathname;
        if (path.startsWith("/web/assets/") && !bundles.includes(path)) await cache.delete(request);
    }
}

self.addEventListener("install", (event) => {
    event.waitUntil(precache().catch(() => {}).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
    event.waitUntil(
        caches.keys()
            .then((keys) => Promise.all(keys.filter((k) => k.startsWith("kach_vet_shell") && k !== CACHE).map((k) => caches.delete(k))))
            .then(() => self.clients.claim())
    );
});

self.addEventListener("fetch", (event) => {
    const url = new URL(event.request.url);
    if (event.request.method !== "GET" || url.origin !== location.origin) return;
    if (url.pathname.startsWith("/web/assets/") || url.pathname.startsWith("/kach_vet/static/")) {
        // bundle URLs are versioned, so a cached copy is always right
        event.respondWith(caches.open(CACHE).then(async (cache) => {
            const hit = await cache.match(event.request);
            if (hit) return hit;
            const response = await fetch(event.request);
            if (response.ok) cache.put(event.request, response.clone());
            return response;
        }));
    } else if (url.pathname.startsWith("/app/article-image/")) {
        // saved covers are put there by the page; show them when the network is gone
        event.respondWith(fetch(event.request).catch(() => caches.match(event.request)));
    } else if (event.request.mode === "navigate") {
        const page = fetch(event.request);
        event.waitUntil(page.then(precache).catch(() => {}));
        event.respondWith(page.catch(async () => await caches.match(SHELL) || new Response(
            "<!doctype html><meta name=viewport content='width=device-width'><p style='font:16px system-ui;padding:24px'>You're offline. KachCare will load when you reconnect.</p>",
            { headers: { "Content-Type": "text/html; charset=utf-8" } })));
    }
});
