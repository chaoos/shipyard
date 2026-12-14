"""The web server's answers (hub.py): which Accept-Encoding takes gzip, which If-None-Match names an ETag."""

import io
import tempfile
import unittest
from pathlib import Path

from tests import support  # noqa: F401  (puts src/ on sys.path)
from shipyard.hub import BaseHandler, accepts_gzip, etag_matches, zippable


class GzipTest(unittest.TestCase):
  def test_accepts_gzip(self):
    self.assertTrue(accepts_gzip("gzip, deflate, br"))
    self.assertTrue(accepts_gzip("br;q=1.0, gzip;q=0.5"))
    self.assertTrue(accepts_gzip("GZIP"))
    self.assertFalse(accepts_gzip("br"))
    self.assertFalse(accepts_gzip("gzip;q=0"))
    self.assertFalse(accepts_gzip("gzip; q=0.000"))
    self.assertFalse(accepts_gzip("x-gzip2"))
    self.assertFalse(accepts_gzip(""))
    self.assertFalse(accepts_gzip(None))

  def test_zippable(self):
    for t in ("application/json", "text/html; charset=utf-8", "text/javascript; charset=utf-8", "text/css", "image/svg+xml"):
      self.assertTrue(zippable(t), t)
    for t in ("text/event-stream", "image/png", "application/octet-stream"):
      self.assertFalse(zippable(t), t)


class EtagTest(unittest.TestCase):
  def test_etag_matches(self):
    self.assertTrue(etag_matches('"a-b-gz"', '"a-b"'))
    self.assertTrue(etag_matches('"a-b"', '"a-b"'))
    self.assertTrue(etag_matches('"x", "a-b"', '"a-b"'))
    self.assertTrue(etag_matches('"a-b"', '"a-b-gz"'))
    self.assertFalse(etag_matches('W/"x"', '"a-b"'))
    self.assertFalse(etag_matches('"a"', '"a-b"'))
    self.assertTrue(etag_matches('*', '"a"'))
    self.assertFalse(etag_matches(None, '"a"'))
    self.assertFalse(etag_matches("", '"a"'))


class SendPathTest(unittest.TestCase):
  """A file sent as it is: its length, and nothing written when it cannot be read (the connection is kept)."""

  def handler(self):
    h = BaseHandler.__new__(BaseHandler)
    h.request_version, h.requestline, h.command, h.close_connection, h.wfile = "HTTP/1.1", "GET /x HTTP/1.1", "GET", False, io.BytesIO()
    return h

  def test_send_path(self):
    with tempfile.TemporaryDirectory() as d:
      f = Path(d) / "a.txt"
      f.write_bytes(b"hello")
      h = self.handler()
      h.send_path(f, "text/plain")
      head, body = h.wfile.getvalue().split(b"\r\n\r\n", 1)
      self.assertIn(b"Content-Length: 5", head)
      self.assertEqual((body, h.close_connection), (b"hello", False))
      h = self.handler()
      with self.assertRaises(OSError):  # (a directory: no headers sent before the error)
        h.send_path(Path(d), "text/plain")
      self.assertEqual(h.wfile.getvalue(), b"")


if __name__ == "__main__":
  unittest.main()
