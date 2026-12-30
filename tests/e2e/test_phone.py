"""The page on a phone (css/phone.css, lib/phone.js, lib/strips.js, lib/cards.js): a browser with touch, in portrait and in landscape."""

import re
import unittest

from tests.e2e import test_points_page as points
from tests.e2e.base import PageTest, expect, page_modules

PORTRAIT, SMALL, LANDSCAPE = (390, 844), (360, 740), (844, 390)
# (letters about as wide as a phone's: what fits in a line is looked at. The font of a system may be much wider, e.g. DejaVu Sans, a plain Ubuntu's; Arial, or one of its widths, is there on all)
FONT = "const s = new CSSStyleSheet(); s.replaceSync('body { font-family: Arial, sans-serif; }'); document.adoptedStyleSheets = [s];"
# (whether all of an element is in the window, below the page's header and above what is at the bottom)
IN_SIGHT = """e => { const r = e.getBoundingClientRect(), h = document.querySelector('header').getBoundingClientRect().bottom;
  return r.width > 0 && r.left >= -1 && r.right <= innerWidth + 1 && (r.top >= h - 1 || !!e.closest('header')) && r.bottom <= innerHeight + 1; }"""
# (what stays where it is as the page scrolls, down by a screen: the rows of the window it takes)
PINNED = """() => { const rows = new Set(); for (const e of document.querySelectorAll('body *')) { const s = getComputedStyle(e);
  if (!['sticky', 'fixed'].includes(s.position) || e.closest('.wrap, .mband, .ced')) continue; const r = e.getBoundingClientRect();
  if (r.width && r.height && (s.position === 'fixed' || Math.abs(r.top - parseFloat(s.top)) < 2)) for (let y = Math.max(0, Math.floor(r.top)); y < Math.min(innerHeight, r.bottom); y++) rows.add(y); }
  return rows.size; }"""

# (a study never run, its data points more than a page of them, each with a
# problem: a computed value of a name there is not; some never run)
ODD = """\
name = "odd"
code = "demo"
targets = ["local%default"]
repeats = 1
[axes]
n = [""" + ", ".join(map(str, range(1, 31))) + """]
[computed]
m = "n * nobody"
[[step]]
name = "a"
time = "00:05:00"
script = "{launcher} {prefix}/bin/demo --n {n}"
[[never]]
machine = "local"
when = "n > 20"
why = "more processors requested than permitted"
"""


class PhoneBase(PageTest):
  def phone(self, hash_="", size=PORTRAIT, wait="#nav-builds", setup=None):
    """self.open on a phone of this size (touch)."""
    ctx = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, is_mobile=True, has_touch=True, reduced_motion="reduce")
    self.addCleanup(ctx.close)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(f"pageerror: {e}"))
    pg.set_default_timeout(15000)
    pg.add_init_script(FONT)
    self.pages.append(pg)
    if setup:
      setup(pg)
    pg.goto(self.url + "/" + (hash_ or "#/builds"))
    pg.wait_for_selector("html[data-ready]", state="attached")
    if wait:
      pg.wait_for_selector(wait)
    return pg

  def assertInSight(self, loc, msg=None):
    expect(loc).to_be_visible()
    loc.page.wait_for_timeout(150)
    self.assertTrue(loc.evaluate(IN_SIGHT), msg or f"{loc}: not in sight")

  def in_strip(self, loc):
    """Whether a tab or a link of the menu is wholly in its strip's sight."""
    return loc.evaluate("e => { const r = e.getBoundingClientRect(), s = e.parentElement.getBoundingClientRect(); return r.left >= s.left - 1 && r.right <= s.right + 1; }")

  def scroll(self, pg, y):
    pg.evaluate(f"scrollTo(0, {y})")
    pg.wait_for_timeout(100)

  def var(self, pg, name):
    return pg.evaluate(f"getComputedStyle(document.documentElement).getPropertyValue('{name}')")


