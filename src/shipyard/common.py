"""Constants, the page files' version, the database schema and the logger."""

from __future__ import annotations
import hashlib
import logging
import os
import time
from pathlib import Path



HUB_DIR = Path(__file__).resolve().parent
STATIC_DIR = HUB_DIR / "static"  # the page: index.html (the shell), css/, js/
INDEX_FILE = STATIC_DIR / "index.html"
ICONS = {k: (p, t) for k, (p, t) in {"svg": (HUB_DIR / "shipyard_icon.svg", "image/svg+xml"),
                                     "png": (HUB_DIR / "shipyard_icon.png", "image/png")}.items() if p.exists()}
DEFAULT_CONFIG = "~/.config/shipyard/shipyard.toml"
MARK = "@@shipyard@@"
POLL_SECONDS = 3
SNAPSHOT_TTL = 5  # s a snapshot of a local clone counts as current
KEEP_JOBS = 30  # job directories kept per machine
LOG_CHUNK = int(os.environ.get("SHIPYARD_LOG_CHUNK", 4_000_000))  # bytes of a log per read
LOG_TXT_MAX = 64 << 20  # bytes of a running job's log given as text (a longer one: its start)
CONFIG_LOG_MAX = 16_000_000  # bytes of a config.log kept (autotools: of a configure step; a longer one: its end)
ACTIVE = ("queued", "starting", "running")
BAD = ("failed", "cancelled", "lost", "skipped")
# Kinds of jobs: build (also NULL; the page's Update: what is needed, with the codes it needs first), the jobs of
# one stage (compile: the page's Build), and test (a test run of what is built).
STAGES = ("configure", "compile", "install", "clean")
BUILT = ("build", "compile")  # the jobs that compile: their build is in the build directory (until a clean)
JOB_KINDS = ("build", *STAGES)  # (all but test runs)
KIND_LABEL = {"build": "update", "compile": "build", "configure": "configure", "install": "install", "clean": "clean",
              "test": "test run"}

log = logging.getLogger("shipyard")


class FieldError(ValueError):
  """A bad value of a form, at path: the keys down to its field ([key or index, …], to the page as a JSON list), on
  step (the editor's step or the form's tab). A ValueError: a 400 like any other."""

  def __init__(self, msg, path=None, step=None):
    super().__init__(msg)
    self.path, self.step = (list(path) if path is not None else None), step


_static = [0.0, ""]  # static_version's last look: (when, version)


