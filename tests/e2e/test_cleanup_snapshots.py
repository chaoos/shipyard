"""Snapshots of builds (what an attempt's job runs) and the clean-up of a machine, through the server: a Run makes
<root>/snapshots/b<id> once and later ones use it; one missing a program the build has is made again; a program the
build does not have fails the attempt (its studies of runs converted at the start: data points). Clean up lists what is left (snapshots cut short or replaced, ones no study used for
days), removes what is chosen; the CLI's prune and the page Clean up do the same."""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import unittest
from contextlib import closing
from pathlib import Path

from tests.e2e.base import PageTest, ServerTest, expect

TARGET = "local%default"
FINAL = ("collected", "files missing", "outdated", "failed", "not run")  # (a repeat's, its attempt ended)

STUDY = f"""\
  name = "snap"
  code = "demo"
  targets = ["{TARGET}"]
  script = "job.sh"

  [axes]
  n = [1, 2, 3, 4]

  [[extract]]
  name = "time"
  regex = 'time: ([0-9.]+)'
  """

# a job script running a program the build does not install
GHOST_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
{env}
{launcher} {prefix}/bin/ghost --n {n}
"""


def make_dir(path, files=("prefix/bin/demo",)):
  """A directory with some files in it (as a snapshot being made has)."""
  path.mkdir(parents=True)
  for f in files:
    p = path / f
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x" * 100)
  return path


class CleanupMixin:
  """The clean-up of machine local through the API (self.sb: a server running)."""

  def cleanup(self):
    return self.sb.get("/api/machine/local/cleanup")

  def look(self, days=30):
    """Clean up… with days: what it found (the state once it is no longer looking)."""
    st = self.sb.post("/api/machine/local/orphans", {"days": days})
    self.assertIn(st["state"], ("looking", "found"), st)
    self.addCleanup(self.close_cleanup)
    st = self.sb.wait_for(lambda: (s := self.cleanup())["state"] != "looking" and s, 60, every=0.1, msg="looking")
    self.assertEqual(st["state"], "found", st)
    return st

  def wait_idle(self):
    return self.sb.wait_for(lambda: (s := self.cleanup())["state"] not in ("looking", "removing") and s, 60, every=0.1,
                            msg="the clean-up busy")

  def close_cleanup(self):
    self.wait_idle()
    self.sb.post("/api/machine/local/cleanup/close")

  def snapshot_items(self, st):
    return {i["dir"]: i for i in st.get("items") or [] if i["kind"] == "snapshot"}


class SnapshotTest(CleanupMixin, ServerTest):
  """One Run of n=1 in the class's setup (the build of demo, its snapshot); later Runs of other data points."""
  name = "snap"

  @classmethod
  def prepare(cls, sb):
    sb.add_study(cls.name, STUDY)
    sb.add_study("ghost", STUDY.replace('"snap"', '"ghost"'), GHOST_JOB)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      self = cls("test_snapshot_made")
      cls.first = self.try_point(1)
      cls.bid = max(int(p.name[1:]) for p in (cls.sb.root / "snapshots").glob("b*") if p.name[1:].isdigit())
      cls.snap = cls.sb.root / "snapshots" / f"b{cls.bid}"
    except BaseException:
      cls.tearDownClass()
      raise

  # helpers
  def point(self, n, study=None):
    """The data point of n on TARGET."""
    pts = self.sb.get(f"/api/study/{study or self.name}/points")["points"]
    return next(p for p in pts if p["target"] == TARGET and str(p["values"].get("n")) == str(n))

  def submit_try(self, n, study=None):
    """Run… of the next repeat of n's data point."""
    return self.sb.post(f"/api/study/{study or self.name}/collect", {"sel": {"points": [self.point(n, study)["slug"]]}, "next": True})

  def wait_state(self, n, study=None, timeout=120):
    """Until the repeat of n has ended (the machine asked now and then), its files back; its attempt."""
    k = [0]

    def look():
      k[0] += 1
      if k[0] % 10 == 0:
        self.sb.post(f"/api/study/{study or self.name}/poll")
      x = self.point(n, study)["slots"][0]
      aid = x.get("newest") or x.get("attempt")
      if x["state"] not in FINAL or not aid:
        return None
      a = self.sb.get(f"/api/attempt/{aid}")
      return a if not a["copying"] else None
    return self.sb.wait_for(look, timeout, every=0.1, msg=f"{study or self.name} n={n}: ended")

  def wait_queued(self, n):
    self.sb.wait_for(lambda: self.point(n)["slots"][0]["state"] == "queued", 120, every=0.1, msg=f"n={n}: queued")

  def cancel(self, n):
    """Cancel of n's repeat (queued): skipped, its job gone; until it says so."""
    self.sb.post(f"/api/study/{self.name}/attempts", {"act": "cancel", "sel": {"points": [self.point(n)["slug"]]}})
    self.sb.wait_for(lambda: self.point(n)["slots"][0]["state"] not in ("queued", "running"), 120, every=0.2, msg=f"n={n}: cancelled")

  def try_point(self, n, study=None):
    self.submit_try(n, study)
    return self.wait_state(n, study)

  def texts(self, a):
    """What the attempt's job ran: the study's jobs' files and the attempt's own, on the machine (here: local)."""
    dirs = [Path(a["dir"]), self.sb.root / "studies" / self.name / "jobs"]
    return "\n".join(p.read_text(errors="replace") for d in dirs if d.is_dir() for p in d.rglob("*") if p.is_file())

  def manifest(self):
    return json.loads((self.snap / "manifest.json").read_text())

  def leftovers(self):
    return sorted(p.name for p in self.snap.parent.glob(f"b{self.bid}.*"))

  # the snapshot of a build
  def test_snapshot_made(self):
    """The first Run snapshots its build: a manifest of what it is of, a copy of the build's install, its env.sh."""
    self.assertEqual(self.first["state"], "completed", (self.first, self.sb.server_log()[-3000:]))
    self.assertTrue(self.snap.is_dir())
    m = self.manifest()
    b = self.sb.get(f"/api/build/{self.bid}")
    self.assertEqual((m["build"], m["code"], m["machine"], m["variant"]), (self.bid, "demo", TARGET, "default"))
    self.assertEqual(m["sha"], b["sha"])
    self.assertFalse(m["dirty"])
    self.assertEqual(m["deps"], {})
    prog, orig = self.snap / "prefix" / "bin" / "demo", os.path.join(m["prefix_of"], "bin", "demo")
    self.assertTrue(os.path.isfile(orig), "prefix_of: the build's own install")
    self.assertFalse(m["prefix_of"].startswith(str(self.snap)))
    self.assertTrue(prog.is_file() and os.access(prog, os.X_OK), "the program, executable, in the snapshot")
    with open(orig, "rb") as f:
      self.assertEqual(prog.read_bytes(), f.read(), "a copy of the build's program")
    env = (self.snap / "env.sh").read_text()
    self.assertTrue(env.startswith(f"# shipyard: snapshot of build {self.bid} (demo@{TARGET}:default)"), env)
    self.assertIn(m["prefix_of"], b["env_sh"], "(the build's own env.sh names its install)")
    self.assertNotIn(m["prefix_of"], env, "the build's paths in it are the snapshot's")
    self.assertIn(f"SHIPYARD_PREFIX={self.snap}/prefix", env)
    self.assertEqual(self.leftovers(), [], "nothing left of making it")

  def test_job_runs_the_snapshot(self):
    """The attempt runs the snapshot's program, not the build's (which a later build may change)."""
    texts = self.texts(self.first)
    self.assertIn(f"{self.snap}/prefix/bin/demo", texts)
    self.assertIn(f"{self.snap}/env.sh", texts)
    self.assertNotIn(self.manifest()["prefix_of"] + "/bin/demo", texts)

  def test_second_try_reuses_snapshot(self):
    """A Run of another data point of the same build uses the snapshot there: not made again (its manifest as it was)."""
    before = (self.snap / "manifest.json").read_bytes()
    x = self.try_point(2)
    self.assertEqual(x["state"], "completed", (x, self.sb.server_log()[-3000:]))
    self.assertEqual((self.snap / "manifest.json").read_bytes(), before)
    self.assertEqual(self.leftovers(), [])

  def test_incomplete_snapshot_made_again(self):
    """A snapshot without a program the build has (one cut short) is made again before the attempt goes in; it completes
    with it, and nothing of the old one is left."""
    prog = self.snap / "prefix" / "bin" / "demo"
    created = self.manifest()["created"]
    prog.unlink()
    x = self.try_point(3)
    self.assertEqual(x["state"], "completed", (x, self.sb.server_log()[-3000:]))
    self.assertTrue(prog.is_file() and os.access(prog, os.X_OK), "the program is in the snapshot again")
    self.assertGreater(self.manifest()["created"], created, "made anew")
    self.assertEqual(self.leftovers(), [], "the old one (moved aside) removed")
    self.assertIn(f"snapshot {self.snap} incomplete", self.sb.server_log())

  def test_program_build_lacks_fails_run(self):
    """A step script naming a program the build does not have: the attempt fails without being submitted, and the
    snapshot, complete, is not made again for it."""
    created = self.manifest()["created"]
    x = self.try_point(1, study="ghost")
    self.assertEqual(x["state"], "failed", x)
    self.assertIn(f"{{prefix}}/bin/ghost: not in build {self.bid}", x["error"] or "", x)  # (why, not an exit code)
    self.assertIn("its bin/ has: demo", x["error"], x)
    self.assertIsNone(x["job"] and x["job"]["job"], "nothing submitted")
    self.assertEqual(self.manifest()["created"], created)

  # the clean-up
  def test_partial_snapshots_listed(self):
    """Directories of snapshots cut short (b<id>.tmp.*) or replaced (b<id>.old.*) are listed as incomplete
    snapshots of their build, with their size; anything else there (not of shipyard's making) is not."""
    root = self.snap.parent
    tmp = make_dir(root / f"b{self.bid}.tmp.Ab12Cd")
    old = make_dir(root / f"b{self.bid}.old.Qw34Er", ("s/prefix/bin/demo", "s/manifest.json"))
    other = make_dir(root / f"b{self.bid}.junk")
    for d in (tmp, old, other):
      self.addCleanup(shutil.rmtree, d, True)
    st = self.look()
    items = self.snapshot_items(st)
    for d in (tmp, old):
      i = items.get(f"snapshots/{d.name}")
      self.assertIsNotNone(i, (d.name, st))
      self.assertIs(i["partial"], True)
      self.assertEqual(i["build"], self.bid)
      self.assertEqual(i["paths"], [f"snapshots/{d.name}"])
      self.assertIsNone(i["code"])
      self.assertGreater(i["files"], 2)
      self.assertGreater(i["kb"], 0)
      self.assertEqual((i["last"]["id"], i["last"]["state"]), (self.bid, "done"))
    self.assertNotIn(f"snapshots/{other.name}", items)
    self.assertNotIn(f"snapshots/{self.snap.name}", items, "the snapshot itself: used today")
    self.assertTrue(st["looked"] >= st["started"])

  def test_remove_chosen(self):
    """Remove selected: only what was chosen goes (in the background, until removed); the rest stays listed."""
    root = self.snap.parent
    a = make_dir(root / f"b{self.bid}.tmp.Zz11Yy")
    b = make_dir(root / f"b{self.bid}.old.Xx22Ww")
    for d in (a, b):
      self.addCleanup(shutil.rmtree, d, True)
    self.look()
    st = self.sb.post("/api/machine/local/prune", {"items": [{"code": None, "dir": f"snapshots/{a.name}", "env": None}]})
    self.assertIn(st["state"], ("removing", "removed"), st)
    st = self.wait_idle()
    self.assertEqual(st["state"], "removed", st)
    self.assertEqual([i["dir"] for i in st["removed"]], [f"snapshots/{a.name}"])
    self.assertFalse(a.exists())
    self.assertTrue(b.exists(), "not chosen: still there")
    self.assertTrue(self.snap.is_dir())
    self.assertIn(f"snapshots/{b.name}", self.snapshot_items(st))
    self.assertNotIn(f"snapshots/{a.name}", self.snapshot_items(st))

  def test_remove_nothing_chosen_refused(self):
    """Remove with nothing (or nothing found) chosen is refused; what was found stays."""
    d = make_dir(self.snap.parent / f"b{self.bid}.tmp.Nn33Mm")
    self.addCleanup(shutil.rmtree, d, True)
    self.look()
    for items in ([], [{"code": None, "dir": "snapshots/b999999.tmp.nothere", "env": None}]):
      with self.subTest(items=items):
        status, body = self.sb.post("/api/machine/local/prune", {"items": items}, ok=False)
        self.assertEqual(status, 400, body)
        self.assertIn("Nothing chosen", body["error"])
    st = self.cleanup()
    self.assertEqual(st["state"], "found")
    self.assertIn(f"snapshots/{d.name}", self.snapshot_items(st))
    self.assertTrue(d.exists())

  def test_close_forgets(self):
    """Close forgets what was found (the state none again); cancel with nothing being removed changes nothing."""
    self.look()
    self.assertEqual(self.sb.post("/api/machine/local/cleanup/cancel")["state"], "found")
    self.assertEqual(self.sb.post("/api/machine/local/cleanup/close"), {"state": "none"})
    self.assertEqual(self.cleanup(), {"state": "none"})

  def test_unknown_machine(self):
    """Clean up of a machine that is not configured: refused."""
    status, body = self.sb.post("/api/machine/nosuch/orphans", {}, ok=False)
    self.assertEqual(status, 400, body)
    self.assertIn("nosuch", body["error"])

  def test_snapshot_by_days_and_use(self):
    """The snapshot itself is listed only once no attempt has used it for days, and never while an attempt of its build is
    under way (queued here): not even when it was chosen before the attempt went in."""
    self.assertNotIn(f"snapshots/{self.snap.name}", self.snapshot_items(self.look(days=30)))
    self.close_cleanup()
    pend = self.sb.slurm / "pend"
    pend.touch()
    self.addCleanup(pend.unlink, True)
    self.submit_try(4)
    self.wait_queued(4)
    self.assertNotIn(f"snapshots/{self.snap.name}", self.snapshot_items(self.look(days=0)), "an attempt of it queued")
    self.close_cleanup()
    self.cancel(4)
    time.sleep(0.05)  # (its time strictly before the look's cut-off)
    i = self.snapshot_items(self.look(days=0)).get(f"snapshots/{self.snap.name}")
    self.assertIsNotNone(i, "none under way, none used since the cut-off")
    self.assertNotIn("partial", i)
    self.assertEqual(i["build"], self.bid)
    self.assertEqual(i["last"]["id"], self.bid)
    self.assertTrue(self.snap.is_dir(), "only listed")
    # chosen then, in use again by the time it is removed: not removed (what is removed is looked at again)
    self.submit_try(4)
    self.wait_queued(4)
    st = self.sb.post("/api/machine/local/prune",
                      {"items": [{"code": None, "dir": f"snapshots/{self.snap.name}", "env": None}], "days": 0})
    self.assertIn(st["state"], ("removing", "removed"), st)
    st = self.wait_idle()
    self.assertEqual((st["state"], st["removed"]), ("removed", []), st)
    self.assertTrue((self.snap / "manifest.json").is_file() and (self.snap / "prefix" / "bin" / "demo").is_file(),
                    "a queued attempt's snapshot stays")
    self.cancel(4)

  def test_unused_snapshot_listed_and_removed(self):
    """A complete snapshot no run ever used (of a build shipyard no longer knows) is listed at 30 days, not as
    incomplete; removing it removes it whole, and nothing else."""
    d = make_dir(self.snap.parent / "b4242", ("prefix/bin/demo", "manifest.json", "env.sh"))
    self.addCleanup(shutil.rmtree, d, True)
    i = self.snapshot_items(self.look()).get("snapshots/b4242")
    self.assertIsNotNone(i)
    self.assertNotIn("partial", i)
    self.assertEqual((i["build"], i["paths"], i["last"]), (4242, ["snapshots/b4242"], None))
    self.assertGreater(i["kb"], 0)
    self.sb.post("/api/machine/local/prune", {"items": [{"code": None, "dir": "snapshots/b4242", "env": None}]})
    st = self.wait_idle()
    self.assertEqual(st["state"], "removed", st)
    self.assertEqual([x["dir"] for x in st["removed"]], ["snapshots/b4242"])
    self.assertNotIn("snapshots/b4242", self.snapshot_items(st))
    self.assertFalse(d.exists())
    self.assertTrue((self.snap / "manifest.json").is_file(), "the snapshot in use: untouched")

  def test_cli_prune(self):
    """shipyard prune local: lists an incomplete snapshot; without a terminal (and no -y) removes nothing; with -y,
    removes it (the snapshot in use stays)."""
    d = make_dir(self.snap.parent / f"b{self.bid}.tmp.Cc44Dd")
    self.addCleanup(shutil.rmtree, d, True)

    def prune(*extra):
      r = subprocess.run(self.sb.argv("prune", "local", *extra), env=self.sb.env(), capture_output=True, text=True,
                         timeout=120, cwd=self.sb.tmp, stdin=subprocess.DEVNULL)
      self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
      return r.stdout
    out = prune()
    self.assertIn(f"snapshot of build {self.bid}", out)
    self.assertIn(f"snapshots/{d.name}", out)
    self.assertIn("Nothing removed.", out)
    self.assertTrue(d.exists())
    out = prune("-y")
    self.assertIn("Removed 1.", out)
    self.assertFalse(d.exists())
    self.assertTrue((self.snap / "manifest.json").exists())
    self.assertIn("Nothing to clean up on local", prune())


