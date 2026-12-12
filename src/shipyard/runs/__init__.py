"""Running studies: their builds, snapshots, job arrays, the minimal monitoring of their jobs, outputs and results."""

from __future__ import annotations
import contextlib
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from collections import defaultdict
from pathlib import Path

from ..hub import NotFound
from ..common import ACTIVE, MARK, log
from ..names import base_of
from ..capture import MANIFEST as CAPTURES, parse_captures
from ..params import recipe_id, split_instance
from ..studies import (TRIAL, KEPT, kept_of, point_rows, split_key, ENV_FILE, uenv_start, glob_re, path_matches,
                       log_files, log_order, RESERVED_FILES, file_pattern, FINAL, run_dir_name, point_dir_of, is_warm)
from .helpers import (UNDER_WAY, RUN_FILES_SHOWN, SLURM_STATES, POLL_RUNNING, POLL_PENDING, LOST_AFTER, run_limited,
                      PROGRAM_RE, dir_kb, cells_of, view_of, one_build_of, unit_label, code_of, program_paths,
                      sacct_ids, sacct_time, warmup_arrays, batch_arrays, FP_PARTS, run_norm, run_fp, own_files,
                      run_texts, udiff, recipe_lines, mtime_of, on_target, run_layer_name)
from .catalog import Catalog
from .preview import Previews
from .resolve import Resolving
from .outdated import Outdated
from .plan import Planning
from .submit import Submitting
from .collect import Collecting
from .post import PostProcessing


