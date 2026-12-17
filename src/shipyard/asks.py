"""What the page asks a machine (a run's log and files, Verify, Connect, Cancel …), asked in the background: the request waits a
moment, else says whom it waits for (an ask, its id), and the page asks for it again until it is there (web.py send_asked).
At most ASKS_EACH under way per machine, the others wait in order; what ended is kept a while, in memory. A machine whose
last contact failed a moment ago is left alone by what only shows (left_alone): asked again after a minute, or at once by a
click."""

from __future__ import annotations
import secrets
import threading
import time

from .common import log


class Asked:
  """One: what (said on the page), on (the machine; None: several, or none), since, key (a GET's: one asked the same meanwhile
  joins it), done (an Event), data and status of its answer (JSON), ended."""
  __slots__ = ("id", "what", "on", "since", "key", "done", "data", "status", "ended")

  def __init__(self, what, on, key, since):
    self.id, self.what, self.on, self.key, self.since = secrets.token_hex(8), what, on, key, since  # (random: one of before a restart is never another's)
    self.done, self.data, self.status, self.ended = threading.Event(), None, None, None

  def said(self) -> dict:
    """What the page is told while it is under way."""
    return {"ask": self.id, "what": self.what, "on": self.on, "since": self.since}


class Asks:
  """Yard: what is asked of the machines for the page."""

  ASKS_EACH = 6  # under way per machine at most (sshd lets 10 share a connection; polls and copies take theirs)
  ASK_KEPT, ASKS_KEPT, ASKS_MB = 600, 200, 50  # what ended: kept s, so many at most, so many MB in all
  ALONE = 60  # s a machine whose last contact failed is left alone by what only shows
  ask_clock = staticmethod(time.time)

  def asks_init(self):
    self._asked: dict[str, Asked] = {}  # (the oldest first)
    self._asks_same: dict = {}  # ({key: the one under way})
    self._asks_on: dict = {}  # ({machine: those under way or waiting, in order})
    self._asks_cv = threading.Condition()

  def ask(self, what, on, fn, key=None) -> Asked:
    """fn() → (data, status) on a thread of its own, after those of the machine before it while ASKS_EACH are under way. key:
    one under way with it is joined (what only shows: an action is never one asked before)."""
    with self._asks_cv:
      if key is not None and (a := self._asks_same.get(key)) is not None:
        return a
      a = Asked(what, on, key, self.ask_clock())
      self._asked[a.id] = a
      if key is not None:
        self._asks_same[key] = a
      line = self._asks_on.setdefault(on or "", [])
      line.append(a)

    def run():
      try:
        with self._asks_cv:
          self._asks_cv.wait_for(lambda: line.index(a) < self.ASKS_EACH)
        data, status = fn()
      except BaseException as e:  # (fn answers its own errors: one not foreseen)
        log.exception(f"asking {what}")
        data, status = b'{"error": "%s"}' % type(e).__name__.encode(), 500
      with self._asks_cv:
        line.remove(a)
        if self._asks_same.get(key) is a:
          del self._asks_same[key]
        a.data, a.status, a.ended = data, status, self.ask_clock()
        self.asks_trim()
        self._asks_cv.notify_all()
      a.done.set()
    threading.Thread(target=run, name=f"ask:{on or ''}:{what}", daemon=True).start()
    return a

  def asked(self, ask_id) -> Asked | None:
    """One by its id; None: not known (ended long ago, or before a restart)."""
    with self._asks_cv:
      return self._asked.get(ask_id)

  def asks_trim(self):
    """What ended too long ago, beyond the number kept, or the MB: dropped, the oldest first. (The lock held.)"""
    now, ended = self.ask_clock(), [a for a in self._asked.values() if a.ended is not None]
    size = sum(len(a.data) for a in ended)
    for i, a in enumerate(ended):
      if now - a.ended <= self.ASK_KEPT and len(ended) - i <= self.ASKS_KEPT and size <= self.ASKS_MB << 20:
        break
      size -= len(a.data)
      del self._asked[a.id]

  def left_alone(self, on) -> dict | None:
    """A machine whose last contact failed less than ALONE s ago (none worked since): {on, error, at, again_at}; else None."""
    c = self.contact.get(on or "") or {}
    if c.get("error") and (at := c.get("error_at")) is not None and self.ask_clock() - at < self.ALONE:
      return {"on": on, "error": c["error"], "at": at, "again_at": at + self.ALONE}
    return None
