"""The command line end to end (shipyard … in a sandbox): status before and after a build, update and its log,
builds, show, explain, an update again (nothing changed; a change not committed), a failing build (broken code, broken CMakeLists), cancel, the study commands (list, plan,
try, status, results, log, cancel, reset), the errors (exit 2) of unknown codes, machines, studies, specs, and
machines and codes by their titles."""

from __future__ import annotations
import contextlib
import csv
import io
import os
import re
import shutil
import sqlite3
import subprocess
import time
import unittest
from pathlib import Path

from tests.support import Sandbox, git

BUILD_RE = re.compile(r"^\s*(\d+)\s+(\w+)\s+(\w+)\s+(\S+)", re.M)  # (shipyard builds: id, state, kind, code@target:variant)


def status_cells(out: str) -> dict:
  """shipyard status (by code) as {code: {target: the rest of its line}}."""
  cells, code = {}, None
  for line in out.splitlines():
    if line and not line.startswith(" "):
      code = line.split()[0]
      cells[code] = {}
    elif line.startswith("  ") and code:
      target, _, rest = line.strip().partition(" ")
      cells[code][target] = rest.strip()
  return cells


def builds_of(sb: Sandbox, n=50) -> dict:
  """shipyard builds as {id: (state, kind, name)}."""
  return {int(i): (st, kind, name) for i, st, kind, name in BUILD_RE.findall(sb.cli("builds", "-n", n).stdout)}


def head(path: Path) -> str:
  return subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True, check=True).stdout.strip()


def add_code(sb: Sandbox, name: str, files: dict | None = None) -> Path:
  """A code NAME: a copy of the demo repository (files changed and committed), on machine local."""
  d = sb.tmp / name
  shutil.copytree(sb.code, d)
  if files:
    for rel, text in files.items():
      (d / rel).write_text(text)
    git("commit", "-qam", f"{name}: changed", cwd=d)
  sb.write(f"codes/{name}.toml", f"""\
    [codes.{name}]
    path = "{d}"
    machines = ["local"]
    build_system = "cmake"
    """)
  return d


def wait_no_process_of(sb: Sandbox, timeout=60):
  """Until no process has the sandbox's state directory on its command line (a shipyard drive in the background)."""
  key = str(sb.state).encode()

  def none():
    for p in Path("/proc").iterdir():
      if p.name.isdigit() and p.name != str(os.getpid()):
        try:
          if key in (p / "cmdline").read_bytes():
            return False
        except OSError:
          pass
    return True
  sb.wait_for(none, timeout, msg="a shipyard process of the sandbox still runs")


def procs_in(path: Path) -> list:
  """Pids of processes (of this user) whose working directory is under path (a build's commands)."""
  found = []
  for p in Path("/proc").iterdir():
    if p.name.isdigit():
      try:
        cwd = os.readlink(p / "cwd")
      except OSError:
        continue
      if cwd == str(path) or cwd.startswith(str(path) + "/"):
        found.append(int(p.name))
  return found


class CliErrorsTest(unittest.TestCase):
  """Unknown codes, machines, variants, studies and bad specs: a message on stderr and exit 2 (nothing built)."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def fails(self, *args, code=2, own=True) -> str:
    """shipyard ARGS fails with exit code; own: its message is shipyard's (not argparse's usage)."""
    r = self.sb.cli(*args, check=False)
    self.assertEqual(r.returncode, code, f"{args}: {r.stdout}\n{r.stderr}")
    if own and code == 2:
      self.assertTrue(r.stderr.startswith("shipyard: "), r.stderr)
    return r.stderr

  def test_unknown_code_machine_variant(self):
    for cmd in ("update", "show", "explain"):
      with self.subTest(cmd=cmd):
        err = self.fails(cmd, "nope@local")
        self.assertIn("No code 'nope'", err)
        self.assertIn("known: demo", err)
        err = self.fails(cmd, "demo@nowhere")
        self.assertIn("No machine 'nowhere'", err)
        self.assertIn("local%default", err)
        err = self.fails(cmd, "demo@local:novar")
        self.assertIn("no variant 'novar'", err)
    self.assertEqual(builds_of(self.sb), {}, "a failed request queued builds")

  def test_bad_spec(self):
    err = self.fails("update", "a b@!!")
    self.assertIn("Not code@machine:variant", err)

  def test_log_and_cancel_without_builds(self):
    for cmd in ("log", "errors", "warnings"):
      self.assertIn("No builds yet", self.fails(cmd))
    self.assertIn("No build 99", self.fails("log", "99"))
    self.assertIn("No build of", self.fails("log", "demo@local%default"))
    self.assertIn("No build of demo@local", self.fails("log", "demo@local"))
    self.assertIn("No build 99", self.fails("cancel", "99"))

  def test_unknown_study(self):
    for args in (("study", "plan", "nope"), ("study", "status", "nope"), ("study", "results", "nope"),
                 ("study", "collect", "nope", "--point", "step=demo_n=1", "--on", "local")):
      with self.subTest(args=args):
        err = self.fails(*args)
        self.assertIn("'nope'", err)
        self.assertIn("demo", err)  # (the studies there are)

  def test_study_with_unknown_target(self):
    self.sb.add_study("badtarget", """\
      name = "badtarget"
      code = "demo"
      targets = ["nowhere"]
      script = "job.sh"
      [axes]
      n = [1]
      """)
    self.addCleanup(shutil.rmtree, self.sb.studies / "badtarget")
    self.assertIn("no machine 'nowhere'", self.fails("study", "plan", "badtarget"))
    out = self.sb.cli("study", "list").stdout  # (the others listed still, this one with its problem)
    self.assertRegex(out, r"(?m)^badtarget: .*no machine 'nowhere'")
    self.assertRegex(out, r"(?m)^demo\s+demo on local%default")

  def test_collect_needs_valid_values(self):
    base = ("study", "collect", "demo", "--on", "local%default")
    r = self.sb.cli(*base, "--values", "bad", check=False)
    self.assertNotEqual(r.returncode, 0)  # (exit 1 today, its own message: not pinned)
    self.assertIn("NAME=VALUE", r.stderr)
    self.assertIn("no data point n=1", self.fails(*base, "--point", "n=1"))  # (its name: step=demo_n=1)
    self.assertEqual(builds_of(self.sb), {})

  def test_unknown_attempt(self):
    self.assertIn("no attempt of step=demo_n=9", self.fails("study", "log", "demo", "step=demo_n=9"))
    self.assertIn("no attempt of step=demo_n=1", self.fails("study", "reset", "demo", "step=demo_n=1"))


class CliStudyCopyTest(unittest.TestCase):
  """shipyard study copy: the new id, what it took; by the original's title; an id taken: exit 2, nothing written."""

  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)

  def test_copy(self):
    toml = self.sb.studies / "demo" / "study.toml"
    toml.write_text(toml.read_text().replace('code = "demo"', 'title = "Demo"\ncommit = "pin"\ncode = "demo"'))
    out = self.sb.cli("study", "copy", "demo").stdout
    self.assertEqual(out.splitlines()[:2], [f"demo (Demo) copied to 1: {self.sb.studies / '1'}", "  settings of v2: study.toml"])  # (v2: converted to data points at the start; its job script now its step's script)
    self.assertNotIn("pinned:", out)  # (not submitted yet: none)
    self.assertIn('title = "Demo (copy)"', (self.sb.studies / "1" / "study.toml").read_text())
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db, db:
      db.execute("INSERT INTO studies (name, pins) VALUES ('demo', ?)", ('{"demo:default": "%s"}' % ("a" * 40),))
    out = self.sb.cli("study", "copy", "Demo", "--id", "x", "--title", "Mine").stdout
    self.assertTrue(out.startswith("demo (Demo) copied to x: "), out)
    self.assertIn("\n  pinned: demo:default aaaaaaaaaaaa\n", out)
    r = self.sb.cli("study", "copy", "demo", "--id", "x", check=False)
    self.assertEqual((r.returncode, r.stderr.strip()), (2, "shipyard: id x is taken: a study has it"))
    self.assertEqual(sorted(p.name for p in self.sb.studies.iterdir()), ["1", "demo", "x"])
    self.assertRegex(self.sb.cli("study", "list").stdout, r"(?m)^x\s+Mine: demo on local%default")


