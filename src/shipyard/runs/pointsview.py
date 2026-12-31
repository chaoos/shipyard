"""What the page shows of a study of data points (../../docs/plan/40-data-points.md §5): its data points by target, each with
its repeats (a square each on the grid) and why each is as it is, the attempts behind them in brief, its Runs, and the
machines not connected that have repeats under way (what is last known of those is said as such)."""

from __future__ import annotations
import json

from ..names import base_of
from .pack import plan_text
from .repeats import AGAIN, STATES, TO_COLLECT, UNDER_WAY
from .states import fetchable

ACTS = ("rerun", "more", "count", "dont_count", "accept", "unaccept", "fetch", "cancel", "delete", "never")  # (the command bar's)

OFFLINE = ("disconnected", "closed", "error")  # (a connection's states in which nothing of the machine is known now)


class PointsView:
  """Yard: a study of data points as the page shows it."""

  def points_view(self, name) -> dict:
    """{name, targets (in the study's order), axes (the names that vary, step last), steps, points: [{target, key, slug, values,
    step, code, variant, never, problem, slots: [{rep, warm, state, why, attempt (the one that counts), newest, attempts}],
    counts}], attempts: {id: {state, collect, job (the scheduler's id), rep, exit, finished, current, counts, why, settings (its version's id)}}, gone:
    [attempt ids of no data point now], counts: {state: n} (STATES' order), by_target: {target: {state: n}}, collects: [{id,
    note, created, counts}], offline: {machine: {state, since}} (not connected, repeats under way there), problems}."""
    s = self.points_study(name)
    points, problems = self.data_points(s)
    rows = self.q("SELECT t.*, j.batch, j.job AS jobid FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.study=?", (s.name,))
    rs = self.repeat_states(s, rows, points)
    targets = list(dict.fromkeys(t for c in s.codes for v in s.variants_of[c] for t in s.targets_of[c][v]))
    out, by_target = [], {t: {} for t in targets}
    for (t, key), o in rs["points"].items():
      p = o["point"]
      out.append({"target": t, "key": key, "slug": p["slug"], "values": p["values"], "step": p["step"], "code": p["code"], "variant": p["variant"],
                  "never": p["never"], "problem": p["problem"], "slots": [slot_shown(x) for x in o["slots"]], "counts": o["counts"]})
      for k, n in o["counts"].items():
        by_target.setdefault(t, {})[k] = by_target.get(t, {}).get(k, 0) + n
    atts = {}
    for a in rows:
      e = rs["attempts"][a["id"]]
      atts[a["id"]] = {"state": a["state"], "collect": a["batch"], "job": a["jobid"] or None, "rep": a["rep"], "exit": a["exit_code"],
                       "finished": a["finished"], "current": e["current"], "counts": e["counts"], "why": e["why"] or None, "settings": a["settings"]}
    going = {base_of(a["target"]) for a in rows if a["state"] in UNDER_WAY}
    return {"name": s.name, "targets": targets, "axes": axes_of(s, points), "steps": [x["name"] for x in s.steps], "points": out, "attempts": atts,
            "gone": rs["gone"], "counts": {k: rs["counts"][k] for k in STATES if rs["counts"].get(k)},
            "by_target": {t: {k: c[k] for k in STATES if c.get(k)} for t, c in by_target.items()},
            "collects": [{"id": b["id"], "note": b["note"], "created": b["created"], "counts": bool(b["counts"])}
                         for b in self.q("SELECT * FROM batches WHERE study=? AND kind='collect' ORDER BY id", (s.name,))],
            "offline": self.machines_offline(going) if going else {}, "problems": problems}

  def machines_offline(self, machines: set) -> dict:
    """{machine: {state, since: when it last answered (None: not known)}} of those not connected now."""
    out = {}
    for m, c in self.connections().items():
      if m in machines and c["state"] in OFFLINE:
        out[m] = {"state": c["state"], "since": c.get("ok_at")}
    return out


  def points_summary(self, s) -> dict:
    """study_summary of a study of data points: counts: its repeats by state (STATES' order), done: every repeat collected
    (but those never run); kept beside it for Needs attention: {outdated: [ids of outdated attempts that count but for that],
    fetchable: [completed ones with files missing that Fetch could copy back (fetchable), not being fetched], verify: summary_verify's of the
    machines where attempts wait or are queued, kind: "points"}; node_hours: its jobs' (job_hours), node_hours_by: {target: theirs};
    files_at: when an attempt's files were last copied back."""
    rows = self.q("SELECT t.*, j.batch FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.study=?", (s.name,))
    by = self.job_hours(s, rows)
    hours = sum(by.values())
    try:
      rs = self.repeat_states(s, rows)
    except Exception as e:  # (not worked out: not done, its attempts by state)
      counts: dict = {}
      for a in rows:
        counts[a["state"]] = counts.get(a["state"], 0) + 1
      self.__dict__.setdefault("_summary", {})[s.name] = (None, {"done": False, "counts": counts}, None)
      return {"done": False, "counts": counts, "node_hours": hours, "node_hours_by": by, "error": str(e)}
    cfg = self.config()  # (outdated by a build that ended since: an event; not by a change of the study, its files, the configuration, its pins)
    self.outdated_seen(s, rows, rs["attempts"], (s.mtime, tuple(t for _, t in getattr(s, "read_mtimes", [])), cfg.mtime,
                                                 json.dumps(self.pins(s.name), sort_keys=True) if getattr(s, "commit", None) == "pin" else None))
    slots = [x for o in rs["points"].values() for x in o["slots"]]
    done = bool(slots) and all(x["state"] in ("collected", "never run") for x in slots) and any(x["state"] == "collected" for x in slots)
    counts = {k: rs["counts"][k] for k in STATES if rs["counts"].get(k)}
    outdated = sorted(x["newest"] for x in slots if x["state"] == "outdated" and x["newest"])
    fetch = [a["id"] for a in rows if a["state"] == "completed" and fetchable(rs["attempts"][a["id"]].get("missing") or []) and not a["fetching"]]
    out, cache = {"done": done, "counts": counts}, self.__dict__.setdefault("_summary", {})
    verify = self.summary_verify(s, {a["target"] for a in rows if a["state"] in ("waiting", "queued")}, (cache.get(s.name) or (None, None, None))[2])
    cache[s.name] = (None, out, {"outdated": outdated, "fetchable": fetch, "verify": verify, "kind": "points"})
    return {**out, "node_hours": hours, "node_hours_by": by, "files_at": max((a["copied_at"] or 0 for a in rows), default=0), "points": True}


  def job_hours(self, s, rows) -> dict:
    """{target: node-hours} of a study's jobs: each as Slurm has it (its elapsed × its nodes: what it was billed), a job
    not ended (or of no record) its attempts' that ended; an attempt of no job its own. (A run converted to data points: its
    steps' times were not kept, its job's were.)"""
    of_job: dict = {}
    by: dict = {}
    for a in rows:
      if a["node_hours"]:
        if a["job"] is None:
          by[a["target"]] = by.get(a["target"], 0) + a["node_hours"]
        else:
          of_job[a["job"]] = of_job.get(a["job"], 0) + a["node_hours"]
    for j in self.q("SELECT id, target, node_hours FROM jobs WHERE study=?", (s.name,)):
      h = j["node_hours"] or of_job.get(j["id"], 0)
      if h:
        by[j["target"]] = by.get(j["target"], 0) + h
    return dict(sorted(by.items()))

  # the page's commands on what is chosen (sel: chosen_slots'; slots: the squares chosen)
  def collect_sel(self, name, sel: dict | None, states=None) -> dict:
    """collect_plan's selection of the repeats chosen (none: all the study's to collect) of these states (none: to do,
    failed, not run, outdated; of the chosen also collected, files missing: run again)."""
    can = TO_COLLECT + (AGAIN if sel else ())
    if states is not None and (not isinstance(states, list) or not states or set(states) - set(can)):
      raise ValueError(f"{name}: Run… of the states {', '.join(map(str, states or [])) or 'none'}: some of {', '.join(can)}")
    if not sel:
      return {"states": states} if states else {}
    s = self.points_study(name)
    _, slots = self.chosen_slots(s, sel)
    chosen = [(*k, x["rep"]) for k, x in slots if x["state"] in (states or TO_COLLECT)]
    if not chosen:
      said = ", ".join(f"{n} {st}" for st, n in sorted(count_of(x["state"] for _, x in slots).items())) or "none"
      raise ValueError(f"{name}: none of the repeats chosen is to run ({', '.join(states or TO_COLLECT)}): {said}")
    return {"chosen": chosen}

  def points_plan(self, name, sel: dict | None = None, only_next=False, job_time=None, up_to=None, states=None) -> dict:
    """Run…'s plan of the repeats chosen (collect_plan): what it would submit, left out and why; text: as study plan says it.
    job_time: the time limit of each job of this Run ("": the study's longest job of each machine); up_to: of each data
    point its first N repeats only; states: of which states (collect_sel)."""
    p = self.collect_plan(name, only_next=only_next, job_time=job_times_of(job_time), up_to=up_to, **self.collect_sel(name, sel, states))
    return {**p, "text": plan_text(p, self.title_of)}

  def points_collect(self, name, sel: dict | None = None, note=None, only_next=False, repin=False, job_time=None, up_to=None, states=None) -> dict:
    """Run… of the repeats chosen (collect_study), job_time, up_to and states as points_plan's."""
    return self.collect_study(name, note=note or None, only_next=only_next, repin=repin, job_time=job_times_of(job_time), up_to=up_to,
                              **self.collect_sel(name, sel, states))

  def points_act(self, name, act, sel: dict, n=1, note=None, there=False, why="", look=False) -> dict:
    """A command of the command bar on the repeats chosen: rerun, more (n), count, dont_count, accept, unaccept, fetch, cancel,
    delete (there: on the machines too), never (why). {act, done: how many it did, …what it says}. Fetch with look: nothing
    fetched, rows: [{id, target, slug, rep, run_dir, missing, fetching}] of the attempts it would (Fetch's dialog looks first);
    Accept with look: nothing accepted, attempt_changes_of's groups and other (its dialog shows what changed first)."""
    if act not in ACTS:
      raise ValueError(f"no such command: {act} (one of {', '.join(ACTS)})")
    if not sel:
      raise ValueError(f"{name}: nothing chosen")
    if act in ("rerun", "more"):
      r = self.rerun(name, sel, note) if act == "rerun" else self.more(name, sel, int(n or 1), note)
      return {"act": act, "done": r["attempts"], **{k: r.get(k) for k in ("batch", "jobs", "builds", "left", "problems")}}
    if act == "accept" and look:  # (what changed since they ran: Accept's dialog shows it first)
      return {"act": act, "done": 0, **self.attempt_changes_of(name, sel)}
    if act == "accept" or act == "unaccept":
      return {"act": act, "done": self.accept_attempts(name, sel, undo=act == "unaccept")}
    if act == "cancel":
      r = self.cancel_attempts(name, sel)
      return {"act": act, "done": r["cancelled"], "jobs": r["jobs"]}
    if act == "delete":
      r = self.delete_attempts(name, sel, there=bool(there))
      return {"act": act, "done": r["deleted"], "kept": r["kept"]}
    if act == "never":
      r = self.never_points(name, sel, why or "")
      if r.get("error"):
        raise ValueError(r["error"])
      return {"act": act, "done": r["catches"]}
    s = self.points_study(name)
    rs, slots = self.chosen_slots(s, sel)
    named = sorted({int(i) for i in sel.get("attempts") or []})
    if named:  # (attempts named, an attempt's view: those only)
      ok = {"dont_count": lambda e, st: e["counts"], "count": lambda e, st: not e["counts"] and st == "completed", "fetch": lambda e, st: e.get("missing")}[act]
      ids = [a for a in named if ok(rs["attempts"][a], self.one("SELECT state FROM attempts WHERE id=?", (a,))["state"])]
    elif act == "dont_count":
      ids = [x["attempt"] for _, x in slots if x["attempt"]]
    elif act == "count":  # (of each its newest completed attempt that does not count)
      ids = [a for _, x in slots for a in [next((a for a in reversed(x["attempts"]) if rs["attempts"][a]["counts"] is False
                                                    and self.one("SELECT state FROM attempts WHERE id=?", (a,))["state"] == "completed"), None)]
             if a and not x["attempt"]]
    else:  # (fetch: the attempts with files missing)
      ids = [a for _, x in slots for a in x["attempts"] if rs["attempts"][a].get("missing")]
    if not ids:
      return {"act": act, "done": 0, **({"rows": []} if act == "fetch" and look else {})}
    if act == "fetch" and look:
      rows = self.q(f"SELECT id, target, slug, rep, dir, fetching FROM attempts WHERE id IN ({','.join('?' * len(ids))}) ORDER BY target, slug, rep, id", tuple(ids))
      return {"act": act, "done": 0, "rows": [{"id": a["id"], "target": a["target"], "slug": a["slug"], "rep": a["rep"], "run_dir": a["dir"],
                                               "missing": rs["attempts"][a["id"]]["missing"], "fetching": a["fetching"]} for a in rows]}
    if act == "fetch":  # (their missing files, as Fetch copies them: runs/fetch.py)
      return {"act": act, "done": len(self.fetch_runs(name, ids)["runs"])}
    return {"act": act, "done": self.count_attempts(name, ids, off=act == "dont_count")}


