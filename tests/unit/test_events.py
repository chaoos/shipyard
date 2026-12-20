"""The event log (events.py): every version of a machine, code or study is an event (history.py history_record), renames and
histories kept apart take theirs along, the past is written once (also with two shipyards opening at once), the log never
stands in the way of a save, a database of before opens; GET /api/activity. Every action is one event (ActionsTest): Run,
Try, Cancel, Delete, Count, Accept, Fetch, Verify, Build, Connect, Clean up, Test, …; a refused one or one that changed
nothing: none. What came of it (OutcomesTest): batches and builds that ended, Fetch, Verify, the connection, outdated runs,
runs pending long: each once, also with two shipyards."""

import http.client
import json
import sqlite3
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from tests.support import Sandbox
from tests.unit.test_history import EXTRA, bump
from tests.unit.test_fetch import OUT, FetchCase
from tests.unit.test_states import Case, T
from tests.pointcase import STEP, PointCase

from shipyard import events as E
from shipyard.common import SCHEMA
from shipyard.machines import Machine
from shipyard.web import Handler

NEW_TABLES = ("events", "event_of", "event_seen", "dismissed")


class Base(unittest.TestCase):
  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)
    env = self.sb.patched_env()
    env.__enter__()
    self.addCleanup(env.__exit__, None, None, None)
    self.y = self.open()

  def open(self):
    y = self.sb.yard()
    self.addCleanup(y.db.close)
    return y

  def log(self, **kw):
    return self.y.events_of(**kw)["events"]

  def of(self, kind, name, **kw):
    return [(e["who"], e["what"], e["summary"]) for e in self.log(kind=kind, subject=name, **kw)][::-1]

  def version(self, kind, name, n):
    return self.y.one("SELECT * FROM versions WHERE kind=? AND name=? AND n=?", (kind, name, n))

  def edit(self, rel, old, new):
    p = self.sb.cfg_dir / rel
    text = p.read_text()
    self.assertIn(old, text)
    p.write_text(text.replace(old, new))
    bump(p)


class PureTest(unittest.TestCase):
  def test_said(self):
    self.assertEqual(E.version_said("form", None, 14, ["job.sh: +2 −0 lines", "a = 1", "b = 2", "c = 3", "d = 4"]),
                     "saved v14: job.sh: +2 −0 lines, a = 1, b = 2, +2 more")
    self.assertEqual(E.version_said("TOML", None, 2, []), "saved v2")
    self.assertEqual(E.version_said("created", None, 1, []), "created")
    self.assertEqual(E.version_said("restore", "restored version 3; my note", 5, ["x"]), "restored version 3")
    self.assertEqual(E.version_said("copied", "copied from 2 (v14)", 1, []), "copied from 2 (v14)")
    self.assertEqual(E.version_said("outside", None, 3, ["jobs: 2 → 3"]), "changed outside shipyard, v3: jobs: 2 → 3")
    self.assertEqual(E.version_said("deleted", "outside shipyard", 4, []), "removed outside shipyard")
    self.assertEqual(E.version_said("deleted", None, 4, []), "removed")
    self.assertEqual(E.version_said("found", "again", 3, []), "found again")
    self.assertEqual(E.batch_said(82, ["completed"] * 10 + ["failed", "timeout", "submission failed", "cancelled"]),
                     "#82 done: 10 ✓, 3 failed, 1 cancelled")  # (sbatch refused one: with the failed)
    self.assertEqual(E.batch_said(3, ["failed"]), "#3 done: 1 failed")

  def test_failed_why(self):
    self.assertEqual([E.failed_why(*x) for x in (("timeout", None, None), ("failed", "15:0", None), ("failed", "0:9", None),
                                                 ("failed", None, "build 245 of demo@m%e:default failed: exit code 1"),
                                                 ("failed", "", "submit: m: sbatch: command not found"), ("failed", "0", "exit 127: srun: x not found"),
                                                 ("failed", None, None))],
                     ["timeout", "exit 15", "exit 0:9", "build 245 failed", "not submitted", "exit 127", None])
    self.assertEqual(E.batch_said(3, ["failed", "failed", "completed"], ["build 2 failed", "build 2 failed"], 30, 0.04), "#3 done: 1 ✓, 2 failed (build 2 failed), 30 s")
    self.assertEqual(E.took_said(3 * 86400 + 7200), "3 d 2 h")

  def test_who_and_group(self):
    self.assertEqual(E.version_who("outside", None), ("outside", "changed_outside"))
    self.assertEqual(E.version_who("found", None), ("outside", "found"))
    self.assertEqual(E.version_who("deleted", "outside shipyard"), ("outside", "removed_outside"))
    self.assertEqual(E.version_who("deleted", None), ("you", "removed"))
    self.assertEqual(E.version_who("plots", None), ("you", "save"))
    self.assertEqual([E.group_of("save", "you"), E.group_of("run", "you"), E.group_of("batch_done", "shipyard"),
                      E.group_of("changed_outside", "outside")], ["change", "action", "outcome", "change"])


