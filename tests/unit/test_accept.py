"""Accept as current (runs/curate.py accept_attempts): what changed since an attempt ran accepted for it: it counts; a further
change: outdated again, the first again: accepted still; undone; only outdated ones; its files missing; deleted with it.
What changed, shown first (runs/attchanges.py): of each part as it ran against now, the attempts of the same change together.

(Of before, of runs, no longer here: pins, runs of before shipyard recorded how they ran, a run of several points: an
attempt's is its fingerprint of then and of now.)"""

import unittest

from tests.pointcase import PointCase

ONE, TWO, THREE = ("echo " + w + "\n{launcher} {prefix}/bin/demo --n {n}\n" for w in ("one", "two", "three"))
OUT = '[[output]]\nname = "o"\npath = "out.json"'
N1, N2 = "step=a_n=1", "step=a_n=2"


class AcceptTest(PointCase):
  def now(self, *ids):
    """(current, counts) of each attempt."""
    e = self.y.repeat_states(self.y.study(self.name))["attempts"]
    return [(e[i]["current"], e[i]["counts"]) for i in ids]

  def accept(self, *ids, undo=False):
    return self.y.accept_attempts(self.name, {"attempts": list(ids)} if ids else {}, undo=undo)

  def test_this_change_only(self):
    """It counts, in the results as accepted; another change: outdated; the first again: accepted still."""
    self.study(step=ONE)
    a = self.att()
    self.study(step=TWO)
    self.assertEqual(self.now(a), [("outdated", False)])
    self.assertEqual(self.accept(a), 1)
    self.assertEqual(self.now(a), [("accepted", True)])
    self.assertEqual([r["current"] for r in self.y.selection_results(self.name)["rows"]], ["accepted"])
    self.study(step=THREE)
    self.assertEqual(self.now(a), [("outdated", False)])
    self.study(step=TWO)
    self.assertEqual(self.now(a), [("accepted", True)])
    self.assertEqual(self.y.q("SELECT what FROM events WHERE subject=? AND what='accept'", (self.name,))[0]["what"], "accept")

  def test_built_anew(self):
    """Its build built anew since, its environment other: outdated, why; accepted, it counts until it is built anew again
    (one built anew the same: as it was)."""
    built = lambda fp: self.y.x("INSERT INTO builds (code, machine, variant, state, sha, fingerprint, finished) VALUES ('demo', 'local%default', 'default', 'done', ?, ?, 1)",  # noqa: E731
                                ("a" * 40, fp))[0]
    self.study()
    b1 = built("host a\n")
    a = self.att(build=b1)
    self.assertEqual(self.now(a), [("yes", True)])
    built("host b\n")  # (only the host: the same)
    self.assertEqual(self.now(a), [("yes", True)])
    b3 = built("host a\nenv X=b\n")
    self.assertEqual(self.now(a), [("outdated", False)])
    self.assertEqual(self.y.repeat_states(self.y.study(self.name))["attempts"][a]["why"], [f"built anew since: build {b3} (it ran build {b1})"])
    self.assertEqual(self.accept(a), 1)
    self.assertEqual(self.now(a), [("accepted", True)])
    built("host a\nenv X=c\n")
    self.assertEqual(self.now(a), [("outdated", False)])

  def test_what_changed(self):
    """Accept's dialog first (points_act accept, look): of each part that changed how, as it ran against now; the attempts of
    the same change together; one that is not outdated counted apart; the why of each says which part."""
    self.study(step=ONE, head='sbatch = ["--mem=1G"]')
    a, b, c = self.att(), self.att(N2), self.att(rep=2)
    self.study(step=TWO, head='sbatch = ["--mem=1G"]')
    self.y.x("UPDATE attempts SET run_env=json_set(run_env, '$.parts.sbatch', 'gone') WHERE id=?", (c,))  # (its sbatch options then not kept)
    st = self.y.repeat_states(self.y.study(self.name))["attempts"]
    self.assertEqual([st[i]["why"] for i in (a, c)], [["its step script changed"], ["its step script changed", "the sbatch options changed"]])
    got = self.y.points_act(self.name, "accept", {"points": [N1, N2]}, look=True)
    self.assertEqual(([[x["id"] for x in g["attempts"]] for g in got["groups"]], got["other"]), ([[b, a], [c]], 0))
    step = {"why": "its step script changed", "kind": "script", "as": "recorded", "files": [
      {"name": "the step script of a", "status": "changed", "diff": ["@@ -1,2 +1,2 @@", "-echo one", "+echo two", " {launcher} {prefix}/bin/demo --n {n}"]}]}
    self.assertEqual(got["groups"][0]["items"], [step])
    self.assertEqual(got["groups"][1]["items"], [step, {"why": "the sbatch options changed", "kind": "sbatch", "as": "recorded", "diff": ["@@ -1 +1 @@", "-(not kept)", "+--mem=1G"]}])
    self.assertEqual(self.accept(a), 1)
    self.assertEqual(self.y.points_act(self.name, "accept", {"attempts": [a, b]}, look=True)["other"], 1)
    self.y.x("UPDATE attempts SET run_env=json_remove(run_env, '$.parts') WHERE id=?", (b,))  # (one that kept no parts: its why alone)
    got = self.y.points_act(self.name, "accept", {"attempts": [b]}, look=True)
    self.assertEqual(got["groups"][0]["items"], [{"why": "it ran another step script, setup, input file, sbatch option or build than it would now"}])

  def test_undo(self):
    self.study(step=ONE)
    a, b = self.att(), self.att(N2)
    self.study(step=TWO)
    self.assertEqual(self.accept(), 2)  # (none chosen: all of them)
    self.assertEqual(self.accept(a, undo=True), 1)
    self.assertEqual(self.now(a, b), [("outdated", False), ("accepted", True)])
    self.assertEqual(self.accept(a, undo=True), 0)  # (so already)

  def test_only_outdated_ones(self):
    """One current, failed, cancelled or under way: nothing to accept (one under way: once it ended)."""
    self.study(step=ONE)
    bad, gone, wait = self.att(state="failed"), self.att(N2, state="cancelled"), self.att(rep=2, state="queued")
    self.study(step=TWO)
    cur = self.att(N2, rep=2)
    self.assertEqual(self.accept(bad, gone, wait, cur), 0)
    self.assertEqual(self.y.q("SELECT * FROM attempt_accepted WHERE attempt IN (SELECT id FROM attempts WHERE study=?)", (self.name,)), [])
    self.y.x("UPDATE attempts SET state='completed' WHERE id=?", (wait,))
    self.assertEqual(self.accept(wait), 1)

  def test_files_missing(self):
    """Accepted: it counts, its files missing said."""
    self.study(step=ONE, tail=OUT)
    a = self.att()
    self.study(step=TWO, tail=OUT)
    self.assertEqual(self.accept(a), 1)
    rs = self.y.repeat_states(self.y.study(self.name))
    slot = next(x for o in rs["points"].values() for x in o["slots"] if a in x["attempts"])
    self.assertEqual((slot["state"], slot["attempt"]), ("files missing", a))
    self.local(a, **{"out.json": "{}"})
    self.assertEqual(self.now(a), [("accepted", True)])

  def test_a_point_no_longer_the_study_s(self):
    """Not accepted: its data point is gone (the values changed)."""
    self.study(step=ONE)
    a = self.att(N2)
    self.study(step=TWO, axes="n = [1]")
    self.assertEqual(self.accept(a), 0)

  def test_deleted(self):
    """Deleted: what was accepted for it goes with it."""
    self.study(step=ONE)
    a = self.att()
    self.study(step=TWO)
    self.accept(a)
    self.y.delete_attempts(self.name, {"attempts": [a]})
    self.assertEqual(self.y.q("SELECT * FROM attempt_accepted WHERE attempt=?", (a,)), [])


if __name__ == "__main__":
  unittest.main()
