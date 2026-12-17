"""Study keys, file names, placeholder patterns and the states of runs."""

from __future__ import annotations
import glob
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from ..capture import MANIFEST as CAPTURES

if TYPE_CHECKING:
  from ..config import Config


STUDY_KEYS = {"name", "title", "description", "code", "variant", "targets", "commit", "repeats", "scheduler", "build_target", "tasks", "hooks", "collect",
              "results", "array_limit", "axes", "zip", "scaling", "computed", "params", "script", "files", "extract", "use", "profile",
              "output", "about", "keep", "derive", "combine", "warmup", "only", "leave_out", "patch", "plot", "shared",
              "show_repeats", "one_run", "run_groups", "job", "build"}
JOB_KEYS = {"machines", "script", "tasks", "profile"}  # ([[job]]: a job script of its own for some of the machines)
OUTPUT_KEYS = {"name", "path", "about", "when"}  # (when: copied back only where it holds, studies/when.py)
STD_FILES = ("stdout", "stderr")  # (a run's output: always there, always copied back)
EXTRACT_KEYS = {"name", "file", "files", "how", "regex", "column", "key", "type", "match", "group", "unit", "show", "code", "where"}  # (code: of that code's runs only; where: a CSV value's rows)
EXTRACT_FILES = ("all", "first", "last", "newest")
BIG_FILE = 100_000_000  # (a file copied back this big: the page warns of it)  # (a pattern that matches several files: which the value is read from)  # (unit: e.g. s, GB/s)
EXTRACT_HOW = ("regex", "csv", "json", "file")  # (file: kept whole, in the results folder)
COMBINE = ("mean", "median", "min", "max")  # (the repeats of a point combined: results/summary.csv)
# The study's changes to the build ([build]; several codes: [build.CODE]): a value in any of them makes a build per value
# (studies/build.py). ref: the branch, tag or commit; [[build.marker]] a marker in a file of the source replaced; [[build.script]]
# a script on the source (written here, or a file of the code with its arguments); CMake and make arguments; the targets built.
# order: the kinds in the order their entries are taken (a study converted from [[use]] only), the rest after in BUILD_ORDER
BUILD_KEYS = {"ref", "marker", "script", "cmake_args", "make_args", "target", "order"}
MARKER_KEYS = {"file", "marker", "text"}
SCRIPT_KEYS = {"lang", "text", "file", "args", "values"}
BUILD_ORDER = ("marker", "script", "cmake", "make")
PATCH_KEYS = {"file", "diff", "code", "values"}  # (values: only these are filled into it; without: all)
# How a value gets into the runs ([[use]], of before: studies/old.py): at run time (the same build for every value), or at compile time (a build
# per value: the study's recipe, see params.py). {} in a text is the value.
RUNTIME_USES = ("flag", "file", "env")
COMPILE_USES = ("cmake", "make", "template", "script", "branch", "patch")  # (branch: the code's branch, tag or commit;
# patch: the value filled into the study's patches named, [[patch]]; a value without such a use: into every patch)
REF_RE = re.compile(r"[\w][\w./+@-]*")
USE_KEYS = {"value", "as", "text", "file", "lang", "patches", "code"}
USE_DEFAULT_TEXT = {"flag": "--{name} {}", "file": "{name} = {}", "env": "{name}", "cmake": "-D{name}={}", "make": "{name}={}",
                    "template": "@{name}@", "branch": "{}", "patch": "{{name}}"}
# Profilers ([profile]): {profile} in the job script is the tool and its options in every run (without one: empty);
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
PROFILE_KEYS = {"tool", "command", "options", "setup", "runs", "collect"}  # (runs: of before, read and not used)
PROFILE_RUNS = "profile: runs is no longer used: every run is profiled (it is dropped when the study is saved)"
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
# of before (the migration reads them: runs/migrate.py): a study's trial runs, in the state under NAME#trial (not a study
# name: # is not in one); a kept trial, NAME#kept:K, K = 1, 2 …
TRIAL = "#trial"


