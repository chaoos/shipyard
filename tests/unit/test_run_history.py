"""A run's history (runs/history.py, the triggers of common.py): each state it went through, written by the database
whoever changes the row (each statement that changes a state, through its own function; raw SQL; another connection, as
a shipyard of before), what was done with it, the batch and the builds joined when read, runs of before made up from
their times; no rowcount nor lastrowid changed, nothing left of a run deleted, the schema opened twice."""

import json
import sqlite3
import time
from unittest import mock

from tests.unit.test_states import T
from tests.unit.test_submitting import JOB, SubmitCase

from shipyard.common import TRIGGERS
from shipyard.yard import Yard


class HistoryCase(SubmitCase):
  def whats(self, rid):
    return [e["what"] for e in self.y.run_history(rid)]

  def ev(self, rid, what):
    return [e for e in self.y.run_history(rid) if e["what"] == what]


class StatesTest(HistoryCase):
  def test_ran(self):
    """Asked for, waiting, submitting, pending, running, completed, copied back: each with its time."""
    self.study("repeats = 1", axes="n = [1]", script=JOB)
    [a] = self.submit()
    self.go()
    self.end()
    self.sb.wait_for(lambda: self.row(a)["copied_at"], 30, every=0.1)
    r, h = self.row(a), self.y.run_history(a)
    self.assertEqual([e["what"] for e in h if e["what"] != "build"], ["asked", "waiting", "submitting", "pending", "running", "completed", "copied back"], h)
    at = {e["what"]: e for e in h}
    self.assertEqual((at["asked"]["at"], at["running"]["at"], at["completed"]["at"], at["copied back"]["at"]),
                     (r["queued"], r["started"], r["finished"], r["copied_at"]))
    self.assertEqual(at["pending"]["text"], f"job {r['job']}")
    self.assertEqual(at["asked"]["say"], f"asked for by you: Run #{r['batch']}")
    self.assertEqual(at["asked"]["batch"]["id"], r["batch"])
    self.assertEqual(at["copied back"]["say"], f"copied back: {len(json.loads(r['copied']))} files")
    self.assertTrue(all(e["known"] for e in h))
    self.assertEqual([e["seen"] for e in h if e["what"] != "build"], sorted(e["seen"] for e in h if e["what"] != "build"))  # (as seen)

  def test_ended_between_two_looks(self):
    """Pending, then ended before it was looked at again: running first, when it started, then how it ended."""
    (self.slurm / "pend").touch()
    self.study("repeats = 1", axes="n = [1]", script=JOB)
    [a] = self.submit()
    self.go()
    self.y.poll_runs(force_study=self.name)
    job = self.row(a)["job"]
    self.assertEqual(self.state(a), ["pending"])
    (self.slurm / f"run_{job}").unlink()
    (self.slurm / f"done_{job}").write_text(f"{job}|FAILED|134:0|2026-12-16T10:21:03|2026-12-16T11:02:44|2501|nid002736|1\n")
    self.y.poll_runs(force_study=self.name)
    h = [e for e in self.y.run_history(a) if e["what"] != "copied back"]
    self.assertEqual([e["what"] for e in h][-3:], ["pending", "running", "failed"])
    self.assertEqual([(e["text"], e["at"]) for e in h[-2:]], [("nid002736", self.row(a)["started"]), ("exit 134", self.row(a)["finished"])])
    self.assertEqual(h[-1]["say"], "failed: exit 134")

  def test_cancelled_while_waiting_and_running(self):
    """Cancelled before it was submitted: at once; running: the cancel asked for, then what Slurm says."""
    self.study("repeats = 1", axes="n = [1, 2]", script=JOB)
    self.y.request = lambda keys, **kw: [self.y.x("INSERT INTO builds (code, machine, variant, state) VALUES (?, ?, ?, 'running')", k)[0] for k in keys]
    self.y.x("DELETE FROM builds")
    a, b = self.submit()
    self.go()
    self.assertEqual(self.y.cancel_study(self.name, ids=[a]), 1)
    self.assertEqual([(e["what"], e["text"]) for e in self.y.run_history(a)][-1], ("cancelled", "cancelled before it was submitted"))
    self.y.x("UPDATE builds SET state='done', env_sh='', fingerprint='host\ta\n', install_sh='x', started=?, finished=?", (time.time() - 5, time.time()))
    (self.slurm / "hold").touch()
    self.go()
    self.y.poll_runs(force_study=self.name)
    self.assertEqual(self.state(b), ["running"])
    self.y.cancel_study(self.name, ids=[b])
    self.assertEqual(self.whats(b)[-1], "cancel asked")
    self.end([b])
    w = [x for x in self.whats(b) if x != "copied back"]
    self.assertEqual(w[-2:], ["cancel asked", "cancelled"], w)
    build = self.ev(b, "build")[0]  # (joined: the build it ran with, ended after it was asked for)
    self.assertEqual((build["build"]["id"], build["say"][:len(f"build {self.row(b)['build']} done (")]), (self.row(b)["build"], f"build {self.row(b)['build']} done ("))
    self.assertLess(w.index("build"), w.index("submitting"))
    self.assertEqual(self.ev(b, "waiting")[0]["say"], f"waiting for its build (build {self.row(b)['build']})")

  def test_build_failed(self):
    """Its build failed: it fails, and says which."""
    self.study("repeats = 1", axes="n = [1]", script=JOB)
    self.y.request = lambda keys, **kw: [self.y.x("INSERT INTO builds (code, machine, variant, state) VALUES (?, ?, ?, 'running')", k)[0] for k in keys]
    self.y.x("DELETE FROM builds")
    [a] = self.submit()
    self.go()
    self.y.x("UPDATE builds SET state='failed', error='bad', finished=?", (time.time(),))
    self.go()
    e = self.y.run_history(a)[-1]
    self.assertEqual(e["what"], "failed")
    self.assertRegex(e["text"], r"^build \d+ of .* failed")

  def test_warm_up_held(self):
    """Taken to submit while its warm-up run is at another submission: back to waiting, then submitted again: all of it."""
    (self.slurm / "gate").touch()
    self.study("repeats = 3\nwarmup = 1", script=JOB)
    a, b = self.submit("try", only=["n=1", "n=2"], on=[T])
    self.y.x("UPDATE runs SET state='submitting', submitted=? WHERE id IN (?, ?)", (time.time(), a, b))
    ids = self.submit()
    with mock.patch.object(type(self.y), "hold_back", lambda y, s, target, rows: rows):  # (as if it had changed since)
      self.go()
    self.assertEqual([(r["state"], r["reason"]) for r in self.rows() if r["id"] == ids[0]], [("waiting", f"for the warm-up run #{a}")])
    self.y.x("UPDATE runs SET state='waiting', submitted=NULL WHERE id IN (?, ?)", (a, b))
    self.go()
    (self.slurm / "gate").unlink()
    self.end()
    h = [e for e in self.y.run_history(ids[0]) if e["what"] != "build"]
    self.assertEqual([e["what"] for e in h][:6], ["asked", "waiting", "submitting", "waiting", "submitting", "pending"], h)
    self.assertEqual(h[3]["say"], f"waiting for the warm-up run #{a}")


