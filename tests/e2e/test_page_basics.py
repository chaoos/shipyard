"""What every view has: the toasts (a stack at the bottom; an error stays until closed, hovering pauses the others);
loading, failed and empty the same way (lib/load.js); the connection's banner under the header; the shortcuts (lib/keys.js: '/', Escape, Ctrl+S);
the theme (auto, light, dark); what is under way, the list the number beside Runs and Builds opens (underway.js)."""

import contextlib
import json
import re
import sqlite3
import time
import unittest

from tests.e2e.base import PageTest, expect, page_modules

LONG = 60000  # (ms: a toast that stays for the test)
STEPS = json.dumps({"of": 3, "about": False, "n": 2, "what": "demo"})  # (a run at its second job step of three)


class ToastTest(PageTest):
  study = False

  def page(self):
    pg = self.open("")
    page_modules(pg)
    return pg

  def test_toasts_stack(self):
    pg = self.page()
    pg.evaluate(f"shipyard.toast('a', {LONG}); shipyard.toast('b', {LONG})")
    ts = pg.locator("#toasts .toast")
    expect(ts).to_have_count(2)
    expect(ts.locator(".tmsg")).to_have_text(["a", "b"])  # (newest last)
    expect(ts.first).to_have_attribute("role", "status")
    expect(ts.first.locator("button.tx")).to_have_attribute("aria-label", "Close")
    # the same text again: counted, not shown twice
    pg.evaluate(f"shipyard.toast('a', {LONG})")
    expect(ts).to_have_count(2)
    expect(ts.first.locator(".tmsg")).to_have_text("a ×2")

  def test_at_most_four_the_oldest_info_goes_first(self):
    pg = self.page()
    pg.evaluate(f"""shipyard.toastError(new Error('e1')); shipyard.toast('i1', {LONG}); shipyard.toastError(new Error('e2'));
      shipyard.toast('i2', {LONG}); shipyard.toast('i3', {LONG})""")
    expect(pg.locator("#toasts .toast .tmsg")).to_have_text(["e1", "e2", "i2", "i3"])
    pg.evaluate("for (const x of ['e3', 'e4', 'e5']) shipyard.toastError(x)")
    expect(pg.locator("#toasts .toast .tmsg")).to_have_text(["e2", "e3", "e4", "e5"])  # (all errors: the oldest)

  def test_error_stays_until_closed(self):
    pg = self.page()
    pg.evaluate("shipyard.toastError(new Error('x'), 'build 12: '); shipyard.toast('info', 1000)")
    err = pg.locator('#toasts .toast[role="alert"]')
    expect(err.locator(".tmsg")).to_have_text("build 12: x")
    expect(err).to_have_class("toast err")
    pg.wait_for_timeout(4000)  # (past the 3.5 s of a toast)
    expect(pg.locator("#toasts .toast")).to_have_count(1)
    expect(err).to_be_visible()
    err.locator("button.tx").click()
    expect(err).to_have_count(0)
    # Escape on a toast closes it
    pg.evaluate("shipyard.toastError('y')")
    pg.locator("#toasts .toast button.tx").focus()
    pg.keyboard.press("Escape")
    expect(pg.locator("#toasts .toast")).to_have_count(0)

  def test_hovering_pauses(self):
    pg = self.page()
    pg.evaluate("shipyard.toast('hover me', 800)")
    t = pg.locator("#toasts .toast")
    t.hover()
    pg.wait_for_timeout(1500)
    expect(t).to_be_visible()  # (paused)
    pg.mouse.move(5, 5)
    pg.wait_for_timeout(1500)  # (the time left, then gone)
    expect(t).to_have_count(0)

  def test_narrow_screen(self):
    """On a narrow screen a long toast takes the width there is (16 px each side), not half of it."""
    pg = self.page()
    pg.set_viewport_size({"width": 360, "height": 700})
    pg.evaluate(f"shipyard.toast('{'word ' * 40}', {LONG})")
    box = pg.locator("#toasts .toast").bounding_box()
    self.assertAlmostEqual(box["x"], 16, delta=1)
    self.assertAlmostEqual(box["width"], 328, delta=1)

  def test_action(self):
    pg = self.page()
    pg.evaluate(f"window.undone = 0; shipyard.toast('Reverted', {{ms: {LONG}, action: {{label: 'Undo', fn: () => window.undone++}}}})")
    pg.locator("#toasts .toast button", has_text="Undo").click()
    expect(pg.locator("#toasts .toast")).to_have_count(0)
    self.assertEqual(pg.evaluate("window.undone"), 1)


