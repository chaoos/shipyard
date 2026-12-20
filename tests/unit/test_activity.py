"""Activity, the start page (events.py, runs/catalog.py, web.py): what is unread of each study, machine and code (the log
over where you left off and over its own mark, not your own actions), the marks (Mark all as seen, a study's Runs view or
an editor shown), never back, along with a rename; the attempts finished since a study was looked at by the server's marks
(a page of before: by its own); what is under way by Collect; /api/state's counts and POST /api/activity/seen."""

import contextlib
import json
import time
import unittest
import unittest.mock
import urllib.parse

from tests.support import Sandbox
from tests.pointcase import POINTS, STEP
from tests.unit.test_events import Base


class UnreadTest(Base):
  def shipyard(self, study="demo", what="batch_done", of=(), who="shipyard"):
    return self.y.event(what, "study", study, "#1 done: 1 ✓", {"batch": 1}, who=who, of=of)

  def test_unread_and_marks(self):
    self.assertEqual(self.y.unread(), {"study": {}, "machine": {}, "code": {}})  # (the past: seen as the log began)
    a = self.shipyard(of=[("machine", "local%default"), ("code", "demo")])
    self.shipyard()
    self.y.event("run", "study", "demo", "Run… → #2: 1 run", {"batch": 2})  # (yours: never news)
    self.assertEqual(self.y.unread(), {"study": {"demo": 2}, "machine": {"local": 1}, "code": {"demo": 1}})
    # the study looked at (its Runs view): its own gone, the machine's and code's stay
    self.assertEqual(self.y.events_mark(None, "study", "demo")["left_off"], a - 1)
    self.assertEqual(self.y.unread(), {"study": {}, "machine": {"local": 1}, "code": {"demo": 1}})
    self.y.events_mark(a, "machine", "local%default")  # (a target: its machine)
    self.assertEqual(self.y.unread()["machine"], {})
    b = self.shipyard(of=[("code", "demo")])
    self.assertEqual(self.y.unread(), {"study": {"demo": 1}, "machine": {}, "code": {"demo": 2}})
    # never back: an older mark changes nothing
    self.y.events_mark(a - 1, "study", "demo")
    self.y.events_mark(b, "study", "demo")
    self.y.events_mark(a - 1, "study", "demo")
    self.assertEqual(self.y.unread()["study"], {})
    # Mark all as seen: where you left off, the newest; nothing unread; not back either
    self.assertEqual(self.y.events_mark(), {"newest": b, "left_off": b})
    self.assertEqual(self.y.unread(), {"study": {}, "machine": {}, "code": {}})
    self.assertEqual(self.y.events_mark(a)["left_off"], b)
    self.assertEqual(self.y.events_of()["left_off"], b)
    self.assertNotIn("mark", self.y.events_of())

  def test_the_log_of_one_says_its_mark(self):
    """The log of a study, machine or code: its own mark (the Overview's line where you left off) and when it or all were last
    seen; none yet: 0, when all were."""
    a = self.shipyard()
    self.y.set_setting("events_seen_at", "100.0")
    got = self.y.events_of(kind="study", subject="demo")
    self.assertEqual((got["mark"], got["seen_at"], [e["id"] for e in got["events"]][:1]), (0, 100.0, [a]))
    t = time.time()
    self.y.events_mark(a, "study", "demo")
    got = self.y.events_of(kind="study", subject="demo")
    self.assertEqual(got["mark"], a)
    self.assertGreaterEqual(got["seen_at"], t)
    self.y.events_mark(a, "machine", "local%default")
    self.assertEqual(self.y.events_of(kind="machines", subject="local%default")["mark"], a)  # (a target: its machine's)
    self.assertEqual(self.y.events_of(kind="code", subject="demo")["mark"], 0)
    with self.assertRaises(ValueError):
      self.y.events_mark(None, "build", "1")

  def test_two_shipyards(self):
    """The CLI's shipyard and the server's: the same marks (one database), each sees the other's at once."""
    other = self.open()
    self.shipyard()
    self.assertEqual(other.unread()["study"], {"demo": 1})
    self.y.events_mark(None, "study", "demo")
    self.assertEqual(other.unread()["study"], {})

  def test_rename_takes_the_mark_along(self):
    a = self.shipyard(of=[("code", "demo")])
    self.y.events_mark(a, "code", "demo")
    self.y.events_rename("codes", "demo", "demo2")
    self.assertEqual(self.y.unread()["code"], {})
    self.shipyard(of=[("code", "demo2")])
    self.assertEqual(self.y.unread()["code"], {"demo2": 1})
    self.assertEqual(self.y.q("SELECT key FROM event_seen WHERE key LIKE 'code:%'"), [{"key": "code:demo2"}])


