"""The configuration (config.py): its files, its checks, the targets M%E and the layers of a build."""

import os
import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from tests.support import Sandbox  # (puts src on sys.path)
from shipyard.config import (Config, as_lines, elements_of, expand_patterns, run_table, substitute, text_of,
                             toml_name)
from shipyard.names import parse_spec


class ConfigDir:
  """A configuration directory of its own: shipyard.toml and whatever files a test writes next to it."""

  def __init__(self, test: unittest.TestCase):
    self.dir = Path(tempfile.mkdtemp(prefix="shipyard-config-")).resolve()
    test.addCleanup(shutil.rmtree, self.dir, True)
    self.path = self.dir / "shipyard.toml"
    self.clone = self.dir / "clone"
    self.clone.mkdir()

  def write(self, rel: str, text: str) -> Path:
    p = self.dir / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text))
    return p

  def config(self, main: str | None = None, **overrides) -> Config:
    if main is not None:
      self.write("shipyard.toml", main)
    return Config(self.path, **overrides)


# a machine with two environments and one without any; a code built on it
BASE = """\
[machines.hpc]
root = "/scratch/yard"
jobs = 8
wrapper = "outer --"
vars = { arch = "zen3", gpu = "nvidia", shared = "machine" }
flags = { cxx = ["-O2"], c = ["-g"] }

[machines.hpc.envs.gnu]
env = ["module load gcc", "module load cmake"]
vars = { compiler = "gcc", shared = "env" }
flags = { cxx = ["-Wall"] }

[machines.hpc.envs.cray]
env = "module load cce"
jobs = 4
wrapper = "inner --"

[machines.bare]
root = "/tmp/bare"
"""


