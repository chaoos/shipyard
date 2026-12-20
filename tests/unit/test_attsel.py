"""Results, Post-process and Plot of a study of data points (runs/attsel.py, docs/plan/40-data-points.md §5): its attempts
as the rows a selection takes: current (the attempt that counts of each repeat), latest (the newest completed of each
repeat), all, collects:N, where; Post-process's rows and ticks of attempts; results.csv the same rows."""

import csv
import io
import tomllib

from tests.unit.test_attcopy import AttemptCase


class AttemptSelectTest(AttemptCase):
  def rows(self, data=None):
    r = self.y.selection_results(self.name, data)
    return r, sorted((x["slug"], x["rep"], x["state"], x["run"]) for x in r["rows"])

  def test_a_selection_takes_attempts(self):
    s = self.run_all(bad=True)  # (n=2's warm-up failed: its repeats not run)
    atts = {(a["slug"], a["rep"]): a for a in self.attempts()}
    _, cur = self.rows()
    self.assertEqual([x[:3] for x in cur], [("step=a_n=1", 1, "completed"), ("step=a_n=1", 2, "completed"), ("step=a_n=1", 3, "completed")])
    self.assertEqual(list(csv.DictReader(io.StringIO(self.y.selection_results(self.name)["csv"]))),
                     list(csv.DictReader(io.StringIO(s.results.read_text()))))  # (Current: results.csv's rows)
    _, every = self.rows("all")
    self.assertEqual(len(every), 4)  # (and the failed warm-up; not run: no data)
    self.assertIn(("step=a_n=2", 1, "failed", atts[("step=a_n=2", 1)]["id"]), every)
    bid = self.y.q("SELECT id FROM batches WHERE study=?", (self.name,))[0]["id"]
    self.assertEqual(self.rows(f"collects:{bid}")[1], every)
    r, none = self.rows(f"collects:{bid + 5}")
    self.assertEqual((none, r["said"]), ([], [f"no Collect #{bid + 5} (deleted?)"]))
    self.assertEqual(self.rows("all where state=failed step=a")[1], [("step=a_n=2", 1, "failed", atts[("step=a_n=2", 1)]["id"])])
    self.assertEqual(self.rows("all where batch=#%d n=1" % bid)[1], cur)

  def test_the_columns_of_an_attempt(self):
    """Which attempt a row is (ATTEMPT_COLUMNS: attempt, collect; no run, batch, submitted_as); where by them."""
    from shipyard.studies import ATTEMPT_COLUMNS
    s = self.run_all()
    rows = list(csv.DictReader(io.StringIO(s.results.read_text())))
    self.assertEqual(tuple(rows[0])[-len(ATTEMPT_COLUMNS):], ATTEMPT_COLUMNS)
    self.assertFalse({"run", "batch", "submitted_as"} & set(rows[0]))
    bid = self.y.q("SELECT id FROM batches WHERE study=?", (self.name,))[0]["id"]
    ids = {a["id"] for a in self.attempts()}  # (the warm-ups too: warmup yes)
    self.assertEqual({(int(r["attempt"]), r["collect"], r["current"]) for r in rows}, {(i, str(bid), "yes") for i in ids})
    one = min(ids)
    self.assertEqual([x[3] for x in self.rows(f"all where attempt=#{one}")[1]], [one])
    self.assertEqual(len(self.rows(f"all where collect=#{bid} warmup=no")[1]), len([a for a in self.attempts() if not a["warm"]]))
    self.assertEqual(self.rows(f"all where collect=#{bid + 5}")[1], [])

  def test_latest_of_each_repeat(self):
    self.run_all()
    a = next(x for x in self.attempts() if x["slug"] == "step=a_n=1" and x["rep"] == 2)
    self.y.count_attempts(self.name, [a["id"]], off=True)  # (no longer counts: Current leaves it out, Latest not)
    self.assertNotIn(a["id"], [x[3] for x in self.rows()[1]])
    _, latest = self.rows("latest")
    self.assertEqual(len(latest), 6)  # (a row per repeat)
    self.assertIn(a["id"], [x[3] for x in latest])

  def test_post_process_rows_and_ticks_of_attempts(self):
    self.run_all()
    post = {"extract": [{"name": "t", "regex": "t=([0-9]+)", "how": "regex"}]}
    p = self.y.process_preview(self.name, post)
    self.assertEqual(p["total"], 4)  # (without the warm-ups)
    self.assertEqual({x["metrics"]["t"] for x in p["runs"]}, {17, 27})
    self.assertTrue(all(x["in"] for x in p["runs"]))
    self.assertEqual(p["file"]["rel"], "stdout")
    a = p["runs"][0]
    self.assertEqual(self.y.process_preview(self.name, post, run_id=p["runs"][1]["id"])["file"]["run"], p["runs"][1]["id"])  # (the file of an attempt: #ID)
    self.assertEqual(self.y.dont_count(self.name, [[a["id"], None]]), 1)  # (a tick: the attempt not to count)
    self.assertEqual(self.y.q("SELECT dont_count FROM attempts WHERE id=?", (a["id"],))[0]["dont_count"], 1)
    self.assertFalse(next(x for x in self.y.process_preview(self.name, post)["runs"] if x["id"] == a["id"])["in"])
    every = self.y.process_preview(self.name, post, every=True)
    self.assertEqual(every["axes"], ["step", "n"])
    self.assertEqual(every["total"], 6)

  def test_step_of_a_value_kept_through_post_process(self):
    self.dp()
    f = self.y.study_entry(self.name)[0]
    before = tomllib.loads(f.read_text())
    form = self.y.form_to_change(self.name)
    self.assertEqual([(e["name"], e["step"]) for e in form["extract"]], [("t", "a")])
    self.y.save_post(self.name, {"extract": form["extract"], "derive": [{"name": "t2", "expr": "t * 2", "step": "a"}]})
    s = self.y.study(self.name)
    self.assertEqual([(e["name"], e.get("step")) for e in s.extract], [("t", "a")])
    self.assertEqual([(d["name"], d.get("step")) for d in s.derive_cols], [("t2", "a")])
    after = tomllib.loads(f.read_text())
    self.assertEqual({k: v for k, v in after.items() if k != "derive"}, before)  # (its step scripts and the rest: as they were)
    self.y.save_plots(self.name, [{"name": "t", "x": "n", "y": ["t"], "fixed": {"step": "a"}}])
    self.assertEqual([(p["name"], p["fixed"]) for p in tomllib.loads(f.read_text())["plot"]], [("t", {"step": "a"})])
