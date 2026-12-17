"""The web server's answers (hub.py): which Accept-Encoding takes gzip, which If-None-Match names an ETag; what is under way
(GET /api/active: Yard.under_way)."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tests import support  # noqa: F401  (puts src/ on sys.path)
from tests.support import Sandbox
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


class UnderWayTest(unittest.TestCase):
  """What is under way, as the numbers beside Builds and Runs list it: running first, the longest first, each with its
  study's title; at most so many, the rest counted; the others counted by study, machine and state; the builds."""

  def setUp(self):
    self.sb = Sandbox(study=False)
    self.addCleanup(self.sb.close)
    self.stack = contextlib.ExitStack()
    self.stack.enter_context(self.sb.patched_env())
    self.addCleanup(self.stack.close)
    self.sb.add_study("a", 'name = "a"\ntitle = "Study A"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n\n[axes]\nn = [1, 2, 3]\n')
    self.sb.add_study("b")
    self.y = self.sb.yard()
    self.addCleanup(self.y.db.close)

  def run_(self, study, state, **cols):
    row = {"study": study, "target": "local%default", "pkey": "k", "rep": 1, "slug": "n=1", "state": state, **cols}
    return self.y.x(f"INSERT INTO runs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))[0]

  def test_order_titles_groups(self):
    done = self.run_("a", "completed", started=1, finished=2)
    pend = self.run_("a", "pending", submitted=50, queued=40)
    late = self.run_("a", "running", started=300, submitted=20, steps=json.dumps({"of": 3, "about": False, "n": 2}))
    early = self.run_("b", "running", started=100, slug="n=2")
    wait = self.run_("b", "waiting", queued=10)
    gone = self.run_("gone", "pending", submitted=60)
    pend2 = self.run_("a", "pending", submitted=45)
    x = self.y.under_way()
    self.assertNotIn(done, [r["id"] for r in x["runs"]])
    self.assertEqual([r["id"] for r in x["runs"]], [early, late, pend2, pend, gone, wait])
    self.assertEqual([(r["title"], r["since"]) for r in x["runs"]], [("b", 100), ("Study A", 300), ("Study A", 45), ("Study A", 50), (None, 60), ("b", 10)])
    self.assertEqual(x["runs"][1]["steps"], {"of": 3, "about": False, "n": 2})
    self.assertEqual(x["more"], 0)
    self.assertEqual(x["titles"], {"a": "Study A", "b": "b"})
    self.assertEqual([(g["study"], g["title"], g["state"], g["n"], g["since"]) for g in x["groups"]],
                     [("a", "Study A", "pending", 2, 45), ("b", "b", "waiting", 1, 10), ("gone", None, "pending", 1, 60)])

  def test_limit(self):
    ids = [self.run_("a", "pending", submitted=i) for i in range(5)]
    first = self.run_("b", "running", started=1000)
    x = self.y.under_way(limit=3)
    self.assertEqual([r["id"] for r in x["runs"]], [first, *ids[:2]])
    self.assertEqual(x["more"], 3)
    self.assertEqual([(g["study"], g["n"]) for g in x["groups"]], [("a", 5)])  # (all of them)

  def test_study_that_does_not_read(self):
    self.run_("b", "running", started=1)
    (self.sb.studies / "b" / "study.toml").write_text("name = [\n")
    self.assertEqual([(r["study"], r["title"]) for r in self.y.under_way()["runs"]], [("b", None)])

  def test_builds(self):
    q = self.y.x("INSERT INTO builds (code, machine, variant, state, queued) VALUES ('demo', 'local%default', 'default', 'queued', 1)")[0]
    r = self.y.x("INSERT INTO builds (code, machine, variant, state, started) VALUES ('demo', 'local%default', 'a', 'running', 2)")[0]
    self.y.x("INSERT INTO builds (code, machine, variant, state, finished) VALUES ('demo', 'local%default', 'b', 'done', 3)")
    x = self.y.under_way()
    self.assertEqual([(b["id"], b["state"], b["variant"]) for b in x["builds"]], [(r, "running", "a"), (q, "queued", "default")])


if __name__ == "__main__":
  unittest.main()
