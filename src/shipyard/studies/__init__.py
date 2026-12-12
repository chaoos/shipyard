"""Studies: their definition (study.toml, and optional Python hooks), the runs it makes, and the scripts that run them.

A study is a directory with a study.toml, registered in the configuration (studies = [globs]). Nothing here touches the
database or the machines: runs.py does, with what this module works out."""

from __future__ import annotations
import ast
import contextlib
import contextvars
import copy
import csv
import fnmatch
import glob
import os
import hashlib
import importlib.util
import io
import itertools
import json
import math
import re
import shlex
import statistics
import tomllib
from collections import Counter
from pathlib import Path

from ..config import SCHEDULERS, TARGET_NAME, Config, as_lines, run_table
from ..names import variant_dir
from ..capture import MANIFEST as CAPTURES, capture_problem
from ..params import instance_name, split_instance, value_text

STUDY_KEYS = {"name", "title", "description", "code", "variant", "targets", "commit", "repeats", "scheduler", "build_target", "tasks", "hooks", "collect",
              "results", "array_limit", "axes", "zip", "scaling", "computed", "params", "script", "files", "extract", "use", "profile",
              "output", "about", "keep", "derive", "combine", "warmup", "only", "leave_out", "patch", "plot", "shared",
              "show_repeats", "one_run", "run_groups", "job"}
JOB_KEYS = {"machines", "script", "tasks", "profile"}  # ([[job]]: a job script of its own for some of the machines)
OUTPUT_KEYS = {"name", "path", "about"}
STD_FILES = ("stdout", "stderr")  # (a run's output: always there, always copied back)
EXTRACT_KEYS = {"name", "file", "files", "how", "regex", "column", "key", "type", "match", "group", "unit", "show", "code", "where"}  # (code: of that code's runs only; where: a CSV value's rows)
EXTRACT_FILES = ("all", "first", "last", "newest")
BIG_FILE = 100_000_000  # (a file copied back this big: the page warns of it)  # (a pattern that matches several files: which the value is read from)  # (unit: e.g. s, GB/s)
EXTRACT_HOW = ("regex", "csv", "json", "file")  # (file: kept whole, in the results folder)
COMBINE = ("mean", "median", "min", "max")  # (the repeats of a point combined: results/summary.csv)
# [[plot]]: a plot of the study's results (tab Plot): drawn by the page, downloaded on request
PLOT_SCALES = ("linear", "log", "symlog", "logit", "asinh")  # (an axis: as matplotlib's scales)
# x_base, y_base: of log and symlog (none: 10; x: 2 where the x are powers of 2); x_linthresh, y_linthresh: the linear
# range around 0 of symlog (linthresh, none: 2) and asinh (linear_width, none: 1)
PLOT_NUMS = ("x_base", "y_base", "x_linthresh", "y_linthresh")
PLOT_CHOICES = {"as": ("value", "speedup", "efficiency", "per_x"), "scaling": ("strong", "weak"),
                "stat": ("mean", "median", "min"), "error": ("std", "sem", "ci95", "minmax", "none"),
                "legend": ("top right", "top left", "bottom right", "bottom left", "none"),
                "template": ("strong", "weak", "throughput", "free"),
                "x_scale": PLOT_SCALES, "y_scale": PLOT_SCALES}
PLOT_TEXT = ("name", "x", "series", "title", "xlabel", "ylabel", "label", "panels", "panel_title")  # (title, labels: {NAME} of the values filled in)
PLOT_FLAGS = ("ideal", "lines", "markers", "share_x", "share_y")
PLOT_PANEL = ("columns", "share_x", "share_y", "panel_title")  # (a plot series: a plot per value of panels, side by side; columns per row)
PLOT_KEYS = set(PLOT_CHOICES) | set(PLOT_TEXT) | set(PLOT_FLAGS) | set(PLOT_NUMS) | {"y", "fixed", "colors", "labels", "offsets", "columns",
                                                                                 "line_styles", "marker_styles", "functions"}
# line_styles, marker_styles: {line: style}: how a line is drawn (over lines, markers of the plot); functions: lines
# y = f(x) drawn into the plot, each [[plot.functions]] {expr, label, color, line_style, marker, from, to (its x range)}
LINE_STYLES = ("solid", "dashed", "dotted", "dashdot", "none")
MARKER_STYLES = ("circle", "square", "triangle", "diamond", "down", "cross", "none")
FUNC_KEYS = ("expr", "label", "color", "line_style", "marker", "from", "to")
PLOT_FUNCS = ("sqrt", "exp", "log", "log2", "log10", "abs", "sin", "cos", "tan", "min", "max", "pow")  # (and x, pi, e)
# offsets: {line: pixels}: a line's markers moved sideways by hand (points on top of each other), its values as they are
DERIVE_FUNCS = {"abs": abs, "min": min, "max": max, "round": round, "sqrt": math.sqrt, "log": math.log, "log2": math.log2,
                "log10": math.log10, "exp": math.exp, "int": int, "float": float, "len": len, "sum": sum,
                "mean": lambda x: sum(x) / len(x), "prod": math.prod}  # (len, sum, mean, prod: of a list, or a grid's parts)
# How a value gets into the runs ([[use]]): at run time (the same build for every value), or at compile time (a build
# per value: the study's recipe, see params.py). {} in a text is the value.
RUNTIME_USES = ("flag", "file", "env")
COMPILE_USES = ("cmake", "make", "template", "script", "branch", "patch")  # (branch: the code's branch, tag or commit;
# patch: the value filled into the study's patches named, [[patch]]; a value without such a use: into every patch)
REF_RE = re.compile(r"[\w][\w./+@-]*")
USE_KEYS = {"value", "as", "text", "file", "lang", "patches", "code"}
USE_DEFAULT_TEXT = {"flag": "--{name} {}", "file": "{name} = {}", "env": "{name}", "cmake": "-D{name}={}", "make": "{name}={}",
                    "template": "@{name}@", "branch": "{}", "patch": "{{name}}"}
# Profilers ([profile]): {profile} in the job script is the tool and its options in the runs profiled (else empty);
# their reports are copied back. %q{VAR} is the tool's (an environment variable in the report's name).
# A report per rank, whatever the launcher (srun, mpirun, none): %p, the process's id (SLURM_PROCID: only srun sets it);
# per_rank: the tool names them per rank itself.
PROFILERS = {
  "nsys": {"label": "NVIDIA Nsight Systems", "exe": "nsys",
           "options": "profile --trace=cuda,nvtx,mpi,osrt --output=profile.%p --force-overwrite=true",
           "collect": ["*.nsys-rep", "*.qdrep"]},
  "ncu": {"label": "NVIDIA Nsight Compute", "exe": "ncu",
          "options": "--set full --export profile.%p --force-overwrite", "collect": ["*.ncu-rep"]},
  # (AMD, ROCm: each writes a directory, copied back whole; %p, %h: rocprofv3's process id, host)
  "rocprofv3": {"label": "AMD ROCprofiler (rocprofv3)", "exe": "rocprofv3",
                "options": "--runtime-trace --stats --output-format csv pftrace -d rocprof/%h.%p --", "collect": ["rocprof"]},
  "rocprof-sys": {"label": "AMD ROCm Systems Profiler (rocprof-sys)", "exe": "rocprof-sys-sample",
                  "options": "-o rocprof-sys --", "collect": ["rocprof-sys", "rocprofsys-*-output"], "per_rank": True},
  "rocprof-compute": {"label": "AMD ROCm Compute Profiler (rocprof-compute)", "exe": "rocprof-compute",
                      "options": "profile -n profile --", "collect": ["workloads"], "per_rank": True},
  "custom": {"label": "another tool", "exe": None, "options": "", "collect": []}}
PROFILE_KEYS = {"tool", "command", "options", "setup", "runs", "collect"}
PER_RANK = re.compile(r"%q\{|%p|RANK|PROCID")  # (a report's name with a part per rank)


def profile_command(tool: str, d: dict) -> str:
  """[profile]'s command: command (the whole, the tool's name first), else as before: options (custom: the whole;
  else the tool's, after its name; else its default ones)."""
  command, options = str(d.get("command") or "").strip(), str(d.get("options") or "").strip()
  if command or tool == "custom":
    return command or options
  return f"{PROFILERS[tool]['exe']} {options or PROFILERS[tool]['options']}" if tool in PROFILERS else options


ENV_NAME = re.compile(r"[A-Za-z_]\w*")
NAME_RE = re.compile(r"[\w][\w.-]*")
TRIAL = "#trial"  # a study's trial runs: in the state under NAME#trial (not a study name: # is not in one)
KEPT = "#kept:"  # a kept trial (the trial runs as they were before others replaced them): NAME#kept:K, K = 1, 2 …


def split_key(key: str) -> tuple[str, bool | str]:
  """(study name, trial) of a study's key in the state (its runs): NAME (False), NAME#trial (True) or NAME#kept:K
  ("kept:K")."""
  if key.endswith(TRIAL):
    return key[:-len(TRIAL)], True
  m = re.fullmatch(r"(.+)#kept:(\d+)", key)
  return (m[1], f"kept:{m[2]}") if m else (key, False)


def kept_of(trial) -> int | None:
  """K of a kept trial ("kept:K"), None of anything else (False, True: the current trial)."""
  m = re.fullmatch(r"kept:(\d+)", trial) if isinstance(trial, str) else None
  return int(m[1]) if m else None
# {name}, {code.name}, {name[0]} (a part of 4x4x2), and {{name}}: {name} as it is; never ${VAR} (the shell's)
# {CODE:VARIANT.prefix}: of one build of a code that has several in a run (a run group; .env .prefix .build .src .variant)
BUILD_NAME = r"[A-Za-z_][\w-]*:[\w-]+\.(?:env|prefix|build|src|variant)"
STUDY_PH = re.compile(rf"(?<!\$)\{{\{{((?:{BUILD_NAME}|[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)(?:\[\d+\])?)\}}\}}"
                      rf"|(?<!\$)\{{({BUILD_NAME}|[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)(?:\[(\d+)\])?\}}")
# {nodes_grid[0] * node_ranks[0]}: arithmetic of values (their parts, numbers; + - * / // % **, ( ), min() …) in
# one placeholder; {{…}} writes it as it is. Only names, numbers, those signs inside (not ${…}, {a,b}, {1..3}, awk's)
EXPR_IN = r"[\w \t\[\]().,+\-*/%]*[-+*/%(][\w \t\[\]().,+\-*/%]*"
# a placeholder of either kind: groups 1, 2 an expression ({{…}}, {…}), then STUDY_PH's 3, 4, 5
ANY_PH = re.compile(rf"(?<!\$)\{{\{{({EXPR_IN})\}}\}}|(?<![$\{{])\{{({EXPR_IN})\}}(?!\}})|" + STUDY_PH.pattern)
EXPR_NAME = re.compile(r"\b([A-Za-z_]\w*)(?:\[(\d+)\])?(?!\s*\(|\w)")
SCALING_KINDS = ("strong", "weak")
RUN_SCRIPT = "job.sh"  # (the job script of a run, in its directory)
SHARED_SCOPES = ("point", "target", "study")  # ({shared_dir}: the repeats of a point on a machine; its points; the study's runs there)
ENV_FILE = "shipyard.env.sh"  # (in a run's directory: its environment, to source by hand on the machine)
RESERVED_FILES = {RUN_SCRIPT, "stdout", "stderr", "shipyard-run.txt", "shipyard.exit", "shipyard.started", "shipyard.cancel", ENV_FILE, CAPTURES}
# sbatch options of the job script that shipyard sets itself (an array per group of runs): left out
OWN_OPTIONS = {"--array", "--output", "--error", "--job-name", "--chdir", "--comment", "--parsable", "--wait", "--test-only"}
SHORT_OPTIONS = {"-N": "--nodes", "-n": "--ntasks", "-t": "--time", "-c": "--cpus-per-task", "-p": "--partition",
                 "-A": "--account", "-o": "--output", "-e": "--error", "-J": "--job-name", "-a": "--array", "-D": "--chdir",
                 "-G": "--gpus", "-q": "--qos", "-C": "--constraint", "-W": "--wait", "-w": "--nodelist", "-x": "--exclude"}
ALWAYS_COLLECT = ["stdout", "stderr", "shipyard-run.txt", "shipyard.exit", CAPTURES]
# {env} in the job script: the environment of the run (the build's env.sh, the run settings of machine, environment,
# codes and study, the variables they must set), on a line of its own, before the first launch; the environment's name
# (MACHINE%ENV: ENV) is {env_name} there (in the configuration's texts it stays {env})
ENV_TOKEN = "\x00shipyard-env\x00"
ENV_PH = re.compile(r"(?<![$\{])\{env\}(?!\})")
CODE_ENV_PH = re.compile(r"(?<![$\{])\{([A-Za-z_][\w-]*)\.env\}(?!\})")  # ({CODE.env}: a run of several codes)
BUILD_PH = re.compile(r"(?<![$\{])\{(prefix|build|src)\}")  # (of the build: a run of several codes has one per code)
SLOT_ENV_PH = re.compile(r"(?<![$\{])\{([A-Za-z_][\w-]*(?::[\w-]+)?)\.env\}(?!\})")  # ({CODE.env}, {CODE:VARIANT.env})
ONE_BUILD_PH = re.compile(r"(?<![$\{])\{([A-Za-z_][\w-]*):([\w-]+)\.(env|prefix|build|src|variant)\}(?!\})")  # ({CODE:VARIANT.…})


def multi_inst(insts) -> str:
  """The instance of a run of several builds (a run group): each build's, CODE:INSTANCE|CODE:INSTANCE (a code
  twice: two of its variants). insts: {code: instance} or [(code, instance)]."""
  return "|".join(f"{c}:{i}" for c, i in (insts.items() if isinstance(insts, dict) else insts))


def split_multi(inst) -> list[tuple[str, str]] | None:
  """[(code, instance)] of a run of several builds (a run group; of one of them: CODE:INSTANCE|, a trial of
  some codes only); None: a run of one."""
  if not inst or "|" not in inst:
    return None
  return [tuple(x.split(":", 1)) for x in inst.split("|") if x]


def build_slots(pairs, several=()) -> list[tuple[str, str, str]]:
  """[(slot, code, instance)] of a run of several builds: the slot names each build, its code (one build of the
  code in the run) or CODE:VARIANT (several: each a variant of it; or its run group has several, several: those
  codes, a trial of some of them only)."""
  n = Counter(c for c, _ in pairs)
  return [(c if n[c] == 1 and c not in several else f"{c}:{split_instance(i)[0]}", c, i) for c, i in pairs]


def build_id(code: str, variant: str) -> str:
  """A build of a study by name (run groups): CODE:VARIANT."""
  return f"{code}:{variant}"


def env_token(code: str | None = None) -> str:
  """What {env} ({CODE.env}: of that code, in a run of several codes) is until put_env puts its lines in."""
  return ENV_TOKEN if code is None else f"\x00shipyard-env:{code}\x00"


def block_lines(lines: list[str], at: int = 0) -> list[list[str]]:
  """The names of the # shipyard: for blocks each line is in (innermost last)."""
  out, stack = [], []
  for x in lines[at:]:
    m = BLOCK_FOR.match(x.rstrip("\r\n"))
    if m:
      stack.append([y for y in re.split(r"[,\s]+", m[1]) if y])
    elif BLOCK_END.match(x.rstrip("\r\n")) and stack:
      stack.pop()
    out.append([n for names in stack for n in names])
  return out


def codes_env_problem(text: str, codes: list[str], several=(), builds=(), all_codes=()) -> str | None:
  """What is wrong with the environments of a job script whose runs run several builds (None: nothing): each code
  its {CODE.env} on a line of its own, before the first line that runs its build ({CODE.build}, {CODE.prefix}),
  which some line does; no {env}, {prefix}, {build} or {src} without the code (which one's?). several: the codes
  with several builds in each run (several variants): their placeholders only in a # shipyard: for CODE block
  (written once per build), each block with its {CODE.env} before it runs the build; or each build by name,
  {CODE:VARIANT.env} before {CODE:VARIANT.prefix} (builds: [(code, variant)] of the runs)."""
  lines = text.splitlines()
  i0 = script_header_end(lines)
  inside = [[]] * i0 + block_lines(lines, i0)
  i = script_header_end(lines)
  if any(ENV_PH.search(x) or SLOT_ENV_PH.search(x) for x in lines[:i]):
    return "the job script: the environments ({CODE.env}) are not for the #SBATCH lines: each on a line of its own below them"
  body = [(n, lines[n]) for n in range(i, len(lines)) if not lines[n].lstrip().startswith("#")]
  for n, x in body:
    if ENV_PH.search(x):
      return (f"the job script, line {n + 1}: {{env}}: each run runs several builds (a run group: {', '.join(codes)}), each "
              f"with its own environment: {', '.join('{' + c + '.env}' for c in codes)} instead")
    m = BUILD_PH.search(x)
    if m:
      return (f"the job script, line {n + 1}: {{{m[1]}}}: each run has several builds (a run group: {', '.join(codes)}): which one's? "
              f"{' or '.join('{' + c + '.' + m[1] + '}' for c in codes)}")
    m = CODE_ENV_PH.search(x)
    if m and m[1] not in codes:
      return other_code_problem(n, m[0], m[1], f"the runs of {' + '.join(f'{c}:{v}' for c, v in builds) or ', '.join(codes)}") if m[1] in all_codes else \
        f"the job script, line {n + 1}: {{{m[1]}.env}}: {m[1]} is not a code of the study ({', '.join(codes)})"
    for m in ONE_BUILD_PH.finditer(x):  # ({CODE:VARIANT.…}: a build of these runs, of a code with several here)
      if m[1] not in codes and m[1] in all_codes:
        return other_code_problem(n, m[0], m[1], f"the runs of {' + '.join(f'{c}:{v}' for c, v in builds) or ', '.join(codes)}")
      if m[1] not in codes:
        return f"the job script, line {n + 1}: {m[0]}: {m[1]} is not a code of these runs ({', '.join(codes)})"
      if (m[1], m[2]) not in builds:
        return (f"the job script, line {n + 1}: {m[0]}: {m[1]}:{m[2]} is not a build of these runs (they run "
                f"{', '.join(f'{c}:{v}' for c, v in builds)})")
      if m[1] not in several:
        return f"the job script, line {n + 1}: {m[0]}: these runs have one build of {m[1]}: {{{m[1]}.{m[3]}}}"
  for c in several:
    named = [(n, m) for n in range(i0, len(lines)) if not lines[n].lstrip().startswith("#")
             for m in ONE_BUILD_PH.finditer(lines[n]) if m[1] == c]  # ({CODE:VARIANT.…}: each build by name)
    if named:
      if any(c in inside[n] for n, _ in named):
        n, m = next((n, m) for n, m in named if c in inside[n])
        return (f"the job script, line {n + 1}: {m[0]} inside a # shipyard: for {c} block (written once per build): there "
                f"{{{c}.{m[3]}}}, that build's")
      if any(BLOCK_FOR.match(x) and c in re.split(r"[,\s]+", BLOCK_FOR.match(x)[1]) for x in lines[i0:]):
        return (f"the job script: the builds of {c} either in a # shipyard: for {c} block (once per build) or each by name "
                f"({{{c}:VARIANT.env}} …), not both")
      for v in [v for x, v in builds if x == c]:
        b = f"{c}:{v}"
        at = [n for n, m in named if m[2] == v and m[3] == "env"]
        runs = [n for n, m in named if m[2] == v and m[3] in ("prefix", "build")]
        if not runs:
          return (f"the job script runs nothing of {b} (each build of {c} by name: a line {{{b}.env}}, then e.g. "
                  f"{{launcher}} {{{b}.prefix}}/bin/program)")
        if not at:
          return f"the job script loads no environment of {b}: a line {{{b}.env}} before its first launch (line {runs[0] + 1})"
        bad = next((n for n in at if lines[n].strip() != f"{{{b}.env}}"), None)
        if bad is not None:
          return f"the job script, line {bad + 1}: {{{b}.env}} stands on a line of its own (it is several lines)"
        if runs[0] < at[0]:
          return f"the job script, line {runs[0] + 1} runs {b} before its environment is loaded ({{{b}.env}} on line {at[0] + 1})"
    own = re.compile(rf"(?<![$\{{]){{{re.escape(c)}\.(env|prefix|build|src|variant)}}")
    blocks, cur = [], None
    for n in range(i0, len(lines)):
      if BLOCK_FOR.match(lines[n]) and c in inside[n] and c not in (inside[n - 1] if n else []):
        cur = {"start": n, "env": [], "runs": []}
        blocks.append(cur)
      m = own.search(lines[n])
      if not m or lines[n].lstrip().startswith("#"):
        continue
      if c not in inside[n]:
        return (f"the job script, line {n + 1}: {m[0]}: each run has several builds of {c} (several variants): which one's? "
                f"{' or '.join(f'{{{c}:{v}.{m[1]}}}' for x, v in builds if x == c) or f'{{{c}:VARIANT.{m[1]}}}'}, or inside a "
                f"# shipyard: for {c} block (written once per build, {m[0]} that build's)")
      if m[1] == "env":
        cur["env"].append(n)
      if re.search(rf"(?<![$\{{]){{{re.escape(c)}\.(?:prefix|build)}}", lines[n]):
        cur["runs"].append(n)
    if named:
      continue
    if not any(b["runs"] for b in blocks):
      ex = next((f"{c}:{v}" for x, v in builds if x == c), f"{c}:VARIANT")
      return (f"the job script runs nothing of {c}: each of its builds by name ({{{ex}.env}}, then e.g. {{launcher}} "
              f"{{{ex}.prefix}}/bin/program), or a # shipyard: for {c} block (once per build of {c}) with {{{c}.env}} and "
              f"e.g. {{launcher}} {{{c}.prefix}}/bin/program")
    for b in blocks:
      if b["runs"] and not b["env"]:
        return f"the job script, line {b['start'] + 1}: the # shipyard: for {c} block runs {c} but loads no environment: a line {{{c}.env}} before its first launch"
      bad = next((n for n in b["env"] if lines[n].strip() != f"{{{c}.env}}"), None)
      if bad is not None:
        return f"the job script, line {bad + 1}: {{{c}.env}} stands on a line of its own (it is several lines)"
      if b["runs"] and b["runs"][0] < b["env"][0]:
        return f"the job script, line {b['runs'][0] + 1} runs {c} before its environment is loaded ({{{c}.env}} on line {b['env'][0] + 1})"
  for c in [c for c in codes if c not in several]:
    at = [n for n, x in body if any(m[1] == c for m in CODE_ENV_PH.finditer(x))]
    runs = [n for n, x in body if re.search(rf"(?<![$\{{]){{{re.escape(c)}\.(?:prefix|build)}}", x)]
    if not runs:
      return f"the job script runs nothing of {c} (each run has its build: e.g. {{launcher}} {{{c}.prefix}}/bin/program)"
    if not at:
      return (f"the job script loads no environment of {c}: add a line {{{c}.env}} before its first launch (line {runs[0] + 1}; "
              f"it is the build's env.sh and the run settings of machine, environment, code and study); until then its runs are not submitted")
    bad = next((n for n in at if lines[n].strip() != f"{{{c}.env}}"), None)
    if bad is not None:
      return f"the job script, line {bad + 1}: {{{c}.env}} stands on a line of its own (it is several lines)"
    if runs[0] < at[0]:
      return (f"the job script, line {runs[0] + 1} runs {c} before its environment is loaded ({{{c}.env}} on line {at[0] + 1}): "
              f"move {{{c}.env}} above it")
  return None


def env_levels(text: str, several=()) -> list[str]:
  """Warnings: two environments ({CODE.env}) loaded in the same shell (one after the other: the second over the
  first, its modules and variables mixed in); each in a subshell of its own, ( … ), keeps them apart. several: the
  codes with several builds in a run: their # shipyard: for CODE block is written once per build, so its {CODE.env}
  needs a subshell inside the block."""
  stack, seen, out, k, opened = [0], {}, [], 0, {}
  for n, line in enumerate(text.splitlines()):
    x = line.strip()
    m = BLOCK_FOR.match(line)
    if m:
      for c in re.split(r"[,\s]+", m[1]):
        if c in several:
          opened[c] = len(stack)
    elif BLOCK_END.match(line):
      opened = {c: d for c, d in opened.items() if d != len(stack)} if opened else opened
    if x.startswith("#"):
      continue
    for e in SLOT_ENV_PH.finditer(line):
      if e[1] in opened and len(stack) == opened[e[1]]:
        out.append(f"the job script, line {n + 1}: {{{e[1]}.env}} is loaded once per build of {e[1]} (# shipyard: for {e[1]}), each in "
                   f"the same shell as the one before: inside the block, a subshell around it and its launch (a line ( before, ) after)")
    if x.startswith(")"):
      if len(stack) > 1:
        stack.pop()
      x = x[1:].strip()
    for m in SLOT_ENV_PH.finditer(line):
      where = tuple(stack)
      for c, (other, ln) in seen.items():
        if other == where and c != m[1]:
          out.append(f"the job script, line {n + 1}: {{{m[1]}.env}} is loaded in the same shell as {{{c}.env}} (line {ln}): "
                     f"the environment of {c} is still there (modules, variables); give each a subshell of its own: ( … )")
      seen[m[1]] = (where, n + 1)
    if x == "(" or x.endswith("(") and not x.endswith("$(") or x.startswith("( "):
      k += 1
      stack.append(k)
      if x.endswith(")"):
        stack.pop()
  return out
LAUNCH_PH = re.compile(r"(?<![$\{])\{(?:launcher|srun|prefix|build|[A-Za-z_][\w-]*(?::[\w-]+)?\.(?:prefix|build))\}")


def other_code_problem(n: int, ph: str, code: str, runs: str) -> str:
  return (f"the job script, line {n + 1}: {ph}: {runs} have no build of {code}: {code}'s lines in a # shipyard: for {code} block "
          f"(… # shipyard: end), written only into the runs that have a build of {code}")


def env_problem(text: str, codes=(), own: str | None = None) -> str | None:
  """What is wrong with the {env} of a job script (None: nothing): none at all, in the #SBATCH lines, not on a line
  of its own, or after a line that launches ({launcher}, a program of a build). codes: the study's; own: the code
  of the build that runs alone: another's environment outside its block ({CODE.env}: these runs have none)."""
  lines = text.splitlines()
  i = script_header_end(lines)
  for n in range(i, len(lines)):
    if lines[n].lstrip().startswith("#"):
      continue
    m = next((m for m in SLOT_ENV_PH.finditer(lines[n]) if m[1].split(":")[0] in codes and m[1].split(":")[0] != own), None)
    if m:
      return other_code_problem(n, m[0], m[1].split(":")[0], f"the runs of {own} alone" if own else "these runs")
  if any(ENV_PH.search(x) for x in lines[:i]):
    return "the job script: {env} (the environment of the run) is not for the #SBATCH lines: put it on a line of its own below them"
  at = [n for n in range(i, len(lines)) if ENV_PH.search(lines[n])]
  if not at:
    return ("the job script loads no environment: add a line {env} before the first launch (it is the build's env.sh and the "
            "run settings of machine, environment, code and study); until then its runs are not submitted")
  bad = next((n for n in at if lines[n].strip() != "{env}"), None)
  if bad is not None:
    return f"the job script, line {bad + 1}: {{env}} stands on a line of its own (it is several lines)"
  first = next((n for n in range(i, len(lines)) if LAUNCH_PH.search(lines[n]) and not lines[n].lstrip().startswith("#")), None)
  if first is not None and first < at[0]:
    return (f"the job script, line {first + 1} launches before the environment is loaded ({{env}} on line {at[0] + 1}): "
            "move {env} above it")
  return None


def env_block(env_sh: str, run_env: list[str], requires: list[str], code: str | None = None) -> list[str]:
  """The lines {env} is: the build's env.sh, the run settings, a stop if a variable they must set is not set, and a
  record of the environment as it then is (shipyard-run.txt, in the directory it runs in). code: {CODE.env}, of a
  run of several codes: added to the record (put_env: the first in the job script begins it)."""
  name = f"{{{code}.env}}" if code else "{env}"  # ({CODE:VARIANT.env}: of that build, also written by a # shipyard: for CODE block)
  out = [f"# {name}: the build's environment (its env.sh), then the run settings (machine, environment, codes, study)",
         f"source {shlex.quote(env_sh)}", *run_env]
  out += [f'[ -n "${{{v}+x}}" ] || {{ echo "[shipyard] run environment: {v} is not set (requires_run_env)" >&2; exit 3; }}'
          for v in requires]
  out.append('{ echo "nodes: ${SLURM_JOB_NODELIST:-$(hostname)}"; [ -z "${SLURM_JOB_ID:-}" ] || echo "job: ${SLURM_ARRAY_JOB_ID:-$SLURM_JOB_ID}'
             '${SLURM_ARRAY_TASK_ID:+_$SLURM_ARRAY_TASK_ID}"; echo "modules: $(module -t list 2>&1 | tr \'\\n\' \' \')"; '
             'echo "--- environment"; env | sort; } > shipyard-run.txt 2>/dev/null || :')
  if code:  # (each code's environment in the record, after the others')
    out[-1] = out[-1].replace("{ echo \"nodes:", f"{{ echo \"=== {code}\"; echo \"nodes:").replace("> shipyard-run.txt", ">> shipyard-run.txt")
  return out


def put_env(text: str, block) -> str:
  """A job script filled with ENV_TOKEN for {env} (env_token(CODE) for {CODE.env}): each such line becomes the block
  (block: its lines, or {token: lines}), indented as the line was."""
  blocks = block if isinstance(block, dict) else {ENV_TOKEN: block}
  out, begun = [], False  # (the record of the environment: the first block in the script begins it, the others add to it)
  for line in text.splitlines(keepends=True):
    tok = next((k for k in blocks if k in line), None)
    if tok is None:
      out.append(line)
      continue
    pre, _, rest = line.partition(tok)
    if pre.strip() or rest.strip():
      raise ValueError("the job script: {env} stands on a line of its own (it is several lines)")
    for x in blocks[tok]:
      if x.endswith("shipyard-run.txt 2>/dev/null || :"):
        x = x.replace(">> shipyard-run.txt", "> shipyard-run.txt") if not begun else x
        begun = True
      out.append(pre + x + "\n")
  return "".join(out)


# A block of the job script that shipyard writes once per value of values in one run (one_run): its lines with that
# value's placeholders; outside such a block such a value is all of them, separated by spaces (for a loop of one's own)
BLOCK_FOR = re.compile(r"^[ \t]*#[ \t]*shipyard:[ \t]*for[ \t]+(.*?)[ \t]*$")
BLOCK_END = re.compile(r"^[ \t]*#[ \t]*shipyard:[ \t]*end[ \t]*$")


