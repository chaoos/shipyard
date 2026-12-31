"""A step's times (static/js/points/times.js): Settings → Steps, Times… beside a step's time: a lane and a row per machine and
environment, each attempt that completed a dot (warm-ups and repeats each ticked or not), one that ran out of its time a ✕,
its numbers, "use" sets the step's time of the kinds ticked (its repeats', its warm-ups' own, both); a data point's tab,
Times…: its own, or every data point of its step. A step's time without the tick "limit": 00:00:00, none of its own."""

from tests.e2e.base import PageTest, expect, page_modules
from tests.e2e import test_points_page as pp  # (its classes not here: their tests not run again)

NAME = pp.NAME


class StepTimesTest(PageTest):
  """dp (test_points_page): step a, n=1 on local%default: its warm-up 60 s, r1 100 s, r2 failed; n=3 r2 ran out of time at
  300 s; on local%e2 n=1 its warm-up 90 s. Step b never ran."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    pp.PointsGridTest.prepare.__func__(cls, sb)
    with sb.patched_env():
      y = sb.yard()
      try:
        for slug, rep, s in (("step=a_n=1", 1, 60), ("step=a_n=1", 2, 100)):
          y.x("UPDATE attempts SET elapsed=? WHERE slug=? AND rep=? AND target='local%default'", (s, slug, rep))
        sb.add_attempt(y, NAME, "step=a_n=3", 2, "timeout", batch=cls.batch, elapsed=300)
        sb.add_attempt(y, NAME, "step=a_n=1", 1, target="local%e2", batch=cls.batch, elapsed=90)
      finally:
        y.db.close()

  def settings_steps(self):
    pg = self.open(f"#/runs/{NAME}/points")
    pg.locator('[data-rtab="settings"]').first.click()
    pg.locator('#study-form .stabs [data-sftab="steps"]').click()
    return pg

  def changes(self, pg):
    page_modules(pg)
    return pg.evaluate("shipyard.formChanges(shipyard.readStudyForm()).map(c => c[0])")

  def rows(self, dl):
    return [r.split("\t") for r in dl.locator("table.tmtable tbody tr").evaluate_all("rs => rs.map(r => [...r.cells].map(c => c.innerText.trim()).join('\\t'))")]

  def test_a_steps_times_ticked_and_used(self):
    pg = self.settings_steps()
    a = pg.locator('[data-step="0"]')
    a.locator("[data-sttimes]").click()
    dl = pg.get_by_role("dialog", name="Times of step a")
    expect(dl).to_be_visible()
    expect(dl.locator("table.tmtable tbody tr")).to_have_count(5)  # (every environment of local: each with data points of a)
    rows = {r[0]: r for r in self.rows(dl)}
    self.assertEqual(rows["local%default"][2:9], ["2", "1m", "1m 20s", "1m 20s", "1m 38s", "1m 40s", "1"])  # (n, min, median, mean, 95 %, max, ran out)
    self.assertIn("00:08:00", rows["local%default"][9])  # (1.5 × the longest: 300 s, of the one that ran out)
    self.assertEqual(rows["local%e2"][2], "1")
    self.assertIn("never ran here", rows["local%e3"][2])
    expect(dl.locator("svg.tmplot circle")).to_have_count(3)
    expect(dl.locator("svg.tmplot path")).to_have_count(1)  # (the one that ran out of time: a ✕)
    expect(dl.locator("svg.tmplot")).to_contain_text("limit 5m")
    dl.locator("[data-tmwarm]").uncheck()  # (repeats only)
    expect(dl.locator("svg.tmplot circle")).to_have_count(1)
    expect(dl.locator("[data-tmwarm]")).to_be_focused()  # (drawn anew: the tick keeps the focus)
    rows = {r[0]: r for r in self.rows(dl)}
    self.assertEqual(rows["local%default"][2], "1")
    self.assertIn("none of the ticked", rows["local%e2"][2])
    dl.locator("[data-tmreps]").uncheck()
    expect(dl.locator("svg.tmplot circle")).to_have_count(0)
    dl.locator("[data-tmwarm]").check()
    dl.locator("[data-tmreps]").check()
    rows = dl.locator("table.tmtable tbody tr", has_text="local%default")
    rows.locator("[data-tmuse]").click()  # (both ticked: the time of its repeats and warm-ups)
    expect(dl).to_be_hidden()
    expect(a.locator('[data-st="time"]')).to_have_value("00:08:00")
    expect(a.locator('[data-hm]:has([data-st="time"]) [data-hmm]')).to_have_value("8")
    expect(a.locator("[data-stwarmown]")).not_to_be_checked()  # (the warm-ups as the repeats)
    expect(a.locator("[data-stwarmas]")).to_be_visible()
    self.assertEqual(self.changes(pg), ["steps"])
    a.locator("[data-sttimes]").click()
    dl.locator("[data-tmreps]").uncheck()  # (warm-ups only: 1.5 × 60 s)
    dl.locator("table.tmtable tbody tr", has_text="local%default").locator("[data-tmuse]").click()
    expect(a.locator("[data-stwarmown]")).to_be_checked()  # (their own)
    expect(a.locator('[data-st="warm_time"]')).to_have_value("00:02:00")
    expect(a.locator('[data-stwarmbox] [data-hmm]')).to_be_visible()
    expect(a.locator('[data-st="time"]')).to_have_value("00:08:00")
    page_modules(pg)
    self.assertEqual(pg.evaluate("shipyard.readStudyForm().steps[0]")["warm_time"], "00:02:00")
    a.locator("[data-sttimes]").click()
    expect(dl.locator("svg.tmplot")).to_contain_text("limit 8m")  # (a line each, theirs not the same)
    expect(dl.locator("svg.tmplot")).to_contain_text("warm-ups 2m")
    expect(dl.locator(".tmctl")).to_contain_text("repeats 8m, warm-ups 2m")
    pg.keyboard.press("Escape")
    a.locator("[data-stwarmown]").uncheck()  # (as the repeats again)
    expect(a.locator('[data-stwarmbox]')).to_be_hidden()
    self.assertEqual(pg.evaluate("shipyard.readStudyForm().steps[0]")["warm_time"], "")

  def test_a_step_never_run_and_no_limit_of_its_own(self):
    pg = self.settings_steps()
    pg.locator("#study-form .sttabs [data-sttab='1']").click()
    b = pg.locator('[data-step="1"]')
    t = b.locator('[data-hm]:has([data-st="time"])')
    was = t.locator('[data-st="time"]').input_value()
    t.locator("[data-hmon]").uncheck()  # (no limit: its fields off)
    expect(t.locator('[data-st="time"]')).to_have_value("00:00:00")
    expect(t.locator("[data-hmh]")).to_be_disabled()
    t.locator("[data-hmon]").check()  # (again: as it was)
    expect(t.locator("[data-hmm]")).to_be_enabled()
    expect(t.locator('[data-st="time"]')).to_have_value(was)
    for k in "hms":
      t.locator(f"[data-hm{k}]").fill("0")
    t.locator("[data-hms]").press("Enter")  # (0 h 0 min 0 s: no limit, the tick off)
    expect(t.locator('[data-st="time"]')).to_have_value("00:00:00")
    expect(t.locator("[data-hmon]")).not_to_be_checked()
    expect(t.locator("[data-hmh]")).to_be_disabled()
    expect(b).to_contain_text("no limit of its own")
    b.locator("[data-sttimes]").click()
    dl = pg.get_by_role("dialog", name="Times of step b")
    expect(dl.locator("table.tmtable tbody tr").first).to_contain_text("never ran here")
    expect(dl.locator(".tmctl")).to_contain_text("the step's limit: none of its own")
    expect(dl.locator("[data-tmuse]")).to_have_count(0)
    pg.keyboard.press("Escape")
    expect(dl).to_be_hidden()

  def test_a_data_points_times_and_its_steps(self):
    pg = self.open(f"#/runs/{NAME}/points", wait="table.pgrid")
    page_modules(pg)
    i = pg.evaluate("shipyard.app.ptData.data.points.findIndex(p => p.slug === 'step=a_n=1' && p.target === 'local%default')")
    pg.locator(f"table.pgrid .q[data-sq='{i}:1']").dblclick()
    pg.locator("#run-view [data-pttimes]").click()
    expect(pg.get_by_role("dialog", name="Times of data point step=a_n=1")).to_be_visible()
    dl = pg.locator("#times-dlg")  # (its name changes with whose times)
    expect(dl.locator("table.tmtable tbody tr")).to_have_count(5)
    rows = {r[0]: r for r in self.rows(dl)}
    self.assertEqual((rows["local%default"][2], rows["local%default"][8]), ("2", ""))  # (its own: none ran out of time)
    expect(dl.locator("table.tmtable td.on")).to_have_text("local%default")  # (the one of its tab)
    expect(dl.locator("[data-tmuse]")).to_have_count(0)  # (no form to set)
    dl.locator('[data-tmscope][value="step"]').check()
    expect(dl.get_by_role("heading")).to_have_text("Times of step a")
    expect(dl.locator("svg.tmplot path")).to_have_count(1)
