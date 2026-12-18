"""Job steps as Slurm numbers them (runs/steps.py), on the shapes of real runs (rebuilt here, their paths and hosts not
kept): 435 (jureca: Slurm's clock some 20 s after the node's, every capture went one step late by time; 6 of its 12 steps
failed, and the batch step), 334 (93 steps, its last terminated: 10 captures had become steps of their own), 433 (28
steps: 12 of its job script, 16 its program starts itself), 330 (captures only: as before). Their kept runs worked out
again of what is kept (run_steps, the captures in the run's folder), no machine asked; one whose captures are not here
now left as it is. A run some of whose steps failed, not all: 'partially completed', half red, half green (the CLI's too)."""

import argparse
import json
import unittest
from unittest import mock

from tests.unit.test_submitting import SubmitCase

import io

from shipyard.cli.study import cmd_study_history
from shipyard.cli.text import print_runs, run_text
from shipyard.runs.steps import launches, mixed_steps, steps_counts, steps_of, steps_text

HEAD = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:30:00\nsource /x/env.sh\nset +e\n"
PROGS = ["dirac", "dirac_schur", "sendrecv", "sendrecv_2d", "dynamic_mf", "static_mf"]
T0 = 1000.0  # (the script's start, runs.started)


def job(blocks: list[tuple[str, list[str]]]) -> str:
  """A job script as shipyard writes it out: per block a cd, then its programs, each captured around srun bash -c."""
  out = HEAD
  for d, progs in blocks:
    out += f"\n# {d}\ncd /scratch/runs/1/{d}\n\n"
    for p in progs:
      out += (f"shipyard_capture -f {p}.log -t -- srun bash -c 'export CUDA_VISIBLE_DEVICES=$SLURM_LOCALID; exec \"$@\"' -- "
              f"/scratch/build/bench/{p} \\\n  --nx 64 --nt 128 \\\n  --rx 1 --rt 2\n\n")
  return out


def captures(files: list[str], times: list[tuple[float, float, int | None]]) -> list[dict]:
  return [{"id": f"7.{i + 1}", "file": f, "start": a, "end": b, "exit": x} for i, (f, (a, b, x)) in enumerate(zip(files, times))]


def capture_text(caps: list[dict]) -> str:
  return "".join(f"start\t{c['id']}\t{c['start']:.3f}\tb\tt\tnoperl\t{c['file']}\n" + (f"end\t{c['id']}\t{c['end']:.3f}\t{c['exit']}\n" if c["end"] is not None else "")
                 for c in caps)


def slurm(rows: list[tuple], name="bash") -> list[dict]:
  """sacct_steps of (id, state, exit, start, end[, name]) (times from T0)."""
  return [{"job_step": str(r[0]), "state": r[1], "exit": r[2], "started": T0 + r[3] if r[0] != "batch" else T0, "finished": T0 + r[4],
           "nodes": 1, "tasks": 4 if r[0] != "batch" else 1, "name": r[5] if len(r) > 5 else "batch" if r[0] == "batch" else name, "submit": None} for r in rows]


# 435: two blocks of six; the node's times (captures) and Slurm's (some 19 s later)
B435 = [("k=strong", PROGS), ("k=weak", PROGS)]
F435 = [f"{d}/{p}.log" for d, ps in B435 for p in ps]
C435 = [(1.941, 34.755, 0), (34.796, 54.879, 0), (54.922, 80.346, 0), (80.388, 97.610, 134), (97.653, 316.632, 134), (316.693, 481.443, 134),
        (481.555, 516.715, 0), (516.760, 536.861, 0), (537.122, 563.014, 0), (563.057, 579.344, 134), (579.385, 624.732, 134), (624.780, 669.317, 134)]
S435 = [(0, "COMPLETED", "0:0", 21, 53), (1, "COMPLETED", "0:0", 54, 74), (2, "COMPLETED", "0:0", 74, 99), (3, "FAILED", "255:0", 99, 116),
        (4, "FAILED", "255:0", 116, 335), (5, "FAILED", "255:0", 335, 500), (6, "COMPLETED", "0:0", 503, 535), (7, "COMPLETED", "0:0", 536, 556),
        (8, "COMPLETED", "0:0", 556, 582), (9, "FAILED", "255:0", 582, 598), (10, "FAILED", "255:0", 598, 643), (11, "FAILED", "255:0", 644, 688),
        ("batch", "FAILED", "134:0", 0, 688)]

