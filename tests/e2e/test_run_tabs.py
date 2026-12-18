"""A run opens in a tab of its own after the study's fixed tabs, several at once (in the URL: ?open=), each closed by its ✕
(Delete on it, a middle click, Escape in it): its state's dot, the runs of its point there, a deleted run's tab marked, 'N
more ▾' for those that do not fit; each keeps its own output tab; Back never reopens a tab closed; the fixed tabs cannot be
closed."""

import re
import unittest

from tests.e2e.base import PageTest, expect

NAME, OTHER = "rt", "rt2"
TOML = """\
name = "{name}"
title = "{title}"
code = "demo"
targets = ["local%default"]
script = "job.sh"

[axes]
n = [1, 2, 3]
"""
ON = re.compile(r"\bon\b")


class RunTabsTest(PageTest):
  """rt: n=1 a failed run, then a completed one; n=2 failed; n=3 completed. rt2: n=1 completed."""
  study = False
  viewport = {"width": 1440, "height": 900}

  @classmethod
  def prepare(cls, sb):
    sb.add_study(NAME, TOML.format(name=NAME, title="Run tabs"))
    sb.add_study(OTHER, TOML.format(name=OTHER, title="Other"))
    y = sb.yard()
    try:
      cls.old = sb.add_run(y, NAME, "n=1", "failed", queued=1765800000)
      cls.ids = {slug: sb.add_run(y, NAME, slug, state, queued=1765800100) for slug, state in (("n=1", "completed"), ("n=2", "failed"), ("n=3", "completed"))}
      cls.other = sb.add_run(y, OTHER, "n=1", "completed", queued=1765800000)
    finally:
      y.db.close()

  def runs(self, pg=None):
    pg = pg or self.open(f"#/runs/{NAME}/runs", wait="#run-view td.rc")
    expect(pg.locator("#run-view td.rc").first).to_be_visible()
    return pg

  def cell(self, pg, rid):
    return pg.locator(f'#run-view td.rc[data-rid="{rid}"] a.rclink')

  def tab(self, pg, rid):
    return pg.locator(f'#run-view .svhead [role=tab][data-rtab="run:{rid}"]')

  def test_opens_in_a_tab_of_its_own(self):
    """A click on a run: its tab after the fixed ones and a divider (its state's dot, '#ID default · n 3', its ✕), shown in place
    of Runs; another: a second tab; each its URL (?open= the tabs open); the browser tab's title its id."""
    pg = self.runs()
    a, b = self.ids["n=3"], self.ids["n=2"]
    self.cell(pg, a).click()
    expect(self.tab(pg, a)).to_have_attribute("aria-selected", "true")
    expect(self.tab(pg, a)).to_have_text(f"#{a} default · n 3")
    expect(self.tab(pg, a).locator(".rdot")).to_have_class(re.compile(r"\bs-completed\b"))
    expect(self.tab(pg, a)).to_have_attribute("title", f"run {a} · local%default · n=3 · completed")
    expect(pg.locator("#run-view .svhead .tsep")).to_have_count(1)
    expect(pg.locator("#run-detail #run-head")).to_contain_text(f"n=3 · r1")
    expect(pg.locator("#run-view td.rc")).to_have_count(0)  # (Runs not shown)
    expect(pg.locator('#run-detail [data-run="closelog"]')).to_have_count(0)  # (its ✕ is its tab's)
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/run/{a}")
    expect(pg).to_have_title(f"#{a} · Run tabs — Shipyard")
    pg.locator('#run-view [data-rtab="runs"]').click()
    self.cell(pg, b).click()
    expect(self.tab(pg, b)).to_have_attribute("aria-selected", "true")
    expect(self.tab(pg, b).locator(".rdot")).to_have_class(re.compile(r"\bs-failed\b"))
    expect(pg.locator("#run-view .svhead [role=tablist] .runtab:not([hidden])")).to_have_count(2)
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/run/{b}?open={a},{b}")
    self.tab(pg, a).click()
    expect(pg.locator("#run-detail #run-head")).to_contain_text("n=3")
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/run/{a}?open={a},{b}")
    pg.locator('#run-view [data-rtab="overview"]').click()  # (on every tab of the study: in the URL)
    expect(pg.locator("#ov")).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}?open={a},{b}")
    pg.reload()  # (a reload, a link copied: the same tabs)
    expect(self.tab(pg, b)).to_be_visible()
    expect(self.tab(pg, a)).to_be_visible()
    expect(pg.locator('#run-view [data-rtab="overview"]')).to_have_attribute("aria-selected", "true")
    expect(pg.locator("#run-view .svhead [role=tab]:not(.runtab) + .brx")).to_have_count(0)  # (the fixed tabs: no ✕)

  def test_close_back_where_it_was_opened(self):
    """Its ✕: Runs again, the focus on its cell; the history's entry replaced: Back does not open it again (nor another
    closed since); Back right after opening one closes it again."""
    pg = self.runs()
    a, b = self.ids["n=3"], self.ids["n=1"]
    self.cell(pg, a).click()
    expect(self.tab(pg, a)).to_be_visible()
    pg.locator('#run-view [data-rtab="runs"]').click()
    self.cell(pg, b).click()
    expect(self.tab(pg, b)).to_have_attribute("aria-selected", "true")
    pg.locator(f'#run-view .svhead [role=tablist] [data-rtclose="{b}"]').click()
    expect(self.tab(pg, b)).to_have_count(0)
    expect(pg.locator('#run-view [data-rtab="runs"]')).to_have_attribute("aria-selected", "true")
    expect(self.cell(pg, b)).to_be_focused()
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/runs?open={a}")
    pg.locator(f'#run-view .svhead [role=tablist] [data-rtclose="{a}"]').click()  # (one not shown: nothing else changes)
    expect(self.tab(pg, a)).to_have_count(0)
    expect(pg.locator('#run-view [data-rtab="runs"]')).to_have_attribute("aria-selected", "true")
    pg.go_back()  # (to the entry of a, shown: closed since, not opened again)
    pg.wait_for_function(f"location.hash === '#/runs/{NAME}/runs'")
    expect(pg.locator("#run-view .svhead [role=tablist] .runtab")).to_have_count(0)
    expect(pg.locator("#run-view td.rc").first).to_be_visible()
    c = self.ids["n=2"]
    self.cell(pg, c).click()
    expect(self.tab(pg, c)).to_be_visible()
    pg.go_back()  # (right after opening: closed again)
    expect(self.tab(pg, c)).to_have_count(0)
    expect(pg.locator('#run-view [data-rtab="runs"]')).to_have_attribute("aria-selected", "true")
    pg.evaluate(f"location.hash = '#/runs/{NAME}/run/{b}?open={a},{b}'")  # (a link typed in, a bookmark: closed before, opened all the same)
    expect(self.tab(pg, b)).to_have_attribute("aria-selected", "true")
    expect(self.tab(pg, a)).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/run/{b}?open={a},{b}")

  def test_close_by_keys_and_middle_click(self):
    """Delete on a run tab, Escape in its body (not in the head), a middle click: closed; Delete on a fixed tab: nothing."""
    a, b, c = self.ids["n=1"], self.ids["n=2"], self.ids["n=3"]
    pg = self.open(f"#/runs/{NAME}/run/{c}?open={a},{b},{c}", wait="#run-detail #run-head")
    expect(self.tab(pg, c)).to_have_attribute("aria-selected", "true")
    pg.locator("#run-detail #run-head").click()
    pg.keyboard.press("Escape")
    expect(self.tab(pg, c)).to_have_count(0)
    expect(self.tab(pg, b)).to_have_attribute("aria-selected", "true")  # (opened by its URL: the run tab on its left)
    self.tab(pg, b).focus()
    pg.keyboard.press("Delete")
    expect(self.tab(pg, b)).to_have_count(0)
    self.tab(pg, a).click(button="middle")
    expect(pg.locator("#run-view .svhead [role=tablist] .runtab")).to_have_count(0)
    expect(pg.locator('#run-view [data-rtab="runs"]')).to_have_attribute("aria-selected", "true")
    pg.locator('#run-view [data-rtab="verify"]').focus()
    pg.keyboard.press("Delete")
    pg.keyboard.press("Escape")
    expect(pg.locator("#run-view .svhead [role=tab]")).to_have_count(8)
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/runs")

  def test_runs_of_its_point(self):
    """Its point's runs on its machine below its errors, this one marked; a click on another: its own tab."""
    a, old = self.ids["n=1"], self.old
    pg = self.open(f"#/runs/{NAME}/run/{a}", wait="#run-detail #run-head")
    pts = pg.locator("#run-detail details.ptruns")
    expect(pts.locator("summary")).to_have_text("Runs of this point on local default (2)")
    expect(pts.locator("tr.rc")).to_have_count(2)
    expect(pts.locator(f'tr.rc.sel[data-rid="{a}"]')).to_have_count(1)
    pts.locator(f'tr.rc[data-rid="{old}"] a.rclink').click()
    expect(self.tab(pg, old)).to_have_attribute("aria-selected", "true")
    expect(pg.locator("#run-detail #run-head")).to_contain_text(f"#{old}")
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/run/{old}?open={a},{old}")
    pg.locator(f'#run-view .svhead [role=tablist] [data-rtclose="{old}"]').click()  # (back where it was opened from: the tab of a)
    expect(self.tab(pg, a)).to_have_attribute("aria-selected", "true")
    expect(pg.locator(f'#run-detail tr.rc[data-rid="{old}"] a.rclink')).to_be_focused()
    expect(pg.locator("#run-detail details.ptruns")).to_have_count(1)
    pg2 = self.open(f"#/runs/{NAME}/run/{self.ids['n=3']}", wait="#run-detail #run-head")  # (its only run: none)
    expect(pg2.locator("#run-detail details.ptruns")).to_have_count(0)

  def test_each_keeps_its_own(self):
    """Each tab its own output tab, kept while another is shown; another study and back: its tabs there again."""
    a, b = self.ids["n=1"], self.ids["n=3"]
    pg = self.open(f"#/runs/{NAME}/run/{a}?open={a},{b}", wait="#run-detail [data-logtab='stderr']")
    pg.locator("#run-detail [data-logtab='stderr']").click()
    expect(pg.locator("#run-detail [data-logtab='stderr']")).to_have_class(ON)
    self.tab(pg, b).click()
    expect(pg.locator("#run-detail #run-head")).to_contain_text("n=3")
    expect(pg.locator("#run-detail [data-logtab='stdout']")).to_have_class(ON)
    self.tab(pg, a).click()
    expect(pg.locator("#run-detail #run-head")).to_contain_text("n=1")
    expect(pg.locator("#run-detail [data-logtab='stderr']")).to_have_class(ON)
    pg.locator(f'#run-list a.item[href="#/runs/{OTHER}"]').click()
    expect(pg.locator("#ov")).to_be_visible()
    expect(pg.locator("#run-view .svhead [role=tablist] .runtab")).to_have_count(0)
    pg.locator(f'#run-list a.item[href="#/runs/{NAME}"]').click()
    expect(self.tab(pg, a)).to_be_visible()
    expect(self.tab(pg, b)).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}?open={a},{b}")

  def test_a_deleted_run_and_none_here(self):
    """A run deleted while its tab is open: the tab stays, struck ('#ID deleted'), its body says so; ?open= with a run of
    another study: a link there; with none: 'no run ID here'."""
    y = self.sb.yard()
    try:
      gone = self.sb.add_run(y, NAME, "n=2", "completed", queued=1765800200)
    finally:
      y.db.close()
    pg = self.open(f"#/runs/{NAME}/run/{gone}?open={self.other},99999,{gone}", wait="#run-detail #run-head")
    expect(self.tab(pg, gone)).to_have_class(re.compile(r"^(?!.*\bgone\b)"))
    self.sb.post(f"/api/study/{NAME}/runs", {"delete": [gone], "there": False, "runs": []})
    pg.locator('#run-view .svhead [data-run="poll"]').click()
    expect(self.tab(pg, gone)).to_have_class(re.compile(r"\bgone\b"))
    expect(self.tab(pg, gone)).to_have_text(f"#{gone} deleted")
    expect(pg.locator("#run-detail")).to_contain_text(f"Run {gone} is not there any more: deleted")
    expect(self.tab(pg, 99999)).to_have_text("no run 99999 here")
    self.tab(pg, 99999).click()
    expect(pg.locator("#run-detail")).to_contain_text("No run 99999 here.")
    self.tab(pg, self.other).click()
    link = pg.locator("#run-detail a", has_text="open it there")
    expect(pg.locator("#run-detail")).to_contain_text(f"Run {self.other} is of study {OTHER}")
    link.click()
    expect(self.tab(pg, self.other)).to_have_attribute("aria-selected", "true")
    expect(pg.locator("#run-view .svhead h3")).to_have_text("Other")
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{OTHER}/run/{self.other}")
    pg.errors = [e for e in pg.errors if "404" not in e]  # (no run 99999: its look-up's answer)

  def test_more_than_fit(self):
    """Those that do not fit in the line: 'N more ▾', a menu of them, the latest first, each with its ✕; the one shown always
    in the line; Close others, Close all runs. A page too narrow for even one beside the fixed tabs: the run tabs in a line of
    their own below them, as many as fit there."""
    ids = [self.old, *self.ids.values()]
    pg = self.open(f"#/runs/{NAME}/run/{ids[-1]}?open={','.join(map(str, ids))}", wait="#run-detail #run-head")
    strip, more = pg.locator("#run-view .svhead [role=tablist]"), pg.locator("#run-view [data-rtmore]")
    pg.set_viewport_size({"width": 1000, "height": 800})
    expect(strip).to_have_class(re.compile(r"\brtline\b"))
    expect(pg.locator("#run-view .svhead [role=tablist] .runtab:not([hidden])")).to_have_count(len(ids))
    expect(more).to_be_hidden()
    pg.set_viewport_size({"width": 1280, "height": 800})
    expect(strip).not_to_have_class(re.compile(r"\brtline\b"))
    expect(more).to_be_visible()
    expect(self.tab(pg, ids[-1])).to_be_visible()
    more.click()
    menu = pg.locator("#rt-menu")
    expect(menu).to_be_visible()
    left, hidden, said = pg.evaluate("""() => [[...document.querySelectorAll('#run-view [role=tablist] .runtab[hidden]')].map(t => +t.dataset.rtab.slice(4)),
      [...document.querySelectorAll('#rt-menu .rtmi:not([hidden])')].map(e => +e.dataset.rtmi), document.querySelector('#run-view [data-rtmore]').textContent]""")
    self.assertTrue(left)
    self.assertNotIn(ids[-1], left)
    self.assertEqual(hidden, left[::-1])  # (those not in the line, the latest first)
    self.assertEqual(said, f"{len(left)} more ▾")
    pg.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(self.tab(pg, ids[-1])).to_be_visible()  # (Escape: the menu only)
    more.click()
    menu.locator(f'[data-rtab="run:{hidden[0]}"]').click()
    expect(self.tab(pg, hidden[0])).to_have_attribute("aria-selected", "true")
    expect(self.tab(pg, hidden[0])).to_be_visible()
    more.click()
    menu.locator("[data-rtothers]").click()
    expect(pg.locator("#run-view .svhead [role=tablist] .runtab")).to_have_count(1)
    expect(more).to_be_hidden()
    pg.set_viewport_size({"width": 1440, "height": 900})
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/run/{hidden[0]}")


if __name__ == "__main__":
  unittest.main()
