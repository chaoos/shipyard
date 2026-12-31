"""Collecting an attempt's files (runs/attcopy.py, docs/plan/40-data-points.md §3) with the fake Slurm: after its job ended,
failed ones too, its files and its step's outputs copied back, its values taken by the extracts of its step, why it failed;
results.csv a row per attempt that counts; files missing (an output not here) and Fetch."""

import csv
import io
import json
import shutil
from pathlib import Path

from tests.unit.test_collect_submit import STUDY
from tests.unit.test_collect_submit import CollectCase

OUT = STUDY.replace(
  """{{launcher}} bash -c 'echo run {{n}}; case {{n}} in 2) [ ! -e {{study_dir}}/bad ] || exit 3 ;; esac'""",
  """{{launcher}} bash -c 'echo "t={{n}}7"; echo data > out.txt; case {{n}} in 2) [ ! -e {{study_dir}}/bad ] || {{ echo boom >&2; exit 3; }} ;; esac'"""
) + '''[[step.output]]
name = "data"
path = "out.txt"
[[extract]]
name = "t"
regex = "t=([0-9]+)"
step = "a"
'''


class AttemptCase(CollectCase):
  """A study whose step writes out.txt and t=N7 (extracted): run to the end, followed, copied back."""

  def dp(self, extra=""):
    self.name = self.id().rpartition(".")[2]
    self.sb.add_study(self.name, OUT.format(name=self.name) + extra)
    return self.name

  def follow(self, timeout=30):
    def look():
      for t in self.y.poll_jobs(force_study=self.name):
        t.join(60)
      return all(j["state"] not in ("queued", "running", "waiting", "submitting") for j in self.jobs_())
    self.sb.wait_for(look, timeout, every=0.2)

  def copied(self, timeout=30):
    def look():
      self.y.copy_attempts_left(force_study=self.name)
      for t in list(self.y._apart.values()):
        t.join(30)
      return not self.y.q("SELECT 1 FROM attempts WHERE study=? AND copying IS NOT NULL", (self.name,))
    self.sb.wait_for(look, timeout, every=0.2)

  def run_all(self, bad=False):
    self.dp()
    if bad:
      d = self.sb.root / "studies" / self.name
      d.mkdir(parents=True, exist_ok=True)
      (d / "bad").touch()
    self.collect()
    self.go(2)
    self.follow()
    self.copied()
    return self.y.study(self.name)


