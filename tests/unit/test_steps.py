"""A run's job steps (runs/steps.py): the launches of its job script (written out, in a loop, an if, a function, a heredoc,
a comment, around shipyard_capture), what sacct says (| and newlines in SubmitLine, het, CANCELLED by), the two matched by
order and program (an srun that made no step, captures only, the function shipyard adds); when Slurm is asked: one sacct for
runs that ended together, steps it says are running asked again (three times at most), runs of before from their files
here only; how many failed, in words (the page, the CLI). A run running: how many launches (at submission; one submitted
before: of its job script as submitted, once), at which step it is (squeue -s in the poll, between steps, nothing said)."""

import json
import time
import unittest
from unittest import mock

from tests.unit.test_submitting import SubmitCase

from shipyard.capture import add_capture
from shipyard.cli.text import run_text
from shipyard.runs.steps import (last_round, launches, sacct_steps, squeue_steps, step_at_text, step_what, steps_counts, steps_of,
                                  steps_planned, steps_text)
from shipyard.studies import script_header_end

HEAD = "#!/bin/bash\n#SBATCH --nodes=2\n#SBATCH --time=01:00:00\nsource /x/env.sh\nset +e\n"


def progs(text, word=None):
  ls, about = launches(text, word)
  return [(x["line"], x["prog"], x["about"]) for x in ls], about


class LaunchesTest(unittest.TestCase):
  def test_written_out(self):
    """93 launches of a block written out, each in a capture: each its line, its file, not 'about'."""
    body = "".join(f"cd /s/code=grid_L={i}_P=2\nshipyard_capture -f WilsonDirac.out -b -t -- srun -n 8 --cpu-bind=cores ./Benchmark_wilson --grid {i}\n"
                   for i in range(93))
    ls, about = launches(HEAD + body)
    self.assertEqual((len(ls), about), (93, False))
    self.assertEqual({x["prog"] for x in ls}, {"Benchmark_wilson"})
    self.assertEqual([x["line"] for x in ls[:3]], [7, 9, 11])
    self.assertEqual((ls[5]["file"], ls[5]["what"]), ("WilsonDirac.out", "Benchmark_wilson in code=grid_L=5_P=2"))

  def test_two_sruns_mpirun_and_the_launcher(self):
    text = HEAD + "srun -N 1 -n 4 ./a --x 1\nsrun --ntasks=2 --export=ALL b\nmpirun -np 4 ./c\nflux run -n 2 ./d\necho srun not\n"
    self.assertEqual(progs(text), ([(6, "a", False), (7, "b", False), (8, "c", False)], False))
    self.assertEqual(progs(text, "flux")[0][-1][:2], (9, "run"))  # (its options not known: the word after it)

  def test_capture_around_srun_bash_c(self):
    text = HEAD + "shipyard_capture -f out/$NAME.log -- srun -n 2 bash -c 'cd $d && ./inner --x; echo done'\n"
    [x], about = launches(text)
    self.assertEqual((x["prog"], x["file"], x["line"], about), ("inner", "out/$NAME.log", 6, False))
    text = HEAD + "shipyard_capture -f W.out -t -- srun bash -c 'export ROCR_VISIBLE_DEVICES=$SLURM_LOCALID; exec \"$@\"' -- /s/b500/WilsonDirac -m \\\n  --nx 4\n"
    [x], _ = launches(text)
    self.assertEqual((x["prog"], x["line"]), ("WilsonDirac", 6))

  def test_loop_if_function_substitution(self):
    text = HEAD + """for i in 1 2; do
  srun ./loop $i
done
if [ -e x ]; then srun ./maybe; fi
while false; do srun ./w; done
f() { srun ./fn; }
function g { srun ./fn2; }
x=$(srun hostname)
cd y && srun ./after_cd
true || srun ./after_or
srun ./a && srun ./b
case $x in a) srun ./c ;; esac
( srun ./sub )
srun ./last &
"""
    got, about = progs(text)
    self.assertEqual(got, [(7, "loop", True), (9, "maybe", True), (10, "w", True), (11, "fn", True), (12, "fn2", True), (13, "hostname", True),
                           (14, "after_cd", False), (15, "after_or", True), (16, "a", False), (16, "b", True), (17, "c", True),
                           (18, "sub", False), (19, "last", False)])
    self.assertTrue(about)
    self.assertEqual(progs(HEAD + "srun ./x\nsrun ./y\n")[1], False)

  def test_heredoc_and_comments(self):
    text = HEAD + "cat > in.txt <<EOF\nsrun not a command\nEOF\n# srun ./commented\nsrun ./real # srun ./not\n"
    self.assertEqual(progs(text), ([(10, "real", False)], False))

  def test_lines_of_the_script_with_shipyards_function(self):
    """The job.sh a run got (shipyard_capture's function added): no launch in that function, the lines its own."""
    text = HEAD + "shipyard_capture -f o.txt -- srun ./a\nsrun ./b\n"
    full = add_capture(text, script_header_end)
    lines = full.splitlines()
    ls, _ = launches(full)
    self.assertEqual([lines[x["line"] - 1] for x in ls], ["shipyard_capture -f o.txt -- srun ./a", "srun ./b"])