class VersionsTest(Base):
  def test_an_event_per_save_with_its_version_and_text(self):
    self.y.config()
    self.assertEqual(self.of("code", "demo"), [("outside", "found", "found")])
    raw = self.y.history_now("codes", "demo")["TOML"].replace('"Release"', '"Debug"')
    self.y.save_entity("codes", "demo", raw=raw)
    e = self.log(kind="code", subject="demo")[0]
    v = self.version("codes", "demo", 2)
    self.assertEqual((e["who"], e["what"], e["group"], e["kind"], e["subject"]), ("you", "save", "change", "code", "demo"))
    self.assertEqual(e["summary"], 'saved v2: build_type: "Release" → "Debug"')
    self.assertEqual(e["refs"], {"version": v["id"]})
    self.assertEqual(e["detail"], {"n": 2, "origin": "TOML", "changes": ['build_type: "Release" → "Debug"']})
    self.assertEqual(e["of"], {"code": ["demo"]})
    self.y.save_entity("codes", "demo", raw=raw)  # (the same again: no version, no event)
    self.assertEqual(len(self.log(kind="code", subject="demo")), 2)
    self.assertEqual(self.log(kind="machine", subject="local")[0]["what"], "found")

  def test_outside_removed_restored(self):
    self.y.config()
    self.edit("machines/local.toml", "jobs = 2", "jobs = 3")
    self.y.config()
    self.assertEqual(self.of("machine", "local")[-1], ("outside", "changed_outside", "changed outside shipyard, v2: jobs: 2 → 3"))
    self.y.save_entity("codes", None, raw=EXTRA.format(path=self.sb.code), create=True)
    self.y.delete_entity("codes", "extra")
    raw = self.y.history_restore("codes", "extra", 1)["raw"]
    self.y.save_entity("codes", None, raw=raw.replace("extra", "back"), create=True, restore=1, restore_of="extra")
    self.assertEqual(self.of("code", "extra"), [])
    self.assertEqual(self.of("code", "back"), [("you", "save", "created"), ("you", "removed", "removed"),
                                                ("you", "save", "restored version 1 of removed code extra")])

  def test_removed_outside(self):
    self.y.save_entity("codes", None, raw=EXTRA.format(path=self.sb.code), create=True)
    (self.sb.cfg_dir / "codes" / "extra.toml").unlink()
    self.y._config = None
    self.y.config()
    self.assertEqual(self.of("code", "extra")[-1], ("outside", "removed_outside", "removed outside shipyard"))

  def test_copied(self):
    self.y.studies()
    r = self.y.copy_study("demo", id="7")
    self.assertEqual(self.of("study", r["name"]), [("you", "save", "copied from demo (v1)")])

  def test_a_version_is_written_also_when_quiet(self):
    self.y.config()
    with self.y.quiet():
      self.assertIsNone(self.y.event("run", "study", "demo", "Run…"))
      raw = self.y.history_now("codes", "demo")["TOML"].replace('"Release"', '"Debug"')
      self.y.save_entity("codes", "demo", raw=raw)
      with self.y.quiet():
        pass
      self.assertIsNone(self.y.event("run", "study", "demo", "Run…"))
    self.assertEqual([e["what"] for e in self.log()][:1], ["save"])
    self.assertIsNotNone(self.y.event("run", "study", "demo", "Run…", of=[("machine", "local%default")]))
    e = self.log()[0]
    self.assertEqual((e["what"], e["group"], e["of"]), ("run", "action", {"machine": ["local"], "study": ["demo"]}))

  def test_once(self):
    a = self.y.event("batch_done", "study", "demo", "#1 done", who="shipyard", once="batch:1")
    self.assertIsNotNone(a)
    self.assertIsNone(self.y.event("batch_done", "study", "demo", "#1 done", who="shipyard", once="batch:1"))
    self.assertEqual(len(self.log(kind="study", subject="demo", group="outcome")), 1)

  def test_many_runs_only_counted(self):
    self.y.event("delete", "study", "demo", "deleted", refs={"runs": list(range(250)), "batch": 3})
    e = self.log()[0]
    self.assertEqual((e["refs"], e["detail"]), ({"batch": 3}, {"runs": 250}))

  def test_a_broken_log_never_stops_a_save(self):
    self.y.config()
    self.y.x("DROP TABLE events")
    raw = self.y.history_now("codes", "demo")["TOML"].replace('"Release"', '"Debug"')
    with self.assertLogs("shipyard", "WARNING") as logs:
      self.y.save_entity("codes", "demo", raw=raw)
    self.assertEqual([v["origin"] for v in self.y.q("SELECT origin FROM versions WHERE kind='codes' AND name='demo' ORDER BY n")], ["found", "TOML"])
    self.assertTrue(any("events" in line for line in logs.output), logs.output)
    self.assertIn('"Debug"', (self.sb.cfg_dir / "codes" / "demo.toml").read_text())


class RenameTest(Base):
  def rename_by_hand(self, old, new):
    p = self.sb.cfg_dir / "codes" / f"{old}.toml"
    text = p.read_text()
    p.unlink()
    bump(self.sb.write(f"codes/{new}.toml", text.replace(f"[codes.{old}]", f"[codes.{new}]")))
    self.y._config = None

  def test_rename_by_hand_takes_the_events_along(self):
    self.y.save_entity("codes", None, raw=EXTRA.format(path=self.sb.code), create=True)
    self.y.event("build", "code", "extra", "Build: 1 build", of=[("machine", "local")])
    self.rename_by_hand("extra", "moved")
    self.y.config()  # (the scan: extra removed outside shipyard, moved found)
    self.assertEqual(self.of("code", "moved"), [("outside", "found", "found")])
    self.y.renamed_by_hand("codes", "extra", "moved")
    self.assertEqual(self.of("code", "extra"), [])
    self.assertEqual(self.of("code", "moved"), [("you", "save", "created"), ("you", "build", "Build: 1 build"),
                                                 ("you", "rename", "changed outside shipyard, v2: renamed extra → moved")])
    e = self.log(kind="code", subject="moved")[0]
    self.assertEqual((e["subject"], e["group"]), ("moved", "change"))
    self.assertEqual(self.log(kind="machine", subject="local", group="action")[0]["of"], {"code": ["moved"], "machine": ["local"]})
    self.assertEqual(self.y.q("SELECT COUNT(*) AS n FROM event_of WHERE name='extra'")[0]["n"], 0)

  def test_rename_onto_a_removed_name_keeps_its_events_apart(self):
    self.y.save_entity("codes", None, raw=EXTRA.format(path=self.sb.code).replace("extra", "gone"), create=True)
    self.y.delete_entity("codes", "gone")
    gone_id = self.y.history_last("codes", "gone")["id"]
    self.y.save_entity("codes", None, raw=EXTRA.format(path=self.sb.code), create=True)
    self.rename_by_hand("extra", "gone")
    self.y.renamed_by_hand("codes", "extra", "gone")
    self.assertEqual([w for _, w, _ in self.of("code", f"gone~{gone_id}")], ["save", "removed"])
    self.assertEqual([w for _, w, _ in self.of("code", "gone")], ["save", "rename"])

  def test_study_removed_and_its_id_given_anew_two_logs(self):
    self.y.studies()
    self.y.delete_study("demo")
    last = self.y.history_last("studies", "demo")["id"]
    self.assertEqual(self.of("study", "demo"), [("outside", "found", "found"), ("you", "removed", "removed")])
    self.sb.add_study("demo")
    self.y.studies()
    self.assertEqual(self.of("study", "demo"), [("outside", "found", "found")])
    self.assertEqual(self.of("study", f"demo~{last}"), [("outside", "found", "found"), ("you", "removed", "removed")])


