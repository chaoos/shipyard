"""Activity, the start page: the bare address opens it (links of before go where they went), the nav Activity · Builds ·
Runs · Configuration; nothing configured yet: the first steps there. Under way now: each Try and Run by its study, how far,
its runs running under it, the builds; the numbers beside Builds and Runs lead there (its heading focused). Since you last
looked: the log by day, the line where you left off the same in two browsers, Mark all as seen; the counts beside a study
in the list, gone in the other browser too once its Overview was shown and left."""

import contextlib
import json
import re
import sqlite3
import time

from tests.e2e.base import PageTest, expect, page_modules, patched

STEPS = json.dumps({"of": 3, "about": False, "n": 2, "what": "demo"})  # (a run at its second job step of three)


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
  """Under way now: the Try of Alpha study with its run running (its point, machine, how long, its job step), beta's Run
  with 2 pending; the numbers beside Runs and Builds lead there, by keyboard too; one that ended leaves it."""
  study = False

  @classmethod
  def prepare(cls, sb):
    d = sb.add_study("alpha")
    f = d / "study.toml"
    f.write_text(f.read_text().replace('name = "alpha"\n', 'name = "alpha"\ntitle = "Alpha study"\n'))
    sb.add_study("beta")
    with sb.patched_env():
      y = sb.yard()
      try:
        cls.try_ = y.x("INSERT INTO batches (study, kind, created) VALUES ('alpha', 'try', ?)", (time.time(),))[0]
        cls.run_b = y.x("INSERT INTO batches (study, kind, created) VALUES ('beta', 'run', ?)", (time.time(),))[0]
        cls.run_id = sb.add_run(y, "alpha", "n=1", "running", finished=None, started=time.time() - 120, steps=STEPS, batch=cls.try_)
        sb.add_run(y, "alpha", "n=2", "completed", finished=time.time() - 30, batch=cls.try_)
        for n in ("n=1", "n=2"):
          sb.add_run(y, "beta", n, "pending", finished=None, submitted=time.time() - 60, batch=cls.run_b)
      finally:
        y.db.close()

  def db(self):
    return contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite"))

  def test_batches_and_their_runs(self):
    pg = self.open_start()
    now = pg.locator("#act-now-body")
    expect(now.locator("li.nowb")).to_have_count(2)
    alpha, beta = now.locator(f'li.nowb[data-nowb="{self.try_}"]'), now.locator(f'li.nowb[data-nowb="{self.run_b}"]')
    expect(alpha).to_contain_text(re.compile(rf"^Alpha study #{self.try_} Try · local · 1 of 2 runs: 1 running, 1 ✓"))
    expect(alpha.locator("ul li")).to_have_text([re.compile(r"^n=1 · local%default running \d+m \d+s · step 2 of 3$")])
    expect(alpha.locator("a").first).to_have_attribute("href", f"#/runs/alpha/runs?batch={self.try_}")
    expect(beta).to_contain_text(re.compile(rf"^beta #{self.run_b} Run · local · 0 of 2 runs: 2 pending$"))
    expect(now).to_contain_text("No build under way.")
    # the run's link: its study, the run open
    alpha.locator("ul a").click()
    expect(pg).to_have_url(re.compile(f"#/runs/alpha/run/{self.run_id}$"))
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
    # a build queued: counted beside Builds, listed; a run ended: no longer running
    page_modules(pg)
    with self.db() as db:
      bid = db.execute("INSERT INTO builds (code, machine, variant, state, queued) VALUES ('demo', 'local%default', 'default', 'queued', ?)", (time.time(),)).lastrowid
      db.execute("UPDATE runs SET state='completed', finished=? WHERE id=?", (time.time(), self.run_id))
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
        db.execute("UPDATE runs SET state='running', finished=NULL WHERE id=?", (self.run_id,))
        db.commit()
    self.assertNoPageErrors(pg)