class CliMachineTestTest(unittest.TestCase):
  """shipyard machine test: the machines named (or --all) with their saved settings, a block each as it ends; one not
  connected not tested; exit 1 when one failed or was not tested; neither names nor --all: exit 2."""

  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)

  def test_machine_test(self):
    r = self.sb.cli("machine", "test", check=False)
    self.assertEqual(r.returncode, 2)
    self.assertIn("Name them (their ids or titles), or --all", r.stderr)
    out = self.sb.cli("machine", "test", "local").stdout
    self.assertRegex(out, r"^local  ✓ \(\d+s\)\n  ✓ ssh, the root and git: root /")
    self.assertIn("\n  ✓ environment default\n", out)
    self.sb.write("machines/bad.toml", f'[machines.bad]\ntitle = "Bad one"\nroot = "{self.sb.tmp / "bad"}"\n[machines.bad.envs.e]\nenv = "return 3"\n')
    self.sb.write("machines/far.toml", '[machines.far]\nhost = "far.invalid"\nroot = "/x"\n[machines.far.envs.e]\n')
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db, db:
      db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('disconnected:far', '1')")
    r = self.sb.cli("machine", "test", "--all", check=False)
    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
    self.assertRegex(r.stdout, r"(?m)^far  not tested: not connected: far is disconnected")
    self.assertRegex(r.stdout, r"(?m)^Bad one \[bad\]  ✗ \(\d+s\)\n  ✓ ssh, the root and git: .*\n  ✗ environment e: env: loading failed \(exit code 3\)\n(?!      )")
    self.assertRegex(r.stdout, r"(?m)^local  ✓")
    with contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db:
      self.assertEqual(sorted(db.execute("SELECT machine, ok FROM machine_tests")), [("bad", 0), ("local", 1)])  # (kept: the page's status)