class FilesTest(unittest.TestCase):
  """Which files are read and how they are merged."""

  def test_main_file_and_machines_codes_dirs_are_merged(self):
    d = ConfigDir(self)
    d.write("machines/a.toml", '[machines.a]\n[machines.a.envs.e]\n')
    d.write("machines/b.toml", '[machines.b]\n[machines.b.envs.e]\n')
    d.write("codes/c.toml", f'[codes.c]\npath = "{d.clone}"\n')
    d.write("machines/notes.txt", '[machines.ignored]\n')  # (only *.toml)
    cfg = d.config('[machines.main]\n[machines.main.envs.x]\n')
    self.assertEqual(set(cfg.machines), {"main", "a", "b"})
    self.assertEqual(set(cfg.codes), {"c"})
    self.assertEqual(cfg.origin[("machines", "a")], d.dir / "machines" / "a.toml")
    self.assertEqual(cfg.origin[("machines", "main")], d.path)
    self.assertEqual(cfg.origin[("codes", "c")], d.dir / "codes" / "c.toml")

  def test_without_a_main_file_the_directories_are_still_read(self):
    d = ConfigDir(self)
    d.write("machines/a.toml", '[machines.a]\n[machines.a.envs.e]\n')
    cfg = d.config()
    self.assertFalse(d.path.exists())
    self.assertEqual(list(cfg.targets), ["a%e"])

  def test_include_globs_are_relative_to_the_file_and_nest(self):
    d = ConfigDir(self)
    d.write("more/m1.toml", '[machines.m1]\n[machines.m1.envs.e]\n')
    d.write("more/m2.toml", 'include = ["deeper/*.toml"]\n[machines.m2]\n[machines.m2.envs.e]\n')
    d.write("more/deeper/m3.toml", '[machines.m3]\n[machines.m3.envs.e]\n')
    d.write("deeper/not.toml", '[machines.not_this]\n')  # (relative to more/m2.toml, not to the main file)
    cfg = d.config('include = ["more/*.toml"]\n')
    self.assertEqual(set(cfg.machines), {"m1", "m2", "m3"})
    self.assertEqual(cfg.origin[("machines", "m3")], d.dir / "more" / "deeper" / "m3.toml")
    self.assertTrue(cfg.contents[d.dir / "more" / "m2.toml"]["include"])

  def test_include_expands_home_and_a_glob_matching_nothing_is_no_error(self):
    d = ConfigDir(self)
    home = d.dir / "home"
    inc = home / "yard" / "m.toml"
    inc.parent.mkdir(parents=True)
    inc.write_text('[machines.h]\n[machines.h.envs.e]\n')
    with mock.patch.dict(os.environ, {"HOME": str(home)}):
      cfg = d.config('include = ["~/yard/*.toml", "nothing/*.toml"]\n')
    self.assertEqual(list(cfg.targets), ["h%e"])
    self.assertEqual(cfg.origin[("machines", "h")], inc)

  def test_a_file_named_twice_is_read_once(self):
    d = ConfigDir(self)
    d.write("machines/a.toml", '[machines.a]\n[machines.a.envs.e]\n')
    cfg = d.config('include = ["machines/a.toml", "machines/*.toml"]\n')  # (and machines/ itself)
    self.assertEqual(list(cfg.machines), ["a"])
    self.assertEqual(len([f for f in cfg.files if f.name == "a.toml"]), 1)

  def test_defined_twice_names_both_files(self):
    d = ConfigDir(self)
    d.write("machines/a.toml", '[machines.a]\n')
    with self.assertRaises(ValueError) as e:
      d.config('[machines.a]\n')
    self.assertIn("defined twice", str(e.exception))
    self.assertIn(str(d.path), str(e.exception))
    self.assertIn(str(d.dir / "machines" / "a.toml"), str(e.exception))

  def test_studies_globs_relative_to_their_file_and_home(self):
    d = ConfigDir(self)
    home = d.dir / "home"
    d.write("sub/s.toml", 'studies = ["mine/*/study.toml"]\n')
    with mock.patch.dict(os.environ, {"HOME": str(home)}):
      cfg = d.config('studies = ["~/studies/*/study.toml", "rel/*.toml"]\ninclude = ["sub/s.toml"]\n')
    self.assertEqual(cfg.study_patterns, [home / "studies" / "*" / "study.toml", d.dir / "rel" / "*.toml",
                                          d.dir / "sub" / "mine" / "*" / "study.toml"])

  def test_studies_must_be_a_list_of_strings(self):
    d = ConfigDir(self)
    for bad in ('studies = "x/*.toml"\n', 'studies = [1]\n'):
      with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "studies = \\[globs"):
        d.config(bad)

  def test_forges(self):
    d = ConfigDir(self)
    cfg = d.config('[forges]\n"github.com" = "gh"\n"gitlab.example.org" = "glab"\n')
    self.assertEqual(cfg.forges, {"github.com": "gh", "gitlab.example.org": "glab"})
    with self.assertRaisesRegex(ValueError, "forges.github.com"):
      d.config('[forges]\n"github.com" = "hub"\n')

  def test_unknown_section_and_bad_toml(self):
    d = ConfigDir(self)
    with self.assertRaisesRegex(ValueError, "unknown section 'machine'"):
      d.config('[machine.a]\n')
    p = d.write("codes/broken.toml", '[codes.x\n')
    with self.assertRaises(ValueError) as e:
      d.config("")
    self.assertIn(str(p), str(e.exception))

  def test_names_of_machines_and_codes(self):
    d = ConfigDir(self)
    for bad in ('[machines."a.b"]\n', '[machines."a b"]\n', f'[codes."c/d"]\npath = "{d.clone}"\n'):
      with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "use letters, digits, _ and -"):
        d.config(bad)
    cfg = d.config('[machines.a_b-1]\n[machines.a_b-1.envs.e]\n')
    self.assertIn("a_b-1%e", cfg.targets)

  def test_overrides_add_change_and_remove_files(self):
    d = ConfigDir(self)
    a = d.write("machines/a.toml", '[machines.a]\n[machines.a.envs.e]\n')
    d.write("shipyard.toml", "")
    new = d.dir / "machines" / "n.toml"
    cfg = Config(d.path, overrides={str(a): None, new: '[machines.n]\n[machines.n.envs.f]\n',
                                    d.path: '[machines.main]\n[machines.main.envs.g]\n'})
    self.assertEqual(set(cfg.machines), {"n", "main"})
    self.assertFalse(new.exists())  # (only checked, not written)
    self.assertTrue(a.exists())
    self.assertEqual(set(Config(d.path).machines), {"a"})

  def test_an_override_with_an_error_raises(self):
    d = ConfigDir(self)
    d.write("shipyard.toml", "")
    with self.assertRaisesRegex(ValueError, "unknown key"):
      Config(d.path, overrides={d.dir / "machines" / "n.toml": '[machines.n]\nhots = "x"\n'})

  def test_stamp_changes_when_a_file_appears_or_goes(self):
    d = ConfigDir(self)
    d.write("shipyard.toml", 'include = ["inc/*.toml"]\n')
    cfg = d.config()
    self.assertEqual(cfg.stamp(), cfg.mtime)
    p = d.write("inc/x.toml", '[machines.x]\n')
    self.assertNotEqual(cfg.stamp(), cfg.mtime)
    cfg = d.config()
    self.assertIn("x", cfg.machines)
    p.unlink()
    self.assertNotEqual(cfg.stamp(), cfg.mtime)
    cfg = d.config()
    self.assertEqual(cfg.stamp(), cfg.mtime)
    d.write("machines/y.toml", '[machines.y]\n')  # (a file in machines/: no include names it)
    self.assertNotEqual(cfg.stamp(), cfg.mtime)

  def test_stamp_changes_when_a_file_changes(self):
    d = ConfigDir(self)
    m = d.write("machines/a.toml", '[machines.a]\n')
    inc = d.write("inc.toml", '[machines.i]\n')
    cfg = d.config('include = ["inc.toml"]\n')
    for f in (d.path, m, inc):
      with self.subTest(f=f.name):
        before = cfg.stamp()
        self.assertEqual(before, cfg.mtime)
        st = f.stat()
        os.utime(f, (st.st_atime, st.st_mtime + 10))
        self.assertNotEqual(cfg.stamp(), before)
        cfg = d.config()

  def test_alone(self):
    d = ConfigDir(self)
    d.write("machines/a.toml", '[machines.a]\n[machines.a.envs.e]\n')
    d.write("machines/two.toml", '[machines.b]\n[machines.c]\n')
    d.write("codes/mixed.toml", f'[machines.m]\n[codes.c1]\npath = "{d.clone}"\n')
    cfg = d.config('[machines.main]\n')
    self.assertTrue(cfg.alone("machines", "a"))
    self.assertFalse(cfg.alone("machines", "b"))
    self.assertFalse(cfg.alone("machines", "main"))  # (the main file)
    self.assertFalse(cfg.alone("codes", "c1"))  # (a machine beside it)

  def test_a_file_removed_meanwhile(self):
    """Gone between the list of the files and reading it: not there; after it was read: its text as it was read."""
    c = ConfigDir(self)
    code = '[codes.{}]\npath = "/x"\n'
    a, b = c.write("codes/a.toml", code.format("a")), c.write("codes/b.toml", code.format("b"))
    listed = Config.glob

    def gone(self, pattern):
      found = listed(self, pattern)
      b.unlink(missing_ok=True)
      return found
    with mock.patch.object(Config, "glob", gone):
      cfg = Config(c.path)
    self.assertEqual((list(cfg.codes), cfg.files, cfg.stamp()), (["a"], [a], cfg.mtime))
    a.unlink()
    self.assertEqual(cfg.read(a), code.format("a"))
    self.assertNotEqual(cfg.stamp(), cfg.mtime)
    with self.assertRaises(FileNotFoundError):
      cfg.read(b)


