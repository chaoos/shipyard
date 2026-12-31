"""Pins, the runs of a study, and resolving a run's job (its script, environment and options)."""

from __future__ import annotations
import copy
import json
import posixpath
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

from ..hub import git
from ..config import text_of, as_lines, PLACEHOLDER, run_table
from ..capture import add_capture
from ..outputs import add_outputs
from ..params import split_instance, value_text
from ..render import BUILTIN
from ..studies import (outside_blocks_of, build_id, build_slots, env_block, env_token, multi_inst, split_multi, put_env,
                       ph_names, calc_names, RUN_SCRIPT, merge_options, option_values, option_key, group_run, run_dir_name,
                       set_lines, ph_tokens, sbatch_templates, script_header_end, SHORT_OPTIONS, ENV_TOKEN,
                       drop_skipped, shell_path, RESERVED_FILES, rename_ph, merge_run, run_layers, OWN_NAME, alias_size, Unmet, UnknownName, calc, grid_text,
                       time_hours)
from ..studies.exprs import unknown_ph
from ..studies.when import when_env
from .helpers import view_of, unit_label, run_layer_name
from .launched import LAUNCH, WRAP, mark_words, unmarked

RUN_NAMES = ("study", "study_dir", "target", "repeat", "point", "run_dir", "point_dir", "shared_dir", "instance")  # (of the run: no build var's)
TASKS_BY = ("or #SBATCH --ntasks (or --ntasks-per-node, or --gpus with --gpus-per-task) in the job script, "
            "or with Slurm in the configuration's sbatch options")
VAR_PH = re.compile(r"(?<!\$)\{\{[\w.]+\}\}|" + PLACEHOLDER.pattern)  # (a placeholder, or {{NAME}}: no group)

if TYPE_CHECKING:
  from ..studies import Study


def computed_shown(s: Study, vals: dict, point: dict | None = None) -> dict:
  """The computed values of a run as the points' table shows them: {name: text}; one not worked out with what is known
  of it here (the plan's, not the job script's): {name: {"why": …}}. point: the values of one of the points of a run of
  several (values in one run): worked out with those."""
  out = {} if point else {k: value_text(vals[k]) for k in s.computed if k in vals and not isinstance(vals[k], Unmet)}
  if len(out) == len(s.computed):
    return out
  have = {k: x for k, x in {**vals, **(point or {})}.items() if k not in s.computed and not isinstance(x, Unmet)}
  why = {}  # (of each not worked out: the name it needs in the end, and why that is not known)
  for k, expr in s.computed.items():  # (as computed_of, in their order; each on its own: one that does not divide stops no other)
    if k in out:
      have[k] = vals[k]
      continue
    try:
      have[k] = out[k] = grid_text(calc(expr, have))
    except UnknownName as e:
      n = e.name
      why[k] = why.get(n) or (n, f"{vals[n].why}" if isinstance(vals.get(n), Unmet) else "an attempt's own, known as it runs"
                              if n in (*RUN_NAMES, "launcher", "env_name") else unknown_ph(n, vals))
      out[k] = {"why": f"needs {{{why[k][0]}}}: {why[k][1]}"}
    except (ValueError, ZeroDivisionError, TypeError) as e:
      why[k] = (k, f"= {expr}: {e}")
      out[k] = {"why": f"{expr}: {e}"}
  return out


