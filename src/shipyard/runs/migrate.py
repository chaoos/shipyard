"""One pool of runs per study: the runs of before (real runs NAME, the trial NAME#trial, kept trials NAME#kept:K) put
into it, once per database. Nothing of a run is lost: the database is copied first, its rows change in one
transaction, the files then move one run at a time, each step done again if it was cut short; what is not surely the
same stays where it is. The way back: the copy, and the table moves."""

from __future__ import annotations
import errno
import filecmp
import json
import os
import shutil
import sqlite3
import stat
import time
import tomllib
from collections import Counter, defaultdict
from contextlib import closing, contextmanager, suppress
from pathlib import Path

from ..common import COLUMNS, log
from ..names import base_of
from ..studies import TRIAL, kept_of, run_dir_name, run_name, split_key
from .collect import Collecting
from .helpers import UNDER_WAY

VERSION = 1  # (PRAGMA user_version of a database with one pool)
COPY = ".before-one-pool"  # (the database before, beside it: shipyard.sqlite.before-one-pool, .2, .3 …)
UNSETTLED = "one-pool:"  # (a setting per study that was not listed: what its files say of its runs is still to look at)

TABLES = [
  # what one Try or one Run submitted: #id
  """CREATE TABLE IF NOT EXISTS batches (
  id INTEGER PRIMARY KEY AUTOINCREMENT, study TEXT, kind TEXT,  -- try, run
  created REAL, note TEXT,
  counts INTEGER NOT NULL DEFAULT 1)  -- 0: none of its runs is a repeat of the study""",
  # a study's runs; an id is never used again (the directories are named by it)
  """CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, study TEXT NOT NULL, target TEXT NOT NULL, pkey TEXT NOT NULL,
  rep INTEGER NOT NULL,    -- the {repeat} it was submitted with (the r1, r2 shown: worked out)
  slug TEXT, point TEXT,   -- point: JSON of its values
  variant TEXT,            -- the build it runs: a study build (VARIANT[...]) or the variant
  build INTEGER, state TEXT,  -- waiting (for its build), submitting, pending, running, completed, failed, timeout, oom, ...
  reason TEXT, est_start TEXT, array INTEGER, task INTEGER, job TEXT, run_dir TEXT, run_env TEXT, attempt INTEGER,
  queued REAL, submitted REAL, started REAL, finished REAL, exit_code TEXT, nodelist TEXT, nnodes INTEGER,
  elapsed REAL, node_hours REAL, metrics TEXT, problems TEXT, error TEXT,
  batch INTEGER,           -- the Try or Run it is of
  dont_count INTEGER,      -- 1: no repeat of the study; or a JSON list of the points (slugs) it is none of
  assumed TEXT,            -- JSON {name: value}: what it is taken to have had of a value added since
  asked TEXT,              -- JSON: the patterns asked for when its files were copied back
  fetched TEXT,            -- JSON {pattern: {what, at}}: what Fetch said of each since
  dir_gone INTEGER)        -- 1: run_dir is another run's now""",
  # a job array (Slurm) or a sequence of runs (the shell launcher)
  """CREATE TABLE IF NOT EXISTS arrays (
  id INTEGER PRIMARY KEY AUTOINCREMENT, study TEXT, target TEXT, variant TEXT, build INTEGER, launcher TEXT, job TEXT,
  jobdir TEXT, script TEXT, submitted REAL)""",
  # a change accepted for a run (Accept as current)
  "CREATE TABLE IF NOT EXISTS accepted (run INTEGER, fp_then TEXT, fp_now TEXT, at REAL, PRIMARY KEY (run, fp_now))",
  # selections of runs saved under a name
  "CREATE TABLE IF NOT EXISTS selections (study TEXT, name TEXT, spec TEXT, PRIMARY KEY (study, name))",
  # names of a study's versions (version: its id in versions)
  "CREATE TABLE IF NOT EXISTS version_names (study TEXT, version INTEGER, name TEXT, PRIMARY KEY (study, version))",
  # each run of before: where it was (old_run, old_study: its key, old_rep; src: its files in the study's directory)
  # and where it is (run, dest); done: 0 its files still to move, 1 moved (or it had none), 2 left at src: a further
  # copy of the run's files that is not the same
  """CREATE TABLE IF NOT EXISTS moves (
  id INTEGER PRIMARY KEY, run INTEGER, old_run INTEGER, old_study TEXT, old_rep INTEGER, src TEXT, dest TEXT,
  done INTEGER NOT NULL DEFAULT 0)"""]
