"""Submitting runs (runs/submit.py, runs/arrays.py) with the fake Slurm and the shell launcher, in this process, step by
step: Run clicked twice, a warm-up run of an earlier Try pending, failing, waiting for its build, the arrays by what they
wait for, an extra warm-up run for a new shared directory, submissions cut off at each step (the job adopted, or the run
submitted once anew), directories there already (shipyard.owner), and nothing of another's touched."""

import json
import subprocess
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.test_states import T, Case

from shipyard.hub import NoAnswer
from shipyard.machines import Machine
from shipyard.runs.arrays import not_warm
from shipyard.runs.helpers import waiting_arrays

JOB = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\necho run {run_dir}\n"  # (no program of the build: none is there)
FAILS_FIRST = JOB + 'case {run_dir} in */n=1/*) [ ! -e {study_dir}/bad ] || exit 3 ;; esac\n'
SHARED = JOB + "echo x >> {shared_dir}/cache\n"


class WaitingArraysTest(unittest.TestCase):
  def of(self, waits):
    return [("".join(its), kind, job) for its, kind, job in waiting_arrays(list(waits), lambda it: waits[it])]

  def test_arrays(self):
    for waits, want in (
      ({"a": [], "b": []}, [("ab", None, None)]),
      ({"a": ["7_0"], "b": ["7_1"], "c": []}, [("c", None, None), ("ab", "aftercorr", "7")]),
      ({"b": ["7_1"], "a": ["7_0"]}, [("ab", "aftercorr", "7")]),  # (task i waits for task i)
      ({"a": ["7_0"], "b": ["7_1"], "c": ["7_0"], "d": ["7_1"]}, [("ab", "aftercorr", "7"), ("cd", "aftercorr", "7")]),
      ({"a": ["7_0"], "b": ["7_0"]}, [("ab", "afterok", None)]),
      ({"a": ["7_1"], "b": ["7_2"]}, [("a", "afterok", None), ("b", "afterok", None)]),  # (not from 0 on: each its own)
      ({"a": ["7_0"], "b": ["7_1"], "c": ["7_5"]}, [("ab", "aftercorr", "7"), ("c", "afterok", None)]),
      ({"a": ["7_0", "8_0"], "b": ["8_0", "7_0"]}, [("ab", "afterok", None)]),
      ({"a": ["123"]}, [("a", "afterok", None)]),
    ):
      with self.subTest(waits=waits):
        self.assertEqual(self.of(waits), want)


class SubmitCase(Case):
  """A Yard whose builds are there (made up), its scheduler and poller run by hand."""
  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    cls.slurm = cls.sb.slurm

  def setUp(self):
    self.y.request = lambda keys, **kw: [self.built(*k) for k in keys] and []
    for f in ("pend", "hold", "gate"):
      (self.slurm / f).unlink(missing_ok=True)

  def tearDown(self):
    (self.slurm / "gate").unlink(missing_ok=True)
    for f in self.slurm.glob("run_*"):
      f.unlink()
    self.y.x("DELETE FROM runs")
    self.y.x("DELETE FROM arrays")

  def built(self, code, target, variant):
    """A build done, as if it had run."""
    return self.y.x("INSERT INTO builds (code, machine, variant, state, env_sh, fingerprint, finished, install_sh) VALUES (?, ?, ?, 'done', '', 'host\ta\n', 1, 'x')",
                    (code, target, variant))[0]

  def go(self, n=1):
    """What the scheduler does, n times, to the end of what it starts."""
    for _ in range(n):
      self.y.advance_studies()
      for t in self.y.starting:
        t.join(60)

  def end(self, ids=None, timeout=30):
    """Until the fake tasks are done, and the runs know."""
    def look():
      self.y.poll_runs(force_study=self.name)
      rows = [r for r in self.rows() if ids is None or r["id"] in ids]
      return all(r["state"] not in ("pending", "running") for r in rows)
    self.sb.wait_for(look, timeout, every=0.1)

  def submit(self, *args, **kw):
    """The ids of the runs submitted."""
    b = self.y.submit_study(self.name, *args, **kw)["batch"]
    return [r["id"] for r in self.y.q("SELECT id FROM runs WHERE batch=? ORDER BY id", (b,))]

  def rows(self):
    return self.y.q("SELECT * FROM runs WHERE study=? ORDER BY id", (self.name,))

  def row(self, rid):
    return self.y.one("SELECT * FROM runs WHERE id=?", (rid,))

  def state(self, *ids):
    return [self.row(i)["state"] for i in ids]

  def deps(self):
    """{job: what it waits for} as sbatch was told."""
    return {f.name[4:]: f.read_text().strip() for f in self.slurm.glob("dep_*")}

  def jobs(self):
    """How many jobs sbatch gave."""
    f = self.slurm / "next"
    return int(f.read_text()) if f.exists() else 5000

  def shell_machine(self):
    """The machine without Slurm (and back)."""
    p = self.sb.cfg_dir / "machines/local.toml"
    was = p.read_text()
    self.addCleanup(p.write_text, was)
    p.write_text(was.replace('run = { scheduler = "slurm", launch = "srun" }', 'run = { scheduler = "none", parallel = 4 }'))


