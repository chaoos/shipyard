"""Answers that come once the user is elsewhere in the study (a verification, an action, a load, a Save): what is typed
meanwhile, its focus and caret stay; and changes discarded on leaving Post-process or Settings are gone."""

import re
import unittest

from tests.e2e.base import PageTest, expect
from tests.pointcase import POINTS, STEP

ON = re.compile(r"\bon\b")
EXTRA = """\
[[extract]]
name = "t"
regex = "t=([0-9.]+)"

[[plot]]
name = "time"
x = "n"
y = ["t"]
"""


def study(n):
  """Study n (a study of data points: the extract t, the plot time)."""
  return POINTS.format(n, f'title = "Study {n}"', "n = [1, 2]", EXTRA, STEP)
TITLE, NAME = '#study-form [data-s="title"]', '#pp-editor [data-pprow="extract"] [data-r="name"]'


class LateTest(PageTest):
  """Nothing is built nor run but run rone's one run, made in the state."""
  study = False

  @classmethod
  def prepare(cls, sb):
    for n in ("one", "two"):
      sb.add_study(n, study(n))
    y = sb.yard()
    try:
      cls.run_id = sb.add_attempt(y, "one", "step=a_n=1")
    finally:
      y.db.close()

  def setUp(self):
    super().setUp()
    for n in ("one", "two"):  # (as they were: a test may save)
      self.sb.add_study(n, study(n))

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

  def test_changed_on_disk_with_a_field_in_focus(self):
    """The study changed on disk with a field of its Settings in focus, nothing typed: as it is now at once, the focus
    and caret there; what is typed then stays on leaving the field."""
    pg = self.open("#/runs/one/settings", wait=TITLE)
    t = pg.locator(TITLE)
    t.click()
    t.evaluate("e => e.setSelectionRange(5, 5)")
    self.sb.add_study("one", study("one").replace("n = [1, 2]", "n = [1, 2, 3]"))
    expect(pg.locator('#study-form [data-srow="axes"] [data-r="values"]')).to_have_value("1, 2, 3", timeout=15000)
    expect(t).to_be_focused()
    self.assertEqual(t.evaluate("e => e.selectionStart"), 5)
    pg.keyboard.type("X")
    pg.keyboard.press("Tab")
    pg.wait_for_timeout(300)
    expect(t).to_have_value("StudyX one")
    expect(pg.locator("#study-form [data-sfdirty]")).to_contain_text("not saved")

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
    pg.locator('[data-rtab="points"]').click()
    expect(name).to_have_value("nope")
    self.assertEqual(asked, ["Discard the post-processing you have not saved?"])
    answer["accept"] = True

    def link():  # (a problem's link to a field of the Settings, as errHtml's)
      pg.evaluate("""() => { const b = document.createElement('a'); b.id = 'go-settings'; b.textContent = 'x';
        b.dataset.errgo = JSON.stringify({tab: 'where', css: '[data-s="title"]'}); document.querySelector('#run-view .detail').append(b); }""")
      pg.locator("#go-settings").click()
      expect(pg.locator(TITLE)).to_be_focused()

    ways = [("a tab", lambda: self.tab(pg, "points")),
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
        self.tab(pg, "points")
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
    for leave in (other, pg.locator("#nav-builds"), pg.locator('[data-rtab="points"]')):
      leave.click()
      expect(cards).to_have_count(n + 1)
    self.assertEqual(asked, ["Discard the changes you have not saved?"] * 2 + ["Discard the plots you have not saved?"])
    self.tab(pg, "process")
    pg.locator("[data-pptog]").click()
    pg.locator(NAME).fill("nope")
    pg.locator('[data-rtab="points"]').click()
    self.assertEqual(asked[3:], ["Discard the post-processing and the plots you have not saved?"])
    answer["accept"] = True
    for what, leave in (("a tab", lambda: self.tab(pg, "points")),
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
        self.tab(pg, "points")
        self.tab(pg, "plot")
        self.assertEqual(len(asked), 1, asked)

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
