"""The plan of a Run (../../docs/plan/40-data-points.md §3): the repeats chosen, as jobs. Per shape (a target with one
set of filled sbatch options, --time not of it) its data points in chunks that fit the longest job (job_time): each chunk a
first job (the warm-ups of its data points, each followed by its r1 if it exited 0; data points whose warm-up is collected:
their r1 alone) and a Slurm array of the other repeats (task k: one repeat of each data point), after the first job
(afterany) when that has warm-ups. A warm-up under way in another job is waited for (afterany on that job): its data
points' repeats all go in an array of their own. Left out, and why: never run, collected, under way, a problem.

Rules (tests/unit/test_pack.py): no repeat runs before its warm-up exited 0 (in the same job after it, or in an array after
that job, each step checking its exit first); never two slots of a data point in one job but its warm-ups and r1; one shape
per job; a job's expected time at most job_time (a data point longer alone: a chunk of its own, said)."""

from __future__ import annotations
import copy
import math
from collections import defaultdict
from typing import TYPE_CHECKING

from ..names import base_of
from ..studies.values import time_hours
from ..studies.steps import step_limit
from .helpers import cells_of, on_target
from .repeats import TO_COLLECT

if TYPE_CHECKING:
  from ..studies import Study

GROWTH = 1.5  # an attempt's expected time: its data point's last measured × this (else its step's limit)
NOT_SHAPE = ("--time", "-t", "--job-name", "-J", "--output", "-o", "--error", "-e", "--array", "-a", "--dependency", "-d")


def shape_options(sbatch) -> tuple:
  """A job's options as its shape has them: not its time, name, output, array, dependency (shipyard's, per job)."""
  return tuple(o for o in sbatch if o.split("=", 1)[0].split()[0] not in NOT_SHAPE)


def step_study(s: Study, p: dict) -> Study:
  """The study as an attempt of data point p sees it: its job script the environment ({env}), the setup and the step
  script of p's machine (the study's sbatch options as its #SBATCH lines), tasks and profiler its machine's, input files
  of its step (and code)."""
  sv = s.view(p["code"]) if s.multi else s
  x = copy.copy(sv)
  st, ts = s.step_for(p["step"], p["target"]), s.target_settings(p["target"])
  setup = ts["setup"].rstrip("\n") + "\n" if ts["setup"].strip() else ""
  x.script_text = x.script_raw = ("#!/bin/bash\n" + "".join(f"#SBATCH {o}\n" for o in ts["sbatch"]) + "{env}\n" + setup
                                  + st["text"] + ("" if st["text"].endswith("\n") else "\n"))
  x.tasks, x.profile = st["tasks"] or ts["tasks"], ts["profile"]
  x.files = [f for f in sv.files if f.get("step") in (None, p["step"])]
  return x


def hms(seconds) -> str:
  """Slurm's time of seconds, rounded up to the minute: HH:MM:00 (D-HH:MM:00 past a day)."""
  m = max(1, math.ceil((seconds or 0) / 60))
  d, m = divmod(m, 24 * 60)
  return f"{d}-{m // 60:02d}:{m % 60:02d}:00" if d else f"{m // 60:02d}:{m % 60:02d}:00"


def job_time_text(seconds) -> str:
  """A job's --time as the plan says it (0: none, the machine's)."""
  return hms(seconds) if seconds else "the machine's"


def brief_time(seconds) -> str:
  """~1h40, ~50m, ~2m: as the plan says it."""
  m = max(1, math.ceil((seconds or 0) / 60))
  return f"~{m // 60}h{m % 60:02d}" if m >= 60 else f"~{m}m"


def est(x) -> float:
  """A step's time as the plan estimates it: its data point's last measured there, else its step's limit (none of its
  own: as expected, the job's)."""
  return (x["limit"] or x["exp"] or 0) if x.get("measured") is None else x["measured"]


