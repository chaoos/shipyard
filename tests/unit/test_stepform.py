"""The form of a study of data points (studies/stepform.py, runs/ptpreview.py; docs/plan/40-data-points.md §5 Settings):
its step scripts (name, time, code, script or file, tasks, outputs, versions for other machines), setup, job_time, sbatch
options and [[machine]] to the form and back the same; what the form gets wrong at its field; Preview of an attempt (its
step.sh, the job it would be in) and the form's check, as Save would write it."""

import tempfile
import tomllib
import unittest
from pathlib import Path

from shipyard.common import FieldError
from shipyard.studies import study_from_form, study_to_form, study_toml
from shipyard.studies.stepform import steps_form
from tests.unit.test_collect_submit import CollectCase

TOML = '''\
name = "1"
code = ["kronos", "quda"]
targets = ["daint%gpu", "qbig18%gpu"]
repeats = 3
warmup = 1
tasks = "{P}"
setup = """
export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat
"""
job_time = "04:00:00"
sbatch = ["--nodes={nodes}", "--partition=normal"]
keep = ["stdout", "stderr", "wd"]

[axes]
P = [1, 2]

[[step]]
name = "WilsonDirac"
time = "00:10:00"
code = "kronos"
script = """
shipyard_capture -f WilsonDirac.log -t -- {launcher} {build}/bin/wd --p {P}
"""

[[step.output]]
name = "wd"
path = "WilsonDirac.log"

[[step.output]]
name = "csv"
path = "out/*.csv"
when = "P > 1"

[[step.machines]]
machines = ["qbig18%gpu"]
script = """
{launcher} {build}/bin/wd2 --p {P}
"""
tasks = 4

[[step]]
name = "invert"
time = "00:20:00"
when = "P > 1"
file = "steps/invert.sh"

[[machine]]
machines = ["qbig18"]
setup = """
export HSA_XNACK=1
"""
sbatch = ["--partition=gpu"]
tasks = "prod(grid)"

[machine.profile]
tool = "rocprofv3"

[[files]]
name = "in.txt"
source = "files/in.txt"
step = "invert"
'''


class StepFormTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.tmp = tempfile.TemporaryDirectory()
    cls.d = Path(cls.tmp.name)
    (cls.d / "steps").mkdir()
    (cls.d / "files").mkdir()
    (cls.d / "study.toml").write_text(TOML)
    (cls.d / "steps/invert.sh").write_text("{launcher} {build}/bin/inv\n")
    (cls.d / "files/in.txt").write_text("hi\n")
    cls.data = tomllib.loads(TOML)

  @classmethod
  def tearDownClass(cls):
    cls.tmp.cleanup()

  def form(self):
    return study_to_form(self.data, self.d)

  def test_to_the_form_and_back_the_same(self):
    f = self.form()
    self.assertTrue(f["points"])
    self.assertEqual([s["name"] for s in f["steps"]], ["WilsonDirac", "invert"])
    wd, inv = f["steps"]
    self.assertEqual((wd["code"], wd["time"], [o["name"] for o in wd["outputs"]], [o["keep"] for o in wd["outputs"]]),
                     ("kronos", "00:10:00", ["wd", "csv"], [True, False]))
    self.assertEqual(wd["machines"], [{"machines": ["qbig18%gpu"], "file": "", "script": "{launcher} {build}/bin/wd2 --p {P}\n", "tasks": "4"}])
    self.assertEqual((inv["file"], inv["script"]), ("steps/invert.sh", "{launcher} {build}/bin/inv\n"))
    self.assertEqual((wd["when"], inv["when"]), ("", "P > 1"))
    self.assertEqual((f["sbatch"], f["job_time"]), ("--nodes={nodes}\n--partition=normal", "04:00:00"))
    self.assertEqual(f["machine_rows"][0]["sbatch"], "--partition=gpu")
    self.assertEqual(f["files"][0]["step"], "invert")
    again, files = study_from_form(f, self.data)
    self.assertEqual(again, self.data)
    self.assertEqual(files, {"steps/invert.sh": "{launcher} {build}/bin/inv\n", "files/in.txt": "hi\n"})  # (no job script)
    self.assertEqual(tomllib.loads(study_toml(again)), self.data)

  def test_what_the_form_changes(self):
    f = self.form()
    f["steps"][1]["script"] = "{launcher} {build}/bin/inv --fast"
    f["steps"][0]["outputs"][1]["keep"] = True
    f["steps"].append({"name": "new", "time": "5", "script": "{launcher} x", "outputs": [], "machines": []})
    f["sbatch"] = "#SBATCH --nodes={nodes}\n\n--gpus-per-node=4"
    f["machine_rows"][0]["job_time"] = "01:00:00"
    self.assertEqual((f["core_dumps"], f["machine_rows"][0]["core_dumps"]), ("off", ""))
    f["machine_rows"][0]["core_dumps"] = "all"
    data, files = study_from_form(f, self.data)
    self.assertNotIn("core_dumps", data, "off: the default, not written")
    self.assertEqual(data["machine"][0]["core_dumps"], "all")
    self.assertEqual(study_from_form({**f, "core_dumps": "all"}, self.data)[0]["core_dumps"], "all")
    self.assertEqual(files["steps/invert.sh"], "{launcher} {build}/bin/inv --fast\n")
    self.assertEqual(data["step"][2], {"name": "new", "time": "5", "script": "{launcher} x"})  # (as typed)
    self.assertNotIn("keep", data)  # (every file in results/ now: the default)
    self.assertEqual(data["sbatch"], ["--nodes={nodes}", "--gpus-per-node=4"])
    self.assertEqual((data["machine"][0]["job_time"], data["machine"][0]["profile"]), ("01:00:00", {"tool": "rocprofv3"}))

  def test_a_step_of_no_limit_of_its_own(self):
    f = self.form()
    f["steps"][0]["time"] = "00:00:00"
    self.assertEqual(study_from_form(f, self.data)[0]["step"][0]["time"], "00:00:00")

  def test_warm_ups_of_a_limit_of_their_own(self):
    f = self.form()
    self.assertNotIn("warm_time", study_from_form(f, self.data)[0]["step"][0])  # (none: as its repeats)
    for t in ("01:00:00", "00:00:00"):
      f["steps"][0]["warm_time"] = t
      data = study_from_form(f, self.data)[0]
      self.assertEqual(data["step"][0]["warm_time"], t)
      self.assertEqual(steps_form(data, lambda _: "")["steps"][0]["warm_time"], t)

  def test_what_is_wrong_at_its_field(self):
    cases = [(lambda f: f.update(steps=[]), ["steps"], "steps", "one at least"),
             (lambda f: f["steps"][0].update(time=""), ["steps", 0, "time"], "steps", "its time"),
             (lambda f: f["steps"][0].update(time="ten"), ["steps", 0, "time"], "steps", "HH:MM:SS"),
             (lambda f: f["steps"][0].update(warm_time="ten"), ["steps", 0, "warm_time"], "steps", "time of its warm-ups"),
             (lambda f: f["steps"][1].update(name="WilsonDirac"), ["steps", 1, "name"], "steps", "step WilsonDirac twice"),
             (lambda f: f["steps"][0].update(name="a b"), ["steps", 0, "name"], "steps", "a name"),
             (lambda f: f["steps"][0].update(code="nope"), ["steps", 0, "code"], "steps", "not one of the study's"),
             (lambda f: f["steps"][0].update(script=" "), ["steps", 0, "script"], "steps", "its script"),
             (lambda f: f["steps"][0]["machines"][0].update(script=""), ["steps", 0, "machines", 0, "script"], "steps", "its script"),
             (lambda f: f["steps"][0]["machines"].append({"machines": ["qbig18%gpu"], "script": "x"}), ["steps", 0, "machines", 1, "machines"], "steps", "in two"),
             (lambda f: f["steps"][0]["outputs"].append({"name": "x", "path": ""}), ["steps", 0, "outputs", 2, "path"], "steps", "its path"),
             (lambda f: f["steps"][1].update(when="P > 1\nor P < 1"), ["steps", 1, "when"], "steps", "one line"),
             (lambda f: f.update(sbatch="--time=01:00:00"), ["sbatch"], "job", "--time is shipyard's"),
             (lambda f: f.update(sbatch="partition=gpu"), ["sbatch"], "job", "an option"),
             (lambda f: f.update(job_time="soon"), ["job_time"], "job", "longest job"),
             (lambda f: f.update(job_time="00:00:00"), ["job_time"], "job", "longest job"),  # (a step's: none of its own; a job's: no)
             (lambda f: f.update(core_dumps="some"), ["core_dumps"], "job", "core dumps: off or all"),
             (lambda f: f["machine_rows"][0].update(machines=[]), ["machine_rows", 0, "machines"], "job", "which machines"),
             (lambda f: f.update(tasks="{P} +"), ["tasks"], "job", "")]
    for change, path, tab, said in cases:
      with self.subTest(path=path, said=said):
        f = self.form()
        change(f)
        with self.assertRaises(FieldError) as e:
          study_from_form(f, self.data)
        self.assertEqual((e.exception.path, e.exception.step), (path, tab))
        self.assertIn(said, str(e.exception))

  def test_no_values_in_one_run(self):
    f = self.form()
    f["axes"][0]["one_run"] = True  # (a page of before's: no such thing in a study of data points)
    self.assertNotIn("one_run", study_from_form(f, self.data)[0])


