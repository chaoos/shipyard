"""Step scripts (studies/steps.py, docs/plan/40-data-points.md §2): a study with [[step]] is a study of data points: each
step script one job step (one {launcher} line), its data points the study's points × its step scripts ({step} a value);
setup, job_time, sbatch; versions for other machines; what keeps one from being a step (a problem: not collected) and
what is only warned of. Today's Try and Run refuse such a study; its plan is still worked out."""

import itertools
import textwrap
import unittest

from tests.support import Sandbox
from tests.unit.test_studies import configure

from shipyard.studies import Study
from shipyard.studies.steps import code_lines, step_problem, step_warnings

HEAD = 'code = "demo"\ntargets = ["local%default"]\n[axes]\nn = [1, 2]\n'
STEP = '[[step]]\nname = "{name}"\ntime = "00:10:00"\nscript = """{script}"""\n'
RUN = "{launcher} {prefix}/bin/demo --n {n}\n"


def step(name="a", script=RUN, **more) -> str:
  return STEP.format(name=name, script=script) + "".join(f"{k} = {v!r}\n".replace("'", '"') for k, v in more.items())


class StepTextTest(unittest.TestCase):
  def test_one_launch_is_a_step(self):
    self.assertIsNone(step_problem(RUN))
    self.assertIsNone(step_problem("mkdir -p out\nexport A=1\n" + RUN))
    self.assertIsNone(step_problem("shipyard_capture -f a.log -t -- {launcher} {prefix}/bin/demo \\\n  --n {n}\n"))

  def test_what_is_not_a_step(self):
    for text, said in [("echo hi\n", "launches nothing"),
                       (RUN + RUN, "on lines 1 and 2: a data point is one job step"),
                       ("{launcher} a && {launcher} b\n", "more than once"),
                       ("{env}\n" + RUN, "line 1: {env} is not written"),
                       ("  {kronos.env}\n" + RUN, "{env} is not written"),
                       ("#SBATCH --nodes=2\n" + RUN, "#SBATCH lines go in the study's job options"),
                       ("# shipyard: for n\n" + RUN + "# shipyard: end\n", "no # shipyard: for blocks"),
                       ("shipyard_capture -t -- {launcher} x\n", "the step script, line 1: shipyard_capture")]:
      with self.subTest(text=text):
        self.assertIn(said, step_problem(text) or "")

  def test_a_comment_or_continuation_is_not_a_second_launch(self):
    self.assertIsNone(step_problem("# {launcher} once was here\n" + RUN))
    self.assertEqual(code_lines("a \\\n b\n\n# c\nd\n"), [(1, "a   b"), (5, "d")])

  def test_a_line_after_the_launch_is_warned_of(self):
    self.assertEqual(step_warnings(RUN), [])
    self.assertEqual(step_warnings(RUN + "# done\npython3 convert.py\n"),
                     ["line 3 runs after the launch: its failure is not the data point's (the step's exit is)"])


