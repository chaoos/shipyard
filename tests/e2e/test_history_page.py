"""History as the log of a study, machine or code (history.js): between its versions what was done and what came of it
(the event log, GET /api/activity), the toggles Changes · Actions · Outcomes (all on, kept in the browser; only Changes:
the History of before), a version's line says what ran with it, an event chosen shows its detail, its link goes to its
batch; a machine's History has the actions of the studies on it, said whose; restoring a version works as before."""

import time

from tests.e2e.base import PageTest, expect
from tests.unit.test_history import bump

ROWS = "#run-view .vhlist tr[data-hv], #run-view .vhlist tr[data-he]"


class HistoryPageTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    y = sb.yard()
    try:
      y.studies()
      v1 = y.history_last("studies", "demo")["id"]
      t = time.time()  # (ended: their outcomes are those written here, the server's sweep writes none)
      y.x("INSERT INTO batches (id, study, kind, created, ended) VALUES (5, 'demo', 'try', ?, ?), (6, 'demo', 'run', ?, ?)", (t, t, t, t))
      ids = [sb.add_run(y, "demo", s, batch=5, settings=v1) for s in ("n=1", "n=2")]
      on = [("machine", "local%default"), ("code", "demo")]
      cls.ev = {"try": y.event("try", "study", "demo", "Try… → #5: 2 runs on local (with v1)", {"batch": 5, "runs": ids}, of=on)}
      cls.ev["done"] = y.event("batch_done", "study", "demo", "#5 done: 1 ✓, 1 failed", {"batch": 5}, who="shipyard", of=on)
      time.sleep(0.05)
      p = sb.studies / "demo" / "job.sh"
      p.write_text(p.read_text() + "# again\n")
      bump(p)
      y.studies()  # (v2: changed outside shipyard)
      v2 = y.history_last("studies", "demo")["id"]
      time.sleep(0.05)
      run = sb.add_run(y, "demo", "n=1", batch=6, settings=v2)
      cls.ev["run"] = y.event("run", "study", "demo", "Run… → #6: 1 run on local (with v2)", {"batch": 6, "runs": [run]}, of=on)
    finally:
      y.db.close()

  def history(self):
    pg = self.open("#/runs/demo/settings", wait="#run-view [data-stoml=history]")
    pg.locator("#run-view [data-stoml=history]").click()
    expect(pg.locator(f'#run-view tr[data-he="{self.ev["run"]}"]')).to_be_visible()
    return pg

  def rows(self, pg):
    return pg.locator(ROWS).evaluate_all("rs => rs.map(r => r.dataset.hv ? 'v' + r.dataset.hv : r.dataset.he)")

  def conv(self, pg):
    """The study converted to data points at the start: its event and version (v3) the newest."""
    rows = self.rows(pg)
    expect(pg.locator(f'#run-view tr[data-he="{rows[0]}"]')).to_contain_text("converted to step scripts")
    return rows[0]

  def test_the_log_between_the_versions(self):
    pg = self.history()
    e = {k: str(v) for k, v in self.ev.items()}
    self.assertEqual(self.rows(pg), [self.conv(pg), "v3", e["run"], "v2", e["done"], e["try"], "v1"])  # (each Run under the version it ran with)
    expect(pg.locator('#run-view tr[data-hv="1"] .vhran')).to_have_text("1 batch · 2 attempts")  # (its runs converted: attempts)
    expect(pg.locator('#run-view tr[data-hv="2"] .vhran')).to_have_text("1 batch · 1 attempt")
    row = pg.locator(f'#run-view tr[data-he="{e["try"]}"]')
    expect(row).to_contain_text("Try… → #5: 2 runs on local (with v1)")
    row.click()  # (its detail, not a version's)
    d = pg.locator("#run-view .vhevd")
    expect(d).to_contain_text("action by you")
    expect(d.locator(".kv")).to_contain_text("batch#5")
    expect(pg.locator("#run-view [data-hname]")).to_have_count(0)
    pg.locator('#run-view tr[data-hv="1"]').click()  # (a version again: its diff)
    expect(pg.locator("#run-view [data-hname]")).to_have_attribute("aria-label", "name of version 1")
    row.locator('a[href="#/runs/demo/points"]').click()  # (its batch, a Collect now: the study's Data points)
    pg.wait_for_function("() => location.hash === '#/runs/demo/points'")
    self.assertNoPageErrors(pg)

  def test_toggles_kept_in_the_browser(self):
    pg = self.history()
    e = {k: str(v) for k, v in self.ev.items()}
    shows = pg.locator("#run-view .vhshow [data-hshow]")
    expect(shows).to_have_text(["Changes", "Actions", "Outcomes"])
    for s in shows.all():
      expect(s).to_have_attribute("aria-pressed", "true")
    conv = self.conv(pg)
    pg.locator('#run-view [data-hshow="action"]').click()
    self.assertEqual(self.rows(pg), ["v3", "v2", e["done"], "v1"])  # (the conversion: an action too)
    pg.locator('#run-view [data-hshow="outcome"]').click()
    self.assertEqual(self.rows(pg), ["v3", "v2", "v1"])  # (only Changes: as before)
    pg.locator('#run-view [data-hshow="change"]').click()
    expect(pg.locator("#run-view .vhist")).to_contain_text("Nothing shown: turn on Changes, Actions or Outcomes.")
    pg.locator('#run-view [data-hshow="action"]').click()
    pg.reload()
    pg.locator("#run-view [data-stoml=history]").click()
    expect(pg.locator(f'#run-view tr[data-he="{e["run"]}"]')).to_be_visible()
    self.assertEqual(self.rows(pg), [conv, e["run"], e["try"]])
    expect(pg.locator('#run-view [data-hshow="change"]')).to_have_attribute("aria-pressed", "false")
    for k in ("change", "outcome"):
      pg.locator(f'#run-view [data-hshow="{k}"]').click()
    self.assertEqual(len(self.rows(pg)), 7)
    self.assertNoPageErrors(pg)

  def test_back_from_a_machines_history(self):
    """The study's History left open, a machine's opened, the study again: its History is there (it said loading…)."""
    pg = self.history()
    pg.evaluate("location.hash = '#/config/machines/local/history'")
    expect(pg.locator(f'#cfg-editor tr[data-he="{self.ev["try"]}"]')).to_be_visible()
    pg.evaluate("location.hash = '#/runs/demo/settings'")
    expect(pg.locator(f'#run-view tr[data-he="{self.ev["run"]}"]')).to_be_visible()
    expect(pg.locator("#run-view .vhist")).not_to_contain_text("loading")
    self.assertNoPageErrors(pg)

  def test_restore_still_works(self):
    pg = self.history()
    pg.locator('#run-view tr[data-hv="1"]').click()
    pg.locator('#run-view button[data-hrestore="1"]').click()
    expect(pg.locator("#toasts .tmsg").last).to_contain_text("Version 1 loaded")
    expect(pg.locator("#study-form")).to_be_visible()
    self.assertNoPageErrors(pg)

  def test_a_machines_history_has_the_studies_on_it(self):
    pg = self.open("#/config/machines/local/history", wait="#cfg-editor .vhist tr[data-hv]")
    row = pg.locator(f'#cfg-editor tr[data-he="{self.ev["try"]}"]')
    expect(row).to_contain_text("study demo: Try… → #5: 2 runs on local (with v1)")
    expect(row.locator('a[href="#/runs/demo/points"]')).to_have_text("#5 →")
    pg.locator("#cfg-editor tr[data-hv]").last.focus()  # (Up and Down: over versions and events alike)
    for k in ("ArrowUp", "ArrowUp", "ArrowDown"):
      pg.keyboard.press(k)
    expect(pg.locator("#cfg-editor .vhlist tr:focus")).to_have_attribute("data-he", str(self.ev["try"]))
    self.assertNoPageErrors(pg)
