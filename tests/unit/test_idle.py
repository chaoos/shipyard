"""What a server costs while its pages are only open (31-speed.md's idle numbers): three pages, their event streams and their
polls, nothing changed meanwhile: no answer made anew, no body sent again (304, the state's too), no git but the clones' stamps; a real server
so, with a study of 60 runs: its share of a core."""

from __future__ import annotations
import contextlib
import http.client
import os
import socket
import subprocess
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests.support import Sandbox, free_port

from shipyard import looks
from shipyard.web import Handler

N = 60  # the runs of the study open
STUDY = 'name = "big"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n\n[axes]\nn = [{}]\n'
SEEN = "%7B%7D"  # ({}: what the page has looked at, in this browser)
# what a page with the study open asks every few seconds (Runs: the list, the plan; Verify's or Results' part), the matrix
# beside (the nav's counts); the kept ones (kept=1) with the ETag they had
POLLS = [f"/api/state?light=1&seen={SEEN}", "/api/matrix?limit=50&kept=1", "/api/studies?kept=1", "/api/study/big?kept=1",
         "/api/study/big/verify?kept=1", "/api/study/big/results?data=current&kept=1"]


def big(sb: Sandbox):
  """The study 'big': N points, a completed run of each."""
  sb.add_study("big", STUDY.format(", ".join(map(str, range(1, N + 1)))))
  with sb.patched_env():
    y = sb.yard()
    for i in range(1, N + 1):
      sb.add_run(y, "big", f"n={i}")
    y.db.close()


class Pages:
  """Three pages of the server at port: their event streams open, their polls asked as a page asks them."""

  def __init__(self, port, n=3):
    self.port, self.tags, self.streams = port, [{} for _ in range(n)], []
    for _ in range(n):
      c = socket.create_connection(("127.0.0.1", port), timeout=60)
      c.sendall(f"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
      threading.Thread(target=self.drain, args=(c,), daemon=True).start()
      self.streams.append(c)

  @staticmethod
  def drain(c):
    with contextlib.suppress(OSError):
      while c.recv(4096):
        pass

  def ask(self, tab, path) -> tuple[int, bool]:
    """(status, working: the last known given, the new one being made)."""
    c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
    tag = self.tags[tab].get(path)
    c.request("GET", path, headers={"If-None-Match": tag} if tag else {})
    r = c.getresponse()
    r.read()
    c.close()
    if r.getheader("ETag"):
      self.tags[tab][path] = r.getheader("ETag")
    return r.status, r.getheader("X-Shipyard-Working") == "1" or r.status == 202

  def round(self) -> dict:
    """Each page's polls once: {path: [status of each page]}."""
    out = {p: [] for p in POLLS}
    for tab in range(len(self.tags)):
      for p in POLLS:
        out[p].append(self.ask(tab, p))
    return out

  def ready(self, timeout=120):
    """Until every answer is there as it is now (none being made)."""
    end = time.monotonic() + timeout
    while any(w for got in self.round().values() for _, w in got):
      assert time.monotonic() < end, "the answers were not made"
      time.sleep(0.2)

  def close(self):
    for c in self.streams:
      with contextlib.suppress(OSError):
        c.shutdown(socket.SHUT_RDWR)
      c.close()


class InProcessTest(unittest.TestCase):
  """A server in this process (as tests/speed.py): what it does while only polls ask, counted."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()
    big(cls.sb)
    cls.stack = contextlib.ExitStack()
    cls.stack.enter_context(cls.sb.patched_env())
    cls.y = y = cls.sb.yard()
    y.start_looks()
    cls.server = s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    s.daemon_threads = True
    s.hub, s.public, s.allowed_hosts, s.token, s.cookie = y, False, (), None, "idle"
    threading.Thread(target=s.serve_forever, daemon=True).start()

  @classmethod
  def tearDownClass(cls):
    cls.server.shutdown()
    cls.server.server_close()
    cls.stack.close()
    cls.sb.close()

  def test_nothing_made_nothing_sent(self):
    """Ten rounds of three pages' polls with nothing changed: no answer made, every kept one 304, no git but the clones'
    stamps (looks.py's thread: whether a clone changed)."""
    pages = Pages(self.server.server_port)
    self.addCleanup(pages.close)
    pages.ready()
    made, ran, stamping = [], [], threading.local()
    make, stamp, popen = self.y.make_answer, looks.clone_stamp, subprocess.Popen

    def stamped(*a, **kw):
      stamping.on = True
      try:
        return stamp(*a, **kw)
      finally:
        stamping.on = False

    class Popen(popen):
      def __init__(self, args, *a, **kw):
        ran.append((args, getattr(stamping, "on", False)))
        super().__init__(args, *a, **kw)
    with mock.patch.object(self.y, "make_answer", lambda f, was: (made.append(1), make(f, was))[1]), \
         mock.patch.object(looks, "clone_stamp", stamped), mock.patch.object(subprocess, "Popen", Popen):
      rounds = [pages.round() for _ in range(10)]
    self.assertEqual(made, [], "answers made")
    for got in rounds:
      for p, sts in got.items():
        self.assertEqual([s for s, _ in sts], [304] * 3, p)
    self.assertEqual([a for a, s in ran if not s], [], "programs run but the clones' stamps")


@unittest.skipUnless(Path("/proc/self/stat").exists(), "Linux: a process's CPU time in /proc")
class ServerTest(unittest.TestCase):
  """shipyard serve, three pages open and asking: its share of a core."""

  @staticmethod
  def cpu(pid) -> float:
    """s of CPU the process used so far."""
    f = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")

  def test_share_of_a_core(self):
    """Each page's polls every 2.5 s (a page asks every 5 to 10 s), for 10 s: under a quarter of a core."""
    sb = Sandbox()
    self.addCleanup(sb.close)
    big(sb)
    port = free_port()
    log = open(sb.tmp / "serve.log", "w")
    self.addCleanup(log.close)
    p = subprocess.Popen(sb.argv("serve", "-p", port, "--no-token"), env=sb.env(), stdout=log, stderr=subprocess.STDOUT, cwd=sb.tmp)
    self.addCleanup(p.wait, 10)
    self.addCleanup(p.terminate)
    sb.wait_for(lambda: self.up(port) or p.poll() is not None, 60, every=0.2, msg="serve did not start")
    self.assertIsNone(p.poll(), (sb.tmp / "serve.log").read_text())
    pages = Pages(port)
    self.addCleanup(pages.close)
    pages.ready()
    t, at = self.cpu(p.pid), time.monotonic()
    while time.monotonic() - at < 10:
      pages.round()
      time.sleep(2.5)
    share = (self.cpu(p.pid) - t) / (time.monotonic() - at)
    self.assertLess(share, 0.25, f"{share:.0%} of a core")

  @staticmethod
  def up(port) -> bool:
    try:
      c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
      c.request("GET", "/api/state?light=1")
      ok = c.getresponse().status == 200
      c.close()
      return ok
    except OSError:
      return False


if __name__ == "__main__":
  unittest.main()
