"""How much work an answer is (no times: they are counted; by hand: tests/speed.py): within one_answer (yard.py) the
configuration is looked at once and each query asked once, until something is written; each build of a study's plan is
looked at once; and what comes out is the same as without. A run's files: found by a pattern as by matching it against
each of them; what is missing looked for again only when a directory of the run changed."""

import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.test_states import T, Case

from shipyard.config import Config
from shipyard.studies import dirs_stamp, exprs, extract, glob_re, listing_cache, path_matches, run_files, run_listing

JOB = ("#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\necho {n} {twice} {n * 2} >> {shared_dir}/cache\n"
       "{launcher} {prefix}/bin/demo --n {n}\n")
STUDY = 'name = "{0}"\ncode = ["demo", "other"]\ntargets = ["local%default"]\nscript = "job.sh"\nrepeats = 4\nwarmup = 1\n\n[axes]\nn = [1, 2, 3, 4, 5]\n\n[computed]\ntwice = "n * 2"\n'


class SpeedCase(Case):
  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    cls.sb.write("codes/other.toml", f'[codes.other]\npath = "{cls.sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\nbuild_type = "Release"\n')


class RowsTest(SpeedCase):
  """What q keeps within one_answer."""
  def asked(self, f):
    """The queries the database got."""
    out, rows_now = [], self.y.rows_now
    with mock.patch.object(self.y, "rows_now", lambda sql, args=(): out.append(sql) or rows_now(sql, args)):
      f()
    return out

  def n(self):
    return self.y.q("SELECT COUNT(*) AS n FROM settings WHERE key LIKE ?", (self.id() + "%",))[0]["n"]

  def test_once(self):
    twice = lambda: (self.n(), self.n())  # noqa: E731
    self.assertEqual(len(self.asked(twice)), 2)
    with self.y.one_answer():
      self.assertEqual(len(self.asked(twice)), 1)
      with self.y.one_config():  # (one in another: the outer one goes on)
        self.assertEqual(self.asked(twice), [])
      self.assertEqual(self.asked(twice), [])
    self.assertEqual(len(self.asked(twice)), 2)

  def test_a_write_is_seen(self):
    """Through x, past it, and of another thread."""
    insert = lambda k: ("INSERT INTO settings VALUES (?, '1')", (self.id() + k,))  # noqa: E731
    def past(k):
      with self.y.lock:
        self.y.db.execute(*insert(k))
        self.y.db.commit()
    def beside(k):
      t = threading.Thread(target=past, args=(k,))
      t.start()
      t.join()
    with self.y.one_answer():
      for i, write in enumerate((lambda k: self.y.x(*insert(k)), past, beside)):
        self.assertEqual((self.n(), self.n()), (i, i))
        write(str(i))
        self.assertEqual((self.n(), self.n()), (i + 1, i + 1))

  def test_a_write_taken_back(self):
    with self.y.one_answer(), self.y.lock:
      self.y.db.execute("INSERT INTO settings VALUES (?, '1')", (self.id(),))
      self.assertEqual(self.n(), 1)
      self.y.db.rollback()
      self.assertEqual(self.n(), 0)

  def test_files_of_before_moved(self):
    """Written on a connection of its own (catalog.py move_pool): read again."""
    self.study()
    self.y.studies()
    def moved(db, files):
      with sqlite3.connect(db) as other:
        other.execute("INSERT INTO settings VALUES (?, '1')", (self.id(),))
      other.close()
      return {"pending": set()}
    with self.y.one_answer(), mock.patch("shipyard.runs.catalog.migrate", moved), mock.patch.object(self.y, "pool_left", {self.name}):
      self.assertEqual(self.n(), 0)
      self.y.move_pool({self.name})
      self.assertEqual(self.n(), 1)

  def test_rows_are_the_callers(self):
    self.y.set_setting(self.id(), "1")
    with self.y.one_answer():
      rows = self.y.q("SELECT * FROM settings WHERE key=?", (self.id(),))
      rows[0]["value"] = "changed"
      rows.append({})
      self.assertEqual(self.y.q("SELECT * FROM settings WHERE key=?", [self.id()]), [{"key": self.id(), "value": "1"}])

  def test_an_error_ends_it(self):
    with self.assertRaises(KeyError), self.y.one_answer():
      self.n()
      raise KeyError
    self.assertEqual(len(self.asked(lambda: (self.n(), self.n()))), 2)


