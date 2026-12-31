"""The page pulled down on a phone and let go (js/pull.js): loaded again, from an iPhone's Home Screen only (navigator.standalone,
said here by the test). Touches as the browser gets them from a screen (CDP)."""

from tests.e2e import test_phone as phone
from tests.e2e.base import expect, page_modules

HOME = "Object.defineProperty(navigator, 'standalone', {value: true});"
COUNTS = "**/api/counts"


class PullBase(phone.PhoneBase):
  def home(self, hash_="#/activity", size=phone.PORTRAIT, wait="#act-log-body", script=HOME):
    """The page opened by its icon; a mark in it that a page loaded again has not."""
    pg = self.phone(hash_, size, wait, lambda pg: script and pg.add_init_script(script))
    page_modules(pg)
    pg.evaluate("window.was = 1")
    pg.cdp = pg.context.new_cdp_session(pg)
    self.asked = []
    pg.on("dialog", self.answer)
    self.say = True
    return pg

  def answer(self, d):
    self.asked.append((d.type, d.message))
    if self.say:
      d.accept()
    else:
      d.dismiss()

  def finger(self, pg, what, *at):
    pg.cdp.send("Input.dispatchTouchEvent", {"type": what, "touchPoints": [{"x": x, "y": y} for x, y in at]})

  def pull(self, pg, by=160, at=(200, 200), side=0, up=True, wait=0):
    """A finger down there, drawn down by so much (and to the side), in steps, let go."""
    x, y = at
    self.finger(pg, "touchStart", at)
    pg.wait_for_timeout(wait)
    for i in range(1, 9):
      self.finger(pg, "touchMove", (x + side * i / 8, y + by * i / 8))
    if up:
      self.finger(pg, "touchEnd")

  def told(self, pg, sel, moves, wait=0, up=True):
    """A finger on it as an iPhone tells of one, each px (Chromium keeps back the first ones): whether a move was prevented."""
    return pg.evaluate("""async ([sel, moves, wait, up]) => {
      const el = document.querySelector(sel), r = el.getBoundingClientRect(), x = r.left + 5, y = r.top + 5;
      const send = (type, dx, dy) => { const t = new Touch({identifier: 1, target: el, clientX: x + dx, clientY: y + dy});
        return el.dispatchEvent(new TouchEvent(type, {bubbles: true, cancelable: true, touches: type === 'touchend' ? [] : [t], changedTouches: [t]})); };
      send('touchstart', 0, 0);
      let ok = true;
      for (const [k, [dx, dy]] of moves.entries()) { ok = send('touchmove', dx, dy) && ok; if (!k && wait) await new Promise(f => setTimeout(f, wait)); }
      if (up) send('touchend', ...moves.at(-1));
      return !ok; }""", [sel, moves, wait, up])

  def assertLoaded(self, pg):
    pg.wait_for_function("window.was === undefined && 'ready' in document.documentElement.dataset")

  def assertStays(self, pg):
    pg.wait_for_timeout(500)
    self.assertEqual(pg.evaluate("window.was"), 1)
    expect(pg.locator("#pull")).to_have_count(0)


class PullTest(PullBase):
  def test_pulled_and_let_go(self):
    """Loaded again where it was; the sign says what letting go does, on the screen and below the header."""
    for size in (phone.PORTRAIT, phone.SMALL, phone.LANDSCAPE):
      for hash_, wait in (("#/activity", "#act-log-body"), ("#/builds", "#matrix td.cell"), ("#/runs/demo/settings", "#run-view h3"), ("#/config", "#cfg-list a.item")):
        with self.subTest(size=size, page=hash_):
          pg = self.home(hash_, size, wait)
          at = pg.evaluate("location.hash")
          self.pull(pg, 50, up=False)
          sign = pg.locator("#pull")
          expect(sign).to_contain_text("Pull to reload")
          self.finger(pg, "touchMove", (200, 340))
          expect(sign).to_contain_text("Let go to reload")
          self.assertEqual(pg.evaluate("scrollY"), 0)
          b, head = sign.bounding_box(), pg.locator("header").bounding_box()
          self.assertGreaterEqual(b["y"], head["y"] + head["height"])
          self.assertGreaterEqual(b["x"], 0)
          self.assertLessEqual(b["x"] + b["width"], size[0])
          self.finger(pg, "touchEnd")
          self.assertLoaded(pg)
          self.assertEqual(pg.evaluate("location.hash"), at)
          expect(sign).to_have_count(0)
          self.assertEqual(self.asked, [])


