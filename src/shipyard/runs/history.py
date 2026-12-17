"""A run's history: each state it went through, with its time, and what was done with it. The database writes it
(common.TRIGGERS: run_events); what changes no row of the run is written here (run_event). The batch's and the builds'
are joined when it is read: they are theirs, not the run's."""

from __future__ import annotations
import json
import time

from ..hub import NotFound
from .helpers import UNDER_WAY


def counts_of(text) -> str:
  """Of which points a run counts or does not (dont_count, do_count): '' all of them."""
  try:
    v = json.loads(text) if isinstance(text, str) else text
  except ValueError:
    return ""
  return f" (of the points {', '.join(map(str, v))})" if isinstance(v, list) else ""


def fetched_of(text) -> str:
  """What a Fetch said (runs.fetched, as it was then): of the last one, how many of each."""
  try:
    got = list(json.loads(text or "{}").values())
  except ValueError:
    return "fetched"
  at = max((x.get("at") or 0 for x in got), default=0)
  said: dict[str, int] = {}
  for x in got:
    if (x.get("at") or 0) == at:
      said[x.get("what") or "?"] = said.get(x.get("what") or "?", 0) + 1
  return "fetched" + (": " + ", ".join(f"{n} {w}" for w, n in said.items()) if said else "")


def assumed_of(text) -> str:
  try:
    v = json.loads(text) if text else {}
  except ValueError:
    v = {}
  return f"taken to have had {', '.join(f'{k} = {x}' for k, x in v.items())}" if v else "taken to have had nothing any more"


def build_ids(r) -> set[int]:
  """The builds a run ran with (runs.builds of one of several, runs.build): known once it is submitted."""
  try:
    return {int(i) for i in [*json.loads(r["builds"] or "{}").values(), r["build"]] if i}
  except (ValueError, TypeError, AttributeError):
    return set()


def event_say(e, run, batch) -> str:
  """An event in words."""
  w, t = e["what"], e["text"]
  if w == "asked":
    b = f": {'Try' if batch['kind'] == 'try' else 'Run'} #{batch['id']}" if batch else ""
    return f"asked for by you{b}" + (" (not to count)" if batch and not batch["counts"] else "")
  if w == "waiting":
    ids = sorted(build_ids(run))
    return f"waiting {t}" if t else "waiting for its build" + (f" ({', '.join(f'build {i}' for i in ids)})" if ids else "")
  if w == "submitting":
    return "submitting"
  if w == "submitted":
    return "submitted" + (f": job {run['job']}" if run["job"] else "")
  if w == "running":
    return f"running on {t}" if t else "running"
  if w == "copied back":
    return "copied back" + (f": {t} file{'' if str(t) == '1' else 's'}" if t is not None else "")
  if w == "fetched":
    return fetched_of(t)
  if w == "to count":
    return "to count, though its Try or Run does not" + counts_of(t)
  if w == "not to count":
    return "not to count" + counts_of(t)
  if w == "as its batch":
    return "counts as its Try or Run does again"
  if w == "assumed":
    return assumed_of(t)
  if w == "dir gone":
    return "its directory on the machine is another run's now"
  if w == "accepted":
    return "accepted as current"
  if w == "not accepted":
    return "no longer accepted as current"
  if w == "cancel asked":
    return "cancel asked for by you"
  return f"{w}: {t}" if t else w


