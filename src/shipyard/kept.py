"""The answers of the page's polls, kept while nothing they were made from changed: each page asks for them every few
seconds. What one was made from is written down while it is made (saw; never listed by hand: a kept answer that is wrong
shows wrong states) and looked at again before it is given again. One is worked out at a time, on a thread of its own, the
last known given meanwhile, marked. In memory only; the command line works its own out."""

from __future__ import annotations
import contextlib
import copy
import gzip
import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

from .buildsys import SCAN_AGE, SCANNED, scan_cmake, scan_project
from .clones import LOCAL_TTL, clone_refs
from .common import SNAPSHOT_TTL, log
from .hub import NotFound, body_etag
from .logs import TARGETS_SEEN, project_targets
from .studies import dirs_stamp, study_files

ANEW = object()  # (seen_now: what was looked at too long ago to say, and may take a while to look at)


def rows_hash(rows: list[dict]) -> bytes:
  return hashlib.sha1(repr(rows).encode()).digest()


def study_stamp(f: Path) -> tuple:
  """When a study's file and its directory's hooks (*.py) last changed."""
  return mtime_of(f), tuple((str(p), mtime_of(p)) for p in sorted(f.parent.glob("*.py")))


def mtime_of(p) -> int | None:
  """When a file last changed (ns); None: it is not there."""
  try:
    return Path(p).stat().st_mtime_ns
  except OSError:
    return None


class Answer:
  """One as it is sent: data (JSON), gz, etag, or its error (a ValueError, NotFound). at: when it was last known to be so;
  version: the database's then; rows, seen: what it was made from; until: the time it is good for at most; took (s)."""
  __slots__ = ("data", "gz", "etag", "error", "at", "version", "rows", "seen", "until", "made", "took")

  def size(self) -> int:
    return len(self.data) + len(self.gz or b"")


class Ask:
  """An answer asked for, not looked at yet. due: not before; told: an asker went on without it."""

  def __init__(self, key, make):
    self.key, self.make, self.due, self.order, self.now = key, make, None, 0, False
    self.done = self.told = False
    self.answer = self.failed = None


