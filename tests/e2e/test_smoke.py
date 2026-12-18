"""The page loads and every view and settings tab opens without a JavaScript error, and none shows 'undefined',
'[object Object]' or 'NaN'; each also reached by its route (the URL). A close button (✕), and every other button that
is only an icon, has a name. Off Builds the state asked for is the light one."""

import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules, patched


JUNK = re.compile(r"\bundefined\b|\[object Object\]|\bNaN\b")  # (a value the page did not have, written as text)


class SmokeTest(PageTest):
  def assertNoJunk(self, pg, where):
    """The text shown (innerText: what is visible) has no value the page did not have."""
    text = pg.evaluate("document.body.innerText")
    self.assertEqual([text[max(0, m.start() - 60):m.end() + 20] for m in JUNK.finditer(text)], [], f"{where}: junk in the text")

  def assertClosesNamed(self, pg, where, n=1):
    """Every visible button that is only the ✕ icon: named Close, or Close and what (the run's: Close the run; at least n of them)."""
    names = pg.evaluate("""[...document.querySelectorAll('button')].filter(b => b.querySelector('.nic-x') && !b.textContent.trim() && b.checkVisibility())
      .map(b => b.getAttribute('aria-label'))""")
    self.assertGreaterEqual(len(names), n, f"{where}: its ✕")
    self.assertEqual([x for x in names if x != "Close" and not (x or "").startswith("Close ")], [], f"{where}: a ✕ named otherwise")

  def assertButtonsNamed(self, pg, where):
    """Every button without a text (only an icon) has a name: an aria-label or a title."""
    self.assertEqual(pg.evaluate("""[...document.querySelectorAll('button')].filter(b => !b.textContent.trim()
      && !(b.getAttribute('aria-label') || b.title).trim()).map(b => b.outerHTML.slice(0, 200))"""), [], f"{where}: a button without a name")

  def assertTabs(self, pg, where, *strips):
    """The strips of tabs (by what their tabs carry) are there; each strip shown has a name, its tabs are buttons, one
    of them on (or none: the parts of a log loading), and Tab stops at that one alone. The chips are buttons that say
    whether they are on; no link without a target is left in them, nor in the matrix's cells."""
    out = pg.evaluate("""() => {
      const bad = [], seen = new Set();
      for (const s of document.querySelectorAll('[role=tablist]')) if (s.checkVisibility()) {
        const ts = [...s.querySelectorAll('[role=tab]')], on = ts.filter(t => t.getAttribute('aria-selected') === 'true'), stop = ts.filter(t => t.tabIndex === 0);
        for (const k of Object.keys(ts[0].dataset)) seen.add('data-' + k);
        if (!s.getAttribute('aria-label') || ts.some(t => t.tagName !== 'BUTTON' || !t.hasAttribute('tabindex')) || on.length > 1 || stop.length !== 1
            || (on.length && (on[0] !== stop[0] || !on[0].classList.contains('on')))) bad.push(s.outerHTML.slice(0, 300));
      }
      for (const c of document.querySelectorAll('.mbar .chip')) if (c.tagName !== 'BUTTON' || (c.dataset.mclear === undefined && !c.hasAttribute('aria-pressed'))) bad.push(c.outerHTML);
      for (const a of document.querySelectorAll(':is(.tabs, .seg, .mbar, #matrix td.cell) a:not([href])')) bad.push(a.outerHTML);
      return {bad, seen: [...seen]}; }""")
    self.assertEqual(out["bad"], [], f"{where}: tabs by keyboard")
    self.assertEqual(set(strips) - set(out["seen"]), set(), f"{where}: its tabs")

  def assertNoStraySub(self, pg, where):
    """.sub is a config block (a box): none elsewhere."""
    self.assertEqual(pg.evaluate("document.querySelectorAll('.sub').length"), pg.evaluate("document.querySelectorAll('#cfg-editor .sub').length"),
                     f"{where}: a .sub outside the config editor")

  def test_builds_view(self):
    pg = self.open("")
    expect(pg.locator("#v-builds")).to_be_visible()
    expect(pg.locator("#v-builds")).to_contain_text("demo")
    self.assertNoJunk(pg, "builds")
    expect(pg.locator("#build-stale")).not_to_have_class(re.compile(r"\bprimary\b"))  # (nothing stale)
    self.assertNoStraySub(pg, "builds")
    self.assertTabs(pg, "builds", "data-mrows", "data-mcompact")
    self.assertEqual(pg.evaluate("[...document.querySelectorAll('nav a')].map(a => a.getAttribute('aria-current'))"), [None, "page", None, None])
    pg.locator("#matrix td.cell").first.click()
    expect(pg.locator("#detail h3")).to_be_visible()
    self.assertTabs(pg, "a cell", "data-tab")
    self.assertNoJunk(pg, "a cell")
    self.assertClosesNamed(pg, "a cell")
    self.assertButtonsNamed(pg, "a cell")

  def test_activity_view(self):
    """The start page: Activity, its parts, the filter's chips buttons that say whether they are on."""
    pg = self.open_start()
    expect(pg.locator("#v-activity")).to_be_visible()
    expect(pg.locator("#v-builds")).to_be_hidden()
    expect(pg.locator("#act-log-body li.ev").first).to_be_visible()  # (the versions of before, written when the log began)
    self.assertNoJunk(pg, "activity")
    self.assertNoStraySub(pg, "activity")
    self.assertButtonsNamed(pg, "activity")
    self.assertTabs(pg, "activity")
    self.assertEqual(pg.evaluate("[...document.querySelectorAll('nav a')].map(a => a.getAttribute('aria-current'))"), ["page", None, None, None])
    expect(pg).to_have_title("Activity — Shipyard")
    for h in ("#/activity?study=demo", "#/activity?who=you", "#/activity?machine=local", "#/activity?code=demo&who=shipyard"):
      with self.subTest(route=h):
        pg.evaluate(f"location.hash = {h!r}")
        expect(pg.locator("#act-log-body .pulse")).to_have_count(0)
        self.assertNoJunk(pg, h)

  def test_config_views(self):
    for h, text in (("#/config", "local"), ("#/config/machines/local", "local"), ("#/config/codes/demo", "demo"),
                    ("#/config/codes/_new", "New code"), ("#/config/machines/_new", "New machine")):
      with self.subTest(view=h):
        pg = self.open(h)
        expect(pg.locator("#v-config")).to_be_visible()
        expect(pg.locator("#v-config")).to_contain_text(text)
        self.assertNoJunk(pg, h)
        self.assertButtonsNamed(pg, h)
        for kind in ("machines", "codes"):  # (as Studies' + New)
          expect(pg.locator(f'#cfg-list [data-cfg-new="{kind}"]')).to_have_text("+ New")
        if h.endswith("/demo"):
          pg.locator("[data-cmd-open]").click()
          expect(pg.locator("#cmdpanel")).to_be_visible()
          self.assertClosesNamed(pg, "the Commands drawer")

  def test_header_in_every_view(self):
    """The configuration's file in the header of a view opened directly (Builds never shown), whole in its title;
    the sandbox serves with --no-token: its chip."""
    st = self.sb.get("/api/state")
    self.assertEqual((st["token"], st["public"]), (False, False))
    for h in ("#/runs/demo", "#/config", "", "#/activity"):
      with self.subTest(view=h):
        pg = self.open(h)
        expect(pg.locator("#cfg")).to_contain_text(str(self.sb.config))  # (not under the sandbox's home: no ~)
        expect(pg.locator("#cfg")).to_have_attribute("title", str(self.sb.config))
        expect(pg.locator("#notoken")).to_be_visible()
        expect(pg.locator("#notoken")).to_contain_text("no token")
        self.assertNotIn("all interfaces", pg.locator("#notoken").inner_text())

  def test_study_settings_tabs_change_nothing(self):
    """Each settings tab of the study opens; opening them leaves the form unchanged (nothing to save)."""
    pg = self.open("#/runs/demo/runs")
    expect(pg.locator("#v-run")).to_be_visible()
    expect(pg.locator("#run-view h3")).to_contain_text("demo")
    for t in ("runs", "builds", "process", "plot", "results"):
      with self.subTest(rtab=t):
        pg.locator(f'[data-rtab="{t}"]').first.click()
        expect(pg.locator(f'[data-rtab="{t}"]').first).to_have_class(re.compile(r"\bon\b"))
        expect(pg.locator("#run-view .pulse")).to_have_count(0)
        self.assertNoJunk(pg, t)
        self.assertButtonsNamed(pg, t)
    pg.locator('[data-rtab="settings"]').first.click()
    pg.wait_for_selector("[data-sftab]")
    tabs = pg.evaluate("[...new Set([...document.querySelectorAll('[data-sftab]')].map(e => e.dataset.sftab))]")
    self.assertGreater(len(tabs), 2, tabs)
    for t in tabs:
      with self.subTest(tab=t):
        tab = pg.locator(f'.stabs [data-sftab="{t}"]')
        tab.click()
        expect(tab).to_have_class(re.compile(r"\bon\b"))
        self.assertNoJunk(pg, f"settings: {t}")
        self.assertButtonsNamed(pg, f"settings: {t}")
    page_modules(pg)
    self.assertEqual(pg.evaluate("shipyard.formChanges(shipyard.readStudyForm()).map(c => c[0])"), [])

  def test_every_tab_by_its_route(self):
    """Each tab of a cell, of the study, of its settings and of a machine's and a code's editor, by its route (typed
    in: the view as the URL says, no error)."""
    self.every_tab(self.open(""))

  def test_every_tab_in_the_dark(self):
    """The same with the dark theme chosen."""
    pg = self.open("", setup=lambda p: p.add_init_script("localStorage.setItem('shipyard.theme', 'dark')"))
    self.every_tab(pg)
    self.assertEqual(pg.evaluate("[document.documentElement.dataset.theme, getComputedStyle(document.body).backgroundColor]"), ["dark", "rgb(22, 22, 24)"])

  def every_tab(self, pg):
    page_modules(pg)
    routes = [(f"#demo@local%25default?tab={t}", f'#detail [data-tab="{t}"].on') for t in ("env", "configure", "why", "warn", "fp", "next")]
    routes += [(f"#/runs/demo/{t}", f'[data-rtab="{t}"].on') for t in ("builds", "process", "plot", "results")]
    routes += [(f"#/runs/demo/settings/{t}", f'#study-form .stabs [data-sftab="{t}"].on')
               for t in ("where", "varies", "repeats", "build", "files", "script", "preview", "outputs", "summary")]
    routes += [(f"#/config/machines/local/{t}", f'#cfg-editor .csteps [data-cstep="{t}"].on') for t in ("builds", "envs", "run", "runenvs", "summary")]
    routes += [(f"#/config/codes/demo/{t}", f'#cfg-editor .csteps [data-cstep="{t}"].on')
               for t in ("where", "env", "build", "tunnel", "by", "on", "variants", "run", "summary")]
    routes += [(f"#/config/{k}/{t}", f'#cfg-editor [data-ctab="{t}"].on') for k in ("machines/local", "codes/demo") for t in ("toml", "history")]
    routes += [("#/config/machines/local/test", '#cfg-editor [data-ctab="test"].on')]
    routes += [("#/config/cleanup", "#cfg-cleanup"), ("#/config/cleanup?machine=local", "#cfg-cleanup")]
    routes += [("#/config/machines/_new", '#cfg-editor [data-cstep="machine"].on')]  # (a new study: test_study_form, its preview refused)
    for h, shown in routes:
      with self.subTest(route=h):
        pg.evaluate(f"location.hash = {h!r}")
        pg.wait_for_selector(shown)
        self.assertEqual(pg.evaluate("location.hash"), h)
        expect(pg.locator("#run-view .pulse, #detail .pulse")).to_have_count(0)
        self.assertNoJunk(pg, h)
        self.assertNoStraySub(pg, h)
        self.assertButtonsNamed(pg, h)
        self.assertTabs(pg, h, *re.findall(r"\[(data-\w+)", shown)[:1])
    self.assertEqual(pg.errors, [])


