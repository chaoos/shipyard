"""The page's history: Back and Forward over its views, and leaving changes not saved (asked; refused, the entries
stay as they were). Its routes: what is open and how it is looked at in the URL (a cell, its tab, an older build, the
filter; a study's tab, a run; the configuration's), opening a thing a new entry, looking at it differently not; a route
that is not one said so."""

import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules
from tests.e2e.test_submission_states import TARGET, Runs

EDITOR = "#cfg-editor .editor"
ROOT = f'{EDITOR} [data-cpanel="machine"] [data-f="root"]'


def settled(pg):
  """Once the page is where the URL says (not on its way back from a step refused)."""
  pg.wait_for_function("() => !shipyard.app.undoing && location.hash === shipyard.app.lastHash")


def where(pg):
  """[hash, the entry's number, the entries]"""
  return pg.evaluate("[location.hash, history.state && history.state.n, history.length]")


def until(pg, what, msg):
  for _ in range(100):
    if what():
      return
    pg.wait_for_timeout(100)
  raise AssertionError(f"timed out: {msg}")


class HistoryTest(PageTest):
  study = False

  def test_back_refused_keeps_the_entries(self):
    """Back (and Forward) from a machine's editor with changes not saved: asked; refused, the editor stays with them,
    the entries as they were; accepted, Back goes to the entry before, and Forward on to the ones after it."""
    pg = self.open("")
    page_modules(pg)
    pg.locator("#nav-config").click()
    pg.locator('#cfg-list a.item[href="#/config/machines/local"]').click()
    pg.wait_for_selector(ROOT)
    pg.locator("#nav-run").click()
    expect(pg.locator("#v-run")).to_be_visible()
    pg.evaluate("history.back()")
    pg.wait_for_selector(ROOT)
    settled(pg)
    here = where(pg)  # (the entries: the page's 4, and the one before it, about:blank)
    self.assertEqual(here[:2], ["#/config/machines/local", 2])
    pg.locator(ROOT).fill("/elsewhere")
    self.assertTrue(pg.evaluate("shipyard.dirtyHere()"))
    asked, answer = [], {"accept": False}
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if answer["accept"] else d.dismiss()))
    for step in ("history.back()", "history.forward()"):
      n = len(asked)
      pg.evaluate(step)
      until(pg, lambda: len(asked) > n, f"asked on {step}")
      settled(pg)
      self.assertEqual(where(pg), here, step)
      expect(pg.locator(ROOT)).to_have_value("/elsewhere")
    self.assertEqual(len(asked), 2, asked)
    self.assertIn("Discard the changes", asked[0])
    # accepted: the entry before (not this one again), the ones after it still there
    answer["accept"] = True
    pg.evaluate("history.back()")
    pg.wait_for_function("() => location.hash === '#/config'")
    settled(pg)
    self.assertEqual(where(pg), ["#/config", 1, here[2]])
    self.assertEqual(len(asked), 3, asked)
    pg.evaluate("history.forward()")
    expect(pg.locator(ROOT)).to_have_value(str(self.sb.root))
    settled(pg)
    pg.evaluate("history.forward()")
    expect(pg.locator("#v-run")).to_be_visible()
    settled(pg)
    self.assertEqual(where(pg), ["#/runs", 3, here[2]])
    self.assertEqual(len(asked), 3, asked)

  def test_builds_link_on_builds_adds_no_entry(self):
    """The Builds link on Builds: no new entry (the route is the one shown); a step over several entries
    refused comes back to where it was, accepted it lands on the first."""
    pg = self.open("")
    page_modules(pg)
    length = where(pg)[2]
    pg.locator("#nav-builds").click()
    self.assertEqual(where(pg), ["#/builds", 0, length])
    pg.locator("#nav-config").click()
    pg.locator('#cfg-list a.item[href="#/config/machines/local"]').click()
    pg.wait_for_selector(ROOT)
    settled(pg)
    here = where(pg)
    self.assertEqual(here[:2], ["#/config/machines/local", 2])
    pg.locator(ROOT).fill("/elsewhere")
    asked, answer = [], {"accept": False}
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if answer["accept"] else d.dismiss()))
    pg.evaluate("history.go(-2)")
    until(pg, lambda: asked, "asked")
    settled(pg)
    self.assertEqual(where(pg), here)
    expect(pg.locator(ROOT)).to_have_value("/elsewhere")
    answer["accept"] = True
    pg.evaluate("history.go(-2)")
    expect(pg.locator("#v-builds")).to_be_visible()
    settled(pg)
    self.assertEqual(where(pg), ["#/builds", 0, here[2]])

  def test_hash_typed_in_refused_goes_back(self):
    """A hash typed in (a new entry) with changes not saved, refused: back to the editor, the entry typed in after it."""
    pg = self.open("#/config/machines/local", wait=ROOT)
    page_modules(pg)
    pg.locator(ROOT).fill("/elsewhere")
    asked = []
    pg.on("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    pg.evaluate("location.hash = '#/runs'")
    until(pg, lambda: asked, "asked")
    settled(pg)
    self.assertEqual(where(pg)[:2], ["#/config/machines/local", 0])
    expect(pg.locator(ROOT)).to_have_value("/elsewhere")
    self.assertTrue(pg.evaluate("!document.querySelector('#v-config').hidden"))


CELL = 'td.cell[data-code="demo"][data-machine="local%default"][data-variant="default"]'
ON = re.compile(r"\bon\b")


class RoutesTest(Runs, PageTest):
  """Two builds of demo (d1, then d2) and demo's runs, completed."""

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.d1 = cls.build_demo()
      cls.d2 = cls.build_demo()
      cls.sb.post("/api/study/demo/submit", {"mode": "fill", "on": [TARGET]})
      cls.sb.wait_for(lambda: (rs := cls.sb.get("/api/study/demo")["runs"]) and all(r["run"] and r["run"]["state"] == "completed" for r in rs),
                      300, every=0.5, msg="demo: its runs completed")
    except BaseException:
      cls.tearDownClass()
      raise

  def hash(self, pg):
    return pg.evaluate("location.hash")

  def tab(self, pg, rid):  # (a run's tab in the strip)
    return pg.locator(f'#run-view .svhead [role=tab][data-rtab="run:{rid}"]')

  def test_cell_and_its_tab(self):
    """A cell opened: a new entry, its route; a tab: the same entry, in the URL (a reload shows it); Back: before the
    cell."""
    pg = self.open("")
    page_modules(pg)
    pg.locator(CELL).locator(".badge").click()
    expect(pg.locator("#detail .detail h3")).to_have_accessible_name("demo@local%default")
    self.assertEqual(where(pg)[:2], ["#demo@local%25default", 1])
    self.assertEqual(self.hash(pg), pg.evaluate("shipyard.cellHash({code: 'demo', machine: 'local%default', variant: 'default'})"))
    pg.locator('#detail [data-tab="env"]').click()
    self.assertEqual(where(pg)[:2], ["#demo@local%25default?tab=env", 1])
    pg.reload()
    expect(pg.locator('#detail [data-tab="env"]')).to_have_class(ON)
    expect(pg.locator("#detail .detail h3")).to_have_accessible_name("demo@local%default")
    pg.go_back()
    expect(pg.locator("#detail .detail")).to_have_count(0)
    self.assertEqual(self.hash(pg), "#/builds")
    expect(pg.locator(CELL)).not_to_have_class(re.compile(r"\bsel\b"))

  def test_older_build_picked(self):
    """An older build of History: #/build/ID, a new entry; Back: the cell's newest again."""
    pg = self.open("#demo@local%25default", wait=f'#detail .hist [data-b="{self.d1}"]')
    expect(pg.locator(f'#detail .hist [data-b="{self.d2}"]')).to_have_class(ON)
    pg.locator(f'#detail .hist [data-b="{self.d1}"]').click()
    expect(pg.locator(f'#detail .hist [data-b="{self.d1}"]')).to_have_class(ON)
    self.assertEqual(self.hash(pg), f"#/build/{self.d1}")
    pg.go_back()
    expect(pg.locator(f'#detail .hist [data-b="{self.d2}"]')).to_have_class(ON)
    self.assertEqual(self.hash(pg), "#demo@local%25default")
    pg.go_forward()
    expect(pg.locator(f'#detail .hist [data-b="{self.d1}"]')).to_have_class(ON)

  def test_unknown_route_said(self):
    pg = self.open("#/nope")
    expect(pg.locator(".toast[role=alert]")).to_contain_text("No such page: #/nope")
    expect(pg.locator("#v-activity")).to_be_visible()  # (the start page)
    self.assertEqual(self.hash(pg), "#/activity")
    pg.evaluate("location.hash = '#/config/bogus'")  # (typed in: the same)
    expect(pg.locator(".toast[role=alert]").last).to_contain_text("No such page: #/config/bogus")
    pg.wait_for_function("() => location.hash === '#/activity'")

  def test_filter_in_the_url(self):
    """What is typed in the filter: in the URL once typing paused (the entry the same); the URL in a page that remembers
    no filter: that filter."""
    pg = self.open("")
    pg.locator("#mq").fill("quda")
    pg.wait_for_function("() => location.hash.endsWith('?q=quda')")
    self.assertEqual(where(pg)[:2], ["#/builds?q=quda", 0])
    pg.locator('#mchips [data-mst="failed"]').click()
    self.assertEqual(self.hash(pg), "#/builds?q=quda&st=failed")
    fresh = self.open("#?q=quda")  # (a link of before: Builds)
    expect(fresh.locator("#mq")).to_have_value("quda")
    expect(fresh.locator(CELL)).to_have_count(0)

  def test_study_tab_and_run(self):
    """A study's tab: in the URL, a reload shows it (none: its Overview); a run opened: its tab, its route, a new entry, a
    reload shows it; closed: Runs' route, the same entry; Back: the entry before, the run not opened again."""
    pg = self.open("#/runs/demo", wait="#run-view [data-rtab]")
    expect(pg.locator('[data-rtab="overview"]')).to_have_class(ON)
    pg.locator('[data-rtab="plot"]').first.click()
    self.assertEqual(where(pg)[:2], ["#/runs/demo/plot", 0])
    pg.reload()
    expect(pg.locator('[data-rtab="plot"]').first).to_have_class(ON)
    pg.locator('[data-rtab="overview"]').click()
    self.assertEqual(self.hash(pg), "#/runs/demo")
    pg.locator('[data-rtab="runs"]').first.click()
    self.assertEqual(self.hash(pg), "#/runs/demo/runs")
    rc = pg.locator("#run-view td.rc[data-rid]").first
    rid = rc.get_attribute("data-rid")
    rc.click()
    expect(self.tab(pg, rid)).to_have_attribute("aria-selected", "true")
    expect(pg.locator("#run-detail #run-head")).to_be_visible()
    self.assertEqual(where(pg)[:2], [f"#/runs/demo/run/{rid}", 1])
    pg.reload()
    expect(self.tab(pg, rid)).to_have_attribute("aria-selected", "true")
    expect(pg.locator("#run-detail #run-head")).to_be_visible()
    pg.locator(f'#run-view .svhead [role=tablist] [data-rtclose="{rid}"]').click()
    expect(self.tab(pg, rid)).to_have_count(0)
    self.assertEqual(where(pg)[:2], ["#/runs/demo/runs", 1])
    pg.go_back()
    self.assertEqual(where(pg)[:2], ["#/runs/demo/runs", 0])
    expect(self.tab(pg, rid)).to_have_count(0)
    expect(pg.locator("#run-detail")).to_have_count(0)

  def test_back_and_tabs_at_once(self):
    """Back from a run, Forward to it, a tab's link: shown before the study's answer is in (seconds for a large one)."""
    pg = self.open("#/runs/demo/runs", wait="#run-view td.rc[data-rid]")
    rc, held = pg.locator("#run-view td.rc[data-rid]").first, []
    tab = self.tab(pg, rc.get_attribute("data-rid"))
    rc.click()
    expect(tab).to_be_visible()
    pg.route("**/api/study/demo?*", lambda r: held.append(r))
    pg.go_back()
    expect(tab).to_have_count(0)
    pg.go_forward()
    expect(tab).to_have_attribute("aria-selected", "true")
    pg.evaluate("location.hash = '#/runs/demo/results'")
    expect(pg.locator('[data-rtab="results"]').first).to_have_class(ON)
    self.assertTrue(held)
    for r in held:
      r.continue_()
    pg.unroute("**/api/study/demo?*")
    expect(pg.locator('[data-rtab="results"]').first).to_have_class(ON)

  def test_escape_closes_the_run(self):
    """Escape closes the run's tab shown (its ✕ named): Runs' route."""
    rid = self.sb.get("/api/study/demo")["runs"][0]["run"]["id"]
    pg = self.open(f"#/runs/demo/run/{rid}", wait="#run-detail #run-head")
    expect(pg.locator(f'#run-view .svhead [role=tablist] [data-rtclose="{rid}"]')).to_have_attribute("aria-label", f"Close run {rid}")
    pg.keyboard.press("Escape")
    expect(self.tab(pg, rid)).to_have_count(0)
    expect(pg.locator("#run-detail")).to_have_count(0)
    self.assertEqual(self.hash(pg), "#/runs/demo/runs")

  def test_escape_on_another_tab_keeps_the_run(self):
    """Escape on a study's other tab (its settings): the run's tab is not shown, so not closed."""
    rid = self.sb.get("/api/study/demo")["runs"][0]["run"]["id"]
    pg = self.open(f"#/runs/demo/run/{rid}", wait="#run-detail #run-head")
    pg.locator('[data-rtab="settings"]').first.click()
    pg.locator("#study-form input[type=text]:visible").first.press("Escape")
    self.assertEqual(self.hash(pg), f"#/runs/demo/settings?open={rid}")
    pg.locator('[data-rtab="runs"]').first.click()
    self.assertEqual(self.hash(pg), f"#/runs/demo/runs?open={rid}")
    self.tab(pg, rid).click()
    expect(pg.locator("#run-detail #run-head")).to_be_visible()
    self.assertEqual(self.hash(pg), f"#/runs/demo/run/{rid}")

  def test_run_by_id(self):
    """#/run/ID: its study's route in its place, the run's tab shown, marked among its point's runs; a run not there:
    said, the studies."""
    first = self.sb.get("/api/study/demo")["runs"][0]["run"]["id"]
    self.try_("demo", "n=1")
    rid = self.wait_final("demo", "n=1")["id"]
    self.assertGreater(rid, first)
    for i, want in ((rid, f"#/runs/demo/run/{rid}"), (first, f"#/runs/demo/run/{first}")):
      with self.subTest(run=i):
        pg = self.open(f"#/run/{i}")
        pg.wait_for_function(f"() => location.hash === '{want}'")
        expect(self.tab(pg, i)).to_have_attribute("aria-selected", "true")
        expect(pg.locator(f'#run-detail .ptruns tr.rc.sel[data-rid="{i}"]')).to_have_count(1)
        self.assertEqual(where(pg)[:2], [want, 0])  # (in place of #/run/ID: no entry of its own)
    # (Escape while it loads: the run's tab shown before closed; the run then shown all the same, in its tab)
    pg.evaluate("""() => { const f = window.fetch;
      window.fetch = (u, o) => /\\/api\\/run\\/\\d+$/.test(u) ? new Promise(r => setTimeout(r, 1500)).then(() => f(u, o)) : f(u, o); }""")
    pg.evaluate(f"location.hash = '#/run/{rid}'")
    expect(pg.locator("#run-view")).to_contain_text(f"loading run {rid}")
    pg.keyboard.press("Escape")
    pg.wait_for_function(f"() => location.hash === '#/runs/demo/run/{rid}'")
    expect(self.tab(pg, rid)).to_have_attribute("aria-selected", "true")
    expect(self.tab(pg, first)).to_have_count(0)
    pg = self.open("#/run/999999")
    expect(pg.locator(".toast[role=alert]")).to_contain_text("No run 999999")
    pg.wait_for_function("() => location.hash === '#/runs'")
    expect(pg.locator("#run-list a.item").first).to_be_visible()
    pg.errors[:] = [e for e in pg.errors if not re.search(r"status of 404\b", e)]

  def test_run_before_its_plan(self):
    """A run's URL, its study's plan held back: its head, 'loading run N…' once; then the run opened, its output."""
    rid, held = self.sb.get("/api/study/demo")["runs"][0]["run"]["id"], []
    pg = self.open(f"#/runs/demo/run/{rid}", wait="#run-view .tabbar", setup=lambda p: p.route("**/api/study/demo?*", lambda r: held.append(r)))
    expect(pg.locator("#run-view .pulse")).to_have_text(f"loading run {rid}…")
    expect(pg.locator("#run-view h3")).to_have_text("demo")
    for r in held:
      r.continue_()
    pg.unroute("**/api/study/demo?*")
    expect(pg.locator("#run-detail #run-head")).to_be_visible()
    expect(self.tab(pg, rid)).to_have_attribute("aria-selected", "true")
    expect(pg.locator("#run-view .pulse")).to_have_count(0)
    self.assertEqual(self.hash(pg), f"#/runs/demo/run/{rid}")

  def test_settings_step_and_config_routes(self):
    """A study's settings step and a machine's or code's step or tab (a machine's Test too): in the URL, and opened by
    it; a machine not there: said, the lists shown."""
    pg = self.open("#/runs/demo/settings/script", wait='#study-form .stabs [data-sftab="script"].on')
    expect(pg.locator('[data-sfpanel="script"]')).to_be_visible()
    pg.locator('#study-form .stabs [data-sftab="outputs"]').click()
    self.assertEqual(self.hash(pg), "#/runs/demo/settings/outputs")
    pg = self.open("#/config/codes/demo/where", wait='#cfg-editor .csteps [data-cstep="where"].on')
    expect(pg.locator('#cfg-editor [data-cpanel="where"]')).to_be_visible()
    pg.locator('#cfg-editor .csteps [data-cstep="build"]').click()
    self.assertEqual(self.hash(pg), "#/config/codes/demo/build")
    pg.locator('#cfg-editor [data-ctab="toml"]').click()
    self.assertEqual(self.hash(pg), "#/config/codes/demo/toml")
    pg = self.open("#/config/machines/local/test", wait='#cfg-editor [data-ctab="test"].on')  # (a machine's Test tab)
    expect(pg.locator("#cfg-test")).to_be_visible()
    expect(pg.locator('#cfg-editor [data-cpanel="machine"]')).to_be_hidden()
    pg.locator('#cfg-editor [data-ctab="form"]').click()
    self.assertEqual(self.hash(pg), "#/config/machines/local")
    expect(pg.locator('#cfg-editor [data-cpanel="machine"]')).to_be_visible()
    pg.locator('#cfg-editor [data-ctab="test"]').click()
    self.assertEqual(self.hash(pg), "#/config/machines/local/test")
    pg = self.open("#/config/cleanup?machine=local", wait="#cfg-cleanup")  # (Clean up of one machine; the list's item on)
    expect(pg.locator("#cfg-list a.item.on")).to_have_attribute("href", "#/config/cleanup")
    expect(pg.locator("#cfg-cleanup tbody[data-cgroup]")).to_have_count(1)
    pg.locator('#cfg-cleanup a[href="#/config/cleanup"]').click()
    self.assertEqual(self.hash(pg), "#/config/cleanup")
    self.assertEqual(pg.title(), "Clean up · Configuration — Shipyard")
    pg = self.open("#/config/codes/demo/test", wait='#cfg-editor [data-ctab="form"].on')  # (a code has none: its form)
    expect(pg.locator('#cfg-editor [data-ctab="test"]')).to_have_count(0)
    pg = self.open("#/config/machines/nosuch")
    expect(pg.locator(".toast[role=alert]")).to_contain_text("No machine nosuch")
    pg.wait_for_function("() => location.hash === '#/config/machines'")
    expect(pg.locator("#cfg-list a.item").first).to_be_visible()
    expect(pg.locator("#cfg-editor")).to_contain_text("Choose a machine or code")

  def test_links_are_numbered(self):
    """A link to a route clicked: a new entry with its number (as go() writes it); the page's title says where."""
    pg = self.open("#/runs")
    pg.locator('#run-list a.item[href="#/runs/demo"]').click()
    expect(pg.locator("#run-view h3")).to_contain_text("demo")
    self.assertEqual(where(pg)[:2], ["#/runs/demo", 1])
    expect(pg.locator('[data-rtab="overview"]')).to_have_class(ON)  # (a study opens on its Overview)
    self.assertEqual(pg.title(), "Overview · demo — Shipyard")
    pg.locator('[data-rtab="runs"]').click()
    self.assertEqual(pg.title(), "Runs · demo — Shipyard")
    pg.locator("#nav-config").click()
    self.assertEqual(where(pg)[:2], ["#/config", 2])
    self.assertEqual(pg.title(), "Configuration — Shipyard")


if __name__ == "__main__":
  unittest.main()
