"""A study of runs converted to step scripts (studies/tosteps.py, docs/plan/40-data-points.md §7): the job script's setup,
sbatch options and longest job; a step script per launch, named after its program, of its code block's code; a tuning
launch a warm-up; [[job]] a [[machine]] and [[step.machines]]; outputs, extracts and plots of one step; study.toml written
(nothing of before lost) and read as a study of data points. Job scripts shaped as the user's studies (1, 2, 3, test)."""

import tomllib
import unittest

from tests.unit.test_step_scripts import Loose
from shipyard.studies.tosteps import convert_study, parse_script, program_of, written_by, toml_diff
from shipyard.studies.form import study_toml

LAUNCH = ("shipyard_capture -f {p}.{{kind}}.log -t -- {{launcher}} {{one_gpu}} {{build}}/benchmarks/{p} {m}\\\n"
          "  --nx {{n}} --rx {{n}}\n")
KINDS = f"""\
#!/bin/bash
#SBATCH --nodes={{nodes}}
#SBATCH --time=04:00:00

# commented = tuning enabled
#export KTUNE_DISABLE_TUNING=1
export KTUNE_CACHE_FILE={{shared_dir}}/ktune_cache.dat

{{env}}

# shipyard: for kind
cd {{point_dir}}

{LAUNCH.format(p="WilsonDirac", m="")}
{LAUNCH.format(p="WilsonDiracSchur", m="")}
{LAUNCH.format(p="WilsonDiracDynamicMultiFlavour", m="-m ")}
# shipyard: end
"""
CODES = """\
#!/bin/bash
#SBATCH --time=02:00:00
#SBATCH --ntasks-per-node={min(ntasks,sbatch:ntasks_per_node)}
EXTRA
export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat

# each build: its environment in a subshell of its own, then its program

# shipyard: for demo
(
  {demo.env}
  # shipyard: for n
  cd {point_dir}
  shipyard_capture -f out.txt -t -- {launcher} GPU{demo.build}/bin/demo \\
    --n {n}
  # shipyard: end
)
# shipyard: end

export MINI_PATH={shared_dir}/

set +e

# shipyard: for mini
(
  {mini.env}
  cd {point_dir}
  shipyard_capture -f out.txt -t -- {launcher} GPU{mini.prefix}/bin/mini --n {n}
)
# shipyard: end
"""
TUNE = """\
#!/bin/bash
#SBATCH --time=00:30:00

# the environment: the build's env.sh and the run settings
{env}

export TOOLS={tools}

# tuning run
{launcher} {one_gpu} {build}/bin/demo -m \\
  --n {n}

# measurement run
{launcher} {one_gpu} \\
  {profile} \\
    {build}/bin/demo -m \\
      --n {n}
"""
KIND_STUDY = '''\
code = "demo"
targets = ["local%default"]
repeats = 5
warmup = 1
script = "job.sbatch"
one_run = ["kind"]
build_target = ["demo"]
[axes]
n = [1, 2]
kind = ["strong", "weak"]
nodes = [1]
[[output]]
name = "wd"
path = "{point_dir}/WilsonDirac.{kind}.log"
[[output]]
name = "csv"
path = "{point_dir}/bench_out/*.csv"
[[extract]]
name = "time_M"
file = "{point_dir}/bench_out/WilsonDirac_*.csv"
how = "csv"
column = "t"
[[extract]]
name = "time_S"
file = "{point_dir}/bench_out/WilsonDiracSchur_*.csv"
how = "csv"
column = "t"
[[extract]]
name = "time_DMF"
file = "{point_dir}/bench_out/WilsonDiracDynamic*.csv"
how = "csv"
column = "t"
[[extract]]
name = "any"
file = "{point_dir}/bench_out/*.csv"
how = "csv"
column = "t"
[[derive]]
name = "speed"
expr = "1 / time_M"
[[derive]]
name = "volume"
expr = "n**4"
[[plot]]
name = "strong"
x = "n"
y = ["speed"]
fixed = { kind = "strong" }
[[plot]]
name = "both"
x = "n"
y = ["time_M", "time_S"]
[[plot]]
name = "sizes"
x = "n"
y = ["volume"]
'''
CODE_STUDY = '''\
code = ["demo", "mini"]
targets = ["local%default", "local%other"]
repeats = 3
warmup = 1
tasks = "{n}"
script = "job.sbatch"
run_groups = [["demo", "mini"]]
one_run = ["n"]
[axes]
n = [1, 2]
[[job]]
machines = ["local%other"]
script = "job.other.sh"
[[output]]
name = "out"
path = "{point_dir}/out.txt"
[[extract]]
name = "t"
file = "{point_dir}/out.txt"
regex = "t ([0-9.]+)"
code = "demo"
[[extract]]
name = "t"
file = "{point_dir}/out.txt"
regex = "time ([0-9.]+)"
code = "mini"
[[extract]]
name = "size"
file = "code=demo_n={n}/out.txt"
regex = "size ([0-9]+)"
[[plot]]
name = "t"
x = "n"
y = ["t"]
'''
TUNE_STUDY = '''\
code = "demo"
targets = ["local%default", "local%other"]
tasks = "{n}"
script = "job.sbatch"
[axes]
n = [1, 2]
[profile]
tool = "nsys"
[[job]]
machines = ["local%other"]
script = "job.other.sh"
tasks = "{n}"
[job.profile]
tool = "ncu"
'''


