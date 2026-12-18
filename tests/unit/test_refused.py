"""A submission sbatch refused (runs/submit.py fail_runs, refused_init): no job id, nothing ran; its state "submission
failed", not a failure of the run: its point is still to run (counts, new_runs), how the machine went says it apart. The
shapes of the user's: jureca's QOSMaxNodePerJobLimit (380, 381, 480, 481 of study 1: two lines of sbatch, a directory of
it made), beverin's "More processors requested than permitted" (127–132, 155–160 of before, no history; 449–451 with
it); kept by a shipyard of before as failed: worked out again once, their history too. Not: 212 (a job, the snapshot's rm
failed), 195 (its build cancelled)."""

import unittest

from tests.unit.test_states import T
from tests.unit.test_submitting import JOB, SubmitCase

from shipyard.runs.helpers import refused, refused_why
from shipyard.studies import FAILED, FINAL, SUBMIT_FAILED

QOS = ("submit: jureca: sbatch: error: QOSMaxNodePerJobLimit\nsbatch: error: Batch job submission failed: Job violates accounting/QOS "
       "policy (job submit limit, user's size and/or time limits)")
PROCS = "submit: beverin: sbatch: error: Batch job submission failed: More processors requested than permitted"
RM = "submit: beverin: rm: cannot remove '/scratch/shipyard/snapshots/b458.tmp/build/_deps/kokkos-src/core/src/Cuda': Directory not empty"
BUILD = "build 396 of grid@qbig18%gpu:benchmarking cancelled: cancelled"


class RefusedTest(unittest.TestCase):
  def test_what_says_it(self):
    for error, want in ((QOS, "QOSMaxNodePerJobLimit"), (PROCS, "Batch job submission failed: More processors requested than permitted")):
      with self.subTest(error=error):
        self.assertTrue(refused(error))
        self.assertEqual(refused_why(error), want)
    for error in (RM, BUILD, None, "", "sbatch said: nothing", "its directory exists already (another shipyard's?): /x/r1",
                  "aborted (exit 134): sbatch: error: in its output"):
      with self.subTest(error=error):
        self.assertFalse(refused(error))

  def test_a_state_of_its_own(self):
    """It ended (FINAL: kept, in the results as before), but it is no failure of a run."""
    self.assertIn(SUBMIT_FAILED, FINAL)
    self.assertNotIn(SUBMIT_FAILED, FAILED)
    self.assertIn("failed", FAILED)


class SubmittedTest(SubmitCase):
  def tearDown(self):
    (self.slurm / "refuse").unlink(missing_ok=True)
    super().tearDown()

  def counts(self):
    return self.y.counts(self.y.plan_rows(s := self.y.study(self.name), self.y.runs_of(s)[0], self.rows(), self.states())[0])

  def test_refused(self):
    """sbatch refuses (as jureca: two lines): submission failed, sbatch's words kept whole; the point is still to run (Run
    would submit it again, the counts say it to run, not failed); how the machine went: refused, not failed. Its history
    ends with it. Once sbatch takes it: in, completed."""
    self.study("repeats = 1", axes="n = [1]", script=JOB)
    (self.slurm / "refuse").write_text("QOSMaxNodePerJobLimit\nBatch job submission failed: Job violates accounting/QOS policy\n")
    [a] = self.submit()
    self.go()
    r = self.row(a)
    self.assertEqual(r["state"], SUBMIT_FAILED, r["error"])
    self.assertIn("sbatch: error: QOSMaxNodePerJobLimit\nsbatch: error: Batch job submission failed: Job violates accounting/QOS policy", r["error"])
    self.assertTrue(r["error"].startswith("submit: "), r["error"])
    self.assertIsNone(r["job"])
    self.assertEqual(self.counts(), {"new": 1})
    self.assertEqual([x[0] for x in self.new()], ["n=1"])
    m = self.y.study_plan(self.name)["machines"][T]
    self.assertEqual(m["state"], SUBMIT_FAILED)
    self.assertTrue(m["text"].startswith("sbatch refused n=1: submit: "), m["text"])
    self.assertEqual(self.y.study_plan(self.name)["counts"], {"new": 1})
    self.assertEqual(self.whats(a)[-1], SUBMIT_FAILED)
    (self.slurm / "refuse").unlink()
    [b] = self.submit()
    self.go()
    self.end([b])
    self.assertEqual(self.state(a, b), [SUBMIT_FAILED, "completed"])
    self.assertEqual(self.counts(), {"completed": 1})

  def test_after_a_run_that_failed(self):
    """A run that failed, then one sbatch refused: the point says failed (as its newest that ran), and to run."""
    self.study("repeats = 1", axes="n = [1]", script=JOB)
    self.run_(state="failed", error="exit 3", queued=1, job="7_0")
    self.run_(state=SUBMIT_FAILED, error=QOS, queued=2, run_env=None)
    self.assertEqual(self.counts(), {"failed": 1, "new": 1})

  def test_other_failures_stay_failed(self):
    """Not refused: failed, as before (a program not in the build, the snapshot's rm)."""
    self.study("repeats = 1", axes="n = [1, 2]", script=JOB)
    a, b = self.run_("n=1", state="submitting", finished=None), self.run_("n=2", state="waiting", finished=None)
    self.y.fail_runs([{"id": a}], RM)
    self.y.fail_runs([{"id": b}], QOS)
    self.assertEqual(self.state(a, b), ["failed", SUBMIT_FAILED])

  def whats(self, rid):
    return [e["what"] for e in self.y.run_history(rid)]