def static_version() -> str:
  """The page files' URL prefix: a browser keeps them until one changes. A sha1 of every file's path, size and
  mtime under static/ (12 hex digits), looked at again after 2 s."""
  now = time.monotonic()
  if not _static[1] or now - _static[0] > 2:
    h = hashlib.sha1()
    for p in sorted(STATIC_DIR.rglob("*")):
      if p.is_file():
        st = p.stat()
        h.update(f"{p.relative_to(STATIC_DIR).as_posix()}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    _static[:] = now, h.hexdigest()[:12]
  return _static[1]


def read_end(path, nbytes: int) -> tuple[bytes, int]:
  """The last nbytes of a file (no more of it read: a run's can be some GB), and its size."""
  with open(path, "rb") as f:
    size = f.seek(0, 2)
    f.seek(max(0, size - max(0, nbytes)))
    return f.read(max(0, nbytes)), size


# The runs of the studies: one pool per study (runs/migrate.py makes it of the runs of before: the same tables)
VERSION = 1  # (PRAGMA user_version of a database with one pool)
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
  id INTEGER PRIMARY KEY AUTOINCREMENT, study TEXT, target TEXT, variant TEXT, build INTEGER, launcher TEXT,
  job TEXT,                -- NULL with a jobdir: not known yet whether it went in (jobdir/job says); '': it did not
  jobdir TEXT, script TEXT, submitted REAL)""",
  # a change accepted for a run (Accept as current: runs/accept.py): what it ran (run_then), the change (run_change)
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
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS builds (
  id INTEGER PRIMARY KEY, code TEXT NOT NULL, machine TEXT NOT NULL, variant TEXT NOT NULL,
  state TEXT NOT NULL,     -- queued, starting, running, done, failed, cancelled, lost, skipped
  after TEXT,              -- JSON [build ids] that must be done first (the codes it needs)
  sha TEXT, base TEXT, branch TEXT, dirty INTEGER, subject TEXT,  -- what was built (sha: with uncommitted changes)
  recipe TEXT,             -- hash of env.sh, build.sh and wrapper as resolved
  env_sh TEXT, build_sh TEXT, wrapper TEXT, deps TEXT,  -- deps: JSON {code: build id} built against
  fingerprint TEXT, queued REAL, started REAL, finished REAL, exit_code INTEGER, pid INTEGER, node TEXT,
  jobdir TEXT, error TEXT);
-- (newer columns: COLUMNS)
CREATE INDEX IF NOT EXISTS builds_cell ON builds (code, machine, variant, state);
CREATE TABLE IF NOT EXISTS remote_checks (  -- the last look at a branch or tag on the remote of a local clone
  path TEXT, remote TEXT, ref TEXT, at REAL, data TEXT, PRIMARY KEY (path, remote, ref));
-- what a code's list_targets and list_tests printed in a build directory (JSON lists), the last time
CREATE TABLE IF NOT EXISTS listings (
  code TEXT, machine TEXT, variant TEXT, at REAL, targets TEXT, tests TEXT, error TEXT,
  PRIMARY KEY (code, machine, variant));
-- CMake's cache in a build directory (CMakeCache.txt, its entries as JSON), as read after its last build or configure
CREATE TABLE IF NOT EXISTS cmake_cache (
  code TEXT, machine TEXT, variant TEXT, at REAL, build INTEGER, entries TEXT,
  PRIMARY KEY (code, machine, variant));
CREATE TABLE IF NOT EXISTS checks (
  code TEXT, machine TEXT, variant TEXT, build INTEGER, at REAL, fingerprint TEXT, diff TEXT,
  PRIMARY KEY (code, machine, variant));
-- studies: the commits they pinned ({code:variant: sha})
CREATE TABLE IF NOT EXISTS studies (name TEXT PRIMARY KEY, path TEXT, pins TEXT, created REAL);
-- a study's changes to a build (an instance VARIANT[...,+HASH]): {cmake: [args], make: [args], edits: [...]}
CREATE TABLE IF NOT EXISTS recipes (hash TEXT PRIMARY KEY, data TEXT, created REAL);
-- the history of machines, codes and studies (history.py): a version per save; files: JSON {name: hash of its text}
CREATE TABLE IF NOT EXISTS versions (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, n INTEGER NOT NULL, at REAL, origin TEXT, note TEXT,
  as_name TEXT, files TEXT, UNIQUE (kind, name, n));
CREATE TABLE IF NOT EXISTS blobs (hash TEXT PRIMARY KEY, text TEXT);
-- a study's job script verified on a machine (runs/verify.py): per target and build (unit: CODE:INSTANCE, a run group's
-- CODE:INSTANCE|…; of before, and of a shipyard of before started again: the instance alone, read as the first such code's);
-- fingerprint: of what the check depended on (programs, env.sh, run environment, uenv, builds); result: JSON
CREATE TABLE IF NOT EXISTS verifications (
  study TEXT, target TEXT, unit TEXT, fingerprint TEXT, ok INTEGER, at REAL, result TEXT, PRIMARY KEY (study, target, unit));
-- a run's history (runs/history.py): each state it went through and what was done with it, as the triggers (TRIGGERS) saw it
CREATE TABLE IF NOT EXISTS run_events (
  id INTEGER PRIMARY KEY, run INTEGER NOT NULL, at REAL NOT NULL,  -- when it was so (as Slurm says, where it does)
  seen REAL NOT NULL,      -- when shipyard saw it
  what TEXT NOT NULL,      -- asked, a state (waiting, pending, running, completed, …), copied back, fetched, accepted, …
  text TEXT);              -- more of it (a state: its error or reason, running: its nodes)
CREATE INDEX IF NOT EXISTS run_events_run ON run_events (run);
-- a run's job steps (runs/steps.py): a row each, in their order (n); how many in runs.steps
CREATE TABLE IF NOT EXISTS run_steps (
  run INTEGER NOT NULL, n INTEGER NOT NULL,
  job_step TEXT,           -- Slurm's number of it (12; batch: the script itself), NULL: none (a capture only: mpirun, srun made none)
  line INTEGER, what TEXT, -- its line of the job script (NULL: not known), its program (and the cd before it)
  file TEXT,               -- of its shipyard_capture
  state TEXT, exit TEXT,   -- as Slurm says (FAILED, 134:0), else of its capture; state NULL: it did not end
  started REAL, finished REAL, nodes INTEGER, tasks INTEGER,
  failed INTEGER, counts INTEGER,  -- it failed; it is one of the steps counted (not .batch)
  PRIMARY KEY (run, n));
-- a machine's last Test of its saved settings (machinetest.py): its status; fingerprint: of the settings tested; result: JSON
CREATE TABLE IF NOT EXISTS machine_tests (machine TEXT PRIMARY KEY, at REAL, ok INTEGER, fingerprint TEXT, result TEXT);
-- the event log (events.py): what happened, an action of the user's, an outcome, a change noticed from outside (never
-- deleted by shipyard); refs: JSON {batch, builds, runs, version}; once: an outcome two shipyards may both see, written once
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL, kind TEXT, subject TEXT,
  summary TEXT NOT NULL, detail TEXT, refs TEXT, attention INTEGER DEFAULT 0,
  once TEXT UNIQUE);
CREATE INDEX IF NOT EXISTS events_at ON events (at);
CREATE INDEX IF NOT EXISTS events_subject ON events (kind, subject);
-- the studies, machines and codes an event is about (kind: study, machine, code; a rename: one UPDATE here)
CREATE TABLE IF NOT EXISTS event_of (kind TEXT, name TEXT, event INTEGER, PRIMARY KEY (kind, name, event)) WITHOUT ROWID;
-- looked at: batch:ID, build:ID; study:S, machine:M, code:C: its events up to this one
CREATE TABLE IF NOT EXISTS event_seen (key TEXT PRIMARY KEY, at REAL, event INTEGER);
-- an item of Needs attention dismissed while its sig is the same
CREATE TABLE IF NOT EXISTS dismissed (item TEXT PRIMARY KEY, sig TEXT, at REAL);
-- the phones signed in by a QR code (phones.py); key: the SHA-256 of what its cookie holds; at: since when, seen: last
CREATE TABLE IF NOT EXISTS phones (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE NOT NULL, name TEXT NOT NULL, at REAL NOT NULL, seen REAL NOT NULL);
-- those told what is new (push.py): by which address of their browser's push service, the news they showed and were woken for (up to
-- which: news.id), why the last signal did not go out
CREATE TABLE IF NOT EXISTS phone_push (phone INTEGER PRIMARY KEY, endpoint TEXT NOT NULL, at REAL NOT NULL, told INTEGER NOT NULL, sent INTEGER NOT NULL, error TEXT);
-- what is new (news.py; what: its kind; phone: for that one only), a while
CREATE TABLE IF NOT EXISTS news (id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, phone INTEGER, what TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, tag TEXT NOT NULL, href TEXT NOT NULL);
""" + "".join(f"{x}\n;\n" for x in [*TABLES, *INDEXES])

