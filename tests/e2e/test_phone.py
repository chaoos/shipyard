"""The page on a phone (css/phone.css, lib/phone.js, lib/strips.js, lib/cards.js): a browser with touch, in portrait and in landscape."""

import re
import unittest

from tests.e2e import test_points_page as points
from tests.e2e.base import PageTest, expect, page_modules

PORTRAIT, SMALL, LANDSCAPE = (390, 844), (360, 740), (844, 390)
# (whether all of an element is in the window, below the page's header and above what is at the bottom)
IN_SIGHT = """e => { const r = e.getBoundingClientRect(), h = document.querySelector('header').getBoundingClientRect().bottom;
  return r.width > 0 && r.left >= -1 && r.right <= innerWidth + 1 && (r.top >= h - 1 || !!e.closest('header')) && r.bottom <= innerHeight + 1; }"""
# (what stays where it is as the page scrolls, down by a screen: the rows of the window it takes)
PINNED = """() => { const rows = new Set(); for (const e of document.querySelectorAll('body *')) { const s = getComputedStyle(e);
  if (!['sticky', 'fixed'].includes(s.position) || e.closest('.wrap, .mband, .ced')) continue; const r = e.getBoundingClientRect();
  if (r.width && r.height && (s.position === 'fixed' || Math.abs(r.top - parseFloat(s.top)) < 2)) for (let y = Math.max(0, Math.floor(r.top)); y < Math.min(innerHeight, r.bottom); y++) rows.add(y); }
  return rows.size; }"""


class PhoneBase(PageTest):
  def phone(self, hash_="", size=PORTRAIT, wait="#nav-builds", setup=None):
    """self.open on a phone of this size (touch)."""
    ctx = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, is_mobile=True, has_touch=True, reduced_motion="reduce")
    self.addCleanup(ctx.close)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(f"pageerror: {e}"))
    pg.set_default_timeout(15000)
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
    height = "() => document.querySelector('.svhead').offsetHeight + 'px'"
    for w, stays in ((1200, True), (600, False), (1200, True)):
      pg.set_viewport_size({"width": w, "height": 800})
      want = pg.evaluate(height) if stays else "0px"
      pg.wait_for_function("w => document.documentElement.style.getPropertyValue('--svh') === w", arg=want)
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
    expect(v.locator("pre").first).to_contain_text("hello out", timeout=15000)  # (asked for twice at once: drawn by the next poll)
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
        fields = self.phone(hash_, wait=wait).evaluate(small)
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
    """Jobs: a card each; its history, attempts and files opened in it, also once sorted by a column's head."""
    for size in (PORTRAIT, SMALL, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone(f"#/runs/{points.NAME}/jobs", size, "table.jobs")
        self.assertFits(pg)
        self.assertCards(pg, "table.jobs")
        one = pg.locator(f"tr[data-job='{self.jobs[0]}']")
        expect(pg.get_by_role("row").filter(has=pg.get_by_role("cell", name="702"))).to_have_count(1)
        for what in ("jhist", "jatts", "jfile"):
          one.locator(f"[data-{what}]").tap()
        expect(pg.locator("tr.jfiles")).to_contain_text("job says hi")
        ids = "() => [...document.querySelector('table.jobs').rows].slice(1).map(r => r.dataset.job || r.className)"
        opened = [str(self.jobs[0]), "jhist", "jatts", "jfiles"]
        self.assertEqual(pg.evaluate(ids), [*opened, str(self.jobs[1]), str(self.jobs[2])])
        head = pg.locator("table.jobs th.sortable", has_text=re.compile("^job$")).first
        head.tap()
        expect(head).to_have_attribute("aria-sort", "ascending")
        self.assertEqual(pg.evaluate(ids), [str(self.jobs[1]), *opened, str(self.jobs[2])])
        self.assertFits(pg)
        self.assertCards(pg, "table.jobs")
        pg.locator("tr.jatts [data-jatt]").tap()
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
    """Results and the Builds matrix: wider than the screen, in a box that scrolls; a build whole beside the code's name."""
    for size in (PORTRAIT, SMALL):
      with self.subTest(size=size):
        pg = self.phone(f"#/runs/{points.RES}/results", size, "#run-view .wrap table.runs")
        self.assertFits(pg)
        self.assertGreater(pg.locator("#run-view .wrap").evaluate("e => e.scrollWidth - e.clientWidth"), 0)
        pg = self.phone("#/builds", size, "#matrix td.cell")
        self.assertFits(pg)
        code, cell, box = (pg.locator(s).first.bounding_box() for s in ("#matrix td.code", "#matrix td.cell", ".mwrap"))
        self.assertLess(code["width"], size[0] / 2)
        self.assertGreater(cell["width"], 120)
        self.assertLessEqual(cell["x"] + min(cell["width"], 170), box["x"] + box["width"])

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


if __name__ == "__main__":
  unittest.main()