class PlanTest(SpeedCase):
  """A study of two codes, 5 points each, with a warm-up run and {shared_dir}: 30 runs there, 10 to come."""
  def setUp(self):
    self.name = self.id().rpartition(".")[2]
    self.sb.add_study(self.name, STUDY.format(self.name), script=JOB)
    self.y.x("DELETE FROM runs")
    s = self.y.study(self.name)
    self.y.root(self.y.machine("local"))
    self.builds = sorted({(r["code"], r["target"], r["instance"]) for r in self.y.runs_of(s)[0]})
    for k in self.builds:
      self.y.x("INSERT INTO builds (code, machine, variant, state, env_sh, fingerprint, finished, install_sh) VALUES (?, ?, ?, 'done', '', 'host\ta\n', 1, 'x')", k)
    for r in self.y.runs_of(s)[0]:
      if r["rep"] <= 3:
        rid = self.run_(r["point"]["slug"], queued=r["rep"])
        env = json.loads(self.y.one("SELECT run_env FROM runs WHERE id=?", (rid,))["run_env"])
        self.y.x("UPDATE runs SET run_env=? WHERE id=?", (json.dumps({**env, "shared_dir": "/gone"}), rid))  # (of a build before)

  def test_the_same(self):
    """Every answer of the study, within and without."""
    def answers():
      return [self.y.study_plan(self.name), self.y.study_list(), self.y.study_batches(self.name), self.y.verify_state(self.name),
              self.y.captured_files(self.name), self.y.selection_results(self.name, "all"), self.y.matrix(), self.y.config_view()]
    self.y.__dict__.pop("_summary", None)
    without = json.dumps(answers(), sort_keys=True, default=str)
    self.y.__dict__.pop("_summary", None)
    self.y.__dict__.pop("_selected", None)
    with self.y.one_answer():
      self.assertEqual(json.dumps(answers(), sort_keys=True, default=str), without)
    p = json.loads(without)[0]
    self.assertEqual([sum(bool(r["run"]) == there for r in p["runs"]) for there in (True, False)], [30, 20])  # (10, each with an extra warm-up first)
    self.assertEqual({tuple(r["cold"]) for r in p["runs"]}, {("",)})

  def test_one_look(self):
    """The configuration once, each build once, its shared directory for each point once."""
    looks = []
    def count(of, name, what=lambda *a, **kw: None):
      real = getattr(of, name)
      def f(*a, **kw):
        looks.append((name, what(*a, **kw)))
        return real(*a, **kw)
      return mock.patch.object(of, name, f)
    with (self.y.one_answer(), count(Config, "stamp"), count(self.y, "cell_now", lambda c, m, v, memo: (c, m, v)),
          count(self.y, "shared_dir", lambda s, d, t, i, slug, build=None: (s.code, slug, build))):
      p = self.y.study_plan(self.name)
    self.assertEqual(looks.count(("stamp", None)), 1)
    self.assertEqual(sorted(k for n, k in looks if n == "cell_now"), self.builds)
    dirs = [k for n, k in looks if n == "shared_dir" and k[2] == "NEW"]  # (as cold_shared asks; the others: where a run is worked out)
    self.assertEqual((len(p["runs"]), len(dirs), len(set(dirs))), (50, 10, 10))

  def test_a_build_that_cannot_be_looked_at(self):
    """Its error each time, not what stands for it while it is looked at."""
    memo = {}
    for _ in range(2):
      with self.assertRaisesRegex(ValueError, "no such clone"), mock.patch.object(self.y, "snapshot", side_effect=ValueError("no such clone")):
        self.y.cell(*self.builds[0], memo)
    self.assertEqual(memo, {})
    self.assertEqual(self.y.cell(*self.builds[0], memo)["code"], "demo")
    with mock.patch.object(self.y, "cell_now", side_effect=ValueError("no such clone")):
      self.assertEqual({b["error"] for b in self.y.study_plan(self.name)["builds"]}, {"no such clone"})

  def test_expressions_parsed_once(self):
    self.y.study_plan(self.name)
    with mock.patch.object(exprs.ast, "parse", side_effect=AssertionError("parsed again")):
      self.y.study_plan(self.name)
    for _ in range(2):  # (one that does not parse: its error each time)
      with self.assertRaises(ValueError):
        exprs.calc("2 *", {})
      self.assertEqual(exprs.calc_names("2 *"), [])
    self.assertEqual([exprs.calc("g * 2x3", {"g": "4x5"}), exprs.calc("2x3", {}), exprs.calc_names("max(g, sbatch:nodes, 2x3) * g")], [[8, 15], [2, 3], ["g", "sbatch:nodes"]])


