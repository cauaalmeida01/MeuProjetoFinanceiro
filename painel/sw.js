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
    const url = e.notification.data.url || '/';
    for (const j of janelas) {
      if (!('focus' in j)) continue;
      // revisão mensal: leva o app aberto direto para ela (/#revisao-AAAA-MM)
      if (url !== '/' && 'navigate' in j) return j.navigate(url).then(w => (w || j).focus());
      return j.focus();
    }
    return self.clients.openWindow(url);
  }));
});
