"""Notifications in a phone's app (js/push.js, the worker's part in web_app.py): the switch in Activity, the browser's address made and
looked at each time; a signal (the browser's own, by its debugger) asks the server and shows what is new, something in any case; a tap on it opens what
it is about. The push service is a proxy here that takes no signal: nothing goes out."""

import hashlib
import json
import re
import socketserver
import threading
import time
from urllib.parse import urlparse

from tests.e2e.base import PageTest, expect

KEY = "k" * 43
# the browser's part, which would ask Google for an address: one made here, kept as the browser keeps it
STUB = """Object.defineProperty(navigator, 'standalone', {value: true});
  if (window.PushManager) {
    const made = () => { const s = JSON.parse(localStorage.getItem('test.sub') || 'null'); return s && {endpoint: s.endpoint, options: {applicationServerKey: new Uint8Array(s.key).buffer},
      unsubscribe: async () => { localStorage.removeItem('test.sub'); return true; }}; };
    PushManager.prototype.getSubscription = async () => made();
    PushManager.prototype.subscribe = async o => {
      if (localStorage.getItem('test.sub')) throw new DOMException('another key', 'InvalidStateError');
      const n = +(localStorage.getItem('test.n') || 0) + 1; localStorage.setItem('test.n', n);
      localStorage.setItem('test.sub', JSON.stringify({endpoint: `https://fcm.googleapis.com/fcm/send/n${n}`, key: [...new Uint8Array(o.applicationServerKey)]})); return made(); };
  }"""
SHOWN = "async () => (await (await navigator.serviceWorker.ready).getNotifications()).map(n => [n.title, n.body, n.data.tag, n.data.href, n.silent])"


class Proxy(socketserver.StreamRequestHandler):
  def handle(self):
    self.server.asked.append(self.rfile.readline().decode().split()[:2])
    self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")


class PushBase(PageTest):
  study, channel = False, "chromium"

  @classmethod
  def prepare(cls, sb):
    p = cls.proxy = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Proxy)
    p.daemon_threads, p.asked = True, []
    threading.Thread(target=p.serve_forever, daemon=True).start()
    cls.addClassCleanup(lambda: (p.shutdown(), p.server_close()))
    server, env = sb.server, sb.env
    sb.server = lambda: server(token=True)
    sb.env = lambda **more: env(**{"https_proxy": f"http://127.0.0.1:{p.server_address[1]}", **more})
    cls.y = sb.yard()
    cls.addClassCleanup(cls.y.db.close)

  def setUp(self):
    super().setUp()
    self.proxy.asked.clear()
    for t in ("phones", "phone_push", "news"):
      self.y.x(f"DELETE FROM {t}")
    self.y.x("INSERT INTO phones (key, name, at, seen) VALUES (?, 'iPhone, Safari', ?, ?)", (hashlib.sha256(KEY.encode()).hexdigest(), time.time(), time.time()))

  def app(self, allow=True, cookie=KEY, script=STUB, setup=None, wait=None):
    """The app on a phone, signed in."""
    cx = self.browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    self.addCleanup(cx.close)
    if allow:
      cx.grant_permissions(["notifications"], origin=self.url)
    cx.add_cookies([{"name": f"shipyard_{urlparse(self.url).port}", "value": cookie, "url": self.url, "httpOnly": True, "sameSite": "Strict"}])
    cx.add_init_script(script)
    if setup:
      setup(cx)
    pg = cx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(f"pageerror: {e}"))
    self.pages.append(pg)
    pg.set_default_timeout(8000)
    if wait:
      pg.goto(self.url + "/#/activity")
      pg.wait_for_selector(wait)
    else:
      self.load(pg)
    return pg

  def load(self, pg):
    with pg.expect_response("**/api/push"):
      pg.goto(self.url + "/#/activity") if pg.url == "about:blank" else pg.reload()
    pg.wait_for_selector("html[data-ready]", state="attached")
    pg.wait_for_selector("#act-push:not([hidden]) :is(input:not([disabled]), .meta)")

  def row(self):
    rows = self.y.q("SELECT endpoint, told, error FROM phone_push")
    return rows[0] if rows else None

  def until(self, what, timeout=15):
    end = time.time() + timeout
    while not (got := what()) and time.time() < end:
      time.sleep(.1)
    self.assertTrue(got)
    return got

  def on(self, pg):
    pg.locator("#act-push input").tap()
    expect(pg.locator("#act-push .pushsay")).to_be_visible()
    expect(pg.locator("#act-push input")).to_be_checked()

  def wake(self, pg, times=1):
    """The signal, as the browser gets it from its push service: empty; until the worker is through with it (asked for the notifications
    while one is just being shown, Chrome loses it: so they are looked at after, once)."""
    def worker():
      pg.wait_for_timeout(50)
      return next((w for w in reversed(pg.context.service_workers) if w.evaluate("typeof news") == "function"), None)
    w = self.until(worker)
    w.evaluate("() => { self.through = 0; self.was ||= news; self.news = async came => { try { await was(came); } finally { through++; } }; }")
    cdp = pg.context.new_cdp_session(pg)
    ids = []
    cdp.on("ServiceWorker.workerRegistrationUpdated", lambda e: ids.extend(r["registrationId"] for r in e["registrations"]))
    cdp.send("ServiceWorker.enable")
    self.until(lambda: pg.wait_for_timeout(50) or ids)
    for _ in range(times):
      cdp.send("ServiceWorker.deliverPushMessage", {"origin": self.url, "registrationId": ids[-1], "data": ""})
    cdp.detach()
    self.until(lambda: pg.wait_for_timeout(50) or w.evaluate("through") == times)
    pg.wait_for_timeout(300)

  def shown(self, pg):
    return pg.evaluate(SHOWN)


