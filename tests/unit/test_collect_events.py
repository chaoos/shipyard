"""A Collect in the log and Needs attention (docs/plan/40-data-points.md §5) with the fake Slurm: batch_done once its attempts
all ended ('#3 done: 3 ✓, 1 failed (exit 3), 2 not run'), its failed attempts an item (Rerun… deals with it), one done and not
looked at an item, its attempts pending long stuck; the events of Collect…, Rerun…, N more…, the curation's."""

import json
import time

from tests.unit.test_curate import N1, N2, CurateCase


class CollectEventsTest(CurateCase):
  def events(self, what):
    return self.y.q("SELECT * FROM events WHERE what=? AND subject=? ORDER BY id", (what, self.name))

  def items(self):
    items = []
    self.y.attn_batches(float(self.y.setting("events_began")), items)
    self.y.attn_stuck(items)
    return [x for x in items if x.get("study") == self.name]

  def test_done_with_failures_an_event_and_an_item_until_rerun_collects_them(self):
    self.run_all(bad=True)
    bid = self.jobs_()[0]["batch"]
    self.y.sweep_batches()
    (e,) = self.events("batch_done")
    self.assertEqual((json.loads(e["refs"]), e["attention"]), ({"batch": bid}, 1))
    self.assertTrue(e["summary"].startswith(f"#{bid} done: 3 ✓, 1 failed (exit 3), 2 not run"), e["summary"])
    self.y.sweep_batches()
    self.assertEqual(len(self.events("batch_done")), 1)  # (once)
    (x,) = self.items()
    self.assertEqual((x["item"], x["kind"]), (f"batch:{bid}", "failed"))
    self.assertEqual(x["text"], f"Collect #{bid}: 1 of 6 attempts failed (exit 3), 2 not run")
    self.assertEqual([a["act"] for a in x["acts"]], ["open", "rerun"])
    self.assertEqual(sorted(x["runs"]), sorted(a["id"] for a in self.attempts() if a["slug"] == N2))
    (self.sb.root / "studies" / self.name / "bad").unlink()
    r = self.y.rerun(self.name, {"points": [N2]})
    self.again()
    self.y.sweep_batches()
    self.assertTrue(self.events("batch_done")[-1]["summary"].startswith(f"#{r['batch']} done: 3 ✓"))
    self.assertEqual({x["item"]: x["kind"] for x in self.items()}, {f"batch:{bid}": "done", f"batch:{r['batch']}": "done"})  # (its failures dealt with)
    self.y.looked_at(batches=[bid, r["batch"]])
    self.assertEqual(self.items(), [])

  def test_pending_long_stuck(self):
    self.dp()
    (self.slurm / "gate").touch()
    try:
      self.collect()
      self.go(2)
      self.y.x("UPDATE jobs SET submitted=? WHERE study=?", (time.time() - 2 * 86400, self.name))
      bid = self.jobs_()[0]["batch"]
      (x,) = self.items()
      self.assertEqual((x["item"], x["kind"], x["href"], x["points"]), (f"stuck:{bid}", "stuck", f"#/runs/{self.name}/points", True))
      self.assertTrue(x["text"].startswith(f"#{bid}: 6 attempts pending for 2 d"), x["text"])
      self.y.sweep_stuck()
      (e,) = self.events("stuck")
      self.assertTrue(e["summary"].startswith(f"#{bid}: 6 attempts pending"))
      self.y.sweep_batches()
      self.assertEqual(self.events("batch_done"), [])  # (under way)
    finally:
      (self.slurm / "gate").unlink()

  def test_events_of_collect_rerun_more_and_the_curation(self):
    self.run_all()
    self.assertTrue(self.events("collect")[0]["summary"].startswith("Collect… → #"))
    a = self.att(N1, 2)
    self.y.rerun(self.name, {"attempts": [a["id"]]}, note="again")
    self.y.more(self.name, {"points": [N2]}, 1)
    self.assertEqual([e["summary"].split(" → ")[0] for e in self.events("collect")], ["Collect…", "Rerun…", "N more…"])
    self.assertIn(": again", self.events("collect")[1]["summary"])
    self.y.cancel_attempts(self.name, {"states": ["to do"]})  # (states: not of cancel)
    self.assertTrue(self.events("cancel")[-1]["summary"].startswith("cancelled 2 attempts"), self.events("cancel")[-1]["summary"])
    self.y.count_attempts(self.name, [a["id"]], off=True)
    self.assertEqual(self.events("dont_count")[-1]["summary"], f"not to count: attempt #{a['id']}")
    bid = self.jobs_()[0]["batch"]
    self.y.count_collect(self.name, bid, off=True)
    self.assertEqual(self.events("dont_count")[-1]["summary"], f"#{bid} does not count (6 attempts)")
    self.y.delete_attempts(self.name, {"points": [N2]})
    self.assertTrue(self.events("delete")[-1]["summary"].startswith("deleted 4 attempts (here)"), self.events("delete")[-1]["summary"])
    e = self.events("delete")[-1]
    self.assertIn(("machine", "local"), {(r["kind"], r["name"]) for r in self.y.q("SELECT kind, name FROM event_of WHERE event=?", (e["id"],))})

  def test_batch_items_a_converted_run_once_an_old_view_made_anew(self):
    from shipyard.common import BATCH_ITEMS
    self.run_all()
    bid = self.jobs_()[0]["batch"]
    self.assertEqual(self.y.one("SELECT sql FROM sqlite_master WHERE name='batch_items'")["sql"], BATCH_ITEMS)  # (as written: compared at open)
    rid = self.y.x("INSERT INTO runs (study, target, pkey, rep, state, batch) VALUES (?, 'local%default', '{}', 1, 'failed', ?)", (self.name, bid))[0]
    n = lambda: self.y.one("SELECT COUNT(*) AS n FROM batch_items WHERE batch=?", (bid,))["n"]  # noqa: E731
    self.assertEqual(n(), 7)
    self.y.x("UPDATE jobs SET old_run=? WHERE id=?", (rid, self.jobs_()[0]["id"]))  # (it became that job: its attempts only)
    self.assertEqual(n(), 6)
    self.y.x("DELETE FROM runs WHERE id=?", (rid,))
    self.y.db.execute("DROP VIEW batch_items")
    self.y.db.execute("CREATE VIEW batch_items AS SELECT id, batch FROM runs")
    self.y.db.commit()
    with self.sb.patched_env():
      y2 = self.sb.yard()
    try:
      self.assertEqual(y2.one("SELECT sql FROM sqlite_master WHERE name='batch_items'")["sql"], BATCH_ITEMS)
      self.assertEqual(y2.one("SELECT COUNT(*) AS n FROM batch_items WHERE batch=?", (bid,))["n"], 6)
    finally:
      y2.db.close()
