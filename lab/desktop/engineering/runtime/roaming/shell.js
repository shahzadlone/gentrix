// Never cache a receipt, policy response or write. No background sync.
const shell = 'field-post-1';
self.addEventListener('install', event => {
  event.waitUntil(caches.open(shell).then(cache => cache.add('/')));
});
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.mode === 'navigate' && request.url === self.registration.scope) {
    event.respondWith(caches.open(shell).then(cache => cache.match('/')));
  }
});
