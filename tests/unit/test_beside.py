"""What the page shows is read beside a Submit or a Save under way (yard.py showing), which hold the lock: it waits
for neither, and has what is committed by then; what acts on what it reads waits; a draft is the configuration of its own
thread only."""

import contextlib
import http.client
import json
import sqlite3
import threading
from http.server import ThreadingHTTPServer
from unittest import mock

from tests.unit.test_states import T, Case

from shipyard.forms import to_form
from shipyard.runs.migrate import ANEW
from shipyard.web import Handler

INSERT = "INSERT INTO settings VALUES (?, '1')"


class BesideCase(Case):
  def setUp(self):
    self.study(name="beside")

  def n(self):
    return self.y.q("SELECT COUNT(*) AS n FROM settings WHERE key=?", (self.id(),))[0]["n"]

  def thread(self, fn, shows=True):
    """fn on a thread of its own, begun: (the thread, [what it gave, or raised])."""
    out = []

    def run():
      with self.y.showing() if shows else contextlib.nullcontext():
        try:
          out.append(fn())
        except Exception as e:
          out.append(e)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    self.addCleanup(t.join, 20)
    return t, out

  def shown(self, fn):
    """What fn gives a thread that only shows: at once, whoever holds the lock."""
    t, out = self.thread(fn)
    t.join(20)
    self.assertFalse(t.is_alive(), "it waits")
    return out[0]


class BesideTest(BesideCase):
  def test_rows(self):
    """Not committed yet: seen by the one who writes it, not beside him; what acts waits for him."""
    y = self.y
    with y.lock:
      y.db.execute(INSERT, (self.id(),))
      self.assertEqual(self.n(), 1)
      with y.showing(), y.one_answer():
        self.assertEqual(self.n(), 1)
      self.assertEqual(self.shown(self.n), 0)
      acts, got = self.thread(self.n, shows=False)
      acts.join(0.3)
      self.assertTrue(acts.is_alive())
      y.db.commit()
      self.assertEqual(self.shown(self.n), 1)
    acts.join(20)
    self.assertEqual(got, [1])

  def test_a_write_committed_amid_an_answer(self):
    y, wrote, go = self.y, threading.Event(), threading.Event()

    def write():
      with y.lock:
        y.db.execute(INSERT, (self.id(),))
        wrote.set()
        go.wait(20)
        y.db.commit()
    t, _ = self.thread(write, shows=False)
    self.assertTrue(wrote.wait(20))
    with y.one_answer():
      self.assertEqual((self.n(), self.n()), (0, 0))
      go.set()
      t.join(20)
      self.assertEqual(self.n(), 1)

  def test_only_reads(self):
    y = self.y
    with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"), y.reading() as db:
      db.execute(INSERT, (self.id(),))
    with self.assertRaises(sqlite3.ProgrammingError):  # (an error in it: not used again)
      db.execute("SELECT 1")
    self.assertEqual(self.n(), 0)
    with contextlib.ExitStack() as many:
      dbs = {id(many.enter_context(y.reading())) for _ in range(12)}
    self.assertEqual((len(dbs), y._readers.qsize()), (12, 8))
    with y.reading() as db:
      self.assertIn(id(db), dbs)

  def test_a_draft_is_its_threads_own(self):
    """The Summary of a form not saved, rendered (it waits for no Submit either), beside who asks for the configuration."""
    y, saved, seen, render = self.y, self.y.config(), [], self.y.render
    form = {**to_form("codes", saved.codes["demo"]), "build_type": "Debug"}

    def rendered(*a, **kw):
      seen.append((y.config() is saved, self.shown(y.config) is saved, y._config is saved))
      return render(*a, **kw)
    with mock.patch.object(y, "render", rendered), y.lock:
      out = self.shown(lambda: y.config_draft("codes", "demo", form=form))
      self.assertTrue(self.shown(lambda: y.config_explain("demo", form=form))["explain"])
    self.assertTrue(out["changed"])
    self.assertIsNone(out["error"])
    self.assertEqual(set(seen), {(True, True, True), (False, True, True)})
    self.assertIs(y.config(), saved)

  def test_an_answer_within_a_draft(self):
    y, draft = self.y, object()
    with y.as_config(draft):
      with y.one_answer():
        self.assertIs(y.config(), draft)
      self.assertIs(y.config(), draft)
    self.assertIsNot(y.config(), draft)