class PullNotTest(PullBase):
  def test_not_far_enough_or_taken_back(self):
    pg = self.home()
    self.pull(pg, 100)
    self.assertStays(pg)
    self.pull(pg, 200, up=False)
    self.finger(pg, "touchMove", (200, 230))
    self.finger(pg, "touchEnd")
    self.assertStays(pg)
    self.pull(pg, 200, up=False)
    self.finger(pg, "touchStart", (200, 400), (300, 400))  # (a second finger)
    self.finger(pg, "touchEnd")
    self.assertStays(pg)
    self.pull(pg, 200, up=False)
    self.finger(pg, "touchCancel")
    self.assertStays(pg)

  def test_what_is_no_pull(self):
    """Sideways, held first, the page scrolled down, text chosen, a dialog open, a box scrolled down."""
    pg = self.home("#/builds", wait="#matrix td.cell")
    self.pull(pg, 150, side=220, at=(100, 200))
    self.assertStays(pg)
    self.pull(pg, 200, wait=700)
    self.assertStays(pg)
    pg.evaluate("document.body.style.minHeight = '3000px'")
    self.scroll(pg, 400)
    self.pull(pg, 150)
    self.assertStays(pg)
    self.assertLess(pg.evaluate("scrollY"), 400)  # (it scrolls, as ever)
    self.scroll(pg, 0)
    pg.evaluate("getSelection().selectAllChildren(document.querySelector('#v-builds h2'))")
    self.pull(pg, 200)
    self.assertStays(pg)
    pg.evaluate("getSelection().removeAllRanges()")
    pg.evaluate("""() => { const d = document.createElement('dialog'); d.id = 'dlg'; d.innerHTML = '<p>text</p>'; document.body.append(d); d.showModal(); }""")
    self.pull(pg, 200)
    self.assertStays(pg)
    pg.evaluate("""() => { document.querySelector('#dlg').remove(); const d = document.createElement('div'); d.id = 'box';
      d.style.cssText = 'height: 300px; overflow: auto'; d.innerHTML = '<p style="height: 2000px">text</p>'; document.querySelector('#v-builds').prepend(d); d.scrollTop = 900; }""")
    self.pull(pg, 200)
    self.assertStays(pg)
    pg.wait_for_timeout(400)
    pg.evaluate("document.querySelector('#box').scrollTop = 0")
    self.pull(pg, 200)
    self.assertLoaded(pg)