class FiltersTest(Base):
  def test_since_before_who_group_limit(self):
    y = self.y
    ids = [y.event("run", "study", "demo", "Run…"), y.event("batch_done", "study", "demo", "#1 done", who="shipyard"),
           y.event("connect", "machine", "local", "connected"), y.event("found", "code", "demo", "found", who="outside")]
    self.assertEqual([e["id"] for e in self.log()][:4], ids[::-1])
    self.assertEqual([e["id"] for e in self.log(since=ids[1])], [ids[3], ids[2]])
    self.assertEqual([e["id"] for e in self.log(since=str(ids[1]), before=ids[3])], [ids[2]])
    at = y.one("SELECT at FROM events WHERE id=?", (ids[2],))["at"]
    self.assertEqual([e["id"] for e in self.log(since=at - 0.0001)][-2:], [ids[3], ids[2]][-2:])
    self.assertEqual([e["what"] for e in self.log(group="action")], ["connect", "run"])
    self.assertEqual([e["what"] for e in self.log(group="outcome,action")], ["connect", "batch_done", "run"])
    self.assertEqual({e["what"] for e in self.log(who="shipyard")}, {"batch_done"})
    self.assertEqual({e["what"] for e in self.log(who=["shipyard", "outside"], group="change")}, {"found"})
    self.assertEqual([e["subject"] for e in self.log(kind="machine")][:1], ["local"])
    got = y.events_of(limit=2)
    self.assertEqual((len(got["events"]), got["more"], got["newest"]), (2, True, ids[3]))
    with self.assertRaises(ValueError):
      y.events_of(group="nothing")


  def test_gone(self):
    """What an event's refs name and is deleted since: gone (the page links to the study instead)."""
    y = self.y
    y.x("INSERT INTO batches (id, study, kind, created) VALUES (5, 'demo', 'run', 1)")
    run = self.sb.add_run(y, "demo", "n=1", batch=5)
    y.event("run", "study", "demo", "Run…", {"batch": 5, "runs": [run, run + 1], "builds": [9999]})
    y.event("delete", "study", "demo", "deleted #6", {"batch": 6})
    y.event("connect", "machine", "local", "connected")
    self.assertEqual([e["gone"] for e in self.log()[:3]], [{}, {"batch": True}, {"runs": [run + 1], "builds": [9999]}])


class PastTest(Base):
  def test_the_past_once_with_two_yards_at_once(self):
    y = self.y
    y.config()
    y.studies()
    raw = y.history_now("codes", "demo")["TOML"].replace('"Release"', '"Debug"')
    y.save_entity("codes", "demo", raw=raw)
    t = "local%default"
    done = y.x("INSERT INTO batches (study, kind, created) VALUES ('demo', 'run', 5)")[0]
    going = y.x("INSERT INTO batches (study, kind, created) VALUES ('demo', 'try', 6)")[0]
    off = y.x("INSERT INTO batches (study, kind, created) VALUES ('demo', 'try', 7)")[0]
    bid = y.x("INSERT INTO builds (code, machine, variant, state, finished) VALUES ('demo', ?, 'default', 'done', 8)", (t,))[0]
    y.x("INSERT INTO builds (code, machine, variant, state) VALUES ('demo', ?, 'default', 'running')", (t,))
    for batch, state, fin in ((done, "completed", 20), (done, "failed", 30), (going, "completed", 10), (going, "running", None), (off, "cancelled", 9)):
      y.x("INSERT INTO runs (study, target, pkey, rep, state, batch, finished, build) VALUES ('demo', ?, 'k', 1, ?, ?, ?, ?)", (t, state, batch, fin, bid))
    # (as before the log: none of it)
    for sql in ("DELETE FROM events", "DELETE FROM event_of", "DELETE FROM settings WHERE key IN ('events_began', 'events_seen')"):
      y.x(sql)
    y.db.close()
    ys, errors = [], []

    def open_one():
      try:
        ys.append(self.sb.yard())
      except Exception as e:
        errors.append(e)
    threads = [threading.Thread(target=open_one) for _ in range(2)]
    for th in threads:
      th.start()
    for th in threads:
      th.join(60)
    self.assertEqual(errors, [])
    for x in ys:
      self.addCleanup(x.db.close)
    self.y = y = ys[0]
    nv = y.one("SELECT COUNT(*) AS n FROM versions")["n"]
    events = y.q("SELECT * FROM events ORDER BY id")
    self.assertEqual(len(events), nv + 1)  # (each version, and the batch that ended; not the one under way, nor the one all cancelled)
    self.assertEqual(len({e["detail"] for e in events}), 1)
    self.assertEqual(json.loads(events[0]["detail"]), {"backfilled": True})
    self.assertEqual([e["at"] for e in events], sorted(e["at"] for e in events))
    b = [e for e in events if e["what"] == "batch_done"]
    self.assertEqual([(e["summary"], e["at"], e["who"], e["subject"]) for e in b], [(f"#{done} done: 1 ✓, 1 failed", 30, "shipyard", "demo")])
    self.assertEqual(json.loads(b[0]["refs"]), {"batch": done})
    self.assertEqual(self.log(kind="study", subject="demo", group="outcome")[0]["of"], {"code": ["demo"], "machine": ["local"], "study": ["demo"]})
    saves = [e["summary"] for e in events if e["what"] == "save"]
    self.assertEqual(saves, ["v2 (TOML)"])
    began = float(y.setting("events_began"))
    self.assertEqual({r["id"]: r["ended"] for r in y.q("SELECT id, ended FROM batches")}, {done: began, going: None, off: began})
    self.assertEqual([r["noted"] for r in y.q("SELECT noted FROM builds ORDER BY id")], [began, None])
    got = y.events_of()
    self.assertEqual(got["left_off"], got["newest"])  # (nothing unread after it)
    self.assertEqual(got["newest"], events[-1]["id"])
    y3 = self.open()  # (a third start: nothing written again)
    self.assertEqual(y3.one("SELECT COUNT(*) AS n FROM events")["n"], nv + 1)

  def test_cut_short_again_at_the_next_start(self):
    self.y.studies()
    for sql in ("DELETE FROM events", "DELETE FROM event_of", "DELETE FROM settings WHERE key IN ('events_began', 'events_seen')"):
      self.y.x(sql)
    self.y.db.close()
    from unittest import mock
    with mock.patch.object(E.Events, "event_row", side_effect=RuntimeError("cut")), self.assertLogs("shipyard", "WARNING"):
      y = self.open()
    self.assertIsNone(y.setting("events_began"))
    self.assertEqual(y.one("SELECT COUNT(*) AS n FROM events")["n"], 0)
    y.db.close()
    y = self.open()
    self.assertIsNotNone(y.setting("events_began"))
    self.assertEqual(y.one("SELECT COUNT(*) AS n FROM events")["n"], y.one("SELECT COUNT(*) AS n FROM versions")["n"])

  def test_a_database_of_before(self):
    """Made with the schema of before (no log, none of the new columns): it opens, its versions and batches are in the log."""
    sb = Sandbox(study=False)
    self.addCleanup(sb.close)
    db = sqlite3.connect(sb.state / "shipyard.sqlite")
    db.executescript(SCHEMA)
    db.executescript("".join(f"DROP TABLE {t};" for t in NEW_TABLES))
    db.execute("PRAGMA user_version=1")
    db.execute("INSERT INTO versions (kind, name, n, at, origin, files) VALUES ('codes', 'demo', 1, 1.0, 'found', '{}')")
    db.execute("INSERT INTO batches (id, study, kind, created) VALUES (4, 's', 'run', 2)")
    db.execute("INSERT INTO runs (study, target, pkey, rep, state, batch, finished) VALUES ('s', 'local%default', 'k', 1, 'completed', 4, 3)")
    db.commit()
    db.close()
    y = sb.yard()
    self.addCleanup(y.db.close)
    self.assertEqual([(e["what"], e["summary"]) for e in y.events_of()["events"]], [("batch_done", "#4 done: 1 ✓"), ("found", "v1 (as found)")])
    self.assertIsNotNone(y.one("SELECT ended FROM batches WHERE id=4")["ended"])


