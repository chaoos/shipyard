"""Snapshots of builds (what a run's job runs) and the clean-up of a machine, through the server: a Try makes
<root>/snapshots/b<id> once and later ones use it; one missing a program the build has is made again; a program the
build does not have fails the run. Clean up lists what is left (snapshots cut short or replaced, ones no study used for
days), removes what is chosen; the CLI's prune and the machine's page do the same."""

import json
import os
import shutil
import subprocess
import time
import unittest

from tests.e2e.base import PageTest, ServerTest, expect

TARGET = "local%default"
FINAL = ("completed", "failed", "cancelled", "lost")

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
  """One Try in the class's setup (the build of demo, its snapshot); later Trys of other points of the study."""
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
      cls.reply = self.submit_try("n=1")
      cls.first = self.wait_state("n=1", FINAL)
      cls.bid = cls.first["build"]
      cls.snap = cls.sb.root / "snapshots" / f"b{cls.bid}"
    except BaseException:
      cls.tearDownClass()
      raise

  # helpers
  def plan(self, study=None):
    return self.sb.get(f"/api/study/{study or self.name}")

  def tried(self, slug, study=None):
    """The newest run of point slug."""
    out = None
    for r in self.plan(study)["runs"]:
      if r["slug"] == slug and r["target"] == TARGET and r["run"]:
        out = max(out or r["run"], r["run"], key=lambda x: x["id"])
    return out

  def submit_try(self, slug, study=None):
    return self.sb.post(f"/api/study/{study or self.name}/submit",
                        {"mode": "try", "points": [slug], "on": [TARGET]})

  def wait_state(self, slug, states, study=None, timeout=120):
    """Until the newest run of slug is in one of states (the machine asked now and then); the run."""
    n = [0]

    def look():
      n[0] += 1
      if n[0] % 10 == 0:
        self.sb.post(f"/api/study/{study or self.name}/poll")
      x = self.tried(slug, study)
      return x if x and x["state"] in states and not x["copying"] else None
    return self.sb.wait_for(look, timeout, every=0.1, msg=f"{study or self.name} {slug}: {states}")

  def manifest(self):
    return json.loads((self.snap / "manifest.json").read_text())

  def leftovers(self):
    return sorted(p.name for p in self.snap.parent.glob(f"b{self.bid}.*"))

  def try_point(self, slug, study=None):
    self.submit_try(slug, study)
    return self.wait_state(slug, FINAL, study)

  # the snapshot of a build
  def test_snapshot_made(self):
    """The first Try snapshots its build: a manifest of what it is of, a copy of the build's install, its env.sh."""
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
    """The run's job script runs the snapshot's program, not the build's (which a later build may change)."""
    job = self.sb.get(f"/api/run/{self.first['id']}/file?where=machine&path=job.sh")["text"]
    self.assertIn(f"{self.snap}/prefix/bin/demo --n 1", job)
    self.assertNotIn(self.manifest()["prefix_of"] + "/bin/demo", job)
    self.assertEqual(self.first["metrics"], {"time": 0.5})

  def test_second_try_reuses_snapshot(self):
    """A Try of another point of the same build uses the snapshot there: not made again (its manifest as it was)."""
    before = (self.snap / "manifest.json").read_bytes()
    x = self.try_point("n=2")
    self.assertEqual(x["state"], "completed", (x, self.sb.server_log()[-3000:]))
    self.assertEqual(x["build"], self.bid)
    self.assertEqual(x["metrics"], {"time": 1.0})
    self.assertEqual((self.snap / "manifest.json").read_bytes(), before)
    self.assertEqual(self.leftovers(), [])

  def test_incomplete_snapshot_made_again(self):
    """A snapshot without a program the build has (one cut short) is made again before the run goes in; the run
    completes with it, and nothing of the old one is left."""
    prog = self.snap / "prefix" / "bin" / "demo"
    created = self.manifest()["created"]
    prog.unlink()
    x = self.try_point("n=3")
    self.assertEqual(x["state"], "completed", (x, self.sb.server_log()[-3000:]))
    self.assertEqual(x["metrics"], {"time": 1.5}, "the program ran")
    self.assertTrue(prog.is_file() and os.access(prog, os.X_OK), "the program is in the snapshot again")
    self.assertGreater(self.manifest()["created"], created, "made anew")
    self.assertEqual(self.leftovers(), [], "the old one (moved aside) removed")
    self.assertIn(f"snapshot {self.snap} incomplete", self.sb.server_log())

  def test_program_build_lacks_fails_run(self):
    """A job script naming a program the build does not have: the run fails without being submitted, and the
    snapshot, complete, is not made again for it."""
    created = self.manifest()["created"]
    x = self.try_point("n=1", study="ghost")
    self.assertEqual(x["state"], "failed", x)
    self.assertIn(f"{{prefix}}/bin/ghost: not in build {self.bid}", x["error"] or "", x)  # (why, not an exit code)
    self.assertIn("its bin/ has: demo", x["error"], x)
    self.assertIsNone(x["job"], "nothing submitted")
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
    """The snapshot itself is listed only once no run has used it for days, and never while a run of its build is
    under way (pending here): not even when it was chosen before the run went in."""
    self.assertNotIn(f"snapshots/{self.snap.name}", self.snapshot_items(self.look(days=30)))
    self.close_cleanup()
    pend = self.sb.slurm / "pend"
    pend.touch()
    self.addCleanup(pend.unlink, True)
    self.submit_try("n=4")
    self.wait_state("n=4", ("pending",))
    self.assertNotIn(f"snapshots/{self.snap.name}", self.snapshot_items(self.look(days=0)), "a run of it pending")
    self.close_cleanup()
    self.assertEqual(self.sb.post(f"/api/study/{self.name}/cancel", {"points": ["n=4"]})["cancelled"], 1)
    self.wait_state("n=4", ("cancelled",))
    time.sleep(0.05)  # (its time strictly before the look's cut-off)
    i = self.snapshot_items(self.look(days=0)).get(f"snapshots/{self.snap.name}")
    self.assertIsNotNone(i, "none under way, none used since the cut-off")
    self.assertNotIn("partial", i)
    self.assertEqual(i["build"], self.bid)
    self.assertEqual(i["last"]["id"], self.bid)
    self.assertTrue(self.snap.is_dir(), "only listed")
    # chosen then, in use again by the time it is removed: not removed (what is removed is looked at again)
    self.submit_try("n=4")
    self.wait_state("n=4", ("pending",))
    st = self.sb.post("/api/machine/local/prune",
                      {"items": [{"code": None, "dir": f"snapshots/{self.snap.name}", "env": None}], "days": 0})
    self.assertIn(st["state"], ("removing", "removed"), st)
    st = self.wait_idle()
    self.assertEqual((st["state"], st["removed"]), ("removed", []), st)
    self.assertTrue((self.snap / "manifest.json").is_file() and (self.snap / "prefix" / "bin" / "demo").is_file(),
                    "a pending run's snapshot stays")
    self.assertEqual(self.sb.post(f"/api/study/{self.name}/cancel", {"points": ["n=4"]})["cancelled"], 1)
    self.wait_state("n=4", ("cancelled",))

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
  """The machine's Clean up… on the page: incomplete snapshots and an unused one listed, the chosen removed."""
  study = False

  @classmethod
  def prepare(cls, sb):
    snaps = sb.root / "snapshots"
    make_dir(snaps / "b7.tmp.Ab12Cd")
    make_dir(snaps / "b7.old.Qw34Er", ("s/prefix/bin/demo",))
    make_dir(snaps / "b99", ("prefix/bin/demo", "manifest.json"))  # (complete, of a build no run used)

  def test_clean_up_on_the_page(self):
    snaps = self.sb.root / "snapshots"
    pg = self.open("#/config/machines/local")
    self.addCleanup(self.close_cleanup)
    pg.locator("[data-cfg=orphans]").click()
    clean = pg.locator("#cfg-clean")
    rows = clean.locator("table.orphans tr:has([data-orphan])")
    expect(rows).to_have_count(3, timeout=30000)
    expect(rows.filter(has_text="incomplete")).to_have_count(2)
    for name in ("b7.tmp.Ab12Cd", "b7.old.Qw34Er"):
      row = rows.filter(has_text=f"snapshots/{name}")
      expect(row).to_contain_text("of build 7")
      expect(row).to_contain_text("incomplete")
    full = rows.filter(has_text="snapshots/b99")
    expect(full).to_contain_text("of build 99")
    expect(full).not_to_contain_text("incomplete")
    # all ticked at first: untick the complete one, remove the rest
    boxes = clean.locator("[data-orphan]")
    for n in range(3):
      expect(boxes.nth(n)).to_be_checked()
    full.locator("[data-orphan]").uncheck()
    asked = []
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept()))
    clean.locator("[data-clean=remove]").click()
    expect(clean.locator(".banner.info")).to_contain_text("Removed incomplete snapshot of build 7", timeout=30000)
    self.assertEqual(len(asked), 1, asked)
    self.assertEqual(asked[0].count("incomplete snapshot of build 7"), 2, asked)
    self.assertNotIn("build 99", asked[0])
    self.assertFalse((snaps / "b7.tmp.Ab12Cd").exists())
    self.assertFalse((snaps / "b7.old.Qw34Er").exists())
    self.assertTrue((snaps / "b99").is_dir(), "not ticked: stays")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("snapshots/b99")
    # close: nothing shown, the server forgets it
    clean.locator("[data-clean=close]").click()
    expect(clean.locator("table.orphans")).to_have_count(0)
    self.assertEqual(self.cleanup(), {"state": "none"})


if __name__ == "__main__":
  unittest.main()
