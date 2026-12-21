"""Runs: snapshots of builds (made once in a directory of their own, moved in whole, one maker at a time), the
programs a job script runs (missing_programs), what a submission is doing (submit_step), which of its runs are still
its own (still_submitting), the files of a run made or changed here (mark_made_here), a run's job.sh copied back with it
(collect_run, run_files_log) and a study's runs counted the same in the list of studies and its plan (study_summary,
counts)."""

import contextlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from shipyard.runs.pack import step_study
from tests.pointcase import PointCase
from tests.support import Sandbox

# a program the build does not have, and one it has
OTHER_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
{env}
{launcher} {prefix}/bin/nosuch --n {n}
{launcher} {prefix}/bin/demo --n {n}
"""

# a program the build does not have, named last (the last thing the look on the machine looks at: not there)
LAST_JOB = """\
#!/bin/bash
{env}
{launcher} {prefix}/bin/demo --n {n}
{launcher} {prefix}/bin/nosuch --n {n}
"""

# a program and a data file of the build (a file outside bin/: only there, not executable)
DATA_JOB = """\
#!/bin/bash
{env}
{launcher} {prefix}/bin/demo --in {prefix}/share/data.txt
"""


def is_exe(p: Path) -> bool:
  return p.is_file() and os.access(p, os.X_OK)


class Probe:
  """A machine whose sh counts how many scripts run at once (each held a little: overlaps show)."""

  def __init__(self, m):
    self.m, self.name = m, m.name
    self.active = self.most = 0
    self.lock = threading.Lock()

  def sh(self, script, *a, **kw):
    with self.lock:
      self.active += 1
      self.most = max(self.most, self.active)
    try:
      time.sleep(0.15)
      return self.m.sh(script, *a, **kw)
    finally:
      with self.lock:
        self.active -= 1


class Gate(Probe):
  """A machine whose sh waits until `parties` scripts run at once (a BrokenBarrierError if they never do)."""

  def __init__(self, m, parties):
    super().__init__(m)
    self.barrier = threading.Barrier(parties, timeout=20)

  def sh(self, script, *a, **kw):
    self.barrier.wait()
    return self.m.sh(script, *a, **kw)


class SnapshotTest(unittest.TestCase):
  """A sandbox with demo built (build 1) and two builds of it made up: one against build 1 (deps), one with no
  install step."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox()
    cls.stack = contextlib.ExitStack()
    try:
      sb.add_study("other", script=OTHER_JOB)
      sb.add_study("data", script=DATA_JOB)
      sb.add_study("last", script=LAST_JOB)
      sb.cli("update", "demo@local%default")
      (sb.slurm / "pend").touch()  # (the runs of a Try stay pending: nothing runs in the background)
      cls.stack.enter_context(sb.patched_env())
      cls.y = y = sb.yard()
      cls.m = y.machine("local%default")
      cls.rootdir = y.root(cls.m)
      cls.b1 = y.one("SELECT * FROM builds WHERE code='demo' AND state='done' ORDER BY id DESC")
      cls.paths1 = {k: f"{cls.rootdir}/envs/default/{k}/demo/default" for k in ("build", "install")}
      cols = "(code, machine, variant, state, install_sh, env_sh, deps, sha, branch, dirty, fingerprint, kind)"
      # built against build 1 (its env.sh names build 1's prefix); its own prefix is not there
      cls.b2 = y.x(f"INSERT INTO builds {cols} VALUES (?, ?, ?, 'done', ?, ?, ?, 'abc', 'main', 0, 'fp', NULL)",
                   ("demo", "local%default", "user", "#!/bin/bash\ntrue\n",
                    f"export LIB={cls.paths1['install']}\n", json.dumps({"lib": cls.b1["id"]})))[0]
      # no install step: its build directory is what runs
      cls.b3 = y.x(f"INSERT INTO builds {cols} VALUES (?, ?, ?, 'done', NULL, ?, '{{}}', 'abc', 'main', 0, 'fp', NULL)",
                   ("demo", "local%default", "noinst", "export X=1\n"))[0]
      cls.b3_build = Path(cls.rootdir) / "envs/default/build/demo/noinst"
      (cls.b3_build / "bin").mkdir(parents=True)
      (cls.b3_build / "bin/prog").write_text("#!/bin/sh\necho prog\n")
      (cls.b3_build / "bin/prog").chmod(0o755)
    except BaseException:
      cls.tearDownClass()
      raise

  @classmethod
  def tearDownClass(cls):
    y = getattr(cls, "y", None)
    if y is not None:
      y.db.close()
    cls.stack.close()
    cls.sb.close()

  def setUp(self):
    self.snaps = Path(self.rootdir) / "snapshots"
    shutil.rmtree(self.snaps, ignore_errors=True)

  def study(self, name, step=None):
    """The study (converted at the start of the CLI: of data points, a step script per launch) as an attempt of its first
    data point (of that step) sees it."""
    s = self.y.study(name)
    return step_study(s, next(p for p in self.y.data_points(s)[0] if step in (None, p["step"])))

  def snap(self, bid=None, **kw):
    return self.y.snapshot_build(self.m, self.rootdir, bid or self.b1["id"], **kw)

  def assert_clean(self):
    """Nothing left beside the snapshots themselves (b<id>.tmp…, b<id>.old…)."""
    left = sorted(p.name for p in self.snaps.iterdir() if not p.name.removeprefix("b").isdigit())
    self.assertEqual(left, [])

  # making a snapshot
  def test_snapshot_copies_the_install_with_its_own_env_and_manifest(self):
    bid = self.b1["id"]
    d, values = self.snap()
    s = self.snaps / f"b{bid}"
    self.assertEqual(Path(d), s)
    self.assertEqual(values["prefix"], f"{s}/prefix")
    self.assertEqual(values["_env_sh"], f"{s}/env.sh")
    self.assertEqual(values["build"], self.paths1["build"])  # (installed: the build directory is not copied)
    self.assertFalse((s / "build").exists())
    self.assertEqual(values["_replace"], {self.paths1["install"]: f"{s}/prefix"})
    exe = s / "prefix/bin/demo"
    self.assertTrue(is_exe(exe))
    self.assertEqual(exe.read_bytes(), (Path(self.paths1["install"]) / "bin/demo").read_bytes())
    manifest = json.loads((s / "manifest.json").read_text())
    self.assertEqual((manifest["build"], manifest["code"], manifest["variant"], manifest["sha"]),
                     (bid, "demo", "default", self.b1["sha"]))
    self.assertEqual(manifest["prefix_of"], self.paths1["install"])
    env = (s / "env.sh").read_text()
    self.assertTrue(env.startswith(f"# shipyard: snapshot of build {bid} "))
    self.assertIn(f"SHIPYARD_PREFIX={s}/prefix", env)
    self.assertNotIn(self.paths1["install"], env)  # (the build's prefix: the snapshot's)
    self.assert_clean()

  def test_made_once_then_reused(self):
    d, _ = self.snap()
    marker = Path(d) / "prefix/marker"
    marker.write_text("kept")
    created = json.loads((Path(d) / "manifest.json").read_text())["created"]
    d2, values = self.snap()
    self.assertEqual(d2, d)
    self.assertEqual(marker.read_text(), "kept")
    self.assertEqual(json.loads((Path(d) / "manifest.json").read_text())["created"], created)
    self.assertEqual(values["prefix"], f"{d}/prefix")
    self.assert_clean()

  def test_anew_replaces_it_whole(self):
    bid = self.b1["id"]
    d, _ = self.snap()
    (Path(d) / "prefix/bin/demo").unlink()  # (one cut short: its program gone)
    (Path(d) / "prefix/marker").write_text("old")
    self.snap(anew={bid})
    self.assertTrue(is_exe(Path(d) / "prefix/bin/demo"))
    self.assertFalse((Path(d) / "prefix/marker").exists())
    self.assertTrue((Path(d) / "manifest.json").is_file())
    self.assert_clean()

  def test_directory_without_manifest_is_made_again(self):
    s = self.snaps / f"b{self.b1['id']}"
    (s / "prefix").mkdir(parents=True)
    (s / "prefix/half-copied").write_text("x")
    self.snap()
    self.assertFalse((s / "prefix/half-copied").exists())
    self.assertTrue(is_exe(s / "prefix/bin/demo"))
    self.assertTrue((s / "manifest.json").is_file())
    self.assert_clean()

  def test_snapshot_of_a_build_against_another_snapshots_that_one_too(self):
    s1, s2 = self.snaps / f"b{self.b1['id']}", self.snaps / f"b{self.b2}"
    d, values = self.snap(self.b2)
    self.assertEqual(Path(d), s2)
    self.assertTrue(is_exe(s1 / "prefix/bin/demo"))  # (the build it needs: a snapshot of its own)
    self.assertEqual(values["lib.prefix"], f"{s1}/prefix")
    self.assertEqual(values["lib.build"], self.paths1["build"])
    self.assertEqual(values["_replace"][self.paths1["install"]], f"{s1}/prefix")
    self.assertIn(f"export LIB={s1}/prefix", (s2 / "env.sh").read_text())
    self.assertEqual(json.loads((s2 / "manifest.json").read_text())["deps"], {"lib": self.b1["id"]})
    self.assertTrue((s2 / "prefix").is_dir())  # (its own prefix not there: an empty one)
    self.assertEqual(list((s2 / "prefix").iterdir()), [])
    self.assert_clean()

  def test_shared_done_makes_each_build_once(self):
    done, calls = {}, []
    probe = Probe(self.m)
    real = probe.sh
    probe.sh = lambda script, *a, **kw: (calls.append(script), real(script, *a, **kw))[1]
    self.y.snapshot_build(probe, self.rootdir, self.b2, done)
    self.y.snapshot_build(probe, self.rootdir, self.b1["id"], done)
    self.assertEqual(len(calls), 2)  # (b1 for b2, b2; b1 again: from done)
    self.assertIn(self.b1["id"], done)

  def test_build_without_install_step_copies_its_build_directory(self):
    steps = []
    d, values = self.snap(self.b3, step=steps.append)
    s = Path(d)
    self.assertEqual(values["build"], f"{s}/build")
    self.assertTrue(is_exe(s / "build/bin/prog"))
    self.assertEqual(values["_replace"][str(self.b3_build)], f"{s}/build")
    self.assertTrue(any("the build directory (no install step)" in x for x in steps), steps)
    self.assert_clean()

  # what it tells a submission
  def test_steps_say_copying_there_already_and_again(self):
    bid = self.b1["id"]
    steps = []
    self.snap(step=steps.append)
    self.snap(step=steps.append)
    self.snap(anew={bid}, step=steps.append)
    self.assertEqual(len(steps), 3, steps)
    self.assertIn(f"snapshot of build {bid}", steps[0])
    self.assertIn("copying the install", steps[0])
    self.assertIn("there already", steps[1])
    self.assertNotIn("copying", steps[1])
    self.assertIn("again (incomplete)", steps[2])
    self.assertIn("copying the install", steps[2])

  # one maker at a time
  def test_snap_lock_per_machine_and_build(self):
    a = self.y.snap_lock("local", 1)
    self.assertIs(self.y.snap_lock("local", 1), a)
    self.assertIsNot(self.y.snap_lock("local", 2), a)
    self.assertIsNot(self.y.snap_lock("elsewhere", 1), a)

  def test_waits_for_another_submission_making_it(self):
    bid = self.b1["id"]
    steps, out = [], []
    lock = self.y.snap_lock(self.m.name, bid)
    with lock:
      t = threading.Thread(target=lambda: out.append(self.snap(step=steps.append)), daemon=True)
      t.start()
      self.sb.wait_for(lambda: steps, timeout=10, every=0.05)
      self.assertIn(f"waiting for the snapshot of build {bid}", steps[0])
      t.join(0.3)
      self.assertTrue(t.is_alive())  # (it waits: nothing made while the other has it)
      self.assertFalse((self.snaps / f"b{bid}").exists())
    t.join(60)
    self.assertFalse(t.is_alive())
    self.assertTrue(is_exe(Path(out[0][0]) / "prefix/bin/demo"))

  def test_concurrent_snapshots_of_a_build_one_at_a_time(self):
    probe, out, errors = Probe(self.m), [], []

    def go():
      try:
        out.append(self.y.snapshot_build(probe, self.rootdir, self.b1["id"]))
      except Exception as e:  # noqa: BLE001
        errors.append(e)
    ts = [threading.Thread(target=go, daemon=True) for _ in range(3)]
    for t in ts:
      t.start()
    for t in ts:
      t.join(120)
    self.assertEqual(errors, [])
    self.assertEqual(len(out), 3)
    self.assertEqual(probe.most, 1)
    self.assertEqual({d for d, _ in out}, {str(self.snaps / f"b{self.b1['id']}")})
    self.assertTrue(is_exe(self.snaps / f"b{self.b1['id']}/prefix/bin/demo"))
    self.assert_clean()

  def test_snapshots_of_different_builds_not_one_at_a_time(self):
    # (the lock is per build: two builds' snapshots are made at once; one at a time, the gate would never open)
    gate, out, errors = Gate(self.m, 2), {}, []

    def go(bid):
      try:
        out[bid] = self.y.snapshot_build(gate, self.rootdir, bid)
      except Exception as e:  # noqa: BLE001
        errors.append(e)
    ts = [threading.Thread(target=go, args=(bid,), daemon=True) for bid in (self.b1["id"], self.b3)]
    for t in ts:
      t.start()
    for t in ts:
      t.join(60)
      self.assertFalse(t.is_alive())
    self.assertEqual(errors, [])
    self.assertTrue(is_exe(self.snaps / f"b{self.b1['id']}/prefix/bin/demo"))
    self.assertTrue(is_exe(self.snaps / f"b{self.b3}/build/bin/prog"))
    self.assert_clean()

  def test_anew_with_no_snapshot_there_makes_it(self):
    bid = self.b1["id"]
    d, _ = self.snap(anew={bid})
    self.assertTrue(is_exe(Path(d) / "prefix/bin/demo"))
    self.assertTrue((Path(d) / "manifest.json").is_file())
    self.assert_clean()

  def test_makers_at_once_without_the_lock_leave_a_whole_snapshot(self):
    # (each copies into a directory of its own and moves it in whole: none deletes what another copied into the one
    # moved in. Makers at once without the lock (two processes: the CLI and serve) all succeed: the ones finding it
    # moved in already drop their copy; no b<id>.tmp… left; one cut short there (no manifest): moved aside by one of
    # them, never a whole one another moved in meanwhile)
    s = self.snaps / f"b{self.b1['id']}"
    for cut in [False] * 5 + [True] * 10:
      shutil.rmtree(self.snaps, ignore_errors=True)
      if cut:
        (s / "prefix").mkdir(parents=True)
        (s / "prefix/half").write_text("x")
      gate, errors = threading.Barrier(6 if cut else 3, timeout=20), []

      def go():
        try:
          gate.wait()
          self.y._snapshot_build(self.m, self.rootdir, self.b1["id"])
        except Exception as e:
          errors.append(e)
      ts = [threading.Thread(target=go, daemon=True) for _ in range(gate.parties)]
      for t in ts:
        t.start()
      for t in ts:
        t.join(120)
        self.assertFalse(t.is_alive())
      self.assertEqual(errors, [], f"cut short: {cut}")
      self.assert_clean()
      self.assertTrue(is_exe(s / "prefix/bin/demo"))
      self.assertTrue((s / "manifest.json").is_file())
      self.assertTrue((s / "env.sh").is_file())
      self.assertEqual(sorted(p.name for p in s.iterdir()), ["env.sh", "manifest.json", "prefix"])
      self.assertEqual(sorted(p.name for p in (s / "prefix").iterdir()), ["bin"])

  def test_one_there_without_a_manifest_replaced(self):
    # (cut short where it is: moved aside, the copy moved in, the one moved aside removed)
    s = self.snaps / f"b{self.b1['id']}"
    (s / "prefix").mkdir(parents=True)
    (s / "prefix/half").write_text("x")
    d, _ = self.snap()
    self.assertTrue(is_exe(Path(d) / "prefix/bin/demo"))
    self.assertTrue((Path(d) / "manifest.json").is_file())
    self.assertFalse((Path(d) / "prefix/half").exists())
    self.assert_clean()

  def test_failed_copy_leaves_nothing_behind(self):
    # (set -e: the copy fails (a file it cannot read); the directory it copied into removed)
    if os.geteuid() == 0:
      self.skipTest("root reads any file")
    secret = self.b3_build / "bin/secret"
    secret.write_text("x\n")
    secret.chmod(0)
    try:
      with self.assertRaises(RuntimeError):
        self.snap(self.b3)
    finally:
      secret.unlink()
    self.assertFalse((self.snaps / f"b{self.b3}").exists())
    self.assert_clean()

  # the programs the job script runs
  def resolved(self, prefix, ids=(101,)):
    return [({"id": i}, {"values": {"prefix": prefix, "n": 1}}) for i in ids]

  def test_programs_in_the_snapshot(self):
    d, values = self.snap()
    s = self.study("demo")
    missing, broken = self.y.missing_programs(self.m, s, self.b1["id"], self.resolved(values["prefix"], (101, 102)),
                                              values["_replace"])
    self.assertEqual((missing, broken), ({}, set()))

  def test_snapshot_without_a_program_the_build_has_is_broken(self):
    bid = self.b1["id"]
    d, values = self.snap()
    (Path(d) / "prefix/bin/demo").unlink()
    s = self.study("demo")
    missing, broken = self.y.missing_programs(self.m, s, bid, self.resolved(values["prefix"], (101, 102)),
                                              values["_replace"])
    self.assertEqual(set(missing), {101, 102})
    self.assertIn("{prefix}/bin/demo", missing[101])
    self.assertIn(f"not in build {bid}", missing[101])
    self.assertEqual(broken, {d})
    self.snap(anew={bid})  # (as a submission does: made again, looked at again)
    self.assertEqual(self.y.missing_programs(self.m, s, bid, self.resolved(values["prefix"]), values["_replace"]),
                     ({}, set()))

  def test_program_the_build_does_not_have_is_missing_not_broken(self):
    d, values = self.snap()
    s = self.study("other")
    with self.assertLogs("shipyard", "WARNING") as logs:  # (runs not submitted, and why: in the log)
      missing, broken = self.y.missing_programs(self.m, s, self.b1["id"], self.resolved(values["prefix"]),
                                                values["_replace"])
    self.assertTrue(any("{prefix}/bin/nosuch" in x for x in logs.output), logs.output)
    self.assertEqual(broken, set())
    self.assertEqual(list(missing), [101])
    why = missing[101]
    self.assertIn("{prefix}/bin/nosuch", why)
    self.assertIn(f"not in build {self.b1['id']}", why)
    self.assertNotIn("{prefix}/bin/demo", why)  # (the other program: there)
    self.assertIn("its bin/ has:", why)
    self.assertIn("demo", why.split("its bin/ has:")[1].split(")")[0].replace(",", " ").split())  # (what is there instead)

  def test_program_the_build_does_not_have_named_last(self):
    # (the last look on the machine finds it in neither the snapshot nor the build: still why, not an exit code; the
  # conversion made each launch a step script of its own: that of the program last)
    d, values = self.snap()
    missing, broken = self.y.missing_programs(self.m, self.study("last", "nosuch"), self.b1["id"],
                                              self.resolved(values["prefix"]), values["_replace"])
    self.assertEqual(broken, set())
    self.assertEqual(list(missing), [101])
    self.assertIn("{prefix}/bin/nosuch", missing[101])
    self.assertIn(f"not in build {self.b1['id']}", missing[101])
    self.assertNotIn("{prefix}/bin/demo", missing[101])

  def test_program_not_executable(self):
    d, values = self.snap()
    (Path(d) / "prefix/bin/demo").chmod(0o644)
    missing, broken = self.y.missing_programs(self.m, self.study("demo"), self.b1["id"],
                                              self.resolved(values["prefix"]), values["_replace"])
    self.assertEqual(list(missing), [101])
    self.assertIn("not an executable file", missing[101])
    self.assertEqual(broken, {d})  # (the build's own one is: the snapshot is made again)

  def test_data_file_of_the_build_need_not_be_executable(self):
    d, values = self.snap()
    data = Path(d) / "prefix/share/data.txt"
    data.parent.mkdir()
    data.write_text("1 2 3\n")
    data.chmod(0o644)
    self.assertEqual(self.y.missing_programs(self.m, self.study("data"), self.b1["id"],
                                             self.resolved(values["prefix"]), values["_replace"]), ({}, set()))
    (Path(d) / "prefix/bin/demo").chmod(0o644)  # (a program, though: executable)
    missing, _ = self.y.missing_programs(self.m, self.study("data"), self.b1["id"], self.resolved(values["prefix"]),
                                         values["_replace"])
    self.assertIn("{prefix}/bin/demo", missing[101])
    self.assertNotIn("data.txt", missing[101])

  def test_no_runs_nothing_to_look_at(self):
    self.assertEqual(self.y.missing_programs(self.m, self.study("demo"), self.b1["id"], []), ({}, set()))

  # a Collect, through the CLI
  def collect(self):
    n = len(self.y.q("SELECT id FROM attempts"))
    self.sb.cli("study", "more" if n else "collect", "demo", "--point", "step=demo_n=1", "--on", "local%default")
    rows = self.y.q("SELECT * FROM attempts WHERE study='demo' ORDER BY id")
    self.assertEqual(len(rows), n + 1, [dict(r) for r in rows])  # (one data point: one attempt, new each time)
    return rows[-1]

  def test_collect_runs_the_snapshot_made_again_when_incomplete(self):
    bid = self.b1["id"]
    s = self.snaps / f"b{bid}"
    a = self.collect()
    self.assertEqual(a["state"], "queued", a["error"])
    self.assertEqual(a["build"], bid)
    self.assertTrue(is_exe(s / "prefix/bin/demo"))
    self.assert_clean()
    jobdir = Path(self.y.one("SELECT dir FROM jobs WHERE id=?", (a["job"],))["dir"])
    texts = "\n".join(p.read_text() for p in [*jobdir.rglob("*"), *Path(a["dir"]).iterdir()] if p.is_file())
    self.assertIn(f"{s}/prefix/bin/demo", texts)  # (the attempt runs the snapshot's program, with its env.sh)
    self.assertIn(f"{s}/env.sh", texts)
    self.assertNotIn(f"{self.paths1['install']}/bin/demo", texts)
    (s / "prefix/bin/demo").unlink()  # (one cut short)
    a = self.collect()
    self.assertEqual(a["state"], "queued", a["error"])  # (not failed: made again before the job went in)
    self.assertTrue(is_exe(s / "prefix/bin/demo"))
    self.assert_clean()

