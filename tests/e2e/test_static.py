"""The page's files under /static/<version>/: linked from / with today's version, their types, kept by the browser
only for today's version, nothing else served from there; public (no token), unlike the API."""

import re
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from tests.e2e.base import ServerTest
from shipyard.web import Handler


def fetch(url):
  """(status, headers, body) of a GET, also for an HTTP error."""
  try:
    with urllib.request.urlopen(url, timeout=30) as r:
      return r.status, r.headers, r.read()
  except urllib.error.HTTPError as e:
    return e.code, e.headers, e.read()


class StaticTest(ServerTest):
  study = False

  def version(self):
    _, _, body = fetch(self.url + "/")
    page = body.decode()
    m = re.search(r'<script type="module" src="/static/([0-9a-f]{12})/js/main\.js"></script>', page)
    self.assertTrue(m, page[-500:])
    self.assertIn(f'<link rel="stylesheet" href="/static/{m.group(1)}/css/base.css">', page)
    self.assertIn(f'<link rel="modulepreload" href="/static/{m.group(1)}/js/lib/util.js">', page)
    self.assertNotIn("{{", page)
    return m.group(1)

  def test_page_links_todays_files(self):
    status, headers, _ = fetch(self.url + "/")
    self.assertEqual(status, 200)
    self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
    self.assertEqual(headers["Cache-Control"], "no-cache")
    self.assertEqual(self.version(), self.version())

  def test_js_and_css(self):
    v = self.version()
    for js, text in (("main.js", b" from './lib/util.js';"), ("lib/util.js", b"export const $ = s => document.querySelector(s);")):
      with self.subTest(js=js):
        status, headers, body = fetch(f"{self.url}/static/{v}/js/{js}")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/javascript; charset=utf-8")
        self.assertIn("immutable", headers["Cache-Control"])
        self.assertIn(text, body)
    for css in ("base", "detail", "lists", "study"):
      with self.subTest(css=css):
        status, headers, _ = fetch(f"{self.url}/static/{v}/css/{css}.css")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/css; charset=utf-8"))
        self.assertIn("immutable", headers["Cache-Control"])

  def test_old_version_not_kept(self):
    status, headers, _ = fetch(self.url + "/static/old/js/main.js")
    self.assertEqual(status, 200)
    self.assertEqual(headers["Cache-Control"], "no-cache")

  def test_nothing_else(self):
    v = self.version()
    for path in ("js/nosuch.js", "../web.py", "../common.py", "index.html", "css/../../web.py", "js/page.py",
                 "%2e%2e/web.js"):
      with self.subTest(path=path):
        status, _, _ = fetch(f"{self.url}/static/{v}/{path}")
        self.assertEqual(status, 404)


class StaticPublicTest(unittest.TestCase):
  """With a token: the page's files are served without it, the API is not."""

  @classmethod
  def setUpClass(cls):
    cls.server = s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    s.hub, s.public, s.allowed_hosts, s.token, s.cookie = None, False, (), "secret", "shipyard_test"
    threading.Thread(target=s.serve_forever, daemon=True).start()
    cls.url = f"http://127.0.0.1:{s.server_address[1]}"

  @classmethod
  def tearDownClass(cls):
    cls.server.shutdown()
    cls.server.server_close()

  def test_static_without_token(self):
    status, headers, _ = fetch(self.url + "/static/v/js/main.js")
    self.assertEqual((status, headers["Content-Type"]), (200, "text/javascript; charset=utf-8"))
    self.assertEqual(fetch(self.url + "/static/v/css/base.css")[0], 200)

  def test_api_and_page_need_it(self):
    self.assertEqual(fetch(self.url + "/api/state")[0], 401)
    status, _, body = fetch(self.url + "/")
    self.assertEqual(status, 200)
    self.assertIn(b'name="token"', body)  # the token prompt, not the page
    self.assertNotIn(b"/static/", body)


if __name__ == "__main__":
  unittest.main()
