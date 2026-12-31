"""The runs of before (real runs, the trial, kept trials) put into one pool per study (shipyard.runs.migrate), on databases
made here with the tables of before. Nothing of the user's is read."""

import errno
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, nullcontext
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401 (src on the path)

from shipyard.common import COLUMNS
from shipyard.runs import migrate as mig
from shipyard.studies import run_dir_name

# the tables as they were
BEFORE = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE runs (
  id INTEGER PRIMARY KEY, study TEXT NOT NULL, target TEXT NOT NULL, pkey TEXT NOT NULL, rep INTEGER NOT NULL,
  slug TEXT, point TEXT, variant TEXT, build INTEGER, state TEXT, reason TEXT, est_start TEXT, array INTEGER, task INTEGER,
  job TEXT, run_dir TEXT, run_env TEXT, attempt INTEGER, queued REAL, submitted REAL, started REAL, finished REAL,
  exit_code TEXT, nodelist TEXT, nnodes INTEGER, elapsed REAL, node_hours REAL, metrics TEXT, problems TEXT, error TEXT,
  UNIQUE (study, target, pkey, rep));
CREATE INDEX runs_state ON runs (state);
CREATE TABLE versions (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, n INTEGER NOT NULL, at REAL, origin TEXT, note TEXT,
  as_name TEXT, files TEXT, UNIQUE (kind, name, n));
CREATE TABLE arrays (
  id INTEGER PRIMARY KEY, study TEXT, target TEXT, variant TEXT, build INTEGER, launcher TEXT, job TEXT, jobdir TEXT,
  script TEXT, submitted REAL);
