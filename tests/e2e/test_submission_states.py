"""A run's way in and out: submitting (its reason the step the submission is at: the snapshot of its build, another
submission making it, sbatch), cleared once pending; pending (the fake Slurm's pend) and running (hold); cancelled
pending, running and while it was submitted (it stays cancelled, the task it got cancelled); a job that fails; the run
view showing these states.

The steps are slowed down by gates: a cp and an sbatch first in the server's PATH that wait while a file of the gate
is there (cp only when it copies into a snapshot), so a run stays at a step as long as the test wants."""

import contextlib
import re
import shutil
import sqlite3
import stat
import unittest
from pathlib import Path

from tests.e2e.base import PageTest, ServerTest, expect
from tests.support import FAKESLURM, DEMO_JOB

TARGET = "local%default"
FINAL = ("completed", "failed", "cancelled", "lost", "timeout", "oom", "node_fail", "preempted")

# a job that fails: the program runs, then it says why and exits 3
FAIL_JOB = DEMO_JOB + 'echo "error: the demo exploded at n={n}" >&2\nexit 3\n'

# what a submission says it does (the runs' reason while submitting), as submit_group and snapshot_build say it
STEPS = [r"preparing", r"connecting to local", r"snapshot of build \d+: there already",
         r"snapshot of build \d+( again \(incomplete\))?: copying (the install|the build directory \(no install step\))",
         r"waiting for the snapshot of build \d+ \(another submission makes it\)", r"writing the job scripts",
         r"checking the programs are in the build", r"writing the run directories, submitting \(sbatch\)"]

# the order of the steps (the snapshot's: waiting for it, then there already or copying)
RANK = [0, 1, 2, 2, 2, 3, 4, 5]
SBATCH_STEP = STEPS[-1]


def step_rank(reason):
  """The place of a submission's step (None: not one)."""
  return next((RANK[i] for i, p in enumerate(STEPS) if re.fullmatch(p, reason or "")), None)


GATED = """\
#!/bin/bash
# (tests: counted in $G/call.{name}.*; waits while $G/{name} is there{only}; then the real {name})
G={gates}
{check}mktemp "$G/call.{name}.XXXXXX" >/dev/null
if [ -e "$G/{name}" ]; then
  mktemp "$G/at.{name}.XXXXXX" >/dev/null
  i=0; while [ -e "$G/{name}" ] && [ $i -lt 2400 ]; do sleep 0.05; i=$((i+1)); done
fi
{run}
"""


def install_gates(sb):
  """cp and sbatch first in the PATH of the sandbox's shipyard (the server): each waits while its gate is closed."""
  gates, wrap = sb.tmp / "gates", sb.tmp / "wrap"
  gates.mkdir()
  wrap.mkdir()
  cp, flock = shutil.which("cp"), shutil.which("flock")
  scripts = {
    # (only a copy into a snapshot: the build, git and the copy back go on)
    "cp": GATED.format(name="cp", gates=gates, only=" and it copies into a snapshot",
                       check='case "$*" in */snapshots/*) ;; *) exec ' + cp + ' "$@";; esac\n', run=f'exec {cp} "$@"'),
    # (one sbatch at a time: the fake one numbers its jobs from a file; -o: not held by the tasks it starts)
    "sbatch": GATED.format(name="sbatch", gates=gates, only="", check="",
                           run=(f'exec {flock} -o "$G/sbatch.lock" {FAKESLURM}/sbatch "$@"' if flock else f'exec {FAKESLURM}/sbatch "$@"')),
  }
  for name, text in scripts.items():
    p = wrap / name
    p.write_text(text)
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
  env = sb.env

  def gated_env(**extra):
    e = env(**extra)
    e["PATH"] = f"{wrap}:{e['PATH']}"
    return e
  sb.env = gated_env  # (sb.server() starts shipyard serve with it)
  sb.gates = gates