class FillTest(SubmitCase):
  def test_two_clicks_at_once(self):
    """Run clicked twice, at the same time: the runs once."""
    self.study("repeats = 2", script=JOB)
    got = []
    ts = [threading.Thread(target=lambda: got.append(self.y.submit_study(self.name)["runs"])) for _ in range(4)]
    for t in ts:
      t.start()
    for t in ts:
      t.join()
    self.assertEqual(sorted(got), [0, 0, 0, 4])
    self.assertEqual(len(self.y.q("SELECT * FROM batches WHERE study=?", (self.name,))), 1)
    self.go()
    self.assertEqual(self.y.submit_study(self.name)["runs"], 0)  # (pending)
    self.end()
    self.assertEqual((self.state(*[r["id"] for r in self.rows()]), self.y.submit_study(self.name)["runs"]), (["completed"] * 4, 0))

  def test_warm_up_and_repeats_in_one_submission(self):
    """An array of the warm-up runs, then an array a repeat that waits for it, task i for task i, also when a point has
    fewer; one that fails takes only its own point's runs with it."""
    self.study("repeats = 3\nwarmup = 1", script=FAILS_FIRST)
    d = self.sb.root / "studies" / self.name
    d.mkdir(parents=True)
    (d / "bad").touch()
    have = self.run_("n=1", warm=1), self.run_("n=1", queued=2)  # (n=1: one more; n=2: a warm-up and two)
    self.y.dont_count(self.name, [[have[0], None]])
    (self.slurm / "gate").touch()
    ids = self.submit()
    before, n = self.deps(), self.jobs()
    self.assertEqual([(r["slug"], r["warm"], json.loads(r["after"])) for r in self.rows() if r["id"] in ids],
                     [("n=1", 0, []), ("n=1", 0, []), ("n=2", 1, []), ("n=2", 0, [ids[2]]), ("n=2", 0, [ids[2]])])
    self.go()
    new = {k: v for k, v in self.deps().items() if k not in before}
    self.assertEqual((self.jobs() - n, set(new.values())), (2, {f"afterok:{n + 1}_0"}))
    self.assertEqual(self.row(ids[2])["job"], f"{n + 1}_0")
    (self.slurm / "gate").unlink()
    self.end(ids)
    self.assertEqual(self.state(*ids), ["failed", "failed", "completed", "completed", "completed"])

  def test_not_run_as_slurm_says_it(self):
    """Slurm cancels what waits for a warm-up run that failed; its accounting has the moment it did as its start too."""
    (self.slurm / "pend").touch()
    self.study("repeats = 2\nwarmup = 1", axes="n = [1]", script=JOB)
    a, b = self.submit()
    self.go()
    ja, jb = self.row(a)["job"], self.row(b)["job"]
    self.assertEqual(self.deps()[jb.split("_")[0]], f"afterok:{ja}")
    for f in self.slurm.glob("run_*"):
      f.unlink()
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    (self.slurm / f"done_{ja}").write_text(f"{ja}|FAILED|1:0|{now}|{now}|1|n1|1\n")
    (self.slurm / f"done_{jb}").write_text(f"{jb}|CANCELLED|0:0|{now}|{now}|0|None assigned|1\n")
    self.end()
    self.assertEqual((self.state(a, b), self.row(b)["error"]), (["failed", "cancelled"], not_warm(a)))

  def test_many_runs_here(self):
    """More of them than one argument of a command holds (128 KB): submitted on this machine as anywhere."""
    self.study("repeats = 4", script=JOB + "# " + "x" * 20000 + "\n")
    ids = self.submit()
    self.go()
    self.end()
    self.assertEqual(self.state(*ids), ["completed"] * 8, self.row(ids[0])["error"])

  def test_a_failed_warm_up_takes_only_its_own_points(self):
    self.study("repeats = 3\nwarmup = 1", script=FAILS_FIRST)
    d = self.sb.root / "studies" / self.name
    d.mkdir(parents=True)
    (d / "bad").touch()
    (self.slurm / "gate").touch()
    n = self.jobs()
    ids = self.submit()
    self.go()
    self.assertEqual([self.deps().get(str(n + k)) for k in (1, 2, 3)], [None, f"aftercorr:{n + 1}", f"aftercorr:{n + 1}"])
    (self.slurm / "gate").unlink()
    self.end()
    self.assertEqual(self.state(*ids), ["failed", "cancelled", "cancelled", "completed", "completed", "completed"])
    self.assertEqual(self.row(ids[1])["error"], f"not run: the warm-up run #{ids[0]} did not complete (Run… submits another, and this one again)")
    (d / "bad").unlink()
    ids = self.submit()
    self.assertEqual([(r["warm"], r["rep"]) for r in self.rows() if r["id"] in ids], [(1, 1), (0, 2), (0, 3)])