class Runs(Catalog, Previews, Resolving, Outdated, Planning, Submitting, Collecting, PostProcessing):
  """Yard: studies."""

  def study_shared(self, name, delete=None) -> dict:
    """The study's shared directories ({shared_dir}) on each of its machines, with their sizes: {machines: [{machine,
    dir, dirs: [{path (in it), kb, depth}], error}]}. delete: {machine, paths}: those removed first (and then listed
    anew); not while the study has runs under way on that machine."""
    s = self.study(name)
    q, machines = shlex.quote, list(dict.fromkeys(base_of(t) for c in s.codes for ts in s.targets_of[c].values() for t in ts))
    if delete:
      mname, paths = str(delete.get("machine") or ""), [str(p) for p in delete.get("paths") or []]
      if mname not in machines:
        raise ValueError(f"{mname}: not a machine of the study")
      bad = [p for p in paths if not p or p.startswith(("/", "-")) or ".." in Path(p).parts or p in (".", "./")]
      if bad or not paths:
        raise ValueError(f"not a shared directory of the study: {', '.join(bad) or '(none)'}")
      busy = [r for r in self.q(f"SELECT target FROM runs WHERE study IN (?, ?) AND state IN ({','.join('?' * len(UNDER_WAY))})",
                                (name, name + TRIAL, *UNDER_WAY)) if base_of(r["target"]) == mname]
      if busy:
        raise ValueError(f"{name} has {len(busy)} run(s) under way on {mname}: they may use it (cancel them, or wait)")
      m = self.machine(mname)
      d = f"{self.root(m)}/studies/{s.name}/shared"
      m.sh(f"cd {q(d)} && rm -rf -- {' '.join(q(p) for p in paths)}", timeout=600)
      log.info(f"study {name}: shared directories removed on {mname}: {', '.join(paths)}")
    out = []
    for mname in machines:
      e = {"machine": mname, "dirs": []}
      try:
        m = self.machine(mname)
        e["dir"] = d = f"{self.root(m)}/studies/{s.name}/shared"
        text = m.sh(f"cd {q(d)} 2>/dev/null || exit 0; du -k --max-depth=3 . 2>/dev/null | head -3000", timeout=120).decode("utf-8", "replace")
        for ln in text.splitlines():
          kb, _, p = ln.partition("\t")
          p = p.removeprefix("./")
          if kb.isdigit() and p and p != ".":
            e["dirs"].append({"path": p, "kb": int(kb), "depth": p.count("/") + 1})
        e["dirs"].sort(key=lambda x: x["path"])
      except Exception as x:  # (a machine not reachable: said, the others listed)
        e["error"] = str(x)
      out.append(e)
    return {"machines": out}

  def study_trials(self, name, delete=None) -> dict:
    """The study's trial data: the trial (its runs, their files copied back and results in trial/, their directories on
    each machine, <root>/studies/NAME/trial) and its kept trials (trial/kept/K: here only), with sizes: {runs,
    under_way, local: {dir, kb}, machines: [{machine, dir, kb, error}], kept: [{k, at, why, runs, kb, dir}]}. delete:
    True: all of it; or a list of "trial" (the trial: not its kept ones) and "kept:K": those removed first (not the
    trial while runs of it are under way); a machine not reached keeps its directory (said; Delete again later)."""
    s = self.study(name)
    q, key = shlex.quote, s.name + TRIAL
    rows = self.q("SELECT target, state FROM runs WHERE study=?", (key,))
    machines = list(dict.fromkeys([base_of(t) for c in s.codes for ts in s.targets_of[c].values() for t in ts] + [base_of(r["target"]) for r in rows]))
    local = s.dir / "trial"
    errors = {}
    if delete:
      which = {"trial", *(f"kept:{x['k']}" for x in self.kept_trials(s))} if delete is True else {str(x) for x in delete}
      bad = [w for w in which if w != "trial" and kept_of(w) is None]
      if bad:
        raise ValueError(f"{', '.join(bad)}: not a trial of {name} (trial, kept:K)")
      if "trial" in which:
        busy = [r for r in rows if r["state"] in UNDER_WAY]
        if busy:
          raise ValueError(f"{len(busy)} trial run(s) of {name} are under way: cancel them first (or wait)")
        for mname in machines:
          try:
            m = self.machine(mname)
            m.sh(f"rm -rf -- {q(self.root(m) + '/studies/' + s.name + '/trial')}", timeout=600)
          except Exception as e:  # (not reached: its directory stays, said)
            errors[mname] = f"not deleted: {e}"
        with self.lock:
          self.x("DELETE FROM arrays WHERE study=? OR id IN (SELECT array FROM runs WHERE study=?)", (key, key))
          self.x("DELETE FROM runs WHERE study=?", (key,))
          self.x("DELETE FROM settings WHERE key=?", (f"trial:{s.name}",))
        for d in ("runs", "results"):
          shutil.rmtree(local / d, ignore_errors=True)
        rows = []
      for w in sorted(which - {"trial"}):
        k = kept_of(w)
        with self.lock:
          self.x("DELETE FROM runs WHERE study=?", (f"{s.name}{KEPT}{k}",))
        shutil.rmtree(local / "kept" / str(k), ignore_errors=True)
      for d in (local / "kept", local):  # (left empty: away)
        with contextlib.suppress(OSError):
          d.rmdir()
      log.info(f"study {name}: trial data deleted: {', '.join(sorted(which))}" + (f" ({'; '.join(f'{k}: {v}' for k, v in errors.items())})" if errors else ""))
      self.changed()
    kb = sum(dir_kb(local / d) for d in ("runs", "results"))
    out = []
    for mname in machines:
      e = {"machine": mname, "kb": None}
      try:
        m = self.machine(mname)
        e["dir"] = d = f"{self.root(m)}/studies/{s.name}/trial"
        text = m.sh(f"[ -d {q(d)} ] && du -sk {q(d)} 2>/dev/null; true", timeout=120).decode("utf-8", "replace").split()
        e["kb"] = int(text[0]) if text and text[0].isdigit() else None
      except Exception as x:
        e["error"] = str(x)
      if mname in errors:
        e["error"] = errors[mname] + (f"; {e['error']}" if e.get("error") else "")
      out.append(e)
    kept = [{**x, "dir": str(local / "kept" / str(x["k"]))} for x in self.kept_trials(s, sizes=True)]
    return {"runs": len(rows), "under_way": sum(r["state"] in UNDER_WAY for r in rows), "deleted": bool(delete),
            "local": {"dir": str(local), "kb": kb}, "machines": out, "kept": kept}

  def move_runs(self, name, ids: list[int], to: str) -> dict:
    """Runs of the study that ended made runs of the other side: to "real", trial runs (of the trial now or a kept
    trial) real runs, each the next repeat of its point there; to "trial", real runs trial runs of the trial now, each
    the first repeat of its point free there. Each keeps its id, state, values, log and warm-up flag; its files copied
    back move along, its directory on the machine too (a kept trial's: only its files here, that directory is the
    trial's now). A run whose directory there cannot move stays as it is (said). The results of both written anew.
    {moved: [{id, from, to, rep}], errors: [text]}."""
    if to not in ("real", "trial"):
      raise ValueError(f"move to real or trial, not {to!r}")
    s = self.study(name)
    s = s.base or s
    real, trial = self.study(s.name), self.trial_view(s)
    dest = real if to == "real" else trial
    froms = (lambda k: k == trial.key or k.startswith(s.name + KEPT)) if to == "real" else (lambda k: k == real.key)
    want = {int(x) for x in ids or []}
    if not want:
      raise ValueError("no runs to move")
    q = shlex.quote
    with self.lock:
      rows = self.q(f"SELECT * FROM runs WHERE id IN ({','.join('?' * len(want))})", tuple(want))
      bad = [r for r in rows if not froms(r["study"])]
      if bad or len(rows) < len(want):
        raise ValueError(f"{len(want) - len(rows) + len(bad)} of the runs: not {'trial' if to == 'real' else 'real'} runs of {s.name}")
      busy = [r for r in rows if r["state"] not in FINAL or r["copying"]]
      if busy:
        raise ValueError(f"{len(busy)} of the runs have not ended (or their files are being copied back): cancel them first, or wait")
      taken = defaultdict(set)  # ((target, pkey): the repeats there)
      for x in self.q("SELECT target, pkey, rep FROM runs WHERE study=?", (dest.key,)):
        taken[(x["target"], x["pkey"])].add(x["rep"])
      plan = []
      for r in sorted(rows, key=lambda r: (r["target"], r["pkey"], r["rep"], r["id"])):
        reps = taken[(r["target"], r["pkey"])]
        rep = max(reps, default=0) + 1 if to == "real" else next(i for i in itertools.count(1) if i not in reps)
        reps.add(rep)
        plan.append((r, rep))
    moved, errors, gone = [], [], set()  # (gone: ids not moved)
    for t in dict.fromkeys(r["target"] for r, _ in plan):  # (their directories on the machine, each machine at once)
      here = [(r, rep) for r, rep in plan if r["target"] == t]
      mv = [(r, rep) for r, rep in here if r["run_dir"] and KEPT not in r["study"]]
      if not mv:
        continue
      try:
        m = self.machine(t)
        top = f"{self.root(m)}/studies/{s.name}/"
        lines = ["mv1() {", '  [ -d "$1" ] || { echo "none $3"; return; }',
                 '  if [ -e "$2" ]; then [ "$4" = 1 ] && rm -rf -- "$2" || { echo "there $3"; return; }; fi',  # (the trial's: a directory no run has)
                 '  mkdir -p -- "$(dirname -- "$2")" && mv -- "$1" "$2" && { rmdir -- "$(dirname -- "$1")" 2>/dev/null; echo "ok $3"; } || echo "failed $3"', "}"]
        for r, rep in mv:
          if not r["run_dir"].startswith(top) or "/../" in r["run_dir"]:
            raise ValueError(f"{r['run_dir']}: not in the study's directory there")
          new = f"{top}{dest.remote}runs/{run_dir_name(t)}/{r['slug']}/r{rep}"
          lines.append(f"mv1 {q(r['run_dir'])} {q(new)} {r['id']} {int(to == 'trial')}")
        out = m.sh("\n".join(lines) + "\ntrue\n", timeout=600).decode("utf-8", "replace")
        said = dict(reversed(ln.split(" ", 1)) for ln in out.split("\n") if " " in ln)
        for r, rep in mv:
          how = said.get(str(r["id"]))
          if how == "there":
            errors.append(f"run {r['id']}: {top}{dest.remote}runs/{run_dir_name(t)}/{r['slug']}/r{rep} is already on {base_of(t)}: not moved")
          elif how not in ("ok", "none"):
            errors.append(f"run {r['id']}: its directory on {base_of(t)} could not move ({how or 'no answer'}): not moved")
          else:
            continue
          gone.add(r["id"])
      except Exception as e:  # (not reached: those runs stay as they are)
        errors.append(f"{base_of(t)}: {e}: its runs not moved")
        gone.update(r["id"] for r, _ in mv)
    views, arrays = {}, {}
    for r, rep in plan:
      if r["id"] in gone:
        continue
      src = views.setdefault(r["study"], self.study(r["study"]))
      m_root = None
      try:
        m_root = self.root(self.machine(r["target"]))
      except Exception:  # (a machine no longer configured: its directory as it was)
        pass
      new_dir = f"{m_root}/studies/{s.name}/{dest.remote}runs/{run_dir_name(r['target'])}/{r['slug']}/r{rep}" if m_root else r["run_dir"]
      env = json.loads(r["run_env"] or "{}")
      if env:
        env.setdefault("ran_rep", r["rep"])  # (the repeat it ran as: what its job script had, for outdated)
      old_local, new_row = self.local_run_dir(src, r), {**dict(r), "rep": rep}
      new_local = self.local_run_dir(dest, new_row)
      with self.lock:
        if r["array"] and r["array"] not in arrays:  # (its array: the side's own, gone with the side's runs)
          a = self.one("SELECT * FROM arrays WHERE id=?", (r["array"],)) if self.q("SELECT 1 FROM arrays WHERE id=?", (r["array"],)) else None
          if a:
            cols = [k for k in a.keys() if k not in ("id", "study")]
            arrays[r["array"]] = self.x(f"INSERT INTO arrays (study, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})",
                                        (dest.key, *[a[k] for k in cols]))[0]
        n = self.x(f"UPDATE runs SET study=?, rep=?, run_dir=?, run_env=?, array=? WHERE id=? AND study=? AND state IN ({','.join('?' * len(FINAL))})",
                   (dest.key, rep, new_dir, json.dumps(env) if env else r["run_env"], arrays.get(r["array"], r["array"]), r["id"], r["study"], *FINAL))[1]
      if not n:
        errors.append(f"run {r['id']}: changed meanwhile: not moved")
        continue
      if old_local.is_dir():
        shutil.rmtree(new_local, ignore_errors=True)  # (the trial's: files of a run no longer there)
        new_local.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(old_local, new_local)
        for d in (old_local.parent, old_local.parent.parent):
          with contextlib.suppress(OSError):
            d.rmdir()
      moved.append({"id": r["id"], "from": r["study"], "to": dest.key, "rep": rep})
    for v in [*views.values(), dest] if moved else []:
      try:
        self.write_results(v)
      except Exception as e:
        log.warning(f"study {v.key}: results not rewritten: {e}")
    if moved:
      log.info(f"study {s.name}: {len(moved)} run(s) made {to} runs" + (f" ({'; '.join(errors)})" if errors else ""))
      self.changed()
    return {"moved": moved, "errors": errors}

  def runs_kept(self, name, delete=None) -> dict:
    """The study's real runs kept that are not under way, with what each takes: {runs: [{id, target, slug, rep, state,
    warm, outdated: why it is not as it would run now, npoints, kb: its files copied back, remote_kb: its directory on
    the machine}], machines: [{machine, error}]}. delete: [run ids]: those deleted first, each as reset_run (its
    directory on the machine, its files copied back, its row in the results and its state; the shared directory
    stays), one command per machine, the results written anew once; deleted: how many. A machine not reached keeps
    their directories (said)."""
    s = self.study(name)
    if s.trial:
      raise ValueError("trial runs: Delete trial data")
    q = shlex.quote
    errors = {}

    def rows_of():
      return self.q(f"SELECT * FROM runs WHERE study=? AND state NOT IN ({','.join('?' * len(UNDER_WAY))}) ORDER BY target, slug, rep",
                    (s.key, *UNDER_WAY))
    n = 0
    if delete:
      ids = {int(x) for x in delete}
      rows = [r for r in rows_of() if r["id"] in ids]
      if len(rows) < len(ids):
        raise ValueError(f"{len(ids) - len(rows)} of the runs: not runs of {name}, or under way (cancel them first)")
      for t in dict.fromkeys(r["target"] for r in rows):
        dirs = [r["run_dir"] for r in rows if r["target"] == t and r["run_dir"]]
        if not dirs:
          continue
        try:
          m = self.machine(t)
          top = f"{self.root(m)}/studies/{s.name}/"
          bad = [d for d in dirs if not d.startswith(top) or "/../" in d]
          if bad:
            raise ValueError(f"{bad[0]}: not in the study's directory there")
          for i in range(0, len(dirs), 200):  # (and each one's point directory, if empty now)
            part = " ".join(q(d) for d in dirs[i:i + 200])
            m.sh(f"rm -rf -- {part}; for d in {part}; do rmdir -- \"$(dirname -- \"$d\")\" 2>/dev/null; done; true", timeout=600)
        except Exception as e:  # (not reached: their directories stay there, said; deleted here anyway)
          errors[base_of(t)] = f"their directories there stay: {e}"
      for r in rows:
        local = self.local_run_dir(s, r)
        shutil.rmtree(local, ignore_errors=True)
        for d in (local.parent, local.parent.parent):
          with contextlib.suppress(OSError):
            d.rmdir()
      with self.lock:
        self.x(f"DELETE FROM runs WHERE id IN ({','.join('?' * len(rows))}) AND state NOT IN ({','.join('?' * len(UNDER_WAY))})",
               (*[r["id"] for r in rows], *UNDER_WAY))
      n = len(rows)
      try:
        self.write_results(s)
      except Exception as e:
        log.warning(f"study {s.name}: results not rewritten: {e}")
      log.info(f"study {name}: {n} run(s) deleted" + (f" ({'; '.join(f'{k}: {v}' for k, v in errors.items())})" if errors else ""))
      self.changed()
    rows, cur = rows_of(), self.run_currency(s) or {}
    there = {}
    for t in dict.fromkeys(r["target"] for r in rows):
      dirs = [r["run_dir"] for r in rows if r["target"] == t and r["run_dir"]]
      try:
        m = self.machine(t)
        for i in range(0, len(dirs), 200):
          text = m.sh(f"du -sk -- {' '.join(q(d) for d in dirs[i:i + 200])} 2>/dev/null; true", timeout=300).decode("utf-8", "replace")
          for line in text.splitlines():
            kb, _, d = line.partition("\t")
            if kb.strip().isdigit():
              there[(t, d)] = int(kb)
      except Exception as e:
        errors.setdefault(base_of(t), str(e))
    out = [{"id": r["id"], "target": r["target"], "slug": r["slug"], "rep": r["rep"], "state": r["state"], "warm": is_warm(r),
            "outdated": (cur.get(r["id"]) or {}).get("outdated") or [], "npoints": len(json.loads(r["points"])) if r["points"] else None,
            "kb": dir_kb(self.local_run_dir(s, r)), "remote_kb": there.get((r["target"], r["run_dir"]))} for r in rows]
    return {"runs": out, "deleted": n, "machines": [{"machine": k, "error": v} for k, v in errors.items()]}

  # actions
  def cancel_study(self, name, slugs=None, on=None, trial=False, ids=None) -> int:
    """Cancel the study's runs that are under way (only those of the points slugs): waiting ones at once, submitted
    ones with scancel (Slurm) or by the shell launcher (not started: skipped; the running one: the whole array)."""
    rows = self.q("SELECT runs.*, arrays.launcher, arrays.jobdir FROM runs LEFT JOIN arrays ON arrays.id = runs.array "
                  f"WHERE runs.study=? AND runs.state IN ({','.join('?' * len(UNDER_WAY))})", (name + (TRIAL if trial else ""), *UNDER_WAY))
    rows = [r for r in rows if (not slugs or r["slug"] in slugs) and on_target(r["target"], on) and (not ids or r["id"] in ids)]
    by_machine = defaultdict(list)
    n = 0
    for r in rows:
      if r["state"] in ("waiting", "submitting"):
        n += self.x("UPDATE runs SET state='cancelled', finished=?, error='cancelled before it was submitted' WHERE id=? "
                    "AND state IN ('waiting', 'submitting')", (time.time(), r["id"]))[1]
      else:
        by_machine[base_of(r["target"])].append(r)
    q = shlex.quote
    for mname, rs in by_machine.items():
      m = self.machine(mname)
      cmds, slurm = [], [r["job"] for r in rs if r["launcher"] == "slurm"]
      if slurm:  # (and the mark: gone from squeue without sacct saying how, it counts as cancelled)
        cmds.append(f"scancel {' '.join(q(j) for j in slurm)}")
        cmds += [f"[ -d {q(r['run_dir'])} ] && touch {q(r['run_dir'])}/shipyard.cancel" for r in rs if r["launcher"] == "slurm" and r["run_dir"]]
      arrays = defaultdict(list)
      for r in rs:
        if r["launcher"] == "shell":
          arrays[r["array"]].append(r)
          cmds.append(f"touch {q(r['run_dir'])}/shipyard.cancel")
      for aid, ars in arrays.items():
        left = self.q("SELECT COUNT(*) AS n FROM runs WHERE array=? AND state IN ('pending', 'running')", (aid,))[0]["n"]
        if any(r["state"] == "running" for r in ars) or left == len(ars):
          cmds.append(f"touch {q(ars[0]['jobdir'])}/runner/cancel")
      m.sh("\n".join(cmds) + "\ntrue\n", timeout=60)
      n += len(rs)
      self._run_poll_at = {**getattr(self, "_run_poll_at", {}), mname: 0}
    self.changed()
    return n

  def run_source(self, r) -> dict | None:
    """What to source on the machine for a run's environment (as its job had it before the launch): {lines (its
    shipyard.env.sh), uenv (the command starting the uenv it ran in), shared_dir}. None: not submitted (or before
    shipyard.env.sh was written)."""
    rj = json.loads(r["run_env"] or "{}")
    if not r["run_dir"] or r["array"] is None or not rj.get("env_file"):
      return None
    return {"uenv": uenv_start(rj.get("sbatch")), "shared_dir": rj.get("shared_dir"),
            "lines": [f"source {shlex.quote(r['run_dir'] + '/' + ENV_FILE)}"]}

  def reset_run(self, run_id) -> dict:
    """A run back to new, as if never submitted: its directory on the machine, its files copied back, its row in the
    results (and the files kept there) and its state gone. Not while it is under way; the shared directory
    ({shared_dir}, of other runs too) stays. {run, study, trial, error: its directory on the machine not removed}."""
    r = self.one("SELECT * FROM runs WHERE id=?", (int(run_id),))
    if r["state"] in UNDER_WAY:
      raise ValueError(f"run {run_id} is {r['state']}: cancel it first")
    s = self.study(r["study"])
    error = None
    if r["run_dir"] and s.kept is None:  # (a kept trial's run: its directory there is the trial's again, not its own)
      try:
        m = self.machine(r["target"])
        if not r["run_dir"].startswith(f"{self.root(m)}/studies/{s.name}/"):
          raise ValueError(f"{r['run_dir']}: not in the study's directory there")
        d = shlex.quote(r["run_dir"])  # (and its point's directory, if that is empty now)
        m.sh(f"rm -rf -- {d} && rmdir -- \"$(dirname -- {d})\" 2>/dev/null; true", timeout=300)
      except Exception as e:  # (not reached: it stays there, said; reset anyway)
        error = f"its directory on {base_of(r['target'])} stays ({r['run_dir']}): {e}"
    local = self.local_run_dir(s, r)
    shutil.rmtree(local, ignore_errors=True)
    for d in (local.parent, local.parent.parent):  # (the point's and the machine's directories, if empty now)
      with contextlib.suppress(OSError):
        d.rmdir()
    self.x("DELETE FROM runs WHERE id=? AND state NOT IN (" + ",".join("?" * len(UNDER_WAY)) + ")", (r["id"], *UNDER_WAY))
    try:
      self.write_results(s)
    except Exception as e:
      log.warning(f"study {s.name}: results not rewritten: {e}")
    log.info(f"study {r['study']}: run {r['id']} ({r['target']} {r['slug']} r{r['rep']}) reset" + (f"; {error}" if error else ""))
    return {"run": r["id"], "study": s.name, "trial": s.trial, "error": error}

  SHARED_TAB = "@shared/"  # (a file of the run's shared directory, as run_log names it)

  def run_log(self, run_id, nbytes=20000, file=None) -> dict:
    """run_files_log, and the files of the run's shared directory ({shared_dir}, on the machine: shared with other
    runs, never copied back): shared {dir, files [{name, size, text}], error}; file @shared/PATH: the end of that one."""
    shared = file[len(self.SHARED_TAB):] if file and file.startswith(self.SHARED_TAB) else None
    if shared is not None and (not shared or shared.startswith("/") or ".." in Path(shared).parts):
      raise ValueError(f"not a file of the shared directory: {shared}")
    out = self.run_files_log(run_id, nbytes, None if shared is not None else file)
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    sd = json.loads(r["run_env"] or "{}").get("shared_dir")
    if shared is None:  # (its files: browsed, run_ls)
      return out
    if not sd:
      raise NotFound(f"run {run_id} has no shared directory")
    m, q = self.machine(r["target"]), shlex.quote
    cache = getattr(self, "_shared_ls", {})
    hit = cache.get((r["target"], sd))
    if hit and time.time() - hit[0] < 30:  # (the page asks every few seconds)
      out["shared"] = hit[1]
    else:
      e = {"dir": sd, "files": []}
      try:  # (each file: size, whether it is text; at most 300, 4 levels down; how many there are)
        text = m.sh(f"cd {q(sd)} 2>/dev/null || exit 0\necho \"total $(find . -type f 2>/dev/null | wc -l)\"\n"
                    "find . -maxdepth 4 -type f 2>/dev/null | head -300 | while IFS= read -r f; do "
                    "z=$(stat -c %s \"$f\" 2>/dev/null); t=0; [ \"${z:-0}\" -gt 0 ] && grep -Iq . \"$f\" 2>/dev/null && t=1; "
                    "printf '%s\\t%s\\t%s\\n' \"$z\" \"$t\" \"${f#./}\"; done\ntrue\n", timeout=60).decode("utf-8", "replace")
        for ln in text.splitlines():
          if ln.startswith("total ") and ln[6:].strip().isdigit():
            e["total"] = int(ln[6:])
            continue
          z, t, name = (ln.split("\t", 2) + ["", ""])[:3]
          if name and z.isdigit():
            e["files"].append({"name": name, "size": int(z), "text": t == "1"})
        e["files"].sort(key=lambda f: f["name"])
        e["more"] = max(0, e.pop("total", len(e["files"])) - len(e["files"]))  # (past the first 300, or deeper than 4 levels)
      except Exception as x:  # (the machine not reached: said)
        e["error"] = str(x)
      cache[(r["target"], sd)] = (time.time(), e)
      self._shared_ls = cache
      out["shared"] = e
    if shared is not None:
      data = m.sh(f"tail -c {int(nbytes)} {q(sd + '/' + shared)} 2>/dev/null; true", timeout=60)
      size = next((f["size"] for f in out["shared"]["files"] if f["name"] == shared), len(data))
      out.update(file=self.SHARED_TAB + shared, text=data.decode("utf-8", "replace"), cut=size > nbytes)
    return out

  BROWSE_MAX = 2000  # (the entries of a directory a run's file browser lists; more: cut, said)

  BROWSE_FIND = 500  # (the names a search below finds, at most)

  BROWSE_WHERE = {"local": "copied back", "machine": "on the machine", "shared": "the shared directory"}

  def browse_root(self, r, where: str):
    """(the directory, the machine or None) a run's files are browsed in: local, its files copied back; machine, its
    directory there; shared, its shared directory there (a kept trial: copied back only, its directory on the machine is
    the trial's now)."""
    if where == "local":
      return self.local_run_dir(self.study(r["study"]), r), None
    if KEPT in r["study"]:
      raise ValueError("a run of a kept trial: only its files copied back (its directory on the machine is the trial's now)")
    if where == "machine":
      if not r["run_dir"]:
        raise NotFound("it has no directory on the machine yet")
      return r["run_dir"], self.machine(r["target"])
    if where == "shared":
      sd = json.loads(r["run_env"] or "{}").get("shared_dir")
      if not sd:
        raise NotFound("it has no shared directory")
      return sd, self.machine(r["target"])
    raise ValueError(f"where = local, machine or shared, not {where!r}")

  @staticmethod
  def browse_rel(p) -> str:
    """A path in the directory browsed (no absolute one, no ..): '' its top."""
    p = str(p or "").strip().strip("/")
    if p.startswith("~") or ".." in Path(p).parts:
      raise ValueError(f"not a path in the run's directory: {p}")
    return "" if p in ("", ".") else p

  def browse_wheres(self, r) -> list[str]:
    """Where a run's files can be browsed: copied back (there), on the machine, its shared directory."""
    out = []
    try:
      if self.local_run_dir(self.study(r["study"]), r).is_dir():
        out.append("local")
    except (ValueError, NotFound):
      pass
    if KEPT not in r["study"]:
      if r["run_dir"]:
        out.append("machine")
      if json.loads(r["run_env"] or "{}").get("shared_dir"):
        out.append("shared")
    return out

  def run_ls(self, run_id, where=None, rel="", q="", deep=False) -> dict:
    """One directory of a run's files (where: local, machine, shared; default: on the machine while it is under way,
    else copied back): {where, wheres, root, dir, entries [{name, dir, size, mtime, n (a directory's entries), local
    (on the machine: copied back too)}], cut}; q with deep: the names below it that have q in them (name: its path from
    dir), the first BROWSE_FIND."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    wheres = self.browse_wheres(r)
    if not wheres:
      raise NotFound("no files yet: it has no directory on the machine, and nothing was copied back")
    where = where or ("machine" if (r["state"] not in FINAL or r["copying"]) and "machine" in wheres else wheres[0])
    rel = self.browse_rel(rel)
    root, m = self.browse_root(r, where)
    q = str(q or "").strip()
    out = {"where": where, "wheres": wheres, "root": str(root), "dir": rel, "entries": [], "cut": False, "q": q if deep else ""}
    if m is None:
      base = Path(root) / rel
      if not base.is_dir():
        raise NotFound(f"no directory {rel or '.'} {self.BROWSE_WHERE[where]}")
      if deep and q:
        for f in base.rglob("*"):
          if q.lower() in f.name.lower():
            if len(out["entries"]) >= self.BROWSE_FIND:
              out["cut"] = True
              break
            out["entries"].append(self.browse_entry(f, str(f.relative_to(base))))
      else:
        with os.scandir(base) as it:
          for e in it:
            if len(out["entries"]) >= self.BROWSE_MAX:
              out["cut"] = True
              break
            out["entries"].append(self.browse_entry(Path(e.path), e.name))
    else:
      out.update(self.browse_remote(m, r["target"], str(root), rel, q if deep else ""))
      if r["state"] in FINAL and "local" in wheres and where == "machine":  # (each: copied back too, or there only)
        local = self.local_run_dir(self.study(r["study"]), r) / rel
        for e in out["entries"]:
          e["local"] = (local / e["name"]).exists()
    if where == "local":  # (what shipyard did not copy back: made here, changed here)
      self.mark_made_here(r, Path(root), rel, out["entries"])
    if where != "shared":  # (an output file of the study: marked, as in the tabs)
      marks = self.output_of(r, [{"name": f"{rel}/{e['name']}" if rel else e["name"]} for e in out["entries"]])
      for e, x in zip(out["entries"], marks):
        e.update({k: x[k] for k in ("output", "output_path") if k in x})
    out["entries"].sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return out

  @staticmethod
  def browse_entry(p: Path, name: str) -> dict:
    try:
      st, d = p.stat(), p.is_dir()
    except OSError:
      return {"name": name, "dir": False, "size": None, "mtime": None}
    n = None
    if d:
      try:
        n = len(os.listdir(p))
      except OSError:
        pass
    return {"name": name, "dir": d, "size": None if d else st.st_size, "mtime": st.st_mtime, **({"n": n} if d else {})}

  def browse_remote(self, m, target, root, rel, q) -> dict:
    """run_ls on the machine: one find (its entries; a directory's entry count) or a search below; kept 10 s (the page
    asks again while a run is under way)."""
    cache = self.__dict__.setdefault("_browse_ls", {})
    key = (target, root, rel, q)
    hit = cache.get(key)
    if hit and time.time() - hit[0] < 10:
      return hit[1]
    d = shlex.quote(root + ("/" + rel if rel else ""))
    fmt = "-printf '%y\\t%s\\t%T@\\t%P\\n'"
    if q:
      pat = "*" + re.sub(r"([*?\[\]\\])", r"\\\1", q) + "*"
      body = f"find . -mindepth 1 -iname {shlex.quote(pat)} {fmt} 2>/dev/null | head -{self.BROWSE_FIND + 1}"
    else:
      body = (f"find . -mindepth 1 -maxdepth 1 {fmt} 2>/dev/null | head -{self.BROWSE_MAX + 1}; echo '{MARK}'; "
              "find . -mindepth 2 -maxdepth 2 -printf '%h\\n' 2>/dev/null | head -200000 | sort | uniq -c")
    text = m.sh(f"cd {d} 2>/dev/null || {{ echo NODIR; exit 0; }}\n{body}\ntrue\n", timeout=60).decode("utf-8", "replace")
    if text.startswith("NODIR"):
      raise NotFound(f"no directory {rel or '.'} on the machine (any more)")
    listing, _, counts = text.partition(MARK + "\n")
    n = {}
    for ln in counts.splitlines():
      c, _, h = ln.strip().partition(" ")
      if c.isdigit():
        n[h.strip().removeprefix("./")] = int(c)
    entries = []
    for ln in listing.splitlines():
      y, z, t, name = (ln.split("\t", 3) + ["", "", ""])[:4]
      if not name:
        continue
      dd = y == "d"
      entries.append({"name": name, "dir": dd, "size": None if dd else (int(z) if z.isdigit() else None),
                      "mtime": float(t) if re.fullmatch(r"[\d.]+", t) else None, **({"n": n.get(name, 0)} if dd else {})})
    cap = self.BROWSE_FIND if q else self.BROWSE_MAX
    out = {"entries": entries[:cap], "cut": len(entries) > cap}
    cache[key] = (time.time(), out)
    if len(cache) > 200:
      cache.pop(next(iter(cache)))
    return out

  def run_file(self, run_id, where, rel, start=False, nbytes=20000) -> dict:
    """A slice of one of a run's files (run_ls's where): its end (start: its beginning), nbytes of it: {where, path,
    size, cut, text} or, not text, {binary: True, kind (as file says)}."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    rel = self.browse_rel(rel)
    if not rel:
      raise ValueError("which file?")
    nbytes = max(1000, min(int(nbytes), 4_000_000))
    root, m = self.browse_root(r, where)
    out = {"where": where, "path": rel, "start": bool(start)}
    if where != "shared":
      out.update({k: v for k, v in self.output_of(r, [{"name": rel}])[0].items() if k in ("output", "output_path")})
    # (its stdout, stderr not there (yet: a run under way, nothing written): empty, as the log has them)
    empty = {**out, "size": 0, "cut": False, "text": ""} if where != "shared" and rel in ("stdout", "stderr") else None
    if m is None:
      f = Path(root) / rel
      if not f.is_file():
        if empty:
          return empty
        raise NotFound(f"no file {rel} {self.BROWSE_WHERE[where]}")
      size = f.stat().st_size
      with open(f, "rb") as fh:
        head = fh.read(4096)
        if b"\0" in head:
          try:
            kind = subprocess.run(["file", "-b", str(f)], capture_output=True, timeout=10).stdout.decode(errors="replace").strip()
          except (OSError, subprocess.SubprocessError):
            kind = ""
          return {**out, "size": size, "binary": True, "kind": kind[:200]}
        fh.seek(0 if start else max(0, size - nbytes))
        data = fh.read(nbytes)
      return {**out, "size": size, "cut": size > nbytes, "text": data.decode("utf-8", "replace")}
    f = shlex.quote(f"{root}/{rel}")
    text = m.sh(f"f={f}; [ -f \"$f\" ] || {{ echo NOFILE; exit 0; }}\n"
                "z=$(stat -c %s \"$f\"); a=$(head -c 4096 \"$f\" | wc -c); b=$(head -c 4096 \"$f\" | tr -d '\\000' | wc -c)\n"
                "if [ \"$a\" != \"$b\" ]; then echo \"$z bin $(file -b \"$f\" 2>/dev/null | head -c 200)\"; exit 0; fi\n"
                f"echo \"$z text\"; {'head' if start else 'tail'} -c {nbytes} \"$f\"\n", timeout=60)
    first, _, data = text.partition(b"\n")
    first = first.decode("utf-8", "replace")
    if first.startswith("NOFILE") and empty:
      return empty
    if first.startswith("NOFILE") or not first.split(" ", 1)[0].isdigit():
      raise NotFound(f"no file {rel} {self.BROWSE_WHERE[where]}")
    z, kind, rest = (first.split(" ", 2) + ["", ""])[:3]
    if kind == "bin":
      return {**out, "size": int(z), "binary": True, "kind": rest.strip()}
    return {**out, "size": int(z), "cut": int(z) > nbytes, "text": data.decode("utf-8", "replace")}

  def run_file_path(self, run_id, rel) -> Path:
    """A file of a run copied back (to download)."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    rel = self.browse_rel(rel)
    f = self.local_run_dir(self.study(r["study"]), r) / rel
    if not rel or not f.is_file():
      raise NotFound(f"no file {rel} copied back")
    return f

  def run_files_log(self, run_id, nbytes=20000, file=None) -> dict:
    """The end of a run's stdout and stderr, the other text files it wrote (files: name, size), its shipyard_capture
    calls (captures: parse_captures) and, with file, the end of that one: what was collected once it ended, else from its
    machine."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    out = {"state": r["state"], "stdout": "", "stderr": "", "files": [], "source": self.run_source(r)}
    if file and (file.startswith("/") or ".." in Path(file).parts or file in RESERVED_FILES):
      raise ValueError(f"not a file of the run: {file}")
    if r["state"] in FINAL and not r["copying"]:  # (being copied back: as it is on the machine, until it is here)
      try:
        local = self.local_run_dir(self.study(r["study"]), r)
        for k in ("stdout", "stderr"):
          f = local / k
          if f.exists():
            out[k] = f.read_bytes()[-nbytes:].decode("utf-8", "replace")
        more = {"over": 0, "other": 0, "where": "copied back"}
        files = log_files(local, RUN_FILES_SHOWN, more) if local.is_dir() else []
        out["files"] = self.output_of(r, [{"name": str(f.relative_to(local)), "size": f.stat().st_size} for f in files])
        out["more"] = more  # (the files not shown: text files past the first RUN_FILES_SHOWN, the others)
        if (local / CAPTURES).is_file():  # (shipyard_capture: its calls, each file it wrote)
          out["captures"] = parse_captures((local / CAPTURES).read_text(errors="replace"))
        if out["stdout"] or out["stderr"] or files:
          if file:
            f = local / file
            if not f.is_file():
              raise NotFound(f"{file} was not copied back (collect names the files copied back)")
            data = f.read_bytes()
            out.update(file=file, text=data[-nbytes:].decode("utf-8", "replace"), cut=len(data) > nbytes)
          return out
      except (ValueError, NotFound):
        if file:
          raise
    if not r["run_dir"]:
      return out
    d = shlex.quote(r["run_dir"])
    # (the files, each with its size and whether it is text: not empty, under 50 MB, text (looked at for the first 300 of those))
    ls = ("cd " + d + " 2>/dev/null && find . -type f -printf '%s\\t%P\\n' 2>/dev/null | head -20000 | { k=0; while IFS=$'\\t' read -r z f; do t=0; "
          "if [ \"$z\" -gt 0 ] && [ \"$z\" -lt 52428800 ]; then if [ $k -lt 300 ]; then k=$((k+1)); grep -Iq . \"$f\" 2>/dev/null && t=1; else t=2; fi; fi; "
          "printf '%s\\t%s\\t%s\\n' \"$z\" \"$t\" \"$f\"; done; }")
    tail = f'tail -c {int(nbytes)} {d}/{shlex.quote(file)} 2>/dev/null; ' if file else ""
    text = self.machine(r["target"]).sh(f'tail -c {int(nbytes)} {d}/stdout 2>/dev/null; echo "{MARK}"; '
                                        f'tail -c {int(nbytes)} {d}/stderr 2>/dev/null; echo "{MARK}"; ({ls}); echo "{MARK}"; '
                                        f'tail -c 1000000 {d}/{CAPTURES} 2>/dev/null; echo "{MARK}"; {tail}true', timeout=60).decode("utf-8", "replace")
    out["stdout"], out["stderr"], listing, caps, ftext = (text.split(MARK + "\n", 4) + ["", "", "", ""])[:5]
    if caps.strip():
      out["captures"] = parse_captures(caps)
    files, more = [], {"over": 0, "other": 0, "where": "in its directory on the machine"}
    for ln in listing.splitlines():
      size, t, name = (ln.split("\t", 2) + ["", ""])[:3]
      if not name or not size.isdigit() or name in RESERVED_FILES:
        continue
      if t == "1":
        files.append({"name": name, "size": int(size)})
      elif t == "2":  # (not looked at: past the first 300)
        more["over"] += 1
      else:
        more["other"] += 1
    files.sort(key=lambda f: log_order(f["name"]))
    more["over"] += max(0, len(files) - RUN_FILES_SHOWN)
    out["files"] = self.output_of(r, files[:RUN_FILES_SHOWN])
    out["more"] = more
    if file:
      out.update(file=file, text=ftext, cut=any(f["name"] == file and f["size"] > nbytes for f in files))
    return out

  def output_of(self, r, files: list[dict]) -> list[dict]:
    """A run's files, each that an output file of the study names (Settings → Output; its path filled in with the values
    of the run, of each of its points) with it: output (its name), output_path."""
    try:
      s = self.study(r["study"])
    except Exception:  # (a study that does not load: its files unmarked)
      return files
    pats = []
    for o in s.outputs:
      for p in point_rows(r):
        pat = file_pattern(o["path"], {**json.loads(p.get("point") or "{}"), **json.loads(p.get("computed") or "{}")}, point_dir_of(p))
        pats.append((o, glob_re(pat), pat))
    for f in files:
      o = next((o for o, rx, pat in pats if path_matches(rx, f["name"], pat)), None)
      if o:
        f.update(output=o["name"], output_path=o["path"])
    return files

  def instances(self, code, machine, variant) -> list[dict]:
    """The studies' builds of a variant on a target (for its cell): commit, last build, studies, last use."""
    rows = self.q("SELECT variant, MAX(id) AS last FROM builds WHERE code=? AND machine=? AND substr(variant, 1, ?)=? "
                  "GROUP BY variant ORDER BY last DESC", (code, machine, len(variant) + 1, variant + "["))
    out = []
    for r in rows:
      commit = split_instance(r["variant"])[2]
      b = self.one("SELECT * FROM builds WHERE id=?", (r["last"],))
      if b["state"] == "pruned":  # (its directories are gone)
        continue
      used = self.q("SELECT study, MAX(COALESCE(submitted, queued)) AS at FROM runs WHERE variant=? AND target=? GROUP BY study",
                    (r["variant"], machine))
      out.append({"variant": r["variant"], "recipe": recipe_id(r["variant"]), "commit": commit, "build": b["id"], "state": b["state"],
                  "finished": b["finished"], "studies": list(dict.fromkeys(split_key(u["study"])[0] for u in used)),
                  "last_used": max([u["at"] or 0 for u in used] + [b["queued"] or 0])})
    return out

  def stale_instances(self, name, days) -> set[str]:
    """(prune) The study builds on machine name no study has used for days (their directories may go)."""
    cutoff = time.time() - days * 86400
    out = set()
    for r in self.q("SELECT DISTINCT code, machine, variant FROM builds WHERE variant LIKE '%[%'"):
      if base_of(r["machine"]) != name:
        continue
      if self.q(f"SELECT 1 FROM builds WHERE code=? AND machine=? AND variant=? AND state IN ({','.join('?' * len(ACTIVE))})",
                (r["code"], r["machine"], r["variant"], *ACTIVE)):
        continue
      if self.q(f"SELECT 1 FROM runs WHERE target=? AND variant=? AND state IN ({','.join('?' * len(UNDER_WAY))})",
                (r["machine"], r["variant"], *UNDER_WAY)):
        continue
      last = max([x["t"] or 0 for x in self.q("SELECT MAX(COALESCE(finished, submitted, queued)) AS t FROM runs WHERE target=? "
                                              "AND variant=?", (r["machine"], r["variant"]))]
                 + [x["t"] or 0 for x in self.q("SELECT MAX(COALESCE(finished, queued)) AS t FROM builds WHERE code=? AND "
                                                "machine=? AND variant=?", (r["code"], r["machine"], r["variant"]))])
      if last < cutoff:
        out.add((r["code"], r["machine"], r["variant"]))
    return out
