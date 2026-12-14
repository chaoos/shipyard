"""The web server's answers (hub.py): which Accept-Encoding takes gzip, which If-None-Match names an ETag."""

import unittest

from tests import support  # noqa: F401  (puts src/ on sys.path)
from shipyard.hub import accepts_gzip, etag_matches, zippable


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


if __name__ == "__main__":
  unittest.main()
