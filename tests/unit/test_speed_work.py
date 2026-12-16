"""How much work an answer is (no times: they are counted; by hand: tests/speed.py): within one_answer (yard.py) the
configuration is looked at once and each query asked once, until something is written; each build of a study's plan is
looked at once; and what comes out is the same as without."""

import json
import sqlite3
import threading
import unittest
from unittest import mock

from tests.unit.test_states import T, Case

from shipyard.config import Config
from shipyard.studies import exprs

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
    out = []
    self.y.db.set_trace_callback(out.append)
    try:
      f()
    finally:
      self.y.db.set_trace_callback(None)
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


if __name__ == "__main__":
  unittest.main()