class ChecksTest(unittest.TestCase):
  """Unknown keys and values of the wrong type are errors that say where."""

  def setUp(self):
    self.d = ConfigDir(self)

  def bad(self, text: str, *expect: str):
    with self.assertRaises(ValueError) as e:
      self.d.config(text.replace("CLONE", str(self.d.clone)))
    for x in expect:
      self.assertIn(x, str(e.exception))
    return str(e.exception)

  def test_the_base_configuration_is_valid(self):
    cfg = self.d.config(BASE + f'[codes.c]\npath = "{self.d.clone}"\n')
    self.assertEqual(set(cfg.targets), {"hpc%gnu", "hpc%cray"})

  def test_unknown_keys(self):
    self.bad('[machines.m]\nhots = "x"\n', "machines.m: unknown key(s) hots", "allowed:", "host")
    self.bad('[machines.m.envs.e]\nroot = "/x"\n', "machines.m.envs.e: unknown key(s) root")
    self.bad('[machines.m.run]\nqueue = "x"\n[machines.m.envs.e]\n', "machines.m.run: unknown key(s) queue")
    self.bad('[machines.m.envs.e.run]\nfoo = 1\n', "machines.m.envs.e.run: unknown key(s) foo")
    self.bad('[codes.c]\npath = "CLONE"\nbiuld = "make"\n', "codes.c: unknown key(s) biuld")
    self.bad('[codes.c]\npath = "CLONE"\n[codes.c.run]\nlauncher = "x"\n', "codes.c.run: unknown key(s) launcher")
    # a variant has no path or by of its own; on has no machines
    self.bad('[codes.c]\npath = "CLONE"\n[codes.c.variants.v]\npath = "/x"\n', "codes.c.variants.v: unknown key(s) path")
    self.bad('[machines.m.envs.e]\n[codes.c]\npath = "CLONE"\n[codes.c.on.m]\nmachines = ["m"]\n',
             "codes.c.on.m: unknown key(s) machines")
    self.bad('[machines.m.envs.e]\n[codes.c]\npath = "CLONE"\n[codes.c.by.gpu.a]\nbranch = "x"\n',
             "codes.c.by.gpu.a: unknown key(s) branch")

  def test_types(self):
    cases = [  # (the TOML, the key named in the error)
      ('[machines.m]\njobs = true\n', "machines.m.jobs"),
      ('[machines.m]\nmax_builds = 0\n', "machines.m.max_builds"),
      ('[machines.m]\nhost = 3\n', "machines.m.host"),
      ('[machines.m]\nvars = { a = { b = 1 } }\n', "machines.m.vars"),
      ('[machines.m.envs.e]\nenv = 5\n', "machines.m.envs.e.env"),
      ('[machines.m.envs.e]\nenv = ["a", 1]\n', "machines.m.envs.e.env"),
      ('[machines.m.run]\nscheduler = "pbs"\n', "machines.m.run.scheduler"),
      ('[machines.m.run]\nparallel = 0\n', "machines.m.run.parallel"),
      ('[machines.m.run]\nsbatch = "--exclusive"\n', "machines.m.run.sbatch"),
      ('[codes.c]\npath = "CLONE"\ntest_on_build = "yes"\n', "codes.c.test_on_build"),
      ('[codes.c]\npath = "CLONE"\nbuild_system = "bazel"\n', "codes.c.build_system"),
      ('[codes.c]\npath = "CLONE"\nbuild_target = "make all"\n', "codes.c.build_target"),
      ('[codes.c]\npath = "CLONE"\ntest_target = "ctest"\n', "codes.c.test_target"),
      ('[codes.c]\npath = "CLONE"\nrequires_env = ["MPI-HOME"]\n', "codes.c.requires_env"),
      ('[codes.c]\npath = "CLONE"\ntunnel = ["https://x.org"]\n', "codes.c.tunnel"),
      ('[codes.c]\npath = "CLONE"\ntunnel = "some"\n', "codes.c.tunnel"),
      ('[codes.c]\npath = "CLONE"\ntargets = ["a b"]\n', "codes.c.targets"),
      ('[codes.c]\npath = "CLONE"\ntest_targets = [" "]\n', "codes.c.test_targets"),
      ('[codes.c]\npath = "CLONE"\nneeds = "d"\n', "codes.c.needs"),
      ('[codes.c]\npath = "CLONE"\nmachines = "m"\n', "codes.c.machines"),
      ('[machines.m]\nmax_builds = true\n', "machines.m.max_builds"),  # (a bool is no number)
      ('[machines.m.run]\nparallel = true\n', "machines.m.run.parallel"),
      ('[machines.m]\nrun = "slurm"\n', "machines.m.run"),
      ('[codes.c]\npath = "CLONE"\nuntracked = 1\n', "codes.c.untracked"),
    ]
    for text, where in cases:
      with self.subTest(text=text):
        self.bad(text, f"{where}: expected ")

  def test_values_of_the_right_type_pass(self):
    cfg = self.d.config(f"""\
      [machines.m]
      jobs = "$(nproc)"
      max_builds = 2
      vars = {{ a = "x", n = 3, on = true, l = ["p", 2] }}
      run = {{ scheduler = "none", parallel = 2, sbatch = ["--exclusive"], vars = {{ r = 1 }} }}
      [machines.m.envs.e]
      env = "module load x"
      [codes.c]
      path = "{self.d.clone}"
      build = "make"
      build_target = "make {{build_target}}"
      test_target = "ctest -R {{test_target}}"
      tunnel = ["gitlab.example.org", "*.example.org", "host:8443"]
      targets = ["lib/a:static", "b_c"]
      requires_env = ["MPI_HOME", "_X1"]
      needs = {{ c2 = "debug" }}
      [codes.c2]
      path = "{self.d.clone}"
      tunnel = "all"
      """)
    self.assertEqual(cfg.codes["c"]["needs"], {"c2": "debug"})
    self.assertEqual(cfg.targets["m%e"]["env"], ["module load x"])

  def test_machine_structure(self):
    self.bad('[machines.m]\nenv = "module load x"\n', "machines.m.env: env lines belong to an environment")
    self.bad('[machines.m]\nenvs = ["a"]\n', "machines.m.envs: tables")
    self.bad('[machines.m.envs.".x"]\n', "machines.m.envs: name '.x'")
    self.bad('[machines.m]\nflags = { rust = ["-O"] }\n', "machines.m.flags", "'rust'")
    self.bad('[machines.m.envs.e]\nflags = { cxx = "-O" }\n', "machines.m.envs.e.flags.cxx")

  def test_code_structure(self):
    m = '[machines.m.envs.e]\n'
    self.bad(m + '[codes.c]\nbuild = "make"\n', "codes.c: path (the local clone) is missing")
    self.bad(m + '[codes.c]\npath = "CLONE"\nbranch = "dev"\ncurrent = true\n', "codes.c: branch or current")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.variants.v]\nbranch = "dev"\ncurrent = true\n',
             "codes.c.variants.v: branch or current")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.on.x]\n', "codes.c.on.x: no machine 'x'")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.on."m%f"]\n', "codes.c.on.m%f: no machine")
    self.bad(m + '[codes.c]\npath = "CLONE"\nenvs = ["nope"]\n', "codes.c.envs: no machine has an environment 'nope'", "there are: e")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.variants.v]\nenvs = ["nope"]\n', "codes.c.variants.v.envs")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.on.m]\nenvs = ["nope"]\n', "codes.c.on.m.envs")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.envs.e]\n', "codes.c.envs")
    self.bad(m + '[codes.c]\npath = "CLONE"\nmachines = ["x"]\n', "codes.c.machines: no machine 'x'")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.variants.v]\nmachines = ["m%x"]\n', "codes.c.variants.v.machines: no machine 'm%x'")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.variants."/v"]\n', "codes.c.variants: name '/v'")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.by."1x".a]\n', "codes.c.by.1x")
    self.bad(m + '[codes.c]\npath = "CLONE"\nneeds = ["ghost"]\n', "codes.c: needs 'ghost', which is not a code")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.variants.v]\nneeds = ["ghost"]\n', "needs 'ghost'")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.on.m]\nneeds = { ghost = "v" }\n', "codes.c: needs 'ghost'")
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.by.x.a]\nneeds = ["ghost"]\n', "codes.c: needs 'ghost'")
    self.bad(m + '[codes.c]\npath = "CLONE"\non = { m = 1 }\n', "codes.c.on.m: expected a table")

  def test_build_system_tables_need_their_build_system(self):
    m = '[machines.m.envs.e]\n'
    self.bad(m + '[codes.c]\npath = "CLONE"\n[codes.c.cmake]\noptions = { A = true }\n',
             'codes.c.cmake: only with build_system = "cmake"')
    self.bad(m + '[codes.c]\npath = "CLONE"\nbuild_system = "cmake"\n[codes.c.variants.v.make]\n',
             'codes.c.variants.v.make: only with build_system = "make"')
    cfg = self.d.config(m + f'[codes.c]\npath = "{self.d.clone}"\nbuild_system = "cmake"\n'
                        '[codes.c.variants.v.cmake]\noptions = { A = true }\n')
    self.assertEqual(cfg.codes["c"]["variants"]["v"]["cmake"], {"options": {"A": True}})

  def test_names_with_slash_and_colon(self):
    cfg = self.d.config(f'[machines.m.envs."gnu/12"]\n[codes.c]\npath = "{self.d.clone}"\n'
                        '[codes.c.variants."feature/x:1"]\n')
    self.assertIn("m%gnu/12", cfg.targets)
    self.assertEqual(cfg.variants("c"), ["default", "feature/x:1"])