def batch_kind(kind) -> str:
  """A batch's kind as said: Try, Run (of before), Run (of a study of data points: kind collect)."""
  return "Run" if kind == "collect" else str(kind or "run").capitalize()


# A study of data points (../docs/plan/40-data-points.md): its Runs are batches (kind collect: their numbers go on);
# each job (a Slurm job, an array task of repeats, a shell job) carries attempts, one job step each; an attempt is one
# execution of a repeat of a data point (its slot rep: the first `warmup` the warm-ups). Ids of attempts go on from those of
# runs (POINT_SEQ): #ID names one or the other.
POINT_TABLES = [
  """CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, study TEXT NOT NULL, target TEXT NOT NULL,
  batch INTEGER,           -- its Run
  kind TEXT,               -- warm: the warm-ups (each with its r1 after it); repeat: a repeat of each data point; run: a run of before
  shape TEXT,              -- JSON [the sbatch options of its allocation, as filled]
  after INTEGER,           -- the job it waits for (afterany): its warm-up job
  array INTEGER, task INTEGER,  -- of an array of repeat jobs: the array's first job (its id here) and its task
  job TEXT,                -- the scheduler's id (JOB, JOB_TASK); NULL: not submitted (yet); '': it did not go in
  dir TEXT,                -- its directory on the machine
  state TEXT, reason TEXT, est_start TEXT, time_limit TEXT,
  queued REAL, submitted REAL, started REAL, finished REAL, exit_code TEXT, nodelist TEXT, nnodes INTEGER,
  elapsed REAL, node_hours REAL, error TEXT, settings INTEGER,
  old_run INTEGER)         -- the run of before it was (a study converted: runs/topoints.py)""",
  """CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, study TEXT NOT NULL, target TEXT NOT NULL, pkey TEXT NOT NULL,
  slug TEXT, point TEXT,   -- its data point: the key, its name, JSON of its values
  rep INTEGER NOT NULL,    -- its slot (1, 2 …), the {repeat} it ran with
  warm INTEGER,            -- 1: a warm-up
  job INTEGER, seq INTEGER,  -- the job it is a step of (jobs.id), its place there (0, 1 …)
  after INTEGER,           -- the warm-up attempt it runs after (its exit 0 first)
  replaces INTEGER,        -- a Rerun: the attempt it replaces once it succeeds
  variant TEXT, build INTEGER,  -- the build it runs: a study build (VARIANT[...]) or the variant
  state TEXT,              -- waiting, submitting, queued, running, completed, failed, timeout, oom, not run, …
  reason TEXT, exit_code TEXT, started REAL, finished REAL, elapsed REAL, node_hours REAL,
  dir TEXT,                -- its directory on the machine
  local TEXT,              -- its directory here, of the study's (none: runs/TARGET/SLUG/ID)
  run_env TEXT,            -- JSON: what it ran (its step script, setup, run environment, sbatch options, build) as submitted
  settings INTEGER,        -- the study's version it ran with
  computed TEXT, metrics TEXT, problems TEXT, error TEXT,
  dont_count INTEGER, do_count INTEGER,  -- not to count; to count though its Run does not
  assumed TEXT, asked TEXT, fetched TEXT, dir_gone INTEGER,  -- as of runs
  copying REAL, fetching REAL, copied TEXT, copied_at REAL, times TEXT)""",
  "CREATE INDEX IF NOT EXISTS attempts_point ON attempts (study, target, pkey)",
  "CREATE INDEX IF NOT EXISTS attempts_job ON attempts (job)",
  "CREATE INDEX IF NOT EXISTS attempts_state ON attempts (state)",
  "CREATE INDEX IF NOT EXISTS jobs_study ON jobs (study, batch)",
  # a change accepted for an attempt (Accept as current), as accepted is of runs
  "CREATE TABLE IF NOT EXISTS attempt_accepted (attempt INTEGER, fp_then TEXT, fp_now TEXT, at REAL, PRIMARY KEY (attempt, fp_now))",
  # an attempt's history, as run_events is a run's (POINT_TRIGGERS)
  """CREATE TABLE IF NOT EXISTS attempt_events (
  id INTEGER PRIMARY KEY, attempt INTEGER NOT NULL, at REAL NOT NULL, seen REAL NOT NULL, what TEXT NOT NULL, text TEXT)""",
  "CREATE INDEX IF NOT EXISTS attempt_events_attempt ON attempt_events (attempt)",
  # a job's history (JOB_TRIGGERS; cancel asked: runs/curate.py)
  """CREATE TABLE IF NOT EXISTS job_events (
  id INTEGER PRIMARY KEY, job INTEGER NOT NULL, at REAL NOT NULL, seen REAL NOT NULL, what TEXT NOT NULL, text TEXT)""",
  "CREATE INDEX IF NOT EXISTS job_events_job ON job_events (job)"]
