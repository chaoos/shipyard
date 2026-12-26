"""Notifications on a phone, also with shipyard closed there (web_push.py, js/push.js, the worker in web_app.py): what is new since a phone
switched them on, and the signal that wakes it.

The signal goes by the push service of the phone's browser (Apple's for an iPhone, Google's for Chrome), which every such
notification has to pass. It is empty: that service learns when there was one and for which phone, nothing of what it is about. The
phone, woken, asks this server by itself what is new (as it opens the page: by Tailscale, with its key).

What is new is what a page says on a computer (js/notify.js): a Try or Run done, a build done or failed (the log's outcomes),
something new in Needs attention that no such event said and that is not of what you just did. Written down (news) with how far
each phone was told, so a phone that was off, or a restart, misses nothing; two servers on one database say it once (the marks are
moved by whoever is first)."""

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

from .attention import study_href
from .common import log

SAYS = ("batch_done", "build_done", "build_failed")  # (the events said)
BY_EVENT = ("failed", "done", "build", "builds")  # (Needs attention's of a Try, Run or build: its event said it)
MINE = 180  # s: what is new of a study, machine or code you did something to meanwhile is yours, no news
EVERY = 3  # s between two looks into the log
ITEMS_EVERY = 60  # s between two looks at Needs attention (as a page in the background)
KEPT = 172800  # s news are kept for a phone that is off (the push service: as long)
AGAIN = (30, 60, 300, 900, 3600)  # s until a signal the push service did not take is tried again
AWAY = 60  # s until one is that did not reach it (no network)
GONE = 600  # s an item of Needs attention must have been away to be new again
MOST = 3  # more at once are said as one
# The push services of the browsers: nothing is sent elsewhere, whatever address a page gives
SERVICES = re.compile(r"(?:[\w-]+\.)*push\.apple\.com|fcm\.googleapis\.com|jmt17\.google\.com|(?:[\w-]+\.)*push\.services\.mozilla\.com|(?:[\w-]+\.)*notify\.windows\.com")
CONTACT = "https://example.com"  # (whom the push service could write to: nobody is named)
TOKEN_FOR = 43200  # s a signature is good for (24 h at most)

TITLE = "shipyard"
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


def grouped(notes: list[dict]) -> dict:
  """More than MOST as one: '7 builds done, 1 failed; 2 new in Needs attention'."""
  n = lambda w: sum(x["what"] == w for x in notes)
  b, ok, bad, new = n("batch_done"), n("build_done"), n("build_failed"), n("")
  some = lambda i, one, more: f"{i} {more if i > 1 else one}"
  body = "; ".join(filter(None, [b and some(b, "Try or Run", "Tries and Runs") + " done",
                                 ok and some(ok, "build", "builds") + " done" + (f", {bad} failed" if bad else ""),
                                 not ok and bad and some(bad, "build", "builds") + " failed", new and f"{new} new in Needs attention"]))
  return {"title": TITLE, "body": body, "tag": f"shipyard-{notes[-1]['id']}", "href": "#/activity"}