class TargetsTest(unittest.TestCase):
  """Machines and their environments: the targets M%E, merged."""

  @classmethod
  def setUpClass(cls):
    cls.tmp = Path(tempfile.mkdtemp(prefix="shipyard-config-")).resolve()
    (cls.tmp / "shipyard.toml").write_text(BASE)
    cls.cfg = Config(cls.tmp / "shipyard.toml")

  @classmethod
  def tearDownClass(cls):
    shutil.rmtree(cls.tmp, ignore_errors=True)

  def test_each_environment_is_a_target(self):
    self.assertEqual(list(self.cfg.targets), ["hpc%gnu", "hpc%cray"])
    self.assertEqual(self.cfg.no_envs, ["bare"])
    self.assertEqual(self.cfg.target_names("hpc"), ["hpc%gnu", "hpc%cray"])
    self.assertEqual(self.cfg.target_names("bare"), [])
    t = self.cfg.targets["hpc%gnu"]
    self.assertEqual((t["_machine"], t["_env"]), ("hpc", "gnu"))
    self.assertNotIn("envs", t)

  def test_env_lines_are_the_environments(self):
    self.assertEqual(self.cfg.targets["hpc%gnu"]["env"], ["module load gcc", "module load cmake"])
    self.assertEqual(self.cfg.targets["hpc%cray"]["env"], ["module load cce"])

  def test_vars_merged_the_environments_win(self):
    self.assertEqual(self.cfg.targets["hpc%gnu"]["vars"],
                     {"arch": "zen3", "gpu": "nvidia", "shared": "env", "compiler": "gcc"})
    self.assertEqual(self.cfg.targets["hpc%cray"]["vars"], {"arch": "zen3", "gpu": "nvidia", "shared": "machine"})
    self.assertEqual(self.cfg.machines["hpc"]["vars"]["shared"], "machine")  # (the machine's own unchanged)

  def test_wrapper_and_jobs_replaced_by_the_environments(self):
    gnu, cray = self.cfg.targets["hpc%gnu"], self.cfg.targets["hpc%cray"]
    self.assertEqual((gnu["wrapper"], gnu["jobs"]), ("outer --", 8))
    self.assertEqual((cray["wrapper"], cray["jobs"]), ("inner --", 4))
    self.assertEqual(gnu["root"], "/scratch/yard")

  def test_flags_the_machines_then_the_environments(self):
    self.assertEqual(self.cfg.targets["hpc%gnu"]["flags"], {"cxx": ["-O2", "-Wall"], "c": ["-g"]})
    self.assertEqual(self.cfg.targets["hpc%cray"]["flags"], {"cxx": ["-O2"], "c": ["-g"]})


