"""The build queue (shipyard.jobs: request, dependencies, schedule, max_builds, cancel, real local builds) and the
snapshots of the local clones (clones.py), with the names of the refs that keep them (names.ref_name)."""

import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.support import GIT_ENV, Sandbox, git

from shipyard.clones import (clone_refs, commits_between, forge_of, local_state, ls_remote, pinned_snapshot, remote_call,
                             remote_source, snapshot)
from shipyard.common import ACTIVE
from shipyard.hub import NotFound
from shipyard.names import dir_name, ref_name, variant_dir
from shipyard.params import instance_dir

T = "local%default"  # the sandbox's one target


def out(*args, cwd) -> str:
  """git ARGS in cwd, its output (stripped)."""
  r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env={**os.environ, **GIT_ENV})
  if r.returncode:
    raise AssertionError(f"git {' '.join(args)}: {r.stderr}")
  return r.stdout.strip()


def make_repo(path: Path, files=None, msg="first") -> str:
  """A git repository (branch main) with one commit of files; its sha."""
  path.mkdir(parents=True)
  for name, text in (files or {"a.txt": "one\n"}).items():
    (path / name).write_text(text)
  git("init", "-q", "-b", "main", cwd=path)
  git("add", "-A", cwd=path)
  git("commit", "-q", "-m", msg, cwd=path)
  return out("rev-parse", "HEAD", cwd=path)


def commit(path: Path, name, text, msg) -> str:
  (path / name).write_text(text)
  git("add", "-A", cwd=path)
  git("commit", "-q", "-m", msg, cwd=path)
  return out("rev-parse", "HEAD", cwd=path)


def code_toml(name, path, extra=""):
  return f'[codes.{name}]\npath = "{path}"\nmachines = ["local"]\n{extra}'


def state(y, bid):
  return y.one("SELECT * FROM builds WHERE id=?", (bid,))


def join_threads(y, timeout=30):
  for t in list(y.starting):
    t.join(timeout)


# --- ref names -------------------------------------------------------------------------------------------

class RefNameTest(unittest.TestCase):
  def test_plain_variant_and_environment(self):
    self.assertEqual(ref_name("local", "default"), "default")
    self.assertEqual(ref_name("local%gnu", "default"), "default%gnu")

  def test_slashes_and_colons_are_escaped(self):
    self.assertEqual(ref_name("daint%gnu/12", "feature/x"), "feature+x%gnu+12")
    self.assertEqual(ref_name("daint", "gnu:12"), "gnu=12")
    for v in ("feature/x", "gnu:12", "a/b:c", "plain"):
      with self.subTest(v=v):
        self.assertEqual(dir_name(variant_dir(v)), v)

  def test_study_instance_has_no_brackets(self):
    v = "default[+0123456789ab]#abcdef1234"
    name = ref_name("daint%gnu", v)
    self.assertEqual(name, f"params/default/{instance_dir(v)}%gnu")
    self.assertNotIn("[", name)
    # (the same instance always gives the same ref; another one another)
    self.assertEqual(ref_name("daint%gnu", v), name)
    self.assertNotEqual(ref_name("daint%gnu", "default[+0123456789ab]"), name)

  def test_names_are_valid_refs_that_do_not_nest(self):
    """git accepts every name, and variants a and a/b (or v and v[...]) can have their refs side by side."""
    names = [ref_name(t, v) for t, v in [("m", "a"), ("m", "a/b"), ("m%gnu:12", "x:y"), ("m%e", "a[+0123456789ab]"),
                                         ("m", "a[]#abcdef1"), ("m%e", "a")]]
    self.assertEqual(len(set(names)), len(names))
    with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"HOME": d}):  # (no git configuration of the user)
      sha = make_repo(Path(d) / "r")
      for n in names:
        with self.subTest(ref=n):
          git("update-ref", f"refs/shipyard/{n}", sha, cwd=Path(d) / "r")
      listed = out("for-each-ref", "--format=%(refname)", "refs/shipyard/", cwd=Path(d) / "r").split("\n")
    self.assertEqual(sorted(listed), sorted(f"refs/shipyard/{n}" for n in names))


# --- snapshots of a local clone ----------------------------------------------------------------------------

class SnapshotTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    cls.addClassCleanup(cls.sb.close)
    cls.enterClassContext(cls.sb.patched_env())  # (HOME: the sandbox's; no git configuration of the user)
    cls.n = 0

  def repo(self, files=None) -> tuple[Path, str]:
    SnapshotTest.n += 1
    p = self.sb.tmp / f"repo{self.n}"
    return p, make_repo(p, files)

  def test_clean_clone_is_head(self):
    p, head = self.repo()
    s = snapshot(str(p))
    self.assertEqual((s["sha"], s["base"], s["branch"], s["dirty"], s["checked_out"]), (head, head, "main", False, True))
    self.assertEqual(s["subject"], "first")

  def test_uncommitted_change_is_a_commit_on_top_of_head(self):
    p, head = self.repo()
    (p / "a.txt").write_text("changed\n")
    s = snapshot(str(p))
    self.assertTrue(s["dirty"])
    self.assertEqual((s["base"], s["branch"], s["subject"]), (head, "main", "first"))
    self.assertNotEqual(s["sha"], head)
    self.assertEqual(out("rev-parse", f"{s['sha']}^", cwd=p), head)
    self.assertEqual(out("show", f"{s['sha']}:a.txt", cwd=p), "changed")
    # kept by a ref (for diffs later), and the clone itself untouched: HEAD, the index, the working tree
    self.assertEqual(out("rev-parse", f"refs/shipyard/snapshots/{s['sha']}", cwd=p), s["sha"])
    self.assertEqual(out("rev-parse", "HEAD", cwd=p), head)
    self.assertEqual(out("diff", "--cached", "--name-only", cwd=p), "")
    self.assertEqual(out("status", "--porcelain", cwd=p), "M a.txt")

  def test_a_change_racily_clean_in_the_index_is_seen(self):
    """A change of the same size in the second the index was written (git status sees it: the index's mtime)."""
    SnapshotTest.n += 1
    p, s = self.sb.tmp / f"repo{self.n}", int(time.time()) - 10
    p.mkdir()
    (p / "a.txt").write_text("one\n")
    os.utime(p / "a.txt", (s, s))
    git("init", "-q", "-b", "main", cwd=p)
    git("add", "-A", cwd=p)
    git("commit", "-q", "-m", "first", cwd=p)
    os.utime(p / ".git" / "index", (s, s))  # (the index written in that second ...)
    (p / "a.txt").write_text("two\n")  # (... and a.txt changed in it too)
    os.utime(p / "a.txt", (s + 0.5, s + 0.5))
    snap = snapshot(str(p))  # (before git status: that writes the index again)
    self.assertEqual(out("status", "--porcelain", cwd=p), "M a.txt")
    self.assertTrue(snap["dirty"])
    self.assertEqual(out("show", f"{snap['sha']}:a.txt", cwd=p), "two")

  def test_same_changes_give_the_same_commit(self):
    p, _ = self.repo()
    (p / "a.txt").write_text("second!\n")
    first = snapshot(str(p))["sha"]
    self.assertEqual(snapshot(str(p))["sha"], first)
    # (its dates are HEAD's, not now: the same changes later give it again)
    self.assertEqual(out("log", "-1", "--format=%aI %cI", first, cwd=p), out("log", "-1", "--format=%cI %cI", "HEAD", cwd=p))
    (p / "a.txt").write_text("three\n")
    self.assertNotEqual(snapshot(str(p))["sha"], first)
    (p / "a.txt").write_text("one\n")  # (back as committed: clean again)
    self.assertFalse(snapshot(str(p))["dirty"])

  def test_untracked_files_only_when_asked(self):
    p, head = self.repo({"a.txt": "one\n", ".gitignore": "*.o\n"})
    (p / "new.txt").write_text("new\n")
    (p / "obj.o").write_text("binary\n")
    s = snapshot(str(p))
    self.assertEqual((s["sha"], s["dirty"]), (head, False))
    s = snapshot(str(p), untracked=True)
    self.assertTrue(s["dirty"] and s["current"])
    files = out("ls-tree", "--name-only", s["sha"], cwd=p).split("\n")
    self.assertIn("new.txt", files)
    self.assertNotIn("obj.o", files)  # (.gitignore leaves it out)
    self.assertEqual(out("status", "--porcelain", "--untracked-files=all", cwd=p).split("\n"), ["?? new.txt"])

  def test_staged_new_file_and_deleted_file(self):
    p, head = self.repo({"a.txt": "one\n", "b.txt": "b\n"})
    (p / "c.txt").write_text("c\n")
    git("add", "c.txt", cwd=p)
    (p / "b.txt").unlink()
    s = snapshot(str(p))
    self.assertTrue(s["dirty"])
    self.assertEqual(sorted(out("ls-tree", "--name-only", s["sha"], cwd=p).split("\n")), ["a.txt", "c.txt"])
    self.assertEqual(out("diff", "--cached", "--name-only", cwd=p), "c.txt")  # (the clone's index as it was)

  def test_branch_tag_and_commit_ignore_the_working_tree(self):
    p, first = self.repo()
    git("tag", "v1", cwd=p)
    git("checkout", "-q", "-b", "feature", cwd=p)
    feat = commit(p, "f.txt", "f\n", "feature work")
    git("checkout", "-q", "main", cwd=p)
    second = commit(p, "a.txt", "main two\n", "main two")
    (p / "a.txt").write_text("dirty\n")
    s = snapshot(str(p), branch="feature")
    self.assertEqual((s["sha"], s["base"], s["branch"], s["dirty"], s["checked_out"], s["subject"]),
                     (feat, feat, "feature", False, False, "feature work"))
    s = snapshot(str(p), branch="v1")
    self.assertEqual((s["sha"], s["branch"]), (first, "v1"))
    s = snapshot(str(p), branch=first[:8])  # (an abbreviated hash: named by its first 10)
    self.assertEqual((s["sha"], s["branch"]), (first, first[:10]))
    self.assertEqual(snapshot(str(p))["base"], second)

  def test_branch_only_on_origin(self):
    origin, _ = self.repo()
    git("checkout", "-q", "-b", "remote-only", cwd=origin)
    ro = commit(origin, "r.txt", "r\n", "remote only")
    git("checkout", "-q", "main", cwd=origin)
    clone = self.sb.tmp / f"clone{self.n}"
    git("clone", "-q", str(origin), str(clone), cwd=self.sb.tmp)
    s = snapshot(str(clone), branch="remote-only")
    self.assertEqual((s["sha"], s["branch"], s["dirty"]), (ro, "origin/remote-only", False))

  def test_errors(self):
    p, _ = self.repo()
    with self.assertRaisesRegex(RuntimeError, "no branch nope.*origin/nope"):
      snapshot(str(p), branch="nope")
    with self.assertRaisesRegex(RuntimeError, "no commit deadbeef"):
      snapshot(str(p), branch="deadbeef")
    (self.sb.tmp / "plain").mkdir(exist_ok=True)
    with self.assertRaisesRegex(RuntimeError, "not a git clone"):
      snapshot(str(self.sb.tmp / "plain"))

  def test_pinned_commit_and_pinned_snapshot_of_changes(self):
    p, first = self.repo()
    second = commit(p, "a.txt", "two\n", "second")
    s = pinned_snapshot(str(p), first[:12])
    self.assertEqual((s["sha"], s["base"], s["dirty"], s["pinned"], s["checked_out"], s["subject"]),
                     (first, first, False, True, False, "first"))
    (p / "a.txt").write_text("three\n")
    dirty = snapshot(str(p))
    git("checkout", "-q", "--", "a.txt", cwd=p)  # (the changes gone from the working tree: the commit stays)
    s = pinned_snapshot(str(p), dirty["sha"])
    self.assertEqual((s["sha"], s["base"], s["dirty"], s["subject"]), (dirty["sha"], second, True, "second"))
    with self.assertRaisesRegex(RuntimeError, "no commit 1234567"):
      pinned_snapshot(str(p), "1234567")

  def test_clone_refs(self):
    origin, _ = self.repo()
    git("checkout", "-q", "-b", "only-origin", cwd=origin)
    commit(origin, "o.txt", "o\n", "o")
    git("checkout", "-q", "main", cwd=origin)
    clone = self.sb.tmp / f"clone{self.n}"
    git("clone", "-q", str(origin), str(clone), cwd=self.sb.tmp)
    env = {**GIT_ENV, "GIT_COMMITTER_DATE": "2030-01-01T00:00:00"}
    subprocess.run(["git", "checkout", "-q", "-b", "newest"], cwd=clone, check=True, env={**os.environ, **env})
    (clone / "n.txt").write_text("n\n")
    subprocess.run(["git", "add", "-A"], cwd=clone, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "n"], cwd=clone, check=True, env={**os.environ, **env})
    git("tag", "t1", cwd=clone)
    kinds = clone_refs(str(clone), kinds=True)
    self.assertEqual(kinds, [["newest", "branch"], ["main", "branch"], ["only-origin", "origin"], ["t1", "tag"]])
    self.assertEqual(clone_refs(str(clone)), ["newest", "main", "only-origin", "t1"])
    self.assertEqual(clone_refs(str(clone), limit=2), ["newest", "main"])
    self.assertEqual(clone_refs(str(self.sb.tmp / "no-such-clone")), [])


