"""The event log (events.py): every version of a machine, code or study is an event (history.py history_record), renames and
histories kept apart take theirs along, the past is written once (also with two shipyards opening at once), the log never
stands in the way of a save, a database of before opens; GET /api/activity."""

import http.client
import json
import sqlite3
import threading
import unittest
from http.server import ThreadingHTTPServer

from tests.support import Sandbox
from tests.unit.test_history import EXTRA, bump

from shipyard import events as E
from shipyard.common import SCHEMA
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
                     "#82 done: 10 ✓, 2 failed, 1 submission failed, 1 cancelled")
    self.assertEqual(E.batch_said(3, ["failed"]), "#3 done: 1 failed")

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