class SeenRunsTest(Base):
  """What finished since a study was looked at (the numbers beside Runs): when, the server's; of a study of data points
  its attempts."""

  def setUp(self):
    super().setUp()
    self.sb.add_study("dp", POINTS.format("dp", "repeats = 3", "n = [1, 2]", "", STEP))
    self.rep = 0

  def finished(self, slug, at, state="completed"):
    self.rep += 1
    return self.sb.add_attempt(self.y, "dp", f"step=a_{slug}", self.rep, state, finished=at)

  def test_by_the_marks(self):
    self.finished("n=1", time.time() - 100)  # (before the page first asked: not new)
    t0 = time.time()
    self.assertEqual(self.y.activity()["studies"]["dp"]["new"], {})
    self.assertGreaterEqual(float(self.y.setting("events_seen_at")), t0)  # (from now on)
    self.finished("n=2", time.time() + 1)
    self.finished("n=1", time.time() + 1, "failed")
    self.assertEqual(self.y.activity()["studies"]["dp"]["new"], {"completed": 1, "failed": 1})
    # a page of before: as its browser looked
    self.assertEqual(self.y.activity({"dp": 0})["studies"]["dp"]["new"], {"completed": 2, "failed": 1})
    self.assertEqual(self.y.activity({})["studies"]["dp"]["new"], {})
    # looked at: none new; then Mark all as seen counts for every study too
    time.sleep(0.01)
    with unittest.mock.patch("time.time", return_value=time.time() + 2):
      self.y.events_mark(None, "study", "dp")
    self.assertEqual(self.y.activity()["studies"]["dp"]["new"], {})
    self.finished("n=2", time.time() + 3, "failed")
    self.assertEqual(self.y.activity()["studies"]["dp"]["new"], {"failed": 1})
    with unittest.mock.patch("time.time", return_value=time.time() + 4):
      self.y.events_mark()
    self.assertEqual(self.y.activity()["studies"]["dp"]["new"], {})


