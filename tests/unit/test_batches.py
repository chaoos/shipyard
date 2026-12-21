"""A study's batches (runs/batches.py): each Try or Run in a line, its note, whether it counts, deleted; how a machine's
runs went."""

import json
import unittest

from tests.unit.test_states import Case, T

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

  def test_machines(self):
    t = {"machines": {"beverin": "Beverin"}}
    self.assertEqual(self.y.batch_machines(["beverin%mi300", "beverin%zen3", "daint"], t), "Beverin mi300 zen3, daint")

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
