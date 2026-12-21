"""The answers of the page's polls kept while nothing they were made from changed (kept.py): after each change the kept one
is as one made from nothing; nothing changed, none is made; one at a time, the last known given meanwhile and told when
the new one is there; what they cost while only polls ask."""

import json
import shutil
import subprocess
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import git
from tests.unit.test_states import T, Case

from shipyard.hub import NotFound
from shipyard.kept import Kept
from shipyard.web import Handler

JOB = ("#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\ncat {run_dir}/in.txt\n"
       "{launcher} {prefix}/bin/demo --n {n} > deep.txt\n")
STUDY = ('name = "{0}"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\ncommit = "pin"\nrepeats = 2\nwarmup = 1\n\n[axes]\nn = [1, 2, 3]\n{1}\n\n'
         '[[files]]\nname = "in.txt"\nsource = "in.txt"\nfill = true\n\n[[output]]\npath = "a/b/*.txt"\n\n[[extract]]\nname = "time"\nfile = "a/b/*.txt"\nregex = "time: (.*)"\n')


class Asked(Handler):
  """The answers of the web server's routes, without one."""
  def __init__(self, y):
    self.server, self.headers, self.command, self.got = SimpleNamespace(hub=y, token="", public=False), {}, "GET", None

  def send_body(self, data, ctype, cache, etag=None, gz=None, code=200, name=None, headers=None):
    self.got = code, data, headers or {}


class KeptCase(Case):
  def setUp(self):
    y, self.made = self.y, []
    with y._kept_cv:
      for d in (y._kept, y._asks, y._kept_failed, y._looks, y._clones):
        d.clear()
    make = y.make_answer
    self.enterContext(mock.patch.object(y, "make_answer", lambda f, was: (self.made.append(1), make(f, was))[1]))
    self.enterContext(mock.patch.object(type(y), "SETTLES", 600))  # (else an answer about files just written is good for 2 s)


def differ(a, b, at=""):
  """Where two answers differ first (None: nowhere)."""
  if type(a) is type(b) and isinstance(a, (dict, list)):
    ks = list(dict.fromkeys([*a, *b])) if isinstance(a, dict) else range(max(len(a), len(b)))
    has = lambda x, k: k in x if isinstance(x, dict) else k < len(x)  # noqa: E731
    return next((d for k in ks if (d := differ(a[k], b[k], f"{at}/{k}") if has(a, k) and has(b, k) else f"{at}/{k}: only in one")), None)
  return None if a == b else f"{at}: {a!r:.200} != {b!r:.200}"


