"""Activity, the start page: the bare address opens it (links of before go where they went), the nav Activity · Builds ·
Runs · Configuration; nothing configured yet: the first steps there. Under way now: each Collect by its study, how far,
its attempts running under it, the builds; the numbers beside Builds and Runs lead there (its heading focused). Since you last
looked: the log by day, the line where you left off the same in two browsers, Mark all as seen; the counts beside a study
in the list, gone in the other browser too once its Overview was shown and left."""

import contextlib
import re
import sqlite3
import time

from tests.e2e.base import PageTest, expect, page_modules, patched
from tests.pointcase import POINTS, STEP


class StartTest(PageTest):
  def test_start_page_and_old_links(self):
    pg = self.open_start()
    expect(pg.locator("#v-activity")).to_be_visible()
    expect(pg.locator("nav a")).to_have_text(["Activity", "Builds", "Runs", "Configuration"])
    expect(pg.locator("#nav-activity")).to_have_attribute("aria-current", "page")
    expect(pg).to_have_title("Activity — Shipyard")
    self.assertEqual(pg.evaluate("location.hash"), "")  # (as it was opened)
    expect(pg.locator("#act-now-body")).to_contain_text("No run under way.")
    expect(pg.locator("#act-first")).to_be_hidden()
    pg.locator("#nav-builds").click()
    expect(pg.locator("#v-builds")).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), "#/builds")
    pg.locator("#nav-activity").click()
    expect(pg.locator("#v-activity")).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), "#/activity")
    # links of before: Builds' filter, a cell, a build
    old = self.open("#?q=demo")
    expect(old.locator("#v-builds")).to_be_visible()
    expect(old.locator("#mq")).to_have_value("demo")
    cell = self.open("#demo@local%25default")
    expect(cell.locator("#detail .detail h3")).to_have_accessible_name("demo@local%default")
    self.assertNoPageErrors(pg)

  def test_first_start(self):
    """No machine or no code: the first steps, as Builds says them."""
    pg = self.open_start(setup=lambda p: patched(p, "**/api/state?*", lambda d: d.update(titles={"machines": {}, "codes": {}})))
    first = pg.locator("#act-first")
    expect(first).to_be_visible()
    expect(first).to_contain_text("Nothing configured yet")
    expect(first.locator('a[href="#/config/machines/_new"]')).to_have_text("Add a machine")


class UnderWayTest(PageTest):
  """Under way now: the Collect of Alpha study with its attempt running (its data point, machine, how long), beta's Collect
  with 2 pending; the numbers beside Runs and Builds lead there, by keyboard too; one that ended leaves it."""
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.add_study("alpha", POINTS.format("alpha", 'title = "Alpha study"', "n = [1, 2]", "", STEP))
    sb.add_study("beta", POINTS.format("beta", "", "n = [1, 2]", "", STEP))
    with sb.patched_env():
      y = sb.yard()
      try:
        now = time.time()
        cls.try_, cls.run_b = (y.x("INSERT INTO batches (study, kind, created) VALUES (?, 'collect', ?)", (n, now))[0] for n in ("alpha", "beta"))
        job = lambda study, b, state: y.x("INSERT INTO jobs (study, target, batch, kind, state, job, submitted, queued) VALUES (?, 'local%default', ?, 'repeat', ?, '9001', ?, ?)",  # noqa: E731
                                          (study, b, state, now - 60, now - 60))[0]
        ja, jb = job("alpha", cls.try_, "running"), job("beta", cls.run_b, "queued")
        cls.run_id = sb.add_attempt(y, "alpha", "step=a_n=1", 1, "running", batch=cls.try_, job=ja, finished=None, started=now - 120)
        sb.add_attempt(y, "alpha", "step=a_n=2", 1, "completed", batch=cls.try_, job=ja, finished=now - 30)
        for n in ("step=a_n=1", "step=a_n=2"):
          sb.add_attempt(y, "beta", n, 1, "queued", batch=cls.run_b, job=jb, finished=None)
      finally:
        y.db.close()

  def db(self):
    return contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite"))

  def test_batches_and_their_runs(self):
    pg = self.open_start()
    now = pg.locator("#act-now-body")
    expect(now.locator("li.nowb")).to_have_count(2)
    alpha, beta = now.locator(f'li.nowb[data-nowb="{self.try_}"]'), now.locator(f'li.nowb[data-nowb="{self.run_b}"]')
    expect(alpha).to_contain_text(re.compile(rf"^Alpha study #{self.try_} Collect · local · 1 of 2 attempts: 1 running, 1 ✓"))
    expect(alpha.locator("ul li")).to_have_text([re.compile(r"^step=a_n=1 · local%default running \d+m \d+s$")])
    expect(alpha.locator("a").first).to_have_attribute("href", "#/runs/alpha/points")
    expect(beta).to_contain_text(re.compile(rf"^beta #{self.run_b} Collect · local · 0 of 2 attempts: 2 pending$"))
    expect(now).to_contain_text("No build under way.")
    # the attempt's link: its data point's tab, the attempt open
    alpha.locator("ul a").click()
    expect(pg).to_have_url(re.compile(rf"#/runs/alpha/point/.*att={self.run_id}\b"))
    expect(pg.locator("#run-list a.item.on")).to_contain_text("Alpha study")
    self.assertNoPageErrors(pg)

  def test_the_numbers_lead_there(self):
    pg = self.open("#/runs")
    expect(pg.locator("#nact-run")).to_have_text("▶ 1◷ 2")
    expect(pg.locator("#nav-run .nact")).to_have_count(0)  # (beside the link, not in it)
    pg.locator("#nact-run").click()
    expect(pg.locator("#v-activity")).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), "#/activity")
    expect(pg.locator("#act-now-h")).to_be_focused()
    # by keyboard: from the number to Under way now, Tab into it
    pg.locator("#nav-builds").click()
    pg.locator("#nav-run").focus()
    pg.keyboard.press("Tab")
    expect(pg.locator("#nact-run")).to_be_focused()
    pg.keyboard.press("Enter")
    expect(pg.locator("#act-now-h")).to_be_focused()
    pg.keyboard.press("Tab")
    expect(pg.locator("#act-now-body a").first).to_be_focused()
    expect(pg.locator("#act-now-body a").first).to_have_text("Alpha study")
    # a build queued: counted beside Builds, listed; an attempt ended: no longer running
    page_modules(pg)
    with self.db() as db:
      bid = db.execute("INSERT INTO builds (code, machine, variant, state, queued) VALUES ('demo', 'local%default', 'default', 'queued', ?)", (time.time(),)).lastrowid
      db.execute("UPDATE attempts SET state='completed', finished=? WHERE id=?", (time.time(), self.run_id))
      db.commit()
    try:
      pg.evaluate("shipyard.refresh(true)")
      expect(pg.locator("#nact-builds")).to_have_text("◷ 1")
      now = pg.locator("#act-now-body")
      expect(now.locator("ul.now").last.locator("li")).to_have_text([re.compile(r"^demo@local%default update queued [\dms ]+$")])
      expect(now.locator("li.nowb")).to_have_count(1)
      expect(now.locator("li.nowb")).to_contain_text("beta")
      pg.locator("#act-now-body").click()  # (the focus off the number)
      pg.locator("#nact-builds").click()
      expect(pg.locator("#act-now-h")).to_be_focused()
    finally:
      with self.db() as db:
        db.execute("DELETE FROM builds WHERE id=?", (bid,))
        db.execute("UPDATE attempts SET state='running', finished=NULL WHERE id=?", (self.run_id,))
        db.commit()
    self.assertNoPageErrors(pg)


