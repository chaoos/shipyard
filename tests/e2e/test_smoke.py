"""The page loads and every view and settings tab opens without a JavaScript error, and none shows 'undefined',
'[object Object]' or 'NaN'."""

import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules


JUNK = re.compile(r"\bundefined\b|\[object Object\]|\bNaN\b")  # (a value the page did not have, written as text)


class SmokeTest(PageTest):
  def assertNoJunk(self, pg, where):
    """The text shown (innerText: what is visible) has no value the page did not have."""
    text = pg.evaluate("document.body.innerText")
    self.assertEqual([text[max(0, m.start() - 60):m.end() + 20] for m in JUNK.finditer(text)], [], f"{where}: junk in the text")

  def test_builds_view(self):
    pg = self.open("")
    expect(pg.locator("#v-builds")).to_be_visible()
    expect(pg.locator("#v-builds")).to_contain_text("demo")
    self.assertNoJunk(pg, "builds")
    pg.locator("#matrix td.cell").first.click()
    expect(pg.locator("#detail h3")).to_be_visible()
    self.assertNoJunk(pg, "a cell")

  def test_config_views(self):
    for h, text in (("#/config", "local"), ("#/config/machines/local", "local"), ("#/config/codes/demo", "demo")):
      with self.subTest(view=h):
        pg = self.open(h)
        expect(pg.locator("#v-config")).to_be_visible()
        expect(pg.locator("#v-config")).to_contain_text(text)
        self.assertNoJunk(pg, h)

  def test_study_settings_tabs_change_nothing(self):
    """Each settings tab of the study opens; opening them leaves the form unchanged (nothing to save)."""
    pg = self.open("#/runs/demo")
    expect(pg.locator("#v-run")).to_be_visible()
    expect(pg.locator("#run-view h3")).to_contain_text("demo")
    for t in ("runs", "builds", "process", "plot", "results"):
      with self.subTest(rtab=t):
        pg.locator(f'[data-rtab="{t}"]').first.click()
        expect(pg.locator(f'[data-rtab="{t}"]').first).to_have_class(re.compile(r"\bon\b"))
        expect(pg.locator("#run-view .pulse")).to_have_count(0)
        self.assertNoJunk(pg, t)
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
    page_modules(pg)
    self.assertEqual(pg.evaluate("shipyard.formChanges(shipyard.readStudyForm()).map(c => c[0])"), [])


if __name__ == "__main__":
  unittest.main()
