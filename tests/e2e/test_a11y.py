"""The page by keyboard and by its names: what opens something is a link with the URL of it (a click, Enter, another tab);
what else is clicked is a button by keyboard (or a row); the browser tab's title says what is open, what runs and what
failed."""

import re
import time

from tests.e2e.base import PageTest, expect, page_modules, patched
from tests.e2e.test_builds_page import SLOW_CMAKE, git_code, kill_sleep
from tests.pointcase import POINTS, STEP


class OpenersTest(PageTest):
  study = False

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.old, cls.new = (cls.build(cls)[0]["id"] for _ in range(2))
    except BaseException:
      cls.tearDownClass()
      raise

  def detail(self):
    pg = self.open("#demo@local%25default", wait=f'#detail .hist a[data-b="{self.old}"]')
    self.shown(pg, self.new)
    return pg

  def entry(self, pg, build):
    return pg.locator(f'#detail .hist a[data-b="{build}"]')

  def shown(self, pg, build):
    expect(pg.locator("#detail .hist a.on")).to_have_attribute("data-b", str(build))

  def at(self, pg):
    return pg.evaluate("[location.hash, history.length]")

  def test_history_entries(self):
    """Each entry of History a link: the one the cell opens on the cell's, an older one #/build/ID; picked: a new entry
    of the browser's history, once; a reload and Back show what the URL says."""
    pg = self.detail()
    expect(pg.locator("#detail .hist a")).to_have_count(2)
    expect(self.entry(pg, self.old)).to_have_attribute("href", f"#/build/{self.old}")
    expect(self.entry(pg, self.new)).to_have_attribute("href", "#demo@local%25default")
    n = self.at(pg)[1]
    self.entry(pg, self.old).click()
    self.shown(pg, self.old)
    self.assertEqual(self.at(pg), [f"#/build/{self.old}", n + 1])
    pg.locator('#detail [data-tab="env"]').click()
    self.entry(pg, self.old).click()  # (the one shown: nothing)
    expect(pg.locator('#detail [data-tab="env"]')).to_have_attribute("aria-selected", "true")
    self.assertEqual(self.at(pg), [f"#/build/{self.old}?tab=env", n + 1])
    pg.reload()
    self.shown(pg, self.old)
    pg.go_back()
    self.shown(pg, self.new)
    self.assertEqual(self.at(pg)[0], "#demo@local%25default")

  def test_history_by_keyboard(self):
    """Enter on an entry: shown, the focus still on it, also once a new build is the one the cell opens on."""
    pg = self.detail()
    self.entry(pg, self.old).focus()
    pg.keyboard.press("Enter")
    self.shown(pg, self.old)
    expect(self.entry(pg, self.old)).to_be_focused()
    self.entry(pg, self.new).focus()
    def cell(route):  # (the cell as after another build)
      r = route.fetch()
      d = r.json()
      d["builds"].insert(0, {**d["builds"][0], "id": self.new + 100})
      route.fulfill(response=r, json=d)
    pg.route("**/api/cell?*", cell)
    page_modules(pg)
    pg.evaluate("shipyard.loadCell()")
    expect(self.entry(pg, self.new)).to_have_attribute("href", f"#/build/{self.new}")
    expect(self.entry(pg, self.new)).to_be_focused()

  def test_history_in_another_tab(self):
    pg = self.detail()
    was = self.at(pg)
    with pg.context.expect_page() as other:
      self.entry(pg, self.old).click(modifiers=["Control"])
    self.assertTrue(other.value.url.endswith(f"/#/build/{self.old}"), other.value.url)
    self.shown(other.value, self.old)
    other.value.close()
    self.assertEqual(self.at(pg), was)
    self.shown(pg, self.new)

  def test_recent(self):
    """Recent: a link in each row, its only stop of Tab; Enter: that build."""
    pg = self.open("", wait="#recent tr[data-id]")
    for b in (self.old, self.new):
      expect(pg.locator(f'#recent tr[data-id="{b}"] a[href="#/build/{b}"]')).to_have_count(1)
      expect(pg.locator(f'#recent tr[data-id="{b}"] :is(a, button, [tabindex])')).to_have_count(1)
    pg.locator(f'#recent a[href="#/build/{self.old}"]').focus()
    pg.keyboard.press("Enter")
    self.shown(pg, self.old)
    self.assertEqual(self.at(pg)[0], f"#/build/{self.old}")
    pg.keyboard.press("Escape")
    link = pg.locator(f'#recent a[href="#/build/{self.old}"]')
    expect(link).to_be_focused()
    link.evaluate("e => { const now = Date.now; Date.now = () => now() + 7200e3; e.click(); }")  # (the rows drawn anew as it opens: another 'ago')
    expect(pg.locator("#detail h3")).to_be_focused()
    pg.keyboard.press("Escape")
    expect(link).to_be_focused()

  def test_update_button_named(self):
    """The Update of a cell says of what (a folded group's: test_builds_page.py)."""
    pg = self.open("", wait="#matrix td.cell")
    expect(pg.get_by_role("button", name="Update demo@local%default", exact=True)).to_have_count(1)


# What is clicked besides a control that does the same: the cell of a link (or of a badge that opens what changed), a cell
# of Runs not run (its tick), the row of a ▸, a job script's name beside its caret, a plot's summary beside its ▸, the ▾ of a
# field with a list; a machine's last test in the list (its Test tab: the item, then the tab); and a value that is only shown
CLICK_DUP = ("td:has(a.cl), :is(td, tr).rc:has(a.rclink), td[data-ct]:has(> input[data-csel]), .recent td, .row:has(> .subtog), tr:has(> td > .subtog), .pphead:has(.subtog), b.jtitle, .plsum, "
             ".combo-btn, .phc.part:not([data-ph]), tr[tabindex] td, #cfg-list a.tmark, .ptov-bar > a, .sqs > i.q")  # (the bar: its chips beside it; the squares: the arrows go through them)
# The elements with a pointer over them (the outermost), seen, that Tab does not reach; and the links without href
NOT_REACHED = """dup => [...document.querySelectorAll('body *')].filter(e => e.checkVisibility() && (
    e.matches('a:not([href]):not([tabindex])') || (getComputedStyle(e).cursor === 'pointer' && getComputedStyle(e.parentElement).cursor !== 'pointer'
      && e.tabIndex < 0 && !e.matches('[role=tab], a.cl, label, summary, input, select, textarea, button:disabled') && !e.matches(dup)
      && !(e.matches('a.item') && e.closest('[data-roving]'))))).map(e => e.outerHTML.slice(0, 120))"""


def changed(d):
  """The study in d with its step script another since (a line after the launch): its attempts outdated."""
  t = d / "study.toml"
  t.write_text(t.read_text().replace('--n {n}\n"""', '--n {n}\necho changed\n"""'))


