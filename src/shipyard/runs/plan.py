"""The plan of a study: its runs by state, what is current, trials, counts, waits."""

from __future__ import annotations
import json
import re
from collections import defaultdict
from typing import TYPE_CHECKING

from ..common import ACTIVE, log
from ..names import base_of
from ..params import recipe_id, split_instance, value_text
from ..render import recipe_text
from ..studies import (TRIAL, KEPT, column_units, col_of, split_names, build_id, env_levels, multi_inst, point_rows,
                       failure_reason, derive_values, row_env, FAILED, FINAL, is_warm)
from .helpers import UNDER_WAY, cells_of, code_of

if TYPE_CHECKING:
  from ..studies import Study


class Planning:
  """Yard: the plan of a study."""

  @staticmethod
  def narrow_run(s: Study, run, subs) -> tuple[str | None, str | None]:
    """The instance of a run of a run group (runs_of_group) with only these of its points (subs: a run that adds
    some of its points, e.g. a code's): the builds of those points, and the problem if the job script needs one of
    the others outside its # shipyard: for block. (instance, problem); a run of one build: its instance."""
    if not run.get("insts") or subs is None:
      return run["instance"], None
    base = s.base or s
    have = {base.build_of(x["values"]) for x in subs}
    mine = [(c, i) for c, i in run["insts"] if (c, split_instance(i)[0]) in have] or run["insts"]
    left = [c for c in run.get("outside") or [] if c not in {x for x, _ in mine}]
    problem = (f"a run of {', '.join(dict.fromkeys(c for c, _ in mine))} only, but the job script uses the placeholders of "
               f"{', '.join(left)} outside a # shipyard: for {left[0]} block (put them in one)") if left else None
    return multi_inst(mine) + ("|" if len(mine) == 1 else ""), problem and s.for_target(run["target"]).job_said(problem)

  COUNTED = (*UNDER_WAY, "completed")  # (a run that counts for its point: under way, or completed and current)

  def real_plan(self, s: Study, runs: list, rows: list, mode="fill", pick=None, fps=None, batch=None) -> tuple[list, list]:
    """A study's real runs, kept as they ran (a run again: the next repeat of its point), and those that would go
    in: (entries, gone). entries: of each run of the plan (runs_of), a run per row of runs it has (row: it; rep, warm,
    outdated: why it is not as it would run now; subs_gone: its points the study no longer has) and the new ones
    (row None) mode asks for: fill (Run): each point (of a run of several: each of its points) up to the study's
    repeats but its warm-up ones of current runs (under way, or completed and not outdated; warm-up runs do not
    count), a batch with the points short of them, the study's warm-up runs first; again: a batch of every point
    (batch: {runs: those that count, warmup}, default the study's); None: none. pick: {(target, slug, rep)}: those
    runs again (each one run, of its points the study has; a warm-up run again one too). gone: the
    rows of runs the study no longer has (a point, machine or run group)."""
    fps = {} if fps is None else fps
    slots, by, gone, out = {}, defaultdict(list), [], []
    for run in runs:
      slots.setdefault((run["target"], run["point"]["key"]), run)
    for r in rows:
      (by[(r["target"], r["pkey"])] if (r["target"], r["pkey"]) in slots else gone).append(r)
    target = s.repeats - s.warmup  # (the runs of a point that count: its repeats but the warm-up ones)
    warmup = int((batch or {}).get("warmup", s.warmup) or 0)
    reps = int((batch or {}).get("runs") or target)
    for k, run in slots.items():
      p, planned = run["point"], run["point"].get("subs")
      have, start = sorted(by.get(k, []), key=lambda r: r["rep"]), len(out)

      def entry(rep, subs, warm, row=None):
        inst, problem = self.narrow_run(s, run, subs) if planned is not None else (run["instance"], None)
        return dict(run, rep=rep, warm=warm, row=row, instance=None if run["problem"] or problem else inst, group_inst=run["instance"],
                    problem=run["problem"] or problem, point=dict(p, subs=subs) if planned is not None else p)
      counts, mine = defaultdict(int), {}
      for r in have:
        subs = None
        if planned is not None:  # (its points: those of the plan; one the study no longer has as it ran)
          now = {x["slug"]: x for x in planned}
          subs = [now.get(x["slug"]) or {"values": x["values"], "slug": x["slug"], "key": None} for x in json.loads(r["points"] or "null") or []]
        e = entry(r["rep"], subs, is_warm(r), r)
        e["outdated"] = [] if r["state"] in ("waiting", "submitting") else self.run_outdated(s, r, e["instance"] or run["instance"], None, fps)
        e["subs_gone"] = [x["slug"] for x in subs or [] if x["key"] is None]
        if not e["warm"] and (r["state"] in UNDER_WAY or r["state"] == "completed" and not e["outdated"]):
          for x in subs if subs is not None else [{"slug": "", "key": ""}]:
            if x["key"] is not None:
              counts[x["slug"]] += 1
        mine[r["rep"]] = subs
        out.append(e)
      nxt = max([r["rep"] for r in have], default=0) + 1
      for r in have:  # (a run again: one, of its points the study has)
        if pick and (r["target"], r["slug"], r["rep"]) in pick:
          subs = [x for x in mine[r["rep"]] if x["key"] is not None] if planned is not None else None
          if subs != []:
            out.append(entry(nxt, subs, is_warm(r)))
            nxt += 1
      slugs = [x["slug"] for x in planned] if planned is not None else [""]
      tally = {x: counts[x] for x in slugs}  # (of each point: its runs that count now; a run of one point: "")
      for e in out[start:]:
        e["have"] = tally
      if mode == "fill":
        need = {x: max(0, target - counts[x]) for x in slugs}
      elif mode == "again":
        need = dict.fromkeys(slugs, reps)
      else:
        continue
      top = max(need.values(), default=0)
      for i in range(warmup + top if top else 0):  # (the batch: its warm-up runs, then the runs each point is short of)
        warm = i < warmup
        subs = [x for x in planned if need[x["slug"]] >= (1 if warm else i - warmup + 1)] if planned is not None else None
        out.append(dict(entry(nxt, subs, warm), have=tally))
        nxt += 1
    return out, gone

  def run_currency(self, s: Study) -> dict | None:
    """Which of the study's kept runs are current (as they would run now): {row id: {outdated: why not (gone: a point,
    machine or run group the study no longer has), subs: the slugs of its points the study has (a run of several)}};
    None: a trial (its runs are as they were tried: all of them)."""
    if s.trial:
      return None
    runs, _ = self.runs_of(s)
    rows = self.q("SELECT * FROM runs WHERE study=?", (s.key,))
    entries, gone = self.real_plan(s, runs, rows, None)
    out = {}
    for e in entries:
      if e["row"] is not None:
        subs = e["point"].get("subs")
        out[e["row"]["id"]] = {"outdated": e["outdated"], "subs": None if subs is None else {x["slug"] for x in subs if x["key"] is not None}}
    for r in gone:
      out[r["id"]] = {"outdated": [f"no longer in the study: {self.gone_why(s, r, runs)}"], "subs": None}
    return out

  def trial_states(self, s: Study, plan: list) -> dict:
    """Per target: how its trial runs went, as the study is now: {target: {state (ok, outdated, failed, no values,
    under way, none), text, runs}}. plan: the runs of the study (runs_of; or of its trial: the points tried)."""
    out, fps = {}, {}
    runs = {(r["target"], r["point"]["slug"]): r for r in plan}
    rows = self.q("SELECT * FROM runs WHERE study=? ORDER BY id", (s.name + TRIAL,))
    for t in dict.fromkeys(t for c in s.codes for ts in s.targets_of[c].values() for t in ts):
      rs = [r for r in rows if r["target"] == t]
      if not rs:
        out[t] = {"state": "none", "text": "not tried", "runs": 0}
        continue
      busy = [r for r in rs if r["state"] in UNDER_WAY]
      done = [r for r in rs if r["state"] == "completed"]
      bad = [r for r in rs if r["state"] in FAILED]
      cur, old = [], {}
      for r in done:
        run = runs.get((t, r["slug"]))
        inst = self.narrow_run(s, run, json.loads(r["points"] or "null"))[0] if run else None  # (a trial of some of its points: their builds)
        why = self.run_outdated(s, r, inst, None, fps)
        if why:
          old[r["id"]] = why
        else:
          cur.append(r)
      good = [r for r in cur if not s.extract or any(json.loads(x["metrics"] or "{}") and not json.loads(x["problems"] or "[]") for x in point_rows(r))]
      if good:
        e = {"state": "ok", "text": f"{len(good)} trial run{'s' if len(good) > 1 else ''} completed with the study as it is now"
                                    + (", its values found" if s.extract else " (no values to take yet: Post-process)")}
      elif cur:
        p = [q for x in point_rows(cur[-1]) for q in json.loads(x["problems"] or "[]")]
        e = {"state": "no values", "text": "completed as the study is now, but " + ("; ".join(p) if p else "no values taken")}
      elif old:
        e = {"state": "outdated", "text": "completed, but the study changed since: " + "; ".join(dict.fromkeys(w for ws in old.values() for w in ws))}
      elif busy:
        e = {"state": "under way", "text": f"{len(busy)} trial run{'s' if len(busy) > 1 else ''} under way"}
      else:
        e = {"state": "failed", "text": "failed: " + (bad[-1]["error"] or bad[-1]["state"])}
      if busy and e["state"] != "under way":
        e["text"] += f" ({len(busy)} more under way)"
      out[t] = {**e, "runs": len(rs)}
    return out

  @staticmethod
  def gone_why(s: Study, row, runs) -> str:
    """Why a run kept is not one of the study's now: its machine, its run group, a value (no longer varied, or not
    one of its values), its repeat."""
    why = []
    if row["target"] not in {r["target"] for r in runs}:
      why.append(f"{row['target']} is not one of its machines now")
    inst = str(row["variant"] or "")
    group = "|" in inst
    if group:
      codes = [x.split(":")[0] for x in inst.split("|") if x]
      if not any(set(codes) == {x.split(":")[0] for x in str(r.get("variant") or "").split("|") if x} for r in runs if "|" in str(r.get("variant") or "")):
        why.append(f"a run of {', '.join(codes)} together (a run group); the study now runs "
                   + ("each code alone" if not s.groups else "other run groups"))
    def kd(k):  # (a point's key: its values as JSON, maybe more after them: a build's mark)
      try:
        v = json.JSONDecoder().raw_decode(str(k or "{}"))[0]
      except ValueError:
        return {}
      return v if isinstance(v, dict) else {}
    key, now = kd(row["pkey"]), [kd(r["point"]["key"]) for r in runs]
    names = set().union(*now) if now else set()
    for k, v in key.items():
      if k not in names:
        why.append(f"{k} is no longer one of what varies")
      elif not any(x.get(k) == v for x in now):
        why.append(f"{k} = {value_text(v)} is no longer one of its values")
    if not group:
      more = sorted(names - set(key) - {"code", "variant"})
      if more:
        why.append(f"the study now varies {', '.join(more)} too")
    if s.trial and row["rep"] > s.repeats:  # (a real run's repeat: the next of its point, as many as it ran)
      why.append(f"repeat {row['rep']}: the study has {s.repeats} now")
    return "; ".join(why) or "its point is not one of the study's now (what varies, or how its runs are made, changed)"

  def retake_stale(self, s: Study):
    """The values taken anew from the runs' files (write_results again), once, when those kept are under a name now in
    several units (NAME [UNIT] columns: taken before, one column of the first's unit; or study.toml changed by hand)."""
    split = split_names([*s.extract, *s.derive_cols])
    done = self.__dict__.setdefault("_retaken", set())
    sig = (s.key, json.dumps(split, sort_keys=True))
    if not split or sig in done:
      return
    rows = self.q(f"SELECT metrics, points FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))})", (s.key, *FINAL))
    keys = {k for r in rows for m in [json.loads(r["metrics"] or "{}"), *(x.get("metrics") or {} for x in json.loads(r["points"] or "[]"))] for k in m}
    done.add(sig)
    if keys & set(split):
      try:
        self.write_results(s, again=True)
      except Exception as e:
        log.warning(f"study {s.key}: results not rewritten: {e}")

  def plan_rows(self, s: Study, plan=None, rows=None, fps=None) -> tuple[list, list]:
    """A real study's runs as its plan has them (real_plan, fill: those kept and those Run would submit): (entries,
    gone: the rows of the runs it no longer has). Each entry's run: its row's state and why it is outdated (None: a
    new one), as counts takes them. plan: runs_of's; rows: the study's runs (default: all). Changes nothing."""
    if plan is None:
      plan, _ = self.runs_of(s)
    if rows is None:
      rows = self.q("SELECT * FROM runs WHERE study=?", (s.key,))
    entries, gone = self.real_plan(s, plan, rows, "fill", fps=fps)
    for e in entries:
      e["run"] = {"state": e["row"]["state"], "outdated": e["outdated"]} if e["row"] is not None else None
    return entries, gone

  def study_plan(self, name, trial=False) -> dict:
    """What the study is, and what submitting it would do: its runs (with their state so far), the builds they need,
    node-hours per machine, problems. Submits nothing. trial: its trial runs (only those tried; points: every point)."""
    s = self.study(name, trial)
    name = s.name
    self.retake_stale(s)
    rows = {(r["target"], r["pkey"], r["rep"]): r for r in self.q("SELECT * FROM runs WHERE study=?", (s.key,))}
    if s.trial:  # (every repeat tried: also of a Try with more repeats than the last)
      s.repeats = max([s.repeats] + [k[2] for k in rows])
    plan, problems = self.runs_of(s)
    fps = {}
    if s.trial:  # (a run per repeat of each point: as tried)
      runs, gone_rows = [dict(r, warm=r["rep"] <= s.warmup, row=rows.get((r["target"], r["point"]["key"], r["rep"]))) for r in plan], None
    else:  # (the runs kept, and those Run would submit: each point up to its repeats of current runs)
      runs, gone_rows = self.plan_rows(s, plan, list(rows.values()), fps)
    for k, r in rows.items():  # (a run that failed before shipyard said why: from what was copied back, once)
      if r["state"] in FAILED and r["state"] != "cancelled" and not r["error"] and self.local_run_dir(s, r).is_dir():
        why = failure_reason(self.local_run_dir(s, r), r["exit_code"])
        if why:
          self.x("UPDATE runs SET error=? WHERE id=?", (why, r["id"]))
          rows[k] = {**r, "error": why}
          for e in runs:
            if e["row"] is not None and e["row"]["id"] == r["id"]:
              e["row"] = rows[k]
    builds, memo, hours, checked, waits = {}, {}, defaultdict(float), set(), {}
    out_runs, shared_used, failed = [], False, {}
    for run in runs:
      t, p = run["target"], run["point"]
      row = run["row"]
      code = run["code"]
      for key in cells_of(code, t, run["instance"]) if run["instance"] else []:
        if key not in builds:
          kc, _, ki = key
          try:
            c = self.cell(*key, memo)
            state, reasons, more = c["state"], c.get("reasons") or [], {"ok": c["ok"], "last": c["last"], "active": c["active"]}
            if c.get("error"):
              problems.append(f"{kc}@{t}:{ki}: {c['error']}")
          except Exception as e:
            state, reasons, more = "error", [], {}
            problems.append(f"{kc}@{t}:{ki}: {e}")
          builds[key] = {"code": kc, "target": t, "variant": ki, "state": state,
                         "reasons": reasons, **more, "runs": 0, "params": self.render_params(s, ki)}
        builds[key]["runs"] += 1
      if run["instance"] and not run["problem"] and (code, t, run["variant"], p["slug"]) in failed:  # (another repeat of the point)
        run["problem"] = failed[(code, t, run["variant"], p["slug"])]
      # (how a run runs: worked out of each build's first point that runs, and of each point before it that does not)
      if run["instance"] and not run["problem"] and (code, t, run["variant"]) not in checked:
        try:
          rr = self.resolve_run(s, run, self.root(self.machine(t), resolve=False) or self.machine(t).root_expr, None)
          shared_used = shared_used or rr["shared_used"]
          text = "\n".join(rr["run_env"]) + "\n" + rr["env_sh"]
          for var in rr["requires_run_env"]:
            if not re.search(rf"(^|\s){re.escape(var)}=", text, re.M):
              problems.append(f"{t}: {var} is set by no run table (requires_run_env)")
          checked.add((code, t, run["variant"]))
        except ValueError as e:
          run["problem"] = failed[(code, t, run["variant"], p["slug"])] = str(e)
      if run["node_hours"] and not run["problem"] and (s.trial or row is None):  # (real runs: of those Run would submit)
        hours[base_of(t)] += run["node_hours"]
      out_runs.append({"code": code, "target": t, "variant": run["variant"], "slug": p["slug"], "key": p["key"], "values": p["values"],
                       **({"npoints": len(p["subs"]), "subs": [x["slug"] for x in p["subs"]]} if p.get("subs") else {}),
                       "rep": run["rep"], "warm": run["warm"], "instance": run["instance"], "problem": run["problem"],
                       **({"have": run["have"]} if run.get("have") is not None else {}), "pins": self.run_pins(s, code, run),
                       "res": run["res"], "node_hours": run["node_hours"],
                       "in": s.run_in(t, run["point"]["slug"], run["rep"]),
                       "run": dict(self.run_brief(row), warm=run["warm"]) if row else None, "row": row,
                       **({"outdated": run["outdated"], "subs_gone": run["subs_gone"]} if "outdated" in run else {})})
    cells = builds  # ((code, target, instance): its build's state)
    used = {(r["target"], r["key"], r["rep"]) for r in out_runs}
    gone = []  # (runs kept of a point, machine or run group the study no longer has: shown apart, why)
    for k, row in rows.items():
      if k not in used and (gone_rows is None or row["id"] in {x["id"] for x in gone_rows}):
        vals = json.loads(row["point"] or "{}")
        gone.append({"code": vals.get("code"), "target": row["target"], "variant": row["variant"], "slug": row["slug"], "key": row["pkey"],
                     "values": vals, "rep": row["rep"], "warm": is_warm(row), "instance": None, "problem": None, "res": None, "node_hours": row["node_hours"],
                     "in": s.run_in(row["target"], row["slug"], row["rep"]), "gone": self.gone_why(s, row, plan),
                     "run": dict(self.run_brief(row), warm=is_warm(row)), "row": row})
    gone.sort(key=lambda r: (r["target"], r["slug"], r["rep"]))
    for r in out_runs + gone:  # (a run not as it would be submitted now: why)
      row = r.pop("row")
      if r["run"] and s.derive_cols:  # (its derived columns, as results.csv has them: with its values taken; of each point)
        rd = dict(row)
        for x in r["run"].get("points") or [r["run"]]:
          vals = {**json.loads(rd["point"] or "{}"), **json.loads(rd.get("computed") or "{}")} if x is r["run"] else \
            {**x["values"], **json.loads(rd.get("computed") or "{}"), **x.get("computed", {})}  # (as point_rows)
          got, why = derive_values(s.derive_cols, row_env(vals, x.get("metrics") or {}, rd))
          x["metrics"] = {**(x.get("metrics") or {}), **got}
          x["problems"] = [*(x.get("problems") or []), *why]
      if r["run"] and row["state"] == "waiting":  # (what it waits for: its builds)
        r["run"]["waits"] = self.run_waits(row, r["code"] or code_of(row) or s.code, waits)
      if r["run"] and "outdated" in r:  # (a real run: worked out with the plan)
        r["run"]["outdated"], r["run"]["subs_gone"] = r.pop("outdated"), r.pop("subs_gone")
      elif r["run"] and row["state"] not in ("waiting", "submitting") and not r.get("gone"):
        r["run"]["outdated"] = self.run_outdated(s, row, r["instance"], cells.get((r["code"], r["target"], r["instance"])), fps)
      else:
        r.pop("outdated", None), r.pop("subs_gone", None)
    for r in out_runs + gone:  # (a run of several points: whether each is in the results)
      for x in (r["run"] or {}).get("points") or []:
        x["in"] = s.run_in(r["target"], x["slug"], r["rep"])
    points = self.try_points(plan if not getattr(s, "try_values", None) else
                             self.runs_of(self.study(name).as_trial(s.repeats, s.warmup))[0])  # (Try: of every value)
    every = out_runs
    if s.trial:  # (only the runs tried; their node-hours)
      out_runs = [r for r in out_runs if r["run"]]
      hours = defaultdict(float)
      for r in out_runs:
        hours[base_of(r["target"])] += r["run"]["node_hours"] if r["run"]["node_hours"] is not None else r["node_hours"] or 0
    for r in out_runs:
      if r["problem"] and f"{r['slug']}: {r['problem']}" not in problems:
        problems.append(f"{r['target']} {r['slug']}: {r['problem']}")
    pins = {}
    for c in s.codes:  # (by variant; several codes: CODE:VARIANT)
      sv = s.view(c)
      refs = self.study_refs(sv)
      for v in sv.variants:
        for ref in refs or [None]:
          k = (f"{c}:" if s.multi else "") + (v if ref is None else f"{v}@{ref}")
          try:
            sha, pinned = self.pin_of(sv, v, ref=ref)
            pins[k] = {"sha": sha, "pinned": pinned, "key": f"{c}:{v}" + (f"@{ref}" if ref else "")}
            if pinned and s.commit == "pin":  # (the clone now: its commit, if it moved on since)
              now = self.ref_snapshot(c, ref) if ref else self.snapshot(c, v)
              if now.get("sha") and now["sha"] != sha:
                pins[k].update(now=now["sha"], subject=now.get("subject"))
          except ValueError as e:
            pins[k] = {"error": str(e)}
    warnings = []  # (what may go wrong, but need not: shown, nothing refused)
    if shared_used and s.shared["scope"] == "point" and s.repeats > 1 and not s.warmup:
      warnings.append("{shared_dir}: the repeats of a point share it, and without warm-up repeats they may run at the same "
                      "time (writing the same files at once): warmup = 1 runs the first repeat before the others")
    if shared_used and s.shared["scope"] != "point":
      warnings.append(f"{{shared_dir}}: [shared] scope = \"{s.shared['scope']}\": runs of different points share it and may "
                      "run at the same time (writing the same files at once)")
    seen = set()
    for x in s.same_file_values():  # (values taken from a file every point of a run shares: the same value for each)
      if x["pattern"] not in seen:
        seen.add(x["pattern"])
        warnings.append(f"{x['name']} {x['why']}")
    warnings += s.profile_warnings(out_runs, {m["target"]: m["launcher"] for m in self.machines_run(s)}) + s.output_warnings(plan)
    for j in s.all_jobs():
      for u in s.units:
        sv = j.unit_view(u)
        if isinstance(u, int):  # (two environments in one shell)
          warnings += [j.job_said(f"{s.group_name(u)}: {x}" if len(s.units) > 1 else x, True)
                       for x in env_levels(sv.script_text, sv.several)]
    groups = {(r["code"], r["target"], r["instance"], json.dumps(r["res"], sort_keys=True), r["rep"] if s.warmup else 0)
              for r in out_runs if r["instance"] and not r["problem"]}  # (warm-up repeats: an array per repeat)
    trials = self.trial_states(self.study(name), plan)
    kept = self.kept_rows(s) if s.trial and s.kept is None else []  # (the trial now: its kept trials' runs, apart)
    return {"name": s.name, "trial": s.trial, "kept": s.kept, "kept_trials": self.kept_trials(self.study(name)) if s.trial else [],
            "kept_info": ({k: v for k, v in (self.kept_info(s, s.kept) or {}).items() if k != "files"} if s.kept is not None else None),
            "trial_runs": sum(x["runs"] for x in trials.values()), "trials": trials,
            "versions": self.history_ids("studies", s.name),  # (its runs' settings: vN of its history)
            "trial_repeats": self.trial_view(s).repeats, "trial_warmup": self.trial_view(s).warmup,
            "trial_values": self.trial_view(self.study(name)).try_values, "values_tried": getattr(s, "try_values", None),
            "points": points, "all_targets": list(dict.fromkeys(r["target"] for r in every)),
            "per_run": {f"{r['target']} {r['point']['slug']}": r["node_hours"] for r in plan if r["rep"] == 1},
            "title": s.title, "path": str(s.path), "dir": str(s.dir), "description": s.description, "code": s.code,
            "codes": s.codes, "variants_of": s.variants_of, "targets_of": s.targets_of,
            "variants": s.variants, "targets": s.targets, "commit": s.commit, "pins": pins, "repeats": s.repeats,
            "warmup": s.warmup, "show_repeats": s.show_repeats,
            "downloads": [n for n in ("results.csv", "summary.csv") if (s.results_dir / n).is_file()],
            "axes": s.all_values(), "zip": s.zip_groups, "one_run": sorted(s.one_run | ({"code", "variant"} if s.groups else set())),
            "run_groups": [[build_id(*b) for b in g["builds"]] for g in s.groups], "results": str(s.results_dir), "launcher": s.launcher,
            "runs": out_runs, "gone": gone, "builds": list(builds.values()), "node_hours": dict(hours), "arrays": len(groups),
            "problems": list(dict.fromkeys(problems)), "warnings": warnings, "shared": {**s.shared, "used": shared_used},
            "definition": s.path.read_text(),
            "metrics": list(dict.fromkeys(col_of(x) for x in [*s.extract, *s.derive_cols])),
            "counts": self.counts(out_runs, gone=gone), **({"kept_counts": self.counts([], *kept)} if kept else {}),
            "units": column_units([*s.extract, *s.derive_cols]), "split": split_names([*s.extract, *s.derive_cols])}

  @staticmethod
  def try_points(runs) -> list[dict]:
    """The points of the runs, as Try chooses them: [{slug, values, res, problem, axes (its values the points go
    through), npoints, subs (values in one run: those of each point it has)}]."""
    out = {}
    for r in runs:
      p = r["point"]
      out[p["slug"]] = {"slug": p["slug"], "values": p["values"], "res": r["res"], "problem": r["problem"], "axes": p.get("axes") or {},
                        **({"npoints": len(p["subs"]), "subs": [json.loads(x["key"]) for x in p["subs"]]} if p.get("subs") else {})}
    return list(out.values())

  @staticmethod
  def counts(runs, *more, gone=()) -> dict:
    """The runs of a study by state, as the list of studies and its header show them (more: other runs counted too):
    a completed one not as it would run now under outdated (not completed); each of gone (kept of a point, a machine
    or a run group the study no longer has) under gone only."""
    out = defaultdict(int)
    for r in [*runs, *more]:
      x = r["run"] or {}
      state = x.get("state") or ("problem" if r["problem"] else "new")
      out["outdated" if state == "completed" and x.get("outdated") else state] += 1
    if gone:
      out["gone"] += len(gone)
    return dict(out)

  def kept_rows(self, s: Study) -> list:
    """The runs of the study's kept trials, as counts() takes them."""
    return [{"run": r, "problem": None} for r in
            self.q("SELECT state FROM runs WHERE substr(study, 1, ?)=?", (len(s.name + KEPT), s.name + KEPT))]

  def render_params(self, s: Study, inst) -> str:
    commit = split_instance(inst or "")[2]
    rid = recipe_id(inst or "")
    return (recipe_text(self.recipe_data(rid)) if rid else "") + (f" @ {commit}" if commit else "")

  def run_waits(self, row, code, memo: dict) -> list[dict]:
    """The builds a run waiting for them waits for: [{code, variant, id, state (queued, starting, running; done:
    built, the run goes in next; none: not requested yet, it will be), progress, after (the builds it waits for in
    turn: of the codes it needs)}]. memo: {(code, target, variant): that} of the runs before."""
    out = []
    for k in cells_of(code, row["target"], row["variant"]):
      if k not in memo:
        b = self.last(*k, ACTIVE, kind=None)
        if b:
          w = {"id": b["id"], "state": b["state"], "progress": self.progress_of(b) if b["state"] == "running" else None,
               "after": [x for x in json.loads(b["after"] or "[]") if (self.one("SELECT state FROM builds WHERE id=?", (x,)) or {}).get("state") in ACTIVE]}
        else:
          o = self.output(*k)
          w = {"id": o["id"] if o else None, "state": "done" if o else "none"}
        memo[k] = {"code": k[0], "variant": k[2], **w}
      out.append(memo[k])
    return out

  @staticmethod
  def run_brief(r) -> dict:
    return {k: r[k] for k in ("id", "state", "reason", "build", "array", "task", "job", "attempt", "queued", "submitted",
                              "started", "finished", "exit_code", "nodelist", "nnodes", "elapsed", "node_hours", "est_start",
                              "error", "run_dir", "settings", "copying")} | {"metrics": json.loads(r["metrics"] or "{}"),
                                                     "problems": json.loads(r["problems"] or "[]"),
                                                     **({"points": json.loads(r["points"])} if r["points"] else {})}
