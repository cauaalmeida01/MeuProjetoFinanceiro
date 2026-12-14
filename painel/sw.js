// Service worker do Livro-Caixa: só recebe notificações.
// De propósito, não tem "fetch" nem cache: nenhuma página nem dado financeiro fica guardado no aparelho.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = {}; }
  e.waitUntil(self.registration.showNotification(d.title || 'Livro-Caixa', {
    body: d.body || 'Abra o painel para ver.',
    tag: d.tag || 'saude',
    icon: '/icones/icone-192.png',
    data: { url: d.url || '/' },
  }));
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(janelas => {
    for (const j of janelas) if ('focus' in j) return j.focus();
    return self.clients.openWindow(e.notification.data.url);
  }));
});
