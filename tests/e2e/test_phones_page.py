"""Open on a phone (js/phones.js): the header's button, its QR code, the phone that scans it signed in, the phones listed and
removed; a code over; no address: why, and the command."""

import contextlib
import json
import re
import sqlite3
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from tests.e2e.base import PageTest, expect
from tests.support import Sandbox

NAME = "shipyard.tail0000ff.ts.net"
SERVED = json.dumps({"Services": {"svc:shipyard": {"TCP": {"443": {"HTTPS": True}}, "Web": {f"{NAME}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:{PORT}"}}}}}}})
IPHONE = {"viewport": {"width": 375, "height": 667}, "is_mobile": True, "has_touch": True,
          "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"}


class PhonesPageTest(PageTest):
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

  def link(self, pg):
    return pg.locator(".qrlink [data-copy]").get_attribute("data-copy")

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
    ph.wait_for_selector("html[data-ready]", state="attached")
    self.assertEqual(urlparse(ph.url).path, "/")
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

  def test_not_removed_unasked(self):
    pg = self.page()
    self.phone(self.link(pg)).tap("#in")
    expect(pg.locator(".qrlist li")).to_have_count(1)
    pg.once("dialog", lambda d: d.dismiss())
    pg.click("[data-phone-out]")
    pg.wait_for_timeout(300)
    expect(pg.locator(".qrlist li")).to_have_count(1)

  def test_remove_fails(self):
    """A Remove that did not come through says so, and can be pressed again; by keyboard the focus stays in the dialog."""
    pg = self.page()
    self.phone(self.link(pg)).tap("#in")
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
        t.goto(self.phone(self.link(self.page())).url)
        t.click("#in")
        t.wait_for_selector("html[data-ready]", state="attached")
        t.click("#phone-open")
        expect(t.locator("[data-phone-out][data-here]")).to_have_count(1)
        t.once("dialog", lambda d: d.accept())
        if gone:
          with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite", timeout=30)) as db, db:
            db.execute("DELETE FROM phones")
        t.click("[data-phone-out][data-here]")
        expect(t.locator("#phones-dlg")).to_have_count(0)
        expect(t.locator("#conn-banner")).to_contain_text("Signed out")

  def test_from_another_page(self):
    """A page of another port here has the cookie sent with what it asks (the same site): no command of its is taken."""
    self.phone(self.link(self.page())).tap("#in")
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
