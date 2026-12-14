"""Build systems (shipyard.buildsys): checking the [cmake]/[make]/[autotools]/[meson] tables, merging them layer by layer,
the commands generated from them, CMake presets, and what a project's tree says (scan_cmake, scan_make, …)."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import support  # noqa: F401  (puts src/ on sys.path)
from shipyard import buildsys as bs

# (the git that scan_cmake and make_dirs run: no system or user configuration, and never a repository above the
# temporary trees)
GIT_ENV = mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                                       "GIT_CEILING_DIRECTORIES": str(Path(tempfile.gettempdir()).resolve())})


def setUpModule():
  GIT_ENV.start()


def tearDownModule():
  GIT_ENV.stop()


def table_of(n):
  return f"codes.c.layer{n}"


def git_env():
  return {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def forget_scans(root):
  """Drop what scan_cmake / scan_project keep of a tree (a module-wide cache)."""
  for k in list(bs.SCANNED):
    if (k if isinstance(k, str) else k[1]) == str(root):
      del bs.SCANNED[k]


class Tree:
  """A small project tree in a temporary directory (a git repository if git=True: scan_cmake reads tracked files)."""

  def __init__(self, case, files, git=False, track=None):
    self.root = Path(tempfile.mkdtemp(prefix="buildsys-")).resolve()
    case.addCleanup(shutil.rmtree, str(self.root), True)
    case.addCleanup(forget_scans, self.root)
    for rel, text in files.items():
      p = self.root / rel
      p.parent.mkdir(parents=True, exist_ok=True)
      p.write_text(text)
    if git:
      subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, env=git_env())
      subprocess.run(["git", "add", "--", *(track if track is not None else files)], cwd=self.root, check=True, env=git_env())


def cmake_tokens(cmds, name="configure"):
  return [t for t, _ in cmds[name]["tokens"]]


# ---- [cmake]: the table's check -------------------------------------------------------------------------------------

class CheckCmakeTest(unittest.TestCase):
  def bad(self, t, *fragments):
    with self.assertRaises(ValueError) as cm:
      bs.check_cmake(t, "codes.c.cmake")
    msg = str(cm.exception)
    self.assertTrue(msg.startswith("codes.c.cmake"), msg)
    for f in fragments:
      self.assertIn(f, msg)
    return msg

  def test_a_full_valid_table_passes(self):
    bs.check_cmake({"generator": "Ninja", "preset": "default", "options": {"A": True, "B": 2, "C": 1.5, "D": "x",
                                                                         "K_{arch}": True},
                    "unset": ["E"], "compilers": {"CXX": "g++", "Fortran": "gfortran"}, "reset": ["cxx_flags", "args"],
                    "cxx_flags": ["-O3"], "linker_flags": ["-lm"], "args": ["--fresh"], "install": False, "tests": True},
                   "codes.c.cmake")

  def test_not_a_table(self):
    self.bad(["options"])

  def test_unknown_key(self):
    self.bad({"optoins": {}}, "optoins")

  def test_generator_must_be_a_nonempty_name(self):
    self.bad({"generator": "  "}, "generator")
    self.bad({"generator": 3}, "generator")

  def test_preset_must_be_a_nonempty_name(self):
    self.bad({"preset": ""}, "preset")

  def test_reserved_options_point_to_their_own_keys(self):
    self.bad({"options": {"CMAKE_BUILD_TYPE": "Release"}}, "build_type")
    self.bad({"options": {"CMAKE_CXX_FLAGS": "-O3"}}, "cxx_flags")
    self.bad({"options": {"CMAKE_CUDA_COMPILER": "nvcc"}}, "compilers")

  def test_option_names_and_values(self):
    self.bad({"options": {"has space": True}}, "has space")
    self.bad({"options": {"A": [1, 2]}}, "options.A")
    self.bad({"options": ["A"]}, "options")

  def test_set_and_unset_in_one_table(self):
    self.bad({"options": {"A": True}, "unset": ["A"]}, "A", "set and unset")

  def test_lists_are_lists_of_strings(self):
    self.bad({"cxx_flags": "-O3"}, "cxx_flags")
    self.bad({"args": [1]}, "args")
    self.bad({"unset": ["bad name"]}, "unset")

  def test_reset_names_an_appended_list(self):
    self.bad({"reset": ["options"]}, "reset", "options")

  def test_compilers_by_language(self):
    self.bad({"compilers": {"CPP": "g++"}}, "compilers")
    self.bad({"compilers": {"CXX": 1}}, "compilers")

  def test_install_and_tests_are_booleans(self):
    self.bad({"install": "yes"}, "install")
    self.bad({"tests": 1}, "tests")

  def test_every_appended_list_can_be_reset_and_unset_takes_a_var(self):
    self.assertIsNone(bs.check_cmake({"reset": list(bs.LISTS), "unset": ["K_{arch}"]}, "codes.c.cmake"))


class ShellWordTest(unittest.TestCase):
  def test_plain_words_and_placeholders_stay_as_they_are(self):
    for w in ("-O3", "{prefix}/lib", "a=b,c:d", "x@y%z+1"):
      self.assertEqual(bs.dq(w), w)

  def test_others_are_double_quoted_with_dollar_still_expanding(self):
    self.assertEqual(bs.dq("Unix Makefiles"), '"Unix Makefiles"')
    self.assertEqual(bs.dq("$HOME/x"), '"$HOME/x"')
    self.assertEqual(bs.dq('a"b`c\\d'), '"a\\"b\\`c\\\\d"')

  def test_quoted_words_survive_the_shell(self):
    if not shutil.which("sh"):
      self.skipTest("no sh")
    for w in ('a "quoted" `x` \\ y', "two  spaces", "semi;colon"):
      r = subprocess.run(["sh", "-c", f"printf %s {bs.dq(w)}"], capture_output=True, text=True)
      self.assertEqual(r.stdout, w)

  def test_option_text(self):
    self.assertEqual(bs.option_text(True), "ON")
    self.assertEqual(bs.option_text(False), "OFF")
    self.assertEqual(bs.option_text(3), "3")
    self.assertEqual(bs.option_text("x"), "x")


class ExpandNameTest(unittest.TestCase):
  def test_plain_name(self):
    self.assertEqual(bs.expand_name("Kokkos_ENABLE_CUDA", {}, {}, "w"), ([("Kokkos_ENABLE_CUDA", None)], None))

  def test_one_option_per_element_of_a_list_var(self):
    names, var = bs.expand_name("Kokkos_ARCH_{arch}", {}, {"arch": ["AMPERE80", "ZEN3"]}, "w")
    self.assertEqual([n for n, _ in names], ["Kokkos_ARCH_AMPERE80", "Kokkos_ARCH_ZEN3"])
    self.assertEqual(var, "arch")

  def test_an_empty_list_gives_none(self):
    self.assertEqual(bs.expand_name("K_{arch}", {}, {"arch": []}, "w"), ([], "arch"))

  def test_a_single_value_var(self):
    names, var = bs.expand_name("USE_{gpu}", {"gpu": "CUDA"}, {}, "w")
    self.assertEqual([n for n, _ in names], ["USE_CUDA"])
    self.assertIsNone(var)

  def test_errors(self):
    with self.assertRaisesRegex(ValueError, "unknown placeholder"):
      bs.expand_name("A_{nope}", {}, {}, "w")
    with self.assertRaisesRegex(ValueError, "one var with several values"):
      bs.expand_name("A_{x}_{y}", {}, {"x": ["1", "2"], "y": ["3", "4"]}, "w")
    with self.assertRaisesRegex(ValueError, "not a CMake variable name"):
      bs.expand_name("A_{v}", {"v": "has space"}, {}, "w")


# ---- [cmake]: merging the layers, and the commands ---------------------------------------------------------------------

class MergeCmakeTest(unittest.TestCase):
  def merge(self, *tables, values=None, lists=None, project=None):
    return bs.merge_cmake(list(enumerate(tables, 1)), values or {}, lists or {}, table_of, project)

  def test_defaults(self):
    st, ev = self.merge()
    self.assertEqual(st["options"], {"CMAKE_INSTALL_PREFIX": "{prefix}"})
    self.assertTrue(st["install"])
    self.assertTrue(st["tests"])
    self.assertIsNone(st["generator"])
    self.assertEqual(ev["install"][0]["action"], "default")

  def test_options_later_layer_wins_and_actions_are_recorded(self):
    st, ev = self.merge({"options": {"A": True, "B": "x"}}, {"options": {"A": False, "B": "x"}})
    self.assertEqual(st["options"]["A"], "OFF")
    self.assertEqual(st["options"]["B"], "x")
    self.assertEqual([(e["layer"], e["action"]) for e in ev["option A"]], [(1, "set"), (2, "change")])
    self.assertEqual(ev["option A"][1]["before"], "ON")
    self.assertEqual([e["action"] for e in ev["option B"]], ["set", "same"])
    self.assertEqual(bs.decided_by(ev["option A"]), 2)

  def test_unset_removes_an_option(self):
    st, ev = self.merge({"options": {"A": True}}, {"unset": ["A", "NEVER"]})
    self.assertNotIn("A", st["options"])
    self.assertEqual(ev["option A"][-1]["action"], "unset")
    self.assertEqual(ev["option A"][-1]["before"], "ON")
    self.assertIn("was not set before", ev["option NEVER"][0]["why"])

  def test_lists_append_and_reset_drops_earlier_layers(self):
    st, _ = self.merge({"cxx_flags": ["-O2"], "c_flags": ["-g"]}, {"cxx_flags": ["-march=native"]})
    self.assertEqual([x for x, _ in st["lists"]["cxx_flags"]], ["-O2", "-march=native"])
    st, ev = self.merge({"cxx_flags": ["-O2"]}, {"reset": ["cxx_flags"], "cxx_flags": ["-O3"]})
    self.assertEqual(st["lists"]["cxx_flags"], [("-O3", 2)])
    self.assertEqual([e["action"] for e in ev["cxx_flags"]], ["append", "reset", "append"])

  def test_generator_compilers_install_tests_replaced(self):
    st, ev = self.merge({"generator": "Unix Makefiles", "compilers": {"CXX": "g++"}},
                        {"generator": "Ninja", "compilers": {"CXX": "clang++"}, "install": False, "tests": False})
    self.assertEqual(st["generator"], "Ninja")
    self.assertEqual(st["compilers"], {"CXX": "clang++"})
    self.assertFalse(st["install"])
    self.assertFalse(st["tests"])
    self.assertEqual([e["action"] for e in ev["generator"]], ["set", "change"])

  def test_option_over_a_list_var(self):
    st, ev = self.merge({"options": {"Kokkos_ARCH_{arch}": True}}, lists={"arch": ["A", "B"]})
    self.assertEqual(st["options"]["Kokkos_ARCH_A"], "ON")
    self.assertEqual(st["options"]["Kokkos_ARCH_B"], "ON")
    st, ev = self.merge({"options": {"Kokkos_ARCH_{arch}": True}}, lists={"arch": []})
    self.assertFalse(any(k.startswith("Kokkos_ARCH") for k in st["options"]))
    self.assertEqual(ev["option Kokkos_ARCH_{arch}"][0]["action"], "expand")

  def test_the_project_decides_install_and_tests_by_default(self):
    project = {"found": True, "install": [], "tests": ["CMakeLists.txt:3"], "presets": {}}
    st, ev = self.merge(project=project)
    self.assertFalse(st["install"])
    self.assertTrue(st["tests"])
    st, _ = self.merge({"install": True}, project=project)
    self.assertTrue(st["install"])

  def test_unset_over_a_list_var_removes_each_option(self):
    st, ev = self.merge({"options": {"K_{arch}": True, "KEEP": 1}}, {"unset": ["K_{arch}"]}, lists={"arch": ["X", "Y"]})
    self.assertEqual(set(st["options"]), {"CMAKE_INSTALL_PREFIX", "KEEP"})
    self.assertEqual([e["action"] for e in ev["option K_Y"]], ["set", "unset"])

  def test_same_values_again_are_same_not_change(self):
    st, ev = self.merge({"compilers": {"C": "gcc"}, "install": True}, {"compilers": {"C": "gcc"}, "install": True})
    self.assertEqual([e["action"] for e in ev["compiler C"]], ["set", "same"])
    self.assertEqual([e["action"] for e in ev["install"]], ["default", "same", "same"])
    self.assertEqual(bs.decided_by(ev["compiler C"]), 2)

  def test_decided_by_without_a_deciding_event(self):
    self.assertEqual(bs.decided_by([{"layer": 3, "action": "append"}]), 3)
    self.assertIsNone(bs.decided_by([]))


class CmakeCommandsTest(unittest.TestCase):
  def commands(self, *tables, build_type=False, study=False, project=None):
    st, _ = bs.merge_cmake(list(enumerate(tables, 1)), {}, {}, table_of, project)
    return bs.cmake_commands(st, build_type, study)

  def test_default_commands(self):
    c = self.commands()
    self.assertEqual(cmake_tokens(c), ["cmake -S {src} -B {build}", "-DCMAKE_INSTALL_PREFIX={prefix}"])
    self.assertEqual(c["build"]["text"], "cmake --build {build} -j {jobs}")
    self.assertIn("--target {build_target}", c["build_target"]["text"])
    self.assertEqual(c["install"]["text"], "cmake --install {build}")
    self.assertTrue(c["test"]["text"].startswith("ctest --test-dir {build}"))
    self.assertIn("-R {test_target}", c["test_target"]["text"])
    self.assertIsNotNone(c["list_targets"])
    self.assertIsNotNone(c["list_tests"])

  def test_configure_from_the_layers(self):
    c = self.commands({"generator": "Unix Makefiles", "options": {"A": True, "S": "a b"}, "compilers": {"CXX": "g++"},
                       "cxx_flags": ["-O2"], "args": ["--fresh"]},
                      {"cxx_flags": ["-march=native"], "linker_flags": ["-lm"]}, build_type=True, study=True)
    toks = cmake_tokens(c)
    self.assertIn('-G "Unix Makefiles"', toks)
    self.assertIn("{cmake_build_type}", toks)
    self.assertIn("-DCMAKE_CXX_COMPILER=g++", toks)
    self.assertIn("-DA=ON", toks)
    self.assertIn('-DS="a b"', toks)
    self.assertIn('-DCMAKE_CXX_FLAGS="-O2 -march=native"', toks)
    self.assertIn("-DCMAKE_EXE_LINKER_FLAGS=-lm", toks)
    self.assertIn("--fresh", toks)
    self.assertEqual(toks[-1], "{study_cmake_args}")
    self.assertEqual(c["configure"]["text"], " \\\n  ".join(toks))
    keys = dict((t, k) for t, k in c["configure"]["tokens"])
    self.assertEqual(keys["-DA=ON"], "option A")
    self.assertEqual(keys["-DCMAKE_CXX_COMPILER=g++"], "compiler CXX")

  def test_no_build_type_and_study_placeholders_unless_asked(self):
    toks = cmake_tokens(self.commands())
    self.assertNotIn("{cmake_build_type}", toks)
    self.assertNotIn("{study_cmake_args}", toks)

  def test_install_and_tests_off_drop_their_commands(self):
    c = self.commands({"install": False, "tests": False})
    for k in ("install", "test", "test_target", "list_tests"):
      self.assertIsNone(c[k], k)
    self.assertIsNotNone(c["build"])
    self.assertIsNotNone(c["list_targets"])

  def test_unset_option_is_not_on_the_command(self):
    toks = cmake_tokens(self.commands({"options": {"A": True}}, {"unset": ["A"]}))
    self.assertFalse(any(t.startswith("-DA=") for t in toks))

  def test_an_empty_value_and_a_float_on_the_command(self):
    toks = cmake_tokens(self.commands({"options": {"E": "", "F": 1.5}}))
    self.assertIn('-DE=""', toks)  # (an empty word, not -DE= followed by the next one)
    self.assertIn("-DF=1.5", toks)


# ---- CMake presets ----------------------------------------------------------------------------------------------------

PRESETS = {
  "version": 3,
  "include": ["more/presets.json"],
  "configurePresets": [
    {"name": "base", "hidden": True, "generator": "Ninja", "cacheVariables": {"A": "base", "B": True, "GONE": None},
     "environment": {"E1": "1"}},
    {"name": "other", "hidden": True, "cacheVariables": {"A": "other", "O": {"type": "STRING", "value": "o"}},
     "generator": "Unix Makefiles"},
    {"name": "dev", "inherits": ["base", "other"], "cacheVariables": {"C": False, "CMAKE_INSTALL_PREFIX": "/opt/x"},
     "environment": {"E2": "2"}},
    {"name": "child", "inherits": "dev", "generator": "Ninja Multi-Config", "cacheVariables": {"A": "child"}},
  ],
}
INCLUDED = {"version": 3, "configurePresets": [{"name": "incl", "cacheVariables": {"I": "1"}}]}


class PresetsTest(unittest.TestCase):
  def tree(self, user=None):
    files = {"CMakeLists.txt": "project(p)\n", "CMakePresets.json": json.dumps(PRESETS),
             "more/presets.json": json.dumps(INCLUDED)}
    if user is not None:
      files["CMakeUserPresets.json"] = json.dumps(user)
    return Tree(self, files)

  def test_configure_presets_with_includes(self):
    ps = bs.configure_presets(self.tree().root)
    self.assertEqual(set(ps), {"base", "other", "dev", "child", "incl"})
    self.assertEqual(bs.visible_presets(ps), ["child", "dev", "incl"])

  def test_resolve_inherits_first_parent_wins_own_values_win(self):
    ps = {p["name"]: p for p in PRESETS["configurePresets"]}
    r = bs.resolve_preset(ps, "dev")
    self.assertEqual(r["cacheVariables"]["A"], "base")  # (CMake: the first preset of inherits wins)
    self.assertEqual(r["cacheVariables"]["B"], "ON")
    self.assertEqual(r["cacheVariables"]["C"], "OFF")
    self.assertEqual(r["cacheVariables"]["O"], "o")
    self.assertNotIn("GONE", r["cacheVariables"])
    self.assertEqual(r["generator"], "Ninja")
    self.assertEqual(r["environment"], {"E1": "1", "E2": "2"})
    self.assertEqual(r["from"], ["dev", "base", "other"])
    r = bs.resolve_preset(ps, "child")
    self.assertEqual(r["cacheVariables"]["A"], "child")
    self.assertEqual(r["generator"], "Ninja Multi-Config")
    self.assertEqual(r["from"][0], "child")
    self.assertIn("base", r["from"])

  def test_inheritance_loop_terminates(self):
    ps = {"a": {"name": "a", "inherits": "b", "cacheVariables": {"X": "a"}},
          "b": {"name": "b", "inherits": "a", "cacheVariables": {"Y": "b"}}}
    r = bs.resolve_preset(ps, "a")
    self.assertEqual(r["cacheVariables"]["X"], "a")
    self.assertEqual(r["cacheVariables"]["Y"], "b")

  def test_scan_reads_presets_and_user_presets(self):
    t = self.tree(user={"version": 3, "configurePresets": [{"name": "mine"}, {"name": "alsomine"}]})
    p = bs.scan_cmake(t.root, max_age=0)
    self.assertIn("dev", p["presets"])
    self.assertIn("incl", p["presets"])
    self.assertEqual(p["user_presets"], ["alsomine", "mine"])
    self.assertIsNone(p["error"])

  def test_scan_reports_a_broken_presets_file(self):
    t = Tree(self, {"CMakeLists.txt": "project(p)\n", "CMakePresets.json": "{ not json"})
    p = bs.scan_cmake(t.root, max_age=0)
    self.assertTrue(p["found"])
    self.assertEqual(p["presets"], {})
    self.assertTrue(p["error"].startswith("CMakePresets.json:"), p["error"])

  def test_scan_reports_a_broken_user_presets_file_and_keeps_the_others(self):
    t = Tree(self, {"CMakeLists.txt": "project(p)\n", "CMakePresets.json": json.dumps(INCLUDED), "CMakeUserPresets.json": "["})
    p = bs.scan_cmake(t.root, max_age=0)
    self.assertEqual(set(p["presets"]), {"incl"})
    self.assertEqual(p["user_presets"], [])
    self.assertTrue(p["error"].startswith("CMakeUserPresets.json:"), p["error"])

  def test_no_presets_file_is_no_error(self):
    p = bs.scan_cmake(Tree(self, {"CMakeLists.txt": "project(p)\n"}).root, max_age=0)
    self.assertEqual((p["presets"], p["user_presets"], p["error"]), ({}, [], None))

  def test_an_include_loop_ends(self):
    t = Tree(self, {"CMakePresets.json": json.dumps({"version": 4, "include": ["CMakePresets.json"],
                                                     "configurePresets": [{"name": "self"}, {"hidden": True}]})})
    self.assertEqual(set(bs.configure_presets(t.root)), {"self"})  # (and a preset without a name is left out)

  def test_nested_includes_are_relative_to_the_file_that_includes_them(self):
    # (as CMake: more/a.json's "b.json" is more/b.json; "../c.json" the top's c.json)
    t = Tree(self, {"CMakeLists.txt": "project(p)\n",
                    "CMakePresets.json": json.dumps({"version": 4, "include": ["more/a.json", "c.json"],
                                                     "configurePresets": [{"name": "top"}]}),
                    "more/a.json": json.dumps({"version": 4, "include": ["b.json", "../d.json"],
                                               "configurePresets": [{"name": "a"}]}),
                    "more/b.json": json.dumps({"version": 4, "configurePresets": [{"name": "b"}]}),
                    "c.json": json.dumps({"version": 4, "configurePresets": [{"name": "c"}]}),
                    "d.json": json.dumps({"version": 4, "configurePresets": [{"name": "d"}]})})
    self.assertEqual(set(bs.configure_presets(t.root)), {"top", "a", "b", "c", "d"})
    p = bs.scan_cmake(t.root, max_age=0)
    self.assertIsNone(p["error"])
    self.assertEqual(set(p["presets"]), {"top", "a", "b", "c", "d"})

  def merge(self, *tables, user=None):
    project = bs.scan_cmake(self.tree(user=user).root, max_age=0)
    return bs.merge_cmake(list(enumerate(tables, 1)), {}, {}, table_of, project)

  def test_a_preset_in_the_configure_command(self):
    st, ev = self.merge({"preset": "dev", "options": {"B": False, "NEW": 1}})
    c = bs.cmake_commands(st, False, False)
    toks = cmake_tokens(c)
    self.assertIn("--preset dev", toks)
    self.assertNotIn("-DA=base", toks)  # (the preset sets it: not repeated)
    self.assertIn("-DB=OFF", toks)  # (an option of a layer wins over the preset's)
    self.assertIn("-DNEW=1", toks)
    self.assertIn("-DCMAKE_INSTALL_PREFIX={prefix}", toks)  # (shipyard's install directory wins over the preset's)
    self.assertFalse(any(t.startswith("-G") for t in toks))  # (the preset's generator)
    self.assertEqual(st["generator"], "Ninja")
    self.assertEqual(ev["option CMAKE_INSTALL_PREFIX"][0]["action"], "preset")
    self.assertEqual(bs.decided_by(ev["option CMAKE_INSTALL_PREFIX"]), None)
    self.assertEqual(ev["preset environment"][0]["value"], ["E1=1", "E2=2"])

  def test_a_layer_generator_wins_over_the_preset(self):
    st, _ = self.merge({"preset": "dev"}, {"generator": "Unix Makefiles"})
    self.assertIn('-G "Unix Makefiles"', cmake_tokens(bs.cmake_commands(st, False, False)))

  def test_the_later_layer_chooses_the_preset(self):
    st, ev = self.merge({"preset": "dev"}, {"preset": "child"})
    self.assertEqual(st["preset"], "child")
    self.assertEqual([e["action"] for e in ev["preset"]], ["set", "change"])
    self.assertEqual(st["options"]["A"], "child")

  def test_unknown_hidden_and_user_only_presets_are_refused(self):
    with self.assertRaises(ValueError) as cm:
      self.merge({"preset": "nope"})
    msg = str(cm.exception)
    self.assertTrue(msg.startswith("codes.c.layer1.cmake.preset: nope"), msg)
    self.assertIn("it has:", msg)
    listed = msg.split("it has:", 1)[1].strip(" )").split(", ")
    self.assertEqual(listed, ["child", "dev", "incl"])  # (the ones one can choose: not the hidden ones)
    with self.assertRaisesRegex(ValueError, "hidden"):
      self.merge({"preset": "base"})
    with self.assertRaisesRegex(ValueError, "CMakeUserPresets.json"):
      self.merge({"preset": "mine"}, user={"version": 3, "configurePresets": [{"name": "mine"}]})

  def test_a_preset_variable_cannot_be_unset(self):
    with self.assertRaisesRegex(ValueError, "set by the preset"):
      self.merge({"preset": "dev", "unset": ["A"]})


# ---- what a CMake project declares ------------------------------------------------------------------------------------

TOP = """cmake_minimum_required(VERSION 3.16)
project(p CXX)
option(WITH_MPI "Use MPI" ON)
option(WITH_CUDA "Use CUDA")
cmake_dependent_option(WITH_NCCL "Use NCCL" ON "WITH_CUDA" OFF)
set(BLOCK_SIZE "64" CACHE STRING "The block size")
set(${PROJECT_NAME}_X 1 CACHE STRING "not a fixed name")
add_subdirectory(src)
enable_testing()
install(TARGETS p)
"""
SUB = """option(WITH_MPI "declared again" OFF)
option(SUB_OPT "in a subdirectory" OFF)
add_test(NAME t COMMAND p)
"""


class ScanCmakeTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    if not shutil.which("git"):
      raise unittest.SkipTest("git is not installed")

  def test_options_declared_in_tracked_files(self):
    t = Tree(self, {"CMakeLists.txt": TOP, "src/CMakeLists.txt": SUB, "untracked/CMakeLists.txt": 'option(UNTRACKED "x" ON)\n'},
             git=True, track=["CMakeLists.txt", "src/CMakeLists.txt"])
    p = bs.scan_cmake(t.root, max_age=0)
    self.assertTrue(p["found"])
    self.assertEqual(p["files"], 2)
    opts = {o["name"]: o for o in p["options"]}
    self.assertEqual(set(opts), {"WITH_MPI", "WITH_CUDA", "WITH_NCCL", "BLOCK_SIZE", "SUB_OPT"})
    self.assertEqual(opts["WITH_MPI"]["default"], "ON")  # (the first declaration wins)
    self.assertEqual(opts["WITH_MPI"]["help"], "Use MPI")
    self.assertEqual(opts["WITH_MPI"]["at"], "CMakeLists.txt:3")
    self.assertEqual(opts["WITH_CUDA"]["default"], "OFF")
    self.assertEqual(opts["WITH_CUDA"]["type"], "BOOL")
    self.assertEqual((opts["BLOCK_SIZE"]["default"], opts["BLOCK_SIZE"]["type"]), ("64", "STRING"))
    self.assertEqual(opts["SUB_OPT"]["at"], "src/CMakeLists.txt:2")
    self.assertEqual(p["install"], ["CMakeLists.txt:10"])
    self.assertIn("CMakeLists.txt:9", p["tests"])
    self.assertIn("src/CMakeLists.txt:3", p["tests"])

  def test_no_install_rules_nor_tests(self):
    t = Tree(self, {"CMakeLists.txt": "project(p)\nadd_executable(p main.cpp)\n"}, git=True)
    p = bs.scan_cmake(t.root, max_age=0)
    self.assertEqual((p["install"], p["tests"]), ([], []))
    st, _ = bs.merge_cmake([], {}, {}, table_of, p)
    c = bs.cmake_commands(st, False, False)
    self.assertIsNone(c["install"])
    self.assertIsNone(c["test"])

  def test_not_a_cmake_project(self):
    t = Tree(self, {"Makefile": "all:\n\ttrue\n"})
    p = bs.scan_cmake(t.root, max_age=0)
    self.assertFalse(p["found"])
    self.assertEqual(p["options"], [])

  def test_kept_for_max_age(self):
    t = Tree(self, {"CMakeLists.txt": 'option(A "a" ON)\n'}, git=True)
    self.assertEqual([o["name"] for o in bs.scan_cmake(t.root)["options"]], ["A"])
    (t.root / "CMakeLists.txt").write_text('option(B "b" ON)\n')
    self.assertEqual([o["name"] for o in bs.scan_cmake(t.root, max_age=3600)["options"]], ["A"])
    self.assertEqual([o["name"] for o in bs.scan_cmake(t.root, max_age=0)["options"]], ["B"])


# ---- CMake's cache against the configure command -----------------------------------------------------------------------

CACHE = """# This is the CMakeCache file.
//Use MPI
WITH_MPI:BOOL=ON

