"""Shared directories, the runs kept, cancelling and resetting runs; instances."""

from __future__ import annotations
import json
import shlex
import time
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from ..common import ACTIVE, log
from ..hub import NotFound
from ..names import base_of, sh_path
from ..params import recipe_id, split_instance
from ..studies import ENV_FILE, split_multi, uenv_start
from ..events import batches_said, runs_said, size_said
from .helpers import UNDER_WAY, dir_kb, on_target
from .states import fetchable, run_order

if TYPE_CHECKING:
  from ..studies import Study


class Managing:
  """Yard: shared directories, the runs kept, cancelling and resetting runs; instances."""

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
        raise ValueError(f"not a shared directory of the study: {', '.join(map(sh_path, bad)) or '(none)'}")
      busy = [r for r in self.q(f"SELECT target FROM runs WHERE study=? AND state IN ({','.join('?' * len(UNDER_WAY))})",
                                (s.name, *UNDER_WAY)) if base_of(r["target"]) == mname]
      if busy:
        raise ValueError(f"{name} has {len(busy)} run(s) under way on {mname}: they may use it (cancel them, or wait)")
      m = self.machine(mname)
      d = f"{self.root(m)}/studies/{s.name}/shared"
      m.sh(f"{{ cd {q(d)} && rm -rf -- {' '.join(q(p) for p in paths)}; }}\n", timeout=600)  # (in braces: all of it, or nothing: a line cut off with the connection ends in half a path)
      log.info(f"study {name}: shared directories removed on {mname}: {', '.join(paths)}")
      self.event("delete_shared", "study", s.name, f"deleted {len(paths)} shared director{'ies' if len(paths) > 1 else 'y'} on "
                 f"{self.config().title('machines', mname)}", detail={"paths": paths}, of=[("machine", mname)])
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

  def runs_kept(self, name, delete=None, there=True, data=None, ids=None) -> dict:
    """The study's runs that are not under way, with what each takes: {runs: [{id, target, slug, rep (its place; None: it
    does not count), state, warm, outdated: why it is not as it would run now, accepted: (run_states), npoints, kb: its files copied back,
    remote_kb: its directory on the machine, fetchable: it misses files that Fetch could copy back}], machines: [{machine, error}]}. delete: [run ids]: those deleted first, each as reset_run (its
    directory on the machine, its files copied back, its row in the results and its state; the shared directory
    stays), one command per machine, the results written anew once; deleted: how many. A machine not reached keeps
    their directories (said); there false: they all do, and no machine is asked. A Try or Run none of whose runs is left
    goes with the last of them. data: which of the runs this selection (runs/select.py) takes: chosen [ids]
    (of a run of several points: only where it takes all of them: they go together).
    ids: only these runs listed."""
    s = self.study(name)
    q = shlex.quote
    errors = {}

    def rows_of():
      rs = self.q(f"SELECT * FROM runs WHERE study=? AND state NOT IN ({','.join('?' * len(UNDER_WAY))})", (s.name, *UNDER_WAY))
      return sorted(rs, key=lambda r: (r["target"], r["slug"], run_order(r)))
    n = 0
    if delete:
      gone = {int(x) for x in delete}
      rows = [r for r in rows_of() if r["id"] in gone]
      if len(rows) < len(gone):
        raise ValueError(f"{len(gone) - len(rows)} of the runs: not runs of {name}, or under way (cancel them first)")
      self.settled(rows)
      about, removed = self.runs_about(gone, s.code), defaultdict(int)  # (removed: the directories on each machine)
      for t in dict.fromkeys(r["target"] for r in rows if there):
        dirs = [d for r in rows if r["target"] == t and (d := self.own_dir(r, gone))]
        if not dirs:
          continue
        try:
          m = self.machine(t)
          top = f"{self.root(m)}/studies/{s.name}/"
          bad = [d for d in dirs if not d.startswith(top) or "/../" in d]
          if bad:
            raise ValueError(f"{sh_path(bad[0])}: not in the study's directory there")
          for i in range(0, len(dirs), 200):  # (and each one's point directory, if empty now)
            part = " ".join(q(d) for d in dirs[i:i + 200])
            m.sh(f"{{ rm -rf -- {part}; for d in {part}; do rmdir -- \"$(dirname -- \"$d\")\" 2>/dev/null; done; true; }}\n", timeout=600)  # (in braces: as study_shared)
            removed[base_of(t)] += len(dirs[i:i + 200])
        except Exception as e:  # (not reached: their directories stay there, said; deleted here anyway)
          errors[base_of(t)] = f"their directories there stay: {e}"
      kb = 0
      for r in rows:
        kb += dir_kb(self.local_run_dir(s, r))
        self.remove_local(self.local_run_dir(s, r))
      with self.lock:
        self.x(f"DELETE FROM runs WHERE id IN ({','.join('?' * len(rows))}) AND state NOT IN ({','.join('?' * len(UNDER_WAY))})",
               (*[r["id"] for r in rows], *UNDER_WAY))
        self.x("DELETE FROM accepted WHERE run NOT IN (SELECT id FROM runs)")
        self.batches_gone(s, [r["batch"] for r in rows])
      n = len(rows)
      try:
        self.write_results(s)
      except Exception as e:
        log.warning(f"study {s.name}: results not rewritten: {e}")
      log.info(f"study {name}: {n} run(s) deleted" + ("" if there else ", their directories on the machines kept") + (f" ({'; '.join(f'{k}: {v}' for k, v in errors.items())})" if errors else ""))
      self.changed()
      self.deleted_said(s, rows, kb, removed, errors, there, about)
    rows, states = [r for r in rows_of() if ids is None or r["id"] in ids], self.run_states(s)
    sizes = {}
    for t in dict.fromkeys(r["target"] for r in rows if there):
      dirs = [r["run_dir"] for r in rows if r["target"] == t and r["run_dir"] and not r["dir_gone"]]
      try:
        m = self.machine(t)
        for i in range(0, len(dirs), 200):
          text = m.sh(f"du -sk -- {' '.join(q(d) for d in dirs[i:i + 200])} 2>/dev/null; true", timeout=300).decode("utf-8", "replace")
          for line in text.splitlines():
            kb, _, d = line.partition("\t")
            if kb.strip().isdigit():
              sizes[(t, d)] = int(kb)
      except Exception as e:
        errors.setdefault(base_of(t), str(e))
    out = [{"id": r["id"], "target": r["target"], "slug": r["slug"], "rep": states[r["id"]]["rep"], "state": r["state"], "warm": states[r["id"]]["warm"],
            "outdated": states[r["id"]]["why"], "accepted": states[r["id"]]["accepted"], "fetchable": fetchable(states[r["id"]]["missing"]), "npoints": len(json.loads(r["points"])) if r["points"] else None,
            "kb": dir_kb(self.local_run_dir(s, r)), "remote_kb": None if r["dir_gone"] else sizes.get((r["target"], r["run_dir"]))} for r in rows]
    try:
      whole = {r["id"]: len(json.loads(r["points"])) for r in rows_of() if r["points"]} if data else {}
      chosen = {"chosen": sorted(i for i, ps in self.chosen_runs(s, self.selection(s, data)["sel"]).items() if len(ps) >= whole.get(i, 1))} if data else {}
    except (ValueError, NotFound):  # (it does not read, or is saved no more: none of them)
      chosen = {"chosen": []}
    return {"runs": out, "deleted": n, "machines": [{"machine": k, "error": v} for k, v in errors.items()], **chosen}

  def deleted_said(self, s: Study, rows, kb, removed: dict, errors: dict, there=True, about=()):
    """The event of runs deleted: 'deleted #12: 6 runs, 1.2 GB here, 4 directories on beverin' (a Try or Run that went with
    them by its number; a machine not reached: 'those on jureca stay')."""
    title = lambda m: self.config().title("machines", m)  # noqa: E731
    bids = {r["batch"] for r in rows if r["batch"] is not None}
    whole = sorted(b for b in bids if not self.q("SELECT 1 FROM batches WHERE id=?", (b,)))  # (gone with them)
    one = len(rows) == 1
    head = (f"deleted {batches_said(whole)}: {runs_said(len(rows))}" if whole and len(whole) == len(bids) else
            f"deleted run {rows[0]['id']}" if one else f"deleted {runs_said(len(rows))}" + (f" ({batches_said(bids)})" if bids else ""))
    parts = [f"{size_said(kb)} here"] if kb else []
    parts += [("its directory" if one and k == 1 else f"{k} director{'ies' if k > 1 else 'y'}") + f" on {title(m)}" for m, k in removed.items() if k]
    parts += [("it stays" if one else "those") + f" on {title(m)}" + ("" if one else " stay") for m in errors]
    if not there:
      parts.append("their directories on the machines kept")
    self.event("delete", "study", s.name, head + (": " if one and parts else ", " if parts else "") + ", ".join(parts),
               {"runs": [r["id"] for r in rows], **({"batch": whole[0]} if len(whole) == 1 else {})},
               {"kb": kb, "runs": len(rows), "batches": whole, "machines": dict(removed), **({"stay": errors} if errors else {})}, of=about)

  def batches_gone(self, s: Study, bids) -> None:
    """Of these Tries and Runs, whose runs were deleted: those that have none left, gone."""
    for b in {b for b in bids if b is not None}:
      self.x("DELETE FROM batches WHERE id=? AND study=? AND NOT EXISTS (SELECT 1 FROM runs WHERE batch=?)", (b, s.name, b))

  def settled(self, rows) -> None:
    """Raises ValueError: of these runs one was cancelled while it went in, and its job is still looked for (not on a
    machine no longer configured: it cannot be asked)."""
    out = {a["id"] for a in self.q("SELECT id FROM arrays WHERE job IS NULL AND jobdir IS NOT NULL")} if any(r["array"] for r in rows) else ()
    for r in rows:
      if r["array"] in out and base_of(r["target"]) in self.config().machines:
        raise ValueError(f"run {r['id']} was cancelled while it went in, and {base_of(r['target'])} is still asked for its job: delete it in a moment")

  def own_dir(self, r, ids=()) -> str | None:
    """A run's directory on the machine, to delete it: none if it is another run's now (dir_gone), or another's too (not
    one of ids, deleted with it)."""
    d = r["run_dir"]
    if not d or r["dir_gone"] or any(x["id"] not in ids and x["id"] != r["id"] for x in self.q(
        "SELECT id FROM runs WHERE target=? AND run_dir=? AND dir_gone IS NULL", (r["target"], d))):
      return None
    return d

  # actions
  def cancel_study(self, name, slugs=None, on=None, ids=None) -> int:
    """Cancel the study's runs that are under way (only those of the points slugs): waiting ones at once, submitted
    ones with scancel (Slurm) or by the shell launcher (not started: skipped; the running one: the whole array)."""
    rows = self.q("SELECT runs.*, arrays.launcher, arrays.jobdir FROM runs LEFT JOIN arrays ON arrays.id = runs.array "
                  f"WHERE runs.study=? AND runs.state IN ({','.join('?' * len(UNDER_WAY))})", (name, *UNDER_WAY))
    now = {}  # (the study's points of these runs, by their names now: the run's own may be one of before)
    if slugs and any(r["slug"] not in slugs for r in rows):
      try:
        now = {i: e["run"]["point"]["slug"] for i, e in self.run_states(self.study(name), rows).items() if e["run"]}
      except ValueError:  # (the study does not read: by the names they have)
        pass
    rows = [r for r in rows if (not slugs or now.get(r["id"], r["slug"]) in slugs) and on_target(r["target"], on) and (not ids or r["id"] in ids)]
    by_machine = defaultdict(list)
    done = []  # (the ids cancelled)
    try:
      return self.cancel_rows(rows, by_machine, done)
    finally:  # (a machine not reached: those cancelled before it said all the same)
      if done:
        bids = {r["batch"] for r in rows if r["id"] in done}
        self.event("cancel", "study", name, f"cancelled {runs_said(len(done))}" + (f" ({batches_said(bids)})" if bids else ""),
                   {"runs": done, **({"batch": next(iter(bids))} if len(bids) == 1 and None not in bids else {})}, of=self.runs_about(done, self.code_of_study(name)))

  def cancel_rows(self, rows, by_machine, done) -> int:
    """(cancel_study) Its runs cancelled, done: their ids as they go."""
    n = 0
    for r in rows:
      if r["state"] in ("waiting", "submitting"):
        k = self.x("UPDATE runs SET state='cancelled', finished=?, error='cancelled before it was submitted' WHERE id=? "
                   "AND state IN ('waiting', 'submitting')", (time.time(), r["id"]))[1]
        n += k
        done += [r["id"]] if k else []
      else:
        by_machine[base_of(r["target"])].append(r)
    self.run_event([r["id"] for rs in by_machine.values() for r in rs], "cancel asked")  # (its state once the machine says it)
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
      m.sh("{\n" + "\n".join(cmds) + "\ntrue\n}\n", timeout=60)  # (in braces: as study_shared; half a job's number is another's)
      n += len(rs)
      done += [r["id"] for r in rs]
      self._run_poll_at = {**getattr(self, "_run_poll_at", {}), mname: 0}
    self.changed()
    return n

  def run_source(self, r) -> dict | None:
    """What to source on the machine for a run's environment (as its job had it before the launch): {lines (its
    shipyard.env.sh), uenv (the command starting the uenv it ran in), shared_dir}. None: not submitted (or before
    shipyard.env.sh was written; its directory another run's now). One of before may have a job, its array not known any more."""
    rj = json.loads(r["run_env"] or "{}")
    if not r["run_dir"] or r["dir_gone"] or r["array"] is None and not r["job"] or not rj.get("env_file"):
      return None
    return {"uenv": uenv_start(rj.get("sbatch")), "shared_dir": rj.get("shared_dir"),
            "lines": [f"source {sh_path(r['run_dir'] + '/' + ENV_FILE)}"]}

  def reset_run(self, run_id) -> dict:
    """A run back to new, as if never submitted: its directory on the machine, its files copied back, its row in the
    results (and the files kept there) and its state gone. Not while it is under way; the shared directory
    ({shared_dir}, of other runs too) stays. {run, study, error: its directory on the machine not removed}."""
    r = self.one("SELECT * FROM runs WHERE id=?", (int(run_id),), f"No run {run_id}")
    if r["state"] in UNDER_WAY:
      raise ValueError(f"run {run_id} is {r['state']}: cancel it first")
    self.settled([r])
    s = self.study(r["study"])
    error, about, removed = None, self.runs_about([r["id"]], s.code), {}
    if self.own_dir(r):  # (not one that is another run's now)
      try:
        m = self.machine(r["target"])
        if not r["run_dir"].startswith(f"{self.root(m)}/studies/{s.name}/"):
          raise ValueError(f"{sh_path(r['run_dir'])}: not in the study's directory there")
        d = shlex.quote(r["run_dir"])  # (and its point's directory, if that is empty now)
        m.sh(f"{{ rm -rf -- {d} && rmdir -- \"$(dirname -- {d})\" 2>/dev/null; true; }}\n", timeout=300)
        removed[base_of(r["target"])] = 1
      except Exception as e:  # (not reached: it stays there, said; reset anyway)
        error = f"its directory on {base_of(r['target'])} stays ({sh_path(r['run_dir'])}): {e}"
    kb = dir_kb(self.local_run_dir(s, r))
    self.remove_local(self.local_run_dir(s, r))
    self.x("DELETE FROM runs WHERE id=? AND state NOT IN (" + ",".join("?" * len(UNDER_WAY)) + ")", (r["id"], *UNDER_WAY))
    self.x("DELETE FROM accepted WHERE run NOT IN (SELECT id FROM runs)")
    self.batches_gone(s, [r["batch"]])
    try:
      self.write_results(s)
    except Exception as e:
      log.warning(f"study {s.name}: results not rewritten: {e}")
    log.info(f"study {r['study']}: run {r['id']} ({r['target']} {r['slug']} r{r['rep']}) reset" + (f"; {error}" if error else ""))
    self.deleted_said(s, [r], kb, removed, {base_of(r["target"]): error} if error else {}, about=about)
    return {"run": r["id"], "study": s.name, "error": error}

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
                  "finished": b["finished"], "studies": list(dict.fromkeys(u["study"] for u in used)),
                  "last_used": max([u["at"] or 0 for u in used] + [b["queued"] or 0])})
    return out

  def stale_instances(self, name, days) -> set[str]:
    """(prune) The study builds on machine name no study has used for days (their directories may go)."""
    cutoff = time.time() - days * 86400
    out, used = set(), {}
    for r in self.q("SELECT target, variant, MAX(COALESCE(finished, submitted, queued)) AS t, "
                    f"MAX(state IN ({','.join('?' * len(UNDER_WAY))})) AS busy FROM runs GROUP BY target, variant", UNDER_WAY):
      for c, inst in split_multi(r["variant"]) or [(None, r["variant"])]:  # (a run group: each of its builds)
        busy, t = used.get((r["target"], c, inst), (0, 0))
        used[(r["target"], c, inst)] = (busy or r["busy"], max(t, r["t"] or 0))
    for r in self.q("SELECT DISTINCT code, machine, variant FROM builds WHERE variant LIKE '%[%'"):
      if base_of(r["machine"]) != name:
        continue
      if self.q(f"SELECT 1 FROM builds WHERE code=? AND machine=? AND variant=? AND state IN ({','.join('?' * len(ACTIVE))})",
                (r["code"], r["machine"], r["variant"], *ACTIVE)):
        continue
      runs = [used[k] for c in (None, r["code"]) if (k := (r["machine"], c, r["variant"])) in used]
      if any(busy for busy, _ in runs):
        continue
      last = max([t for _, t in runs]
                 + [x["t"] or 0 for x in self.q("SELECT MAX(COALESCE(finished, queued)) AS t FROM builds WHERE code=? AND "
                                                "machine=? AND variant=?", (r["code"], r["machine"], r["variant"]))])
      if last < cutoff:
        out.add((r["code"], r["machine"], r["variant"]))
    return out