def outside_blocks_of(text: str, code: str) -> bool:
  """Whether a job script uses the code's placeholders ({CODE.env}, {CODE.prefix} …) outside its # shipyard: for
  CODE blocks (a run without a build of the code could not leave them out)."""
  def uses(nodes):
    for x in nodes:
      if isinstance(x, str):
        if re.search(r"(?<!\{)\{" + re.escape(code) + r"[.:]", x):
          return True
      elif code not in x["names"] and uses(x["body"]):
        return True
    return False
  return uses(script_blocks(text.splitlines(keepends=True)))


def script_blocks(lines: list[str], at: int = 0) -> list:
  """The body of a job script as blocks: [line | {names, body, line, n}] (n: its line number, from at)."""
  root, stack = [], []
  cur = root
  for k, line in enumerate(lines):
    bare = line.rstrip("\r\n")
    m = BLOCK_FOR.match(bare)
    if m:
      names = [x for x in re.split(r"[,\s]+", m[1]) if x]
      if not names:
        raise ValueError(f"the job script, line {at + k + 1}: # shipyard: for NAME (a value in one run)")
      node = {"names": names, "body": [], "line": line, "n": at + k + 1}
      cur.append(node)
      stack.append(cur)
      cur = node["body"]
    elif BLOCK_END.match(bare):
      if not stack:
        raise ValueError(f"the job script, line {at + k + 1}: # shipyard: end without a # shipyard: for before it")
      cur = stack.pop()
    else:
      cur.append(line)
  if stack:
    open_ = next(x for x in reversed(stack[-1]) if isinstance(x, dict))
    raise ValueError(f"the job script, line {open_['n']}: # shipyard: for {' '.join(open_['names'])} without its # shipyard: end")
  return root


def block_names(nodes: list) -> set[str]:
  return {n for x in nodes if isinstance(x, dict) for n in x["names"] + sorted(block_names(x["body"]))}


# A line of the job script not written into these runs (a block of a code they have not, the head and end of a
# block written once as it is): kept as a comment of its own while the script is checked and filled (the line
# numbers stay those of the file), then dropped.
SKIP_LINE = "#\x01shipyard-skip"


def drop_skipped(text: str) -> str:
  return re.sub(r"(?m)^[ \t]*" + re.escape(SKIP_LINE) + r"[^\n]*\n?", "", text)


def unit_script(text: str, codes, unit, several=(), inrun=(), known=(), own: str | None = None) -> str:
  """The job script as the runs of a unit see it (a build alone, a run group): a # shipyard: for block is written once
  per value of its runs. A block of a code (# shipyard: for CODE): left out where the runs have no build of the code,
  written once as it is where they have one, kept (once per build) where they have several. A block of values
  not in one run (known: the study's values): written once as it is, with the run's. own: the code of a build that
  runs alone, whose {CODE.env}, {CODE.prefix}, {CODE.build}, {CODE.src}, {CODE.variant} are {env}, {prefix} …"""
  out, stack = [], []  # (each open block: keep, open (written once, as it is) or drop)
  for k, line in enumerate(text.splitlines(keepends=True)):
    bare = line.rstrip("\r\n")
    ind = bare[:len(bare) - len(bare.lstrip())]
    dropped = "drop" in stack
    m = BLOCK_FOR.match(bare)
    if m:
      names = [x for x in re.split(r"[,\s]+", m[1]) if x]
      cs = [n for n in names if n in codes]
      if cs and len(names) > 1 and not dropped:
        raise ValueError(f"the job script, line {k + 1}: # shipyard: for {', '.join(names)}: a block of a code names the code alone "
                         f"(# shipyard: for {cs[0]}; values in one run: a block of their own inside it)")
      act = ("drop" if dropped else "drop" if cs[0] not in unit else "keep" if cs[0] in several else "open") if cs else \
            "open" if not dropped and names and all(n in known and n not in inrun for n in names) else "drop" if dropped else "keep"
      stack.append(act)
      out.append(line if act == "keep" else ind + SKIP_LINE + "\n")
    elif BLOCK_END.match(bare) and stack:
      act = stack.pop()
      out.append(line if act == "keep" else ind + SKIP_LINE + "\n")
    else:
      out.append(ind + SKIP_LINE + "\n" if dropped else line)
  res = "".join(out)
  if own:
    res = re.sub(r"(?<![$\{])\{" + re.escape(own) + r"\.(env|prefix|build|src|variant)\}(?!\})", r"{\1}", res)
  return res


def ph_names(text: str) -> set[str]:
  """The names a text's placeholders use ({a}, {a[0]}, {a * b})."""
  out = set()
  for m in ANY_PH.finditer(str(text)):
    if m[2] is not None:
      out |= {n for n, _ in EXPR_NAME.findall(m[2])}
    elif m[4] is not None:
      out.add(m[4])
  return out
FINAL = ("completed", "failed", "timeout", "oom", "node_fail", "cancelled", "preempted", "lost")
FAILED = tuple(s for s in FINAL if s != "completed")


def study_files(cfg: Config) -> list[Path]:
  """The study files the configuration registers (studies = [globs])."""
  out = []
  for pattern in cfg.study_patterns:
    for f in sorted(glob.glob(str(pattern))):
      if Path(f).resolve() not in [p.resolve() for p in out]:
        out.append(Path(os.path.normpath(f)))
  return out


def time_hours(t) -> float | None:
  """Slurm's time limit (minutes, MM:SS, HH:MM:SS, D-HH, D-HH:MM, D-HH:MM:SS) in hours."""
  t = str(t or "").strip()
  if not t:
    return None
  days = 0
  if "-" in t:
    d, t = t.split("-", 1)
    days = int(d)
    parts = [int(x) for x in t.split(":")] + [0, 0]
    h, m, s = parts[:3]
  else:
    parts = [int(x) for x in t.split(":")]
    h, m, s = {1: (0, parts[0], 0), 2: (0, *parts), 3: tuple(parts)}.get(len(parts), (0, 0, 0))
  return days * 24 + h + m / 60 + s / 3600


def zip_groups(z, where="") -> dict[str, dict]:
  """[zip] as {group: {name: values}}: its lists one group ("": the [zip] of old), each table a group of its own
  ([zip.A])."""
  out, plain = {}, {}
  for k, v in (z or {}).items():
    if isinstance(v, dict):
      if not re.fullmatch(r"[\w-]+", str(k)):
        raise ValueError(f"{where}: [zip.{k}]: a group's name: letters, digits, _ and -")
      out[str(k)] = dict(v)
    else:
      plain[k] = v
  return ({"": plain} if plain else {}) | out


def parts_of(v) -> list[str]:
  """The parts of a value like 4x4x2 (or a list); a single value is one part."""
  if isinstance(v, (list, tuple)):
    return [value_text(x) for x in v]
  return [x for x in re.split(r"[x\s,]+", str(v).strip()) if x]


def number(x, where: str):
  """A number of a size: whole ones stay whole (1e6: 1000000)."""
  if isinstance(x, bool):
    raise ValueError(f"{where}: {x!r} is not a number")
  if isinstance(x, (int, float)):
    v = x
  else:
    try:
      v = float(str(x).strip())
    except ValueError:
      raise ValueError(f"{where}: {x!r} is not a number") from None
  return int(v) if float(v).is_integer() else v


def size_value(xs: list):
  """A size as a point value: a number, or AxBxC."""
  return xs[0] if len(xs) == 1 else "x".join(value_text(x) for x in xs)


GRID_RE = re.compile(r"\s*[^\sx,]+(?:\s*x\s*[^\sx,]+)*\s*")  # (2x2x1: no x at an end, none doubled)


def grid_parts(v, where: str, what: str) -> list[str]:
  """The parts of a grid of the scaling (2x2x1); x1x2 (an x too many), 2xx2: an error."""
  if not isinstance(v, (list, tuple, int, float)) and not GRID_RE.fullmatch(str(v)):
    raise ValueError(f"{where}: {value_text(v)!r}: {what}")
  return parts_of(v)


def counts_of(v, where: str) -> list[int]:
  """A count of the scaled resource: a whole number, or a grid (2x2x1: 4, split per direction)."""
  what = "a whole number (4) or a grid (2x2x1)"
  try:
    out = [int(x) for x in grid_parts(v, where, what)]
  except ValueError:
    out = []
  if not out or any(x < 1 for x in out):
    raise ValueError(f"{where}: {value_text(v)!r}: a whole number (4) or a grid (2x2x1)")
  return out


def time_hours_or_none(t) -> float | None:
  try:
    return time_hours(t)
  except (ValueError, TypeError):
    return None


def script_header_end(lines: list[str]) -> int:
  """The index of a script's first command (or # shipyard: for/end, a block of the body): sbatch reads #SBATCH lines
  up to there."""
  for i, line in enumerate(lines):
    if line.strip() and not line.lstrip().startswith("#") or BLOCK_FOR.match(line.rstrip("\r\n")) or BLOCK_END.match(line.rstrip("\r\n")):
      return i
  return len(lines)


def sbatch_options(head: str) -> tuple[list[str], list[str]]:
  """(options, left out) of the #SBATCH lines of a script's header, each as --name=value (or --flag); left out: what
  shipyard sets itself (OWN_OPTIONS)."""
  out, dropped = [], []
  for m in re.finditer(r"^#SBATCH\s+(.*)$", head, re.M):
    try:
      toks = shlex.split(m[1], comments=True)
    except ValueError:
      toks = m[1].split()
    i = 0
    while i < len(toks):
      t = toks[i]
      i += 1
      if t.startswith("--"):
        name, eq, val = t.partition("=")
      elif t.startswith("-") and len(t) >= 2:
        name, val = SHORT_OPTIONS.get(t[:2], t[:2]), t[2:].lstrip("=")
        eq = "=" if val else ""
      else:
        continue
      if not eq and i < len(toks) and not toks[i].startswith("-"):
        val, eq = toks[i], "="
        i += 1
      if eq and re.search(r'[\s\"\'$]', val):
        val = shlex.quote(val)
      o = f"{name}={val}" if eq else name
      (dropped if name in OWN_OPTIONS else out).append(o)
  return out, dropped


def merge_options(opts: list[str]) -> list[str]:
  """sbatch options in order: an option given again replaces the earlier one."""
  out = {}
  for o in opts:
    name = o.split("=", 1)[0].strip()
    name = SHORT_OPTIONS.get(name, name)
    out.pop(name, None)
    out[name] = o
  return list(out.values())