class EarlierWarmUpTest(SubmitCase):
  """A Try is the warm-up run of its point; Run before it ended."""

  def tried(self, head="repeats = 3\nwarmup = 1", **kw):
    self.study(head, **kw)
    return self.submit("try", only=["n=1", "n=2"], on=[T])

  def test_pending(self):
    """The new runs wait for its job: task i for task i."""
    (self.slurm / "gate").touch()
    a, b = self.tried(script=JOB)
    self.go()
    n = self.jobs()
    self.assertEqual((self.row(a)["job"], self.row(b)["job"]), (f"{n}_0", f"{n}_1"))
    ids = self.submit()
    self.assertEqual([(r["slug"], r["rep"], r["warm"], json.loads(r["after"])) for r in self.rows() if r["id"] in ids],
                     [("n=1", 2, 0, [a]), ("n=1", 3, 0, [a]), ("n=2", 2, 0, [b]), ("n=2", 3, 0, [b])])
    self.go()
    self.assertEqual(self.state(*ids), ["pending"] * 4)
    self.assertEqual([self.deps()[str(n + k)] for k in (1, 2)], [f"aftercorr:{n}"] * 2)
    self.y.poll_runs(force_study=self.name)
    plan = [r["run"] for r in self.y.study_plan(self.name)["runs"] if r["run"] and r["run"]["id"] == ids[0]][0]
    self.assertEqual((plan["reason"], plan["after"]), ("Dependency", [{"id": a, "state": "pending"}]))
    (self.slurm / "gate").unlink()
    self.end()
    self.assertEqual(self.state(a, b, *ids), ["completed"] * 6)
    for i, warm in zip(ids, (a, a, b, b)):  # (in seconds; those of two tasks at once in either order)
      self.assertGreaterEqual(self.row(i)["started"], self.row(warm)["started"])

  def test_fails(self):
    """It fails while they wait: they are not run, the other point's are."""
    (self.slurm / "gate").touch()
    a, b = self.tried(script=FAILS_FIRST)
    (self.sb.root / "studies" / self.name).mkdir(parents=True, exist_ok=True)
    (self.sb.root / "studies" / self.name / "bad").touch()
    self.go()
    ids = self.submit()
    self.go()
    (self.slurm / "gate").unlink()
    self.end()
    self.assertEqual(self.state(a, b, *ids), ["failed", "completed", "cancelled", "cancelled", "completed", "completed"])
    self.assertIn(f"the warm-up run #{a} did not complete", self.row(ids[0])["error"])

  def test_ended_unseen(self):
    """It ended since it was looked at, and Slurm forgot it: no dependency on it; one that failed: they are not run."""
    (self.slurm / "gate").touch()
    a, b = self.tried(script=FAILS_FIRST)
    (self.sb.root / "studies" / self.name).mkdir(parents=True, exist_ok=True)
    (self.sb.root / "studies" / self.name / "bad").touch()
    self.go()
    (self.slurm / "gate").unlink()
    self.sb.wait_for(lambda: not list(self.slurm.glob("run_*")), 30, every=0.1)
    kept = {f: f.read_text() for f in self.slurm.glob("done_*")}
    for f in kept:
      f.unlink()
    ids, before = self.submit(), self.deps()
    self.assertEqual(self.state(a, b), ["pending", "pending"])
    self.go()
    self.assertEqual(self.deps(), before)
    self.assertEqual(self.state(*ids), ["cancelled", "cancelled", "pending", "pending"])
    self.assertIsNone(self.row(ids[0])["run_dir"])
    for f, text in kept.items():
      f.write_text(text)
    self.end()
    self.assertEqual(self.state(a, b, *ids), ["failed", "completed", "cancelled", "cancelled", "completed", "completed"])

  def test_waiting_for_its_build(self):
    """It waits for its build: they go in with it, after it. Cancelled before: they are not run."""
    self.y.request = lambda keys, **kw: [self.y.x("INSERT INTO builds (code, machine, variant, state) VALUES (?, ?, ?, 'running')", k)[0] for k in keys]
    self.y.x("DELETE FROM builds")
    a, b = self.tried(script=JOB)
    ids = self.submit()
    self.go(2)
    self.assertEqual(self.state(a, b, *ids), ["waiting"] * 6)
    self.assertEqual(self.y.cancel_study(self.name, ids=[b]), 1)
    self.y.x("UPDATE builds SET state='done', env_sh='', fingerprint='host\ta\n', install_sh='x', finished=1")
    n = self.jobs()
    (self.slurm / "gate").touch()
    self.go()
    self.assertEqual(self.state(a, b, *ids), ["pending", "cancelled", "pending", "pending", "cancelled", "cancelled"])
    self.assertEqual(self.deps()[str(n + 2)], f"afterok:{n + 1}_0")
    (self.slurm / "gate").unlink()
    self.end()
    self.assertEqual(self.state(a, *ids[:2]), ["completed"] * 3)

  def test_being_submitted(self):
    """It is at its submission: they wait here, and say for what; then they go in."""
    (self.slurm / "gate").touch()
    a, b = self.tried(script=JOB)
    self.y.x("UPDATE runs SET state='submitting', submitted=? WHERE id IN (?, ?)", (time.time(), a, b))
    ids = self.submit()
    self.go()
    self.assertEqual([(r["state"], r["reason"]) for r in self.rows() if r["id"] in ids], [("waiting", f"for the warm-up run #{x}") for x in (a, a, b, b)])
    [w] = {json.dumps(r["run"]["after"]) for r in self.y.study_plan(self.name)["runs"] if r["run"] and r["run"]["id"] == ids[0]}
    self.assertEqual(json.loads(w), [{"id": a, "state": "submitting"}])
    self.y.x("UPDATE runs SET state='waiting', submitted=NULL WHERE id IN (?, ?)", (a, b))
    self.go()
    self.assertEqual(self.state(a, b, *ids), ["pending"] * 6)
    self.assertEqual({r["reason"] for r in self.rows()}, {None})
    (self.slurm / "gate").unlink()
    self.end()

  def test_shell_launcher(self):
    """Without Slurm its arrays run beside each other: they wait here until it ended; one that failed: not run."""
    self.shell_machine()
    self.study("repeats = 2\nwarmup = 1", script=JOB + "while [ -e {study_dir}/hold ]; do sleep 0.1; done\n" + FAILS_FIRST.removeprefix(JOB))
    d = self.sb.root / "studies" / self.name
    d.mkdir(parents=True)
    (d / "hold").touch()
    (d / "bad").touch()
    a, b = self.submit("try", only=["n=1", "n=2"], on=[T])
    self.go()
    ids = self.submit()
    self.go(2)
    self.assertEqual([(r["state"], r["reason"]) for r in self.rows() if r["id"] in ids], [("waiting", f"for the warm-up run #{x}") for x in (a, b)])
    (d / "hold").unlink()
    self.end([a, b])
    self.go()
    self.end()
    self.assertEqual(self.state(a, b, *ids), ["failed", "completed", "cancelled", "completed"])


