"""Following the jobs of Collects (runs/follow.py, docs/plan/40-data-points.md §3): a job's state from squeue and sacct, each
attempt's from its step in sacct (by its name sy<ID>) or its shipyard.step; not run with why (the warm-up failed, the job's
time ran out, a node failed, cancelled); step n of N; repeat tasks with nothing left cancelled; the shell launcher; with the
fake Slurm, a Collect followed to its end."""

import unittest

from shipyard.runs.follow import follow_job, nothing_left
from tests.unit.test_collect_submit import CollectCase

NOW = 1000.0


def job(**kw):
  return {"id": 1, "job": "77", "state": "running", "reason": None, "submitted": NOW - 10, "started": NOW - 5, "nnodes": 2, **kw}


def att(aid, seq, state="queued", **kw):
  return {"id": aid, "seq": seq, "state": state, "after": None, "finished": None, "reason": None, **kw}


def seen(sq=None, sa=None, steps=None, files=None, runner=None):
  return {"sq": sq or {}, "sa": sa or {}, "steps": steps or {}, "files": files or {}, "runner": runner}


RUNNING = {"77": {"state": "RUNNING", "reason": "None", "start": "", "nodes": "n1"}}


class FollowJobTest(unittest.TestCase):
  def test_queued_then_its_steps_one_after_another(self):
    ju, au = follow_job(job(state="queued"), [att(1, 0), att(2, 1)], seen(sq={"77": {"state": "PENDING", "reason": "Priority", "start": "N/A", "nodes": ""}}), NOW, "slurm")
    self.assertEqual(ju, {"reason": "Priority"})
    self.assertEqual(au, {1: {"reason": "Priority"}, 2: {"reason": "Priority"}})
    steps = {"sy1": {"state": "COMPLETED", "exit": "0:0", "start": NOW - 4, "end": NOW - 2, "nnodes": 2}, "sy2": {"state": "RUNNING", "exit": "", "start": NOW - 2, "end": None, "nnodes": 2}}
    ju, au = follow_job(job(), [att(1, 0, "running"), att(2, 1)], seen(sq=RUNNING, steps=steps), NOW, "slurm")
    self.assertEqual(au[1]["state"], "completed")
    self.assertEqual((au[1]["elapsed"], au[1]["node_hours"]), (2, 4 / 3600))
    self.assertEqual((au[2]["state"], au[2]["reason"]), ("running", "step 2 of 2"))

  def test_a_step_timeout_oom_failed_are_slurms(self):
    steps = {"sy1": {"state": "TIMEOUT", "exit": "0:15", "start": NOW - 4, "end": NOW - 2, "nnodes": 1},
             "sy2": {"state": "OUT_OF_MEMORY", "exit": "0:125", "start": NOW - 2, "end": NOW - 1, "nnodes": 1},
             "sy3": {"state": "COMPLETED", "exit": "3:0", "start": NOW - 1, "end": NOW, "nnodes": 1}}
    _, au = follow_job(job(), [att(1, 0, "running"), att(2, 1), att(3, 2)], seen(sq=RUNNING, steps=steps), NOW, "slurm")
    self.assertEqual([au[i]["state"] for i in (1, 2, 3)], ["timeout", "oom", "failed"])

  def test_skipped_by_its_warm_up_not_run(self):
    files = {2: {"step": "skipped 3", "started": None, "cancel": False}}
    _, au = follow_job(job(), [att(1, 0, "failed"), att(2, 1, after=1)], seen(sq=RUNNING, files=files), NOW, "slurm")
    self.assertEqual((au[2]["state"], au[2]["reason"]), ("not run", "not run: the warm-up failed (exit 3)"))

  def test_the_job_ended_before_its_steps(self):
    for st, why in (("TIMEOUT", "the job's time ran out before it"), ("NODE_FAIL", "a node of the job failed before it"),
                    ("CANCELLED", "the job was cancelled before it"), ("COMPLETED", "the job ended before it")):
      sa = {"77": {"state": st, "exit": "0:0", "start": NOW - 5, "end": NOW, "elapsed": 5, "nodes": "n1", "nnodes": 2}}
      steps = {"sy1": {"state": "COMPLETED", "exit": "0:0", "start": NOW - 4, "end": NOW - 2, "nnodes": 2}}
      ju, au = follow_job(job(), [att(1, 0, "running"), att(2, 1)], seen(sa=sa, steps=steps), NOW, "slurm")
      self.assertEqual(ju["node_hours"], 10 / 3600)
      self.assertEqual(au[1]["state"], "completed")
      self.assertEqual((au[2]["state"], au[2]["reason"]), ("not run", f"not run: {why}"), st)

  def test_cancelled_by_you_and_a_step_slurm_forgot(self):
    files = {1: {"step": "0 1 2", "started": 1.0, "cancel": False}, 2: {"step": "", "started": None, "cancel": True}}
    sa = {"77": {"state": "COMPLETED", "exit": "0:0", "start": NOW - 5, "end": NOW, "elapsed": 5, "nodes": "n1", "nnodes": 1}}
    _, au = follow_job(job(), [att(1, 0, "running"), att(2, 1)], seen(sa=sa, files=files), NOW, "slurm")
    self.assertEqual((au[1]["state"], au[1]["exit_code"], au[1]["elapsed"]), ("completed", "0", 1.0))
    self.assertEqual(au[2]["state"], "cancelled")

  def test_lost_in_neither(self):
    ju, au = follow_job(job(submitted=NOW - 3600), [att(1, 0)], seen(), NOW, "slurm")
    self.assertEqual(ju["state"], "lost")
    self.assertEqual(au[1]["reason"], "not run: its job was lost")

  def test_the_shell_launcher(self):
    files = {1: {"step": "0 1 2", "started": 1.0, "cancel": False}, 2: {"step": "", "started": 3.0, "cancel": False}}
    ju, au = follow_job(job(job="shell5", state="queued"), [att(1, 0), att(2, 1)], seen(files=files, runner={"state": "running", "cancel": False}), NOW, "shell")
    self.assertEqual(ju["state"], "running")
    self.assertEqual((au[1]["state"], au[2]["state"]), ("completed", "running"))
    ju, au = follow_job(job(job="shell5"), [att(1, 0), att(2, 1)], seen(files={}, runner={"state": "lost", "cancel": False}), NOW, "shell")
    self.assertEqual(ju["state"], "lost")
    self.assertEqual(au[2]["reason"], "not run: its job was lost")

  def test_nothing_left(self):
    self.assertTrue(nothing_left([att(5, 0, after=1), att(6, 1, after=2)], {1: "failed", 2: "not run"}))
    self.assertFalse(nothing_left([att(5, 0, after=1), att(6, 1, after=2)], {1: "failed", 2: "completed"}))
    self.assertFalse(nothing_left([att(5, 0, after=1)], {1: "running"}))