def resources_of(opts: list[str]) -> dict:
  """{nodes, ntasks, ntasks_from, time} of sbatch options (what the node-hours are estimated from, and {nodes},
  {ntasks}). ntasks_from: what gives the number of tasks, as Slurm counts them; None: nothing does (then ntasks is
  the nodes, a guess: with GPUs but no tasks per GPU, or no #SBATCH lines at all)."""
  d = {}
  for o in opts:
    k, _, v = o.partition("=")
    d[k] = v.strip("\"'")
  whole = lambda x: int(re.match(r"\d+", x)[0]) if x and re.match(r"\d+", x) else None  # noqa: E731
  count = lambda x: int(re.search(r"(\d+)$", x)[1]) if x and re.search(r"(\d+)$", x) else None  # noqa: E731  (--gpus=a100:4)
  nodes = whole(d.get("--nodes")) or 1
  tpn, gpus, gpn, gpt = whole(d.get("--ntasks-per-node")), count(d.get("--gpus")), count(d.get("--gpus-per-node")), whole(d.get("--gpus-per-task"))
  if whole(d.get("--ntasks")):
    ntasks, src = whole(d["--ntasks"]), "--ntasks"
  elif tpn:
    ntasks, src = nodes * tpn, "--nodes × --ntasks-per-node"
  elif gpt and gpus:
    ntasks, src = max(1, gpus // gpt), "--gpus / --gpus-per-task"
  elif gpt and gpn:
    ntasks, src = max(1, nodes * gpn // gpt), "--nodes × --gpus-per-node / --gpus-per-task"
  elif "--nodes" in d and not (gpus or gpn):
    ntasks, src = nodes, "--nodes (one task per node)"
  else:
    ntasks, src = nodes, None
  return {"nodes": nodes, "ntasks": ntasks, "ntasks_from": src, "time": d.get("--time")}


class Study:
  """A study as its files define it. Raises ValueError for what is wrong with the definition itself; problems
  of single points (a check that fails, a value that does not divide) are collected in problems."""

  def __init__(self, path: Path, cfg: Config):
    self.path, self.dir = Path(path), Path(path).parent
    try:
      self.data = d = tomllib.loads(self.path.read_text())
    except tomllib.TOMLDecodeError as e:
      raise ValueError(f"{self.path}: {e}") from None
    self.mtime = self.path.stat().st_mtime
    if "on" in d:  # (the study's run settings per machine, [on."M"]: gone; the configuration's per machine stay)
      raise ValueError(f"{self.path}: [on.\"MACHINE\"] is no longer read: a machine's sbatch options, env lines and launch "
                       f"command go in the configuration (Configuration → Runs: the machine's or its environment's)")
    unknown = set(d) - STUDY_KEYS
    if unknown:
      raise ValueError(f"{self.path}: unknown key(s) {', '.join(sorted(unknown))} (allowed: {', '.join(sorted(STUDY_KEYS))})")
    self.name = str(d.get("name") or self.dir.name)
    if not NAME_RE.fullmatch(self.name):
      raise ValueError(f"{self.path}: name {self.name!r}: letters, digits, _, - and . (not first)")
    # its runs: in the state's runs under key, in runs_dir (copied back) and <root>/studies/NAME/<remote>runs on the
    # machines; a trial run (as_trial): of its own, never in the real runs' results
    self.key, self.trial, self.runs_dir, self.remote, self.kept = self.name, False, self.dir / "runs", "", None
    self.read = []  # (the files of the study read besides study.toml: the job script, patches; changed: read anew)
    if not isinstance(d.get("title", ""), str):
      raise ValueError(f"{self.path}: title = a text (the name shown)")
    self.title = d.get("title", "").strip() or self.name  # (the name shown: any text, changed freely; name is its id)
    self.description = str(d.get("description", ""))
    if not isinstance(d.get("tasks", ""), (str, int)) or isinstance(d.get("tasks"), bool):
      raise ValueError(f"{self.path}: tasks = the number of tasks of a run (MPI ranks), e.g. \"{{gpus}}\" or \"{{nodes}} * 4\"")
    self.tasks = str(d.get("tasks", "")).strip()
    if self.tasks:
      try:
        parse_expr(ANY_PH.sub("1", self.tasks), "tasks")  # (checked: placeholders and arithmetic)
      except ValueError as e:
        raise ValueError(f"{self.path}: {e}") from None
    # the codes it runs (code = [several]: a run of each, its value {code}, unless in one run; variants and job
    # script per code), the variants of each, and where each is built of the targets
    codes = d.get("code")
    self.codes = list(dict.fromkeys(codes)) if isinstance(codes, list) else [codes]
    for c in self.codes or [None]:
      if c not in cfg.codes:
        raise ValueError(f"{self.name}: code = {c!r} is not a code of the configuration (codes: {', '.join(cfg.codes)})")
    self.code, self.multi, self.view_code, self.base = self.codes[0], len(self.codes) > 1, None, None
    self.group, self.unit, self.group_codes, self.several = None, None, None, set()  # (a group's view: group_view)
    variants = d.get("variant", "default")
    if isinstance(variants, dict):
      bad = sorted(set(variants) - set(self.codes))
      if bad:
        raise ValueError(f"{self.name}: variant: {', '.join(bad)} is not a code of the study ({', '.join(self.codes)})")
      vo = {c: variants.get(c, "default") for c in self.codes}
    else:
      vo = {self.code: variants, **{c: "default" for c in self.codes[1:]}}
    self.variants_of = {c: list(dict.fromkeys(v)) if isinstance(v, list) else [v] for c, v in vo.items()}
    targets = d.get("targets")
    if not isinstance(targets, list) or not targets or not all(isinstance(t, str) for t in targets):
      raise ValueError(f"{self.name}: choose where it runs (targets: machines, or MACHINE%ENV)")
    self.target_list = list(dict.fromkeys(targets))
    self.targets_of = {}  # code -> variant -> [targets]
    for c in self.codes:
      self.targets_of[c] = {}
      for v in self.variants_of[c]:
        if v not in cfg.variants(c):
          raise ValueError(f"{self.name}: {c} has no variant {v!r} (variants: {', '.join(cfg.variants(c))})")
        built = cfg.machines_of(c, v)
        ts = []
        for t in targets:
          if t in cfg.targets:
            if t not in built:
              raise ValueError(f"{self.name}: {c}:{v} is not built on {t}")
            ts.append(t)
          elif t in cfg.machines:
            ts += [x for x in built if cfg.targets[x]["_machine"] == t]
          else:
            raise ValueError(f"{self.name}: no machine {t!r} (nor environment of one: MACHINE%ENV)")
        if not ts:
          raise ValueError(f"{self.name}: {c}:{v} is built on none of {', '.join(targets)}")
        self.targets_of[c][v] = list(dict.fromkeys(ts))
    self.variants, self.targets = self.variants_of[self.code], self.targets_of[self.code]  # variant -> [targets]
    bt = d.get("build_target", [])  # (only these targets of the code are built: its build_target command; several codes: of each)
    if isinstance(bt, dict):
      bad = sorted(set(bt) - set(self.codes))
      if bad:
        raise ValueError(f"{self.name}: build_target: {', '.join(bad)} is not a code of the study ({', '.join(self.codes)})")
    elif self.multi and bt:
      raise ValueError(f"{self.name}: build_target: the study has several codes ({', '.join(self.codes)}), each with its own targets: "
                       f"build_target = {{ {self.codes[0]} = [\"…\"] }}")
    self.build_targets = {}  # (code: the targets it builds; none: everything)
    for c, x in (bt.items() if isinstance(bt, dict) else [(self.code, bt)]):
      x = re.split(r"[,\s]+", x) if isinstance(x, str) else x
      if not isinstance(x, list) or not all(isinstance(y, str) for y in x):
        raise ValueError(f"{self.name}: build_target = [the targets of the code it builds, e.g. \"check2\"]")
      x = list(dict.fromkeys(y.strip() for y in x if y.strip()))
      bad = [y for y in x if not re.fullmatch(TARGET_NAME, y)]
      if bad:
        raise ValueError(f"{self.name}: build_target{' of ' + c if self.multi else ''}: {', '.join(bad)} is no target name")
      if x:
        self.build_targets[c] = x
    self.build_target = self.build_targets.get(self.code, [])
    self.commit = d.get("commit", "pin")
    if self.commit not in ("pin", "follow"):
      raise ValueError(f"{self.name}: commit = \"pin\" (the commit the study started with; default) or \"follow\" (the variant's)")
    self.repeats = d.get("repeats", 1)
    if not isinstance(self.repeats, int) or isinstance(self.repeats, bool) or self.repeats < 1:
      raise ValueError(f"{self.name}: repeats = a number (1 or more)")
    self.warmup = d.get("warmup", 0)
    if not isinstance(self.warmup, int) or isinstance(self.warmup, bool) or not 0 <= self.warmup < self.repeats:
      raise ValueError(f"{self.name}: warmup = the first repeats of each point that only warm up (tuning): 0 to "
                       f"{self.repeats - 1} (fewer than repeats = {self.repeats})")
    sh = d.get("shared", {})  # ([shared]: {shared_dir}, a directory runs share: who, and whether a new one per build)
    if not isinstance(sh, dict) or set(sh) - {"scope", "per_build"} or sh.get("scope", "point") not in SHARED_SCOPES \
        or not isinstance(sh.get("per_build", True), bool):
      raise ValueError(f"{self.name}: [shared] scope = {' | '.join(repr(x) for x in SHARED_SCOPES)} (who shares "
                       "{shared_dir}; default point), per_build = true | false (a new one for each build; default true)")
    self.shared = {"scope": sh.get("scope", "point"), "per_build": sh.get("per_build", True)}
    if "scheduler" in d and d["scheduler"] not in SCHEDULERS:
      raise ValueError(f"{self.name}: scheduler = {' or '.join(SCHEDULERS)} (none: one run after another)")
    self.launcher = {"none": "shell"}.get(d["scheduler"], d["scheduler"]) if "scheduler" in d else None  # (inside: slurm, shell)
    self.collect = d.get("collect", [])
    if not isinstance(self.collect, list) or not all(isinstance(x, str) for x in self.collect):
      raise ValueError(f"{self.name}: collect = [patterns of files in a run's directory to copy back]")
    res = str(d.get("results") or "results").strip().rstrip("/").removesuffix(".csv") or "results"  # (x.csv: a study
    if res.startswith(("/", "~")) or ".." in Path(res).parts or res in ("runs", "jobs", "trial"):  # of before: its folder x)
      raise ValueError(f"{self.name}: results = a folder in the study's directory (default results), not {res!r}")
    self.results_dir = self.dir / res  # the results: results.csv (the table) and files/ (the files kept whole)
    self.results = self.results_dir / "results.csv"
    self.array_limit = int(d.get("array_limit", 0) or 0)
    if "params" in d:
      raise ValueError(f"{self.name}: [params] (values of the code's build parameters) is gone: vary what is compiled in with a patch "
                       "(tab Patch: {NAME} in the lines it adds), a marker, a script, a CMake flag or a make variable")
    for k in ("axes", "zip", "scaling", "computed", "about"):
      if not isinstance(d.get(k, {}), dict):
        raise ValueError(f"{self.name}: [{k}] must be a table")
    self.about = {str(k): str(v) for k, v in d.get("about", {}).items()}  # (what a value is: its description)
    self.axes = {k: axis_values(v, f"{self.name}: {k}") for k, v in d.get("axes", {}).items()}  # (a text: its ranges, 4:16:4)
    # paired values: [zip] one group (NAME = [...]), or several ([zip.A], [zip.B]: a table each); each group goes
    # through its values together, the groups are crossed with each other and with [axes]
    self.zip_groups = {g: {k: axis_values(v, f"{self.name}: {k}") for k, v in vs.items()} for g, vs in zip_groups(d.get("zip", {}), self.name).items()}
    self.zip = {k: v for g in self.zip_groups.values() for k, v in g.items()}
    for k, vals in {**self.axes, **self.zip}.items():
      if not re.fullmatch(r"[A-Za-z_]\w*", k):
        raise ValueError(f"{self.name}: value {k!r}: a name (letters, digits, _; not first a digit)")
      if not isinstance(vals, list) or not vals:
        raise ValueError(f"{self.name}: {k}: its values")
    if set(self.axes) & set(self.zip):
      raise ValueError(f"{self.name}: {', '.join(set(self.axes) & set(self.zip))} twice")
    for g, vs in self.zip_groups.items():
      if len({len(v) for v in vs.values()}) > 1:
        raise ValueError(f"{self.name}: the paired values{f' {g}' if g else ''} go together: they need as many values each "
                         f"({', '.join(f'{k}: {len(v)}' for k, v in vs.items())})")
    self.scaling = sc = d.get("scaling", {})
    if sc:
      bad = set(sc) - {"kind", "over", "counts", "size"}
      if bad:
        raise ValueError(f"{self.name}: [scaling]: unknown {', '.join(sorted(bad))} (kind, over, counts, size)")
      if sc.get("kind") not in SCALING_KINDS:
        raise ValueError(f"{self.name}: scaling: strong (the same problem on more resources) or weak (the problem grows with them)")
      over = sc.get("over")
      if not isinstance(over, str) or not re.fullmatch(r"[A-Za-z_]\w*", over):
        raise ValueError(f"{self.name}: scaling: the name of what is scaled (e.g. nodes, ntasks, gpus)")
      for k, what in (("counts", f"how many {over} (e.g. 1, 2, 4, 8)"),
                      ("size", "the problem size (e.g. 1000000 or 256x256x256)")):
        if not isinstance(sc.get(k), list) or not sc[k]:
          raise ValueError(f"{self.name}: scaling: {what}")
      for c in sc["counts"]:
        counts_of(c, f"{self.name}: scaling: {over}")
      for x in sc["size"]:
        [number(y, f"{self.name}: scaling: size") for y in grid_parts(x, f"{self.name}: scaling: size", "a number or a grid (256x256x256)")]
      clash = {over, f"{over}_grid", "size", "local_size"} & (set(self.axes) | set(self.zip))
      if clash:
        raise ValueError(f"{self.name}: {', '.join(sorted(clash))}: a name the scaling gives already (rename the value)")
    self.computed = computed_order(d.get("computed", {}), set(self.axes) | set(self.zip) | (
      {sc["over"], f"{sc['over']}_grid", "size", "local_size"} if sc else set()), self.name)
    # the job script: written by the page (a file of the study), or made of what was there before it
    # the builds (CODE:VARIANT) and those that share runs (run_groups = [[…], …], a run has a build of each; one_run =
    # ["code"] of before: all of them); the others run alone
    self.builds = [(c, v) for c in self.codes for v in self.variants_of[c]]
    sc = d.get("script")
    tg = d.get("run_groups", [])
    if "code" in (d.get("one_run") or []):
      if tg:
        raise ValueError(f"{self.name}: one_run = [\"code\"] and run_groups: run_groups says which builds share runs")
      if not self.multi:
        raise ValueError(f"{self.name}: one_run: code: one code: nothing to put in one run")
      if isinstance(sc, dict):
        raise ValueError(f"{self.name}: one_run: code: each run runs every code, so one job script (script = \"…\"), not one per code")
      tg = [[build_id(c, v) for c, v in self.builds]]
    self.groups = self.check_together(tg)
    self.group_of = {b: k for k, g in enumerate(self.groups) for b in g["builds"]}
    self.units = []  # (what makes runs of its own: a build (code, variant) alone, or a group's index)
    for b in self.builds:
      k = self.group_of.get(b, b)
      if k not in self.units:
        self.units.append(k)
    self.solo = list(dict.fromkeys(c for c, v in self.builds if (c, v) not in self.group_of))  # (the codes with builds that run alone)
    self.read_scripts(sc)
    # the files of each run
    self.files = []
    rows = list(d.get("files", []))
    for f in rows:
      if not isinstance(f, dict) or not f.get("name") or not f.get("source") or set(f) - {"name", "source", "fill", "code"}:
        raise ValueError(f"{self.name}: [[files]] name, source (a file of the study) and fill (true: the placeholders)")
      n = str(f["name"])
      if n.startswith(("/", "~")) or ".." in Path(n).parts:
        raise ValueError(f"{self.name}: file {n!r}: a name in the run's directory (e.g. input.txt)")
      if n in RESERVED_FILES:
        raise ValueError(f"{self.name}: file {n}: shipyard writes that one ({', '.join(sorted(RESERVED_FILES))})")
      fc = self.code_key(f, f"file {n}")
      if any(x["name"] == n and (fc is None or x.get("code") in (None, fc)) for x in self.files):
        raise ValueError(f"{self.name}: file {n} twice")
      self.files.append({"name": n, "source": str(f["source"]), "fill": f.get("fill", True) is not False} | ({"code": fc} if fc else {}))
    self.uses = self.check_uses(d.get("use", []))
    self.patches = self.check_patches(d.get("patch", []))
    for u in self.uses:
      for x in u.get("patches", []):
        if x not in [p["file"] for p in self.patches]:
          raise ValueError(f"{self.name}: {u['value']} used as patch: no patch of {x} ({', '.join(p['file'] for p in self.patches) or 'none yet'}: tab Patch)")
        if not any(p["file"] == x and p.get("code") == u.get("code") for p in self.patches):
          raise ValueError(f"{self.name}: {u['value']} used as patch of {x}: that patch is of another code")
    self.profile = self.check_profile(d.get("profile"))
    for pat in (self.profile or {}).get("collect", []):
      if pat not in self.collect:
        self.collect.append(pat)
    self.outputs = check_outputs(d.get("output", []), self.name)
    self.output_paths = {o["name"]: o["path"] for o in self.outputs}
    self.extract = check_extract(d.get("extract", []), self.name)
    for e in self.extract:  # (code: taken from that code's runs only; a name taken of each code is one column)
      self.code_key(e, e["name"])
    files = list(STD_FILES) + [o["name"] for o in self.outputs]
    keep = d.get("keep", files)  # (the files also in the results folder; default: all)
    if not isinstance(keep, list) or any(not isinstance(k, str) or k not in files for k in keep):
      raise ValueError(f"{self.name}: keep = [the files also kept in the results folder: {', '.join(files)}]")
    self.keep = list(dict.fromkeys(keep))
    self.derive_cols = check_derive(d.get("derive", []), self.name)
    check_columns(self.extract, self.derive_cols, self.codes, self.name)  # (a name of values taken and derived columns: once, or of each code)
    self.plots = check_plots(d.get("plot", []), self.name)
    self.show_repeats = d.get("show_repeats", "repeats")  # (the runs Plot, Results and Post-process use: SHOW_REPEATS)
    if self.show_repeats not in SHOW_REPEATS:
      raise ValueError(f"{self.name}: show_repeats = {' | '.join(repr(x) for x in SHOW_REPEATS)} (the runs the plots, results and "
                       "Post-process of the page use: without the warm-up repeats, only those, or both)")
    self.combine = str(d.get("combine", "") or "")
    self.only, self.leave_out = d.get("only", []), d.get("leave_out", [])
    for k in ("only", "leave_out"):
      if not isinstance(getattr(self, k), list) or not all(isinstance(x, str) and x.strip() for x in getattr(self, k)):
        raise ValueError(f"{self.name}: {k} = [the runs, as MACHINE/POINT/rN; only: patterns too]")
    if self.combine and self.combine not in COMBINE:
      raise ValueError(f"{self.name}: combine = {', '.join(COMBINE)} (the repeats of a point: results/summary.csv)")
    taken = list(dict.fromkeys([e["name"] for e in self.extract] + [x["name"] for x in self.derive_cols]))
    twice = sorted(set(taken) & set(self.keep))
    if twice:
      raise ValueError(f"{self.name}: {', '.join(twice)}: a column twice (values taken, derived columns, files kept)")
    for o in self.outputs:
      try:
        self.check_ph(o["path"], f"output file {o['name']}: {o['path']!r}")
      except ValueError as x:
        raise ValueError(f"{self.name}: {x}") from None
      for glob_pat in collect_globs(o["path"]):
        if glob_pat not in ALWAYS_COLLECT + self.collect:
          self.collect.append(glob_pat)
    self.extract_stale = self.stale_extract(self.extract)  # (a placeholder of a value no longer there: no value, not an error)
    for e in self.extract:  # (the files values are taken from: copied back, a placeholder as any name)
      pat = self.output_paths.get(e.get("file") or "stdout", e.get("file") or "stdout")
      for glob_pat in collect_globs(pat):
        if glob_pat not in ALWAYS_COLLECT + self.collect:
          self.collect.append(glob_pat)
    self.hooks = self.load_hooks(d.get("hooks"))
    self.recipes = {}  # (the recipes of the instances worked out: runs.py keeps them)
    self.source_checks = []  # (whether the scripts of the code it uses are in its repository: runs.py looks)
    self.one_run_names = [n for n in d.get("one_run", []) if n != "code"] if isinstance(d.get("one_run", []), list) else d.get("one_run")
    # the job scripts of some machines ([[job]]): each a study of its own as their runs see it (job_study); the
    # study's own job script: of the other machines
    self.job, self.root, self.script_file, self._jobs, self.jobs = 0, None, None, {}, []
    self.check_scripts()
    self.jobs = self.check_jobs(d.get("job", []))
    for k in range(1, len(self.jobs) + 1):
      j = self.job_study(k)
      if j.script_problem and not self.script_problem:
        self.script_problem = f"the job script for {self.job_label(k)}: {j.script_problem}"

  def check_scripts(self):
    """The job scripts as the values in one run and the run groups need them; the problems of each (script_problem:
    the first; its runs are not submitted while there is one)."""
    solo = self.solo
    self.views = {}
    self.check_one_run(self.one_run_names, script=solo[:1] == [self.code])
    for c in solo:  # (each code's job script of its builds that run alone: checked as the first's)
      if c != self.code:
        self.view(c).check_one_run(self.one_run_names)
    self.script_problems = {c: env_problem(self.view(c).script_text, self.codes, c) or capture_problem(self.view(c).script_text)
                            or self.view(c).one_run_problem() for c in solo}
    self.group_problems = {k: self.group_view(k).script_problem for k in range(len(self.groups))}  # (each group's job script)
    self.script_problem = next((f"{c}: {x}" if len(self.units) > 1 else x for c, x in self.script_problems.items() if x), None) or next(
      (f"{self.group_name(k)}: {x}" if len(self.units) > 1 else x for k, x in self.group_problems.items() if x), None)  # (its runs are not submitted while there is one)
    self.views = {}  # (made again with these)

  def read_script(self, rel, who="") -> str:
    """A job script of the study (a file of its directory), read; it is one of the files the study reads."""
    try:
      text = (self.dir / str(rel)).read_text()
    except OSError as e:
      raise ValueError(f"{self.name}: the job script{who}: {e}") from None
    if self.dir / str(rel) not in self.read:
      self.read.append(self.dir / str(rel))
    return text

  def read_scripts(self, sc, who=""):
    """The job scripts (script = "file", or { CODE = "file" } of each code's builds that run alone; a run group's: its
    own, or the one of all): self.scripts {code: text}, each group's script, script_text of the first code."""
    solo = self.solo
    if isinstance(sc, dict):  # (a job script per code: { kronos = "job.kronos.sbatch", … }: of its builds that run alone)
      bad, missing = sorted(set(sc) - set(self.codes)), [c for c in solo if c not in sc]
      if bad or missing:
        raise ValueError(f"{self.name}: script = {{ CODE = \"file\" }} of each code: " + (f"{', '.join(bad)} is not a code of the study" if bad else f"no job script of {', '.join(missing)}"))
      self.scripts = {c: self.read_script(sc[c], f"{who} of {c}") for c in solo}
      shared = None
    else:
      shared = self.read_script(sc, who) if sc else ""
      self.scripts = {c: shared for c in solo}
    for k, g in enumerate(self.groups):
      if g["file"]:
        g["script"] = self.read_script(g["file"], f"{who} of {self.group_name(k)}")
      elif shared is not None:
        g["script"] = shared
      else:
        raise ValueError(f"{self.name}: {self.group_name(k)}: its job script: run_groups = [{{ builds = [{', '.join(repr(build_id(*b)) for b in g['builds'])}], "
                         f"script = \"job.group{k + 1}.sbatch\" }}] (the builds that run alone: script = {{ CODE = … }})")
    for c in self.codes:  # (a code whose builds are all in run groups: its first group's, where a code's own is asked for)
      if c not in self.scripts:
        self.scripts[c] = next(g["script"] for g in self.groups if any(x == c for x, _ in g["builds"]))
    self.script_text = self.script_raw = self.scripts[self.code]
    for what, text in [(f" of {c}" if len(self.units) > 1 else "", self.scripts[c]) for c in solo] + [(f" of {self.group_name(k)}", g["script"]) for k, g in enumerate(self.groups)]:
      lines = text.splitlines()
      if script_header_end(lines) >= len(lines):
        raise ValueError(f"{self.name}: the job script{who}{what} runs nothing (e.g. {{launcher}} {{prefix}}/bin/program)")

  # job scripts of some machines ([[job]] machines = […], script, tasks, [job.profile]): their runs see the study
  # with that job script, tasks per run and profiler; the study's own (script, tasks, [profile]): the other machines'
  def check_jobs(self, rows) -> list[dict]:
    """[[job]]: [{machines (of the study's targets: a machine, or MACHINE%ENV), script (a file), tasks, profile}]."""
    if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
      raise ValueError(f"{self.name}: [[job]] tables: machines = [the machines of this job script], script = \"file\"")
    out, seen = [], {}
    for n, x in enumerate(rows, 1):
      w = f"{self.name}: job script {n + 1}"
      if set(x) - JOB_KEYS:
        raise ValueError(f"{w}: {', '.join(sorted(set(x) - JOB_KEYS))}: not a key of it ({', '.join(sorted(JOB_KEYS))})")
      ms = x.get("machines")
      if not isinstance(ms, list) or not ms or not all(isinstance(m, str) and m for m in ms):
        raise ValueError(f"{w}: machines = [the machines it is of, of the study's: {', '.join(self.target_list)}]")
      for m in ms:
        if m not in self.target_list:
          raise ValueError(f"{w}: {m} is not one of the study's machines ({', '.join(self.target_list)})")
        if m in seen:
          raise ValueError(f"{w}: {m} has a job script already (job script {seen[m] + 1})")
        seen[m] = n
      if not isinstance(x.get("script"), str) or not x["script"].strip():
        raise ValueError(f"{w}: script = \"the file of the job script\"")
      t = x.get("tasks", "")
      if not isinstance(t, (str, int)) or isinstance(t, bool):
        raise ValueError(f"{w}: tasks = the number of tasks of a run (MPI ranks), e.g. \"{{gpus}}\"")
      t = str(t).strip()
      if t:
        try:
          parse_expr(ANY_PH.sub("1", t), "tasks")
        except ValueError as e:
          raise ValueError(f"{w}: {e}") from None
      out.append({"machines": list(dict.fromkeys(ms)), "script": x["script"].strip(), "tasks": t, "profile": x.get("profile")})
    return out

  def job_label(self, k: int) -> str:
    """The machines of job script k (0: the study's own: the other machines)."""
    root = self.job_root()
    if k:
      return ", ".join(root.jobs[k - 1]["machines"])
    rest = [t for t in root.target_list if root.job_of(t) == 0]
    return ", ".join(rest) if rest else "no machine"

  def job_root(self) -> Study:
    b = self.base or self
    return b.root or b

  def job_of(self, target: str) -> int:
    """The job script a run on target has: k of [[job]] k (its machine, or MACHINE%ENV, named there), 0: the study's own."""
    jobs = self.job_root().jobs
    for k, x in enumerate(jobs, 1):
      if target in x["machines"]:
        return k
    for k, x in enumerate(jobs, 1):
      if target.partition("%")[0] in x["machines"]:
        return k
    return 0

  def job_study(self, k: int) -> Study:
    """The study as the runs of job script k see it: that job script, tasks per run and profiler (0: the study itself)."""
    root = self.job_root()
    if not k:
      return root
    if k in root._jobs:
      return root._jobs[k]
    card = root.jobs[k - 1]
    j = copy.copy(root)
    j.root, j.job, j.views, j._jobs, j.script_file = root, k, {}, {}, card["script"]
    j.groups = [dict(g, file=None) for g in root.groups]
    who = f" for {', '.join(card['machines'])}"
    try:
      j.read_scripts(card["script"], who)
      j.tasks = card["tasks"]
      j.check_args(j.uses)
      j.profile = j.check_profile(card["profile"])
      for pat in (j.profile or {}).get("collect", []):  # (its reports: copied back from every run, as the study's own)
        if pat not in root.collect:
          root.collect.append(pat)
      j.check_scripts()
    except ValueError as e:  # (said of which job script, once: read_script's and "runs nothing" say it already)
      text = str(e)
      raise ValueError(text if text.startswith(f"{root.name}: the job script{who}") else
                       text.replace(f"{root.name}: ", f"{root.name}: the job script{who}: ", 1)) from None
    root._jobs[k] = j
    return j

  def for_target(self, target: str) -> Study:
    """The study (or this view of it: a code's, a run group's) as the runs on target see it: with their job script."""
    b = self.base or self
    root = b.root or b
    k = root.job_of(target)
    if k == b.job:
      return self
    j = root.job_study(k)
    if self.group is not None:
      return j.group_view(self.group)
    if self.base is not None and self.view_code is not None:
      return j.view(self.view_code)
    return j

  def all_jobs(self) -> list[Study]:
    """The study as each of its job scripts' runs see it: its own, then each [[job]]'s."""
    root = self.job_root()
    return [root, *[root.job_study(k) for k in range(1, len(root.jobs) + 1)]]

  def group_name(self, k: int) -> str:
    """A group of builds that share runs, as named to the user: run group 1 (A:a1 + A:a2)."""
    return f"run group {k + 1} ({' + '.join(build_id(*b) for b in self.groups[k]['builds'])})"

  def check_together(self, tg) -> list[dict]:
    """run_groups = [[CODE:VARIANT, …], …] (or [{builds = […], script = "file"}]): the builds that share runs, a run
    with a build of each; [{builds: [(code, variant)], file}]. A code of one variant: CODE alone too."""
    eg = f"run_groups = [[{', '.join(repr(build_id(*b)) for b in self.builds[:2])}]]"
    if not isinstance(tg, list):
      raise ValueError(f"{self.name}: run_groups = [the builds that share runs, each a list: {eg}]")
    ids = {build_id(c, v): (c, v) for c, v in self.builds}
    out, seen = [], {}
    for k, g in enumerate(tg):
      file = None
      if isinstance(g, dict):
        if set(g) - {"builds", "script"} or not isinstance(g.get("builds"), list) or not isinstance(g.get("script", ""), str):
          raise ValueError(f"{self.name}: run_groups: {{builds = [CODE:VARIANT, …], script = \"file\" (its job script)}}")
        file, g = g.get("script") or None, g["builds"]
      if not isinstance(g, list) or not all(isinstance(x, str) for x in g):
        raise ValueError(f"{self.name}: run_groups = [the builds that share runs, each a list: {eg}]")
      bs = []
      for x in g:
        b = ids.get(x) or ((x, self.variants_of[x][0]) if x in self.codes and len(self.variants_of[x]) == 1 else None)
        if b is None:
          raise ValueError(f"{self.name}: run_groups: {x!r} is not a build of the study ({', '.join(ids)})")
        if b in seen or b in bs:
          raise ValueError(f"{self.name}: run_groups: {build_id(*b)} twice (a build is in one run group)")
        seen[b] = k
        bs.append(b)
      if len(bs) < 2:
        raise ValueError(f"{self.name}: run_groups: {', '.join(g) or 'an empty group'}: a run group has two builds or more")
      out.append({"builds": bs, "file": file})
    return out

  def code_key(self, d: dict, what: str) -> str | None:
    """code = the code a [[use]], [[patch]], file or value taken is of (a study of several codes); None: of all."""
    c = d.get("code")
    if c in (None, ""):
      return None
    if c not in self.codes:
      raise ValueError(f"{self.name}: {what}: code = {c!r} is not a code of the study ({', '.join(self.codes)})")
    return str(c)

  def view(self, code: str | None) -> Study:
    """The study as one of its codes sees it (a study of several codes): its variants, targets, job script, and the
    uses, patches, files and values taken of it (or of all). The study itself: of one code, or code None."""
    if code is None or (code == self.view_code and self.group is None):
      return self
    base = self.base or self
    if not base.multi:
      return base
    if code not in base.codes:
      raise ValueError(f"{base.name}: {code} is not a code of the study ({', '.join(base.codes)})")
    if code not in base.views:
      v = copy.copy(base)
      mine = lambda xs: [x for x in xs if x.get("code") in (None, code)]  # noqa: E731
      v.base, v.code, v.view_code, v.variants, v.targets = base, code, code, base.variants_of[code], base.targets_of[code]
      v.script_text, v.build_target = base.scripts[code], base.build_targets.get(code, [])
      v.script_raw = v.script_text
      v.set_unit_script()
      v.uses, v.patches, v.extract, v.files = mine(base.uses), mine(base.patches), mine(base.extract), mine(base.files)
      v.script_problem = getattr(base, "script_problems", {}).get(code)
      base.views[code] = v
    return base.views[code]

  def group_view(self, k: int) -> Study:
    """The study as a run group sees it (run_groups): its builds (unit), their codes, its job
    script (each code's {CODE.env}, {CODE.prefix} …; several builds of a code: in a # shipyard: for CODE block, once
    per build), the uses, patches, files and values taken of its codes (or of all); the code and variant are in
    one run (each run: a point of each build)."""
    base = self.base or self
    key = ("together", k)
    if key not in base.views:
      g = base.groups[k]
      v = copy.copy(base)
      gc = list(dict.fromkeys(c for c, _ in g["builds"]))
      n = Counter(c for c, _ in g["builds"])
      mine = lambda xs: [x for x in xs if x.get("code") in (None, *gc)]  # noqa: E731
      v.base, v.view_code, v.group, v.unit, v.group_codes = base, None, k, list(g["builds"]), gc
      v.several = {c for c in gc if n[c] > 1}
      v.code, v.variants = gc[0], [x for c, x in g["builds"] if c == gc[0]]
      v.script_text = v.script_raw = g["script"]
      v.uses, v.patches, v.extract, v.files = mine(base.uses), mine(base.patches), mine(base.extract), mine(base.files)
      base.views[key] = v
      try:
        v.check_one_run(base.one_run_names)
      except ValueError as e:
        del base.views[key]
        raise ValueError(f"{e}".replace(f"{base.name}: ", f"{base.name}: {base.group_name(k)}: ", 1)) from None
      v.script_problem = codes_env_problem(v.script_text, gc, v.several, v.unit, base.codes) or capture_problem(v.script_text) or v.one_run_problem()
    return base.views[key]

  def check_ph(self, text: str, where: str):
    """A text's placeholders checked: each a value of the study ({N}, {N[0]}), or arithmetic of them ({prod(N)})."""
    try:
      self.fill(text, {**{n: "1x1x1x1x1x1x1x1" for n in self.value_names()}, "point_dir": "p"}, where)
    except ValueError as e:
      if not re.search(r"divi|grids of|part\(s\)", str(e)):
        raise

  def stale_extract(self, extract) -> dict:
    """{index: why} of the values taken whose file has a placeholder the study has not (a value renamed or removed since):
    each run gets none of them, with why (Post-process says so at the value); the study saves (Post-process is put right
    afterwards, as the plots)."""
    out = {}
    for i, e in enumerate(extract):
      pat = self.output_paths.get(e.get("file") or "stdout", e.get("file") or "stdout")
      try:
        self.check_ph(pat, f"the file {pat!r}")
      except ValueError as x:
        out[i] = f"{x}: put it right in Post-process"
    return out

  def same_file_values(self, extract=None) -> list[dict]:
    """The values taken (extract: these, default the study's) that each point of a run (values in one run) reads from
    the same file: its path (nor a CSV value's condition, where) has no {NAME} of a value in one run (nor the code, the
    variant of a run of several builds), so each point gets the same value. [{name, code, pattern, missing, why}], each value once."""
    out, seen = [], set()
    for u in self.units:
      sv = self.unit_view(u)
      if not sv.one_run_dims:
        continue
      codes = set(sv.group_codes) if isinstance(u, int) else {u[0]}
      for e in (self.extract if extract is None else extract):
        if e.get("code") not in (None, *codes) or (e["name"], e.get("code")) in seen:
          continue
        f = e.get("file") or "stdout"
        pat = self.output_paths.get(f, f)
        names = ph_names(pat) | ph_names(where_text(e.get("where")))  # (a CSV value's rows chosen by the point's values: its own)
        if "point_dir" in names:  # (the point's own directory: each its file)
          continue
        alone = e.get("code") and e["code"] not in sv.several  # (of a code with one build in each run: its file)
        miss = [dim[0] if "code" not in dim else ("variant" if e.get("code") else "code") for dim in sv.one_run_dims
                if not names & set(dim) and not ("code" in dim and alone)]
        if miss:
          seen.add((e["name"], e.get("code")))
          out.append({"name": e["name"], "code": e.get("code"), "pattern": pat, "missing": miss,
                      "why": f"is taken from {pat}, which has no {{{miss[0]}}} in its path: each {miss[0]} of a run reads the same file "
                             f"(give each its own: an output file with {{{miss[0]}}} in its path, written in its # shipyard: for block)"})
    return out

  def unit_view(self, unit) -> Study:
    """The study as a unit of its runs sees it: a build that runs alone (code, variant): its code's view; a group's
    index: the group's."""
    return self.group_view(unit) if isinstance(unit, int) else self.view(unit[0])

  def group_of_builds(self, builds) -> int | None:
    """The group whose builds these are ([(code, variant)]), or None. A trial of some codes or variants only: some
    of its builds too."""
    want, base = set(builds), self.base or self
    k = next((k for k, g in enumerate(base.groups) if set(g["builds"]) == want), None)
    if k is None and want:  # (a run of some of its points only: of a Try, or a run that adds a code's points)
      k = next((k for k, g in enumerate(base.groups) if want <= set(g["builds"])), None)
    return k

  def lead_values(self) -> dict:
    """The code and variant as values of the points (code: of several codes; variant: of several variants):
    {code: [codes]} and {variant: [variants]} (the pairs: lead_pairs)."""
    out = {}
    if self.multi:
      out["code"] = list(self.codes)
    if any(len(vs) > 1 for vs in self.variants_of.values()):
      out["variant"] = list(dict.fromkeys(v for c in self.codes for v in self.variants_of[c]))
    return out

  def lead_pairs(self) -> list[dict]:
    """[{code?, variant?}]: each code with each of its variants, as values of the points."""
    lead = self.lead_values()
    return [{k: x for k, x in (("code", c), ("variant", v)) if k in lead} for c in self.codes for v in self.variants_of[c]] or [{}]

  def as_trial(self, repeats=None, warmup=None, kept: int | None = None, values: dict | None = None) -> Study:
    """The study's trial runs (Try): the same study, its runs under key NAME#trial, in trial/runs (copied back) and
    <root>/studies/NAME/trial/runs on the machines, its results in trial/results; with the repeats and warm-up
    asked for at the last Try (default: one, none) and the values it is of (values: {name: [its values tried]}, of
    the names not all tried: its points only those, a run of values in one run only those of them; None: all).
    kept: a kept trial K instead (runs under NAME#kept:K, in trial/kept/K/runs, its results in
    trial/kept/K/results; nothing runs in it)."""
    if self.base:  # (a code's view, a group's: of the trial study)
      t = self.base.as_trial(repeats, warmup, kept, values)
      return t.group_view(self.group) if self.group is not None else t.view(self.view_code)
    t = copy.copy(self)
    t.key, t.trial, t.remote, t.views, t.kept, t._jobs = self.name + TRIAL, True, "trial/", {}, None, {}  # (its job scripts' studies: of it)
    t.try_values = {k: list(v) for k, v in values.items()} if values else None
    t.runs_dir, t.results_dir = self.dir / "trial" / "runs", self.dir / "trial" / "results"
    if kept is not None:
      t.key, t.kept = f"{self.name}{KEPT}{int(kept)}", int(kept)
      t.runs_dir, t.results_dir = self.dir / "trial" / "kept" / str(int(kept)) / "runs", self.dir / "trial" / "kept" / str(int(kept)) / "results"
    t.results = t.results_dir / "results.csv"
    t.repeats, t.warmup = max(1, int(repeats or 1)), max(0, int(warmup or 0))
    if t.warmup >= t.repeats:
      t.warmup = 0
    return t

  def all_values(self) -> dict:
    """{name: its values}: those the points go through (the code and variant of several, the scaling's, the study's
    own, its paired values)."""
    return {**self.lead_values(), **self.lead_axes(), **self.axes, **self.zip}

  def check_try_values(self, raw) -> dict | None:
    """The values a Try is of ({name: [values]}; a value as it is, or as written), checked: {name: [its values,
    in order]} of the names not all of whose values are tried; None: all."""
    if not raw:
      return None
    if not isinstance(raw, dict):
      raise ValueError("Try: the values tried, {name: [values]}")
    axes, out = self.all_values(), {}
    for n, vs in raw.items():
      if n not in axes:
        raise ValueError(f"Try: {n} is not a value the points go through ({', '.join(axes) or 'none'})")
      vs = vs if isinstance(vs, list) else [vs]
      same = lambda a, b: a == b or value_text(a) == str(b) if isinstance(b, str) else a == b  # noqa: E731
      bad = [v for v in vs if not any(same(a, v) for a in axes[n])]
      if bad:
        raise ValueError(f"Try: {n} = {value_text(bad[0])} is not one of its values ({', '.join(value_text(a) for a in axes[n])})")
      keep = [a for a in axes[n] if any(same(a, v) for v in vs)]
      if not keep:
        raise ValueError(f"Try: {n}: none of its values (at least one)")
      if len(keep) < len(axes[n]):
        out[n] = keep
    return out or None

  def value_names(self) -> list[str]:
    """Every value a point has by name: the code and variant (of several), the scaling's (with what it works out)
    and the study's own."""
    sc = self.scaling
    lead = [sc["over"], f"{sc['over']}_grid", "size", "local_size"] if sc else []
    return list(self.lead_values()) + lead + list(self.axes) + list(self.zip)

  def check_uses(self, rows) -> list[dict]:
    """[[use]]: how values get into the runs. Each: value (its name), as (flag, file, env: at run time; cmake, make,
    template, script, branch: at compile time), text (what is written, {} the value), file (file, template), lang
    (script). branch: the value (or text, e.g. release/{}) is the branch, tag or commit of the code a build is of."""
    if not isinstance(rows, list):
      raise ValueError(f"{self.name}: [[use]] tables (value, as, text, file, lang)")
    names, out = self.value_names(), []
    for k, what in (("args", "the flags of the values used as flags"), ("profile", "the profiler")):
      if k in names:
        raise ValueError(f"{self.name}: {k}: {{{k}}} is {what} (rename the value)")
    for u in rows:
      if not isinstance(u, dict) or set(u) - USE_KEYS:
        raise ValueError(f"{self.name}: [[use]]: value, as, text, file, lang, patches: {u}")
      kind, raw = u.get("as"), u.get("value", "")
      vals = list(dict.fromkeys(str(x) for x in raw)) if isinstance(raw, list) else [str(raw)]
      n = vals[0] if vals else ""
      where = f"{self.name}: {', '.join(vals)} used as {kind}"
      for x in vals or [""]:
        if x not in names:
          raise ValueError(f"{self.name}: [[use]] value = {x!r}: not a value of the study ({', '.join(names) or 'none yet'})")
      if len(vals) > 1 and kind != "script":
        raise ValueError(f"{where}: only a script on the source takes several values (it sets them in one go)")
      if kind not in RUNTIME_USES + COMPILE_USES:
        raise ValueError(f"{self.name}: {n}: as = {', '.join(RUNTIME_USES + COMPILE_USES)}")
      text = str(u.get("text") if u.get("text") is not None else "")
      repo_file = str(u.get("file", "")).strip().removeprefix("./") if kind == "script" else ""
      if not text.strip():
        if kind == "script" and not repo_file:
          raise ValueError(f"{where}: the script (written here, or file = its path in the code's repository)")
        text = "{}" if kind == "script" else USE_DEFAULT_TEXT[kind].replace("{name}", n)
      item = {"value": n, "as": kind, "text": text}
      uc = self.code_key(u, f"{', '.join(vals)} used as {kind}")
      if uc:
        item["code"] = uc
      elif self.multi and kind in COMPILE_USES:
        raise ValueError(f"{where}: code = the code it is compiled into (the study has several: {', '.join(self.codes)})")
      if n in ("code", "variant") and kind in COMPILE_USES:
        raise ValueError(f"{where}: the {n} is what is built, not a value compiled in")
      if kind == "patch":  # (the files of the study's patches it is filled into: checked with the patches)
        ps = u.get("patches")
        if not isinstance(ps, list) or not ps or not all(isinstance(x, str) and x.strip() for x in ps):
          raise ValueError(f"{where}: patches = [the files of the study's patches it is filled into, one or more]")
        item["patches"] = list(dict.fromkeys(x.strip().removeprefix("./") for x in ps))
      if kind in ("file", "template"):
        f = str(u.get("file", "")).strip()
        if not f or f.startswith(("/", "~")) or ".." in Path(f).parts:
          raise ValueError(f"{where}: the file (a path in the {'run' if kind == 'file' else 'source'}'s directory)")
        if kind == "file" and f in RESERVED_FILES:
          raise ValueError(f"{where}: {f} is shipyard's ({', '.join(sorted(RESERVED_FILES))})")
        item["file"] = f
      if kind == "env" and not ENV_NAME.fullmatch(text.strip()):
        raise ValueError(f"{where}: {text!r} is not the name of an environment variable")
      if kind == "script":
        item["lang"] = u.get("lang") or ("python" if repo_file.endswith(".py") else "shell")
        if item["lang"] not in ("shell", "python"):
          raise ValueError(f"{where}: lang = shell or python")
        if repo_file:  # (a script of the code itself: file is its path in the repository, text its arguments)
          if repo_file.startswith(("/", "~")) or ".." in Path(repo_file).parts:
            raise ValueError(f"{where}: file = {repo_file!r}: a path in the code's repository (e.g. tools/set_size.py)")
          item["file"] = repo_file
      if kind in ("cmake", "make", "branch") or repo_file:  # (a compile-time use knows only its own value: else every point is a build)
        try:
          self.fill(text.replace("{}", "1"), {x: "1x1x1x1x1x1x1x1" for x in vals}, where, lenient=False)
        except ValueError:
          own = ", ".join(f"{{{x}}}" for x in vals)
          raise ValueError(f"{where}: {text!r}: it takes only its own value{'s' if len(vals) > 1 else ''} ({{}}, {own}, "
                           f"{{{n}[0]}} …): another value would make a build of every point") from None
      if len(vals) > 1:
        item["values"] = vals
      out.append(item)
    for c in self.codes:
      if sum(u["as"] == "branch" and u.get("code") in (None, c) for u in out) > 1:
        raise ValueError(f"{self.name}: only one value can be {c}'s branch (a build is of one commit)")
    self.check_args(out)
    return out

  def check_args(self, uses):
    """Values used as flags: each job script with {args} (where they go)."""
    for c in self.codes:
      if any(u["as"] == "flag" and u.get("code") in (None, c) for u in uses) and "{args}" not in self.scripts[c]:
        raise ValueError(f"{self.name}: values are used as flags, but the job script{' of ' + c if self.multi else ''} has no "
                         f"{{args}} (where they go: e.g. {{launcher}} {{prefix}}/bin/program {{args}})")

  def check_profile(self, d) -> dict | None:
    """[profile]: tool (nsys, ncu, custom), command (the whole: the tool and its options; empty: the tool's default;
    before, options: the tool's, custom: the whole), setup (shell lines before a profiled run, e.g. module load
    nsight-systems), runs (first: only repeat 1; all), collect (more report patterns)."""
    if not d:
      return None
    if not isinstance(d, dict) or set(d) - PROFILE_KEYS:
      raise ValueError(f"{self.name}: [profile]: tool, command, setup, runs, collect")
    tool = d.get("tool")
    if tool not in PROFILERS:
      raise ValueError(f"{self.name}: profile: tool = {', '.join(PROFILERS)}")
    command = profile_command(tool, d)
    try:
      exe = shlex.split(command)[0] if command else None
    except ValueError as e:
      raise ValueError(f"{self.name}: profile: command: {e}") from None
    if not exe:
      raise ValueError(f"{self.name}: profile: the command of the tool (e.g. perf record -o perf.data --)")
    runs = d.get("runs", "first")
    if runs not in ("first", "all"):
      raise ValueError(f"{self.name}: profile: runs = first (only repeat 1) or all")
    collect = d.get("collect", [])
    if not isinstance(collect, list) or not all(isinstance(x, str) for x in collect):
      raise ValueError(f"{self.name}: profile: collect = [patterns of its reports]")
    if any("{profile}" not in x for x in self.scripts.values()):
      raise ValueError(f"{self.name}: a profiler is chosen, but the job script has no {{profile}} (where it goes: between "
                       f"the launcher and the program, e.g. {{launcher}} {{profile}} {{prefix}}/bin/program)")
    return {"tool": tool, "text": command, "setup": as_lines(d.get("setup")), "runs": runs,
            "collect": list(dict.fromkeys(PROFILERS[tool]["collect"] + collect)), "command": command, "exe": exe}

  def run_in(self, target, slug, rep) -> bool:
    """Whether the run is in the results (results.csv, summary.csv; only, leave_out: Post-process)."""
    return run_selected(self.only, self.leave_out, target, slug, rep)

  def profile_warnings(self, runs: list[dict], launchers: dict) -> list[str]:
    """profile_warnings_of each job script's runs (several: each said of which)."""
    jobs = self.all_jobs()
    if len(jobs) == 1:
      return self.profile_warnings_of(runs, launchers)
    out = []
    for j in jobs:
      mine = [r for r in runs if self.job_of(r["target"]) == j.job]
      for w in j.profile_warnings_of(mine, {t: x for t, x in launchers.items() if self.job_of(t) == j.job}):
        out.append(f"the job script for {self.job_label(j.job)}: {w}")
    return out

  def profile_warnings_of(self, runs: list[dict], launchers: dict) -> list[str]:
    """What may go wrong with the profiler's reports (runs: of the plan, {target, rep, res, problem}; launchers: of
    each target): a rank number only Slurm's srun sets, on a machine without it; ranks writing the same report."""
    pr, out = self.profile, []
    if not pr:
      return out
    if "SLURM_PROCID" in pr["text"]:
      no = [t for t, x in launchers.items() if x != "slurm"]
      if no:
        out.append(f"the profiler's command names SLURM_PROCID, which only srun sets: not on {', '.join(no)} (no Slurm), "
                   f"so every rank writes the same report there: %p (the process's id) is one per rank with any launcher")
    elif not PER_RANK.search(pr["text"]) and not (PROFILERS.get(pr["tool"]) or {}).get("per_rank"):
      many = {}
      for r in runs:
        n = (r.get("res") or {}).get("ntasks") or 1
        if not r.get("problem") and n > 1 and self.profiled(r["rep"]):
          many[r["target"]] = max(n, many.get(r["target"], 0))
      if many:
        out.append(f"the profiler's report has no part per rank in its name, and runs have several tasks "
                   f"({', '.join(f'{t}: {n}' for t, n in many.items())}): the ranks write the same report, over each other "
                   f"(e.g. %p, the process's id, in its name)")
    return out

  def profiled(self, rep) -> bool:
    """Whether the run of this repeat (1, 2, …) is profiled."""
    pr = self.profile
    return bool(pr) and (pr["runs"] == "all" or str(rep) == "1")

  def check_patches(self, rows) -> list[dict]:
    """[[patch]]: the study's edits of the code's files: file (in the source), diff (a file of the study: its git
    diff), applied to the checkout before anything else changes it. [{file, diff (the text)}]."""
    if not isinstance(rows, list):
      raise ValueError(f"{self.name}: [[patch]] tables (file, diff)")
    out = []
    for x in rows:
      if not isinstance(x, dict) or set(x) - {"file", "diff", "code"} or not x.get("file") or not x.get("diff"):
        raise ValueError(f"{self.name}: [[patch]] file (in the source) and diff (its git diff: a file of the study)")
      f = source_path(x["file"], f"{self.name}: patch")
      pc = self.code_key(x, f"patch of {f}")
      if self.multi and not pc:
        raise ValueError(f"{self.name}: patch of {f}: code = the code it patches (the study has several: {', '.join(self.codes)})")
      if any(p["file"] == f and p.get("code") == pc for p in out):
        raise ValueError(f"{self.name}: patch of {f} twice")
      try:
        text = (self.dir / x["diff"]).read_text()
        self.read.append(self.dir / x["diff"])
      except OSError as e:
        raise ValueError(f"{self.name}: patch of {f}: {x['diff']}: {e.strerror}") from None
      out.append({"file": f, "diff": text if text.endswith("\n") else text + "\n", "path": str(x["diff"])} | ({"code": pc} if pc else {}))
    return out

  def recipe(self, p: dict) -> tuple[str | None, list]:
    """(hash, recipe) of a point's compile-time uses: what a build of it changes (none: (None, [])). The study's
    patches first (every point: they were made on the source as it is; the point's values filled in)."""
    rec, into = [], {}  # (a value used as patch: only into the patches named; else into every patch)
    for u in self.uses:
      if u["as"] == "patch":
        into.setdefault(u["value"], set()).update(u["patches"])
    for x in self.patches:  # (a point's values in the lines they add: {NAME}, {NAME[i]}; a build per value)
      diff, used = fill_patch(x["diff"], {k: v for k, v in p.items() if k not in into or x["file"] in into[k]}, f"patch of {x['file']}")
      rec.append({"as": "patch", "file": x["file"], "diff": diff} | ({"values": used} if used else {}))
    for u in self.uses:
      if u["as"] not in COMPILE_USES or u["as"] in ("branch", "patch"):
        continue
      n, v = u["value"], p.get(u["value"])
      for m in u.get("values") or [n]:
        if p.get(m) is None:
          raise ValueError(f"{m} (used as {u['as']}): this point has no value {m}")
      vt = value_text(v)
      own = {m: p[m] for m in u.get("values") or [n]}
      more = {m: value_text(p[m]) for m in (u.get("values") or [])[1:]}  # (a script that sets several values)
      if u["as"] in ("cmake", "make"):
        rec.append({"as": u["as"], "arg": self.fill(u["text"].replace("{}", vt), {n: v}, f"{n} used as {u['as']}")})
      elif u["as"] == "template":
        rec.append({"as": "template", "file": u["file"], "marker": u["text"], "value": vt})
      elif u.get("file"):
        rec.append({"as": "script", "lang": u["lang"], "file": u["file"], "name": n, "value": vt,
                    "args": self.fill(u["text"].replace("{}", vt), own, f"{n} used as a script")} | ({"more": more} if more else {}))
      else:
        rec.append({"as": "script", "lang": u["lang"], "text": u["text"], "name": n, "value": vt} | ({"more": more} if more else {}))
    if self.build_target:  # (only these targets: a build of its own)
      rec.append({"as": "build_target", "targets": self.build_target})
    if not rec:
      return None, []
    return hashlib.sha1(json.dumps(rec, sort_keys=True).encode()).hexdigest()[:12], rec

  def runtime_of(self, values: dict, lenient=False) -> dict:
    """What a run's values give at run time: {args (the flags, for {args}), env [export lines], lines {file: [(start,
    line)]}}: a line replaces the file's lines that begin with its start (its text up to the value), else is added."""
    args, env, lines, env_from = [], [], {}, []
    for u in self.uses:
      if u["as"] not in RUNTIME_USES or u["value"] not in values:
        continue
      vt = value_text(values[u["value"]])
      if u["as"] == "env":
        env.append(f"export {u['text'].strip()}={shlex.quote(vt)}")
        env_from.append(u["value"])
        continue
      t = self.fill(u["text"].replace("{}", vt), values, f"{u['value']} used as {u['as']}", lenient)
      if u["as"] == "flag":
        args.append(t)
      else:
        start = self.fill(u["text"].split("{}")[0], values, f"{u['value']} used as a line", lenient).strip() if "{}" in u["text"] else ""
        lines.setdefault(u["file"], []).append((start, t))
    return {"args": " ".join(args), "env": env, "lines": lines, "env_from": env_from}

  def load_hooks(self, name):
    """The study's Python hooks (optional): point(p) -> p or None, check(p) -> problem or None,
    extract(run_dir, p) -> {metric: value}."""
    if not name:
      return None
    f = self.dir / name
    if not f.exists():
      raise ValueError(f"{self.name}: hooks = {name!r}: no such file in {self.dir}")
    spec = importlib.util.spec_from_file_location("shipyard_study_" + re.sub(r'\W', '_', self.name), f)
    mod = importlib.util.module_from_spec(spec)
    try:
      spec.loader.exec_module(mod)
    except Exception as e:
      raise ValueError(f"{self.name}: {name}: {type(e).__name__}: {e}") from None
    return mod

  def hook(self, name, *args):
    fn = getattr(self.hooks, name, None) if self.hooks else None
    if fn is None:
      return None
    try:
      return fn(*args)
    except Exception as e:
      raise ValueError(f"{self.name}: hooks {name}: {type(e).__name__}: {e}") from None

  # values in one run (one_run): all their values go into each run, whose job script covers them
  def check_one_run(self, names, script=True):
    """one_run = [names]: their values do not make runs of their own; each run has all of them (its points), and the
    job script goes through them (a # shipyard: for block, or the list). A name of a group of paired values: the
    group. Not the scaling's (the job's size), nor a value compiled in or used as an environment variable or a line
    of a file (one per run)."""
    if not isinstance(names, list) or not all(isinstance(x, str) and x.strip() for x in names):
      raise ValueError(f"{self.name}: one_run = [the values whose values all go into one run, e.g. \"lattice\"]")
    sc, dims = self.scaling, []
    for n in names:
      group = next((list(vs) for vs in self.zip_groups.values() if n in vs), None)
      if n in self.axes:
        dim = [n]
      elif group:
        dim = group
      elif sc and n in (sc["over"], f"{sc['over']}_grid", "size", "local_size"):
        raise ValueError(f"{self.name}: one_run: {n} is the scaling's: it decides the job's size, never in one run")
      elif n in ("code", "variant"):
        raise ValueError(f"{self.name}: one_run: {n}: the builds that share a run: run_groups = [[CODE:VARIANT, …]]")
      else:
        raise ValueError(f"{self.name}: one_run: {n!r} is not a value of the study ({', '.join(list(self.axes) + list(self.zip)) or 'none yet'})")
      if dim not in dims:
        dims.append(dim)
    if self.group is not None:  # (a run group: each run a point of each build)
      dims.append(["code", "variant"])
    self.one_run_dims = dims
    self.one_run = {n for dim in dims for n in dim}
    self.codes_in_run = self.group is not None  # (each run has several builds)
    if self.codes_in_run and len(self.group_codes) > 1:
      for x, what in [(u, f"{u['value']} used as {u['as']}") for u in self.uses if u["as"] in RUNTIME_USES] + [(f, f"file {f['name']}") for f in self.files]:
        if x.get("code"):
          raise ValueError(f"{self.name}: {what}: code = {x['code']}: each run runs {' and '.join(self.group_codes)} (a run group), in one directory; "
                           "not yet of one code (write it in the job script, by that code's lines)")
    dep = set(self.one_run)  # (and the computed values worked out of them)
    for k, expr in self.computed.items():
      if set(calc_names(expr)) & dep:
        dep.add(k)
    self.one_run_dep = dep
    base = self.base or self
    known = set(self.axes) | set(self.zip) | {n for vs in self.zip_groups.values() for n in vs}
    self.values_known = known
    self.set_unit_script()
    if not script:
      return
    lines = self.script_text.splitlines(keepends=True)
    i = script_header_end(lines)
    wrong = sorted(block_names(script_blocks(lines[i:], i)) - self.one_run - self.block_codes() - known)
    if wrong:
      raise ValueError(self.block_problem(wrong) or f"{self.name}: the job script: # shipyard: for {', '.join(wrong)}: not a value "
                       f"of the study ({', '.join(sorted(known)) or 'none'}) nor one of its codes ({', '.join(base.codes)})")
    if not dims:
      return
    for u in self.uses:
      for v in [u["value"], *u.get("values", [])]:
        if v not in self.one_run:
          continue
        if u["as"] in COMPILE_USES:
          raise ValueError(f"{self.name}: {v} is in one run, but used at compile time ({u['as']}): a build per value cannot "
                           "be in one run (yet)")
        if u["as"] in ("env", "file"):
          raise ValueError(f"{self.name}: {v} is in one run, but used as {'an environment variable' if u['as'] == 'env' else 'a line of a file'}: "
                           f"that is one per run; write it in the job script inside a # shipyard: for {v} block instead")
    lines = self.script_text.splitlines(keepends=True)
    i = script_header_end(lines)
    bad = sorted(ph_names("".join(lines[:i])) & dep)
    if bad:
      raise ValueError(f"{self.name}: the job script's #SBATCH lines use {', '.join('{' + b + '}' for b in bad)}, which "
                       "vary within a run (in one run): a job's size and options are the run's")
    bad = sorted(ph_names(self.tasks) & dep)
    if bad:
      raise ValueError(f"{self.name}: tasks per run uses {', '.join('{' + b + '}' for b in bad)}, which vary within a run (in one run)")

  def block_codes(self) -> set:
    """The codes whose # shipyard: for CODE block is written once per build of the run (each copy its {code},
    {variant}, {CODE.env} …): those of a run group; a build alone: none (its block written once, as it is)."""
    return set(self.group_codes) if self.group is not None else set()

  def set_unit_script(self):
    """The job script as the runs of this view see it (unit_script): the blocks of codes and values they have once
    or not at all. Once the values in one run are known (check_one_run)."""
    raw = getattr(self, "script_raw", None)
    if not isinstance(raw, str) or not hasattr(self, "one_run"):
      return
    base = self.base or self
    unit = set(self.group_codes) if self.group is not None else {self.code}
    try:
      self.script_text = unit_script(raw, set(base.codes), unit, self.block_codes(), self.one_run, self.values_known,
                                     own=self.code if self.group is None else None)
    except ValueError as e:
      raise ValueError(f"{self.name}: {e}") from None

  def block_problem(self, names: list[str]) -> str | None:
    """Why # shipyard: for CODE does not fit (None: none of names is a code): a block of a code goes through its
    builds in a run group (several variants of it in one run), each copy with {CODE.env}, {CODE.prefix} … that build's."""
    base = self.base or self
    c = next((n for n in names if n in base.codes), None)
    if c is None:
      return None
    how = (f"# shipyard: for {c} goes through the builds of {c} that share a run: two or more variants of {c} in one run group "
           f"(Where: the same number), the block written once per build, {{{c}.env}}, {{{c}.prefix}}, {{{c}.variant}} in it that build's")
    if self.group is None:
      return (f"{self.name}: the job script: {how}. Here each build of {c} runs alone: no block, {{env}} and {{prefix}} are "
              "its build's")
    if c not in self.group_codes:  # (group_view names the group)
      return f"{self.name}: the job script: # shipyard: for {c}: {c} has no build in this run group"
    b = next(build_id(x, v) for x, v in self.unit if x == c)
    return (f"{self.name}: the job script: {how}. This run group has one build of {c} ({b}): no block, {{{c}.env}} and "
            f"{{{c}.prefix}} are its")

  def one_run_problem(self) -> str | None:
    """A value in one run that the job script does not go through: no block over it, none of its placeholders (nor of
    a computed value of it, nor {args} for one used as a flag)."""
    if not self.one_run_dims:
      return None
    lines = self.script_text.splitlines(keepends=True)
    i = script_header_end(lines)
    body = "".join(lines[i:])
    blocks, used = block_names(script_blocks(lines[i:], i)), ph_names(body)
    for dim in self.one_run_dims:
      if "code" in dim:  # (codes_env_problem: each build's environment and launch)
        continue
      mine = set(dim)
      for k, expr in self.computed.items():
        if set(calc_names(expr)) & mine:
          mine.add(k)
      if any(u["as"] == "flag" and u["value"] in dim for u in self.uses):
        mine.add("args")
      if not (blocks & set(dim)) and not (used & mine):
        n = dim[0]
        return (f"{', '.join(dim)} {'are' if len(dim) > 1 else 'is'} in one run, but the job script goes through none of "
                f"{'their' if len(dim) > 1 else 'its'} values: a # shipyard: for {n} block (its lines once per value, "
                f"with {{{n}}} that value), or {{{n}}} (all of them, separated by spaces) in a loop of your own")
    return None

  def run_groups(self) -> tuple[list[dict], list[str]]:
    """The runs' points: as points(), each with subs (None: one point; values in one run: the points it has,
    [{values, slug, key}]) and only the values not in one run (its slug and key: of those)."""
    points, problems = self.points()
    if not self.one_run and not self.groups:
      return [dict(p, subs=None, unit=self.build_of(p["values"])) for p in points], problems
    groups = {}
    for p in points:
      b = self.build_of(p["values"])
      k = self.group_of.get(b)
      drop = self.one_run | ({"code", "variant"} if k is not None else set())
      if not drop:
        groups[p["key"]] = dict(p, subs=None, unit=b)
        continue
      ax = {k2: v for k2, v in p["axes"].items() if k2 not in drop}
      if k is not None and len(self.units) > 1:  # (the group: in its runs' key and name)
        ax = {"run_group": "+".join(build_id(*x) for x in self.groups[k]["builds"]), **ax}
      key = json.dumps({k2: ax[k2] for k2 in sorted(ax)}, sort_keys=True)
      g = groups.get(key)
      if g is None:
        g = groups[key] = {"values": {k2: v for k2, v in p["values"].items() if k2 not in drop}, "axes": ax, "key": key,
                           "slug": self.slug(ax), "problem": None, "subs": [], "unit": b if k is None else k}
      g["subs"].append({"values": p["values"], "slug": p["slug"], "key": p["key"]})
      if p["problem"] and not g["problem"]:
        g["problem"] = f"{p['slug']}: {p['problem']}"
    return list(groups.values()), problems

  def build_of(self, values: dict) -> tuple[str, str]:
    """The build (code, variant) a point is of."""
    c = values.get("code", self.code)
    return c, values.get("variant", self.variants_of[c][0])

  # the points
  def lead_axes(self) -> dict:
    """The values the scaling goes through: {OVER: counts, size (strong) or local_size (weak): sizes}."""
    sc = self.scaling
    if not sc:
      return {}
    return {sc["over"]: sc["counts"], ("size" if sc["kind"] == "strong" else "local_size"): sc["size"]}

  def axis_names(self) -> list[str]:
    return list(self.lead_values()) + list(self.lead_axes()) + list(self.axes) + list(self.zip)

  def points(self) -> tuple[list[dict], list[str]]:
    """([{"values", "key", "slug", "problem"}], problems): the scaling's counts and sizes, times the product of
    [axes], times the rows of each group of [zip]; then what the scaling works out, and the hooks."""
    lead = self.lead_axes()
    names = list(lead) + list(self.axes)
    groups = [[dict(zip(g, row)) for row in zip(*g.values())] for g in self.zip_groups.values() if g]
    rows = [{k: v for part in parts for k, v in part.items()} for parts in itertools.product(*groups)]  # (each group's rows, crossed)
    out, problems = [], []
    tv = getattr(self, "try_values", None) or {}  # (a trial of some values only: the points of those)
    for cv, combo in itertools.product(self.lead_pairs(), itertools.product(*lead.values(), *self.axes.values())):
      for row in rows:
        axes = cv | dict(zip(names, combo)) | row
        if tv and any(n in axes and axes[n] not in vs for n, vs in tv.items()):
          continue
        p, problem = dict(axes), None
        try:
          self.derive(p)
          q = self.hook("point", dict(p))
          if q is False:
            continue
          if q is not None:
            p = dict(q)
          problem = self.hook("check", dict(p)) or None
        except ValueError as e:
          problem = str(e).removeprefix(f"{self.name}: ")
        key = json.dumps({k: axes[k] for k in sorted(axes)}, sort_keys=True)
        out.append({"values": p, "axes": axes, "key": key, "slug": self.slug(axes), "problem": problem})
        if problem:
          problems.append(f"{self.slug(axes)}: {problem}")
    return out, problems

  def derive(self, p: dict):
    """The scaling: {OVER} the count (a grid: its product, and {OVER_grid}); strong: {size} is the whole problem,
    {local_size} = size / count (per direction for a grid: it must divide); weak: {local_size} is the problem per
    one, {size} = local_size × count."""
    sc = self.scaling
    if not sc:
      return
    over, strong = sc["over"], sc["kind"] == "strong"
    grid = counts_of(p[over], over)
    count = 1
    for g in grid:
      count *= g
    p[over] = count
    p[f"{over}_grid"] = "x".join(map(str, grid))  # (always: a count alone is a grid of one)
    given = "size" if strong else "local_size"
    s = [number(x, given) for x in grid_parts(p[given], given, "a number or a grid (256x256x256)")]
    p[given] = size_value(s)
    if len(s) == 1:
      n = s[0]
      if strong:
        p["local_size"] = n // count if isinstance(n, int) and n % count == 0 else number(round(n / count, 6), "local_size")
      else:
        p["size"] = number(n * count, "size")
      return
    if len(grid) == 1 and count == 1:
      grid = [1] * len(s)
      p[f"{over}_grid"] = "x".join(map(str, grid))
    if len(grid) != len(s):
      eg = "x".join(["2"] + ["1"] * (len(s) - 1))
      raise ValueError(f"{given} {size_value(s)} has {len(s)} dimensions: give {over} as grids of {len(s)} "
                       f"(e.g. {eg}): how the problem is split")
    if strong:
      if any(not isinstance(n, int) or n % g for n, g in zip(s, grid)):
        raise ValueError(f"size {size_value(s)} does not split evenly over {over} {'x'.join(map(str, grid))}")
      p["local_size"] = size_value([n // g for n, g in zip(s, grid)])
    else:
      p["size"] = size_value([number(n * g, "size") for n, g in zip(s, grid)])

  @staticmethod
  def slug(axes: dict) -> str:
    s = "_".join(f"{k}={value_text(v)}" for k, v in axes.items()) or "point"
    s = re.sub(r"[^\w.=+-]", "-", s)
    return s if len(s) <= 80 else s[:60] + "-" + hashlib.sha1(s.encode()).hexdigest()[:10]

  # what a point needs and how it runs
  def ref_of(self, values: dict) -> str | None:
    """The branch, tag or commit of the code a point's build is of (a value used as the branch), or None: the
    variant's."""
    u = next((u for u in self.uses if u["as"] == "branch"), None)
    if u is None or u["value"] not in values:
      return None
    ref = self.fill(u["text"].replace("{}", value_text(values[u["value"]])), values, f"{u['value']} used as the branch").strip()
    if not REF_RE.fullmatch(ref) or ".." in ref:
      raise ValueError(f"{u['value']} used as the branch: {ref!r} is not a branch, tag or commit")
    return ref

  def instance(self, variant: str, p: dict, commit: str | None) -> str:
    """The build a point runs: an instance of the variant (the study changes the build: +RECIPE, or a value is the
    branch: #COMMIT, always), else the variant."""
    rid, rec = self.recipe(p)
    ref = self.ref_of(p)
    if not rid and not ref:
      return variant
    if rid:
      self.recipes[rid] = rec
    return instance_name(variant, commit if self.commit == "pin" or ref else None, rid)

  @staticmethod
  def fill(text, values: dict, where: str, lenient=False) -> str:
    """The placeholders in text: {name}, {name[i]} (the i-th part of 4x4x2, from 0), {a[0] * b[0]} (arithmetic of
    them), {{name}} for {name} itself. lenient: unknown ones stay."""
    def one(m):
      if m[1] is not None:  # ({{a * b}}: as it is)
        return "{" + m[1] + "}"
      if m[2] is not None:
        v = expr_value(m[2], values, where, lenient)
        return m[0] if v is None else v
      if m[3] is not None:
        return "{" + m[3] + "}"
      name, idx = m[4], m[5]
      if name not in values:
        if lenient:
          return m[0]
        raise ValueError(f"{where}: unknown placeholder {{{name}}} (known: {', '.join(sorted(values))}; "
                         f"{{{{{name}}}}} writes {{{name}}} itself; a shell variable is ${{NAME}})")
      v = values[name]
      if idx is None:
        return value_text(v)
      ps = parts_of(v)
      if int(idx) >= len(ps):
        if lenient:
          return m[0]
        raise ValueError(f"{where}: {{{name}[{idx}]}}: {value_text(v)} has {len(ps)} part(s), counted from 0")
      return ps[int(idx)]
    return ANY_PH.sub(one, str(text))

  def env_tokens(self) -> dict:
    """{env} (its runs running several codes: {CODE.env} of each) as the job script is filled: put_env puts its lines."""
    if getattr(self, "codes_in_run", False):  # (several builds of a code: each block's, the points' own)
      return {**{f"{c}.env": env_token(c) for c in self.group_codes if c not in self.several},
              **{f"{c}:{x}.env": env_token(f"{c}:{x}") for c, x in self.unit if c in self.several}}  # ({CODE:VARIANT.env})
    return {"env": ENV_TOKEN}

  def script_of(self, values: dict, lenient=False, late: dict | None = None, subs: list | None = None, tree: list | None = None) -> dict:
    """The job script of a run: {text (filled), sbatch (its options, without those shipyard sets), dropped (those),
    res {nodes, ntasks, time}, values (with {nodes} and {ntasks} of its #SBATCH lines, unless a point gives them,
    and {args}, the values used as flags), runtime (runtime_of)}. late: {placeholder: [texts]} filled with those
    (e.g. {launcher}: mpirun -n {ntasks}), joined by spaces. tree: a list to put the body in as fill_blocks shows it
    (values in one run: each # shipyard: for block with its copies)."""
    lines = self.script_text.splitlines(keepends=True)
    i = script_header_end(lines)
    head_text = "".join(lines[:i])
    per_point = (self.one_run_dep - self.one_run) if getattr(self, "one_run_dims", None) else set()  # (worked out per point)
    pre, waiting = self.computed_of(values, partial=True, skip=per_point)  # (those that need {nodes}, {ntasks}: after the #SBATCH lines)
    values = {**values, **pre}
    for k, need in waiting.items():
      if need in ("nodes", "ntasks") and re.search(r"(?<!\$)\{" + k + r"\b", head_text) and not lenient:
        raise ValueError(f"job script (#SBATCH lines): {{{k}}} is computed from {{{need}}}, which the #SBATCH lines give: "
                         f"not usable in them")
    head = self.fill(head_text, values, "job script (#SBATCH lines)", lenient)
    opts, dropped = sbatch_options(head)
    res = resources_of(opts)
    added = []  # (options of the job script not in its #SBATCH lines: --ntasks of tasks per run)
    if self.tasks:  # (the study says how many: over the #SBATCH lines; Slurm is asked for them too)
      n = self.tasks_of({"nodes": res["nodes"], **values}, lenient)
      src = res["ntasks_from"]
      if n is not None and src and not src.startswith("--nodes (") and res["ntasks"] != n:
        raise ValueError(f"*tasks per run* ({self.tasks}) gives {n} tasks, the job script's #SBATCH lines {res['ntasks']} ({src}): "
                         f"remove one of them, or make them agree")
      if n is not None:
        res.update(ntasks=n, ntasks_from=f"tasks = {self.tasks}")
        if not any(o.split("=", 1)[0] == "--ntasks" for o in opts):
          opts = opts + [f"--ntasks={n}"]
          added.append(f"--ntasks={n}")
    vals = {"nodes": res["nodes"], "ntasks": res["ntasks"], **values}
    if waiting:  # (the computed values that need {nodes}, {ntasks}; lenient: those it can)
      vals.update(self.computed_of({k: v for k, v in vals.items() if k not in pre}, partial=lenient, skip=per_point)[0])
    for k, parts in (late or {}).items():
      vals[k] = " ".join(x for x in (self.fill(p, vals, k, lenient) for p in parts) if x.strip())
    rt = self.runtime_of(vals, lenient)
    vals["args"] = rt["args"]
    on = self.profiled(values.get("repeat", 1))
    vals["profile"] = self.profile["command"] if on else ""
    if on:
      rt["env"] += self.profile["setup"]
      rt["env_from"] += ["profile"] * len(self.profile["setup"])
    points = None
    if getattr(self, "one_run_dims", None):  # (values in one run: its points, subs; the blocks once per value)
      body, points = self.fill_blocks(lines[i:], i, {**vals, **self.env_tokens()}, subs or [], lenient, tree)
      text = head + body
    else:
      text = head + self.fill("".join(lines[i:]), {**vals, **self.env_tokens()}, "job script", lenient)  # ({env}: put_env)
    text = drop_skipped(text)  # (the lines of blocks not written into these runs)
    return {"text": text if text.endswith("\n") else text + "\n", "sbatch": opts, "dropped": dropped, "res": res,
            "values": vals, "runtime": rt, "added": added,
            "points": [{k: x[k] for k in self.computed if k in x and k in per_point} for x in points] if points is not None else None}

  def fill_blocks(self, lines: list[str], at: int, vals: dict, subs: list[dict], lenient=False, tree: list | None = None) -> tuple[str, list[dict]]:
    """The body of a job script with values in one run: a # shipyard: for block once per value (its lines with that
    value's placeholders, after a comment naming it); outside one, such a value is all its values (of the points
    there), separated by spaces; so is a computed value worked out of them. {args} and {NAME[i]}, {a * b} of such a
    value only where it has one value. tree: a list to put the body in for the page (ph_tokens of each line; a block:
    {"block": {n, head, end, raw (its lines as written, ph_tokens), copies [{label, items}]}})."""
    base = {k: v for k, v in vals.items() if k not in self.computed}
    points = []
    for sv in subs:
      x = {**base, **sv}
      x.update(self.computed_of({k: v for k, v in x.items() if k not in self.computed}, partial=lenient)[0])
      x["args"] = self.runtime_of(x, lenient)["args"]
      points.append(x)
    vary = set(self.one_run) | set().union(*subs) | {k for k in set().union(*points) if k not in vals or len({json.dumps(x.get(k), default=str) for x in points}) > 1} if points else set(self.one_run)  # (and the points' own: {point_dir}, {CODE.env} of its build …, also of one point: {point_dir} of the run is its directory, of a point the point's)
    groups = {n: dim for dim in self.one_run_dims for n in dim}

    def here(ctx):
      v, multi = dict(vals), set()
      for k in vary:
        xs = list(dict.fromkeys(value_text(x[k]) for x in ctx if k in x))
        if len(xs) == 1:
          v[k] = next(x[k] for x in ctx if k in x)
        elif xs:
          v[k], multi = " ".join(xs), multi | {k}
        else:
          v.pop(k, None)
      return v, multi

    def one_line(line, ctx, n):
      v, multi = here(ctx)
      for m in ANY_PH.finditer(line):
        names = {x for x, _ in EXPR_NAME.findall(m[2])} if m[2] is not None else {m[4]} if m[4] is not None and (m[5] is not None or m[4] == "args") else set()
        bad = sorted(names & multi)
        if bad and not lenient:
          what = "{args} (the flags)" if bad == ["args"] else ", ".join("{" + b + "}" for b in bad)
          raise ValueError(f"the job script, line {n}: {m[0]}: {what} has several values here (in one run): only inside a "
                           f"# shipyard: for {next((b for b in bad if b in groups), sorted(self.one_run)[0])} block")
      return self.fill(line, v, f"job script, line {n}", lenient)

    def render(nodes, ctx, n0):
      out, n = [], n0
      for x in nodes:
        if isinstance(x, str):
          n += 1
          out.append(one_line(x, ctx, n))
          continue
        ind = x["line"][:len(x["line"]) - len(x["line"].lstrip())]
        code = next((nm for nm in x["names"] if nm in self.block_codes()), None)
        if code:  # (# shipyard: for CODE: once per build of the code, its {CODE.env}, {CODE.prefix} …)
          combos = {}
          for c in ctx:
            if (c.get("code") or self.code) == code:  # (one code: no value code)
              combos.setdefault(value_text(c.get("variant", "")), []).append(c)
          for val, part in combos.items():
            out.append(f"{ind}# {code}:{val}\n")
            out += render(x["body"], part, x["n"])
          n = x["n"] + sum(1 for _ in x["body"])
          continue
        names = list(dict.fromkeys(m for nm in x["names"] for m in groups.get(nm, [nm])))
        combos = {}
        for c in ctx:
          combos.setdefault(tuple(value_text(c.get(k, "")) for k in names), []).append(c)
        for key, part in combos.items():
          out.append(f"{ind}# {', '.join(f'{k}={val}' for k, val in zip(names, key))}\n")
          out += render(x["body"], part, x["n"])
        n = x["n"] + sum(1 for _ in x["body"])
      return out

    def as_written(nodes):
      return "".join(drop_skipped(x) if isinstance(x, str) else x["line"] + as_written(x["body"]) + x["line"][:len(x["line"]) - len(x["line"].lstrip())]
                     + "# shipyard: end\n" for x in nodes)

    def same(ctx):  # (the values the same in each copy: a block as written shows those, the others as written)
      v, multi = here(ctx)
      return {k: x for k, x in v.items() if k not in multi and not (isinstance(x, str) and "\x00shipyard-env" in x)}

    def items(nodes, ctx):  # (the page's view: as render, each block with its copies and as written)
      out = []
      for x in nodes:
        if isinstance(x, str):
          if SKIP_LINE not in x:
            out += ph_tokens(x, here(ctx)[0])
          continue
        ind = x["line"][:len(x["line"]) - len(x["line"].lstrip())]
        code = next((nm for nm in x["names"] if nm in self.block_codes()), None)
        combos = {}
        if code:
          for c in ctx:
            if (c.get("code") or self.code) == code:
              combos.setdefault(f"{code}:{value_text(c.get('variant', ''))}", []).append(c)
        else:
          names = list(dict.fromkeys(m for nm in x["names"] for m in groups.get(nm, [nm])))
          for c in ctx:
            combos.setdefault(", ".join(f"{k}={value_text(c.get(k, ''))}" for k in names), []).append(c)
        out.append({"block": {"n": x["n"], "head": x["line"], "end": f"{ind}# shipyard: end\n",
                              "raw": ph_tokens(as_written(x["body"]), same(ctx)),
                              "copies": [{"label": f"{ind}# {k}\n", "items": items(x["body"], part)} for k, part in combos.items()]}})
      return out
    nodes = script_blocks(lines, at)
    text = "".join(render(nodes, points, at))
    if tree is not None:
      tree += items(nodes, points)
    return text, points

  def computed_of(self, values: dict, partial=False, skip=()) -> tuple[dict, dict]:
    """The study's computed values of a run ({name: number or grid text}, in their order) and, partial, those not
    worked out for a value not there (yet): {name: the value it needs}. Not partial: that is an error too. skip:
    those not worked out here (of values in one run: per point)."""
    out, late = {}, {}
    for k, expr in self.computed.items():
      if k in skip:
        continue
      if k in values and k not in out:
        raise ValueError(f"computed value {k}: the name of a value of the run ({{{k}}}): rename it")
      try:
        out[k] = grid_text(calc(expr, {**values, **out}))
      except UnknownName as e:
        if not partial:
          raise ValueError(f"computed value {k} = {expr}: {e}" + (" (a computed value before it that is not worked out)" if e.name in self.computed else "")) from None
        late[k] = late.get(e.name, e.name)
      except ValueError as e:
        raise ValueError(f"computed value {k} = {expr}: {e}") from None
    return out, late

  def tasks_of(self, values: dict, lenient=False) -> int | None:
    """The number of tasks of a run (tasks = "{gpus} * 2"); None if it cannot be worked out yet (lenient)."""
    text = self.fill(self.tasks, values, "*tasks per run*", lenient)
    try:
      if ANY_PH.search(text):
        raise ValueError(f"{text}: a value not known")
      v = eval_expr(parse_expr(text, "tasks"), {})
      if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v) or v < 1:
        raise ValueError(f"{text} = {v}: not a whole number of 1 or more")
    except (ValueError, ZeroDivisionError, TypeError) as e:
      if lenient:
        return None
      raise ValueError(f"*tasks per run* ({self.tasks}): {e}") from None
    return int(v)

  @staticmethod
  def node_hours(res: dict) -> float | None:
    h = time_hours_or_none(res.get("time"))
    return None if h is None else int(res.get("nodes", 1)) * h


def run_layers(cfg: Config, code: str, target: str, variant: str, needs_order: list[tuple]) -> list[tuple[str, dict]]:
  """[(where, run table)] of a build, least specific first: machine, environment, the codes it needs (all levels,
  the ones needed first), the code."""
  t = cfg.targets[target]
  out = [(f"machines.{t['_machine']}.run", cfg.machines[t["_machine"]].get("run", {})),
         (f"machines.{t['_machine']}.envs.{t['_env']}.run", t.get("_env_run", {}))]
  out += [(f"codes.{d}.run", cfg.codes[d].get("run", {})) for d, _ in needs_order]
  out.append((f"codes.{code}.run", cfg.codes[code].get("run", {})))
  return out


def merge_run(layers: list[tuple[str, dict]]) -> dict:
  """The run settings of the layers: env lines and sbatch options add up, srun, rank_wrapper and launcher are
  replaced, requires_run_env adds up; vars: the more specific layer's win (vars_src: the layer each is from)."""
  out = {"env": [], "sbatch": [], "srun": None, "rank_wrapper": "", "launcher": None, "parallel": None, "requires_run_env": [],
         "vars": {}, "vars_src": {}}
  for where, layer in layers:
    layer = run_table(layer, where or "run")  # (scheduler, launch: as launcher, srun)
    out["vars"].update(layer.get("vars", {}))
    out["vars_src"].update({k: where for k in layer.get("vars", {})})
    out["env"] += as_lines(layer.get("env"))
    out["sbatch"] += list(layer.get("sbatch", []))
    out["requires_run_env"] += [v for v in layer.get("requires_run_env", []) if v not in out["requires_run_env"]]
    for k in ("srun", "rank_wrapper", "launcher", "parallel"):
      if k in layer:
        out[k] = layer[k]
  out["env"] = list(dict.fromkeys(out["env"]))
  return out


def run_dir_name(target: str) -> str:
  """A target as a directory name: daint%gnu: daint@gnu (no % in paths that sbatch reads)."""
  base, _, env = target.partition("%")
  return base + (f"@{variant_dir(env)}" if env else "")


def own_options(study: Study, a: dict) -> list[tuple[str, str]]:
  """[(option, why)] that shipyard sets in the job script of an array."""
  limit = f"%{study.array_limit}" if study.array_limit else ""
  return [(f"--job-name=shipyard:{study.name}", "its name in the queue (squeue): shipyard and the study"),
          (f"--comment=study:{study.name}/{a['target']}/a{a['id']}", "how shipyard finds its jobs again: the study, the machine, the array"),
          (f"--array=0-{a['ntasks'] - 1}{limit}", f"one task per run of the array ({a['ntasks']}: the runs on this machine with this build and these options)"
           + (f"; at most {study.array_limit} at once (array limit)" if limit else "")),
          (f"--output={a['jobdir']}/slurm-%a.out", "Slurm's own output of each task (what a run prints goes to its stdout and stderr)")]


def ph_tokens(text: str, values: dict) -> list[dict]:
  """A text in parts, for showing where each placeholder's value comes from: [{"t": text} | {"ph": name, "raw":
  "{name[0]}", "value": its value}] ({{name}}: text)."""
  out, at = [], 0
  for m in ANY_PH.finditer(str(text)):
    if m.start() > at:
      out.append({"t": text[at:m.start()]})
    if m[1] is not None or m[3] is not None:
      out.append({"t": "{" + (m[1] if m[1] is not None else m[3]) + "}"})
    elif m[2] is not None:
      try:
        v = expr_value(m[2], values, "", True)
      except ValueError:
        v = None
      names = [n for n, _ in EXPR_NAME.findall(m[2]) if n in values]
      out.append({"ph": names[0], "names": list(dict.fromkeys(names)), "raw": m[0], "value": v} if v is not None and names else {"t": m[0]})
    else:
      name, idx = m[4], m[5]
      v = values.get(name)
      if v is None:
        out.append({"t": m[0]})
      else:
        ps = parts_of(v) if idx is not None else None
        out.append({"ph": name, "raw": m[0], "value": value_text(v) if idx is None else (ps[int(idx)] if int(idx) < len(ps) else m[0])})
    at = m.end()
  if at < len(text):
    out.append({"t": text[at:]})
  return out


# --- Arithmetic of values and grids: {a[0] * b[0]} in a placeholder, and the study's computed values ------------
# A grid (2x3x4) goes part by part: 2x3x4 * 3 = 6x9x12, 2x3x4 * 5x6x7 = 10x18x28; / must divide (// rounds down)
GRID_FULL = re.compile(r"\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)+")  # (a value that is a grid: 16x16x16x16)
GRID_LIT = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)+(?![\w.])")  # (a grid written in: 1x1x2x2)
REDUCE_FUNCS = {"prod": math.prod, "sum": sum, "len": len, "mean": lambda x: sum(x) / len(x)}  # (a grid: one number)
PART_FUNCS = {"abs": abs, "round": round, "int": int, "float": float, "sqrt": math.sqrt, "log": math.log, "log2": math.log2,
              "log10": math.log10, "exp": math.exp}  # (part by part)
CALC_FUNCS = {*REDUCE_FUNCS, *PART_FUNCS, "min", "max"}


class UnknownName(ValueError):
  """A name in an expression that is not a value (yet): .name."""
  def __init__(self, name):
    super().__init__(f"unknown placeholder {{{name}}}")
    self.name = name


def grid_text(v) -> str:
  """A number (whole: without .0) or a grid (2x3x4) as text."""
  one = lambda x: str(int(x)) if isinstance(x, (int, float)) and float(x).is_integer() else repr(x)  # noqa: E731
  return "x".join(one(x) for x in v) if isinstance(v, list) else one(v)


def as_grid(v, name):
  """A value as a number, or a grid (a list of numbers: 4x4x2, [4, 4, 2])."""
  ps = [value_text(x) for x in v] if isinstance(v, (list, tuple)) else parts_of(v)
  try:
    xs = [number(x, name) for x in ps]
  except ValueError:
    raise ValueError(f"{name} = {value_text(v)!r}: not a number or a grid") from None
  if not xs:
    raise ValueError(f"{name}: empty")
  return xs[0] if len(xs) == 1 else xs


def calc_names(expr: str) -> list[str]:
  """The names of values an expression uses (not its functions, not grids written in)."""
  try:
    tree = ast.parse(GRID_LIT.sub("0", str(expr)).strip(), mode="eval")
  except SyntaxError:
    return []
  return list(dict.fromkeys(n.id for n in ast.walk(tree) if isinstance(n, ast.Name)
                            and not any(isinstance(c, ast.Call) and c.func is n for c in ast.walk(tree))))


def calc(expr: str, env: dict, exact=True):
  """The value of an expression of values (a number, or a grid: a list): + - * / // % **, ( ), x[0], prod, sum, len,
  mean (a grid: one number), min, max (of a grid, or part by part), abs, round, sqrt … (part by part). exact (a
  placeholder: sizes, counts): / of whole numbers must divide; else (a derived column) / is as usual (5 / 2: 2.5)."""
  lits = {}

  def lit(m):
    k = f"_grid{len(lits)}_"
    lits[k] = [number(x, m[0]) for x in m[0].split("x")]
    return k
  try:
    tree = ast.parse(GRID_LIT.sub(lit, str(expr)).strip(), mode="eval")
  except SyntaxError as e:
    raise ValueError(f"{e.msg}") from None

  def each(f, *args):  # (part by part; a number goes with every part)
    grids = [a for a in args if isinstance(a, list)]
    if not grids:
      return f(*args)
    n = len(grids[0])
    if any(len(g) != n for g in grids):
      raise ValueError(f"{' and '.join(grid_text(g) for g in grids)}: grids of {' and '.join(str(len(g)) for g in grids)} parts")
    return [f(*(a[i] if isinstance(a, list) else a for a in args)) for i in range(n)]

  def div(a, b, how):
    if b == 0:
      raise ValueError("division by zero")
    if how == "/":
      if exact and isinstance(a, int) and isinstance(b, int):
        if a % b:
          raise ValueError(f"{a} / {b} does not divide (// rounds down)")
        return a // b
      return a / b
    return a // b if how == "//" else a % b

  def ev(n):
    if isinstance(n, ast.Expression):
      return ev(n.body)
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
      return n.value
    if isinstance(n, ast.Name):
      if n.id in lits:
        return lits[n.id]
      if n.id not in env:
        raise UnknownName(n.id)
      return as_grid(env[n.id], n.id)
    if isinstance(n, ast.Subscript):
      v, i = ev(n.value), ev(n.slice)
      if not isinstance(i, int):
        raise ValueError("[i]: a whole number")
      ps = v if isinstance(v, list) else [v]
      if not -len(ps) <= i < len(ps):
        raise ValueError(f"[{i}]: {grid_text(v)} has {len(ps)} part(s), counted from 0")
      return ps[i]
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
      return each((lambda x: -x) if isinstance(n.op, ast.USub) else (lambda x: x), ev(n.operand))
    if isinstance(n, ast.BinOp):
      a, b, op = ev(n.left), ev(n.right), type(n.op)
      f = {ast.Add: lambda x, y: x + y, ast.Sub: lambda x, y: x - y, ast.Mult: lambda x, y: x * y,
           ast.Div: lambda x, y: div(x, y, "/"), ast.FloorDiv: lambda x, y: div(x, y, "//"), ast.Mod: lambda x, y: div(x, y, "%"),
           ast.Pow: lambda x, y: x ** y if isinstance(x, int) and isinstance(y, int) and y >= 0 else float(x) ** float(y)}.get(op)
      if f:
        return each(f, a, b)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in CALC_FUNCS and not n.keywords:
      name, args = n.func.id, [ev(a) for a in n.args]
      if name in REDUCE_FUNCS:
        if len(args) != 1:
          raise ValueError(f"{name}(): one value")
        return REDUCE_FUNCS[name](args[0] if isinstance(args[0], list) else [args[0]])
      if name in ("min", "max"):
        f = min if name == "min" else max
        if len(args) == 1:
          return f(args[0]) if isinstance(args[0], list) else args[0]
        return each(lambda *xs: f(xs), *args)
      try:
        return each(PART_FUNCS[name], *args)
      except (TypeError, ValueError) as e:
        raise ValueError(f"{name}(): {e}") from None
    raise ValueError("only values, numbers, grids (2x2x1), + - * / // % **, ( ), x[0] and "
                     f"{', '.join(sorted(CALC_FUNCS))}")
  try:
    return ev(tree)
  except (OverflowError, ZeroDivisionError) as e:
    raise ValueError(str(e)) from None


def check_calc(expr: str, where: str):
  """An expression of values (calc) checked for what it is made of (its names: 1s; dividing, grids of other sizes: not
  known yet)."""
  try:
    calc(expr, {n: 1 for n in calc_names(expr)})
  except UnknownName:
    pass
  except ValueError as e:
    if not re.search(r"divi|grids of|part\(s\)", str(e)):
      raise ValueError(f"{where} = {expr}: {e}") from None


def computed_order(d: dict, taken: set, where: str) -> dict:
  """[computed] of a study (NAME = "expression"), checked, in the order they are worked out (one may use another)."""
  if not isinstance(d, dict):
    raise ValueError(f"{where}: [computed]: NAME = \"expression\" (e.g. ranks_grid = \"nodes_grid * node_ranks\")")
  deps = {}
  for k, expr in d.items():
    w = f"{where}: computed value {k}"
    if not re.fullmatch(r"[A-Za-z_]\w*", k):
      raise ValueError(f"{w}: a name (letters, digits, _; not first a digit)")
    if k in taken:
      raise ValueError(f"{w}: the name of a value of What varies: rename one")
    if not isinstance(expr, (str, int, float)) or isinstance(expr, bool) or not str(expr).strip():
      raise ValueError(f"{w}: an expression (e.g. \"nodes_grid * node_ranks\")")
    check_calc(str(expr), w)  # (checked: what it may hold)
    deps[k] = [n for n in calc_names(str(expr)) if n in d]
    if k in deps[k]:
      raise ValueError(f"{w} = {expr}: uses itself")
  out, todo = {}, dict(deps)
  while todo:
    ready = [k for k, ds in todo.items() if all(x in out for x in ds)]
    if not ready:
      raise ValueError(f"{where}: computed values {', '.join(todo)}: each needs another (a cycle)")
    for k in ready:
      out[k] = str(d[k]).strip()
      del todo[k]
  return out


def expr_value(expr: str, values: dict, where: str, lenient=False) -> str | None:
  """{a[0] * b[0]}: its value, as a text (a whole number without .0, a grid 2x3x4). None: not one (no value of the run
  in it: e.g. {x-y} of a text), or (lenient) one that cannot be worked out yet."""
  names = EXPR_NAME.findall(expr)
  if not any(n in values for n, _ in names) and not any(i for _, i in names):
    return None
  try:
    return grid_text(calc(expr, values))
  except ValueError as e:
    if lenient:
      return None
    raise ValueError(f"{where}: {{{expr.strip()}}}: {e}") from None


def job_script(study: Study, a: dict) -> str:
  """The job script of an array (Slurm, or the shell launcher: then the #SBATCH lines are comments and it runs once
  per task). a: {id, jobdir, ntasks, target, sbatch: [options], env_sh, requires_run_env, launcher}."""
  q = shlex.quote
  jd = a["jobdir"]
  lines = ["#!/bin/bash", f"# shipyard: study {study.name}, {a['target']}, array {a['id']} ({a['ntasks']} runs)"]
  if a["launcher"] == "slurm":
    lines += [f"#SBATCH {o}" for o, _ in own_options(study, a)]
    lines += [f"#SBATCH {o}" for o in a["sbatch"]]
  lines.append(f"""
# 1. the run's own settings (task table: tasks/INDEX.sh, sourced by the array index)
task=${{SLURM_ARRAY_TASK_ID:-${{SHIPYARD_TASK:-0}}}}
source {q(jd)}/tasks/$task.sh
mkdir -p "$RUN_DIR" && cd "$RUN_DIR" || exit 2
[ -z "${{SHIPYARD_SHARED_DIR:-}}" ] || mkdir -p "$SHIPYARD_SHARED_DIR" || exit 2
[ -e shipyard.cancel ] && {{ echo "cancelled $(date +%s)" > shipyard.exit; exit 0; }}
rm -f shipyard.exit
echo "$(date +%s) $(hostname)" > shipyard.started
exec > stdout 2> stderr
# 2. the run's script (job.sh in its directory): its {{env}} loads the environment (the build's env.sh, the run settings)
eval "$SHIPYARD_LAUNCH"
rc=$?
echo "$rc $(date +%s)" > shipyard.exit
exit $rc
""")
  return "\n".join(lines)


def uenv_start(sbatch) -> str | None:
  """The uenv a job runs in (#SBATCH --uenv, --view), as the command that starts it by hand; None: none."""
  u, view = uenv_of(sbatch)
  return None if not u else f"uenv start {shlex.quote(u)}" + (f" --view={shlex.quote(view)}" if view else "")


def uenv_run(sbatch) -> str | None:
  """The uenv a job runs in, as the command that runs a command in it (… -- COMMAND); None: none."""
  u, view = uenv_of(sbatch)
  return None if not u else "uenv run" + (f" --view={shlex.quote(view)}" if view else "") + f" {shlex.quote(u)} --"


def uenv_of(sbatch) -> tuple[str | None, str | None]:
  """(the uenv, its view) of a job's sbatch options (--uenv, --view)."""
  opts, i, sb = {}, 0, list(sbatch or [])
  while i < len(sb):  # (--uenv=X, or --uenv X)
    k, eq, v = str(sb[i]).partition("=")
    if not eq and i + 1 < len(sb) and not str(sb[i + 1]).startswith("-"):
      v, i = sb[i + 1], i + 1
    opts[k] = v
    i += 1
  return opts.get("--uenv") or None, opts.get("--view") or None


def env_file(run_id, study: str, target: str, slug: str, rep, rr: dict, env_sh: str) -> str:
  """shipyard.env.sh: the environment a run's job had before its launch (the build's env.sh, then the run
  environment), to source by hand on the machine (a login node, an allocation of one's own): it runs nothing and
  stays in the directory it is sourced in. A uenv the job ran in (#SBATCH --uenv, --view): named, to start first."""
  q, sb, start = shlex.quote, list(rr.get("sbatch") or []), uenv_start(rr.get("sbatch"))
  lines = [f"# shipyard: the environment of run {run_id} (study {study}, {target}, {slug}, r{rep}) as its job had it,",
           "# before the launch. Source it (bash) on the machine, on a login node or in an allocation of your own:",
           "# it runs nothing and stays in the directory you are in.",
           f"# The job's options: {' '.join(sb) or '(none)'}"]
  if start:
    lines += [f"# The job ran in a uenv (#SBATCH --uenv): start it first: {start}",
              f'[ -n "${{UENV_MOUNT_LIST:-}}${{UENV_VIEW:-}}" ] || echo "{ENV_FILE}: not in a uenv; the job ran in one: {start}" >&2']
  lines += ["", "# 1. the build's environment (of its snapshot, as the job had it)", f"source {q(env_sh)}",
            "# 2. the run environment: the machine's, its environment's, the codes', the study's (this point's)"]
  lines += list(rr.get("run_env") or []) or [":"]
  if rr.get("shared_used"):
    lines += ["# the directory the study's runs share ({shared_dir})", f"export SHIPYARD_SHARED_DIR={q(rr['shared_dir'])}"]
  lines += ["# 3. what the job ran (not run here): in its directory, its job script", f"SHIPYARD_RUN_DIR={q(rr['run_dir'])}",
            f"SHIPYARD_LAUNCH={q(rr['launch'])}", ""]
  return "\n".join(lines)


def task_file(run: dict) -> str:
  """tasks/INDEX.sh: what a run of an array has of its own: its directory, its run environment (the run tables
  and the study's, with its values), the launch."""
  env = "\n".join("  " + l for l in run["run_env"]) or "  :"
  shared = f"export SHIPYARD_SHARED_DIR={shlex.quote(run['shared_dir'])}\n" if run.get("shared_used") else ""
  return (f"RUN_DIR={shlex.quote(run['run_dir'])}\n{shared}"
          f"shipyard_run_env() {{\n{env}\n}}\n"
          f"SHIPYARD_LAUNCH={shlex.quote(run['launch'])}\n")


def shell_runner(jobdir: str, n: int, slots: str | None = None, parallel: int = 1) -> str:
  """The shell launcher: the tasks of an array one after another (in a detached job of its own), each once it has
  one of the machine's slots (slots: their directory; parallel: how many there are), which every array of every
  study on the machine shares: no more runs at once than that (with flock; without it, an array's alone)."""
  q = shlex.quote
  take = (f"  if command -v flock >/dev/null 2>&1; then  # (a slot of the machine: wait for one)\n"
          f"    while :; do for s in $(seq 1 {parallel}); do exec 9>{q(slots)}/slot$s; flock -n 9 && break 2; exec 9>&-; done; sleep 2; done\n"
          f"  fi\n") if slots else ""
  return ((f"mkdir -p {q(slots)}\n" if slots else "") + f"for i in $(seq 0 {n - 1}); do\n{take}"
          f"  SHIPYARD_TASK=$i bash {q(jobdir)}/job.sh\n  exec 9>&-\ndone\nexit 0\n")


def set_lines(text: str, lines: list[tuple[str, str]]) -> str:
  """A file with the values used as its lines: each replaces the lines that begin with its start (steps = …), or
  is added at the end."""
  out = text.split("\n") if text else []
  if out and out[-1] == "":
    out.pop()
  for start, line in lines:
    hit = False
    if start:
      for i, old in enumerate(out):
        rest = old.lstrip()
        if rest.startswith(start) and (len(rest) == len(start) or not (start[-1].isalnum() or start[-1] == "_")
                                       or not (rest[len(start)].isalnum() or rest[len(start)] == "_")):
          out[i] = old[:len(old) - len(rest)] + line
          hit = True
    if not hit:
      out.append(line)
  return "\n".join(out) + "\n"


# A value's unit (unit: the number as read, or as a derived column's expression gives it) and the unit it is in in
# the results (show; default: unit): converted when it is read. A name taken of each code (or a derived column of it) is
# one column when they all show the same unit; else one column of each (NAME [UNIT]). SI and binary prefixes on s, min,
# h, B, bit, Flop, flops, Hz, …; a rate X/Y.
UNIT_PREFIX = {"": 1, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "P": 1e15, "E": 1e18, "m": 1e-3, "u": 1e-6, "µ": 1e-6,
               "μ": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "Ki": 2 ** 10, "Mi": 2 ** 20, "Gi": 2 ** 30, "Ti": 2 ** 40, "Pi": 2 ** 50}
UNIT_BASE = {"s": ("s", 1), "sec": ("s", 1), "min": ("s", 60), "h": ("s", 3600), "B": ("B", 1), "byte": ("B", 1), "bytes": ("B", 1),
             "bit": ("bit", 1), "b": ("bit", 1), "Flop": ("flop", 1), "flop": ("flop", 1), "FLOP": ("flop", 1),
             "Flops": ("flop/s", 1), "flops": ("flop/s", 1), "FLOPS": ("flop/s", 1), "Hz": ("Hz", 1)}


def unit_scale(u) -> tuple[str, float] | None:
  """(its kind, its size in the kind's unit) of a unit: s, ms, µs, min, h, GB/s, GiB, GFlop/s, Gflops, it/s (of a
  count, X/s: X its kind); None: not one known."""
  u = str(u or "").strip().replace(" ", "")
  if u.count("/") == 1:
    a, b = u.split("/")
    x, y = unit_scale(a) or ((a, 1.0) if re.fullmatch(r"[A-Za-z_]+", a) else None), unit_scale(b)
    return (f"{x[0]}/{y[0]}", x[1] / y[1]) if x and y else None
  for base in sorted(UNIT_BASE, key=len, reverse=True):
    if u.endswith(base) and u[:-len(base)] in UNIT_PREFIX:
      kind, f = UNIT_BASE[base]
      return kind, UNIT_PREFIX[u[:-len(base)]] * f
  return None


def unit_factor(src, dst) -> float | None:
  """What a value in unit src is multiplied by to be in unit dst (1: the same, or one of them none); None: it cannot
  be (not the same kind: s and GB/s; or one not known)."""
  src, dst = str(src or "").strip(), str(dst or "").strip()
  if not src or not dst or src == dst:
    return 1.0
  a, b = unit_scale(src), unit_scale(dst)
  return a[1] / b[1] if a and b and a[0] == b[0] else None


def show_unit(x) -> str:
  """The unit a value taken or derived column is in in the results: its show, else its unit ("": none)."""
  return str(x.get("show") or x.get("unit") or "").strip()


def column_keys(cols) -> list[str]:
  """The column of each value taken and derived column (in order): its name, or (a name in more than one unit in the
  results, show_unit: one column of each) NAME [UNIT] (the one without a unit: NAME)."""
  shows = {}
  for x in cols:
    shows.setdefault(x["name"], set()).add(show_unit(x))
  return [f"{x['name']} [{show_unit(x)}]" if len(shows[x["name"]]) > 1 and show_unit(x) else x["name"] for x in cols]


def set_columns(cols):
  """Each value taken and derived column: its column (_col, column_keys)."""
  for x, k in zip(cols, column_keys(cols)):
    x["_col"] = k


def col_of(x) -> str:
  """The column of a value taken or derived column (set_columns; else its name)."""
  return x.get("_col") or x["name"]


def column_units(cols) -> dict:
  """{column: its unit in the results} (column_keys, show_unit)."""
  return {k: show_unit(x) for x, k in zip(cols, column_keys(cols)) if show_unit(x)}


def split_names(cols) -> dict:
  """{name: {unit in the results: [the codes of those in it ("" of every code)]}} of the names in more than one."""
  out = {}
  for x in cols:
    out.setdefault(x["name"], {}).setdefault(show_unit(x), []).append(str(x.get("code") or ""))
  return {n: us for n, us in out.items() if len(us) > 1}


def units_text(us: dict) -> str:
  """GFlop/s: kronos, quda; MFlop/s: grid (split_names)."""
  return "; ".join(f"{u or 'no unit'}: {', '.join(c or 'every code' for c in cs)}" for u, cs in us.items())


def check_extract(rows, where: str) -> list[dict]:
  """[[extract]]: the values taken from each run's files: name, file (a pattern; stdout), how (regex: its ( ) is the
  value; csv: a column; json: a key), type, match (first, last, all)."""
  if not isinstance(rows, list):
    raise ValueError(f"{where}: [[extract]] tables (name, file, how, regex/column/key, type)")
  for e in rows:
    bad = set(e) - EXTRACT_KEYS
    how = e.get("how", "regex")
    if bad or not e.get("name"):
      raise ValueError(f"{where}: each value taken needs a name (and file, how, regex/column/key, type, match): {e}")
    if how not in EXTRACT_HOW:
      raise ValueError(f"{where}: {e['name']}: how = regex, csv (a column), json (a key) or file (the whole file)")
    if how == "file":
      pass
    elif how == "regex":
      if not e.get("regex"):
        raise ValueError(f"{where}: {e['name']}: the pattern (a regular expression; its ( ) is the value)")
      try:
        rx = re.compile(e["regex"], re.M)
      except re.error as x:
        raise ValueError(f"{where}: {e['name']}: the pattern: {x}") from None
      g = e.get("group")
      if g is not None and not (isinstance(g, int) and not isinstance(g, bool) and 0 <= g <= rx.groups
                                or isinstance(g, str) and g in rx.groupindex):
        raise ValueError(f"{where}: {e['name']}: group = which ( ) of the pattern is the value: 1 to {rx.groups} "
                         f"(0: the whole match){', or its name: ' + ', '.join(rx.groupindex) if rx.groupindex else ''}")
    elif not str(e.get("column" if how == "csv" else "key", "")).strip():
      raise ValueError(f"{where}: {e['name']}: " + ("the column (its name in the header, or its number from 0)"
                                                         if how == "csv" else "the key (e.g. timings.solve; list items by number)"))
    if "where" in e:
      w = e["where"]
      if how != "csv":
        raise ValueError(f"{where}: {e['name']}: where = the rows of a CSV column (how = \"csv\") only")
      if not (isinstance(w, str) or isinstance(w, list) and all(isinstance(x, str) for x in w)):
        raise ValueError(f"{where}: {e['name']}: where = a condition (e.g. 'solver == \"cg\" and N >= 16'), or a list of them")
      csv_where(w, None, f"{where}: {e['name']}: where")
    if str(e.get("file") or "").strip():
      check_path(e["file"], f"{where}: {e['name']}: the file")
    if e.get("type", "float") not in ("float", "int", "str"):
      raise ValueError(f"{where}: {e['name']}: type = float, int or str")
    for k in ("unit", "show"):
      if k in e and (not isinstance(e[k], str) or "\n" in e[k]):
        raise ValueError(f"{where}: {e['name']}: {k} = a text (e.g. \"s\", \"GB/s\")")
    fs = e.get("files", "all")
    if fs not in EXTRACT_FILES and not (isinstance(fs, int) and not isinstance(fs, bool) and fs >= 0):
      raise ValueError(f"{where}: {e['name']}: files = {', '.join(EXTRACT_FILES)} or a number n (the n-th, from 0; "
                       "a pattern that matches several files: which)")
    m = e.get("match", "last")
    if m not in ("first", "last", "all") and not (isinstance(m, int) and not isinstance(m, bool) and m >= 0):
      raise ValueError(f"{where}: {e['name']}: match = first, last (default), all, or a number n (the n-th, from 0)")
  for e in rows:  # (the number read, in unit, converted into show)
    if e.get("type", "float") != "str" and unit_factor(e.get("unit"), e.get("show")) is None:
      raise ValueError(f"{where}: {e['name']}{' (of ' + e['code'] + ')' if e.get('code') else ''}: its unit {str(e['unit']).strip()} cannot be "
                       f"converted into {str(e['show']).strip()} (in the results): not the same kind (s, ms, µs, min, h; GB/s, MiB/s; "
                       "GFlop/s …), or one not known")
  return rows


def check_path(path: str, where: str) -> str:
  """A path in a run's directory (a pattern), not an absolute one."""
  p = str(path or "").strip().removeprefix("./")
  if not p or p.startswith(("/", "~", "$")) or ".." in Path(p).parts:
    raise ValueError(f"{where}: {p!r}: a path in the run's directory (where its job script runs: e.g. out/timings.json), "
                     f"not an absolute one. A file written elsewhere: copy it there at the end of the job script "
                     f"(cp \"$SCRATCH/out.json\" .)")
  return p


def check_outputs(rows, where: str) -> list[dict]:
  """[[output]]: the files a run writes: name (what Data from each run calls it; default: its path), path (in the
  run's directory: a pattern, with the run's values), about. They are copied back."""
  if not isinstance(rows, list):
    raise ValueError(f"{where}: [[output]] tables (name, path, about)")
  out, names = [], set()
  for o in rows:
    if not isinstance(o, dict) or set(o) - OUTPUT_KEYS or not str(o.get("path") or "").strip():
      raise ValueError(f"{where}: each output file needs a path (and name, about): {o}")
    path = check_path(o["path"], f"{where}: output file")
    name = str(o.get("name") or "").strip() or path
    if name in STD_FILES or name in names:
      raise ValueError(f"{where}: output file {name!r}: " + ("stdout and stderr are always there" if name in STD_FILES else "the name twice"))
    names.add(name)
    out.append({"name": name, "path": path, "about": str(o.get("about") or "").strip()})
  return out


def file_pattern(pat: str, values: dict, point_dir: str | None = "") -> str:
  """The file a value is taken from, for a run: its placeholders ({N}, {N[0]}, {prod(N)}: the run's values) filled in,
  as a pattern (one the run has not: any name, *). {point_dir}: the point's directory in the run's (point_dir: its
  name; "": a run of one point, the run's own; None: any point's, *)."""
  esc = lambda t: re.sub(r"([*?\[])", r"[\1]", t)  # noqa: E731
  pd = "*" if point_dir is None else esc(point_dir)
  pat = re.sub(r"(?<![{$])\{point_dir\}(?!\})/*", lambda m: (pd + "/" if pd else "") if m[0].endswith("/") else pd or "*", pat)

  def one(m):
    if m[1] is not None or m[3] is not None:  # ({{name}}: as it is)
      return "{" + (m[1] if m[1] is not None else m[3]) + "}"
    if m[2] is not None:
      try:
        v = expr_value(m[2], values, "", True)
      except ValueError:
        v = None
      return "*" if v is None else esc(v)
    name, idx = m[4], m[5]
    if name not in values:
      return "*"
    if idx is None:
      return esc(value_text(values[name]))
    ps, i = parts_of(values[name]), int(idx)
    return esc(ps[i]) if i < len(ps) else "*"
  return ANY_PH.sub(one, pat)


def parse_expr(expr, where: str) -> ast.Expression:
  """A derived column's expression, checked: numbers, names, + - * / // % **, ( ), x[0] and the functions of
  DERIVE_FUNCS (nothing else of Python)."""
  try:
    tree = ast.parse(str(expr).strip(), mode="eval")
  except SyntaxError as e:
    raise ValueError(f"{where}: {str(expr).strip()!r}: {e.msg}") from None
  allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load, ast.Call, ast.Subscript, ast.Add,
             ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd)
  for n in ast.walk(tree):
    bad = not isinstance(n, allowed)
    bad = bad or (isinstance(n, ast.Constant) and (isinstance(n.value, bool) or not isinstance(n.value, (int, float))))
    bad = bad or (isinstance(n, ast.Call) and (not isinstance(n.func, ast.Name) or n.func.id not in DERIVE_FUNCS or n.keywords))
    if bad:
      raise ValueError(f"{where}: {str(expr).strip()!r}: only numbers, names, + - * / // % **, ( ), x[0] and "
                       f"{', '.join(DERIVE_FUNCS)}")
  return tree


def number_of(v, name):
  """A value of a derived column's: a number, or a list (taken with "all"; a grid, 16x16x8: its parts, 16, 16, 8)."""
  if isinstance(v, bool):
    raise ValueError(f"{name} is not a number")
  if isinstance(v, (int, float)):
    return v
  if isinstance(v, list):
    return [number_of(x, name) for x in v]
  if GRID_FULL.fullmatch(str(v).strip()):
    return [number(x, name) for x in str(v).strip().split("x")]
  try:
    return float(str(v))
  except ValueError:
    raise ValueError(f"{name} = {v!r} is not a number") from None


def eval_expr(tree: ast.Expression, env: dict):
  """The value of a checked expression (parse_expr) with the names of env."""
  def ev(n):
    if isinstance(n, ast.Expression):
      return ev(n.body)
    if isinstance(n, ast.Constant):
      return n.value
    if isinstance(n, ast.Name):
      if n.id not in env:
        raise ValueError(f"no {n.id} (in this run)")
      return number_of(env[n.id], n.id)
    if isinstance(n, ast.UnaryOp):
      v = ev(n.operand)
      return -v if isinstance(n.op, ast.USub) else v
    if isinstance(n, ast.Subscript):
      v, i = ev(n.value), ev(n.slice)
      if not isinstance(v, list) or not isinstance(i, int) or not -len(v) <= i < len(v):
        raise ValueError("[i]: of a list (a value taken with \"all\") or a grid (16x16x8), within it")
      return v[i]
    if isinstance(n, ast.Call):
      args = [ev(a) for a in n.args]
      try:
        return DERIVE_FUNCS[n.func.id](*args)
      except (TypeError, ValueError, ZeroDivisionError) as e:
        raise ValueError(f"{n.func.id}(): {e}") from None
    a, b = ev(n.left), ev(n.right)
    if isinstance(a, list) or isinstance(b, list):
      raise ValueError("arithmetic on a list (a value taken with \"all\") or a grid (16x16x8): prod(x), mean(x), sum(x), x[0] …")
    try:
      op = type(n.op)
      if op is ast.Pow:
        return float(a) ** float(b)
      return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b,
              ast.FloorDiv: lambda: a // b, ast.Mod: lambda: a % b}[op]()
    except ZeroDivisionError:
      raise ValueError("division by zero") from None
  return ev(tree)


def check_derive(rows, where: str) -> list[dict]:
  """[[derive]]: columns worked out of a run's values: name, expr (parse_expr), unit, code (of that code's runs only;
  a name of each code, or of a value taken of another code: one column, check_columns)."""
  if not isinstance(rows, list):
    raise ValueError(f"{where}: [[derive]] tables (name, expr)")
  out = []
  for x in rows:
    if not isinstance(x, dict) or set(x) - {"name", "expr", "unit", "show", "code"} or not str(x.get("name") or "").strip() or not str(x.get("expr") or "").strip():
      raise ValueError(f"{where}: each derived column needs a name and an expression: {x}")
    n = str(x["name"]).strip()
    if not re.fullmatch(r"[A-Za-z_]\w*", n):
      raise ValueError(f"{where}: derived column {n!r}: a name (letters, digits, _)")
    check_calc(str(x["expr"]), f"{where}: derived column {n}")
    for k in ("unit", "show"):
      if k in x and (not isinstance(x[k], str) or "\n" in x[k]):
        raise ValueError(f"{where}: derived column {n}: {k} = a text (e.g. \"GFlop/s\")")
    if unit_factor(x.get("unit"), x.get("show")) is None:
      raise ValueError(f"{where}: derived column {n}: its unit {x['unit'].strip()} cannot be converted into {x['show'].strip()} (in the "
                       "results): not the same kind (s, ms, µs, min, h; GB/s, MiB/s; GFlop/s …), or one not known")
    if "code" in x and not isinstance(x["code"], str):
      raise ValueError(f"{where}: derived column {n}: code = the code whose runs it is of (a text)")
    out.append({"name": n, "expr": str(x["expr"]).strip(), **{k: x[k].strip() for k in ("unit", "show") if str(x.get(k) or "").strip()},
                **({"code": x["code"].strip()} if str(x.get("code") or "").strip() else {})})
  return out


def check_columns(extract: list, derive: list, codes: list, where: str):
  """The columns of the values taken and the derived columns: a name once, or once of each code (code = …; one
  without a code is of every code: then it is the only one of its name); those of a name showing the same unit in the
  results (show_unit) one column, each code's rows by its own definition, else one of each unit (column_keys). A
  derived column uses a name in one unit only (of its code: that code's), not values of several units at once. Each
  its column: _col (set_columns)."""
  seen = []
  for kind, x in [("value taken", e) for e in extract] + [("derived column", d) for d in derive]:
    c = x.get("code") or None
    if c is not None and codes and c not in codes:
      raise ValueError(f"{where}: {kind} {x['name']}: code = {c!r} is not a code of the study ({', '.join(codes)})")
    clash = next(((k, y) for k, y in seen if y["name"] == x["name"] and (c is None or (y.get("code") or None) in (None, c))), None)
    if clash:
      k, y = clash
      of = lambda z: f" of {z['code']}" if z.get("code") else " of every code"  # noqa: E731
      raise ValueError(f"{where}: {x['name']}: a column twice ({k}{of(y)}, {kind}{of(x)}): a name is one column of values taken and "
                       f"derived columns each of another code (code = …), or one of every code alone")
    seen.append((kind, x))
  cols = [*extract, *derive]
  for d in derive:
    c = d.get("code") or None
    for n in dict.fromkeys(calc_names(d["expr"])):
      mine = [x for x in cols if x["name"] == n and x is not d and (c is None or (x.get("code") or None) in (None, c))]
      us = split_names(mine).get(n)
      if us:
        raise ValueError(f"{where}: derived column {d['name']}{' (of ' + c + ')' if c else ''}: {n} is in {len(us)} units in the results "
                         f"({units_text(us)}): it would work with numbers of different units. Give {n} one unit in the results "
                         "(show), or make this column of one code")
  set_columns(cols)


SHOW_REPEATS = ("repeats", "warmup", "both")  # (show_repeats: the default first)


def plot_expr(text) -> str:
  """A function of a plot, y = f(x) (as the page reads it: y = and f(x) = before it left out, 2x for 2*x, ^ for **,
  x, pi, e, PLOT_FUNCS): as Python (math's names), or ValueError."""
  s = re.sub(r"^\s*(y\s*=\s*)?(f\s*\(\s*x\s*\)\s*=\s*)?", "", str(text or ""))
  toks = re.findall(r"\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|[A-Za-z_]\w*|\*\*|[-+*/^(),]|\S", s)
  if not toks:
    raise ValueError("a function of x, e.g. 2*x + 1")
  out, prev = [], None
  for k in toks:
    kind = "num" if re.match(r"[\d.]", k) else "name" if re.match(r"[A-Za-z_]", k) else k
    if kind == "name" and k not in ("x", "pi", "e") + PLOT_FUNCS:
      raise ValueError(f"{k}: unknown (x, pi, e, {', '.join(PLOT_FUNCS)})")
    if kind not in ("num", "name") and k not in ("+", "-", "*", "/", "^", "**", "(", ")", ","):
      raise ValueError(f"{k}: not allowed in a function (numbers, x, + - * / ^, ( ), {', '.join(PLOT_FUNCS)})")
    if prev in ("num", ")", "var") and (kind in ("num", "name") or k == "("):  # (2x, 2(x+1), (x+1)(x-1), x pi)
      out.append("*")
    out.append("**" if k == "^" else k)
    prev = "var" if kind == "name" and k not in PLOT_FUNCS else "func" if kind == "name" else kind
  py = " ".join(out)
  try:
    tree = ast.parse(py, mode="eval")
  except SyntaxError:
    raise ValueError(f"{s.strip()}: not a formula (e.g. 2*x + 1, x^2, 3*log(x))") from None
  ok = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name, ast.Constant, ast.Load, ast.Add, ast.Sub, ast.Mult,
        ast.Div, ast.Pow, ast.USub, ast.UAdd)
  for n in ast.walk(tree):
    if not isinstance(n, ok) or (isinstance(n, ast.Call) and not (isinstance(n.func, ast.Name) and n.func.id in PLOT_FUNCS)) \
       or (isinstance(n, ast.Name) and n.id in PLOT_FUNCS and not any(isinstance(c, ast.Call) and c.func is n for c in ast.walk(tree))):
      raise ValueError(f"{s.strip()}: not a formula (e.g. 2*x + 1, x^2, 3*log(x))")
    if isinstance(n, ast.Call):
      want = 2 if n.func.id == "pow" else 0 if n.func.id in ("min", "max") else 1
      if (want and len(n.args) != want) or not n.args:
        raise ValueError(f"{n.func.id}( ): {want or 'one or more'} value{'s' if want != 1 else ''}")
  return py