class Loose(unittest.TestCase):
  """Studies of study.toml files outside the configuration's studies."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    configure(cls.sb)
    cls.sb.write("codes/mini.toml", (cls.sb.cfg_dir / "codes/demo.toml").read_text().replace("codes.demo", "codes.mini"))
    with cls.sb.patched_env():
      cls.cfg = cls.sb.yard().config()
    cls.count = itertools.count()

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def load(self, toml, files=None) -> Study:
    d = self.sb.tmp / "loose" / f"s{next(self.count)}"
    d.mkdir(parents=True)
    for k, v in (files or {}).items():
      (d / k).parent.mkdir(parents=True, exist_ok=True)
      (d / k).write_text(v)
    (d / "study.toml").write_text(textwrap.dedent(toml))
    return Study(d / "study.toml", self.cfg)

  def bad(self, toml, said, files=None):
    with self.assertRaises(ValueError) as e:
      self.load(toml, files)
    self.assertIn(said, str(e.exception))

class StepStudyTest(Loose):
  def test_data_points_are_points_times_steps(self):
    s = self.load(HEAD + step("a") + step("b", "{launcher} {prefix}/bin/demo -m {n}\n"))
    self.assertTrue(s.data_points)
    self.assertIsNone(s.script_problem)
    pts, problems = s.points()
    self.assertEqual(problems, [])
    self.assertEqual([p["slug"] for p in pts], ["step=a_n=1", "step=a_n=2", "step=b_n=1", "step=b_n=2"])
    self.assertEqual(pts[2]["values"], {"step": "b", "n": 1})
    self.assertEqual(s.value_names(), ["step", "n"])
    self.assertEqual(s.all_values()["step"], ["a", "b"])

  def test_a_study_of_runs_has_no_steps(self):
    d = self.sb.tmp / "loose" / f"r{next(self.count)}"
    d.mkdir(parents=True)
    (d / "job.sh").write_text("{env}\n" + RUN)
    (d / "study.toml").write_text(HEAD.replace("[axes]", 'script = "job.sh"\n[axes]'))
    s = Study(d / "study.toml", self.cfg)
    self.assertFalse(s.data_points)
    self.assertEqual(s.steps, [])
    self.assertEqual([p["slug"] for p in s.points()[0]], ["n=1", "n=2"])

  def test_a_step_of_one_code(self):
    toml = 'code = ["demo", "mini"]\ntargets = ["local%default"]\n[axes]\nn = [1]\n' + step("both") + step("own", code="mini")
    s = self.load(toml)
    self.assertEqual([p["slug"] for p in s.points()[0]], ["code=demo_step=both_n=1", "code=mini_step=both_n=1", "code=mini_step=own_n=1"])
    self.bad(toml.replace('code = "mini"', 'code = "other"'), "step own: code = one of the study's (demo, mini)")

  def test_setup_job_time_and_sbatch(self):
    s = self.load('setup = "export X={n}\\n"\njob_time = "02:00:00"\nsbatch = ["--nodes={n}", "--partition=gpu"]\n' + HEAD + step())
    self.assertEqual((s.setup, s.job_time, s.sbatch), ("export X={n}\n", "02:00:00", ["--nodes={n}", "--partition=gpu"]))
    self.bad('setup = "{launcher} x\\n"\n' + HEAD + step(), "setup launches nothing")
    self.bad('setup = "{env}\\n"\n' + HEAD + step(), "setup, line 1: {env} is not written")
    self.bad('job_time = "soon"\n' + HEAD + step(), "job_time = the longest job")
    self.bad('job_time = "00:00:00"\n' + HEAD + step(), "job_time = the longest job")
    self.assertEqual(self.load(HEAD + step().replace('"00:10:00"', '"00:00:00"')).steps[0]["time"], "00:00:00")  # (a step: none of its own)
    self.bad('sbatch = ["--time=1:00:00"]\n' + HEAD + step(), "sbatch: --time is shipyard's")
    self.bad('sbatch = ["nodes=2"]\n' + HEAD + step(), "sbatch = [the options every job")

  def test_what_a_study_of_data_points_has_not(self):
    for key, said in [('script = "job.sh"', "script: a step script per binary"), ('one_run = ["n"]', "one_run: each value is a data point"),
                      ('run_groups = [["demo:default"]]', "run_groups: a job carries"),
                      ('[[job]]\nmachines = ["local%default"]\nscript = "j.sh"', "job: [[machine]] (setup, sbatch options")]:
      with self.subTest(key=key):
        toml = HEAD + step() + key + "\n" if key.startswith("[[") else key + "\n" + HEAD + step()
        self.bad(toml, f"a study of data points has instead {said}")
    self.bad(HEAD.replace("n = [1, 2]", "step = [1, 2]") + step(), "step: the step script is a value of each data point")

  def test_each_step_named_once_with_a_time_and_a_script(self):
    self.bad(HEAD + step("a") + step("a"), "step a twice")
    self.bad(HEAD + step("a b"), "name = its name")
    self.bad(HEAD + '[[step]]\nname = "a"\nscript = "x"\n', "step a: time = the limit of one of its data points")
    self.bad(HEAD + '[[step]]\nname = "a"\ntime = "later"\nscript = "x"\n', "step a: time = the limit")
    self.bad(HEAD + '[[step]]\nname = "a"\ntime = "5"\n', "script = the step script (its text), or file =")
    self.bad(HEAD + step(file="x.sh"), "script = the step script (its text), or file =")
    self.bad(HEAD + step(color="red"), "step a: unknown color")
    self.bad(HEAD, "")  # (neither [[step]] nor a job script: a study of runs without its job script)

  def test_a_step_script_in_a_file_is_read(self):
    s = self.load(HEAD + '[[step]]\nname = "a"\ntime = "5"\nfile = "steps/a.sh"\n', {"steps/a.sh": RUN})
    self.assertEqual(s.steps[0]["text"], RUN)
    self.assertEqual(s.steps[0]["file"], "steps/a.sh")
    self.assertIn(s.dir / "steps/a.sh", s.read)
    self.bad(HEAD + '[[step]]\nname = "a"\ntime = "5"\nfile = "../a.sh"\n', "file = a file in the study's directory")
    self.bad(HEAD + '[[step]]\nname = "a"\ntime = "5"\nfile = "none.sh"\n', "step a: [Errno 2]")

  def test_a_step_that_is_no_step_is_a_problem_of_the_study(self):
    s = self.load(HEAD + step("a") + step("b", RUN + RUN))
    self.assertEqual(s.step_problems, {"b": "it launches on lines 1 and 2: a data point is one job step (a step script of its own for each program)"})
    self.assertTrue(s.script_problem.startswith("step b: it launches on lines 1 and 2"))
    s = self.load(HEAD + step("a", RUN + "echo done\n"))
    self.assertIsNone(s.script_problem)
    self.assertEqual(len(s.steps[0]["warnings"]), 1)

  def test_a_version_for_other_machines(self):
    toml = 'code = "demo"\ntargets = ["local%default", "local%other"]\n[axes]\nn = [1]\n' + step("a") + \
           '[[step.machines]]\nmachines = ["local%other"]\nscript = "{launcher} other {n}\\n"\ntasks = 4\n'
    s = self.load(toml)
    self.assertEqual(s.step_for("a", "local%other")["text"], "{launcher} other {n}\n")
    self.assertEqual(s.step_for("a", "local%other")["tasks"], "4")
    self.assertEqual(s.step_for("a", "local%default")["text"], RUN)
    self.bad(toml.replace('["local%other"]', '["elsewhere"]'), "elsewhere is not one of the study's machines")
    self.bad(toml + '[[step.machines]]\nmachines = ["local%other"]\nscript = "x"\n', "local%other in two of its [[step.machines]]")
    s = self.load(toml.replace("{launcher} other {n}", "{launcher} a; {launcher} b"))
    self.assertIn("step a: it launches more than once", s.script_problem)


class MachineTest(Loose):
  """[[machine]]: setup, sbatch options, longest job, tasks and profiler of some machines, instead of the study's."""
  TWO = 'code = "demo"\ntargets = ["local%default", "local%other"]\nsetup = "export A=1\\n"\nsbatch = ["--nodes={n}"]\njob_time = "1:00:00"\n' \
        'tasks = "{n}"\n[axes]\nn = [1]\n'

  def test_a_machines_own_settings(self):
    s = self.load(self.TWO + step() + '[[machine]]\nmachines = ["local%other"]\nsetup = "export B=2\\n"\nsbatch = ["--nodes=1"]\n'
                  'job_time = "0:30:00"\ncore_dumps = "all"\ntasks = 1\n')
    self.assertEqual(s.target_settings("local%default"), {"setup": "export A=1\n", "sbatch": ["--nodes={n}"], "job_time": "1:00:00", "core_dumps": "off",
                                                         "tasks": "{n}", "profile": None})
    self.assertEqual(s.target_settings("local%other"), {"setup": "export B=2\n", "sbatch": ["--nodes=1"], "job_time": "0:30:00", "core_dumps": "all",
                                                       "tasks": "1", "profile": None})
    s = self.load(self.TWO + step() + '[[machine]]\nmachines = ["local"]\nsbatch = []\n')  # (a machine: each of its environments)
    self.assertEqual(s.target_settings("local%other")["sbatch"], [])
    self.assertEqual(s.target_settings("local%other")["setup"], "export A=1\n")
    s = self.load(self.TWO.replace("tasks =", 'core_dumps = "all"\ntasks =') + step() + '[[machine]]\nmachines = ["local%other"]\ncore_dumps = "off"\n')
    self.assertEqual([s.target_settings(t)["core_dumps"] for t in ("local%default", "local%other")], ["all", "off"])

  def test_what_is_wrong_with_one(self):
    m = '[[machine]]\nmachines = ["local%other"]\n'
    self.bad(self.TWO + step() + m + 'color = 1\n', "[[machine]]: unknown color")
    self.bad(self.TWO + step() + '[[machine]]\nmachines = ["far"]\n', "far is not one of the study's machines")
    self.bad(self.TWO + step() + m + m, "local%other in two [[machine]] tables")
    self.bad(self.TWO + step() + m + 'sbatch = ["--time=5"]\n', "sbatch: --time is shipyard's")
    self.bad(self.TWO + step() + m + 'setup = "{launcher} x"\n', "setup launches nothing")
    self.bad(self.TWO + step() + m + 'core_dumps = "some"\n', "core_dumps = \"off\"")
    self.bad('core_dumps = true\n' + self.TWO + step(), "core_dumps = \"off\" (no core dumps, the default) or \"all\"")

  def test_profilers_of_the_study_and_of_some_machines(self):
    prof = '[profile]\ntool = "nsys"\n'
    s = self.load(self.TWO + step("a", "{launcher} {profile} {prefix}/bin/demo\n") + step("b") + prof)
    self.assertEqual(s.steps[1]["warnings"], ["it has no {profile}: its data points are not profiled"])
    self.assertEqual(s.steps[0]["warnings"], [])
    self.bad(self.TWO + step() + prof, "a profiler is chosen, but no step script has {profile}")
    s = self.load(self.TWO + step("a", "{launcher} {profile} x\n") + '[[machine]]\nmachines = ["local%other"]\n[machine.profile]\ntool = "ncu"\n')
    self.assertIsNone(s.target_settings("local%default")["profile"])
    self.assertEqual(s.target_settings("local%other")["profile"]["tool"], "ncu")
    self.bad(self.TWO + step() + '[[machine]]\nmachines = ["local%other"]\n[machine.profile]\ntool = "magic"\n', "[[machine]] of local%other: profile: tool =")


