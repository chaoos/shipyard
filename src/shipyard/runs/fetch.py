"""Fetch: the files the study copies back that completed runs have not here (files missing), copied from their directories
on the machines, or from where they were written. By hand only; nothing here is replaced or removed."""

from __future__ import annotations
import contextlib
import fcntl
import itertools
import json
import os
import posixpath
import re
import shlex
import shutil
import tarfile
import threading
import time
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from ..common import MARK, log
from ..names import base_of
from ..outputs import strip_outputs
from ..studies import (ALWAYS_COLLECT, RESERVED_FILES, RUN_SCRIPT, collect_globs, extract_metrics, glob_re, path_matches, ph_names,
                       point_metrics, point_rows, shell_path)
from ..studies.values import point_values, row_points
from ..studies.checks import set_vars
from ..studies.extract import VAR_RE
from .collect import COPY_STALL, NOT_READ
from .helpers import TIMES_SH, code_of, on_target, read_times, time_kept
from ..studies.keys import STEP_FILE, STEP_SCRIPT
from .states import copy_failed

if TYPE_CHECKING:
  from ..studies import Study

LATE = 120  # s after a run's end that a file it wrote elsewhere may be of (clocks, a file system that is slow)
SCRIPT_MAX = 60000  # characters of one script (of this machine: one argument of a command, 128 KB at most)
LOOK_TIMEOUT, FETCH_TIMEOUT = 60, 600  # s a machine is given to say what is there: to look only, and for a Fetch
LIST_MOST = 200  # entries of a run's directory said, looking
UNSET = re.compile(r"\$\{(\w+):\?")  # (a variable of a shell_path)
LOOK_SH = r"""shopt -s nullglob globstar; shopt -u failglob; IFS=
printf '%s\0' MARK
at() { LC_ALL=C xargs -0 -r stat -L --printf "F $1\t%s\t%.9Y\t%n\0" -- 2>/dev/null; }
files() {  # WHICH PATTERN: the files it matches, and those in a directory it matches (its length: where its name ends)
  local x f=()
  for x in $2; do
    x=${x%/}
    if [ -f "$x" ]; then f+=("$x"); elif [ -d "$x" ]; then LC_ALL=C find "$x" -type f -print0 2>/dev/null | at "$1 ${#x}"; fi
  done
  [ ${#f[@]} = 0 ] || printf '%s\0' "${f[@]}" | at "$1 0"
}
list() {  # ID: what is in the directory, two levels, the first LIST_MOST+1 by name
  LC_ALL=C find . -mindepth 1 -maxdepth 2 -printf "L $1\t%y\t%s\t%T@\t%P\0" 2>/dev/null | LC_ALL=C sort -z -t "$(printf '\t')" -k5 | head -z -n LIST_MORE
}
"""
# (the variables as a login has them, whatever it prints besides)
VARS_SH = r"""vars=$(bash -lc 'echo; echo MARK; for v in "$@"; do [ -z "${!v}" ] || printf "%s=%q\n" "$v" "${!v}"; done' - NAMES 2>/dev/null < /dev/null)
case $vars in *MARK*) eval "${vars##*MARK}" ;; esac
"""


def parts(texts, most):
  """Texts in lists of at most so many characters (one longer: alone)."""
  out, n = [], 0
  for x in texts:
    if not out or n + len(x) > most:
      out.append([])
      n = 0
    out[-1].append(x)
    n += len(x)
  return out