class FollowCollectTest(CollectCase):
  def follow(self, timeout=30):
    def look():
      for t in self.y.poll_jobs(force_study=self.name):
        t.join(60)
      return all(j["state"] not in ("queued", "running", "waiting", "submitting") for j in self.jobs_())
    self.sb.wait_for(look, timeout, every=0.2)

  def states(self):
    return {(a["slug"], a["rep"]): (a["state"], a["reason"]) for a in self.attempts()}

  def test_a_collect_to_its_end(self):
    self.dp()
    self.collect()
    self.go(2)
    self.follow()
    self.assertEqual({v for v in self.states().values()}, {("completed", None)})
    for th in list(self.y._apart.values()):  # (its files copied back: attcopy.py)
      th.join(30)
    a = self.attempts()[0]
    self.assertGreaterEqual(a["elapsed"], 0)
    self.assertIsNotNone(a["copied_at"])
    st = self.y.repeat_states(self.y.study(self.name))
    self.assertEqual(st["counts"], {"collected": 6})

  def test_warm_up_failed_its_repeats_not_run_a_step_timeout(self):
    self.dp()
    d = self.sb.root / "studies" / self.name
    d.mkdir(parents=True, exist_ok=True)
    (d / "bad").touch()
    self.collect()
    r1 = next(a for a in self.attempts() if a["slug"] == "step=a_n=1" and a["rep"] == 2)
    (self.slurm / f"step_sy{r1['id']}").write_text("TIMEOUT 0:0\n")
    self.go(2)
    self.follow()
    st = self.states()
    self.assertEqual(st[("step=a_n=2", 1)][0], "failed")
    self.assertEqual(st[("step=a_n=2", 2)], ("not run", "not run: the warm-up failed (exit 3)"))
    self.assertEqual(st[("step=a_n=2", 3)][0], "not run")
    self.assertEqual(st[("step=a_n=1", 2)][0], "timeout")
    self.assertEqual(st[("step=a_n=1", 3)][0], "completed")
    rs = self.y.repeat_states(self.y.study(self.name))
    self.assertEqual(rs["counts"], {"collected": 2, "failed": 2, "not run": 2})

  def test_repeat_tasks_with_nothing_left_cancelled(self):
    self.dp()
    (self.slurm / "gate").touch()
    self.collect()
    self.go(2)
    first, arr = self.jobs_()
    for a in self.attempts():
      if a["job"] == first["id"]:
        self.y.x("UPDATE attempts SET state=? WHERE id=?", ("failed" if a["warm"] else "not run", a["id"]))
    self.y.nothing_to_run(self.y.machine("local"), [first["id"]])
    arr = self.y.one("SELECT * FROM jobs WHERE id=?", (arr["id"],))
    self.assertEqual(arr["state"], "cancelled")
    self.assertEqual({a["reason"] for a in self.attempts() if a["job"] == arr["id"]}, {f"not run: the warm-up #{a['id']} failed" for a in self.attempts() if a["warm"]})
    self.assertTrue((self.slurm / f"done_{arr['job']}").exists())  # (scancel)
    (self.slurm / "gate").unlink()

  def test_shell_launcher_followed(self):
    self.shell_machine()
    self.dp()
    self.collect()
    self.go(2)
    self.follow(60)
    self.assertEqual({v[0] for v in self.states().values()}, {"completed"})
    self.assertEqual({j["state"] for j in self.jobs_()}, {"completed"})


if __name__ == "__main__":
  unittest.main()