class CodeLayersTest(unittest.TestCase):
  """Where a code is built, its variants, and which of its layers apply to a build."""

  @classmethod
  def setUpClass(cls):
    cls.tmp = Path(tempfile.mkdtemp(prefix="shipyard-config-")).resolve()
    clone = cls.tmp / "clone"
    clone.mkdir()
    (cls.tmp / "shipyard.toml").write_text(BASE + textwrap.dedent(f"""\
      [machines.ws]
      [machines.ws.envs.gnu]
      vars = {{ debug = true }}

      [codes.app]
      path = "{clone}"
      build = "make"
      machines = ["hpc"]
      needs = ["lib"]
      tunnel = ["gitlab.example.org"]
      [codes.app.by.gpu.nvidia]
      env = "by-nvidia"
      [codes.app.by.gpu.default]
      env = "by-default"
      [codes.app.by.gpu.unset]
      env = "by-unset"
      [codes.app.on.hpc]
      env = "on-hpc"
      [codes.app.on."hpc%gnu"]
      env = "on-gnu"
      tunnel = []
      [codes.app.variants.debug]
      env = "variant-debug"
      needs = {{ lib = "fast" }}
      tunnel = "all"
      [codes.app.variants.ws-only]
      machines = ["ws"]

      [codes.lib]
      path = "{clone}"
      build = "make"
      envs = ["gnu"]
      [codes.lib.variants.debug]
      [codes.lib.variants.fast]
      [codes.lib.variants.cray]
      envs = ["cray"]
      [codes.lib.on.ws]
      envs = []

      [codes.strict]
      path = "{clone}"
      build = "make"
      [codes.strict.by.arch.zen3]

      [codes.anywhere]
      path = "{clone}"
      build = "make"
      [codes.anywhere.variants.v]
      machines = ["hpc%cray"]
      """))
    cls.cfg = Config(cls.tmp / "shipyard.toml")

  @classmethod
  def tearDownClass(cls):
    shutil.rmtree(cls.tmp, ignore_errors=True)

  def test_variants_default_first(self):
    self.assertEqual(self.cfg.variants("app"), ["default", "debug", "ws-only"])
    self.assertEqual(self.cfg.variants("strict"), ["default"])

  def test_machines_of_a_machine_is_each_of_its_environments(self):
    self.assertEqual(self.cfg.machines_of("app"), ["hpc%gnu", "hpc%cray"])
    self.assertEqual(self.cfg.machines_of("app", "debug"), ["hpc%gnu", "hpc%cray"])

  def test_machines_of_without_machines_is_everywhere(self):
    self.assertEqual(self.cfg.machines_of("strict"), ["hpc%gnu", "hpc%cray", "ws%gnu"])

  def test_machines_of_a_variants_machines_replace_the_codes(self):
    self.assertEqual(self.cfg.machines_of("app", "ws-only"), ["ws%gnu"])
    self.assertEqual(self.cfg.machines_of("anywhere", "v"), ["hpc%cray"])  # (M%E: that one)
    self.assertEqual(self.cfg.machines_of("anywhere", "default[]#abc1234"), ["hpc%gnu", "hpc%cray", "ws%gnu"])

  def test_machines_of_envs_the_most_specific_layer_decides(self):
    self.assertEqual(self.cfg.machines_of("lib"), ["hpc%gnu"])  # (the code's envs)
    self.assertEqual(self.cfg.machines_of("lib", "cray"), ["hpc%cray"])  # (the variant's)
    self.assertEqual(self.cfg.machines_of("lib", "debug"), ["hpc%gnu"])
    self.assertNotIn("ws%gnu", self.cfg.machines_of("lib"))  # (on ws: envs = [], none)

  def test_machines_of_envs_on_m_e_over_on_m_and_the_variant_over_both(self):
    d = ConfigDir(self)
    cfg = d.config(f'[machines.m.envs.a]\n[machines.m.envs.b]\n[machines.w.envs.a]\n[codes.c]\npath = "{d.clone}"\n'
                   'envs = ["a"]\n[codes.c.on.m]\nenvs = []\n[codes.c.on."m%b"]\nenvs = ["b"]\n'
                   '[codes.c.variants.v]\nenvs = ["a", "b"]\n')
    self.assertEqual(cfg.machines_of("c"), ["m%b", "w%a"])  # (m%a: on m none; m%b: on m%b; w%a: the code's)
    self.assertEqual(cfg.machines_of("c", "v"), ["m%a", "m%b", "w%a"])

  def test_check_cell(self):
    self.cfg.check_cell("app", "hpc%gnu", "debug")
    cases = [(("nope", "hpc%gnu", "default"), "No code 'nope'"),
             (("app", "hpc", "default"), "hpc builds in its environments: hpc%gnu, hpc%cray"),
             (("app", "mars", "default"), "No machine 'mars'"),
             (("app", "hpc%gnu", "release"), "app has no variant 'release'"),
             (("app", "ws%gnu", "default"), "app:default is not built on ws%gnu"),
             (("lib", "hpc%cray", "default"), "is not built on hpc%cray"),
             (("app", "hpc%gnu", "debug[]"), "a study's build of a variant")]
    for args, msg in cases:
      with self.subTest(args=args), self.assertRaises(ValueError) as e:
        self.cfg.check_cell(*args)
      self.assertIn(msg, str(e.exception))

  def test_by_layers_choose_by_the_targets_vars(self):
    by = self.cfg.by_layers("app", "hpc%gnu")
    self.assertEqual([(var, val, key) for var, val, key, _ in by], [("gpu", "nvidia", "nvidia")])
    self.assertEqual(by[0][3], {"env": "by-nvidia"})
    self.assertEqual([x[:3] for x in self.cfg.by_layers("app", "ws%gnu")], [("gpu", None, "unset")])

  def test_by_layers_default_for_another_value_and_errors(self):
    d = ConfigDir(self)
    cfg = d.config(BASE + f'[codes.c]\npath = "{d.clone}"\n[codes.c.by.gpu.amd]\n[codes.c.by.gpu.default]\nenv = "d"\n'
                   '[codes.c.by.compiler.gcc]\n[codes.c.by.compiler.default]\n')
    self.assertEqual([x[:3] for x in cfg.by_layers("c", "hpc%gnu")], [("gpu", "nvidia", "default"), ("compiler", "gcc", "gcc")])
    # cray has no var compiler and no unset table: the default table
    self.assertEqual([x[:3] for x in cfg.by_layers("c", "hpc%cray")], [("gpu", "nvidia", "default"), ("compiler", None, "default")])
    with self.assertRaisesRegex(ValueError, r"codes\.strict\.by\.arch: machine ws%gnu has no var arch"):
      self.cfg.by_layers("strict", "ws%gnu")
    self.assertEqual([x[:3] for x in self.cfg.by_layers("strict", "hpc%gnu")], [("arch", "zen3", "zen3")])

  def test_by_layers_value_as_text(self):
    d = ConfigDir(self)
    cfg = d.config(f'[machines.m.envs.e]\nvars = {{ dbg = true, n = 2 }}\n[codes.c]\npath = "{d.clone}"\n'
                   '[codes.c.by.dbg.ON]\nenv = "on"\n[codes.c.by.n.2]\nenv = "two"\n[codes.c.by.n.3]\n')
    self.assertEqual([x[:3] for x in cfg.by_layers("c", "m%e")], [("dbg", "ON", "ON"), ("n", "2", "2")])
    with self.assertRaises(ValueError) as e:
      d.config(f'[machines.m.envs.e]\nvars = {{ n = 4 }}\n[codes.c]\npath = "{d.clone}"\n[codes.c.by.n.2]\n').by_layers("c", "m%e")
    self.assertIn("no table for n = 4", str(e.exception))
    self.assertIn("[codes.c.by.n.default]", str(e.exception))

  def test_layers_least_specific_first(self):
    envs = lambda m, v: [l.get("env") for l in self.cfg.layers("app", m, v)]  # noqa: E731
    self.assertEqual(envs("hpc%gnu", "debug"), [None, "by-nvidia", "on-hpc", "on-gnu", "variant-debug"])
    self.assertEqual(envs("hpc%cray", "default"), [None, "by-nvidia", "on-hpc", None, None])
    self.assertEqual(envs("hpc%gnu", "debug[]#0123abcd"), [None, "by-nvidia", "on-hpc", "on-gnu", "variant-debug"])
    self.assertIs(self.cfg.layers("app", "hpc%gnu", "default")[0], self.cfg.codes["app"])

  def test_layer_names(self):
    self.assertEqual(self.cfg.layer_names("app", "hpc%gnu", "debug"),
                     ["code", "by gpu=nvidia", "on hpc", "on hpc%gnu", "variant debug"])
    self.assertEqual(self.cfg.layer_names("app", "ws%gnu", "default"), ["code", "by gpu unset"])

  def test_layer_info_active_and_inactive(self):
    info, inactive = self.cfg.layer_info("app", "hpc%cray", "debug")
    self.assertEqual([x["table"] for x in info],
                     ["machines.hpc.envs.cray", "codes.app", "codes.app.by.gpu.nvidia", "codes.app.on.hpc",
                      'codes.app.on."hpc%cray"', "codes.app.variants.debug"])
    self.assertFalse(info[3]["empty"])
    self.assertTrue(info[4]["empty"])  # (no on."hpc%cray")
    self.assertEqual({x["table"] for x in inactive},
                     {"codes.app.by.gpu.default", "codes.app.by.gpu.unset", 'codes.app.on."hpc%gnu"',
                      "codes.app.variants.ws-only"})

  def test_needs_same_variant_if_the_code_has_it(self):
    self.assertEqual(self.cfg.needs("app", "hpc%gnu", "default"), {"lib": "default"})
    self.assertEqual(self.cfg.needs("app", "hpc%gnu", "ws-only"), {"lib": "default"})  # (lib has no ws-only)
    self.assertEqual(self.cfg.needs("app", "hpc%gnu", "debug"), {"lib": "fast"})  # (the variant's replace the code's)
    self.assertEqual(self.cfg.needs("strict", "hpc%gnu", "default"), {})

  def test_needs_list_follows_the_variant(self):
    d = ConfigDir(self)
    cfg = d.config(f'[machines.m.envs.e]\n[codes.a]\npath = "{d.clone}"\nneeds = ["b"]\n[codes.a.variants.debug]\n'
                   f'[codes.b]\npath = "{d.clone}"\n[codes.b.variants.debug]\n')
    self.assertEqual(cfg.needs("a", "m%e", "debug"), {"b": "debug"})

  def test_tunnel_the_most_specific_layer(self):
    self.assertEqual(self.cfg.tunnel("app", "hpc%cray", "default"), ["gitlab.example.org"])
    self.assertEqual(self.cfg.tunnel("app", "hpc%gnu", "default"), [])  # (on hpc%gnu: [] switches it off)
    self.assertEqual(self.cfg.tunnel("app", "hpc%gnu", "debug"), "all")
    self.assertEqual(self.cfg.tunnel("lib", "hpc%gnu", "default"), [])

  def test_parse_spec(self):
    self.assertEqual(parse_spec("app@hpc%gnu:debug", self.cfg), ("app", "hpc%gnu", "debug"))
    self.assertEqual(parse_spec("app:debug@hpc%gnu", self.cfg), ("app", "hpc%gnu", "debug"))
    self.assertEqual(parse_spec("app@hpc", self.cfg), ("app", "hpc", None))
    self.assertEqual(parse_spec("@hpc%cray", self.cfg), (None, "hpc%cray", None))

  def test_parse_spec_colons_in_names(self):
    d = ConfigDir(self)
    cfg = d.config(f'[machines.m.envs."gnu:12"]\n[machines.m.envs.gnu]\n[codes.c]\npath = "{d.clone}"\n'
                   '[codes.c.variants."12:debug"]\n[codes.c.variants.debug]\n[codes.d]\npath = "{d.clone}"\n')
    with self.assertRaisesRegex(ValueError, "Write code:variant@machine"):
      parse_spec("c@m%gnu:12:debug", cfg)
    self.assertEqual(parse_spec("c:debug@m%gnu:12", cfg), ("c", "m%gnu:12", "debug"))
    self.assertEqual(parse_spec("d@m%gnu:12", cfg), ("d", "m%gnu:12", None))  # (d has no variant 12)


