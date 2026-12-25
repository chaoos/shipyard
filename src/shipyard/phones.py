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
import sqlite3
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


def device_name(agent: str, touch=False) -> str:
  """A phone by its browser's User-Agent: 'iPhone, Safari'; touch: it has a touch screen (a Mac has none: an iPad says it is one)."""
  kind = next((name for word, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone" if "Mobile" in agent else "Android tablet"),
                                       ("Macintosh", "iPad" if touch else "Mac"), ("Windows", "Windows computer"), ("Linux", "Linux computer")) if word in agent), "Unknown device")
  browser = next((name for word, name in (("FxiOS", "Firefox"), ("Firefox", "Firefox"), ("CriOS", "Chrome"), ("EdgiOS", "Edge"), ("Edg", "Edge"),
                                          ("SamsungBrowser", "Samsung Internet"), ("OPR", "Opera"), ("Chrome", "Chrome"), ("Safari", "Safari")) if word in agent), "")
  return f"{kind}, {browser}" if browser else kind


def leads_here(to, port: int, schemes=("http",)) -> bool:
  """Whether what Tailscale passes an address on to ('http://127.0.0.1:8766') is this port here."""
  try:
    u = urlparse(str(to or ""))
    return u.scheme in schemes and u.hostname in LOOPBACK and (u.port or 80) == port
  except ValueError:  # (its port: no number)
    return False


def served(status: dict, port: int) -> tuple[list[str], dict[str, bool], set[int]]:
  """Of `tailscale serve status --json`: the addresses that pass / on to this port here (a Service's own name first, https
  before http); those open to the whole internet (Funnel) that lead here in any way: {address: whether as those do}; the ports in
  use on this computer's own name."""
  private, public, own = [], {}, [status, *(status.get("Foreground") or {}).values()]
  funnel = {at for x in own for at, on in (x.get("AllowFunnel") or {}).items() if on}
  used = {int(p) for x in own for p in (x.get("TCP") or {}) if str(p).isdigit()}
  for x in [*(status.get("Services") or {}).values(), *own]:
    tcp = x.get("TCP") or {}

    def url(at):
      host, _, p = at.rpartition(":")
      https = bool((tcp.get(p) or {}).get("HTTPS"))
      return f"http{'s' if https else ''}://{host}" + ("" if p == ("443" if https else "80") else f":{p}")
    for at, web in (x.get("Web") or {}).items():
      to = {path: (h or {}).get("Proxy") for path, h in (web.get("Handlers") or {}).items()}
      whole = leads_here(to.get("/"), port) and urlparse(to["/"]).path in ("", "/")
      if at in funnel:
        if any(leads_here(t, port, ("http", "https", "https+insecure")) for t in to.values()):
          public[url(at)] = whole
      elif whole and url(at) not in private:
        private.append(url(at))
    for at in funnel:
      if leads_here("tcp://" + str((tcp.get(at.rpartition(":")[2]) or {}).get("TCPForward") or ""), port, ("tcp",)):
        public.setdefault("https://" + at, False)
  return sorted(private, key=lambda u: not u.startswith("https:")), public, used


def serve_command(port: int, used: set[int]) -> str:
  """What passes shipyard on, on a port that is free (443 else: what is there now would be replaced)."""
  free = next(p for p in (443, 8443, 10000, *range(8444, 9000)) if p not in used)
  return "tailscale serve --bg " + (f"--https={free} " if free != 443 else "") + str(port)