class Resolving:
  """Yard: pins, the runs of a study, resolving a run's job."""

  def pins(self, name) -> dict:
    rows = self.q("SELECT pins FROM studies WHERE name=?", (name,))
    return json.loads(rows[0]["pins"] or "{}") if rows else {}

  def pin_of(self, s: Study, variant, fresh=False, ref=None) -> tuple[str | None, bool]:
    """(the commit the study's builds of variant use, whether pinned already); None: follows the variant. ref: of
    that branch, tag or commit (a value used as the branch): its commit always (pinned, else as it is now)."""
    if ref is not None:
      pinned = self.pins(s.name).get(f"{s.code}:{variant}@{ref}") if s.commit == "pin" else None
      if pinned:
        return pinned, True
      snap = self.ref_snapshot(s.code, ref, fresh=fresh)
      if "error" in snap:
        raise ValueError(snap["error"])
      return snap["sha"], False
    if s.commit != "pin":
      return None, False
    pinned = self.pins(s.name).get(f"{s.code}:{variant}")
    if pinned:
      return pinned, True
    snap = self.snapshot(s.code, variant, fresh=fresh)
    if "error" in snap:
      raise ValueError(f"{s.code}:{variant}: {snap['error']}")
    return snap["sha"], False

  # plan
  def runs_of(self, s: Study, root_of=None) -> tuple[list[dict], list[str]]:
    """Every run of the study: [{variant, target, point, rep, instance, problem, res, node_hours}], problems. A point
    of values in one run: subs, the points it has."""
    points, problems = s.run_groups()
    out = []
    for unit in s.units:  # (a build alone: its code's view of the study; a run group: a run has each)
      mine = [p for p in points if p["unit"] == unit]
      if isinstance(unit, int):
        runs = self.runs_of_group(s.group_view(unit), mine, problems)
      else:
        runs = self.runs_of_variant(s.view(unit[0]), unit[1], mine, problems)
      out += [dict(r, unit=unit_label(s, unit)) for r in runs]
    self.keep_recipes(s)
    if s.script_problem and s.script_problem not in problems:  # (a new list: s.points() keeps its own)
      problems = [s.script_problem, *problems]
    problems = [*s.when_problems(), *problems]  # (a condition naming a code or machine not there: the settings to adjust)
    return out, problems

  def runs_of_group(self, g: Study, points: list[dict], problems: list[str]) -> list[dict]:
    """The runs of a run group (g: the group's view of the study): each with each build (its
    instance: multi_inst, CODE:INSTANCE|…), on the targets where every one of them is built."""
    cfg, out, launches = self.config(), [], {}
    base, bs = g.base or g, g.unit
    (c0, v0) = bs[0]
    every = [x for x in base.targets_of[c0][v0] if all(x in base.targets_of[c][v] for c, v in bs)]
    for x in dict.fromkeys(y for c, v in bs for y in base.targets_of[c][v]):
      if x not in every:
        problems.append(f"{x}: not every build of {base.group_name(g.group)} is built there "
                        f"({', '.join(build_id(c, v) for c, v in bs if x not in base.targets_of[c][v])} is not): no runs there")
    commits = {}
    outside = [c for c in dict.fromkeys(c for c, _ in bs) if outside_blocks_of(g.script_raw, c)]  # (a run without them: a problem)

    def commit_of(c, v, p):
      sv = base.view(c)
      ref = sv.ref_of(p["values"]) if sv.has_ref() else None
      if (c, v, ref) not in commits:
        try:
          sha = self.pin_of(sv, v, ref=ref)[0]
          commits[(c, v, ref)] = (sha, self.source_missing(sv, v, sha))
        except ValueError as e:
          commits[(c, v, ref)] = (None, str(e))
      return commits[(c, v, ref)]
    for t in every:
      settings, here = None, g.for_target(t)
      for p in points:
        problem, res, every_inst, computed, of_subs = p["problem"], {}, [], None, None
        try:
          for c, v in bs:  # (each build's instance: a run of some of the points has those of its points, narrow_run)
            if problem:
              break
            sha, problem = commit_of(c, v, p)
            if not problem:
              every_inst.append((c, base.view(c).instance(v, {**p["values"], "code": c, "variant": v}, sha)))
              cfg.check_cell(c, t, every_inst[-1][1])
          if not problem:
            settings = settings or self.run_settings(g, t, bs)
            res, computed, of_subs = self.run_resources(g, t, p["values"], settings, p.get("subs"))
            if res.get("ntasks_from") is None and t not in launches:
              launches[t] = self.ntasks_user(g, t, settings)
            if res.get("ntasks_from") is None and launches[t]:
              problem = here.job_said(f"{launches[t]} needs the number of tasks, and nothing gives it: set *tasks per run*, {TASKS_BY}" + res.get("aside", ""))
        except ValueError as e:
          problem = str(e)
        inst = multi_inst(every_inst) + ("|" if len(every_inst) == 1 else "") if not problem else None  # (one: still a group's run)
        for rep in range(1, base.repeats + 1):
          out.append({"code": None, "variant": multi_inst([(c, v) for c, v in bs]), "target": t, "point": p, "rep": rep, "instance": inst,
                      "problem": problem, "res": res, "computed": computed if not problem else None, "sub_computed": of_subs if not problem else self.no_computed(g, p), "node_hours": base.node_hours(res) if res else None,
                      "insts": every_inst if not problem else None, "outside": outside, "builds_of": {build_id(c, v): (c, v) for c, v in bs}})
    return out

  def runs_of_variant(self, s: Study, v: str, points: list[dict], problems: list[str]) -> list[dict]:
    """The runs of a variant of a code (s: the study as the code sees it) at points."""
    out, launches = [], {}  # (launches: by target, what uses {ntasks} there)
    cfg = self.config()
    branch = s.has_ref()
    commits, missing = {}, {}  # (by the branch of a point: its commit, or the problem; what is not in the source)

    def commit_of(p):
      ref = s.ref_of(p["values"]) if branch else None
      if ref not in commits:
        try:
          commits[ref] = (self.pin_of(s, v, ref=ref)[0], None)
        except ValueError as e:
          commits[ref] = (None, str(e))
          if ref is None:
            problems.append(str(e))
        c = commits[ref][0]
        if c not in missing:
          missing[c] = self.source_missing(s, v, c)
      c, err = commits[ref]
      return c, (err if ref is not None else None) or missing[c]
    for t in s.targets[v]:
      settings = self.run_settings(s, t, [(s.code, v)])
      for p in points:
        problem, inst, res, commit, computed, of_subs = p["problem"], None, {}, None, None, None
        if not problem:
          try:
            commit, problem = commit_of(p)
          except ValueError as e:
            problem = str(e)
        if not problem:
          try:
            inst = s.instance(v, p["values"], commit)
            cfg.check_cell(s.code, t, inst)
            res, computed, of_subs = self.run_resources(s, t, p["values"], settings, p.get("subs"))
            if res.get("ntasks_from") is None and t not in launches:
              launches[t] = self.ntasks_user(s, t, settings)
            if res.get("ntasks_from") is None and launches[t]:
              problem = s.for_target(t).job_said(f"{launches[t]} needs the number of tasks, and nothing gives it: set *tasks per run* "
                                                 f"(e.g. {{{(s.scaling or {}).get('over') or 'nodes'}}}), {TASKS_BY}" + res.get("aside", ""))
          except ValueError as e:
            problem = str(e)
        for rep in range(1, s.repeats + 1):
          out.append({"code": s.code, "variant": v, "target": t, "point": p, "rep": rep, "instance": inst, "problem": problem,
                      "res": res, "node_hours": s.node_hours(res) if res else None,
                      "computed": computed if not problem else None, "sub_computed": of_subs if not problem else self.no_computed(s, p)})
    return out

  @staticmethod
  def no_computed(s: Study, p: dict) -> list | None:
    """sub_computed of a run with a problem: with values in one run, none of each of its points (the points' table has a
    row of each, the problem in it)."""
    return [None] * len(p["subs"]) if p.get("subs") and getattr(s, "one_run", None) else None

  @staticmethod
  def study_refs(s: Study) -> list[str]:
    """The branches, tags or commits of the code the study's points are of ([build] ref)."""
    if not s.has_ref():
      return []
    out = []
    for p in s.points()[0]:
      try:
        ref = s.ref_of(p["values"])
      except ValueError:
        continue
      if ref and ref not in out:
        out.append(ref)
    return out

  def source_missing(self, s: Study, variant, commit) -> str | None:
    """Whether the scripts of the code the study runs (a value used as a script of the code: its path) are in the
    code's repository at the commit its builds use (pinned, else the clone's now); what is not, or None. Each look
    goes to s.source_checks: [{variant, file, ok, sha}]."""
    files = s.repo_scripts()
    if not files:
      return None
    sha = commit or self.snapshot(s.code, variant).get("sha")
    if not sha:
      return None  # (no snapshot: that problem is reported on its own)
    path, bad = Path(self.config().codes[s.code]["path"]).expanduser(), []
    for f in dict.fromkeys(files):
      if not (ok := self.clone_look("commit", (str(path), sha, f)) if self.recording() else self.commit_has(path, sha, f)):
        bad.append(f)
      s.source_checks.append({"variant": variant, "file": f, "ok": ok, "sha": sha[:12]})
    return f"{', '.join(bad)}: not in {s.code}'s repository at {sha[:10]} (a script of the code the study runs)" if bad else None

  @staticmethod
  def commit_has(path, sha, f) -> bool:
    """Whether a commit of a clone is there and has a file."""
    try:
      git("cat-file", "-e", f"{sha}:{f}", cwd=path, timeout=30)
    except Exception:
      return False
    return True

  def keep_recipes(self, s: Study):
    """The recipes of the study's instances into the database (by their hash: a build finds its own there)."""
    known = {r["hash"] for r in self.q("SELECT hash FROM recipes")} if s.recipes else set()
    for rid, rec in s.recipes.items():
      if rid not in known:
        self.x("INSERT OR IGNORE INTO recipes (hash, data, created) VALUES (?, ?, ?)", (rid, json.dumps(rec), time.time()))

  def run_settings(self, s: Study, target, builds: list[tuple]) -> dict:
    """What the configuration gives a run of builds ([(code, variant)]: one, or a run group's) on target, for the plan:
    {values (the first build's placeholders), vars (the run vars, with those filled in), run (merge_run of the first), env (the env lines of
    all), options (the sbatch options of all, as written), layers (the run tables they are of)} (group_run)."""
    cfg, its = self.config(), []
    values = {k: text_of(x) for k, x in cfg.targets[target].get("vars", {}).items()}
    for i, (c, v) in enumerate(builds):
      try:
        r = self.render(c, target, v)
      except Exception:  # (said where the build is planned)
        its.append((c, v, [], {}))
        continue
      its.append((c, v, r["order"], self.build_vars(r)))
      if i == 0:
        values = {k: x for k, x in r["values"].items() if k != "jobs" and (len(builds) == 1 or k not in ("prefix", "build", "src"))}
        values["env_name"] = values.get("env", "")
    try:
      g = group_run(cfg, target, its, {*RUN_NAMES, *s.value_names()})
    except ValueError:
      return {"values": values, "vars": {}, "run": merge_run([]), "options": [], "env": [], "layers": []}
    values.update({**g["values"], "study": s.name, "target": target})
    return {"values": values, "vars": self.fill_vars(g["vars"], values), "run": g["runs"][0], "options": [o for *_, o in g["options"]],
            "env": list(dict.fromkeys(rename_ph(x, names) for r, names in zip(g["runs"], g["names"]) for x in r["env"])), "layers": g["layers"]}

  @staticmethod
  def build_vars(r: dict) -> dict:
    """The vars of a build (its render): not shipyard's own placeholders."""
    return {k: r["values"][k] for k in r["var_src"] if k in r["values"]}

  @staticmethod
  def fill_vars(rv: dict, values: dict) -> dict:
    """Run vars filled in with the build's placeholders and each other ({{NAME}} stays; the point's values and what the
    job script gives: script_of, once, so a value's own text is never filled)."""
    for _ in range(5):
      rv = {k: VAR_PH.sub(lambda m: m[0] if m[1] is None else value_text({**values, **rv}.get(m[1], m[0])), v) for k, v in rv.items()}
    return rv

  @staticmethod
  def ntasks_user(s: Study, target, settings: dict) -> str | None:
    """What of a run on target uses {ntasks} (its launch command, the job script, an env line, an input file, a flag, an
    sbatch option the job gets), also through a computed value, a run var or {sbatch:NAME}, as words; None: nothing, or a
    value of the study has the name."""
    s = s.for_target(target)
    if "ntasks" in s.value_names():
      return None
    merged, options = settings["run"], option_values(settings["options"])
    launcher = s.launcher or merged["launcher"] or "slurm"
    srun = merged["srun"] if merged["srun"] is not None else ("srun" if launcher == "slurm" else "")

    def uses(text):
      names, todo = set(), ph_names(text or "")
      while todo:
        names |= todo
        todo = {n for k in todo for n in (calc_names(s.computed[k]) if k in s.computed else
                                          ph_names({**settings["vars"], **options}.get(k, "")))} - names
      return "ntasks" in names
    plain = lambda text: OWN_NAME.sub("", text)  # noqa: E731
    script = s.script_text if isinstance(getattr(s, "script_text", None), str) else ""
    if uses(srun) and re.search(r"(?<!\$)\{(launcher|srun)\}", script):
      return f"the launch command on {target} ({srun})"
    if uses(merged["rank_wrapper"]) and re.search(r"(?<!\$)\{(launcher|srun)\}", script):
      return f"the rank wrapper on {target}"
    if uses(script):
      return "the job script ({ntasks})"
    line = next((x for x in settings["env"] if uses(x)), None)
    if line:
      return f"the run env on {target} ({plain(line)})"
    for x in s.files:
      try:
        if x["fill"] and uses((s.dir / x["source"]).read_text()):
          return f"the file {x['name']}"
      except OSError:  # (said where the run is worked out)
        pass
    u = next((u for u in s.run_uses if uses(u.get("text"))), None)
    if u:
      return f"the value {u['value']}, used as {u['as']} ({u['text']}),"
    lines = script.splitlines(keepends=True)
    own = {"sbatch:" + option_key(o).lstrip("-").replace("-", "_") for o in sbatch_templates("".join(lines[:script_header_end(lines)]))}  # (the script's win: that option is not the job's)
    k = next((k for k, v in options.items() if launcher == "slurm" and k not in own and uses(v)), None)
    return f"the sbatch option --{k[7:].replace('_', '-')}={plain(options[k])} on {target}" if k else None

  def config_uses(self, s: Study) -> dict[str, list[dict]]:
    """Where the run settings of the configuration use the study's values (and computed ones), in what its runs get: {name:
    [{label, line, kind (machines, codes), id, step (its form's)}]}: an env line, an sbatch option (not one the job script
    sets too), the launch command (if the job script has it), a run var something uses."""
    cfg, out = self.config(), {}
    for unit in s.units:
      group = isinstance(unit, int)
      g = s.group_view(unit) if group else s.view(unit[0])
      bs = g.unit if group else [unit]
      for t in dict.fromkeys(x for c, v in bs for x in s.targets_of[c][v]):
        here, settings = g.for_target(t), self.run_settings(g, t, bs)
        for name, x in self.layer_uses(here, settings, group, t):
          where = x.pop("where")
          kind, id = where.split(".")[:2]
          x = {"label": f"{x['label']} of {run_layer_name(cfg, where)}", "line": x["line"], "kind": kind, "id": id,
               "step": "runenvs" if kind == "machines" and ".envs." in where else "run"}
          if x not in out.setdefault(name, []):
            out[name].append(x)
    return out

  def unused_values(self, s: Study) -> list[dict]:
    """Study.unused_values, with what the run settings of the configuration use on each machine (layer_uses)."""
    def config(g, t, bs):
      try:
        return {n for n, _ in self.layer_uses(g.for_target(t), self.run_settings(g, t, bs), g.group is not None, t)}
      except (ValueError, KeyError):  # (said where the run is worked out)
        return None
    return s.unused_values(config)

  @staticmethod
  def layer_uses(s: Study, settings: dict, group: bool, target: str | None = None) -> list[tuple[str, dict]]:
    """config_uses of the runs of one build or run group (s: its view of the study) on a target (settings: run_settings; a
    study of data points: what its attempts there run, their sbatch options, setup and step scripts)."""
    launcher = s.launcher or settings["run"]["launcher"] or "slurm"
    env, options, launch, rv = [], {}, {}, {}  # (each text with its layer; of one set again the last; the builds of a run group: each its run vars)
    for where, layer in settings["layers"]:
      tbl = run_table(layer, where)
      env += [(x, where) for x in as_lines(tbl.get("env"))]
      options.update({k: (f"--{k[7:].replace('_', '-')}={v}", where) for k, v in option_values(tbl.get("sbatch", [])).items()})
      launch.update({k: (str(tbl[k] or ""), where) for k in ("srun", "rank_wrapper") if k in tbl})
      rv.update({(k, where if group else ""): (text_of(x), where) for k, x in tbl.get("vars", {}).items()})
    script = s.script_text if isinstance(getattr(s, "script_text", None), str) else ""
    if getattr(s, "data_points", False) and target:
      ts = s.target_settings(target)
      script = "".join(f"#SBATCH {o}\n" for o in ts["sbatch"]) + "\n".join([ts["setup"] or "", *(s.step_for(st["name"], target)["text"] or "" for st in s.steps)])
    lines = script.splitlines(keepends=True)
    own = {option_key(o) for o in sbatch_templates("".join(lines[:script_header_end(lines)]))}  # (the script's win: that option is not the job's)
    gets = [] if launcher != "slurm" else [k for k in options if "--" + k[7:].replace("_", "-") not in own]
    texts = [script, *(x for x, _ in env), *(options[k][0] for k in gets), *(u.get("text") or "" for u in s.run_uses), *s.build_texts(), *(o.get("there") or "" for o in s.outputs)]
    if s.profile:
      texts += [s.profile["command"], *s.profile["setup"]]
    for x in s.files:
      try:
        texts += [(s.dir / x["source"]).read_text()] if x["fill"] else []
      except OSError:  # (said where the run is worked out)
        pass
    names, todo = set(), set(s.tasks_names()).union(*(ph_names(x) for x in texts), *(calc_names(x) for x in s.computed.values()))
    while todo:
      names |= todo
      more = [x for (k, _), (x, _) in rv.items() if k in todo] + [options[k][0] for k in options if k in todo]
      more += [x for x, _ in launch.values()] if todo & {"launcher", "srun"} else []
      todo = set().union(*(ph_names(x) for x in more)) - names
    used = [("run env", x, w) for x, w in env] + [("sbatch option", *options[k]) for k in options if k in gets or k in names]
    used += [({"srun": "launch command"}.get(k, "rank wrapper"), *x) for k, x in launch.items() if names & {"launcher", "srun"}]
    used += [("run var", f"{k} = {x}", w) for (k, _), (x, w) in rv.items() if k in names]
    mine = {*s.value_names(), *s.computed}
    return [(n, {"label": what, "line": text, "where": w}) for what, text, w in used for n in sorted(ph_names(text) & mine)]

  @classmethod
  def run_resources(cls, s: Study, target, values, settings: dict, subs=None) -> tuple[dict, dict, list | None]:
    """({nodes, ntasks, time} of a point's job (its #SBATCH lines, with Slurm the configuration's options too; placeholders
    not known yet stay), its computed values as the points' table shows them (computed_shown), with values in one run
    (subs: its points) those of each of its points, else None). settings: run_settings of its builds there."""
    s = s.for_target(target)
    rv = {k: v for k, v in settings["vars"].items() if k not in values}
    sc = s.script_of({**settings["values"], **rv, **values}, lenient=True, options=settings["options"], runvars=list(rv),
                     slurm=(s.launcher or settings["run"]["launcher"] or "slurm") == "slurm")
    if sc["problem"]:
      raise ValueError(sc["problem"])
    of_subs = [computed_shown(s, sc["values"], x["values"]) for x in subs] if subs and getattr(s, "one_run", None) else None  # (not a run group's: its points differ by their build only)
    return sc["res"], computed_shown(s, sc["values"]), of_subs

  def shared_dir(self, s: Study, study_dir, target, inst, slug, build=None) -> str:
    """{shared_dir}: the directory on the machine that runs of the study share ([shared]: by scope, the repeats of a
    point, the points of a target, the study's runs there; per_build: a new one for each build). build: the run's
    build (None: the last done build of its instance, for the page; none yet: bNEW)."""
    sh = s.shared
    if sh["per_build"] and build is None:
      b = self.q("SELECT id FROM builds WHERE code=? AND machine=? AND variant=? AND state='done' ORDER BY id DESC LIMIT 1",
                 (s.code, target, inst or ""))
      build = b[0]["id"] if b else "NEW"
    bpart = [f"b{build}"] if sh["per_build"] else []
    parts = {"point": [run_dir_name(target), *bpart, slug], "target": [run_dir_name(target), *bpart],
             "study": bpart}[sh["scope"]]
    return "/".join([f"{study_dir}/shared", *parts])

  def resolve_run(self, s: Study, run: dict, root: str, snap: dict | None, explain=False, mark=False) -> dict:
    """How a run runs: {run_dir, run_env, launch, sbatch (options of its array), requires_run_env, launcher,
    files {name: text} (with the job script), script, dropped, values, groups, profiled}. snap: the snapshot's paths (None: the
    build's own, for the plan). run's profiled: False, without the profiler (as a run of before in repeats 2, 3, … ran).
    mark: also marked, the job script with its marks (launched.py: {launcher}, each word's place in the script as
    written), and envs, what its {env}, {CODE.env} load: {the line there: {env_sh, run_env, requires}}."""
    cfg = self.config()
    s = view_of(s, run)  # (a study of several codes: as the run's code sees it; several builds: as their group does)
    if mark:
      s = copy.copy(s)
      s.script_text = mark_words(s.script_text)
    t, inst, p = run["target"], run["instance"], run["point"]
    if getattr(s, "size_alias", False):  # ({global_size}: a row of runs has size only)
      p = {**p, "values": alias_size(p["values"]), "subs": p.get("subs") and [{**x, "values": alias_size(x["values"])} for x in p["subs"]]}
    pairs = split_multi(inst)  # (a run of several builds, a run group: [(code, its instance)])
    slots = build_slots(pairs, getattr(s, "several", ())) if pairs else []  # ([(slot, code, instance)]: the code, or CODE:VARIANT of a code with several there)
    insts, code_at = {sl: i for sl, _, i in slots}, {sl: c for sl, c, _ in slots}
    c0, i0 = (slots[0][1], slots[0][2]) if slots else (s.code, inst)
    sl0 = slots[0][0] if slots else c0
    r = self.render(c0, t, i0, root)
    renders = {sl: r if sl == sl0 else self.render(code_at[sl], t, i, root) for sl, i in insts.items()} if insts else {c0: r}
    many = {sl for sl in insts if sl != code_at[sl]}  # (the builds of a code with several there: its # shipyard: for CODE block)
    v = r["values"]
    study_dir = f"{root}/studies/{s.name}"
    run_dir = f"{study_dir}/runs/{run_dir_name(t)}/{p['slug']}/{run.get('id') or '<id>'}"  # (<id>: one not submitted yet)
    values = {k: x for k, x in v.items() if k not in ("jobs",)}
    if insts:  # (a build of each code: {CODE.prefix}, {CODE.build}, {CODE.src}, not one {prefix}; several of a code: each point's)
      for k in ("prefix", "build", "src"):
        values.pop(k, None)
      for sl, rc in renders.items():  # (several builds of a code: {CODE:VARIANT.prefix} …, each by name)
        values.update({f"{sl}.{k}": rc["values"][k] for k in ("prefix", "build", "src", "variant")})
    if snap:  # (what the job runs: the snapshot, {CODE:VARIANT.prefix} of a build of a code with several there too)
      values.update({k: x for k, x in snap.items() if not k.startswith("_")})
    values["env_name"] = values.get("env", "")  # ({env} of the job script: its environment, env_block)
    shared_dir = self.shared_dir(s, study_dir, t, split_multi(run["group_inst"])[0][1] if run.get("group_inst") and split_multi(run["group_inst"]) else i0,
                                 p["slug"], run.get("shared_build") or run.get("build"))
    run_vals = {"study": s.name, "study_dir": study_dir, "target": t, "repeat": str(run["rep"]), "point": p["slug"],
                "run_dir": run_dir, "point_dir": run_dir, "shared_dir": shared_dir, "instance": inst}
    values.update(run_vals)
    g = group_run(cfg, t, [(code_at.get(sl, c0), insts.get(sl, i0), rc["order"], self.build_vars(rc)) for sl, rc in renders.items()],
                  {*run_vals, *p["values"]})
    merged, merged_of = g["runs"][0], dict(zip(renders, g["runs"]))
    launcher = s.launcher or merged["launcher"] or "slurm"
    srun = merged["srun"] if merged["srun"] is not None else ("srun" if launcher == "slurm" else "")
    if run.get("step_name") and launcher == "slurm" and posixpath.basename((srun or "").split()[0] if (srun or "").split() else "") == "srun":
      own = time_hours(run["step_time"])  # (00:00:00: none of its own, the job's holds)
      srun = f"{srun} --job-name={run['step_name']}" + (f" --time={run['step_time']}" if own else "")  # (an attempt's step: sacct lists it by its name; its limit Slurm's)
    values["launcher"] = ""  # (filled with the job script: {nodes}, {ntasks} of the job's options, e.g. mpirun -n {ntasks})
    # run vars ([... .run] vars of the machine, environment, codes): over a build var of the name, not over shipyard's own
    own = (set(values) - set(r["var_src"])) | {"nodes", "ntasks", "args", "profile"}
    for m in g["runs"]:
      for k in m["vars"]:
        if k in own:
          raise ValueError(f"{m['vars_src'][k]}.vars: {k} is the name of one of shipyard's placeholders ({{{k}}}): rename it")
    values.update(g["values"])
    rv = self.fill_vars(g["vars"], values)
    values.update(rv)
    alias = {"global_size"} if getattr(s, "size_alias", False) and ("global_size" in values or any("global_size" in m["vars"] for m in g["runs"])) else set()
    for k in p["values"]:  # (a run var global_size of the configuration: it wins over the alias)
      if (k in values or any(k in m["vars"] for m in g["runs"])) and k not in ("code", "variant", *alias):  # (the code and variant as values: the build's anyway)
        raise ValueError(f"the value {k} has the name of one of shipyard's placeholders ({{{k}}}): rename it")
    values.update({k: value_text(x) for k, x in p["values"].items() if k not in alias})
    launch = [srun, merged["rank_wrapper"]] if not mark else [LAUNCH, srun, WRAP, merged["rank_wrapper"]]
    subs = [{**{k: v for k, v in x["values"].items() if k not in alias}, "point_dir": f"{run_dir}/{x['slug']}"} for x in p.get("subs") or []] or None  # (a run of several points: each its own directory)
    if subs and many:  # (several builds of a code: each point its build's {CODE.prefix} …, {CODE.env}: its block's)
      def own(x):
        sl = f"{x.get('code') or s.code}:{x.get('variant')}"  # (one code: no value code)
        if sl not in many:
          return x
        c, rv = code_at[sl], renders[sl]["values"]
        y = {**x, **{f"{c}.{k}": rv[k] for k in ("prefix", "build", "src", "variant")}, f"{c}.env": env_token(sl)}
        y.update({f"{c}.{k}": (snap or {})[f"{sl}.{k}"] for k in ("prefix", "build") if f"{sl}.{k}" in (snap or {})})
        return y
      subs = [own(x) for x in subs]
    tree = [] if explain else None  # (the page: the job script's blocks with their copies)
    sc = s.script_of(values, late={"launcher": launch}, subs=subs, tree=tree, options=[o for *_, o in g["options"]], runvars=list(rv),
                     slurm=launcher == "slurm", profiled=run.get("profiled", True))
    marked = sc["text"]
    if mark:
      sc.update(text=unmarked(marked), values={k: unmarked(x) if isinstance(x, str) and LAUNCH in x else x for k, x in sc["values"].items()})
    inner = {n for names in g["names"] for n in names.values()}  # (the vars of a later build that differ from the first's)
    values, its = {k: x for k, x in sc["values"].items() if k not in inner}, [{k: sc["values"][n] for k, n in names.items()} for names in g["names"]]
    rv = {k: x for k, x in rv.items() if k not in inner}
    of = [{**values, **x} if x else values for x in its]  # (by the build: the values its own settings are filled with)
    at = {w: of[i] for w, i in g["owner"].items()}  # (by the layer)
    fill = lambda text, where: s.fill(text, values, where)  # noqa: E731
    env_of = {c: [s.fill(line, vs, "run env") for line in m["env"]] + sc["runtime"]["env"]
              for (c, m), vs in zip(merged_of.items(), of)}
    run_env = list(dict.fromkeys(x for e in env_of.values() for x in e))
    sbatch = merge_options([s.fill(o, at[w], "sbatch") for o, w, _ in g["options"]] + sc["sbatch"])
    opt_src = {}  # ({sbatch:NAME}: the layer it is set in)
    for where, layer in g["layers"]:
      opt_src.update({k: where for k in option_values(run_table(layer, where).get("sbatch", []))})
    files = {}
    for x in s.files:
      try:
        text = (s.dir / x["source"]).read_text()
      except OSError as e:
        raise ValueError(f"file {x['name']}: {e}") from None
      vary = s.one_run_dep | ({"point_dir"} if subs else set())
      if x["fill"] and ph_names(text) & vary:
        raise ValueError(s.job_said(f"file {x['name']}: it uses {', '.join('{' + n + '}' for n in sorted(ph_names(text) & vary))}, which "
                                    "vary within a run (in one run): write what each value needs in the job script, inside its # shipyard: for block"))
      files[x["name"]] = fill(text, f"file {x['name']}") if x["fill"] else text
    for name, lines in sc["runtime"]["lines"].items():  # (values used as lines of a file: replaced, or added at its end)
      files[name] = set_lines(files.get(name, ""), lines)
    req_of = {c: m["requires_run_env"] + [v for v in s.data.get("run", {}).get("requires_run_env", []) if v not in m["requires_run_env"]]
              for c, m in merged_of.items()}
    req = list(dict.fromkeys(x for q in req_of.values() for x in q))
    if insts:  # ({CODE.env}: each build's env.sh and run settings)
      blocks = {sl: env_block((snap or {}).get(f"_env_sh:{sl}") or f"{root}/snapshots/b…/env.sh", env_of[sl], req_of[sl], code=sl)
                for sl in insts}
      with s.job_named():
        sc["text"] = put_env(sc["text"], {env_token(sl): b for sl, b in blocks.items()})
      block = blocks[sl0]
      for sl in many:  # (several builds of a code: {CODE.env} as the page shows it, the first's; {CODE:VARIANT.env} each)
        blocks.setdefault(code_at[sl], blocks[sl])
    else:
      env_sh = (snap or {}).get("_env_sh") or f"{root}/snapshots/b…/env.sh"  # (the plan: the snapshot not made yet)
      block = env_block(env_sh, run_env, req)
      blocks = None
      with s.job_named():
        sc["text"] = put_env(sc["text"], block)
    sc["text"] = add_capture(sc["text"], script_header_end)  # (shipyard_capture: its function, if the script uses it)
    there = [o for o in s.outputs if "there" in o]  # (the output files written elsewhere: copied into its directory when it ends, each point's into its own)
    comp = {k: values[k] for k in s.computed if k in values}

    def holds(o, vs):  # (its condition (when) not False of the point: the line is there)
      if (w := s.whens.get(o["name"])) is None:
        return True
      pv = {**p["values"], **comp, **vs}
      try:
        ref = s.ref_of(pv)
      except ValueError:
        ref = None
      return s.holds(w, when_env(pv, pv.get("code") or c0, pv.get("variant") or split_instance(str(i0 or ""))[0] or None, ref, t, sc["res"], run["rep"])) is not False
    at_end = [(o["there"], shell_path(o["there"], {**values, **{k: v for k, v in p["values"].items() if k not in alias}, **vs}), d) for d, vs in (
      [(x["slug"], {**x["values"], **c}) for x, c in zip(p["subs"], sc.get("points") or [{}] * len(p["subs"]))] if subs else [("", {})]) for o in there if holds(o, vs)]
    there = list(dict.fromkeys(x for x, _, _ in at_end))
    at_end = [(x, d) for _, x, d in at_end]
    sc["text"] = add_outputs(sc["text"], script_header_end, at_end, [*sorted(RESERVED_FILES), *files])
    files[RUN_SCRIPT] = sc["text"]
    groups = {"run": list(run_vals), "launch": [*(list(dict.fromkeys([*(f"{c}.env" for c in code_at.values()), *(f"{sl}.env" for sl in many)])) if insts else ["env"]),
                                                "launcher", "nodes", "ntasks"],
              "point": list(p["values"]),
              "build": [k for k in r["values"] if k not in ("jobs", "study_cmake_args", "study_make_args") and k not in r["machine_keys"]
                        and k not in r["var_src"] and (not insts or k not in ("prefix", "build", "src"))]
                       + [f"{c}.{k}" for c in dict.fromkeys(code_at.values()) for k in ("prefix", "build", "src", "variant")]
                       + [f"{sl}.{k}" for sl in many for k in ("prefix", "build", "src", "variant")],
              "options": {k: run_layer_name(cfg, w) for k, w in opt_src.items() if k in values},
              "machine": [k if k != "env" else "env_name" for k in r["machine_keys"] if k in r["values"] and k != "jobs" and k not in r["var_src"]],
              "vars": {k: r["var_src"][k] for k in r["var_src"] if k not in rv},
              "runvars": {k: run_layer_name(cfg, merged["vars_src"][k]) for k in rv},
              "computed": [k for k in s.computed if k in values]}
    shared_used = any(shared_dir in x for x in [sc["text"], *files.values(), *run_env])  # (only then made, and exported)
    out = {"run_dir": run_dir, "point_dirs": [x["point_dir"] for x in subs or []], "shared_dir": shared_dir, "shared_used": shared_used, "point_computed": sc.get("points"),
           "run_env": run_env, "launch": f"bash {RUN_SCRIPT}", "sbatch": sbatch, "launcher": launcher,
           "launch_word": posixpath.basename((srun or "").split()[0]) if (srun or "").split() else None,  # (its launches: runs/steps.py)
           "parallel": merged["parallel"] or 1,
           "requires_run_env": req, "files": files, "env_sh": "\n".join(rc["env_sh"] for rc in renders.values()), "script": sc["text"],
           "dropped": sc["dropped"], "values": values, "groups": groups, "res": sc["res"], "render": r, "profiled": sc["profiled"]}
    if mark:
      out["marked"] = marked
      out["envs"] = {env_token(sl) if insts else ENV_TOKEN: {"env_sh": rc["env_sh"], "run_env": env_of[sl], "requires": req_of[sl]} for sl, rc in renders.items()}
    if explain:
      per_copy = {code_at[sl] for sl in many}  # ({CODE.env} of a code with several builds here: each block copy's, not one)
      envs = {f"{k}.env": "\n".join(x) for k, x in (blocks or {}).items() if k not in per_copy}  # ({CODE.env}, {CODE:VARIANT.env}: placeholders of the script)
      out["explain"] = self.explain_job(s, run, g["layers"], merged, sc, {**values, **envs}, run_vals, r, launcher, sbatch, at, snap, opt_src,
                                        [({w for w, _ in run_layers(cfg, code_at.get(sl, c0), t, insts.get(sl, i0), rc["order"])}, vs) for (sl, rc), vs in zip(renders.items(), of)])
      ex = out["explain"]
      ex["outputs"] = there  # (the lines it has besides the study's: the page says so)
      for tok in ex["script"]:
        if tok.get("ph") == "env" and not blocks:
          tok["value"] = "\n".join(block)
        elif blocks and str(tok.get("ph") or "").endswith(".env") and tok["ph"][:-4] in blocks and tok["ph"][:-4] not in per_copy:
          tok["value"] = "\n".join(blocks[tok["ph"][:-4]])
      if tree:  # (values in one run, several builds: the script as written, then each block with its copies, their own values)
        env_of_tok = {env_token(sl): "\n".join(b) for sl, b in (blocks or {}).items() if sl in insts}

        def put(items):
          for x in items:
            if "block" in x:
              for cp in x["block"]["copies"]:
                put(cp["items"])
            elif isinstance(x.get("value"), str) and "\x00shipyard-env" in x["value"]:
              x["value"] = env_of_tok.get(x["value"].strip(), "\n".join(block) if x["value"].strip() == ENV_TOKEN else x["value"])
        put(tree)
        lines = s.script_text.splitlines(keepends=True)
        ex["script_tree"] = ph_tokens(drop_skipped("".join(lines[:script_header_end(lines)])), values) + tree
      for c, b in (blocks or {None: block}).items():
        ex["placeholders"][f"{c}.env" if c else "env"] = {
          "value": "\n".join(b), "layer": None, "used": True,
          "source": f"the environment of {'the run' if not c else c}: the build's env.sh (when submitted: of its snapshot), then the run env "
                    "(machine, environment, codes, study) and the check of requires_run_env"}
      ex["placeholders"]["env_name"] = {"value": values["env_name"], "layer": None, "used": "{env_name}" in s.script_text,
                                        "source": "the environment of the machine (MACHINE%ENV: ENV)"}
      ex["env_block"] = block
      # each build's env.sh (what its environment sources; the page can show it): by the name of its environment, env or SLOT
      ex["env_files"] = {sl: rc["env_sh"] for sl, rc in renders.items()} if insts else {"env": r["env_sh"]}
    values["env"] = "\n".join(block)  # (as the page shows it; the files were filled with the environment's name)
    for c, b in (blocks or {}).items():
      values[f"{c}.env"] = "\n".join(b)
    if blocks:
      values.pop("env")
    if subs:  # ({point_dir} outside a block: each point's)
      values["point_dir"] = " ".join(x["point_dir"] for x in subs)
    for k in sorted(s.one_run) if subs else []:  # (a value in one run: as outside a block, all of them)
      values[k] = " ".join(dict.fromkeys(value_text(x[k]) for x in subs if k in x))
      groups["point"].append(k)
    for k in s.computed if subs else []:  # (and a computed value of them)
      if k not in values and any(k in x for x in sc["points"] or []):
        values[k] = " ".join(dict.fromkeys(value_text(x[k]) for x in sc["points"] if k in x))
        groups["computed"].append(k)
    return out

  def explain_job(self, s: Study, run, layers, merged, sc, values, run_vals, r, launcher, sbatch, at, snap, opt_src, builds) -> dict:
    """How a run's job script comes about (the page's Preview: like a build's Commands): {layers [{n, name, table,
    why, ref, decides}], own [{text, why}] (the options shipyard sets), sbatch [{name, text, tokens, layer, why, events}]
    (the options as the job gets them, each with what set it and what it replaced), dropped, env [{tokens, text, layer,
    why}], requires, launch {srun, rank_wrapper}, script (the run's job.sh: tokens), placeholders {name: {value, source,
    layer, used}}}. at: {layer: the values its settings are filled with}; builds: [(the
    layers of a build, the values its env lines are filled with)]. The layers: the run settings of the configuration (machine, environment, the codes it needs, the
    code), the job script, the study's own on the machine, then where the other placeholders come from."""
    cfg = self.config()
    t, p = run["target"], run["point"]
    tt = cfg.targets[t]
    mach, env = tt["_machine"], tt["_env"]
    L = []

    def layer(name, table, why, ref=None):
      L.append({"n": len(L), "name": name, "table": table, "why": why, "ref": ref, "decides": []})
      return len(L) - 1
    cl = []  # (the configuration's layers: their index, or None for an environment the target does not have)
    group = split_multi(run["instance"]) or []  # (a run group: a build of each code, CODE:INSTANCE|…)
    mine = {c for c, _ in group} or {s.code}
    for where, _ in layers:
      if where.startswith("machines.") and ".envs." in where:
        cl.append(layer(f"environment {cfg.target_title(t)}", where, "the environment its build is in", ["machine", mach]) if env else None)
      elif where.startswith("machines."):
        cl.append(layer(f"machine {cfg.title('machines', mach)}", where, "the machine the run is on", ["machine", mach]))
      else:
        c = where.split(".")[1]
        cl.append(layer(f"code {cfg.title('codes', c)}", where, "the code the study runs" if c in mine else "a code its build needs: its run settings come along",
                        ["code", c]))
    sd = s.data.get("script")
    script_name = s.script_file or str((sd.get(s.code) if isinstance(sd, dict) else sd) or "") or "the job script"
    if s.data_points:  # (an attempt's step.sh: the study's (or its machine's) options and setup, then the step script)
      js = layer(f"step {p['values'].get('step')}", f"{s.name}: steps", "the study's job settings (its #SBATCH options, its setup; its machine's, "
                 "Settings → Job) and the step script of this step (Settings → Steps)", ["study", "steps"])
    else:
      js = layer(f"job script {script_name}" if s.data.get("script") or s.script_file else "the job script", f"{s.name}/{script_name}",
                 "the study's job script" + (f" for {s.job_label(s.job)}" if s.jobs else "") + ": its #SBATCH lines (and tasks per run), the script of each run",
                 ["study", "script"])
    pl = layer(f"this {'data ' if s.data_points else ''}point ({p['slug']})", f"{s.name}: values",
               "the study's values at this point (What varies, and the values worked out of them)", ["study", "values"])
    rl = layer(f"this attempt (repeat {run['rep']})" if s.data_points else f"this run (repeat {run['rep']})", "",
               "the attempt itself: its own directory, its repeat" if s.data_points else "the run itself: its own directory, its repeat")
    bl = layer(f"the builds {' + '.join(cfg.title('codes', c) + ':' + i for c, i in group)}" if group else f"the build {cfg.title('codes', s.code)}:{run['instance']}", "",
               "what the run runs: the directories and vars of its build"
               + ("" if snap else " (when it is submitted: a snapshot of the build, a copy of its install)"), ["build"])

    # the sbatch options: each from where it is set, a later one with the same name replacing it
    ev = {}

    def key(o):
      n = o.split("=", 1)[0].strip()
      return SHORT_OPTIONS.get(n, n)

    def opt(tpl, text, n, why=None, vals=values):
      k, prev = key(text), ev.get(key(text))
      act = "set" if not prev else "same" if prev[-1]["text"] == text else "change"
      ev.setdefault(k, []).append({"layer": n, "text": text, "tokens": ph_tokens(tpl, vals) if tpl else [{"t": text}],
                                    "action": act, "why": why})
    for (where, tbl), n in zip(layers, cl):
      for o in run_table(tbl, where).get("sbatch", []):
        opt(o, s.fill(o, at[where], "sbatch", True), n, vals=at[where])  # (lenient: one replaced since may not work out)
    lines = s.script_text.splitlines(keepends=True)
    tpls = sbatch_templates("".join(lines[:script_header_end(lines)]))
    own_js = [o for o in sc["sbatch"] if o not in sc["added"]]
    for i, o in enumerate(own_js):
      opt(tpls[i] if len(tpls) == len(own_js) else None, o, js)
    for o in sc["added"]:
      opt(None, o, js, f"of tasks per run ({s.tasks})")
    opts = []
    for o in sbatch:
      e = ev[key(o)][-1]
      opts.append({"name": key(o), "text": o, "tokens": e["tokens"], "layer": e["layer"], "why": e["why"], "events": ev[key(o)]})
      if e["layer"] is not None:
        L[e["layer"]]["decides"].append(key(o))

    # the run environment: the configuration's lines (each once), the study's on the machine, the values used as env
    env_lines, seen = [], set()
    for (where, tbl), n in zip(layers, cl):  # (each once as filled: a run group's builds may have other values)
      for line in as_lines(run_table(tbl, where).get("env")):
        for vs in (vs for has, vs in builds if where in has):
          text = s.fill(line, vs, "run env")
          if text not in seen:
            seen.add(text)
            env_lines.append({"tokens": ph_tokens(line, vs), "text": text, "layer": n})
    for line, v in zip(sc["runtime"]["env"], sc["runtime"]["env_from"]):
      env_lines.append({"tokens": [{"t": line}], "text": line, "layer": js if v == "profile" else pl,
                        "why": "the profiler's setup (Profile)" if v == "profile" else f"the value {v}, used as an environment variable"})
    for e in env_lines:
      if e["layer"] is not None:
        L[e["layer"]]["decides"].append("run env")

    # {launcher}: the launch command and the rank wrapper
    first = [(x, n) for x, n in zip(layers, cl) if not group or not x[0].startswith("codes.") or x[0].split(".")[1] in {group[0][0], *(d for d, _ in r["order"])}]
    srun_l = next((n for (where, tbl), n in reversed(first) if "srun" in run_table(tbl, where)), None)
    rw_l = next((n for (where, tbl), n in reversed(first) if "rank_wrapper" in run_table(tbl, where)), None)
    for n, what in ((srun_l, "launch"), (rw_l, "rank_wrapper")):
      if n is not None:
        L[n]["decides"].append(what)
    launch_src = (f"the launch command of {L[srun_l]['name']} ({L[srun_l]['table']}" + (".launch)" if srun_l in cl else ": launch)")
                  if srun_l is not None else ("srun: the default with Slurm" if launcher == "slurm" else "empty: no scheduler (none is configured)"))
    if rw_l is not None:
      launch_src += f", then the rank wrapper of {L[rw_l]['name']} ({L[rw_l]['table']}.rank_wrapper)"

    # the placeholders: their values and where they come from
    res = sc["res"]
    run_desc = {"study": "the study's name", "study_dir": "the study's directory on the machine", "target": "the machine (and environment) of the run",
                "repeat": "the repeat of the point (1, 2 …)", "point": "the point's name (its directory)",
                "run_dir": "the run's own directory: it runs there, its files are there",
                "point_dir": "the point's own directory: in a run of several points (values in one run, a run group) a directory of each in the run's, named after the point "
                             "(inside a # shipyard: for block that point's; outside all of them), else the run's own; made before the job script runs. "
                             "{point_dir}/out.txt as an output file is each point's",
                "shared_dir": "a directory runs share (a tune cache …): [shared] scope, by default the repeats of the point on this machine, a new one per build; made by the job, never emptied by shipyard, not copied back",
                "instance": "the build the study runs (its variant, commit, parameters)"}
    scaling = (s.scaling or {}).get("over")
    given = {}  # (the configuration's options that count for {nodes}, {ntasks}: {--name: (where it is set, its layer)})
    for o in sc["counted"]:
      w = opt_src[option_values([o]).popitem()[0]]
      given[option_key(o)] = (f"{option_key(o)} of {run_layer_name(cfg, w)} ({w}.sbatch)", next((c for (wh, _), c in zip(layers, cl) if wh == w), None))
    used = set()
    for e in [*(x for o in opts for x in o["tokens"]), *(x for e in env_lines for x in e["tokens"])]:
      if "ph" in e:
        used.update(e.get("names") or [e["ph"]])  # (an expression: each value in it)
    script = ph_tokens(drop_skipped(s.script_text), values)
    used |= {n for e in script if "ph" in e for n in e.get("names") or [e["ph"]]}
    for k in reversed(list(s.computed)):  # (a computed value used: the values it is worked out of too)
      if k in used:
        used |= set(calc_names(s.computed[k]))
    ph = {}
    for k, v in values.items():
      if k in run_vals:
        src, n = run_desc.get(k, "the run"), rl
      elif k in p["values"]:
        n = pl
        src = ("varies (What varies)" if k in s.axes else "varies, paired with others (What varies)" if k in s.zip
               else "the scaling: worked out of the problem size" if scaling and k in (scaling, f"{scaling}_grid", "size", "global_size", "local_size")
               else "a value of the study, worked out for this point")
      elif k in s.computed:
        src, n = f"computed (What varies): {k} = {s.computed[k]}", pl
      elif k == "nodes" and "--nodes" in given:
        src, n = given["--nodes"]
      elif k == "nodes" and "--ntasks-per-node" in given and v not in ("1", 1) and not any(o.startswith("--nodes=") for o in sc["sbatch"]):
        src, n = f"the nodes the run's tasks need, by {given['--ntasks-per-node'][0]}", js
      elif k == "nodes":
        src, n = ("the job script: the nodes its tasks need (--ntasks / --ntasks-per-node)" if v not in ("1", 1) and not any(o.startswith("--nodes=") for o in sc["sbatch"])
                  else "--nodes of the job script's #SBATCH lines, else of the configuration's sbatch options (1 without)") + (res["aside"] if "--nodes=" in res.get("aside", "") else ""), js
      elif k == "ntasks":
        of = [x[0] for o, x in given.items() if o in re.findall(r"--[a-z-]+", (res.get("ntasks_from") or "").split(";")[0])]
        by = (res.get("ntasks_from") or "").removesuffix(res.get("aside", ""))
        by = re.sub(r" \(the configuration's [^)]*\)$", "", by) if of else by  # (named here)
        src, n = (f"{'the job' if of else 'the job script'}: {by}" + "".join(f"; {x}" for x in of) + res.get("aside", "") if res.get("ntasks_from")
                  else "a guess: nothing gives the number of tasks (tasks per run, or --ntasks …)" + res.get("aside", "")), js
      elif k == "launcher":
        src, n = launch_src, srun_l if srun_l is not None else rw_l
      elif k == "args":
        src, n = "the values used as flags (Values: used as a flag)", pl
      elif k == "profile":
        src, n = "the profiler's command (Profiling): every run" + ("" if v else ": none is set"), js
      elif k in opt_src:
        w = opt_src[k]
        src = f"the sbatch option --{k[7:].replace('_', '-')} of {run_layer_name(cfg, w)} ({w}.sbatch), as the configuration sets it"
        n = next((c for (wh, _), c in zip(layers, cl) if wh == w), None)
      elif k in merged["vars"]:
        w = merged["vars_src"][k]
        src, n = f"a run var of {run_layer_name(cfg, w)} ({w}.vars)", next((c for (wh, _), c in zip(layers, cl) if wh == w), None)
      elif k in r["var_src"]:
        src, n = f"a build var of {r['var_src'][k]}", bl
      elif k in r["values"]:
        src, n = BUILTIN.get(k) or ("of a code it needs" if "." in k else "a var of its build (vars of the machine, environment or code)"), bl
        if not snap and k in ("prefix", "build"):
          src += " (when submitted: in its snapshot)"
      else:
        src, n = "shipyard", None
      ph[k] = {"value": value_text(v), "source": src, "layer": n, "used": k in used}
    for k in sorted(used):
      if k in ph and ph[k]["layer"] is not None and k not in L[ph[k]["layer"]]["decides"]:
        L[ph[k]["layer"]]["decides"].append("{" + k + "}")
    for x in L:
      x["decides"] = list(dict.fromkeys(x["decides"]))
    req = merged["requires_run_env"] + [v for v in s.data.get("run", {}).get("requires_run_env", []) if v not in merged["requires_run_env"]]
    return {"layers": L, "sbatch": opts, "dropped": sc["dropped"], "env": env_lines, "requires": req, "script": script,
            "launch_source": launch_src, "placeholders": ph, "launcher": launcher}
