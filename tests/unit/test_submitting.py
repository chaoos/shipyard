"""SubmitCase (a Yard whose builds are there, its scheduler and poller run by hand: the tests of attempts use it) and
waiting_arrays (the arrays of jobs by what they wait for)."""

import unittest

from tests.unit.test_states import Case

from shipyard.runs.helpers import waiting_arrays

JOB = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\necho run {run_dir}\n"  # (no program of the build: none is there)


class WaitingArraysTest(unittest.TestCase):
  def of(self, waits):
    return [("".join(its), kind, job) for its, kind, job in waiting_arrays(list(waits), lambda it: waits[it])]

  def test_arrays(self):
    for waits, want in (
      ({"a": [], "b": []}, [("ab", None, None)]),
      ({"a": ["7_0"], "b": ["7_1"], "c": []}, [("c", None, None), ("ab", "aftercorr", "7")]),
      ({"b": ["7_1"], "a": ["7_0"]}, [("ab", "aftercorr", "7")]),  # (task i waits for task i)
      ({"a": ["7_0"], "b": ["7_1"], "c": ["7_0"], "d": ["7_1"]}, [("ab", "aftercorr", "7"), ("cd", "aftercorr", "7")]),
      ({"a": ["7_0"], "b": ["7_0"]}, [("ab", "afterok", None)]),
      ({"a": ["7_1"], "b": ["7_2"]}, [("a", "afterok", None), ("b", "afterok", None)]),  # (not from 0 on: each its own)
      ({"a": ["7_0"], "b": ["7_1"], "c": ["7_5"]}, [("ab", "aftercorr", "7"), ("c", "afterok", None)]),
      ({"a": ["7_0", "8_0"], "b": ["8_0", "7_0"]}, [("ab", "afterok", None)]),
      ({"a": ["123"]}, [("a", "afterok", None)]),
    ):
      with self.subTest(waits=waits):
        self.assertEqual(self.of(waits), want)


class SubmitCase(Case):
  """A Yard whose builds are there (made up), its scheduler and poller run by hand."""
  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    cls.slurm = cls.sb.slurm

  def setUp(self):
    self.y.request = lambda keys, **kw: [self.built(*k) for k in keys] and []
    for f in ("pend", "hold", "gate"):
      (self.slurm / f).unlink(missing_ok=True)

  def tearDown(self):
    (self.slurm / "gate").unlink(missing_ok=True)
    for f in self.slurm.glob("run_*"):
      f.unlink()
    self.y.x("DELETE FROM runs")
    self.y.x("DELETE FROM arrays")

  def built(self, code, target, variant):
    """A build done, as if it had run."""
    return self.y.x("INSERT INTO builds (code, machine, variant, state, env_sh, fingerprint, finished, install_sh) VALUES (?, ?, ?, 'done', '', 'host\ta\n', 1, 'x')",
                    (code, target, variant))[0]

  def go(self, n=1):
    """What the scheduler does, n times, to the end of what it starts."""
    for _ in range(n):
      self.y.advance_studies()
      for t in self.y.starting:
        t.join(60)

  def rows(self):
    return self.y.q("SELECT * FROM runs WHERE study=? ORDER BY id", (self.name,))

  def row(self, rid):
    return self.y.one("SELECT * FROM runs WHERE id=?", (rid,))

  def state(self, *ids):
    return [self.row(i)["state"] for i in ids]

  def deps(self):
    """{job: what it waits for} as sbatch was told."""
    return {f.name[4:]: f.read_text().strip() for f in self.slurm.glob("dep_*")}

  def jobs(self):
    """How many jobs sbatch gave."""
    f = self.slurm / "next"
    return int(f.read_text()) if f.exists() else 5000

  def shell_machine(self):
    """The machine without Slurm (and back)."""
    p = self.sb.cfg_dir / "machines/local.toml"
    was = p.read_text()
    self.addCleanup(p.write_text, was)
    p.write_text(was.replace('run = { scheduler = "slurm", launch = "srun" }', 'run = { scheduler = "none", parallel = 4 }'))


del Case  # (its tests are test_states')

if __name__ == "__main__":
  unittest.main()