class PaintTest(PageTest):
  """paint(): the same HTML again is not written; when it is, the field in focus keeps it and its caret, a <details>
  keyed (data-k) stays as the user left it; a poll's waits while the user types there."""
  study = False

  def page(self):
    pg = self.open("")
    page_modules(pg)
    pg.evaluate("() => { const el = document.createElement('div'); el.id = 'ptest'; document.body.append(el); }")
    return pg

  def test_same_html_once_focus_and_caret_kept(self):
    pg = self.page()
    r = pg.evaluate("""html => { const el = document.querySelector('#ptest');
      const first = shipyard.paint(el, html), again = shipyard.paint(el, html);
      const i = el.querySelector('input'); i.focus(); i.setSelectionRange(3, 3);
      const wrote = shipyard.paint(el, html + ' '), j = el.querySelector('input');
      return [first, again, wrote, i === j, document.activeElement === j, j.selectionStart, j.selectionEnd]; }""",
                    '<p>a</p><input data-k="f" value="abcdef">')
    self.assertEqual(r, [True, False, True, False, True, 3, 3])

  def test_details_kept_open(self):
    pg = self.page()
    pg.evaluate("""() => { const el = document.querySelector('#ptest');
      shipyard.paint(el, '<details data-k="d"><summary>s</summary>1</details>'); el.querySelector('details').open = true;
      shipyard.paint(el, '<details data-k="d"><summary>s</summary>2</details>'); }""")
    expect(pg.locator("#ptest details")).to_have_attribute("open", "")
    expect(pg.locator("#ptest details")).to_contain_text("2")

  def test_poll_waits_while_typing(self):
    pg = self.page()
    pg.evaluate("shipyard.paint(document.querySelector('#ptest'), '<input id=\"pin\">')")
    pg.locator("#pin").click()
    pg.keyboard.type("abc")
    self.assertFalse(pg.evaluate("shipyard.paint(document.querySelector('#ptest'), '<b>new</b>', {poll: true})"))
    pg.wait_for_timeout(300)
    expect(pg.locator("#pin")).to_have_value("abc")
    pg.evaluate("document.activeElement.blur()")  # (done there: drawn)
    expect(pg.locator("#ptest b")).to_have_text("new")


def boom(route):
  route.fulfill(status=500, content_type="application/json", body=json.dumps({"error": "boom"}))


class LoadTest(PageTest):
  """A view's data: 'loading…' until it is there; a load that failed says so, with Retry (not 'No studies yet')."""

  def forget_500s(self, pg):
    pg.errors[:] = [e for e in pg.errors if not re.fullmatch(r"console: Failed to load resource: .*\b500\b.*", e)]

  def test_studies_failed_then_retry(self):
    pg = self.open("#/runs", setup=lambda p: p.route("**/api/studies?*", boom))
    lst = pg.locator("#run-list")
    expect(lst.locator(".banner.err")).to_contain_text("boom")
    expect(lst).not_to_contain_text("No studies yet")
    expect(lst.locator(".pulse")).to_have_count(0)
    pg.unroute("**/api/studies?*")
    lst.locator("button[data-retry]", has_text="Retry").click()
    expect(lst.locator("a.item", has_text="demo")).to_be_visible()
    expect(lst.locator(".banner.err")).to_have_count(0)
    self.forget_500s(pg)

  def test_study_without_the_list(self):
    """A study opened while the list failed: the list says why, the study is shown all the same; its Settings (the codes and
    machines to choose from come with the list) say why, with Retry."""
    pg = self.open("#/runs/demo", setup=lambda p: p.route("**/api/studies?*", boom))
    expect(pg.locator("#run-list .banner.err")).to_contain_text("boom")
    expect(pg.locator("#run-view table").first).to_be_visible()
    expect(pg.locator("#run-view .pulse")).to_have_count(0)
    pg.locator("#run-view [data-rtab=settings]").click()
    expect(pg.locator("#run-view .banner.err")).to_contain_text("boom")
    expect(pg.locator("#study-form")).to_have_count(0)
    pg.unroute("**/api/studies?*")
    pg.locator("#run-view button[data-retry]").click()
    expect(pg.locator("#study-form")).to_be_visible()
    expect(pg.locator("#run-list a.item", has_text="demo")).to_be_visible()
    self.forget_500s(pg)

  def test_config_failed_then_retry(self):
    pg = self.open("#/config/codes/demo", setup=lambda p: p.route("**/api/config", boom))
    for where in ("#cfg-list", "#cfg-editor"):
      expect(pg.locator(f"{where} .banner.err")).to_contain_text("boom")
      expect(pg.locator(f"{where} button[data-retry]")).to_be_visible()
    pg.unroute("**/api/config")
    pg.locator("#cfg-editor button[data-retry]").click()
    expect(pg.locator("#cfg-list a.item", has_text="local")).to_be_visible()
    expect(pg.locator("#cfg-editor h3")).to_contain_text("demo")
    expect(pg.locator("#v-config .banner.err")).to_have_count(0)
    self.forget_500s(pg)

  def test_loading_before_the_state(self):
    """The page as served: 'loading…' in the matrix and the lists, Update all stale disabled, until the state is there."""
    held = []
    pg = self.open("", setup=lambda p: p.route("**/api/state*", lambda r: held.append(r)))
    expect(pg.locator("#matrix")).to_contain_text("loading the builds…")
    expect(pg.locator("#build-stale")).to_be_disabled()
    pg.wait_for_timeout(1000)  # (a second on: still)
    self.assertTrue(held)
    expect(pg.locator("#matrix .pulse")).to_have_text("loading the builds…")
    expect(pg.locator("#build-stale")).to_be_disabled()
    for x in ("#run-list", "#cfg-list"):
      self.assertEqual(pg.locator(f"{x} .pulse").text_content(), "loading…")
    for r in held:
      r.continue_()
    pg.unroute("**/api/state*")  # (a request held meanwhile: let through)
    expect(pg.locator("#matrix")).to_contain_text("demo")
    expect(pg.locator("#matrix .pulse")).to_have_count(0)