class TitleTest(unittest.TestCase):
  """A machine's or code's title: the name shown (none: its id), unique per kind and no other's id; find and resolve
  take an id or a title."""

  def setUp(self):
    self.d = ConfigDir(self)

  def config(self, more: str = "") -> Config:
    """local (no title), 3 "Daint GPU" with gnu, code demo, code 7 "QUDA"; and more."""
    return self.d.config(textwrap.dedent(f"""\
      [machines.local]
      [machines.local.envs.default]
      [machines.3]
      title = "Daint GPU"
      [machines.3.envs.gnu]
      [codes.demo]
      path = "{self.d.clone}"
      [codes.7]
      title = "QUDA"
      path = "{self.d.clone}"
      """) + more)

  def bad(self, more: str, *expect: str):
    with self.assertRaises(ValueError) as e:
      self.config(more)
    for x in expect:
      self.assertIn(x, str(e.exception))

  def test_no_title_is_the_id(self):
    cfg = self.config()
    self.assertEqual(cfg.title("machines", "local"), "local")
    self.assertEqual(cfg.title("machines", "3"), "Daint GPU")
    self.assertEqual(cfg.title("codes", "gone"), "gone")  # (no longer configured)
    self.assertEqual(cfg.titles(), {"machines": {"local": "local", "3": "Daint GPU"}, "codes": {"demo": "demo", "7": "QUDA"}})
    self.assertEqual(cfg.target_title("3%gnu"), "Daint GPU%gnu")

  def test_unique_per_kind_and_no_others_id(self):
    self.bad('[machines.box1]\ntitle = "Box"\n[machines.box2]\ntitle = "box"\n',
             'machines.box2.title: "box" is also the title of machine box1 (titles are unique)')
    self.bad('[machines.m]\ntitle = "LOCAL"\n', 'machines.m.title: "LOCAL" is the id of machine local')
    self.bad(f'[codes.c]\npath = "{self.d.clone}"\ntitle = "quda"\n', 'codes.c.title: "quda" is also the title of code 7')
    cfg = self.config('[machines.m]\ntitle = "m"\n[machines.daint]\ntitle = "QUDA"\n')  # (its own id; a code's title)
    self.assertEqual(cfg.title("machines", "daint"), "QUDA")

  def test_what_a_title_is(self):
    for v in ('""', '" x"', '"a\\nb"', '"a\\tb"', f'"{"x" * 81}"', "3"):
      self.bad(f"[machines.m]\ntitle = {v}\n", "machines.m.title: expected one line of text")
    self.config(f'[machines.m]\ntitle = "{"x" * 80}"\n')
    self.bad('[codes.demo.on.local]\ntitle = "x"\n', "codes.demo.on.local: unknown key(s) title")
    self.bad('[codes.demo.variants.v]\ntitle = "x"\n', "codes.demo.variants.v: unknown key(s) title")
    self.bad('[machines.local.envs.e]\ntitle = "x"\n', "machines.local.envs.e: unknown key(s) title")

  def test_find_and_resolve(self):
    cfg = self.config()
    for word, id in (("3", "3"), ("Daint GPU", "3"), ("daint gpu", "3"), ("LOCAL", "local"), ("quda", "7")):
      self.assertEqual(cfg.find("machines" if id != "7" else "codes", word), id)
    self.assertIsNone(cfg.find("machines", "nosuch"))
    with self.assertRaises(ValueError) as e:
      cfg.resolve("machines", "nosuch")
    self.assertEqual(str(e.exception), "No machine 'nosuch' (known: local, Daint GPU (3))")
    self.assertEqual(cfg.resolve("codes", "QUDA"), "7")
    self.assertEqual(cfg.resolve_target("Daint GPU%gnu"), "3%gnu")
    self.assertEqual(cfg.resolve_target("daint gpu"), "3")
    self.assertIsNone(cfg.find_target("Daint GPU%nosuch"))
    with self.assertRaises(ValueError) as e:
      cfg.resolve_target("Daint GPU%nosuch")
    self.assertIn("known: local, Daint GPU (3), local%default, Daint GPU%gnu (3%gnu)", str(e.exception))

  def test_exact_id_first(self):
    cfg = self.config('[machines.Box]\n[machines.box]\n')  # (ids that differ only in case: allowed, as before)
    self.assertEqual(cfg.find("machines", "Box"), "Box")
    self.assertEqual(cfg.find("machines", "box"), "box")
    self.assertIsNone(cfg.find("machines", "BOX"))  # (two match without case: neither)

  def test_a_title_where_a_file_needs_the_id(self):
    cfg = self.config()
    self.assertEqual(cfg.unknown("codes", "QUDA"), ' (that is the title of code 7: files name it by its id, "7")')
    self.assertEqual(cfg.unknown("machines", "daint gpu%gnu"), ' (that is the title of machine 3: files name it by its id, "3")')
    self.assertEqual(cfg.unknown("codes", "nosuch"), "")
    self.bad(f'[codes.c]\npath = "{self.d.clone}"\nmachines = ["Daint GPU"]\n',
             "codes.c.machines: no machine 'Daint GPU' (that is the title of machine 3: files name it by its id, \"3\")")
    self.bad(f'[codes.c]\npath = "{self.d.clone}"\nneeds = ["QUDA"]\n', "needs 'QUDA', which is not a code (that is the title of code 7")
    self.bad('[codes.demo.on."Daint GPU%gnu"]\n', "that is the title of machine 3")

  def test_numbered_files_load_after_the_named_ones_in_order(self):
    for n in ("10", "2", "zz"):
      self.d.write(f"machines/{n}.toml", f"[machines.{n}]\n[machines.{n}.envs.e]\n")
    self.assertEqual(list(self.d.config().machines), ["zz", "2", "10"])
    self.assertEqual(list(self.d.config().targets), ["zz%e", "2%e", "10%e"])


