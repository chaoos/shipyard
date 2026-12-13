"""impact.py: what saving a machine changes besides its file (the studies that run on it; the codes and studies an
environment renamed is rewritten in: as data, and as text that keeps its comments)."""

import tomllib
import unittest

from tests.support import Sandbox

from shipyard.config import Config
from shipyard.impact import (env_map, rewrite_code, rewrite_code_text, rewrite_study, rewrite_study_text, studies_on,
                             study_targets, target_map)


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


class RewriteTest(unittest.TestCase):
  """An environment renamed (spare%e1 → spare%e2): the codes and studies that name it."""
  T = target_map("spare", {"e1": "e2"})

  def test_target_map(self):
    self.assertEqual(self.T, {"spare%e1": "spare%e2"})
    self.assertEqual(target_map("spare", {"e1": "e2", "e3": "e4"}), {"spare%e1": "spare%e2", "spare%e3": "spare%e4"})
    self.assertEqual(target_map("spare", {"": "e1"}), {})  # (adopt: machines = ["spare"], on.spare stay valid)
    self.assertEqual(env_map({"e1": "e2", "": "e3"}, {"e1", "default"}), {"e1": ("e2", True)})
    self.assertEqual(env_map({"e1": "e2"}, {"default"}), {"e1": ("e2", False)})

  def test_rewrite_code(self):
    d = {"path": "/x", "machines": ["spare%e1", "local", "spare%e2"], "envs": ["e1", "default"], "needs": ["spare%e1"],
         "on": {"spare": {"envs": ["e1"]}, "spare%e1": {"envs": ["e1"], "build_type": "Debug"}, "local": {"envs": ["e1"]}},
         "by": {"gpu": {"amd": {"build_type": "X"}}},
         "variants": {"v": {"machines": ["spare%e1"], "envs": ["e1"]}, "w": {"machines": ["local"], "envs": ["e1"]}}}
    new = rewrite_code(d, self.T, env_map({"e1": "e2"}, set()), "q")  # (no other machine has e1: it goes everywhere)
    self.assertEqual(new["machines"], ["spare%e2", "local"])  # (once)
    self.assertEqual(new["envs"], ["e2", "default"])
    self.assertEqual(new["on"], {"spare": {"envs": ["e2"]}, "spare%e2": {"envs": ["e2"], "build_type": "Debug"},
                                 "local": {"envs": ["e2"]}})
    self.assertEqual(list(new["on"]), ["spare", "spare%e2", "local"])  # (in order)
    self.assertEqual(new["variants"], {"v": {"machines": ["spare%e2"], "envs": ["e2"]}, "w": {"machines": ["local"], "envs": ["e2"]}})
    self.assertEqual((new["needs"], new["by"]), (d["needs"], d["by"]))  # (untouched)
    self.assertEqual(d["machines"], ["spare%e1", "local", "spare%e2"])  # (d as it was)
    # local has e1 too: e2 is added where spare is built, e1 stays
    new = rewrite_code(d, self.T, env_map({"e1": "e2"}, {"e1"}), "q")
    self.assertEqual(new["envs"], ["e1", "e2", "default"])
    self.assertEqual((new["on"]["spare"]["envs"], new["on"]["local"]["envs"]), (["e1", "e2"], ["e1"]))
    self.assertEqual((new["variants"]["v"]["envs"], new["variants"]["w"]["envs"]), (["e1", "e2"], ["e1"]))
    self.assertEqual(rewrite_code({"path": "/x", "machines": ["spare"]}, self.T, env_map({"e1": "e2"}, set())),
                     {"path": "/x", "machines": ["spare"]})  # (the machine itself: never)
    with self.assertRaisesRegex(ValueError, r"codes\.q\.on: both spare%e1 and spare%e2"):
      rewrite_code({"on": {"spare%e1": {}, "spare%e2": {}}}, self.T, {}, "q")

  def text_of(self, text, emap=None):
    d = tomllib.loads(text)
    d["codes"]["q"] = rewrite_code(d["codes"]["q"], self.T, emap or env_map({"e1": "e2"}, set()), "q")
    return rewrite_code_text(text, "q", d, self.T), d

  def test_rewrite_code_text_keeps_comments(self):
    text = """\
# the code q
[codes.q]
path = "/x"  # its clone
machines = ['spare%e1', "local"]  # where
envs = [
  "e1",  # the first
  "default",
]
on."spare%e1".jobs = 2

[codes.q.on."spare%e1"]  # on e1
envs = ["e1"]
[codes.q.on."spare%e1".cmake]
options = { A = "1" }

[codes.q.variants.v]
machines = ["spare%e1"]

[codes.other]
machines = ["spare%e1"]  # not q's
"""
    out, d = self.text_of(text.replace('on."spare%e1".jobs = 2\n', ""))
    self.assertEqual(tomllib.loads(out), d)
    for line in ("# the code q", "path = \"/x\"  # its clone", "machines = ['spare%e2', \"local\"]  # where", '  "e2",  # the first',
                 '[codes.q.on."spare%e2"]  # on e1', '[codes.q.on."spare%e2".cmake]', '[codes.q.variants.v]\nmachines = ["spare%e2"]',
                 'machines = ["spare%e1"]  # not q\'s'):
      self.assertIn(line, out)
    # a dotted key of the on table, in the code's table
    out, d = self.text_of('[codes.q]\npath = "/x"\non."spare%e1".jobs = 2  # two\n')
    self.assertEqual(out, '[codes.q]\npath = "/x"\non."spare%e2".jobs = 2  # two\n')
    # an inline on = {…} table: not by itself
    self.assertIsNone(self.text_of('[codes.q]\npath = "/x"\non = { "spare%e1" = { jobs = 2 } }\n')[0])
    # an element added (another machine keeps e1), and one that goes (twice once renamed)
    out, d = self.text_of('[codes.q]\nmachines = ["spare"]\nenvs = ["e1"]  # e\n', env_map({"e1": "e2"}, {"e1"}))
    self.assertEqual(out, '[codes.q]\nmachines = ["spare"]\nenvs = ["e1", "e2"]  # e\n')
    out, d = self.text_of('[codes.q]\nmachines = [\n  "spare%e1",\n  "spare%e2",  # both\n]\n')
    self.assertEqual(tomllib.loads(out), d)
    self.assertIn("# both", out)

  def test_rewrite_study_text(self):
    text = """\
# the study
name = "s"
targets = ["spare%e1", 'local%default']  # where
leave_out = ['spare%e1/n=1/r1', "local%default/n=1/r1"]
only = ["spare%e1/*"]

[[job]]
machines = ["local"]  # here
script = "a.sh"

[[job]]
machines = ["spare%e1"]  # there
script = "b.sh"
[job.profile]
tool = "nsys"
"""
    out = rewrite_study_text(text, self.T)
    self.assertEqual(tomllib.loads(out), rewrite_study(tomllib.loads(text), self.T))
    d = tomllib.loads(out)
    self.assertEqual(d["targets"], ["spare%e2", "local%default"])
    self.assertEqual(d["leave_out"], ["spare%e2/n=1/r1", "local%default/n=1/r1"])
    self.assertEqual([j["machines"] for j in d["job"]], [["local"], ["spare%e2"]])
    self.assertEqual(d["only"], ["spare%e1/*"])  # (patterns: not rewritten)
    for line in ("# the study", "targets = [\"spare%e2\", 'local%default']  # where", 'machines = ["spare%e2"]  # there',
                 'machines = ["local"]  # here', "[job.profile]"):
      self.assertIn(line, out)
    self.assertEqual(rewrite_study_text('name = "s"\ntargets = ["local"]\n', self.T), 'name = "s"\ntargets = ["local"]\n')
    self.assertIsNone(rewrite_study_text("name = [\n", self.T))


if __name__ == "__main__":
  unittest.main()
