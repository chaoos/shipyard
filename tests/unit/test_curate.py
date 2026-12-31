"""Curating a study of data points (runs/curate.py, docs/plan/40-data-points.md §4) with the fake Slurm: Rerun (a failed
warm-up's data point collected after all; a collected repeat replaced once its new attempt is), N more, Count / Don't count
(an attempt, a Run), Accept as current, Cancel (waiting, queued, a whole job, a running step), Delete, Never run, an
attempt's errors and history."""

import csv
import io

from tests.unit.test_attcopy import OUT, AttemptCase

N1, N2 = "step=a_n=1", "step=a_n=2"


class CurateCase(AttemptCase):
  """What its repeats are now, an attempt of one, the results."""

  def states(self):
    rs = self.y.repeat_states(self.y.study(self.name))
    return {(o["point"]["slug"], x["rep"]): x["state"] for o in rs["points"].values() for x in o["slots"]}

  def slot(self, slug, rep):
    rs = self.y.repeat_states(self.y.study(self.name))
    return next(x for o in rs["points"].values() if o["point"]["slug"] == slug for x in o["slots"] if x["rep"] == rep)

  def att(self, slug, rep, last=True):
    xs = [a for a in self.attempts() if a["slug"] == slug and a["rep"] == rep]
    return xs[-1] if last else xs[0]

  def rows(self):
    s = self.y.study(self.name)
    return list(csv.DictReader(io.StringIO(s.results.read_text()))) if s.results.exists() else []

  def again(self, n=2):
    self.go(n)
    self.follow()
    self.copied()


