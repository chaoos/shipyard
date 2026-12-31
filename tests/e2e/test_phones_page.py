"""Open on a phone (js/phones.js): the header's button, its QR code, the phone that scans it signed in, the phones listed and
removed; the number it shows, typed on the computer; a code over; no address: why, and the command."""

import contextlib
import json
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from tests.e2e.base import PageTest, expect
from tests.support import Sandbox

NAME = "shipyard.tail0000ff.ts.net"
SERVED = json.dumps({"Services": {"svc:shipyard": {"TCP": {"443": {"HTTPS": True}}, "Web": {f"{NAME}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:{PORT}"}}}}}}})
IPHONE = {"viewport": {"width": 375, "height": 667}, "is_mobile": True, "has_touch": True,
          "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"}


class PhonesBase(PageTest):
  study = False

  @classmethod
  def prepare(cls, sb: Sandbox):
    sb.tailscale(SERVED)
    server = sb.server
    sb.server = lambda: server(token=True)  # (with a token: the code signs in)

  def setUp(self):
    super().setUp()
    self.sb.tailscale(SERVED)
    self.token = (self.sb.state / "token").read_text().strip()
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite", timeout=30)) as db, db:  # (none of another test's)
      db.execute("DELETE FROM phones")
    for _ in range(3):  # (nor one that waits)
      req = urllib.request.Request(f"{self.url}/api/phone/number", b"{}", {"Content-Type": "application/json", "Cookie": f"shipyard_{urlparse(self.url).port}={self.token}"})
      with contextlib.suppress(urllib.error.HTTPError):
        urllib.request.urlopen(req, timeout=30).close()

  def page(self):
    """The page on the computer, signed in; the dialog open."""
    pg = self.open_at(f"?token={self.token}#/builds", "#nav-builds", None)
    pg.click("#phone-open")
    return pg

  def phone(self, link):
    """The page a scanned link opens on a phone (its name: this server's here)."""
    u = urlparse(link)
    self.assertEqual((u.scheme, u.netloc, u.path), ("https", NAME, "/phone"))
    cx = self.browser.new_context(**IPHONE)
    self.addCleanup(cx.close)
    ph = cx.new_page()
    ph.goto(f"{self.url}/phone#{u.fragment}")
    return ph

  def let_in(self, pg, ph=None, button="#in"):
    """A phone that scanned the code pressed, its number typed on the computer; the phone, in."""
    ph = ph or self.phone(self.link(pg))
    ph.click(button)
    self.type(pg, ph)
    ph.wait_for_selector("html[data-ready]", state="attached")
    return ph

  def type(self, pg, ph):
    expect(ph.locator("#num")).to_have_text(re.compile(r"^\d{4}$"))
    pg.locator("#phone-num").press_sequentially(ph.locator("#num").inner_text())

  def link(self, pg):
    return pg.locator(".qrlink [data-copy]").get_attribute("data-copy")