class RemoteTest(unittest.TestCase):
  """What a variant builds from compared with its remote: a bare repository on disk as origin."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    cls.addClassCleanup(cls.sb.close)
    cls.enterClassContext(cls.sb.patched_env())
    work = cls.sb.tmp / "work"
    cls.first = make_repo(work)
    git("tag", "-a", "rel", "-m", "release", cwd=work)  # (annotated: ls-remote peels it)
    cls.bare = cls.sb.tmp / "origin.git"
    git("clone", "-q", "--bare", str(work), str(cls.bare), cwd=cls.sb.tmp)
    cls.clone = cls.sb.tmp / "clone"
    git("clone", "-q", str(cls.bare), str(cls.clone), cwd=cls.sb.tmp)

  def test_branch_source_and_local_state(self):
    src = remote_source(self.clone, None, False)
    self.assertEqual({k: src[k] for k in ("kind", "branch", "local", "remote", "ref", "tracking")},
                     {"kind": "branch", "branch": "main", "local": "main", "remote": "origin", "ref": "main",
                      "tracking": "refs/remotes/origin/main"})
    st = local_state(self.clone, src)
    self.assertEqual((st["tip"], st["tracking_sha"], st["ahead"], st["changed"], st["untracked"]),
                     (self.first, self.first, 0, [], []))
    mine = commit(self.clone, "b.txt", "b\n", "not pushed")
    self.addCleanup(git, "reset", "-q", "--hard", self.first, cwd=self.clone)
    (self.clone / "a.txt").write_text("changed\n")
    (self.clone / "new.txt").write_text("new\n")
    self.addCleanup(lambda: (self.clone / "new.txt").unlink(missing_ok=True))
    st = local_state(self.clone, src)
    self.assertEqual((st["tip"], st["ahead"], st["changed"], st["untracked"]), (mine, 1, ["a.txt"], ["new.txt"]))
    self.assertEqual([c["subject"] for c in commits_between(self.clone, self.first, mine)], ["not pushed"])
    self.assertEqual([c["subject"] for c in commits_between(self.clone, None, mine)], ["not pushed", "first"])

  def test_other_sources(self):
    self.assertEqual(remote_source(self.clone, "rel", False)["kind"], "tag")
    self.assertEqual(remote_source(self.clone, "abcdef12", False), {"kind": "pinned", "branch": "abcdef12"})
    self.assertEqual(remote_source(self.clone, "no-such-branch", False)["kind"], "none")
    plain = self.sb.tmp / "noremote"
    if not plain.exists():
      make_repo(plain)
    self.assertEqual(remote_source(plain, None, False)["kind"], "none")
    detached = self.sb.tmp / "detached"
    if not detached.exists():
      git("clone", "-q", str(self.bare), str(detached), cwd=self.sb.tmp)
      git("checkout", "-q", "--detach", "HEAD", cwd=detached)
    self.assertEqual(remote_source(detached, None, False)["kind"], "detached")

  def test_ls_remote(self):
    src = remote_source(self.clone, None, False)
    self.assertEqual(ls_remote(self.clone, src, {}), {"sha": self.first})
    self.assertEqual(ls_remote(self.clone, dict(src, ref="no-such"), {}), {"sha": None})
    tag = remote_source(self.clone, "rel", False)
    self.assertEqual(ls_remote(self.clone, tag, {})["sha"], self.first)  # (the commit, not the tag object)
    self.assertNotEqual(out("rev-parse", "refs/tags/rel", cwd=self.clone), self.first)

  def test_unreachable_remote_is_an_error_not_a_login(self):
    gone = self.sb.tmp / "gone"
    if not gone.exists():
      git("clone", "-q", str(self.bare), str(gone), cwd=self.sb.tmp)
      git("remote", "set-url", "origin", str(self.sb.tmp / "no-such.git"), cwd=gone)
    r = ls_remote(gone, remote_source(gone, None, False), {})
    self.assertIn("no-such.git", r["error"])
    self.assertNotIn("need", r)
    self.assertNotIn("sha", r)
    _, info = remote_call(gone, "origin", ["ls-remote", "origin"], {})
    self.assertIn("error", info)

  def test_branch_only_here_and_branch_only_on_origin(self):
    clone = self.sb.tmp / "branches"
    if not clone.exists():
      git("clone", "-q", str(self.bare), str(clone), cwd=self.sb.tmp)
      git("checkout", "-q", "-b", "mine", cwd=clone)
      commit(clone, "m.txt", "m\n", "mine only")
      git("checkout", "-q", "main", cwd=clone)
      git("update-ref", "refs/remotes/origin/theirs", self.first, cwd=clone)  # (as if fetched)
    mine = remote_source(clone, "mine", False)
    self.assertEqual((mine["kind"], mine["local"], mine["ref"]), ("branch", "mine", "mine"))
    st = local_state(clone, mine)
    self.assertEqual((st["tracking_sha"], st["ahead"], st.get("no_remote_branch")), (None, 1, True))
    self.assertEqual(st["tip"], out("rev-parse", "mine", cwd=clone))
    theirs = remote_source(clone, "theirs", False)
    self.assertEqual((theirs["kind"], theirs["local"], theirs["tracking"]), ("branch", None, "refs/remotes/origin/theirs"))
    st = local_state(clone, theirs)
    self.assertEqual((st["tip"], st["tracking_sha"]), (self.first, self.first))
    self.assertNotIn("ahead", st)
    tag = local_state(clone, remote_source(clone, "rel", False))
    self.assertEqual(tag["tip"], self.first)  # (the commit the annotated tag points to)

  def test_forge_of(self):
    self.assertEqual(forge_of("github.com", {}), "gh")
    self.assertEqual(forge_of("gitlab.com", {}), "glab")
    self.assertEqual(forge_of("gitlab.example.org", {}), "glab")
    self.assertEqual(forge_of("git.example.org", {"git.example.org": "glab"}), "glab")
    self.assertIsNone(forge_of("git.example.org", {}))


# --- the build queue -------------------------------------------------------------------------------------

class QueueTest(unittest.TestCase):
  """Requests and the scheduler's decisions; the builds are not started (start is recorded instead)."""

  def setUp(self):
    self.sb = sb = Sandbox(study=False)
    self.addCleanup(sb.close)
    env = sb.patched_env()
    env.__enter__()
    self.addCleanup(env.__exit__, None, None, None)
    lib = sb.tmp / "lib"
    make_repo(lib)
    sb.write("codes/lib.toml", code_toml("lib", lib, 'build = "true"\n'))
    sb.write("codes/app.toml", code_toml("app", lib, 'build = "true"\nneeds = ["lib"]\n'))
    sb.write("codes/top.toml", code_toml("top", lib, 'build = "true"\nneeds = ["app"]\n'))
    sb.write("codes/cyca.toml", code_toml("cyca", lib, 'build = "true"\nneeds = ["cycb"]\n'))
    sb.write("codes/cycb.toml", code_toml("cycb", lib, 'build = "true"\nneeds = ["cyca"]\n'))
    self.y = sb.yard()
    self.addCleanup(self.y.db.close)
    self.started = []
    self.y.start = self.started.append  # (the scheduler's decision only)
    self.addCleanup(join_threads, self.y)

  def schedule(self):
    self.y.schedule()
    join_threads(self.y)

  def rows(self, code=None):
    return self.y.q("SELECT * FROM builds" + (" WHERE code=?" if code else "") + " ORDER BY id", (code,) if code else ())

  def set_machine(self, extra="", envs=("default",)):
    text = f'[machines.local]\nroot = "{self.sb.root}"\n{extra}\n' + "".join(f"[machines.local.envs.{e}]\n" for e in envs)
    p = self.sb.write("machines/local.toml", text)
    t = time.time() + 5
    os.utime(p, (t, t))  # (the configuration is read again: its time changed)

  def test_request_queues_the_needs_first(self):
    [top] = self.y.request([("top", T, "default")])
    rows = {r["code"]: r for r in self.rows()}
    self.assertEqual(set(rows), {"lib", "app", "top"})
    self.assertEqual(top, rows["top"]["id"])
    self.assertTrue(all(r["state"] == "queued" for r in rows.values()))
    self.assertEqual(json.loads(rows["lib"]["after"]), [])
    self.assertEqual(json.loads(rows["app"]["after"]), [rows["lib"]["id"]])
    self.assertEqual(json.loads(rows["top"]["after"]), [rows["app"]["id"]])

  def test_request_again_joins_the_queued_build(self):
    [a] = self.y.request([("lib", T, "default")])
    [b] = self.y.request([("lib", T, "default")], reconfigure=True, clean=2, tests=True)
    self.assertEqual(a, b)
    self.assertEqual(len(self.rows()), 1)
    r = state(self.y, a)
    self.assertEqual((r["reconfigure"], r["clean"], r["run_tests"]), (1, 2, 1))
    self.y.request([("lib", T, "default")])  # (asked for less: what was asked for stays)
    r = state(self.y, a)
    self.assertEqual((r["reconfigure"], r["clean"], r["run_tests"]), (1, 2, 1))
    [app] = self.y.request([("app", T, "default")])  # (lib, queued, is joined as a need)
    self.assertEqual(json.loads(state(self.y, app)["after"]), [a])
    self.assertEqual(len(self.rows("lib")), 1)

  def test_flags_are_for_the_builds_asked_for_only(self):
    [top] = self.y.request([("top", T, "default")], reconfigure=True, clean=True, tests=True)
    for r in self.rows():
      with self.subTest(code=r["code"]):
        want = (1, 1, 1) if r["id"] == top else (0, 0, 0)
        self.assertEqual((r["reconfigure"], r["clean"], r["run_tests"]), want)

  def test_without_deps_a_need_never_built_is_refused(self):
    with self.assertRaisesRegex(ValueError, "needs lib:default, which was never built"):
      self.y.request([("app", T, "default")], deps=False)
    self.assertEqual(self.rows(), [])
    [lib] = self.y.request([("lib", T, "default")], deps=False)  # (it needs nothing)
    self.assertEqual(json.loads(state(self.y, lib)["after"]), [])
    [app] = self.y.request([("app", T, "default")], deps=False)  # (lib queued: accepted, lib not queued again)
    self.assertEqual(state(self.y, app)["state"], "queued")
    self.assertEqual([r["id"] for r in self.rows("lib")], [lib])
    self.assertEqual(json.loads(state(self.y, app)["after"]), [lib])  # (app after it)
    self.set_machine(extra="max_builds = 4")
    self.schedule()
    self.assertEqual(self.started, [lib])  # (not app beside it: it would fail, lib not built)
    [top] = self.y.request([("top", T, "default")], deps=False)  # (app queued, lib starting: after app only)
    self.assertEqual(json.loads(state(self.y, top)["after"]), [app])
    self.y.x("UPDATE builds SET state='done' WHERE id=?", (lib,))
    self.schedule()
    self.assertEqual(self.started, [lib, app])

  def test_without_deps_a_need_built_is_waited_for_while_under_way(self):
    [lib] = self.y.request([("lib", T, "default")])
    self.y.x("UPDATE builds SET state='done' WHERE id=?", (lib,))
    self.y.output = lambda *a: {"lib": "built"}  # (as if it was built there)
    [app] = self.y.request([("app", T, "default")], deps=False)  # (nothing under way: lib as it is)
    self.assertEqual(json.loads(state(self.y, app)["after"]), [])
    self.y.cancel(app)
    [again] = self.y.request([("lib", T, "default")])
    [app] = self.y.request([("app", T, "default")], deps=False)  # (lib built again: after it)
    self.assertEqual(json.loads(state(self.y, app)["after"]), [again])

  def test_circular_needs_are_refused(self):
    with self.assertRaisesRegex(ValueError, "circular needs"):
      self.y.request([("cyca", T, "default")])
    self.assertEqual(self.rows(), [])

  def test_cells_that_do_not_exist_are_refused(self):
    for spec, msg in [(("nope", T, "default"), "No code 'nope'"), (("lib", "elsewhere", "default"), "No machine"),
                      (("lib", T, "fast"), "no variant 'fast'"), (("lib", "local", "default"), "builds in its environments")]:
      with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, msg):
        self.y.request([spec])
    self.assertEqual(self.rows(), [])

  def test_expand(self):
    self.assertEqual(self.y.expand("lib@local"), [("lib", T, "default")])
    self.assertEqual(self.y.expand("lib"), [("lib", T, "default")])
    self.assertEqual({c for c, _, _ in self.y.expand("@local")}, {"demo", "lib", "app", "top", "cyca", "cycb"})
    with self.assertRaisesRegex(ValueError, "No code 'nope'"):
      self.y.expand("nope@local")
    with self.assertRaisesRegex(ValueError, "No machine 'mars'"):
      self.y.expand("lib@mars")

  def test_cancel_queued(self):
    [lib] = self.y.request([("lib", T, "default")])
    self.y.cancel(lib)
    r = state(self.y, lib)
    self.assertEqual((r["state"], r["error"]), ("cancelled", "cancelled"))
    self.assertIsNotNone(r["finished"])
    with self.assertRaisesRegex(ValueError, "is cancelled"):
      self.y.cancel(lib)
    self.schedule()
    self.assertEqual(self.started, [])

  def test_cancel_starting(self):
    """A build cancelled while it is being started stays cancelled; the next job of its cell may start."""
    self.set_machine(extra="max_builds = 4")
    [a] = self.y.request([("lib", T, "default")])
    self.schedule()
    self.assertEqual(state(self.y, a)["state"], "starting")
    [b] = self.y.request([("lib", T, "default")])
    self.schedule()
    self.assertEqual(self.started, [a])  # (b waits for a: the same cell)
    self.y.cancel(a)
    self.assertEqual(state(self.y, a)["state"], "cancelled")
    self.schedule()
    self.assertEqual(self.started, [a, b])
    self.assertEqual(state(self.y, a)["state"], "cancelled")

  def test_diagnostics_of_before_get_their_line(self):
    """Warnings and errors kept before they had their line in the log: added when asked for, all else as it was."""
    warn, err = "a.c:1:1: warning: w", "b.c:2:2: error: e"
    bid = self.y.x("INSERT INTO builds (code, machine, variant, state, kind, finished) VALUES ('lib', ?, 'default', 'failed', 'build', 1)", (T,))[0]
    f = self.y.logs / f"{bid}.log"
    f.write_text(f"prep\n[shipyard] build\nx\n{warn}\n{err}\n")
    items = self.y.diagnostics(bid)["items"]
    self.assertEqual([x["at"] for x in items], [2, 3])
    old = [{k: v for k, v in x.items() if k != "at"} for x in items]
    old[0]["new"] = True  # (compared then with the job before it: kept)
    self.y.x("UPDATE builds SET diagnostics=?, warnings_new=1 WHERE id=?", (json.dumps(old), bid))
    d = self.y.diagnostics(bid)
    self.assertEqual(d["items"], [dict(x, at=n) for x, n in zip(old, [2, 3])])
    self.assertEqual((d["warnings"], d["errors"], d["warnings_new"], d["parts"]), (1, 1, 1, {"build": [1, 1]}))
    f.unlink()
    self.assertEqual(self.y.diagnostics(bid), d)  # (kept)
    self.y.x("UPDATE builds SET diagnostics=? WHERE id=?", (json.dumps(old), bid))
    self.assertEqual(self.y.diagnostics(bid)["items"], old)  # (without its log: as they are)

  def test_log_as_text(self):
    """The whole log as text: of a finished job its file, of one that runs its machine's, cut at LOG_TXT_MAX (said so)."""
    add = lambda state, **kw: self.y.x(f"INSERT INTO builds (code, machine, variant, state, kind, jobdir, error) VALUES ('lib', ?, 'default', ?, 'build', ?, ?)",
                                       (T, state, kw.get("jobdir"), kw.get("error")))[0]
    text = b"prep\n[shipyard] build\n\x1b[31mred\x1b[0m \xc3\xa9 \xff\n[shipyard] test\nok\n"
    a = add("done")
    (self.y.logs / f"{a}.log").write_bytes(text)
    self.assertEqual(self.y.log_bytes(a).decode(), "prep\n[shipyard] build\nred \u00e9 \ufffd\n[shipyard] test\nok\n")
    self.assertEqual(self.y.log_bytes(a, "test"), b"[shipyard] test\nok\n")
    self.assertEqual((self.y.log_bytes(a, "install"), self.y.log_bytes(a, "nosuch")), (b"", b""))
    self.assertEqual(self.y.log_bytes(add("failed", error="no connection")), b"[shipyard] no connection\n")  # (it has no log)
    self.assertEqual(self.y.log_bytes(add("queued")), b"")
    job = self.y.logs / "job dir"  # (on its machine: this one)
    job.mkdir()
    r = add("running", jobdir=str(job))
    self.assertEqual(self.y.log_bytes(r), b"")  # (none yet)
    (job / "log").write_bytes(text)
    self.assertEqual(self.y.log_bytes(r), self.y.log_bytes(a))
    cut = f"[shipyard] cut at 0 MiB: shipyard log {r}\n".encode()
    with mock.patch("shipyard.jobs.polling.LOG_TXT_MAX", len(text)):
      self.assertEqual(self.y.log_bytes(r), self.y.log_bytes(a))  # (just as long: whole)
    with mock.patch("shipyard.jobs.polling.LOG_TXT_MAX", 25):
      self.assertEqual(self.y.log_bytes(r), b"prep\n[shipyard] build\n" + cut)
      self.assertEqual(self.y.log_bytes(r, "prep"), b"prep\n")
      self.assertEqual(self.y.log_bytes(r, "build"), b"[shipyard] build\n" + cut)
      self.assertEqual(self.y.log_bytes(r, "test"), cut)
    with self.assertRaisesRegex(NotFound, "^No build 9999$"):
      self.y.log_bytes(9999)

  def test_stage_jobs_and_the_cells_queue(self):
    """One stage: after the jobs under way for the codes it needs, refused while an update of the cell does it,
    a clean after an update of the cell runs after it."""
    self.set_machine(extra="max_builds = 4")
    with self.assertRaisesRegex(ValueError, "needs lib:default, which is not built"):
      self.y.request_stage([("app", T, "default")], "compile")
    [lib] = self.y.request([("lib", T, "default")])
    [comp] = self.y.request_stage([("app", T, "default")], "compile")
    self.assertEqual((state(self.y, comp)["kind"], json.loads(state(self.y, comp)["after"])), ("compile", [lib]))
    with self.assertRaisesRegex(ValueError, f"update {lib} is queued"):
      self.y.request_stage([("lib", T, "default")], "compile")
    [clean] = self.y.request_stage([("lib", T, "default")], "clean")
    self.schedule()
    self.assertEqual(self.started, [lib])  # (the compile of app waits for lib; the clean for the update before it)
    self.assertEqual((state(self.y, comp)["state"], state(self.y, clean)["state"]), ("queued", "queued"))
    self.y.x("UPDATE builds SET state='done' WHERE id=?", (lib,))
    self.schedule()
    self.assertEqual(sorted(self.started), sorted([lib, comp, clean]))

  def test_a_failed_need_skips_what_comes_after_it(self):
    self.y.set_setting("disconnected:local", "1")  # (nothing starts: only the skipping)
    [top] = self.y.request([("top", T, "default")])
    lib, app = self.rows("lib")[0]["id"], self.rows("app")[0]["id"]
    self.y.cancel(lib)
    self.schedule()
    a, t = state(self.y, app), state(self.y, top)
    self.assertEqual((a["state"], t["state"]), ("skipped", "skipped"))
    self.assertIn(f"build {lib} ", a["error"])
    self.assertIn(f"build {app} ", t["error"])
    self.assertEqual(self.started, [])

  def test_after_waits_for_its_needs(self):
    [app] = self.y.request([("app", T, "default")])
    lib = self.rows("lib")[0]["id"]
    self.schedule()
    self.assertEqual(self.started, [lib])
    self.assertEqual((state(self.y, lib)["state"], state(self.y, app)["state"]), ("starting", "queued"))
    self.y.x("UPDATE builds SET state='done' WHERE id=?", (lib,))  # (as if it was built)
    self.schedule()
    self.assertEqual(self.started, [lib, app])

  def test_max_builds_of_a_machine(self):
    self.y.request([("lib", T, "default"), ("demo", T, "default")])
    self.schedule()
    self.assertEqual(len(self.started), 1)  # (max_builds: 1 by default)
    self.schedule()
    self.assertEqual(len(self.started), 1)  # (the one starting counts)
    self.assertEqual(sorted(r["state"] for r in self.rows()), ["queued", "starting"])
    self.set_machine(extra="max_builds = 2")
    self.schedule()
    self.assertEqual(len(self.started), 2)

  def test_max_builds_counts_all_environments_of_the_machine(self):
    self.set_machine(envs=("default", "other"))
    [a] = self.y.request([("lib", "local%other", "default")])
    self.schedule()
    self.assertEqual(self.started, [a])
    [b] = self.y.request([("lib", T, "default")])
    self.schedule()
    self.assertEqual(self.started, [a])
    self.assertEqual(state(self.y, b)["state"], "queued")

  def test_jobs_of_a_cell_run_one_after_another(self):
    self.set_machine(extra="max_builds = 4")
    [a] = self.y.request([("lib", T, "default")])
    self.schedule()
    [b] = self.y.request([("lib", T, "default")])  # (the first is starting: a new one, queued)
    self.assertNotEqual(a, b)
    [c] = self.y.request([("demo", T, "default")])
    self.schedule()
    self.assertEqual(self.started, [a, c])
    self.assertEqual(state(self.y, b)["state"], "queued")
    self.y.x("UPDATE builds SET state='done' WHERE id=?", (a,))
    self.schedule()
    self.assertEqual(self.started, [a, c, b])

  def test_a_need_under_way_is_waited_for_not_queued_again(self):
    [lib] = self.y.request([("lib", T, "default")])
    self.schedule()
    self.assertEqual(state(self.y, lib)["state"], "starting")
    [app] = self.y.request([("app", T, "default")])
    self.assertEqual(json.loads(state(self.y, app)["after"]), [lib])
    self.assertEqual(len(self.rows("lib")), 1)

  def test_disconnected_machine_starts_nothing(self):
    self.y.request([("lib", T, "default")])
    self.y.set_setting("disconnected:local", "1")
    self.schedule()
    self.assertEqual(self.started, [])
    self.y.set_setting("disconnected:local", "0")
    self.schedule()
    self.assertEqual(len(self.started), 1)

  def test_build_on_a_target_gone_from_the_configuration_fails(self):
    [lib] = self.y.request([("lib", T, "default")])
    self.set_machine(envs=("other",))
    self.schedule()
    r = state(self.y, lib)
    self.assertEqual(r["state"], "failed")
    self.assertIn("local%default", r["error"])
    self.assertEqual(self.started, [])

  def test_pushes_that_make_the_repository_at_once(self):
    """Builds of a code starting at once all make its bare repository on the machine: none fails, one is made."""
    m, lib = self.y.machine("local"), self.sb.tmp / "lib"
    sha = out("rev-parse", "HEAD", cwd=lib)
    for i in range(8):
      repo, errors = self.sb.root / f"race{i}" / "repos" / "lib.git", []
      go = threading.Barrier(4)

      def push(v):
        go.wait()
        try:
          self.y.push(m, str(lib), str(repo), sha, T, v)
        except Exception as e:
          errors.append(str(e))
      ts = [threading.Thread(target=push, args=(f"v{j}",)) for j in range(4)]
      for t in ts:
        t.start()
      for t in ts:
        t.join(60)
      self.assertEqual(errors, [])
      self.assertEqual(os.listdir(repo.parent), ["lib.git"])  # (nothing left beside it, or in it)
      self.assertEqual([n for n in os.listdir(repo) if n.startswith("lib.git.")], [])
      refs = out("for-each-ref", "--format=%(objectname)", "refs/shipyard/", cwd=repo).split("\n")
      self.assertEqual(refs, [sha] * 4)

  def test_request_stage(self):
    with self.assertRaisesRegex(ValueError, "No stage"):
      self.y.request_stage([("lib", T, "default")], "deploy")
    with self.assertRaisesRegex(ValueError, "Only a clean removes the install prefix"):
      self.y.request_stage([("lib", T, "default")], "compile", install=True)
    with self.assertRaisesRegex(ValueError, "Only Build builds some targets"):
      self.y.request_stage([("lib", T, "default")], "clean", target="x")
    with self.assertRaisesRegex(ValueError, "Target"):
      self.y.request_stage([("lib", T, "default")], "compile", target="a;rm")
    with self.assertRaisesRegex(ValueError, "no configure step"):
      self.y.request_stage([("lib", T, "default")], "configure")
    with self.assertRaisesRegex(ValueError, "no install step"):
      self.y.request_stage([("lib", T, "default")], "install")
    [c] = self.y.request_stage([("lib", T, "default")], "clean")
    self.assertEqual((state(self.y, c)["kind"], state(self.y, c)["clean"], json.loads(state(self.y, c)["after"])),
                     ("clean", 1, []))
    # asked again while it is queued: never a second clean, the queued one joined; with the install prefix: raised to 2
    self.assertEqual(self.y.request_stage([("lib", T, "default")], "clean"), [c])
    self.assertEqual(state(self.y, c)["clean"], 1)
    self.assertEqual(self.y.request_stage([("lib", T, "default")], "clean", install=True), [c])
    self.assertEqual(state(self.y, c)["clean"], 2)
    self.assertEqual(self.y.request_stage([("lib", T, "default")], "clean"), [c])  # (asked for less: 2 stays)
    self.assertEqual(state(self.y, c)["clean"], 2)
    self.assertEqual([r["id"] for r in self.rows() if r["kind"] == "clean"], [c])
    # not the last of the cell's queue (an update after it), or under way: refused
    [u] = self.y.request([("lib", T, "default")])
    with self.assertRaisesRegex(ValueError, f"clean {c} is queued already"):
      self.y.request_stage([("lib", T, "default")], "clean", install=True)
    self.assertEqual(state(self.y, c)["clean"], 2)
    self.y.cancel(u)
    self.y.x("UPDATE builds SET state='running' WHERE id=?", (c,))
    with self.assertRaisesRegex(ValueError, f"clean {c} is running already"):
      self.y.request_stage([("lib", T, "default")], "clean")
    self.assertEqual([r["id"] for r in self.rows() if r["kind"] == "clean"], [c])

  def test_a_stage_joined_waits_for_its_needs_under_way_now(self):
    self.y.output = lambda *a: {"id": 1}  # (lib and app as if built there)
    [b] = self.y.request_stage([("app", T, "default")], "compile")
    self.assertEqual(json.loads(state(self.y, b)["after"]), [])
    [lib] = self.y.request([("lib", T, "default")])
    self.assertEqual(self.y.request_stage([("app", T, "default")], "compile"), [b])  # (joined: after lib's update now)
    self.assertEqual(json.loads(state(self.y, b)["after"]), [lib])
    self.assertEqual([r["id"] for r in self.rows("app")], [b])

  def test_request_tests_needs_a_test_step_and_a_build(self):
    with self.assertRaisesRegex(ValueError, "has no test step"):
      self.y.request_tests([("lib", T, "default")])
    self.sb.write("codes/lib.toml", code_toml("lib", self.sb.tmp / "lib", 'build = "true"\ntest = "true"\ntest_target = "echo {test_target}"\n'))
    os.utime(self.sb.cfg_dir / "codes/lib.toml", (time.time() + 5,) * 2)
    with self.assertRaisesRegex(ValueError, "never built"):
      self.y.request_tests([("lib", T, "default")])
    [lib] = self.y.request([("lib", T, "default")])
    [t] = self.y.request_tests([("lib", T, "default")])  # (after the build queued)
    self.assertEqual((state(self.y, t)["kind"], json.loads(state(self.y, t)["after"])), ("test", [lib]))
    self.assertEqual(self.y.request_tests([("lib", T, "default")]), [t])  # (never two: the queued one joined)
    self.assertEqual([r["id"] for r in self.rows() if r["kind"] == "test"], [t])
    with self.assertRaisesRegex(ValueError, f"test run {t} is queued already"):  # (another test: refused)
      self.y.request_tests([("lib", T, "default")], target="one")
    self.y.request_stage([("lib", T, "default")], "clean")
    with self.assertRaisesRegex(ValueError, f"test run {t} is queued already"):  # (not the last queued: refused)
      self.y.request_tests([("lib", T, "default")])
    self.y.x("UPDATE builds SET state='cancelled' WHERE kind='clean'")
    self.y.x("UPDATE builds SET state='running' WHERE id=?", (t,))
    with self.assertRaisesRegex(ValueError, f"test run {t} is running already"):  # (under way: refused)
      self.y.request_tests([("lib", T, "default")])
    self.assertEqual([r["id"] for r in self.rows() if r["kind"] == "test"], [t])


