"""What the page's answers (kept.py) say of the local clones and of the machines' connections, looked at beside them: an
answer takes the last look there is, however old, and runs no git and no ssh. A thread of serve asks each clone lately asked
about, every few seconds, whether anything changed (clone_stamp: 3 git commands), and only then makes the looks at it anew;
one that differs, and the pages are told. Another asks the ssh here whether the shared connection to each machine is open.
What acts (a build, a Submit, a pin, the command line) looks itself: never from here. And threads of their own for what may
hang, one of a kind at a time (apart)."""

from __future__ import annotations
import json
import threading
from functools import partial
from pathlib import Path

from .buildsys import SCAN_AGE, scan_cmake, scan_project
from .clones import LOCAL_TTL, build_behind, clone_refs, clone_stamp, compare_commits, local_look, snapshot_look
from .common import SNAPSHOT_TTL, log
from .hub import SshTarget
from .logs import project_targets


ANEW = object()  # (what was looked at too long ago to say, and may take a while to look at)


class Failed(str):
  """A look that could not be made: why."""


class NotLooked(BaseException):
  """A look the answer being made needs is not there yet (a slow disk): it is not made now, the last known stays. (Not an
  Exception: what is made of it catches those, as what is wrong with a code.)"""


class Look:
  """One: value, at (when it was begun; None: not made yet), asked (last), since (asked for, not there), missed (an answer went on
  without it)."""
  __slots__ = ("value", "at", "asked", "since", "missed")

  def __init__(self):
    self.value = self.at = self.asked = self.since = None
    self.missed = False


class Clone:
  """A local clone: stamp, since (what is looked at since then is as it is now), checked (when its stamp was looked at last),
  next (when it is again), want (the looks to make now)."""

  def __init__(self, path):
    self.path, self.stamp, self.since, self.checked, self.next, self.every = path, None, None, None, 0, 0
    self.asked, self.want, self.busy = 0, {}, False