class FilesTest(unittest.TestCase):
  """The files of a run's directory a pattern names (studies/extract.py run_files), and when one of its directories changed."""
  FILES = ["stdout", "job.sh", "shipyard.exit", "a.json", "a.csv", ".hid", "b c.txt", "N=4.txt", "n=1_m=2/out.json", "n=1_m=2/stdout", "n=1_m=2/d/x.csv",
           "n=1_m=2/d/y.csv", "n=1_m=2x/out.json", "d/1.txt", "d/2.txt", "d/10.txt", "d/.x/1.txt", "d/e/f/1.txt", "d/e/f/2.log", "d.txt", "d-1/a.txt",
           "x[1].txt", "x1.txt", "x[.txt", "o/shipyard.d/a", ".h/a.txt", "q?.txt", "new\nline.txt", "D/1.txt"]
  PATS = [*FILES, "d", "d/", "./d", "/d", "d//1.txt", "", ".", "..", "/", "n=1_m=2", "n=1_m=2/d", "d/e", "d/e/f", ".h", "d/.x", "none", "d/none", "1.txt", "*", "**", "**/",
          "**/*", "*.txt", "**/*.txt", "**/1.txt", "d/*", "d/*.txt", "d/**/*.txt", "d/**/1.txt", "d/*/f", "d/*/f/*.txt", "d/.*", "d/?.txt", "d/[12].txt", "d/[!1].txt", "[ad]*",
          "x[1].txt", "x[[]1].txt", "x[", "x[.txt", "x]", "n=1_m=?/out.json", "n=1_m=2/*/x.csv", "n=*/out.json", "*/*", "/*", "//*", "/**/1.txt", "none/*.txt", "std*", "*.sh", "job.sh/*",
          "b c.*", "*=4.txt", "q?.txt", "new*", "new\nline.txt", "d/e/*", "d*/1.txt", "D/1.txt", "D/*", "o/*", "o/shipyard.d"]

  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.dir = Path(tmp.name) / "run"
    for f in self.FILES:
      (self.dir / f).parent.mkdir(parents=True, exist_ok=True)
      (self.dir / f).write_text(f)
    os.symlink(self.dir / "a.json", self.dir / "link.json")
    os.symlink(self.dir / "gone", self.dir / "d" / "dead.txt")
    os.symlink(self.dir / "d", self.dir / "linked")

  def test_found_as_matched(self):
    """As by matching the pattern against every file."""
    files = run_listing(self.dir)
    self.assertEqual(len(files), len(self.FILES) + 1)
    found = 0
    with listing_cache():
      for pat in [*self.PATS, "link.json", "linked", "linked/*", "d/dead.txt"]:
        want = [f for f, rel in files if path_matches(glob_re(pat), rel, pat)]
        with self.subTest(pat=pat):
          self.assertEqual(run_files(self.dir, pat), want)
        found += len(want)
    self.assertGreater(found, 150)
    self.assertEqual([f.name for f in run_files(self.dir, "d/*.txt")], ["1.txt", "10.txt", "2.txt"])
    self.assertEqual(run_files(self.dir / "none", "a"), [])
    with self.assertRaises(extract.re.error):
      run_files(self.dir, "a[z-a]")

  def test_the_directory_listed_once_no_pattern_made_twice(self):
    made = []
    real = extract.re.compile
    glob_re.cache_clear()
    with listing_cache(), mock.patch.object(extract.re, "compile", lambda p, *a: made.append(p) or real(p, *a)), mock.patch.object(extract.os, "walk", side_effect=os.walk) as walk:
      for _ in range(3):
        for pat in ("a.json", "d", "d/*.txt", "**/1.txt"):
          run_files(self.dir, pat)
    self.assertEqual((len(made), walk.call_count), (2, 1))

  def test_a_directory_changed(self):
    """A file that comes, goes or is renamed, however deep, also where the directory is given its time of before (a copy
    back does); not one written again in place."""
    was = dirs_stamp(self.dir)
    self.assertEqual([os.path.relpath(x[0], self.dir) for x in was], sorted({".", *(os.path.relpath(p, self.dir) for p in self.dir.rglob("*") if p.is_dir() and not p.is_symlink())}))
    self.assertIs(dirs_stamp(self.dir, was), was)
    self.assertEqual(dirs_stamp(self.dir), was)
    (self.dir / "d/e/f/1.txt").write_text("more of it")
    self.assertIs(dirs_stamp(self.dir, was), was)
    deep = self.dir / "d/e/f"
    def kept_time():
      t = deep.stat()
      (deep / "8.txt").write_text("")
      os.utime(deep, ns=(t.st_atime_ns, t.st_mtime_ns))
    for change in (lambda: (deep / "9.txt").write_text(""), lambda: (deep / "9.txt").unlink(), lambda: (deep / "1.txt").rename(deep / "3.txt"),
                   lambda: (deep / "g").mkdir(), lambda: (deep / "g/1.txt").write_text(""), kept_time):
      time.sleep(0.02)  # (the clock of the file system ticks)
      change()
      now = dirs_stamp(self.dir, was)
      self.assertNotEqual(now, was)
      self.assertEqual(now, dirs_stamp(self.dir))
      was = now
    self.assertIsNone(dirs_stamp(self.dir / "none"))
    self.assertIsNone(dirs_stamp(self.dir / "none", was))


