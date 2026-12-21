"""The runs of a study converted to step scripts as jobs and attempts (runs/topoints.py, docs/plan/40-data-points.md §7):
each run a job, each of its points × step scripts an attempt; its state the launch's job step (Slurm, its capture), else the
run's; its slot the run's (a tuning launch: the warm-up); current stays current, outdated stays so with its reason; several
steps in one directory: each attempt its own, with hard links; written in one transaction."""

import json
import shutil
import tomllib
import unittest

from tests.support import Sandbox
from shipyard.runs.topoints import matched, own_problems, step_state, without_step
from shipyard.studies import SUBMIT_FAILED, Study
from shipyard.studies.tosteps import convert_study
from shipyard.studies.form import study_toml

OLD = '''\
name = "old"
code = "demo"
targets = ["local%default"]
repeats = 3
warmup = 1
script = "job.sh"
one_run = ["kind"]
[axes]
n = [1, 2]
kind = ["a", "b"]
[[output]]
name = "x"
path = "{point_dir}/x.{kind}.log"
[[output]]
name = "y"
path = "{point_dir}/y.{kind}.log"
[[extract]]
name = "tx"
file = "{point_dir}/x.{kind}.log"
regex = "t ([0-9.]+)"
[[extract]]
name = "ty"
file = "{point_dir}/y.{kind}.log"
regex = "t ([0-9.]+)"
'''
JOB = """\
#!/bin/bash
#SBATCH --time=00:20:00
{env}
# shipyard: for kind
cd {point_dir}
shipyard_capture -f x.{kind}.log -t -- {launcher} {prefix}/bin/x --n {n}
shipyard_capture -f y.{kind}.log -t -- {launcher} {prefix}/bin/y --n {n}
# shipyard: end
"""
TUNE = '''\
name = "tune"
code = "demo"
targets = ["local%default"]
script = "job.sh"
[axes]
n = [1, 2]
'''
TUNE_JOB = "#!/bin/bash\n{env}\n# tuning\n{launcher} {prefix}/bin/demo --n {n}\n# measure\n{launcher} {prefix}/bin/demo --n {n}\n"


def step(n, what, state="COMPLETED", exit="0:0", **more):
  return {"n": n, "job_step": str(n - 1), "line": None, "what": what, "file": None, "state": state, "exit": exit, "started": 10.0 * n,
          "finished": 10.0 * n + 5, "nodes": 1, "tasks": 1, "failed": int(state != "COMPLETED"), "counts": 1, **more}


class PureTest(unittest.TestCase):
  def test_a_launch_and_its_job_step(self):
    ln = [{"program": "x"}, {"program": "y"}]
    a, b, batch = {"program": "x"}, {"program": "y"}, {"program": "env"}
    self.assertEqual(matched(ln, [a, b]), [a, b])
    self.assertEqual(matched(ln, [a]), [a, None])  # (set -e: what came after never ran)
    self.assertEqual(matched(ln, [b]), [None, b])
    self.assertEqual(matched(ln, [batch, a, b][1:] + [batch]), [a, b])
    self.assertEqual(matched(ln, [batch, b, a]), [a, batch])  # (env …: the launcher's word, of a launch none other is)
    self.assertEqual(matched(ln, [batch, batch]), [batch, batch])  # (as many as launches: in their order)

  def test_what_slurm_said_of_it(self):
    for st, ex, said in [("COMPLETED", "0:0", ("completed", None)), ("COMPLETED", "1:0", ("failed", "exit 1:0")),
                         ("FAILED", "134:0", ("failed", "exit 134:0")), ("OUT_OF_MEMORY", "0:125", ("oom", None)),
                         ("TIMEOUT", "0:15", ("timeout", None)), ("CANCELLED", "0:9", ("cancelled", None)), (None, None, ("failed", "it did not end"))]:
      with self.subTest(st=st):
        self.assertEqual(step_state({"state": st, "exit": ex}), said)

  def test_cancelled_after_it_started_failed(self):
    """A step Slurm calls cancelled that had started ran (an abort is cancelled to Slurm): failed, by its signal; cancelled
    is a repeat that never started."""
    for ex, said in [("0:6", "it crashed: signal 6 (SIGABRT)"), ("0:11", "it crashed: signal 11 (SIGSEGV)"),
                     ("0:15", "cancelled while it ran: signal 15 (SIGTERM)"), ("0:0", "cancelled while it ran")]:
      with self.subTest(ex=ex):
        self.assertEqual(step_state({"state": "CANCELLED by 1000", "exit": ex, "started": 5.0}), ("failed", said))

  def test_the_problems_of_an_attempt(self):
    probs = ["tx: no match in x.a.log", "ty: no file y.a.log", "collect: not copied back: z"]
    self.assertEqual(own_problems(probs, {"ty"}, "completed"), ["tx: no match in x.a.log", "collect: not copied back: z"])
    self.assertEqual(own_problems(probs, set(), "failed"), ["collect: not copied back: z"])  # (what its failure says already)
    self.assertEqual(own_problems(probs, set(), "not run"), ["collect: not copied back: z"])

  def test_a_name_of_before(self):
    self.assertEqual(without_step("step=x_n=1_kind=a", "x"), "n=1_kind=a")
    self.assertEqual(without_step("code=demo_step=x_n=1", "x"), "code=demo_n=1")


