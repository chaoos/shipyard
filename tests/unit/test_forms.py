"""forms.py: the page's machine and code forms to TOML and back (as save_entity and config_view use them)."""

import contextlib
import json
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

from tests.support import Sandbox  # (also puts src/ on sys.path)

from shipyard import forms
from shipyard.common import FieldError
from shipyard.config import Config
from shipyard.forms import (entity_text, entity_toml, flags_text, from_form, make_as_dirs, needs_text, parse_flags,
                            parse_needs, parse_tunnel, parse_vars, run_form, run_from_form, set_toml_key, split_key,
                            to_form, toml_blocks, toml_key, toml_value, tunnel_text, vars_text)


def roundtrip(kind, name, data):
  """data written as its TOML and read back."""
  return tomllib.loads(entity_toml(kind, name, data))[kind][name]


class TempConfig:
  """A Config of a text (nothing on disk: the file is an override)."""

  def config(self, text):
    d = Path(tempfile.mkdtemp(prefix="shipyard-forms-"))
    self.addCleanup(shutil.rmtree, d, True)
    p = d / "shipyard.toml"
    return Config(p, {p: text})


# --- TOML values, keys and tables ------------------------------------------------------------------------

class TomlValueTest(unittest.TestCase):
  def test_scalars_and_containers_read_back(self):
    for v in (True, False, 0, -7, 1.5, "", "plain", 'quo"te', "back\\slash", "ünïcode ∑", "tab\there",
              [], [1, "a", False], [[1, 2], ["x"]], {}, {"a": 1, "b c": "d", "n": {"x": [1]}}):
      with self.subTest(v=v):
        self.assertEqual(tomllib.loads(f"x = {toml_value(v)}")["x"], v)

  def test_multiline_string_is_literal_and_keeps_backslashes(self):
    v = "cmake -S . \\\n  -DX=1 \\\n  -DY=\"two words\""
    out = toml_value(v, multiline=True)
    self.assertTrue(out.startswith("'''\n"), out)  # (one line per line of the command)
    self.assertEqual(tomllib.loads(f"x = {out}")["x"].rstrip("\n"), v)

  def test_multiline_falls_back_to_a_basic_string(self):
    for v in ("a\n'''b", "a\r\nb", "one line"):
      with self.subTest(v=v):
        out = toml_value(v, multiline=True)
        self.assertFalse(out.startswith("'''"), out)
        self.assertEqual(tomllib.loads(f"x = {out}")["x"], v)

  def test_long_list_one_element_per_line(self):
    v = ["x" * 30, "y" * 30, "z" * 30]
    out = toml_value(v, multiline=True)
    self.assertEqual(len(out.splitlines()), len(v) + 2)
    self.assertEqual(tomllib.loads(f"x = {out}")["x"], v)
    self.assertEqual(len(toml_value(v).splitlines()), 1)  # (not multiline: one line, e.g. in an inline table)

  def test_unwritable_value_raises(self):
    import datetime
    with self.assertRaises(ValueError):
      toml_value(datetime.date(2024, 1, 1))
    with self.assertRaises(ValueError):
      toml_value(None)

  def test_keys_bare_or_quoted(self):
    self.assertEqual(toml_key("gnu_12-x"), "gnu_12-x")
    for k in ("gnu:12", "feature/new", "a.b", "with space", "ü"):
      with self.subTest(k=k):
        self.assertTrue(toml_key(k).startswith('"'))
        self.assertEqual(list(tomllib.loads(f"{toml_key(k)} = 1")), [k])


class EntityTomlTest(TempConfig, unittest.TestCase):
  CODE = {
    "description": "A code", "path": "/src/x", "branch": "main", "build_system": "cmake", "machines": ["m"],
    "build_type": "Release", "configure": "line one\nline two \\\n  more\n", "targets": ["a", "b/c:exe"],
    "needs": {"lib": "v2"}, "tunnel": ["git.example.org"], "vars": {"np": 4, "flags": "-O3", "opts": ["x", "y"]},
    "cmake": {"options": {"WITH_X": True}},
    "on": {"m%gpu": {"build_type": "Debug", "env": "module load cuda"}},
    "by": {"arch": {"zen": {"vars": {"tune": "znver3"}}, "default": {}}},
    "variants": {"feature/new": {"branch": "feature/new", "machines": ["m"]}, "gnu:12": {"build_type": "Debug"}},
  }

  def test_code_reads_back_as_written(self):
    self.assertEqual(roundtrip("codes", "x", self.CODE), self.CODE)

  def test_machine_with_empty_environment_kept(self):
    m = {"root": "/r", "jobs": 4, "envs": {"default": {}, "gpu": {"env": "module load cuda", "jobs": 2}}}
    self.assertEqual(roundtrip("machines", "m", m), m)
    cfg = self.config(entity_toml("machines", "m", m))
    self.assertEqual(sorted(cfg.target_names("m")), ["m%default", "m%gpu"])

  def test_empty_by_table_written(self):
    d = {"path": "/x", "by": {"arch": {"default": {}}}}
    self.assertIn("[codes.x.by.arch.default]", entity_toml("codes", "x", d))
    self.assertEqual(roundtrip("codes", "x", d), d)

  def test_empty_variant_table_written(self):
    d = {"path": "/x", "machines": ["m"], "variants": {"plain": {}}}
    self.assertIn("[codes.x.variants.plain]", entity_toml("codes", "x", d))  # (how a variant of nothing of its own is declared)
    self.assertEqual(roundtrip("codes", "x", d), d)
    cfg = self.config("\n".join([entity_toml("machines", "m", {"root": "/r"}), entity_toml("codes", "x", d)]))
    self.assertEqual(sorted(cfg.variants("x")), ["default", "plain"])

  def test_key_order_and_subtables_after_keys(self):
    text = entity_toml("codes", "x", self.CODE)
    lines = text.splitlines()
    first = lambda s: next(i for i, l in enumerate(lines) if l.startswith(s))  # noqa: E731
    self.assertEqual(lines[0], "[codes.x]")
    self.assertLess(first("description"), first("path"))
    self.assertLess(first("path"), first("branch"))
    self.assertLess(first("branch"), first("machines"))
    self.assertLess(first("machines"), first("configure"))
    self.assertLess(first("configure"), first("[codes.x.on"))
    # (on, variants and by: tables of their own, never inline)
    self.assertIn('[codes.x.on."m%gpu"]', lines)
    self.assertIn('[codes.x.variants."feature/new"]', lines)
    self.assertIn("[codes.x.by.arch.zen]", lines)

  def test_long_table_written_as_its_own_table(self):
    d = {"path": "/x", "vars": {f"v{i}": "x" * 20 for i in range(6)}, "cmake": {"a": 1}}
    text = entity_toml("codes", "x", d)
    self.assertIn("[codes.x.vars]", text)
    self.assertIn("cmake = { a = 1 }", text)  # (a short one inline)
    self.assertEqual(roundtrip("codes", "x", d), d)

  def test_make_dirs_written_in_order(self):
    d = {"path": "/x", "build_system": "make", "make": {"dirs": {"lib": {"targets": ["all"]}, ".": {}}}}
    text = entity_toml("codes", "x", d)
    self.assertLess(text.index("[codes.x.make.dirs.lib]"), text.index('[codes.x.make.dirs."."]'))
    self.assertEqual(roundtrip("codes", "x", d), d)

  def test_written_code_is_a_valid_configuration(self):
    machine = entity_toml("machines", "m", {"root": "/r", "envs": {"default": {}, "gpu": {}}})
    lib = entity_toml("codes", "lib", {"path": "/l", "machines": ["m"], "variants": {"v2": {"build_type": "Debug"}}})
    cfg = self.config("\n".join([machine, lib, entity_toml("codes", "x", self.CODE)]))
    self.assertEqual(cfg.codes["x"]["targets"], ["a", "b/c:exe"])
    self.assertEqual(sorted(cfg.variants("x")), ["default", "feature/new", "gnu:12"])