class BuildTest(unittest.TestCase):
  """Real builds on the local machine (custom codes: build = a command), followed as the server does."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox(study=False)
    cls.addClassCleanup(sb.close)
    cls.enterClassContext(sb.patched_env())
    sb.write("machines/local.toml", f'[machines.local]\nroot = "{sb.root}"\nmax_builds = 8\n[machines.local.envs.default]\n')
    cls.lib = sb.tmp / "lib"
    cls.lib_v1 = make_repo(cls.lib)
    git("tag", "v1", cwd=cls.lib)
    cls.lib_head = commit(cls.lib, "a.txt", "two\n", "lib two")
    cls.dirt = sb.tmp / "dirt"
    cls.dirt_head = make_repo(cls.dirt)
    sb.write("codes/lib.toml", code_toml("lib", cls.lib, 'build = "echo lib built"\n[codes.lib.variants.old]\nbranch = "v1"\n'))
    sb.write("codes/app.toml", code_toml("app", cls.lib, 'build = "echo app built"\nneeds = ["lib"]\n'))
    sb.write("codes/dirt.toml", code_toml("dirt", cls.dirt, 'build = "cat a.txt"\n'))
    sb.write("codes/bad.toml", code_toml("bad", cls.lib, 'build = "echo failing; exit 3"\n'))
    sb.write("codes/needsbad.toml", code_toml("needsbad", cls.lib, 'build = "true"\nneeds = ["bad"]\n'))
    sb.write("codes/slow.toml", code_toml("slow", cls.lib, 'build = "sleep 60"\n'))
    (cls.dirt / "a.txt").write_text("uncommitted\n")
    # (lib's two variants start at once: both pushes make its repository on the machine)
    cls.threads = set(threading.enumerate())
    cls.y = y = sb.yard()
    cls.addClassCleanup(cls.stop)
    # (all at once: max_builds = 8), slow (sleep 60) cancelled once it runs
    cls.ids = dict(zip(["slow", "lib", "old", "dirt", "needsbad"], y.request(
      [("slow", T, "default"), ("lib", T, "default"), ("lib", T, "old"), ("dirt", T, "default"),
       ("needsbad", T, "default")])))
    cls.ids["bad"] = y.one("SELECT id FROM builds WHERE code='bad'")["id"]
    slow = cls.ids["slow"]
    cls.drive([slow], until=lambda s: s[0] not in ("queued", "starting"))
    cls.slow_before = dict(state(y, slow))
    cls.slow_t0 = time.time()
    if cls.slow_before["state"] == "running":
      y.cancel(slow)
    cls.slow_cancelling = state(y, slow)["error"]
    cls.drive([i for k, i in cls.ids.items() if k != "slow"])
    # then app (lib is up to date now), while slow ends
    [cls.ids["app"]] = y.request([("app", T, "default")])
    cls.app_after = json.loads(state(y, cls.ids["app"])["after"])
    cls.lib_rows = y.q("SELECT id FROM builds WHERE code='lib' AND variant='default'")
    cls.drive([slow], until=lambda s: s[0] not in ACTIVE)
    cls.slow_took = time.time() - cls.slow_t0
    cls.drive([cls.ids["app"]])

  @classmethod
  def stop(cls):
    """Cancels what still runs (a test that failed half-way) and waits for it to end: no job left behind."""
    running = [r["id"] for r in cls.y.q("SELECT id FROM builds WHERE state IN ('queued', 'starting', 'running')")]
    for i in running:
      try:
        cls.y.cancel(i)
      except Exception:
        pass
    try:
      if running:
        cls.drive(running, timeout=40)
    finally:
      join_threads(cls.y)
      for t in set(threading.enumerate()) - cls.threads:  # (what finish starts: listing the targets)
        t.join(10)
      cls.y.db.close()

  @classmethod
  def drive(cls, ids, timeout=120, until=lambda states: all(s not in ACTIVE for s in states)):
    """Schedule and poll (as the server's threads do) until the builds are as until wants."""
    def step():
      cls.y.schedule()
      cls.y.poll()
      states = [state(cls.y, i)["state"] for i in ids]
      return until(states)
    cls.sb.wait_for(step, timeout, every=0.3, msg=f"builds {ids}")

  def bare_ref(self, code, name) -> str:
    return out("rev-parse", f"refs/shipyard/{name}", cwd=self.sb.root / "repos" / f"{code}.git")

  def test_build_records_what_it_built_and_keeps_it_on_the_machine(self):
    r = state(self.y, self.ids["lib"])
    self.assertEqual(r["state"], "done", r["error"])
    self.assertEqual((r["exit_code"], r["sha"], r["base"], r["branch"], r["dirty"], r["subject"]),
                     (0, self.lib_head, self.lib_head, "main", 0, "lib two"))
    self.assertEqual(self.bare_ref("lib", ref_name(T, "default")), self.lib_head)
    self.assertIn("lib built", (self.y.logs / f"{r['id']}.log").read_text())
    c = self.y.cell("lib", T, "default")
    self.assertEqual((c["ok"]["id"], c["reasons"]), (r["id"], []))

  def test_variant_on_a_tag(self):
    r = state(self.y, self.ids["old"])
    self.assertEqual(r["state"], "done", r["error"])
    self.assertEqual((r["sha"], r["branch"], r["dirty"]), (self.lib_v1, "v1", 0))
    self.assertEqual(self.bare_ref("lib", ref_name(T, "old")), self.lib_v1)
    self.assertEqual(self.bare_ref("lib", ref_name(T, "default")), self.lib_head)  # (side by side)
    src = self.sb.root / "envs" / "default" / "src" / "lib"
    self.assertEqual((src / "old" / "a.txt").read_text(), "one\n")
    self.assertEqual((src / "default" / "a.txt").read_text(), "two\n")

  def test_uncommitted_changes_are_built(self):
    r = state(self.y, self.ids["dirt"])
    self.assertEqual(r["state"], "done", r["error"])
    self.assertEqual((r["base"], r["dirty"], r["branch"]), (self.dirt_head, 1, "main"))
    self.assertNotEqual(r["sha"], self.dirt_head)
    self.assertEqual(out("rev-parse", f"refs/shipyard/snapshots/{r['sha']}", cwd=self.dirt), r["sha"])
    self.assertEqual(self.bare_ref("dirt", ref_name(T, "default")), r["sha"])
    self.assertTrue((self.sb.root / "repos" / "dirt.git" / "HEAD").is_file())  # (the push made the bare repository)
    self.assertIn("uncommitted", (self.y.logs / f"{r['id']}.log").read_text())  # (cat a.txt: the change, checked out)
    # the same changes: up to date; other changes: the code changed
    self.y.snapshot("dirt", fresh=True)
    self.assertEqual(self.y.cell("dirt", T, "default")["state"], "up to date")
    (self.dirt / "a.txt").write_text("changed again\n")
    self.y.snapshot("dirt", fresh=True)
    c = self.y.cell("dirt", T, "default")
    self.assertEqual(c["state"], "stale")
    self.assertIn("code changed", c["reasons"])

  def test_failed_build_skips_what_needs_it(self):
    bad, nb = state(self.y, self.ids["bad"]), state(self.y, self.ids["needsbad"])
    self.assertEqual((bad["state"], bad["exit_code"], bad["error"]), ("failed", 3, "exit code 3"))
    self.assertEqual(nb["state"], "skipped")
    self.assertIn(f"build {bad['id']} ", nb["error"])
    self.assertIsNone(nb["started"])
    self.assertEqual(self.y.cell("needsbad", T, "default")["state"], "skipped")

  def test_a_need_up_to_date_is_not_built_again(self):
    lib = self.ids["lib"]
    self.assertEqual(self.app_after, [])  # (as requested: nothing to wait for)
    self.assertEqual(self.lib_rows, [{"id": lib}])
    r = state(self.y, self.ids["app"])
    self.assertEqual(r["state"], "done", r["error"])
    self.assertEqual(json.loads(r["deps"]), {"lib": lib})  # (built against that build of lib)

  def test_asked_for_explicitly_it_is_built_again(self):
    [again] = self.y.request([("lib", T, "default")])
    self.addCleanup(self.y.x, "DELETE FROM builds WHERE id=?", (again,))  # (the cell as it was, for the other tests)
    self.assertNotEqual(again, self.ids["lib"])
    self.assertEqual(state(self.y, again)["state"], "queued")
    self.y.cancel(again)  # (not run: only that it was queued)
    self.assertEqual(state(self.y, again)["state"], "cancelled")
    self.assertEqual(self.y.cell("lib", T, "default")["ok"]["id"], self.ids["lib"])  # (what is built stays)
    with self.assertRaisesRegex(ValueError, "is done"):
      self.y.cancel(self.ids["lib"])

  def test_cancel_running_build(self):
    """(cancelled in setUpClass, beside the build of app: running, then cancelling, then cancelled)"""
    self.assertEqual(self.slow_before["state"], "running", self.slow_before["error"])
    self.assertEqual(self.slow_cancelling, "cancelling")
    r = state(self.y, self.ids["slow"])
    self.assertEqual((r["state"], r["error"]), ("cancelled", "cancelled"))
    self.assertNotIn(r["exit_code"], (0, None))
    self.assertLess(self.slow_took, 40)  # (not the 60 s of its sleep)
    with self.assertRaisesRegex(ValueError, "is cancelled"):
      self.y.cancel(r["id"])


if __name__ == "__main__":
  unittest.main()
