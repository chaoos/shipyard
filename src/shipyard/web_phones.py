"""The web server: a phone signed in by a QR code (a part of Handler; phones.py)."""

from __future__ import annotations
import logging
from urllib.parse import urlparse

from . import qr
from .hub import LOGIN_PAGE
from .phones import KEY_FOR, PATH, NoAddress

# What a scanned code opens: nothing is signed in until the tap (what only looks at a link, a preview, uses no code up)
PHONE_PAGE = LOGIN_PAGE.partition("<body>")[0].replace("{title}", "Shipyard") + """<body><form>
<h1>Open shipyard on this phone?</h1><p id="say" role="status">It stays signed in here. Whoever has this phone can then run commands as you: remove it in shipyard on
the computer, under <b>Open on a phone</b>, when it is no longer yours.</p>
<button id="in">Open shipyard</button><noscript><p class="err">This needs JavaScript.</p></noscript></form>
<script>
const say = document.getElementById('say'), b = document.getElementById('in');
const no = t => { say.className = 'err'; say.textContent = t + ' Show a new one on the computer and scan that.'; b.hidden = true; };
if (location.hash.length < 2) no('There is no code in this address.');
addEventListener('hashchange', () => location.reload());  // (another one scanned)
document.querySelector('form').onsubmit = async e => {
  e.preventDefault(); b.disabled = true;
  try {
    const r = await fetch('/api/phone/in', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({code: location.hash.slice(1), touch: navigator.maxTouchPoints > 1})});
    if (r.ok) return location.replace('/');
    no((await r.json()).error);
  } catch { say.className = 'err'; say.textContent = 'No answer from shipyard on your computer: is Tailscale on here, is the computer awake?'; }
  b.disabled = false;
};
</script></body></html>"""


class PhoneRoutes:
  """Handler: the phones."""
  PHONE_HINT = ("<p class=\"ph\">Simplest: on the computer, press <b>Open on a phone</b> at the top of shipyard (or run <code>shipyard phone</code>) and scan "
                "the QR code. Or:</p>")

  def get_phone_page(self, arg):
    self.send_body(PHONE_PAGE.encode(), "text/html; charset=utf-8", "no-store", headers={"Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"})

  def post_phone_in(self, arg):
    """A phone sends the code it scanned: it gets a key of its own, in the cookie."""
    if not self.server.token:  # (everyone is in)
      return self.send_json({"ok": True})
    key = self.phones.sign_in(str(arg.get("code") or ""), self.headers.get("User-Agent", ""), self.cookie(), bool(arg.get("touch")))
    logging.getLogger(self.server_version).info(f"signed in by a QR code: {self.phones.who(key)['name']}")
    secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
    self.send_json({"ok": True}, headers={"Set-Cookie": f"{self.server.cookie}={key}; Path=/; HttpOnly; SameSite=Strict; Max-Age={KEY_FOR}{secure}"})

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
    """The phones signed in (here: the one that asks); code: what became of that one."""
    here = (self.phone or {}).get("id")
    out = {"phones": [{**p, "here": p["id"] == here} for p in self.phones.listed()]}
    self.send_json({**out, "code": self.phones.code_state(arg["code"])} if arg.get("code") else out)

  def post_phone_remove(self, arg, pid):
    name = self.phones.remove(int(pid))
    logging.getLogger(self.server_version).info(f"signed out: {name}")
    self.send_json({"name": name})


PHONE_PUBLIC = [
  ("GET", PATH, PhoneRoutes.get_phone_page),
  ("POST", r"/api/phone/in", PhoneRoutes.post_phone_in),
]
PHONE_ROUTES = [
  ("POST", r"/api/phone/code", PhoneRoutes.post_phone_code),
  ("GET", r"/api/phones", PhoneRoutes.get_phones),
  ("POST", r"/api/phone/(\d+)/remove", PhoneRoutes.post_phone_remove),
]