class ActivatableTest(PageTest):
  """What is clicked but is neither a link nor a button: reached by Tab, pressed by Enter and space, the focus kept."""

  @classmethod
  def prepare(cls, sb):
    sb.write("codes/more.toml", f"""\
      [codes.more]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      [codes.more.variants.a]
      [codes.more.variants.b]
      """)
    d = sb.add_study("old", POINTS.format("old", "", "n = [1, 2]", "", STEP))
    y = sb.yard()
    try:
      cls.run_id = sb.add_attempt(y, "old", "step=a_n=1")
      sb.add_study("fresh", POINTS.format("fresh", "", "n = [1, 2]", "", STEP))
      for n in (1, 2):
        sb.add_attempt(y, "fresh", f"step=a_n={n}")
    finally:
      y.db.close()
    changed(d)

  def reached(self, pg, where):
    self.assertEqual(pg.evaluate(NOT_REACHED, CLICK_DUP), [], f"clicked, but not by keyboard: {where}")

  def each(self, pg, strip, where):
    """Each tab of a strip shown in turn: what is in it reached."""
    tabs = pg.locator(strip)
    self.assertGreater(tabs.count(), 1, strip)
    for i in range(tabs.count()):
      tabs.nth(i).click()
      expect(tabs.nth(i)).to_have_attribute("aria-selected", "true")
      pg.wait_for_timeout(150)  # (what comes after it)
      self.reached(pg, f"{where} {strip} {i}")

  def test_all_reached(self):
    self.build()
    pg = self.open("", wait="#matrix td.cell")
    self.reached(pg, "Builds")
    pg = self.open("#demo@local%25default", wait="#detail .hist a")
    self.each(pg, "#detail [data-tab]", "a cell")
    pg = self.open("#/runs/old/points", wait="#run-view i.q.s-outdated")
    self.each(pg, "#run-view [data-rtab]", "a study")
    self.each(pg, "#study-form .stabs [data-sftab]", "its settings")
    for at in ("codes/demo", "codes/more", "machines/local"):
      pg = self.open(f"#/config/{at}", wait="#cfg-editor .csteps")
      self.each(pg, "#cfg-editor .csteps [data-cstep]", at)
      self.each(pg, "#cfg-editor [data-ctab]", at)

  def test_matrix(self):
    """Tab from the filter gets to a name at its head: Enter, only that; a group closed by space (the page not scrolled)
    and opened again, the focus where it is."""
    pg = self.open("", wait="#matrix td.cell")
    pg.locator("#mq").focus()
    for _ in range(60):
      pg.keyboard.press("Tab")
      if pg.evaluate("document.activeElement.matches('#matrix a.focus[data-focus=\"@local\"]')"):
        break
    pg.keyboard.press("Enter")
    expect(pg.locator("#mq")).to_have_value("@local")
    pg.locator("#mq").fill("")
    tw = pg.locator('#matrix .tw[data-toggle="code:more"]')
    expect(tw).to_have_attribute("aria-expanded", "true")
    tw.focus()
    pg.keyboard.press("Space")
    expect(tw).to_have_attribute("aria-expanded", "false")
    self.assertEqual(pg.evaluate("scrollY"), 0)
    expect(tw).to_be_focused()
    pg.locator("#matrix td[data-expand]").first.focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("#matrix td[data-expand]")).to_have_count(0)
    expect(tw).to_be_focused()  # (the cell is gone: what closes them again)
    name = pg.locator('#matrix a.focus[data-focus="more@"]').first
    name.focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("#mq")).to_have_value("more@")
    expect(name).to_be_focused()

  def test_connection(self):
    """A machine over ssh in the header: opened by Enter, the focus on it also after the next poll."""
    state = {**self.sb.get("/api/state"), "connections": {"local": {"state": "ok", "host": "x", "error": "", "ok_at": 1}}}
    pg = self.open("", wait=".conn", setup=lambda pg: pg.route("**/api/state?*", lambda r: r.fulfill(json=state)))
    conn = pg.locator(".conn")
    conn.focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("#pop .pop")).to_be_visible()
    page_modules(pg)
    pg.evaluate("shipyard.refresh(true)")
    expect(conn).to_be_focused()

  def test_connection_that_said_much(self):
    """A login banner before why it failed: the popup says why, the rest is folded and scrolls in it; Connect stays in sight, also
    after the next poll and in a low window."""
    said = "".join(f"* greeting line {i} of the machine, before anything else *\r\n" for i in range(120)) + "x@far: Permission denied (publickey)."
    conn = {"state": "error", "host": "x", "error": said, "poll_error": "local: " + said, "ok_at": 1}
    state = {**self.sb.get("/api/state"), "connections": {"local": conn}}
    pg = self.open("", wait=".conn", setup=lambda pg: pg.route("**/api/state?*", lambda r: r.fulfill(json=state)))
    expect(pg.locator(".conn")).to_have_attribute("title", re.compile(r"x@far: Permission denied \(publickey\)\.$"))
    self.assertNotIn("greeting", pg.locator(".conn").get_attribute("title"))
    pg.locator(".conn").click()
    expect(pg.locator("#pop pre").first).to_have_text("x@far: Permission denied (publickey).")
    expect(pg.locator("#pop details")).to_have_count(1)  # (following builds failed by the same: said once)
    expect(pg.locator("#pop summary")).to_have_text("all it said (121 lines)")
    pg.locator("#pop summary").click()
    expect(pg.locator("#pop details pre")).to_be_visible()
    pg.locator("#pop .popsaid").evaluate("e => { e.scrollTop = 200; }")
    page_modules(pg)
    conn["ok_at"] = 2
    pg.evaluate("shipyard.refresh(true)")
    expect(pg.locator("#pop details")).to_have_attribute("open", "")
    self.assertEqual(pg.locator("#pop .popsaid").evaluate("e => e.scrollTop"), 200)
    for height in (720, 420):
      pg.set_viewport_size({"width": 1280, "height": height})
      for act in ("connect", "reconnect", "disconnect"):
        expect(pg.locator(f'#pop [data-act="{act}"]')).to_be_in_viewport(ratio=1)
      expect(pg.locator("#pop [data-close]")).to_be_in_viewport(ratio=1)
      pg.locator('#pop [data-act="connect"]').click(trial=True)

  def test_connection_not_looked_at_yet(self):
    """Its dot is pale, and it says so; then as it is."""
    conn = {"state": "checking", "host": "x", "error": "", "ok_at": None}
    state = {**self.sb.get("/api/state"), "connections": {"local": conn}}
    pg = self.open("", wait=".conn", setup=lambda pg: pg.route("**/api/state?*", lambda r: r.fulfill(json=state)))
    expect(pg.locator(".conn .dot")).to_have_class("dot checking")
    expect(pg.locator(".conn")).to_have_attribute("title", re.compile("not looked at yet$"))
    pg.locator(".conn").click()
    expect(pg.locator("#pop .badge")).to_have_text("not looked at yet")
    conn["state"] = "open"
    page_modules(pg)
    pg.evaluate("shipyard.refresh(true)")
    expect(pg.locator(".conn .dot")).to_have_class("dot open")
    expect(pg.locator("#pop .badge")).to_have_text("open")

  def test_outdated_badge(self):
    """Accept… of an outdated attempt: Enter, what changed; closed, the focus on it again."""
    pg = self.open(f"#/run/{self.run_id}", wait='#run-view [data-attact="accept"]')
    b = pg.locator('#run-view [data-attact="accept"]')
    b.focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("dialog#acc-dlg")).to_be_visible()
    pg.keyboard.press("Escape")
    expect(pg.locator("dialog#acc-dlg")).to_be_hidden()
    expect(b).to_be_focused()

  def test_rows_and_jumps(self):
    """A version's row: what it changed, the focus still on the row once that is in. A link to a step of the form: on the
    tab of that step."""
    pg = self.open("#/config/codes/demo/history", wait="#cfg-editor tr[data-hv]")
    row = pg.locator("#cfg-editor tr[data-hv]").first
    row.focus()
    with pg.expect_response("**/api/history/**/diff?*"):
      pg.keyboard.press("Enter")
    expect(pg.locator("#cfg-editor .vhfile").first).to_be_visible()
    expect(row).to_be_focused()
    pg = self.open("#/runs/old/settings/summary", wait='#study-form [data-sfpanel="summary"] a[data-sftab]')
    a = pg.locator('#study-form [data-sfpanel="summary"] a[data-sftab="varies"]').first
    a.focus()
    pg.keyboard.press("Enter")
    expect(pg.locator('#study-form .stabs [data-sftab="varies"]')).to_be_focused()
    expect(pg.locator('[data-sfpanel="varies"]')).to_be_visible()

  def test_kept_as_answers_come(self):
    """What an answer draws anew (the preview, a check, the builds under way; a run ticked): the focus stays where it is in it."""
    for at, sel, draw in (("runs/old/settings/script", "#sf-ph .phc[data-ph]", ("updatePreviewParts", "updateFormTabs")),
                          ("runs/old/settings/summary", "#sf-summary a[data-sftab]", ("updatePreviewParts", "updateFormTabs", "loadBuilds")),
                          ("config/codes/demo/summary", "#cfg-summary a[data-cstep]", ("cfgSummary",)),
                          ("config/codes/demo/build", "#cfg-ph .phc[data-ph]", ("cfgPhRender",)),
                          ("runs/fresh/plot", "#pl select", ("loadPlotData",))):
      pg = self.open(f"#/{at}", wait=sel)
      page_modules(pg)
      pg.wait_for_timeout(300)
      t = pg.locator(f"{sel}:visible").first
      t.focus()
      for fn in draw:
        with self.subTest(at=at, drawn=fn):
          t.evaluate("e => { e.was = true; }")
          pg.evaluate("async fn => { await shipyard[fn](); }", fn)
          expect(t).to_be_focused()
          self.assertFalse(t.evaluate("e => !!e.was"))  # (another now)
    pg = self.open("#/runs/fresh/process", wait="#pp-live [data-ppin]")
    box = pg.locator("#pp-live [data-ppin]").last
    box.focus()
    with pg.expect_response("**/process"):
      pg.keyboard.press("Space")
    expect(box).not_to_be_checked()
    expect(box).to_be_focused()

  def test_setting_added(self):
    """A block's '+ build type': its field, the focus in it (with a build system that has one: moved there first)."""
    pg = self.open("#/config/codes/more/variants", wait="#cfg-editor .csteps")
    sub = pg.locator('#cfg-editor .sub[data-layer="variants"]').first
    if "closed" in sub.get_attribute("class"):
      sub.locator("[data-subtog]").first.focus()
      pg.keyboard.press("Enter")
    for k in ("build_type", "env"):
      sub.locator(f'[data-lfadd="{k}"]:visible').first.focus()
      pg.keyboard.press("Enter")
      expect(sub.locator(f'[data-f="{k}"]')).to_be_focused()


