"""Build logs (logs.py: sections, progress, build types, targets, diagnostics, tests, the environment's fingerprint)
and shipyard_capture (capture.py: the checks of a job script's calls, the function itself run in bash, its manifest)."""

from __future__ import annotations
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from tests.support import GIT_ENV  # (first: puts src/ on sys.path)
from shipyard import logs
from shipyard.capture import (CAPTURE_SH, MANIFEST, SYNOPSIS, add_capture, capture_marks, capture_problem, code_lines, parse_captures,
                              strip_capture, times_lost, uses_capture)
from shipyard.logs import (COUNT_SH, PROGRESS_GREP, PhaseFilter, detect_build_type, fingerprint_diff, fingerprint_sh,
                           log_sections, make_targets, missing_of, parse_listing, parse_progress, parse_tests,
                           project_build_types, project_targets, scan_diagnostics, tests_text)
from shipyard.studies import script_header_end


def tmpdir(test) -> Path:
  d = Path(tempfile.mkdtemp(prefix="shipyard-logs-")).resolve()
  test.addCleanup(shutil.rmtree, d, True)
  return d


def bash(script: str, cwd: Path, env=None, timeout=30) -> subprocess.CompletedProcess:
  return subprocess.run(["bash", "-c", script], cwd=cwd, capture_output=True, text=True, timeout=timeout,
                        env={**os.environ, **(env or {})})


def git_repo(d: Path, files: dict) -> Path:
  for rel, text in files.items():
    (d / rel).parent.mkdir(parents=True, exist_ok=True)
    (d / rel).write_text(textwrap.dedent(text))
  env = {**os.environ, **GIT_ENV, "GIT_CONFIG_GLOBAL": os.devnull}  # (not the user's gitconfig: signing, hooks)
  for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
    subprocess.run(["git", *args], cwd=d, check=True, capture_output=True, env=env)
  return d


# --- logs: sections, phases, progress -----------------------------------------------------------------------------

LOG = (b"checkout abc\n"
       b"[shipyard] configure (cmake)\n-- Configuring done\n"
       b"2026-01-02 03:04:05 [shipyard] build\n[ 50%] Building CXX object main.o\n"
       b"[shipyard] install\n-- Installing: bin/demo\n"
       b"[shipyard] build\n[100%] Built target demo\n")


class SectionsTest(unittest.TestCase):
  def test_parts_from_marker_to_marker(self):
    s = log_sections(LOG)
    self.assertEqual(set(s), {"prep", "configure", "build", "install"})
    self.assertEqual(s["prep"][0], 0)
    self.assertEqual(LOG[slice(*s["prep"])], b"checkout abc\n")
    self.assertTrue(LOG[slice(*s["configure"])].startswith(b"[shipyard] configure (cmake)\n-- Configuring"))
    self.assertTrue(LOG[slice(*s["install"])].startswith(b"[shipyard] install\n"))
    self.assertTrue(LOG[slice(*s["install"])].endswith(b"bin/demo\n"))

  def test_part_run_twice_spans_both(self):
    s = log_sections(LOG)
    build = LOG[slice(*s["build"])]
    self.assertTrue(build.startswith(b"2026-01-02 03:04:05 [shipyard] build"), build)  # (its timestamp with it)
    self.assertEqual(s["build"][1], len(LOG))
    self.assertIn(b"Built target demo", build)

  def test_not_markers(self):
    data = b"x [shipyard] build\n[shipyard] configure: skipped\n[shipyard] build now\n[shipyard] tests\n"
    self.assertEqual(log_sections(data), {"prep": [0, len(data)]})
    self.assertEqual(log_sections(b""), {"prep": [0, 0]})

  def test_test_part_and_ranges_cover_the_log(self):
    data = LOG + b"[shipyard] test\n1/1 Test #1: t ... Passed\n"
    s = log_sections(data)
    self.assertEqual(data[slice(*s["test"])], b"[shipyard] test\n1/1 Test #1: t ... Passed\n")
    self.assertEqual(s["build"][1], s["test"][0])  # (the second build runs to the test marker)
    self.assertEqual(s["prep"][1], s["configure"][0])
    self.assertEqual(s["configure"][1], LOG.index(b"2026-01-02"))


class PhaseFilterTest(unittest.TestCase):
  def test_lines_of_one_phase_across_chunks(self):
    f = PhaseFilter("build")
    chunks = ["prep line\n[shipyard] bu", "ild\nline1\nli", "ne2\n[shipyard] install\nx\n", ""]
    out = "".join(f(c, final=(i == len(chunks) - 1)) for i, c in enumerate(chunks))
    self.assertEqual(out, "[shipyard] build\nline1\nline2\n")

  def test_marker_with_stamp_and_color(self):
    f = PhaseFilter("test")
    out = f("a\n2026-01-02 03:04:05 \x1b[1m[shipyard] test\x1b[0m\nok\n", final=True)
    self.assertEqual(out, "2026-01-02 03:04:05 \x1b[1m[shipyard] test\x1b[0m\nok\n")

  def test_last_line_without_newline_when_final(self):
    f = PhaseFilter("test")
    self.assertEqual(f("[shipyard] test\nlast"), "[shipyard] test\n")
    self.assertEqual(f("", final=True), "last\n")

  def test_configure_skipped_line_belongs_to_configure(self):
    text = "checkout\n[shipyard] configure: skipped (configured)\n[shipyard] build\nb\n"
    self.assertEqual(PhaseFilter("configure")(text, final=True), "[shipyard] configure: skipped (configured)\n")
    self.assertEqual(PhaseFilter("configure")("x\n[shipyard] configure: none\n", final=True), "[shipyard] configure: none\n")
    self.assertEqual(PhaseFilter("prep")(text, final=True), "checkout\n[shipyard] configure: skipped (configured)\n")

  def test_no_phase_is_all(self):
    self.assertEqual(PhaseFilter()("a\n[shipyard] build\nb"), "a\n[shipyard] build\nb")


