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

# Only the two pages themselves go through it, never their data, a log or a download; nothing is kept but the page above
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
