"""The runs' helpers: run states and polling times, programs, sacct, job arrays, what a run's job is made of."""

from __future__ import annotations
import difflib
import hashlib
import itertools
import json
import multiprocessing
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from ..names import base_of
from ..capture import strip_capture
from ..outputs import strip_outputs
from ..params import split_instance
from ..render import recipe_text
from ..studies import split_multi, PROFILERS, RUN_SCRIPT

if TYPE_CHECKING:
  from ..studies import Study


UNDER_WAY = ("waiting", "submitting", "pending", "running")
RUN_FILES_SHOWN = 50  # (the files of a run the run view shows, besides stdout and stderr: the others counted)
SLURM_STATES = {"COMPLETED": "completed", "FAILED": "failed", "TIMEOUT": "timeout", "OUT_OF_MEMORY": "oom",
                "NODE_FAIL": "node_fail", "CANCELLED": "cancelled", "PREEMPTED": "preempted", "BOOT_FAIL": "failed",
                "DEADLINE": "timeout", "REVOKED": "cancelled"}
POLL_RUNNING, POLL_PENDING = 20, 90  # s between looks at a machine's jobs: some running, only pending ones
LOST_AFTER = 600  # s a submitted job may be in neither squeue nor sacct before it counts as lost
REFUSED = "sbatch: error: "  # (in a submission's error: sbatch refused the job, no job id; submission failed)


def refused(error) -> bool:
  """Whether a run's error says sbatch refused it (QOSMaxNodePerJobLimit, "More processors requested than permitted" …):
  "submit: MACHINE: sbatch: error: …", as submit_group keeps it."""
  return str(error or "").startswith("submit: ") and REFUSED in str(error)


def refused_why(error) -> str:
  """What sbatch said first of why it refused a run: 'QOSMaxNodePerJobLimit'."""
  return next((x.split(REFUSED, 1)[1].strip() for x in str(error or "").splitlines() if REFUSED in x), str(error or ""))


def run_limited(fn, timeout: float):
  """fn() in a process of its own (forked: no pickling of fn), stopped after timeout seconds (a regular expression
  that backtracks for ever has no timeout of its own). Its result, or ValueError."""
  ctx = multiprocessing.get_context("fork")
  rd, wr = ctx.Pipe(duplex=False)

  def child():
    try:
      res = ("ok", fn())
    except Exception as e:  # noqa: BLE001 (any: reported)
      res = ("error", str(e) or type(e).__name__)
    wr.send(res)
    wr.close()
  p = ctx.Process(target=child, daemon=True)
  p.start()
  wr.close()
  try:
    if not rd.poll(timeout):
      p.kill()
      raise ValueError(f"it takes too long (over {timeout:g} s): a text pattern that backtracks a lot (e.g. (.*)* or "
                       f"nested repeats)? Make it more precise")
    try:
      kind, res = rd.recv()
    except EOFError:
      raise ValueError("it ended without a result") from None
  finally:
    p.join(2)
    rd.close()
  if kind == "error":
    raise ValueError(res)
  return res
# a program of a build the job script runs: {prefix}/bin/app, {build}/app, {CODE.prefix}/bin/tool (up to a space, ;, |, &, …)
PROGRAM_RE = re.compile(r"\{(?:prefix|build|(?:[A-Za-z_][\w-]*|\d+)\.(?:prefix|build))\}/[^\s;|&<>()'\"`]+")


def shown_run(runs: list, counts, warm):
  """Of a point's runs on a machine (the newest last) the one its row shows: the newest that counts (counts(r); one under
  way does) and is no warm-up (warm(r)), else the newest that counts, else the newest (as the page's shownOf)."""
  return next((r for r in reversed(runs) if counts(r) and not warm(r)), None) or next((r for r in reversed(runs) if counts(r)), None) or runs[-1]


def dir_kb(d: Path) -> int:
  """The size of the files in directory d, in kB (a file with several links in it: once)."""
  seen, n = set(), 0
  for f in d.rglob("*") if d.is_dir() else []:
    try:
      st = f.lstat()
    except OSError:
      continue
    if f.is_file() and (st.st_dev, st.st_ino) not in seen:
      seen.add((st.st_dev, st.st_ino))
      n += st.st_size
  return n // 1024


