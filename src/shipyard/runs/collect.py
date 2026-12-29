"""Following the runs' jobs: polling them, copying back what they made, writing the results."""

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
import tempfile
import threading
import time
from collections import defaultdict
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from ..hub import NotFound, job_state_sh
from ..common import MARK, log
from ..names import base_of, sh_path
from ..studies import (point_metrics, ALWAYS_COLLECT, CURRENT, failure_reason, RESERVED_FILES, summary_csv,
                       FAILED, FINAL, extract_metrics, results_csv, run_dir_name, write_if_changed)
from ..studies.values import point_values
from .helpers import SLURM_STATES, POLL_RUNNING, POLL_PENDING, LOST_AFTER, TIMES_SH, read_times, sacct_ids, sacct_time, time_kept
from .arrays import not_warm
from .steps import loads, squeue_sh, squeue_steps, steps_asked

if TYPE_CHECKING:
  from ..studies import Study

COPY_STALL = 1800  # s without a byte of a run's files: the copy ends (one that goes on may take as long as it needs)
# what tar says of a file it could not read (one gone meanwhile: No such file), find of a directory
NOT_READ = re.compile(r"(?:tar: (?:\./)?|find: ')(.+?)'?: (?:Warning: )?((?:Cannot |Read error|File shrank|Permission denied).*)")


