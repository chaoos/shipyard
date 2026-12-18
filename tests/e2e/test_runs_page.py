"""The Runs view: switching study (the list's highlight and the new study loading at once; a late answer of the study
left dropped); the list of studies in view (sticky, its own scroll, the study chosen in its sight; narrow: a short box
above the study; the filter, two lines a study, the deleted ones readable); the points chosen by their rows' boxes (a box
chooses its point's cell, with the run it shows; tick-all, shift-click ranges, clear); the counts of the list and the header the same; the
outdated data points counted as points (a run of several: each), the runs chosen (Data) per study; a run's detail: when it ran, its values; a run that never ran
(its build failed): its build a link, no output asked for; a completed run with nothing on stdout opens on its output
file; its job.sh a tab; its paths in one line, its table's columns packed; the machine
the buttons act on said once; the node-hours to run and used."""

import csv
import io
import json
import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules, patched
from tests.e2e.test_submission_states import TARGET, Runs

from shipyard.names import sh_path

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


# rpold: 2 runs of 3 points each (m in one run), then its job script changed (a comment line): both outdated
RPOLD = f"""\
  name = "rpold"
  code = "demo"
  targets = ["{TARGET}"]
  script = "job.sh"
  one_run = ["m"]

  [axes]
  n = [1, 2]
  m = [1, 2, 3]

  [[extract]]
  name = "time"
  regex = 'time: ([0-9.]+)'

  [[plot]]
  name = "time"
  x = "n"
  y = ["time"]
  """