class ActionsTest(Case):
  """Each action: one event, its text, what it is about, its refs; refused or nothing changed: none."""

  def setUp(self):
    self.y.x("UPDATE builds SET state='cancelled', finished=1 WHERE state IN ('queued', 'starting', 'running')")  # (of a test before: none asked for then)
    self.since = self.y.events_of(limit=1)["newest"]

  def acts(self, **kw):
    """The actions since the test began, oldest first: [(what, kind, subject, summary)]."""
    return [(e["what"], e["kind"], e["subject"], e["summary"]) for e in self.y.events_of(since=self.since, group="action", **kw)["events"]][::-1]

  def last(self):
    return self.y.events_of(since=self.since, group="action", limit=1)["events"][0]

  def test_run_try_again_cancel(self):
    self.study()
    r = self.y.submit_study(self.name)
    v = self.y.history_last("studies", self.name)["n"]
    self.assertEqual(self.acts(), [("run", "study", self.name, f"Run… → #{r['batch']}: 2 runs on local (with v{v})")])  # (its builds asked for: no event of their own)
    e = self.last()
    ids = [x["id"] for x in self.y.q("SELECT id FROM runs WHERE batch=? ORDER BY id", (r["batch"],))]
    self.assertEqual((e["refs"], e["detail"], e["of"]), ({"batch": r["batch"], "runs": ids, "builds": r["builds"]}, None,
                                                          {"code": ["demo"], "machine": ["local"], "study": [self.name]}))
    self.y.name_version(self.name, v, "first")
    self.assertEqual(self.acts()[-1][3], f"v{v} named first")
    t = self.y.submit_study(self.name, "try", only=["n=2"], on=[T])
    self.assertEqual(self.acts()[-1], ("try", "study", self.name, f"Try… → #{t['batch']}: 1 run on local (with v{v} first)"))
    with self.assertRaises(ValueError):  # (refused: none)
      self.y.submit_study(self.name, "try")
    self.assertEqual(self.y.cancel_study(self.name, on=[T]), 3)
    self.assertEqual(self.acts()[-1][3], f"cancelled 3 runs (#{r['batch']}, #{t['batch']})")
    self.assertEqual(self.y.cancel_study(self.name), 0)  # (nothing to cancel: none)
    a = self.y.submit_study(self.name, runs_=[ids[0]])
    self.assertEqual(self.acts()[-1][:2] + self.acts()[-1][3:], ("again", "study", f"Run again → #{a['batch']}: run {ids[0]} (with v{v} first)"))
    self.assertEqual([w for w, *_ in self.acts()], ["run", "name_version", "try", "cancel", "again"])

  def test_builds_could_not_be_asked_for(self):
    self.study()
    with mock.patch.object(type(self.y), "request", side_effect=RuntimeError("no way")), self.assertRaises(RuntimeError):
      self.y.submit_study(self.name)
    b = self.y.one("SELECT MAX(id) AS b FROM batches WHERE study=?", (self.name,))["b"]
    self.assertIsNotNone(b)  # (the batch is there: said)
    self.assertRegex(self.acts()[-1][3], rf"^Run… → #{b}: 2 runs on local \(with v\d+\); its builds could not be asked for: no way$")

  def test_build_and_update(self):
    self.study()
    r = self.y.build_runs(self.name)
    self.assertEqual(self.acts(), [("build", "study", self.name, f"Build: {len(r['builds'])} build")])
    self.assertEqual(self.last()["refs"], {"builds": r["builds"]})
    ids = self.y.request([("demo", T, "default")])  # (the same, joined: one event, the builds it is of)
    self.assertEqual(self.acts()[-1], ("build", "code", "demo", "Update: demo on local (1 build)"))
    self.y.cancel(ids[0])
    self.assertEqual(self.acts()[-1], ("cancel", "code", "demo", f"cancelled update {ids[0]}"))
    self.assertEqual(self.last()["of"], {"code": ["demo"], "machine": ["local"]})
    with self.assertRaises(ValueError):
      self.y.cancel(ids[0])
    self.y.request_stage([("demo", T, "default")], "clean", install=True)
    self.assertEqual(self.acts()[-1][3], "Clean with the install prefix: demo on local")
    self.assertEqual(len(self.acts()), 4)

  def test_delete_count_accept_assume(self):
    from tests.unit.test_accept import ONE
    self.study()
    b = self.batch()
    a, c = self.run_(batch=b), self.run_("n=2", batch=b)
    self.local(a, **{"out.txt": "x" * 4096})
    self.assertEqual(self.y.dont_count(self.name, [[a, None]]), 1)
    self.assertEqual(self.y.dont_count(self.name, [[a, None]]), 0)  # (nothing changed: none)
    self.y.dont_count(self.name, [[a, None]], off=False)
    self.y.set_batch(self.name, b, counts=False)
    self.y.set_batch(self.name, b, counts=False)
    self.y.set_batch(self.name, b, note="a note")  # (a note: not in the log)
    self.study(script=ONE)
    self.assertEqual(self.y.accept(self.name, [a, c])["runs"], [a, c])
    self.y.accept(self.name, [a], undo=True)
    self.assertEqual(self.acts(), [("dont_count", "study", self.name, f"run {a} does not count"), ("count", "study", self.name, f"run {a} counts again"),
                                   ("dont_count", "study", self.name, f"#{b} does not count (2 runs)"),
                                   ("accept", "study", self.name, "accepted as current: 2 runs"),
                                   ("unaccept", "study", self.name, f"no longer accepted as current: run {a}")])
    self.assertEqual(self.last()["refs"], {"runs": [a]})
    self.y.save_study_raw(self.name, self.y.study_form(self.name)["raw"].replace("[axes]", "[axes]\nq = [1, 2]"))
    self.y.assume(self.name, {"q": "1"}, [a, c])
    self.assertEqual(self.acts()[-1][3], "2 runs taken to have had q = 1")
    out = self.y.delete_batch(self.name, b)
    self.assertEqual(out["deleted"], 2)
    self.assertEqual(self.acts()[-1], ("delete", "study", self.name, f"deleted #{b}: 2 runs, 4 kB here"))
    e = self.last()
    self.assertEqual((e["refs"], e["detail"]["kb"]), ({"runs": [a, c], "batch": b}, 4))
    self.assertEqual(e["of"], {"code": ["demo"], "machine": ["local"], "study": [self.name]})
    self.assertEqual(e["gone"], {"batch": True, "runs": [a, c]})  # (its links: to the study)
    self.assertEqual([x["gone"] for x in self.y.events_of(since=self.since, group="action")["events"]][-1], {"runs": [a]})

  def test_delete_a_run_its_directory_there(self):
    self.study()
    d = self.sb.root / "studies" / self.name / "runs" / "x" / "1"
    d.mkdir(parents=True)
    a = self.run_(run_dir=str(d))
    self.y.reset_run(a)
    self.assertFalse(d.exists())
    self.assertEqual(self.acts(), [("delete", "study", self.name, f"deleted run {a}: its directory on local")])

  def test_fetch_verify_shared(self):
    self.study()
    a = self.run_()
    with mock.patch.object(type(self.y), "fetch_asked", lambda y, s, *x: ([y.one("SELECT * FROM runs WHERE id=?", (a,))], {a: {"missing": [{"what": "o"}]}})), \
         mock.patch.object(type(self.y), "fetch_thread", lambda y, fn: None):
      self.assertEqual(self.y.fetch_runs(self.name)["runs"], [a])
    self.assertEqual(self.acts(), [("fetch", "study", self.name, f"Fetch: run {a} from local")])
    self.y.x("UPDATE runs SET fetching=NULL WHERE id=?", (a,))
    self.y.verify_study(self.name)
    self.assertEqual(self.acts()[-1], ("verify", "study", self.name, "Verify: 1 ✗"))  # (not built yet)
    shared = self.sb.root / "studies" / self.name / "shared"
    (shared / "x").mkdir(parents=True)
    self.y.study_shared(self.name, {"machine": "local", "paths": ["x"]})
    self.assertFalse((shared / "x").exists())
    self.assertEqual(self.acts()[-1], ("delete_shared", "study", self.name, "deleted 1 shared directory on local"))
    with self.assertRaises(ValueError):
      self.y.study_shared(self.name, {"machine": "local", "paths": ["/abs"]})
    self.assertEqual(len(self.acts()), 3)

  def test_removed_copied(self):
    self.study()
    self.run_()
    self.local(self.run_("n=2"), **{"out.txt": "x" * 2048})
    c = self.y.copy_study(self.name, id=f"{self.name}_c")
    self.assertEqual(self.acts()[-1], ("copy", "study", self.name, f"copied to {c['name']}"))
    self.y.delete_study(self.name)
    e = self.y.events_of(since=self.since, kind="study", subject=self.name, limit=1)["events"][0]
    self.assertEqual((e["what"], e["group"]), ("removed", "change"))
    self.assertRegex(e["summary"], r"^removed: 2 runs, \d+ kB here$")
    self.assertEqual((e["detail"]["runs"], e["detail"]["origin"]), (2, "deleted"))

  def test_connect(self):
    self.sb.write("machines/far.toml", '[machines.far]\nhost = "far.invalid"\nroot = "/x"\n[machines.far.envs.a]\n')
    self.y._config = None
    with mock.patch.object(Machine, "connect", return_value="ok"), mock.patch.object(Machine, "disconnect", return_value="bye."), \
         mock.patch.object(type(self.y), "hosts_anew", lambda y, *h: None):
      self.y.connection("far", "disconnect")
      self.y.connection("far", "reconnect")
    with mock.patch.object(Machine, "connect", side_effect=ValueError("refused")), mock.patch.object(type(self.y), "hosts_anew", lambda y, *h: None), \
         self.assertRaises(ValueError):
      self.y.connection("far", "connect")
    with self.assertRaises(ValueError):
      self.y.connection("local", "connect")
    self.assertEqual(self.acts(), [("disconnect", "machine", "far", "disconnected"), ("connect", "machine", "far", "connected")])
    self.assertEqual(self.y.setting("disconnected:far"), "0")
    self.y.connected_by_hand("far")  # (shipyard connect)
    self.assertEqual(self.acts()[-1][0], "connect")
    (self.sb.cfg_dir / "machines" / "far.toml").unlink()
    self.y._config = None

  def test_clean_up(self):
    d = self.sb.root / "src" / "oldcode" / "default"
    d.mkdir(parents=True)
    (d / "f").write_text("x" * 3000)
    found = [i for i in self.y.orphans("local") if i["code"] == "oldcode"]
    self.assertEqual(len(self.y.prune("local", found)), 1)
    self.assertFalse(d.exists())
    self.assertEqual(self.acts(), [("prune", "machine", "local", f"cleaned up: 1 directory, {found[0]['kb']} kB")])
    self.assertEqual(self.y.prune("local", found), [])  # (nothing left: none)
    self.assertEqual(len(self.acts()), 1)

  def test_test_and_test_all(self):
    self.sb.write("machines/other.toml", f'[machines.other]\nroot = "{self.sb.root}"\n[machines.other.envs.default]\n')
    self.y._config = None
    good, bad = {"envs": [], "requires": []}, {"envs": [{"env": "default", "ok": False, "problem": "env: loading failed (exit code 1)"}], "requires": []}

    def wait(n):
      t0 = time.time()
      while (self.y.test_state(n)["now"] or {}).get("state") == "testing" and time.time() - t0 < 20:
        time.sleep(0.05)
    try:
      with mock.patch.object(type(self.y), "test_run", lambda y, t, *a: good if t["m"].name == "local" else bad):
        self.y.test_start("local")
        wait("local")
        self.y.test_all()
        wait("local")
        wait("other")
      self.assertEqual(self.acts(), [("test_machine", "machine", "local", "tested ✓"),
                                     ("test_machine", "machine", None, "Tested all machines: 1 ✓, 1 ✗ (other: environment default: env: loading failed (exit code 1))")])
      self.assertEqual(self.last()["of"], {"machine": ["local", "other"]})
    finally:
      (self.sb.cfg_dir / "machines" / "other.toml").unlink()
      self.y._config = None

  def test_a_broken_log_never_stops_an_action(self):
    self.study()
    self.y.x("ALTER TABLE events RENAME TO events_x")
    try:
      with self.assertLogs("shipyard", "WARNING") as logs:
        r = self.y.submit_study(self.name)
      self.assertEqual(r["runs"], 2)
      self.assertTrue(any("events" in line for line in logs.output), logs.output)
    finally:
      self.y.x("ALTER TABLE events_x RENAME TO events")
    self.y.cancel_study(self.name)


  def test_titles_not_known_never_stop_an_action(self):
    """The configuration does not read just as the event is written (changed outside shipyard meanwhile): the action is
    done all the same, said by the ids."""
    self.study()
    from shipyard.config import Config
    title, request, broken = Config.title, type(self.y).request, []

    def title_now(cfg, kind, id):
      if broken:
        raise ValueError("does not read")
      return title(cfg, kind, id)

    def request_then(*a, **kw):  # (the study read, its batch there: from now on it does not read)
      out = request(*a, **kw)
      broken.append(1)
      return out
    with mock.patch.object(Config, "title", title_now), mock.patch.object(type(self.y), "request", request_then):
      r = self.y.submit_study(self.name)
      self.assertEqual(r["runs"], 2)
      ids = self.y.request([("demo", T, "default")], deps=False)
    self.assertEqual(len(ids), 1)
    v = self.y.history_last("studies", self.name)["n"]
    self.assertEqual([a[3] for a in self.acts()], [f"Run… → #{r['batch']}: 2 runs on local (with v{v})", "Update: demo on local (1 build)"])


