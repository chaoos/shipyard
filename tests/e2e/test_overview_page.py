"""A study's Overview: what needs you of it (Needs attention's items of this study only, with their buttons, gone once dealt
with; its settings' problems), its Tries and Runs under way and how far, its builds and Verify a line each, how it went on
each machine (a click: Runs, that machine only), its newest Tries and Runs, its node-hours; since you last looked: its events,
the new ones bold above the line where you left off, seen once the Overview is left (or Mark as seen), not by Runs."""

import contextlib
import re
import sqlite3
import time
import unittest

from tests.e2e.base import PageTest, expect, page_modules

NAME = "ov"
TOML = f"""\
name = "{NAME}"
title = "Overview study"
code = "demo"
targets = ["local%default"]
script = "job.sh"

[axes]
n = [1, 2, 3, 4]
"""
ON = re.compile(r"\bon\b")


class OverviewTest(PageTest):
  """ov: a Try whose run of n=1 failed; a Run of n=2 completed, n=3 running, n=4 pending. other: a Try that failed too (not
  ov's). bad: a job script naming a value it does not have."""
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.add_study(NAME, TOML)
    sb.add_study("other")
    sb.add_study("bad", script="#!/bin/bash\necho {nope}\n")
    with sb.patched_env():
      y = sb.yard()  # (the log begins: what ends after it is news)
      try:
        now = time.time()
        cls.tri = y.x("INSERT INTO batches (study, kind, created) VALUES (?, 'try', ?)", (NAME, now - 300))[0]
        cls.failed = sb.add_run(y, NAME, "n=1", "failed", exit_code="15:0", finished=now, batch=cls.tri)
        cls.run_ = y.x("INSERT INTO batches (study, kind, created) VALUES (?, 'run', ?)", (NAME, now - 200))[0]
        sb.add_run(y, NAME, "n=2", "completed", finished=now - 30, batch=cls.run_)
        sb.add_run(y, NAME, "n=3", "running", finished=None, started=now - 120, batch=cls.run_)
        sb.add_run(y, NAME, "n=4", "pending", finished=None, submitted=now - 60, est_start="2030-01-02T03:04:00", batch=cls.run_)
        cls.other = y.x("INSERT INTO batches (study, kind, created) VALUES ('other', 'try', ?)", (now,))[0]
        sb.add_run(y, "other", "n=1", "failed", exit_code="15:0", finished=now, batch=cls.other)
      finally:
        y.db.close()

  def db(self):
    return contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite"))

  def overview(self, name=NAME):
    pg = self.open(f"#/runs/{name}", wait="#ov ul.att, #ov h4 + p.meta:not(.pulse)")
    expect(pg.locator('#run-view [data-rtab="overview"]')).to_have_class(ON)
    return pg

  def test_what_needs_you(self):
    """Its Try that failed, its Try a link to its runs, Open and Try again (as Activity's); not the other study's; Try again
    (its dialog, the machine not verified asked too): gone from the list, the Overview asked anew."""
    pg = self.overview()
    attn = pg.locator("#ov ul.att")
    item = attn.locator(f'li[data-ovitem="batch:{self.tri}"]')
    expect(item).to_contain_text(f"Try #{self.tri}: 1 run failed (exit 15)")
    expect(item.locator(".mk")).to_have_text("✕")
    expect(item.locator("a")).to_have_attribute("href", f"#/runs/{NAME}/runs?batch={self.tri}")
    expect(item.locator("button")).to_have_text(["Open", "Try again"])
    expect(attn.locator(f'li[data-ovitem="batch:{self.other}"]')).to_have_count(0)  # (the other study's: in Activity, not here)
    expect(pg.locator("#ov h4", has_text="Needs attention")).to_contain_text(re.compile(r"Needs attention\s*\d"))
    item.locator('[data-ovattn="again"]').click()
    dl = pg.locator("dialog[open]")
    expect(dl).to_contain_text("The run that failed once more")
    dl.locator('button[value="ok"]').click()
    pg.locator("dialog.ask", has_text="Not verified").locator('button[value="anyway"]').click()
    expect(item).to_have_count(0)
    with self.db() as db:
      self.assertEqual(db.execute("SELECT COUNT(*) FROM runs WHERE study=? AND slug='n=1' AND id > ?", (NAME, self.failed)).fetchone()[0], 1)
    self.assertNoPageErrors(pg)

  def test_open(self):
    """Open: Runs with its Try chosen, looked at."""
    pg = self.overview("other")
    pg.locator(f'#ov li[data-ovitem="batch:{self.other}"] [data-ovattn="open"]').click()
    expect(pg).to_have_url(re.compile(rf"#/runs/other/runs\?batch={self.other}$"))
    expect(pg.locator('#run-view [data-rtab="runs"]')).to_have_class(ON)

  def test_settings_problems(self):
    """A study whose settings have a problem: said first, Settings there; Try and Run refuse."""
    pg = self.open("#/runs/bad", wait="#ov ul.att")
    first = pg.locator("#ov ul.att li").first
    expect(first).to_contain_text(re.compile(r"^✕\d+ problems in its settings \(said above, each a link to its field\): Try and Run refuse until they are put right"))
    first.get_by_role("button", name="Settings").click()
    expect(pg.locator('#run-view [data-rtab="settings"]')).to_have_class(ON)

  def test_under_way_and_tries(self):
    """Under way now: its Run, how far (a bar, how many ended of all, running, pending and Slurm's start), a link to its runs;
    its Try that ended: not there. Tries and Runs: the newest first, where and how its runs are now, each a link."""
    pg = self.overview()
    uw = pg.locator("#ov .uw")
    expect(uw).to_have_count(1)
    expect(uw.locator("a")).to_have_text(f"Run #{self.run_}")
    expect(uw.locator("a")).to_have_attribute("href", f"#/runs/{NAME}/runs?batch={self.run_}")
    expect(uw.locator(".meta")).to_have_text(re.compile(r"^1 of 3 ended · 1 running · 1 pending, start ~Jan 2,? 0?3:04.* · local default$"))
    expect(uw.locator('[role="progressbar"]')).to_have_attribute("aria-valuenow", "33")
    bl = pg.locator("#ov .bl")
    expect(bl).to_have_count(2)
    expect(bl.first).to_contain_text(f"Run #{self.run_} · local default · 3 runs")
    expect(bl.first.locator(".badge")).to_have_text(["1 running", "1 pending", "1 completed"])
    expect(bl.nth(1).locator(".badge")).to_have_text(["1 failed"])
    bl.nth(1).locator("a").click()
    expect(pg).to_have_url(re.compile(rf"#/runs/{NAME}/runs\?batch={self.tri}$"))

  def test_builds_verify_and_machines(self):
    """Builds and Verify a line each, a link to its tab; By machine: the machine, its environment by its short name, how it went;
    a click: Runs, that machine only."""
    pg = self.overview()
    bv = pg.locator("#ov .bv")
    expect(bv.locator("a")).to_have_text(["Builds", "Verify"])
    expect(bv.nth(0).locator(".badge")).to_have_text("1 not up to date")
    expect(bv.nth(1).locator(".badge")).to_have_text("1 not verified")
    expect(bv.nth(1).locator("a")).to_have_attribute("href", f"#/runs/{NAME}/verify")
    row = pg.locator("#ov table.bym tr")
    expect(row).to_have_count(1)
    expect(row.locator("td").first).to_have_text("local")
    m = row.locator("a[data-ovon]")
    expect(m).to_have_text("default")
    expect(m).to_have_attribute("title", "local%default\n(a click: Runs, this machine only)")
    how = row.locator(".bymt a:not([data-ovon])")  # (how it went: n=1's newest failed; a link to that run)
    expect(how).to_have_text("failed")
    expect(how).to_have_attribute("href", re.compile(rf"#/runs/{NAME}/run/\d+$"))
    m.click()
    expect(pg.locator('#run-view [data-rtab="runs"]')).to_have_class(ON)
    expect(pg.locator("#run-view .cmdbar")).to_contain_text("local%default only: the buttons act on its runs")
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/runs")
    pg.locator('#run-view [data-rtab="overview"]').click()  # (back: its Needs attention and Verify, as they are)
    expect(pg.locator("#ov ul.att")).to_be_visible()
    expect(bv.nth(1).locator(".badge")).to_have_text("1 not verified")
    self.assertNoPageErrors(pg)


