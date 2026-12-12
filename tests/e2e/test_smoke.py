"""The page loads and every view and settings tab opens without a JavaScript error."""

import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules


class SmokeTest(PageTest):
  def test_builds_view(self):
    pg = self.open("")
    expect(pg.locator("#v-builds")).to_be_visible()
    expect(pg.locator("#v-builds")).to_contain_text("demo")

  def test_config_views(self):
    for h, text in (("#/config", "local"), ("#/config/machines/local", "local"), ("#/config/codes/demo", "demo")):
      with self.subTest(view=h):
        pg = self.open(h)
        expect(pg.locator("#v-config")).to_be_visible()
        expect(pg.locator("#v-config")).to_contain_text(text)

  def test_study_settings_tabs_change_nothing(self):
    """Each settings tab of the study opens; opening them leaves the form unchanged (nothing to save)."""
    pg = self.open("#/runs/demo")
    expect(pg.locator("#v-run")).to_be_visible()
    pg.locator('[data-rtab="settings"]').first.click()
    pg.wait_for_selector("[data-sftab]")
    tabs = pg.evaluate("[...new Set([...document.querySelectorAll('[data-sftab]')].map(e => e.dataset.sftab))]")
    self.assertGreater(len(tabs), 2, tabs)
    for t in tabs:
      with self.subTest(tab=t):
        tab = pg.locator(f'.stabs [data-sftab="{t}"]')
        tab.click()
        expect(tab).to_have_class(re.compile(r"\bon\b"))
    page_modules(pg)
    self.assertEqual(pg.evaluate("shipyard.formChanges(shipyard.readStudyForm()).map(c => c[0])"), [])


if __name__ == "__main__":
  unittest.main()