class CliBuildTest(unittest.TestCase):
  """One update of demo@local, and what status, builds, log, show and explain say before and after it."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox()
    try:
      cls.before = {k: sb.cli("status", *a).stdout for k, a in
                    (("all", ()), ("never", ("--never",)), ("failed", ("--failed",)), ("by", ("--by", "machine")))}
      cls.update = sb.cli("update", "demo@local")
      cls.bid = int(re.match(r"update (\d+): ", cls.update.stdout).group(1))
    except BaseException:
      sb.close()
      raise

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def test_status_before_build(self):
    cells = status_cells(self.before["all"])
    self.assertEqual(list(cells), ["demo"])
    self.assertTrue(cells["demo"]["local%default"].startswith("never built"), cells)
    self.assertIn(head(self.sb.code)[:10], self.before["all"].splitlines()[0])  # (the clone's commit)
    self.assertIn("never built", status_cells(self.before["never"])["demo"]["local%default"])
    self.assertEqual(self.before["failed"].strip(), "Nothing matches.")
    by = self.before["by"].splitlines()
    self.assertEqual(by[0], "local%default")
    self.assertRegex(by[1], r"^\s+demo\s+never built")

  def test_update_runs_every_step_and_installs(self):
    out = self.update.stdout
    self.assertEqual(out.splitlines()[0], f"update {self.bid}: demo@local%default:default (queued)")
    steps = re.findall(r"(?m)\[shipyard\] (configure|build|install)(?= \(|$)", out)
    self.assertEqual(steps, ["configure", "build", "install"])
    self.assertIn("Built target demo", out)
    self.assertEqual(out.strip().splitlines()[-1], f"--- update {self.bid}: demo@local%default:default done")
    prog = self.sb.root / "envs/default/install/demo/default/bin/demo"
    r = subprocess.run([prog, "--n", "4"], capture_output=True, text=True, cwd=self.sb.tmp, check=True)
    self.assertIn("time: 2.000", r.stdout)

  def test_status_after_build(self):
    out = self.sb.cli("status").stdout
    line = status_cells(out)["demo"]["local%default"]
    self.assertTrue(line.startswith("up to date"), line)
    self.assertIn(f"{head(self.sb.code)[:10]} on main", line)
    self.assertIn(f"build {self.bid}", line)
    self.assertEqual(self.sb.cli("status", "--never").stdout.strip(), "Nothing matches.")
    self.assertEqual(self.sb.cli("status", "--stale").stdout.strip(), "Nothing matches.")
    self.assertIn("demo", status_cells(self.sb.cli("status", "demo@local").stdout))  # (a filter: its machine, no env)
    self.assertIn("demo", status_cells(self.sb.cli("status", "@*%default").stdout))
    self.assertEqual(self.sb.cli("status", "@other").stdout.strip(), "Nothing matches.")

  def test_builds_lists_the_update(self):
    out = self.sb.cli("builds").stdout
    self.assertEqual(builds_of(self.sb), {self.bid: ("done", "update", "demo@local%default:default")})
    self.assertIn(f"{head(self.sb.code)[:10]} on main", out)

  def test_log_by_id_spec_and_last(self):
    by_id = self.sb.cli("log", self.bid).stdout
    self.assertIn("[shipyard] configure (first time in this build directory)", by_id)
    self.assertIn("Built target demo", by_id)
    self.assertEqual(by_id.strip().splitlines()[-1], f"--- update {self.bid}: demo@local%default:default done")
    self.assertEqual(self.sb.cli("log").stdout, by_id)  # (the last build)
    self.assertEqual(self.sb.cli("log", "demo@local%default").stdout, by_id)
    self.assertEqual(self.sb.cli("log", "demo@local").stdout, by_id)  # (its machine, no env: the env it has)

  def test_errors_and_warnings_of_the_machine_without_env(self):
    for cmd in ("errors", "warnings"):
      with self.subTest(cmd=cmd):
        out = self.sb.cli(cmd, "demo@local").stdout
        self.assertEqual(out, self.sb.cli(cmd, "demo@local%default").stdout)
        self.assertRegex(out, rf"(?m)^--- update {self.bid}: demo@local%default:default: ")

  def test_log_phase(self):
    conf = self.sb.cli("log", self.bid, "-p", "configure").stdout
    self.assertIn("Configuring done", conf)
    self.assertNotIn("Built target demo", conf)
    self.assertNotIn("[shipyard] install", conf)
    build = self.sb.cli("log", self.bid, "-p", "build").stdout
    self.assertIn("Built target demo", build)
    self.assertNotIn("Configuring done", build)
    self.assertNotIn("Installing:", build)
    inst = self.sb.cli("log", self.bid, "-p", "install").stdout
    self.assertIn("bin/demo", inst)
    self.assertNotIn("Built target demo", inst)

  def test_show(self):
    out = self.sb.cli("show", "demo@local").stdout
    self.assertTrue(out.startswith("### demo@local%default:default"), out[:200])
    for part in ("# env.sh", "# configure.sh", "# build.sh"):
      self.assertIn(part, out)
    conf = out.split("# configure.sh", 1)[1].split("# build.sh", 1)[0]
    self.assertIn("-DCMAKE_BUILD_TYPE=Release", conf)  # (build_type of the code)
    self.assertIn(f"-DCMAKE_INSTALL_PREFIX={self.sb.root}/envs/default/install/demo/default", conf)
    self.assertIn(f"cmake --build {self.sb.root}/envs/default/build/demo/default -j 2", out)  # (jobs = 2 of the machine)
    self.assertEqual(self.sb.cli("show", "demo").stdout.count("### "), 1)  # (parts left out: every machine of it)

  def test_explain(self):
    full = self.sb.cli("explain", "demo@local").stdout
    self.assertTrue(full.startswith("### demo@local%default:default\nbuild system: cmake"), full[:200])
    for section in ("configure", "build", "install"):
      self.assertRegex(full, rf"(?m)^{section}: generated \(build system cmake\)")
    self.assertRegex(full, r"(?m)^\s+build_type\s+= Release$")
    self.assertRegex(full, r"(?m)^\s+-DCMAKE_BUILD_TYPE\b.*\bbuild_type\b.*\bcode demo\b")  # (where it comes from)
    only = self.sb.cli("explain", "demo@local", "-c", "configure").stdout
    self.assertRegex(only, r"(?m)^configure: generated")
    self.assertNotRegex(only, r"(?m)^(build|install): ")


class CliMachineOfSeveralEnvsTest(unittest.TestCase):
  """log, errors, warnings of code@machine where the machine has two environments: the one it was built in, or
  (built in both) an error naming them."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox(study=False)
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      [machines.local.envs.default]
      [machines.local.envs.other]
      """)

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def add_build(self, target) -> int:
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        t = time.time()
        return y.x("INSERT INTO builds (code, machine, variant, state, kind, queued, finished) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   ("demo", target, "default", "failed", "build", t - 5, t))[0]  # (kind build: an update)
      finally:
        y.db.close()

  def test_the_env_built_in_then_both(self):
    bid = self.add_build("local%other")
    for cmd in ("log", "errors", "warnings"):
      with self.subTest(cmd=cmd):
        out = self.sb.cli(cmd, "demo@local").stdout
        self.assertRegex(out, rf"(?m)^(--- )?update {bid}: demo@local%other:default\b")  # (that build)
    self.add_build("local%default")
    r = self.sb.cli("log", "demo@local", check=False)
    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
    self.assertIn("demo@local: built in local%default and local%other", r.stderr)


class CliTitlesTest(unittest.TestCase):
  """Machine local titled 'Box', code demo titled 'Demo app': specs and options take the id or the title, output
  names them by title (a spec part by its id where a spec cannot have the title)."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox()
    sb.set_title("machines", "local", "Box")
    sb.set_title("codes", "demo", "Demo app")

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def test_show_by_id_or_title(self):
    for spec in ("demo@Box", "Demo app@local", "demo app@box%default", "demo@local"):
      with self.subTest(spec=spec):
        self.assertRegex(self.sb.cli("show", spec).stdout, r"^### demo@Box%default:default(  \(root not resolved yet[^)]*\))?\n", spec)

  def test_explain_by_title(self):
    out = self.sb.cli("explain", "demo@Box").stdout
    self.assertTrue(out.startswith("### demo@Box%default:default\n"), out[:200])
    self.assertIn("machine Box, environment default", out)

  def test_status_by_title(self):
    out = self.sb.cli("status", "@Box").stdout
    self.assertRegex(out, r"(?m)^Demo app \[demo\]")
    self.assertRegex(out, r"(?m)^  Box%default \[local%default\] ")
    self.assertEqual(out, self.sb.cli("status", "Demo*@local").stdout)
    self.assertEqual(self.sb.cli("status", "@nosuch").stdout.strip(), "Nothing matches.")

  def test_unknown_names_list_titles(self):
    r = self.sb.cli("update", "nosuch@Box", check=False)
    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
    self.assertIn("No code 'nosuch' (known: Demo app (demo))", r.stderr)
    r = self.sb.cli("show", "demo@nosuch", check=False)
    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
    self.assertIn("known: Box (local), Box%default (local%default)", r.stderr)
    r = self.sb.cli("show", "demo@Box%nosuch", check=False)  # (the machine's title is taken: no hint that it is one)
    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
    self.assertIn("No machine 'Box%nosuch' (known: Box (local), Box%default (local%default))", r.stderr)
    self.assertNotIn("title of", r.stderr)

  def test_a_build_by_title(self):
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        t = time.time()
        bid = y.x("INSERT INTO builds (code, machine, variant, state, kind, queued, finished) VALUES (?, ?, ?, ?, ?, ?, ?)",
                  ("demo", "local%default", "default", "failed", "build", t - 5, t))[0]
      finally:
        y.db.close()
    self.assertEqual(builds_of(self.sb)[bid], ("failed", "update", "demo@Box%default:default"))
    out = self.sb.cli("log", "Demo app@Box").stdout
    self.assertRegex(out, rf"(?m)^--- update {bid}: demo@Box%default:default failed$")
    name = builds_of(self.sb)[bid][2]  # (a spec printed pastes back)
    self.assertIn(f"update {bid}: {name}", self.sb.cli("warnings", name).stdout)

  def test_options_take_a_title(self):
    self.assertIn("0 attempts cancelled", self.sb.cli("study", "cancel", "demo", "--on", "Box").stdout)
    r = self.sb.cli("study", "cancel", "demo", "--on", "nosuch", check=False)
    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
    self.assertIn("No machine 'nosuch' (known: Box (local)", r.stderr)
    self.assertIn("on Box [local]", self.sb.cli("prune", "Box", "-y").stdout)
    # (study verify: the exit status 1, not verified yet)
    for on in ("Box", "local", "box%default"):
      r = self.sb.cli("study", "verify", "demo", "--show", "--on", on, check=False)
      self.assertEqual((r.returncode, r.stderr), (1, ""), on)
      self.assertRegex(r.stdout, r"^not verified\s+Box%default \[local%default\]  Demo app:default \[demo:default\]  step demo\n$")
    r = self.sb.cli("study", "verify", "demo", "--on", "nosuch", check=False)
    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
    self.assertIn("No machine 'nosuch' (known: Box (local)", r.stderr)
    self.assertRegex(self.sb.cli("study", "list").stdout, r"(?m)^demo\s+Demo app \[demo\] on Box%default \[local%default\]")