class SharedTest(SubmitCase):
  """A new build: a new shared directory, with nothing in it yet (correction 9)."""

  def setUp(self):
    super().setUp()
    cell = self.y.cell
    self.addCleanup(setattr, self.y, "cell", cell)
    def as_if(*a, **kw):  # (made up builds: nothing to build again)
      c = cell(*a, **kw)
      return dict(c, state="up to date") if c.get("ok") else c
    self.y.cell = as_if

  def test_an_extra_warm_up(self):
    self.study("repeats = 2\nwarmup = 1", axes="n = [1]", script=SHARED)
    a, b = self.submit()
    self.go()
    self.end()
    self.assertEqual(self.state(a, b), ["completed"] * 2)
    cold = lambda: [r["cold"] for r in self.y.study_plan(self.name)["runs"]]  # noqa: E731
    self.assertEqual(cold(), [[], []])
    self.assertEqual(self.new("again", batch={"runs": 1}), [("n=1", [], 0, 3)])  # (the directory they used)
    key = f"root:local:{self.y.machine('local').root_expr}"
    self.y.x("UPDATE settings SET key='old_' || key WHERE key=?", (key,))  # (its host changed: the root not asked again yet)
    self.assertEqual(cold(), [[], []])
    self.y.x("UPDATE settings SET key=? WHERE key='old_' || ?", (key, key))
    self.built("demo", T, "default")
    self.assertEqual(cold(), [[""], [""]])
    self.assertEqual(self.new(), [])  # (nothing to run: nothing to warm up)
    self.assertEqual(self.new("again", batch={"runs": 2}), [("n=1", [], 2, 3), ("n=1", [], 0, 4), ("n=1", [], 0, 5)])
    self.assertEqual(self.new("again", batch={"runs": 1, "warmup": 2}), [("n=1", [], 2, 3), ("n=1", [], 2, 4), ("n=1", [], 0, 5)])
    self.assertEqual(self.new("try", only=["n=1"]), [("n=1", [], 2, 3)])  # (one run: it is that one)
    self.assertEqual(self.new(ids={a, b}), [("n=1", [], 2, 3), ("n=1", [], 0, 4)])  # (two again: the second is a repeat)
    self.y.dont_count(self.name, [[b, None]])
    ids = self.submit()
    self.assertEqual([(r["warm"], json.loads(r["after"])) for r in self.rows() if r["id"] in ids], [(2, []), (0, [ids[0]])])
    self.assertEqual([x[2] for x in self.new("again", batch={"runs": 1})], [0])  # (those waiting get the same one)
    self.go()
    self.end()
    self.assertEqual([x[2] for x in self.new("again", batch={"runs": 1})], [0])
    self.assertEqual(self.places(a, *ids), [(1, True), (2, True), (3, False)])

  def test_none_without(self):
    """The same directory for each build (per_build = false), or no warm-up: none."""
    for head, tail in (("repeats = 2\nwarmup = 1", "[shared]\nper_build = false"), ("repeats = 2", "")):
      with self.subTest(head=head, tail=tail):
        self.study(head, axes="n = [1]", tail=tail, script=SHARED)
        self.submit()
        self.go()
        self.end()
        self.built("demo", T, "default")
        self.assertEqual([x[2] for x in self.new("again", batch={"runs": 1})], [0])
        self.tearDown()


