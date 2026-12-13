"""How the page looks where it is easy to get wrong: paths shortened where they would be cut off (~ for the home
directory, '…/' and the last two parts of a long one; the full path in a title); the header on one line (the config
path cut to fit); a narrow window's list of studies (a short box above the study, the study chosen in its sight); class
names two rules share (the Builds subtitle no box, the heading's buttons not bold, the study flush with the list); a
time ago with the time itself in its title."""

import shutil
import unittest

from tests.e2e.base import PageTest, expect
from shipyard.common import ACTIVE


class PathsTest(PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    """demo2 a clone deeper down (its path ends as demo's does), demo3 one in the home directory."""
    for name, to in (("demo2", sb.tmp / "clones" / "x" / "demo"), ("demo3", sb.home / "src" / "demo")):
      shutil.copytree(sb.code, to)
      sb.write(f"codes/{name}.toml", f"""\
        [codes.{name}]
        path = "{to}"
        machines = ["local"]
        build_system = "cmake"
        """)
    cls.paths = {"demo": str(sb.code), "demo2": str(sb.tmp / "clones" / "x" / "demo"), "demo3": str(sb.home / "src" / "demo")}

  def test_home_in_the_state_and_config(self):
    self.assertEqual(self.sb.get("/api/state")["home"], str(self.sb.home))
    self.assertEqual(self.sb.get("/api/config")["home"], str(self.sb.home))

  def metas(self, pg, sel):
    return pg.eval_on_selector_all(sel, "els => els.map(e => [e.title, e.textContent.trim(), e.scrollWidth <= e.clientWidth + 1])")

  def test_config_list(self):
    """Opened directly (the home from /api/config): each code's path whole in the title, shortened to fit."""
    pg = self.open("#/config", wait='#cfg-list a.item[href="#/config/codes/demo3"]')
    got = {t: (text, fits) for t, text, fits in self.metas(pg, '#cfg-list a.item[href^="#/config/codes/"] .meta')}
    self.assertEqual(set(got), set(self.paths.values()))
    for title, (text, fits) in got.items():
      self.assertTrue(fits, f"cut off: {text}")
    self.assertNotEqual(got[self.paths["demo"]][0], got[self.paths["demo2"]][0])
    self.assertEqual(got[self.paths["demo2"]][0], "…/x/demo")
    self.assertEqual(got[self.paths["demo3"]][0], "~/src/demo")

  def test_matrix(self):
    pg = self.open("#", wait="#matrix td.code .meta[title]")
    got = {t: text for t, text, _ in self.metas(pg, "#matrix td.code .meta[title]")}
    self.assertEqual(got.get(self.paths["demo2"]), "…/x/demo")
    self.assertEqual(got.get(self.paths["demo3"]), "~/src/demo")


class CollisionsTest(PageTest):
  """A rule meant for one thing that styled another too."""
  viewport = {"width": 1280, "height": 900}

  def test_builds_heading(self):
    """The subtitle is text, not a config block's box; the buttons in the heading normal-sized, not its bold 15px."""
    pg = self.open("#", wait="#v-builds h2 .hsub")
    st = pg.eval_on_selector("#v-builds h2 .hsub", "e => { const s = getComputedStyle(e); return [s.borderTopWidth, s.paddingTop]; }")
    self.assertEqual(st, ["0px", "0px"])
    self.assertLess(pg.eval_on_selector("#v-builds h2", "e => e.getBoundingClientRect().height"), 40)
    st = pg.eval_on_selector("#check-remotes", "e => { const s = getComputedStyle(e); return [s.fontSize, s.fontWeight]; }")
    self.assertEqual(st, ["13px", "400"])

  def top(self, pg, sel):
    return pg.eval_on_selector(sel, "e => e.getBoundingClientRect().top")

  def test_run_view_flush(self):
    """The study's panel starts where the list does (as the config editor does)."""
    pg = self.open("#/runs/demo", wait="#run-view .detail h3")
    self.assertLessEqual(abs(pg.evaluate("document.querySelector('#run-view').firstElementChild.getBoundingClientRect().top")
                             - self.top(pg, "#run-list")), 1)
    pg = self.open("#/config/machines/local", wait="#cfg-editor .editor")
    self.assertLessEqual(abs(self.top(pg, "#cfg-editor .editor") - self.top(pg, "#cfg-list")), 1)


class HeaderTest(PageTest):
  """The header on one line: a long config path takes the room left and is cut, not a second line."""
  viewport = {"width": 1280, "height": 800}
  long = "/tmp/" + "x" * 140 + "/cfg/shipyard.toml"

  def long_path(self, pg):
    def answer(route):
      r = route.fetch()
      route.fulfill(response=r, json={**r.json(), "config_path": self.long})
    pg.route("**/api/state*", answer)

  def test_header_one_line(self):
    for h in ("#", "#/runs/demo", "#/config/machines/local"):
      with self.subTest(view=h):
        pg = self.open(h, wait="#cfg code", setup=self.long_path)
        expect(pg.locator("#cfg")).to_have_attribute("title", self.long)
        self.assertTrue(pg.locator("#cfg code").inner_text().startswith("/tmp/xxx"))
        self.assertLess(pg.evaluate("document.querySelector('header').offsetHeight"), 60)
        self.assertGreater(*pg.eval_on_selector("#cfg", "e => [e.scrollWidth, e.clientWidth]"))
        self.assertEqual(pg.eval_on_selector("#cfg", "e => getComputedStyle(e).textOverflow"), "ellipsis")

  def test_home_as_tilde(self):
    """Under the (server's) home: ~ for it."""
    home = self.sb.get("/api/state")["home"]
    def answer(route):
      r = route.fetch()
      route.fulfill(response=r, json={**r.json(), "config_path": home + "/.config/shipyard/shipyard.toml"})
    pg = self.open("#/config", wait="#cfg code", setup=lambda p: p.route("**/api/state*", answer))
    expect(pg.locator("#cfg code")).to_have_text("~/.config/shipyard/shipyard.toml")


class NarrowListTest(PageTest):
  """30 studies more than demo: a long list."""

  @classmethod
  def prepare(cls, sb):
    for i in range(1, 31):
      sb.add_study(f"s{i:02}")

  def at(self, w, h, hash_):
    self.viewport = {"width": w, "height": h}
    return self.open(hash_, wait="#run-list a.item.on")

  def rect(self, pg, sel):
    return pg.eval_on_selector(sel, "e => { const r = e.getBoundingClientRect(); return {top: r.top, bottom: r.bottom, left: r.left, right: r.right}; }")

  def test_narrow_list(self):
    pg = self.at(800, 900, "#/runs/demo")
    self.assertLessEqual(pg.eval_on_selector("#run-list", "e => e.clientHeight"), 0.35 * 900 + 1)
    self.assertLess(self.rect(pg, "#run-view")["top"], 450)
    pg = self.at(800, 900, "#/runs/s30")
    on, box = self.rect(pg, "#run-list a.item.on"), self.rect(pg, "#run-list")
    self.assertGreaterEqual(on["top"], box["top"])
    self.assertLessEqual(on["bottom"], box["bottom"])
    pg.evaluate("location.hash = '#/runs/s02'")  # (another, out of the box's sight: the box scrolled to it, not the page)
    expect(pg.locator("#run-view h3")).to_have_text("s02")
    on, box = self.rect(pg, "#run-list a.item.on"), self.rect(pg, "#run-list")
    self.assertTrue(box["top"] <= on["top"] and on["bottom"] <= box["bottom"], (on, box))
    self.assertEqual(pg.evaluate("scrollY"), 0)

  def test_wide_two_columns(self):
    pg = self.at(1280, 900, "#/runs/demo")
    self.assertGreaterEqual(self.rect(pg, "#run-view")["left"], self.rect(pg, "#run-list")["right"])


# every text node 'N[smhd] ago' (an <option>'s aside: it cannot hold a span): [its text, in a span.when with a year in
# its title, the HTML around it]
AGOS = """() => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), out = []; let n;
  while ((n = w.nextNode())) { const p = n.parentElement;
    if (!p || p.closest('option, script') || !/\\b\\d+[smhd] ago\\b/.test(n.nodeValue)) continue;
    out.push([n.nodeValue, p.matches('span.when[title]') && /\\d{4}/.test(p.title), p.parentElement.outerHTML.slice(0, 300)]); }
  return out; }"""


class AgoTitledTest(PageTest):
  """A time ago, wherever it is shown: the time itself in its title."""

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    ids = cls.sb.post("/api/build", {"builds": [{"code": "demo", "machine": "local%default", "variant": "default"}]})["ids"]
    for i in ids:
      cls.sb.wait_for(lambda i=i: cls.sb.get(f"/api/build/{i}")["state"] not in ACTIVE, 300, msg=f"build {i}")

  def agos(self, pg):
    got = pg.evaluate(AGOS)
    for text, titled, around in got:
      self.assertTrue(titled, f"{text!r} without the time: {around}")
    return got

  def test_builds(self):
    pg = self.open("#", wait="#recent .when")
    self.assertTrue(self.agos(pg))  # (the Recent 'when' cell, the cell's 'build N · …')
    pg = self.open("#demo@local%25default", wait=".hist .when")
    self.assertTrue(self.agos(pg))
    expect(pg.locator(".detail > div.meta", has_text="took").locator(".when")).to_have_count(1)  # (the build's line)

  def test_study_builds(self):
    pg = self.open("#/runs/demo/builds", wait="#run-view .when")
    self.assertTrue(self.agos(pg))


if __name__ == "__main__":
  unittest.main()