class HelpersTest(unittest.TestCase):
  """The values of vars and placeholders."""

  def test_text_of(self):
    self.assertEqual(text_of(True), "ON")
    self.assertEqual(text_of(False), "OFF")
    self.assertEqual(text_of(["a", 1, True]), "a 1 ON")
    self.assertEqual(text_of(2.5), "2.5")

  def test_as_lines(self):
    self.assertEqual(as_lines(None), [])
    self.assertEqual(as_lines(""), [])
    self.assertEqual(as_lines("a\nb\n"), ["a", "b"])
    self.assertEqual(as_lines(["a\nb", "c"]), ["a", "b", "c"])

  def test_elements_of(self):
    self.assertEqual(elements_of(["a", "", "b"]), ["a", "b"])
    self.assertEqual(elements_of(""), [])
    self.assertEqual(elements_of([]), [])
    self.assertEqual(elements_of(3), ["3"])

  def test_patterns(self):
    lists = {"arch": ["AMPERE80", "ZEN3"], "none": []}
    self.assertEqual(expand_patterns("x {arch|-DK_*=ON} y", lists, "w"), "x -DK_AMPERE80=ON -DK_ZEN3=ON y")
    self.assertEqual(expand_patterns("{none|-D*} {unset|-D*}", lists, "w"), " ")
    self.assertEqual(expand_patterns("${arch|x*}", lists, "w"), "${arch|x*}")  # (a shell variable)
    with self.assertRaisesRegex(ValueError, "w: {arch|-D}: the pattern needs a \\*"):
      expand_patterns("{arch|-D}", lists, "w")

  def test_substitute(self):
    vals = {"src": "/s", "quda.prefix": "/q"}
    self.assertEqual(substitute("cd {src} && ls {quda.prefix} ${HOME} {", vals, "w"), "cd /s && ls /q ${HOME} {")
    with self.assertRaises(ValueError) as e:
      substitute("{nope}", vals, "codes.c build")
    self.assertIn("codes.c build: unknown placeholder {nope}", str(e.exception))
    self.assertIn("known: quda.prefix, src", str(e.exception))
    self.assertEqual(substitute("{a|-*} {src}", vals, "w", {"a": ["1", "2"]}), "-1 -2 /s")

  def test_toml_name(self):
    self.assertEqual(toml_name("gnu-12_x"), "gnu-12_x")
    self.assertEqual(toml_name("hpc%gnu"), '"hpc%gnu"')
    self.assertEqual(toml_name("feature/x"), '"feature/x"')

  def test_run_table(self):
    self.assertEqual(run_table({"scheduler": "none", "launch": "mpirun", "env": ["x"]}),
                     {"launcher": "shell", "srun": "mpirun", "env": ["x"]})
    self.assertEqual(run_table({"scheduler": "slurm"}), {"launcher": "slurm"})
    self.assertEqual(run_table(None), {})
    r = {"scheduler": "slurm"}
    run_table(r)
    self.assertEqual(r, {"scheduler": "slurm"})  # (a copy)


