#!/usr/bin/env python3
"""
Shipyard: get code to the machines and build it there, against the machine's own environment
(modules, uenv, spack, ...) and against your other codes. It does not run anything else.

One TOML file (keep it in a git repository of its own) says, per machine, how to enter its
environment and, per code, how to build it; settings come in layers: machine, code, code on a
machine, variant. The code always comes from your local clones: the commit you have checked out,
with its uncommitted changes as a commit of their own (git add -u into a temporary index), is
pushed over ssh into a bare repository on the machine and checked out in a worktree there; the
build directory stays, so a rebuild is incremental. Nothing goes through GitHub, nothing is pulled.

Every build is recorded: the commit (and branch, uncommitted changes), the resolved env.sh and
build.sh (also written next to the build, to rerun or source by hand), the builds of the codes it
was built against, and a fingerprint of the environment (loaded modules, compilers, MPI, CUDA/ROCm,
paths). A build is stale when the code, its recipe or a code it needs changed since, and Check
compares the fingerprint with the machine now (e.g. after maintenance changed default modules).

  ./shipyard.py status                       the codes x machines matrix
  ./shipyard.py update quda@daint            what is needed (the codes it needs first, if stale), follow the log
  ./shipyard.py configure quda@daint         one stage alone: configure, build, install, test or clean
  ./shipyard.py show openqcd@mi300:debug     the env.sh and build.sh it would run
  ./shipyard.py serve                        the same as a web page, http://localhost:8766

Builds run detached on the machine (setsid) and report through files, like plot_hub's jobs: they
survive this program and the ssh connection, and are followed again when it starts (also by
another shipyard process: the database is shared). The ssh connection is the one plot_hub uses.
State (SQLite database, logs, token) lives in --state-dir (default ~/.shipyard).
"""

from __future__ import annotations
import argparse
import fnmatch
import glob
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections import defaultdict
from pathlib import Path

from hub_core import (EOF, MASTER_HINT, SSH, SSH_BASE, TIMESTAMPER, BaseHandler, NotFound, SshTarget,
                      add_server_args, git, job_script, job_state_sh, serve)

HUB_DIR = Path(__file__).resolve().parent
HTML_FILE = HUB_DIR / "shipyard.html"
ICONS = {k: (p, t) for k, (p, t) in {"svg": (HUB_DIR / "shipyard_icon.svg", "image/svg+xml"),
                                     "png": (HUB_DIR / "shipyard_icon.png", "image/png")}.items() if p.exists()}
DEFAULT_CONFIG = "~/.config/shipyard/shipyard.toml"
MARK = "@@shipyard@@"
POLL_SECONDS = 3
SNAPSHOT_TTL = 5  # s a snapshot of a local clone counts as current
KEEP_JOBS = 30  # job directories kept per machine
LOG_CHUNK = int(os.environ.get("SHIPYARD_LOG_CHUNK", 4_000_000))  # bytes of a log per read
ACTIVE = ("queued", "starting", "running")
BAD = ("failed", "cancelled", "lost", "skipped")
# Kinds of jobs: build (also NULL; the page's Update: what is needed, with the codes it needs first), the jobs of
# one stage (compile: the page's Build), and test (a test run of what is built).
STAGES = ("configure", "compile", "install", "clean")
BUILT = ("build", "compile")  # the jobs that compile: their build is in the build directory (until a clean)
JOB_KINDS = ("build", *STAGES)  # (all but test runs)
KIND_LABEL = {"build": "update", "compile": "build", "configure": "configure", "install": "install", "clean": "clean",
              "test": "test run"}

log = logging.getLogger("shipyard")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS builds (
  id INTEGER PRIMARY KEY, code TEXT NOT NULL, machine TEXT NOT NULL, variant TEXT NOT NULL,
  state TEXT NOT NULL,     -- queued, starting, running, done, failed, cancelled, lost, skipped
  after TEXT,              -- JSON [build ids] that must be done first (the codes it needs)
  sha TEXT, base TEXT, branch TEXT, dirty INTEGER, subject TEXT,  -- what was built (sha: with uncommitted changes)
  recipe TEXT,             -- hash of env.sh, build.sh and wrapper as resolved
  env_sh TEXT, build_sh TEXT, wrapper TEXT, deps TEXT,  -- deps: JSON {code: build id} built against
  fingerprint TEXT, queued REAL, started REAL, finished REAL, exit_code INTEGER, pid INTEGER, node TEXT,
  jobdir TEXT, error TEXT);
-- (newer columns: COLUMNS)
CREATE INDEX IF NOT EXISTS builds_cell ON builds (code, machine, variant, state);
CREATE TABLE IF NOT EXISTS remote_checks (  -- the last look at a branch or tag on the remote of a local clone
  path TEXT, remote TEXT, ref TEXT, at REAL, data TEXT, PRIMARY KEY (path, remote, ref));
CREATE TABLE IF NOT EXISTS checks (
  code TEXT, machine TEXT, variant TEXT, build INTEGER, at REAL, fingerprint TEXT, diff TEXT,
  PRIMARY KEY (code, machine, variant));
"""

# Printed on the machine after its environment is loaded: what a build was made with.
COLUMNS = [("builds", "configure_sh", "TEXT"),  # configure.sh as resolved (none: the code has no configure step)
           ("builds", "reconfigure", "INTEGER"),  # configure even if nothing changed
           ("builds", "clean", "INTEGER"),  # remove the build directory (and what the build left in the checkout) first
           ("builds", "configured", "TEXT"),  # ran, skipped (unchanged), or none
           ("builds", "phase", "TEXT"),  # configure or build: where it was when it ended
           ("builds", "progress", "TEXT"),  # JSON, while it runs: where it is (parse_progress), the time it needs still
           ("builds", "memory", "TEXT"),  # JSON, while it runs: memory of its processes and of the machine (memory_sh)
           ("builds", "peak_mem", "INTEGER"),  # the most memory (kB) its processes used at once (as seen every few s)
           ("builds", "build_type", "TEXT"),  # CMAKE_BUILD_TYPE it was configured with (as its commands say)
           # diagnostics in its log (scan_diagnostics), once it ended: counts, and the distinct ones (JSON)
           ("builds", "warnings", "INTEGER"), ("builds", "warnings_total", "INTEGER"), ("builds", "warnings_new", "INTEGER"),
           ("builds", "errors", "INTEGER"), ("builds", "cmake_warnings", "INTEGER"), ("builds", "diagnostics", "TEXT"),
           # JSON {part: [warnings, errors]} (distinct, per part of the log: prep, configure, build, install, test)
           ("builds", "diag_parts", "TEXT"),
           ("builds", "live_counts", "TEXT"),  # JSON, while it runs: warning and error lines so far
           # code:variant it was built as, when that code or variant was renamed since: its directories on
           # the machine have the old name (stale until built again; prune removes them)
           ("builds", "renamed_from", "TEXT"),
           ("builds", "kind", "TEXT"),  # build (also NULL: an update), a stage (STAGES), or test: a test run of the build tests_of
           # the configure marker of the build directory when the job ended ("": not configured, e.g. cleaned)
           ("builds", "config_state", "TEXT"),
           # JSON {stage: [start, end]}: the byte ranges of the log's parts (prep, configure, build, install, test)
           ("builds", "sections", "TEXT"),
           ("builds", "tests_of", "INTEGER"), ("builds", "run_tests", "INTEGER"),  # (run_tests: a build that tests too)
           ("builds", "tests", "TEXT"),  # JSON: the result of its test step (parse_tests)
           ("builds", "install_sh", "TEXT"), ("builds", "test_sh", "TEXT")]
CONFIGURED = ".shipyard-configured"  # in the build directory: what it was configured with last

FINGERPRINT = r"""
echo "host $(hostname)"
if type module > /dev/null 2>&1; then echo "modules $(module -t list 2>&1 | grep -v ':$' | sort | tr '\n' ' ')"; fi
for t in cc c++ CC ftn gcc g++ gfortran clang icx nvc nvc++ mpicc mpicxx mpif90 nvcc hipcc amdclang cmake ninja make python3; do
  p=$(command -v "$t" 2> /dev/null) || continue
  echo "tool $t $p $("$t" --version 2>&1 < /dev/null | grep -m1 -E '[0-9]+\.[0-9]+')"
done
for v in PATH LD_LIBRARY_PATH CPATH LIBRARY_PATH PKG_CONFIG_PATH CMAKE_PREFIX_PATH CUDA_HOME CUDA_PATH ROCM_PATH \
         MPI_HOME MPICH_DIR CRAY_MPICH_DIR CRAY_CUDATOOLKIT_DIR UENV_MOUNT_LIST UENV_VIEW SPACK_ENV; do
  [ -n "${!v}" ] && echo "env $v=${!v}"
done
true
"""



def fingerprint_sh(requires=()) -> str:
  """Prints the fingerprint of the environment that env.sh ($1) loads, and of each required variable
  whether it is set (required NAME=value, or missing NAME)."""
  req = "".join(f'if [ -n "${{{v}}}" ]; then echo "required {v}=${{{v}}}"; else echo "missing {v}"; fi\n' for v in requires)
  return f'source "$1" > /dev/null 2>&1 || echo "env: loading failed (exit code $?)"\n{FINGERPRINT}{req}'


ANSI_RE = re.compile(r"\x1b\[[0-9;:?]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[()][A-Za-z0-9]")
# on the machine: the last line of a log that says where the build is (a phase or a progress line)
PROGRESS_GREP = r"grep -aE '\[shipyard\] (configure \(|build$|install$|test$)|\[ *[0-9]{1,3}%\]|\[[0-9]+/[0-9]+\]| [0-9]+/[0-9]+ Test +#'"
CTEST_RE = re.compile(r"^\s*(\d+)/(\d+) Test\s+#\d+:\s*(\S+)")  # ctest: "12/42 Test #12: name ....   Passed"
PROGRESS_RE = re.compile(r"\[\s*(\d{1,3})%\]|\[(\d+)/(\d+)\]")  # cmake (makefiles): [ 48%]; ninja: [123/456]
STAMP_RE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ")


# shipyard's lines that start a part of a log (as the page splits it): the others belong to the part before
SECTION_RE = re.compile(rb"^(?:\d{4}-\d\d-\d\d \d\d:\d\d:\d\d )?\[shipyard\] (configure \(|build$|install$|test$)", re.M)


LOG_PARTS = ("prep", "configure", "build", "install", "test")


def log_sections(data: bytes) -> dict:
  """{part: [start, end]} of a log: prep from the start, then configure, build, install, test from their marker
  to the next one (a part that did not run is not there)."""
  marks = [(m.start(), m.group(1).decode().split(" ")[0]) for m in SECTION_RE.finditer(data)]
  out, starts = {}, [(0, "prep"), *marks]
  for i, (start, part) in enumerate(starts):
    end = starts[i + 1][0] if i + 1 < len(starts) else len(data)
    out[part] = [out[part][0], end] if part in out else [start, end]
  return out


def parse_progress(tail: str) -> dict | None:
  """Where a running build is, from the end of its log: {phase, pct, done, total, step}, or None."""
  text = ANSI_RE.sub("", tail)
  lines = [STAMP_RE.sub("", l) for l in text.replace("\r", "\n").splitlines()]
  for k in range(len(lines) - 1, -1, -1):
    l = lines[k]
    if l.startswith("[shipyard] configure ("):
      return {"phase": "configure"}
    if l in ("[shipyard] build", "[shipyard] install", "[shipyard] test"):
      return {"phase": l.split()[1]}  # (no progress line since)
    t = CTEST_RE.match(l)
    if t:
      done, total = int(t[1]), int(t[2])
      return {"phase": "test", "pct": 100 * done / max(total, 1), "done": done, "total": total, "step": t[3][:200]}
    m = PROGRESS_RE.search(l)
    if m and not l.startswith("[shipyard]"):
      if m[1] is not None:
        pct, done, total = min(100, int(m[1])), None, None
      else:
        done, total = int(m[2]), int(m[3])
        if not total or done > total:
          continue
        pct = 100 * done / total
      return {"phase": "build", "pct": pct, "done": done, "total": total, "step": l[m.end():].strip()[:200]}
  return None


STANDARD_BUILD_TYPES = ["Debug", "Release", "RelWithDebInfo", "MinSizeRel"]
BUILD_TYPE_RE = re.compile(r"""-DCMAKE_BUILD_TYPE(?::[A-Z]+)?=(?:"([^"]*)"|'([^']*)'|([^\s;|&)]+))""")


def detect_build_type(*texts) -> str | None:
  """The CMAKE_BUILD_TYPE the commands configure with (the last one given), or None."""
  found = None
  for t in texts:
    for m in BUILD_TYPE_RE.finditer(t or ""):
      found = next(g for g in m.groups() if g is not None)
  return found


def project_build_types(path, rev=None) -> list[str]:
  """The build types a cmake project offers (set_property(CACHE CMAKE_BUILD_TYPE PROPERTY STRINGS ...)
  in its top CMakeLists.txt or cmake/*.cmake), from the local clone (its working tree, or commit rev)."""
  root = Path(path).expanduser()
  out = []
  if rev:
    try:
      names = git("ls-tree", "--name-only", f"{rev}:cmake", cwd=root).splitlines()
    except Exception:
      names = []
    files = ["CMakeLists.txt", *[f"cmake/{n}" for n in sorted(names) if n.endswith(".cmake")][:200]]
  else:
    files = [root / "CMakeLists.txt", *sorted((root / "cmake").glob("*.cmake"))[:200]]
  for f in files:
    try:
      text = git("show", f"{rev}:{f}", cwd=root) if rev else f.read_text(errors="replace")
    except Exception:
      continue
    sets = {m[1]: m[2] for m in re.finditer(r"\bset\s*\(\s*(\w+)\s+([^)]*)\)", text, re.I) if "CACHE" not in m[2]}
    for m in re.finditer(r"CMAKE_BUILD_TYPE\s+PROPERTY\s+STRINGS\s+([^)]*)\)", text, re.I):
      items = m[1]
      for _ in range(3):  # (${VALID_BUILD_TYPES} -> set(VALID_BUILD_TYPES DEVEL RELEASE ...))
        items = re.sub(r"\$\{(\w+)\}", lambda v: sets.get(v[1], ""), items)
      for tok in re.split(r"[\s;]+", items):
        tok = tok.strip("\"'")
        if tok and re.fullmatch(r"[\w-]+", tok):
          out.append(tok)
  return list(dict.fromkeys(out))


# Compiler diagnostics (after timestamps and colors are taken off): gcc, clang, gfortran, icx, nvc (file:line[:col]:),
# nvcc and other EDG front ends (file(line):), and the linker or the driver (ld: warning:, warning:).
DIAG_RES = [
  re.compile(r"^(?P<file>[^\s:][^:]*?):(?P<line>\d+)(?::(?P<col>\d+))?:\s+(?P<kind>warning|error|fatal error)(?:\s*#\S+)?:\s*(?P<msg>.*)$", re.I),
  re.compile(r"^(?P<file>\S[^(]*?)\((?P<line>\d+)\):\s+(?P<kind>warning|error)(?:\s*#(?P<code>[\w-]+))?:?\s*(?P<msg>.*)$", re.I),
  re.compile(r"^(?:(?P<file>[^\s:]+):\s+)?(?P<kind>warning|error):\s+(?P<msg>.*)$"),
]
CMAKE_WARNING_RE = re.compile(r"^CMake (?:Deprecation |Dev )?Warning\b")
FLAG_RE = re.compile(r"\[(-W[\w=+-]+|#[\w-]+-D)\]\s*$")
# on the machine, while a build runs: how many warning and error lines its log has so far
COUNT_SH = (r"""awk '{gsub(/\033\[[0-9;]*[A-Za-z]/, ""); if ($0 ~ /[^ ]: [Ww]arning[: #]/) w++; """
            r"""else if ($0 ~ /[^ ]: (fatal )?error[: #]/) e++} END {print w+0, e+0}' {log} 2>/dev/null""")
MAX_DIAGNOSTICS = 2000  # distinct ones kept per build


def scan_diagnostics(data: bytes) -> dict:
  """Warnings and errors in a build log: {warnings (distinct), warnings_total, errors (distinct),
  cmake_warnings, items: [{kind, file, line, col, msg, flag, n, phase}]} (distinct: file, line, message, part of the log;
  phase: the part, prep, configure, build, install or test)."""
  items, phase, total, cmake = {}, "prep", 0, 0
  for raw in data.decode("utf-8", "replace").splitlines():
    line = STAMP_RE.sub("", ANSI_RE.sub("", raw)).strip()
    if line.startswith("[shipyard]"):
      if line.startswith("[shipyard] configure ("):
        phase = "configure"
      elif line in ("[shipyard] build", "[shipyard] install", "[shipyard] test"):
        phase = line.split()[1]
      continue
    if CMAKE_WARNING_RE.match(line):
      cmake += 1
      continue
    for rx in DIAG_RES:
      m = rx.match(line)
      if m:
        kind = "error" if "error" in m["kind"].lower() else "warning"
        msg = m["msg"].strip()
        flag = FLAG_RE.search(msg)
        code = m.groupdict().get("code")
        key = (kind, m["file"] or "", m.groupdict().get("line") or "", msg, phase)
        if kind == "warning":
          total += 1
        if key in items:
          items[key]["n"] += 1
        elif len(items) < MAX_DIAGNOSTICS:
          items[key] = {"kind": kind, "file": m["file"] or "", "line": int(m.groupdict().get("line") or 0) or None,
                        "col": int(m.groupdict().get("col") or 0) or None, "msg": msg[:500],
                        "flag": flag[1] if flag else (f"#{code}" if code else None), "n": 1, "phase": phase}
        break
  vals = list(items.values())
  parts = {}
  for d in vals:
    parts.setdefault(d["phase"], [0, 0])[d["kind"] == "error"] += 1
  return {"warnings": sum(1 for d in vals if d["kind"] == "warning"), "warnings_total": total, "parts": parts,
          "errors": sum(1 for d in vals if d["kind"] == "error"), "cmake_warnings": cmake, "items": vals}


def diag_key(d) -> tuple:
  return (d["kind"], d["file"], d["line"], d["msg"])


CTEST_SUMMARY_RE = re.compile(r"(\d+)% tests passed, (\d+) tests? failed out of (\d+)")
CTEST_FAILED_RE = re.compile(r"^\s*(\d+) - (\S+) \(([^)]*)\)")


def parse_tests(log: bytes, exit_code) -> dict:
  """The result of a test step from its part of the log: {exit, total, passed, failed, failed_tests: [{name, why}],
  ctest} (without ctest's summary only the exit code counts)."""
  only = PhaseFilter("test")
  lines = [STAMP_RE.sub("", ANSI_RE.sub("", l)) for l in only(log.decode("utf-8", "replace"), final=True).splitlines()]
  out = {"exit": exit_code, "total": None, "passed": None, "failed": None, "failed_tests": [], "ctest": False}
  failing = False
  for l in lines:
    m = CTEST_SUMMARY_RE.search(l)
    if m:
      total, failed = int(m[3]), int(m[2])
      out.update(total=total, failed=failed, passed=total - failed, ctest=True)
    elif "No tests were found" in l:
      out.update(total=0, failed=0, passed=0, ctest=True)
    if l.strip().startswith("The following tests FAILED"):
      failing = True
      continue
    if failing:
      m = CTEST_FAILED_RE.match(l)
      if m:
        out["failed_tests"].append({"name": m[2], "why": m[3]})
      elif l.strip():
        failing = False
  return out


def tests_ok(t) -> bool:
  return bool(t) and t.get("exit") == 0 and not t.get("failed")


def tests_text(t) -> str:
  if not t:
    return ""
  if t.get("total") is not None:
    return (f"{t['total']} tests passed" if not t["failed"] and t["exit"] == 0
            else f"{t['failed']} of {t['total']} tests failed" + (f" (exit code {t['exit']})" if not t["failed"] else ""))
  return "tests passed" if t["exit"] == 0 else f"tests failed (exit code {t['exit']})"


def missing_of(fingerprint: str | None) -> list[str]:
  return [l.split()[1] for l in (fingerprint or "").splitlines() if l.startswith("missing ")]


# --- Configuration ----------------------------------------------------------------------------------

MACHINE_KEYS = {"host", "root", "vars", "wrapper", "max_builds", "jobs", "description", "envs"}
# [machines.M.envs.E]: an environment of the machine (compilers, modules ...): the target M%E builds in it, with
# its env lines (a machine has none: what is loaded is the environment's), the vars of both (its own win), its
# own wrapper and jobs if it has them. A machine without environments builds nothing.
ENV_KEYS = {"env", "vars", "wrapper", "jobs", "description"}
LAYER_KEYS = {"env", "configure", "build", "install", "test", "test_wrapper", "test_on_build", "vars", "wrapper", "needs",
              "requires_env", "build_type"}
CODE_KEYS = LAYER_KEYS | {"path", "branch", "current", "untracked", "machines", "envs", "variants", "on", "by", "description"}
VARIANT_KEYS = LAYER_KEYS | {"machines", "envs", "branch", "current", "description"}
ON_KEYS = LAYER_KEYS | {"envs"}
BY_DEFAULT = "default"  # [codes.C.by.VAR.default]: for the machines whose VAR has no table of its own
SCALAR = (str, int, float, bool)
TYPES = {  # key: (check, what it should be)
  **{k: (lambda v: isinstance(v, str), "a string") for k in ("host", "root", "wrapper", "description", "path", "branch", "configure", "build", "install", "test", "test_wrapper",
                                                              "build_type")},
  "test_on_build": (lambda v: isinstance(v, bool), "true or false"),
  "env": (lambda v: isinstance(v, str) or isinstance(v, list) and all(isinstance(x, str) for x in v), "shell lines (a string or a list of them)"),
  "vars": (lambda v: isinstance(v, dict) and all(isinstance(x, SCALAR) or isinstance(x, list) and all(isinstance(y, SCALAR) for y in x)
                                                  for x in v.values()), "a table of values (strings, numbers, true/false, lists)"),
  "jobs": (lambda v: isinstance(v, (int, str)) and not isinstance(v, bool), "a number or a shell expression"),
  "max_builds": (lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 1, "a number (1 or more)"),
  "machines": (lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v), "a list of machine names"),
  "envs": (lambda v: isinstance(v, dict) and all(isinstance(x, dict) for x in v.values())
           or isinstance(v, list) and all(isinstance(x, str) for x in v),
           "tables [machines.M.envs.ENV] (in a machine), or a list of environment names (in a code)"),
  "untracked": (lambda v: isinstance(v, bool), "true or false"),
  "current": (lambda v: isinstance(v, bool), "true or false"),
  "requires_env": (lambda v: isinstance(v, list) and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z_]\w*", x) for x in v),
                   "a list of names of environment variables"),
  "needs": (lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v) or isinstance(v, dict) and all(isinstance(x, str) for x in v.values()),
            "a list of codes, or a table {code = variant}"),
  "on": (lambda v: isinstance(v, dict), "tables [codes.C.on.MACHINE]"),
  "by": (lambda v: isinstance(v, dict) and all(isinstance(x, dict) and all(isinstance(y, dict) for y in x.values())
                                               for x in v.values()), "tables [codes.C.by.VAR.VALUE]"),
  "variants": (lambda v: isinstance(v, dict), "tables [codes.C.variants.VARIANT]"),
}
PLACEHOLDER = re.compile(r"(?<!\$)\{([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)\}")  # {name}, {code.name}; not ${VAR}
# {name|pattern}: the pattern once per element of the var (* the element), separated by spaces; a plain value is
# one element, an empty one, an empty list or a var that is not set: nothing. E.g. {kokkos_arch|-DKokkos_ARCH_*=ON}
PATTERN = re.compile(r"(?<!\$)\{([A-Za-z_]\w*)\|([^{}]*)\}")