class RunHistory:
  """Yard: a run's history."""

  def run_event(self, ids, what: str, text=None) -> None:
    """What happened to the runs that changes no row of theirs (cancel asked: the state follows once Slurm says it)."""
    if ids:
      now = time.time()
      self.x(f"INSERT INTO run_events (run, at, seen, what, text) VALUES {', '.join(['(?, ?, ?, ?, ?)'] * len(ids))}",
             [v for i in ids for v in (i, now, now, what, text)])

  def run_history(self, run_id) -> list[dict]:
    """[{at, seen, what, text, say: in words, known: False (a run of before: what was kept of it, not each state), build:
    {id, state} (a build it ran with, ended after it was asked for), batch}], in the order seen (not sorted by time: a
    machine's clock is not this one's). A run of before (no event 'asked'): lines of its times kept, for what was
    before its first event."""
    rows = self.q("SELECT * FROM runs WHERE id=?", (run_id,)) or self.q("SELECT * FROM runs WHERE id=(SELECT run FROM moves WHERE old_run=?)", (run_id,))
    if not rows:
      raise NotFound(f"No run {run_id}")
    r = rows[0]
    batch = (self.q("SELECT id, kind, counts FROM batches WHERE id=?", (r["batch"],)) or [None])[0] if r["batch"] else None
    evs = [{**e, "known": True} for e in self.q("SELECT at, seen, what, text FROM run_events WHERE run=? ORDER BY id", (r["id"],))]
    if not any(e["what"] == "asked" for e in evs):
      evs = self.history_kept(r, evs) + evs
    last = next((e for e in reversed(evs) if e["what"] == "running"), None)
    if last and r["started"]:  # (its start as known last: Slurm's, once it ended, where it was seen running by its own mark)
      last["at"] = r["started"]
    bids = build_ids(r)
    builds = self.q(f"SELECT id, state, started, finished FROM builds WHERE id IN ({','.join('?' * len(bids))}) AND finished IS NOT NULL "
                    "AND finished >= ? ORDER BY finished", (*bids, r["queued"] or 0)) if bids else []
    for b in builds:  # (where it was seen: before the first event seen after it ended)
      at = next((k for k, e in enumerate(evs) if (e["seen"] or e["at"] or 0) > b["finished"]), len(evs))
      took = f" ({fmt_secs(b['finished'] - b['started'])})" if b["started"] else ""
      evs.insert(at, {"at": b["finished"], "seen": b["finished"], "what": "build", "text": b["state"], "known": True,
                      "build": {"id": b["id"], "state": b["state"]}, "say": f"build {b['id']} {b['state']}{took}"})
    for e in evs:
      if "say" not in e:
        e["say"] = event_say(e, r, batch)
      if e["what"] == "asked" and batch:
        e["batch"] = batch
    return evs

  def history_kept(self, r, evs) -> list[dict]:
    """The lines of a run of before, from the times it kept: of what was before its first event (evs: those it has), and
    not among them."""
    out = [("asked", r["queued"], None), ("submitted", r["submitted"], None)]
    if r["started"]:
      out.append(("running", r["started"], r["nodelist"]))
    if r["finished"] and r["state"] not in UNDER_WAY:
      ex = str(r["exit_code"] or "")
      out.append((r["state"], r["finished"], r["error"] or (f"exit {ex.removesuffix(':0')}" if ex not in ("", "0", "0:0") else None)))
    try:
      copied, fetched = json.loads(r["copied"] or "null"), json.loads(r["fetched"] or "{}")
    except ValueError:
      copied, fetched = None, {}
    if r["copied_at"]:
      out.append(("copied back", r["copied_at"], len(copied) if isinstance(copied, dict) else None))
    if at := max((x.get("at") or 0 for x in fetched.values()), default=0):
      out.append(("fetched", at, r["fetched"]))
    before, had = min((e["seen"] for e in evs), default=None), {e["what"] for e in evs} - {"accepted"}  # (an event of it: not again)
    if had & {"submitting", "pending"}:
      had.add("submitted")
    took = {e["at"] for e in evs if e["what"] == "accepted"}
    out += [("accepted", a["at"], None) for a in self.q("SELECT at FROM accepted WHERE run=?", (r["id"],)) if a["at"] and a["at"] not in took]
    out = [x for x in out if x[1] and (before is None or x[1] < before) and x[0] not in had]
    late = {"fetched", "accepted"}  # (in the order it went: a time of Slurm is the machine's clock, in whole seconds)
    out = [x for x in out if x[0] not in late] + sorted((x for x in out if x[0] in late), key=lambda x: x[1])
    return [{"at": t, "seen": None, "what": w, "text": x, "known": False} for w, t, x in out]


def fmt_secs(s) -> str:
  s = max(0, s)
  return f"{round(s)}s" if s < 90 else f"{int(s // 60)}m {round(s % 60)}s" if s < 5400 else f"{int(s // 3600)}h {round(s / 60 % 60)}m"