class Phones:
  """The phones of a server (y: its Yard, port: where it listens)."""

  def __init__(self, y, port: int):
    self.y, self.port, self.lock = y, port, threading.Lock()
    self.codes: dict[str, dict] = {}  # {hash of a code: {id, until, phone (the one it signed in), by (the one that asked for it)}}, in memory: a restart ends them
    self.looked, self.looking = 0.0, threading.Lock()
    self.private: list[str] = []
    self.public: dict[str, bool] = {}
    self.used: set[int] = set()
    self.tried: dict[int, float] = {}  # {phone: when its last-seen was last written, or could not be}
    self.wrong: NoAddress | None = None  # (why Tailscale did not say)

  # --- the address -------------------------------------------------------------------------------
  def look(self, max_age: float = 0):
    """Ask Tailscale under which addresses it passes this server on, unless it was asked max_age seconds ago or less."""
    with self.looking:
      if self.looked and time.monotonic() - self.looked <= max_age:
        return
      wrong = None  # (it does not say, or not in time: the addresses as it last did)
      try:
        r = subprocess.run(["tailscale", "serve", "status", "--json"], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        if r.returncode:
          wrong = NoAddress("Tailscale on this computer does not answer: " + ((r.stderr or r.stdout).strip().splitlines() or [f"exit {r.returncode}"])[-1], "tailscale up")
        else:
          self.private, self.public, self.used = served(json.loads(r.stdout or "{}") or {}, self.port)
      except FileNotFoundError:
        wrong = NoAddress("Tailscale is not installed on this computer. It is what lets your phone, and nobody else, reach shipyard: "
                          "install it here and on the phone (tailscale.com/download), with the same account.")
      except subprocess.TimeoutExpired:
        wrong = NoAddress("Tailscale on this computer does not answer (no word in 5 s).")
      except (OSError, ValueError, AttributeError, TypeError) as e:
        wrong = NoAddress(f"What Tailscale said of its addresses is not understood: {e}")
      self.wrong, self.looked = wrong, time.monotonic()

  def takes(self, host: str) -> bool:
    """Whether a Host header is a name under which Tailscale passes this server on to your devices alone."""
    self.look(LOOK_AGAIN)
    return host in {urlparse(u).hostname for u in self.private} - {urlparse(u).hostname for u in self.public}

  def address(self) -> str:
    """The address a phone opens, as of now; NoAddress: why there is none."""
    self.look()
    private, public, used, wrong = self.private, self.public, self.used, self.wrong
    if wrong:
      raise wrong.with_traceback(None)
    names = {urlparse(u).hostname for u in public}
    if ok := [u for u in private if urlparse(u).hostname not in names]:
      return ok[0]
    if public:
      open_, whole = next(iter(public.items()))
      p = urlparse(open_).port or 443
      raise NoAddress(f"{open_} is open to the whole internet (Tailscale Funnel), and shipyard runs commands as you: no code for it. "
                      + ("Pass it on to your own devices only:" if whole else "Take shipyard out of the Funnel first (tailscale funnel status)."),
                      f"tailscale funnel --https={p} off && {serve_command(self.port, used - {p})}" if whole else None)
    raise NoAddress("Tailscale does not pass shipyard on to your other devices yet. Run this once on this computer (it stays on):",
                    serve_command(self.port, used))

  # --- the codes ---------------------------------------------------------------------------------
  def new_code(self, by: int | None = None) -> dict:
    """A code (by: the phone that asks for it, removed: its codes too): {code, id (what it is asked after by), for: s it is good for}. One made just before stays good for its time."""
    code, now = secrets.token_urlsafe(16), time.monotonic()
    x = {"id": secrets.token_hex(8), "until": now + CODE_FOR, "phone": None, "by": by}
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

  def sign_in(self, code: str, agent: str, had: str | None = None, touch=False) -> str:
    """The key of the phone that sends a code (once, in its time), under which it is signed in from now on. had: the key it
    has already (that phone, with a new key). ValueError: the code is none."""
    now = time.monotonic()
    with self.lock:
      x = self.codes.get(hashed(code))
      if not x or x["phone"] or now >= x["until"]:
        raise ValueError("This code was used already." if x and x["phone"] else "This code is too old.")
      x["phone"] = name = device_name(agent, touch)  # (used: whatever comes)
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
    pid = rows[0]["id"]
    if now > max(rows[0]["seen"], self.tried.get(pid, 0)) + SEEN_EVERY and self.y.lock.acquire(blocking=False):  # (busy: with its next request)
      try:
        self.tried[pid] = now
        self.y.x("UPDATE phones SET seen=? WHERE id=?", (now, pid))
      except sqlite3.Error:  # (another process writes, no room: only a note, the phone is let in all the same)
        pass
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
    with self.lock:
      self.codes = {k: c for k, c in self.codes.items() if c["by"] != pid or c["phone"]}
    return rows[0]["name"]

  def remove_all(self):
    self.y.x("DELETE FROM phones")