INDEXES = ["CREATE INDEX IF NOT EXISTS runs_state ON runs (state)",
           "CREATE INDEX IF NOT EXISTS runs_point ON runs (study, target, pkey)",
           "CREATE INDEX IF NOT EXISTS moves_old ON moves (old_run)"]


class Busy(RuntimeError):
  """Another process has the database open: nothing was changed."""


def study_files_of(files) -> dict[str, Path]:
  """{name: study file} of the study files listed, for migrate: not one that does not read, nor two of one name."""
  out, twice = {}, set()
  for f in map(Path, files):
    try:
      name = str(tomllib.loads(f.read_text()).get("name") or f.parent.name)
    except (OSError, ValueError):
      continue
    if name in out:
      twice.add(name)
    out[name] = f
  return {k: f for k, f in out.items() if k not in twice}


def migrate(path, studies: dict) -> dict:
  """The database at path (none: nothing) with one pool of runs per study. studies: {name: its study file} of those
  listed; the others' rows change too, their files once they are listed (migrate again: each time shipyard opens it).
  Before another connection of this process has it open. {copy: the database as it was (None: it had one pool
  already), studies: {name: {runs, batches, …}}, left: further copies not removed, missing: runs whose files are not
  there, errors}. Busy: another process has it open."""
  path, out = Path(path), {"copy": None, "studies": {}, "left": [], "missing": [], "errors": []}
  if not path.is_file():
    return out
  with closing(connect(path)) as db:
    if needed(db):
      try:
        alone(db)
        if needed(db):  # (not done by another meanwhile)
          out["copy"] = str(copy_database(db, path))
          log.info(f"one pool of runs per study: the database as it was: {out['copy']}")
          with transaction(db, "EXCLUSIVE"):
            pool_rows(db, studies, out)
      finally:
        shared(db)
    move_files(db, studies, out)
  return out


def connect(path) -> sqlite3.Connection:
  db = sqlite3.connect(path, timeout=10, isolation_level=None)  # (no transaction but those begun here)
  db.row_factory = sqlite3.Row
  return db


@contextmanager
def transaction(db, kind="IMMEDIATE"):
  db.execute(f"BEGIN {kind}")
  try:
    yield
    db.execute("COMMIT")
  except BaseException:
    if db.in_transaction:
      db.execute("ROLLBACK")
    raise


def needed(db) -> bool:
  """Whether the runs are those of before: one per study, target, point and repeat."""
  return any(r["origin"] == "u" for r in db.execute("PRAGMA index_list(runs)"))


def pending(db) -> set[str]:
  """The studies with files still to move (or to look at), once they are listed."""
  return ({split_key(r["old_study"])[0] for r in db.execute("SELECT DISTINCT old_study FROM moves WHERE done=0")}
          | {r["key"][len(UNSETTLED):] for r in db.execute("SELECT key FROM settings WHERE substr(key, 1, ?)=?", (len(UNSETTLED), UNSETTLED))})


def alone(db):
  """No other process has the database open, and none opens it until shared(): else Busy, nothing changed."""
  try:
    mode = db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]  # (fails while another has it open)
    db.execute("PRAGMA locking_mode=EXCLUSIVE")
    with transaction(db, "EXCLUSIVE"):  # (its lock stays)
      mode = db.execute("PRAGMA journal_mode").fetchone()[0] if mode == "delete" else mode
  except sqlite3.OperationalError as e:
    if "locked" not in str(e) and "busy" not in str(e):
      raise
    mode = None
  if mode != "delete":
    raise Busy("another shipyard has the database open, and its runs are to be put into one pool per study first (once): "
               "stop the running shipyard (serve, drive, study drive), then start this one again")


