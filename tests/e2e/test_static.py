"""The page's files under /static/<version>/: linked from / with today's version, their types, kept by the browser
only for today's version, nothing else served from there; public (no token), unlike the API. Gzip (not of the
events), ETag and 304 for / and JSON, connections kept (HTTP/1.1)."""

import gzip
import http.client
import json
import re
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from tests.e2e.base import SRC, ServerTest
from shipyard.web import Handler


def fetch(url, **headers):
  """(status, headers, body) of a GET, also for an HTTP error (a 304 too). headers: Accept_Encoding="gzip"."""
  req = urllib.request.Request(url, headers={k.replace("_", "-"): v for k, v in headers.items()})
  try:
    with urllib.request.urlopen(req, timeout=30) as r:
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
    self.assertIn(f'<script src="/static/{m.group(1)}/js/theme0.js"></script>', page)
    self.assertNotIn(f'<link rel="modulepreload" href="/static/{m.group(1)}/js/theme0.js">', page)  # (no module)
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


  def test_gzip(self):
    v = self.version()
    for path in ("/api/state", f"/static/{v}/js/main.js", f"/static/{v}/css/base.css", "/"):
      with self.subTest(path=path):
        status, headers, body = fetch(self.url + path, Accept_Encoding="gzip, deflate, br")
        self.assertEqual((status, headers["Content-Encoding"]), (200, "gzip"))
        self.assertIn("Accept-Encoding", headers["Vary"])
        self.assertEqual(int(headers["Content-Length"]), len(body))
        status, plain_headers, plain = fetch(self.url + path)
        self.assertIsNone(plain_headers["Content-Encoding"])
        if path == "/api/state":
          self.assertIn("version", json.loads(gzip.decompress(body)))
        else:
          self.assertEqual(gzip.decompress(body), plain)
        if path.endswith("main.js"):
          self.assertEqual(plain, (SRC / "shipyard/static/js/main.js").read_bytes())
          self.assertIsNone(headers["ETag"])  # (today's version is kept: no need to ask again)
    self.assertIsNone(fetch(self.url + "/api/state", Accept_Encoding="br")[1]["Content-Encoding"])
    self.assertIsNone(fetch(self.url + "/api/state", Accept_Encoding="gzip;q=0")[1]["Content-Encoding"])
    self.assertEqual(self.sb.get("/api/state")["config_path"], str(self.sb.config))  # (without gzip as before)

  def test_counts(self):
    """/api/counts (a hidden page's title, its notifications): the state's activity, each cell's newest finished job, the log's
    newest event and Needs attention's number and stamp; nothing else."""
    whole, counts = self.sb.get("/api/state"), self.sb.get("/api/counts")
    self.assertEqual(sorted(counts), ["activity", "attention", "ended", "events"])
    self.assertEqual(counts["activity"], whole["activity"])
    self.assertEqual(counts["events"], {"newest": whole["events"]["newest"]})
    self.assertEqual(counts["attention"], {k: whole["attention"][k] for k in ("n", "stamp")})
    self.assertEqual(sorted(counts["ended"]), sorted(f"{r['code']}@{m}:{r['variant']}" for r in whole["rows"] for m in r["cells"]))
    tag = fetch(self.url + "/api/counts")[1]["ETag"]
    self.assertEqual(fetch(self.url + "/api/counts", If_None_Match=tag)[::2], (304, b""))

  def test_light_state(self):
    """/api/state?light=1 (the page off Builds): all but the matrix and the list of builds."""
    light, whole = self.sb.get("/api/state?light=1"), self.sb.get("/api/state")
    for k in ("version", "config_path", "home", "connections", "activity", "token", "public", "titles", "config_mtime", "config_error", "builds_stamp"):
      self.assertIn(k, light)
      self.assertIn(k, whole)
      if k not in ("version", "connections"):
        self.assertEqual(light[k], whole[k], k)
    self.assertIs(light["light"], True)
    self.assertEqual([k for k in ("rows", "machines", "builds") if k in light], [])
    self.assertTrue(whole["rows"])
    self.assertNotIn("light", whole)
    f = self.sb.cfg_dir / "codes/demo.toml"  # (a configuration that does not read: said in both)
    was = f.read_text()
    try:
      f.write_text(was + "\nnot toml")
      light, whole = self.sb.get("/api/state?light=1"), self.sb.get("/api/state")
      self.assertTrue(light["config_error"])
      self.assertEqual((light["config_error"], light["titles"]), (whole["config_error"], whole["titles"]))
      self.assertEqual(whole["rows"], [])
    finally:
      f.write_text(was)

  def test_matrix(self):
    """/api/matrix beside the light state: the two are the whole /api/state (what a page from before asks for); as many of
    the last builds as asked for, unchanged without its body."""
    light, matrix, whole = (self.sb.get(f"/api/{p}") for p in ("state?light=1", "matrix", "state"))
    self.assertEqual(sorted(matrix), ["builds", "machines", "no_envs", "remotes_checked", "rows", "titles"])
    self.assertEqual(set(whole), {*light, *matrix} - {"light"})
    self.assertEqual([k for k in matrix if matrix[k] != whole[k]], [])
    self.assertEqual([r["code"] for r in matrix["rows"]], ["demo"])
    tag = fetch(self.url + "/api/matrix")[1]["ETag"]
    self.assertEqual(fetch(self.url + "/api/matrix", If_None_Match=tag)[::2], (304, b""))

  def test_events_not_gzipped(self):
    req = urllib.request.Request(self.url + "/api/events", headers={"Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=30) as r:
      self.assertEqual(r.headers["Content-Type"], "text/event-stream")
      self.assertIsNone(r.headers["Content-Encoding"])
      self.assertTrue(r.readline().startswith(b"data: "))

  def test_etag(self):
    for path in ("/", "/api/config"):
      with self.subTest(path=path):
        status, headers, _ = fetch(self.url + path)
        tag = headers["ETag"]
        self.assertTrue(status == 200 and tag and not tag.endswith('-gz"'), tag)
        self.assertEqual(fetch(self.url + path)[1]["ETag"], tag)  # (nothing changed: the same)
        status, headers, body = fetch(self.url + path, If_None_Match=tag)
        self.assertEqual((status, body, headers["ETag"]), (304, b"", tag))
        self.assertIsNotNone(headers["Cache-Control"])
        status, headers, body = fetch(self.url + path, Accept_Encoding="gzip")
        zipped = headers["ETag"]
        self.assertEqual(zipped, tag[:-1] + '-gz"')
        self.assertEqual(fetch(self.url + path, If_None_Match=zipped)[0], 304)  # (either encoding)
        self.assertEqual(fetch(self.url + path, If_None_Match=zipped, Accept_Encoding="gzip")[0], 304)
        self.assertEqual(fetch(self.url + path, If_None_Match='"other"')[0], 200)
    self.assertIsNone(fetch(self.url + "/static/old/js/main.js")[1]["ETag"])

  def test_keep_alive(self):
    c = http.client.HTTPConnection("127.0.0.1", int(self.url.rsplit(":", 1)[1]), timeout=30)
    try:
      c.request("GET", "/api/state")
      r = c.getresponse()
      self.assertEqual((r.status, r.version), (200, 11))
      r.read()
      sock = c.sock
      c.request("GET", "/static/v/js/main.js")
      r = c.getresponse()
      r.read()
      self.assertEqual(r.status, 200)
      self.assertIs(c.sock, sock)  # (the same connection)
      start = time.monotonic()
      for _ in range(20):  # (no wait for an ACK between headers and body: Nagle off, else ~40 ms each)
        c.request("GET", "/static/v/js/main.js")
        c.getresponse().read()
      self.assertLess(time.monotonic() - start, 0.4)
      self.assertIs(c.sock, sock)
    finally:
      c.close()

  def test_unread_post_body_closes(self):
    """A post answered without reading its body (not JSON) closes the connection: its body is no next request."""
    inner = b"GET /api/state HTTP/1.1\r\nHost: localhost\r\n\r\n"
    port = int(self.url.rsplit(":", 1)[1])
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
      s.sendall(b"POST /api/build HTTP/1.1\r\nHost: localhost\r\nContent-Type: text/plain\r\n"
                b"Content-Length: %d\r\n\r\n" % len(inner) + inner)
      got = b""
      while chunk := s.recv(65536):  # (until the server closes: a timeout fails)
        got += chunk
    self.assertTrue(got.startswith(b"HTTP/1.1 415 "), got[:100])
    self.assertEqual(got.count(b"HTTP/1.1 "), 1)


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
