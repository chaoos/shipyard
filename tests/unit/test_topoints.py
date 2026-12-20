"""The runs of a study converted to step scripts as jobs and attempts (runs/topoints.py, docs/plan/40-data-points.md §7):
each run a job, each of its points × step scripts an attempt; its state the launch's job step (Slurm, its capture), else the
run's; its slot the run's (a tuning launch: the warm-up); current stays current, outdated stays so with its reason; several
steps in one directory: each attempt its own, with hard links; written in one transaction."""

import json
import tomllib
import unittest

from tests.support import Sandbox
from shipyard.runs.topoints import matched, step_state, without_step
from shipyard.studies import SUBMIT_FAILED, Study
from shipyard.studies.convert import convert_study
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

  def test_a_name_of_before(self):
    self.assertEqual(without_step("step=x_n=1_kind=a", "x"), "n=1_kind=a")
    self.assertEqual(without_step("code=demo_step=x_n=1", "x"), "code=demo_n=1")


class ToPointsTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def setUp(self):
    for t in ("attempts", "jobs", "runs", "run_steps", "batches"):
      with self.sb.patched_env():
        self.sb.yard().x(f"DELETE FROM {t}")

  def convert(self, name, toml, job):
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

  def test_runs_of_several_points_and_steps(self):
    y, d = self.convert("old", OLD, JOB)
    with self.sb.patched_env():
      b = y.x("INSERT INTO batches (study, kind, created) VALUES ('old', 'run', 1)")[0]
      r1 = self.sb.add_run(y, "old", "n=1", warm=1, started=1, run_dir="/far/old/n=1/1", batch=b)
      y.x("UPDATE runs SET points=? WHERE id=?", (json.dumps([{"slug": "n=1_kind=a", "values": {"n": 1, "kind": "a"}, "metrics": {"tx": 1.5, "ty": 2.5}},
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
    self.assertEqual(json.loads(a["metrics"]), {"tx": 1.5})  # (its step's values only)
    self.assertEqual(a["link"], {"src": str(here), "patterns": ["x.*.log"]})
    with self.sb.patched_env():
      ids = y.write_attempts("old", plan)
      self.assertEqual(y.link_attempts(new, plan, ids), 2)
      self.assertEqual(y.link_attempts(new, plan, ids), 0)  # (again: what is there stays)
      mine = new.runs_dir / "local@default" / a["slug"] / str(ids[plan["attempts"].index(a)])
      self.assertEqual(sorted(p.name for p in mine.iterdir()), ["x.a.log"])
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


if __name__ == "__main__":
  unittest.main()