SCHEMA += "".join(f"{x}\n;\n" for x in POINT_TABLES)
# what a batch holds, as the log and Needs attention read it (events.py, attention.py): its runs, and a Run's attempts as runs (their
# batch, submit and queue times their job's; queued: pending while their job is, else running: behind steps of their job); slot: an
# attempt's repeat (NULL: a run, of no slot); slug, started, steps (a run's job steps). A run of before that became a job (a study
# converted): its attempts only
BATCH_ITEMS = """CREATE VIEW batch_items AS
  SELECT id, study, batch, target, pkey, variant, build, point, state, exit_code, error, dont_count, do_count, submitted, queued, finished,
         node_hours, est_start, NULL AS slot, slug, started, steps FROM runs WHERE id NOT IN (SELECT old_run FROM jobs WHERE old_run IS NOT NULL)
  UNION ALL
  SELECT t.id, t.study, j.batch, t.target, t.pkey, t.variant, t.build, t.point,
         CASE WHEN t.state = 'queued' THEN CASE WHEN j.state = 'queued' THEN 'pending' ELSE 'running' END ELSE t.state END,
         t.exit_code, t.error, t.dont_count, t.do_count, j.submitted, j.queued, t.finished, t.node_hours, j.est_start, t.rep, t.slug, t.started, NULL
  FROM attempts t JOIN jobs j ON j.id = t.job"""  # (made anew when it differs: yard.py, after COLUMNS)
# (each time the database is opened: a new attempt's id after every run's and attempt's, a new run's too: #ID is one of them)
POINT_SEQ = [f"""INSERT INTO sqlite_sequence (name, seq) SELECT '{t}', 0 WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = '{t}')"""
             for t in ("runs", "attempts")] + [
  f"""UPDATE sqlite_sequence SET seq = max(seq, coalesce((SELECT max(id) FROM runs), 0), coalesce((SELECT max(id) FROM attempts), 0))
  WHERE name IN ('runs', 'attempts')"""]