class CurateTest(CurateCase):
  def test_rerun_after_a_failed_warm_up_collects_its_data_point(self):
    self.run_all(bad=True)
    self.assertEqual([self.states()[(N2, r)] for r in (1, 2, 3)], ["failed", "not run", "not run"])
    (self.sb.root / "studies" / self.name / "bad").unlink()
    r = self.y.rerun(self.name, {"points": [N2]}, note="again")
    self.assertEqual(r["attempts"], 3)
    self.again()
    self.assertEqual(set(self.states().values()), {"collected"})
    self.assertEqual(len(self.rows()), 6)
    self.assertEqual(self.y.one("SELECT note FROM batches WHERE id=?", (r["batch"],))["note"], "again")

  def test_rerun_of_a_collected_repeat_replaces_it_once_its_new_attempt_is(self):
    self.run_all()
    old = self.att(N1, 2)
    with self.assertRaisesRegex(ValueError, f"attempt #{old['id']} not of the data points chosen"):
      self.y.rerun(self.name, {"attempts": [old["id"]], "points": [N2]})
    with self.assertRaisesRegex(ValueError, "attempt #99999 of no data point of the study"):
      self.y.rerun(self.name, {"attempts": [99999]})
    r = self.y.rerun(self.name, {"attempts": [old["id"]]})
    self.assertEqual(r["attempts"], 1)
    new = self.att(N1, 2)
    self.assertEqual(new["replaces"], old["id"])
    x = self.slot(N1, 2)
    self.assertEqual((x["state"], x["attempt"]), ("collected", old["id"]))  # (it counts still)
    self.assertTrue(x["why"].endswith("(a rerun)"))
    with self.assertRaisesRegex(ValueError, "no repeat chosen"):  # (under way: not again)
      self.y.rerun(self.name, {"attempts": [new["id"]], "states": ["queued", "running"]})
    self.again()
    x = self.slot(N1, 2)
    self.assertEqual((x["state"], x["attempt"], x["attempts"]), ("collected", new["id"], [old["id"], new["id"]]))
    self.assertEqual({r["attempt"] for r in self.rows() if r["n"] == "1" and r["repeat"] == "2"}, {str(new["id"])})

  def test_more_slots_of_the_data_points_chosen(self):
    self.run_all()
    with self.assertRaisesRegex(ValueError, "how many"):
      self.y.more(self.name, {"points": [N1]}, 0)
    r = self.y.more(self.name, {"points": [N1]}, 2)
    self.assertEqual(r["attempts"], 2)
    self.assertEqual(sorted(a["rep"] for a in self.attempts() if a["state"] != "completed"), [4, 5])
    self.again()
    st = self.states()
    self.assertEqual((st[(N1, 4)], st[(N1, 5)], (N2, 4) in st), ("collected", "collected", False))
    self.assertEqual(sorted(r["repeat"] for r in self.rows() if r["n"] == "1"), ["1", "2", "3", "4", "5"])

  def test_dont_count_an_attempt_then_count_it(self):
    self.run_all()
    a = self.att(N1, 2)
    self.assertEqual(self.y.count_attempts(self.name, [a["id"]], off=True), 1)
    x = self.slot(N1, 2)
    self.assertEqual((x["state"], x["why"]), ("to do", f"#{a['id']} not to count"))
    self.assertEqual(len(self.rows()), 5)
    self.y.count_attempts(self.name, [a["id"]])
    self.assertEqual(self.slot(N1, 2)["state"], "collected")
    self.assertEqual(len(self.rows()), 6)
    self.assertEqual([h["what"] for h in self.y.attempt_history(self.name, a["id"])][-2:], ["not to count", "to count"])
    with self.assertRaisesRegex(ValueError, "no attempt #99999"):
      self.y.count_attempts(self.name, [99999])

  def test_a_collect_not_to_count_but_an_attempt_of_it(self):
    self.run_all()
    bid = self.jobs_()[0]["batch"]
    self.y.count_collect(self.name, bid, off=True)
    self.assertEqual(set(self.states().values()), {"to do"})
    a = self.att(N2, 3)
    self.y.count_attempts(self.name, [a["id"]])
    self.assertEqual([k for k, v in self.states().items() if v == "collected"], [(N2, 3)])
    self.y.set_batch(self.name, bid, counts=True)  # (as study batches --count, the page)
    self.assertEqual(set(self.states().values()), {"collected"})
    self.assertIsNone(self.att(N2, 3)["do_count"])  # (as its Run now: a Don't count of it is for all of them)
    self.y.set_batch(self.name, bid, counts=False)
    self.assertEqual(set(self.states().values()), {"to do"})
    with self.assertRaisesRegex(ValueError, "no Run #99999"):
      self.y.count_collect(self.name, 99999)

  def test_accept_as_current_what_changed(self):
    self.run_all()
    f = self.sb.studies / self.name / "study.toml"
    f.write_text(f.read_text().replace("echo data > out.txt;", "echo data > out.txt; true;"))
    self.assertEqual(set(self.states().values()), {"outdated"})
    self.assertEqual(self.y.accept_attempts(self.name, {"points": [N1]}), 3)
    st = self.states()
    self.assertEqual(({st[(N1, r)] for r in (1, 2, 3)}, {st[(N2, r)] for r in (1, 2, 3)}), ({"collected"}, {"outdated"}))
    self.assertEqual({r["current"] for r in self.rows()}, {"accepted"})
    self.y.accept_attempts(self.name, {"points": [N1]}, undo=True)
    self.assertEqual(set(self.states().values()), {"outdated"})

  def test_cancel_waiting_ones_at_once_their_job_too_if_it_has_none_left(self):
    self.dp()
    self.collect()
    r = self.y.cancel_attempts(self.name, {"points": [N1]})
    self.assertEqual(r["cancelled"], 3)
    self.assertEqual({self.states()[(N1, k)] for k in (1, 2, 3)}, {"not run"})
    self.assertEqual(self.slot(N1, 1)["why"], "cancelled by you")
    self.again()
    self.assertEqual({self.states()[(N2, k)] for k in (1, 2, 3)}, {"collected"})
    self.assertEqual({a["state"] for a in self.attempts() if a["slug"] == N1}, {"cancelled"})
    self.assertEqual(self.y.cancel_attempts(self.name, {}), {"cancelled": 0, "jobs": 0})  # (none under way)

  def test_cancel_queued_ones_their_steps_skipped_a_job_left_with_none_cancelled(self):
    self.dp()
    (self.slurm / "gate").touch()
    try:
      self.collect()
      self.go(2)
      self.assertEqual({a["state"] for a in self.attempts()}, {"queued"})
      first, arr = self.jobs_()
      r = self.y.cancel_attempts(self.name, {"points": [N2]})
      self.assertEqual((r["cancelled"], r["jobs"]), (3, 0))
      self.assertEqual([(e["what"], e["text"]) for e in self.y.q("SELECT what, text FROM job_events WHERE job=? AND what='cancel asked'", (first["id"],))],
                       [("cancel asked", "of 2 attempts")])  # (its history: N2's warm-up and r1)
      r = self.y.cancel_attempts(self.name, {"points": [N1], "states": ["queued"], "attempts": [a["id"] for a in self.attempts() if a["job"] == arr["id"] and a["slug"] == N1]})
      self.assertEqual((r["cancelled"], r["jobs"]), (1, 1))  # (the array's last task: none left)
      last = next(j for j in self.jobs_() if j["array"] == arr["id"] and j["id"] != first["id"] and j["state"] == "cancelled")
      self.assertEqual(last["reason"], "cancelled by you")  # (pending, scancel'd: cancelled at once)
    finally:
      (self.slurm / "gate").unlink()
    self.done()
    self.follow()
    self.copied()
    st = self.states()
    self.assertEqual(([st[(N1, k)] for k in (1, 2, 3)], {st[(N2, k)] for k in (1, 2, 3)}), (["collected", "collected", "not run"], {"not run"}))
    self.assertEqual(self.step_of(self.att(N2, 1))["state"], "cancelled")
    self.assertEqual({j["state"] for j in self.jobs_() if j["array"] == arr["id"] and j["id"] != first["id"]}, {"cancelled"})

  def running_slowly(self, **collect):
    """A study whose steps run until its study_dir/slow goes, collected and its first attempt running: that file."""
    slow = OUT.replace("echo data > out.txt;", "echo data > out.txt; while [ -e {{study_dir}}/slow ]; do sleep 0.1; done;")
    self.name = self.id().rpartition(".")[2]
    self.sb.add_study(self.name, slow.format(name=self.name))
    d = self.sb.root / "studies" / self.name
    d.mkdir(parents=True, exist_ok=True)
    (d / "slow").touch()
    self.collect(**collect)
    self.go(2)

    def running():
      for t in self.y.poll_jobs(force_study=self.name):
        t.join(60)
      return self.attempts()[0]["state"] == "running"
    self.sb.wait_for(running, 30, every=0.2)
    return d / "slow"

  def steps_cancelled(self, job):
    """The steps of job scancel'd (the fake Slurm's file: of every test of the class)."""
    f = self.slurm / "scancelled_steps"
    return [x for x in (f.read_text().split() if f.exists() else []) if x.startswith(f"{job}.")]

  def test_cancel_a_running_step_its_job_with_none_left_itself(self):
    slow = self.running_slowly(only_next=True, points=[N1])
    try:
      a = self.attempts()[0]
      self.assertEqual(self.y.cancel_attempts(self.name, {"attempts": [a["id"]]}), {"cancelled": 1, "jobs": 1})
      job = self.jobs_()[0]["job"]
      self.assertTrue((self.slurm / f"done_{job}").exists())  # (the job scancel'd, not its step)
      self.assertEqual(self.steps_cancelled(job), [])
    finally:
      slow.unlink()

  def test_cancel_a_running_step_of_a_job_with_others_left(self):
    slow = self.running_slowly(points=[N1])  # (its first job: the warm-up, its r1 after it; the array after that)
    try:
      first = self.jobs_()[0]
      warm, r1 = [a for a in self.attempts() if a["job"] == first["id"]]
      self.assertEqual(self.y.cancel_attempts(self.name, {"attempts": [warm["id"]]}), {"cancelled": 1, "jobs": 0})
      self.assertEqual(self.steps_cancelled(first["job"]), [f"{first['job']}.0"])  # (its step only: r1 left)
      self.assertFalse((self.slurm / f"done_{first['job']}").exists())
    finally:
      slow.unlink()

  def test_cancel_the_rest_of_a_job_one_of_whose_attempts_ended_the_job_itself(self):
    """(Job 818723: its first attempt had run out of its time; the others cancelled, the job ran on, step by step.)"""
    slow = self.running_slowly(points=[N1])
    try:
      first = self.jobs_()[0]
      warm, r1 = [a for a in self.attempts() if a["job"] == first["id"]]
      self.y.x("UPDATE attempts SET state='timeout' WHERE id=?", (warm["id"],))  # (it ended: not one left under way)
      self.assertEqual(self.y.cancel_attempts(self.name, {"attempts": [r1["id"]]}), {"cancelled": 1, "jobs": 1})
      self.assertTrue((self.slurm / f"done_{first['job']}").exists())
    finally:
      slow.unlink()

  def test_delete_files_here_and_there(self):
    s = self.run_all()
    n2 = [a for a in self.attempts() if a["slug"] == N2]
    r = self.y.delete_attempts(self.name, {"points": [N2]})
    self.assertEqual(r, {"deleted": 3, "kept": 0})
    self.assertFalse(any(self.y.attempt_local(s, a).exists() for a in n2))
    self.assertTrue(all((self.sb.root / a["dir"].removeprefix(str(self.sb.root) + "/")).exists() for a in n2))  # (there: kept)
    self.assertEqual({self.states()[(N2, k)] for k in (1, 2, 3)}, {"to do"})
    self.assertFalse(self.y.q("SELECT 1 FROM attempt_events WHERE attempt=?", (n2[0]["id"],)))
    n1 = [a for a in self.attempts() if a["slug"] == N1]
    self.y.delete_attempts(self.name, {"points": [N1]}, there=True)
    self.assertFalse(any((self.sb.root / a["dir"].removeprefix(str(self.sb.root) + "/")).exists() for a in n1))
    self.assertEqual(self.rows(), [])
    self.assertEqual(self.jobs_(), [])

  def test_never_run_the_data_points_chosen(self):
    self.dp()
    out = self.y.never_points(self.name, {"points": [N2]}, why="too big")
    self.assertEqual(out["catches"], 1)
    self.assertIn('n == 2"\nwhy = "too big"', (self.sb.studies / self.name / "study.toml").read_text())
    st = self.states()
    self.assertEqual(({st[(N1, k)] for k in (1, 2, 3)}, {st[(N2, k)] for k in (1, 2, 3)}), ({"to do"}, {"never run"}))

  def test_errors_and_history_of_an_attempt(self):
    self.run_all(bad=True)
    a = self.att(N2, 1)
    e = self.y.attempt_errors(self.name, a["id"])
    self.assertEqual((e["state"], e["exit"]), ("failed", "3:0"))
    self.assertTrue(e["stderr"].startswith("boom"))
    self.y.x("UPDATE attempts SET problems=? WHERE id=?", ('["t: no match in out", "collect: not copied back: x"]', a["id"]))
    self.assertEqual(self.y.attempt_errors(self.name, a["id"])["problems"], ["collect: not copied back: x"])  # (a value not found: its failure says why)
    whats = [h["what"] for h in self.y.attempt_history(self.name, a["id"])]
    self.assertEqual((whats[0], whats[-1]), ("asked", "copied back"))
    self.assertIn("failed", whats)

  def test_only_of_a_study_of_data_points(self):
    self.sb.add_study("plain")
    with self.assertRaisesRegex(ValueError, "a study of runs"):
      self.y.rerun("plain", {})