class CompactTest(PageTest):
  """Compact: a cell's link is named by what its tooltip says (detailed: its name and state), its sign not read out; a
  closed group with one cell of a code: its sign in its square."""
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.tmp / 'root'}"
      [machines.local.envs.default]
      [machines.local.envs.other]
      """)
    sb.write("codes/demo.toml", f"""\
      [codes.demo]
      path = "{sb.code}"
      machines = ["local%default", "local%other"]
      build_system = "cmake"
      [codes.one]
      path = "{sb.code}"
      machines = ["local%other"]
      """)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.build(cls)
    except BaseException:
      cls.tearDownClass()
      raise

  def test_names(self):
    def failed(s):  # (one, on other: failed)
      for row in s["rows"]:
        if row["code"] == "one":
          for c in row["cells"].values():
            c.update(state="failed")
    pg = self.open("#/builds", wait="#matrix td.cell", setup=lambda p: patched(p, "**/api/matrix*", failed))
    cell = lambda env, code="demo": pg.locator(f'#matrix td.cell[data-code="{code}"][data-machine="local%{env}"]')
    expect(cell("other").locator("a.cl")).to_have_attribute("aria-label", "demo@local%other: never built")
    pg.locator('[data-mcompact="1"]').click()
    for env, state in (("default", "up to date"), ("other", "never built")):
      link = cell(env).locator("a.cl")
      expect(link).to_have_attribute("aria-label", re.compile(re.escape(f"demo@local%{env} · {state}")))
      self.assertEqual(link.get_attribute("aria-label"), cell(env).get_attribute("title"))
      expect(link.locator(".sq")).to_have_text("")
    self.assertIn("build ", cell("default").locator("a.cl").get_attribute("aria-label"))
    expect(cell("other", "one").locator('.sq [aria-hidden="true"]')).to_have_text("✗")
    pg.locator('#matrix [data-toggle="machine:local"]').click()
    one = pg.locator("#matrix tbody tr").filter(has=pg.locator("td.code .name", has_text="one")).locator("td.sum .sq")
    expect(one.locator('[aria-hidden="true"]')).to_have_text("✗")


class TitleTest(PageTest):
  """The browser tab's title: the view, what is open in it (by title), also as it changes without another view."""

  @classmethod
  def prepare(cls, sb):
    git_code(sb, "7", {"CMakeLists.txt": "project(seven NONE)\n"})
    sb.set_title("codes", "7", "Seven")
    sb.add_study("named", POINTS.format("named", 'title = "A sweep"', "n = [1, 2]", "", STEP))
    y = sb.yard()
    try:
      cls.run_id = sb.add_attempt(y, "named", "step=a_n=1")
    finally:
      y.db.close()

  def test_builds(self):
    old, new = (self.build()[0]["id"] for _ in range(2))
    pg = self.open("")
    expect(pg).to_have_title("Builds — Shipyard")
    pg.locator('#matrix td.cell[data-code="demo"] a.cl').click()
    expect(pg).to_have_title("demo@local%default · Builds — Shipyard")
    pg.locator(f'#detail .hist a[data-b="{old}"]').click()  # (not the one the cell opens on: said)
    expect(pg).to_have_title(f"demo@local%default build {old} · Builds — Shipyard")
    pg.locator(f'#detail .hist a[data-b="{new}"]').click()
    expect(pg).to_have_title("demo@local%default · Builds — Shipyard")
    pg.keyboard.press("Escape")
    expect(pg).to_have_title("Builds — Shipyard")
    pg = self.open("#7@local%25default")
    expect(pg).to_have_title("Seven@local%default · Builds — Shipyard")

  def test_runs(self):
    pg = self.open("#/runs/demo/points")
    expect(pg).to_have_title("Data points · demo — Shipyard")
    pg.locator('#run-list a.item[href="#/runs/named"]').click()
    expect(pg).to_have_title("Overview · A sweep — Shipyard")
    pg.locator('#run-view [data-rtab="points"]').click()
    pg.locator('#run-view i.q.s-collected').first.dblclick()
    expect(pg).to_have_title("Data point step=a_n=1 · A sweep — Shipyard")
    pg.locator('#run-view [data-rtab="builds"]').click()
    expect(pg).to_have_title("Builds · A sweep — Shipyard")
    pg.locator("#run-list [data-rnew]").click()
    expect(pg).to_have_title("New study · Runs — Shipyard")

  def test_config(self):
    pg = self.open("#/config")
    expect(pg).to_have_title("Configuration — Shipyard")
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    expect(pg).to_have_title("code demo · Configuration — Shipyard")
    pg.locator('#cfg-list a.item[href="#/config/codes/7"]').click()
    expect(pg).to_have_title("code Seven · Configuration — Shipyard")
    pg = self.open("#/config/machines/_new")
    expect(pg).to_have_title("new machine · Configuration — Shipyard")


