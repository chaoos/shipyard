"""impact.py: what saving a machine changes besides its file (the studies that run on it)."""

import unittest

from tests.support import Sandbox

from shipyard.config import Config
from shipyard.impact import studies_on, study_targets


class StudiesOnTest(unittest.TestCase):
  def setUp(self):
    self.sb = Sandbox()  # (study demo: targets ["local%default"])
    self.addCleanup(self.sb.close)

  def test_studies_on(self):
    self.sb.add_study("jobs", """\
      name = "byjob"
      title = "By job"
      code = "demo"
      targets = ["elsewhere"]
      script = "job.sh"
      [[job]]
      machines = ["local"]
      script = "job.sh"
      """)
    self.sb.add_study("broken", "name = [\n")
    cfg = Config(self.sb.config)
    st = study_targets(cfg)
    self.assertEqual(set(st), {"demo", "byjob"})  # (one that does not parse: skipped)
    self.assertEqual(st["byjob"], (self.sb.studies / "jobs" / "study.toml", {"elsewhere", "local"}, "By job"))
    self.assertEqual(st["demo"][2], "demo")  # (no title: its id)
    self.assertEqual(sorted(studies_on(cfg, "local")), [("byjob", self.sb.studies / "jobs" / "study.toml"),
                                                        ("demo", self.sb.studies / "demo" / "study.toml")])
    self.assertEqual(studies_on(cfg, "local", st), studies_on(cfg, "local"))
    self.assertEqual(studies_on(cfg, "spare"), [])
    self.assertEqual(studies_on(cfg, "loc"), [])  # (a machine, not a prefix of one)


if __name__ == "__main__":
  unittest.main()
