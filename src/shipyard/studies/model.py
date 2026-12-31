"""A study as its study.toml defines it: class Study, read and checked when it is made."""

from __future__ import annotations
import re
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

from ..config import SCHEDULERS
from ..capture import capture_problem
from .keys import (STUDY_KEYS, STD_FILES, COMBINE, NAME_RE, ANY_PH, SCALING_KINDS, SHARED_SCOPES, RESERVED_FILES,
                   ALWAYS_COLLECT)
from .values import zip_groups, number, grid_parts, counts_of, axis_values
from .exprs import computed_order, check_calc, check_derive
from .plots import SHOW_REPEATS, check_plots
from .script import script_header_end
from .envs import build_id, env_problem
from .by import check_by_names
from .extract import check_extract, check_outputs, check_columns, collect_globs
from .views import StudyViews
from .checks import OTHER_DIR, StudyChecks
from .points import StudyPoints
from .build import StudyBuild
from .old import StudyOld
from .never import StudyNever
from .steps import StudySteps

if TYPE_CHECKING:
  from ..config import Config


class Study(StudyViews, StudyChecks, StudyPoints, StudyBuild, StudyOld, StudyNever, StudySteps):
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
    self.runs_dir = self.dir / "runs"  # (its runs' files copied back; on the machines: <root>/studies/NAME/runs)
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
        check_calc(ANY_PH.sub("1", self.tasks), "tasks")  # (checked: placeholders and arithmetic)
      except ValueError as e:
        raise ValueError(f"{self.path}: {e}") from None
    # the codes it runs (code = [several]: a run of each, its value {code}, unless in one run; variants and job
    # script per code), the variants of each, and where each is built of the targets
    codes = d.get("code")
    self.codes = list(dict.fromkeys(codes)) if isinstance(codes, list) else [codes]
    for c in self.codes or [None]:
      if c not in cfg.codes:
        raise ValueError(f"{self.name}: code = {c!r} is not a code of the configuration (codes: {', '.join(cfg.codes)})"
                         f"{cfg.unknown('codes', c)}")
    self.code, self.multi, self.view_code, self.base = self.codes[0], len(self.codes) > 1, None, None
    self.group, self.unit, self.group_codes, self.several = None, None, None, set()  # (a group's view: group_view)
    self.own_scripts = False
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
            raise ValueError(f"{self.name}: no machine {t!r} (nor environment of one: MACHINE%ENV){cfg.unknown('machines', t)}")
        if not ts:
          raise ValueError(f"{self.name}: {c}:{v} is built on none of {', '.join(targets)}")
        self.targets_of[c][v] = list(dict.fromkeys(ts))
    self.variants, self.targets = self.variants_of[self.code], self.targets_of[self.code]  # variant -> [targets]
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
    # {global_size}: the scaling's whole problem, {size} its name of before (alias_size); a value of the study of that name wins
    self.size_alias = bool(sc) and "global_size" not in {*self.axes, *self.zip, *self.computed}
    # the job script: written by the page (a file of the study), or made of what was there before it
    # the builds (CODE:VARIANT) and those that share runs (run_groups = [[…], …], a run has a build of each; one_run =
    # ["code"] of before: all of them); the others run alone
    self.builds = [(c, v) for c in self.codes for v in self.variants_of[c]]
    # a study of data points ([[step]], studies/steps.py): step scripts instead of job scripts, groups, values in one run
    self.data_points, self.steps, self.setup, self.sbatch, self.job_time, self.step_problems = "step" in d, [], "", [], None, {}
    self.machine_rows, self.core_dumps = [], "off"
    if self.data_points:
      self.read_points_kind(d, cfg)
    else:
      self.read_runs_kind(d)
    self.read_rest(d, cfg)

  def read_runs_kind(self, d: dict):
    """A study of runs (a job script, run groups, values in one run): its job scripts read."""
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
    # the job scripts of some machines ([[job]]): each a study of its own as their runs see it (job_study); the
    # study's own job script: of the other machines
    self.job, self.root, self.script_file, self._jobs, self.jobs = 0, None, None, {}, []
    self.jobs = self.check_jobs(d.get("job", []))
    self.read_scripts(sc, f" for {self.job_label(0)}" if self.jobs else "")

  def read_rest(self, d: dict, cfg: Config):
    """What both kinds have: files, patches, the build, profile, outputs, extracts, plots …"""
    # the files of each run
    self.files = []
    rows = list(d.get("files", []))
    for f in rows:
      if not isinstance(f, dict) or not f.get("name") or not f.get("source") or set(f) - {"name", "source", "fill", "code", "step"}:
        raise ValueError(f"{self.name}: [[files]] name, source (a file of the study) and fill (true: the placeholders); code, step: of those only")
      n = str(f["name"])
      if n.startswith(("/", "~")) or ".." in Path(n).parts:
        raise ValueError(f"{self.name}: file {n!r}: a name in the run's directory (e.g. input.txt)")
      if n in RESERVED_FILES:
        raise ValueError(f"{self.name}: file {n}: shipyard writes that one ({', '.join(sorted(RESERVED_FILES))})")
      fc, fs = self.code_key(f, f"file {n}"), self.step_key(f, f"file {n}")
      if any(x["name"] == n and (fc is None or x.get("code") in (None, fc)) and (fs is None or x.get("step") in (None, fs)) for x in self.files):
        raise ValueError(f"{self.name}: file {n} twice")
      self.files.append({"name": n, "source": str(f["source"]), "fill": f.get("fill", True) is not False} | ({"code": fc} if fc else {})
                        | ({"step": fs} if fs else {}))
    self.patches = self.check_patches(d.get("patch", []))
    self.build = self.read_build(d)  # (the changes to the build of each code: [build], build_target of before)
    self.read_uses(d.get("use", []), set(d.get("build") or {}) if self.multi else {self.code} if d.get("build") else set())  # ([[use]], of before)
    self.profile = self.check_profile(d.get("profile"))
    if self.data_points:
      self.check_machine_profiles()
    self.named = set(self.collect)  # (the patterns the study asks for itself, not only its profiler's: helpers.py reports_left)
    for pat in (self.profile or {}).get("collect", []):
      if pat not in self.collect:
        self.collect.append(pat)
    own = [(s["name"], o) for s in self.steps for o in s["output_rows"]]  # ([[step.output]]: a step's own, after the study's)
    self.outputs = check_outputs(list(d.get("output", [])) + [o for _, o in own], self.name, [f["name"] for f in self.files])
    for o, (st, _) in zip(self.outputs[len(self.outputs) - len(own):], own):
      o["step"] = st
    self.output_paths = {k: o["path"] for o in self.outputs for k in (o.get("there"), o["name"]) if k}  # (in the run's directory; one written elsewhere by its path too)
    self.output_there = {k: o["there"] for o in self.outputs if "there" in o for k in (o["there"], o["name"])}
    self.whens = self.check_whens(cfg)  # ({output: its condition (When)}: copied back only where it holds)
    self.step_whens = self.check_step_whens() if self.steps else {}  # ({step: its condition}: its data points only where it holds)
    self.never = self.check_never(d.get("never", []), cfg)  # (points a machine will not take: never run, studies/never.py)
    sure = {k for o in self.outputs if o["name"] not in self.whens for k in (o["name"], o.get("there"), o["path"]) if k}
    self.when_of = {k: self.whens[o["name"]] for o in self.outputs if o["name"] in self.whens for k in (o["name"], o.get("there"), o["path"]) if k and k not in sure}
    self.extract = check_extract(d.get("extract", []), self.name, self.output_paths)
    for e in self.extract:  # (code, step: taken from that code's (step script's) runs only; a name taken of each is one column)
      self.code_key(e, e["name"])
      if self.step_key(e, e["name"]):
        e["step"] = e["step"].strip()
    files = list(STD_FILES) + [o["name"] for o in self.outputs]
    keep = d.get("keep", files)  # (the files also in the results folder; default: all)
    if not isinstance(keep, list) or any(not isinstance(k, str) or k not in files for k in keep):
      raise ValueError(f"{self.name}: keep = [the files also kept in the results folder: {', '.join(files)}]")
    self.keep = list(dict.fromkeys(keep))
    self.derive_cols = check_derive(d.get("derive", []), self.name)
    for x in self.derive_cols:
      self.step_key(x, f"derived column {x['name']}")
    check_columns(self.extract, self.derive_cols, self.codes, self.name)  # (a name of values taken and derived columns: once, or of each code)
    check_by_names(self.extract, self.derive_cols, {*self.value_names(), *self.computed}, self.name)
    self.plots = check_plots(d.get("plot", []), self.name)
    self.show_repeats = d.get("show_repeats", "repeats")  # (the runs Plot, Results and Post-process use: SHOW_REPEATS)
    if self.show_repeats not in SHOW_REPEATS:
      raise ValueError(f"{self.name}: show_repeats = {' | '.join(repr(x) for x in SHOW_REPEATS)} (the runs the plots, results and "
                       "Post-process of the page use: without the warm-up repeats, only those, or both)")
    self.combine = str(d.get("combine", "") or "")
    self.only = d.get("only", [])  # (leave_out, of before: not read any more: a run that is not to count says so itself)
    if not isinstance(self.only, list) or not all(isinstance(x, str) and x.strip() for x in self.only):
      raise ValueError(f"{self.name}: only = [the runs, as MACHINE/POINT/rN, or patterns]")
    if self.combine and self.combine not in COMBINE:
      raise ValueError(f"{self.name}: combine = {', '.join(COMBINE)} (the repeats of a point: results/summary.csv)")
    taken = list(dict.fromkeys([e["name"] for e in self.extract] + [x["name"] for x in self.derive_cols]))
    twice = sorted(set(taken) & set(self.keep))
    if twice:
      raise ValueError(f"{self.name}: {', '.join(twice)}: a column twice (values taken, derived columns, files kept)")
    cond = []  # ((its condition, path, pattern) of an output copied back only where its condition holds, and of the values taken from it)
    for o in self.outputs:
      try:
        self.check_ph(o.get("there") or o["path"], f"output file {o['name']}: {o.get('there') or o['path']!r}", ("repeat",) if "there" in o else ())
      except ValueError as x:
        raise ValueError(f"{self.name}: {x}") from None
      for glob_pat in collect_globs(o["path"]):
        self.named.add(glob_pat)
        if o["name"] in self.whens:
          cond.append((self.whens[o["name"]], o["path"], glob_pat))
        elif glob_pat not in ALWAYS_COLLECT + self.collect:
          self.collect.append(glob_pat)
    self.extract_stale = self.stale_extract(self.extract)  # (a placeholder of a value no longer there: no value, not an error)
    self.extract_elsewhere = {i for i, e in enumerate(self.extract) if self.data_points  # (a file of another point's directory: never here)
                              and OTHER_DIR.match(self.output_paths.get(e.get("file") or "stdout", e.get("file") or "stdout"))}
    for i, e in enumerate(self.extract):  # (the files values are taken from: copied back, a placeholder as any name; of an output's: as it is)
      if i in self.extract_elsewhere:
        continue
      f = e.get("file") or "stdout"
      pat = self.output_paths.get(f, f)
      for glob_pat in collect_globs(pat):
        self.named.add(glob_pat)
        if f in self.when_of:
          cond.append((self.when_of[f], pat, glob_pat))
        elif glob_pat not in ALWAYS_COLLECT + self.collect:
          self.collect.append(glob_pat)
    self.collect_if = []  # ([(When, path, [patterns])]: copied back of a point where it is not False; one copied back anyway: not here)
    for w, path, g in cond:
      if g in ALWAYS_COLLECT + self.collect:
        continue
      x = next((x for x in self.collect_if if x[0] is w and x[1] == path), None)
      if x is None:
        self.collect_if.append(x := (w, path, []))
      if g not in x[2]:
        x[2].append(g)
    self.hooks = self.load_hooks(d.get("hooks"))
    self.recipes = {}  # (the recipes of the instances worked out: shipyard.runs keeps them)
    self.source_checks = []  # (whether the scripts of the code it uses are in its repository: shipyard.runs looks)
    if self.data_points:
      return
    self.one_run_names = [n for n in d.get("one_run", []) if n != "code"] if isinstance(d.get("one_run", []), list) else d.get("one_run")
    self.check_scripts()
    for k in range(1, len(self.jobs) + 1):
      j = self.job_study(k)
      if j.script_problem and not self.script_problem:
        self.script_problem = j.script_problem

  def check_scripts(self):
    """The job scripts as the values in one run and the run groups need them; the problems of each (script_problem:
    the first; its runs are not submitted while there is one)."""
    solo = self.solo
    self.views = {}
    with self.job_named(unit=self.code):
      self.check_one_run(self.one_run_names, script=solo[:1] == [self.code])
    for c in solo:  # (each code's job script of its builds that run alone: checked as the first's)
      if c != self.code:
        with self.job_named(unit=c):
          self.view(c).check_one_run(self.one_run_names)
    self.script_problems = {c: env_problem(self.view(c).script_text, self.codes, c) or capture_problem(self.view(c).script_text)
                            or self.view(c).one_run_problem() for c in solo}
    self.group_problems = {k: self.group_view(k).script_problem for k in range(len(self.groups))}  # (each group's job script)
    self.script_problem = None  # (its runs are not submitted while there is one)
    for u, x in [*self.script_problems.items(), *self.group_problems.items()]:
      if x and not self.script_problem:
        name = self.group_name(u) if isinstance(u, int) else u
        self.script_problem = self.job_said(f"{name}: {x}" if len(self.units) > 1 and not self.own_scripts else x, True, u)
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
    self.own_scripts = len(self.units) > 1 and (isinstance(sc, dict) or any(g["file"] for g in self.groups))  # (one per code and run group: unit_said)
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