class Config:
  """The TOML file, every file in machines/ and codes/ next to it (one machine or code each, as
  the page writes them), and the files its include = [globs] names, relative to it; merged.
  overrides: {path: text, or None for a removed file} to check a change before it is written."""

  def __init__(self, path: Path, overrides: dict | None = None):
    self.path, self.dir = path, path.parent
    self.overrides = {Path(k): v for k, v in (overrides or {}).items()}
    self.machines, self.codes, self.files, self.patterns = {}, {}, [], []
    self.forges: dict[str, str] = {}  # [forges] host = "gh" or "glab": the CLI that logs in to a git host
    self.origin: dict[tuple, Path] = {}  # (kind, name) -> the file it is defined in
    self.contents: dict[Path, dict] = {}  # file -> what it defines: {"machines": [..], "codes": [..], "include": bool}
    if path in self.overrides or path.exists():
      self.load(path)
    for kind in ("machines", "codes"):
      for f in self.glob(self.dir / kind / "*.toml"):
        self.load(f)
    self.targets: dict[str, dict] = {}  # what is built on: a machine, or each environment of one (M%E), merged
    self.no_envs: list[str] = []  # machines without environments: nothing is built there
    for name, m in self.machines.items():
      if "env" in m:
        raise ValueError(f"machines.{name}.env: env lines belong to an environment of the machine, "
                         f"[machines.{name}.envs.NAME] env = ... (every machine needs one; the machine keeps host, "
                         f"root, vars, wrapper, jobs, max_builds)")
      self.check_keys(m, MACHINE_KEYS, f"machines.{name}")
      if isinstance(m.get("envs"), list):
        raise ValueError(f"machines.{name}.envs: tables [machines.{name}.envs.ENV] (env, vars, wrapper, jobs)")
      envs = m.get("envs") or {}
      if not envs:
        self.no_envs.append(name)
      for e, ec in envs.items():
        if not VARIANT_RE.fullmatch(e):
          raise ValueError(f"machines.{name}.envs: name {e!r}: {VARIANT_RULE}")
        self.check_keys(ec, ENV_KEYS, f"machines.{name}.envs.{e}")
        t = {k: v for k, v in m.items() if k != "envs"}
        t["env"] = as_lines(ec.get("env"))
        t["vars"] = {**m.get("vars", {}), **ec.get("vars", {})}
        t.update({k: ec[k] for k in ("wrapper", "jobs") if k in ec})
        self.targets[f"{name}%{e}"] = dict(t, _machine=name, _env=e, _env_description=ec.get("description", ""))
    env_names = {t["_env"] for t in self.targets.values() if t["_env"]}
    known = lambda m: m in self.machines or m in self.targets  # noqa: E731
    for name, c in self.codes.items():
      self.check_keys(c, CODE_KEYS, f"codes.{name}")
      if not c.get("path"):
        raise ValueError(f"codes.{name}: path (the local clone) is missing")
      for where, layer in [(f"codes.{name}", c), *[(f"codes.{name}.variants.{v}", l) for v, l in c.get("variants", {}).items()]]:
        if layer.get("branch") and layer.get("current"):
          raise ValueError(f"{where}: branch or current = true (the current state of the clone), not both")
      for m, layer in c.get("on", {}).items():
        if not known(m):
          raise ValueError(f"codes.{name}.on.{m}: no machine {m!r} (nor environment of one: MACHINE%ENV)")
        self.check_keys(layer, ON_KEYS, f"codes.{name}.on.{m}")
      for where, layer in [(f"codes.{name}", c), *[(f"codes.{name}.on.{m}", l) for m, l in c.get("on", {}).items()],
                           *[(f"codes.{name}.variants.{v}", l) for v, l in c.get("variants", {}).items()]]:
        if isinstance(layer.get("envs"), dict):
          raise ValueError(f"{where}.envs: a list of names of environments of the machines")
        for e in layer.get("envs", []):
          if e not in env_names:
            raise ValueError(f"{where}.envs: no machine has an environment {e!r} (there are: {', '.join(sorted(env_names)) or 'none'})")
      for var, tables in c.get("by", {}).items():
        if not re.fullmatch(r"[A-Za-z_]\w*", var):
          raise ValueError(f"codes.{name}.by.{var}: chooses by a var of the machines, a name (letters, digits, _)")
        for val, layer in tables.items():
          self.check_keys(layer, LAYER_KEYS, f"codes.{name}.by.{var}.{val}")
      for v, layer in c.get("variants", {}).items():
        if not VARIANT_RE.fullmatch(v):
          raise ValueError(f"codes.{name}.variants: name {v!r}: use {VARIANT_RULE}")
        self.check_keys(layer, VARIANT_KEYS, f"codes.{name}.variants.{v}")
        for m in layer.get("machines", []):
          if not known(m):
            raise ValueError(f"codes.{name}.variants.{v}.machines: no machine {m!r}")
      for m in c.get("machines", []):
        if not known(m):
          raise ValueError(f"codes.{name}.machines: no machine {m!r}")
    for name, c in self.codes.items():
      for layer in [c, *c.get("on", {}).values(), *c.get("variants", {}).values(),
                    *[l for t in c.get("by", {}).values() for l in t.values()]]:
        if not isinstance(layer.get("needs", []), (list, dict)):
          raise ValueError(f"codes.{name}: needs is a list of codes, or a table {{code = variant}}")
        for d in self.needs_of(layer):
          if d not in self.codes:
            raise ValueError(f"codes.{name}: needs {d!r}, which is not a code")
    self.mtime = self.stamp()

  def read(self, path: Path) -> str:
    if path in self.overrides:
      return self.overrides[path]
    return path.read_text()

  def glob(self, pattern: Path) -> list[Path]:
    """Files matching pattern, with the overrides (new files in, removed files out)."""
    found = {Path(f) for f in glob.glob(str(pattern))}
    found |= {p for p, t in self.overrides.items() if t is not None and fnmatch.fnmatch(str(p), str(pattern))}
    return sorted(p for p in found if self.overrides.get(p, "") is not None)

  def load(self, path: Path):
    if path.resolve() in [p.resolve() for p in self.files]:
      return
    self.files.append(path)
    try:
      data = tomllib.loads(self.read(path))
    except tomllib.TOMLDecodeError as e:
      raise ValueError(f"{path}: {e}") from None
    for k in data:
      if k not in ("machines", "codes", "include", "forges"):
        raise ValueError(f"{path.name}: unknown section {k!r} (machines, codes, include, forges)")
    for host, tool in data.get("forges", {}).items():
      if tool not in ("gh", "glab"):
        raise ValueError(f"{path.name}: forges.{host}: \"gh\" or \"glab\", not {tool!r}")
      self.forges[host] = tool
    self.contents[path] = {"machines": list(data.get("machines", {})), "codes": list(data.get("codes", {})),
                           "include": bool(data.get("include"))}
    for kind, into in (("machines", self.machines), ("codes", self.codes)):
      for k, v in data.get(kind, {}).items():
        if k in into:
          raise ValueError(f"{kind[:-1]} {k!r} is defined twice: in {self.origin[(kind, k)]} and in {path}")
        if not re.fullmatch(r"[\w.-]+", k) or "." in k:
          raise ValueError(f"{path.name}: {kind[:-1]} name {k!r}: use letters, digits, _ and -")
        into[k] = v
        self.origin[(kind, k)] = path
    for pattern in data.get("include", []):
      base = path.parent / os.path.expanduser(pattern)
      self.patterns.append(base)
      for f in self.glob(base):
        self.load(f)

  def alone(self, kind, name) -> bool:
    """Whether the file it is defined in defines nothing else (and is not the main file)."""
    f = self.origin[(kind, name)]
    c = self.contents[f]
    return f != self.path and not c["include"] and c[kind] == [name] and not c["codes" if kind == "machines" else "machines"]

  @staticmethod
  def check_keys(d, allowed, where):
    if not isinstance(d, dict):
      raise ValueError(f"{where}: expected a table")
    unknown = set(d) - allowed
    if unknown:
      raise ValueError(f"{where}: unknown key(s) {', '.join(sorted(unknown))} (allowed: {', '.join(sorted(allowed))})")
    for k, v in d.items():
      ok, what = TYPES.get(k, (lambda v: True, ""))
      if not ok(v):
        raise ValueError(f"{where}.{k}: expected {what}, not {v!r}")

  def stamp(self):
    """Changes when a file changed, appeared or went away."""
    files = set(self.files) | {self.path}
    for pattern in [self.dir / "machines" / "*.toml", self.dir / "codes" / "*.toml", *self.patterns]:
      files |= {Path(f) for f in glob.glob(str(pattern))}
    return tuple(sorted((str(p), p.stat().st_mtime if p.exists() else 0) for p in files))

  @staticmethod
  def needs_of(layer) -> dict:
    n = layer.get("needs", {})
    return {d: None for d in n} if isinstance(n, list) else dict(n)

  def variants(self, code) -> list[str]:
    return ["default", *[v for v in self.codes[code].get("variants", {}) if v != "default"]]

  def machines_of(self, code, variant="default") -> list[str]:
    """The targets it is built on: machines, or environments of machines (M%E). A machine in machines = [...]: each
    of its environments, as far as envs = [...] (of the variant, the code on M%E or M, or the code) allows; M%E: that one."""
    c = self.codes[code]
    ms = c.get("variants", {}).get(variant, {}).get("machines") or c.get("machines") or list(self.machines)
    out = []
    for t, tc in self.targets.items():
      if t in ms:
        out.append(t)
      elif tc["_machine"] in ms:
        if tc["_env"] is not None:
          on = c.get("on", {})
          for layer in (c.get("variants", {}).get(variant, {}), on.get(t, {}), on.get(tc["_machine"], {}), c):
            if "envs" in layer:
              if tc["_env"] in layer["envs"]:
                out.append(t)
              break
          else:
            out.append(t)
        else:
          out.append(t)
    return out

  def target_names(self, machine) -> list[str]:
    """The targets of a machine: itself, or its environments."""
    return [t for t, tc in self.targets.items() if tc["_machine"] == machine]

  def check_cell(self, code, machine, variant):
    if code not in self.codes:
      raise ValueError(f"No code {code!r} (codes: {', '.join(self.codes) or 'none'})")
    if machine not in self.targets:
      if machine in self.machines:
        raise ValueError(f"{machine} builds in its environments: {', '.join(self.target_names(machine))}")
      raise ValueError(f"No machine {machine!r} (machines: {', '.join(self.targets) or 'none'})")
    if variant not in self.variants(code):
      raise ValueError(f"{code} has no variant {variant!r} (variants: {', '.join(self.variants(code))})")
    if machine not in self.machines_of(code, variant):
      raise ValueError(f"{code}:{variant} is not built on {machine}")

  def by_layers(self, code, machine) -> list[tuple]:
    """[(var, the machine's value, table key, layer)] of codes.C.by: for each var it chooses by, the
    table of the machine's value of that var (or the default table)."""
    c, out = self.codes[code], []
    mvars = self.targets[machine].get("vars", {})
    for var, tables in c.get("by", {}).items():
      if var not in mvars:
        if BY_DEFAULT in tables:
          out.append((var, None, BY_DEFAULT, tables[BY_DEFAULT]))
          continue
        raise ValueError(f"codes.{code}.by.{var}: machine {machine} has no var {var} (add it to machines.{machine}.vars, "
                         f"or a [codes.{code}.by.{var}.{BY_DEFAULT}] table)")
      val = text_of(mvars[var])
      if val in tables:
        out.append((var, val, val, tables[val]))
      elif BY_DEFAULT in tables:
        out.append((var, val, BY_DEFAULT, tables[BY_DEFAULT]))
      else:
        raise ValueError(f"codes.{code}.by.{var}: no table for {var} = {val} (of machine {machine}): add "
                         f"[codes.{code}.by.{var}.{val}] or [codes.{code}.by.{var}.{BY_DEFAULT}] "
                         f"(there are: {', '.join(tables) or 'none'})")
    return out

  def layer_names(self, code, machine, variant) -> list[str]:
    """What the layers of a build are, as the page shows them."""
    c = self.codes[code]
    names = ["code"] + [f"by {var}={val if val is not None else '(none)'}" + (" (default)" if key == BY_DEFAULT else "")
                        for var, val, key, _ in self.by_layers(code, machine)]
    for m in dict.fromkeys((base_of(machine), machine)):
      if m in c.get("on", {}):
        names.append(f"on {m}")
    if variant != "default":
      names.append(f"variant {variant}")
    return names

  def layers(self, code, machine, variant) -> list[dict]:
    """The settings of a build, least specific first: code, the tables of codes.C.by its machine's vars
    choose, code on the machine, code in the environment (M%E), variant."""
    c = self.codes[code]
    on = c.get("on", {})
    return [c, *[layer for *_, layer in self.by_layers(code, machine)], on.get(base_of(machine), {}),
            on.get(machine, {}) if machine != base_of(machine) else {},
            c.get("variants", {}).get(variant, {}) if variant != "default" else {}]

  def needs(self, code, machine, variant) -> dict:
    """{code: variant} it is built against: the same variant if that code has it, else default."""
    out = {}
    for layer in self.layers(code, machine, variant):
      if "needs" in layer:
        out = self.needs_of(layer)
    return {d: v or (variant if variant in self.variants(d) else "default") for d, v in out.items()}


# --- Writing the configuration -------------------------------------------------------------------------

def toml_key(k: str) -> str:
  return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k)


def toml_value(v, multiline=False) -> str:
  if isinstance(v, bool):
    return "true" if v else "false"
  if isinstance(v, (int, float)):
    return repr(v)
  if isinstance(v, str):
    if multiline and "\n" in v.strip("\n") and "'''" not in v and "\r" not in v:
      return "'''\n" + v.strip("\n") + "\n'''"  # (literal: backslashes stay, a shell's line continuations too)
    return json.dumps(v, ensure_ascii=False)  # (a JSON string is a TOML basic string)
  if isinstance(v, list):
    one = "[" + ", ".join(toml_value(x) for x in v) + "]"
    if multiline and len(one) > 80:  # (one element per line; not inside an inline table, which TOML keeps on one line)
      return "[\n" + "".join(f"  {toml_value(x)},\n" for x in v) + "]"
    return one
  if isinstance(v, dict):
    return "{ " + ", ".join(f"{toml_key(k)} = {toml_value(x)}" for k, x in v.items()) + " }" if v else "{}"
  raise ValueError(f"Cannot write {v!r} as TOML")


ORDER = ["description", "host", "path", "branch", "current", "root", "wrapper", "jobs", "max_builds", "untracked", "machines", "needs", "build_type",
         "requires_env", "env", "configure", "build", "install", "test", "test_wrapper", "test_on_build"]


def toml_table(path: list[str], data: dict) -> str:
  """[path] with its keys, then its tables ([path.vars], [path.on.M], [path.variants.V], ...)."""
  head = "[" + ".".join(toml_key(p) for p in path) + "]"
  short = lambda k, v: k not in ("on", "variants", "by", "envs") and len(toml_value(v)) <= 90  # noqa: E731
  plain = {k: v for k, v in data.items() if not isinstance(v, dict) or k == "needs" or short(k, v)}
  tables = {k: v for k, v in data.items() if k not in plain}
  lines = [f"{toml_key(k)} = {toml_value(plain[k], multiline=True)}"
           for k in sorted(plain, key=lambda k: (ORDER.index(k) if k in ORDER else len(ORDER), k))]
  # ([a.b.c] makes [a.b] too; a by table is written even if empty: it matches)
  out = ("\n".join([head] + lines) + "\n" if lines or len(path) == 2 or (len(path) == 5 and path[2] == "by")
         or (len(path) == 4 and path[2] == "envs") else "")  # (an environment is there even if it adds nothing)
  for k, v in tables.items():
    if k == "by":
      for var, t in v.items():
        for val, layer in t.items():
          out += ("\n" if out else "") + toml_table(path + ["by", var, val], layer)
    elif k in ("on", "variants", "envs"):
      for sub, layer in v.items():
        out += ("\n" if out else "") + toml_table(path + [k, sub], layer)
    elif v:
      out += ("\n" if out else "") + toml_table(path + [k], v)
  return out


def entity_toml(kind: str, name: str, data: dict) -> str:
  return toml_table([kind, name], data)


def toml_blocks(text: str) -> list[tuple]:
  """The tables of a TOML text: [(key path or None for the part before the first table, first line,
  line after the last)], skipping lines inside multi-line strings."""
  lines, blocks, start, path, quote = text.splitlines(keepends=True), [], 0, None, None
  for i, line in enumerate(lines):
    if quote is None:
      m = re.match(r"\s*\[\[?\s*(.+?)\s*\]\]?\s*(#.*)?$", line)
      if m:
        blocks.append((path, start, i))
        start, path = i, split_key(m[1])
    # (multi-line strings: count the delimiters outside of other strings, roughly)
    for d in re.findall(r"\"\"\"|'''", line):
      if quote is None:
        quote = d
      elif quote == d:
        quote = None
  blocks.append((path, start, len(lines)))
  return blocks


def split_key(key: str) -> list[str]:
  parts, cur, q = [], "", None
  for ch in key:
    if q:
      if ch == q:
        q = None
      else:
        cur += ch
    elif ch in "\"'":
      q = ch
    elif ch == ".":
      parts.append(cur.strip())
      cur = ""
    else:
      cur += ch
  return parts + [cur.strip()]


def entity_text(text: str, kind: str, name: str) -> tuple[str, str]:
  """(the tables of the machine or code in text, the text without them)."""
  lines = text.splitlines(keepends=True)
  mine, rest = [], []
  for path, a, b in toml_blocks(text):
    (mine if path and path[:2] == [kind, name] else rest).extend(lines[a:b])
  return "".join(mine).strip("\n") + "\n", re.sub(r"\n{3,}", "\n\n", "".join(rest))


def set_toml_key(text: str, path: list[str], key: str, value: str | None) -> str:
    """text with key = "value" in table [path] (the line replaced, or added under the table's header;
    the table added at the end if missing); without the line if value is empty. Single-line values only."""
    lines = text.splitlines(keepends=True)
    line = f"{toml_key(key)} = {toml_value(value)}\n" if value else ""
    for p, a, b in toml_blocks(text):
      if p == path:
        for i in range(a + 1, b):
          if re.match(rf"\s*{re.escape(key)}\s*=", lines[i]):
            indent = re.match(r"\s*", lines[i])[0]
            lines[i] = indent + line if line else ""
            if not line and len(path) > 2 and not "".join(lines[a + 1:b]).strip():
              lines[a:b] = []  # (a table of a machine or variant with nothing left)
            return re.sub(r"\n{3,}", "\n\n", "".join(lines))
        if line:
          lines.insert(a + 1, line)
        return "".join(lines)
    if not line:
      return text
    head = "[" + ".".join(toml_key(x) for x in path) + "]"
    return text.rstrip("\n") + f"\n\n{head}\n{line}"


def is_number(text: str) -> bool:
  return bool(re.fullmatch(r"-?\d+", text.strip()))


def vars_text(d: dict) -> str:
  """vars as lines key = value: plain strings without quotes (unless they would read as something else)."""
  out = []
  for k, v in d.items():
    if isinstance(v, str) and v == v.strip() and v and "\n" not in v:
      try:
        plain = not isinstance(tomllib.loads(f"x = {v}")["x"], (str, bool, int, float, list, dict))
      except tomllib.TOMLDecodeError:
        plain = True
      out.append(f"{k} = {v}" if plain else f"{k} = {toml_value(v)}")
    else:
      out.append(f"{k} = {toml_value(v, multiline=isinstance(v, list))}")  # (a long list: one element per line)
  return "\n".join(out)


def bracket_depth(text: str) -> int:
  """How many [ ] and { } are open at the end of text (outside of strings)."""
  depth, q, comment = 0, None, False
  for ch in text:
    if comment:
      comment = ch != "\n"
    elif q:
      if ch == q:
        q = None
    elif ch in "\"'":
      q = ch
    elif ch in "[{":
      depth += 1
    elif ch in "]}":
      depth -= 1
    elif ch == "#":
      comment = True  # (to the end of the line)
  return depth


def parse_vars(text: str, where: str) -> dict:
  """name = value lines; a value is TOML ("text", 42, true, a list over several lines) or else plain text."""
  out, entries, cur = {}, [], None
  for n, line in enumerate((text or "").splitlines(), 1):
    if cur and bracket_depth(cur[1]) > 0:  # (a list or table that goes on)
      cur[1] += "\n" + line
      continue
    if cur:
      entries.append(cur)
      cur = None
    if not line.strip() or line.strip().startswith("#"):
      continue
    cur = [n, line]
  if cur:
    entries.append(cur)
  for n, line in entries:
    if "=" not in line:
      raise ValueError(f"{where}, line {n}: expected name = value")
    k, v = (x.strip() for x in line.split("=", 1))
    if not re.fullmatch(r"[A-Za-z_]\w*", k):
      raise ValueError(f"{where}, line {n}: {k!r} is no name (letters, digits, _)")
    try:
      out[k] = tomllib.loads(f"x = {v}")["x"]  # a TOML value: "text", 42, true, ["a", "b"]
    except tomllib.TOMLDecodeError as e:
      if v.startswith(("[", "{")) or "\n" in v:
        raise ValueError(f"{where}, line {n} ({k}): {e}") from None
      out[k] = v  # else the text as it is
  return out


def needs_text(n) -> str:
  if isinstance(n, dict):
    return ", ".join(f"{d}:{v}" if v else d for d, v in n.items())
  return ", ".join(n or [])


def parse_needs(text: str):
  items = [x.strip() for x in re.split(r"[,\s]+", text or "") if x.strip()]
  pairs = [tuple(x.split(":", 1)) if ":" in x else (x, "") for x in items]
  return {d: v for d, v in pairs} if any(v for _, v in pairs) else [d for d, _ in pairs]


def to_form(kind: str, d: dict) -> dict:
  """A machine or code as the page's form shows it (texts)."""
  def layer(l):
    return {"env": "\n".join(as_lines(l.get("env"))), "configure": str(l.get("configure", "")).strip("\n"),
            "build": str(l.get("build", "")).strip("\n"), "install": str(l.get("install", "")).strip("\n"),
            "test": str(l.get("test", "")).strip("\n"), "test_wrapper": str(l.get("test_wrapper", "")),
            "test_on_build": bool(l.get("test_on_build")),
            "wrapper": str(l.get("wrapper", "")), "vars": vars_text(l.get("vars", {})),
            "needs": needs_text(l.get("needs")) if "needs" in l else "",
            "requires_env": ", ".join(l.get("requires_env", [])), "build_type": str(l.get("build_type", ""))}
  if kind == "machines":
    return {"host": d.get("host", ""), "root": d.get("root", ""), "description": d.get("description", ""),
            "wrapper": d.get("wrapper", ""),
            "jobs": str(d.get("jobs", "")), "max_builds": str(d.get("max_builds", "")), "vars": vars_text(d.get("vars", {})),
            "envs": {e: {"description": l.get("description", ""), "env": "\n".join(as_lines(l.get("env"))),
                         "wrapper": l.get("wrapper", ""), "jobs": str(l.get("jobs", "")), "vars": vars_text(l.get("vars", {}))}
                     for e, l in (d.get("envs") or {}).items()}}
  out = layer(d)
  out.update(path=d.get("path", ""), branch=d.get("branch", ""), description=d.get("description", ""),
             current=bool(d.get("current") or d.get("untracked")), machines=list(d.get("machines", [])),
             envs=list(d["envs"]) if "envs" in d else None,
             on={m: layer(l) for m, l in d.get("on", {}).items()},
             by={var: {val: layer(l) for val, l in t.items()} for var, t in d.get("by", {}).items()},
             variants={v: dict(layer(l), machines=list(l.get("machines", [])), envs=list(l["envs"]) if "envs" in l else None,
                           branch=l.get("branch", ""), description=l.get("description", ""),
                           current=bool(l.get("current")))
                       for v, l in d.get("variants", {}).items()})
  return out


def from_form(kind: str, f: dict, name: str) -> dict:
  """The table of a machine or code from the page's form (empty fields left out)."""
  def text(k, src=None):
    return str((src or f).get(k) or "").strip("\n").rstrip()

  def layer(l, where):
    out = {}
    if text("env", l).strip():
      out["env"] = text("env", l).strip("\n")
    if text("configure", l).strip():
      out["configure"] = text("configure", l)
    if text("build", l).strip():
      out["build"] = text("build", l)
    for k in ("install", "test"):
      if text(k, l).strip():
        out[k] = text(k, l)
    if text("test_wrapper", l).strip():
      out["test_wrapper"] = text("test_wrapper", l).strip()
    if l.get("test_on_build"):
      out["test_on_build"] = True
    if text("wrapper", l).strip():
      out["wrapper"] = text("wrapper", l).strip()
    if text("needs", l).strip():
      out["needs"] = parse_needs(l["needs"])
    if text("build_type", l).strip():
      out["build_type"] = text("build_type", l).strip()
    req = [x for x in re.split(r"[,\s]+", text("requires_env", l)) if x]
    if req:
      bad = [x for x in req if not re.fullmatch(r"[A-Za-z_]\w*", x)]
      if bad:
        raise ValueError(f"{where} requires_env: {', '.join(bad)} is no name of an environment variable")
      out["requires_env"] = list(dict.fromkeys(req))
    v = parse_vars(l.get("vars", ""), f"{where} vars")
    if v:
      out["vars"] = v
    return out
  where = f"{kind}.{name}"
  if kind == "machines":
    out = {}
    for k in ("description", "host", "root", "wrapper"):
      if text(k).strip():
        out[k] = text(k).strip()
    if text("jobs").strip():
      out["jobs"] = int(text("jobs")) if is_number(text("jobs")) else text("jobs").strip()
    if text("max_builds").strip():
      if not is_number(text("max_builds")) or int(text("max_builds")) < 1:
        raise ValueError(f"{where}: max_builds must be a number of builds (1 or more)")
      out["max_builds"] = int(text("max_builds"))
    v = parse_vars(f.get("vars", ""), f"{where} vars")
    if v:
      out["vars"] = v
    envs = {}
    for e, l in (f.get("envs") or {}).items():
      e = str(e).strip()
      if not VARIANT_RE.fullmatch(e):
        raise ValueError(f"{where}: environment name {e!r}: {VARIANT_RULE}")
      if e in envs:
        raise ValueError(f"{where}: environment {e} twice")
      el = {}
      for k in ("description", "wrapper"):
        if text(k, l).strip():
          el[k] = text(k, l).strip()
      if text("env", l).strip():
        el["env"] = text("env", l).strip("\n")
      if text("jobs", l).strip():
        el["jobs"] = int(text("jobs", l)) if is_number(text("jobs", l)) else text("jobs", l).strip()
      ev = parse_vars(l.get("vars", ""), f"{where}.envs.{e} vars")
      if ev:
        el["vars"] = ev
      envs[e] = el
    if envs:
      out["envs"] = envs
    return out
  out = {}
  for k in ("description", "path"):
    if text(k).strip():
      out[k] = text(k).strip()
  if f.get("current"):  # (also what untracked = true was)
    out["current"] = True
  elif text("branch").strip():
    out["branch"] = text("branch").strip()
  if f.get("machines"):
    out["machines"] = list(f["machines"])
  if f.get("envs"):  # (none: all of them)
    out["envs"] = list(f["envs"])
  out.update(layer(f, where))
  by = {}
  for var, t in (f.get("by") or {}).items():
    if not re.fullmatch(r"[A-Za-z_]\w*", var or ""):
      raise ValueError(f"{where}: by {var!r}: the name of a machine var (letters, digits, _)")
    for val, l in t.items():
      if not str(val).strip():
        raise ValueError(f"{where}: by {var}: a value (or {BY_DEFAULT}) for each table")
      by.setdefault(var, {})[str(val).strip()] = layer(l, f"{where}.by.{var}.{val}")  # (an empty one counts: it matches)
  if by:
    out["by"] = by
  on = {m: layer(l, f"{where}.on.{m}") for m, l in (f.get("on") or {}).items()}
  on = {m: l for m, l in on.items() if l}
  if on:
    out["on"] = on
  variants = {}
  for v, l in (f.get("variants") or {}).items():
    if not VARIANT_RE.fullmatch(v or ""):
      raise ValueError(f"{where}: variant name {v!r}: use {VARIANT_RULE}")
    variants[v] = layer(l, f"{where}.variants.{v}")
    if l.get("machines"):
      variants[v]["machines"] = list(l["machines"])
    if l.get("envs"):
      variants[v]["envs"] = list(l["envs"])
    if text("description", l).strip():
      variants[v]["description"] = text("description", l).strip()
    if l.get("current"):
      variants[v]["current"] = True
    elif text("branch", l).strip():
      variants[v]["branch"] = text("branch", l).strip()
  if variants:
    out["variants"] = variants
  return out


def text_of(v) -> str:
  if isinstance(v, bool):
    return "ON" if v else "OFF"
  if isinstance(v, list):
    return " ".join(text_of(x) for x in v)
  return str(v)


def as_lines(v) -> list[str]:
  if not v:
    return []
  return [l for x in (v if isinstance(v, list) else [v]) for l in str(x).strip("\n").splitlines()]


def elements_of(v) -> list[str]:
  """The elements of a var for {name|pattern}: a list's, a value as one, nothing for "" and []."""
  if isinstance(v, list):
    return [text_of(x) for x in v if text_of(x) != ""]
  return [] if text_of(v) == "" else [text_of(v)]


def expand_patterns(text: str, lists: dict, where: str) -> str:
  """{name|pattern} in text, with the elements of the vars (lists: name -> elements)."""
  def one(m):
    if "*" not in m[2]:
      raise ValueError(f"{where}: {{{m[1]}|{m[2]}}}: the pattern needs a * (where each element goes)")
    return " ".join(m[2].replace("*", e) for e in lists.get(m[1], []))
  return PATTERN.sub(one, text)


