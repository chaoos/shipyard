"""The plan of a study: its runs by state, those Run would submit, counts, waits."""

from __future__ import annotations
import json
import time
import re
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from ..common import ACTIVE, BAD, log
from ..names import base_of
from ..params import recipe_id, split_instance
from ..render import recipe_text
from ..studies import (by_rows, column_units, col_of, is_by, split_names, env_levels, multi_inst, split_multi, failure_reason, derive_values,
                       row_env, FAILED, FINAL, SUBMIT_FAILED)
from ..studies.values import point_values, row_points
from .helpers import UNDER_WAY, cells_of, code_of, on_target, view_of
from .states import fetchable, run_order
from .steps import loads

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
    return multi_inst(mine) + ("|" if len(mine) == 1 else ""), problem and view_of(s, run).job_said(problem)

  @staticmethod
  def counting(states: dict, rows, ended=False) -> dict:
    """How many runs count for each point (states: run_states of rows; ended: completed ones only): {(target, the
    point's key): [those of them past the warm-up, its warm-up runs, the extra ones asked for]}."""
    out = defaultdict(lambda: [0, 0, 0])
    for r in rows:
      if r["id"] in states and (not ended or r["state"] == "completed"):
        for x in states[r["id"]]["points"].values():
          if x["counts"]:
            out[(r["target"], x["key"])][2 if r["warm"] == 2 else int(x["warm"])] += 1
    return out

  def cold_shared(self, s: Study, rows, states, memo=None):
    """f(run of the plan, a point's key): whether its next run gets a shared directory ({shared_dir}) none of the point's
    runs that count used (a new build: a new directory), though the study has a warm-up: the first there is one. A run
    that waits gets the same directory as the next. memo: the builds looked at so far (cell)."""
    used, soon, memo, dirs = defaultdict(set), set(), {} if memo is None else memo, {}
    for r in rows if s.warmup else []:
      for x in states[r["id"]]["points"].values() if r["id"] in states else []:
        if x["counts"]:
          k, d = (r["target"], x["key"]), json.loads(r["run_env"] or "{}").get("shared_dir")
          used[k] |= {d} if d else set()
          if r["state"] in ("waiting", "submitting"):
            soon.add(k)

    def there(run):
      v, t, (c, i) = view_of(s, run), run["target"], (split_multi(run["instance"]) or [(run["code"] or s.code, run["instance"])])[0]
      b = self.output(c, t, i) if v.shared["per_build"] and self.cell(c, t, i, memo)["state"] == "up to date" else None
      m = self.machine(t)
      root = self.root(m, resolve=False) or self.root_was(m)
      return self.shared_dir(v, f"{root}/studies/{s.name}", t, i, run["point"]["slug"], b["id"] if b else "NEW")

    def dir_of(run):  # (of each build and point once; None: said where the run is worked out)
      k = (run["target"], run["instance"], code_of(run), run["variant"], run["point"]["slug"])
      if k not in dirs:
        try:
          dirs[k] = there(run)
        except Exception:
          dirs[k] = None
      return dirs[k]

    def cold(run, key) -> bool:
      k = (run["target"], key)
      if not used[k] or k in soon or not run["instance"]:
        return False
      return (d := dir_of(run)) is not None and d not in used[k]
    return cold

  def new_runs(self, s: Study, runs: list, rows: list, states: dict, mode="fill", ids=None, batch=None, only=None, on=None,
               values=None, cold=None, never=None, left=None, cells=None) -> list[dict]:
    """The runs that would go in, of the points only and the targets on (default: all), each a run of the plan (runs_of)
    with warm (2: an extra warm-up run; 1: the point's warm-up, for one of its points at least; 0), rep: the place it will
    have among those of its point that count (of several points: the last of theirs), keys: of its points, warm_of: those
    of them it is a warm-up of, after: [the warm-up runs of its points under way: it waits for them]. mode: fill: each
    point (of a run of several: each of its points) up to the study's repeats; again: N more of each after W warm-up
    runs (batch: {runs: N, warmup: W}; a warm-up the point has not yet is one of them); try: one of each, of a run of
    several points those with the values ({name: [values]}; None: all); None: none. ids: these runs again, one each, of
    the points the study has (nothing else). Repeats that get a new shared directory (cold_shared): an extra warm-up run
    first (of try and ids, one run each: that run is it). cold: cold_shared of rows, if there is one. Points never run
    (never: never_of runs, if there is one) none: left (a list) gets (target, slug) of each run so left out. cells: {(target,
    slug)}: of these points on these machines only (chosen on the page: not the points × machines of only and on)."""
    never = self.never_of(s, runs) if never is None else never
    left = [] if left is None else left
    have, out, slots, cold, warming, heated = self.counting(states, rows), [], {}, cold or self.cold_shared(s, rows, states), defaultdict(list), set()
    for r in rows:
      for x in states[r["id"]]["points"].values() if r["state"] in UNDER_WAY and r["id"] in states else []:
        if x["counts"] and x["warm"]:
          warming[(r["target"], x["key"])].append(r["id"])
    for run in runs:
      slots.setdefault((run["target"], run["point"]["key"]), run)

    def add(run, subs, extra=False):
      keys = [(run["target"], x["key"]) for x in subs] if subs is not None else [(run["target"], run["point"]["key"])]
      warm_of = [k for k in keys if extra or have[k][1] < s.warmup]
      warm, rep = 2 if extra else int(bool(warm_of)), 1 + max(sum(have[k]) for k in keys)
      heated.update(keys if extra else ())
      for k in keys:
        have[k][2 if extra else int(have[k][1] < s.warmup)] += 1
      inst, problem = self.narrow_run(s, run, subs) if subs is not None else (run["instance"], None)
      problem = run["problem"] or problem
      out.append(dict(run, rep=rep, warm=warm, keys=[k for _, k in keys], warm_of=[k for _, k in warm_of],
                      after=sorted({i for k in keys for i in warming[k]}), instance=None if problem else inst, group_inst=run["instance"], problem=problem,
                      point=dict(run["point"], subs=subs) if subs is not None else run["point"]))

    def chill(run, subs):  # (one run of each: the extra warm-up itself, if it needs one; the next of its point: a repeat)
      keys = [x["key"] for x in subs] if subs is not None else [run["point"]["key"]]
      return any((t := (run["target"], k)) not in heated and have[t][1] >= s.warmup and cold(run, k) for k in keys)
    if ids is not None:
      for r in sorted((r for r in rows if r["id"] in ids), key=run_order):
        e = states[r["id"]]
        subs = [x for x in e["point"]["subs"] if x["key"] is not None] if e["run"] and e["run"]["point"].get("subs") is not None else None
        if e["run"] and subs != []:  # (by the names its points have now)
          now = {x["key"]: x for x in e["run"]["point"].get("subs") or []}
          subs = None if subs is None else [now[x["key"]] for x in subs if (r["target"], x["key"]) not in never]
          if subs == [] or subs is None and (r["target"], e["run"]["point"]["key"]) in never:  # (never run: not again either)
            left.append((r["target"], e["run"]["point"]["slug"]))
            continue
          add(e["run"], subs, r["warm"] == 2 or chill(e["run"], subs))
      return out

    def has(axes):  # (of the values tried; paired ones, (names): [rows], row by row of those names the point has)
      for n, rows in (values or {}).items():
        names, rows = ((n,), [(v,) for v in rows]) if isinstance(n, str) else (n, rows)
        if (at := [i for i, x in enumerate(names) if x in axes]) and not any(all(axes[names[i]] == r[i] for i in at) for r in rows):
          return False
      return True

    more, want = int((batch or {}).get("runs") or s.repeats - s.warmup), int((batch or {}).get("warmup") or 0)
    for (t, key), run in slots.items():
      if only and run["point"]["slug"] not in only or not on_target(t, on) or mode is None or cells is not None and (t, run["point"]["slug"]) not in cells:
        continue
      planned = run["point"].get("subs")
      if mode == "try":
        subs = None if planned is None else [x for x in planned if has(x["axes"])]
        if not has(run["point"]["axes"]) or subs == []:
          continue
        subs = None if subs is None else [x for x in subs if (t, x["key"]) not in never]
        if subs == [] or subs is None and (t, key) in never:
          left.append((t, run["point"]["slug"]))
          continue
        add(run, subs, chill(run, subs))
        continue
      need, extra, ks = {}, {}, [x["key"] for x in planned] if planned is not None else [key]
      if all((t, k) in never for k in ks):
        left.append((t, run["point"]["slug"]))
        continue
      for k in ks:
        if (t, k) in never:  # (of a run of several points: those others)
          need[k] = extra[k] = 0
          continue
        past, warmed, _ = have[(t, k)]
        lacks = max(0, s.warmup - warmed)
        need[k] = lacks + (more if mode == "again" else max(0, s.repeats - s.warmup - past))
        extra[k] = max(max(0, want - lacks) if mode == "again" else 0, int(need[k] > 0 and not lacks and cold(run, k)))
      for n, x in [(n, True) for n in range(max(extra.values(), default=0))] + [(n, False) for n in range(max(need.values(), default=0))]:
        of = extra if x else need
        add(run, None if planned is None else [p for p in planned if of[p["key"]] > n], x)
    return out

  def retake_stale(self, s: Study):
    """The values taken anew from the runs' files (write_results again), once, when those kept are under a name now in
    several units (NAME [UNIT] columns: taken before, one column of the first's unit; or study.toml changed by hand)."""
    split = split_names([*s.extract, *s.derive_cols])
    done = self.__dict__.setdefault("_retaken", set())
    sig = (s.name, json.dumps(split, sort_keys=True))
    if not split or sig in done:
      return
    rows = self.q(f"SELECT metrics, points FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))})", (s.name, *FINAL))
    keys = {k for r in rows for m in [json.loads(r["metrics"] or "{}"), *(x.get("metrics") or {} for x in json.loads(r["points"] or "[]"))] for k in m}
    done.add(sig)
    if keys & set(split):
      try:
        self.write_results(s, again=True)
      except Exception as e:
        log.warning(f"study {s.name}: results not rewritten: {e}")

  def plan_rows(self, s: Study, runs, rows, states, cold=None, never=None) -> tuple[list, list]:
    """The study's runs as its plan has them: (by point, those there are (each the run of the plan its point is of now:
    run_states) and those Run would submit (new_runs, fill), each with row (its row of runs; None: a new one); those of
    points it no longer has), with run as counts takes them. rows: its runs; cold: cold_shared of them, if there is one.
    A point on a machine never run (never: never_of runs, if there is one): each of its runs with never (why), and one
    of its own without row and instance (run None) in place of those Run would submit."""
    never = self.never_of(s, runs) if never is None else never
    full = self.never_slots(runs, never)[0]
    by, gone = defaultdict(list), []
    for r in sorted(rows, key=run_order):
      e = states[r["id"]]
      if e["run"] is None:
        gone.append({"row": r, "run": self.run_counted(r, e)})
        continue
      by[(r["target"], e["run"]["point"]["key"])].append(dict(
        e["run"], point=e["point"], instance=None if e["problem"] else e["instance"], group_inst=e["run"]["instance"], problem=e["problem"], id=r["id"],
        rep=r["rep"], warm=e["warm"], row=r, run=self.run_counted(r, e)))
    for run in self.new_runs(s, runs, rows, states, cold=cold, never=never):
      by[(run["target"], run["point"]["key"])].append(dict(run, row=None, run=None))
    for run in runs:
      if (k := (run["target"], run["point"]["key"])) in full and not any(e["row"] is None for e in by[k]):
        by[k].append(dict(run, warm=0, instance=None, group_inst=None, row=None, run=None))
    for k, why in full.items():
      for e in by[k]:
        e["never"] = why
    return [e for k in dict.fromkeys((r["target"], r["point"]["key"]) for r in runs) for e in by[k]], gone

  @staticmethod
  def run_counted(r, e) -> dict:
    """What counts asks of a run (e: run_states of it)."""
    return {"state": r["state"], "outdated": e["why"], "missing": bool(e["missing"]), "counts": any(x["counts"] for x in e["points"].values()),
            "off": all(x["off"] or x["aside"] for x in e["points"].values())}

  def study_plan(self, name) -> dict:
    """What the study is, and what submitting it would do: its runs (with their state so far), the builds they need,
    node-hours per machine, problems. Submits nothing."""
    s = self.study(name)
    self.results_anew(s.name)
    self.retake_stale(s)
    rows = {r["id"]: r for r in self.q("SELECT * FROM runs WHERE study=?", (s.name,))}
    plan, problems = self.runs_of(s)
    for k, r in rows.items():  # (a run that failed before shipyard said why: from what was copied back, once)
      if r["state"] in FAILED and r["state"] != "cancelled" and not r["error"]:
        self.saw_dirs(local := self.local_run_dir(s, r))
        why = failure_reason(local, r["exit_code"]) if local.is_dir() else None
        if why:
          self.x("UPDATE runs SET error=? WHERE id=?", (why, r["id"]))
          rows[k] = {**r, "error": why}
    states = self.run_states(s, rows.values(), plan)
    memo, never = {}, self.never_of(s, plan)
    have, cold = self.counting(states, rows.values()), self.cold_shared(s, rows.values(), states, memo)
    runs, gone_rows = self.plan_rows(s, plan, rows.values(), states, cold, never)
    builds, hours, checked, waits = {}, defaultdict(float), set(), {}
    out_runs, shared_used, failed = [], False, {}
    planned = {(r["target"], r["point"]["key"]): r["point"] for r in plan}
    for run in runs:
      t, p = run["target"], run["point"]
      row = run["row"]
      code = run["code"]
      for key in cells_of(code, t, run["instance"]) if run["instance"] else []:
        if key not in builds:
          kc, _, ki = key
          try:
            c = self.cell(*key, memo)
            state, reasons, more = c["state"], c.get("reasons") or [], {"ok": c["ok"], "last": c["last"], "active": c["active"], "error": c.get("error")}
            if c.get("error"):
              problems.append(f"{kc}@{t}:{ki}: {c['error']}")
          except Exception as e:
            state, reasons, more = "error", [], {"error": str(e)}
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
      if run["node_hours"] and not run["problem"] and row is None and not run.get("never"):  # (of those Run would submit)
        hours[base_of(t)] += run["node_hours"]
      e = states[row["id"]] if row else None
      pt = planned[(t, p["key"])]  # (the study's point: all its points, also when this run has some of them only)
      keys = {x["slug"]: x["key"] for x in pt["subs"]} if pt.get("subs") else {"": p["key"]}
      out_runs.append({"code": code, "target": t, "variant": run["variant"], "slug": p["slug"], "point": pt["slug"], "key": p["key"], "values": p["values"],
                       **({"npoints": len(p["subs"]), "subs": [x["slug"] for x in p["subs"]]} if p.get("subs") else {}),
                       "rep": e["rep"] if e else run["rep"], "ran_rep": run["rep"], "warm": bool(run["warm"]), "instance": run["instance"], "problem": run["problem"],
                       # (of the point, or of each it has: the runs that count, past the warm-up and those)
                       "have": {k: have[(t, x)][0] for k, x in keys.items()}, "warmed": {k: have[(t, x)][1] for k, x in keys.items()},
                       "cold": [k for k, x in keys.items() if cold(run, x)],  # (its next repeats: an extra warm-up run first)
                       "pins": self.run_pins(s, code, run), "res": run["res"], "node_hours": run["node_hours"],
                       "in": self.run_in_results(s, row, e, p["slug"]) if row else s.run_in(t, p["slug"], run["rep"]),
                       "run": self.run_shown(row, e) if row else None, "row": row, **({"never": run["never"]} if run.get("never") else {})})
    gone = []  # (runs kept of a point, machine or run group the study no longer has: shown apart, why)
    for row in (x["row"] for x in gone_rows):
      vals, e = point_values(row), states[row["id"]]
      gone.append({"code": vals.get("code"), "target": row["target"], "variant": row["variant"], "slug": row["slug"], "key": row["pkey"],
                   "values": vals, "rep": None, "ran_rep": row["rep"], "warm": e["warm"], "instance": None, "problem": None, "res": None, "node_hours": row["node_hours"],
                   "in": self.run_in_results(s, row, e, row["slug"]), "gone": e["gone"], "run": self.run_shown(row, e), "row": row})
    gone.sort(key=lambda r: (r["target"], r["slug"], run_order(r["row"])))
    for r in out_runs + gone:
      row = r.pop("row")
      if not r["run"]:
        continue
      e = states[row["id"]]
      rd = dict(self.row_now(row, e))
      for x in r["run"].get("points") or [r["run"]]:  # (its derived columns, as results.csv has them: with its values taken; of each point)
        each = by_rows(x.get("metrics") or {})
        if not s.derive_cols and not each[0][0]:
          continue
        own = e["points"].get(x.get("slug", row["slug"]), e)
        vals = {**point_values(rd), **json.loads(rd.get("computed") or "{}")} if x is r["run"] else \
          {**x["values"], **json.loads(rd.get("computed") or "{}"), **x.get("computed", {})}  # (as point_rows)
        got = [(by, m, *derive_values(s.derive_cols, row_env({**vals, **by}, m, dict(rd, rep=own["rep"] or row["rep"])))) for by, m, _ in each]
        x["problems"] = list(dict.fromkeys([*(x.get("problems") or []), *(y for _, _, _, why in got for y in why)]))
        if each[0][0]:  # (a result for each Nf: rows, what is not of them in metrics too)
          x["rows"] = [{"by": by, "metrics": {**m, **d}} for by, m, d, _ in got]
          x["metrics"] = {k: v for k, v in x["metrics"].items() if not is_by(v)}
        else:
          x["metrics"] = {**(x.get("metrics") or {}), **got[0][2]}
      if row["state"] == "waiting":  # (what it waits for: its builds)
        r["run"]["waits"] = self.run_waits(row, r["code"] or code_of(row) or s.code, waits)
      if row["state"] in ("waiting", "pending"):  # (and the warm-up runs under way)
        r["run"]["after"] = [{"id": a, "state": rows[a]["state"]} for a in json.loads(row["after"] or "[]") if a in rows and rows[a]["state"] in UNDER_WAY]
      for x in r["run"].get("points") or []:  # (a run of several points: its place by each, whether each is in the results)
        own = e["points"][x["slug"]]
        x.update({k: own[k] for k in ("rep", "warm", "counts")}, **{"in": self.run_in_results(s, row, e, x["slug"])})
    points = self.try_points(plan)  # (Try: of every value)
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
    warnings += s.args_warnings() + s.profile_warnings(out_runs, {m["target"]: m["launcher"] for m in self.machines_run(s)}) + s.output_warnings(plan)
    old = [x for x in [*runs, *gone_rows] if x["row"] and x["row"]["state"] in UNDER_WAY and not x["run"]["counts"]]
    warnings += s.late_output_warnings([r for r in runs if not r["row"]], [x["row"] for x in old])
    for j in s.all_jobs():
      for u in s.units:
        sv = j.unit_view(u)
        if isinstance(u, int):  # (two environments in one shell)
          warnings += [sv.job_said(f"{s.group_name(u)}: {x}" if len(s.units) > 1 and not sv.own_scripts else x, True)
                       for x in env_levels(sv.script_text, sv.several)]
    warnings += [x["text"] for x in self.unused_values(s)]  # (values that change nothing in the runs of a job script)
    warnings += s.never_warnings()
    fine = {(r["target"], r["key"]) for r in out_runs if r["instance"] and not r["problem"]}
    full, some = self.never_slots(plan, never)
    slug = {r["point"]["key"]: r["point"]["slug"] for r in plan}
    groups = {(r["code"], r["target"], r["instance"], json.dumps(r["res"], sort_keys=True), r["rep"] if s.warmup else 0)
              for r in plan if (r["target"], r["point"]["key"]) in fine}  # (warm-up repeats: an array per repeat)
    return {**self.study_is(s), "versions": self.history_ids("studies", s.name),  # (its runs' settings: vN of its history)
            # (the Tries and Runs its runs are of)
            "batches": self.batch_list(s, plan, rows.values(), states),
            "machines": self.machine_states(s, plan, rows.values(), states, full),  # (how it went on each)
            "left": self.left_out(rows.values(), states),  # (the data points Current leaves out)
            # (points never run: {"TARGET SLUG": why}; of a run of several points some of whose are: {"TARGET SLUG": {its point: why}})
            "never": {f"{t} {slug[k]}": why for (t, k), why in full.items()}, "never_some": {f"{t} {slug[k]}": x for (t, k), x in some.items()},
            "points": points, "all_targets": list(dict.fromkeys(r["target"] for r in plan)),
            "per_run": {f"{r['target']} {r['point']['slug']}": r["node_hours"] for r in plan if r["rep"] == 1},
            "pins": pins, "show_repeats": s.show_repeats,
            "downloads": self.downloads_there(s.results_dir),
            "selections": self.selections(s),
            "axes": s.all_values(), "zip": s.zip_groups, "one_run": sorted(s.one_run | ({"code", "variant"} if s.groups else set())),
            "runs": out_runs, "gone": gone, "builds": list(builds.values()), "node_hours": dict(hours), "arrays": len(groups),
            "problems": list(dict.fromkeys(problems)), "warnings": warnings, "shared": {**s.shared, "used": shared_used},
            "definition": s.path.read_text(),
            "metrics": list(dict.fromkeys(col_of(x) for x in [*s.extract, *s.derive_cols])), "by": self.by_of(s),
            "counts": self.counts(runs, gone_rows),
            "units": column_units([*s.extract, *s.derive_cols]), "split": split_names([*s.extract, *s.derive_cols])}

  def downloads_there(self, d: Path) -> list[str]:
    """What of the results folder can be downloaded."""
    out = [n for n in ("results.csv", "summary.csv") if (d / n).is_file()] + (["results.zip"] if any(d.glob("files/*")) else [])
    self.saw("downloads", str(d), out)
    return out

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
  def counts(runs, gone=()) -> dict:
    """What a study has of what it needs (plan_rows), as the list of studies and its header show it: the runs under way,
    the completed ones that count (those without a file it copies back: files missing), those Run would submit (new; or
    problem); a point on a machine none of whose runs count, once, as its newest is: failed (one sbatch refused too) …
    or outdated. Not every old run. One that ended and is not to count (a try of before, unticked) not; each of gone (of a point, a machine or a
    run group the study no longer has) under gone only. A point on a machine never run (never): never run, once, unless a
    run of it counts (its kept runs not: neither failed nor outdated, nothing to run)."""
    out, newest, counted, never = defaultdict(int), {}, set(), set()
    for r in runs:
      x, k = r["run"], (r["target"], r["point"]["key"])
      if r.get("never") and not (x and (x["state"] not in FINAL or x["counts"])):  # (never run: once, unless a run of it counts)
        never.add(k)
      elif not x:
        out["problem" if r["problem"] else "new"] += 1
      elif x["state"] not in FINAL or x["counts"]:
        out["files missing" if x["missing"] and x["state"] == "completed" else x["state"]] += 1
        counted.add(k)
      elif not x["off"]:
        newest[k] = x
    for k, x in newest.items():
      if k not in counted:
        out[{"completed": "outdated", SUBMIT_FAILED: "failed"}.get(x["state"], x["state"])] += 1
    for k in never - counted:
      out["never run"] += 1
    n = sum(not (x["run"].get("off") and x["run"]["state"] in FINAL) for x in gone)
    if n:
      out["gone"] = n
    return dict(out)

  @staticmethod
  def run_in_results(s: Study, row, e, slug) -> bool:
    """Whether a run (e: run_states of it; slug: its own, or one of its points') is one of those chosen for the results:
    it is to count, and the study's selection (Post-process: only) has it."""
    mine = [e["points"][slug]] if slug in e["points"] else list(e["points"].values())
    return not all(x["off"] for x in mine) and s.run_in(row["target"], slug, mine[0]["rep"] or row["rep"])

  def run_shown(self, row, e) -> dict:
    """A run as the page has it: run_brief, and what it is now (run_states)."""
    return {**self.run_brief(self.row_now(row, e)), "warm": e["warm"], "counts": e["counts"], "aside": e["aside"], "off": all(x["off"] for x in e["points"].values()), "current": e["current"], "missing": e["missing"],
            "day": time.strftime("%Y-%m-%d", time.localtime(at)) if (at := row["queued"] or row["submitted"] or row["finished"]) else None,  # (as at in the results)
            "fetched": self.fetched_said(row), "fetchable": fetchable(e["missing"]),
            "outdated": e["why"] if not e["gone"] else [], "accepted": e["accepted"], "subs_gone": e["subs_gone"],
            **({"lacks": e["lacks"]} if e["lacks"] else {}), **({"short": True} if e["short"] else {}), **({"stay": e["stay"]} if e["stay"] else {})}

  def render_params(self, s: Study, inst) -> str:
    commit = split_instance(inst or "")[2]
    rid = recipe_id(inst or "")
    return (recipe_text(self.recipe_data(rid)) if rid else "") + (f" @ {commit}" if commit else "")

  def run_waits(self, row, code, memo: dict) -> list[dict]:
    """The builds a run waiting for them waits for: [{code, variant, id, state (queued, starting, running; done:
    built, the run goes in next; none: not requested yet, it will be; failed, cancelled …: the run fails next),
    progress, after (the builds it waits for in turn: of the codes it needs)}]. memo: {(code, target, variant): that} of the runs before."""
    out = []
    for k in cells_of(code, row["target"], row["variant"]):
      if k not in memo:
        b = self.last(*k, ACTIVE, kind=None)
        if b:
          w = {"id": b["id"], "state": b["state"], "progress": self.progress_of(b) if b["state"] == "running" else None,
               "after": [x for x in json.loads(b["after"] or "[]") if (self.one("SELECT state FROM builds WHERE id=?", (x,)) or {}).get("state") in ACTIVE]}
        else:
          o, last = self.output(*k), self.last(*k, kind=None)
          bad = last and last["state"] in BAD and (not o or last["id"] > o["id"])  # (as advance_studies)
          w = {"id": last["id"], "state": last["state"]} if bad else {"id": o["id"] if o else None, "state": "done" if o else "none"}
        memo[k] = {"code": k[0], "variant": k[2], **w}
      out.append(memo[k])
    return out

  @staticmethod
  def run_brief(r) -> dict:
    return {k: r[k] for k in ("id", "state", "reason", "build", "array", "task", "job", "attempt", "queued", "submitted",
                              "started", "finished", "exit_code", "nodelist", "nnodes", "elapsed", "node_hours", "est_start",
                              "error", "run_dir", "settings", "copying", "copied_at", "fetching", "batch", "dir_gone")} | {"metrics": json.loads(r["metrics"] or "{}"),
                                                     "problems": json.loads(r["problems"] or "[]"), "steps": loads(r.get("steps")),
                                                     **({"points": row_points(r)} if r["points"] else {})}