def codes(extra="", gpu=""):
  return CODES.replace("EXTRA", extra).replace("GPU", gpu)


HEAD_SBATCH = 'code = "demo"\ntargets = ["local%default"]\nsbatch = ["-o x"]\n[axes]\nn = [1]\n[[step]]\nname = "a"\ntime = "00:05:00"\nscript = "{launcher} x\\n"\n'


class ScriptTest(unittest.TestCase):
  """A job script taken apart."""

  def test_setup_options_time_and_a_step_per_launch(self):
    p = parse_script(KINDS, ["demo"])
    self.assertEqual(p["time"], "04:00:00")
    self.assertEqual(p["sbatch"], ["--nodes={nodes}"])
    self.assertEqual(p["setup"], "# commented = tuning enabled\n#export KTUNE_DISABLE_TUNING=1\nexport KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat\n")
    self.assertEqual([x["program"] for x in p["launches"]], ["WilsonDirac", "WilsonDiracSchur", "WilsonDiracDynamicMultiFlavour"])
    self.assertEqual(p["launches"][0]["text"], LAUNCH.format(p="WilsonDirac", m="").replace("{{", "{").replace("}}", "}"))
    self.assertEqual(p["launches"][0]["writes"], ["WilsonDirac.{kind}.log"])
    self.assertEqual({x["code"] for x in p["launches"]}, {None})

  def test_a_launch_in_a_comment_is_none(self):
    """An example launch in a comment (# e.g. {launcher} …/PROGRAM): no step of its own, the comment kept in the setup."""
    p = parse_script("#!/bin/bash\n#SBATCH --nodes=1\n{env}\n# e.g. {launcher} {prefix}/bin/PROGRAM\n{launcher} {prefix}/bin/demo --n {n}\n", ["demo"])
    self.assertEqual([x["program"] for x in p["launches"]], ["demo"])
    self.assertEqual(p["launches"][0]["text"], "# e.g. {launcher} {prefix}/bin/PROGRAM\n{launcher} {prefix}/bin/demo --n {n}\n")

  def test_code_blocks_subshells_and_what_goes(self):
    p = parse_script(codes("", ""), ["demo", "mini"])
    self.assertEqual([(x["program"], x["code"]) for x in p["launches"]], [("demo", "demo"), ("mini", "mini")])
    self.assertEqual(p["launches"][0]["text"], "shipyard_capture -f out.txt -t -- {launcher} {build}/bin/demo \\\n  --n {n}\n")  # (dedented)
    self.assertEqual(p["launches"][1]["text"], "shipyard_capture -f out.txt -t -- {launcher} {prefix}/bin/mini --n {n}\n")
    self.assertEqual(p["setup"], "export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat\n\nexport MINI_PATH={shared_dir}/\n")  # (the comment of a block: gone)
    self.assertEqual(len(p["notes"]), 2)
    self.assertIn("set +e dropped", p["notes"][0])
    self.assertIn("the comment of a line dropped", p["notes"][1])

  def test_lines_in_a_block_before_and_after_its_launch(self):
    text = "# shipyard: for demo\n(\n  {demo.env}\n  export A=1\n  # why\n  {launcher} {demo.build}/x\n  rm -f core\n)\n# shipyard: end\necho done\n"
    p = parse_script(text, ["demo"])
    self.assertEqual(p["launches"][0]["text"], "export A=1\n# why\n{launcher} {build}/x\nrm -f core\n")
    self.assertEqual(p["setup"], "echo done\n")
    self.assertTrue(any("after the last launch of demo" in x for x in p["notes"]))
    self.assertTrue(any("line 10: after the last launch: in the setup now" in x for x in p["notes"]))

  def test_a_comment_right_before_a_launch_is_its(self):
    p = parse_script("mkdir -p tunecache\n\n# runs in its own directory\n{launcher} {prefix}/bin/check2 -f -i D5d.in\n", ["demo"])
    self.assertEqual(p["setup"], "mkdir -p tunecache\n")
    self.assertEqual(p["launches"][0]["text"], "# runs in its own directory\n{launcher} {prefix}/bin/check2 -f -i D5d.in\n")

  def test_the_program_and_files_of_a_launch(self):
    for cmd, prog in [("{launcher} {one_gpu} {build}/benchmarks/WilsonDirac -m", "WilsonDirac"),
                      ("{launcher} -n4 OMP=1 ./a.out", "a.out"), ("{launcher} {profile} \\\n  {prefix}/bin/check2 -f", "check2"),
                      ("{launcher} {one_gpu}", "step")]:
      with self.subTest(cmd=cmd):
        self.assertEqual(program_of(cmd), prog)
    self.assertEqual(written_by("shipyard_capture -f {point_dir}/a.log -t -- {launcher} x > b.txt 2>/dev/null 2>&1"), ["a.log", "b.txt"])


