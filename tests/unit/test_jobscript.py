"""A job's script of a study of data points (runs/jobscript.py, docs/plan/40-data-points.md §3): each attempt a step in its
directory, its exit and times in shipyard.step; r1 only after its warm-up exited 0; the skip check of an array's repeats;
a cancelled step skipped; the job's own options; what shipyard.step says. Run here with bash (no Slurm)."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from shipyard.runs.jobscript import attempt_files, job_options, job_text, read_step, step_label


class JobScriptTest(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.d = Path(self.tmp.name)
    (self.d / "job").mkdir()

  def tearDown(self):
    self.tmp.cleanup()

  def attempt(self, aid, script) -> dict:
    d = self.d / str(aid)
    d.mkdir()
    (d / "step.sh").write_text(script)
    return {"id": aid, "dir": str(d), "label": f"attempt {aid}", "limit": 60}

  def run_job(self, tasks, ntasks=None, task=None, cores=None):
    j = {"id": 7, "target": "local", "jobdir": str(self.d / "job"), "sbatch": ["--nodes=1"], "time": "00:10:00", "ntasks": ntasks, "cores": cores}
    text = job_text("dp", j, tasks, "slurm")
    (self.d / "job" / "job.sh").write_text(text)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SLURM_")}
    if task is not None:
      env["SHIPYARD_TASK"] = str(task)
    r = subprocess.run(["bash", str(self.d / "job" / "job.sh")], env=env, capture_output=True, text=True, timeout=60)
    self.assertEqual(r.returncode, 0, r.stderr)  # (a step's failure is the step's)
    return text

  def step(self, aid):
    p = self.d / str(aid) / "shipyard.step"
    return read_step(p.read_text()) if p.exists() else None

  def test_warm_up_then_its_r1_steps_record_their_exit(self):
    w = self.attempt(1, "echo warm; exit 0\n")
    r1 = {**self.attempt(2, "echo out; echo err >&2; exit 3\n"), "after": w["dir"]}
    text = self.run_job([[w, r1]])
    self.assertIn("#SBATCH --time=00:10:00", text)
    self.assertIn("#SBATCH --nodes=1", text)
    self.assertEqual(self.step(1)["state"], "completed")
    s2 = self.step(2)
    self.assertEqual((s2["state"], s2["exit"]), ("failed", "3"))
    self.assertLessEqual(s2["started"], s2["finished"])
    self.assertEqual((self.d / "2" / "stdout").read_text(), "out\n")
    self.assertEqual((self.d / "2" / "stderr").read_text(), "err\n")
    self.assertTrue((self.d / "job" / "shipyard.done").exists())

  def test_no_core_dumps_unless_all(self):
    text = self.run_job([[self.attempt(1, "ulimit -c > limit\n")]])
    self.assertIn("ulimit -c 0  # (no core dumps", text)
    self.assertEqual((self.d / "1" / "limit").read_text(), "0\n", "its steps too")
    text = self.run_job([[self.attempt(2, "ulimit -c > limit\n")]], cores="all")
    self.assertNotIn("ulimit -c 0", text)
    self.assertEqual((self.d / "2" / "limit").read_text(), subprocess.run(["bash", "-c", "ulimit -c"], capture_output=True, text=True).stdout)

  def test_r1_skipped_when_its_warm_up_failed(self):
    w = self.attempt(1, "exit 1\n")
    r1 = {**self.attempt(2, "touch ran\n"), "after": w["dir"]}
    other = self.attempt(3, "exit 0\n")  # (another data point's: runs)
    self.run_job([[w, r1, other]])
    self.assertEqual(self.step(2), {"state": "skipped", "exit": None, "started": None, "finished": None, "why": "the warm-up failed (exit 1)"})
    self.assertFalse((self.d / "2" / "ran").exists())
    self.assertEqual(self.step(3)["state"], "completed")

  def test_array_task_runs_its_case_skip_check_of_its_warm_up(self):
    w = self.d / "w"
    w.mkdir()
    (w / "shipyard.step").write_text("0 1 2\n")
    bad = self.d / "bad"
    bad.mkdir()  # (never ran: none)
    t0 = [{**self.attempt(10, "exit 0\n"), "after": str(w)}, {**self.attempt(11, "exit 0\n"), "after": str(bad)}]
    t1 = [{**self.attempt(12, "exit 0\n"), "after": str(w)}]
    text = self.run_job([t0, t1], ntasks=2, task=1)
    self.assertIn("#SBATCH --array=0-1", text)
    self.assertIsNone(self.step(10))  # (task 0's: not this task's)
    self.assertEqual(self.step(12)["state"], "completed")
    self.assertTrue((self.d / "job" / "shipyard.done.1").exists())
    self.run_job([t0, t1], ntasks=2, task=0)
    self.assertEqual(self.step(10)["state"], "completed")
    self.assertEqual(self.step(11)["why"], "the warm-up did not run")

  def test_a_cancelled_step_is_skipped(self):
    a = self.attempt(1, "touch ran\n")
    (Path(a["dir"]) / "shipyard.cancel").touch()
    self.run_job([[a]])
    self.assertEqual(self.step(1)["state"], "cancelled")
    self.assertFalse((Path(a["dir"]) / "ran").exists())

  def test_a_step_past_its_limit_without_slurm(self):
    a = {**self.attempt(1, "sleep 5\n"), "limit": 1}
    self.run_job([[a]])
    self.assertEqual(self.step(1)["state"], "timeout")

  def test_a_step_of_no_limit_without_slurm(self):
    a = {**self.attempt(1, "sleep 1.2\n"), "limit": 0}  # (00:00:00: none of its own; timeout 0: none)
    self.run_job([[a]])
    self.assertEqual(self.step(1)["state"], "completed")

  def test_a_submission_given_up_runs_nothing(self):
    a = self.attempt(1, "touch ran\n")
    os.symlink("again", self.d / "job" / "claim")
    self.run_job([[a]])
    self.assertIsNone(self.step(1))

  def test_options_and_labels(self):
    j = {"id": 9, "target": "m%e", "jobdir": "/J", "time": "01:00:00", "ntasks": 3}
    self.assertEqual(job_options("dp", j), ["--job-name=shipyard:dp", "--comment=study:dp/m%e/j9", "--time=01:00:00", "--array=0-2",
                                            "--output=/J/stdout-%a", "--error=/J/stderr-%a"])
    self.assertNotIn("--time", " ".join(job_options("dp", {**j, "time": None})))  # (not known: the machine's)
    p = {"code": "kronos", "values": {"step": "WilsonDirac", "L": 4}}
    self.assertEqual(step_label(p, 8812, 1, True, 1, False), "attempt 8812: code=kronos step=WilsonDirac L=4, warm-up")
    self.assertEqual(step_label(p, 8813, 2, False, 1, True), "attempt 8813: code=kronos step=WilsonDirac L=4, r1, only after its warm-up exited 0")
    self.assertEqual(read_step("cancelled 5")["state"], "cancelled")
    self.assertIsNone(read_step(""))

  def test_an_attempts_files(self):
    rr = {"files": {"job.sh": "#!/bin/bash\nsrun x\n", "input.txt": "n=1\n"}, "sbatch": [], "run_env": ["export A=1"], "run_dir": "/R/1",
          "shared_used": False}
    fs = attempt_files("dp", 5, {"target": "t", "slug": "s"}, 2, rr, "/snap/env.sh")
    self.assertEqual(sorted(fs), ["input.txt", "shipyard.env.sh", "step.sh"])
    self.assertEqual(fs["step.sh"], "#!/bin/bash\nsrun x\n")
    self.assertIn("SHIPYARD_LAUNCH='bash step.sh'", fs["shipyard.env.sh"])
    self.assertIn("source /snap/env.sh", fs["shipyard.env.sh"])


if __name__ == "__main__":
  unittest.main()