class ConnTest(PageTest):
  """The connection: one banner under the header (in it: --hdr counts it) in every view, from live.js outage(): no
  answer (trying again, Retry now), signed out (401); a view's load that got no answer keeps its data, and is loaded
  again when the connection is back."""

  def open(self, hash_):  # (no events: the page polls every 2.5 s)
    return super().open(hash_, setup=lambda p: p.route("**/api/events", lambda r: r.abort()))

  def forget(self, pg, what="net::ERR_FAILED"):  # (and the events' aborted requests)
    pg.errors[:] = [e for e in pg.errors if not re.fullmatch(rf"console: Failed to load resource: .*(net::ERR_FAILED|{what}).*", e)]

  def tearDown(self):
    for pg in self.pages:  # (the events asked for again, and aborted, after a test's last look, or as the page closes)
      pg.close()
      self.forget(pg)
    super().tearDown()

  def test_no_answer_then_back(self):
    pg = self.open("#/runs/demo")
    expect(pg.locator("#run-view h3")).to_contain_text("demo")
    ban = pg.locator("#conn-banner")
    expect(ban).to_be_hidden()
    for u in ("**/api/state*", "**/api/studies?*", "**/api/study/**"):
      pg.route(u, lambda r: r.abort())
    expect(ban).to_contain_text("No answer from shipyard serve: trying again…", timeout=6000)
    self.assertEqual(pg.locator("header #conn-banner").count(), 1)
    box = ban.bounding_box()  # (below it what sticks: --hdr counts it)
    self.assertGreaterEqual(pg.evaluate("parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hdr'))"),
                            box["y"] + box["height"])
    page_modules(pg)
    pg.evaluate("shipyard.loadRun(true)")  # (the view's own load: the banner, its data as it was)
    expect(pg.locator("#run-view h3")).to_contain_text("demo")
    expect(pg.locator("#run-list a.item", has_text="demo")).to_be_visible()
    expect(pg.locator("#v-run .banner.err")).to_have_count(0)
    for u in ("**/api/state*", "**/api/studies?*", "**/api/study/**"):
      pg.unroute(u)
    ban.locator("button[data-retry]", has_text="Retry now").click()
    expect(ban).to_be_empty(timeout=5000)
    expect(ban).to_be_hidden()
    self.forget(pg)

  def test_config_load_kept_and_again_when_back(self):
    pg = self.open("#/config/codes/demo")
    expect(pg.locator("#cfg-editor h3")).to_contain_text("demo")
    page_modules(pg)
    pg.route("**/api/config", lambda r: r.abort())
    pg.evaluate("shipyard.loadConfig()")
    expect(pg.locator("#conn-banner")).to_contain_text("No answer from shipyard serve")
    expect(pg.locator("#cfg-editor h3")).to_contain_text("demo")
    expect(pg.locator("#v-config .banner.err")).to_have_count(0)
    pg.unroute("**/api/config")
    with pg.expect_request("**/api/config", timeout=6000):  # (the state's next answer: back, the lists again)
      expect(pg.locator("#conn-banner")).to_be_empty(timeout=6000)
    expect(pg.locator("#cfg-list a.item", has_text="local")).to_be_visible()
    self.forget(pg)

  def test_server_error_says_which(self):
    pg = self.open("#/config")
    pg.route("**/api/state*", boom)
    expect(pg.locator("#conn-banner")).to_contain_text("No answer from shipyard serve (boom): trying again…", timeout=6000)
    pg.unroute("**/api/state*")
    expect(pg.locator("#conn-banner")).to_be_empty(timeout=6000)
    self.forget(pg, r"\b500\b")

  def test_signed_out(self):
    pg = self.open("#/runs")
    pg.route("**/api/state*", lambda r: r.fulfill(status=401, content_type="application/json", body=json.dumps({"error": "Token required"})))
    expect(pg.locator("#conn-banner")).to_contain_text("Signed out", timeout=6000)
    expect(pg.locator("#conn-banner")).to_contain_text("?token=")
    expect(pg.locator("#conn-banner button")).to_have_count(0)
    pg.unroute("**/api/state*")
    expect(pg.locator("#conn-banner")).to_be_empty(timeout=6000)
    self.forget(pg, r"\b401\b")