//Path to a program.
CMAKE_CXX_COMPILER:FILEPATH=/usr/bin/g++
CMAKE_CXX_COMPILER-ADVANCED:INTERNAL=1
//No help, variable specified on the command line.
TYPO:UNINITIALIZED=1
CMAKE_CUDA_ARCHITECTURES:UNINITIALIZED=80
BLOCK_SIZE:STRING=64
"NAME WITH SPACE":STRING=x
p_BINARY_DIR:STATIC=/b
CMAKE_CACHEFILE_DIR:INTERNAL=/b
"""


class CacheTest(unittest.TestCase):
  def test_parse_cache(self):
    e = {x["name"]: x for x in bs.parse_cache(CACHE)}
    self.assertEqual(set(e), {"WITH_MPI", "CMAKE_CXX_COMPILER", "TYPO", "CMAKE_CUDA_ARCHITECTURES", "BLOCK_SIZE", "NAME WITH SPACE"})
    self.assertEqual((e["WITH_MPI"]["type"], e["WITH_MPI"]["value"], e["WITH_MPI"]["help"]), ("BOOL", "ON", "Use MPI"))
    self.assertTrue(e["CMAKE_CXX_COMPILER"]["advanced"])
    self.assertFalse(e["WITH_MPI"]["advanced"])
    self.assertEqual(e["BLOCK_SIZE"]["help"], "")

  def test_cache_bool(self):
    for v in ("on", "TRUE", "yes", "1", True):
      self.assertEqual(bs.cache_bool(v), "ON")
    for v in ("off", "False", "0", "", "N"):
      self.assertEqual(bs.cache_bool(v), "OFF")
    self.assertEqual(bs.cache_bool("64"), "64")

  def test_compare(self):
    configure = ("cmake -S {src} -B {build} \\\n  -DWITH_MPI:BOOL=true -D BLOCK_SIZE=128 -DCMAKE_CXX_COMPILER=g++ "
                 "-DTYPO=1 -DCMAKE_CUDA_ARCHITECTURES=80 -DNEW=1 -DHOME_DIR=$HOME")
    out = {x["name"]: x for x in bs.cache_compare(configure, bs.parse_cache(CACHE) + [{"name": "HOME_DIR", "type": "PATH", "value": "/h"}],
                                                  preset={"BLOCK_SIZE": "1", "FROM_PRESET": "y"})}
    self.assertEqual(out["WITH_MPI"]["state"], "same")  # (true and ON: one truth value)
    self.assertEqual(out["BLOCK_SIZE"]["state"], "differs")  # (-D NAME=… as two words; the -D wins over the preset)
    self.assertEqual(out["BLOCK_SIZE"]["asked"], "128")
    self.assertEqual(out["CMAKE_CXX_COMPILER"]["state"], "same")  # (the full path of g++)
    self.assertEqual(out["TYPO"]["state"], "undeclared")
    self.assertEqual(out["CMAKE_CUDA_ARCHITECTURES"]["state"], "same")  # (CMake's own: no declaration needed)
    self.assertEqual(out["NEW"]["state"], "missing")
    self.assertEqual(out["HOME_DIR"]["state"], "shell")
    self.assertEqual(out["FROM_PRESET"]["state"], "missing")
    self.assertEqual(out["FROM_PRESET"]["asked"], "y")

  def test_compare_a_compiler_given_by_another_path(self):
    out = bs.cache_compare("cmake -DCMAKE_CXX_COMPILER=/opt/bin/g++", bs.parse_cache(CACHE))
    self.assertEqual(out[0]["state"], "differs")

  def test_compare_a_preset_value_in_the_cache(self):
    out = bs.cache_compare("cmake --preset dev", bs.parse_cache("P:STRING=v\nQ:STRING=old\n"), preset={"P": "v", "Q": "new"})
    self.assertEqual({x["name"]: x["state"] for x in out}, {"P": "same", "Q": "differs"})

  def test_compare_a_command_the_shell_cannot_split(self):
    out = bs.cache_compare('cmake -DA=x -DB="unterminated', bs.parse_cache("A:STRING=x\n"))
    self.assertEqual(out[0]["name"], "A")
    self.assertEqual(out[0]["state"], "same")


# ---- make, autotools, meson: the tables' check ----------------------------------------------------------------------

class CheckSystemTest(unittest.TestCase):
  def bad(self, system, t, *fragments):
    with self.assertRaises(ValueError) as cm:
      bs.check_system(system, t, f"codes.c.{system}")
    msg = str(cm.exception)
    self.assertTrue(msg.startswith(f"codes.c.{system}"), msg)
    for f in fragments:
      self.assertIn(f, msg)

  def test_not_a_table(self):
    self.bad("meson", ["options"])
    self.bad("autotools", "x")
    for t in (5, "dirs", "abc", ["x"], ["dirs"]):  # (make: checked as a table before its dirs)
      self.bad("make", t, "a table")

  def test_valid_tables(self):
    bs.check_system("make", {"variables": {"OPT": "-O3", "N_{x}": 1}, "environment": {"E": True}, "cflags": ["-g"],
                             "dir": "src", "file": "Makefile.gnu", "targets": ["a"], "install": False, "prefix_var": "PREFIX",
                             "programs": ["bin/a"], "unset": ["X"], "reset": ["cflags"]}, "w")
    bs.check_system("make", {"variables": {"V": 1}, "dirs": {"main": {"targets": ["m"], "skip": False},
                                                             "devel/quda": {"programs": ["q"]}}}, "w")
    bs.check_system("autotools", {"enable": {"shared": True}, "with": {"mpi": "/opt/mpi"}, "args": ["--x"], "bootstrap": True}, "w")
    bs.check_system("meson", {"options": {"b": False}, "cpp_args": ["-O3"], "backend": "ninja", "tests": False}, "w")

  def test_unknown_key_per_system(self):
    self.bad("make", {"options": {}}, "options")
    self.bad("meson", {"variables": {}}, "variables")
    self.bad("autotools", {"dirs": {}}, "dirs")

  def test_scalar_and_list_types(self):
    self.bad("make", {"dir": " "}, "dir")
    self.bad("make", {"targets": "all"}, "targets")
    self.bad("make", {"install": "yes"}, "install")
    self.bad("make", {"cflags": "-O3"}, "cflags")
    self.bad("meson", {"reset": ["options"]}, "reset")
    self.bad("autotools", {"enable": {"x": [1]}}, "enable.x")

  def test_make_specifics(self):
    self.bad("make", {"variables": {"A": "1"}, "environment": {"A": "2"}}, "A", "both")
    self.bad("make", {"programs": ["/usr/bin/x"]}, "programs")
    self.bad("make", {"headers": ["../x.h"]}, "headers")

  def test_make_dirs(self):
    self.bad("make", {"dirs": {"main": {}}, "targets": ["a"]}, "targets", "dirs")
    self.bad("make", {"dirs": {"../up": {}}}, "../up")
    self.bad("make", {"dirs": {"/abs": {}}}, "/abs")
    self.bad("make", {"dirs": {"main": {"dir": "x"}}}, "dirs.main", "dir")
    self.bad("make", {"dirs": {"main": {"skip": "yes"}}}, "skip")
    self.bad("make", {"dirs": {"main": {"cflags": "-O3"}}}, "dirs.main.cflags")
    self.bad("make", {"dirs": ["main"]}, "dirs")


class FlagsTest(unittest.TestCase):
  def test_check_flags(self):
    bs.check_flags({"cxx": ["-O3"], "ld": []}, "machines.m.flags")
    with self.assertRaisesRegex(ValueError, "'cpp'"):
      bs.check_flags({"cpp": ["-O3"]}, "machines.m.flags")
    with self.assertRaisesRegex(ValueError, r"flags\.cxx"):
      bs.check_flags({"cxx": "-O3"}, "machines.m.flags")
    with self.assertRaises(ValueError):
      bs.check_flags(["-O3"], "machines.m.flags")

  def test_machine_flags_into_each_system(self):
    flags = {"cxx": ["-O3"], "ld": ["-lm"], "cuda": ["-arch=sm_80"], "c": []}
    t, kinds = bs.machine_flags_table("cmake", flags)
    self.assertEqual(t, {"cxx_flags": ["-O3"], "linker_flags": ["-lm"], "cuda_flags": ["-arch=sm_80"]})
    self.assertEqual(kinds["linker_flags"], "ld")
    t, _ = bs.machine_flags_table("meson", flags)
    self.assertEqual(t, {"cpp_args": ["-O3"], "c_link_args": ["-lm"], "cpp_link_args": ["-lm"]})  # (meson has no cuda list)
    t, _ = bs.machine_flags_table("make", flags)
    self.assertEqual(t, {"cxxflags": ["-O3"], "ldflags": ["-lm"]})
    t, kinds = bs.machine_flags_table("autotools", {"fortran": ["-O2"]})
    self.assertEqual((t, kinds), ({"fflags": ["-O2"]}, {"fflags": "fortran"}))
    self.assertEqual(bs.machine_flags_table("custom", flags), ({}, {}))

  def test_machine_flags_come_first_and_reset_drops_them(self):
    pre, _ = bs.machine_flags_table("cmake", {"cxx": ["-march=native"]})
    st, _ = bs.merge_cmake([(0, pre), (1, {"cxx_flags": ["-O3"]})], {}, {}, table_of)
    self.assertIn('-DCMAKE_CXX_FLAGS="-march=native -O3"', cmake_tokens(bs.cmake_commands(st, False, False)))
    st, _ = bs.merge_cmake([(0, pre), (1, {"reset": ["cxx_flags"], "cxx_flags": ["-O3"]})], {}, {}, table_of)
    self.assertIn("-DCMAKE_CXX_FLAGS=-O3", cmake_tokens(bs.cmake_commands(st, False, False)))


# ---- make --------------------------------------------------------------------------------------------------------------

def fixed_scan(defaults=None, warnings=None):
  return lambda given: {"found": True, "path": "/src", "facts": [], "defaults": defaults or {}, "warnings": warnings or {}, "names": []}


class MakeTest(unittest.TestCase):
  def commands(self, *tables, scan=None):
    st, ev, _ = bs.merge_system("make", list(enumerate(tables, 1)), {}, {}, table_of, scan or fixed_scan())
    return bs.system_commands("make", st, None), st, ev

  def test_maps_lists_and_scalars_merge(self):
    c, st, ev = self.commands({"variables": {"OPT": "-O2", "N": 1}, "cflags": ["-g"], "targets": ["a"]},
                              {"variables": {"OPT": "-O3"}, "cflags": ["-Wall"], "targets": ["b", "c"], "unset": ["N"]})
    self.assertEqual(st["maps"]["variables"], {"OPT": "-O3"})
    self.assertEqual([x for x, _ in st["lists"]["cflags"]], ["-g", "-Wall"])
    self.assertEqual(st["scalars"]["targets"], ["b", "c"])  # (replaced, not appended)
    self.assertEqual([e["action"] for e in ev["variable OPT"]], ["set", "change"])
    self.assertEqual(c["build"]["text"], 'CFLAGS="-g -Wall" make -j {jobs} OPT=-O3 b c')
    self.assertIsNone(c["configure"])

  def test_a_name_moves_between_variables_and_environment(self):
    _, st, ev = self.commands({"variables": {"CC": "gcc"}}, {"environment": {"CC": "clang"}})
    self.assertEqual(st["maps"], {"variables": {}, "environment": {"CC": "clang"}})
    self.assertEqual(ev["variable CC"][-1]["action"], "unset")

  def test_dir_file_install_and_tests(self):
    c, _, _ = self.commands({"dir": "src", "file": "Makefile.gnu", "prefix_var": "PREFIX", "install": True, "tests": True,
                             "test_target": "check", "programs": ["prog"], "headers": ["inc/a.h"]})
    self.assertEqual(c["build"]["text"], "make -C src -f Makefile.gnu -j {jobs}")
    self.assertEqual(c["build_target"]["text"], "make -C src -f Makefile.gnu -j {jobs} {build_target}")
    lines = c["install"]["text"].split("\n")
    self.assertEqual(lines[0], "make -C src -f Makefile.gnu PREFIX={prefix} install")
    self.assertIn("mkdir -p {prefix}/bin && cp -v src/prog {prefix}/bin/", lines)
    self.assertIn("mkdir -p {prefix}/include && cp -v src/inc/a.h {prefix}/include/", lines)
    self.assertEqual(c["test"]["text"], "make -C src -f Makefile.gnu check")

  def test_install_without_install_target_only_copies(self):
    c, _, _ = self.commands({"install": False, "programs": ["a", "b"]})
    self.assertEqual(c["install"]["text"], "mkdir -p {prefix}/bin && cp -v a b {prefix}/bin/")
    c, _, _ = self.commands({"install": False})
    self.assertIsNone(c["install"])
    self.assertIsNone(c["test"])

  def test_the_project_gives_the_defaults(self):
    scan = fixed_scan({"install": (True, "has install"), "tests": (True, "has check"), "test_target": ("check", "x"),
                       "prefix_var": ("prefix", "y")})
    c, st, ev = self.commands({}, scan=scan)
    self.assertEqual(c["install"]["text"], "make prefix={prefix} install")
    self.assertEqual(c["test"]["text"], "make check")
    self.assertEqual(ev["install"][0]["action"], "default")
    c, _, _ = self.commands({"tests": False}, scan=scan)
    self.assertIsNone(c["test"])

  def test_project_warnings_only_when_relevant(self):
    scan = fixed_scan(warnings={"cflags": "sets CFLAGS itself", "cxxflags": "sets CXXFLAGS itself"})
    _, _, ev = self.commands({"cflags": ["-O3"]}, scan=scan)
    self.assertEqual(ev["cflags"][-1]["action"], "note")
    self.assertNotIn("cxxflags", ev)

  def test_unset_of_a_name_never_set_and_names_over_a_list_var(self):
    st, ev, _ = bs.merge_system("make", [(1, {"unset": ["NOPE"], "variables": {"A_{x}": 1}, "install": True,
                                              "install_target": "install-all"})], {}, {"x": ["p", "q"]}, table_of, fixed_scan())
    self.assertEqual([e["action"] for e in ev["variable NOPE"]], ["unset"])
    self.assertEqual(st["maps"]["variables"], {"A_p": 1, "A_q": 1})
    self.assertEqual(bs.system_commands("make", st, None)["install"]["text"], "make A_p=1 A_q=1 install-all")

  def test_a_long_command_a_part_per_line(self):
    c, _, _ = self.commands({"variables": {f"VARIABLE_{i}": "some-long-value" for i in range(5)}})
    text = c["build"]["text"]
    self.assertIn(" \\\n  ", text)
    self.assertTrue(text.startswith("make -j {jobs} \\\n  VARIABLE_0=some-long-value"))
    self.assertEqual(len(text.split(" \\\n  ")), 6)


class MakeDirsTest(unittest.TestCase):
  def merge(self, *tables, scan=None):
    return bs.merge_system("make", list(enumerate(tables, 1)), {}, {}, table_of, scan or fixed_scan())

  def test_one_make_call_per_directory_in_order(self):
    st, ev, pj = self.merge({"variables": {"V": "1"}, "dirs": {"main": {"targets": ["m"], "programs": ["m"]},
                                                               "lib": {"targets": ["l"], "variables": {"V": "2"}}}})
    self.assertEqual([d for d, _ in st["dirs"]], ["main", "lib"])
    c = bs.system_commands("make", st, None)
    self.assertEqual(c["build"]["text"].split("\n"), ["make -C main -j {jobs} V=1 m", "make -C lib -j {jobs} V=2 l"])
    self.assertEqual(c["install"]["text"], "mkdir -p {prefix}/bin && cp -v main/m {prefix}/bin/")
    self.assertIn("main: variable V", ev)
    self.assertEqual(pj["dirs"], ["main", "lib"])

  def test_a_build_of_some_targets_goes_to_the_directory_naming_it(self):
    st, _, _ = self.merge({"dirs": {"main": {"targets": ["m"]}, "lib": {"targets": ["l1", "l2"]}}})
    script = bs.system_commands("make", st, None)["build_target"]["text"]
    self.assertIn("for t in {build_target}", script)
    if not shutil.which("bash"):
      self.skipTest("no bash")
    # (run the dispatch with make replaced by echo, in an empty directory: each target in its directory; an unknown one fails)
    empty = Tree(self, {}).root
    run = lambda targets: subprocess.run(["bash", "-c", "make() { echo \"make $*\"; }\n" + script.replace("{build_target}", targets)
                                          .replace("{jobs}", "2")], capture_output=True, text=True, cwd=empty, timeout=30)
    r = run("l2 m")
    self.assertEqual(r.returncode, 0, r.stderr)
    self.assertEqual(r.stdout.splitlines(), ["make -C lib -j 2 l2", "make -C main -j 2 m"])
    r = run("nope")
    self.assertNotEqual(r.returncode, 0)
    self.assertIn("nope", r.stderr)

  def test_skip_leaves_a_directory_out_and_a_later_layer_takes_it_back(self):
    st, ev, _ = self.merge({"dirs": {"main": {"targets": ["m"]}, "lib": {"targets": ["l"]}}}, {"dirs": {"lib": {"skip": True}}})
    self.assertEqual([d for d, _ in st["dirs"]], ["main"])
    c = bs.system_commands("make", st, None)
    self.assertEqual(c["build"]["text"], "make -C main -j {jobs} m")  # (one call: as a single Makefile)
    self.assertEqual(c["build_target"]["text"], "make -C main -j {jobs} {build_target}")
    st, _, _ = self.merge({"dirs": {"main": {}, "lib": {}}}, {"dirs": {"lib": {"skip": True}}}, {"dirs": {"lib": {"skip": False}}})
    self.assertEqual([d for d, _ in st["dirs"]], ["main", "lib"])

  def test_a_directory_table_wins_over_the_top_of_its_layer_and_later_layers_win(self):
    st, _, _ = self.merge({"variables": {"V": "top"}, "dirs": {"a": {"variables": {"V": "dir"}}, "b": {}}},
                          {"variables": {"V": "later"}})
    d = dict(st["dirs"])
    self.assertEqual(d["a"]["maps"]["variables"]["V"], "later")
    self.assertEqual(d["b"]["maps"]["variables"]["V"], "later")
    st, _, _ = self.merge({"variables": {"V": "top"}, "dirs": {"a": {"variables": {"V": "dir"}}, "b": {}}})
    d = dict(st["dirs"])
    self.assertEqual((d["a"]["maps"]["variables"]["V"], d["b"]["maps"]["variables"]["V"]), ("dir", "top"))

  def test_top_level_dir_settings_with_dirs_are_refused(self):
    with self.assertRaisesRegex(ValueError, "targets"):
      self.merge({"dirs": {"a": {}}}, {"targets": ["x"]})

  def test_the_scan_is_given_each_directory(self):
    seen = []

    def scan(given):
      seen.append(given.get("dir"))
      return fixed_scan()(given)
    self.merge({"dirs": {"main": {}, "devel/quda": {}}}, scan=scan)
    self.assertIn("main", seen)
    self.assertIn("devel/quda", seen)

  def test_configured_targets(self):
    code = {"targets": ["t0"], "make": {"targets": ["a"], "dirs": {"main": {"targets": ["m"]}}},
            "variants": {"v": {"targets": ["t1"], "make": {"dirs": {"lib": {"targets": ["l", "m"]}}}}},
            "on": {"x%y": {"make": {"targets": ["o"]}}}, "by": {"gpu": {"nvidia": {"targets": ["g"]}}}}
    self.assertEqual(bs.make_declared_targets(code), ["a", "m", "l", "o"])
    self.assertEqual(bs.configured_targets(code), ["t0", "t1", "g", "a", "m", "l", "o"])
    self.assertEqual(bs.configured_targets({}), [])


MAKEFILE = """PREFIX ?= /usr/local
CC ?= cc
CFLAGS = -O2
LDFLAGS += -lm
OBJ = a.o b.o

