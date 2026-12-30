"""Submitting a Run (runs/jobsubmit.py, docs/plan/40-data-points.md §3) with the fake Slurm and the shell launcher, in
this process: the plan written down (a Run, its jobs, its attempts waiting), submitted once the builds are there (the
first job, then its array afterany), the directories and job script on the machine, a warm-up that fails skipping its
repeats, sbatch refusing (submission failed), a submission cut off (its job adopted, or submitted anew in another
directory), the shell launcher's jobs one after another; `shipyard study run`."""

import json
import unittest
from unittest import mock

from shipyard.runs.jobscript import read_step
from shipyard.studies import SUBMIT_FAILED
from tests.unit.test_submitting import SubmitCase

STUDY = '''\
name = "{name}"
code = "demo"
targets = ["local%default"]
repeats = 3
warmup = 1
sbatch = ["--nodes=1"]
[axes]
n = [1, 2]
[[step]]
name = "a"
time = "00:05:00"
script = """
{{launcher}} bash -c 'echo run {{n}}; case {{n}} in 2) [ ! -e {{study_dir}}/bad ] || exit 3 ;; esac'
"""
'''


class CollectCase(SubmitCase):
  def setUp(self):
    super().setUp()
    for f in ("refuse",):
      (self.slurm / f).unlink(missing_ok=True)

  def tearDown(self):
    for th in list(self.y._apart.values()):  # (copies, polls on their threads: done before the database goes)
      th.join(60)
    (self.slurm / "refuse").unlink(missing_ok=True)
    super().tearDown()
    self.y.x("DELETE FROM attempts")
    self.y.x("DELETE FROM jobs")

  def dp(self, extra=""):
    self.name = self.id().rpartition(".")[2]
    self.sb.add_study(self.name, STUDY.format(name=self.name) + extra)
    return self.name

  def collect(self, **kw):
    return self.y.collect_study(self.name, **kw)

  def attempts(self):
    return self.y.q("SELECT * FROM attempts WHERE study=? ORDER BY id", (self.name,))

  def jobs_(self):
    return self.y.q("SELECT * FROM jobs WHERE study=? ORDER BY id", (self.name,))

  def step_of(self, a):
    p = self.sb.root / a["dir"].removeprefix(str(self.sb.root) + "/") if a["dir"] else None
    f = p / "shipyard.step" if p else None
    return read_step(f.read_text()) if f and f.exists() else None

  def done(self, timeout=30):
    """Until every fake job ended."""
    self.sb.wait_for(lambda: not list(self.slurm.glob("run_*")), timeout, every=0.1)


