const version = "__BUILD_ID__";
const assets = __ASSET_DIGESTS__;
// Hosts may decorate HTML responses per request. Cache only our versioned, static shell.
const shell = __OFFLINE_HTML__;
const scope = self.registration.scope;
const indexURL = new URL("index.html", scope).href;
const prefix = "kindle-epub-fixer:" + scope + ":";
const cacheName = prefix + version;
const entries = Object.entries(assets).map(([name, digest]) => [new URL(name, scope).href, digest]);
const urls = new Set(entries.map(([url]) => url));

function offlinePage() {
  return new Response(shell, { headers: { "Content-Type": "text/html; charset=utf-8" } });
}

async function fillCache() {
  const cache = await caches.open(cacheName);
  for (const [url, expected] of entries) {
    if (await cache.match(url)) continue;
    const response = url === indexURL
      ? offlinePage()
      : await fetch(url, { cache: "no-store", redirect: "error", credentials: "same-origin" });
    if (!response.ok) throw new Error("Static asset unavailable");
    const hash = await crypto.subtle.digest("SHA-256", await response.clone().arrayBuffer());
    const actual = Array.from(new Uint8Array(hash), value => value.toString(16).padStart(2, "0")).join("");
    if (actual !== expected) throw new Error("Inconsistent application version");
    await cache.put(url, response);
  }
}

async function complete() {
  const keys = await (await caches.open(cacheName)).keys();
  const cached = new Set(keys.map(key => key.url));
  return entries.every(([url]) => cached.has(url));
}

self.addEventListener("install", event => {
  event.waitUntil(fillCache().catch(async error => {
    await caches.delete(cacheName);
    throw error;
  }));
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    if (!await complete()) throw new Error("Incomplete cache");
    for (const name of await caches.keys()) {
      if (name.startsWith(prefix) && name !== cacheName) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("message", event => {
  if (!event.ports[0]) return;
  event.waitUntil((async () => {
    try {
      if (event.data === "restore") await fillCache();
      event.ports[0].postMessage({ version, ready: await complete() });
    } catch {
      event.ports[0].postMessage({ version, ready: false });
    }
  })());
});

self.addEventListener("fetch", event => {
  const url = event.request.url === scope ? indexURL : event.request.url;
  if (event.request.method !== "GET" || !urls.has(url)) return;
  event.respondWith((async () => {
    const cache = await caches.open(cacheName);
    const response = await cache.match(url);
    if (response) return response;
    // Keep the shelf accessible if the cached HTML or engine was evicted.
    // The embedded page has the same version as this worker and its cached JS.
    if (url === indexURL && event.request.mode === "navigate") return offlinePage();
    return new Response("Offline asset missing", { status: 503 });
  })());
});