class CliFailureTest(unittest.TestCase):
  """A code that builds, then a commit that breaks it: stale, then a failed update (exit 1) and what status, builds,
  log and errors say; a code whose CMakeLists stops its configure; a queued build cancelled."""

  BROKEN = "int main() { this is not C++; }\n"

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox(study=False)
    try:
      cls.other = add_code(sb, "other")
      cls.first = sb.cli("update", "other@local")
      cls.ok_sha = head(cls.other)
      (cls.other / "main.cpp").write_text(cls.BROKEN)
      git("commit", "-qam", "broken", cwd=cls.other)
      cls.stale = sb.cli("status", "--stale").stdout
      cls.failed = sb.cli("update", "other@local", check=False)
      cls.bad = add_code(sb, "badcmake", {"CMakeLists.txt": "cmake_minimum_required(VERSION 3.16)\nproject(bad CXX)\n"
                                                             "message(FATAL_ERROR \"deliberately broken\")\n"})
      cls.badrun = sb.cli("update", "badcmake@local", check=False)
    except BaseException:
      sb.close()
      raise

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def ids(self, r):
    return [int(i) for i in re.findall(r"(?m)^update (\d+): ", r.stdout)]

  def test_commit_makes_it_stale(self):
    self.assertEqual(self.first.returncode, 0)
    cells = status_cells(self.stale)
    self.assertEqual(list(cells), ["other"])  # (demo, never built, is not stale)
    line = cells["other"]["local%default"]
    self.assertTrue(line.startswith("stale"), line)
    self.assertIn("(code changed)", line)
    self.assertIn(self.ok_sha[:10], line)  # (what is built there still)

  def test_failed_update_exits_1_with_the_compiler_error(self):
    r, bid = self.failed, self.ids(self.failed)[0]
    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
    self.assertIn("error", r.stdout)
    self.assertIn("main.cpp:1:", r.stdout)
    self.assertRegex(r.stdout.strip().splitlines()[-1], rf"^--- update {bid}: other@local%default:default failed \(.+\)$")
    self.assertNotIn("[shipyard] install", r.stdout)  # (it stops at the failed step)

  def test_status_and_builds_after_the_failure(self):
    bid, ok = self.ids(self.failed)[0], self.ids(self.first)[0]
    line = status_cells(self.sb.cli("status", "--failed").stdout)["other"]["local%default"]
    self.assertTrue(line.startswith("failed"), line)
    self.assertIn(f"build {ok}", line)  # (the build that is there, and the one that failed)
    self.assertIn(f"(build {bid}: ", line)
    b = builds_of(self.sb)
    self.assertEqual(b[ok][0], "done")
    self.assertEqual(b[bid][:2], ("failed", "update"))
    row = next(l for l in self.sb.cli("builds").stdout.splitlines() if l.split()[0] == str(bid))
    self.assertIn(head(self.other)[:10], row)
    self.assertRegex(row, r"exit code \d+$")  # (its error)

  def test_errors_of_the_failed_build(self):
    out = self.sb.cli("errors", "other@local%default").stdout
    self.assertRegex(out, r"(?m)^error .*main\.cpp:1:\d+: ")
    self.assertRegex(out, r"(?m)^--- update \d+: other@local%default:default: 0 warnings .*1 errors$")

  def test_log_of_a_part_it_skipped(self):
    """The failed update did not configure (nothing changed): its configure part is that of the update before."""
    bid, ok = self.ids(self.failed)[0], self.ids(self.first)[0]
    out = self.sb.cli("log", "other@local%default", "-p", "configure").stdout
    self.assertIn(f"update {bid} did not run configure: that of update {ok}", out)
    self.assertIn("Configuring done", out)
    self.assertIn("[shipyard] configure: skipped", self.sb.cli("log", bid).stdout)

  def test_broken_cmakelists(self):
    r, bid = self.badrun, self.ids(self.badrun)[0]
    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
    self.assertIn("deliberately broken", r.stdout)
    self.assertNotRegex(r.stdout, r"(?m)\[shipyard\] build$")
    last = r.stdout.strip().splitlines()[-1]
    self.assertTrue(last.startswith(f"--- update {bid}: badcmake@local%default:default failed (configure"), last)
    self.assertEqual(builds_of(self.sb)[bid][0], "failed")
    line = status_cells(self.sb.cli("status", "badcmake").stdout)["badcmake"]["local%default"]
    self.assertTrue(line.startswith("failed"), line)
    self.assertIn(f"(build {bid}: configure", line)

  def test_cancel_a_queued_build(self):
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        [bid] = y.request([("demo", "local%default", "default")])  # (no engine runs here: it stays queued)
      finally:
        y.db.close()
    self.assertEqual(builds_of(self.sb)[bid][0], "queued")
    self.assertEqual(self.sb.cli("cancel", bid).stdout.strip(), f"build {bid}: cancelled")
    self.assertEqual(builds_of(self.sb)[bid][0], "cancelled")
    r = self.sb.cli("cancel", bid, check=False)
    self.assertEqual(r.returncode, 2)
    self.assertIn(f"Build {bid} is cancelled", r.stderr)
    r = self.sb.cli("cancel", self.ids(self.first)[0], check=False)  # (one that ended)
    self.assertEqual(r.returncode, 2)
    self.assertIn("is done", r.stderr)