class ProgressTest(unittest.TestCase):
  def test_cmake_percent(self):
    p = parse_progress("-- x\n[ 48%] Building CXX object src/a.cpp.o\n")
    self.assertEqual(p, {"phase": "build", "pct": 48, "done": None, "total": None, "step": "Building CXX object src/a.cpp.o"})

  def test_ninja_overwritten_lines_last_counts(self):
    p = parse_progress("[3/10] Building a\r[5/10] Linking demo")
    self.assertEqual((p["phase"], p["pct"], p["done"], p["total"], p["step"]), ("build", 50.0, 5, 10, "Linking demo"))

  def test_impossible_count_falls_back_to_an_earlier_line(self):
    self.assertEqual(parse_progress("[2/4] a\n[9/4] b\n")["done"], 2)
    self.assertIsNone(parse_progress("[3/0] x\n"))

  def test_colors_and_stamps(self):
    p = parse_progress("2026-01-02 03:04:05 \x1b[32m[ 75%]\x1b[0m Linking demo\n")
    self.assertEqual((p["pct"], p["step"]), (75, "Linking demo"))

  def test_percent_capped(self):
    self.assertEqual(parse_progress("[999%] x")["pct"], 100)

  def test_phase_marker_after_progress(self):
    self.assertEqual(parse_progress("[100%] Built target demo\n[shipyard] install\n-- Installing x\n"),
                     {"phase": "install"})
    self.assertEqual(parse_progress("checkout\n[shipyard] configure (cmake -S .)\n-- Detecting\n"),
                     {"phase": "configure"})
    self.assertEqual(parse_progress("2026-01-02 03:04:05 [shipyard] build\n"), {"phase": "build"})

  def test_ctest_line(self):
    p = parse_progress("[shipyard] test\n 3/4 Test #3: solver_mpi .......   Passed    0.12 sec\n")
    self.assertEqual((p["phase"], p["pct"], p["done"], p["total"], p["step"]), ("test", 75.0, 3, 4, "solver_mpi"))

  def test_shipyard_lines_are_no_progress(self):
    self.assertIsNone(parse_progress("[shipyard] submodules [1/2]\n"))
    self.assertIsNone(parse_progress(""))
    self.assertIsNone(parse_progress("plain output\n"))

  def test_step_cut(self):
    self.assertEqual(len(parse_progress("[1/2] " + "x" * 500)["step"]), 200)

  def test_progress_grep_finds_the_line_parse_progress_reads(self):
    # (on the machine: the last line of the log that says where the build is; parse_progress reads it)
    d = tmpdir(self)
    (d / "log").write_text("checkout\n[shipyard] build\n[1/3] Building a\n"
                           "a.cpp:1:2: warning: x [-Wx]\n[2/3] Building b\nIn file included from b.h\n")
    r = bash(f"{PROGRESS_GREP} log | tail -n 1", d)
    self.assertEqual(r.stdout.strip(), "[2/3] Building b")
    self.assertEqual(parse_progress(r.stdout)["done"], 2)
    (d / "log").write_text("[1/3] Building a\n2026-01-02 03:04:05 [shipyard] install\n-- Installing\n")
    r = bash(f"{PROGRESS_GREP} log | tail -n 1", d)
    self.assertEqual(parse_progress(r.stdout), {"phase": "install"})


# --- logs: build types, targets, listings ---------------------------------------------------------------------------

class BuildTypeTest(unittest.TestCase):
  def test_forms(self):
    self.assertEqual(detect_build_type("cmake -S {src} -B . -DCMAKE_BUILD_TYPE=Release"), "Release")
    self.assertEqual(detect_build_type('cmake -DCMAKE_BUILD_TYPE:STRING="Rel Fast" .'), "Rel Fast")
    self.assertEqual(detect_build_type("cmake -DCMAKE_BUILD_TYPE='Debug' ."), "Debug")
    self.assertEqual(detect_build_type("cmake -DCMAKE_BUILD_TYPE=Debug;make"), "Debug")
    self.assertEqual(detect_build_type("(cmake -DCMAKE_BUILD_TYPE=Debug)"), "Debug")

  def test_last_wins_and_none(self):
    self.assertEqual(detect_build_type("-DCMAKE_BUILD_TYPE=Debug", None, "x -DCMAKE_BUILD_TYPE=Release"), "Release")
    self.assertIsNone(detect_build_type("cmake -S .", None, ""))
    self.assertIsNone(detect_build_type())

  def test_project_build_types_working_tree_and_commit(self):
    d = git_repo(tmpdir(self), {
      "CMakeLists.txt": """\
        set(VALID_BUILD_TYPES DEVEL RELEASE "PROFILE")
        set(CMAKE_BUILD_TYPE DEVEL CACHE STRING "the type")
        set_property(CACHE CMAKE_BUILD_TYPE PROPERTY STRINGS ${VALID_BUILD_TYPES} Debug)
        """,
      "cmake/types.cmake": 'set_property(CACHE CMAKE_BUILD_TYPE PROPERTY STRINGS "Release;Fast" Debug)\n',
      "cmake/other.txt": "set_property(CACHE CMAKE_BUILD_TYPE PROPERTY STRINGS Ignored)\n"})
    expected = ["DEVEL", "RELEASE", "PROFILE", "Debug", "Release", "Fast"]
    self.assertEqual(project_build_types(d), expected)
    (d / "cmake/types.cmake").write_text("set_property(CACHE CMAKE_BUILD_TYPE PROPERTY STRINGS Turbo)\n")
    self.assertEqual(project_build_types(d), ["DEVEL", "RELEASE", "PROFILE", "Debug", "Turbo"])
    self.assertEqual(project_build_types(d, "HEAD"), expected)  # (the commit, not the working tree)
    self.assertEqual(project_build_types(d / "nothing"), [])