class MergeTest(unittest.TestCase):
  """How the layers add up in a build (Yard.render on the configuration): env lines add up, vars are merged,
  commands and the wrapper replaced."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    cls.addClassCleanup(cls.sb.close)
    clone = cls.sb.code
    cls.sb.write("machines/hpc.toml", BASE)
    cls.sb.write("codes/app.toml", f"""\
      [codes.app]
      path = "{clone}"
      machines = ["hpc"]
      env = ["code-line {{arch}}", "module load gcc"]
      configure = "cfg-code"
      build = "build-code {{opt}} {{shared}} {{lib.prefix}}"
      vars = {{ opt = "-O1", shared = "code", flags = ["-a", "-b"] }}
      needs = ["lib"]
      requires_env = ["A"]
      [codes.app.by.gpu.nvidia]
      env = "by-line"
      vars = {{ opt = "-O2" }}
      requires_env = ["B", "A"]
      [codes.app.on.hpc]
      env = "on-line"
      wrapper = "code-wrap --"
      [codes.app.on."hpc%gnu"]
      env = "on-gnu-line"
      [codes.app.variants.debug]
      env = "variant-line"
      build = "build-debug {{opt}} {{flags}}"
      vars = {{ opt = "-O0" }}
      [codes.app.variants.bad]
      build = "make {{no_such_thing}}"
      [codes.app.variants.hide]
      vars = {{ src = "x" }}

      [codes.lib]
      path = "{clone}"
      build = "make"
      env = "lib-line"
      """)
    ctx = cls.sb.patched_env()  # (the sandbox's HOME while the class runs: Yard makes ~/.ssh)
    ctx.__enter__()
    cls.addClassCleanup(ctx.__exit__, None, None, None)
    cls.y = cls.sb.yard()
    cls.addClassCleanup(cls.y.db.close)

  def env_lines(self, r):
    body = r["env_sh"].split("\n")
    return [l for l in body if l and not l.startswith("#") and not l.startswith("export SHIPYARD_")]

  def test_env_lines_add_up_least_specific_first(self):
    r = self.y.render("app", "hpc%gnu", "debug")
    # the environment's, the code it needs, then code, by, on M, on M%E, variant; a line twice: once, first
    self.assertEqual(self.env_lines(r), ["module load gcc", "module load cmake", "lib-line", "code-line zen3", "by-line",
                                         "on-line", "on-gnu-line", "variant-line"])
    r = self.y.render("app", "hpc%cray", "default")
    self.assertEqual(self.env_lines(r), ["module load cce", "lib-line", "code-line zen3", "module load gcc", "by-line",
                                         "on-line"])

  def test_vars_merged_the_most_specific_wins(self):
    gnu = self.y.render("app", "hpc%gnu", "default")
    self.assertEqual(gnu["values"]["opt"], "-O2")  # (by over code)
    self.assertEqual(gnu["values"]["shared"], "code")  # (code over environment over machine)
    self.assertEqual(gnu["values"]["compiler"], "gcc")  # (the environment's)
    self.assertEqual(gnu["values"]["arch"], "zen3")  # (the machine's)
    self.assertEqual(self.y.render("app", "hpc%gnu", "debug")["values"]["opt"], "-O0")  # (variant over by)
    self.assertEqual(gnu["var_src"]["compiler"], "environment gnu of machine hpc")
    self.assertEqual(gnu["var_src"]["arch"], "machine hpc")
    self.assertEqual(gnu["var_src"]["opt"], "code app, by gpu=nvidia")

  def test_commands_replaced_by_the_more_specific_layer(self):
    r = self.y.render("app", "hpc%gnu", "default")
    prefix = r["values"]["lib.prefix"]
    self.assertIn(f"build-code -O2 code {prefix}", r["build_sh"])
    self.assertIn("cfg-code", r["configure_sh"])
    d = self.y.render("app", "hpc%gnu", "debug")
    self.assertIn("build-debug -O0 -a -b", d["build_sh"])  # (a list: its elements separated by spaces)
    self.assertNotIn("build-code", d["build_sh"])
    self.assertIn("cfg-code", d["configure_sh"])  # (the variant has no configure: the code's)

  def test_wrapper_replaced(self):
    self.assertEqual(self.y.render("app", "hpc%gnu", "default")["wrapper"], "code-wrap --")  # (on hpc over the machine's)
    self.assertEqual(self.y.render("lib", "hpc%cray", "default")["wrapper"], "inner --")  # (the environment's)
    self.assertEqual(self.y.render("lib", "hpc%gnu", "default")["wrapper"], "outer --")  # (the machine's)

  def test_requires_env_adds_up_once(self):
    self.assertEqual(self.y.render("app", "hpc%gnu", "default")["requires_env"], ["A", "B"])

  def test_layer_names_and_needs_of_the_build(self):
    r = self.y.render("app", "hpc%gnu", "debug")
    self.assertEqual(r["layers"], ["code", "by gpu=nvidia", "on hpc", "on hpc%gnu", "variant debug"])
    self.assertEqual(r["needs"], {"lib": "default"})
    self.assertEqual(r["values"]["env"], "gnu")
    self.assertEqual(r["values"]["machine"], "hpc")
    self.assertEqual(r["values"]["jobs"], "8")
    self.assertEqual(self.y.render("app", "hpc%cray", "default")["values"]["jobs"], "4")

  def test_unknown_placeholder_and_hidden_builtin_are_errors(self):
    with self.assertRaisesRegex(ValueError, r"unknown placeholder \{no_such_thing\}"):
      self.y.render("app", "hpc%gnu", "bad")
    with self.assertRaisesRegex(ValueError, r"vars.src would hide the built-in \{src\}"):
      self.y.render("app", "hpc%gnu", "hide")


if __name__ == "__main__":
  unittest.main()
