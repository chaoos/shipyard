"""The matrix' builds read in one go (status.py AllJobs): its cells as without; and the looks at the clones beside the page's
answers (looks.py): none made while nothing changed, each change seen, what acts looks itself, one that hangs holds up its own
only."""

import itertools
import json
import subprocess
import threading
import time
from unittest import mock

from tests.support import git
from tests.unit.test_states import T, Case

from shipyard import clones, looks
from shipyard.clones import clone_stamp
from shipyard.status import AllJobs
from shipyard.web import Handler


def head(cwd) -> str:
  return subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class CellsTest(Case):
  def job(self, variant="default", state="done", **cols):
    row = {"code": "demo", "machine": T, "variant": variant, "state": state, "finished": 1, "fingerprint": "host\ta\nmissing X\n", "recipe": "old",
           "configure_sh": "cmake -DCMAKE_BUILD_TYPE=Debug", **cols}
    return self.y.x(f"INSERT INTO builds ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))[0]

  def setUp(self):
    y, sb = self.y, self.sb
    self.names = ["none", "built", "failed", "targets", "cleaned", "configured", "installed", "under", "pruned", "renamed", "tested", "long"]
    sb.write("codes/demo.toml", f'[codes.demo]\npath = "{sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\nneeds = ["lib"]\nrequires_env = ["X"]\n'
             + "".join(f"[codes.demo.variants.{n}]\n" for n in self.names))
    sb.write("codes/lib.toml", f'[codes.lib]\npath = "{sb.code}"\nmachines = ["local"]\nbuild = "make"\n')
    for t in ("builds", "checks"):
      y.x(f"DELETE FROM {t}")
    lib = self.job(code="lib", kind=None)
    self.job("built", deps=json.dumps({"lib": lib}), kind="compile")
    self.job("failed")
    self.job("failed", "failed", error="no")
    self.job("targets", target="a b")
    self.job("cleaned", config_state="key")
    self.job("cleaned", kind="clean", config_state="")
    self.job("configured", kind="configure", config_state="key")
    self.job("installed", install_sh="x", build_type="Release")
    self.job("installed", kind="install", install_sh="x")
    self.job("under", install_sh="x")
    self.job("under", "running", finished=None, progress='{"phase": "build", "pct": 5, "at": 1}')
    self.job("under", "queued", kind="test", finished=None)
    self.job("pruned", "pruned")
    self.job("renamed", renamed_from="demo:then")
    i = self.job("tested", tests='{"failed": 0}')
    self.job("tested", kind="test", tests_of=i, tests='{"failed": 1}')
    self.job("tested", kind="test", tests_of=i, tests='{"failed": 2}', target="one")
    y.x("INSERT INTO checks VALUES ('demo', ?, 'tested', ?, 9, 'host\ta\n', '-x')", (T, i))
    for n in range(4):  # (builds of studies: of three two whose newest is there)
      self.job(f"long[n={n % 3}]", "pruned" if n == 1 else "done")
    self.job("longer[n=1]")

  def test_the_same(self):
    """Each cell, and each question about a cell, as asked for one by one."""
    y, cfg = self.y, self.y.config()
    jobs = AllJobs(y, y.cells_of(cfg))
    cells = {k: y.cell(*k) for k in y.cells_of(cfg)}
    self.assertEqual({(r["code"], m, r["variant"]): c for r in y.matrix()["rows"] for m, c in r["cells"].items()}, cells)
    self.assertEqual({n: cells["demo", T, n]["state"] for n in self.names},
                     {"none": "never built", "built": "stale", "failed": "failed", "targets": "never built", "cleaned": "cleaned", "configured": "configured",
                      "installed": "stale", "under": "running", "pruned": "never built", "renamed": "stale", "tested": "stale", "long": "never built"})
    self.assertEqual([cells["demo", T, n]["instances"] for n in ("long", "none")], [2, 0])
    self.assertEqual(cells["demo", T, "tested"]["tests"], {"failed": 1, "run": mock.ANY, "kind": "test"})
    of = lambda b: b and b["id"]  # noqa: E731
    for k in [*cells, ("demo", T, "long[n=0]"), ("demo", T, "no")]:
      for kind, states in itertools.product((None, "build", "clean", "install", ("compile", "test")), (None, ("done",), ("queued", "running"), ("pruned",))):
        self.assertEqual(of(y.last(*k, states, kind, jobs)), of(y.last(*k, states, kind)), (k, kind, states))
      for too in (False, True):
        self.assertEqual(of(y.built(*k, too, jobs)), of(y.built(*k, too)), k)
      self.assertEqual([of(y.installed(*k, jobs)), of(y.output(*k, jobs)), y.configured_as(*k, jobs)], [of(y.installed(*k)), of(y.output(*k)), y.configured_as(*k)], k)

  def test_few_queries(self):
    asked = []
    self.y.matrix()
    self.y.x("DELETE FROM builds WHERE state IN ('running', 'queued')")
    rows_now = self.y.rows_now
    self.enterContext(mock.patch.object(self.y, "rows_now", lambda sql, args=(): asked.append(sql) or rows_now(sql, args)))
    self.y.matrix()
    self.assertLessEqual(len(asked), 10, asked)
    asked.clear()
    self.y.ended()
    self.assertLessEqual(len(asked), 3, asked)


class StampTest(Case):
  """What a clone's stamp says: each change, and nothing else; looking changes nothing there."""
  def test_stamp(self):
    d, other = self.sb.code, self.sb.tmp / "other"
    git("clone", "-q", str(d), str(other), cwd=self.sb.tmp)
    untracked = False

    def edit(name, text):
      (d / name).parent.mkdir(exist_ok=True)
      return lambda: (d / name).write_text(text)
    was = clone_stamp(d)
    files = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in d.rglob("*") if p.is_file()}
    self.assertEqual(clone_stamp(d), was)
    self.assertEqual({p: (p.stat().st_mtime_ns, p.read_bytes()) for p in d.rglob("*") if p.is_file()}, files)
    for what, change, seen in [
        ("a file edited", edit("main.cpp", "int main() {}"), True), ("again", edit("main.cpp", "int main() { }"), True), ("staged", lambda: git("add", "-u", cwd=d), True),
        ("a commit", lambda: git("commit", "-q", "-m", "a", cwd=d), True), ("a branch", lambda: git("branch", "b", cwd=d), True),
        ("another checked out, the same commit", lambda: git("checkout", "-q", "b", cwd=d), True), ("the commit itself", lambda: git("checkout", "-q", "--detach", cwd=d), True),
        ("a new file", edit("new.txt", "x"), True), ("in it", edit("new.txt", "xy"), True), ("a new directory", edit("sub/x.txt", "x"), True),
        ("deep in it", edit("sub/x.txt", "xy"), False), ("shipyard's own ref", lambda: git("update-ref", "refs/shipyard/snapshots/x", "HEAD", cwd=d), False),
        ("a remote", lambda: git("remote", "add", "origin", str(other), cwd=d), True), ("a fetch", lambda: git("fetch", "-q", "origin", cwd=d), True),
        ("a commit fetched, no branch moved", lambda: git("fetch", "-q", "origin", "HEAD", cwd=d), True),
        ("a submodule", lambda: git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(other), "mod", cwd=d), True), ("in the commit", lambda: git("commit", "-q", "-m", "mod", cwd=d), True),
        ("its commit", lambda: git("commit", "-q", "--allow-empty", "-m", "m", cwd=d / "mod"), True), ("another", lambda: git("commit", "-q", "--allow-empty", "-m", "n", cwd=d / "mod"), True)]:
      with self.subTest(what):
        change()
        now = clone_stamp(d, untracked)
        self.assertEqual(now != was, seen)
        was = now
    was = clone_stamp(d, True)  # (one is built with its untracked files: each of them)
    edit("sub/x.txt", "xyz")()
    self.assertNotEqual(clone_stamp(d, True), was)
    no = self.sb.tmp / "no"
    self.assertEqual(clone_stamp(no), clone_stamp(no))
    no.mkdir()
    was = clone_stamp(no)
    git("init", "-q", cwd=no)  # (no commit yet)
    self.assertNotEqual(clone_stamp(no), was)
    self.assertEqual(clone_stamp(no), clone_stamp(no))