def shared(db):
  """As before alone(): others may open it (journal mode WAL)."""
  with suppress(sqlite3.OperationalError):
    db.execute("PRAGMA locking_mode=NORMAL")
    db.execute("SELECT 1 FROM sqlite_master").fetchone()  # (the lock let go)
    db.execute("PRAGMA journal_mode=WAL").fetchone()


def copy_database(db, path: Path) -> Path:
  """The database as it is, beside it (never over an earlier copy; in its place once it is whole)."""
  part, n = path.with_name(path.name + COPY + ".part"), 1
  part.unlink(missing_ok=True)
  with closing(sqlite3.connect(part)) as to:
    part.chmod(stat.S_IMODE(path.stat().st_mode))
    db.backup(to)
    count = "SELECT COUNT(*), TOTAL(id) FROM runs"
    if to.execute("PRAGMA quick_check").fetchone()[0] != "ok" or tuple(to.execute(count).fetchone()) != tuple(db.execute(count).fetchone()):
      raise RuntimeError(f"{part}: the copy of the database is not whole: nothing was changed")
  with open(part, "rb") as f:
    os.fsync(f.fileno())
  while (dest := path.with_name(path.name + COPY + (f".{n}" if n > 1 else ""))).exists():
    n += 1
  part.rename(dest)
  return dest


# the rows (one transaction)
def runs_path(key: str) -> str:
  """Where the files of the runs under a key of before were, in the study's directory."""
  _, t = split_key(key)
  return f"trial/kept/{kept_of(t)}/runs" if kept_of(t) is not None else "trial/runs" if t else "runs"


def parsed(text, default):
  try:
    v = json.loads(text or "null")
  except ValueError:
    return default
  return v if isinstance(v, type(default)) else default