class PhonesNumberTest(PhonesBase):
  def test_scan_and_remove(self):
    pg = self.page()
    expect(pg.locator(".qrpic svg")).to_be_visible()
    link = self.link(pg)
    self.assertNotIn(self.token, pg.locator("#phones-dlg").inner_html())
    ph = self.phone(link)
    self.assertLessEqual(ph.evaluate("document.documentElement.scrollWidth"), 375)
    ph.wait_for_timeout(300)
    expect(pg.locator("[data-qr-say]")).to_contain_text("2 minutes")  # (opened, not pressed: not used)
    ph.tap("#in")
    expect(ph.locator("#num")).to_be_visible()
    self.assertLessEqual(ph.evaluate("document.documentElement.scrollWidth"), 375)
    expect(pg.locator(".qrnum label")).to_have_text("iPhone, Safari waits: type the number it shows")
    expect(pg.locator("[data-qr-say]")).to_contain_text("Scanned: iPhone, Safari")
    expect(pg.locator("#phone-num")).to_be_focused()
    expect(pg.locator(".qrlist li")).to_have_count(0)
    self.type(pg, ph)
    ph.wait_for_selector("html[data-ready]", state="attached")
    self.assertEqual(urlparse(ph.url).path, "/")
    expect(pg.locator(".qrnum")).to_have_count(0)
    expect(pg.locator("[data-phone-in]")).to_be_empty()
    expect(ph.locator("#phone-open")).to_be_hidden()
    expect(pg.locator("[data-qr-say]")).to_have_text("✓ Signed in: iPhone, Safari")
    expect(pg.locator(".qrlist li")).to_have_count(1)
    again = self.phone(link)
    again.tap("#in")
    expect(again.locator("#say")).to_contain_text("used already")
    expect(again.locator("#in")).to_be_hidden()
    pg.once("dialog", lambda d: d.accept())
    pg.click("[data-phone-out]")
    expect(pg.locator(".qrlist")).to_have_count(0)
    expect(ph.locator("#conn-banner")).to_contain_text("Signed out")
    ph.reload()
    expect(ph.locator("input[name=token]")).to_be_visible()
    expect(ph.locator(".ph")).to_contain_text("Open on a phone")

  def test_another_scanned_first(self):
    """Who scanned the code off the screen waits for ever; the user's phone says so, and is in with the next code."""
    pg = self.page()
    link = self.link(pg)
    other, mine = self.phone(link), self.phone(link)
    other.tap("#in")
    expect(other.locator("#num")).to_be_visible()
    mine.tap("#in")
    expect(mine.locator("#say")).to_contain_text("used already, by this phone or another")
    expect(mine.locator("#num")).to_be_hidden()
    pg.click("[data-qr-new]")
    expect(pg.locator("[data-qr-say]")).to_contain_text("2 minutes")
    self.assertNotEqual(self.link(pg), link)
    mine = self.phone(self.link(pg))
    mine.tap("#in")
    expect(pg.locator(".qrnum label")).to_contain_text("2 devices wait")
    self.type(pg, mine)
    mine.wait_for_selector("html[data-ready]", state="attached")
    expect(pg.locator(".qrlist li")).to_have_count(1)
    other.wait_for_timeout(1500)
    expect(other.locator("#num")).to_be_visible()
    self.assertEqual(other.evaluate("async () => (await fetch('/api/state')).status"), 401)

  def test_without_a_code(self):
    """The icon on a Home Screen, signed out: a number from the token's page, typed on the computer; loaded again meanwhile, the same one."""
    pg = self.page()
    cx = self.browser.new_context(**IPHONE)
    self.addCleanup(cx.close)
    ph = cx.new_page()
    ph.goto(self.url + "/")
    ph.tap(".ph a")
    expect(ph.locator("#num")).to_be_visible()
    number = ph.locator("#num").inner_text()
    ph.reload()
    expect(ph.locator("#num")).to_have_text(number)
    expect(pg.locator(".qrnum label")).to_contain_text("iPhone, Safari waits")
    expect(pg.locator("[data-qr-say]")).to_contain_text("2 minutes")  # (the code: still there)
    self.type(pg, ph)
    ph.wait_for_selector("html[data-ready]", state="attached")
    expect(pg.locator("[data-phone-in]")).to_have_text("✓ Signed in: iPhone, Safari")
    expect(pg.locator(".qrlist li")).to_have_count(1)
    self.assertGreater(cx.cookies()[0]["expires"], time.time() + 390 * 86400)


