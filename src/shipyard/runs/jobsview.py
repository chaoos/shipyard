"""The tab Jobs of a study of data points (../../docs/plan/40-data-points.md §5): its jobs by Run, the newest first, each
with its shape (the sbatch options of its allocation), state, times, node-hours and its attempts (their states); a job's own
files (job.sh, stdout, stderr: in its directory on the machine, never copied back). Of a machine not connected now, what is
last known of its jobs under way is said as such, with since when."""

from __future__ import annotations
import json

from ..hub import NotFound
from ..names import base_of
from .repeats import UNDER_WAY
from .steptimes import time_seconds

JOB_FILES = ("job.sh", "stdout", "stderr")  # (a job's own, in its directory: jobscript.py; of an array's task: stdout-TASK, stderr-TASK)


class JobsView:
  """Yard: a study's jobs."""

  def points_jobs(self, name) -> dict:
    """{name, collects: [{id, note, created, counts (its attempts count), jobs: [{id, job (the scheduler's), target, kind, shape:
    [options], state, reason, est_start, limit (s: job_limit), submitted, started, finished, exit, nodes, nodelist, elapsed, node_hours,
    error, array, task, after, files (where its own are: True on the machine), attempts: [{id, slug, rep, warm, state, exit,
    limit (s, its step's; 0: none of its own; none: not known), took (s, once it ended and where known), since (when it started,
    of one running)}],
    history: job_history}],
    states: {state: n} of its jobs}] (the newest first), offline: {machine: {state, since}}, under_way: n}."""
    s = self.points_study(name)
    batches = self.q("SELECT * FROM batches WHERE study=? AND kind='collect' ORDER BY id DESC", (s.name,))
    jobs = self.q("SELECT * FROM jobs WHERE study=? ORDER BY id", (s.name,))
    atts: dict = {}
    for a in self.q("SELECT id, job, slug, rep, warm, state, exit_code, started, elapsed, limit_s FROM attempts WHERE study=? ORDER BY seq, id", (s.name,)):
      atts.setdefault(a["job"], []).append({"id": a["id"], "slug": a["slug"], "rep": a["rep"], "warm": bool(a["warm"]), "state": a["state"], "exit": a["exit_code"],
                                            **({"limit": a["limit_s"]} if a["limit_s"] is not None else {}),
                                            **({"since": a["started"]} if a["state"] == "running" and a["started"] else {}),
                                            **({"took": a["elapsed"]} if a["state"] != "running" and a["elapsed"] is not None else {})})
    evs: dict = {}
    for e in self.q("SELECT e.job, e.at, e.what, e.text FROM job_events e JOIN jobs j ON j.id = e.job WHERE j.study=? ORDER BY e.id", (s.name,)):
      evs.setdefault(e["job"], []).append({"at": e["at"], "what": e["what"], "text": e["text"]})
    by: dict = {}
    for j in jobs:
      by.setdefault(j["batch"], []).append(job_shown(j, atts.get(j["id"], []), evs.get(j["id"], [])))
    going = {base_of(j["target"]) for j in jobs if j["state"] in UNDER_WAY}
    out = []
    for b in batches:
      js = by.pop(b["id"], [])
      out.append({"id": b["id"], "note": b["note"], "created": b["created"], "counts": bool(b["counts"]), "jobs": js, "states": states_of(js)})
    for bid, js in by.items():  # (jobs of no Run of the study's: a run of before converted)
      out.append({"id": bid, "note": None, "created": None, "counts": True, "jobs": js, "states": states_of(js)})
    return {"name": s.name, "collects": out, "offline": self.machines_offline(going) if going else {},
            "under_way": sum(1 for j in jobs if j["state"] in UNDER_WAY)}

  def job_row(self, jid):
    rows = self.q("SELECT * FROM jobs WHERE id=?", (jid,))
    if not rows:
      raise NotFound(f"No job {jid}")
    return rows[0]

  def job_asks(self, jid) -> str | None:
    """The machine a job's own files are asked of (None: no such job)."""
    rows = self.q("SELECT target FROM jobs WHERE id=?", (jid,))
    return base_of(rows[0]["target"]) if rows else None

  def job_file(self, jid, which, nbytes=20000) -> dict:
    """The end of one of a job's own files in its directory on the machine (which: job.sh, stdout, stderr; of an array's task
    its own stdout-TASK, stderr-TASK): run_file's answer."""
    j = self.job_row(jid)
    if which not in JOB_FILES:
      raise ValueError(f"which = {', '.join(JOB_FILES)}, not {which!r}")
    if not j["dir"]:
      raise NotFound(f"job {jid} has no directory on the machine yet")
    rel = f"{which}-{j['task']}" if which != "job.sh" and j["array"] and j["task"] is not None else which
    return self.file_at(j["dir"], self.machine(base_of(j["target"])), "machine", rel, False, max(1000, min(int(nbytes), 4_000_000)))


def job_history(j, events: list) -> list[dict]:
  """A job's history: [{at, what, text}], its events (job_events) as they came and of what they lack (a job of before them)
  what its row says, in time among them: made, submitted, running, how it ended."""
  have, out = {e["what"] for e in events}, list(events)
  for at, what, text in ((j["queued"], "made", None), (j["submitted"], "submitted", j["job"] or None), (j["started"], "running", None),
                         (j["finished"], j["state"], j["error"] or (f"exit {j['exit_code']}" if j["exit_code"] not in (None, "", "0", "0:0") else None))):
    if at and what not in have:
      i = next((k for k, e in enumerate(out) if (e["at"] or 0) > at), len(out))
      out.insert(i, {"at": at, "what": what, "text": text})
  return out


def job_limit(j) -> float | None:
  """A job's time limit (s): its --time. None: none, or not known (a run of before), or not held to (without Slurm: its steps' only)."""
  return time_seconds(j["time_limit"]) or None if j["time_limit"] and not (j["job"] or "").startswith("shell") else None


def job_shown(j, attempts: list, events: list = ()) -> dict:
  """A job as the tab lists it."""
  try:
    shape = json.loads(j["shape"] or "[]")
  except (TypeError, ValueError):
    shape = [str(j["shape"])]
  return {"id": j["id"], "job": j["job"] or None, "target": j["target"], "kind": j["kind"], "shape": shape, "state": j["state"], "reason": j["reason"],
          "est_start": j["est_start"], "limit": job_limit(j), "submitted": j["submitted"], "started": j["started"], "finished": j["finished"],
          "exit": j["exit_code"], "nodes": j["nnodes"], "nodelist": j["nodelist"], "elapsed": j["elapsed"], "node_hours": j["node_hours"], "error": j["error"],
          "array": j["array"], "task": j["task"], "after": j["after"], "dir": j["dir"], "attempts": attempts,
          "history": job_history(j, list(events))}


def states_of(jobs: list) -> dict:
  out: dict = {}
  for j in jobs:
    out[j["state"] or "not submitted"] = out.get(j["state"] or "not submitted", 0) + 1
  return out