class AttemptCopyTest(AttemptCase):
  def test_files_values_and_results_a_row_per_attempt(self):
    s = self.run_all()
    a = next(x for x in self.attempts() if x["slug"] == "step=a_n=2" and x["rep"] == 3)
    local = self.y.attempt_local(s, a)
    self.assertEqual(sorted(p.name for p in local.iterdir()), ["out.txt", "shipyard-run.txt", "shipyard.step", "stderr", "stdout", "step.sh"])
    self.assertEqual(json.loads(a["metrics"]), {"t": 27})
    rows = list(csv.DictReader(io.StringIO(s.results.read_text())))
    self.assertEqual(len(rows), 6)
    self.assertEqual(sorted((r["n"], r["repeat"], r["warmup"], float(r["t"])) for r in rows),
                     [("1", "1", "yes", 17), ("1", "2", "no", 17), ("1", "3", "no", 17), ("2", "1", "yes", 27), ("2", "2", "no", 27), ("2", "3", "no", 27)])
    self.assertEqual({r["step"] for r in rows}, {"a"})
    self.assertEqual({r["attempt"] for r in rows}, {str(x["id"]) for x in self.attempts()})
    self.assertEqual({r["collect"] for r in rows}, {str(self.jobs_()[0]["batch"])})
    self.assertEqual({r["current"] for r in rows}, {"yes"})

  def test_a_failed_attempt_copied_too_why_from_its_files(self):
    s = self.run_all(bad=True)
    a = next(x for x in self.attempts() if x["slug"] == "step=a_n=2" and x["rep"] == 1)
    self.assertEqual(a["state"], "failed")
    self.assertTrue((self.y.attempt_local(s, a) / "stderr").read_text().startswith("boom"))
    rows = list(csv.DictReader(io.StringIO(s.results.read_text())))
    self.assertEqual(sorted((r["n"], r["repeat"]) for r in rows), [("1", "1"), ("1", "2"), ("1", "3")])  # (those that count)

  def test_files_missing_then_fetched(self):
    s = self.run_all()
    a = next(x for x in self.attempts() if x["slug"] == "step=a_n=1" and x["rep"] == 2)
    (self.y.attempt_local(s, a) / "out.txt").unlink()
    st = self.y.repeat_states(s)
    self.assertEqual(st["counts"], {"collected": 5, "files missing": 1})
    self.assertEqual(self.y.fetch_runs(self.name, [a["id"]], wait=True)["runs"], [a["id"]])  # (Fetch: runs/fetch.py, as of runs)
    self.assertTrue((self.y.attempt_local(s, a) / "out.txt").exists())
    self.assertEqual(json.loads(self.y.one("SELECT fetched FROM attempts WHERE id=?", (a["id"],))["fetched"])["data"]["what"], "copied")
    self.assertEqual(self.y.repeat_states(s)["counts"], {"collected": 6})

  def test_an_attempt_copied_once_it_ended_its_job_still_running(self):
    self.name = self.id().rpartition(".")[2]
    gate = self.sb.root / "studies" / self.name / "go"
    self.sb.add_study(self.name, OUT.replace("case {{n}} in 2)", f"case {{{{n}}}} in 2) while [ ! -e {gate} ]; do sleep 0.1; done;", 1).format(name=self.name))
    self.collect()
    self.go(2)
    first = lambda: [x for x in self.attempts() if x["slug"] == "step=a_n=1" and x["job"] == self.jobs_()[0]["id"]]  # noqa: E731

    def look():  # (n=1's warm-up and r1 ended, the job on: n=2 waits)
      for t in self.y.poll_jobs(force_study=self.name):
        t.join(60)
      for t in list(self.y._apart.values()):
        t.join(30)
      return first() and all(x["copied_at"] for x in first())
    self.sb.wait_for(look, 30, every=0.2)
    self.assertEqual(self.jobs_()[0]["state"], "running")
    s = self.y.study(self.name)
    for a in first():
      self.assertEqual(a["state"], "completed")
      self.assertEqual(json.loads(a["metrics"]), {"t": 17})
      self.assertTrue((self.y.attempt_local(s, a) / "out.txt").exists())
    self.assertFalse(any(self.y.repeat_states(s)["attempts"][a["id"]]["missing"] for a in first()))  # (not files missing)
    gate.touch()
    self.follow()
    self.copied()
    self.assertEqual(self.y.repeat_states(s)["counts"], {"collected": 6})

  def test_the_reports_of_its_machines_profiler(self):
    """Another profiler on this machine ([[machine]]) than the study's: its reports are asked for and copied back (a directory
    whole; as the study's further patterns too, once), nothing is missing. (They were left there: files missing, though written.) A repeat's: next test."""
    self.name = self.id().rpartition(".")[2]
    study = OUT.replace("{{launcher}} bash -c '", "{{launcher}} {{profile}} bash -c 'mkdir -p rocprof/h.1; echo r > rocprof/h.1/1_trace.csv; echo m > more.txt; ", 1)
    self.assertIn("rocprof/h.1", study)
    self.sb.add_study(self.name, study.format(name=self.name) + """
[profile]
tool = "nsys"
[[machine]]
machines = ["local%default"]
profile = {tool = "rocprofv3", command = "env A=1", collect = ["more.txt", "out.txt"]}
""")
    self.collect()
    self.go(2)
    self.follow()
    self.copied()
    s = self.y.study(self.name)
    repeats = [a for a in self.attempts() if not a["warm"]]
    self.assertEqual(len(repeats), 4)
    for a in repeats:
      local = self.y.attempt_local(s, a)
      self.assertEqual(((local / "rocprof/h.1/1_trace.csv").read_text(), (local / "more.txt").read_text()), ("r\n", "m\n"))
      asked = json.loads(a["asked"])
      self.assertEqual((len(asked), {"rocprof", "more.txt", "out.txt"} - set(asked)), (len(set(asked)), set()))
    self.assertEqual(self.y.repeat_states(s)["counts"], {"collected": 6})

  def test_a_warm_ups_reports_stay_on_the_machine(self):
    """They are large: not asked for, not missing, its view says so; a repeat's are copied back. One the study asks for itself (collect), also later: a warm-up's too."""
    self.name = self.id().rpartition(".")[2]
    study = OUT.replace("{{launcher}} bash -c '", "{{launcher}} {{profile}} bash -c 'mkdir -p rocprof/h.1; echo r > rocprof/h.1/1_trace.csv; echo n > p.nsys-rep; ", 1).format(name=self.name)
    self.assertIn("p.nsys-rep", study)
    profiled = """
[profile]
tool = "nsys"
command = "env A=1"
[[machine]]
machines = ["local%default"]
profile = {tool = "rocprofv3", command = "env A=1"}
"""
    self.sb.add_study(self.name, study + profiled)
    self.collect()
    self.go(2)
    self.follow()
    self.copied()
    s = self.y.study(self.name)
    warm, others = [a for a in self.attempts() if a["warm"]], [a for a in self.attempts() if not a["warm"]]
    self.assertTrue(warm and others)
    for a in warm + others:
      local, asked = self.y.attempt_local(s, a), json.loads(a["asked"])
      here = [(local / p).exists() for p in ("stdout", "out.txt", "rocprof/h.1/1_trace.csv", "p.nsys-rep")]
      self.assertEqual((here, "rocprof" in asked, "*.nsys-rep" in asked), ([True, True] + [not a["warm"]] * 2, not a["warm"], not a["warm"]))
      self.assertTrue((Path(a["dir"]) / "rocprof/h.1/1_trace.csv").exists())
      self.assertEqual((self.y.attempt_missing(s, a), self.y.attempt_info(a["id"])["left"]), ([], ["rocprof"] if a["warm"] else []))  # (the profiler of that machine)
    self.assertEqual(self.y.repeat_states(s)["counts"], {"collected": 6})
    self.assertEqual(self.y.fetch_runs(self.name, wait=True)["runs"], [])
    p = self.sb.studies / self.name / "study.toml"
    p.write_text('collect = ["rocprof"]\n' + p.read_text())
    self.assertEqual(self.y.fetch_runs(self.name, wait=True)["runs"], [a["id"] for a in warm])
    s = self.y.study(self.name)
    for a in (a for a in self.attempts() if a["warm"]):
      local = self.y.attempt_local(s, a)
      self.assertEqual(((local / "rocprof/h.1/1_trace.csv").exists(), (local / "p.nsys-rep").exists()), (True, False))
      self.assertEqual((self.y.attempt_missing(s, a), self.y.attempt_info(a["id"])["left"]), ([], []))

  def test_a_copy_cut_short_is_done_again(self):
    s = self.run_all()
    a = self.attempts()[0]
    shutil.rmtree(self.y.attempt_local(s, a))
    self.y.x("UPDATE attempts SET copying=1 WHERE id=?", (a["id"],))
    self.copied()
    self.assertTrue((self.y.attempt_local(s, a) / "stdout").exists())

