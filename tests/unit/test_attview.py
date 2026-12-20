"""A data point's tab and an attempt's view (runs/attview.py): its repeats, each with its attempts (the one that counts first,
then the newest), and of an attempt: its Collect and job, the step it is, its history, errors, and its files here and on the
machine (browse.py's listing and slices)."""

from tests.unit.test_attcopy import AttemptCase


class AttemptViewTest(AttemptCase):
  def test_a_data_points_repeats_and_their_attempts(self):
    self.run_all(bad=True)
    (self.sb.root / "studies" / self.name / "bad").unlink()
    self.y.rerun(self.name, {"points": ["step=a_n=2"], "states": ["failed", "not run"]})
    d = self.y.point_detail(self.name, "local%default", "step=a_n=2")
    self.assertEqual((d["slug"], d["step"], d["values"]["n"]), ("step=a_n=2", "a", 2))
    first = d["slots"][0]
    self.assertEqual((first["rep"], first["warm"], first["state"]), (1, True, "queued"))
    self.assertEqual([a["state"] for a in first["attempts"]], ["waiting", "failed"])  # (the newest first: none counts)
    old = first["attempts"][1]
    self.assertEqual((old["exit"], old["step"], old["counts"], old["warm"]), ("exit 3", f"sy{old['id']}", False, True))
    self.assertTrue(old["job"])
    self.assertEqual(set(d["collects"]), {a["collect"] for x in d["slots"] for a in x["attempts"]})
    good = self.y.point_detail(self.name, "local%default", "step=a_n=1")
    x = good["slots"][1]
    self.assertEqual((x["state"], x["attempts"][0]["id"], x["attempts"][0]["counts"]), ("collected", x["attempt"], True))
    with self.assertRaises(Exception):
      self.y.point_detail(self.name, "local%default", "nope")

  def test_an_attempts_view_and_its_files(self):
    s = self.run_all(bad=True)
    bad = self.y.q("SELECT id FROM attempts WHERE study=? AND state='failed'", (self.name,))[0]["id"]
    v = self.y.attempt_info(bad)
    self.assertEqual((v["study"], v["slug"], v["state"], v["exit"], v["where"]), (self.name, "step=a_n=2", "failed", "exit 3", "local"))
    self.assertEqual(v["collect"]["id"], v["job"] and self.y.one("SELECT batch FROM jobs WHERE id=?", (v["job"]["id"],))["batch"])
    self.assertIn("local", v["wheres"])
    self.assertEqual(v["errors"]["state"], "failed")
    self.assertIsInstance(v["history"], list)
    ls = self.y.attempt_ls(bad)
    names = [e["name"] for e in ls["entries"]]
    self.assertIn("stdout", names)
    f = self.y.attempt_file(bad, "local", "stdout")
    self.assertEqual(f["path"], "stdout")
    self.assertIn("text", f)
    with self.assertRaises(ValueError):
      self.y.attempt_file(bad, "local", "../x")
    self.assertIsNone(self.y.attempt_asks(bad, None))  # (its files here: asked of no machine)
    self.assertEqual(self.y.attempt_asks(bad, "machine"), "local")
    self.assertTrue(self.y.attempt_local(s, self.y.attempt_row(bad)).is_dir())

  def test_the_commands_of_one_attempt(self):
    self.run_all()
    a = self.y.q("SELECT id FROM attempts WHERE study=? AND slug='step=a_n=1' AND rep=2", (self.name,))[0]["id"]
    self.assertEqual(self.y.points_act(self.name, "dont_count", {"attempts": [a]})["done"], 1)
    self.assertFalse(self.y.attempt_info(a)["counts"])
    self.assertEqual(self.y.points_act(self.name, "dont_count", {"attempts": [a]})["done"], 0)  # (it counts no more)
    self.assertEqual(self.y.points_act(self.name, "fetch", {"attempts": [a]})["done"], 0)  # (nothing missing)
    self.assertEqual(self.y.points_act(self.name, "count", {"attempts": [a]})["done"], 1)
    self.assertTrue(self.y.attempt_info(a)["counts"])