# 433: as 435's job script; 16 more steps its program starts itself (slurp), two steps aborted (CANCELLED 0:6)
SLURP = {5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 19, 20, 24}
C433 = [(0.170, 29.978, 0), (30.026, 44.667, 0), (44.712, 65.750, 0), (65.795, 85.376, 134), (85.417, 359.567, 0), (359.615, 575.355, 0),
        (575.416, 602.086, 0), (602.138, 616.272, 0), (616.323, 637.385, 0), (637.434, 656.760, 134), (656.804, 712.183, 0), (712.233, 761.161, 0)]


def s433() -> list[tuple]:
  out, ci = [], 0
  for k in range(28):
    if k in SLURP:
      out.append((k, "COMPLETED", "0:0", 96 + 10 * k, 99 + 10 * k, "slurp"))
    else:
      a, b, x = C433[ci]
      out.append((k, "CANCELLED" if x else "COMPLETED", "0:6" if x else "0:0", round(a) + 2, round(b) + 2))
      ci += 1
  return out


# 334: three codes of 31 sizes each, every file named the same in its own directory; the third code's from its second
# size on every other one aborted, its last nine all, the very last terminated (the job out of time: 143)
B334 = [(f"code={c}_L={L}", ["out"]) for c in ("a", "b", "c") for L in range(4, 66, 2)]
F334 = [f"{d}/out.log" for d, _ in B334]
BAD334 = {k for k in range(63, 84, 2)} | set(range(85, 93))


def c334() -> list[tuple]:
  return [(12.0 * k + 1, 12.0 * k + 11, (143 if k == 92 else 134) if k in BAD334 else 0) for k in range(93)]


def s334() -> list[tuple]:
  return [(k, "FAILED" if k in BAD334 else "COMPLETED", "255:0" if k in BAD334 else "0:0", 12 * k + 21, 12 * k + 31) for k in range(93)] + [("batch", "FAILED", "143:0", 0, 1140)]


