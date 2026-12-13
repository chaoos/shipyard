"""The Runs view: switching study (the list's highlight and the new study loading at once; a late answer of the study
left dropped); the points chosen (a box ticks all repeats of its point, tick-all, shift-click ranges, clear)."""

import unittest

from tests.e2e.base import PageTest, expect, page_modules
from tests.e2e.test_submission_states import TARGET, Runs

# rp: 6 points of 2 repeats, out.txt copied back, the time taken from stdout, a plot of it
RP = f"""\
  name = "rp"
  code = "demo"
  targets = ["{TARGET}"]
  script = "job.sh"
  repeats = 2
  collect = ["out.txt"]

  [axes]
  n = [1, 2, 3, 4, 5, 6]

  [[output]]
  name = "out"
  path = "out.txt"

  [[extract]]
  name = "time"
  regex = 'time: ([0-9.]+)'

  [[plot]]
  name = "time"
  x = "n"
  y = ["time"]
  """


class StudySwitchTest(PageTest):
  """Another study chosen: the list and the pane say so at once, its buttons gone; the old study's answers dropped."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("other")

  def header(self, pg, name):
    expect(pg.locator("#run-view h3")).to_have_text(name)
    expect(pg.locator("#run-view [data-run=poll]")).to_be_visible()

  def test_switch_shows_the_new_study_loading(self):
    pg = self.open("#/runs/demo", wait="#run-view [data-run=poll]")
    self.header(pg, "demo")
    held = []
    pg.route("**/api/study/other*", lambda r: held.append(r))
    pg.locator("#run-list a.item", has_text="other").click()
    expect(pg.locator("#run-list a.item.on")).to_have_attribute("href", "#/runs/other")
    expect(pg.locator("#run-view h3")).to_have_text("other")
    expect(pg.locator("#run-view")).to_contain_text("loading…")
    expect(pg.locator("#run-view [data-run]")).to_have_count(0)
    pg.wait_for_timeout(300)
    self.assertTrue(held)
    for r in held:
      r.continue_()
    pg.unroute("**/api/study/other*")  # (a request held meanwhile: let through)
    self.header(pg, "other")
    expect(pg.locator("#run-view .pulse")).to_have_count(0)

  def test_late_answer_of_the_old_study_dropped(self):
    held = []
    pg = self.open("#/runs/demo", wait="#run-list a.item:has-text('other')",
                   setup=lambda p: p.route("**/api/study/demo*", lambda r: held.append(r)))
    expect(pg.locator("#run-view h3")).to_have_text("demo")  # (loading: its title from the list)
    pg.locator("#run-list a.item", has_text="other").click()
    self.header(pg, "other")
    self.assertTrue(held)
    with pg.expect_response(lambda r: "/api/study/demo" in r.url):
      for r in held:
        r.continue_()
    pg.unroute("**/api/study/demo*")  # (a request held meanwhile: let through)
    pg.wait_for_timeout(500)  # (its answer would be drawn by now; read once: a later poll would draw other again)
    self.assertEqual(pg.locator("#run-view h3").text_content(), "other")
    self.assertEqual(pg.locator("#run-list a.item.on").get_attribute("href"), "#/runs/other")
    self.assertEqual(pg.locator("#run-banner").inner_html(), "")

  def test_buttons_of_another_study_do_nothing(self):
    """A button drawn for demo, clicked once other is the study chosen (not drawn yet): nothing sent."""
    pg = self.open("#/runs/demo", wait="#run-view [data-run=poll]")
    page_modules(pg)
    sent = []
    pg.on("request", lambda r: "/poll" in r.url and sent.append(r.url))
    pg.evaluate("shipyard.app.runSel = 'other'")
    pg.locator("#run-view [data-run=poll]").click()
    pg.wait_for_timeout(500)
    self.assertEqual(sent, [])


class RunsPageTest(Runs, PageTest):
  """The Runs view of rp, its 12 runs completed."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("rp", RP)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.build_demo()
      cls.sb.post("/api/study/rp/submit", {"mode": "fill", "on": [TARGET]})
      cls.sb.wait_for(lambda: (rs := cls.sb.get("/api/study/rp")["runs"]) and len(rs) == 12
                      and all(r["run"] and r["run"]["state"] == "completed" and not r["run"]["copying"] for r in rs),
                      300, every=0.5, msg="rp: 12 runs completed")
    except BaseException:
      cls.tearDownClass()
      raise

  def box(self, pg, slug, rep=1):
    """The box of point slug's row of repeat rep."""
    return pg.locator("#run-view table.runs tr", has=pg.locator(f'td[data-sort="{rep}"]')).locator(f'input[data-ptsel="{slug}"]')

  def chosen(self, pg):
    return sorted({x.get_attribute("data-ptsel") for x in pg.locator("#run-view input[data-ptsel]:checked").all()})

  def test_point_choice(self):
    pg = self.open("#/runs/rp", wait="#run-view input[data-ptsel]")
    b = self.box(pg, "n=1")
    self.assertIn("all its 2 repeats", b.get_attribute("title"))
    b.click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(2)
    bar = pg.locator("#run-view .tabs")
    expect(bar).to_contain_text("1 point chosen (2 runs)")
    hash_ = pg.evaluate("location.hash")
    bar.get_by_role("link", name="clear").click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(0)
    expect(bar).not_to_contain_text("chosen")
    self.assertEqual(pg.evaluate("location.hash"), hash_)

  def test_tick_all_and_range(self):
    pg = self.open("#/runs/rp", wait="#run-view input[data-ptsel]")
    pg.locator("#run-view [data-ptsel-all]").click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(12)
    expect(pg.locator("#run-view .tabs")).to_contain_text("6 points chosen (12 runs)")
    self.box(pg, "n=1").click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(10)
    self.assertTrue(pg.locator("#run-view [data-ptsel-all]").evaluate("e => e.indeterminate && !e.checked"))
    pg.locator("#run-view .tabs").get_by_role("link", name="clear").click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(0)
    self.assertFalse(pg.locator("#run-view [data-ptsel-all]").evaluate("e => e.indeterminate || e.checked"))
    self.box(pg, "n=2").click()
    self.box(pg, "n=4").click(modifiers=["Shift"])
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(6)
    self.assertEqual(self.chosen(pg), ["n=2", "n=3", "n=4"])

  def test_range_starts_in_this_study(self):
    pg = self.open("#/runs/rp", wait="#run-view input[data-ptsel]")
    self.box(pg, "n=1").click()
    pg.evaluate("location.hash = '#/runs/demo'")
    boxes = pg.locator('#run-view input[data-ptsel="n=2"]')
    expect(boxes).to_have_count(1)
    boxes.click(modifiers=["Shift"])  # (the first click here: no range from rp's n=1)
    expect(pg.locator("#run-view .tabs")).to_contain_text("1 point chosen")
    self.assertEqual(self.chosen(pg), ["n=2"])

  def test_plot_click_does_not_choose(self):
    pg = self.open("#/runs/rp", wait="#run-view input[data-ptsel]")
    page_modules(pg)
    pg.locator('#run-view [data-rtab="plot"]').click()
    pt = pg.locator("#run-view .plotcard svg [data-pt]").first
    pt.click(force=True)  # (a transparent circle over the point)
    expect(pg.locator("#run-view .plotpick")).to_be_visible()
    self.assertEqual(pg.evaluate("shipyard.runPoints.size"), 0)


if __name__ == "__main__":
  unittest.main()
