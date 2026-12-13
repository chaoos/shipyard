"""How the page looks where it is easy to get wrong: paths shortened where they would be cut off (~ for the home
directory, '…/' and the last two parts of a long one; the full path in a title)."""

import shutil
import unittest

from tests.e2e.base import PageTest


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


if __name__ == "__main__":
  unittest.main()
