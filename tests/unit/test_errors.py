"""A run's errors (studies/errors.py): of pieces of real files (a terminated run whose only lines with WARNING are no errors,
an assertion of 16 ranks in many files, a GPU's memory fault, a library not found without perl, a Traceback, prterun),
each message once (the same but for numbers, nodes, tasks, points), its lines to a blank one, a warning or srun's own;
under each failed step those of its file, the program's first; limits (100 entries, 8 kB, 40 lines; a file of 100 MB
not read whole); the reason in one line (the first error of the first failed step). The slice of a file around a byte
(browse.py: here, and on the machine by head | wc -l), the run's errors through the Yard, Ask Slurm, the CLI."""

import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.test_steps import HEAD, JOB3
from tests.unit.test_submitting import SubmitCase

from shipyard.runs.browse import Browsing
from shipyard.studies import failure_reason, run_errors
from shipyard.studies.errors import exit_how, is_error, same_key, step_how

# run 338: terminated; WARNING lines of Kokkos and KTune, then what Slurm says
R338 = """\
2.968 err| Kokkos::OpenMP::initialize WARNING: OMP_PROC_BIND environment variable not set
2.968 err|
2.968 err| MPI detected: For OpenMP binding to work as intended, MPI ranks must be bound to exclusive CPU sets.
2.968 err|
4.016 out| KTune: [WARNING] Could not read cache file /scratch/studies/1/shared/b508/ktune_cache.dat
4.016 out| KTune: [WARNING] All kernels will be retuned.
4.100 out| Iteration 1: 812.4 GFlop/s
50.369 err| [2026-12-16T21:56:06.128] error: *** STEP 810145.0 ON nid002408 CANCELLED AT 2026-12-16T21:56:06 DUE TO TASK FAILURE ***
50.543 err| srun: error: nid002408: tasks 0-3: Terminated
50.549 err| srun: error: nid002410: tasks 4-7: Terminated
50.551 err| srun: Force Terminated StepId=810145.0
"""
# run 331: 4 ranks fail the same assertion, then srun
R331 = "".join(f"2011.513 err| Benchmark_wilson: /envs/gpu+mi300=v12/Grid/cartesian/Cartesian_red_black.h:214: void Grid::Init(int): "
               f"Assertion `(_rdimensions[d] & 0x1) == 0' failed.\n" for _ in range(4)) + """\
2013.265 err| srun: error: nid002698: tasks 12-15: Aborted (core dumped)
2013.265 err| srun: Terminating StepId=809913.69
2013.322 err| srun: error: nid002696: tasks 8-9,11: Aborted (core dumped)
2013.514 err| srun: error: nid002676: task 2: Aborted (core dumped)
"""
# runs 323, 308: the GPU's memory
R323 = """\
395.700 out| Dslash 1 of 10
395.750 err| Memory access fault by GPU node-5 (Agent handle: 0x179f73e0) on address (nil)(may not be exact address). Reason: DRAM ECC failure.
395.761 err| Memory access fault by GPU node-4 (Agent handle: 0x367d35e0) on address (nil)(may not be exact address). Reason: DRAM ECC failure.
395.809 err| GPU core dump failed
398.978 err| srun: error: nid002424: tasks 0-1: Bus error (core dumped)
"""
# run 251: no perl on the node, plain
R251 = """\
/p/scratch/snapshots/b495/prefix/bin/dslash_test: error while loading shared libraries: libquda_test.so: cannot open shared object file: No such file or directory
srun: error: jrc0277: task 0: Exited with exit code 127
"""
TRACEBACK = """\
starting
Traceback (most recent call last):
  File "/x/run.py", line 12, in <module>
    main()
  File "/x/run.py", line 9, in main
    raise ValueError("no such lattice: 7")
ValueError: no such lattice: 7
done with 0 errors
"""
PRTERUN = """\
--------------------------------------------------------------------------
prterun noticed that process rank 3 with PID 0 on node nid001 exited on signal 11 (Segmentation fault).
--------------------------------------------------------------------------
"""


