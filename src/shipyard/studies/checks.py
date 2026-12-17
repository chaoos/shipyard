"""The study's checks: uses, profile, patches, hooks, values in one run."""

from __future__ import annotations
import hashlib
import importlib.util
import json
import re
import shlex
from pathlib import Path

from ..capture import code_lines
from ..config import as_lines
from ..outputs import ends_in_exec
from ..params import split_instance, value_text
from .keys import (RUNTIME_USES, COMPILE_USES, USE_KEYS, USE_DEFAULT_TEXT, PROFILERS, PROFILE_KEYS, PROFILE_RUNS, PER_RANK,
                   profile_command, ENV_NAME, RESERVED_FILES, ANY_PH)
from .exprs import calc_names
from .patches import source_path, fill_patch, patch_names
from .script import script_blocks, block_names, ph_names, script_header_end
from .envs import build_id, unit_script
from .extract import VAR_RE, where_text
from .values import point_values, row_points
from .results import run_selected
from .when import When, WhenError, run_res, when_env


# in the path of an output file: what each run has of its own ($(mktemp -d), its job's id; an array's id with its task's)
RUNS_OWN = re.compile(r"\$\(|`|\$\$|\$\{?(?:RANDOM|BASHPID|SLURM_JOB_?ID)\b|\$\{?SLURM_ARRAY_JOB_ID\b.*\$\{?SLURM_ARRAY_TASK_ID\b"
                      r"|\$\{?SLURM_ARRAY_TASK_ID\b.*\$\{?SLURM_ARRAY_JOB_ID\b")


def set_vars(path: str, scripts: list[str]) -> str:
  """An output file's path with the shell variables the job scripts set as they set them (several times: all of them)."""
  def one(m):
    got = [x for t in scripts for _, ln in code_lines(t)
           for x in re.findall(rf"""(?:^|[\s;&|(]){m[1] or m[2]}=((?:"[^"]*"|'[^']*'|\$\([^)]*\)|`[^`]*`|[^\s;&|"'])*)""", ln)]
    return " ".join(dict.fromkeys(got)) or m[0]
  for _ in range(5):  # (one set from another)
    path, was = VAR_RE.sub(one, path)[:2000], path
    if path == was:
      break
  return path


