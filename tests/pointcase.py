"""A study of data points in a sandbox, its attempts written straight into the database (Sandbox.add_attempt), their files
as copied back: for the tests of what reads them (results, selections, Post-process, Plot, the log), not of how they ran
(the fake Slurm: tests/unit/test_collect_submit.py, test_attcopy.py)."""

import contextlib
import unittest

from tests.support import Sandbox

T = "local%default"
# a study of data points: {0} its name, {1} lines at the top, {2} its values, {3} lines at the end, {4} its step script
POINTS = '''\
name = "{0}"
code = "demo"
targets = ["local%default"]
{1}
[axes]
{2}

[[step]]
name = "a"
time = "00:05:00"
script = """{4}"""
{3}
'''
STEP = "{launcher} {prefix}/bin/demo --n {n}\n"


class PointCase(unittest.TestCase):
  """A sandbox per class; each test its own study (named after it)."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    cls.stack = contextlib.ExitStack()
    cls.stack.enter_context(cls.sb.patched_env())
    cls.y = cls.sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.stack.close()
    cls.sb.close()

  def study(self, head="", axes="n = [1, 2]", tail="", name=None, step=STEP):
    """The study of this test (written again: changed); returns its name."""
    self.name = name or self.id().rpartition(".")[2]
    self.sb.add_study(self.name, POINTS.format(self.name, head, axes, tail, step))
    return self.name

  def collect(self, note=None, counts=1, at=1.0):
    """A Collect of the study: its id."""
    return self.y.x("INSERT INTO batches (study, kind, created, note, counts) VALUES (?, 'collect', ?, ?, ?)", (self.name, at, note, counts))[0]

  def att(self, slug="step=a_n=1", rep=1, state="completed", queued=None, **cols):
    """An attempt of the data point slug in its slot rep, as it would run now (queued: when its job was): its id."""
    aid = self.sb.add_attempt(self.y, self.name, slug, rep, state, **cols)
    if queued is not None:
      self.y.x("UPDATE jobs SET queued=? WHERE id=(SELECT job FROM attempts WHERE id=?)", (queued, aid))
    return aid

  def local(self, aid, **files):
    """The attempt's directory copied back, with the files."""
    s = self.y.study(self.name)
    d = self.y.attempt_local(s, self.y.one("SELECT * FROM attempts WHERE id=?", (aid,)))
    d.mkdir(parents=True, exist_ok=True)
    for k, v in files.items():
      (d / k).parent.mkdir(parents=True, exist_ok=True)
      (d / k).write_text(v)
    return d