def cap(i, f, start, end, ex, perl="perl"):
  return f"start\t1.{i}\t{start}\tb\tt\t{perl}\t{f}\nend\t1.{i}\t{end}\t{ex}\n"


class Case(unittest.TestCase):
  def setUp(self):
    self.t = tempfile.TemporaryDirectory()
    self.d = Path(self.t.name)
    self.addCleanup(self.t.cleanup)

  def put(self, name, text):
    f = self.d / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text) if isinstance(text, str) else f.write_bytes(text)
    return f

  def caps(self, *cs):
    self.put("shipyard.capture", "".join(cs))
    from shipyard.capture import parse_captures
    return parse_captures((self.d / "shipyard.capture").read_text())


class LinesTest(unittest.TestCase):
  def test_what_is_an_error(self):
    for t in ("Error: early", "srun: error: nid001: task 0: Aborted (core dumped)", "terminate called after throwing an instance of 'x'",
              "*** Process received signal ***", "slurmstepd: error: *** JOB 12 ON nid1 CANCELLED AT 2026 DUE TO TIME LIMIT ***",
              "ERROR WARNING: both", "[shipyard] run environment: X is not set (requires_run_env)", "Memory access fault by GPU node-5",
              "prterun noticed that process rank 3 exited on signal 11", "Segmentation fault (core dumped)"):
      self.assertTrue(is_error(t), t)
    for t in ("KTune: [WARNING] Could not read cache file x", "Kokkos::OpenMP::initialize WARNING: OMP_PROC_BIND not set",
              "srun: Terminating StepId=1.2", "srun: Force Terminated StepId=1.2", "srun: Job step aborted: Waiting up to 32 seconds",
              "done with 0 errors", "no errors found", "*** HIP BACKEND ***", "shipyard: output file x: not there", "Iteration 1: 812.4 GFlop/s"):
      self.assertFalse(is_error(t), t)

  def test_exits_in_words(self):
    """A signal's exit (128 + it) in words; 255 (srun's own when its tasks failed, Slurm's exit of 435's steps) no signal."""
    self.assertEqual([step_how({"state": "FAILED", "exit": e}) for e in ("255:0", "134:0", "137", "1:0", "0:9")],
                     ["exit 255", "exit 134 (aborted)", "exit 137 (killed)", "exit 1", "killed"])
    self.assertEqual([exit_how(e) for e in ("255:0", "134:0")], ["exit 255", "aborted (exit 134)"])

  def test_the_same_but_for_numbers_nodes_tasks_points(self):
    self.assertEqual(same_key("srun: error: nid002698: tasks 12-15: Aborted"), same_key("srun: error: nid002676: task 2: Aborted"))
    self.assertEqual(same_key("open code=grid_L=24_P=2/out at 0x7f12"), same_key("open code=kronos_L=6_P=2/out at 0x0"))
    self.assertNotEqual(same_key("Assertion `a' failed"), same_key("Assertion `b' failed"))