def check_plots(rows, where: str) -> list[dict]:
  """[[plot]]: the study's plots (tab Plot): a name, x, y (one or more), and how they look (PLOT_KEYS); a plot written
  by the page, kept as it is (only what would not draw is wrong)."""
  if not isinstance(rows, list):
    raise ValueError(f"{where}: [[plot]] tables (name, x, y, …)")
  out, names = [], set()
  for p in rows:
    if not isinstance(p, dict):
      raise ValueError(f"{where}: [[plot]]: a table, not {p!r}")
    n = str(p.get("name") or "").strip()
    w = f"{where}: plot {n!r}"
    if not n:
      raise ValueError(f"{where}: each plot needs a name")
    if n in names:
      raise ValueError(f"{where}: plot {n} twice")
    names.add(n)
    old = sorted(k for k in p if k in ("x_log", "y_log"))
    if old:  # (their old names)
      new = " and ".join(k[0] + '_scale = "log"' for k in old)
      raise ValueError(f"{w}: {', '.join(old)}: write {new} instead (false: leave it out, linear)")
    unknown = set(p) - PLOT_KEYS
    if unknown:
      raise ValueError(f"{w}: unknown key(s) {', '.join(sorted(unknown))} (allowed: {', '.join(sorted(PLOT_KEYS))})")
    for k in PLOT_TEXT:
      if k in p and not isinstance(p[k], str):
        raise ValueError(f"{w}: {k} = a text")
    for k in PLOT_FLAGS:
      if k in p and not isinstance(p[k], bool):
        raise ValueError(f"{w}: {k} = true or false")
    for k, ok in PLOT_CHOICES.items():
      if k in p and p[k] not in ok:
        raise ValueError(f"{w}: {k} = one of {', '.join(ok)}")
    for k in PLOT_NUMS:
      v = p.get(k)
      if k in p and (isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 or (k.endswith("_base") and v <= 1)):
        raise ValueError(f"{w}: {k} = a number" + (" above 1 (e.g. 2, 10, 2.718281828459045)" if k.endswith("_base") else " above 0"))
    c = p.get("columns")
    if "columns" in p and (isinstance(c, bool) or not isinstance(c, int) or c < 1):
      raise ValueError(f"{w}: columns = a whole number, 1 or more (the plots in a row)")
    if not str(p.get("x") or "").strip():
      raise ValueError(f"{w}: x = the value along the x-axis")
    if p.get("panels") and p["panels"] in (p.get("x"), p.get("series")):
      raise ValueError(f"{w}: panels = a value that is not x or series (a plot per value of it)")
    y = p.get("y")
    if not isinstance(y, list) or not y or not all(isinstance(v, str) and v.strip() for v in y):
      raise ValueError(f"{w}: y = [the numbers plotted, one or more]")
    for k in ("fixed", "colors", "labels", "offsets"):
      if k in p and (not isinstance(p[k], dict) or not all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in p[k].values())):
        raise ValueError(f"{w}: {k} = {{ NAME = value, … }}")
    if any(not isinstance(v, str) for v in p.get("labels", {}).values()):
      raise ValueError(f"{w}: labels: each a text (a line's label in the legend)")
    if any(isinstance(v, str) or abs(v) > 200 for v in p.get("offsets", {}).values()):
      raise ValueError(f"{w}: offsets: each a number of pixels (-200 to 200)")
    if any(not re.fullmatch(r"#[0-9a-fA-F]{6}", str(c)) for c in p.get("colors", {}).values()):
      raise ValueError(f"{w}: colors: each #rrggbb")
    for k, ok in (("line_styles", LINE_STYLES), ("marker_styles", MARKER_STYLES)):
      if k in p and (not isinstance(p[k], dict) or any(v not in ok for v in p[k].values())):
        raise ValueError(f"{w}: {k} = {{ LINE = one of {', '.join(ok)}, … }}")
    fs = p.get("functions", [])
    if not isinstance(fs, list) or not all(isinstance(f, dict) for f in fs):
      raise ValueError(f"{w}: functions: [[plot.functions]] tables (expr, label, color, line_style, marker, from, to)")
    for j, f in enumerate(fs):
      fw = f"{w}: function {j + 1}"
      if set(f) - set(FUNC_KEYS):
        raise ValueError(f"{fw}: unknown key(s) {', '.join(sorted(set(f) - set(FUNC_KEYS)))} (allowed: {', '.join(FUNC_KEYS)})")
      try:
        plot_expr(f.get("expr"))
      except ValueError as e:
        raise ValueError(f"{fw}: {e}") from None
      if "label" in f and not isinstance(f["label"], str):
        raise ValueError(f"{fw}: label = a text")
      if "color" in f and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(f["color"])):
        raise ValueError(f"{fw}: color = #rrggbb")
      if f.get("line_style", "solid") not in LINE_STYLES or f.get("marker", "none") not in MARKER_STYLES:
        raise ValueError(f"{fw}: line_style = one of {', '.join(LINE_STYLES)}; marker = one of {', '.join(MARKER_STYLES)}")
      for k in ("from", "to"):
        if k in f and (isinstance(f[k], bool) or not isinstance(f[k], (int, float))):
          raise ValueError(f"{fw}: {k} = a number (its x range; none: the plot's)")
    out.append(dict(p, name=n))
  return out