class Runs:
  """Helpers on self.sb (its server running): runs, their states, gates, the fake Slurm."""

  @classmethod
  def build_demo(cls):
    sb = cls.sb
    ids = sb.post("/api/build", {"builds": [{"code": "demo", "machine": TARGET}]})["ids"]
    for i in ids:
      b = sb.wait_for(lambda i=i: (b := sb.get(f"/api/build/{i}"))["state"] not in ("queued", "starting", "running") and b,
                      300, msg=f"build {i}")
      if b["state"] != "done":
        raise AssertionError(f"build {i}: {b['state']}\n{sb.server_log()[-3000:]}")
    return ids[-1]

  def plan(self, study):
    return self.sb.get(f"/api/study/{study}")

  def run_of(self, study, slug):
    """The newest run of point slug on TARGET (None: never submitted)."""
    rs = [r["run"] for r in self.plan(study)["runs"] if r["slug"] == slug and r["target"] == TARGET and r["run"]]
    return max(rs, key=lambda x: x["id"], default=None)

  def wait_run(self, study, slug, cond, timeout=120, msg="", seen=None):
    """Until the run of slug satisfies cond (the machine asked now and then, as ⟳ does); the run. seen: each
    (state, reason) it was in, as it changed."""
    n = [0]

    def look():
      n[0] += 1
      if n[0] % 10 == 0:
        self.sb.post(f"/api/study/{study}/poll")
      x = self.run_of(study, slug)
      if x and seen is not None and (not seen or seen[-1] != (x["state"], x["reason"])):
        seen.append((x["state"], x["reason"]))
      return x if x and cond(x) else None
    return self.sb.wait_for(look, timeout, every=0.1, msg=msg or f"{study} {slug}")

  def wait_final(self, study, slug, timeout=120, seen=None):
    """Until the run has ended and its files are back."""
    return self.wait_run(study, slug, lambda x: x["state"] in FINAL and not x["copying"], timeout,
                         f"{study} {slug}: ended", seen)

  def try_(self, study, slug):
    r = self.sb.post(f"/api/study/{study}/submit", {"mode": "try", "points": [slug], "on": [TARGET]})
    self.assertEqual(r["runs"], 1, r)
    return r

  def cancel(self, study, **body):
    return self.sb.post(f"/api/study/{study}/cancel", body)["cancelled"]

  # the gates and the fake Slurm
  def close_gate(self, name):
    (self.sb.gates / name).touch()
    self.addCleanup(self.open_gate, name)

  def open_gate(self, name):
    (self.sb.gates / name).unlink(missing_ok=True)

  def at_gate(self, name) -> int:
    """How many calls of name waited at its gate so far."""
    return len(list(self.sb.gates.glob(f"at.{name}.*")))

  def calls(self, name) -> int:
    """How many calls of name there were (cp: those into a snapshot), gate closed or not."""
    return len(list(self.sb.gates.glob(f"call.{name}.*")))

  def slurm_flag(self, flag):
    """The fake Slurm's pend or hold, until the test ends."""
    (self.sb.slurm / flag).touch()
    self.addCleanup(lambda: (self.sb.slurm / flag).unlink(missing_ok=True))

  def cancel_at_end(self, study):
    """At the end of the test (after the gates are open again): whatever of study is still under way, cancelled;
    no task of the fake Slurm left running (held tasks never end by themselves)."""
    def end():
      for g in ("cp", "sbatch"):
        self.open_gate(g)
      self.sb.post(f"/api/study/{study}/cancel", {})
      self.sb.wait_for(lambda: not [f for f in self.sb.slurm.glob("run_*") if "RUNNING" in f.read_text()], 60,
                       msg="held tasks left running")
    self.addCleanup(end)

  def sbatch_jobs(self) -> int:
    """The last job number the fake sbatch gave (0: none yet)."""
    try:
      return int((self.sb.slurm / "next").read_text())
    except (OSError, ValueError):  # (none yet, or read while sbatch writes it)
      return 0

  def task_file(self, kind, task) -> str | None:
    f = self.sb.slurm / f"{kind}_{task}"
    return f.read_text() if f.exists() else None