class PushSwitchTest(PushBase):
  def test_the_switch(self):
    """Off till it is tapped; on: the address at the server, the first signal sent (here: refused, said); so after a reload; off again."""
    pg = self.app()
    box = pg.locator("#act-push input")
    expect(pg.locator("#act-push label")).to_have_text("Notify me on this phone")
    expect(box).not_to_be_checked()
    expect(pg.locator("#act-notify")).to_be_hidden()
    self.on(pg)
    expect(pg.locator("#act-push .err")).to_contain_text("fcm.googleapis.com cannot be reached from this computer")
    self.assertEqual((self.proxy.asked, self.row()["endpoint"]), ([["CONNECT", "fcm.googleapis.com:443"]], "https://fcm.googleapis.com/fcm/send/n1"))
    self.load(pg)
    expect(box).to_be_checked()
    self.assertEqual(self.row()["endpoint"], "https://fcm.googleapis.com/fcm/send/n1")
    box.tap()
    expect(box).not_to_be_checked()
    self.until(lambda: self.row() is None)
    self.until(lambda: pg.evaluate("localStorage.getItem('test.sub')") is None)
    self.load(pg)
    expect(box).not_to_be_checked()
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 390)

  def test_on_again_by_itself(self):
    """The browser lost its address, the server dropped it, or signs by another key: a new one, when the app is opened."""
    pg = self.app()
    self.on(pg)
    pg.evaluate("localStorage.removeItem('test.sub')")
    self.load(pg)
    expect(pg.locator("#act-push input")).to_be_checked()
    self.assertEqual(self.row()["endpoint"][-2:], "n2")
    self.y.x("DELETE FROM phone_push")
    self.load(pg)
    self.assertEqual(self.row()["endpoint"][-2:], "n3")
    self.assertEqual(len(self.y.q("SELECT * FROM news")), 1)  # (that they are on: said once)
    pg.evaluate("localStorage.setItem('test.sub', JSON.stringify({endpoint: 'https://fcm.googleapis.com/fcm/send/n3', key: [4, 5]}))")
    self.load(pg)
    self.assertEqual(self.row()["endpoint"][-2:], "n4")

  def test_not_allowed(self):
    """The phone's own switch off: said where it is, the server told; a phone in by the token: why."""
    pg = self.app(allow=False, script=STUB + "Object.defineProperty(Notification, 'permission', {get: () => localStorage.getItem('test.perm') || 'granted'});")
    self.on(pg)
    pg.evaluate("localStorage.setItem('test.perm', 'denied')")
    pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # (back from the phone's settings)
    expect(pg.locator("#act-push")).to_contain_text("switched off on this phone")
    expect(pg.locator("#act-push .pushsay")).to_have_count(0)
    self.load(pg)
    expect(pg.locator("#act-push")).to_contain_text("switched off on this phone")
    self.assertIsNone(self.row())
    pg = self.app(cookie=(self.sb.state / "token").read_text().strip())
    expect(pg.locator("#act-push")).to_contain_text("signed in by the token")
    pg.locator("#act-push a").tap()
    expect(pg.locator("#num")).to_have_text(re.compile(r"^\d{4}$"))

  def test_off_stays_off(self):
    """Switched off while the page still looks whether it is on, and the browser does not let go of its address: off, also when it is opened again."""
    pg = self.app()
    self.on(pg)
    held = []
    pg.route("**/api/push", lambda r: held.append(r))
    pg.evaluate("PushManager.prototype.getSubscription = async () => ({endpoint: 'x', unsubscribe: async () => { throw new Error('no'); }}); document.dispatchEvent(new Event('visibilitychange'))")
    self.until(lambda: pg.wait_for_timeout(50) or held)
    pg.locator("#act-push input").tap()
    pg.wait_for_timeout(200)
    held[0].continue_()
    expect(pg.locator("#act-push input:not([disabled])")).not_to_be_checked()
    expect(pg.locator("#act-push .err")).to_have_count(0)
    self.assertIsNone(self.row())
    pg.unroute_all()
    self.load(pg)
    expect(pg.locator("#act-push input")).not_to_be_checked()
    self.assertIsNone(self.row())

  def test_a_worker_of_before(self):
    """The app was opened with one that knows no signals: the new one is there before the first signal is asked for."""
    old = []
    pg = self.app(setup=lambda cx: cx.route("**/sw.js", lambda r: old.append(1) or r.fulfill(content_type="application/javascript", body="self.addEventListener('install', () => self.skipWaiting()); self.addEventListener('activate', e => e.waitUntil(clients.claim())); self.addEventListener('fetch', () => {});")))
    self.assertTrue(old)
    pg.context.unroute_all()
    self.on(pg)
    self.wake(pg)
    self.assertEqual(len(self.shown(pg)), 1)

  def test_a_tab_of_the_phone(self):
    """No app: where they are said."""
    pg = self.app(script="", wait="#act-notify .meta")
    expect(pg.locator("#act-notify")).to_contain_text("add shipyard to its Home Screen")
    expect(pg.locator("#act-push")).to_be_hidden()


