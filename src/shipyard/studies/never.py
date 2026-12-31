"""Never run ([[never]]): points a machine will not take (sbatch refuses them: QOSMaxNodePerJobLimit), a rule each: the
machine (as the matrix names it: MACHINE%ENV, the machine, its environment, by id or title; none: every one), a condition
over the point's values (when = "nodes >= 32", as an output file's) and why. Try and Run leave them out; the runs there are
of them stay as they are."""

from __future__ import annotations
import json
import re

from ..params import value_text
from .when import NUMBER, WhenError

NEVER_KEYS = {"machine", "when", "why"}
NEVER_WHY = "never run"  # (a rule without why: what is said)


def never_text(v) -> str:
  """A value of a point as a condition writes it: a number as it is, else a text in quotes (a grid too: "64x64x64x128")."""
  if isinstance(v, (int, float)) and not isinstance(v, bool):
    return value_text(v)
  t = value_text(v)
  return t if NUMBER.fullmatch(t) else json.dumps(t)


def never_when(values: dict, names) -> str:
  """The condition that catches a point only: each of its values names (those its runs go through) == its value."""
  return " and ".join(f"{n} == {never_text(values[n])}" for n in names if n in values and values[n] is not None)


def never_when_of(points) -> str:
  """The condition that catches these points only ([(values, names)], of one machine, in the plan's order): of one, its
  values; of points that differ in one value only, the others' == and that one in [its values] (nodes in [32, 64]); else
  each point's, or'ed."""
  if len(points) == 1:
    return never_when(*points[0])
  names = list(dict.fromkeys(n for _, ns in points for n in ns))
  col = {n: [never_text(v[n]) if v.get(n) is not None else None for v, _ in points] for n in names}
  differ = [n for n in names if len(set(col[n])) > 1]
  if len(differ) == 1 and not any(None in c for c in col.values()):
    return " and ".join(f"{n} in [{', '.join(dict.fromkeys(col[n]))}]" if n in differ else f"{n} == {col[n][0]}" for n in names)
  return " or ".join(f"({w})" if " and " in w else w for w in dict.fromkeys(never_when(*p) for p in points))


class StudyNever:
  """Study: its rules of points never run."""

  def check_never(self, rows, cfg) -> list[dict]:
    """[[never]] read: [{machine, when (When or None), why, targets (those of the study the machine names; one it names
    none of: none, said in never_warnings, not an error: a machine renamed in the configuration)}]."""
    if not isinstance(rows, list):
      raise ValueError(f"{self.name}: [[never]] machine, when, why (points never run)")
    targets = list(dict.fromkeys(t for c in self.codes for ts in self.targets_of[c].values() for t in ts))
    out = []
    for n, x in enumerate(rows, 1):
      if not isinstance(x, dict) or set(x) - NEVER_KEYS or not all(isinstance(v, str) for v in x.values()):
        raise ValueError(f"{self.name}: [[never]] {n}: machine, when, why (texts)")
      m, w, why = (str(x.get(k) or "").strip() for k in ("machine", "when", "why"))
      if not m and not w:
        raise ValueError(f"{self.name}: never run {n}: a machine or a condition (when = \"nodes >= 32\"), else it is every point")
      out.append({"machine": m, "when": self.make_when(w, f"{self.name}: never run {n}: when") if w else None, "why": why,
                  "targets": [t for t in targets if not m or self.names_target(m, t, cfg)]})
    return out

  @staticmethod
  def names_target(m, t, cfg) -> bool:
    """Whether a rule's machine names target t: it, its machine or its environment (any part, as the filter), by id or title."""
    mach, _, env = t.partition("%")
    words = {t, mach, env, cfg.target_title(t), cfg.title("machines", mach)} - {""}
    return m.casefold() in {w.casefold() for w in words}

  def never_why(self, target, env) -> str | None:
    """Why a point (env: its names, when_env) on target is never run: the first rule that catches it (its why, else
    NEVER_WHY); None: none does. A condition not known there, or that cannot be worked out there: it does not."""
    for x in self.never:
      if target not in x["targets"]:
        continue
      try:
        hit = x["when"] is None or x["when"].test(env) is True
      except WhenError:
        hit = False
      if hit:
        return x["why"] or NEVER_WHY
    return None

  def never_warnings(self) -> list[str]:
    """A rule whose machine is none of the study's: it catches nothing."""
    return [f"never run {n}: machine {x['machine']!r} is none of the study's: it catches nothing (renamed?)"
            for n, x in enumerate(self.never, 1) if not x["targets"]]


def never_rows(rows) -> list[dict]:
  """The form's rules (machine, when, why) as [[never]] (one without machine and condition: left out, as an empty row)."""
  out = []
  for x in rows or []:
    if not isinstance(x, dict):
      continue
    item = {k: re.sub(r"[\r\n]+", " ", str(x.get(k) or "")).strip() for k in ("machine", "when", "why")}  # (one line each)
    if item["machine"] or item["when"]:
      out.append({k: v for k, v in item.items() if v})
  return out
