"""A study's Overview: what needs you of it (its settings' problems; the rest: test_points_page's PointsOverviewTest, with its
repeats, by machine and Collects), its builds and Verify a line each; since you last looked: its events, the new ones bold
above the line where you left off, seen once the Overview is left (or Mark as seen)."""

import re
import unittest

from tests.e2e.base import PageTest, expect
from tests.pointcase import POINTS, STEP

NAME = "ov"
ON = re.compile(r"\bon\b")


class OverviewTest(PageTest):
  """ov: a study of data points; bad: its step script naming a value it does not have."""
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.add_study(NAME, POINTS.format(NAME, 'title = "Overview study"', "n = [1, 2, 3, 4]", "", STEP))
    sb.add_study("bad", POINTS.format("bad", "", "n = [1]", "", "echo {nope}\n"))

  def overview(self, name=NAME):
    pg = self.open(f"#/runs/{name}", wait="#ov ul.att, #ov h4 + p.meta:not(.pulse)")
    expect(pg.locator('#run-view [data-rtab="overview"]')).to_have_class(ON)
    return pg

  def test_settings_problems(self):
    """A study whose settings have a problem: said first, Settings there; Collect… refuses."""
    pg = self.open("#/runs/bad", wait="#ov ul.att")
    first = pg.locator("#ov ul.att li").first
    expect(first).to_contain_text(re.compile(r"^✕\d+ problems? in its settings \(said above, each a link to its field\): Collect… refuses until (they are|it is) put right"))
    first.get_by_role("button", name="Settings").click()
    expect(pg.locator('#run-view [data-rtab="settings"]')).to_have_class(ON)

  def test_builds_and_verify(self):
    """Builds and Verify a line each, a link to its tab."""
    pg = self.overview()
    bv = pg.locator("#ov .bv")
    expect(bv.locator("a")).to_have_text(["Builds", "Verify"])
    expect(bv.nth(0).locator(".badge")).to_have_text("1 not up to date")
    expect(bv.nth(1).locator(".badge")).to_have_text("1 not verified")
    expect(bv.nth(1).locator("a")).to_have_attribute("href", f"#/runs/{NAME}/verify")
    self.assertNoPageErrors(pg)


class SinceTest(PageTest):
  """Since you last looked: the study's events (not another's), the new ones bold (not yours: never news) above the line where
  you left off; seen once the Overview is left (another tab, view, or the page closed) or by Mark as seen, while it is shown
  not; All of the study's history: Settings → History."""
  study = False

  @classmethod
  def prepare(cls, sb):
    for n in ("s1", "s2", "s3", "s4", "other"):
      sb.add_study(n)

  def events(self, *evs):
    """(study, who) each: an event of it, by shipyard (a Try done) or you (a Run…); all seen before them."""
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        return [y.event("batch_done" if w == "shipyard" else "run", "study", s, f"#{i} done: 1 ✓" if w == "shipyard" else f"Run… → #{i}: 1 run",
                        {"batch": i}, who=w) for i, (s, w) in enumerate(evs, 1)]
      finally:
        y.db.close()

  def unread(self, name):
    return self.sb.get("/api/state?light=1")["unread"]["study"].get(name, 0)

  def since(self, name):
    pg = self.open(f"#/runs/{name}", wait="#ov [data-ovhist]")
    return pg, pg.locator("#ov ul.ovlog li")

  def test_mark_as_seen(self):
    self.sb.post("/api/activity/seen", {})
    self.events(("s2", "shipyard"), ("s2", "shipyard"))
    pg, li = self.since("s2")
    expect(pg.locator("#ov ul.ovlog li.unread")).to_have_count(2)
    pg.locator("#ov [data-ovseen]").click()
    expect(pg.locator("#ov ul.ovlog li.unread")).to_have_count(0)
    expect(pg.locator("#ov [data-ovseen]")).to_have_count(0)
    self.sb.wait_for(lambda: self.unread("s2") == 0, 10, msg="s2 seen by Mark as seen")  # (the bold goes at once, the server's answer after)
    self.assertEqual(pg.evaluate("location.hash"), "#/runs/s2")  # (it stays shown)
    expect(pg.locator('#run-list a.item[href="#/runs/s2"] .ucount')).to_have_count(0)
    self.assertNoPageErrors(pg)

  def test_all_of_its_history(self):
    pg, _ = self.since("other")
    a = pg.get_by_role("link", name="All of the study's history →")
    expect(a).to_have_attribute("href", "#/runs/other/settings")
    a.click()
    expect(pg.locator('#run-view [data-rtab="settings"]')).to_have_class(ON)
    expect(pg.locator("#study-hist")).to_be_visible()
    expect(pg.locator("#study-hist [data-stoml=history]")).to_have_class(re.compile(r"\bon\b"))
    self.assertEqual(pg.evaluate("location.hash"), "#/runs/other/settings")
    self.assertNoPageErrors(pg)


if __name__ == "__main__":
  unittest.main()
