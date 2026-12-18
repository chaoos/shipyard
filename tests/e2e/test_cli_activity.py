"""shipyard activity and shipyard attention (cli/activity.py) in a sandbox: the log newest last, a line each (time, who, what it is
about, its line), of a study, machine or code by id or title, changes, actions, outcomes, --since last (your own too), a time
ago or a date, -n, the line where you left off; --seen alone moves it (seen by the page), with others after showing; Needs
attention numbered with each its command, worked out without a server (outdated: no worker), --dismiss N of the list printed
last although the list changed since; the errors (exit 2)."""

from __future__ import annotations
import contextlib
import re
import sqlite3
import time
import unittest

from tests.support import Sandbox


class CliActivityTest(unittest.TestCase):
  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)
    self.sb.set_title("machines", "local", "Box")

  @contextlib.contextmanager
  def yard(self):
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        yield y
      finally:
        y.db.close()

  def fails(self, *args) -> str:
    r = self.sb.cli(*args, check=False)
    self.assertEqual(r.returncode, 2, f"{args}: {r.stdout}\n{r.stderr}")
    return r.stderr

  def lines(self, *args) -> list[str]:
    return self.sb.cli("activity", *args).stdout.splitlines()

  def at(self, lines, text) -> int:
    """The index of the one line that ends with text (the log's own lines: (new) left out)."""
    hits = [i for i, x in enumerate(lines) if x.removesuffix(" (new)").endswith(text)]
    self.assertEqual(len(hits), 1, f"{text!r} in\n" + "\n".join(lines))
    return hits[0]

  def test_activity(self):
    with self.yard() as y:
      y.config(), y.studies()  # (their versions found: in the log before these)
      old = y.event("batch_done", "study", "demo", "#1 done: 1 ✓", {"batch": 1}, who="shipyard", of=[("machine", "local%default")],
                    at=time.time() - 3 * 86400)
      mine = y.event("run", "study", "demo", "Run… → #2: 1 run", {"batch": 2})
      y.events_mark(mine)
      conn = y.event("connect", "machine", "local", "connected")
      bad = y.event("build_failed", "code", "demo", "build 3 on Box failed", {"builds": [3]}, who="shipyard", attention=True)
    out = self.lines()
    a, b, c, d = (self.at(out, t) for t in ("study demo: #1 done: 1 ✓", "study demo: Run… → #2: 1 run", "machine Box [local]: connected",
                                            "code demo: build 3 on Box failed"))
    self.assertEqual(sorted([a, b, c, d]), [a, b, c, d])  # (newest last)
    self.assertEqual(out[b + 1].strip(), "--- where you left off ---")
    self.assertRegex(out[d], r"^ *\d+ \w{3} \d\d:\d\d  shipyard  code demo: build 3 on Box failed \(new\)$")
    self.assertRegex(out[c], r"  you       machine Box \[local\]: connected$")  # (yours: never new)
    self.assertRegex(out[a], r"  shipyard  study demo: #1 done: 1 ✓$")  # (seen)
    # of one: by id or title; what it is of not said again
    out = self.lines("--study", "demo")
    self.assertTrue(out[self.at(out, "#1 done: 1 ✓")].endswith("  shipyard  #1 done: 1 ✓"))
    self.assertFalse(any("connected" in x or "build 3" in x for x in out))
    for word in ("local", "Box"):
      out = self.lines("--machine", word)
      self.at(out, "study demo: #1 done: 1 ✓")
      self.assertTrue(out[self.at(out, "connected")].endswith("  you       connected"))
      self.assertFalse(any("Run…" in x for x in out))
    self.at(self.lines("--code", "demo"), "build 3 on Box failed")
    # changes, actions, outcomes
    out = self.lines("--outcomes")
    self.at(out, "#1 done: 1 ✓"), self.at(out, "build 3 on Box failed")
    self.assertFalse(any("Run…" in x or x.endswith("connected") for x in out))
    out = self.lines("--actions", "--changes")
    self.at(out, "Run… → #2: 1 run"), self.at(out, "connected")
    self.assertFalse(any("done: 1 ✓" in x or "build 3" in x for x in out))
    # since: where you left off (your own too), a time ago, a date
    out = self.lines("--since", "last")
    self.assertEqual([x[14:] for x in out], ["you       machine Box [local]: connected",
                                                                     "shipyard  code demo: build 3 on Box failed (new)"])
    out = self.lines("--since", "1d")
    self.assertFalse(any("#1 done" in x for x in out))
    self.at(out, "Run… → #2: 1 run")
    out = self.lines("--since", time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 2 * 86400)))
    self.assertFalse(any("#1 done" in x for x in out))
    self.assertIn("#1 done", "\n".join(self.lines("--since", time.strftime("%Y-%m-%d", time.localtime(time.time() - 4 * 86400)))))
    out = self.lines("-n", "2")
    self.assertEqual(out[0], "(older ones before these: -n 4, or --since)")
    self.assertEqual(len(out), 3)
    self.assertEqual(self.lines("--study", "demo", "--since", "1m", "--outcomes"), ["Nothing in the log of this since then."])
    # the errors
    self.assertIn("--since 'yesterday': last (where you left off), 2h, 1d", self.fails("activity", "--since", "yesterday"))
    self.assertIn("No study 'nope' (known: demo)", self.fails("activity", "--study", "nope"))
    self.assertIn("No machine 'nope' (known: Box (local))", self.fails("activity", "--machine", "nope"))
    # --seen alone: where you left off moved to now, nothing shown; the page has it
    self.assertEqual(self.lines("--seen"), [f"Where you left off: now (event {bad})."])
    with self.sb.server():
      self.assertEqual(self.sb.get("/api/activity?limit=1")["left_off"], bad)
    self.assertFalse(any("(new)" in x or "left off ---" in x for x in self.lines()))
    # with others: shown, then moved
    with self.yard() as y:
      new = y.event("batch_done", "study", "demo", "#4 done: 2 ✓", {"batch": 4}, who="shipyard")
    out = self.lines("--outcomes", "--seen")
    self.assertTrue(out[-2].endswith("study demo: #4 done: 2 ✓ (new)"), out)
    self.assertEqual(out[-1], f"Where you left off: now (event {new}).")
    self.assertEqual(self.lines("--since", "last"), ["Nothing in the log since then."])
    self.assertNotIn(old, (mine, conn))

  def test_attention(self):
    toml = self.sb.studies / "demo" / "study.toml"
    toml.write_text(toml.read_text().replace("n = [1, 2]", "n = [1, 2, 3]"))
    with self.yard() as y:
      b = y.x("INSERT INTO batches (study, kind, created, counts) VALUES ('demo', 'run', 1, 1)")[0]
      failed = self.sb.add_run(y, "demo", "n=1", "failed", batch=b, exit_code="15:0", finished=time.time())
      done = y.x("INSERT INTO batches (study, kind, created, counts) VALUES ('demo', 'try', 2, 1)")[0]
      self.sb.add_run(y, "demo", "n=2", "completed", batch=done, finished=time.time() - 60)
    out = self.sb.cli("attention").stdout  # (no server: the batches ended are noted here)
    self.assertEqual(out.splitlines(), [f" 1. demo: Run #{b}: 1 run failed (exit 15)", f"      shipyard study status demo --batch {b}",
                                        f" 2. demo: Try #{done} done: 1 ✓", f"      shipyard study status demo --batch {done}"], out)
    # the list changed since it was printed: another one failed, first now; --dismiss 1 is the one printed as 1
    with self.yard() as y:
      b2 = y.x("INSERT INTO batches (study, kind, created, counts) VALUES ('demo', 'run', 3, 1)")[0]
      self.sb.add_run(y, "demo", "n=3", "failed", batch=b2, finished=time.time())  # (n=1 again would deal with #b)
    out = self.sb.cli("attention", "--dismiss", "1").stdout.splitlines()
    self.assertEqual(out[0], f"dismissed 1: demo: Run #{b}: 1 run failed (exit 15)")
    self.assertFalse(any(f"Run #{b}:" in x for x in out[1:]))
    self.assertIn(f" 1. demo: Run #{b2}: 1 run failed", out)
    self.assertEqual(out[-1], "1 dismissed (the page's Needs attention shows them again)")
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db:
      self.assertEqual(db.execute("SELECT item, sig FROM dismissed").fetchall(), [(f"batch:{b}", str(failed))])
    self.assertIn("the list printed last has 1 to 2", self.fails("attention", "--dismiss", "3"))
    # what only a study's summary finds, worked out here (no server, no worker): outdated
    job = self.sb.studies / "demo" / "job.sh"
    job.write_text(job.read_text() + "\necho changed\n")
    out = self.sb.cli("attention").stdout
    self.assertRegex(out, r"(?m)^ \d\. demo: 1 outdated data point: completed, but not as it would run now\n      shipyard study plan demo$")
    self.assertTrue(re.search(rf"(?m)^ 1\. demo: Run #{b2}: ", out), out)


if __name__ == "__main__":
  unittest.main()
