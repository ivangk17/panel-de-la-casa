/* Service worker del panel: guarda la app en el dispositivo para que abra aunque la compu esté apagada.
   Los datos (/api/) siempre se piden a la compu; la página guarda la última copia por su cuenta. */
const VERSION = "casa-v1";
const ARCHIVOS = ["./", "index.html", "app.js", "estilo.css", "manifest.webmanifest", "icono.svg",
  "icono-192.png", "icono-512.png", "fuentes/atkinson-400.woff2", "fuentes/atkinson-700.woff2"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(ARCHIVOS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((ks) => Promise.all(ks.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

function conLimite(promesa, ms) {
  return new Promise((ok, mal) => {
    const t = setTimeout(() => mal(new Error("tiempo")), ms);
    promesa.then((r) => { clearTimeout(t); ok(r); }, (e) => { clearTimeout(t); mal(e); });
  });
}

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.includes("/api/")) return;
  // Red primero (así llegan las actualizaciones); si la compu no contesta en 3 s, la copia guardada.
  e.respondWith(
    conLimite(fetch(e.request), 3000)
      .then((r) => {
        if (r.ok) {
          const copia = r.clone();
          caches.open(VERSION).then((c) => c.put(e.request, copia));
        }
        return r;
      })
      .catch(() => caches.match(e.request, { ignoreSearch: true })
        .then((r) => r || caches.match("index.html")))
  );
});