class PhoneFrameTest(PhoneBase):
  """The header, the menu, the heads that scroll away, the tabs in a line, Save at the bottom."""

  @classmethod
  def prepare(cls, sb):
    for i in range(6):
      sb.write(f"machines/m{i}.toml", f"""\
        [machines.m{i}]
        title = "machine number {i}"
        host = "m{i}.invalid"
        root = "/tmp/m{i}"
        """)
    sb.add_study("other")

  def test_only_the_header_stays(self):
    """Scrolled down, only the header is left (and Save's bar): two lines in portrait, one in landscape; the study's head,
    Settings' and the editor's scroll away, and count for nothing in what is scrolled to."""
    for size, most in ((PORTRAIT, 110), (SMALL, 110), (LANDSCAPE, 50)):
      for hash_, wait, bar in (("#/runs/demo/points", "table.pgrid", 0), ("#/runs/demo/settings/steps", "#study-form", 50), ("#/config/codes/demo/build", "#cfg-editor .ehead [data-cfg=save]", 50)):
        with self.subTest(size=size, hash=hash_):
          pg = self.phone(hash_, size, wait)
          self.scroll(pg, 300)
          self.assertLessEqual(pg.evaluate(PINNED), most + bar)
          self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])
          self.assertIn(self.var(pg, "--svh"), ("", "0px"))
          self.assertEqual(pg.evaluate("[...document.querySelectorAll('main:not([hidden]) *')].filter(e => (e.style.getPropertyValue('--ehead') || '0px') !== '0px').length"), 0)
          expect(pg.locator("#cfg")).to_be_hidden()

  def test_heads_stay_in_a_wide_window(self):
    """The same page drawn wider than a phone: the heads stay, and count; narrow again: not."""
    pg = self.open("#/runs/demo/settings/steps", wait="#study-form")
    for w, stays in ((1200, True), (600, False), (1200, True)):
      pg.set_viewport_size({"width": w, "height": 800})
      pg.wait_for_function("s => document.documentElement.style.getPropertyValue('--svh') === (s ? document.querySelector('.svhead').offsetHeight : 0) + 'px'", arg=stays)  # (its height as it is then: a phone's line of the studies goes a moment later)
      pg.wait_for_function("s => (document.querySelector('#run-view').style.getPropertyValue('--ehead') !== '0px') === s", arg=stays)

  def test_menu_and_machines(self):
    """The four views in the menu without scrolling, nothing under way; many machines scroll beside the theme; with many
    counts the view shown is brought into sight, also as they come in."""
    pg = self.phone("#/config")
    for v in ("activity", "builds", "run", "config"):
      self.assertInSight(pg.locator(f"#nav-{v}"))
    self.assertInSight(pg.locator("#theme"))
    expect(pg.locator("#conns .conn")).to_have_count(6)
    self.assertGreater(pg.evaluate("(c => c.scrollWidth - c.clientWidth)(document.querySelector('#conns'))"), 100)
    pg.locator("#conns .conn").last.tap()
    pop = pg.locator("#pop .pop")
    expect(pop).to_contain_text("machine number 5")
    self.assertInSight(pop)
    self.assertGreater(pop.bounding_box()["width"], 360)
    pg = self.phone("#/config", SMALL)
    page_modules(pg)
    pg.evaluate("for (const i of ['builds', 'run']) document.querySelector('#nact-' + i).innerHTML = '<span class=\"run\">▶ 128</span><span class=\"queued\">◷ 1302</span>'")
    pg.wait_for_timeout(100)
    self.assertInSight(pg.locator("#nav-config"))
    pg.evaluate("shipyard.go({view: 'activity'})")
    expect(pg.locator("#nav-activity")).to_have_attribute("aria-current", "page")
    self.assertInSight(pg.locator("#nav-activity"))

  def test_landscape_one_line(self):
    pg = self.phone("#/runs", LANDSCAPE)
    tops = pg.evaluate("['.brand', '#nav-run', '#conns', '#theme'].map(s => (r => r.top + r.height / 2)(document.querySelector(s).getBoundingClientRect()))")
    self.assertLess(max(tops) - min(tops), 6)
    for v in ("activity", "builds", "run", "config"):
      self.assertInSight(pg.locator(f"#nav-{v}"))

  def test_study_tabs_in_one_line(self):
    """The tabs scroll sideways; the one shown is in sight as the page opens and as another is chosen; drawn anew, the line
    stays where it was scrolled to."""
    pg = self.phone("#/runs/demo/settings", wait="#study-form")
    page_modules(pg)
    bar = pg.locator(".svhead .tabs")
    on = bar.locator('[aria-selected="true"]')
    self.assertLess(bar.bounding_box()["height"], 60)
    expect(on).to_have_text("Settings")
    self.assertTrue(self.in_strip(on))
    left = lambda: bar.evaluate("e => e.scrollLeft")
    self.assertGreater(left(), 50)
    for tab, label in (("results", "Results"), ("overview", "Overview"), ("plot", "Plot")):
      pg.locator(f'[data-rtab="{tab}"]').tap()
      expect(on).to_have_text(label)
      self.assertTrue(self.in_strip(on), label)
    pg.locator('[data-rtab="settings"]').tap()
    expect(on).to_have_text("Settings")
    bar.locator('[data-rtab="verify"]').evaluate("e => { e.textContent = 'Verify, a longer label'; }")
    pg.wait_for_timeout(100)
    self.assertTrue(self.in_strip(on))  # (the last one: pushed on by another's label)
    pg.locator('[data-rtab="plot"]').tap()
    bar.evaluate("e => { e.scrollLeft = 17; }")
    pg.wait_for_timeout(200)
    bar.evaluate("e => { e.old = true; }")
    pg.evaluate("shipyard.renderRunInnerKeep()")
    self.assertIsNone(bar.evaluate("e => e.old || null"))  # (another strip now)
    self.assertEqual(left(), 17)
    pg.evaluate("shipyard.go({view: 'runs', study: 'demo', tab: 'settings'})")
    expect(on).to_have_text("Settings")
    self.assertTrue(self.in_strip(on))

  def test_steps_in_one_line(self):
    for hash_, strip, attr, steps in (("#/runs/demo/settings/where", "#study-form .stabs", "data-sftab", ("summary", "build", "where")),
                                      ("#/config/codes/demo", "#cfg-editor .csteps", "data-cstep", ("summary", "tunnel", "code"))):
      with self.subTest(hash=hash_):
        pg = self.phone(hash_, wait=strip)
        self.assertLess(pg.locator(strip).bounding_box()["height"], 60)
        for s in steps:
          t = pg.locator(f'{strip} [{attr}="{s}"]')
          t.tap()
          expect(t).to_have_attribute("aria-selected", "true")
          self.assertTrue(self.in_strip(t), s)