def substitute(text: str, values: dict, where: str, lists: dict | None = None) -> str:
  if lists is not None:
    text = expand_patterns(text, lists, where)

  def one(m):
    if m[1] not in values:
      raise ValueError(f"{where}: unknown placeholder {{{m[1]}}} (known: {', '.join(sorted(values))}; "
                       "a shell variable is ${NAME})")
    return values[m[1]]
  return PLACEHOLDER.sub(one, text)


def recipe_hash(env_sh, build_sh, wrapper) -> str:
  return hashlib.sha1(f"{env_sh}\0{build_sh}\0{wrapper}".encode()).hexdigest()[:16]


VARIANT_RE = re.compile(r"[\w-][\w.:-]*(?:/[\w-][\w.:-]*)*")  # (e.g. feature/new-dslash, gnu:12)
VARIANT_RULE = "letters, digits, _, -, . and : (not first), parts separated by /"


def ref_name(target: str, variant: str) -> str:
  return variant_dir(variant) + (f"%{variant_dir(env_of(target))}" if env_of(target) else "")


def base_of(target: str) -> str:
  """The machine of a target: daint of daint%gnu (and of daint)."""
  return target.partition("%")[0]


def env_of(target: str) -> str | None:
  """The environment of a target: gnu of daint%gnu, None for a machine without environments."""
  return target.partition("%")[2] or None


def variant_dir(v: str) -> str:
  """The variant in names of directories and refs on the machines: / becomes + (feature/x: feature+x,
  so that variants a and a/b do not nest, nor their refs), : becomes = (git refuses : in refs, and PATH
  would split a prefix at it). The same for environments (gnu/12: envs/gnu+12)."""
  return v.replace("/", "+").replace(":", "=")


def dir_name(d: str) -> str:
  """The variant or environment of a name made by variant_dir."""
  return d.replace("+", "/").replace("=", ":")


def spec_splits(spec: str) -> list[tuple]:
  """The readings of code@machine:variant (or code:variant@machine; each part may be left out): a variant
  or environment may have a colon itself, so code@daint%gnu:12:debug is (daint%gnu, 12:debug) or
  (daint%gnu:12, debug). code:variant@machine has one reading."""
  s = spec.strip()
  left, at, right = s.partition("@")
  code, colon, variant = left.partition(":")
  if colon or not at:
    return [(code or None, right or None, variant or None)]
  cuts = [i for i, ch in enumerate(right) if ch == ":"]
  return [(code or None, right or None, None)] + [(code or None, right[:i] or None, right[i + 1:] or None) for i in cuts]


def parse_spec(spec: str, cfg=None) -> tuple:
  """code@machine:variant (or code:variant@machine), each part may be left out (any); machine: also
  machine%env. Of several readings (colons in names), the one whose machine (and variant) cfg knows."""
  alts = [a for a in spec_splits(spec) if re.fullmatch(r"[\w.-]*", a[0] or "")
          and re.fullmatch(r"[\w.%/:-]*", a[1] or "") and re.fullmatch(r"[\w./:-]*", a[2] or "")]
  if not alts:
    raise ValueError(f"Not code@machine:variant: {spec!r}")
  if len(alts) > 1 and cfg is not None:
    known = [a for a in alts if not a[1] or a[1] in cfg.machines or a[1] in cfg.targets]
    if len(known) > 1:  # (then the variant decides)
      known = [a for a in known if not a[2] or any(a[2] in cfg.variants(c) for c in ([a[0]] if a[0] in cfg.codes else cfg.codes))]
    if len(known) > 1:
      raise ValueError(f"{spec}: " + " or ".join(f"{a[1]} (variant {a[2] or 'default'})" for a in known)
                       + "? Write code:variant@machine")
    alts = known or alts
  return alts[0]


# --- Local clones -------------------------------------------------------------------------------------

def resolve_branch(root: Path, branch: str) -> tuple[str, str]:
  """(commit, name) of a branch, tag or commit (hash, also abbreviated) in a local clone; a branch that
  is not there locally is taken from origin (origin/B, as of the last fetch)."""
  for name in (branch, f"origin/{branch}"):
    try:
      sha = git("rev-parse", "--verify", "--quiet", f"{name}^{{commit}}", cwd=root)
    except Exception:
      continue
    return sha, (sha[:10] if re.fullmatch(r"[0-9a-f]{4,40}", name) and sha.startswith(name) else name)
  what = "commit" if re.fullmatch(r"[0-9a-f]{4,40}", branch) else "branch"
  raise RuntimeError(f"no {what} {branch} in {root}" + (f" (nor origin/{branch}: git fetch?)" if what == "branch" else " (git fetch?)"))


def snapshot(path: str, untracked=False, branch=None) -> dict:
  """The code to build from a local clone: HEAD, or a commit of the working tree on top of it
  (the same changes give the same commit). Only tracked files unless untracked (git add -A: the current
  state, new files too, except those .gitignore leaves out). With a branch (or tag, or commit): that
  commit, nothing of the working tree."""
  root = Path(path).expanduser()
  if not (root / ".git").exists():
    raise RuntimeError(f"{root} is not a git clone")
  if branch:
    sha, name = resolve_branch(root, branch)
    return {"sha": sha, "base": sha, "branch": name, "dirty": False, "checked_out": False,
            "subject": git("log", "-1", "--format=%s", sha, cwd=root)}
  head = git("rev-parse", "HEAD", cwd=root)
  branch = git("rev-parse", "--abbrev-ref", "HEAD", cwd=root)
  index = Path(git("rev-parse", "--git-path", "index", cwd=root))
  index = index if index.is_absolute() else root / index
  with tempfile.TemporaryDirectory(prefix="shipyard-") as tmp:
    tmp_index = Path(tmp) / "index"
    if index.exists():
      shutil.copy(index, tmp_index)
    env = {"GIT_INDEX_FILE": str(tmp_index)}
    git("add", "-A" if untracked else "-u", cwd=root, env=env, timeout=600)
    tree = git("write-tree", cwd=root, env=env)
  subject = git("log", "-1", "--format=%s", head, cwd=root)
  if tree == git("rev-parse", "HEAD^{tree}", cwd=root):
    return {"sha": head, "base": head, "branch": branch, "dirty": False, "checked_out": True, "current": untracked, "subject": subject}
  date = git("log", "-1", "--format=%cI", head, cwd=root)
  who = {"GIT_AUTHOR_NAME": "shipyard", "GIT_AUTHOR_EMAIL": "shipyard@localhost", "GIT_AUTHOR_DATE": date,
         "GIT_COMMITTER_NAME": "shipyard", "GIT_COMMITTER_EMAIL": "shipyard@localhost", "GIT_COMMITTER_DATE": date}
  sha = git("commit-tree", tree, "-p", head, "-m", f"shipyard: uncommitted changes on {branch}", cwd=root, env=who)
  git("update-ref", f"refs/shipyard/snapshots/{sha}", sha, cwd=root)  # keeps it (for diffs later)
  return {"sha": sha, "base": head, "branch": branch, "dirty": True, "checked_out": True, "current": untracked, "subject": subject}


# --- Remotes of the local clones ----------------------------------------------------------------------
# What a code's variant builds from, compared with its remote (git ls-remote: read-only) and with what is only
# local (commits not pushed, changes not committed). A remote that asks for a login over https: gh (GitHub)
# or glab (GitLab) as the credential helper of that one call, if installed and logged in.

FORGES = {"github.com": "gh", "gitlab.com": "glab"}  # host -> its CLI ([forges] in the configuration adds more)
FORGE_URL = {"gh": "https://cli.github.com", "glab": "https://gitlab.com/gitlab-org/cli"}
LOCAL_TTL = 15  # s the local state of a clone (ahead, changes) counts as current
AUTH_RE = re.compile(r"Authentication failed|could not read (Username|Password)|terminal prompts disabled|"
                     r"HTTP Basic: Access denied|returned error: 40[13]|Invalid username or password|"
                     r"Repository not found|The requested URL returned error: 404", re.I)


def git_run(root, *args, timeout=60, helper=None) -> tuple[int, str, str]:
  """git without prompts (ssh: BatchMode); helper: a credential helper for this call only."""
  env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
  ssh = subprocess.run(["git", "config", "core.sshCommand"], cwd=root, capture_output=True, text=True).stdout.strip()
  env["GIT_SSH_COMMAND"] = (ssh or os.environ.get("GIT_SSH_COMMAND") or "ssh") + " -o BatchMode=yes -o ConnectTimeout=15"
  pre = ["-c", "credential.helper=", "-c", f"credential.helper={helper}"] if helper else []
  try:
    r = subprocess.run(["git", *pre, *args], cwd=root, capture_output=True, text=True, timeout=timeout, env=env)
  except subprocess.TimeoutExpired:
    return 124, "", f"no answer within {timeout} s"
  return r.returncode, r.stdout, r.stderr.strip()


def git_ok(root, *args) -> str | None:
  rc, out, _ = git_run(root, *args, timeout=30)
  return out.strip() if rc == 0 else None


def remote_source(root: Path, branch, current) -> dict:
  """What to compare with a remote: {kind: branch | tag | pinned | detached | none, branch, local (the branch
  in the clone, if there), remote, ref (on the remote), tracking (its remote-tracking ref)}."""
  if branch:
    if git_ok(root, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}") is not None:
      local = branch
    elif git_ok(root, "show-ref", "--verify", "--quiet", f"refs/tags/{branch}") is not None:
      remote = git_ok(root, "config", f"branch.{branch}.remote") or ("origin" if git_ok(root, "remote", "get-url", "origin") else None)
      return {"kind": "tag", "branch": branch, "remote": remote, "ref": branch}
    elif git_ok(root, "show-ref", "--verify", "--quiet", f"refs/remotes/origin/{branch}") is not None:
      local = None  # (built from origin/BRANCH)
    elif re.fullmatch(r"[0-9a-f]{4,40}", branch):
      return {"kind": "pinned", "branch": branch}
    else:
      return {"kind": "none", "branch": branch, "why": f"no branch {branch}"}
    name = branch
  else:
    name = git_ok(root, "symbolic-ref", "--short", "-q", "HEAD")
    if not name:
      return {"kind": "detached", "branch": None}
    local = name
  remote = git_ok(root, "config", f"branch.{name}.remote")
  merge = git_ok(root, "config", f"branch.{name}.merge")
  if not remote or remote == ".":
    remotes = (git_ok(root, "remote") or "").split()
    remote = "origin" if "origin" in remotes else remotes[0] if remotes else None
  if not remote:
    return {"kind": "none", "branch": name, "local": local, "why": "the clone has no remote"}
  ref = merge[len("refs/heads/"):] if merge and merge.startswith("refs/heads/") else name
  return {"kind": "branch", "branch": name, "local": local, "remote": remote, "ref": ref,
          "tracking": f"refs/remotes/{remote}/{ref}", "current": current}


def local_state(root: Path, src: dict) -> dict:
  """The clone's side: tip (what the variant builds), tracking (as of the last fetch), ahead (commits not pushed,
  as far as the clone knows), changed and untracked files (of the working tree)."""
  out = dict(src)
  if src["kind"] == "branch":
    out["tracking_sha"] = git_ok(root, "rev-parse", "--verify", "-q", src["tracking"] + "^{commit}")
    out["tip"] = git_ok(root, "rev-parse", "--verify", "-q", (src["local"] or src["tracking"]) + "^{commit}")
    if src["local"] and out["tip"]:
      if out["tracking_sha"]:
        out["ahead"] = int(git_ok(root, "rev-list", "--count", f"{out['tracking_sha']}..{out['tip']}") or 0)
      else:  # (a branch only here)
        out["ahead"] = int(git_ok(root, "rev-list", "--count", out["tip"], "--not", "--remotes") or 0)
        out["no_remote_branch"] = True
  elif src["kind"] == "tag":
    out["tip"] = git_ok(root, "rev-parse", "--verify", "-q", f"refs/tags/{src['branch']}^{{commit}}")
  rc, status, _ = git_run(root, "status", "--porcelain", "--untracked-files=normal", timeout=30)  # (not stripped: " M x")
  status = status if rc == 0 else ""
  lines = [l for l in status.splitlines() if l.strip()]
  out["changed"] = [l[3:] for l in lines if not l.startswith("??")]
  out["untracked"] = [l[3:] for l in lines if l.startswith("??")]
  return out


def forge_of(host: str, forges: dict) -> str | None:
  return forges.get(host) or FORGES.get(host) or ("glab" if "gitlab" in host else "gh" if "github" in host else None)


def remote_call(root: Path, remote: str, args: list, forges: dict, timeout=60) -> tuple[str, dict]:
  """git ARGS (ls-remote, fetch) against a remote: git's own credentials first; an https remote that asks for a
  login: again with gh or glab. (stdout, {error, need, missing, login, via})."""
  rc, out, err = git_run(root, *args, timeout=timeout)
  if rc == 0:
    return out, {}
  url = git_ok(root, "remote", "get-url", remote) or ""
  if not url.startswith(("https://", "http://")) or not AUTH_RE.search(err):
    short = err.splitlines()[-1] if err else f"exit code {rc}"
    return "", {"error": f"{url or remote}: {short}" + (" (an ssh remote: your ssh agent and keys; gh or glab do not help here)"
                                                         if "Permission denied" in err or "publickey" in err else "")}
  from urllib.parse import urlparse
  host = urlparse(url).hostname or ""
  tool = forge_of(host, forges)
  if not tool:
    return "", {"error": f"{host} asks for a login, and shipyard knows no CLI for it: add {host} = \"gh\" or \"glab\" to [forges]",
                "host": host}
  if not shutil.which(tool):
    return "", {"error": f"{host} asks for a login: shipyard uses {tool} for it, which is not installed ({FORGE_URL[tool]}); "
                         f"then {tool} auth login", "need": tool, "missing": True, "host": host}
  st = subprocess.run([tool, "auth", "status", "--hostname", host], capture_output=True, text=True, timeout=30)
  if st.returncode:
    return "", {"error": f"{host} asks for a login: {tool} is installed, but not logged in to {host}: run {tool} auth login"
                         + (f" --hostname {host}" if host not in ("github.com", "gitlab.com") else "") + " in a terminal",
                "need": tool, "login": True, "host": host}
  rc, out, err = git_run(root, *args, timeout=timeout, helper=f"!{tool} auth git-credential")
  if rc == 0:
    return out, {"via": tool}
  return "", {"error": f"{host}: even with {tool}: {err.splitlines()[-1] if err else rc}"
                       + (" (glab's credential helper needs a recent glab)" if tool == "glab" else ""), "need": tool, "host": host}


def ls_remote(root: Path, src: dict, forges: dict) -> dict:
  """The remote's commit of the ref: {sha (None: no such ref there), via} or {error, ...}."""
  ref = f"refs/tags/{src['ref']}" if src["kind"] == "tag" else f"refs/heads/{src['ref']}"
  out, info = remote_call(root, src["remote"], ["ls-remote", src["remote"], ref, ref + "^{}"], forges)
  if info.get("error"):
    return info
  shas = dict(reversed(l.split("\t", 1)) for l in out.splitlines() if "\t" in l)
  return {"sha": shas.get(ref + "^{}") or shas.get(ref), **info}


def commits_between(root: Path, a: str | None, b: str, n=30) -> list[dict]:
  """The commits of b not in a (newest first): [{sha, subject, author, time}]."""
  out = git_ok(root, "log", "--format=%h%x1f%s%x1f%an%x1f%ct", f"-n{n}", *([f"{a}..{b}"] if a else [b])) or ""
  return [{"sha": h, "subject": sub, "author": au, "time": int(t)}
          for h, sub, au, t in (l.split("\x1f") for l in out.splitlines() if l.count("\x1f") == 3)]


# --- Machines -----------------------------------------------------------------------------------------

class Machine(SshTarget):
  def __init__(self, yard, name, cfg: dict, disconnected=False):
    self.hub, self.name = yard, name
    self.host = str(cfg.get("host", "")).strip()
    self.local = not self.host
    self.root_expr = str(cfg.get("root") or "~/shipyard")
    self.max_builds = int(cfg.get("max_builds", 1))
    self.disconnected = disconnected

  def root_sh(self) -> str:
    """The root as a shell word: ~ is $HOME, $VARIABLES are expanded on the machine."""
    r = self.root_expr
    if r == "~" or r.startswith("~/"):
      r = "$HOME" + r[1:]
    return '"' + r.replace('"', '\\"') + '"'

  def resolve_root(self) -> str:
    out = self.sh(f'cd; printf "%s\\n" {self.root_sh()}', timeout=30).decode().strip()
    if not out.startswith("/"):
      out = self.sh('printf "%s\\n" "$HOME"', timeout=30).decode().strip() + "/" + out
    return out.rstrip("/")


