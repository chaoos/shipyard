"""Notifications on a phone, also with shipyard closed there (web_push.py, js/push.js, the worker in web_app.py): the signal that wakes it once there is
something new (news.py) of what it wants to be told.

The signal goes by the push service of the phone's browser (Apple's for an iPhone, Google's for Chrome), which every such
notification has to pass. It is empty: that service learns when there was one and for which phone, nothing of what it is about. The
phone, woken, asks this server by itself what is new (as it opens the page: by Tailscale, with its key).

How far each phone was told is written down (phone_push), so one that was off, or a restart, misses nothing."""

from __future__ import annotations
import base64
import http.client
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from .common import log
from .news import KEPT, TITLE, News, as_shown, choice_of

EVERY = 3  # s between two looks into the log
AGAIN = (30, 60, 300, 900, 3600)  # s until a signal the push service did not take is tried again
AWAY = 60  # s until one is that did not reach it (no network)
# The push services of the browsers: nothing is sent elsewhere, whatever address a page gives
SERVICES = re.compile(r"(?:[\w-]+\.)*push\.apple\.com|fcm\.googleapis\.com|jmt17\.google\.com|(?:[\w-]+\.)*push\.services\.mozilla\.com|(?:[\w-]+\.)*notify\.windows\.com")
CONTACT = "https://example.com"  # (whom the push service could write to: nobody is named)
TOKEN_FOR = 43200  # s a signature is good for (24 h at most)

TRY = {"title": TITLE, "body": "Notifications are on: what is done or failed is said here.", "href": "#/activity"}


class NoPush(ValueError):
  """Why there are no notifications here."""


class Refused(Exception):
  """The push service did not take a signal; gone: this phone's address is no more; later: s until it may be tried again; away: it was not
  reached."""

  def __init__(self, why, gone=False, later=0, away=False):
    super().__init__(why)
    self.gone, self.later, self.away = gone, later, away


def b64(data: bytes) -> str:
  return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def raw_signature(der: bytes) -> bytes:
  """An ECDSA signature as openssl writes it (DER: a sequence of two integers) as a token has it: each in 32 bytes."""
  def integer(at):
    if der[at] != 2:
      raise ValueError("no signature")
    end = at + 2 + der[at + 1]
    return int.from_bytes(der[at + 2:end], "big").to_bytes(32, "big"), end
  if der[:1] != b"\x30" or der[1] != len(der) - 2:
    raise ValueError("no signature")
  r, at = integer(2)
  s, end = integer(at)
  if end != len(der):
    raise ValueError("no signature")
  return r + s


class Keys:
  """The key this server signs its signals with (push.pem in the state directory, made at the first use), by openssl: a phone takes
  only those signed by it."""

  def __init__(self, state_dir: Path):
    self.file, self.lock = Path(state_dir) / "push.pem", threading.Lock()
    self._public: str | None = None
    self._tokens: dict[str, tuple[float, str]] = {}

  @staticmethod
  def openssl(*args, data=b"") -> bytes:
    try:
      r = subprocess.run(["openssl", *args], input=data, capture_output=True, timeout=20)
    except FileNotFoundError:
      raise NoPush("The program openssl is not installed on this computer: it signs what wakes your phone.") from None
    except subprocess.TimeoutExpired:
      raise NoPush("openssl on this computer does not answer.") from None
    if r.returncode:
      raise NoPush("openssl: " + ((r.stderr.decode("utf-8", "replace").strip().splitlines() or [f"exit {r.returncode}"])[-1]))
    return r.stdout

  def public(self) -> str:
    """What a phone's browser is given (its applicationServerKey)."""
    with self.lock:
      if self._public is None:
        if not self.file.exists():
          pem = self.openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout")
          new = self.file.with_name(f"push.{os.getpid()}.new")
          fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
          with open(fd, "wb") as f:
            f.write(pem)
          try:
            os.link(new, self.file)  # (another server made one meanwhile: that one)
          except FileExistsError:
            pass
          finally:
            new.unlink()
        point = self.openssl("ec", "-in", str(self.file), "-pubout", "-outform", "DER")[-65:]
        if len(point) != 65 or point[0] != 4:
          raise NoPush(f"{self.file} is no key: remove it, and switch the notifications on again on each phone.")
        self._public = b64(point)
      return self._public

  def authorization(self, endpoint: str) -> str:
    """The header that says who sends a signal to this address (RFC 8292), signed anew once in a while only."""
    public, now, u = self.public(), time.time(), urlparse(endpoint)
    to = f"{u.scheme}://{u.netloc}"
    with self.lock:
      until, token = self._tokens.get(to, (0, ""))
      if until < now + TOKEN_FOR / 2:
        until = now + TOKEN_FOR
        said = ".".join(b64(json.dumps(x, separators=(",", ":")).encode()) for x in ({"typ": "JWT", "alg": "ES256"}, {"aud": to, "exp": int(until), "sub": CONTACT}))
        token = f"{said}.{b64(raw_signature(self.openssl('dgst', '-sha256', '-sign', str(self.file), data=said.encode())))}"
        self._tokens[to] = until, token
      return f"vapid t={token}, k={public}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
  def redirect_request(self, *args):
    return None


