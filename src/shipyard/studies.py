"""Studies: their definition (study.toml, and optional Python hooks), the runs it makes, and the scripts that run them.

A study is a directory with a study.toml, registered in the configuration (studies = [globs]). Nothing here touches the
database or the machines: runs.py does, with what this module works out."""

from __future__ import annotations
import csv
import fnmatch
import glob
import os
import hashlib
import importlib.util
import io
import itertools
import json
import re
import shlex
import tomllib
from pathlib import Path

from .config import LAUNCHERS, RUN_KEYS, Config, as_lines
from .names import variant_dir
from .params import instance_name, parse_value, value_text

STUDY_KEYS = {"name", "description", "code", "variant", "targets", "commit", "repeats", "launcher", "hooks", "collect",
              "results", "array_limit", "axes", "zip", "scaling", "params", "script", "files", "extract",
              "command", "resources", "run", "inputs"}  # (the last four: studies written before the job script)
EXTRACT_KEYS = {"name", "file", "regex", "type", "match"}
NAME_RE = re.compile(r"[\w][\w.-]*")
# {name}, {code.name}, {name[0]} (a part of 4x4x2), and {{name}}: {name} as it is; never ${VAR} (the shell's)
STUDY_PH = re.compile(r"(?<!\$)\{\{([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?(?:\[\d+\])?)\}\}"
                      r"|(?<!\$)\{([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)(?:\[(\d+)\])?\}")
SCALING_KINDS = ("strong", "weak")
RUN_SCRIPT = "job.sh"  # (the job script of a run, in its directory)
RESERVED_FILES = {RUN_SCRIPT, "stdout", "stderr", "shipyard-run.txt", "shipyard.exit", "shipyard.started", "shipyard.cancel"}
# sbatch options of the job script that shipyard sets itself (an array per group of runs): left out
OWN_OPTIONS = {"--array", "--output", "--error", "--job-name", "--chdir", "--comment", "--parsable", "--wait", "--test-only"}
SHORT_OPTIONS = {"-N": "--nodes", "-n": "--ntasks", "-t": "--time", "-c": "--cpus-per-task", "-p": "--partition",
                 "-A": "--account", "-o": "--output", "-e": "--error", "-J": "--job-name", "-a": "--array", "-D": "--chdir",
                 "-G": "--gpus", "-q": "--qos", "-C": "--constraint", "-W": "--wait", "-w": "--nodelist", "-x": "--exclude"}
ALWAYS_COLLECT = ["stdout", "stderr", "shipyard-run.txt", "shipyard.exit"]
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


def counts_of(v, where: str) -> list[int]:
  """A count of the scaled resource: a whole number, or a grid (2x2x1: 4, split per direction)."""
  try:
    out = [int(x) for x in parts_of(v)]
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
  """The index of a script's first command: sbatch reads #SBATCH lines up to there."""
  for i, line in enumerate(lines):
    if line.strip() and not line.lstrip().startswith("#"):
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
      o = f"{name}={shlex.quote(val) if re.search(r'[\s\"\'$]', val) else val}" if eq else name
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
  """{nodes, ntasks, time} of sbatch options (what the node-hours are estimated from, and {nodes}, {ntasks})."""
  d = {}
  for o in opts:
    k, _, v = o.partition("=")
    d[k] = v.strip("\"'")
  whole = lambda x: int(re.match(r"\d+", x)[0]) if x and re.match(r"\d+", x) else None  # noqa: E731
  nodes = whole(d.get("--nodes")) or 1
  tpn = whole(d.get("--ntasks-per-node"))
  ntasks = whole(d.get("--ntasks")) or (nodes * tpn if tpn else nodes)
  return {"nodes": nodes, "ntasks": ntasks, "time": d.get("--time")}