class PhoneSaveTest(PhoneBase):
  """Save in a bar at the bottom of the screen: Settings, Configuration, their TOML."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("refused")

  def assertEndClear(self, pg, bar):
    """The page's end is above the bar, not under it."""
    self.scroll(pg, 1e6)
    last, top = bar.evaluate("e => [Math.max(...[...document.querySelectorAll('main:not([hidden]) > *')].map(x => x.getBoundingClientRect().bottom)), e.getBoundingClientRect().top]")
    self.assertLessEqual(last, top)

  def test_settings(self):
    for size in (PORTRAIT, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone("#/runs/demo/settings/where", size, "#study-form")
        save, revert = pg.locator("#study-form > .shead [data-ssave]"), pg.locator("#study-form [data-srevert]")
        self.assertInSight(save)
        title = pg.locator('#study-form [data-s="title"]')
        title.fill(f"Named on a phone {size[0]}")
        for y in (0, 200, 1e6):
          self.scroll(pg, y)
          self.assertInSight(save)
          self.assertInSight(revert)
          self.assertInSight(pg.locator("[data-sfdirty]"))
        self.assertEndClear(pg, save)
        save.tap()
        toast = pg.locator("#toasts .toast")
        expect(toast).to_contain_text("Saved")
        self.assertLess(toast.bounding_box()["y"] + toast.bounding_box()["height"], save.bounding_box()["y"])
        expect(revert).to_have_count(0)
        self.assertIn(f"Named on a phone {size[0]}", (self.sb.studies / "demo" / "study.toml").read_text())

  def test_settings_toml_refused(self):
    """What Save says against it is in sight, the TOML as typed."""
    pg = self.phone("#/runs/refused/settings", wait="#study-form")
    pg.locator('[data-stoml="toml"]').tap()
    raw, save = pg.locator("#study-raw"), pg.locator("#study-toml [data-stomlsave]")
    expect(save).to_be_disabled()
    raw.fill(raw.input_value() + "\nnosuch = [\n")
    self.scroll(pg, 1e6)
    self.assertInSight(save)
    save.tap()
    said = pg.locator("#study-toml > .banner.err")
    self.assertInSight(said)
    self.assertInSight(save)
    self.assertEndClear(pg, save)

  def test_configuration(self):
    """A code's form and TOML: what Save says is above it, stays there as the page scrolls, and nothing ends under it."""
    for tab, size in (("", PORTRAIT), ("/toml", PORTRAIT), ("/toml", LANDSCAPE)):
      with self.subTest(tab=tab, size=size):
        pg = self.phone("#/config/codes/demo" + tab, size, "#cfg-editor .ehead [data-cfg=save]")
        save, out = pg.locator("#cfg-editor .ehead [data-cfg=save]"), pg.locator("#cfg-out")
        if tab:
          pg.locator("#cfg-raw").fill("[codes.demo]\npath = [\n")
        else:
          pg.locator('#cfg-editor [data-f="path"]').first.fill("")
        self.assertInSight(pg.locator("#cfg-unsaved"))
        save.tap()
        expect(out).not_to_be_empty()
        for y in (0, 1e6):
          self.scroll(pg, y)
          self.assertInSight(out)
          self.assertInSight(save)
          self.assertLessEqual(out.bounding_box()["y"] + out.bounding_box()["height"], save.bounding_box()["y"])
        self.assertEndClear(pg, out)
        expect(pg.locator("#toasts .toast")).to_have_count(0)  # (said once)

  def test_no_bar_where_nothing_is_saved(self):
    """Another view, the editor still in the page behind it: no bar, no room for one."""
    pg = self.phone("#/config/codes/demo", wait="#cfg-editor .ehead [data-cfg=save]")
    self.assertNotIn(self.var(pg, "--foot"), ("", "0px"))
    pg.locator("#nav-activity").tap()
    expect(pg.locator("#v-activity")).to_be_visible()
    self.assertEqual(self.var(pg, "--foot"), "")
    expect(pg.locator("#cfg-editor .ehead [data-cfg=save]")).to_be_hidden()

  def test_field_tabbed_to_above_the_bar(self):
    """A field gone to by keyboard stops above the bar."""
    pg = self.phone("#/config/codes/demo", size=SMALL, wait="#cfg-editor .ehead [data-cfg=save]")
    top = pg.locator("#cfg-editor .ehead [data-cfg=save]").bounding_box()["y"]
    pg.locator('#cfg-editor [data-f="path"]').first.focus()
    for _ in range(12):
      pg.keyboard.press("Tab")
      r = pg.evaluate("(e => e.matches('input, select, button') && !e.closest('.ehead, header') ? [e.outerHTML.slice(0, 80), e.getBoundingClientRect().bottom] : null)(document.activeElement)")
      if r:
        self.assertLessEqual(r[1], top, r[0])


class PhoneDialogTest(PhoneBase):
  """Dialogs, Commands and an attempt's view as wide as the screen; the fields of a size that iOS does not zoom at."""

  @classmethod
  def prepare(cls, sb):
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      jobs = 2
      run = {{ scheduler = "slurm", launch = "srun" }}
      [machines.local.envs.default]
      """)
    sb.add_study("many", """\
      name = "many"
      code = "demo"
      targets = ["local%default"]
      repeats = 3
      warmup = 1
      [axes]
      n = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
      [[step]]
      name = "strong_scaling_of_the_whole_solver_on_every_node_and_every_gpu"
      time = "00:05:00"
      script = "{launcher} {prefix}/bin/demo --n {n}"
      """)
    with sb.patched_env():
      y = sb.yard()
      try:
        cls.att = sb.add_attempt(y, "many", "step=strong_scaling_of_the_whole_solver_on_every_node_and_every_gpu_n=1", 1, "failed", exit_code="3:0")
        d = y.attempt_local(y.study("many"), y.one("SELECT * FROM attempts WHERE id=?", (cls.att,)))
        d.mkdir(parents=True, exist_ok=True)
        (d / "stdout").write_text("hello out " * 60 + "\n")
      finally:
        y.db.close()

  def dialog(self, pg, button):
    button.tap()
    d = pg.locator("dialog[open]")
    expect(d).to_be_visible()
    return d

  def assertSheet(self, pg, d):
    """As wide as the screen, within its height, nothing past its sides."""
    b, size = d.bounding_box(), pg.viewport_size
    self.assertEqual((b["x"], b["width"]), (0, size["width"]))
    self.assertGreaterEqual(b["y"], 0)
    self.assertLessEqual(b["y"] + b["height"], size["height"] + 1)
    self.assertLessEqual(d.evaluate("e => e.scrollWidth - e.clientWidth"), 0)

  def assertTapped(self, loc):
    """In the window, and what a finger there would hit."""
    self.assertTrue(loc.evaluate("e => { const r = e.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight + 1 && e.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }"), str(loc))

  def test_run_its_buttons_in_sight(self):
    """Run…, longer than the screen: it scrolls, the page behind does not; its buttons in sight all along."""
    for size in (PORTRAIT, SMALL, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone("#/runs/many/points", size, "table.pgrid")
        d = self.dialog(pg, pg.locator(".svhead button.primary"))
        go, cancel = d.locator("form > .row:last-child button.primary"), d.locator('form > .row:last-child button[value="no"]')
        expect(go).to_be_enabled()
        self.assertSheet(pg, d)
        d.evaluate("e => { const p = document.createElement('p'); p.style.height = '1500px'; e.querySelector('form').prepend(p); }")  # (a longer one)
        for y in (0, 400, 1e6):
          d.evaluate("(e, y) => { e.scrollTop = y; }", y)
          pg.wait_for_timeout(100)
          self.assertTapped(go)
          self.assertTapped(cancel)
        self.assertSheet(pg, d)
        cancel.tap()
        expect(d).to_have_count(0)

  def test_copy_typed_and_made(self):
    pg = self.phone("#/runs/demo/settings", wait="#study-form")
    d = self.dialog(pg, pg.locator("#run-view .svhead [data-scopy]"))
    expect(d.locator("[data-ctitle]")).to_be_enabled()
    self.assertSheet(pg, d)
    d.locator("[data-ctitle]").fill("Made on a phone")
    go = d.locator("[data-cgo]").first
    self.assertTapped(go)
    go.tap()
    expect(d).to_have_count(0)
    self.assertTrue(any("Made on a phone" in p.read_text() for p in self.sb.studies.glob("*/study.toml")))

  def test_commands_over_the_page(self):
    for size in (PORTRAIT, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone("#/config/codes/demo", size, "#cfg-editor [data-cmd-open]")
        pg.locator("#cfg-editor [data-cmd-open]").tap()
        panel, close = pg.locator("#cmdpanel"), pg.locator("[data-cmd-close]")
        expect(panel).to_be_visible()
        pg.wait_for_timeout(400)
        b = panel.bounding_box()
        self.assertEqual((b["x"], b["width"]), (0, size[0]))
        self.assertTrue(close.evaluate("e => { const r = e.getBoundingClientRect(); return r.right <= innerWidth && e.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }"))
        self.assertTrue(pg.evaluate("!!document.elementFromPoint(innerWidth / 2, innerHeight - 10).closest('#cmdpanel')"))  # (over the bar with Save)
        close.tap()
        expect(panel).to_have_count(0)
        self.assertInSight(pg.locator("#cfg-editor .ehead [data-cfg=save]"))

  def test_attempt_whole_width(self):
    pg = self.phone(f"#/runs/many/point/local%25default/step=strong_scaling_of_the_whole_solver_on_every_node_and_every_gpu_n=1?att={self.att}", wait=".attview #att-head")
    v = pg.locator(".attview")
    expect(v.locator("pre").first).to_contain_text("hello out")
    self.assertGreater(v.bounding_box()["width"], 390 - 45)
    past = v.evaluate("v => [...v.querySelectorAll('*')].filter(e => !e.closest('pre *, .tabs') && e.getBoundingClientRect().right > innerWidth).map(e => e.outerHTML.slice(0, 80))")
    self.assertEqual(past, [])  # (a log scrolls in its own box)

  def test_fields_do_not_zoom(self):
    """iOS zooms the page in at a field under 16 px: none is, in no form, list or dialog."""
    small = """() => [...document.querySelectorAll('input, select, textarea')].filter(e => !['checkbox', 'radio'].includes(e.type) && e.getClientRects().length)
      .map(e => [e.outerHTML.slice(0, 90), parseFloat(getComputedStyle(e).fontSize)])"""
    seen = 0
    for hash_, wait in (("#/builds", "#v-builds input"), ("#/runs", "#nav-run"), ("#/runs/demo/settings/where", "#study-form"), ("#/runs/demo/settings/varies", "#study-form"),
                        ("#/runs/demo/settings/toml", "#nav-run"), ("#/runs/many/points", "table.pgrid"), ("#/config/codes/demo/build", "#cfg-editor .ehead"), ("#/config/codes/demo/toml", "#cfg-raw")):
      with self.subTest(hash=hash_):
        pg = self.phone(hash_, wait="#mfbtn" if hash_ == "#/builds" else wait)
        if hash_ == "#/builds":  # (its field: behind Filter)
          pg.locator("#mfbtn").tap()
          pg.wait_for_selector(wait)
        fields = pg.evaluate(small)
        seen += len(fields)
        self.assertEqual([f for f in fields if f[1] < 16], [])
    self.assertGreater(seen, 20)

  def test_code_editor_layers(self):
    """The coloured copy and the field over it: the same text at the same places, also as a line wraps or is typed."""
    pg = self.phone("#/config/codes/demo/toml", wait="#cfg-raw.ced-ta")
    ta, props = pg.locator("#cfg-raw"), ["fontSize", "fontFamily", "lineHeight", "letterSpacing", "whiteSpace", "overflowWrap", "wordBreak", "tabSize", "paddingLeft", "paddingRight", "paddingTop"]
    ta.fill(ta.input_value() + "# " + "a long remark " * 20 + "\n" + "x" * 200 + "\n# end")
    pg.wait_for_timeout(200)
    of = "(e, ps) => [...ps.map(p => getComputedStyle(e)[p]), e.scrollHeight, e.clientWidth, Math.round(e.getBoundingClientRect().left)]"
    self.assertEqual(ta.evaluate(of, props), pg.locator(".ced:has(#cfg-raw) .ced-hl").evaluate(of, props))


class PhoneTablesTest(PhoneBase):
  """Tables as cards, each value with its column's name, what is opened, sorted and ticked in them still there; the others
  scrolling sideways in their own box: the page never wider than the screen."""

  @classmethod
  def prepare(cls, sb):
    points.PointsResultsTest.prepare.__func__(cls, sb)
    with sb.patched_env():
      y = sb.yard()
      try:
        b = y.x("INSERT INTO batches (study, kind, created, note) VALUES (?, 'collect', 3, 'on a phone')", (points.NAME,))[0]
        d = sb.root / "jobdir"
        d.mkdir(exist_ok=True)
        (d / "stdout").write_text("job says hi\n")
        nodes = "nid[" + ",".join(f"{2400 + 2 * i:06d}" for i in range(40)) + "]"
        shape = '["--account=c37", "--uenv=prgenv-gnu/25.07-6.3.3:v12", "--ntasks-per-node=4", "--a-very-long-option-of-this-machine=with/a/value/as/long/as/a/path"]'
        cls.jobs = [y.x("INSERT INTO jobs (study, target, batch, kind, state, job, dir, shape, nnodes, nodelist, error) VALUES (?, 'local%e2', ?, 'warm', ?, ?, ?, ?, 40, ?, ?)",
                        (points.NAME, b, st, job, str(d), shape, nodes, "exit 15 (in /scratch/" + "a_long_directory/" * 9 + ")"))[0] for job, st in (("702", "running"), ("701", "failed"), ("703", "failed"))]
        for i, j in enumerate(cls.jobs):
          sb.add_attempt(y, points.NAME, "step=a_n=3", i + 1, "failed" if i else "running", target="local%e2", batch=b, job=j)
      finally:
        y.db.close()

  def assertFits(self, pg):
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), pg.viewport_size["width"])

  def assertCards(self, pg, table):
    """Each value of its rows with its column's name, as its header says it, seen before it; a table to a screen reader."""
    out = pg.locator(table).first.evaluate("""t => { const heads = [...t.rows[0].cells].map(h => h.dataset.l ?? (h.querySelector('select') ? h.querySelector('select').getAttribute('aria-label') : h.textContent.trim()));
      const cells = [...t.rows].slice(1).filter(r => r.cells.length === heads.length).flatMap(r => [...r.cells].map((c, i) => [heads[i], c]));
      return {n: cells.length, bad: cells.filter(([h, c]) => (c.dataset.l || '') !== h || c.getClientRects().length && h && !getComputedStyle(c, '::before').content.includes(h)).map(([h, c]) => h + ': ' + c.outerHTML.slice(0, 90)),
        roles: [t, ...t.rows, ...cells.map(([, c]) => c)].filter(e => !['table', 'row', 'cell'].includes(e.getAttribute('role'))).length,
        past: [...t.querySelectorAll('td, td *')].filter(e => !e.closest('pre, .tabs') && e.getBoundingClientRect().right > innerWidth).map(e => e.outerHTML.slice(0, 90))}; }""")
    self.assertGreater(out["n"], 0)
    self.assertEqual((out["bad"], out["roles"], out["past"]), ([], 0, []))

  def test_jobs(self):
    """Jobs: a card each; opened in it: its attempts, history and files, also once sorted by a column's head."""
    for size in (PORTRAIT, SMALL, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone(f"#/runs/{points.NAME}/jobs", size, "table.jobs")
        self.assertFits(pg)
        self.assertCards(pg, "table.jobs")
        one = pg.locator(f"tr[data-job='{self.jobs[0]}']")
        expect(pg.get_by_role("row").filter(has=pg.get_by_role("cell", name="702"))).to_have_count(1)
        one.locator("td").nth(1).tap()
        at = pg.locator("tr.jpanel")
        for tab, there in (("History", "made"), ("stdout", "job says hi"), ("Attempts", "step=a_n=3")):
          at.get_by_role("tab", name=tab).tap()
          expect(at).to_contain_text(there)
          self.assertFits(pg)
        ids = "() => [...document.querySelector('table.jobs').rows].slice(1).map(r => r.dataset.job || r.className)"
        opened = [str(self.jobs[0]), "jpanel"]
        self.assertEqual(pg.evaluate(ids), [*opened, str(self.jobs[1]), str(self.jobs[2])])
        head = pg.locator("table.jobs th.sortable", has_text=re.compile("^job$")).first
        head.tap()
        expect(head).to_have_attribute("aria-sort", "ascending")
        self.assertEqual(pg.evaluate(ids), [str(self.jobs[1]), *opened, str(self.jobs[2])])
        self.assertFits(pg)
        self.assertCards(pg, "table.jobs")
        at.locator("[data-jatt]").tap()
        expect(pg.locator("#pt-head")).to_have_text("Data point step=a_n=3")

  def test_repeats(self):
    for size in (PORTRAIT, SMALL, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone(f"#/runs/{points.NAME}/point/local%25e2/step=a_n=3", size, "table.ptreps")
        self.assertFits(pg)
        self.assertCards(pg, "table.ptreps")
        pg.locator("table.ptreps [data-ptatt]").first.tap()
        expect(pg.locator(".attview #att-head")).to_be_visible()

  def test_builds_ticked(self):
    """A study's Builds: one ticked, all of them, the choice of a machine, in cards."""
    for size in (PORTRAIT, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone(f"#/runs/{points.NAME}/builds", size, "table.blist")
        self.assertFits(pg)
        self.assertCards(pg, "table.blist")
        ticks, all_ = pg.locator("table.blist [data-bsel]"), pg.locator("table.blist [data-bsel-all]")
        n = ticks.count()
        self.assertGreater(n, 1)
        ticks.nth(1).tap()
        expect(pg.locator("table.blist [data-bsel]:checked")).to_have_count(1)
        all_.tap()
        expect(pg.locator("table.blist [data-bsel]:checked")).to_have_count(n)
        pg.locator("table.blist select[data-onfilter]").select_option("local%e2")
        expect(ticks).to_have_count(1)

  def test_others_scroll_in_their_box(self):
    """Results: wider than the screen, in a box that scrolls."""
    for size in (PORTRAIT, SMALL):
      with self.subTest(size=size):
        pg = self.phone(f"#/runs/{points.RES}/results", size, "#run-view .wrap table.runs")
        self.assertFits(pg)
        self.assertGreater(pg.locator("#run-view .wrap").evaluate("e => e.scrollWidth - e.clientWidth"), 0)

  def test_the_plan_of_run(self):
    pg = self.phone(f"#/runs/{points.NAME}/points", SMALL, "table.pgrid")
    pg.locator(".svhead button.primary").tap()
    expect(pg.locator("dialog table.pjobs")).to_be_visible()
    self.assertCards(pg, "dialog table.pjobs")
    self.assertLessEqual(pg.locator("dialog").evaluate("e => e.scrollWidth - e.clientWidth"), 0)

  def test_turned(self):
    """A wide window's table is as it was, nothing added; drawn narrow: cards; wide again: a table."""
    pg = self.open(f"#/runs/{points.NAME}/jobs", wait="table.jobs")
    marks = pg.locator("table.jobs, table.jobs *").locator("xpath=self::*[@role and not(@role='progressbar')] | self::td[@data-l]")
    pg.set_viewport_size({"width": 1200, "height": 900})
    expect(marks).to_have_count(0)
    pg.set_viewport_size({"width": 400, "height": 900})
    expect(pg.locator("table.jobs td[data-l='state']").first).to_be_visible()
    self.assertCards(pg, "table.jobs")
    pg.set_viewport_size({"width": 1200, "height": 900})
    pg.wait_for_function("getComputedStyle(document.querySelector('table.jobs tr')).display === 'table-row'")

  def test_no_screen_wider(self):
    """No screen wider than the phone."""
    N, R = f"#/runs/{points.NAME}/", f"#/runs/{points.RES}/"
    for hash_, wait in ((N + "overview", "#ov"), (N + "points", "table.pgrid"), (N + "verify", "#run-view table"), (R + "process", "#pp-live [data-ppin]"), (R + "plot", "#pl"), (N + "settings/build", "#sf-builds"),
                        (N + "settings/preview", "table.xtab"), (N + "settings/summary", "table.kv"), (N + "settings/history", "#run-view"), ("#/config/machines/local/test", "#cfg-editor"),
                        ("#/config/machines/local/history", "#cfg-editor"), ("#/config/cleanup", "#cfg-cleanup"), ("#/config/codes/demo/build", "#cfg-editor"), ("#/activity", "#v-activity")):
      pg = self.phone(hash_, wait=wait)
      for size in (PORTRAIT, SMALL, LANDSCAPE):
        with self.subTest(hash=hash_, size=size):
          pg.set_viewport_size({"width": size[0], "height": size[1]})
          pg.wait_for_timeout(150)
          self.assertFits(pg)


class PhonePointsTest(PhoneBase):
  """Data points by touch: a card per data point, what a tap chooses, Open and Select range, the bar at the bottom of the
  screen (a study's Builds have it too), the lists folded to a line."""
  HASH = f"#/runs/{points.NAME}/points"

  @classmethod
  def prepare(cls, sb):
    points.PointsGridTest.prepare.__func__(cls, sb)
    sb.add_study("many", """\
      name = "many"
      code = "demo"
      targets = ["local%default", "local%e2"]
      repeats = 12
      warmup = 1
      [axes]
      n = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
      [[step]]
      name = "strong_scaling_of_the_whole_solver_on_every_node_and_every_gpu"
      time = "00:05:00"
      script = "{launcher} {prefix}/bin/demo --n {n}"
      """)

  def cards(self, size=PORTRAIT, hash_=HASH):
    pg = self.phone(hash_, size, "table.pgrid")
    page_modules(pg)
    return pg

  def sq(self, pg, slug, rep, env="default"):
    i = pg.evaluate(f"shipyard.app.ptData.data.points.findIndex(p => p.slug === {slug!r} && p.target === 'local%{env}')")
    return pg.locator(f"table.pgrid .q[data-sq='{i}:{rep}']")

  def bar(self, pg):
    return pg.locator(".footbar")

  def chosen(self, pg):
    return pg.evaluate("shipyard.app.ptChosen.size")

  def assertBar(self, pg, end):
    """At the bottom of the screen, as wide as it; the button that ends it in sight."""
    b, size = self.bar(pg).bounding_box(), pg.viewport_size
    self.assertEqual((b["x"], b["width"], round(b["y"] + b["height"])), (0, size["width"], size["height"]))
    self.assertLess(b["height"], 100 if size["height"] > 500 else 60)
    self.assertInSight(end)
    self.assertTrue(end.evaluate("e => { const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }"))

  def test_a_card_per_data_point(self):
    """Its values each with its name, each of its machines with its name and its squares, in one table; the page no wider."""
    for hash_, rows, targets, reps in ((self.HASH, 6, 5, 3), ("#/runs/many/points", 12, 2, 12)):
      for size in (PORTRAIT, SMALL, LANDSCAPE):
        with self.subTest(hash=hash_, size=size):
          pg = self.cards(size, hash_)
          expect(pg.locator("table.pgrid")).to_have_count(1)
          cards = pg.locator("table.pgrid tbody tr")
          expect(cards).to_have_count(rows)
          expect(cards.first.locator("td.pc")).to_have_count(targets)
          expect(cards.first.locator(".q")).to_have_count(targets * reps)
          out = pg.evaluate("""() => { const W = innerWidth, said = e => getComputedStyle(e, '::before').content.slice(1, -1), box = e => e.getBoundingClientRect();
            const qs = [...document.querySelectorAll('.pgrid tbody tr:nth-child(-n+3) .q')], near = (a, b) => Math.max(b.left - a.right, a.left - b.right, b.top - a.bottom, a.top - b.bottom);
            return {doc: document.documentElement.scrollWidth, small: qs.filter(q => box(q).width < 24 || box(q).height < 24).length, close: qs.slice(1).filter((q, i) => near(box(qs[i]), box(q)) < 6).length,
              past: [...document.querySelectorAll('.pgrid > tbody *')].filter(e => box(e).right > W).length, names: [...document.querySelectorAll('.pgrid tbody tr:first-child td:is(.vals, .pc)')].map(said),
              missed: qs.slice(0, 20).filter(q => { const r = box(q), y = r.top + r.height / 2; return y > 100 && y < innerHeight - 10 && [[r.left - 3, y], [r.right + 3, y], [r.left + 12, r.bottom + 4]].some(p => document.elementFromPoint(...p) !== q); }).length}; }""")
          self.assertEqual((out["doc"], out["small"], out["close"], out["past"], out["missed"]), (size[0], 0, 0, 0, 0))
          self.assertEqual(out["names"][-targets:], [f"local {e}" for e in points.ENVS[:targets]])
          self.assertIn("n", out["names"][:-targets])
    expect(pg.get_by_role("row").filter(has=pg.get_by_role("cell"))).to_have_count(12)  # (a table still, to a screen reader)

  def test_nothing_of_it_in_a_wide_window(self):
    pg = self.open(self.HASH, wait="table.pgrid")
    pg.set_viewport_size({"width": 1500, "height": 1000})
    pg.locator("table.pgrid .q").first.click()
    expect(pg.locator(".ptbar.on")).to_be_visible()
    expect(pg.locator(".footbar, .still, .listline, .folded, .pgrid .tk, .pgrid [data-l], .pgrid [role], [data-ptact='open'], [data-ptact='range']")).to_have_count(0)

  def test_a_tap_chooses(self):
    """A square, a machine's name, a data point's tick, a machine's, all, a state; the cards stay where they are."""
    pg = self.cards()
    q = self.sq(pg, "step=a_n=2", 2)
    self.scroll(pg, 500)
    q.evaluate("e => { e.scrollIntoView({block: 'center'}); e.mine = true; }")
    y = q.bounding_box()["y"]
    q.tap()
    expect(self.bar(pg)).to_contain_text("1 repeat chosen of 1 data point")
    expect(q).to_have_class(re.compile(r"\bon\b"))
    self.assertAlmostEqual(q.bounding_box()["y"], y, delta=1)
    self.assertTrue(q.evaluate("e => e.mine"))  # (the same square: not drawn anew under the finger)
    q.tap()
    expect(self.bar(pg)).to_have_count(0)
    self.assertAlmostEqual(q.bounding_box()["y"], y, delta=1)
    cell = q.locator("xpath=ancestor::td")
    for y in (12, 18):  # (the machine's name, also where the tick above it is near: not that one)
      if self.chosen(pg):
        cell.tap(position={"x": 20, "y": 18})
        expect(self.bar(pg)).to_have_count(0)
      cell.tap(position={"x": 20, "y": y})
      expect(self.bar(pg)).to_contain_text("3 repeats chosen of 1 data point")
    tick = pg.locator("[data-ptrow='2']")
    self.assertTrue(tick.evaluate("e => e.indeterminate"))
    b = pg.locator("table.pgrid tbody tr").nth(2).bounding_box()
    pg.touchscreen.tap(b["x"] + 6, b["y"] + 6)  # (beside the tick, in the card's corner)
    expect(self.bar(pg)).to_contain_text("15 repeats chosen of 5 data points")
    self.assertTrue(tick.evaluate("e => e.checked && !e.indeterminate"))
    tick.tap()
    expect(self.bar(pg)).to_have_count(0)
    self.assertFalse(tick.evaluate("e => e.checked || e.indeterminate"))
    pg.locator("table.pgrid th", has_text="local e2").tap()
    expect(self.bar(pg)).to_contain_text("18 repeats chosen of 6 data points")
    pg.locator("table.pgrid th", has_text="all").tap()
    expect(self.bar(pg)).to_contain_text("90 repeats chosen of 30 data points")
    pg.locator(".footbar [data-ptact='clear']").tap()
    expect(self.bar(pg)).to_have_count(0)
    pg.locator(".ptline [data-ptstate='not run']").tap()
    expect(self.bar(pg)).to_contain_text("2 repeats chosen of 1 data point")

  def test_quick_taps_open_nothing(self):
    """Two quick taps on squares beside each other choose both: a double click is the mouse's; there it opens still."""
    pg = self.cards()
    a, b = self.sq(pg, "step=a_n=1", 1), self.sq(pg, "step=a_n=1", 2)
    a.scroll_into_view_if_needed()
    boxes = [x.bounding_box() for x in (a, b)]
    for r in boxes:
      pg.touchscreen.tap(r["x"] + 12, r["y"] + 12)
    expect(self.bar(pg)).to_contain_text("2 repeats chosen of 1 data point")
    pg.touchscreen.tap(boxes[0]["x"] + 12, boxes[0]["y"] + 12)
    pg.touchscreen.tap(boxes[0]["x"] + 12, boxes[0]["y"] + 12)
    pg.wait_for_timeout(200)
    expect(self.bar(pg)).to_contain_text("2 repeats chosen of 1 data point")
    self.assertEqual(pg.evaluate("shipyard.app.runTab"), "points")
    a.dblclick()
    expect(pg.locator("#pt-head")).to_have_text("Data point step=a_n=1")

  def test_open(self):
    """Open, of the only data point chosen: its tab, the attempt of the square; Data points again: where it was."""
    for back in ("tab", "close", "history"):
      with self.subTest(back=back):
        pg = self.cards(SMALL)
        expect(pg.locator("[data-ptact='open']")).to_have_count(0)
        q = self.sq(pg, "step=a_n=1", 3)
        q.evaluate("e => e.scrollIntoView({block: 'center'})")
        q.tap()
        self.sq(pg, "step=a_n=1", 2, "e3").evaluate("e => e.scrollIntoView({block: 'center'})")
        self.sq(pg, "step=a_n=1", 2, "e3").tap()
        expect(self.bar(pg)).to_contain_text("2 repeats chosen of 2 data points")
        expect(pg.locator("[data-ptact='open']")).to_have_count(0)
        self.sq(pg, "step=a_n=1", 2, "e3").tap()
        y = pg.evaluate("scrollY")
        self.assertGreater(y, 100)
        pg.locator(".footbar [data-ptact='open']").tap()
        expect(pg.locator("#pt-head")).to_have_text("Data point step=a_n=1")
        expect(pg.locator(f"[data-ptatt='{self.failed}']")).to_have_attribute("aria-pressed", "true")
        expect(self.bar(pg)).to_have_count(0)
        {"tab": lambda: pg.locator("[data-rtab='points']").tap(), "close": lambda: pg.locator("[data-ptclose]").tap(), "history": pg.go_back}[back]()
        expect(self.bar(pg)).to_contain_text("1 repeat chosen")
        pg.wait_for_function("y => Math.abs(scrollY - y) < 3", arg=y)

  def test_select_range(self):
    """Tap the first, tap the last: what Shift chooses; then it is over. Stop selecting, Escape and another tab end it."""
    pg = self.cards()
    start = pg.locator(".still [data-ptact='range']")
    start.tap()
    expect(self.bar(pg)).to_contain_text("tap the first one")
    self.assertBar(pg, self.bar(pg).get_by_role("button", name="Stop selecting"))
    first, last = self.sq(pg, "step=a_n=1", 2, "e2"), self.sq(pg, "step=b_n=2", 3, "e3")
    first.tap()
    expect(self.bar(pg)).to_contain_text("tap the last one")
    expect(first).to_have_class(re.compile(r"\bfrom\b"))
    self.assertEqual(self.chosen(pg), 0)
    last.tap()
    expect(self.bar(pg)).to_contain_text("16 repeats chosen of 8 data points")
    expect(pg.locator(".pgrid .from")).to_have_count(0)
    self.sq(pg, "step=b_n=3", 1).tap()  # (over: a tap is a tap)
    expect(self.bar(pg)).to_contain_text("17 repeats chosen of 9 data points")
    self.bar(pg).locator("[data-ptact='clear']").tap()
    self.sq(pg, "step=a_n=1", 1).tap()
    self.bar(pg).locator("[data-ptact='range']").tap()  # (from the bar; a tick one of the two: whole data points)
    pg.locator("[data-ptrow='3']").tap()
    expect(pg.locator(".pgrid tr.from")).to_have_count(1)
    self.sq(pg, "step=b_n=1", 3, "e5").tap()
    expect(self.bar(pg)).to_contain_text("46 repeats chosen of 16 data points")  # (rows 1 to 3: 45, and the one before)
    for end in (lambda: pg.get_by_role("button", name="Stop selecting").tap(), lambda: pg.keyboard.press("Escape"),
                lambda: (pg.locator("[data-rtab='jobs']").tap(), pg.locator("#jt").wait_for(), pg.locator("[data-rtab='points']").tap())):
      self.bar(pg).locator("[data-ptact='range']").tap()
      self.sq(pg, "step=a_n=1", 3).tap()
      expect(self.bar(pg)).to_contain_text("tap the last one")
      end()
      expect(self.bar(pg)).to_contain_text("46 repeats chosen")
      expect(pg.locator(".pgrid .from")).to_have_count(0)

  def test_the_bar(self):
    """At the bottom, Clear in sight; its commands scroll sideways and stay there; those that do nothing last; what is at the
    page's end and what is said are above it; Run… of the chosen."""
    for size in (PORTRAIT, SMALL, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.cards(size)
        self.sq(pg, "step=a_n=1", 3).tap()
        bar, clear = self.bar(pg), pg.locator(".footbar [data-ptact='clear']")
        self.assertBar(pg, clear)
        acts = bar.locator(".cmds button")
        offs = [b.is_disabled() for b in acts.all()]
        self.assertEqual(offs, sorted(offs))
        self.assertIn(True, offs)
        cmds = bar.locator(".cmds")
        self.assertGreater(cmds.evaluate("e => e.scrollWidth - e.clientWidth"), 50)
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])
        cmds.evaluate("e => { e.scrollLeft = 40; }")
        self.sq(pg, "step=a_n=1", 2).tap()
        expect(bar).to_contain_text("2 repeats chosen")
        self.assertEqual(cmds.evaluate("e => e.scrollLeft"), 40)
        self.assertBar(pg, clear)
        self.scroll(pg, 1e6)
        self.assertLessEqual(pg.locator("table.pgrid tbody tr").last.bounding_box()["y"] + pg.locator("table.pgrid tbody tr").last.bounding_box()["height"], bar.bounding_box()["y"])
        bar.locator("[data-ptact='dont_count']").tap()
        toast = pg.locator("#toasts .toast").first
        expect(toast).to_be_visible()
        self.assertLessEqual(toast.bounding_box()["y"] + toast.bounding_box()["height"], bar.bounding_box()["y"])
        expect(bar.locator("[data-ptact='count']")).to_be_enabled()
        bar.locator("[data-ptact='count']").tap()
        expect(bar.locator("[data-ptact='dont_count']")).to_be_enabled()
        bar.locator("[data-ptact='collect']").tap()
        expect(pg.locator("dialog h4")).to_have_text("Run of the 2 chosen")
        pg.locator("dialog button[value='no']").tap()
        clear.tap()
        expect(bar).to_have_count(0)
        self.assertEqual(self.var(pg, "--foot"), "")

  def test_drawn_in_place_as_drawn_anew(self):
    """What a tap changes in the cards there is what the whole drawn anew says."""
    pg = self.cards()
    seen = """() => { const v = document.querySelector('#run-view'); 
      const html = e => e.nodeType !== 1 ? e.data : `<${e.nodeName}${[...e.attributes].map(a => ` ${a.name}="${a.value}"`).sort().join('')}>${[...e.childNodes].map(html).join('')}\n`; return [html(v), JSON.stringify([...v.querySelectorAll('input')].map(i => [i.checked, i.indeterminate]))]; }"""
    anew = "() => { document.querySelector('#pg').id = ''; shipyard.renderRunInnerKeep(); }"
    for i, tap in enumerate((lambda: self.sq(pg, "step=a_n=1", 3).tap(), lambda: self.sq(pg, "step=b_n=3", 1, "e5").tap(), lambda: pg.locator("[data-ptrow='1']").tap(),
                             lambda: pg.locator(".ptline [data-ptstate='to do']").tap(), lambda: pg.locator(".footbar [data-ptact='range']").tap(), lambda: self.sq(pg, "step=a_n=2", 3, "e2").tap(),
                             lambda: pg.get_by_role("button", name="Stop selecting").tap(), lambda: pg.select_option("#pt-add", "n"), lambda: pg.locator("#pt-w-n input").first.tap(),
                             lambda: pg.locator("[data-pwrm='n']").tap(), lambda: pg.select_option("select[data-ptcollect]", str(self.batch)), lambda: pg.locator(".footbar [data-ptact='clear']").tap())):
      with self.subTest(step=i):
        tap()
        pg.wait_for_timeout(50)
        was = pg.evaluate(seen)
        pg.evaluate(anew)
        now = pg.evaluate(seen)
        self.assertEqual(was[1], now[1])
        self.assertEqual(was[0], now[0])

  def test_builds_the_same_bar(self):
    for size in (PORTRAIT, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone(f"#/runs/{points.NAME}/builds", size, "table.blist")
        tick = pg.locator("table.blist [data-bsel]").first
        expect(self.bar(pg)).to_have_count(0)
        tick.evaluate("e => e.scrollIntoView({block: 'center'})")
        y = tick.bounding_box()["y"]
        tick.tap()
        expect(self.bar(pg)).to_contain_text("1 build chosen")
        self.assertAlmostEqual(tick.bounding_box()["y"], y, delta=1)
        self.assertBar(pg, pg.locator(".footbar [data-run='clearbuilds']"))
        self.assertInSight(pg.locator(".footbar [data-run='build']"))
        expect(pg.locator(".still [data-run='build']")).to_be_hidden()
        self.scroll(pg, 1e6)
        self.assertLessEqual(pg.locator("table.blist").bounding_box()["y"] + pg.locator("table.blist").bounding_box()["height"], self.bar(pg).bounding_box()["y"])
        pg.locator(".footbar [data-run='clearbuilds']").tap()
        expect(self.bar(pg)).to_have_count(0)

  def test_the_studies_in_a_line(self):
    """With a study open its list is a line; open on a tap, also over a poll; the one chosen: a line again."""
    for size in (PORTRAIT, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.cards(size)
        line, list_ = pg.locator("#v-run .listline"), pg.locator("#run-list")
        expect(line).to_have_text("Study Points study")
        self.assertInSight(line)
        self.assertLess(line.bounding_box()["height"], 50)
        expect(list_).to_be_hidden()
        poll = "shipyard.runMeta.deleted = []; shipyard.app.runQ = shipyard.app.runQ ? '' : 'o'; shipyard.renderRunList({poll: true})"
        pg.evaluate(poll)
        expect(list_).to_be_hidden()
        line.tap()
        expect(list_).to_be_visible()
        expect(line).to_have_attribute("aria-expanded", "true")
        pg.evaluate(poll)
        expect(list_).to_be_visible()
        list_.locator("a.item.on").tap()  # (the one shown)
        expect(list_).to_be_hidden()
        line.tap()
        list_.locator("a.item", has_text="many").tap()
        expect(line).to_have_text("Study many")
        expect(list_).to_be_hidden()
        line.tap()
        line.tap()
        expect(list_).to_be_hidden()
        pg.set_viewport_size({"width": 1200, "height": 900})
        expect(list_).to_be_visible()
        expect(line).to_have_count(0)
    pg = self.phone("#/runs", wait="#run-list a.item")
    expect(pg.locator(".listline")).to_have_count(0)
    pg.locator("#run-list [data-rnew]").tap()
    expect(pg.locator("#v-run .listline")).to_have_text("New study")

  def test_the_configuration_in_a_line(self):
    pg = self.phone("#/config", wait="#cfg-list a.item")
    line, list_ = pg.locator("#v-config .listline"), pg.locator("#cfg-list")
    expect(line).to_have_count(0)
    list_.locator("a.item[href='#/config/machines/local']").tap()
    expect(line).to_have_text("Machine local")
    expect(list_).to_be_hidden()
    self.assertInSight(pg.locator("#cfg-editor h3").first)
    page_modules(pg)
    line.tap()
    pg.evaluate("shipyard.loadConfig(true)")
    pg.wait_for_timeout(300)
    expect(list_).to_be_visible()
    list_.locator("a.item[href='#/config/codes/demo']").tap()
    expect(line).to_have_text("Code demo")
    expect(list_).to_be_hidden()
    for do, said in ((lambda: list_.locator("[data-cfg-new='codes']").tap(), "New code"), (lambda: list_.locator("a.item[href='#/config/cleanup']").tap(), "Clean up")):
      line.tap()
      do()
      expect(line).to_have_text(said)
      expect(list_).to_be_hidden()

  def test_turned(self):
    """Turned and back, drawn wide and narrow again: the cards, what is chosen and the bar right each time."""
    pg = self.cards()
    self.sq(pg, "step=b_n=2", 2, "e4").tap()
    card = pg.locator("table.pgrid tbody tr").first
    for size in (LANDSCAPE, PORTRAIT, LANDSCAPE, SMALL):
      pg.set_viewport_size({"width": size[0], "height": size[1]})
      pg.wait_for_timeout(200)
      self.assertBar(pg, pg.locator(".footbar [data-ptact='clear']"))
      self.assertEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])
      self.assertEqual(card.evaluate("e => getComputedStyle(e).display"), "block")
      expect(pg.locator(".pgrid .q.on")).to_have_count(1)
    pg.set_viewport_size({"width": 1200, "height": 900})
    expect(self.bar(pg)).to_have_count(0)
    expect(pg.locator(".ptbar")).to_contain_text("1 repeat chosen")
    self.assertEqual(card.evaluate("e => getComputedStyle(e).display"), "table-row")
    expect(pg.locator(".pgrid [data-l]")).to_have_count(0)
    pg.set_viewport_size({"width": 390, "height": 844})
    self.assertBar(pg, pg.locator(".footbar [data-ptact='clear']"))


if __name__ == "__main__":
  unittest.main()
