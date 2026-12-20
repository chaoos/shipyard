"""What the page shows of a study of data points (runs/pointsview.py): its data points by target with their repeats and why,
the attempts behind them in brief, its Collects, the machines not connected where repeats are under way; the study's
summary (the list of studies, its head) by repeat state, done, and Needs attention's outdated and files missing in attempts;
a value no step script uses said so (not of the job script it has none of)."""

from unittest import mock

from tests.unit.test_attcopy import AttemptCase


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
