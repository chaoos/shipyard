"""The web server: a phone signed in by a QR code (a part of Handler; phones.py)."""

from __future__ import annotations
import logging
from urllib.parse import urlparse

from . import qr
from .hub import LOGIN_PAGE
from .phones import COOKIE_FOR, PATH, NoAddress

# What a scanned code opens: nothing is asked for until the tap (what only looks at a link, a preview, uses no code up); then
# the number, till it was typed on the computer. Without a code the number at once. Loaded again it goes on (sessionStorage)
PHONE_PAGE = LOGIN_PAGE.partition("</style>")[0].replace("{title}", "Shipyard") + """
#num { font: 600 44px/1.2 ui-monospace, Menlo, monospace; letter-spacing: .18em; margin: 4px 0 14px; color: var(--fg); user-select: all; } [hidden] { display: none; }
</style></head><body><form>
<h1>Open shipyard on this phone?</h1><p id="num" hidden></p><p id="say" role="status">It stays signed in until you remove it, in shipyard on the computer, under <b>Open on a phone</b>.
Whoever has this phone can then run commands as you.</p>
<button id="in">Open shipyard</button><noscript><p class="err">This needs JavaScript.</p></noscript></form>
<script>
const $ = q => document.querySelector(q), say = $('#say'), b = $('#in'), num = $('#num'), code = location.hash.slice(1), KEPT = 'shipyard-phone';
const TYPE = 'Type this number on the computer: in shipyard under Open on a phone, or where shipyard phone runs. (No field for it there: reload that page.) This page then opens shipyard by itself.';
const LOST = 'No answer from shipyard on your computer: is Tailscale on here, is the computer awake?';
let w = null, timer = 0, asking = false;
const keep = x => { try { x ? sessionStorage.setItem(KEPT, JSON.stringify(x)) : sessionStorage.removeItem(KEPT); } catch {} };  // (a browser that keeps none: without)
const tell = (t, err) => { if (say.textContent !== t) say.textContent = t; say.className = err ? 'err' : ''; };
function over(t) {
  w = null; keep(null); num.hidden = true; b.disabled = false;
  $('h1').textContent = 'Not signed in';
  tell(t + (code ? ' Show a new code on the computer and scan that.' : ''), true);
  b.hidden = !!code; b.textContent = 'Show a new number';
}
async function post(path, body) {
  const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body), signal: AbortSignal.timeout?.(10000)});
  const j = await r.json();
  return r.status >= 500 ? Promise.reject() : r.ok ? j : {error: j.error};
}
function show() {
  $('h1').textContent = 'The number of this phone'; num.textContent = w.number; num.hidden = false; b.hidden = true; tell(TYPE); look();
}
async function look() {
  clearTimeout(timer);
  if (!w || asking) return;
  asking = true;
  let a = null;
  try { a = await post('/api/phone/wait', {secret: w.secret}); } catch {}
  asking = false;
  if (a && a.state === 'in') { keep(null); return location.replace('/'); }
  if (a && a.state !== 'waiting') return over(a.state === 'wrong' ? 'A wrong number was typed too often.' : a.error || 'Its time is over.');
  tell(a ? TYPE : LOST, !a);
  timer = setTimeout(look, 1200);
}
async function ask() {
  b.disabled = true;
  try {
    const a = await post('/api/phone/in', {...(code && {code}), touch: navigator.maxTouchPoints > 1});
    if (a.error) return over(a.error);
    if (a.ok) return location.replace('/');
    w = {...a, code}; keep(w); show();
  } catch { tell(LOST, true); b.hidden = false; }
  b.disabled = false;
}
$('form').onsubmit = e => { e.preventDefault(); ask(); };
addEventListener('hashchange', () => location.reload());  // (another one scanned)
document.addEventListener('visibilitychange', () => { if (!document.hidden) look(); });
try { w = JSON.parse(sessionStorage.getItem(KEPT)); } catch {}
if (w && w.code === code) show(); else { w = null; if (!code) { b.textContent = 'Show the number'; ask(); } }
</script></body></html>"""