def pool_rows(db, studies: dict, out: dict):
  """(in a transaction) The tables made anew, the rows of every place in one pool, each run once, in batches."""
  now, n_old = time.time(), db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
  for t in ("runs", "arrays"):
    db.execute(f"ALTER TABLE {t} RENAME TO {t}_before")
  for sql in TABLES:
    db.execute(sql)
  for t in ("runs", "arrays"):
    have = {r["name"]: r["type"] for r in db.execute(f"PRAGMA table_info({t}_before)")}
    mine = {r["name"] for r in db.execute(f"PRAGMA table_info({t})")}
    for name, decl in {**{c: d for tt, c, d in COLUMNS if tt == t}, **have}.items():
      if name not in mine:
        db.execute(f'ALTER TABLE {t} ADD COLUMN "{name}" {decl}')
    cols = ", ".join(f'"{c}"' for c in have)
    db.execute(f"INSERT INTO {t} ({cols}) SELECT {cols} FROM {t}_before")
  arrays = {a["id"]: a for a in db.execute("SELECT id, study, job FROM arrays").fetchall()}
  for a in arrays.values():
    db.execute("UPDATE arrays SET study=? WHERE id=?", (split_key(a["study"] or "")[0], a["id"]))
  rows = []
  for r in db.execute("SELECT id, study, target, pkey, rep, slug, state, array, job, queued, submitted, started, finished, run_dir, run_env FROM runs"):
    r = dict(r)
    r["ran"] = parsed(r.pop("run_env"), {}).get("ran_rep")  # (a run moved: the repeat it ran as)
    r["name"], r["place"] = split_key(r["study"])
    rows.append(r)
  top = {"runs": max([r["id"] for r in rows], default=0), "arrays": max([*arrays, *(r["array"] or 0 for r in rows)], default=0)}
  for r in rows:
    if r["array"] is None and not r["job"] and not r["started"]:  # (never ran: what the run before it in its place left)
      db.execute("UPDATE runs SET run_dir=NULL, run_env=NULL, copied=NULL, computed=NULL, settings=NULL WHERE id=?", (r["id"],))
      r["run_dir"] = r["ran"] = None
    elif r["state"] in UNDER_WAY:  # (what it copies back is to come: this was the run's before it)
      db.execute("UPDATE runs SET copied=NULL WHERE id=?", (r["id"],))
    a = arrays.get(r["array"])  # (its id was used again: the job tells)
    if r["array"] is not None and (a is None or split_key(a["study"] or "")[0] != r["name"] or r["state"] not in UNDER_WAY
                                   and r["job"] and a["job"] and r["job"].split("_")[0] != a["job"].split("_")[0]):
      db.execute("UPDATE runs SET array=NULL WHERE id=?", (r["id"],))
  runs, copies = one_each(rows)
  for r in copies:
    db.execute("DELETE FROM runs WHERE id=?", (r["id"],))
  batches = batch_rows(db, runs)
  owner = {}
  for r in sorted(runs, key=lambda r: (r["submitted"] or 0, r["queued"] or 0, r["id"])):  # (the last one's it is)
    if r["run_dir"]:
      owner[(base_of(r["target"]), r["run_dir"])] = r["id"]
  for r in runs:
    db.execute("UPDATE runs SET study=?, rep=?, batch=?, dir_gone=? WHERE id=?",
               (r["name"], r["ran"] if isinstance(r["ran"], int) else r["rep"], r["batch"],
                1 if r["run_dir"] and owner[(base_of(r["target"]), r["run_dir"])] != r["id"] else None, r["id"]))
  # the files: each run's own first (the newest first: of runs that had one directory here it has the files), then
  # the further copies (one takes the run's place if its own files are not there)
  for r in [*sorted(runs, key=lambda r: (-(r["submitted"] or 0), -r["id"])), *copies]:
    at, run = run_dir_name(r["target"]), r.get("of") or r
    src = f"{runs_path(r['study'])}/{at}/{r['slug']}/r{r['rep']}" if r["slug"] else None
    db.execute("INSERT INTO moves (run, old_run, old_study, old_rep, src, dest, done) VALUES (?, ?, ?, ?, ?, ?, ?)",
               (run["id"], r["id"], r["study"], r["rep"], src, f"runs/{at}/{run['slug']}/{run['id']}" if src else None, 0 if src else 1))
  if db.execute("SELECT 1 FROM sqlite_master WHERE name='versions'").fetchone():  # (the study's version then, where the history has it)
    db.execute("UPDATE runs SET settings=(SELECT v.id FROM versions v WHERE v.kind='studies' AND v.name=runs.study AND v.at<=runs.submitted "
               "AND COALESCE(v.origin, '')!='deleted' "
               "ORDER BY v.at DESC, v.id DESC LIMIT 1) WHERE settings IS NULL AND job IS NOT NULL AND submitted IS NOT NULL")
  names = dict.fromkeys(sorted(r["name"] for r in rows))
  for name in names:
    t = parsed((db.execute("SELECT value FROM settings WHERE key=?", (f"trial:{name}",)).fetchone() or [None])[0], {})
    warm_of_place(db, name + TRIAL, warmup_of(t))
  db.execute("DELETE FROM settings WHERE substr(key, 1, 6)='trial:'")
  for name in names:
    if not settle(db, name, studies.get(name)):
      db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (UNSETTLED + name, str(now)))
  for t in ("runs", "arrays"):
    db.execute(f"DROP TABLE {t}_before")
    db.execute("DELETE FROM sqlite_sequence WHERE name=?", (t,))
    db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (t, top[t]))  # (no id of before again)
  for sql in INDEXES:
    db.execute(sql)
  n_new, n_moves, n_lost = (db.execute(x).fetchone()[0] for x in (
    "SELECT COUNT(*) FROM runs", "SELECT COUNT(DISTINCT old_run) FROM moves", "SELECT COUNT(*) FROM moves WHERE run NOT IN (SELECT id FROM runs)"))
  if n_new + len(copies) != n_old or n_moves != n_old or n_lost:
    raise RuntimeError(f"{n_old} runs before, {n_new} and {len(copies)} copies after: nothing was changed")
  db.execute(f"PRAGMA user_version={VERSION}")
  for name in names:
    e = out["studies"][name] = {"runs": sum(r["name"] == name for r in runs), "batches": batches[name],
                                "copies": sum(r["name"] == name for r in copies), "listed": name in studies}
    log.info(f"study {name}: one pool of {e['runs']} runs in {e['batches']} batches"
             + (f" ({e['copies']} further copies of them, of kept trials)" if e["copies"] else "")
             + ("" if e["listed"] else "; not listed: its files are moved once it is"))


