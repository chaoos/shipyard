"""Points never run (the study's [[never]], studies/never.py): those of the plan a rule catches, a rule made from a run's
point (its machine and its values: that point only, to widen before it is saved), added to study.toml as it is."""

from __future__ import annotations
from typing import TYPE_CHECKING

from ..forms import toml_value
from ..studies import never_when
from .helpers import refused, refused_why

if TYPE_CHECKING:
  from ..studies import Study


class Never:
  """Yard: points never run."""

  @staticmethod
  def never_of(s: Study, runs) -> dict:
    """{(target, a point's key): why} of the points of the plan (runs_of; of a run of several points: each of its points)
    a rule of the study catches."""
    out = {}
    for r in runs if s.never else []:
      subs = r["point"].get("subs")
      for k, x in enumerate(subs) if subs is not None else [(None, r["point"])]:
        if (r["target"], x["key"]) not in out:
          out[(r["target"], x["key"])] = s.never_why(r["target"], s.plan_when_env(r, k))
    return {k: v for k, v in out.items() if v is not None}

  @staticmethod
  def never_slots(runs, never: dict) -> tuple[dict, dict]:
    """Of the plan's points on their machines ((target, the key of a run's point)): those all of whose points are never run
    {slot: why}, and the runs of several points some of whose are {slot: {its point's slug: why}}."""
    full, some = {}, {}
    for r in runs:
      k, subs = (r["target"], r["point"]["key"]), r["point"].get("subs")
      hit = {x["slug"]: never[(k[0], x["key"])] for x in subs or [r["point"]] if (k[0], x["key"]) in never}
      if hit and len(hit) == len(subs or [1]):
        full[k] = next(iter(hit.values()))
      elif hit:
        some[k] = hit
    return full, some

  def never_draft(self, name, run=None, target=None, point=None) -> dict:
    """The rule that catches a point only (of a run: its machine and point now; else target and point, a slug of the
    plan): {machine, when (each value its runs go through == its value), why (of one sbatch refused: what it said)}."""
    s = self.study(name)
    why = ""
    if run is not None:
      row = self.one("SELECT * FROM runs WHERE id=? AND study=?", (int(run), s.name))
      if not row:
        raise ValueError(f"{s.name}: no run {run}")
      e = self.run_states(s, [row], self.runs_of(s)[0])[row["id"]]
      if e["run"] is None:
        raise ValueError(f"run {row['id']}: its point is no longer the study's ({e['gone']})")
      target, point, why = row["target"], e["run"]["point"]["slug"], refused_why(row["error"]) if refused(row["error"]) else ""
    r = next((x for x in self.runs_of(s)[0] if x["target"] == target and x["point"]["slug"] == point), None)
    if r is None:
      raise ValueError(f"{s.name}: no point {point} on {target}")
    p = r["point"]
    return {"machine": target, "when": never_when(p["values"], p.get("axes") or {}), "why": why}

  def add_never(self, name, rule: dict, dry=False, base=None, force=False) -> dict:
    """A rule of points never run added to the study's study.toml as it is (its comments stay), a version of its own; dry:
    nothing written. {catches: how many of its points on their machines it catches (of a run of several points: all of
    them), points: the first of them ("TARGET SLUG"), some: runs some of whose points only, of: of how many, error (dry:
    what is wrong with it), base (saved: the study's now)}."""
    item = {k: " ".join(str(rule.get(k) or "").split("\n")).strip() for k in ("machine", "when", "why")}
    f, _ = self.study_entry(name)
    raw = f.read_text()
    raw = (raw if raw.endswith("\n") or not raw else raw + "\n") + "\n[[never]]\n" + "".join(f"{k} = {toml_value(v)}\n" for k, v in item.items() if v)
    try:
      with self.raw_study(name, raw) as s:
        runs = self.runs_of(s)[0]
        s.never = s.never[-1:]  # (what it catches alone)
        full, some = self.never_slots(runs, self.never_of(s, runs))
    except ValueError as e:
      if not dry:
        raise
      msg, pre = str(e), f"{name}: never run "
      return {"error": msg[len(pre):].split(": ", 1)[-1] if msg.startswith(pre) else msg}
    out = {"catches": len(full), "points": [f"{t} {next(r['point']['slug'] for r in runs if (r['target'], r['point']['key']) == (t, k))}" for t, k in list(full)[:10]],
           "some": len(some), "of": len({(r["target"], r["point"]["key"]) for r in runs})}
    if not dry:
      out["base"] = self.save_study_raw(name, raw, base=base, force=force, origin="never run")["base"]
    return out