class TomlBlocksTest(unittest.TestCase):
  TEXT = """\
# top comment
include = []

[machines.a]
root = "/a"

[machines.a.envs."gnu:12"]  # a comment
env = '''
[machines.b]
'''

[machines.b]
root = "/b"

[[forges.x]]
y = 1
"""

  def test_blocks_and_quoted_keys(self):
    paths = [p for p, _, _ in toml_blocks(self.TEXT)]
    self.assertEqual(paths, [None, ["machines", "a"], ["machines", "a", "envs", "gnu:12"], ["machines", "b"],
                             ["forges", "x"]])  # (the header inside the multi-line string is not one)
    lines = self.TEXT.splitlines(keepends=True)
    blocks = toml_blocks(self.TEXT)
    self.assertEqual("".join("".join(lines[a:b]) for _, a, b in blocks), self.TEXT)  # (all of it, in order)

  def test_split_key(self):
    self.assertEqual(split_key('codes.x.variants."feature/a.b"'), ["codes", "x", "variants", "feature/a.b"])
    self.assertEqual(split_key("a . 'b.c' . d"), ["a", "b.c", "d"])

  def test_entity_text_takes_one_out(self):
    mine, rest = entity_text(self.TEXT, "machines", "a")
    self.assertEqual(tomllib.loads(mine), {"machines": {"a": {"root": "/a", "envs": {"gnu:12": {"env": "[machines.b]\n"}}}}})
    after = tomllib.loads(rest)
    self.assertEqual(after["machines"], {"b": {"root": "/b"}})
    self.assertEqual(after["include"], [])
    self.assertIn("# top comment", rest)
    self.assertNotIn("\n\n\n", rest)

  def test_entity_text_by_whole_name(self):
    text = ('[codes.one]\npath = "/1"\n\n[codes.one2]\npath = "/2"\n\n[codes.one2.variants.one]\nbranch = "b"\n\n'
            '[codes.one.variants.v]\nbranch = "v"\n')
    mine, rest = entity_text(text, "codes", "one")
    self.assertEqual(tomllib.loads(mine), {"codes": {"one": {"path": "/1", "variants": {"v": {"branch": "v"}}}}})
    self.assertEqual(tomllib.loads(rest), {"codes": {"one2": {"path": "/2", "variants": {"one": {"branch": "b"}}}}})


class SetTomlKeyTest(unittest.TestCase):
  TEXT = """\
[codes.x]
path = "/x"  # where
# the build type
build_type = "Release"

[codes.x.on.m]
build_type = "Debug"

[codes.x.variants.v]
build_type = "Debug"
branch = "v"
"""

  def test_replaces_the_line_and_keeps_comments(self):
    out = set_toml_key(self.TEXT, ["codes", "x"], "build_type", "RelWithDebInfo")
    self.assertIn("# the build type", out)
    self.assertIn('path = "/x"  # where', out)
    data = tomllib.loads(out)["codes"]["x"]
    self.assertEqual(data["build_type"], "RelWithDebInfo")
    self.assertEqual(data["on"]["m"]["build_type"], "Debug")  # (only that table's)
    self.assertEqual(len(out.splitlines()), len(self.TEXT.splitlines()))

  def test_adds_under_the_header(self):
    out = set_toml_key(self.TEXT, ["codes", "x", "variants", "v"], "jobs", "4")
    self.assertEqual(tomllib.loads(out)["codes"]["x"]["variants"]["v"], {"build_type": "Debug", "branch": "v", "jobs": "4"})

  def test_adds_a_missing_table_at_the_end(self):
    out = set_toml_key(self.TEXT, ["codes", "x", "on", "gnu:12"], "build_type", "Debug")
    self.assertTrue(out.rstrip().endswith('[codes.x.on."gnu:12"]\nbuild_type = "Debug"'), out)
    self.assertEqual(tomllib.loads(out)["codes"]["x"]["on"]["gnu:12"], {"build_type": "Debug"})

  def test_removing_the_last_key_removes_a_nested_table(self):
    out = set_toml_key(self.TEXT, ["codes", "x", "on", "m"], "build_type", None)
    self.assertNotIn("[codes.x.on.m]", out)
    self.assertNotIn("on", tomllib.loads(out)["codes"]["x"])
    self.assertNotIn("\n\n\n", out)

  def test_removing_the_last_key_keeps_a_variant_or_by_table(self):
    text = '[codes.x]\npath = "/x"\n\n[codes.x.variants.w]\nbuild_type = "Debug"\n\n[codes.x.by.arch.zen]\nbuild_type = "Debug"\n'
    out = set_toml_key(text, ["codes", "x", "variants", "w"], "build_type", "")
    self.assertEqual(tomllib.loads(out)["codes"]["x"]["variants"], {"w": {}})  # (the variant is still there)
    out = set_toml_key(out, ["codes", "x", "by", "arch", "zen"], "build_type", None)
    self.assertEqual(tomllib.loads(out)["codes"]["x"]["by"], {"arch": {"zen": {}}})  # (an empty one matches all the same)

  def test_removing_keeps_the_code_table_and_other_keys(self):
    out = set_toml_key(self.TEXT, ["codes", "x", "variants", "v"], "build_type", "")
    self.assertEqual(tomllib.loads(out)["codes"]["x"]["variants"]["v"], {"branch": "v"})
    once = set_toml_key("[codes.y]\nbuild_type = \"A\"\n", ["codes", "y"], "build_type", "")
    self.assertEqual(tomllib.loads(once), {"codes": {"y": {}}})  # ([codes.NAME] stays: the code is there)

  def test_quoted_header_found_not_added_again(self):
    text = '[codes.x]\npath = "/x"\n\n[codes.x.variants."gnu:12"]  # mine\nbuild_type = "Debug"\n'
    out = set_toml_key(text, ["codes", "x", "variants", "gnu:12"], "build_type", "Release")
    self.assertEqual(out.count("[codes.x.variants."), 1, out)
    self.assertIn("# mine", out)
    self.assertEqual(tomllib.loads(out)["codes"]["x"]["variants"], {"gnu:12": {"build_type": "Release"}})

  def test_only_the_whole_key_replaced(self):
    text = '[codes.x]\nbuild_type_x = "A"\nbuild = "make"\n'
    out = set_toml_key(text, ["codes", "x"], "build_type", "Debug")
    self.assertEqual(tomllib.loads(out)["codes"]["x"], {"build_type_x": "A", "build": "make", "build_type": "Debug"})

  def test_removing_what_is_not_there_changes_nothing(self):
    self.assertEqual(set_toml_key(self.TEXT, ["codes", "x", "on", "n"], "build_type", None), self.TEXT)
    self.assertEqual(set_toml_key(self.TEXT, ["codes", "x"], "nothing", ""), self.TEXT)