class Yard:
  def __init__(self, state_dir: Path, config_path: Path):
    self.dir, self.config_path = state_dir, config_path
    self.logs = state_dir / "logs"
    for d in (self.dir, self.logs, Path.home() / ".ssh"):
      d.mkdir(parents=True, exist_ok=True)
    self.lock = threading.RLock()
    self.wake = threading.Event()
    self.contact: dict[str, dict] = {}
    self.conn_cache = (0.0, {})
    self.snapshots: dict = {}  # (code, source) -> (time, snapshot or error)
    self.locals: dict = {}  # (clone, branch, current) -> (time, local_state)
    self.compared: dict = {}  # (clone, a, b) -> what git said (counts, ancestry): commits do not change
    self.tails: dict[int, str] = {}  # running build -> its log as read last
    self.progress: dict[int, dict] = {}  # running build -> parse_progress of its log, with t0, p0, eta
    self.memory: dict[int, dict] = {}  # running build -> memory of its processes and of the machine (track_memory)
    self.live_counts: dict[int, list] = {}  # running build -> [warning lines, error lines] so far
    self.poll_errors: dict[str, str] = {}
    self.version = 0  # changes whenever something the page shows changed
    self.starting: list[threading.Thread] = []  # builds being shipped and launched
    self.commit_note = None  # what went wrong committing the last change of the configuration
    self._config, self.config_error = None, None
    self.db = sqlite3.connect(state_dir / "shipyard.sqlite", check_same_thread=False, timeout=30)
    self.db.row_factory = sqlite3.Row
    self.db.execute("PRAGMA journal_mode=WAL")
    self.db.executescript(SCHEMA)
    for table, col, decl in COLUMNS:
      if col not in {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}:
        self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    self.db.commit()

  # database
  def q(self, sql, args=()) -> list[dict]:
    with self.lock:
      return [dict(r) for r in self.db.execute(sql, args)]

  def x(self, sql, args=()) -> tuple[int, int]:
    """(lastrowid, rowcount)"""
    with self.lock:
      cur = self.db.execute(sql, args)
      self.db.commit()
    self.changed()
    return cur.lastrowid, cur.rowcount

  def one(self, sql, args=()) -> dict:
    rows = self.q(sql, args)
    if not rows:
      raise NotFound("not found")
    return rows[0]

  def changed(self):
    self.version += 1

  def setting(self, key, default=None):
    rows = self.q("SELECT value FROM settings WHERE key=?", (key,))
    return rows[0]["value"] if rows else default

  def set_setting(self, key, value):
    self.x("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))

  # configuration
  def config(self) -> Config:
    """The configuration, read again when one of its files changed; raises its error."""
    with self.lock:
      c = self._config
      if c is None or c.stamp() != c.mtime or c.path != self.config_path:
        try:
          self._config, self.config_error = Config(self.config_path), None
        except (ValueError, tomllib.TOMLDecodeError, OSError) as e:
          self._config, self.config_error = None, f"{self.config_path}: {e}"
        self.snapshots.clear()
        self.changed()
      if self._config is None:
        raise ValueError(self.config_error)
      return self._config

  # editing the configuration (the page)
  def config_view(self) -> dict:
    out = {"path": str(self.config_path), "dir": str(self.config_path.parent), "error": None, "machines": {},
           "codes": {}, "git": self.config_git() is not None, "commit": self.setting("commit_config") == "1",
           "example": str(HUB_DIR / "shipyard.example.toml")}
    try:
      cfg = self.config()
    except ValueError as e:
      out["error"] = str(e)
      return out
    for kind in ("machines", "codes"):
      for name, d in getattr(cfg, kind).items():
        f, alone = cfg.origin[(kind, name)], cfg.alone(kind, name)
        text = cfg.read(f)
        out[kind][name] = {"form": to_form(kind, d), "file": str(f), "alone": alone,
                           "raw": text if alone else entity_text(text, kind, name)[0]}
    return out

  def config_git(self) -> Path | None:
    """The top of the git repository the configuration is in, if any."""
    try:
      return Path(git("rev-parse", "--show-toplevel", cwd=self.config_path.parent, timeout=10))
    except Exception:
      return None

  def references(self, cfg: Config, kind, name) -> list[str]:
    out = []
    for c, d in cfg.codes.items():
      layers = [("", d), *[(f".on.{m}", l) for m, l in d.get("on", {}).items()],
                *[(f".variants.{v}", l) for v, l in d.get("variants", {}).items()]]
      for where, l in layers:
        if kind == "codes" and name in cfg.needs_of(l) and c != name:
          out.append(f"codes.{c}{where}.needs")
        if kind == "machines" and any(base_of(m) == name for m in l.get("machines", [])):
          out.append(f"codes.{c}{where}.machines")
      if kind == "machines":
        out += [f"codes.{c}.on.{m}" for m in d.get("on", {}) if base_of(m) == name]
    return out

  def without(self, cfg: Config, kind, name) -> tuple[Path, str | None]:
    """(the file the machine or code is in, its text without it; None: remove the file)."""
    f = cfg.origin[(kind, name)]
    if cfg.alone(kind, name):
      return f, None
    text = cfg.read(f)
    rest = entity_text(text, kind, name)[1]
    expect = tomllib.loads(text)
    del expect[kind][name]
    got = tomllib.loads(rest)
    norm = lambda d: {k: v for k, v in d.items() if v not in ({}, [])}  # noqa: E731
    if norm(got) != norm(expect):
      raise ValueError(f"{kind[:-1]} {name} cannot be taken out of {f} by itself (is it written as dotted keys or an "
                       "inline table?): move it into a file of its own by hand")
    return f, rest

  def save_entity(self, kind, name, form=None, raw=None, new_name=None, create=False, data=None, renames=None) -> dict:
    """Create or change a machine or code (kind: machines, codes), from the page's form or as TOML.
    It goes into a file of its own, <config dir>/<kind>/<name>.toml (taken out of a file it shares
    with others); the whole configuration is checked before anything is written. Renaming it (or
    variants of a code, environments of a machine: renames {old: new}; "": the machine without environments)
    moves its builds to the new name (rename_history)."""
    if kind not in ("machines", "codes"):
      raise NotFound(kind)
    with self.lock:
      cfg = self.config()
      if raw is not None:
        try:
          data = tomllib.loads(raw)
        except tomllib.TOMLDecodeError as e:
          raise ValueError(f"TOML: {e}") from None
        names = list(data.get(kind, {}))
        if set(data) != {kind} or len(names) != 1:
          raise ValueError(f"Expected the tables of one {kind[:-1]}: [{kind}.NAME], [{kind}.NAME.…]")
        new, text = names[0], raw.strip("\n") + "\n"
      else:
        new = (new_name or name or "").strip()
        if not re.fullmatch(r"[\w-]+", new):
          raise ValueError(f"Name {new!r}: use letters, digits, _ and -")
        text = entity_toml(kind, new, data if data is not None else from_form(kind, form or {}, new))
      if not re.fullmatch(r"[\w-]+", new):
        raise ValueError(f"Name {new!r}: use letters, digits, _ and -")
      if create and (kind, new) in cfg.origin:
        raise ValueError(f"There is a {kind[:-1]} {new} already")
      if not create and (kind, name) not in cfg.origin:
        raise NotFound(f"{kind[:-1]} {name}")
      if not create and new != name:
        if (kind, new) in cfg.origin:
          raise ValueError(f"There is a {kind[:-1]} {new} already")
        refs = self.references(cfg, kind, name)
        if refs:
          raise ValueError(f"{name} is named in {', '.join(refs)}: rename it there too (or change those first)")
      overrides, target = {}, cfg.dir / kind / f"{new}.toml"
      if not create:
        old, rest = self.without(cfg, kind, name)
        if rest is None and new == name:
          target = old  # (a file of its own already: it stays where it is)
        else:
          overrides[old] = rest
      if target.exists() and target not in overrides and not (not create and target == cfg.origin[(kind, name)]):
        raise ValueError(f"{target} exists already (and is not this {kind[:-1]}'s)")
      overrides[target] = text
      after = Config(cfg.path, overrides)
      self.check_renders(cfg, after)  # (raises if the configuration would not be valid)
      self.write_config(overrides, f"shipyard: {'add' if create else 'edit'} {kind[:-1]} {new}"
                        + (f" (was {name})" if not create and new != name else ""))
      moved = []
      if not create and new != name:
        moved.append(f"{name} → {new}: {self.rename_history(kind, name, new)} builds")
      if kind == "codes" and not create:
        was, now = cfg.variants(name), after.variants(new)
        for old_v, new_v in (renames or {}).items():
          if old_v in was and old_v not in now and new_v in now and new_v not in was:
            moved.append(f"variant {old_v} → {new_v}: {self.rename_history('variants', old_v, new_v, code=new)} builds")
      if kind == "machines" and not create:
        was = {env_of(t) or "" for t in cfg.target_names(name)} | ({""} if name in cfg.no_envs else set())  # ("": its builds without one)
        now = {env_of(t) or "" for t in after.target_names(new)}
        for old_e, new_e in (renames or {}).items():
          if old_e in was and old_e not in now and new_e in now and new_e not in was:
            a, b = new + (f"%{old_e}" if old_e else ""), new + (f"%{new_e}" if new_e else "")
            n = self.rename_history("machines", a, b)
            if n:
              moved.append(f"{'environment ' + old_e if old_e else 'builds without environment'} → {new_e or '(none)'}: {n} builds")
      return {"name": new, "file": str(target), "moved": moved}

  def rename_history(self, kind, old, new, code=None) -> int:
    """The builds (and environment checks) of a renamed machine, code or variant (of code) go to the
    new name. A machine's builds stay as they were (the same directories there); those of a code or
    variant are in directories of the old name: renamed_from says so (stale until built again).
    Returns the number of builds moved."""
    col = {"machines": "machine", "codes": "code", "variants": "variant"}[kind]
    where, args = f"{col}=?", [old]
    if kind == "variants":
      where, args = "code=? AND variant=?", [code, old]
    if kind == "machines":
      return self.rename_machine(old, new)
    with self.lock:
      n = self.one(f"SELECT COUNT(*) AS n FROM builds WHERE {where}", args)["n"]
      mark = "" if kind == "machines" else ", renamed_from=COALESCE(renamed_from, code || ':' || variant)"
      self.x(f"UPDATE builds SET {col}=?{mark} WHERE {where}", [new, *args])
      self.x("UPDATE builds SET renamed_from=NULL WHERE renamed_from = code || ':' || variant")  # (renamed back)
      self.x(f"DELETE FROM checks WHERE {where}", [*args[:-1], new])  # (an older check of the new name)
      self.x(f"UPDATE checks SET {col}=? WHERE {where}", [new, *args])
      if kind == "codes":  # what other builds were built against
        for b in self.q("SELECT id, deps FROM builds WHERE deps LIKE ?", (f'%"{old}"%',)):
          deps = json.loads(b["deps"] or "{}")
          if old in deps:
            deps[new] = deps.pop(old)
            self.x("UPDATE builds SET deps=? WHERE id=?", (json.dumps(deps), b["id"]))
    log.info(f"{kind[:-1]} {old} renamed to {new}" + (f" (of {code})" if code else "") + f": {n} builds moved")
    return n

  def rename_machine(self, old, new) -> int:
    """A machine renamed (its environments go along: old%E is new%E), or a target moved: M to M%E (a machine
    that now has environments), M%E to M%F, ... A target that changes its environment builds in other
    directories: its builds are stale until built again (renamed_from says where they were built)."""
    moves = {}
    for t in {r["machine"] for r in self.q("SELECT DISTINCT machine FROM builds")} | \
             {r["machine"] for r in self.q("SELECT DISTINCT machine FROM checks")}:
      if "%" in old or "%" in new:
        if t == old:
          moves[t] = new
      elif base_of(t) == old:  # (the machine: and its environments)
        moves[t] = new + t[len(old):]
    n = 0
    with self.lock:
      for a, b in moves.items():
        n += self.one("SELECT COUNT(*) AS n FROM builds WHERE machine=?", (a,))["n"]
        mark = (", renamed_from=COALESCE(renamed_from, code || ':' || variant || '@' || machine)"
                if env_of(a) != env_of(b) else "")
        self.x(f"UPDATE builds SET machine=?{mark} WHERE machine=?", (b, a))
        self.x("UPDATE builds SET renamed_from=NULL WHERE renamed_from = code || ':' || variant || '@' || machine")  # (back)
        self.x("DELETE FROM checks WHERE machine=?", (b,))
        self.x("UPDATE checks SET machine=? WHERE machine=?", (b, a))
    log.info(f"machine {old} renamed to {new}: {n} builds moved")
    return n

  # directories on a machine of codes and variants it no longer builds
  def orphans(self, name) -> list[dict]:
    """What is left on machine name of codes and variants no longer built there (renamed, removed, no longer
    on it, or in an environment it no longer has): [{code, dir, variant, env, whole, paths, kb}]; whole: the
    code is not built there at all (its repository goes too, and its directories in every environment)."""
    cfg, m = self.config(), self.machine(name)
    root = self.root(m)
    keep = {(variant_dir(env_of(t) or ""), c, variant_dir(v)) for c in cfg.codes for v in cfg.variants(c)
            for t in cfg.machines_of(c, v) if base_of(t) == name}
    codes = {c for _, c, _ in keep}
    out = m.sh(f"""cd {shlex.quote(root)} 2>/dev/null || exit 0
for d in src/*/* build/*/* install/*/* envs/*/src/*/* envs/*/build/*/* envs/*/install/*/*; do [ -d "$d" ] && echo "dir $d"; done
for r in repos/*.git; do [ -d "$r" ] && echo "repo $r" && git --git-dir="$r" for-each-ref --format="ref $r %(refname)" refs/shipyard/; done
true""", timeout=60).decode("utf-8", "replace")
    found: dict = {}  # (env or "", code, dir; None: the whole code) -> paths
    name_ok, dir_ok = re.compile(r"[\w-]+").fullmatch, re.compile(r"[\w.+=-]+").fullmatch
    for line in out.splitlines():
      what, _, rest = line.partition(" ")
      if what == "dir":
        parts = rest.split("/")
        e, (_, c, d) = (parts[1], parts[2:5]) if parts[0] == "envs" and len(parts) == 5 else ("", (parts + ["", ""])[:3])
        if name_ok(c) and dir_ok(d) and (e == "" or dir_ok(e)) and (e, c, d) not in keep:
          found.setdefault(("", c, None) if c not in codes else (e, c, d), []).append(rest)
      elif what == "repo":
        c = rest[len("repos/"):-len(".git")]
        if name_ok(c) and c not in codes:
          found.setdefault(("", c, None), []).append(rest)
      elif what == "ref":  # (a variant only pushed so far)
        repo, ref = rest.split(" ", 1)
        c, (d, _, e) = repo[len("repos/"):-len(".git")], ref[len("refs/shipyard/"):].partition("%")
        if name_ok(c) and dir_ok(d) and c in codes and (e, c, d) not in keep:
          found.setdefault((e, c, d), [])
    items = [{"code": c, "dir": d, "env": dir_name(e) or None, "variant": dir_name(d) if d else None, "whole": d is None,
              "paths": sorted(ps)}
             for (e, c, d), ps in sorted(found.items(), key=lambda kv: (kv[0][1], kv[0][0], kv[0][2] or ""))]
    paths = [p for i in items for p in i["paths"]]
    sizes = {}
    if paths:
      du = m.sh(f"cd {shlex.quote(root)} && du -sk -- {' '.join(shlex.quote(p) for p in paths)} 2>/dev/null; true",
                timeout=300).decode("utf-8", "replace")
      for line in du.splitlines():
        kb, _, p = line.partition("\t")
        if kb.isdigit():
          sizes[p] = int(kb)
    for i in items:
      i["kb"] = sum(sizes.get(p, 0) for p in i["paths"])
      target = name + (f"%{i['env']}" if i["env"] else "")
      if i["whole"]:  # (its builds: under its name, or renamed since)
        sql, args = ("(machine=? OR substr(machine, 1, ?)=?) AND (code=? OR renamed_from LIKE ?)",
                     (name, len(name) + 1, name + "%", i["code"], i["code"] + ":%"))
      else:
        sql, args = ("((machine=? AND ((code=? AND variant=?) OR renamed_from=?)) OR renamed_from=?)",
                     (target, i["code"], i["variant"], f"{i['code']}:{i['variant']}", f"{i['code']}:{i['variant']}@{target}"))
      last = self.q(f"SELECT id, finished, state FROM builds WHERE {sql} ORDER BY id DESC LIMIT 1", args)
      i["last"] = dict(last[0]) if last else None
    return items

  def prune(self, name, chosen: list[dict] | None = None) -> list[dict]:
    """Removes on machine name what orphans finds (chosen: [{code, dir}] of those; None: all), not while a
    build runs there. Returns what was removed."""
    with self.lock:
      if any(base_of(r["machine"]) == name for r in
             self.q(f"SELECT machine FROM builds WHERE state IN ({','.join('?' * len(ACTIVE))})", ACTIVE)):
        raise ValueError(f"Builds are queued or running on {name}: clean up when they are done")
    items = self.orphans(name)
    if chosen is not None:
      want = {(c.get("code"), c.get("dir"), c.get("env")) for c in chosen}
      items = [i for i in items if (i["code"], i["dir"], i["env"]) in want]
    if not items:
      return []
    m, root = self.machine(name), self.root(self.machine(name))
    lines = [f"cd {shlex.quote(root)} || exit 1"]
    for i in items:
      c = shlex.quote(i["code"])
      if i["whole"]:
        lines.append(f"rm -rf src/{c} build/{c} install/{c} repos/{c}.git envs/*/src/{c} envs/*/build/{c} envs/*/install/{c}")
      else:
        d, e = shlex.quote(i["dir"]), i["env"]
        p, ref = (f"envs/{shlex.quote(variant_dir(e))}/", f"{d}%{shlex.quote(variant_dir(e))}") if e else ("", d)
        lines += [f"[ -d repos/{c}.git ] && git --git-dir=repos/{c}.git worktree remove --force {p}src/{c}/{d} 2>/dev/null",
                  f"rm -rf {p}src/{c}/{d} {p}build/{c}/{d} {p}install/{c}/{d}",
                  f"[ -d repos/{c}.git ] && {{ git --git-dir=repos/{c}.git update-ref -d refs/shipyard/{ref} 2>/dev/null; "
                  f"git --git-dir=repos/{c}.git worktree prune; }}",
                  f"rmdir {p}src/{c} {p}build/{c} {p}install/{c} 2>/dev/null"]
    lines.append("rmdir envs/*/src envs/*/build envs/*/install envs/* envs 2>/dev/null")  # (an environment left empty)
    m.sh("\n".join(lines) + "\ntrue\n", timeout=600)
    log.info(f"pruned on {name}: " + ", ".join(f"{i['code']}" + (f":{i['variant']}" if i["dir"] else "")
                                               + (f" ({i['env']})" if i["env"] else "") for i in items))
    return items

  def render_errors(self, cfg: Config) -> dict:
    """{(code, machine, variant): error} of the builds of a configuration that do not resolve."""
    keep, out = self._config, {}
    self._config = cfg  # (render reads the configuration from here; under self.lock)
    try:
      for code in cfg.codes:
        for v in cfg.variants(code):
          for m in cfg.machines_of(code, v):
            try:
              self.render(code, m, v)
            except ValueError as e:
              out[(code, m, v)] = str(e)
    finally:
      self._config = keep
    return out

  def check_renders(self, old: Config, new: Config):
    """Refuses a change that makes a build fail to resolve (placeholders, layers) that did before."""
    before, after = self.render_errors(old), self.render_errors(new)
    worse = [e for k, e in after.items() if before.get(k) != e]
    if worse:
      raise ValueError(worse[0] + (f" (and {len(worse) - 1} more)" if len(worse) > 1 else ""))

  def build_type_layer(self, cfg: Config, code, machine, variant) -> str:
    """Where the build type of code@machine:variant comes from: variant, machine or code (the most
    specific layer that sets it; code if none does)."""
    c = cfg.codes[code]
    v = c.get("variants", {}).get(variant, {}) if variant != "default" else {}
    on = c.get("on", {}).get(machine, {})
    by = [(f"by:{var}:{key}", layer) for var, _, key, layer in reversed(cfg.by_layers(code, machine))]
    for name, layer in (("variant", v), ("machine", on), *by, ("code", c)):
      if "build_type" in layer or "build_type" in layer.get("vars", {}):
        return name
    return "code"

  def build_types(self, code, machine, variant) -> dict:
    """What the page offers to choose from: the project's own build types and cmake's, the one set and where."""
    cfg = self.config()
    cfg.check_cell(code, machine, variant)
    r = self.render(code, machine, variant)
    snap = self.snapshot(code, variant)
    rev = snap.get("sha") if snap.get("checked_out") is False else None
    return {"project": project_build_types(cfg.codes[code]["path"], rev), "standard": STANDARD_BUILD_TYPES,
            "set": r["build_type"], "detected": r["build_type_detected"],
            "scope": self.build_type_layer(cfg, code, machine, variant), "unused": r["build_type_unused"],
            "by": [{"scope": f"by:{var}:{key}", "label": f"{var} = {key}" + ("" if key != BY_DEFAULT else " (default)")}
                   for var, _, key, _ in cfg.by_layers(code, machine)],
            "variants": variant != "default"}

  def set_build_type(self, code, machine, variant, value, scope=None) -> dict:
    """Set (or with an empty value, remove) the build type of a code: for all machines (scope code), only
    on this machine (machine) or for the variant (variant); by default where it is set now. Only that
    line of its TOML changes (comments stay) when it can; else the code is written anew."""
    value = (value or "").strip()
    if value and not re.fullmatch(r"[\w.+-]+", value):
      raise ValueError(f"Build type {value!r}: letters, digits, _ . + and - only")
    with self.lock:
      cfg = self.config()
      cfg.check_cell(code, machine, variant)
      scope = scope or self.build_type_layer(cfg, code, machine, variant)
      if scope == "variant" and variant == "default":
        raise ValueError("The default variant has no layer of its own: choose code or machine")
      path = {"code": ["codes", code], "machine": ["codes", code, "on", machine],
              "variant": ["codes", code, "variants", variant]}.get(scope)
      if scope.startswith("by:") and scope.count(":") == 2:  # by:VAR:VALUE, of the tables this machine uses
        _, var, key = scope.split(":")
        if (var, key) not in [(v, k) for v, _, k, _ in cfg.by_layers(code, machine)]:
          raise ValueError(f"{machine} does not use codes.{code}.by.{var}.{key}")
        path = ["codes", code, "by", var, key]
      if not path:
        raise ValueError(f"scope must be code, machine, variant or by:VAR:VALUE, not {scope!r}")
      data = json.loads(json.dumps(cfg.codes[code]))
      layer = data
      for k in path[2:]:
        layer = layer.setdefault(k, {})
      legacy = "build_type" in layer.get("vars", {})
      if legacy:
        del layer["vars"]["build_type"]
        if not layer["vars"]:
          del layer["vars"]
      if value:
        layer["build_type"] = value
      else:
        layer.pop("build_type", None)
      if scope == "machine" and not data["on"][machine]:
        del data["on"][machine]
        if not data["on"]:
          del data["on"]
      f = cfg.origin[("codes", code)]
      text = cfg.read(f) if cfg.alone("codes", code) else entity_text(cfg.read(f), "codes", code)[0]
      new_text = None if legacy else set_toml_key(text, path, "build_type", value)
      try:
        ok = new_text is not None and tomllib.loads(new_text) == {"codes": {code: data}}
      except tomllib.TOMLDecodeError:
        ok = False
      r = self.save_entity("codes", code, raw=new_text) if ok else self.save_entity("codes", code, data=data)
      return dict(r, scope=scope, value=value or None, kept_comments=ok)

  def delete_entity(self, kind, name) -> dict:
    if kind not in ("machines", "codes"):
      raise NotFound(kind)
    with self.lock:
      cfg = self.config()
      if (kind, name) not in cfg.origin:
        raise NotFound(f"{kind[:-1]} {name}")
      refs = self.references(cfg, kind, name)
      if refs:
        raise ValueError(f"{name} is named in {', '.join(refs)}: change those first")
      f, rest = self.without(cfg, kind, name)
      Config(cfg.path, {f: rest})
      self.write_config({f: rest}, f"shipyard: remove {kind[:-1]} {name}")
      return {"file": str(f)}

  def write_config(self, files: dict, message: str):
    for f, text in files.items():
      f = Path(f)
      if text is None:
        f.unlink(missing_ok=True)
        continue
      f.parent.mkdir(parents=True, exist_ok=True)
      tmp = f.with_name(f".{f.name}.tmp")
      tmp.write_text(text)
      tmp.replace(f)
    self.commit_note = None
    top = self.config_git() if self.setting("commit_config") == "1" else None
    if top:
      try:
        paths = [str(Path(f).resolve().relative_to(top)) for f in files]
        git("add", "-A", "--", *paths, cwd=top)
        if git("diff", "--cached", "--name-only", "--", *paths, cwd=top):
          git("commit", "-q", "-m", message, "--", *paths, cwd=top)
      except Exception as e:
        self.commit_note = f"Saved, but committing failed: {e}"
    self._config = None
    self.snapshots.clear()
    self.changed()

  def set_commit(self, on: bool):
    if on and self.config_git() is None:
      raise ValueError(f"{self.config_path.parent} is not in a git repository (git init it first)")
    self.set_setting("commit_config", "1" if on else "0")

  def test_machine(self, name) -> str:
    """Whether shipyard can work there: ssh, the root, git, and the environment (with its wrapper)."""
    cfg = self.config()
    m = self.machine(name)
    root = m.resolve_root()
    self.set_setting(f"root:{m.name}:{m.root_expr}", root)
    targets = cfg.target_names(m.name)  # (each environment of it: loaded, and what it has)
    blocks = []
    for t in targets:
      mc = cfg.targets[t]
      values = {**{k: text_of(v) for k, v in mc.get("vars", {}).items()}, "root": root, "machine": m.name, "env": env_of(t) or ""}
      lists = {k: elements_of(v) for k, v in mc.get("vars", {}).items()}
      env = PLACEHOLDER.sub(lambda x: values.get(x[1], x[0]), expand_patterns("\n".join(as_lines(mc.get("env"))), lists, t))
      wrapper = text_of(mc.get("wrapper", ""))
      blocks.append(("" if not env_of(t) else f'echo; echo "--- environment {env_of(t)}"\n') + f'''d=$(mktemp -d)
cat > "$d/env.sh" <<'{EOF}'
{env}
{EOF}
cat > "$d/fp.sh" <<'{EOF}'
source "$1" > /dev/null 2>&1 || echo "env: loading failed (exit code $?)"
{FINGERPRINT}{EOF}
{wrapper} bash -l "$d/fp.sh" "$d/env.sh" 2>&1 < /dev/null | grep -v '^env '
rm -rf "$d"
''')
    out = m.sh(f'''echo "root: {root}"
echo "git: $(git --version 2>&1)"
''' + "".join(blocks), timeout=180 * len(blocks)).decode("utf-8", "replace").strip()
    # the environment variables the codes built here require (with the environment of each)
    parts, lines = [], []
    for code in cfg.codes:
      for v, t in [(v, t) for v in cfg.variants(code) for t in cfg.machines_of(code, v) if t in targets]:
        at = f"@{t}" if env_of(t) else ""
        try:
          r = self.render(code, t, v, root)
        except ValueError as e:
          lines.append(f"{code}{at}:{v}: {e}")
          continue
        if r["requires_env"]:
          parts.append((f"{code}{at}:{v}", f'''d=$(mktemp -d)
cat > "$d/env.sh" <<'{EOF}'
{r["env_sh"]}{EOF}
cat > "$d/fp.sh" <<'{EOF}'
{fingerprint_sh(r["requires_env"])}{EOF}
echo "{MARK} {code}{at}:{v}"
{r["wrapper"]} bash -l "$d/fp.sh" "$d/env.sh" 2> /dev/null < /dev/null | grep -E '^(required|missing) '
rm -rf "$d"
'''))
    if parts:
      res = m.sh("\n".join(p for _, p in parts), timeout=60 + 60 * len(parts)).decode("utf-8", "replace")
      for chunk in res.split(MARK + " ")[1:]:
        what, _, body = chunk.partition("\n")
        missing = [l.split()[1] for l in body.splitlines() if l.startswith("missing ")]
        lines.append(f"{what}: " + (f"NOT SET: {', '.join(missing)}" if missing else "required variables set"))
        lines += ["  " + l.split(" ", 1)[1] for l in body.splitlines() if l.startswith("required ")]
    if not targets:
      out += f"\n\n{m.name} has no environment yet: nothing is built there until it has one (with the env lines that load it)"
    return out + ("\n\nrequires_env of the codes built here:\n" + "\n".join(lines) if lines else "")

  def machine(self, name) -> Machine:
    """The machine (ssh, root, max_builds) of a machine or target (M%E: M)."""
    cfg = self.config()
    base = base_of(name)
    if base not in cfg.machines or (name != base and name not in cfg.targets):
      raise ValueError(f"No machine {name!r}")
    return Machine(self, base, cfg.machines[base], self.setting(f"disconnected:{base}") == "1")

  def contact_ok(self, name):
    c = self.contact.setdefault(name, {})
    if c.get("error"):
      self.conn_cache = (0.0, {})
      self.changed()
    c["ok_at"] = time.time()
    c.pop("error", None)

  def contact_failed(self, name, error):
    self.contact.setdefault(name, {}).update(error=error, error_at=time.time())
    self.conn_cache = (0.0, {})
    self.changed()

  def root(self, m: Machine, resolve=True) -> str | None:
    """The root directory on the machine (asked once, then remembered for its root setting)."""
    key = f"root:{m.name}:{m.root_expr}"
    r = self.setting(key)
    if r is None and resolve:
      r = m.resolve_root()
      self.set_setting(key, r)
    return r

  # rendering a build
  def render(self, code, machine, variant, root=None, build_id=None) -> dict:
    """env.sh, build.sh, wrapper, paths and needs of a build, resolved (root: on the machine)."""
    cfg = self.config()
    cfg.check_cell(code, machine, variant)
    mc = cfg.targets[machine]
    root = root or self.root(self.machine(machine), resolve=False) or self.machine(machine).root_expr
    top = f"{root}/envs/{variant_dir(env_of(machine))}" if env_of(machine) else root  # (each environment: directories of its own)

    def paths(c, v):
      d = variant_dir(v)
      return {"src": f"{top}/src/{c}/{d}", "build": f"{top}/build/{c}/{d}", "prefix": f"{top}/install/{c}/{d}"}
    values = {"machine": base_of(machine), "env": env_of(machine) or "", "code": code, "variant": variant, "root": root,
              "jobs": text_of(mc.get("jobs", "$(nproc)")), **paths(code, variant)}
    needs = cfg.needs(code, machine, variant)
    order, seen = [], set()

    def walk(c, v, stack):  # the codes it needs, all levels, the ones needed first
      for d, dv in cfg.needs(c, machine, v).items():
        if (d, dv) in stack:
          raise ValueError(f"{code}: circular needs ({' -> '.join(x for x, _ in stack)} -> {d})")
        if (d, dv) not in seen:
          seen.add((d, dv))
          walk(d, dv, stack + [(d, dv)])
          order.append((d, dv))
    walk(code, variant, [(code, variant)])
    for d, dv in reversed(order):  # every code below it (their env lines may name the codes they need)
      for k, val in {**paths(d, dv), "variant": dv}.items():
        values[f"{d}.{k}"] = val
    layers = [mc] + cfg.layers(code, machine, variant)
    raw = {}
    for layer in layers:
      raw.update({k: text_of(v) for k, v in layer.get("vars", {}).items()})
    # build_type (the most specific layer that sets it; formerly a var of that name): {build_type},
    # and {cmake_build_type}, -DCMAKE_BUILD_TYPE=... or nothing
    build_type = None
    for layer in layers:  # (the most specific layer wins, whichever way it sets it)
      lv = layer.get("vars", {})
      if "build_type" in layer and "build_type" in lv:
        raise ValueError(f"{code}: build_type is set, and also as vars.build_type in the same table: keep build_type")
      if "build_type" in lv:
        build_type = text_of(lv["build_type"])
      if "build_type" in layer and layer is not mc:
        build_type = layer["build_type"]
    raw.pop("build_type", None)
    lists = {}  # (for {name|pattern}: the elements of each var, the most specific layer's)
    for layer in layers:
      lists.update({k: elements_of(v) for k, v in layer.get("vars", {}).items()})
    values["build_type"] = build_type or ""
    values["cmake_build_type"] = f"-DCMAKE_BUILD_TYPE={shlex.quote(build_type)}" if build_type else ""
    for k in raw:
      if k in values:
        raise ValueError(f"{code}: vars.{k} would hide the built-in {{{k}}}")
    for _ in range(5):  # vars may use other placeholders (also other vars)
      raw = {k: PLACEHOLDER.sub(lambda m: {**values, **raw}.get(m[1], m[0]), expand_patterns(v, lists, f"{code} vars.{k}"))
             for k, v in raw.items()}
    values.update(raw)
    where = f"{code}@{machine}:{variant}"
    requires = list(dict.fromkeys(v for layer in layers[1:] for v in layer.get("requires_env", [])))  # (they add up)
    build, configure, wrapper = None, None, ""
    install = test = test_wrapper = None
    test_on_build = False
    for layer in layers:
      build = layer.get("build", build) if layer is not mc else None
      configure = layer.get("configure", configure) if layer is not mc else None
      wrapper = text_of(layer.get("wrapper", wrapper))
      if layer is not mc:
        install, test = layer.get("install", install), layer.get("test", test)
        test_wrapper = layer.get("test_wrapper", test_wrapper)
        test_on_build = layer.get("test_on_build", test_on_build)
    if not build:
      raise ValueError(f"{where}: no build command (codes.{code}.build)")
    env_lines = as_lines(mc.get("env"))
    for d, dv in order:  # the environment of the codes it is built against, too
      for layer in cfg.layers(d, machine, dv):
        env_lines += as_lines(layer.get("env"))
    for layer in layers[1:]:
      env_lines += as_lines(layer.get("env"))
    env_lines = list(dict.fromkeys(env_lines))  # the same line once
    env_body = substitute("\n".join(env_lines), values, f"{where} env", lists)
    templates = str(build) + str(configure or "") + str(install or "") + str(test or "") + "".join(text_of(v) for layer in layers for v in layer.get("vars", {}).values())
    uses_build_type = "{build_type}" in templates or "{cmake_build_type}" in templates
    build_body = substitute(str(build).strip("\n"), values, f"{where} build", lists)
    configure_body = substitute(str(configure or "").strip("\n"), values, f"{where} configure", lists)
    install_body = substitute(str(install or "").strip("\n"), values, f"{where} install", lists)
    test_body = substitute(str(test or "").strip("\n"), values, f"{where} test", lists)
    test_wrapper = substitute(str(test_wrapper or ""), values, f"{where} test_wrapper", lists).strip()
    wrapper = substitute(wrapper, values, f"{where} wrapper", lists).strip()
    label = f"{where}" + (f" (build {build_id})" if build_id else "")
    env_sh = (f"# shipyard: environment of {label}\n# source it to use or rebuild the build by hand"
              + (f"; run inside: {wrapper}" if wrapper else "") + f"\n{env_body}\n"
              f"export SHIPYARD_SRC={shlex.quote(values['src'])} SHIPYARD_BUILD={shlex.quote(values['build'])} "
              f"SHIPYARD_PREFIX={shlex.quote(values['prefix'])}\n")
    def script(what, body):
      return (f"#!/bin/bash\n# shipyard: {what} of {label}" + (f"; run inside: {wrapper}" if wrapper else "") +
              f"\nsource {shlex.quote(values['build'] + '/env.sh')}\nset -eo pipefail\n"
              f"cd {shlex.quote(values['src'])}\n{body}\n")
    build_sh = script("build", build_body)
    configure_sh = script("configure step", configure_body) if configure_body.strip() else None
    install_sh = script("install step", install_body) if install_body.strip() else None
    test_sh = script("tests", test_body) if test_body.strip() else None
    return {"env_sh": env_sh, "build_sh": build_sh, "configure_sh": configure_sh, "wrapper": wrapper, "needs": needs,
            "values": values, "requires_env": requires, "build_type": build_type or None,
            "layers": cfg.layer_names(code, machine, variant),
            "build_type_detected": detect_build_type(configure_body, build_body),
            # build_type is set but no command uses it ({build_type}, {cmake_build_type}, or the same value literally)
            "build_type_unused": bool(build_type) and not uses_build_type
                                 and detect_build_type(configure_body, build_body) != build_type,
            # (without a configure step as before, so that existing builds stay up to date)
            "install_sh": install_sh, "test_sh": test_sh, "test_wrapper": test_wrapper, "test_on_build": bool(test_on_build),
            # (without a configure or install step as before, so that existing builds stay up to date; tests change nothing)
            "recipe": recipe_hash(env_body, (configure_body + "\0" if configure_sh else "") + build_body
                                  + ("\0install\0" + install_body if install_sh else ""), wrapper),
            "configure_key": recipe_hash(env_body, configure_body, wrapper) if configure_sh else None}

  # what is built where
  def source_of(self, code, variant="default", cfg=None) -> tuple[str | None, bool]:
    """What a variant of a code is built from: (branch, tag or commit, None) and whether the current state of
    the clone with untracked files (current = true); the variant's setting, else the code's. Neither: what
    is checked out, with the uncommitted changes of tracked files."""
    c = (cfg or self.config()).codes[code]
    for layer in (c.get("variants", {}).get(variant, {}), c):
      if layer.get("current") or (layer is c and layer.get("untracked")):
        return None, True
      if str(layer.get("branch") or "").strip():
        return layer["branch"].strip(), False
    return None, False

  def snapshot(self, code, variant="default", fresh=False) -> dict:
    """{sha, base, branch, dirty, subject} of what is built of the code's variant now (from its local clone), or {error}."""
    c, source = self.config().codes[code], self.source_of(code, variant)
    t, snap = self.snapshots.get((code, source), (0, None))
    if fresh or time.time() - t > SNAPSHOT_TTL:
      try:
        snap = snapshot(c["path"], source[1], source[0])
      except Exception as e:
        snap = {"error": str(e)}
      self.snapshots[(code, source)] = (time.time(), snap)
    return snap

  # the remote of a code's variant, and what is only local
  def remote_info(self, code, variant="default", detail=False) -> dict:
    """The clone's side (local_state, cached a few seconds) with the last look at the remote: remote_sha,
    checked, error (and need, missing, login: gh or glab); behind (commits on the remote not in what is built
    from, if the clone has them; else moved), ahead (not on the remote). detail: the commits and files too."""
    cfg = self.config()
    branch, current = self.source_of(code, variant, cfg)
    root = Path(cfg.codes[code]["path"]).expanduser()
    key = (str(root), branch, current)
    t, st = self.locals.get(key, (0, None))
    if st is None or time.time() - t > LOCAL_TTL:
      try:
        st = local_state(root, remote_source(root, branch, current)) if (root / ".git").exists() else {"kind": "none", "why": "not a git clone"}
      except Exception as e:
        st = {"kind": "none", "why": str(e)}
      self.locals[key] = (time.time(), st)
    out = {k: v for k, v in st.items() if k not in ("changed", "untracked")}
    out.update(changed=len(st.get("changed", [])), untracked=len(st.get("untracked", [])),
               builds_changes="all" if current else "tracked" if not branch else "none")
    if st.get("remote") and st.get("ref"):
      rows = self.q("SELECT * FROM remote_checks WHERE path=? AND remote=? AND ref=?", (str(root), st["remote"], st["ref"]))
      if rows:
        r = json.loads(rows[0]["data"])
        out.update(checked=rows[0]["at"], remote_sha=r.get("sha"), absent=bool(not r.get("error") and not r.get("sha")),
                   **{k: r[k] for k in ("error", "need", "missing", "login", "via", "host") if k in r})
    tip, rs = st.get("tip"), out.get("remote_sha")
    if tip and rs:
      ck = (str(root), tip, rs)
      if ck not in self.compared:
        have = git_ok(root, "cat-file", "-e", rs + "^{commit}") is not None
        self.compared[ck] = {"in_clone": have, "behind": int(git_ok(root, "rev-list", "--count", f"{tip}..{rs}") or 0) if have else None,
                             "ahead": int(git_ok(root, "rev-list", "--count", f"{rs}..{tip}") or 0) if have else None}
      cmp_ = self.compared[ck]
      out["in_clone"] = cmp_["in_clone"]
      if cmp_["in_clone"]:
        out["behind"] = cmp_["behind"]
        if st.get("local"):
          out["ahead"] = cmp_["ahead"]  # (against the remote as it is now)
      else:
        out["moved"] = rs != tip
    if detail:
      if tip and rs and out.get("in_clone") and out.get("behind"):
        out["on_remote"] = commits_between(root, tip, rs)
      base = rs if out.get("in_clone") else st.get("tracking_sha")
      if st.get("local") and tip and out.get("ahead"):
        out["not_pushed"] = commits_between(root, base, tip) if base else commits_between(root, None, tip, n=out["ahead"])
      out["changed_files"], out["untracked_files"] = st.get("changed", [])[:40], st.get("untracked", [])[:40]
    return out

  def remote_behind(self, code, variant, built) -> bool | None:
    """Whether the remote's branch has commits a build does not (None: not known)."""
    if not built or not (built.get("base") or built.get("sha")):
      return None
    info = self.remote_info(code, variant)
    rs = info.get("remote_sha")
    if not rs or info.get("kind") != "branch":
      return None
    base = built.get("base") or built["sha"]
    if rs == base:
      return False
    root = Path(self.config().codes[code]["path"]).expanduser()
    ck = (str(root), "ancestor", rs, base)
    if ck not in self.compared:
      have = git_ok(root, "cat-file", "-e", rs + "^{commit}") is not None
      self.compared[ck] = not have or git_run(root, "merge-base", "--is-ancestor", rs, base)[0] != 0
    return self.compared[ck]

  def check_remotes(self, codes=None) -> list[dict]:
    """Ask the remotes (git ls-remote: changes nothing) for the branches and tags the codes' variants build
    from, each once; kept in remote_checks. [{code, variant, ref, ...result}]."""
    from concurrent.futures import ThreadPoolExecutor
    cfg = self.config()
    jobs, names = {}, defaultdict(list)
    for code in codes or cfg.codes:
      if code not in cfg.codes:
        raise ValueError(f"No code {code!r}")
      root = Path(cfg.codes[code]["path"]).expanduser()
      for v in cfg.variants(code):
        branch, current = self.source_of(code, v, cfg)
        try:
          src = remote_source(root, branch, current)
        except Exception:
          continue
        if src["kind"] in ("branch", "tag") and src.get("remote"):
          k = (str(root), src["remote"], src["ref"])
          jobs[k] = (root, src)
          names[k].append(code + ("" if v == "default" else f":{v}"))
    with ThreadPoolExecutor(8) as ex:
      results = list(ex.map(lambda kv: (kv[0], ls_remote(kv[1][0], kv[1][1], cfg.forges)), jobs.items()))
    now = time.time()
    for k, r in results:
      self.x("INSERT OR REPLACE INTO remote_checks (path, remote, ref, at, data) VALUES (?, ?, ?, ?, ?)", (*k, now, json.dumps(r)))
    self.locals.clear()
    self.changed()
    return [{"codes": names[k], "remote": k[1], "ref": k[2], **r} for k, r in results]

  def fetch_remote(self, code, variant="default") -> dict:
    """git fetch of the branch a variant builds from, into the clone's remote-tracking ref (nothing else:
    no pull, no merge), then a look at the remote."""
    cfg = self.config()
    root = Path(cfg.codes[code]["path"]).expanduser()
    src = remote_source(root, *self.source_of(code, variant, cfg))
    if src["kind"] != "branch":
      raise ValueError(f"{code}:{variant} builds {'a tag' if src['kind'] == 'tag' else 'a fixed commit' if src['kind'] == 'pinned' else 'nothing on a remote'}: nothing to fetch")
    _, info = remote_call(root, src["remote"], ["fetch", "--no-tags", src["remote"],
                                                f"+refs/heads/{src['ref']}:refs/remotes/{src['remote']}/{src['ref']}"], cfg.forges, timeout=600)
    if info.get("error"):
      raise ValueError(info["error"])
    self.snapshots.clear()  # (a variant built from origin/BRANCH: that moved)
    self.check_remotes([code])
    return self.remote_info(code, variant, detail=True)

  def last(self, code, machine, variant, states=None, kind="build") -> dict | None:
    """The latest job of code@machine:variant of kind (a kind, several, or None: any but test runs), in one of states."""
    kinds = JOB_KINDS if kind is None else (kind,) if isinstance(kind, str) else tuple(kind)
    sql = f"SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND COALESCE(kind, 'build') IN ({','.join('?' * len(kinds))})"
    args = [code, machine, variant, *kinds]
    if states:
      sql += f" AND state IN ({','.join('?' * len(states))})"
      args += list(states)
    rows = self.q(sql + " ORDER BY id DESC LIMIT 1", args)
    return rows[0] if rows else None

  def built(self, code, machine, variant) -> dict | None:
    """The job whose build is in the build directory: the latest successful one that compiled (an update or a
    Build), unless a Clean came after it."""
    b = self.last(code, machine, variant, ("done",), BUILT)
    c = self.last(code, machine, variant, ("done",), "clean")
    return None if not b or (c and c["id"] > b["id"]) else b

  def installed(self, code, machine, variant) -> dict | None:
    """The latest job that installed into the prefix (an update with an install step, or an Install)."""
    rows = self.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state='done' AND "
                  "(kind='install' OR (COALESCE(kind, 'build')='build' AND install_sh IS NOT NULL)) ORDER BY id DESC LIMIT 1",
                  (code, machine, variant))
    return rows[0] if rows else None

  def output(self, code, machine, variant) -> dict | None:
    """What the codes built against this one use: what is installed (a Clean leaves the prefix), or for a code
    without an install step, what is built."""
    try:
      install = bool(self.render(code, machine, variant)["install_sh"])
    except Exception:
      install = False
    return self.installed(code, machine, variant) if install else self.built(code, machine, variant)

  def configured_as(self, code, machine, variant) -> str | None:
    """The configure key the build directory was configured with, as the last job saw it ("": not configured,
    unfinished: the configure step did not finish), None if no job told."""
    rows = self.q("SELECT config_state FROM builds WHERE code=? AND machine=? AND variant=? AND config_state IS NOT NULL "
                  "ORDER BY id DESC LIMIT 1", (code, machine, variant))
    return rows[0]["config_state"] if rows else None

  def sections_of(self, b) -> dict | None:
    """The parts of a finished job's log (log_sections), worked out once; None while it runs or without a log."""
    if b["sections"]:
      return json.loads(b["sections"])
    f = self.logs / f"{b['id']}.log"
    if b["state"] in ACTIVE or not f.exists():
      return None
    sec = log_sections(f.read_bytes())
    self.x("UPDATE builds SET sections=? WHERE id=?", (json.dumps(sec), b["id"]))
    return sec

  def tests_of(self, build_id) -> dict | None:
    """The latest test result of a build (its own test step, or a test run of it), with the id of the run."""
    rows = self.q("SELECT id, tests, kind FROM builds WHERE (id=? OR tests_of=?) AND tests IS NOT NULL ORDER BY id DESC LIMIT 1",
                  (build_id, build_id))
    return dict(json.loads(rows[0]["tests"]), run=rows[0]["id"], kind=rows[0]["kind"] or "build") if rows else None

  def cell(self, code, machine, variant, memo=None) -> dict:
    """What is built of code:variant on machine, and why it is stale (reasons)."""
    memo = {} if memo is None else memo
    key = (code, machine, variant)
    if key in memo:
      return memo[key]
    memo[key] = {"state": "checking", "reasons": []}  # (a cycle: render reports it)
    ok, last = self.built(*key), self.last(*key, kind=None)
    for b in (ok, last):  # (builds from before warnings were counted: scanned once now)
      if b and b["warnings"] is None and b["state"] not in ACTIVE and self.diagnostics(b["id"]):
        b.update(self.one("SELECT * FROM builds WHERE id=?", (b["id"],)))
    active = self.q(f"SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state IN ({','.join('?' * len(ACTIVE))}) "
                    "ORDER BY id", (*key, *ACTIVE))
    out = {"code": code, "machine": machine, "variant": variant, "ok": brief(ok), "last": brief(last),
           "tests": self.tests_of(ok["id"]) if ok else None,
           "active": [dict(brief(b), progress=self.progress_of(b)) for b in active], "reasons": [], "error": None}
    try:
      r = self.render(*key)
    except Exception as e:
      r, out["error"] = None, str(e)
    snap = self.snapshot(code, variant)
    out["local"] = snap
    try:
      out["remote_behind"] = self.remote_behind(code, variant, ok)
    except Exception:
      out["remote_behind"] = None
    cfg_state = self.configured_as(*key)
    configured = (cfg_state not in ("", "unfinished")) if cfg_state is not None else bool(ok)
    if ok:
      if ok["renamed_from"]:  # (its paths differ: the recipe too)
        out["reasons"].append(f"renamed: built as {ok['renamed_from']}")
      if snap.get("sha") and snap["sha"] != ok["sha"]:
        out["reasons"].append("code changed")
      recipe_changed = bool(r and self.root(self.machine(machine), resolve=False) and r["recipe"] != ok["recipe"])
      if recipe_changed and not ok["renamed_from"]:
        out["reasons"].append("recipe changed")
      elif r and r["configure_sh"] and cfg_state and cfg_state != r["configure_key"] and not ok["renamed_from"]:
        out["reasons"].append("configure changed")  # (built without configuring again: Build)
      if r and r["install_sh"]:
        inst = self.installed(*key)
        if not inst or inst["id"] < ok["id"]:
          out["reasons"].append("not installed")
      built_against = json.loads(ok["deps"] or "{}")
      for d, dv in (r["needs"] if r else {}).items():
        dok = self.output(d, machine, dv)
        if not dok:
          out["reasons"].append(f"{d} not built")
        elif dok["id"] != built_against.get(d):
          out["reasons"].append(f"{d} rebuilt")
        elif self.cell(d, machine, dv, memo)["reasons"]:
          out["reasons"].append(f"{d} stale")
      chk = self.q("SELECT * FROM checks WHERE code=? AND machine=? AND variant=?", key)
      if chk and chk[0]["build"] == ok["id"] and chk[0]["diff"]:
        out["reasons"].append("environment changed")
      out["check"] = chk[0] if chk and chk[0]["build"] == ok["id"] else None
    chk = self.q("SELECT * FROM checks WHERE code=? AND machine=? AND variant=?", key)
    last_end = (last or {}).get("finished") or 0
    # variables it requires that the environment does not set: as the last check found them (if newer
    # than the last build), else as the last build found them
    if chk and chk[0]["at"] > last_end:
      out["missing"] = missing_of(chk[0]["fingerprint"]) if r is None or r["requires_env"] else []
    else:
      out["missing"] = missing_of((last or {}).get("fingerprint")) if last and last.get("fingerprint") else []
    if r:
      out["missing"] = [v for v in out["missing"] if v in r["requires_env"]]
      out["requires_env"] = r["requires_env"]
      out["layers"] = r["layers"]
      out["build_type"] = {"next": r["build_type_detected"], "set": r["build_type"], "built": ok and (ok.get("build_type") or detect_build_type(ok.get("configure_sh"), ok.get("build_sh"))),
                           "unused": r["build_type_unused"]}
    if active:
      out["state"] = "running" if any(b["state"] == "running" for b in active) else active[-1]["state"]
    elif last and last["state"] in BAD and (not ok or last["id"] > ok["id"]):
      out["state"] = last["state"]
    elif not ok:
      out["state"] = ("configured" if r and r["configure_sh"] and cfg_state and cfg_state != "unfinished"
                      else "cleaned" if self.last(*key, ("done",), "clean") else "never built")
    else:
      out["state"] = "stale" if out["reasons"] else "up to date"
    # the stages one can run on their own now (None), or why not; with jobs queued or running, those decide
    busy = bool(active)
    under = {k: self.stage_under_way(key, k) for k in ("update", "configure", "compile", "install", "test", "clean")} if busy else {}
    out["stages"] = {
      "configure": None if r and r["configure_sh"] else "no configure step",
      "compile": None if r and (busy or not r["configure_sh"] or configured) else "not configured: Configure first (or Update)",
      "install": "no install step" if not (r and r["install_sh"]) else None if ok or busy else "nothing built",
      "test": "no test step" if not (r and r["test_sh"]) else None if ok or busy else "nothing built",
      "clean": None if busy or last or cfg_state else "nothing to remove", "update": None}
    for k, why in under.items():
      if why and not out["stages"][k]:
        out["stages"][k] = why
    out["plan"] = self.plan_text(code, machine, variant, r, cfg_state, memo) if r else None
    memo[key] = out
    return out

  def plan_text(self, code, machine, variant, r, cfg_state, memo) -> str:
    """What an update would do now: the codes it needs first, configure (and why), build, install, test."""
    steps = []
    for d, dv in r["needs"].items():
      dc = self.cell(d, machine, dv, memo)
      if dc["state"] not in ("up to date", "running", "starting", "queued", "checking"):
        steps.append(f"{d} first ({dc['state']})")
    if r["configure_sh"]:
      why = ("first time" if not cfg_state and cfg_state is not None else "the last one did not finish" if cfg_state == "unfinished"
             else "changed" if cfg_state and cfg_state != r["configure_key"] else None)
      steps.append(f"configure ({why})" if why else "configure only if needed")
    steps.append("build")
    if r["install_sh"]:
      steps.append("install")
    if r["test_on_build"]:
      steps.append("test")
    return " → ".join(steps)

  def matrix(self) -> dict:
    cfg = self.config()
    memo, rows = {}, []
    for code in cfg.codes:
      for v in cfg.variants(code):
        ms = cfg.machines_of(code, v)
        try:
          remote = self.remote_info(code, v)
        except Exception as e:
          remote = {"kind": "none", "why": str(e)}
        rows.append({"code": code, "variant": v, "path": cfg.codes[code]["path"], "remote": remote,
                     "description": cfg.codes[code].get("description", ""),
                     "variant_description": cfg.codes[code].get("variants", {}).get(v, {}).get("description", ""),
                     "cells": {m: self.cell(code, m, v, memo) for m in ms}})
    by_vars = list(dict.fromkeys(v for c in cfg.codes.values() for v in c.get("by", {})))
    machines = [{"name": n, "machine": m["_machine"], "env": m["_env"], "host": m.get("host", ""),
                 "root": m.get("root", "~/shipyard"), "description": m.get("description", ""),
                 "env_description": m.get("_env_description", ""),
                 "facts": {v: text_of(m["vars"][v]) for v in by_vars if v in m.get("vars", {})}}  # (what codes choose by)
                for n, m in cfg.targets.items()]
    checked = self.q("SELECT max(at) AS at FROM remote_checks")
    return {"machines": machines, "rows": rows, "remotes_checked": checked[0]["at"] if checked else None,
            "no_envs": cfg.no_envs}

  # requesting builds
  def request(self, specs: list[tuple], deps=True, reconfigure=False, clean=False, tests=False) -> list[int]:
    """Queue builds of (code, machine, variant), and of the codes they need that are stale or
    were never built (deps). Returns the ids of the builds asked for. reconfigure: run their
    configure step even if nothing changed (not that of the codes they need). clean: remove their
    build directory first (and untracked files in their checkout: in-source builds), which configures anew.
    tests: run their test step after building (the codes they need: only if test_on_build)."""
    cfg = self.config()
    planned, out, memo = {}, [], {}

    def plan(code, machine, variant, explicit, stack=()):
      key = (code, machine, variant)
      if key in planned:
        return planned[key]
      if key in stack:
        raise ValueError(f"circular needs: {' -> '.join(c for c, _, _ in stack)} -> {code}")
      cfg.check_cell(*key)
      after = []
      for d, dv in cfg.needs(*key).items():
        if deps:
          dep = plan(d, machine, dv, False, stack + (key,))
          if dep:
            after.append(dep)
        elif not self.output(d, machine, dv) and not self.last(d, machine, dv, ACTIVE, kind=None):
          raise ValueError(f"{code}@{machine}:{variant} needs {d}:{dv}, which was never built there (update with its needs)")
      queued = self.last(*key, ("queued",), kind=None)  # (joined only if it is an update: the jobs of a cell run in order)
      queued = queued if queued and (queued["kind"] or "build") == "build" else None
      if not explicit and not after:
        c = self.cell(*key, memo)
        if c["state"] in ("up to date", "running", "starting") or queued:
          active = self.last(*key, ("queued", "starting", "running"), kind=None)
          planned[key] = active["id"] if active else None
          return planned[key]
      if queued:
        old = json.loads(queued["after"] or "[]")
        self.x("UPDATE builds SET after=?, reconfigure=MAX(COALESCE(reconfigure, 0), ?), clean=MAX(COALESCE(clean, 0), ?), "
               "run_tests=MAX(COALESCE(run_tests, 0), ?) WHERE id=?",
               (json.dumps(sorted(set(old + after))), int(reconfigure and explicit), int(clean and explicit),
                int(tests and explicit), queued["id"]))
        planned[key] = queued["id"]
      else:
        planned[key] = self.x("INSERT INTO builds (code, machine, variant, state, after, queued, reconfigure, clean, run_tests) "
                              "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?)",
                              (*key, json.dumps(after), time.time(), int(reconfigure and explicit), int(clean and explicit),
                               int(tests and explicit)))[0]
      return planned[key]

    with self.lock:
      for spec in specs:
        out.append(plan(*spec, True))
    self.wake.set()
    return out

  def request_tests(self, specs: list[tuple]) -> list[int]:
    """Queue test runs: the test step against what is built (after a build of it that is queued or
    running), nothing rebuilt. Returns their ids."""
    out = []
    with self.lock:
      for key in specs:
        self.config().check_cell(*key)
        if not self.render(*key)["test_sh"]:
          raise ValueError(f"{'@'.join(key[:2])}:{key[2]} has no test step (codes.{key[0]}.test)")
        doing = self.stage_under_way(key, "test")
        if doing:
          raise ValueError(f"{'@'.join(key[:2])}:{key[2]}: {doing}")
        queued = self.last(*key, ("queued",), kind=(*JOB_KINDS, "test"))
        if queued and queued["kind"] == "test":
          out.append(queued["id"])
          continue
        before, done = self.last(*key, ACTIVE, kind=None), self.built(*key)
        if not before and not done:
          raise ValueError(f"{'@'.join(key[:2])}:{key[2]} was never built: build it first (or build and test)")
        if not before and done["renamed_from"]:
          raise ValueError(f"{'@'.join(key[:2])}:{key[2]} was built as {done['renamed_from']} (in its directories): build it first (or build and test)")
        out.append(self.x("INSERT INTO builds (code, machine, variant, state, after, queued, kind) VALUES (?, ?, ?, 'queued', ?, ?, 'test')",
                          (*key, json.dumps([before["id"]] if before else []), time.time()))[0])
    self.wake.set()
    return out

  def stage_under_way(self, key, stage) -> str | None:
    """Why a stage of a cell cannot be asked for again now: a job of it is queued or running, or a running job
    (an update) is in that phase; None if it can."""
    part = {"compile": "build"}.get(stage, stage)
    tests_too = None
    for b in self.q(f"SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state IN ({','.join('?' * len(ACTIVE))}) "
                    "ORDER BY id", (*key, *ACTIVE)):
      kind = b["kind"] or "build"
      if kind == stage:
        return f"{KIND_LABEL[kind]} {b['id']} is {b['state']} already"
      if kind == "build" and stage in ("update", "configure", "compile", "install", "test"):  # (an update does those)
        if stage == "test":
          if tests_too is None:
            try:
              tests_too = bool(self.render(*key)["test_on_build"])
            except Exception:
              tests_too = False
          if not (b["run_tests"] or tests_too):
            continue
        does = "configures (if needed), builds and installs" + (" and tests" if stage == "test" else "")
        return f"update {b['id']} is {b['state']}: it {does}"
      if b["state"] == "running" and (self.progress_of(b) or {}).get("phase") == part:
        return f"{KIND_LABEL[kind]} {b['id']} is running its {part} step"
    return None

  def request_stage(self, specs: list[tuple], stage) -> list[int]:
    """Queue jobs of one stage (configure, compile, install, clean) of (code, machine, variant): only that, on
    what is there (never the codes it needs), after the jobs queued for it already. Returns their ids."""
    if stage not in STAGES:
      raise ValueError(f"No stage {stage!r} ({', '.join(STAGES)})")
    out = []
    with self.lock:
      for key in specs:
        self.config().check_cell(*key)
        r, what = self.render(*key), f"{key[0]}@{key[1]}:{key[2]}"
        busy = self.last(*key, ACTIVE, kind=None)  # (it decides what is there when this one runs)
        doing = self.stage_under_way(key, stage)
        if doing:
          raise ValueError(f"{what}: {doing}")
        if stage == "configure" and not r["configure_sh"]:
          raise ValueError(f"{what} has no configure step (codes.{key[0]}.configure)")
        if stage == "install" and not r["install_sh"]:
          raise ValueError(f"{what} has no install step (codes.{key[0]}.install)")
        if not busy and stage == "install" and not self.built(*key):
          raise ValueError(f"{what}: nothing built to install (Build or Update first)")
        if not busy and stage == "compile" and r["configure_sh"]:
          cs = self.configured_as(*key)
          if not ((cs not in ("", "unfinished")) if cs is not None else self.built(*key)):
            raise ValueError(f"{what} is not configured: Configure first (or Update)")
        after = []
        if stage in ("configure", "compile"):  # (the codes it needs: as they are, after what is under way for them)
          for d, dv in r["needs"].items():
            dact = self.last(d, key[1], dv, ACTIVE, kind=None)
            if dact:
              after.append(dact["id"])
            elif stage == "compile" and not self.output(d, key[1], dv):
              raise ValueError(f"{what} needs {d}:{dv}, which is not built there (Update builds it first)")
        queued = self.last(*key, ("queued",), kind=(*JOB_KINDS, "test"))
        if queued and queued["kind"] == stage:
          out.append(queued["id"])
          continue
        out.append(self.x("INSERT INTO builds (code, machine, variant, state, after, queued, kind) VALUES (?, ?, ?, 'queued', ?, ?, ?)",
                          (*key, json.dumps(after), time.time(), stage))[0])
    self.wake.set()
    return out

  def expand(self, spec: str) -> list[tuple]:
    """code@machine:variant with parts left out: all of them (variant: default)."""
    cfg = self.config()
    code, machine, variant = parse_spec(spec, cfg)
    for part, known, what in ((code, cfg.codes, "code"), (machine, [*cfg.machines, *cfg.targets], "machine")):
      if part and part not in known:
        raise ValueError(f"No {what} {part!r} (known: {', '.join(dict.fromkeys(known))})")
    if code and variant and variant not in cfg.variants(code):
      raise ValueError(f"{code} has no variant {variant!r} (variants: {', '.join(cfg.variants(code))})")
    out = [(c, m, variant or "default") for c in ([code] if code else cfg.codes) if (variant or "default") in cfg.variants(c)
           for m in cfg.machines_of(c, variant or "default") if not machine or machine in (m, base_of(m))]
    if not out and machine in cfg.no_envs:
      raise ValueError(f"{machine} has no environment, so nothing is built there: add one ([machines.{machine}.envs.NAME], "
                       f"with the env lines that load it)")
    if not out:
      raise ValueError(f"{spec}: nothing to build there")
    return out

  # running builds
  def scheduler(self):
    while True:
      try:
        self.schedule()
      except Exception:
        log.exception("scheduler")
      self.wake.wait(POLL_SECONDS)
      self.wake.clear()

  def schedule(self):
    builds = self.q("SELECT * FROM builds WHERE state IN ('queued', 'starting', 'running') ORDER BY id")
    busy = defaultdict(int)
    cells = set()  # cells with a job running, or one queued before that waits: the jobs of a cell run in order
    for b in builds:
      if b["state"] != "queued":
        busy[base_of(b["machine"])] += 1  # (max_builds: of the machine, all its environments together)
        cells.add((b["code"], b["machine"], b["variant"]))
    for b in builds:
      if b["state"] != "queued":
        continue
      after = json.loads(b["after"] or "[]")
      states = {r["id"]: r["state"] for r in self.q(f"SELECT id, state FROM builds WHERE id IN ({','.join('?' * len(after))})", after)} if after else {}
      failed = [i for i in after if states.get(i) in BAD]
      if failed:
        self.x("UPDATE builds SET state='skipped', finished=?, error=? WHERE id=? AND state='queued'",
               (time.time(), f"build {failed[0]} (that it needs) did not succeed", b["id"]))
        continue
      key = (b["code"], b["machine"], b["variant"])
      if any(states.get(i) != "done" for i in after):
        cells.add(key)
        continue
      try:
        m = self.machine(b["machine"])
      except ValueError as e:
        self.x("UPDATE builds SET state='failed', finished=?, error=? WHERE id=?", (time.time(), str(e), b["id"]))
        continue
      if m.disconnected or busy[m.name] >= m.max_builds or key in cells:
        cells.add(key)
        continue
      if self.x("UPDATE builds SET state='starting', started=? WHERE id=? AND state='queued'", (time.time(), b["id"]))[1]:
        busy[m.name] += 1
        cells.add(key)
        t = threading.Thread(target=self.start, args=(b["id"],), daemon=True)
        self.starting = [x for x in self.starting if x.is_alive()] + [t]
        t.start()

  def start(self, build_id):
    """Ship the code and launch the build job on the machine."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    if b["kind"] == "test":
      return self.start_tests(b)
    if b["kind"] in STAGES:
      return self.start_stage(b)
    try:
      cfg = self.config()
      m = self.machine(b["machine"])
      root = self.root(m)
      r = self.render(b["code"], b["machine"], b["variant"], root, build_id)
      run_tests = bool(r["test_sh"]) and (bool(b["run_tests"]) or r["test_on_build"])
      deps = {}
      for d, dv in r["needs"].items():
        dok = self.output(d, b["machine"], dv)
        if not dok:
          raise RuntimeError(f"needs {d}:{dv}, which is not built (installed) on {b['machine']}")
        deps[d] = dok["id"]
      snap = self.snapshot(b["code"], b["variant"], fresh=True)
      if "error" in snap:
        raise RuntimeError(snap["error"])
      self.x("UPDATE builds SET sha=?, base=?, branch=?, dirty=?, subject=?, recipe=?, env_sh=?, build_sh=?, wrapper=?, "
             "deps=?, configure_sh=?, build_type=?, install_sh=?, test_sh=?, run_tests=? WHERE id=?",
             (snap["sha"], snap["base"], snap["branch"], int(snap["dirty"]), snap["subject"], r["recipe"], r["env_sh"],
              r["build_sh"], r["wrapper"], json.dumps(deps), r["configure_sh"], r["build_type_detected"],
              r["install_sh"], r["test_sh"] if run_tests else None, int(run_tests), build_id))
      repo = f"{root}/repos/{b['code']}.git"
      self.push(m, cfg.codes[b["code"]]["path"], repo, snap["sha"], b["machine"], b["variant"])
      if self.one("SELECT state FROM builds WHERE id=?", (build_id,))["state"] != "starting":
        return  # cancelled meanwhile
      jobdir = f"{root}/jobs/{build_id}"
      pid, node = self.launch(m, build_id, jobdir, repo, snap, r, clean=bool(b["clean"]),
                              configure="force" if b["reconfigure"] else "auto", test=run_tests)
      self.x("UPDATE builds SET state='running', pid=?, node=?, jobdir=? WHERE id=? AND state='starting'",
             (pid, node, jobdir, build_id))
      log.info(f"build {build_id}: {b['code']}@{b['machine']}:{b['variant']} started on {node}")
    except Exception as e:
      log.warning(f"build {build_id}: {e}")
      self.x("UPDATE builds SET state='failed', finished=?, error=? WHERE id=? AND state IN ('starting', 'queued')",
             (time.time(), str(e), build_id))
    finally:
      self.wake.set()

  def start_stage(self, b):
    """A job of one stage: configure or compile (the code as it is now checked out, nothing else), install (what
    is built), or clean (the build directory)."""
    build_id, kind = b["id"], b["kind"]
    try:
      cfg = self.config()
      m = self.machine(b["machine"])
      root = self.root(m)
      r = self.render(b["code"], b["machine"], b["variant"], root, build_id)
      repo, jobdir = f"{root}/repos/{b['code']}.git", f"{root}/jobs/{build_id}"
      if kind in ("configure", "compile"):
        deps = {}
        for d, dv in r["needs"].items():
          dok = self.output(d, b["machine"], dv)
          if dok:
            deps[d] = dok["id"]
          elif kind == "compile":
            raise RuntimeError(f"needs {d}:{dv}, which is not built (installed) on {b['machine']}")
        snap = self.snapshot(b["code"], b["variant"], fresh=True)
        if "error" in snap:
          raise RuntimeError(snap["error"])
        self.x("UPDATE builds SET sha=?, base=?, branch=?, dirty=?, subject=?, recipe=?, env_sh=?, build_sh=?, wrapper=?, "
               "deps=?, configure_sh=?, build_type=? WHERE id=?",
               (snap["sha"], snap["base"], snap["branch"], int(snap["dirty"]), snap["subject"], r["recipe"], r["env_sh"],
                r["build_sh"] if kind == "compile" else None, r["wrapper"], json.dumps(deps), r["configure_sh"],
                r["build_type_detected"], build_id))
        self.push(m, cfg.codes[b["code"]]["path"], repo, snap["sha"], b["machine"], b["variant"])
        if self.one("SELECT state FROM builds WHERE id=?", (build_id,))["state"] != "starting":
          return  # cancelled meanwhile
        pid, node = self.launch(m, build_id, jobdir, repo, snap, r, configure="force" if kind == "configure" else "require",
                                build=kind == "compile", install=False, label=KIND_LABEL[kind])
      elif kind == "install":
        ok = self.built(b["code"], b["machine"], b["variant"])
        if not ok:
          raise RuntimeError("nothing built: nothing to install")
        self.x("UPDATE builds SET sha=?, base=?, branch=?, dirty=?, subject=?, recipe=?, env_sh=?, wrapper=?, deps=?, "
               "install_sh=?, build_type=? WHERE id=?",
               (ok["sha"], ok["base"], ok["branch"], ok["dirty"], ok["subject"], ok["recipe"], r["env_sh"], r["wrapper"],
                ok["deps"], r["install_sh"], ok["build_type"], build_id))
        pid, node = self.launch(m, build_id, jobdir, repo, ok, r, checkout=False, configure="none", build=False, install=True,
                                label="install")
      else:  # clean
        pid, node = self.launch(m, build_id, jobdir, repo, None, r, checkout=False, clean=True, configure="none",
                                build=False, install=False, env=False, label="clean")
      self.x("UPDATE builds SET state='running', pid=?, node=?, jobdir=? WHERE id=? AND state='starting'",
             (pid, node, jobdir, build_id))
      log.info(f"{KIND_LABEL[kind]} {build_id}: {b['code']}@{b['machine']}:{b['variant']} started on {node}")
    except Exception as e:
      log.warning(f"{KIND_LABEL.get(kind, kind)} {build_id}: {e}")
      self.x("UPDATE builds SET state='failed', finished=?, error=? WHERE id=? AND state IN ('starting', 'queued')",
             (time.time(), str(e), build_id))
    finally:
      self.wake.set()

  def start_tests(self, b):
    """A test run: the test step against the build that is there (its source, build directory and
    environment), in a job of its own."""
    try:
      m = self.machine(b["machine"])
      root = self.root(m)
      ok = self.built(b["code"], b["machine"], b["variant"])
      if not ok:
        raise RuntimeError("nothing built: nothing to test")
      r = self.render(b["code"], b["machine"], b["variant"], root, b["id"])
      if not r["test_sh"]:
        raise RuntimeError(f"no test step (codes.{b['code']}.test)")
      self.x("UPDATE builds SET sha=?, base=?, branch=?, dirty=?, subject=?, tests_of=?, env_sh=?, test_sh=?, wrapper=?, "
             "build_type=? WHERE id=?", (ok["sha"], ok["base"], ok["branch"], ok["dirty"], ok["subject"], ok["id"],
                                         ok["env_sh"], r["test_sh"], r["wrapper"], ok["build_type"], b["id"]))
      v = r["values"]
      jobdir = f"{root}/jobs/{b['id']}"
      cmd = f"""d=$(pwd)