class CutOffTest(SubmitCase):
  """A submission cut off: the run is submitted once, its job adopted when it is there."""

  def setUp(self):
    super().setUp()
    self.sh = Machine.sh
    self.addCleanup(setattr, Machine, "sh", self.sh)

  def break_(self, when, error=lambda: subprocess.TimeoutExpired("ssh", 300), times=1):
    """The call that submits breaks: before the script ran, after it, or after half of it; looks: so does the look after it."""
    left, sh = [times], self.sh

    def broken(m, script, *a, **kw):
      if "sbatch --parsable" in script and left[0]:
        left[0] -= 1
        if when == "half":
          sh(m, script[:script.index('cd "$d"\nsbatch')], *a, **kw)
        elif when != "before":
          sh(m, script, *a, **kw)
        self.down = when == "looks"
        raise error()
      if self.down and "claim" in script:
        raise NoAnswer("local: Connection refused")
      return sh(m, script, *a, **kw)
    self.down = False
    Machine.sh = broken

  def one(self):
    self.study("repeats = 1", axes="n = [1]", script=JOB)
    [a] = self.submit()
    self.n = self.jobs()
    return a

  def ran_once(self, a):
    """Completed, its job the only one, its directory its own."""
    self.end()
    r = self.row(a)
    self.assertEqual((r["state"], r["job"], self.jobs()), ("completed", f"{self.n + 1}_0", self.n + 1), r)
    self.assertEqual((Path(r["run_dir"]) / "stdout").read_text(), f"run {r['run_dir']}\n")
    self.assertIn(f" run {a}\n", (Path(r["run_dir"]) / "shipyard.owner").read_text())

  def test_the_connection_breaks(self):
    """After sbatch: its job is adopted. Before, or halfway: submitted again, at once."""
    for when in ("after", "before", "half"):
      for error in (lambda: subprocess.TimeoutExpired("ssh", 300), lambda: NoAnswer("local: broken pipe")):
        with self.subTest(when=when, error=error()):
          a = self.one()
          self.break_(when, error)
          self.go()
          self.assertEqual(self.state(a), ["pending"], self.row(a))
          self.ran_once(a)
          self.tearDown()

  def test_it_breaks_each_time(self):
    """Submitted again once, then it fails and says why; no job, its directory there (Delete removes it)."""
    a = self.one()
    self.break_("half", times=9)
    self.go()
    r = self.row(a)
    self.assertEqual((r["state"], r["array"], r["job"], r["run_env"], self.jobs()), ("failed", None, None, None, self.n))
    self.assertIn("timed out after 300", r["error"])
    self.assertTrue(Path(r["run_dir"]).is_dir())
    self.assertIsNone(self.states()[a]["current"])
    Machine.sh = self.sh
    self.y.reset_run(a)
    self.assertFalse(Path(r["run_dir"]).exists())

  def test_not_known_whether_it_went_in(self):
    """Nor can it be asked: the run stays submitting; its job is adopted once the machine answers."""
    a = self.one()
    self.break_("looks")
    self.go()
    r = self.row(a)
    self.assertEqual((r["state"], r["job"], self.y.submit_study(self.name)["runs"]), ("submitting", None, 0))
    self.y.look_at[r["array"]] = 1  # (a minute later, still down)
    self.go()
    self.assertEqual((self.state(a), self.row(a)["reason"]), (["submitting"], "its submission was cut off: local is asked for its job once it answers"))
    self.down = False
    self.go()
    self.assertEqual(self.state(a), ["submitting"])  # (not asked again at once)
    self.y.look_at[r["array"]] = 1
    self.go()
    self.assertEqual(self.state(a), ["pending"])
    self.ran_once(a)

  def test_cancelled_meanwhile(self):
    """Cancelled while that is not known: its job is cancelled once it is found; until then it is not deleted."""
    (self.slurm / "gate").touch()
    a = self.one()
    self.break_("looks")
    self.go()
    self.assertEqual(self.y.cancel_study(self.name), 1)
    with self.assertRaisesRegex(ValueError, "cancelled while it went in"):
      self.y.reset_run(a)
    with self.assertRaisesRegex(ValueError, "cancelled while it went in"):
      self.y.runs_kept(self.name, [a])
    with self.assertRaisesRegex(ValueError, "cancelled while it went in"):
      self.y.delete_study(self.name)
    self.assertTrue(self.y.study(self.name).path.is_file())
    with mock.patch.object(self.y.config(), "machines", {}):  # (a machine no longer configured cannot be asked: not waited for)
      self.y.settled([self.row(a)])
    self.down, sent, sh = False, [], Machine.sh
    self.y.look_at[self.row(a)["array"]] = 1
    with mock.patch.object(Machine, "sh", lambda m, script, *a, **kw: sent.append(script) or sh(m, script, *a, **kw)):
      self.go()
    self.assertEqual(self.state(a), ["cancelled"])
    [cancel] = [x for x in sent if "scancel" in x]
    self.assertTrue(subprocess.run(["bash", "-n"], input=cancel.rstrip()[:-3].encode(), capture_output=True).returncode, cancel)  # (cut off on its way: nothing)
    self.assertIn("CANCELLED", (self.slurm / f"done_{self.n + 1}_0").read_text())
    self.y.reset_run(a)

  def test_found_by_two(self):
    """The server and the CLI look for the job at the same time: adopted by the first, not cancelled by the second."""
    (self.slurm / "gate").touch()
    a, b = self.study("repeats = 2", axes="n = [1]", script=JOB) and self.submit()
    self.n = self.jobs()
    self.break_("looks")
    self.go()
    self.down = False
    aid = self.row(a)["array"]
    arr = self.y.one("SELECT * FROM arrays WHERE id=?", (aid,))
    self.y.recover_array(arr)
    self.assertEqual(self.state(a, b), ["pending"] * 2)
    self.y.recover_array(arr)
    self.assertEqual((self.state(a, b), list(self.slurm.glob("done_" + str(self.n + 1) + "_*"))), (["pending"] * 2, []))
    (self.slurm / "gate").unlink()
    self.end()
    self.assertEqual((self.state(a, b), self.jobs()), (["completed"] * 2, self.n + 1))

  def test_shipyard_killed(self):
    """Its process gone at any point of the submission: one that starts later adopts the job, or submits anew."""
    for when, job in (("before", False), ("half", False), ("after", True)):
      with self.subTest(when=when):
        a = self.one()
        self.break_(when, error=lambda: SystemExit("killed"))
        hook, threading.excepthook = threading.excepthook, lambda x: None
        try:
          self.go()
        finally:
          threading.excepthook = hook
        r = self.row(a)
        self.assertEqual((r["state"], r["run_dir"] is not None, r["array"] is not None), ("submitting", True, True))
        self.y.sending.clear()
        self.y.submitting_ids.clear()
        self.go()
        self.assertEqual(self.state(a), ["submitting"])  # (maybe another process is at it)
        self.y.x("UPDATE arrays SET submitted=1")
        self.y.x("UPDATE runs SET submitted=1 WHERE state='submitting'")
        self.y.advance_studies()
        for t in self.y.starting:
          t.join(60)
        self.assertEqual(self.state(a), ["pending" if job else "waiting"])
        self.go()
        self.ran_once(a)
        self.tearDown()

  def test_history_submitted_twice(self):
    """Its shipyard killed before sbatch: waiting again, submitted anew by the next one (array_out); its history has both."""
    a = self.one()
    self.break_("before", error=lambda: SystemExit("killed"))
    hook, threading.excepthook = threading.excepthook, lambda x: None
    try:
      self.go()
    finally:
      threading.excepthook = hook
    self.y.sending.clear()
    self.y.submitting_ids.clear()
    self.y.x("UPDATE arrays SET submitted=1")
    self.y.x("UPDATE runs SET submitted=1 WHERE state='submitting'")
    self.go()
    self.assertEqual(self.state(a), ["waiting"])
    self.go()
    self.ran_once(a)
    w = [e["what"] for e in self.y.run_history(a) if e["what"] != "build"]
    self.assertEqual(w[:5], ["asked", "waiting", "submitting", "waiting", "submitting"], w)

  def test_history_found_again(self):
    """Its shipyard killed after sbatch: one started later finds its job (recover_submitting); its history has it once."""
    a = self.one()
    self.break_("after", error=lambda: SystemExit("killed"))
    hook, threading.excepthook = threading.excepthook, lambda x: None
    try:
      self.go()
    finally:
      threading.excepthook = hook
    self.y.sending.clear()
    self.y.submitting_ids.clear()
    self.y.x("UPDATE arrays SET submitted=1")
    self.y.x("UPDATE runs SET submitted=1 WHERE state='submitting'")
    self.go()
    self.ran_once(a)
    w = [e["what"] for e in self.y.run_history(a) if e["what"] != "build"]
    self.assertEqual(w[:4], ["asked", "waiting", "submitting", "pending"], w)

  def test_only_runs_without_a_job(self):
    """An array without its job in the database, but runs that have one (or none any more): nobody's submission, its runs
    left as they are."""
    a = self.one()
    self.go()
    self.ran_once(a)
    self.y.x("UPDATE arrays SET job=NULL, submitted=1")
    self.y.x("INSERT INTO arrays (study, target, launcher, jobdir, submitted) VALUES (?, ?, 'slurm', ?, 1)", (self.name, T, f"{self.sb.root}/studies/{self.name}/jobs/a999"))
    was = self.row(a)
    self.go()
    self.assertEqual((self.row(a), [x["job"] for x in self.y.q("SELECT job FROM arrays")]), (was, [None, None]))
    self.y.array_out(was["array"])
    self.assertEqual(self.row(a), was)
    self.assertFalse((self.sb.root / "studies" / self.name / "jobs/a999").exists())

  def test_source_of_a_run_of_before(self):
    """Its array forgotten (its number was another's since: the migration), its job and directory known: its environment
    can be sourced as ever; not one that was never submitted."""
    a = self.one()
    self.assertIsNone(self.y.run_source(self.row(a)))
    self.go()
    self.ran_once(a)
    was = self.y.run_source(self.row(a))
    self.assertIn("/shipyard.env.sh", was["lines"][0])
    self.y.x("UPDATE runs SET array=NULL")
    self.assertEqual(self.y.run_source(self.row(a)), was)

  def test_killed_before_there_was_an_array(self):
    a = self.one()
    self.y.x("UPDATE runs SET state='submitting', submitted=1 WHERE id=?", (a,))
    self.go()
    self.ran_once(a)

  def test_sbatch_says_no_but_took_it(self):
    """sbatch ends in an error (its answer lost) though the job is in: the run fails, and that job does nothing."""
    a = self.one()
    sh = self.sh

    def broken(m, script, *x, **kw):
      return sh(m, script.replace("job.sh > job\n", "job.sh > /dev/null\necho 'Socket timed out' >&2; exit 1\n"), *x, **kw)
    (self.slurm / "gate").touch()
    Machine.sh = broken
    self.go()
    r = self.row(a)
    self.assertEqual((r["state"], r["job"]), ("failed", None))
    self.assertIn("Socket timed out", r["error"])
    self.assertEqual(self.jobs(), self.n + 1)
    (self.slurm / "gate").unlink()
    self.sb.wait_for(lambda: (self.slurm / f"done_{self.n + 1}_0").exists(), 30, every=0.1)
    self.assertEqual(sorted(p.name for p in Path(r["run_dir"]).iterdir()), ["job.sh", "shipyard.env.sh", "shipyard.owner"])

  def test_the_job_started_before_it_was_looked_for(self):
    """A job whose number was not written down (the machine went down at that moment) says it itself: adopted."""
    a = self.one()
    sh = self.sh

    def broken(m, script, *x, **kw):
      if "sbatch --parsable" in script:
        sh(m, script.replace("job.sh > job\n", "job.sh > /dev/null\n"), *x, **kw)
        self.sb.wait_for(lambda: (self.slurm / f"done_{self.n + 1}_0").exists(), 30, every=0.1)
        raise NoAnswer("local: gone")
      return sh(m, script, *x, **kw)
    Machine.sh = broken
    self.go()
    self.ran_once(a)


