"""Needs attention (attention.py): each item there and gone by itself once dealt with: a Try or Run that ended with failures
(gone as each failed run has a later run of its point), one done and not looked at, a build that failed (gone when built again),
the builds done and not looked at, outdated runs, files Fetch could copy back, Verify where runs wait, a machine not connected
with something under way, runs pending long, a machine's failed test; nothing of before the log began; dismissed while its sig
is the same, back when it changes, the dismissal gone once its item is; no plan worked out for it; GET /api/attention, the
state's brief, POST …/dismiss, …/undismiss, /api/activity/looked."""

import contextlib
import json
import time
import unittest
from unittest import mock

from tests.pointcase import STEP, PointCase
from tests.support import Sandbox
from tests.unit.test_states import Case, T

from shipyard.attention import run_counts
from shipyard.machinetest import machine_fingerprint


class AttentionCase(Case):
  def setUp(self):
    self.y.x("UPDATE builds SET state='cancelled', finished=1 WHERE state IN ('queued', 'starting', 'running')")
    self.y.x("DELETE FROM dismissed")
    self.y.x("DELETE FROM machine_tests")
    self.y.events_sweep()  # (what the tests before left: noted)
    self.y.looked_at([r["id"] for r in self.y.q("SELECT id FROM batches")], [r["id"] for r in self.y.q("SELECT id FROM builds")])

  def tearDown(self):
    for name in list(self.y.studies()):  # (the summaries attention asked for: made before the database goes)
      with contextlib.suppress(Exception):
        self.y.answer(f"summary:{name}", lambda n=name: self.y.study_summary(self.y.study(n)))

  def items(self, dismissed=False):
    self.y.attention_anew()
    return {x["item"]: x for x in self.y.attention(dismissed)["items"]}

  def mine(self, **kw):
    """The items of this test's study, and those of builds and machines."""
    return {k: x for k, x in self.items(**kw).items() if x.get("study") in (None, self.name)}

  def ended(self):
    self.y.events_sweep()


class BatchesTest(AttentionCase):
  def test_failed_then_tried_again(self):
    self.study()
    b = self.batch()
    bad = self.run_(batch=b, state="failed", exit_code="15:0", finished=time.time())
    self.run_("n=2", batch=b, finished=time.time())
    self.assertEqual(self.mine(), {})  # (not noted as ended yet)
    self.ended()
    x = self.mine()[f"batch:{b}"]
    self.assertEqual((x["kind"], x["red"], x["sig"], x["runs"], x["text"]), ("failed", True, str(bad), [bad], f"Run #{b}: 1 of 2 runs failed (exit 15)"))
    self.assertEqual(x["of"], {"study": [self.name], "machine": ["local"], "code": ["demo"]})
    self.assertEqual([a["act"] for a in x["acts"]], ["open"])
    self.assertEqual(x["href"], f"#/runs/{self.name}/settings")
    # looked at: a failure stays
    self.y.looked_at([b])
    self.assertEqual(self.mine()[f"batch:{b}"]["kind"], "failed")
    # tried again: under way, then completed: gone; that one done, not looked at
    b2 = self.batch(kind="try")
    again = self.run_(batch=b2, state="running")
    self.assertNotIn(f"batch:{b}", self.mine())
    self.y.x("UPDATE runs SET state='completed', finished=? WHERE id=?", (time.time(), again))
    self.ended()
    x = self.mine()
    self.assertEqual(list(x), [f"batch:{b2}"])
    self.assertEqual((x[f"batch:{b2}"]["kind"], x[f"batch:{b2}"]["red"], x[f"batch:{b2}"]["text"]), ("done", False, f"Try #{b2} done: 1 ✓"))
    self.assertEqual(self.y.looked_at([b2, 99999], [99999]), {"batches": 1, "builds": 0})
    self.assertEqual(self.mine(), {})

  def test_tried_again_and_failed_again(self):
    """The second try failed too: its own batch has the item, the first one's goes."""
    self.study()
    b = self.batch()
    self.run_(batch=b, state="timeout", finished=time.time())
    b2 = self.batch()
    self.run_(batch=b2, state="failed", finished=time.time())
    self.run_(batch=self.batch(), state="cancelled")  # (a cancelled one does not deal with it)
    self.ended()
    self.y.looked_at([b])
    self.assertEqual(list(self.mine()), [f"batch:{b2}"])

  def test_what_does_not_count(self):
    self.study()
    b = self.batch(counts=0)
    self.run_(batch=b, state="failed", finished=time.time())
    self.ended()
    self.assertEqual(self.mine()[f"batch:{b}"]["kind"], "done")  # (no failure item: it does not count)
    b2 = self.batch()
    self.run_(batch=b2, state="failed", finished=time.time(), dont_count="1")
    self.run_("n=2", batch=b2, state="submission failed", error="submit: local: sbatch: error: QOSMaxNodePerJobLimit", finished=time.time())
    self.ended()
    self.assertEqual(self.mine()[f"batch:{b2}"]["text"], f"Run #{b2}: 1 of 2 runs failed (submission failed)")  # (sbatch refused it: a failed run)
    self.assertTrue(run_counts({"dont_count": None, "do_count": "1"}, 0))
    self.assertFalse(run_counts({"dont_count": "1", "do_count": None}, 1))

  def test_nothing_of_before_the_log(self):
    self.study()
    b = self.batch()
    self.run_(batch=b, state="failed", finished=1)
    self.y.x("UPDATE batches SET ended=? WHERE id=?", (float(self.y.setting("events_began")), b))  # (as the past was noted)
    self.assertEqual(self.mine(), {})

  def test_stuck(self):
    self.study()
    b = self.batch()
    self.run_(batch=b, state="pending", submitted=time.time() - 2 * 86400, est_start="2026-12-20T10:00:00")
    x = self.mine()[f"stuck:{b}"]
    self.assertEqual((x["kind"], x["text"]), ("stuck", f"#{b}: 1 run pending for 2 d (Slurm's estimated start: 2026-12-20 10:00:00)"))
    self.addCleanup(self.y.x, "DELETE FROM settings WHERE key='pending_hours'")
    self.y.set_setting("pending_hours", "49")  # (Settings: pending for long after)
    self.assertNotIn(f"stuck:{b}", self.mine())


