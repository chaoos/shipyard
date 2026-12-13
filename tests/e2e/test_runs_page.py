"""The Runs view: switching study (the list's highlight and the new study loading at once; a late answer of the study
left dropped)."""

import unittest

from tests.e2e.base import PageTest, expect, page_modules


class StudySwitchTest(PageTest):
  """Another study chosen: the list and the pane say so at once, its buttons gone; the old study's answers dropped."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("other")

  def header(self, pg, name):
    expect(pg.locator("#run-view h3")).to_have_text(name)
    expect(pg.locator("#run-view [data-run=poll]")).to_be_visible()

  def test_switch_shows_the_new_study_loading(self):
    pg = self.open("#/runs/demo", wait="#run-view [data-run=poll]")
    self.header(pg, "demo")
    held = []
    pg.route("**/api/study/other*", lambda r: held.append(r))
    pg.locator("#run-list a.item", has_text="other").click()
    expect(pg.locator("#run-list a.item.on")).to_have_attribute("href", "#/runs/other")
    expect(pg.locator("#run-view h3")).to_have_text("other")
    expect(pg.locator("#run-view")).to_contain_text("loading…")
    expect(pg.locator("#run-view [data-run]")).to_have_count(0)
    pg.wait_for_timeout(300)
    self.assertTrue(held)
    for r in held:
      r.continue_()
    pg.unroute("**/api/study/other*")  # (a request held meanwhile: let through)
    self.header(pg, "other")
    expect(pg.locator("#run-view .pulse")).to_have_count(0)

  def test_late_answer_of_the_old_study_dropped(self):
    held = []
    pg = self.open("#/runs/demo", wait="#run-list a.item:has-text('other')",
                   setup=lambda p: p.route("**/api/study/demo*", lambda r: held.append(r)))
    expect(pg.locator("#run-view h3")).to_have_text("demo")  # (loading: its title from the list)
    pg.locator("#run-list a.item", has_text="other").click()
    self.header(pg, "other")
    self.assertTrue(held)
    with pg.expect_response(lambda r: "/api/study/demo" in r.url):
      for r in held:
        r.continue_()
    pg.unroute("**/api/study/demo*")  # (a request held meanwhile: let through)
    pg.wait_for_timeout(500)  # (its answer would be drawn by now; read once: a later poll would draw other again)
    self.assertEqual(pg.locator("#run-view h3").text_content(), "other")
    self.assertEqual(pg.locator("#run-list a.item.on").get_attribute("href"), "#/runs/other")
    self.assertEqual(pg.locator("#run-banner").inner_html(), "")

  def test_buttons_of_another_study_do_nothing(self):
    """A button drawn for demo, clicked once other is the study chosen (not drawn yet): nothing sent."""
    pg = self.open("#/runs/demo", wait="#run-view [data-run=poll]")
    page_modules(pg)
    sent = []
    pg.on("request", lambda r: "/poll" in r.url and sent.append(r.url))
    pg.evaluate("shipyard.app.runSel = 'other'")
    pg.locator("#run-view [data-run=poll]").click()
    pg.wait_for_timeout(500)
    self.assertEqual(sent, [])


if __name__ == "__main__":
  unittest.main()
