"""The page as an app: opened by the icon that Add to Home Screen makes (or a browser's Install), in a window of its own. What
the browser reads of it (the manifest, its icons), and the service worker that shows a page of shipyard's when the computer cannot be reached,
in place of the browser's error, which has no way back there (js/lib/phone.js isApp, js/homeapp.js, css/phone.css [data-app]).

All of it is answered without the token: the browser asks for a manifest without the cookie; there is nothing of yours in it."""

from __future__ import annotations
import json
import re

from .common import HUB_DIR
from .hub import LOGIN_PAGE, NotFound, body_etag
from .phones import PATH

GREEN, BEHIND = "#1f7a6b", "#f7f7f5"  # (the icon's; the page's own behind it, till it is drawn)
APP_ICONS = {n: HUB_DIR / f"app_icon_{n}.png" for n in ("180", "192", "512")}  # (square, no corner left open: the phone rounds them)
MANIFEST = {
  "id": "/", "name": "Shipyard", "short_name": "Shipyard", "description": "Builds and measurements on your machines",
  "start_url": "/", "scope": "/", "display": "standalone", "background_color": BEHIND, "theme_color": GREEN,
  "icons": [{"src": f"/app-icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": p} for n in ("192", "512") for p in ("any", "maskable")],
}

# In place of the page when it does not come; it tries again by itself. {{status}}: what was answered for the page, 0 for nothing (Tailscale
# answers for a server that is not there). In the theme chosen (js/theme0.js)
HEAD = LOGIN_PAGE.partition("</style>")[0].replace("{title}", "Shipyard")
LIGHT, DARK = re.findall(r":root \{[^}]*?(--[^}]*)\}", HEAD)
AWAY_PAGE = HEAD + """:root[data-theme=light] { color-scheme: light; """ + LIGHT + """} :root[data-theme=dark] { color-scheme: dark; """ + DARK + """}
</style><script>try { const t = localStorage.getItem('shipyard.theme'); if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; } catch { }</script></head><body><form>
<h1>Cannot reach shipyard</h1><p id="why"></p><button id="again">Try again</button><p id="say" role="status" style="margin: 12px 0 0">Trying again by itself…</p></form>
<script>
const b = document.getElementById('again'), say = document.getElementById('say'), bar = document.createElement('meta');
bar.name = 'theme-color'; bar.content = getComputedStyle(document.body).backgroundColor; document.head.append(bar);
function why(status) {
  document.getElementById('why').textContent = status === 403 ? 'Your computer answers, but shipyard refuses this address. Run there: shipyard phone (it says why).'
    : status ? 'Your computer answers, but shipyard is not running on it. Start it there: shipyard serve'
    : 'Is Tailscale switched on on this device? Is the computer awake, with shipyard serve running?';
}
why({{status}});
let asking = false, told = false;
async function look(tapped) {
  if (tapped) { told = b.disabled = true; say.textContent = 'Trying…'; }  // (one under way already: its answer)
  if (asking || document.hidden) return;
  asking = true;
  const c = new AbortController(), late = setTimeout(() => c.abort(), 5000);
  let r = null;
  try { r = await fetch('/icon.png', {cache: 'no-store', signal: c.signal}); } catch { }
  clearTimeout(late); asking = false;
  if (r && r.ok) return location.reload();
  why(r ? r.status : 0);
  if (told) say.textContent = 'No answer yet. Trying again by itself…';
  told = b.disabled = false;
}
document.querySelector('form').onsubmit = e => { e.preventDefault(); look(true); };
setInterval(look, 4000, false);
document.addEventListener('visibilitychange', () => look(false));
addEventListener('online', () => look(false));
</script></body></html>"""

