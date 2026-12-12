const CACHE_NAME = 'fair-value-shell-v5';
const APP_SHELL = [
  '/',
  '/static/index.html',
  '/static/app.css',
  '/static/app.js',
  '/static/favicon.svg',
  '/static/car-placeholder.svg',
  '/static/manifest.webmanifest',
  '/static/icons/fv-192.png',
  '/static/icons/fv-512.png'
];
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.addAll(APP_SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key !== CACHE_NAME).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/')) {
    event.respondWith(fetch(request).catch(() => new Response(JSON.stringify({detail:'Mode hors ligne : le moteur serveur est indisponible.'}), {status:503, headers:{'Content-Type':'application/json'}})));
    return;
  }
  event.respondWith(caches.match(request).then(cached => cached || fetch(request).then(response => {
    if (response.ok && url.origin === self.location.origin) {
      const copy = response.clone();
      caches.open(CACHE_NAME).then(cache => cache.put(request, copy));
    }
    return response;
  })));
});