# --- the fields of the forms ---------------------------------------------------------------------------

class VarsTest(unittest.TestCase):
  def test_plain_text_or_toml(self):
    got = parse_vars('# comment\n\nname = some text\nn = 42\nf = 1.5\nyes = true\nq = "  quoted "\nl = ["a", 1]\n'
                     't = { a = 1 }\npath = $HOME/x', "w")
    self.assertEqual(got, {"name": "some text", "n": 42, "f": 1.5, "yes": True, "q": "  quoted ", "l": ["a", 1],
                           "t": {"a": 1}, "path": "$HOME/x"})

  def test_list_over_several_lines(self):
    got = parse_vars('a = [\n  "x",  # one\n  "y",\n]\nb = 2', "w")
    self.assertEqual(got, {"a": ["x", "y"], "b": 2})

  def test_errors_name_where_and_line(self):
    for text, line in (("a = 1\nno equals sign", 2), ("\n1bad = x", 2), ("a = 1\nb = [1, oops]", 2),
                       ("a = [\n  1,\n  oops\n]", 1), ("a = 1\nb = {root}/x", 2)):  # ({…: quote it)
      with self.subTest(text=text):
        with self.assertRaises(ValueError) as e:
          parse_vars(text, "machines.m vars")
        self.assertIn("machines.m vars", str(e.exception))
        self.assertIn(f"line {line}", str(e.exception))

  def test_repeated_name_refused(self):
    with self.assertRaises(ValueError) as e:
      parse_vars("CC = gcc\nCC = clang", "machines.x vars")
    self.assertIn("machines.x vars, line 2: CC again (first on line 1)", str(e.exception))
    with self.assertRaises(ValueError) as e:  # (a list over several lines: the repeat's own line)
      parse_vars('l = [\n  "a",\n  "b",\n]\nx = 1\nl = 2', "w")
    self.assertIn("line 6: l again (first on line 1)", str(e.exception))

  def test_vars_text_reads_back(self):
    vals = {"a": "true", "b": "42", "c": "[a", "d": "{root}/x", "e": " padded", "f": "a=b", "g": "x # y",
            "h": 'with "quotes"', "i": "multi\nline", "j": "", "k": ["x" * 30, "y" * 30, "z" * 30], "l": 1.5,
            "m": False, "n": 0, "o": "{a}", "p": "it's", "q": [1, [2, 3]], "r": "-O3 -g", "s": "1.0e5", "t": "#x"}
    text = vars_text(vals)
    self.assertIn("r = -O3 -g", text.splitlines())  # (plain text without quotes)
    self.assertIn('b = "42"', text.splitlines())  # (quoted: else a number)
    self.assertEqual(parse_vars(text, "w"), vals)

  def test_dates_and_open_brackets_read_back(self):
    vals = {"d": "2024-01-01", "t": "12:30:00", "dt": "2024-01-01T12:30:00Z", "ldt": "2024-01-01 12:30:00",
            "x": "a[", "y": "1", "z": "a{", "w": "b[[c]", "v": "a]"}
    text = vars_text(vals)
    self.assertIn('d = "2024-01-01"', text.splitlines())  # (quoted: else a date)
    self.assertIn('x = "a["', text.splitlines())  # (quoted: else a list that goes on)
    self.assertEqual(parse_vars(text, "w"), vals)
    data = from_form("machines", to_form("machines", {"root": "/r", "vars": vals}), "m")
    self.assertEqual(roundtrip("machines", "m", data), {"root": "/r", "vars": vals})

  def test_date_typed_unquoted_is_text(self):
    got = parse_vars("d = 2024-01-01\nt = 12:30:00\ndt = 2024-01-01T12:30:00Z", "w")
    self.assertEqual(got, {"d": "2024-01-01", "t": "12:30:00", "dt": "2024-01-01T12:30:00Z"})
    self.assertEqual(tomllib.loads(entity_toml("machines", "m", {"vars": got}))["machines"]["m"]["vars"], got)


class NeedsTunnelTest(unittest.TestCase):
  def test_needs(self):
    self.assertEqual(parse_needs("a, b c"), ["a", "b", "c"])
    self.assertEqual(parse_needs("a:v2, b"), {"a": "v2", "b": ""})
    self.assertEqual(parse_needs(""), [])
    for n in (["a", "b"], {"a": "v2", "b": ""}, {"a": "feature/x"}):
      with self.subTest(n=n):
        self.assertEqual(parse_needs(needs_text(n)), n)

  def test_tunnel(self):
    self.assertEqual(parse_tunnel(" all ", "w"), "all")
    self.assertEqual(parse_tunnel("none", "w"), [])
    self.assertEqual(parse_tunnel("a.example.org, *.b.org host:8443 a.example.org", "w"),
                     ["a.example.org", "*.b.org", "host:8443"])
    for t in ("all", [], ["a.org", "*.b.org"]):
      with self.subTest(t=t):
        self.assertEqual(parse_tunnel(tunnel_text(t), "w"), t)

  def test_tunnel_errors(self):
    for text in ("all a.org", "none, none", "bad_host!", "host:port"):
      with self.subTest(text=text):
        with self.assertRaises(ValueError) as e:
          parse_tunnel(text, "codes.x")
        self.assertIn("codes.x: tunnel", str(e.exception))


class FlagsTest(unittest.TestCase):
  def test_shell_words_lists_and_repeats(self):
    got = parse_flags("# mine\ncxx = -O3 '-DNAME=two words'\nc = [\"-O2\", \"-g\"]\nfortran = [-O1, -g]\ncxx = -march=native\n"
                      "ld =\n", "machines.m")
    self.assertEqual(got, {"cxx": ["-O3", "-DNAME=two words", "-march=native"], "c": ["-O2", "-g"],
                           "fortran": ["-O1", "-g"]})  # (an empty kind left out)

  def test_flags_text_reads_back(self):
    t = {"cxx": ["-O3", "-DX=a b", "-I/p q"], "ld": ["-Wl,-rpath,$ORIGIN"]}
    self.assertEqual(parse_flags(flags_text(t), "w"), t)
    self.assertEqual(flags_text(None), "")

  def test_errors(self):
    for text in ("rust = -O3", "-O3", "cxx = 'unclosed"):
      with self.subTest(text=text):
        with self.assertRaises(ValueError) as e:
          parse_flags("c = -O2\n" + text, "machines.m")
        self.assertIn("machines.m flags, line 2", str(e.exception))