class PointsPreviewTest(CollectCase):
  def form(self):
    f = self.y.study(self.name).path
    return {**study_to_form(tomllib.loads(f.read_text()), f.parent), "name": self.name}

  def test_an_attempt_its_step_script_and_its_job(self):
    self.dp()
    out = self.y.study_preview(self.name, self.form())
    self.assertNotIn("error", out)
    self.assertTrue(out["points"])
    self.assertEqual([(r["slug"], r["step"]) for r in out["runs"]], [("step=a_n=1", "a"), ("step=a_n=2", "a")])
    self.assertEqual((out["pick"]["slug"], out["pick"]["step"]), ("step=a_n=1", "a"))
    self.assertIn("echo run 1", out["script"])
    self.assertIn("--job-name=syN", out["script"])  # (its job step: sy<ID>, its limit)
    self.assertIn("#SBATCH --nodes=1", out["job_script"])
    self.assertIn("sy_step N", out["job_script"])
    self.assertIn("warm-up", out["job_script"])
    self.assertIn("shipyard.env.sh", out["files"])
    self.assertEqual(out["res"]["time"], "00:05:00")
    self.assertIn("n", [p["name"] for p in out["placeholders"]])
    other = self.y.study_preview(self.name, self.form(), pick={"target": "local%default", "slug": "step=a_n=2", "rep": 1})
    self.assertIn("echo run 2", other["script"])

  def test_the_check_as_save_writes_it(self):
    self.dp()
    out = self.y.study_check(self.name, self.form())
    self.assertEqual((out["errors"], out["changed"]), ([], False))
    f = self.form()
    f["steps"][0]["time"] = "00:07:00"
    out = self.y.study_check(self.name, f)
    self.assertTrue(out["changed"])
    self.assertIn('time = "00:07:00"', out["toml"])

  def test_a_wrong_condition_of_a_step_at_its_field(self):
    self.dp()
    f = self.form()
    f["steps"][0]["when"] = "n % 2 == 0"
    out = self.y.study_check(self.name, f)
    self.assertEqual(out["errors"], [])
    self.assertIn('when = "n % 2 == 0"', out["toml"])
    self.assertEqual([r["slug"] for r in self.y.study_preview(self.name, f)["runs"]], ["step=a_n=2"])
    f["steps"][0]["when"] = "k == 1"
    err = self.y.study_check(self.name, f)["errors"]
    self.assertEqual([(e["path"], e["tab"]) for e in err], [(["steps", 0, "when"], "steps")])
    self.assertIn("step a: when = 'k == 1': k: no name", err[0]["msg"])


if __name__ == "__main__":
  unittest.main()
