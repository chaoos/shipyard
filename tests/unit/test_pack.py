"""The plan of a Run (runs/pack.py, docs/plan/40-data-points.md §3): shapes, chunks by job_time, the first job (warm-ups,
each with its r1 after it), the array of the other repeats after it, warm-ups there already or waited for, left out and why;
`shipyard study plan` of a study of data points. The rules over random studies: no repeat before its warm-up exited 0,
never two slots of a data point in one job but its warm-ups and r1, job_time respected."""

import json
import random
import unittest

from shipyard.runs.pack import chunked, hms, plan_text, shape_options
from tests.support import Sandbox
from tests.unit.test_repeats import STUDY, T


def steps_of(p):
  """[(job kind, chunk, task, step)] of a plan."""
  out = []
  for sh in p["shapes"]:
    for i, ch in enumerate(sh["chunks"]):
      out += [("first", (sh["target"], tuple(sh["sbatch"]), sh["after"], i), None, x) for x in (ch["first"]["steps"] if ch["first"] else [])]
      for k, tk in enumerate(ch["array"]["tasks"] if ch["array"] else []):
        out += [("task", (sh["target"], tuple(sh["sbatch"]), sh["after"], i), k, x) for x in tk]
  return out


class PureTest(unittest.TestCase):
  def test_shape_options_leave_shipyards_out(self):
    self.assertEqual(shape_options(["--nodes=2", "--time=01:00:00", "-t 5", "--job-name=x", "--partition=gpu", "-o out"]),
                     ("--nodes=2", "--partition=gpu"))

  def test_hms_rounds_up_to_the_minute(self):
    self.assertEqual(hms(61), "00:02:00")
    self.assertEqual(hms(0), "00:01:00")
    self.assertEqual(hms(25 * 3600), "1-01:00:00")

  def test_chunks_fit_the_limit_one_longer_alone(self):
    us = [{"first": 10, "task": 5}, {"first": 10, "task": 5}, {"first": 30, "task": 5}, {"first": 5, "task": 5}]
    self.assertEqual([len(c) for c in chunked(us, 25)], [2, 1, 1])
    self.assertEqual([len(c) for c in chunked(us, None)], [4])


class PackTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def setUp(self):
    self.use(STUDY)

  def use(self, toml):
    self.sb.add_study("dp", toml)
    with self.sb.patched_env():
      self.y = self.sb.yard()
    self.y.x("DELETE FROM attempts")
    self.y.x("DELETE FROM jobs")

  def point(self, slug):
    return next(p for p in self.y.data_points(self.y.study("dp"))[0] if p["slug"] == slug)

  def attempt(self, slug, rep, state="completed", **cols) -> int:
    p = self.point(slug)
    cols = {"study": "dp", "target": T, "pkey": p["key"], "slug": slug, "point": json.dumps(p["values"]), "rep": rep, "warm": int(rep == 1),
            "state": state, "run_env": json.dumps({"fp": p["fp"]}), **cols}
    return self.y.x(f"INSERT INTO attempts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))[0]

  def plan(self, **kw):
    with self.sb.patched_env():
      return self.y.collect_plan("dp", **kw)

  def test_warm_ups_with_r1_then_an_array_of_the_others_after_them(self):
    p = self.plan()
    self.assertEqual((p["warmups"], p["repeats"], p["points"], p["jobs"]), (4, 8, 4, 2))
    [sh] = p["shapes"]
    [ch] = sh["chunks"]
    self.assertEqual([(x["slug"], x["rep"]) for x in ch["first"]["steps"]],
                     [("step=a_n=1", 1), ("step=a_n=1", 2), ("step=a_n=2", 1), ("step=a_n=2", 2),
                      ("step=b_n=1", 1), ("step=b_n=1", 2), ("step=b_n=2", 1), ("step=b_n=2", 2)])
    self.assertEqual([[(x["slug"], x["rep"]) for x in tk] for tk in ch["array"]["tasks"]],
                     [[("step=a_n=1", 3), ("step=a_n=2", 3), ("step=b_n=1", 3), ("step=b_n=2", 3)]])
    self.assertTrue(ch["warm"])
    self.assertEqual(ch["first"]["time"], 8 * 600)  # (no time measured: each its step's limit)
    self.assertEqual(ch["array"]["time"], 4 * 600)
    self.assertEqual([b["state"] for b in p["builds"]], ["never built"])
    self.assertEqual((ch["first"]["limit"], ch["array"]["limit"]), (8 * 600, 4 * 600))  # (their --time: as submitted)
    self.assertEqual((p["single"], p["arrays"], p["per_job"], p["longest"], p["steps"], p["measured"]), (1, 1, [4, 8], 4800, 12, 0))
    self.assertAlmostEqual(p["node_hours_max"], 2.0)  # (1:20 and 0:40, a node)
    self.assertAlmostEqual(p["node_hours"], 2.0)  # (none measured: each step its limit)
    text = plan_text(p)
    self.assertEqual(text[0], "Run 12 repeats of 4 data points on 1 machine: 4 warm-ups, 8 repeats; 1 build first")
    self.assertEqual(text[1], "2 jobs: 1 single job and 1 array (1 task in all); 4–8 steps each; the longest --time 01:20:00")
    self.assertIn("node-hours: at most 2.0 (each job's --time × its nodes), about 2.0 (0 of 12 steps as measured before", text[2])
    self.assertRegex(text[4], r"^  job +warm-up \+ r1 +8 steps +--time 01:20:00 +node-hours ≤ 1\.3, ~1\.3$")
    self.assertRegex(text[5], r"^  array of 1 +a repeat each +4 steps +--time 00:40:00 each +node-hours ≤ 0\.7, ~0\.7, after the job above$")

  def test_a_collected_warm_up_is_not_run_again_its_r1_alone(self):
    self.attempt("step=a_n=1", 1)
    p = self.plan(points=["step=a_n=1"])
    [ch] = p["shapes"][0]["chunks"]
    self.assertEqual([(x["rep"], x["warm"]) for x in ch["first"]["steps"]], [(2, False)])
    self.assertFalse(ch["warm"])  # (nothing to wait for: the array goes at once)
    self.assertEqual(p["left"], {"collected already": 1})

  def test_a_warm_up_under_way_elsewhere_is_waited_for(self):
    jid = self.y.x("INSERT INTO jobs (study, target, state) VALUES ('dp', ?, 'queued')", (T,))[0]
    wid = self.attempt("step=a_n=1", 1, state="queued", job=jid)
    p = self.plan(points=["step=a_n=1"])
    [sh] = p["shapes"]
    self.assertEqual(sh["after"], jid)
    self.assertEqual({x["wait"] for *_, x in steps_of(p)}, {wid})
    [ch] = sh["chunks"]
    self.assertIsNone(ch["first"])
    self.assertEqual([[x["rep"] for x in tk] for tk in ch["array"]["tasks"]], [[2], [3]])
    self.assertEqual(p["left"], {"under way": 1})

  def test_only_the_next_of_each_warm_up_first(self):
    self.attempt("step=a_n=1", 1)
    p = self.plan(only_next=True)
    st = steps_of(p)
    self.assertEqual(sorted((x["slug"], x["rep"]) for _, _, _, x in st),
                     [("step=a_n=1", 2), ("step=a_n=2", 1), ("step=b_n=1", 1), ("step=b_n=2", 1)])
    self.assertTrue(all(kind == "first" for kind, *_ in st))

  def test_left_out_collected_and_never_run(self):
    self.use(STUDY + '[[never]]\nwhen = \'step == "b"\'\nwhy = "not b"\n')
    self.attempt("step=a_n=1", 1)
    p = self.plan()
    self.assertEqual(p["left"], {"never run (not b)": 6, "collected already": 1})
    self.assertEqual(p["points"], 2)
    p = self.plan(states=["collected"])
    self.assertEqual(p["repeats"] + p["warmups"], 1)  # (asked: collected again)
    self.assertEqual(self.plan(states=["collected", "to do"], points=["step=a_n=1"])["left"], {})

  def test_a_rerun_of_an_attempt_replaces_it(self):
    aid = self.attempt("step=a_n=1", 1)
    p = self.plan(attempts=[aid])
    [x] = [x for *_, x in steps_of(p)]
    self.assertEqual((x["rep"], x["replaces"]), (1, aid))
    with self.assertRaises(ValueError) as e:
      self.plan(attempts=[99999])
    self.assertIn("no attempt #99999", str(e.exception))

  def test_the_time_measured_last_times_one_and_a_half(self):
    self.attempt("step=a_n=1", 1, elapsed=60)
    self.attempt("step=a_n=1", 2, elapsed=100)
    p = self.plan(points=["step=a_n=1"])
    [ch] = p["shapes"][0]["chunks"]
    self.assertEqual(ch["first"]["steps"][0]["exp"], 150)
    self.assertEqual((ch["first"]["steps"][0]["measured"], ch["first"]["limit"], p["measured"]), (100, 180, 1))  # (its --time: 150 s up to the minute)
    self.assertAlmostEqual(p["node_hours_max"], 180 / 3600)  # (at most: the --time)
    self.assertAlmostEqual(p["node_hours"], 100 / 3600)  # (about: as measured)

  def test_shapes_by_their_options_steps_of_one_shape_together(self):
    self.use(STUDY.replace('warmup = 1\n', 'warmup = 1\nsbatch = ["--nodes={n}"]\n'))
    p = self.plan()
    self.assertEqual(sorted((sh["sbatch"], sh["points"]) for sh in p["shapes"]), [(["--nodes=1"], 2), (["--nodes=2"], 2)])
    self.assertEqual({sh["nodes"] for sh in p["shapes"]}, {1, 2})
    for sh in p["shapes"]:  # (steps a and b of one n share their jobs)
      self.assertEqual({x["point"]["step"] for x in sh["chunks"][0]["first"]["steps"]}, {"a", "b"})

  def test_chunks_by_job_time_one_longer_alone_left_out(self):
    self.use(STUDY.replace('warmup = 1\n', 'warmup = 1\njob_time = "00:25:00"\n'))
    p = self.plan()
    [sh] = p["shapes"]
    self.assertEqual(len(sh["chunks"]), 4)  # (warm-up + r1: 20 minutes each data point)
    for ch in sh["chunks"]:
      self.assertLessEqual(ch["first"]["time"], 25 * 60)
      self.assertLessEqual(ch["array"]["time"], 25 * 60)
      self.assertEqual(ch["first"]["limit"], 20 * 60)  # (the study's: each job its steps' sum)
    self.assertEqual(p["long"], [])
    self.use(STUDY.replace('warmup = 1\n', 'warmup = 1\njob_time = "00:15:00"\n'))
    p = self.plan()  # (warm-up and r1 together longer, each not: r1 in the array after its warm-up)
    self.assertEqual(p["long"], [])
    for ch in p["shapes"][0]["chunks"]:
      self.assertEqual([x["warm"] for x in ch["first"]["steps"]], [True])
      self.assertEqual(len(ch["array"]["tasks"]), 2)
      self.assertTrue(ch["warm"])
    self.assertEqual((p["warmups"], p["repeats"]), (4, 8))
    self.use(STUDY.replace('warmup = 1\n', 'warmup = 1\njob_time = "00:05:00"\n'))
    p = self.plan()  # (a step longer than a job: left out, said; it would run out of time)
    self.assertEqual((p["steps"], p["jobs"], len(p["long"])), (0, 0, 4))
    self.assertIn("longer than job_time (00:05:00)", p["long"][0])
    self.assertEqual(p["left"], {"longer alone than a job may take (00:05:00)": 12})
    self.assertEqual(p["time_limit"]["need"], 10 * 60)

  def test_the_time_limit_of_each_job_of_a_run(self):
    self.use(STUDY.replace('warmup = 1\n', 'warmup = 1\njob_time = "00:25:00"\n'))
    p = self.plan()
    self.assertEqual((p["jobs"], p["time_limit"]["given"], p["time_limit"]["study"]), (8, None, {T: "00:25:00"}))
    self.assertEqual((p["time_limit"]["need"], p["time_limit"]["fewest"]), (10 * 60, 80 * 60))
    more = self.plan(job_time="01:00:00")  # (longer: more data points in a job, fewer jobs; each its --time)
    self.assertEqual(len(more["shapes"][0]["chunks"]), 2)
    self.assertEqual(more["jobs"], 4)
    self.assertEqual({j["limit"] for ch in more["shapes"][0]["chunks"] for j in (ch["first"], ch["array"])}, {3600})
    self.assertEqual(more["longest"], 3600)
    self.assertIn("time limit of each job: 01:00:00 for this Run (the study's longest job: 00:25:00)", plan_text(more))
    self.assertNotIn("time limit of each job", " ".join(plan_text(p)))
    self.assertEqual(self.plan(job_time="")["jobs"], 8)  # (empty: the study's)
    self.assertEqual(len(self.plan(job_time=hms(80 * 60))["shapes"][0]["chunks"]), 1)  # (fewest from there)
    short = self.plan(job_time="00:15:00")
    self.assertEqual((short["jobs"], short["long"]), (12, []))
    self.assertEqual(self.plan(job_time="00:05:00")["steps"], 0)
    for bad in ("4h", "0", "x:y"):
      with self.assertRaises(ValueError) as e, self.sb.patched_env():
        self.y.collect_plan("dp", job_time=bad)
      self.assertIn("is not a time", str(e.exception))

  def test_up_to_n_repeats_of_each_data_point(self):
    p = self.plan(up_to=2)  # (repeats 3, a warm-up: w1 and r1 of each, r2 left out)
    self.assertEqual((p["warmups"], p["repeats"]), (4, 4))
    self.assertEqual(p["left"], {"past the first 2 of its data point (up to 2)": 4})
    self.assertEqual({x["rep"] for _, _, _, x in steps_of(p)}, {1, 2})
    one = self.plan(up_to=1)  # (the warm-ups only)
    self.assertEqual((one["warmups"], one["repeats"]), (4, 0))
    self.attempt("step=a_n=1", 1, state="completed", warm=1)
    self.attempt("step=a_n=1", 2, state="completed")
    p = self.plan(up_to=2)  # (step=a_n=1 has its 2: none of it; the others their warm-up and r1)
    self.assertNotIn("step=a_n=1", {x["slug"] for _, _, _, x in steps_of(p)})
    self.assertEqual((p["warmups"], p["repeats"]), (3, 3))
    self.assertEqual(self.plan(up_to=3)["repeats"], self.plan()["repeats"])  # (all: as without; step=a_n=1 its r2)
    for bad in (0, 4, "2", True):
      with self.assertRaises(ValueError) as e, self.sb.patched_env():
        self.y.collect_plan("dp", up_to=bad)
      self.assertIn("1 to the study's repeats (3, warm-ups included)", str(e.exception))

  def test_an_attempt_runs_its_step_named_and_limited(self):
    with self.sb.patched_env():
      s = self.y.study("dp")
      rr = self.y.resolve_point(s, self.point("step=b_n=2"), "/R", aid=77, rep=2)
    self.assertIn("srun --job-name=sy77 --time=00:10:00 ", rr["script"])
    self.assertIn("bin/demo -m 2", rr["script"])
    self.assertIn("source '/R/snapshots/", rr["script"])
    self.assertEqual(rr["run_dir"], "/R/studies/dp/runs/local@default/step=b_n=2/77")

  def test_a_step_of_no_limit_of_its_own(self):
    self.use(STUDY.replace('time = "00:10:00"', 'time = "00:00:00"', 1))  # (step a: none of its own)
    with self.sb.patched_env():
      rr = self.y.resolve_point(self.y.study("dp"), self.point("step=a_n=1"), "/R", aid=77, rep=2)
    self.assertIn("srun --job-name=sy77 /R/", rr["script"])  # (no --time: the job's holds)
    self.assertNotIn("--time", rr["script"])
    p = self.plan(points=["step=a_n=1"])  # (not measured, no longest job: not known, a job without --time)
    [ch] = p["shapes"][0]["chunks"]
    self.assertEqual({(x["exp"], x["open"]) for x in ch["first"]["steps"]}, {(0, True)})
    self.assertEqual((ch["first"]["limit"], ch["array"]["limit"]), (0, 0))
    self.assertRegex(plan_text(p)[4], r"--time the machine's")
    self.attempt("step=a_n=1", 1, elapsed=100)  # (measured: 1.5 × that, no limit to cut it)
    [ch] = self.plan(points=["step=a_n=1"])["shapes"][0]["chunks"]
    self.assertEqual({(x["exp"], x["measured"], x["open"]) for x in ch["first"]["steps"]}, {(150, 100, False)})
    self.assertEqual(ch["first"]["limit"], 180)
    self.y.x("DELETE FROM attempts")
    self.use(STUDY.replace('time = "00:10:00"', 'time = "00:00:00"', 1).replace('warmup = 1\n', 'warmup = 1\njob_time = "00:25:00"\n'))
    p = self.plan(points=["step=a_n=1"])  # (not measured: as long as a job may take, a job of its own each)
    self.assertEqual({x["exp"] for *_, x in steps_of(p)}, {25 * 60})
    self.assertEqual({j["limit"] for ch in p["shapes"][0]["chunks"] for j in (ch["first"], ch["array"]) if j}, {25 * 60})
    self.assertEqual(p["long"], [])

  def test_warm_ups_of_a_limit_of_their_own(self):
    self.use(STUDY.replace('time = "00:10:00"', 'time = "00:10:00"\nwarm_time = "00:30:00"', 1))  # (step a's warm-ups: 30 min)
    with self.sb.patched_env():
      s = self.y.study("dp")
      warm = self.y.resolve_point(s, self.point("step=a_n=1"), "/R", aid=77, rep=1, warm=True)
      rep = self.y.resolve_point(s, self.point("step=a_n=1"), "/R", aid=78, rep=2)
    self.assertIn("--time=00:30:00", warm["script"])
    self.assertIn("--time=00:10:00", rep["script"])
    p = self.plan(points=["step=a_n=1", "step=b_n=1"])  # (not measured: each its own limit)
    self.assertEqual({(x["slug"], bool(x["warm"]), x["limit"]) for *_, x in steps_of(p)},
                     {("step=a_n=1", True, 1800), ("step=a_n=1", False, 600), ("step=b_n=1", True, 600), ("step=b_n=1", False, 600)})
    old = json.dumps({"fp": "before"})  # (of another environment: to be warmed up again)
    self.attempt("step=a_n=1", 1, elapsed=1000, run_env=old)  # (a warm-up took 1000 s: its warm-ups 1.5 × that, its repeats as yet the same, cut at 10 min)
    p = self.plan(points=["step=a_n=1"])
    self.assertEqual({(bool(x["warm"]), x["exp"]) for *_, x in steps_of(p)}, {(True, 1500), (False, 600)})
    self.attempt("step=a_n=1", 2, elapsed=100, run_env=old)  # (a repeat took 100 s: its repeats from that)
    p = self.plan(points=["step=a_n=1"])
    self.assertEqual({(bool(x["warm"]), x["exp"]) for *_, x in steps_of(p)}, {(True, 1500), (False, 150)})
    self.use(STUDY.replace('time = "00:10:00"', 'time = "00:10:00"\nwarm_time = "00:00:00"', 1))  # (its warm-ups: none of their own)
    p = self.plan(points=["step=a_n=1"])
    self.assertEqual({(bool(x["warm"]), x["limit"], x["open"]) for *_, x in steps_of(p)}, {(True, 0, True), (False, 600, False)})
    with self.sb.patched_env():
      d = self.y.step_times("dp", "a")
    self.assertEqual((d["limit"], d["warm_limit"]), ("00:10:00", "00:00:00"))

  def test_what_a_step_took_on_each_machine(self):
    self.attempt("step=a_n=1", 1, elapsed=60)
    self.attempt("step=a_n=1", 2, elapsed=100)
    self.attempt("step=a_n=2", 2, state="timeout", elapsed=600)
    self.attempt("step=a_n=2", 3, state="failed", elapsed=5)  # (failed: says nothing of its time)
    self.attempt("step=b_n=1", 2, elapsed=7)
    self.attempt("step=a_n=1", 3, target="local%e2", elapsed=50)  # (no longer a target of the study's: its times still)
    with self.sb.patched_env():
      d = self.y.step_times("dp", "a")
    self.assertEqual((d["step"], d["limit"], d["warm_limit"], d["key"]), ("a", "00:10:00", "00:10:00", None))
    self.assertEqual([(t["target"], t["points"]) for t in d["targets"]], [(T, 2), ("local%e2", 0)])
    self.assertEqual([(x["s"], x["warm"], x["rep"], x["state"]) for x in d["targets"][0]["samples"]],
                     [(60, True, 1, "completed"), (100, False, 2, "completed"), (600, False, 2, "timeout")])
    key = self.point("step=a_n=1")["key"]
    with self.sb.patched_env():
      d = self.y.step_times("dp", key=key)  # (a data point's: its step's limit, its own times)
    self.assertEqual((d["step"], d["slug"], [len(t["samples"]) for t in d["targets"]]), ("a", "step=a_n=1", [2, 1]))
    with self.sb.patched_env():
      self.assertEqual(self.y.step_times("dp", "b")["targets"][0]["samples"][0]["s"], 7)
      with self.assertRaises(Exception) as e:
        self.y.step_times("dp", "c")
    self.assertIn("no step c", str(e.exception))

  def test_not_a_study_of_data_points(self):
    self.sb.add_study("old")  # (one of runs, written after the CLI converted those there were)
    with self.assertRaises(ValueError) as e, self.sb.patched_env():
      self.y.collect_plan("old")
    self.assertIn("not a study of data points", str(e.exception))

  def test_the_rules_over_random_studies(self):
    rnd = random.Random(7)
    for case in range(12):
      w = rnd.randint(0, 2)
      n = rnd.randint(w + 1, w + 3)
      jt = rnd.choice([None, "00:25:00", "00:45:00", "01:30:00"])
      self.use(STUDY.replace("repeats = 3\nwarmup = 1\n", f"repeats = {n}\nwarmup = {w}\n" + (f'job_time = "{jt}"\n' if jt else "")))
      for slug in ("step=a_n=1", "step=a_n=2", "step=b_n=1", "step=b_n=2"):
        for rep in range(1, n + 1):
          st = rnd.choice([None, None, "completed", "failed", "queued"])
          if st:
            self.attempt(slug, rep, state=st, warm=int(rep <= w))
      p = self.plan(only_next=rnd.random() < 0.2)
      st = self.y.repeat_states(self.y.study("dp"))["points"]
      by_job = {}
      for kind, chunk, task, x in steps_of(p):
        by_job.setdefault((kind, chunk, task), []).append(x)
      shapes = {(sh["target"], tuple(sh["sbatch"]), sh["after"]): sh for sh in p["shapes"]}
      for (kind, chunk, task), xs in by_job.items():
        mine = {}
        for x in xs:
          mine.setdefault(x["key"], []).append(x)
        for key, ys in mine.items():
          if kind == "task":  # (rule 2: one slot of a data point in an array task)
            self.assertEqual(len(ys), 1, (case, ys))
          else:  # (its warm-ups, then at most one repeat)
            self.assertLessEqual(sum(not y["warm"] for y in ys), 1, case)
            self.assertEqual([y["warm"] for y in ys], sorted((y["warm"] for y in ys), reverse=True), case)
          # rule 1: a repeat only after a warm-up that will run before it, or one collected, or one waited for
          slots = st[(T, key)]["slots"]
          for y in ys:
            if y["warm"] or not w:
              continue
            collected = any(z["warm"] and z["state"] in ("collected", "files missing") for z in slots)
            sh = shapes[chunk[:3]]
            ch = sh["chunks"][chunk[3]]
            warm_first = bool(ch["first"]) and any(z["warm"] and z["key"] == key for z in ch["first"]["steps"])
            self.assertTrue(collected or sh["after"] or (warm_first and (kind == "first" or ch["warm"])), (case, y["slug"], y["rep"]))
      if jt:  # (job_time: but a data point longer alone)
        lim = int(jt[:2]) * 3600 + int(jt[3:5]) * 60
        for sh in p["shapes"]:
          for ch in sh["chunks"]:
            keys = {x["key"] for x in (ch["first"]["steps"] if ch["first"] else []) + [y for tk in (ch["array"]["tasks"] if ch["array"] else []) for y in tk]}
            if len(keys) > 1:
              self.assertLessEqual(ch["first"]["time"] if ch["first"] else 0, lim, case)
              self.assertLessEqual(ch["array"]["time"] if ch["array"] else 0, lim, case)

  def test_cli_plan_of_data_points(self):
    r = self.sb.cli("study", "plan", "dp", "--next")
    self.assertIn("Run 4 repeats of 4 data points", r.stdout)
    r = self.sb.cli("study", "plan", "dp", "--point", "step=a_n=1", "--state", "to do")
    self.assertIn("Run 3 repeats of 1 data point on 1 machine: 1 warm-up, 2 repeats", r.stdout)
    self.assertIn("2 jobs: 1 single job and 1 array (1 task in all); 1–2 steps each", r.stdout)
    r = self.sb.cli("study", "plan", "dp", "--point", "step=a_n=9", check=False)  # (not one of the study: said, as the old submit did)
    self.assertNotEqual(r.returncode, 0)
    self.assertIn("dp: no data point step=a_n=9", r.stdout + r.stderr)
    r = self.sb.cli("study", "plan", "dp", "--up-to", "2")
    self.assertIn("Run 8 repeats of 4 data points on 1 machine: 4 warm-ups, 4 repeats", r.stdout)
    self.assertIn("4 past the first 2 of its data point (up to 2)", r.stdout)
    r = self.sb.cli("study", "plan", "dp", "--job-time", "00:25:00")
    self.assertIn("time limit of each job: 00:25:00 for this Run (the study's longest job: no limit)", r.stdout)

if __name__ == "__main__":
  unittest.main()