class Fetching:
  """Yard: Fetch, the missing files of completed runs."""

  @staticmethod
  def fetch_table(s: Study) -> str:
    return "attempts" if s.data_points else "runs"

  def fetch_view(self, s: Study, where="", args=()) -> tuple[dict, dict]:
    """({id: row}, states) of a study's runs (WHERE where), run_states of them; of a study of data points its attempts as runs
    (att_as_runs: missing, the files each completed one misses)."""
    if not s.data_points:
      rows = {r["id"]: r for r in self.q(f"SELECT * FROM runs WHERE study=?{where}", (s.name, *args))}
      return rows, (self.run_states(s) if where else self.run_states(s, rows.values())) if rows else {}  # (their places: of all of them)
    mine = {r["id"] for r in self.q(f"SELECT id FROM attempts WHERE study=?{where}", (s.name, *args))}
    every, states = self.att_as_runs(s)
    return {r["id"]: r for r in every if r["id"] in mine}, states

  def fetch_runs(self, name, ids=None, batch=None, points=None, on=None, wait=False) -> dict:
    """The files that the study's completed runs miss here copied back, from their machines (ids: of these runs; batch, points,
    on: of those of a Try or Run, of points, on machines): {runs: [ids], those it is for, machines: [{machine, error}] not
    asked}. In the background (wait: here, until it is done); what came of it: each run's fetched."""
    s = self.study(name)
    if s.name in self.pool_left:  # (runs/migrate.py: what it copied would be in their place)
      raise ValueError(f"files of {s.name}'s runs of before are still to be put in their place, which failed (shipyard's log says why): "
                       "then start shipyard again, and Fetch")
    asked, states = self.fetch_asked(s, ids, batch, points, on)
    todo, errors = [], {}
    for r in asked:
      if states[r["id"]]["missing"]:
        mname = base_of(r["target"])
        try:
          if self.machine(mname).disconnected:
            raise ValueError("disconnected: connect it first")
          todo.append(r)
        except ValueError as e:
          errors[mname] = str(e)
    one, tbl = "attempt" if s.data_points else "run", self.fetch_table(s)
    if not todo and ids and asked and not errors and all(r["state"] != "completed" or r["copying"] for r in asked):
      r = asked[0]
      raise ValueError(f"{one} {r['id']} {'is being copied back' if r['copying'] else 'is ' + r['state']}: Fetch is for completed {one}s")
    for r in todo:
      self.x(f"UPDATE {tbl} SET fetching=? WHERE id=? AND state='completed' AND copying IS NULL AND fetching IS NULL", (time.time(), r["id"]))
    if todo:
      self.changed()
      ms, ids = list(dict.fromkeys(base_of(r["target"]) for r in todo)), [r["id"] for r in todo]
      self.event("fetch", "study", s.name, f"Fetch: {f'{one} {ids[0]}' if len(ids) == 1 else f'{len(ids)} {one}s'} from "
                 + ", ".join(self.title_of("machines", m) for m in ms), {"runs": ids, **({"batch": int(batch)} if batch is not None else {})},
                 of=self.runs_about(ids, s.code))
    for mname in dict.fromkeys(base_of(r["target"]) for r in todo):
      if wait:
        self.fetch_machine(s.name, mname, self.fetch_lock(mname))
      else:
        self.fetch_thread(lambda mname=mname: self.fetch_machine(s.name, mname, self.fetch_lock(mname)))
    return {"runs": [r["id"] for r in todo], "machines": [{"machine": k, "error": v} for k, v in errors.items()]}

  def fetch_asked(self, s: Study, ids, batch, points, on) -> tuple[list, dict]:
    """(the study's runs asked for (ids, batch, points, on: as fetch_runs has them), run_states of the study's runs)."""
    ids = None if ids is None else {int(x) for x in ids}
    rows, states = self.fetch_view(s)
    if batch is not None:
      self.batch_of(s, batch)
    if ids is not None and (no := sorted(ids - set(rows))):
      raise ValueError(f"{s.name} has no {'attempt' if s.data_points else 'run'} {', '.join(map(str, no))}")
    return [r for i, r in rows.items() if (ids is None or i in ids) and batch in (None, r["batch"]) and on_target(r["target"], on)
            and (not points or {r["slug"], *states[i]["points"], *([states[i]["run"]["point"]["slug"]] if states[i]["run"] else [])} & set(points))], states

  def fetch_looks(self, name, ids=None, batch=None, points=None, on=None) -> dict:
    """What Fetch would copy of the runs asked for (as fetch_runs has them), each machine looked at (fetch_missing):
    {machines: [{machine, what fetch_missing says, or error}]}. Nothing is copied, nothing changed."""
    s = self.study(name)
    asked, states = self.fetch_asked(s, ids, batch, points, on)
    by = {}
    for r in asked:
      if states[r["id"]]["missing"]:
        by.setdefault(base_of(r["target"]), []).append(r["id"])
    out = []
    for mname, mine in by.items():
      try:
        out.append({"machine": mname, **self.fetch_missing(s.name, mname, mine)})
      except Exception as e:
        out.append({"machine": mname, "error": str(e) or type(e).__name__})
    return {"machines": out}

  def fetch_missing(self, name, mname, ids) -> dict:
    """What runs (ids) of a machine miss, and what of it is there: only looked at (no lock, nothing marked, copied or kept;
    LOOK_TIMEOUT). {runs: [{id, missing: [{what, why (as known here), point (of a run of several points), state: there,
    here (one of that name is, it stays), not there, directory gone, may be another run's, changed after this run; said:
    more of it, files: [{path (here), there, size, mtime}] it would copy, kept: those of that name here}], gone (its
    directory), list: [{path, dir, size, mtime}] of its directory (LIST_MOST; more: there are more), fetching: another
    Fetch is at it}], files, bytes: what Fetch would copy}; or {offline: why} (not asked)."""
    s, ids = self.study(name), sorted({int(x) for x in ids})
    try:
      m = self.machine(mname)
      if m.disconnected:
        return {"offline": "disconnected: connect it first"}
    except ValueError as e:
      return {"offline": str(e)}
    rows, states = self.fetch_view(s, f" AND id IN ({','.join('?' * len(ids))})", ids) if ids else ({}, {})
    rows = [r for r in rows.values() if base_of(r["target"]) == mname]  # (deleted meanwhile: left out)
    look = [r for r in rows if not r["fetching"] and states.get(r["id"], {}).get("missing")]
    jobs = self.fetch_jobs(s, look, states)
    if jobs:
      self.fetch_look(m, s, jobs, LOOK_TIMEOUT, listing=True)
    said = {j["r"]["id"]: self.look_said(j, states[j["r"]["id"]]["missing"]) for j in jobs}
    out = [said.get(r["id"]) or {"id": r["id"], "missing": [{**x, "state": None} for x in (states.get(r["id"]) or {}).get("missing") or []],
                                 "fetching": bool(r["fetching"])} for r in sorted(rows, key=lambda r: r["id"])]
    return {"runs": out, "files": sum(len(j["take"]) for j in jobs), "bytes": sum(j["info"][rel][1] for j in jobs for rel in j["take"])}

  def look_said(self, j, known) -> dict:
    """What fetch_look found of a run's missing files (j: its job), as fetch_missing says it."""
    why = {x["what"]: x["why"] for x in known}
    whose, info, mine = j["whose"], j["info"], {}  # (mine: the files of each (what, point))
    for x, lack, _ in j["lack"]:
      for rel, k in whose.items():
        if k[0] != x["what"]:
          continue
        if k[1] is None:  # (in its directory: of the point whose pattern it matches; one here of another: not of these)
          y = next((y for y in lack if any(path_matches(glob_re(p), rel, p) for p in self.paths_of(x, [y]))), None if rel in j["kept"] else lack[0])
          if y is None:
            continue
          k = (x["what"], y.get("point_slug"))
        mine.setdefault(k, []).append(rel)
    out = []
    for x, lack, _ in j["lack"]:
      for y in lack:
        k = (x["what"], y.get("point_slug"))
        files = [{"path": rel, "there": info[rel][0], "size": info[rel][1], "mtime": info[rel][2]} for rel in mine.get(k, ()) if rel in j["take"]]
        kept = [rel for rel in mine.get(k, ()) if rel in j["kept"]]
        e = {"what": x["what"], "why": why.get(x["what"], ""), "point": k[1], "said": None, "files": files, "kept": kept}
        said = j["said"].get(k)
        if files:
          e["state"] = "there"
        elif kept:
          e["state"] = "here"
        elif said and not (j["gone"] and said[0] == "not there"):
          e.update(state=said[0], said=said[1])
        else:
          e.update(state="directory gone" if j["gone"] else "not there", said=said and said[1])
        out.append(e)
    listing = j["list"] or []
    return {"id": j["r"]["id"], "missing": out, "gone": j["gone"], "list": listing[:LIST_MOST], "more": len(listing) > LIST_MOST,
            "fetching": False}

  def fetch_thread(self, fn) -> None:
    t = threading.Thread(target=fn, daemon=True)
    self.starting = [x for x in self.starting if x.is_alive()] + [t]
    t.start()

  def fetch_lock(self, mname, wait=True):
    """One Fetch at a time from a machine, of all shipyards (the server, the CLI): its lock, held (None: another has it)."""
    (self.dir / "fetch").mkdir(exist_ok=True)
    f = open(self.dir / "fetch" / f"{mname}.lock", "w")  # noqa: SIM115
    try:
      fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
      f.close()
      return None
    return f

  def fetch_left(self) -> None:
    """(poller) The runs a Fetch was at when shipyard stopped: it goes on."""
    for name, mname in dict.fromkeys((r["study"], base_of(r["target"])) for r in self.q("SELECT study, target FROM runs WHERE fetching IS NOT NULL "
                                                                                        "UNION ALL SELECT study, target FROM attempts WHERE fetching IS NOT NULL")):
      try:
        if not self.machine(mname).disconnected and (lock := self.fetch_lock(mname, wait=False)):
          self.fetch_thread(lambda name=name, mname=mname, lock=lock: self.fetch_machine(name, mname, lock))
      except Exception as e:
        log.warning(f"study {name}: Fetch from {mname}: {e}")

  def fetch_machine(self, name, mname, lock) -> None:
    """The study's runs marked (fetching) on a machine fetched, until there is none; what came of it in the log (fetch_said);
    its lock let go."""
    with lock:
      got = {"runs": [], "came": 0, "said": {}, "error": None}
      s = self.study(name)
      tbl = self.fetch_table(s)
      while rows := [r for _, r in sorted(self.fetch_view(s, " AND fetching IS NOT NULL")[0].items()) if base_of(r["target"]) == mname]:
        try:
          self.fetch_rows(name, mname, rows, got)
        except Exception as e:
          log.warning(f"study {name}: Fetch from {mname}: {e}")
          got["error"] = got["error"] or str(e) or type(e).__name__
        got["runs"] += [r["id"] for r in rows]
        self.x(f"UPDATE {tbl} SET fetching=NULL WHERE id IN ({','.join('?' * len(rows))})", tuple(r["id"] for r in rows))  # (stopped: they stay marked, it goes on)
        self.changed()
      if got["runs"]:
        self.fetch_said(name, mname, got)

  def fetch_said(self, name, mname, got) -> None:
    """fetch_done: what a Fetch from a machine came to, one event: 'Fetch from beverin: 3 files copied, 1 not there'."""
    try:
      parts = [f"{got['came']} file{'s' if got['came'] != 1 else ''} copied"] if got["came"] or not got["said"] else []
      parts += [f"{n} {what}" + (f" ({got['error'][:200]})" if what == "not copied" and got["error"] else "") for what, n in got["said"].items()]
      if got["error"] and "not copied" not in got["said"]:
        parts.append(f"stopped: {got['error'][:200]}")
      ids = sorted(set(got["runs"]))
      self.event("fetch_done", "study", name, f"Fetch from {self.title_of('machines', mname)}: " + ", ".join(parts), {"runs": ids},
                 {"copied": got["came"], "not": got["said"], **({"error": got["error"]} if got["error"] else {})}, who="shipyard",
                 of=[("machine", mname), *(x for x in self.runs_about(ids, self.code_of_study(name)) if x[0] == "code")], loud=True)
    except Exception as e:  # (the log never stands in the way)
      log.warning(f"study {name}: Fetch from {mname}: not in the log: {e}")

  def fetch_rows(self, name, mname, rows, got=None) -> None:
    """Runs (rows) of a machine: looked at once, their missing files in one stream; then each one's values, the results once.
    got: what came of it added up (fetch_machine)."""
    s = self.study(name)
    for r in rows:
      self.copy_leftovers(self.local_run_dir(s, r))
    jobs = self.fetch_jobs(s, rows, self.fetch_view(s)[1])
    error, t0 = None, time.time()
    try:
      m = self.machine(mname)
      self.fetch_look(m, s, jobs)
      self.fetch_stream(m, s, jobs)
    except Exception as e:  # (what came until then stays)
      error = str(e) or type(e).__name__
      log.warning(f"study {name}: Fetch from {mname}: {error}")
    for j in jobs:
      try:
        said = self.fetched_run(s, j, error)
      except Exception as e:
        log.warning(f"study {name}: run {j['r']['id']}: Fetch: {e}")
        said = []
      if got is not None:
        got["came"] += len(j["came"])
        got["error"] = got["error"] or error
        for w in said:
          if w != "copied":
            got["said"][w] = got["said"].get(w, 0) + 1
    self.write_results(s)
    log.info(f"study {name}: {sum(len(j['came']) for j in jobs)} files of {len(jobs)} run(s) fetched from {mname} in {time.time() - t0:.0f} s")

  def fetch_jobs(self, s: Study, rows, states) -> list[dict]:
    """What a Fetch, or a look, has of each run (rows) it is at: its job, as fetch_look fills it in."""
    jobs = []
    for r in rows:
      now = self.row_now(r, states.get(r["id"]))
      local = self.local_run_dir(s, r)
      jobs.append({"r": r, "now": now, "local": local, "lack": self.lacking(s, now), "take": {}, "kept": {}, "came": [], "unread": {}, "said": {}, "times": {},
                   "info": {}, "whose": {}, "list": None,
                   "gone": not r["run_dir"] or bool(r["dir_gone"]), "copied": json.loads(r["copied"]) if r["copied"] else None if local.exists() else {}})
    return jobs

  def fetch_look(self, m, s: Study, jobs, timeout=FETCH_TIMEOUT, listing=False) -> None:
    """What of the missing files of runs is there: each one's take {its path here: there} and said {(what, its point):
    (why not, more)}, kept (of the same name here, another: it stays), gone (its directory); info {its path here: (there,
    size, mtime)} and whose {its path here: (what, point: None of one in its directory)} of those taken or kept; listing:
    list, what is in its directory (LIST_MOST and one)."""
    wheres, blocks, names, needs = [], [], set(), {}  # (wheres: whose the files are that a line of the script looks for)
    for j in jobs:
      r, lines = j["r"], []
      for x, lack, _ in j["lack"]:
        own = [*ALWAYS_COLLECT, *((STEP_SCRIPT, STEP_FILE) if r.get("of_attempt") else ())]  # (its copy back failed: its own files too)
        pats = self.paths_of(x, lack) if x.get("when") else [g for p in (own if x["what"] == "stdout" else x["paths"]) for g in collect_globs(p)]
        for g in dict.fromkeys(pats) if not j["gone"] else ():  # (of an output with a condition: of the points it lacks only)
          lines.append(f"files {len(wheres)} {shlex.quote(g)}")
          wheres.append((j, x, None))
      if listing and not j["gone"]:
        lines.append(f"list {r['id']}")
        j["list"] = []
      if lines:
        blocks.append(f"( cd -- {shlex.quote(r['run_dir'])} 2>/dev/null || {{ printf 'D {r['id']}\\0'; exit; }}\n" + "\n".join(lines) + " )\n")
      for x, lack, _ in (z for z in j["lack"] if z[0]["there"]):
        path, why = self.written_at(j["local"], j["now"], x["there"])
        for y in lack:
          if why or not (p := self.filled(path, y)):
            j["said"][(x["what"], y.get("point_slug"))] = ("not there", why)
          else:
            names |= (mine := set(UNSET.findall(p)))
            blocks.append(f'( files {len(wheres)} "{p}" ) 2>/dev/null\n')
            wheres.append((j, x, y))
            needs[len(wheres) - 1] = mine
    head = LOOK_SH.replace("MARK", shlex.quote(MARK)).replace("LIST_MORE", str(LIST_MOST + 1))
    if names:
      ns = " ".join(sorted(names))
      head += VARS_SH.replace("MARK", MARK).replace("NAMES", ns) + f"for v in {ns}; do printf 'V %s\\t%s\\0' \"$v\" \"${{!v}}\"; done\n"
    found, variables = {}, {}
    for part in parts(blocks, SCRIPT_MAX):
      out = m.sh(head + "".join(part) + "true\n", timeout=timeout).decode("utf-8", "surrogateescape")
      for rec in out.partition(MARK + "\0")[2].split("\0"):
        if rec.startswith("L "):
          rid, kind, size, mtime, path = rec[2:].split("\t", 4)
          j = next(j for j in jobs if j["r"]["id"] == int(rid))
          if j["list"] is not None:
            j["list"].append({"path": path, "dir": kind == "d", "size": int(size), "mtime": float(mtime)})
        elif rec.startswith("D "):
          next(j for j in jobs if j["r"]["id"] == int(rec[2:]))["gone"] = True
        elif rec.startswith("V "):
          k, _, v = rec[2:].partition("\t")
          variables[k] = v
        elif rec.startswith("F "):
          which, size, mtime, path = rec[2:].split("\t", 3)
          k, n = which.split()
          found.setdefault(int(k), []).append((path, int(n), int(size), float(mtime)))
    others = {}
    for k, (j, x, y) in enumerate(wheres):  # (in its directory first, all of them: then where they were written)
      for path, n, size, mtime in found.get(k, ()):
        if y is None:
          if path not in RESERVED_FILES - set(ALWAYS_COLLECT) - ({STEP_SCRIPT, STEP_FILE} if j["r"].get("of_attempt") else set()):  # (an attempt's own: its too)
            self.take(j, f"{j['r']['run_dir']}/{path}", path, size, mtime, (x["what"], None))
        else:
          d = f"{y['point_slug']}/" if y.get("point_slug") else ""
          rel = d + (posixpath.basename(path[:n]) + path[n:] if n else posixpath.basename(path))
          if rel in j["take"] or rel in RESERVED_FILES:  # (its directory has it)
            continue
          why = self.not_its_own(s, j, x, path, mtime, variables, others)
          if why:
            j["said"].setdefault((x["what"], y.get("point_slug")), why)
          else:
            self.take(j, path, rel, size, mtime, (x["what"], y.get("point_slug")))
      if y is not None and k not in found:
        unset = [v for v in sorted(needs[k]) if not variables.get(v)]
        j["said"].setdefault((x["what"], y.get("point_slug")), ("not there", f"{', '.join(unset)} is not set there" if unset else None))

  @staticmethod
  def take(j, path, rel, size, mtime, key=None) -> None:
    """A file there to copy to rel in the run's files here: not where there is one. key: (what, point) it is of."""
    if ".." in PurePosixPath(rel).parts:
      return
    try:
      path.encode()
    except UnicodeEncodeError:  # (a name that is no text)
      return
    here = j["local"] / rel
    if os.path.lexists(here):
      with contextlib.suppress(OSError):
        st = here.stat()
        if (st.st_size, int(st.st_mtime)) != (size, int(mtime)):
          j["kept"][rel] = 1
          j["whose"].setdefault(rel, key)
    elif rel not in j["take"]:
      j["take"][rel] = path
      j["info"][rel] = (path, size, mtime)
      j["whose"][rel] = key

  @staticmethod
  def written_at(local: Path, r, there) -> tuple[str, str | None]:
    """(where a run (its row) wrote an output file elsewhere: the path, with the shell variables its own job script (an
    attempt's: its step.sh) sets as it set them, the others left; why that is not known)."""
    script = local / (STEP_SCRIPT if r.get("of_attempt") else RUN_SCRIPT)
    path = set_vars(there, [strip_outputs(script.read_text(errors="replace"))] if script.is_file() else []).replace('"', "")
    job = re.fullmatch(r"(\d+)_(\d+)", r["job"] or "")
    for k, v in zip(("SLURM_ARRAY_JOB_ID", "SLURM_ARRAY_TASK_ID"), job.groups() if job else ()):
      path = re.sub(rf"\$(?:{k}\b|\{{{k}\}})", v, path)
    if path != there and (re.search(r"[$`'\\]", VAR_RE.sub("", path)) or len(path.split()) > len(there.split())):
      return "", f"how its job script sets {', '.join(dict.fromkeys(m[1] or m[2] for m in VAR_RE.finditer(there)))} is not known here"
    if not path.startswith(("/", "~", "$")):  # (OUT=out: in its directory)
      path = f"{r['run_dir']}/{path}"
    no = sorted(ph_names(path) - {*point_values(r), *(row_points(r) or [{"values": {}}])[0]["values"],
                                  *json.loads(r["computed"] or "{}"), "repeat"})
    return path, f"its {', '.join(no)} is not known" if no else None

  @staticmethod
  def filled(path, y) -> str | None:
    """That path as shell_path, with the values of a run or of a point of it (y: point_rows); None: it is none."""
    try:
      return shell_path(path, {**point_values(y), **json.loads(y["computed"] or "{}"), "repeat": str(y["rep"])})
    except ValueError:
      return None

  def not_its_own(self, s: Study, j, x, path, mtime, variables, others) -> tuple[str, str | None] | None:
    """Why a file written elsewhere is not taken as a run's: last written before it began or after it ended, or while
    another run that writes there ran, or after one that began later. None: it is the run's. others: memo of those. (Of
    an attempt: said of attempts.)"""
    r = j["r"]
    one = "attempt" if r.get("of_attempt") else "run"
    began, ended = r["started"] or r["submitted"], r["finished"]
    if not began or not ended:
      return f"may be another {one}'s", "when this one ran is not known"
    if mtime < int(began):
      return "not there", f"the one there is older than this {one}"
    if mtime > ended + LATE:
      return f"changed after this {one}", None
    k = (base_of(r["target"]), x["what"])
    if k not in others:
      others[k] = exact, wild = {}, {}
      for o in self.fetch_view(s, " AND started IS NOT NULL" if s.data_points else " AND (started IS NOT NULL OR submitted IS NOT NULL)")[0].values():
        if base_of(o["target"]) != k[0]:
          continue
        to, why = self.written_at(self.local_run_dir(s, o), o, x["there"])
        for y in point_rows(o) if not why else ():
          if x["code"] in (None, code_of(y)) and (p := self.filled(to, y)):
            p = re.sub(r'\$\{(\w+):\?[^}]*\}|\\([\\"`$])', lambda m: m[2] or variables.get(m[1], ""), p)
            (wild if re.search(r"[*?\[]", p) else exact).setdefault(p, {})[o["id"]] = o
    exact, wild = others[k]
    at = [path, *map(str, PurePosixPath(path).parents)]
    same = [o for p in at for o in exact.get(p, {}).values()] + [o for p, os_ in wild.items() if any(glob_re(p).fullmatch(a) for a in at) for o in os_.values()]
    for o in same:
      o0 = int(o["started"] or o["submitted"])
      if o["id"] != r["id"] and o0 <= mtime and (o0 > began or mtime <= (o["finished"] or time.time()) + 1):
        return f"may be another {one}'s", f"#{o['id']} writes it too, and ran then"
    return None

  def fetch_stream(self, m, s: Study, jobs) -> None:
    """The files to take (fetch_look) as they come, each unpacked beside the run's files here and then put there: not
    where there is one by then."""
    by_path = {}
    for j in jobs:
      for rel, path in j["take"].items():
        by_path.setdefault(path, []).append((j, rel))
    for names in parts([shlex.quote(p) + " " for p in by_path], SCRIPT_MAX):
      script = (f"{TIMES_SH}f=({''.join(names)})\nprintf '%s\\0' \"${{f[@]}}\" | times -L\n"
                "printf '%s\\0' \"${f[@]}\" | LC_ALL=C tar -P -h --hard-dereference --format=gnu --ignore-failed-read --null -T - -cf -\n"
                "rc=$?; [ $rc -le 1 ] || exit $rc\n")
      said = m.sh_stream(script, lambda out: self.fetch_unpack(out, by_path), timeout=COPY_STALL)
      for ln in said.splitlines():
        if (x := NOT_READ.match(ln)) and "No such file" not in x[2]:
          for j, rel in by_path.get(x[1], ()):
            j["unread"][rel] = x[2]

  def fetch_unpack(self, out, by_path) -> None:
    there = read_times(out)
    if not out.fill():
      return
    with tarfile.open(fileobj=out, mode="r|") as tf:
      files = ((by_path[f.name], f) for f in tf if f.isfile() and f.name in by_path)
      for _, fs in itertools.groupby(files, lambda x: x[0][0][0]["r"]["id"]):  # (as they come: a run's one after another)
        job = None
        try:
          for mine, f in fs:
            job = mine[0][0]
            with self.beside(job["local"]) as top:
              with open(top / "file", "wb") as to:
                shutil.copyfileobj(tf.extractfile(f), to, 1 << 20)
              os.chmod(top / "file", f.mode & 0o755 | 0o600)
              os.utime(top / "file", (f.mtime, f.mtime))
              t = time_kept(top / "file", f.mtime, there.get(f.name))  # (to the ns: tar has whole seconds)
              for _, rel in mine:
                if self.put_there(job, top / "file", rel) and t:
                  job["times"][rel] = t
        finally:  # (also when it ends there: what came is known to be shipyard's)
          if job and job["came"] and job["copied"] is not None:
            self.x(f"UPDATE {'attempts' if job['r'].get('of_attempt') else 'runs'} SET copied=? WHERE id=?", (json.dumps(job["copied"]), job["r"]["id"]))

  def put_there(self, job, file: Path, rel) -> bool:
    """A file unpacked put among a run's files here as rel: not where there is one (False then)."""
    to = job["local"] / rel
    if not self.q(f"SELECT 1 FROM {'attempts' if job['r'].get('of_attempt') else 'runs'} WHERE id=?", (job["r"]["id"],)):  # (deleted meanwhile)
      return False
    try:
      to.parent.mkdir(parents=True, exist_ok=True)
      os.link(file, to)
    except (FileExistsError, NotADirectoryError):  # (also: a file here where it needs a directory)
      job["kept"][rel] = 1
      return False
    except OSError:  # (no hard links there)
      shutil.copy2(file, to)
    job["came"].append(rel)
    if job["copied"] is not None:
      st = to.stat()
      job["copied"][rel] = [st.st_size, int(st.st_mtime)]
    return True

  def fetched_run(self, s: Study, j, error) -> list[str]:
    """What came of a run's Fetch kept with it: fetched {what: {what: copied, or why not, more, kept (files of the same name
    here, others: they stayed), of, at}}; its values anew. What it says of each output missing (copied, not there, …)."""
    rid, local, tbl = j["r"]["id"], j["local"], self.fetch_table(s)
    r = self.q(f"SELECT * FROM {tbl} WHERE id=?", (rid,))
    if not r:
      if j["came"]:
        self.remove_local(local)
      return []
    r, fetched, at = r[0], json.loads(r[0]["fetched"] or "{}"), time.time()
    still = {x["what"]: lack for x, lack, _ in self.lacking(s, j["now"])}
    for x, _, _ in j["lack"]:
      e = {"what": "copied", "at": at, "of": x["of"]}
      if lack := still.get(x["what"]):
        paths = self.paths_of(x, lack)
        unread = next((f"{rel}: {why}" for rel, why in j["unread"].items() if any(path_matches(glob_re(p), rel, p) for p in paths)), None)
        said = [j["said"][k] for y in lack if (k := (x["what"], y.get("point_slug"))) in j["said"]]
        said = next((w for w in said if w[0] != "not there"), None) or next((w for w in said if w[1]), None)
        if error or unread:
          e.update(what="not copied", more=error or unread)
        elif said and not (j["gone"] and said[0] == "not there"):
          e.update({"what": said[0], **({"more": said[1]} if said[1] else {})})
        else:
          e["what"] = "directory gone" if j["gone"] else "not there"
      fetched[x["what"]] = e
    if j["kept"] and j["lack"]:
      fetched[j["lack"][0][0]["what"]]["kept"] = list(j["kept"])[:20]
    self.x(f"UPDATE {tbl} SET fetched=? WHERE id=?", (json.dumps(fetched), rid))
    if j["times"]:  # (with those it had: of the files copied back before)
      self.x(f"UPDATE {tbl} SET times=? WHERE id=?", (json.dumps({**json.loads(r["times"] or "{}"), **j["times"]}), rid))
    if j["came"]:
      self.values_anew(s, r, j["now"])
    return [fetched[x["what"]]["what"] for x, _, _ in j["lack"]]

  @staticmethod
  def fetched_said(r) -> dict | None:
    """What the last Fetch of a run (row) says: {at, copied: how many of those missing, kept: the files of the same name here, that stayed}."""
    got = list(json.loads(r["fetched"] or "{}").values())
    at = max((x["at"] for x in got), default=0)
    now = [x for x in got if x["at"] == at]
    return {"at": at, "copied": sum(x["what"] == "copied" for x in now), "kept": [f for x in now for f in x.get("kept", [])]} if got else None

  def values_anew(self, s: Study, r, now) -> None:
    """A run's values taken anew from its files here (now: row_now of it); its points' values as it ran."""
    local = self.local_run_dir(s, now if s.data_points else r)
    kept = [x for x in json.loads(r["problems"] or "[]") if x.startswith("collect: ") and not (copy_failed(x) and (local / "stdout").is_file())]
    if s.data_points:  # (an attempt: as copied back, attcopy.py)
      metrics, problems = extract_metrics(s, local, {**point_values(now), **json.loads(r["computed"] or "{}")}, off=self.attempt_off(s, r))
      self.x("UPDATE attempts SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(kept + problems), r["id"]))
    elif r["points"]:
      new = [{**x, "metrics": y["metrics"], "problems": y["problems"]} for x, y in zip(json.loads(r["points"]), point_metrics(s, local, now, self.not_expected(s, now)))]
      self.x("UPDATE runs SET points=?, problems=? WHERE id=?", (json.dumps(new), json.dumps(kept), r["id"]))
    else:
      metrics, problems = extract_metrics(s, local, point_values(now), off=self.not_expected(s, now).get(now["slug"], ()))
      self.x("UPDATE runs SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(kept + problems), r["id"]))