class PhonesTypedTest(PhonesBase):
  def test_wrong_numbers(self):
    """Said, what is typed chosen for the next; three of them: begun again, on the phone too."""
    pg = self.page()
    ph = self.phone(self.link(pg))
    ph.tap("#in")
    expect(ph.locator("#num")).to_be_visible()
    wrong = f"{(int(ph.locator('#num').inner_text()) + 1) % 10000:04}"
    f = pg.locator("#phone-num")
    for left in ("2 tries left", "1 try left"):
      f.press_sequentially(wrong)
      expect(pg.locator(".qrnum .err")).to_contain_text(left)
      expect(f).to_be_focused()
      pg.wait_for_timeout(1700)  # (asked again meanwhile: what was said and chosen stays)
      expect(pg.locator(".qrnum .err")).to_contain_text(left)
    f.press_sequentially(wrong)
    expect(pg.locator("[data-qr-say]")).to_contain_text("Too many wrong numbers")
    expect(pg.locator(".qrnum")).to_have_count(0)
    expect(ph.locator("#say")).to_contain_text("A wrong number was typed too often")
    expect(ph.locator("#num")).to_be_hidden()
    pg.errors.clear()  # (the 400s, in the console)

  def test_enter_after_the_last_digit(self):
    """Out of habit: a wrong number is counted once, the right one leaves the dialog open; without a code too what became of it is said."""
    pg = self.page()
    cx = self.browser.new_context(**IPHONE)
    self.addCleanup(cx.close)
    ph = cx.new_page()
    f, said = pg.locator("#phone-num"), pg.locator("[data-phone-in]")
    for right in (False, True):
      with self.subTest(right=right):
        ph.goto(self.url + "/phone")
        expect(ph.locator("#num")).to_be_visible()
        number = ph.locator("#num").inner_text()
        wrong = f"{(int(number) + 1) % 10000:04}"
        for left in (("2 tries", "1 try", None) if not right else ("2 tries",)):
          f.press_sequentially(wrong)
          if left:
            expect(pg.locator(".qrnum .err")).to_contain_text(left)
          pg.wait_for_timeout(250)
          pg.keyboard.press("Enter")
          pg.wait_for_timeout(250)
          if left:
            expect(pg.locator(".qrnum .err")).to_contain_text(left)
        if right:
          f.press_sequentially(number)
          expect(said).to_have_text("✓ Signed in: iPhone, Safari")
          pg.keyboard.press("Enter")
        else:
          expect(said).to_contain_text("begin again on the phone")
          expect(ph.locator("#say")).to_contain_text("typed too often")
        pg.wait_for_timeout(1700)
        expect(pg.locator("#phones-dlg")).to_be_visible()
        expect(said).not_to_be_empty()
        expect(pg.locator("[data-qr-say]")).to_contain_text("2 minutes")
    pg.errors.clear()  # (the 400s)

  def test_on_a_tablet_and_without_storage(self):
    """The way in without a code on an iPad's Home Screen too, not on a computer; a browser that keeps nothing for a page shows it as well."""
    for touch, size in ((True, (820, 1180)), (False, (1280, 800))):
      cx = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=touch, is_mobile=touch)
      self.addCleanup(cx.close)
      t = cx.new_page()
      t.add_init_script("Storage.prototype.setItem = Storage.prototype.removeItem = () => { throw new Error('no'); }")
      t.goto(self.url + "/")
      expect(t.locator(".ph")).to_be_visible(visible=touch)
      if touch:
        t.click(".ph a")
        expect(t.locator("#num")).to_have_text(re.compile(r"^\d{4}$"))

  def test_no_answer_meanwhile(self):
    """Tailscale off for a moment as the phone waits: said, the number stays; back, it goes on."""
    pg = self.page()
    ph = self.phone(self.link(pg))
    ph.tap("#in")
    expect(ph.locator("#num")).to_be_visible()
    ph.route("**/api/phone/wait", lambda r: r.fulfill(status=502, body="Bad Gateway"))
    expect(ph.locator("#say")).to_contain_text("No answer")
    expect(ph.locator("#num")).to_be_visible()
    ph.unroute("**/api/phone/wait")
    expect(ph.locator("#say")).to_contain_text("Type this number")
    self.type(pg, ph)
    ph.wait_for_selector("html[data-ready]", state="attached")