def split_key(key: str) -> tuple[str, bool | str]:
  """(study name, trial) of a key of before (its runs' study): NAME (False), NAME#trial (True) or NAME#kept:K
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
# (a code by a numbered id: {7.prefix}, {7:debug.prefix})
CODE_NAME = r"(?:[A-Za-z_][\w-]*|\d+)"
BUILD_NAME = rf"{CODE_NAME}:[\w-]+\.(?:env|prefix|build|src|variant)"
# {sbatch:cpus_per_task}: an sbatch option of the configuration (machine, environment, codes), its - as _
SBATCH_NAME = r"sbatch:[A-Za-z_]\w*"
DOTTED = r"(?:[A-Za-z_]\w*|\d+)\.[A-Za-z_]\w*|[A-Za-z_]\w*"
STUDY_PH = re.compile(rf"(?<!\$)\{{\{{((?:{BUILD_NAME}|{SBATCH_NAME}|{DOTTED})(?:\[\d+\])?)\}}\}}"
                      rf"|(?<!\$)\{{({BUILD_NAME}|{SBATCH_NAME}|{DOTTED})(?:\[(\d+)\])?\}}")
# {nodes_grid[0] * node_ranks[0]}: arithmetic of values (their parts, numbers; + - * / // % **, ( ), min() …) in
# one placeholder; {{…}} writes it as it is. Only names (sbatch:NAME too), numbers, those signs inside (not ${…},
# {a,b}, {1..3}, awk's)
EXPR_IN = r"(?:[\w \t\[\]().,+\-*/%]|(?<=\bsbatch):)*[-+*/%(](?:[\w \t\[\]().,+\-*/%]|(?<=\bsbatch):)*"
# a placeholder of either kind: groups 1, 2 an expression ({{…}}, {…}), then STUDY_PH's 3, 4, 5
ANY_PH = re.compile(rf"(?<!\$)\{{\{{({EXPR_IN})\}}\}}|(?<![$\{{])\{{({EXPR_IN})\}}(?!\}})|" + STUDY_PH.pattern)
EXPR_NAME = re.compile(r"\b((?:sbatch:)?[A-Za-z_]\w*)(?:\[(\d+)\])?(?!\s*\(|\w)")
SCALING_KINDS = ("strong", "weak")
RUN_SCRIPT = "job.sh"  # (the job script of a run, in its directory)
SHARED_SCOPES = ("point", "target", "study")  # ({shared_dir}: the repeats of a point on a machine; its points; the study's runs there)
ENV_FILE = "shipyard.env.sh"  # (in a run's directory: its environment, to source by hand on the machine)
OWNER_FILE = "shipyard.owner"  # (in the directory of a run and of a job on the machine: whose it is, Yard.owner)
RESERVED_FILES = {RUN_SCRIPT, OWNER_FILE, "stdout", "stderr", "shipyard-run.txt", "shipyard.exit", "shipyard.started", "shipyard.cancel", ENV_FILE, CAPTURES}
# sbatch options of the job script that shipyard sets itself (an array per group of runs): left out
OWN_OPTIONS = {"--array", "--output", "--error", "--job-name", "--chdir", "--comment", "--parsable", "--wait", "--test-only"}
SHORT_OPTIONS = {"-N": "--nodes", "-n": "--ntasks", "-t": "--time", "-c": "--cpus-per-task", "-p": "--partition",
                 "-A": "--account", "-o": "--output", "-e": "--error", "-J": "--job-name", "-a": "--array", "-D": "--chdir",
                 "-G": "--gpus", "-q": "--qos", "-C": "--constraint", "-W": "--wait", "-w": "--nodelist", "-x": "--exclude"}
ALWAYS_COLLECT = ["stdout", "stderr", "shipyard-run.txt", "shipyard.exit", CAPTURES, RUN_SCRIPT]  # (job.sh: what it ran, kept with it)
# {env} in the job script: the environment of the run (the build's env.sh, the run settings of machine, environment,
# codes and study, the variables they must set), on a line of its own, before the first launch; the environment's name
# (MACHINE%ENV: ENV) is {env_name} there (in the configuration's texts it stays {env})
ENV_TOKEN = "\x00shipyard-env\x00"
ENV_PH = re.compile(r"(?<![$\{])\{env\}(?!\})")
CODE_ENV_PH = re.compile(rf"(?<![$\{{])\{{({CODE_NAME})\.env\}}(?!\}})")  # ({CODE.env}: a run of several codes)
BUILD_PH = re.compile(r"(?<![$\{])\{(prefix|build|src)\}")  # (of the build: a run of several codes has one per code)
SLOT_ENV_PH = re.compile(rf"(?<![$\{{])\{{({CODE_NAME}(?::[\w-]+)?)\.env\}}(?!\}})")  # ({CODE.env}, {CODE:VARIANT.env})
ONE_BUILD_PH = re.compile(rf"(?<![$\{{])\{{({CODE_NAME}):([\w-]+)\.(env|prefix|build|src|variant)\}}(?!\}})")  # ({CODE:VARIANT.…})
FINAL = ("completed", "failed", "timeout", "oom", "node_fail", "cancelled", "preempted", "lost")
FAILED = tuple(s for s in FINAL if s != "completed")


def study_files(cfg: Config) -> list[Path]:
  """The study files the configuration registers (studies = [globs])."""
  out, there = [], set()
  for pattern in cfg.study_patterns:
    for f in sorted(glob.glob(str(pattern))):
      if (real := os.path.realpath(f)) not in there:
        there.add(real)
        out.append(Path(os.path.normpath(f)))
  return out