class TitleCountsTest(PageTest):
  """What runs, and what failed since it was looked at, at the title's start in every view."""

  @classmethod
  def prepare(cls, sb):
    cls.pidfile = sb.tmp / "slow.pid"
    script = sb.tmp / "wait.sh"
    script.write_text(f'echo $$ > "{cls.pidfile}"\nexec sleep 120\n')
    git_code(sb, "slow", {"CMakeLists.txt": SLOW_CMAKE.format(script=script)})

  def test_counts(self):
    sb = self.sb
    pg = self.open("", wait="#matrix td.cell")  # (before: what finishes later is new)
    expect(pg).to_have_title("Builds — Shipyard")
    bid = sb.post("/api/build", {"builds": [{"code": "slow", "machine": "local%default", "variant": "default"}]})["ids"][-1]
    pid = int(sb.wait_for(lambda: self.pidfile.exists() and self.pidfile.read_text().strip(), 120, msg="the slow build's build step"))
    self.addCleanup(kill_sleep, pid)
    expect(pg).to_have_title("▶1 Builds — Shipyard", timeout=30000)
    pg.locator("#nav-run").click()
    expect(pg).to_have_title("▶1 Runs — Shipyard")
    sb.post(f"/api/build/{bid}/cancel", {})
    expect(pg).to_have_title("✕1 Runs — Shipyard", timeout=30000)  # (cancelled counts as failed, as in the tab Builds)
    pg.locator("#nav-builds").click()
    expect(pg).to_have_title("✕1 Builds — Shipyard")
    pg.locator('#matrix td.cell[data-code="slow"] a.cl').click()
    expect(pg).to_have_title("slow@local%default · Builds — Shipyard")  # (looked at)


class HiddenTitleTest(PageTest):
  """The browser tab in the background: what runs and failed in its title still, asked for alone once a minute; nothing
  else asked for or drawn, nothing looked at. (document.hidden set, the page's clock a minute on.)"""
  HIDE = """on => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => on});
    document.dispatchEvent(new Event('visibilitychange')); }"""
  LOOK = """() => [document.querySelector('header').innerHTML, document.querySelector('main:not([hidden])').innerHTML,
    document.querySelectorAll('.toast').length, localStorage.getItem('shipyard.seen'), localStorage.getItem('shipyard.seenruns')]"""

  @classmethod
  def prepare(cls, sb):
    cls.y = sb.yard()
    sb.add_run(cls.y, "demo", "n=1")

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    super().tearDownClass()

  def build_row(self, state, build=None):
    """demo's build as if by the command line: a new row, or that one's state. (Starting: counted as
    running; a running one without its job the server takes for lost.)"""
    end = None if state == "starting" else 5
    if build:
      return self.y.x("UPDATE builds SET state=?, finished=? WHERE id=?", (state, end, build))
    return self.y.x("INSERT INTO builds (code, machine, variant, state, finished) VALUES ('demo', 'local%default', 'default', ?, ?)", (state, end))[0]

  def open(self, hash_, wait):
    """The page and what it asks for since."""
    pg = super().open(hash_, wait=wait, setup=lambda p: p.clock.install())
    with pg.expect_response("**/api/state?**"):  # (one more: what its start asks for is done)
      pg.evaluate(self.HIDE, False)
    pg.wait_for_timeout(300)
    asked = []
    pg.on("request", lambda r: asked.append(r.url.removeprefix(self.url).split("?")[0]))
    return pg, asked

  def minute(self, pg, n=1):
    for _ in range(n):
      pg.clock.fast_forward(60000)
      pg.wait_for_timeout(200)

  def test_counts(self):
    pg, asked = self.open("#demo@local%25default", "#detail .histh")
    title = "demo@local%default · Builds — Shipyard"
    expect(pg).to_have_title(title)
    pg.evaluate(self.HIDE, True)
    pg.wait_for_timeout(100)
    was = pg.evaluate(self.LOOK)
    asked.clear()
    build = self.build_row("starting")
    pg.clock.fast_forward(20000)
    pg.wait_for_timeout(200)
    self.assertEqual(asked, [])  # (not yet)
    self.minute(pg)
    expect(pg).to_have_title("▶1 " + title)
    self.build_row("failed", build)
    run = self.sb.add_attempt(self.y, "demo", "step=demo_n=2", state="failed", finished=time.time())
    self.addCleanup(self.y.x, "DELETE FROM attempts WHERE id=?", (run,))
    self.minute(pg)
    expect(pg).to_have_title("✕2 " + title)  # (the cell open too: nobody looks at it)
    self.assertEqual(asked, ["/api/counts"] * 2)
    self.assertEqual(pg.evaluate(self.LOOK), was)
    # looked at elsewhere (the study shown in another page): here too, at the next
    self.sb.post("/api/activity/seen", {"study": "demo"})
    self.minute(pg)
    expect(pg).to_have_title("✕1 " + title)
    asked.clear()
    pg.evaluate(self.HIDE, False)  # (back: all at once, the cell looked at)
    expect(pg).to_have_title(title)
    self.assertIn("/api/state", asked)
    self.assertNotIn("/api/counts", asked)
    expect(pg.locator("#nact-builds")).to_be_empty()

  def test_no_answer(self):
    """No answer, signed out: the title as it is, nothing said; one asked for at a time; its answer dropped once back."""
    pg, asked = self.open("#/config", "#cfg-list a.item")
    build = self.build_row("starting")
    self.addCleanup(self.build_row, "done", build)
    pg.evaluate(self.HIDE, True)
    self.minute(pg)
    title = "▶1 Configuration — Shipyard"
    expect(pg).to_have_title(title)
    was = pg.evaluate(self.LOOK)
    asked.clear()
    pg.route("**/api/counts*", lambda r: r.abort())
    self.minute(pg)
    pg.unroute("**/api/counts*")
    pg.route("**/api/counts*", lambda r: r.fulfill(status=401, json={"error": "Token required"}))
    self.minute(pg)
    pg.unroute("**/api/counts*")
    self.assertEqual(asked, ["/api/counts"] * 2)
    self.assertEqual((pg.title(), pg.evaluate(self.LOOK)), (title, was))
    self.assertEqual(len(pg.errors), 2, pg.errors)  # (the browser's own: the two that failed)
    pg.errors.clear()
    held, gone = [], []
    pg.route("**/api/counts*", lambda r: held.append(r))
    pg.on("requestfailed", lambda r: gone.append(r.url))
    self.minute(pg, 3)
    self.assertEqual((len(held), len(gone), len(asked)), (3, 2, 5))  # (one that gets none: dropped before the next)
    pg.evaluate(self.HIDE, False)
    expect(pg.locator("#nact-builds")).to_have_text("▶ 1")
    old = {"activity": {"builds": {"running": 7}, "studies": {}}, "ended": {}}
    held[-1].fulfill(json=old)
    pg.wait_for_timeout(200)
    self.assertEqual(pg.title(), title)
    pg.unroute("**/api/counts*")
    pg.evaluate(self.HIDE, True)
    self.build_row("done", build)
    self.minute(pg)
    expect(pg).to_have_title("Configuration — Shipyard")  # (done: not counted)