def one_each(rows: list[dict]) -> tuple[list, list]:
  """(the runs, each once; the further copies of them, of: the run). A kept trial has copies of the trial's runs: the
  same point and repeat, queued, submitted and job. The real run's row (it was a trial's), else the trial's, else
  the newest copy's."""
  kept: dict = {}
  runs, copies, seen = [], [], set()
  for r in sorted(rows, key=lambda r: (0 if not r["place"] else 1 if r["place"] is True else 2, -(kept_of(r["place"]) or 0), r["id"])):
    k = (r["name"], r["target"], r["pkey"], r["ran"] if r["ran"] is not None else r["rep"], r["queued"], r["submitted"], r["job"])
    if not any(k[4:]) or not r["place"] and not r["job"]:  # (nothing to tell by)
      k = (*k, r["id"])
    while (k, r["study"]) in seen:  # (two of one place: two runs)
      k = (*k, r["id"])
    seen.add((k, r["study"]))
    if k in kept:
      copies.append({**r, "of": kept[k]})
    else:
      kept[k] = r
      runs.append(r)
  return runs, copies


def batch_rows(db, runs: list[dict]) -> Counter:
  """A batch per click on Try or Run: the runs queued together (those of before that was kept: one); the trial's do not
  count. Sets each run's batch; how many per study."""
  calls = defaultdict(list)
  for r in runs:
    calls[(r["name"], "try" if r["place"] else "run", r["queued"])].append(r)
  at = {k: k[2] or min([t for r in rs for t in (r["submitted"], r["started"], r["finished"]) if t], default=None) for k, rs in calls.items()}
  n = Counter()
  for k in sorted(calls, key=lambda k: (at[k] or 0, k[0], k[1], k[2] or 0)):
    b = db.execute("INSERT INTO batches (study, kind, created, note, counts) VALUES (?, ?, ?, ?, ?)",
                   (k[0], k[1], at[k], "before batches" if k[2] is None else "trial" if k[1] == "try" else None, int(k[1] == "run"))).lastrowid
    n[k[0]] += 1
    for r in calls[k]:
      r["batch"] = b
  return n


def warmup_of(d: dict) -> int:
  """The warm-up runs of a place of before ({repeats, warmup}: a trial's setting, kept.json, study.toml)."""
  w, n = d.get("warmup"), d.get("repeats")
  w, n = w if isinstance(w, int) else 0, n if isinstance(n, int) else 1
  return w if 0 < w < n else 0


def warm_of_place(db, key: str, warmup: int):
  """Runs of before each said whether it is a warm-up run: by its repeat in its place."""
  db.execute("UPDATE runs SET warm=((SELECT old_rep FROM moves WHERE old_run=runs.id) <= ?) WHERE warm IS NULL AND id IN "
             "(SELECT run FROM moves WHERE old_study=? AND run=old_run)", (warmup, key))