class TargetsTest(unittest.TestCase):
  def test_make_targets(self):
    mk = textwrap.dedent("""\
      BIN = app
      BIN += tool
      OPT ?= -O2
      OBJS = $(addsuffix .o,a b)
      all: $(BIN)
      $(BIN): main.o \\
        util.o
      %.o: %.c
      \t$(CC) -c $<
      .PHONY: all clean
      clean::
      \trm -f *.o
      main.o: main.c
      libx.a: main.o
      check : all
      X := 1
      # comment: not a rule
      """)
    self.assertEqual(make_targets(mk), ["all", "app", "tool", "clean", "check"])

  def test_project_targets_make_and_cmake(self):
    d = git_repo(tmpdir(self), {
      "CMakeLists.txt": """\
        add_executable(app main.cpp)
        add_library(core STATIC a.cpp)
        add_library(ext::core ALIAS core)
        add_library(imp SHARED IMPORTED)
        add_custom_target(docs COMMAND doxygen)
        add_test(NAME unit COMMAND app)
        add_test(legacy app)
        add_test(NAME ${PREFIX}_t COMMAND app)
        add_subdirectory(sub)
        """,
      "sub/CMakeLists.txt": "add_executable(Bench bench.cpp)\n",
      "tools/Makefile": "all: gen\ngen: gen.c\n.PHONY: all\n",
      "Makefile": "toplevel:\n"})
    (d / "untracked").mkdir()
    (d / "untracked/CMakeLists.txt").write_text("add_executable(notmine x.cpp)\n")  # (not in git: not read)
    t = project_targets(d, ["make -C {src}/tools -j8 all"], max_age=0)
    self.assertEqual(t["make"], ["all", "gen"])
    self.assertEqual(t["cmake"], ["app", "Bench", "core", "docs"])
    self.assertEqual(t["tests"], ["legacy", "unit"])
    self.assertEqual(t["files"], ["tools/Makefile", "2 CMake files"])
    self.assertEqual(project_targets(d, ["make -j4"], max_age=0)["make"], ["toplevel"])
    self.assertEqual(project_targets(d, ["cmake --build ."], max_age=0)["make"], [])

  def test_project_targets_read_again_after_max_age(self):
    d = git_repo(tmpdir(self), {"Makefile": "one:\n"})
    self.assertEqual(project_targets(d, ["make"])["make"], ["one"])
    (d / "Makefile").write_text("two:\n")
    self.assertEqual(project_targets(d, ["make"])["make"], ["one"])  # (seen a moment ago)
    self.assertEqual(project_targets(d, ["make"], max_age=0)["make"], ["two"])

  def test_listing_make_help(self):
    text = ("The following are some of the valid targets for this Makefile:\n... all (the default if no target is provided)\n"
            "... clean\n... demo\n... main.o\n... main.s\n... Experimental\n... NightlyBuild\n... edit_cache\n... core\n")
    self.assertEqual(parse_listing(text, "targets"), ["all", "clean", "demo", "core"])

  def test_listing_ninja_and_plain(self):
    text = ("demo: phony\nall: phony\nCMakeFiles/demo.dir/main.cpp.o: CXX_COMPILER__demo_Release\n"
            "libcore.a: CXX_STATIC_LIBRARY_LINKER\n\x1b[1mclean\x1b[0m: phony\ndemo: phony\n")
    self.assertEqual(parse_listing(text, "targets"), ["demo", "all", "clean"])

  def test_listing_ctest(self):
    text = "Test project /b\n  Test #1: unit\n  Test #2: mpi.ranks-4\n\nTotal Tests: 2\n"
    self.assertEqual(parse_listing(text, "tests"), ["unit", "mpi.ranks-4"])
    self.assertEqual(parse_listing("unit\nlegacy\nunit\n", "tests"), ["unit", "legacy"])


# --- logs: diagnostics and counts -----------------------------------------------------------------------------------