class StudyChecks:
  """Study: the checks of uses, profile, patches and one-run values; the recipe, the hooks."""

  def check_ph(self, text: str, where: str, more=()):
    """A text's placeholders checked: each a value of the study ({N}, {N[0]}; more: these too), or arithmetic of them
    ({prod(N)})."""
    vals = {**{n: "1x1x1x1x1x1x1x1" for n in self.value_names()}, "point_dir": "p", **dict.fromkeys(more, "1")}
    for m in ANY_PH.finditer(text):
      opts = sorted(n for n in ph_names(m[0]) if n.startswith("sbatch:"))
      if opts:
        raise ValueError(f"{where}: unknown placeholder {{{opts[0]}}}: an sbatch option of the configuration goes in the job script, the "
                         "input files, tasks per run and computed values; here only the study's values")
      try:
        self.fill(m[0], vals, where)
      except ValueError as e:
        if not re.search(r"divi|grids of|part\(s\)|\[i\]", str(e)):  # (with the run's own values it may well work out)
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
        pat = self.output_there.get(f) or self.output_paths.get(f, f)  # (one written elsewhere: by its path there)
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
        raise ValueError(self.job_said(f"{self.name}: values are used as flags, but the job script{self.unit_said(c) or (' of ' + c if self.multi else '')} has no "
                                       f"{{args}} (where they go: e.g. {{launcher}} {{prefix}}/bin/program {{args}})"))

  def check_profile(self, d) -> dict | None:
    """[profile]: tool (nsys, ncu, custom), command (the whole: the tool and its options; empty: the tool's default;
    before, options: the tool's, custom: the whole), setup (shell lines before the run, e.g. module load
    nsight-systems), collect (more report patterns). Every run is profiled; runs (of before: first, only repeat 1;
    all) is read and not used: old_runs, what it said (a note: profile_notes)."""
    if not d:
      return None
    if not isinstance(d, dict) or set(d) - PROFILE_KEYS:
      raise ValueError(f"{self.name}: [profile]: tool, command, setup, collect")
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
    collect = d.get("collect", [])
    if not isinstance(collect, list) or not all(isinstance(x, str) for x in collect):
      raise ValueError(f"{self.name}: profile: collect = [patterns of its reports]")
    without = next((c for c, x in self.scripts.items() if "{profile}" not in x), None)
    if without is not None:
      raise ValueError(self.job_said(f"{self.name}: a profiler is chosen, but the job script has no {{profile}} (where it goes: between "
                                     f"the launcher and the program, e.g. {{launcher}} {{profile}} {{prefix}}/bin/program)", unit=without))
    return {"tool": tool, "text": command, "setup": as_lines(d.get("setup")), **({"old_runs": d["runs"]} if "runs" in d else {}),
            "collect": list(dict.fromkeys(PROFILERS[tool]["collect"] + collect)), "command": command, "exe": exe}

  def run_in(self, target, slug, rep) -> bool:
    """Whether the run is in the results (results.csv, summary.csv; only: Post-process)."""
    return run_selected(self.only, target, slug, rep)

  def profile_warnings(self, runs: list[dict], launchers: dict) -> list[str]:
    """profile_warnings_of each job script's runs (several: each said of which)."""
    jobs = self.all_jobs()
    if len(jobs) == 1:
      return self.profile_warnings_of(runs, launchers)
    out = []
    for j in jobs:
      mine = [r for r in runs if self.job_of(r["target"]) == j.job]
      for w in j.profile_warnings_of(mine, {t: x for t, x in launchers.items() if self.job_of(t) == j.job}):
        out.append(j.job_said(w, True))
    return out

  def profile_warnings_of(self, runs: list[dict], launchers: dict) -> list[str]:
    """What may go wrong with the profiler's reports (runs: of the plan, {target, res, problem}; launchers: of
    each target): a rank number only Slurm's srun sets, on a machine without it; ranks writing the same report. After
    the notes (profile_notes)."""
    pr, out = self.profile, self.profile_notes()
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
        if not r.get("problem") and n > 1:
          many[r["target"]] = max(n, many.get(r["target"], 0))
      if many:
        out.append(f"the profiler's report has no part per rank in its name, and runs have several tasks "
                   f"({', '.join(f'{t}: {n}' for t, n in many.items())}): the ranks write the same report, over each other "
                   f"(e.g. %p, the process's id, in its name)")
    return out

  # the conditions of output files (when): of which points they are copied back
  def check_whens(self, cfg) -> dict:
    """{an output's name: its condition (When)}; one that cannot be read, or names a code or machine the study has not: an
    error. A code, machine or target by its id or title (a value of the study of that name: as it is)."""
    targets = list(dict.fromkeys(t for c in self.codes for ts in self.targets_of[c].values() for t in ts))
    machines = list(dict.fromkeys(t.partition("%")[0] for t in targets))
    names = [*self.value_names(), *self.computed]
    known = {"code": ("code", {**{cfg.title("codes", c): c for c in self.codes}, **{c: c for c in self.codes}}),
             "machine": ("machine", {**{cfg.title("machines", m): m for m in machines}, **{m: m for m in machines}}),
             "target": ("machine%environment", {**{cfg.target_title(t): t for t in targets}, **{t: t for t in targets}})}
    self.when_names, self.when_known = names, {k: v for k, v in known.items() if k not in set(names) - set(self.lead_values())}
    return {o["name"]: self.make_when(o["when"], f"{self.name}: output file {o['name']}: when") for o in self.outputs if "when" in o}

  def make_when(self, text, where="when") -> When:
    """A condition of an output file (When) of the names of the study's runs."""
    return When(text, self.when_names, self.when_known, where)

  def plan_when_env(self, r, k=None) -> dict:
    """The names a condition reads (when_env) of a run of the plan (runs_of), of its point k (values in one run) or its own."""
    x = r["point"]["subs"][k] if k is not None else r["point"]
    vals = {**x["values"], **(r.get("computed") or {}), **(((r.get("sub_computed") or [])[k:k + 1] or [None])[0] or {} if k is not None else {})}
    try:
      branch = self.ref_of(x["values"])
    except ValueError:
      branch = None
    return when_env(vals, x["values"].get("code") or r.get("code") or self.code, x["values"].get("variant") or (r["variant"] if r.get("code") else None),
                    branch, r["target"], r.get("res"), r.get("rep"))

  def row_when_env(self, r, x, branch=None) -> dict:
    """when_env of a row of runs r, of its point x (point_rows); branch: its build's, where no value gives it."""
    vals = {**point_values(x), **json.loads(x.get("computed") or "{}")}
    try:
      branch = self.ref_of(vals) or branch
    except ValueError:
      pass
    inst = str(r["variant"] or "")
    code = (r["code"] if "code" in r.keys() else None) or vals.get("code") or (self.base or self).code
    return when_env(vals, code, vals.get("variant") or (split_instance(inst)[0] if inst and "|" not in inst else None), branch, r["target"],
                    run_res(json.loads(r["run_env"] or "{}")), r["rep"])

  @staticmethod
  def holds(w, env, said=None):
    """A condition at a point: True, False, None (not known; one that cannot be worked out there: said, a list, gets why)."""
    try:
      return w.test(env)
    except WhenError as e:
      if said is not None:
        said.append(str(e))
      return None

  def plan_points(self, r, path=None, said=None) -> list:
    """The points of a run of the plan (each {slug, values}) that have the output file of path (one whose condition is not False)."""
    pts = r["point"].get("subs") or [r["point"]]
    w = self.when_of.get(path) if path else None
    if w is None:
      return pts
    subs = bool(r["point"].get("subs"))
    return [x for k, x in enumerate(pts) if self.holds(w, self.plan_when_env(r, k if subs else None), said) is not False]

  def when_counts(self, runs: list[dict]) -> dict:
    """{an output's name: [of how many runs of the plan it is copied back, of how many]} of those with a condition (a run
    of several points: if of one of them; not known, or not worked out there: copied back)."""
    runs = [r for r in runs if not r.get("problem")]
    return {name: [sum(1 for r in runs if any(self.holds(w, self.plan_when_env(r, k)) is not False
                                              for k in (range(len(r["point"]["subs"])) if r["point"].get("subs") else [None]))), len(runs)]
            for name, w in self.whens.items()}

  def when_warnings(self, runs: list[dict]) -> list[str]:
    """Of the output files' conditions: one that no run of the plan fits, one that cannot be worked out at a point."""
    out = []
    for name, w in self.whens.items():
      said, fits, n = [], False, 0
      for r in runs:
        if r.get("problem"):
          continue
        subs = r["point"].get("subs")
        for k in range(len(subs)) if subs else [None]:
          n += 1
          fits = self.holds(w, self.plan_when_env(r, k), said) is not False or fits
      if n and not fits:
        out.append(f"output file {name}: no run fits its condition ({w.text}): it is copied back of none")
      if said:
        out.append(f"{said[0].removeprefix(f'{self.name}: ')} (there it is copied back{f'; and at {len(said) - 1} more' if len(said) > 1 else ''})")
    return out

  def output_warnings(self, runs: list[dict]) -> list[str]:
    """What may go wrong with the output files written elsewhere ($SCRATCH/…), which shipyard copies into the run's
    directory when its job script ends: runs on a machine that write the same file (of those it is expected of: when); a job
    script whose end is exec; a condition no run fits. runs: of the plan (runs_of)."""
    there, out = [o["there"] for o in self.outputs if "there" in o], []
    for path, names in self.outputs_shared():
      same = {}
      for r in runs:
        for k in self.output_keys(names, r["target"], self.plan_points(r, path), r["rep"]):
          same.setdefault(k, []).append(r)
      most = max(same.values(), key=len, default=[])
      if len(most) > 1:
        slugs = list(dict.fromkeys(r["point"]["slug"] for r in most))
        who = f"the repeats of {slugs[0]}" if len(slugs) == 1 else ", ".join(slugs[:2]) + (" …" if len(slugs) > 2 else "")
        out.append(f"output file {path}: {len(most)} runs on {most[0]['target']} write the same file ({who}): "
                   f"one may take another's. Give each its own, in the job script and in the path: {'{repeat}' if len(slugs) == 1 else 'a value that differs between them'} in it")
    for j in self.all_jobs() if there else []:
      for u in self.units:
        if ends_in_exec(j.unit_view(u).script_text):
          out.append(j.unit_view(u).job_said(f"the job script ends in exec: nothing runs after it, so {', '.join(there)} "
                                f"{'is' if len(there) == 1 else 'are'} not copied into the run's directory: leave the exec out", True))
    return list(dict.fromkeys(out + self.when_warnings(runs)))

  def outputs_shared(self) -> list[tuple[str, set]]:
    """The output files written elsewhere whose path may be the same for several runs, with the names in it ({n},
    {repeat}); not those of the run's own ($SLURM_JOB_ID, {run_dir}), or whose names are not known before it runs."""
    there, out = [o["there"] for o in self.outputs if "there" in o], []
    scripts = list(dict.fromkeys(j.unit_view(u).script_text for j in self.all_jobs() for u in self.units)) if there else []
    for path in there:
      at = set_vars(path, scripts)  # (as the job script has it: OUT="$SCRATCH/{n}", $OUT/a.json)
      names = set().union(*(ph_names(m[0]) for m in ANY_PH.finditer(at)))
      if not RUNS_OWN.search(at) and not names - {"repeat", "point", "study", "study_dir", "target", *self.value_names()}:
        out.append((path, names))
    return out

  @staticmethod
  def output_keys(names: set, target, points, rep) -> set[tuple]:
    """What tells the files apart that a run (of points: each {slug, values}) writes at a path with these names in it."""
    return {(target, json.dumps({**{k: x["values"].get(k) for k in sorted(names)}, "point": x["slug"] if "point" in names else None}, sort_keys=True, default=str),
             rep if "repeat" in names else None) for x in points}

  def late_output_warnings(self, new: list[dict], old: list) -> list[str]:
    """The output files written elsewhere that runs of before still under way (old: rows) may write too, as the study names
    them now: of those Run would submit (new: of the plan) one would take the other's."""
    out = []
    for path, names in self.outputs_shared() if new and old else []:
      keys, by = {}, []
      w = self.when_of.get(path)
      for r in new:
        for k in self.output_keys(names, r["target"], self.plan_points(r, path), r["rep"]):
          keys.setdefault(k, r["point"]["slug"])
      for r in old:
        own = row_points(r) or [{"slug": r["slug"], "values": {**json.loads(r["computed"] or "{}"), **point_values(r)}}]
        if w is not None:  # (of its points those it is expected of)
          own = [x for x in own if self.holds(w, self.row_when_env(r, {"point": json.dumps(x["values"]), "computed": r["computed"]})) is not False]
        if hit := next((keys[k] for k in sorted(self.output_keys(names, r["target"], own, r["rep"]), key=str) if k in keys), None):
          by.append((r, hit))
      if by:
        r, slug = by[0]
        out.append(f"output file {path}: run {r['id']} on {r['target']} ({r['slug']}{f', and {len(by) - 1} more' if len(by) > 1 else ''}) is still under way and "
                   f"does not count: it may write the same file as the new run of {slug}: one may take the other's. "
                   "Let it end, or cancel it, before Run…")
    return out

  # the values that change nothing in the runs of a job script: they differ only in their names
  def varying_values(self) -> list[tuple[str, list[str], list[str]]]:
    """The values the points go through with two or more: [(name, the names it goes by (one of them used is enough: a
    grid and its count, the scaling's sizes), its values as written)]; not the code and variant."""
    sc, out = self.scaling, []
    if sc:
      out += [(sc["over"], [sc["over"], f"{sc['over']}_grid"], sc["counts"]),
              ("global_size" if sc["kind"] == "strong" else "local_size", ["global_size", "size", "local_size"], sc["size"])]
    out += [(n, [n], vs) for n, vs in {**self.axes, **self.zip}.items()]
    return [(n, ns, vals) for n, ns, vs in out if len(vals := list(dict.fromkeys(value_text(v) for v in vs))) > 1]

  @staticmethod
  def use_refs(u: dict, patches: list[dict]) -> set[str]:
    """The values a [[use]] puts into the runs (form/summary.js useRefs): env, template: its value; a patch: those in the
    lines the edits chosen add; a script written here: $NAME (the first: $VALUE too); else {NAME}, {NAME[i]} ({}: the
    first) in its text, at run time any other value there too."""
    vals, t = u.get("values") or [u["value"]], u.get("text") or ""
    if u["as"] in ("env", "template"):
      return set(vals)
    if u["as"] == "patch":
      return set(vals) & {n for p in patches if p["file"] in u.get("patches", []) for n in patch_names(p["diff"])}
    if u["as"] == "script" and not u.get("file"):
      return {n for k, n in enumerate(vals) if re.search(rf"\$\{{?{n}\b|[\"']{n}[\"']", t) or (not k and re.search(r"\$\{?VALUE\b|[\"']VALUE[\"']", t))}
    names = ph_names(t)
    return {n for k, n in enumerate(vals) if n in names or (not k and "{}" in t)} | (set(names) if u["as"] in RUNTIME_USES else set())

  def unused_values(self, config=None) -> list[dict]:
    """The values of two or more (varying_values) that change nothing in the runs of a job script (of a code or run group,
    on its machines): [{name, names, unit (a code, a run group's index; None: of all), job (its index in all_jobs; None:
    of all), machines, text (what is said)}]; one used nowhere: once. Used for all its job scripts: a [[use]] (a flag:
    where {args} is), a patch, an input file filled in, an output file written elsewhere, the hooks (named as text), the
    configuration's run settings on its machines (config(view, target, builds): the names they use; None: not known,
    all of them); for its own: its text (# shipyard: for NAME too), tasks per run, the profiler. Through computed values."""
    vary = self.varying_values()
    if not vary:
      return []
    units = {}  # (a code's builds that run alone have one view: once)
    for u in self.units:
      units.setdefault(u if isinstance(u, int) else u[0], []).extend(self.groups[u]["builds"] if isinstance(u, int) else [u])
    try:
      hooks = Path(self.hooks.__file__).read_text() if self.hooks and getattr(self.hooks, "__file__", None) else ""
    except OSError:
      hooks = ""
    pairs, everything = [], {n for _, ns, _ in vary for n in ns}
    for key, bs in units.items():
      g = self.unit_view(key if isinstance(key, int) else (key,))
      common = {n for _, ns, _ in vary for n in ns if re.search(rf"[\"']{n}[\"']", hooks)}
      common |= {n for p in g.patches for n in patch_names(p["diff"])}
      common |= {n for o in g.outputs if o.get("there") for n in ph_names(o["there"])}
      for x in g.files:
        try:
          common |= ph_names((g.dir / x["source"]).read_text()) if x["fill"] else set()
        except OSError:  # (said where the run is worked out)
          common |= everything
      targets = list(dict.fromkeys(t for c, v in bs for t in self.targets_of[c][v]))
      for j in self.all_jobs():
        ts = [t for t in targets if self.job_of(t) == j.job]
        if not ts:
          continue
        sv = j.unit_view(key if isinstance(key, int) else (key,))
        text = sv.script_text if isinstance(sv.script_text, str) else ""
        try:
          own = set(ph_names(text)) | block_names(script_blocks(text.splitlines()))
        except ValueError:  # (said where the job script is checked)
          own = set(everything)
        own |= sv.tasks_names() | {n for x in [*(sv.profile or {}).get("setup", []), (sv.profile or {}).get("command", "")] for n in ph_names(x)}
        own |= {n for u in sv.uses if u["as"] != "flag" or "{args}" in text for n in self.use_refs(u, sv.patches)}
        for t in ts if config else []:
          got = config(g, t, bs)
          own |= everything if got is None else got
        used, todo = set(), common | own
        while todo:  # (through computed values)
          used |= todo
          todo = {n for k in todo if k in self.computed for n in {*calc_names(self.computed[k]), *ph_names(self.computed[k])}} - used
        pairs.append((key, j.job, sv, ts, [x for x in vary if not used & set(x[1])]))
    out, said = [], lambda ns: f"{{{ns[0]}}} is not used" if len(ns) == 1 else f"{' and '.join('{' + x + '}' for x in ns)} are not used"
    runs = lambda n, vals: f"its runs with {n} = {', '.join(vals[:6])}{' …' if len(vals) > 6 else ''} are all the same"  # noqa: E731
    for n, ns, vals in vary:
      shown = [x for x in ns if x != "size"]
      where = [(key, k, sv, ts) for key, k, sv, ts, miss in pairs if any(x[0] == n for x in miss)]
      if where and len(where) == len(pairs):
        out.append({"name": n, "names": shown, "unit": None, "job": None, "machines": list(dict.fromkeys(t for *_, ts in where for t in ts)),
                    "text": f"{said(shown)} anywhere: {runs(n, vals)}"})
        continue
      for key, k, sv, ts in where:
        x = f"{said(shown)} in the job script: {runs(n, vals)} (nothing else they get uses {'it' if len(shown) == 1 else 'them'} either)"
        if len(self.units) > 1 and not sv.own_scripts:  # (one job script of all: whose runs)
          x = f"{self.group_name(key) if isinstance(key, int) else key}: {x}"
        out.append({"name": n, "names": shown, "unit": key, "job": k, "machines": ts, "text": sv.job_said(x, True)})
    return out

  def profile_notes(self) -> list[str]:
    """Of the profiler (none: nothing): runs of study.toml, no longer used; times of runs profiled, where they are
    measured (repeats, a plot of times)."""
    pr, out = self.profile, []
    if not pr:
      return out
    if "old_runs" in pr:
      out.append(PROFILE_RUNS)
    if self.repeats > 1 or any(p.get("template") in ("strong", "weak", "throughput") or p.get("as") in ("speedup", "efficiency") for p in self.plots):
      out.append("every run is profiled: its times include the profiler's overhead")
    return out

  def profiled(self) -> bool:
    """Whether its runs are profiled (a profiler set: every run)."""
    return bool(self.profile)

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
      elif sc and n in (sc["over"], f"{sc['over']}_grid", "size", "global_size", "local_size"):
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
    bad = sorted(self.tasks_names() & dep)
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
