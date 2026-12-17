"""Answers that come once the user is elsewhere in the study (a verification, an action, a load, a Save): what is typed
meanwhile, its focus and caret stay; and changes discarded on leaving Post-process or Settings are gone."""

import re
import unittest

from tests.e2e.base import PageTest, expect

ON = re.compile(r"\bon\b")
STUDY = """\
  name = "{0}"
  title = "Study {0}"
  code = "demo"
  targets = ["local%default"]
  script = "job.sh"

  [axes]
  n = [1, 2]

  [[extract]]
  name = "t"
  regex = "t=([0-9.]+)"

  [[plot]]
  name = "time"
  x = "n"
  y = ["t"]
  """
TITLE, NAME = '#study-form [data-s="title"]', '#pp-editor [data-pprow="extract"] [data-r="name"]'


class LateTest(PageTest):
  """Nothing is built nor run but run rone's one run, made in the state."""
  study = False

  @classmethod
  def prepare(cls, sb):
    for n in ("one", "two"):
      sb.add_study(n, STUDY.format(n))
    y = sb.yard()
    try:
      cls.run_id = sb.add_run(y, "one", "n=1")
    finally:
      y.db.close()

  def setUp(self):
    super().setUp()
    for n in ("one", "two"):  # (as they were: a test may save)
      self.sb.add_study(n, STUDY.format(n))

  def hold(self, pg, url, method="POST"):
    """The requests of this URL and method, waiting until let go (release)."""
    held = []
    pg.route(url, lambda r: held.append(r) if r.request.method == method else r.fallback())
    return held

  def wait(self, pg, what, msg):
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or what(), 15, every=0, msg=msg)

  def tab(self, pg, k):
    pg.locator(f'[data-rtab="{k}"]').click()
    expect(pg.locator(f'[data-rtab="{k}"]')).to_have_class(ON)

  def type_title(self, pg):
    """The title typed in anew, the caret within it; a mark on its field: the same element later?"""
    t = pg.locator(TITLE)
    t.click()
    t.fill("typed meanwhile")
    t.evaluate("e => { e.mark = 1; e.setSelectionRange(3, 5); }")

  def assertTyped(self, pg):
    self.assertEqual(pg.locator(TITLE).evaluate("e => [e.value, e.mark, document.activeElement === e, e.selectionStart, e.selectionEnd]"),
                     ["typed meanwhile", 1, True, 3, 5])
    expect(pg.locator("#study-form [data-sfdirty]")).to_contain_text("not saved")

  def test_verification_ends(self):
    """A verification ends while a title is typed in Settings: typed still; the tab's label says it."""
    pg = self.open("#/runs/one/verify", wait='[data-verify="all"]')
    held = self.hold(pg, "**/api/study/one/verify*")
    pg.locator('[data-verify="all"]').click()
    expect(pg.locator("#run-view .badge", has_text="checking")).to_be_visible()
    self.wait(pg, lambda: held, "verifying")
    self.tab(pg, "settings")
    pg.evaluate("document.querySelector('[data-rtab=\"verify\"]').textContent = 'old'")
    self.type_title(pg)
    held[0].continue_()
    expect(pg.locator("#toasts .tmsg")).to_contain_text("failed")  # (not built)
    expect(pg.locator('[data-rtab="verify"]')).to_have_text("Verify 1")
    self.assertTyped(pg)

  def test_slow_verify_tab(self):
    """The tab Verify's slow load answers while a title, then a value's name in Post-process, is typed."""
    pg = self.open("#/runs/one/settings", wait=TITLE)
    held = self.hold(pg, "**/api/study/one/verify*", "GET")
    self.tab(pg, "verify")
    self.wait(pg, lambda: held, "asked")
    self.tab(pg, "settings")
    self.type_title(pg)
    held.pop().continue_()
    expect(pg.locator('[data-rtab="verify"] .badge')).to_have_text("1")
    self.assertTyped(pg)
    pg.once("dialog", lambda d: d.accept())
    self.tab(pg, "verify")
    self.wait(pg, lambda: held, "asked again")
    self.tab(pg, "process")
    name = pg.locator(NAME)
    pg.locator("[data-pptog]").click()
    name.fill("walltime")
    name.evaluate("e => { e.mark = 1; e.setSelectionRange(4, 4); }")
    with pg.expect_response("**/api/study/one/verify*"):
      held.pop().continue_()
    pg.wait_for_timeout(200)
    self.assertEqual(name.evaluate("e => [e.value, e.mark, document.activeElement === e, e.selectionStart]"), ["walltime", 1, True, 4])

  def test_changed_on_disk_with_a_field_in_focus(self):
    """The study changed on disk with a field of its Settings in focus, nothing typed: as it is now at once, the focus
    and caret there; what is typed then stays on leaving the field."""
    pg = self.open("#/runs/one/settings", wait=TITLE)
    t = pg.locator(TITLE)
    t.click()
    t.evaluate("e => e.setSelectionRange(5, 5)")
    self.sb.add_study("one", STUDY.format("one").replace("n = [1, 2]", "n = [1, 2, 3]"))
    expect(pg.locator('#study-form [data-srow="axes"] [data-r="values"]')).to_have_value("1, 2, 3", timeout=15000)
    expect(t).to_be_focused()
    self.assertEqual(t.evaluate("e => e.selectionStart"), 5)
    pg.keyboard.type("X")
    pg.keyboard.press("Tab")
    pg.wait_for_timeout(300)
    expect(t).to_have_value("StudyX one")
    expect(pg.locator("#study-form [data-sfdirty]")).to_contain_text("not saved")

  def test_last_known_list_of_before(self):
    """The list of studies as last known while a new one is worked out (its time of the study of before a change): the
    form, typed in or not, is neither loaded again (what is typed then would be lost) nor said to be changed meanwhile."""
    pg = self.open("#/runs/one/settings", wait=TITLE)
    expect(pg.locator(TITLE)).to_have_value("Study one")
    stale = []

    def old(route):
      r = route.fetch(headers={k: v for k, v in route.request.headers.items() if k.lower() != "if-none-match"})  # (all of it: not 304)
      body = r.json()
      for s in (body.get("studies") or []):
        if s["name"] == "one":
          s["mtime"] -= 100
      stale.append(1)
      route.fulfill(response=r, json=body, headers={**{k: v for k, v in r.headers.items() if k.lower() not in ("etag", "content-length", "content-encoding")},
                                                    "x-shipyard-working": "1"})
    pg.route(re.compile(r"/api/studies\?kept=1"), old)
    for typed in (False, True):
      if typed:
        self.type_title(pg)
      n = len(stale)
      pg.locator('[data-run="poll"]').click()
      self.wait(pg, lambda: len(stale) > n, "the list asked for again")
      pg.wait_for_timeout(500)
      if typed:  # (the focus on ⟳ now)
        expect(pg.locator(TITLE)).to_have_value("typed meanwhile")
        expect(pg.locator("#study-form [data-sfdirty]")).to_contain_text("not saved")
      else:
        expect(pg.locator(TITLE)).to_have_value("Study one")
      expect(pg.locator("#sf-conflict .banner")).to_have_count(0)
    pg.unroute(re.compile(r"/api/studies\?kept=1"))

  def test_another_study_while_verifying(self):
    """Another study chosen while one is verified: the toast says whose it was, the other's Verify is its own; back, it is
    as verified, and while it goes on, still being checked."""
    pg = self.open("#/runs/one/verify", wait='[data-verify="all"]')
    held = self.hold(pg, "**/api/study/one/verify*")
    pg.locator('[data-verify="all"]').click()
    self.wait(pg, lambda: held, "verifying")
    item = lambda n: pg.locator(f'#run-list a.item[href="#/runs/{n}"]')
    item("two").click()
    expect(pg.locator("#run-view h3").first).to_contain_text("Study two")
    self.tab(pg, "verify")
    expect(pg.locator('[data-verify="all"]')).to_be_enabled()
    expect(pg.locator("#run-view table.runs .badge")).to_have_text("not verified")
    item("one").click()
    expect(pg.locator("#run-view h3").first).to_contain_text("Study one")
    self.tab(pg, "verify")
    expect(pg.locator('[data-verify="all"]')).to_be_disabled()
    expect(pg.locator("#run-view table.runs .badge")).to_have_text("checking …")
    item("two").click()
    expect(pg.locator("#run-view h3").first).to_contain_text("Study two")
    self.tab(pg, "settings")
    self.type_title(pg)
    held[0].continue_()
    expect(pg.locator("#toasts .tmsg")).to_have_text("Study one: 1 failed")
    self.assertTyped(pg)
    self.assertEqual(self.sb.get("/api/study/two/verify")["units"][0]["state"], "not verified")
    pg.once("dialog", lambda d: d.accept())
    item("one").click()
    self.tab(pg, "verify")
    expect(pg.locator("#run-view table.runs .badge")).to_have_text("failed")
    expect(pg.locator('[data-verify="all"]')).to_be_enabled()

  def test_action_and_log(self):
    """An action (Ask the machines) started over changes not saved and ending later, a run's slow output: typed still,
    the button as it is now."""
    pg = self.open("#/runs/one/settings", wait=TITLE)
    held = self.hold(pg, "**/api/study/one/poll")
    self.type_title(pg)
    poll = pg.locator('[data-run="poll"]')
    poll.click()
    expect(poll).to_be_disabled()
    expect(pg.locator(TITLE)).to_have_value("typed meanwhile")
    pg.locator(TITLE).evaluate("e => { e.focus(); e.setSelectionRange(3, 5); }")
    self.wait(pg, lambda: held, "polled")
    held[0].continue_()
    expect(poll).to_be_enabled()
    self.assertTyped(pg)
    pg.once("dialog", lambda d: d.accept())
    self.tab(pg, "runs")
    logs = self.hold(pg, f"**/api/run/{self.run_id}/log*", "GET")
    pg.locator(f'[data-rid="{self.run_id}"]').first.click()
    self.wait(pg, lambda: logs, "its output")
    self.tab(pg, "settings")
    self.type_title(pg)
    with pg.expect_response(f"**/api/run/{self.run_id}/log*"):
      logs[0].continue_()
    pg.wait_for_timeout(200)
    self.assertTyped(pg)

  def test_build_stays(self):
    """Build's answer: the tab Builds, unless something is typed meanwhile."""
    pg = self.open("#/runs/one/settings", wait=TITLE)
    held = self.hold(pg, "**/api/study/one/build")
    pg.locator('[data-run="build"]').click()
    self.wait(pg, lambda: held, "building")
    self.type_title(pg)
    held.pop().fulfill(status=200, content_type="application/json", body='{"builds": [], "total": 1}')
    expect(pg.locator("#toasts .tmsg")).to_have_text("Nothing to build")
    expect(pg.locator('[data-run="build"]')).to_be_enabled()
    self.assertTyped(pg)
    pg.locator("#study-form > .shead [data-srevert]").click()
    pg.locator('[data-run="build"]').click()
    self.wait(pg, lambda: held, "building")
    held.pop().fulfill(status=200, content_type="application/json", body='{"builds": [], "total": 1}')
    expect(pg.locator('[data-rtab="builds"]')).to_have_class(ON)

  def test_typed_while_saving(self):
    """Typed on while a Save is on its way (the form, the TOML, Post-process): kept, not saved yet."""
    pg = self.open("#/runs/one/settings", wait=TITLE)
    held = self.hold(pg, "**/api/study/one/form")
    t = pg.locator(TITLE)
    t.fill("first")
    pg.keyboard.press("Control+s")
    self.wait(pg, lambda: held, "saving")
    t.press_sequentially(" second")
    held.pop().continue_()
    expect(pg.locator("#toasts .tmsg")).to_have_text("Saved")
    expect(pg.locator("#study-form > .shead [data-ssave]")).to_be_enabled()
    expect(t).to_have_value("first second")
    expect(t).to_be_focused()
    expect(pg.locator("#study-form [data-sfdirty]")).to_contain_text("not saved")
    self.assertEqual(self.sb.get("/api/study/one/form")["form"]["title"], "first")
    pg.keyboard.press("Control+s")  # (its base the one saved: no conflict)
    self.wait(pg, lambda: held, "saving again")
    held.pop().continue_()
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("")
    self.assertEqual(self.sb.get("/api/study/one/form")["form"]["title"], "first second")

    pg.locator('[data-stoml="toml"]').click()
    raws, raw = self.hold(pg, "**/api/study/one/toml"), pg.locator("#study-raw")
    raw.focus()
    pg.keyboard.press("Control+End")
    pg.keyboard.type("# a\n")
    pg.keyboard.press("Control+s")
    self.wait(pg, lambda: raws, "saving the TOML")
    pg.keyboard.type("# b\n")
    with pg.expect_response(lambda r: r.url.endswith("/api/study/one/form") and r.request.method == "GET"):  # (saved, then read anew; Save is enabled while typing)
      raws[0].continue_()
    expect(pg.locator("[data-stomlsave]")).to_be_enabled()
    self.assertTrue(raw.input_value().endswith("# a\n# b\n"), raw.input_value())
    self.assertTrue(self.sb.get("/api/study/one/form")["raw"].endswith("# a\n"))
    pg.once("dialog", lambda d: d.accept())

    self.tab(pg, "process")
    posts, name = self.hold(pg, "**/api/study/one/post"), pg.locator(NAME)
    pg.locator("[data-pptog]").click()
    name.fill("wall")
    pg.locator("[data-ppsave]").click()
    self.wait(pg, lambda: posts, "saving Post-process")
    name.focus()
    pg.keyboard.press("End")
    pg.keyboard.type("time")
    posts[0].continue_()
    expect(pg.locator("#toasts .tmsg", has_text="results.csv")).to_be_visible()
    expect(name).to_have_value("walltime")
    expect(name).to_be_focused()
    expect(pg.locator("[data-ppsave]")).to_be_enabled()
    self.assertEqual(self.sb.get("/api/study/one/form")["form"]["extract"][0]["name"], "wall")

  def test_post_and_plots_by_key(self):
    """Ctrl+S in Post-process and in Plot: their Save, as in the settings (else the browser's own: the page to a file);
    the focus stays; once saved: nothing to save."""
    pg = self.open("#/runs/one/process", wait="[data-pptog]")
    toast = lambda s: expect(pg.locator("#toasts .tmsg", has_text=s))  # noqa: E731
    pg.evaluate("document.addEventListener('keydown', e => { if (e.key === 's') window.__s = e.defaultPrevented; })")
    raw = lambda: self.sb.get("/api/study/one/form")["raw"]  # noqa: E731
    name, save = pg.locator(NAME), pg.locator("[data-ppsave]")
    pg.locator("[data-pptog]").click()
    name.fill("wall")
    pg.keyboard.press("Control+s")
    toast("results.csv").to_be_visible()
    expect(name).to_be_focused()
    expect(save).to_be_disabled()
    expect(save).not_to_have_class(re.compile("busy"))
    self.assertIn('name = "wall"', raw())
    pg.keyboard.press("Control+s")
    toast("Nothing to save").to_be_visible()
    self.assertTrue(pg.evaluate("window.__s"))  # (not the browser's)
    self.tab(pg, "plot")
    name = pg.locator('#pl .plotcard [data-pk="name"]').first
    if not name.is_visible():
      pg.locator("#pl [data-pltog]").first.click()
    name.fill("by key")
    pg.keyboard.press("Control+s")
    toast("Plots saved").to_be_visible()
    expect(name).to_be_focused()
    expect(pg.locator("[data-plsave]")).to_be_disabled()
    self.assertIn('name = "by key"', raw())

  def test_post_discarded(self):
    """Leaving Post-process with changes: refused, they stay; discarded, gone and not asked again: by a tab, by a problem's
    link to Settings, by another study, by another view."""
    pg = self.open("#/runs/one/process", wait="[data-pptog]")
    asked, name = [], pg.locator(NAME)
    answer = {"accept": False}
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if answer["accept"] else d.dismiss()))

    def edit():
      if name.is_hidden():
        pg.locator("[data-pptog]").click()
      name.fill("nope")
      expect(pg.locator("[data-ppsave]")).to_be_enabled()

    edit()
    pg.locator('[data-rtab="runs"]').click()
    expect(name).to_have_value("nope")
    self.assertEqual(asked, ["Discard the post-processing you have not saved?"])
    answer["accept"] = True

    def link():  # (a problem's link to a field of the Settings, as errHtml's)
      pg.evaluate("""() => { const b = document.createElement('a'); b.id = 'go-settings'; b.textContent = 'x';
        b.dataset.errgo = JSON.stringify({tab: 'where', css: '[data-s="title"]'}); document.querySelector('#run-view .detail').append(b); }""")
      pg.locator("#go-settings").click()
      expect(pg.locator(TITLE)).to_be_focused()

    ways = [("a tab", lambda: self.tab(pg, "runs")),
            ("a problem's link", link),
            ("another study", lambda: (pg.locator('#run-list a.item[href="#/runs/two"]').click(), expect(pg.locator("#run-view h3").first).to_contain_text("Study two"),
                                       pg.locator('#run-list a.item[href="#/runs/one"]').click(), expect(pg.locator("#run-view h3").first).to_contain_text("Study one"))),
            ("another view", lambda: (pg.locator("#nav-config").click(), expect(pg.locator("#v-config")).to_be_visible(),
                                      pg.go_back(), expect(pg.locator("#v-run")).to_be_visible()))]
    for i, (what, leave) in enumerate(ways):
      with self.subTest(way=what):
        if i:
          edit()
        asked.clear()
        leave()
        self.assertEqual(len(asked), 1, asked)
        self.tab(pg, "process")
        expect(name).to_have_value("t")
        expect(pg.locator("[data-ppsave]")).to_be_disabled()
        expect(pg.locator("#pp-live #pp-run")).to_be_attached()  # (tried as saved)
        self.tab(pg, "runs")
        self.assertEqual(len(asked), 1, asked)
        self.tab(pg, "process")

  def test_plots_discarded(self):
    """Plots changed, not saved: leaving for another tab, study or view asks (refused: they stay; discarded: gone, not
    asked again), not for Post-process and back; those and the post-processing: one question."""
    pg = self.open("#/runs/one/plot", wait="#pl .plotcard")
    asked, answer, cards = [], {"accept": False}, pg.locator("#pl .plotcard")
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if answer["accept"] else d.dismiss()))
    n = cards.count()

    def edit():
      pg.locator("#pl [data-pladd]").select_option("free")
      expect(cards).to_have_count(n + 1)
      asked.clear()

    other = pg.locator('#run-list a.item[href="#/runs/two"]')
    edit()
    self.tab(pg, "process")
    self.tab(pg, "plot")
    expect(cards).to_have_count(n + 1)
    self.assertEqual(asked, [])
    for leave in (other, pg.locator("#nav-builds"), pg.locator('[data-rtab="runs"]')):
      leave.click()
      expect(cards).to_have_count(n + 1)
    self.assertEqual(asked, ["Discard the changes you have not saved?"] * 2 + ["Discard the plots you have not saved?"])
    self.tab(pg, "process")
    pg.locator("[data-pptog]").click()
    pg.locator(NAME).fill("nope")
    pg.locator('[data-rtab="runs"]').click()
    self.assertEqual(asked[3:], ["Discard the post-processing and the plots you have not saved?"])
    answer["accept"] = True
    for what, leave in (("a tab", lambda: self.tab(pg, "runs")),
                        ("another study", lambda: (other.click(), expect(pg.locator("#run-view h3").first).to_contain_text("Study two"),
                                                   pg.go_back(), expect(pg.locator("#run-view h3").first).to_contain_text("Study one"))),
                        ("another view", lambda: (pg.locator("#nav-builds").click(), expect(pg.locator("#v-builds")).to_be_visible(),
                                                  pg.go_back(), expect(pg.locator("#v-run")).to_be_visible()))):
      with self.subTest(way=what):
        self.tab(pg, "plot") if what == "a tab" else edit()
        asked.clear()
        leave()
        self.assertEqual(len(asked), 1, asked)
        self.tab(pg, "plot")
        expect(cards).to_have_count(n)
        expect(pg.locator("[data-plsave]")).to_be_disabled()
        self.tab(pg, "process")
        self.tab(pg, "runs")
        self.tab(pg, "plot")
        self.assertEqual(len(asked), 1, asked)

  def test_settings_discarded(self):
    """Settings left for another view, or by the URL for another of its tabs, with Discard: as saved on coming back."""
    pg = self.open("#/runs/one/settings", wait=TITLE)
    self.type_title(pg)
    asked = []
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept()))
    pg.locator("#nav-config").click()
    expect(pg.locator("#v-config")).to_be_visible()
    pg.go_back()
    expect(pg.locator(TITLE)).to_have_value("Study one")
    self.type_title(pg)
    pg.evaluate("location.hash = '#/runs/one/settings/files'")
    expect(pg.locator('#study-form [data-sfpanel="files"]')).to_be_visible()
    expect(pg.locator(TITLE)).to_have_value("Study one")
    self.tab(pg, "runs")
    self.assertEqual(len(asked), 2, asked)

  def test_new_study_discarded(self):
    """A new study left by Back or the URL, its title being typed, with Discard: asked once, not again on going on;
    empty on coming back. Settings left so for a new study: nothing of theirs in it, nor an edit of it."""
    pg = self.open("#/runs", wait="#run-list a.item")
    asked = []
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept()))
    pg.locator("#run-list [data-rnew]").click()
    for leave, shown in (("history.back()", "#run-list"), ("location.hash = '#/config'", "#v-config")):
      self.type_title(pg)
      pg.evaluate(leave)
      expect(pg.locator(shown)).to_be_visible()
      expect(pg.locator(TITLE + ":visible")).to_have_count(0)
      pg.locator("#nav-builds").click()
      expect(pg.locator("#v-builds")).to_be_visible()
      pg.evaluate("location.hash = '#/runs/+new'")
      expect(pg.locator(TITLE)).to_be_visible()
      expect(pg.locator(TITLE)).to_have_value("")
    self.assertEqual(len(asked), 2, asked)
    pg.evaluate("location.hash = '#/runs/one/settings'")
    expect(pg.locator(TITLE)).to_have_value("Study one")
    self.type_title(pg)
    pg.evaluate("location.hash = '#/runs/+new'")
    expect(pg.locator(TITLE)).to_have_value("")
    pg.locator("#nav-builds").click()
    expect(pg.locator("#v-builds")).to_be_visible()
    self.assertEqual(len(asked), 3, asked)

  def test_configuration_changed_meanwhile(self):
    """A code added in the configuration while a study's Settings are open: there to choose on coming back."""
    pg = self.open("#/runs/one/settings", wait=TITLE)
    added = pg.locator('#study-form input[type="checkbox"][value="late"]')
    expect(added).to_have_count(0)
    pg.locator("#nav-config").click()
    expect(pg.locator("#v-config")).to_be_visible()
    pg.evaluate("""async () => { const r = await fetch('/api/config/codes', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({raw: '[codes.late]\\npath = "/tmp"\\nmachines = ["local"]\\nbuild = "true"\\n'})}); if (!r.ok) throw new Error(await r.text()); }""")
    pg.go_back()
    expect(added).to_be_visible()

  def test_preview_after_plot(self):
    """Plot first, then Post-process: its Live preview is there, without Refresh; by the URL too."""
    pg = self.open("#/runs/one/plot", wait="#pl .plotcard")
    self.tab(pg, "process")
    expect(pg.locator("#pp-live #pp-run")).to_be_attached()
    pg = self.open("#/runs/one/plot", wait="#pl .plotcard")
    pg.evaluate("location.hash = '#/runs/one/process'")
    expect(pg.locator("#pp-live #pp-run")).to_be_attached()


if __name__ == "__main__":
  unittest.main()
