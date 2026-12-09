"""The configuration: machines, environments, codes, variants, and the values they resolve to."""

from __future__ import annotations
import fnmatch
import glob
import hashlib
import json
import os
import re
import tomllib
from pathlib import Path

from .names import VARIANT_RE, VARIANT_RULE, base_of
from .params import base_variant, recipe_id, split_instance


# --- Configuration ----------------------------------------------------------------------------------

MACHINE_KEYS = {"host", "root", "vars", "wrapper", "max_builds", "jobs", "description", "envs", "run", "flags"}
# [machines.M.envs.E]: an environment of the machine (compilers, modules ...): the target M%E builds in it, with
# its env lines (a machine has none: what is loaded is the environment's), the vars of both (its own win), its
# own wrapper and jobs if it has them. A machine without environments builds nothing.
ENV_KEYS = {"env", "vars", "wrapper", "jobs", "description", "run", "flags"}
# flags: [machines.M.flags], [machines.M.envs.E.flags] (c, cxx, fortran, cuda, hip, ld = [...]): those of the machine,
# then the environment's, are the first layer of the flag lists of a generated build system (buildsys.MACHINE_FLAGS)
PRE_KEYS = ("pre_configure", "pre_build", "pre_install", "pre_test")  # (shell lines run before that step, in its script: any build system)
LAYER_KEYS = {"env", "configure", "build", "install", "test", "test_wrapper", "test_on_build", "vars", "wrapper", "needs", *PRE_KEYS,
              "requires_env", "build_type", "build_target", "install_target", "test_target", "targets",
              "list_targets", "list_tests", "cmake", "make", "autotools", "meson"}
# list_targets, list_tests: commands that print the targets and tests of a build, run in its build directory
# (e.g. cmake --build {build} --target help, ctest --test-dir {build} -N); the page offers what they print
# build_target, install_target: what a build of only some targets runs instead of build and install, {build_target}
# the targets (e.g. make -j {jobs} {build_target}); without install_target such a build has no install step.
# targets: build only these, always (the most specific layer's; [] = all of them again): the build step is the
# build_target command (generated: cmake --build … --target, meson compile …, make …); a study's build_target and a
# Build of some targets replace them. build_targets: formerly the names a study offers (read, no longer used)
TARGET_NAME = r"[\w.+/:-]+"  # (a target: cmake's, make's, meson's path/name:type)
# build_system = "cmake" (or "make", "autotools", "meson"): configure, build, install, test, … generated from the
# [cmake] ([make], …) tables of the code's layers (buildsys.py); "custom" (the default): written as commands
CODE_KEYS = LAYER_KEYS | {"build_system", "path", "branch", "current", "untracked", "machines", "envs", "variants", "on", "by", "description",
                         "run", "build_targets", "test_targets"}
# test_target: a test run of some tests only, {test_target} the name or regex (shell-quoted; e.g.
# ctest --test-dir {build} -R {test_target}); test_targets: the names (or regexes) offered
VARIANT_KEYS = LAYER_KEYS | {"machines", "envs", "branch", "current", "description"}
ON_KEYS = LAYER_KEYS | {"envs"}
# [machines.M.run], [machines.M.envs.E.run], [codes.C.run]: how its binaries run (studies), layered like env lines:
# machine, environment, the codes it needs, the code, the study. env lines add up, sbatch options add up, srun,
# rank_wrapper and launcher are replaced. launcher: slurm (default) or shell (a workstation: runs one after another;
# parallel: how many at once on the machine, of all studies: 1 by default). vars: run vars, placeholders of the
# job script, the study's input files and the run settings (not of the build); the more specific layer's win.
RUN_KEYS = {"env", "launch", "sbatch", "rank_wrapper", "requires_run_env", "scheduler", "parallel", "vars",
            "srun", "launcher"}  # (srun, launcher: the old names of launch, scheduler; still read)
LAUNCHERS = ("slurm", "shell")  # (the scheduler inside: slurm, or shell = none, one run after another)
SCHEDULERS = ("slurm", "none")
BUILD_SYSTEMS = ("custom", "cmake", "make", "autotools", "meson")
SYSTEM_TABLES = ("cmake", "make", "autotools", "meson")