class PullSlipTest(PullBase):
  def test_the_first_pixels(self):
    """A finger that slips as it lands: a tap stays one, a strip and the page scroll, a pull is one all the same."""
    pg = self.home()
    sign = pg.locator("#pull")
    for moves, wait in (([[0, 1]], 0), ([[1, 6]], 0), ([[0, 1], [40, 3], [150, 5]], 0), ([[0, 1], [0, -60], [0, -200]], 0), ([[0, 1], [0, 90], [0, 200]], 700)):
      with self.subTest(moves=moves, wait=wait):
        self.assertFalse(self.told(pg, "#theme", moves, wait, up=False), "kept from the browser")
        expect(sign).to_have_count(0)
        self.told(pg, "#theme", moves, wait)
        self.assertStays(pg)
    for first in ([1, 0], [0, -1]):
      with self.subTest(first=first):
        self.assertFalse(self.told(pg, "#theme", [first, [2, 30], [3, 90], [3, 150]]))
        self.assertLoaded(pg)
        page_modules(pg)
        pg.evaluate("window.was = 1")

  def test_a_field_and_a_list_of_its_own(self):
    """The end of what is chosen in a field dragged; a list that keeps its scrolling to itself (the open one of Configuration), at its top."""
    pg = self.home("#/builds", wait="#matrix td.cell")
    pg.evaluate("""() => document.querySelector('#v-builds').insertAdjacentHTML('afterbegin', `<textarea id="tx" rows="9">one two</textarea>
      <div id="own" style="height: 200px; overflow: auto; overscroll-behavior: contain"><p style="height: 900px">text</p></div>`)""")
    self.told(pg, "#own p", [[0, 30], [0, 150]])
    self.assertStays(pg)
    pg.evaluate("document.querySelector('#tx').focus({preventScroll: true}); document.querySelector('#tx').select()")
    self.told(pg, "#tx", [[0, 30], [0, 150]])
    self.assertStays(pg)
    pg.evaluate("document.activeElement.blur()")
    self.told(pg, "#tx", [[0, 30], [0, 150]])
    self.assertLoaded(pg)

  def test_drawn_anew_under_the_finger(self):
    """What the finger went down on gone from the page as it pulls (a live update): the pull goes on."""
    pg = self.home()
    self.pull(pg, 60, up=False)
    expect(pg.locator("#pull")).to_contain_text("Pull to reload")
    self.assertTrue(pg.evaluate("() => { const e = document.elementFromPoint(200, 200), m = e.closest('main'); m.innerHTML = m.innerHTML; return !e.isConnected || e === m; }"))
    self.finger(pg, "touchMove", (200, 360))
    expect(pg.locator("#pull")).to_contain_text("Let go to reload")
    self.finger(pg, "touchEnd")
    self.assertLoaded(pg)

  def test_the_user_goes_on(self):
    """The answer long in coming, a finger down again meanwhile: not loaded again under what was begun; pulled again, it is."""
    pg = self.home()
    held = []
    pg.route(COUNTS, lambda r: held.append(r))
    self.pull(pg)
    expect(pg.locator("#pull")).to_contain_text("Reloading")
    pg.wait_for_timeout(200)
    pg.locator("#act-log-h").tap()
    expect(pg.locator("#pull")).to_have_count(0)
    self.assertEqual(len(held), 1)
    pg.unroute(COUNTS)
    self.assertStays(pg)
    expect(pg.locator("#conn-banner .banner")).to_have_count(0)
    self.pull(pg)
    self.assertLoaded(pg)


class PullAskedTest(PullBase):
  def test_no_answer(self):
    """The server gone, or Tailscale's 502 in its place: the page stays, says so, and can be pulled again."""
    pg = self.home()
    for how in (lambda r: r.abort(), lambda r: r.fulfill(status=502, body="Bad Gateway")):
      pg.route("**/api/**", how)
      self.pull(pg)
      expect(pg.locator("#conn-banner")).to_contain_text("No answer from shipyard serve")
      self.assertStays(pg)
      pg.unroute("**/api/**")
      pg.locator("#conn-banner button", has_text="Retry now").tap()
      expect(pg.locator("#conn-banner .banner")).to_have_count(0)
    pg.route(COUNTS, lambda r: r.fulfill(status=401, json={"error": "token"}))  # (signed out: loaded, it asks for the token)
    self.pull(pg)
    self.assertLoaded(pg)

  def test_not_saved(self):
    """Asked, once; refused, all as it was."""
    for hash_, wait, field, value in (("#/runs/demo/settings", "#study-form", "#study-form :is(textarea, input:not([type]), input[type=text]):visible", "7"),
                               ("#/config/codes/demo", "#cfg-editor .editor", "#cfg-editor .editor input[type=text]:visible, #cfg-editor .editor input:not([type]):visible", "/elsewhere")):
      with self.subTest(page=hash_):
        pg = self.home(hash_, wait=wait)
        f = pg.locator(field).first
        f.fill(value)
        f.blur()
        self.assertTrue(pg.evaluate("shipyard.dirtyHere()"))
        self.scroll(pg, 0)
        self.say = False
        self.pull(pg, at=(200, 300))
        self.assertStays(pg)
        self.assertEqual([t for t, _ in self.asked], ["confirm"])
        self.assertEqual(f.input_value(), value)
        self.say = True
        self.pull(pg, at=(200, 300))
        self.assertLoaded(pg)
        self.assertEqual([t for t, _ in self.asked], ["confirm", "confirm"])

  def test_only_from_the_home_screen(self):
    """In a tab, and on a wide screen, it is the browser's."""
    pg = self.home(script=None)
    self.pull(pg, 200, up=False)
    expect(pg.locator("#pull")).to_have_count(0)
    self.finger(pg, "touchEnd")
    self.assertStays(pg)
    pg = self.home(size=(1180, 820))
    self.pull(pg, 200)
    self.assertStays(pg)