class CliCancelRunningTest(unittest.TestCase):
  """update -d returns at once (the build goes on in the background); cancel stops it while it runs."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox(study=False)
    add_code(sb, "slow", {"CMakeLists.txt": "cmake_minimum_required(VERSION 3.16)\nproject(slow CXX)\n"
                                            "execute_process(COMMAND sleep 120)\nadd_executable(demo main.cpp)\n"})

  @classmethod
  def tearDownClass(cls):
    try:
      wait_no_process_of(cls.sb)
    finally:
      cls.sb.close()

  def test_detach_then_cancel_while_running(self):
    t = time.time()
    r = self.sb.cli("update", "slow@local", "-d")
    self.assertLess(time.time() - t, 30)  # (not the 120 s of its configure)
    bid = int(re.match(r"update (\d+): slow@local%default:default \(queued\)", r.stdout).group(1))
    self.addCleanup(self.sb.cli, "cancel", bid, check=False)  # (should the test fail before it cancels)
    self.assertIn(f"shipyard log -f {bid}", r.stdout)
    self.sb.wait_for(lambda: builds_of(self.sb)[bid][0] == "running", 60, 0.3, msg="the build running")
    self.sb.wait_for(lambda: procs_in(self.sb.root), 60, 0.3, msg="its configure running on the machine")
    self.assertTrue(status_cells(self.sb.cli("status", "--running").stdout)["slow"]["local%default"])
    self.assertEqual(self.sb.cli("cancel", bid).stdout.strip(), f"build {bid}: asked to stop")
    self.sb.wait_for(lambda: builds_of(self.sb)[bid][0] == "cancelled", 60, 0.5, msg="the build cancelled")
    self.sb.wait_for(lambda: not procs_in(self.sb.root), 30, 0.3, msg="its configure (sleep 120) stopped")
    log = self.sb.cli("log", bid).stdout
    self.assertIn("[shipyard] configure", log)
    self.assertNotRegex(log, r"(?m)\[shipyard\] build$")  # (stopped in its configure)
    self.assertTrue(log.strip().endswith(f"--- update {bid}: slow@local%default:default cancelled"), log[-300:])
    self.assertEqual(self.sb.cli("status", "--running").stdout.strip(), "Nothing matches.")
    self.assertFalse((self.sb.root / "envs/default/install/slow/default/bin/demo").exists())


class CliRebuildTest(unittest.TestCase):
  """Updates of demo again: with nothing changed (no configure, nothing compiled), then with a change not committed
  (stale, +changes; the update builds what is in the clone)."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox(study=False)
    try:
      cls.first = sb.cli("update", "demo@local")
      cls.again = sb.cli("update", "demo@local")
      cls.sha = head(sb.code)
      main = sb.code / "main.cpp"
      main.write_text(main.read_text().replace("0.5 * n", "0.25 * n"))  # (not committed)
      cls.stale = sb.cli("status").stdout
      cls.dirty = sb.cli("update", "demo@local")
      cls.after = sb.cli("status").stdout
    except BaseException:
      sb.close()
      raise

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def bid(self, r) -> int:
    return int(re.match(r"update (\d+): ", r.stdout).group(1))

  def test_update_again_skips_configure_and_compiles_nothing(self):
    first, again = self.first.stdout, self.again.stdout
    self.assertIn("Building CXX object", first)
    self.assertRegex(again, r"(?m)\[shipyard\] configure: skipped")
    self.assertNotIn("Configuring done", again)
    self.assertNotIn("Building CXX object", again)
    self.assertRegex(again, r"(?m)\[shipyard\] install$")
    self.assertGreater(self.bid(self.again), self.bid(self.first))
    self.assertEqual({b: s[0] for b, s in builds_of(self.sb).items()},
                     {self.bid(self.first): "done", self.bid(self.again): "done", self.bid(self.dirty): "done"})

  def test_errors_of_a_clean_build(self):
    out = self.sb.cli("errors", self.bid(self.first)).stdout
    self.assertRegex(out, rf"(?m)^--- update {self.bid(self.first)}: .*\b0 errors$")
    self.assertNotRegex(out, r"(?m)^error ")

  def test_change_not_committed_makes_it_stale(self):
    header = self.stale.splitlines()[0]
    self.assertIn("+changes", header)  # (the clone's state)
    line = status_cells(self.stale)["demo"]["local%default"]
    self.assertTrue(line.startswith("stale"), line)
    self.assertIn("(code changed)", line)
    self.assertIn(f"{self.sha[:10]} on main, build {self.bid(self.again)}", line)  # (what is built there)
    self.assertNotIn("+changes", line)

  def test_update_builds_the_change_not_committed(self):
    self.assertIn("Building CXX object", self.dirty.stdout)  # (main.cpp compiled again)
    line = status_cells(self.after)["demo"]["local%default"]
    self.assertTrue(line.startswith("up to date"), line)
    self.assertIn("+changes", line)
    self.assertIn(f"build {self.bid(self.dirty)}", line)
    prog = self.sb.root / "envs/default/install/demo/default/bin/demo"
    r = subprocess.run([prog, "--n", "4"], capture_output=True, text=True, cwd=self.sb.tmp, check=True)
    self.assertIn("time: 1.000", r.stdout)  # (0.25 * 4: the change, not the commit's 0.5 * 4)