RPOLD_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
{env}
# shipyard: for m
echo m={m}
{launcher} {prefix}/bin/demo --n {n}
# shipyard: end
"""

# rpout: its values from an output file (bench.log), nothing on stdout
RPOUT = f"""\
  name = "rpout"
  code = "demo"
  targets = ["{TARGET}"]
  script = "job.sh"

  [axes]
  n = [1, 2]

  [[output]]
  name = "bench"
  path = "bench.log"

  [[extract]]
  name = "time"
  file = "bench"
  regex = 'time: ([0-9.]+)'
  """
RPOUT_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
{env}
{launcher} {prefix}/bin/demo --n {n} > bench.log
"""
# rpsteps: a run whose second job step fails, the script goes on (set +e): it completes, and counts
RPSTEPS = f"""\
name = "rpsteps"
code = "demo"
targets = ["{TARGET}"]
script = "job.sh"
[axes]
n = [1]
[[extract]]
name = "time"
regex = 'time: ([0-9.]+)'
"""
RPSTEPS_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
{env}
set +e
{launcher} {prefix}/bin/demo --n {n}
{launcher} false
{launcher} {prefix}/bin/demo --n {n}
"""


class StudySwitchTest(PageTest):
  """Another study chosen: the list and the pane say so at once, its buttons off; the old study's answers dropped."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("other")

  def header(self, pg, name):
    expect(pg.locator("#run-view h3")).to_have_text(name)
    expect(pg.locator("#run-view [data-run=poll]")).to_be_enabled()

  def test_switch_shows_the_new_study_loading(self):
    pg = self.open("#/runs/demo/runs", wait="#run-view [data-run=poll]")
    self.header(pg, "demo")
    held = []
    pg.route("**/api/study/other*", lambda r: held.append(r))
    pg.locator("#run-list a.item", has_text="other").click()
    expect(pg.locator("#run-list a.item.on")).to_have_attribute("href", "#/runs/other")
    expect(pg.locator("#run-view h3")).to_have_text("other")
    expect(pg.locator('#run-view [data-rtab="overview"]')).to_have_class("on")  # (its Overview: a grey bar where what is loading comes)
    expect(pg.locator("#run-view #ov .ph")).not_to_have_count(0)
    expect(pg.locator("#run-view [data-run]:enabled")).to_have_count(0)
    pg.wait_for_timeout(300)
    self.assertTrue(held)
    for r in held:
      r.continue_()
    pg.unroute("**/api/study/other*")  # (a request held meanwhile: let through)
    self.header(pg, "other")
    expect(pg.locator("#run-view .pulse, #run-view .ph")).to_have_count(0)

  def test_late_answer_of_the_old_study_dropped(self):
    held = []
    pg = self.open("#/runs/demo/runs", wait="#run-list a.item:has-text('other')",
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
    pg = self.open("#/runs/demo/runs", wait="#run-view [data-run=poll]:enabled")
    page_modules(pg)
    sent = []
    pg.on("request", lambda r: "/poll" in r.url and sent.append(r.url))
    pg.evaluate("shipyard.app.runSel = 'other'")
    pg.locator("#run-view [data-run=poll]").click()
    pg.wait_for_timeout(500)
    self.assertEqual(sent, [])


class RunsListTest(PageTest):
  """25 studies more: the list longer than the window, so it scrolls on its own; gone1 removed (under Deleted)."""

  @classmethod
  def prepare(cls, sb):
    for i in range(1, 26):
      sb.add_study(f"list-{i:02}")
    sb.add_study("gone1")

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    cls.sb.post("/api/study/gone1/delete", {})

  def at(self, w, h, hash_):
    self.viewport = {"width": w, "height": h}
    return self.open(hash_, wait="#run-list a.item.on")

  def rect(self, pg, sel):
    return pg.eval_on_selector(sel, "e => { const r = e.getBoundingClientRect(); return {top: r.top, bottom: r.bottom, left: r.left, right: r.right, height: r.height}; }")

  def inside(self, pg, sel, box_sel):
    r, b = self.rect(pg, sel), self.rect(pg, box_sel)
    head = pg.locator(f"{box_sel} .lhead")
    top = self.rect(pg, f"{box_sel} .lhead")["bottom"] if head.count() else b["top"]  # (below the sticky head: R-05)
    self.assertGreaterEqual(r["top"], top - 1, f"{sel} above {box_sel}'s sight")
    self.assertLessEqual(r["bottom"], b["bottom"] + 1, f"{sel} below {box_sel}'s sight")

  def test_pick_low_study_scrolls_in(self):
    pg = self.at(1400, 800, "#/runs/list-01/runs")
    pg.eval_on_selector("#run-list", "el => { el.scrollTop = el.scrollHeight; }")
    pg.locator('#run-list a.item[href="#/runs/list-25"]').click()
    pg.wait_for_function("() => location.hash === '#/runs/list-25'")
    expect(pg.locator("#run-view h3")).to_have_text("list-25")
    pg.wait_for_timeout(600)  # (a smooth scroll)
    top = self.rect(pg, "#run-view")["top"]
    self.assertTrue(0 <= top < 200, top)
    self.assertTrue(pg.evaluate("scrollY + innerHeight <= document.documentElement.scrollHeight + 1"), "a blank area below the page")

  def test_reveal_when_page_scrolled(self):
    pg = self.at(760, 700, "#/runs/list-01/runs")
    pg.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    pg.evaluate("location.hash = '#/runs/list-02/runs'")
    expect(pg.locator("#run-view h3")).to_have_text("list-02")
    pg.wait_for_function("() => { const t = document.querySelector('#run-view').getBoundingClientRect().top; return t >= 0 && t < 700; }", timeout=2000)

  def test_list_is_sticky_and_scrolls(self):
    pg = self.at(1400, 800, "#/runs/list-01/runs")
    self.assertEqual(pg.eval_on_selector("#run-list", "e => getComputedStyle(e).position"), "sticky")
    self.assertTrue(pg.eval_on_selector("#run-list", "e => e.scrollHeight > e.clientHeight"), "the list does not scroll")
    self.assertLessEqual(self.rect(pg, "#run-list")["bottom"], 800)
    pg.mouse.move(800, 400)
    pg.mouse.wheel(0, 400)  # (the page scrolled: the list stays where it is)
    pg.wait_for_timeout(300)
    top = self.rect(pg, "#run-list")["top"]
    self.assertGreaterEqual(top, pg.evaluate("document.querySelector('header').offsetHeight"))

  def test_deep_link_reveals_item(self):
    pg = self.at(1400, 600, "#/runs/list-25/runs")
    self.inside(pg, "#run-list a.item.on", "#run-list")
    self.assertEqual(pg.locator("#run-list a.item.on").get_attribute("href"), "#/runs/list-25")

  def test_listed_later_revealed(self):
    """A study not in the list asked for before (made, restored since): brought into sight once a later one lists it."""
    def without(d):  # (the first list: list-25 not there yet)
      d["studies"] = [s for s in d["studies"] if s["name"] != "list-25"]
    self.viewport = {"width": 1400, "height": 600}
    pg = self.open("#/runs/list-01/runs", wait="#run-list a.item.on", setup=lambda pg: patched(pg, "**/api/studies?*", without))
    pg.unroute("**/api/studies?*")
    pg.evaluate("location.hash = '#/runs/list-25/runs'")
    pg.wait_for_selector('#run-list a.item.on[href="#/runs/list-25"]')
    self.inside(pg, "#run-list a.item.on", "#run-list")

  def test_narrow_stacks_capped(self):
    pg = self.at(760, 900, "#/runs/list-01/runs")
    self.assertEqual(pg.eval_on_selector("#run-list", "e => getComputedStyle(e).position"), "static")
    self.assertLessEqual(self.rect(pg, "#run-list")["height"], 0.35 * 900 + 2)
    self.assertLess(self.rect(pg, "#run-view")["top"], 900)

  def names(self, pg):  # (the studies listed, not the deleted ones)
    return [x.strip() for x in pg.locator("#run-items > a.item .ttl").all_inner_texts()]

  def test_filter(self):
    """Each word in a study's name, title, codes or machines; the open one stays listed; drawn anew (a poll) the box keeps
    its focus and caret; Escape empties it."""
    pg = self.at(1400, 800, "#/runs/list-01/runs")
    page_modules(pg)
    pg.locator("#run-q").fill("list-2")
    expect(pg.locator("#run-items > a.item")).to_have_count(7)
    self.assertEqual(self.names(pg), ["list-01", *(f"list-{i}" for i in range(20, 26))])  # (list-01: open)
    expect(pg.locator("#run-items")).not_to_contain_text("gone1")
    pg.eval_on_selector("#run-q", "e => e.setSelectionRange(2, 2)")
    pg.evaluate("shipyard.loadRun(true)")
    pg.wait_for_timeout(500)
    self.assertTrue(pg.evaluate("document.activeElement === document.querySelector('#run-q')"), "the box lost its focus")
    self.assertEqual(pg.eval_on_selector("#run-q", "e => e.selectionStart"), 2)
    pg.keyboard.press("Escape")
    expect(pg.locator("#run-q")).to_have_value("")
    expect(pg.locator("#run-items > a.item")).to_have_count(26)  # (list-01 … list-25 and demo; gone1 deleted)
    pg.locator("#run-q").fill("zzz")
    expect(pg.locator("#run-items")).to_contain_text("No study matches “zzz”")
    pg.reload()  # (kept for the tab's session)
    expect(pg.locator("#run-q")).to_have_value("zzz")
    expect(pg.locator("#run-items > a.item")).to_have_count(1)
    pg.evaluate("sessionStorage.clear()")

  def test_slash_focuses_filter(self):
    pg = self.open("#/runs", wait="#run-items a.item")
    pg.evaluate("document.activeElement.blur()")
    pg.keyboard.press("/")
    self.assertTrue(pg.evaluate("document.activeElement === document.querySelector('#run-q')"), "/ did not focus the filter")
    expect(pg.locator("#run-q")).to_have_value("")

  def test_item_two_lines(self):
    """A study in two lines (its title, its codes and machines); its codes and machines in full in its title."""
    pg = self.at(1400, 800, "#/runs/list-01/runs")
    hs = pg.eval_on_selector_all("#run-items > a.item", """xs => xs.map(x => [x.getBoundingClientRect().height,
      x.querySelector('.ttl').getBoundingClientRect().height])""")  # (a line: the title's)
    self.assertEqual(len(hs), 26)
    for h, line in hs:
      self.assertLess(h, 3 * line)
    title = pg.locator('#run-items a.item[href="#/runs/list-01"]').get_attribute("title")
    self.assertIn("machines: local%default", title)
    self.assertIn("codes: demo", title)
    expect(pg.locator('#run-items a.item[href="#/runs/list-01"] > .meta')).to_have_text("demo · 1 machine")

  def test_deleted_stays_open_and_reads(self):
    pg = self.at(1400, 800, "#/runs/list-01/runs")
    page_modules(pg)
    d = pg.locator('#run-items details.cfgdel')
    expect(d.locator("summary")).to_have_text("Deleted (1)")
    d.locator("summary").click()
    expect(d).to_have_attribute("open", "")
    pg.evaluate("shipyard.loadRun(true)")
    pg.evaluate("shipyard.loadRun(true)")
    pg.wait_for_timeout(300)
    expect(d).to_have_attribute("open", "")
    item = d.locator("a.item")
    expect(item).to_contain_text(re.compile(r"removed .* ago"))
    self.assertNotIn("study,", item.inner_text())

  def asked(self, pg):  # (the paths the page asks for from now on)
    paths = []
    pg.on("request", lambda r: paths.append(re.sub(r"^https?://[^/]+|\?.*$", "", r.url)))
    return paths

  def not_found(self, pg):  # (the browser's 'Failed to load resource' lines of a 404 out of pg.errors: how many)
    n = len(pg.errors)
    pg.errors[:] = [e for e in pg.errors if not re.fullmatch(r"console: Failed to load resource: .*\b404\b.*", e)]
    return n - len(pg.errors)

  def test_unknown_study(self):
    """A study that is not there: said so at once (no endless loading, no banner), and not asked for again."""
    pg = self.open("#/runs/nosuch/runs", wait="#run-items a.item")
    expect(pg.locator("#run-view")).to_contain_text("No study nosuch here", timeout=3000)
    expect(pg.locator("#run-view .pulse")).to_have_count(0)
    self.assertEqual(pg.locator("#run-banner").inner_html(), "")
    page_modules(pg)
    paths = self.asked(pg)
    pg.evaluate("shipyard.loadRun(true)")
    pg.wait_for_timeout(1000)
    pg.evaluate("shipyard.loadRun(true)")
    pg.wait_for_timeout(500)
    self.assertIn("/api/studies", paths)
    self.assertEqual([p for p in paths if p.startswith("/api/study/nosuch")], [])
    expect(pg.locator("#run-view")).to_contain_text("No study nosuch here")
    self.assertEqual(self.not_found(pg), 2)  # (asked for once, on opening: its head, its plan)

  def test_unknown_study_settings_tab(self):
    pg = self.open("#/runs/nosuch/runs", wait="#run-items a.item")
    expect(pg.locator("#run-view")).to_contain_text("No study nosuch here")
    page_modules(pg)
    paths = self.asked(pg)
    pg.evaluate("shipyard.app.runTab = 'settings'")
    pg.evaluate("shipyard.loadRun(true)")
    pg.wait_for_timeout(500)
    self.assertNotIn("/api/study/nosuch/form", paths)
    self.assertEqual(pg.locator("#run-banner").inner_html(), "")
    expect(pg.locator("#run-view")).to_contain_text("No study nosuch here")
    self.assertEqual(self.not_found(pg), 2)

  def test_deleted_study_link(self):
    pg = self.open("#/runs/gone1/runs", wait="#run-items a.item")
    link = pg.locator("#run-view a", has_text="Its versions")
    expect(link).to_be_visible()
    link.click()
    expect(pg.locator("#vhist-dlg")).to_be_visible()
    expect(pg.locator("#vhist-dlg h4")).to_contain_text("gone1")
    self.not_found(pg)

  def test_gone_while_on_settings(self):
    """A study removed while its form is open (nothing changed in it): a poll says so; back again: its form."""
    pg = self.open("#/runs/list-24/settings", wait="#study-form")
    pg.route("**/api/study/list-24**", lambda r: r.fulfill(status=404, content_type="application/json", body=json.dumps({"error": "Not found: No study 'list-24'"})))
    patched(pg, "**/api/studies?*", lambda d: d.update(studies=[s for s in d["studies"] if s["name"] != "list-24"]))
    expect(pg.locator("#run-view")).to_contain_text("No study list-24 here", timeout=15000)
    expect(pg.locator('#run-items a.item[href="#/runs/list-24"]')).to_have_count(0)  # (the list's answer in too: none in its handler when unrouted)
    pg.unroute("**/api/study/list-24**")
    pg.unroute("**/api/studies?*")
    expect(pg.locator("#study-form")).to_have_count(1, timeout=15000)
    self.assertGreaterEqual(self.not_found(pg), 1)

  def test_filter_box_stays_when_list_scrolls(self):
    pg = self.at(1400, 600, "#/runs/list-01/runs")
    pg.eval_on_selector("#run-list", "e => { e.scrollTop = e.scrollHeight; }")
    pg.wait_for_timeout(200)
    q, b = self.rect(pg, "#run-q"), self.rect(pg, "#run-list")
    self.assertGreaterEqual(q["top"], b["top"])
    self.assertLessEqual(q["bottom"], b["bottom"])
    self.assertGreater(pg.eval_on_selector("#run-list", "e => e.scrollTop"), 0)


class RunsPageTest(Runs, PageTest):
  """The Runs view of rp, its 12 runs completed; of rpold, its 2 runs completed and outdated since; of rpout, its 2
  runs completed; of rpsteps, its run completed, one of its job steps failed."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("rp", RP)
    sb.add_study("rpold", RPOLD, RPOLD_JOB)
    sb.add_study("rpout", RPOUT, RPOUT_JOB)
    sb.add_study("rpsteps", RPSTEPS, RPSTEPS_JOB)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.build_demo()
      for name, n in (("rp", 12), ("rpold", 2), ("rpout", 2), ("rpsteps", 1)):
        cls.sb.post(f"/api/study/{name}/submit", {"mode": "fill", "on": [TARGET]})
        cls.sb.wait_for(lambda name=name, n=n: (rs := [r for r in cls.sb.get(f"/api/study/{name}")["runs"] if r["run"]]) and len(rs) == n
                        and all(r["run"]["state"] == "completed" and not r["run"]["copying"] for r in rs),
                        300, every=0.5, msg=f"{name}: {n} runs completed")
      job = cls.sb.studies / "rpold" / "job.sh"
      job.write_text(job.read_text() + "# changed\n")  # (rpold's runs: outdated)
    except BaseException:
      cls.tearDownClass()
      raise

  def box(self, pg, slug):
    """The box of point slug's row."""
    return pg.locator(f'#run-view input[data-ptsel="{slug}"]')

  def chosen(self, pg):
    return sorted({x.get_attribute("data-ptsel") for x in pg.locator("#run-view input[data-ptsel]:checked").all()})

  def test_point_choice(self):
    pg = self.open("#/runs/rp/runs", wait="#run-view input[data-ptsel]")
    b = self.box(pg, "n=1")
    b.click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(1)
    bar = pg.locator("#run-view .cmdbar")
    expect(bar).to_contain_text("1 chosen: 1 completed · clear")
    hash_ = pg.evaluate("location.hash")
    bar.get_by_role("link", name="clear").click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(0)
    expect(bar.locator(".said")).to_have_text(re.compile(r"^Nothing chosen"))
    self.assertEqual(pg.evaluate("location.hash"), hash_)

  def test_tick_all_and_range(self):
    pg = self.open("#/runs/rp/runs", wait="#run-view input[data-ptsel]")
    pg.locator("#run-view [data-ptsel-all]").click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(6)
    expect(pg.locator("#run-view .cmdbar")).to_contain_text("6 chosen: 6 completed")
    self.box(pg, "n=1").click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(5)
    self.assertTrue(pg.locator("#run-view [data-ptsel-all]").evaluate("e => e.indeterminate && !e.checked"))
    pg.locator("#run-view .cmdbar").get_by_role("link", name="clear").click()
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(0)
    self.assertFalse(pg.locator("#run-view [data-ptsel-all]").evaluate("e => e.indeterminate || e.checked"))
    self.box(pg, "n=2").click()
    self.box(pg, "n=4").click(modifiers=["Shift"])
    expect(pg.locator("#run-view input[data-ptsel]:checked")).to_have_count(3)
    self.assertEqual(self.chosen(pg), ["n=2", "n=3", "n=4"])

  def test_range_starts_in_this_study(self):
    pg = self.open("#/runs/rp/runs", wait="#run-view input[data-ptsel]")
    self.box(pg, "n=1").click()
    pg.evaluate("location.hash = '#/runs/demo/runs'")
    boxes = pg.locator('#run-view input[data-ptsel="n=2"]')
    expect(boxes).to_have_count(1)
    boxes.click(modifiers=["Shift"])  # (the first click here: no range from rp's n=1)
    expect(pg.locator("#run-view .cmdbar")).to_contain_text("1 chosen")
    self.assertEqual(self.chosen(pg), ["n=2"])

  def test_plot_click_does_not_choose(self):
    pg = self.open("#/runs/rp/runs", wait="#run-view input[data-ptsel]")
    page_modules(pg)
    pg.locator('#run-view [data-rtab="plot"]').click()
    pt = pg.locator("#run-view .plotcard svg [data-pt]").first
    pt.click(force=True)  # (a transparent circle over the point)
    expect(pg.locator("#run-view .plotpick")).to_be_visible()
    self.assertEqual(pg.evaluate("shipyard.app.runChosen.size"), 0)

  def test_plots_follow_the_theme(self):
    """A theme chosen while plots are shown: the figures and the lines' colour fields in its colours, at once."""
    pg = self.open("#/runs/rp/plot", wait="#pl .plotcard svg [data-pt]", setup=lambda p: p.emulate_media(color_scheme="light"))
    look = """() => { const c = document.querySelector('#pl .plotcard'); return [c.querySelector('svg rect').getAttribute('fill'), c.querySelector('input[data-pcol]').value]; }"""
    auto = pg.evaluate(look)
    self.assertNotEqual(auto[0], "#1f1f22")
    pg.locator("#theme").click()
    self.assertEqual(pg.evaluate(look), auto)  # (light, as the system's)
    pg.locator("#theme").click()
    dark = pg.evaluate(look)
    self.assertEqual(dark[0], "#1f1f22")
    self.assertNotEqual(dark[1], auto[1])
    pg.locator("#theme").click()
    self.assertEqual(pg.evaluate(look), auto)

  def test_list_and_header_agree(self):
    """The list's counts and the header's: the same chips in the same order; rpold's runs outdated, not completed."""
    for name in ("rp", "rpold"):
      with self.subTest(study=name):
        pg = self.open(f"#/runs/{name}/runs", wait="#run-view .detail .chips.counts .badge")
        head = pg.locator("#run-view .detail .row:has(h3) .chips.counts .badge")
        item = pg.locator("#run-list .item.on .chips.counts .badge")
        expect(item.first).to_be_attached()
        self.assertEqual(item.all_inner_texts(), head.all_inner_texts())
        if name == "rpold":
          self.assertIn("2 outdated", head.all_inner_texts())
          self.assertFalse([x for x in head.all_inner_texts() if "completed" in x])

  def test_node_hours_wording(self):
    """Used, nothing to run (its Overview); a run's share of a second not as 0.00."""
    pg = self.open("#/runs/rp", wait="#run-view details.about")
    head = pg.locator("#ov")
    if any(r["run"] and r["run"]["node_hours"] for r in self.sb.get("/api/study/rp")["runs"]):  # (runs of less than a second: none used, not "used 0")
      expect(head).to_contain_text(re.compile(r"Node-hours\s*used (<0\.01|\d+\.\d+) on local", re.I))
    else:
      expect(head).not_to_contain_text("node-hours", ignore_case=True)
    expect(head).not_to_contain_text("–")
    expect(head).not_to_contain_text("to run")
    pg.locator('[data-rtab="runs"]').click()
    expect(pg.locator("#run-view td.rc").first).to_be_visible()
    self.assertFalse([x for x in pg.locator("#run-view td.rc").all_inner_texts() if "0.00 nh" in x])

  def test_outdated_left_out_said(self):
    """Data points, not runs: rpold's 2 runs of 3 points each are 6 outdated data points in Results, Plot and Post-process
    (beside Data, and in the empty tab), which take them once chosen (Show: Latest per point); and on the command line."""
    pg = self.open("#/runs/rpold/runs", wait="#run-view td.rc")
    for tab in ("plot", "process", "results"):
      with self.subTest(tab=tab):
        pg.locator(f'#run-view [data-rtab="{tab}"]').click()
        expect(pg.locator("#databar")).to_contain_text("6 outdated data points")
        expect(pg.locator("#run-view .detail")).to_contain_text("No current")
        expect(pg.locator("#run-view .detail")).to_contain_text(": 6 outdated data points (Data above: “Latest per point” or “All” shows them)")
    got = self.sb.post("/api/study/rpold/process", {"post": {"extract": [], "derive": [], "combine": ""}, "outdated": False})
    self.assertEqual((got["left"], got["outdated"]), ({"outdated": 6, "off": 0, "gone": 0}, 2))  # (runs: for a page of before)
    pg.locator("#databar [data-dlatest]").click()
    expect(pg.locator("#data-use")).to_have_value("latest")
    expect(pg.locator("#data-use")).to_be_focused()
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(6)
    expect(pg.locator("#databar")).not_to_contain_text("outdated data point")  # (said of Current only)
    pg.select_option("#data-use", "current")
    expect(pg.locator("#databar")).to_contain_text("6 outdated data points")
    r = self.sb.cli("study", "results", "rpold")
    self.assertIn("6 outdated data points left out (--data latest shows them)", r.stderr)
    self.assertNotIn("data point", r.stdout)
    self.assertTrue(list(csv.reader(io.StringIO(r.stdout.partition("\n")[2]))))  # (after its first line: the table)

  def test_data_per_study(self):
    """Chosen in one study, not in the next one opened; there again on going back to it."""
    pg = self.open("#/runs/rpold/results", wait="#data-use")
    pg.select_option("#data-use", "all")
    expect(pg.locator("#run-view table.runs td.num").first).to_be_visible()  # (the outdated runs shown)
    pg.evaluate("location.hash = '#/runs/rp/results'")
    expect(pg.locator("#run-view .detail h3")).to_contain_text("rp")
    expect(pg.locator("#run-view table.runs td.num").first).to_be_visible()
    expect(pg.locator("#data-use")).to_have_value("current")
    pg.evaluate("location.hash = '#/runs/rpold/runs'")
    pg.locator('#run-view [data-rtab="results"]').click()
    expect(pg.locator("#data-use")).to_have_value("all")

  def run_id(self, slug="n=1", rep=2, study="rp"):
    """The run that is repeat rep of slug (2: the newest of rp's: the one in its cell)."""
    return next(r["run"]["id"] for r in self.sb.get(f"/api/study/{study}")["runs"] if r["slug"] == slug and r["rep"] == rep)

  def open_run(self, pg, rid):
    """A click on the run's cell: its detail with its output."""
    pg.locator(f'#run-view td.rc[data-rid="{rid}"]').click()
    pg.wait_for_selector(f"#run-detail pre[data-keep^='log:{rid}:']")

  def focus_in_cell(self, pg, rid):
    return pg.evaluate(f"""() => {{ const td = document.querySelector('#run-view td[data-rid="{rid}"]');
      return !!td && td.contains(document.activeElement); }}""")

  def test_open_run_reveals_detail(self):
    """A run opened: its detail in sight below the header (all of it: it fits; its stdout copied back shown, not only the
    log's end), the focus on its heading, kept over a redraw."""
    self.viewport = {"width": 1280, "height": 800}
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc")
    page_modules(pg)
    self.open_run(pg, self.run_id())
    expect(pg.locator("#run-detail .row.meta", has_text="copied back")).to_be_visible()
    self.assertLess(pg.evaluate("document.querySelector('#run-detail').offsetHeight"), 800 - 100)
    pg.wait_for_function("""() => { const r = document.querySelector('#run-detail').getBoundingClientRect();
      return r.top >= document.querySelector('header').offsetHeight && r.top < 760 && r.bottom <= innerHeight + 1; }""", timeout=3000)
    self.assertEqual(pg.evaluate("document.activeElement.id"), "run-head")
    pg.evaluate("shipyard.loadRun(true)")
    pg.wait_for_timeout(300)
    self.assertEqual(pg.evaluate("document.activeElement.id"), "run-head")

  def test_close_returns_focus(self):
    """Escape, or its tab's ✕, closes the run: the focus back on its cell."""
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc")
    rid = self.run_id("n=2", 2)
    self.open_run(pg, rid)
    pg.keyboard.press("Escape")
    expect(pg.locator("#run-detail")).to_have_count(0)
    self.assertTrue(self.focus_in_cell(pg, rid))
    self.open_run(pg, rid)
    close = pg.locator(f'#run-view .svhead [role=tablist] [data-rtclose="{rid}"]')
    expect(close).to_have_attribute("aria-label", f"Close run {rid}")
    close.click()
    expect(pg.locator("#run-detail")).to_have_count(0)
    self.assertTrue(self.focus_in_cell(pg, rid))
    self.assertNotIn("/run/", pg.evaluate("location.hash"))

  def test_keyboard_reaches_runs(self):
    """Tab from the list's filter: the study's tabs, then the link of each cell's run, read out with its id and state;
    Enter opens the run by its route, Escape closes it. Back by Shift+Tab: none under the bar of commands, which stays (the
    table has no box of its own: the page scrolls)."""
    self.viewport = {"width": 1280, "height": 500}
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc")
    pg.locator("#run-q").focus()
    seen, links = [], pg.locator("#run-view a.rclink")
    expect(links).to_have_count(6)
    for _ in range(80):
      pg.keyboard.press("Tab")
      seen.append(pg.evaluate("(e => e.dataset.rtab ? `${e.role} ${e.dataset.rtab}` : e.matches('a.rclink') ? e.hash : '')(document.activeElement)"))
      if seen[-1] == links.last.evaluate("e => e.hash"):
        break
    self.assertEqual([x for x in seen if x], ["tab runs", *links.evaluate_all("as => as.map(a => a.hash)")])
    self.assertGreater(pg.evaluate("scrollY"), 0)
    for _ in range(40):
      pg.keyboard.press("Shift+Tab")
      top = pg.evaluate("""() => { const e = document.activeElement;
        return e.closest('#rt td') ? e.getBoundingClientRect().top - document.querySelector('#run-view .cmdbar.rbar').getBoundingClientRect().bottom : null; }""")
      if top is None:
        break
      self.assertGreaterEqual(top, 0, pg.evaluate("document.activeElement.outerHTML"))
    self.assertIsNone(top, "out of the table's rows")
    rid = self.run_id("n=1", 2)
    link = pg.locator(f'#run-view td.rc[data-rid="{rid}"] a.rclink')
    expect(link).to_have_accessible_name(f"r2, run {rid}: completed")
    link.focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("#run-detail")).to_be_visible()
    expect(pg.locator("#run-head")).to_be_focused()
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/rp/run/{rid}")
    pg.keyboard.press("Escape")
    expect(pg.locator("#run-detail")).to_have_count(0)
    expect(link).to_be_focused()

  def test_run_link_new_tab(self):
    """A run's link has its route: in another tab with Ctrl, the run shown there; here nothing opens, nor with Alt (the
    browser's own too)."""
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc")
    link = pg.locator("#run-view a.rclink").first
    rid = link.evaluate("a => a.closest('[data-rid]').dataset.rid")
    expect(link).to_have_attribute("href", f"#/runs/rp/run/{rid}")
    with pg.context.expect_page() as other:
      link.click(modifiers=["Control"])
    expect(other.value.locator("#run-detail")).to_contain_text(f"run {rid}")
    other.value.close()
    self.assertFalse(link.evaluate("""a => { let taken; addEventListener('click', ev => { taken = ev.defaultPrevented; ev.preventDefault(); }, {once: true});
      a.dispatchEvent(new MouseEvent('click', {altKey: true, bubbles: true, cancelable: true})); return taken; }"""))
    expect(pg.locator("#run-detail")).to_have_count(0)
    self.assertEqual(pg.evaluate("location.hash"), "#/runs/rp/runs")

  def test_detail_when_and_values(self):
    """A run's detail: when it ended (its times in the title), the values it gave; the cell's values in a title too."""
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc")
    rid = self.run_id()
    self.open_run(pg, rid)
    meta = pg.locator("#run-detail > .row > span.meta").first
    expect(meta).to_contain_text("ended")
    self.assertIn("finished:", meta.locator("span[title*='finished:']").get_attribute("title"))
    expect(pg.locator("#run-detail .runvals")).to_contain_text("time = 0.5")
    pg.locator('[data-rtab="runs"]').click()
    self.assertIn("time = 0.5", pg.locator(f'#run-view td.rc[data-rid="{rid}"] .why.mono').get_attribute("title"))

  def test_history(self):
    """A run's history: closed, the line of when with a caret; open (a click, or Enter on the caret), each state it went
    through with its time, the first on top, what was done with it; open for the next run too; Enter closes it."""
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc")
    rid, other = self.run_id(), self.run_id("n=2")
    self.open_run(pg, rid)
    caret = pg.locator("#run-detail [data-runhist]")
    expect(caret).to_have_attribute("aria-expanded", "false")
    expect(pg.locator("#run-detail .runtl")).to_have_count(0)
    expect(pg.locator("#run-detail .runhist")).to_have_text(re.compile("^queued .* · copied back .*"))
    caret.click()
    rows = pg.locator("#run-detail .runtl tr")
    b = self.sb.get("/api/study/rp")["runs"]
    batch = next(r["run"]["batch"] for r in b if r["run"] and r["run"]["id"] == rid)
    expect(rows.first).to_have_text(re.compile(rf"^\S.*\d:\d\d:\d\d.*asked for by you: Run #{batch}$"))
    said = [x.split("\t")[-1] for x in rows.evaluate_all("rs => rs.map(r => [...r.cells].map(c => c.textContent).join('\\t'))")]
    whats = [re.sub(r"[:(].*", "", x).strip() for x in said if not x.startswith("build ")]
    self.assertEqual(whats[:4], ["asked for by you", "waiting for its build", "submitting", "pending"], said)
    self.assertIn("completed", whats)
    self.assertRegex(said[-1], r"^copied back: \d+ files?")
    expect(caret).to_have_attribute("aria-expanded", "true")
    self.assertEqual(pg.errors, [])
    pg.locator('[data-rtab="runs"]').click()
    pg.locator(f'#run-view td.rc[data-rid="{other}"]').click()  # (open for the next one: its own)
    expect(pg.locator("#run-head")).to_contain_text("n=2")
    expect(pg.locator("#run-detail .runtl tr").first).to_contain_text("asked for by you")
    self.assertEqual(self.sb.get(f"/api/run/{other}/history")["id"], other)
    caret = pg.locator("#run-detail [data-runhist]")
    caret.focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("#run-detail .runtl")).to_have_count(0)
    expect(caret).to_have_attribute("aria-expanded", "false")
    expect(caret).to_be_focused()
    pg.keyboard.press("Enter")
    expect(pg.locator("#run-detail .runtl tr").first).to_be_visible()

  def test_steps_failed(self):
    """A completed run some of whose job steps failed: a badge says how many (its title which, by Slurm's numbers, and the
    steps, its lines' programs), in its cell and its head; it counts all the same, its values in the results."""
    x = self.sb.wait_for(lambda: (r := next(r["run"] for r in self.sb.get("/api/study/rpsteps")["runs"] if r["run"]))["steps"] and r, 60)
    self.assertEqual((x["state"], x["counts"], x["steps"]["failed"], x["steps"]["n"]), ("completed", True, 1, 3))
    self.assertEqual([(s["job_step"], s["what"], s["state"], s["failed"]) for s in self.sb.get(f"/api/run/{x['id']}/steps")["steps"]],
                     [("0", "demo", "COMPLETED", 0), ("1", "false", "FAILED", 1), ("2", "demo", "COMPLETED", 0)])
    pg = self.open("#/runs/rpsteps/runs", wait="#run-view td.rc")
    b = pg.locator(f'#run-view td.rc[data-rid="{x["id"]}"] .stepsb')
    expect(b).to_have_text("1 of 3 steps failed")
    self.assertTrue(b.get_attribute("title").startswith("1 of 3 steps failed: 1 (it completed, and counts)\n"))
    self.assertIn("step 1 (false): exit 1", b.get_attribute("title"))
    expect(pg.locator(f'#run-view td.rc[data-rid="{x["id"]}"] .rcnt')).to_contain_text("1/1")
    self.open_run(pg, x["id"])
    expect(pg.locator("#run-detail > .row .stepsb")).to_have_text("1 of 3 steps failed")
    expect(pg.locator("#run-detail .runvals")).to_contain_text("time = ")
    box = pg.locator("#run-detail .runerrs")
    expect(box).to_have_count(0)  # (behind its badge)
    pg.locator("#run-detail > .row .stepsb").click()
    expect(box).to_have_class(re.compile(r"\bwarn\b"))
    expect(box).to_have_attribute("open", "")  # (by its badge: open)
    expect(box.locator(".errstep")).to_contain_text("step 1 · false · exit 1")
    expect(box.locator(".errstep")).to_be_visible()
    box.locator("> summary").click()  # (closed: its line)
    expect(box.locator("> summary")).to_have_text(re.compile(r"^completed \(exit 0\) · 1 of 3 steps failed · \d+ error messages?$"))
    expect(box.locator(".errstep")).to_be_hidden()
    pg.locator(f'#run-view .svhead [role=tablist] [data-rtclose="{x["id"]}"]').click()
    b.click()  # (the badge of its cell: the run, its errors open)
    expect(box.locator(".errstep")).to_contain_text("step 1 · false · exit 1")
    expect(box.locator(".errstep")).to_be_visible()
    rows = (self.sb.studies / "rpsteps" / "results" / "results.csv").read_text().splitlines()
    self.assertEqual(len(rows), 2, rows)  # (its row in the results)
    self.assertEqual(pg.errors, [])

  ONE_LINE = "e => e.offsetHeight < 1.6 * parseFloat(getComputedStyle(e).lineHeight)"

  def test_header_path_one_line(self):
    """The study's directory and its results in one line (its Overview, The study opened), also in a narrow window: long,
    shortened in the middle, in full in its title and copied; a run's directory the same (its @ and =, shown, in the
    title and copied, escaped as Tab in a shell types them)."""
    self.viewport = {"width": 1024, "height": 800}
    pg = self.open("#/runs/rp", wait="#run-view details.about")
    d = self.sb.get("/api/study/rp")["dir"]
    line = pg.locator("#run-view .pathline").first
    expect(line).to_be_hidden()  # (folded)
    pg.locator("#run-view details.about > summary").click()
    path = line.locator(".mono").first
    expect(line.locator(".mono").last).to_have_text("results/")
    self.assertRegex(line.text_content(), r"[^/] *→ results/$")  # (once)
    expect(line.locator(".mono").last).to_have_attribute("title", f"the results directory: {sh_path(d)}/results")

    def shown(loc, p, n):  # (p, or shortened (of p as it is): its first part, its last ones; escaped)
      expect(loc).to_have_attribute("title", sh_path(p))
      text = loc.inner_text()
      self.assertEqual("…" in text, len(p) > n, text)
      self.assertLessEqual(len(re.sub(r"\\(.)", r"\1", text)), max(n, len("/" + p.split("/")[1] + "/…/" + p.split("/")[-1])))
      self.assertTrue(sh_path(p).endswith(text.split("…")[-1]), text)
    shown(path, d, 60)
    expect(line.locator("button")).to_have_attribute("data-copy", sh_path(d))
    self.assertTrue(line.evaluate(self.ONE_LINE))
    pg.set_viewport_size({"width": 420, "height": 800})  # (a phone's: the path cut, what is after it there)
    self.assertTrue(line.evaluate(self.ONE_LINE))
    self.assertTrue(line.evaluate("e => e.lastElementChild.getBoundingClientRect().right <= e.getBoundingClientRect().right + 1"))
    pg.set_viewport_size(self.viewport)
    pg.locator('[data-rtab="runs"]').click()
    rid = self.run_id()
    self.open_run(pg, rid)
    run_dir = next(r["run"]["run_dir"] for r in self.sb.get("/api/study/rp")["runs"] if r["run"] and r["run"]["id"] == rid)
    run = pg.locator("#run-detail .pathline")
    self.assertRegex(run_dir, r"/n=\d+/", "a point's directory: its =")
    shown(run.locator(".mono").first, run_dir, 70)
    self.assertIn("\\=", run.locator(".mono").first.inner_text())
    expect(run.locator("button")).to_have_attribute("data-copy", sh_path(run_dir))
    pg.set_viewport_size({"width": 420, "height": 800})
    self.assertTrue(run.evaluate(self.ONE_LINE))
    self.assertTrue(run.evaluate("e => e.lastElementChild.getBoundingClientRect().right <= e.getBoundingClientRect().right + 1"))

  def test_table_packed(self):
    """A value's column as narrow as its values, the machine's the rest; a completed cell: its time beside its state, then
    its values, then which of its runs it is."""
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc")
    n, all_ = pg.evaluate("""() => { const t = document.querySelector('#run-view table.runs'), n = [...t.querySelectorAll('th.vcol')].find(e => e.textContent === 'n');
      return [n.offsetWidth, t.offsetWidth]; }""")
    self.assertLess(n, 0.15 * all_)
    cell = pg.locator(f'#run-view td.rc[data-rid="{self.run_id()}"]')
    badge, time = cell.locator(".badge").bounding_box(), cell.locator(".why.inl").bounding_box()
    self.assertLess(abs(badge["y"] + badge["height"] / 2 - time["y"] - time["height"] / 2), 4, (badge, time))
    self.assertLess(cell.evaluate("e => e.offsetHeight / parseFloat(getComputedStyle(e).lineHeight)"), 3.6)

  def test_never_ran(self):
    """A run whose build failed (no job, no directory): its cell says failed and that it never ran (its title), not why; its
    detail says it never ran (no output, values, files or directory, nothing asked for), its build a link there; a link in a
    cell (a run waiting for its build) goes to the build without opening the run."""
    rid, other = self.run_id(), self.run_id("n=3")

    def plan(d):  # (the study's plan only: its newest run of n=1 as one that never ran, of n=3 one waiting for build 7)
      for r in d["runs"]:
        if r["run"] and r["run"]["id"] == rid:
          r["run"].update(state="failed", error="build 7 of demo@local%default failed: exit code 1", run_dir=None, job=None,
                          problems=["time: no file stdout"])
        if r["run"] and r["run"]["id"] == other:
          r["run"].update(state="waiting", waits=[{"id": 7, "state": "queued", "code": "demo", "variant": "default"}])
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc", setup=lambda p: patched(p, re.compile(r"/api/study/rp(\?|$)"), plan))
    page_modules(pg)
    logs = []
    pg.on("request", lambda r: f"/api/run/{rid}/log" in r.url and logs.append(r.url))
    td = pg.locator(f'#run-view td.rc[data-rid="{rid}"]')
    expect(td.locator("a[href='#/build/7'], .bad")).to_have_count(0)
    expect(td).to_have_attribute("title", re.compile("it never ran: a click, why$"))
    td.locator(".badge").first.click()
    det = pg.locator("#run-detail")
    expect(det).to_contain_text("It never ran")
    expect(det.locator("[data-logtab]")).to_have_count(0)
    self.assertNotIn(" · default", det.inner_text())
    self.assertNotIn("values not taken", det.inner_text())
    expect(det.locator(".banner.err a[href='#/build/7']")).to_have_count(1)
    self.assertEqual(logs, [])
    pg.locator(f'#run-view .svhead [role=tablist] [data-rtclose="{rid}"]').click()
    expect(det).to_have_count(0)
    pg.evaluate("document.addEventListener('click', () => { window.pickAtClick = shipyard.app.runPick; })")  # (after the page's own)
    pg.locator(f'#run-view td.rc[data-rid="{other}"] a[href="#/build/7"]').click()
    pg.wait_for_function("location.hash === '#/build/7'")
    self.assertIsNone(pg.evaluate("window.pickAtClick"))
    for _ in range(100):  # (its 404 said: it can come after the hash)
      if pg.errors:
        break
      pg.wait_for_timeout(50)
    pg.errors = [e for e in pg.errors if "404" not in e]  # (no build 7 here)

  def test_log_tabs_still_work(self):
    """A log tab (a link in the detail, not in a cell): still switches the tab."""
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc")
    self.open_run(pg, self.run_id("n=3"))
    tab = pg.locator("#run-detail [data-logtab='stderr']")
    tab.click()
    expect(tab).to_have_class(re.compile(r"\bon\b"))

  def test_output_file_first(self):
    """A completed run with nothing on stdout: opened on the output file its values came from, once (stdout picked
    after: it stays)."""
    pg = self.open("#/runs/rpout/runs", wait="#run-view td.rc")
    page_modules(pg)
    rid = self.run_id(rep=1, study="rpout")
    pg.locator(f'#run-view td.rc[data-rid="{rid}"]').click()
    tab = pg.locator("#run-detail [data-logtab='@b:local:bench.log']")
    expect(tab).to_have_class(re.compile(r"\bon\b"))
    expect(pg.locator(f"#run-detail pre[data-keep='log:{rid}:@b:local:bench.log']")).to_contain_text("time:")
    out = pg.locator("#run-detail [data-logtab='stdout']")
    out.click()
    expect(out).to_have_class(re.compile(r"\bon\b"))
    pg.evaluate("shipyard.loadRun(true)")
    pg.wait_for_timeout(500)
    expect(out).to_have_class(re.compile(r"\bon\b"))
    expect(tab).not_to_have_class(re.compile(r"\bon\b"))

  def test_job_script_tab(self):
    """Its job.sh a tab (copied back), and the one tab of it when opened from Files too; job.sh in its source line
    opens it."""
    pg = self.open("#/runs/rp/runs", wait="#run-view td.rc")
    rid = self.run_id("n=4")
    self.open_run(pg, rid)
    tab = pg.locator("#run-detail .tabs [data-logtab='@b:local:job.sh']")
    expect(tab).to_have_count(1)
    self.assertIn("copied back", tab.get_attribute("title"))
    tab.click()
    expect(tab).to_have_class(re.compile(r"\bon\b"))
    expect(pg.locator(f"#run-detail pre[data-keep='log:{rid}:@b:local:job.sh']")).to_contain_text("/bin/demo --n")
    files = pg.locator("#run-detail [data-logtab='@files']")
    self.assertRegex(files.get_attribute("title"), r"\(\d+: \d+ it wrote, \d+ shipyard's: stdout, stderr, job.sh, shipyard\.\*\)")
    files.click()
    pg.locator("#br-table tr[data-bropen='job.sh']").click()
    expect(tab).to_have_class(re.compile(r"\bon\b"))
    expect(tab).to_have_count(1)
    pg.locator("#run-detail [data-logtab='stdout']").click()
    pg.locator("#run-detail .runsrc a[data-logtab='@b:local:job.sh']").click()
    expect(tab).to_have_class(re.compile(r"\bon\b"))

  def test_route_reveals_run(self):
    """A run's route (a link, back): its detail in sight and focused, as when clicked."""
    self.viewport = {"width": 1280, "height": 800}
    rid = self.run_id("n=6", 2)
    pg = self.open(f"#/runs/rp/run/{rid}", wait=f"#run-detail pre[data-keep^='log:{rid}:']")
    pg.wait_for_function("""() => { const t = document.querySelector('#run-detail').getBoundingClientRect().top;
      return t >= document.querySelector('header').offsetHeight && t < 760; }""")
    self.assertEqual(pg.evaluate("document.activeElement.id"), "run-head")