class SinceTest(PageTest):
  """Since you last looked: the study's events (not another's), the new ones bold (not yours: never news) above the line where
  you left off; seen once the Overview is left (another tab, view, or the page closed) or by Mark as seen, while it is shown
  not; Runs opened takes nothing as seen; All of the study's history: Settings → History."""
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

  def test_seen_once_left(self):
    self.sb.post("/api/activity/seen", {})
    self.events(("s1", "shipyard"), ("s1", "you"), ("s1", "shipyard"), ("other", "shipyard"))
    pg, li = self.since("s1")
    h = pg.locator("#ov h4", has_text="Since you last looked")
    expect(h.locator("[data-ovseen]")).to_have_text("Mark as seen")
    expect(li.filter(has_text="done")).to_have_text([re.compile(r"#3 done: 1 ✓$"), re.compile(r"#1 done: 1 ✓$")])  # (not the other study's #4)
    expect(li.filter(has_text="#4 done")).to_have_count(0)
    expect(pg.locator("#ov ul.ovlog li.unread")).to_have_count(2)
    expect(li.filter(has_text="Run… → #2: 1 run")).not_to_have_class(re.compile("unread"))  # (yours: since, not new)
    count = pg.locator('#run-list a.item[href="#/runs/s1"] .ucount')
    expect(count).to_have_text("2")
    # shown: not seen yet (what was new stays bold while it is read)
    page_modules(pg)
    pg.evaluate("shipyard.refresh(true)")
    pg.wait_for_timeout(500)
    self.assertEqual(self.unread("s1"), 2)
    expect(pg.locator("#ov ul.ovlog li.unread")).to_have_count(2)
    # left (another tab): seen, in every browser; back: nothing new, what was seen under it
    pg.locator('#run-view [data-rtab="runs"]').click()
    self.sb.wait_for(lambda: self.unread("s1") == 0, 10, msg="s1 seen once its Overview was left")
    expect(count).to_have_count(0)
    pg.locator('#run-view [data-rtab="overview"]').click()
    expect(pg.locator("#ov ul.ovlog li.unread")).to_have_count(0)
    expect(pg.locator("#ov")).to_contain_text("Nothing since you last looked.")
    expect(h.locator("[data-ovseen]")).to_have_count(0)
    # something new while it is shown: bold above where you left off; another view: seen
    self.events(("s1", "shipyard"))
    pg.evaluate("shipyard.refresh(true)")
    expect(pg.locator("#ov ul.ovlog li.unread")).to_have_count(1)
    expect(pg.locator("#ov p.leftoff[role=separator]")).to_have_text("where you left off")
    self.assertEqual(pg.locator("#ov ul.ovlog li, #ov p.leftoff").evaluate_all("es => es.findIndex(e => e.matches('p.leftoff'))"), 1)
    pg.locator("#nav-activity").click()
    self.sb.wait_for(lambda: self.unread("s1") == 0, 10, msg="s1 seen once another view was shown")
    self.assertNoPageErrors(pg)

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

  def test_runs_marks_nothing_closing_does(self):
    """Runs opened (a link to it): nothing seen; the Overview then, the page closed: seen."""
    self.sb.post("/api/activity/seen", {})
    self.events(("s3", "shipyard"))
    pg = self.open("#/runs/s3/runs", wait="#rt")
    page_modules(pg)
    pg.evaluate("shipyard.refresh(true)")
    pg.wait_for_timeout(800)
    self.assertEqual(self.unread("s3"), 1)
    expect(pg.locator('#run-list a.item[href="#/runs/s3"] .ucount')).to_have_text("1")
    pg.locator('#run-view [data-rtab="overview"]').click()
    expect(pg.locator("#ov ul.ovlog li.unread")).to_have_count(1)
    pg.wait_for_timeout(300)
    self.assertEqual(self.unread("s3"), 1)
    pg.goto("about:blank")
    self.sb.wait_for(lambda: self.unread("s3") == 0, 10, msg="s3 seen once its page was closed")

  def test_log_not_shown_marks_nothing(self):
    """Left before its log came (or it failed): nothing of it seen, not even its runs finished since (no mark sent)."""
    self.sb.post("/api/activity/seen", {})
    self.events(("s4", "shipyard"))
    seen = []
    def setup(pg):
      pg.on("request", lambda r: seen.append(r.post_data) if r.url.endswith("/api/activity/seen") else None)
      pg.route(re.compile(r"/api/activity\?.*subject=s4"), lambda route: None)  # (never answered)
    pg = self.open("#/runs/s4", wait="#ov", setup=setup)
    expect(pg.locator("#ov")).to_contain_text("loading…")
    expect(pg.locator('#run-list a.item[href="#/runs/s4"] .ucount')).to_have_text("1")
    pg.locator('#run-view [data-rtab="runs"]').click()
    expect(pg.locator("#rt")).to_be_visible()
    pg.wait_for_timeout(500)
    self.assertEqual(seen, [])
    self.assertEqual(self.unread("s4"), 1)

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