SACCT = """\
809562_0|COMPLETED|0:0|2026-12-10T10:00:00|2026-12-10T11:00:00|2|16|809562_0|sbatch job.sh
809562_0.batch|COMPLETED|0:0|2026-12-10T10:00:00|2026-12-10T11:00:00|1|1|batch|
809562_0.extern|COMPLETED|0:0|2026-12-10T10:00:00|2026-12-10T11:00:00|2|2|extern|
809562_0.0|COMPLETED|0:0|2026-12-10T10:00:05|2026-12-10T10:20:00|2|16|Benchmark_wilson|srun -n 16 ./Benchmark_wilson --a 'x|y'
809562_0.1|FAILED|134:0|2026-12-10T10:20:01|2026-12-10T10:30:00|2|16|Benchmark_wilson|srun -n 16 bash -c 'echo a
./Benchmark_wilson'
809562_0.2+0|OUT_OF_MEMORY|0:125|2026-12-10T10:30:01|2026-12-10T10:31:00|1|8|Benchmark_wilson|srun : ./b
809562_0.2+1|COMPLETED|0:0|2026-12-10T10:30:01|2026-12-10T10:31:00|1|8|other|srun : ./b
809562_0.3|CANCELLED by 1234|0:15|2026-12-10T10:31:01|2026-12-10T11:00:00|1|1|monitor|srun ./monitor
809562_1.0|COMPLETED|0:0|2026-12-10T10:00:05|Unknown|1|1|a|srun a
"""


class SacctTest(unittest.TestCase):
  def test_rows(self):
    by = sacct_steps(SACCT)
    self.assertEqual(sorted(by), ["809562_0", "809562_1"])
    s = by["809562_0"]
    self.assertEqual([x["job_step"] for x in s], ["0", "1", "2", "3", "batch"])
    self.assertEqual(s[0]["submit"], "srun -n 16 ./Benchmark_wilson --a 'x|y'")
    self.assertEqual(s[1]["submit"], "srun -n 16 bash -c 'echo a\n./Benchmark_wilson'")
    self.assertEqual((s[1]["state"], s[1]["exit"], s[1]["nodes"], s[1]["tasks"]), ("FAILED", "134:0", 2, 16))
    self.assertEqual((s[2]["state"], s[2]["name"]), ("OUT_OF_MEMORY", "Benchmark_wilson"))  # (het: its first part)
    self.assertEqual(s[3]["state"], "CANCELLED")
    self.assertEqual(s[0]["finished"] - s[0]["started"], 1195)
    self.assertIsNone(by["809562_1"][0]["finished"])

  def test_without_submit_line(self):
    text = "\n".join("|".join(ln.split("|")[:8]) for ln in SACCT.splitlines() if ln.startswith("809562_0."))
    s = sacct_steps(text)["809562_0"]
    self.assertEqual([(x["job_step"], x["submit"]) for x in s][:2], [("0", None), ("1", None)])


