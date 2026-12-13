"""What every view has: the toasts (a stack at the bottom; an error stays until closed, hovering pauses the others)."""

import unittest

from tests.e2e.base import PageTest, expect, page_modules

LONG = 60000  # (ms: a toast that stays for the test)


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


if __name__ == "__main__":
  unittest.main()
