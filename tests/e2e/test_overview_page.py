"""A study's Overview: what needs you of it (Needs attention's items of this study only, with their buttons, gone once dealt
with; its settings' problems), its Tries and Runs under way and how far, its builds and Verify a line each, how it went on
each machine (a click: Runs, that machine only), its newest Tries and Runs, its node-hours."""

import contextlib
import re
import sqlite3
import time
import unittest

from tests.e2e.base import PageTest, expect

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


if __name__ == "__main__":
  unittest.main()
