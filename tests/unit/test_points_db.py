"""The tables of a study of data points (common.py: POINT_TABLES, POINT_TRIGGERS; docs/plan/40-data-points.md §1): jobs carry
attempts, an attempt's history is written by the database as a run's is, an attempt's id goes on from the runs', and an
older database gets them added with nothing else changed."""

import json
import sqlite3
import unittest

from tests.support import Sandbox


class PointTablesTest(unittest.TestCase):
  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)

  def yard(self):
    with self.sb.patched_env():
      return self.sb.yard()

  def events(self, y, aid):
    return [(r["what"], r["text"]) for r in y.q("SELECT what, text FROM attempt_events WHERE attempt=? ORDER BY id", (aid,))]

  def test_an_attempts_id_goes_on_from_the_runs_and_back(self):
    y = self.yard()
    rid = self.sb.add_run(y, "demo", "n=1")
    y.x("INSERT INTO runs (study, target, pkey, rep, state) VALUES ('demo', 'local%default', 'k', 1, 'completed')")
    last = y.q("SELECT max(id) AS m FROM runs")[0]["m"]
    self.assertGreater(last, rid)
    y = self.yard()  # (as the database is opened)
    aid = y.x("INSERT INTO attempts (study, target, pkey, rep) VALUES ('demo', 'local%default', 'k', 1)")[0]
    self.assertEqual(aid, last + 1)
    y = self.yard()
    self.assertEqual(y.x("INSERT INTO runs (study, target, pkey, rep) VALUES ('demo', 'local%default', 'k', 1)")[0], aid + 1)

  def test_an_attempts_history_is_written_by_the_database(self):
    y = self.yard()
    bid = y.x("INSERT INTO batches (study, kind, created) VALUES ('demo', 'collect', 0)")[0]
    jid = y.x("INSERT INTO jobs (study, target, batch, kind) VALUES ('demo', 'local%default', ?, 'warm')", (bid,))[0]
    aid = y.x("INSERT INTO attempts (study, target, pkey, rep, warm, job, seq, state) VALUES ('demo', 'local%default', 'k', 1, 1, ?, 0, 'queued')", (jid,))[0]
    y.x("UPDATE attempts SET state='running', started=100 WHERE id=?", (aid,))
    y.x("UPDATE attempts SET state='failed', exit_code='134:0', finished=200 WHERE id=?", (aid,))
    y.x("UPDATE attempts SET copied='{\"a\": [1, 2], \"b\": [3, 4]}', copied_at=300 WHERE id=?", (aid,))
    y.x("UPDATE attempts SET dont_count=1 WHERE id=?", (aid,))
    y.x("INSERT INTO attempt_accepted (attempt, fp_then, fp_now, at) VALUES (?, 'a', 'b', 400)", (aid,))
    self.assertEqual(self.events(y, aid), [("asked", None), ("queued", None), ("running", None), ("failed", "exit 134"),
                                           ("copied back", "2"), ("not to count", None), ("accepted", None)])
    self.assertEqual(y.q("SELECT at FROM attempt_events WHERE attempt=? AND what='failed'", (aid,))[0]["at"], 200)
    y.x("DELETE FROM attempts WHERE id=?", (aid,))
    self.assertEqual(self.events(y, aid), [])
    self.assertEqual(y.q("SELECT count(*) AS n FROM attempt_accepted")[0]["n"], 0)

  def test_one_that_never_started_did_not_run(self):
    y = self.yard()
    aid = y.x("INSERT INTO attempts (study, target, pkey, rep, state) VALUES ('demo', 'local%default', 'k', 2, 'queued')")[0]
    y.x("UPDATE attempts SET state='not run', reason='warm-up failed' WHERE id=?", (aid,))
    self.assertEqual(self.events(y, aid)[-1], ("not run", "warm-up failed"))
    self.assertNotIn(("running", None), self.events(y, aid))

  def test_one_numbering_of_runs_and_attempts_while_open(self):
    y = self.yard()
    a = y.x("INSERT INTO attempts (study, target, pkey, rep) VALUES ('demo', 'local%default', 'k', 1)")[0]
    r = self.sb.add_run(y, "demo", "n=1")
    b = y.x("INSERT INTO attempts (study, target, pkey, rep) VALUES ('demo', 'local%default', 'k', 2)")[0]
    self.assertLess(a, r)
    self.assertLess(r, b)

  def test_an_older_database_gets_them_with_its_runs_as_they_were(self):
    y = self.yard()
    rid = self.sb.add_run(y, "demo", "n=1")
    db = self.sb.state / "shipyard.sqlite"
    y.db.close()
    con = sqlite3.connect(db)
    for t in ("attempts", "jobs", "attempt_events", "attempt_accepted"):
      con.execute(f"DROP TABLE {t}")
    con.execute("DELETE FROM sqlite_sequence WHERE name='attempts'")
    con.commit()
    con.close()
    y = self.yard()
    self.assertEqual(y.q("SELECT state FROM runs WHERE id=?", (rid,))[0]["state"], "completed")
    self.assertGreater(y.x("INSERT INTO attempts (study, target, pkey, rep) VALUES ('demo', 'local%default', 'k', 1)")[0], rid)

  def test_an_older_database_gets_the_time_limit_of_each_attempt(self):
    """Once: its step's, a warm-up's its own, in the study's version its Run was made of; none of a run of before, nor
    of a step that version does not have."""
    y = self.yard()
    toml = """\
      name = "dp"
      code = "demo"
      targets = ["local%default"]
      repeats = 2
      warmup = 1
      [axes]
      n = [1, 2]
      [[step]]
      name = "a"
      time = "00:05:00"
      warm_time = "01:30:00"
      script = "true"
      [[step]]
      name = "b"
      time = "00:00:00"
      script = "true"
      """
    f = self.sb.add_study("dp", toml) / "study.toml"
    then = y.history_current_id("studies", "dp")
    f.write_text(f.read_text().replace("00:05:00", "00:20:00"))
    now = y.history_current_id("studies", "dp")
    self.assertNotEqual(then, now)
    job, before = [y.x("INSERT INTO jobs (study, target, old_run) VALUES ('dp', 'local%default', ?)", (r,))[0] for r in (None, 7)]
    ids = [y.x("INSERT INTO attempts (study, target, pkey, rep, warm, point, job, settings) VALUES ('dp', 'local%default', 'k', 1, ?, ?, ?, ?)",
               (warm, json.dumps({"step": step, "n": 1}), j, v))[0]
           for step, warm, j, v in (("a", 0, job, then), ("a", 1, job, then), ("a", 0, job, now), ("b", 1, job, now), ("gone", 0, job, now), ("a", 0, before, then), ("a", 0, job, None))]
    y.x("ALTER TABLE attempts DROP COLUMN limit_s")
    y.db.close()
    y = self.yard()
    limits = lambda: [y.q("SELECT limit_s FROM attempts WHERE id=?", (i,))[0]["limit_s"] for i in ids]
    self.assertEqual(limits(), [300, 5400, 1200, 0, None, None, None])
    y.x("UPDATE attempts SET limit_s=NULL")
    y.db.close()
    y = self.yard()
    self.assertEqual(set(limits()), {None})  # (once)


if __name__ == "__main__":
  unittest.main()
