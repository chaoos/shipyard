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
from .when import when_env

if TYPE_CHECKING:
  from ..config import Config


STEP_KEYS = {"name", "time", "warm_time", "code", "script", "file", "tasks", "when", "machines", "output"}  # (when: only if, of the values of its points; warm_time: of its warm-ups, else time)
NO_LIMIT = "00:00:00"  # (a step's time, of its warm-ups: no limit of its own, the job's holds)


def step_limit(st: dict, warm: bool) -> str:
  """The time limit of an attempt of step st (a warm-up: its warm_time, if it has one; NO_LIMIT: none of its own)."""
  return st["warm_time"] if warm and st.get("warm_time") else st["time"]
STEP_MACHINE_KEYS = {"machines", "script", "file", "tasks"}
MACHINE_KEYS = {"machines", "setup", "sbatch", "job_time", "core_dumps", "tasks", "profile"}  # ([[machine]]: of some machines, instead of the study's)
CORE_DUMPS = ("off", "all")  # (core_dumps: off, the default, its job script's steps run after ulimit -c 0; all: as the machine has it)
POINTS_KEYS = {"step", "setup", "job_time", "core_dumps", "sbatch", "machine"}  # (a study of data points: these instead of GONE)
GONE = {"script": "a step script per binary ([[step]])", "run_groups": "a job carries data points of every code of one shape",
        "one_run": "each value is a data point of its own",
        "job": "[[machine]] (setup, sbatch options, longest job, tasks, profiler of some machines) and a step script's version for them ([[step.machines]])"}