class LooksTest(Case):
  """The thread that looks, as serve has it."""
  def setUp(self):
    y, sb = self.y, self.sb
    self.name = "looks"
    git("checkout", "-q", "-f", "main", cwd=sb.code)
    sb.add_study(self.name)
    self.slow = sb.tmp / "slow"  # (a second code, whose clone may hang)
    if not self.slow.exists():
      git("clone", "-q", str(sb.code), str(self.slow), cwd=sb.tmp)
      sb.write("codes/slow.toml", f'[codes.slow]\npath = "{self.slow}"\nmachines = ["local"]\nbuild_system = "cmake"\n')
      sb.write("codes/demo.toml", (sb.cfg_dir / "codes/demo.toml").read_text() + '[codes.demo.variants.work]\ncurrent = true\n[codes.demo.variants.main]\nbranch = "main"\n')
    for d in (y._kept, y._looks, y._clones, y.snapshots, y.locals):
      d.clear()
    self.git, self.let = [], threading.Event()
    self.let.set()
    run, t = subprocess.run, self

    def ran(cmd, *a, **kw):  # (who runs which git where)
      if cmd[0] == "git":
        me = threading.current_thread().name
        t.git.append((me, cmd[1]))
        if me == f"looks:{t.slow}":
          t.let.wait(60)
      return run(cmd, *a, **kw)
    self.enterContext(mock.patch.object(subprocess, "run", ran))
    self.addCleanup(self.let.set)
    if y._looker is None:
      y.start_looks()
    self.addCleanup(y._asks.clear)  # (none made once the database is closed)
    self.matrix = Handler.matrix_of(mock.Mock(hub=y), {})

  def ask(self, key=None, make=None, **kw):
    a, working = self.y.answer(key or self.matrix[0], make or self.matrix[1], **kw)
    return a and json.loads(a.data), working

  def local(self, variant="default", code="demo", **kw):
    return next(r for r in self.ask(**kw)[0]["rows"] if (r["code"], r["variant"]) == (code, variant))["cells"][T]["local"]

  def again(self):
    """The clones are looked at again, as after a while."""
    self.git.clear()
    for c in self.y._clones.values():
      c.checked -= 1000
    self.y.looks_current()

  def test_nothing_changed(self):
    self.ask()
    self.again()  # (once all its looks are known: whether one is of its untracked files)
    self.again()
    self.assertEqual(sorted({g for _, g in self.git}), ["for-each-ref", "rev-parse", "status"])
    self.assertEqual(len(self.git), 6)  # (3 a clone)
    self.git.clear()
    v = self.y.version
    self.assertFalse(self.ask()[1])
    self.assertEqual((self.git, self.y.version), ([], v))

  def test_no_git_in_an_answer(self):
    self.ask()
    self.ask(f"plan:{self.name}", lambda: self.y.study_plan(self.name))
    self.assertEqual({n for n, _ in self.git}, {f"looks:{self.sb.code}", f"looks:{self.slow}"})

  def test_changes_seen(self):
    d, was = self.sb.code, self.local()
    for what, change, variant, says in [
        ("an edit", lambda: (d / "main.cpp").write_text(f"// {self.id()}\n"), "default", lambda x: x["dirty"]),
        ("a commit", lambda: git("commit", "-q", "-a", "-m", "more", cwd=d), "default", lambda x: x["subject"] == "more" and not x["dirty"]),
        ("a branch moved", lambda: (git("checkout", "-q", "-b", "side", cwd=d), git("commit", "-q", "--allow-empty", "-m", "side", cwd=d), git("branch", "-f", "main", cwd=d)), "main",
         lambda x: x["subject"] == "side"),
        ("a checkout", lambda: git("checkout", "-q", "--detach", "HEAD~1", cwd=d), "default", lambda x: x["sha"] == head(d)),
        ("a file not tracked, deep", lambda: ((d / "deep/er").mkdir(parents=True, exist_ok=True), (d / "deep/er/x").write_text("1")), "work", lambda x: x["dirty"]),
        ("in it", lambda: (d / "deep/er/x").write_text("22"), "work", lambda x: x["sha"] != was["sha"])]:
      with self.subTest(what):
        was = self.local(variant)
        change()
        self.assertEqual(self.local(variant, wait=2), was)  # (the last look there is)
        v = self.y.version
        self.again()
        self.assertTrue(self.y.wait_change(v, 20) > v, "the pages are not told")
        new = self.local(variant)
        self.assertTrue(says(new), new)

  def test_what_acts_looks_itself(self):
    """A build, a Submit, a pin: of the clone as it is this moment, whatever the page was shown; and the page has it then."""
    self.ask()
    for c in self.y._clones.values():  # (not looked at by itself here)
      c.next = self.y.kept_clock() + 1000
    (self.sb.code / "main.cpp").write_text(f"// {self.id()}\n")
    self.assertFalse(self.local(wait=2)["dirty"])
    s = self.y.snapshot("demo", fresh=True)
    self.assertTrue(s["dirty"])
    self.assertTrue(threading.current_thread().name in {n for n, _ in self.git})
    self.assertEqual(self.local(wait=2, now=True)["sha"], s["sha"])

  def test_one_that_hangs(self):
    """Its cells say so, the others are there; what is of it alone is not made, the last known stays; then it is there."""
    self.enterContext(mock.patch.multiple(type(self.y), SLOW=0.05, PATIENCE=0.3))
    plan = f"plan:{self.name}", lambda: {"sha": self.y.snapshot("slow")["sha"]}
    self.let.clear()
    self.assertEqual(self.local(wait=20)["branch"], "main")
    out, working = self.ask(wait=20)
    self.assertTrue(working)
    self.assertEqual(self.local(code="slow", wait=20), {"error": f"{self.slow}: being looked at…"})
    self.assertEqual(self.ask(*plan, wait=20), (None, True))
    with self.assertRaisesRegex(ValueError, "slow: being looked at"):
      self.ask(*plan)
    v = self.y.version
    self.let.set()
    self.assertGreater(self.y.wait_change(v, 20), v)
    end = time.monotonic() + 20
    while (got := self.ask(wait=2))[1] and time.monotonic() < end:
      time.sleep(0.02)
    self.assertEqual(self.local(code="slow")["branch"], "main")
    self.assertEqual(self.ask(*plan), ({"sha": head(self.slow)}, False))
    self.let.clear()  # (it hangs again: as last seen, no one waits)
    for c in self.y._clones.values():
      c.next = 0
    t = time.monotonic()
    self.assertEqual(self.ask(*plan, wait=2), ({"sha": head(self.slow)}, False))
    self.assertLess(time.monotonic() - t, 2)
    self.assertTrue(got[0]["rows"])

  def test_made_anew_only_while_asked_for(self):
    clock = [1000.0]
    self.enterContext(mock.patch.object(self.y, "kept_clock", lambda: clock[0]))
    c, k = self.y._clones.setdefault(str(self.sb.code), looks.Clone(str(self.sb.code))), ("refs", (str(self.sb.code),))
    self.enterContext(mock.patch.object(self.y, "looker", lambda: None))
    x = self.y._looks[k] = looks.Look()
    x.value, x.at, x.asked, c.asked, c.next, c.busy = [["main", "branch"]], 1000.0, 1000.0, 0, 1000.0, True
    self.y.look_through(c)
    self.assertEqual((c.since, c.checked, x.at), (1000.0, 1000.0, 1000.0))
    git("branch", "-f", "anew", cwd=self.sb.code)
    clock[0] += 30
    self.y.look_through(c)
    self.assertIn(["anew", "branch"], x.value)
    git("branch", "-f", "more", cwd=self.sb.code)
    clock[0] += 100
    self.y.look_through(c)
    self.assertNotIn(k, self.y._looks)  # (not asked for since: made when it is again)

  def test_a_failed_look(self):
    with mock.patch.object(looks, "clone_refs", side_effect=OSError("no disk")):
      a, _ = self.y.answer("plan:x", lambda: {"refs": self.y.clone_look("refs", (str(self.sb.code),))})
      self.assertEqual((type(a.error), str(a.error)), (ValueError, "no disk"))


class RemoteTest(Case):
  def test_a_commit_fetched_by_hand(self):
    """The remote's commit, not in the clone at first: then compared (it stayed 'moved' until the next start)."""
    y, d, up = self.y, self.sb.code, self.sb.tmp / "up"
    git("clone", "-q", str(d), str(up), cwd=self.sb.tmp)
    git("remote", "add", "origin", str(up), cwd=d)
    git("commit", "-q", "--allow-empty", "-m", "new", cwd=up)
    y.check_remotes(["demo"])
    self.assertEqual({k: y.remote_info("demo").get(k) for k in ("in_clone", "moved", "behind")}, {"in_clone": False, "moved": True, "behind": None})
    git("fetch", "-q", "origin", cwd=d)
    self.assertEqual({k: y.remote_info("demo").get(k) for k in ("in_clone", "moved", "behind")}, {"in_clone": True, "moved": None, "behind": 1})
    self.assertEqual(clones.build_behind(str(d), head(up), head(d)), {"in_clone": True, "behind": True})