class RealShapesTest(unittest.TestCase):
  def test_435_by_order_not_by_time(self):
    """Each capture to its step by order: step 2 (COMPLETED 0:0) keeps its own file and did not fail; Slurm's numbers;
    the batch step apart: '6 of 12 steps failed + batch: 3, 4, 5, 9, 10, 11'."""
    ls = launches(job(B435))[0]
    rows = steps_of(ls, slurm(S435), captures(F435, C435), T0, completed=False)
    self.assertEqual([(x["job_step"], x["file"]) for x in rows], [*((str(k), F435[k]) for k in range(12)), ("batch", None)])
    self.assertEqual([x["failed"] for x in rows if x["counts"]], [k in (3, 4, 5, 9, 10, 11) for k in range(12)])
    self.assertEqual(rows[2]["exit"], "0:0")
    self.assertEqual(rows[3]["exit"], "255:0")  # (Slurm's, not its capture's 134)
    self.assertEqual([x["line"] for x in rows[:2]], [ls[0]["line"], ls[1]["line"]])
    self.assertEqual(rows[3]["what"], "sendrecv_2d in k=strong")
    c = steps_counts(rows, ["slurm", "captures"])
    self.assertEqual({k: c[k] for k in ("n", "failed", "batch", "ids")}, {"n": 12, "failed": 6, "batch": "exit 134", "ids": ["3", "4", "5", "9", "10", "11"]})
    self.assertEqual(c["first"][0], "step 3 (sendrecv_2d in k=strong): exit 255")
    self.assertEqual(steps_text(c, "failed"), "6 of 12 steps failed + batch")

  def test_433_steps_its_program_starts(self):
    """28 steps counted as Slurm counts them; the captures to the steps of its job script's lines, by order (step 17 the
    sixth); those of its program without a line or a file."""
    ls = launches(job(B435))[0]
    rows = steps_of(ls, slurm(s433()), captures(F435, C433), T0, completed=True)
    self.assertEqual(len(rows), 28)
    mine = [x for x in rows if x["file"]]
    self.assertEqual([x["job_step"] for x in mine], [str(k) for k in range(28) if k not in SLURP])
    self.assertEqual([x["file"] for x in mine], F435)
    self.assertEqual(rows[17]["file"], F435[5])
    self.assertTrue(all(x["line"] is None and x["what"] == "slurp" for x in rows if int(x["job_step"]) in SLURP))
    self.assertEqual(steps_counts(rows, ["slurm", "captures"])["n"], 28)

  def test_433_aborted_steps_failed(self):
    """Its two steps CANCELLED 0:6 (aborted) in a run that completed: failed, '2 of 28 steps failed' (it said none); in a run
    the user cancelled, its cancelled steps are not counted."""
    ls = launches(job(B435))[0]
    rows = steps_of(ls, slurm(s433()), captures(F435, C433), T0, completed=True)
    self.assertEqual([(x["job_step"], x["state"], x["exit"]) for x in rows if x["failed"]], [("3", "CANCELLED", "0:6"), ("25", "CANCELLED", "0:6")])
    c = steps_counts(rows, ["slurm", "captures"])
    self.assertEqual({k: c[k] for k in ("n", "failed", "ids")}, {"n": 28, "failed": 2, "ids": ["3", "25"]})
    self.assertEqual(c["first"], ["step 3 (sendrecv_2d in k=strong): cancelled", "step 25 (sendrecv_2d in k=weak): cancelled"])
    self.assertEqual(steps_text(c, "completed"), "2 of 28 steps failed")
    rows = steps_of(ls, slurm(s433()), captures(F435, C433), T0, completed=True, cancelled=True)
    self.assertEqual(steps_counts(rows, ["slurm", "captures"])["failed"], 0)

  def test_334_the_same_file_in_each_directory(self):
    """93 steps, 93 captures of files named alike: each to its own; 19 failed and the batch (it was 24 of 103)."""
    ls = launches(job(B334))[0]
    rows = steps_of(ls, slurm(s334()), captures(F334, c334()), T0, completed=False)
    self.assertEqual([x["file"] for x in rows if x["counts"]], F334)
    c = steps_counts(rows, ["slurm", "captures"])
    self.assertEqual((c["n"], c["failed"], c["batch"], c["ids"][:3]), (93, 19, "exit 143", ["63", "65", "67"]))
    self.assertEqual(steps_text(c, "failed"), "19 of 93 steps failed + batch")

  def test_330_steps_of_its_program_between(self):
    """330 as it is kept: 93 lines (334's script), 107 Slurm steps, 14 of them its program's own (slurp) among the third
    code's: each step of a line its own line and capture, in order, not by its id (step 89 went to line 89, four sizes
    on: its last four steps got no line and no file, their captures in no step)."""
    slurp = set(range(85, 89)) | set(range(91, 98)) | set(range(100, 103))
    ls = launches(job(B334))[0]
    ss, ci = [], 0
    for k in range(107):
      ss.append((k, "COMPLETED", "0:0", 10 * k + 20, 10 * k + 29, "slurp") if k in slurp else (k, "CANCELLED" if ci in BAD334 else "COMPLETED", "0:6" if ci in BAD334 else "0:0", 10 * k + 20, 10 * k + 29))
      ci += k not in slurp
    rows = steps_of(ls, slurm(ss), captures(F334, c334()), T0, completed=True)
    mine = [x for x in rows if x["job_step"] is not None and int(x["job_step"]) not in slurp]
    self.assertEqual([x["file"] for x in mine], F334)
    self.assertEqual([x["line"] for x in mine], [x["line"] for x in ls])
    self.assertTrue(all(x["counts"] for x in rows))  # (no capture in no step)
    self.assertEqual(rows[89]["what"], "out in code=c_L=50")

  def test_330_captures_only(self):
    """No Slurm steps (beverin's mpirun): its captures are its steps, numbered from 1, as before."""
    ls = launches(job(B334))[0]
    rows = steps_of(ls, None, captures(F334, c334()), T0, completed=True)
    c = steps_counts(rows, ["captures"])
    self.assertEqual((c["n"], c["failed"], c["ids"][:2], "batch" in c), (93, 19, ["64", "66"], False))
    self.assertEqual(c["first"][0], "step 64 (out in code=c_L=6): exit 134")

  def test_no_script_known(self):
    """Its job script not known: the k-th capture to the k-th step."""
    rows = steps_of([], slurm(S435), captures(F435, C435), T0, completed=False)
    self.assertEqual([x["file"] for x in rows if x["counts"]], F435)