class PointActionsTest(PointCase):
  """The actions of a study of data points that are not of its repeats (those: test_collect_events.py)."""

  def setUp(self):
    self.since = self.y.events_of(limit=1)["newest"]

  def acts(self):
    return [(e["what"], e["kind"], e["subject"], e["summary"]) for e in self.y.events_of(since=self.since, group="action")["events"]][::-1]

  def test_removed_copied(self):
    """Removed: its attempts, jobs, Collects and what was said of its attempts go with it; not while one is under way."""
    self.study(tail=OUT.format("out.txt"))
    a, b = self.att(), self.att("step=a_n=2", dir="/far/x")
    self.local(b, **{"out.txt": "x" * 2048})
    self.y.x("INSERT INTO attempt_events (attempt, at, seen, what) VALUES (?, 1, 1, 'x')", (a,))
    self.y.x("INSERT INTO attempt_accepted (attempt, fp_then, fp_now, at) VALUES (?, 'a', 'b', 1)", (a,))
    c = self.y.copy_study(self.name, id=f"{self.name}_c")
    self.assertEqual(self.acts()[-1], ("copy", "study", self.name, f"copied to {c['name']}"))
    w = self.att(rep=2, state="queued")
    with self.assertRaisesRegex(ValueError, "has attempts under way: cancel them first"):
      self.y.delete_study(self.name)
    self.y.x("UPDATE attempts SET state='cancelled' WHERE id=?", (w,))
    self.y.delete_study(self.name)
    e = self.y.events_of(since=self.since, kind="study", subject=self.name, limit=1)["events"][0]
    self.assertEqual((e["what"], e["group"]), ("removed", "change"))
    self.assertRegex(e["summary"], r"^removed: 3 attempts, \d+ kB here; its directories on the machines stay$")
    self.assertEqual((e["detail"]["runs"], e["detail"]["batches"], e["detail"]["origin"]), (3, 3, "deleted"))
    left = [self.y.one(f"SELECT COUNT(*) AS n FROM {x} WHERE {k} IN ({','.join('?' * 3)})", (a, b, w))["n"]
            for x, k in (("attempts", "id"), ("attempt_events", "attempt"), ("attempt_accepted", "attempt"))]
    self.assertEqual(left + [self.y.one("SELECT COUNT(*) AS n FROM jobs WHERE study=?", (self.name,))["n"],
                             self.y.one("SELECT COUNT(*) AS n FROM batches WHERE study=?", (self.name,))["n"]], [0] * 5)