def launch(line, prog, file=None, loop=False):
  return {"line": line, "prog": prog, "what": prog, "file": file, "launcher": "srun", "loop": loop, "about": loop}


def step(n, state="COMPLETED", exit="0:0", start=0, end=10, name="prog"):
  return {"job_step": str(n), "state": state, "exit": exit, "started": 1000 + start, "finished": None if end is None else 1000 + end,
          "nodes": 1, "tasks": 1, "name": name, "submit": None}


def cap(file, start, end, exit=0):
  return {"id": file, "file": file, "start": start, "end": end, "exit": exit}


class StepsOfTest(unittest.TestCase):
  def test_in_order(self):
    ls = [launch(6, "prog"), launch(7, "prog"), launch(8, "other")]
    rows = steps_of(ls, [step(0), step(1, "FAILED", "1:0", 11, 20), step(2, start=21, end=30, name="other")], [], 1000)
    self.assertEqual([(x["n"], x["line"], x["failed"]) for x in rows], [(1, 6, False), (2, 7, True), (3, 8, False)])
    self.assertEqual(steps_counts(rows, ["slurm"]), {"n": 3, "failed": 1, "from": "slurm", "v": 3, "ids": ["1"], "first": ["step 1 (prog): exit 1"]})

  def test_srun_that_made_no_step(self):
    """The second srun failed before Slurm made a step (a bad option): the later ones move up; its capture is in no step:
    a row after them, not counted (the steps are Slurm's)."""
    ls = [launch(6, "a", "a.out"), launch(7, "b", "b.out"), launch(8, "c", "c.out")]
    caps = [cap("a.out", 0, 10), cap("b.out", 11, 11.2, 1), cap("c.out", 12, 30)]
    rows = steps_of(ls, [step(0, end=10, name="a"), step(1, start=12, end=30, name="c")], caps, 1000)
    self.assertEqual([(x["job_step"], x["line"], x["file"], x["failed"], x["counts"]) for x in rows],
                     [("0", 6, "a.out", False, True), ("1", 8, "c.out", False, True), (None, 7, "b.out", True, False)])
    self.assertEqual(steps_counts(rows, ["slurm", "captures"]), {"n": 2, "failed": 0, "from": "slurm+captures", "v": 3})
    rows = steps_of(ls, [step(0, end=10, name="a"), step(1, start=12, end=30, name="c")], [], 1000)
    self.assertEqual([x["line"] for x in rows], [6, 8])  # (by its program)

  def test_captures_only(self):
    """mpirun, or a run of before: the captures are the steps; one that did not end."""
    ls = [launch(6, "x", "o/$P.log"), launch(7, "x", "p/$P.log")]
    rows = steps_of(ls, None, [cap("o/1.log", 1, 5, 0), cap("p/1.log", 6, None, None)], 1000, completed=False)
    self.assertEqual([(x["line"], x["state"], x["failed"]) for x in rows], [(6, "COMPLETED", False), (7, None, True)])
    self.assertEqual(steps_counts(rows, ["captures"])["first"], ["step 2 (x): did not end"])

  def test_cancelled_and_batch(self):
    """A step cancelled (an abort is CANCELLED 0:6): failed in a run that completed or failed, not in one that was
    cancelled (the cancel ended it); one that did not end: not failed in a run that completed; .batch out of memory:
    shown, not counted."""
    ss = [step(0), step(1, "CANCELLED", "0:6", 0, 30, "monitor"), {**step("batch", "OUT_OF_MEMORY", "0:125"), "job_step": "batch"}]
    rows = steps_of([launch(6, "prog")], ss, [], 1000, completed=True)
    self.assertEqual([(x["job_step"], x["failed"], x["counts"]) for x in rows], [("0", False, True), ("1", True, True), ("batch", True, False)])
    self.assertEqual(steps_counts(rows, ["slurm"]), {"n": 2, "failed": 1, "from": "slurm", "v": 3, "batch": "out of memory", "ids": ["1"],
                                                     "first": ["step 1 (monitor): cancelled"]})
    self.assertEqual(steps_text(steps_counts(rows, ["slurm"]), "completed"), "1 of 2 steps failed + batch")
    rows = steps_of([launch(6, "prog")], ss, [], 1000, completed=False)
    self.assertEqual(steps_counts(rows, ["slurm"])["first"], ["step 1 (monitor): cancelled"])
    self.assertEqual(steps_text(steps_counts(rows, ["slurm"]), "failed"), "1 of 2 steps failed + batch")
    rows = steps_of([launch(6, "prog")], ss[:2] + [step(2, "CANCELLED", "0:15", 30, 40)], [], 1000, completed=True, cancelled=True)
    self.assertEqual([x["failed"] for x in rows], [False, False, False])  # (the user's cancel: none counted)
    self.assertEqual(steps_text(steps_counts(rows, ["slurm"]), "cancelled"), "")
    rows = steps_of([launch(6, "prog", "o/$P.log")], None, [cap("o/1.log", 1, None, None)], 1000, completed=True)
    self.assertEqual([(x["state"], x["failed"]) for x in rows], [(None, False)])  # (no end, in a run that completed: as before)

  def test_the_step_says_as_slurm(self):
    """A step's state and exit are Slurm's, its capture's exit only where Slurm has none, or does not know it yet."""
    rows = steps_of([launch(6, "prog", "o.txt")], [step(0)], [cap("o.txt", 0.5, 9.5, 2)], 1000)
    self.assertEqual((rows[0]["failed"], rows[0]["exit"], rows[0]["file"]), (False, "0:0", "o.txt"))
    rows = steps_of([launch(6, "prog", "o.txt")], [step(0, exit="")], [cap("o.txt", 0.5, 9.5, 2)], 1000)
    self.assertEqual((rows[0]["failed"], rows[0]["exit"]), (True, "2"))
    rows = steps_of([launch(6, "prog", "o.txt")], [step(0, "RUNNING", "0:0")], [cap("o.txt", 0.5, 9.5, 2)], 1000)
    self.assertEqual((rows[0]["failed"], rows[0]["exit"]), (True, "2"))

  def test_requeued(self):
    """A job requeued ran its script again in the same directory: the calls of its last run only."""
    caps = [cap("a", 0.2, 5), cap("b", 5.1, 9), cap("a", 0.3, 4), cap("b", 4.1, None, None)]
    self.assertEqual(last_round(caps), caps[2:])
    self.assertEqual(last_round(caps[:2]), caps[:2])

  def test_loop(self):
    """Steps of an srun in a loop: its line each."""
    ls = [launch(7, "x", loop=True), launch(9, "y")]
    rows = steps_of(ls, [step(0, name="x"), step(1, name="x"), step(2, name="x"), step(3, name="y")], [], 1000)
    self.assertEqual([x["line"] for x in rows], [7, 7, 7, 9])