class RunFormTest(unittest.TestCase):
  def test_reads_back(self):
    r = {"env": "module load x\nexport A=1", "launch": "srun --mpi=pmix", "rank_wrapper": "numactl -l",
         "sbatch": ["--account=abc", "--qos=normal"], "requires_run_env": ["OMP_NUM_THREADS"], "scheduler": "none",
         "parallel": 3, "vars": {"ranks": 4}}
    f = run_form(r)
    self.assertEqual(set(f), set(forms.RUN_FORM))
    self.assertEqual(f["run_launcher"], "shell")  # (scheduler none: the form's shell)
    self.assertEqual(run_from_form(f, "w"), r)

  def test_old_names_written_by_new_ones(self):
    self.assertEqual(run_from_form(run_form({"srun": "srun -n 2", "launcher": "slurm"}), "w"),
                     {"launch": "srun -n 2", "scheduler": "slurm"})

  def test_empty_fields_left_out(self):
    self.assertEqual(run_from_form(run_form({}), "w"), {})
    self.assertEqual(run_from_form({"run_env": "\n  \n", "run_sbatch": "\n\n", "run_requires_run_env": " , "}, "w"), {})

  def test_normalised(self):
    got = run_from_form({"run_sbatch": "  --a=1 \n\n--b", "run_requires_run_env": "A, B A\nC", "run_parallel": " 2 "}, "w")
    self.assertEqual(got, {"sbatch": ["--a=1", "--b"], "requires_run_env": ["A", "B", "C"], "parallel": 2})

  def test_sbatch_lines(self):
    got = run_from_form({"run_sbatch": "#SBATCH -p normal\n--account=x\n{opts}"}, "m")
    self.assertEqual(got["sbatch"], ["-p normal", "--account=x", "{opts}"])
    self.assertEqual(run_from_form({"run_sbatch": "  #SBATCH   --qos=a \n#SBATCH\n"}, "m")["sbatch"], ["--qos=a"])
    for text, line in (("account=x", 1), ("\n-p a\n# comment", 3), ("#SBATCH time=1", 1)):
      with self.subTest(text=text):
        with self.assertRaises(ValueError) as e:
          run_from_form({"run_sbatch": text}, "m")
        self.assertIn(f"m run: sbatch options, line {line}:", str(e.exception))
        self.assertIn("is no option", str(e.exception))

  def test_errors(self):
    for f, what in (({"run_launcher": "pbs"}, "scheduler"), ({"run_parallel": "0"}, "runs at once"),
                    ({"run_parallel": "two"}, "runs at once"), ({"run_requires_run_env": "OK 1BAD"}, "1BAD"),
                    ({"run_vars": "x"}, "line 1")):
      with self.subTest(f=f):
        with self.assertRaises(ValueError) as e:
          run_from_form(f, "machines.m")
        self.assertIn("machines.m run", str(e.exception))
        self.assertIn(what, str(e.exception))


class MakeAsDirsTest(unittest.TestCase):
  def test_single_makefile_into_its_directory(self):
    d = {"path": "/x", "build_system": "make", "make": {"dir": "src/", "targets": ["all"], "variables": {"CC": "gcc"}},
         "variants": {"v": {"make": {"targets": ["debug"], "variables": {"O": "0"}}}}}
    before = json.dumps(d)
    got = make_as_dirs(d)
    self.assertEqual(got["make"], {"dirs": {"src": {"targets": ["all"], "variables": {"CC": "gcc"}}}})
    self.assertEqual(got["variants"]["v"]["make"], {"variables": {"O": "0"}, "dirs": {"src": {"targets": ["debug"]}}})
    self.assertEqual(json.dumps(d), before)  # (a copy: the configuration as it was)

  def test_left_as_it_is(self):
    cases = {
      "directories already": {"make": {"dirs": {".": {}}}},
      "a layer moves it": {"make": {"dir": "a"}, "on": {"m": {"make": {"dir": "b"}}}},
      "no make": {"path": "/x"},
    }
    for what, d in cases.items():
      with self.subTest(what):
        self.assertIs(make_as_dirs(d), d)

  def test_to_form_shows_directories(self):
    f = to_form("codes", {"path": "/x", "build_system": "make", "make": {"targets": ["all"]}})
    self.assertEqual(json.loads(f["make"]), {"dirs": {".": {"targets": ["all"]}}})
    self.assertEqual(to_form("codes", {"path": "/x", "make": {"targets": ["all"]}})["make"], '{"targets": ["all"]}')


# --- whole forms ----------------------------------------------------------------------------------------

MACHINE = {
  "title": "Cluster A", "description": "A cluster", "host": "login.example.org", "root": "/scratch/me", "wrapper": "srun -n1",
  "jobs": 16, "max_builds": 2, "vars": {"arch": "zen3", "np": 128}, "flags": {"cxx": ["-O3", "-march=native"]},
  "run": {"launch": "srun", "scheduler": "slurm", "sbatch": ["--account=x"]},
  "envs": {"gnu:12": {"description": "GNU", "env": "module load gcc/12\nmodule load openmpi", "jobs": 8,
                      "vars": {"cc": "gcc"}, "flags": {"ld": ["-lm"]}, "run": {"parallel": 2}},
           "default": {}},
}

CODE = {
  "title": "Solver", "description": "Solver", "path": "/src/solver", "branch": "develop", "build_system": "cmake", "machines": ["m"],
  "envs": ["default"], "build_type": "Release", "env": "module load cmake", "configure": "cmake -S {src}",
  "build": "make -j {jobs}", "install": "make install", "build_target": "make {build_target}",
  "test_target": "ctest -R {test_target}", "test": "ctest", "pre_configure": "echo pre", "list_targets": "make help",
  "targets": ["solver", "lib/a.o"], "test_on_build": True, "test_wrapper": "srun -n1", "wrapper": "nice",
  "needs": {"lib": "v1"}, "tunnel": "all", "requires_env": ["CUDA_HOME"], "vars": {"np": 4},
  "cmake": {"options": {"WITH_GPU": True}}, "test_targets": ["unit", "regress.*"],
  "run": {"launch": "mpirun", "vars": {"ranks": 2}},
  "on": {"m": {"targets": [], "tunnel": []}},
  "by": {"arch": {"zen3": {"vars": {"tune": "znver3"}}, "unset": {}}},
  "variants": {"gnu:12": {"build_type": "Debug", "machines": ["m"], "envs": ["default"], "description": "debug",
                          "branch": "feature/x"},
               "here": {"current": True}},
}