class OutcomesTest(PointCase):
  """What came of it (events_sweep, and where Fetch and Verify end): each once, of all shipyards; nothing when nothing
  happened."""

  def setUp(self):
    self.y.x("UPDATE builds SET state='cancelled', finished=1 WHERE state IN ('queued', 'starting', 'running')")
    self.y.events_sweep()  # (what the tests before left)
    self.since = self.y.events_of(limit=1)["newest"]

  def outs(self, y=None):
    """The outcomes since the test began, oldest first: [(what, subject, summary)]."""
    return [(e["what"], e["subject"], e["summary"]) for e in (y or self.y).events_of(since=self.since, group="outcome")["events"]][::-1]

  def last(self):
    return self.y.events_of(since=self.since, group="outcome", limit=1)["events"][0]

  def another(self):
    """A second shipyard on the same database (the CLI beside the server)."""
    y = self.sb.yard()
    self.addCleanup(y.db.close)
    return y

  def at(self, slug="step=a_n=1", rep=1, state="completed", submitted=None, est_start=None, **cols):
    """An attempt (its job submitted then, Slurm's estimated start)."""
    aid = self.att(slug, rep, state, **cols)
    self.y.x("UPDATE jobs SET submitted=?, est_start=?, state=? WHERE id=(SELECT job FROM attempts WHERE id=?)",
             (submitted, est_start, "queued" if state in ("pending", "queued") else state, aid))
    return aid

  def test_batch_done_once_with_two_shipyards(self):
    self.study()
    now = time.time()
    b = self.collect()
    self.at(batch=b, submitted=now - 3 * 3600 - 12 * 60 - 30, finished=now - 40, node_hours=30.4)
    c = self.at("step=a_n=2", state="running", batch=b, submitted=now - 3600, node_hours=10.2)
    self.y.events_sweep()
    self.assertEqual(self.outs(), [])  # (an attempt left)
    self.y.x("UPDATE attempts SET state='failed', exit_code='15:0', finished=? WHERE id=?", (now - 30, c))
    y2 = self.another()
    for y in (self.y, y2, self.y, y2):
      y.events_sweep()
    self.assertEqual(self.outs(), [("batch_done", self.name, f"#{b} done: 1 ✓, 1 failed (exit 15), 3 h 12 min, 41 node-hours")])
    e = self.last()
    self.assertEqual((e["who"], e["refs"], e["attention"], e["of"]), ("shipyard", {"batch": b}, True,
                                                                     {"code": ["demo"], "machine": ["local"], "study": [self.name]}))
    self.assertEqual((e["detail"]["ok"], e["detail"]["failed"]), (1, 1))
    self.assertIsNotNone(self.y.one("SELECT ended FROM batches WHERE id=?", (b,))["ended"])
    ok = self.collect()
    self.at(batch=ok, submitted=now - 100, finished=now - 10)
    off = self.collect()  # (all cancelled: Cancel said it)
    self.at(batch=off, state="cancelled")
    self.y.events_sweep()
    self.assertEqual(self.outs()[1:], [("batch_done", self.name, f"#{ok} done: 1 ✓, 1 min")])
    self.assertFalse(self.last()["attention"])
    self.assertIsNotNone(self.y.one("SELECT ended FROM batches WHERE id=?", (off,))["ended"])

  def test_what_ended_while_shipyard_was_off_at_its_start(self):
    self.study()
    b = self.collect()
    end = time.time() - 7200
    self.at(batch=b, state="timeout", submitted=end - 50, finished=end)
    bid = self.y.x("INSERT INTO builds (code, machine, variant, state, started, finished, error) VALUES ('demo', ?, 'default', 'failed', ?, ?, 'exit code 2')",
                   (T, end - 60, end))[0]
    y = self.another()  # (started again: its first look)
    y.events_sweep()
    self.assertEqual(self.outs(y), [("batch_done", self.name, f"#{b} done: 1 failed (timeout), 50 s (ended {E.clock_said(end)})"),
                                    ("build_failed", "demo", f"update {bid} on local%default failed: exit code 2")])

  def test_builds_in_each_of_their_ways(self):
    now, ids = time.time(), {}
    tests = {"exit": 8, "total": 120, "passed": 117, "failed": 3, "failed_tests": [], "ctest": True}
    for k, state, kind, error, t in (("done", "done", None, None, None), ("failed", "failed", "configure", "configure step failed: exit code 2", None),
                                     ("lost", "lost", None, "No heartbeat for a while", None),
                                     ("skipped", "skipped", None, "build 1 (that it needs) did not succeed", None),
                                     ("cancelled", "cancelled", None, "cancelled", None), ("test", "failed", "test", "3 of 120 tests failed", tests),
                                     ("running", "running", None, None, None)):
      ids[k] = self.y.x("INSERT INTO builds (code, machine, variant, state, kind, error, tests, started, finished) VALUES ('demo', ?, 'dbg', ?, ?, ?, ?, ?, ?)",
                        (T, state, kind, error, json.dumps(t) if t else None, now - 750, now if state != "running" else None))[0]
    self.another().events_sweep()
    self.y.events_sweep()
    on = "on local%default"
    self.assertEqual(self.outs(), [("build_done", "demo", f"update {ids['done']} of dbg {on} done in 12 min"),
                                   ("build_failed", "demo", f"configure {ids['failed']} of dbg {on} failed: configure step failed: exit code 2"),
                                   ("build_failed", "demo", f"update {ids['lost']} of dbg {on} lost: No heartbeat for a while"),
                                   ("build_skipped", "demo", f"update {ids['skipped']} of dbg {on} skipped: build 1 (that it needs) did not succeed"),
                                   ("build_failed", "demo", f"test run {ids['test']} of dbg {on}: tests: 3 of 120 failed")])
    got = self.y.events_of(since=self.since, group="outcome")["events"]
    self.assertEqual([e["attention"] for e in got][::-1], [False, True, True, False, True])
    self.assertEqual((got[-1]["refs"], got[-1]["of"]), ({"builds": [ids["done"]]}, {"code": ["demo"], "machine": ["local"]}))
    self.assertEqual({r["id"]: bool(r["noted"]) for r in self.y.q("SELECT id, noted FROM builds WHERE id >= ?", (ids["done"],))},
                     {i: k != "running" for k, i in ids.items()})
    self.y.x("UPDATE builds SET state='done', finished=? WHERE id=?", (now, ids["running"]))
    self.y.events_sweep()
    self.assertEqual(len(self.outs()), 6)

  def test_outdated_after_a_rebuild_not_after_a_save(self):
    self.study()
    built = lambda fp: self.y.x("INSERT INTO builds (code, machine, variant, state, sha, fingerprint, finished) VALUES ('demo', ?, 'default', 'done', ?, ?, ?)",  # noqa: E731
                                (T, "a" * 40, fp, time.time()))[0]
    b1 = built("host\ta\n")
    a, c = self.att(build=b1), self.att("step=a_n=2", build=b1)
    key = f"summary:{self.name}"
    summary = lambda: self.y.answer(key, lambda: self.y.study_summary(self.y.study(self.name)))  # noqa: E731  (as the page asks it)
    summary()
    self.y.events_sweep()
    self.assertEqual([x for x in self.outs() if x[0] == "outdated"], [])  # (the first: nothing to compare with)
    b2 = built("host\ta\nX\tb\n")
    self.y.events_sweep()  # (the build noted; the summary asked for, not waited for)
    summary()
    self.y.events_sweep()
    self.y.events_sweep()
    out = [x for x in self.outs() if x[0] == "outdated"]
    self.assertEqual(out, [("outdated", self.name, "demo rebuilt on local%default: 2 attempts outdated")])
    e = self.last()
    self.assertEqual((e["refs"], e["who"]), ({"runs": [a, c], "builds": [b2]}, "shipyard"))
    d = self.att(rep=2, build=b2)
    summary()
    self.study(step="echo one\n" + STEP)  # (a save outdates it, a build ended meanwhile: the save says so, no outcome)
    built("host\ta\nX\tc\n")
    self.y.events_sweep()
    summary()
    self.y.events_sweep()
    self.assertEqual(self.y.repeat_states(self.y.study(self.name))["attempts"][d]["current"], "outdated")
    self.assertEqual(len([x for x in self.outs() if x[0] == "outdated"]), 1)

  def test_connection_with_and_without_runs_under_way(self):
    self.sb.write("machines/far.toml", '[machines.far]\nhost = "far.invalid"\nroot = "/x"\n[machines.far.envs.a]\n')
    self.y._config = None
    y2 = self.another()
    try:
      with mock.patch.object(type(self.y), "hosts_anew", lambda y, *h: None):
        for y in (self.y, y2):
          y.contact_failed("far", "ssh: connect to host far.invalid port 22: Connection timed out")
          y.contact_failed("far", "ssh: connect to host far.invalid port 22: Connection timed out")  # (since the first)
        self.y.events_sweep()
        self.assertEqual(self.outs(), [])  # (not a minute yet)
        for y in (self.y, y2):
          y.contact["far"]["error_since"] -= 61
        self.y.events_sweep()
        self.assertEqual(self.outs(), [])  # (nothing under way there)
        j = self.y.x("INSERT INTO jobs (study, target, kind, state) VALUES ('x', 'far%a', 'repeat', 'queued')")[0]
        self.y.x("INSERT INTO attempts (study, target, pkey, rep, state, job) VALUES ('x', 'far%a', 'k', 1, 'queued', ?)", (j,))
        for y in (self.y, y2, self.y):
          y.events_sweep()
        self.assertEqual(self.outs(), [("disconnected", "far", "connection lost: ssh: connect to host far.invalid port 22: Connection timed out")])
        self.assertTrue(self.last()["attention"])
        self.y.contact_ok("far")
        y2.contact_ok("far")
        for y in (self.y, y2, self.y):
          y.events_sweep()
        self.assertEqual([x[0] for x in self.outs()], ["disconnected", "reconnected"])
        self.assertRegex(self.outs()[-1][2], r"^connection back after \d+ s$")
        self.y.set_setting("disconnected:far", "1")  # (the user's own Disconnect: an action, no outcome)
        self.y.contact_failed("far", "no answer")
        self.y.contact["far"]["error_since"] -= 61
        self.y.events_sweep()
        self.assertEqual(len(self.outs()), 2)
    finally:
      self.y.x("DELETE FROM attempts WHERE target='far%a'")
      self.y.x("DELETE FROM jobs WHERE target='far%a'")
      self.y.contact.pop("far", None)
      (self.sb.cfg_dir / "machines" / "far.toml").unlink()
      self.y._config = None

  def test_stuck_once(self):
    self.study()
    b = self.collect()
    day = time.time() - 90000
    ids = [self.at(slug, state="queued", batch=b, submitted=day, est_start="2026-12-20T03:00:00") for slug in ("step=a_n=1", "step=a_n=2")]
    self.at(batch=self.collect(), state="queued", submitted=time.time() - 3600)  # (an hour: not yet)
    for y in (self.y, self.another(), self.y):
      y.events_sweep()
    self.assertEqual(self.outs(), [("stuck", self.name, f"#{b}: 2 attempts pending for 1 d 1 h (Slurm's estimated start: 2026-12-20 03:00:00)")])
    self.assertEqual(self.last()["refs"], {"batch": b, "runs": ids})
    self.y.x("UPDATE attempts SET state='cancelled' WHERE study=?", (self.name,))

  def test_verify_failed(self):
    self.study()
    self.att()
    self.y.verify_study(self.name)
    self.assertEqual([x[0] for x in self.outs()], ["verify_failed"])
    self.assertRegex(self.outs()[0][2], r"^Verify failed on local%default: .+")
    e = self.last()
    self.assertEqual((e["attention"], e["of"]), (True, {"code": ["demo"], "machine": ["local"], "study": [self.name]}))
    self.assertEqual(e["detail"]["failed"][0]["target"], T)

  def test_a_failing_part_does_not_stop_the_others(self):
    self.study()
    b = self.collect()
    self.at(batch=b, finished=time.time())
    with mock.patch.object(type(self.y), "sweep_builds", side_effect=RuntimeError("broken")), self.assertLogs("shipyard", "WARNING"):
      self.y.events_sweep()
    self.assertEqual([x[0] for x in self.outs()], ["batch_done"])