class DiagnosticsTest(unittest.TestCase):
  def test_gcc_warning_repeated_is_one_with_its_count(self):
    w = b"src/a.cpp:10:5: warning: unused variable 'x' [-Wunused-variable]\n"
    d = scan_diagnostics(b"[shipyard] build\n" + w + w + b"src/a.cpp:10:5: note: declared here\n")
    self.assertEqual((d["warnings"], d["warnings_total"], d["errors"]), (1, 2, 0))
    [it] = d["items"]
    self.assertEqual(it, {"kind": "warning", "file": "src/a.cpp", "line": 10, "col": 5,
                          "msg": "unused variable 'x' [-Wunused-variable]", "flag": "-Wunused-variable", "n": 2,
                          "phase": "build", "at": 1})

  def test_same_warning_in_two_parts_is_two(self):
    w = b"a.c:1:1: warning: w\n"
    d = scan_diagnostics(b"[shipyard] configure (cmake)\n" + w + b"[shipyard] build\n" + w)
    self.assertEqual([i["phase"] for i in d["items"]], ["configure", "build"])
    self.assertEqual(d["parts"], {"configure": [1, 0], "build": [1, 0]})

  def test_line_in_its_part(self):
    """at: the line of the first one in its part, from 0, as the page splits the log (the marker its first line)."""
    d = scan_diagnostics(b"prep\n[shipyard] configure (cmake)\nx\n[shipyard] build\nok\na.c:1:2: error: bad\na.c:1:2: error: bad\n")
    self.assertEqual([(i["kind"], i["phase"], i["at"], i["n"]) for i in d["items"]], [("error", "build", 2, 2)])
    # (a line with \r in it, progress, is one; shipyard's other lines count; a timestamp before the marker)
    log = (b"a: error: in prep\n2026-01-01 10:00:00 [shipyard] build\n[shipyard] note\n\n"
           b"progress\ra.c:3:1: warning: w [-Wall]\n\x0cb.c:1:1: error: e\n")
    self.assertEqual([(i["file"], i["phase"], i["at"]) for i in scan_diagnostics(log)["items"]],
                     [("a", "prep", 0), ("a.c", "build", 3), ("b.c", "build", 4)])
    # (no marker for the page, so none here: what comes after it on its line, spaces before it)
    log = b"one\n[shipyard] build now\n  [shipyard] build\nprogress\r[shipyard] build\na.c:1:1: error: e\n"
    self.assertEqual([(i["phase"], i["at"]) for i in scan_diagnostics(log)["items"]], [("prep", 4)])

  def test_compiler_forms(self):
    log = (b"[shipyard] build\n"
           b"inc/x.h:3:10: fatal error: y.h: No such file or directory\n"
           b"k.cu(12): warning #177-D: variable \"i\" was declared but never referenced\n"
           b"solver.f90:7:1: Error: Symbol at (1) has no type\n"
           b"/usr/bin/ld: warning: libfoo.so.1, needed by x, not found\n"
           b"ld: error: undefined symbol: main\n"
           b"warning: unused manifest key\n")
    items = scan_diagnostics(log)["items"]
    got = [(i["kind"], i["file"], i["line"], i["flag"]) for i in items]
    self.assertEqual(got, [("error", "inc/x.h", 3, None), ("warning", "k.cu", 12, "#177-D"),
                           ("error", "solver.f90", 7, None), ("warning", "/usr/bin/ld", None, None),
                           ("error", "ld", None, None), ("warning", "", None, None)])
    self.assertEqual(items[1]["msg"], 'variable "i" was declared but never referenced')

  def test_colors_and_stamps_taken_off(self):
    d = scan_diagnostics(b"2026-01-02 03:04:05 \x1b[01m\x1b[Ka.c:2:3:\x1b[m\x1b[K \x1b[01;35mwarning:\x1b[m bad [-Wall]\n")
    [it] = d["items"]
    self.assertEqual((it["file"], it["line"], it["col"], it["msg"], it["flag"]), ("a.c", 2, 3, "bad [-Wall]", "-Wall"))

  def test_git_fatal_only_in_preparation(self):
    d = scan_diagnostics(b"fatal: reference is not a tree: abc\n[shipyard] build\nfatal: not counted\n")
    self.assertEqual([(i["kind"], i["msg"], i["phase"]) for i in d["items"]],
                     [("error", "reference is not a tree: abc", "prep")])

  def test_cmake_warnings_counted_apart(self):
    d = scan_diagnostics(b"[shipyard] configure (cmake)\nCMake Warning at CMakeLists.txt:3 (message):\n"
                         b"CMake Deprecation Warning at x:1:\nCMake Dev Warning:\n  text\n")
    self.assertEqual((d["cmake_warnings"], d["warnings"], d["items"]), (3, 0, []))

  def test_shipyard_lines_and_nothing(self):
    d = scan_diagnostics(b"[shipyard] error: this is shipyard's own line\nall good\n")
    self.assertEqual((d["warnings"], d["errors"], d["warnings_total"], d["items"], d["parts"]), (0, 0, 0, [], {}))

  def test_distinct_ones_capped_long_message_cut(self):
    log = "".join(f"f{i}.c:1:1: warning: w\n" for i in range(logs.MAX_DIAGNOSTICS + 5))
    d = scan_diagnostics(log.encode() + b"g.c:1:1: error: " + b"m" * 900 + b"\n")
    self.assertEqual(len(d["items"]), logs.MAX_DIAGNOSTICS)
    self.assertEqual(d["warnings_total"], logs.MAX_DIAGNOSTICS + 5)  # (all of them counted)
    d = scan_diagnostics(b"g.c:1:1: error: " + b"m" * 900 + b"\n")
    self.assertEqual(len(d["items"][0]["msg"]), 500)

  def test_count_sh_on_the_machine(self):
    # (while a build runs: its warning and error lines so far; scan_diagnostics counts the same ones)
    log = (b"a.c:1:1: warning: x [-Wx]\na.c:1:1: warning: x [-Wx]\n\x1b[1mb.c:2:2: \x1b[35mwarning:\x1b[0m y\n"
           b"k.cu(3): warning #550-D: z\nc.c:4:4: error: e\nd.c:1:1: fatal error: h.h: No such file\n"
           b"ld: error: undefined\nnot: a warning here\n")
    d = tmpdir(self)
    (d / "the log").write_bytes(log)
    r = bash(COUNT_SH.replace("{log}", shlex.quote(str(d / "the log"))), d)
    self.assertEqual(r.stdout.split(), ["4", "3"])
    s = scan_diagnostics(log)
    self.assertEqual((s["warnings_total"], s["errors"]), (4, 3))


# --- logs: tests --------------------------------------------------------------------------------------------------

CTEST_LOG = b"""[shipyard] build
[100%] Built target demo
2026-01-02 03:04:05 [shipyard] test
Test project /b
1/4 Test #1: a ....   Passed
4/4 Test #4: d ....***Timeout
75% tests passed, 2 tests failed out of 4

The following tests FAILED:
\t  3 - c (Failed)
\t  4 - d.mpi (Timeout)
Errors while running CTest
\t  9 - notafailure (Failed)
"""


class ParseTestsTest(unittest.TestCase):
  def test_ctest_summary_and_failed(self):
    t = parse_tests(CTEST_LOG, 8)
    self.assertEqual(t, {"exit": 8, "total": 4, "passed": 2, "failed": 2, "ctest": True,
                         "failed_tests": [{"name": "c", "why": "Failed"}, {"name": "d.mpi", "why": "Timeout"}]})

  def test_only_the_test_part(self):
    log = b"[shipyard] build\n100% tests passed, 0 tests failed out of 9\n[shipyard] test\nmy runner ok\n"
    self.assertEqual(parse_tests(log, 0), {"exit": 0, "total": None, "passed": None, "failed": None,
                                           "failed_tests": [], "ctest": False})

  def test_no_tests(self):
    t = parse_tests(b"[shipyard] test\nTest project /b\nNo tests were found!!!\n", 0)
    self.assertEqual((t["total"], t["passed"], t["failed"], t["ctest"]), (0, 0, 0, True))

  def test_text(self):
    self.assertEqual(tests_text(None), "")
    self.assertEqual(tests_text({"exit": 0, "total": 4, "failed": 0}), "4 tests passed")
    self.assertIn("2 of 4", tests_text(parse_tests(CTEST_LOG, 8)))
    self.assertIn("exit code 8", tests_text({"exit": 8, "total": 4, "failed": 0}))  # (all passed, the step failed)
    self.assertEqual(tests_text({"exit": 0, "total": None}), "tests passed")
    self.assertIn("exit code 2", tests_text({"exit": 2, "total": None}))