echo "[shipyard] test {b['id']}: {v['code']}@{v['machine']}:{v['variant']}, of build {ok['id']} ({ok['sha'][:10]}{on_branch(ok)})"
set +e
bash -l "$d/fingerprint.sh" {shlex.quote(v['build'])}/env.sh > "$d/fingerprint" 2> /dev/null < /dev/null
echo "[shipyard] build directory: {v['build']}"
{self.requires_step(r)}export CLICOLOR_FORCE=1 FORCE_COLOR=1
{self.test_step(r)}exit $(cat "$d/test_exit")
"""
      pid, node = self.start_job(m, b["id"], jobdir, {"test.sh": r["test_sh"], "fingerprint.sh": fingerprint_sh(r["requires_env"]),
                                                      "cmd.sh": cmd}, r["wrapper"])
      self.x("UPDATE builds SET state='running', pid=?, node=?, jobdir=? WHERE id=? AND state='starting'", (pid, node, jobdir, b["id"]))
      log.info(f"test run {b['id']}: {b['code']}@{b['machine']}:{b['variant']} (build {ok['id']}) started on {node}")
    except Exception as e:
      log.warning(f"test run {b['id']}: {e}")
      self.x("UPDATE builds SET state='failed', finished=?, error=? WHERE id=? AND state IN ('starting', 'queued')",
             (time.time(), str(e), b["id"]))
    finally:
      self.wake.set()

  def start_job(self, m: Machine, build_id, jobdir, files: dict, wrapper) -> tuple[int, str]:
    """Write files (with cmd.sh) into a fresh job directory on the machine and start the job detached."""
    q = shlex.quote
    writes = "".join(f"cat > \"$d/{name}\" <<'{EOF}'\n{text}{'' if text.endswith(chr(10)) else chr(10)}{EOF}\n"
                     for name, text in files.items())
    out = m.sh(f"""set -e