class SidebarTest(PageTest):
  """The header's tabs and the lists of studies, machines and codes: landmarks with a name, the one open said (aria-current),
  one stop of the Tab key; one opened by keyboard: the focus on the heading of what it shows, by the mouse: in the list."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("demo2")
    sb.add_study("gone1")

  def item(self, pg, at):
    return pg.locator(f'.list a.item[href="#/{at}"]')

  def inside(self, pg, box):
    return pg.evaluate("box => document.querySelector(box).contains(document.activeElement)", box)

  def poll(self, pg):
    page_modules(pg)
    pg.evaluate("async () => { await shipyard.refresh(true); await shipyard.loadRun(); await shipyard.loadConfig(true); }")

  def test_landmarks(self):
    pg = self.open("#/runs/demo/runs", wait="#run-list a.item.on")
    expect(pg.locator('header nav[aria-label="Views"]')).to_have_count(1)
    for on, off in (("run", "builds"), ("config", "run"), ("builds", "config")):
      pg.locator(f"#nav-{on}").click()
      expect(pg.locator(f"#nav-{on}")).to_have_attribute("aria-current", "page")
      self.assertIsNone(pg.locator(f"#nav-{off}").get_attribute("aria-current"))
    for name, at, box in (("Studies", "runs/demo", "#run-list"), ("Configuration", "config/codes/demo", "#cfg-list")):
      pg = self.open(f"#/{at}", wait=f"{box} a.item.on")
      expect(pg.get_by_role("navigation", name=name, exact=True)).to_have_id(box[1:])
      expect(pg.locator(f"{box} [aria-current]")).to_have_count(1)
      expect(self.item(pg, at)).to_have_attribute("aria-current", "page")

  def test_study_by_keyboard(self):
    """Enter on a study: the focus on its heading (its data in, a poll: there still), Tab goes on in it; Escape: on the item."""
    pg = self.open("#/runs/demo/runs", wait="#run-view [data-rtab]")
    self.item(pg, "runs/demo").focus()
    pg.keyboard.press("ArrowDown")
    expect(self.item(pg, "runs/demo2")).to_be_focused()
    expect(pg.locator('#run-list a.item[href][tabindex="0"]')).to_have_count(1)
    pg.keyboard.press("Enter")
    expect(pg).to_have_url(re.compile("#/runs/demo2$"))
    head = pg.locator("#run-view h3").first
    expect(head).to_contain_text("demo2")
    expect(head).to_be_focused()
    pg.wait_for_selector("#run-view [data-rtab]")
    expect(head).to_be_focused()
    self.poll(pg)
    expect(head).to_be_focused()
    expect(self.item(pg, "runs/demo2")).to_have_attribute("aria-current", "page")
    pg.keyboard.press("Tab")
    self.assertTrue(self.inside(pg, "#run-view"))
    self.poll(pg)
    self.assertTrue(self.inside(pg, "#run-view"))
    self.item(pg, "runs/demo2").focus()
    pg.keyboard.press("Enter")  # (the one open already)
    expect(head).to_be_focused()
    pg.keyboard.press("Escape")
    expect(self.item(pg, "runs/demo2")).to_be_focused()

  def test_by_mouse(self):
    """A click: the focus stays in the list, on the item as drawn anew, with no frame; the arrows go on from there."""
    for at, to, after in (("runs/demo", "runs/demo2", "ArrowUp"), ("config/codes/demo", "config/machines/local", "ArrowDown")):
      pg = self.open(f"#/{at}", wait=".list a.item.on")
      self.item(pg, to).click()
      expect(self.item(pg, to)).to_have_attribute("aria-current", "page")
      pg.wait_for_selector("#run-view [data-rtab]" if "runs" in at else '#cfg-editor h3:has-text("local")')
      self.poll(pg)
      expect(self.item(pg, to)).to_be_focused()
      self.assertEqual(self.item(pg, to).evaluate("e => getComputedStyle(e).outlineStyle"), "none")
      pg.keyboard.press(after)
      self.assertEqual(pg.evaluate("document.activeElement.matches('.list a.item[href]:not(.on)')"), True)

  def test_config_by_keyboard(self):
    pg = self.open("#/config/codes/demo", wait="#cfg-editor .csteps")
    self.item(pg, "config/machines/local").focus()
    pg.keyboard.press("Enter")
    head = pg.locator("#cfg-editor h3").first
    expect(head).to_contain_text("local")
    expect(head).to_be_focused()
    expect(pg.locator("#cfg-list a.item.on")).to_have_attribute("aria-current", "page")
    pg.keyboard.press("Tab")
    self.assertTrue(self.inside(pg, "#cfg-editor"))

  def test_pick_refused(self):
    """Changes not saved, kept: the focus stays in the list, also after the next poll. One gone on from before its data
    came: the focus where it is."""
    pg = self.open("#/config/codes/demo", wait="#cfg-editor .csteps")
    pg.locator('#cfg-editor [data-f="description"]').fill("changed")
    self.item(pg, "config/machines/local").focus()
    pg.once("dialog", lambda d: d.dismiss())
    pg.keyboard.press("Enter")
    expect(pg).to_have_url(re.compile("#/config/codes/demo$"))
    self.poll(pg)
    expect(self.item(pg, "config/machines/local")).to_be_focused()

  def test_pick_overtaken(self):
    pg = self.open("#/config/codes/demo", wait="#cfg-editor .csteps")
    held = []
    pg.route("**/api/config", lambda r: held.append(r))
    self.item(pg, "config/machines/local").focus()
    pg.keyboard.press("Enter")
    expect(pg).to_have_url(re.compile("#/config/machines/local"))
    pg.locator("#nav-run").focus()
    pg.evaluate("history.back()")
    expect(pg).to_have_url(re.compile("#/config/codes/demo$"))
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or len(held) > 1, 10, msg="both loads asked for")
    for r in held:
      r.continue_()
    pg.unroute("**/api/config")
    expect(pg.locator("#cfg-editor h3").first).to_contain_text("demo")
    self.poll(pg)
    expect(pg.locator("#nav-run")).to_be_focused()

  def test_deleted(self):
    """A removed study under Deleted: a stop of its own, Enter opens its history."""
    self.sb.post("/api/study/gone1/delete", {})
    pg = self.open("#/runs", wait="#run-list details.cfgdel")
    pg.locator("#run-list details.cfgdel summary").focus()
    pg.keyboard.press("Enter")
    gone = pg.locator('#run-list [data-hdel][data-hkey*="gone1"]').first
    expect(gone).to_have_attribute("tabindex", "0")
    pg.keyboard.press("Tab")
    expect(gone).to_be_focused()
    pg.keyboard.press("Enter")
    expect(pg.locator("#vhist-dlg h4")).to_contain_text("gone1")


# What has no name a screen reader could say: its label, else its text (with a letter or a digit), else its title
UNNAMED = """() => [...document.querySelectorAll('button, [role=button], [role=tab], a[href]')].filter(e => e.checkVisibility()).filter(e => {
  const by = e.getAttribute('aria-labelledby'), l = by && document.getElementById(by), t = e.textContent.trim();
  return !/[A-Za-z0-9]/.test(e.getAttribute('aria-label') || (l && l.textContent) || (/[A-Za-z0-9]/.test(t) && t) || e.title || ''); }).map(e => e.outerHTML.slice(0, 160))"""


class NamesTest(PageTest):
  """Every button, tab and link has a name; each dialog the one of its heading, the focus back on what opened it."""

  @classmethod
  def prepare(cls, sb):
    d = sb.add_study("old", POINTS.format("old", "", "n = [1, 2]", "", STEP))
    rd = sb.tmp / "rd"
    rd.mkdir()
    for n in ("stdout", "made.txt"):
      (rd / n).write_text("hello\n")
    y = sb.yard()
    try:
      cls.run_id = sb.add_attempt(y, "old", "step=a_n=1", dir=str(rd))
    finally:
      y.db.close()
    changed(d)  # (outdated)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.build(cls)
    except BaseException:
      cls.tearDownClass()
      raise

  def named(self, pg, where):
    self.assertEqual(pg.evaluate(UNNAMED), [], f"no name: {where}")

  def dialog(self, pg, says):
    """The dialog open, by its name: that of its heading."""
    dl = pg.get_by_role("dialog", name=re.compile(says))
    expect(dl).to_be_visible()
    self.assertTrue(dl.evaluate("e => e.matches('dialog[open]') && e.getAttribute('aria-labelledby') === e.querySelector('h4').id"))
    self.named(pg, says)
    return dl

  def test_every_button_named(self):
    pg = self.open("", wait="#matrix td.cell")
    self.named(pg, "Builds")
    pg.locator('[data-mcompact="1"]').click()
    self.named(pg, "Builds, compact")
    for at, strip in (("#demo@local%25default", "#detail [data-tab]"), ("#/runs/old", "#run-view [data-rtab]"),
                      ("#/runs/old/settings", "#study-form .stabs [data-sftab]"), ("#/config/codes/demo", "#cfg-editor .csteps [data-cstep]"),
                      ("#/config/codes/demo", "#cfg-editor [data-ctab]"), ("#/config/machines/local", "#cfg-editor .csteps [data-cstep]")):
      pg = self.open(at, wait=strip)
      tabs = pg.locator(strip)
      for i in range(tabs.count()):
        tabs.nth(i).click()
        expect(tabs.nth(i)).to_have_attribute("aria-selected", "true")
        pg.wait_for_timeout(150)  # (what comes after it)
        self.named(pg, f"{at} {strip} {i}")

  def test_clean(self):
    """Clean's dialog: Escape closes it alone, the focus on its button again."""
    pg = self.open("#demo@local%25default", wait="#detail [data-do=clean]")
    b = pg.locator("#detail [data-do=clean]")
    expect(b).to_be_enabled()  # (disabled while its build loads: no focus then, Enter would do nothing)
    b.focus()
    expect(b).to_be_focused()
    pg.keyboard.press("Enter")
    self.dialog(pg, "^Clean demo@local")
    pg.keyboard.press("Escape")
    expect(pg.locator("dialog")).to_have_count(0)
    expect(pg.locator("#detail .detail")).to_be_visible()
    expect(b).to_be_focused()

  def test_opener_drawn_anew(self):
    """What opened it drawn anew while it is open: the focus on that as it is now. One opened in another, in its place:
    on what opened the first."""
    pg = self.open(f"#/run/{self.run_id}", wait='#run-view [data-attact="accept"]')
    page_modules(pg)
    b = pg.locator('#run-view [data-attact="accept"]')
    for inner in (False, True):
      b.focus()
      pg.keyboard.press("Enter")
      dl = self.dialog(pg, "^Accept as current")
      if inner:
        dl.locator("[data-paclose]").focus()
        pg.evaluate("void shipyard.openDialog('<h4>Another</h4><button>OK</button>', {id: 'acc-dlg'})")
        self.dialog(pg, "^Another")
        expect(pg.locator("dialog")).to_have_count(1)
      b.evaluate("e => { e.replaceWith(e.cloneNode(true)); }")
      pg.keyboard.press("Escape")
      expect(pg.locator("dialog")).to_have_count(0)
      expect(b).to_be_focused()

  def test_dialogs_named(self):
    """The dialogs of a study, of its data points and of the tab Verify, a version's, each by its heading."""
    pg = self.open("#/runs/old/points", wait="#run-view i.q.s-outdated")
    def closed():
      pg.keyboard.press("Escape")
      expect(pg.locator("dialog")).to_have_count(0)
    pg.locator("#run-view [data-ptall]").check()
    for sel, says in (('[data-ptact="delete"]', "^Delete 1 attempt"), ('[data-ptact="never"]', r"^Never run \d+ data point")):
      b = pg.locator(f"#run-view {sel}").first
      b.focus()
      pg.keyboard.press("Enter")
      self.dialog(pg, says)
      closed()
      expect(b).to_be_focused()
    pg.locator('#run-view [data-ptact="collect"]').first.click()
    dl = self.dialog(pg, "Run of the 2 chosen")
    expect(dl.locator("[data-pcgo]")).to_be_enabled()
    dl.locator("[data-pcgo]").click()
    self.dialog(pg, "^Not verified")
    closed()
    pg.locator('#run-view [data-rtab="verify"]').click()
    pg.locator("#run-view [data-vshow]").first.click()
    self.dialog(pg, "local")