class Push:
  """The notifications of the phones (y: the Yard)."""

  def __init__(self, y):
    self.y, self.keys = y, Keys(y.dir)
    self.wake = threading.Event()
    self.looked = -1e9  # (when Needs attention was last looked at)
    self.stamp: str | None = None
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

  def phones(self) -> list[dict]:
    return self.y.q("SELECT s.* FROM phone_push s JOIN phones p ON p.id=s.phone ORDER BY s.phone")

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
    return {"key": key, "on": on, "error": rows[0]["error"] if on else None}

  def on(self, phone: dict, endpoint, say=True) -> dict:
    """This phone is told from now on, by this address of its browser's; say: with a first one, that says so. What is there now is no news to it."""
    endpoint = checked(endpoint)
    self.keys.public()
    y = self.y
    others = self.phones()
    if not others:  # (the first: from here on)
      now, a = time.time(), y.attention()  # (of a study not worked out yet: what it will have is no news either)
      items = json.dumps({**{f"{k}:{s}": now for s in a.get("unknown", ()) for k in ("outdated", "fetch", "verify")}, **{x["item"]: None for x in a["items"]}}, sort_keys=True)
    with y.lock:
      try:
        db = y.db
        if not others:
          db.execute("INSERT OR REPLACE INTO settings (key, value) SELECT 'push_event', coalesce(MAX(id), 0) FROM events")
          db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('push_items', ?)", (items,))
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
    phones = self.phones()
    if not phones:
      return
    self.collect()
    for p in phones:
      self.signal(p["phone"])

  def collect(self):
    """What is new since the last look, written down for every phone."""
    y, notes = self.y, []
    was = int(y.setting("push_event") or 0)
    newest = y.q("SELECT MAX(id) AS n FROM events")[0]["n"] or 0
    if newest != was:
      if newest > was:
        for e in reversed(y.events_of(since=was, who="shipyard", group="outcome", limit=1000)["events"]):
          if e["what"] in SAYS and e["id"] <= newest:
            notes.append(self.of_event(e))
      self.note("push_event", str(was), str(newest), notes)
    now = time.monotonic()
    if now - self.looked >= ITEMS_EVERY:
      self.looked = now
      stamp = y.attention_brief()["stamp"]  # (it asks, as a page in the background does, for the studies' summaries: not waited for)
      if stamp != self.stamp:
        self.new_items()
        self.stamp = stamp

  def of_event(self, e) -> dict:
    refs, s = e["refs"], e["subject"] if e["kind"] == "study" else None
    builds = refs.get("builds") or []
    href = (study_href(s) if refs.get("batch") is not None and s else f"#/build/{builds[0]}" if len(builds) == 1 else study_href(s, None) if s else "#/activity")
    title = self.y.title_now(e["kind"], e["subject"]) if e["subject"] else TITLE
    title = f"{e['kind']} {title}" if title == e["subject"] else title  # (one without a title: 'study 2')
    return {"what": e["what"], "title": title, "body": e["summary"], "tag": f"shipyard-event-{e['id']}", "href": href}

  def new_items(self):
    """Needs attention's items not there at the last look, nor in the GONE s before: a study not worked out yet (after a start:
    none is), a machine not asked yet or a file that does not read for once takes its items off the list for a while. push_items: {item: since when it is
    gone, None: it is there}."""
    y, now, first = self.y, time.time(), self.stamp is None
    old = y.setting("push_items")
    was, items = json.loads(old or "{}"), y.attention(ask=False)["items"]
    away = {i: now if first or at is None else at for i, at in was.items()}
    seen = {i for i, at in away.items() if now - at <= GONE}
    new = json.dumps({**{i: away[i] for i in seen}, **{x["item"]: None for x in items}}, sort_keys=True)
    if new == old:
      return
    mine = set()
    for e in y.events_of(since=time.time() - MINE, who="you", limit=1000)["events"]:
      mine |= {(e["kind"], e["subject"]), *((k, n) for k, ns in e["of"].items() for n in ns)}
    notes = [{"what": "", "title": x["title"] or TITLE, "body": x["text"], "tag": f"shipyard-{x['item']}", "href": x["href"]}
             for x in items if x["item"] not in seen and x["kind"] not in BY_EVENT and not any((k, n) in mine for k, ns in x["of"].items() for n in ns)]
    self.note("push_items", old, new, notes)

  def note(self, key, old, new, notes):
    """Written down, and the mark moved on from old: by the first of several servers on this database only."""
    y = self.y
    with y.lock:
      try:
        if y.db.execute("UPDATE settings SET value=? WHERE key=? AND value IS ?", (new, key, old)).rowcount == 1:
          at = time.time()
          y.db.executemany("INSERT INTO news (at, what, title, body, tag, href) VALUES (?, ?, ?, ?, ?, ?)",
                           [(at, n["what"], str(n["title"])[:200], str(n["body"])[:500], n["tag"], n["href"]) for n in notes])
          if notes:
            y.db.execute("DELETE FROM news WHERE at < ?", (at - KEPT,))
        y.db.commit()
      except BaseException:
        y.db.rollback()
        raise
    y.rows_anew()

  # --- a phone is told ---------------------------------------------------------------------------
  def untold(self, p: dict) -> list[dict]:
    return self.y.q("SELECT id, what, title, body, tag, href FROM news WHERE id > ? AND (phone IS NULL OR phone=?) AND at > ? ORDER BY id", (p["told"], p["phone"], time.time() - KEPT))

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
        quiet, news = True, self.y.rows_now("SELECT * FROM news WHERE phone IS NULL OR phone=? ORDER BY id DESC LIMIT 1", (phone["id"],))
    upto = news[-1]["id"] if news else 0
    notes = [grouped(news)] if len(news) > MOST else [{k: x[k] for k in ("title", "body", "tag", "href")} for x in news]
    return {"notes": notes, "upto": upto, "quiet": quiet}

  def told(self, phone: dict, upto=None):
    """This phone showed the news up to this one (None: all there is: shipyard is open on it)."""
    last = self.y.q("SELECT coalesce(MAX(id), 0) AS n FROM news")[0]["n"]
    upto = last if upto is None else min(int(upto), last)
    if self.y.rows_now("SELECT 1 FROM phone_push WHERE phone=? AND told < ?", (phone["id"], upto)):
      self.y.x("UPDATE phone_push SET told=max(told, ?) WHERE phone=?", (upto, phone["id"]))

