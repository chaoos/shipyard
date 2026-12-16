"""Accept as current (runs/accept.py): a change accepted for outdated runs: they count; a further change, a build in another
environment: outdated again; undone; what changed shown of the runs of the same change together."""

import json
import re
import unittest
from unittest import mock

from tests.unit.test_states import ONE_RUN, Case, T

HEAD = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\n"
TAIL = "{launcher} {prefix}/bin/demo --n {n}\n"
ONE, TWO = HEAD + "echo one\n" + TAIL, HEAD + "echo two\n" + TAIL
OUT = '[[output]]\nname = "o"\npath = "out.json"'


class AcceptTest(Case):
  def now(self, *ids):
    """(current, counts, why) of each run."""
    e = self.states()
    return [(e[i]["current"], e[i]["counts"], e[i]["why"]) for i in ids]

  def accept(self, *ids, **kw):
    return self.y.accept(self.name, list(ids) or None, **kw)

  def built(self, fingerprint, sha="a" * 40, variant="default"):
    return self.y.x("INSERT INTO builds (code, machine, variant, state, sha, fingerprint, finished) VALUES ('demo', ?, ?, 'done', ?, ?, 1)", (T, variant, sha, fingerprint))[0]

  def test_this_change_only(self):
    """It counts, in the results, Run asks for one less; another change: outdated; the first again: accepted still."""
    self.study("repeats = 2")
    a, b = self.run_(), self.run_(queued=2)
    self.assertEqual(self.accept(a)["runs"], [])  # (not outdated)
    self.study("repeats = 2", script=ONE)
    self.assertEqual((self.now(a)[0][:2], len(self.new())), (("outdated", False), 4))
    self.assertEqual(self.accept(a), {"runs": [a], "count": 1, "changed": [], "unknown": []})
    e = self.states()
    self.assertEqual(self.now(a), [("accepted", True, [])])
    self.assertEqual((e[a]["accepted"]["why"], e[a]["rep"], e[b]["current"], e[b]["accepted"]), (["the job script or its files changed"], 1, "outdated", None))
    self.assertEqual([x[:1] + x[3:] for x in self.new()], [("n=1", 2), ("n=2", 1), ("n=2", 2)])
    rows = self.y.study(self.name).results.read_text().splitlines()
    self.assertEqual(len(rows), 2)
    self.study("repeats = 2", script=TWO)
    self.assertEqual(self.now(a)[0], ("outdated", False, ["the job script or its files changed"]))
    self.study("repeats = 2", script=ONE)
    self.assertEqual(self.now(a)[0][0], "accepted")

  def test_undo(self):
    self.study()
    a = self.run_()
    self.study(script=ONE)
    self.accept(a)
    p = self.y.study_plan(self.name)
    self.assertEqual((p["counts"], p["batches"]), ({"completed": 1, "new": 1}, []))
    self.assertEqual(self.y.study_list()[-1]["counts"], p["counts"])
    self.assertEqual(self.accept(a, undo=True)["runs"], [a])
    self.assertEqual(self.accept(a, undo=True)["runs"], [])
    self.assertEqual(self.now(a)[0][0], "outdated")
    self.assertEqual(self.y.study_plan(self.name)["counts"], {"outdated": 1, "new": 2})
    self.assertEqual(next(s for s in self.y.study_list() if s["name"] == self.name)["counts"], {"outdated": 1, "new": 2})  # (kept: not)
    self.assertEqual(len(self.y.study(self.name).results.read_text().splitlines()), 1)
    self.assertEqual(self.y.q("SELECT * FROM accepted WHERE run=?", (a,)), [])

  def test_as_shown(self):
    """What is accepted is what was shown: changed further meanwhile: not."""
    self.study()
    a = self.run_()
    self.study(script=ONE)
    [g] = self.y.changes_of(self.name)["groups"]
    self.assertEqual((g["of"], [f["diff"][-2:] for i in g["items"] for f in i.get("files") or []]), (a, []))  # (its script was not kept: add_run)
    seen = {a: g["runs"][0]["change"]}
    self.assertEqual(self.y.outdated_detail(a)["change"], seen[a])
    self.study(script=TWO)
    self.assertEqual(self.accept(changes=seen), {"runs": [], "count": 0, "changed": [a], "unknown": []})
    self.assertEqual(self.now(a)[0][0], "outdated")
    self.study(script=ONE)
    self.assertEqual(self.accept(changes=seen)["runs"], [a])
    with self.assertRaisesRegex(ValueError, "which runs"):
      self.accept()
    with self.assertRaisesRegex(ValueError, "no run 99999"):
      self.accept(99999)

  def test_not_accepted(self):
    """One no longer in the study, one that never got as far; one unticked stays so."""
    self.study(axes="n = [1, 2, 3]")
    gone, wait, off = self.run_("n=3"), self.run_(state="waiting", run_env=None), self.run_("n=2", dont_count=1)
    self.study(script=ONE)
    self.assertEqual(self.accept(gone, wait, off), {"runs": [off], "count": 0, "changed": [], "unknown": []})
    self.assertEqual([x[:2] for x in self.now(gone, wait, off)], [("not in the study", False), (None, True), ("accepted", False)])

  def test_not_completed(self):
    """One that failed or was cancelled: it does not count either way: not offered, said how many; one under way is."""
    self.study("repeats = 5")
    bad, gone, run, ok = (self.run_(state=st, queued=i) for i, st in enumerate(("failed", "cancelled", "running", "completed")))
    self.study("repeats = 5", script=ONE)
    self.assertEqual([x[0] for x in self.now(bad, gone, run, ok)], ["outdated"] * 4)
    got = self.y.changes_of(self.name)
    self.assertEqual((sorted(r["id"] for g in got["groups"] for r in g["runs"]), got["failed"], got["other"]), ([run, ok], 2, 2))
    self.assertEqual([bool(self.y.outdated_detail(i)["change"]) for i in (bad, gone, run, ok)], [False, False, True, True])
    self.assertEqual(self.accept(bad, gone, run, ok), {"runs": [run, ok], "count": 2, "changed": [], "unknown": []})

  def test_files_missing(self):
    """Also accepted: its files missing said, it counts."""
    self.study()
    a = self.run_()
    self.local(a, stdout="x")
    self.study(script=ONE, tail=OUT)
    self.accept(a)
    self.assertEqual((self.now(a)[0][:2], bool(self.states()[a]["accepted"])), (("files missing", True), True))

  def test_how_it_ran_not_known(self):
    """A run of before shipyard recorded how: accepted as the study is now."""
    self.study()
    a = self.run_(run_env="{}")
    self.assertEqual(self.now(a)[0][:2], ("outdated", False))
    self.accept(a)
    self.assertEqual(self.now(a)[0][0], "accepted")
    self.study(script=ONE)
    self.assertEqual(self.now(a)[0][0], "outdated")

  def test_not_worked_out(self):
    """How it would run now not known: not accepted."""
    self.study()
    a = self.run_(variant="other")
    with mock.patch.object(self.y, "resolve_run", side_effect=ValueError("no")):
      self.y._fp_now.clear()
      self.assertEqual(self.now(a)[0][0], "outdated")
      self.assertEqual(self.accept(a)["unknown"], [a])
    self.y._fp_now.clear()

  def test_list_once_built(self):
    """The list of studies, looked at while a build goes on: it says what its end makes outdated, as the study does."""
    self.addCleanup(self.y.x, "DELETE FROM builds")
    one = self.built("host a\nmpi 1\n")
    self.study()
    self.run_(build=one)
    two = self.built("host a\nmpi 2\n")
    self.y.x("UPDATE builds SET state='running' WHERE id=?", (two,))
    counts = lambda: next(s for s in self.y.study_list() if s["name"] == self.name)["counts"]  # noqa: E731
    self.assertEqual(counts(), {"completed": 1, "new": 1})
    self.y.x("UPDATE builds SET state='done' WHERE id=?", (two,))
    self.assertEqual((counts(), self.y.study_plan(self.name)["counts"]), ({"outdated": 1, "new": 2},) * 2)

  def test_builds(self):
    """Built anew in another environment: accepted; the same built again, its login node another: still; one more: not;
    cleaned: as it was."""
    self.addCleanup(self.y.x, "DELETE FROM builds")
    one = self.built("host a\nmpi 1\n")
    self.study()
    a, b = self.run_(build=one), self.run_(queued=2, build=one)
    self.built("host a\nmpi 2\n")
    self.assertRegex(self.now(a)[0][2][0], "^built anew since")
    self.accept(a)
    self.built("host b\nmpi 2\n")
    self.assertEqual([x[0] for x in self.now(a, b)], ["accepted", "outdated"])
    self.study(script=ONE)
    self.assertEqual(len(self.now(a)[0][2]), 2)
    self.accept(a)
    last = self.built("mpi 3\n")
    self.assertEqual(self.now(a)[0][0], "outdated")
    self.y.x("DELETE FROM builds WHERE id=?", (last,))
    self.assertEqual(self.now(a)[0][0], "accepted")
    clean = self.y.x("INSERT INTO builds (code, machine, variant, state, kind, finished) VALUES ('demo', ?, 'default', 'done', 'clean', 2)", (T,))[0]
    self.assertEqual(self.now(a)[0][0], "accepted")  # (no build there now: not known to be another)
    self.study(script=TWO)
    self.assertEqual(self.now(a)[0][0], "outdated")
    self.y.x("DELETE FROM builds WHERE id=?", (clean,))

  def test_accepted_before_it_is_built(self):
    """The changes to the build accepted, not built yet: built then in the environment the run had: accepted; in another: not."""
    self.addCleanup(self.y.x, "DELETE FROM builds")
    one = self.built("mpi 1\n", variant="other")
    self.study()
    a = self.run_(variant="other", build=one)
    self.assertEqual(self.now(a)[0][2], ["the build it runs changed (the commit, or the changes to the build)"])
    self.accept(a)
    self.assertEqual(self.now(a)[0][0], "accepted")
    self.built("mpi 1\n")
    self.assertEqual(self.now(a)[0][0], "accepted")
    self.built("mpi 2\n")
    self.assertEqual(self.now(a)[0][0], "outdated")

  def test_pinned_anew(self):
    self.addCleanup(self.y.x, "DELETE FROM builds")
    one = self.built("mpi 1\n", sha="a" * 40)
    self.study('commit = "pin"')
    self.y.x("INSERT OR REPLACE INTO studies (name, pins) VALUES (?, ?)", (self.name, "{}"))
    a = self.run_(build=one)
    pin = lambda c: self.y.x("UPDATE studies SET pins=? WHERE name=?", (json.dumps({"demo:default": c * 40}), self.name))  # noqa: E731
    pin("b")
    self.assertRegex(self.now(a)[0][2][0], "^pinned anew since")
    self.accept(a)
    self.assertEqual(self.now(a)[0][0], "accepted")
    pin("c")
    self.assertEqual(self.now(a)[0][0], "outdated")
    pin("b")
    self.assertEqual(self.now(a)[0][0], "accepted")

  def test_same_change_together(self):
    """The runs of the same change in one group, though their job scripts differ in a value; another change: another."""
    from shipyard.runs.helpers import run_texts
    self.study("repeats = 9")

    def kept(slug, queued):  # (as submitted: its files kept)
      s, r = self.y.study(self.name), self.run_(slug, queued=queued)
      run = next(x for x in self.y.runs_of(s)[0] if x["point"]["slug"] == slug)
      root = self.y.root(self.y.machine(T), resolve=False) or self.y.machine(T).root_expr
      t = run_texts(self.y.resolve_run(s, {"id": "new", "target": T, "instance": run["instance"], "rep": 1, "res": {}, "point": run["point"]}, root, None), root)
      env = json.loads(self.y.one("SELECT run_env FROM runs WHERE id=?", (r,))["run_env"])
      src = {"files": {k: self.y.blob_put(v) for k, v in t["files"].items()}, "env": t["env"], "sbatch": t["sbatch"]}
      self.y.x("UPDATE runs SET run_env=? WHERE id=?", (json.dumps({**env, "fp_src": src}), r))
      return r
    old = kept("n=1", 1)
    self.study("repeats = 9", script=ONE)
    b = self.batch("try")
    x, y = kept("n=1", 2), kept("n=2", 3)
    self.y.x("UPDATE runs SET batch=? WHERE id=?", (b, y))
    self.study("repeats = 9", script=TWO)
    got = self.y.changes_of(self.name)
    self.assertEqual([([r["id"] for r in g["runs"]], g["of"], g["sure"]) for g in got["groups"]], [([y, x], y, True), ([old], old, True)])
    lines = [[ln for f in g["items"][0]["files"] for ln in f["diff"] if re.match(r"[+-]", ln)] for g in got["groups"]]
    self.assertEqual(lines, [["-echo one", "+echo two"], ["+echo two"]])
    self.accept(batch=b)
    self.assertEqual([n[0] for n in self.now(old, x, y)], ["outdated", "outdated", "accepted"])
    self.assertEqual(self.y.study_batches(self.name)[0]["what"].rpartition(" · ")[2], "1 run ✓ (accepted)")
    self.assertEqual([r["id"] for g in self.y.changes_of(self.name, accepted=True)["groups"] for r in g["runs"]], [y])
    self.assertIn("(1 accepted as current)", self.y.study_plan(self.name)["machines"][T]["text"])

  def test_points_of_a_run(self):
    """A run of several points: each of them counts again."""
    self.study('one_run = ["n"]', script=ONE_RUN)
    slug = self.y.runs_of(self.y.study(self.name))[0][0]["point"]["slug"]
    a = self.run_(slug)
    self.study('one_run = ["n"]', script=ONE_RUN.replace("{env}\n", "{env}\necho x\n"))
    self.assertEqual((self.now(a)[0][0], len(self.new())), ("outdated", 1))
    self.accept(a)
    self.assertEqual((self.now(a)[0][:2], self.new()), (("accepted", True), []))

  def test_deleted(self):
    self.study()
    a = self.run_()
    self.study(script=ONE)
    self.accept(a)
    self.y.runs_kept(self.name, [a])
    self.assertEqual(self.y.q("SELECT * FROM accepted WHERE run=?", (a,)), [])


if __name__ == "__main__":
  unittest.main()