class RunsTwoTargetsTest(PageTest):
  """The machine the buttons of Runs and Builds act on, of a study on two: their table's select, what it is at in their bar
  (the head has none). rp2: no run yet; rp3: a run submitted on one of them."""
  OTHER = "local%other"

  @classmethod
  def prepare(cls, sb):
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      jobs = 2
      run = {{ scheduler = "slurm", launch = "srun" }}
      [machines.local.envs.default]
      [machines.local.envs.other]
      """)
    sb.set_title("machines", "local", "Box")
    sb.add_study("rp2", RP.replace('"rp"', '"rp2"').replace(f'["{TARGET}"]', f'["{TARGET}", "{cls.OTHER}"]'))
    sb.add_study("rp3", RP.replace('"rp"', '"rp3"').replace(f'["{TARGET}"]', f'["{TARGET}", "{cls.OTHER}"]'))

  def test_one_scope(self):
    pg = self.open("#/runs/rp2/runs", wait="#run-view select[data-onfilter]")
    table, bar = pg.locator("#run-view select[data-onfilter]"), pg.locator("#run-view .cmdbar")
    expect(pg.locator("#run-view .svhead select")).to_have_count(0)
    expect(bar).to_contain_text("Nothing chosen: tick cells or runs")
    table.select_option(self.OTHER)
    expect(bar).to_contain_text("Box%other only: the buttons act on its runs")  # (its title)
    expect(bar.locator('[data-run="cancel"]')).to_have_attribute("title", re.compile(r"\(on Box%other\)"))
    bar.get_by_role("link", name="every machine").click()
    expect(bar).to_contain_text("Nothing chosen: tick cells or runs")
    expect(table).to_have_value("")
    expect(table).to_be_focused()
    pg.locator('#run-view [data-rtab="builds"]').click()  # (its table has one too)
    expect(table).to_have_count(1)
    table.select_option(TARGET)
    expect(bar).to_contain_text("Build builds what the runs need (on Box%default)")
    for tab in ("overview", "verify", "settings"):
      with self.subTest(tab=tab):
        pg.locator(f'#run-view [data-rtab="{tab}"]').click()
        expect(pg.locator("#run-view select[data-onfilter], #run-view .svhead select")).to_have_count(0)
    pg.locator('#run-view [data-rtab="runs"]').click()
    expect(table).to_have_value(TARGET)

  def test_nothing_moves_from_tab_to_tab(self):
    """The study's head is as high on every tab, Try… and Run… held in their place on Runs (its bar has them): the tabs and
    buttons stay under the mouse, also in a narrow window."""
    pg = self.open("#/runs/rp2/runs", wait="#run-view select[data-onfilter]")
    at = lambda: pg.evaluate("""() => ['[data-rtab="plot"]', '.svhead [data-scopy]', '.svhead [data-run="poll"]'].map((s, i) => (r =>
      [Math.round(r.top + scrollY), i ? Math.round(r.left) : 0])(document.querySelector('#run-view ' + s).getBoundingClientRect()))""")  # (the buttons: where they are; the tabs: as high)
    for width in (1500, 1150, 1000, 900):
      pg.set_viewport_size({"width": width, "height": 1100})
      pg.locator('#run-view [data-rtab="runs"]').click()
      expect(pg.locator("#run-view select[data-onfilter]")).to_have_count(1)
      first = at()
      expect(pg.locator('#run-view .svhead [data-run="try"]')).to_have_count(0)
      for tab in ("overview", "builds", "verify", "plot", "settings", "runs"):
        with self.subTest(width=width, tab=tab):
          pg.locator(f'#run-view [data-rtab="{tab}"]').click()
          expect(pg.locator(f'#run-view [data-rtab="{tab}"]')).to_have_class("on")
          expect(pg.locator('#run-view .svhead [data-run="try"]')).to_have_count(0 if tab == "runs" else 1)
          self.assertEqual(at(), first)

  def test_why_it_failed_by_title(self):
    """A run whose build failed: why, with the machine by its title as around it, in its view and the machine's badge (its cell:
    failed only)."""
    self.sb.post("/api/study/rp3/submit", {"mode": "try", "on": [TARGET], "points": ["n=1"]})

    def plan(d):
      for r in d["runs"]:
        if r["run"]:
          r["run"].update(state="failed", error=f"build 7 of demo@{TARGET}:default failed: exit code 1", run_dir=None, job=None)
      d["machines"][TARGET].update(state="failed", text=f"n=1: build 7 of demo@{TARGET}:default failed: exit code 1 (Try #1)")
    pg = self.open("#/runs/rp3/runs", wait="#run-view td.rc", setup=lambda p: patched(p, re.compile(r"/api/study/rp3(\?|$)"), plan))
    expect(pg.locator("#run-view td.rc .badge.s-failed")).not_to_have_count(0)
    expect(pg.locator("#run-view td.rc .bad")).to_have_count(0)
    pg.locator("#run-view td.rc .badge.s-failed").first.click()
    expect(pg.locator("#run-detail .banner.err")).to_have_text("build 7 of demo@Box%default:default failed: exit code 1")
    pg.locator('[data-rtab="overview"]').click()  # (how it went on each machine: its Overview)
    expect(pg.locator("#ov table.bym .badge").first).to_have_attribute("title", "n=1: build 7 of demo@Box%default:default failed: exit code 1 (Try #1)")

  def test_scope_of_a_batch_on_one_machine(self):
    """A Try of one machine shown (by a link of before: Runs, that Try): its table has no select (its runs are of one); all
    runs again: the table's, every machine."""
    self.sb.post("/api/study/rp3/submit", {"mode": "try", "on": [TARGET], "points": ["n=1"]})
    b = self.sb.get("/api/study/rp3")["batches"][0]["id"]
    pg = self.open(f"#/runs/rp3?batch={b}", wait="#run-view td.rc")
    expect(pg.locator('[data-rtab="runs"]')).to_have_class("on")
    expect(pg.locator("#run-batch")).to_have_value(str(b))
    expect(pg.locator("#run-view select[data-onfilter], #run-view .svhead select")).to_have_count(0)
    pg.select_option("#run-batch", "")
    expect(pg.locator("#run-view select[data-onfilter]")).to_have_value("")
    expect(pg.locator("#run-view .cmdbar")).to_contain_text("Nothing chosen: tick cells or runs")

  def test_scope_of_a_batch_without_the_machine(self):
    """One machine chosen, then a Try shown that has no run there: still that one, in the select and beside the buttons;
    the table says there is none, and shows every machine's again."""
    self.sb.post("/api/study/rp3/submit", {"mode": "try", "on": [TARGET], "points": ["n=1"]})
    b = self.sb.get("/api/study/rp3")["batches"][0]["id"]
    pg = self.open("#/runs/rp3/runs", wait="#run-view select[data-onfilter]")
    table, chip = pg.locator("#run-view select[data-onfilter]"), pg.locator("#run-view .cmdbar")
    table.select_option(self.OTHER)
    pg.select_option("#run-batch", str(b))
    expect(table).to_have_value(self.OTHER)
    expect(table.locator("option:checked")).to_have_text("Box%other (0)")
    expect(chip).to_contain_text("Box%other only")
    none = pg.locator("#run-view table.runs td", has_text="No runs of Try")
    expect(none).to_contain_text(f"No runs of Try #{b} on Box%other")
    none.locator('[data-run="clearon"]').click()
    expect(chip).to_contain_text("Nothing chosen: tick cells or runs")
    expect(pg.locator("#run-view td.rc")).to_have_count(1)
    self.assertIn(f"batch={b}", pg.url)

  def test_node_hours_to_run(self):
    """Nothing ran: the estimate alone, marked so (24 runs of 5 min.), in its Overview and in a cell (its point's 2 runs)."""
    pg = self.open("#/runs/rp2", wait="#run-view details.about")
    head = pg.locator("#ov")
    expect(head).to_contain_text(re.compile(r"Node-hours\s*to run ~2\.00 on Box", re.I))
    expect(head).not_to_contain_text("used")
    pg.locator('[data-rtab="runs"]').click()
    expect(pg.locator("#run-view table.runs td .meta", has_text="nh").first).to_have_text("~0.17 nh")