class Looks:
  """Yard: the looks at the local clones and the machines' connections, for the page's answers."""

  EVERY = 5  # s between two looks at a clone whether it changed (at a connection),
  STAMPS, MAKES = 20, 4  # at least so many times as long as that took (a slow disk), as making its looks anew took
  SLOW = 2  # s a clone is waited for before the next is looked at beside it
  LATELY = 60  # s after it was asked for last a look is no longer kept up
  PATIENCE = 5  # s an answer waits for a look not made yet
  # (s a look counts as current without the thread: tests, a server in a program of its own)
  LOOK_AGES = {"clone": SNAPSHOT_TTL, "local": LOCAL_TTL, "scan": SCAN_AGE, "targets": SCAN_AGE}

  def looks_init(self):
    self._looks, self._clones = {}, {}  # ({(kind, key): Look}: key[0] the clone's path; {path: Clone})
    self._looks_cv, self._looker = threading.Condition(), None
    self._apart, self._apart_lock = {}, threading.Lock()  # ({key: the last thread of it})
    self._hosts, self._hosts_asked = {}, {}  # ({host: (looked at, whether its connection is open; None: not looked at yet)}, {host: when})
    self._hosts_at, self._hosts_wake, self._hosts_looker = float("-inf"), threading.Event(), None

  def start_looks(self):
    self._looker = threading.Thread(target=self.looker, name="looks", daemon=True)
    self._looker.start()
    self._hosts_looker = threading.Thread(target=self.hosts_looker, name="connections", daemon=True)
    self._hosts_looker.start()

  # what may hang
  def apart(self, key, fn, after=False) -> threading.Thread | None:
    """fn on a thread of its own, one of a key at a time, so that what hangs holds up its own only. One under way: left out
    (None); after: it goes in behind it."""
    def run():
      if before:
        before.join()
      try:
        fn()
      except Exception:
        log.exception(" ".join(key))
      finally:
        with self._apart_lock:
          if self._apart.get(key) is t:
            del self._apart[key]
    with self._apart_lock:
      before = self._apart.get(key)
      if before and not after:
        return None
      t = self._apart[key] = threading.Thread(target=run, name=":".join(key), daemon=True)
      t.start()
    return t

  def apart_of(self, kind) -> list[threading.Thread]:
    """The threads of apart under way of keys (kind, …): the last of each key (it waits for those before it)."""
    with self._apart_lock:
      return [t for k, t in self._apart.items() if k[0] == kind]

  # the machines' connections
  def hosts_open(self, hosts) -> dict:
    """{host: whether the shared connection to it is open (None: not looked at yet)}: as the thread saw it last; without it
    (the command line) looked at here, unless that was a moment ago."""
    now = self.kept_clock()
    if self._hosts_looker is None:
      self.look_hosts([h for h in hosts if now - self._hosts.get(h, (float("-inf"),))[0] > self.EVERY])
    else:
      new = any(h not in self._hosts_asked for h in hosts)
      self._hosts_asked.update(dict.fromkeys(hosts, now))
      if new or now - self._hosts_at > self.EVERY:
        self._hosts_wake.set()
    return {h: self._hosts.get(h, (0, None))[1] for h in hosts}

  def hosts_current(self) -> bool:
    """Whether hosts_open gives what it knows, nothing asked."""
    return self._hosts_looker is not None or all(self.kept_clock() - at <= self.EVERY for at, _ in list(self._hosts.values()))

  def look_hosts(self, hosts):
    """The connections to them looked at now, beside each other, and waited for (each 5 s at most)."""
    for t in [self.apart(("connection", h), partial(self.look_host, h), after=True) for h in dict.fromkeys(hosts)]:
      t.join()

  def hosts_anew(self, *hosts):
    """What is known of the connections may not be so any more: looked at anew (of hosts: before this returns)."""
    if self._hosts_looker is None:
      self._hosts.clear()
    elif hosts:
      self.look_hosts(hosts)
    else:
      self._hosts_wake.set()

  def look_host(self, host):
    at, m = self.kept_clock(), SshTarget()
    m.host = host
    try:
      is_open = m.connected() is not None
    except OSError:  # (no ssh here)
      is_open = False
    with self._apart_lock:
      was = self._hosts.get(host, (at, None))
      if at >= was[0]:
        self._hosts[host] = at, is_open
    if at >= was[0] and is_open != was[1]:
      self.tell()

  def hosts_looker(self):
    """The thread: the connections to those lately asked about, every EVERY s; the pages are told of one that differs."""
    def lately():
      now = self.kept_clock()
      return [h for h, t in list(self._hosts_asked.items()) if t > now - self.LATELY]
    while True:
      self._hosts_wake.wait(self.EVERY if lately() else None)
      self._hosts_wake.clear()
      self._hosts_at = self.kept_clock()
      for h in lately():
        self.apart(("connection", h), partial(self.look_host, h))

  # asking
  def clone_look(self, kind, key):
    """A look at a clone (look_now) for the answer being made: the last one there is; of none yet the thread makes it."""
    if self._looker is None:
      value = self.look_aged(kind, key, True)
    else:
      value = self.last_look(kind, key)
    self.saw("look", (kind, key), value)
    if isinstance(value, Failed):
      raise ValueError(value)
    return value

  def look_aged(self, kind, key, look):
    """Without the thread: the last one while it counts as current, else one made now; without look ANEW."""
    x, now = self._looks.get((kind, key)), self.kept_clock()
    if x and (now - x.at <= (SCAN_AGE if self.lasting(kind, key, x.value) else self.LOOK_AGES.get(kind, SNAPSHOT_TTL))):
      return x.value
    return self.looked(kind, key, now, self.look_now(kind, key)) if look else ANEW

  def asked_look(self, kind, key, now) -> tuple[Clone, Look]:
    """(The lock held.)"""
    c = self._clones.get(key[0]) or self._clones.setdefault(key[0], Clone(key[0]))
    x = self._looks.get((kind, key)) or self._looks.setdefault((kind, key), Look())
    c.asked = x.asked = now
    if x.at is None:
      c.want[(kind, key)] = True
    if c.want or c.next <= now:
      self._looks_cv.notify_all()
    return c, x

  def last_look(self, kind, key):
    now = self.kept_clock()
    with self._looks_cv:
      _, x = self.asked_look(kind, key, now)
      if x.at is None:
        x.since = now if x.since is None else x.since
        self._looks_cv.wait_for(lambda: x.at is not None, max(0, x.since + self.PATIENCE - now))
      if x.at is not None:
        return x.value
      x.missed = True
    if not getattr(self._one, "partly", False):
      raise NotLooked(self.looking_at(key[0]))
    self._one.lacks = True
    if kind == "scan":  # (what a build runs depends on it: not guessed)
      self.saw("look", (kind, key), None)
      raise ValueError(self.looking_at(key[0]))
    return self.no_look(kind, key)

  def partly(self):
    """The answer being made is of several clones: it is given without a look not there yet (marked: being worked out)."""
    self._one.partly = True

  def seen_look(self, kind, key, look):
    """What it is now, of an answer kept (seen_now)."""
    if self._looker is None:
      return self.look_aged(kind, key, look)
    with self._looks_cv:
      _, x = self.asked_look(kind, key, self.kept_clock())
    return x.value if x.at is not None else self.no_look(kind, key)

  def no_look(self, kind, key):
    return {"clone": {"error": self.looking_at(key[0])}, "local": {"kind": "none", "why": self.looking_at(key[0])},
            "compared": {"in_clone": None}, "behind": {"in_clone": None, "behind": None}, "refs": [], "targets": {}}.get(kind)

  @staticmethod
  def looking_at(path) -> str:
    return f"{path}: being looked at…"

  def looks_current(self):
    """For one who asks once and takes no answer of before: the clones not looked at for a while (nobody asked) are, first."""
    if self._looker is None:
      return
    with self._looks_cv:
      now = self.kept_clock()
      old = [c for c in self._clones.values() if c.checked is not None and now - c.checked > c.every + self.SLOW]
      for c in old:
        c.next, c.asked = 0, now
      self._looks_cv.notify_all()
      self._looks_cv.wait_for(lambda: all(c.checked >= now and not c.busy for c in old), self.PATIENCE)

  def forget_looks(self, path):
    """The looks at a clone are made anew (shipyard itself changed it)."""
    with self._looks_cv:
      for k in [k for k in self._looks if k[1][0] == str(path)]:
        del self._looks[k]

  # looking
  def look_now(self, kind, key):
    """One look, or why it failed: clone (path, source): what is built of it (snapshot_of's source); local (path, branch, current); refs (path,); targets
    (path, commands); scan (path, build system, its dir and file as JSON); commit (path, sha, file): whether that has it; compared
    (path, a, b), behind (path, remote's, built): two commits."""
    try:
      return self.look_made(kind, *key)
    except Exception as e:
      return Failed(e)

  def look_made(self, kind, path, *rest):
    if kind == "clone":
      return snapshot_look(path, *rest)
    if kind == "local":
      return local_look(path, *rest)
    if kind == "refs":
      return clone_refs(path, kinds=True)
    if kind == "commit":
      return self.commit_has(path, *rest)
    if kind == "compared":
      return compare_commits(path, *rest)
    if kind == "behind":
      return build_behind(path, *rest)
    if kind == "targets":
      try:
        return project_targets(path, [*rest[0]], max_age=0)
      except Exception:
        return {}
    return scan_cmake(path, max_age=0) if rest[0] == "cmake" else scan_project(rest[0], path, json.loads(rest[1]), max_age=0)

  @staticmethod
  def lasting(kind, key, value) -> bool:
    """Whether it stays so whatever comes into the clone: about commits it has."""
    if kind == "clone":
      return key[1][0] == "pin" and isinstance(key[1][1], str) and "error" not in value
    return value is True if kind == "commit" else kind in ("compared", "behind") and value["in_clone"]

  def looked(self, kind, key, at, value, known=False):
    """Keeps a look begun at a time, unless a later one is there. known: one made for something else, kept if one is. Its value."""
    with self._looks_cv:
      x = self._looks.get((kind, key)) or (Look() if known else self._looks.setdefault((kind, key), Look()))
      if x.at is None or at >= x.at:
        x.value, x.at, x.since = value, at, None
      self._looks_cv.notify_all()
    return value

  def looker(self):
    """The thread: one clone after the other, each on a thread of its own that is waited for SLOW s (a disk that hangs holds
    up its own clone only)."""
    cv = self._looks_cv
    while True:
      with cv:
        now = self.kept_clock()
        idle = [c for c in self._clones.values() if not c.busy and (c.want or c.asked > now - self.LATELY)]
        due = [c for c in idle if c.want or c.next <= now]
        if not due:
          cv.wait(min((c.next - now for c in idle), default=None))
          continue
        c = min(due, key=lambda c: (not c.want, c.next))
        c.busy = True
      t = threading.Thread(target=self.look_through, args=(c,), name=f"looks:{c.path}", daemon=True)
      t.start()
      t.join(self.SLOW)

  def look_through(self, c: Clone):
    """Looks whether a clone changed, if that is due, and makes the looks at it that are to be: those waited for, and of those
    asked for lately what may have changed. The pages are told of one that differs."""
    tell, t = False, self.kept_clock()
    try:
      if stamping := c.next <= t:
        try:
          with self._looks_cv:
            deep = any(k == "clone" and key[0] == c.path and key[1] == (None, True) for k, key in self._looks)
          stamp = clone_stamp(Path(c.path), deep)
        except Exception as e:  # (not known: looked at anew)
          log.debug(f"{c.path}: {e}")
          stamp = None
        took = self.kept_clock() - t
        if stamp is None or stamp != c.stamp:
          c.stamp, c.since = stamp, t
      with self._looks_cv:
        c.want, todo = {}, {**c.want, **self.looks_old(c, t, stamp is not None if stamping else False)}
      for k in todo:
        at = self.kept_clock()
        value = self.look_now(*k)
        with self._looks_cv:
          x = self._looks.get(k)
          if x:
            tell, x.missed = tell or x.missed or x.at is not None and x.value != value, False
        self.looked(*k, at, value)
      if stamping:
        c.checked, c.every = t, max(self.EVERY, self.STAMPS * took, self.MAKES * (self.kept_clock() - t))
        c.next = self.kept_clock() + c.every
    except Exception:
      log.exception(f"looking at {c.path}")
      c.next = self.kept_clock() + self.LATELY
    finally:
      with self._looks_cv:
        c.busy = False
        self._looks_cv.notify_all()
    if tell:
      self.tell()

  def looks_old(self, c: Clone, now, known) -> dict:
    """{(kind, key): True} of those at a clone that may have changed, asked for lately; the others of these are dropped (asked for
    again: made then; not while it is not known whether it changed). (The lock held.)"""
    out = {}
    for k, x in list(self._looks.items()):
      if k[1][0] != c.path or x.at is None or self.lasting(*k, x.value) and x.asked and x.asked > now - 60 * self.LATELY:
        continue
      if x.at < (c.since or 0) or k[0] in ("scan", "targets") and x.at < now - SCAN_AGE:  # (they read files git leaves out, too)
        if x.asked and x.asked > now - self.LATELY:
          out[k] = True
        elif known:
          del self._looks[k]
    return out
