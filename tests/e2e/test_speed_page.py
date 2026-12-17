"""The page of a study there at once: its head, its tabs, then each part as it comes in, with its own loading sign until
then (runs/head.js, runs/parts.js): here with the server's answers held back."""

from __future__ import annotations
import time
import unittest

from tests.e2e.base import PageTest, expect, page_modules, patched
from tests.e2e.test_kept_page import CHIP, LIST, worked_out

TOP = "document.querySelector('#run-view .tabbar').getBoundingClientRect().top"
HEAD, WAIT = "#run-view .detail > .row > h3", "#run-view .pulse"
PLAN, OTHER = "**/api/study/demo?*", "**/api/study/other?*"


class SpeedPageTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    sb.add_study("other")

  def hold(self, pg, glob):
    """The answers to glob kept back until go(): (asked so far, go)."""
    held = []
    pg.route(glob, lambda r: held.append(r))

    def go():
      for r in held:
        r.continue_()
      pg.unroute(glob)  # (one held meanwhile: let through)
    return held, go

  def test_frame_at_once(self):
    """A study chosen, its plan held back: its title, its buttons off, its tabs, 'loading the runs…'; then the plan around the same
    heading (focused: it stays so), the tab bar where it was."""
    pg = self.open("#/runs", wait=LIST)
    held, go = self.hold(pg, OTHER)
    pg.locator(LIST + "[href='#/runs/other']").focus()
    t = time.monotonic()
    pg.keyboard.press("Enter")
    expect(pg.locator(HEAD)).to_have_text("other")
    expect(pg.locator(WAIT)).to_have_text("loading the runs…")
    self.assertLess(time.monotonic() - t, 2, "the frame, at once")
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or held, 5, every=0)
    for act in ("try", "run", "cancel", "delruns", "poll"):
      expect(pg.locator(f"#run-view [data-run={act}]")).to_be_disabled()
    expect(pg.locator("#run-view .tabbar [role=tab]")).to_have_count(7)
    expect(pg.locator("#run-view .sdesc, #run-view .ph").first).to_be_visible()
    expect(pg.locator(HEAD)).to_be_focused()
    pg.wait_for_timeout(300)  # (its head is in)
    was = pg.evaluate(TOP)
    pg.evaluate(f"window.was = document.querySelector({HEAD!r})")
    go()
    expect(pg.locator("#run-view [data-run=run]")).to_be_enabled()
    expect(pg.locator("#run-view table").first).to_be_visible()
    expect(pg.locator(WAIT)).to_have_count(0)
    self.assertTrue(pg.evaluate(f"window.was === document.querySelector({HEAD!r})"), "the same heading")
    expect(pg.locator(HEAD)).to_be_focused()
    self.assertAlmostEqual(pg.evaluate(TOP), was, delta=1)

  def test_tabs_meanwhile(self):
    """The tabs work before the plan is there: each says what it waits for."""
    pg = self.open("#/runs/demo", wait=HEAD, setup=lambda p: self.hold(p, PLAN))
    for tab, says in (("builds", "the builds"), ("process", "the values"), ("plot", "the values"), ("results", "the values"), ("runs", "the runs")):
      pg.locator(f"#run-view [data-rtab={tab}]").click()
      expect(pg.locator(f"#run-view [data-rtab={tab}]")).to_have_attribute("aria-selected", "true")
      expect(pg.locator(WAIT)).to_have_text(f"loading {says}…")

  def test_seen_before(self):
    """Back to a study seen: its runs as last seen at once, said to be worked out anew after a moment, then the new ones; nothing moves."""
    pg = self.open("#/runs/demo", wait="#run-view table")
    rows = pg.locator("#run-view .wrap tbody tr")
    n = rows.count()
    top = pg.evaluate(TOP)
    pg.locator(LIST + "[href='#/runs/other']").click()
    expect(pg.locator(HEAD)).to_have_text("other")
    expect(pg.locator("#run-view [data-run=run]")).to_be_enabled()
    _, go = self.hold(pg, PLAN)
    pg.locator(LIST + "[href='#/runs/demo']").click()
    expect(pg.locator(HEAD)).to_have_text("demo")
    self.assertEqual(rows.count(), n)  # (read once: as they are with the plan held back)
    expect(pg.locator("#run-view [data-run=run]")).to_be_enabled()
    self.assertEqual(pg.evaluate(TOP), top)
    expect(pg.locator(CHIP)).to_be_visible()
    self.assertIn("as of", pg.locator(CHIP).get_attribute("title"))
    self.assertEqual(pg.evaluate(TOP), top)
    toml = self.sb.studies / "demo" / "study.toml"
    was = toml.read_text()
    self.addCleanup(toml.write_text, was)
    toml.write_text(was.replace("[1, 2]", "[1, 2, 3]"))
    go()
    expect(pg.locator("#run-view .wrap tbody")).to_contain_text("3", timeout=8000)
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or rows.count() > n, 8, every=0, msg="the new row")
    expect(pg.locator(CHIP)).to_be_hidden(timeout=8000)

  def test_chip_waits_a_moment(self):
    """'being worked out…' has its place always, and is seen only once it takes a while."""
    pg = self.open("#/runs/demo", wait="#run-view table")
    page_modules(pg)
    self.assertEqual(pg.evaluate(f"(e => [getComputedStyle(e).visibility, e.offsetWidth > 20])(document.querySelector({CHIP!r}))"), ["hidden", True])
    worked_out(pg, PLAN)
    seen = pg.evaluate("""async sel => { const e = () => document.querySelector(sel), at = () => getComputedStyle(e()).visibility, wait = ms => new Promise(f => setTimeout(f, ms));
      shipyard.loadRun('open'); while (e().hidden) await wait(5); const a = at(); await wait(600); return [a, at()]; }""", CHIP)
    self.assertEqual(seen, ["hidden", "visible"])

  def test_settings_without_the_plan(self):
    """Settings: its form as soon as it is in; what is typed is kept when the plan comes."""
    held = []
    pg = self.open("#/runs/demo/settings", wait="#study-form", setup=lambda p: p.route(PLAN, lambda r: held.append(r)))
    title = pg.locator('#study-form [data-s="title"]')
    title.fill("typed meanwhile")
    self.assertTrue(held)
    expect(pg.locator("#run-view [data-run=run]")).to_be_disabled()
    for r in held:
      r.continue_()
    pg.unroute(PLAN)
    pg.wait_for_timeout(700)
    expect(title).to_have_value("typed meanwhile")
    expect(title).to_be_focused()
    title.blur()
    expect(pg.locator("#run-view [data-run=run]")).to_be_enabled(timeout=8000)
    expect(title).to_have_value("typed meanwhile")

  def test_list_counts(self):
    """The list: a study whose counts are not known '…', one whose are as last known its counts, dimmed."""
    def change(d):
      d["studies"][0].update(counts=None, done=None, working=True)
      d["studies"][1].update(counts={"completed": 3}, done=False, working=True)
    pg = self.open("#/runs", wait=LIST, setup=lambda p: patched(p, "**/api/studies?*", change))
    expect(pg.locator(LIST).nth(0)).to_contain_text("…")
    chips = pg.locator(LIST).nth(1).locator(".chips.counts")
    expect(chips).to_contain_text("3")
    pg.wait_for_timeout(600)
    self.assertLess(float(chips.evaluate("e => getComputedStyle(e).opacity")), 1)

  def test_plan_fails(self):
    """The plan fails: the head stays, the error with Retry under its tabs; Settings works all the same."""
    pg = self.open("#/runs/demo", wait=HEAD, setup=lambda p: p.route(PLAN, lambda r: r.fulfill(status=500, json={"error": "boom"})))
    expect(pg.locator("#run-view .banner.err")).to_contain_text("boom")
    expect(pg.locator(HEAD)).to_have_text("demo")
    expect(pg.locator("#run-view [data-run=run]")).to_be_disabled()
    pg.locator("#run-view [data-rtab=settings]").click()
    expect(pg.locator("#study-form")).to_be_visible()
    pg.locator("#run-view [data-rtab=runs]").click()
    pg.unroute(PLAN)
    pg.locator("#run-view [data-retry]").click()
    expect(pg.locator("#run-view table").first).to_be_visible()
    expect(pg.locator("#run-view [data-run=run]")).to_be_enabled()
    pg.errors[:] = [e for e in pg.errors if "500" not in e]

  def test_another_chosen_meanwhile(self):
    """Another study chosen while the first is held: the first never drawn."""
    pg = self.open("#/runs", wait=LIST)
    held, go = self.hold(pg, "**/api/study/demo**")
    pg.locator(LIST + "[href='#/runs/demo']").click()
    expect(pg.locator(HEAD)).to_have_text("demo")
    pg.locator(LIST + "[href='#/runs/other']").click()
    expect(pg.locator("#run-view [data-run=run]")).to_be_enabled()
    pg.evaluate("""() => { window.seen = new Set(); const v = document.querySelector('#run-view'), see = () => { const h = v.querySelector('h3'); seen.add(h && h.textContent); };
      see(); new MutationObserver(see).observe(v, {childList: true, subtree: true}); }""")
    self.assertTrue(held)
    go()
    pg.wait_for_timeout(800)
    self.assertEqual(pg.evaluate("[...seen]"), ["other"])

  def test_list_held(self):
    """The study is not held up by the list, nor the list by the study."""
    held = []
    pg = self.open("#/runs/demo", wait="#run-view table", setup=lambda p: p.route("**/api/studies?*", lambda r: held.append(r)))
    expect(pg.locator("#run-list .pulse")).to_be_visible()
    for r in held:
      r.continue_()
    pg.unroute("**/api/studies?*")
    expect(pg.locator(LIST).first).to_be_visible()

  def test_said_in_the_tab(self):
    """Working (the last known shown): the tab's content stays, the chip says so."""
    pg = self.open("#/runs/demo/builds", wait="#run-view table")
    worked_out(pg, PLAN)
    page_modules(pg)
    pg.evaluate("shipyard.loadRun('open')")
    expect(pg.locator(CHIP)).to_be_visible()
    expect(pg.locator("#run-view table").first).to_be_visible()
    pg.unroute(PLAN)
    expect(pg.locator(CHIP)).to_be_hidden(timeout=8000)


if __name__ == "__main__":
  unittest.main()