class SubmissionApiTest(Runs, ServerTest):
  """The states of runs as GET /api/study/NAME has them, through the submission and the fake Slurm."""

  @classmethod
  def prepare(cls, sb):
    install_gates(sb)
    for name in ("snapa", "snapb", "sdone", "scanc", "sanew", "spend", "shold", "scsnap", "sthere"):
      sb.add_study(name)
    sb.add_study("sfail", script=FAIL_JOB)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.build_id = cls.build_demo()
    except BaseException:
      cls.tearDownClass()
      raise

  def test_a_snapshot_step_and_another_submission_waiting(self):
    """While the snapshot of its build is copied the run says so; a run of another study of the same build waits for
    it (said); once made, both go in with the one snapshot, their reasons cleared."""
    snap = self.sb.root / "snapshots" / f"b{self.build_id}"
    if snap.exists():  # (the first submission of the build makes it: as if this one were)
      shutil.rmtree(snap)
    copies = self.calls("cp")
    self.close_gate("cp")
    self.cancel_at_end("snapa")
    self.cancel_at_end("snapb")
    self.try_("snapa", "n=1")
    a = self.wait_run("snapa", "n=1", lambda x: x["state"] == "submitting" and "copying" in (x["reason"] or ""),
                      timeout=60, msg="snapa: copying the snapshot")
    self.assertEqual(step_rank(a["reason"]), 2, a["reason"])
    self.assertRegex(a["reason"], rf"\bbuild {self.build_id}\b.*copying the install")
    self.assertEqual(a["build"], self.build_id)
    self.assertIsNotNone(a["submitted"])
    self.assertIsNone(a["job"], "not submitted to Slurm yet")
    self.sb.wait_for(lambda: self.at_gate("cp"), 30, msg="cp at its gate")

    self.try_("snapb", "n=2")
    b = self.wait_run("snapb", "n=2", lambda x: x["state"] == "submitting" and "waiting" in (x["reason"] or ""),
                      timeout=60, msg="snapb: waiting for the snapshot")
    self.assertEqual(step_rank(b["reason"]), 2, b["reason"])
    self.assertRegex(b["reason"], rf"^waiting for the snapshot of build {self.build_id}\b")
    self.assertEqual(self.run_of("snapa", "n=1")["state"], "submitting", "still at the snapshot")
    self.assertFalse((snap / "manifest.json").exists())

    self.open_gate("cp")
    a, b = self.wait_final("snapa", "n=1"), self.wait_final("snapb", "n=2")
    for x in (a, b):
      self.assertEqual(x["state"], "completed", (x, self.sb.server_log()[-3000:]))
      self.assertIsNone(x["reason"], "no submission step left once it went in")
      self.assertEqual(x["build"], self.build_id)
    self.assertTrue((snap / "manifest.json").is_file())
    self.assertTrue((snap / "prefix" / "bin" / "demo").is_file())
    left = [p.name for p in snap.parent.iterdir() if p.name != snap.name and p.name.startswith(snap.name + ".")]
    self.assertEqual(left, [], "nothing of a snapshot in the making left")
    self.assertEqual(self.at_gate("cp"), 1, "one copy held at the gate")
    self.assertEqual(self.calls("cp") - copies, 1, "the snapshot copied once (the other submission waited for it, then took it)")

  def test_b_steps_in_order_then_reason_cleared(self):
    """A run goes submitting (its reason each a step of the submission, in their order, up to sbatch), then
    pending/running (no step left), then completed with no reason; queued before submitted."""
    self.cancel_at_end("sdone")
    self.close_gate("sbatch")  # (so the steps up to sbatch are surely seen, however fast they go)
    seen = []
    self.try_("sdone", "n=1")
    self.wait_run("sdone", "n=1", lambda x: x["state"] == "submitting" and x["reason"] and "sbatch" in x["reason"],
                  timeout=60, seen=seen, msg="sdone: at sbatch")
    self.open_gate("sbatch")
    x = self.wait_final("sdone", "n=1", seen=seen)
    self.assertEqual(x["state"], "completed", (seen, self.sb.server_log()[-3000:]))
    self.assertIsNone(x["reason"])
    self.assertRegex(x["job"], r"^\d+_0$")
    self.assertLessEqual(x["queued"], x["submitted"])
    states = [st for st, _ in seen]
    order = ["waiting", "submitting", "pending", "running", "completed"]
    self.assertTrue(set(states) <= set(order), seen)
    self.assertEqual([order.index(st) for st in states], sorted(order.index(st) for st in states), seen)
    steps = [reason for st, reason in seen if st == "submitting"]
    ranks = [step_rank(reason) for reason in steps]
    self.assertNotIn(None, ranks, f"not a step of a submission: {steps}")
    self.assertEqual(ranks, sorted(ranks), f"steps out of order: {steps}")
    self.assertRegex(steps[-1], SBATCH_STEP, "the last step: sbatch")
    for state, reason in seen:
      if state in ("running", "completed"):
        self.assertIsNone(reason, seen)
      elif state == "pending":
        self.assertIsNone(step_rank(reason), f"a submission step left on it: {seen}")

  def test_c_cancelled_while_submitted_stays_cancelled(self):
    """Cancelled while its submission is at sbatch: cancelled at once (before it was submitted); the submission goes
    on and gets a task, which it cancels; the run stays cancelled, with no job."""
    self.cancel_at_end("scanc")
    self.close_gate("sbatch")
    self.try_("scanc", "n=1")
    x = self.wait_run("scanc", "n=1", lambda x: x["state"] == "submitting" and "sbatch" in (x["reason"] or ""),
                      timeout=60, msg="scanc: at sbatch")
    self.assertEqual(x["reason"], "writing the run directories, submitting (sbatch)")
    self.sb.wait_for(lambda: self.at_gate("sbatch"), 30, msg="sbatch at its gate")
    before = self.sbatch_jobs()

    self.assertEqual(self.cancel("scanc", points=["n=1"]), 1)
    x = self.run_of("scanc", "n=1")
    self.assertEqual(x["state"], "cancelled")
    self.assertEqual(x["error"], "cancelled before it was submitted")

    self.slurm_flag("hold")  # (the task it gets stays running until cancelled: not run to its end first)
    self.open_gate("sbatch")
    job = self.sb.wait_for(lambda: self.sbatch_jobs() > before and self.sbatch_jobs(), 60, msg="sbatch went on")
    done = self.sb.wait_for(lambda: self.task_file("done", f"{job}_0"), 60, msg="its task cancelled")
    self.assertIn("CANCELLED", done)
    self.assertIsNone(self.task_file("run", f"{job}_0"), "no longer in the queue")
    self.sb.post("/api/study/scanc/poll")
    x = self.run_of("scanc", "n=1")
    self.assertEqual((x["state"], x["attempt"], x["job"]), ("cancelled", 1, None), x)
    self.assertEqual(self.plan("scanc")["counts"], {"cancelled": 1, "new": 2})

  def test_d_tried_anew_while_submitted_then_cancelled_running(self):
    """Cancelled and tried anew while its first submission is at sbatch: two runs, each with its own sbatch; the first
    one's task cancelled, the second goes on. Running (hold), it is cancelled with scancel (and the mark in
    its directory)."""
    self.cancel_at_end("sanew")
    self.close_gate("sbatch")
    at = self.at_gate("sbatch")
    self.try_("sanew", "n=2")
    self.wait_run("sanew", "n=2", lambda x: x["state"] == "submitting" and "sbatch" in (x["reason"] or ""),
                  timeout=60, msg="sanew: at sbatch")
    self.sb.wait_for(lambda: self.at_gate("sbatch") == at + 1, 30, msg="the first sbatch at its gate")
    first = self.run_of("sanew", "n=2")
    self.assertEqual(self.cancel("sanew", points=["n=2"]), 1)
    self.try_("sanew", "n=2")
    y = self.wait_run("sanew", "n=2", lambda x: x["id"] > first["id"] and x["state"] == "submitting" and "sbatch" in (x["reason"] or ""),
                      timeout=60, msg="sanew: the new run at sbatch")
    self.sb.wait_for(lambda: self.at_gate("sbatch") == at + 2, 30, msg="the second sbatch at its gate")
    before = self.sbatch_jobs()

    self.slurm_flag("hold")
    self.open_gate("sbatch")
    x = self.wait_run("sanew", "n=2", lambda x: x["state"] == "running", timeout=60, msg="sanew: running")
    self.sb.wait_for(lambda: self.sbatch_jobs() == before + 2, 60, msg="both sbatch went on")
    jobs = {f"{before + 1}_0", f"{before + 2}_0"}
    self.assertIn(x["job"], jobs)
    self.assertEqual(x["id"], y["id"])
    old = (jobs - {x["job"]}).pop()
    done = self.sb.wait_for(lambda: self.task_file("done", old), 60, msg="the first submission's task cancelled")
    self.assertIn("CANCELLED", done)
    self.assertIsNone(self.task_file("run", old))
    self.assertIn("RUNNING", self.task_file("run", x["job"]), "the new run's task: still running")
    self.assertEqual(x["nodelist"], "fakenode")
    self.assertIsNotNone(x["started"])
    self.assertIsNone(x["reason"])

    self.assertEqual(self.cancel("sanew", points=["n=2"]), 1)
    x = self.wait_final("sanew", "n=2", timeout=60)
    self.assertEqual(x["state"], "cancelled")
    self.assertIn("CANCELLED", self.task_file("done", x["job"]))
    self.assertIsNone(self.task_file("run", x["job"]))
    self.assertTrue((Path(x["run_dir"]) / "shipyard.cancel").exists(), "the mark of a cancel in its directory")

  def test_e_pending_runs_cancelled_one_then_the_rest(self):
    """Runs kept pending: pending with squeue's reason, one array; a cancel of one point cancels only it (its
    task out of the queue); then the rest."""
    self.slurm_flag("pend")
    self.cancel_at_end("spend")
    r = self.sb.post("/api/study/spend/submit", {"mode": "fill"})
    self.assertEqual(r["runs"], 2, r)
    p1 = self.wait_run("spend", "n=1", lambda x: x["state"] == "pending" and x["reason"], msg="n=1 pending")
    p2 = self.wait_run("spend", "n=2", lambda x: x["state"] == "pending" and x["reason"], msg="n=2 pending")
    for x in (p1, p2):
      self.assertEqual(x["reason"], "Priority", "the reason squeue gives")
      self.assertIsNone(x["started"])
      self.assertIsNone(x["est_start"], "squeue's N/A: no start time")
      self.assertIn("PENDING", self.task_file("run", x["job"]))
    self.assertEqual(p1["array"], p2["array"], "one array")
    self.assertEqual({p1["job"].split("_")[0]}, {p2["job"].split("_")[0]})
    self.assertEqual(self.cancel("spend", points=["n=1"]), 1)
    x = self.wait_final("spend", "n=1", timeout=60)
    self.assertEqual(x["state"], "cancelled")
    self.assertIsNone(self.task_file("run", p1["job"]))
    self.assertEqual(self.run_of("spend", "n=2")["state"], "pending")
    self.assertIsNotNone(self.task_file("run", p2["job"]))

    self.assertEqual(self.cancel("spend"), 1, "only n=2 was under way")
    x = self.wait_final("spend", "n=2", timeout=60)
    self.assertEqual(x["state"], "cancelled")
    self.assertEqual(self.plan("spend")["counts"].get("cancelled"), 2)
    self.assertEqual(self.cancel("spend"), 0, "nothing under way")

  def test_f_running_run(self):
    """A run kept running (hold): running on its node, started, no reason; its task in the queue; cancelled
    there by scancel."""
    self.slurm_flag("hold")
    self.cancel_at_end("shold")
    r = self.sb.post("/api/study/shold/submit", {"mode": "fill", "points": ["n=1"]})
    self.assertEqual(r["runs"], 1, r)
    x = self.wait_run("shold", "n=1", lambda x: x["state"] == "running", msg="running")
    self.assertEqual(x["nodelist"], "fakenode")
    self.assertIsNotNone(x["started"])
    self.assertIsNone(x["reason"])
    self.assertIsNone(x["finished"])
    self.assertIn("RUNNING", self.task_file("run", x["job"]))
    self.assertIsNone(self.run_of("shold", "n=2"), "only the point asked for")
    self.assertEqual(self.cancel("shold", on=["elsewhere"]), 0, "on another machine: nothing")
    self.assertEqual(self.run_of("shold", "n=1")["state"], "running")
    self.assertEqual(self.cancel("shold"), 1)
    x = self.wait_final("shold", "n=1", timeout=60)
    self.assertEqual(x["state"], "cancelled")
    self.assertIsNotNone(x["finished"])
    self.assertIn("CANCELLED", self.task_file("done", x["job"]))

  def test_g_failed_job(self):
    """A job script that exits 3: failed, its exit code and why (the last line of its stderr)."""
    self.cancel_at_end("sfail")
    self.try_("sfail", "n=1")
    x = self.wait_final("sfail", "n=1")
    self.assertEqual(x["state"], "failed", (x, self.sb.server_log()[-3000:]))
    self.assertEqual(str(x["exit_code"]).split(":")[0], "3")
    self.assertIn("error: the demo exploded at n=1", x["error"])
    self.assertRegex(x["error"], r"\b3\b", "its exit code in why")
    self.assertIsNone(x["reason"])
    self.assertIsNotNone(x["finished"])
    self.assertIn("FAILED", self.task_file("done", x["job"]))
    self.assertEqual(self.plan("sfail")["counts"], {"failed": 1, "new": 2})

  def test_h_cancelled_at_the_snapshot_never_submitted(self):
    """Cancelled while the snapshot of its build is copied: once the snapshot is made the submission stops (no
    sbatch, no run directory); another run of the study submitted after it goes in as usual."""
    snap = self.sb.root / "snapshots" / f"b{self.build_id}"
    if snap.exists():
      shutil.rmtree(snap)
    self.cancel_at_end("scsnap")
    self.close_gate("cp")
    at = self.at_gate("cp")
    self.try_("scsnap", "n=1")
    self.wait_run("scsnap", "n=1", lambda x: x["state"] == "submitting" and "copying" in (x["reason"] or ""),
                  timeout=60, msg="scsnap: copying the snapshot")
    self.sb.wait_for(lambda: self.at_gate("cp") > at, 30, msg="cp at its gate")
    before = self.sbatch_jobs()
    self.assertEqual(self.cancel("scsnap", points=["n=1"]), 1)
    x = self.run_of("scsnap", "n=1")
    self.assertEqual((x["state"], x["job"]), ("cancelled", None), x)

    # (the next submission of the build waits for the snapshot the first one makes: then it goes on alone)
    self.try_("scsnap", "n=2")
    self.wait_run("scsnap", "n=2", lambda x: x["state"] == "submitting" and "waiting" in (x["reason"] or ""),
                  timeout=60, msg="scsnap n=2: waiting for the snapshot")
    self.open_gate("cp")
    y = self.wait_final("scsnap", "n=2")
    self.assertEqual(y["state"], "completed", self.sb.server_log()[-3000:])
    self.assertTrue((snap / "manifest.json").is_file(), "the snapshot made all the same")
    self.assertEqual(self.sbatch_jobs(), before + 1, "one sbatch: n=2's (none for the run cancelled at the snapshot)")
    self.assertEqual(y["job"], f"{before + 1}_0")
    x = self.run_of("scsnap", "n=1")
    self.assertEqual((x["state"], x["attempt"], x["job"], x["run_dir"]), ("cancelled", 1, None, None), x)
    self.assertFalse((Path(y["run_dir"]).parent.parent / "n=1").exists(), "no run directory written for it")


  def test_i_a_directory_there_already(self):
    """The run's directory on the machine is there, a run's that started (another shipyard's of the same root): not
    written into, the submission fails and says so."""
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db:
      nxt = (db.execute("SELECT seq FROM sqlite_sequence WHERE name='runs'").fetchone() or [0])[0] + 1
    d = self.sb.root / "studies" / "sthere" / "runs" / "local@default" / "n=1" / str(nxt)
    d.mkdir(parents=True)
    (d / "shipyard.started").write_text("1\n")
    (d / "stdout").write_text("another's\n")
    self.cancel_at_end("sthere")
    self.try_("sthere", "n=1")
    x = self.wait_final("sthere", "n=1")
    self.assertEqual((x["id"], x["state"], x["job"]), (nxt, "failed", None), x)
    self.assertIn("exists already", x["error"])
    self.assertEqual(sorted(p.name for p in d.iterdir()), ["shipyard.started", "stdout"])
    self.assertEqual((d / "stdout").read_text(), "another's\n")


