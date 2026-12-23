"""Shared directories, the runs kept, cancelling and resetting runs; instances."""

from __future__ import annotations
import json
import shlex
import time
from collections import defaultdict
from pathlib import Path

from ..common import ACTIVE, log
from ..names import base_of, sh_path
from ..params import recipe_id, split_instance
from ..studies import ENV_FILE, split_multi, uenv_start
from ..events import batches_said, runs_said
from .helpers import UNDER_WAY, on_target
from .repeats import UNDER_WAY as ATT_UNDER_WAY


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
      under = [r for r in self.q(f"SELECT target FROM attempts WHERE study=? AND state IN ({','.join('?' * len(ATT_UNDER_WAY))})",
                                 (s.name, *ATT_UNDER_WAY)) if base_of(r["target"]) == mname]  # (a study of data points: its attempts)
      if busy or under:
        n, what = (len(under), "attempt") if under else (len(busy), "run")
        raise ValueError(f"{name} has {n} {what}{'s' if n > 1 else ''} under way on {mname}: they may use it (cancel them, or wait)")
      m = self.machine(mname)
      d = f"{self.root(m)}/studies/{s.name}/shared"
      m.sh(f"{{ cd {q(d)} && rm -rf -- {' '.join(q(p) for p in paths)}; }}\n", timeout=600)  # (in braces: all of it, or nothing: a line cut off with the connection ends in half a path)
      log.info(f"study {name}: shared directories removed on {mname}: {', '.join(paths)}")
      self.__dict__.pop("_browse_ls", None)  # (a listing of them kept: gone)
      self.event("delete_shared", "study", s.name, f"deleted {len(paths)} shared director{'ies' if len(paths) > 1 else 'y'} on "
                 f"{self.title_of('machines', mname)}", detail={"paths": paths}, of=[("machine", mname)])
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




  def settled(self, rows) -> None:
    """Raises ValueError: of these runs one was cancelled while it went in, and its job is still looked for (not on a
    machine no longer configured: it cannot be asked)."""
    out = {a["id"] for a in self.q("SELECT id FROM arrays WHERE job IS NULL AND jobdir IS NOT NULL")} if any(r["array"] for r in rows) else ()
    for r in rows:
      if r["array"] in out and base_of(r["target"]) in self.config().machines:
        raise ValueError(f"run {r['id']} was cancelled while it went in, and {base_of(r['target'])} is still asked for its job: delete it in a moment")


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
