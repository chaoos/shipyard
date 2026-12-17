"""A study's batches (runs/batches.py): each Try or Run in a line, its note, whether it counts, deleted; how a machine's
runs went."""

import json
import re
import unittest
from unittest import mock

from tests.unit.test_states import ONE_RUN, Case, T

from shipyard.hub import NotFound

MORE = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\necho more\n{launcher} {prefix}/bin/demo --n {n}\n"
VALUES = '[[extract]]\nname = "t"\nregex = "t (\\\\d+)"'


class BatchesTest(Case):
  def batch_at(self, created, kind="run", **cols):
    b = self.batch(kind)
    for k, v in {"created": created, **cols}.items():
      self.y.x(f"UPDATE batches SET {k}=? WHERE id=?", (v, b))
    return b

  def what(self, *slugs, axes=None, **cols):
    """What a batch of completed runs of these points is, in a line."""
    b = self.batch()
    for x in slugs:
      self.run_(x, batch=b, **cols)
    return next(x["what"] for x in self.y.study_batches(self.name) if x["id"] == b)

  def test_listed(self):
    """The newest first, with their runs; one without runs (deleted) not."""
    self.study("repeats = 5")
    a, b, c = self.batch_at(10, "try", note="after the fix"), self.batch_at(30, counts=0), self.batch_at(20)
    self.batch_at(40)
    for x in (a, b, b, c):
      self.run_(batch=x)
    out = self.y.study_batches(self.name)
    self.assertEqual([(x["id"], x["kind"], x["note"], x["counts"], x["runs"]) for x in out],
                     [(b, "run", None, False, 2), (c, "run", None, True, 1), (a, "try", "after the fix", True, 1)])
    self.assertEqual(out, self.y.study_plan(self.name)["batches"])

  def test_values(self):
    self.study(axes="n = [1, 2, 3, 4, 5, 6]\nq = [7, 8]\nz = [9]")
    every = [f"n={n}_q={q}" for n in range(1, 7) for q in (7, 8)]
    slugs = [r["point"]["slug"] for r in self.y.runs_of(self.y.study(self.name))[0]]
    of = lambda *ps: [next(x for x in slugs if all(re.search(rf"(^|_){p}(_|$)", x) for p in y.split("_"))) for y in ps]  # noqa: E731
    self.assertRegex(self.what(*of(*every)), "^all values · ")
    self.assertRegex(self.what(*of("n=2_q=7")), "^n=2 q=7 · ")
    self.assertRegex(self.what(*of("n=4_q=8", "n=2_q=7", "n=2_q=8")), "^n=2,4 q=all · ")
    self.assertRegex(self.what(*of(*every[:10])), r"^n=1…5 \(5\) q=all · ")
    self.assertRegex(self.what(*of(*every[:1], *every[3:])), r"^n=all q=all \(10 of 12 points\) · ")

  def test_a_value_no_longer_there(self):
    self.study(axes="n = [1, 2, 3]")
    a = self.batch()
    self.run_("n=1", batch=a), self.run_("n=3", batch=a)
    self.study(axes="n = [1, 2]")
    [x] = self.y.study_batches(self.name)
    self.assertEqual(x["what"], "n=1,3 · local default · 2 runs ✓ (1 no longer in the study)".replace("local", self.y.config().titles()["machines"].get("local", "local")))

  def test_one_point_and_values_in_one_run(self):
    self.study(axes="n = [1]")
    self.assertRegex(self.what("n=1"), r"^local\S* default · 1 run ✓$")
    self.study('one_run = ["n"]', script=ONE_RUN, name=self.name + "_one")
    slug = self.y.runs_of(self.y.study(self.name))[0][0]["point"]["slug"]
    self.assertRegex(self.what(slug), "^all values · ")
    self.study('one_run = ["n"]', axes="n = [1, 2, 3]", script=ONE_RUN, name=self.name)
    self.assertRegex(self.y.study_batches(self.name)[0]["what"], "^n=1,2 · ")

  def test_machines(self):
    t = {"machines": {"beverin": "Beverin"}}
    self.assertEqual(self.y.batch_machines(["beverin%mi300", "beverin%zen3", "daint"], t), "Beverin mi300 zen3, daint")

  def test_how_its_runs_are(self):
    self.study("repeats = 9")
    b = self.batch()
    self.run_(batch=b)
    end = lambda: self.y.study_batches(self.name)[0]["what"].rpartition(" · ")[2]  # noqa: E731
    self.assertEqual(end(), "1 run ✓")
    for x in ("completed", "failed", "failed", "running"):
      self.run_(batch=b, state=x)
    self.assertEqual(end(), "5 runs: 2 ✓, 1 running, 2 failed")
    self.y.x("UPDATE runs SET state='failed' WHERE batch=?", (b,))
    self.assertEqual(end(), "5 runs failed")
    self.y.x("UPDATE runs SET state='completed' WHERE batch=?", (b,))
    self.study("repeats = 9", script=MORE)
    self.run_(batch=b, queued=2)
    self.assertEqual(end(), "6 runs ✓ (5 outdated)")
    self.y.x("DELETE FROM runs WHERE batch=? AND queued=2", (b,))
    self.assertEqual(end(), "5 runs ✓ (outdated)")

  def test_note_and_counts(self):
    self.study("repeats = 3")
    a = self.run_(batch=self.batch("try"))
    b = self.run_(queued=2, batch=self.batch())
    one = self.y.one("SELECT batch FROM runs WHERE id=?", (a,))["batch"]
    self.assertEqual(self.y.set_batch(self.name, one, note="  after\nOpenMP ")["note"], "after OpenMP")
    self.assertEqual(self.places(a, b), [(1, False), (2, False)])
    self.assertFalse(self.y.set_batch(self.name, one, counts=False)["counts"])
    self.assertEqual(self.places(a, b), [(None, False), (1, False)])
    out = self.y.set_batch(self.name, one, counts=True)
    self.assertEqual((out["counts"], out["note"]), (True, "after OpenMP"))
    self.assertIsNone(self.y.set_batch(self.name, one, note="")["note"])
    with self.assertRaisesRegex(NotFound, "no Try or Run #99999"):
      self.y.set_batch(self.name, 99999, note="x")

  def test_count_one_of_a_try(self):
    """One run of a Try that does not count counts by itself, the other not; Don't count, Count; the Try ticked again: its
    runs say nothing of their own then, unticked again none counts."""
    self.study("repeats = 3")
    t = self.batch("try", 0)
    a, b = self.run_(batch=t), self.run_(queued=2, batch=t)
    cols = lambda: [tuple(self.y.one("SELECT dont_count, do_count FROM runs WHERE id=?", (x,)).values()) for x in (a, b)]  # noqa: E731
    counting = lambda: next((x["counts"], x["counting"]) for x in self.y.study_batches(self.name) if x["id"] == t)  # noqa: E731
    self.assertEqual((self.places(a, b), counting()), ([(None, False), (None, False)], (False, 0)))
    self.assertEqual(self.y.dont_count(self.name, [[b, None]], off=False), 1)
    self.assertEqual((self.places(a, b), cols(), counting()), ([(None, False), (1, False)], [(None, None), (None, "1")], (False, 1)))
    self.assertEqual([self.states()[x]["aside"] for x in (a, b)], ["of a Try that is not to count", None])
    self.assertEqual(self.y.dont_count(self.name, [[b, None]], off=False), 0)  # (it is so already)
    self.y.dont_count(self.name, [[b, None]])
    self.assertEqual((self.places(a, b), cols(), counting()), ([(None, False), (None, False)], [(None, None), (1, None)], (False, 0)))
    self.y.dont_count(self.name, [[b, None]], off=False)
    self.assertEqual(cols(), [(None, None), (None, "1")])
    self.y.set_batch(self.name, t, counts=True)
    self.assertEqual((self.places(a, b), cols(), counting()), ([(1, False), (2, False)], [(None, None), (None, None)], (True, 0)))
    self.y.dont_count(self.name, [[a, None]])
    self.y.dont_count(self.name, [[a, None]], off=False)  # (its Try counts: nothing of its own)
    self.assertEqual(cols(), [(None, None), (None, None)])
    self.y.set_batch(self.name, t, counts=False)
    self.assertEqual(self.places(a, b), [(None, False), (None, False)])

  def test_deleted(self):
    """Its runs, with their directories; not those of others, nor one under way."""
    self.study("repeats = 3")
    b = self.batch()
    a, c = self.run_(batch=b), self.run_(queued=2, batch=self.batch())
    d = self.local(a, **{"o.txt": "x"})
    self.y.x("UPDATE runs SET state='running' WHERE id=?", (a,))
    with self.assertRaisesRegex(ValueError, "1 run under way: cancel it first"):
      self.y.delete_batch(self.name, b)
    self.y.x("UPDATE runs SET state='completed' WHERE id=?", (a,))
    self.assertEqual([x["id"] for x in self.y.batch_runs_kept(self.name, b)["runs"]], [a])
    with mock.patch.object(type(self.y.machine("local")), "sh", side_effect=ValueError("no route")):
      self.y.x("UPDATE runs SET run_dir='/nowhere/r' WHERE id=?", (a,))
      self.assertEqual(self.y.batch_runs_kept(self.name, b)["machines"], [{"machine": "local", "error": "no route"}])  # (said before it is deleted)
    self.y.x("UPDATE runs SET run_dir=NULL WHERE id=?", (a,))
    self.assertEqual(self.y.delete_batch(self.name, b), {"deleted": 1, "machines": []})
    self.assertFalse(d.exists())
    self.assertEqual([r["id"] for r in self.y.q("SELECT id FROM runs WHERE study=?", (self.name,))], [c])
    self.assertEqual(self.y.q("SELECT id FROM batches WHERE id=?", (b,)), [])

  def test_deleted_without_their_directories(self):
    """Only here, unless asked for (there): no machine is called; a Try or Run goes with the last of its runs."""
    self.study("repeats = 3")
    b, n = self.batch(), self.batch()
    x, z, other = self.run_(batch=b), self.run_(queued=2, batch=b), self.run_(queued=3, batch=n)
    here = self.local(x, **{"o.txt": "x"})
    self.y.x("UPDATE runs SET run_dir='/nowhere/r' || id WHERE study=?", (self.name,))
    with mock.patch.object(type(self.y.machine("local")), "sh", side_effect=AssertionError("called")):
      out = self.y.runs_kept(self.name, [x], there=False)
      self.assertEqual((out["deleted"], out["machines"], [r["id"] for r in out["runs"]]), (1, [], [z, other]))
      self.assertFalse(here.exists())
      self.assertEqual([r["id"] for r in self.y.q("SELECT id FROM batches WHERE study=?", (self.name,))], [b, n])
      self.y.runs_kept(self.name, [z], there=False)
    self.assertEqual([r["id"] for r in self.y.q("SELECT id FROM batches WHERE study=?", (self.name,))], [n])
    self.y.x("UPDATE runs SET run_dir=NULL WHERE id=?", (other,))
    self.y.reset_run(other)
    self.assertEqual(self.y.q("SELECT id FROM batches WHERE study=?", (self.name,)), [])

  def test_listed_of_some(self):
    """Of these runs only; which of the study's a selection takes: chosen."""
    self.study("repeats = 3")
    b = self.batch()
    x, z = self.run_(batch=b), self.run_(queued=2, batch=self.batch())
    out = self.y.runs_kept(self.name, ids=[z], data=f"batches:{b}")
    self.assertEqual(([r["id"] for r in out["runs"]], out["chosen"]), ([z], [x]))
    self.assertEqual(self.y.runs_kept(self.name, data="not saved")["chosen"], [])
    self.assertNotIn("chosen", self.y.runs_kept(self.name))