# Printed on the machine after its environment is loaded: what a build was made with.
COLUMNS = [("runs", "copying", "REAL"),  # it ended, its files being copied back since (NULL: not, or done)
           ("runs", "fetching", "REAL"),  # Fetch is at its missing files since (NULL: not, or done)
           ("runs", "copied", "TEXT"),  # JSON {path: [size, mtime]}: the files shipyard copied back (NULL: copied before it kept them)
           ("runs", "copied_at", "REAL"),  # when that was
           # JSON {path: [mtime, ctime, btime]}: their times there (s), of those copied back since it kept them (btime null: not kept there)
           ("runs", "times", "TEXT"),
           ("runs", "computed", "TEXT"),  # JSON: the study's computed values of the run (as submitted), for the results
           ("runs", "points", "TEXT"),  # JSON, a run of several points (one_run): [{slug, values, metrics, problems}]
           ("runs", "builds", "TEXT"),  # JSON, a run of several codes (one_run: code): {code: build}; build: the first's
           ("builds", "configure_sh", "TEXT"),  # configure.sh as resolved (none: the code has no configure step)
           ("builds", "reconfigure", "INTEGER"),  # configure even if nothing changed
           ("builds", "clean", "INTEGER"),  # remove the build directory (and what the build left in the checkout) first
           ("builds", "configured", "TEXT"),  # ran, skipped (unchanged), or none
           ("builds", "phase", "TEXT"),  # configure or build: where it was when it ended
           ("builds", "progress", "TEXT"),  # JSON, while it runs: where it is (parse_progress), the time it needs still
           ("builds", "memory", "TEXT"),  # JSON, while it runs: memory of its processes and of the machine (memory_sh)
           ("builds", "peak_mem", "INTEGER"),  # the most memory (kB) its processes used at once (as seen every few s)
           ("builds", "build_type", "TEXT"),  # CMAKE_BUILD_TYPE it was configured with (as its commands say)
           # diagnostics in its log (scan_diagnostics), once it ended: counts, and the distinct ones (JSON)
           ("builds", "warnings", "INTEGER"), ("builds", "warnings_total", "INTEGER"), ("builds", "warnings_new", "INTEGER"),
           ("builds", "errors", "INTEGER"), ("builds", "cmake_warnings", "INTEGER"), ("builds", "diagnostics", "TEXT"),
           # JSON {part: [warnings, errors]} (distinct, per part of the log: prep, configure, build, install, test)
           ("builds", "diag_parts", "TEXT"),
           ("builds", "live_counts", "TEXT"),  # JSON, while it runs: warning and error lines so far
           # code:variant it was built as, when that code or variant was renamed since: its directories on
           # the machine have the old name (stale until built again; prune removes them)
           ("builds", "renamed_from", "TEXT"),
           ("builds", "kind", "TEXT"),  # build (also NULL: an update), a stage (STAGES), or test: a test run of the build tests_of
           # the configure marker of the build directory when the job ended ("": not configured, e.g. cleaned)
           ("builds", "config_state", "TEXT"),
           # JSON {stage: [start, end]}: the byte ranges of the log's parts (prep, configure, build, install, test)
           ("builds", "sections", "TEXT"),
           ("builds", "tests_of", "INTEGER"), ("builds", "run_tests", "INTEGER"),  # (run_tests: a build that tests too)
           ("builds", "tests", "TEXT"),  # JSON: the result of its test step (parse_tests)
           ("builds", "install_sh", "TEXT"), ("builds", "test_sh", "TEXT"),
           ("builds", "target", "TEXT"),  # a Build of some targets only (build_target): them, separated by spaces
           ("versions", "path", "TEXT"),  # the file it was in (a study: its study.toml): one removed outside shipyard is gone
           ("versions", "source", "INTEGER"),  # the version it was copied from (a study's copy: its first)
           # the versions (history) it was made from: a build's JSON {code, machine: id, needs: {code: id}}; a run's
           # (as submitted) its study's version id
           ("builds", "settings", "TEXT"), ("runs", "settings", "INTEGER"),
           ("runs", "warm", "INTEGER"),  # 1: submitted as a warm-up run; 2: an extra one, asked for; what it is now: run_states
           ("runs", "after", "TEXT"),  # JSON [run ids]: the warm-up runs of its point it waits for, under way when it was submitted
           ("runs", "group_inst", "TEXT"),  # a run of some of a run group's builds (some of its points): the group's instance ({shared_dir}: the group's)
           ("runs", "do_count", "TEXT"),  # it counts though its Try or Run does not: 1 (all its points), or a JSON list of the points (slugs)
           ("runs", "steps", "TEXT"),  # its job steps, how many (runs/steps.py): {n, failed, from, first …}; no from: not looked at yet
           ("batches", "ended", "REAL"),  # when it was noticed that its last run had ended (its event written: events.py)
           ("phones", "kinds", "TEXT"),  # JSON {kind of news: whether it is told}, where it is not as they are anyway (news.py)
           ("builds", "noted", "REAL"),  # when its end was noticed (it is in the log)
           ("attempts", "limit_s", "REAL")]  # its time limit, its step's (s; 0: none of its own; NULL: not known, of a run of before)
CONFIGURED = ".shipyard-configured"  # in the build directory: what it was configured with last