class SubmissionPageTest(Runs, PageTest):
  """The run view: a run submitting (its step, ticking; the banner), running (at which job step) and cancelled from its view, failed."""

  @classmethod
  def prepare(cls, sb):
    install_gates(sb)
    for name in ("psub", "prun", "ppend"):
      sb.add_study(name)
    sb.add_study("pfail", script=FAIL_JOB)
    sb.add_study("pstep", script=DEMO_JOB + "{launcher} {prefix}/bin/demo --n 2\n{launcher} true\n")
    d = sb.add_study("pwarm", script=DEMO_JOB + "echo x >> {shared_dir}/cache\n")
    f = d / "study.toml"
    f.write_text(f.read_text().replace('script = "job.sh"\n', 'script = "job.sh"\nrepeats = 2\nwarmup = 1\n'))

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.build_demo()
    except BaseException:
      cls.tearDownClass()
      raise

  def open_runs(self, study):
    pg = self.open(f"#/runs/{study}/runs")
    expect(pg.locator("#v-run")).to_be_visible()
    return pg

  def cell(self, pg, run_id):
    return pg.locator(f'td.rc[data-rid="{run_id}"]')

  def runs_tab(self, pg):  # (from a run's tab: the cells)
    pg.locator('[data-rtab="runs"]').click()

  def test_submitting_shown_then_completed(self):
    """A run at sbatch: its cell says submitting and the step (with its time so far); its view a banner of it. Once
    it went in: completed, the banner gone."""
    self.cancel_at_end("psub")
    self.close_gate("sbatch")
    self.try_("psub", "n=1")
    x = self.wait_run("psub", "n=1", lambda x: x["state"] == "submitting" and "sbatch" in (x["reason"] or ""),
                      timeout=60, msg="psub: at sbatch")
    pg = self.open_runs("psub")
    cell = self.cell(pg, x["id"])
    expect(cell.locator(".badge")).to_have_text("submitting")
    why = cell.locator(".why[data-since]")
    expect(why).to_have_text(re.compile(r"^\d+s · writing the run directories, submitting \(sbatch\)…$"))
    first = why.inner_text()
    expect(why).not_to_have_text(first, timeout=5000)  # (its time so far ticks)
    expect(why).to_have_text(re.compile(r"^\d+s · .*submitting \(sbatch\)…$"))
    cell.click()
    banner = pg.locator(".banner.info", has_text="Submitting:")
    expect(banner).to_contain_text("submitting (sbatch)")
    expect(pg.locator('button[data-run="cancel1"]')).to_be_enabled()

    self.open_gate("sbatch")
    x = self.wait_final("psub", "n=1")
    self.assertEqual(x["state"], "completed", self.sb.server_log()[-3000:])
    expect(banner).to_have_count(0, timeout=30000)
    expect(pg.locator('button[data-run="cancel1"]')).to_be_disabled()
    self.runs_tab(pg)
    expect(cell.locator(".badge")).to_have_text("completed", timeout=30000)
    expect(cell.locator("[data-since]")).to_have_count(0)

  def test_running_cancelled_from_its_view(self):
    """A running run (hold) shows running on its node and its output so far; Cancel in its view (confirmed)
    cancels it there."""
    self.slurm_flag("hold")
    self.cancel_at_end("prun")
    self.try_("prun", "n=2")
    x = self.wait_run("prun", "n=2", lambda x: x["state"] == "running", msg="prun: running")
    pg = self.open_runs("prun")
    cell = self.cell(pg, x["id"])
    expect(cell.locator(".badge")).to_have_text("running")
    expect(cell).to_contain_text("fakenode")
    cell.click()
    # no stdout yet (held, the fake Slurm runs nothing): shown empty, as the log has it (no error, no 404)
    expect(pg.locator('[data-logtab="stdout"]')).to_have_text("stdout (empty)")
    expect(pg.locator("#run-view").get_by_text("(empty)", exact=True).first).to_be_visible()
    pg.wait_for_timeout(1500)
    expect(pg.locator(".banner.err")).to_have_count(0)
    self.assertEqual(pg.errors, [])
    f = self.sb.get(f"/api/run/{x['id']}/file?where=machine&path=stdout")
    self.assertEqual((f["text"], f["size"], f["cut"]), ("", 0, False))
    # what a job writes once it runs: there, once it is
    (Path(x["run_dir"]) / "stdout").write_text("demo started 7311\n")
    expect(pg.locator("pre.log", has_text="demo started 7311").first).to_be_visible(timeout=30000)
    cancel = pg.locator('button[data-run="cancel1"]')
    expect(cancel).to_be_enabled()
    pg.locator("#run-detail [data-runhist]").click()  # (its history open: anew as it changes)
    hist = pg.locator("#run-detail .runtl")
    expect(hist.locator("tr").last).to_contain_text("running on fakenode")
    asked = []
    pg.once("dialog", lambda d: (asked.append(d.message), d.accept()))
    cancel.click()
    expect(hist).to_contain_text(re.compile(r"running on fakenode.*cancel asked for by you.*cancelled", re.S), timeout=30000)
    self.assertTrue(asked and "n=2" in asked[0], asked)
    self.assertEqual(self.run_of("prun", "n=2")["state"], "cancelled")
    self.assertIn("CANCELLED", self.task_file("done", x["job"]))
    expect(cancel).to_be_disabled()
    self.runs_tab(pg)
    expect(cell.locator(".badge")).to_have_text("cancelled", timeout=30000)

  def test_running_at_its_step(self):
    """A run running (hold) of a job script of three sruns says at which step it is, as squeue -s says (the poll): in its
    cell and its head, its title the step's program."""
    self.slurm_flag("hold")
    self.cancel_at_end("pstep")
    self.try_("pstep", "n=1")
    x = self.wait_run("pstep", "n=1", lambda x: x["state"] == "running" and x["steps"], msg="pstep: running")
    self.assertEqual(x["steps"], {"of": 3, "about": False})
    pg = self.open_runs("pstep")
    cell = self.cell(pg, x["id"])
    expect(cell.locator(".badge")).to_have_text("running")
    expect(cell).not_to_contain_text("step")
    (self.sb.slurm / f"now_{x['job']}.1").write_text(f"{x['job']}.1|demo|0:02|fakenode\n")
    self.addCleanup(lambda: (self.sb.slurm / f"now_{x['job']}.1").unlink(missing_ok=True))
    self.sb.post("/api/study/pstep/poll")
    why = cell.locator(".why")
    expect(why).to_have_text(re.compile(r"^\d+s · step 2 of 3 · fakenode$"), timeout=30000)
    self.assertIn("step 2: demo (as Slurm says)", why.get_attribute("title"))
    cell.click()
    at = pg.locator("#run-detail .meta .stepat")
    expect(at).to_have_text("step 2 of 3")
    self.assertIn("demo", at.get_attribute("title"))
    self.assertEqual(pg.errors, [])

  def test_pending_shown_then_one_cancelled_from_its_view(self):
    """Runs kept pending: each cell says pending and squeue's reason; Cancel in one's view cancels only that
    one (its task out of the queue), the other stays pending."""
    self.slurm_flag("pend")
    self.cancel_at_end("ppend")
    r = self.sb.post("/api/study/ppend/submit", {"mode": "try", "points": ["n=1", "n=2"], "on": [TARGET]})
    self.assertEqual(r["runs"], 2, r)
    x1 = self.wait_run("ppend", "n=1", lambda x: x["state"] == "pending" and x["reason"], msg="ppend n=1 pending")
    x2 = self.wait_run("ppend", "n=2", lambda x: x["state"] == "pending" and x["reason"], msg="ppend n=2 pending")
    pg = self.open_runs("ppend")
    for x in (x1, x2):
      cell = self.cell(pg, x["id"])
      expect(cell.locator(".badge")).to_have_text("pending")
      expect(cell.locator(".why")).to_have_text(x["reason"])
      expect(cell.locator("[data-since]")).to_have_count(0)
    self.cell(pg, x1["id"]).click()
    cancel = pg.locator('button[data-run="cancel1"]')
    expect(cancel).to_be_enabled()
    # (no stdout yet: shown empty, no error banner, no 404)
    expect(pg.locator('[data-logtab="stdout"]')).to_have_text("stdout (empty)")
    expect(pg.locator("#run-view").get_by_text("(empty)", exact=True).first).to_be_visible()
    pg.wait_for_timeout(1500)
    expect(pg.locator(".banner.err")).to_have_count(0)
    self.assertEqual(pg.errors, [])
    pg.once("dialog", lambda d: d.accept())
    cancel.click()
    expect(cancel).to_be_disabled(timeout=30000)
    self.assertEqual(self.run_of("ppend", "n=1")["state"], "cancelled")
    self.assertIn("CANCELLED", self.task_file("done", x1["job"]) or "")
    self.assertIsNone(self.task_file("run", x1["job"]), "out of the queue")
    self.assertEqual(self.run_of("ppend", "n=2")["state"], "pending", "only the run of that view")
    self.assertIsNotNone(self.task_file("run", x2["job"]))
    self.runs_tab(pg)
    expect(self.cell(pg, x1["id"]).locator(".badge")).to_have_text("cancelled", timeout=30000)
    expect(self.cell(pg, x2["id"]).locator(".badge")).to_have_text("pending")

  def test_waiting_for_the_warm_up_of_an_earlier_try(self):
    """Run… while the Try of the point, its warm-up run, is at sbatch: the repeat waits for it, its cell and its view say
    so (linked to it); both in the queue: pending after it. A new build after (a new shared directory): the dialog counts
    an extra warm-up run, and so many go in."""
    (self.sb.slurm / "gate").touch()
    self.addCleanup(lambda: (self.sb.slurm / "gate").unlink(missing_ok=True))
    self.cancel_at_end("pwarm")
    self.close_gate("sbatch")
    self.try_("pwarm", "n=1")
    w = self.wait_run("pwarm", "n=1", lambda x: x["state"] == "submitting" and "sbatch" in (x["reason"] or ""), timeout=60, msg="pwarm: at sbatch")
    r = self.sb.post("/api/study/pwarm/submit", {"mode": "fill", "points": ["n=1"]})
    self.assertEqual(r["runs"], 1, r)
    x = self.wait_run("pwarm", "n=1", lambda x: x["id"] > w["id"] and x["state"] == "waiting" and x["reason"], timeout=60, msg="pwarm: waiting")
    self.assertEqual((x["reason"], x["after"]), (f"for the warm-up run #{w['id']}", [{"id": w["id"], "state": "submitting"}]))
    pg = self.open_runs("pwarm")
    cell = self.cell(pg, x["id"])
    expect(cell.locator(".why")).to_have_text(f"waiting for the warm-up run #{w['id']} (submitting)")
    cell.locator(".badge").first.click()
    expect(pg.locator(".banner.waits")).to_have_text(f"Waiting for the warm-up run #{w['id']} (submitting) of its point: it goes in after it.")
    pg.locator(".banner.waits a").click()
    expect(pg.locator(".banner.info", has_text="Submitting:")).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/pwarm/run/{w['id']}?open={x['id']},{w['id']}")  # (a tab of its own beside)
    self.runs_tab(pg)

    self.open_gate("sbatch")
    self.wait_run("pwarm", "n=1", lambda x: x["state"] == "pending" and x["reason"] == "Dependency", timeout=60, msg="pwarm: pending")
    expect(cell.locator(".why")).to_have_text(f"Dependency · after the warm-up run #{w['id']}", timeout=30000)
    (self.sb.slurm / "gate").unlink()
    self.assertEqual(self.wait_final("pwarm", "n=1")["state"], "completed", self.sb.server_log()[-3000:])
    expect(cell.locator(".badge").first).to_have_text("completed", timeout=30000)

    self.build_demo()
    dl = pg.locator("dialog.ask")
    for n, text in (("n=1", "1/1 +2"), ("n=2", "0/1 +2")):  # (n=2: its first warm-up, no extra one)
      with self.subTest(point=n):
        self.sb.wait_for(lambda: all(r["cold"] == ([""] if r["slug"] == "n=1" else []) for r in self.plan("pwarm")["runs"]), 30, msg="cold")
        pg.reload()
        pg.locator('button[data-run="run"]').click()
        dl.locator("[data-rpall]").uncheck()
        dl.locator(f'[data-rpt="{n}"]').check()
        dl.locator("[data-rn]").fill("1")
        expect(dl.locator("[data-rgo]")).to_have_text("Run 2")
        expect(dl.locator("tr", has_text=n).locator("[data-rc]")).to_have_text(text)
        dl.locator('button[value="no"]').click()
    r = self.sb.post("/api/study/pwarm/submit", {"mode": "again", "points": ["n=1"], "batch": {"runs": 1}})
    self.assertEqual(r["runs"], 2, r)
    self.assertEqual(self.wait_final("pwarm", "n=1")["state"], "completed", self.sb.server_log()[-3000:])

  def test_failed_shown_with_why(self):
    """A failed run: its cell says failed, not why (that is in its view, in an error banner)."""
    self.cancel_at_end("pfail")
    self.try_("pfail", "n=2")
    x = self.wait_final("pfail", "n=2")
    self.assertEqual(x["state"], "failed", self.sb.server_log()[-3000:])
    pg = self.open_runs("pfail")
    cell = self.cell(pg, x["id"])
    expect(cell.locator(".badge")).to_have_text("failed")
    expect(cell.locator(".bad")).to_have_count(0)
    self.assertNotIn("exploded", cell.inner_text())
    cell.click()
    expect(pg.locator(".banner.err")).to_contain_text("the demo exploded at n=2")
    expect(pg.locator(".banner.info", has_text="Submitting:")).to_have_count(0)


if __name__ == "__main__":
  unittest.main()