def cells_of(code, target, inst) -> list[tuple]:
  """The builds a run needs: [(code, target, instance)]; a run of several builds (a run group): each."""
  m = split_multi(inst)
  return [(c, target, i) for c, i in m] if m else [(code, target, inst)]


def view_of(s: Study, run) -> Study:
  """The study as a run sees it (a run of runs_of or a row of runs): its code's view, or its group's (a run of
  several builds: a run group), with the job script of its machine."""
  if "target" in run.keys() and run["target"]:
    s = s.for_target(run["target"])
  c = code_of(run)
  if c:
    return s.view(c)
  pairs = split_multi(run["instance"] if "instance" in run.keys() and run["instance"] else run["variant"])
  if not pairs:
    return s
  k = s.group_of_builds([(x, split_instance(i)[0]) for x, i in pairs])
  if k is None:
    raise ValueError(f"the builds {' + '.join(f'{x}:{split_instance(i)[0]}' for x, i in pairs)} are no longer a run group of {s.name} (run_groups)")
  return s.group_view(k)


def one_build_of(s: Study, run, code=None, variant=None) -> tuple[Study, dict]:
  """A run as one of its builds (a run of several: code's first, or its variant's; default the first): (its code's
  view, the run with that build's code, variant and instance)."""
  pairs = split_multi(run["instance"])
  if not pairs:
    return view_of(s, run), run
  c, i = next(((x, y) for x, y in pairs if code in (None, x) and variant in (None, split_instance(y)[0])), pairs[0])
  return s.view(c), dict(run, code=c, variant=split_instance(i)[0], instance=i)


def unit_label(s: Study, unit) -> str:
  """A unit of a study's runs, as the page names it: the code (its builds that run alone), or run group N."""
  return f"run group {unit + 1}" if isinstance(unit, int) else unit[0]


def code_of(run) -> str | None:
  """The code a run runs (a study of several codes: a value of its point), from a run of runs_of or a row of runs."""
  if "code" in run.keys() and run["code"]:
    return run["code"]
  p = run["point"]
  vals = p["values"] if isinstance(p, dict) else json.loads(p or "{}")
  return vals.get("code")


def program_paths(s: Study, values: dict) -> list[tuple[str, str]]:
  """[(as written, its path in the run)] of the programs of builds the job script runs; one the run's values do not
  fill (a shell variable in it, an unknown placeholder) is left out."""
  out = []
  for written in dict.fromkeys(PROGRAM_RE.findall(s.script_text)):
    try:
      path = s.fill(written, values, "the job script")
    except ValueError:
      continue
    if "$" not in path and "{" not in path:
      out.append((written, path))
  return out


def sacct_ids(job_id: str) -> list[str]:
  """The jobs a line of sacct is of: an array's tasks that have not started (or were cancelled before they did) are
  one line, 123_[0-3,5%2] (a limit after %): 123_0, 123_1, …"""
  m = re.fullmatch(r"(\d+)_\[([\d,\-]+)(?:%\d+)?\]", job_id)
  if not m:
    return [job_id]
  out = []
  for part in m[2].split(","):
    a, _, b = part.partition("-")
    if a.isdigit() and (b.isdigit() or not b):
      out += [f"{m[1]}_{i}" for i in range(int(a), int(b or a) + 1)]
  return out


def sacct_time(t) -> float | None:
  try:
    return time.mktime(time.strptime(t, "%Y-%m-%dT%H:%M:%S"))
  except (TypeError, ValueError):
    return None


# Before the files of a run come (tar): their times there, its length first, a line (0: none; Linux sets no change nor
# creation time, so they are kept as read). times [-L] < paths (NUL-separated); -L: of what a link leads to (tar -h).
TIMES_SH = r"""times() {  # (its file away at once: none left behind when the script is stopped)
  local t n; t=$(mktemp 2>/dev/null) && exec 7<"$t" 8>"$t" 9<"$t" || { rm -f "$t"; echo 0; cat > /dev/null; return; }
  rm -f "$t"
  LC_ALL=C xargs -0 -r stat $1 --printf '%Y\t%y\t%.9Z\t%W\t%n\0' -- >&8 2>/dev/null
  n=$(wc -c <&7 2>/dev/null) || n=0
  echo $n; [ "$n" = 0 ] || cat <&9; exec 7<&- 8>&- 9<&-
}
"""