class LeftOffTest(PageTest):
  """Where you left off, the same in two browsers (each page its own); Mark all as seen in one: the other too; a study's
  Overview shown and left in one: its count beside it gone in the other."""

  def events(self, *whos):
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        return [y.event("batch_done" if w == "shipyard" else "run", "study", "demo", f"#{i} done: 1 ✓" if w == "shipyard" else f"Run… → #{i}: 1 run",
                        {"batch": i}, who=w) for i, w in enumerate(whos, 1)]
      finally:
        y.db.close()

  def test_left_off_marked_and_seen(self):
    self.sb.get("/api/studies")  # (the study read: found)
    self.sb.post("/api/activity/seen", {})  # (what the sandbox found as it began: seen)
    self.events("shipyard", "you", "shipyard")
    a, b = self.open_start(), self.open_start()
    for pg in (a, b):
      log = pg.locator("#act-log-body")
      expect(log.locator("li.ev")).not_to_have_count(0)
      expect(log.locator("li.ev.unread")).to_have_count(2)  # (yours: never new)
      expect(log.locator("li.ev").first).to_contain_text("demo: #3 done: 1 ✓")
      expect(log.locator("h3.evday").first).to_have_text("Today")
      expect(log.locator("p.leftoff[role=separator]")).to_have_count(1)
      expect(pg.locator("#act-new")).to_have_text("2 new")
      expect(pg.locator("#act-seen")).to_be_visible()
      self.assertEqual(log.locator("li.ev, p.leftoff").evaluate_all("es => es.findIndex(e => e.matches('p.leftoff'))"), 3)
    # the study's count beside it, in the other browser; its Overview shown in this one (not seen while shown), then left: gone
    # there too
    b.locator("#nav-run").click()
    badge = b.locator('#run-list a.item[href="#/runs/demo"] .ucount')
    expect(badge).to_have_text("2")
    a.locator("#nav-run").click()
    a.locator('#run-list a.item[href="#/runs/demo"]').click()
    expect(a.locator("#ov ul.ovlog li.unread")).to_have_count(2)
    expect(a.locator('#run-list a.item[href="#/runs/demo"] .ucount')).to_have_text("2")
    a.locator('#run-view [data-rtab="runs"]').click()
    expect(a.locator('#run-list a.item[href="#/runs/demo"] .ucount')).to_have_count(0)
    page_modules(b)
    b.evaluate("shipyard.refresh(true)")
    expect(badge).to_have_count(0)
    # the line stays (only Mark all as seen moves it); Mark all as seen: in the other browser too
    a.locator("#nav-activity").click()
    expect(a.locator("#act-log-body p.leftoff[role=separator]")).to_have_count(1)
    a.locator("#act-seen").click()
    expect(a.locator("#act-log-body p.leftoff")).to_have_text("Nothing new since you last looked.")
    expect(a.locator("#act-log-body li.ev.unread")).to_have_count(0)
    expect(a.locator("#act-seen")).to_be_hidden()
    b.locator("#nav-activity").click()
    b.evaluate("shipyard.refresh(true)")
    expect(b.locator("#act-log-body p.leftoff")).to_have_text("Nothing new since you last looked.")
    expect(b.locator("#act-new")).to_have_text("")
    # filtered: of one machine, by whom; the route says it
    a.locator("[data-actwho=you]").click()
    self.assertEqual(a.evaluate("location.hash"), "#/activity?who=you")
    expect(a.locator("#act-log-body li.ev").first).to_contain_text("Run… → #2: 1 run")
    expect(a.locator("#act-log-body li.ev", has_text="done: 1 ✓")).to_have_count(0)
    a.locator("[data-actof]").select_option("machine:local")
    self.assertEqual(a.evaluate("location.hash"), "#/activity?machine=local&who=you")
    expect(a.locator("#act-log-body")).to_contain_text("Nothing of this in the log.")
    self.assertNoPageErrors(a)
    self.assertNoPageErrors(b)