def settle(db, name: str, file) -> bool:
  """What the study's files say of its runs of before: the warm-up of its places (kept.json, study.toml), the runs left
  out of the results (leave_out), the warm-up runs beyond the study's. False: it is not listed, or does not read."""
  try:
    d = tomllib.loads(Path(file).read_text()) if file else None
  except (OSError, ValueError):
    d = None
  if d is None:
    return False
  warm_of_place(db, name, warmup_of(d))
  for r in db.execute("SELECT DISTINCT old_study FROM moves").fetchall():
    n, place = split_key(r["old_study"])
    if n == name and kept_of(place) is not None:
      f = Path(file).parent / "trial" / "kept" / str(kept_of(place)) / "kept.json"
      warm_of_place(db, r["old_study"], warmup_of(parsed(f.read_text(), {}) if f.is_file() else {}))
  leave = d.get("leave_out")
  leave = {str(x) for x in leave} if isinstance(leave, list) else set()
  real = []
  for r in db.execute("SELECT r.id, r.target, r.pkey, r.slug, r.state, r.warm, r.variant, r.points, r.settings, r.batch, r.run_env, m.old_rep "
                      "FROM runs r JOIN moves m ON m.run=r.id AND m.old_run=r.id WHERE m.old_study=? ORDER BY COALESCE(r.queued, 0), r.id", (name,)):
    r = dict(r)
    r["fp"] = parsed(r.pop("run_env"), {}).get("fp") or {}
    r["subs"] = [x.get("slug") for x in parsed(r.pop("points"), [])] or [r["slug"]]
    r["out"] = [x for x in r["subs"] if run_name(r["target"], x, r["old_rep"]) in leave]
    real.append(r)
  for r in real:
    if r["out"]:
      db.execute("UPDATE runs SET dont_count=? WHERE id=?", (1 if len(r["out"]) == len(r["subs"]) else json.dumps(r["out"]), r["id"]))
  for i in extra_warm(real, warmup_of(d)):
    db.execute("UPDATE runs SET warm=2 WHERE id=?", (i,))
  return True


def extra_warm(rows: list[dict], warmup: int) -> list[int]:
  """The warm-up runs of before (each batch had its own) that would be repeats now, when the first warmup runs of a
  point that count are its warm-up: those with as many before them. Only runs made alike count together (others are
  outdated): the same build, job script, run environment and sbatch options; where the script is another for each
  repeat, or the runs have other points, the same version of the study. rows: in the order of the runs."""
  by, scripts = defaultdict(list), defaultdict(set)
  for r in rows:
    if r["state"] == "completed" or r["state"] in UNDER_WAY:
      scripts[(r["target"], r["pkey"], r["batch"], tuple(r["subs"]))].add(r["fp"].get("script"))
      for x in r["subs"]:
        if x not in r["out"]:
          by[(r["target"], r["pkey"], x)].append(r)
  per_rep = {k[:2] for k, v in scripts.items() if len(v) > 1}

  def alike(a, b):
    if a["subs"] == b["subs"] and (a["variant"], a["fp"]) == (b["variant"], b["fp"]):
      return True
    if a["subs"] == b["subs"] and not ((a["target"], a["pkey"]) in per_rep
                                       and all(a["fp"].get(k) == b["fp"].get(k) for k in ("env", "sbatch")) and a["variant"] == b["variant"]):
      return False
    return a["settings"] == b["settings"]
  out = []
  for r in rows:
    mine = [by[(r["target"], r["pkey"], x)] for x in r["subs"] if x not in r["out"]]
    if r["warm"] == 1 and any(r in rs and sum(a["id"] not in out and alike(a, r) for a in rs[:rs.index(r)]) >= warmup for rs in mine):
      out.append(r["id"])
  return out


# the files (a study at a time, under a lock shared with other processes)
def move_files(db, studies: dict, out: dict):
  """The files of the studies listed whose runs are in the pool, each in its run's directory: runs/TARGET/POINT/ID."""
  if not db.execute("SELECT 1 FROM sqlite_master WHERE name='moves'").fetchone():
    return
  for name in sorted(pending(db) & set(studies)):
    root, n = Path(studies[name]).parent, Counter()
    with transaction(db):
      key = UNSETTLED + name
      if db.execute("SELECT 1 FROM settings WHERE key=?", (key,)).fetchone() and settle(db, name, studies[name]):
        db.execute("DELETE FROM settings WHERE key=?", (key,))
      todo = [r for r in db.execute("SELECT * FROM moves WHERE done=0 ORDER BY id").fetchall() if split_key(r["old_study"])[0] == name]
      stay = set()
      for r in todo:
        src, dest = root / r["src"], root / r["dest"]
        if r["run"] in stay:  # (no further copy of them in its place)
          continue
        try:
          what = move_run(root, src, dest)
        except OSError as e:
          log.warning(f"study {name}: run {r['run']}: its files stay in {src} for now: {e}")
          out["errors"].append(f"{src}: {e}")
          stay.add(r["run"])
          continue
        n[what] += 1
        if what == "left":
          log.warning(f"study {name}: {src} stays: a further copy of run {r['run']}'s files ({dest}), not the same")
          out["left"].append(str(src))
        db.execute("UPDATE moves SET done=? WHERE id=?", (2 if what == "left" else 1, r["id"]))
      for r in todo:  # (files that were not where its row says)
        if r["run"] == r["old_run"] and r["run"] not in stay and not (root / r["dest"]).exists() and db.execute(
            "SELECT 1 FROM runs WHERE id=? AND copying IS NULL AND (state='completed' OR COALESCE(copied, '{}')!='{}')", (r["run"],)).fetchone():
          log.warning(f"study {name}: run {r['run']}: no files of it here ({root / r['src']})")
          out["missing"].append(str(root / r["src"]))
    if n:
      log.info(f"study {name}: the files of {n['moved']} runs moved" + (f", {n['same']} further copies of them removed (the same files)" if n["same"] else ""))
      out["studies"].setdefault(name, {}).update(n)