class PhoneRoutes:
  """Handler: the phones."""
  PHONE_HINT = ("<p class=\"ph\">Simplest: <a href=\"/phone\">show a number here</a> and type it on the computer, under <b>Open on a phone</b> at the top of "
                "shipyard (or run <code>shipyard phone</code>). Or scan the QR code there. Or:</p>")

  def phone_cookie(self, key) -> dict:
    """The header that keeps a phone's key in its browser."""
    secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
    return {"Set-Cookie": f"{self.server.cookie}={key}; Path=/; HttpOnly; SameSite=Strict; Max-Age={COOKIE_FOR}{secure}"}

  def get_phone_page(self, arg):
    self.send_body(PHONE_PAGE.encode(), "text/html; charset=utf-8", "no-store", headers={"Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"})

  def post_phone_in(self, arg):
    """A phone sends the code it scanned, or asks without one: {secret, number, for}, the number to be typed on the computer."""
    if not self.server.token:  # (everyone is in)
      return self.send_json({"ok": True})
    code = str(arg["code"]) if "code" in arg else None
    self.send_json(self.phones.ask_in(code, self.headers.get("User-Agent", ""), self.cookie(), bool(arg.get("touch"))))

  def post_phone_wait(self, arg):
    """Whether the phone with this secret is let in: {state: waiting, in, wrong, gone}; in: its key, in the cookie."""
    state, key = self.phones.fetch(str(arg.get("secret") or ""))
    self.send_json({"state": state}, headers=self.phone_cookie(key) if key else None)

  def post_phone_number(self, arg):
    """The number a phone shows, typed on the computer: that one is let in."""
    name = self.phones.let_in(str(arg.get("number") or ""))
    logging.getLogger(self.server_version).info(f"signed in by its number: {name}")
    self.send_json({"name": name})

  def post_phone_code(self, arg):
    """A new code and its link, drawn: {url, svg, id, for: s}; without a token the address alone (id None). No address a phone
    could open: {why, command}."""
    try:
      url = self.phones.address()
    except NoAddress as e:
      return self.send_json({"why": str(e), "command": e.command})
    if not self.server.token and urlparse(url).hostname not in self.server.allowed_hosts:
      return self.send_json({"why": "shipyard runs without a token (--no-token): whoever opens it would be in, so it is not passed on to other devices. "
                                    "Start it with one:", "command": "shipyard serve" + (f" -p {self.phones.port}" if self.phones.port != 8766 else "")})
    c = {"id": None, "for": None}
    if self.server.token:
      c = self.phones.new_code((self.phone or {}).get("id"))
      url += f"{PATH}#{c.pop('code')}"
    self.send_json({"url": url, "svg": qr.svg(url), **c})

  def get_phones(self, arg):
    """The phones signed in (here: the one that asks), those that wait for their number to be typed; code: what became of that one."""
    here = (self.phone or {}).get("id")
    out = {"phones": [{**p, "here": p["id"] == here} for p in self.phones.listed()], "waiting": self.phones.waiting()}
    self.send_json({**out, "code": self.phones.code_state(arg["code"])} if arg.get("code") else out)

  def post_phone_remove(self, arg, pid):
    name = self.phones.remove(int(pid))
    logging.getLogger(self.server_version).info(f"signed out: {name}")
    self.send_json({"name": name})


PHONE_PUBLIC = [
  ("GET", PATH, PhoneRoutes.get_phone_page),
  ("POST", r"/api/phone/in", PhoneRoutes.post_phone_in),
  ("POST", r"/api/phone/wait", PhoneRoutes.post_phone_wait),
]
PHONE_ROUTES = [
  ("POST", r"/api/phone/code", PhoneRoutes.post_phone_code),
  ("POST", r"/api/phone/number", PhoneRoutes.post_phone_number),
  ("GET", r"/api/phones", PhoneRoutes.get_phones),
  ("POST", r"/api/phone/(\d+)/remove", PhoneRoutes.post_phone_remove),
]