class ErrorsTest(Case):
  def test_338_not_the_warning(self):
    f = "nodes=1x1x2x2_kind=strong/WilsonDirac.strong.log"
    self.put(f, R338)
    x = run_errors(self.d, "15:0", [], self.caps(cap(1, f, 0.2, 50.6, 143)))
    self.assertEqual([e["text"] for e in x["errors"]], [
      "[2026-12-16T21:56:06.128] error: *** STEP 810145.0 ON nid002408 CANCELLED AT 2026-12-16T21:56:06 DUE TO TASK FAILURE ***",
      "srun: error: nid002408: tasks 0-3: Terminated"])
    self.assertEqual([(e["line"], e["n"], e["kind"], e["stream"]) for e in x["errors"]], [(8, 1, "slurm", "err"), (9, 2, "slurm", "err")])
    self.assertEqual(x["how"], "exit 15")
    self.assertEqual([(s["n"], s["how"], [e[0] for e in s["errors"]]) for s in x["steps"]], [(1, "exit 143 (terminated)", [0, 1])])
    self.assertNotIn("KTune", failure_reason(self.d, "15:0"))

  def test_331_one_assertion_in_many_files(self):
    caps = []
    for i, p in enumerate(("grid_L=6_P=2", "grid_L=10_P=2", "grid_L=14_P=2")):
      self.put(f"code={p}/WilsonDirac.out", "2011.4 out| Grid : Message : starting\n" + R331)
      caps.append(cap(i, f"code={p}/WilsonDirac.out", 10 * i, 10 * i + 5, 1))
    self.put("code=quda_L=4_P=2/WilsonDirac.out", "1.0 out| fine\n")
    x = run_errors(self.d, "1:0", [], self.caps(*caps, cap(9, "code=quda_L=4_P=2/WilsonDirac.out", 40, 41, 0)))
    first = x["errors"][0]
    self.assertTrue(first["text"].startswith("Benchmark_wilson: ") and first["text"].endswith("failed."), first["text"])
    self.assertEqual((first["file"], first["line"], first["n"], first["files"], len(first["places"])), ("code=grid_L=6_P=2/WilsonDirac.out", 2, 12, 3, 12))
    self.assertEqual(len(x["errors"]), 2, [e["text"] for e in x["errors"]])  # (srun's three lines one entry)
    self.assertEqual(x["errors"][1]["n"], 9)
    self.assertEqual([s["what"] for s in x["steps"]], ["WilsonDirac.out"] * 3)
    self.assertEqual([s["errors"] for s in x["steps"]][1], [[0, 2, len("2011.4 out| Grid : Message : starting\n")], [1, 6, x["steps"][1]["errors"][1][2]]])
    self.assertEqual(failure_reason(self.d, "1:0"), "exit 1: " + first["text"] + " (in code=grid_L=6_P=2/WilsonDirac.out)")

  def test_the_programs_own_message_first(self):
    f = "o.txt"
    self.put(f, "1.0 err| srun: error: nid1: task 0: Exited with exit code 2\n1.1 err| error: no input deck\n")
    x = run_errors(self.d, "2", [{"n": 4, "what": "solver", "file": f, "state": "FAILED", "exit": "2:0", "failed": True, "job_step": "3"}], [])
    self.assertEqual([x["errors"][i]["kind"] for i, *_ in x["steps"][0]["errors"]], ["program", "slurm"])
    self.assertEqual((x["steps"][0]["n"], x["steps"][0]["how"]), (4, "exit 2"))

  def test_323_the_gpus_memory(self):
    self.put("code=kronos_L=54_P=2/WilsonDirac.out", R323)
    x = run_errors(self.d, "15:0", [], self.caps(cap(1, "code=kronos_L=54_P=2/WilsonDirac.out", 384, 399, 143)))
    self.assertEqual([(e["n"], e["text"][:28]) for e in x["errors"]], [(2, "Memory access fault by GPU n"), (1, "GPU core dump failed"),
                                                                       (1, "srun: error: nid002424: task")])
    self.assertEqual(failure_reason(self.d, "15:0")[:60], "exit 15: Memory access fault by GPU node-5 (Agent handle: 0x")

  def test_251_plain_without_perl(self):
    self.put("code=quda_L=4_P=1/WilsonDirac.out", R251)
    self.caps(cap(1, "code=quda_L=4_P=1/WilsonDirac.out", 514.8, 515.9, 127, "noperl"))
    self.assertEqual(failure_reason(self.d, "127:0"), "exit 127: /p/scratch/snapshots/b495/prefix/bin/dslash_test: error while loading shared "
                     "libraries: libquda_test.so: cannot open shared object file: No such file or directory (in code=quda_L=4_P=1/WilsonDirac.out)")

  def test_traceback_to_its_last_line_prterun(self):
    self.put("stderr", TRACEBACK + "\n" + PRTERUN)
    x = run_errors(self.d, "1", [], [])
    self.assertEqual([e["text"].splitlines()[-1] for e in x["errors"]], ["ValueError: no such lattice: 7", PRTERUN.splitlines()[1]])
    self.assertEqual((x["errors"][0]["line"], x["errors"][0]["stream"], len(x["errors"][0]["text"].splitlines())), (2, "err", 6))
    self.assertEqual(x["steps"], [])
    self.assertEqual(failure_reason(self.d, "1"), "exit 1: prterun noticed that process rank 3 with PID 0 on node nid001 exited on signal 11 "
                     "(Segmentation fault).")  # (no failed step: as before, the last one)

  def test_a_message_to_a_blank_line_a_warning_another_stream(self):
    self.put("stderr", "Error in setup:\n  the lattice is odd\nsee the manual\n\nlater\nFATAL: x\nWARNING: y\nz\n")
    self.put("x.log", "1.0 err| error: a\n1.0 out| out line\n1.1 err| err line\n")
    x = run_errors(self.d, "1", [], [])
    self.assertEqual([e["text"] for e in x["errors"]], ["Error in setup:\n  the lattice is odd\nsee the manual", "FATAL: x", "error: a"])
    self.put("shipyard.capture", cap(1, "x.log", 0, 1, 3))
    from shipyard.capture import parse_captures
    x = run_errors(self.d, "1", [], parse_captures((self.d / "shipyard.capture").read_text()))
    self.assertEqual(x["errors"][-1]["text"], "error: a")
    self.assertEqual(x["errors"][-1]["stream"], "err")

  def test_indented(self):
    """An indented line by itself: an error on stderr (a program's ' error: oops'), not on stdout (a table's 'relative
    error'); after an error line it goes on with it."""
    self.put("x.log", "0.3 out|   relative error   1e-12\n0.5 err|  error: oops\n0.6 out| solve done\n")
    self.put("stderr", "Error: odd\n  error in L\n")
    x = run_errors(self.d, "3", [], self.caps(cap(1, "x.log", 0, 1, 3)))
    self.assertEqual([(e["file"], e["text"], e["line"]) for e in x["errors"]], [("stderr", "Error: odd\n  error in L", 1), ("x.log", "error: oops", 2)])

  def test_carriage_returns_end_lines(self):
    self.put("stdout", "progress 10%\rprogress 20%\rerror: disk full\n\nnext\n")
    x = run_errors(self.d, "1", [], [])
    self.assertEqual([(e["text"], e["line"], e["at"]) for e in x["errors"]], [("error: disk full", 1, 0)])

  def test_limits(self):
    self.put("stderr", "".join(f"error: case {chr(97 + i % 26)}{chr(97 + i // 26)}\n" for i in range(130)) + "Error: long\n" + "y" * 9000 + "\n")
    x = run_errors(self.d, "1", [], [])
    self.assertEqual((len(x["errors"]), x["more"]), (100, 31))
    self.put("stderr", "Error: long\n" + "".join(f"  line {i}\n" for i in range(60)) + "Error: wide\n" + "y" * 9000 + "\n")
    x = run_errors(self.d, "1", [], [])
    self.assertEqual(len(x["errors"][0]["text"].splitlines()), 40)
    self.assertEqual((len(x["errors"][1]["text"]), x["errors"][1]["cut"]), (8000, True))

  def test_a_file_of_100_mb_not_read_whole(self):  # (sparse: nothing written to the disk but its ends)
    f = self.d / "big.log"
    with open(f, "wb") as fh:
      fh.write(b"error: at the start\n\n" + b"x\n" * 4000)
      fh.seek(50_000_000)
      fh.write(b"\nerror: in the middle\n")
      fh.seek(100_000_000)
      fh.write(b"\nx\nerror: at the end\n")
    x = run_errors(self.d, "1", [], self.caps(cap(1, "big.log", 0, 9, 1)))  # (its failed step's: read though it is large)
    self.assertEqual([(e["text"], e["line"]) for e in x["errors"]], [("error: at the start", 1), ("error: at the end", None)])
    self.assertEqual(x["errors"][1]["at"], 100_000_003)
    self.assertLessEqual(x["read"], 256_000 + 2_000_000)