class Kept:
  """Yard: the answers kept."""

  QUICK, WAIT = 0.1, 2  # s an asker waits: for one whose last is known, for one of which none is (or that the user's own action asks for)
  PACE, LOAD = 1, 4  # one that only polls ask for: made anew after PACE s at the earliest, and LOAD times as long as it took
  AGAIN = 10  # s after one that could not be made (an error not its own) it is tried again
  GOOD, GOOD_ERROR = 600, 60  # s one is good for at most, whatever was seen
  ANSWERS, ANSWERS_MB = 64, 200
  IDLE = 30  # s without any its thread ends
  LOOKS = {"refs": SNAPSHOT_TTL, "commit": SNAPSHOT_TTL}  # s a look at a clone that is kept nowhere else counts as current
  kept_clock = staticmethod(time.monotonic)

  def kept_init(self):
    self._kept, self._asks = {}, {}  # ({key: Answer}, the one asked for longest ago first; {key: Ask})
    self._kept_failed, self._looked = {}, {}  # ({key: (tried again at, the error)}; {(kind, key): (when, what a look at a clone gave)})
    self._kept_cv, self._kept_worker, self._kept_order = threading.Condition(), None, 0
    self._watch, self._watch_lock = None, threading.Lock()  # (the database's version: of a connection of its own)

  # what an answer is made from
  def saw(self, kind, key, value):
    """Something outside the database that the answer being made is made from (seen_now), before it is used: value, or
    what gives it. The first look counts: what changed while it is made is found changed."""
    seen = getattr(self._one, "seen", None)
    if seen is not None and (kind, key) not in seen:
      seen[(kind, key)] = value = value() if callable(value) else value
      if kind in self.LOOKS:
        self._looked[(kind, key)] = self.kept_clock(), value

  def saw_rows(self, key, rows):
    if (seen := getattr(self._one, "seen_rows", None)) is not None and key not in seen:
      seen[key] = rows_hash(rows)

  def saw_dirs(self, d: Path):
    """The files of a run's directory here: which there are."""
    self.saw("dirs", str(d), lambda: dirs_stamp(d))

  def good_for(self, s: float):
    """What is used is kept for a time only: s from now."""
    if getattr(self._one, "seen", None) is not None:
      self._one.until = min(self._one.until, self.kept_clock() + s)

  def recording(self) -> bool:
    return getattr(self._one, "seen", None) is not None

  def seen_now(self, kind, key, was, look):
    """What is now of something seen; without look ANEW for what a process is asked, too long ago."""
    if kind == "config":
      c = self._config
      if c is not None and c.path == self.config_path:
        return c.stamp()
      if not look:
        return ANEW
      try:
        return self.config().mtime
      except ValueError as e:
        return str(e)
    if kind == "studies":
      files = study_files(self._config)
      return tuple((str(f), study_stamp(f), tuple((p, mtime_of(p)) for p, _ in x[2])) for f, x in zip(files, was)) if len(files) == len(was) else None
    if kind == "dirs":
      return dirs_stamp(Path(key), was)
    if kind == "is_dir":
      return Path(key).is_dir()
    if kind == "downloads":
      return self.downloads_there(Path(key))
    if kind == "progress":
      return self.progress_now(key)
    if kind == "clone":  # (code, source)
      t, snap = self.snapshots.get(key, (0, None))
      age = SCAN_AGE if key[1][0] == "pin" and isinstance(key[1][1], str) and snap and "error" not in snap else SNAPSHOT_TTL  # (a commit stays what it is)
      return snap if time.time() - t <= age else self.snapshot_of(*key, fresh=True) if look else ANEW
    if kind == "local":
      t, st = self.locals.get(key, (0, None))
      return st if time.time() - t <= LOCAL_TTL else self.local_of(*key) if look else ANEW
    if kind == "connections":
      return self.said_of(self.connections()) if look or time.time() - self.conn_cache[0] <= 5 else ANEW
    if kind in ("scan", "targets"):  # (key: as there)
      t, v = (SCANNED if kind == "scan" else TARGETS_SEEN).get(key, (0, None))
      if time.time() - t < SCAN_AGE:
        return v
      if not look:
        return ANEW
      return self.targets_declared(*key) if kind == "targets" else scan_cmake(key) if isinstance(key, str) else \
        scan_project(key[0], key[1], json.loads(key[2]))
    t, v = self._looked.get((kind, key), (None, None))
    if t is None or self.kept_clock() - t > self.LOOKS[kind]:
      if not look:
        return ANEW
      v = clone_refs(key, kinds=True) if kind == "refs" else self.commit_has(*key)
      self._looked[(kind, key)] = self.kept_clock(), v
    return v

  def progress_now(self, build) -> tuple:
    """What this shipyard follows of a running build (that of another is in the database)."""
    return copy.deepcopy((self.progress.get(build), self.memory.get(build)))

  @staticmethod
  def said_of(conns: dict) -> dict:
    """The connections without when each answered last."""
    return {n: {k: v for k, v in c.items() if k != "ok_at"} for n, c in conns.items()}

  @staticmethod
  def targets_declared(path, commands) -> dict:
    try:
      return project_targets(path, [*commands])
    except Exception:
      return {}

  @contextlib.contextmanager
  def watching(self):
    """The database on a connection of its own, which only reads: it waits for no Submit, and data_version there changes
    with every write of another, this shipyard's and any other's."""
    with self._watch_lock:
      if self._watch is None:
        self._watch = sqlite3.connect(self.dir / "shipyard.sqlite", check_same_thread=False, timeout=30)
        self._watch.row_factory = sqlite3.Row
        self._watch.execute("PRAGMA query_only=ON")
      yield self._watch

  def still(self, a: Answer, look=False, now: dict | None = None) -> bool:
    """Whether what an answer was made from is as it was. Without look: no process is asked for it (then not known: no).
    now: what was looked at so far, of several answers looked at together."""
    now = {} if now is None else now
    if self.kept_clock() >= a.until:
      return False
    at = time.time()
    try:
      with self.watching() as db:
        version = now.setdefault("version", db.execute("PRAGMA data_version").fetchone()[0])
      for k, was in a.seen.items():
        if k not in now:
          now[k] = self.seen_now(*k, was, look)
        if now[k] is not was and (now[k] is ANEW or now[k] != was):
          return False
      for k, was in a.rows.items() if version != a.version else ():
        if k not in now:
          with self.watching() as db:
            now[k] = rows_hash([dict(r) for r in db.execute(*k)])
        if now[k] != was:
          return False
    except Exception as e:  # (not to be said: worked out anew)
      log.debug(f"a kept answer not looked at: {e}")
      return False
    a.version, a.at = version, at
    return True

  # asking
  def answer(self, key, make, now=False, wait: float | None = None) -> tuple[Answer | None, bool]:
    """answers of one."""
    return self.answers({key: make}, now, wait)[key]

  def answers(self, asks: dict, now=False, wait: float | None = None) -> dict[str, tuple[Answer | None, bool]]:
    """{key: (the answer (None: none known yet), whether it is being worked out anew: that one is of before)} of asks {key:
    make, a function that gives it}. now: for the user's own action, not a poll. wait: s for one not known (None: until it
    is there), at most QUICK for one whose last is known, unless now."""
    if threading.current_thread() is self._kept_worker:
      raise RuntimeError("an answer being made asks for another")
    out, waits, cv, t, seen = {}, [], self._kept_cv, time.monotonic(), {}
    for key, make in asks.items():
      with cv:
        if a := self._kept.get(key):
          self._kept[key] = self._kept.pop(key)
      if a and self.still(a, now=seen):
        out[key] = a, False
        continue
      with cv:
        ask = self.ask_for(key, make, a, now)
      waits.append((ask, a, None if wait is None else self.QUICK if a and not now else wait))
    for ask, a, s in waits:
      with cv:
        cv.wait_for(lambda ask=ask: ask.done, None if s is None else max(0, t + s - time.monotonic()))
        if not ask.done:
          ask.told = True
      if ask.failed is not None and (a is None or wait is None):
        raise ask.failed.with_traceback(None)
      out[ask.key] = (ask.answer, False) if ask.done and ask.failed is None else (a, True)
    return out

  def ask_for(self, key, make, a, now) -> Ask:
    """The answer on the list of those to make (once; the lock held)."""
    again, error = self._kept_failed.get(key, (0, None))
    if error is not None and a is None and not now and self.kept_clock() < again:
      raise error.with_traceback(None)
    ask = self._asks.setdefault(key, Ask(key, make))
    self._kept_order += 1
    ask.order, ask.make, ask.now = self._kept_order, make, ask.now or now
    if ask.now or a is None and error is None:
      ask.due = 0
    elif ask.due is None:
      ask.due = max(again, a.made + max(self.PACE, self.LOAD * a.took) if a else 0)
    if self._kept_worker is None or not self._kept_worker.is_alive():
      self._kept_worker = threading.Thread(target=self.kept_work, name="answers", daemon=True)
      self._kept_worker.start()
    self._kept_cv.notify_all()
    return ask

  def forget(self, name):
    """The answers about a study (one deleted)."""
    with self._kept_cv:
      for d in (self._kept, self._kept_failed):
        for k in [k for k in d if k.split(":")[1:2] == [name]]:
          del d[k]

  # making
  def kept_work(self):
    """The thread that makes them, one at a time: the user's own first, then the last asked for."""
    cv = self._kept_cv
    while True:
      with cv:
        while not (due := [x for x in self._asks.values() if x.due <= self.kept_clock()]):
          soon = min((x.due - self.kept_clock() for x in self._asks.values()), default=None)
          if not cv.wait(self.IDLE if soon is None else max(0, soon)) and not self._asks:
            self._kept_worker = None
            return
        ask = self._asks.pop(max(due, key=lambda x: (x.now, x.order)).key)
        was = self._kept.get(ask.key)
      a = failed = None
      try:
        a = was if was and self.still(was, look=True) else self.make_answer(ask.make, was)
      except BaseException as e:  # (its askers wait)
        failed = e
        log.error(f"{ask.key}: {failed}", exc_info=failed)
      with cv:
        if failed is None:
          self._kept_failed.pop(ask.key, None)
          self._kept.pop(ask.key, None)
          self._kept[ask.key] = a
          self.kept_few()
        else:
          self._kept_failed[ask.key] = self.kept_clock() + self.AGAIN, failed
        ask.answer, ask.failed, ask.done = a, failed, True
        told = ask.told or bool(was and a and a.etag != was.etag)
        cv.notify_all()
      if told:
        self.tell()

  def make_answer(self, make, was: Answer | None) -> Answer:
    a, t = Answer(), self.kept_clock()
    a.error, a.at, obj = None, time.time(), None
    with self.watching() as db:  # (before it is begun: a write meanwhile is looked into)
      a.version = db.execute("PRAGMA data_version").fetchone()[0]
    with self.one_answer(record=True):
      self._one.until = t + self.GOOD
      try:
        obj = make()
      except (ValueError, NotFound) as e:
        a.error = e.with_traceback(None)
        self.good_for(self.GOOD_ERROR)
      a.rows, a.seen, a.until = self._one.seen_rows, self._one.seen, self._one.until
    a.data = json.dumps(obj if a.error is None else {"error": [type(a.error).__name__, str(a.error)]}).encode()
    a.etag = body_etag(a.data)
    if was and was.etag == a.etag:
      a.data, a.gz = was.data, was.gz
    else:
      a.gz = gzip.compress(a.data, 6) if len(a.data) > 1024 else None
    a.made = self.kept_clock()
    a.took = a.made - t
    return a

  def kept_few(self):
    """Not more than ANSWERS, nor ANSWERS_MB: those asked for longest ago go (not the summaries: small, one per study)."""
    size, big = sum(a.size() for a in self._kept.values()), [k for k in self._kept if not k.startswith("summary:")]
    while len(big) > 1 and (len(big) > self.ANSWERS or size > self.ANSWERS_MB * 1e6):
      size -= self._kept.pop(big.pop(0)).size()
    if len(self._kept_failed) > self.ANSWERS:
      self._kept_failed = {k: v for k, v in self._kept_failed.items() if v[0] > self.kept_clock()}
    if len(self._looked) > 2000:
      self._looked.clear()
