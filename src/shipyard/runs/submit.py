"""Submitting runs: their builds, job arrays, snapshots of builds."""

from __future__ import annotations
import hashlib
import json
import shlex
import shutil
import threading
import time
from collections import defaultdict
from pathlib import Path, PurePosixPath

from ..hub import EOF, TIMESTAMPER, job_script as detached_script
from ..common import ACTIVE, BAD, log
from ..names import base_of
from ..params import split_instance
from ..render import build_paths
from ..studies import (kept_of, build_slots, split_multi, split_key, ENV_FILE, env_file, FINAL, Study, job_script,
                       run_dir_name, shell_runner, task_file, is_warm)
from .helpers import cells_of, view_of, code_of, program_paths, batch_arrays, run_fp, run_texts, on_target


class Submitting:
  """Yard: submitting runs, job arrays, snapshots of builds."""

  # submit
  @staticmethod
  def run_pins(s: Study, code, run) -> list[str]:
    """The pins (CODE:VARIANT[@REF], as pin_study names them) a run's builds are of: none, unless the study pins."""
    if s.commit != "pin":
      return []
    out = []
    for c, v in split_multi(run.get("group_inst") or run.get("instance") or "") or [(code, run["variant"])]:
      try:
        ref = s.view(c).ref_of(run["point"]["values"]) if c in s.codes else None
      except ValueError:
        ref = None
      out.append(f"{c}:{split_instance(v)[0]}" + (f"@{ref}" if ref else ""))
    return out

  def pin_study(self, s: Study, repin=False):
    """(under the lock) The study recorded; a study that pins its commits: those not pinned yet (and those of repin:
    True all, or a list of CODE:VARIANT[@REF] as the plan's pins name them, key) pinned as the clone is now (and the
    branches it compares)."""
    name = s.name
    if s.commit == "pin":
      pins = self.pins(name)
      for c in s.codes:
        refs = self.study_refs(s.view(c))
        for v in s.variants_of[c]:
          for ref in refs or [None]:
            key = f"{c}:{v}" + (f"@{ref}" if ref else "")
            if repin is True or isinstance(repin, (list, set, tuple)) and key in repin or not pins.get(key):
              snap = self.ref_snapshot(c, ref, fresh=True) if ref else self.snapshot(c, v, fresh=True)
              if "error" in snap:
                raise ValueError(f"{c}:{v}{'@' + ref if ref else ''}: {snap['error']}")
              pins[key] = snap["sha"]
      self.x("INSERT INTO studies (name, path, pins, created) VALUES (?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
             "path=excluded.path, pins=excluded.pins", (name, str(s.path), json.dumps(pins), time.time()))
    else:
      self.x("INSERT INTO studies (name, path, pins, created) VALUES (?, ?, '{}', ?) ON CONFLICT(name) DO UPDATE SET "
             "path=excluded.path", (name, str(s.path), time.time()))

  def build_runs(self, name, repin=False, only=None, on=None, builds=None) -> dict:
    """Build what the study's runs need (only: [slugs]; default: all; on: [targets or machines]; builds: [[target,
    instance]], only these) that is not up to date and not under way, with
    the codes they need, without submitting the runs: their commits are pinned first (as submitting does), so the
    runs submitted later use these builds. {builds: ids asked for, total: builds the runs need, problems}."""
    s = self.study(name)
    with self.lock:
      self.pin_study(s, repin)
      runs, problems = self.runs_of(s)
      want = sorted({k for r in runs if r["instance"] and not r["problem"] and (not only or r["point"]["slug"] in only) and on_target(r["target"], on)
                     for k in cells_of(r["code"], r["target"], r["instance"])
                     if not builds or [r["target"], r["instance"]] in builds or [k[1], k[2], k[0]] in builds})
      memo = {}
      todo = [k for k in want if self.cell(*k, memo)["state"] not in ("up to date", "running", "starting", "queued")]
      ids = self.request(todo) if todo else []
    self.wake.set()
    return {"builds": ids, "total": len(want), "problems": problems}

  def submit_study(self, name, mode="fill", repin=False, only=None, runs_=None, on=None, trial=None, batch=None) -> dict:
    """Submit runs. The real runs are kept (each new one the next repeat of its point; Delete removes runs): fill
    (Run): each point up to the study's repeats of current runs (real_plan); again: a batch of each point (batch:
    {runs, warmup}; default the study's repeats and warm-up); runs_: [{target, slug, rep}]: each of these again (one
    run). Trial runs: try: the runs chosen not under way (never submitted, or ended: the new one replaces it, what
    was copied back and its row in the results gone until it is done); again (of a kept trial): its finished ones.
    Their builds are requested (the study builds, with the codes they need) and each group goes in once its build is
    done. only: [slugs] (default: all points); on: [targets or machines] (default: all). trial: the study's trial
    runs (True: as they are; {repeats, warmup}: those of this Try, kept for the next ones)."""
    if mode not in (("again", "try") if trial else ("fill", "again")):
      raise ValueError(f"mode {mode!r}: " + ("try or again (trial runs)" if trial else "fill or again (try: trial runs)"))
    if kept_of(trial) is not None or kept_of(split_key(name)[1]) is not None:
      raise ValueError("A kept trial is as it was: nothing runs in it (the trial runs: Try)")
    pick = {(str(x.get("target")), str(x.get("slug")), int(x.get("rep") or 1)) for x in runs_ or []}

    def named(s, runs):  # (the points and machines named: each one of these runs; else a typo submits nothing)
      if (only or on) and not pick:
        slugs, ts = list(dict.fromkeys(r["point"]["slug"] for r in runs)), list(dict.fromkeys(r["target"] for r in runs))
        bad = [x for x in only or [] if x not in slugs]
        if bad:
          raise ValueError(f"{s.name}: no point {', '.join(bad)} (its points: {', '.join(slugs[:10])}{' …' if len(slugs) > 10 else ''})")
        bad = [x for x in on or [] if not any(on_target(t, [x]) for t in ts)]
        if bad:
          raise ValueError(f"{s.name}: not on {', '.join(bad)} (its machines: {', '.join(ts)})")

    if isinstance(trial, dict):
      try:
        reps, warm = int(trial.get("repeats")), int(trial.get("warmup") or 0)
      except (TypeError, ValueError):
        raise ValueError("Try: repeats = a whole number (1 or more), warm-up = a whole number (fewer than the repeats)") from None
      if reps < 1 or warm < 0 or warm >= reps:
        raise ValueError(f"Try: {reps} repeat(s), {warm} warm-up: the repeats 1 or more, the warm-up fewer than them")
      name = split_key(name)[0]
      base = self.study(name)
      values = base.check_try_values(trial.get("values"))
      t = base.as_trial(reps, warm, values=values)
      named(t, self.runs_of(t)[0])  # (before anything of this Try is kept)
      if (json.loads(self.setting(f"trial:{name}") or "{}").get("values") or None) != values:
        self.trial_anew(base, "before a Try of other values")  # (the trial now: only what was tried of these values)
      self.set_setting(f"trial:{name}", json.dumps({"repeats": reps, "warmup": warm, **({"values": values} if values else {})}))
    s = self.study(name, bool(trial))
    if mode == "try" and not (only or pick) or mode == "try" and not on:
      raise ValueError("Try: choose the points and the machines")
    if s.script_problem:
      raise ValueError(s.script_problem)
    with self.lock:
      self.pin_study(s, repin)
      runs, problems = self.runs_of(s)
      if not isinstance(trial, dict):
        named(s, runs)
      rows = {(r["target"], r["pkey"], r["rep"]): r for r in self.q("SELECT * FROM runs WHERE study=?", (s.key,))}
      chosen, skipped, want = [], 0, set()
      if not s.trial:  # (real runs are kept: those that go in are new, each the next repeat of its point)
        how = None if pick else mode
        for run in self.real_plan(s, runs, list(rows.values()), how, pick or None, batch=batch)[0]:
          if run["row"] is not None or (only and run["point"]["slug"] not in only) or not on_target(run["target"], on):
            continue
          if run["problem"]:
            skipped += 1
            continue
          chosen.append(run)
      for run in runs if s.trial else []:
        if (only and run["point"]["slug"] not in only) or not on_target(run["target"], on):
          continue
        if pick and (run["target"], run["point"]["slug"], run["rep"]) not in pick:
          continue
        row = rows.get((run["target"], run["point"]["key"], run["rep"]))
        state = row["state"] if row else None
        if run["problem"]:
          skipped += 1
          continue
        if (mode == "again" and state in FINAL) or (mode == "try" and (state is None or state in FINAL)):
          chosen.append(dict(run, warm=run["rep"] <= s.warmup))
      if s.trial and any((rows.get((run["target"], run["point"]["key"], run["rep"])) or {"state": None})["state"] in FINAL for run in chosen):
        n = sum((rows.get((run["target"], run["point"]["key"], run["rep"])) or {"state": None})["state"] in FINAL for run in chosen)
        self.keep_trial(s, f"before {n} of its runs {'were' if n > 1 else 'was'} tried again")  # (nothing lost)
      now = time.time()
      for run in chosen if s.trial else []:  # (what a trial run before it copied back: away, the new one replaces it)
        old = s.runs_dir / run_dir_name(run["target"]) / run["point"]["slug"] / f"r{run['rep']}"
        if old.is_dir():
          shutil.rmtree(old, ignore_errors=True)
      for run in chosen:
        p = run["point"]
        self.x("INSERT INTO runs (study, target, pkey, rep, slug, point, points, variant, state, attempt, queued, warm, group_inst) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting', 1, ?, ?, ?) ON CONFLICT(study, target, pkey, rep) DO UPDATE SET "
               "slug=excluded.slug, point=excluded.point, points=excluded.points, variant=excluded.variant, state='waiting', attempt=attempt+1, "
               "queued=excluded.queued, warm=excluded.warm, group_inst=excluded.group_inst, build=NULL, builds=NULL, array=NULL, task=NULL, job=NULL, submitted=NULL, started=NULL, "
               "finished=NULL, exit_code=NULL, nodelist=NULL, nnodes=NULL, elapsed=NULL, node_hours=NULL, est_start=NULL, "
               "reason=NULL, metrics=NULL, problems=NULL, error=NULL",
               (s.key, run["target"], p["key"], run["rep"], p["slug"], json.dumps(p["values"]),
                json.dumps([{"slug": x["slug"], "values": x["values"]} for x in p["subs"]]) if p.get("subs") else None,
                run["instance"], now, int(bool(run["warm"])),
                run.get("group_inst") if run.get("group_inst") and run.get("group_inst") != run["instance"] else None))
        want.update(cells_of(run["code"], run["target"], run["instance"]))
      memo, requested = {}, []
      for key in sorted(want):
        c = self.cell(*key, memo)
        if c["state"] not in ("up to date", "running", "starting", "queued"):
          requested.append(key)
      ids = self.request(requested) if requested else []
    if chosen and s.trial:  # (their old values: out of the results until they are done)
      try:
        self.write_results(s)
      except Exception as e:
        log.warning(f"study {name}: results not rewritten: {e}")
    self.wake.set()
    return {"runs": len(chosen), "skipped": skipped, "builds": ids, "problems": problems}

  def advance_studies(self):
    """(scheduler) Runs waiting for their build: once it is done, snapshot it and submit their arrays; if it
    failed, they fail. Runs left submitting by a submission that is no more (shipyard stopped in between, or it
    died): waiting again, so they go in."""
    self.recover_submitting()
    waiting = self.q("SELECT * FROM runs WHERE state='waiting' ORDER BY id")
    groups = defaultdict(list)
    for r in waiting:
      groups[(r["study"], r["target"], r["variant"], code_of(r))].append(r)
    if not groups:
      return
    studies = self.studies()
    for (key, target, inst, code), rs in groups.items():
      name, trial = split_key(key)
      s = studies.get(name)
      if not isinstance(s, Study):
        self.fail_runs(rs, f"study {name}: " + (s["error"] if s else "no longer in the configuration"))
        continue
      if trial:
        s = self.trial_view(s)
      try:
        s = view_of(s, rs[0])
      except ValueError as e:  # (a code no longer of the study, builds no longer a run group)
        self.fail_runs(rs, str(e))
        continue
      cells = cells_of(s.code, target, inst)  # (a run of several builds: each, all done)
      if any(self.last(*k, ACTIVE, kind=None) for k in cells):
        continue
      outs, bad = {}, None
      for k in cells:
        out = self.output(*k)
        last = self.last(*k, kind=None)
        if last and last["state"] in BAD and (not out or last["id"] > out["id"]):
          bad = f"build {last['id']} of {k[0]}@{target}:{k[2]} {last['state']}: {last['error'] or ''}".rstrip(": ")
          break
        outs[k] = out
      if bad:
        self.fail_runs(rs, bad)
        continue
      if not all(outs.values()):
        self.request([k for k, o in outs.items() if not o])  # (e.g. it was never requested: shipyard restarted in between)
        continue
      ids = [r["id"] for r in rs]
      first = outs[cells[0]]["id"]
      by_code = ({sl: outs[k]["id"] for (sl, _, _), k in zip(build_slots([(k[0], k[2]) for k in cells], getattr(s, "several", ())), cells)}
                 if split_multi(inst) else None)  # (each build by its slot: the code, or CODE:VARIANT)
      self.submitting_ids.update(ids)
      if self.x(f"UPDATE runs SET state='submitting', reason='preparing', build=?, builds=?, submitted=?, settings=? WHERE state='waiting' AND id IN ({','.join('?' * len(ids))})",
                (first, json.dumps(by_code) if by_code else None, time.time(), self.history_current_id("studies", s.name), *ids))[1]:
        t = threading.Thread(target=self.submit_group, args=(s, target, inst, by_code or first, ids), daemon=True)
        self.starting = [x for x in self.starting if x.is_alive()] + [t]
        t.start()

  def submit_step(self, ids, text: str) -> None:
    """What a submission is doing now (the runs' reason while submitting: shown beside them)."""
    if ids:
      self.x(f"UPDATE runs SET reason=? WHERE state='submitting' AND id IN ({','.join('?' * len(ids))})", (text, *ids))

  def still_submitting(self, rows) -> list:
    """Of the rows a submission began with, those still of it: submitting since then (not cancelled in between, nor
    tried anew: then another submission's)."""
    if not rows:
      return []
    now = {r["id"]: r for r in self.q(f"SELECT id, state, submitted FROM runs WHERE id IN ({','.join('?' * len(rows))})", [r["id"] for r in rows])}
    return [r for r in rows if r["id"] in now and now[r["id"]]["state"] == "submitting" and now[r["id"]]["submitted"] == r["submitted"]]

  SUBMIT_STUCK = 900  # s a submission may take (its steps all have time limits) before its runs count as cut off

  @property
  def submitting_ids(self) -> set:
    """The runs a submission of this process is under way for."""
    if not hasattr(self, "_submitting_ids"):
      self._submitting_ids, self._started_at = set(), time.time()
    return self._submitting_ids

  def recover_submitting(self):
    """Runs submitting with no submission of this process under way: one of an earlier process (stopped in
    between: at once) or one that died (after SUBMIT_STUCK) is cut off; they wait again, to be submitted anew."""
    live, now = self.submitting_ids, time.time()
    for r in self.q("SELECT id, study, submitted FROM runs WHERE state='submitting'"):
      began = r["submitted"] or 0
      if r["id"] in live or not (began < self._started_at - 5 and now - began > 60 or now - began > self.SUBMIT_STUCK):
        continue
      if self.x("UPDATE runs SET state='waiting', submitted=NULL, reason=? WHERE id=? AND state='submitting'",
                ("submitted anew: its submission was cut off (shipyard stopped while it went in)", r["id"]))[1]:
        log.warning(f"study {r['study']}: run {r['id']} was left submitting: submitted anew")

  def fail_runs(self, rs, error):
    for r in rs:
      self.x("UPDATE runs SET state='failed', error=?, finished=? WHERE id=? AND state IN ('waiting', 'submitting')",
             (error, time.time(), r["id"]))

  def submit_group(self, s: Study, target, inst, build_id, ids):
    """Snapshot the build, write the job script, the task table and the inputs, submit (an array per resource shape).
    build_id: {slot: build} for runs of several builds (a snapshot of each: {CODE.prefix}, {CODE.build}, {CODE.env}; the
    slot: the code, or CODE:VARIANT of a code with several builds there)."""
    rows = self.q(f"SELECT * FROM runs WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids)
    step = lambda text: self.submit_step(ids, text)  # noqa: E731
    try:
      step(f"connecting to {base_of(target)}")
      m = self.machine(target)
      root = self.root(m)
      replace = {}  # (the build's own paths: their snapshot's)
      if isinstance(build_id, dict):
        done, snaps = {}, {}
        for c, bid in build_id.items():
          snaps[c] = self.snapshot_build(m, root, bid, done, step=step)
          replace.update(snaps[c][1]["_replace"])
        snap = {k: v for _, sn in snaps.values() for k, v in sn.items() if "." in k and not k.startswith("_")}  # (the codes they need)
        for c, (d, sn) in snaps.items():  # (each code's own build in the run: over a build of it they need)
          snap.update({f"{c}.prefix": sn["prefix"], f"{c}.build": sn["build"], f"_env_sh:{c}": f"{d}/env.sh"})
        snap_dir, build_id = snaps[next(iter(snaps))][0], next(iter(build_id.values()))
      else:
        snap_dir, snap = self.snapshot_build(m, root, build_id, step=step)
        replace = snap["_replace"]
        snap = {k: v for k, v in snap.items() if k != "_replace"}
      rows = self.still_submitting(rows)  # (the snapshot takes a while: cancelled since, or tried anew, not this one's)
      if not rows:
        return
      step("writing the job scripts")
      shapes, resolved = defaultdict(list), []
      for row in rows:
        run = {"target": target, "instance": inst, "rep": row["rep"], "build": build_id,
               "point": {"slug": row["slug"], "values": json.loads(row["point"]), "subs": json.loads(row["points"] or "null")}}
        if row["group_inst"] and split_multi(row["group_inst"]):  # (a run of some of a group's builds: {shared_dir} the group's, of its first build)
          first = self.output(*[(c, target, i) for c, i in split_multi(row["group_inst"])][0])
          run["shared_build"] = first["id"] if first else build_id
        run["res"] = {}
        rr = self.resolve_run(s, run, root, snap)
        rr["env_sh"] = f"{snap_dir}/env.sh"
        try:  # (as the plan works it out: the build's own paths, not the snapshot's; what it is of kept: how it changed, later)
          rp = self.resolve_run(s, run, root, None)
          rr["fp"], t = run_fp(rp, root), run_texts(rp, root)
          rr["fp_src"] = {"files": {k: self.blob_put(v) for k, v in t["files"].items()}, "env": t["env"], "sbatch": t["sbatch"]}
        except Exception as e:
          rr["fp"] = None
          log.warning(f"study {s.name}: run {row['id']}: no fingerprint: {e}")
        resolved.append((row, rr))
      step("checking the programs are in the build")
      missing, broken = self.missing_programs(m, s, build_id, resolved, replace)
      if broken:  # (in the build, not in its snapshot: one cut short; made again, looked at again)
        log.warning(f"study {s.name}: snapshot{'s' if len(broken) > 1 else ''} {', '.join(broken)} incomplete (a program of the build not in it): made again")
        for d in broken:
          bid = int(PurePosixPath(d).name[1:])
          self.snapshot_build(m, root, bid, anew={bid}, step=step)
        missing, _ = self.missing_programs(m, s, build_id, resolved, replace)
      for row, rr in resolved:
        if row["id"] in missing:
          self.fail_runs([row], missing[row["id"]])
          continue
        shapes[(rr["launcher"], tuple(rr["sbatch"]), tuple(rr["requires_run_env"]))].append((row, rr))
      for (launcher, sbatch, req), items in shapes.items():
        arrays, warm = [(items, None)], is_warm
        if any(warm(it[0]) for it in items) and launcher == "slurm":
          arrays = batch_arrays(items, warm)
        elif any(warm(it[0]) for it in items):  # (the shell launcher runs its tasks one after another: the warm-up runs first)
          arrays = [(sorted(items, key=lambda it: (not warm(it[0]), it[0]["rep"])), None)]
        jobs = []
        for its, after in arrays:
          now = {r["id"] for r in self.still_submitting([row for row, _ in its])}
          its = [it for it in its if it[0]["id"] in now]
          if not its:
            jobs.append(None)
            continue
          dep = f"{after[1]}:{jobs[after[0]]}" if after and jobs[after[0]] else None
          step(f"writing the run directories, submitting ({'sbatch' if launcher == 'slurm' else 'shell launcher'})")
          jobs.append(self.submit_array(m, s, target, inst, build_id, launcher, list(sbatch), list(req),
                                                     f"{snap_dir}/env.sh", its, dep))
    except Exception as e:
      log.warning(f"study {s.name}: submitting {target} {inst}: {e}")
      self.fail_runs(rows, f"submit: {e}")
    finally:
      self.submitting_ids.difference_update(ids)
      self.wake.set()

  def missing_programs(self, m, s: Study, build_id, resolved, replace=None) -> tuple[dict, set]:
    """The runs whose job script runs a program the build does not have (in its snapshot, executable): ({run id: why},
    the snapshots that miss one the build itself has (replace: the build's paths -> the snapshot's): incomplete).
    One look on the machine for all of them; what the directory has instead is part of why."""
    q, wanted = shlex.quote, {}
    for row, rr in resolved:
      for written, path in program_paths(s, rr["values"]):
        wanted.setdefault(path, written)
    if not wanted:
      return {}, set()
    paths = list(wanted)
    back = sorted(((v, k) for k, v in (replace or {}).items()), key=lambda x: len(x[0]), reverse=True)  # (snapshot path -> the build's)
    def own(p):
      for v, k in back:
        if p == v or p.startswith(v + "/"):
          return k + p[len(v):], str(PurePosixPath(v).parent)
      return None, None
    # a program (in a bin/): an executable file; anything else (a data file or directory of the build): there
    test = lambda p: '[ ! -f "$p" ] || [ ! -x "$p" ]' if Path(p).parent.name == "bin" else '[ ! -e "$p" ]'
    script = "".join(f'p={q(p)}; if {test(p)}; then echo "MISSING {i}"; '
                     f'[ -e "$p" ] && echo "HAVE {i} (not an executable file)" || '
                     f'echo "HAVE {i} $(ls -1 "$(dirname "$p")" 2>/dev/null | head -20 | tr "\\n" " ")"; '
                     + (f'[ -e {q(own(p)[0])} ] && echo "BUILD {i}"; ' if own(p)[0] else '') + 'fi\n'
                     for i, p in enumerate(paths)) + "true\n"  # (the last one not there: not the look's exit code)
    out = m.sh(script, timeout=120).decode("utf-8", "replace").splitlines()
    gone, have, broken = set(), {}, set()
    for line in out:
      kind, _, rest = line.partition(" ")
      i, _, text = rest.partition(" ")
      if kind == "MISSING" and i.isdigit():
        gone.add(paths[int(i)])
      elif kind == "BUILD" and i.isdigit():
        broken.add(own(paths[int(i)])[1])
      elif kind == "HAVE" and i.isdigit():
        have[paths[int(i)]] = text.strip()
    why = {}
    for p in gone:
      inside = have.get(p, "")
      what = inside if inside.startswith("(") else (f"its {Path(p).parent.name}/ has: {', '.join(inside.split())}" if inside.split()
                                                    else f"it has no {Path(p).parent.name}/ or it is empty")
      why[p] = (f"{wanted[p]}: not in build {build_id} ({Path(p).name} is not there; {what}). "
                + s.job_said("The job script names a program the build does not install: correct its name, or the build"))
    out = {}
    for row, rr in resolved:
      bad = [why[p] for _, p in program_paths(s, rr["values"]) if p in why]
      if bad:
        out[row["id"]] = "; ".join(bad)
    if out and not broken:
      log.warning(f"study {s.name}: {len(out)} runs not submitted: {next(iter(why.values()))}")
    return out, broken

  def submit_array(self, m, s: Study, target, inst, build_id, launcher, sbatch, req, env_sh, items, after=None) -> str:
    """after: a Slurm dependency (aftercorr:JOB, afterok:JOB): the array waits for it; never satisfied, it is
    cancelled."""
    q = shlex.quote
    aid = self.x("INSERT INTO arrays (study, target, variant, build, launcher, submitted) VALUES (?, ?, ?, ?, ?, ?)",
                 (s.key, target, inst, build_id, launcher, time.time()))[0]
    root = self.root(m)
    jobdir = f"{root}/studies/{s.name}/{s.remote}jobs/a{aid}"
    a = {"id": aid, "jobdir": jobdir, "ntasks": len(items), "target": target, "sbatch": sbatch, "env_sh": env_sh,
         "requires_run_env": req, "launcher": launcher}
    script = job_script(s, a)
    w = [f"set -e\nd={q(jobdir)}\nrm -rf \"$d\"; mkdir -p \"$d/tasks\"",
         f"cat > \"$d/job.sh\" <<'{EOF}'\n{script}\n{EOF}"]
    for i, (row, rr) in enumerate(items):
      w.append(f"cat > \"$d/tasks/{i}.sh\" <<'{EOF}'\n{task_file(rr)}{EOF}")
      rd = q(rr["run_dir"])
      w.append(f"rm -rf {rd}; mkdir -p {rd}" + "".join(f" {q(x)}" for x in rr.get("point_dirs") or []))  # (anew: nothing of a run before it is taken for this one's; its points' directories)
      for name, text in rr["files"].items():
        w.append(f"mkdir -p \"$(dirname {rd}/{q(name)})\"; cat > {rd}/{q(name)} <<'{EOF}'\n{text}{'' if text.endswith(chr(10)) else chr(10)}{EOF}")
      w.append(f"cat > {rd}/{ENV_FILE} <<'{EOF}'\n{env_file(row['id'], s.name, target, row['slug'], row['rep'], rr, env_sh)}{EOF}")
    if launcher == "slurm":
      w.append(f'cd "$d" && sbatch --parsable {f"--dependency={after} --kill-on-invalid-dep=yes " if after else ""}job.sh')
    else:  # (the shell launcher: the tasks one after another, detached, with a heartbeat)
      w.append(f"""mkdir -p "$d/runner"
cat > "$d/runner/cmd.sh" <<'{EOF}'
{shell_runner(jobdir, len(items), f"{root}/studies/.slots", max(rr.get("parallel") or 1 for _, rr in items))}{EOF}
cat > "$d/runner/ts.py" <<'{EOF}'
{TIMESTAMPER}{EOF}
cat > "$d/runner/job.sh" <<'{EOF}'
{detached_script("")}{EOF}
cd "$d/runner" && touch heartbeat && {{ setsid nohup bash job.sh shipyard_study_{aid}. </dev/null >/dev/null 2>&1 & }}
echo "shell$!" """)
    out = m.sh("\n".join(w) + "\n", timeout=300).decode("utf-8", "replace").strip().splitlines()
    job = (out[-1] if out else "").split(";")[0].strip()
    if launcher == "slurm" and not job.isdigit():
      raise RuntimeError(f"sbatch said: {' '.join(out)[-300:] or 'nothing'}")
    self.x("UPDATE arrays SET job=?, jobdir=?, script=? WHERE id=?", (job, jobdir, script, aid))
    gone = []
    for i, (row, rr) in enumerate(items):
      if row["points"] and rr.get("point_computed"):  # (each point's computed values, as submitted)
        pts = json.loads(row["points"])
        self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps([{**x, "computed": c} if c else x for x, c in zip(pts, rr["point_computed"])]), row["id"]))
      args = (aid, i, f"{job}_{i}" if launcher == "slurm" else job, rr["run_dir"],
              json.dumps({"env": rr["run_env"], "launch": rr["launch"], "sbatch": rr["sbatch"], "env_file": True, "fp": rr.get("fp"), "fp_src": rr.get("fp_src"),
                         **({"shared_dir": rr["shared_dir"]} if rr["shared_used"] else {})}), time.time(),
              json.dumps({k: rr["values"][k] for k in rr["groups"]["computed"]}) if rr["groups"]["computed"] else None, row["id"])
      if not self.x("UPDATE runs SET state='pending', reason=NULL, array=?, task=?, job=?, run_dir=?, run_env=?, submitted=?, computed=? "
                    "WHERE id=? AND state='submitting' AND submitted=?", (*args, row["submitted"]))[1]:
        gone.append(f"{job}_{i}" if launcher == "slurm" else None)
    if gone:  # (cancelled, or tried anew, while it went in: its task is not this run's)
      log.warning(f"study {s.name}: array {aid}: {len(gone)} runs cancelled or tried anew while submitted: their tasks cancelled")
      if launcher == "slurm":
        try:
          m.sh("scancel " + " ".join(q(j) for j in gone), timeout=60)
        except Exception as e:
          log.warning(f"study {s.name}: array {aid}: scancel: {e}")
    self._run_poll_at = {**getattr(self, "_run_poll_at", {}), m.name: 0}  # (look soon)
    log.info(f"study {s.name}: array {aid} ({len(items)} runs on {target}) submitted: {job}" + (f" ({after})" if after else ""))
    return job

  # snapshots of builds (§5.3): what a job runs, immutable
  def snapshot_build(self, m, root, build_id, done=None, anew=(), step=None) -> tuple[str, dict]:
    """step: told what it does (a submission's runs: their reason)."""
    lock = self.snap_lock(m.name, build_id)  # (two submissions of runs of the same build: one makes it, the other waits)
    if step and lock.locked():
      step(f"waiting for the snapshot of build {build_id} (another submission makes it)")
    with lock:
      return self._snapshot_build(m, root, build_id, done, anew, step)

  def snap_lock(self, machine: str, build_id) -> threading.Lock:
    with self.lock:
      locks = self.__dict__.setdefault("_snap_locks", {})
      return locks.setdefault((machine, build_id), threading.Lock())

  def _snapshot_build(self, m, root, build_id, done=None, anew=(), step=None) -> tuple[str, dict]:
    """<root>/snapshots/b<id>: a copy of the build's install prefix (of its build directory, if the code has no install
    step), its env.sh (pointing at the snapshots of the codes it was built against) and a manifest. Made once
    (also for the builds it needs, all levels). Returns (its directory, {prefix, build, CODE.prefix, ...})."""
    done = {} if done is None else done
    if build_id in done:
      return done[build_id]
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    deps = json.loads(b["deps"] or "{}")
    replace, values = {}, {}
    for d, did in deps.items():
      ddir, dvals = self.snapshot_build(m, root, did, done, anew, step)
      db = self.one("SELECT * FROM builds WHERE id=?", (did,))
      for k, path in build_paths(root, db["machine"], db["code"], db["variant"]).items():
        if k in ("prefix", "build"):
          replace[path] = dvals[k]
      values.update({f"{d}.prefix": dvals["prefix"], f"{d}.build": dvals["build"]})
      values.update({k: x for k, x in dvals.items() if "." in k and not k.startswith("_")})
      replace.update(dvals.get("_replace", {}))
    paths = build_paths(root, b["machine"], b["code"], b["variant"])
    installed = bool(b["install_sh"]) or b["kind"] == "install"
    if not installed:
      inst = self.installed(b["code"], b["machine"], b["variant"])
      installed = bool(inst)
    s = f"{root}/snapshots/b{build_id}"
    replace[paths["prefix"]] = f"{s}/prefix"
    if not installed:
      replace[paths["build"]] = f"{s}/build"
    env_sh = b["env_sh"] or ""
    for old in sorted(replace, key=len, reverse=True):
      env_sh = env_sh.replace(old, replace[old])
    env_sh = f"# shipyard: snapshot of build {build_id} ({b['code']}@{b['machine']}:{b['variant']})\n" + env_sh
    manifest = {"build": build_id, "code": b["code"], "machine": b["machine"], "variant": b["variant"], "sha": b["sha"],
                "branch": b["branch"], "dirty": bool(b["dirty"]),
                "fingerprint": hashlib.sha1((b["fingerprint"] or "").encode()).hexdigest()[:12],
                "deps": deps, "created": time.time(), "prefix_of": paths["prefix"]}
    q = shlex.quote
    # (made in a directory of its own, moved in whole: never one another maker of it is still copying into or deleting;
    # anew: the one there is incomplete (a program of the build not in it): moved aside, made again, the old one removed)
    copy_build = "" if installed else f'[ -d {q(paths["build"])} ] && cp -a --reflink=auto {q(paths["build"])} "$t/build"\n'
    if step:  # (made once: then only looked at)
      there = build_id not in anew and m.sh(f'[ -e {q(s)}/manifest.json ] && echo yes; true', timeout=60).strip() == b"yes"
      step(f"snapshot of build {build_id}: there already" if there else
           f"snapshot of build {build_id}{' again (incomplete)' if build_id in anew else ''}: copying " + ("the install" if installed else "the build directory (no install step)"))
    m.sh(f"""set -e
s={q(s)}
{f'if [ -e "$s/manifest.json" ]; then old=$(mktemp -d "$s.old.XXXXXX"); mv -T "$s" "$old/s"; fi' if build_id in anew else ''}
if [ ! -e "$s/manifest.json" ]; then
  mkdir -p "$(dirname "$s")"; t=$(mktemp -d "$s.tmp.XXXXXX"); o=; trap 'rm -rf "$t" ${{o:+"$o"}}' EXIT
  if [ -d {q(paths["prefix"])} ]; then cp -a --reflink=auto {q(paths["prefix"])} "$t/prefix"; else mkdir "$t/prefix"; fi
  {copy_build}cat > "$t/env.sh" <<'{EOF}'
{env_sh}{EOF}
  cat > "$t/manifest.json" <<'{EOF}'
{json.dumps(manifest, indent=1)}
{EOF}
  # (another maker (another shipyard) moved its own in first: that one kept, this copy dropped (the trap); one there
  # without a manifest (cut short): moved aside, this one moved in; a whole one moved aside meanwhile: put back)
  n=0
  until mv -T "$t" "$s" || [ -e "$s/manifest.json" ]; do
    [ $((n += 1)) -le 10 ]; o=${{o:-$(mktemp -d "$s.old.XXXXXX")}}; rm -rf "$o/s"
    mv -T "$s" "$o/s" || true
    [ ! -e "$o/s/manifest.json" ] || mv -T "$o/s" "$s" || true
  done
fi
[ -z "${{old:-}}" ] || rm -rf "$old"
""", timeout=3600)
    values.update({"prefix": f"{s}/prefix", "build": f"{s}/build" if not installed else paths["build"],
                   "_replace": replace, "_env_sh": f"{s}/env.sh"})
    done[build_id] = (s, values)
    return s, values
