"""Bases of the end-to-end tests.

ServerTest: a Sandbox and its shipyard serve for the class (self.sb, self.url; self.sb.get/post for the API).
PageTest: that, and a Chromium page per test through Playwright (skipped when Playwright is not installed):
  pg = self.open("#/runs/demo")     # a fresh page there, its JavaScript errors collected
  ...
  self.assertNoPageErrors(pg)       # (also checked after each test)
"""

from __future__ import annotations
import unittest

from tests.support import Sandbox  # (first: puts src/ on sys.path)
from shipyard.common import ACTIVE

try:
  from playwright.sync_api import sync_playwright, expect
except ImportError:  # (the unit tests run without it)
  sync_playwright = expect = None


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

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls._pw = sync_playwright().start()
      cls.browser = cls._pw.chromium.launch()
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
      pg.close()
      self.assertEqual(errors, [], "JavaScript errors on the page")

  def open(self, hash_="", wait="#nav-builds"):
    """A new page at the server's URL with this hash; JavaScript errors, failed API calls and page files
    (/static/) that did not load in page.errors."""
    pg = self.browser.new_page(viewport=self.viewport)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(f"pageerror: {e}"))
    pg.on("console", lambda m: m.type == "error" and pg.errors.append(f"console: {m.text}"))
    pg.on("response", lambda r: "/static/" in r.url and r.status >= 400 and pg.errors.append(f"{r.status}: {r.url}"))
    pg.on("requestfailed", lambda r: "/static/" in r.url and pg.errors.append(f"failed: {r.url} ({r.failure})"))
    pg.set_default_timeout(15000)
    self.pages.append(pg)
    pg.goto(self.url + "/" + hash_)
    if wait:
      pg.wait_for_selector(wait)
    return pg

  def assertNoPageErrors(self, pg):
    self.assertEqual(pg.errors, [], "JavaScript errors on the page")
