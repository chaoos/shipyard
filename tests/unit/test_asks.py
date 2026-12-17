"""What the page asks a machine, asked in the background (asks.py, web.py send_asked): joined when the same is under way, at most
so many per machine (the others in order), its error and status as the route's, a machine that did not answer left alone a
minute by what only shows (Retry: asked all the same)."""

import json
import subprocess
import threading
import time
import unittest
from types import SimpleNamespace

from tests.unit.test_states import Case

from shipyard.asks import Asks
from shipyard.hub import NotFound
from shipyard.web import Handler


class Y(Asks):
  def __init__(self):
    self.contact, self.now = {}, 1000.0
    self.ask_clock = lambda: self.now
    self.asks_init()


def until(what, msg=""):
  end = time.monotonic() + 20
  while not what():
    if time.monotonic() > end:
      raise AssertionError(f"waited too long: {msg}")
    time.sleep(0.005)


class AsksTest(unittest.TestCase):
  def setUp(self):
    self.y, self.go, self.came = Y(), threading.Event(), []
    self.addCleanup(self.go.set)

  def held(self, name):
    def fn():
      self.came.append(name)
      self.go.wait(20)
      return json.dumps(name).encode(), 200
    return fn

  def test_joined(self):
    """A GET asked again while it is under way: the same ask; once it ended, a new one; an action never joins."""
    a = self.y.ask("log", "far", self.held("a"), key="k")
    self.assertIs(self.y.ask("log", "far", self.held("b"), key="k"), a)
    self.assertIsNot(self.y.ask("Cancel", "far", self.held("c")), a)
    self.go.set()
    a.done.wait(5)
    self.assertEqual((a.data, a.status), (b'"a"', 200))
    until(lambda: len(self.came) == 2)
    self.assertEqual(sorted(self.came), ["a", "c"])
    self.assertIsNot(self.y.ask("log", "far", self.held("d"), key="k"), a)
    self.assertIs(self.y.asked(a.id), a)
    self.assertIsNone(self.y.asked("nosuch"))

  def test_so_many_per_machine(self):
    """ASKS_EACH under way per machine, the next in order once one ended; another machine's not held up."""
    self.y.ASKS_EACH = 2
    gos = [threading.Event() for _ in range(4)]  # (each let go by itself: one place free at a time)
    for g in gos:
      self.addCleanup(g.set)

    def held(i):
      def fn():
        self.came.append(f"far{i}")
        gos[i].wait(20)
        return b"1", 200
      return fn
    asks = [self.y.ask("log", "far", held(i)) for i in range(4)]
    other = self.y.ask("log", "near", lambda: (b"1", 200))
    other.done.wait(5)
    self.assertEqual(other.data, b"1")
    until(lambda: len(self.came) == 2)
    time.sleep(0.05)
    self.assertEqual(sorted(self.came), ["far0", "far1"])
    self.assertEqual([a.said()["on"] for a in asks], ["far"] * 4)
    gos[1].set()
    until(lambda: len(self.came) == 3)
    time.sleep(0.05)
    self.assertEqual(self.came[2:], ["far2"])  # (the first that waits)
    for g in gos:
      g.set()
    for a in asks:
      a.done.wait(5)
    self.assertEqual(self.came[2:], ["far2", "far3"])

  def test_an_error_of_its_own(self):
    """One that fn did not answer itself: a 500, logged; the machine's next go on."""
    def boom():
      raise KeyError("x")
    with self.assertLogs("shipyard", "ERROR"):
      a = self.y.ask("log", "far", boom)
      a.done.wait(5)
    self.assertEqual((json.loads(a.data), a.status), ({"error": "KeyError"}, 500))
    self.assertEqual(self.y._asks_on["far"], [])

  def test_kept_a_while(self):
    """What ended: kept ASK_KEPT s, ASKS_KEPT of them, ASKS_MB in all; the oldest dropped first."""
    y = self.y
    y.ASKS_KEPT = 3
    asks = [y.ask("log", "far", lambda i=i: (b"x" * i, 200)) for i in range(5)]
    for a in asks:
      a.done.wait(5)
    until(lambda: all(a.ended is not None for a in asks))
    self.assertEqual([y.asked(a.id) is a for a in asks], [False, False, True, True, True])
    y.now += y.ASK_KEPT + 1
    y.ask("log", "far", lambda: (b"", 200)).done.wait(5)
    self.assertEqual([y.asked(a.id) for a in asks], [None] * 5)
    y.ASKS_MB = 0
    big = y.ask("log", "far", lambda: (b"x" * 100, 200))
    big.done.wait(5)
    until(lambda: y.asked(big.id) is None)

  def test_left_alone(self):
    """A machine whose last contact failed: left alone ALONE s from then, not once one worked since."""
    y = self.y
    self.assertIsNone(y.left_alone("far"))
    y.contact["far"] = {"error": "no answer within 20 s", "error_at": y.now - 10}
    self.assertEqual(y.left_alone("far"), {"on": "far", "error": "no answer within 20 s", "at": y.now - 10, "again_at": y.now + 50})
    self.assertIsNone(y.left_alone("near"))
    self.assertIsNone(y.left_alone(None))
    y.now += 50
    self.assertIsNone(y.left_alone("far"))
    y.contact["far"] = {"ok_at": y.now}  # (contact_ok: the error gone)
    self.assertIsNone(y.left_alone("far"))


