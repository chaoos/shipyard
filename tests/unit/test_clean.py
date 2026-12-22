"""Clean up… of a study of data points (runs/clean.py) with the fake Slurm: the attempts that ended and do not count, by kind;
of repeats one of whose attempts counts (their result there) by default, of those still to do if asked (to do again then),
of data points the study no longer has (of the whole study); never the one that counts; the command line."""

from tests.unit.test_curate import N1, N2, CurateCase


class CleanTest(CurateCase):
  def look(self, sel=None):
    return {k["kind"]: {b: k[b]["n"] for b in ("fixed", "open", "gone")} for k in self.y.clean_look(self.name, sel)["kinds"]}

  def test_the_failures_of_repeats_that_succeeded_since(self):
    self.run_all(bad=True)  # (N2: its warm-up failed, its repeats not run)
    self.assertEqual(self.look(), {"failed": {"fixed": 0, "open": 1, "gone": 0}, "not run": {"fixed": 0, "open": 2, "gone": 0}})
    self.assertEqual(self.y.clean_attempts(self.name, None, ["failed", "not run"])["deleted"], 0)  # (still to do: kept)
    (self.sb.root / "studies" / self.name / "bad").unlink()
    self.y.rerun(self.name, {"points": [N2]})
    self.again()
    self.assertEqual(set(self.states().values()), {"collected"})
    self.assertEqual(self.look(), {"failed": {"fixed": 1, "open": 0, "gone": 0}, "not run": {"fixed": 2, "open": 0, "gone": 0}})
    self.assertEqual(self.look({"points": [N1]}), {})
    counted = {self.slot(N2, r)["attempt"] for r in (1, 2, 3)}
    r = self.y.clean_attempts(self.name, None, ["failed"])
    self.assertEqual((r["deleted"], r["kinds"]), (1, {"failed": 1}))
    self.assertEqual(self.y.clean_attempts(self.name, {"points": [N2]}, ["failed", "not run"])["deleted"], 2)
    self.assertEqual({self.slot(N2, r)["attempt"] for r in (1, 2, 3)}, counted)  # (the ones that count: there)
    self.assertEqual(set(self.states().values()), {"collected"})
    self.assertEqual(len(self.rows()), 6)
    self.assertEqual(len(self.attempts()), 6)
    ev = self.y.q("SELECT summary FROM events WHERE what='delete' ORDER BY id DESC LIMIT 1")[0]["summary"]
    self.assertIn("cleaned up 2 attempts (here)", ev)

  def test_of_repeats_still_to_do_if_asked(self):
    self.run_all(bad=True)
    r = self.y.clean_attempts(self.name, None, ["failed", "not run"], open_too=True)
    self.assertEqual(r["deleted"], 3)
    self.assertEqual({self.states()[(N2, k)] for k in (1, 2, 3)}, {"to do"})
    self.assertEqual({self.states()[(N1, k)] for k in (1, 2, 3)}, {"collected"})

  def test_replaced_results_and_data_points_gone(self):
    self.run_all()
    old = self.att(N1, 2)
    self.y.rerun(self.name, {"attempts": [old["id"]]})
    self.again()
    self.assertNotEqual(self.slot(N1, 2)["attempt"], old["id"])
    self.assertEqual(self.look(), {"replaced": {"fixed": 1, "open": 0, "gone": 0}})
    self.assertEqual(self.y.clean_attempts(self.name, None, ["failed", "not run"])["deleted"], 0)  # (not of the kinds ticked)
    toml = self.sb.studies / self.name / "study.toml"
    toml.write_text(toml.read_text().replace("n = [1, 2]", "n = [1]"))  # (N2 no longer a data point of it)
    self.assertEqual(self.look(), {"replaced": {"fixed": 1, "open": 0, "gone": 3}})
    self.assertEqual(self.look({"points": [N1]}), {"replaced": {"fixed": 1, "open": 0, "gone": 0}})  # (gone: of the whole study only)
    self.assertEqual(self.y.clean_attempts(self.name, None, ["replaced"])["deleted"], 1)
    self.assertEqual(self.y.clean_attempts(self.name, None, ["replaced"], gone=True)["deleted"], 3)
    self.assertEqual({self.states()[(N1, k)] for k in (1, 2, 3)}, {"collected"})
    self.assertEqual(len(self.attempts()), 3)
    with self.assertRaisesRegex(ValueError, "no such kind: x"):
      self.y.clean_attempts(self.name, None, ["x"])

  def test_the_command_line(self):
    self.run_all(bad=True)
    out = self.sb.cli("study", "clean", self.name).stdout
    self.assertRegex(out, r"\[x\] failed +0 +1")
    self.assertIn("0 attempts to delete", out)
    out = self.sb.cli("study", "clean", self.name, "--open", "--kind", "not run", "-y").stdout
    self.assertIn("2 deleted", out)
    self.assertEqual([self.states()[(N2, k)] for k in (1, 2, 3)], ["failed", "to do", "to do"])