def slot_shown(x: dict) -> dict:
  """A repeat as the page has it: what it needs of it only (6,000 of them in a study)."""
  out = {"rep": x["rep"], "state": x["state"]}
  if x["warm"]:
    out["warm"] = True
  for k in ("why", "attempt", "newest"):
    if x[k] is not None:
      out[k] = x[k]
  if len(x["attempts"]) > 1 or (x["attempts"] and x["attempts"][0] not in (x["attempt"], x["newest"])):
    out["attempts"] = x["attempts"]
  return out


def axes_of(s, points: list[dict]) -> list[str]:
  """The names of the values of the study's data points, in the order of its axes, step last (code and variant: of several)."""
  names = list(dict.fromkeys(k for p in points for k in p["values"]))
  first = [k for k in getattr(s, "axes", {}) if k in names and k != "step"]
  return [*first, *(k for k in names if k not in first and k != "step"), *(["step"] if "step" in names else [])]


def job_times_of(given) -> str | None:
  """Run…'s time limit of each job as the page sends it ("4:00:00"; "" or None: the study's longest job of each machine)."""
  if given is not None and not isinstance(given, str):
    raise ValueError("job_time: the time limit of each job (e.g. \"4:00:00\"), or \"\": the study's")
  return given or None


def count_of(xs) -> dict:
  out: dict = {}
  for x in xs:
    out[x] = out.get(x, 0) + 1
  return out