class LightStateTest(PageTest):
  """The page asks for a light /api/state (no matrix, no builds); for /api/matrix on Builds, off it only once a build was
  added or ended or the configuration changed."""

  def open_asking(self, hash_, **kw):
    """The page and the URLs of /api/state and /api/matrix it asks for."""
    urls = []
    pg = self.open(hash_, setup=lambda p: p.on("request", lambda r: re.search("/api/(state|matrix)", r.url) and urls.append(r.url)), **kw)
    page_modules(pg)
    pg.wait_for_function("() => shipyard.state && shipyard.state.rows")
    return pg, urls

  def refresh(self, pg, urls):
    """A refresh as an event starts it: the URLs asked for from then on."""
    n = len(urls)
    with pg.expect_response(re.compile("/api/state")):
      pg.evaluate("shipyard.refreshSoon()")
    return urls[n:]

  def test_light_off_builds(self):
    pg, urls = self.open_asking("#/runs/demo/runs")
    expect(pg.locator("#run-view h3")).to_contain_text("demo")
    self.refresh(pg, urls)
    self.refresh(pg, urls)
    self.assertGreaterEqual(len(urls), 4)
    self.assertEqual(["light=1" in u for u in urls], [True, False] + [True] * (len(urls) - 2), urls)
    self.assertEqual(pg.evaluate("[shipyard.state.rows.length, shipyard.state.titles.codes.demo]"), [1, "demo"])  # (the last rows kept)
    expect(pg.locator("#cfg")).to_contain_text(str(self.sb.config))
    n = len(urls)
    with pg.expect_request(re.compile(r"/api/matrix\?")):
      pg.locator("#nav-builds").click()
    expect(pg.locator('#matrix td.cell[data-code="demo"]')).to_have_count(1)
    self.assertTrue([u for u in urls[n:] if "/api/matrix" in u])

  def test_whole_once_something_changed(self):
    """A build that ends while a study is shown: counted in the tab Builds (the matrix fetched for it), then light
    again; marked as unread on Builds it is counted on the others too; a code renamed: the matrix as it is now."""
    pg, urls = self.open_asking("#/runs/demo/runs")
    ok = pg.locator("#nact-builds .ok")
    expect(ok).to_have_count(0)
    bid = self.build()[0]["id"]
    expect(ok).to_have_text("✓ 1")
    self.assertEqual(pg.evaluate("shipyard.state.builds[0].id"), bid)
    pg.wait_for_function("() => shipyard.state.builds[0].state === 'done'")
    self.assertTrue(any("light=1" not in u for u in urls[2:]))
    self.sb.wait_for(lambda: all("light=1" in u for u in self.refresh(pg, urls)), msg="light again")
    pg.locator("#nav-builds").click()
    cell = pg.locator('#matrix td.cell[data-code="demo"]')
    cell.locator(".badge").click()
    expect(ok).to_have_count(0)
    pg.locator('#detail [data-do="unread"]').click()
    expect(ok).to_have_text("✓ 1")
    pg.locator("#nav-run").click()
    expect(pg.locator("#v-run")).to_be_visible()
    self.assertEqual([u for u in self.refresh(pg, urls) if "light=1" not in u], [])
    expect(ok).to_have_text("✓ 1")
    f = self.sb.cfg_dir / "codes/demo.toml"
    was = f.read_text()
    try:
      f.write_text(was.replace("[codes.demo]", "[codes.demo]\ntitle = \"Demo two\"\ndescription = \"changed\"", 1))
      pg.evaluate("shipyard.refreshSoon()")
      pg.wait_for_function("() => shipyard.state.rows[0].description === 'changed'")
      self.assertEqual(pg.evaluate("shipyard.state.titles.codes.demo"), "Demo two")
    finally:
      f.write_text(was)

  def test_builds_opened_while_a_light_one_is_under_way(self):
    """Its answer comes once Builds is shown: the matrix is asked for after it, not drawn with the rows kept."""
    pg, urls = self.open_asking("#/runs/demo/runs")
    held = []
    pg.route("**/api/state?*light=1*", lambda r: held.append(r))
    pg.evaluate("() => { shipyard.refresh(true).then(() => { window.answered = true; }); }")
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or held, every=0, msg="the light request")
    n = len(urls)
    pg.locator("#nav-builds").click()
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or len(held) > 1, every=0, msg="Builds' own")
    self.assertFalse([u for u in urls[n:] if "/api/matrix" in u])
    for r in held:
      r.continue_()
    pg.wait_for_function("() => window.answered")
    self.assertTrue([u for u in urls[n:] if "/api/matrix" in u])
    expect(pg.locator('#matrix td.cell[data-code="demo"]')).to_have_count(1)

  def test_check_remotes_ends_off_builds(self):
    """Check remotes, and Runs opened before the answers: what it says at the end is of the matrix as it is then."""
    held, behind = [], [0]

    def matrix(d):
      for x in d["rows"]:
        x["remote"] = {"kind": "branch", "branch": "main", "ref": "main", "remote": "origin", "behind": behind[0]}

    def setup(p):
      patched(p, "**/api/matrix?**", matrix)
      p.route("**/api/remotes/check", lambda r: held.append(r))
    pg = self.open("", setup=setup)
    pg.locator("#check-remotes").click()
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or held, every=0, msg="the check")
    pg.locator("#nav-run").click()
    expect(pg.locator("#v-run")).to_be_visible()
    behind[0] = 2
    held[0].fulfill(json={"results": [{"codes": ["demo"], "sha": "0" * 40}]})
    expect(pg.locator("#toasts")).to_contain_text("New commits on the remote of demo")


if __name__ == "__main__":
  unittest.main()
