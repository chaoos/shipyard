"""A run's history: each state it went through, with its time, and what was done with it. The database writes it
(common.TRIGGERS: run_events); what changes no row of the run is written here (run_event). The batch's and the builds'
are joined when it is read: they are theirs, not the run's."""

from __future__ import annotations
import json
import time



def counts_of(text) -> str:
  """Of which points a run counts or does not (dont_count, do_count): '' all of them."""
  try:
    v = json.loads(text) if isinstance(text, str) else text
  except ValueError:
    return ""
  return f" (of the points {', '.join(map(str, v))})" if isinstance(v, list) else ""










class RunHistory:
  """Yard: a run's history."""

  def run_event(self, ids, what: str, text=None) -> None:
    """What happened to the runs that changes no row of theirs (cancel asked: the state follows once Slurm says it)."""
    if ids:
      now = time.time()
      self.x(f"INSERT INTO run_events (run, at, seen, what, text) VALUES {', '.join(['(?, ?, ?, ?, ?)'] * len(ids))}",
             [v for i in ids for v in (i, now, now, what, text)])