# --- logs: the environment's fingerprint ----------------------------------------------------------------------------

class FingerprintTest(unittest.TestCase):
  def test_missing_and_diff(self):
    self.assertEqual(missing_of("host x\nmissing FOO\nrequired BAR=1\nmissing BAZ\n"), ["FOO", "BAZ"])
    self.assertEqual(missing_of(None), [])
    then = "host login1\nenv PATH=/a:/b:/a\ntool cc /usr/bin/cc 12.1\nmodules gcc/12\n"
    now = "host login2\nenv PATH=/a:/b\ntool cc /usr/bin/cc 13.2\nmodules gcc/12\n\n"
    self.assertEqual(fingerprint_diff(then, now), ["- tool cc /usr/bin/cc 12.1", "+ tool cc /usr/bin/cc 13.2"])
    self.assertEqual(fingerprint_diff(then, then.replace("login1", "login9")), [])

  def run_fp(self, d: Path, env_sh: str, requires=(), errs=True):
    (d / "fp.sh").write_text(fingerprint_sh(list(requires)))
    (d / "env.sh").write_text(env_sh)
    env = {k: v for k, v in os.environ.items() if k not in ("CMAKE_PREFIX_PATH", "SY_SET", "SY_UNSET")}
    return subprocess.run(["bash", "fp.sh", str(d / "env.sh"), *([str(d / "errs")] if errs else [])], cwd=d,
                          capture_output=True, text=True, timeout=60, env=env)

  def test_fingerprint_of_what_env_sh_loads(self):
    d = tmpdir(self)
    (d / "helper.sh").write_text("false\ntrue\n")  # (a line of a script it sources: not its own)
    r = self.run_fp(d, textwrap.dedent(f"""\
      export SY_SET=hello CMAKE_PREFIX_PATH=/opt/sy
      echo noise on stdout
      source {d}/helper.sh
      nosuch_command_sy --x
      false
      echo noise on stderr >&2
      """), ["SY_SET", "SY_UNSET"])
    self.assertEqual(r.returncode, 0, r.stderr)
    lines = r.stdout.splitlines()
    self.assertTrue(lines[0].startswith("host "), lines)
    self.assertIn("env CMAKE_PREFIX_PATH=/opt/sy", lines)
    self.assertIn("required SY_SET=hello", lines)
    self.assertIn("missing SY_UNSET", lines)
    self.assertNotIn("noise on stdout", r.stdout)
    self.assertFalse(any(l.startswith("env: loading failed") for l in lines))  # (its last line succeeded)
    self.assertEqual(missing_of(r.stdout), ["SY_UNSET"])
    # its own failing lines (not the helper's), with their exit codes; what it said on stderr
    errs = (d / "errs").read_text().splitlines()
    self.assertEqual(len(errs), 2, errs)
    self.assertTrue(re.match(r"line 4: nosuch_command_sy --x \(exit code 127\b.*command not found", errs[0]), errs)
    self.assertEqual(errs[1], "line 5: false (exit code 1)")
    stderr = (d / "errs.stderr").read_text()
    self.assertIn("noise on stderr", stderr)
    self.assertIn("nosuch_command_sy", stderr)

  def test_failing_command_over_two_lines_reported_at_its_first(self):
    # (joined, at its first line, whichever line bash's LINENO gives: its first (two words before the \) or its last)
    d = tmpdir(self)
    self.run_fp(d, "true\nnosuch_cmd_sy a b \\\n  c\ntrue\nfalse\n")
    errs = (d / "errs").read_text().splitlines()
    self.assertEqual(len(errs), 2, errs)
    self.assertRegex(errs[0], r"^line 2: nosuch_cmd_sy a b c \(exit code 127\b")
    self.assertEqual(errs[1], "line 5: false (exit code 1)")
    (d / "errs").unlink()  # (appended to)
    for env_sh, err in (("nosuch_q --flag \\\n  more\n", "line 1: nosuch_q --flag more"),
                        ("nosuch_q \\\n  more\n", "line 1: nosuch_q more"),
                        ("echo a\nnosuch_q --flag \\\n  x \\\n  more\nfalse \\\n  y\n", "line 2: nosuch_q --flag x more"),
                        ("false \\\n  more\n", "line 1: false more")):
      self.run_fp(d, env_sh)
      errs = (d / "errs").read_text().splitlines()
      self.assertTrue(errs and errs[0].startswith(err + " (exit code "), (env_sh, errs))
      if env_sh.startswith("echo"):
        self.assertEqual(errs[1:], ["line 5: false y (exit code 1)"])
      (d / "errs").unlink()

  def test_loading_failed_and_diff_of_two(self):
    a, b = tmpdir(self), tmpdir(self)
    r1 = self.run_fp(a, "export CMAKE_PREFIX_PATH=/opt/one\n", errs=False)
    r2 = self.run_fp(b, "export CMAKE_PREFIX_PATH=/opt/two\nreturn 3\n", errs=False)
    self.assertIn("env: loading failed (exit code 3)", r2.stdout.splitlines())
    self.assertEqual(sorted(x.name for x in a.iterdir()), ["env.sh", "fp.sh"])  # (without $2: no files of errors)
    self.assertEqual(fingerprint_diff(r1.stdout, r2.stdout),
                     ["- env CMAKE_PREFIX_PATH=/opt/one", "+ env: loading failed (exit code 3)",
                      "+ env CMAKE_PREFIX_PATH=/opt/two"])