# A run's history, written by the database: every writer passes there (raw SQL, the CLI, a shipyard of before on the
# same database), and code to come cannot forget it. Made after COLUMNS (they name do_count, dir_gone, …). A trigger
# changed later needs a new name, and a DROP of the old one. They change no rowcount nor lastrowid of what fires them,
# and fail no statement (a run without a state: no line of it).
_NOW = "((julianday('now') - 2440587.5) * 86400.0)"
_ENDED = "NEW.state NOT IN ('waiting', 'submitting', 'pending', 'running')"
_EV = "INSERT INTO run_events (run, at, seen, what, text)"
TRIGGERS = [
  f"""CREATE TRIGGER IF NOT EXISTS run_made AFTER INSERT ON runs BEGIN
  {_EV} VALUES (NEW.id, coalesce(NEW.queued, {_NOW}), {_NOW}, 'asked', NULL);
  {_EV} SELECT NEW.id, coalesce(NEW.queued, {_NOW}), {_NOW}, NEW.state, NEW.reason WHERE NEW.state IS NOT NULL; END""",
  # (one that began and ended between two looks: running first, when it started; not one cancelled that took 0 s: Slurm
  # gives a job cancelled while pending a start too)
  f"""CREATE TRIGGER IF NOT EXISTS run_state AFTER UPDATE OF state ON runs WHEN NEW.state IS NOT OLD.state AND NEW.state IS NOT NULL BEGIN
  {_EV} SELECT NEW.id, NEW.started, {_NOW}, 'running', NEW.nodelist
    WHERE {_ENDED} AND OLD.state IS NOT 'running' AND NEW.started IS NOT NULL
      AND (NEW.state IS NOT 'cancelled' OR NEW.elapsed IS NULL OR NEW.elapsed > 0);
  {_EV} VALUES (NEW.id,
    CASE WHEN NEW.state = 'running' THEN coalesce(NEW.started, {_NOW}) WHEN {_ENDED} THEN coalesce(NEW.finished, {_NOW}) ELSE {_NOW} END,
    {_NOW}, NEW.state,
    CASE WHEN NEW.state = 'running' THEN NEW.nodelist
         WHEN NEW.state = 'pending' THEN coalesce('job ' || NEW.job || coalesce(' · ' || NEW.reason, ''), NEW.reason)
         WHEN {_ENDED} THEN coalesce(NEW.error, CASE WHEN NEW.exit_code IS NULL OR NEW.exit_code IN ('', '0', '0:0') THEN NULL
           WHEN NEW.exit_code LIKE '%:0' THEN 'exit ' || substr(NEW.exit_code, 1, length(NEW.exit_code) - 2) ELSE 'exit ' || NEW.exit_code END)
         ELSE NEW.reason END); END""",
  # (text: how many files; copied is json.dumps of {path: [size, mtime]}: '], "' only between two of them, a quote in a
  # path is escaped. No JSON function: a SQLite without them would refuse the UPDATE)
  f"""CREATE TRIGGER IF NOT EXISTS run_copied AFTER UPDATE OF copied_at ON runs
  WHEN NEW.copied_at IS NOT OLD.copied_at AND NEW.copied_at IS NOT NULL BEGIN
  {_EV} VALUES (NEW.id, NEW.copied_at, {_NOW}, 'copied back', CASE WHEN NEW.copied IS NULL THEN NULL WHEN NEW.copied = '{{}}' THEN 0
    ELSE (length(NEW.copied) - length(replace(NEW.copied, '], "', ''))) / 4 + 1 END); END""",
  f"""CREATE TRIGGER IF NOT EXISTS run_fetched AFTER UPDATE OF fetched ON runs
  WHEN NEW.fetched IS NOT OLD.fetched AND NEW.fetched IS NOT NULL BEGIN
  {_EV} VALUES (NEW.id, {_NOW}, {_NOW}, 'fetched', NEW.fetched); END""",
  f"""CREATE TRIGGER IF NOT EXISTS run_counts AFTER UPDATE OF dont_count, do_count ON runs
  WHEN NEW.dont_count IS NOT OLD.dont_count OR NEW.do_count IS NOT OLD.do_count BEGIN
  {_EV} VALUES (NEW.id, {_NOW}, {_NOW}, CASE WHEN NEW.do_count IS NOT NULL THEN 'to count' WHEN NEW.dont_count IS NOT NULL
    THEN 'not to count' ELSE 'as its batch' END, coalesce(NEW.do_count, NEW.dont_count)); END""",
  f"""CREATE TRIGGER IF NOT EXISTS run_assumed AFTER UPDATE OF assumed ON runs WHEN NEW.assumed IS NOT OLD.assumed BEGIN
  {_EV} VALUES (NEW.id, {_NOW}, {_NOW}, 'assumed', NEW.assumed); END""",
  f"""CREATE TRIGGER IF NOT EXISTS run_dir_gone AFTER UPDATE OF dir_gone ON runs
  WHEN NEW.dir_gone IS NOT OLD.dir_gone AND NEW.dir_gone IS NOT NULL BEGIN
  {_EV} VALUES (NEW.id, {_NOW}, {_NOW}, 'dir gone', NULL); END""",
  f"""CREATE TRIGGER IF NOT EXISTS run_accepted AFTER INSERT ON accepted BEGIN
  {_EV} VALUES (NEW.run, coalesce(NEW.at, {_NOW}), {_NOW}, 'accepted', NULL); END""",
  f"""CREATE TRIGGER IF NOT EXISTS run_unaccepted AFTER DELETE ON accepted WHEN EXISTS (SELECT 1 FROM runs WHERE id = OLD.run) BEGIN
  {_EV} VALUES (OLD.run, {_NOW}, {_NOW}, 'not accepted', NULL); END""",
  "CREATE TRIGGER IF NOT EXISTS run_gone AFTER DELETE ON runs BEGIN DELETE FROM run_events WHERE run = OLD.id; END",
  "CREATE TRIGGER IF NOT EXISTS run_steps_gone AFTER DELETE ON runs BEGIN DELETE FROM run_steps WHERE run = OLD.id; END"]

