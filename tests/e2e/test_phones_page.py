"""Open on a phone (js/phones.js): the header's button, its QR code, the phone that scans it signed in, the phones listed and
removed; a code over; no address: why, and the command."""

import contextlib
import json
import re
import sqlite3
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
