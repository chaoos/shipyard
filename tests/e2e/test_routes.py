"""The page's history: Back and Forward over its views, and leaving changes not saved (asked; refused, the entries
stay as they were)."""

import unittest

from tests.e2e.base import PageTest, expect, page_modules

EDITOR = "#cfg-editor .editor"
ROOT = f'{EDITOR} [data-cpanel="machine"] [data-f="root"]'


def settled(pg):
  """Once the page is where the URL says (not on its way back from a step refused)."""
  pg.wait_for_function("() => !shipyard.app.undoing && location.hash === shipyard.app.lastHash")


def where(pg):
  """[hash, the entry's number, the entries]"""
  return pg.evaluate("[location.hash, history.state && history.state.n, history.length]")


def until(pg, what, msg):
  for _ in range(100):
    if what():
      return
    pg.wait_for_timeout(100)
  raise AssertionError(f"timed out: {msg}")


class HistoryTest(PageTest):
  study = False

  def test_back_refused_keeps_the_entries(self):
    """Back (and Forward) from a machine's editor with changes not saved: asked; refused, the editor stays with them,
    the entries as they were; accepted, Back goes to the entry before, and Forward on to the ones after it."""
    pg = self.open("")
    page_modules(pg)
    pg.locator("#nav-config").click()
    pg.locator('#cfg-list a.item[href="#/config/machines/local"]').click()
    pg.wait_for_selector(ROOT)
    pg.locator("#nav-run").click()
    expect(pg.locator("#v-run")).to_be_visible()
    pg.evaluate("history.back()")
    pg.wait_for_selector(ROOT)
    settled(pg)
    here = where(pg)  # (the entries: the page's 4, and the one before it, about:blank)
    self.assertEqual(here[:2], ["#/config/machines/local", 2])
    pg.locator(ROOT).fill("/elsewhere")
    self.assertTrue(pg.evaluate("shipyard.dirtyHere()"))
    asked, answer = [], {"accept": False}
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if answer["accept"] else d.dismiss()))
    for step in ("history.back()", "history.forward()"):
      n = len(asked)
      pg.evaluate(step)
      until(pg, lambda: len(asked) > n, f"asked on {step}")
      settled(pg)
      self.assertEqual(where(pg), here, step)
      expect(pg.locator(ROOT)).to_have_value("/elsewhere")
    self.assertEqual(len(asked), 2, asked)
    self.assertIn("Discard the changes", asked[0])
    # accepted: the entry before (not this one again), the ones after it still there
    answer["accept"] = True
    pg.evaluate("history.back()")
    pg.wait_for_function("() => location.hash === '#/config'")
    settled(pg)
    self.assertEqual(where(pg), ["#/config", 1, here[2]])
    self.assertEqual(len(asked), 3, asked)
    pg.evaluate("history.forward()")
    expect(pg.locator(ROOT)).to_have_value(str(self.sb.root))
    settled(pg)
    pg.evaluate("history.forward()")
    expect(pg.locator("#v-run")).to_be_visible()
    settled(pg)
    self.assertEqual(where(pg), ["#/runs", 3, here[2]])
    self.assertEqual(len(asked), 3, asked)

  def test_builds_link_from_no_hash_is_numbered(self):
    """The Builds link on Builds with no hash ('#': the same location.hash, a new entry) has its number too, so a step
    over it refused comes back to where it was."""
    pg = self.open("")
    page_modules(pg)
    pg.locator("#nav-builds").click()
    until(pg, lambda: pg.evaluate("location.href.endsWith('#')"), "the entry '#'")
    self.assertEqual(where(pg)[1], 1)
    pg.locator("#nav-config").click()
    pg.locator('#cfg-list a.item[href="#/config/machines/local"]').click()
    pg.wait_for_selector(ROOT)
    settled(pg)
    here = where(pg)
    self.assertEqual(here[:2], ["#/config/machines/local", 3])
    pg.locator(ROOT).fill("/elsewhere")
    asked, answer = [], {"accept": False}
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if answer["accept"] else d.dismiss()))
    pg.evaluate("history.go(-2)")
    until(pg, lambda: asked, "asked")
    settled(pg)
    self.assertEqual(where(pg), here)
    expect(pg.locator(ROOT)).to_have_value("/elsewhere")
    answer["accept"] = True
    pg.evaluate("history.go(-2)")
    expect(pg.locator("#v-builds")).to_be_visible()
    settled(pg)
    self.assertEqual(where(pg), ["", 1, here[2]])

  def test_hash_typed_in_refused_goes_back(self):
    """A hash typed in (a new entry) with changes not saved, refused: back to the editor, the entry typed in after it."""
    pg = self.open("#/config/machines/local", wait=ROOT)
    page_modules(pg)
    pg.locator(ROOT).fill("/elsewhere")
    asked = []
    pg.on("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    pg.evaluate("location.hash = '#/runs'")
    until(pg, lambda: asked, "asked")
    settled(pg)
    self.assertEqual(where(pg)[:2], ["#/config/machines/local", 0])
    expect(pg.locator(ROOT)).to_have_value("/elsewhere")
    self.assertTrue(pg.evaluate("!document.querySelector('#v-config').hidden"))


if __name__ == "__main__":
  unittest.main()