class EditorKeysTest(PageTest):
  """Tab in a code editor indents; after Escape (said on it) it goes to the next field, once."""

  def keys(self, pg, sel, mark):
    """Tab, Escape, Tab, back, Tab in the editor sel; mark: what is marked after Escape."""
    ta, at, tabout = pg.locator(sel), pg.evaluate("location.hash"), pg.locator(".tabout")
    expect(ta).to_have_attribute("aria-describedby", "ced-keys")
    self.assertIn("Escape", pg.locator("#ced-keys").text_content())
    ta.evaluate("e => { e.focus(); e.setSelectionRange(0, 0); }")
    text = ta.input_value()
    pg.keyboard.press("Tab")
    expect(ta).to_be_focused()
    self.assertEqual(ta.input_value(), "  " + text)
    pg.keyboard.press("Escape")
    expect(tabout).to_have_count(1)
    expect(pg.locator(mark)).to_have_count(1)
    expect(ta).to_be_focused()
    pg.keyboard.press("ArrowRight")  # (another key: it indents again)
    expect(tabout).to_have_count(0)
    pg.keyboard.press("Escape")
    pg.keyboard.press("Tab")
    expect(ta).not_to_be_focused()
    expect(tabout).to_have_count(0)
    self.assertEqual(ta.input_value(), "  " + text)
    ta.focus()
    pg.keyboard.press("Escape")
    pg.keyboard.press("Shift+Tab")  # (backwards: as ever)
    expect(ta).not_to_be_focused()
    pg.keyboard.press("Tab")
    expect(ta).to_be_focused()
    expect(tabout).to_have_count(0)
    pg.keyboard.press("Tab")  # (the Escape of before is forgotten)
    expect(ta).to_be_focused()
    self.assertEqual(len(ta.input_value()), len(text) + 4)
    self.assertEqual(pg.evaluate("location.hash"), at)

  def test_code_editor(self):
    pg = self.open("#/config/codes/demo/toml", wait="#cfg-raw.ced-ta")
    self.keys(pg, "#cfg-raw", ".ced.tabout")
    # (what it says: in sight also in one scrolled, and over none of its height)
    pg.evaluate("""() => { const t = document.querySelector('#cfg-raw'); t.value = 'x = 1\\n'.repeat(200); t.dispatchEvent(new Event('input', {bubbles: true})); }""")
    w = pg.locator(".ced:has(#cfg-raw)")
    w.evaluate("e => { e.scrollTop = 500; }")
    high = w.evaluate("e => e.scrollHeight")
    pg.keyboard.press("Escape")
    expect(pg.locator(".ced.tabout")).to_have_count(1)
    self.assertEqual(w.evaluate("e => getComputedStyle(e, '::before').position"), "sticky")
    self.assertEqual(w.evaluate("e => e.scrollHeight"), high)

  def test_patch_editor(self):
    pg = self.open("#/runs/demo/settings", wait="#study-form .stabs [data-sftab='build']")
    pg.locator("#study-form .stabs [data-sftab='build']").click()
    pg.locator('[data-bblock="patches"] > summary').click()  # (tab Build, its block Patches: closed without edits)
    pg.locator("#pt-list [data-ptopen]").first.click()
    expect(pg.locator("#pt-text")).to_be_focused()
    self.keys(pg, "#pt-text", "#pt-text.tabout")


