"""Shared directories, trials, moving, keeping, cancelling and resetting runs; instances."""

from __future__ import annotations
import contextlib
import itertools
import json
import shlex
import shutil
import time
from collections import defaultdict
from pathlib import Path

from ..common import ACTIVE, log
from ..names import base_of
from ..params import recipe_id, split_instance
from ..studies import TRIAL, KEPT, kept_of, split_key, ENV_FILE, uenv_start, FINAL, run_dir_name, is_warm
from .helpers import UNDER_WAY, dir_kb, on_target


class Managing:
  """Yard: shared directories, trials, moving, keeping, cancelling and resetting runs; instances."""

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
    r = self.one("SELECT * FROM runs WHERE id=?", (int(run_id),), f"No run {run_id}")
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