d={q(jobdir)}
rm -rf "$d"; mkdir -p "$d"
{writes}cat > "$d/ts.py" <<'{EOF}'
{TIMESTAMPER}{EOF}
cat > "$d/job.sh" <<'{EOF}'
{job_script(wrapper)}{EOF}
cd "$d"
touch heartbeat
setsid nohup bash job.sh shipyard_build_{build_id}. </dev/null >/dev/null 2>&1 &
echo "$! $(hostname)"
(cd .. && for old in $(ls -1t | tail -n +{KEEP_JOBS + 1}); do [ -e "$old/exit" ] && rm -rf "$old"; done) || true  # (finished ones)
""", timeout=120)
    pid, node = out.decode().split()[-2:]
    return int(pid), node

  @staticmethod
  def test_step(r) -> str:
    """Shell of the job: the test step (inside test_wrapper, e.g. srun on a node with GPUs); its exit code
    goes to test_exit, and failing tests do not fail the build."""
    return f"""echo test > "$d/phase"
echo "[shipyard] test"
{r['test_wrapper'] + ' ' if r['test_wrapper'] else ''}bash -l "$d/test.sh" < /dev/null
echo $? > "$d/test_exit"
"""

  def push(self, m: Machine, path, repo, sha, target, variant):
    """The commit into the bare repository on the machine (created if needed), over the shared ssh connection;
    the ref keeps it: refs/shipyard/VARIANT (VARIANT%ENV in an environment: the repository is the machine's)."""
    m.sh(f"[ -d {shlex.quote(repo)} ] || git init -q --bare {shlex.quote(repo)}", timeout=60)
    url = repo if m.local else f"{m.host}:{repo}"
    git("push", "-q", "--no-verify", url, f"+{sha}:refs/shipyard/{ref_name(target, variant)}", cwd=Path(path).expanduser(),
        env={"GIT_SSH_COMMAND": shlex.join(SSH)}, timeout=3600)

  def launch(self, m: Machine, build_id, jobdir, repo, snap, r, *, checkout=True, clean=False, configure="auto",
             build=True, install=None, test=False, env=True, label="update") -> tuple[int, str]:
    """Write a job into a fresh job directory on the machine and start it. The steps, in this order: checkout
    (of snap), clean, (the environment, if env), configure (auto: when needed, force, require: only that it was,
    none), build, install (None: if the code has an install step), test."""
    v = r["values"]
    q = shlex.quote
    src, build_dir, prefix = q(v["src"]), q(v["build"]), q(v["prefix"])
    install = bool(r["install_sh"]) if install is None else install
    what = f"{v['code']}@{v['machine']}{'%' + v['env'] if v.get('env') else ''}:{v['variant']}"
    desc = (f", {snap['sha'][:10]}{on_branch(snap)}" + (" (with uncommitted changes)" if snap["dirty"] else "")) if snap else ""
    marker = f"{build_dir}/{CONFIGURED}"
    cmd = [f"""d=$(pwd)
config_state() {{ cat {marker} > "$d/config_state" 2> /dev/null || : > "$d/config_state"; }}  # (how the build directory is configured now)
trap config_state EXIT
echo "[shipyard] {label} {build_id}: {what}{desc}"
set -e
"""]
    if checkout:
      sha = q(snap["sha"])
      cmd.append(f"""git --git-dir={q(repo)} worktree prune
if [ -e {src}/.git ]; then
  git -C {src} checkout -q --detach -f {sha}
else
  mkdir -p "$(dirname {src})"
  git --git-dir={q(repo)} worktree add -q --detach -f {src} {sha}
fi
if [ -f {src}/.gitmodules ]; then git -C {src} submodule update -q --init --recursive; fi
echo "[shipyard] source: {v['src']}"
""")
    if clean:
      cmd.append(self.clean_step(src, build_dir))
    if env:
      copies = " ".join(f'cp "$d/{k}.sh" {build_dir}/;' if r[k + "_sh"] else f'rm -f {build_dir}/{k}.sh;'
                        for k in ("configure", "install", "test"))
      cmd.append(f"""mkdir -p {build_dir} {prefix}
{f'cp "$d/env.sh" "$d/build.sh" {build_dir}/' + chr(10) + copies if checkout else ''}
set +e
bash -l "$d/fingerprint.sh" "$d/env.sh" > "$d/fingerprint" 2> /dev/null < /dev/null
echo "[shipyard] modules: $(grep -m1 '^modules' "$d/fingerprint" | cut -c9- | grep . || echo '(no module command)')"
echo "[shipyard] build directory: {v['build']}"
{self.requires_step(r)}# Colored output although it goes to a file (the page shows the colors; env.sh may switch it off again):
# ninja, make and cmake (CLICOLOR_FORCE), compiler diagnostics in cmake projects (CMAKE_COLOR_DIAGNOSTICS,
# cmake 3.24+, set when configuring), and other tools (FORCE_COLOR).
export CLICOLOR_FORCE=1 CMAKE_COLOR_DIAGNOSTICS=ON FORCE_COLOR=1
""")
    else:
      cmd.append("set +e\n")
    if configure in ("auto", "force"):
      cmd.append(self.configure_step(build_dir, r, configure == "force"))
    elif configure == "require":
      cmd.append(self.require_configured(build_dir, r))
    if build:
      cmd.append('echo build > "$d/phase"\necho "[shipyard] build"\nbash -l "$d/build.sh" < /dev/null || exit $?\n')
    if install:
      cmd.append('echo install > "$d/phase"\necho "[shipyard] install"\nbash -l "$d/install.sh" < /dev/null || exit $?\n')
    if test:
      cmd.append(self.test_step(r))
    cmd.append("exit 0\n")
    files = {"env.sh": r["env_sh"], "build.sh": r["build_sh"], "configure.sh": r["configure_sh"] or "",
             "install.sh": r["install_sh"] or "", "test.sh": r["test_sh"] or "",
             "fingerprint.sh": fingerprint_sh(r["requires_env"]), "cmd.sh": "".join(cmd)}
    return self.start_job(m, build_id, jobdir, files, r["wrapper"] if env else "")

  @staticmethod
  def require_configured(build, r) -> str:
    """Shell of the job (Build, the stage): stop unless the build directory is configured (the code has a configure
    step); say so if it was configured differently from what the configure step is now."""
    if not r["configure_sh"]:
      return ""
    marker, key = f"{build}/{CONFIGURED}", shlex.quote(r["configure_key"])
    return f"""last=$(cat {marker} 2> /dev/null)
if [ -z "$last" ] || [ "$last" = unfinished ]; then
  echo unconfigured > "$d/phase"
  echo "[shipyard] not configured$([ "$last" = unfinished ] && echo ' (the last configure step did not finish)'): Configure first (or Update)"
  exit 4
fi
if [ "$last" != {key} ]; then
  echo "[shipyard] note: configured with another configure step, environment or wrapper than now: Configure (or Update) applies them"
fi
"""

  @staticmethod
  def clean_step(src, build) -> str:
    """Shell of the job: a clean build. The build directory goes (with the cmake cache, and the marker
    of the configure step), and so does what is not tracked in the checkout (objects of in-source
    builds); both are shipyard's own (under its root), never the local clone. The install prefix stays."""
    return f"""case {build} in */build/*) ;; *) echo "[shipyard] clean: {build} does not look like a build directory"; exit 2;; esac
echo "[shipyard] clean: removing the build directory and untracked files in the checkout"
rm -rf {build}
if [ -e {src}/.git ]; then
  git -C {src} clean -q -ffdx
  if [ -f {src}/.gitmodules ]; then git -C {src} submodule foreach -q --recursive git clean -q -ffdx; fi
fi
echo "[shipyard] clean: done (the install prefix stays)"
"""

  @staticmethod
  def requires_step(r) -> str:
    """Shell of the job: stop before anything is configured or built if a variable the code
    requires (requires_env) is not set by the environment (as fingerprint.sh found it)."""
    if not r["requires_env"]:
      return ""
    return f"""missing=$(grep '^missing ' "$d/fingerprint" | cut -c9- | tr '\\n' ' ' | sed 's/ *$//')
if [ -n "$missing" ] || [ ! -s "$d/fingerprint" ]; then
  echo env > "$d/phase"
  echo "${{missing:-{' '.join(r['requires_env'])}}}" > "$d/missing"
  echo "[shipyard] environment variables not set: ${{missing:-(could not check: {' '.join(r['requires_env'])})}}"
  echo "[shipyard] {r['values']['code']} requires them (requires_env): set them in the env of the machine or of the code"
  exit 3
fi
grep '^required ' "$d/fingerprint" | sed 's/^required /[shipyard] required: /'
"""

  @staticmethod
  def configure_step(build, r, reconfigure) -> str:
    """Shell of the job: the configure step, if the code has one and it is needed: the first time in
    this build directory, when the environment, the configure step or the wrapper changed, or asked for."""
    if not r["configure_sh"]:
      return 'echo "[shipyard] configure: none (no configure step)"\n'
    marker, key = f"{build}/{CONFIGURED}", shlex.quote(r["configure_key"])
    return f"""last=$(cat {marker} 2> /dev/null)
if [ {int(reconfigure)} = 1 ]; then why="asked for"
elif [ -z "$last" ]; then why="first time in this build directory"
elif [ "$last" = unfinished ]; then why="the last one did not finish"
elif [ "$last" != {key} ]; then why="the environment, the configure step or the wrapper changed"
else why=; fi
if [ -n "$why" ]; then
  echo "[shipyard] configure ($why)"
  echo configure > "$d/phase"
  echo unfinished > {marker}
  bash -l "$d/configure.sh" < /dev/null || exit $?
  echo {key} > {marker}
  echo ran > "$d/configured"
else
  echo "[shipyard] configure: skipped (as last time; Configure runs it anyway)"
  echo skipped > "$d/configured"
fi
"""

  def poller(self):
    while True:
      try:
        self.poll()
      except Exception:
        log.exception("poller")
      time.sleep(POLL_SECONDS)

  @staticmethod
  def memory_sh(b) -> str:
    """Shell on the machine: the resident memory (kB) and number of the build's processes (its session),
    and the machine's total and available memory (kB); nothing if it runs on another node (it cannot be seen)."""
    d = shlex.quote(b["jobdir"])
    return (f's=$(cat {d}/session 2>/dev/null); if [ -n "$s" ] && [ "$(hostname)" = {shlex.quote(b["node"] or "")} ]; then '
            f'echo "$(ps -o rss= -s "$s" 2>/dev/null | awk \'{{t+=$1; n++}} END {{print t+0, n+0}}\') '
            f'$(awk \'/^MemTotal:/ {{t=$2}} /^MemAvailable:/ {{a=$2}} END {{print t+0, a+0}}\' /proc/meminfo)"; fi')

  def poll(self):
    running = self.q("SELECT * FROM builds WHERE state='running'")
    by_machine = defaultdict(list)
    for b in running:
      by_machine[base_of(b["machine"])].append(b)  # (one call per machine)
    for name, builds in by_machine.items():
      try:
        m = self.machine(name)
        if m.disconnected:
          continue
        # its state, the end of its log, and the last line that says where it is (from the whole log:
        # the end may be all warnings)
        parts = [f'echo "{MARK} {b["id"]} {job_state_sh(shlex.quote(b["jobdir"]))}"; '
                 f'tail -c 6000 {shlex.quote(b["jobdir"])}/log 2>/dev/null; echo; echo "{MARK}P"; '
                 f'{PROGRESS_GREP} {shlex.quote(b["jobdir"])}/log 2>/dev/null | tail -n 1; echo "{MARK}M"; '
                 f'{self.memory_sh(b)}; echo "{MARK}W"; {COUNT_SH.replace("{log}", shlex.quote(b["jobdir"]) + "/log")}'
                 for b in builds]
        out = m.sh("\n".join(parts) + "\ntrue", timeout=60).decode("utf-8", "replace")
        self.poll_errors.pop(name, None)
      except Exception as e:
        self.poll_errors[name] = str(e)
        continue
      for chunk in out.split(MARK + " ")[1:]:
        head, _, rest = chunk.partition("\n")
        rest, _, counts = rest.rpartition(MARK + "W\n")
        rest, _, mem = rest.rpartition(MARK + "M\n")
        tail, _, where = rest.rpartition(MARK + "P\n")
        bid, state = (head.split() + ["lost"])[:2]
        bid = int(bid)
        self.track_memory(bid, mem)
        self.track_counts(bid, counts)
        if self.tails.get(bid) != tail:
          self.tails[bid] = tail
          self.track_progress(bid, where or tail)
          self.changed()
        if state != "running":
          self.finish(m, bid, int(state) if state.lstrip("-").isdigit() else None)

  def track_progress(self, bid, tail):
    """The progress of a running build and the time it needs still, at the pace since its first
    progress line (a configure step in between starts over)."""
    p = parse_progress(tail)
    old = self.progress.get(bid) or {}
    if p is None:
      return
    if "pct" not in p:
      if old.get("phase") == p["phase"] and p["phase"] == "build" and "pct" in old:
        return  # (warnings after the last progress line, or the log tail is all diagnostics)
      self.progress[bid] = p
      self.save_progress(bid)
      return
    now = time.time()
    if old.get("phase") != "build" or "t0" not in old or p["pct"] < old.get("p0", 0):
      p["t0"], p["p0"] = now, p["pct"]
    else:
      p["t0"], p["p0"] = old["t0"], old["p0"]
    gained, spent = p["pct"] - p["p0"], now - p["t0"]
    p["eta"] = spent * (100 - p["pct"]) / gained if gained > 0 and spent > 5 else None
    self.progress[bid] = p
    self.save_progress(bid)

  def track_counts(self, bid, text):
    nums = [int(x) for x in text.split() if x.isdigit()]
    if len(nums) == 2 and self.live_counts.get(bid) != nums:
      self.live_counts[bid] = nums
      self.x("UPDATE builds SET live_counts=? WHERE id=?", (json.dumps({"warnings": nums[0], "errors": nums[1]}), bid))

  def track_memory(self, bid, text):
    nums = text.split()
    if len(nums) != 4 or not all(n.isdigit() for n in nums):
      return
    rss, procs, total, avail = map(int, nums)
    if not procs:
      return
    old = self.memory.get(bid) or {}
    m = {"rss": rss, "procs": procs, "total": total, "avail": avail, "peak": max(rss, old.get("peak", 0))}
    if m != old:
      self.memory[bid] = m
      self.x("UPDATE builds SET memory=?, peak_mem=? WHERE id=?", (json.dumps(m), m["peak"], bid))

  def save_progress(self, bid):
    """(in the database: other shipyard processes, e.g. status, show it too)"""
    p = self.progress.get(bid)
    self.x("UPDATE builds SET progress=? WHERE id=?", (json.dumps(dict(p, at=time.time())) if p else None, bid))

  def progress_of(self, b) -> dict | None:
    if not b or b["state"] != "running":
      return None
    p = self.progress.get(b["id"])
    if p is None:  # (followed by another shipyard process)
      p = json.loads(self.one("SELECT progress FROM builds WHERE id=?", (b["id"],))["progress"] or "null")
      if p and p.get("eta") is not None:
        p["eta"] = max(0, p["eta"] - (time.time() - p["at"]))
    p = {k: v for k, v in p.items() if k not in ("t0", "p0", "at")} if p else {}
    mem = self.memory.get(b["id"])
    if mem is None:
      mem = json.loads(self.one("SELECT memory FROM builds WHERE id=?", (b["id"],))["memory"] or "null")
    if mem:
      p["mem"] = mem
    counts = json.loads(self.one("SELECT live_counts FROM builds WHERE id=?", (b["id"],))["live_counts"] or "null")
    if counts:
      p["counts"] = counts
    return p or None

  def finish(self, m: Machine, build_id, rc):
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    d = shlex.quote(b["jobdir"])
    try:
      out = m.sh(f'cat {d}/phase {d}/configured 2>/dev/null; echo "test_exit=$(cat {d}/test_exit 2>/dev/null)"; '
                 f'echo "config_state=$(cat {d}/config_state 2>/dev/null || echo "?")"; '
                 f'echo "{MARK}"; cat {d}/missing 2>/dev/null; echo "{MARK}"; '
                 f'cat {d}/fingerprint 2>/dev/null; echo "{MARK}"; cat {d}/log 2>/dev/null; true', timeout=300)
      head, missing, fp, text = out.split(MARK.encode() + b"\n", 3)
      missing = missing.decode().split()
      (self.logs / f"{build_id}.log").write_bytes(text)  # (as it is: offsets stay those of the log on the machine)
      self.x("UPDATE builds SET sections=? WHERE id=?", (json.dumps(log_sections(text)), build_id))
      fp = fp.decode("utf-8", "replace")
      words = head.decode().split()
      phase = next((w for w in words if w in ("env", "configure", "unconfigured", "build", "install", "test")), None)
      config_state = next((w[13:] for w in words if w.startswith("config_state=")), "?")
      config_state = None if config_state == "?" else config_state
      configured = next((w for w in words if w in ("ran", "skipped")), None)
      test_exit = next((int(w[10:]) for w in words if w.startswith("test_exit=") and w[10:].lstrip("-").isdigit()), None)
    except Exception as e:
      log.warning(f"build {build_id}: could not fetch its log: {e}")
      fp, phase, configured, missing, text, test_exit, config_state = "", None, None, [], b"", None, None
    tests = parse_tests(text, test_exit) if test_exit is not None else None
    cancelled = b["error"] == "cancelling"
    state = "lost" if rc is None else "done" if rc == 0 else "cancelled" if cancelled else "failed"
    error = (f"No heartbeat for a while (killed? the machine rebooted?): see {b['jobdir']}" if rc is None
             else None if rc == 0 else "cancelled" if cancelled
             else f"environment variables not set on {b['machine']}: {', '.join(missing)}" if phase == "env"
             else f"configure step failed: exit code {rc}" if phase == "configure"
             else "not configured: Configure first (or Update)" if phase == "unconfigured"
             else f"install step failed: exit code {rc}" if phase == "install"
             else tests_text(tests) if b["kind"] == "test" and tests else f"exit code {rc}")
    if error and rc and re.search(rb"Does not match the generator used previously|CMakeCache\.txt directory .* is different", text or b""):
      error += "; the build directory was configured differently before: Clean, then Update starts it anew"
    self.x("UPDATE builds SET state=?, exit_code=?, finished=?, error=?, fingerprint=?, phase=?, configured=?, tests=?, "
           "config_state=? WHERE id=? AND state='running'", (state, rc, time.time(), error, fp or None, phase, configured,
                                                             json.dumps(tests) if tests else None, config_state, build_id))
    self.tails.pop(build_id, None)
    self.progress.pop(build_id, None)
    self.memory.pop(build_id, None)
    self.live_counts.pop(build_id, None)
    self.x("UPDATE builds SET progress=NULL, memory=NULL, live_counts=NULL WHERE id=?", (build_id,))
    self.diagnostics(build_id)
    log.info(f"build {build_id}: {b['code']}@{b['machine']}:{b['variant']} {state}")
    self.wake.set()

  def diagnostics(self, build_id) -> dict | None:
    """The warnings and errors of a finished job (scanned from its log once, then kept), by part of the log;
    new: the warnings of a part that the last successful job before it that ran that part did not have."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    if b["state"] in ACTIVE:
      return None
    f = self.logs / f"{build_id}.log"
    if b["warnings"] is None or (b["diag_parts"] is None and f.exists()):  # (also: scanned before it had parts)
      if not f.exists():
        return None
      d = scan_diagnostics(f.read_bytes())
      earlier = self.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state='done' AND id<? "
                       "ORDER BY id DESC LIMIT 30", (b["code"], b["machine"], b["variant"], build_id))
      new, compared = 0, False
      for part in {x["phase"] for x in d["items"]}:
        prev = next((e for e in earlier if part == "prep" or part in (self.sections_of(e) or {})), None)
        before = self.diagnostics(prev["id"]) if prev else None
        if before is None:
          continue
        compared = True
        # new: not in that part before, by file and message (a warning that only moved a few lines is old)
        old = {(x["kind"], x["file"], x["msg"]) for x in before["items"] if x.get("phase", "build") == part}
        for x in d["items"]:
          if x["phase"] == part and x["kind"] == "warning" and (x["kind"], x["file"], x["msg"]) not in old:
            x["new"] = True
            new += 1
      new = new if compared else None
      self.x("UPDATE builds SET warnings=?, warnings_total=?, warnings_new=?, errors=?, cmake_warnings=?, diagnostics=?, "
             "diag_parts=? WHERE id=?", (d["warnings"], d["warnings_total"], new, d["errors"], d["cmake_warnings"],
                                         json.dumps(d["items"]), json.dumps(d["parts"]), build_id))
      return dict(d, warnings_new=new)
    return {"warnings": b["warnings"], "warnings_total": b["warnings_total"], "warnings_new": b["warnings_new"],
            "errors": b["errors"], "cmake_warnings": b["cmake_warnings"], "items": json.loads(b["diagnostics"] or "[]"),
            "parts": json.loads(b["diag_parts"] or "{}")}

  def cancel(self, build_id):
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    if b["state"] in ("queued", "starting"):
      self.x("UPDATE builds SET state='cancelled', finished=?, error='cancelled' WHERE id=? AND state IN ('queued', 'starting')",
             (time.time(), build_id))
    elif b["state"] == "running":
      self.x("UPDATE builds SET error='cancelling' WHERE id=?", (build_id,))
      self.machine(b["machine"]).sh(f"touch {shlex.quote(b['jobdir'])}/cancel", timeout=30)
    else:
      raise ValueError(f"Build {build_id} is {b['state']}")
    self.wake.set()

  def read_log(self, build_id, offset=0, part=None) -> tuple[str, int, str, int]:
    """(log text from byte offset, at most LOG_CHUNK bytes, the new offset, state, the size of the whole log).
    A running build is read on its machine. part: only that part of a finished job's log (offsets within it)."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    f = self.logs / f"{build_id}.log"
    if part:
      rng = (self.sections_of(b) or {}).get(part)
      if not rng or not f.exists():
        return "", 0, b["state"], 0
      start, end = rng
      with open(f, "rb") as fh:
        fh.seek(start + int(offset))
        data = fh.read(max(0, min(LOG_CHUNK, end - start - int(offset))))
      cut = len(data)
      while cut and (data[cut - 1] & 0xC0) == 0x80:
        cut -= 1
      if cut and data[cut - 1] >= 0xC0:
        cut -= 1
      cut = cut if cut else len(data)
      return data[:cut].decode("utf-8", "replace"), int(offset) + cut, b["state"], end - start
    if b["state"] == "running" and b["jobdir"]:
      log_ = shlex.quote(b["jobdir"]) + "/log"
      out = self.machine(b["machine"]).sh(f'echo "$(wc -c < {log_} 2>/dev/null || echo 0)"; '
                                          f"tail -c +{int(offset) + 1} {log_} 2>/dev/null | head -c {LOG_CHUNK}; true", timeout=60)
      head, _, data = out.partition(b"\n")
      size = int(head) if head.strip().isdigit() else 0
    elif f.exists():
      size = f.stat().st_size
      with open(f, "rb") as fh:
        fh.seek(int(offset))
        data = fh.read(LOG_CHUNK)
    else:
      data, size = b"", 0
    if b["error"] and b["state"] in BAD and not f.exists() and offset == 0:
      data += f"[shipyard] {b['error']}\n".encode()
    cut = len(data)
    while cut and (data[cut - 1] & 0xC0) == 0x80:  # (not in the middle of a character)
      cut -= 1
    if cut and data[cut - 1] >= 0xC0:
      cut -= 1
    cut = cut if cut else len(data)
    return data[:cut].decode("utf-8", "replace"), int(offset) + cut, b["state"], max(size, int(offset) + cut)

  def check(self, code, machine, variant) -> dict:
    """The environment on the machine now, compared with the fingerprint of the last build."""
    ok = self.built(code, machine, variant)
    m = self.machine(machine)
    root = self.root(m)
    r = self.render(code, machine, variant, root)
    script = (f'd=$(mktemp -d)\ncat > "$d/env.sh" <<\'{EOF}\'\n{r["env_sh"]}{EOF}\n'
              f'cat > "$d/fp.sh" <<\'{EOF}\'\n{fingerprint_sh(r["requires_env"])}{EOF}\n'
              f'{r["wrapper"]} bash -l "$d/fp.sh" "$d/env.sh" 2> /dev/null < /dev/null\nrm -rf "$d"\n')
    now = m.sh(script, timeout=180).decode("utf-8", "replace")
    then = (ok or {}).get("fingerprint") or ""
    diff = fingerprint_diff(then, now) if ok else []
    self.x("INSERT OR REPLACE INTO checks VALUES (?, ?, ?, ?, ?, ?, ?)",
           (code, machine, variant, ok["id"] if ok else None, time.time(), now, "\n".join(diff)))
    return {"build": ok["id"] if ok else None, "fingerprint": now, "diff": diff, "missing": missing_of(now),
            "requires_env": r["requires_env"]}

  # connections
  def connections(self) -> dict:
    when, res = self.conn_cache
    if time.time() - when > 5:
      res = {}
      try:
        names = list(self.config().machines)
      except ValueError:
        names = []
      for name in names:
        m = self.machine(name)
        if m.local:
          continue
        pid, c = m.connected(), self.contact.get(name, {})
        state = "disconnected" if m.disconnected else "error" if c.get("error") else "open" if pid is not None else "closed"
        res[name] = {"host": m.host, "state": state, "error": c.get("error", ""), "ok_at": c.get("ok_at"),
                     "poll_error": self.poll_errors.get(name, ""), "hint": f"{MASTER_HINT} {m.host}"}
      self.conn_cache = (time.time(), res)
    return res

  def connection(self, name, action) -> str:
    m = self.machine(name)
    name = m.name
    if m.local:
      raise ValueError("This machine needs no connection")
    try:
      if action == "disconnect":
        self.set_setting(f"disconnected:{name}", "1")
        return m.disconnect() + " Shipyard makes no calls to it until you connect it again."
      out = (m.disconnect() + "\n" if action == "reconnect" else "") + m.connect()
      self.set_setting(f"disconnected:{name}", "0")
      self.contact.get(name, {}).pop("error", None)
      return out
    finally:
      self.conn_cache = (0.0, {})
      self.changed()
      self.wake.set()


def brief(b) -> dict | None:
  if not b:
    return None
  return {k: b[k] for k in ("id", "state", "sha", "base", "branch", "dirty", "subject", "queued", "started", "finished",
                            "exit_code", "error", "node", "configured", "reconfigure", "phase", "clean", "peak_mem", "build_type",
                            "warnings", "warnings_total", "warnings_new", "errors", "cmake_warnings", "kind", "tests_of",
                            "run_tests")} | {"tests": json.loads(b["tests"]) if b.get("tests") else None,
                                             "diag_parts": json.loads(b["diag_parts"]) if b.get("diag_parts") else None}


def fingerprint_diff(then: str, now: str) -> list[str]:
  """Lines that differ (without the host: login nodes differ), - then, + now."""
  def norm(text):  # (a path list with an entry twice is the same path list)
    out = []
    for l in text.splitlines():
      if l.strip() and not l.startswith("host "):
        if l.startswith("env ") and "=" in l:
          k, v = l.split("=", 1)
          l = k + "=" + ":".join(dict.fromkeys(v.split(":")))
        out.append(l)
    return out
  a, b = norm(then), norm(now)
  return [f"- {l}" for l in a if l not in b] + [f"+ {l}" for l in b if l not in a]


# --- Web server ---------------------------------------------------------------------------------------

class Handler(BaseHandler):
  server_version = "shipyard"
  ICONS, TITLE, SCRIPT = ICONS, "Shipyard", "shipyard.py"

  def page(self, arg):
    self.send_path(HTML_FILE, "text/html; charset=utf-8")

  def get_state(self, arg):
    y = self.hub
    out = {"version": y.version, "config_path": str(y.config_path), "connections": y.connections()}
    try:
      out.update(y.matrix())
      out["config_error"] = None
    except ValueError as e:
      out.update(machines=[], rows=[], config_error=str(e))
    out["builds"] = [dict(brief(b), code=b["code"], machine=b["machine"], variant=b["variant"], progress=y.progress_of(b))
                     for b in y.q("SELECT * FROM builds ORDER BY id DESC LIMIT ?", (int(arg.get("limit", 50)),))]
    self.send_json(out)

  def get_build(self, arg, bid):
    b = self.hub.one("SELECT * FROM builds WHERE id=?", (int(bid),))
    b["after"], b["deps"] = json.loads(b["after"] or "[]"), json.loads(b["deps"] or "{}")
    self.send_json(b)

  def get_diagnostics(self, arg, bid):
    self.send_json(self.hub.diagnostics(int(bid)) or {"items": [], "running": True})

  def get_log(self, arg, bid):
    text, offset, state, size = self.hub.read_log(int(bid), int(arg.get("offset", 0)), arg.get("part"))
    self.send_json({"text": text, "offset": offset, "state": state, "size": size})

  def get_cell(self, arg):
    key = (arg["code"], arg["machine"], arg.get("variant", "default"))
    builds = self.hub.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? ORDER BY id DESC LIMIT 30", key)
    try:
      r = self.hub.render(*key)
      preview, error = {k: r[k] for k in ("env_sh", "configure_sh", "build_sh", "install_sh", "test_sh", "test_wrapper",
                                          "wrapper", "needs", "recipe", "requires_env")}, None
    except ValueError as e:
      preview, error = None, str(e)
    try:
      remote = self.hub.remote_info(key[0], key[2], detail=True)
    except Exception as e:
      remote = {"kind": "none", "why": str(e)}
    self.send_json({"cell": self.hub.cell(*key), "remote": remote,
                    "builds": [dict(brief(b), progress=self.hub.progress_of(b), sections=list(self.hub.sections_of(b) or {}))
                               for b in builds],
                    "preview": preview, "error": error})

  def get_preview(self, arg):
    r = self.hub.render(arg["code"], arg["machine"], arg.get("variant", "default"))
    self.send_json({k: r[k] for k in ("env_sh", "configure_sh", "build_sh", "wrapper", "needs", "recipe")})

  def post_build(self, arg):
    specs = [(s["code"], s["machine"], s.get("variant", "default")) for s in arg.get("builds", [])]
    self.send_json({"ids": self.hub.request(specs, bool(arg.get("deps", True)), bool(arg.get("reconfigure")),
                                            bool(arg.get("clean")), bool(arg.get("tests")))})

  def post_stage(self, arg):
    specs = [(s["code"], s["machine"], s.get("variant", "default")) for s in arg.get("builds", [])]
    self.send_json({"ids": self.hub.request_stage(specs, arg.get("stage"))})

  def post_test(self, arg):
    specs = [(s["code"], s["machine"], s.get("variant", "default")) for s in arg.get("builds", [])]
    self.send_json({"ids": self.hub.request_tests(specs)})

  def post_cancel(self, arg, bid):
    self.hub.cancel(int(bid))
    self.send_json({})

  def post_check(self, arg):
    self.send_json(self.hub.check(arg["code"], arg["machine"], arg.get("variant", "default")))

  def post_remotes_check(self, arg):
    self.send_json({"results": self.hub.check_remotes(arg.get("codes") or None)})

  def post_remote_fetch(self, arg):
    self.send_json({"remote": self.hub.fetch_remote(arg["code"], arg.get("variant", "default"))})

  def get_config(self, arg):
    self.send_json(self.hub.config_view())

  def post_config_create(self, arg, kind):
    r = self.hub.save_entity(kind, None, form=arg.get("form"), raw=arg.get("raw"), new_name=arg.get("name"), create=True)
    self.send_json(dict(r, note=self.hub.commit_note))

  def post_config_save(self, arg, kind, name):
    r = self.hub.save_entity(kind, name, form=arg.get("form"), raw=arg.get("raw"), new_name=arg.get("name"),
                             renames=(arg.get("form") or {}).get("renames"))
    self.send_json(dict(r, note=self.hub.commit_note))

  def post_config_delete(self, arg, kind, name):
    r = self.hub.delete_entity(kind, name)
    self.send_json(dict(r, note=self.hub.commit_note))

  def post_config_commit(self, arg):
    self.hub.set_commit(bool(arg.get("on")))
    self.send_json({})

  def post_machine_test(self, arg, name):
    self.send_json({"output": self.hub.test_machine(name)})

  def post_orphans(self, arg, name):
    self.send_json({"items": self.hub.orphans(name)})

  def post_prune(self, arg, name):
    self.send_json({"removed": self.hub.prune(name, arg.get("items") or [])})

  def post_connection(self, arg, name, action):
    self.send_json({"output": self.hub.connection(name, action)})


Handler.ROUTES = [
  ("GET", r"/", Handler.page),
  ("GET", r"/api/state", Handler.get_state),
  ("GET", r"/api/build/(\d+)", Handler.get_build),
  ("GET", r"/api/build/(\d+)/log", Handler.get_log),
  ("GET", r"/api/build/(\d+)/diagnostics", Handler.get_diagnostics),
  ("GET", r"/api/preview", Handler.get_preview),
  ("GET", r"/api/cell", Handler.get_cell),
  ("POST", r"/api/build", Handler.post_build),
  ("POST", r"/api/test", Handler.post_test),
  ("POST", r"/api/stage", Handler.post_stage),
  ("POST", r"/api/build/(\d+)/cancel", Handler.post_cancel),
  ("POST", r"/api/check", Handler.post_check),
  ("POST", r"/api/remotes/check", Handler.post_remotes_check),
  ("POST", r"/api/remote/fetch", Handler.post_remote_fetch),
  ("POST", r"/api/machine/([^/]+)/(connect|disconnect|reconnect)", Handler.post_connection),
  ("POST", r"/api/machine/([^/]+)/test", Handler.post_machine_test),
  ("POST", r"/api/machine/([^/]+)/orphans", Handler.post_orphans),
  ("POST", r"/api/machine/([^/]+)/prune", Handler.post_prune),
  ("GET", r"/api/config", Handler.get_config),
  ("POST", r"/api/config/commit", Handler.post_config_commit),
  ("POST", r"/api/config/(machines|codes)", Handler.post_config_create),
  ("POST", r"/api/config/(machines|codes)/([\w-]+)", Handler.post_config_save),
  ("POST", r"/api/config/(machines|codes)/([\w-]+)/delete", Handler.post_config_delete),
]


# --- Command line ---------------------------------------------------------------------------------------

COLORS = {"up to date": "32", "done": "32", "stale": "33", "running": "35", "starting": "35", "queued": "36",
          "failed": "31", "lost": "31", "skipped": "31", "cancelled": "90", "never built": "90"}


def on_branch(b) -> str:
  """ on BRANCH of a build or snapshot (nothing for one of a commit hash: its branch is the hash)."""
  br = b.get("branch") or ""
  return "" if not br or (b.get("sha") or "").startswith(br) else f" on {br}"


def paint(text, state):
  return f"\033[{COLORS.get(state, '0')}m{text}\033[0m" if sys.stdout.isatty() else text


def gb(kb) -> str:
  return f"{kb / 1048576:.1f} GB" if kb >= 1048576 * 0.95 else f"{kb / 1024:.0f} MB"


def ago(t) -> str:
  if not t:
    return ""
  s = time.time() - t
  return f"{int(s)}s ago" if s < 90 else f"{int(s / 60)}m ago" if s < 5400 else \
         f"{int(s / 3600)}h ago" if s < 129600 else f"{int(s / 86400)}d ago"


def cmd_status(y: Yard, args):
  mx = y.matrix()
  if not mx["machines"] or not mx["rows"]:
    print(f"Nothing configured yet ({y.config_path}): add machines and codes on the page (shipyard.py serve), "
          f"or start from {HUB_DIR / 'shipyard.example.toml'}")
  terms = [a for x in args.specs for t in re.split(r"[\s,]+", x) if t for a in spec_splits(t)]  # (any reading)
  states = [k for k in STATUS_FILTERS if getattr(args, k)]

  def shown(c):
    return (not terms or any(t_ok(t, c) for t in terms)) and (not states or any(STATUS_FILTERS[k](c) for k in states))
  rows = [dict(r, cells={m: c for m, c in r["cells"].items() if shown(c)}) for r in mx["rows"]]
  rows = [r for r in rows if r["cells"]]
  if (terms or states) and not rows:
    print("Nothing matches.")
  for m in mx.get("no_envs", []):
    print(f"{m}: no environment, nothing is built there (add [machines.{m}.envs.NAME] with its env lines)")
  tdesc = {m["name"]: " · ".join(x for x in (m["description"], m["env_description"]) if x) for m in mx["machines"]}
  cdesc = lambda r: " · ".join(x for x in (r["description"], r.get("variant_description")) if x)  # noqa: E731
  grey = lambda d: "  " + paint(f"— {d}", "cancelled") if d else ""  # noqa: E731
  if args.by == "machine":  # (machines, environments; the codes built there)
    for t in [m["name"] for m in mx["machines"]]:
      cells = [(r, r["cells"][t]) for r in rows if t in r["cells"]]
      if cells:
        print(t + grey(tdesc.get(t)))
        for r, c in cells:
          name = r["code"] + ("" if r["variant"] == "default" else f":{r['variant']}")
          print(f"  {name:<20} {paint(c['state'], c['state']):<22} {status_text(c)}" + grey(cdesc(r)))
    return
  for row in rows:
    name = row["code"] + ("" if row["variant"] == "default" else f":{row['variant']}")
    local = next(iter(row["cells"].values()), {}).get("local", {}) if row["cells"] else {}
    head = (f"{local['sha'][:10]}{on_branch(local)}" + (" +changes" if local.get("dirty") else "")) if local.get("sha") \
      else local.get("error", "")
    rt = remote_text(row.get("remote") or {})
    print(f"{name}" + grey(cdesc(row)) + f"  ({row['path']}: {head})" + (f"  {rt}" if rt else ""))
    for m, c in row["cells"].items():
      print(f"  {m:<12} {paint(c['state'], c['state']):<22} {status_text(c)}" + grey(tdesc.get(m)))


def remote_text(r: dict, plain=False) -> str:
  """The remote and local changes of a code's clone, short: ↓ 3 on origin, ↑ 1 not pushed, ✎ 2 changed."""
  if not r or r.get("kind") == "none":
    return ""
  out = []
  origin = r.get("remote") or "origin"
  if r.get("error"):
    out.append(paint(f"remote: {r['error']}", "failed"))
  elif r.get("kind") == "pinned":
    out.append("pinned")
  elif r.get("kind") == "detached":
    out.append("detached")
  elif r.get("absent"):
    out.append(paint(f"{r.get('ref')} is not on {origin}", "failed"))
  elif r.get("behind"):
    out.append(paint(f"↓ {r['behind']} on {origin}", "running"))
  elif r.get("moved"):
    out.append(paint(f"↓ {origin} moved (fetch)", "running"))
  elif r.get("remote_sha"):
    out.append(f"in sync with {origin}" if not r.get("ahead") else "")
  if r.get("ahead"):
    out.append(f"↑ {r['ahead']} not pushed" + (f" (no {origin}/{r.get('ref')})" if r.get("no_remote_branch") else ""))
  if r.get("behind") and r.get("ahead"):
    out.append("diverged: pull --rebase or merge")
  if r.get("changed") or r.get("untracked"):
    ch = ", ".join(x for x in (f"{r['changed']} changed" if r.get("changed") else "",
                               f"{r['untracked']} untracked" if r.get("untracked") else "") if x)
    out.append(f"✎ {ch}" + (" (not built)" if r.get("builds_changes") == "none" else ""))
  if not r.get("checked") and r.get("kind") in ("branch", "tag"):
    out.append("remote not checked")
  elif r.get("checked") and not plain:
    out.append(f"(checked {ago(r['checked'])})")
  return ", ".join(x for x in out if x)


def cmd_remote(y: Yard, args):
  cfg = y.config()
  codes = sorted({c for spec in args.specs for c in fnmatch.filter(cfg.codes, spec_splits(spec)[0][0] or "*")}) \
    if args.specs else list(cfg.codes)
  if args.specs and not codes:
    raise ValueError("No code matches")
  if args.fetch:
    for code in codes:
      for v in cfg.variants(code):
        try:
          y.fetch_remote(code, v)
          print(f"fetched {code}" + ("" if v == "default" else f":{v}"))
        except ValueError as e:
          print(f"{code}" + ("" if v == "default" else f":{v}") + f": {e}")
  else:
    y.check_remotes(codes)  # (errors: in the lines below)
  for code in codes:
    for v in cfg.variants(code):
      r = y.remote_info(code, v, detail=args.verbose)
      name = code + ("" if v == "default" else f":{v}")
      src = f"{r.get('remote')}/{r.get('ref')}" if r.get("ref") else r.get("why", r.get("kind", ""))
      print(f"{name:<20} {src:<24} {remote_text(r, plain=True)}")
      for c in r.get("on_remote", []):
        print(f"    ↓ {c['sha'][:10]} {c['subject']} ({c['author']}, {ago(c['time'])})")
      for c in r.get("not_pushed", []):
        print(f"    ↑ {c['sha'][:10]} {c['subject']}")
      for f in r.get("changed_files", []) + r.get("untracked_files", []):
        print(f"    ✎ {f}")


STATUS_FILTERS = {"stale": lambda c: c["state"] == "stale", "failed": lambda c: c["state"] in ("failed", "lost", "skipped"),
                  "running": lambda c: bool(c["active"]), "never": lambda c: c["state"] == "never built"}


def t_ok(t, c) -> bool:
  code, machine, variant = t
  return ((not code or fnmatch.fnmatchcase(c["code"], code)) and (not variant or fnmatch.fnmatchcase(c["variant"], variant))
          and (not machine or fnmatch.fnmatchcase(c["machine"], machine) or fnmatch.fnmatchcase(base_of(c["machine"]), machine)))


def status_text(c) -> str:
  """What status says of a cell after its state: the build there, why it is stale, what runs."""
  ok = c["ok"]
  what = f"{ok['sha'][:10]}{on_branch(ok)}{' +changes' if ok['dirty'] else ''}, build {ok['id']}, {ago(ok['finished'])}" if ok else ""
  why = f" ({', '.join(c['reasons'])})" if c["reasons"] else ""
  if c["state"] in BAD and c["last"]:
    why += f" (build {c['last']['id']}: {c['last']['error']})"
  if c["error"]:
    why += f" [{c['error']}]"
  if c.get("missing"):
    why += f" [not set there: {', '.join(c['missing'])}]"
  if c.get("tests"):
    what += f", {tests_text(c['tests'])}"
  if ok and ok.get("warnings"):
    what += f", {ok['warnings']} warnings" + (f" ({ok['warnings_new']} new)" if ok.get("warnings_new") else "")
  if c["state"] in BAD and c["last"] and c["last"].get("errors"):
    why += f" [{c['last']['errors']} errors]"
  bt = c.get("build_type") or {}
  if bt.get("unused"):
    why += f" [build_type {bt['set']} is set, but no command uses it]"
  if bt.get("built") or bt.get("next"):
    what += (f" [{bt['built'] or '-'}" + (f" -> {bt['next'] or '-'}" if bt.get("next") != bt.get("built") else "") + "]"
             if ok else f" [{bt['next']}]")
  p = next((a["progress"] for a in c["active"] if a.get("progress")), None)
  if p:
    why += " [" + ("configuring" if p.get("phase") == "configure" else "building" if "pct" not in p else
                   f"{int(p['pct'])}%" + (f" ({p['done']}/{p['total']})" if p.get("total") else "")
                   + (f", ~{max(1, round(p['eta'] / 60))}m left" if p.get("eta") else ""))
    if p.get("counts") and (p["counts"]["warnings"] or p["counts"]["errors"]):
      why += f", {p['counts']['warnings']} warning lines" + (f", {p['counts']['errors']} errors" if p["counts"]["errors"] else "")
    if p.get("mem"):
      mm = p["mem"]
      why += f", {gb(mm['rss'])} in {mm['procs']} processes, {gb(mm['avail'])} of {gb(mm['total'])} free"
    why += "]"
  return what + why


def cmd_show(y: Yard, args):
  for spec in args.spec:
    for code, machine, variant in y.expand(spec):
      m = y.machine(machine)
      root = y.root(m, resolve=args.resolve) if not m.disconnected else None
      r = y.render(code, machine, variant, root)
      print(f"### {code}@{machine}:{variant}" + ("" if root else "  (root not resolved yet: --resolve asks the machine)"))
      if r["needs"]:
        print("# needs: " + ", ".join(f"{d}:{v}" for d, v in r["needs"].items()))
      print(f"# env.sh\n{r['env_sh']}" + (f"# configure.sh\n{r['configure_sh']}" if r["configure_sh"] else "")
            + f"# build.sh\n{r['build_sh']}")


class PhaseFilter:
  """Lines of a log (in chunks) that belong to one phase: prep (checkout, clean, environment),
  configure (from [shipyard] configure (…)), build, install or test (from [shipyard] build, ...); None: all."""

  def __init__(self, phase=None):
    self.want, self.phase, self.pending = phase, "prep", ""

  def __call__(self, text: str, final=False) -> str:
    if not self.want:
      return text
    lines = (self.pending + text).split("\n")
    self.pending = "" if final else lines.pop()
    if final and lines and lines[-1] == "":
      lines.pop()  # (the end of the last line, not a line)
    out = []
    for line in lines:
      plain = STAMP_RE.sub("", ANSI_RE.sub("", line))
      if plain.startswith("[shipyard] configure ("):
        self.phase = "configure"
      elif plain in ("[shipyard] build", "[shipyard] install", "[shipyard] test"):
        self.phase = plain.split()[1]
      if self.phase == self.want or (self.want == "configure" and re.match(r"\[shipyard\] configure: (skipped|none)", plain)):
        out.append(line + "\n")
    return "".join(out)


def follow(y: Yard, ids: list[int], phase=None):
  """Print the logs of the builds as they run, in order (only phase: prep, configure or build);
  returns whether all succeeded."""
  pending, ok = list(dict.fromkeys(ids)), True
  for bid in pending:
    offset, announced, only = 0, False, PhaseFilter(phase)
    while True:
      b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
      if b["state"] in ("queued", "starting"):
        if not announced:
          print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']} "
                      f"{b['state']}", "queued"), flush=True)
          announced = True
        time.sleep(1)
        continue
      try:
        text, offset, state, size = y.read_log(bid, offset)
      except Exception as e:
        text, state, size = f"[shipyard] reading the log failed: {e}\n", b["state"], offset
      behind = offset < size and bool(text)  # (more of the log than one read gives)
      sys.stdout.write(only(text, final=state not in ACTIVE and not behind))
      sys.stdout.flush()
      if behind:
        continue
      if state not in ACTIVE:
        b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
        t = json.loads(b["tests"] or "null")
        print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']} {b['state']}"
                    + (f" ({b['error']})" if b["error"] else "") + (f" ({tests_text(t)})" if t and b["kind"] != "test" else ""),
                    b["state"]), flush=True)
        ok = ok and b["state"] == "done"
        break
      time.sleep(2)
  return ok