OPENER = urllib.request.build_opener(NoRedirect)


def checked(endpoint) -> str:
  """An address a browser gave for its signals; ValueError: none of a push service."""
  try:
    u = urlparse(str(endpoint or ""))
    ok = u.scheme == "https" and u.port in (None, 443) and not u.username and SERVICES.fullmatch(u.hostname or "") and re.fullmatch(r"[!-~]{,2000}", endpoint)
  except ValueError:
    ok = False
  if not ok:
    raise ValueError("The browser of this phone names a push service shipyard does not know: nothing is sent there.")
  return str(endpoint)


def send(keys: Keys, endpoint: str):
  """The signal, empty. Refused: not taken."""
  req = urllib.request.Request(checked(endpoint), method="POST", headers={
    "Authorization": keys.authorization(endpoint), "TTL": str(KEPT), "Urgency": "high", "Topic": TITLE, "Content-Length": "0", "User-Agent": TITLE})  # (Topic: one not
  # delivered yet is replaced by the next; Apple refuses one of 4n + 1 letters)
  host = urlparse(endpoint).hostname
  try:
    with OPENER.open(req, timeout=10):
      return
  except urllib.error.HTTPError as e:
    with e:
      try:
        said = e.read(500).decode("utf-8", "replace").strip()
      except (OSError, http.client.HTTPException):
        said = ""
    after = e.headers.get("Retry-After") or ""
    raise Refused(f"{host} answered {e.code}" + (f": {said[:200]}" if said else ""), gone=e.code in (404, 410), later=int(after) if after.isdigit() else 0) from None
  except (OSError, ValueError, http.client.HTTPException) as e:
    raise Refused(f"{host} cannot be reached from this computer: {getattr(e, 'reason', None) or e or type(e).__name__}", away=True) from None


