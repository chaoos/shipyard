"""A study of before ([[use]], build_target, {args}) converted on its next save (studies/old.py convert): each value
by its placeholder where it goes. Opened, its form is converted; saved, its runs are the same (their job scripts, files,
environment, builds), but for a value that was an environment variable: that line moves into the job script, and the
form says so before the save."""

import contextlib
import itertools
import json
import tomllib
import unittest

from tests.support import Sandbox

from shipyard.common import FieldError
from shipyard.runs.helpers import run_texts
from shipyard.studies import convert, study_from_form, study_to_form, study_toml

T = "local%default"
HEAD = 'code = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n'
TWO = 'code = ["demo", "mini"]\ntargets = ["local%default"]\nscript = "job.sh"\n'
JOB = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\n{launcher} {prefix}/bin/demo {args} --x\n"
BLOCKS = ("#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n# shipyard: for demo\n{demo.env}\n{launcher} {demo.prefix}/bin/demo {args} -a\n"
          "# shipyard: end\n# shipyard: for mini\n{mini.env}\n{launcher} {mini.prefix}/bin/demo {args} -b\n# shipyard: end\necho {args}\n")
PATCH = "--- a/main.cpp\n+++ b/main.cpp\n@@ -1 +1,2 @@\n int x;\n+int n = {n}, m = {m};\n"


def use(value, kind, **kw) -> str:
  return "\n[[use]]\n" + "\n".join(f"{k} = {json.dumps(v)}" for k, v in {"value": value, "as": kind, **kw}.items()) + "\n"


class ConvertTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    cls.sb.write("codes/mini.toml", (cls.sb.cfg_dir / "codes/demo.toml").read_text().replace("codes.demo", "codes.mini"))
    cls.stack = contextlib.ExitStack()
    cls.stack.enter_context(cls.sb.patched_env())
    cls.y = cls.sb.yard()
    cls.count = itertools.count()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.stack.close()
    cls.sb.close()

  def add(self, toml, script=JOB, files=None):
    """A study written as before: (its name, its data, its directory)."""
    name = f"s{next(self.count)}"
    d = self.sb.add_study(name, f'name = "{name}"\n' + toml, script)
    for k, v in (files or {}).items():
      (d / k).parent.mkdir(parents=True, exist_ok=True)
      (d / k).write_text(v)
    return name, tomllib.loads(f'name = "{name}"\n' + toml), d

  def texts(self, name) -> dict:
    """What the fingerprint of each run is of: {(point, build): {files, env, sbatch}}."""
    s, m = self.y.study(name), self.y.machine(T)
    root = self.y.root(m, resolve=False) or m.root_expr
    return {(r["point"]["slug"], r["instance"]): run_texts(self.y.resolve_run(s, {"id": "new", "target": r["target"], "instance": r["instance"], "rep": 1,
                                                                                  "res": {}, "point": r["point"]}, root, None), root)
            for r in self.y.runs_of(s)[0]}

  def saved(self, name, data, d):
    """The study as its converted form saves it (in a study of its own): (its form, its name, the new data)."""
    form = study_to_form(data, d)
    new, files = study_from_form(form, data)
    n2 = name + "c"
    d2 = self.sb.add_study(n2, study_toml({**new, "name": n2}), files.pop(new["script"]) if isinstance(new.get("script"), str) else "")
    for k, v in files.items():
      (d2 / k).parent.mkdir(parents=True, exist_ok=True)
      (d2 / k).write_text(v)
    return form, n2, new

  def same_runs(self, toml, script=JOB, files=None, but_env=False):
    """Converted and saved, the same runs; its form."""
    name, data, d = self.add(toml, script, files)
    form, n2, new = self.saved(name, data, d)
    self.assertNotIn("use", new)
    self.assertNotIn("build_target", new)
    a, b = self.texts(name), self.texts(n2)
    self.assertEqual(list(a), list(b))  # (the same points and builds: the same recipes)
    for k in a:
      if but_env:
        self.assertNotEqual(a[k]["env"], b[k]["env"])
        a[k]["files"].pop("job.sh"), b[k]["files"].pop("job.sh")
        a[k]["env"] = b[k]["env"]
      self.assertEqual(a[k], b[k], k)
    self.assertEqual(study_to_form(new, self.sb.studies / n2)["converted"], [])  # (saved: nothing more to convert)
    return form

  def test_run_time_uses(self):
    """Flags where {args} was, a line of an input file (one written as it is: filled in now, its braces doubled; none:
    a new one): the same job scripts and files."""
    toml = (HEAD + '[axes]\nn = [1, 2]\ns = ["a b", "c"]\nk = [3]\n[[files]]\nname = "in.txt"\nsource = "in.txt"\n'
            '[[files]]\nname = "raw.txt"\nsource = "raw.txt"\nfill = false\n'
            + use("n", "flag") + use("s", "flag", text="--s '{}'") + use("k", "file", file="in.txt") + use("k", "file", file="raw.txt", text="kk = {}")
            + use("n", "file", file="new.txt", text="steps {}"))
    form = self.same_runs(toml, files={"in.txt": "a = {n}\nk = 9\n", "raw.txt": "x = {y} {a * b} ${z}\n"})
    self.assertEqual(form["script"], JOB.replace("{args}", "--n {n} --s '{s}'"))
    self.assertEqual([(x["name"], x["text"], x["fill"]) for x in form["files"]],
                     [("in.txt", "a = {n}\nk = {k}\n", True), ("raw.txt", "x = {{y}} {{a * b}} ${z}\nkk = {k}\n", True), ("new.txt", "steps {n}\n", True)])
    self.assertEqual([(x["what"], x["to"], x["tab"]) for x in form["converted"]], [
      ("n", "--n {n} in the job script, where {args} was", "script"), ("s", "--s '{s}' in the job script, where {args} was", "script"),
      ("k", "k = {k} in the input file in.txt", "files"), ("k", "kk = {k} in the input file raw.txt", "files"), ("n", "steps {n} in the input file new.txt", "files")])
    self.assertEqual((form["uses"], form["build_target"]), ([], ""))  # (a page of before reads them)

  def test_an_environment_variable_outdates_and_says_so(self):
    toml = HEAD + '[axes]\nn = [1, 2]\ns = ["a b", "c"]\n' + use("s", "env", text="SS") + use("n", "env")
    form = self.same_runs(toml, JOB.replace("{args}", "-a"), but_env=True)
    self.assertEqual(form["script"], JOB.replace("{env}\n", '{env}\nexport SS="{s}"\nexport n={n}\n').replace("{args}", "-a"))
    self.assertEqual([x.get("outdates") for x in form["converted"]], [True, True])
    self.assertIn("its runs become outdated", form["converted"][0]["to"])

  def test_args_in_blocks_codes_and_groups(self):
    """{args} in a code's block: its flags; outside, flags that differ by code: a job script per code; a run group:
    the flags of its codes; job scripts of some machines; the profiler's command."""
    flags = '[axes]\nn = [1, 2]\nm = [5]\n' + use("n", "flag") + use("m", "flag", code="mini", text="-m={}")
    form = self.same_runs(TWO + flags, BLOCKS)
    self.assertFalse(form["one_script"])
    self.assertEqual(form["scripts"]["demo"], BLOCKS.replace("{args} -a", "--n {n} -a").replace("{args} -b", "--n {n} -m={m} -b").replace("echo {args}", "echo --n {n}"))
    self.assertEqual(form["scripts"]["mini"], form["scripts"]["demo"].replace("echo --n {n}", "echo --n {n} -m={m}"))
    self.assertEqual([x["to"] for x in form["converted"]], ["--n {n} in the job scripts, where {args} was", "-m={m} for mini in the job scripts, where {args} was"])
    same = self.same_runs(TWO + flags.replace('code = "mini"\n', ""), BLOCKS)  # (the same flags: one job script stays)
    self.assertNotIn("scripts", same)
    self.assertEqual(same["script"].count("--n {n} -m={m}"), 3)
    group = self.same_runs(TWO + 'run_groups = [["demo:default", "mini:default"]]\n' + flags.replace('code = "mini"\n', ""), BLOCKS)
    self.assertEqual(group["script"].count("--n {n} -m={m}"), 3)
    jobs = (HEAD + '[axes]\nn = [1, 2]\n[profile]\ntool = "custom"\ncommand = "prof {args} --"\n[[job]]\nmachines = ["local%default"]\nscript = "j2.sh"\n'
            + use("n", "flag"))
    name, data, d = self.add(jobs, JOB.replace("{args}", "{profile} {args}"), {"j2.sh": JOB.replace("--x", "--y {args}")})
    form = study_to_form(data, d)
    self.assertEqual((form["jobs"][0]["script"], form["profile"]["command"]), (JOB.replace("{args} --x", "--n {n} --y --n {n}"), "prof --n {n} --"))
    self.assertEqual(self.texts(name), self.texts(self.saved(name, data, d)[1]))

  def test_args_left_where_the_flags_differ_and_save_refuses(self):
    """A job script of some machines that runs codes whose flags differ, {args} outside their blocks: left, said, and
    Save refuses it there with the flags to write."""
    toml = TWO + '[axes]\nn = [1, 2]\n[[job]]\nmachines = ["local%default"]\nscript = "j2.sh"\n' + use("n", "flag", code="mini")
    name, data, d = self.add(toml, BLOCKS, {"j2.sh": JOB})
    form = study_to_form(data, d)
    self.assertIn("{args}", form["jobs"][0]["script"])
    self.assertEqual([x["what"] for x in form["converted"] if x.get("left")], ["{args}"])
    with self.assertRaises(FieldError) as e:
      study_from_form(form, data)
    self.assertEqual(e.exception.path, ["jobs", 0, "script"])
    self.assertIn("demo: none; mini: --n {n}", str(e.exception))

  def test_args_without_flags(self):
    """Taken out when a study is opened (it was empty); what a page sends is kept as typed, and said."""
    form = self.same_runs(HEAD + '[axes]\nn = [1, 2]\n', JOB.replace("--x", "--n {n}"))
    self.assertEqual(form["script"], JOB.replace("{args}", "").replace("--x", "--n {n}"))
    self.assertEqual([x["what"] for x in form["converted"]], ["{args}"])
    name, data, d = self.add(HEAD + '[axes]\nn = [1, 2]\n', JOB.replace("--x", "--n {n}"))
    new, files = study_from_form({**study_to_form(data, d), "script": JOB}, data)
    self.assertEqual(files["job.sh"], JOB)
    self.assertEqual(self.y.study(name).args_warnings(), ["the job script: {args} is no longer used: write the values ({NAME}) there"])
    self.assertEqual(convert({"code": "demo", "script": JOB}, strip_args=False)[1], [])

  def test_a_value_named_args_wins(self):
    name, *_ = self.add(HEAD + '[axes]\nargs = ["x", "y"]\n', JOB)
    self.assertEqual(sorted(t["files"]["job.sh"].splitlines()[-1] for t in self.texts(name).values()),
                     ["srun {root}/envs/default/install/demo/default/bin/demo x --x", "srun {root}/envs/default/install/demo/default/bin/demo y --x"])

  def test_compile_time_uses_and_build_target(self):
    """Into Build, the same recipes (the same builds); a value used as patch: the patches' values; build_target: [build]
    target (the user's studies 1 and 3: the hash of before)."""
    ax = '[axes]\nn = [1, 2]\nm = [5]\n'
    pt = '[[patch]]\nfile = "main.cpp"\ndiff = "p.diff"\n[[patch]]\nfile = "o.cpp"\ndiff = "o.diff"\n'
    files = {"p.diff": PATCH, "o.diff": PATCH.replace("main.cpp", "o.cpp")}
    toml = (HEAD + 'build_target = ["WilsonDirac", "WilsonDiracSchur"]\n' + ax + pt + use("n", "make") + use("m", "cmake", text="-DM={}")
            + use("n", "template", file="a.in") + use("m", "script", text="echo $m") + use("n", "patch", patches=["o.cpp"]))
    form = self.same_runs(toml, JOB.replace("{args}", "--n {n} --m {m}"), files)
    self.assertEqual(form["build"]["demo"], {"ref": "", "markers": [{"file": "a.in", "marker": "@n@", "text": "{n}"}],
                                            "scripts": [{"src": "here", "lang": "shell", "file": "", "args": "", "text": "echo $m", "values": ["m"]}],
                                            "cmake_args": ["-DM={m}"], "make_args": ["n={n}"], "target": "WilsonDirac WilsonDiracSchur",
                                            "order": ["make", "cmake", "marker", "script"]})
    self.assertEqual([p.get("values") for p in form["patches"]], [["m"], None])
    self.assertEqual(form["converted"][-1]["to"], "Build: Build target WilsonDirac WilsonDiracSchur")
    for targets, h in ((["WilsonDirac", "WilsonDiracSchur"], "e2390d45282f"), (["WilsonDirac"], "a01328c81a38")):
      name, data, d = self.add(HEAD + f"build_target = {targets!r}\n".replace("'", '"') + ax, JOB.replace("{args}", "--n {n} --m {m}"))
      n2 = self.saved(name, data, d)[1]
      self.assertEqual({r["instance"].partition("#")[0] for r in self.y.runs_of(self.y.study(n2))[0]}, {f"default[+{h}]"})
    repo = convert({"code": "demo", "uses": [{"value": "m", "as": "script", "src": "repo", "file": "set.py", "text": "--m {}"}]})[0]
    self.assertEqual(repo["build"]["demo"]["scripts"], [{"src": "repo", "lang": "python", "file": "set.py", "args": "--m {m}", "text": "", "values": ["m"]}])
    branch = self.same_runs(HEAD + '[axes]\nn = [1]\nV = ["main"]\n' + use("V", "branch", text="{}"), JOB.replace("{args}", "--n {n}"))
    self.assertEqual(branch["build"]["demo"]["ref"], "{V}")

  def test_a_page_of_before(self):
    """It sends uses and build_target (its study converted when it opened it: none), without build: kept from
    study.toml; what it sends in them is converted."""
    name, data, d = self.add(HEAD + '[build]\ncmake_args = ["-Dn={n}"]\n[axes]\nn = [1, 2]\n', JOB.replace("{args}", ""))
    form = {k: v for k, v in study_to_form(data, d).items() if k not in ("build", "converted")}
    new, files = study_from_form({**form, "uses": [{"value": "n", "as": "flag", "text": ""}], "script": JOB, "build_target": "a b"}, data)
    self.assertEqual(new["build"], {"cmake_args": ["-Dn={n}"], "target": ["a", "b"]})
    self.assertEqual(files["job.sh"], JOB.replace("{args}", "--n {n}"))
    self.assertNotIn("use", new)
    new, _ = study_from_form({**form, "uses": [], "build_target": ""}, data)
    self.assertEqual(new["build"], {"cmake_args": ["-Dn={n}"]})
    # a study not yet saved since (build_target, as the user's study 3): such a page was sent no target (it went into
    # build), and saving it keeps the target, so its builds stay the same
    name, data, d = self.add(HEAD + 'build_target = ["WilsonDirac"]\n[axes]\nn = [1, 2]\n', JOB.replace("{args}", ""))
    form = {k: v for k, v in study_to_form(data, d).items() if k not in ("build", "converted")}
    self.assertEqual(form["build_target"], "")
    new, _ = study_from_form({**form, "title": "t"}, data)
    self.assertEqual((new["build"], new.get("build_target")), ({"target": ["WilsonDirac"]}, None))
    name, data, d = self.add(TWO + 'build_target = { mini = ["m1"] }\n[axes]\nn = [1, 2]\n', JOB.replace("{args}", ""))
    form = {k: v for k, v in study_to_form(data, d).items() if k not in ("build", "converted")}
    self.assertEqual(study_from_form(form, data)[0]["build"], {"mini": {"target": ["m1"]}})

  def test_restore_of_a_version_with_use_opens_converted(self):
    name, data, d = self.add(HEAD + '[axes]\nn = [1, 2]\n' + use("n", "flag"))
    self.y.studies()
    self.y.save_study(name, study_to_form(data, d), base=self.y.study_base(name))
    self.assertNotIn("[[use]]", (d / "study.toml").read_text())
    self.assertIn("--n {n}", (d / "job.sh").read_text())
    r = self.y.history_restore("studies", name, 1)
    self.assertEqual((r["form"]["uses"], r["form"]["script"]), ([], JOB.replace("{args}", "--n {n}")))
    self.assertEqual(r["form"]["converted"][0]["what"], "n")


if __name__ == "__main__":
  unittest.main()