class ChangesTest(KeptCase):
  """Every answer of a study with runs of every kind, after every change there is."""
  def setUp(self):
    super().setUp()
    y = self.y
    self.name = "changes"
    self.sb.write("machines/far.toml", '[machines.far]\nhost = "far.invalid"\nroot = "/far"\nrun = { scheduler = "slurm", launch = "srun" }\n[machines.far.envs.default]\n')
    self.sb.write("codes/demo.toml", f'[codes.demo]\npath = "{self.sb.code}"\nmachines = ["local", "far"]\nbuild_system = "cmake"\nbuild_type = "Release"\n')
    d = self.sb.add_study(self.name, STUDY.format(self.name, "").replace('["local%default"]', '["local%default", "far%default"]'), script=JOB)
    (d / "in.txt").write_text("n {n}\n")
    (d / "more.py").write_text("X = 1\n")
    y._hosts["far.invalid"] = (time.monotonic() + 1e6, True)  # (its connection: open, not looked at)
    y.x("INSERT INTO settings VALUES ('root:far:/far', '/far')")
    y.root(y.machine("local"))
    s = y.study(self.name)
    self.builds = [y.x("INSERT INTO builds (code, machine, variant, state, env_sh, fingerprint, finished, sha) VALUES (?, ?, ?, 'done', '', 'host\ta\n', 1, 'aaaa')", k)[0]
                   for k in sorted({(r["code"], r["target"], r["instance"]) for r in y.runs_of(s)[0]})]
    self.b = self.batch()
    self.ids = [self.run_(k, queued=i, batch=self.b, copied="{}", asked='["a/b/*.txt"]') for i, k in enumerate(("n=1", "n=1", "n=2", "n=2", "n=3", "n=3"))]
    self.warm = self.run_("n=3", queued=9, warm=1)
    self.bad = self.run_("n=1", state="failed", queued=10, exit_code=3)
    self.files = [self.local(i) / "a" / "b" for i in self.ids]
    for f in self.files:
      f.mkdir(parents=True)
      (f / "x.txt").write_text("time: 1\n")
    y.dont_count(self.name, [[self.ids[1], None]])
    y.write_results(s)

  def asks(self) -> dict:
    h, out = Asked(self.y), {}
    for key, ask in {"plan": lambda: h.get_study({}, self.name), "studies": lambda: h.get_studies({}), "results": lambda: h.get_study_results({"data": "all"}, self.name),
                     "captured": lambda: h.get_study_captured({}, self.name), "batches": lambda: h.get_study_batches({}, self.name),
                     "verify": lambda: h.get_study_verify({}, self.name)}.items():
      try:
        ask()
        out[key] = json.loads(h.got[1])
      except (ValueError, NotFound) as e:
        out[key] = f"{type(e).__name__}: {e}"
    return out

  def from_nothing(self) -> dict:
    """Nothing this process keeps used (but what it alone knows of: what a build under way said, the connections)."""
    y = self.y
    with mock.patch.multiple(y, _kept={}, _studies={}, _summary={}, _selected={}, _missing={}, _fp_now={}, snapshots={}, locals={}, compared={}, _looks={}, _looker=None, create=True):
      return self.asks()

  def later(self):
    """The clones are looked at again (without the looker: what is known of them was seen too long ago to count)."""
    for x in self.y._looks.values():
      x.at -= 1000

  def test_as_made_from_nothing(self):
    y, sb, s = self.y, self.sb, self.y.study(self.name)
    toml, d = s.path, s.dir
    edit = lambda f, a, b: (self.assertIn(a, f.read_text()), f.write_text(f.read_text().replace(a, b, 1)))  # noqa: E731
    other = lambda sql: subprocess.run([sys.executable, "-c", "import sqlite3, sys\nwith sqlite3.connect(sys.argv[1]) as db: db.execute(sys.argv[2])",  # noqa: E731
                                        str(y.dir / "shipyard.sqlite"), sql], check=True, timeout=60)
    run = lambda i, what: y.x(f"UPDATE runs SET {what} WHERE id=?", (i,))  # noqa: E731
    job, stale = d / "job.sh", {"plan", "studies", "batches"}
    changes = [  # (what, how, the answers that say so; None: the same ones or not)
      ("a run ended", lambda: run(self.warm, "state='failed'"), {"plan"}),
      ("its values", lambda: run(self.ids[0], "metrics='{\"time\": 7}'"), {"plan"}),
      ("a run not to count", lambda: y.dont_count(self.name, [[self.ids[2], None]]), {"plan", "studies"}),
      ("a batch's note", lambda: y.set_batch(self.name, self.b, note="why"), {"plan", "batches"}),
      ("a batch that does not count", lambda: y.set_batch(self.name, self.b, counts=False), stale),
      ("and again", lambda: y.set_batch(self.name, self.b, counts=True), stale),
      ("a build ended", lambda: y.x("INSERT INTO builds (code, machine, variant, state, env_sh, fingerprint, finished, sha) SELECT code, machine, variant, 'done', '', 'host\ta\nX\tb\n', 2, sha "
                                    "FROM builds WHERE id=?", (self.builds[-1],)), {"plan"}),
      ("a build under way", lambda: self.under_way(), {"plan"}),
      ("how far it is", lambda: y.progress[self.running].update(done=7), {"plan"}),
      ("its memory", lambda: y.memory.update({self.running: {"job": 5}}), {"plan"}),
      ("a connection", lambda: y._hosts.update({"far.invalid": (time.monotonic() + 1e6, False)}), {"verify"}),
      ("a machine disconnected", lambda: y.set_setting("disconnected:far", "1"), None),
      ("a machine's root", lambda: y.x("UPDATE settings SET value='/elsewhere' WHERE key LIKE 'root:local:%'"), None),
      ("files of a run of before not moved", lambda: ((d / "real/r1").mkdir(parents=True), y.x("INSERT INTO moves (run, old_run, old_study, old_rep, src, dest, done) VALUES (?, ?, ?, 1, 'real/r1', '', 0)",
                                                                                                (self.ids[1], self.ids[1], self.name))), {"plan"}),
      ("they are gone", lambda: (d / "real/r1").rmdir(), {"plan"}),
      ("the pins", lambda: self.pin_anew(), {"plan"}),
      ("a file removed from a run's directory, three deep", lambda: (self.files[0] / "x.txt").unlink(), {"plan", "studies", "captured", "results"}),
      ("a run's directory removed", lambda: shutil.rmtree(self.files[4].parent.parent), {"plan", "studies", "captured", "results"}),
      ("a run that failed left its output", lambda: (self.local(self.bad, stderr="Segmentation fault\n")), None),
      ("results.csv removed", lambda: (s.results_dir / "results.csv").unlink(), {"plan"}),
      ("another shipyard's write", lambda: other(f"UPDATE runs SET state='failed', error='gone' WHERE id={self.ids[3]}"), stale | {"results"}),
      ("another's, of nothing here", lambda: other("INSERT INTO settings VALUES ('else', '1')"), set()),
      ("the job script", lambda: edit(job, "cat ", "echo a; cat "), stale),
      ("the change accepted", lambda: y.accept(self.name, runs=[self.ids[0]]), stale),
      ("not any more", lambda: y.accept(self.name, runs=[self.ids[0]], undo=True), stale),
      ("an input file", lambda: (d / "in.txt").write_text("N = {n}\n"), {"studies"}),  # (its time: a form open reads it again)
      ("a hook", lambda: (d / "more.py").write_text("X = 2\n"), None),
      ("a machine's file", lambda: edit(sb.cfg_dir / "machines/local.toml", 'launch = "srun"', 'launch = "srun --exact"'), None),
      ("study.toml", lambda: edit(toml, "n = [1, 2, 3]", "n = [1, 2, 3]\nm = [1]"), stale),
      ("assumed", lambda: y.assume(self.name, {"m": "1"}), stale),
      ("study.toml wrong", lambda: edit(toml, 'script = "job.sh"', 'script = "no.sh"'), {"plan", "studies", "results", "captured", "batches", "verify"}),
      ("its job script there after all", lambda: (d / "no.sh").write_text(JOB), {"plan", "studies", "results", "captured", "batches", "verify"}),
      ("a commit", lambda: ((sb.code / "a.txt").write_text("a"), git("add", "a.txt", cwd=sb.code), git("commit", "-q", "-m", "more", cwd=sb.code)), {"plan"}),
      ("a tracked file edited", lambda: (sb.code / "main.cpp").write_text("int main() {}\n"), {"plan"}),
      ("a branch checked out", lambda: (git("checkout", "-q", "--", ".", cwd=sb.code), git("checkout", "-q", "-b", "feature", cwd=sb.code)), {"studies", "plan"}),
      ("a CMake target", lambda: edit(sb.code / "CMakeLists.txt", "install(", "add_executable(second main.cpp)\ninstall("), {"studies"}),
      ("another study", lambda: sb.add_study("another"), {"studies"}),
      ("the configuration wrong", lambda: edit(sb.cfg_dir / "machines/local.toml", "jobs = 2", "jobs = 2 2"), {"plan", "studies", "results", "captured", "batches", "verify"}),
      ("and right", lambda: edit(sb.cfg_dir / "machines/local.toml", "jobs = 2 2", "jobs = 3"), {"plan", "studies", "results", "captured", "batches", "verify"}),
      ("deleted", lambda: (y.x("UPDATE runs SET state='failed' WHERE state NOT IN ('completed', 'failed')"), y.delete_study(self.name)), {"plan", "studies", "results", "captured", "batches", "verify"})]
    was = self.asks()
    for what, change, says in changes:
      self.asks()  # (a write of its own while it was made: once more)
      self.made.clear()
      with self.subTest(what):
        self.assertIsNone(differ(self.asks(), was))
        if what not in ("and right", "its job script there after all"):  # (one that is wrong: looked at each time)
          self.assertEqual(self.made, [], "made anew though nothing changed")
        change()
        self.later()
        got, new = self.asks(), self.from_nothing()
        before, was = was, new
        self.assertIsNone(differ(got, new))
        if says is not None:
          self.assertEqual(says - {k for k in new if new[k] != before[k]}, set(), "the change is not in the answer")

  def under_way(self):
    self.running = self.y.x("INSERT INTO builds (code, machine, variant, state) SELECT code, machine, variant, 'running' FROM builds WHERE id=?", (self.builds[-1],))[0]
    self.y.progress[self.running] = {"done": 1, "total": 9, "phase": "build"}

  def pin_anew(self):
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.sb.code, capture_output=True, text=True, check=True).stdout.strip()
    self.y.x("INSERT OR REPLACE INTO studies (name, pins) VALUES (?, ?)", (self.name, json.dumps({"demo:default": sha})))