class MixedTest(unittest.TestCase):
  """Some of its steps failed, not all: 'partially completed', half red, half green, its state as Slurm says it beside it;
  all failed: red."""

  def counts(self, blocks, said, files, caps, completed, **kw):
    return steps_counts(steps_of(launches(job(blocks))[0], said and slurm(said), captures(files, caps), T0, completed=completed, **kw),
                        ["slurm", "captures"] if said else ["captures"])

  def test_real_shapes(self):
    """435 (failed, 6 of 12 and the batch), 334 (failed, 19 of 93), 433 (completed, 2 of 28), 330 (completed, its captures
    only): mixed; 433's steps of a run the user cancelled (none failed), a run of one step that failed: not."""
    a435, a334 = self.counts(B435, S435, F435, C435, False), self.counts(B334, s334(), F334, c334(), False)
    a433, a330 = self.counts(B435, s433(), F435, C433, True), self.counts(B334, None, F334, c334(), True)
    self.assertEqual([mixed_steps(a435, "failed"), mixed_steps(a334, "failed"), mixed_steps(a433, "completed"), mixed_steps(a330, "completed")], [True] * 4)
    cut = self.counts(B435, s433(), F435, C433, True, cancelled=True)
    self.assertEqual([mixed_steps(cut, "cancelled"), mixed_steps(a433, "cancelled"), mixed_steps(a435, "running")], [False, False, False])
    self.assertEqual([mixed_steps({"n": 1, "failed": 1}, "failed"), mixed_steps({"n": 3, "failed": 3}, "failed"),
                      mixed_steps({"n": 3, "failed": 0}, "completed"), mixed_steps(None, "completed"), mixed_steps({"of": 12, "n": 4}, "running")],
                     [False, False, False, False, False])

  def test_the_cli_says_partially_completed(self):
    """shipyard study status: 433's (completed, 2 of 28) and 435's (failed, exit 134, 6 of 12 and the batch) 'partially
    completed', 'partially' red, 'completed' green, the rest in its state's colour; a completed run without failed steps
    green, one all of whose failed red, as before. Not a terminal: the words alone."""
    e435 = "aborted (exit 134): [KMem] Allocation failed (in k=strong/sendrecv_2d.log)"
    runs = [{"target": "m", "slug": f"n={i}", "rep": 1, "run": {"id": i, "state": st, "steps": steps, "current": "yes", "exit_code": ex, "error": err}}
            for i, (st, ex, err, steps) in enumerate([("completed", "0:0", None, self.counts(B435, s433(), F435, C433, True)),
                                                      ("completed", "0:0", None, {"n": 3, "failed": 0}),
                                                      ("failed", "1:0", "exit 1", {"n": 2, "failed": 2, "from": "slurm"}),
                                                      ("failed", "134:0", e435, self.counts(B435, S435, F435, C435, False))])]
    self.assertEqual([run_text(r["run"]) for r in runs], ["partially completed (completed · 2 of 28 steps failed)", "completed",
                                                          "failed (exit 1) (2 of 2 steps failed)",
                                                          "partially completed (failed, exit 134 · 6 of 12 steps failed + batch)"])
    out = io.StringIO()
    out.isatty = lambda: True
    with mock.patch("sys.stdout", out):
      print_runs(runs, None)
    lines = out.getvalue().splitlines()[1:]
    self.assertEqual(lines[0].split(None, 1)[1], "\033[31mpartially\033[0m \033[32mcompleted\033[0m\033[32m (completed · 2 of 28 steps failed)\033[0m")
    self.assertEqual([x.split("\033[")[1].split("m")[0] for x in lines[1:3]], ["32", "31"])
    self.assertEqual(lines[3].split(None, 1)[1], "\033[31mpartially\033[0m \033[32mcompleted\033[0m\033[31m (failed, exit 134 · 6 of 12 steps failed + batch)\033[0m")
    self.assertNotIn("33m", out.getvalue())  # (no yellow)
    out = io.StringIO()
    with mock.patch("sys.stdout", out):
      print_runs(runs, None)
    self.assertIn("n=3                            partially completed (failed, exit 134 · 6 of 12 steps failed + batch)\n", out.getvalue())


