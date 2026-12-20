"""Results, Post-process and Plot of a study of data points (docs/plan/40-data-points.md §5): its attempts as the rows of
runs those read, each with run_states' shape of it (a run of one point), so that a selection (current, latest, all,
collects:/batches:, versions:, where …) takes attempts as it takes runs: current the attempt that counts of each repeat,
latest the newest completed of each repeat, a Collect's its attempts."""

from __future__ import annotations
import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
  from ..studies import Study


def with_assumed(a) -> str | None:
  """An attempt's values (its point, JSON) with those it was taken to have had of values the study varies since (assumed)."""
  if not a.get("assumed"):
    return a["point"]
  had = json.loads(a["point"] or "{}")
  return json.dumps({**had, **{k: v for k, v in json.loads(a["assumed"]).items() if k not in had}})


class AttemptSelecting:
  """Yard: a study's attempts as runs, for selections."""

  def att_as_runs(self, s: Study) -> tuple[list[dict], dict]:
    """(rows, states) of a study of data points' attempts as of runs: rows with the columns of runs the selections read
    (job: the scheduler's, nnodes, queued and submitted: its job's; run_dir: its directory there; point: its values with
    those it was taken to have had (assumed); of_attempt: True), states as run_states has them: points
    {its data point's name: {key, use: it counts for its repeat, rep: that repeat's (None: it does not), warm, off, aside}},
    current (yes, accepted, files missing, outdated; None: not completed), why, accepted, missing (attempt_missing)."""
    rows = self.q("SELECT t.*, j.batch AS batch, j.job AS slurm_job, j.nnodes AS job_nnodes, j.queued AS job_queued, j.submitted AS job_submitted "
                  "FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.study=?", (s.name,))
    rs = self.repeat_states(s, rows=rows)
    slot = {i: x for o in rs["points"].values() for x in o["slots"] for i in x["attempts"]}
    out, states = [], {}
    for a in rows:
      e, x = rs["attempts"][a["id"]], slot.get(a["id"])
      use = bool(x and x["attempt"] == a["id"])
      cur = "files missing" if use and x["state"] == "files missing" else e["current"]
      out.append({**a, "point": with_assumed(a), "job": a["slurm_job"], "nnodes": a["job_nnodes"], "queued": a["job_queued"], "submitted": a["job_submitted"],
                  "run_dir": a["dir"], "points": None, "builds": None, "of_attempt": True})
      p = {"key": e["key"], "counts": e["counts"], "use": use, "rep": x["rep"] if use else None, "warm": bool(a["warm"]),
           "off": bool(a["dont_count"]), "aside": e["aside"]}
      states[a["id"]] = {"run": None, "point": None, "current": cur, "why": e["why"], "accepted": {"why": []} if cur == "accepted" else None,
                         "points": {a["slug"]: p}, "aside": e["aside"], "rep": p["rep"], "warm": p["warm"], "counts": use, "subs_gone": [],
                         "missing": e.get("missing", [])}
    return out, states

  def rows_states(self, s: Study, rows=None) -> tuple[list[dict], dict]:
    """(rows, states) a selection reads: a study's runs and run_states (rows: these runs), of a study of data points its
    attempts (att_as_runs)."""
    if s.data_points:
      return self.att_as_runs(s)
    rows = self.q("SELECT * FROM runs WHERE study=?", (s.name,)) if rows is None else rows
    return rows, self.run_states(s, rows)