class ChangesLookedTest(ChangesTest):
  """The same with the looks at the clones made beside the answers (looks.py), as serve has it."""
  def setUp(self):
    super().setUp()
    self.y.start_looks()

  def later(self):
    for c in self.y._clones.values():
      c.checked -= 1000


class AskTest(KeptCase):
  """Asking: who waits for what (no study: make is the test's)."""
  def setUp(self):
    super().setUp()
    self.key = f"plan:{self.id().rpartition('.')[2]}"
    self.value, self.y.version = 1, 0
    self.go = threading.Event()  # (of slow)
    self.began = threading.Event()
    self.addCleanup(self.go.set)
    self.y.set_setting(self.key, "1")
    self.n = 0

  def make(self):
    self.n += 1
    return {"v": self.y.setting(self.key), "n": self.n}

  def slow(self):
    self.began.set()
    v = self.make()
    self.go.wait(20)
    return v

  def write(self, v):
    self.y.set_setting(self.key, v)

  def ask(self, make=None, **kw):
    a, working = self.y.answer(self.key, make or self.make, **kw)
    return a and (json.loads(a.data)["v"] if a.error is None else a.error), working

  def wait(self, what):
    end = time.monotonic() + 20
    while not what():
      self.assertLess(time.monotonic(), end, "waited too long")
      time.sleep(0.005)

  def test_not_made_while_nothing_changed(self):
    a, _ = self.y.answer(self.key, self.make)
    self.assertEqual([self.y.answer(self.key, self.make) for _ in range(3)], [(a, False)] * 3)
    self.y.set_setting("something else", "1")  # (asked again, the same: as good as new)
    self.assertEqual(self.y.answer(self.key, self.make), (a, False))
    self.assertEqual(self.n, 1)

  def test_two_askers_one_made(self):
    got = []
    ts = [threading.Thread(target=lambda: got.append(self.ask(self.slow))) for _ in range(2)]
    for t in ts:
      t.start()
    self.began.wait(20)
    self.go.set()
    for t in ts:
      t.join(20)
    self.assertEqual((got, self.n), ([("1", False)] * 2, 1))

  def test_the_last_known_meanwhile_then_told(self):
    self.assertEqual(self.ask(), ("1", False))
    self.write("2")
    v = self.y.version
    self.assertEqual(self.ask(self.slow, wait=0.2), ("1", True))
    self.assertEqual(self.y.version, v)
    self.go.set()
    self.assertGreater(self.y.wait_change(v, 20), v)
    self.assertEqual(self.ask(wait=2), ("2", False))

  def test_none_known_yet(self):
    self.assertEqual(self.ask(self.slow, wait=0.05), (None, True))
    v = self.y.version
    self.go.set()
    self.assertGreater(self.y.wait_change(v, 20), v)
    self.assertEqual(self.ask(wait=0), ("1", False))

  def test_a_change_while_it_is_made(self):
    """One that began before it is not the answer to who asks after it."""
    t = threading.Thread(target=lambda: self.ask(self.slow))
    t.start()
    self.began.wait(20)
    self.write("2")
    got = []
    u = threading.Thread(target=lambda: got.append(self.ask()))
    u.start()
    self.wait(lambda: self.key in self.y._asks)
    self.go.set()
    t.join(20)
    u.join(20)
    self.assertEqual(got, [("2", False)])

  def test_an_error_is_an_answer(self):
    def bad():
      self.n += 1
      if self.y.setting(self.key) == "1":
        raise NotFound("No study x")
      return {"v": "here"}
    for _ in range(2):
      e, working = self.ask(bad, wait=2)
      self.assertEqual((type(e), str(e), working, self.n), (NotFound, "No study x", False, 1))
    self.write("2")
    self.assertEqual(self.ask(bad, now=True, wait=2), ("here", False))

  def test_one_that_fails(self):
    """An error not its own: said to who waits, logged else; the last known stays; tried again after a while, at once for the user."""
    clock = [1000.0]
    self.enterContext(mock.patch.object(self.y, "kept_clock", lambda: clock[0]))
    def broken():
      self.n += 1
      raise KeyError("x")
    said = self.enterContext(self.assertLogs("shipyard", "ERROR"))
    with self.assertRaises(KeyError):
      self.ask(broken, wait=2)
    self.assertIn("KeyError", said.output[0])
    with self.assertRaises(KeyError):  # (known: not tried)
      self.ask(broken, wait=2)
    self.assertEqual(self.n, 1)
    self.assertEqual(self.ask(now=True, wait=2), ("1", False))
    self.write("2")
    clock[0] += 100
    self.assertEqual(self.ask(broken, wait=2), ("1", True))
    n = self.n
    self.assertEqual(self.ask(wait=2), ("1", True))  # (not before AGAIN)
    self.assertEqual(self.n, n)
    clock[0] += self.y.AGAIN
    self.assertEqual(self.ask(now=True, wait=2), ("2", False))

  def test_pace_of_polls(self):
    """Made anew once in LOAD times as long as it took (at least PACE s) while only polls ask; at once for the user."""
    clock = [1000.0]
    self.enterContext(mock.patch.object(self.y, "kept_clock", lambda: clock[0]))
    def makes(took):
      def f():
        clock[0] += took
        return self.make()
      return f
    self.ask(makes(3))
    made = []
    for i in range(40):  # (a change and a poll a second)
      self.write(str(i + 2))
      clock[0] += 1
      if not self.ask(makes(0), wait=2)[1]:
        made.append(i)
      if made:
        break
    self.assertEqual(made, [3 * Kept.LOAD - 1])
    self.ask(makes(3), now=True)
    self.write("a")
    self.assertEqual(self.ask(wait=2), (str(made[0] + 2), True))
    self.assertEqual(self.ask(now=True, wait=2), ("a", False))

  def test_good_for_a_time(self):
    clock = [1000.0]
    self.enterContext(mock.patch.object(self.y, "kept_clock", lambda: clock[0]))
    def f():
      self.y.good_for(60)
      return self.make()
    self.ask(f)
    for after, n in ((59, 1), (2, 2), (1, 2)):
      clock[0] += after
      self.ask(f)
      self.assertEqual(self.n, n)

  def test_not_one_within_another(self):
    with self.assertLogs("shipyard", "ERROR"), self.assertRaisesRegex(RuntimeError, "asks for another"):
      self.ask(lambda: self.y.answer("plan:else", self.make))

  def test_few_are_kept(self):
    self.enterContext(mock.patch.object(type(self.y), "ANSWERS", 3))
    for i in (1, 2, 3, 1, 4):
      self.y.answer(f"plan:{i}", self.make)
    self.assertEqual(list(self.y._kept), ["plan:3", "plan:1", "plan:4"])
    self.y.answer("summary:1", self.make)
    self.y.forget("1")
    self.assertEqual(list(self.y._kept), ["plan:3", "plan:4"])

  def test_its_thread_again(self):
    self.enterContext(mock.patch.object(type(self.y), "IDLE", 0.01))
    for v in ("1", "2"):
      self.write(v)
      self.assertEqual(self.ask(), (v, False))
      self.wait(lambda: self.y._kept_worker is None)


