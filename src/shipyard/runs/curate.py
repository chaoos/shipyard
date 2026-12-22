"""Curation of a study of data points (../../docs/plan/40-data-points.md §4), on any selection of repeats (sel: attempts,
points, on, values, states, collect): Rerun (a new attempt each, replacing the counted one once it succeeds), N more (more
slots), Count / Don't count (attempts, a Run), Accept as current, Fetch, Cancel (steps skipped; a job left with none,
scancel; a running step, scancel of the step), Delete (files here, on the machine if asked), Never run (rules)."""

from __future__ import annotations
import json
import shlex
import time
from collections import defaultdict
from typing import TYPE_CHECKING

from ..capture import MANIFEST as CAPTURES, parse_captures
from ..common import log
from ..events import batches_said
from ..names import base_of
from ..studies import never_when_of
from ..studies.errors import run_errors
from .follow import ATT_FINAL
from .helpers import on_target
from .repeats import UNDER_WAY
from .steps import last_round

if TYPE_CHECKING:
  from ..studies import Study


def attempts_said(ids) -> str:
  """'attempt #12', '3 attempts'."""
  return f"attempt #{ids[0]}" if len(ids) == 1 else f"{len(ids)} attempts"


class Curating:
  """Yard: what can be done to repeats and attempts of a study of data points."""

  def points_study(self, name) -> Study:
    s = self.study(name)
    if not s.data_points:
      raise ValueError(f"{name}: a study of runs (shipyard study convert {name} makes it one of data points)")
    return s

  def chosen_slots(self, s: Study, sel: dict, rs=None) -> tuple[dict, list]:
    """(repeat_states, [(data point key (target, key), slot)]) of a selection: attempts (their repeats), collect (its
    attempts'), points (slugs), on, values, states, slots ([[target, slug, rep]]: those repeats, as the page chooses them)."""
    rs = rs or self.repeat_states(s)
    exact = {(str(t), str(slug), int(rep)) for t, slug, rep in sel["slots"]} if sel.get("slots") is not None else None
    ids = set(sel.get("attempts") or [])
    if sel.get("collect"):
      ks = list(sel["collect"])
      ids |= {r["id"] for r in self.q(f"SELECT t.id FROM attempts t JOIN jobs j ON j.id = t.job WHERE t.study=? AND j.batch IN ({','.join('?' * len(ks))})", (s.name, *ks))}
      if not ids:
        raise ValueError(f"{s.name}: no attempt of Run {', '.join(f'#{k}' for k in ks)}")
    out, found = [], set()
    for k, o in rs["points"].items():
      p = o["point"]
      if not on_target(k[0], sel.get("on")) or (sel.get("points") and p["slug"] not in sel["points"]):
        continue
      if sel.get("values") and any(str(p["values"].get(n)) not in {str(v) for v in vs} for n, vs in sel["values"].items()):
        continue
      for x in o["slots"]:
        if exact is not None and (k[0], p["slug"], x["rep"]) not in exact:
          continue
        if (ids or sel.get("attempts") is not None) and not ids & set(x["attempts"]):
          continue
        found |= ids & set(x["attempts"])
        if sel.get("states") and x["state"] not in sel["states"]:
          continue
        out.append((k, x))
    if sel.get("attempts") and set(sel["attempts"]) - found - set(rs["gone"]):
      ids = sorted(set(sel["attempts"]) - found - set(rs["gone"]))
      known = {a for o in rs["points"].values() for x in o["slots"] for a in x["attempts"]}
      what = "not of the data points chosen" if set(ids) <= known else "of no data point of the study"
      raise ValueError(f"{s.name}: attempt {', '.join(f'#{i}' for i in ids)} {what}")
    return rs, out

  def chosen_attempts(self, s: Study, sel: dict, which="all") -> list[dict]:
    """The attempts of a selection: of the repeats chosen (which: all their attempts, counted: the one that counts, newest),
    the attempts named themselves."""
    rs, slots = self.chosen_slots(s, sel)
    ids = set()
    named = set(sel.get("attempts") or [])
    for _, x in slots:
      if named:
        ids |= named & set(x["attempts"])
      elif which == "counted":
        ids |= {x["attempt"]} if x["attempt"] else set()
      elif which == "newest":
        ids |= {x["newest"]} if x["newest"] else set()
      else:
        ids |= set(x["attempts"])
    ids |= named & set(rs["gone"])
    return self.q(f"SELECT * FROM attempts WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", sorted(ids)) if ids else []

  # a new attempt
  def rerun(self, name, sel: dict, note=None) -> dict:
    """Rerun… of the repeats chosen (not under way): a new attempt each (collect_study), replacing the counted one once it
    succeeds."""
    s = self.points_study(name)
    _, slots = self.chosen_slots(s, sel)
    chosen = [(*k, x["rep"]) for k, x in slots if x["state"] not in ("queued", "running")]
    if not chosen:
      raise ValueError(f"{name}: no repeat chosen to run again (those under way are not)")
    return self.collect_study(name, note=note, chosen=chosen, as_="rerun")

  def more(self, name, sel: dict, n=1, note=None) -> dict:
    """N more… of the data points chosen: n more slots each, run at once."""
    if not isinstance(n, int) or n < 1:
      raise ValueError("more: how many (1 or more)")
    s = self.points_study(name)
    rs, slots = self.chosen_slots(s, {k: v for k, v in sel.items() if k != "states"})
    keys = list(dict.fromkeys(k for k, _ in slots))
    if not keys:
      raise ValueError(f"{name}: no data point chosen")
    chosen = [(*k, len(rs["points"][k]["slots"]) + i) for k in keys for i in range(1, n + 1)]
    return self.collect_study(name, note=note, chosen=chosen, as_="more")

  # what counts
  def count_attempts(self, name, ids, off=False) -> int:
    """Count / Don't count these attempts (count: also of a Run not to count): how many changed (those so already: not)."""
    s = self.points_study(name)
    ids = [int(i) for i in ids]
    rows = self.q(f"SELECT id, dont_count, do_count FROM attempts WHERE study=? AND id IN ({','.join('?' * len(ids))})", (s.name, *ids)) if ids else []
    if len(rows) < len(set(ids)):
      raise ValueError(f"{name}: no attempt {', '.join(f'#{i}' for i in sorted(set(ids) - {r['id'] for r in rows}))}")
    to = (1 if off else None, None if off else 1)
    ids = [r["id"] for r in rows if (r["dont_count"], r["do_count"]) != to]
    if not ids:
      return 0
    with self.lock:
      for i in ids:
        self.db.execute("UPDATE attempts SET dont_count=?, do_count=? WHERE id=?", (*to, i))
      self.db.commit()
    self.changed()
    self.write_results(s)
    self.event("dont_count" if off else "count", "study", s.name, ("not to count: " if off else "to count: ") + attempts_said(ids), {"runs": ids},
               of=self.runs_about(ids, s.code))
    return len(ids)

  def count_collect(self, name, bid, off=False) -> None:
    """A Run's attempts to count, or not (those of it set to count by themselves: as it, once it counts again)."""
    s = self.points_study(name)
    if not self.q("SELECT 1 FROM batches WHERE id=? AND study=? AND kind='collect'", (bid, s.name)):
      raise ValueError(f"{name}: no Run #{bid}")
    if self.x("UPDATE batches SET counts=? WHERE id=? AND counts!=?", (0 if off else 1, bid, 0 if off else 1))[1]:
      if not off:  # (its attempts set to count by themselves say nothing then: a later Don't count of it is for all of them)
        self.x("UPDATE attempts SET do_count=NULL WHERE do_count IS NOT NULL AND job IN (SELECT id FROM jobs WHERE batch=?)", (bid,))
      ids = [r["id"] for r in self.q("SELECT t.id FROM attempts t JOIN jobs j ON j.id = t.job WHERE j.batch=?", (bid,))]
      self.event("dont_count" if off else "count", "study", s.name, f"#{bid} {'does not count' if off else 'counts again'} ({attempts_said(ids)})",
                 {"batch": bid, "runs": ids}, of=self.runs_about(ids, s.code))
    self.changed()
    self.write_results(s)

  def accept_attempts(self, name, sel: dict, undo=False) -> int:
    """Accept as current… the outdated attempts chosen (what changed since they ran: accepted); undo: no longer."""
    s = self.points_study(name)
    rs, slots = self.chosen_slots(s, sel)
    n, now, ids = 0, time.time(), []
    with self.lock:
      for k, x in slots:
        for aid in x["attempts"]:
          e = rs["attempts"][aid]
          if sel.get("attempts") and aid not in sel["attempts"]:
            continue
          if undo:
            off = self.db.execute("DELETE FROM attempt_accepted WHERE attempt=?", (aid,)).rowcount
            n, ids = n + off, ids + [aid] * bool(off)
          elif e["current"] == "outdated" and all(e.get("prints") or [None]):  # (what it ran, what it would now: its build too, built anew since)
            self.db.execute("INSERT OR REPLACE INTO attempt_accepted (attempt, fp_then, fp_now, at) VALUES (?, ?, ?, ?)", (aid, *e["prints"], now))
            n, ids = n + 1, ids + [aid]
      self.db.commit()
    self.changed()
    self.write_results(s)
    if ids:
      self.event("unaccept" if undo else "accept", "study", s.name, f"{'no longer ' if undo else ''}accepted as current: {attempts_said(ids)}",
                 {"runs": ids}, of=self.runs_about(ids, s.code))
    return n

  # under way
  def cancel_attempts(self, name, sel: dict) -> dict:
    """Cancel the attempts under way of the repeats chosen (whatever their state: a Rerun's is that of the one it replaces):
    waiting ones at once; a job none of whose attempts is left under way: cancelled itself (scancel JOB; those that ended
    in it do not count); else queued ones skipped (shipyard.cancel, all of them written first), then their steps cancelled
    by name (scancel JOB.STEP: a running one, and one that started meanwhile; of the shell launcher: it runs to its end).
    {cancelled, jobs}."""
    s = self.points_study(name)
    sel = {k: v for k, v in sel.items() if k != "states"}  # (a Rerun under way: in a repeat collected still)
    rows = [a for a in self.chosen_attempts(s, sel, "newest" if not sel.get("attempts") else "all") if a["state"] in UNDER_WAY]
    if not rows:
      return {"cancelled": 0, "jobs": 0}
    now, by_m, n_jobs = time.time(), defaultdict(list), 0
    with self.lock:
      for a in rows:
        self.db.execute("UPDATE attempts SET state='cancelled', reason='cancelled by you', finished=? WHERE id=? AND state IN ('waiting', 'submitting', 'queued')", (now, a["id"]))
        by_m[base_of(a["target"])].append(a)
      self.db.commit()
    jobs = {a["job"] for a in rows if a["job"]}
    n_of = defaultdict(int)
    for a in rows:
      if a["job"]:
        n_of[a["job"]] += 1
    if n_of:  # (its history: what was asked; its state follows as Slurm says)
      self.x(f"INSERT INTO job_events (job, at, seen, what, text) VALUES {', '.join(['(?, ?, ?, ?, ?)'] * len(n_of))}",
             [v for jid, n in sorted(n_of.items()) for v in (jid, now, now, "cancel asked", f"of {n} attempt{'s' if n > 1 else ''}")])
    whole, chosen = [], {a["id"] for a in rows}
    for jid in jobs:
      j = self.one("SELECT * FROM jobs WHERE id=?", (jid,))
      left = [r for r in self.q(f"SELECT id FROM attempts WHERE job=? AND state IN ({','.join('?' * len(UNDER_WAY))})", (jid, *UNDER_WAY)) if r["id"] not in chosen]
      if j and not left:  # (none of its attempts left to run: the job itself, not step by step)
        if j["state"] in ("waiting",):
          self.x("UPDATE jobs SET state='cancelled', finished=?, job=COALESCE(job, '') WHERE id=?", (now, jid))
        elif j["job"]:
          whole.append(j)
    gone = {j["id"] for j in whole}
    for mname, atts in by_m.items():
      q, lines, steps = shlex.quote, [], defaultdict(list)
      for a in atts:  # (every marker first: the job's next step skipped, not begun as one before it is cancelled)
        if a["dir"]:
          lines.append(f"touch {q(a['dir'])}/shipyard.cancel 2>/dev/null")
        if a["job"] and a["job"] not in gone:
          steps[a["job"]].append(a["id"])
      for jid, ids in sorted(steps.items()):  # (then their steps by name: one running, or one that began meanwhile)
        j = self.one("SELECT job FROM jobs WHERE id=?", (jid,))
        if j and j["job"] and not j["job"].startswith("shell"):
          names = "||".join(f'$2=="sy{i}"' for i in ids)
          lines.append(f"for x in $(squeue -h -s -j {q(j['job'])} -o '%i|%j' 2>/dev/null | awk -F'|' '{names}{{print $1}}'); do scancel \"$x\"; done")
      mine = [j for j in whole if base_of(j["target"]) == mname]
      for j in mine:
        if j["job"].startswith("shell"):
          lines.append(f"touch {q(j['dir'])}/runner/cancel 2>/dev/null")  # (the hub's runner stops: TERM, KILL after 15 s)
        else:
          lines.append(f"scancel {q(j['job'])}")
      n_jobs += len(mine)
      try:
        self.machine(mname).sh("\n".join(lines) + "\ntrue\n", timeout=60)
      except Exception as e:
        log.warning(f"study {s.name}: cancelling on {mname}: {e}")
        continue
      queued = [j["id"] for j in mine if j["state"] == "queued" and not j["job"].startswith("shell")]
      if queued:  # (pending: scancel'd, gone; Slurm keeps no record of a task that never started)
        self.x(f"UPDATE jobs SET state='cancelled', reason='cancelled by you', finished=? WHERE state='queued' AND id IN ({','.join('?' * len(queued))})", (now, *queued))
    self._job_poll_at = {**getattr(self, "_job_poll_at", {}), **{m: 0 for m in by_m}}
    self.changed()
    ids = [a["id"] for a in rows]
    bids = {r["batch"] for r in self.q(f"SELECT DISTINCT batch FROM jobs WHERE id IN ({','.join('?' * len(jobs))})", sorted(jobs))} if jobs else set()
    self.event("cancel", "study", s.name, f"cancelled {attempts_said(ids)}" + (f" ({batches_said(bids)})" if bids else ""),
               {"runs": ids, **({"batch": next(iter(bids))} if len(bids) == 1 else {})}, of=self.runs_about(ids, s.code))
    return {"cancelled": len(rows), "jobs": n_jobs}

  # away
  def delete_attempts(self, name, sel: dict, there=False) -> dict:
    """Delete… the attempts chosen that ended: their files here (and on the machine: there), their rows and history.
    {deleted, kept: those under way (cancel them first)}."""
    s = self.points_study(name)
    rows = self.chosen_attempts(s, sel)
    gone = [a for a in rows if a["state"] in ATT_FINAL or a["state"] == "waiting"]
    ids = self.drop_attempts(s, gone, there)
    return {"deleted": len(ids), "kept": len(rows) - len(ids)}

  def drop_attempts(self, s: Study, gone: list[dict], there=False, said="deleted", detail=None) -> list[int]:
    """Attempts away (ended, or waiting): their files here (and on the machine: there), their rows and history, a job left
    with none of them; the results anew, an event (said: what was done, detail: more of it). Their ids."""
    for a in gone:
      self.remove_local(self.attempt_local(s, a))
    if there:
      by = defaultdict(list)
      for a in gone:
        if a["dir"]:
          by[base_of(a["target"])].append(a["dir"])
      for mname, dirs in by.items():
        try:
          self.machine(mname).sh("".join(f"rm -rf {shlex.quote(d)}\n" for d in dirs) + "true\n", timeout=300)
        except Exception as e:
          log.warning(f"study {s.name}: deleting on {mname}: {e}")
    ids = [a["id"] for a in gone]
    about = self.runs_about(ids, s.code)  # (before they go)
    if ids:
      qs = ",".join("?" * len(ids))
      with self.lock:
        self.db.execute(f"DELETE FROM attempts WHERE id IN ({qs})", ids)  # (their history, what was accepted: away too, attempt_gone)
        self.db.execute("DELETE FROM jobs WHERE study=? AND NOT EXISTS (SELECT 1 FROM attempts WHERE job=jobs.id) "
                        "AND state NOT IN ('queued', 'running', 'submitting')", (s.name,))
        self.db.commit()
      self.changed()
      self.write_results(s)
      self.event("delete", "study", s.name, f"{said} {attempts_said(ids)}" + (" (here and on the machines)" if there else " (here)"), {"runs": ids},
                 {"runs": len(ids), "there": there, **(detail or {})}, of=about)
    return ids

  def never_points(self, name, sel: dict, why="") -> dict:
    """Never run… the data points chosen: a rule per machine catching them only (add_nevers)."""
    s = self.points_study(name)
    _, slots = self.chosen_slots(s, {k: v for k, v in sel.items() if k != "states"})
    by = {}
    for k, _ in slots:
      by.setdefault(k[0], {})[k[1]] = k
    if not by:
      raise ValueError(f"{name}: no data point chosen")
    pts = {(p["target"], p["key"]): p for p in self.data_points(s)[0]}
    rules = [{"machine": t, "when": never_when_of([(pts[k]["values"], pts[k]["axes"] or {}) for k in ks.values()]), "why": why} for t, ks in by.items()]
    return self.add_nevers(name, rules)

  def attempt_history(self, name, aid) -> list[dict]:
    """An attempt's history: [{at, what, text}] (attempt_events)."""
    s = self.points_study(name)
    if not self.q("SELECT 1 FROM attempts WHERE id=? AND study=?", (aid, s.name)):
      raise ValueError(f"{name}: no attempt #{aid}")
    return self.q("SELECT at, what, text FROM attempt_events WHERE attempt=? ORDER BY id", (aid,))

  def attempt_errors(self, name, aid, most=4000) -> dict:
    """An attempt's state, why, and the end of its stderr (and stdout) here: {state, error, reason, stderr, stdout,
    problems; found: its errors of its files here as a run's (studies/errors.py run_errors: each once, its file and line,
    under each failed shipyard_capture of its step script those of its file) | None: its files are not here}."""
    s = self.points_study(name)
    a = self.one("SELECT * FROM attempts WHERE id=? AND study=?", (aid, s.name))
    if not a:
      raise ValueError(f"{name}: no attempt #{aid}")
    local, out = self.attempt_local(s, a), {"state": a["state"], "error": a["error"], "reason": a["reason"], "exit": a["exit_code"]}
    for f in ("stderr", "stdout"):
      try:
        text = (local / f).read_text(errors="replace")
        out[f] = text[-most:]
      except OSError:
        out[f] = None
    out["problems"] = json.loads(a["problems"] or "[]")
    if a["state"] != "completed":  # (a value not found in the files of one that failed: what its failure says already)
      out["problems"] = [x for x in out["problems"] if isinstance(x, str) and x.startswith("collect:")]
    out["found"] = None
    if local.is_dir():
      try:
        caps = last_round(parse_captures((local / CAPTURES).read_text(errors="replace")))
      except OSError:
        caps = []
      found = run_errors(local, a["exit_code"], [], caps)
      out["found"] = {k: found[k] for k in ("steps", "errors", "more")}
    return out