def ns_of(sec: str, date: str) -> int:
  """A time in ns, exact (a float has not the digits): its whole seconds as stat's %Y prints them, the fraction of them as
  its %y does (2023-11-14 23:13:20.123456789 +0100). Not %.9Y: the stat of uutils (Ubuntu 26.04) prints it through a
  float, …123456700."""
  frac = re.search(r":\d\d\.(\d+)", date)
  return int(sec) * 10**9 + (int((frac[1] + "0" * 9)[:9]) if frac else 0)  # (%Y the second it is in, %y's fraction of it)


def read_times(out) -> dict:
  """What TIMES_SH printed, read off the stream out (hub.Output): {path there: (mtime in ns, ctime, btime or None (its file
  system keeps none) in s)}."""
  line = b""
  while out.fill() and len(line) < 40:
    head, nl, out.buf = out.buf.partition(b"\n")
    line += head
    if nl:
      break
  n, data = int(line.strip() or 0), []
  while n > 0 and (part := out.read(min(n, 65536))):
    data.append(part)
    n -= len(part)
  times = {}
  for rec in b"".join(data).split(b"\0"):
    f = rec.split(b"\t", 4)
    if len(f) == 5:
      try:
        b = float(f[3]) if f[3].strip().isdigit() and int(f[3]) > 0 else None
        times[f[4].decode("utf-8", "surrogateescape")] = (ns_of(f[0].decode(), f[1].decode()), float(f[2]), b)
      except ValueError:
        continue
  return times


def time_kept(path: Path, tar_mtime, t) -> list | None:
  """A file unpacked (path, tar_mtime: its whole seconds, as tar has them) given its time there to the ns (t: of read_times;
  one changed between stat and tar: tar's): [mtime, ctime there, btime there or None], as runs.times has them (None: not
  known there)."""
  if t is None:
    return None
  if t[0] // 10**9 != int(tar_mtime):
    return [float(tar_mtime), t[1], t[2]]
  os.utime(path, ns=(t[0], t[0]))
  return [t[0] / 1e9, t[1], t[2]]


def waiting_arrays(items: list, tasks_of) -> list:
  """Runs as Slurm job arrays by the tasks (JOB_INDEX) each waits for (tasks_of(it)): [(items, kind, job)]. Those that
  wait for none: one array (kind None). Of those that wait for one task each, 0, 1, 2 … of a job: task i for task i
  (aftercorr, that job); the others: an array of each set of tasks waited for (afterok). So a warm-up run that fails
  takes only the runs of its own point with it."""
  free, by, rest = [], defaultdict(dict), defaultdict(list)
  for it in items:
    ts = sorted(tasks_of(it))
    job, _, i = ts[0].rpartition("_") if ts else ("", "", "")
    if not ts:
      free.append(it)
    elif len(ts) == 1 and job and i.isdigit():
      n = next(k for k in itertools.count() if int(i) not in by[(job, k)])  # (several of a task: an array each)
      by[(job, n)][int(i)] = it
    else:
      rest[tuple(ts)].append(it)
  out = [(free, None, None)] if free else []
  for (job, _), at in by.items():
    n = next(k for k in itertools.count() if k not in at)
    if n > 1:
      out.append(([at.pop(i) for i in range(n)], "aftercorr", job))
    for i, it in sorted(at.items()):
      rest[(f"{job}_{i}",)].append(it)
  return out + [(its, "afterok", None) for its in rest.values()]


# What makes a run what it is, beside its build (a fingerprint at submission, compared with what it would be now:
# outdated): its job script and files, its run environment, its sbatch options; its directories and the root left out
# (those of two runs of a point differ)
FP_PARTS = {"script": "the job script or its files", "env": "the run environment", "sbatch": "the sbatch options"}


def run_norm(run_dir, shared_dir, root):
  """A text of a run without its directories and the root ({run_dir}, {shared_dir}, {root}: they never count)."""
  pairs = [(a, b) for a, b in ((run_dir, "{run_dir}"), (shared_dir, "{shared_dir}"), (root, "{root}")) if a]

  def f(text: str) -> str:
    for a, b in pairs:
      text = text.replace(a, b)
    return text
  return f


def run_fp(rr: dict, root: str) -> dict:
  norm = run_norm(rr["run_dir"], rr["shared_dir"], root)
  h = lambda x: hashlib.sha1(norm(json.dumps(x, sort_keys=True)).encode()).hexdigest()[:16]  # noqa: E731
  return {"script": h(own_files(rr["files"])), "env": h(rr["run_env"]), "sbatch": h(rr["sbatch"])}


