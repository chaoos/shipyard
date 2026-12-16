"""Output files a run writes elsewhere ($SCRATCH/out_{N}.json): their paths ([[output]]), the lines shipyard adds to the job
script for them (outputs.py: run in bash, their own trap kept, the exit code too, nothing replaced, only what the run
wrote), and what is copied back left out of a run's fingerprint: an output added does not outdate it."""

import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from tests.support import Sandbox

from shipyard.outputs import add_outputs, ends_in_exec, strip_outputs
from shipyard.studies import check_extract, check_outputs, failure_reason, run_path, script_header_end, shell_path


class PathTest(unittest.TestCase):
  def test_the_path_in_the_runs_directory(self):
    for p, want in [("out/a.json", "out/a.json"), ("./a", "a"), ("$SCRATCH/out_{N}.json", "{point_dir}/out_{N}.json"),
                    ("${SCRATCH}/x/*.csv", "{point_dir}/*.csv"), ("~/a.txt", "{point_dir}/a.txt"), ("/a/b/{N[0]}", "{point_dir}/{N[0]}"),
                    ("$S/o_$SLURM_JOB_ID.txt", "{point_dir}/o_*.txt"), ("$S/o_{repeat}.txt", "{point_dir}/o_*.txt"),
                    ("/s/o_{N * repeat}.txt", "{point_dir}/o_*.txt")]:
      with self.subTest(p=p):
        self.assertEqual(run_path(p, "w"), want)
    for p in ("../a", "a/../b", "", "$OUT", "$S/$OUT", "$S/", "/", "~", "~bob/a", "$(pwd)/a", "$S/`id`", "${S:-/x}/a", "$S/$1", "/x/..",
              "$S/job.sh", "/x/stdout", "$S/{point_dir}/a", "/x/a\nb"):
      with self.subTest(p=p), self.assertRaisesRegex(ValueError, "^w: "):
        run_path(p, "w")

  def test_the_path_for_the_shell(self):
    self.assertEqual(shell_path("$S/a_{N}.json", {"N": 4}), "${S:?not set, in the path of an output file}/a_4.json")
    self.assertEqual(shell_path("~/{k}*", {"k": 'a[1] "$x`\\'}), '${HOME:?not set, in the path of an output file}/a[[]1] \\"\\$x\\`\\\\*')
    with self.assertRaisesRegex(ValueError, "has a / in it"):  # (in the run's directory it is one file)
      shell_path("$S/{deck}.out", {"deck": "in/a"})
    self.assertEqual(shell_path("/s/{deck}/a", {"deck": "in/a"}), "/s/in/a/a")

  def test_names_that_may_be_the_same_are_refused(self):
    out = lambda *ps: check_outputs([{"path": p} for p in ps], "s", ["input.txt"])  # noqa: E731
    self.assertEqual(out("$S/a.json", "b.json", "*.csv", "$S/t.csv")[0],
                     {"name": "$S/a.json", "path": "{point_dir}/a.json", "about": "", "there": "$S/a.json"})
    for ps in [("$S/a.json", "/x/a.json"), ("$S/a.json", "a.json"), ("{point_dir}/a.json", "$S/a.json"), ("$S/*.json", "/x/a.json"),
               ("$S/a_{N}.json", "/x/a_{M}.json"), ("/x/input.txt",)]:
      with self.subTest(ps=ps), self.assertRaisesRegex(ValueError, "names of their own"):
        out(*ps)

  def test_a_value_is_read_from_it_by_name_or_path(self):
    rows = [{"name": "t", "file": "$S/a.json", "how": "json", "key": "t"}]
    self.assertEqual(check_extract(rows, "s", {"$S/a.json"}), rows)
    with self.assertRaisesRegex(ValueError, "make it an output file"):
      check_extract(rows, "s")

  def test_ends_in_exec(self):
    for t in ("exec app", "x\nexec {launcher} {prefix}/bin/app\n\n# done\n", "cd x && exec ./app \\\n  --n 1\n"):
      self.assertTrue(ends_in_exec(t), t)
    for t in ("exec app\ntrue\n", "exec > out.txt\n", "exec 2>&1\n", "exec {fd}< x\n", "( exec app )\n", "srun exec\n", "# exec app\n", ""):
      self.assertFalse(ends_in_exec(t), t)


