"""shipyard on a phone, signed in by a QR code (web_phones.py, js/phones.js, shipyard phone): under which address Tailscale
passes this server on, the codes that sign a phone in once, the phones signed in.

A code is in the link's fragment (…/phone#CODE): it is in no request and no log until the phone sends it back, on a tap. It
signs in one browser, within CODE_FOR seconds. That one gets a key of its own (never the access token), kept here as its
hash only; removed, it is signed out. Whoever signs in runs commands as you all the same: a phone lost and used by another
may have read the token as well (shipyard serve --new-token: that one anew, every phone removed)."""

from __future__ import annotations
import hashlib
import hmac
import json
import re
import secrets
import subprocess
import threading
import time
from urllib.parse import urlparse

from .hub import LOOPBACK, NotFound

CODE_FOR = 120  # s a code is good for
KEY_FOR = 31536000  # s a phone stays signed in (as the token's cookie)
LOOK_AGAIN = 60  # s until Tailscale is asked again under which addresses it passes this server on
SEEN_EVERY = 600  # s: when a phone was last seen, written down at most so often
PATH = "/phone"  # (the page a code opens)


class NoAddress(ValueError):
  """No address a phone could open: why, and the command that puts it right (None: none)."""

  def __init__(self, why, command=None):
    super().__init__(why)
    self.command = command


def hashed(secret: str) -> str:
  return hashlib.sha256(secret.encode()).hexdigest()


def device_name(agent: str) -> str:
  """A phone by its browser's User-Agent: 'iPhone, Safari'."""
  kind = next((name for word, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone" if "Mobile" in agent else "Android tablet"),
                                       ("Macintosh", "Mac"), ("Windows", "Windows computer"), ("Linux", "Linux computer")) if word in agent), "Unknown device")
  browser = next((name for word, name in (("FxiOS", "Firefox"), ("Firefox", "Firefox"), ("CriOS", "Chrome"), ("EdgiOS", "Edge"), ("Edg", "Edge"),
                                          ("SamsungBrowser", "Samsung Internet"), ("OPR", "Opera"), ("Chrome", "Chrome"), ("Safari", "Safari")) if word in agent), "")
  return f"{kind}, {browser}" if browser else kind


def served(status: dict, port: int) -> tuple[list[str], list[str]]:
  """(The addresses of `tailscale serve status --json` that pass / on to this port here, those of them open to the whole
  internet: Funnel). A Service's own name first, then https before http."""
  private, public = [], []
  own = [status, *(status.get("Foreground") or {}).values()]
  parts = [*(status.get("Services") or {}).values(), *own]
  funnel = {at for x in own for at, on in (x.get("AllowFunnel") or {}).items() if on}
  for x in parts:
    for at, web in (x.get("Web") or {}).items():
      to = urlparse(str(((web.get("Handlers") or {}).get("/") or {}).get("Proxy") or ""))
      try:
        there = to.scheme == "http" and to.hostname in LOOPBACK and (to.port or 80) == port and to.path in ("", "/")
      except ValueError:  # (its port: no number)
        there = False
      if not there:
        continue
      host, _, p = at.rpartition(":")
      https = bool(((x.get("TCP") or {}).get(p) or {}).get("HTTPS"))
      url = f"http{'s' if https else ''}://{host}" + ("" if p == ("443" if https else "80") else f":{p}")
      into = public if at in funnel else private
      if url not in into:
        into.append(url)
  return sorted(private, key=lambda u: not u.startswith("https:")), public