class TextTest(unittest.TestCase):
  def test_words(self):
    s = {"n": 93, "failed": 15, "from": "slurm"}
    self.assertEqual(steps_text(s, "completed"), "15 of 93 steps failed")
    self.assertEqual(steps_text({"n": 1, "failed": 1}, "failed"), "")  # (it failed: said)
    self.assertEqual(steps_text({"n": 1, "failed": 1}, "completed"), "1 of 1 step failed")
    self.assertEqual(steps_text({"n": 0, "from": "none"}, "completed"), "")
    self.assertEqual(run_text({"state": "completed", "steps": s}), "partially completed (completed · 15 of 93 steps failed)")  # (some failed, not all)
    self.assertEqual(run_text({"state": "failed", "exit_code": "1:0", "steps": {"n": 197, "failed": 45}}), "partially completed (failed, exit 1 · 45 of 197 steps failed)")
    self.assertEqual(run_text({"state": "failed", "exit_code": "1:0", "steps": {"n": 3, "failed": 3}}), "failed (exit 1) (3 of 3 steps failed)")
    self.assertEqual(run_text({"state": "completed"}), "completed")


class StepNowTest(unittest.TestCase):
  def test_squeue(self):
    """squeue -s: the highest step running + 1 (Slurm counts from 0; steps at once: the highest begun); .batch, .extern
    only (between two steps): not said; a het step: its first part's number."""
    text = ("809562_3.0|monitor|41:02|nid001\n809562_3.11|Benchmark_wilson|0:12|nid[001-002]\n809562_3.batch|batch|41:03|nid001\n"
            "809562_3.extern|extern|41:03|nid001\n809562_4.batch|batch|1:00|nid003\n809562_4.extern|extern|1:00|nid003\n"
            "809570.4+0|het|0:01|nid9\nsqueue: error: Invalid job id specified\n")
    self.assertEqual(squeue_steps(text), {"809562_3": {"n": 12, "name": "Benchmark_wilson"}, "809570": {"n": 5, "name": "het"}})
    self.assertEqual(squeue_steps(""), {})

  def test_words(self):
    run = lambda **st: step_at_text(st, "running")  # noqa: E731
    self.assertEqual(run(of=93, about=False, n=12), "step 12 of 93")
    self.assertEqual(run(of=20, about=True, n=12), "step 12 of about 20")
    self.assertEqual(run(of=1, about=True, n=7), "step 7")  # (one srun in a loop: how many not known)
    self.assertEqual(run(of=12, about=False, n=13), "step 13")  # (more than its job script has)
    self.assertEqual(run(of=1, about=False, n=1), "")  # (one step in all)
    self.assertEqual(run(of=93, about=False), "")  # (not known yet)
    self.assertEqual(step_at_text({"of": 93, "n": 12}, "completed"), "")
    self.assertRegex(run_text({"state": "running", "started": time.time() - 65, "nodelist": "nid001", "steps": {"of": 3, "about": False, "n": 2}}),
                     r"^running 6\ds on nid001 · step 2 of 3$")

  def test_what(self):
    ls, _ = launches(HEAD + "cd /s/a\nsrun ./x\nshipyard_capture -f o.txt -- srun bash -c 'cd b; ./y'\nsrun ./z\n")
    self.assertEqual([step_what(ls, 1, "x"), step_what(ls, 2, "bash"), step_what(ls, 3, "w"), step_what(ls, 9, "q")],
                     ["x in a", "y in a → o.txt", "w", "q"])  # (its line's program not the step's: an srun made no step)

  def test_planned(self):
    self.assertEqual(steps_planned(HEAD + "srun ./a\nsrun ./b\nmylaunch ./c\n", "mylaunch"), {"of": 3, "about": False})
    self.assertEqual(steps_planned(HEAD + "for i in 1 2; do srun ./a $i; done\n"), {"of": 1, "about": True})
    self.assertEqual(steps_planned(None), {"of": 0, "about": False})