class MachineFormTest(TempConfig, unittest.TestCase):
  def test_round_trip(self):
    f = to_form("machines", MACHINE)
    self.assertEqual(f["jobs"], "16")
    self.assertIsInstance(f["envs"]["gnu:12"]["vars"], str)
    self.assertEqual(from_form("machines", f, "m"), MACHINE)

  def test_saved_form_is_a_valid_configuration(self):
    text = entity_toml("machines", "m", from_form("machines", to_form("machines", MACHINE), "m"))
    cfg = self.config(text)
    self.assertEqual(sorted(cfg.target_names("m")), ["m%default", "m%gnu:12"])
    self.assertEqual(cfg.targets["m%gnu:12"]["flags"], {"cxx": ["-O3", "-march=native"], "ld": ["-lm"]})

  def test_normalised(self):
    f = {"host": "  h  ", "root": "/r\n", "jobs": " 8 ", "max_builds": "3", "description": "\nabout\n\n",
         "envs": {" default ": {"env": "a\nb\n\n","jobs": "{nproc}"}}}
    self.assertEqual(from_form("machines", f, "m"),
                     {"host": "h", "root": "/r", "jobs": 8, "max_builds": 3, "description": "about",
                      "envs": {"default": {"env": "a\nb", "jobs": "{nproc}"}}})

  def test_empty_environment_form_takes_nothing_of_the_machine(self):
    f = {"root": "/x", "jobs": "4", "wrapper": "w", "description": "d", "envs": {"e1": {}}}
    self.assertEqual(from_form("machines", f, "m"),
                     {"root": "/x", "jobs": 4, "wrapper": "w", "description": "d", "envs": {"e1": {}}})

  def test_env_list_shown_as_lines(self):
    f = to_form("machines", {"envs": {"e": {"env": ["module load a", "x=1\ny=2"]}}})
    self.assertEqual(f["envs"]["e"]["env"], "module load a\nx=1\ny=2")

  def test_empty_fields_left_out(self):
    f = to_form("machines", {})
    self.assertEqual(from_form("machines", f, "m"), {})
    self.assertEqual(f["envs"], {})
    self.assertEqual(f["title"], "")  # (none: the page shows the id)
    self.assertEqual(to_form("codes", {})["title"], "")
    self.assertNotIn("title", from_form("codes", {"title": "  ", "path": "/x"}, "c"))

  def test_without_run_fields_no_run(self):
    f = to_form("machines", MACHINE)
    for k in forms.RUN_FORM:
      del f[k]
      del f["envs"]["gnu:12"][k]
    out = from_form("machines", f, "m")
    self.assertNotIn("run", out)
    self.assertNotIn("run", out["envs"]["gnu:12"])

  def test_errors(self):
    cases = [  # (the form, what the message names: the place, and what is wrong)
      ({"max_builds": "0"}, ("machines.m", "max_builds")),
      ({"max_builds": "many"}, ("machines.m", "max_builds")),
      ({"envs": {"bad name": {}}}, ("machines.m", "'bad name'")),
      ({"envs": {"/x": {}}}, ("machines.m", "'/x'")),
      ({"envs": {"default": {}, " default": {}}}, ("machines.m", "default", "twice")),
      ({"vars": "nope"}, ("machines.m vars", "line 1")),
      ({"envs": {"e": {"vars": "1x = 2"}}}, ("machines.m.envs.e vars", "line 1", "1x")),
      ({"flags": "go = -O2"}, ("machines.m flags", "line 1")),
      ({"envs": {"e": {"run_env": "", "run_parallel": "-1"}}}, ("machines.m.envs.e run",)),
    ]
    for f, frags in cases:
      with self.subTest(f=f):
        with self.assertRaises(ValueError) as e:
          from_form("machines", f, "m")
        for frag in frags:
          self.assertIn(frag, str(e.exception))


class FieldErrorTest(unittest.TestCase):
  """A bad value of a form: a FieldError at its field (path: the form's keys down to it) and step, the message as it
  was."""

  def error(self, kind, f):
    with self.assertRaises(FieldError) as e:
      from_form(kind, f, "m")
    return e.exception

  def test_paths(self):
    cases = [  # (kind, form, path, step, message)
      ("machines", {"max_builds": "-3"}, ["max_builds"], "builds", "machines.m: max_builds must be a number of builds (1 or more)"),
      ("machines", {"envs": {"gnu": {"vars": "not a var"}}}, ["envs", "gnu", "vars"], "envs", "machines.m.envs.gnu vars, line 1: expected name = value"),
      ("machines", {"envs": {"gnu": {"run_env": "", "run_parallel": "many"}}}, ["envs", "gnu", "run_parallel"], "runenvs",
       "machines.m.envs.gnu run: runs at once: a number, 1 or more"),
      ("machines", {"vars": "CC = a\nCC = b"}, ["vars"], "builds", "machines.m vars, line 2: CC again (first on line 1)"),
      ("machines", {"flags": "zz = -O3"}, ["flags"], "builds", "machines.m flags, line 1: KIND = -flag -flag …"),
      ("machines", {"run_env": "", "run_sbatch": "account=x"}, ["run_sbatch"], "run", "machines.m run: sbatch options, line 1: 'account=x' is no option"),
      ("machines", {"envs": {"e": {"flags": "go = -O2"}}}, ["envs", "e", "flags"], "envs", "machines.m.envs.e flags, line 1"),
      ("machines", {"envs": {"/x": {}}}, ["envs", "/x", "name"], "envs", "machines.m: environment name '/x'"),
      ("codes", {"variants": {"debug": {"targets": "a b!"}}}, ["variants", "debug", "targets"], "variants",
       "codes.m.variants.debug: build only these targets: b! is no target name"),
      ("codes", {"variants": {"/x": {}}}, ["variants", "/x", "name"], "variants", "codes.m: variant name '/x'"),
      ("codes", {"on": {"local": {"vars": "x"}}}, ["on", "local", "vars"], "on", "codes.m.on.local vars, line 1"),
      ("codes", {"by": {"gpu": {"nvidia": {"tunnel": "all x"}}}}, ["by", "gpu", "nvidia", "tunnel"], "by", "codes.m.by.gpu.nvidia: tunnel: all"),
      ("codes", {"by": {"1x": {"a": {}}}}, ["by", "1x", "a", "name"], "by", "codes.m: by '1x'"),
      ("codes", {"build_target": "make"}, ["build_target"], "build", "codes.m: build target: {build_target}"),
      ("codes", {"requires_env": "A-B"}, ["requires_env"], "env", "codes.m requires_env: A-B"),
      ("codes", {"run_env": "", "run_launcher": "pbs"}, ["run_launcher"], "run", "codes.m run: scheduler is slurm or none"),
    ]
    for kind, f, path, step, msg in cases:
      with self.subTest(f=f):
        e = self.error(kind, f)
        self.assertEqual((e.path, e.step), (path, step))
        self.assertTrue(str(e).startswith(msg), str(e))

  def test_parts_alone(self):
    """parse_vars, parse_flags, run_from_form: a FieldError at the path given (none: still one, without a path)."""
    with self.assertRaises(FieldError) as e:
      parse_vars("a = 1\nthis is not", "w", ["envs", "e", "vars"])
    self.assertEqual(e.exception.path, ["envs", "e", "vars"])
    with self.assertRaises(FieldError) as e:
      parse_vars("x", "w")
    self.assertIsNone(e.exception.path)
    with self.assertRaises(FieldError) as e:
      parse_flags("cxx = '-O3", "w", ["flags"])
    self.assertEqual(e.exception.path, ["flags"])
    with self.assertRaises(FieldError) as e:
      run_from_form({"run_vars": "1 = 2"}, "w", ["envs", "e"])
    self.assertEqual(e.exception.path, ["envs", "e", "run_vars"])