all: prog
prog: $(OBJ)
\t$(CC) -o $@ $^ $(LDFLAGS)
check: prog
\t./prog
install: prog
\tcp prog $(PREFIX)/bin
.PHONY: all check install
"""


class ScanMakeTest(unittest.TestCase):
  def test_a_makefile(self):
    t = Tree(self, {"Makefile": MAKEFILE})
    p = bs.scan_make(t.root, {})
    self.assertTrue(p["found"])
    d = {k: v for k, (v, _) in p["defaults"].items()}
    self.assertEqual(d, {"install": True, "tests": True, "test_target": "check", "prefix_var": "PREFIX"})
    self.assertIn("cflags", p["warnings"])  # (CFLAGS = … drops the environment's)
    self.assertNotIn("ldflags", p["warnings"])  # (+= keeps it)
    names = {n["name"]: n["map"] for n in p["names"]}
    self.assertEqual(names["CC"], "environment")  # (?=: the environment may set it)
    self.assertEqual(names["CFLAGS"], "variables")
    self.assertIn("OBJ", names)

  def test_without_prefix_variable_a_warning(self):
    t = Tree(self, {"Makefile": "all:\n\ttrue\ninstall:\n\tcp x /usr/bin\n"})
    p = bs.scan_make(t.root, {})
    self.assertNotIn("prefix_var", p["defaults"])
    self.assertIn("install", p["warnings"])
    self.assertFalse(p["defaults"]["tests"][0])

  def test_dir_and_file_as_the_layers_give_them(self):
    t = Tree(self, {"src/Makefile.gnu": "test:\n\ttrue\nfoo: $(prefix)\n", "Makefile": "all:\n"})
    p = bs.scan_make(t.root, {"dir": "src", "file": "Makefile.gnu"})
    self.assertTrue(p["found"])
    d = {k: v for k, (v, _) in p["defaults"].items()}
    self.assertEqual((d["test_target"], d["prefix_var"], d["install"]), ("test", "prefix", False))

  def test_gnumakefile_first_as_make_reads_it(self):
    t = Tree(self, {"GNUmakefile": "check:\n", "Makefile": "test:\n"})
    p = bs.scan_make(t.root, {})
    self.assertEqual(p["defaults"]["test_target"][0], "check")

  def test_no_makefile(self):
    t = Tree(self, {"README": "x"})
    p = bs.scan_make(t.root, {})
    self.assertFalse(p["found"])
    d = {k: v for k, (v, _) in p["defaults"].items()}
    self.assertEqual(d, {"install": True, "tests": False, "prefix_var": "PREFIX"})

  def test_scan_project_drives_the_merge(self):
    t = Tree(self, {"Makefile": MAKEFILE})
    st, ev, pj = bs.merge_system("make", [(1, {"cflags": ["-g"]})], {}, {}, table_of,
                                 lambda given: bs.scan_project("make", t.root, given, max_age=0))
    c = bs.system_commands("make", st, None)
    self.assertEqual(c["install"]["text"], "CFLAGS=-g make PREFIX={prefix} install")
    self.assertEqual(c["test"]["text"], "CFLAGS=-g make check")
    self.assertEqual(ev["cflags"][-1]["action"], "note")
    self.assertTrue(pj["found"])

  def test_make_dirs(self):
    t = Tree(self, {"Makefile": "all:\n", "main/Makefile": "X = 1\nall: m1 m2\nm1:\nm2:\nclean:\n", "lib/makefile": "l:\n",
                    "lib/sub/Makefile": "s:\n"})
    out = {d["name"]: d for d in bs.make_dirs(t.root)}
    self.assertEqual(set(out), {".", "main", "lib", "lib/sub"})
    self.assertEqual(out["main"]["targets"], ["m1", "m2"])
    self.assertEqual(out["main"]["variables"], ["X"])
    self.assertEqual(out["lib"]["file"], "makefile")

  def test_make_dirs_of_a_repository_are_the_tracked_ones(self):
    if not shutil.which("git"):
      self.skipTest("git is not installed")
    t = Tree(self, {"Makefile": "all:\n", "main/Makefile": "m:\n", "scratch/Makefile": "s:\n"}, git=True,
             track=["Makefile", "main/Makefile"])
    self.assertEqual([d["name"] for d in bs.make_dirs(t.root)], [".", "main"])
    self.assertEqual(len(bs.make_dirs(t.root, limit=1)), 1)


# ---- autotools, meson -------------------------------------------------------------------------------------------------

class AutotoolsTest(unittest.TestCase):
  def commands(self, *tables, defaults=None, build_type=None):
    st, ev, _ = bs.merge_system("autotools", list(enumerate(tables, 1)), {}, {}, table_of, fixed_scan(defaults))
    return bs.system_commands("autotools", st, build_type)

  def test_configure(self):
    c = self.commands({"enable": {"shared": True, "fast": False, "level": "3"}, "with": {"mpi": "/opt/mpi", "blas": False},
                       "variables": {"CC": "mpicc"}, "cflags": ["-O2"], "fflags": ["-O3"], "args": ["--silent"]},
                      defaults={"bootstrap": (False, ""), "install": (True, ""), "tests": (True, "")})
    toks = [t for t, _ in c["configure"]["tokens"]]
    self.assertEqual(toks[0], "mkdir -p {build} && cd {build} && {src}/configure --prefix={prefix}")
    for t in ("--enable-shared", "--disable-fast", "--enable-level=3", "--with-mpi=/opt/mpi", "--without-blas",
              "--silent", "CC=mpicc", "CFLAGS=-O2", "FCFLAGS=-O3"):
      self.assertIn(t, toks)
    self.assertNotIn("autoreconf", c["configure"]["text"])
    self.assertEqual(c["build"]["text"], "make -C {build} -j {jobs}")
    self.assertEqual(c["install"]["text"], "make -C {build} install")
    self.assertEqual(c["test"]["text"], "make -C {build} -j {jobs} check")
    self.assertIn("TESTS={test_target}", c["test_target"]["text"])

  def test_yes_no_and_true_values(self):
    toks = [t for t, _ in self.commands({"enable": {"a": "yes", "b": "no"}, "with": {"m": True}})["configure"]["tokens"]]
    self.assertEqual(toks[1:], ["--enable-a", "--disable-b", "--with-m"])

  def test_bootstrap_install_tests(self):
    c = self.commands({"bootstrap": True, "install": False, "tests": False})
    self.assertTrue(c["configure"]["text"].startswith("[ -x {src}/configure ] || autoreconf -fi {src}\n"))
    self.assertIsNone(c["install"])
    self.assertIsNone(c["test"])

  def test_scan(self):
    t = Tree(self, {"configure.ac": "AC_INIT([p],[1])\nAC_ARG_ENABLE([fast], [AS_HELP_STRING([--enable-fast], [go fast])])\n"
                                    "AC_ARG_WITH(mpi, [AS_HELP_STRING([--with-mpi], [use MPI])])\n",
                    "Makefile.am": "bin_PROGRAMS = p\n", "tests/Makefile.am": "check_PROGRAMS = t\n"})
    p = bs.scan_autotools(t.root, {})
    self.assertTrue(p["found"])
    self.assertEqual([(n["name"], n["map"], n["help"]) for n in p["names"]], [("fast", "enable", "go fast"), ("mpi", "with", "use MPI")])
    d = {k: v for k, (v, _) in p["defaults"].items()}
    self.assertEqual(d, {"bootstrap": True, "install": True, "tests": True})
    (t.root / "configure").write_text("#!/bin/sh\n")
    self.assertFalse(bs.scan_autotools(t.root, {})["defaults"]["bootstrap"][0])
    self.assertFalse(bs.scan_autotools(Tree(self, {"x": ""}).root, {})["found"])


class MesonTest(unittest.TestCase):
  def commands(self, *tables, defaults=None, build_type=None):
    st, ev, _ = bs.merge_system("meson", list(enumerate(tables, 1)), {}, {}, table_of, fixed_scan(defaults))
    return bs.system_commands("meson", st, build_type)

  def test_configure(self):
    c = self.commands({"options": {"docs": False, "level": 3, "name": "a b"}, "cpp_args": ["-O2"], "backend": "ninja"},
                      {"cpp_args": ["-march=native"], "args": ["--wrap-mode=nofallback"]},
                      defaults={"install": (True, ""), "tests": (True, "")}, build_type="RelWithDebInfo")
    toks = [t for t, _ in c["configure"]["tokens"]]
    self.assertIn("meson setup", toks[0])
    self.assertIn("--reconfigure", toks[0])  # (once configured)
    for t in ("--buildtype=debugoptimized", "--backend=ninja", "-Ddocs=false", "-Dlevel=3", '-Dname="a b"',
              '-Dcpp_args="-O2 -march=native"', "--wrap-mode=nofallback"):
      self.assertIn(t, toks)
    self.assertEqual(c["build"]["text"], "meson compile -C {build} -j {jobs}")
    self.assertEqual(c["install"]["text"], "meson install -C {build}")
    self.assertTrue(c["test"]["text"].startswith("meson test -C {build}"))
    self.assertIsNotNone(c["list_tests"])

  def test_build_types_and_none(self):
    for bt, word in bs.MESON_BUILD_TYPES.items():
      self.assertIn(f"--buildtype={word}", self.commands(build_type=bt)["configure"]["text"])
    self.assertNotIn("--buildtype", self.commands()["configure"]["text"])
    c = self.commands({"install": False, "tests": False})
    self.assertIsNone(c["install"])
    self.assertIsNone(c["test"])
    self.assertIsNone(c["list_tests"])

  def test_scan(self):
    t = Tree(self, {"meson.build": "project('p', 'cpp')\nexecutable('p', 'p.cpp', install : true)\n",
                    "sub/meson.build": "test('t', exe)\n",
                    "meson_options.txt": "option('docs', type : 'boolean', value : false, description : 'Build the docs')\n"
                                         "option('level', type : 'integer', value : 2)\n"})
    p = bs.scan_meson(t.root, {})
    self.assertTrue(p["found"])
    names = {n["name"]: n for n in p["names"]}
    self.assertEqual((names["docs"]["type"], names["docs"]["default"], names["docs"]["help"]), ("boolean", "false", "Build the docs"))
    self.assertEqual(names["level"]["default"], "2")
    d = {k: v for k, (v, _) in p["defaults"].items()}
    self.assertEqual(d, {"install": True, "tests": True})
    p = bs.scan_meson(Tree(self, {"meson.build": "project('p')\n"}).root, {})
    self.assertEqual({k: v for k, (v, _) in p["defaults"].items()}, {"install": False, "tests": False})
    self.assertFalse(bs.scan_meson(Tree(self, {"CMakeLists.txt": ""}).root, {})["found"])


class ScanProjectTest(unittest.TestCase):
  def test_detects_each_build_system_by_its_files(self):
    trees = {"make": {"Makefile": "all:\n"}, "autotools": {"configure.ac": "AC_INIT\n"}, "meson": {"meson.build": "project('p')\n"}}
    for system, files in trees.items():
      root = Tree(self, files).root
      for other in trees:
        with self.subTest(tree=system, scanned_as=other):
          self.assertEqual(bs.scan_project(other, root, {}, max_age=0)["found"], other == system)

  def test_kept_per_dir_and_file(self):
    t = Tree(self, {"Makefile": "all:\n", "src/Makefile": "install:\n\tcp x $(PREFIX)\n"})
    top = bs.scan_project("make", t.root, {})
    self.assertFalse(top["defaults"]["install"][0])
    sub = bs.scan_project("make", t.root, {"dir": "src"})
    self.assertTrue(sub["defaults"]["install"][0])
    (t.root / "Makefile").write_text("install:\n\tcp x $(PREFIX)\n")
    self.assertIs(bs.scan_project("make", t.root, {}), top)  # (kept)
    self.assertTrue(bs.scan_project("make", t.root, {}, max_age=0)["defaults"]["install"][0])

  def test_path_check(self):
    """What a code's path is here: there, a git clone, the build system its files say (CMake: with its presets)."""
    presets = {"version": 3, "configurePresets": [{"name": "base", "hidden": True}, {"name": "dev", "inherits": "base"},
                                                  {"name": "rel", "inherits": "base"}]}
    t = Tree(self, {"CMakeLists.txt": "project(p)\n", "CMakePresets.json": json.dumps(presets)}, git=True)
    c = bs.path_check(t.root)
    self.assertEqual((c["exists"], c["dir"], c["git"], c["system"]), (True, True, True, "cmake"))
    self.assertEqual(c["why"], "CMakeLists.txt, 2 presets")
    self.assertIsNone(bs.path_problem(t.root))
    for files, system, why in (({"meson.build": "project('p')\n"}, "meson", "meson.build"), ({"configure.ac": "AC_INIT\n"}, "autotools", "configure.ac"),
                               ({"configure.ac": "AC_INIT\n", "Makefile": "all:\n"}, "autotools", "configure.ac"), ({"Makefile": "all:\n"}, "make", "Makefile"),
                               ({"CMakeLists.txt": "project(p)\n"}, "cmake", "CMakeLists.txt")):
      with self.subTest(files=list(files)):
        c = bs.path_check(Tree(self, files).root)
        self.assertEqual((c["system"], c["why"], c["git"]), (system, why, False))
    empty = Tree(self, {}).root
    c = bs.path_check(empty)
    self.assertEqual((c["exists"], c["dir"], c["git"], c["system"], c["why"]), (True, True, False, None, None))
    self.assertEqual(bs.path_problem(empty), f"path: {empty} is not a git clone (no .git)")
    gone = bs.path_check(empty / "nosuch")
    self.assertEqual((gone["exists"], gone["dir"], gone["system"]), (False, False, None))
    self.assertEqual(bs.path_problem(empty / "nosuch"), f"path: {empty / 'nosuch'} is not a directory here")
    self.assertEqual((bs.path_check("")["exists"], bs.path_problem("")), (False, None))
    with mock.patch.dict(os.environ, {"HOME": str(empty)}):  # (~ expanded, and kept as given for display)
      c = bs.path_check("~/x")
      self.assertEqual((c["path"], c["shown"], c["exists"]), (str(empty / "x"), "~/x", False))
      self.assertEqual(bs.path_problem("~/x"), "path: ~/x is not a directory here")
    self.assertEqual(bs.path_problem("~nosuchuser9/x"), "path: ~nosuchuser9/x is not a directory here")  # (no such home: not there)