class RowsTest(HistoryCase):
  def setUp(self):
    super().setUp()
    self.study("repeats = 1", axes="n = [1, 2]", script=JOB)

  def test_what_was_done_with_it(self):
    """Raw SQL, also of another connection (a shipyard of before): each column its event; nothing when nothing changed."""
    a = self.run_(state="completed", queued=10)
    self.y.x("UPDATE runs SET state='completed' WHERE id=?", (a,))  # (the same: nothing)
    other = sqlite3.connect(self.y.dir / "shipyard.sqlite")
    other.execute("UPDATE runs SET dont_count=1 WHERE id=?", (a,))
    other.execute("UPDATE runs SET dont_count=NULL, do_count=? WHERE id=?", (json.dumps(["n=1"]), a))
    other.execute("UPDATE runs SET do_count=NULL WHERE id=?", (a,))
    other.execute("UPDATE runs SET assumed=? WHERE id=?", ('{"x": 1}', a))
    other.execute("UPDATE runs SET dir_gone=1 WHERE id=?", (a,))
    other.execute("UPDATE runs SET fetched=? WHERE id=?", (json.dumps({"*.out": {"what": "copied", "at": 5}, "b": {"what": "not there", "at": 5}}), a))
    other.execute("INSERT INTO accepted (run, fp_then, fp_now, at) VALUES (?, 'a', 'b', 7)", (a,))
    other.execute("DELETE FROM accepted WHERE run=?", (a,))
    other.execute("UPDATE runs SET copied_at=9, copied=? WHERE id=?", (json.dumps({"a, \"b\"": [1, 2], "c": [3, 4], "d]": [5, 6]}), a))
    other.commit()
    other.close()
    h = self.y.run_history(a)
    self.assertEqual([e["say"] for e in h], [
      "asked for by you", "completed", "not to count", "to count, though its Try or Run does not (of the points n=1)",
      "counts as its Try or Run does again", "taken to have had x = 1", "its directory on the machine is another run's now",
      "fetched: 1 copied, 1 not there", "accepted as current", "no longer accepted as current", "copied back: 3 files"])
    self.assertEqual(h[-1]["at"], 9)

  def test_ended_at_once(self):
    """Pending, then ended within the second it started (0 s): running first all the same; cancelled while pending (Slurm
    gives it a start too): not."""
    a, b = self.run_(state="pending", queued=10), self.run_(slug="n=2", state="pending", queued=10)
    self.y.x("UPDATE runs SET state='completed', started=20, finished=20, elapsed=0, nodelist='nid1' WHERE id=?", (a,))
    self.y.x("UPDATE runs SET state='cancelled', started=20, finished=20, elapsed=0 WHERE id=?", (b,))
    self.assertEqual([(e["what"], e["at"]) for e in self.y.run_history(a)][-2:], [("running", 20), ("completed", 20)])
    self.assertEqual(self.whats(b)[-2:], ["pending", "cancelled"])

  def test_its_start_as_known_last(self):
    """Seen running by its own mark (this machine's time), then Slurm's start once it ended (whole seconds): the line
    running says Slurm's, as the run does (test_ran failed now and then: the fake Slurm's start was a second off)."""
    a = self.run_(state="pending", queued=10)
    self.y.x("UPDATE runs SET state='running', started=20.4, nodelist='nid1' WHERE id=?", (a,))
    self.y.x("UPDATE runs SET state='completed', started=19, finished=30 WHERE id=?", (a,))
    self.assertEqual([(e["what"], e["at"]) for e in self.y.run_history(a)][-2:], [("running", 19), ("completed", 30)])

  def test_without_a_state(self):
    """A row without a state (its column allows it): written all the same, asked for, no line of its state."""
    a = self.y.x("INSERT INTO runs (study, target, pkey, rep) VALUES (?, 'x', 'k', 1)", (self.name,))[0]
    self.y.x("UPDATE runs SET state='waiting' WHERE id=?", (a,))
    self.y.x("UPDATE runs SET state=NULL WHERE id=?", (a,))
    self.assertEqual(self.whats(a), ["asked", "waiting"])

  def test_rowcount_and_lastrowid(self):
    """As without the triggers: x gives them back, and code relies on them."""
    ids = [self.run_(state="waiting") for _ in range(2)]
    self.assertEqual(ids[1], self.y.q("SELECT MAX(id) AS m FROM runs")[0]["m"])
    self.assertEqual(self.y.x(f"UPDATE runs SET state='cancelled' WHERE id IN ({ids[0]}, {ids[1]})")[1], 2)
    self.assertEqual(self.y.x("UPDATE runs SET state='cancelled' WHERE id=? AND state='waiting'", (ids[0],))[1], 0)
    bid = self.y.x("INSERT INTO batches (study, kind, created) VALUES (?, 'try', 1)", (self.name,))[0]
    self.assertEqual(bid, self.y.q("SELECT MAX(id) AS m FROM batches")[0]["m"])

  def test_deleted(self):
    """Its events go with it (Delete; the study deleted)."""
    a, b = self.run_(), self.run_(slug="n=2")
    self.y.x("INSERT INTO accepted (run, fp_then, fp_now, at) VALUES (?, 'a', 'b', 7)", (a,))
    self.y.reset_run(a)
    self.assertEqual(self.y.q("SELECT COUNT(*) AS n FROM run_events WHERE run=?", (a,))[0]["n"], 0)
    self.y.x("DELETE FROM runs WHERE id=?", (b,))
    self.assertEqual(self.y.q("SELECT COUNT(*) AS n FROM run_events")[0]["n"], 0)

  def test_of_before(self):
    """A run of before (no events): lines of the times it kept; one under way at the update: those before its first event."""
    a = self.run_(state="completed", queued=100, submitted=110, started=120, finished=180, exit_code="0:0", nodelist="nid1",
                  copied_at=190, copied=json.dumps({"stdout": [1, 2]}))
    b = self.run_(slug="n=2", state="pending", queued=100, submitted=110, job="77_0")
    self.y.x("DELETE FROM run_events")
    self.y.x("INSERT INTO accepted (run, fp_then, fp_now, at) VALUES (?, 'a', 'b', 200)", (a,))
    h = self.y.run_history(a)
    self.assertEqual([(e["what"], e["at"], e["known"]) for e in h], [
      ("asked", 100, False), ("submitted", 110, False), ("running", 120, False), ("completed", 180, False), ("copied back", 190, False),
      ("accepted", 200, True)])
    self.assertEqual([e["say"] for e in h][:4], ["asked for by you", "submitted", "running on nid1", "completed"])
    self.assertEqual(h[4]["say"], "copied back: 1 file")
    self.y.x("UPDATE runs SET state='running', started=? WHERE id=?", (time.time(), b))
    self.assertEqual([(e["what"], e["known"]) for e in self.y.run_history(b)],
                     [("asked", False), ("submitted", False), ("running", True)])

  def test_opened_twice(self):
    """The schema and its triggers once, however often it is opened; an event each."""
    y2 = Yard(self.y.dir, self.y.config_path)
    try:
      names = [r["name"] for r in y2.q("SELECT name FROM sqlite_master WHERE type='trigger' ORDER BY name")]
      self.assertEqual(len(names), len(TRIGGERS))
      a = self.run_(state="waiting")
      y2.x("UPDATE runs SET state='cancelled' WHERE id=?", (a,))
      self.assertEqual(self.whats(a), ["asked", "waiting", "cancelled"])
    finally:
      y2.db.close()


del SubmitCase  # (its tests run where it is)
