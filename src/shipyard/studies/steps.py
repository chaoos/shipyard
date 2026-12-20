"""Step scripts ([[step]], ../../docs/plan/40-data-points.md §2): a study of data points has them instead of a job script.
Each is one data point's job step: one {launcher} line (lines before it run first, in the job's shell), its own time limit,
optionally one code's; a version of it for other machines ([[step.machines]]). What every step shares: setup (after the
environment, before each step); what a job asks for: the study's sbatch options ([sbatch]) and its longest job (job_time).
The job's script is shipyard's: no {env}, no #SBATCH lines, no # shipyard: for blocks in a step script."""

from __future__ import annotations
import re
from typing import TYPE_CHECKING

from ..capture import capture_problem
from .keys import NAME_RE
from .values import time_hours

if TYPE_CHECKING:
  from ..config import Config


STEP_KEYS = {"name", "time", "code", "script", "file", "tasks", "machines", "output"}
STEP_MACHINE_KEYS = {"machines", "script", "file", "tasks"}
POINTS_KEYS = {"step", "setup", "job_time", "sbatch"}  # (a study of data points: these instead of GONE)
GONE = {"script": "a step script per binary ([[step]])", "run_groups": "a job carries data points of every code of one shape",
        "one_run": "each value is a data point of its own", "job": "a step script's version for other machines ([[step.machines]])"}
LAUNCHER = "{launcher}"
BLOCK_RE = re.compile(r"^\s*#\s*shipyard:\s*for\b")
SBATCH_RE = re.compile(r"^\s*#SBATCH\b")
ENV_RE = re.compile(r"\{(?:\w+(?::\w+)?\.)?env\}")  # ({env}, {kronos.env}, {quda:a.env})


def code_lines(text: str) -> list[tuple[int, str]]:
  """[(line number from 1, the command)]: continued lines (\\) joined, at the number of their first; comments and empty
  lines left out."""
  out, cur, at = [], "", 0
  for n, line in enumerate(text.splitlines(), 1):
    if not cur:
      at = n
      if not line.strip() or line.lstrip().startswith("#"):
        continue
    if line.endswith("\\"):
      cur += line[:-1] + " "
      continue
    out.append((at, cur + line))
    cur = ""
  if cur.strip():
    out.append((at, cur))
  return out


def step_problem(text: str) -> str | None:
  """What keeps a step script from being one data point's job step (None: nothing): one {launcher} line, no {env}, no
  #SBATCH lines, no blocks, its shipyard_capture calls right."""
  lines = text.splitlines()
  for n, line in enumerate(lines, 1):
    if SBATCH_RE.match(line):
      return f"line {n}: #SBATCH lines go in the study's job options ([sbatch]): the job is shipyard's"
    if BLOCK_RE.match(line):
      return f"line {n}: no # shipyard: for blocks: each value is a data point of its own"
  cmds = code_lines(text)
  env = next((n for n, c in cmds if ENV_RE.search(c)), None)
  if env:
    return f"line {env}: {{env}} is not written: the job loads the data point's environment before its step"
  launch = [n for n, c in cmds if LAUNCHER in c]
  if not launch:
    return "it launches nothing: one line launches the data point's program ({launcher} {build}/bin/app …)"
  if len(launch) > 1 or sum(c.count(LAUNCHER) for _, c in cmds) > 1:
    return (f"it launches {'more than once' if len(launch) < 2 else f'on lines {launch[0]} and {launch[1]}'}: a data point is "
            "one job step (a step script of its own for each program)")
  x = capture_problem(text)
  return x.replace("the job script", "the step script") if x else None


def step_warnings(text: str) -> list[str]:
  """What is allowed and probably not meant: a command after the launch (it runs after the step; its failure is not the
  data point's)."""
  cmds = code_lines(text)
  at = next((i for i, (_, c) in enumerate(cmds) if LAUNCHER in c), None)
  after = [n for n, _ in cmds[at + 1:]] if at is not None else []
  return [f"line {after[0]} runs after the launch: its failure is not the data point's (the step's exit is)"] if after else []


