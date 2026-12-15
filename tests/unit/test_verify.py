"""runs/verify.py: the programs a job script launches, what ldd says of one, machines and codes by title, and what
was verified kept over a title changed, not over an environment renamed or the study deleted."""

import time
import unittest

from tests.support import Sandbox  # (src on sys.path)
from shipyard.hub import NotFound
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

  def why(self, title="daint", **kw):
    cfg = type("C", (), {"title": lambda self, kind, id: title})()
    return Verifying.not_connected(type("Y", (), {"config": lambda self: cfg})(), self.machine(**kw))

  def test_disconnected(self):
    self.assertRegex(self.why(disconnected=True), r"^not connected: daint is disconnected .*, or shipyard connect daint\)$")

  def test_no_connection_open(self):
    self.assertRegex(self.why(connected=lambda self: None), r"^not connected: no connection to daint \(daint.example\) is open")

  def test_by_title(self):
    """The machine by its title; in the command only a title that is one word (else it would not paste)."""
    self.assertRegex(self.why("Alps", disconnected=True), r"^not connected: Alps is disconnected .*, or shipyard connect Alps\)$")
    self.assertRegex(self.why("Daint GPU", disconnected=True), r"^not connected: Daint GPU is disconnected .*, or shipyard connect daint\)$")

  def test_connected_and_local(self):
    self.assertIsNone(self.why())
    self.assertIsNone(self.why(local=True, disconnected=True))


class OfflineTest(unittest.TestCase):
  """The state column's disconnected: from the page's connections (no ssh)."""

  def test_offline_of(self):
    conns = {"daint": {"state": "error", "error": "Permission denied (publickey)", "hint": "ssh … daint", "host": "daint"},
             "gpu7": {"state": "open", "error": "", "hint": "", "host": "gpu7"}}
    self.assertEqual(Verifying.offline_of(conns, "daint%gnu"),
                     {"state": "error", "error": "Permission denied (publickey)", "hint": "ssh … daint", "host": "daint"})
    self.assertIsNone(Verifying.offline_of(conns, "gpu7%default"))
    self.assertIsNone(Verifying.offline_of(conns, "local%default"))  # (this machine: always there)


class KeptTest(unittest.TestCase):
  """What was verified, in the state (the demo study, its build as if done, verified as it is now)."""

  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)
    env = self.sb.patched_env()
    env.__enter__()
    self.addCleanup(env.__exit__, None, None, None)
    self.y = self.sb.yard()
    self.addCleanup(self.y.db.close)
    self.y.x("INSERT INTO builds (code, machine, variant, state, kind, finished) VALUES ('demo', 'local%default', 'default', 'done', 'build', ?)", (time.time(),))
    u = self.y.verify_units(self.y.study("demo"))[0]
    self.y.x("INSERT INTO verifications (study, target, unit, fingerprint, ok, at, result) VALUES ('demo', ?, ?, ?, 1, 1, '{}')",
             (u["target"], u["instance"], u["fingerprint"]))
    self.assertEqual(self.states(), [("local%default", "verified")])

  def states(self):
    return [(u["target"], u["state"]) for u in self.y.verify_state("demo")["units"]]

  def rows(self):
    return self.y.q("SELECT target FROM verifications")

  def test_a_title_changes_nothing(self):
    self.sb.set_title("machines", "local", "Box one")
    self.sb.set_title("codes", "demo", "Demo app")
    self.assertEqual(self.states(), [("local%default", "verified")])
    self.assertIsNone(self.y.verify_notice("demo"))

  def test_named_by_title(self):
    """The notice of study submit, and why nothing was checked: machines and codes by title."""
    self.sb.set_title("machines", "local", "Box one")
    self.sb.set_title("codes", "demo", "Demo app")
    self.y.x("DELETE FROM builds")
    self.assertTrue(self.y.verify_notice("demo").startswith("not verified: Box one%default (outdated) — verify first"), self.y.verify_notice("demo"))
    u = self.y.verify_study("demo")["units"][0]
    self.assertEqual((u["state"], u["not_built"]), ("failed", ["demo:default"]))  # (the API: ids)
    self.assertIn("not built yet: Demo app:default ", u["result"]["error"])

  def test_environment_renamed(self):
    """Its directories are others: not verified there (nor built), the old row no harm."""
    for f in (self.sb.cfg_dir / "machines" / "local.toml", self.sb.studies / "demo" / "study.toml"):
      f.write_text(f.read_text().replace("envs.default", "envs.gnu").replace("local%default", "local%gnu"))
    self.y.renamed_by_hand("machines", "local%default", "local%gnu")
    self.assertEqual(self.states(), [("local%gnu", "not verified")])
    self.assertEqual(self.rows(), [{"target": "local%default"}])

  def test_study_deleted(self):
    self.y.delete_study("demo")
    self.assertEqual(self.rows(), [])
    with self.assertRaises(NotFound):
      self.y.verify_state("demo")


class ResultTest(unittest.TestCase):
  """verify_result: what the check printed on the machine."""
  PREP = {"wrap": None, "commands": "…", "programs": [{"word": "{prefix}/bin/x", "path": "/r/bin/x"}], "unchecked": [],
          "launcher": "mpirun", "slurm": True}
  OK = "@@env\n@@env-ok\n@@launcher /usr/bin/mpirun\n@@prog 0\n@@path /r/bin/x\n\tlibc.so.6 => /lib/libc.so.6\n@@rc 0\n"
  ACCEPT = "@@sbatch\nsbatch: Job 1 to start at 2026-12-14T10:00:00 using 1 processors\n@@sbatch-rc 0\n"

  def test_all_ok(self):
    r = Verifying.verify_result(self.OK + self.ACCEPT, self.PREP)
    self.assertTrue(r["ok"], r)
    self.assertEqual(r["launcher"], {"command": "mpirun", "path": "/usr/bin/mpirun", "ok": True})
    self.assertEqual(r["slurm"]["summary"], "Slurm accepts it; it would start at 2026-12-14 10:00:00")

  def test_launcher_not_found(self):
    r = Verifying.verify_result(self.OK.replace("@@launcher /usr/bin/mpirun", "@@nolauncher mpirun") + self.ACCEPT, self.PREP)
    self.assertFalse(r["ok"])
    self.assertIs(r["launcher"]["ok"], False)

  def test_slurm_rejects(self):
    r = Verifying.verify_result(self.OK + "@@sbatch\nsbatch: error: Invalid qos specification\n@@sbatch-rc 1\n", self.PREP)
    self.assertFalse(r["ok"])
    self.assertEqual(r["slurm"]["summary"], "Slurm rejects it")
    self.assertIn("Invalid qos", r["slurm"]["text"])

  def test_shell_launcher_no_slurm(self):
    r = Verifying.verify_result(self.OK, {**self.PREP, "slurm": False})
    self.assertTrue(r["ok"])
    self.assertIsNone(r["slurm"])

  def test_environment_changed_a_warning(self):
    env = [{"build": "x:default", "id": 3, "diff": ["module cray-mpich: 8.1.28 -> 8.1.30"], "missing": [], "error": None},
           {"build": "y:default", "id": 4, "diff": [], "missing": [], "error": None}]
    r = Verifying.verify_result(self.OK + self.ACCEPT, self.PREP, env)
    self.assertTrue(r["ok"])
    self.assertEqual([e["build"] for e in r["changed"]], ["x:default"])
    self.assertEqual(r["warnings"], 1)


if __name__ == "__main__":
  unittest.main()