CELL = 'td.cell[data-code="demo"][data-machine="local%default"][data-variant="default"]'
EDITOR = "#cfg-editor .editor"


class ShortcutsTest(PageTest):
  """'/' focuses the filter; Escape closes the topmost panel (the Commands drawer, a cell), not in a code editor:
  there Escape then Tab leaves it; Ctrl+S saves the configuration's editor, not the browser's page."""
  study = False

  def test_slash_focuses_the_filter(self):
    pg = self.open("")
    expect(pg.locator("#mq")).to_have_attribute("placeholder", re.compile(r"\(/\)$"))
    pg.keyboard.press("/")
    expect(pg.locator("#mq")).to_be_focused()
    pg.keyboard.type("de/mo")  # (in the field: '/' is text)
    expect(pg.locator("#mq")).to_have_value("de/mo")

  def test_escape_closes_the_cell(self):
    pg = self.open("#demo@local%25default", wait=CELL)
    d = pg.locator("#detail .detail")
    expect(d.locator('[data-do="close"]')).to_have_attribute("aria-label", "Close")
    expect(d.locator('[data-do="close"]')).to_have_attribute("title", "Close (Esc)")
    pg.keyboard.press("Escape")
    expect(pg.locator("#detail")).to_be_empty()
    expect(pg.locator(CELL)).not_to_have_class(re.compile(r"\bsel\b"))
    self.assertEqual(pg.evaluate("location.hash"), "")
    expect(pg.locator(f"{CELL} a.cl")).to_be_focused()  # (back on its cell; one the filter hides: the filter)
    pg.locator("#mq").fill("nothing-like-it")
    pg.evaluate("location.hash = '#demo@local%25default'")
    expect(d).to_be_visible()
    expect(pg.locator(CELL)).to_have_count(0)
    pg.evaluate("document.activeElement.blur()")
    pg.keyboard.press("Escape")
    expect(pg.locator("#detail")).to_be_empty()
    expect(pg.locator("#mq")).to_be_focused()

  def test_escape_closes_the_commands_drawer_only(self):
    pg = self.open("#/config/codes/demo", wait=EDITOR)
    pg.locator(f"{EDITOR} [data-cmd-open]").click()
    expect(pg.locator("#cmdpanel")).to_be_visible()
    expect(pg.locator("[data-cmd-close]")).to_have_attribute("aria-label", "Close")
    pg.keyboard.press("Escape")
    expect(pg.locator("#cmdpanel")).to_have_count(0)
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("demo")
    self.assertEqual(pg.evaluate("location.hash"), "#/config/codes/demo")
    expect(pg.locator(f"{EDITOR} [data-cmd-open]")).to_be_focused()

  def test_escape_then_tab_leaves_a_code_editor(self):
    """In a code editor Tab indents; Escape there closes nothing (the drawer stays), and the Tab after it leaves."""
    pg = self.open("#/config/codes/demo/toml", wait="#cfg-raw.ced-ta")
    pg.locator(f"{EDITOR} [data-cmd-open]").click()
    expect(pg.locator("#cmdpanel")).to_be_visible()
    ta = pg.locator("#cfg-raw")
    expect(ta).to_have_attribute("title", re.compile("Esc then Tab"))
    ta.focus()
    pg.evaluate("document.querySelector('#cfg-raw').setSelectionRange(0, 0)")
    before = ta.input_value()
    pg.keyboard.press("Tab")
    expect(ta).to_be_focused()
    self.assertEqual(ta.input_value(), "  " + before)
    pg.keyboard.press("Escape")
    expect(pg.locator("#cmdpanel")).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), "#/config/codes/demo/toml")
    pg.keyboard.press("Tab")
    expect(ta).not_to_be_focused()
    self.assertEqual(ta.input_value(), "  " + before)

  def test_ctrl_s_saves_the_config_editor(self):
    pg = self.open("#/config/machines/local", wait=EDITOR)
    downloads = []
    pg.on("download", lambda d: downloads.append(d))
    pg.evaluate("window.addEventListener('keydown', e => { window.kept = e.defaultPrevented; })")  # (after the page's)
    expect(pg.locator(f'{EDITOR} .ehead [data-cfg="save"]')).to_have_attribute("title", "Save (Ctrl+S)")
    n = len(self.sb.get("/api/history/machines/local")["versions"])
    f = pg.locator(f'{EDITOR} [data-cpanel="machine"] [data-f="description"]').first
    f.fill("Saved by its key")
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/config/machines/local"), timeout=30000) as resp:
      f.press("Control+s")
    self.assertTrue(resp.value.ok, resp.value.text())
    vs = self.sb.get("/api/history/machines/local")["versions"]
    self.assertEqual(len(vs), n + 1)
    self.assertIn('description = "Saved by its key"', vs[0]["changes"])
    expect(pg.locator("#cfg-unsaved")).to_be_hidden()
    self.assertIs(pg.evaluate("window.kept"), True, "the browser's Save page as… not opened")
    pg.wait_for_timeout(300)
    self.assertEqual(downloads, [])