class CodeFormTest(TempConfig, unittest.TestCase):
  def test_round_trip(self):
    f = to_form("codes", CODE)
    self.assertEqual(f["on"]["m"]["targets"], "*")  # ([]: all of them again)
    self.assertEqual(f["on"]["m"]["tunnel"], "none")
    self.assertEqual(f["targets"], "solver lib/a.o")
    self.assertEqual(json.loads(f["cmake"]), CODE["cmake"])
    self.assertEqual(f["test_targets"], "unit\nregress.*")
    self.assertEqual(from_form("codes", f, "x"), CODE)

  def test_saved_form_is_a_valid_configuration(self):
    machine = entity_toml("machines", "m", {"root": "/r", "vars": {"arch": "zen3"}, "envs": {"default": {}}})
    code = entity_toml("codes", "x", from_form("codes", to_form("codes", CODE), "x"))
    lib = entity_toml("codes", "lib", {"path": "/l", "machines": ["m"], "variants": {"v1": {"build_type": "Debug"}}})
    cfg = self.config("\n".join([machine, lib, code]))
    self.assertEqual(sorted(cfg.variants("x")), ["default", "gnu:12", "here"])

  def test_multiline_commands_stable(self):
    f = {"configure": "\ncmake -S {src} \\\n  -DA=1   \n\n", "env": "module load a\nmodule load b\n"}
    data = from_form("codes", f, "x")
    self.assertEqual(data, {"configure": "cmake -S {src} \\\n  -DA=1", "env": "module load a\nmodule load b"})
    again = to_form("codes", roundtrip("codes", "x", data))  # (as written, shown again: the same text)
    self.assertEqual((again["configure"], again["env"]), (data["configure"], data["env"]))
    self.assertEqual(from_form("codes", again, "x"), data)

  def test_untracked_and_current(self):
    f = to_form("codes", {"path": "/x", "untracked": True})
    self.assertTrue(f["current"])
    self.assertEqual(from_form("codes", f, "x"), {"path": "/x", "current": True})  # (written by its new name)
    # (the working tree: no branch then)
    self.assertEqual(from_form("codes", {"path": "/x", "current": True, "branch": "main"}, "x"),
                     {"path": "/x", "current": True})
    got = from_form("codes", {"variants": {"v": {"current": True, "branch": "b"}, "w": {"branch": " b "}}}, "x")
    self.assertEqual(got["variants"], {"v": {"current": True}, "w": {"branch": "b"}})

  def test_custom_build_system_and_empty_layers_left_out(self):
    got = from_form("codes", {"path": "/x", "build_system": "custom", "cmake": "{}", "machines": [], "envs": [],
                              "on": {"m": {"env": " \n", "targets": ""}}}, "x")
    self.assertEqual(got, {"path": "/x"})

  def test_empty_by_layer_kept(self):
    got = from_form("codes", {"by": {"arch": {" zen ": {}, "default": {"vars": ""}}}}, "x")
    self.assertEqual(got, {"by": {"arch": {"zen": {}, "default": {}}}})  # (an empty one matches all the same)

  def test_empty_variant_kept_and_takes_nothing_of_the_code(self):
    f = {"path": "/x", "machines": ["a"], "env": "module load x", "build_type": "Release", "description": "d",
         "branch": "main", "variants": {"v": {}}}
    got = from_form("codes", f, "c")
    self.assertEqual(got["variants"], {"v": {}})
    self.assertEqual(roundtrip("codes", "c", got), got)
    shown = to_form("codes", {"path": "/x", "machines": ["a"], "variants": {"v": {}}})
    self.assertEqual(from_form("codes", shown, "c"), {"path": "/x", "machines": ["a"], "variants": {"v": {}}})

  def test_targets_normalised(self):
    got = from_form("codes", {"targets": "a, b\nc a", "requires_env": "A B,A", "test_targets": " t1 \n\nt2\nt1"}, "x")
    self.assertEqual(got, {"targets": ["a", "b", "c"], "requires_env": ["A", "B"], "test_targets": ["t1", "t2"]})

  def test_needs_and_tunnel_fields(self):
    got = from_form("codes", {"needs": "lib:v2 other", "on": {"m": {"needs": "lib", "tunnel": "all"}}}, "x")
    self.assertEqual(got, {"needs": {"lib": "v2", "other": ""}, "on": {"m": {"needs": ["lib"], "tunnel": "all"}}})

  def test_errors(self):
    cases = [  # (the form, what the message names: the place, and what is wrong)
      ({"targets": "ok bad!name"}, ("codes.x", "bad!name")),
      ({"targets": "* more"}, ("codes.x", "targets")),
      ({"build_target": "make all"}, ("codes.x", "{build_target}")),
      ({"on": {"m": {"test_target": "ctest"}}}, ("codes.x.on.m", "{test_target}")),
      ({"cmake": "not json"}, ("codes.x", "cmake")),
      ({"make": "[1, 2"}, ("codes.x", "make")),
      ({"requires_env": "A-B"}, ("codes.x", "requires_env", "A-B")),
      ({"by": {"1var": {"a": {}}}}, ("codes.x", "'1var'")),
      ({"by": {"arch": {" ": {}}}}, ("codes.x", "by arch")),
      ({"variants": {"bad name": {}}}, ("codes.x", "'bad name'")),
      ({"variants": {"v": {"tunnel": "all x.org"}}}, ("codes.x.variants.v", "tunnel")),
      ({"variants": {"v": {"targets": "a b?"}}}, ("codes.x.variants.v", "b?")),
      ({"by": {"arch": {"zen": {"vars": "= 1"}}}}, ("codes.x.by.arch.zen vars", "line 1")),
      ({"run_env": "", "run_launcher": "pbs"}, ("codes.x run", "scheduler")),
    ]
    for f, frags in cases:
      with self.subTest(f=f):
        with self.assertRaises(ValueError) as e:
          from_form("codes", f, "x")
        for frag in frags:
          self.assertIn(frag, str(e.exception))


