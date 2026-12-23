"""Preview of the form of a study of data points (../../docs/plan/40-data-points.md §5): one attempt of a data point as it
would be, before the form is saved: its step.sh (the environment, setup and step script of its machine, filled in), its
input files and shipyard.env.sh, and the job it would be in (shipyard's job script; a Run puts the other data points
of its shape into the same job)."""

from __future__ import annotations
from typing import TYPE_CHECKING

from ..studies import RUN_SCRIPT, runs_dropped
from ..studies.values import time_hours
from .jobscript import STEP_SCRIPT, attempt_files, job_text, step_label
from .pack import hms, shape_options, step_limit
from .resolve import computed_shown

if TYPE_CHECKING:
  from ..studies import Study


class PointPreviews:
  """Yard: an attempt of a study of data points previewed."""

  def points_preview(self, s: Study, pick: dict | None, old: dict) -> dict:
    """{runs: the data points (brief: target, slug, step, code, values, problem; as the run preview's), problems, pick,
    script (its step.sh), job_script, files, sbatch, launcher, run_dir, res, node_hours, placeholders, warnings, points}
    (error: no data point to show)."""
    pts, problems = self.data_points(s)
    out = {"points": True, "problems": problems,
           "runs": [{"target": p["target"], "slug": p["slug"], "rep": 1, "step": p["step"], "code": p["code"], "values": p["values"],
                     "problem": p["problem"] or (f"never run: {p['never']}" if p["never"] else None),
                     **({"computed": computed_shown(s, p["values"])} if s.computed and not p["problem"] else {})} for p in pts]}
    pick = pick or {}
    p = next((p for p in pts if p["target"] == pick.get("target") and p["slug"] == pick.get("slug") and not p["problem"]), None)
    p = p or next((p for p in pts if not p["problem"] and not p["never"]), None) or next((p for p in pts if not p["problem"]), None)
    if p is None:
      out["error"] = (f"{pts[0]['target']} {pts[0]['slug']}: {pts[0]['problem']}" if pts else "no data points: choose machines")
      return out
    m = self.machine(p["target"])
    root = self.root(m, resolve=False) or m.root_expr
    warm = bool(s.warmup)
    try:
      rr = self.resolve_point(s, p, root, None, "N", 1, None, explain=True, warm=warm)
    except ValueError as e:
      out["error"] = f"{p['target']} {p['slug']}: {e}"
      return out
    st = s.step_for(p["step"], p["target"])
    own = step_limit(st, warm)  # (its first attempt: a warm-up, if the study has them)
    limit = (time_hours(own) or 0) * 3600
    env_sh = f"{root}/snapshots/b…/env.sh"
    files = attempt_files(s.name, "N", p, 1, rr, env_sh)
    jobdir = f"{root}/studies/{s.name}/jobs/jN"
    job = {"id": "N", "target": p["target"], "jobdir": jobdir, "sbatch": list(shape_options(rr["sbatch"])), "time": hms(limit) if limit else s.target_settings(p["target"])["job_time"] or None, "ntasks": None,
           "cores": s.target_settings(p["target"])["core_dumps"]}
    task = [{"id": "N", "dir": rr["run_dir"], "limit": limit, "after": None,
             "label": step_label({**p, "code": p["code"] if s.multi else None}, "N", 1, warm, s.warmup, False)}]
    out["pick"] = {"target": p["target"], "slug": p["slug"], "rep": 1, "code": p["code"], "step": p["step"]}
    out["script"] = files.pop(STEP_SCRIPT)
    out["files"] = {k: v for k, v in files.items() if k != RUN_SCRIPT}
    out["job_script"] = job_text(s.name, job, [task], rr["launcher"])
    out.update({k: rr[k] for k in ("sbatch", "dropped", "launcher", "run_dir", "run_env")})
    out["res"] = {**rr["res"], "time": own}
    out["node_hours"] = s.node_hours({**rr["res"], "time": own})
    out["placeholders"] = self.preview_placeholders(s, rr)
    if rr.get("explain"):  # (how its step.sh comes about: the options, the environment, the setup and step script, each placeholder's value and where it is from)
      ex = rr["explain"]
      at = next((i for i, x in enumerate(ex["script"]) if x.get("ph") == "env"), 0)  # (step.sh from its {env} on: the #SBATCH lines are the job's)
      out["job"] = {**ex, "script": ex["script"][at:], "own": [], "ntasks": 1, "jobdir": jobdir, "env_sh": env_sh, "run_dir": rr["run_dir"],
                    "study": s.name, "task": "", "files": sorted(out["files"]), "points": True}
    warns = [f"step {x['name']}: {w}" for x in s.steps for w in x["warnings"]]
    out["warnings"] = list(dict.fromkeys(runs_dropped(old) + warns + s.profile_notes()))  # (profiled: its times include the profiler's overhead)
    return out
