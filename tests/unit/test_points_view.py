"""What the page shows of a study of data points (runs/pointsview.py): its data points by target with their repeats and why,
the attempts behind them in brief, its Runs, the machines not connected where repeats are under way; the study's
summary (the list of studies, its head) by repeat state, done, and Needs attention's outdated and files missing in attempts;
a value no step script uses said so (not of the job script it has none of)."""

from unittest import mock

from tests.unit.test_attcopy import OUT, AttemptCase
from tests.unit.test_pack import steps_of


class PointsViewTest(AttemptCase):
  def test_points_by_target_their_repeats_and_attempts(self):
    self.run_all(bad=True)
    v = self.y.points_view(self.name)
    self.assertEqual((v["targets"], v["axes"], v["steps"]), (["local%default"], ["n", "step"], ["a"]))
    by = {p["slug"]: p for p in v["points"]}
    good, bad = by["step=a_n=1"], by["step=a_n=2"]
    self.assertEqual([(x["rep"], x["state"], x.get("warm", False)) for x in good["slots"]], [(1, "collected", True), (2, "collected", False), (3, "collected", False)])
    self.assertEqual([x["state"] for x in bad["slots"]], ["failed", "not run", "not run"])
    self.assertEqual(bad["slots"][1]["why"], "not run: the warm-up failed (exit 3)")
    self.assertNotIn("attempt", bad["slots"][0])  # (none counts: its newest only)
    a = v["attempts"][bad["slots"][0]["newest"]]
    self.assertEqual((a["state"], a["exit"], a["counts"]), ("failed", "3:0", False))
    self.assertTrue(a["job"])  # (the scheduler's id)
    self.assertEqual(v["counts"], {"collected": 3, "failed": 1, "not run": 2})
    self.assertEqual(list(v["counts"]), ["collected", "failed", "not run"])  # (STATES' order)
    self.assertEqual(v["by_target"], {"local%default": v["counts"]})
    self.assertEqual([c["id"] for c in v["collects"]], [a["collect"]])
    self.assertEqual((v["gone"], v["offline"]), ([], {}))

  def test_a_slot_with_several_attempts_lists_them(self):
    self.run_all(bad=True)
    (self.sb.root / "studies" / self.name / "bad").unlink()
    self.y.rerun(self.name, {"points": ["step=a_n=2"], "states": ["failed", "not run"]})
    v = self.y.points_view(self.name)
    slots = next(p for p in v["points"] if p["slug"] == "step=a_n=2")["slots"]
    self.assertEqual(len(slots[0]["attempts"]), 2)
    self.assertEqual(slots[0]["state"], "queued")

  def test_run_of_outdated_failed_and_collected_again(self):
    """Run… of the chosen: to do, failed, not run and outdated in one Run; of some states only; collected ones only if asked
    (again: replacing the one that counts), of the chosen only."""
    self.run_all(bad=True)
    t, took = "local%default", lambda p: {(x["slug"], x["rep"]) for *_, x in steps_of(p)}
    one = {"slots": [[t, "step=a_n=1", 3]]}  # (collected)
    with self.assertRaisesRegex(ValueError, "none of the repeats chosen is to run .*: 1 collected"):
      self.y.points_plan(self.name, one)
    p = self.y.points_plan(self.name, one, states=["collected"])
    self.assertEqual((took(p), {x["replaces"] for *_, x in steps_of(p)}), ({("step=a_n=1", 3)}, {next(a["id"] for a in self.attempts() if (a["slug"], a["rep"]) == ("step=a_n=1", 3))}))
    for bad in (["collected"], [], ["running"]):  # (collected: of the chosen only)
      with self.subTest(states=bad), self.assertRaisesRegex(ValueError, "Run… of the states"):
        self.y.points_plan(self.name, None, states=bad)
    self.sb.add_study(self.name, OUT.format(name=self.name).replace("echo data", "echo other"))  # (its step script other: n=1's outdated)
    st = {(p["slug"], x["rep"]): x["state"] for p in self.y.points_view(self.name)["points"] for x in p["slots"]}
    self.assertEqual([st[("step=a_n=1", r)] for r in (1, 2, 3)], ["outdated"] * 3)
    sel = {"slots": [[t, "step=a_n=1", 2], [t, "step=a_n=2", 1]]}
    self.assertLessEqual({("step=a_n=1", 2), ("step=a_n=2", 1)}, took(self.y.points_plan(self.name, sel)))  # (both: one Run)
    self.assertEqual(took(self.y.points_plan(self.name, sel, states=["failed"])), {("step=a_n=2", 1)})
    self.assertIn(("step=a_n=1", 3), took(self.y.points_plan(self.name)))  # (nothing chosen: the outdated too)
    self.assertNotIn(("step=a_n=1", 3), took(self.y.points_plan(self.name, states=["failed", "not run"])))

  def test_not_connected_where_repeats_are_under_way(self):
    self.dp()
    self.collect()
    with mock.patch.object(type(self.y), "connections", return_value={"local": {"state": "closed", "ok_at": 1234.0}, "far": {"state": "closed", "ok_at": None}}):
      v = self.y.points_view(self.name)
    self.assertEqual(v["offline"], {"local": {"state": "closed", "since": 1234.0}})  # (far: nothing under way there)

  def test_summary_by_repeat_state_done_and_attention_in_attempts(self):
    s = self.run_all(bad=True)
    out = self.y.study_summary(s)
    self.assertEqual((out["counts"], out["done"], out["points"]), ({"collected": 3, "failed": 1, "not run": 2}, False, True))
    at = self.y.q("SELECT id, job FROM attempts WHERE study=? ORDER BY id", (self.name,))
    jobs = sorted({a["job"] for a in at})
    self.y.x("UPDATE jobs SET node_hours=NULL WHERE study=?", (self.name,))
    self.y.x("UPDATE attempts SET node_hours=NULL WHERE study=?", (self.name,))
    a, b = at[0], next(x for x in at if x["job"] != at[0]["job"])
    self.y.x("UPDATE attempts SET node_hours=0.5 WHERE id=?", (a["id"],))  # (its job's not known: its attempts')
    self.y.x("UPDATE jobs SET node_hours=0.25, target='local%other' WHERE id=?", (b["job"],))  # (as Slurm has it)
    self.y.x("UPDATE attempts SET node_hours=9 WHERE id=?", (b["id"],))  # (of a job with its own: not counted twice)
    out = self.y.points_summary(s)  # (of each machine and environment)
    self.assertEqual((out["node_hours_by"], out["node_hours"]), ({"local%default": 0.5, "local%other": 0.25}, 0.75))
    self.assertGreater(len(jobs), 1)
    good = self.y.q("SELECT * FROM attempts WHERE study=? AND state='completed' ORDER BY id", (self.name,))[0]
    (self.y.attempt_local(s, good) / "out.txt").unlink()  # (an output gone: files missing, Fetch)
    self.y.study_summary(s)
    items, self.y._attn_studies = [], {self.name: s}
    self.y.attn_studies(items, [], ask="here")
    fetch = next(x for x in items if x["kind"] == "fetch")
    self.assertEqual(fetch["text"], "files missing of 1 attempt: Fetch can copy them back")
    self.assertEqual((fetch["runs"], fetch["points"]), ([good["id"]], True))

  def test_done_once_every_repeat_is_collected(self):
    s = self.run_all()
    self.assertEqual(self.y.study_summary(s)["done"], True)
    self.assertEqual(self.y.study_head(self.name)["data_points"], True)

  def test_a_value_no_step_script_uses_is_said(self):
    self.dp()
    self.assertEqual(self.y.study(self.name).unused_values(), [])  # (n: in the step script; it has no job script)
    toml = self.sb.studies / self.name / "study.toml"
    toml.write_text(toml.read_text().replace("n = [1, 2]", "n = [1, 2]\nm = [3, 4]"))
    said = [x["text"] for x in self.y.study(self.name).unused_values()]
    self.assertEqual(said, ["{m} is not used anywhere: its runs with m = 3, 4 are all the same"])