class BatchesTest(unittest.TestCase):
  """Under way now: each Collect (Try, Run of before) with an attempt under way, its attempts by state (queued: pending
  while its job is), its machines, Slurm's earliest start."""

  def setUp(self):
    self.sb = Sandbox(study=False)
    self.addCleanup(self.sb.close)
    stack = contextlib.ExitStack()
    stack.enter_context(self.sb.patched_env())
    self.addCleanup(stack.close)
    self.sb.add_study("a", POINTS.format("a", "", "n = [1, 2]", "", STEP))
    self.y = self.sb.yard()
    self.addCleanup(self.y.db.close)

  def batch(self, kind="collect"):
    return self.y.x("INSERT INTO batches (study, kind, created) VALUES ('a', ?, 1)", (kind,))[0]

  def att(self, batch, state, target="local%default", est_start=None):
    """An attempt (pending: queued, its job pending)."""
    job = {"pending": "queued", "running": "running", "waiting": "waiting"}.get(state, "completed")
    j = self.y.x("INSERT INTO jobs (study, target, batch, kind, state, est_start) VALUES ('a', ?, ?, 'repeat', ?, ?)", (target, batch, job, est_start))[0]
    row = {"study": "a", "target": target, "pkey": "k", "rep": 1, "slug": "step=a_n=1", "state": "queued" if state == "pending" else state, "job": j}
    return self.y.x(f"INSERT INTO attempts ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))[0]

  def test_batches(self):
    run, done = self.batch(), self.batch()
    for st in ("running", "pending", "pending", "waiting", "completed", "failed", "timeout", "cancelled"):
      self.att(run, st, est_start="2026-12-18T14:05:00" if st == "pending" else None)
    self.att(run, "pending", "other%gpu", est_start="2026-12-18T13:00:00")
    self.att(done, "completed")
    x = self.y.under_way()
    self.assertEqual(x["batches"], [{"id": run, "study": "a", "kind": "collect", "n": 9, "done": 1, "cancelled": 1, "failed": 2, "running": 1,
                                     "pending": 3, "waiting": 1, "est_start": "2026-12-18T13:00:00", "machines": ["local", "other"]}])
    self.assertEqual([(r["batch"], r["slot"], r["slug"]) for r in x["runs"] if r["state"] == "running"], [(run, 1, "step=a_n=1")])
    self.assertEqual(self.y.activity()["studies"]["a"]["active"], {"running": 1, "pending": 3, "waiting": 1})


class StateTest(unittest.TestCase):
  """/api/state: the unread counts and where the log is; POST /api/activity/seen; a page of before sends seen."""

  def test_state_and_seen(self):
    sb = Sandbox()
    self.addCleanup(sb.close)
    with sb.server() as url:
      self.assertEqual(sb.get("/api/state?light=1")["unread"]["machine"], {"local": 1})  # (found as the server began)
      sb.post("/api/activity/seen", {})
      st = sb.get("/api/state?light=1")
      self.assertEqual(st["unread"], {"study": {}, "machine": {}, "code": {}})
      self.assertEqual(st["events"]["left_off"], st["events"]["newest"])
      with sb.patched_env():
        y = sb.yard()
        try:
          e = y.event("batch_done", "study", "demo", "#1 done: 1 ✓", who="shipyard")
          sb.add_study("demo", POINTS.format("demo", "", "n = [1, 2]", "", STEP))  # (made a study of data points)
          sb.add_attempt(y, "demo", "step=a_n=1", finished=time.time() + 5)
        finally:
          y.db.close()
      st = sb.get("/api/state?light=1")
      self.assertEqual(st["unread"]["study"], {"demo": 2})  # (and the study found as it was read)
      self.assertGreater(st["events"]["newest"], e)
      e = st["events"]["newest"]
      self.assertEqual(st["activity"]["studies"]["demo"]["new"], {"completed": 1})
      self.assertEqual(sb.get("/api/state?light=1&seen=" + urllib.parse.quote(json.dumps({"demo": time.time() + 10})))["activity"]["studies"]["demo"]["new"], {})  # (a page of before)
      self.assertEqual(sb.get("/api/counts")["activity"]["studies"]["demo"]["new"], {"completed": 1})
      sb.post("/api/activity/seen", {"study": "demo", "id": e})
      st = sb.get("/api/state?light=1")
      self.assertEqual(st["unread"]["study"], {})
      self.assertEqual(sb.post("/api/activity/seen", {}), {"newest": e, "left_off": e})
      self.assertEqual(sb.get("/api/state?light=1")["events"]["left_off"], e)


class SinceTest(unittest.TestCase):
  """shipyard activity --since: where you left off, a time ago, a date (local time); else an error that says what it takes."""

  def test_since(self):
    from shipyard.cli.activity import since_of
    now = 1_800_000_000.0
    self.assertEqual(since_of("last", 42, now), 42)
    for text, ago in (("2h", 7200), ("1d", 86400), ("30m", 1800), ("30min", 1800), ("1w", 604800), ("1.5d", 129600)):
      self.assertEqual(since_of(text, 0, now), now - ago, text)
    self.assertEqual(since_of("2026-12-16", 0), time.mktime((2026, 12, 16, 0, 0, 0, 0, 0, -1)))
    for text in ("2026-12-16 14:00", "2026-12-16T14:00", " 2026-12-16 14:00:00"):
      self.assertEqual(since_of(text, 0), time.mktime((2026, 12, 16, 14, 0, 0, 0, 0, -1)), text)
    for bad in ("yesterday", "2h ago", "", "16.12.2026", "-1d", "2026-13-01"):
      with self.assertRaisesRegex(ValueError, r"^--since .*: last \(where you left off\), 2h, 1d"):
        since_of(bad, 0)


if __name__ == "__main__":
  unittest.main()
