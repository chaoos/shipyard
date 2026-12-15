"""Following the runs' jobs: polling them, copying back what they made, writing the results."""

from __future__ import annotations
import contextlib
import fcntl
import hashlib
import itertools
import json
import os
import re
import shlex
import shutil
import tarfile
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from ..hub import NotFound, job_state_sh
from ..common import MARK, log
from ..names import base_of
from ..studies import (col_of, ph_names, point_metrics, point_rows, ALWAYS_COLLECT, failure_reason,
                       RESERVED_FILES, derive_values, file_pattern, row_env, run_files, listing_cache, summary_csv,
                       FAILED, FINAL, extract_metrics, results_csv, run_dir_name, write_if_changed, point_dir_of)
from .helpers import SLURM_STATES, POLL_RUNNING, POLL_PENDING, LOST_AFTER, sacct_ids, sacct_time
from .arrays import not_warm
from .states import run_order

if TYPE_CHECKING:
  from ..studies import Study

COPY_STALL = 1800  # s without a byte of a run's files: the copy ends (one that goes on may take as long as it needs)
# what tar says of a file it could not read (one gone meanwhile: No such file), find of a directory
NOT_READ = re.compile(r"(?:tar: (?:\./)?|find: ')(.+?)'?: (?:Warning: )?((?:Cannot |Read error|File shrank|Permission denied).*)")