class SubmittingTest(unittest.TestCase):
  """still_submitting and submit_step on rows of runs."""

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

  def add(self, state="submitting", submitted=100.0, reason=None):
    return self.y.x("INSERT INTO runs (study, target, pkey, rep, state, submitted, reason) VALUES "
                    "('s', 'local%default', 'p', (SELECT COALESCE(MAX(rep), 0) + 1 FROM runs), ?, ?, ?)",
                    (state, submitted, reason))[0]

  def rows(self, ids):
    return self.y.q(f"SELECT * FROM runs WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids)

  def test_still_submitting_keeps_only_its_own(self):
    ids = [self.add() for _ in range(5)]
    began = self.rows(ids)
    keep, cancelled, anew, gone, pending = ids
    self.y.x("UPDATE runs SET state='cancelled' WHERE id=?", (cancelled,))
    self.y.x("UPDATE runs SET submitted=200 WHERE id=?", (anew,))  # (tried anew: another submission's)
    self.y.x("DELETE FROM runs WHERE id=?", (gone,))
    self.y.x("UPDATE runs SET state='pending' WHERE id=?", (pending,))
    self.assertEqual([r["id"] for r in self.y.still_submitting(began)], [keep])

  def test_still_submitting_returns_the_rows_given(self):
    ids = [self.add(), self.add()]
    began = self.rows(ids)
    self.y.x("UPDATE runs SET reason='connecting' WHERE id=?", (ids[0],))  # (changed since: the rows given, as given)
    out = self.y.still_submitting(began)
    self.assertEqual(len(out), 2)
    self.assertIs(out[0], began[0])
    self.assertIs(out[1], began[1])
    self.assertIsNone(out[0]["reason"])

  def test_still_submitting_nothing(self):
    self.assertEqual(self.y.still_submitting([]), [])

  def test_submit_step_sets_the_reason_of_runs_submitting(self):
    a, b, other = self.add(reason="preparing"), self.add(), self.add(reason="preparing")
    pending = self.add(state="pending", reason="Priority")
    self.y.submit_step([a, b, pending], "writing the job scripts")
    reasons = {r["id"]: r["reason"] for r in self.rows([a, b, other, pending])}
    self.assertEqual(reasons, {a: "writing the job scripts", b: "writing the job scripts", other: "preparing",
                               pending: "Priority"})

  def test_submit_step_no_runs(self):
    a = self.add(reason="preparing")
    self.y.submit_step([], "connecting")
    self.assertEqual(self.rows([a])[0]["reason"], "preparing")


class MarkMadeHereTest(unittest.TestCase):
  """mark_made_here: with what shipyard copied (runs.copied), and without (runs copied back before it was kept)."""

  def setUp(self):
    self.root = Path(tempfile.mkdtemp(prefix="shipyard-made-"))
    self.addCleanup(shutil.rmtree, self.root, True)

  def mark(self, copied, entries, rel=""):
    from shipyard.runs import Runs
    r = {"copied": json.dumps(copied) if copied is not None else None}
    Runs.mark_made_here(r, self.root, rel, entries)
    return {e["name"]: e.get("here") for e in entries}

  def file(self, rel, text="x", unpacked=False):
    p = self.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    if unpacked:  # (as tar leaves it: the time it had on the machine)
      os.utime(p, (time.time() - 3600, time.time() - 3600))
    return p

  def test_with_copied_files(self):
    copied = {"out.txt": [3, 1000], "stdout": [10, 1000], "sub/x": [1, 1000], "sub/deep/y": [1, 1000]}
    marks = self.mark(copied, [
      {"name": "out.txt", "dir": False, "size": 3, "mtime": 1000.9},  # (as copied; the time to the second)
      {"name": "stdout", "dir": False, "size": 12, "mtime": 1000},  # (grew here)
      {"name": "plot.png", "dir": False, "size": 5, "mtime": 2000},  # (a script here wrote it)
      {"name": "sub", "dir": True},
      {"name": "made", "dir": True},
    ])
    self.assertEqual(marks, {"out.txt": None, "stdout": "changed", "plot.png": "made", "sub": None, "made": "made"})

  def test_with_copied_changed_time_only(self):
    marks = self.mark({"a": [3, 1000]}, [{"name": "a", "dir": False, "size": 3, "mtime": 1005}])
    self.assertEqual(marks, {"a": "changed"})

  def test_with_copied_no_size_known(self):
    marks = self.mark({"a": [3, 1000]}, [{"name": "a", "dir": False, "size": None, "mtime": 1}])
    self.assertEqual(marks, {"a": None})

  def test_with_copied_in_a_subdirectory(self):
    copied = {"sub/x": [1, 1000], "sub/deep/y": [1, 1000]}
    marks = self.mark(copied, [{"name": "x", "dir": False, "size": 1, "mtime": 1000},
                               {"name": "deep", "dir": True}, {"name": "z", "dir": False, "size": 1, "mtime": 1000},
                               {"name": "new", "dir": True}], rel="sub")
    self.assertEqual(marks, {"x": None, "deep": None, "z": "made", "new": "made"})

  def test_nothing_copied_everything_made(self):
    self.file("a", unpacked=True)  # (kept says: none copied; the times are not looked at)
    marks = self.mark({}, [{"name": "a", "dir": False, "size": 1, "mtime": 1}, {"name": "d", "dir": True}])
    self.assertEqual(marks, {"a": "made", "d": "made"})

  def test_before_copied_was_kept_written_here_is_made(self):
    self.file("fresh.txt")
    self.file("unpacked.txt", unpacked=True)
    marks = self.mark(None, [{"name": "fresh.txt", "dir": False}, {"name": "unpacked.txt", "dir": False}])
    self.assertEqual(marks, {"fresh.txt": "made", "unpacked.txt": None})

  def test_before_copied_was_kept_directories(self):
    self.file("mine/a")
    self.file("mine/b/c")
    self.file("theirs/a")
    self.file("theirs/b", unpacked=True)
    (self.root / "empty").mkdir()
    marks = self.mark(None, [{"name": n, "dir": True} for n in ("mine", "theirs", "empty")])
    self.assertEqual(marks, {"mine": "made", "theirs": None, "empty": None})

  def test_before_copied_was_kept_rel(self):
    self.file("sub/fresh")
    self.file("sub/old", unpacked=True)
    marks = self.mark(None, [{"name": "fresh", "dir": False}, {"name": "old", "dir": False}], rel="sub")
    self.assertEqual(marks, {"fresh": "made", "old": None})

  def test_before_copied_was_kept_too_many_files_not_looked_at(self):
    for i in range(500):
      self.file(f"many/f{i}")
    self.assertEqual(self.mark(None, [{"name": "many", "dir": True}]), {"many": "made"})  # (500: each looked at)
    self.file("many/f500")
    self.assertEqual(self.mark(None, [{"name": "many", "dir": True}]), {"many": None})

  def test_before_copied_was_kept_subdirectories_counted(self):
    self.file("d/fresh")
    self.file("d/a/b/old", unpacked=True)  # (deep in it: one not written here)
    self.assertEqual(self.mark(None, [{"name": "d", "dir": True}]), {"d": None})

  def test_before_copied_was_kept_gone_file_skipped(self):
    self.file("here")
    marks = self.mark(None, [{"name": "gone", "dir": False}, {"name": "here", "dir": False}])
    self.assertEqual(marks, {"gone": None, "here": "made"})


class CollectRunTest(unittest.TestCase):
  """collect_run copies a run's job.sh back with it (not shipyard's other files); run_files_log says where it is
  (script) and counts shipyard's own files apart."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()
    cls.stack = contextlib.ExitStack()
    cls.stack.enter_context(cls.sb.patched_env())
    cls.y = cls.sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.stack.close()
    cls.sb.close()

  def run_dir(self, name):
    d = self.sb.tmp / "rundirs" / name
    d.mkdir(parents=True)
    for f, text in (("job.sh", "#!/bin/bash\ndemo --n 1\n"), ("stdout", "time: 0.5\n"), ("stderr", ""), ("shipyard.exit", "0 1\n"),
                    ("shipyard.started", "1\n"), ("out.txt", "1\n")):
      (d / f).write_text(text)
    return d

  def add(self, study, slug, run_dir):
    rid = self.y.x("INSERT INTO runs (study, target, pkey, rep, slug, state, run_dir) VALUES (?, 'local%default', ?, 1, ?, 'completed', ?)",
                   (study, slug, slug, str(run_dir)))[0]
    return self.y.one("SELECT * FROM runs WHERE id=?", (rid,))

  def test_job_script_copied_back(self):
    r = self.add("demo", "n=1", self.run_dir("a"))
    local = self.y.collect_run(self.y.machine("local%default"), self.y.study("demo"), r)
    self.assertEqual(sorted(p.name for p in local.iterdir()), ["job.sh", "shipyard.exit", "stderr", "stdout"])
    self.assertEqual((local / "job.sh").read_text(), "#!/bin/bash\ndemo --n 1\n")
    log = self.y.run_files_log(r["id"])
    self.assertEqual(log["script"], "local")
    self.assertEqual(log["more"]["own"], 4)
    self.assertEqual(log["files"], [], "job.sh: not a file it wrote")

  def test_job_script_on_the_machine(self):
    """Not copied back (a run copied back before it was): on the machine; one whose directory there is another run's
    now: neither."""
    r = self.add("demo", "n=2", self.run_dir("b"))
    self.assertEqual(self.y.run_files_log(r["id"])["script"], "machine")
    gone = self.add("demo", "n=2", self.run_dir("c"))
    self.y.x("UPDATE runs SET dir_gone=1 WHERE id=?", (gone["id"],))
    self.assertIsNone(self.y.run_files_log(gone["id"])["script"])
    self.assertIsNone(self.y.run_files_log(self.add("demo", "n=3", "")["id"])["script"])


class StudyCountsTest(unittest.TestCase):
  """The list of studies and a study's plan count its runs the same (plan_rows, counts): the same counts, the
  outdated ones apart from completed, those gone apart too; the list's kept until something changes."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()
    cls.stack = contextlib.ExitStack()
    cls.stack.enter_context(cls.sb.patched_env())
    cls.y = cls.sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.stack.close()
    cls.sb.close()

  def add_run(self, slug):
    self.sb.add_run(self.y, "demo", slug)

  def test_list_and_plan_agree(self):
    self.add_run("n=1")
    job = self.sb.studies / "demo" / "job.sh"
    job.write_text(job.read_text() + "echo changed\n")  # (n=1's run: outdated)
    self.add_run("n=2")
    plan = self.y.study_plan("demo")
    self.assertEqual(sorted(len(r["run"]["outdated"]) > 0 for r in plan["runs"] if r["run"]), [False, True])
    st = next(x for x in self.y.study_list() if x["name"] == "demo")
    self.assertEqual(st["counts"], plan["counts"])
    self.assertEqual(plan["counts"], {"completed": 1, "outdated": 1, "new": 1})  # (n=1 again: Run would fill it)
    self.assertFalse(st["done"])  # (n=1 short of a current run)
    calls, run_states = [], self.y.run_states
    self.y.run_states = lambda *a, **k: calls.append(1) or run_states(*a, **k)
    try:
      self.assertEqual(next(x for x in self.y.study_list() if x["name"] == "demo"), st)
      self.assertEqual(calls, [], "worked out again with nothing changed")
    finally:
      del self.y.run_states

  def test_counts(self):
    """The runs that count and those under way, each; a point none of whose runs count once, as its newest is."""
    from shipyard.runs import Runs
    run = lambda p, state="completed", counts=True, missing=(), off=False: {  # noqa: E731
      "target": "t", "point": {"key": p}, "problem": None, "run": {"state": state, "counts": counts, "missing": list(missing), "off": off}}
    new = lambda p, problem=None: {"target": "t", "point": {"key": p}, "problem": problem, "run": None}  # noqa: E731
    old = lambda p: run(p, counts=False)  # noqa: E731
    for runs, want in (
        ([run("a"), run("a"), old("a"), new("b")], {"completed": 2, "new": 1}),  # (an outdated one, others count)
        ([old("a"), old("a"), new("a")], {"outdated": 1, "new": 1}),
        ([old("a"), run("a", "failed", False), new("a")], {"failed": 1, "new": 1}),  # (the newest failed)
        ([run("a", "failed", False), run("a")], {"completed": 1}),
        ([run("a", "failed", False), run("a", "running", False)], {"running": 1}),
        ([run("a", missing=["o.txt"]), run("b")], {"files missing": 1, "completed": 1}),
        ([run("a", counts=False, off=True), new("a", "no build")], {"problem": 1})):  # (one that is not to count)
      self.assertEqual(Runs.counts(runs), want)
    self.assertEqual(Runs.counts([run("a")], gone=[old("x"), run("x", counts=False, off=True)]), {"completed": 1, "gone": 1})


class RunInfoTest(unittest.TestCase):
  """run_info: a run by its id alone (#/run/ID), its study's name, its place among the runs of its point."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()
    cls.stack = contextlib.ExitStack()
    cls.stack.enter_context(cls.sb.patched_env())
    cls.y = cls.sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.stack.close()
    cls.sb.close()

  def add(self, study, rep):
    return self.y.x("INSERT INTO runs (study, target, pkey, rep, slug, state) VALUES (?, 'local%default', 'n=1', ?, 'n=1', 'completed')",
                    (study, rep))[0]

  def test_its_place(self):
    """rep: the place shown (not the repeat it was submitted with), None: it does not count; the id a further copy of
    it had before one pool: the run's."""
    a, b, c = (self.sb.add_run(self.y, "demo", "n=1") for _ in range(3))
    self.y.x("UPDATE runs SET dont_count=1 WHERE id=?", (a,))
    self.assertEqual(self.y.run_info(a), {"id": a, "study": "demo", "target": "local%default", "slug": "n=1", "rep": None, "state": "completed"})
    self.assertEqual([self.y.run_info(x)["rep"] for x in (b, c)], [1, 2])
    self.y.x("INSERT INTO moves (run, old_run, old_study, old_rep, done) VALUES (?, 9000, 'demo#kept:2', 1, 1)", (c,))
    self.assertEqual(self.y.run_info(9000), self.y.run_info(c))

  def test_missing_run_or_study(self):
    from shipyard.hub import NotFound
    with self.assertRaisesRegex(NotFound, r"^No run 999999$"):
      self.y.run_info(999999)
    gone = self.add("gone", 7)
    with self.assertRaisesRegex(NotFound, rf"No run {gone}: its study gone is gone"):
      self.y.run_info(gone)


class AttemptInfoTest(PointCase):
  """run_info of an attempt's id, or of a run's converted to attempts (its job's old_run: its first): the attempt."""

  def test_an_attempt_or_a_run_converted(self):
    self.study()
    a = self.att("step=a_n=2", state="failed")
    want = {"id": a, "study": self.name, "target": "local%default", "slug": "step=a_n=2", "state": "failed", "attempt": a}
    self.assertEqual(self.y.run_info(a), want)
    self.y.x("UPDATE jobs SET old_run=8765 WHERE id=(SELECT job FROM attempts WHERE id=?)", (a,))
    self.assertEqual(self.y.run_info(8765), want)

class StudyCheckTest(unittest.TestCase):
  """study_check: the study form (or its study.toml as typed) checked as Save would, nothing written: the errors of the
  form with the field they are of (path, tab), what Save would change, and never an exception for a draft that is wrong."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()
    cls.stack = contextlib.ExitStack()
    cls.stack.enter_context(cls.sb.patched_env())
    cls.y = cls.sb.yard()
    cls.f = cls.y.study_form("demo")

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.stack.close()
    cls.sb.close()

  def form(self, **kw):
    return {**json.loads(json.dumps(self.f["form"])), **kw}

  def files(self):
    d = self.sb.studies / "demo"
    return {p.name: p.read_text() for p in d.iterdir() if p.is_file()}

  def test_scaling_counts_marked(self):
    r = self.y.study_check("demo", self.form(scaling={"kind": "strong", "over": "nodes", "counts": "x", "size": "8"}))
    self.assertEqual(len(r["errors"]), 1, r["errors"])
    self.assertEqual(r["errors"][0]["path"], ["scaling", "counts"])
    self.assertEqual(r["errors"][0]["tab"], "varies")
    self.assertIn("'x'", r["errors"][0]["msg"])
    r = self.y.study_check("demo", self.form(scaling={"kind": "strong", "over": "nodes", "counts": "1, 2x2", "size": "8"}))
    self.assertEqual(r["errors"], [])
    self.assertIn("[scaling]", r["toml"])

  def test_unchanged_form(self):
    before = self.files()
    r = self.y.study_check("demo", self.form(), base=self.f["base"])
    self.assertEqual((r["errors"], r["files"], r["changed"], r["stale_base"]), ([], [], False, False))
    self.assertEqual(r["base"], self.f["base"])
    self.assertEqual(r["toml"], (self.sb.studies / "demo" / "study.toml").read_text())
    self.assertEqual(self.files(), before, "nothing written")
    self.assertTrue(self.y.study_check("demo", self.form(), base="0" * 16)["stale_base"])

  def test_what_save_changes(self):
    before = self.files()
    r = self.y.study_check("demo", self.form(script="#!/bin/bash\n{env}\necho {n}\n", axes=[{"name": "n", "values": "1, 2, 3"}]))
    self.assertTrue(r["changed"])
    self.assertEqual([(x["file"], x["action"]) for x in r["files"]], [("study.toml", "write"), ("job.sh", "write")])
    self.assertIn("+n = [1, 2, 3]", r["files"][0]["diff"])
    self.assertIn("+echo {n}", r["files"][1]["diff"])
    self.assertEqual(self.files(), before, "nothing written")
    loc = self.y.study_locations()[0]["pattern"]
    r = self.y.study_check(None, self.form(title="A new one"), location=loc)
    self.assertEqual(r["errors"], [])
    self.assertEqual({x["action"] for x in r["files"]}, {"create"})
    self.assertEqual(sorted(p.name for p in self.sb.studies.iterdir() if not p.name.startswith(".")), ["demo"])

  def test_raw(self):
    raw = (self.sb.studies / "demo" / "study.toml").read_text()
    r = self.y.study_check("demo", raw=raw)
    self.assertEqual((r["errors"], r["changed"], r["toml"]), ([], False, raw))
    self.assertEqual(r["form"], self.f["form"])
    r = self.y.study_check("demo", raw=raw.replace("n = [1, 2]", "n = [1, 2, 4]  # more"))
    self.assertEqual(r["errors"], [])
    self.assertTrue(r["changed"])
    self.assertEqual(r["form"]["axes"][0]["values"], "1, 2, 4")
    for bad, says in (("x = [", "study.toml"), (raw.replace('name = "demo"', 'name = "other"'), "'demo'"),
                      (raw.replace('code = "demo"', 'code = "nosuch"'), "nosuch")):
      with self.subTest(says=says):
        r = self.y.study_check("demo", raw=bad)
        self.assertEqual(len(r["errors"]), 1)
        self.assertIn(says, r["errors"][0]["msg"])
        self.assertIsNone(r["errors"][0]["path"])
    self.assertEqual(sorted(p.name for p in (self.sb.studies / "demo").iterdir() if p.name.startswith(".")), [], "no check file left")

  def test_every_field_error_has_its_path(self):
    """Each check of the form gives the field it is of (and its tab), never an exception."""
    sc = {"kind": "strong", "over": "nodes", "counts": "1", "size": "8"}
    cases = [
      ({"repeats": "x"}, ["repeats"], "repeats"),
      ({"repeats": "2", "warmup": "2"}, ["warmup"], "repeats"),
      ({"shared": {"scope": "nosuch"}}, ["shared", "scope"], "repeats"),
      ({"tasks": "1 +"}, ["tasks"], "script"),
      ({"script": " "}, ["script"], "script"),
      ({"array_limit": "x"}, ["array_limit"], "where"),
      ({"scaling": {**sc, "over": "1x"}}, ["scaling", "over"], "varies"),
      ({"scaling": {**sc, "counts": ""}}, ["scaling", "counts"], "varies"),
      ({"scaling": {**sc, "size": "big"}}, ["scaling", "size"], "varies"),
      ({"axes": [{"name": "n", "values": "1"}, {"name": "", "values": "3"}]}, ["axes", 1, "name"], "varies"),
      ({"axes": [{"name": "n", "values": "1"}, {"name": "2k", "values": "3"}]}, ["axes", 1, "name"], "varies"),
      ({"axes": [{"name": "n", "values": "1"}, {"name": "n", "values": "3"}]}, ["axes", 1, "name"], "varies"),
      ({"axes": [{"name": "n", "values": " "}]}, ["axes", 0, "values"], "varies"),
      ({"axes": [{"name": "n", "values": "1", "zip": "a b"}]}, ["axes", 0, "zip"], "varies"),
      ({"axes": [{"name": "n", "values": "1, 2", "zip": "A"}, {"name": "k", "values": "1", "zip": "A"}]}, ["axes", 1, "values"], "varies"),  # (the group's last)
      ({"computed": [{"name": "", "expr": "n * 2"}]}, ["computed", 0, "name"], "varies"),
      ({"computed": [{"name": "m", "expr": ""}]}, ["computed", 0, "expr"], "varies"),
      ({"computed": [{"name": "m", "expr": "n +"}]}, ["computed", 0, "expr"], "varies"),
      ({"computed": [{"name": "n", "expr": "2"}]}, ["computed", 0, "name"], "varies"),
      ({"files": [{"name": "../in.txt", "text": "x"}]}, ["files", 0, "name"], "files"),
      ({"files": [{"name": "", "text": "x"}]}, ["files", 0, "name"], "files"),
      ({"outputs": [{"name": "t", "path": ""}]}, ["outputs", 0, "path"], "outputs"),
      ({"jobs": [{"machines": [], "script": "echo"}]}, ["jobs", 0, "machines"], "script"),
      ({"jobs": [{"machines": ["local%default"], "script": " "}]}, ["jobs", 0, "script"], "script"),
      ({"script": "", "jobs": [{"machines": ["local%default"], "script": "echo"}]}, ["script"], "script"),
    ]
    for change, path, tab in cases:
      with self.subTest(change=change):
        r = self.y.study_check("demo", self.form(**change))
        self.assertEqual([(e["path"], e["tab"]) for e in r["errors"]], [(path, tab)], r["errors"])
        self.assertIsNone(r["toml"])

  def test_an_error_of_the_forms_own_job_script_names_it(self):
    """Where others are of some machines: its own machines; alone: as ever."""
    jobs, two = [{"machines": ["local%other"], "script": "echo"}], ["local%default", "local%other"]
    msg = lambda **change: self.y.study_check("demo", self.form(targets=two, **change))["errors"][0]["msg"]  # noqa: E731
    self.assertTrue(msg(script="").startswith("the job script: what each run runs"))
    self.assertTrue(msg(script="", jobs=jobs).startswith("the job script for local%default: what each run runs"))
    self.assertTrue(msg(tasks="abc(").startswith("tasks per run = abc("))
    self.assertTrue(msg(tasks="abc(", jobs=jobs).startswith("tasks per run for local%default = abc("))


if __name__ == "__main__":
  unittest.main()