class StudyTomlTest(unittest.TestCase):
  def test_study_written_with_these_writers_reads_back(self):
    from shipyard.studies import study_toml
    data = {"name": "s", "description": "one line", "code": "demo", "targets": ["local%default", "m%gnu:12"],
            "script": "job.sh", "axes": {"n": [1, 2], "odd key": ["a b", 'q"']},
            "files": [{"source": "in.txt", "to": "input/in.txt"}]}
    self.assertEqual(tomllib.loads(study_toml(data)), data)

  def test_an_outputs_condition_after_its_path(self):
    from shipyard.studies import outputs_from_form, study_toml
    out = outputs_from_form([{"name": "big", "path": "big.h5", "about": "x", "when": " code == kronos and nodes > 10 "}, {"path": "a", "when": ""}])
    self.assertEqual(out, [{"name": "big", "path": "big.h5", "when": "code == kronos and nodes > 10", "about": "x"}, {"path": "a"}])
    text = study_toml({"name": "s", "output": out})
    self.assertIn('path = "big.h5"\nwhen = "code == kronos and nodes > 10"\nabout = "x"', text)
    self.assertEqual(tomllib.loads(text)["output"], out)

  def test_an_outputs_condition_at_its_field(self):
    """A study's error of an output file's condition: at the form's row of its name, else of its path; another as it is."""
    from shipyard.studies import when_field
    rows = [{"name": "", "path": ""}, {"name": "", "path": "o.json"}, {"name": "big", "path": "big.h5"}]
    for msg, path in (("s: output file big: when = 'm': m: no name", ["outputs", 2, "when"]), ("s: output file o.json: when = 'n >': invalid syntax", ["outputs", 1, "when"]),
                      ("s: output file 'o.json': when = a condition, one line", ["outputs", 1, "when"])):
      e = when_field(ValueError(msg), rows)
      self.assertEqual((type(e), e.path, e.step, str(e)), (FieldError, path, "outputs", msg))
    for e in (ValueError("s: output file big: its path"), ValueError("s: output file gone: when = 'm': m: no name"), FieldError("output file big: when = x", ["outputs", 0, "path"])):
      self.assertIs(when_field(e, rows), e)


# --- as the page saves them: config_view and save_entity --------------------------------------------------

class SaveEntityTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.stack = contextlib.ExitStack()
    try:  # (tearDownClass does not run if this fails: close what is open then)
      cls.sb = Sandbox(study=False)
      cls.stack.callback(cls.sb.close)
      cls.stack.enter_context(cls.sb.patched_env())  # (the Yard's HOME: the sandbox's, ~/.ssh included)
      cls.y = cls.sb.yard()
      cls.stack.callback(cls.y.db.close)
    except BaseException:
      cls.stack.close()
      raise

  @classmethod
  def tearDownClass(cls):
    cls.stack.close()

  def file_data(self, kind, name):
    return tomllib.loads((self.sb.cfg_dir / kind / f"{name}.toml").read_text())[kind][name]

  def test_unchanged_forms_save_the_same(self):
    view = self.y.config_view()
    self.assertIsNone(view["error"])
    for kind, name in (("machines", "local"), ("codes", "demo")):
      with self.subTest(kind=kind):
        before = self.file_data(kind, name)
        self.y.save_entity(kind, name, form=view[kind][name]["form"])
        self.assertEqual(self.file_data(kind, name), before)
        self.assertEqual(self.y.config_view()[kind][name]["form"], view[kind][name]["form"])

  def test_create_machine_from_form(self):
    form = {"title": "formed", "host": "", "root": str(self.sb.tmp / "root2"), "jobs": "3", "vars": "np = 8",
            "envs": {"gnu": {"env": "export A=1", "jobs": ""}}}
    n = self.y.config_view()["next_id"]["machines"]
    r = self.y.save_entity("machines", None, form=form, create=True)
    self.addCleanup(self.y.delete_entity, "machines", n)
    self.assertEqual((r["id"], r["title"]), (n, "formed"))
    self.assertEqual(Path(r["file"]), self.sb.cfg_dir / "machines" / f"{n}.toml")
    self.assertEqual(self.file_data("machines", n),
                     {"title": "formed", "root": str(self.sb.tmp / "root2"), "jobs": 3, "vars": {"np": 8},
                      "envs": {"gnu": {"env": "export A=1"}}})
    shown = self.y.config_view()["machines"][n]["form"]
    self.assertEqual((shown["title"], shown["jobs"], shown["vars"], shown["envs"]["gnu"]["env"]), ("formed", "3", "np = 8", "export A=1"))
    with self.assertRaises(FieldError) as e:  # (there is one of that title now)
      self.y.save_entity("machines", None, form=form, create=True)
    self.assertEqual(e.exception.path, ["title"])
    self.assertIn("also the title of machine " + n, str(e.exception))

  def test_invalid_form_writes_nothing(self):
    files = sorted(p.name for p in (self.sb.cfg_dir / "machines").iterdir())
    with self.assertRaises(ValueError) as e:
      self.y.save_entity("machines", None, form={"title": "never", "root": "/r", "max_builds": "0"}, create=True)
    self.assertIn("max_builds", str(e.exception))
    with self.assertRaisesRegex(FieldError, "is the id of machine local"):  # (another's id)
      self.y.save_entity("machines", None, form={"title": "local", "root": "/r"}, create=True)
    self.assertEqual(sorted(p.name for p in (self.sb.cfg_dir / "machines").iterdir()), files)

  def test_draft_shows_toml_and_problem_without_writing(self):
    form = to_form("codes", {"title": "Drafted", "path": str(self.sb.code), "machines": ["local"], "build_system": "cmake"})
    n = self.y.config_view()["next_id"]["codes"]
    r = self.y.config_draft("codes", None, form=form)
    self.assertIsNone(r["error"])
    self.assertEqual(tomllib.loads(r["toml"]), {"codes": {n: {"title": "Drafted", "path": str(self.sb.code), "machines": ["local"],
                                                              "build_system": "cmake"}}})
    form["machines"] = ["nosuch"]
    r = self.y.config_draft("codes", None, form=form)
    self.assertIn("nosuch", r["error"] or "")
    self.assertFalse((self.sb.cfg_dir / "codes" / f"{n}.toml").exists())
    self.assertEqual(self.y.config_view()["next_id"]["codes"], n)  # (nothing taken)

  def test_what_the_form_does_not_show_stays(self):
    self.y.save_entity("machines", None, create=True, raw=(
      '[machines.keeper]\ntitle = "Keeper"\nroot = "/k"\nflags = { cxx = ["-O2"] }\nrun = { scheduler = "none" }\n\n'
      '[machines.keeper.envs.e]\nflags = { c = ["-g"] }\nrun = { parallel = 2 }\n'))
    form = {"root": "/k2", "envs": {"e": {"jobs": "2"}}}  # (no title, no run_*, no flags: kept as they were)
    self.y.save_entity("machines", "keeper", form=form)
    self.assertEqual(self.file_data("machines", "keeper"),
                     {"title": "Keeper", "root": "/k2", "flags": {"cxx": ["-O2"]}, "run": {"scheduler": "none"},
                      "envs": {"e": {"jobs": 2, "flags": {"c": ["-g"]}, "run": {"parallel": 2}}}})
    self.assertTrue((self.sb.cfg_dir / "machines" / "keeper.toml").read_text().startswith('[machines.keeper]\ntitle = "Keeper"\n'))
    form = dict(to_form("machines", self.file_data("machines", "keeper")), run_launcher="", flags="")
    self.y.save_entity("machines", "keeper", form=form)  # (shown and emptied: gone)
    data = self.file_data("machines", "keeper")
    self.assertNotIn("run", data)
    self.assertNotIn("flags", data)
    self.assertEqual(data["envs"]["e"]["run"], {"parallel": 2})

  def test_code_moved_out_of_a_shared_file(self):
    shared = self.sb.write("shared.toml", f"""\
      # both of them
      [codes.one]
      path = "{self.sb.code}"
      machines = ["local"]

      [codes.two]
      path = "{self.sb.code}"
      machines = ["local"]
      """)
    main = self.sb.config.read_text()
    self.sb.config.write_text('include = ["shared.toml"]\n' + main)

    def undo():  # (even if it fails half way: the other tests see the configuration as it was)
      self.sb.config.write_text(main)
      for p in (shared, self.sb.cfg_dir / "codes" / "one.toml", self.sb.cfg_dir / "codes" / "two.toml"):
        p.unlink(missing_ok=True)
      self.y._config = None
    self.addCleanup(undo)
    self.y._config = None
    form = self.y.config_view()["codes"]["one"]["form"]
    form["description"] = "moved"
    r = self.y.save_entity("codes", "one", form=form)
    self.assertEqual(Path(r["file"]), self.sb.cfg_dir / "codes" / "one.toml")
    self.assertEqual(self.file_data("codes", "one")["description"], "moved")
    rest = shared.read_text()
    self.assertIn("# both of them", rest)
    self.assertEqual(list(tomllib.loads(rest)["codes"]), ["two"])
    self.y.delete_entity("codes", "two")
    self.y.delete_entity("codes", "one")

  def test_build_type_changes_one_line(self):
    p = self.sb.write("codes/typed.toml", f"""\
      # keep me
      [codes.typed]
      path = "{self.sb.code}"  # the source
      machines = ["local"]
      build_system = "cmake"
      build_type = "Release"
      """)
    self.y._config = None
    r = self.y.set_build_type("typed", "local%default", "default", "Debug", scope="code")
    self.assertTrue(r["kept_comments"])
    text = p.read_text()
    self.assertIn("# keep me", text)
    self.assertIn("# the source", text)
    self.assertEqual(tomllib.loads(text)["codes"]["typed"]["build_type"], "Debug")
    self.y.set_build_type("typed", "local%default", "default", "RelWithDebInfo", scope="machine")
    data = self.file_data("codes", "typed")
    self.assertEqual((data["build_type"], data["on"]["local%default"]), ("Debug", {"build_type": "RelWithDebInfo"}))
    self.y.set_build_type("typed", "local%default", "default", "", scope="machine")
    self.assertNotIn("on", self.file_data("codes", "typed"))
    self.assertIn("# keep me", p.read_text())

  def test_unchanged_form_keeps_an_empty_variant(self):
    p = self.sb.write("codes/plainvar.toml", f"""\
      [codes.plainvar]
      path = "{self.sb.code}"
      machines = ["local"]

      [codes.plainvar.variants.plain]
      """)

    def undo():
      p.unlink(missing_ok=True)
      self.y._config = None
    self.addCleanup(undo)
    self.y._config = None
    self.assertEqual(sorted(self.y.config().variants("plainvar")), ["default", "plain"])
    self.y.save_entity("codes", "plainvar", form=self.y.config_view()["codes"]["plainvar"]["form"])
    self.assertEqual(self.file_data("codes", "plainvar")["variants"], {"plain": {}})
    self.assertEqual(sorted(self.y.config().variants("plainvar")), ["default", "plain"])

  def test_variant_build_type_removed_keeps_the_variant(self):
    p = self.sb.write("codes/dbgvar.toml", f"""\
      # keep me
      [codes.dbgvar]
      path = "{self.sb.code}"
      machines = ["local"]
      build_system = "cmake"

      [codes.dbgvar.variants.dbg]
      """)

    def undo():
      p.unlink(missing_ok=True)
      self.y._config = None
    self.addCleanup(undo)
    self.y._config = None
    self.y.set_build_type("dbgvar", "local%default", "dbg", "Debug", scope="variant")
    self.assertEqual(self.file_data("codes", "dbgvar")["variants"], {"dbg": {"build_type": "Debug"}})
    r = self.y.set_build_type("dbgvar", "local%default", "dbg", "")
    self.assertTrue(r["kept_comments"])
    self.assertIn("# keep me", p.read_text())
    self.assertEqual(self.file_data("codes", "dbgvar")["variants"], {"dbg": {}})
    self.assertEqual(sorted(self.y.config().variants("dbgvar")), ["dbg", "default"])

  def test_unchanged_form_with_date_vars_saves(self):
    self.y.save_entity("machines", None, create=True, raw=(
      f'[machines.dated]\nroot = "{self.sb.tmp / "dated"}"\nvars = {{ d = "2024-01-01", t = "12:30:00", b = "a[" }}\n'))
    self.addCleanup(self.y.delete_entity, "machines", "dated")
    before = self.file_data("machines", "dated")
    self.y.save_entity("machines", "dated", form=self.y.config_view()["machines"]["dated"]["form"])
    self.assertEqual(self.file_data("machines", "dated"), before)

  def test_build_type_line_inside_a_command_left_alone(self):
    configure = "build_type=Weird\ncmake -S {src} -B {build}"
    self.sb.write("codes/scripted.toml", f"""\
      [codes.scripted]
      path = "{self.sb.code}"
      machines = ["local"]
      configure = '''
      {configure.splitlines()[0]}
      {configure.splitlines()[1]}
      '''
      build_type = "Release"
      """)
    self.y._config = None
    self.y.set_build_type("scripted", "local%default", "default", "Debug", scope="code")
    data = self.file_data("codes", "scripted")
    self.assertEqual(data["build_type"], "Debug")
    self.assertEqual(data["configure"].strip("\n"), configure)  # (the line in the command as it was)

  def test_title_of_a_machine_in_use_changes(self):
    """A code names local: its title changes all the same (the code names it by its id), in its own file."""
    form = self.y.config_view()["machines"]["local"]["form"]
    before, code = self.file_data("machines", "local"), (self.sb.cfg_dir / "codes" / "demo.toml").read_text()
    self.addCleanup(self.y.save_entity, "machines", "local", form=form)
    r = self.y.save_entity("machines", "local", form=dict(form, title="Elsewhere"))
    self.assertEqual((r["id"], r["title"], r["moved"]), ("local", "Elsewhere", []))
    self.assertEqual(Path(r["file"]), self.sb.cfg_dir / "machines" / "local.toml")
    self.assertEqual(self.file_data("machines", "local"), {"title": "Elsewhere", **before})
    self.assertEqual((self.sb.cfg_dir / "codes" / "demo.toml").read_text(), code)
    self.assertEqual(self.y.config().title("machines", "local"), "Elsewhere")

  def test_raw_toml_of_one_entity_only(self):
    for raw in ('[machines.a]\nroot = "/a"\n[machines.b]\nroot = "/b"\n', '[codes.c]\npath = "/c"\n', "[machines.a\n"):
      with self.subTest(raw=raw):
        with self.assertRaises(ValueError):
          self.y.save_entity("machines", None, raw=raw, create=True)
    for kind, name in (("machines", "a"), ("machines", "b"), ("codes", "c"), ("machines", "c")):
      self.assertFalse((self.sb.cfg_dir / kind / f"{name}.toml").exists(), (kind, name))


if __name__ == "__main__":
  unittest.main()