class Collecting:
  """Yard: following the runs' jobs, copying back, writing results."""

  # following the jobs (§7)
  def poll_runs(self, force_study=None):
    """(poller) The state of the jobs of runs that are not final yet, per machine in one call, as often as they
    need (running: every POLL_RUNNING s, only pending: every POLL_PENDING s). force_study: now, that study's."""
    rows = self.q("SELECT runs.*, arrays.launcher, arrays.jobdir, arrays.job AS array_job FROM runs "
                  "JOIN arrays ON arrays.id = runs.array WHERE runs.state IN ('pending', 'running')")
    by_machine = defaultdict(list)
    for r in rows:
      by_machine[base_of(r["target"])].append(r)
    due = getattr(self, "_run_poll_at", {})
    self._run_poll_at = due
    now = time.time()
    copying = getattr(self, "_copying", set())
    for r in self.q("SELECT id, target FROM runs WHERE copying IS NOT NULL"):  # (a copy cut short: shipyard stopped)
      try:
        m = self.machine(base_of(r["target"]))
        if r["id"] not in copying and not m.disconnected:
          self.run_finished(m, r["id"])
      except Exception as e:
        log.warning(f"run {r['id']}: copying its files back: {e}")
    self.fetch_left()
    for name, rs in by_machine.items():
      forced = force_study and any(r["study"] == force_study for r in rs)
      if not forced and now < due.get(name, 0):
        continue
      busy = any(r["state"] == "running" or r["launcher"] == "shell" for r in rs)  # (the shell launcher: they start soon)
      due[name] = now + (POLL_RUNNING if busy else POLL_PENDING)
      try:
        self.poll_machine_runs(name, rs)
      except Exception as e:
        self.poll_errors[name] = f"runs: {e}"
        log.warning(f"runs on {name}: {e}")

  def poll_machine_runs(self, name, rs):
    m = self.machine(name)
    if m.disconnected:
      return
    q = shlex.quote
    jobs = sorted({r["array_job"] for r in rs if r["launcher"] == "slurm" and r["array_job"]})
    runners = {r["array"]: r["jobdir"] for r in rs if r["launcher"] == "shell"}
    # (times as dates, whatever the login sets: SLURM_TIME_FORMAT=relative gives "Tomorr 08:30", "22:00:28")
    parts = ["export SLURM_TIME_FORMAT=standard"]
    if jobs:
      ids = ",".join(jobs)
      parts.append(f"squeue --me -h -r -j {ids} -o '%i|%T|%r|%S|%N' 2>/dev/null; true")
    parts.append(f'echo "{MARK}"')
    if jobs:
      parts.append(f"sacct -X -n -P -j {ids} --format=JobID,State,ExitCode,Start,End,ElapsedRaw,NodeList,NNodes 2>/dev/null; true")
    parts.append(f'echo "{MARK}"')
    for r in rs:
      d = q(r["run_dir"])
      parts.append(f'echo "R {r["id"]}|$(cat {d}/shipyard.started 2>/dev/null)|$(cat {d}/shipyard.exit 2>/dev/null)|'
                   f'$([ -e {d}/shipyard.cancel ] && echo c)"')
    for aid, jd in runners.items():
      parts.append(f'echo "A {aid}|{job_state_sh(q(jd + "/runner"))}|$([ -e {q(jd)}/runner/cancel ] && echo c)"')
    out = m.sh("\n".join(parts) + "\n", timeout=120).decode("utf-8", "replace")
    self.poll_errors.pop(name, None)
    sq_text, sa_text, files_text = (out.split(MARK + "\n") + ["", "", ""])[:3]
    sq = {}
    for line in sq_text.splitlines():
      f = line.split("|")
      if len(f) >= 5:
        sq[f[0]] = {"state": f[1], "reason": f[2], "start": f[3], "nodes": f[4]}
    sa = {}
    for line in sa_text.splitlines():
      f = line.split("|")
      if len(f) >= 8:
        for jid in sacct_ids(f[0]):
          sa[jid] = {"state": f[1].split()[0] if f[1] else "", "exit": f[2], "start": sacct_time(f[3]), "end": sacct_time(f[4]),
                      "elapsed": int(f[5]) if f[5].isdigit() else None, "nodes": f[6], "nnodes": int(f[7]) if f[7].isdigit() else None}
    marks, runner = {}, {}
    for line in files_text.splitlines():
      if line.startswith("R "):
        rid, started, ex, canc = (line[2:].split("|") + ["", "", ""])[:4]
        ex = ex.split()  # (exit code and the time it ended)
        marks[int(rid)] = {"started": started.split(), "exit": ex[0] if ex else "", "cancel": bool(canc.strip()),
                           "ended": float(ex[1]) if len(ex) > 1 and ex[1].isdigit() else None}
      elif line.startswith("A "):
        aid, st, canc = (line[2:].split("|") + ["", ""])[:3]
        runner[int(aid)] = {"state": st.strip(), "cancel": bool(canc.strip())}
    now = time.time()
    for r in rs:
      mk = marks.get(r["id"], {"started": [], "exit": "", "cancel": False})
      started = float(mk["started"][0]) if mk["started"] and mk["started"][0].isdigit() else None
      host = mk["started"][1] if len(mk["started"]) > 1 else None
      upd = {}
      if r["launcher"] == "slurm":
        j, e, a = sq.get(r["job"]), sa.get(r["job"]), None
        if j and j["state"] in ("PENDING", "CONFIGURING", "REQUEUED", "SUSPENDED"):
          upd = {"state": "pending", "reason": j["reason"], "est_start": j["start"] if j["start"] not in ("N/A", "") else None}
        elif j:
          upd = {"state": "running", "reason": None, "nodelist": j["nodes"], "started": started or r["started"] or now}
        elif e and e["state"] in ("PENDING", "RUNNING", "REQUEUED", "SUSPENDED", "COMPLETING"):
          upd = {"state": "running" if e["state"] != "PENDING" else "pending", "started": e["start"] or started}
        elif e:
          a = SLURM_STATES.get(e["state"], "failed")
          if a == "completed" and mk["exit"] not in ("", "0"):
            a = "failed"
          if a == "cancelled" and not e["start"] and not mk["cancel"]:  # (Slurm: what it waited for did not complete)
            after = json.loads(r["after"] or "[]")
            bad = self.q(f"SELECT id FROM runs WHERE id IN ({','.join('?' * len(after))}) AND state IN ({','.join('?' * len(FAILED))}) ORDER BY id", (*after, *FAILED))
            if bad or after and (r["reason"] or "").startswith("Dependency"):
              upd["error"] = not_warm(bad[0]["id"] if bad else after[-1])
          upd = {**upd, "state": a, "exit_code": e["exit"], "started": e["start"] or started, "finished": e["end"] or now,
                 "elapsed": e["elapsed"], "nodelist": e["nodes"], "nnodes": e["nnodes"],
                 "node_hours": (e["nnodes"] or 0) * (e["elapsed"] or 0) / 3600}
        elif mk["exit"] != "":
          a = "completed" if mk["exit"] == "0" else "cancelled" if mk["exit"] == "cancelled" else "failed"
          end = mk.get("ended") or now
          upd = {"state": a, "exit_code": mk["exit"], "finished": end, "started": started,
                 "elapsed": end - started if started else None}
        elif mk["cancel"]:
          upd = {"state": "cancelled", "finished": now, "started": started}
        elif now - (r["submitted"] or now) > LOST_AFTER:
          upd = {"state": "lost", "error": "in neither squeue nor sacct", "finished": now}
      else:
        ru = runner.get(r["array"], {"state": "lost", "cancel": False})
        nn = int(r["nnodes"] or 1)
        if mk["exit"] != "":
          a = "completed" if mk["exit"] == "0" else "cancelled" if mk["exit"] == "cancelled" else "failed"
          end = mk.get("ended") or now
          upd = {"state": a, "exit_code": mk["exit"], "finished": end, "started": started, "nodelist": host, "nnodes": nn, "reason": None,
                 "elapsed": end - started if started else None, "node_hours": nn * (end - started) / 3600 if started else None}
        elif ru["state"] == "running":
          upd = ({"state": "running", "started": started, "nodelist": host, "nnodes": nn, "reason": None} if started
                 else {"state": "pending", "reason": "waiting for its turn: runs on this machine one after another "
                                                      "(Configuration → machine → Running studies: runs at once)"})
        else:
          gone = "cancelled" if ru["cancel"] or mk["cancel"] else "lost"
          upd = {"state": gone, "finished": now, "started": started,
                 "error": None if gone == "cancelled" else "the shell launcher ended without running it to the end"}
      if upd and any(r.get(k) != v for k, v in upd.items()):
        if upd["state"] in FINAL:  # (it ended: its files being copied back, said with its state)
          upd["copying"] = time.time()
        self.x(f"UPDATE runs SET {', '.join(f'{k}=?' for k in upd)} WHERE id=?", (*upd.values(), r["id"]))
        if upd["state"] in FINAL:
          self.run_finished(m, r["id"])

  def run_finished(self, m, run_id):
    """A run ended: copy its outputs back (collect), extract its metrics, write the study's results table; then it
    is no longer copying (a copy cut short, shipyard stopped: done again, poll_runs)."""
    self._copying = getattr(self, "_copying", set())
    if run_id in self._copying:
      return
    self._copying.add(run_id)
    try:
      self.copy_back(m, run_id)
    finally:
      self._copying.discard(run_id)
      self.x("UPDATE runs SET copying=NULL WHERE id=?", (run_id,))

  def copy_back(self, m, run_id):
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    try:
      s = self.study(r["study"])
    except (ValueError, NotFound) as e:
      self.x("UPDATE runs SET problems=? WHERE id=?", (json.dumps([str(e)]), run_id))
      return
    problems, metrics = [], {}
    try:
      local = self.collect_run(m, s, r, problems)
      if r["points"]:  # (several points: the values of each, from its files)
        self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps(point_metrics(s, local, r)), run_id))
      else:
        metrics, more = extract_metrics(s, local, json.loads(r["point"]))
        problems += more
      if r["state"] in FAILED and r["state"] != "cancelled" and not r["error"]:  # (why: from its output)
        self.x("UPDATE runs SET error=? WHERE id=?", (failure_reason(local, r["exit_code"]) or None, run_id))
    except Exception as e:
      problems.append(f"collect: {e}")
    self.x("UPDATE runs SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), run_id))
    self.write_results(s)

  def local_run_dir(self, s: Study, r) -> Path:
    """A run's files copied back: its own directory, by its id (its place among those of its point may move)."""
    return s.runs_dir / run_dir_name(r["target"]) / r["slug"] / str(r["id"])

  @staticmethod
  def rmdir_empty(local: Path) -> None:
    """The point's and the machine's directories of a run's files copied back: away if they are empty."""
    for d in (local.parent, local.parent.parent):
      with contextlib.suppress(OSError):
        d.rmdir()

  @staticmethod
  def copy_leftovers(local: Path) -> None:
    """What a copy of the run's files cut short (shipyard killed) left beside local: away; not one another shipyard is
    at (the server, the CLI): its lock is held."""
    for d in local.parent.glob(f".{local.name}.copying-*"):
      try:
        with open(d / "lock", "r+") as f:
          fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
      except BlockingIOError:
        continue
      except OSError:  # (no lock to tell by: an old one)
        with contextlib.suppress(OSError):
          if time.time() - d.stat().st_mtime < 86400:
            continue
      if (d / "was").exists() and not local.exists():  # (killed while it put the new ones in their place)
        (d / "was").rename(local)
      shutil.rmtree(d, ignore_errors=True)

  def remove_local(self, local: Path) -> None:
    """A run's files copied back, away (with what a copy cut short left, and the directories empty then)."""
    self.copy_leftovers(local)
    shutil.rmtree(local, ignore_errors=True)
    self.rmdir_empty(local)

  @contextlib.contextmanager
  def beside(self, local: Path):
    """A directory beside a run's files here (.ID.copying-…) to unpack into, away after; its lock held: no leftover."""
    local.parent.mkdir(parents=True, exist_ok=True)
    top = Path(tempfile.mkdtemp(prefix=f".{local.name}.copying-", dir=local.parent))
    try:
      with open(top / "lock", "w") as lock:
        with contextlib.suppress(OSError):
          fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield top
    finally:
      shutil.rmtree(top, ignore_errors=True)
      self.rmdir_empty(local)

  def collect_run(self, m, s: Study, r, problems: list | None = None) -> Path:
    """The run's files (stdout, stderr, what collect names) into <study dir>/runs/TARGET/POINT/ID/, unpacked as they
    come into a directory of its own beside it (.ID.copying-…), in its place once all are there: a copy that fails
    leaves what was there. problems: the files that could not be read or unpacked are added to it."""
    pats = " ".join(shlex.quote(p) for p in ALWAYS_COLLECT + s.collect)  # (expanded once, below: a name with spaces stays one)
    skip = " ".join(sorted(RESERVED_FILES - set(ALWAYS_COLLECT)))  # (shipyard's own: not with a wildcard such as *)
    # (a directory a pattern matches: the files in it; each file once; tar's 1: one changed while it was read)
    script = (f"cd {shlex.quote(r['run_dir'])} 2>/dev/null || exit 0\nshopt -s nullglob globstar\nf=()\ndeclare -A seen\n"
              f"for x in {skip}; do seen[$x]=1; done\n"
              f"IFS=\nadd() {{ [ -z \"${{seen[$1]}}\" ] && seen[$1]=1 && f+=(\"$1\"); }}\n"
              f"for p in {pats}; do for x in $p; do if [ -f \"$x\" ]; then add \"$x\"; elif [ -d \"$x\" ]; then "
              f"while IFS= read -r -d '' y; do add \"$y\"; done < <(LC_ALL=C find \"$x\" -type f -print0); fi; done; done\n"
              f"[ ${{#f[@]}} -gt 0 ] || exit 0\n"
              f"LC_ALL=C tar --format=gnu --ignore-failed-read --null -T <(printf './%s\\0' \"${{f[@]}}\") -cf -\n"
              f"rc=$?; [ $rc -le 1 ] || exit $rc\n")
    local, missing = self.local_run_dir(s, r), []

    def unpack(out, to):
      if not out.fill():  # (no files)
        return
      with tarfile.open(fileobj=out, mode="r|") as tf:
        for f in tf:
          f.name = f.name.removeprefix("./")
          try:
            tf.extract(f, to, filter="data")
          except tarfile.FilterError as e:  # (a link that leads out of its directory, or is absolute: the others still)
            missing.append(f"{f.name}: a link to {f.linkname} (only relative ones within the run's directory are)" if f.islnk() or f.issym() else str(e))
    self.copy_leftovers(local)
    with self.beside(local) as top:
      new = top / "files"
      new.mkdir()
      said = m.sh_stream(script, lambda out: unpack(out, new), timeout=COPY_STALL)
      if local.exists():
        local.rename(top / "was")
      try:
        new.rename(local)
      except OSError:
        if (top / "was").exists():
          (top / "was").rename(local)
        raise
    missing += [f"{x[1]}: {x[2]}" for ln in said.splitlines() if (x := NOT_READ.match(ln)) and "No such file" not in x[2]]
    missing = list(dict.fromkeys(missing))  # (a directory two patterns match: said once)
    if missing and problems is not None:
      problems.append("collect: not copied back: " + "; ".join(missing[:5]) + (f"; and {len(missing) - 5} more" if len(missing) > 5 else ""))
    copied = {}  # (what shipyard copied, as it then was: a file made or changed here later is told apart)
    for f in local.rglob("*"):
      if f.is_file() and not f.is_symlink():
        st = f.stat()
        copied[str(f.relative_to(local))] = [st.st_size, int(st.st_mtime)]
    self.x("UPDATE runs SET copied=?, asked=?, copied_at=? WHERE id=?", (json.dumps(copied), json.dumps(s.collect), time.time(), r["id"]))
    return local

  @staticmethod
  def mark_made_here(r, root: Path, rel: str, entries: list) -> None:
    """Entries of a run's files copied back that shipyard did not copy: here "made" (a script that read them wrote it
    here, …; a directory: nothing copied in it), "changed" (copied, changed here since). Runs copied back before shipyard
    kept what it copied: a file whose change time is its modification time was written here (what shipyard unpacked
    has the time it had on the machine)."""
    copied = json.loads(r.get("copied") or "null")
    dirs = {str(p) for k in copied or {} for p in Path(k).parents} if copied is not None else set()
    for e in entries:
      p = f"{rel}/{e['name']}" if rel else e["name"]
      if copied is not None:
        if e["dir"]:
          if p not in dirs:
            e["here"] = "made"
        elif p not in copied:
          e["here"] = "made"
        elif e.get("size") is not None and e.get("mtime") is not None and [e["size"], int(e["mtime"])] != copied[p]:
          e["here"] = "changed"
      else:  # (a directory: each file in it, the first 500, made here)
        fs = [root / p] if not e["dir"] else list(itertools.islice((f for f in (root / p).rglob("*") if not f.is_dir()), 501))
        try:
          if 0 < len(fs) <= 500 and all((st := f.lstat()).st_mtime_ns == st.st_ctime_ns for f in fs):
            e["here"] = "made"
        except OSError:
          continue

  def write_results(self, s: Study, again=False) -> bool:
    """The results folder: results.csv (a row per finished run that is current and not left out) and
    files/TARGET/POINT/ID/… (the files kept whole, by their run's id; their column has the path in the folder). again:
    the values are taken anew from the runs' copied-back files (after the values taken changed). Each run's directory is listed once."""
    with listing_cache():
      return self._write_results(s, again)

  def _write_results(self, s: Study, again=False) -> bool:
    states = self.run_states(s)  # (only those that are to count, as they would run now, of points the study has)
    rows = self.q("SELECT * FROM runs WHERE study=?", (s.name,))
    keep = self.files_kept(s, [r for r in rows if not self.local_run_dir(s, r).is_dir()])
    rows = [r for r in rows if any(x["use"] for x in states[r["id"]]["points"].values())]
    rows = [self.row_now(r, states[r["id"]]) for r in sorted(rows, key=lambda r: (r["target"], r["slug"], run_order(r)))]
    whole = [col_of(e) for e in s.extract if e.get("how") == "file"]
    builds = {}
    out, expanded = [], []
    for r in rows:  # (a run of several points: a row per point)
      if again and r["points"] and self.local_run_dir(s, r).is_dir():
        pts = point_metrics(s, self.local_run_dir(s, r), r)
        ran = json.loads(self.one("SELECT points FROM runs WHERE id=?", (r["id"],))["points"])
        new = [{**x, "metrics": y["metrics"], "problems": y["problems"]} for x, y in zip(ran, pts)]  # (its values: as it ran)
        if new != ran:
          self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps(new), r["id"]))
        r = {**r, "points": json.dumps(pts)}
      expanded += point_rows(r)
    for r in expanded:
      ps = r.get("point_slug") or r["slug"]
      now = states[r["id"]]["points"][ps]
      rep = now["rep"] or r["rep"]  # (its place among those that count; a run that does not, a failed one: as submitted)
      if not now["use"] or not s.run_in(r["target"], ps, rep):  # (the runs selected: Post-process)
        continue
      local = self.local_run_dir(s, r)
      metrics = json.loads(r["metrics"] or "{}")
      if again and local.is_dir() and not r.get("point_slug"):
        metrics, problems = extract_metrics(s, local, json.loads(r["point"] or "{}"))
        problems = [x for x in json.loads(r["problems"] or "[]") if x.startswith("collect: ")] + problems  # (of its copy: still so)
        if json.dumps(metrics) != (r["metrics"] or "{}") or json.dumps(problems) != (r["problems"] or "[]"):
          self.x("UPDATE runs SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), r["id"]))
      under_point = f"files/{run_dir_name(r['target'])}/{ps}/{r['id']}"
      under_run = f"files/{run_dir_name(r['target'])}/{r['slug']}/{r['id']}"  # (a file all the points of a run share: once)
      rc = json.loads(r["point"] or "{}").get("code")
      ex_file = {col_of(e): e.get("file") or "stdout" for e in s.extract if e.get("code") in (None, rc)}
      dep = s.one_run_dep | ({"code", "variant"} if r.get("point_slug") and s.groups else set()) | ({"point_dir"} if r.get("point_slug") else set())  # (a run of several builds: each its code, variant)
      under = lambda name: under_point if ph_names(s.output_paths.get(name, name)) & dep else under_run  # noqa: E731
      for name in whole:
        if name in metrics and name in ex_file:
          metrics[name] = self.keep_files(s, local, under(ex_file[name]), metrics[name], keep, r.get("point_slug") if under(ex_file[name]) == under_point else None)
      if local.is_dir():  # (the files kept: their column has their path in the folder)
        values = {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}
        for name in s.keep:
          rels = [str(f.relative_to(local)) for f in run_files(local, file_pattern(s.output_paths.get(name, name), values, point_dir_of(r)))]
          if rels:
            metrics[name] = self.keep_files(s, local, under(name), rels[0] if len(rels) == 1 else rels, keep, r.get("point_slug") if under(name) == under_point else None)
      if s.derive_cols:  # (the derived columns: of the values taken and the run's)
        metrics.update(derive_values(s.derive_cols, row_env({**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}, metrics, dict(r, rep=rep)))[0])
      b = builds.get(r["build"])
      if r["build"] and b is None:
        b = builds[r["build"]] = (self.q("SELECT * FROM builds WHERE id=?", (r["build"],)) or [{}])[0]
      b = b or {}
      out.append({"target": r["target"], "values": {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}, "rep": rep, "ran_rep": r["rep"],
                  "warm": now["warm"], "state": r["state"],
                  "build": r["build"], "commit": b.get("sha"),
                  "fingerprint": hashlib.sha1(b["fingerprint"].encode()).hexdigest()[:12] if b.get("fingerprint") else None,
                  "job": r["job"], "nnodes": r["nnodes"], "elapsed": r["elapsed"], "node_hours": r["node_hours"],
                  "metrics": metrics})
    files = s.results_dir / "files"
    if files.is_dir():  # (what is no longer kept: away)
      for p in sorted(files.rglob("*"), key=lambda p: -len(p.parts)):
        if p.is_file() and p not in keep:
          p.unlink()
        elif p.is_dir() and not any(p.iterdir()):
          p.rmdir()
    summary = s.results_dir / "summary.csv"
    if s.combine:
      write_if_changed(summary, summary_csv(s, out, s.combine))
    elif summary.exists():
      summary.unlink()
    return write_if_changed(s.results, results_csv(s, out))

  def files_kept(self, s: Study, rows) -> set:
    """The results folder's files of the runs whose directory here is gone: the only ones there are, so they stay,
    whether a run is in the results or not (under rN, as a run of before one pool had them: by its id now)."""
    top, out = s.results_dir / "files", set()
    if not top.is_dir() or not rows:
      return out
    was = {m["run"]: m["old_rep"] for m in self.q("SELECT run, old_rep FROM moves WHERE old_study=?", (s.name,))}
    for r in rows:
      for slug in dict.fromkeys([r["slug"], *(x["slug"] for x in json.loads(r["points"] or "[]"))]):
        d = top / run_dir_name(r["target"]) / str(slug) / str(r["id"])
        old = d.with_name(f"r{was.get(r['id'])}")
        if r["id"] in was and old.is_dir() and not d.exists():
          old.rename(d)
        out |= {f for f in d.rglob("*") if f.is_file()}
    return out

  def keep_files(self, s: Study, local: Path, under: str, rels, keep: set, point_dir: str | None = None):
    """A run's files kept whole (rels: a path in its copied-back directory, or a list) into the results folder, under
    under/ (a hard link where it can, else a copy; one already there and the same: left): their paths there. point_dir:
    the point's directory in the run's (under/ is the point's already: a file in it without it)."""
    def one(rel):
      src = local / rel
      if point_dir and rel.startswith(point_dir + "/"):
        rel = rel[len(point_dir) + 1:]
      dest = s.results_dir / under / rel
      keep.add(dest)
      try:
        if dest.exists() and (os.path.samefile(src, dest) or (dest.stat().st_size, int(dest.stat().st_mtime))
                                                               == (src.stat().st_size, int(src.stat().st_mtime))):
          return f"{under}/{rel}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.tmp")
        tmp.unlink(missing_ok=True)
        try:
          os.link(src, tmp)
        except OSError:
          shutil.copy2(src, tmp)
        tmp.replace(dest)
      except OSError as e:
        log.warning(f"study {s.name}: {src} not kept in the results: {e}")
      return f"{under}/{rel}"
    return [one(x) for x in rels] if isinstance(rels, list) else one(rels)