class CliStudyTest(unittest.TestCase):
  """The study demo (n = 1, 2 on local%default; converted to data points at the start): plan, a Collect of n=1 (it builds
  demo first), status, points, results, log, history, list; a Collect of n=2 held: reset refused, cancel, then delete."""

  P1, P2 = "step=demo_n=1", "step=demo_n=2"

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox()
    try:
      cls.plan = sb.cli("study", "plan", "demo")
      cls.status = sb.cli("study", "status", "demo").stdout
      cls.collected = sb.cli("study", "collect", "demo", "--point", cls.P1, "--next")
      cls.done(cls.P1)
    except BaseException:
      sb.close()
      raise

  @classmethod
  def tearDownClass(cls):
    try:
      cls.sb.wait_jobs()
      wait_no_process_of(cls.sb)
    finally:
      cls.sb.close()

  @classmethod
  def done(cls, point):
    return cls.sb.wait_for(lambda: re.search(rf"(?m)^local%default\s+{re.escape(point)}\s+✓ 1 of 1$",
                                             o := cls.sb.cli("study", "status", "demo").stdout) and o,  # (status asks the machine)
                           120, msg=f"{point} collected")

  def test_plan(self):
    out = self.plan.stdout
    self.assertEqual(self.plan.returncode, 0)
    self.assertTrue(out.startswith("Collect 2 repeats of 2 data points on 1 machine: 0 warm-ups, 2 repeats; 2 jobs; "), out)
    self.assertRegex(out, r"(?m)^local%default · --nodes=1 \(1 node\): 2 data points$")
    self.assertRegex(out, r"(?m)^build: demo@local%default:default \(never built\)$")
    self.assertIn("converted to data points", self.plan.stderr)  # (at the start: a study of before)
    after = self.sb.cli("study", "plan", "demo").stdout  # (the Collect built it)
    self.assertNotIn("never built", after)

  def test_status_before_anything_was_collected(self):
    self.assertTrue(self.status.startswith("demo: 2 to do\n"), self.status)
    self.assertRegex(self.status, rf"(?m)^local%default\s+{self.P1}\s+r1 to do$")

  def test_collect_builds_then_submits(self):
    out = self.collected.stdout
    self.assertRegex(out, r"(?m)^→ #\d+: 1 attempts in 1 jobs; builds: 1$")
    self.assertRegex(out, r"(?m)^--- update \d+: demo@local%default:default done$")
    self.assertRegex(out, r"(?m)^submitted: 1 queued ")
    self.assertIn("(shipyard study status demo;", out)

  def test_status(self):
    out = self.sb.cli("study", "status", "demo").stdout
    self.assertRegex(out, r"^demo: 1 collected, ")
    self.assertRegex(out, rf"(?m)^local%default\s+{self.P1}\s+✓ 1 of 1$")

  def test_list(self):
    self.assertRegex(self.sb.cli("study", "list").stdout, r"(?m)^demo\s+demo on local%default: 1 collected, 1 (to do|not run)$")

  def test_collects_and_jobs(self):
    self.assertRegex(self.sb.cli("study", "collects", "demo").stdout, r"(?m)^#\d+ · Collect · 1 attempt: 1 completed · ")
    self.assertRegex(self.sb.cli("study", "jobs", "demo").stdout, r"(?m)^j\d+\s+#\d+\s+local%default\s.*\scompleted\s+1 attempt$")

  def test_results(self):
    r = self.sb.cli("study", "results", "demo")
    first, _, table = r.stdout.partition("\n")
    path = Path(first.split(" (")[0])
    self.assertEqual(path, self.sb.studies / "demo/results/results.csv")
    self.assertEqual(table, path.read_text())  # (it prints the file)
    rows = [x for x in csv.DictReader(io.StringIO(table)) if x["n"] == "1"]
    self.assertEqual(len(rows), 1, table)
    row = rows[0]
    self.assertEqual((row["target"], row["step"], row["repeat"], row["state"], row["current"]), ("local%default", "demo", "1", "completed", "yes"))
    self.assertEqual(row["commit"], head(self.sb.code))
    self.assertTrue(row["attempt"] and row["collect"], row)
    out = path.parent / "files/local@default" / self.P1 / row["attempt"] / "stdout"
    self.assertIn("time: 0.500", out.read_text())  # (kept in the results folder)

  def test_log_of_an_attempt(self):
    r = self.sb.cli("study", "log", "demo", self.P1)
    self.assertIn("--- stdout\ndemo n=1\ntime: 0.500", r.stdout)
    self.assertRegex(r.stdout.strip().splitlines()[-1], rf"^--- demo: local%default {self.P1} r1 \(attempt #\d+\): completed$")
    by_target = self.sb.cli("study", "log", "demo", self.P1, "--target", "local").stdout
    self.assertEqual(by_target, r.stdout)

  def test_history_of_an_attempt(self):
    out = self.sb.cli("study", "history", "demo", self.P1).stdout.splitlines()
    self.assertRegex(out[0], rf"^demo: local%default {self.P1} r1 \(attempt #\d+\): completed$")
    said = [re.sub(r"^ ?\d+ \S+ \d\d:\d\d(:\d\d)?  ", "", x) for x in out[1:]]
    self.assertEqual([x.split(" (")[0] for x in said], ["asked", "waiting", "submitting", "queued", "running", "completed", "copied back"], out)

  def test_accept_shows_the_change(self):
    """An attempt's step script as it ran (kept when submitted) against now: the diff, before anything is accepted."""
    aid = re.search(rf"(?m)^local%default\s+{self.P1}\s+r1 collected #(\d+)$", self.sb.cli("study", "points", "demo").stdout)[1]
    toml = self.sb.studies / "demo/study.toml"
    was = toml.read_text()
    toml.write_text(was.replace("--n {n}\\n", "--n {n}  # again\\n"))
    try:
      out = self.sb.cli("study", "accept", "demo", "--attempt", aid).stdout
      self.assertIn(f"#{aid} local%default {self.P1} r1", out)
      self.assertIn("  its step script changed", out)
      self.assertIn("    the step script of demo (changed)", out)
      self.assertRegex(out, r"(?m)^\s+\+.*--n {n}  # again$")
      self.assertIn("Nothing changed", out)
    finally:
      toml.write_text(was)

  def test_reset_refused_under_way_then_cancel_and_delete(self):
    (self.sb.slurm / "hold").touch()
    try:
      self.sb.cli("study", "collect", "demo", "--point", self.P2, "--next")
    finally:
      (self.sb.slurm / "hold").unlink()
    self.addCleanup(self.sb.cli, "study", "cancel", "demo", self.P2, check=False)  # (should the test fail)
    self.sb.wait_for(lambda: re.search(rf"(?m)^local%default\s+{self.P2}\s+r1 (queued|running)\b", self.sb.cli("study", "status", "demo").stdout),
                     60, msg="n=2 under way")
    r = self.sb.cli("study", "reset", "demo", self.P2, check=False)
    self.assertNotEqual(r.returncode, 0)
    self.assertIn("cancel it first", r.stdout + r.stderr)
    out = self.sb.cli("study", "cancel", "demo", self.P2).stdout
    self.assertTrue(out.startswith("1 attempts cancelled"), out)
    self.assertRegex(self.sb.cli("study", "points", "demo").stdout, rf"(?m)^local%default\s+{self.P2}\s+r1 not run \(cancelled by you\) #\d+$")
    there = [d for d in (self.sb.root / "studies").rglob(self.P2) if d.is_dir()]  # (its directory on the machine)
    self.assertTrue(there, "no directory of n=2 on the machine")
    self.sb.cli("study", "delete", "demo", "--point", self.P2, "--there", "-y")
    self.assertEqual([d for d in there if any(d.iterdir())], [])
    self.assertTrue([d for d in (self.sb.root / "studies").rglob(self.P1) if d.is_dir() and any(d.iterdir())])  # (the other's stays)
    points = self.sb.cli("study", "points", "demo").stdout
    self.assertRegex(points, rf"(?m)^local%default\s+{self.P2}\s+r1 to do$")
    self.assertRegex(points, rf"(?m)^local%default\s+{self.P1}\s+r1 collected #\d+$")  # (the other stays)