class Collecting:
  """Yard: following the runs' jobs, copying back, writing results."""

  # following the jobs (§7)
  def poll_runs(self, force_study=None, wait=True):
    """(poller) The state of the jobs of runs that are not final yet, per machine in one call, as often as they need (running:
    every POLL_RUNNING s, only pending: every POLL_PENDING s); the files of those that ended are copied back. Each machine is
    asked, and copied from, on threads of its own: one that hangs holds up its own only. wait: until all of it is done; else
    one still asked is left. force_study: now, that study's machines only."""
    mine, args = (" AND runs.study=?", (force_study,)) if force_study else ("", ())
    left, copies = defaultdict(list), []
    for r in self.q(f"SELECT id, target FROM runs WHERE copying IS NOT NULL{mine} ORDER BY id", args):  # (a copy cut short: shipyard stopped)
      left[base_of(r["target"])].append(r["id"])
    for name, ids in left.items():
      self.copy_apart(name, ids, copies)
    self.fetch_left()
    polls = self.poll_jobs(force_study)  # (the jobs of Runs: follow.py)
    self.copy_attempts_left(force_study)
    by_machine = defaultdict(list)
    for r in self.q("SELECT runs.target, runs.state, arrays.launcher FROM runs JOIN arrays ON arrays.id = runs.array "
                    f"WHERE runs.state IN ('pending', 'running'){mine}", args):
      by_machine[base_of(r["target"])].append(r)
    due = self._run_poll_at = getattr(self, "_run_poll_at", {})
    now = time.time()
    for name, rs in by_machine.items():
      if not force_study and now < due.get(name, 0):
        continue
      if t := self.apart(("runs", name), partial(self.poll_runs_of, name, copies), after=wait):
        busy = any(r["state"] == "running" or r["launcher"] == "shell" for r in rs)  # (the shell launcher: they start soon)
        due[name] = now + (POLL_RUNNING if busy else POLL_PENDING)
        polls.append(t)
    self.steps_due(mine, args, copies)  # (Slurm asked again of the steps of runs that ended: it said some were running)
    before = None if force_study else self.apart(("steps",), self.steps_of_before)  # (runs of before: from their files here)
    if wait:
      for t in polls:
        t.join()
      for t in copies:
        t.join()
      for t in self.apart_of("acopies"):  # (attempts' copies, started by the polls: the command line exits after)
        t.join()
      if before:
        before.join()

  def poll_runs_of(self, name, copies: list):
    """The runs of a machine (copies: the thread that copies back those that ended, added)."""
    ended = []
    try:
      self.poll_machine_runs(name, ended)
    except Exception as e:
      if self.poll_errors.get(name) != f"runs: {e}":  # (said once)
        log.warning(f"runs on {name}: {e}")
      self.poll_errors[name] = f"runs: {e}"
    self.copy_apart(name, ended, copies)

  def poll_machine_runs(self, name, ended: list):
    rs = [r for r in self.q("SELECT runs.*, arrays.launcher, arrays.jobdir, arrays.job AS array_job FROM runs JOIN arrays ON arrays.id = runs.array "
                            "WHERE runs.state IN ('pending', 'running') ORDER BY runs.id") if base_of(r["target"]) == name]
    m = self.machine(name)
    if m.disconnected or not rs:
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
    stepping = self.stepping(rs)
    if stepping:  # (at which job step those running are: slurmctld lists the steps of these jobs only)
      parts += [f'echo "{MARK}"', squeue_sh(sorted({r["job"] for r in stepping}))]
    out = m.sh("\n".join(parts) + "\n", timeout=120).decode("utf-8", "replace")
    self.poll_errors.pop(name, None)
    sq_text, sa_text, files_text, now_text = (out.split(MARK + "\n") + ["", "", "", ""])[:4]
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
          if a == "cancelled" and not (e["start"] and (e["elapsed"] or started)) and not mk["cancel"]:  # (it never began (its start: none, or when it was cancelled): what it waited for did not complete)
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
          ended.append(r["id"])
    try:
      self.steps_now([r for r in stepping if r["id"] not in ended], squeue_steps(now_text))
    except Exception as e:
      log.warning(f"runs on {name}: at which job step: {e}")

  def stepping(self, rs) -> list:
    """Of a machine's runs under way, those running with Slurm whose job step is asked (steps_asked); runs that went in
    before their launches were counted: counted now, once."""
    out = []
    for r in rs:
      try:
        st = loads(r["steps"])
        if st is None or "of" not in st:
          st = self.steps_first(r)
      except Exception as e:
        log.warning(f"run {r['id']}: its job steps: {e}")
        continue
      if r["launcher"] == "slurm" and r["state"] == "running" and r["job"] and steps_asked(st):
        out.append(r)
    return out

  def copy_apart(self, name, ids, copies: list):
    """Runs of a machine that ended (marked copying) copied back on a thread of its own, behind those it is at: added to
    copies. Not while the machine is disconnected, or gone: they stay marked, and are when it is there again."""
    if not ids:
      return
    try:
      if self.machine(name).disconnected:
        return
      self._copies_off.pop(name, None)
    except ValueError as e:
      if self._copies_off.get(name) != str(e):  # (said once)
        log.warning(f"runs on {name}: copying their files back: {e}")
      self._copies_off[name] = str(e)
      return
    ids = [i for i in ids if self.to_copy(i)]
    if ids:
      copies.append(self.apart(("copies", name), partial(self.copy_runs, name, ids), after=True))

  def to_copy(self, run_id) -> bool:
    """Whether nobody here is at a run's copy yet: it is this one's then (until out of _copying)."""
    with self._apart_lock:
      if run_id in self._copying:
        return False
      self._copying.add(run_id)
      return True

  def copy_runs(self, name, ids):
    """Their files copied back, a run after the other; Slurm asked first of the steps of all, in one sacct (each run's
    steps written once its files, its captures, are here)."""
    slurm, said = [], None
    try:
      m = self.machine(name)
      slurm = self.slurm_runs([i for i in ids if self.q("SELECT 1 FROM runs WHERE id=? AND copying IS NOT NULL", (i,))]) if not m.disconnected else []
      said = self.ask_steps(m, slurm) if slurm else None
    except Exception as e:
      log.warning(f"runs on {name}: their job steps: {e}")
    asked = {r["id"] for r in slurm}
    for i in ids:
      copied = False
      try:
        m = self.machine(name)
        if not m.disconnected and self.q("SELECT 1 FROM runs WHERE id=? AND copying IS NOT NULL", (i,)):  # (else deleted, or copied meanwhile)
          copied = True
          self.copy_ended(m, i)
      except Exception as e:
        log.warning(f"run {i}: copying its files back: {e}")
      finally:
        self._copying.discard(i)
      try:
        if copied:
          self.write_steps(i, None if said is None else said.get(i, []), tries=1) if i in asked else self.write_steps(i)
      except Exception as e:
        log.warning(f"run {i}: its job steps: {e}")

  def run_finished(self, m, run_id):
    """A run ended: copy_ended, unless it is being."""
    if self.to_copy(run_id):
      try:
        self.copy_ended(m, run_id)
      finally:
        self._copying.discard(run_id)

  def copy_ended(self, m, run_id):
    """Copy a run's outputs back (collect), extract its metrics, write the study's results table; then it is no longer
    copying (a copy cut short, shipyard stopped: done again, poll_runs)."""
    try:
      self.copy_back(m, run_id)
    finally:
      self.x("UPDATE runs SET copying=NULL WHERE id=?", (run_id,))

  def copy_back(self, m, run_id):
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    try:
      s = self.study(r["study"])
    except (ValueError, NotFound) as e:
      self.x("UPDATE runs SET problems=? WHERE id=?", (json.dumps([f"collect: {e}"]), run_id))  # (its copy back failed: Fetch, once the study is there)
      return
    problems, metrics, local = [], {}, self.local_run_dir(s, r)
    try:
      self.collect_run(m, s, r, problems)
    except Exception as e:
      problems.append(f"collect: {e}")
    if not self.q("SELECT 1 FROM runs WHERE id=?", (run_id,)):  # (deleted meanwhile)
      self.remove_local(local)
      return
    try:  # (its copy back failed, but it has files here: that was made again (shipyard was stopped in between), the values of those)
      here = local.is_dir()
      if here and r["points"]:  # (several points: the values of each, from its files)
        self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps(point_metrics(s, local, r, self.not_expected(s, r))), run_id))
      elif here:  # (of an output file not expected there (its condition): no value, no problem)
        metrics, more = extract_metrics(s, local, point_values(r), off=self.not_expected(s, r).get(r["slug"], ()))
        problems += more
      if r["state"] in FAILED and r["state"] != "cancelled" and not r["error"]:  # (why: from its output)
        self.x("UPDATE runs SET error=? WHERE id=?", (failure_reason(local, r["exit_code"]) or None, run_id))
    except Exception as e:
      problems.append(f"collect: {e}")
    self.x("UPDATE runs SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), run_id))
    self.write_results(s)

  def local_run_dir(self, s: Study, r) -> Path:
    """A run's files copied back: its own directory, by its id (its place among those of its point may move); an attempt's
    as a run (att_as_runs): attempt_local."""
    if r.get("of_attempt"):
      return self.attempt_local(s, r)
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

  def collect_run(self, m, s: Study, r, problems: list | None = None, table="runs", extra=None, left=()) -> Path:
    """The run's files (stdout, stderr, what collect names) into <study dir>/runs/TARGET/POINT/ID/, unpacked as they
    come into a directory of its own beside it (.ID.copying-…), in its place once all are there: a copy that fails
    leaves what was there, as does one of a run whose directory is gone (a scratch emptied, a file system not mounted). problems:
    the files that could not be read or unpacked are added to it. left: patterns of collect not asked for."""
    if extra is not None:  # (an attempt's: its own files, the outputs it is expected to have of those with a condition)
      more, asked = extra
    else:
      more, asked = self.collect_now(s, r) if getattr(s, "collect_if", None) else ([], [])  # (an output whose condition is False of all its points: not asked for)
    mine = [p for p in s.collect if p not in left]
    pats = " ".join(shlex.quote(p) for p in dict.fromkeys(ALWAYS_COLLECT + mine + more))  # (expanded once, below: a name with spaces stays one)
    skip = " ".join(sorted(RESERVED_FILES - set(ALWAYS_COLLECT) - set(more)))  # (shipyard's own: not with a wildcard such as *; an attempt's own: asked for)
    # (a directory a pattern matches: the files in it; each file once; tar's 1: one changed while it was read)
    no_dir = shlex.quote(f"its directory is not there: {sh_path(r['run_dir'])}")
    script = (f"cd {shlex.quote(r['run_dir'])} 2>/dev/null || {{ echo {no_dir} >&2; exit 1; }}\nshopt -s nullglob globstar\nf=()\ndeclare -A seen\n{TIMES_SH}"
              f"for x in {skip}; do seen[$x]=1; done\n"
              f"IFS=\nadd() {{ [ -z \"${{seen[$1]}}\" ] && seen[$1]=1 && f+=(\"$1\"); }}\n"
              f"for p in {pats}; do for x in $p; do if [ -f \"$x\" ]; then add \"$x\"; elif [ -d \"$x\" ]; then "
              f"while IFS= read -r -d '' y; do add \"$y\"; done < <(LC_ALL=C find \"$x\" -type f -print0); fi; done; done\n"
              f"[ ${{#f[@]}} -gt 0 ] || exit 0\n"
              f"printf '%s\\0' \"${{f[@]}}\" | times\n"
              f"LC_ALL=C tar --format=gnu --ignore-failed-read --null -T <(printf './%s\\0' \"${{f[@]}}\") -cf -\n"
              f"rc=$?; [ $rc -le 1 ] || exit $rc\n")
    local, missing, times = (self.attempt_local(s, r) if table == "attempts" else self.local_run_dir(s, r)), [], {}

    def unpack(out, to):
      there = read_times(out)
      if not out.fill():  # (no files)
        return
      with tarfile.open(fileobj=out, mode="r|") as tf:
        for f in tf:
          f.name = f.name.removeprefix("./")
          try:
            tf.extract(f, to, filter="data")
          except tarfile.FilterError as e:  # (a link that leads out of its directory, or is absolute: the others still)
            missing.append(f"{f.name}: a link to {f.linkname} (only relative ones within the run's directory are)" if f.islnk() or f.issym() else str(e))
            continue
          if f.isreg() and (t := time_kept(to / f.name, f.mtime, there.get(f.name))):  # (to the ns: tar has whole seconds)
            times[posixpath.normpath(f.name)] = t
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
    self.x(f"UPDATE {table} SET copied=?, asked=?, copied_at=?, times=? WHERE id=?",
           (json.dumps(copied), json.dumps(mine + asked), time.time(), json.dumps({k: v for k, v in times.items() if k in copied}), r["id"]))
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
    """The results folder, of the selection current (results_of): results.csv (a row per finished run that is current and not
    left out), summary.csv and files/TARGET/POINT/ID/… (the files kept whole, by their run's id; their column has the path
    in the folder). again: the values are taken anew from the runs' copied-back files (after the values taken changed).
    One at a time of a study: the last one written has what is there last."""
    with self.lock:
      turn = self.__dict__.setdefault("_results_turn", {}).setdefault(s.name, threading.RLock())
    got = turn.acquire(blocking=not self.lock._is_owned())  # (not waited for with the lock held: the other one needs it)
    try:
      return self._write_results(s, again)
    finally:
      if got:
        turn.release()

  def _write_results(self, s: Study, again) -> bool:
    if s.data_points:  # (a row per attempt that counts: attcopy.py)
      return self.write_attempt_results(s, again)
    keep = self.files_kept(s, [r for r in self.q("SELECT * FROM runs WHERE study=?", (s.name,)) if not self.local_run_dir(s, r).is_dir()])

    def put(src: Path, path: str):
      keep.add(s.results_dir / path)
      self.keep_file(s, src, s.results_dir / path)
    out = self.results_of(s, CURRENT, put, again=again)
    files = s.results_dir / "files"
    if files.is_dir():  # (what is no longer kept: away)
      for p in sorted(files.rglob("*"), key=lambda p: -len(p.parts)):
        with contextlib.suppress(FileNotFoundError):  # (another shipyard, the server or the CLI, writes them too)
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

  @staticmethod
  def keep_file(s: Study, src: Path, dest: Path) -> None:
    """A run's file kept whole (src: copied back) into the results folder (a hard link where it can, else a copy; one
    already there and the same: left)."""
    try:
      if dest.exists() and (os.path.samefile(src, dest) or (dest.stat().st_size, int(dest.stat().st_mtime))
                                                             == (src.stat().st_size, int(src.stat().st_mtime))):
        return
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