def start_engine(y: Yard):
  threading.Thread(target=y.scheduler, daemon=True).start()
  threading.Thread(target=y.poller, daemon=True).start()


def cmd_update(y: Yard, args):
  """Update: what is needed (the codes it needs first if stale), configure if needed, build, install."""
  specs = [s for spec in args.spec for s in y.expand(spec)]
  ids = y.request(specs, deps=not args.no_deps, tests=args.test)
  return run_jobs(y, args, ids)


def cmd_stage(y: Yard, args):
  """One stage alone: configure, build (compile), install, or clean."""
  stage = {"build": "compile"}.get(args.cmd, args.cmd)
  specs = [s for spec in args.spec for s in y.expand(spec)]
  if stage == "clean" and not args.yes and sys.stdin.isatty():
    names = ", ".join(f"{c}@{m}:{v}" for c, m, v in specs)
    if input(f"Remove the build directory of {names} (and untracked files in shipyard's checkout; the install prefix stays)? [y/N] "
             ).strip().lower() not in ("y", "yes"):
      print("Nothing removed.")
      return 0
  return run_jobs(y, args, y.request_stage(specs, stage))


def run_jobs(y: Yard, args, ids):
  every = sorted({i for i in ids if i} | {a for i in ids if i for a in waits_for(y, i)})
  for bid in every:
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    print(f"{KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']} ({b['state']})")
  if args.detach:
    drive_in_background(y, args, every)
    return 0
  start_engine(y)
  try:
    return 0 if follow(y, every) else 1
  except KeyboardInterrupt:
    for t in y.starting:  # (a build being shipped: launched, or not, but not half)
      t.join()
    drive_in_background(y, args, every)
    return 130