class CurateCliTest(CurateCase):
  """shipyard study … of a study of data points (cli/points.py): the commands of runs dispatch to them."""

  def sh(self, *args, check=True):
    return self.sb.cli("study", *args, check=check)

  def test_status_points_jobs_batches(self):
    self.run_all(bad=True)
    out = self.sh("status", self.name).stdout
    self.assertIn(f"{self.name}: 3 collected, 1 failed, 2 not run", out)
    self.assertIn(f"{N1}  ✓ 3 of 3", out)
    self.assertRegex(out, rf"{N2}  w1 failed \(exit 3\) #\d+ · r1 not run \(not run: the warm-up failed \(exit 3\)\) #\d+ · r2 not run")
    out = self.sh("points", self.name, "--state", "failed").stdout.splitlines()
    self.assertEqual(len(out), 1)
    self.assertIn(f"{N2}  w1 failed", out[0])
    self.assertNotIn("(also", out[0])  # (its one attempt shown: none else)
    out = self.sh("jobs", self.name).stdout.splitlines()
    self.assertEqual(len(out), 2)
    self.assertRegex(out[0], r"^j\d+  #\d+  .*  warm  \d+  completed  4 attempts$")
    bid = self.jobs_()[0]["batch"]
    self.assertRegex(self.sh("batches", self.name).stdout, rf"^#{bid} · Run · 6 attempts: ")
    self.sh("batches", self.name, "--dont-count", str(bid))
    out = self.sh("status", self.name).stdout
    self.assertIn(": 1 failed, 2 not run, 3 to do", out)
    self.assertRegex(out, rf"{N1}  w1 to do \(#\d+ of a Run that is not to count\) · r1")

  def test_history_errors_log_of_an_attempt(self):
    self.run_all(bad=True)
    a = self.att(N2, 1)
    out = self.sh("errors", self.name, N2, "--rep", "0", check=False)
    self.assertNotEqual(out.returncode, 0)  # (r0: none; w1 by its id)
    out = self.sh("errors", self.name, f"#{a['id']}").stdout
    self.assertIn(f"{N2} w1 (attempt #{a['id']}): failed (exit 3)", out)
    self.assertIn("boom", out)
    self.assertIn("copied back", self.sh("history", self.name, str(a["id"])).stdout)
    r = self.sh("log", self.name, N1, "--rep", "2")
    self.assertIn("t=17", r.stdout)
    self.assertIn(f"{N1} r2 (attempt #{self.att(N1, 3)['id']})", r.stdout)
    r = self.sh("history", self.name, N1, check=False)
    self.assertIn("3 repeats", r.stderr + r.stdout)

  def test_count_accept_fetch(self):
    self.run_all()
    a = self.att(N1, 2)
    self.assertIn(f"#{a['id']}: not to count", self.sh("dont-count", self.name, str(a["id"])).stdout)
    self.assertIn(f"#{a['id']}: counts", self.sh("count", self.name, str(a["id"])).stdout)
    self.assertIn("None of them is outdated: nothing to accept.", self.sh("accept", self.name, "--attempt", str(a["id"])).stdout)
    self.assertIn("No files missing.", self.sh("fetch", self.name, "--look").stdout)
    (self.y.attempt_local(self.y.study(self.name), a) / "out.txt").unlink()
    self.assertRegex(self.sh("fetch", self.name, "--look").stdout, rf"#{a['id']} .*step=a_n=1\n  data: removed here since → there: ")
    self.assertIn("1 of 1 attempt with files missing has them all now", self.sh("fetch", self.name).stdout)

  def test_rerun_more_cancel_delete_never_reset(self):
    self.run_all()
    (self.slurm / "gate").touch()  # (their jobs pending until cancelled)
    try:
      out = self.sh("rerun", self.name, "--point", N1, "--note", "x").stdout
      self.assertRegex(out, r"(?s)→ #\d+: 3 attempts in 2 jobs.*\nsubmitted: 3 queued")
      self.assertIn("3 attempts cancelled, 2 jobs", self.sh("cancel", self.name, N1).stdout)
      # (the command line built the code anew, its environment other than the made-up build's: N2 outdated, a warm-up first)
      self.assertIn("submitted: 2 queued", self.sh("more", self.name, "--point", N2, "-n", "1").stdout)
      self.assertIn("2 attempts cancelled, 1 jobs", self.sh("cancel", self.name, "--on", "local").stdout)
    finally:
      (self.slurm / "gate").unlink()
    self.done()
    self.assertIn("never run: 1 data point (local%default step=a_n=2)", self.sh("never", self.name, "--point", N2, "--why", "big").stdout)
    self.assertIn("deleted", self.sh("reset", self.name, N1, "--rep", "1").stdout)
    out = self.sh("delete", self.name, "--point", N1, "--state", "not run", "-y").stdout
    self.assertIn("4 deleted", out)  # (r1: its attempt that counted deleted; r2, r3 outdated by the build: the rerun's cancelled ones, not run)
