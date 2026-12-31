"""The yard: the database, the configuration, the machines; the rest comes from its parts."""

from __future__ import annotations
import contextlib
import queue
import sqlite3
import threading
import time
import tomllib
from pathlib import Path

from .hub import NotFound
from .asks import Asks
from .attention import Attention
from .cleanup import Cleanup
from .clones import clone_root, snapshot_look
from .common import BATCH_ITEMS, COLUMNS, POINT_SEQ, SCHEMA, SNAPSHOT_TTL, TRIGGERS, VERSION
from .config import Config
from .editing import Editing
from .events import Events
from .jobs import Jobs
from .kept import Kept
from .looks import Looks
from .machines import Machine
from .oneconn import MASTER_HINT
from .machinetest import TESTS_AT_ONCE, MachineTest
from .names import base_of
from .params import base_variant, split_instance
from .remotes import Remotes
from .runs import Runs
from .runs.migrate import open_pool
from .history import History
from .render import Render
from .status import Status
from .studies import study_files
from .tunnel import Tunnels


class Yard(Editing, Cleanup, MachineTest, Render, Remotes, Status, Jobs, Runs, History, Events, Attention, Tunnels, Kept, Looks, Asks):
  def __init__(self, state_dir: Path, config_path: Path):
    self.dir, self.config_path = state_dir, config_path
    self.logs = state_dir / "logs"
    for d in (self.dir, self.logs, Path.home() / ".ssh"):
      d.mkdir(parents=True, exist_ok=True)
    self.lock = threading.RLock()
    self.wake = threading.Event()
    self.contact: dict[str, dict] = {}
    self.snapshots: dict = {}  # (code, source) -> (time, snapshot or error)
    self.locals: dict = {}  # (clone, branch, current) -> (time, local_state)
    self.compared: dict = {}  # (clone, a, b) -> what git said (counts, ancestry): commits do not change
    self.tails: dict[int, str] = {}  # running build -> its log as read last
    self.progress: dict[int, dict] = {}  # running build -> parse_progress of its log, with t0, p0, eta
    self.memory: dict[int, dict] = {}  # running build -> memory of its processes and of the machine (track_memory)
    self.live_counts: dict[int, list] = {}  # running build -> [warning lines, error lines] so far
    self.poll_errors: dict[str, str] = {}
    self._copying: set[int] = set()  # the runs whose files are copied back, or wait for it (runs/collect.py)
    self._copies_off: dict[str, str] = {}  # {machine: why none is copied from it, as said}
    self.version = 0  # changes whenever something the page shows changed
    self.version_cv = threading.Condition()  # (waited on by the page's event streams)
    self.starting: list[threading.Thread] = []  # builds being shipped and launched
    self._config, self.config_error = None, None
    self._renaming = False  # (a Save that renames: the configuration is the new one, its builds and runs go along)
    self._scanning = False  # (the configuration read anew, its changes not in the history yet: config waits for them)
    self._one = threading.local()  # (one_answer: the configuration and the rows its thread answers from; showing; as_config)
    self._readers = queue.LifoQueue(8)  # (connections that only read: reading)
    self.cleanups_lock = threading.RLock()
    self.tests_lock, self._tests = threading.RLock(), {}  # (machinetest.py: the tests in the background, by key)
    self.tests_gate, self._tests_all = threading.BoundedSemaphore(TESTS_AT_ONCE), None  # (Test all: so many at a time; its last)
    self.kept_init()
    self.asks_init()
    self.looks_init()
    self._render_all = None  # (the saved configuration, its roots, render_all of it, the scans it read)
    # (a database of before: its runs in one pool per study first; the studies with files still to move: studies())
    self.pool_left = open_pool(state_dir / "shipyard.sqlite", lambda: study_files(Config(config_path)))
    self.db = sqlite3.connect(state_dir / "shipyard.sqlite", check_same_thread=False, timeout=30)
    self.db.row_factory = sqlite3.Row
    self.db.execute("PRAGMA journal_mode=WAL")
    self.db.executescript(SCHEMA)
    added = [(table, col) for table, col, _ in COLUMNS if col not in {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}]
    for table, col, decl in COLUMNS:
      if (table, col) in added:
        self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    if ("attempts", "limit_s") in added:
      self.fill_limits()
    for sql in TRIGGERS:  # (a run's history: they name columns of COLUMNS)
      self.db.execute(sql)
    was = self.db.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='batch_items'").fetchone()
    if not was or was[0] != BATCH_ITEMS:  # (its columns too: of COLUMNS)
      self.db.execute("DROP VIEW IF EXISTS batch_items")
      self.db.execute(BATCH_ITEMS)
    for sql in POINT_SEQ:
      self.db.execute(sql)
    if self.db.execute("PRAGMA user_version").fetchone()[0] < VERSION:  # (a new one)
      self.db.execute(f"PRAGMA user_version={VERSION}")
    self.db.commit()
    self.history_init()
    self.refused_init()
    self.events_init()  # (after what puts runs of before right: the log's past tells of them as they are)

  # database
  def q(self, sql, args=()) -> list[dict]:
    """The rows; within one_answer each query asked once, until this shipyard writes (also past x: total_changes)."""
    kept = getattr(self._one, "rows", None)
    if kept is None:
      return self.rows_now(sql, args)
    if self._one.changes != (now := (self.db.total_changes, self.db.in_transaction)):  # (a write is seen beside it once it is committed)
      kept.clear()
      self._one.changes = now
    if (rows := kept.get(key := (sql, tuple(args)))) is None:
      rows = self.rows_now(sql, args)
      if not (self.lock._is_owned() and self.db.in_transaction):  # (amid a write of its own that may be taken back: not kept)
        kept[key] = rows
      self.saw_rows(key, rows)
    return [r.copy() for r in rows]  # (the caller may change them)

  def rows_now(self, sql, args=()) -> list[dict]:
    """The rows as the database has them: on a connection that only reads where the thread only shows, else under
    the lock."""
    if self.only_shows():
      with self.reading() as db:
        return [dict(r) for r in db.execute(sql, args)]
    with self.lock:
      return [dict(r) for r in self.db.execute(sql, args)]

  @contextlib.contextmanager
  def showing(self):
    """What this thread reads in it is only shown: it waits for no Submit and no Save under way, and has what is committed
    by then. Not for what acts on what it reads (the scheduler, the polls, a POST): that waits for the lock, so that it
    never sees half of one (a Submit's runs there, their builds not asked for yet: they would go in with the old ones)."""
    was, self._one.shows = getattr(self._one, "shows", False), True
    try:
      yield
    finally:
      self._one.shows = was

  def only_shows(self) -> bool:
    """Whether this thread reads beside the one that holds the lock: it only shows (showing, one_answer). Not if it holds
    the lock itself: it must see what it has not committed yet."""
    return (getattr(self._one, "shows", False) or getattr(self._one, "on", False)) and not self.lock._is_owned()

  @contextlib.contextmanager
  def reading(self):
    """A connection that only reads, of those kept (a new one when all are in use): the database is in WAL mode, one who reads
    waits for nobody who writes."""
    try:
      db = self._readers.get_nowait()
    except queue.Empty:
      db = self.read_only()
    try:
      yield db
    except BaseException:  # (maybe amid its rows: it would go on seeing the database as it was)
      db.close()
      raise
    try:
      self._readers.put_nowait(db)
    except queue.Full:
      db.close()

  def read_only(self) -> sqlite3.Connection:
    db = sqlite3.connect(self.dir / "shipyard.sqlite", check_same_thread=False, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db

  def x(self, sql, args=()) -> tuple[int, int]:
    """(lastrowid, rowcount)"""
    with self.lock:
      own = not self.db.in_transaction
      try:
        cur = self.db.execute(sql, args)
        self.db.commit()
      except BaseException:  # (also a value it cannot take: half an emoji, a number too large)
        if own and self.db.in_transaction:  # (not left open: what is written next would be in it)
          self.db.rollback()
        raise
    self.rows_anew()
    self.tell()
    return cur.lastrowid, cur.rowcount

  def rows_anew(self):
    """What q keeps within one_answer, in this thread, is read again: something was written."""
    if getattr(self._one, "rows", None):
      self._one.rows.clear()

  def one(self, sql, args=(), what="Not found") -> dict:
    """The first row; none: NotFound(what), a sentence the page shows ('No build 12')."""
    rows = self.q(sql, args)
    if not rows:
      raise NotFound(what)
    return rows[0]

  def changed(self):
    """Something the page shows changed."""
    self.tell()

  def tell(self):
    """The pages look again: something changed, or an answer they were told is being worked out is there."""
    with self.version_cv:
      self.version += 1
      self.version_cv.notify_all()

  def wait_change(self, version, timeout: float) -> int:
    """The version once it is not version any more, or after timeout (then maybe still version)."""
    with self.version_cv:
      self.version_cv.wait_for(lambda: self.version != version, timeout)
      return self.version

  def setting(self, key, default=None):
    rows = self.q("SELECT value FROM settings WHERE key=?", (key,))
    return rows[0]["value"] if rows else default

  def set_setting(self, key, value):
    self.x("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))

  # configuration
  def config(self) -> Config:
    """The configuration, read again when one of its files changed (not within one_answer); raises its error. Within
    as_config: that one."""
    if (one := getattr(self._one, "cfg", None)) is not None:
      return one
    c = self._config
    if self.only_shows() and not self._renaming and not self._scanning and c is not None and c.path == self.config_path and c.stamp() == c.mtime:
      return self.config_read(c)
    with self.lock:
      c = self._config
      if c is None or c.stamp() != c.mtime or c.path != self.config_path:
        was = self.config_error if c is None else None
        try:
          self._config, self.config_error = Config(self.config_path), None
        except (ValueError, tomllib.TOMLDecodeError, OSError) as e:
          self._config, self.config_error = None, f"{self.config_path}: {e}"
        self.snapshots.clear()
        if self._config is not None or self.config_error != was:  # (the same error again: no news; else each page's
          self.changed()                                              # state, reading it, would ask for its state again)
        if self._config is not None:  # (what changed outside shipyard: kept in the history; who only shows waits for it)
          self._scanning = True
          try:
            self.history_scan_config(self._config)
          finally:
            self._scanning = False
      return self.config_read(self._config)

  def config_read(self, c: Config | None) -> Config:
    self.saw("config", None, c.mtime if c is not None else self.config_error)
    if c is None:
      raise ValueError(self.config_error)
    if getattr(self._one, "on", False):
      self._one.cfg = c
    return c

  @contextlib.contextmanager
  def as_config(self, cfg: Config):
    """config() in it, in this thread only, is cfg: one not saved (a draft), to render with."""
    was, self._one.cfg = getattr(self._one, "cfg", None), cfg
    try:
      yield
    finally:
      self._one.cfg = was

  @contextlib.contextmanager
  def one_answer(self, record=False):
    """One look for one answer: config() in it, in this thread, is the one it read first, also when a code or a machine
    is changed or deleted meanwhile (then the next answer's), and q() asks each query once (until something is written).
    One in another: the outer one goes on. For what only reads (as showing: it waits for no Submit): not what writes and
    then waits or asks a machine. record: what it is made from is written down (kept.py)."""
    if getattr(self._one, "on", False):
      yield
      return
    cfg = getattr(self._one, "cfg", None)  # (as_config's)
    self._one.on, self._one.rows, self._one.changes = True, {}, None
    self._one.seen, self._one.seen_rows = ({}, {}) if record else (None, None)
    self._one.partly = self._one.lacks = False
    try:
      yield
    finally:
      self._one.on, self._one.cfg, self._one.rows = False, cfg, None
      self._one.seen = self._one.seen_rows = None
      self._one.partly = self._one.lacks = False

  one_config = one_answer  # (its name before)

  def config_mtime(self) -> float:
    """The newest modification time of the configuration's files (those config() looks at; of one that does not read:
    its main file, machines/ and codes/) and of their directories (a file added or removed): the page's live reload."""
    c, d = self._config, self.config_path.parent
    files = {Path(f) for f, _ in c.mtime} if c is not None else {self.config_path}
    files |= {d, d / "machines", d / "codes", *d.glob("machines/*.toml"), *d.glob("codes/*.toml")}
    out = 0.0
    for f in files:
      try:
        out = max(out, f.stat().st_mtime)
      except OSError:
        pass
    return out

  def machine(self, name) -> Machine:
    """The machine (ssh, root, max_builds) of a machine or target (M%E: M)."""
    cfg = self.config()
    base = base_of(name)
    if base not in cfg.machines or (name != base and name not in cfg.targets):
      raise ValueError(f"No machine {name!r}")
    return Machine(self, base, cfg.machines[base], self.setting(f"disconnected:{base}") == "1")

  def contact_ok(self, name):
    c = self.contact.setdefault(name, {})
    if c.get("error"):
      self.hosts_anew()
      self.changed()
    c["ok_at"] = time.time()
    c.pop("error", None)
    c.pop("error_since", None)

  def contact_failed(self, name, error):
    """(error_since: when it began to fail, for the log's disconnected: events.py)"""
    c = self.contact.setdefault(name, {})
    c.update(error=error, error_at=time.time(), error_since=c.get("error_since") or time.time())
    self.hosts_anew()
    self.changed()

  def root(self, m: Machine, resolve=True) -> str | None:
    """The root directory on the machine (asked once, then remembered for its root setting)."""
    key = f"root:{m.name}:{m.root_expr}"
    r = self.setting(key)
    if r is None and resolve:
      r = m.resolve_root()
      self.set_setting(key, r)
    return r

  def root_was(self, m: Machine) -> str | None:
    """The root of a machine whose host was changed, as the host before had it, until its new one is asked (forget_roots;
    else None): what was built is not stale by that alone."""
    return None if self.root(m, resolve=False) else self.setting(f"old_root:{m.name}:{m.root_expr}")

  # what is built where
  def source_of(self, code, variant="default", cfg=None) -> tuple[str | None, bool]:
    """What a variant of a code is built from: (branch, tag or commit, None) and whether the current state of
    the clone with untracked files (current = true); the variant's setting, else the code's. Neither: what
    is checked out, with the uncommitted changes of tracked files."""
    c, variant = (cfg or self.config()).codes[code], base_variant(variant)
    for layer in (c.get("variants", {}).get(variant, {}), c):
      if layer.get("current") or (layer is c and layer.get("untracked")):
        return None, True
      if str(layer.get("branch") or "").strip():
        return layer["branch"].strip(), False
    return None, False

  def snapshot(self, code, variant="default", fresh=False) -> dict:
    """{sha, base, branch, dirty, subject} of what is built of the code's variant now (from its local clone), or {error}.
    A study build with a pinned commit: that commit, always."""
    source = self.source_of(code, variant)
    pin = split_instance(variant)[2]
    return self.snapshot_of(code, ("pin", pin) if pin else source, fresh)

  def ref_snapshot(self, code, ref, fresh=False) -> dict:
    """{sha, branch, subject} of a branch, tag or commit of the code (in its local clone, else origin/REF), or {error}."""
    return self.snapshot_of(code, ("ref", ref), fresh)

  def snapshot_of(self, code, source, fresh=False) -> dict:
    """That of a source: source_of's, ("pin", a commit) or ("ref", a branch, tag or commit). For an answer of the page that is
    kept the last look there is (looks.py), else one at most a few seconds old."""
    try:
      path = self.clone_path(code)
    except KeyError as e:  # (a code no longer there)
      return {"error": str(e)}
    if self.recording() and not fresh:
      return self.clone_look("clone", (path, source))
    t, snap = self.snapshots.get((code, source), (0, None))
    if fresh or time.time() - t > SNAPSHOT_TTL:
      at = self.kept_clock()
      snap = self.looked("clone", (path, source), at, snapshot_look(path, source), known=True)
      self.snapshots[(code, source)] = (time.time(), snap)
    return snap

  def clone_path(self, code) -> str:
    """A code's local clone (~ filled in)."""
    return clone_root(self.config().codes[code]["path"])

  # connections
  def connections(self) -> dict:
    """{machine (over ssh): its connection: host, state (disconnected, error: its last call failed, open, closed, checking:
    not looked at yet), error, poll_error, ok_at, hint}}: whether it is open as looked at last (looks.py), the rest as it
    is. No machine is asked here."""
    try:
      machines = self.config().machines
    except ValueError:
      machines = {}
    off = {r["key"] for r in self.q("SELECT key FROM settings WHERE key LIKE 'disconnected:%' AND value='1'")}
    ms = [m for n, c in machines.items() if not (m := Machine(self, n, c, f"disconnected:{n}" in off)).local]
    is_open, res = self.hosts_open([m.host for m in ms if not m.disconnected]), {}
    for m in ms:
      c = dict(self.contact.get(m.name, {}))
      state = ("disconnected" if m.disconnected else "error" if c.get("error")
               else {None: "checking", True: "open", False: "closed"}[is_open[m.host]])
      res[m.name] = {"host": m.host, "state": state, "error": c.get("error", ""), "ok_at": c.get("ok_at"),
                     "poll_error": self.poll_errors.get(m.name, ""), "hint": f"{MASTER_HINT} {m.host}"}
    self.saw("connections", None, self.said_of(res))
    return res

  def connected_by_hand(self, name):
    """A machine connected (the page, shipyard connect): no longer disconnected, in the log."""
    self.set_setting(f"disconnected:{name}", "0")
    self.contact.get(name, {}).pop("error", None)
    self.contact.get(name, {}).pop("error_since", None)
    self.event("connect", "machine", name, "connected")

  def connection(self, name, action) -> str:
    m = self.machine(name)
    name = m.name
    if m.local:
      raise ValueError("This machine needs no connection")
    try:
      if action == "disconnect":
        self.set_setting(f"disconnected:{name}", "1")
        out = m.disconnect() + " Shipyard makes no calls to it until you connect it again."
        self.event("disconnect", "machine", name, "disconnected")
        return out
      out = (m.disconnect() + "\n" if action == "reconnect" else "") + m.connect()
      self.connected_by_hand(name)
      return out
    finally:
      self.hosts_anew(m.host)
      self.changed()
      self.wake.set()