class KeptTest(SubmitCase):
  """Runs kept by a shipyard of before, as the user's are."""
  def kept(self):
    """127 (of before the history: none), 380 (jureca, its directory made, the history of then), 449 (beverin, the history
    of then), 212 (a job: the snapshot's rm), 195 (its build cancelled), a completed one; their ids."""
    self.study("repeats = 1", axes="n = [1, 2, 3, 4, 5, 6]", script=JOB)
    old = self.run_("n=1", state="failed", error=PROCS, run_env=None, queued=10, finished=11, steps='{"n": 0, "failed": 0, "from": "none"}')
    self.y.x("DELETE FROM run_events WHERE run=?", (old,))  # (of before the history)
    ids = [old]
    for slug, error, cols in (("n=2", QOS, {"run_dir": "/scratch/studies/x/runs/n=2/r1"}), ("n=3", PROCS, {}), ("n=4", RM, {"job": "802232_0", "array": 172, "task": 0}),
                              ("n=5", BUILD, {})):
      rid = self.run_(slug, state="waiting", run_env=None, queued=20, finished=None)
      self.y.x("UPDATE runs SET state='submitting' WHERE id=?", (rid,))
      self.y.x(f"UPDATE runs SET state='failed', error=?, finished=21{''.join(f', {k}=?' for k in cols)} WHERE id=?", (error, *cols.values(), rid))
      ids.append(rid)
    ids.append(self.run_("n=6", queued=30))
    return ids

  def events(self, rid):
    return self.y.q("SELECT what, at, text FROM run_events WHERE run=? ORDER BY id", (rid,))

  def test_worked_out_again(self):
    """Those refused: submission failed, their history too (its failed now submission failed, no line of now); the others
    as they were; once (opened again: nothing changes)."""
    a, b, c, d, e, f = self.kept()
    had = {i: self.events(i) for i in (a, b, c, d, e, f)}
    self.y.refused_init()
    self.assertEqual(self.state(a, b, c, d, e, f), [SUBMIT_FAILED, SUBMIT_FAILED, SUBMIT_FAILED, "failed", "failed", "completed"])
    self.assertEqual(self.row(b)["run_dir"], "/scratch/studies/x/runs/n=2/r1")  # (nothing else of it changed)
    self.assertEqual(self.row(a)["error"], PROCS)
    self.assertEqual(self.events(a), [])
    for i in (b, c):
      self.assertEqual([x["what"] for x in self.events(i)], ["asked", "waiting", "submitting", SUBMIT_FAILED])
      self.assertEqual(self.events(i)[:3] + [dict(self.events(i)[3], what="failed")], had[i])
    for i in (d, e, f):
      self.assertEqual(self.events(i), had[i])
    h = self.y.run_history(a)  # (of before: its times kept)
    self.assertEqual(h[-1]["what"], SUBMIT_FAILED)
    self.assertEqual(h[-1]["say"], f"submission failed: {PROCS}")
    self.assertEqual(self.y.run_history(c)[-1]["say"], f"submission failed: {PROCS}")
    rows, evs = self.rows(), {i: self.events(i) for i in (a, b, c)}
    self.y.refused_init()
    self.assertEqual(self.rows(), rows)
    self.assertEqual({i: self.events(i) for i in (a, b, c)}, evs)

  def test_their_points_to_run(self):
    """The points of those refused: to run, not failed; 212's and 195's failed as before."""
    self.kept()
    self.y.refused_init()
    s = self.y.study(self.name)
    counts = self.y.counts(self.y.plan_rows(s, self.y.runs_of(s)[0], self.rows(), self.states())[0])
    self.assertEqual(counts, {"completed": 1, "failed": 2, "new": 5})


if __name__ == "__main__":
  unittest.main()