class CopyTest(unittest.TestCase):
  """The lines in bash: a run's directory (its shipyard.started there) and a scratch directory with a space in its name."""

  def setUp(self):
    t = tempfile.TemporaryDirectory()
    self.addCleanup(t.cleanup)
    self.s, self.d = Path(t.name) / "scr atch", Path(t.name) / "run"
    self.s.mkdir()
    self.d.mkdir()

  def job(self, body, *paths, values=None, started=True):
    """body run as a job script with these outputs (PATH, or (PATH, its directory in the run's))."""
    text = "#!/bin/bash\n#SBATCH --nodes=1\n\n" + body
    copies = [(shell_path(p, values or {}), d) for p, d in (p if isinstance(p, tuple) else (p, "") for p in paths)]
    added = add_outputs(text, script_header_end, copies, ["job.sh", "stdout", "in put.txt"])
    self.assertEqual(strip_outputs(added), text)  # (the study's lines, as they were)
    self.assertTrue(added.startswith("#!/bin/bash\n#SBATCH --nodes=1\n\n# shipyard: outputs "), added[:200])
    (self.d / "job.sh").write_text(added)
    if started:
      (self.d / "shipyard.started").write_text("1 host\n")
      time.sleep(0.02)
    r = subprocess.run(["bash", "job.sh"], cwd=self.d, capture_output=True, text=True, timeout=60,
                       env={**os.environ, "SCRATCH": str(self.s)})
    self.files = {f.relative_to(self.d).as_posix(): f.read_text() for f in self.d.rglob("*")
                  if f.is_file() and f.name not in ("job.sh", "shipyard.started")}
    return r

  def test_no_outputs_elsewhere_nothing_added(self):
    self.assertEqual(add_outputs("true\n", script_header_end, [], []), "true\n")

  def test_copied_also_when_it_fails(self):
    r = self.job('set -euo pipefail\necho 4 > "$SCRATCH/out_4.json"\nfalse\necho not here\n', "$SCRATCH/out_{N}.json", ("$SCRATCH/out_*", "L=4"),
                 values={"N": 4})
    self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", ""))
    self.assertEqual(self.files, {"out_4.json": "4\n", "L=4/out_4.json": "4\n"})
    self.assertEqual((self.d / "out_4.json").stat().st_mtime_ns // 1000, (self.s / "out_4.json").stat().st_mtime_ns // 1000)  # (its time too)

  def test_the_exit_code_stays(self):
    for body, rc in (("exit 7\n", 7), ("true\n", 0), ("exit 0\n", 0), ("nosuch_cmd_sy\n", 127)):
      self.assertEqual(self.job("set +e\n" + body, "$SCRATCH/nope").returncode, rc, body)
    self.assertIn("not there", self.job("true\n", "$SCRATCH/nope").stderr)

  def test_terminated(self):
    r = self.job('echo 1 > "$SCRATCH/a"\nkill -TERM $$\nsleep 5\n', "$SCRATCH/a")
    self.assertEqual((r.returncode, self.files), (-signal.SIGTERM, {"a": "1\n"}))

  def test_the_scripts_own_trap_runs_after_the_copy(self):
    for set_, rc in (("trap 'echo \"bye $?\"; rm -r \"$T\"' EXIT", 3), ("trap -- 'echo \"bye $?\"; rm -r \"$T\"' INT 0", 3),
                     ("set -e; trap 'echo \"bye $?\"; rm -r \"$T\"; exit 5' EXIT TERM", 5)):
      with self.subTest(set_=set_):
        r = self.job(f'T=$(mktemp -d "$SCRATCH/t.XXXX")\n{set_}\necho 2 > "$T/b"\nexit 3\n', "$T/b")
        self.assertEqual((r.returncode, r.stdout, r.stderr, self.files), (rc, "bye 3\n", "", {"b": "2\n"}))
        self.assertEqual(list(self.s.iterdir()), [])

  def test_a_trap_taken_back_or_of_a_subshell(self):
    r = self.job('trap "echo mine" EXIT\ntrap - EXIT\n(trap "echo sub" EXIT; true)\necho 1 > "$SCRATCH/a"\ntrap "" INT\ntrap -p INT\n'
                 'x=$(trap "echo in" EXIT; true)\necho "$x"\ntrap "echo int" INT\ntrap INT\ntrap -p INT\n', "$SCRATCH/a")
    self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "sub\ntrap -- '' SIGINT\nin\n", ""))
    self.assertEqual(self.files, {"a": "1\n"})

  def test_only_what_the_run_wrote(self):
    (self.s / "old.txt").write_text("of the run before")
    (self.s / "older.txt").write_text("")
    r = self.job('echo new > "$SCRATCH/new.txt"\n', "$SCRATCH/*.txt", "$NOSUCH/a")
    self.assertEqual(self.files, {"new.txt": "new\n"})
    self.assertIn("older than this run (2 files)", r.stderr)
    self.assertIn("NOSUCH: not set", r.stderr)

  def test_a_file_system_that_keeps_whole_seconds(self):
    self.job("true\n", "$SCRATCH/a")
    now = int((self.d / "shipyard.started").stat().st_mtime)
    for t, taken in ((now, True), (now - 1, False)):
      (self.s / "a").write_text("x")
      os.utime(self.s / "a", (t, t))
      self.job("true\n", "$SCRATCH/a", started=False)
      self.assertEqual("a" in self.files, taken)
      (self.d / "a").unlink(missing_ok=True)

  def test_nothing_in_the_runs_directory_is_replaced(self):
    (self.d / "in put.txt").write_text("input")
    r = self.job('echo here > a; echo there > "$SCRATCH/a"; echo x > "$SCRATCH/in put.txt"; echo same | tee b > "$SCRATCH/b"\n',
                 "$SCRATCH/[ab]", "$SCRATCH/in*")
    self.assertEqual(self.files, {"a": "here\n", "b": "same\n", "in put.txt": "input"})
    self.assertIn("the run's directory has another a", r.stderr)
    self.assertIn("in put.txt is the run's own", r.stderr)
    self.assertNotIn("/b:", r.stderr)

  def test_started_again_the_copy_of_before_is_replaced(self):  # (a job requeued: the same directory)
    self.job('echo 1 > "$SCRATCH/a"\n', "$SCRATCH/a")
    time.sleep(0.02)
    r = self.job('echo 2 > "$SCRATCH/a"\n', "$SCRATCH/a")
    self.assertEqual((r.stderr, self.files), ("", {"a": "2\n"}))

  def test_a_directory(self):
    r = self.job('mkdir -p "$SCRATCH/d/e f"; echo 1 > "$SCRATCH/d/e f/g"; echo 2 > "$SCRATCH/d/.h"\n', "$SCRATCH/d/", "$SCRATCH/../*")
    self.assertEqual({k: v for k, v in self.files.items() if k.startswith("d/")}, {"d/e f/g": "1\n", "d/.h": "2\n"})
    self.assertIn("the run's directory is in it", r.stderr)  # (else it would copy itself for ever)

  def test_why_a_run_failed_is_not_the_copy(self):
    (self.d / "stderr").write_text("shipyard: output file /s/error.json: not there\nthe real error: x\n")
    self.assertEqual(failure_reason(self.d, 1), "exit 1: the real error: x")


