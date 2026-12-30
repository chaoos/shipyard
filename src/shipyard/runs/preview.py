"""The study form's server side: the draft check, previews of a run, the sources and patches, builds, programs, extract,
profile."""

from __future__ import annotations
import os
import re
import shlex
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

from ..hub import EOF, git
from ..params import split_instance, value_text
from ..render import build_paths, prepare_body, recipe_text, script_label, template_dest
from ..studies import (build_id, by_rows, by_text, is_by, split_multi, uenv_run, point_rows, source_path, RUN_SCRIPT,
                       check_extract, check_outputs, check_path, extract_from_form, outputs_from_form, extract_metrics,
                       job_script, merge_options, merge_run, task_file, own_options, point_dir_of, study_sources, study_to_form,
                       study_toml, point_values, runs_dropped)
from .helpers import cells_of, one_build_of, unit_label, code_of, udiff
from .resolve import computed_shown

if TYPE_CHECKING:
  from ..studies import Study


class Previews:
  """Yard: the study form's server side."""

  def preview_run(self, s: Study, pick: dict | None) -> tuple:
    """(the chosen run, or the first without a problem; how it runs; its array; all runs (brief); problems) of a study
    (for the page: before it is saved). Where on the machine: its root as configured (not asked for). Each of all runs
    names its builds (CODE:VARIANT: a run group's each): whose job script it has."""
    runs, problems = self.runs_of(s)
    brief = [{"code": r["code"], "unit": r["unit"], "target": r["target"], "slug": r["point"]["slug"], "rep": r["rep"], "values": r["point"]["values"],
              "builds": list(r.get("builds_of") or [build_id(r["code"], r["variant"])]), "problem": r["problem"], "node_hours": r["node_hours"], "instance": r["instance"],
              **(self.table_part(r) if r["rep"] == 1 else {})} for r in runs]  # (the points' table: of the first repeat, the answer stays small)
    pick = pick or {}
    run = next((r for r in runs if r["target"] == pick.get("target") and r["point"]["slug"] == pick.get("slug")
                and r["rep"] == int(pick.get("rep") or 1)), None)
    if run and run["problem"]:  # (it has one since it was picked: another run of its job script, if one has none)
      ok = [r for r in runs if r["unit"] == run["unit"] and not r["problem"]]
      run = next((r for r in ok if r["target"] == run["target"]), ok[0] if ok else run)
    run = run or next((r for r in runs if not r["problem"]), None) or (runs[0] if runs else None)
    if run is None:
      raise ValueError("no runs: choose targets")
    if run["problem"] or not run["instance"]:
      raise ValueError(f"{run['target']} {run['point']['slug']}: {run['problem']}")
    m = self.machine(run["target"])
    root = self.root(m, resolve=False) or m.root_expr
    rr = self.resolve_run(s, run, root, None, explain=True)
    rr["all_runs"] = runs  # (study_preview: {launcher} on each machine)
    a = {"id": "N", "jobdir": f"{root}/studies/{s.name}/jobs/aN", "ntasks": sum(
           1 for r in runs if r["target"] == run["target"] and r["code"] == run["code"] and r["instance"] == run["instance"] and not r["problem"]),
         "target": run["target"], "sbatch": rr["sbatch"], "env_sh": f"{root}/snapshots/b…/env.sh",
         "requires_run_env": rr["requires_run_env"], "launcher": rr["launcher"]}
    return run, rr, a, brief, problems

  @staticmethod
  def table_part(r: dict) -> dict:
    """What the points' table of What varies shows of a run beside its values: {computed}, values in one run {subs
    [{slug, values, computed}]} (computed_shown)."""
    out = {"computed": r["computed"]} if r.get("computed") is not None else {}
    if r.get("sub_computed") is not None:
      out["subs"] = [{"slug": x["slug"], "values": x["values"], "computed": c} for x, c in zip(r["point"]["subs"], r["sub_computed"])]
    return out

  def study_preview(self, name, form, location=None, pick=None) -> dict:
    """The page's form, worked out without saving it: its runs, and for one run its job script, its files, the
    placeholders it has and the script of its job array."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      out = {"runs": [], "problems": []}
      try:
        out["config_uses"] = self.config_uses(s)  # (the Summary's: where each value is used)
      except ValueError:  # (said below)
        pass
      try:
        out["unused"] = self.unused_values(s)  # (the Summary's: values that change nothing in the runs of a job script)
      except ValueError:
        pass
      if s.data_points:  # (an attempt of a data point: its step.sh, the job it would be in)
        out.update(self.points_preview(s, pick, dr["old"]))
        return out
      try:
        run, rr, a, out["runs"], out["problems"] = self.preview_run(s, pick)
      except ValueError as e:
        out["error"] = str(e)
        out["source_files"] = s.source_checks
        if not out["runs"]:
          try:
            pts, _ = s.points()
            out["runs"] = [{"target": "", "slug": p["slug"], "rep": 1, "values": p["values"], "problem": p["problem"],
                            **({} if p["problem"] else {"computed": computed_shown(s, p["values"])})} for p in pts]
          except ValueError:
            pass
        return out
      out["source_files"] = s.source_checks
      out["pick"] = {"target": run["target"], "slug": run["point"]["slug"], "rep": run["rep"], "code": run["code"], "unit": run["unit"]}
      out.update({k: rr[k] for k in ("script", "files", "sbatch", "dropped", "launcher", "run_dir", "run_env", "res")})
      out["files"] = {k: v for k, v in rr["files"].items() if k != RUN_SCRIPT}
      rd = rr["render"]
      if rd.get("study_recipe"):  # (the study changes the build: how)
        out["build"] = {"instance": run["instance"], "changes": recipe_text(rd["study_recipe"]),
                        "scripts": {k: rd[k + "_sh"] for k in ("prepare", "configure", "build", "install") if rd.get(k + "_sh")},
                        "edits": sum(1 for x in rd["study_recipe"] if x["as"] in ("patch", "template", "script"))}
      out["array_script"] = job_script(s, a)
      out["job"] = rr["explain"]  # (how its job script comes about: the page's one view of it)
      out["job"].update(own=[{"text": o, "why": w} for o, w in own_options(s, a)] if a["launcher"] == "slurm" else [],
                        ntasks=a["ntasks"], jobdir=a["jobdir"], env_sh=a["env_sh"], run_dir=rr["run_dir"], study=s.name,
                        task=task_file(rr), files=sorted(k for k in rr["files"] if k != RUN_SCRIPT))
      out["machines"] = self.machines_run(s)
      out["warnings"] = list(dict.fromkeys(runs_dropped(dr["old"]) + s.args_warnings() + s.profile_warnings([{"target": r["target"], "res": r["res"], "problem": r["problem"]}
                                            for r in rr["all_runs"]], {m["target"]: m["launcher"] for m in out["machines"]}))) + s.output_warnings(rr["all_runs"])
      out["warnings"] += [x["text"] for x in out.get("unused", [])]
      out["expected"] = s.when_counts(rr["all_runs"])  # (the Output tab's: of how many runs each file with a condition is copied back)
      for mr in out["machines"]:  # (the run there: {launcher}, its job script; the point picked, else the first there)
        there = [r for r in rr["all_runs"] if r["target"] == mr["target"] and r["unit"] == mr.get("code", r["unit"])
                 and not r["problem"] and r["instance"]]
        o = run if mr["target"] == run["target"] and mr.get("code", run["unit"]) == run["unit"] else next(
          (r for r in there if r["point"]["slug"] == run["point"]["slug"] and r["rep"] == run["rep"]), there[0] if there else None)
        if not o:
          mr["launch_error"] = "no run there without a problem"
          continue
        try:
          if o is run:
            r2 = rr
          else:
            m = self.machine(o["target"])
            r2 = self.resolve_run(s, o, self.root(m, resolve=False) or m.root_expr, None)
        except ValueError as e:
          mr["launch_error"] = str(e)
          continue
        mr.update({"launch": r2["values"].get("launcher", ""), "script": r2["script"], "run_sbatch": r2["sbatch"], "res": r2["res"],
                   "slug": o["point"]["slug"], "rep": o["rep"]})
      out["node_hours"] = s.node_hours(rr["res"])
      out["placeholders"] = self.preview_placeholders(s, rr)
      return out

  @staticmethod
  def preview_placeholders(s: Study, rr: dict) -> list[dict]:
    """The placeholders a run (an attempt) has, in groups, as the page lists them: [{name, value, group, where}]."""
    shown = set()
    ph = []
    def add(group, keys, src=None):
      for k in keys:
        if k in rr["values"] and k not in shown:
          shown.add(k)
          ph.append({"name": k, "value": value_text(rr["values"][k]), "group": group, **({"where": src[k]} if src else {})})
    lead = list(s.lead_axes())
    over = (s.scaling or {}).get("over")
    add("scaling", [over, f"{over}_grid", "global_size", "size", "local_size"] if over else [])
    for x in ph if getattr(s, "size_alias", False) else []:  # ({size}: {global_size}'s name of before)
      if x["name"] == "size":
        x["alias"] = "global_size"
    add("point", [k for k in rr["groups"]["point"] if k not in lead])
    add("computed", rr["groups"]["computed"], {k: f"= {s.computed[k]}" for k in rr["groups"]["computed"]})
    add("launch", rr["groups"]["launch"])
    add("run", rr["groups"]["run"])
    add("build", sorted(rr["groups"]["build"]))
    add("machine", sorted(rr["groups"]["machine"]))
    add("machine", sorted(rr["groups"]["options"]), rr["groups"]["options"])
    add("vars", sorted(rr["groups"]["vars"]), rr["groups"]["vars"])
    add("runvars", sorted(rr["groups"]["runvars"]), rr["groups"]["runvars"])
    for x in ph:  # ({env}, {CODE.env}: several lines; in the list what they are)
      if x["name"] == "env" or x["name"].endswith(".env") and x["value"].startswith("# {"):
        b = x["value"].split("\n")
        n = sum(1 for y in b[2:] if not y.startswith(("[ -n", "{ echo")))
        x["value"] = f"source {b[1].split(' ', 1)[1]} + {n} line{'s' if n != 1 else ''} of the run settings"
    return ph

  def study_check(self, name, form=None, raw=None, location=None, base=None) -> dict:
    """The page's form (raw: its study.toml as typed, of a study there) checked as Save would, nothing written; lighter
    than study_preview (its points, not its runs). {toml (the study.toml Save writes), errors [{msg, path (the form's
    keys down to the field: a FieldError's), tab}], problems (of its points), files [{file, action, diff, same (only
    written anew: the same values)}] (what Save changes), changed, base (the study's now), stale_base (not the base
    the page had), form (raw: the form of it)}. What is wrong with the draft is in errors: it never raises for it."""
    out = {"toml": None, "errors": [], "problems": [], "files": [], "changed": False, "base": None, "stale_base": False}
    if name:
      out["base"] = self.study_base(name)
      out["stale_base"] = bool(base) and base != out["base"]
    try:
      if raw is not None:
        if not name:
          raise ValueError("a new study: its form (it has no study.toml yet)")
        f, _ = self.study_entry(name)
        out["toml"] = raw = str(raw)
        out["files"] = self.check_files(f.parent, {f.name: raw}, f.name)
        with self.raw_study(name, raw) as s:
          out["problems"] = s.points()[1]
        out["form"] = {**study_to_form(tomllib.loads(raw), f.parent), "name": name}
      else:
        form = form or {}
        dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
        out["toml"] = study_toml(dr["data"])
        out["files"] = self.check_files(dr["target"].parent, {dr["f"].name: out["toml"], **dr["files"]}, dr["f"].name, dr["data"],
                                        study_sources(dr["old"]) - set(dr["files"]))
        with self.draft_study(dr) as s:
          out["problems"] = s.points()[1]
          self.assumed_values(s, form.get("had"), strict=False)
    except ValueError as e:  # (a FieldError: where in the form, its tab)
      out["errors"].append({"msg": str(e), "path": getattr(e, "path", None), "tab": getattr(e, "step", None)})
    out["changed"] = any(not x.get("same") for x in out["files"])
    return out

  @staticmethod
  def check_files(d: Path, texts: dict, toml: str, data=None, gone=()) -> list[dict]:
    """What writing texts ({file of the study's directory d: text}) and removing gone changes: [{file, action (create,
    write, remove), diff}], the files as they are left out; study.toml (toml) of the same values as data: same."""
    out = []
    def now(rel):
      try:
        return (d / rel).read_text()
      except (OSError, UnicodeDecodeError):
        return None
    for rel, text in texts.items():
      was = now(rel)
      if was == text:
        continue
      x = {"file": rel, "action": "create" if was is None else "write", "diff": udiff((was or "").splitlines(), text.splitlines())}
      if rel == toml and was is not None and data is not None:
        try:
          x["same"] = tomllib.loads(was) == data
        except tomllib.TOMLDecodeError:
          pass
      out.append(x)
    for rel in sorted(gone):
      was = now(rel)
      if was is not None:
        out.append({"file": rel, "action": "remove", "diff": udiff(was.splitlines(), [])})
    return out

  def machines_run(self, s: Study) -> list[dict]:
    """How a study runs on each of its targets (the Summary's check): [{target, launcher (what it runs with), own (the
    configuration's launcher), sbatch (the configuration's options and the study's own there), on (it has its own)}]."""
    cfg, out, seen = self.config(), [], set()
    labels = list(dict.fromkeys(unit_label(s, u) for u in s.units))
    for unit in s.units:  # (the builds that run alone: by code; each run group)
      label = unit_label(s, unit)
      bs = s.groups[unit]["builds"] if isinstance(unit, int) else [b for b in s.builds if b[0] == unit[0] and b not in s.group_of]
      c = bs[0][0]
      ts = [x for x in dict.fromkeys(y for b in bs for y in s.targets_of[b[0]][b[1]])
            if not isinstance(unit, int) or all(x in s.targets_of[b[0]][b[1]] for b in bs)]
      for t in ts:
        if (label, t) in seen:
          continue
        seen.add((label, t))
        ct = cfg.targets[t]
        layers = [(None, cfg.machines[ct["_machine"]].get("run", {})), (None, ct.get("_env_run", {})), (None, cfg.codes[c].get("run", {}))]
        merged = merge_run(layers)
        own = merged["launcher"] or "slurm"
        out.append({"target": t, "launcher": s.launcher or own, "own": own, "sbatch": merge_options(merged["sbatch"]),
                    "config_sbatch": merged["sbatch"]}
                   | ({"code": label} if len(labels) > 1 else {}))
    return out

  def source_preview(self, name, form, location=None, pick=None) -> dict:
    """The study's changes to the source (its templates and scripts) for one run's point, tried on a throwaway copy
    of the code at the commit its build uses (a shared clone of the local clone, in a temporary directory: the
    clone is not touched), here, not on the machine. {sha, variant, slug, values, steps: [{as, label, ok, output,
    diff, file?, dest?, before?, after?}]}: each step's diff from the state before it."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      run, *_ = self.preview_run(s, pick)
      s, run = one_build_of(s, run)
      _, rec = s.recipe({**run["point"]["values"], "code": run["code"], "variant": run["variant"]})
      edits = [x for x in rec if x["as"] in ("patch", "template", "script")]
      if not edits:
        raise ValueError("the study changes no files of the source (no patch, no marker in a file, no script on the source)")
      commit = split_instance(run["instance"])[2] or self.pin_of(s, run["variant"])[0]
      if not commit:
        snap = self.snapshot(s.code, run["variant"])
        if "error" in snap:
          raise ValueError(f"{s.code}:{run['variant']}: {snap['error']}")
        commit = snap["sha"]
      path = Path(self.config().codes[s.code]["path"]).expanduser()
      out = {"sha": commit[:12], "variant": run["variant"], "slug": run["point"]["slug"],
             "values": {k: value_text(v) for k, v in run["point"]["values"].items()}, "steps": []}
      with tempfile.TemporaryDirectory(prefix="shipyard-source-") as tmp:
        git("clone", "-q", "--shared", "--no-checkout", str(path), tmp, timeout=300)
        git("checkout", "-q", "--detach", commit, cwd=tmp, timeout=300)
        who = {"GIT_AUTHOR_NAME": "shipyard", "GIT_AUTHOR_EMAIL": "shipyard@localhost",
               "GIT_COMMITTER_NAME": "shipyard", "GIT_COMMITTER_EMAIL": "shipyard@localhost"}

        def read(rel):
          f = Path(tmp, rel)
          try:
            return f.read_text(errors="replace")[:200000] if f.is_file() else None
          except OSError:
            return None
        for x in edits:
          if x["as"] == "patch":
            step = {"as": "patch", "file": x["file"], "label": f"patch of {x['file']}" + (
              f" with {', '.join(f'{k} → {v}' for k, v in x['values'].items())}" if x.get("values") else "")}
          elif x["as"] == "template":
            step = {"as": "template", "file": x["file"], "dest": template_dest(x["file"]),
                    "label": f"{x['marker']} in {x['file']} → {x['value']}", "before": read(x["file"])}
          elif x.get("file"):
            step = {"as": "script", "file": x["file"], "label": f"{x['file']} {x['args']}".strip() + f" ({script_label(x)})"}
          else:
            step = {"as": "script", "label": f"{x['lang']} script of the study ({script_label(x)})"}
          git("add", "-A", cwd=tmp, timeout=300)
          try:
            r = subprocess.run(["bash", "-c", "set -eo pipefail\n" + prepare_body([x])], cwd=tmp, capture_output=True,
                               text=True, timeout=120, stdin=subprocess.DEVNULL)
            step["ok"], step["output"] = r.returncode == 0, (r.stdout + r.stderr)[-20000:]
            if r.returncode:
              step["output"] += f"(it ended with exit status {r.returncode})\n"
          except subprocess.TimeoutExpired:
            step["ok"], step["output"] = False, "stopped: it ran longer than 2 minutes"
          git("add", "-A", "-N", cwd=tmp, timeout=300)
          step["diff"] = subprocess.run(["git", "diff", "--no-color", "--no-ext-diff"], cwd=tmp, capture_output=True,
                                        text=True, timeout=300).stdout[:200000]
          if x["as"] == "template":
            step["after"] = read(step["dest"])
          git("add", "-A", cwd=tmp, timeout=300)
          git("-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "--no-verify", "-m", "step", cwd=tmp, env=who, timeout=300)
          out["steps"].append(step)
      return out

  # the study's patches (tab Patch): edits of the code's files, as git diffs of the source the study builds
  def patch_base(self, name, form) -> dict:
    """The source the form's patches are made on: {code, variant, sha, path (the local clone)}: the commit the
    study's builds of its first variant use (pinned; else the variant's, as it is now)."""
    cfg = self.config()
    code = str(form.get("patch_code") or "") if str(form.get("patch_code") or "") in (form.get("codes") or []) else str(form.get("code") or "")
    if code not in cfg.codes:
      raise ValueError("choose the code first (Where)")
    vo = form.get("variants_of") if isinstance(form.get("variants_of"), dict) else {}
    v = str(((vo.get(code) if vo.get(code) else None) or (form.get("variants") if code == form.get("code") else None) or ["default"])[0] or "default")
    sha = self.pins(name).get(f"{code}:{v}") if name and str(form.get("commit") or "pin") == "pin" else None
    if not sha:
      snap = self.snapshot(code, v)
      if "error" in snap:
        raise ValueError(f"{code}:{v}: {snap['error']}")
      sha = snap["sha"]
    return {"code": code, "variant": v, "sha": sha, "path": Path(cfg.codes[code]["path"]).expanduser()}

  def source_files(self, name, form) -> dict:
    """The files of the source the patches are made on: {code, variant, sha, files}."""
    b = self.patch_base(name, form)
    out = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", b["sha"]], cwd=b["path"], capture_output=True,
                         timeout=120)
    if out.returncode:
      raise ValueError(f"{b['code']}: {out.stderr.decode(errors='replace').strip()}")
    return {"code": b["code"], "variant": b["variant"], "sha": b["sha"][:12],
            "files": [f for f in out.stdout.decode(errors="replace").split("\0") if f]}

  def source_text(self, b: dict, file) -> str:
    f = source_path(file, "the file")
    r = subprocess.run(["git", "show", f"{b['sha']}:{f}"], cwd=b["path"], capture_output=True, timeout=120)
    if r.returncode:
      raise ValueError(f"{f}: not in {b['code']} at {b['sha'][:12]}")
    if b"\0" in r.stdout[:65536] or len(r.stdout) > 2_000_000:
      raise ValueError(f"{f}: not a text file (or larger than 2 MB): it cannot be edited here")
    return r.stdout.decode(errors="replace")

  def source_file(self, name, form, file, diff=None) -> dict:
    """A file of the source to edit: {file, sha, original, text (with the study's patch of it, if any), error?}."""
    b = self.patch_base(name, form)
    original = self.source_text(b, file)
    out = {"file": source_path(file, "the file"), "sha": b["sha"][:12], "original": original, "text": original}
    if diff:
      with tempfile.TemporaryDirectory(prefix="shipyard-patch-") as tmp:
        p = Path(tmp, out["file"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(original.encode())
        r = subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=tmp, input=diff.encode(), capture_output=True,
                           timeout=120, env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(Path(tmp).parent)))
        if r.returncode:
          out["error"] = (f"the edit does not apply to {out['file']} at {out['sha']} (the code changed): the file is shown "
                          f"as it is there; edit it again. {r.stderr.decode(errors='replace').strip()}")
        else:
          out["text"] = p.read_bytes().decode(errors="replace")
    return out

  def patch_diff(self, name, form, file, text) -> dict:
    """The git diff of an edited file of the source (text) from the source the patches are made on: {file, diff}
    (empty: no change)."""
    b = self.patch_base(name, form)
    f = source_path(file, "the file")
    original = self.source_text(b, f)
    text = str(text)
    if "\r\n" in original and "\r\n" not in text:  # (the page has only \n)
      text = text.replace("\n", "\r\n")
    with tempfile.TemporaryDirectory(prefix="shipyard-patch-") as tmp:
      for side, t in (("a", original), ("b", text)):
        p = Path(tmp, side, f)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(t.encode())
      r = subprocess.run(["git", "diff", "--no-index", "--no-color", "--no-ext-diff", "--src-prefix=", "--dst-prefix=",
                          "--", f"a/{f}", f"b/{f}"], cwd=tmp, capture_output=True, timeout=120,
                         env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(Path(tmp).parent)))
      if r.returncode not in (0, 1):
        raise ValueError(f"git diff: {r.stderr.decode(errors='replace').strip()}")
    return {"file": f, "sha": b["sha"][:12], "diff": r.stdout.decode(errors="replace")}

  def study_builds(self, name, form, location=None, fresh=False) -> dict:
    """The builds the form's runs need (the study as on the page, saved or not), with their state: {code, compile
    (the values used at compile time), builds: [{target, variant (the build's instance), base, values, label, runs,
    slug, state, reasons, ok, last, active, error}], problems}. The same builds as submitting asks for (a build is
    named by its compile-time changes and commit): a study submitted later uses them. fresh: the code's commits
    looked at anew (as submitting does)."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      if fresh:
        for c in s.codes:
          for v in s.variants_of[c]:
            self.snapshot(c, v, fresh=True)
          for ref in self.study_refs(s.view(c)):
            self.ref_snapshot(c, ref, fresh=True)
      runs, problems = self.runs_of(s)
      names = list(s.build_names())  # (the values compiled in: [build]'s fields, the patches' lines)
      builds = {}
      for run in runs:
        if not run["instance"] or run["problem"]:
          continue
        for key in cells_of(run["code"], run["target"], run["instance"]):
          if key not in builds:
            vals = run["point"]["values"]
            builds[key] = {"code": key[0], "target": key[1], "variant": key[2], "base": split_instance(key[2])[0],
                           "values": {n: value_text(vals[n]) for n in names if n in vals},
                           "label": self.render_params(s, key[2]), "runs": 0, "slug": run["point"]["slug"]}
          builds[key]["runs"] += 1
    memo = {}
    for b in builds.values():
      try:
        c = self.cell(b["code"], b["target"], b["variant"], memo)
        b.update(state=c["state"], reasons=c["reasons"], ok=c["ok"], last=c["last"], active=c["active"], error=c.get("error"))
      except Exception as e:
        b.update(state="error", reasons=[], ok=None, last=None, active=[], error=str(e))
    return {"code": s.code, "codes": s.codes, "compile": names, "builds": list(builds.values()), "problems": problems}

  def build_study(self, name, form, location=None, only=None) -> dict:
    """Build what the form's runs need (only: [[target, instance]]; default: all) that is not up to date and not
    under way, with the codes they need: the same builds as submitting asks for. Then study_builds."""
    info = self.study_builds(name, form, location, fresh=True)
    want = {tuple(x) for x in only} if only else None
    with self.lock:
      todo = [(b["code"], b["target"], b["variant"]) for b in info["builds"]
              if (want is None or (b["target"], b["variant"]) in want or (b["target"], b["variant"], b["code"]) in want)
              and b["state"] not in ("up to date", "running", "starting", "queued")]
      with self.quiet():
        ids = self.request(todo) if todo else []
    self.wake.set()
    if ids and name:  # (of a study saved: a new one has no log yet)
      self.event("build", "study", name, f"Build: {len(set(ids))} build{'s' if len(set(ids)) > 1 else ''}", {"builds": sorted(set(ids))},
                 of=[*{("machine", k[1].split("%")[0]): 1 for k in todo}, *{("code", k[0]): 1 for k in todo}])
    return {**self.study_builds(name, form, location), "requested": ids}

  def build_programs(self, name, form, location=None, pick=None, build=None) -> dict:
    """What the build of a run of the study (the form's; pick: which run) has on its machine, for the job script:
    the programs (executable files) in its {prefix}, or, without an install step, in its {build} (what a snapshot
    takes). build: CODE:VARIANT, which of the study's builds (a run that has it, on the run's machine if one there
    has; default the run's first). {target, variant, instance, install_step, places: [{ph, path, of, exists, files,
    programs}], build, builds (the study's, CODE:VARIANT)}."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      run, rr, *_ = self.preview_run(s, pick)
      builds = [build_id(c, v) for c, v in s.builds]
      want = tuple(str(build).split(":", 1)) if build and str(build) in builds else None

      def has(r):  # (the run has the build wanted)
        pairs = split_multi(r["instance"]) or [((code_of(r) or s.code), r["instance"])]
        return any((x, split_instance(i)[0]) == want for x, i in pairs)
      if want and not has(run):
        there = [r for r in rr["all_runs"] if r["instance"] and not r["problem"] and has(r)]
        run = next((r for r in there if r["target"] == run["target"]), there[0] if there else run)
      sv, run = one_build_of(s, run, *(want or ()))
      code = code_of(run) or sv.code
    target, variant, inst = run["target"], run["variant"], run["instance"] or run["variant"]
    try:
      install = bool(self.render(code, target, variant)["install_sh"])
    except Exception:
      install = True
    m = self.machine(target)
    root = self.root(m)
    _, ps, _ = split_instance(inst)
    ph = "prefix" if install else "build"
    places = []
    if ps is not None:  # (the run's study build, then the variant's own: the study build may not be built yet)
      places.append({"ph": ph, "path": build_paths(root, target, code, inst)[ph], "of": "this run's study build"})
    places.append({"ph": ph, "path": build_paths(root, target, code, variant)[ph], "of": f"the build of {build_id(code, variant) if len(s.codes) > 1 else variant}"})
    q = shlex.quote
    script = "".join(f'echo "@@ {i}"; if [ -d {q(p["path"])} ]; then echo "DIR $(find {q(p["path"])} -type f 2> /dev/null | head -100000 | wc -l)"; '
                     f'find {q(p["path"])} -maxdepth 4 \\( -name CMakeFiles -o -name .git -o -name "_deps" \\) -prune -o -type f -perm -u+x -print '
                     f'2> /dev/null | head -400; fi\n' for i, p in enumerate(places))
    out = m.sh(script, timeout=120).decode("utf-8", "replace").splitlines()
    cur = None
    for p in places:
      p.update(exists=False, files=0, programs=[])
    for line in out:
      if line.startswith("@@ "):
        cur = places[int(line[3:])]
      elif cur is not None and line.startswith("DIR "):
        cur["exists"], cur["files"] = True, int(line[4:] or 0)
      elif cur is not None and line.startswith(cur["path"] + "/"):
        rel = line[len(cur["path"]) + 1:]
        if not re.search(r"\.(so(\.[\d.]+)?|a|o|dylib|cmake)$", rel):
          cur["programs"].append(rel)
    for p in places:  # (bin/ first, then by depth and name)
      p["programs"].sort(key=lambda r: (not r.startswith("bin/"), r.count("/"), r))
      p["programs"] = p["programs"][:120]
    return {"target": target, "variant": variant, "instance": inst, "install_step": install, "places": places,
            "build": build_id(code, split_instance(inst)[0]), "builds": builds}

  def try_extract(self, name, form, run_id=None, sample=None) -> dict:
    """The values taken (the form's, without hooks) from a finished run's copied-back files (run_id: of the study
    name), or from a sample (text) as one of its files: {values, problems, files}."""
    outputs = {k: o["path"] for o in check_outputs(outputs_from_form(form.get("outputs") or []), "output files") for k in (o.get("there"), o["name"]) if k}
    rows = check_extract(extract_from_form(form.get("extract") or []), "values taken", outputs)
    if not rows:
      raise ValueError("no values to take yet: add one")
    stub = type("Stub", (), {"extract": rows, "output_paths": outputs, "hook": staticmethod(lambda *a: None)})()
    with tempfile.TemporaryDirectory() as tmp:
      if run_id:
        r = self.one("SELECT * FROM runs WHERE id=? AND study=?", (int(run_id), name), f"No run {run_id} of {name}")
        s = self.study(r["study"])
        d = self.local_run_dir(s, r)
        if not d.exists():
          raise ValueError(f"run {run_id}: its files are not copied back (it has not ended)")
        values = point_values(point_rows(r)[0])  # (a run of several points: its first)
        pdir = point_dir_of(point_rows(r)[0])
      else:
        sample = sample or {}
        rel = str(sample.get("file") or "stdout").strip()
        rel = re.sub(r"\{[^{}]*\}|[*?]|\[[^\]]*\]", "x", re.sub(r"\{point_dir\}/*", "", outputs.get(rel, rel))).replace("**/", "")  # (a file the pattern has)
        check_path(rel, "the file the sample is")
        d = Path(tmp)
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(str(sample.get("text") or ""))
        values, pdir = {}, ""
      metrics, problems = extract_metrics(stub, d, values, pdir)
      metrics = {f"{k} ({by_text(by)})" if by else k: m[k] for k, v in metrics.items() for by, m, _ in (by_rows({k: v}) if is_by(v) else [({}, {k: v}, {})])}
      files = sorted(str(f.relative_to(d)) for f in d.rglob("*") if f.is_file())
    return {"values": metrics, "problems": problems, "files": files[:200]}

  def profile_check(self, name, form, location=None, job=0) -> dict:
    """Whether the study's profiler is on each of its machines, in the environment a profiled run of it has there,
    as its job has it before the launch: the build's env.sh, then the run environment (the machine's, its
    environment's, the codes', the study's, the profiler's setup), in its uenv (#SBATCH --uenv, --view), on a login
    node. job: of the machines of that job script (0: the study's own). {tool, results: [{target, ok, path, version,
    text, uenv}]}."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      job = int(job or 0)
      if job > len(s.jobs):
        raise ValueError(f"no job script {job + 1}")
      js = s.job_study(job)
      if not js.profile:
        raise ValueError("choose a profiler first")
      pr, out, why = js.profile, [], {}
      runs, _ = self.runs_of(s)
      for run in runs:
        t = run["target"]
        if any(x["target"] == t for x in out) or s.job_of(t) != job:
          continue
        if run["problem"] or not run["instance"]:
          why.setdefault(t, run["problem"])
          continue
        wrap = None
        try:
          m = self.machine(t)
          rr = self.resolve_run(s, dict(run, id="new"), self.root(m, resolve=False) or m.root_expr, None)
          wrap = uenv_run(rr["sbatch"])
          body = "\n".join([rr["env_sh"], *rr["run_env"]])
          exe = shlex.quote(pr["exe"])
          text = m.sh(f"""d=$(mktemp -d) || exit 0
cat > "$d/check.sh" <<'{EOF}'
{body}
p=$(command -v {exe}) || {{ echo "shipyard-missing"; exit 0; }}
echo "shipyard-path=$p"
{exe} --version 2>&1 | head -4
{EOF}
{wrap + ' ' if wrap else ''}bash -l "$d/check.sh" 2>&1 | tail -8; rm -rf "$d"
""", timeout=180).decode("utf-8", "replace")
          lines = text.splitlines()
          at = next((k for k, line in enumerate(lines) if line.startswith("shipyard-path=")), None)
          out.append({"target": t, "ok": at is not None, "path": lines[at].split("=", 1)[1] if at is not None else None,
                      "version": next((x.strip() for x in lines[at + 1:] if x.strip()), "") if at is not None else "",
                      "text": "" if at is not None else text.replace("shipyard-missing", "").strip()[-400:], "uenv": wrap})
        except Exception as e:
          out.append({"target": t, "ok": False, "path": None, "version": "", "text": str(e), "uenv": wrap})
      for t, p in why.items():  # (a machine with no run to look in: why)
        if not any(x["target"] == t for x in out):
          out.append({"target": t, "ok": False, "path": None, "version": "", "uenv": None,
                      "text": f"no run of it to look in: {p}" if p else "no run on it"})
    return {"tool": pr["exe"], "results": out}

  def test_study_script(self, name, form, location=None, pick=None) -> dict:
    """sbatch --test-only of a run's job array on its machine: whether Slurm accepts the options (and when it would
    start). Nothing runs: the script goes to a temporary directory there, which is removed again."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      run, rr, a, _, _ = self.preview_run(s, pick)
      if rr["launcher"] != "slurm":
        return {"ok": None, "text": f"{run['target']} runs without Slurm (the shell launcher): nothing to test"}
      m = self.machine(run["target"])
      script = job_script(s, a)
    out = m.sh(f"""d=$(mktemp -d) || exit 0
cat > "$d/job.sh" <<'{EOF}'
{script}
{EOF}
cd "$d" && sbatch --test-only job.sh 2>&1; echo "shipyard-rc=$?"
rm -rf "$d"
""", timeout=90).decode("utf-8", "replace")
    m_rc = re.search(r"shipyard-rc=(\d+)", out)
    text = re.sub(r"shipyard-rc=\d+\s*", "", out).strip()
    ok = bool(m_rc) and m_rc[1] == "0"
    when = re.search(r"to start at (\S+)", text)
    return {"ok": ok, "target": run["target"], "raw": text,
            "text": (f"Slurm accepts it; it would start at {when[1].replace('T', ' ')}" if ok and when else
                     "Slurm accepts it" if ok else f"Slurm rejects it: {text[:500] or 'no answer'}")}