class OwnerTest(SubmitCase):
  """A directory on the machine that is there already: not written into, the others go in."""

  def there(self, rid, **files):
    d = self.sb.root / "studies" / self.name / "runs/local@default" / self.row(rid)["slug"] / str(rid)
    d.mkdir(parents=True)
    for k, v in files.items():
      (d / k.replace("_", ".")).write_text(v)
    return d

  def test_another_shipyards(self):
    """Its run, its job's directory: left as they are; a run whose directory is another's fails and says so, has none to
    delete; the job takes the next number."""
    self.study("repeats = 2", axes="n = [1, 2]", script=JOB)
    ids = self.submit()
    a = self.there(ids[0], shipyard_owner="0123 run 1\n", stdout="theirs\n")
    b = self.there(ids[1], stdout="from before\n")
    (nxt,) = self.y.db.execute("SELECT seq + 1 FROM sqlite_sequence WHERE name='arrays'").fetchone() or (1,)
    jobs = self.sb.root / "studies" / self.name / "jobs"
    (jobs / f"a{nxt}").mkdir(parents=True)
    (jobs / f"a{nxt}" / "job").write_text("17\n")
    self.go()
    self.assertEqual(self.state(*ids), ["failed", "failed", "pending", "pending"])
    for rid, d in ((ids[0], a), (ids[1], b)):
      r = self.row(rid)
      self.assertEqual((r["run_dir"], r["array"], r["error"]), (None, None, f"its directory exists already (another shipyard's?): {d}"))
      self.y.reset_run(rid)
    self.assertEqual([{p.name: p.read_text() for p in d.iterdir()} for d in (a, b)],
                     [{"shipyard.owner": "0123 run 1\n", "stdout": "theirs\n"}, {"stdout": "from before\n"}])
    self.assertEqual([p.name for p in (jobs / f"a{nxt}").iterdir()], ["job"])
    self.end()
    self.assertEqual(self.state(*ids[2:]), ["completed"] * 2)

  def test_one_that_ran(self):
    """Its own, but it ran there (a database put back): not again in it."""
    self.study("repeats = 1", axes="n = [1]", script=JOB)
    [a] = self.submit()
    d = self.there(a, shipyard_owner=f"{self.y.owner()} run {a}\n", shipyard_started="1 x\n", out="1")
    self.go()
    self.assertEqual((self.state(a), sorted(p.name for p in d.iterdir())), (["failed"], ["out", "shipyard.owner", "shipyard.started"]))

  def test_one_left_by_a_cut_off_submission(self):
    """Its own, or an empty one: written into."""
    for files in ({}, {"shipyard_owner": None, "job.sh": "half"}):
      with self.subTest(files=files):
        self.study("repeats = 1", axes="n = [1]", script=JOB)
        [a] = self.submit()
        self.there(a, **{k: v or f"{self.y.owner()} run {a}\n" for k, v in files.items()})
        self.go()
        self.end()
        self.assertEqual(self.state(a), ["completed"])
        self.tearDown()

  def test_cut_off_on_its_way(self):
    """What deletes and cancels on a machine is all there or does nothing: bash runs a last line that is cut off."""
    sent, sh = [], Machine.sh
    self.addCleanup(setattr, Machine, "sh", sh)
    Machine.sh = lambda m, script, *a, **kw: sent.append(script) or sh(m, script, *a, **kw)
    (self.slurm / "pend").touch()
    self.study("repeats = 1", script=SHARED)
    a, b = self.submit()
    self.go()
    self.y.cancel_study(self.name)
    self.end()
    (self.sb.root / "studies" / self.name / "shared/x").mkdir(parents=True)
    self.y.study_shared(self.name, delete={"machine": "local", "paths": ["x"]})
    self.y.reset_run(a)
    self.y.runs_kept(self.name, [b])
    mine = [x for x in sent if ("rm -rf" in x or "scancel" in x) and "/snapshots/" not in x]
    self.assertEqual(len(mine), 4)
    for x in mine:
      for n in range(1, len(x.rstrip()), 7):
        self.assertTrue(subprocess.run(["bash", "-n"], input=x[:n].encode(), capture_output=True).returncode, x[:n])
    self.assertEqual(list((self.sb.root / "studies" / self.name / "runs").glob("*/*/*")), [])

  def test_nothing_removed(self):
    """No rm of a directory of runs or jobs in what is sent."""
    sent, sh = [], Machine.sh
    self.addCleanup(setattr, Machine, "sh", sh)
    Machine.sh = lambda m, script, *a, **kw: sent.append(script) or sh(m, script, *a, **kw)
    self.study("repeats = 2\nwarmup = 1", script=JOB)
    self.submit()
    self.go()
    self.end()
    self.assertTrue([x for x in sent if "/runs/" in x and "sbatch --parsable" in x])
    self.assertFalse([x for x in sent if "rm -r" in x and ("/runs/" in x or "/jobs/" in x)])


del Case  # (its tests are test_states')

if __name__ == "__main__":
  unittest.main()
