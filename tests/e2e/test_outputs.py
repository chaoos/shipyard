"""Output files written elsewhere ($SCRATCH/…), from the page to the results: copied into the run's directory when its job
script ends (a failed one's too; several points in a run: each into its own), copied back, their values taken; one
added after the runs does not outdate them. The page: the Output tab (what it matches), the line below the job script
and in the preview, the warning of runs that write the same file, Post-process."""

import csv
import io
import unittest

from tests.e2e.base import PageTest, expect
from tests.e2e.test_submission_states import TARGET, Runs

JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
{env}
SCR="SCRATCH"
trap 'rm -f "$SCR"/tmp_{n}' EXIT
{launcher} {prefix}/bin/demo --n {n} > "$SCR/res_{n}.log"
cp "$SCR/res_{n}.log" "$SCR/tmp_{n}"
[ {n} != 2 ] || exit 3
"""
ONE = """\
#!/bin/bash
#SBATCH --nodes=1
{env}
SCR="SCRATCH"
# shipyard: for n
{launcher} {prefix}/bin/demo --n {n} > "$SCR/one_{n}.log"
# shipyard: end
"""


def toml(name, out, more=""):
  return (f'name = "{name}"\ncode = "demo"\ntargets = ["{TARGET}"]\nscript = "job.sh"\n{more}\n[axes]\nn = [1, 2]\n'
          f'[[output]]\nname = "res"\npath = "{out}"\n[[extract]]\nname = "time"\nfile = "res"\nregex = "time: ([0-9.]+)"\n')


class OutputsElsewhereTest(PageTest, Runs):
  @classmethod
  def prepare(cls, sb):
    (sb.tmp / "scratch").mkdir()
    for name, out, job, more in (("oe", "$SCR/res_{n}.log", JOB, ""), ("one", "$SCR/one_{n}.log", ONE, 'one_run = ["n"]')):
      sb.add_study(name, toml(name, out, more), job.replace("SCRATCH", str(sb.tmp / "scratch")))

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.build_demo()
      for name in ("oe", "one"):
        cls.sb.post(f"/api/study/{name}/submit", {"mode": "fill", "on": [TARGET]})
      for name, slug in (("oe", "n=1"), ("oe", "n=2"), ("one", None)):
        cls.sb.wait_for(lambda name=name, slug=slug: all(
          r["run"] and r["run"]["state"] in ("completed", "failed") and not r["run"]["copying"]
          for r in cls.sb.get(f"/api/study/{name}")["runs"] if slug is None or r["slug"] == slug and r["run"]), 120, msg=f"{name}: ended")
    except BaseException:
      cls.tearDownClass()
      raise

  def results(self, name):
    return list(csv.DictReader(io.StringIO((self.sb.studies / name / "results" / "results.csv").read_text())))

  def test_copied_and_read(self):
    runs = {r["slug"]: r["run"] for r in self.plan("oe")["runs"] if r["run"]}
    self.assertEqual({k: (r["state"], r["metrics"].get("time")) for k, r in runs.items()}, {"n=1": ("completed", 0.5), "n=2": ("failed", 1.0)})
    local = self.sb.studies / "oe" / "runs" / "local@default" / "n=1" / str(runs["n=1"]["id"])
    self.assertEqual((local / "res_1.log").read_text(), "demo n=1\ntime: 0.500\n")
    self.assertEqual((local / "stderr").read_text(), "")
    self.assertEqual([r["time"] for r in self.results("oe")], ["0.5", "1.0"])
    self.assertFalse((self.sb.tmp / "scratch" / "tmp_1").exists())  # (the script's own trap ran)

  def test_each_point_of_a_run_its_own(self):
    self.assertEqual([(r["n"], r["time"]) for r in self.results("one")], [("1", "0.5"), ("2", "1.0")])
    local = self.sb.studies / "one" / "runs" / "local@default"
    self.assertEqual(sorted(f.relative_to(local).as_posix().split("/", 2)[2] for f in local.rglob("one_*")), ["n=1/one_1.log", "n=2/one_2.log"])

  def test_one_added_after_the_runs(self):
    f = self.sb.studies / "oe" / "study.toml"
    was = f.read_text()
    self.addCleanup(f.write_text, was)
    f.write_text(was + '[[output]]\npath = "$SCR/tmp_{n}"\n')
    self.assertEqual([r["run"]["outdated"] for r in self.plan("oe")["runs"] if r["run"]], [[], []])

  def test_the_page(self):
    pg = self.open("#/runs/oe/settings/outputs")
    row = pg.locator('[data-srow="outputs"]')
    expect(row.locator(".omatch")).to_contain_text("res_")
    row.locator('[data-r="path"]').fill("$SCR/other.log")
    expect(row.locator(".omatch")).to_contain_text("matches no file copied back (copied into the run's directory when its job script ends")
    pg.locator('.stabs [data-sftab="script"]').click()
    note = pg.locator("#sf-outcopies")
    expect(note).to_contain_text("when it ends, $SCR/other.log is copied into the run's directory")
    expect(pg.locator("#sf-profwarn")).to_contain_text("output file $SCR/other.log: 2 runs on")
    pg.locator('.stabs [data-sftab="preview"]').click()
    expect(pg.locator(".jobscript")).to_contain_text("shipyard copies $SCR/other.log into its directory")
    pg.locator('.stabs [data-sftab="script"]').click()
    note.locator("a").click()
    row.locator('[data-r="path"]').fill("out/other.log")
    expect(note).to_have_text("")
    row.locator('[data-r="path"]').fill("$SCR/res_{n}.log")

  def test_a_problem_named_by_its_path_leads_to_it(self):  # (the output has a name of its own)
    pg = self.open("#/runs/oe/settings/outputs")
    pg.locator('[data-srow="outputs"] [data-r="path"]').fill("$SCR/a_{n}.log")
    pg.keyboard.press("Tab")
    pg.locator('[data-sadd="outputs"]').click()
    pg.locator('[data-srow="outputs"]').nth(1).locator('[data-r="path"]').fill("/x/a_{n}.log")
    pg.locator('.stabs [data-sftab="summary"]').click()
    pg.locator("#sf-summary a.errgo", has_text="$SCR/a_{n}.log").first.click()
    path = pg.locator('[data-srow="outputs"] [data-r="path"]').first
    expect(path).to_be_focused()
    expect(path).to_have_value("$SCR/a_{n}.log")
    pg.errors = [e for e in pg.errors if "400 (Bad Request)" not in str(e)]  # (the form refused: asked for)

  def test_post_process(self):
    pg = self.open("#/runs/oe/process")
    file = pg.locator('#pp-editor [data-r="file"]')
    expect(file).to_have_value("res")
    pg.locator("#pp-file").select_option("res")  # (the run's copy)
    expect(pg.locator("#pp-text")).to_contain_text("demo n=1")


if __name__ == "__main__":
  unittest.main()