JOB3 = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\nset +e\n{launcher} true\n{launcher} false\nshipyard_capture -f out.txt -- {launcher} true\n"


class AskedTest(SubmitCase):
  """With the fake Slurm: its srun keeps the steps of a job, its sacct prints them."""

  def steps(self, rid):
    return json.loads(self.row(rid)["steps"] or "null")

  def test_one_sacct_for_those_that_ended_together(self):
    self.study("repeats = 1", axes="n = [1, 2, 3]", script=JOB3)
    asked, ask = [], self.y.ask_steps

    def counted(m, rows):
      asked.append(sorted(r["id"] for r in rows))
      return ask(m, rows)
    ids = self.submit()
    with mock.patch.object(self.y, "ask_steps", counted):
      self.go()
      self.end()
      self.sb.wait_for(lambda: all(self.row(i)["steps"] for i in ids), 30, every=0.1)
    self.assertEqual(asked, [ids])
    for i in ids:
      self.assertEqual(self.steps(i), {"of": 3, "about": False, "n": 3, "failed": 1, "from": "slurm+captures", "v": 3, "ids": ["1"], "first": ["step 1 (false): exit 1"]})
      self.assertEqual(self.state(i), ["completed"])
    rows = self.y.run_steps(ids[0])
    self.assertEqual([(x["job_step"], x["what"], x["file"], x["state"], x["failed"]) for x in rows],
                     [("0", "true", None, "COMPLETED", 0), ("1", "false", None, "FAILED", 1), ("2", "true", "out.txt", "COMPLETED", 0)])
    lines = (self.sb.studies / self.name / "runs").rglob("job.sh")
    text = next(lines).read_text().splitlines()
    self.assertEqual([text[x["line"] - 1] for x in rows], ["srun true", "srun false", "shipyard_capture -f out.txt -- srun true"])
    brief = next(r["run"] for r in self.y.study_plan(self.name)["runs"] if r["run"] and r["run"]["id"] == ids[0])
    self.assertEqual((brief["steps"]["failed"], brief["counts"]), (1, True))  # (it counts all the same)

  def test_late_steps_asked_again_three_times_at_most(self):
    """Slurm's database late (a step still running): asked again at the next polls; not answered: three times in all."""
    self.study("repeats = 1", axes="n = [1]", script=JOB3)
    [a] = self.submit()
    self.go()
    self.end()
    self.sb.wait_for(lambda: self.row(a)["steps"], 30, every=0.1)
    job = self.row(a)["job"]
    f = self.slurm / f"steps_{job}"
    good = f.read_text()
    f.write_text(good.replace("|FAILED|", "|RUNNING|", 1))
    self.y.x("UPDATE runs SET steps=NULL WHERE id=?", (a,))
    m = self.y.machine(self.row(a)["target"])
    self.y.write_steps(a, self.y.ask_steps(m, self.y.slurm_runs([a]))[a], tries=1)
    self.assertEqual((self.steps(a)["late"], self.steps(a)["failed"]), (1, 0))
    self.y.poll_runs(force_study=self.name)
    self.assertEqual(self.steps(a)["late"], 1)  # (not yet: POLL_RUNNING s after)
    f.write_text(good)
    self.y.x("UPDATE runs SET steps=? WHERE id=?", (json.dumps({**self.steps(a), "asked": time.time() - 60}), a))
    self.y.poll_runs(force_study=self.name)
    self.assertNotIn("late", self.steps(a))
    self.assertEqual(self.steps(a)["failed"], 1)
    self.y.x("UPDATE runs SET steps=? WHERE id=?", (json.dumps({**self.steps(a), "late": 1}), a))  # (late again; then not answered)
    for k in (2, 3):
      self.y.x("UPDATE runs SET steps=? WHERE id=?", (json.dumps({**self.steps(a), "asked": time.time() - 60}), a))
      with mock.patch.object(self.y, "ask_steps", return_value=None):
        self.y.poll_runs(force_study=self.name)
      self.assertEqual(self.steps(a).get("late"), 2 if k == 2 else None)
    self.assertEqual(self.steps(a)["failed"], 1)  # (what it had stays)

  def test_at_which_step(self):
    """Running (hold): how many launches when it went in; at which step as squeue -s says, in the poll (no line in its
    history); between two steps, or nothing said: the last stays. One that went in before (no count): counted at its
    first poll, of its job script as submitted."""
    self.study("repeats = 1", axes="n = [1]", script=JOB3)
    (self.slurm / "hold").touch()
    try:
      [a] = self.submit()
      self.go()
      self.sb.wait_for(lambda: self.y.poll_runs(force_study=self.name) or self.state(a) == ["running"], 30, every=0.1)
      self.assertEqual(self.steps(a), {"of": 3, "about": False})
      job, events = self.row(a)["job"], len(self.y.run_history(a))
      now = self.slurm / f"now_{job}.1"
      now.write_text(f"{job}.batch|batch|0:09|fakenode\n{job}.1|false|0:02|fakenode\n")
      self.y.poll_runs(force_study=self.name)
      self.assertEqual(self.steps(a), {"of": 3, "about": False, "n": 2, "what": "false"})
      self.assertEqual(len(self.y.run_history(a)), events)
      brief = next(r["run"] for r in self.y.study_plan(self.name)["runs"] if r["run"])
      self.assertEqual(step_at_text(brief["steps"], brief["state"]), "step 2 of 3")
      now.unlink()  # (between two steps)
      self.y.poll_runs(force_study=self.name)
      self.assertEqual(self.steps(a)["n"], 2)
      (self.slurm / f"now_{job}.2").write_text(f"{job}.2|true|0:01|fakenode\n")
      self.y.poll_runs(force_study=self.name)
      self.assertEqual((self.steps(a)["n"], self.steps(a)["what"]), (3, "true → out.txt"))
      (self.slurm / f"now_{job}.2").unlink()
      self.y.x("UPDATE runs SET steps=NULL WHERE id=?", (a,))  # (went in before)
      self.y.poll_runs(force_study=self.name)
      self.assertEqual(self.steps(a), {"of": 3, "about": False})
    finally:
      (self.slurm / "hold").unlink(missing_ok=True)

  def test_runs_of_before_from_their_files_here(self):
    """No machine asked: what shipyard.capture says; nothing there: none, not looked at again. A run deleted: its steps too.
    One cancelled: the step the cancel cut short (it did not end) did not fail; one that did before, did."""
    self.study("repeats = 1", axes="n = [1, 2, 3]", script=JOB3)
    a = self.sb.add_run(self.y, self.name, "n=1", "completed", started=1000)
    b = self.sb.add_run(self.y, self.name, "n=2", "failed")
    c = self.sb.add_run(self.y, self.name, "n=3", "cancelled", started=1000)
    s = self.y.study(self.name)
    for r, caps in ((a, "start\t1.1\t0.5\tb\tt\tperl\to.txt\nend\t1.1\t3.0\t0\nstart\t1.2\t3.1\tb\tt\tperl\tp.txt\nend\t1.2\t9.0\t134\n"),
                    (c, "start\t1.1\t0.5\tb\tt\tperl\to.txt\nend\t1.1\t3.0\t1\nstart\t1.2\t3.1\tb\tt\tperl\tp.txt\n")):
      d = self.y.local_run_dir(s, self.row(r))
      d.mkdir(parents=True, exist_ok=True)
      (d / "job.sh").write_text(HEAD + "shipyard_capture -f o.txt -- srun ./x\nshipyard_capture -f p.txt -- srun ./y\n")
      (d / "shipyard.capture").write_text(caps)
    with mock.patch.object(self.y, "ask_steps", side_effect=AssertionError("a machine asked")):
      self.y.poll_runs()
    self.assertEqual(self.steps(a), {"n": 2, "failed": 1, "from": "captures", "v": 3, "ids": ["2"], "first": ["step 2 (y): exit 134"]})
    self.assertEqual([x["line"] for x in self.y.run_steps(a)], [6, 7])
    self.assertEqual(self.steps(b), {"n": 0, "failed": 0, "from": "none", "v": 3})
    self.assertEqual(self.steps(c), {"n": 2, "failed": 1, "from": "captures", "v": 3, "ids": ["1"], "first": ["step 1 (x): exit 1"]})
    self.y.x("DELETE FROM runs WHERE id=?", (a,))
    self.assertEqual(self.y.q("SELECT * FROM run_steps WHERE run=?", (a,)), [])


if __name__ == "__main__":
  unittest.main()
