"""The runs' helpers: run states and polling times, programs, sacct, job arrays, what a run's job is made of."""

from __future__ import annotations
import difflib
import hashlib
import json
import multiprocessing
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
from ..studies import split_multi, RUN_SCRIPT

if TYPE_CHECKING:
  from ..studies import Study


UNDER_WAY = ("waiting", "submitting", "pending", "running")
RUN_FILES_SHOWN = 50  # (the files of a run the run view shows, besides stdout and stderr: the others counted)
SLURM_STATES = {"COMPLETED": "completed", "FAILED": "failed", "TIMEOUT": "timeout", "OUT_OF_MEMORY": "oom",
                "NODE_FAIL": "node_fail", "CANCELLED": "cancelled", "PREEMPTED": "preempted", "BOOT_FAIL": "failed",
                "DEADLINE": "timeout", "REVOKED": "cancelled"}
POLL_RUNNING, POLL_PENDING = 20, 90  # s between looks at a machine's jobs: some running, only pending ones
LOST_AFTER = 600  # s a submitted job may be in neither squeue nor sacct before it counts as lost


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



def warmup_arrays(warmup: int, items: list, rep_of=lambda it: it[0]["rep"]) -> list:
  """The runs of a study with warm-up repeats as job arrays, in the order they are submitted: [(items, (index of the
  array it waits for, dependency kind) or None)], an array per repeat. Repeat r of a point waits for its repeat r-1
  while that is a warm-up, the later ones for the last warm-up. Task i of an array waits for task i of the other
  (aftercorr: the same points in the same order); if this submission has not the same points in both (failed ones
  again), for the whole of it (afterok). A run whose warm-up is not in this submission (done) does not wait."""
  by_rep = defaultdict(list)
  for it in items:
    by_rep[rep_of(it)].append(it)
  out, where = [], {}  # where: repeat -> (index of its array, [its points in order])
  for rep in sorted(by_rep):
    prev = where.get(min(rep - 1, warmup))
    wait = [it for it in by_rep[rep] if prev and it[0]["pkey"] in prev[1]]
    free = [it for it in by_rep[rep] if not (prev and it[0]["pkey"] in prev[1])]
    if free:
      out.append((free, None))
    if wait:
      if sorted(it[0]["pkey"] for it in wait) == sorted(prev[1]):
        pos = {k: i for i, k in enumerate(prev[1])}
        out.append((sorted(wait, key=lambda it: pos[it[0]["pkey"]]), (prev[0], "aftercorr")))
      else:
        out.append((wait, (prev[0], "afterok")))
    if rep <= warmup:  # (only a warm-up is waited for: one array of it)
      its = wait + free
      if wait and free:  # (both: one array waited for, those without theirs one too; keep them together)
        out[-2:] = [(its, (out[-1][1][0], "afterok"))]
      where[rep] = (len(out) - 1, [it[0]["pkey"] for it in out[-1][0]])
  return out

def batch_arrays(items: list, warm_of) -> list:
  """warmup_arrays of the runs of a submission by their warm-up flags (warm_of(row)): each point's runs in order, its
  warm-up runs first (a batch: those of a Run, a Run again); the points with as many warm-up runs together, each
  run's place among its point's the repeat warmup_arrays goes by. A point without warm-up runs: one array."""
  by_point, pos, nwarm = defaultdict(list), {}, {}
  for it in items:
    by_point[it[0]["pkey"]].append(it)
  for k, its in by_point.items():
    its.sort(key=lambda it: (not warm_of(it[0]), it[0]["rep"]))
    nwarm[k] = sum(1 for it in its if warm_of(it[0]))
    for i, it in enumerate(its):
      pos[id(it)] = i + 1
  groups, out = defaultdict(list), []
  for it in items:
    groups[nwarm[it[0]["pkey"]]].append(it)
  for w, its in sorted(groups.items()):
    if not w:
      out.append((its, None))
      continue
    off = len(out)
    out += [(a, (d[0] + off, d[1]) if d else None) for a, d in warmup_arrays(w, its, lambda it: pos[id(it)])]
  return out


# What makes a run what it is, beside its build (a fingerprint at submission, compared with what it would be now:
# outdated): its job script and files, its run environment, its sbatch options; its directories and the root left out
# (a trial run's differ from the real one's)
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


def mtime_of(p: Path):
  try:
    return p.stat().st_mtime_ns
  except OSError:
    return None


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