class ConvertTest(Loose):
  def convert(self, toml, files, measured=None):
    d = self.sb.tmp / "loose" / f"c{next(self.count)}"
    d.mkdir(parents=True)
    for k, v in files.items():
      (d / k).write_text(v)
    (d / "study.toml").write_text(toml)
    return convert_study(d, tomllib.loads(toml), measured), d

  def written(self, r, files):
    text = study_toml(r["data"])
    self.assertEqual(tomllib.loads(text), r["data"])  # (nothing lost in writing)
    return self.load(text, files), text

  def test_a_study_of_kinds(self):  # (as studies 1 and 4)
    r, _ = self.convert(KIND_STUDY, {"job.sbatch": KINDS}, measured={"WilsonDirac": 400})
    data = r["data"]
    for k in ("script", "one_run", "job", "run_groups"):
      self.assertNotIn(k, data)
    self.assertEqual((data["job_time"], data["sbatch"], data["build_target"]), ("04:00:00", ["--nodes={nodes}"], ["demo"]))
    self.assertEqual([(s["name"], s["time"]) for s in data["step"]],
                     [("WilsonDirac", "00:15:00"), ("WilsonDiracSchur", "01:20:00"), ("WilsonDiracDynamicMultiFlavour", "01:20:00")])  # (400 s × 2; else 4 h ÷ 3)
    self.assertEqual(data["step"][0]["output"], [{"name": "wd", "path": "WilsonDirac.{kind}.log"}])
    self.assertEqual([o["name"] for o in data["output"]], ["csv"])
    self.assertEqual({e["name"]: e.get("step") for e in data["extract"]},
                     {"time_M": "WilsonDirac", "time_S": "WilsonDiracSchur", "time_DMF": "WilsonDiracDynamicMultiFlavour", "any": None})
    self.assertEqual({p["name"]: p.get("fixed") for p in data["plot"]},
                     {"strong": {"kind": "strong", "step": "WilsonDirac"}, "both": None, "sizes": None})
    self.assertEqual([x["step"] for x in r["launches"][None]], ["WilsonDirac", "WilsonDiracSchur", "WilsonDiracDynamicMultiFlavour"])
    self.assertEqual(r["problems"], [])
    self.assertTrue(any("one_run dropped" in x for x in r["notes"]))
    s, text = self.written(r, {})
    self.assertTrue(s.data_points)
    self.assertEqual([x["name"] for x in s.steps], ["WilsonDirac", "WilsonDiracSchur", "WilsonDiracDynamicMultiFlavour"])
    self.assertEqual(s.step_problems, {})
    self.assertIn('-script = "job.sbatch"', toml_diff(KIND_STUDY, text))

  def test_a_study_of_codes_and_a_machine_of_its_own(self):  # (as study 2)
    r, _ = self.convert(CODE_STUDY, {"job.sbatch": codes("", "{one_gpu} "),
                                     "job.other.sh": codes("#SBATCH --nodes=1\nset -e\nexport CUDA_VISIBLE_DEVICES=7\n", "").replace("02:00:00", "00:30:00")})
    data = r["data"]
    self.assertEqual([(s["name"], s.get("code")) for s in data["step"]], [("demo", "demo"), ("mini", "mini")])
    self.assertEqual(data["step"][0]["machines"], [{"machines": ["local%other"], "script": "shipyard_capture -f out.txt -t -- {launcher} {build}/bin/demo \\\n  --n {n}\n"}])
    self.assertEqual(data["machine"], [{"machines": ["local%other"], "setup": "export CUDA_VISIBLE_DEVICES=7\n\nexport KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat\n\nexport MINI_PATH={shared_dir}/\n",
                                        "sbatch": ["--ntasks-per-node={min(ntasks,sbatch:ntasks_per_node)}", "--nodes=1"], "job_time": "00:30:00"}])
    self.assertEqual([o["name"] for o in data["output"]], ["out"])  # (both write out.txt: of every step)
    self.assertEqual([e.get("step") for e in data["extract"]], [None, None, None])  # (code = …: its one step)
    self.assertEqual(r["problems"], ["extract size: code=demo_n={n}/out.txt is of another point's directory: each data point has its own now; fix it after converting"])
    self.assertEqual(r["launches"], {u: [{"step": "demo", "code": "demo", "program": "demo", "tune": False},
                                         {"step": "mini", "code": "mini", "program": "mini", "tune": False}] for u in (None, 0)})
    s, _ = self.written(r, {})
    self.assertEqual(s.target_settings("local%other")["job_time"], "00:30:00")
    self.assertNotEqual(s.step_for("demo", "local%other")["text"], s.step_for("demo", "local%default")["text"])

  def test_a_tuning_launch_is_the_warm_up(self):  # (as study 3)
    r, _ = self.convert(TUNE_STUDY, {"job.sbatch": TUNE.replace("{tools}", "a.so"), "job.other.sh": TUNE.replace("{tools}", "b.so")})
    data = r["data"]
    self.assertEqual((data["warmup"], data["repeats"]), (1, 2))
    self.assertEqual(len(data["step"]), 1)
    self.assertEqual(data["step"][0]["script"], "# measurement run\n{launcher} {one_gpu} \\\n  {profile} \\\n    {build}/bin/demo -m \\\n      --n {n}\n")
    self.assertEqual(data["step"][0]["time"], "00:15:00")
    self.assertEqual(data["setup"], "export TOOLS=a.so\n")  # (the comment of {env}: gone)
    self.assertEqual(data["machine"], [{"machines": ["local%other"], "setup": "export TOOLS=b.so\n", "tasks": "{n}", "profile": {"tool": "ncu"}}])
    self.assertEqual({u: [(x["step"], x["tune"]) for x in ln] for u, ln in r["launches"].items()}, {None: [(None, True), ("demo", False)], 0: [(None, True), ("demo", False)]})
    s, _ = self.written(r, {})
    self.assertEqual(s.target_settings("local%other")["profile"]["tool"], "ncu")
    self.assertEqual(s.target_settings("local%default")["profile"]["tool"], "nsys")

  def test_what_is_shipyards_and_a_time_that_is_none(self):
    r, _ = self.convert(KIND_STUDY, {"job.sbatch": KINDS.replace("#SBATCH --time=04:00:00", "#SBATCH --time={t}\n#SBATCH --job-name=bench\n#SBATCH -o out.txt")})
    self.assertEqual(r["data"]["sbatch"], ["--nodes={nodes}"])
    self.assertNotIn("job_time", r["data"])
    self.assertEqual({s["time"] for s in r["data"]["step"]}, {"00:30:00"})
    self.assertTrue(any("--job-name=bench dropped: shipyard's" in x for x in r["notes"]))
    self.assertTrue(any("-o out.txt dropped" in x for x in r["notes"]))
    self.assertTrue(any("--time={t}: not a time" in x for x in r["notes"]))
    self.written(r, {})
    with self.assertRaises(ValueError) as e:
      self.load(HEAD_SBATCH)
    self.assertIn("-o is shipyard's", str(e.exception))

  def test_what_it_cannot_take(self):
    r, _ = self.convert(KIND_STUDY, {"job.sbatch": "#!/bin/bash\n{env}\necho nothing\n"})
    self.assertIn("the job script launches nothing ({launcher}): no step script", r["problems"])
    r, _ = self.convert(KIND_STUDY, {})
    self.assertIsNone(r["data"])
    self.assertIn("job.sbatch: No such file or directory", r["problems"])
    r, _ = self.convert(CODE_STUDY.replace('script = "job.sbatch"', 'script = { demo = "a.sh", mini = "b.sh" }'), {})
    self.assertEqual(r["data"], None)
    self.assertIn("a job script per code or run group", r["problems"][0])
    r, _ = self.convert(CODE_STUDY, {"job.sbatch": codes("", ""),
                                     "job.other.sh": "{launcher} {demo.build}/bin/other\n"})
    self.assertIn("[[job]] of local%other: line 1 launches other, which the study's job script does not: left out", r["problems"])
    self.assertIn("[[job]] of local%other: no launch of demo: its data points there run the study's step script", r["problems"])


if __name__ == "__main__":
  unittest.main()