# The labels of fields that are not those of one: label[for] names a control beside it, its id there once; one without
# names the group beside it
UNTIED = """root => [...document.querySelectorAll(root + ' label[for], ' + root + ' .fields > label, ' + root + ' .bsf > label')].filter(l => {
  const on = l.htmlFor ? document.querySelectorAll('#' + CSS.escape(l.htmlFor)) : [], box = l.nextElementSibling;
  return l.htmlFor ? on.length !== 1 || !box.contains(on[0]) || !on[0].matches('input, textarea, select')
    : !l.id || box.getAttribute('role') !== 'group' || box.getAttribute('aria-labelledby') !== l.id; }).map(l => l.outerHTML.slice(0, 160))"""


class LabelsTest(PageTest):
  """A field's label is its own: a click on it goes there, a screen reader says it; that of several boxes their group's."""

  @classmethod
  def prepare(cls, sb):
    sb.write("codes/lib.toml", f"""\
      [codes.lib]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      [codes.lib.cmake]
      c_flags = ["-O2"]
      [codes.lib.variants.debug]
      build_type = "Debug"
      [codes.lib.variants.debug.cmake]
      c_flags = ["-g"]
      options = {{ A = true }}
      """)

  def tied(self, pg, root, least):
    self.assertEqual(pg.evaluate(UNTIED, root), [])
    self.assertGreaterEqual(pg.locator(f"{root} label[for]").count(), least)

  def test_config(self):
    for at in ("codes/demo", "codes/lib", "machines/local", "codes/_new"):
      pg = self.open(f"#/config/{at}", wait="#cfg-editor .fields")
      self.tied(pg, "#cfg-editor", 8)
    pg = self.open("#/config/codes/demo", wait="#cfg-editor .fields")
    for key, text in (("path", "path"), ("title", "title"), ("description", "description")):
      f = pg.locator("#cfg-editor").get_by_label(text, exact=True).first
      expect(f).to_have_attribute("data-f", key)
      pg.locator("#cfg-editor label:visible", has_text=re.compile(f"^{text}$")).first.click()
      expect(f).to_be_focused()

  def test_reset_box(self):
    """The flags of a variant: the label of the field, not of its box "reset"."""
    pg = self.open("#/config/codes/lib", wait="#cfg-editor .fields")
    v = pg.locator('#cfg-editor [data-layer="variants"]')
    f = v.locator('[data-c="c_flags"]')
    self.assertIsNotNone(f.get_attribute("id"))
    self.assertEqual(v.locator('.bsf[data-k="c_flags"] > label').get_attribute("for"), f.get_attribute("id"))
    expect(v.locator('.bsf[data-k="c_flags"] [data-creset]')).to_have_count(1)
    self.assertEqual(v.locator('[data-sys="cmake"] .bsf[data-k="options"] > label').get_attribute("for"), v.locator('[data-sys="cmake"] [data-c="options"]').get_attribute("id"))

  def test_study(self):
    self.tied(self.open("#/runs/+new", wait="#study-form .fields"), "#study-form", 8)
    pg = self.open("#/runs/demo/settings", wait="#study-form .fields")
    page_modules(pg)
    self.tied(pg, "#study-form", 8)
    f = pg.locator("#study-form").get_by_label("name", exact=True).and_(pg.locator("[data-s]"))  # (not a step's, on Steps)
    expect(f).to_have_attribute("data-s", "title")
    # (its id another each time the form is drawn: found again all the same, its caret too)
    f.fill("Some title")
    f.evaluate("e => e.setSelectionRange(4, 4)")
    was = f.get_attribute("id")
    pg.evaluate("() => { shipyard.app.runForm = shipyard.readStudyForm(); shipyard.renderRunInnerKeep(); }")
    expect(f).to_be_focused()
    self.assertNotEqual(f.get_attribute("id"), was)
    self.assertEqual(f.evaluate("e => e.selectionStart"), 4)

  def test_markdown_tabs(self):
    """A description's tabs text and preview: a strip named by its field, one stop of the Tab key, the arrows between
    them; the label still the textarea's."""
    for at, root in (("#/config/codes/demo", "#cfg-editor"), ("#/runs/demo/settings", "#study-form")):
      pg = self.open(at, wait=f"{root} .fields")
      strip = pg.locator(f'{root} .mdf [role="tablist"]').first
      expect(strip).to_have_attribute("aria-label", "description: Markdown")
      expect(strip.locator('[role="tab"]')).to_have_count(2)
      self.assertEqual(strip.locator('[role="tab"][tabindex="0"]').count(), 1)
      f = pg.locator(root).get_by_label("description", exact=True)
      self.assertEqual(f.evaluate("e => e.tagName"), "TEXTAREA")
      strip.locator('[data-mdtab="text"]').focus()
      pg.keyboard.press("ArrowRight")
      t = strip.locator('[data-mdtab="preview"]')
      expect(t).to_be_focused()
      expect(t).to_have_attribute("aria-selected", "true")
      expect(t).to_have_attribute("tabindex", "0")
      expect(f).to_be_hidden()
      pg.keyboard.press("Home")
      expect(f).to_be_visible()

  def test_boxes_of_runs(self):
    """Each box of a data point, an attempt or a build by what it is of."""
    y = self.sb.yard()
    try:
      for n in (1, 2):
        self.sb.add_attempt(y, "demo", f"step=demo_n={n}")
    finally:
      y.db.close()
    for at, box in (("/points", "data-ptrow"), ("/builds", "data-bsel"), ("/process", "data-ppin")):
      pg = self.open(f"#/runs/demo{at}", wait=f"#run-view input[{box}]")
      self.boxes(pg.locator(f"#run-view input[{box}]"), {"data-ptrow": "^choose step=demo_n=", "data-bsel": "^build demo:default on ", "data-ppin": r"^attempt \d+: "}[box])

  def boxes(self, loc, says):
    expect(loc.first).to_be_visible()
    names = loc.evaluate_all("es => es.map(e => e.getAttribute('aria-label') || '')")
    self.assertEqual(len(set(names)), len(names))
    for n in names:
      self.assertRegex(n, says)

  def test_combo(self):
    """The list of a combo box: its options, the one chosen said as the arrows go through them; closed: none."""
    pg = self.open("#/config/codes/lib", wait="#cfg-editor .fields")
    pg.locator('#cfg-editor .csteps [data-cstep="variants"]').click()
    v = pg.locator('#cfg-editor [data-layer="variants"]')
    v.locator("[data-subtog]").first.click()
    f, other = v.locator('[data-f="build_type"]'), v.locator('[data-f="branch"]')
    fid, on = f.get_attribute("id"), lambda: f.get_attribute("aria-activedescendant")
    expect(f).to_have_attribute("aria-controls", fid + "-pop")
    expect(pg.locator(f"[id='{fid}-pop'][role=listbox]")).to_have_count(1)
    f.fill("")
    seen = []
    for _ in range(2):
      pg.keyboard.press("ArrowDown")
      pg.keyboard.press("ArrowDown")
      expect(f).to_have_attribute("aria-expanded", "true")
      expect(pg.locator(f"[id='{fid}-pop'] [role=option][aria-selected=true]")).to_have_attribute("id", on())
      seen.append(on())
    self.assertNotEqual(*seen)
    # (another's opened: that of the first is closed)
    pg.locator(f"[data-combo-btn='{other.get_attribute('id')}']").click()
    expect(other).to_have_attribute("aria-expanded", "true")
    expect(f).to_have_attribute("aria-expanded", "false")
    self.assertIsNone(on())
    expect(pg.locator(".combo-pop:visible")).to_have_count(1)
    pg.keyboard.press("ArrowDown")
    pg.keyboard.press("Escape")
    expect(other).to_have_attribute("aria-expanded", "false")
    self.assertIsNone(other.get_attribute("aria-activedescendant"))


