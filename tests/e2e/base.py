"""Bases of the end-to-end tests.

ServerTest: a Sandbox and its shipyard serve for the class (self.sb, self.url; self.sb.get/post for the API).
PageTest: that, and a Chromium page per test through Playwright (skipped when Playwright is not installed):
  pg = self.open("#/runs/demo/runs")     # a fresh page there, its JavaScript errors collected (self.open(): Builds;
                                    # self.open_start(): the start page, Activity)
  ...
  self.assertNoPageErrors(pg)       # (also checked after each test)
page_modules(pg): window.shipyard, the page's modules' exports, for tests that read the page's state.
"""

from __future__ import annotations
import os
import unittest

from tests.support import SRC, Sandbox  # (first: puts src/ on sys.path)
from shipyard.common import ACTIVE

try:
  from playwright.sync_api import sync_playwright, expect
except ImportError:  # (the unit tests run without it)
  sync_playwright = expect = None

JS = SRC / "shipyard" / "static" / "js"
FILES = sorted(p.relative_to(JS).as_posix() for p in JS.rglob("*.js") if p.name != "theme0.js")  # (no module)


def page_modules(pg):
  """Installs window.shipyard (once a page): an export of any of the page's modules by name (shipyard.readStudyForm()),
  a live binding. The modules imported again by the page's own URLs, so the same instances; for tests, not page code."""
  pg.evaluate("""async files => { if (window.shipyard) return;
  const base = document.querySelector('script[type=module][src]').src;
  const ms = await Promise.all(files.map(f => import(new URL(f, base))));   // (the same URLs: the same instances)
  window.shipyard = new Proxy({}, {get: (_, k) => { const m = ms.find(m => k in m); return m && m[k]; }}); }""", FILES)


def patched(pg, glob, change):
  """The server's answer to glob (a URL's) as change(data) leaves it: the whole one, also where the page has it already or
  takes the last known, and one the page does not ask for by its ETag again."""
  def handle(route):
    r = route.request
    d = route.fetch(url=r.url.replace("kept=1", ""), headers={k: v for k, v in r.headers.items() if k != "if-none-match"}).json()
    change(d)
    route.fulfill(json=d)
  pg.route(glob, handle)


class ServerTest(unittest.TestCase):
  """One sandbox and one server for the tests of the class."""
  study = True  # (the sandbox's study demo)

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=cls.study)
    cls.prepare(cls.sb)
    cls._server = cls.sb.server()
    try:
      cls.url = cls._server.__enter__()
    except BaseException:
      cls.sb.close()
      raise

  @classmethod
  def prepare(cls, sb: Sandbox):
    """Before the server starts: more studies, files, a build (override)."""

  @classmethod
  def tearDownClass(cls):
    try:
      cls._server.__exit__(None, None, None)
      cls.sb.wait_jobs()
    finally:
      cls.sb.close()

  def build(self, code="demo", machine="local%default", variant="default", timeout=300) -> list[dict]:
    """Build code@machine:variant (and what it needs) through the server; the builds once each has ended."""
    ids = self.sb.post("/api/build", {"builds": [{"code": code, "machine": machine, "variant": variant}]})["ids"]
    return [self.sb.wait_for(lambda i=i: (b := self.sb.get(f"/api/build/{i}"))["state"] not in ACTIVE and b,
                             timeout, msg=f"build {i}") for i in ids]


@unittest.skipIf(sync_playwright is None, "Playwright is not installed (pip install playwright; playwright install chromium)")
class PageTest(ServerTest):
  """ServerTest with a browser: self.open(hash) gives a page with its errors in page.errors."""
  viewport = {"width": 1500, "height": 1100}
  channel = None  # (the small Chromium without a window; "chromium": the whole one, which has notifications)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls._pw = sync_playwright().start()
      cls.browser = cls._pw.chromium.launch(channel=cls.channel, env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": "disabled:"})  # (its notifications: not on the desktop of who runs the tests)
    except BaseException:
      cls.tearDownClass()
      raise

  @classmethod
  def tearDownClass(cls):
    try:
      if getattr(cls, "browser", None):
        cls.browser.close()
      if getattr(cls, "_pw", None):
        cls._pw.stop()
    finally:
      super().tearDownClass()

  def setUp(self):
    self.pages = []

  def tearDown(self):
    for pg in self.pages:
      errors = pg.errors
      if not pg.is_closed():
        pg.unroute_all(behavior="ignoreErrors")  # (a poll's answer a handler still has: it would fail the next test)
      pg.close()
      self.assertEqual(errors, [], "JavaScript errors on the page")

  def open(self, hash_="", wait="#nav-builds", setup=None):
    """A new page at the server's URL with this hash (none: Builds, #/builds; the start page: open_start), once its script
    has run (html[data-ready]); JavaScript errors, failed API calls and page files (/static/) that did not load in page.errors.
    setup(page): before it loads (routes)."""
    return self.open_at(hash_ or "#/builds", wait, setup)

  def open_start(self, wait="#act-now-body ul, #act-now-body p:not(.pulse)", setup=None):
    """The start page (Activity) at the server's bare address, once what is under way is drawn."""
    return self.open_at("", wait, setup)

  def open_at(self, hash_, wait, setup):
    pg = self.browser.new_page(viewport=self.viewport)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(f"pageerror: {e}"))
    pg.on("console", lambda m: m.type == "error" and pg.errors.append(f"console: {m.text}"))
    pg.on("response", lambda r: "/static/" in r.url and r.status >= 400 and pg.errors.append(f"{r.status}: {r.url}"))
    pg.on("requestfailed", lambda r: "/static/" in r.url and pg.errors.append(f"failed: {r.url} ({r.failure})"))
    pg.set_default_timeout(15000)
    self.pages.append(pg)
    if setup:
      setup(pg)
    pg.goto(self.url + "/" + hash_)
    pg.wait_for_selector("html[data-ready]", state="attached")
    if wait:
      pg.wait_for_selector(wait)
    return pg

  def assertNoPageErrors(self, pg):
    self.assertEqual(pg.errors, [], "JavaScript errors on the page")
