"""inherit.py: what a build of a code takes from before the code's own settings (the code form shows it under its
fields): the env lines of its environment and of the codes it needs, the wrapper, the run settings, which variables it
requires those lines set."""

import unittest

from tests.support import Sandbox

from shipyard.config import Config
from shipyard.inherit import inherited
from shipyard.studies import group_run


class InheritedTest(unittest.TestCase):

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox(study=False)
    cls.addClassCleanup(sb.close)
    sb.write("machines/m.toml", f"""\
      [machines.m]
      root = "{sb.tmp / 'm-root'}"
      wrapper = "w --"
      run = {{ scheduler = "slurm", launch = "srun --cpu-bind=cores", sbatch = ["--account=x"] }}
      [machines.m.envs.e]
      env = "export FOO=1\\nmodule load gcc"
      run = {{ sbatch = ["--partition=p"], env = "export R=1" }}
      [machines.m.envs.f]
      wrapper = "fw --"
      run = {{ sbatch = ["--account=f", "--exclusive"], scheduler = "none", parallel = 2 }}
      """)
    sb.write("codes/c.toml", f"""\
      [codes.c]
      path = "{sb.code}"
      machines = ["m"]
      build = "make"
      requires_env = ["FOO", "BAR"]
      env = "export C=1"
      needs = ["lib"]
      run = {{ launch = "mine", sbatch = ["--own"] }}
      [codes.c.variants.wr]
      wrapper = "own --"
      [codes.lib]
      path = "{sb.code}"
      machines = ["m"]
      build = "make"
      env = "export BAR=2"
      run = {{ rank_wrapper = "./sel.sh", env = "export R=1" }}
      """)
    with sb.patched_env():
      cls.y = sb.yard()
    cls.addClassCleanup(cls.y.db.close)

  def inh(self, target="m%e", variant="default"):
    with self.sb.patched_env():
      r = self.y.render("c", target, variant, explain=True)
      return inherited(self.y.config(), "c", target, variant, r["explain"], r["order"])

  def test_env_lines_of_the_environment_and_of_the_codes_needed(self):
    x = self.inh()
    self.assertEqual(x["env"], [{"text": "export FOO=1", "from": "environment e of m", "of": None},
                                {"text": "module load gcc", "from": "environment e of m", "of": None},
                                {"text": "export BAR=2", "from": "code lib (needs)", "of": "lib"}])  # (not the code's own: export C=1)

  def test_wrapper_of_the_machine_or_the_environment(self):
    self.assertEqual(self.inh()["wrapper"], {"value": "w --", "from": "machine m"})
    self.assertEqual(self.inh("m%f")["wrapper"], {"value": "fw --", "from": "environment f of m"})
    self.assertIsNone(self.inh(variant="wr")["wrapper"])  # (a layer of the code sets one)

  def test_run_settings_before_the_code(self):
    r = self.inh()["run"]
    self.assertEqual(r["srun"], {"value": "srun --cpu-bind=cores", "from": "machines.m.run"})  # (not the code's: mine)
    self.assertEqual(r["launcher"], {"value": "slurm", "from": "machines.m.run"})
    self.assertEqual(r["rank_wrapper"], {"value": "./sel.sh", "from": "codes.lib.run"})
    self.assertIsNone(r["parallel"])
    self.assertEqual(r["sbatch"], [{"text": "--account=x", "from": "machines.m.run"},
                                   {"text": "--partition=p", "from": "machines.m.envs.e.run"}])
    self.assertEqual(r["env"], [{"text": "export R=1", "from": "machines.m.envs.e.run"}])  # (the same line once)

  def test_run_settings_as_its_runs_have_them(self):
    """An sbatch option given again replaces the one before it, as in a run (group_run), the more specific table's scheduler too."""
    r = self.inh("m%f")["run"]
    self.assertEqual(r["sbatch"], [{"text": "--account=f", "from": "machines.m.envs.f.run"}, {"text": "--exclusive", "from": "machines.m.envs.f.run"}])
    self.assertEqual(r["launcher"], {"value": "shell", "from": "machines.m.envs.f.run"})
    self.assertEqual(r["parallel"], {"value": 2, "from": "machines.m.envs.f.run"})
    with self.sb.patched_env():
      for t in ("m%e", "m%f"):
        order = self.y.render("c", t, "default")["order"]
        g, r = group_run(self.y.config(), t, [("c", "default", order, {})]), self.inh(t)["run"]
        own = "codes.c.run"
        self.assertEqual([(x["text"], x["from"]) for x in r["sbatch"]], [(o, w) for o, w, _ in g["options"] if w != own])
        self.assertEqual([x["text"] for x in r["env"]], g["runs"][0]["env"])  # (c sets none of its own)
        self.assertEqual([r[k]["value"] for k in ("launcher", "rank_wrapper")], [g["runs"][0][k] for k in ("launcher", "rank_wrapper")])

  def test_required_variables_an_inherited_line_sets(self):
    self.assertEqual(self.inh()["requires"], {"FOO": "environment e of m", "BAR": "code lib (needs)"})
    self.assertEqual(self.inh("m%f")["requires"], {"BAR": "code lib (needs)"})  # (f sets no FOO)

  def test_no_env_lines_on_a_machine_itself(self):
    self.sb.write("machines/bad.toml", '[machines.bad]\nenv = "export X=1"\n[machines.bad.envs.e]\n')
    try:
      with self.assertRaisesRegex(ValueError, "env lines belong to an environment"):
        Config(self.sb.config)
    finally:
      (self.sb.cfg_dir / "machines" / "bad.toml").unlink()


if __name__ == "__main__":
  unittest.main()