def run_table(r: dict | None, where: str = "run") -> dict:
  """A run table with the old names as the code has them: scheduler (slurm, none) as launcher (slurm, shell), launch
  as srun. Both names of one key: an error."""
  r = dict(r or {})
  for new, old in (("scheduler", "launcher"), ("launch", "srun")):
    if new in r and old in r:
      raise ValueError(f"{where}: {new} and {old} (its old name): only {new}")
  if "scheduler" in r:
    sched = r.pop("scheduler")
    r["launcher"] = "shell" if sched == "none" else sched
  if "launch" in r:
    r["srun"] = r.pop("launch")
  return r
BY_DEFAULT = "default"  # [codes.C.by.VAR.default]: for the machines whose VAR has no table of its own
BY_UNSET = "unset"  # [codes.C.by.VAR.unset]: for the machines (environments) that do not set VAR at all
SCALAR = (str, int, float, bool)
TYPES = {  # key: (check, what it should be)
  **{k: (lambda v: isinstance(v, str), "a string") for k in ("host", "root", "wrapper", "description", "path", "branch", "configure", "build", "install", "test", "test_wrapper",
                                                              "build_type", *PRE_KEYS)},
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
  "run": (lambda v: isinstance(v, dict), "a table [... .run] (scheduler, launch, env, sbatch, rank_wrapper, requires_run_env, parallel, vars)"),
  "launch": (lambda v: isinstance(v, str), "a string (the launch command, {launcher}: e.g. srun --cpu-bind=socket, mpirun -n {ntasks})"),
  "srun": (lambda v: isinstance(v, str), "a string (the launch command: its new name is launch)"),
  "build_target": (lambda v: isinstance(v, str) and "{build_target}" in v,
                   "shell lines with {build_target}, the targets a study builds (e.g. make -j {jobs} {build_target})"),
  "install_target": (lambda v: isinstance(v, str), "shell lines: the install step of a build of some targets ({build_target})"),
  "targets": (lambda v: isinstance(v, list) and all(isinstance(x, str) and re.fullmatch(TARGET_NAME, x) for x in v),
              "a list of target names, built instead of everything (e.g. [\"dslash_test\", \"invert_test\"]; [] = all of them)"),
  "build_targets": (lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v), "a list of target names (no longer used: targets)"),
  "test_target": (lambda v: isinstance(v, str) and "{test_target}" in v,
                  "shell lines with {test_target}, the test (a name or regex) a test run runs (e.g. ctest --test-dir {build} -R {test_target})"),
  "test_targets": (lambda v: isinstance(v, list) and all(isinstance(x, str) and x.strip() and "\n" not in x for x in v),
                   "a list of test names or regexes (e.g. [\"invert_test\", \"dslash_.*\"])"),
  "list_targets": (lambda v: isinstance(v, str), "shell lines that print the build targets (e.g. cmake --build {build} --target help)"),
  "list_tests": (lambda v: isinstance(v, str), "shell lines that print the tests (e.g. ctest --test-dir {build} -N)"),
  "scheduler": (lambda v: v in SCHEDULERS, " or ".join(SCHEDULERS)),
  "build_system": (lambda v: v in BUILD_SYSTEMS, " or ".join(f'"{x}"' for x in BUILD_SYSTEMS)),
  "cmake": (lambda v: isinstance(v, dict), "a table [... .cmake] (options, unset, compilers, *_flags, reset, generator, args, install, tests)"),
  "make": (lambda v: isinstance(v, dict), "a table [... .make] (variables, environment, cflags, …, targets, dir, install, tests)"),
  "autotools": (lambda v: isinstance(v, dict), "a table [... .autotools] (enable, with, variables, cflags, …, args, install, tests)"),
  "meson": (lambda v: isinstance(v, dict), "a table [... .meson] (options, c_args, …, args, backend, install, tests)"),
  "rank_wrapper": (lambda v: isinstance(v, str), "a string (a command between srun and the program, per rank)"),
  "sbatch": (lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v), "a list of sbatch options"),
  "requires_run_env": (lambda v: isinstance(v, list) and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z_]\w*", x) for x in v),
                       "a list of names of environment variables"),
  "launcher": (lambda v: v in LAUNCHERS, " or ".join(LAUNCHERS) + " (its new name: scheduler = slurm or none)"),
  "parallel": (lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 1,
               "a number, 1 or more (the shell launcher: how many runs at once on the machine, of all studies)"),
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
    self.study_patterns: list[Path] = []  # studies = [globs]: the study files (relative to the file that names them)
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
    from .buildsys import MACHINE_FLAGS, check_flags  # (here: buildsys uses this module)
    for name, m in self.machines.items():
      if "env" in m:
        raise ValueError(f"machines.{name}.env: env lines belong to an environment of the machine, "
                         f"[machines.{name}.envs.NAME] env = ... (every machine needs one; the machine keeps host, "
                         f"root, vars, wrapper, jobs, max_builds)")
      self.check_keys(m, MACHINE_KEYS, f"machines.{name}")
      if "flags" in m:
        check_flags(m["flags"], f"machines.{name}.flags")
      if isinstance(m.get("envs"), list):
        raise ValueError(f"machines.{name}.envs: tables [machines.{name}.envs.ENV] (env, vars, wrapper, jobs)")
      envs = m.get("envs") or {}
      if not envs:
        self.no_envs.append(name)
      for e, ec in envs.items():
        if not VARIANT_RE.fullmatch(e):
          raise ValueError(f"machines.{name}.envs: name {e!r}: {VARIANT_RULE}")
        self.check_keys(ec, ENV_KEYS, f"machines.{name}.envs.{e}")
        if "flags" in ec:
          check_flags(ec["flags"], f"machines.{name}.envs.{e}.flags")
        t = {k: v for k, v in m.items() if k != "envs"}
        fl = {k: list((m.get("flags") or {}).get(k, [])) + list((ec.get("flags") or {}).get(k, [])) for k in MACHINE_FLAGS}
        t["flags"] = {k: v for k, v in fl.items() if v}  # (the machine's, then the environment's)
        t["env"] = as_lines(ec.get("env"))
        t["vars"] = {**m.get("vars", {}), **ec.get("vars", {})}
        t.update({k: ec[k] for k in ("wrapper", "jobs") if k in ec})
        self.targets[f"{name}%{e}"] = dict(t, _machine=name, _env=e, _env_description=ec.get("description", ""),
                                           _env_run=ec.get("run", {}))
        self.check_keys(ec.get("run", {}), RUN_KEYS, f"machines.{name}.envs.{e}.run")
        run_table(ec.get("run"), f"machines.{name}.envs.{e}.run")
      self.check_keys(m.get("run", {}), RUN_KEYS, f"machines.{name}.run")
      run_table(m.get("run"), f"machines.{name}.run")
    env_names = {t["_env"] for t in self.targets.values() if t["_env"]}
    known = lambda m: m in self.machines or m in self.targets  # noqa: E731
    for name, c in self.codes.items():
      self.check_keys(c, CODE_KEYS, f"codes.{name}")
      if not c.get("path"):
        raise ValueError(f"codes.{name}: path (the local clone) is missing")
      self.check_keys(c.get("run", {}), RUN_KEYS, f"codes.{name}.run")
      run_table(c.get("run"), f"codes.{name}.run")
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
    for name, c in self.codes.items():  # (the [cmake], [make], … tables of its layers: checked; only with that build_system)
      for where, layer in self.code_tables(name):
        for sysk in SYSTEM_TABLES:
          if sysk in layer:
            if c.get("build_system", "custom") != sysk:
              raise ValueError(f"{where}.{sysk}: only with build_system = \"{sysk}\" in [codes.{name}]")
            from .buildsys import check_cmake, check_system  # (here: buildsys uses this module)
            (check_cmake if sysk == "cmake" else lambda t, w: check_system(sysk, t, w))(layer[sysk], f"{where}.{sysk}")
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
      if k not in ("machines", "codes", "include", "forges", "studies"):
        raise ValueError(f"{path.name}: unknown section {k!r} (machines, codes, include, forges, studies)")
    studies = data.get("studies", [])
    if not isinstance(studies, list) or not all(isinstance(x, str) for x in studies):
      raise ValueError(f"{path.name}: studies = [globs of study files], e.g. [\"~/studies/*/study.toml\"]")
    self.study_patterns += [path.parent / os.path.expanduser(x) for x in studies]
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
    c, variant = self.codes[code], base_variant(variant)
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
    base, inst, commit = split_instance(variant)
    if base not in self.variants(code):
      raise ValueError(f"{code} has no variant {base!r} (variants: {', '.join(self.variants(code))})")
    if inst is not None and not (recipe_id(variant) or commit):  # (VARIANT[]#COMMIT: a branch of a study)
      raise ValueError(f"{code}:{variant}: a study's build of a variant is VARIANT[+HASH], VARIANT[]#COMMIT or both")
    if machine not in self.machines_of(code, variant):
      raise ValueError(f"{code}:{variant} is not built on {machine}")

  def by_layers(self, code, machine) -> list[tuple]:
    """[(var, the machine's value, table key, layer)] of codes.C.by: for each var it chooses by, the
    table of the machine's value of that var (or the default table); a machine without the var: the unset table
    (or the default table)."""
    c, out = self.codes[code], []
    mvars = self.targets[machine].get("vars", {})
    for var, tables in c.get("by", {}).items():
      if var not in mvars:
        key = next((k for k in (BY_UNSET, BY_DEFAULT) if k in tables), None)
        if key:
          out.append((var, None, key, tables[key]))
          continue
        raise ValueError(f"codes.{code}.by.{var}: machine {machine} has no var {var} (add it to machines.{machine}.vars, "
                         f"or a [codes.{code}.by.{var}.{BY_UNSET}] or [codes.{code}.by.{var}.{BY_DEFAULT}] table)")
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

  def code_tables(self, code) -> list[tuple[str, dict]]:
    """[(its TOML table, layer)] of every layer of a code: itself, by, on, variants."""
    c = self.codes[code]
    return [(f"codes.{code}", c), *[(f"codes.{code}.by.{var}.{val}", l) for var, t in c.get("by", {}).items() for val, l in t.items()],
            *[(f"codes.{code}.on.{toml_name(m)}", l) for m, l in c.get("on", {}).items()],
            *[(f"codes.{code}.variants.{toml_name(v)}", l) for v, l in c.get("variants", {}).items()]]

  def layer_info(self, code, machine, variant) -> tuple[list[dict], list[dict]]:
    """(the layers of a build as render takes them, least specific first: the machine (or M%E), then those of
    layers(), each {name, table, file, why, empty}; the layers of the code that do not apply to it, and why not)."""
    c, base = self.codes[code], base_variant(variant)
    t = self.targets[machine]
    m, e = t["_machine"], t["_env"]
    mfile, cfile = str(self.origin[("machines", m)]), str(self.origin[("codes", code)])
    mvars, evars = self.machines[m].get("vars", {}), (self.machines[m].get("envs") or {}).get(e, {}).get("vars", {}) if e else {}
    out = [{"name": f"machine {m}" + (f", environment {e}" if e else ""), "table": f"machines.{m}" + (f".envs.{toml_name(e)}" if e else ""),
            "file": mfile, "why": "where it is built: its vars, wrapper, jobs and environment", "empty": False,
            "ref": ["machine", m, e]},
           {"name": f"code {code}", "table": f"codes.{code}", "file": cfile, "why": "the code built", "empty": False,
            "ref": ["code"]}]
    inactive = []
    chosen = {var: key for var, _, key, _ in self.by_layers(code, machine)}
    for var, val, key, _ in self.by_layers(code, machine):
      src = (f"environment {e} has vars.{var} = {text_of(evars[var])}" if var in evars
             else f"machine {m} has vars.{var} = {text_of(mvars[var])}" if var in mvars else f"machine {m} has no var {var}")
      out.append({"name": f"by {var} unset" if key == BY_UNSET else f"by {var}={key}", "table": f"codes.{code}.by.{var}.{key}", "file": cfile,
                  "why": src + (f" (no table of its own: {BY_DEFAULT})" if key == BY_DEFAULT and val is not None else ""), "empty": False,
                  "ref": ["by", var, key]})
    for var, tables in c.get("by", {}).items():
      for key in tables:
        if key != chosen.get(var):
          inactive.append({"name": f"by {var} unset" if key == BY_UNSET else f"by {var}={key}", "table": f"codes.{code}.by.{var}.{key}", "file": cfile,
                           "why": f"not this one: {var} is {text_of(t.get('vars', {}).get(var, '(not set)'))} on {machine}",
                           "ref": ["by", var, key]})
    on = c.get("on", {})
    out.append({"name": f"on {m}", "table": f"codes.{code}.on.{toml_name(m)}", "file": cfile, "why": "this build's machine",
                "empty": m not in on, "ref": ["on", m]})
    if machine != m:
      out.append({"name": f"on {machine}", "table": f"codes.{code}.on.{toml_name(machine)}", "file": cfile,
                  "why": "this build's environment", "empty": machine not in on, "ref": ["on", machine]})
    else:
      out.append({"name": "(no environment)", "table": "", "file": "", "why": "", "empty": True, "ref": None})
    for k in on:
      if k not in (m, machine):
        inactive.append({"name": f"on {k}", "table": f"codes.{code}.on.{toml_name(k)}", "file": cfile, "why": f"another machine than {machine}",
                         "ref": ["on", k]})
    vs = c.get("variants", {})
    out.append({"name": f"variant {base}", "table": f"codes.{code}.variants.{toml_name(base)}" if base != "default" else "", "file": cfile,
                "why": "this build's variant", "empty": base == "default" or base not in vs,
                "ref": ["variants", base] if base != "default" else None})
    for v in vs:
      if v != base:
        inactive.append({"name": f"variant {v}", "table": f"codes.{code}.variants.{toml_name(v)}", "file": cfile, "why": f"another variant than {base}",
                         "ref": ["variants", v]})
    return out, inactive

  def layer_names(self, code, machine, variant) -> list[str]:
    """What the layers of a build are, as the page shows them."""
    c = self.codes[code]
    names = ["code"] + [f"by {var} unset" if key == BY_UNSET else f"by {var}={val if val is not None else '(none)'}" + (" (default)" if key == BY_DEFAULT else "")
                        for var, val, key, _ in self.by_layers(code, machine)]
    for m in dict.fromkeys((base_of(machine), machine)):
      if m in c.get("on", {}):
        names.append(f"on {m}")
    if base_variant(variant) != "default":
      names.append(f"variant {base_variant(variant)}")
    return names

  def layers(self, code, machine, variant) -> list[dict]:
    """The settings of a build, least specific first: code, the tables of codes.C.by its machine's vars
    choose, code on the machine, code in the environment (M%E), variant."""
    c, variant = self.codes[code], base_variant(variant)
    on = c.get("on", {})
    return [c, *[layer for *_, layer in self.by_layers(code, machine)], on.get(base_of(machine), {}),
            on.get(machine, {}) if machine != base_of(machine) else {},
            c.get("variants", {}).get(variant, {}) if variant != "default" else {}]

  def needs(self, code, machine, variant) -> dict:
    """{code: variant} it is built against: the same variant if that code has it, else default."""
    out, variant = {}, base_variant(variant)  # (a study build: against the builds of its variant's needs)
    for layer in self.layers(code, machine, variant):
      if "needs" in layer:
        out = self.needs_of(layer)
    return {d: v or (variant if variant in self.variants(d) else "default") for d, v in out.items()}


def toml_name(k: str) -> str:
  """A key as a TOML table path writes it (quoted unless bare)."""
  return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k)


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