class CliBatchesTest(unittest.TestCase):
  """study collects, status --collect, count, accept: runs of before (a Run of both points, then a Try of n=1; repeats = 2),
  converted at the start of the first command: attempts of two Collects."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox()
    sb.add_study("bt", 'name = "bt"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\nrepeats = 2\n\n[axes]\nn = [1, 2]\n')
    with sb.patched_env():
      y = sb.yard()
      try:
        cls.run_, cls.tri = (y.x("INSERT INTO batches (study, kind, created) VALUES ('bt', ?, ?)", (k, 1765800000 + i))[0] for i, k in enumerate(("run", "try")))
        for i, (slug, state, b) in enumerate((("n=1", "completed", cls.run_), ("n=2", "failed", cls.run_), ("n=1", "completed", cls.tri))):
          sb.add_run(y, "bt", slug, state, queued=i + 1, started=1765800000 + i, batch=b)
      finally:
        y.db.close()
    points = sb.cli("study", "points", "bt").stdout  # (converted now)
    cls.ids = {f"{m[1]} {m[2]}": int(m[3]) for m in re.finditer(r"(?m)^local%default\s+step=demo_(n=\d) +(r\d) \S+.* #(\d+)$", points)}

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def out(self, *args):
    return self.sb.cli("study", *args).stdout

  def test_a_converted(self):
    self.assertEqual(sorted(self.ids), ["n=1 r1", "n=1 r2", "n=2 r1"])
    self.assertEqual([x.split(" · ")[:3] for x in self.out("collects", "bt").splitlines()],
                     [[f"#{self.tri}", "Collect", "1 attempt: 1 completed"], [f"#{self.run_}", "Collect", "2 attempts: 1 completed, 1 failed"]])

  def test_a_status(self):
    """Of each point its repeats: the attempt that counts; --collect: the repeats with one of a Collect."""
    out = self.out("status", "bt")
    self.assertTrue(out.startswith("bt: 2 collected, 1 failed, 1 to do\n"), out)
    self.assertRegex(out, r"(?m)^local%default\s+step=demo_n=1\s+✓ 2 of 2$")
    self.assertRegex(out, rf"(?m)^local%default\s+step=demo_n=2\s+r1 failed\b.*#{self.ids['n=2 r1']} · r2 to do$")
    out = self.out("status", "bt", "--collect", str(self.tri))
    self.assertRegex(out, rf"(?m)^local%default\s+step=demo_n=1\s+r2 collected #{self.ids['n=1 r2']}$")
    self.assertNotIn("demo_n=2", out)
    r = self.sb.cli("study", "status", "bt", "--collect", "99", check=False)
    self.assertEqual(r.returncode, 2)
    self.assertIn("no attempt of Collect #99", r.stderr)

  def test_b_note_and_count(self):
    out = self.out("collects", "bt", "--note", str(self.tri), "after the fix", "--dont-count", str(self.tri)).splitlines()
    self.assertTrue(out[0].startswith(f"#{self.tri} · Collect"), out)
    self.assertTrue(out[0].endswith('· "after the fix" · does not count'), out[0])
    self.assertRegex(self.out("status", "bt"), rf"(?m)^local%default\s+step=demo_n=1\s+r1 collected #{self.ids['n=1 r1']} · r2 to do \(#{self.ids['n=1 r2']} of a Collect that is not to count\)$")
    self.assertNotIn("does not count", self.out("collects", "bt", "--count", str(self.tri)))

  def test_b_count_one(self):
    """One attempt of a Collect that does not count counts by itself; the Collect says so; not any more; the Collect ticked again: forgotten."""
    one = str(self.ids["n=1 r2"])
    self.out("collects", "bt", "--dont-count", str(self.tri))
    try:
      self.assertEqual(self.out("count", "bt", one), f"#{one}: counts\n1 changed\n")
      self.assertTrue(self.out("collects", "bt").splitlines()[0].endswith("· does not count (1 of its attempts counts)"))
      self.assertRegex(self.out("status", "bt"), r"(?m)^local%default\s+step=demo_n=1\s+✓ 2 of 2$")
      self.assertEqual(self.out("count", "bt", one), f"#{one}: counts\nNothing changed: they were so already.\n")
      self.assertEqual(self.out("dont-count", "bt", one), f"#{one}: not to count\n1 changed\n")
      self.assertTrue(self.out("collects", "bt").splitlines()[0].endswith("· does not count"))
      self.out("count", "bt", one)
    finally:
      self.out("collects", "bt", "--count", str(self.tri))
    self.assertTrue(self.out("collects", "bt", "--dont-count", str(self.tri)).splitlines()[0].endswith("· does not count"))  # (ticked again: its attempt's Count forgotten)
    self.out("collects", "bt", "--count", str(self.tri))
    r = self.sb.cli("study", "count", "bt", "99999", check=False)
    self.assertEqual((r.returncode, "no attempt #99999" in r.stderr), (2, True))

  def test_b_count_in_the_log(self):
    """The CLI's actions are in the log as the page's: one event each."""
    one = self.ids["n=1 r1"]
    self.out("dont-count", "bt", str(one))
    self.out("count", "bt", str(one))
    self.out("count", "bt", str(one))  # (nothing changed: none)
    y = self.sb.yard()
    try:
      got = [(e["who"], e["what"], e["summary"]) for e in y.events_of(kind="study", subject="bt", group="action", limit=2)["events"]][::-1]
    finally:
      y.db.close()
    self.assertEqual(got, [("you", "dont_count", f"not to count: attempt #{one}"), ("you", "count", f"to count: attempt #{one}")])

  def test_b_accept(self):
    """What changed shown first; not asked at a terminal, nor -y: nothing accepted; then, and undone; of which attempts: to say."""
    toml = self.sb.studies / "bt" / "study.toml"
    was = toml.read_text()
    self.assertIn("--n {n}\\n", was)  # (converted: the job script's line its step's script)
    toml.write_text(was.replace("--n {n}\\n", "--n {n}  # done\\n"))
    try:
      out = self.out("accept", "bt", "--collect", str(self.tri))
      self.assertIn(f"#{self.ids['n=1 r2']} local%default step=demo_n=1 r2", out)
      self.assertIn("  it ran another step script", out)  # (converted from a run: what it ran not kept part by part, its why only)
      self.assertIn("Nothing changed", out)
      self.assertIn("1 attempt accepted as current", self.out("accept", "bt", "--collect", str(self.tri), "-y"))
      self.assertRegex(self.out("status", "bt", "--collect", str(self.tri)), r"(?m)^local%default\s+step=demo_n=1\s+r2 collected\b")
      self.assertIn("None of them is outdated", self.out("accept", "bt", "--collect", str(self.tri)))
      self.assertIn("1 attempt outdated again", self.out("accept", "bt", "--collect", str(self.tri), "--undo", "-y"))
      r = self.sb.cli("study", "accept", "bt", check=False)
      self.assertEqual((r.returncode, "which attempts?" in r.stderr), (2, True))
    finally:
      toml.write_text(was)


if __name__ == "__main__":
  unittest.main()