# An attempt's history, as a run's (its states: queued, running, how it ended; copied back, fetched, to count, accepted …).
_QUEUED = "NEW.state NOT IN ('waiting', 'submitting', 'queued', 'running')"
_AEV = "INSERT INTO attempt_events (attempt, at, seen, what, text)"
_AFAIL = """coalesce(NEW.error, CASE WHEN NEW.exit_code IS NULL OR NEW.exit_code IN ('', '0', '0:0') THEN NEW.reason
           WHEN NEW.exit_code LIKE '%:0' THEN 'exit ' || substr(NEW.exit_code, 1, length(NEW.exit_code) - 2) ELSE 'exit ' || NEW.exit_code END)"""
POINT_TRIGGERS = [
  f"""CREATE TRIGGER IF NOT EXISTS attempt_made AFTER INSERT ON attempts BEGIN
  {_AEV} VALUES (NEW.id, {_NOW}, {_NOW}, 'asked', NULL);
  {_AEV} SELECT NEW.id, {_NOW}, {_NOW}, NEW.state, NEW.reason WHERE NEW.state IS NOT NULL; END""",
  f"""CREATE TRIGGER IF NOT EXISTS attempt_state AFTER UPDATE OF state ON attempts WHEN NEW.state IS NOT OLD.state AND NEW.state IS NOT NULL BEGIN
  {_AEV} SELECT NEW.id, NEW.started, {_NOW}, 'running', NULL
    WHERE {_QUEUED} AND OLD.state IS NOT 'running' AND NEW.started IS NOT NULL AND NEW.state IS NOT 'not run';
  {_AEV} VALUES (NEW.id,
    CASE WHEN NEW.state = 'running' THEN coalesce(NEW.started, {_NOW}) WHEN {_QUEUED} THEN coalesce(NEW.finished, {_NOW}) ELSE {_NOW} END,
    {_NOW}, NEW.state, CASE WHEN {_QUEUED} THEN {_AFAIL} ELSE NEW.reason END); END""",
  f"""CREATE TRIGGER IF NOT EXISTS attempt_copied AFTER UPDATE OF copied_at ON attempts
  WHEN NEW.copied_at IS NOT OLD.copied_at AND NEW.copied_at IS NOT NULL BEGIN
  {_AEV} VALUES (NEW.id, NEW.copied_at, {_NOW}, 'copied back', CASE WHEN NEW.copied IS NULL THEN NULL WHEN NEW.copied = '{{}}' THEN 0
    ELSE (length(NEW.copied) - length(replace(NEW.copied, '], "', ''))) / 4 + 1 END); END""",
  f"""CREATE TRIGGER IF NOT EXISTS attempt_fetched AFTER UPDATE OF fetched ON attempts
  WHEN NEW.fetched IS NOT OLD.fetched AND NEW.fetched IS NOT NULL BEGIN
  {_AEV} VALUES (NEW.id, {_NOW}, {_NOW}, 'fetched', NEW.fetched); END""",
  f"""CREATE TRIGGER IF NOT EXISTS attempt_counts AFTER UPDATE OF dont_count, do_count ON attempts
  WHEN NEW.dont_count IS NOT OLD.dont_count OR NEW.do_count IS NOT OLD.do_count BEGIN
  {_AEV} VALUES (NEW.id, {_NOW}, {_NOW}, CASE WHEN NEW.do_count IS NOT NULL THEN 'to count' WHEN NEW.dont_count IS NOT NULL
    THEN 'not to count' ELSE 'as its Run' END, NULL); END""",
  f"""CREATE TRIGGER IF NOT EXISTS attempt_assumed AFTER UPDATE OF assumed ON attempts WHEN NEW.assumed IS NOT OLD.assumed BEGIN
  {_AEV} VALUES (NEW.id, {_NOW}, {_NOW}, 'assumed', NEW.assumed); END""",
  f"""CREATE TRIGGER IF NOT EXISTS attempt_replaced AFTER UPDATE OF replaces ON attempts WHEN NEW.replaces IS NOT OLD.replaces BEGIN
  {_AEV} VALUES (NEW.id, {_NOW}, {_NOW}, 'replaces', NEW.replaces); END""",
  f"""CREATE TRIGGER IF NOT EXISTS attempt_accepted_made AFTER INSERT ON attempt_accepted BEGIN
  {_AEV} VALUES (NEW.attempt, coalesce(NEW.at, {_NOW}), {_NOW}, 'accepted', NULL); END""",
  f"""CREATE TRIGGER IF NOT EXISTS attempt_unaccepted AFTER DELETE ON attempt_accepted WHEN EXISTS (SELECT 1 FROM attempts WHERE id = OLD.attempt) BEGIN
  {_AEV} VALUES (OLD.attempt, {_NOW}, {_NOW}, 'not accepted', NULL); END""",
  """CREATE TRIGGER IF NOT EXISTS attempt_gone AFTER DELETE ON attempts BEGIN
  DELETE FROM attempt_events WHERE attempt = OLD.id; DELETE FROM attempt_accepted WHERE attempt = OLD.id; END""",
  # (one numbering: a new run's or attempt's id after each of both, also while the database is open: #ID is one of them)
  """CREATE TRIGGER IF NOT EXISTS attempt_id_shared AFTER INSERT ON attempts BEGIN
  UPDATE sqlite_sequence SET seq = max(seq, NEW.id) WHERE name = 'runs'; END""",
  """CREATE TRIGGER IF NOT EXISTS run_id_shared AFTER INSERT ON runs BEGIN
  UPDATE sqlite_sequence SET seq = max(seq, NEW.id) WHERE name = 'attempts'; END"""]