def legacy_script(d: dict) -> str:
  """The job script of a study written before there was one: its [resources], [run] and command."""
  opt = {"nodes": "--nodes", "ntasks": "--ntasks", "ntasks_per_node": "--ntasks-per-node", "cpus_per_task": "--cpus-per-task",
         "gpus_per_task": "--gpus-per-task", "gpus_per_node": "--gpus-per-node", "time": "--time", "mem": "--mem"}
  res, run = d.get("resources", {}) or {}, d.get("run", {}) or {}
  lines = ["#!/bin/bash"] + [f"#SBATCH {o}={res[k]}" for k, o in opt.items() if str(res.get(k, "")) != ""]
  lines += [f"#SBATCH {o}" for o in run.get("sbatch", [])] + [""] + as_lines(run.get("env"))
  launch = [str(run["srun"]) if "srun" in run else "{srun}", str(run.get("rank_wrapper", "")), str(d.get("command") or "")]
  lines.append(" ".join(x for x in launch if x.strip()))
  return "\n".join(lines) + "\n"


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
    unknown = set(d) - STUDY_KEYS
    if unknown:
      raise ValueError(f"{self.path}: unknown key(s) {', '.join(sorted(unknown))} (allowed: {', '.join(sorted(STUDY_KEYS))})")
    self.name = str(d.get("name") or self.dir.name)
    if not NAME_RE.fullmatch(self.name):
      raise ValueError(f"{self.path}: name {self.name!r}: letters, digits, _, - and . (not first)")
    self.description = str(d.get("description", ""))
    self.code = d.get("code")
    if self.code not in cfg.codes:
      raise ValueError(f"{self.name}: code = {self.code!r} is not a code of the configuration (codes: {', '.join(cfg.codes)})")
    variants = d.get("variant", "default")
    self.variants = variants if isinstance(variants, list) else [variants]
    for v in self.variants:
      if v not in cfg.variants(self.code):
        raise ValueError(f"{self.name}: {self.code} has no variant {v!r} (variants: {', '.join(cfg.variants(self.code))})")
    targets = d.get("targets")
    if not isinstance(targets, list) or not targets or not all(isinstance(t, str) for t in targets):
      raise ValueError(f"{self.name}: choose where it runs (targets: machines, or MACHINE%ENV)")
    self.targets = {}  # variant -> [targets]
    for v in self.variants:
      built = cfg.machines_of(self.code, v)
      ts = []
      for t in targets:
        if t in cfg.targets:
          if t not in built:
            raise ValueError(f"{self.name}: {self.code}:{v} is not built on {t}")
          ts.append(t)
        elif t in cfg.machines:
          ts += [x for x in built if cfg.targets[x]["_machine"] == t]
        else:
          raise ValueError(f"{self.name}: no machine {t!r} (nor environment of one: MACHINE%ENV)")
      if not ts:
        raise ValueError(f"{self.name}: {self.code}:{v} is built on none of {', '.join(targets)}")
      self.targets[v] = list(dict.fromkeys(ts))
    self.commit = d.get("commit", "pin")
    if self.commit not in ("pin", "follow"):
      raise ValueError(f"{self.name}: commit = \"pin\" (the commit the study started with; default) or \"follow\" (the variant's)")
    self.repeats = d.get("repeats", 1)
    if not isinstance(self.repeats, int) or isinstance(self.repeats, bool) or self.repeats < 1:
      raise ValueError(f"{self.name}: repeats = a number (1 or more)")
    self.launcher = d.get("launcher")
    if self.launcher is not None and self.launcher not in LAUNCHERS:
      raise ValueError(f"{self.name}: launcher = {' or '.join(LAUNCHERS)}")
    self.collect = d.get("collect", [])
    if not isinstance(self.collect, list) or not all(isinstance(x, str) for x in self.collect):
      raise ValueError(f"{self.name}: collect = [patterns of files in a run's directory to copy back]")
    self.results = self.dir / str(d.get("results", "results.csv"))
    self.array_limit = int(d.get("array_limit", 0) or 0)
    for k in ("axes", "zip", "scaling", "params", "resources", "run", "inputs"):
      if not isinstance(d.get(k, {}), dict):
        raise ValueError(f"{self.name}: [{k}] must be a table")
    self.axes, self.zip = d.get("axes", {}), d.get("zip", {})
    for k, vals in {**self.axes, **self.zip}.items():
      if not re.fullmatch(r"[A-Za-z_]\w*", k):
        raise ValueError(f"{self.name}: value {k!r}: a name (letters, digits, _; not first a digit)")
      if not isinstance(vals, list) or not vals:
        raise ValueError(f"{self.name}: {k}: its values")
    if set(self.axes) & set(self.zip):
      raise ValueError(f"{self.name}: {', '.join(set(self.axes) & set(self.zip))} twice")
    if self.zip and len({len(v) for v in self.zip.values()}) > 1:
      raise ValueError(f"{self.name}: the paired values go together: they need as many values each "
                       f"({', '.join(f'{k}: {len(v)}' for k, v in self.zip.items())})")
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
        [number(y, f"{self.name}: scaling: size") for y in parts_of(x)]
      clash = {over, f"{over}_grid", "size", "local_size"} & (set(self.axes) | set(self.zip))
      if clash:
        raise ValueError(f"{self.name}: {', '.join(sorted(clash))}: a name the scaling gives already (rename the value)")
    # the job script: written by the page (a file of the study), or made of what was there before it
    if d.get("script"):
      try:
        self.script_text = (self.dir / str(d["script"])).read_text()
      except OSError as e:
        raise ValueError(f"{self.name}: the job script: {e}") from None
    elif d.get("command"):
      self.script_text = legacy_script(d)
    else:
      self.script_text = ""
    lines = self.script_text.splitlines()
    if script_header_end(lines) >= len(lines):
      raise ValueError(f"{self.name}: the job script runs nothing (e.g. {{srun}} {{prefix}}/bin/program)")
    for k in ("resources", "run", "inputs", "command"):
      if k in d and d.get("script"):
        raise ValueError(f"{self.name}: {k} and a job script: the job script has it")
    Config.check_keys(d.get("run", {}), RUN_KEYS, f"{self.name}: run")
    # the files of each run
    self.files = []
    rows = [{"name": k, "source": v} for k, v in d.get("inputs", {}).items()] + list(d.get("files", []))
    for f in rows:
      if not isinstance(f, dict) or not f.get("name") or not f.get("source") or set(f) - {"name", "source", "fill"}:
        raise ValueError(f"{self.name}: [[files]] name, source (a file of the study) and fill (true: the placeholders)")
      n = str(f["name"])
      if n.startswith(("/", "~")) or ".." in Path(n).parts:
        raise ValueError(f"{self.name}: file {n!r}: a name in the run's directory (e.g. input.txt)")
      if n in RESERVED_FILES:
        raise ValueError(f"{self.name}: file {n}: shipyard writes that one ({', '.join(sorted(RESERVED_FILES))})")
      if n in [x["name"] for x in self.files]:
        raise ValueError(f"{self.name}: file {n} twice")
      self.files.append({"name": n, "source": str(f["source"]), "fill": f.get("fill", True) is not False})
    self.extract = d.get("extract", [])
    if not isinstance(self.extract, list):
      raise ValueError(f"{self.name}: [[extract]] tables (name, regex, file, type)")
    for e in self.extract:
      bad = set(e) - EXTRACT_KEYS
      if bad or not e.get("name") or not e.get("regex"):
        raise ValueError(f"{self.name}: each result needs a name and a pattern (and maybe file, type, match): {e}")
      try:
        re.compile(e["regex"], re.M)
      except re.error as x:
        raise ValueError(f"{self.name}: result {e['name']}: the pattern: {x}") from None
      if e.get("type", "float") not in ("float", "int", "str"):
        raise ValueError(f"{self.name}: result {e['name']}: type = float, int or str")
      if e.get("match", "last") not in ("first", "last", "all"):
        raise ValueError(f"{self.name}: result {e['name']}: match = first, last (default) or all")
    self.declared = cfg.codes[self.code].get("params", {})
    self.hooks = self.load_hooks(d.get("hooks"))

  def load_hooks(self, name):
    """The study's Python hooks (optional): point(p) -> p or None, check(p) -> problem or None,
    extract(run_dir, p) -> {metric: value}."""
    if not name:
      return None
    f = self.dir / name
    if not f.exists():
      raise ValueError(f"{self.name}: hooks = {name!r}: no such file in {self.dir}")
    spec = importlib.util.spec_from_file_location(f"shipyard_study_{re.sub(r'\W', '_', self.name)}", f)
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

  # the points
  def lead_axes(self) -> dict:
    """The values the scaling goes through: {OVER: counts, size (strong) or local_size (weak): sizes}."""
    sc = self.scaling
    if not sc:
      return {}
    return {sc["over"]: sc["counts"], ("size" if sc["kind"] == "strong" else "local_size"): sc["size"]}

  def axis_names(self) -> list[str]:
    return list(self.lead_axes()) + list(self.axes) + list(self.zip)

  def points(self) -> tuple[list[dict], list[str]]:
    """([{"values", "key", "slug", "problem"}], problems): the scaling's counts and sizes, times the product of
    [axes], times the rows of [zip]; then what the scaling works out, and the hooks."""
    lead = self.lead_axes()
    names = list(lead) + list(self.axes)
    rows = list(zip(*self.zip.values())) if self.zip else [()]
    out, problems = [], []
    for combo in itertools.product(*lead.values(), *self.axes.values()):
      for row in rows:
        axes = dict(zip(names, combo)) | dict(zip(self.zip, row))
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
    if len(grid) > 1:
      p[f"{over}_grid"] = "x".join(map(str, grid))
    given = "size" if strong else "local_size"
    s = [number(x, given) for x in parts_of(p[given])]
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
  def params_of(self, p: dict) -> dict:
    """The compile-time parameters of a point: the point's values named like a declared parameter, then [params]
    (values, or text with the point's placeholders)."""
    if not self.declared:
      if self.data.get("params"):
        raise ValueError(f"[params]: {self.code} declares no parameters ([codes.{self.code}.params])")
      return {}
    out = {k: p[k] for k in self.declared if k in p}
    for k, v in self.data.get("params", {}).items():
      if k not in self.declared:
        raise ValueError(f"[params]: {k} is not a parameter of {self.code} (declared: {', '.join(self.declared)})")
      out[k] = self.fill(v, p, f"build parameter {k}") if isinstance(v, str) else v
    return {k: parse_value(v, self.declared[k], f"build parameter {k}") for k, v in out.items()}

  def instance(self, variant: str, p: dict, commit: str | None) -> str:
    """The build a point runs: a parameter build of the variant (the code has parameters), else the variant."""
    if not self.declared:
      return variant
    return instance_name(variant, self.params_of(p), self.declared, commit if self.commit == "pin" else None)

  @staticmethod
  def fill(text, values: dict, where: str, lenient=False) -> str:
    """The placeholders in text: {name}, {name[i]} (the i-th part of 4x4x2, from 0), {{name}} for {name} itself.
    lenient: unknown ones stay."""
    def one(m):
      if m[1] is not None:
        return "{" + m[1] + "}"
      name, idx = m[2], m[3]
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
    return STUDY_PH.sub(one, str(text))

  def script_of(self, values: dict, lenient=False) -> dict:
    """The job script of a run: {text (filled), sbatch (its options, without those shipyard sets), dropped (those),
    res {nodes, ntasks, time}, values (with {nodes} and {ntasks} of its #SBATCH lines, unless a point gives them)}."""
    lines = self.script_text.splitlines(keepends=True)
    i = script_header_end(lines)
    head = self.fill("".join(lines[:i]), values, "job script (#SBATCH lines)", lenient)
    opts, dropped = sbatch_options(head)
    res = resources_of(opts)
    vals = {"nodes": res["nodes"], "ntasks": res["ntasks"], **values}
    text = head + self.fill("".join(lines[i:]), vals, "job script", lenient)
    return {"text": text if text.endswith("\n") else text + "\n", "sbatch": opts, "dropped": dropped, "res": res,
            "values": vals}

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
  replaced, requires_run_env adds up."""
  out = {"env": [], "sbatch": [], "srun": None, "rank_wrapper": "", "launcher": None, "requires_run_env": []}
  for _, layer in layers:
    out["env"] += as_lines(layer.get("env"))
    out["sbatch"] += list(layer.get("sbatch", []))
    out["requires_run_env"] += [v for v in layer.get("requires_run_env", []) if v not in out["requires_run_env"]]
    for k in ("srun", "rank_wrapper", "launcher"):
      if k in layer:
        out[k] = layer[k]
  out["env"] = list(dict.fromkeys(out["env"]))
  return out


def run_dir_name(target: str) -> str:
  """A target as a directory name: daint%gnu: daint@gnu (no % in paths that sbatch reads)."""
  base, _, env = target.partition("%")
  return base + (f"@{variant_dir(env)}" if env else "")


def job_script(study: Study, a: dict) -> str:
  """The job script of an array (Slurm, or the shell launcher: then the #SBATCH lines are comments and it runs once
  per task). a: {id, jobdir, ntasks, target, sbatch: [options], env_sh, requires_run_env, launcher}."""
  q = shlex.quote
  jd = a["jobdir"]
  lines = ["#!/bin/bash", f"# shipyard: study {study.name}, {a['target']}, array {a['id']} ({a['ntasks']} runs)"]
  if a["launcher"] == "slurm":
    limit = f"%{study.array_limit}" if study.array_limit else ""
    lines += [f"#SBATCH --job-name=shipyard:{study.name}", f"#SBATCH --comment=study:{study.name}/{a['target']}/a{a['id']}",
              f"#SBATCH --array=0-{a['ntasks'] - 1}{limit}", f"#SBATCH --output={jd}/slurm-%a.out"]
    lines += [f"#SBATCH {o}" for o in a["sbatch"]]
  req = "".join(f'[ -n "${{{v}+x}}" ] || missing="$missing {v}"\n' for v in a["requires_run_env"])
  lines.append(f"""