class FetchOutcomeTest(FetchCase):
  def test_fetch_done_one_per_machine(self):
    self.study()
    a = self.ran(files={"out.json": "1"})
    b = self.ran("n=2", 2, files={"out.json": "2"})
    self.study(tail=OUT.format("out.json") + '\n[[output]]\nname = "b"\npath = "b.txt"')
    since = self.y.events_of(limit=1)["newest"]
    self.fetch()
    got = [(e["what"], e["summary"]) for e in self.y.events_of(since=since, group="action,outcome")["events"]][::-1]
    self.assertEqual(got, [("fetch", "Fetch: 2 attempts from local"), ("fetch_done", "Fetch from local: 2 files copied, 2 not there")])
    e = self.y.events_of(since=since, limit=1)["events"][0]
    self.assertEqual((e["who"], e["refs"], e["of"]), ("shipyard", {"runs": [a, b]}, {"code": ["demo"], "machine": ["local"], "study": [self.name]}))


class RouteTest(Base):
  def test_get_activity(self):
    self.y.config()
    self.y.event("run", "study", "demo", "Run… → #1: 2 runs", refs={"batch": 1})
    s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    s.daemon_threads = True
    s.hub, s.public, s.allowed_hosts, s.token, s.cookie = self.y, False, (), None, "events"
    threading.Thread(target=s.serve_forever, daemon=True).start()
    self.addCleanup(s.server_close)
    self.addCleanup(s.shutdown)

    def get(q):
      c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=20)
      self.addCleanup(c.close)
      c.request("GET", f"/api/activity{q}")
      r = c.getresponse()
      return r.status, json.loads(r.read())
    status, got = get("?kind=study&subject=demo&group=action")
    self.assertEqual(status, 200)
    self.assertEqual([(e["summary"], e["refs"]) for e in got["events"]], [("Run… → #1: 2 runs", {"batch": 1})])
    status, got = get("")
    self.assertEqual((status, {e["what"] for e in got["events"]}), (200, {"run", "found"}))
    self.assertEqual(get("?group=x")[0], 400)


if __name__ == "__main__":
  unittest.main()
