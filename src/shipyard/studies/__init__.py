"""Studies: their definition (study.toml, and optional Python hooks), the runs it makes, and the scripts that run them.

A study is a directory with a study.toml, registered in the configuration (studies = [globs]). Nothing here touches the
database or the machines: runs.py does, with what this module works out."""

from __future__ import annotations
import copy
import hashlib
import importlib.util
import itertools
import json
import re
import shlex
import tomllib
from collections import Counter
from pathlib import Path

from ..config import SCHEDULERS, TARGET_NAME, Config, as_lines, run_table
from ..names import variant_dir
from ..capture import MANIFEST as CAPTURES, capture_problem
from ..params import instance_name, split_instance, value_text
from .keys import (STUDY_KEYS, JOB_KEYS, OUTPUT_KEYS, STD_FILES, EXTRACT_KEYS, EXTRACT_FILES, BIG_FILE, EXTRACT_HOW,
                   COMBINE, RUNTIME_USES, COMPILE_USES, REF_RE, USE_KEYS, USE_DEFAULT_TEXT, PROFILERS, PROFILE_KEYS,
                   PER_RANK, profile_command, ENV_NAME, NAME_RE, TRIAL, KEPT, split_key, kept_of, BUILD_NAME, STUDY_PH,
                   EXPR_IN, ANY_PH, EXPR_NAME, SCALING_KINDS, RUN_SCRIPT, SHARED_SCOPES, ENV_FILE, RESERVED_FILES,
                   OWN_OPTIONS, SHORT_OPTIONS, ALWAYS_COLLECT, ENV_TOKEN, ENV_PH, CODE_ENV_PH, BUILD_PH, SLOT_ENV_PH,
                   ONE_BUILD_PH, FINAL, FAILED, study_files)
from .values import (time_hours, zip_groups, parts_of, number, size_value, GRID_RE, grid_parts, counts_of,
                     time_hours_or_none, UNIT_PREFIX, UNIT_BASE, unit_scale, unit_factor, show_unit, column_keys,
                     set_columns, col_of, column_units, split_names, units_text, SPLIT_COL, list_text, RANGE_RE,
                     RANGE_MAX, range_values, has_range, axis_values, values_text, parse_list)
from .exprs import (DERIVE_FUNCS, GRID_FULL, GRID_LIT, REDUCE_FUNCS, PART_FUNCS, CALC_FUNCS, UnknownName, grid_text,
                    as_grid, calc_names, calc, check_calc, computed_order, expr_value, parse_expr, number_of, eval_expr,
                    check_derive, derive_values, row_env)
from .patches import source_path, PATCH_PH, patch_lines, patch_names, fill_patch, patch_file, study_sources
from .plots import (PLOT_SCALES, PLOT_NUMS, PLOT_CHOICES, PLOT_TEXT, PLOT_FLAGS, PLOT_PANEL, PLOT_KEYS, LINE_STYLES,
                    MARKER_STYLES, FUNC_KEYS, PLOT_FUNCS, SHOW_REPEATS, plot_expr, check_plots, plot_form,
                    plots_from_form)
from .script import (BLOCK_FOR, BLOCK_END, outside_blocks_of, script_blocks, block_names, SKIP_LINE, drop_skipped,
                     ph_names, script_header_end, sbatch_options, merge_options, resources_of, run_layers, merge_run,
                     run_dir_name, own_options, ph_tokens, job_script, uenv_start, uenv_run, uenv_of, env_file,
                     task_file, shell_runner, set_lines)
from .envs import (multi_inst, split_multi, build_slots, build_id, env_token, block_lines, codes_env_problem,
                   env_levels, LAUNCH_PH, other_code_problem, env_problem, env_block, put_env, unit_script)
from .extract import (check_extract, check_path, check_outputs, file_pattern, check_columns, glob_re, path_matches,
                      _LISTINGS, listing_cache, run_listing, run_files, pick_files, extract_metrics, point_metrics,
                      collect_globs, point_dir_of, point_rows, regex_group, csv_columns, csv_cells, where_text,
                      WHERE_TOKEN, WHERE_CMP, WHERE_NODES, cell_value, csv_where, csv_rows_where, extract_from)
from .results import (run_name, run_selected, is_warm, summary_csv, results_csv, write_if_changed, SIGNALS, WHY_RES,
                      log_order, log_files, failure_reason)
from .form import (STUDY_ORDER, SCRIPT_FILE, study_to_form, outputs_from_form, extract_from_form, study_from_form,
                   derive_from_form, profile_form, profile_from_form, jobs_from_form, study_toml)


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