TRIGGERS += POINT_TRIGGERS

# A job's history: made, submitted (the scheduler's id), its states (queued with Slurm's reason, again as it changes; running;
# how it ended, when Slurm says), as an attempt's
_JEV = "INSERT INTO job_events (job, at, seen, what, text)"
_JDONE = "NEW.state IN ('completed', 'failed', 'timeout', 'oom', 'node_fail', 'preempted', 'lost', 'cancelled')"
TRIGGERS += [
  f"""CREATE TRIGGER IF NOT EXISTS job_made AFTER INSERT ON jobs BEGIN
  {_JEV} VALUES (NEW.id, coalesce(NEW.queued, {_NOW}), {_NOW}, 'made', NULL); END""",
  f"""CREATE TRIGGER IF NOT EXISTS job_submitted AFTER UPDATE OF job ON jobs WHEN NEW.job IS NOT OLD.job AND coalesce(NEW.job, '') != '' BEGIN
  {_JEV} VALUES (NEW.id, coalesce(NEW.submitted, {_NOW}), {_NOW}, 'submitted', NEW.job); END""",
  f"""CREATE TRIGGER IF NOT EXISTS job_state AFTER UPDATE OF state ON jobs WHEN NEW.state IS NOT OLD.state AND NEW.state IS NOT NULL BEGIN
  {_JEV} SELECT NEW.id, NEW.started, {_NOW}, 'running', NULL WHERE {_JDONE} AND OLD.state IS NOT 'running' AND NEW.started IS NOT NULL;
  {_JEV} VALUES (NEW.id, CASE WHEN NEW.state = 'running' THEN coalesce(NEW.started, {_NOW}) WHEN {_JDONE} THEN coalesce(NEW.finished, {_NOW}) ELSE {_NOW} END,
    {_NOW}, NEW.state, CASE WHEN {_JDONE} THEN {_AFAIL} ELSE coalesce(NEW.error, NEW.reason) END); END""",
  f"""CREATE TRIGGER IF NOT EXISTS job_reason AFTER UPDATE OF reason ON jobs
  WHEN NEW.state IS OLD.state AND NEW.state IN ('queued', 'running') AND NEW.reason IS NOT OLD.reason AND NEW.reason IS NOT NULL BEGIN
  {_JEV} VALUES (NEW.id, {_NOW}, {_NOW}, NEW.state, NEW.reason); END""",
  "CREATE TRIGGER IF NOT EXISTS job_gone AFTER DELETE ON jobs BEGIN DELETE FROM job_events WHERE job = OLD.id; END"]