# --- capture: checks of a job script --------------------------------------------------------------------------------

class CaptureScriptTest(unittest.TestCase):
  def test_code_lines(self):
    self.assertEqual(code_lines("a \\\nb\n# c\n  # d\ne\nf \\"), [(0, "a  b"), (4, "e"), (5, "f \\")])

  def test_uses_capture(self):
    for s in ["shipyard_capture -f o -- a", "cd x && shipyard_capture -f o -- a", "if true; then shipyard_capture -f o -- a; fi",
              "time shipyard_capture -f o -- a", "( shipyard_capture -f o -- a )", "echo x | shipyard_capture -f o -- cat",
              "for i in 1; do shipyard_capture -f o -- a; done", "srun x \\\n  ; shipyard_capture -f o -- a",
              "if false; then :; else shipyard_capture -f o -- a; fi", "! shipyard_capture -f o -- a",
              "{ shipyard_capture -f o -- a; }", "a || shipyard_capture -f o -- b", "a & shipyard_capture -f o -- b"]:
      self.assertTrue(uses_capture(s), s)
    for s in ["# shipyard_capture -f o -- a", "echo shipyard_capture", "my_shipyard_capture -f o -- a",
              "shipyard_capture_x -f o -- a", "srun app", "",
              "srun x \\\n  # shipyard_capture -f o -- a",  # (a comment's line joined to a command: still in the command)
              "echo x \\\n  shipyard_capture -f o -- a"]:  # (an argument of echo, on the next line)
      self.assertFalse(uses_capture(s), s)

  def test_good_calls(self):
    for s in ["shipyard_capture -f out.txt -- ./app --n 3",
              "shipyard_capture -o -a -t -f out.txt -- app",
              "shipyard_capture -otu --file=o.txt -- app",
              "shipyard_capture --err --append --file o.txt -- app",
              "shipyard_capture -b -f 'my file' -- app; shipyard_capture -e -f e -- b",
              "shipyard_capture -f o \\\n   -- srun app",
              "# shipyard_capture nonsense"]:
      self.assertIsNone(capture_problem(s), s)

  def test_bad_calls(self):
    # (each message ends with the synopsis, which itself has "--" and "-f FILE": the kind is checked without it, and
    # each problem is told by its own kind only)
    cases = [("shipyard_capture -f o app", "app: --"),        # (no --: the first word not an option)
             ("shipyard_capture -f o --", "after --"),        # (nothing after --)
             ("shipyard_capture -f o -- ; x", "after --"),
             ("shipyard_capture -- app", "-f FILE"),          # (no file)
             ("shipyard_capture -f -- app", "-f: "),          # (-f with no file after it)
             ("shipyard_capture -o -e -f o -- app", "one of"),
             ("shipyard_capture -oe -f o -- app", "one of"),
             ("shipyard_capture -x -f o -- app", "-x?"),
             ("shipyard_capture --nope -f o -- app", "--nope?"),
             ("shipyard_capture -f o -- a; shipyard_capture -x -f o -- b", "-x?"),  # (the second call on the line)
             ("shipyard_capture -f 'o -- app", "quotation")]  # (an open quote)
    kinds = {k for _, k in cases}
    for s, what in cases:
      p = capture_problem("#!/bin/bash\n#SBATCH -N 1\nsrun x\n" + s + "\n")
      self.assertIsNotNone(p, s)
      self.assertIn("line 4:", p, s)
      self.assertIn(SYNOPSIS, p, s)  # (how to call it)
      said = p.replace(SYNOPSIS, "")
      self.assertEqual({k for k in kinds if k in said}, {what}, (s, p))

  def test_own_function_of_that_name(self):
    for s in ["shipyard_capture() { :; }", "function shipyard_capture { :; }", "x; shipyard_capture () { :; }"]:
      p = capture_problem("a\n" + s)
      self.assertIsNotNone(p, s)
      self.assertIn("line 2:", p, s)
      self.assertNotIn(SYNOPSIS, p, s)  # (not a call's problem: the name is taken)
    self.assertIsNone(capture_problem("my_shipyard_capture() { :; }\nmy_shipyard_capture x\n"))  # (a name of its own)

  def test_first_bad_line_reported(self):
    p = capture_problem("shipyard_capture -f o -- a\nb \\\n c\nshipyard_capture -x -f o -- a\nshipyard_capture -- a\n")
    self.assertIn("line 4", p)

  def test_add_and_strip(self):
    script = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=5\n\nmodule load x\nshipyard_capture -f out.txt -- ./app\n"
    added = add_capture(script, script_header_end)
    self.assertTrue(added.startswith("#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=5\n\n" + CAPTURE_SH), added[:200])
    self.assertTrue(added.endswith("module load x\nshipyard_capture -f out.txt -- ./app\n"))
    self.assertEqual(strip_capture(added), script)
    plain = "#!/bin/bash\n#SBATCH -N 1\nsrun app\n"
    self.assertEqual(add_capture(plain, script_header_end), plain)
    self.assertEqual(strip_capture(plain), plain)
    commented = plain + "# shipyard_capture -f o -- app\n"  # (only a comment names it: not added)
    self.assertEqual(add_capture(commented, script_header_end), commented)

  def test_strip_an_older_version(self):
    old = ("#!/bin/bash\n# shipyard_capture (added by shipyard, an older one)\nshipyard_capture() { :; }\n"
           "shipyard_capture_pl=$(cat <<'SHIPYARD_CAPTURE_PL'\nprint 1;\nSHIPYARD_CAPTURE_PL\n)\nshipyard_capture -f o -- a\n")
    self.assertEqual(strip_capture(old), "#!/bin/bash\nshipyard_capture -f o -- a\n")

  def test_parse_captures(self):
    text = ("start\t10.1\t0.5\tb\tat\tperl\tsub/out.txt\n"
            "start\t10.2\t1.0\to\t\tnoperl\tname\twith tab\n"
            "end\t10.1\t2.25\t3\n"
            "end\t99.9\t3\t0\n"           # (no such start)
            "garbage line\nstart\tshort\n"
            "start\t10.3\tx\te\tu\tperl\t/abs/e.txt\n"
            "end\t10.3\t4\t-15\n")
    c = parse_captures(text)
    self.assertEqual([x["id"] for x in c], ["10.1", "10.2", "10.3"])
    self.assertEqual(c[0], {"id": "10.1", "file": "sub/out.txt", "mode": "b", "append": True, "timestamp": True,
                            "unbuffered": False, "perl": True, "start": 0.5, "end": 2.25, "exit": 3})
    self.assertEqual((c[1]["file"], c[1]["perl"], c[1]["end"], c[1]["exit"]), ("name\twith tab", False, None, None))
    self.assertEqual((c[2]["start"], c[2]["unbuffered"], c[2]["exit"], c[2]["file"]), (None, True, -15, "/abs/e.txt"))
    self.assertEqual(parse_captures(None), [])

  def test_capture_marks(self):
    """What is before each line of a file, by the calls that wrote it."""
    call = lambda f, mode="b", flags="t", how="perl": f"start\t1\t0.1\t{mode}\t{flags}\t{how}\t{f}\n"
    both, none = {"time": True, "stream": True}, None
    for text, rel, want in [(call("run.out"), "run.out", both), (call("./a/../run.out"), "run.out", both), (call("run.out"), "other", none), (call("run.out", how="noperl"), "run.out", none),
                            (call("run.out", "o"), "run.out", {"time": True, "stream": False}), (call("run.out", "b", ""), "run.out", {"time": False, "stream": True}),
                            (call("run.out", "e", ""), "run.out", none), (call("run.out", "o", "") + call("run.out", "b", "at"), "run.out", both), ("", "run.out", none)]:
      with self.subTest(text=text, rel=rel):
        self.assertEqual(capture_marks(text, rel), want)
    for text, want in [(call("run.out"), False), (call("run.out", how="noperl"), True), (call("run.out", "b", "", "noperl"), False), (call("other", how="noperl"), False), ("", False)]:
      with self.subTest(text=text, lost=want):
        self.assertEqual(times_lost(text, "run.out"), want)