# Only the two pages themselves go through it, never their data, a log or a download; nothing is kept but the page above. Woken by a
# signal (push.py), it asks what is new and says it: 4 s at most (an iPhone ends it after 10), and something each time (one that wakes
# it three times for nothing is allowed no more). An iPhone does not replace one of the same tag, so each has a tag of
# its own and the older ones of the same thing (data.tag) are closed. Which there are is asked before the new ones are shown, never
# after: Chrome loses one that is just being shown when it is asked for them, and closing one takes a new one of its tag along
WORKER = """// The service worker of shipyard as an app (web_app.py)
const AWAY = %s, PAGES = ['/', %s], LATE = 8000;
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', ev => ev.waitUntil(self.clients.claim()));
self.addEventListener('fetch', ev => {
  if (ev.request.mode === 'navigate' && ev.request.method === 'GET' && PAGES.includes(new URL(ev.request.url).pathname)) ev.respondWith(page(ev.request));
});
async function page(request) {
  let r = null;
  try { r = await Promise.race([fetch(request), new Promise(done => setTimeout(done, LATE, null))]); } catch { }
  if (r && ![403, 502, 503, 504].includes(r.status)) return r;
  return new Response(AWAY.replace('{{status}}', String(r ? r.status : 0)), {status: 503, headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}});
}
async function ask(path, body, ms) {
  const c = new AbortController(), late = setTimeout(() => c.abort(), ms);
  try {
    const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body), signal: c.signal});
    return r.ok ? await r.json() : {status: r.status};
  } catch { return null; } finally { clearTimeout(late); }
}
const soon = (p, ms) => Promise.race([p, new Promise(done => setTimeout(done, ms, null))]).catch(() => null);
let last = 0;
// came: when the signal did
async function news(came) {
  const before = soon(self.registration.getNotifications(), 1000);
  const a = await ask('/api/push/news', {}, Math.max(1000, 4000 - (Date.now() - came))), out = !!a && (a.off || a.status === 401), old = await before || [];
  const notes = a && a.notes && a.notes.length ? a.notes : [{title: 'Shipyard', tag: 'shipyard-away', href: '#/activity', body: out ? 'This phone is signed out, or its notifications are off: open shipyard to switch them on.'
    : a ? 'Something is new. Open shipyard to see it.' : 'Something is new. Your computer could not be asked what: is Tailscale on here?'}];
  for (const n of notes) {
    last = Math.max(Date.now(), last + 1);
    await self.registration.showNotification(n.title, {body: n.body, tag: `${n.tag}-${last}`, icon: '/app-icon-192.png', silent: !!a && !!a.quiet, data: {href: n.href, tag: n.tag}}).catch(() => null);
  }
  for (const o of old) if (out && !a.off || ['shipyard-away', ...notes.map(n => n.tag)].includes((o.data || {}).tag)) o.close();  // (signed out: those with what they are about too)
  if (out) await soon(self.registration.pushManager.getSubscription().then(s => s && s.unsubscribe()), 2000);
  if (a && a.upto && !a.quiet) await ask('/api/push/told', {upto: a.upto}, 3000);
}
let turn = Promise.resolve();  // (one after the other: two at once would each show what is new)
self.addEventListener('push', ev => { const came = Date.now(); ev.waitUntil(turn = turn.catch(() => null).then(() => news(came))); });
self.addEventListener('notificationclick', ev => {
  const href = (ev.notification.data || {}).href || '#/activity';
  ev.notification.close();
  ev.waitUntil(Promise.all([tapped(href), open('/' + href)]));
});
// (kept for the page as well: an iPhone may open the app where it starts, not at this address: js/push.js)
const tapped = (href, at = Date.now()) => caches.open('shipyard-tap').then(c => c.put('/tap', new Response(JSON.stringify({href, at})))).catch(() => null);
async function open(url) {
  const [w] = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
  if (w) {
    const front = w.focus().catch(() => null), there = await w.navigate(url).catch(() => null);  // (its hash alone changes: what is not saved is asked about: js/nav.js)
    await front;
    if (there) return;
  }
  return self.clients.openWindow(url);
}
// (another address, by the browser's own doing; an iPhone tells of none: js/push.js looks each time the app is opened)
self.addEventListener('pushsubscriptionchange', ev => ev.waitUntil((async () => {
  const s = ev.newSubscription || ev.oldSubscription && await self.registration.pushManager.subscribe(ev.oldSubscription.options);
  if (s) await ask('/api/push/on', {endpoint: s.endpoint, again: true}, 5000);
})().catch(() => null)));
""" % (json.dumps(AWAY_PAGE), json.dumps(PATH))


class AppRoutes:
  """Handler: what makes an app of the page."""

  def get_manifest(self, arg):
    data = json.dumps(MANIFEST).encode()
    self.send_body(data, "application/manifest+json", "no-cache", etag=body_etag(data))

  def get_worker(self, arg):
    data = WORKER.encode()
    self.send_body(data, "application/javascript", "no-cache", etag=body_etag(data))

  def get_app_icon(self, arg, size):
    if size not in APP_ICONS:
      raise NotFound(f"No icon of {size} px")
    self.send_path(APP_ICONS[size], "image/png")


APP_PUBLIC = [
  ("GET", r"/manifest\.webmanifest", AppRoutes.get_manifest),
  ("GET", r"/sw\.js", AppRoutes.get_worker),
  ("GET", r"/app-icon-(\d+)\.png", AppRoutes.get_app_icon),
]