class Push:
  """The notifications of the phones (y: the Yard)."""

  def __init__(self, y):
    self.y, self.keys = y, Keys(y.dir)
    self.wake = threading.Event()
    self.new = News(y)
    self.tries: dict[int, tuple[int, float]] = {}  # {phone: how often its signal did not go out, when it is tried again}

  def start(self):
    threading.Thread(target=self.run, name="push", daemon=True).start()

  def run(self):
    try:  # (stopped just as a signal went out, maybe before: those that did not say that they showed the news are woken once more)
      self.y.x("UPDATE phone_push SET sent=told WHERE sent > told")
    except Exception as e:
      log.warning(f"notifications: {e}")
    while True:
      try:
        self.tick()
      except Exception as e:  # (a database that is locked, a disk that is full: next time)
        log.warning(f"notifications: {e}")
      self.wake.wait(EVERY)
      self.wake.clear()

  # --- a phone's switch --------------------------------------------------------------------------
  def state(self, phone: dict | None, endpoint=None) -> dict:
    """What the switch on a phone shows: {key, on (by this address, if given), error: why the last signal did not go out}; {why}: there is none (number: signed in by its number it would have them)."""
    if not phone:
      return {"why": "this one is signed in by the token, not by a number of its own.", "number": True}
    try:
      key = self.keys.public()
    except NoPush as e:
      return {"why": str(e)}
    rows = self.y.rows_now("SELECT endpoint, error FROM phone_push WHERE phone=?", (phone["id"],))
    on = bool(rows) and endpoint in (None, rows[0]["endpoint"])
    return {"key": key, "on": on, "error": rows[0]["error"] if on else None, "kinds": self.choice(phone["id"])}

  def choice(self, pid: int) -> dict:
    """Which kinds of news this phone wants (news.py KINDS), where it is not as they are anyway."""
    rows = self.y.rows_now("SELECT kinds FROM phones WHERE id=?", (pid,))
    return choice_of(rows[0]["kinds"] if rows else None)

  def choose(self, phone: dict, kinds) -> dict:
    """Which it wants from now on: what there is by now is in sight where that is chosen, not said once one more kind is."""
    y, kinds = self.y, choice_of(kinds)
    last = self.new.newest()
    with y.lock:
      try:
        y.db.execute("UPDATE phones SET kinds=? WHERE id=?", (json.dumps(kinds) if kinds else None, phone["id"]))
        y.db.execute("UPDATE phone_push SET told=max(told, ?), sent=max(sent, ?) WHERE phone=?", (last, last, phone["id"]))
        y.db.commit()
      except BaseException:
        y.db.rollback()
        raise
    y.rows_anew()
    return self.state(phone)

  def show_one(self, phone: dict) -> dict:
    """One to see that they come (the switch is on)."""
    self.y.x("INSERT INTO news (at, phone, what, title, body, tag, href) SELECT ?, phone, 'on', ?, ?, 'shipyard-on', ? FROM phone_push WHERE phone=?",
             (time.time(), *TRY.values(), phone["id"]))
    self.tries.pop(phone["id"], None)
    self.signal(phone["id"])
    return self.state(phone)

  def on(self, phone: dict, endpoint, say=True) -> dict:
    """This phone is told from now on, by this address of its browser's; say: with a first one, that says so. What is there now is no news to it."""
    endpoint = checked(endpoint)
    self.keys.public()
    y = self.y
    with self.new.beginning:
      if not self.new.phones() and (self.new.asked or not self.new.paged()):  # (the first: from here on)
        self.new.begin()
    with y.lock:
      try:
        db = y.db
        if say:
          db.execute("INSERT INTO news (at, phone, what, title, body, tag, href) VALUES (?, ?, 'on', ?, ?, 'shipyard-on', ?)", (time.time(), phone["id"], *TRY.values()))
        last = db.execute("SELECT coalesce(MAX(id), 0) FROM news").fetchone()[0] - bool(say)
        db.execute("DELETE FROM phone_push WHERE endpoint=? AND phone!=?", (endpoint, phone["id"]))  # (the same phone, signed in anew)
        had = db.execute("SELECT told FROM phone_push WHERE phone=?", (phone["id"],)).fetchone()
        told = last if say or not had else had[0]  # (its address changed: what it was not told yet still is)
        db.execute("INSERT OR REPLACE INTO phone_push (phone, endpoint, at, told, sent, error) VALUES (?, ?, ?, ?, ?, NULL)", (phone["id"], endpoint, time.time(), told, told))
        db.commit()
      except BaseException:
        db.rollback()
        raise
    y.rows_anew()
    self.tries.pop(phone["id"], None)
    self.signal(phone["id"])
    y.tell()
    return self.state(phone)

  def off(self, phone: dict):
    self.y.x("DELETE FROM phone_push WHERE phone=?", (phone["id"],))

  # --- what is new -------------------------------------------------------------------------------
  def tick(self):
    phones = self.new.phones()
    if not phones and not self.new.paged():
      return
    with self.new.beginning:
      if self.new.asked:
        self.new.begin()
    self.new.collect()
    for p in phones:
      self.signal(p["phone"])

  # --- a phone is told ---------------------------------------------------------------------------
  def untold(self, p: dict) -> list[dict]:
    return self.new.since(p["told"], self.choice(p["phone"]), p["phone"])

  def signal(self, pid: int):
    """Wake this phone, if there is news it was neither told nor woken for."""
    y = self.y
    rows = y.q("SELECT * FROM phone_push WHERE phone=?", (pid,))
    if not rows:
      return
    p, news = rows[0], self.untold(rows[0])
    n, again = self.tries.get(pid, (0, 0.0))
    if not news or news[-1]["id"] <= p["sent"] or time.monotonic() < again:
      return
    if y.x("UPDATE phone_push SET sent=? WHERE phone=? AND endpoint=? AND sent=?", (news[-1]["id"], pid, p["endpoint"], p["sent"]))[1] != 1:
      return  # (another server does)
    try:
      send(self.keys, p["endpoint"])
    except Exception as e:
      if getattr(e, "gone", False):  # (switched off in the phone's settings, the icon removed)
        log.info(f"notifications: phone {pid} takes none any more: {e}")
        y.x("DELETE FROM phone_push WHERE phone=? AND endpoint=?", (pid, p["endpoint"]))
        self.tries.pop(pid, None)
        return
      if not n:
        log.warning(f"notifications: phone {pid}: {e}")
      away = getattr(e, "away", False)
      wait = AWAY if away else max(AGAIN[min(n, len(AGAIN) - 1)], min(getattr(e, "later", 0), 86400))
      self.tries[pid] = n + (not away or n == 0), time.monotonic() + wait
      y.x("UPDATE phone_push SET sent=?, error=? WHERE phone=? AND endpoint=? AND sent=?", (p["sent"], str(e)[:300], pid, p["endpoint"], news[-1]["id"]))
      return
    self.tries.pop(pid, None)
    if p["error"]:
      y.x("UPDATE phone_push SET error=NULL WHERE phone=?", (pid,))

  def news(self, phone: dict) -> dict:
    """What a phone that was woken shows: {notes: [{title, body, tag, href}] (more than MOST: one), upto: what it says it showed (told)}; none new
    (one signal more than there was news): the last one again, quiet: it has to show something."""
    with self.y.showing():  # (it waits 4 s for the answer: not for a Submit under way)
      rows = self.y.rows_now("SELECT * FROM phone_push WHERE phone=?", (phone["id"],))
      if not rows:
        return {"off": True, "notes": []}
      news, quiet = self.untold(rows[0]), False
      if not news:
        quiet, news = True, self.new.since(0, self.choice(phone["id"]), phone["id"])[-1:]
    upto = news[-1]["id"] if news else 0
    return {"notes": as_shown(news), "upto": upto, "quiet": quiet}

  def told(self, phone: dict, upto=None):
    """This phone showed the news up to this one (None: all there is: shipyard is open on it)."""
    last = self.new.newest()
    upto = last if upto is None else min(int(upto), last)
    if self.y.rows_now("SELECT 1 FROM phone_push WHERE phone=? AND told < ?", (phone["id"], upto)):
      self.y.x("UPDATE phone_push SET told=max(told, ?) WHERE phone=?", (upto, phone["id"]))