# --- capture: the function, run in bash --------------------------------------------------------------------------

HAS_PERL = shutil.which("perl") and subprocess.run(["perl", "-MIO::Select", "-e", "1"],
                                                   capture_output=True).returncode == 0


@unittest.skipUnless(shutil.which("bash") and shutil.which("mkfifo") and HAS_PERL, "needs bash, mkfifo and perl")
class CaptureRunTest(unittest.TestCase):
  def run_sh(self, body: str, d: Path | None = None, env=None):
    d = d or tmpdir(self)
    (d / "cap.sh").write_text(CAPTURE_SH)
    (d / "run.sh").write_text("source ./cap.sh\n" + textwrap.dedent(body))
    base = {k: v for k, v in os.environ.items()
            if k not in ("shipyard_t0", "PYTHONUNBUFFERED", "GFORTRAN_UNBUFFERED_PRECONNECTED")}
    r = subprocess.run(["bash", "run.sh"], cwd=d, capture_output=True, text=True, timeout=60,
                       env={**base, "TMPDIR": str(d), **(env or {})})
    return r, d

  def captures(self, d: Path):
    return parse_captures((d / MANIFEST).read_text())

  def test_both_streams_marked(self):
    r, d = self.run_sh("""\
      shipyard_capture -f both.txt -- sh -c 'echo o1; echo e1 >&2; echo o2; exit 3'; echo "rc=$?"
      """)
    self.assertEqual(r.stdout, "rc=3\n", r.stderr)
    lines = (d / "both.txt").read_text().splitlines()
    self.assertEqual([l for l in lines if l.startswith("out| ")], ["out| o1", "out| o2"])
    self.assertEqual([l for l in lines if l.startswith("err| ")], ["err| e1"])
    self.assertEqual(len(lines), 3, lines)
    [c] = self.captures(d)
    self.assertEqual((c["file"], c["mode"], c["perl"], c["exit"]), ("both.txt", "b", True, 3))
    self.assertLessEqual(c["start"], c["end"])
    self.assertEqual([p.name for p in d.iterdir() if p.name.startswith("shipyard_capture.")], [])  # (its pipes gone)

  def test_one_stream_as_a_redirect_and_append(self):
    r, d = self.run_sh("""\
      shipyard_capture -o -f out.txt -- sh -c 'echo x; echo y >&2; printf noeol'
      shipyard_capture -oa -f out.txt -- echo more
      shipyard_capture -e -f err.txt -- sh -c 'echo x; echo y >&2'
      """)
    self.assertEqual((d / "out.txt").read_text(), "x\nnoeolmore\n")
    self.assertEqual((d / "err.txt").read_text(), "y\n")
    self.assertEqual(r.stderr, "y\n")  # (the stream not captured goes where it went)
    self.assertEqual(r.stdout, "x\n")
    self.assertEqual([(c["mode"], c["append"], c["exit"]) for c in self.captures(d)], [("o", False, 0), ("o", True, 0), ("e", False, 0)])

  def test_timestamps(self):
    r, d = self.run_sh("""\
      shipyard_capture -t -f t.txt -- echo timed
      shipyard_capture -o -t -f t2.txt -- echo plain
      """)
    self.assertRegex((d / "t.txt").read_text(), r"^\d+\.\d{3} out\| timed\n$")
    self.assertRegex((d / "t2.txt").read_text(), r"^\d+\.\d{3} plain\n$")
    self.assertTrue(all(c["timestamp"] for c in self.captures(d)))

  def test_timestamps_without_time_hires(self):
    """A perl without Time::HiRes (Red Hat's, its package not installed: jureca): the same marks, the times to the ms."""
    d = tmpdir(self)
    (d / "lib" / "Time").mkdir(parents=True)
    (d / "lib" / "Time" / "HiRes.pm").write_text('die "not installed\\n";\n')
    env = {"PERL5LIB": str(d / "lib")}
    self.assertNotEqual(subprocess.run(["perl", "-MTime::HiRes", "-e", "1"], env={**os.environ, **env}, capture_output=True).returncode, 0)
    r, d = self.run_sh("shipyard_capture -t -f t.txt -- sh -c 'echo a; sleep 0.25; echo b >&2; sleep 0.25; echo c'\n", d, {**env, "shipyard_t0": f"{time.time():.3f}"})
    self.assertEqual(r.stderr, "")
    ls = [re.fullmatch(r"(\d+\.\d{3}) (out|err)\| (.)", x) for x in (d / "t.txt").read_text().splitlines()]
    self.assertEqual([(m[2], m[3]) for m in ls], [("out", "a"), ("err", "b"), ("out", "c")])
    a, b, c = (float(m[1]) for m in ls)
    self.assertTrue(0 <= a < 30 and 0.2 < b - a < 5 and 0.2 < c - b < 5, (a, b, c))
    self.assertGreater(len({x % 1 for x in (a, b, c)}), 1)  # (not whole seconds)
    [x] = self.captures(d)
    self.assertTrue(x["perl"] and x["start"] <= a and c <= x["end"], (x, a, c))

  def test_times_since_the_run_started(self):
    # (shipyard_t0: when the job script started; the lines' times and the manifest's count from it)
    t0 = f"{time.time() - 1000:.3f}"
    r, d = self.run_sh("shipyard_capture -t -f t.txt -- echo timed\n", env={"shipyard_t0": t0})
    m = re.fullmatch(r"(\d+\.\d{3}) out\| timed\n", (d / "t.txt").read_text())
    self.assertTrue(m, (d / "t.txt").read_text())
    self.assertTrue(999 <= float(m[1]) < 1100, m[1])
    [c] = self.captures(d)
    self.assertTrue(999 <= c["start"] <= c["end"] < 1100, c)

  def test_last_line_without_newline_and_unbuffered(self):
    r, d = self.run_sh("""\
      shipyard_capture -u -f p.txt -- sh -c 'echo "u=$PYTHONUNBUFFERED"; printf last'
      echo "after=${PYTHONUNBUFFERED-unset}"
      """)
    self.assertEqual(r.stdout, "after=unset\n", r.stderr)  # (-u: for the command only)
    self.assertEqual((d / "p.txt").read_text(), "out| u=1\nout| last\n")
    self.assertEqual([(c["unbuffered"], c["exit"]) for c in self.captures(d)], [(True, 0)])

  def test_without_perl_plain_redirects(self):
    r, d = self.run_sh("""\
      perl() { return 1; }
      shipyard_capture -f both.txt -- sh -c 'echo o1; echo e1 >&2; exit 4'; echo "rc=$?"
      shipyard_capture -a -f both.txt -- echo again
      """)
    self.assertEqual(r.stdout, "rc=4\n", r.stderr)
    self.assertEqual(sorted((d / "both.txt").read_text().splitlines()), ["again", "e1", "o1"])
    self.assertEqual([(c["perl"], c["exit"]) for c in self.captures(d)], [(False, 4), (False, 0)])

  def test_file_relative_to_the_run_directory(self):
    d = tmpdir(self)
    (d / "sub").mkdir()
    r, d = self.run_sh("""\
      cd sub && shipyard_capture -f x.txt -- echo hi; cd ..
      shipyard_capture -f ./sub/../y.txt -- echo hi
      """, d)
    self.assertEqual([c["file"] for c in self.captures(d)], ["sub/x.txt", "y.txt"])
    self.assertEqual((d / "sub/x.txt").read_text(), "out| hi\n")

  def test_bad_calls_not_run(self):
    r, d = self.run_sh("""\
      shipyard_capture -x -f a.txt -- touch ran1; echo "rc=$?"
      shipyard_capture -o -e -f a.txt -- touch ran2; echo "rc=$?"
      shipyard_capture -f a.txt touch ran3; echo "rc=$?"
      shipyard_capture -f nodir/a.txt -- touch ran4; echo "rc=$?"
      shipyard_capture -f; echo "rc=$?"
      """)
    self.assertEqual(r.stdout.split(), ["rc=2", "rc=2", "rc=2", "rc=1", "rc=2"])
    self.assertEqual(sorted(p.name for p in d.iterdir() if p.name.startswith("ran")), [])
    self.assertFalse((d / MANIFEST).exists())

  def test_job_script_with_the_function_added(self):
    d = tmpdir(self)
    script = ("#!/bin/bash\n#SBATCH --nodes=1\n\nshipyard_capture -f out.txt -- sh -c 'echo result 42'\n"
              "shipyard_capture -e -f err.txt -- sh -c 'echo oops >&2; exit 5' || echo \"failed $?\"\n")
    self.assertIsNone(capture_problem(script))
    (d / "job.sh").write_text(add_capture(script, script_header_end))
    r = subprocess.run(["bash", "job.sh"], cwd=d, capture_output=True, text=True, timeout=60,
                       env={**os.environ, "TMPDIR": str(d)})
    self.assertEqual(r.stdout, "failed 5\n", r.stderr)
    self.assertEqual((d / "out.txt").read_text(), "out| result 42\n")
    self.assertEqual((d / "err.txt").read_text(), "oops\n")
    c = self.captures(d)
    self.assertEqual([(x["file"], x["exit"]) for x in c], [("out.txt", 0), ("err.txt", 5)])
    self.assertNotEqual(c[0]["id"], c[1]["id"])


if __name__ == "__main__":
  unittest.main()