class BuildsTest(AttentionCase):
  def build(self, state, variant="default", kind=None, finished=None):
    return self.y.x("INSERT INTO builds (code, machine, variant, state, kind, error, started, finished) VALUES ('demo', ?, ?, ?, ?, ?, ?, ?)",
                    (T, variant, state, kind, "exit code 2" if state == "failed" else None, time.time() - 60, finished or time.time()))[0]

  def test_failed_built_again(self):
    bad = self.build("failed", kind="compile")
    self.build("failed", variant="gone")  # (a cell no longer configured)
    self.ended()
    x = self.items()
    self.assertEqual(list(x), [f"build:{bad}"])
    self.assertEqual((x[f"build:{bad}"]["text"], x[f"build:{bad}"]["href"]), (f"build {bad} on local%default failed: exit code 2", f"#/build/{bad}"))
    self.y.looked_at(builds=[bad])
    self.assertIn(f"build:{bad}", self.items())  # (read its log: it stays)
    self.build("cancelled", kind="build")
    self.build("done", kind="test")  # (another kind: not the same)
    self.ended()
    self.assertIn(f"build:{bad}", self.items())
    ok = self.build("done", kind="build")  # (an update: does more)
    self.ended()
    x = self.items()
    self.assertNotIn(f"build:{bad}", x)
    self.assertEqual(x["builds"]["text"], "2 builds finished")
    self.assertEqual([(b["id"], b["code"], b["machine"]) for b in x["builds"]["builds"]], [(ok, "demo", T), (ok - 1, "demo", T)])  # (code, machine: a study's Overview takes its own)
    self.y.looked_at(builds=[ok, ok - 1])
    self.assertEqual(self.items(), {})
    self.y.looked_at(builds=[ok], off=True)  # (Mark as unread)
    self.assertEqual(self.items()["builds"]["text"], "1 build finished")


