"""What a title says, by touch (lib/hold.js): a finger held on something, a disabled button tapped. Touches as the browser
gets them from a screen (CDP), on a phone and on a tablet; a mouse sees nothing new."""

import re

from tests.e2e import test_phone as phone
from tests.e2e import test_points_page as points
from tests.e2e.base import expect, page_modules

TABLET = (820, 1180)  # (no phone: the wide page, touched)
# (what a browser asks before its own menu, or before text is chosen: whether the page kept it from that)
ASKS = """([e, type]) => { const ev = new MouseEvent(type, {bubbles: true, cancelable: true}); e.dispatchEvent(ev); return ev.defaultPrevented; }"""
MIDDLE = "e => { e.scrollIntoView({block: 'center', inline: 'center'}); const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }"


class TouchTitlesTest(phone.PhoneBase):
  HASH = f"#/runs/{points.NAME}/points"

  @classmethod
  def prepare(cls, sb):
    points.PointsGridTest.prepare.__func__(cls, sb)
    sb.add_study("odd", phone.ODD)

  def grid(self, size=phone.PORTRAIT, setup=None):
    pg = self.phone(self.HASH, size, "table.pgrid", setup)
    page_modules(pg)
    return pg

  def down(self, loc, ms=0):
    """A finger on it, for so long; where."""
    pg = loc.page
    x, y = loc.evaluate(MIDDLE)
    pg.wait_for_timeout(120)  # (scrolled there: over)
    pg.cdp = getattr(pg, "cdp", None) or pg.context.new_cdp_session(pg)
    self.finger(pg, "touchStart", x, y)
    pg.wait_for_timeout(ms)
    return x, y

  def finger(self, pg, what, *at):
    pg.cdp.send("Input.dispatchTouchEvent", {"type": what, "touchPoints": [{"x": at[0], "y": at[1]}] if at else []})

  def up(self, pg):
    self.finger(pg, "touchEnd")
    pg.wait_for_timeout(200)  # (a click it would make: there by now)

  def hold(self, loc, ms=700):
    self.down(loc, ms)
    self.up(loc.page)

  def tip(self, pg):
    return pg.locator(".tipbox")

  def assertSaid(self, loc, title=None):
    """The one box, all of it on the screen, with the title of it and its lines."""
    pg = loc.page
    title = title or loc.get_attribute("title")
    expect(self.tip(pg)).to_have_count(1)
    expect(self.tip(pg)).to_be_visible()
    self.assertEqual(self.tip(pg).inner_text(), title)
    b, size = self.tip(pg).bounding_box(), pg.viewport_size
    self.assertGreaterEqual(min(b["x"], b["y"]), 0)
    self.assertLessEqual(b["x"] + b["width"], size["width"])
    self.assertLessEqual(b["y"] + b["height"], size["height"])
    return b

  def assertNone(self, pg):
    expect(self.tip(pg)).to_have_count(0)

  def chosen(self, pg):
    return pg.evaluate("shipyard.app.ptChosen.size")

  def test_a_square_held(self):
    """Its state and why, in a box beside it while the finger is still down; not chosen by it, the tap after it chooses."""
    for size in (phone.PORTRAIT, phone.SMALL, phone.LANDSCAPE, TABLET):
      with self.subTest(size=size):
        pg = self.grid(size)
        qs = pg.locator("table.pgrid .q[data-sq]")
        x, y = self.down(qs.nth(1), 700)
        self.assertIn("\n", qs.nth(1).get_attribute("title"))
        b = self.assertSaid(qs.nth(1))
        self.assertFalse(b["x"] <= x <= b["x"] + b["width"] and b["y"] <= y <= b["y"] + b["height"], "under the finger")
        self.assertEqual(self.tip(pg).get_attribute("role"), "status")
        self.up(pg)
        self.assertSaid(qs.nth(1))
        self.assertEqual(self.chosen(pg), 0)
        self.assertIsNone(qs.nth(1).get_attribute("style"))
        self.hold(qs.nth(3))  # (another: only that one's)
        self.assertSaid(qs.nth(3))
        self.assertEqual(self.chosen(pg), 0)
        qs.nth(1).tap()
        self.assertNone(pg)
        self.assertEqual(self.chosen(pg), 1)
        qs.nth(1).tap()
        self.assertEqual(self.chosen(pg), 0)
        self.assertEqual(pg.evaluate("(ids => ids.length - new Set(ids).size)([...document.querySelectorAll('[id]')].map(e => e.id))"), 0)

  def test_the_click_that_comes_nevertheless(self):
    """A browser that makes a click of it all the same: that one goes no further, the next one does, a second after or at once."""
    pg = self.grid(setup=lambda pg: pg.add_init_script("addEventListener('touchend', ev => ev.stopImmediatePropagation(), true); addEventListener('click', () => { window.clicks = (window.clicks || 0) + 1; }, true)"))
    q = pg.locator("table.pgrid .q[data-sq]").nth(1)
    self.hold(q)
    self.assertEqual((pg.evaluate("window.clicks"), self.chosen(pg)), (1, 0))
    self.assertSaid(q)
    q.tap()
    self.assertEqual((pg.evaluate("window.clicks"), self.chosen(pg)), (2, 1))

  def test_a_tap_or_a_move_is_none(self):
    pg = self.grid()
    q = pg.locator("table.pgrid .q[data-sq]").nth(1)
    self.hold(q, 150)
    self.assertNone(pg)
    self.assertEqual(self.chosen(pg), 1)
    x, y = self.down(q)
    self.finger(pg, "touchMove", x + 14, y)  # (moved a little, then held)
    pg.wait_for_timeout(700)
    self.assertNone(pg)
    self.up(pg)
    was = pg.evaluate("scrollY")
    x, y = self.down(q, 100)
    for i in range(1, 9):
      self.finger(pg, "touchMove", x, y - 15 * i)
    pg.wait_for_timeout(700)
    self.assertGreater(pg.evaluate("scrollY"), was)
    self.assertNone(pg)
    self.up(pg)
    self.assertNone(pg)

  def test_closed(self):
    """By a tap beside it, Escape (only it: what is chosen stays, a range begun too), scrolling, another page; not by a
    list that scrolls elsewhere, nor by the page drawn anew."""
    pg = self.grid()
    q = pg.locator("table.pgrid .q[data-sq]").nth(1)
    pg.locator(".ptbar.still [data-ptact='range']").tap()
    self.hold(q)
    pg.keyboard.press("Escape")
    self.assertNone(pg)
    self.assertTrue(pg.evaluate("!!shipyard.app.ptRange"))
    pg.keyboard.press("Escape")
    self.assertFalse(pg.evaluate("!!shipyard.app.ptRange"))
    self.hold(q)
    title = q.get_attribute("title")
    pg.evaluate("""() => { const d = document.createElement('div'); d.style.cssText = 'height: 20px; overflow: auto'; d.innerHTML = '<p>1<p>2<p>3<p>4'; document.body.append(d); d.scrollTop = 30; }""")
    pg.evaluate("shipyard.renderRun()")
    pg.wait_for_timeout(150)
    self.assertSaid(q, title)
    self.tip(pg).tap()  # (in it: it stays)
    self.assertSaid(q, title)
    pg.evaluate("scrollBy(0, 40)")
    self.assertNone(pg)
    self.hold(q)
    pg.locator("#theme").tap()
    self.assertNone(pg)
    for away in ("shipyard.go({view: 'config'})", "history.back()"):
      pg = self.grid()
      pg.evaluate("shipyard.go({view: 'activity'}); shipyard.go({view: 'run', study: null})" if "back" in away else "0")
      self.hold(pg.locator("#theme"))
      self.assertSaid(pg.locator("#theme"))
      pg.evaluate(away)
      self.assertNone(pg)

  def test_a_disabled_button_tapped(self):
    """It says why; tapped on what is written in it too. One without a title, and one that is on: nothing said."""
    for size in (phone.PORTRAIT, phone.LANDSCAPE, TABLET):
      with self.subTest(size=size):
        pg = self.grid(size)
        pg.locator("table.pgrid .q[data-sq]").nth(1).tap()
        off = pg.locator(".ptbar.on [data-ptact]:disabled").first
        self.hold(off, 40)
        self.assertRegex(off.get_attribute("title"), "None of the chosen")
        self.assertSaid(off)
        self.assertEqual(self.chosen(pg), 1)
        off.evaluate("e => { e.innerHTML = `<span>${e.textContent}</span>`; }")
        self.hold(off.locator("span"), 40)
        self.assertSaid(off)
        off.evaluate("e => e.removeAttribute('title')")
        self.hold(off, 40)
        self.assertNone(pg)

  def assertWhy(self, loc, why):
    """Off, and why it is said, tapped and held; nothing of it to a mouse."""
    expect(loc).to_be_disabled()
    for ms in (40, 700):
      self.hold(loc, ms)
      self.assertSaid(loc, why)
    self.assertNotIn(why, loc.get_attribute("title") or "")

  def test_why_a_button_is_off(self):
    """Nothing changed, nothing ticked, still at it, the first page: said by the button itself, not its title (Save's: its key)."""
    pg = self.phone(f"#/runs/{points.NAME}/process", wait="#pp-editor")
    for tab, bs in (("process", ("[data-ppsave]", "[data-pprevert]")), ("plot", ("[data-plsave]", "[data-plrevert]"))):
      pg.goto(f"{self.url}/#/runs/{points.NAME}/{tab}")
      for b in bs:
        self.assertWhy(pg.locator(b), "Nothing changed since it was saved")
    pg.goto(f"{self.url}/#/runs/{points.NAME}/settings/where")
    pg.locator('[data-stoml="toml"]').tap()
    for b in ("[data-stomlsave]", "[data-stomlrevert]"):
      self.assertWhy(pg.locator(b), "Nothing changed since it was saved")
    pg.goto(f"{self.url}/#/runs/odd/settings/varies")
    self.assertWhy(pg.locator("[data-ptpage='prev']"), "This is the first page")
    pg.locator("[data-ptpage='next']").tap()
    self.assertWhy(pg.locator("[data-ptpage='next']"), "This is the last page")

  def test_why_run_is_off(self):
    pg = self.grid()
    wait = []
    pg.route("**/plan", lambda r: wait.append(r))
    pg.locator(".svhead [data-ptact='collect']").tap()
    go = pg.locator("dialog [data-pcgo]")
    self.assertWhy(go, "The plan is still being worked out")
    wait.pop().continue_()
    expect(go).to_be_enabled()
    pg.unroute("**/plan")
    for t in pg.locator("dialog [data-pcstate]").all():
      t.set_checked(False)
    self.assertWhy(go, "No state ticked: nothing to run")

  def test_why_clean_up_is_off(self):
    """Nothing ticked; a study never run: nothing there, said in the dialog too (not an error)."""
    pg = self.grid()
    go = pg.locator("dialog [data-clgo]")
    pg.locator(".svhead [data-ptact='clean']").tap()
    expect(pg.locator("dialog [data-clkind]").first).to_be_visible()
    for t in pg.locator("dialog [data-clkind]").all():
      t.set_checked(False)
    self.assertWhy(go, "Nothing ticked to clean up")
    pg = self.phone("#/runs/odd/points", wait="table.pgrid")
    pg.locator(".svhead [data-ptact='clean']").tap()
    expect(pg.locator("dialog [data-clbody]")).to_have_text(re.compile("^Nothing to clean up: every attempt"))
    self.assertWhy(pg.locator("dialog [data-clgo]"), "Nothing to clean up")

  def test_no_effect_here_tapped(self):
    """Delete of a machine that codes name (aria-disabled): said beside it, not in a toast as well."""
    pg = self.phone("#/config/machines/local", wait="#cfg-editor [data-cfg=delete]")
    b = pg.locator("#cfg-editor [data-cfg=delete]")
    expect(b).to_have_attribute("aria-disabled", "true")
    self.hold(b, 40)
    self.assertSaid(b)
    expect(pg.locator(".toast")).to_have_count(0)

  def test_in_a_dialog(self):
    """In front of it, read and scrolled in it; Escape closes the box, then the dialog."""
    pg = self.grid()
    pg.locator(".svhead [data-scopy]").tap()
    d = pg.locator("dialog[open]")
    expect(d).to_be_visible()
    expect(d.locator("[data-cid]")).to_be_enabled()  # (what it copies is in: its buttons drawn anew by then)
    b = d.locator("button[value=no]")
    b.evaluate("e => { e.title = Array.from({length: 90}, (_, i) => `line ${i}`).join('\\n'); }")
    self.down(b)
    expect(self.tip(pg)).to_be_visible()  # (however slow the machine: let go of only then, else it is a tap on Cancel)
    self.up(pg)
    box = self.assertSaid(b)
    self.assertTrue(self.tip(pg).evaluate("e => { const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }"))
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] - 20
    self.finger(pg, "touchStart", x, y)  # (a long one: scrolled in itself)
    for i in range(1, 9):
      self.finger(pg, "touchMove", x, y - 15 * i)
    self.up(pg)
    self.assertGreater(self.tip(pg).evaluate("e => e.scrollTop"), 40)
    expect(d).to_be_visible()
    pg.keyboard.press("Escape")
    self.assertNone(pg)
    expect(d).to_be_visible()
    pg.keyboard.press("Escape")
    expect(d).to_have_count(0)

  def test_the_browsers_own_menu(self):
    """Not over what says its title (a link neither followed); there for a link without one, for text in a log and in a field."""
    pg = self.phone("#/builds", wait="#mfbtn")
    pg.locator("#mfbtn").tap()  # (the filter's field)
    pg.evaluate("""() => { document.querySelector('#v-builds').insertAdjacentHTML('afterbegin', `<div id="t" title="around"><a id="t1" href="#/config" title="where">a link</a><br>
      <pre id="t3">a log <b id="t4" title="a word">word</b></pre></div><p><a id="t2" href="#/config">a link</a></p>`); }""")
    asks = lambda s, *types: [pg.evaluate(ASKS, [pg.locator(s).element_handle(), t]) for t in types]
    for s, text in (("#t1", "where"), ("#t4", "a word"), ("#mq", None)):
      with self.subTest(what=s):
        self.down(pg.locator(s))
        self.assertEqual(asks(s, "selectstart", "contextmenu"), [True, True])  # (the browser's hold came before ours: shown at once)
        self.assertSaid(pg.locator(s), text)
        self.up(pg)
        self.assertSaid(pg.locator(s), text)
    self.assertEqual(pg.evaluate("location.hash"), "#/builds")
    pg.locator("#mq").fill("demo")
    for s in ("#t2", "#t3", "#mq"):
      with self.subTest(what=s):
        self.down(pg.locator(s), 700)
        self.assertEqual(asks(s, "selectstart", "contextmenu"), [False, False])
        self.assertNone(pg)
        self.finger(pg, "touchCancel")
    pg.locator("#t1").tap()
    expect(pg.locator("#nav-config")).to_have_attribute("aria-current", "page")

  def test_a_mouse_sees_nothing_new(self):
    """Held, right clicked, on a disabled button: as before; on a screen with touch too."""
    for pg in (self.open(self.HASH, wait="table.pgrid"), self.grid(TABLET)):
      page_modules(pg)
      q = pg.locator("table.pgrid .q[data-sq]").nth(1)
      x, y = q.evaluate(MIDDLE)
      pg.mouse.move(x, y)
      pg.mouse.down()
      pg.wait_for_timeout(700)
      self.assertNone(pg)
      self.assertIsNone(q.get_attribute("style"))
      self.assertFalse(pg.evaluate(ASKS, [q.element_handle(), "contextmenu"]))
      pg.mouse.up()
      self.assertEqual(self.chosen(pg), 1)
      off = pg.locator(".ptbar.on [data-ptact]:disabled").first
      pg.mouse.click(*off.evaluate(MIDDLE))
      pg.wait_for_timeout(100)
      self.assertNone(pg)