class Phones:
  """The phones of a server (y: its Yard, port: where it listens)."""

  def __init__(self, y, port: int):
    self.y, self.port, self.lock = y, port, threading.Lock()
    self.codes: dict[str, dict] = {}  # {hash of a code: {id, until, phone (the one it signed in)}}, in memory: a restart ends them
    self.looked, self.looking = 0.0, threading.Lock()
    self.private: list[str] = []
    self.public: list[str] = []
    self.wrong: NoAddress | None = None  # (why Tailscale did not say)

  # --- the address -------------------------------------------------------------------------------
  def look(self, max_age: float = 0):
    """Ask Tailscale under which addresses it passes this server on, unless it was asked max_age seconds ago or less."""
    with self.looking:
      if self.looked and time.monotonic() - self.looked <= max_age:
        return
      private, public, wrong = [], [], None  # (it does not say: none taken)
      try:
        r = subprocess.run(["tailscale", "serve", "status", "--json"], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        if r.returncode:
          wrong = NoAddress("Tailscale on this computer does not answer: " + ((r.stderr or r.stdout).strip().splitlines() or [f"exit {r.returncode}"])[-1], "tailscale up")
        else:
          private, public = served(json.loads(r.stdout or "{}") or {}, self.port)
      except FileNotFoundError:
        wrong = NoAddress("Tailscale is not installed on this computer. It is what lets your phone, and nobody else, reach shipyard: "
                          "install it here and on the phone (tailscale.com/download), with the same account.")
      except subprocess.TimeoutExpired:
        wrong = NoAddress("Tailscale on this computer does not answer (no word in 5 s).")
      except (OSError, ValueError, AttributeError, TypeError) as e:
        wrong = NoAddress(f"What Tailscale said of its addresses is not understood: {e}")
      self.private, self.public, self.wrong, self.looked = private, public, wrong, time.monotonic()

  def takes(self, host: str) -> bool:
    """Whether a Host header is a name under which Tailscale passes this server on to your devices alone."""
    self.look(LOOK_AGAIN)
    return host in {urlparse(u).hostname for u in self.private} - {urlparse(u).hostname for u in self.public}

  def address(self) -> str:
    """The address a phone opens, as of now; NoAddress: why there is none."""
    self.look()
    names = {urlparse(u).hostname for u in self.public}
    if ok := [u for u in self.private if urlparse(u).hostname not in names]:
      return ok[0]
    if self.wrong:
      raise self.wrong
    if self.public:
      raise NoAddress(f"{self.public[0]} is open to the whole internet (Tailscale Funnel), and shipyard runs commands as you: no code for it. "
                      "Pass it on to your own devices only:", f"tailscale funnel --https={urlparse(self.public[0]).port or 443} off && tailscale serve --bg {self.port}")
    raise NoAddress("Tailscale does not pass shipyard on to your other devices yet. Run this once on this computer (it stays on):",
                    f"tailscale serve --bg {self.port}")

  # --- the codes ---------------------------------------------------------------------------------
  def new_code(self) -> dict:
    """A code: {code, id (what it is asked after by), for: s it is good for}. One made just before stays good for its time."""
    code, now = secrets.token_urlsafe(16), time.monotonic()
    x = {"id": secrets.token_hex(8), "until": now + CODE_FOR, "phone": None}
    with self.lock:
      self.codes = {k: c for k, c in self.codes.items() if now < c["until"] + CODE_FOR}  # (one used or out of date: known a while, to say so)
      self.codes[hashed(code)] = x
    return {"code": code, "id": x["id"], "for": CODE_FOR}

  def code_state(self, cid: str) -> dict:
    """What became of a code: {state: waiting, used, gone (its time is over; or shipyard restarted), phone: its name}."""
    with self.lock:
      x = next((dict(c) for c in self.codes.values() if c["id"] == cid), None)
    if x and x["phone"]:
      return {"state": "used", "phone": x["phone"]}
    return {"state": "waiting" if x and time.monotonic() < x["until"] else "gone"}

  def sign_in(self, code: str, agent: str, had: str | None = None) -> str:
    """The key of the phone that sends a code (once, in its time), under which it is signed in from now on. had: the key it
    has already (that phone, with a new key). ValueError: the code is none."""
    now = time.monotonic()
    with self.lock:
      x = self.codes.get(hashed(code))
      if not x or x["phone"] or now >= x["until"]:
        raise ValueError("This code was used already." if x and x["phone"] else "This code is too old.")
      x["phone"] = name = device_name(agent)  # (used: whatever comes)
    key, now = secrets.token_urlsafe(32), time.time()
    was = self.who(had) if had else None
    if was and self.y.x("UPDATE phones SET key=?, name=?, at=?, seen=? WHERE id=?", (hashed(key), name, now, now, was["id"]))[1]:
      return key
    self.y.x("INSERT INTO phones (key, name, at, seen) VALUES (?, ?, ?, ?)", (hashed(key), name, now, now))
    return key

  # --- the phones --------------------------------------------------------------------------------
  def who(self, key: str) -> dict | None:
    """The phone with this key, signed in still; that it was seen now is written down now and then."""
    if not re.fullmatch(r"[\w-]{43}", key or ""):
      return None
    h, now = hashed(key), time.time()
    with self.y.showing():  # (each request of the phone's: it waits for no Submit under way)
      rows = self.y.rows_now("SELECT id, name, key, at, seen FROM phones WHERE key=?", (h,))
    if not rows or not hmac.compare_digest(rows[0]["key"], h) or now > rows[0]["at"] + KEY_FOR:
      return None
    if now > rows[0]["seen"] + SEEN_EVERY and self.y.lock.acquire(blocking=False):  # (busy: with its next request)
      try:
        self.y.x("UPDATE phones SET seen=? WHERE id=?", (now, rows[0]["id"]))
      finally:
        self.y.lock.release()
    return {"id": rows[0]["id"], "name": rows[0]["name"]}

  def there(self, pid: int) -> bool:
    with self.y.showing():
      return bool(self.y.rows_now("SELECT 1 FROM phones WHERE id=?", (pid,)))

  def listed(self) -> list[dict]:
    """The phones signed in, the last seen first: {id, name, at, seen}."""
    return self.y.rows_now("SELECT id, name, at, seen FROM phones WHERE at>? ORDER BY seen DESC, id DESC", (time.time() - KEY_FOR,))

  def remove(self, pid: int) -> str:
    """Sign a phone out, at once; its name."""
    rows = self.y.rows_now("SELECT name FROM phones WHERE id=?", (pid,))
    if not rows or not self.y.x("DELETE FROM phones WHERE id=?", (pid,))[1]:
      raise NotFound("No such phone: removed already")
    return rows[0]["name"]

  def remove_all(self):
    self.y.x("DELETE FROM phones")
