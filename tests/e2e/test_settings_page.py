"""Configuration: Settings (js/config/settings.js): the theme (the header's button follows), the phones signed in (the dialog opened from there, one
removed), the logs' boxes, after how many hours pending is long (the server's: Needs attention), what the browser remembers
forgotten; also with a configuration that does not read; a server of before: said. (The kinds of news: test_notify_page.py, on a phone test_push_page.py.)"""

import time

from tests.e2e.base import PageTest, expect


class SettingsTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    cls.y = sb.yard()
    cls.addClassCleanup(cls.y.db.close)

  def settings(self):
    pg = self.open("#/config/settings", wait="#cfg-settings")
    expect(pg.locator("#set-hours")).to_be_visible()
    return pg

  def test_theme_and_logs(self):
    pg = self.open("#/config", wait="#cfg-list a.item")
    pg.locator('#cfg-list a.item[href="#/config/settings"]').click()
    expect(pg.locator("#cfg-settings h3")).to_have_text("Settings")
    expect(pg.locator("#cfg-list a.item.on")).to_have_attribute("href", "#/config/settings")
    self.assertIn("Settings", pg.title())
    pg.locator("input[name=set-theme][value=dark]").check()
    self.assertEqual(pg.evaluate("[document.documentElement.dataset.theme, localStorage.getItem('shipyard.theme')]"), ["dark", "dark"])
    expect(pg.locator("#theme")).to_have_text("☾")
    pg.locator("#theme").click()  # (the header's: as the system again)
    expect(pg.locator("input[name=set-theme][value=auto]")).to_be_checked()
    pg.locator("#set-logs [data-logopt=wrap]").check()
    self.assertTrue(pg.evaluate("JSON.parse(localStorage.getItem('shipyard.logopts')).wrap"))
    pg.evaluate("localStorage.setItem('shipyard.sorts', '{}')")
    with pg.expect_navigation():
      pg.locator("[data-set-forget]").click()
    expect(pg.locator("#set-logs [data-logopt=wrap]")).to_be_checked()
    self.assertIsNone(pg.evaluate("localStorage.getItem('shipyard.sorts')"))
    pg.locator("#nav-activity").click()  # (nothing here is a change not saved: not asked)
    expect(pg.locator("#v-activity")).to_be_visible()

  def test_pending_long(self):
    y = self.y
    b = y.x("INSERT INTO batches (study, kind, created) VALUES ('demo', 'collect', 1)")[0]
    j = y.x("INSERT INTO jobs (study, target, batch, state, submitted) VALUES ('demo', 'local', ?, 'queued', ?)", (b, time.time() - 5 * 3600))[0]
    y.x("INSERT INTO attempts (study, target, pkey, rep, job, state) VALUES ('demo', 'local', 'p', 1, ?, 'queued')", (j,))
    self.addCleanup(y.x, "DELETE FROM attempts WHERE job=?", (j,))
    self.addCleanup(y.x, "DELETE FROM jobs WHERE id=?", (j,))
    stuck = lambda: [x["item"] for x in self.sb.get("/api/attention")["items"] if x["kind"] == "stuck"]
    self.assertEqual(stuck(), [])
    pg = self.settings()
    pg.locator("#set-hours").fill("4")
    pg.locator("#set-server button").click()
    self.sb.wait_for(lambda: stuck() == [f"stuck:{b}"], msg="pending for long")
    pg.reload()
    expect(pg.locator("#set-hours")).to_have_value("4")
    self.assertIn("1 to 720", self.sb.post("/api/settings", {"pending_hours": "0"}, ok=False)[1]["error"])
    self.assertEqual(self.sb.get("/api/settings")["pending_hours"], 4)

  def test_typed_and_away(self):
    """The hours typed stay while the page is drawn anew, or Save has no answer; the server away as it is opened: there once it is back."""
    away = []
    pg = self.open("#/config/settings", wait="#cfg-settings", setup=lambda p: p.route("**/api/**", lambda r: r.abort() if away else r.continue_()))
    hours = pg.locator("#set-hours")
    hours.fill("48")
    pg.locator("input[name=set-theme][value=light]").check()
    expect(hours).to_have_value("48")
    away.append(1)
    pg.locator("#set-server button").click()
    expect(pg.locator("#set-server .err")).to_contain_text("Not saved")
    expect(hours).to_have_value("48")
    pg.evaluate("location.hash = '#/activity'")
    pg.evaluate("sessionStorage.setItem('x', '1')")
    away.clear()
    pg.evaluate("location.hash = '#/config/settings'")
    expect(hours).not_to_have_value("48")
    pg.unroute_all()
    pg.errors.clear()
    pg = self.open("#/activity", setup=lambda p: p.route("**/api/**", lambda r: r.abort() if away else r.continue_()))
    pg.wait_for_function("() => document.querySelector('html[data-ready]')")
    away.append(1)
    pg.evaluate("location.hash = '#/config/settings'")
    expect(pg.locator("#conn-banner")).to_contain_text("No answer")
    expect(pg.locator("#set-server .pulse")).to_be_visible()
    away.clear()
    pg.locator("#conn-banner [data-retry]").click()
    expect(pg.locator("#set-hours")).to_be_visible()
    expect(pg.locator("#set-phones")).to_contain_text("No phone is signed in.")
    pg.errors.clear()  # (no answer, as made here)

  def test_phones(self):
    self.y.x("INSERT INTO phones (key, name, at, seen) VALUES ('k', 'iPhone, Safari', 1e9, 1e9)")
    pg = self.settings()
    expect(pg.locator("#set-phones li")).to_contain_text("iPhone, Safari")
    pg.locator("#set-phones [data-phone-open]").click()
    expect(pg.locator("#phones-dlg")).to_be_visible()
    pg.keyboard.press("Escape")
    expect(pg.locator("#phones-dlg:visible")).to_have_count(0)
    pg.on("dialog", lambda d: d.accept())
    pg.locator("#set-phones [data-phone-out]").press("Enter")
    expect(pg.locator("#set-phones")).to_contain_text("No phone is signed in.")
    expect(pg.locator("#set-phones [data-phone-open]")).to_be_focused()
    self.assertEqual(self.y.q("SELECT * FROM phones"), [])

  def test_what_does_not_read(self):
    """The configuration does not: the settings are there all the same; a server of before this page: restart it."""
    pg = self.open("#/config/settings", wait="#set-hours", setup=lambda p: p.route("**/api/config", lambda r: r.fulfill(status=500, json={"error": "broken"})))
    expect(pg.locator("input[name=set-theme]")).to_have_count(3)
    pg.errors.clear()  # (the 500, as made here)
    pg = self.open("#/config/settings", wait="#cfg-settings", setup=lambda p: p.route("**/api/settings", lambda r: r.fulfill(status=404, json={"error": "Not found"})))
    expect(pg.locator("#set-server .banner")).to_contain_text("stop it and start it again")
    pg.errors.clear()