class KeyboardTest(PageTest):
  """By keyboard: the tabs of a strip, the cells of the matrix, the items of a list and a table's headers; the focus
  goes into what is opened, and back where it was once that is closed."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("demo2")
    f = sb.cfg_dir / "machines/local.toml"  # (a second environment: two columns)
    f.write_text(f.read_text().rstrip("\n") + '\n\n[machines.local.envs.other]\nenv = ""\n')

  def tab_to(self, pg, sel, most=60):
    """Tab until the focus is on sel."""
    for _ in range(most):
      pg.keyboard.press("Tab")
      if pg.evaluate("sel => document.activeElement.matches(sel)", sel):
        return
    self.fail(f"{most} times Tab: {sel} not reached")

  def test_tabs_of_a_study(self):
    pg = self.open("#/runs/demo")
    tab = lambda k: pg.locator(f'#run-view [data-rtab="{k}"]')
    expect(tab("runs")).to_have_attribute("aria-selected", "true")
    pg.locator("#run-q").focus()
    self.tab_to(pg, "[data-rtab]")
    expect(tab("runs")).to_be_focused()
    for k in ("builds", "verify", "process", "plot"):
      pg.keyboard.press("ArrowRight")
      expect(tab(k)).to_have_attribute("aria-selected", "true")  # (shown at once)
      expect(tab(k)).to_be_focused()
    self.assertEqual(pg.evaluate("location.hash"), "#/runs/demo/plot")
    expect(pg.locator("#pl")).to_be_visible()
    pg.keyboard.press("Enter")
    expect(pg.locator("#run-view .pulse")).to_have_count(0)
    expect(tab("plot")).to_be_focused()  # (its data in, the study drawn anew)
    pg.keyboard.press("Home")
    expect(tab("runs")).to_have_attribute("aria-selected", "true")
    pg.keyboard.press("ArrowLeft")  # (from the first: the last)
    expect(tab("settings")).to_be_focused()
    pg.wait_for_selector("#study-form .stabs")
    pg.keyboard.press("Tab")
    self.assertFalse(pg.evaluate("document.activeElement.matches('[data-rtab]')"), "Tab: out of the strip")
    # the steps of the form, up and down too; one of the study's tabs refused (changes not saved, kept): still on Settings
    pg.locator('.stabs [data-sftab="where"]').focus()
    pg.keyboard.press("ArrowDown")
    pg.keyboard.press("ArrowRight")
    expect(pg.locator('[data-sfpanel="repeats"]')).to_be_visible()
    expect(pg.locator('.stabs [data-sftab="repeats"]')).to_be_focused()
    self.assertEqual(pg.evaluate("[...document.querySelectorAll('.stabs [role=tab]')].filter(t => t.tabIndex === 0 || t.ariaSelected === 'true').map(t => t.dataset.sftab)"), ["repeats"])
    pg.locator('.stabs [data-sftab="where"]').click()
    pg.locator('#study-form [data-s="title"]').fill("another title")
    tab("settings").focus()
    pg.once("dialog", lambda d: d.dismiss())
    pg.keyboard.press("ArrowLeft")
    expect(tab("settings")).to_be_focused()
    self.assertEqual(pg.evaluate("location.hash"), "#/runs/demo/settings")
    expect(pg.locator('#study-form [data-s="title"]')).to_have_value("another title")

  def test_matrix(self):
    pg = self.open("")
    link = lambda m: pg.locator(f'#matrix td.cell[data-machine="{m}"] a.cl')
    expect(link("local%other")).to_have_attribute("aria-label", "demo@local%other: never built")
    expect(link("local%other")).to_have_attribute("href", "#demo@local%25other")
    self.assertEqual(pg.evaluate("[...document.querySelectorAll('#matrix a.cl')].map(a => a.tabIndex)"), [0, -1])
    pg.locator("#mq").focus()
    self.tab_to(pg, "#matrix a.cl")
    expect(link("local%default")).to_be_focused()
    self.assertEqual(pg.evaluate("getComputedStyle(document.activeElement).outlineStyle"), "solid")
    pg.keyboard.press("ArrowRight")
    expect(link("local%other")).to_be_focused()
    pg.keyboard.press("ArrowRight")  # (no cell there: stays)
    pg.keyboard.press("ArrowDown")
    expect(link("local%other")).to_be_focused()
    pg.keyboard.press("Enter")
    self.assertEqual(pg.evaluate("location.hash"), "#demo@local%25other")
    expect(pg.locator("#detail h3")).to_be_focused()
    expect(pg.locator("#detail .pulse")).to_have_count(0)
    expect(pg.locator("#detail h3")).to_be_focused()  # (loaded: there still)
    pg.keyboard.press("Escape")
    expect(pg.locator("#detail")).to_be_empty()
    expect(link("local%other")).to_be_focused()
    # by mouse, beside its link: the heading has the focus, not shown; the next key shows it
    line = "getComputedStyle(document.activeElement).outlineStyle"
    pg.locator('#matrix td.cell[data-machine="local%other"]').click(position={"x": 3, "y": 3})
    expect(pg.locator("#detail h3")).to_be_focused()
    expect(pg.locator("#detail .pulse")).to_have_count(0)
    self.assertEqual(pg.evaluate(line), "none")
    pg.keyboard.press("Shift")
    self.assertEqual(pg.evaluate(line), "solid")
    pg.keyboard.press("Escape")
    expect(pg.locator("#detail")).to_be_empty()
    # in another tab, as any link: here nothing opens
    with pg.context.expect_page() as other:
      link("local%other").click(modifiers=["Control"])
    self.assertTrue(other.value.url.endswith("/#demo@local%25other"), other.value.url)
    other.value.close()
    expect(pg.locator("#detail")).to_be_empty()
    # the choices beside the filter; a chip
    pg.locator('[data-mcompact="0"]').focus()
    pg.keyboard.press("ArrowRight")
    expect(pg.locator("#matrix td.sqc a.cl")).to_have_count(2)
    expect(pg.locator('[data-mcompact="1"]')).to_be_focused()
    pg.locator('[data-mst="never"]').focus()
    pg.keyboard.press("Enter")
    expect(pg.locator('[data-mst="never"]')).to_have_attribute("aria-pressed", "true")
    expect(pg.locator('[data-mst="never"]')).to_be_focused()
    pg.locator("[data-mclear]").focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("#mq")).to_be_focused()

  def test_recent_builds(self):
    """A row of Recent: the link of its build; Escape: back on it. Its headers sort by Enter and space."""
    ids = [self.build()[0]["id"], self.build()[0]["id"]]
    pg = self.open("")
    rows = pg.locator("#recent tr[data-id]")
    expect(rows).to_have_count(2)
    link = pg.locator(f'#recent a.cl[href="#/build/{ids[0]}"]')
    expect(link).to_have_text("demo@local%default")
    link.focus()
    pg.keyboard.press("Enter")
    self.assertEqual(pg.evaluate("location.hash"), f"#/build/{ids[0]}")
    expect(pg.locator(f'#detail .hist [data-b="{ids[0]}"]')).to_have_class("on")
    expect(pg.locator("#detail h3")).to_be_focused()
    pg.keyboard.press("Escape")
    expect(link).to_be_focused()
    # (the cell opened by its route then: closed, the focus on that cell)
    pg.evaluate("location.hash = '#demo@local%25default'")
    expect(pg.locator("#detail h3")).to_be_visible()
    pg.keyboard.press("Escape")
    expect(pg.locator("#matrix td.cell.utd a.cl")).to_be_focused()
    th = pg.locator("#recent th").first
    self.assertEqual(th.get_attribute("aria-sort"), None)
    th.focus()
    for key, way, first in (("Enter", "ascending", ids[0]), (" ", "descending", ids[1]), ("Enter", None, ids[1])):
      pg.keyboard.press(key)
      expect(rows.first).to_have_attribute("data-id", str(first))
      self.assertEqual(th.get_attribute("aria-sort"), way)
    self.build()  # (the table drawn anew: still on its header)
    expect(rows).to_have_count(3)
    expect(th).to_be_focused()

  def test_list_of_studies_and_of_the_configuration(self):
    """The arrows go from item to item, Enter opens one: the focus on its heading; Escape there: back on the item."""
    for view, one, other, pane in (("#/runs", "#/runs/demo", "#/runs/demo2", "#run-view"),
                                   ("#/config", "#/config/machines/local", "#/config/codes/demo", "#cfg-editor")):
      with self.subTest(view=view):
        pg = self.open(view)
        item = lambda h: pg.locator(f'.list a.item[href="{h}"]')
        expect(item(other)).to_be_visible()
        self.assertEqual(pg.evaluate("[...document.querySelectorAll('.list a.item[href]')].filter(a => a.checkVisibility() && a.tabIndex === 0).length"), 1)
        item(one).focus()
        pg.keyboard.press("ArrowDown")
        expect(item(other)).to_be_focused()
        pg.keyboard.press("Enter")
        expect(pg.locator(f"{pane} h3").first).to_be_focused()
        expect(pg.locator(f"{pane} h3").first).to_contain_text("demo")
        expect(pg.locator(f"{pane} .pulse")).to_have_count(0)
        expect(pg.locator(f"{pane} h3").first).to_be_focused()
        self.assertEqual(pg.evaluate("location.hash"), other)
        pg.keyboard.press("Escape")
        expect(item(other)).to_be_focused()
        expect(item(other)).to_have_attribute("tabindex", "0")
        pg.keyboard.press("Enter")  # (the one shown already: its heading too; by the mouse: test_a11y.py SidebarTest)
        expect(pg.locator(f"{pane} h3").first).to_be_focused()

class ThemeTest(PageTest):
  """The header's theme: auto (the system's) → light → dark → auto, kept in this browser, on <html> before the page is
  drawn (theme0.js)."""
  study = False

  def look(self, pg):  # (data-theme, what is kept, the background, the native controls' scheme)
    return pg.evaluate("""() => { const e = document.documentElement, c = getComputedStyle(e);
      return [e.dataset.theme ?? null, localStorage.getItem('shipyard.theme'), c.getPropertyValue('--bg').trim(), c.colorScheme]; }""")

  def test_auto_light_dark(self):
    # (the stylesheets in the page and no module run yet: the theme as it is then)
    early = """new MutationObserver((_, o) => { if (document.querySelector('link[rel=stylesheet]')) {
      window.early = document.documentElement.dataset.theme ?? null; window.up = 'ready' in document.documentElement.dataset; o.disconnect(); } })
      .observe(document, {childList: true, subtree: true});"""
    pg = self.open("", setup=lambda p: (p.emulate_media(color_scheme="dark"), p.add_init_script(early)))
    b = pg.locator("header #theme")
    self.assertEqual(self.look(pg), [None, None, "#161618", "light dark"])
    self.assertIsNone(pg.evaluate("window.early"))
    expect(b).to_have_text("◐")
    expect(b).to_have_attribute("aria-label", "Theme: auto, as the system (click: light)")
    b.click()
    self.assertEqual(self.look(pg), ["light", "light", "#f7f7f5", "light"])
    expect(b).to_have_text("☀")
    expect(b).to_have_attribute("title", "Theme: light (click: dark)")
    pg.reload()
    pg.wait_for_selector("html[data-ready]", state="attached")
    self.assertEqual(pg.evaluate("[window.early, window.up]"), ["light", False])
    self.assertEqual(self.look(pg), ["light", "light", "#f7f7f5", "light"])
    expect(b).to_have_text("☀")
    pg.emulate_media(color_scheme="light")  # (dark also where the system is light)
    b.click()
    self.assertEqual(self.look(pg), ["dark", "dark", "#161618", "dark"])
    expect(b).to_have_text("☾")
    b.click()
    self.assertEqual(self.look(pg), [None, "auto", "#f7f7f5", "light dark"])
    expect(b).to_have_text("◐")

  def test_kept_nonsense_is_auto(self):
    pg = self.open("", setup=lambda p: p.add_init_script("localStorage.setItem('shipyard.theme', 'pink')"))
    self.assertEqual(self.look(pg)[0], None)
    expect(pg.locator("#theme")).to_have_text("◐")


class UnderWayTest(PageTest):
  """The number beside Runs opens what is under way: the run running with its study (its title), point, machine, how
  long and at which job step, a link to it; those pending counted by study and machine; by keyboard alone; one that
  ended leaves it. The number beside Builds the same, of the builds."""
  study = False

  @classmethod
  def prepare(cls, sb):
    d = sb.add_study("alpha")
    f = d / "study.toml"
    f.write_text(f.read_text().replace('name = "alpha"\n', 'name = "alpha"\ntitle = "Alpha study"\n'))
    sb.add_study("beta")
    with sb.patched_env():
      y = sb.yard()
      try:
        cls.run_id = sb.add_run(y, "alpha", "n=1", "running", finished=None, started=time.time() - 120,
                                steps=STEPS)
        for n in ("n=1", "n=2"):
          sb.add_run(y, "beta", n, "pending", finished=None, submitted=time.time() - 60)
      finally:
        y.db.close()

  def open_list(self, pg):
    pg.locator("#nact-run").click()
    under = pg.locator("#under")
    expect(under).to_be_visible()
    return under

  def test_list_and_link(self):
    pg = self.open("")
    expect(pg.locator("#nact-run")).to_have_text("▶ 1◷ 2")
    expect(pg.locator("#nav-run .nact")).to_have_count(0)  # (beside the link, not in it)
    under = self.open_list(pg)
    expect(pg.locator("#nact-run")).to_have_attribute("aria-expanded", "true")
    expect(under.locator("h4")).to_have_text("Runs under way")
    run, wait = under.locator("ul").first.locator("li"), under.locator("ul.later li")
    expect(run).to_have_count(1)
    expect(run).to_contain_text(re.compile(r"^Alpha study n=1 · local%default running \d+m \d+s · step 2 of 3$"))
    expect(wait).to_have_text([re.compile(r"^beta · local%default: 2 pending · [\dms ]+$")])
    expect(wait.locator("a")).to_have_attribute("href", "#/runs/beta")
    self.assertLess(under.locator("ul.later").bounding_box()["height"], 3 * wait.bounding_box()["height"])  # (a line, as high as it)
    # a click outside: closed
    pg.locator("#v-builds h2").first.click()
    expect(under).to_be_hidden()
    expect(pg.locator("#nact-run")).to_have_attribute("aria-expanded", "false")
    # the run's link: its study, the run open
    self.open_list(pg)
    run.locator("a").click()
    expect(pg).to_have_url(re.compile(f"#/runs/alpha/run/{self.run_id}$"))
    expect(under).to_be_hidden()
    expect(pg.locator("#run-list a.item.on")).to_contain_text("Alpha study")
    expect(pg.locator("#run-head")).to_contain_text("n=1")
    self.assertNoPageErrors(pg)

  def test_keyboard_alone(self):
    pg = self.open("")
    pg.locator("#nav-run").focus()
    pg.keyboard.press("Tab")
    expect(pg.locator("#nact-run")).to_be_focused()
    pg.keyboard.press("Enter")
    under = pg.locator("#under")
    expect(under).to_be_visible()
    expect(pg.locator("#nact-run")).to_be_focused()  # (the focus stays; Tab goes into the list)
    expect(under.locator("a")).to_have_count(2)
    pg.keyboard.press("Tab")
    expect(under.locator("a").first).to_be_focused()
    page_modules(pg)
    t = under.locator(".t").first.inner_text()
    pg.wait_for_timeout(1100)
    pg.evaluate("shipyard.refresh(true)")  # (drawn anew, its times on: the focus kept)
    expect(under.locator(".t").first).not_to_have_text(t)
    expect(under.locator("a").first).to_be_focused()
    pg.keyboard.press("Escape")
    expect(under).to_be_hidden()
    expect(pg.locator("#nact-run")).to_be_focused()
    pg.keyboard.press("Space")
    expect(under).to_be_visible()
    expect(under.locator("a")).to_have_count(2)
    pg.keyboard.press("Tab")
    pg.keyboard.press("Enter")
    expect(pg).to_have_url(re.compile(f"#/runs/alpha/run/{self.run_id}$"))
    expect(under).to_be_hidden()
    expect(pg.locator("#run-head")).to_be_focused()
    self.assertNoPageErrors(pg)

  def test_ended_leaves_it_builds_too(self):
    pg = self.open("")
    page_modules(pg)
    under = self.open_list(pg)
    expect(under.locator("ul").first.locator("li")).to_have_count(1)
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db:
      db.execute("UPDATE runs SET state='completed', finished=? WHERE id=?", (time.time(), self.run_id))
      db.commit()
    self.addCleanup(self.restore)
    pg.evaluate("shipyard.refresh(true)")
    expect(under.locator("li")).to_have_count(1)
    expect(under.locator("li")).to_contain_text("beta")
    expect(under.locator("p.fin")).to_contain_text("Finished since you last looked: Alpha study ✓ 1")
    # the number beside Builds: the builds, the list of Runs closed
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db:
      bid = db.execute("INSERT INTO builds (code, machine, variant, state, queued) VALUES ('demo', 'local%default', 'default', 'queued', ?)", (time.time(),)).lastrowid
      db.commit()
    self.addCleanup(self.restore)
    pg.evaluate("shipyard.refresh(true)")
    expect(pg.locator("#nact-builds")).to_have_text("◷ 1")
    pg.locator("#nact-builds").click()
    expect(pg.locator("#nact-run")).to_have_attribute("aria-expanded", "false")
    expect(under.locator("h4")).to_have_text("Builds under way")
    expect(under.locator("li")).to_have_text([re.compile(r"^demo@local%default update queued [\dms ]+$")])
    expect(under.locator("a")).to_have_attribute("href", f"#/build/{bid}")
    self.assertNoPageErrors(pg)

  def restore(self):  # (the run running again, no build: as the class began)
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db:
      db.execute("UPDATE runs SET state='running', finished=NULL, steps=? WHERE id=?", (STEPS, self.run_id))
      db.execute("DELETE FROM builds WHERE state='queued'")
      db.commit()


if __name__ == "__main__":
  unittest.main()
