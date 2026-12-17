const CACHE_NAME = 'wdw-wait-tracker-v2.0.2';
const API_CACHE_NAME = 'wdw-wait-api-v2.0.2';

const SHELL_ASSETS = [
  '/',
  '/manifest.json',
  '/static/styles.css',
  '/static/themes.css',
  '/static/qr.js',
  '/static/app.js',
  '/static/icon-192.png',
  '/static/icon-512.png',
  '/static/apple-touch-icon.png',
  '/vendor/carbon-styles.min.css',
  '/vendor/carbon-charts.min.css',
  '/vendor/carbon-charts.umd.js',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) =>
      Promise.allSettled(
        SHELL_ASSETS.map((url) => cache.add(url).catch(() => null))
      )
    )
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key !== CACHE_NAME && key !== API_CACHE_NAME)
          .map((key) => caches.delete(key))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never intercept SSE streams or zip backups/exports
  if (
    url.pathname === '/api/events' ||
    url.pathname === '/api/backup' ||
    url.pathname === '/api/export'
  ) {
    return;
  }

  // Network-first for /api/state and /api/parks/*/pulse so offline queues still show last known waits
  if (url.pathname === '/api/state' || url.pathname.startsWith('/api/parks/')) {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(API_CACHE_NAME).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(async () => {
          const cached = await caches.match(request);
          return cached || Response.error();
        })
    );
    return;
  }

  // Other API endpoints: network-only
  if (url.pathname.startsWith('/api/')) return;

  // App shell & static/vendor assets: stale-while-revalidate with offline fallback
  event.respondWith(
    caches.match(request).then((cached) => {
      const networkFetch = fetch(request)
        .then((response) => {
          if (response.ok || response.type === 'opaqueredirect') {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(() => cached);

      return cached || networkFetch;
    })
  );
});