def chunked(units: list[dict], limit: float | None) -> list[list[dict]]:
  """Data points (each {first: s, task: s}: its part of the first job, of each array task) in chunks, in order: each
  chunk's first job and each of its array tasks at most limit (None: one chunk); one longer alone: a chunk of its own."""
  out, first, task = [], 0.0, 0.0
  for u in units:
    if out and limit and (first + u["first"] > limit or task + u["task"] > limit):
      out.append([])
      first = task = 0.0
    if not out:
      out.append([])
    out[-1].append(u)
    first, task = first + u["first"], task + u["task"]
  return out


def time_limit_of(s: Study, given) -> str | None:
  """The time limit of each job of this Run as given (one of every machine: each job and array task gets it as its --time;
  empty: None, the study's longest job of each machine). Not a time: ValueError."""
  given = str(given or "").strip()
  if not given:
    return None
  try:
    if not time_hours(given):
      raise ValueError
  except (ValueError, TypeError):
    raise ValueError(f"{s.name}: time limit {given!r} is not a time (e.g. 4:00:00, 1-00:00:00)") from None
  return given


def limits_said(study: dict) -> str:
  """The study's longest job of the machines of a plan ({target: job_time | None}), said once: one, or of each."""
  vals = set(study.values())
  if len(vals) <= 1:
    return next(iter(vals), None) or "no limit"
  return ", ".join(f"{t} {v or 'no limit'}" for t, v in sorted(study.items()))


def left_why(x) -> str:
  """Why a repeat is left out of a Run not asked for it."""
  if x["state"] == "never run":
    return f"never run ({x['why']})" if x["why"] else "never run"
  return {"collected": "collected already", "files missing": "collected already (files missing: Fetch)",
          "outdated": "outdated (Rerun… runs it again)"}.get(x["state"], x["state"])