class SubmitCollectTest(CollectCase):
  def test_written_down_then_submitted_first_job_then_its_array_afterany(self):
    self.dp()
    r = self.collect(note="first try")
    self.assertEqual((r["attempts"], r["jobs"]), (6, 2))
    b = self.y.one("SELECT * FROM batches WHERE id=?", (r["batch"],))
    self.assertEqual((b["kind"], b["note"]), ("collect", "first try"))
    self.assertEqual({a["state"] for a in self.attempts()}, {"waiting"})
    first, arr = self.jobs_()
    self.assertEqual((first["kind"], arr["kind"], arr["after"], arr["array"], arr["task"]), ("warm", "repeat", first["id"], arr["id"], 0))
    at = self.attempts()
    w1 = next(a for a in at if a["slug"] == "step=a_n=1" and a["rep"] == 1)
    r1 = next(a for a in at if a["slug"] == "step=a_n=1" and a["rep"] == 2)
    r2 = next(a for a in at if a["slug"] == "step=a_n=1" and a["rep"] == 3)
    self.assertEqual((r1["after"], r1["job"], r2["after"], r2["job"]), (w1["id"], first["id"], w1["id"], arr["id"]))
    (self.slurm / "gate").touch()
    self.go(2)
    first, arr = self.jobs_()
    self.assertEqual((first["state"], arr["state"]), ("queued", "queued"))
    self.assertTrue(arr["job"].endswith("_0"))
    self.assertEqual(self.deps()[arr["job"].split("_")[0]], f"afterany:{first['job']}")
    self.assertEqual({a["state"] for a in self.attempts()}, {"queued"})
    jd = self.sb.root / first["dir"].removeprefix(str(self.sb.root) + "/")
    text = (jd / "job.sh").read_text()
    self.assertIn("#SBATCH --nodes=1", text)
    self.assertIn(f"sy_step {r1['id']} ", text)
    self.assertIn(f"attempt {r1['id']}: step=a n=1, r1, only after its warm-up exited 0", text)
    self.assertNotIn("code=demo", text)  # (one code: not said)
    a = self.y.one("SELECT * FROM attempts WHERE id=?", (r1["id"],))
    d = self.sb.root / a["dir"].removeprefix(str(self.sb.root) + "/")
    self.assertIn(f"srun --job-name=sy{r1['id']} --time=00:05:00 bash -c", (d / "step.sh").read_text())
    self.assertIn("SHIPYARD_LAUNCH='bash step.sh'", (d / "shipyard.env.sh").read_text())
    p = next(p for p in self.y.data_points(self.y.study(self.name))[0] if p["slug"] == "step=a_n=1")
    self.assertEqual((json.loads(a["run_env"])["fp"], json.loads(a["run_env"])["parts"]), (p["fp"], p["parts"]))
    self.assertIn("echo run {n}", self.y.blob_get(p["parts"]["step"]))  # (what it ran kept: what changed since can be shown)
    (self.slurm / "gate").unlink()
    self.done()
    self.assertEqual([self.step_of(x)["state"] for x in self.attempts()], ["completed"] * 6)

  def test_the_time_limit_of_each_job_of_this_run(self):
    self.name = self.id().rpartition(".")[2]  # (a data point's warm-up and r1: 10 minutes; each one a job then)
    self.sb.add_study(self.name, STUDY.format(name=self.name).replace("warmup = 1\n", 'warmup = 1\njob_time = "00:10:00"\n'))
    self.assertEqual(self.y.collect_plan(self.name)["jobs"], 4)
    r = self.collect(job_time="00:20:00")
    self.assertEqual((r["attempts"], r["jobs"]), (6, 2))
    self.assertEqual([j["time_limit"] for j in self.jobs_()], ["00:20:00", "00:20:00"])  # (each its --time)
    self.assertEqual(r["plan"]["time_limit"]["given"], "00:20:00")
    self.assertEqual(self.y.study(self.name).job_time, "00:10:00")  # (the study's as it was)

  def test_the_time_limit_of_each_attempt(self):
    """Its step's, a warm-up's its own; as the job script has it, the step's changed since the Run was asked for."""
    self.name = self.id().rpartition(".")[2]
    text = STUDY.format(name=self.name).replace('time = "00:05:00"', 'time = "00:05:00"\nwarm_time = "00:07:00"')
    f = self.sb.add_study(self.name, text) / "study.toml"
    limits = lambda: {(bool(a["warm"]), a["limit_s"]) for a in self.attempts()}
    (self.slurm / "gate").touch()
    self.collect()
    self.assertEqual(limits(), {(True, 420), (False, 300)})
    f.write_text(text.replace("00:05:00", "00:00:00"))  # (none of its own)
    self.go(2)
    self.assertEqual(limits(), {(True, 420), (False, 0)})
    job = self.jobs_()[0]
    script = (self.sb.root / job["dir"].removeprefix(str(self.sb.root) + "/") / "job.sh").read_text()
    for a in self.attempts():
      if a["job"] == job["id"]:
        self.assertRegex(script, rf"sy_step {a['id']} \S+ {420 if a['warm'] else 0}\b")

  def test_a_warm_up_that_fails_skips_its_repeats(self):
    self.dp()
    (self.sb.root / "studies" / self.name).mkdir(parents=True, exist_ok=True)
    (self.sb.root / "studies" / self.name / "bad").touch()
    self.collect()
    self.go(2)
    self.done()
    got = {(a["slug"], a["rep"]): self.step_of(self.y.one("SELECT * FROM attempts WHERE id=?", (a["id"],))) for a in self.attempts()}
    self.assertEqual(got[("step=a_n=2", 1)]["exit"], "3")
    self.assertEqual([got[("step=a_n=2", r)]["why"] for r in (2, 3)], ["the warm-up failed (exit 3)"] * 2)
    self.assertEqual([got[("step=a_n=1", r)]["state"] for r in (1, 2, 3)], ["completed"] * 3)

  def test_refused_by_sbatch_submission_failed(self):
    self.dp()
    (self.slurm / "refuse").write_text("Batch job submission failed: Job violates accounting/QOS policy (job submit limit, user's size and/or time limits)\n")
    self.collect()
    self.go(2)
    at = self.attempts()
    self.assertEqual({a["state"] for a in at}, {SUBMIT_FAILED})
    self.assertIn("QOS policy", at[0]["error"])
    self.assertEqual({j["state"] for j in self.jobs_()}, {SUBMIT_FAILED})
    st = self.y.repeat_states(self.y.study(self.name))
    self.assertEqual(st["counts"], {"failed": 6})

  def test_a_repeat_array_waits_for_the_job_of_its_warm_up(self):
    self.dp()
    (self.slurm / "gate").touch()
    self.collect(only_next=True)  # (the warm-ups alone)
    self.go(2)
    r = self.collect()  # (their repeats: after the warm-up job under way)
    jobs = [j for j in self.jobs_() if j["batch"] == r["batch"]]
    self.assertEqual([j["kind"] for j in jobs], ["repeat", "repeat"])
    self.go(2)
    first = next(j for j in self.jobs_() if j["kind"] == "warm")
    for j in self.y.q("SELECT * FROM jobs WHERE batch=?", (r["batch"],)):
      self.assertEqual(self.deps()[j["job"].split("_")[0]], f"afterany:{first['job']}")
    (self.slurm / "gate").unlink()
    self.done()
    self.assertEqual({self.step_of(a)["state"] for a in self.attempts()}, {"completed"})

  def test_cut_off_after_sbatch_the_job_adopted(self):
    self.dp()
    (self.slurm / "gate").touch()
    self.collect(only_next=True)
    real = self.y.jobs_in
    with mock.patch.object(self.y, "jobs_in", side_effect=RuntimeError("shipyard stopped")):
      self.go()
    [j] = self.jobs_()
    self.assertEqual(j["state"], "failed")  # (that process: as it saw it; another finds it again)
    self.y.x("UPDATE jobs SET state='submitting', job=NULL, error=NULL, finished=NULL")
    self.y.x("UPDATE attempts SET state='submitting', error=NULL, finished=NULL")
    self.y.look_jobs_at[j["id"]] = 0
    self.y.jobs_in = real
    self.go(2)
    [j] = self.jobs_()
    self.assertEqual((j["state"], j["job"]), ("queued", str(self.jobs())))
    self.assertEqual({a["state"] for a in self.attempts()}, {"queued"})

  def test_cut_off_before_it_went_in_submitted_anew_elsewhere(self):
    self.dp()
    self.collect(only_next=True)
    m = self.y.machine("local")
    real = type(m).sh

    def sh(self_, script, *a, **kw):
      if "sbatch --parsable" in script:
        raise OSError("connection lost")
      return real(self_, script, *a, **kw)
    before = self.jobs()
    with mock.patch.object(type(m), "sh", sh):
      self.go()
    [j] = self.jobs_()
    self.assertEqual((j["state"], j["job"]), ("waiting", None))  # (looked at: not there, claimed; anew)
    self.assertEqual({a["reason"] for a in self.attempts()}, {"submitted anew: connection lost"})
    self.go(2)
    [j] = self.jobs_()
    self.assertEqual(j["state"], "queued")
    self.assertTrue(j["dir"].endswith(f"/jobs/j{j['id']}.2"), j["dir"])
    self.assertEqual(self.jobs(), before + 1)
    self.done()

  def test_shell_launcher_jobs_one_after_another(self):
    self.shell_machine()
    self.dp()
    self.collect()
    self.go(2)
    first, arr = self.jobs_()
    self.assertTrue(first["job"].startswith("shell"))
    self.sb.wait_for(lambda: all(self.step_of(self.y.one("SELECT * FROM attempts WHERE id=?", (a["id"],))) for a in self.attempts()), 60, every=0.2)
    at = {(a["slug"], a["rep"]): self.step_of(a) for a in self.attempts()}
    self.assertEqual({x["state"] for x in at.values()}, {"completed"})
    self.assertLessEqual(max(at[(s, r)]["finished"] for s in ("step=a_n=1", "step=a_n=2") for r in (1, 2)), min(at[(s, 3)]["started"] for s in ("step=a_n=1", "step=a_n=2")))

  def test_a_study_of_runs_is_not_collected(self):
    self.sb.add_study("runs_x", 'name = "runs_x"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n[axes]\nn = [1]\n')
    with self.assertRaises(ValueError) as e:
      self.y.collect_study("runs_x")
    self.assertIn("a study of runs", str(e.exception))

  def test_cli_collect(self):
    import argparse
    import contextlib
    import io
    from shipyard.cli import points
    self.dp()
    args = argparse.Namespace(study=self.name, note="check", next=True, detach=True, attempt=None, point=None, on=None, collect=None, state=None, values=None)
    out, err = io.StringIO(), io.StringIO()
    with mock.patch("shipyard.cli.study.study_in_background") as bg, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
      self.assertEqual(points.cmd_points_collect(self.y, args), 0)
    bg.assert_called_once()
    self.assertIn("not verified: local%default (not verified)", err.getvalue())  # (its step scripts: verify first, it went in anyway)
    self.assertIn("Run 2 repeats of 2 data points", out.getvalue())
    self.assertIn("→ #", out.getvalue())
    self.assertEqual(len(self.attempts()), 2)
    r = self.sb.cli("study", "run", self.name, "--point", "nope", "-d", check=False)
    self.assertIn(f"{self.name}: no data point nope", r.stderr)  # (not one of the study: said, not nothing collected)
    self.assertEqual(r.returncode, 2)

if __name__ == "__main__":
  unittest.main()