class KeptAgainTest(SubmitCase):
  """Runs kept by a shipyard of before, their steps worked out again (the poller, idle): of run_steps as it kept them
  (with a capture's exit over Slurm's 0:0, captures as steps of their own), and their files here."""

  def kept(self, slug, state, blocks, files, caps, said, old_rows, old_steps):
    rid = self.sb.add_run(self.y, self.name, slug, state, started=T0, job="16020484_0")
    d = self.y.local_run_dir(self.y.study(self.name), self.row(rid))
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.sh").write_text(job(blocks))
    (d / "shipyard.capture").write_text(capture_text(captures(files, caps)))
    self.y.x("UPDATE runs SET steps=? WHERE id=?", (json.dumps(old_steps), rid))
    for n, x in enumerate(old_rows):
      self.y.x("INSERT INTO run_steps (run, n, job_step, line, what, file, state, exit, started, finished, nodes, tasks, failed, counts) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (rid, n + 1, *x))
    return rid, d

  def old(self, said, files, caps, moved):
    """run_steps as a shipyard of before kept them: Slurm's steps each with the file of the capture after its own (moved:
    the captures it made steps of their own, before step k), a capture's exit over Slurm's 0:0."""
    out, cs = [], captures(files, caps)
    for s in said:
      k = s["job_step"]
      if k != "batch" and int(k) in moved:
        c = cs[int(k)]
        out.append((None, 101, "x", c["file"], "COMPLETED" if c["exit"] == 0 else "FAILED", str(c["exit"]), T0 + c["start"], T0 + c["end"], None, None, int(c["exit"] != 0), 1))
      c = cs[int(k) + 1] if k != "batch" and int(k) + 1 < len(cs) else None
      ex = str(c["exit"]) if c and c["exit"] and s["exit"] == "0:0" else s["exit"]
      out.append((k, None, s["name"], c and c["file"], s["state"], ex, s["started"], s["finished"], s["nodes"], s["tasks"],
                  int(s["state"] != "COMPLETED" or ex not in ("0:0",)), int(k != "batch")))
    return out

  def steps(self, rid):
    return json.loads(self.row(rid)["steps"])

  def test_435_334_433_worked_out_again(self):
    self.study("repeats = 1", axes="n = [1, 2, 3, 4, 5]")
    s435, s3, s4 = slurm(S435), slurm(s334()), slurm(s433())
    a, _ = self.kept("n=1", "failed", B435, F435, C435, s435, self.old(s435, F435, C435, {0, 6}),
                     {"of": 12, "about": False, "n": 14, "failed": 8, "from": "slurm+captures", "first": ["step 4 (bash): exit 134"]})
    b, _ = self.kept("n=2", "failed", B334, F334, c334(), s3, self.old(s3, F334, c334(), {0, 1, 29, 30, 62, 63, 64, 65, 82, 87}),
                     {"of": 93, "about": False, "n": 103, "failed": 24, "from": "slurm+captures"})
    c, _ = self.kept("n=3", "completed", B435, F435, C433, s4, self.old(s4, F435, C433, set()),
                     {"of": 12, "about": False, "n": 28, "failed": 0, "from": "slurm+captures", "v": 2})  # (as 254 worked it out)
    gone, d = self.kept("n=4", "failed", B435, F435, C435, s435, self.old(s435, F435, C435, {0, 6}),
                        {"of": 12, "about": False, "n": 14, "failed": 8, "from": "slurm+captures"})
    (d / "shipyard.capture").unlink()  # (its captures read then, not here now: left as it is)
    cut, _ = self.kept("n=5", "cancelled", B435, F435, C433, s4, self.old(s4, F435, C433, set()),
                       {"of": 12, "about": False, "n": 28, "failed": 0, "from": "slurm+captures", "v": 2})  # (433's steps, the run cancelled by the user)
    self.assertEqual(steps_text(self.steps(a), "failed"), "8 of 14 steps failed")
    with mock.patch.object(self.y, "ask_steps", side_effect=AssertionError("a machine asked")):
      self.y.poll_runs()
    self.assertEqual(self.steps(a), {"of": 12, "about": False, "n": 12, "failed": 6, "from": "slurm+captures", "v": 3, "batch": "exit 134",
                                     "ids": ["3", "4", "5", "9", "10", "11"], "first": [
                                       "step 3 (sendrecv_2d in k=strong): exit 255", "step 4 (dynamic_mf in k=strong): exit 255",
                                       "step 5 (static_mf in k=strong): exit 255", "step 9 (sendrecv_2d in k=weak): exit 255",
                                       "step 10 (dynamic_mf in k=weak): exit 255"]})
    self.assertEqual(steps_text(self.steps(a), "failed"), "6 of 12 steps failed + batch")
    rows = self.y.run_steps(a)
    self.assertEqual([(x["job_step"], x["file"], x["exit"], x["failed"]) for x in rows[2:4]], [("2", F435[2], "0:0", 0), ("3", F435[3], "255:0", 1)])
    self.assertEqual((rows[-1]["job_step"], rows[-1]["counts"], len(rows)), ("batch", 0, 13))
    self.assertEqual({k: self.steps(b)[k] for k in ("n", "failed", "batch")}, {"n": 93, "failed": 19, "batch": "exit 143"})
    self.assertEqual({k: self.steps(c)[k] for k in ("n", "failed", "ids", "v")}, {"n": 28, "failed": 2, "ids": ["3", "25"], "v": 3})
    self.assertEqual(steps_text(self.steps(c), "completed"), "2 of 28 steps failed")
    self.assertEqual({k: self.steps(cut)[k] for k in ("n", "failed", "v")}, {"n": 28, "failed": 0, "v": 3})
    self.assertEqual([x["job_step"] for x in self.y.run_steps(c) if x["failed"]], ["3", "25"])
    self.assertEqual([x["file"] for x in self.y.run_steps(c) if x["file"]], F435)
    self.assertEqual(self.steps(gone)["n"], 14)  # (as it was)
    self.assertNotIn("v", self.steps(gone))
    self.assertEqual(len(self.y.run_steps(gone)), 15)
    errs = self.y.run_failures(a)  # (its red block: the failed steps by Slurm's numbers, the batch apart)
    self.assertEqual([(x["job_step"], x["counts"]) for x in errs["steps"]], [("3", True), ("4", True), ("5", True), ("9", True), ("10", True), ("11", True), ("batch", False)])
    self.assertEqual(errs["not_launched"], 0)


if __name__ == "__main__":
  unittest.main()


class PartiallyCompletedTest(SubmitCase):
  """A run some of whose steps failed, not all: only its word and look change; what it counts as stays its state as Slurm
  says it (counts, to run, results.csv's state); shipyard study history says 'partially completed (completed)' at its end."""

  def test_it_counts_as_its_state_and_its_history_says_it(self):
    self.study("repeats = 1", axes="n = [1, 2, 3]")
    a = self.sb.add_run(self.y, self.name, "n=1", "completed", exit_code="0:0", steps=json.dumps({"of": 12, "n": 28, "failed": 2, "from": "slurm+captures", "v": 3, "ids": ["3", "25"]}))
    b = self.sb.add_run(self.y, self.name, "n=2", "failed", exit_code="134:0", error="aborted (exit 134): [KMem] Allocation failed",
                        steps=json.dumps({"of": 12, "n": 12, "failed": 6, "from": "slurm+captures", "v": 3, "batch": "exit 134", "ids": ["3", "4", "5", "9", "10", "11"]}))
    plan = self.y.study_plan(self.name)
    self.assertEqual(plan["counts"], {"completed": 1, "failed": 1, "new": 2})  # (n=2: a failed run, to run as ever)
    self.assertEqual({r["slug"]: r["run"]["state"] for r in plan["runs"] if r["run"]}, {"n=1": "completed", "n=2": "failed"})
    self.assertEqual({r["slug"]: r["run"]["counts"] for r in plan["runs"] if r["run"]}, {"n=1": True, "n=2": False})
    self.y.write_results(self.y.study(self.name), again=True)
    csv = (self.y.study(self.name).results_dir / "results.csv").read_text()
    self.assertIn(",completed,", csv)
    self.assertNotIn("partially", csv)
    for rid, end in ((a, "partially completed (completed)"), (b, "partially completed (failed)")):
      out = io.StringIO()
      with mock.patch("sys.stdout", out):
        cmd_study_history(self.y, argparse.Namespace(study=self.name, point=str(rid), target=None, rep=None))
      self.assertTrue(out.getvalue().rstrip().endswith(f"  {end}"), out.getvalue())
      self.assertEqual(out.getvalue().count("partially completed"), 1)