class DismissTest(AttentionCase):
  def test_dismiss_while_the_same(self):
    self.study()
    b = self.batch()
    self.run_(batch=b, state="failed", finished=time.time())
    self.ended()
    x = self.mine()[f"batch:{b}"]
    a = self.y.dismiss(x["item"], x["sig"])
    self.assertEqual((a["dismissed"], [i["item"] for i in a["items"]]), (1, []))
    self.assertTrue(self.mine(dismissed=True)[f"batch:{b}"]["dismissed"])
    self.y.events_sweep()  # (still there: the dismissal stays)
    self.assertNotIn(f"batch:{b}", self.mine())
    # another of its runs failed (its sig changed): back
    other = self.run_("n=2", batch=b, state="failed", finished=time.time())
    self.assertEqual(self.mine()[f"batch:{b}"]["sig"], f"{other - 1},{other}")
    self.y.dismiss(f"batch:{b}", f"{other - 1},{other}")
    self.assertEqual(self.y.undismiss(f"batch:{b}")["dismissed"], 0)
    self.y.dismiss(f"batch:{b}", f"{other - 1},{other}")
    self.assertEqual(self.y.undismiss()["dismissed"], 0)
    # dealt with: the dismissal goes, the next time it is new
    self.y.dismiss(f"batch:{b}", f"{other - 1},{other}")
    self.run_(batch=self.batch(), state="running")
    self.run_("n=2", batch=self.batch(), state="running")
    self.y.looked_at([b])  # (else it is there as done, not looked at)
    self.y.events_sweep()
    self.assertEqual(self.y.q("SELECT item FROM dismissed"), [])
    with self.assertRaises(ValueError):
      self.y.dismiss("", None)


class StudiesTest(AttentionCase):
  def summary(self):
    self.y.answer(f"summary:{self.name}", lambda: self.y.study_summary(self.y.study(self.name)), now=True)

  def test_outdated_and_no_plan_worked_out(self):
    self.study()
    self.run_(finished=time.time())
    self.y.x("INSERT INTO batches (study, kind, created) VALUES (?, 'run', 1)", (self.name,))
    with mock.patch.object(type(self.y), "runs_of", side_effect=AssertionError("a plan worked out")):
      self.y.attention_anew()
      a = self.y.attention()
    self.assertIn(self.name, a["unknown"])  # (not worked out yet: no item, said so)
    self.summary()
    self.assertEqual({k for k in self.mine() if k.endswith(self.name)}, set())
    p = self.sb.studies / self.name / "job.sh"
    p.write_text(p.read_text() + "\necho changed\n")
    self.summary()
    with mock.patch.object(type(self.y), "runs_of", side_effect=AssertionError("a plan worked out")):
      x = self.mine()[f"outdated:{self.name}"]
    self.assertEqual((x["kind"], x["sig"], x["acts"][0]["act"]), ("outdated", "1", "plan"))
    self.assertEqual(len(x["runs"]), 1)

  def test_worked_out_here(self):
    """The command line's (no worker): the study's summary worked out there and then, nothing asked of the answers' thread; one
    that cannot be: said so."""
    self.study()
    self.run_(finished=time.time())
    p = self.sb.studies / self.name / "job.sh"
    p.write_text(p.read_text() + "\necho changed\n")
    with mock.patch.object(type(self.y), "answers", side_effect=AssertionError("the answers' thread asked")):
      a = self.y.attention_here()
      x = {i["item"]: i for i in a["items"]}[f"outdated:{self.name}"]
      self.assertEqual((x["sig"], x["cmd"]), ("1", f"shipyard study plan {self.name}"))
      self.assertNotIn(self.name, a["unknown"])
      with mock.patch.object(type(self.y), "runs_of", side_effect=ValueError("no plan")):
        self.assertIn(self.name, self.y.attention_here()["unknown"])

  def test_about_fetch_and_verify(self):
    self.study()
    s = self.y.study(self.name)
    rows = [{"id": 1, "state": "completed", "fetching": None, "target": T}, {"id": 2, "state": "completed", "fetching": 1, "target": T},
            {"id": 3, "state": "completed", "fetching": None, "target": T}, {"id": 4, "state": "pending", "fetching": None, "target": T}]
    miss = [{"why": "not copied back"}]
    states = {1: {"current": "files missing", "missing": miss, "points": {"a": {"off": False}}},
              2: {"current": "files missing", "missing": miss, "points": {"a": {"off": False}}},
              3: {"current": "outdated", "missing": [{"why": "not there"}], "points": {"a": {"off": True}}}, 4: {"current": None, "missing": [], "points": {}}}
    got = self.y.summary_about(s, rows, states, {"verify": [{"target": T}]})
    self.assertEqual(got, {"outdated": [], "fetchable": [1], "verify": [{"target": T}]})  # (verify: as it was, out of the worker)
    unit = {"target": T, "code": "demo", "instance": "default", "label": "demo", "state": "failed"}
    with mock.patch.object(type(self.y), "recording", return_value=True), \
         mock.patch.object(type(self.y), "verify_state", return_value={"units": [unit, dict(unit, instance="x", state="verified")]}):
      self.assertEqual(self.y.summary_about(s, rows, states)["verify"], [unit])
    self.y.__dict__.setdefault("_summary", {})[self.name] = (None, {"counts": {}}, {"outdated": [], "fetchable": [1], "verify": [unit]})
    with mock.patch.object(type(self.y), "answer", return_value=(mock.Mock(error=None, at=1.0), False)):
      x = self.mine()
    self.assertEqual((x[f"fetch:{self.name}"]["runs"], x[f"verify:{self.name}"]["red"]), ([1], True))
    self.y.verify_known(self.name, [dict(unit, state="verified")])  # (Verify's own answer: at once)
    self.assertEqual(self.y._summary[self.name][2]["verify"], [])

  def test_the_state_asks_nothing_the_sweep_while_looked(self):
    self.study()
    self.y.studies()
    asked = mock.Mock(return_value=(None, True))
    self.y.__dict__.pop("_attn_asked", None)
    with mock.patch.object(type(self.y), "answer", asked):
      self.y.attention_anew()
      self.y.sweep_attention()  # (no page: nothing asked)
      self.assertEqual(asked.call_count, 0)
      self.y.attention_anew()
      self.assertIn("stamp", self.y.attention_brief())  # (the state's: what is known)
      self.assertEqual(asked.call_count, 0)
      self.y.attention_anew()
      self.y.sweep_attention()  # (a page looked: asked, not waited for)
    self.assertIn(mock.call(f"summary:{self.name}", mock.ANY, wait=0), asked.call_args_list)


