"""The page of a study there at once: its head, its tabs, then each part as it comes in, with its own loading sign until
then (runs/head.js, runs/parts.js): here with the server's answers held back."""

from __future__ import annotations
import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules, patched
from tests.e2e.test_kept_page import CHIP, LIST, worked_out

TOP = "document.querySelector('#run-view .tabbar').getBoundingClientRect().top"
HEAD, WAIT = "#run-view .svhead > .row > h3", "#run-view .pulse"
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

  def test_chip_waits_a_moment(self):
    """'being worked out…' has its place always, and is seen only once it takes a while."""
    pg = self.open("#/runs/demo/points", wait="#run-view table")
    page_modules(pg)
    self.assertEqual(pg.evaluate(f"(e => [getComputedStyle(e).visibility, e.offsetWidth > 20])(document.querySelector({CHIP!r}))"), ["hidden", True])
    worked_out(pg, PLAN)
    seen = pg.evaluate("""async sel => { const e = () => document.querySelector(sel), at = () => getComputedStyle(e()).visibility, wait = ms => new Promise(f => setTimeout(f, ms));
      shipyard.loadRun('open'); while (e().hidden) await wait(5); const a = at(); await wait(600); return [a, at()]; }""", CHIP)
    self.assertEqual(seen, ["hidden", "visible"])

  def test_list_counts(self):
    """The list: a study whose counts are not known '…', one whose are as last known its counts, dimmed."""
    def change(d):
      d["studies"][0].update(counts=None, done=None, working=True)
      d["studies"][1].update(counts={"collected": 3}, done=False, working=True)
    pg = self.open("#/runs", wait=LIST, setup=lambda p: patched(p, "**/api/studies?*", change))
    expect(pg.locator(LIST).nth(0)).to_contain_text("…")
    chips = pg.locator(LIST).nth(1).locator(".chips.counts")
    expect(chips).to_contain_text("3")
    pg.wait_for_timeout(600)
    self.assertLess(float(chips.evaluate("e => getComputedStyle(e).opacity")), 1)

  def test_plan_fails_before_the_head(self):
    """The plan failed before the head came: the head drawn all the same, the Overview with what it is (its commit) under the
    error."""
    def setup(p):
      p.route(PLAN, lambda r: r.fulfill(status=500, json={"error": "boom"}))
      self.held = self.hold(p, "**/api/study/demo/head")
    pg = self.open("#/runs/demo", wait=None, setup=setup)
    expect(pg.locator("#run-view .banner.err")).to_contain_text("boom")
    what = pg.locator("#ov details.about > .meta").first
    expect(what.locator(".ph")).to_have_count(1)
    self.held[1]()
    expect(what).to_contain_text("targets")
    expect(what).to_contain_text("2 data points × 1 repeat")  # (of its own answer: not the plan's)
    expect(what.locator(".ph")).to_have_count(0)
    expect(pg.locator("#run-view .banner.err")).to_contain_text("boom")
    pg.unroute(PLAN)
    pg.errors[:] = [e for e in pg.errors if "500" not in e]

  def test_list_held(self):
    """The study is not held up by the list, nor the list by the study."""
    held = []
    pg = self.open("#/runs/demo/points", wait="#run-view table", setup=lambda p: p.route("**/api/studies?*", lambda r: held.append(r)))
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


ALL_BUT_STATE = re.compile(r"/api/(?!state|events|counts)")  # (every answer the views wait for)


def held_back(pg, glob):
  """The answers to glob kept back until go(): (asked so far, go); asked after it, let through."""
  held, gone = [], []
  pg.route(glob, lambda r: r.continue_() if gone else held.append(r))

  def go():
    gone.append(1)
    for r in held:
      r.continue_()
  return held, go


