"""What each run of a study is now (runs/states.py: its point, current or why not, its place, the warm-up, what is
missing of it), the runs Run, Run again and Try would submit (runs/plan.py new_runs), what they submit (a batch each, the
runs there stay), the results of them, and a database of before opened (runs/migrate.py open_pool)."""

import contextlib
import json
import re
import sqlite3
import unittest
from unittest import mock

from tests.support import Sandbox
from tests.unit.test_migrate import BEFORE, NEWER

from shipyard.names import sh_path
from shipyard.runs import migrate
from shipyard.yard import Yard

STUDY = 'name = "{0}"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n{1}\n\n[axes]\n{2}\n{3}\n'
ONE_RUN = ("#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\n# shipyard: for n\n{launcher} {prefix}/bin/demo --n {n}\n# shipyard: end\n")
T = "local%default"


class Case(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    cls.stack = contextlib.ExitStack()
    cls.stack.enter_context(cls.sb.patched_env())
    cls.y = cls.sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.stack.close()
    cls.sb.close()

  def study(self, head="", axes="n = [1, 2]", tail="", name=None, **kw):
    """The study of this test (written again: changed); returns its name."""
    self.name = name or self.id().rpartition(".")[2]
    self.sb.add_study(self.name, STUDY.format(self.name, head, axes, tail), **kw)
    return self.name

  def run_(self, slug="n=1", state="completed", queued=1, **cols):
    return self.sb.add_run(self.y, self.name, slug, state, queued=queued, **cols)

  def batch(self, kind="run", counts=1):
    return self.y.x("INSERT INTO batches (study, kind, created, counts) VALUES (?, ?, 1, ?)", (self.name, kind, counts))[0]

  def states(self):
    return self.y.run_states(self.y.study(self.name))

  def places(self, *ids, slug=None):
    """(rep, warm) of each run (of its point slug)."""
    st = self.states()
    at = lambda e: e if slug is None else e["points"][slug]  # noqa: E731
    return [(at(st[i])["rep"], at(st[i])["warm"]) for i in ids]

  def local(self, rid, **files):
    """The run's directory copied back, with the files."""
    s = self.y.study(self.name)
    d = self.y.local_run_dir(s, self.y.one("SELECT * FROM runs WHERE id=?", (rid,)))
    d.mkdir(parents=True, exist_ok=True)
    for k, v in files.items():
      (d / k).write_text(v)
    return d

  def new(self, mode="fill", **kw):
    """The runs that would go in: [(point, its points, warm, rep)]."""
    s = self.y.study(self.name)
    runs, rows = self.y.runs_of(s)[0], self.y.q("SELECT * FROM runs WHERE study=?", (s.name,))
    return [(r["point"]["slug"], [x["slug"] for x in r["point"].get("subs") or []], r["warm"], r["rep"])
            for r in self.y.new_runs(s, runs, rows, self.y.run_states(s, rows, runs), mode, **kw)]


class StatesTest(Case):
  def test_places(self):
    """As they were submitted, each point its own; a failed one has none; one that waits has."""
    self.study("repeats = 5")
    late, a, bad, wait, other = self.run_(queued=9), self.run_(queued=2), self.run_(state="failed", queued=3), \
      self.run_(state="waiting", queued=10, run_env=None), self.run_("n=2", queued=1)
    self.assertEqual(self.places(a, late, wait, bad, other), [(1, False), (2, False), (3, False), (None, False), (1, False)])
    e = self.states()
    self.assertEqual([e[x]["current"] for x in (a, bad, wait)], ["yes", "yes", None])
    self.assertEqual([e[x]["points"]["n=1"]["use"] for x in (a, bad, wait)], [True, True, False])  # (a failed one: a row of the results)

  def test_places_follow_what_counts(self):
    self.study("repeats = 5")
    a, b, c = (self.run_(queued=k) for k in (1, 2, 3))
    self.y.dont_count(self.name, [[a, None]])
    self.assertEqual(self.places(a, b, c), [(None, False), (1, False), (2, False)])
    self.assertEqual(self.y.dont_count(self.name, [[a, None]]), 0)  # (it is so already)
    self.y.dont_count(self.name, [[a, "n=1"]], off=False)
    self.assertEqual(self.places(a, b, c), [(1, False), (2, False), (3, False)])
    with self.assertRaisesRegex(ValueError, "no run 99999"):
      self.y.dont_count(self.name, [[99999, None]])
    with self.assertRaisesRegex(ValueError, "no point n=7"):
      self.y.dont_count(self.name, [[a, "n=7"]])

  def test_files_not_moved(self):
    """Files of a run of before not in its place yet, or a further copy of them that is not the same: where they are."""
    self.study(tail='[[output]]\npath = "a.json"')
    a, b, c, d = (self.run_(queued=k) for k in range(4))
    self.local(c, **{"a.json": "{}", "stdout": ""})
    root = self.y.study(self.name).path.parent
    for i, done, there in ((a, 0, True), (b, 2, True), (c, 2, True), (d, 0, False)):
      self.y.x("INSERT INTO moves (run, old_run, old_study, old_rep, src, dest, done) VALUES (?, ?, ?, 1, ?, '', ?)", (i, i, self.name, f"real/r{i}", done))
      if there:
        (root / f"real/r{i}").mkdir(parents=True)
    e = self.states()
    self.assertEqual([e[i]["stay"] for i in (a, b, c, d)], [[str(root / f"real/r{a}")], [str(root / f"real/r{b}")], [], []])  # (c: it has them all)
    at = {r["run"]["id"]: r["run"].get("stay") for r in self.y.study_plan(self.name)["runs"] if r["run"]}
    self.assertEqual((at[a], at[c]), ([str(root / f"real/r{a}")], None))

  def test_a_batch_that_does_not_count(self):
    self.study("repeats = 5")
    a, b = self.run_(batch=self.batch("try", 0)), self.run_(queued=2, batch=self.batch("try"))
    self.assertEqual(self.places(a, b), [(None, False), (1, False)])
    self.assertEqual([self.states()[x]["aside"] for x in (a, b)], ["of a Try that is not to count", None])

  def test_a_run_that_counts_by_itself(self):
    """Its own Don't count first, then its own Count, then its Try's; of each point."""
    self.study('repeats = 3\none_run = ["n"]', script=ONE_RUN)
    [run] = self.y.runs_of(self.y.study(self.name))[0][:1]
    a = self.run_(run["point"]["slug"], batch=self.batch("try", 0))
    of = lambda: {k: (x["counts"], x["aside"], x["use"]) for k, x in self.states()[a]["points"].items()}  # noqa: E731
    no = "of a Try that is not to count"
    self.assertEqual((of(), self.states()[a]["aside"]), ({"n=1": (False, no, False), "n=2": (False, no, False)}, no))
    self.y.x("UPDATE runs SET do_count=? WHERE id=?", ('["n=1"]', a))
    self.assertEqual((of(), self.states()[a]["aside"]), ({"n=1": (True, None, True), "n=2": (False, no, False)}, None))  # (not the same: none said of the run)
    self.y.x("UPDATE runs SET dont_count=? WHERE id=?", ('["n=1"]', a))
    self.assertEqual(of()["n=1"], (False, None, False))  # (its own Don't count wins)
    self.y.x("UPDATE runs SET do_count=1, dont_count=NULL WHERE id=?", (a,))
    self.assertEqual((of(), self.states()[a]["aside"]), ({"n=1": (True, None, True), "n=2": (True, None, True)}, None))
    self.assertEqual(self.places(a, slug="n=2"), [(1, False)])

  def test_warm_up(self):
    """The first ones that count, so many as the study has now; an extra one asked for beside them, whichever they are."""
    self.study("repeats = 3\nwarmup = 1")
    a, x, b, c = self.run_(warm=1), self.run_(queued=2, warm=2), self.run_(queued=3), self.run_(queued=4)
    self.assertEqual(self.places(a, x, b, c), [(1, True), (2, True), (3, False), (4, False)])
    self.y.dont_count(self.name, [[a, None]])
    self.assertEqual(self.places(a, x, b, c), [(None, True), (1, True), (2, True), (3, False)])
    self.study("repeats = 3\nwarmup = 0")
    self.assertEqual(self.places(x, b, c), [(1, True), (2, False), (3, False)])

  def test_outdated(self):
    self.study("repeats = 2")
    a = self.run_()
    self.study("repeats = 2", script="#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\necho more\n{launcher} {prefix}/bin/demo --n {n}\n")
    b = self.run_(queued=2)
    e = self.states()
    self.assertEqual((e[a]["current"], e[a]["why"], e[a]["rep"], e[a]["counts"]), ("outdated", ["the job script or its files changed"], None, False))
    self.assertEqual((e[b]["current"], e[b]["rep"]), ("yes", 1))

  def test_left_out(self):
    """The data points Current leaves out, each once (a run of 3 points: 3), by its newest completed run; one that also has a
    run in the results is not, whatever its newer ones are."""
    self.study('repeats = 1\none_run = ["n"]', axes="n = [1, 2, 3]", script=ONE_RUN)
    [run] = self.y.runs_of(self.y.study(self.name))[0][:1]
    slug, more = run["point"]["slug"], ONE_RUN.replace("{env}\n", "{env}\necho more\n")
    left = lambda: self.y.left_out(self.y.q("SELECT * FROM runs WHERE study=?", (self.name,)), self.states())  # noqa: E731
    a = self.run_(slug, queued=5)
    self.run_(slug, state="failed", queued=6)  # (no data: not counted)
    self.assertEqual(left(), {"outdated": 0, "off": 0, "gone": 0})
    self.study('repeats = 1\none_run = ["n"]', axes="n = [1, 2, 3]", script=more)
    self.assertEqual(left(), {"outdated": 3, "off": 0, "gone": 0})
    b = self.run_(slug, queued=2)  # (before a, as it would run now)
    self.y.dont_count(self.name, [[b, "n=2"], [b, "n=3"]])
    self.assertEqual(left(), {"outdated": 2, "off": 0, "gone": 0})
    self.assertEqual(self.y.study_plan(self.name)["left"], {"outdated": 2, "off": 0, "gone": 0})
    c = self.run_(slug, queued=9)
    self.y.dont_count(self.name, [[c, "n=2"]])
    self.assertEqual(left(), {"outdated": 0, "off": 1, "gone": 0})
    self.study('repeats = 1\none_run = ["n"]', axes="n = [1, 2]", script=more)
    self.assertEqual(left(), {"outdated": 0, "off": 1, "gone": 1})  # (n=3: of its newest run, not in the study)

  def test_a_value_added_since(self):
    """Of the study's point with the value it is taken to have had; else of none, and why."""
    self.study()
    a, b = self.run_(), self.run_(queued=2)
    self.study(axes="n = [1, 2]\nm = [3, 4]")
    self.y.x("UPDATE runs SET assumed=? WHERE id=?", ('{"m": 3}', a))
    e = self.states()
    self.assertEqual((e[a]["run"]["point"]["slug"], e[a]["gone"], e[a]["rep"]), ("n=1_m=3", None, 1))
    self.assertIsNone(e[b]["run"])
    self.assertEqual((e[b]["current"], e[b]["gone"]), ("not in the study", "the study now varies m too"))
    self.study(axes="n = [2]")
    self.assertIn("n = 1 is no longer one of its values", self.states()[b]["gone"])

  def test_points_of_one_run(self):
    """Each of its points counts by itself; one the study no longer has does not, the others do."""
    self.study('repeats = 3\none_run = ["n"]', script=ONE_RUN)
    [run] = self.y.runs_of(self.y.study(self.name))[0][:1]
    slug = run["point"]["slug"]
    a, b = self.run_(slug), self.run_(slug, queued=2)
    self.y.dont_count(self.name, [[a, "n=1"]])
    self.assertEqual(json.loads(self.y.one("SELECT dont_count FROM runs WHERE id=?", (a,))["dont_count"]), ["n=1"])
    self.assertEqual((self.places(a, b, slug="n=1"), self.places(a, b, slug="n=2")), ([(None, False), (1, False)], [(1, False), (2, False)]))
    self.assertEqual(self.new(), [(slug, ["n=1", "n=2"], 0, 3), (slug, ["n=1"], 0, 3)])  # (n=1: one more short)
    self.y.dont_count(self.name, [[a, "n=2"]])
    self.assertEqual(str(self.y.one("SELECT dont_count FROM runs WHERE id=?", (a,))["dont_count"]), "1")  # (all of them)

  def test_the_plan_of_a_run_of_some_points(self):
    """A run of one of a run's two points: the plan says of both how many count (as of the runs to come), and the Try it is of."""
    self.study('repeats = 2\none_run = ["n"]', script=ONE_RUN)
    [run] = self.y.runs_of(self.y.study(self.name))[0][:1]
    b = self.batch("try")
    a = self.run_(run["point"]["slug"], state="waiting", run_env=None, batch=b)
    self.y.x("UPDATE runs SET points=? WHERE id=?", (json.dumps([{"slug": "n=1", "values": {"n": 1}}]), a))
    p = self.y.study_plan(self.name)
    self.assertEqual([(r["run"] and r["run"]["id"], r["have"]) for r in p["runs"]], [(a, {"n=1": 1, "n=2": 0}), (None, {"n=1": 1, "n=2": 0}), (None, {"n=1": 1, "n=2": 0})])
    self.assertEqual([(x["id"], x["kind"], x["counts"]) for x in p["batches"]], [(b, "try", True)])

  def test_what_one_waits_for(self):
    """A run waiting for its build: the one under way; done, it goes in next; failed, it says so (the run fails next), not
    that the one built before it is done."""
    self.study()
    self.run_(state="waiting", run_env=None)
    build = lambda state: self.y.x("INSERT INTO builds (code, machine, variant, state, finished, install_sh) VALUES ('demo', ?, 'default', ?, 1, 'x')", (T, state))[0]
    waits = lambda: [(w["id"], w["state"]) for r in self.y.study_plan(self.name)["runs"] if r["run"] for w in r["run"]["waits"]]
    try:
      self.assertEqual(waits(), [(None, "none")])
      done = build("done")
      self.assertEqual(waits(), [(done, "done")])
      new = build("queued")
      self.assertEqual(waits(), [(new, "queued")])
      self.y.x("UPDATE builds SET state='failed' WHERE id=?", (new,))
      self.assertEqual(waits(), [(new, "failed")])
      self.assertEqual([w[1] for _ in [build("done")] for w in waits()], ["done"])
    finally:
      self.y.x("DELETE FROM builds")

  def test_a_point_by_its_name_now(self):
    """A run with the name its point had before a value was added: the plan gives the study's, by which Cancel finds it."""
    self.study()
    a = self.run_(state="waiting", run_env=None)
    self.study(axes="n = [1, 2]\nm = [3, 4]")
    self.y.x("UPDATE runs SET assumed=? WHERE id=?", ('{"m": 3}', a))
    [r] = [r for r in self.y.study_plan(self.name)["runs"] if r["run"]]
    self.assertEqual((r["slug"], r["point"]), ("n=1", "n=1_m=3"))
    self.assertEqual(self.y.cancel_study(self.name, ["n=1_m=4"]), 0)
    self.assertEqual(self.y.cancel_study(self.name, ["n=1_m=3"]), 1)

  def test_before_its_values_were_put_in_one_run(self):
    """A run of one value is of the run of several the study makes now, outdated; it is not lost to the plan."""
    self.study()
    a = self.run_()
    self.study('one_run = ["n"]', script=ONE_RUN)
    e = self.states()[a]
    self.assertEqual((e["counts"], e["current"], [json.loads(x["key"]) for x in e["points"].values()]), (False, "outdated", [{"n": 1}]))
    self.assertNotIn("varies", " ".join(e["why"]))  # (its own value is known)
    self.assertEqual(len([r for r in self.y.study_plan(self.name)["runs"] if r["run"] and r["run"]["id"] == a]
                         + [r for r in self.y.study_plan(self.name)["gone"] if r["run"]["id"] == a]), 1)

  def test_of_values_no_longer_put_in_one_run(self):
    """A run of several values the study varies no more (the point of what is left is the same): outdated, none of its
    points the study's; the plan, the results and Run again work."""
    self.study('one_run = ["n"]', script=ONE_RUN)
    a = self.run_(self.y.runs_of(self.y.study(self.name))[0][0]["point"]["slug"])
    self.study(axes="", script=ONE_RUN.replace("# shipyard: for n\n", "").replace("# shipyard: end\n", "").replace("{n}", "1"))
    e = self.states()[a]
    self.assertEqual((e["current"], e["counts"], sorted(e["points"]), e["subs_gone"]), ("outdated", False, ["n=1", "n=2"], ["n=1", "n=2"]))
    self.assertEqual([r["run"] and r["run"]["id"] for r in self.y.study_plan(self.name)["runs"]], [a, None])
    self.y.write_results(self.y.study(self.name), again=True)
    self.assertEqual(len(self.y.process_preview(self.name, {}, outdated=True)["runs"]), 2)
    self.assertEqual(self.new(ids={a}), [("point", [], 0, 1)])

  def test_files_missing(self):
    """A completed run without a file the study copies back: said so, with why; it counts."""
    self.study()
    a, b, c = self.run_(), self.run_(queued=2, asked='["old.txt"]'), self.run_(queued=3, asked='["out.txt"]')
    self.local(a, stdout="x")
    self.local(b, stdout="x")
    self.local(c, stdout="x")
    self.study(tail='[[output]]\nname = "o"\npath = "out.txt"')
    e = self.states()
    self.assertEqual([e[x]["current"] for x in (a, b, c)], ["files missing"] * 3)
    self.assertEqual([e[x]["missing"] for x in (a, b, c)], [[{"what": "o", "why": w}] for w in ("not known", "not asked for then", "not written")])
    self.assertEqual(self.places(a, b, c), [(1, False), (2, False), (3, False)])
    self.local(a, **{"out.txt": "1"})
    self.assertEqual(self.states()[a]["current"], "yes")

  def test_the_whole_size_by_both_names(self):
    """{global_size} of a scaling is {size} too: a run of before has size only, and is current, its output file with
    {global_size} in its path found; a run submitted now has no global_size either (a shipyard of before reads it alike)."""
    self.study(axes="", tail='[scaling]\nkind = "strong"\nover = "nodes"\ncounts = [1, 2]\nsize = [12]\n\n[[output]]\nname = "o"\npath = "out_{global_size}.txt"',
               script="#!/bin/bash\n#SBATCH --nodes={nodes}\n#SBATCH --time=00:05:00\n{env}\n{launcher} {prefix}/bin/demo --size {size} --local {local_size}\n")
    before = {"nodes": 1, "nodes_grid": "1", "size": 12, "local_size": 12}
    a = self.run_(slug="nodes=1_size=12", point=json.dumps(before))
    self.local(a, **{"stdout": "x", "out_12.txt": "1"})
    e = self.states()[a]
    self.assertEqual((e["current"], e["missing"], e["point"]["values"]["global_size"]), ("yes", [], 12))
    self.assertEqual(json.loads(self.y.one("SELECT point FROM runs WHERE id=?", (a,))["point"]), before)
    try:
      self.y.submit_study(self.name, only=["nodes=2_size=12"])
    finally:
      self.y.x("DELETE FROM builds")  # (the one it queued: not the others')
    row = self.y.one("SELECT point FROM runs WHERE study=? AND slug=?", (self.name, "nodes=2_size=12"))
    self.assertEqual(json.loads(row["point"]), {"nodes": 2, "nodes_grid": "2", "size": 12, "local_size": 6})


class NewRunsTest(Case):
  def test_fill(self):
    """Up to the repeats of runs that count; outdated ones and those not to count are made up for."""
    self.study("repeats = 3\nwarmup = 1")
    self.assertEqual(self.new(only=["n=1"]), [("n=1", [], 1, 1), ("n=1", [], 0, 2), ("n=1", [], 0, 3)])
    a = self.run_(warm=1)
    self.run_(queued=2)
    self.assertEqual(self.new(only=["n=1"]), [("n=1", [], 0, 3)])
    self.y.dont_count(self.name, [[a, None]])
    self.assertEqual(self.new(only=["n=1"]), [("n=1", [], 0, 2), ("n=1", [], 0, 3)])  # (the second is the warm-up now)
    self.assertEqual(len(self.new(on=["elsewhere"])), 0)

  def test_again(self):
    """N more after W extra warm-up runs (default: none); one the point lacks is among them."""
    self.study("repeats = 2\nwarmup = 1")
    self.assertEqual([x[2] for x in self.new("again", only=["n=1"])], [1, 0])
    self.run_(warm=1)
    self.run_(queued=2)
    self.assertEqual(self.new("again", only=["n=1"]), [("n=1", [], 0, 3)])
    self.assertEqual(self.new("again", only=["n=1"], batch={"runs": 2, "warmup": 1}), [("n=1", [], 2, 3), ("n=1", [], 0, 4), ("n=1", [], 0, 5)])
    self.assertEqual([x[2] for x in self.new("again", only=["n=2"], batch={"runs": 2, "warmup": 1})], [1, 0, 0])

  def test_try_and_one_again(self):
    self.study('repeats = 2\none_run = ["n"]', axes="n = [1, 2]\nm = [5, 6]", script=ONE_RUN.replace("--n {n}", "--n {n} # {m}"))
    self.assertEqual([x[:3] for x in self.new("try", only=["m=5"])], [("m=5", ["n=1_m=5", "n=2_m=5"], 0)])
    self.assertEqual([x[1] for x in self.new("try", only=["m=5"], values={"n": [2]})], [["n=2_m=5"]])
    a = self.run_("m=6")
    self.assertEqual([x[:3] for x in self.new(ids={a})], [("m=6", ["n=1_m=6", "n=2_m=6"], 0)])

  def test_try_of_paired_values(self):
    """Paired values tried as rows: of own runs the points of those; in one run a run has those (not a value of
    one row with one of another)."""
    z = '[zip]\nkind = ["strong", "weak", "weak"]\nw = [0, 1, 2]'
    self.study(axes="n = [1]", tail=z)
    self.assertEqual([x[0] for x in self.new("try", values={("kind", "w"): [("weak", 2), ("strong", 0)]})], ["n=1_kind=strong_w=0", "n=1_kind=weak_w=2"])
    self.assertEqual([x[0] for x in self.new("try", values={"kind": ["weak"]})], ["n=1_kind=weak_w=1", "n=1_kind=weak_w=2"])  # (a page of before)
    self.study('one_run = ["kind"]', axes="n = [1]", tail=z, script=ONE_RUN.replace("for n", "for kind").replace("--n {n}", "--n {n} {kind} {w}"))
    self.assertEqual([x[:2] for x in self.new("try", values={("kind", "w"): [("weak", 1), ("strong", 0)]})], [("n=1", ["n=1_kind=strong_w=0", "n=1_kind=weak_w=1"])])
    self.assertEqual([x[:2] for x in self.new("try", values={"kind": ["weak"], "w": [0, 1]})], [("n=1", ["n=1_kind=weak_w=1"])])


class SubmitTest(Case):
  def test_each_submission_a_batch(self):
    """Try, Run and a run again each make a batch of new runs; those there stay as they are."""
    self.study("repeats = 2")
    got = [self.y.submit_study(self.name, "try", only=["n=1"], on=[T]), self.y.submit_study(self.name, only=["n=1"])]
    self.assertEqual([(x["runs"], x["skipped"]) for x in got], [(1, 0), (1, 0)])  # (the Try's run counts: one more)
    rows = self.y.q("SELECT * FROM runs WHERE study=? ORDER BY id", (self.name,))
    self.assertEqual([(r["batch"], r["rep"], r["state"], r["attempt"]) for r in rows], [(got[0]["batch"], 1, "waiting", 1), (got[1]["batch"], 2, "waiting", 1)])
    self.assertEqual([b["kind"] for b in self.y.q("SELECT kind FROM batches WHERE study=? ORDER BY id", (self.name,))], ["try", "run"])
    self.assertEqual(self.y.submit_study(self.name, only=["n=1"]), {"runs": 0, "batch": None, "skipped": 0, "never": 0, "builds": [], "problems": []})
    self.y.x("UPDATE runs SET state='failed', error='e' WHERE id=?", (rows[0]["id"],))
    r = self.y.submit_study(self.name, runs_=[rows[0]["id"]])
    self.assertEqual(r["runs"], 1)
    now = self.y.q("SELECT * FROM runs WHERE study=? ORDER BY id", (self.name,))
    self.assertEqual((len(now), now[0]["state"], now[0]["error"], now[2]["state"], now[2]["batch"]), (3, "failed", "e", "waiting", r["batch"]))
    self.assertEqual(self.y.one("SELECT kind FROM batches WHERE id=?", (r["batch"],))["kind"], "try")  # (as the one it is again)
    with self.assertRaisesRegex(ValueError, "no run 99999"):
      self.y.submit_study(self.name, runs_=[99999])


class ResultsTest(Case):
  TAIL = '[[output]]\nname = "log"\npath = "log.txt"\n\n[[extract]]\nname = "t"\nregex = "t (\\\\d+)"'

  def csv(self):
    import csv
    s = self.y.study(self.name)
    with open(s.results, newline="") as f:
      return list(csv.DictReader(f))

  def test_the_place_as_repeat_the_id_in_the_path(self):
    self.study('repeats = 5\nkeep = ["log"]', tail=self.TAIL)
    a, b = self.run_(), self.run_(queued=2)
    for rid, t in ((a, 1), (b, 2)):
      self.local(rid, **{"stdout": f"t {t}\n", "log.txt": f"log {t}\n"})
    s = self.y.study(self.name)
    self.y.write_results(s, again=True)
    files = s.results_dir / "files" / "local@default" / "n=1"
    self.assertEqual([(r["repeat"], r["t"], r["log"]) for r in self.csv()], [(str(k), f"{k}.0", f"files/local@default/n=1/{i}/log.txt") for k, i in ((1, a), (2, b))])
    self.y.dont_count(self.name, [[a, None]])  # (at once: b's values under r1, its file where it was)
    self.assertEqual([(r["repeat"], r["t"], r["log"]) for r in self.csv()], [("1", "2.0", f"files/local@default/n=1/{b}/log.txt")])
    self.assertEqual([p.name for p in files.iterdir()], [str(b)])

  def test_the_only_copy_stays(self):
    """The files kept in the results folder of a run whose directory here is gone: the only ones, so they stay, by its id,
    also when it no longer counts; none taken for those of a trial's run of the same repeat."""
    self.study('repeats = 5\nkeep = ["log"]', tail=self.TAIL)
    a, t = self.run_(), self.run_(queued=2)
    for rid, old in ((a, self.name), (t, self.name + "#trial")):
      self.y.x("INSERT INTO moves (run, old_run, old_study, old_rep, done) VALUES (?, ?, ?, 1, 1)", (rid, rid, old))
    s = self.y.study(self.name)
    old = s.results_dir / "files" / "local@default" / "n=1" / "r1"
    old.mkdir(parents=True)
    (old / "log.txt").write_text("the only one\n")
    self.y.dont_count(self.name, [[a, None]])
    self.y.write_results(s)
    self.assertEqual({str(p.relative_to(old.parent)): p.read_text() for p in old.parent.rglob("*") if p.is_file()}, {f"{a}/log.txt": "the only one\n"})


class ProfiledTest(Case):
  """A profiler set profiles every run; runs of before in repeats 2, 3, … ran without it (runs = "first", the default then):
  current as they are, its reports not missing; the results' profiled as each ran."""
  JOB = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\n{launcher} {profile} {prefix}/bin/demo --n {n}\n"
  PROF = '[profile]\ntool = "nsys"\nsetup = "module load nsight"'

  def before(self, rid, rep):
    """The run as a shipyard of before submitted it as this repeat: the profiler in repeat 1 only, not recorded."""
    from shipyard.runs.helpers import run_fp
    s, m = self.y.study(self.name), self.y.machine(T)
    r, root = next(x for x in self.y.runs_of(s)[0] if x["point"]["slug"] == "n=1"), self.y.root(m, resolve=False) or m.root_expr
    rr = self.y.resolve_run(s, {"id": "new", "target": T, "instance": r["instance"], "rep": rep, "res": {}, "point": r["point"], "profiled": rep == 1}, root, None)
    self.assertEqual(rr["profiled"], rep == 1)
    self.y.x("UPDATE runs SET rep=?, run_env=? WHERE id=?", (rep, json.dumps({"fp": run_fp(rr, root)}), rid))

  def test_runs_of_before_stay_current(self):
    self.study("repeats = 3", tail=self.PROF, script=self.JOB)
    a, b, c = self.run_(), self.run_(queued=2), self.run_(queued=3)
    for rid, rep in ((a, 1), (b, 2), (c, 3)):
      self.before(rid, rep)
    e = self.states()
    self.assertEqual([(e[x]["current"], e[x]["why"], [m["what"] for m in e[x]["missing"]]) for x in (a, b, c)],
                     [("files missing", [], ["*.nsys-rep or *.qdrep"]), ("yes", [], []), ("yes", [], [])])  # (the reports: of repeat 1 only)
    self.study("repeats = 3", tail=self.PROF, script=self.JOB.replace("--n {n}", "--n {n} -v"))  # (changed since: outdated)
    e = self.states()
    self.assertEqual([e[x]["current"] for x in (a, b, c)], ["outdated"] * 3)

  def test_a_profiler_set_outdates(self):
    self.study("repeats = 2", script=self.JOB)
    a = self.run_()
    self.assertEqual(self.states()[a]["current"], "yes")
    self.study("repeats = 2", tail=self.PROF, script=self.JOB)
    e = self.states()[a]
    self.assertEqual((e["current"], e["why"]), ("outdated", ["the job script or its files changed", "the run environment changed"]))

  def test_profiled_as_it_ran(self):
    """The record; one of before: its job script as kept, else repeat 1; none without a profiler."""
    from shipyard.runs.helpers import ran_profiled
    self.study("repeats = 2", tail=self.PROF, script=self.JOB)
    s, put = self.y.study(self.name), self.y.blob_put
    row = lambda rep, **e: {"target": T, "rep": rep, "run_env": json.dumps(e) if e else None}  # noqa: E731
    kept = lambda text: {"fp": "x", "fp_src": {"files": {"job.sh": put(text)}}}  # noqa: E731
    got = [ran_profiled(s, row(1, profiled=False), self.y.blob_get), ran_profiled(s, row(2, profiled=True)),
           ran_profiled(s, row(2, **kept("srun nsys profile -o p.%p /p/bin/demo\n")), self.y.blob_get),
           ran_profiled(s, row(1, **kept("srun /p/bin/demo  # nsys-free\n")), self.y.blob_get),
           ran_profiled(s, row(2, **kept("srun rocprof-sys-sample -o r -- /p/bin/demo\n")), self.y.blob_get),  # (another tool, tried then)
           ran_profiled(s, row(1)), ran_profiled(s, row(2)), ran_profiled(s, row(2, fp="x"))]
    self.assertEqual(got, [False, True, True, False, True, True, False, False])
    self.study("repeats = 2", script=self.JOB)
    self.assertFalse(ran_profiled(self.y.study(self.name), row(1)))

  def test_the_results_column(self):
    """profiled: of each run as it ran (one without beside one with); there while one shown had one."""
    self.study("repeats = 2", tail=self.PROF, script=self.JOB)
    a, b = self.run_(), self.run_(queued=2)
    for rid in (a, b):
      env = json.loads(self.y.one("SELECT run_env FROM runs WHERE id=?", (rid,))["run_env"])
      self.y.x("UPDATE runs SET run_env=? WHERE id=?", (json.dumps(dict(env, profiled=rid == b)), rid))
      self.local(rid, stdout="ran\n")
    s = self.y.study(self.name)
    self.y.write_results(s, again=True)
    import csv
    with open(s.results, newline="") as f:
      self.assertEqual([(r["repeat"], r["profiled"]) for r in csv.DictReader(f)], [("1", "no"), ("2", "yes")])


class OpeningTest(unittest.TestCase):
  """A Yard (the server, the CLI) opens a database: one pool of runs per study first."""

  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)
    self.stack = contextlib.ExitStack()
    self.stack.enter_context(self.sb.patched_env())
    self.addCleanup(self.stack.close)
    self.path = self.sb.state / "shipyard.sqlite"

  def before(self, *studies):
    """A database of before, with a run of each study and its file."""
    db = sqlite3.connect(self.path, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(BEFORE)
    for c, d in NEWER:
      db.execute(f"ALTER TABLE runs ADD COLUMN {c} {d}")
    for i, key in enumerate(studies, 1):
      db.execute("INSERT INTO runs (id, study, target, pkey, rep, slug, point, variant, state, queued, run_env) VALUES (?, ?, ?, '{\"n\": 1}', 1, 'n=1', '{\"n\": 1}', 'default', "
                 "'completed', ?, '{}')", (i, key, T, i))
      name, _, trial = key.partition("#")
      top = f"trial/kept/{trial[5:]}/runs" if trial.startswith("kept:") else "trial/runs" if trial else "runs"
      d = self.sb.studies / name / top / "local@default" / "n=1" / "r1"
      d.mkdir(parents=True)
      (d / "stdout").write_text(f"{key}\n")
    return db

  def yard(self):
    y = Yard(self.sb.state, self.sb.config)
    self.addCleanup(y.db.close)
    return y

  def test_a_new_database(self):
    y = self.yard()
    self.assertEqual(y.db.execute("PRAGMA user_version").fetchone()[0], 1)
    self.assertFalse(list(self.sb.state.glob("*.before-one-pool*")))

  def test_one_of_before(self):
    self.before("demo", "demo#trial").close()
    y = self.yard()
    self.assertEqual([(r["id"], r["study"], y.one("SELECT counts FROM batches WHERE id=?", (r["batch"],))["counts"]) for r in y.q("SELECT * FROM runs ORDER BY id")],
                     [(1, "demo", 1), (2, "demo", 0)])
    s = y.study("demo")
    self.assertEqual([(y.local_run_dir(s, r) / "stdout").read_text() for r in y.q("SELECT * FROM runs ORDER BY id")], ["demo\n", "demo#trial\n"])
    self.assertEqual(y.setting("results:demo") is None, False)
    y.study_plan("demo")  # (its results: written anew, once)
    self.assertIsNone(y.setting("results:demo"))
    self.assertTrue(s.results.is_file())

  def test_results_cut_short(self):
    """Killed while they are written anew, or no room for them: not taken for written; again when shipyard starts again."""
    self.before("demo").close()
    y = self.yard()
    with mock.patch.object(y, "write_results", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
      y.results_anew()
    self.assertIsNotNone(y.setting("results:demo"))
    y = self.yard()
    with mock.patch.object(y, "write_results", side_effect=OSError("No space left on device")) as write, self.assertLogs("shipyard", "WARNING"):
      y.results_anew()
      y.results_anew("demo")  # (not at every look)
    self.assertEqual(write.call_count, 1)
    y = self.yard()
    y.results_anew()
    self.assertIsNone(y.setting("results:demo"))
    self.assertTrue(y.study("demo").results.is_file())

  def test_files_that_cannot_move(self):
    """They stay where they were, the run as it was, and Fetch (it would put others in their place) says so; then they move."""
    self.before("demo").close()
    d = self.sb.studies / "demo/runs/local@default/n=1"
    with mock.patch.object(migrate, "put", side_effect=PermissionError(13, "Permission denied")), self.assertLogs("shipyard", "WARNING"):
      y = self.yard()
      y.study("demo")  # (tried once more as it is listed)
    self.assertEqual(y.pool_left, {"demo"})
    with self.assertRaisesRegex(ValueError, "start shipyard again"):
      y.fetch_runs("demo", [1])
    self.assertTrue((d / "r1/stdout").is_file())
    y = self.yard()
    self.assertEqual((y.pool_left, (d / "1/stdout").read_text(), y.fetch_runs("demo", [1], wait=True)["runs"]), (set(), "demo\n", []))

  def test_no_room_for_the_copy(self):
    """Said, no traceback; nothing changed."""
    self.before("demo").close()
    (self.sb.state / "shipyard.sqlite.before-one-pool.part").mkdir()  # (it cannot be written)
    r = self.sb.cli("status", check=False)
    self.assertEqual((r.returncode, r.stdout), (1, ""))
    self.assertRegex(r.stderr, r"^shipyard: .*before-one-pool\.part")
    self.assertNotIn("Traceback", r.stderr)
    self.assertTrue((self.sb.studies / "demo/runs/local@default/n=1/r1/stdout").is_file())

  def test_where_its_files_are_now(self):
    """A path of before (a note has it): of a run, a file in it, all below one; a trial kept since was at the trial's place."""
    self.before("demo", "demo#trial", "demo#kept:4", "other").close()
    y, d = self.yard(), self.sb.studies / "demo"
    self.sb.add_study("other")
    to = lambda p: [(x["run"], x["path"].removeprefix(f"{d}/runs/local@default/n=1/"), x["there"], x["before"]) for x in y.moved_to(d / p)]  # noqa: E731
    at = "runs/local@default/n=1/r1"
    self.assertEqual(to(at), [(1, "1", True, False)])
    self.assertEqual(to(f"trial/{at}/stdout"), [(2, "2/stdout", True, False), (3, "3/stdout", True, True)])
    self.assertEqual(to(f"trial/kept/4/{at}/nope"), [(3, "3/nope", False, False)])
    self.assertEqual(to(f"results/files/{at.removeprefix('runs/')}/stdout"), [(1, "1/stdout", True, False)])  # (kept in the results: the run's own)
    self.assertEqual([x[0] for x in to("trial/kept")], [3])
    self.assertEqual([x[0] for x in to(".")], [3, 2, 1])
    self.assertEqual((to("runs/local@default/n=1/1"), to("trial/runs/local@default/n=1/r11"), to("study.toml")), ([], [], []))
    with self.assertRaisesRegex(ValueError, "not in the directory of a study"):
      y.moved_to("/nowhere/trial/runs")
    out = self.sb.cli("study", "moved", str(d / "trial" / at)).stdout.splitlines()
    self.assertRegex(out[0], rf"^{re.escape(sh_path(str(d)))}/runs/local\\@default/n\\=1/2  \(run #2, 1 Jan ")  # (as Tab in a shell types it)
    self.assertTrue(out[1].startswith("There before it") and "n\\=1/3  (run #3, " in out[2], out)
    self.assertEqual(self.sb.cli("study", "moved", sh_path(str(d / "trial" / at))).stdout.splitlines(), out)  # (pasted inside quotes: its backslashes left)
    y.x("DELETE FROM runs WHERE id=2")
    self.assertIn("(run #2, deleted since)", self.sb.cli("study", "moved", str(d / "trial" / at)).stdout)
    r = self.sb.cli("study", "moved", str(d / "runs/nope"), check=False)
    self.assertEqual((r.returncode, r.stdout), (1, f"{sh_path(str(d))}/runs/nope: no run had its files there\n"))

  def test_a_study_listed_later(self):
    """Its rows at once, its files once it is listed."""
    self.before("demo", "late").close()
    y = self.yard()
    d = self.sb.studies / "late/runs/local@default/n=1"
    self.assertEqual(y.pool_left, {"late"})
    self.assertTrue((d / "r1/stdout").is_file())
    self.sb.add_study("late")
    y.study("late")
    self.assertEqual(((d / "2/stdout").read_text(), (d / "r1").exists(), y.pool_left), ("late\n", False, set()))

  def test_another_shipyard_has_it_open(self):
    """Not started: said so, exit code 1, nothing changed."""
    db = self.before("demo")
    db.execute("SELECT * FROM runs").fetchall()
    for args in (("status",), ("serve", "--port", "0")):
      with self.subTest(args=args):
        r = self.sb.cli(*args, check=False, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertRegex(r.stderr, r"^shipyard: another shipyard has the database open, .*stop the running shipyard")
        self.assertNotIn("Traceback", r.stderr)
    self.assertEqual((db.execute("PRAGMA user_version").fetchone()[0], [r[1] for r in db.execute("SELECT id, study FROM runs")]), (0, ["demo"]))
    self.assertTrue((self.sb.studies / "demo/runs/local@default/n=1/r1/stdout").is_file())
    db.close()
    self.assertEqual(self.sb.cli("status").returncode, 0)


if __name__ == "__main__":
  unittest.main()
