"""A study's changes to the build as [build] (shipyard.studies.build): the same recipes (entries, hash: the same builds)
of [build] as of [[use]] and build_target of before, read as they were; what is compiled in; the checks; the form keeps
[build] (a page of before too) and writes it into study.toml."""

import itertools
import textwrap
import tomllib
import unittest

from tests.support import Sandbox

from shipyard.common import FieldError
from shipyard.studies import Study, study_from_form, study_to_form, study_toml

HEAD = 'code = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n'
JOB = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\n{launcher} {prefix}/bin/demo --n {n}\n"
PATCH = "--- a/main.cpp\n+++ b/main.cpp\n@@ -1 +1,2 @@\n int x;\n+int n = {n}, b = {b[1]}, l = {local_size[3]}, g = {gpus_grid[0]};\n"
# the recipes of before (the code of [[use]] at 3bad2ec), literal: the same changes must stay the same builds
OLD = {"build_target 2": "e2390d45282f", "build_target 1": "a01328c81a38"}


class BuildFieldsTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    cls.sb.write("codes/mini.toml", (cls.sb.cfg_dir / "codes/demo.toml").read_text().replace("codes.demo", "codes.mini"))
    with cls.sb.patched_env():
      cls.cfg = cls.sb.yard().config()
    cls.count = itertools.count()

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def load(self, toml, script=JOB, files=None) -> Study:
    d = self.last = self.sb.tmp / "loose" / f"s{next(self.count)}"
    d.mkdir(parents=True)
    (d / "job.sh").write_text(script)
    for k, v in (files or {}).items():
      (d / k).parent.mkdir(parents=True, exist_ok=True)
      (d / k).write_text(v)
    (d / "study.toml").write_text(textwrap.dedent(toml))
    return Study(d / "study.toml", self.cfg)

  def same(self, old, new, p, files=None, code=None):
    """The recipe of point p of the study of old ([[use]]) and of new ([build]): the same (list and hash); it."""
    a, b = self.load(old, files=files), self.load(new, files=files)
    a, b = (a.view(code), b.view(code)) if code else (a, b)
    self.assertEqual(a.recipe(p), b.recipe(p))
    return b.recipe(p)

  def test_build_target_of_before_and_build_target_give_the_hash_of_before(self):
    for targets, key in ((["WilsonDirac", "WilsonDiracSchur"], "build_target 2"), (["WilsonDirac"], "build_target 1")):
      t = ", ".join(f'"{x}"' for x in targets)
      rid, rec = self.same(HEAD + f"build_target = [{t}]\n", HEAD + f"[build]\ntarget = [{t}]\n", {})
      self.assertEqual(rid, OLD[key])  # (the user's studies 1 and 3: their builds stay)
      self.assertEqual(rec, [{"as": "build_target", "targets": targets}])
    self.assertEqual(self.load(HEAD + 'build_target = "a b"\n').recipe({})[1], [{"as": "build_target", "targets": ["a", "b"]}])

  def test_each_kind_alone_as_use_and_as_build(self):
    ax = '[axes]\nn = [4]\nb = ["2x3"]\n'
    cases = {
      "cmake": ('[[use]]\nvalue = "n"\nas = "cmake"\n', '[build]\ncmake_args = ["-Dn={n}"]\n',
                [{"as": "cmake", "arg": "-Dn=4"}]),
      "cmake text": ('[[use]]\nvalue = "b"\nas = "cmake"\ntext = "-DB={b[1]} -DW={}"\n', '[build]\ncmake_args = ["-DB={b[1]} -DW={b}"]\n',
                     [{"as": "cmake", "arg": "-DB=3 -DW=2x3"}]),
      "make": ('[[use]]\nvalue = "n"\nas = "make"\n', '[build]\nmake_args = ["n={n}"]\n', [{"as": "make", "arg": "n=4"}]),
      "marker": ('[[use]]\nvalue = "n"\nas = "template"\nfile = "c.h.in"\n', '[[build.marker]]\nfile = "c.h.in"\nmarker = "@n@"\ntext = "{n}"\n',
                 [{"as": "template", "file": "c.h.in", "marker": "@n@", "value": "4"}]),
      "script here": ('[[use]]\nvalue = ["n", "b"]\nas = "script"\ntext = "echo $n $b\\n"\n',
                      '[[build.script]]\ntext = "echo $n $b\\n"\nvalues = ["n", "b"]\n',
                      [{"as": "script", "lang": "shell", "text": "echo $n $b\n", "name": "n", "value": "4", "more": {"b": "2x3"}}]),
      "script of the code": ('[[use]]\nvalue = "n"\nas = "script"\nfile = "tools/set.py"\ntext = "--n {}"\n',
                             '[[build.script]]\nfile = "tools/set.py"\nargs = "--n {n}"\nvalues = ["n"]\n',
                             [{"as": "script", "lang": "python", "file": "tools/set.py", "name": "n", "value": "4", "args": "--n 4"}]),
      "script of the code, no text": ('[[use]]\nvalue = "n"\nas = "script"\nfile = "set.sh"\n', '[[build.script]]\nfile = "set.sh"\nargs = "{n}"\nvalues = ["n"]\n',
                                      [{"as": "script", "lang": "shell", "file": "set.sh", "name": "n", "value": "4", "args": "4"}]),
    }
    for what, (use, build, rec) in cases.items():
      with self.subTest(what):
        self.assertEqual(self.same(HEAD + use + ax, HEAD + build + ax, {"n": 4, "b": "2x3"})[1], rec)

  def test_a_script_without_values_and_a_computed_value_in_an_argument(self):
    s = self.load(HEAD + '[[build.script]]\ntext = "sed -i s/a/b/ x.c"\n[axes]\nn = [4]\n')
    self.assertEqual(s.recipe({"n": 4})[1], [{"as": "script", "lang": "shell", "text": "sed -i s/a/b/ x.c", "name": "VALUE", "value": ""}])
    s = self.load(HEAD + '[build]\ncmake_args = ["-DV={vol}", "-DH={n * 2}"]\n[axes]\nn = [4]\n[computed]\nvol = "n ** 3"\n')
    self.assertEqual(s.recipe({"n": 4})[1], [{"as": "cmake", "arg": "-DV=64"}, {"as": "cmake", "arg": "-DH=8"}])
    self.assertEqual(s.build_names(), {"vol": ["CMake arguments"], "n": ["CMake arguments"]})
    self.assertEqual(list(s.build_names()), ["n", "vol"])  # (the same order in every process)

  def test_mixed_in_another_order_keeps_its_order(self):
    """[[use]] in the order written: converted with [build] order (else its builds would be made anew); the default order
    otherwise: markers, scripts, CMake, make."""
    ax = '[axes]\nn = [4]\nm = [5]\n'
    use = ('[[use]]\nvalue = "n"\nas = "make"\n[[use]]\nvalue = "m"\nas = "cmake"\n[[use]]\nvalue = "n"\nas = "template"\nfile = "a.in"\n'
           '[[use]]\nvalue = "m"\nas = "cmake"\ntext = "-DM2={}"\n')
    build = '[build]\ncmake_args = ["-Dm={m}", "-DM2={m}"]\nmake_args = ["n={n}"]\norder = ["make", "cmake", "marker", "cmake"]\n[[build.marker]]\nfile = "a.in"\nmarker = "@n@"\ntext = "{n}"\n'
    rid, rec = self.same(HEAD + use + ax, HEAD + build + ax, {"n": 4, "m": 5})
    self.assertEqual([x["as"] for x in rec], ["make", "cmake", "template", "cmake"])
    self.assertEqual(self.load(HEAD + use + ax).build["demo"]["order"], ["make", "cmake", "marker", "cmake"])
    plain = self.load(HEAD + build.replace('order = ["make", "cmake", "marker", "cmake"]\n', "") + ax).recipe({"n": 4, "m": 5})
    self.assertEqual([x["as"] for x in plain[1]], ["template", "cmake", "cmake", "make"])
    self.assertNotEqual(plain[0], rid)
    in_order = '[[use]]\nvalue = "n"\nas = "template"\nfile = "a.in"\n[[use]]\nvalue = "m"\nas = "cmake"\n'
    self.assertEqual(self.load(HEAD + in_order + ax).build["demo"]["order"], [])  # (the default: none kept)

  def test_patches_as_before_and_values_of_a_patch(self):
    sc = ('[scaling]\nkind = "strong"\nover = "gpus"\ncounts = ["1x1x1x2"]\nsize = ["8x8x8x8"]\n[axes]\nn = [4]\nb = ["2x3"]\n'
          '[[patch]]\nfile = "main.cpp"\ndiff = "p.diff"\n')
    p = {"n": 4, "b": "2x3", "gpus": 2, "gpus_grid": "1x1x1x2", "size": "8x8x8x8", "local_size": "8x8x8x4"}
    s = self.load(HEAD + sc, files={"p.diff": PATCH})
    rec = s.recipe(p)[1]
    self.assertEqual(rec, [{"as": "patch", "file": "main.cpp", "diff": PATCH.replace("{n}", "4").replace("{b[1]}", "3").replace("{local_size[3]}", "4").replace("{gpus_grid[0]}", "1"),
                            "values": {"{n}": "4", "{b[1]}": "3", "{local_size[3]}": "4", "{gpus_grid[0]}": "1"}}])
    # a value used as patch of another file: not filled into this one (values: the others)
    other = '[[patch]]\nfile = "o.cpp"\ndiff = "o.diff"\n[[use]]\nvalue = "n"\nas = "patch"\npatches = ["o.cpp"]\n'
    files = {"p.diff": PATCH, "o.diff": PATCH.replace("main.cpp", "o.cpp")}
    old = self.load(HEAD + sc + other, files=files)
    self.assertEqual(old.patches[0]["values"], ["b", "local_size", "gpus_grid"])
    self.assertNotIn("values", old.patches[1])
    self.assertIn("int n = {n},", old.recipe(p)[1][0]["diff"])
    new = self.load(HEAD + sc.replace('diff = "p.diff"\n', 'diff = "p.diff"\nvalues = ["b", "local_size", "gpus_grid"]\n') + other.split("[[use]]")[0], files=files)
    self.assertEqual(old.recipe(p), new.recipe(p))
    self.assertEqual(self.load(HEAD + sc.replace('diff = "p.diff"\n', 'diff = "p.diff"\nvalues = []\n'), files=files).recipe(p)[1][0]["diff"], PATCH)
    self.assertEqual(list(new.build_names()), ["b", "local_size", "gpus_grid", "n"])  # (in order: the builds' columns; not by a set's)
    self.assertEqual(new.build_names()["n"], ["patch of o.cpp"])

  def test_the_branch_by_ref(self):
    ax = '[axes]\nV = ["1.0", "2.0"]\n'
    old = self.load(HEAD + '[[use]]\nvalue = "V"\nas = "branch"\ntext = "release/{}"\n' + ax)
    new = self.load(HEAD + '[build]\nref = "release/{V}"\n' + ax)
    for s in (old, new):
      self.assertTrue(s.has_ref())
      self.assertEqual(s.ref_of({"V": "2.0"}), "release/2.0")
      self.assertIsNone(s.ref_of({}))  # (a value not known there: the variant's)
      self.assertEqual(s.recipe({"V": "2.0"}), (None, []))
    self.assertEqual(self.load(HEAD + '[build]\nref = "v1.2"\n').ref_of({}), "v1.2")  # (a constant: that one for all)
    self.assertFalse(self.load(HEAD).has_ref())
    with self.assertRaisesRegex(ValueError, "not a branch"):
      self.load(HEAD + '[build]\nref = "a b"\n')

  def test_several_codes(self):
    two = 'code = ["demo", "mini"]\ntargets = ["local%default"]\nscript = "job.sh"\n[axes]\nn = [4]\n'
    old = 'build_target = { demo = ["a"] }\n' + two + '[[use]]\nvalue = "n"\nas = "cmake"\ncode = "mini"\n'
    new = two + '[build.mini]\ncmake_args = ["-Dn={n}"]\n[build.demo]\ntarget = ["a"]\n'
    for c, rec in (("mini", [{"as": "cmake", "arg": "-Dn=4"}]), ("demo", [{"as": "build_target", "targets": ["a"]}])):
      self.assertEqual(self.same(old, new, {"n": 4}, code=c)[1], rec)
    s = self.load(new)
    self.assertEqual(s.build_names("mini"), {"n": ["CMake arguments (mini)"]})
    self.assertEqual(s.build_names("demo"), {})
    self.assertEqual(s.view("demo").build_names(), {})
    self.assertEqual(s.view("mini").build_names(), {"n": ["CMake arguments (mini)"]})
    with self.assertRaisesRegex(ValueError, r"\[build.CODE\].*target is not one"):
      self.load(two + "[build]\ntarget = [\"a\"]\n")  # (a code named target: no clash, by whether there are several)

  def test_what_is_wrong(self):
    ax = '[axes]\nn = [4]\n'
    cases = {
      "unknown key": ('[build]\ncmake = ["x"]\n', "cmake: unknown", ["build", "demo"]),
      "the code": ('[build]\ncmake_args = ["-DC={code}"]\n', "same for every code", ["build", "demo", "cmake_args", 0]),
      "the repeat": ('[build]\nmake_args = ["R={repeat}"]\n', "same for every repeat", ["build", "demo", "make_args", 0]),
      "a run's own": ('[build]\ncmake_args = ["-DN={nodes}"]\n', "same for every run", ["build", "demo", "cmake_args", 0]),
      "computed of nodes": ('[build]\ncmake_args = ["-DN={per}"]\n[computed]\nper = "nodes * n"\n', "computed value of more", ["build", "demo", "cmake_args", 0]),
      "a marker's file": ('[[build.marker]]\nfile = "/etc/x"\nmarker = "@n@"\ntext = "{n}"\n', "a file of the source", ["build", "demo", "markers", 0, "file"]),
      "a marker without marker": ('[[build.marker]]\nfile = "x.in"\ntext = "{n}"\n', "marker the file has", ["build", "demo", "markers", 0, "marker"]),
      "a script both": ('[[build.script]]\nfile = "x.py"\ntext = "echo"\n', "written here", ["build", "demo", "scripts", 0, "text"]),
      "a script's value": ('[[build.script]]\ntext = "echo"\nvalues = ["m"]\n', "'m' is not a value", ["build", "demo", "scripts", 0, "values"]),
      "a script's lang": ('[[build.script]]\ntext = "echo"\nlang = "perl"\n', "lang", ["build", "demo", "scripts", 0, "lang"]),
      "args of a script here": ('[[build.script]]\ntext = "echo"\nargs = "-x"\n', "file of the code only", ["build", "demo", "scripts", 0, "args"]),
      "a target": ('[build]\ntarget = ["a b;"]\n', "target", ["build", "demo", "target"]),
      "an order": ('[build]\norder = ["cmake", "patch"]\n', "order", ["build", "demo", "order"]),
      "two targets": ('build_target = ["a"]\n[build]\ntarget = ["b"]\n', "the one or the other", None),
      "use and build": ('[build]\nmake_args = ["x=1"]\n[[use]]\nvalue = "n"\nas = "cmake"\n', "the one or the other", None),
      "patch values": ('[[patch]]\nfile = "main.cpp"\ndiff = "p.diff"\nvalues = "n"\n', "values = ", None),
    }
    for what, (toml, msg, path) in cases.items():
      with self.subTest(what), self.assertRaisesRegex(ValueError, msg) as e:
        self.load(HEAD + toml + ax, files={"p.diff": PATCH})
      if path:
        self.assertIsInstance(e.exception, FieldError)
        self.assertEqual(e.exception.path, path)
    with self.assertRaisesRegex(ValueError, "in one run, but used at compile time"):
      self.load(HEAD + 'one_run = ["n"]\n[build]\ncmake_args = ["-Dn={n}"]\n' + ax, JOB.replace("--n {n}", "--n {n}"))
    with self.assertRaisesRegex(ValueError, "in one run, but used at compile time"):  # (through a computed value)
      self.load(HEAD + 'one_run = ["n"]\n[build]\ncmake_args = ["-Dn={m}"]\n[computed]\nm = "n + 1"\n' + ax)
    self.load(HEAD + 'one_run = ["n"]\n[[patch]]\nfile = "main.cpp"\ndiff = "p.diff"\n' + ax, files={"p.diff": PATCH})  # (a patch's: as before)

  def test_compile_time_names_and_builds_of_the_plan(self):
    s = self.load(HEAD + '[build]\nref = "r{V}"\ncmake_args = ["-DA={a}"]\n[[build.marker]]\nfile = "x.in"\nmarker = "@B@"\ntext = "{b}"\n'
                  '[[build.script]]\nfile = "s.sh"\nargs = "{c}"\nvalues = ["d"]\n[axes]\nV = [1]\na = [1, 2]\nb = [1]\nc = [1]\nd = [1]\nn = [1, 2]\n')
    self.assertEqual(s.build_names(), {"V": ["the branch"], "a": ["CMake arguments"], "b": ["marker @B@ in x.in"], "c": ["script s.sh"], "d": ["script s.sh"]})
    self.assertEqual(s.repo_scripts(), ["s.sh"])
    self.assertEqual([x["name"] for x in s.unused_values()], [])  # (a in [build]: used; n in the job script)

  def test_the_form_carries_build_along(self):
    toml = (HEAD + '[build]\nref = "r{n}"\ncmake_args = ["-Dn={n}"]\ntarget = ["a", "b"]\n[[build.marker]]\nfile = "x.in"\nmarker = "@n@"\ntext = "{n}"\n'
            '[[build.script]]\ntext = "echo $n\\n"\nvalues = ["n"]\n[[build.script]]\nfile = "s.py"\nargs = "{n}"\n[axes]\nn = [4]\n')
    data = tomllib.loads(toml)
    d = self.load(toml).dir
    form = study_to_form(data, d)
    self.assertEqual(form["build"]["demo"]["cmake_args"], ["-Dn={n}"])
    self.assertEqual((form["build"]["demo"]["target"], form["build_target"]), ("a b", ""))  # (build_target: of before only)
    again, _ = study_from_form(form, data)
    self.assertEqual(again["build"], data["build"])
    page_of_before = {k: v for k, v in form.items() if k != "build"}
    self.assertEqual(study_from_form(page_of_before, data)[0]["build"], data["build"])  # (a page of before: kept)
    self.assertEqual(study_from_form({**form, "build_target": "c"}, data)[0]["build"]["target"], ["c"])  # (a page of before's field: [build] target)
    self.assertEqual(study_from_form({**form, "build_target": ""}, data)[0]["build"]["target"], ["a", "b"])  # (it shows none: kept)
    self.assertNotIn("target", study_from_form({**form, "build": {"demo": {**form["build"]["demo"], "target": ""}}}, data)[0]["build"])
    out = study_toml(again)
    self.assertEqual(tomllib.loads(out)["build"], data["build"])
    self.assertLess(out.index("[build]"), out.index("[[build.marker]]"))
    s = self.load(out)
    self.assertEqual(s.recipe({"n": 4}), self.load(toml).recipe({"n": 4}))
    # build_target of before: [build] target (converted); several codes: [build.CODE]
    plain = tomllib.loads(HEAD + 'build_target = ["x"]\n[axes]\nn = [4]\n')
    f = study_to_form(plain, d)
    self.assertEqual((f["build_target"], f["build"]["demo"]["target"]), ("", "x"))
    self.assertEqual({k: v for k, v in study_from_form(f, plain)[0].items() if "build" in k}, {"build": {"target": ["x"]}})
    two = tomllib.loads('code = ["demo", "mini"]\ntargets = ["local%default"]\nscript = "job.sh"\n[build.mini]\nmake_args = ["x={n}"]\n'
                        '[[build.mini.marker]]\nfile = "a"\nmarker = "@"\ntext = "{n}"\n[axes]\nn = [4]\n')
    f = study_to_form(two, d)
    data2, _ = study_from_form(f, two)
    self.assertEqual(data2["build"], two["build"])
    self.assertEqual(tomllib.loads(study_toml(data2))["build"], two["build"])
    self.assertEqual(self.load(study_toml(data2)).view("mini").recipe({"n": 4})[1],
                     [{"as": "template", "file": "a", "marker": "@", "value": "4"}, {"as": "make", "arg": "x=4"}])
    with self.assertRaises(FieldError) as e:
      study_from_form({**form, "build": {"demo": {"markers": [{"file": "", "marker": "@x@", "text": ""}]}}}, data)
    self.assertEqual(e.exception.path, ["build", "demo", "markers", 0, "file"])

  def test_patch_values_kept_by_a_page_that_does_not_show_them(self):
    data = tomllib.loads(HEAD + '[[patch]]\nfile = "main.cpp"\ndiff = "patches/main.cpp.diff"\nvalues = ["n"]\n[axes]\nn = [4]\n')
    d = self.load(HEAD, files={"patches/main.cpp.diff": PATCH}).dir
    form = study_to_form(data, d)
    self.assertEqual(form["patches"][0]["values"], ["n"])
    self.assertEqual(study_from_form(form, data)[0]["patch"][0]["values"], ["n"])
    edited = {**form, "patches": [{"file": "main.cpp", "diff": PATCH}]}  # (edited on the page: a row without them)
    self.assertEqual(study_from_form(edited, data)[0]["patch"][0]["values"], ["n"])


if __name__ == "__main__":
  unittest.main()