class MachinesTest(AttentionCase):
  def test_not_connected_with_runs_under_way(self):
    self.study()
    rid = self.run_(state="running")
    conns = {"local": {"state": "disconnected", "error": "", "poll_error": "", "hint": ""}}
    with mock.patch.object(type(self.y), "connections", return_value=conns):
      x = self.items()["machine:local"]
      self.assertEqual((x["text"], x["acts"][0]["act"], x["cmd"]), ("disconnected, 1 run under way there", "connect", "shipyard connect local"))
      self.y.x("UPDATE runs SET state='completed' WHERE id=?", (rid,))
      self.assertNotIn("machine:local", self.items())

  def test_failed_test_of_the_saved_settings(self):
    fp = machine_fingerprint(self.y.config().machines["local"])
    self.y.x("INSERT INTO machine_tests (machine, at, ok, fingerprint, result) VALUES ('local', 5, 0, ?, ?)", (fp, json.dumps({"error": "ssh: no route"})))
    x = self.items()["test:local"]
    self.assertEqual((x["sig"], x["href"], x["text"][:15]), ("5.0", "#/config/machines/local/test", "its test failed"))
    self.y.x("UPDATE machine_tests SET fingerprint='other'")  # (of settings since changed)
    self.assertNotIn("test:local", self.items())