def drive_in_background(y: Yard, args, ids):
  """A process of its own that starts the builds (also those that wait for others) and follows
  them until they ended; its output goes to drive.log in the state directory."""
  ids = [i for i in ids if y.one("SELECT state FROM builds WHERE id=?", (i,))["state"] in ACTIVE]
  if not ids:
    return
  with open(y.dir / "drive.log", "ab") as out:
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "-c", str(y.config_path), "--state-dir", str(y.dir),
                      "drive", *map(str, ids)], stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
  print(f"The builds go on in the background (`shipyard.py log -f {ids[-1]}`, `shipyard.py status`, or the web page).")


def cmd_drive(y: Yard, args):
  logging.getLogger().setLevel(logging.INFO)
  start_engine(y)
  while y.q(f"SELECT 1 FROM builds WHERE id IN ({','.join('?' * len(args.ids))}) AND state IN ('queued', 'starting', 'running')",
            args.ids):
    time.sleep(POLL_SECONDS)
  time.sleep(1)


def waits_for(y: Yard, bid, seen=None) -> set:
  seen = set() if seen is None else seen
  for a in json.loads(y.one("SELECT after FROM builds WHERE id=?", (bid,))["after"] or "[]"):
    if a not in seen:
      seen.add(a)
      waits_for(y, a, seen)
  return seen


def resolve_build(y: Yard, what) -> int:
  if what is None:
    rows = y.q("SELECT id FROM builds ORDER BY id DESC LIMIT 1")
    if not rows:
      raise ValueError("No builds yet")
    return rows[0]["id"]
  if str(what).isdigit():
    return int(what)
  code, machine, variant = parse_spec(what, y.config())
  b = y.last(code, machine, variant or "default", kind=(*JOB_KINDS, "test")) if code and machine else None
  if not b:
    raise ValueError(f"No build of {what}")
  return b["id"]


def part_source(y: Yard, args, part) -> int:
  """The job asked for; with a part and code@machine:variant, the last job that ran that part (e.g. the configure
  step before a Build alone)."""
  bid = resolve_build(y, args.build)
  if part and part != "prep" and args.build and not str(args.build).isdigit():
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    if b["state"] not in ACTIVE and part not in (y.sections_of(b) or {}):
      for o in y.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND id<? ORDER BY id DESC LIMIT 200",
                   (b["code"], b["machine"], b["variant"], bid)):
        if part in (y.sections_of(o) or {}):
          print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid} did not run {part}: "
                      f"that of {KIND_LABEL[o['kind'] or 'build']} {o['id']}", "queued"))
          return o["id"]
  return bid


def cmd_log(y: Yard, args):
  bid = part_source(y, args, args.phase)
  if args.follow:
    start_engine(y)
    return 0 if follow(y, [bid], args.phase) else 1
  text, offset, state, size = "", 0, None, 1
  while offset < size:  # (in chunks)
    chunk, offset, state, size = y.read_log(bid, offset)
    text += chunk
    if not chunk:
      break
  sys.stdout.write(PhaseFilter(args.phase)(text, final=True))
  b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
  print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']} {state}", state))


def cmd_builds(y: Yard, args):
  for b in y.q("SELECT * FROM builds ORDER BY id DESC LIMIT ?", (args.n,)):
    sha = f"{b['sha'][:10]}{on_branch(b)}{' +changes' if b['dirty'] else ''}" if b["sha"] else ""
    name = f"{b['code']}@{b['machine']}:{b['variant']}" + (f" (of {b['tests_of']})" if b["kind"] == "test" and b["tests_of"] else "")
    t = json.loads(b["tests"] or "null")
    if t and b["kind"] != "test":
      b = dict(b, error=(b["error"] + "; " if b["error"] else "") + tests_text(t))
    print(f"{b['id']:>5}  {paint(f'{b['state']:<10}', b['state'])} {KIND_LABEL[b['kind'] or 'build']:<9} {name:<28} {sha:<28} "
          f"{ago(b['finished'] or b['started'] or b['queued']):>8}" + (f"  {b['error']}" if b["error"] else ""))


def cmd_cancel(y: Yard, args):
  for bid in args.ids:
    y.cancel(int(bid))
    print(f"build {bid}: cancelled" if y.one("SELECT state FROM builds WHERE id=?", (int(bid),))["state"] == "cancelled"
          else f"build {bid}: asked to stop")


def cmd_check(y: Yard, args):
  bad = False
  for spec in args.spec:
    for code, machine, variant in y.expand(spec):
      r = y.check(code, machine, variant)
      name = f"{code}@{machine}:{variant}"
      if r["missing"]:
        bad = True
        print(paint(f"{name}: required environment variables not set: {', '.join(r['missing'])} "
                    f"(requires_env; set them in the env of the machine or of the code)", "failed"))
      if r["build"] is None:
        print(f"{name}: never built; the environment now:\n{r['fingerprint']}")
      elif r["diff"]:
        bad = True
        print(paint(f"{name}: the environment changed since build {r['build']}:", "stale"))
        print("\n".join("  " + l for l in r["diff"]))
      else:
        print(paint(f"{name}: the environment is as for build {r['build']}", "up to date"))
  return 1 if bad else 0


def cmd_test(y: Yard, args):
  """Test runs: the test step against what is built, nothing rebuilt."""
  ids = y.request_tests([s for spec in args.spec for s in y.expand(spec)])
  for bid in ids:
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    print(f"test run {bid}: {b['code']}@{b['machine']}:{b['variant']} ({b['state']})")
  if args.detach:
    drive_in_background(y, args, ids)
    return 0
  start_engine(y)
  try:
    ok = follow(y, ids, args.phase)
  except KeyboardInterrupt:
    drive_in_background(y, args, ids)
    return 130
  for bid in ids:
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    t = json.loads(b["tests"] or "null")
    for f in (t or {}).get("failed_tests", []):
      print(paint(f"  failed: {f['name']} ({f['why']})", "failed"))
  return 0 if ok else 1


def cmd_warnings(y: Yard, args):
  """The warnings and errors of a job, by part of its log (-p: one part; with code@machine:variant, of the last
  job that ran it), grouped by flag; the new ones (since the last successful job that ran that part) marked."""
  bid = part_source(y, args, args.part)
  b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
  d = y.diagnostics(bid)
  name = f"{KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']}"
  if d is None:
    print(f"{name} is {b['state']}: its warnings are counted when it ended")
    return 0
  every = [x for x in d["items"] if not args.part or x.get("phase", "build") == args.part]
  items = [x for x in every if not args.new or x.get("new")]
  order = {p: i for i, p in enumerate(LOG_PARTS)}
  items.sort(key=lambda x: (order.get(x.get("phase"), 9), x["kind"] != "error", not x.get("new"), x["flag"] or "~",
                            x["file"], x["line"] or 0))
  part = None
  for x in items:
    if x.get("phase") != part and not args.part:
      part = x.get("phase")
      print(paint(f"[{part}]", "queued"))
    loc = x["file"] + (f":{x['line']}" if x["line"] else "") + (f":{x['col']}" if x["col"] else "")
    tag = paint("error", "failed") if x["kind"] == "error" else paint("new", "stale") if x.get("new") else "     "
    print(f"{tag:<5} {loc}: {x['msg']}" + (f"  (x{x['n']})" if x["n"] > 1 else ""))
  flags = defaultdict(int)
  for x in every:
    if x["kind"] == "warning":
      flags[x["flag"] or "(no flag)"] += 1
  if args.part:
    w, e = sum(x["kind"] == "warning" for x in every), sum(x["kind"] == "error" for x in every)
    n = sum(1 for x in every if x.get("new"))
    print(f"--- {name}, {args.part}: {w} warning{'' if w == 1 else 's'}" + (f", {n} new" if n else "") + f", {e} errors")
  else:
    print(f"--- {name}: {d['warnings']} warning{'' if d['warnings'] == 1 else 's'} ({d['warnings_total']} lines)"
          + (f", {d['warnings_new']} new" if d.get("warnings_new") else "") + f", {d['errors']} errors"
          + (f", {d['cmake_warnings']} CMake warnings" if d["cmake_warnings"] else "")
          + (" — " + ", ".join(f"{p}: {v[0]}" + (f" + {v[1]} errors" if v[1] else "") for p, v in
                                sorted(d.get("parts", {}).items(), key=lambda kv: order.get(kv[0], 9))) if len(d.get("parts") or {}) > 1 else ""))
  if flags:
    print("    " + ", ".join(f"{k} {v}" for k, v in sorted(flags.items(), key=lambda kv: -kv[1])))


def cmd_build_type(y: Yard, args):
  """Show or set the build type (CMAKE_BUILD_TYPE) of code@machine:variant."""
  for code, machine, variant in y.expand(args.spec):
    name = f"{code}@{machine}:{variant}"
    if args.value is None and not args.unset:
      bt = y.build_types(code, machine, variant)
      cell = y.cell(code, machine, variant).get("build_type") or {}
      where = ("by " + " = ".join(bt["scope"].split(":")[1:])) if bt["scope"].startswith("by:") else f"for the {bt['scope']}"
      print(f"{name}: {bt['detected'] or '(none)'}" + (f" (set {where})" if bt["set"] else "")
            + (f", built: {cell.get('built')}" if cell.get("built") and cell.get("built") != bt["detected"] else ""))
      if bt["unused"]:
        print(paint(f"  build_type {bt['set']} is set, but no command uses it: add {{cmake_build_type}} "
                    "(or -DCMAKE_BUILD_TYPE={build_type}) to the configure command", "failed"))
      print("  choices: " + ", ".join(bt["project"] + [t for t in bt["standard"] if t not in bt["project"]]) + " (or any other)")
      continue
    r = y.set_build_type(code, machine, variant, None if args.unset else args.value, args.scope)
    where = {"code": f"codes.{code}", "machine": f"codes.{code}.on.{machine}", "variant": f"codes.{code}.variants.{variant}"}
    print(f"{name}: build type {r['value'] or 'removed'} in {where[r['scope']]} ({r['file']})"
          + ("" if r["kept_comments"] else ", written anew") + "; the next build configures with it")
    if y.commit_note:
      print(y.commit_note)


def cmd_prune(y: Yard, args):
  items = y.orphans(args.machine)
  if not items:
    print(f"Nothing to clean up on {args.machine}: every directory there belongs to a code and variant built there.")
    return
  print(f"On {args.machine}, of codes and variants it no longer builds (renamed, removed, or not on it any more):")
  for i in items:
    what = f"{i['code']} (the whole code)" if i["whole"] else f"{i['code']}:{i['variant']}" + (f" in {i['env']}" if i["env"] else "")
    last = f", last build {i['last']['id']}, {ago(i['last']['finished'])}" if i["last"] else ""
    print(f"  {what:32} {gb(i['kb']):>9}{last}")
    for p in i["paths"]:
      print(f"      {p}")
  print(f"  {'total':32} {gb(sum(i['kb'] for i in items)):>9}")
  if not args.yes:
    if not sys.stdin.isatty() or input("Remove these? [y/N] ").strip().lower() not in ("y", "yes"):
      print("Nothing removed.")
      return
  removed = y.prune(args.machine, [{"code": i["code"], "dir": i["dir"], "env": i["env"]} for i in items])
  print(f"Removed {len(removed)}.")


def cmd_renamed(y: Yard, args):
  """After renaming in the configuration by hand: the builds of the old name go to the new one."""
  cfg = y.config()
  if args.old.startswith("@") and args.new.startswith("@"):
    kind, old, new, code = "machines", args.old[1:], args.new[1:], None
    known = [*cfg.targets, *(m for m in cfg.machines if "%" not in old + new)]
  elif ":" in args.old or ":" in args.new:
    (code, old), (code2, new) = args.old.split(":", 1), args.new.split(":", 1)
    if code != code2:
      raise SystemExit("shipyard: a variant is renamed within its code: quda:old quda:new")
    if code not in cfg.codes:
      raise SystemExit(f"shipyard: no code {code}")
    kind, known = "variants", cfg.variants(code)
  else:
    kind, old, new, code, known = "codes", args.old, args.new, None, cfg.codes
  if new not in known:
    raise SystemExit(f"shipyard: {args.new} is not in the configuration (rename it there first)")
  if old in known:
    raise SystemExit(f"shipyard: {args.old} is still in the configuration")
  print(f"{args.old} → {args.new}: {y.rename_history(kind, old, new, code=code)} builds moved"
        + ("" if kind == "machines" and env_of(old) == env_of(new)
           else " (stale until built again; shipyard.py prune MACHINE removes the old directories)"))


def cmd_connect(y: Yard, args):
  """In this terminal: password and MFA prompts work (no BatchMode)."""
  m = y.machine(args.machine)
  if m.local:
    raise ValueError("This machine needs no connection")
  if m.connected() is not None:
    print(f"{m.name}: already connected")
  else:
    rc = subprocess.call([*["BatchMode=no" if a == "BatchMode=yes" else a for a in SSH_BASE], "-o", "ControlMaster=yes",
                          "-o", "ControlPersist=yes", "-fN", m.host])
    if rc:
      return rc
    print(f"{m.name}: connected")
  y.set_setting(f"disconnected:{m.name}", "0")
  return 0


def cmd_serve(y: Yard, args):
  start_engine(y)
  serve(Handler, y, args, "Shipyard", "shipyard")


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("-c", "--config", type=Path, default=Path(os.environ.get("SHIPYARD_CONFIG", DEFAULT_CONFIG)),
                      help=f"The configuration (default: $SHIPYARD_CONFIG or {DEFAULT_CONFIG}).")
  parser.add_argument("--state-dir", type=Path, default=Path("~/.shipyard").expanduser(),
                      help="Database, logs and access token (default: ~/.shipyard).")
  sub = parser.add_subparsers(dest="cmd", required=True)
  p = sub.add_parser("status", help="What is built where, and what is stale (only some: code@machine%env:variant, "
                     "parts left out, * and ?, e.g. quda @daint @*%gnu quda:debug).")
  p.add_argument("specs", nargs="*")
  for k, h in (("stale", "stale"), ("failed", "failed (or lost, skipped)"), ("running", "with a job queued or running"),
               ("never", "never built")):
    p.add_argument(f"--{k}", action="store_true", help=f"Only those {h} (several: any of them).")
  p.add_argument("--by", choices=["code", "machine"], default="code", help="Grouped by code (default) or by machine.")
  p.set_defaults(fn=cmd_status)
  p = sub.add_parser("remote", help="Look whether the remotes of the codes have commits the clones do not (git ls-remote; "
                     "uses gh or glab for github and gitlab if git cannot log in), and what is only local.")
  p.add_argument("specs", nargs="*", help="Codes (* and ?; default: all).")
  p.add_argument("--fetch", action="store_true", help="git fetch the branches the variants build from (no pull, no merge).")
  p.add_argument("-v", "--verbose", action="store_true", help="The commits and changed files too.")
  p.set_defaults(fn=cmd_remote)
  p = sub.add_parser("update", help="Make code@machine:variant (parts left out: all) up to date: the codes it needs first "
                     "if stale, configure if needed, build, install.")
  p.add_argument("spec", nargs="+")
  p.add_argument("--no-deps", action="store_true", help="Against what is built of the codes it needs, even if stale.")
  p.add_argument("-t", "--test", action="store_true", help="Run the test step after building (of the builds named).")
  p.add_argument("-d", "--detach", action="store_true", help="Start the jobs and return (follow them with log -f).")
  p.set_defaults(fn=cmd_update)
  for name, what in (("configure", "Run the configure step of code@machine:variant (even if nothing changed), nothing else."),
                     ("build", "Run the build step only (no configure, no install, not the codes it needs): like make in "
                               "the build directory, with the code as it is now."),
                     ("install", "Run the install step only, of what is built."),
                     ("clean", "Remove the build directory (and untracked files in shipyard's checkout); the install prefix stays.")):
    p = sub.add_parser(name, help=what)
    p.add_argument("spec", nargs="+")
    p.add_argument("-d", "--detach", action="store_true", help="Start the jobs and return (follow them with log -f).")
    if name == "clean":
      p.add_argument("-y", "--yes", action="store_true", help="Without asking.")
    p.set_defaults(fn=cmd_stage, cmd=name)
  p = sub.add_parser("show", help="The env.sh and build.sh of code@machine:variant, as they would run.")
  p.add_argument("spec", nargs="+")
  p.add_argument("--resolve", action="store_true", help="Ask the machine for its root directory if not known yet.")
  p.set_defaults(fn=cmd_show)
  p = sub.add_parser("log", help="The log of a build (id or code@machine:variant; default: the last build).")
  p.add_argument("build", nargs="?")
  p.add_argument("-f", "--follow", action="store_true", help="Follow it until it ends.")
  p.add_argument("-p", "--phase", choices=["prep", "configure", "build", "install", "test"],
                 help="Only this part: prep (checkout, clean, environment), configure, build, install or test.")
  p.set_defaults(fn=cmd_log)
  p = sub.add_parser("builds", help="The latest builds.")
  p.add_argument("-n", type=int, default=20)
  p.set_defaults(fn=cmd_builds)
  p = sub.add_parser("cancel", help="Cancel builds (ids).")
  p.add_argument("ids", nargs="+")
  p.set_defaults(fn=cmd_cancel)
  p = sub.add_parser("check", help="Compare the environment on the machine now with the one of the last build.")
  p.add_argument("spec", nargs="+")
  p.set_defaults(fn=cmd_check)
  p = sub.add_parser("test", help="Run the test step against what is built of code@machine:variant (nothing rebuilt).")
  p.add_argument("spec", nargs="+")
  p.add_argument("-d", "--detach", action="store_true", help="Start them and return.")
  p.add_argument("-p", "--phase", choices=["prep", "test"], help="Only this part of the log.")
  p.set_defaults(fn=cmd_test)
  p = sub.add_parser("warnings", aliases=["errors"],
                     help="The compiler warnings and errors of a job, by part of its log (id or code@machine:variant; default: the last).")
  p.add_argument("build", nargs="?")
  p.add_argument("-p", "--part", choices=LOG_PARTS, help="Only this part of the log (with code@machine:variant: "
                 "of the last job that ran it).")
  p.add_argument("--new", action="store_true", help="Only those the last successful job that ran that part did not have.")
  p.set_defaults(fn=cmd_warnings)
  p = sub.add_parser("build-type", help="Show or set the build type (CMAKE_BUILD_TYPE) of code@machine:variant.")
  p.add_argument("spec")
  p.add_argument("value", nargs="?", help="e.g. Release, Debug, RelWithDebInfo, or the project's own (STRICT, ...).")
  p.add_argument("--unset", action="store_true", help="Remove it.")
  g = p.add_mutually_exclusive_group()
  g.add_argument("--all-machines", dest="scope", action="store_const", const="code", help="For the code on every machine.")
  g.add_argument("--only-here", dest="scope", action="store_const", const="machine", help="Only on this machine.")
  g.add_argument("--variant", dest="scope", action="store_const", const="variant", help="For the variant.")
  p.set_defaults(fn=cmd_build_type)
  p = sub.add_parser("prune", help="Remove the directories on a machine of codes and variants no longer built there "
                     "(renamed, removed, or not on it any more), after showing them.")
  p.add_argument("machine")
  p.add_argument("-y", "--yes", action="store_true", help="Without asking.")
  p.set_defaults(fn=cmd_prune)
  p = sub.add_parser("renamed", help="After renaming a code, variant or machine in the configuration by hand: its builds "
                     "go to the new name (the page does this itself). quda:old quda:new, oldcode newcode, @oldmachine @newmachine, "
                     "@daint @daint%gnu (a machine's builds into one of its environments).")
  p.add_argument("old")
  p.add_argument("new")
  p.set_defaults(fn=cmd_renamed)
  p = sub.add_parser("connect", help="Open the shared ssh connection to a machine here (password, MFA).")
  p.add_argument("machine")
  p.set_defaults(fn=cmd_connect)
  p = sub.add_parser("drive")  # (internal: --detach)
  p.add_argument("ids", nargs="+", type=int)
  p.set_defaults(fn=cmd_drive)
  p = sub.add_parser("serve", help="The web page.")
  add_server_args(p, 8766, None)
  p.set_defaults(fn=cmd_serve)
  args = parser.parse_args()
  logging.basicConfig(level=logging.DEBUG if getattr(args, "verbose", False) else logging.INFO if args.cmd == "serve"
                      else logging.WARNING, format="%(asctime)s | %(levelname)-5s | %(message)s")
  y = Yard(args.state_dir.expanduser().resolve(), args.config.expanduser().resolve())
  n = y.x("UPDATE builds SET state='failed', finished=?, error='interrupted while starting' WHERE state='starting' "
          "AND started < ?", (time.time(), time.time() - 3600))[1]
  if n:
    log.warning(f"{n} build(s) were being started an hour ago: marked as failed")
  try:
    if args.cmd != "serve":
      y.config()
    return args.fn(y, args) or 0
  except (ValueError, RuntimeError, NotFound) as e:
    print(f"shipyard: {e}", file=sys.stderr)
    return 2


if __name__ == "__main__":
  sys.exit(main())