class Packing:
  """Yard: the plan of a Run."""

  def resolve_point(self, s: Study, p: dict, root: str, snap=None, aid=None, rep=1, build=None, explain=False, warm=False) -> dict:
    """How an attempt of data point p runs (resolve_run of step_study): its directory, environment, options, files, the
    step script filled ({launcher} with its step's name sy<ID> and limit, a warm-up's its own); explain: how its step.sh comes
    about (the preview's)."""
    st = s.step_for(p["step"], p["target"])
    run = {"id": aid, "target": p["target"], "instance": p["instance"], "rep": rep, "build": build, "code": p["code"],
           "point": {"slug": p["slug"], "values": p["values"], "subs": None},
           "step_name": f"sy{aid if aid is not None else 0}", "step_time": step_limit(st, warm)}
    return self.resolve_run(step_study(s, p), run, root, snap, explain=explain)

  def measured(self, s: Study) -> dict:
    """{(target, key): seconds} the last attempt of each data point that completed took; {(target, key, warm)}: of its
    warm-ups, of its repeats."""
    out = {}
    for r in self.q("SELECT target, pkey, warm, elapsed FROM attempts WHERE study=? AND state='completed' AND elapsed > 0 ORDER BY id", (s.name,)):
      out[(r["target"], r["pkey"])] = out[(r["target"], r["pkey"], bool(r["warm"]))] = r["elapsed"]
    return out

  def collect_plan(self, name, chosen=None, only_next=False, on=None, points=None, states=None, values=None, attempts=None, job_time=None, up_to=None) -> dict:
    """What Run… of these repeats would do (submits nothing). chosen: [(target, key, rep)] (default: those of the
    states, TO_COLLECT, of the data points named: points (slugs), on (targets or machines), values ({name: [values]}); a
    rep beyond a data point's slots: a slot more, N more…);
    attempts: [ids]: the repeats of these attempts (a collected one: again, a Rerun); only_next: of each data point the
    first one (a warm-up first); up_to: of each data point its first up_to repeats only (warm-ups included, as the study's
    repeats count them: 1 … repeats); job_time: the time limit of each job of this Run (time_limit_of: every job its --time,
    filled up to it; none: the study's longest job of each machine, each job its steps' sum). {name, shapes: [{target, sbatch, nodes, points, chunks: [{first: {steps, time} | None,
    array: {tasks: [[steps]], time} | None, after: the job waited for (its warm-ups under way; -ID: an attempt of no job) | None, warm: whether the array waits for
    the first job}]}] (a job, an array: also its limit (s: its --time, each task's), hours_max (its node-hours at most: the
    --time × nodes), hours (about: each step as measured before, else its limit)), repeats, warmups, jobs (single + the
    arrays' tasks), single, arrays, per_job ([fewest, most] steps of a job), longest (s), steps, measured (of them),
    node_hours (about), node_hours_max, left: {why: n}, builds: [cells to build], problems, long:
    [data points longer alone than a job may take: left out], time_limit: {given: this Run's (None: the study's), study:
    {target: its longest job}, need: (s) the time limit leaving none out, fewest: (s) the one from which there are fewest
    jobs}}. A data point's warm-ups and r1 longer than a job together, each not: its r1 in the array after them. A step: {target, key, slug, rep, warm, exp (s), limit (s), point,
    replaces (a Rerun: the attempt it replaces), measured (s: its data point's last there, at most limit; None)}."""
    s = self.study(name)
    if not s.data_points:
      raise ValueError(f"{name}: not a study of data points (Run… and Try… submit its runs; shipyard study convert {name} makes it one)")
    given = time_limit_of(s, job_time)
    if up_to is not None and (not isinstance(up_to, int) or isinstance(up_to, bool) or not 1 <= up_to <= s.repeats):
      raise ValueError(f"{name}: up to {up_to!r} repeats: 1 to the study's repeats ({s.repeats}, warm-ups included)")
    pts, problems = self.data_points(s)
    if unknown := sorted(set(points or ()) - {p["slug"] for p in pts}):
      raise ValueError(f"{name}: no data point {', '.join(unknown)} (shipyard study points {name} names them)")
    rs = self.repeat_states(s, points=pts)
    states = set(states or TO_COLLECT)
    want = {(t, k, int(r)) for t, k, r in chosen} if chosen is not None else None
    if attempts:
      ids = {int(a) for a in attempts}
      found = set()
      for k, o in rs["points"].items():
        for x in o["slots"]:
          if ids & set(x["attempts"]):
            want = (want or set()) | {(*k, x["rep"])}
            found |= ids & set(x["attempts"])
      if ids - found:
        raise ValueError(f"{name}: no attempt {', '.join(f'#{i}' for i in sorted(ids - found))} of a data point of the study")
    beyond = defaultdict(list)
    for t, k, r in sorted(want or ()):
      if (t, k) in rs["points"] and r > len(rs["points"][(t, k)]["slots"]):
        beyond[(t, k)].append(r)
    left = defaultdict(int)
    measured, memo, roots = self.measured(s), {}, {}
    groups, resolved, builds = defaultdict(list), {}, {}
    for (t, key), o in rs["points"].items():
      p = o["point"]
      if not on_target(t, on) or (points and p["slug"] not in points):
        continue
      if values and any(str(p["values"].get(n)) not in {str(v) for v in vs} for n, vs in values.items()):
        continue
      slots, take = o["slots"] + [{"rep": r, "warm": False, "state": "to do", "attempt": None, "newest": None, "why": None, "attempts": []}
                                  for r in beyond.get((t, key), ())], []  # (N more…: slots beyond those there are)
      for x in slots:
        explicit = want is not None
        if explicit and (t, key, x["rep"]) not in want:
          continue
        if x["state"] in ("queued", "running") or (x["why"] or "").endswith("(a rerun)"):
          left["under way"] += 1
        elif not explicit and x["state"] not in states:
          left[left_why(x)] += 1
        elif x["state"] == "never run" and not explicit:
          left[left_why(x)] += 1
        elif up_to and x["rep"] > up_to:
          left[f"past the first {up_to} of its data point (up to {up_to})"] += 1
        else:
          take.append(x)
      if take and p["problem"]:
        left[f"a problem: {p['problem']}"] += len(take)
        continue
      if not take:
        continue
      warm = [x for x in slots if x["warm"]]
      reps = [x for x in take if not x["warm"]]
      after, wait_job, run_warm = None, None, [x for x in take if x["warm"]]
      if reps and warm:
        done = any(x["state"] in ("collected", "files missing") for x in warm if x not in run_warm)
        way = next((x for x in warm if x["state"] in ("queued", "running") and x["newest"]), None)
        if run_warm or done:
          pass
        elif way:
          after = way["newest"]
          wait_job = self.one("SELECT job FROM attempts WHERE id=?", (after,))["job"]
        else:  # (its warm-ups first: those not collected)
          run_warm = [x for x in warm if x["state"] not in ("collected", "files missing")]
      if only_next:
        run_warm, reps = (run_warm[:1], []) if run_warm else ([], reps[:1])
        if not run_warm and not reps:
          continue
      if t not in roots:
        m = self.machine(t)
        roots[t] = self.root(m, resolve=False) or m.root_expr
      try:
        rr = resolved[(t, key)] = self.resolve_point(s, p, roots[t])
      except ValueError as e:
        left[f"a problem: {e}"] += len(run_warm) + len(reps)
        continue
      for c in cells_of(p["code"], t, p["instance"]):
        if c not in builds:
          try:
            builds[c] = self.cell(*c, memo)["state"]
          except Exception as e:
            builds[c] = "error"
            problems.append(f"{c[0]}@{c[1]}:{c[2]}: {e}")
      st, job_s, kinds = s.step_for(p["step"], t), (time_hours(given or s.target_settings(t)["job_time"]) or 0) * 3600, {}
      for warm in (True, False):  # (a warm-up: its limit, as it took before; else a repeat's, as one took; a repeat likewise)
        limit = (time_hours(step_limit(st, warm)) or 0) * 3600  # (0: none of its own, 00:00:00)
        upto = limit or job_s  # (none of its own: at most a job's)
        got = measured.get((t, key, warm), measured.get((t, key)))
        exp = upto if got is None else min(upto, got * GROWTH) if upto else got * GROWTH  # (0: not known, no limit at all)
        kinds[warm] = (limit, got, exp)

      def step(x):
        limit, got, exp = kinds[bool(x["warm"])]
        return {"target": t, "key": key, "slug": p["slug"], "rep": x["rep"], "warm": x["warm"], "exp": exp, "limit": limit,
                "measured": None if got is None else min(limit, got) if limit else got, "open": not exp,
                "point": p, "replaces": x["attempt"] if x["attempt"] is not None else None, "wait": after}
      first = [step(x) for x in run_warm] + ([step(reps[0])] if reps and after is None else [])
      rest = [step(x) for x in (reps[1:] if after is None else reps)]
      shape = (t, shape_options(rr["sbatch"]))
      groups[(*shape, (wait_job or -after) if after else None)].append({"point": p, "first": first, "rest": rest, "rr": rr})
    out_shapes, n_jobs, hours, most, long = [], 0, 0.0, 0.0, []
    tl = {"given": given, "study": {t: s.target_settings(t)["job_time"] for t in sorted({g[0] for g in groups})}, "need": 0, "fewest": 0}
    for (t, sbatch, after), units in groups.items():
      used = given or s.target_settings(t)["job_time"]
      jt = time_hours(used) * 3600 if used else None
      mins = lambda x: max(1, math.ceil(x / 60)) * 60  # noqa: E731  (a job's --time: as submit gives it, hms)
      cap = (lambda x: mins(jt)) if given else (lambda x: mins(min(x, jt) if jt else x))  # noqa: E731  (given: each job that)
      tl["fewest"] = max(tl["fewest"], sum(sum(x["exp"] for x in u["first"]) for u in units), sum(max([x["exp"] for x in u["rest"]] or [0]) for u in units))
      kept = []
      for u in units:
        need = max([sum(x["exp"] for x in u["first"] if x["warm"]), *(x["exp"] for x in u["first"] + u["rest"] if not x["warm"])])
        tl["need"] = max(tl["need"], need)
        if jt and need > jt:  # (it would run out of time: left out, said)
          left[f"longer alone than a job may take ({used})"] += len(u["first"]) + len(u["rest"])
          long.append(f"{u['point']['slug']} on {t}: {brief_time(need)} alone, longer than {'the time limit' if given else 'job_time'} ({used})")
          continue
        if jt and sum(x["exp"] for x in u["first"]) > jt and u["first"] and not u["first"][-1]["warm"]:
          u["rest"].insert(0, u["first"].pop())  # (its warm-ups and r1 too long together: r1 in the array after them)
        u["first_s"] = sum(x["exp"] for x in u["first"])
        u["task_s"] = max([x["exp"] for x in u["rest"]] or [0])
        kept.append(u)
      units = kept
      if not units:
        continue
      nodes = units[0]["rr"]["res"].get("nodes")
      try:
        nodes = int(nodes)
      except (TypeError, ValueError):
        nodes = 1
      chunks = []
      for ch in chunked([{"first": u["first_s"], "task": u["task_s"], "u": u} for u in units], jt):
        us = [c["u"] for c in ch]
        first = [x for u in us for x in u["first"]]
        n_tasks = max(len(u["rest"]) for u in us)
        tasks = [[u["rest"][k] for u in us if k < len(u["rest"])] for k in range(n_tasks)]
        fj = {"steps": first, "time": sum(x["exp"] for x in first)} if first else None
        arr = {"tasks": tasks, "time": max(sum(x["exp"] for x in tk) for tk in tasks)} if tasks else None
        for j, of in ((fj, [first]), (arr, tasks)):  # (its --time (each task's), node-hours: at most (the --time), about (each step as measured, else its limit))
          if j:
            j["limit"] = 0 if not jt and any(x["open"] for tk in of for x in tk) else cap(j["time"])  # (0: no --time, the machine's: a step of no limit, not measured)
            j["hours_max"] = nodes * j["limit"] * len(of) / 3600
            j["hours"] = nodes * sum(min(j["limit"], sum(est(x) for x in tk)) for tk in of) / 3600
        chunks.append({"first": fj, "array": arr, "after": after, "warm": bool(fj and any(x["warm"] for x in first))})
        n_jobs += bool(fj) + len(tasks)
        hours += sum(j["hours"] for j in (fj, arr) if j)
        most += sum(j["hours_max"] for j in (fj, arr) if j)
      out_shapes.append({"target": t, "sbatch": list(sbatch), "nodes": nodes, "points": len(units), "chunks": chunks, "after": after})
    steps = [x for sh in out_shapes for ch in sh["chunks"] for x in (ch["first"]["steps"] if ch["first"] else []) + [y for tk in (ch["array"]["tasks"] if ch["array"] else []) for y in tk]]
    per = [len(j) for sh in out_shapes for ch in sh["chunks"] for j in ([ch["first"]["steps"]] if ch["first"] else []) + (ch["array"]["tasks"] if ch["array"] else [])]
    return {"name": s.name, "shapes": out_shapes, "repeats": sum(not x["warm"] for x in steps), "warmups": sum(bool(x["warm"]) for x in steps),
            "points": len({(x["target"], x["key"]) for x in steps}), "machines": sorted({base_of(x["target"]) for x in steps}),
            "jobs": n_jobs, "single": sum(bool(ch["first"]) for sh in out_shapes for ch in sh["chunks"]),
            "arrays": sum(bool(ch["array"]) for sh in out_shapes for ch in sh["chunks"]), "per_job": [min(per), max(per)] if per else [0, 0],
            "longest": max([j["limit"] for sh in out_shapes for ch in sh["chunks"] for j in (ch["first"], ch["array"]) if j] or [0]),
            "measured": sum(x["measured"] is not None for x in steps), "steps": len(steps),
            "node_hours": hours, "node_hours_max": most, "left": dict(left), "long": long, "problems": problems,
            "time_limit": tl,
            "builds": [{"code": c, "target": t, "variant": v, "state": st} for (c, t, v), st in builds.items() if st != "up to date"]}