# 1. the run's own settings (task table: tasks/INDEX.sh, sourced by the array index)
task=${{SLURM_ARRAY_TASK_ID:-${{SHIPYARD_TASK:-0}}}}
source {q(jd)}/tasks/$task.sh
mkdir -p "$RUN_DIR" && cd "$RUN_DIR" || exit 2
[ -e shipyard.cancel ] && {{ echo "cancelled $(date +%s)" > shipyard.exit; exit 0; }}
rm -f shipyard.exit
echo "$(date +%s) $(hostname)" > shipyard.started
exec > stdout 2> stderr
# 2. the environment of the build (its env.sh, from its snapshot)
source {q(a['env_sh'])}
# 3. the run environment: machine, environment, the codes it needs, the code, the study (per point)
shipyard_run_env
missing=
{req}if [ -n "$missing" ]; then
  echo "[shipyard] run environment: not set:$missing (requires_run_env)" >&2
  echo "3 $(date +%s)" > shipyard.exit; exit 3
fi
# 4. what is actually set, then the launch
{{ echo "launch: $SHIPYARD_LAUNCH"; echo "nodes: ${{SLURM_JOB_NODELIST:-$(hostname)}}"; [ -n "$SLURM_ARRAY_JOB_ID" ] && echo "job: ${{SLURM_ARRAY_JOB_ID}}_${{SLURM_ARRAY_TASK_ID}}"
  echo "modules: $(module -t list 2>&1 | tr '\\n' ' ')"; echo "--- environment"; env | sort; }} > shipyard-run.txt 2>/dev/null