def plot_form(p: dict) -> dict:
  """A [[plot]] as the page has it."""
  return dict(p)


def plots_from_form(rows) -> list[dict]:
  """The [[plot]] tables of the page's plots (empty texts left out: their defaults)."""
  out = []
  for p in rows or []:
    if not isinstance(p, dict):
      continue
    d = {k: p[k] for k in sorted(PLOT_KEYS, key=lambda k: (k not in ("name", "template", "x", "y"), k)) if k in p}
    for k in PLOT_TEXT:
      if k in d:
        d[k] = str(d[k] or "").strip()
        if not d[k] and k != "name":
          del d[k]
    for k in PLOT_FLAGS:
      if k in d:
        d[k] = bool(d[k])
    for ax in ("x", "y"):  # (the scale; the base and linear range only where the scale has them)
      sc = d.get(f"{ax}_scale") or "linear"
      if sc == "linear":
        d.pop(f"{ax}_scale", None)
      for k, on in ((f"{ax}_base", ("log", "symlog")), (f"{ax}_linthresh", ("symlog", "asinh"))):
        if k in d and (sc not in on or d[k] in ("", None)):
          del d[k]
        elif k in d:
          try:
            d[k] = number(d[k], f"plot {d.get('name')}: {k}")
          except ValueError as e:
            raise ValueError(str(e)) from None
    if not d.get("panels"):  # (a plot series' columns, shared axes: only with one)
      for k in PLOT_PANEL:
        d.pop(k, None)
    if "columns" in d:
      try:
        d["columns"] = int(str(d["columns"]).strip())
      except ValueError:
        del d["columns"]
    for k in ("share_x", "share_y"):
      if k in d and not d[k]:
        del d[k]
    d["y"] = [str(v).strip() for v in d.get("y") or [] if str(v).strip()]
    for k in ("fixed", "colors", "labels", "offsets", "line_styles", "marker_styles"):
      if k in d:
        d[k] = {str(a): v for a, v in (d[k] or {}).items() if v not in (None, "")}
        if not d[k]:
          del d[k]
    if "functions" in d:  # (each with what it has; from, to: numbers; one without a formula: away)
      fs = []
      for f in d["functions"] or []:
        if not isinstance(f, dict) or not str(f.get("expr") or "").strip():
          continue
        g = {k: (str(f[k]).strip() if k in ("expr", "label") else f[k]) for k in FUNC_KEYS if k in f and f[k] not in (None, "")}
        for k in ("from", "to"):
          if k in g:
            try:
              g[k] = number(g[k], f"plot {d.get('name')}: function {g['expr']}: {k}")
            except ValueError as e:
              raise ValueError(str(e)) from None
        if g.get("line_style") == "solid":
          del g["line_style"]
        if g.get("marker") == "none":
          del g["marker"]
        fs.append(g)
      d["functions"] = fs
      if not fs:
        del d["functions"]
    out.append(d)
  return check_plots(out, "plots")


