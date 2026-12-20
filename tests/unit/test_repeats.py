"""What each repeat of a study of data points is now (runs/repeats.py, docs/plan/40-data-points.md §1): its data points (with
their build, never-run rules, what an attempt of each would run), the slots of each (warm-ups first, N more), the attempt that
counts (Rerun replaces once it succeeds), and each repeat's state: collected, files missing, outdated, failed, not run,
running, queued, to do, never run."""

import json
import unittest

from tests.support import Sandbox
from tests.unit.test_step_scripts import Loose

STUDY = '''\
name = "dp"
code = "demo"
targets = ["local%default"]
repeats = 3
warmup = 1
[axes]
n = [1, 2]
[[step]]
name = "a"
time = "00:10:00"
script = "{launcher} {prefix}/bin/demo --n {n}\\n"
[[step]]
name = "b"
time = "00:10:00"
script = "{launcher} {prefix}/bin/demo -m {n}\\n"
'''
T = "local%default"


class RepeatsTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def setUp(self):
    self.sb.add_study("dp", STUDY)
    with self.sb.patched_env():
      self.y = self.sb.yard()
    self.y.x("DELETE FROM attempts")
    self.y.x("DELETE FROM jobs")

  def study(self):
    return self.y.study("dp")

  def point(self, slug):
    return next(p for p in self.y.data_points(self.study())[0] if p["slug"] == slug)

  def attempt(self, slug, rep, state="completed", fp=None, job=None, **cols) -> int:
    p = self.point(slug)
    cols = {"study": "dp", "target": T, "pkey": p["key"], "slug": slug, "point": json.dumps(p["values"]), "rep": rep, "warm": int(rep == 1),
            "state": state, "job": job, "run_env": json.dumps({"fp": p["fp"] if fp is None else fp}), **cols}
    return self.y.x(f"INSERT INTO attempts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))[0]

  def slots(self, slug, **kw):
    st = self.y.repeat_states(self.study(), **kw)
    return [(x["state"], x["why"]) for x in st["points"][(T, self.point(slug)["key"])]["slots"]], st

  def test_the_data_points_and_their_slots(self):
    pts, problems = self.y.data_points(self.study())
    self.assertEqual(problems, [])
    self.assertEqual([p["slug"] for p in pts], ["step=a_n=1", "step=a_n=2", "step=b_n=1", "step=b_n=2"])
    self.assertEqual({p["instance"] for p in pts}, {"default"})
    self.assertEqual(len({p["fp"] for p in pts}), 2)  # (what runs: the step script; n is the data point's own)
    st = self.y.repeat_states(self.study())
    self.assertEqual(st["counts"], {"to do": 12})
    sl = st["points"][(T, pts[0]["key"])]["slots"]
    self.assertEqual([(x["rep"], x["warm"]) for x in sl], [(1, True), (2, False), (3, False)])

  def test_collected_then_outdated_by_a_change_then_accepted(self):
    aid = self.attempt("step=a_n=1", 1)
    self.assertEqual(self.slots("step=a_n=1")[0], [("collected", None), ("to do", None), ("to do", None)])
    st = self.y.repeat_states(self.study())
    self.assertTrue(st["attempts"][aid]["counts"])
    self.assertEqual(st["points"][(T, self.point("step=a_n=1")["key"])]["slots"][0]["attempt"], aid)
    self.sb.add_study("dp", STUDY.replace("--n {n}", "--n {n} --more"))
    sl, st = self.slots("step=a_n=1")
    self.assertEqual(sl[0][0], "outdated")
    self.assertFalse(st["attempts"][aid]["counts"])
    self.assertEqual(self.slots("step=b_n=1")[0][0], ("to do", None))  # (step b did not change)
    old = json.loads(self.y.q("SELECT run_env FROM attempts WHERE id=?", (aid,))[0]["run_env"])["fp"]
    self.y.x("INSERT INTO attempt_accepted (attempt, fp_then, fp_now, at) VALUES (?, ?, ?, 1)", (aid, old, self.point("step=a_n=1")["fp"]))
    sl, st = self.slots("step=a_n=1")
    self.assertEqual(sl[0][0], "collected")
    self.assertEqual(st["attempts"][aid]["current"], "accepted")

  def test_what_a_machine_has_instead_is_what_runs(self):
    fp = self.point("step=a_n=1")["fp"]
    self.sb.add_study("dp", STUDY.replace("[axes]", 'setup = "export A=1\\n"\n[axes]'))
    with_setup = self.point("step=a_n=1")["fp"]
    self.assertNotEqual(with_setup, fp)
    for more, same in (('setup = "export A=1\\n"\n', True), ('setup = "export A=2\\n"\n', False), ('sbatch = ["--exclusive"]\n', False),
                       ('tasks = 4\n', False), ('job_time = "02:00:00"\n', True)):  # (the longest job: how jobs are cut, not what runs)
      self.sb.add_study("dp", STUDY.replace("[axes]", 'setup = "export A=1\\n"\n[axes]') + '[[machine]]\nmachines = ["local"]\n' + more)
      self.assertEqual(self.point("step=a_n=1")["fp"] == with_setup, same, more)

  def test_a_rerun_replaces_once_it_succeeds(self):
    old = self.attempt("step=a_n=1", 2)
    new = self.attempt("step=a_n=1", 2, "running", replaces=old)
    sl, st = self.slots("step=a_n=1")
    self.assertEqual(sl[1], ("collected", f"#{new} running (a rerun)"))
    self.y.x("UPDATE attempts SET state='failed', error='boom' WHERE id=?", (new,))
    sl, st = self.slots("step=a_n=1")
    self.assertEqual(sl[1], ("collected", None))  # (failed: the old one counts still)
    self.assertEqual(st["points"][(T, self.point("step=a_n=1")["key"])]["slots"][1]["attempt"], old)
    self.y.x("UPDATE attempts SET state='completed' WHERE id=?", (new,))
    st = self.y.repeat_states(self.study())
    x = st["points"][(T, self.point("step=a_n=1")["key"])]["slots"][1]
    self.assertEqual((x["attempt"], x["attempts"]), (new, [old, new]))

  def test_what_the_newest_attempt_says(self):
    self.attempt("step=a_n=1", 1, "failed", error="aborted (exit 134)")
    self.attempt("step=a_n=1", 2, "not run", reason="warm-up failed")
    self.attempt("step=a_n=1", 3, "queued", reason="Priority")
    self.assertEqual(self.slots("step=a_n=1")[0], [("failed", "aborted (exit 134)"), ("not run", "warm-up failed"), ("queued", "Priority")])
    self.attempt("step=a_n=2", 1, "running")
    self.attempt("step=a_n=2", 2, "submission failed")
    self.attempt("step=a_n=2", 3, "cancelled")
    self.assertEqual(self.slots("step=a_n=2")[0], [("running", None), ("failed", "submission failed"), ("not run", "cancelled")])

  def test_not_to_count(self):
    aid = self.attempt("step=a_n=1", 1, dont_count=1)
    self.assertEqual(self.slots("step=a_n=1")[0][0], ("to do", f"#{aid} not to count"))
    bid = self.y.x("INSERT INTO batches (study, kind, created, counts) VALUES ('dp', 'collect', 0, 0)")[0]
    jid = self.y.x("INSERT INTO jobs (study, target, batch, kind) VALUES ('dp', ?, ?, 'warm')", (T, bid))[0]
    b = self.attempt("step=a_n=2", 1, job=jid)
    self.assertEqual(self.slots("step=a_n=2")[0][0], ("to do", f"#{b} of a Collect that is not to count"))
    self.y.x("UPDATE attempts SET do_count=1 WHERE id=?", (b,))
    self.assertEqual(self.slots("step=a_n=2")[0][0], ("collected", None))

  def test_n_more_adds_slots(self):
    self.attempt("step=a_n=1", 5, "queued")
    sl, st = self.slots("step=a_n=1")
    self.assertEqual([x[0] for x in sl], ["to do", "to do", "to do", "to do", "queued"])

  def test_never_run_and_what_was_collected_there(self):
    self.attempt("step=a_n=2", 1)
    self.sb.add_study("dp", STUDY + '[[never]]\nwhen = "n == 2"\nwhy = "too big"\n')
    self.assertEqual(self.slots("step=a_n=2")[0], [("collected", None), ("never run", "too big"), ("never run", "too big")])
    self.assertEqual(self.point("step=b_n=2")["never"], "too big")
    self.assertIsNone(self.point("step=b_n=1")["never"])

  def test_files_missing_and_an_attempt_no_longer_in_the_study(self):
    aid = self.attempt("step=a_n=1", 1)
    self.assertEqual(self.slots("step=a_n=1", missing={aid: [{"what": "log"}]})[0][0][0], "files missing")
    gone = self.attempt("step=a_n=2", 1)
    self.sb.add_study("dp", STUDY.replace("n = [1, 2]", "n = [1]"))
    st = self.y.repeat_states(self.study())
    self.assertEqual(st["gone"], [gone])
    self.assertIsNone(st["attempts"][gone]["key"])
    self.assertEqual(st["counts"], {"collected": 1, "to do": 5})

  def test_a_step_with_a_problem(self):
    self.sb.add_study("dp", STUDY.replace("-m {n}", "-m {n}\\n{launcher} again"))
    pts, problems = self.y.data_points(self.study())
    self.assertTrue(problems[0].startswith("step b: it launches"))
    self.assertEqual([bool(p["problem"]) for p in pts], [False, False, True, True])


class MachinesTest(Loose):
  def test_a_machines_version_with_a_problem_is_of_that_machine_only(self):
    s = self.load(STUDY.replace('targets = ["local%default"]', 'targets = ["local%default", "local%other"]')
                  + '[[step.machines]]\nmachines = ["local%other"]\nscript = "{launcher} x\\n{launcher} y\\n"\n')
    with self.sb.patched_env():
      pts, _ = self.sb.yard().data_points(s)
    self.assertEqual({(p["target"], p["step"]): bool(p["problem"]) for p in pts if p["values"]["n"] == 1},
                     {("local%default", "a"): False, ("local%default", "b"): False, ("local%other", "a"): False, ("local%other", "b"): True})


if __name__ == "__main__":
  unittest.main()