class PushKindsTest(PushBase):
  def test_which(self):
    """Settings in the app: the same switch, which kinds of news this phone wants (kept with it, the browser's own choice is another's), one to try."""
    pg = self.app()
    self.on(pg)
    pg.locator("#act-push a").tap()
    expect(pg.locator("#set-notify [data-push]")).to_be_checked()
    expect(pg.locator("#set-notify h4")).to_contain_text("this phone")
    kinds = lambda: json.loads(self.y.q("SELECT kinds FROM phones")[0]["kinds"] or "{}")
    pg.locator("#set-notify [data-kind=job_ok]").tap()
    pg.locator("#set-notify [data-kind=build_done]").tap()
    self.until(lambda: kinds() == {"job_ok": True, "build_done": False})
    self.assertIsNone(pg.evaluate("localStorage.getItem('shipyard.notify.kinds')"))
    pg.evaluate("location.hash = '#/activity'")
    self.load(pg)
    pg.evaluate("location.hash = '#/config/settings'")
    expect(pg.locator("#set-notify [data-kind=job_ok]")).to_be_checked()
    expect(pg.locator("#set-notify [data-kind=build_done]")).not_to_be_checked()
    self.wake(pg)
    pg.evaluate("navigator.serviceWorker.ready.then(r => r.getNotifications()).then(l => l.forEach(n => n.close()))")
    self.y.event("build_done", "code", "demo", "build 8 on local done", {"builds": [8]}, who="shipyard")
    self.y.event("build_failed", "code", "demo", "build 9 on local failed", {"builds": [9]}, who="shipyard")
    self.until(lambda: self.y.q("SELECT 1 FROM news WHERE what='build_failed'"))
    self.wake(pg)
    self.assertEqual([n[1] for n in self.shown(pg)], ["build 9 on local failed"])
    pg.route("**/api/push/kinds", lambda r: r.abort())  # (not kept: the tick as it was, each time)
    for _ in range(2):
      pg.locator("#set-notify [data-kind=job_started]").tap()
      expect(pg.locator("#set-notify .err[role=alert]")).to_contain_text("Not kept")
      expect(pg.locator("#set-notify [data-kind=job_started]")).not_to_be_checked()
    pg.unroute_all()
    self.proxy.asked.clear()
    pg.locator("#set-notify [data-push-try]").tap()
    self.until(lambda: self.proxy.asked)
    pg.locator("#set-notify [data-kinds-reset]").tap()
    self.until(lambda: kinds() == {})
    expect(pg.locator("#set-notify [data-kind=build_done]")).to_be_checked()
    pg.locator("#set-notify [data-push]").tap()
    self.until(lambda: self.row() is None)
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 390)
    self.assertEqual(pg.errors, [])