class SliceTest(unittest.TestCase):
  """browse.py: a slice of a file around a byte, begun at a line, with the number of lines before it (here; on the machine
  by head | wc -l: the same)."""

  def test_around_a_byte(self):
    text = b"".join(f"line {i}\n".encode() for i in range(5000))
    at = text.index(b"line 3000\n") + 3
    x = Browsing.slice_at(io.BytesIO(text), len(text), at, 3000)
    first = x["text"].splitlines()[0]
    self.assertEqual((first, x["from_line"], x["at_line"]), (f"line {x['from_line']}", x["from_line"], 3000))
    self.assertTrue(x["text"].splitlines()[x["at_line"] - x["from_line"]] == "line 3000" and x["cut"])
    self.assertLess(x["from"], at)
    self.assertEqual(Browsing.slice_at(io.BytesIO(text), len(text), 5, 3000)["from_line"], 0)
    with tempfile.NamedTemporaryFile() as f:
      f.write(text)
      f.flush()
      for a in (at, 5, len(text) - 2, text.index(b"line 1000\n")):
        out = subprocess.run(["bash", "-c", f"f={f.name}; " + Browsing.remote_slice(False, 3000, a)], capture_output=True, check=True).stdout
        before, _, data = out.partition(b"\n")
        there = Browsing.slice_at(io.BytesIO(data), len(text), a, 3000, (Browsing.slice_from(a, 3000), int(before)))
        self.assertEqual(there, Browsing.slice_at(io.BytesIO(text), len(text), a, 3000), a)

  def test_a_line_longer_than_the_slice(self):
    text = b"a\n" + b"y" * 10000 + b"\nb\n"
    x = Browsing.slice_at(io.BytesIO(text), len(text), 9000, 3000)
    self.assertEqual((x["from_line"], x["at_line"]), (1, 1))