class PointsCommandsTest(AttemptCase):
  """The page's commands on the squares chosen (sel slots: [[target, slug, rep]]): the plan of Run… and Run itself
  of those to run, the bar's commands (pointsview.py points_act), each of those chosen only."""

  def test_the_plan_and_collect_of_the_squares_chosen(self):
    self.run_all(bad=True)
    t = "local%default"
    with self.assertRaisesRegex(ValueError, "none of the repeats chosen is to run .*: 2 collected"):
      self.y.points_plan(self.name, {"slots": [[t, "step=a_n=1", 1], [t, "step=a_n=1", 2]]})
    p = self.y.points_plan(self.name, {"slots": [[t, "step=a_n=2", 1], [t, "step=a_n=2", 3], [t, "step=a_n=1", 2]]})
    self.assertEqual((p["warmups"], p["repeats"]), (1, 1))  # (its warm-up and r2: not r1, not the collected one)
    self.assertTrue(p["text"][0].startswith("Run 2 repeats of 1 data point on 1 machine"))
    r = self.y.points_collect(self.name, {"slots": [[t, "step=a_n=2", 1], [t, "step=a_n=2", 3]]}, note="again")
    self.assertEqual(r["attempts"], 2)
    self.assertEqual(self.y.one("SELECT note FROM batches WHERE id=?", (r["batch"],))["note"], "again")
    self.assertEqual(self.y.points_plan(self.name)["repeats"] + self.y.points_plan(self.name)["warmups"], 1)  # (all to run: r1, not run, left)

  def test_the_commands_on_the_chosen_only(self):
    self.run_all()
    t = "local%default"
    one = {"slots": [[t, "step=a_n=1", 2]]}
    r = self.y.points_act(self.name, "dont_count", one)
    self.assertEqual(r["done"], 1)
    states = {(p["slug"], x["rep"]): x["state"] for p in self.y.points_view(self.name)["points"] for x in p["slots"]}
    self.assertEqual(states[("step=a_n=1", 2)], "to do")
    self.assertEqual(states[("step=a_n=1", 3)], "collected")  # (not chosen: as it was)
    self.assertEqual(self.y.points_act(self.name, "count", one)["done"], 1)
    self.assertEqual(self.y.points_act(self.name, "count", one)["done"], 0)  # (it counts: nothing to do)
    self.assertEqual(self.y.points_act(self.name, "cancel", one)["done"], 0)
    r = self.y.points_act(self.name, "rerun", {"slots": [[t, "step=a_n=2", 3]]}, note="once more")
    self.assertEqual((r["done"], r["jobs"]), (1, 1))
    r = self.y.points_act(self.name, "more", {"slots": [[t, "step=a_n=2", 1]]}, n=2)
    self.assertEqual(r["done"], 2)
    self.assertEqual(len(next(p for p in self.y.points_view(self.name)["points"] if p["slug"] == "step=a_n=2")["slots"]), 5)
    r = self.y.points_act(self.name, "delete", {"slots": [[t, "step=a_n=1", 3]]})
    self.assertEqual((r["done"], r["kept"]), (1, 0))
    with self.assertRaisesRegex(ValueError, "no such command: nope"):
      self.y.points_act(self.name, "nope", one)
    with self.assertRaisesRegex(ValueError, "nothing chosen"):
      self.y.points_act(self.name, "count", {})