class PushSignalTest(PushBase):
  def test_a_signal(self):
    """What is new, asked for by the worker with the phone's key; one signal too many: the last again, silent; the page opened: said no more."""
    pg = self.app()
    self.on(pg)
    self.wake(pg)
    self.assertEqual(self.shown(pg), [["shipyard", "Notifications are on: what is done or failed is said here.", "shipyard-on", "#/activity", False]])
    self.assertTrue(self.row()["told"])
    self.wake(pg)
    self.assertEqual([n[4] for n in self.shown(pg)], [True])
    self.y.event("build_failed", "code", "demo", "build 7 on local failed", {"builds": [7]}, who="shipyard")
    self.until(lambda: len(self.proxy.asked) > 0 and self.y.q("SELECT 1 FROM news WHERE what='build_failed'"))
    self.wake(pg)
    self.assertIn(["code demo", "build 7 on local failed", "shipyard-event-" + str(self.y.q("SELECT MAX(id) AS n FROM events")[0]["n"]), "#/build/7", False], self.shown(pg))
    self.assertEqual(len(self.shown(pg)), 2)
    self.y.event("build_done", "code", "demo", "build 8 on local done", {"builds": [8]}, who="shipyard")
    new = self.until(lambda: self.y.q("SELECT id FROM news WHERE what='build_done'"))[0]["id"]
    self.assertLess(self.row()["told"], new)
    self.load(pg)
    self.until(lambda: self.row()["told"] == new)

  def test_two_signals_at_once(self):
    """The second while the server has not answered the first: each thing is there once."""
    pg = self.app()
    self.on(pg)
    asked = []
    pg.context.route("**/api/push/news", lambda r: (asked.append(1), pg.wait_for_timeout(700), r.continue_()))
    self.wake(pg, times=2)
    self.assertEqual(len(asked), 2)
    self.assertEqual([n[2] for n in self.shown(pg)], ["shipyard-on"])

  def test_the_computer_away(self):
    """No answer, or signed out: something all the same; what it was once there is an answer, that one gone."""
    pg = self.app()
    self.on(pg)
    pg.context.set_offline(True)
    self.wake(pg)
    self.assertIn("is Tailscale on here?", self.shown(pg)[0][1])
    pg.context.set_offline(False)
    self.load(pg)  # (opened: what is new is in sight)
    pg.wait_for_timeout(500)
    self.assertEqual(self.shown(pg), [])
    pg.context.set_offline(True)
    self.wake(pg)
    self.assertEqual(len(self.shown(pg)), 1)
    pg.context.set_offline(False)
    self.wake(pg)
    self.assertEqual([n[2] for n in self.shown(pg)], ["shipyard-on"])
    self.y.x("DELETE FROM phones")
    self.wake(pg)
    self.assertEqual(["signed out" in n[1] for n in self.shown(pg)], [True])  # (those of before gone: what they are about is no longer for this phone)

  def test_a_tap(self):
    """Opens what it is about, in the app that is open."""
    pg = self.app()
    self.on(pg)
    self.wake(pg)
    w = pg.context.service_workers[0]
    w.evaluate("""async () => { const [n] = await registration.getNotifications(); await registration.showNotification('x', {tag: 'x', data: {href: '#/builds'}}); n.close();
      const [x] = await registration.getNotifications({tag: 'x'}); self.dispatchEvent(new NotificationEvent('notificationclick', {notification: x})); }""")
    expect(pg.locator("#v-builds")).to_be_visible()
    self.assertEqual(len(pg.context.pages), 1)

  def test_a_tap_on_a_phone_that_opens_the_app_where_it_starts(self):
    """An iPhone before iOS 26 may not lead the app to the notification's address (WebKit bug 263687): the page looks which one it was. Once; one it was led to: not again."""
    pg = self.app()
    self.on(pg)
    self.wake(pg)
    tap = """async ([href, led]) => { if (!led) self.open = async () => null; await registration.showNotification('x', {tag: 'x', data: {href}});
      const [x] = await registration.getNotifications({tag: 'x'}); self.dispatchEvent(new NotificationEvent('notificationclick', {notification: x})); }"""
    kept = "async () => !!await (await caches.open('shipyard-tap')).match('/tap')"
    w = pg.context.service_workers[0]
    w.evaluate(tap, ["#/config/machines/local", True])
    expect(pg.locator("#v-config")).to_be_visible()
    entries = pg.evaluate("history.length")
    pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    self.until(lambda: not pg.evaluate(kept))
    self.assertEqual((pg.evaluate("location.hash"), pg.evaluate("history.length")), ("#/config/machines/local", entries))
    w.evaluate(tap, ["#/builds", False])
    self.until(lambda: pg.evaluate(kept))
    pg.evaluate("window.dispatchEvent(new Event('focus'))")  # (in front again, as it was)
    expect(pg.locator("#v-builds")).to_be_visible()
    self.until(lambda: not pg.evaluate(kept))
    w.evaluate(tap, ["#/config/machines/local", False])
    self.until(lambda: pg.evaluate(kept))
    pg.goto("about:blank")
    pg.goto(self.url + "/")  # (started: at its first page)
    expect(pg.locator("#v-config")).to_be_visible()

  def test_not_in_a_browser(self):
    pg = self.open_at(f"?token={(self.sb.state / 'token').read_text().strip()}#/activity", "#act-log-body", None)
    expect(pg.locator("#act-push")).to_be_hidden()
    expect(pg.locator("#act-notify")).to_be_visible()