class RunErrorsTest(SubmitCase):
  """Through the Yard: a run's errors of its files here, the slice of one around an error's line, Ask Slurm, the CLI."""

  def test_a_runs_errors_and_its_line(self):
    self.study("repeats = 1", axes="n = [1]", script=JOB3)
    a = self.sb.add_run(self.y, self.name, "n=1", "failed", started=1000)
    self.y.x("UPDATE runs SET exit_code='1:0' WHERE id=?", (a,))
    d = self.y.local_run_dir(self.y.study(self.name), self.row(a))
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.sh").write_text(HEAD + "shipyard_capture -f o.txt -- srun ./x\n")
    (d / "shipyard.capture").write_text(cap(1, "o.txt", 0.5, 3.0, 2))
    (d / "o.txt").write_text("".join(f"1.0 out| step {i}\n" for i in range(3000)) + "2.0 err| error: the solver diverged\n" + "2.1 out| x\n" * 2000)
    self.y.write_steps(a)
    x = self.y.run_failures(a)
    self.assertEqual([(s["n"], s["file"], s["how"]) for s in x["steps"]], [(1, "o.txt", "exit 2")])
    e = x["errors"][0]
    self.assertEqual((e["text"], e["line"], x["ask_slurm"]), ("error: the solver diverged", 3001, False))
    f = self.y.run_file(a, "local", "o.txt", at=e["at"])
    self.assertEqual(f["text"].splitlines()[f["at_line"] - f["from_line"]], "2.0 err| error: the solver diverged")
    self.assertEqual(f["at_line"], 3000)
    out = self.sb.cli("study", "errors", self.name, str(a)).stdout
    self.assertIn("step 1 · ", out)
    self.assertIn("error: the solver diverged", out)
    self.assertIn("o.txt:3001", out)
    shutil.rmtree(d)
    x = self.y.run_failures(a)
    self.assertEqual((x["errors"], x["there"]), ([], False))  # (no directory on the machine either)

  def test_the_cli_numbers_steps_as_slurm(self):
    """study errors: its failed steps by Slurm's ids (as the page), the batch apart (435 said step 4 for Slurm's 3)."""
    self.study("repeats = 1", axes="n = [1]", script=JOB3)
    a = self.sb.add_run(self.y, self.name, "n=1", "failed", started=1000)
    self.y.x("UPDATE runs SET exit_code='134:0' WHERE id=?", (a,))
    d = self.y.local_run_dir(self.y.study(self.name), self.row(a))
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.sh").write_text(HEAD + "shipyard_capture -f o.txt -- srun ./x\nshipyard_capture -f p.txt -- srun ./y\n")
    (d / "shipyard.capture").write_text(cap(1, "o.txt", 0.5, 3.0, 0) + cap(2, "p.txt", 3.1, 5.0, 134))
    (d / "p.txt").write_text("2.0 err| error: the solver diverged\n")
    st = lambda k, s, ex, a, b, name: {"job_step": k, "state": s, "exit": ex, "started": 1000 + a, "finished": 1000 + b, "nodes": 1, "tasks": 1, "name": name, "submit": None}  # noqa: E731
    self.y.write_steps(a, [st("0", "COMPLETED", "0:0", 20, 23, "x"), st("1", "FAILED", "255:0", 23, 25, "y"), st("batch", "FAILED", "134:0", 0, 25, "batch")])
    out = self.sb.cli("study", "errors", self.name, str(a)).stdout
    self.assertIn("step 1 · ", out)
    self.assertIn("batch · the job script itself · exit 134 (aborted)", out)
    self.assertNotIn("step 2", out)
    self.assertNotIn("step 3", out)

  def test_launches_that_did_not_run(self):
    """Of its job script's launches, those that did not run (set -e): said by its captures where each launch has one (else
    one not captured may have run)."""
    self.study("repeats = 1", axes="n = [1, 2]", script=JOB3)
    for slug, script, want in (("n=1", "shipyard_capture -f o.txt -- srun ./x\nshipyard_capture -f p.txt -- srun ./y\nshipyard_capture -f q.txt -- srun ./z\n", 2),
                               ("n=2", "shipyard_capture -f o.txt -- srun ./x\nsrun ./y\nsrun ./z\n", 0)):
      a = self.sb.add_run(self.y, self.name, slug, "failed", started=1000)
      self.y.x("UPDATE runs SET exit_code='2:0', steps=? WHERE id=?", (json.dumps({"of": 3, "about": False}), a))
      d = self.y.local_run_dir(self.y.study(self.name), self.row(a))
      d.mkdir(parents=True, exist_ok=True)
      (d / "job.sh").write_text(HEAD + script)
      (d / "shipyard.capture").write_text(cap(1, "o.txt", 0.5, 3.0, 2))
      (d / "o.txt").write_text("2.0 err| error: bad\n")
      self.y.write_steps(a)
      self.assertEqual(self.y.run_failures(a)["not_launched"], want, slug)

  def test_ask_slurm(self):
    """A Slurm job whose steps were not asked: Ask Slurm asks sacct of it, its steps then as at its end."""
    self.study("repeats = 1", axes="n = [1]", script=JOB3)
    [a] = self.submit()
    with mock.patch.object(self.y, "ask_steps", return_value=None):  # (Slurm not reached when it ended)
      self.go()
      self.end()
      self.sb.wait_for(lambda: self.row(a)["steps"] and "from" in json.loads(self.row(a)["steps"]), 30, every=0.1)
    self.assertNotIn("slurm", json.loads(self.row(a)["steps"])["from"])
    self.y.x("UPDATE runs SET steps=json_remove(steps, '$.late') WHERE id=?", (a,))
    self.assertTrue(self.y.run_failures(a)["ask_slurm"])
    out = self.y.ask_run_steps(a)
    self.assertEqual((out["found"], out["steps"]["failed"], out["steps"]["from"]), (3, 1, "slurm+captures"))
    self.assertFalse(self.y.run_failures(a)["ask_slurm"])


if __name__ == "__main__":
  unittest.main()