STUDY = """\
  name = "{name}"
  code = "demo"
  targets = ["local%default"]
  script = "job.sh"
  {more}
  [axes]
  n = [1, 2]
  {end}
  """


class RunTest(unittest.TestCase):
  """What a run's job is with such an output, its fingerprint, and what the plan warns of."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()
    cls.env = cls.sb.patched_env()
    cls.env.__enter__()
    cls.y = cls.sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.env.__exit__(None, None, None)
    cls.sb.close()

  JOB = "#!/bin/bash\n#SBATCH --nodes=1\n{env}\n{launcher} {prefix}/bin/demo --n {n}\n"

  def add(self, name, end="", more="", job=JOB, n="[1, 2]"):
    self.sb.add_study(name, STUDY.format(name=name, more=more, end=end).replace("n = [1, 2]", f"n = {n}"), job)
    return self.y.study(name)

  def outdated(self, name, rid):
    p = self.y.study_plan(name)
    return next(r["run"]["outdated"] for r in p["runs"] if r["run"] and r["run"]["id"] == rid)

  OUT = '[[output]]\npath = "$SCRATCH/out_{n}.json"'

  def test_an_output_elsewhere_does_not_outdate(self):
    s = self.add("o1")
    rid = self.sb.add_run(self.y, "o1", "n=1")
    self.assertEqual(self.outdated("o1", rid), [])
    s = self.add("o1", self.OUT)
    rr = self.y.preview_run(s, None)[1]
    self.assertIn("# shipyard: outputs ", rr["files"]["job.sh"])
    self.assertIn('/out_1.json" . )', rr["script"])
    self.assertEqual(rr["explain"]["outputs"], ["$SCRATCH/out_{n}.json"])
    self.assertEqual(self.outdated("o1", rid), [])
    self.add("o1", self.OUT.replace("out_", "b_") + '\n[[output]]\npath = "out/x.json"')  # (changed, another added)
    self.assertEqual(self.outdated("o1", rid), [])
    self.add("o1", self.OUT, job=self.JOB + "echo more\n")  # (what runs: it is)
    self.assertEqual(self.outdated("o1", rid), ["the job script or its files changed"])

  def test_the_detail_shows_the_studys_lines_only(self):
    self.add("o2")
    rid = self.sb.add_run(self.y, "o2", "n=1")
    rr = self.y.preview_run(self.add("o2", self.OUT), None)[1]
    was = rr["files"]["job.sh"].replace(rr["run_dir"], "{run_dir}").replace(str(self.sb.root), "{root}")
    e = json.loads(self.y.q("SELECT run_env FROM runs WHERE id=?", (rid,))[0]["run_env"])
    e["fp"]["script"] = "of the rule of before"  # (one that counted the lines shipyard adds: kept, as submitted)
    e["fp_src"] = {"files": {"job.sh": self.y.blob_put(was)}, "env": [], "sbatch": []}
    self.y.x("UPDATE runs SET run_env=? WHERE id=?", (json.dumps(e), rid))
    self.assertEqual(self.outdated("o2", rid), [])
    self.add("o2", job=self.JOB + "echo more\n")
    self.assertEqual(self.outdated("o2", rid), ["the job script or its files changed"])
    [item] = self.y.outdated_detail(rid)["items"]
    self.assertEqual([x for x in item["files"][0]["diff"] if x[0] in "+-"], ["+echo more"])

  def test_into_each_points_directory(self):
    s = self.add("o3", '[[output]]\npath = "/s/{m}_{repeat}.json"'.replace("{m}", "{n}"), 'one_run = ["n"]',
                 "#!/bin/bash\n#SBATCH --nodes=1\n{env}\n# shipyard: for n\n{launcher} {prefix}/bin/demo --n {n}\n# shipyard: end\n")
    text = self.y.preview_run(s, None)[1]["script"]
    self.assertIn('( shipyard_output "/s/1_1.json" ./n=1 )\n    ( shipyard_output "/s/2_1.json" ./n=2 )\n', text)
    self.assertEqual(s.collect[-2:], ["*/*_*.json", "*_*.json"])

  def test_warnings(self):
    warn = lambda name: self.y.study_plan(name)["warnings"]  # noqa: E731
    self.add("o4", self.OUT)
    self.assertEqual(warn("o4"), [])
    self.add("o4", '[[output]]\npath = "$S/out.json"')
    self.assertRegex(warn("o4")[0], r"^output file \$S/out.json: 2 runs on local%default write the same file \(n=1, n=2\)")
    self.add("o4", self.OUT, "repeats = 3")
    self.assertRegex(warn("o4")[0], r"3 runs on local%default write the same file \(the repeats of n=1\).*\{repeat\} in it")
    for p in ("$S/{n}_{repeat}.json", "$S/o_$SLURM_JOB_ID"):
      self.add("o4", f'[[output]]\npath = "{p}"', "repeats = 3")
      self.assertEqual(warn("o4"), [], p)
    # (its shell variables as the job script sets them)
    same = r"^output file \$OUT/a: 2 runs on local%default write the same file"
    for set_, more, want in [('OUT="$S/{n}"', "", None), ("T=$(mktemp -d)\nOUT=$T/x", "", None), ("OUT=$S/$SLURM_JOB_ID", "", None),
                             ("OUT=$S/${SLURM_ARRAY_JOB_ID}_$SLURM_ARRAY_TASK_ID", "", None), ("OUT=$S/{point}", "", None), ("export OUT={run_dir}/x", "", None),
                             ("OUT=$S/out  # {n}", "", same), ("OUT=$S/$SLURM_ARRAY_TASK_ID", "", same), ("OUT=$OUT/x", "", same),
                             ("OUT='$S/{point}'", "repeats = 2", same + r".*the repeats of n=1"), ("OUT=$S/{point}/{repeat}", "repeats = 2", None)]:
      with self.subTest(set_=set_):
        self.add("o4", '[[output]]\npath = "$OUT/a"', more, self.JOB + set_ + "\n")
        got = warn("o4")
        self.assertRegex(got[0], want) if want else self.assertEqual(got, [])
    self.add("o4", self.OUT, job=self.JOB.replace("{launcher}", "exec"))
    self.assertRegex(warn("o4")[0], "ends in exec")
    self.add("o4", job=self.JOB.replace("{launcher}", "exec"))
    self.assertEqual(warn("o4"), [])

  def test_warning_of_a_run_of_before_under_way(self):
    """It writes the file a new run would write: said; not one that ended, one that counts (no new run of it), of another
    value, or where the path is each run's own."""
    late = lambda: [w for w in self.y.study_plan("o7")["warnings"] if "still under way" in w]  # noqa: E731
    later = self.JOB + "echo later\n"
    self.add("o7", self.OUT)
    rid = self.sb.add_run(self.y, "o7", "n=1", "running")
    self.assertEqual(late(), [])
    self.add("o7", self.OUT, job=later)
    self.assertEqual(late(), [f"output file $SCRATCH/out_{{n}}.json: run {rid} on local%default (n=1) is still under way and does not count: it may write the same file "
                              "as the new run of n=1: one may take the other's. Let it end, or cancel it, before Run…"])
    self.y.x("UPDATE runs SET dont_count=1 WHERE id=?", (rid,))
    self.assertEqual(len(late()), 1)
    for p in ("$S/{n}_$SLURM_JOB_ID", "{point_dir}/a"):
      self.add("o7", f'[[output]]\npath = "{p}"', job=later)
      self.assertEqual(late(), [], p)
    self.add("o7", self.OUT, n="[2, 3]", job=later)  # (its point no longer in the study)
    self.assertEqual(late(), [])
    self.add("o7", '[[output]]\npath = "$S/a.json"', n="[2]", job=later)
    self.assertRegex(late()[0], r"\(n=1\) is still .* new run of n=2:")
    self.y.x("UPDATE runs SET state='completed' WHERE id=?", (rid,))
    self.assertEqual(late(), [])

  def test_only_the_studys_values_in_it(self):
    with self.assertRaisesRegex(ValueError, "unknown placeholder {nosuch}"):
      self.add("o5", '[[output]]\npath = "$S/{nosuch}"')
    with self.assertRaisesRegex(ValueError, "unknown placeholder {repeat}"):  # (in the run's directory: no use)
      self.add("o5", '[[output]]\npath = "a_{repeat}"')
    s = self.add("o5", self.OUT + '\nname = "res"\n[[extract]]\nname = "t"\nfile = "res"\nhow = "json"\nkey = "t"\n'
                 '[[extract]]\nname = "u"\nfile = "$SCRATCH/out_{n}.json"\nhow = "json"\nkey = "t"')
    self.assertEqual((s.extract_stale, s.output_paths["res"]), ({}, "{point_dir}/out_{n}.json"))


if __name__ == "__main__":
  unittest.main()