class HeadTest(KeptCase):
  """A study's head (/api/study/ID/head): what it is, and its runs as last known, nothing worked out for it."""
  def head(self, name=None):
    h, no = Asked(self.y), mock.Mock(side_effect=AssertionError("worked out"))
    with mock.patch.multiple(self.y, runs_of=no, run_states=no, study_summary=no, study_plan=no):
      h.get_study_head({}, name or self.name)
    return json.loads(h.got[1])

  def test_at_once(self):
    self.study()
    h = self.head()
    self.assertEqual([h[k] for k in ("counts", "done", "at", "working", "ran")], [None, None, None, None, False])
    plan = self.y.study_plan(self.name)
    mine = {k: v for k, v in h.items() if k not in ("counts", "done", "at", "working", "ran")}
    self.assertEqual(mine, json.loads(json.dumps({k: plan[k] for k in mine})))  # (as the plan says it)
    self.assertLessEqual({"name", "title", "description", "codes", "targets_of", "dir", "results"}, set(mine))

  def test_counts_as_last_known(self):
    self.study()
    self.run_("n=1")
    Asked(self.y).get_studies({})
    h = self.head()
    self.assertEqual((h["counts"], h["working"], h["ran"]), (self.y.study_summary(self.y.study(self.name))["counts"], False, True))
    self.assertIsNotNone(h["at"])
    self.run_("n=2", queued=2)
    was, h = h, self.head()
    self.assertEqual((h["counts"], h["working"]), (was["counts"], True))  # (of before)

  def test_not_read_not_there(self):
    self.study()
    (self.sb.studies / self.name / "study.toml").write_text("name = [")
    h = self.head()
    self.assertEqual(sorted(h), ["error", "name"])
    with self.assertRaises(NotFound):
      self.head("nosuch")


