"""The value existing runs had of a name the study varies since (Q = 1): asked when it is added in the form, given or
changed later, kept with each run (runs.assumed), its own values as they ran. Never guessed."""

from __future__ import annotations
import json
from collections import defaultdict
from typing import TYPE_CHECKING

from ..common import FieldError, log
from ..params import value_text
from ..studies import parse_list
from .states import LEAD, key_values, own_names, own_value

if TYPE_CHECKING:
  from ..studies import Study


class Assuming:
  """Yard: what the runs of before are taken to have had of the values added since."""

  @staticmethod
  def assumed_values(s: Study, values, strict=True) -> dict:
    """What runs had, as typed or as values ({NAME: one value; None or '': not known}), as the study's own value where
    it has it (else as a value typed in the form): {NAME: value or None}. A name the study does not vary: an error, or
    (strict no) left out, as one not known."""
    axes, out = {k: v for k, v in s.all_values().items() if k not in LEAD}, {}
    for n, v in (values or {}).items():
      empty = v is None or not str(v).strip()
      if n not in axes:
        if strict:
          raise ValueError(f"{s.name}: {n} is not one of what varies ({', '.join(axes) or 'nothing does'})" + (
            ": a run's code and variant are known" if n in LEAD else ""))
        continue
      if empty:
        if strict:
          out[n] = None
        continue
      v, why = v.strip() if isinstance(v, str) else v, f"{n}: what the runs there are had"
      out[n] = own_value(axes[n], v)
      if isinstance(v, str) and not any(out[n] == a for a in axes[n]):  # (not one of its values: they are of no point then, until it is)
        try:
          vs = parse_list(v)
        except ValueError as e:
          raise FieldError(f"{why}: {e}", ["had", n], "varies") from None
        if len(vs) != 1:
          raise FieldError(f"{why}: one value, not {v} (others of some of them: Runs, Give them a value…)", ["had", n], "varies")
        out[n] = own_value(axes[n], vs[0])
    return out

  def assume(self, name, values, runs=None, batch=None) -> dict:
    """The runs of a study (ids runs, those of batch; None: all that lack the name and were given none yet) taken to
    have had the values ({NAME: value; None or '': not known again}), at once, the results anew. A run that has its
    own value of a name keeps it: named, an error. {runs: how many changed, ids, now: {what they are now (run_states'
    current; not run: none): how many}, gone: {why: how many} of those still not in the study}."""
    s = self.study(name)
    values = self.assumed_values(s, values)
    if not values:
      raise ValueError("which value? NAME=VALUE")
    if batch is not None:
      self.batch_of(s, batch)
    with self.lock:
      rows = self.q("SELECT id, pkey, points, assumed, batch FROM runs WHERE study=?", (s.name,))
      if runs is not None:
        want = {int(x) for x in runs}
        if bad := want - {r["id"] for r in rows} or not want:
          raise ValueError(f"{s.name}: no run {', '.join(map(str, sorted(bad))) if want else 'named'}")
        rows = [r for r in rows if r["id"] in want]
      if batch is not None:
        rows = [r for r in rows if r["batch"] == int(batch)]
      changed = []
      for r in rows:
        own, had = own_names(r), json.loads(r["assumed"] or "{}")
        if runs is not None and (mine := [n for n in values if n in own]):
          raise ValueError(f"run {r['id']} has its own {', '.join(mine)}: it stays as it ran")
        new = {n: v for n, v in values.items() if n not in own and (runs is not None or batch is not None or v is None or n not in had)}
        if self.set_assumed(r, {**had, **new}):
          changed.append(r["id"])
    if changed:
      had = ", ".join(f"{n} = {'(not known)' if v is None else value_text(v)}" for n, v in values.items())
      log.info(f"study {s.name}: {len(changed)} run(s) taken to have had {had}")
      self.write_results(s)
      self.changed()
      self.event("assume", "study", s.name, f"{f'run {changed[0]}' if len(changed) == 1 else f'{len(changed)} runs'} taken to have had {had}",
                 {"runs": changed, **({"batch": int(batch)} if batch is not None else {})}, of=self.runs_about(changed, s.code))
    now, gone, states = defaultdict(int), defaultdict(int), self.run_states(s) if changed else {}
    for i in changed:
      now[states[i]["current"] or "not run"] += 1
      if states[i]["gone"]:
        gone[states[i]["gone"]] += 1
    return {"runs": len(changed), "ids": changed, "now": dict(now), "gone": dict(gone)}

  def set_assumed(self, r, values: dict) -> bool:
    """A run (row) taken to have had the values (None: not known); whether that changed it."""
    values = {n: v for n, v in values.items() if v is not None}
    v = json.dumps(values, sort_keys=True) if values else None
    return bool(self.x("UPDATE runs SET assumed=? WHERE id=? AND assumed IS NOT ?", (v, r["id"], v))[1])

  def assume_saved(self, name, values: dict, renamed=None) -> int:
    """As the study is saved: what its runs were given of a name follows it (renamed: {old: new}); every run that lacks
    a name added (values: assumed_values) taken to have had that. How many were given one."""
    renamed = {str(a): str(b) for a, b in (renamed or {}).items() if a != b}
    n = 0
    with self.lock:
      for r in self.q("SELECT id, pkey, points, assumed FROM runs WHERE study=?", (name,)) if values or renamed else []:
        had, own = json.loads(r["assumed"] or "{}"), own_names(r)
        moved = {renamed[k]: v for k, v in had.items() if k in renamed}
        had = {**{k: v for k, v in had.items() if k not in renamed and k not in moved}, **moved}
        new = {k: v for k, v in values.items() if k not in own}
        self.set_assumed(r, {**had, **new})
        n += bool(new)
    return n

  def runs_had(self, name) -> dict:
    """What the form asks about the runs there are, when a value is added: {runs: [{names: those of a run's point,
    more: of a run of several points those of its points, n: how many runs have just these}], given: {NAME: what some
    were given of it before}}."""
    n, given = defaultdict(int), defaultdict(list)
    for r in self.q("SELECT pkey, points, assumed FROM runs WHERE study=? ORDER BY id", (name,)):
      key = frozenset(key_values(r["pkey"])[0])
      n[(key, frozenset(own_names(r) - key) if r["points"] else None)] += 1
      for k, v in json.loads(r["assumed"] or "{}").items():
        if k not in key and value_text(v) not in given[k]:
          given[k].append(value_text(v))
    return {"runs": [{"names": sorted(k), "more": None if more is None else sorted(more), "n": x} for (k, more), x in n.items()], "given": {k: v for k, v in given.items() if v}}

  def runs_lacking(self, name) -> list[dict]:
    """The runs that lack a value the study varies since they ran (also those given one): [{id, target, slug, state,
    batch, lacks: {NAME: what it was given, or None}, current, gone}]."""
    s = self.study(name)
    states = self.run_states(s)
    return [{"id": r["id"], "target": r["target"], "slug": r["slug"], "state": r["state"], "batch": r["batch"], **{k: states[r["id"]][k] for k in ("lacks", "current", "gone")}}
            for r in self.q("SELECT * FROM runs WHERE study=? ORDER BY target, COALESCE(queued, 0), id", (s.name,)) if states[r["id"]]["lacks"]]