class Route(Handler):
  """A route of the web server, without one: what it sent."""
  def __init__(self, y, command="GET", ask=True):
    self.server, self.command, self.path = SimpleNamespace(hub=y, token="", public=False), command, "/api/run/1/log"
    self.headers, self.got = {"X-Shipyard-Ask": "1"} if ask else {}, None

  def send_body(self, data, ctype, cache, etag=None, gz=None, code=200, name=None, headers=None):
    self.got = code, json.loads(data)


class SendAskedTest(Case):
  def setUp(self):
    self.y.contact.clear()
    self.go = threading.Event()
    self.addCleanup(self.go.set)
    self.n = 0

  def fn(self, value=None, error=None, wait=False):
    def f():
      self.n += 1
      if wait:
        self.go.wait(20)
      if error:
        raise error
      return value
    return f

  def send(self, fn, arg=None, on="far", **kw):
    r = Route(self.y, **kw)
    r.send_asked(arg or {}, "the run's output", on, fn)
    return r.got

  def later(self, said):
    """The answer of an ask, once it is there (as the page asks for it)."""
    self.assertEqual(said[0], 202)
    a = self.y.asked(said[1]["ask"])
    a.done.wait(20)
    r = Route(self.y)
    r.get_ask({}, a.id)
    return r.got

  def test_at_once_or_later(self):
    """There within a moment: the answer; else whom it waits for (202), and the answer asked for by its id."""
    self.assertEqual(self.send(self.fn({"a": 1})), (200, {"a": 1}))
    said = self.send(self.fn({"b": 2}, wait=True))
    self.assertEqual((said[1]["what"], said[1]["on"]), ("the run's output", "far"))
    r = Route(self.y)
    r.get_ask({}, said[1]["ask"])
    self.assertEqual(r.got, said)  # (still)
    self.go.set()
    self.assertEqual(self.later(said), (200, {"b": 2}))
    r.get_ask({}, "nosuch")
    self.assertEqual(r.got[0], 404)
    self.assertTrue(r.got[1]["ask_gone"])

  def test_without_the_header(self):
    """A page of before, curl: waited for, as ever (also of a machine left alone)."""
    self.y.contact["far"] = {"error": "no answer within 20 s", "error_at": time.time()}
    self.assertEqual(self.send(self.fn({"a": 1}, wait=False), ask=False), (200, {"a": 1}))

  def test_errors_through(self):
    """Its error and status as the route would have answered them."""
    self.go.set()
    for error, code in ((NotFound("No run 7"), 404), (ValueError("bad"), 400)):
      said = self.send(self.fn(error=error, wait=True))
      got = self.later(said) if said[0] == 202 else said
      self.assertEqual(got, (code, {"error": str(error)}))

  def test_left_alone(self):
    """A machine that did not answer: what only shows is told so at once (when it is asked again), not asked; now=1 (Retry), an
    action: asked; one that worked since: asked."""
    def timeout():
      self.y.contact_failed("far", "no answer within 20 s")
      raise subprocess.TimeoutExpired(["ssh"], 20)
    said = self.send(timeout)
    got = self.later(said) if said[0] == 202 else said
    self.assertEqual((got[0], got[1]["error"], got[1]["on"]), (400, "no answer within 20 s", "far"))
    self.assertAlmostEqual(got[1]["again_at"], got[1]["at"] + 60)
    n = self.n
    self.assertEqual(self.send(self.fn({"a": 1}))[1]["again_at"], got[1]["again_at"])
    self.assertEqual(self.n, n, "not asked")
    self.assertEqual(self.send(self.fn({"a": 1}), {"now": "1"}), (200, {"a": 1}))
    self.y.contact_failed("far", "no answer within 20 s")
    self.assertEqual(self.send(self.fn({"a": 2}), command="POST"), (200, {"a": 2}))
    self.y.contact_ok("far")
    self.assertEqual(self.send(self.fn({"a": 3})), (200, {"a": 3}))


if __name__ == "__main__":
  unittest.main()