eval "$SHIPYARD_LAUNCH"
rc=$?
echo "$rc $(date +%s)" > shipyard.exit
exit $rc
""")
  return "\n".join(lines)


def task_file(run: dict) -> str:
  """tasks/INDEX.sh: what a run of an array has of its own: its directory, its run environment (the run tables
  and the study's, with its values), the launch."""
  env = "\n".join("  " + l for l in run["run_env"]) or "  :"
  return (f"RUN_DIR={shlex.quote(run['run_dir'])}\n"
          f"shipyard_run_env() {{\n{env}\n}}\n"
          f"SHIPYARD_LAUNCH={shlex.quote(run['launch'])}\n")


def shell_runner(jobdir: str, n: int) -> str:
  """The shell launcher: the tasks of an array one after another (in a detached job of its own)."""
  return f"for i in $(seq 0 {n - 1}); do SHIPYARD_TASK=$i bash {shlex.quote(jobdir)}/job.sh; done\nexit 0\n"


def extract_metrics(study: Study, run_dir: Path, values: dict) -> tuple[dict, list[str]]:
  """({metric: value}, problems) from the collected files of a run: the [[extract]] regexes (the first group of the
  last match, or first, or all), then hooks.extract(run_dir, point)."""
  out, problems = {}, []
  for e in study.extract:
    files = sorted(f for f in run_dir.rglob("*") if f.is_file() and fnmatch.fnmatch(str(f.relative_to(run_dir)), e.get("file", "stdout")))
    found = []
    for f in files:
      try:
        text = f.read_text(errors="replace")
      except OSError:
        continue
      found += [m.group(1) if m.groups() else m.group(0) for m in re.finditer(e["regex"], text, re.M)]
    if not found:
      problems.append(f"{e['name']}: no match in {e.get('file', 'stdout')}")
      continue
    conv = {"float": float, "int": int, "str": str}[e.get("type", "float")]
    try:
      vals = [conv(x) for x in found]
    except ValueError:
      problems.append(f"{e['name']}: {found[-1]!r} is not a {e.get('type', 'float')}")
      continue
    out[e["name"]] = {"first": vals[0], "last": vals[-1], "all": vals}[e.get("match", "last")]
  try:
    more = study.hook("extract", run_dir, dict(values))
    if more:
      out.update(more)
  except ValueError as e:
    problems.append(str(e))
  return out, problems


def results_csv(study: Study, runs: list[dict]) -> str:
  """The results table: one row per finished run, with its point, provenance and metrics."""
  axes = study.axis_names()
  derived = sorted({k for r in runs for k in r["values"] if k not in axes})
  metrics = list(dict.fromkeys([e["name"] for e in study.extract] + [k for r in runs for k in r["metrics"]]))
  head = ["target", *axes, *derived, "repeat", "state", "build", "commit", "params", "fingerprint", "job", "nodes",
          "elapsed_s", "node_hours", *metrics]
  buf = io.StringIO()
  w = csv.writer(buf, lineterminator="\n")
  w.writerow(head)
  for r in runs:
    v, m = r["values"], r["metrics"]
    w.writerow([r["target"], *[value_text(v.get(k, "")) for k in axes + derived], r["rep"], r["state"], r["build"] or "",
                r["commit"] or "", r["params"] or "", r["fingerprint"] or "", r["job"] or "", r["nnodes"] or "",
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

STUDY_ORDER = ["name", "description", "code", "variant", "targets", "commit", "repeats", "launcher", "script", "collect",
               "hooks", "results", "array_limit"]
SCRIPT_FILE = "job.sbatch"  # (the job script, in the study's directory)


def list_text(vals) -> str:
  return ", ".join(value_text(v) for v in vals)


def parse_list(text: str) -> list:
  """Values as typed: separated by commas or new lines (or else spaces); numbers stay numbers."""
  text = str(text or "").strip()
  items = re.split(r"[,\n]+", text) if re.search(r"[,\n]", text) else text.split()
  out = []
  for x in (i.strip().strip("\"'") for i in items):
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
  variants = data.get("variant", "default")
  sc = data.get("scaling") or {}
  files = [{"name": k, "source": v, "text": read(v), "fill": True} for k, v in data.get("inputs", {}).items()]
  files += [{"name": f.get("name", ""), "source": f.get("source", ""), "text": read(f.get("source", "")),
             "fill": f.get("fill", True) is not False} for f in data.get("files", [])]
  return {
    "name": str(data.get("name", "")), "description": str(data.get("description", "")), "code": data.get("code", ""),
    "variants": variants if isinstance(variants, list) else [variants], "targets": list(data.get("targets", [])),
    "commit": data.get("commit", "pin"), "repeats": str(data.get("repeats", 1)), "launcher": data.get("launcher", ""),
    "collect": "\n".join(data.get("collect", [])), "results": str(data.get("results", "")),
    "array_limit": str(data.get("array_limit", "") or ""),
    "scaling": {"kind": sc.get("kind", ""), "over": sc.get("over", "nodes"), "counts": list_text(sc.get("counts", [])),
                "size": list_text(sc.get("size", []))},
    "axes": [{"name": k, "values": list_text(v), "zip": False} for k, v in data.get("axes", {}).items()]
            + [{"name": k, "values": list_text(v), "zip": True} for k, v in data.get("zip", {}).items()],
    "params": {k: value_text(v) for k, v in data.get("params", {}).items()},
    "script": read(data["script"]) if data.get("script") else legacy_script(data) if data.get("command") else "",
    "files": files,
    "extract": [{"name": e.get("name", ""), "regex": e.get("regex", ""), "file": e.get("file", ""),
                 "type": e.get("type", "float"), "match": e.get("match", "last")} for e in data.get("extract", [])],
    "hooks": read(data["hooks"]) if data.get("hooks") else "", "hooks_file": data.get("hooks", ""),
  }


def study_from_form(f: dict, old: dict | None = None) -> tuple[dict, dict]:
  """(the data of study.toml, {file in the study's directory: text}) of the page's form; old: the data so far (its
  file names stay)."""
  old = old or {}
  t = lambda k, src=f: str(src.get(k) or "").strip()  # noqa: E731
  data = {}
  if t("name") and t("name") != old.get("_dir"):
    data["name"] = t("name")
  if t("description"):
    data["description"] = t("description")
  data["code"] = t("code")
  vs = [v for v in f.get("variants") or [] if v] or ["default"]
  if vs != ["default"]:
    data["variant"] = vs[0] if len(vs) == 1 else vs
  data["targets"] = [x for x in f.get("targets") or [] if x]
  if t("commit") and t("commit") != "pin":
    data["commit"] = t("commit")
  if t("repeats"):
    if not t("repeats").isdigit() or int(t("repeats")) < 1:
      raise ValueError("repeats: a number (1 or more)")
    if int(t("repeats")) != 1:
      data["repeats"] = int(t("repeats"))
  if t("launcher"):
    data["launcher"] = t("launcher")
  files = {}
  script = str(f.get("script") or "").replace("\r\n", "\n")
  if not script.strip():
    raise ValueError("the job script: what each run runs (e.g. {srun} {prefix}/bin/program)")
  data["script"] = old.get("script") or SCRIPT_FILE
  files[data["script"]] = script if script.endswith("\n") else script + "\n"
  collect = [x.strip() for x in re.split(r"[,\n]+", t("collect")) if x.strip()]
  if collect:
    data["collect"] = collect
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
  axes, zipped = {}, {}
  for a in f.get("axes") or []:
    n = t("name", a)
    if not n:
      if t("values", a):
        raise ValueError("values without a name")
      continue
    if not re.fullmatch(r"[A-Za-z_]\w*", n):
      raise ValueError(f"{n!r}: a name (letters, digits, _; not first a digit)")
    if n in axes or n in zipped:
      raise ValueError(f"{n} twice")
    vals = parse_list(a.get("values"))
    if not vals:
      raise ValueError(f"{n}: its values")
    (zipped if a.get("zip") else axes)[n] = vals
  if axes:
    data["axes"] = axes
  if zipped:
    data["zip"] = zipped
  params = {k: str(v).strip() for k, v in (f.get("params") or {}).items() if str(v or "").strip()}
  if params:
    data["params"] = params
  rows, old_src = [], {x.get("name"): x.get("source") for x in old.get("files", [])} | dict(old.get("inputs", {}))
  for row in f.get("files") or []:
    n = t("name", row)
    if not n:
      if t("text", row):
        raise ValueError("a file without a name")
      continue
    if n.startswith(("/", "~")) or ".." in Path(n).parts:
      raise ValueError(f"file {n!r}: a name in the run's directory (e.g. input.txt)")
    if n in [r["name"] for r in rows]:
      raise ValueError(f"file {n} twice")
    src = t("source", row) or old_src.get(n) or f"files/{n}"
    if src in files:
      src = f"files/{n}"
    item = {"name": n, "source": src}
    if row.get("fill") is False:
      item["fill"] = False
    rows.append(item)
    files[src] = str(row.get("text") or "")
  if rows:
    data["files"] = rows
  ex = []
  for e in f.get("extract") or []:
    if not t("name", e) and not t("regex", e):
      continue
    if not t("name", e) or not t("regex", e):
      raise ValueError("each result needs a name and a pattern")
    item = {"name": t("name", e), "regex": str(e.get("regex"))}
    if t("file", e) and t("file", e) != "stdout":
      item["file"] = t("file", e)
    if t("type", e) and t("type", e) != "float":
      item["type"] = t("type", e)
    if t("match", e) and t("match", e) != "last":
      item["match"] = t("match", e)
    ex.append(item)
  if ex:
    data["extract"] = ex
  if str(f.get("hooks") or "").strip():
    src = t("hooks_file") or old.get("hooks") or "hooks.py"
    data["hooks"] = src
    files[src] = str(f["hooks"]).rstrip() + "\n"
  return data, files


def study_sources(data: dict) -> set[str]:
  """The files of a study's directory that its study.toml names (job script, files, hooks)."""
  out = set(data.get("inputs", {}).values()) | {x.get("source") for x in data.get("files", []) if x.get("source")}
  return out | {data[k] for k in ("script", "hooks") if data.get(k)}


def study_toml(data: dict) -> str:
  from .forms import toml_key, toml_value
  lines = [f"{toml_key(k)} = {toml_value(data[k], multiline=True)}" for k in STUDY_ORDER if k in data]
  for t in ("scaling", "axes", "zip", "params"):
    if data.get(t):
      lines += ["", f"[{t}]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in data[t].items()]
  for t in ("files", "extract"):
    for e in data.get(t, []):
      lines += ["", f"[[{t}]]"] + [f"{toml_key(k)} = {toml_value(v)}" for k, v in e.items()]
  return "\n".join(lines) + "\n"
