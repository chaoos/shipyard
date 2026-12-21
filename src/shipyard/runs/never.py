"""Points never run (the study's [[never]], studies/never.py): those of the plan a rule catches, a rule made from a run's
point (its machine and its values: that point only, to widen before it is saved), or of many (chosen on the page: a rule per
machine), added to study.toml as it is."""

from __future__ import annotations
import tomllib
from typing import TYPE_CHECKING

from ..forms import toml_value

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