class RunsFirstRunTest(PageTest):
  """Runs with no study: a machine and a code are there (nothing built: Run… builds what it needs), the usual text and
  + New's form; no code: what comes first, with links, and + New says that too (no form that cannot work)."""
  study = False

  def test_a_machine_and_code_no_study(self):
    pg = self.open("#/runs", wait="#v-run:not([hidden])")
    expect(pg.locator("#run-items")).to_contain_text("No studies yet: + New")
    expect(pg.locator("#run-view")).to_contain_text("Choose a study")
    expect(pg.locator("#run-view .firstrun")).to_have_count(0)
    pg.locator("#run-list [data-rnew]").click()
    expect(pg.locator("#study-form")).to_have_count(1)

  def test_b_no_code(self):
    sb, demo = self.sb, self.sb.cfg_dir / "codes/demo.toml"
    text = demo.read_text()
    self.addCleanup(demo.write_text, text)
    demo.unlink()
    pg = self.open("#/runs", wait="#v-run:not([hidden])")
    view = pg.locator("#run-view")
    expect(view.locator(".firstrun")).to_contain_text("A study runs a code")
    expect(view.locator("a[href='#/config/codes/_new']")).to_be_visible()
    expect(view.locator("a[href='#/config/machines/_new']")).to_have_count(0)  # (the machine is there)
    expect(view.locator("li.done")).to_contain_text("✓ a machine")
    expect(pg.locator("#run-items")).to_have_text("No studies yet.")
    rnew = pg.locator("#run-list [data-rnew]")
    expect(rnew).to_have_attribute("title", re.compile("add a machine and a code first"))
    sent = []
    pg.on("request", lambda r: "/api/studies/preview" in r.url and sent.append(r.url))
    rnew.click()
    expect(view.locator("h3")).to_contain_text("New study")
    expect(view.locator(".firstrun a[href='#/config/codes/_new']")).to_be_visible()
    expect(view.locator("a[href='#/config/machines/_new']")).to_have_count(0)
    expect(view.locator("[data-rnew-cancel]")).to_be_visible()
    expect(pg.locator("#study-form")).to_have_count(0)
    expect(pg.locator("#rglob")).to_have_count(0)
    pg.wait_for_timeout(300)  # (a preview would be asked for 50 ms after the form)
    self.assertEqual(sent, [])
    # its ✕: back to the steps
    view.locator("[data-rnew-cancel]").click()
    expect(view.locator("h3")).to_have_count(0)
    expect(view.locator(".firstrun")).to_be_visible()


if __name__ == "__main__":
  unittest.main()