"""
NEWER = [("copying", "REAL"), ("copied", "TEXT"), ("computed", "TEXT"), ("points", "TEXT"), ("builds", "TEXT"),
         ("settings", "INTEGER"), ("warm", "INTEGER"), ("group_inst", "TEXT")]


class Before:
  """A database and studies of before, in a directory of their own."""

  def __init__(self, newer=True):
    self.tmp = Path(tempfile.mkdtemp(prefix="shipyard-test-")).resolve()
    self.path, self.files = self.tmp / "shipyard.sqlite", {}
    self.db = sqlite3.connect(self.path, isolation_level=None)
    self.db.execute("PRAGMA journal_mode=WAL")
    self.db.execute("PRAGMA synchronous=OFF")
    self.db.executescript(BEFORE)
    for c, d in NEWER if newer else []:
      self.db.execute(f"ALTER TABLE runs ADD COLUMN {c} {d}")

  def close(self):
    self.db.close()
    shutil.rmtree(self.tmp)

  def study(self, name, toml="", listed=True):
    f = self.tmp / "studies" / name / "study.toml"
    f.parent.mkdir(parents=True)
    f.write_text(toml)
    if listed:
      self.files[name] = f
    return f.parent

  def local(self, key, target, slug, rep):
    return self.tmp / "studies" / key.partition("#")[0] / mig.runs_path(key) / run_dir_name(target) / slug / f"r{rep}"

  def run(self, study, rep=1, at=100, target="m", slug="n=1", files=None, link=None, **kw):
    """A run queued at at, submitted just after; files: {name: text} copied back, {} (the default) one with its
    content its own; link: hard links of those of (study, rep)."""
    r = {"pkey": json.dumps({"n": slug[2:]}), "state": "completed", "queued": at, "submitted": at + 1 if at else None, "started": at + 2 if at else None,
         "job": f"{at}_{rep}", "warm": 0, "variant": "default", "array": None,
         "run_dir": f"/root/studies/{study.partition('#')[0]}/{'trial/' if '#' in study else ''}runs/{target}/{slug}/r{rep}",
         "run_env": json.dumps({"fp": {"script": "a", "env": "b", "sbatch": "c"}}), **kw}
    cols = ["study", "target", "slug", "rep", *r]
    i = self.db.execute(f"INSERT INTO runs ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", (study, target, slug, rep, *r.values())).lastrowid
    d = self.local(study, target, slug, rep)
    if link:
      shutil.copytree(self.local(link[0], target, slug, link[1]), d, copy_function=os.link)
    elif files is not False:
      for k, v in (files or {"stdout": f"run {i}\n", "sub/out": f"{i}"}).items():
        (d / k).parent.mkdir(parents=True, exist_ok=True)
        (d / k).write_text(v)
    return i

  def kept(self, study, k, **info):
    f = self.tmp / "studies" / study / "trial" / "kept" / str(k) / "kept.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"k": k, **info}))

  def migrate(self, **files):
    self.db.close()
    return mig.migrate(self.path, {**self.files, **files})

  def rows(self, table="runs", path=None, order="id"):
    with closing(sqlite3.connect(path or self.path)) as db:
      db.row_factory = sqlite3.Row
      return [dict(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY {order}")]

  def all(self, path=None):
    return {r["id"]: r for r in self.rows(path=path)}

  def tree(self, *under):
    top = self.tmp.joinpath("studies", *under)
    return {str(f.relative_to(top)): f.read_text() for f in sorted(top.rglob("*")) if f.is_file() and f.name != "study.toml"}


def another_disk(top):
  """Patches Path.rename: trial/ (under top) is on another file system."""
  rename = Path.rename

  def other(p, to):
    if "trial" in Path(p).relative_to(top).parts and "runs" == Path(to).relative_to(top).parts[2]:
      raise OSError(errno.EXDEV, "Invalid cross-device link")
    return rename(p, to)
  return mock.patch.object(Path, "rename", other)


class Migrate(unittest.TestCase):
  def before(self, **kw):
    b = Before(**kw)
    self.addCleanup(b.close)
    return b

  # places, batches, files
  def test_one_pool(self):
    b = self.before()
    b.study("s")
    r1, r2, r3 = b.run("s", 1, 100), b.run("s", 2, 100), b.run("s", 3, 300)
    t = b.run("s#trial", 1, 200)
    k = b.run("s#kept:2", 1, 150)
    old = b.run("s#trial", 2, None, job=None, files=False, state="failed", run_env=None)
    b.kept("s", 2, why="before")
    (b.tmp / "studies/s/trial/results").mkdir()
    (b.tmp / "studies/s/trial/results/results.csv").write_text("csv")
    b.db.execute("INSERT INTO settings VALUES ('trial:s', '{}'), ('x', '1')")
    out = b.migrate()
    runs, batches = b.all(), {x["id"]: x for x in b.rows("batches")}
    self.assertEqual(set(runs), {r1, r2, r3, t, k, old})
    of = lambda i: {c: batches[runs[i]["batch"]][c] for c in ("study", "kind", "created", "note", "counts")}  # noqa: E731
    self.assertEqual(of(r1), {"study": "s", "kind": "run", "created": 100, "note": None, "counts": 1})
    self.assertEqual(of(t), {"study": "s", "kind": "try", "created": 200, "note": "trial", "counts": 0})
    self.assertEqual(of(old), {"study": "s", "kind": "try", "created": None, "note": "before batches", "counts": 0})
    self.assertEqual(runs[r1]["batch"], runs[r2]["batch"])
    self.assertEqual([runs[i]["batch"] for i in (old, r1, k, t, r3)], [1, 2, 3, 4, 5])  # (in the order of time)
    self.assertEqual({r["study"] for r in runs.values()}, {"s"})
    self.assertEqual(b.tree("s", "runs"), {f"m/n=1/{i}/{f}": x for i in (r1, r2, r3, t, k) for f, x in (("stdout", f"run {i}\n"), ("sub/out", f"{i}"))})
    self.assertEqual(set(b.tree("s", "trial")), {"results/results.csv", "kept/2/kept.json"})  # (what is no run's stays)
    self.assertFalse((b.tmp / "studies/s/trial/runs").exists())
    self.assertEqual([r["key"] for r in b.rows("settings", order="key")], ["results:s", "x"])  # (its results: to write anew)
    self.assertEqual((out["left"], out["missing"], out["errors"]), ([], [], []))
    # the database as it was beside it; again: nothing
    self.assertEqual({r["study"] for r in b.rows(path=out["copy"])}, {"s", "s#trial", "s#kept:2"})
    was = b.rows(), b.rows("moves")
    self.assertIsNone(b.migrate()["copy"])
    self.assertEqual((b.rows(), b.rows("moves")), was)
    with closing(sqlite3.connect(b.path)) as db:
      self.assertEqual((db.execute("PRAGMA user_version").fetchone()[0], db.execute("PRAGMA journal_mode").fetchone()[0]), (1, "wal"))

  def test_new_tables(self):
    """Ids are never used again (nor those of rows dropped, of arrays gone); a column shipyard does not know stays."""
    b = self.before()
    b.study("s")
    b.db.execute("ALTER TABLE runs ADD COLUMN mine TEXT")
    i = b.run("s", mine="x", array=70)
    b.run("s#trial", 1, 200, id=40)
    b.run("s#kept:1", 1, 200, id=50, link=("s#trial", 1))
    b.migrate()
    self.assertEqual(set(b.all()), {i, 40})
    self.assertEqual(b.all()[i]["mine"], "x")
    with closing(sqlite3.connect(b.path)) as db:
      new = [db.execute("INSERT INTO runs (study, target, pkey, rep) VALUES ('s', 'm', '{\"n\": \"1\"}', 1)").lastrowid for _ in range(2)]
      self.assertEqual(new, [51, 52])  # (and as many of a repeat as there are)
      self.assertEqual(db.execute("INSERT INTO arrays (study) VALUES ('s')").lastrowid, 71)
      self.assertEqual({r[1] for r in db.execute("PRAGMA index_list(runs)")}, {"runs_state", "runs_point"})
      have = {r[1] for r in db.execute("PRAGMA table_info(runs)")}
      self.assertLessEqual({c for t, c, _ in COLUMNS if t == "runs"}, have)
      self.assertLessEqual({"batch", "dont_count", "assumed", "asked", "fetched", "dir_gone"}, have)
      self.assertFalse([r for r in db.execute("SELECT name FROM sqlite_master WHERE name LIKE '%before%'")])

  def test_before_the_newer_columns(self):
    b = self.before(newer=False)
    b.study("s", "repeats = 3\nwarmup = 1\n")
    a, c = (b.db.execute("INSERT INTO runs (study, target, pkey, rep, slug, state, job) VALUES ('s', 'm', '{}', ?, 'p', 'failed', 'j')", (n,)).lastrowid for n in (1, 2))
    b.migrate()
    self.assertEqual([b.all()[i]["warm"] for i in (a, c)], [1, 0])

  def test_nothing_to_do(self):
    b = self.before()
    self.assertIsNone(mig.migrate(b.tmp / "none.sqlite", {})["copy"])
    self.assertFalse((b.tmp / "none.sqlite").exists())
    b.migrate()  # (no runs: the tables made anew all the same)
    self.assertEqual(b.rows(), [])

  # the same run in several places
  def test_copies_of_a_run(self):
    b = self.before()
    b.study("s")
    k1 = b.run("s#kept:1", 1, 100)
    t = b.run("s#trial", 1, 200)
    b.run("s#kept:2", 1, 200, link=("s#trial", 1))  # (the same files)
    b.run("s#kept:3", 1, 200, files={"stdout": f"run {t}\n"})  # (the same bytes, fewer files)
    x = b.run("s#kept:4", 1, 300)
    k6 = b.run("s#kept:6", 1, 300, link=("s#kept:4", 1), metrics="{}")
    out = b.migrate()
    self.assertEqual(set(b.all()), {k1, t, k6})  # (the trial's row, else the newest copy's)
    self.assertEqual(b.tree("s"), {f"runs/m/n=1/{i}/{f}": v for i, o in ((k1, k1), (t, t), (k6, x)) for f, v in (("stdout", f"run {o}\n"), ("sub/out", f"{o}"))})
    self.assertEqual(out["left"], [])
    self.assertEqual(out["studies"]["s"]["copies"], 3)
    self.assertEqual({m["old_run"]: m["run"] for m in b.rows("moves")}[x], k6)  # (a link to #x: its run)
    self.assertEqual(len(b.rows("batches")), 3)
    self.assertFalse((b.tmp / "studies/s/trial").exists())

  def test_a_copy_that_differs_stays(self):
    b = self.before()
    b.study("s")
    t = b.run("s#trial", 1, 200)
    changed = [("s#kept:1", {"stdout": f"run {t}\n", "sub/out": "0"}), ("s#kept:2", {"stdout": f"run {t}\n", "more": "x"})]
    for key, files in changed:
      b.run(key, 1, 200, files=files)
    b.run("s#kept:3", 1, 200, link=("s#trial", 1))
    (b.local("s#kept:3", "m", "n=1", 1) / "l").symlink_to("stdout")
    with self.assertLogs("shipyard", "WARNING") as log:
      out = b.migrate()
    self.assertEqual(set(b.all()), {t})
    left = [b.local(f"s#kept:{k}", "m", "n=1", 1) for k in (1, 2, 3)]
    self.assertEqual(sorted(out["left"]), [str(d) for d in left])
    self.assertEqual(len([x for x in log.output if "not the same" in x]), 3)
    for d, (_, files) in zip(left, changed):
      self.assertEqual({str(f.relative_to(d)): f.read_text() for f in d.rglob("*") if f.is_file()}, files)
    self.assertEqual(mig.migrate(b.path, b.files)["left"], [])  # (said once)

  def test_a_copy_takes_the_place_of_files_gone(self):
    b = self.before()
    b.study("s")
    t = b.run("s#trial", 1, 200, files=False)
    c = b.run("s#kept:1", 1, 200)
    out = b.migrate()
    self.assertEqual(b.tree("s", "runs"), {f"m/n=1/{t}/stdout": f"run {c}\n", f"m/n=1/{t}/sub/out": f"{c}"})
    self.assertEqual(out["missing"], [])

  def test_runs_that_look_alike_stay_two(self):
    """Nothing to tell them by (no time, no job): both stay."""
    b = self.before()
    b.study("s")
    for k in (1, 2):
      b.run(f"s#kept:{k}", 1, None, job=None)
    self.assertEqual(len(b.migrate()["missing"]), 0)
    self.assertEqual(len(b.all()), 2)
    self.assertEqual(len(b.tree("s", "runs")), 4)

  def test_remove_copy_keeps_what_is_linked(self):
    """Of a copy nothing is removed that the run's own files are links to."""
    b = self.before()
    d, c = b.tmp / "d", b.tmp / "c"
    (c / "sub").mkdir(parents=True)
    (c / "sub" / "x").write_text("x")
    d.symlink_to(c)
    self.assertFalse(mig.remove_copy(c, d))
    d.unlink()
    d.mkdir()
    (d / "sub").symlink_to(c / "sub")
    self.assertFalse(mig.remove_copy(c, d))
    (d / "sub").unlink()
    (d / "sub").mkdir()
    (d / "sub" / "x").symlink_to(c / "sub" / "x")
    self.assertFalse(mig.remove_copy(c, d))
    self.assertEqual((c / "sub" / "x").read_text(), "x")

  # moved runs (Make real run)
  def test_moved_runs(self):
    b = self.before()
    b.study("s")
    env = lambda **x: json.dumps({"fp": {}, **x})  # noqa: E731
    b.run("s", 1, 50)
    real = b.run("s", 2, 200, job="j_0", run_env=env(ran_rep=1), run_dir="/root/studies/s/runs/m/n=1/r2")
    shutil.rmtree(b.local("s", "m", "n=1", 2))
    b.run("s#kept:1", 1, 200, job="j_0", run_env=env(), id=90)  # (kept before it was made real)
    t = b.run("s#trial", 1, 300)  # (its directory there: the next trial run's)
    with_files = b.local("s", "m", "n=1", 2)
    shutil.copytree(b.local("s#kept:1", "m", "n=1", 1), with_files)
    b.migrate()
    r = b.all()[real]
    self.assertNotIn(90, b.all())
    self.assertEqual((r["rep"], r["dir_gone"], b.all()[t]["dir_gone"]), (1, None, None))
    self.assertEqual({x["id"]: x["kind"] for x in b.rows("batches")}[r["batch"]], "run")
    self.assertEqual(b.tree("s", "runs", "m", "n=1", str(real)), {"stdout": "run 90\n", "sub/out": "90"})

  # stale columns, directories of other runs
  def test_never_ran(self):
    """What the run before it left in the row of one that never ran is not its own."""
    b = self.before()
    b.study("s")
    stale = {"run_dir": "/d", "copied": '{"stdout": [1, 1]}', "computed": "{}", "settings": 3, "job": None, "started": None}
    a = b.run("s#trial", 1, 300, state="cancelled", files=False, **stale)
    w = b.run("s#trial", 2, 300, state="waiting", files=False, **stale, submitted=None)
    k = b.run("s#kept:1", 1, 100, run_dir="/d", settings=3, array=9, copied='{"stdout": [1, 1]}')
    p = b.run("s", 1, 400, state="pending", copied="{}", files=False)
    b.db.execute("INSERT INTO arrays (id, study, job) VALUES (9, 's#trial', '100')")
    b.migrate()
    runs = b.all()
    for i in (a, w):
      self.assertEqual({runs[i][c] for c in ("run_dir", "run_env", "copied", "computed", "settings", "dir_gone")}, {None})
    self.assertEqual((runs[k]["run_dir"], runs[k]["settings"], runs[k]["array"], runs[k]["dir_gone"], runs[k]["copied"]), ("/d", 3, 9, None, '{"stdout": [1, 1]}'))
    self.assertIsNone(runs[p]["copied"])

  def test_dir_gone(self):
    b = self.before()
    b.study("s")
    k1, k2, t = b.run("s#kept:1", 1, 100), b.run("s#kept:2", 1, 200), b.run("s#trial", 1, 300)
    e = b.run("s#trial", 1, 250, target="m%e", run_dir=b.rows()[0]["run_dir"])
    o = b.run("s#trial", 1, 50, target="other", run_dir=b.rows()[0]["run_dir"])
    b.migrate()
    runs = b.all()
    self.assertEqual([runs[i]["dir_gone"] for i in (k1, k2, t, e, o)], [1, 1, None, 1, None])
    self.assertEqual(len({runs[i]["run_dir"] for i in (k1, k2, t)}), 1)  # (it stays written)

  def test_two_points_of_one_name(self):
    """Two keys of a point with the same name had one directory: its files are the last run's."""
    b = self.before()
    b.study("s")
    b.run("s", 1, 100, pkey='{"n": 1}', files=False)
    new = b.run("s", 1, 200)
    with self.assertLogs("shipyard", "WARNING"):  # (the first's: said)
      out = b.migrate()
    self.assertEqual(set(b.tree("s", "runs")), {f"m/n=1/{new}/stdout", f"m/n=1/{new}/sub/out"})
    self.assertEqual(len(out["missing"]), 1)
    self.assertEqual(len(b.all()), 2)

  def test_arrays(self):
    """An array of another study, one gone, one whose id was used again (another job): not the run's."""
    b = self.before()
    b.study("s")
    b.db.execute("INSERT INTO arrays (id, study, job) VALUES (1, 's#trial', '11'), (2, 'o#trial', '12'), (3, 's', 'shell5')")
    ids = [b.run("s#trial", n, 100 + n, array=a, job=j, state=st) for n, (a, j, st) in enumerate(
      [(1, "11_0", "completed"), (2, "12_0", "completed"), (4, "13_0", "failed"), (3, "shell4", "completed"), (3, "shell5", "completed"), (1, "11_1", "running")], 1)]
    b.migrate()
    self.assertEqual([b.all()[i]["array"] for i in ids], [1, None, None, None, 3, 1])
    self.assertEqual([a["study"] for a in b.rows("arrays")], ["s", "o", "s"])

  def test_under_way(self):
    b = self.before()
    b.study("s")
    b.db.execute("INSERT INTO arrays (id, study, job, jobdir) VALUES (5, 's#trial', '7', '/root/studies/s/trial/jobs/a5')")
    t = b.run("s#trial", 1, 300, state="running", array=5, job="7_0", files=False)
    out = b.migrate()
    r = b.all()[t]
    self.assertEqual((r["state"], r["array"], r["job"], r["run_dir"]), ("running", 5, "7_0", "/root/studies/s/trial/runs/m/n=1/r1"))
    self.assertEqual(b.rows("arrays")[0]["jobdir"], "/root/studies/s/trial/jobs/a5")
    self.assertEqual((out["missing"], b.rows("moves")[0]["done"], b.rows("moves")[0]["dest"]), ([], 1, f"runs/m/n=1/{t}"))

  def test_version(self):
    """The study's version a run was made with, where only the history has it (its time); none before that."""
    b = self.before()
    b.study("s")
    b.db.execute("INSERT INTO versions (id, kind, name, n, at, origin) VALUES (1, 'studies', 's', 1, 150, 'form'), (2, 'studies', 'o', 1, 160, 'form'), "
                 "(3, 'studies', 's', 2, 250, 'form')")
    ids = [b.run("s", 1, 100), b.run("s", 2, 200), b.run("s", 3, 300), b.run("s", 4, 300, settings=1)]
    b.migrate()
    self.assertEqual([b.all()[i]["settings"] for i in ids], [None, 1, 3, 1])

  # warm-up runs, runs left out
  def test_warm_by_its_place(self):
    b = self.before()
    b.study("s", "repeats = 4\nwarmup = 2\n")
    b.kept("s", 1, repeats=2, warmup=1)
    b.kept("s", 2, repeats=1, warmup=0)
    b.db.execute("INSERT INTO settings VALUES ('trial:s', '{\"repeats\": 3, \"warmup\": 1}')")
    ids = [b.run(key, n, at, warm=None) for at, key, n in
           [(100, "s", 1), (100, "s", 2), (100, "s", 3), (200, "s#kept:1", 1), (200, "s#kept:1", 2), (300, "s#kept:2", 1), (400, "s#trial", 1), (400, "s#trial", 2)]]
    b.migrate()
    self.assertEqual([b.all()[i]["warm"] for i in ids], [1, 1, 0, 1, 0, 0, 1, 0])

  def test_kept_json_that_does_not_read(self):
    """No reason not to start: its runs are none of the warm-up's."""
    b = self.before()
    b.study("s")
    for k, text in ((1, b"\xff\xfe"), (2, b"[")):
      b.kept("s", k)
      (b.tmp / f"studies/s/trial/kept/{k}/kept.json").write_bytes(text)
    ids = [b.run(f"s#kept:{k}", 1, k * 100, warm=None) for k in (1, 2)]
    self.assertEqual(b.migrate()["errors"], [])
    self.assertEqual([b.all()[i]["warm"] for i in ids], [0, 0])

  def test_warm_beyond_the_warm_up(self):
    """A batch had its own warm-up runs: with one before it that counts it is an extra one (2). Not after a change
    (the runs before are outdated), nor where that one failed or is left out."""
    b = self.before()
    b.study("s", 'repeats = 3\nwarmup = 1\nleave_out = ["m/n=4/r1"]\n')
    fp = lambda x: json.dumps({"fp": {"script": x, "env": "b", "sbatch": "c"}})  # noqa: E731
    two = [b.run("s", n, at, warm=w) for n, at, w in [(1, 100, 1), (2, 100, 0), (3, 200, 1), (4, 200, 0), (5, 300, 1)]]
    changed = [b.run("s", n, at, slug="n=2", warm=w, run_env=fp(x)) for n, at, w, x in [(1, 100, 1, "old"), (2, 100, 0, "old"), (3, 200, 1, "new"), (4, 200, 0, "new"), (5, 300, 1, "new")]]
    failed = [b.run("s", n, at, slug="n=3", warm=1, state=st) for n, at, st in [(1, 100, "failed"), (2, 200, "completed")]]
    out = [b.run("s", n, at, slug="n=4", warm=1) for n, at in [(1, 100), (2, 200)]]
    per_rep = [b.run("s", n, at, slug="n=5", warm=w, run_env=fp(f"rep {n}"), settings=v) for n, at, w, v in [(1, 100, 1, 7), (2, 100, 0, 7), (3, 200, 1, 7), (4, 300, 1, 8)]]
    trial = [b.run("s#trial", n, at, warm=1) for n, at in [(1, 150), (2, 250)]]
    b.migrate()
    warm = lambda ids: [b.all()[i]["warm"] for i in ids]  # noqa: E731
    self.assertEqual(warm(two), [1, 0, 2, 0, 2])
    self.assertEqual(warm(changed), [1, 0, 1, 0, 2])
    self.assertEqual(warm(failed), [1, 1])
    self.assertEqual(warm(out), [1, 1])
    self.assertEqual(warm(per_rep), [1, 0, 2, 1])
    self.assertEqual(warm(trial), [1, 1])

  def test_warm_of_more_points(self):
    """A point added later has its own warm-up."""
    b = self.before()
    b.study("s", "repeats = 2\nwarmup = 1\n")
    pts = lambda *xs: json.dumps([{"slug": f"L={x}", "values": {"L": x}} for x in xs])  # noqa: E731
    ids = [b.run("s", n, at, warm=w, points=pts(*xs)) for n, at, w, xs in [(1, 100, 1, (4, 8)), (2, 100, 0, (4, 8)), (3, 200, 1, (16,)), (4, 200, 0, (16,)), (5, 300, 1, (4, 16))]]
    b.migrate()
    self.assertEqual([b.all()[i]["warm"] for i in ids], [1, 0, 1, 0, 2])

  def test_left_out(self):
    b = self.before()
    b.study("s", 'leave_out = ["m/n=1/r2", "m/L=4/r1", "m/L=4/r2", "m/L=8/r2", "m/n=1/r1x"]\n')
    pts = json.dumps([{"slug": "L=4", "values": {}}, {"slug": "L=8", "values": {}}])
    a = b.run("s", 1, 100)
    r = b.run("s", 2, 100, run_env=json.dumps({"ran_rep": 1}), job="x")  # (by the repeat it had, not the one it ran as)
    p, q = b.run("s", 1, 100, slug="point", points=pts), b.run("s", 2, 100, slug="point", points=pts)
    t = b.run("s#trial", 2, 200)
    was = b.files["s"].read_text()
    b.migrate()
    self.assertEqual([b.all()[i]["dont_count"] for i in (a, r, p, q, t)], [None, 1, '["L=4"]', 1, None])
    self.assertEqual(b.files["s"].read_text(), was)

  # studies not listed
  def test_not_listed(self):
    """Its rows change, its files stay until it is listed: then they move, and what they say of its runs counts."""
    b = self.before()
    b.study("s")
    d = b.study("o", 'repeats = 3\nwarmup = 1\nleave_out = ["m/n=1/r2"]\n', listed=False)
    b.kept("o", 1, repeats=2, warmup=1)
    ids = [b.run("o", n, 100, warm=None) for n in (1, 2)] + [b.run("o#kept:1", 1, 200, warm=None), b.run("o#trial", 1, 300, warm=None)]
    was = b.tree("o")
    out = b.migrate()
    self.assertFalse(out["studies"]["o"]["listed"])
    self.assertEqual(b.tree("o"), was)
    self.assertEqual({r["study"] for r in b.rows()}, {"o"})
    self.assertEqual([b.all()[i]["warm"] for i in ids], [None, None, None, 0])
    (d / "study.toml").write_text("not = [toml")  # (listed, but it does not read: its files are known all the same)
    b.migrate(o=d / "study.toml")
    self.assertEqual(len(b.tree("o", "runs")), 8)
    (d / "study.toml").write_text('repeats = 3\nwarmup = 1\nleave_out = ["m/n=1/r2"]\n')
    with closing(mig.connect(b.path)) as db:
      self.assertEqual(mig.pending(db), {"o"})
    b.migrate(o=d / "study.toml")
    self.assertEqual([(b.all()[i]["warm"], b.all()[i]["dont_count"]) for i in ids], [(1, None), (0, 1), (1, None), (0, None)])
    with closing(mig.connect(b.path)) as db:
      self.assertEqual(mig.pending(db), set())

  def test_study_files_of(self):
    b = self.before()
    fs = [b.study("a") / "study.toml", b.study("b", 'name = "x"') / "study.toml", b.study("c", "= no") / "study.toml",
          b.study("d", 'name = "e"') / "study.toml", b.study("e") / "study.toml"]
    self.assertEqual(mig.study_files_of([*fs, b.tmp / "none.toml"]), {"a": fs[0], "x": fs[1]})

  # the database
  def test_open_elsewhere(self):
    """Another process has it open: nothing is touched."""
    b = self.before()
    b.study("s")
    b.run("s#trial")
    was, tree = b.rows(), b.tree()
    b.db.execute("SELECT 1 FROM runs").fetchall()  # (its connection stays open)
    connect = mig.connect
    def quick(path):
      db = connect(path)
      db.execute("PRAGMA busy_timeout=50")
      return db
    with mock.patch.object(mig, "connect", quick), self.assertRaisesRegex(mig.Busy, "stop the running shipyard"):
      mig.migrate(b.path, b.files)
    self.assertEqual((b.rows(), b.tree()), (was, tree))
    self.assertFalse(list(b.tmp.glob("*one-pool*")))
    self.assertEqual(b.db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
    self.assertTrue(b.migrate()["copy"])

  def test_copy_never_over_another(self):
    b = self.before()
    b.study("s")
    b.run("s#trial")
    first = b.path.with_name(b.path.name + ".before-one-pool")
    first.write_text("an earlier one")
    b.path.chmod(0o600)
    out = b.migrate()
    self.assertEqual(first.read_text(), "an earlier one")
    self.assertEqual(out["copy"], f"{first}.2")
    self.assertEqual(Path(out["copy"]).stat().st_mode & 0o777, 0o600)
    self.assertEqual(b.rows(path=out["copy"])[0]["study"], "s#trial")

  def test_no_copy_no_change(self):
    b = self.before()
    b.study("s")
    b.run("s#trial")
    was, tree = b.rows(), b.tree()
    with mock.patch.object(mig, "copy_database", side_effect=OSError("disk full")), self.assertRaises(OSError):
      b.migrate()
    with mock.patch.object(mig, "settle", side_effect=RuntimeError("no")), self.assertRaises(RuntimeError):
      b.migrate()
    self.assertEqual((b.rows(), b.tree()), (was, tree))

  # the files
  def test_other_file_system(self):
    """A trial kept on another disk: copied, then removed once every file of it is there."""
    b = self.before()
    b.study("s")
    ids = [b.run("s", 1, 100), b.run("s#trial", 1, 200)]
    with another_disk(b.tmp):
      b.migrate()
    self.assertEqual(b.tree("s"), {f"runs/m/n=1/{i}/{f}": x for i in ids for f, x in (("stdout", f"run {i}\n"), ("sub/out", f"{i}"))})

  def test_other_file_system_cut_short(self):
    """Cut short as it copies: what is there of the copy is not taken for the run's files."""
    b = self.before()
    b.study("s")
    i = b.run("s#trial", 1, 200)

    def part(src, dest, **_):
      dest.mkdir()
      (dest / "stdout").write_text("ru")
      raise KeyboardInterrupt
    with another_disk(b.tmp):
      with mock.patch.object(shutil, "copytree", part), self.assertRaises(KeyboardInterrupt):
        b.migrate()
      self.assertEqual(b.migrate()["left"], [])
    self.assertEqual(b.tree("s"), {f"runs/m/n=1/{i}/stdout": f"run {i}\n", f"runs/m/n=1/{i}/sub/out": f"{i}"})

  def test_a_run_elsewhere_by_a_link(self):
    b = self.before()
    b.study("s")
    i = b.run("s#trial", 1, 200)
    d = b.local("s#trial", "m", "n=1", 1)
    shutil.move(d, b.tmp / "disk")
    d.symlink_to(os.path.relpath(b.tmp / "disk", d.parent))
    b.migrate()
    self.assertEqual((b.tmp / "studies/s/runs/m/n=1" / str(i) / "stdout").read_text(), f"run {i}\n")

  def test_one_that_cannot_move(self):
    """Said, and tried again the next time; the others move."""
    b = self.before()
    b.study("s")
    a, c = b.run("s", 1, 100), b.run("s", 2, 100)
    put = mig.put
    def no(src, dest):
      if src.name == "r1":
        raise PermissionError(13, "Permission denied")
      put(src, dest)
    with mock.patch.object(mig, "put", no), self.assertLogs("shipyard", "WARNING"):
      self.assertEqual(len(b.migrate()["errors"]), 1)
    self.assertEqual(set(b.tree("s", "runs")), {"m/n=1/r1/stdout", "m/n=1/r1/sub/out", f"m/n=1/{c}/stdout", f"m/n=1/{c}/sub/out"})
    b.migrate()
    self.assertEqual({x.split("/")[2] for x in b.tree("s", "runs")}, {str(a), str(c)})

  def test_no_copy_in_the_place_of_one_that_cannot_move(self):
    b = self.before()
    b.study("s")
    t = b.run("s#trial", 1, 200)
    b.run("s#kept:1", 1, 200, files={"stdout": "fewer"})
    put = mig.put
    def no(src, dest):
      if "kept" not in src.parts:
        raise PermissionError(13, "Permission denied")
      put(src, dest)
    with mock.patch.object(mig, "put", no), self.assertLogs("shipyard", "WARNING"):
      self.assertEqual(b.migrate()["missing"], [])  # (they are there: said once, that they cannot move)
    with self.assertLogs("shipyard", "WARNING"):
      self.assertEqual(b.migrate()["left"], [str(b.local("s#kept:1", "m", "n=1", 1))])
    self.assertEqual(b.tree("s", "runs"), {f"m/n=1/{t}/stdout": f"run {t}\n", f"m/n=1/{t}/sub/out": f"{t}"})

  def test_copy_back_cut_short(self):
    """A copy back killed as it put the new files in their place: the run's files are those aside."""
    b = self.before()
    b.study("s")
    i = b.run("s", 1, 100)
    d = b.local("s", "m", "n=1", 1)
    top = d.with_name(".r1.copying-x")
    top.mkdir()
    (top / "lock").touch()
    d.rename(top / "was")
    b.migrate()
    self.assertEqual(set(b.tree("s", "runs")), {f"m/n=1/{i}/stdout", f"m/n=1/{i}/sub/out"})

  # cut short
  def many(self):
    """One of everything that is moved, dropped or left."""
    b = Before()
    b.study("s", 'repeats = 2\nwarmup = 1\nleave_out = ["m/n=1/r2"]\n')
    b.study("o")
    b.kept("s", 2, repeats=1)
    b.db.execute("INSERT INTO settings VALUES ('trial:s', '{}')")
    b.db.execute("INSERT INTO arrays (id, study, job) VALUES (1, 's#trial', '200')")
    for n, at in ((1, 100), (2, 100), (3, 400)):
      b.run("s", n, at, warm=None)
    b.run("s#trial", 1, 200, array=1)
    b.run("s#kept:1", 1, 200, link=("s#trial", 1))
    b.run("s#kept:2", 1, 200, files={"stdout": "another"})
    b.run("o#kept:1", 1, 50)
    return b

  def test_killed_at_every_line(self):
    """Killed (as by kill -9) before any line of it, then run again: as if it had not been, and a copy of the
    database as it was is there."""
    def state(b):
      return [b.rows(t) for t in ("runs", "batches", "arrays", "moves")], [{**r, "value": ""} for r in b.rows("settings", order="key")], b.tree()

    def run(b, seen, at=None):  # (seen: the lines it ran, in order; at: killed before that one)
      def line(frame, event, _):
        if event == "line":
          seen.append(frame.f_lineno)
          if len(seen) == at:
            os._exit(9)
        return line
      sys.settrace(lambda frame, event, arg: line if frame.f_code.co_filename == mig.__file__ else None)
      try:
        mig.migrate(b.path, b.files)
      finally:
        sys.settrace(None)
    for disks, since in ((False, 0), (True, mig.put.__code__.co_firstlineno)):  # (the trial on another disk: the lines that copy)
      with self.subTest(another_disk=disks):
        b = self.many()
        b.db.close()
        before, seen = b.rows(), []
        with another_disk(b.tmp) if disks else nullcontext(), self.assertLogs("shipyard"):
          run(b, seen)
        whole = state(b)
        b.close()
        self.assertEqual(len(whole[0][0]), 5)
        first, last = {}, {}
        for n, ln in enumerate(seen, 1):
          first.setdefault(ln, n)
          last[ln] = n
        moving = mig.move_files.__code__.co_firstlineno  # (the lines that move files: their last time too)
        ats = sorted({*(n for ln, n in first.items() if ln >= since), *(n for ln, n in last.items() if ln >= max(since, moving))})
        self.assertGreater(len(ats), 15)
        for at in ats:
          self.killed(at, seen[at - 1], disks, run, state, before, whole)

  def killed(self, at, ln, disks, run, state, before, whole):
    b = self.many()
    b.db.close()
    self.addCleanup(shutil.rmtree, b.tmp, True)
    with another_disk(b.tmp) if disks else nullcontext():
      pid = os.fork()
      if not pid:
        try:
          os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
          run(b, [], at)
        finally:
          os._exit(1)  # (not killed: it ran another way)
      self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 9, at)
      with self.assertLogs("shipyard"):
        mig.log.info("again")
        mig.migrate(b.path, b.files)
    with self.subTest(line=ln):
      self.assertEqual(state(b), whole)
      copies = [c for c in b.tmp.glob("*.before-one-pool*") if c.suffix != ".part"]
      self.assertTrue(any(b.rows(path=c) == before for c in copies))
    b.close()


if __name__ == "__main__":
  unittest.main()