class FramesTest(PageTest):
  """Each view in the moment it is opened, every answer but the state held back: its headings, filter and tabs, a sign
  where each part comes."""
  # (hash, what must be there, the sign and what it says)
  VIEWS = [("", ["#v-builds > h2 >> nth=0", "#mq:enabled", "#mchips button:disabled >> nth=6", "#mopts [data-mrows] >> nth=0", "#recent-h"],
            "#matrix .pulse", "loading the builds…"),
           ("#demo@local%25default", ["#detail h3", "#detail [data-tab=log]", "#detail [data-do=update]"], "#detail .pulse >> nth=0", "loading the log…"),
           ("#/runs/demo/points", ["#run-view h3", "#run-view [data-rtab=settings]"], "#run-view .pulse", "loading the data points…"),
           ("#/config", ["#cfg-list h4 >> nth=1"], "#cfg-list .pulse", "loading the machines and codes…"),
           ("#/config/codes/demo", ["#cfg-editor h3", "#cfg-editor [data-ctab=history]"], "#cfg-editor .pulse", "loading the code…"),
           ("#/config/machines/_new", ["#cfg-editor h3", "#cfg-editor [data-ctab=toml]"], "#cfg-editor .pulse", "loading the machine…")]

  def opened(self, hash_, glob, **kw):
    """A page at hash_, the answers to glob held back: (it, asked so far, go)."""
    hs = []
    pg = self.open(hash_, setup=lambda p: hs.append(held_back(p, glob)), **kw)
    return pg, *hs[0]

  def test_each_view_held(self):
    for hash_, there, sign, says in self.VIEWS:
      with self.subTest(hash_):
        pg, held, go = self.opened(hash_, ALL_BUT_STATE)
        for sel in there:
          expect(pg.locator(sel)).to_be_visible()
        expect(pg.locator(sign)).to_have_text(says)
        self.assertTrue(held)
        go()
        expect(pg.locator(sign.split(" >> ")[0])).to_have_count(0, timeout=10000)

  def test_a_click_frames_at_once(self):
    """From another view, everything held: the frame in the moment of the click."""
    for link, frame in (("#nav-builds", "#matrix .pulse"), ("#nav-config", "#cfg-list .pulse")):
      with self.subTest(link):
        pg, _, go = self.opened("#/runs", ALL_BUT_STATE, wait="#run-items .pulse")
        pg.wait_for_timeout(300)  # (the state is in)
        took = pg.evaluate("""([link, frame]) => new Promise(done => {
          const t = performance.now(), seen = () => document.querySelector(frame) && !document.querySelector(frame).closest('[hidden]');
          new MutationObserver((_, o) => { if (seen()) { o.disconnect(); done(performance.now() - t); } }).observe(document.body, {subtree: true, childList: true, attributes: true});
          document.querySelector(link).click(); if (seen()) done(performance.now() - t); })""", [link, frame])
        self.assertLess(took, 500)
        go()

  def test_nothing_jumps(self):
    """The matrix and the configuration's list where they were once their answers are in."""
    for hash_, glob, top, done in (("", "**/api/matrix?*", "#matrix", "#matrix td.cell"), ("#/config", "**/api/config", "#cfg-list h4", "#cfg-list a.item")):
      with self.subTest(hash_):
        pg, held, go = self.opened(hash_, glob)
        expect(pg.locator(top).first).to_be_visible()
        self.sb.wait_for(lambda: pg.wait_for_timeout(50) or held, 5, every=0)
        pg.wait_for_timeout(300)  # (the state is in)
        y = f"document.querySelector({top!r}).getBoundingClientRect().y"  # (read in one go: the list is drawn again as each machine's last test comes in)
        was = pg.evaluate(y)
        go()
        expect(pg.locator(done).first).to_be_visible()
        self.assertEqual(pg.evaluate(y), was)

  def test_cell_from_the_matrix(self):
    """A cell clicked, its answer held: its title, state and buttons as the matrix has them, each part's sign; seen before:
    its builds as they were then."""
    pg = self.open("", wait="#matrix td.cell")
    _, go = held_back(pg, "**/api/cell?*")
    pg.locator("#matrix td.cell .badge").click()
    d = pg.locator("#detail .detail")
    expect(d.locator("h3")).to_have_accessible_name("demo@local%default")
    expect(d.locator(".badge").first).to_have_text("never built")
    expect(d.locator("[data-do=update]")).to_be_enabled()
    expect(d.locator(".cols .pulse")).to_have_text(["loading the log…", "loading the builds…"])
    d.locator("[data-tab=why]").click()
    expect(d.locator(".cols .pulse").first).to_have_text("loading the commands…")
    d.locator("[data-tab=log]").click()
    go()
    expect(d).to_contain_text("Never built.")
    pg.unroute("**/api/cell?*")
    pg.keyboard.press("Escape")
    held_back(pg, "**/api/cell?*")
    pg.locator("#matrix td.cell .badge").click()
    expect(d.locator(".hist")).to_have_text("none")  # (as it was)
    expect(d.locator(".cols .pulse")).to_have_text(["loading the log…"])

  def test_a_build_looked_up(self):
    """An old link to a build: 'loading build N' till its cell is known (here: there is none)."""
    pg, _, go = self.opened("#/build/77", "**/api/build/77")
    expect(pg.locator("#detail .pulse")).to_have_text("loading build 77…")
    go()
    expect(pg.locator("#detail")).to_be_empty()
    expect(pg.locator(".toast")).to_contain_text("build 77")
    pg.errors[:] = [e for e in pg.errors if "404" not in e]

  def test_config_as_last_seen(self):
    """Back to a machine seen: its editor at once from the last answer, what is typed kept when the new one comes."""
    pg = self.open("#/config/machines/local", wait="#cfg-editor .fields")
    pg.locator("#cfg-list a.item[href='#/config/codes/demo']").click()
    expect(pg.locator("#cfg-editor h3")).to_contain_text("demo")
    held, go = held_back(pg, "**/api/config")
    pg.locator("#cfg-list a.item[href='#/config/machines/local']").click()
    expect(pg.locator("#cfg-editor h3")).to_contain_text("local")
    expect(pg.locator("#cfg-list a.item.on")).to_contain_text("local")
    t = pg.locator('#cfg-editor input[data-f="title"]')
    t.fill("typed meanwhile")
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or held, 5, every=0)
    go()
    pg.wait_for_timeout(600)
    expect(t).to_have_value("typed meanwhile")
    expect(pg.locator("#cfg-unsaved")).to_be_visible()


if __name__ == "__main__":
  unittest.main()