def plan_text(p: dict, title=lambda kind, x: x) -> list[str]:
  """The plan as §3 shows it, a line each: what it runs, its jobs, their node-hours; per machine (shape) its jobs."""
  pl = lambda n, w, ws=None: f"{n:,} {w if n == 1 else ws or w + 's'}"  # noqa: E731
  n = p["repeats"] + p["warmups"]
  if not n:
    out = [f"Run: nothing to run of {p['name']}"]
  else:
    lo, hi = p["per_job"]
    out = [f"Run {pl(n, 'repeat')} of {pl(p['points'], 'data point')} on {pl(len(p['machines']), 'machine')}: {pl(p['warmups'], 'warm-up')}, "
           f"{pl(p['repeats'], 'repeat')}" + (f"; {pl(len(p['builds']), 'build')} first" if p["builds"] else ""),
           f"{pl(p['jobs'], 'job')}: {pl(p['single'], 'single job')} and {pl(p['arrays'], 'array')}" + (f" ({pl(p['jobs'] - p['single'], 'task')} in all)" if p["arrays"] else "") + "; "
           f"{lo if lo == hi else f'{lo}–{hi}'} step{'s' if hi != 1 else ''} each; the longest --time {hms(p['longest'])}",
           f"node-hours: at most {p['node_hours_max']:.1f} (each job's --time × its nodes), about {p['node_hours']:.1f} "
           f"({p['measured']:,} of {pl(p['steps'], 'step')} as measured before, the others at their step's time limit)"]
  tl = p.get("time_limit") or {}
  if tl.get("given"):
    out.append(f"time limit of each job: {tl['given']} for this Run (the study's longest job: {limits_said(tl['study'])})")
  for sh in p["shapes"]:
    opts = " ".join(sh["sbatch"])
    out.append(f"{title('targets', sh['target'])} · {opts or '(no options)'} ({pl(sh['nodes'], 'node')}): "
               f"{pl(sh['points'], 'data point')}" + (f", after job j{sh['after']} (its warm-ups under way)" if (sh["after"] or 0) > 0 else f", after attempt #{-sh['after']} (a warm-up under way)" if sh["after"] else ""))
    for ch in sh["chunks"]:
      if ch["first"]:
        f = ch["first"]
        what = "warm-up + r1" if any(x["warm"] for x in f["steps"]) and any(not x["warm"] for x in f["steps"]) else "warm-up" if all(x["warm"] for x in f["steps"]) else "r1"
        out.append(f"  job          {what:<14} {pl(len(f['steps']), 'step'):<9} --time {job_time_text(f['limit'])}       "
                   f"node-hours ≤ {f['hours_max']:.1f}, ~{f['hours']:.1f}")
      if ch["array"]:
        a = ch["array"]
        k, lens = len(a["tasks"]), [len(tk) for tk in a["tasks"]]
        steps = f"{min(lens)}–{max(lens)} steps" if min(lens) != max(lens) else pl(lens[0], "step")
        out.append(f"  {'array of ' + str(k):<12} {'a repeat each':<14} {steps:<9} --time {job_time_text(a['limit'])} each  "
                   f"node-hours ≤ {a['hours_max']:.1f}, ~{a['hours']:.1f}" + (", after the job above" if ch["warm"] else ""))
  if p["left"]:
    out.append("left out: " + " · ".join(f"{n} {why}" for why, n in sorted(p["left"].items(), key=lambda x: -x[1])))
  for b in p["builds"]:
    out.append(f"build: {b['code']}@{b['target']}:{b['variant']} ({b['state']})")
  for x in p["long"]:
    out.append(f"left out, longer than a job: {x}")
  for x in p["problems"]:
    out.append(f"problem: {x}")
  return out