def files_fp(files: dict) -> str:
  """run_fp's script of files kept as run_texts has them (no directories of the run in them)."""
  return hashlib.sha1(json.dumps(own_files(files), sort_keys=True).encode()).hexdigest()[:16]


def own_files(files: dict) -> dict:
  """A run's files as the study has them: its job script without the lines shipyard adds."""
  return {k: own_lines(v) if k == RUN_SCRIPT and v else v for k, v in files.items()}


def own_lines(script: str) -> str:
  """A run's job script as the study has it: without shipyard_capture's function, nor the copy of the output files
  written elsewhere (what is copied back is not what runs)."""
  return strip_outputs(strip_capture(script))


def ran_profiled(s: Study, r, blob_get=None) -> bool:
  """Whether a run (a row of runs) ran with a profiler: as recorded when it was submitted; one of before (its machine has a
  profiler now): its job script as kept (fp_src; blob_get: its text) has the first word of a profiler's command (the study's,
  shipyard's tools'; one tried before may be another), else as it was decided then (repeat 1, or runs = "all")."""
  run_env = json.loads(r["run_env"] or "{}") if r.get("run_env") else {}
  if "profiled" in run_env:
    return bool(run_env["profiled"])
  pr = s.for_target(r["target"]).profile
  if not pr:
    return False
  h = ((run_env.get("fp_src") or {}).get("files") or {}).get(RUN_SCRIPT)
  text = blob_get(h) if h and blob_get else None
  if isinstance(text, str):
    exes = {pr["exe"], *(j.profile["exe"] for j in s.all_jobs() if j.profile), *(x["exe"] for x in PROFILERS.values() if x["exe"])}
    return any(re.search(rf"(?<![\w./-]){re.escape(x)}(?![\w./-])", text) for x in exes)
  return pr.get("old_runs") == "all" or str(r["rep"]) == "1"


def reports_left(s: Study, r) -> list[str]:
  """The profiler's reports (their patterns) that an attempt (its row) leaves in its directory on the machine: a warm-up's. They are
  large (GBs), and what is looked at is a repeat's. What the study asks for itself (collect, an output, a file values are
  taken from) is copied back of a warm-up too."""
  if not s.data_points or not r.get("warm"):
    return []
  return [p for p in dict.fromkeys(p for pr in (s.profile, s.target_settings(r["target"])["profile"]) for p in (pr or {}).get("collect", [])) if p not in s.named]


def run_texts(rr: dict, root: str) -> dict:
  """What the fingerprint of a run is of, as text (to show how it changed): {files: {name: text}, env, sbatch}."""
  norm = run_norm(rr["run_dir"], rr["shared_dir"], root)
  return {"files": {k: norm(v) for k, v in own_files(rr["files"]).items()}, "env": [norm(x) for x in rr["run_env"]],
          "sbatch": [norm(x) for x in rr["sbatch"]]}


def udiff(a: list[str], b: list[str]) -> list[str]:
  """The lines of a unified diff of a (then) and b (now), without its two file lines."""
  return list(difflib.unified_diff(a, b, lineterm="", n=3))[2:]


def recipe_lines(rec) -> list[str]:
  """A study's changes to a build (a recipe), a line each (a text of one, e.g. a patch: its lines below it)."""
  out = []
  for x in rec or []:
    out.append(recipe_text([x]))
    out += [f"    {ln}" for k, v in sorted(x.items()) if isinstance(v, str) and "\n" in v for ln in v.splitlines()]
  return out


def on_target(target, on) -> bool:
  """Whether a run's target (MACHINE or MACHINE%ENV) is one of on (targets or machines; none: all)."""
  return not on or target in on or base_of(target) in on


def run_layer_name(cfg, where: str) -> str:
  """A run layer (machines.M.run, machines.M.envs.E.run, codes.C.run) as the page names it: machines and codes by title."""
  parts = where.split(".")
  if parts[0] == "machines":
    mt = cfg.title("machines", parts[1])
    return f"environment {'.'.join(parts[3:-1])} of machine {mt}" if len(parts) > 3 and parts[2] == "envs" else f"machine {mt}"
  return f"code {cfg.title('codes', parts[1])}" if len(parts) > 1 else where