# ---- the environment of a build ---------------------------------------------------------------------------------------

class EnvNotesTest(unittest.TestCase):
  def notes(self, lines, **commands):
    return {n["var"]: n for n in bs.env_notes(lines, commands)}

  def test_flags_ignored_by_cmake_given_its_own(self):
    n = self.notes(["export CXXFLAGS=-O3", "CFLAGS=-g"], configure="cmake -S a -B b -DCMAKE_CXX_FLAGS=-O2", build="cmake --build b")
    self.assertEqual(n["CXXFLAGS"]["level"], "warn")
    self.assertEqual(n["CXXFLAGS"]["line"], 0)
    self.assertEqual(n["CFLAGS"]["level"], "info")  # (CMake takes it as the initial CMAKE_C_FLAGS)

  def test_flags_replaced_by_make_command(self):
    n = self.notes(["CXXFLAGS=-O3", "LDFLAGS=-lm"], build="CXXFLAGS=-g make -j 4")
    self.assertEqual(n["CXXFLAGS"]["level"], "warn")
    self.assertEqual(n["LDFLAGS"]["level"], "info")

  def test_compilers(self):
    n = self.notes(["CC=gcc", "CXX=g++"], configure="cmake -S a -B b -DCMAKE_CXX_COMPILER=clang++")
    self.assertEqual(n["CXX"]["level"], "warn")
    self.assertEqual(n["CC"]["level"], "info")

  def test_used_by_the_commands(self):
    n = self.notes(["CXX=g++"], configure="cmake -S a -B b -DCMAKE_CXX_COMPILER=$CXX")
    self.assertEqual(n["CXX"]["level"], "info")

  def test_comments_unrelated_and_repeated_variables(self):
    n = bs.env_notes(["# CC=gcc", "FOO=1", "module load x", "CPATH=/x", "CPATH=/y"], {"configure": "cmake -S a -B b"})
    self.assertEqual([(x["var"], x["line"]) for x in n], [("CPATH", 3)])

  def test_configure_given_the_flags_replaces_them(self):
    n = self.notes(["CFLAGS=-O2", "CPPFLAGS=-I/x", "LD_LIBRARY_PATH=/l"], configure="cd b && ../configure CFLAGS=-g")
    self.assertEqual(n["CFLAGS"]["level"], "warn")
    self.assertEqual(n["CPPFLAGS"]["level"], "info")
    self.assertEqual((n["LD_LIBRARY_PATH"]["level"], n["LD_LIBRARY_PATH"]["line"]), ("info", 2))  # (read whatever builds)

  def test_meson_flags(self):
    n = self.notes(["CXXFLAGS=-O3", "CFLAGS=-g"], configure="meson setup b s -Dcpp_args=-O2")
    self.assertEqual(n["CXXFLAGS"]["level"], "warn")
    self.assertEqual(n["CFLAGS"]["level"], "info")


if __name__ == "__main__":
  unittest.main()
