"""What a step's data points took (Settings → Steps, its time's Times…; a data point's tab): on each machine and
environment, the time of each attempt that completed, or ran out of its time, a warm-up or a repeat; to choose a step's
time limit by. Of no attempt there: none (the page says it never ran there). And each attempt's own limit, of those made
before shipyard kept it (fill_limits)."""

from __future__ import annotations
import json
import tomllib

from ..hub import NotFound
from ..studies.steps import step_limit
from ..studies.values import time_hours

TIMED = ("completed", "timeout")  # (the states whose time says how long it takes: done, or at least its limit)


def time_seconds(t) -> float:
  return (time_hours(t) or 0) * 3600


class StepTimes:
  """Yard: a step's times."""

  def fill_limits(self) -> None:
    """(once: a database opened whose attempts have had no limit_s till now) The time limit of each, its step's in the
    study's version its Run was made of; not of the jobs that were runs of before."""
    steps, limits = {}, []
    for a in self.q("SELECT t.id, t.settings, t.warm, t.point, v.files FROM attempts t JOIN jobs j ON j.id = t.job JOIN versions v ON v.id = t.settings "
                    "WHERE t.limit_s IS NULL AND j.old_run IS NULL"):
      if a["settings"] not in steps:
        try:
          steps[a["settings"]] = {x["name"]: x for x in tomllib.loads(self.history_files(a).get("study.toml", "")).get("step", [])}
        except (tomllib.TOMLDecodeError, KeyError, TypeError):
          steps[a["settings"]] = {}
      st = steps[a["settings"]].get((json.loads(a["point"] or "{}") or {}).get("step"))
      try:
        limits.append((time_seconds(step_limit(st, bool(a["warm"]))), a["id"]))
      except (KeyError, TypeError, ValueError):  # (no such step in it, or a time that is none: not known)
        pass
    with self.lock:
      self.db.executemany("UPDATE attempts SET limit_s=? WHERE id=?", limits)
      self.db.commit()

  def step_times(self, name, step="", key="") -> dict:
    """{name, step, key, slug (of key), limit (the step's time: "00:00:00": none of its own), targets: [{target, points (of
    it there, of the step or the data point), samples: [{id, s, warm, rep, slug, state}]}] (a target of the study's with a
    data point of it, or an attempt), of every data point of step, or of the data point key (its step: step)}."""
    s = self.points_study(name)
    points, _ = self.data_points(s)
    if key:
      mine = [p for p in points if p["key"] == key]
      if not mine:
        raise NotFound(f"{name}: no data point {key}")
      step = mine[0]["step"]
    elif not any(x["name"] == step for x in s.steps):
      raise NotFound(f"{name}: no step {step}")
    else:
      mine = [p for p in points if p["step"] == step]
    by: dict = {}
    for p in mine:
      by.setdefault(p["target"], {"target": p["target"], "points": 0, "samples": []})["points"] += 1
    q = ("SELECT id, target, pkey, slug, point, rep, warm, state, elapsed FROM attempts WHERE study=? AND elapsed > 0 AND state IN "
         f"({', '.join('?' * len(TIMED))})" + (" AND pkey=?" if key else "") + " ORDER BY id")
    for a in self.q(q, (s.name, *TIMED, *([key] if key else []))):
      if not key and (json.loads(a["point"] or "{}") or {}).get("step") != step:
        continue
      t = by.setdefault(a["target"], {"target": a["target"], "points": 0, "samples": []})
      t["samples"].append({"id": a["id"], "s": a["elapsed"], "warm": bool(a["warm"]), "rep": a["rep"], "slug": a["slug"], "state": a["state"]})
    st = next((x for x in s.steps if x["name"] == step), None)
    return {"name": s.name, "step": step, "key": key or None, "slug": mine[0]["slug"] if key else None,
            "limit": st["time"] if st else None, "warm_limit": step_limit(st, True) if st else None, "targets": [by[t] for t in sorted(by)]}