class Base(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def setUp(self):
    for t in ("attempts", "jobs", "runs", "run_steps", "batches", "events"):
      with self.sb.patched_env():
        self.sb.yard().x(f"DELETE FROM {t}")

  def convert(self, name, toml, job):
    shutil.rmtree(self.sb.studies / name, ignore_errors=True)
    d = self.sb.add_study(name, toml, script=job)
    with self.sb.patched_env():
      y = self.sb.yard()
    return y, d

  def plan(self, y, d, name):
    old = y.study(name)
    conv = convert_study(d, tomllib.loads((d / "study.toml").read_text()))
    (d / "study.points.toml").write_text(study_toml(conv["data"]))
    new = Study(d / "study.points.toml", y.config())
    return old, new, y.runs_as_attempts(old, new, conv)

  def steps(self, y, run, rows):
    for x in rows:
      cols = {"run": run, **x}
      y.x(f"INSERT INTO run_steps ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))



class ToPointsTest(Base):
  def test_runs_of_several_points_and_steps(self):
    y, d = self.convert("old", OLD, JOB)
    with self.sb.patched_env():
      b = y.x("INSERT INTO batches (study, kind, created) VALUES ('old', 'run', 1)")[0]
      r1 = self.sb.add_run(y, "old", "n=1", warm=1, started=1, run_dir="/far/old/n=1/1", batch=b)
      y.x("UPDATE runs SET points=? WHERE id=?", (json.dumps([{"slug": "n=1_kind=a", "values": {"n": 1, "kind": "a"}, "metrics": {"tx": 1.5, "ty": 2.5, "hook": 7}},
                                                           {"slug": "n=1_kind=b", "values": {"n": 1, "kind": "b"}, "metrics": {}}]), r1))
      self.steps(y, r1, [step(1, "x in n=1_kind=a"), step(2, "y in n=1_kind=a"), step(3, "x in n=1_kind=b", "FAILED", "1:0"),
                         {**step(4, "batch"), "job_step": "batch"}])
      r0 = self.sb.add_run(y, "old", "n=2", started=1)  # (its job script then: x only)
      self.steps(y, r0, [step(1, "x in n=2_kind=a"), step(2, "x in n=2_kind=b")])
      r2 = self.sb.add_run(y, "old", "n=2", started=1, state="failed")
      r3 = self.sb.add_run(y, "old", "n=1", state=SUBMIT_FAILED, reason="QOSMaxNodePerJobLimit")
      r4 = self.sb.add_run(y, "old", "n=2", state="cancelled")
      here = d / "runs" / "local@default" / "n=1" / str(r1) / "n=1_kind=a"
      here.mkdir(parents=True)
      for f in ("x.a.log", "y.a.log", "core"):
        (here / f).write_text(f)
      (here.parent / "stdout").write_text("out")
      old, new, plan = self.plan(y, d, "old")
    self.assertEqual([j["old_run"] for j in plan["jobs"]], [r1, r0, r2, r3, r4])
    self.assertEqual(len(plan["attempts"]), 4 + 2 + 3 * 4)
    self.assertEqual({json.loads(a["point"])["step"] for a in plan["attempts"] if a["job"] == 1}, {"x"})  # (y was not in it)
    run_of = [j["old_run"] for j in plan["jobs"]]
    of = {(run_of[a["job"]], json.loads(a["point"])["kind"], json.loads(a["point"])["step"]): a for a in plan["attempts"]}
    self.assertEqual({k[1:]: (a["state"], a["reason"]) for k, a in of.items() if k[0] == r1},
                     {("a", "x"): ("completed", None), ("a", "y"): ("completed", None), ("b", "x"): ("failed", "exit 1:0"),
                      ("b", "y"): ("not run", "no job step of it ran")})
    self.assertEqual({k[1:]: a["state"] for k, a in of.items() if k[0] == r2}, dict.fromkeys([("a", "x"), ("a", "y"), ("b", "x"), ("b", "y")], "failed"))
    self.assertEqual({a["reason"] for k, a in of.items() if k[0] == r2}, {"the run failed: which of its steps is not known"})
    self.assertEqual({(a["state"], a["reason"]) for k, a in of.items() if k[0] == r3}, {(SUBMIT_FAILED, "QOSMaxNodePerJobLimit")})
    self.assertEqual({(a["state"], a["reason"]) for k, a in of.items() if k[0] == r4}, {("not run", "cancelled")})
    a = of[(r1, "a", "x")]
    self.assertEqual((a["rep"], a["warm"], a["dir"], a["started"], a["exit_code"]), (1, 1, "/far/old/n=1/1/n=1_kind=a", 10.0, "0:0"))
    self.assertEqual(json.loads(a["metrics"]), {"tx": 1.5, "hook": 7})  # (not another step's: one of no value taken stays, a hook's)
    self.assertEqual(a["link"], {"src": str(here), "patterns": ["x.*.log"], "std": str(here.parent)})
    with self.sb.patched_env():
      ids = y.write_attempts("old", plan)
      self.assertEqual(y.link_attempts(new, plan, ids), 2 + 2)  # (x.a.log, y.a.log; the job's stdout to each attempt of n=1_kind=a, the one here)
      self.assertEqual(y.link_attempts(new, plan, ids), 0)  # (again: what is there stays)
      mine = new.runs_dir / "local@default" / a["slug"] / str(ids[plan["attempts"].index(a)])
      self.assertEqual(sorted(p.name for p in mine.iterdir()), ["stdout", "x.a.log"])
      self.assertEqual((mine / "x.a.log").stat().st_ino, (here / "x.a.log").stat().st_ino)
      self.assertEqual(y.q("SELECT kind FROM batches WHERE id=?", (b,))[0]["kind"], "collect")
      self.assertEqual(y.q("SELECT count(*) n FROM jobs WHERE study='old' AND kind='run'")[0]["n"], 5)
      self.assertEqual(y.q("SELECT batch FROM jobs WHERE old_run=?", (r1,))[0]["batch"], b)
      st = y.repeat_states(new)
    self.assertEqual(st["gone"], [])
    cur = {aid: st["attempts"][aid]["current"] for aid in ids}
    self.assertEqual(cur[ids[plan["attempts"].index(a)]], "yes")  # (current stays current)
    slots = st["points"][("local%default", next(p["key"] for p in y.data_points(new)[0] if p["slug"] == a["slug"]))]["slots"]
    self.assertEqual([x["state"] for x in slots], ["collected", "to do", "to do"])

  def test_a_crash_slurm_called_cancelled(self):
    """A step that aborted (Slurm: cancelled, 0:6): failed, its problems of values not found gone; another step's values
    not its problems; one that never ran: none, no values."""
    y, d = self.convert("old", OLD, JOB)
    probs = ["tx: no match in x.a.log", "ty: no match in y.a.log", "collect: not copied back: z"]
    with self.sb.patched_env():
      r = self.sb.add_run(y, "old", "n=1", started=1)
      y.x("UPDATE runs SET points=? WHERE id=?", (json.dumps([{"slug": "n=1_kind=a", "values": {"n": 1, "kind": "a"}, "metrics": {"ty": 2.5}, "problems": probs},
                                                          {"slug": "n=1_kind=b", "values": {"n": 1, "kind": "b"}, "metrics": {"tx": 1}, "problems": probs}]), r))
      self.steps(y, r, [step(1, "x in n=1_kind=a", "CANCELLED", "0:6"), step(2, "y in n=1_kind=a")])
      old, new, plan = self.plan(y, d, "old")
    of = {(json.loads(a["point"])["kind"], json.loads(a["point"])["step"]): a for a in plan["attempts"]}
    x, yy, b = of[("a", "x")], of[("a", "y")], of[("b", "x")]
    self.assertEqual((x["state"], x["reason"], json.loads(x["problems"])), ("failed", "it crashed: signal 6 (SIGABRT)", [probs[2]]))
    self.assertEqual((yy["state"], json.loads(yy["problems"]), json.loads(yy["metrics"])), ("completed", probs[1:], {"ty": 2.5}))
    self.assertEqual((b["state"], json.loads(b["problems"]), json.loads(b["metrics"])), ("not run", [probs[2]], {}))

  def test_attempts_converted_before_put_right_once(self):
    """Attempts of a conversion of before (cancelled after they started; problems of values not found; their history at
    the conversion's time): put right once, at the start; their history at the times of their runs."""
    y, d = self.convert("old", OLD, JOB)
    with self.sb.patched_env():
      r = self.sb.add_run(y, "old", "n=1", started=1, queued=3.0)
      self.steps(y, r, [step(1, "x in n=1_kind=a"), step(2, "y in n=1_kind=a")])
      y.convert_to_points("old", write=True)
      aid = y.q("SELECT id FROM attempts WHERE study='old' AND state='completed' ORDER BY id")[0]["id"]
      y.x("UPDATE attempts SET state='cancelled', exit_code='0:6', problems=? WHERE id=?", (json.dumps(["tx: no match in x.a.log"]), aid))
      y.x("UPDATE attempt_events SET at=999 WHERE attempt=?", (aid,))
      y.x("DELETE FROM settings WHERE key='points_fixed'")
      self.assertGreater(y.fix_converted(), 0)
      a = y.one("SELECT state, reason, problems, started, finished FROM attempts WHERE id=?", (aid,))
      self.assertEqual((a["state"], a["reason"], a["problems"]), ("failed", "it crashed: signal 6 (SIGABRT)", "[]"))
      ev = {e["what"]: e["at"] for e in y.attempt_history("old", aid)}
      self.assertEqual(ev.get("asked"), 3.0)  # (when its job was)
      self.assertEqual((ev.get("running"), ev.get("failed")), (a["started"], a["finished"]))
      self.assertNotIn("cancelled", ev)
      self.assertEqual(y.fix_converted(), 0)  # (once)

  def test_an_outdated_run_stays_outdated_with_its_reason(self):
    y, d = self.convert("old", OLD, JOB)
    with self.sb.patched_env():
      r = self.sb.add_run(y, "old", "n=2", started=1)
      self.sb.add_study("old", OLD, script=JOB.replace("--n {n}\nshipyard_capture -f y", "--n {n} -v\nshipyard_capture -f y"))
      old, new, plan = self.plan(y, d, "old")
      self.assertTrue(y.run_states(old)[r]["why"])
      ids = y.write_attempts("old", plan)
      st = y.repeat_states(new)
    whys = {tuple(st["attempts"][i]["why"]) for i in ids}
    self.assertEqual({st["attempts"][i]["current"] for i in ids}, {"outdated"})
    self.assertTrue(all(w and w[0].startswith("before the conversion: ") for w in whys), whys)

  def test_a_tuning_launch_is_the_warm_up(self):
    y, d = self.convert("tune", TUNE, TUNE_JOB)
    with self.sb.patched_env():
      r = self.sb.add_run(y, "tune", "n=1", started=1, run_dir="/far/tune/n=1/1")
      old, new, plan = self.plan(y, d, "tune")
      self.assertEqual((new.warmup, new.repeats), (1, 2))
      self.assertEqual([(a["rep"], a["warm"], a["state"], a["seq"], a["local"]) for a in plan["attempts"]],
                       [(1, 1, "completed", 0, f"runs/local@default/n=1/{r}"), (2, 0, "completed", 1, f"runs/local@default/n=1/{r}")])
      ids = y.write_attempts("tune", plan)
      st = y.repeat_states(new)
    self.assertEqual(st["counts"], {"collected": 2, "to do": 2})
    self.assertEqual({st["attempts"][i]["current"] for i in ids}, {"yes"})

  def test_two_tuning_launches_each_of_its_step(self):
    job = "#!/bin/bash\n{env}\n" + "".join(f"{{launcher}} {{prefix}}/bin/demo -s {k} --n {{n}}\n" * 2 for k in (1, 2))
    y, d = self.convert("tune", TUNE, job)
    with self.sb.patched_env():
      self.sb.add_run(y, "tune", "n=1")  # (completed, no start kept: it ran)
      old, new, plan = self.plan(y, d, "tune")
    self.assertEqual([x["name"] for x in new.steps], ["demo", "demo_2"])
    self.assertEqual([(json.loads(a["point"])["step"], a["rep"], a["warm"], a["state"]) for a in plan["attempts"]],
                     [("demo", 1, 1, "completed"), ("demo", 2, 0, "completed"), ("demo_2", 1, 1, "completed"), ("demo_2", 2, 0, "completed")])

  def test_how_it_was_converted(self):
    """Of a converted study: what its conversion noted and its problems, worked out again from its backups (its job script
    rewritten since: the backup's); the head says how many problems; one not converted: None."""
    old = OLD + '[[extract]]\nname = "size"\nfile = "kind=a_n={n}/x.a.log"\nregex = "s ([0-9]+)"\n'
    y, d = self.convert("old", old, JOB)
    with self.sb.patched_env():
      self.assertIsNone(y.study_head("old")["converted"])
      y.convert_to_points("old", write=True)
      (d / "job.sh").write_text("#!/bin/bash\necho changed\n")
      c = y.conversion_notes("old")
      self.assertEqual(len(c["problems"]), 1)
      self.assertIn("extract size: kind=a_n={n}/x.a.log is of another point's directory", c["problems"][0])
      self.assertTrue(any("#SBATCH" in x or "dropped" in x for x in c["notes"]), c["notes"])
      self.assertIn('+[[step]]', c["diff"])
      self.assertEqual(y.study_head("old")["converted"], 1)

  def test_written_whole_or_not_at_all(self):
    y, d = self.convert("old", OLD, JOB)
    with self.sb.patched_env():
      self.sb.add_run(y, "old", "n=1", started=1)
      old, new, plan = self.plan(y, d, "old")
      plan["attempts"][-1]["rep"] = None  # (NOT NULL: the last one fails)
      with self.assertRaises(Exception):
        y.write_attempts("old", plan)
      self.assertEqual(y.q("SELECT count(*) n FROM attempts")[0]["n"], 0)
      self.assertEqual(y.q("SELECT count(*) n FROM jobs")[0]["n"], 0)


class ConvertCommandTest(Base):
  """study convert: shown, refused while runs are under way, backups first, written, again after it was cut short."""

  def test_shown_refused_written_and_again(self):
    """Shown first (nothing written), refused while a run is under way, written (backups first), again after it: only
    what is not done yet."""
    y, d = self.convert("old", OLD, JOB)
    with self.sb.patched_env():
      r = self.sb.add_run(y, "old", "n=1", started=1, run_dir="/far/old/n=1/1")
      self.steps(y, r, [step(1, "x in n=1_kind=a", finished=10.0 + 400), step(2, "y in n=1_kind=a"), step(3, "x in n=1_kind=b"), step(4, "y in n=1_kind=b")])
      busy = self.sb.add_run(y, "old", "n=2", state="pending")
      shown = y.convert_to_points("old")
      self.assertIn('-script = "job.sh"', shown["diff"])
      self.assertEqual((shown["jobs"], shown["attempts"], shown["done"]), (2, 8, False))
      self.assertEqual(shown["refused"], "1 of its runs under way (or being copied back): when they ended (or are cancelled)")
      self.assertIn('script = "job.sh"', (d / "study.toml").read_text())
      self.assertFalse(y.convert_to_points("old", write=True)["done"])
      self.assertFalse((d / "study.toml.before-points").exists())
      y.x("UPDATE runs SET state='cancelled' WHERE id=?", (busy,))
      done = y.convert_to_points("old", write=True)
      self.assertEqual((done["done"], done["again"], done["refused"]), (True, False, None))
    self.assertEqual((d / "study.toml.before-points").read_text(), OLD)
    self.assertEqual((d / "job.sh.before-points").read_text(), JOB)
    self.assertTrue((self.sb.state / "shipyard.sqlite.before-points").exists())
    with self.sb.patched_env():
      y = self.sb.yard()
      s = y.study("old")
      self.assertTrue(s.data_points)
      self.assertEqual({x["name"]: x["time"] for x in s.steps}, {"x": "00:15:00", "y": "00:05:00"})  # (x took 400 s: × 2, up to 5 minutes)
      self.assertEqual(y.q("SELECT count(*) n FROM attempts WHERE study='old'")[0]["n"], 8)
      self.assertEqual(y.q("SELECT count(*) n FROM events WHERE what='convert' AND subject='old'")[0]["n"], 1)
      st = y.repeat_states(s)
      self.assertEqual(st["counts"], {"files missing": 4, "not run": 4, "to do": 16})  # (their outputs: none here in this test)
      again = y.convert_to_points("old", write=True)
      self.assertEqual((again["done"], again["again"]), (True, True))
      self.assertEqual(y.q("SELECT count(*) n FROM attempts WHERE study='old'")[0]["n"], 8)

  def test_at_start(self):
    """Any command (and serve) converts every study of the old kind first: its runs under way failed, said; one that does
    not convert stays, said; a study of data points as it is."""
    y, d = self.convert("old", OLD, JOB)
    with self.sb.patched_env():
      done = self.sb.add_run(y, "old", "n=1", started=1)
      busy = self.sb.add_run(y, "old", "n=2", state="running", started=2)
    bad = self.sb.add_study("bad", 'name = "bad"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n[axes]\nn = [1]\n',
                            script="#!/bin/bash\n{launcher} {prefix}/bin/demo\necho after\n{launcher} {prefix}/bin/demo\n")
    r = self.sb.cli("study", "list")
    self.assertIn("shipyard: study old: converted to data points (", r.stderr)
    self.assertIn("1 runs under way are not followed any more: failed", r.stderr)
    with self.sb.patched_env():
      y = self.sb.yard()
      self.assertTrue(y.study("old").data_points)
      self.assertEqual(y.one("SELECT state, error FROM runs WHERE id=?", (busy,)), {"state": "failed", "error": "under way when it was converted"})
      self.assertEqual(y.one("SELECT state FROM runs WHERE id=?", (done,))["state"], "completed")
      self.assertGreater(y.q("SELECT count(*) n FROM attempts WHERE study='old'")[0]["n"], 0)
      bad_now = y.study("bad").data_points
    self.assertEqual("shipyard: study bad: not converted" in r.stderr, not bad_now)
    again = self.sb.cli("study", "list")
    self.assertNotIn("study old:", again.stderr)  # (once)
    shutil.rmtree(bad)

  def test_at_start_one_that_does_not_convert(self):
    """A study that does not convert (a job script per code): its runs under way stay as they are; why said once, not at
    each command (until it is another reason)."""
    self.sb.add_study("percode", 'name = "percode"\ncode = "demo"\ntargets = ["local%default"]\nscript = { demo = "job.sh" }\n[axes]\nn = [1]\n')
    with self.sb.patched_env():
      y = self.sb.yard()
      busy = self.sb.add_run(y, "percode", "n=1", state="running", started=2)
      y.db.close()
    first = self.sb.cli("study", "list")
    self.assertIn("shipyard: study percode: not converted to data points: a job script per code", first.stderr)
    self.assertNotIn("study percode:", self.sb.cli("study", "list").stderr)  # (said once)
    with self.sb.patched_env():
      y = self.sb.yard()
      self.assertFalse(y.study("percode").data_points)
      self.assertEqual(y.one("SELECT state, error FROM runs WHERE id=?", (busy,)), {"state": "running", "error": None})
      y.db.close()
    shutil.rmtree(self.sb.studies / "percode")

  def test_cut_short_after_the_database(self):
    y, d = self.convert("old", OLD, JOB)
    with self.sb.patched_env():
      self.sb.add_run(y, "old", "n=1", started=1)
      old, new, plan = self.plan(y, d, "old")
      y.write_attempts("old", plan)  # (then shipyard was stopped: study.toml as before)
      (d / "study.toml.before-points").write_text(OLD)
      out = y.convert_to_points("old", write=True)
      self.assertTrue(out["done"] and out["again"])
      self.assertEqual(y.q("SELECT count(*) n FROM attempts WHERE study='old'")[0]["n"], 4)  # (none twice)
      self.assertTrue(Study(d / "study.toml", y.config()).data_points)

  def test_its_version_is_the_conversions(self):
    """study.toml as converted: a version of its own (History, the log), not one changed outside shipyard."""
    y, d = self.convert("ver", OLD.replace('name = "old"', 'name = "ver"'), JOB)
    with self.sb.patched_env():
      y.history_sync("studies", "ver")
      y.convert_to_points("ver", write=True)
      y.history_sync("studies", "ver")  # (as the server looks: nothing else found)
      vs = y.q("SELECT n, origin FROM versions WHERE kind='studies' AND name='ver' ORDER BY n")
      ev = y.q("SELECT what, summary FROM events WHERE subject='ver' ORDER BY id")
    self.assertEqual([v["origin"] for v in vs], ["found", "convert"])
    self.assertEqual([(e["what"], e["summary"]) for e in ev][-1:], [("convert", "converted to step scripts: 0 runs → 0 attempts")])  # (one event: the version's)
    from shipyard.events import version_said
    self.assertEqual(version_said("convert", None, 2, ["setup"]), "converted to data points, v2: setup")

  def test_a_study_of_data_points_is_not_converted(self):
    y, d = self.convert("dp", 'code = "demo"\ntargets = ["local%default"]\n[axes]\nn = [1]\n[[step]]\nname = "a"\ntime = "00:05:00"\n'
                        'script = "{launcher} {prefix}/bin/demo\\n"\n', JOB)
    with self.sb.patched_env():
      self.assertEqual(y.convert_to_points("dp", write=True)["refused"], "dp is a study of data points already")


if __name__ == "__main__":
  unittest.main()