def derive_values(derive: list, env: dict) -> tuple[dict, list[str]]:
  """({column: value}, problems): the derived columns of a run, one after another (a later one can use an earlier):
  the arithmetic of placeholders (calc: a grid, 16x16x8, part by part; prod, sum, min, max …; a value taken with
  "all" is a list, as a grid), / as usual. One of a code (code = …): of that code's runs only. Its value (in its unit)
  converted into the unit it shows (show), under its column (col_of); a later one uses it by its name."""
  env, out, problems = dict(env), {}, []
  for x in derive:
    if x.get("code") and env.get("code", x["code"]) != x["code"]:  # (of another code's runs)
      continue
    try:
      v = calc(x["expr"], env, exact=False)
    except UnknownName as e:
      problems.append(f"{x['name']}: no {e.name} (in this run)")
      continue
    except (ValueError, OverflowError) as e:
      problems.append(f"{x['name']}: {e}")
      continue
    if isinstance(v, float):
      v = float(f"{v:.12g}")
    if isinstance(v, list) and not any(isinstance(env.get(n), list) for n in calc_names(x["expr"])):
      v = grid_text(v)  # (of grids, 16x16 * 2: a grid, 32x32, as a placeholder gives; of a list taken with "all": a list)
    k = unit_factor(x.get("unit"), x.get("show"))
    if k not in (1.0, None) and isinstance(v, (int, float)) and not isinstance(v, bool):  # (e.g. µs, shown in s: × 1e-06)
      v = float(f"{v * k:.12g}")
    env[x["name"]] = out[col_of(x)] = v
  return out, problems


def row_env(values: dict, metrics: dict, run: dict) -> dict:
  """The names a derived column can use: the run's values, the values taken, its repeat, elapsed_s, node_hours
  and nodes (unless a value has the name); a value taken whose name is in several units (NAME [UNIT]) by its name too
  (a run has one of them: its code's)."""
  env = {k: v for k, v in (("repeat", run.get("rep")), ("elapsed_s", run.get("elapsed")),
                           ("node_hours", run.get("node_hours")), ("nodes", run.get("nnodes"))) if v is not None}
  split = {m[1]: v for k, v in metrics.items() if (m := SPLIT_COL.fullmatch(k))}
  return {**env, **values, **split, **metrics}


SPLIT_COL = re.compile(r"(.+) \[[^\[\]]*\]")  # (NAME [UNIT]: a name in several units, column_keys)


def run_name(target, slug, rep) -> str:
  """A run's name in a study: MACHINE/POINT/rN (what the run selection matches)."""
  return f"{target}/{slug}/r{rep}"


def run_selected(only: list, leave_out: list, target, slug, rep) -> bool:
  """Whether a run is in the results: it matches one of only (a pattern with * ? [ ]: the whole name; else a part of
  it, e.g. SOLVER=cg), if there are any, and is not left out (by its name)."""
  n = run_name(target, slug, rep)
  hit = lambda p: fnmatch.fnmatchcase(n, p) if any(c in p for c in "*?[") else p in n  # noqa: E731
  return (not only or any(hit(p) for p in only)) and n not in leave_out


def is_warm(r) -> bool:
  """Whether a run (a row of runs, or a run of the results) is a warm-up run, as it was submitted."""
  return bool(r.get("warm"))


def summary_csv(study, runs: list[dict], how: str) -> str:
  """The repeats of each point combined (its completed runs, per machine; the warm-up repeats left out): each number
  the mean, median, min or max of its repeats (with mean: NAME_std too), and repeats: how many there were."""
  axes = study.axis_names()
  derived = sorted({k for r in runs for k in r["values"] if k not in axes})
  groups = {}
  for r in runs:
    if r["state"] == "completed" and not is_warm(r):
      groups.setdefault((r["target"], json.dumps(r["values"], sort_keys=True)), []).append(r)
  num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
  nums = lambda r: {**{k: v for k, v in r["metrics"].items() if num(v)},  # noqa: E731
                    **{k: v for k, v in (("elapsed_s", r.get("elapsed")), ("node_hours", r.get("node_hours"))) if num(v)}}
  cols = list(dict.fromkeys([col_of(e) for e in study.extract] + [col_of(x) for x in study.derive_cols]
                            + [k for r in runs for k in nums(r)]))
  cols = [c for c in cols if any(c in nums(r) for rs in groups.values() for r in rs)]
  stat = {"mean": statistics.fmean, "median": statistics.median, "min": min, "max": max}[how]
  fmt = lambda x: f"{x:.12g}" if isinstance(x, float) else str(x)  # noqa: E731
  buf = io.StringIO()
  w = csv.writer(buf, lineterminator="\n")
  w.writerow(["target", *axes, *derived, "repeats", *[y for c in cols for y in ([c, f"{c}_std"] if how == "mean" else [c])]])
  for (target, _), rs in groups.items():
    v = rs[0]["values"]
    row = [target, *[value_text(v.get(k, "")) for k in axes + derived], len(rs)]
    for c in cols:
      xs = [nums(r)[c] for r in rs if c in nums(r)]
      row.append(fmt(stat(xs)) if xs else "")
      if how == "mean":
        row.append(fmt(statistics.stdev(xs)) if len(xs) > 1 else "")
    w.writerow(row)
  return buf.getvalue()


def derive_from_form(rows: list) -> list[dict]:
  """The [[derive]] tables of the form's derived columns (empty rows left out)."""
  out = []
  for x in rows or []:
    if not isinstance(x, dict):
      continue
    n, e = str(x.get("name") or "").strip(), str(x.get("expr") or "").strip()
    if not n and not e:
      continue
    if not n or not e:
      raise ValueError(f"derived column {n or e!r}: " + ("an expression (e.g. flops / elapsed / 1e9)" if n else "a name"))
    unit, show, code = (str(x.get(k) or "").strip() for k in ("unit", "show", "code"))
    out.append({"name": n, "expr": e, **({"unit": unit} if unit else {}), **({"show": show} if show and show != unit else {}),
                **({"code": code} if code else {})})
  return out


def glob_re(pat: str) -> re.Pattern:
  """A path pattern as bash (globstar) matches it: * and ? within a directory (not a name's leading .), **/ any
  directories, [..] a character; e.g. bench_out/*.csv, **/*.log, * (the files in the run's directory)."""
  out, i, start = [], 0, True  # (start: at the start of a name)
  while i < len(pat):
    c = pat[i]
    if pat.startswith("**/", i):
      out.append(r"(?:[^/.][^/]*/)*")
      i += 3
      continue
    if c == "*":
      out.append(("(?!\\.)" if start else "") + "[^/]*")
    elif c == "?":
      out.append(("(?!\\.)" if start else "") + "[^/]")
    elif c == "[" and "]" in pat[i + 2:]:
      j = pat.index("]", i + 2)
      body = pat[i + 1:j]
      out.append("[" + ("^" + body[1:] if body.startswith("!") else body).replace("\\", "\\\\") + "]")
      i = j + 1
      start = False
      continue
    else:
      out.append(re.escape(c))
    start = c == "/"
    i += 1
  return re.compile("".join(out))


def path_matches(rx: re.Pattern, rel: str, pat: str) -> bool:
  """Whether a file (its path in the run's directory) is one a pattern copies back: it matches, or a directory it is
  in does (bench_out: all of it; *: every file); not shipyard's own (job.sh, shipyard.*, stdout: unless named)."""
  if rel in RESERVED_FILES and rel != pat:
    return False
  parts = rel.split("/")
  return any(rx.fullmatch("/".join(parts[:i])) for i in range(1, len(parts) + 1))


_LISTINGS: contextvars.ContextVar = contextvars.ContextVar("run_listings", default=None)


@contextlib.contextmanager
def listing_cache():
  """Within it run_files lists a run's directory once, not again for every pattern (a run of 93 points, 8 values
  taken from its files: 775 walks of its 221 files when its results are written anew)."""
  token = _LISTINGS.set({}) if _LISTINGS.get() is None else None
  try:
    yield
  finally:
    if token is not None:
      _LISTINGS.reset(token)


def run_listing(run_dir: Path) -> list[tuple[Path, str]]:
  """[(file, its path in the run's directory)] of a run's directory, in order of their names (a directory's parts:
  as sorted Paths); once within listing_cache."""
  cache, key = _LISTINGS.get(), str(run_dir)
  if cache is not None and key in cache:
    return cache[key]
  out = []
  for d, _, names in os.walk(key):
    rel = os.path.relpath(d, key)
    for n in names:
      f = os.path.join(d, n)
      if os.path.isfile(f):
        out.append((Path(f), n if rel == "." else f"{rel.replace(os.sep, '/')}/{n}"))
  out.sort(key=lambda x: x[1].split("/"))
  if cache is not None:
    cache[key] = out
  return out


def run_files(run_dir: Path, pat: str) -> list[Path]:
  """The files of a run's directory a pattern (of an output file, filled in) matches, by name: as the run's
  directory has them (bash's globstar: what is copied back), with the files of a directory it matches."""
  rx = glob_re(pat)
  return [f for f, rel in run_listing(run_dir) if path_matches(rx, rel, pat)]


def pick_files(files: list[Path], how) -> list[Path]:
  """Of the files a pattern matched, those a value is read from: all (in order of their names), the first, the
  last (by name), the n-th (a number, from 0; none if there are fewer), the newest (last changed)."""
  if isinstance(how, int) and not isinstance(how, bool) or str(how).isdigit():
    return files[int(how):int(how) + 1]
  if how == "first":
    return files[:1]
  if how == "last":
    return files[-1:]
  if how == "newest":
    return [max(files, key=lambda f: (f.stat().st_mtime, str(f)))] if files else []
  return files


