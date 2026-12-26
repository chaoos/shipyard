"""shipyard on a phone, signed in by a QR code (web_phones.py, js/phones.js, shipyard phone): under which address Tailscale
passes this server on, the codes that sign a phone in once, the phones signed in.

A code is in the link's fragment (…/phone#CODE): it is in no request and no log until the phone sends it back, on a tap. It is
taken from one browser, within CODE_FOR seconds, and signs nobody in by itself: whoever saw it on the screen could have
scanned it first. The phone shows a number drawn here, and is let in once that is typed where shipyard is open (the page, shipyard
phone); a phone nobody typed the number of never is. Without a code a phone can ask for a number too (the icon on a Home
Screen has a sign-in of its own and scans nothing).

A phone let in gets a key of its own (never the access token), kept here as its hash only. It has no end: it is signed out
by Remove. Whoever signs in runs commands as you all the same: a phone lost and used by another may have read the token as
well (shipyard serve --new-token: that one anew, every phone removed)."""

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
from .push import Push

CODE_FOR = 120  # s a code is good for, and then the number of the phone that scanned it
WRONG_MOST = 3  # numbers typed wrong, and the phones that wait are to begin again
BARE_MOST = 5  # phones that wait without a code, at once
COOKIE_FOR = 34560000  # s: 400 days, the most Chrome keeps a cookie; anew each time the phone opens the page (web.py)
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
    # In memory, a restart ends them: {hash of a code: {id, until, wait (the phone that sent it, one of waits), by (the phone that asked
    # for the code)}}; {hash of its secret: {number, name, had, code: whether by one, until, asked: when last, wrong: numbers, taken, key}}
    self.codes: dict[str, dict] = {}
    self.waits: dict[str, dict] = {}
    self.looked, self.looking = 0.0, threading.Lock()
    self.private: list[str] = []
    self.public: dict[str, bool] = {}
    self.used: set[int] = set()
    self.tried: dict[int, float] = {}  # {phone: when its last-seen was last written, or could not be}
    self.wrong: NoAddress | None = None  # (why Tailscale did not say)
    self.push = Push(y)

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
    x = {"id": secrets.token_hex(8), "until": now + CODE_FOR, "wait": None, "by": by}
    with self.lock:
      self.codes = {k: c for k, c in self.codes.items() if now < c["until"] + 2 * CODE_FOR}  # (one used or out of date: known a while, to say so)
      self.codes[hashed(code)] = x
    return {"code": code, "id": x["id"], "for": CODE_FOR}

  def code_state(self, cid: str) -> dict:
    """What became of a code: {state: waiting (scanned: the name of the phone that did, whose number is to be typed), used (that one
    is signed in, phone: its name), wrong (WRONG_MOST wrong numbers), gone (its time is over; or shipyard restarted)}."""
    with self.lock:
      x = next((c for c in self.codes.values() if c["id"] == cid), None)
      if x and x["wait"]:
        state = "used" if x["wait"]["key"] else self._state(x["wait"])
        return {"state": state, "scanned" if state == "waiting" else "phone": x["wait"]["name"]}  # (waiting: a page of before, open still, knows no more)
      return {"state": "waiting" if x and time.monotonic() < x["until"] else "gone"}

  # --- the phones that wait, each showing its number ---------------------------------------------
  @staticmethod
  def _state(w: dict) -> str:
    """Of one that waits: waiting, in (its key is there to be fetched), wrong, gone."""
    return "wrong" if w["wrong"] >= WRONG_MOST else "gone" if time.monotonic() >= w["until"] else "in" if w["key"] else "waiting"

  def ask_in(self, code: str | None, agent: str, had: str | None = None, touch=False) -> dict:
    """A phone asks to be signed in, by a code (which is used up by it) or without one (None): {secret (what it asks by whether it is
    in), number (what it shows, to be typed where shipyard is open), for: s}. had: the key it has already (that phone: it
    keeps it). ValueError: the code is none; too many wait."""
    now, secret = time.monotonic(), secrets.token_urlsafe(16)
    with self.lock:
      x = self.codes.get(hashed(code)) if code is not None else None
      if code is not None and (not x or x["wait"] or now >= x["until"]):
        raise ValueError("This code was used already, by this phone or another." if x and x["wait"] else "This code is too old.")
      self.waits = {k: w for k, w in self.waits.items() if now < w["until"] + CODE_FOR}  # (one that is over: known a while, to say so)
      if not x:
        bare = sorted(((w["asked"], k) for k, w in self.waits.items() if not w["code"] and self._state(w) == "waiting"))
        if len(bare) >= BARE_MOST:
          if now - bare[0][0] < 15:
            raise ValueError("Too many devices wait to be signed in. Try again in 2 minutes, or scan a QR code.")
          del self.waits[bare[0][1]]  # (its page is closed: it no longer asks)
      taken = {w["number"] for w in self.waits.values()}
      number = next(n for n in iter(lambda: f"{secrets.randbelow(10000):04}", None) if n not in taken)
      w = self.waits[hashed(secret)] = {"number": number, "name": device_name(agent, touch), "had": had, "code": bool(x), "until": now + CODE_FOR,
                                        "asked": now, "wrong": 0, "taken": False, "key": None}
      if x:
        x["wait"] = w
    return {"secret": secret, "number": number, "for": CODE_FOR}

  def waiting(self) -> list[dict]:
    """The phones whose number is to be typed: [{name}], the first that asked first."""
    with self.lock:
      return [{"name": w["name"]} for w in self.waits.values() if self._state(w) == "waiting" and not w["taken"]]

  def let_in(self, number: str) -> str:
    """The phone that shows this number, signed in from now on (it fetches its key by itself: fetch); its name. ValueError: none does;
    WRONG_MOST such, and none that waited can be let in any more."""
    typed = re.sub(r"\D", "", str(number))
    with self.lock:
      them = [w for w in self.waits.values() if self._state(w) == "waiting" and not w["taken"]]
      w = next((w for w in them if w["number"] == typed), None)
      if not them:
        raise ValueError("No phone waits any more.")
      if not w:
        for o in them:
          o["wrong"] += 1
        left = WRONG_MOST - max(o["wrong"] for o in them)
        raise ValueError(f"No phone that waits shows {typed or 'that'}: " + (f"look again ({left} {'try' if left == 1 else 'tries'} left)." if left > 0 else "begin again on the phone."))
      until, w["taken"], w["until"] = w["until"], True, time.monotonic() + 5 * CODE_FOR  # (time to fetch its key: the phone's screen may be off just now)
    try:
      key, at = w["had"], time.time()
      if not (key and self.who(key)):  # (signed in already: as it is, it must not depend on what it fetches)
        key = secrets.token_urlsafe(32)
        self.y.x("INSERT INTO phones (key, name, at, seen) VALUES (?, ?, ?, ?)", (hashed(key), w["name"], at, at))
    except BaseException:
      w["taken"], w["until"] = False, until  # (not written: to be typed again)
      raise
    w["key"] = key
    return w["name"]

  def fetch(self, secret: str) -> tuple[str, str | None]:
    """Asked by a phone that waits: (waiting, in, wrong, gone; its key once it is in: again too, if the answer was lost)."""
    with self.lock:
      w = self.waits.get(hashed(secret))
      if not w:
        return "gone", None
      w["asked"], state, key = time.monotonic(), self._state(w), w["key"]
    if state == "in" and not self.who(key):  # (removed meanwhile)
      return "gone", None
    return state, key if state == "in" else None

  # --- the phones --------------------------------------------------------------------------------
  def who(self, key: str) -> dict | None:
    """The phone with this key, signed in still; that it was seen now is written down now and then."""
    if not re.fullmatch(r"[\w-]{43}", key or ""):
      return None
    h, now = hashed(key), time.time()
    with self.y.showing():  # (each request of the phone's: it waits for no Submit under way)
      rows = self.y.rows_now("SELECT id, name, key, at, seen FROM phones WHERE key=?", (h,))
    if not rows or not hmac.compare_digest(rows[0]["key"], h):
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
    """The phones signed in, the last seen first: {id, name, at, seen, told (its notifications are on: push.py)}."""
    return [{**r, "told": bool(r["told"])} for r in self.y.rows_now(
      "SELECT id, name, at, seen, EXISTS (SELECT 1 FROM phone_push WHERE phone=phones.id) AS told FROM phones ORDER BY seen DESC, id DESC")]

  def remove(self, pid: int) -> str:
    """Sign a phone out, at once; its name."""
    rows = self.y.rows_now("SELECT name FROM phones WHERE id=?", (pid,))
    if not rows or not self.y.x("DELETE FROM phones WHERE id=?", (pid,))[1]:
      raise NotFound("No such phone: removed already")
    self.y.x("DELETE FROM phone_push WHERE phone=?", (pid,))
    with self.lock:
      self.codes = {k: c for k, c in self.codes.items() if c["by"] != pid or c["wait"]}
    return rows[0]["name"]

  def remove_all(self):
    self.y.x("DELETE FROM phone_push")
    self.y.x("DELETE FROM phones")