class SortTest(PageTest):
  """A table's headers by keyboard: Enter and space sort by one, the order said (aria-sort)."""
  study = False
  viewport = {"width": 1200, "height": 400}  # (low: the page scrolls)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.old, cls.new = (cls.build(cls)[0]["id"] for _ in range(2))
    except BaseException:
      cls.tearDownClass()
      raise

  def recent(self):
    pg = self.open("", wait="#recent tr[data-id]")
    expect(pg.locator("#recent tr[data-id]")).to_have_count(2)
    return pg, pg.locator("#recent th", has_text="#")

  def sorted(self, pg, way, first):
    """The header '#': this way, the only one; the build that comes first."""
    expect(pg.locator("#recent tr[data-id]").first).to_have_attribute("data-id", str(first))
    self.assertEqual(pg.evaluate("[...document.querySelectorAll('#recent th')].map(t => [t.getAttribute('aria-sort'), t.className, t.tabIndex])")[:2],
                     [[way, "sortable" + {"ascending": " sort-asc", "descending": " sort-desc", None: ""}[way], 0], [None, "sortable", 0]])

  def test_by_keyboard(self):
    """Enter: up, again: down, space: as it came; the page stays where it is, also with the key held down."""
    pg, th = self.recent()
    self.sorted(pg, None, self.new)
    th.focus()
    y = pg.evaluate("document.body.style.paddingBottom = '900px', scrollY")
    for key, way, first in (("Enter", "ascending", self.old), ("Enter", "descending", self.new), (" ", None, self.new)):
      pg.keyboard.press(key)
      self.sorted(pg, way, first)
      expect(th).to_be_focused()
    for _ in range(3):  # (held down: once)
      pg.keyboard.down(" ")
    pg.keyboard.up(" ")
    self.sorted(pg, "ascending", self.old)
    td = pg.locator("#recent tr[data-id] td").first  # (what else is clicked: the same)
    td.evaluate("e => { e.tabIndex = 0; e.onclick = ev => { ev.stopPropagation(); e.dataset.n = (+e.dataset.n || 0) + 1; }; e.focus(); }")
    y2 = pg.evaluate("scrollY")
    for _ in range(3):
      pg.keyboard.down(" ")
    pg.keyboard.up(" ")
    expect(td).to_have_attribute("data-n", "1")
    pg.wait_for_timeout(300)  # (a scroll, by now)
    self.assertEqual(pg.evaluate("scrollY"), y2)
    self.assertEqual(y2, y)

  def test_kept(self):
    """The order kept in this browser: said after a reload too."""
    pg, th = self.recent()
    th.focus()
    pg.keyboard.press("Enter")
    self.sorted(pg, "ascending", self.old)
    pg.reload()
    expect(pg.locator("#recent tr[data-id]")).to_have_count(2)
    self.sorted(pg, "ascending", self.old)


class PointHeadsTest(PageTest):
  """The points' table of a study's What varies: its heads are buttons, Enter and space sort by one, the order said on its
  head (aria-sort), the focus stays; the filter has a name, what it leaves is said (a live status)."""

  def test_heads(self):
    pg = self.open("#/runs/demo/settings", wait="#study-form .stabs [data-sftab]")
    pg.locator('#study-form .stabs [data-sftab="varies"]').click()
    pts = pg.locator("#sf-points")
    b = pts.get_by_role("button", name="{n}", exact=True)
    th = pts.locator("th", has=pg.get_by_role("button", name="{n}", exact=True))
    expect(th).not_to_have_attribute("aria-sort", re.compile("."))
    b.focus()
    for key, way, first in (("Enter", "ascending", "1"), (" ", "descending", "2"), ("Enter", None, "1")):
      pg.keyboard.press(key)
      if way:
        expect(th).to_have_attribute("aria-sort", way)
      else:
        expect(th).not_to_have_attribute("aria-sort", re.compile("."))
      expect(pts.locator("table tr:has(td) td:nth-child(2)").first).to_have_text(first)  # (after the step)
      expect(b).to_be_focused()
    self.assertEqual(pts.locator("th[aria-sort]").count(), 0)
    q = pts.get_by_label("filter the points")
    st = pts.get_by_role("status")
    expect(st).to_have_attribute("aria-live", "polite")
    expect(st).to_have_text("2 points")
    q.fill("n=2")
    expect(st).to_have_text("1 of 2 points")
    self.assertEqual(pg.evaluate(UNNAMED), [])


class MotionTest(PageTest):
  """Where the system asks for less motion: nothing pulses, slides or scrolls smoothly; what is under way still shown."""
  study = False
  MOVES = """() => { const b = document.querySelector('#check-remotes'), d = document.querySelector('#detail');
    b.classList.add('busy');
    d.insertAdjacentHTML('beforeend', `<div id="mt"><div class="pbar busy"><div></div></div><span class="pulse">…</span>
      <button><span class="sm run">●</span></button><div class="pbar"><div></div></div><p class="flash">…</p></div>`);
    const of = e => getComputedStyle(e), q = s => of(d.querySelector('#mt ' + s)), bar = d.querySelector('#mt .pbar.busy');
    return {busy: of(b).animationName, bar: q('.pbar.busy > div').animationName, pulse: q('.pulse').animationName, run: q('.sm.run').animationName,
      whole: bar.firstChild.offsetWidth === bar.offsetWidth, faded: [of(b), q('.pulse'), q('.pbar.busy > div')].every(s => +s.opacity < 1),
      turns: q('.pbar:not(.busy) > div').transitionDuration, flash: q('.flash').animationName}; }"""

  def test_less(self):
    pg = self.open("#/builds", setup=lambda p: p.emulate_media(reduced_motion="reduce"))
    self.assertEqual(pg.evaluate(self.MOVES), {"busy": "none", "bar": "none", "pulse": "none", "run": "none", "whole": True, "faded": True,
                                               "turns": "0s", "flash": "flash"})

  def test_as_usual(self):
    pg = self.open("#/builds", setup=lambda p: p.emulate_media(reduced_motion="no-preference"))
    got = pg.evaluate(self.MOVES)
    self.assertEqual([got[k] for k in ("busy", "bar", "pulse", "run", "whole", "turns", "flash")],
                     ["skel", "pbusy", "skel", "skel", False, "0.6s", "flash"])

  def test_commands_drawer(self):
    """Its jumps, to a placeholder's row and to the block a setting is from: at once, or smooth."""
    for media, way in (("reduce", "auto"), ("no-preference", "smooth")):
      with self.subTest(media=media):
        pg = self.open("#/config/codes/demo", wait="#cfg-editor [data-cmd-open]", setup=lambda p: p.emulate_media(reduced_motion=media))
        pg.evaluate("""() => { window.went = []; const was = Element.prototype.scrollIntoView;
          Element.prototype.scrollIntoView = function (o) { if (o && o.behavior) went.push(o.behavior); return was.call(this, o); }; }""")
        pg.locator("#cfg-editor [data-cmd-open]").click()
        for at in (".xpl [data-xph]", "[data-xref]"):
          pg.evaluate("went.length = 0")
          pg.locator(f"#cmdpanel {at}").locator("visible=true").first.click()
          pg.wait_for_function("went.length > 0")
          self.assertEqual(set(pg.evaluate("went")), {way}, at)
