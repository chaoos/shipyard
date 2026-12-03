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

from .config import LAUNCHERS, PLACEHOLDER, RUN_KEYS, Config, as_lines
from .names import variant_dir
from .params import instance_name, parse_value, value_text

STUDY_KEYS = {"name", "description", "code", "variant", "targets", "commit", "repeats", "launcher", "hooks", "collect",
              "results", "command", "array_limit", "axes", "zip", "strong", "weak", "params", "resources", "run", "inputs",
              "extract"}
RESOURCE_KEYS = {"nodes", "ntasks", "ntasks_per_node", "cpus_per_task", "gpus_per_task", "gpus_per_node", "time", "mem"}
EXTRACT_KEYS = {"name", "file", "regex", "type", "match"}
NAME_RE = re.compile(r"[\w][\w.-]*")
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


def dims(v, where: str) -> list[int]:
  """4x4x2x2 (or a list) as whole numbers."""
  items = v if isinstance(v, list) else [x for x in re.split(r"[x\s,]+", str(v).strip()) if x]
  try:
    return [int(x) for x in items]
  except ValueError:
    raise ValueError(f"{where}: {value_text(v)} is not a list of whole numbers (e.g. 4x4x2x2)") from None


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
      raise ValueError(f"{self.name}: targets = [machines or MACHINE%ENV] where it runs")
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
    self.command = d.get("command")
    if not isinstance(self.command, str) or not self.command.strip():
      raise ValueError(f"{self.name}: command = the program to run, e.g. \"{{prefix}}/bin/qcd1 -i input.in\"")
    self.collect = d.get("collect", [])
    if not isinstance(self.collect, list) or not all(isinstance(x, str) for x in self.collect):
      raise ValueError(f"{self.name}: collect = [patterns of files in a run's directory to copy back]")
    self.results = self.dir / str(d.get("results", "results.csv"))
    self.array_limit = int(d.get("array_limit", 0) or 0)
    for k in ("axes", "zip", "strong", "weak", "params", "resources", "run", "inputs"):
      if not isinstance(d.get(k, {}), dict):
        raise ValueError(f"{self.name}: [{k}] must be a table")
    self.axes, self.zip = d.get("axes", {}), d.get("zip", {})
    for k, vals in {**self.axes, **self.zip}.items():
      if not re.fullmatch(r"[A-Za-z_]\w*", k):
        raise ValueError(f"{self.name}: axis {k!r}: a name (letters, digits, _)")
      if not isinstance(vals, list) or not vals:
        raise ValueError(f"{self.name}: axis {k} = [its values]")
    if set(self.axes) & set(self.zip):
      raise ValueError(f"{self.name}: {', '.join(set(self.axes) & set(self.zip))} in [axes] and in [zip]")
    if self.zip and len({len(v) for v in self.zip.values()}) > 1:
      raise ValueError(f"{self.name}: the axes in [zip] go together: they need the same number of values "
                       f"({', '.join(f'{k}: {len(v)}' for k, v in self.zip.items())})")
    for helper, keys in (("strong", {"lattice", "grid", "local"}), ("weak", {"lattice", "grid", "local"})):
      h = d.get(helper)
      if h and set(h) != keys:
        raise ValueError(f"{self.name}: [{helper}] has {', '.join(sorted(keys))} (names of point values, or a value for lattice/local)")
    bad = set(d.get("resources", {})) - RESOURCE_KEYS
    if bad:
      raise ValueError(f"{self.name}: [resources]: unknown {', '.join(sorted(bad))} (allowed: {', '.join(sorted(RESOURCE_KEYS))})")
    Config.check_keys(d.get("run", {}), RUN_KEYS, f"{self.name}: run")
    self.extract = d.get("extract", [])
    if not isinstance(self.extract, list):
      raise ValueError(f"{self.name}: [[extract]] tables (name, regex, file, type)")
    for e in self.extract:
      bad = set(e) - EXTRACT_KEYS
      if bad or not e.get("name") or not e.get("regex"):
        raise ValueError(f"{self.name}: [[extract]] needs name and regex (and maybe file, type, match): {e}")
      try:
        re.compile(e["regex"], re.M)
      except re.error as x:
        raise ValueError(f"{self.name}: extract {e['name']}: regex: {x}") from None
      if e.get("type", "float") not in ("float", "int", "str"):
        raise ValueError(f"{self.name}: extract {e['name']}: type = float, int or str")
      if e.get("match", "last") not in ("first", "last", "all"):
        raise ValueError(f"{self.name}: extract {e['name']}: match = first, last (default) or all")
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
  def points(self) -> tuple[list[dict], list[str]]:
    """([{"values", "key", "slug", "problem"}], problems): the product of [axes] with the rows of [zip], then the
    strong/weak helpers and the hooks."""
    names = list(self.axes)
    rows = list(zip(*self.zip.values())) if self.zip else [()]
    out, problems = [], []
    for combo in itertools.product(*self.axes.values()):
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
    """The strong and weak scaling helpers: strong: local = lattice / grid (per direction, must divide); weak:
    lattice = local * grid. Their values: names of point values, or values (4x4x4x4)."""
    for helper in ("strong", "weak"):
      h = self.data.get(helper)
      if not h:
        continue
      get = lambda k: p[h[k]] if isinstance(h[k], str) and h[k] in p else h[k]  # noqa: E731
      grid = dims(get("grid"), f"{helper}.grid")
      if helper == "strong":
        lat = dims(get("lattice"), f"{helper}.lattice")
        if len(lat) != len(grid):
          raise ValueError(f"strong: lattice {value_text(lat)} and grid {value_text(grid)} differ in length")
        if any(g <= 0 or n % g for n, g in zip(lat, grid)):
          raise ValueError(f"strong: lattice {value_text(lat)} does not divide by the grid {value_text(grid)}")
        out = [n // g for n, g in zip(lat, grid)]
        p[h["local"] if isinstance(h["local"], str) else "local"] = "x".join(map(str, out))
      else:
        loc = dims(get("local"), f"{helper}.local")
        if len(loc) != len(grid):
          raise ValueError(f"weak: local {value_text(loc)} and grid {value_text(grid)} differ in length")
        p[h["lattice"] if isinstance(h["lattice"], str) else "lattice"] = "x".join(str(n * g) for n, g in zip(loc, grid))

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
      out[k] = self.fill(v, p, f"params.{k}") if isinstance(v, str) else v
    return {k: parse_value(v, self.declared[k], f"params.{k}") for k, v in out.items()}

  def instance(self, variant: str, p: dict, commit: str | None) -> str:
    """The build a point runs: a parameter build of the variant (the code has parameters), else the variant."""
    if not self.declared:
      return variant
    return instance_name(variant, self.params_of(p), self.declared, commit if self.commit == "pin" else None)

  def fill(self, text, values: dict, where: str) -> str:
    def one(m):
      if m[1] not in values:
        raise ValueError(f"{where}: unknown placeholder {{{m[1]}}} (known: {', '.join(sorted(values))}; a shell variable is ${{NAME}})")
      return value_text(values[m[1]])
    return PLACEHOLDER.sub(one, str(text))

  def resources(self, values: dict) -> dict:
    """[resources] with the point's placeholders: numbers where they are numbers; ntasks worked out."""
    out = {}
    for k, v in self.data.get("resources", {}).items():
      t = self.fill(v, values, f"resources.{k}") if isinstance(v, str) else v
      out[k] = int(t) if isinstance(t, str) and t.isdigit() else t
    out["_given"] = sorted(out)  # (what becomes #SBATCH lines; nodes and ntasks below are for placeholders)
    out.setdefault("nodes", 1)
    if "ntasks" not in out and "ntasks_per_node" in out:
      out["ntasks"] = int(out["nodes"]) * int(out["ntasks_per_node"])
    out.setdefault("ntasks", 1)
    return out

  def node_hours(self, res: dict) -> float | None:
    h = time_hours(res.get("time"))
    return None if h is None else int(res.get("nodes", 1)) * h

  @staticmethod
  def sbatch_lines(res: dict) -> list[str]:
    opt = {"nodes": "--nodes", "ntasks": "--ntasks", "ntasks_per_node": "--ntasks-per-node", "cpus_per_task": "--cpus-per-task",
           "gpus_per_task": "--gpus-per-task", "gpus_per_node": "--gpus-per-node", "time": "--time", "mem": "--mem"}
    given = res.get("_given", list(res))
    return [f"{opt[k]}={res[k]}" for k in opt if k in given and str(res[k]) != ""]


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
  axes = list(study.axes) + list(study.zip)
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