class RoutesTest(unittest.TestCase):
  """Over HTTP: what the page asks (kept=1), and one of before (without)."""
  def test_headers(self):
    from tests.support import Sandbox
    import urllib.error
    import urllib.request
    sb = Sandbox()
    self.addCleanup(sb.close)
    def get(path, tag=None):
      try:
        with urllib.request.urlopen(urllib.request.Request(url + path, headers={"If-None-Match": tag} if tag else {}), timeout=60) as r:
          return r.status, r.headers, json.loads(r.read())
      except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()
    with sb.server() as url:
      code, h, plan = get("/api/study/demo?kept=1&now=1")
      self.assertEqual((code, plan["name"], h["X-Shipyard-Working"]), (200, "demo", None))
      self.assertAlmostEqual(float(h["X-Shipyard-At"]), time.time(), delta=60)
      code, again, body = get("/api/study/demo?kept=1", h["ETag"])
      self.assertEqual((code, again["ETag"], body), (304, h["ETag"], b""))
      self.assertGreaterEqual(float(again["X-Shipyard-At"]), float(h["X-Shipyard-At"]))
      (sb.studies / "demo" / "study.toml").write_text((sb.studies / "demo" / "study.toml").read_text().replace("[1, 2]", "[1, 2, 3]"))
      self.assertEqual([len(get("/api/study/demo", h["ETag"])[2]["runs"]) for _ in range(2)], [3, 3])  # (a page of before: the new one)
      self.assertEqual(get("/api/studies")[2]["studies"][0]["counts"], {"to do": 3})  # (demo converted when it started: its repeats)
      self.assertEqual([get(f"/api/study/{n}?kept=1")[0] for n in ("demo/results", "demo/captured", "demo/batches", "demo/verify", "demo/head", "no", "no/results", "no/head")],
                       [200, 200, 200, 200, 200, 404, 404, 404])


if __name__ == "__main__":
  unittest.main()