class CleanupPageTest(CleanupMixin, PageTest):
  """Configuration, Clean up: one page for all machines, grouped by machine: looked at when opened (not one not connected),
  nothing ticked, Select all of a machine, ticks kept over a poll, Remove selected on two machines at once (asked first,
  by machine; one refused where a build is queued, the other goes on); a machine's Clean up… opens it for that machine."""
  study = False

  @classmethod
  def prepare(cls, sb):
    snaps = sb.root / "snapshots"
    make_dir(snaps / "b7.tmp.Ab12Cd")
    make_dir(snaps / "b7.old.Qw34Er", ("s/prefix/bin/demo",))
    make_dir(snaps / "b99", ("prefix/bin/demo", "manifest.json"))  # (complete, of a build no run used)
    sb.write("machines/lsecond.toml", f"""\
      [machines.lsecond]
      root = "{sb.tmp / 'lsecond-root'}"
      [machines.lsecond.envs.default]
      """)
    make_dir(sb.tmp / "lsecond-root" / "snapshots" / "b55", ("prefix/bin/demo", "manifest.json"))
    sb.write("machines/lfar.toml", """\
      [machines.lfar]
      host = "far.invalid"
      root = "/x"
      [machines.lfar.envs.default]
      """)

  def db(self, sql, args=()):
    with closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db, db:
      return db.execute(sql, args).lastrowid

  def close_all(self):
    for m in ("local", "lsecond"):
      self.sb.wait_for(lambda: self.sb.get(f"/api/machine/{m}/cleanup")["state"] not in ("looking", "removing"), 60, every=0.1)
      self.sb.post(f"/api/machine/{m}/cleanup/close")

  def group(self, pg, m):
    return pg.locator(f'#cfg-cleanup tbody[data-cgroup="{m}"]')

  def rows(self, pg, m):
    return self.group(pg, m).locator("tr:has([data-orphan])")

  def test_all_machines_on_one_page(self):
    snaps, second = self.sb.root / "snapshots", self.sb.tmp / "lsecond-root" / "snapshots"
    self.db("INSERT OR REPLACE INTO settings (key, value) VALUES ('disconnected:lfar', '1')")
    self.addCleanup(self.close_all)
    pg = self.open("#/config/machines/local", wait="#cfg-editor .editor h3")
    expect(pg.locator("#cfg-editor [data-cfg=orphans], #cfg-clean")).to_have_count(0)  # (nothing of it below the form)
    pg.locator("#cfg-list a.item[href='#/config/cleanup']").click()
    self.assertEqual(pg.evaluate("location.hash"), "#/config/cleanup")
    expect(self.rows(pg, "local")).to_have_count(3, timeout=30000)
    expect(self.rows(pg, "lsecond")).to_have_count(1, timeout=30000)
    expect(self.rows(pg, "lsecond")).to_contain_text("snapshots/b55")
    expect(self.rows(pg, "local").filter(has_text="incomplete")).to_have_count(2)
    far = self.group(pg, "lfar")
    expect(far).to_contain_text("disconnected: Connect")
    expect(far.locator("[data-orphan]")).to_have_count(0)
    self.assertEqual(self.sb.get("/api/machine/lfar/cleanup"), {"state": "none"}, "not looked at, not connected")
    # nothing ticked
    boxes = pg.locator("#cfg-cleanup [data-orphan]")
    expect(boxes).to_have_count(4)
    for n in range(4):
      expect(boxes.nth(n)).not_to_be_checked()
    remove = pg.locator("#cfg-cleanup [data-clean=remove]")
    expect(remove).to_be_disabled()
    # ticked: all of lsecond, one of local; kept over a poll (local looked at again: its own are not ticked then)
    self.group(pg, "lsecond").locator("[data-csel]").click()
    expect(self.rows(pg, "lsecond").locator("[data-orphan]")).to_be_checked()
    self.rows(pg, "local").filter(has_text="b99").locator("[data-orphan]").check()
    expect(remove).to_have_text(re.compile(r"^Remove selected \(2, .* on 2 machines\)…$"))
    self.group(pg, "local").locator("[data-clook]").click()
    expect(self.rows(pg, "local")).to_have_count(3, timeout=30000)
    expect(self.group(pg, "local").locator("[data-clook]")).to_be_enabled(timeout=30000)
    expect(self.rows(pg, "lsecond").locator("[data-orphan]")).to_be_checked()
    expect(self.rows(pg, "local").filter(has_text="b99").locator("[data-orphan]")).not_to_be_checked()
    # and over the page drawn anew (another view and back)
    pg.locator("#cfg-list a.item[href='#/config/machines/local']").click()
    expect(pg.locator("#cfg-editor .editor h3")).to_contain_text("local")
    pg.go_back()
    expect(self.rows(pg, "lsecond").locator("[data-orphan]")).to_be_checked()
    # removed on both: lsecond refuses (a build queued there), local goes on
    bid = self.db("INSERT INTO builds (code, machine, variant, state, after, queued) VALUES ('demo', 'lsecond%default', 'default', 'queued', '[999999]', ?)",
                  (time.time(),))
    self.addCleanup(self.db, "DELETE FROM builds WHERE id=?", (bid,))
    for name in ("b7.tmp.Ab12Cd", "b7.old.Qw34Er"):
      self.rows(pg, "local").filter(has_text=f"snapshots/{name}").locator("[data-orphan]").check()
    expect(remove).to_have_text(re.compile(r"^Remove selected \(3, .* on 2 machines\)…$"))
    remove.click()
    dlg = pg.locator("dialog#clean-dlg")
    expect(dlg.locator("h4")).to_contain_text("these 3")
    expect(dlg).to_contain_text("lsecond")
    expect(dlg.locator("ul.cask li")).to_have_count(3)
    expect(dlg).not_to_contain_text("build 99")
    dlg.locator("button[value=ok]").click()
    expect(self.group(pg, "local").locator(".banner.info")).to_contain_text("Removed incomplete snapshot of build 7", timeout=30000)
    expect(self.group(pg, "lsecond").locator(".clean-err")).to_contain_text("Builds are queued or running on lsecond")
    pg.errors[:] = [e for e in pg.errors if not re.search(r"status of 400\b", e)]  # (the refusal)
    self.assertFalse((snaps / "b7.tmp.Ab12Cd").exists() or (snaps / "b7.old.Qw34Er").exists())
    self.assertTrue((snaps / "b99").is_dir() and (second / "b55").is_dir(), "not ticked, or refused: still there")
    expect(self.rows(pg, "local")).to_have_count(1)
    expect(self.rows(pg, "lsecond").locator("[data-orphan]")).to_be_checked()  # (refused: still ticked)
    # a machine's Clean up…: the page for it only
    pg.locator("#cfg-list a.item[href='#/config/machines/lsecond']").click()
    pg.locator("#cfg-editor a.btn", has_text="Clean up…").click()
    self.assertEqual(pg.evaluate("location.hash"), "#/config/cleanup?machine=lsecond")
    expect(pg.locator("#cfg-cleanup tbody[data-cgroup]")).to_have_count(1)
    expect(self.rows(pg, "lsecond")).to_have_count(1)
    expect(pg.locator("#cfg-cleanup .ehead")).to_contain_text("only lsecond")
    self.assertNoPageErrors(pg)

  def test_cancel(self):
    """Removing: its bar and Cancel (asked first), then cancelling…"""
    st = {"state": "removing", "removing_since": time.time(), "chosen": [[None, "snapshots/b99", None]], "cancel": False,
          "items": [{"code": None, "dir": "snapshots/b99", "env": None, "variant": None, "whole": False, "kind": "snapshot", "build": 99,
                     "paths": ["snapshots/b99"], "kb": 1024, "files": 40, "last": None}],
          "progress": {"files": 40, "done": 10, "kb": 1024, "current": "snapshots/b99/prefix"}, "offline": None, "skipped": None}
    asked = []

    def all_(route):
      route.fulfill(json={"local": st, "lsecond": {"state": "found", "items": [], "offline": None, "skipped": None},
                          "lfar": {"state": "none", "offline": None, "skipped": None}})

    def cancel(route):
      asked.append(route.request.url)
      st["cancel"] = True
      route.fulfill(json=st)
    pg = self.open("#/config/cleanup", wait="#cfg-cleanup", setup=lambda p: (p.route("**/api/cleanup", all_), p.route("**/api/cleanup/look", all_),
                                                                              p.route("**/api/machine/local/cleanup/cancel", cancel)))
    g = self.group(pg, "local")
    expect(g).to_contain_text("10 of 40 files and directories (25%)")
    expect(g.locator("[data-orphan]")).to_be_disabled()
    pg.once("dialog", lambda d: d.accept())
    g.locator("[data-clean=cancel]").click()
    expect(g).to_contain_text("cancelling…")
    expect(g.locator("[data-clean=cancel]")).to_be_disabled()
    self.assertEqual(len(asked), 1)

  def test_core_dumps(self):
    """The core dumps of a study: a row of their own (how many, their size, the paths behind a click), removed as ticked:
    only the core files, an output beside them stays."""
    d = self.sb.root / "studies" / "s9" / "runs" / "local" / "step=a"
    old = time.time() - 600
    for name, etype in (("1/core.node1.42", b"\x04\x00"), ("2/core", b"\x04\x00"), ("1/core.dat", b"\x02\x00")):
      (d / name).parent.mkdir(parents=True, exist_ok=True)
      (d / name).write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 9 + etype + b"\0" * 40000)
      os.utime(d / name, (old, old))
    self.addCleanup(shutil.rmtree, self.sb.root / "studies" / "s9", True)
    self.addCleanup(self.close_all)
    pg = self.open("#/config/cleanup?machine=local", wait="#cfg-cleanup")
    self.group(pg, "local").locator("[data-clook]").click()
    row = self.rows(pg, "local").filter(has_text="core dumps")
    expect(row).to_have_count(1, timeout=30000)
    expect(row.locator("td").nth(1)).to_contain_text("core dumps of study s9")
    expect(row.locator("details summary")).to_have_text("2 core files under studies/s9/ (nothing else there goes)")
    expect(row.locator("details > div.mono")).not_to_be_visible()
    row.locator("details summary").click()
    expect(row.locator("details > div.mono")).to_contain_text("studies/s9/runs/local/step=a/1/core.node1.42")
    expect(row.locator("details > div.mono")).not_to_contain_text("core.dat")
    expect(row.locator("td").nth(3)).to_have_text("2")
    expect(row.locator("td").nth(4)).to_contain_text("the last written")
    row.locator("[data-orphan]").check()
    pg.locator("#cfg-cleanup [data-clean=remove]").click()
    dlg = pg.locator("dialog#clean-dlg")
    expect(dlg.locator("ul.cask li")).to_have_text("core dumps of study s9 2 core files under studies/s9/")
    dlg.locator("button[value=ok]").click()
    expect(self.group(pg, "local").locator(".banner.info")).to_contain_text("Removed core dumps of study s9", timeout=30000)
    self.assertFalse((d / "1" / "core.node1.42").exists() or (d / "2" / "core").exists())
    self.assertTrue((d / "1" / "core.dat").exists(), "not a core dump: stays")
    expect(self.rows(pg, "local").filter(has_text="core dumps")).to_have_count(0)
    self.assertNoPageErrors(pg)


if __name__ == "__main__":
  unittest.main()