class StudySteps:
  """Study: its step scripts, setup, job options and longest job (a study of data points)."""

  def read_points_kind(self, d: dict, cfg: Config):
    """A study with [[step]]: its step scripts read and checked (self.steps), setup, job_time, sbatch; the job script's
    parts of a study of runs set so that none of it is used (no groups, no job scripts)."""
    gone = sorted(set(d) & set(GONE))
    if gone:
      raise ValueError(f"{self.name}: {', '.join(gone)}: a study of data points has instead "
                       + "; ".join(f"{k}: {GONE[k]}" for k in gone))
    if "step" in {*self.axes, *self.zip}:
      raise ValueError(f"{self.name}: step: the step script is a value of each data point ({{step}}): rename the value")
    self.groups, self.group_of, self.units, self.solo = [], {}, list(self.builds), list(self.codes)
    self.job, self.root, self.script_file, self._jobs, self.jobs, self.own_scripts = 0, None, None, {}, [], False
    self.scripts = {c: "" for c in self.codes}
    self.script_text = self.script_raw = ""
    self.one_run_names, self.views, self.script_problems, self.group_problems = [], {}, {}, {}
    self.one_run, self.one_run_dims, self.one_run_dep, self.codes_in_run = set(), [], set(), False  # (no values in one run)
    self.values_known = set(self.axes) | set(self.zip)
    setup = d.get("setup", "")
    if not isinstance(setup, str):
      raise ValueError(f"{self.name}: setup = the lines before every step (after its environment), a text")
    self.setup = setup
    if setup:
      x = step_problem(setup + "\n{launcher} x")
      if x and "launch" in x:
        raise ValueError(f"{self.name}: setup launches nothing: a step script launches ({{launcher}} goes there)")
      if x:
        raise ValueError(f"{self.name}: setup, {x}")
    self.job_time = self.read_time(d.get("job_time"), "job_time = the longest job shipyard makes (e.g. \"04:00:00\")") if "job_time" in d else None
    sb = d.get("sbatch", [])
    if not isinstance(sb, list) or not all(isinstance(x, str) and x.strip().startswith("-") for x in sb):
      raise ValueError(f"{self.name}: sbatch = [the options every job of the study asks for, e.g. \"--nodes={{nodes}}\", \"--partition=gpu\"]")
    for x in sb:
      if x.split("=", 1)[0].strip() in ("--time", "-t", "--array", "-a", "--job-name", "-J", "--output", "-o", "--dependency", "-d"):
        raise ValueError(f"{self.name}: sbatch: {x.split('=', 1)[0].strip()} is shipyard's (a job's time: the sum of its steps', at most job_time)")
    self.sbatch = [x.strip() for x in sb]
    self.steps = self.read_steps(d.get("step"))
    self.step_problems = {s["name"]: p for s in self.steps for p in [s["problem"], *(m["problem"] for m in s["machines"])] if p}
    first = next(iter(self.step_problems.items()), None)
    self.script_problem = f"step {first[0]}: {first[1]}" if first else None  # (its data points are not collected while there is one)

  def read_time(self, t, what: str) -> str:
    try:
      if not isinstance(t, (str, int)) or isinstance(t, bool) or not time_hours(t):
        raise ValueError
    except (ValueError, TypeError):
      raise ValueError(f"{self.name}: {what}") from None
    return str(t).strip()

  def step_text(self, x: dict, what: str) -> tuple[str, str | None]:
    """(its text, its file): script = the text, or file = a file of the study's directory (read)."""
    if ("script" in x) == ("file" in x):
      raise ValueError(f"{self.name}: {what}: script = the step script (its text), or file = a file of the study with it")
    if "script" in x:
      if not isinstance(x["script"], str):
        raise ValueError(f"{self.name}: {what}: script = a text")
      return x["script"], None
    f = x["file"]
    if not isinstance(f, str) or not f.strip() or f.startswith(("/", "~")) or ".." in f.split("/"):
      raise ValueError(f"{self.name}: {what}: file = a file in the study's directory (e.g. steps/run.sh)")
    p = self.dir / f
    try:
      text = p.read_text()
    except OSError as e:
      raise ValueError(f"{self.name}: {what}: {e}") from None
    if p not in self.read:
      self.read.append(p)
    return text, f.strip()

  def step_tasks(self, x: dict, what: str) -> str | None:
    t = x.get("tasks")
    if t is None:
      return None
    if not isinstance(t, (str, int)) or isinstance(t, bool) or not str(t).strip():
      raise ValueError(f"{self.name}: {what}: tasks = the number of tasks of its data points (e.g. \"{{gpus}}\")")
    return str(t).strip()

  def read_steps(self, raw) -> list[dict]:
    """[[step]]: [{name, time, code, text, file, tasks, machines: [{machines, text, file, tasks, problem, warnings}], problem,
    warnings}] (outputs: read with the study's)."""
    if not isinstance(raw, list) or not raw or not all(isinstance(x, dict) for x in raw):
      raise ValueError(f"{self.name}: [[step]] tables: name, time and the script of each binary's data points")
    out = []
    for i, x in enumerate(raw):
      name = x.get("name")
      w = f"step {name}" if isinstance(name, str) and name else f"[[step]] {i + 1}"
      bad = sorted(set(x) - STEP_KEYS)
      if bad:
        raise ValueError(f"{self.name}: {w}: unknown {', '.join(bad)} (allowed: {', '.join(sorted(STEP_KEYS))})")
      if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError(f"{self.name}: {w}: name = its name (letters, digits, _, - and .; {{step}} of its data points)")
      if any(s["name"] == name for s in out):
        raise ValueError(f"{self.name}: step {name} twice")
      if "time" not in x:
        raise ValueError(f"{self.name}: {w}: time = the limit of one of its data points (e.g. \"00:10:00\")")
      time = self.read_time(x["time"], f"{w}: time = the limit of one of its data points (minutes, MM:SS, HH:MM:SS)")
      code = x.get("code")
      if code is not None and code not in self.codes:
        raise ValueError(f"{self.name}: {w}: code = one of the study's ({', '.join(self.codes)}), or none: every code's")
      text, file = self.step_text(x, w)
      outs = x.get("output", [])
      if not isinstance(outs, list) or not all(isinstance(o, dict) for o in outs):
        raise ValueError(f"{self.name}: {w}: [[step.output]] tables: the files its data points write (name, path)")
      s = {"name": name, "time": time, "code": code, "text": text, "file": file, "tasks": self.step_tasks(x, w),
           "problem": step_problem(text), "warnings": step_warnings(text), "machines": [], "output_rows": outs}
      ms = x.get("machines", [])
      if not isinstance(ms, list) or not all(isinstance(m, dict) for m in ms):
        raise ValueError(f"{self.name}: {w}: [[step.machines]] tables: machines = [of the study's targets], script or file")
      seen = set()
      for m in ms:
        bad = sorted(set(m) - STEP_MACHINE_KEYS)
        if bad:
          raise ValueError(f"{self.name}: {w}: [[step.machines]]: unknown {', '.join(bad)} (machines, script, file, tasks)")
        targets = m.get("machines")
        if not isinstance(targets, list) or not targets or not all(isinstance(t, str) for t in targets):
          raise ValueError(f"{self.name}: {w}: [[step.machines]] machines = [of the study's: {', '.join(self.target_list)}]")
        for t in targets:
          if t not in self.target_list:
            raise ValueError(f"{self.name}: {w}: {t} is not one of the study's machines ({', '.join(self.target_list)})")
          if t in seen:
            raise ValueError(f"{self.name}: {w}: {t} in two of its [[step.machines]]")
          seen.add(t)
        mt, mf = self.step_text(m, f"{w} for {', '.join(targets)}")
        s["machines"].append({"machines": list(dict.fromkeys(targets)), "text": mt, "file": mf,
                              "tasks": self.step_tasks(m, f"{w} for {', '.join(targets)}"),
                              "problem": step_problem(mt), "warnings": step_warnings(mt)})
      out.append(s)
    return out

  def step_key(self, d: dict, what: str) -> str | None:
    """step = the step script a value taken, derived column or input file is of (a study of data points); None: of all."""
    st = d.get("step")
    if st in (None, ""):
      return None
    names = [s["name"] for s in self.steps]
    if not isinstance(st, str) or st not in names:
      raise ValueError(f"{self.name}: {what}: step = " + (f"{st!r} is not a step script of the study ({', '.join(names)})" if names
                       else "a step script's name: only a study of data points has them ([[step]])"))
    s = self.step_of(st)
    if s["code"] and d.get("code") not in (None, "", s["code"]):
      raise ValueError(f"{self.name}: {what}: step {st} is {s['code']}'s, not {d['code']}'s")
    return st

  def output_when(self, o: dict) -> str:
    """An output's condition as it is asked: of a step's output ([[step.output]]) also that it is a data point of that step."""
    w = o.get("when", "")
    if "step" not in o:
      return w
    st = f'step == "{o["step"]}"'
    return f"{st} and ({w})" if w else st

  def step_of(self, name: str) -> dict:
    return next(s for s in self.steps if s["name"] == name)

  def step_for(self, name: str, target: str) -> dict:
    """The step script (its text, file, tasks) a data point of step name runs on target: a version of its machines
    ([[step.machines]]: the target, or its machine), else the step's own."""
    s = self.step_of(name)
    machine = target.split("%", 1)[0]
    m = next((m for m in s["machines"] if target in m["machines"]), None) or next((m for m in s["machines"] if machine in m["machines"]), None)
    return {**s, **{k: m[k] for k in ("text", "file", "problem", "warnings")}, "tasks": m["tasks"] or s["tasks"]} if m else s
