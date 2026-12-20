"""What the page shows of a study of data points (../../docs/plan/40-data-points.md §5): its data points by target, each with
its repeats (a square each on the grid) and why each is as it is, the attempts behind them in brief, its Collects, and the
machines not connected that have repeats under way (what is last known of those is said as such)."""

from __future__ import annotations
from ..names import base_of
from .repeats import STATES, UNDER_WAY

OFFLINE = ("disconnected", "closed", "error")  # (a connection's states in which nothing of the machine is known now)


class PointsView:
  """Yard: a study of data points as the page shows it."""

  def points_view(self, name) -> dict:
    """{name, targets (in the study's order), axes (the names that vary, step last), steps, points: [{target, key, slug, values,
    step, code, variant, never, problem, slots: [{rep, warm, state, why, attempt (the one that counts), newest, attempts}],
    counts}], attempts: {id: {state, collect, job (the scheduler's id), rep, exit, finished, current, counts, why}}, gone:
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
                       "finished": a["finished"], "current": e["current"], "counts": e["counts"], "why": e["why"] or None}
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
    fetchable: [completed ones with files missing, not being fetched], verify: [], kind: "points"}."""
    rows = self.q("SELECT t.*, j.batch FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.study=?", (s.name,))
    hours = sum(a["node_hours"] or 0 for a in rows)
    try:
      rs = self.repeat_states(s, rows)
    except Exception as e:  # (not worked out: not done, its attempts by state)
      counts: dict = {}
      for a in rows:
        counts[a["state"]] = counts.get(a["state"], 0) + 1
      self.__dict__.setdefault("_summary", {})[s.name] = (None, {"done": False, "counts": counts}, None)
      return {"done": False, "counts": counts, "node_hours": hours, "error": str(e)}
    slots = [x for o in rs["points"].values() for x in o["slots"]]
    done = bool(slots) and all(x["state"] in ("collected", "never run") for x in slots) and any(x["state"] == "collected" for x in slots)
    counts = {k: rs["counts"][k] for k in STATES if rs["counts"].get(k)}
    outdated = sorted(x["newest"] for x in slots if x["state"] == "outdated" and x["newest"])
    fetch = [a["id"] for a in rows if a["state"] == "completed" and rs["attempts"][a["id"]].get("missing") and not a["fetching"]]
    out = {"done": done, "counts": counts}
    self.__dict__.setdefault("_summary", {})[s.name] = (None, out, {"outdated": outdated, "fetchable": fetch, "verify": [], "kind": "points"})
    return {**out, "node_hours": hours, "points": True}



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