class PhonesListTest(PhonesBase):
  def test_not_removed_unasked(self):
    pg = self.page()
    self.let_in(pg)
    expect(pg.locator(".qrlist li")).to_have_count(1)
    pg.once("dialog", lambda d: d.dismiss())
    pg.click("[data-phone-out]")
    pg.wait_for_timeout(300)
    expect(pg.locator(".qrlist li")).to_have_count(1)

  def test_remove_fails(self):
    """A Remove that did not come through says so, and can be pressed again; by keyboard the focus stays in the dialog."""
    pg = self.page()
    self.let_in(pg)
    out = pg.locator("[data-phone-out]")
    expect(out).to_have_count(1)
    pg.on("dialog", lambda d: d.accept())
    pg.route("**/api/phone/*/remove", lambda r: r.fulfill(status=500, json={"error": "database is locked"}))
    out.focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("[data-phone-err]")).to_have_text("iPhone, Safari is still signed in: database is locked")
    expect(out).to_be_enabled()
    self.assertTrue(out.evaluate("e => e === document.activeElement"))
    pg.unroute_all(behavior="ignoreErrors")
    pg.errors.clear()  # (the 500, in the console)
    pg.keyboard.press("Enter")
    expect(out).to_have_count(0)
    expect(pg.locator("[data-phone-err]")).to_be_empty()
    self.assertTrue(pg.evaluate("document.activeElement.matches('[data-close]')"))

  def test_removes_itself(self):
    """A device with the button (a tablet) removes itself, also when it was removed meanwhile: the dialog goes, no error."""
    for gone in (False, True):
      with self.subTest(gone=gone):
        cx = self.browser.new_context(viewport={"width": 1024, "height": 768})
        self.addCleanup(cx.close)
        t = cx.new_page()
        pg = self.page()
        t.goto(self.phone(self.link(pg)).url)
        self.let_in(pg, t)
        t.click("#phone-open")
        expect(t.locator("[data-phone-out][data-here]")).to_have_count(1)
        t.once("dialog", lambda d: d.accept())
        if gone:
          with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite", timeout=30)) as db, db:
            db.execute("DELETE FROM phones")
        t.click("[data-phone-out][data-here]")
        expect(t.locator("#phones-dlg")).to_have_count(0)
        expect(t.locator("#conn-banner")).to_contain_text("Signed out", timeout=20000)  # (removed meanwhile: with the page's next look at the state, 12 s at most)

  def test_from_another_page(self):
    """A page of another port here has the cookie sent with what it asks (the same site): no command of its is taken."""
    self.let_in(self.page())
    cx = self.browser.new_context()
    self.addCleanup(cx.close)
    other = ThreadingHTTPServer(("127.0.0.1", 0), type("Other", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None, "do_GET": lambda h: (
      h.send_response(200), h.send_header("Content-Type", "text/html"), h.end_headers(), h.wfile.write(b"<p>elsewhere"))}))
    self.addCleanup(other.server_close)
    self.addCleanup(other.shutdown)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    pg, el = cx.new_page(), cx.new_page()
    pg.goto(f"{self.url}/?token={self.token}")
    n = "async () => (await (await fetch('/api/phones')).json()).phones.length"
    self.assertEqual(pg.evaluate(n), 1)
    el.goto(f"http://127.0.0.1:{other.server_address[1]}/")
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite", timeout=30)) as db:
      pid = db.execute("SELECT id FROM phones").fetchone()[0]
    el.evaluate("u => fetch(u, {method: 'POST', mode: 'no-cors', credentials: 'include', headers: {'Content-Type': 'text/plain; x=application/json'}, body: '{}'})",
                f"{self.url}/api/phone/{pid}/remove")
    self.assertEqual(pg.evaluate(n), 1)


class PhonesCodeTest(PhonesBase):
  def test_copy_link(self):
    """Copy link, also where the browser has no clipboard for a page (plain http): copied beside an open dialog too."""
    pg = self.page()
    expect(pg.locator(".qrpic svg")).to_be_visible()
    pg.evaluate("Object.defineProperty(window, 'isSecureContext', {value: false})")
    pg.evaluate("document.addEventListener('copy', () => { window.took = document.activeElement.value; })")
    pg.click(".qrlink [data-copy]")
    self.assertEqual(pg.evaluate("window.took"), self.link(pg))

  def test_its_time_over(self):
    pg = self.page()
    old = self.link(pg)
    expect(pg.locator("[data-qr-new]")).to_be_hidden()
    pg.route(re.compile(r"/api/phones\?code="), lambda r: r.fulfill(json={"phones": [], "code": {"state": "gone"}}))
    expect(pg.locator("[data-qr-say]")).to_have_text("Its time is over.")
    pg.unroute_all(behavior="ignoreErrors")
    pg.click("[data-qr-new]")
    expect(pg.locator("[data-qr-say]")).to_contain_text("2 minutes")
    self.assertNotEqual(self.link(pg), old)

  def test_no_address(self):
    self.sb.tailscale("{}")
    pg = self.page()
    expect(pg.locator("[data-qr] .banner")).to_contain_text("does not pass shipyard on")
    self.assertRegex(pg.locator("[data-qr] [data-copy]").get_attribute("data-copy"), r"^tailscale serve --bg \d+$")
    expect(pg.locator(".qrpic")).to_have_count(0)
    self.sb.tailscale(SERVED)
    pg.click("[data-qr-new]")
    expect(pg.locator(".qrpic svg")).to_be_visible()

  def test_keyboard(self):
    """Opened by Enter, closed by Escape: the focus back on the button; nothing asked any more."""
    pg = self.open_at(f"?token={self.token}#/builds", "#nav-builds", None)
    pg.focus("#phone-open")
    pg.keyboard.press("Enter")
    expect(pg.locator(".qrpic svg")).to_be_visible()
    pg.keyboard.press("Escape")
    expect(pg.locator("#phones-dlg")).to_have_count(0)
    self.assertEqual(pg.evaluate("document.activeElement.id"), "phone-open")
    asked = []
    pg.on("request", lambda r: "/api/phones" in r.url and asked.append(r.url))
    pg.wait_for_timeout(2000)
    self.assertEqual(asked, [])
