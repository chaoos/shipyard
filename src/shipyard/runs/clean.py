"""Clean up… of a study of data points: the attempts that ended and do not count, away (of the repeats chosen, else of the
whole study). Never the one that counts, nor one under way. By kind (its state; completed ones that do not count:
replaced, only where another counts), and by the repeat it is of: one that has an attempt that counts (its result is
there: fixed), or not (open: the repeat is to do again once they are gone, their errors with them); of the whole study also
the attempts of data points it no longer has (gone)."""

from __future__ import annotations
import os
from pathlib import Path
from typing import TYPE_CHECKING

from .follow import ATT_FINAL

if TYPE_CHECKING:
  from ..studies import Study

# the kinds in the order Clean up… lists them (an attempt's state; replaced: completed, not counting, another counts)
CLEAN_KINDS = ("failed", "timeout", "oom", "node_fail", "preempted", "lost", "submission failed", "cancelled", "not run", "replaced")
BUCKETS = ("fixed", "open", "gone")


def dir_bytes(d: Path) -> int:
  """The bytes of the files below a directory (none: 0)."""
  n = 0
  for top, _, files in os.walk(d):
    for f in files:
      try:
        n += os.lstat(os.path.join(top, f)).st_size
      except OSError:
        pass
  return n


class Cleaning:
  """Yard: Clean up… of a study of data points."""

  def clean_candidates(self, s: Study, sel: dict | None) -> list[tuple[dict, str, str]]:
    """[(attempt row, kind, bucket)] Clean up… could delete of a selection (None or {}: the whole study, the attempts of data
    points it no longer has too); of attempts named (an attempt's view, a Run), those only."""
    rs, slots = self.chosen_slots(s, sel or {})
    named = {int(i) for i in (sel or {}).get("attempts") or []}
    picks = {}
    for _, x in slots:
      for aid in x["attempts"]:
        if aid != x["attempt"] and (not named or aid in named):
          picks[aid] = "fixed" if x["attempt"] else "open"
    whole = not any(v for k, v in (sel or {}).items())
    for aid in rs["gone"] if whole else ():
      picks[aid] = "gone"
    if not picks:
      return []
    rows = self.q(f"SELECT * FROM attempts WHERE id IN ({','.join('?' * len(picks))}) ORDER BY id", sorted(picks))
    out = []
    for a in rows:
      if a["state"] not in ATT_FINAL:  # (under way: never)
        continue
      b = picks[a["id"]]
      if a["state"] == "completed":  # (a result: only where another counts, or of a data point gone)
        if b == "open":
          continue
        kind = "replaced"
      else:
        kind = a["state"]
      out.append((a, kind, b))
    return out

  def clean_look(self, name, sel: dict | None = None) -> dict:
    """What Clean up… would delete: {kinds: [{kind, fixed: {n, bytes}, open: {…}, gone: {…}}] (CLEAN_KINDS' order, those
    there are), whole: of the whole study (gone offered)}; bytes: of their files here."""
    s = self.points_study(name)
    by = {}
    for a, kind, b in self.clean_candidates(s, sel):
      e = by.setdefault(kind, {k: {"n": 0, "bytes": 0} for k in BUCKETS})[b]
      e["n"] += 1
      e["bytes"] += dir_bytes(self.attempt_local(s, a))
    return {"kinds": [{"kind": k, **by[k]} for k in CLEAN_KINDS if k in by], "whole": not any(v for v in (sel or {}).values())}

  def clean_attempts(self, name, sel: dict | None, kinds, open_too=False, gone=False, there=False) -> dict:
    """Clean up…: the attempts of the kinds given that ended and do not count, of repeats one of whose attempts counts (open_too:
    of the others too: to do again), of data points the study no longer has (gone: of the whole study only); their files
    here (there: on the machines too), rows, history. {deleted, bytes}."""
    kinds = set(kinds or ())
    bad = kinds - set(CLEAN_KINDS)
    if bad:
      raise ValueError(f"no such kind: {', '.join(sorted(bad))} (one of {', '.join(CLEAN_KINDS)})")
    s = self.points_study(name)
    ok = {"fixed", *(["open"] if open_too else []), *(["gone"] if gone else [])}
    rows = [(a, k) for a, k, b in self.clean_candidates(s, sel) if k in kinds and b in ok]
    size = sum(dir_bytes(self.attempt_local(s, a)) for a, _ in rows)
    said = {}
    for _, k in rows:
      said[k] = said.get(k, 0) + 1
    ids = self.drop_attempts(s, [a for a, _ in rows], there, "cleaned up", {"kinds": said}) if rows else []
    return {"deleted": len(ids), "bytes": size, "kinds": said}