def extract_metrics(study: Study, run_dir: Path, values: dict, point_dir: str | None = "") -> tuple[dict, list[str]]:
  """({metric: value}, problems) from the collected files of a run: each [[extract]] (a regex's first group, a CSV
  column, a JSON key: the last value found, or the first, or all), then hooks.extract(run_dir, point)."""
  out, problems = {}, []
  outputs = getattr(study, "output_paths", {})
  stale = getattr(study, "extract_stale", {})
  for i, e in enumerate(study.extract):
    if e.get("code") and values.get("code", e["code"]) != e["code"]:  # (of another code's runs)
      continue
    if i in stale:
      problems.append(f"{e['name']}: {stale[i]}")
      continue
    f = e.get("file") or "stdout"
    pat, how = file_pattern(outputs.get(f, f), values, point_dir), e.get("how", "regex")
    found_files = run_files(run_dir, pat)
    files = pick_files(found_files, e.get("files", "all"))
    if not files:
      problems.append(f"{e['name']}: " + (f"{pat} matches {len(found_files)} file{'s' if len(found_files) != 1 else ''}, so there is "
                                          f"no number {e.get('files')} (from 0)" if found_files else f"no file {pat}"))
      continue
    if how == "file":  # (kept whole, each file it matches: its path in the run's directory; several: a list)
      rels = [str(x.relative_to(run_dir)) for x in files]
      out[col_of(e)] = rels[0] if len(rels) == 1 else rels
      continue
    found, why = [], None
    for f in files:
      try:
        text = f.read_text(errors="replace")
      except OSError as x:
        why = str(x)
        continue
      try:
        found += extract_from(e, how, text, values)
      except ValueError as x:
        why = f"{f.relative_to(run_dir)}: {x}"
    if not found:
      problems.append(f"{e['name']}: " + (why or {"regex": f"no match in {pat}", "csv": f"no rows in {pat}" + (f" where {where_text(e.get('where'))}" if where_text(e.get("where")) else ""),
                                                  "json": f"no {e.get('key')} in {pat}"}[how]))
      continue
    conv = {"float": float, "int": int, "str": str}[e.get("type", "float")]
    try:
      vals = [conv(x) for x in found]
    except ValueError:
      problems.append(f"{e['name']}: {found[-1]!r} is not a {e.get('type', 'float')}")
      continue
    k = unit_factor(e.get("unit"), e.get("show")) if conv is not str else 1.0
    if k not in (1.0, None):  # (e.g. µs, shown in s: × 1e-06)
      vals = [float(f"{v * k:.12g}") for v in vals]
    m = e.get("match", "last")
    if isinstance(m, int):  # (the n-th, from 0)
      if m >= len(vals):
        problems.append(f"{e['name']}: found {len(vals)} time{'s' if len(vals) != 1 else ''}, so there is no number {m} (from 0)")
        continue
      out[col_of(e)] = vals[m]
      continue
    out[col_of(e)] = {"first": vals[0], "last": vals[-1], "all": vals}[m]
  try:
    more = study.hook("extract", run_dir, dict(values))
    if more:
      out.update(more)
  except ValueError as e:
    problems.append(str(e))
  return out, problems


def point_metrics(study, local: Path, r) -> list[dict]:
  """A run of several points (one_run): [{slug, values, computed, metrics, problems}], each point's values taken from
  the files of its run (its output paths filled with its values)."""
  out = []
  with listing_cache():  # (the run's files: listed once for all its points)
    for x in json.loads(r["points"] or "[]"):
      m, pr = extract_metrics(study, local, {**x["values"], **x.get("computed", {})}, x["slug"])
      out.append({**x, "metrics": m, "problems": pr})
  return out


def collect_globs(path: str) -> list[str]:
  """The patterns an output file's path is copied back by (its placeholders: any name, *): {point_dir}/ in it is a
  point's directory in the run's, or the run's own (a run of one point), so both."""
  out = [re.sub(r"\{[^{}]*\}", "*", re.sub(r"\{point_dir\}/*", lambda m: "\x00" if m[0].endswith("/") else "\x01", path)).replace("\x00", "*/").replace("\x01", "*")]
  if "{point_dir}/" in path:
    out.append(re.sub(r"\{[^{}]*\}", "*", re.sub(r"\{point_dir\}/+", "", path)))
  return out


def point_dir_of(r) -> str | None:
  """{point_dir} of a row of runs, as file_pattern takes it: a point of a run of several (point_rows) its slug, a run
  of one point "" (its own directory), a run of several as a whole None (any point's)."""
  return r.get("point_slug") or (None if r.get("points") else "")


def point_rows(r) -> list[dict]:
  """A row of runs as the rows of the results: itself, or (a run of several points) one per point, with the point's
  values (point), slug (point_slug; slug stays the run's: its directory), computed values, metrics and problems."""
  r = dict(r)
  pts = json.loads(r.get("points") or "null")
  if not pts:
    return [r]
  comp = json.loads(r.get("computed") or "{}")
  by_code = json.loads(r.get("builds") or "{}")  # (a run of several builds: each point's build, by code or CODE:VARIANT)

  def slot(v):  # (CODE:VARIANT of a code with several builds in the run; one code: no value code)
    for k in by_code:
      kc, _, kv = k.partition(":")
      if kv and kv == v.get("variant") and v.get("code") in (None, kc):
        return k
    return v.get("code")
  return [{**r, **({"build": by_code[slot(x["values"])]} if slot(x["values"]) in by_code else {}),
           "point_slug": x["slug"], "point": json.dumps(x["values"]), "computed": json.dumps({**comp, **x.get("computed", {})}),
           "metrics": json.dumps(x["metrics"]) if "metrics" in x else None, "problems": json.dumps(x.get("problems") or []), "sub": k}
          for k, x in enumerate(pts)]


def regex_group(e: dict, rx: re.Pattern):
  """Which group of a value's pattern is the value: its group, else the first ( ), else the whole match."""
  g = e.get("group")
  return g if g is not None else 1 if rx.groups else 0


def csv_columns(text: str) -> list:
  """A CSV text's columns, as a CSV value reads them: [(its name (with no header row: its number), the first row's
  value)], for the page to offer them."""
  lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")][:2]
  if not lines:
    return []
  try:
    dialect = csv.Sniffer().sniff(lines[0], delimiters=",;\t |")
  except csv.Error:
    dialect = csv.excel
  rows = [[c.strip() for c in r] for r in csv.reader(lines, dialect)]
  try:  # (no header row: every cell of the first is a number)
    [float(c) for c in rows[0]]
    return [(str(i), c) for i, c in enumerate(rows[0])]
  except ValueError:
    first = rows[1] if len(rows) > 1 else []
    return [(h, first[i] if i < len(first) else "") for i, h in enumerate(rows[0]) if h]


def csv_cells(e: dict, text: str, values: dict | None = None) -> tuple:
  """Where a value's CSV column is in a text, as extract_from reads it: (its header cell (start, end) or None,
  [(start, end) of each value cell, row by row: those where its condition holds]), for the page to mark them."""
  offs, pos = [], 0
  for ln in text.splitlines(keepends=True):
    line = ln.rstrip("\r\n")
    if line.strip() and not line.lstrip().startswith("#"):
      offs.append((pos, line))
    pos += len(ln)
  if not offs:
    return None, []
  try:
    dialect = csv.Sniffer().sniff(offs[0][1], delimiters=",;\t |")
  except csv.Error:
    dialect = csv.excel

  def cells(start, line):
    out, p = [], 0
    for v in next(csv.reader([line], dialect), []):
      i = line.find(v, p) if v else p
      i = p if i < 0 else i
      out.append((start + i, start + i + len(v), v))
      p = i + len(v) + 1
    return out
  head, col = cells(*offs[0]), str(e.get("column")).strip()
  names = [c[2].strip() for c in head]
  named = names
  if col in names:
    i, hspan, rows = names.index(col), head[names.index(col)][:2], offs[1:]
  elif col.isdigit():
    i, hspan, rows, named = int(col), None, offs, None
    try:
      float(head[i][2])
    except (ValueError, IndexError):
      hspan, rows, named = (head[i][:2] if i < len(head) else None), offs[1:], names
  else:
    return None, []
  rows = [(start, line, cells(start, line)) for start, line in rows]
  try:
    keep = csv_rows_where(e, values, named, max(len(c) for _, _, c in [(0, "", head), *rows]))
  except ValueError:  # (said by the values taken)
    return hspan, []
  vals = []
  for start, line, cs in rows:
    if i < len(cs) and cs[i][2].strip() and (keep is None or keep([c[2].strip() for c in cs])):
      vals.append(cs[i][:2])
  return hspan, vals


def where_text(w) -> str:
  """A CSV value's condition (where): a text, or a list of them, each of which must hold: as one text."""
  if isinstance(w, list):
    ws = [str(x).strip() for x in w if str(x).strip()]
    return " and ".join(f"({x})" for x in ws) if len(ws) > 1 else "".join(ws)
  return str(w or "").strip()


