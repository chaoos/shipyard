"""Points never run (the study's [[never]], studies/never.py): those of the plan a rule catches, a rule made from a run's
point (its machine and its values: that point only, to widen before it is saved), or of many (chosen on the page: a rule per
machine), added to study.toml as it is."""

from __future__ import annotations
import tomllib
from typing import TYPE_CHECKING

from ..forms import toml_value
from ..studies import never_when, never_when_of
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

  def never_drafts(self, name, cells, runs=()) -> list[dict]:
    """The rules that catch these points only (cells: [[target, slug of the plan]]), one per machine in the plan's order:
    {machine, when (never_when_of its points), why (of a run of these sbatch refused, runs: [ids], what it said)}."""
    s = self.study(name)
    try:
      want = {(str(t), str(p)) for t, p in cells}
    except (TypeError, ValueError):
      raise ValueError("cells: [[target, point]]") from None
    by, seen = {}, set()
    for r in self.runs_of(s)[0]:
      k = (r["target"], r["point"]["slug"])
      if k in want and k not in seen:
        seen.add(k)
        by.setdefault(r["target"], []).append((r["point"]["values"], r["point"].get("axes") or {}))
    if not want or want - seen:
      t, p = min(want - seen) if want else ("", "")
      raise ValueError(f"{s.name}: no point {p} on {t}" if want else f"{s.name}: choose the points on their machines")
    why = {}
    ids = [int(x) for x in runs or ()]
    for row in self.q(f"SELECT target, error FROM runs WHERE study=? AND id IN ({','.join('?' * len(ids))}) ORDER BY id", (s.name, *ids)) if ids else []:
      if row["target"] in by and refused(row["error"]):
        why.setdefault(row["target"], refused_why(row["error"]))
    return [{"machine": t, "when": never_when_of(ps), "why": why.get(t, "")} for t, ps in by.items()]

  def add_never(self, name, rule: dict, dry=False, base=None, force=False) -> dict:
    """A rule of points never run added to the study's study.toml as it is (its comments stay), a version of its own; dry:
    nothing written. {catches: how many of its points on their machines it catches (of a run of several points: all of
    them), points: the first of them ("TARGET SLUG"), some: runs some of whose points only, of: of how many, error (dry:
    what is wrong with it), base (saved: the study's now)}."""
    out = self.add_nevers(name, [rule], dry, base, force)
    return {k: v for k, v in out.items() if k not in ("each", "at")}

  def add_nevers(self, name, rules: list, dry=False, base=None, force=False, cells=None) -> dict:
    """Rules of points never run added to study.toml as it is, in one version (add_never's, of them together); each: [what
    each alone catches]; at: of an error, which of them; chosen (cells: [[target, slug]]): how many of those they catch."""
    items = [{k: " ".join(str((x if isinstance(x, dict) else {}).get(k) or "").split("\n")).strip() for k in ("machine", "when", "why")} for x in rules or []]
    if not items:
      raise ValueError(f"{name}: no rule")
    f, _ = self.study_entry(name)
    raw0 = raw = f.read_text()
    for item in items:
      raw = (raw if raw.endswith("\n") or not raw else raw + "\n") + "\n[[never]]\n" + "".join(f"{k} = {toml_value(v)}\n" for k, v in item.items() if v)
    try:
      had = len(tomllib.loads(raw0).get("never") or [])
    except tomllib.TOMLDecodeError:
      had = 0
    slugs = {}
    try:
      with self.raw_study(name, raw) as s:
        runs = self.runs_of(s)[0]
        ours = s.never[-len(items):]
        each = []
        for x in ours:  # (what each catches alone)
          s.never = [x]
          each.append(self.never_slots(runs, self.never_of(s, runs)))
        s.never = ours
        full, some = self.never_slots(runs, self.never_of(s, runs))
    except ValueError as e:
      if not dry:
        raise
      msg, pre = str(e), f"{name}: never run "
      if not msg.startswith(pre):
        return {"error": msg}
      n, _, why = msg[len(pre):].partition(": ")
      return {"error": why or msg, **({"at": int(n) - had - 1} if n.isdigit() and 0 <= int(n) - had - 1 < len(items) else {})}
    for r in runs:
      slugs.setdefault((r["target"], r["point"]["key"]), r["point"]["slug"])
    named = lambda xs: [f"{t} {slugs[(t, k)]}" for t, k in list(xs)[:10]]
    out = {"catches": len(full), "points": named(full), "some": len(some), "of": len(slugs),
           "each": [{"catches": len(a), "points": named(a), "some": len(b)} for a, b in each]}
    if cells is not None:
      want = {(str(c[0]), str(c[1])) for c in cells}
      out["chosen"] = sum((t, slugs[(t, k)]) in want for t, k in full)
    if not dry:
      out["base"] = self.save_study_raw(name, raw, base=base, force=force, origin="never run")["base"]
    return out