class SavesTest(BesideCase):
  def save(self, variants, renames=None):
    y = self.y
    return y.save_entity("codes", "demo", form={**to_form("codes", y.config().codes["demo"]), "variants": variants}, renames=renames)

  def test_renames(self):
    """A Save is not waited for, but one that renames: until the builds have gone along, they would be of none."""
    y, saved, moved = self.y, self.y.history_saved, self.y.rename_history

    def in_save(*a, **kw):
      v = saved(*a, **kw)
      y.config()  # (read anew by the one who saves)
      self.assertEqual(self.shown(lambda: y.config().variants("demo")), ["default", "a"])
      return v
    with mock.patch.object(y, "history_saved", in_save):
      self.save({"a": {"build_type": "Debug"}})
    y.x("INSERT INTO builds (code, machine, variant, state) VALUES ('demo', ?, 'a', 'done')", (T,))
    waits = []

    def in_rename(*a, **kw):
      y.config()
      t, out = self.thread(lambda: (y.config().variants("demo"), y.last("demo", T, "b") is not None))
      t.join(0.3)
      waits.append((t.is_alive(), t, out))
      return moved(*a, **kw)
    with mock.patch.object(y, "rename_history", in_rename):
      self.save({"b": {"build_type": "Debug"}}, {"a": "b"})
    (waited, t, out), = waits
    t.join(20)
    self.assertEqual((waited, out), (True, [(["default", "b"], True)]))
    with y.lock:
      self.assertEqual(self.shown(lambda: y.config().variants("demo")), ["default", "b"])

  def test_half_a_submit(self):
    """The scheduler at the moment a Submit's runs are there and their builds not asked for yet: it waits, or they would
    fail with the build of before, or go in with it."""
    y, name, request, looks = self.y, self.name, self.y.request, []
    s = y.study(name)
    inst = y.runs_of(s)[0][0]["instance"]
    y.x("INSERT INTO builds (code, machine, variant, state, finished, error) VALUES ('demo', ?, ?, 'failed', 1, 'of before')", (T, inst))

    def requested(todo):
      self.assertEqual(self.shown(lambda: len(y.q("SELECT id FROM runs WHERE study=?", (name,)))), 2)
      looks.append(self.thread(y.advance_studies, shows=False)[0])
      looks[0].join(0.3)
      self.assertTrue(looks[0].is_alive())
      return request(todo)
    with mock.patch.object(y, "request", requested):
      self.assertEqual(y.submit_study(name)["runs"], 2)
    looks[0].join(20)
    self.assertEqual([r["state"] for r in y.q("SELECT state FROM runs WHERE study=?", (name,))], ["waiting"] * 2)


class PageTest(BesideCase):
  """Over HTTP, while the lock is held: each answer comes."""
  def setUp(self):
    super().setUp()
    y = self.y
    self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    self.server.daemon_threads = True
    s = self.server
    s.hub, s.public, s.allowed_hosts, s.token, s.cookie = y, False, (), None, "beside"
    threading.Thread(target=s.serve_forever, daemon=True).start()
    self.addCleanup(s.server_close)
    self.addCleanup(s.shutdown)

  def ask(self, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=20)
    self.addCleanup(c.close)
    c.request("GET" if body is None else "POST", f"/api/{path}", None if body is None else json.dumps(body), {"Content-Type": "application/json"})
    r = c.getresponse()
    data = r.read()
    self.assertEqual(r.status, 200, (path, data[:300]))
    return json.loads(data)

  def test_answers(self):
    y, name = self.y, self.name
    rid = self.run_()
    demo = to_form("codes", y.config().codes["demo"])
    sform = y.study_form(name)["form"]
    asks = [(p, None) for p in (
      "state?light=1", "state", "matrix", "counts", "activity", "studies", "config", f"study/{name}", f"study/{name}/results", f"study/{name}/captured", f"study/{name}/batches",
      f"study/{name}/verify", f"study/{name}/form", f"study/{name}/selections", f"run/{rid}", "machine/local/cleanup", f"cell?code=demo&machine={T.replace('%', '%25')}",
      "history/codes/demo", "history/machines/local", f"history/studies/{name}", "project-names?code=demo", f"instances?code=demo&machine={T.replace('%', '%25')}")]
    asks += [("studies/preview", {"name": name, "form": sform}), ("studies/check", {"name": name, "form": sform}), ("studies/builds", {"name": name, "form": sform}),
             ("config-draft/codes", {"orig": "demo", "form": demo}), ("config/explain", {"name": "demo", "form": demo}), (f"study/{name}/outdated", {"runs": [rid]})]
    y.set_setting(ANEW + name, "1")  # (its files of before could not be moved, nor those of one not listed: tried once)
    self.addCleanup(y.x, "DELETE FROM settings WHERE key=?", (ANEW + name,))
    self.enterContext(mock.patch.multiple(y, pool_left={name, "gone"}, _pool_tried={name}, create=True))
    before = [self.ask(*a) for a in asks]  # (what is written once, is: the history, a run's error)
    with y.lock:
      y.db.execute("UPDATE runs SET state='failed' WHERE id=?", (rid,))
      y._kept.clear()
      for a, was in zip(asks, before):
        got = self.ask(*a)
        if a[0] == f"study/{name}":  # (as it was: not committed)
          self.assertEqual([r["run"]["state"] for r in got["runs"] if r["run"]], ["completed"])
          self.assertEqual(got["runs"], was["runs"])
      y.db.rollback()