WHERE_TOKEN = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`([^`]*)`|\{([^{}]*)\}')
WHERE_CMP = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b,
             ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b}
WHERE_NODES = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.UAdd, ast.Compare, *WHERE_CMP,
               ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.Constant, ast.Name, ast.Load,
               ast.Call)


def cell_value(t):
  """A CSV cell (or a placeholder's value) in a condition: a number if it is one, else its text."""
  t = str(t).strip()
  try:
    return float(t)
  except ValueError:
    return t


def csv_where(w, values: dict | None, where: str):
  """A CSV value's condition (where = 'solver == "cg" and Nx*Ny*Nz*Nt == {prod(lattice)}'): which of its rows count.
  Columns by name (`a name` in backticks: any name, or a column's number from 0), numbers, "texts", the run's
  values as placeholders ({lattice[0]}, {prod(lattice)}, {solver}; also inside "…"), + - * / // % **, the functions
  of derived columns, == != < <= > >=, and, or, not, ( ). A number compares as a number; with a text, as text.
  (test(row: {column: cell}) -> bool, the columns it uses); values None: only checked (its placeholders not filled)."""
  text = where_text(w)
  if not text:
    raise ValueError(f"{where}: a condition (e.g. solver == \"cg\" and N >= 16)")

  def ph(inner):
    if values is None:
      return "0"
    n = inner.strip()
    if n in values:
      return value_text(values[n])
    v = expr_value(n, values, where)
    if v is None:
      raise ValueError(f"{where}: {{{n}}}: not a value of the run (its values: {', '.join(sorted(values)) or 'none'})")
    return v
  cols, consts = {}, {}

  def tok(m):
    if m[1] is not None:  # (`a column`)
      k = f"_c{len(cols)}_"
      cols[k] = m[1].strip()
      return k
    if m[2] is not None:  # ({a placeholder}: its value)
      k = f"_p{len(consts)}_"
      consts[k] = ph(m[2])
      return k
    q = m[0][0]  # ("a text": its placeholders filled in)
    return q + re.sub(r"\{([^{}]*)\}", lambda x: ph(x[1]).replace("\\", "\\\\").replace(q, "\\" + q), m[0][1:-1]) + q
  try:
    tree = ast.parse(WHERE_TOKEN.sub(tok, text), mode="eval")
  except SyntaxError as x:
    hint = " (== to compare)" if re.search(r"(?<![=!<>])=(?!=)", text) else ""
    raise ValueError(f"{where}: {text!r}: {x.msg}{hint}") from None
  funcs = set()
  for n in ast.walk(tree):
    bad = not isinstance(n, WHERE_NODES)
    bad = bad or isinstance(n, ast.Constant) and (isinstance(n.value, bool) or not isinstance(n.value, (int, float, str)))
    if isinstance(n, ast.Call):
      bad = bad or not isinstance(n.func, ast.Name) or n.func.id not in DERIVE_FUNCS or n.keywords
      if not bad:
        funcs.add(id(n.func))
    if bad:
      raise ValueError(f"{where}: {text!r}: only columns, numbers, \"texts\", placeholders {{…}}, + - * / // % **, "
                       f"== != < <= > >=, and, or, not, ( ) and {', '.join(DERIVE_FUNCS)}")
  used = list(dict.fromkeys(cols.get(n.id, n.id) for n in ast.walk(tree)
                            if isinstance(n, ast.Name) and n.id not in consts and id(n) not in funcs))
  as_text = lambda v: v if isinstance(v, str) else str(int(v)) if float(v).is_integer() else repr(float(v))  # noqa: E731

  def ev(n, row):
    if isinstance(n, ast.Expression):
      return ev(n.body, row)
    if isinstance(n, ast.Constant):
      return n.value
    if isinstance(n, ast.Name):
      if n.id in consts:
        return cell_value(consts[n.id])
      return cell_value(row[cols.get(n.id, n.id)])
    if isinstance(n, ast.BoolOp):
      return (all if isinstance(n.op, ast.And) else any)(ev(v, row) for v in n.values)
    if isinstance(n, ast.UnaryOp):
      v = ev(n.operand, row)
      return (not v) if isinstance(n.op, ast.Not) else -v if isinstance(n.op, ast.USub) else +v
    if isinstance(n, ast.Compare):
      a = ev(n.left, row)
      for op, c in zip(n.ops, n.comparators):
        b = ev(c, row)
        x, y = (as_text(a), as_text(b)) if isinstance(a, str) or isinstance(b, str) else (a, b)
        if not WHERE_CMP[type(op)](x, y):
          return False
        a = b
      return True
    if isinstance(n, ast.Call):
      return DERIVE_FUNCS[n.func.id](*[ev(a, row) for a in n.args])
    a, b = ev(n.left, row), ev(n.right, row)
    if isinstance(a, str) or isinstance(b, str):
      raise ValueError("arithmetic on a text")
    return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b,
            ast.FloorDiv: lambda: a // b, ast.Mod: lambda: a % b, ast.Pow: lambda: a ** b}[type(n.op)]()

  def test(row):
    try:
      return bool(ev(tree, row))
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):  # (a cell that is not a number, empty …: not this row)
      return False
  return test, used


def csv_rows_where(e: dict, values: dict | None, head: list | None, width: int):
  """A CSV value's condition as a test of a row's cells (a list), or None (it has none); head: the header's names (None:
  no header row: the columns by their number). A column it uses that the file has not: an error."""
  if not where_text(e.get("where")):
    return None
  test, used = csv_where(e["where"], values or {}, "where")
  names = [h for h in head or [] if h]
  missing = [c for c in used if c not in names and not (c.isdigit() and int(c) < width)]
  if missing:
    raise ValueError(f"where: no column {', '.join(missing)} (" + (f"the header: {', '.join(names)}" if names else
                     f"no header row: the columns by number, `0` to `{width - 1}`") + ")")

  def keep(cells):
    row = {str(i): c for i, c in enumerate(cells)}
    row.update({h: c for h, c in zip(head or [], cells) if h})
    return test(row) if all(c in row for c in used) else False
  return keep


def extract_from(e: dict, how: str, text: str, values: dict | None = None) -> list:
  """The values one file has for a value taken (as text, or what JSON has): a regex's group (each match), a CSV
  column (each row; those where its condition holds, with the run's values), a JSON key (dotted: a.b.0.c)."""
  if how == "regex":
    rx = re.compile(e["regex"], re.M)
    g = regex_group(e, rx)
    return [m.group(g) for m in rx.finditer(text) if m.group(g) is not None]
  if how == "csv":
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if not lines:
      return []
    try:
      dialect = csv.Sniffer().sniff(lines[0], delimiters=",;\t |")
    except csv.Error:
      dialect = csv.excel
    rows = list(csv.reader(lines, dialect))
    col, head = str(e.get("column")).strip(), [c.strip() for c in rows[0]]
    width, named = max(len(r) for r in rows), head
    if col in head:
      i, rows = head.index(col), rows[1:]
    elif col.isdigit():
      i, named = int(col), None
      try:  # (a header row: left out if its cell is not a number)
        float(rows[0][i])
      except (ValueError, IndexError):
        rows, named = rows[1:], head
    else:
      raise ValueError(f"no column {col!r} (the header: {', '.join(head)})")
    keep = csv_rows_where(e, values, named, width)
    return [r[i].strip() for r in rows if i < len(r) and r[i].strip() and (keep is None or keep([c.strip() for c in r]))]
  try:
    data = json.loads(text)
  except json.JSONDecodeError as x:
    raise ValueError(f"not JSON ({x})") from None
  for part in str(e.get("key")).split("."):
    if isinstance(data, list) and part.lstrip("-").isdigit() and -len(data) <= int(part) < len(data):
      data = data[int(part)]
    elif isinstance(data, dict) and part in data:
      data = data[part]
    else:
      return []
  return data if isinstance(data, list) else [data]


def results_csv(study: Study, runs: list[dict]) -> str:
  """The results table: one row per finished run, with its point, provenance and metrics."""
  axes = study.axis_names()
  derived = sorted({k for r in runs for k in r["values"] if k not in axes})
  metrics = list(dict.fromkeys([col_of(e) for e in study.extract] + [col_of(x) for x in getattr(study, "derive_cols", [])]
                               + [k for r in runs for k in r["metrics"]]))
  prof = ["profiled"] if any(j.profile for j in study.all_jobs()) else []
  warm = ["warmup"] if any(r.get("warm") for r in runs) or getattr(study, "warmup", 0) else []  # (a warm-up run: yes)
  head = ["target", *axes, *derived, "repeat", *warm, *prof, "state", "build", "commit", "fingerprint", "job", "nodes",
          "elapsed_s", "node_hours", *metrics]
  buf = io.StringIO()
  w = csv.writer(buf, lineterminator="\n")
  w.writerow(head)
  for r in runs:
    v, m = r["values"], r["metrics"]
    w.writerow([r["target"], *[value_text(v.get(k, "")) for k in axes + derived], r["rep"],
                *(["yes" if r.get("warm") else "no"] if warm else []), *(["yes" if study.for_target(r["target"]).profiled(r["rep"]) else "no"] if prof else []), r["state"], r["build"] or "",
                r["commit"] or "", r["fingerprint"] or "", r["job"] or "", r["nnodes"] or "",
                "" if r["elapsed"] is None else round(r["elapsed"]),
                "" if r["node_hours"] is None else f"{r['node_hours']:.4f}",
                *[json.dumps(m[k]) if isinstance(m.get(k), list) else m.get(k, "") for k in metrics]])
  return buf.getvalue()


def write_if_changed(path: Path, text: str) -> bool:
  """Rewrite a file only if its content changes (temporary file, atomic rename): plot_hub marks plots outdated by
  size and mtime."""
  try:
    if path.read_text() == text:
      return False
  except OSError:
    pass
  path.parent.mkdir(parents=True, exist_ok=True)
  tmp = path.with_name(f".{path.name}.tmp")
  tmp.write_text(text)
  tmp.replace(path)
  return True


# --- The page's form of a study (study.toml and its files are what it writes) ----------------------------

STUDY_ORDER = ["name", "title", "description", "code", "variant", "targets", "commit", "repeats", "warmup", "scheduler", "build_target", "tasks", "script", "run_groups", "collect",
               "hooks", "results", "keep", "combine", "only", "leave_out", "show_repeats", "one_run", "array_limit"]
SCRIPT_FILE = "job.sbatch"  # (the job script, in the study's directory)


def list_text(vals) -> str:
  return ", ".join(value_text(v) for v in vals)


RANGE_RE = re.compile(r"\s*(-?\d+)\s*:\s*(-?\d+)\s*(?::\s*(-?\d+)\s*)?")
RANGE_MAX = 10000


def range_values(x: str) -> list[int] | None:
  """start:stop:step (or start:stop, step 1) as its whole numbers, stop included (4:16:4: 4, 8, 12, 16; 16:4:-4: 16, 12,
  8, 4); None: not one."""
  m = RANGE_RE.fullmatch(x)
  if not m:
    return None
  a, b, k = int(m[1]), int(m[2]), int(m[3]) if m[3] is not None else 1
  if k == 0:
    raise ValueError(f"{x.strip()}: a step of 0 (start:stop:step)")
  if (b - a) * k < 0:
    raise ValueError(f"{x.strip()}: no values: from {a} the step {k} goes away from {b}" + (" (down: a step below 0, e.g. "
                     f"{a}:{b}:-1)" if b < a else ""))
  n = (b - a) // k + 1
  if n > RANGE_MAX:
    raise ValueError(f"{x.strip()}: {n} values (at most {RANGE_MAX})")
  return list(range(a, b + (1 if k > 0 else -1), k))


def has_range(text) -> bool:
  """Whether values as typed have a range (start:stop:step) in them."""
  text = str(text or "").strip()
  return any(RANGE_RE.fullmatch(i) for i in (re.split(r"[,\n]+", text) if re.search(r"[,\n]", text) else text.split()))


def axis_values(v, where: str) -> list:
  """A value's values in study.toml: a list, or a text as typed (L = "4:16:4", "1, 2, 8:32:8": its ranges as their values)."""
  if isinstance(v, str):
    try:
      return parse_list(v)
    except ValueError as e:
      raise ValueError(f"{where}: {e}") from None
  return v


def values_text(v) -> str:
  """A value's values as the form shows them: a text as written (4:16:4), a list joined (a text that would read as a
  range in quotes: "4:16")."""
  return v if isinstance(v, str) else ", ".join(f'"{x}"' if isinstance(x, str) and RANGE_RE.fullmatch(x) else value_text(x) for x in v)


def parse_list(text: str) -> list:
  """Values as typed: separated by commas or new lines (or else spaces); numbers stay numbers; start:stop:step (or
  start:stop) its whole numbers, stop included (range_values); one in quotes as it is ("4:16")."""
  text = str(text or "").strip()
  items = re.split(r"[,\n]+", text) if re.search(r"[,\n]", text) else text.split()
  out = []
  for i in items:
    r = range_values(i)
    if r is not None:
      out.extend(r)
      continue
    x = i.strip().strip("\"'")
    if not x:
      continue
    if re.fullmatch(r"-?\d+", x):
      out.append(int(x))
    elif re.fullmatch(r"-?(\d+\.\d*|\.\d+|\d+(\.\d*)?[eE][-+]?\d+)", x):
      out.append(float(x))
    else:
      out.append(x)
  return out


def study_to_form(data: dict, d: Path) -> dict:
  """The form of a study (its study.toml's data, its directory: the texts of its job script, files and hooks).
  A study written before the job script gets one made of its resources, run settings and command."""
  def read(rel):
    try:
      return (d / rel).read_text()
    except OSError:
      return ""
  codes = [str(c) for c in data["code"]] if isinstance(data.get("code"), list) else [str(data.get("code", ""))]
  variants = data.get("variant", "default")
  vo = {c: variants.get(c, "default") for c in codes} if isinstance(variants, dict) else {codes[0]: variants}
  variants_of = {c: [str(x) for x in v] if isinstance(v, list) else [str(v)] for c, v in vo.items()}
  for c in codes:
    variants_of.setdefault(c, ["default"])
  sd = data.get("script")
  # the run groups (run_groups; one_run = ["code"] of before: all): [{builds: [CODE:VARIANT]}], and the job
  # scripts: one per code (its builds that run alone) and per group (group:N), or one for all
  ids = [build_id(c, v) for c in codes for v in variants_of[c]]
  tg = data.get("run_groups") or ([ids] if "code" in (data.get("one_run") or []) else [])
  together, tg_files = [], []
  for g in tg if isinstance(tg, list) else []:
    xs = g.get("builds", []) if isinstance(g, dict) else g
    xs = [x if ":" in str(x) else build_id(str(x), variants_of.get(str(x), ["default"])[0]) for x in xs if isinstance(x, str)]
    together.append({"builds": xs})
    tg_files.append(g.get("script") if isinstance(g, dict) else None)
  grouped = {x for g in together for x in g["builds"]}
  solo = [c for c in codes if any(build_id(c, v) not in grouped for v in variants_of[c])]
  tabs = solo + [f"group:{k + 1}" for k in range(len(together))]
  shared = read(sd) if isinstance(sd, str) and sd else ""
  scripts = None
  one = len(tabs) > 1 and not isinstance(sd, dict) and not any(tg_files)  # (one job script for all runs: each code's lines in its block)
  if len(tabs) > 1 and not one:
    scripts = {c: (read(sd[c]) if sd.get(c) else "") if isinstance(sd, dict) else shared for c in solo}
    scripts.update({f"group:{k + 1}": read(tg_files[k]) if tg_files[k] else shared for k in range(len(together))})
  of = lambda x: {"code": str(x["code"])} if x.get("code") else {}  # noqa: E731  (a row of one code: a study of several)
  sc = data.get("scaling") or {}
  files = [{"name": f.get("name", ""), "source": f.get("source", ""), "text": read(f.get("source", "")),
             "fill": f.get("fill", True) is not False, **of(f)} for f in data.get("files", [])]
  outputs = [{"name": str(o.get("name") or o.get("path", "")), "path": str(o.get("path", "")), "about": str(o.get("about", ""))}
             for o in data.get("output", [])]
  known = set(STD_FILES) | {o["name"] for o in outputs}
  pats = [(glob_re(re.sub(r"\{[^{}]*\}", "*", o["path"])), o["path"]) for o in outputs]
  captured = lambda p: any(path_matches(rx, p, pat) for rx, pat in pats)  # noqa: E731  (a file an output's path captures)
  # (written before output files: collect, and a whole file taken: outputs. A file a value reads is copied back
  # anyway: not made an output (it came back each time it was removed); the Output tab names it: read_files)
  for p in list(data.get("collect", [])) + [e.get("file", "") for e in data.get("extract", []) if e.get("how") == "file"]:
    if p and p not in known and p not in {o["path"] for o in outputs} and not captured(p):
      outputs.append({"name": p, "path": p, "about": ""})
      known.add(p)
  read_files = {}
  for e in data.get("extract", []):
    p = str(e.get("file") or "stdout")
    if p not in known and p not in {o["path"] for o in outputs} and not captured(p):
      read_files.setdefault(p, []).append(str(e.get("name", "")))
  whole = [e for e in data.get("extract", []) if e.get("how") == "file"]  # (before: the whole file taken: now kept)
  keep = set(data.get("keep", list(STD_FILES) + [o["name"] for o in outputs]))
  by_path = {o["path"]: o["name"] for o in outputs}
  out_name = lambda p: p if p in known else by_path.get(p, p)  # noqa: E731  (a value's file stays as written, a path: not this)
  return {
    "name": str(data.get("name", "")), "title": str(data.get("title", "")), "description": str(data.get("description", "")).strip(), "code": codes[0],
    "codes": codes, "variants_of": variants_of, "run_groups": together, "variants": variants_of[codes[0]], "targets": list(data.get("targets", [])),
    "commit": data.get("commit", "pin"), "repeats": str(data.get("repeats", 1)),
    "warmup": str(data.get("warmup", "") or ""),
    "shared": {"scope": str((data.get("shared") or {}).get("scope", "point")), "per_build": (data.get("shared") or {}).get("per_build", True) is not False},
    "build_target": (lambda x: " ".join(x) if isinstance(x, list) else str(x or ""))(
      data["build_target"].get(codes[0], "") if isinstance(data.get("build_target"), dict) else data.get("build_target", "")),
    **({"build_targets": {c: " ".join(x) if isinstance(x, list) else str(x) for c, x in data["build_target"].items()}}
       if isinstance(data.get("build_target"), dict) else {}),
    "tasks": str(data.get("tasks", "")),
    "launcher": {"none": "shell"}.get(data.get("scheduler", ""), data.get("scheduler", "")),
    "outputs": [dict(o, keep=o["name"] in keep or any(out_name(e.get("file") or "stdout") == o["name"] for e in whole)) for o in outputs],
    "read_files": [{"path": p, "by": by} for p, by in read_files.items()],
    "keep_std": {k: k in keep or any((e.get("file") or "stdout") == k for e in whole) for k in STD_FILES},
    "results": str(data.get("results", "")).strip().removesuffix(".csv"),
    "array_limit": str(data.get("array_limit", "") or ""),
    "scaling": {"kind": sc.get("kind", ""), "over": sc.get("over", "nodes"), "counts": list_text(sc.get("counts", [])),
                "size": list_text(sc.get("size", []))},
    "axes": [{"name": k, "values": values_text(v), "zip": "", "about": str(data.get("about", {}).get(k, "")),
              "one_run": k in (data.get("one_run") or [])} for k, v in data.get("axes", {}).items()]
            + [{"name": k, "values": values_text(v), "zip": g or next(c for c in "ABCDEFGHIJ" if c not in zip_groups(data.get("zip", {}))),
                "about": str(data.get("about", {}).get(k, "")), "one_run": bool(set(vs) & set(data.get("one_run") or []))}
               for g, vs in zip_groups(data.get("zip", {})).items() for k, v in vs.items()],
    "computed": [{"name": str(k), "expr": str(v), "about": str(data.get("about", {}).get(k, ""))} for k, v in (data.get("computed") or {}).items()],
    "script": scripts[tabs[0]] if scripts else (read(tg_files[0]) if together and tg_files[0] else read(sd[tabs[0]]) if isinstance(sd, dict) and sd.get(tabs[0]) else shared),
    **({"scripts": scripts} if scripts else {}), **({"one_script": one} if len(tabs) > 1 else {}),
    "files": files,
    "profile": profile_form(data.get("profile")),
    "jobs": [{"machines": [str(m) for m in j.get("machines") or []], "script": read(j.get("script") or "") if j.get("script") else "",
              "tasks": str(j.get("tasks", "")), "profile": profile_form(j.get("profile"))} for j in data.get("job") or [] if isinstance(j, dict)],
    "uses": [{"value": str(u["value"][0] if isinstance(u.get("value"), list) and u["value"] else u.get("value", "")),
              "values": [str(x) for x in u["value"]] if isinstance(u.get("value"), list) else [str(u.get("value", ""))],
              "as": u.get("as", "flag"), "text": str(u.get("text", "")),
              "file": str(u.get("file", "")), "lang": u.get("lang", "python" if str(u.get("file", "")).endswith(".py") else "shell"),
              "src": "repo" if u.get("as") == "script" and u.get("file") else "here",
              "patches": [str(x) for x in u.get("patches") or []], **of(u)} for u in data.get("use", [])],
    "extract": [{"name": e.get("name", ""), "file": str(e.get("file", "")), "files": str(e.get("files", "all")), "how": e.get("how", "regex"),
                 "regex": e.get("regex", ""), "column": str(e.get("column", "")), "key": str(e.get("key", "")),
                 "type": e.get("type", "float"), "match": e.get("match", "last"), "group": str(e.get("group", "")),
                 "unit": str(e.get("unit", "")), "show": str(e.get("show", "")), "where": where_text(e.get("where")), **of(e)}
                for e in data.get("extract", []) if e.get("how") != "file"],
    "derive": [{"name": str(x.get("name", "")), "expr": str(x.get("expr", "")), "unit": str(x.get("unit", "")), "show": str(x.get("show", "")),
                "code": str(x.get("code", "") or "")} for x in data.get("derive", [])],
    "combine": str(data.get("combine", "") or ""),
    "plots": [plot_form(p) for p in data.get("plot", [])], "show_repeats": data.get("show_repeats", "repeats"),
    "only": " ".join(data.get("only", [])), "leave_out": [str(x) for x in data.get("leave_out", [])],
    "patches": [{"file": str(x.get("file", "")), "diff": read(x["diff"]) if x.get("diff") else "", **of(x)} for x in data.get("patch", [])],
    "hooks": read(data["hooks"]) if data.get("hooks") else "", "hooks_file": data.get("hooks", ""),
  }


def outputs_from_form(rows: list) -> list[dict]:
  """The [[output]] tables of the form's output files (a name only if it is not the path)."""
  out = []
  for o in rows:
    if not isinstance(o, dict):
      continue
    name, path, about = (str(o.get(k) or "").strip() for k in ("name", "path", "about"))
    if not path:
      if name or about:
        raise ValueError(f"output file {name or about!r}: its path in the run's directory (e.g. out/timings.json)")
      continue
    item = {"name": name} if name and name != path else {}
    item["path"] = path
    if about:
      item["about"] = about
    out.append(item)
  return out


def extract_from_form(rows: list) -> list[dict]:
  """The [[extract]] tables of the form's values taken."""
  t = lambda k, src: str(src.get(k) or "").strip()  # noqa: E731
  ex = []
  for e in rows:
    if not isinstance(e, dict):
      continue
    how = t("how", e) or "regex"
    what = {"regex": "regex", "csv": "column", "json": "key", "file": None}.get(how, "regex")
    if not t("name", e) and what and not t(what, e):
      continue
    if not t("name", e) or (what and not t(what, e)):
      raise ValueError("each value taken needs a name" + (" and " + {"regex": "a pattern", "column": "a column", "key": "a key"}[what] if what else ""))
    item = {"name": t("name", e)}
    if t("file", e) and t("file", e) != "stdout":
      item["file"] = t("file", e)
    if how != "regex":
      item["how"] = how
    if what:
      item[what] = str(e.get("regex")) if what == "regex" else t(what, e)
    if what and t("type", e) and t("type", e) != "float":
      item["type"] = t("type", e)
    if what and t("match", e) and t("match", e) != "last":
      m = t("match", e).strip()
      if not (m in ("first", "all") or m.isdigit()):
        raise ValueError(f"{item['name']}: which one: first, last, all, or a number (from 0), not {m!r}")
      item["match"] = int(m) if m.isdigit() else m
    fs = str(e.get("files") if e.get("files") is not None else "").strip()  # (0: the first file; not empty)
    if fs and fs != "all":
      if fs not in EXTRACT_FILES and not fs.isdigit():
        raise ValueError(f"{item['name']}: which file: {', '.join(EXTRACT_FILES)} or a number (from 0), not {fs!r}")
      item["files"] = int(fs) if fs.isdigit() else fs
    if what and t("unit", e):
      item["unit"] = t("unit", e)
    if what and t("show", e) and t("show", e) != t("unit", e):  # (the unit in the results: default its unit)
      item["show"] = t("show", e)
    if what == "regex" and t("group", e):
      item["group"] = int(t("group", e)) if t("group", e).isdigit() else t("group", e)
    if how == "csv" and where_text(e.get("where")):
      item["where"] = where_text(e.get("where"))
    if t("code", e):
      item["code"] = t("code", e)
    ex.append(item)
  for k, x in enumerate(ex):  # (the same name of each code: one column)
    if any(y["name"] == x["name"] and (not x.get("code") or y.get("code") in (None, x["code"])) for y in ex[:k]):
      raise ValueError(f"two values taken are called {x['name']}: each needs its own name (its column)")
  return ex


def study_from_form(f: dict, old: dict | None = None) -> tuple[dict, dict]:
  """(the data of study.toml, {file in the study's directory: text}) of the page's form; old: the data so far (its
  file names stay)."""
  old = old or {}
  t = lambda k, src=f: str(src.get(k) or "").strip()  # noqa: E731
  data = {}
  if old.get("name"):  # (its id, if study.toml gives one: else its directory's name; it never changes)
    data["name"] = old["name"]
  if t("title"):
    data["title"] = t("title")
  if t("description"):
    data["description"] = t("description")
  codes = list(dict.fromkeys(str(c).strip() for c in f.get("codes") or [] if str(c).strip())) or [t("code")]
  multi = len(codes) > 1
  data["code"] = codes if multi else codes[0]
  vo = f.get("variants_of") if isinstance(f.get("variants_of"), dict) else {}
  vs_of = {c: [v for v in (vo.get(c) if c in vo else f.get("variants") if c == codes[0] else None) or [] if v] or ["default"] for c in codes}
  if multi:  # (a code's variants: { CODE = "variant" | [variants] }, the default ones left out)
    vd = {c: vs[0] if len(vs) == 1 else vs for c, vs in vs_of.items() if vs != ["default"]}
    if vd:
      data["variant"] = vd
  elif vs_of[codes[0]] != ["default"]:
    vs = vs_of[codes[0]]
    data["variant"] = vs[0] if len(vs) == 1 else vs
  data["targets"] = [x for x in f.get("targets") or [] if x]
  if t("commit") and t("commit") != "pin":
    data["commit"] = t("commit")
  if t("repeats"):
    if not t("repeats").isdigit() or int(t("repeats")) < 1:
      raise ValueError("repeats: a number (1 or more)")
    if int(t("repeats")) != 1:
      data["repeats"] = int(t("repeats"))
  if t("warmup") and t("warmup") != "0":
    reps = int(t("repeats")) if t("repeats").isdigit() else 1
    if not t("warmup").isdigit() or int(t("warmup")) >= reps:
      raise ValueError(f"warm-up repeats: a number below the repeats ({reps}): those run first, the others after them")
    data["warmup"] = int(t("warmup"))
  sh = f.get("shared") if isinstance(f.get("shared"), dict) else {}
  shared = {}
  if str(sh.get("scope") or "point") != "point":
    if sh["scope"] not in SHARED_SCOPES:
      raise ValueError(f"shared directory: who shares it: {', '.join(SHARED_SCOPES)}")
    shared["scope"] = sh["scope"]
  if sh.get("per_build", True) is False:
    shared["per_build"] = False
  if shared:
    data["shared"] = shared
  if t("tasks"):
    data["tasks"] = int(t("tasks")) if t("tasks").isdigit() else t("tasks")
  if multi:  # (each code its own targets: { CODE = [targets] }, the codes that build everything left out)
    bts = f.get("build_targets") if isinstance(f.get("build_targets"), dict) else {}
    bd = {c: list(dict.fromkeys(x for x in re.split(r"[,\s]+", str(bts.get(c) or "")) if x)) for c in codes}
    if any(bd.values()):
      data["build_target"] = {c: x for c, x in bd.items() if x}
  else:
    bt = [x for x in re.split(r"[,\s]+", t("build_target")) if x]
    if bt:
      data["build_target"] = list(dict.fromkeys(bt))
  if t("launcher"):  # (the page's launcher: slurm, shell; written as scheduler = slurm, none)
    data["scheduler"] = "none" if t("launcher") == "shell" else t("launcher")
  files = {}
  # the run groups (each two builds or more), and the job scripts: one per code with builds that run
  # alone and one per group (job.CODE.sbatch, job.groupN.sbatch), or one for all
  ids = [build_id(c, v) for c in codes for v in vs_of[c]]
  together, form_key = [], []  # (form_key: the form's tab of each group, group:N by its place in the form's list)
  for n, g in enumerate(f.get("run_groups") or [], 1):
    xs = [str(x) for x in (g.get("builds") if isinstance(g, dict) else g) or [] if str(x) in ids]
    if len(xs) == 1:
      continue  # (a group of one: it runs alone)
    if any(x in y for y in together for x in xs):
      raise ValueError(f"run groups: {', '.join(x for x in xs if any(x in y for y in together))} in two groups")
    if xs:
      together.append(xs)
      form_key.append(f"group:{n}")
  if f.get("codes_one_run") and multi and not together:  # (the page of before: each run runs every code)
    together, form_key = [ids], ["group:1"]
  grouped = {x for g in together for x in g}
  solo = [c for c in codes if any(build_id(c, v) not in grouped for v in vs_of[c])]
  tabs = solo + form_key
  scripts = f.get("scripts") if isinstance(f.get("scripts"), dict) and len(tabs) > 1 and not f.get("one_script") else None
  if together and not scripts:
    data["run_groups"] = together
  if scripts:  # (a job script per code and per group: job.CODE.sbatch, job.groupN.sbatch)
    old_sc = old.get("script") if isinstance(old.get("script"), dict) else {}
    old_tg = [g.get("script") if isinstance(g, dict) else None for g in old.get("run_groups") or []]
    data["script"] = {}
    tg_rows = []
    for tab in tabs:
      text = str(scripts.get(tab) or "").replace("\r\n", "\n")
      k = form_key.index(tab) if tab in form_key else None
      what = f"run group {k + 1} ({' + '.join(together[k])})" if k is not None else tab
      if not text.strip():
        raise ValueError(f"the job script of {what}: what each of its runs runs (e.g. {{launcher}} {{prefix}}/bin/program)")
      if k is None:
        file = data["script"][tab] = old_sc.get(tab) or f"job.{tab}.sbatch"
      else:
        file = (old_tg[k] if k < len(old_tg) and old_tg[k] else None) or f"job.group{k + 1}.sbatch"
        tg_rows.append({"builds": together[k], "script": file})
      files[file] = text if text.endswith("\n") else text + "\n"
    if not data["script"]:
      del data["script"]
    if tg_rows:
      data["run_groups"] = tg_rows
  else:
    script = str((f.get("scripts") or {}).get(tabs[0]) if isinstance(f.get("scripts"), dict) and not f.get("one_script") and (f.get("scripts") or {}).get(tabs[0])
                 else f.get("script") or "").replace("\r\n", "\n")
    if not script.strip():
      raise ValueError("the job script: what each run runs (e.g. {launcher} {prefix}/bin/program)")
    old_tg = [g.get("script") if isinstance(g, dict) else None for g in old.get("run_groups") or []]
    old_sc = old.get("script") if isinstance(old.get("script"), dict) else {}
    was = old_sc.get(tabs[0]) if not together else old_tg[0] if len(together) == 1 and old_tg and old_tg[0] else None
    data["script"] = old.get("script") if isinstance(old.get("script"), str) and old.get("script") else was or SCRIPT_FILE  # (one now: its file of before)
    files[data["script"]] = script if script.endswith("\n") else script + "\n"
  jobs = jobs_from_form(f.get("jobs") or [], old, files)  # (the job scripts of some machines)
  if jobs:
    data["job"] = jobs
  outputs = outputs_from_form(f.get("outputs") or [])
  if outputs:
    data["output"] = outputs
  std = f.get("keep_std") or {}
  keep = [k for k in STD_FILES if std.get(k, True) is not False]
  keep += [(str(o.get("name") or "").strip() or str(o.get("path") or "").strip()) for o in f.get("outputs") or []
           if isinstance(o, dict) and str(o.get("path") or "").strip() and o.get("keep", True) is not False]
  if set(keep) != set(STD_FILES) | {o.get("name", o["path"]) for o in outputs}:
    data["keep"] = keep
  if t("collect"):  # (a form of before output files)
    for p in (x.strip() for x in re.split(r"[,\n]+", t("collect"))):
      if p and p not in [o["path"] for o in outputs]:
        outputs.append({"name": p, "path": p})
    data["output"] = outputs
  if t("results"):
    data["results"] = t("results")
  if t("array_limit"):
    if not t("array_limit").isdigit():
      raise ValueError("array limit: a number (empty: none)")
    data["array_limit"] = int(t("array_limit"))
  sc = f.get("scaling") or {}
  if t("kind", sc) in SCALING_KINDS:
    over = t("over", sc) or "nodes"
    if not re.fullmatch(r"[A-Za-z_]\w*", over):
      raise ValueError(f"scaling: {over!r}: a name (letters, digits, _), e.g. nodes")
    counts, size = parse_list(sc.get("counts")), parse_list(sc.get("size"))
    if not counts:
      raise ValueError(f"scaling: how many {over} the runs have (e.g. 1, 2, 4, 8)")
    if not size:
      raise ValueError("scaling: the problem size" + (" (of the whole problem)" if t("kind", sc) == "strong" else f" per one of {over}"))
    data["scaling"] = {"kind": t("kind", sc), "over": over, "counts": counts, "size": size}
  axes, zipped, about, one_run = {}, {}, {}, []
  for a in f.get("axes") or []:
    n = t("name", a)
    if not n:
      if t("values", a) or t("about", a):
        raise ValueError("values without a name")
      continue
    if a.get("one_run"):  # (its values all in one run: one_run; a group of paired values: by any of its names)
      one_run.append(n)
    if t("about", a):
      about[n] = t("about", a)
    if not re.fullmatch(r"[A-Za-z_]\w*", n):
      raise ValueError(f"{n!r}: a name (letters, digits, _; not first a digit)")
    if n in axes or n in zipped:
      raise ValueError(f"{n} twice")
    try:
      vals = parse_list(a.get("values"))
    except ValueError as e:
      raise ValueError(f"{n}: {e}") from None
    if not vals:
      raise ValueError(f"{n}: its values")
    if has_range(a.get("values")):  # (in study.toml as typed, 4:16:4; its values each time it is read)
      v = str(a["values"]).strip()
      vals = re.sub(r"\s*[,\n]+\s*", ", ", v).strip(", ") if re.search(r"[,\n]", v) else " ".join(v.split())
    g = a.get("zip")
    g = "A" if g is True else str(g or "").strip()  # (paired: the name of its group; true: the one group of old)
    if g and not re.fullmatch(r"[\w-]+", g):
      raise ValueError(f"{n}: paired in group {g!r}: a group's name is letters, digits, _ and -")
    if g:
      zipped.setdefault(g, {})[n] = vals
    else:
      axes[n] = vals
  for g, vs in zipped.items():
    if len({len(axis_values(v, k)) for k, v in vs.items()}) > 1:
      raise ValueError(f"the paired values{f' {g}' if len(zipped) > 1 else ''} go together: they need as many values each "
                       f"({', '.join(f'{k}: {len(axis_values(v, k))}' for k, v in vs.items())})")
  computed = {}
  for c in f.get("computed") or []:  # (computed values: NAME = expression, in the form's order)
    n, e = t("name", c), t("expr", c)
    if not n and not e:
      continue
    if not n:
      raise ValueError(f"computed value {e!r}: its name")
    if n in computed or n in axes or any(n in g for g in zipped.values()):
      raise ValueError(f"{n} twice (a value and a computed value)")
    if not e:
      raise ValueError(f"computed value {n}: its expression (e.g. nodes_grid * node_ranks)")
    computed[n] = e
    if t("about", c):
      about[n] = t("about", c)
  if computed:
    computed_order(computed, set(), "What varies")  # (names, expressions, no cycle)
    data["computed"] = computed
  if about:
    data["about"] = about
  if axes:
    data["axes"] = axes
  if one_run:
    groups = {n: g for g, vs in zipped.items() for n in vs}
    data["one_run"] = [n for k, n in enumerate(one_run) if n not in groups or groups[n] not in {groups.get(m) for m in one_run[:k]}]
  if zipped:  # (one group: [zip] as before; several: [zip.A], [zip.B])
    data["zip"] = next(iter(zipped.values())) if len(zipped) == 1 else zipped
  rows, old_src = [], {x.get("name"): x.get("source") for x in old.get("files", [])} | dict(old.get("inputs", {}))
  for row in f.get("files") or []:
    n = t("name", row)
    if not n:
      if t("text", row):
        raise ValueError("a file without a name")
      continue
    if n.startswith(("/", "~")) or ".." in Path(n).parts:
      raise ValueError(f"file {n!r}: a name in the run's directory (e.g. input.txt)")
    if any(r["name"] == n and r.get("code") in (None, t("code", row) or None) for r in rows):
      raise ValueError(f"file {n} twice")
    src = t("source", row) or old_src.get(n) or f"files/{n}"
    if src in files:
      src = f"files/{t('code', row)}/{n}" if t("code", row) else f"files/{n}"
    item = {"name": n, "source": src}
    if t("code", row):
      item["code"] = t("code", row)
    if row.get("fill") is False:
      item["fill"] = False
    rows.append(item)
    files[src] = str(row.get("text") or "")
  if rows:
    data["files"] = rows
  pr = profile_from_form(f.get("profile") or {})
  if pr:
    data["profile"] = pr
  uses = []
  for u in f.get("uses") or []:
    if not t("value", u):
      if t("text", u):
        raise ValueError("a use without the value it uses")
      continue
    item = {"value": t("value", u), "as": t("as", u) or "flag"} | ({"code": t("code", u)} if t("code", u) else {})
    several = [str(x).strip() for x in (u.get("values") or []) if str(x).strip()]
    if item["as"] == "script" and len(set(several)) > 1:  # (a script that sets several values)
      item["value"] = list(dict.fromkeys(several))
    text = str(u.get("text") or "").replace("\r\n", "\n")
    if text.strip():
      item["text"] = text if item["as"] == "script" else text.strip()
    repo = item["as"] == "script" and t("src", u) == "repo"
    if item["as"] in ("file", "template") or repo:
      item["file"] = t("file", u)
      if repo and not item["file"]:
        raise ValueError(f"{item['value']} used as a script of the code: its path in the repository (e.g. tools/set_size.py)")
    if repo and "text" in item:
      item["text"] = item["text"].strip()
    if item["as"] == "patch":
      item.pop("text", None)
      item["patches"] = [str(x).strip() for x in u.get("patches") or [] if str(x).strip()]
      if not item["patches"]:
        raise ValueError(f"{item['value']} used as patch of the code: choose the patch(es) it is filled into (tab Patch has them)")
    if item["as"] == "script":
      lang = t("lang", u) or ("python" if repo and item["file"].endswith(".py") else "shell")
      if lang != ("python" if repo and item["file"].endswith(".py") else "shell"):
        item["lang"] = lang
    uses.append(item)
  if uses:
    data["use"] = uses
  dv = derive_from_form(f.get("derive") or [])
  if dv:
    data["derive"] = dv
  if t("combine"):
    if t("combine") not in COMBINE:
      raise ValueError(f"repeats combined: {', '.join(COMBINE)}")
    data["combine"] = t("combine")
  only = str(f.get("only") or "").split()
  if only:
    data["only"] = only
  leave = list(dict.fromkeys(str(x).strip() for x in f.get("leave_out") or [] if str(x).strip()))
  if leave:
    data["leave_out"] = leave
  ex = extract_from_form(f.get("extract") or [])
  if ex:
    data["extract"] = ex
  plots = plots_from_form(f.get("plots") or [])
  if plots:
    data["plot"] = plots
  shown = str(f.get("show_repeats") or "repeats")
  if shown not in SHOW_REPEATS:
    raise ValueError(f"the runs shown: {', '.join(SHOW_REPEATS)}")
  if shown != "repeats":
    data["show_repeats"] = shown
  patches = []
  for x in f.get("patches") or []:
    if not isinstance(x, dict) or not str(x.get("diff") or "").strip():
      continue
    src = source_path(x.get("file"), "patch")
    pc = str(x.get("code") or "").strip()
    if any(p["file"] == src and p.get("code", "") == pc for p in patches):
      raise ValueError(f"patch: {src} twice")
    pf = patch_file(src, pc)
    patches.append({"file": src, "diff": pf} | ({"code": pc} if pc else {}))
    files[pf] = str(x["diff"]) if str(x["diff"]).endswith("\n") else str(x["diff"]) + "\n"
  if patches:
    data["patch"] = patches
  if str(f.get("hooks") or "").strip():
    src = t("hooks_file") or old.get("hooks") or "hooks.py"
    data["hooks"] = src
    files[src] = str(f["hooks"]).rstrip() + "\n"
  return data, files


def source_path(path, where: str) -> str:
  """A file of the code's source (relative to its top), not outside it."""
  p = str(path or "").strip().removeprefix("./")
  if not p or p.startswith(("/", "~")) or ".." in Path(p).parts:
    raise ValueError(f"{where}: {path!r}: a file of the source, relative to its top (e.g. src/main.c)")
  return p


PATCH_PH = re.compile(r"\{([A-Za-z_]\w*)(?:\[(\d+)\])?\}")  # ({NAME}, {NAME[i]} in a patch's added lines)


def patch_lines(diff: str) -> list[str]:
  """The lines a patch adds (without their +)."""
  return [ln[1:] for ln in str(diff).split("\n") if ln.startswith("+") and not ln.startswith("+++ ")]


def patch_names(diff: str) -> list[str]:
  """The names in {NAME} and {NAME[i]} of the lines a patch adds (values of the study or not), in order."""
  return list(dict.fromkeys(m[1] for ln in patch_lines(diff) for m in PATCH_PH.finditer(ln)))


def fill_patch(diff: str, values: dict, where: str) -> tuple[str, dict]:
  """(the patch, {placeholder: what it became}): {NAME} and {NAME[i]} of a point's values filled in, in the lines it
  adds only (the others are the file as it is); other braces stay as they are."""
  used = {}

  def one(m):
    name, idx = m[1], m[2]
    if name not in values:
      return m[0]
    v = values[name]
    if idx is None:
      used[m[0]] = value_text(v)
    else:
      ps = parts_of(v)
      if int(idx) >= len(ps):
        raise ValueError(f"{where}: {m[0]}: {value_text(v)} has {len(ps)} part(s), counted from 0")
      used[m[0]] = ps[int(idx)]
    return used[m[0]]
  out = [PATCH_PH.sub(one, ln) if ln.startswith("+") and not ln.startswith("+++ ") else ln for ln in str(diff).split("\n")]
  return "\n".join(out), used


def profile_form(d) -> dict:
  """[profile] (of the study, or of a job script's [job.profile]) as the form has it."""
  d = d if isinstance(d, dict) else {}
  return {"tool": d.get("tool", ""), "command": profile_command(d.get("tool", ""), d), "setup": "\n".join(as_lines(d.get("setup"))),
          "runs": d.get("runs", "first")}


def profile_from_form(pr: dict) -> dict | None:
  """The form's profiler as [profile] (none: None)."""
  t = lambda k: str(pr.get(k) or "")  # noqa: E731
  if not t("tool"):
    return None
  item = {"tool": t("tool")}
  if t("command"):
    item["command"] = t("command").strip()
  setup = [x for x in t("setup").replace("\r\n", "\n").split("\n") if x.strip()]
  if setup:
    item["setup"] = setup
  if t("runs") and t("runs") != "first":
    item["runs"] = t("runs")
  return item


def jobs_from_form(rows: list, old: dict, files: dict) -> list[dict]:
  """The form's job scripts of some machines as [[job]] (machines, script: a file of the study, tasks, profile), their
  texts into files: each the file it had (by its place), else job.MACHINE.sh."""
  was = [j.get("script") for j in old.get("job") or [] if isinstance(j, dict)]
  out = []
  for n, j in enumerate(rows):
    ms = [str(m).strip() for m in j.get("machines") or [] if str(m).strip()]
    text = str(j.get("script") or "").replace("\r\n", "\n")
    if not ms:
      raise ValueError(f"job script {n + 2}: tick the machines it is of (or remove it)")
    if not text.strip():
      raise ValueError(f"the job script for {', '.join(ms)}: what each run runs (e.g. {{launcher}} {{prefix}}/bin/program)")
    file = was[n] if n < len(was) and isinstance(was[n], str) and was[n] else None
    if not file or file in files:
      base = "job." + re.sub(r"[^\w.-]+", "_", ms[0]) + ".sh"
      file, i = base, 2
      while file in files:
        file, i = base.replace(".sh", f".{i}.sh"), i + 1
    files[file] = text if text.endswith("\n") else text + "\n"
    item = {"machines": ms, "script": file}
    if str(j.get("tasks") or "").strip():
      item["tasks"] = str(j["tasks"]).strip()
    pr = profile_from_form(j.get("profile") or {})
    if pr:
      item["profile"] = pr
    out.append(item)
  return out


def patch_file(path: str, code: str = "") -> str:
  """Where the study keeps its patch of a file of the source (of a code: a study of several)."""
  return f"patches/{code + '/' if code else ''}{path}.diff"


def study_sources(data: dict) -> set[str]:
  """The files of a study's directory that its study.toml names (job script, files, hooks, patches)."""
  out = set(data.get("inputs", {}).values()) | {x.get("source") for x in data.get("files", []) if x.get("source")}
  out |= {x.get("diff") for x in data.get("patch", []) if x.get("diff")}
  sc = data.get("script")
  out |= {g["script"] for g in data.get("run_groups") or [] if isinstance(g, dict) and g.get("script")}  # (a group's job script)
  out |= {j["script"] for j in data.get("job") or [] if isinstance(j, dict) and isinstance(j.get("script"), str)}  # (of some machines)
  return out | {data[k] for k in ("hooks",) if data.get(k)} | (set(sc.values()) if isinstance(sc, dict) else {sc} if sc else set())


def study_toml(data: dict) -> str:
  from ..forms import toml_key, toml_value
  lines = [f"{toml_key(k)} = {toml_value(data[k], multiline=True)}" for k in STUDY_ORDER if k in data]
  for t in ("scaling", "axes", "zip", "computed", "about", "profile", "shared"):
    if data.get(t):
      plain = {k: v for k, v in data[t].items() if not (t == "zip" and isinstance(v, dict))}
      if plain:
        lines += ["", f"[{t}]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in plain.items()]
      for g, vs in data[t].items() if t == "zip" else ():  # ([zip.A]: a group of paired values)
        if isinstance(vs, dict):
          lines += ["", f"[zip.{toml_key(g)}]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in vs.items()]
  for j in data.get("job") or []:  # (the job scripts of some machines: [[job]], its profiler [job.profile])
    lines += ["", "[[job]]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in j.items() if k != "profile"]
    if j.get("profile"):
      lines += ["", "[job.profile]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in j["profile"].items()]
  for t in ("use", "patch", "files", "output", "extract", "derive", "plot"):
    for e in data.get(t, []):
      subs = {k: v for k, v in e.items() if t == "plot" and k == "functions" and isinstance(v, list) and all(isinstance(x, dict) for x in v)}
      lines += ["", f"[[{t}]]"] + [f"{toml_key(k)} = {toml_value(v)}" for k, v in e.items() if k not in subs]
      for k, v in subs.items():  # (a plot's functions: [[plot.functions]], each a table)
        for x in v:
          lines += ["", f"[[{t}.{k}]]"] + [f"{toml_key(a)} = {toml_value(b)}" for a, b in x.items()]
  return "\n".join(lines) + "\n"


SIGNALS = {4: "illegal instruction", 6: "aborted", 7: "bus error", 8: "floating-point exception", 9: "killed",
           11: "segmentation fault", 13: "broken pipe", 15: "terminated"}
# a line of a failed run's output that says why (the first that matches, in this order: shipyard's own, an
# exception's what(), an error line of the program; srun's and the backtrace's lines only if nothing else)
WHY_RES = [re.compile(r"^\[shipyard\] (.+)$"), re.compile(r"\bwhat\(\):\s*(.+)$"),
           re.compile(r"(?i)^(?!srun: |slurmstepd: |\[[\w.-]+:\d+\] )(.*\b(error|fatal|exception|not found|no such file|"
                      r"cannot|could not|failed|out of memory|segmentation fault|undefined symbol)\b.*)$"),
           re.compile(r"^(?:srun|slurmstepd): (?:error: )?(.+)$")]


def log_order(name: str):
  """The likeliest logs first: *.err, then *.log and *.out, then the others."""
  return (not name.endswith((".err", ".log", ".out")), not name.endswith(".err"), name)


def log_files(local: Path, limit=50, counts: dict | None = None) -> list[Path]:
  """The text files a run wrote itself (not stdout, stderr, shipyard's), as collected into its local directory, the
  first limit. counts: {over, other} counted into it: the text files past the limit, the others (not text, empty,
  50 MB or more)."""
  out = []
  for f in sorted((f for f in local.rglob("*") if f.is_file() and f.name not in RESERVED_FILES),
                  key=lambda f: log_order(str(f.relative_to(local)))):
    if len(out) >= limit and counts is None:
      break
    try:
      if not 0 < f.stat().st_size < 50_000_000 or b"\0" in f.open("rb").read(4096):
        if counts is not None:
          counts["other"] = counts.get("other", 0) + 1
        continue
    except OSError:
      continue
    if len(out) >= limit:
      counts["over"] = counts.get("over", 0) + 1
      continue
    out.append(f)
  return out


def failure_reason(local: Path, exit_code) -> str:
  """Why a run failed, from what it left (its stderr, then its stdout) and its exit code: e.g. "aborted (exit 134):
  what(): no CUDA-capable device is detected"."""
  code = str(exit_code or "").split(":")[0]
  how = ""
  if code.isdigit():
    n = int(code)
    how = (f"{SIGNALS.get(n - 128, f'signal {n - 128}')} (exit {n})" if n > 128 else "command not found (exit 127)" if n == 127
           else "not executable (exit 126)" if n == 126 else f"exit {n}")
  line = ""
  for f in [local / "stderr", local / "stdout", *log_files(local)[:20]]:  # (then the files it wrote itself, *.err first)
    try:
      data = f.read_bytes()[-200000:]
    except OSError:
      continue
    lines = [ln.strip() for ln in re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", data.decode("utf-8", "replace")).splitlines() if ln.strip()]
    for rx in WHY_RES:
      i, hit = next(((i, m.group(1).strip()) for i, ln in enumerate(lines) for m in [rx.search(ln)] if m), (None, None))
      if hit:
        if hit.endswith(":") and i + 1 < len(lines):  # (Error in …: and the message on the next line)
          hit += " " + lines[i + 1]
        line = hit + ("" if f.name in STD_FILES else f" (in {f.relative_to(local)})")
        break
    if line:
      break
  if len(line) > 300:
    line = line[:300] + "…"
  if line and code in ("126", "127"):  # (127: also a program whose libraries do not load; the line says which)
    how = f"exit {code}"
  return f"{how}: {line}" if how and line else how or line
