"""A data point's tab and an attempt's view (../../docs/plan/40-data-points.md §5): a data point's repeats, each with its
attempts (the one that counts first), and of an attempt: its Run and job (the step it is: sy<ID>), the version it ran
with, its history, state and why, its errors, stdout, stderr and files, here and on the machine (as a run's: browse.py)."""

from __future__ import annotations
import json

from ..capture import MANIFEST as CAPTURES, capture_marks, times_lost
from ..hub import NotFound
from ..names import base_of
from ..studies import run_files
from ..studies.keys import STEP_FILE
from .attcopy import attempt_values
from .helpers import ran_profiled, reports_left
from .jobscript import read_step
from .repeats import UNDER_WAY, exit_text

SHOWN = ("id", "rep", "warm", "state", "reason", "error", "started", "finished", "elapsed", "node_hours", "settings", "replaces",
         "dont_count", "do_count", "fetching", "copying")  # (an attempt's own columns the page shows)
STARTED_FILE = "shipyard.started"  # (in its directory: START HOST)


def first_number(text) -> float | None:
  try:
    return float((text or "").split()[0])
  except (IndexError, ValueError):
    return None


class AttemptView:
  """Yard: a data point's tab, an attempt's view."""

  def point_detail(self, name, target, slug) -> dict:
    """A data point of a target by its name (its slug): {name, target, key, slug, values, step, code, variant, never, problem,
    counts, slots: [{rep, warm, state, why, attempt (the one that counts), newest, attempts: [attempt_brief, the one that
    counts first, then the newest first]}], collects: {id: {note, created}}}."""
    s = self.points_study(name)
    points, _ = self.data_points(s)
    p = next((p for p in points if p["target"] == target and p["slug"] == slug), None)
    if p is None:
      raise NotFound(f"{name}: no data point {slug} on {target}")
    rows = self.q("SELECT t.*, j.batch, j.job AS jobid FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.study=?", (s.name,))
    rs = self.repeat_states(s, rows, points)
    o, by_id = rs["points"][(target, p["key"])], {a["id"]: a for a in rows}
    slots = []
    for x in o["slots"]:
      ids = sorted(x["attempts"], key=lambda i: (i != x["attempt"], -i))
      slots.append({k: x[k] for k in ("rep", "warm", "state", "why", "attempt", "newest")} | {"attempts": [attempt_brief(by_id[i], rs["attempts"][i]) for i in ids]})
    batches = {a["batch"] for a in rows if a["id"] in {i for x in o["slots"] for i in x["attempts"]}} - {None}
    collects = {b["id"]: {"note": b["note"], "created": b["created"]} for b in self.q("SELECT id, note, created FROM batches WHERE study=?", (s.name,)) if b["id"] in batches}
    return {"name": s.name, "target": target, "key": p["key"], "slug": slug, "values": p["values"], "step": p["step"], "code": p["code"],
            "variant": p["variant"], "never": p["never"], "problem": p["problem"], "counts": o["counts"], "slots": slots, "collects": collects}

  def attempt_row(self, aid):
    """An attempt with its job's Run, scheduler's id and state (NotFound: none)."""
    rows = self.q("SELECT t.*, j.batch, j.job AS jobid, j.state AS job_state, j.kind AS job_kind, j.dir AS job_dir FROM attempts t "
                  "LEFT JOIN jobs j ON j.id = t.job WHERE t.id=?", (aid,))
    if not rows:
      raise NotFound(f"No attempt {aid}")
    return rows[0]

  def attempt_info(self, aid) -> dict:
    """An attempt's view: attempt_brief, and {study, target, slug, key, values (as it ran, computed ones too), collect: {id, note,
    created}, job: {id, job, state, kind}, dir, history: [{at, what, text}], errors: attempt_errors, wheres (where its files
    can be browsed), where (the default), outputs: run_env's, left: the reports its profiler left on the machine (reports_left)}."""
    a = self.attempt_row(aid)
    s = self.points_study(a["study"])
    rs = self.repeat_states(s)
    e = rs["attempts"].get(a["id"]) or {"why": [], "counts": False, "current": None, "aside": None, "missing": []}
    b = self.q("SELECT id, note, created FROM batches WHERE id=?", (a["batch"],)) if a["batch"] else []
    self.saw_dirs(self.attempt_local(s, a))  # (its errors, stdout and stderr of its files here: anew once they change)
    wheres = self.attempt_wheres(s, a)
    mine = (s.target_settings(a["target"])["profile"] or {}).get("collect", []) if a["copied"] and ran_profiled(s, a) else []
    left = [p for p in reports_left(s, a) if p in mine and not run_files(self.attempt_local(s, a), p)]
    return {**attempt_brief(a, e), "study": s.name, "target": a["target"], "slug": a["slug"], "key": e.get("key") or a["pkey"], "values": attempt_values(a),
            "collect": b[0] if b else None, "job": {"id": a["job"], "job": a["jobid"] or None, "state": a["job_state"], "kind": a["job_kind"]} if a["job"] else None,
            "dir": a["dir"], "history": self.attempt_history(s.name, a["id"]), "errors": self.attempt_errors(s.name, a["id"]), "wheres": wheres,
            "where": self.attempt_where(a, wheres), "gone": a["id"] in rs["gone"], "left": left}

  # its files (browse.py's, of an attempt's directories)
  def attempt_wheres(self, s, a) -> list[str]:
    """Where an attempt's files can be browsed: local (copied back), machine (its directory there), shared (its shared
    directory there, {shared_dir}: when its job used one)."""
    out = ["local"] if self.attempt_local(s, a).is_dir() else []
    return out + (["machine"] if a["dir"] and not a["dir_gone"] else []) + (["shared"] if attempt_shared(a) else [])

  @staticmethod
  def attempt_where(a, wheres) -> str | None:
    """Where its files are shown first: on the machine while it is under way (or being copied back), else here."""
    own = [w for w in wheres if w != "shared"]  # (its shared directory: only when asked for)
    if not own:
      return wheres[0] if wheres else None
    wheres = own
    return "machine" if (a["state"] in UNDER_WAY or a["copying"]) and "machine" in wheres else wheres[0]

  def attempt_root(self, a, where):
    s = self.points_study(a["study"])
    if where == "local":
      return self.attempt_local(s, a), None
    if where == "machine":
      if a["dir_gone"] or not a["dir"]:
        raise NotFound("it has no directory on the machine" + (" any more" if a["dir_gone"] else " yet"))
      return a["dir"], self.machine(base_of(a["target"]))
    if where == "shared":
      if not (sd := attempt_shared(a)):
        raise NotFound("it has no shared directory")
      return sd, self.machine(base_of(a["target"]))
    raise ValueError(f"where = local, machine or shared, not {where!r}")

  def attempt_asks(self, aid, where) -> str | None:
    """The machine an attempt's files are asked of (None: here, or no such attempt)."""
    rows = self.q("SELECT t.*, j.state AS job_state FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.id=?", (aid,))
    if not rows:
      return None
    a = rows[0]
    try:
      w = where or self.attempt_where(a, self.attempt_wheres(self.points_study(a["study"]), a))
    except (ValueError, NotFound):
      return None
    return base_of(a["target"]) if w in ("machine", "shared") else None

  def attempt_ls(self, aid, where=None, rel="", q="", deep=False) -> dict:
    """One directory of an attempt's files (run_ls's answer): {where, wheres, root, dir, entries, cut, q}; of its shared
    directory: shared_del {machine, rel: its path below the study's shared directories there} (None: not below them)."""
    a = self.attempt_row(aid)
    wheres = self.attempt_wheres(self.points_study(a["study"]), a)
    if not wheres:
      raise NotFound("no files yet: it has no directory on the machine, and nothing was copied back")
    where = where or self.attempt_where(a, wheres)
    rel = self.browse_rel(rel)
    root, m = self.attempt_root(a, where)
    out = {"where": where, "wheres": wheres, "root": str(root), "dir": rel, **self.ls_at(root, m, a["target"], where, rel, str(q or "").strip(), deep)}
    out["entries"].sort(key=lambda e: (not e["dir"], e["name"].lower()))
    if where == "shared":  # (its path in the study's shared directories: what study_shared deletes of it)
      top = f"{self.root(m)}/studies/{a['study']}/shared/"
      out["shared_del"] = {"machine": base_of(a["target"]), "rel": str(root)[len(top):]} if str(root).startswith(top) and len(str(root)) > len(top) else None
    return out

  def attempt_file(self, aid, where, rel, start=False, nbytes=20000, at=None) -> dict:
    """A slice of one of an attempt's files (run_file's answer): its end, its start, or (at: a byte of it, an error's) the
    lines around it. marks: what shipyard_capture put before each of its lines ({time, stream}; None: nothing), t0: when
    those times began (the step's start; None: not known), lost: whether its times were asked for and could not be written."""
    a = self.attempt_row(aid)
    rel = self.browse_rel(rel)
    if not rel:
      raise ValueError("which file?")
    root, m = self.attempt_root(a, where)
    times = json.loads(a["times"] or "{}") if where == "local" else None
    mine = where != "shared"  # (what is beside it: of its own directory)
    out = self.file_at(root, m, where, rel, start, max(1000, min(int(nbytes), 4_000_000)), at, times, (CAPTURES, STEP_FILE, STARTED_FILE) if mine else ())
    said = out.pop("beside", None) or {}
    marks = capture_marks(said.get(CAPTURES, ""), rel)
    if marks and out["cut"] and not start and at is None:  # (its end, begun within a line: that one's mark is cut off)
      out["text"] = out["text"].partition("\n")[2] or out["text"]
    began = (read_step(said.get(STEP_FILE)) or {}).get("started") or first_number(said.get(STARTED_FILE)) or a["started"]
    return {**out, "marks": marks, "lost": times_lost(said.get(CAPTURES, ""), rel), "t0": began if marks and marks["time"] else None}


def attempt_shared(a) -> str | None:
  """An attempt's shared directory on the machine ({shared_dir}, as its job made it: None, it used none)."""
  try:
    return json.loads(a.get("run_env") or "{}").get("shared_dir") or None
  except ValueError:
    return None


def attempt_brief(a, e) -> dict:
  """An attempt as a data point's tab lists it: its own columns (SHOWN), collect, job (the scheduler's id), step (its name in
  the job), exit (in words), current, counts, why, aside, missing."""
  return {**{k: a.get(k) for k in SHOWN}, "warm": bool(a.get("warm")), "collect": a.get("batch"), "job": a.get("jobid") or None, "step": f"sy{a['id']}",
          "exit": exit_text(a.get("exit_code")), "current": e.get("current"), "counts": e.get("counts", False), "why": e.get("why") or [],
          "aside": e.get("aside"), "missing": e.get("missing") or []}