if __name__ == "__main__":
  unittest.main()


class StepScopeTest(Loose):
  """Outputs of a step ([[step.output]]), values taken, derived columns and input files of a step (step = …)."""

  def test_a_steps_output_is_copied_back_of_its_data_points_only(self):
    s = self.load(HEAD + '[[output]]\nname = "all"\npath = "out.txt"\n' + step("a") +
                  '[[step.output]]\nname = "alog"\npath = "a.log"\n' + step("b") + '[[step.output]]\nname = "blog"\npath = "b.log"\nwhen = "n > 1"\n')
    self.assertEqual([(o["name"], o.get("step")) for o in s.outputs], [("all", None), ("alog", "a"), ("blog", "b")])
    self.assertNotIn("all", s.whens)
    self.assertEqual((s.whens["alog"].test({"step": "a", "n": 1}), s.whens["alog"].test({"step": "b", "n": 1})), (True, False))
    self.assertEqual([s.whens["blog"].test({"step": "b", "n": n}) for n in (1, 2)], [False, True])
    self.assertFalse(s.whens["blog"].test({"step": "a", "n": 2}))
    self.bad(HEAD + step("a") + '[[step.output]]\nname = "x"\npath = "a.log"\n' + step("b") + '[[step.output]]\nname = "x"\npath = "b.log"\n',
             "output file 'x': the name twice")
    self.assertEqual([o["name"] for o in self.load(HEAD + step("a")).outputs], [])

  def test_values_taken_and_derived_columns_of_a_step(self):
    toml = HEAD + step("a") + step("b") + textwrap.dedent('''\
      [[extract]]
      name = "t"
      file = "a.log"
      regex = "t=([0-9.]+)"
      step = "a"
      [[extract]]
      name = "t"
      file = "b.log"
      regex = "time ([0-9.]+)"
      step = "b"
      [[derive]]
      name = "rate"
      expr = "1 / t"
      step = "a"
      ''')
    s = self.load(toml)
    self.assertEqual([e.get("step") for e in s.extract], ["a", "b"])
    self.assertEqual(s.derive_cols[0]["step"], "a")
    self.bad(toml.replace('step = "b"', 'step = "a"'), "t: a column twice (value taken of every code (step a), value taken of every code (step a))")
    self.bad(toml.replace('step = "b"', ''), "t: a column twice")
    self.bad(toml.replace('step = "b"', 'step = "c"'), "t: step = 'c' is not a step script of the study (a, b)")

  def test_a_value_taken_reads_only_its_steps_data_points(self):
    s = self.load(HEAD + step("a") + step("b") + '[[extract]]\nname = "t"\nfile = "a.log"\nregex = "t=([0-9]+)"\nstep = "a"\n'
                  '[[derive]]\nname = "u"\nexpr = "t * 2"\nstep = "a"\n')
    from shipyard.studies.exprs import derive_values
    from shipyard.studies.extract import extract_metrics
    d = self.sb.tmp / "loose" / f"r{next(self.count)}"
    d.mkdir(parents=True)
    (d / "a.log").write_text("t=7\n")
    self.assertEqual(extract_metrics(s, d, {"step": "a", "n": 1})[0], {"t": 7})
    self.assertEqual(extract_metrics(s, d, {"step": "b", "n": 1}), ({}, []))
    self.assertEqual(derive_values(s.derive_cols, {"step": "a", "t": 7})[0], {"u": 14})
    self.assertEqual(derive_values(s.derive_cols, {"step": "b"}), ({}, []))

  def test_a_step_of_a_study_of_runs_or_of_another_code(self):
    d = self.sb.tmp / "loose" / f"r{next(self.count)}"
    d.mkdir(parents=True)
    (d / "job.sh").write_text("{env}\n" + RUN)
    (d / "study.toml").write_text(HEAD.replace("[axes]", 'script = "job.sh"\n[axes]') + '[[extract]]\nname = "t"\nregex = "x"\nstep = "a"\n')
    with self.assertRaisesRegex(ValueError, "only a study of data points has them"):
      Study(d / "study.toml", self.cfg)
    two = 'code = ["demo", "mini"]\ntargets = ["local%default"]\n[axes]\nn = [1]\n' + step("own", code="mini")
    self.bad(two + '[[extract]]\nname = "t"\nregex = "x"\nstep = "own"\ncode = "demo"\n', "t: step own is mini's, not demo's")

  def test_step_in_a_condition_and_a_never_run_rule(self):
    s = self.load(HEAD + step("a") + step("b") + '[[output]]\nname = "o"\npath = "o.txt"\nwhen = "step == b"\n'
                  '[[never]]\nwhen = "step == a and n > 1"\nwhy = "too big"\n')
    self.assertEqual([s.whens["o"].test({"step": x, "n": 1}) for x in ("a", "b")], [False, True])
    caught = [p["slug"] for p in s.points()[0] if s.never_why("local%default", p["values"])]
    self.assertEqual(caught, ["step=a_n=2"])

  def test_a_step_only_where_its_condition_holds(self):
    h = HEAD.replace("n = [1, 2]", "n = [1, 2, 4, 8]\nm = [3, 6]")
    s = self.load(h + step("a", when="n % 4 == 0") + step("b"))
    pts, problems = s.points()
    self.assertEqual(problems, [])
    self.assertEqual([p["slug"] for p in pts if p["values"]["step"] == "a"], ["step=a_n=4_m=3", "step=a_n=4_m=6", "step=a_n=8_m=3", "step=a_n=8_m=6"])
    self.assertEqual(sum(p["values"]["step"] == "b" for p in pts), 8)
    self.assertEqual(s.steps[0]["when"], "n % 4 == 0")
    self.assertEqual([p["slug"] for p in self.load(h + step("a", when="n * m > 20 and m != 3")).points()[0]], ["step=a_n=4_m=6", "step=a_n=8_m=6"])
    two = 'code = ["demo", "mini"]\ntargets = ["local%default"]\n[axes]\nn = [1, 2]\n' + step("a", when="code == mini or n == 2")
    self.assertEqual([p["slug"] for p in self.load(two).points()[0]], ["code=demo_step=a_n=2", "code=mini_step=a_n=1", "code=mini_step=a_n=2"])
    held = self.load(h + step("a", when="8 / (n - 1) > 1"))  # (not worked out there: the point stays, with why)
    pts, problems = held.points()
    self.assertEqual([p["slug"] for p in pts if p["problem"]], ["step=a_n=1_m=3", "step=a_n=1_m=6"])
    self.assertIn("divi", problems[0])
    self.bad(h + step("a", when="k > 1"), "step a: when = 'k > 1': k: no name")
    self.bad(h + step("a", when="nodes > 1"), "step a: when = 'nodes > 1': nodes: not a value of a data point")
    self.bad(h + step("a", when="n >"), "step a: when = 'n >'")
    self.bad(h + step("a") + "when = 3\n", "step a: when = the condition of its data points' values")

  def test_an_input_file_of_a_step(self):
    s = self.load(HEAD + step("a") + step("b") + '[[files]]\nname = "in.txt"\nsource = "in.txt"\nstep = "a"\n'
                  '[[files]]\nname = "in.txt"\nsource = "in_b.txt"\nstep = "b"\n', {"in.txt": "x", "in_b.txt": "y"})
    self.assertEqual([f.get("step") for f in s.files], ["a", "b"])
    self.bad(HEAD + step("a") + '[[files]]\nname = "in.txt"\nsource = "in.txt"\nstep = "z"\n', "file in.txt: step = 'z' is not a step script")