class MissingTest(Case):
  """What is missing of a run, kept until a directory of it changed."""
  def setUp(self):
    self.study(tail='[[output]]\nname = "o"\npath = "a/b/c/{n}.txt"\n[[output]]\nname = "w"\npath = "a/*/*/*.csv"')
    self.a = self.run_(copied='["a/b/c/1.txt", "a/b/c/1.csv"]')
    self.deep = self.local(self.a) / "a/b/c"
    self.deep.mkdir(parents=True)
    for f in ("1.txt", "1.csv"):
      (self.deep / f).write_text("")
    self.looked = []
    real = self.y.lacking
    p = mock.patch.object(self.y, "lacking", lambda s, r: self.looked.append(r["id"]) or real(s, r))
    p.start()
    self.addCleanup(p.stop)

  def missing(self):
    return [x["what"] for x in self.states()[self.a]["missing"]]

  def old(self):
    """Its directories as of a while ago (a file's time is not set back: the clock is set on)."""
    now = time.time()
    p = mock.patch("shipyard.runs.states.time.time", lambda: now + 60)
    p.start()
    self.addCleanup(p.stop)

  def test_kept_until_a_directory_changed(self):
    self.old()
    self.assertEqual([self.missing(), self.missing()], [[], []])
    self.assertEqual(len(self.looked), 1)
    time.sleep(0.02)
    (self.deep / "1.txt").unlink()  # (three directories down: said at once)
    self.assertEqual([self.missing(), self.missing()], [["o"], ["o"]])
    self.assertEqual(len(self.looked), 2)
    time.sleep(0.02)
    (self.deep / "1.txt").write_text("")
    self.assertEqual(self.missing(), [])
    self.y._missing.clear()
    with mock.patch.object(extract.re, "compile", side_effect=AssertionError("made again")):
      self.y.missing_files(self.y.study(self.name), self.y.one("SELECT * FROM runs WHERE id=?", (self.a,)))

  def test_changed_this_moment(self):
    """Of a directory that changed just now what is there is not kept: more may come in the same tick of the clock."""
    same = dirs_stamp(self.deep.parents[2])
    with mock.patch("shipyard.runs.states.dirs_stamp", lambda *a: same):
      self.assertEqual(self.missing(), [])
      (self.deep / "1.txt").unlink()
      self.old()
      self.assertEqual([self.missing(), self.missing()], [["o"], ["o"]])
    self.assertEqual(len(self.looked), 2)

  def test_a_link_to_a_file_that_went(self):
    """No directory of the run says it: seen when the time is over."""
    f = self.deep / "1.txt"
    f.unlink()
    (to := self.sb.root / "elsewhere.txt").write_text("")
    f.symlink_to(to)
    self.old()
    self.assertEqual(self.missing(), [])
    to.unlink()
    self.assertEqual(self.missing(), [])
    now = time.time()
    with mock.patch("shipyard.runs.states.time.time", lambda: now + self.y.MISSING_KEPT + 1):
      self.assertEqual(self.missing(), ["o"])


if __name__ == "__main__":
  unittest.main()