def move_run(root: Path, src: Path, dest: Path) -> str:
  """A run's files from src to dest: moved; none (not there: it had none, or they moved before); dest there already:
  same (src, a further copy of them, removed) or left (it stays: not the same). The directories empty then: away."""
  if src.parent.is_dir():
    Collecting.copy_leftovers(src)  # (of a copy back cut short)
  what = "none"
  if os.path.lexists(src):
    what = "same"
    if not os.path.lexists(dest):
      put(src, dest)
      what = "moved"
    if os.path.lexists(src) and not remove_copy(src, dest):
      return "left"
  for d in src.parents:
    if d == root or root not in d.parents:
      break
    try:
      d.rmdir()
    except OSError:
      if d.exists():
        break
  return what


def put(src: Path, dest: Path):
  """src renamed to dest (not there); on another file system: copied, in its place once it is whole (src stays)."""
  dest.parent.mkdir(parents=True, exist_ok=True)
  if src.is_symlink():  # (a run's directory kept elsewhere: the link, from where it is now)
    to = os.readlink(src)
    os.symlink(to if os.path.isabs(to) else os.path.relpath(os.path.realpath(src.parent / to), os.path.realpath(dest.parent)), dest)
    src.unlink()
    return
  try:
    src.rename(dest)
  except OSError as e:
    if e.errno != errno.EXDEV:
      raise
    tmp = dest.with_name(f".{dest.name}.moving")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(src, tmp, symlinks=True)
    tmp.rename(dest)


def remove_copy(src: Path, dest: Path) -> bool:
  """A further copy of a run's files (src) away, if each of them is in dest too: the same file, or the same bytes.
  Only what was compared is removed. False: nothing was."""
  if src.is_symlink() or not src.is_dir() or not dest.is_dir() or os.path.samefile(src, dest):
    return False

  def fail(e):
    raise e
  files, dirs = [], []
  for d, ds, fs in os.walk(src, onerror=fail):
    rel = Path(d).relative_to(src)
    dirs.append(Path(d))
    if os.path.realpath(dest / rel) != os.path.join(os.path.realpath(dest), *rel.parts):  # (a link: maybe into src)
      return False
    for f in [*fs, *(x for x in ds if (Path(d) / x).is_symlink())]:
      if not same_file(Path(d) / f, dest / rel / f):
        return False
      files.append(Path(d) / f)
  for f in files:
    f.unlink()
  for d in reversed(dirs):
    d.rmdir()
  return True


def same_file(a: Path, b: Path) -> bool:
  try:
    x, y = a.lstat(), b.lstat()
  except FileNotFoundError:
    return False
  if stat.S_ISLNK(x.st_mode):
    return stat.S_ISLNK(y.st_mode) and os.readlink(a) == os.readlink(b)
  return stat.S_ISREG(x.st_mode) and stat.S_ISREG(y.st_mode) and (os.path.samestat(x, y) or filecmp.cmp(a, b, shallow=False))