class PointsTest(PointCase):
  """Of a study of data points: its outdated repeats, its attempts with files Fetch can copy back, a machine not connected
  with attempts under way there."""

  def setUp(self):
    self.y.x("DELETE FROM dismissed")

  def mine(self):
    self.y.attention_anew()
    return {x["item"]: x for x in self.y.attention(ask=False)["items"] if x.get("study") in (None, self.name)}  # (summary: worked out here)

  def summary(self):
    self.y.answer(f"summary:{self.name}", lambda: self.y.study_summary(self.y.study(self.name)), now=True)

  def test_outdated_and_fetch(self):
    out = '[[output]]\nname = "o"\npath = "out.txt"\n'
    self.study(tail=out)
    a, b = self.att("step=a_n=1", finished=time.time(), dir="/nowhere/a"), self.att("step=a_n=2", finished=time.time(), dir="/nowhere/b")
    self.local(a, **{"out.txt": "ok\n"})
    self.summary()
    x = self.mine()
    self.assertEqual(list(x), [f"fetch:{self.name}"])
    x = x[f"fetch:{self.name}"]
    self.assertEqual((x["text"], x["runs"], x["points"], [a["act"] for a in x["acts"]]),
                     ("files missing of 1 attempt: Fetch can copy them back", [b], True, ["fetch"]))
    self.local(b, **{"out.txt": "ok\n"})
    self.study(tail=out, step=STEP + "echo changed\n")
    self.summary()
    x = self.mine()
    self.assertEqual(list(x), [f"outdated:{self.name}"])
    x = x[f"outdated:{self.name}"]
    self.assertEqual((x["text"], x["runs"], x["points"], [a["act"] for a in x["acts"]]),
                     ("2 outdated repeats: collected, but not as they would run now", [a, b], True, ["plan"]))

  def test_verify_where_attempts_wait(self):
    self.study()
    self.att(state="queued")
    unit = {"target": T, "code": "demo", "instance": "default", "label": "demo", "state": "failed"}
    asked = mock.Mock(return_value={"units": [unit, dict(unit, instance="x", state="verified")]})
    with mock.patch.object(type(self.y), "recording", return_value=True), mock.patch.object(type(self.y), "verify_state", asked):
      self.summary()
    asked.assert_called_once_with(self.name, [T])
    x = self.mine()[f"verify:{self.name}"]
    self.assertEqual((x["text"], x["red"]), ("Verify, where attempts wait: local%default (failed)", True))
    self.summary()  # (out of the worker: as it was)
    self.assertIn(f"verify:{self.name}", self.mine())

  def test_not_connected_with_attempts_under_way(self):
    self.study()
    aid = self.att(state="running")
    conns = {"local": {"state": "disconnected", "error": "", "poll_error": "", "hint": ""}}
    with mock.patch.object(type(self.y), "connections", return_value=conns):
      self.assertEqual(self.mine()["machine:local"]["text"], "disconnected, 1 attempt under way there")
      self.y.x("UPDATE attempts SET state='completed' WHERE id=?", (aid,))
      self.assertNotIn("machine:local", self.mine())


class WebTest(unittest.TestCase):
  def test_routes(self):
    sb = Sandbox()
    self.addCleanup(sb.close)
    with sb.server() as url:
      self.assertEqual(sb.get("/api/state?light=1")["attention"]["n"], 0)
      with sb.patched_env():
        y = sb.yard()
        try:
          b = y.x("INSERT INTO batches (study, kind, created) VALUES ('demo', 'collect', 1)")[0]  # (demo converted when it started)
          sb.add_attempt(y, "demo", "step=demo_n=1", 1, "failed", batch=b, finished=time.time())
          y.events_sweep()
        finally:
          y.db.close()
      time.sleep(2.1)  # (kept 2 s)
      st = sb.get("/api/state?light=1")["attention"]
      self.assertEqual((st["n"], st["of"]["study"]), (1, {"demo": 1}))
      x = sb.get("/api/attention")["items"][0]
      self.assertEqual(x["item"], f"batch:{b}")
      self.assertEqual(sb.post("/api/attention/dismiss", {"item": x["item"], "sig": x["sig"]})["dismissed"], 1)
      self.assertEqual(sb.get("/api/state?light=1")["attention"]["n"], 0)
      self.assertEqual(len(sb.get("/api/attention?dismissed=1")["items"]), 1)
      self.assertEqual(len(sb.post("/api/attention/undismiss", {})["items"]), 1)
      self.assertEqual(sb.post("/api/activity/looked", {"batches": [b]}), {"batches": 1, "builds": 0})


if __name__ == "__main__":
  unittest.main()
