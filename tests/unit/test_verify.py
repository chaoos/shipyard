"""runs/verify.py: the programs a job script launches, and what ldd says of one."""

import unittest

from tests.support import SRC  # noqa: F401  (src on sys.path)
from shipyard.runs.verify import Verifying, launched_programs, ldd_result, words_of

SCRIPT = """\
#!/bin/bash
#SBATCH -N {nodes}
{env}
export OMP_NUM_THREADS=2
{launcher} --cpu-bind=socket {prefix}/bin/qcd -i in.txt
{launcher} -n 4 ./rel/prog
# {launcher} {prefix}/bin/commented
{quda.prefix}/bin/invert_test --dim 4
{launcher} OMP=1 {quda.build}/tests/x {a * b} > out.txt
{launcher} {prefix}/bin/qcd again
"""


class LaunchedProgramsTest(unittest.TestCase):
  def test_programs(self):
    self.assertEqual(launched_programs(SCRIPT), [
      {"line": 5, "word": "{prefix}/bin/qcd"}, {"line": 6, "word": "./rel/prog"},
      {"line": 8, "word": "{quda.prefix}/bin/invert_test"}, {"line": 9, "word": "{quda.build}/tests/x"}])

  def test_option_value_then_program_on_path(self):
    self.assertEqual(launched_programs("#!/bin/bash\n{env}\n{launcher} -n 4 prog\n"), [{"line": 3, "word": "prog"}])

  def test_none(self):
    self.assertEqual(launched_programs("#!/bin/bash\n{env}\necho hi\n"), [])

  def test_words_keep_braces(self):
    self.assertEqual(words_of("a {x * y} b"), ["a", "{x * y}", "b"])


class LddTest(unittest.TestCase):
  def test_missing_and_node_only(self):
    r = ldd_result("\tlinux-vdso.so.1 (0x7)\n\tlibcuda.so.1 => not found\n\tlibfoo.so.2 => not found\n"
                   "\tlibc.so.6 => /lib/libc.so.6 (0x1)\n", 0)
    self.assertEqual((r["ok"], r["missing"], r["node_only"]), (False, ["libfoo.so.2"], ["libcuda.so.1"]))

  def test_node_only_alone_is_ok(self):
    self.assertTrue(ldd_result("\tlibcuda.so.1 => not found\n", 0)["ok"])

  def test_version_not_found(self):
    r = ldd_result("./x: /lib/libstdc++.so.6: version `GLIBCXX_3.4.32' not found (required by ./x)\n", 0)
    self.assertFalse(r["ok"])

  def test_static(self):
    r = ldd_result("\tnot a dynamic executable\n", 1)
    self.assertTrue(r["ok"] and r["static"])

  def test_ldd_fails(self):
    r = ldd_result("ldd: ./x: No such file\n", 1)
    self.assertFalse(r["ok"])
    self.assertIn("No such file", r["error"])


class NotConnectedTest(unittest.TestCase):
  """A machine shipyard cannot reach now: said so (nothing is checked), before any ssh call."""

  def machine(self, **kw):
    return type("M", (), {"name": "daint", "host": "daint.example", "local": False, "disconnected": False,
                          "connected": lambda self: 1234, **kw})()

  def test_disconnected(self):
    self.assertRegex(Verifying.not_connected(None, self.machine(disconnected=True)), r"^not connected: daint is disconnected")

  def test_no_connection_open(self):
    self.assertRegex(Verifying.not_connected(None, self.machine(connected=lambda self: None)), r"^not connected: no connection to daint.example")

  def test_connected_and_local(self):
    self.assertIsNone(Verifying.not_connected(None, self.machine()))
    self.assertIsNone(Verifying.not_connected(None, self.machine(local=True, disconnected=True)))


class OfflineTest(unittest.TestCase):
  """The state column's disconnected: from the page's connections (no ssh)."""

  def test_offline_of(self):
    conns = {"daint": {"state": "error", "error": "Permission denied (publickey)", "hint": "ssh … daint", "host": "daint"},
             "gpu7": {"state": "open", "error": "", "hint": "", "host": "gpu7"}}
    self.assertEqual(Verifying.offline_of(conns, "daint%gnu"),
                     {"state": "error", "error": "Permission denied (publickey)", "hint": "ssh … daint", "host": "daint"})
    self.assertIsNone(Verifying.offline_of(conns, "gpu7%default"))
    self.assertIsNone(Verifying.offline_of(conns, "local%default"))  # (this machine: always there)


if __name__ == "__main__":
  unittest.main()