SHIPYARDS = ("--time", "-t", "--array", "-a", "--job-name", "-J", "--output", "-o", "--dependency", "-d")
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
    self.core_dumps = self.read_cores(d.get("core_dumps", "off"), "core_dumps")
    self.sbatch = self.read_sbatch(d.get("sbatch", []), "sbatch")
    self.steps = self.read_steps(d.get("step"))
    self.machine_rows = self.read_machines(d.get("machine", []))
    self.step_problems = {s["name"]: p for s in self.steps for p in [s["problem"], *(m["problem"] for m in s["machines"])] if p}
    first = next(iter(self.step_problems.items()), None)
    self.script_problem = f"step {first[0]}: {first[1]}" if first else None  # (its data points are not collected while there is one)

  def read_cores(self, v, what: str) -> str:
    if v not in CORE_DUMPS:
      raise ValueError(f"{self.name}: {what} = \"off\" (no core dumps, the default) or \"all\" (as the machine has it)")
    return v

  def read_sbatch(self, sb, what: str) -> list[str]:
    if not isinstance(sb, list) or not all(isinstance(x, str) and x.strip().startswith("-") for x in sb):
      raise ValueError(f"{self.name}: {what} = [the options every job asks for, e.g. \"--nodes={{nodes}}\", \"--partition=gpu\"]")
    for x in sb:
      key = re.split(r"[=\s]", x.strip(), 1)[0]  # (--output=x, -o x)
      if key in SHIPYARDS:
        raise ValueError(f"{self.name}: {what}: {key} is shipyard's (a job's time: the sum of its steps', at most job_time)")
    return [x.strip() for x in sb]

  def read_machines(self, rows) -> list[dict]:
    """[[machine]]: what some machines have instead of the study's: setup, sbatch, job_time, core_dumps, tasks, profile (checked with the
    study's profiler: check_machine_profiles). [{machines, and those of its keys given}]."""
    if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
      raise ValueError(f"{self.name}: [[machine]] tables: machines = [of the study's targets], and setup, sbatch, job_time, tasks, profile of them")
    out, seen = [], set()
    for x in rows:
      bad = sorted(set(x) - MACHINE_KEYS)
      if bad:
        raise ValueError(f"{self.name}: [[machine]]: unknown {', '.join(bad)} (allowed: {', '.join(sorted(MACHINE_KEYS))})")
      ms = x.get("machines")
      if not isinstance(ms, list) or not ms or not all(isinstance(t, str) for t in ms):
        raise ValueError(f"{self.name}: [[machine]] machines = [of the study's: {', '.join(self.target_list)}]")
      w = f"[[machine]] of {', '.join(ms)}"
      for t in ms:
        if not self.known_machine(t):
          raise ValueError(f"{self.name}: {w}: {t} is not one of the study's machines ({', '.join(self.target_list)})")
        if t in seen:
          raise ValueError(f"{self.name}: {t} in two [[machine]] tables")
        seen.add(t)
      m = {"machines": list(dict.fromkeys(ms))}
      if "setup" in x:
        if not isinstance(x["setup"], str):
          raise ValueError(f"{self.name}: {w}: setup = the lines before every step there (instead of the study's), a text")
        p = step_problem(x["setup"] + "\n{launcher} x")
        if p:
          raise ValueError(f"{self.name}: {w}: setup " + ("launches nothing: a step script launches" if "launch" in p else p))
        m["setup"] = x["setup"]
      if "sbatch" in x:
        m["sbatch"] = self.read_sbatch(x["sbatch"], f"{w}: sbatch")
      if "job_time" in x:
        m["job_time"] = self.read_time(x["job_time"], f"{w}: job_time = the longest job shipyard makes there (e.g. \"04:00:00\")")
      if "core_dumps" in x:
        m["core_dumps"] = self.read_cores(x["core_dumps"], f"{w}: core_dumps")
      if "tasks" in x:
        m["tasks"] = self.step_tasks(x, w)
      if "profile" in x:
        m["profile_raw"] = x["profile"]
      out.append(m)
    return out

  def check_machine_profiles(self):
    """The profilers of [[machine]] tables, checked as the study's (each step script has {profile} where one is set)."""
    for m in self.machine_rows:
      if "profile_raw" in m:
        try:
          m["profile"] = self.check_profile(m.pop("profile_raw"))
        except ValueError as e:
          raise ValueError(str(e).replace(f"{self.name}: ", f"{self.name}: [[machine]] of {', '.join(m['machines'])}: ", 1)) from None

  def known_machine(self, t: str) -> bool:
    """A target of the study, or a machine of its targets (then: each of its environments)."""
    return t in self.target_list or any(x.split("%", 1)[0] == t for x in self.target_list)

  def machine_for(self, target: str) -> dict:
    """What a target has of [[machine]] (its own, else its machine's; {} none): setup, sbatch, job_time, tasks, profile."""
    machine = target.split("%", 1)[0]
    return next((m for m in self.machine_rows if target in m["machines"]), None) or next((m for m in self.machine_rows if machine in m["machines"]), None) or {}

  def target_settings(self, target: str) -> dict:
    """{setup, sbatch, job_time, core_dumps, tasks, profile} of a target: its [[machine]]'s where it has them, else the study's."""
    m = self.machine_for(target)
    return {"setup": m.get("setup", self.setup), "sbatch": m.get("sbatch", self.sbatch), "job_time": m.get("job_time", self.job_time),
            "core_dumps": m.get("core_dumps", self.core_dumps), "tasks": m.get("tasks", self.tasks), "profile": m["profile"] if "profile" in m else self.profile}

  def read_time(self, t, what: str, zero=False) -> str:
    """A time limit as given (zero: 00:00:00 too, none of its own)."""
    try:
      h = time_hours(t) if isinstance(t, (str, int)) and not isinstance(t, bool) else None
      if h is None or not (h or zero):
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
    """[[step]]: [{name, time, code, text, file, tasks, when, machines: [{machines, text, file, tasks, problem, warnings}], problem,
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
      time = self.read_time(x["time"], f"{w}: time = the limit of one of its data points (minutes, MM:SS, HH:MM:SS; 00:00:00: none of its own)", zero=True)
      warm_time = self.read_time(x["warm_time"], f"{w}: warm_time = the limit of one of its warm-ups (minutes, MM:SS, HH:MM:SS; 00:00:00: none of its own)",
                                 zero=True) if "warm_time" in x else None
      code = x.get("code")
      if code is not None and code not in self.codes:
        raise ValueError(f"{self.name}: {w}: code = one of the study's ({', '.join(self.codes)}), or none: every code's")
      text, file = self.step_text(x, w)
      outs = x.get("output", [])
      if not isinstance(outs, list) or not all(isinstance(o, dict) for o in outs):
        raise ValueError(f"{self.name}: {w}: [[step.output]] tables: the files its data points write (name, path)")
      when = x.get("when")
      if when is not None and (not isinstance(when, str) or "\n" in when.strip()):
        raise ValueError(f"{self.name}: {w}: when = the condition of its data points' values, one line (e.g. \"L % 4 == 0\")")
      s = {"name": name, "time": time, "warm_time": warm_time, "code": code, "text": text, "file": file, "tasks": self.step_tasks(x, w), "when": (when or "").strip(),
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
          if not self.known_machine(t):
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

  def check_step_whens(self) -> dict:
    """{a step's name: its condition (When)}: its data points are those of the study's points where it holds (when = "L %
    4 == 0"); it reads the values of a point only (its code, variant and step too), not what a machine or job has. A code
    the study has not (renamed): in when_gone, as an output's."""
    allowed = set(self.value_names()) | {"code", "variant", "step"}
    out = {}
    for s in self.steps:
      if not s.get("when"):
        continue
      w = self.make_when(s["when"], f"{self.name}: step {s['name']}: when", True)
      other = [n for n in w.names if n not in allowed]
      if other:
        raise w.bad(f"{', '.join(other)}: not a value of a data point (the values: {', '.join(sorted(allowed))}); a machine that is "
                    "never to run some: What runs where")
      self.when_gone += w.gone
      out[s["name"]] = w
    return out

  def step_holds(self, p: dict) -> tuple[bool, str | None]:
    """Whether a point (its values, with its step) is one of its step's data points (its condition: not False), and why not
    if it cannot be worked out there (a division by zero: it is kept, with that problem)."""
    w = (getattr(self, "step_whens", None) or {}).get(p.get("step"))
    if w is None:
      return True, None
    said = []
    ok = self.holds(w, when_env(p, p.get("code") or self.step_of(p["step"])["code"] or self.code, p.get("variant")), said)
    return ok is not False, (said or [None])[0]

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