class MachineStatesTest(Case):
  def state(self):
    m = self.y.study_plan(self.name)["machines"][T]
    return m["state"], m["text"], m["run"]

  def test_each(self):
    self.study("repeats = 3")
    self.assertEqual(self.state(), ("none", "never run", None))
    b = self.batch("try")
    a = self.run_(batch=b, state="running")
    self.assertEqual(self.state(), ("under way", f"1 of 2 points under way (Try #{b})", a))
    self.y.x("UPDATE runs SET state='completed' WHERE id=?", (a,))
    self.assertEqual(self.state(), ("ok", "1 of 2 points completed as the study is now", a))
    c = self.run_("n=2", "failed", 2, error="exit code 3")
    self.assertEqual(self.state(), ("failed", "n=2: exit code 3", c))
    d = self.run_("n=2", queued=3)  # (went again since)
    self.assertEqual(self.state(), ("ok", "2 of 2 points completed as the study is now", d))
    self.study("repeats = 3", script=MORE)
    self.assertEqual(self.state(), ("outdated", "completed, but the study changed since: the job script or its files changed", d))
    e = self.run_("n=2", "failed", 4)
    self.assertEqual(self.state()[::2], ("failed", e))

  def test_cancelled(self):
    """A cancelled run says nothing of how the one before it went; alone: it is what there is."""
    self.study("repeats = 3")
    c = self.run_("n=2", "cancelled")
    self.assertEqual(self.state(), ("failed", "n=2: cancelled", c))
    a = self.run_("n=2", queued=2)
    self.run_("n=2", "cancelled", 3)
    self.assertEqual(self.state(), ("ok", "1 of 2 points completed as the study is now", a))
    b = self.run_("n=2", "failed", 4, error="exit code 3")
    self.run_("n=2", "cancelled", 5)
    self.assertEqual(self.state(), ("ok", "1 of 2 points completed as the study is now", a))  # (a counts: the one its row shows)
    self.y.x("UPDATE runs SET dont_count=1 WHERE id=?", (a,))
    self.assertEqual(self.state(), ("failed", "n=2: exit code 3", b))

  def test_the_run_that_counts(self):
    """By the run of each point its row shows: an older one accepted as current, the newer one outdated and not to count
    (study 3's #253 and #322); the newest only where none counts."""
    self.study("repeats = 3", axes="n = [1]")
    a = self.run_()
    self.study("repeats = 3", axes="n = [1]", script=MORE)
    b = self.run_(queued=2)
    self.study("repeats = 3", axes="n = [1]", script=MORE.replace("echo more", "echo other"))
    self.assertEqual(self.state()[::2], ("outdated", b))
    self.y.accept(self.name, [a])
    self.y.x("UPDATE runs SET dont_count=1 WHERE id=?", (b,))
    self.assertEqual(self.state(), ("ok", "its point completed as the study is now (1 accepted as current)", a))
    self.y.x("UPDATE runs SET dont_count=1 WHERE id=?", (a,))
    self.assertEqual(self.state()[::2], ("outdated", b))

  def test_no_values(self):
    """Completed as the study is now, with none of the values it takes; one that gave them: ok."""
    self.study("repeats = 3", tail=VALUES)
    a = self.run_()
    self.y.x("UPDATE runs SET problems=? WHERE id=?", (json.dumps(["t: no match in o.txt", "u: no file o.csv"]), a))
    self.assertEqual(self.state(), ("no values", "completed as the study is now, but t: no match in o.txt (and 1 more)", a))
    self.y.x("UPDATE runs SET problems=NULL, metrics=? WHERE id=?", ('{"t": 3}', a))
    self.assertEqual(self.state(), ("ok", "1 of 2 points completed as the study is now, with values", a))

  def test_only_gone(self):
    self.study()
    self.run_()
    self.study(axes="n = [3]")
    self.assertEqual(self.state(), ("none", "only runs no longer in the study", None))


if __name__ == "__main__":
  unittest.main()
