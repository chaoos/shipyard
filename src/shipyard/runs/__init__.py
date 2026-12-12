"""Running studies: their builds, snapshots, job arrays, the minimal monitoring of their jobs, outputs and results."""

from __future__ import annotations
import contextlib
import csv
import hashlib
import io
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import threading
import time
from collections import defaultdict
from pathlib import Path, PurePosixPath

from ..hub import EOF, NotFound, TIMESTAMPER, job_script as detached_script, job_state_sh
from ..common import ACTIVE, BAD, MARK, log
from ..names import base_of
from ..capture import MANIFEST as CAPTURES, parse_captures
from ..params import recipe_id, split_instance
from ..render import build_paths
from ..studies import (TRIAL, KEPT, kept_of, col_of, build_slots, split_multi, ph_names, point_metrics, point_rows,
                       split_key, ALWAYS_COLLECT, csv_cells, csv_columns, ENV_FILE, env_file, uenv_start, BIG_FILE,
                       glob_re, path_matches, pick_files, failure_reason, log_files, log_order, RESERVED_FILES,
                       regex_group, run_name, run_selected, check_derive, check_columns, derive_from_form,
                       derive_values, file_pattern, row_env, run_files, listing_cache, summary_csv, FAILED, FINAL,
                       Study, check_extract, check_path, extract_from_form, extract_metrics, job_script, results_csv,
                       run_dir_name, shell_runner, task_file, write_if_changed, point_dir_of, is_warm)
from .helpers import (UNDER_WAY, RUN_FILES_SHOWN, SLURM_STATES, POLL_RUNNING, POLL_PENDING, LOST_AFTER, run_limited,
                      PROGRAM_RE, dir_kb, cells_of, view_of, one_build_of, unit_label, code_of, program_paths,
                      sacct_ids, sacct_time, warmup_arrays, batch_arrays, FP_PARTS, run_norm, run_fp, own_files,
                      run_texts, udiff, recipe_lines, mtime_of, on_target, run_layer_name)
from .catalog import Catalog
from .preview import Previews
from .resolve import Resolving
from .outdated import Outdated
from .plan import Planning


class Runs(Catalog, Previews, Resolving, Outdated, Planning):
  """Yard: studies."""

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
                f"The job script names a program the build does not install: correct its name, or the build")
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
    for name, rs in by_machine.items():
      forced = force_study and any(split_key(r["study"])[0] == force_study for r in rs)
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
          if a == "cancelled" and not e["start"] and (r["reason"] or "").startswith("Dependency"):
            upd["error"] = "not run: the warm-up repeat it waited for did not complete (Rerun failed runs both)"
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
      local = self.collect_run(m, s, r)
      if r["points"]:  # (several points: the values of each, from its files)
        self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps(point_metrics(s, local, r)), run_id))
      else:
        metrics, problems = extract_metrics(s, local, json.loads(r["point"]))
      if r["state"] in FAILED and r["state"] != "cancelled" and not r["error"]:  # (why: from its output)
        self.x("UPDATE runs SET error=? WHERE id=?", (failure_reason(local, r["exit_code"]) or None, run_id))
    except Exception as e:
      problems.append(f"collect: {e}")
    self.x("UPDATE runs SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), run_id))
    self.write_results(s)

  def local_run_dir(self, s: Study, r) -> Path:
    return s.runs_dir / run_dir_name(r["target"]) / r["slug"] / f"r{r['rep']}"

  def collect_run(self, m, s: Study, r) -> Path:
    """The run's files (stdout, stderr, what collect names) into <study dir>/runs/TARGET/POINT/rN/."""
    pats = " ".join(shlex.quote(p) for p in ALWAYS_COLLECT + s.collect)  # (expanded once, below: a name with spaces stays one)
    skip = " ".join(sorted(RESERVED_FILES - set(ALWAYS_COLLECT)))  # (shipyard's own: not with a wildcard such as *)
    # (a directory a pattern matches: the files in it; each file once)
    data = m.sh(f"cd {shlex.quote(r['run_dir'])} 2>/dev/null || exit 0\nshopt -s nullglob globstar\nf=()\ndeclare -A seen\n"
                f"for x in {skip}; do seen[$x]=1; done\n"
                f"IFS=\nadd() {{ [ -z \"${{seen[$1]}}\" ] && seen[$1]=1 && f+=(\"$1\"); }}\n"
                f"for p in {pats}; do for x in $p; do if [ -f \"$x\" ]; then add \"$x\"; elif [ -d \"$x\" ]; then "
                f"while IFS= read -r -d '' y; do add \"$y\"; done < <(find \"$x\" -type f -print0); fi; done; done\n"
                f"[ ${{#f[@]}} -gt 0 ] && tar cf - \"${{f[@]}}\" 2>/dev/null\ntrue\n",
                timeout=1800)
    local = self.local_run_dir(s, r)
    if local.exists():
      shutil.rmtree(local)
    local.mkdir(parents=True)
    if data:
      with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(local, filter="data")
    copied = {}  # (what shipyard copied, as it then was: a file made or changed here later is told apart)
    for f in local.rglob("*"):
      if f.is_file() and not f.is_symlink():
        st = f.stat()
        copied[str(f.relative_to(local))] = [st.st_size, int(st.st_mtime)]
    self.x("UPDATE runs SET copied=? WHERE id=?", (json.dumps(copied), r["id"]))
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
    """The results folder: results.csv (a row per finished run) and files/TARGET/POINT/rN/… (the files kept whole;
    their column has the path in the folder). again: the values are taken anew from the runs' copied-back files
    (after the values taken changed). Each run's directory is listed once."""
    with listing_cache():
      return self._write_results(s, again)

  def _write_results(self, s: Study, again=False) -> bool:
    rows = self.q(f"SELECT * FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))}) ORDER BY target, slug, rep",
                  (s.key, *FINAL))
    cur = self.run_currency(s)  # (real runs: only those as they would run now, of points the study has)
    if cur is not None:
      rows = [r for r in rows if r["id"] in cur and not cur[r["id"]]["outdated"]]
    whole = [col_of(e) for e in s.extract if e.get("how") == "file"]
    keep = set()
    builds = {}
    out, expanded = [], []
    for r in rows:  # (a run of several points: a row per point)
      if again and r["points"] and self.local_run_dir(s, r).is_dir():
        pts = point_metrics(s, self.local_run_dir(s, r), r)
        if json.dumps(pts) != r["points"]:
          self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps(pts), r["id"]))
        r = {**dict(r), "points": json.dumps(pts)}
      expanded += point_rows(r)
    for r in expanded:
      ps = r.get("point_slug") or r["slug"]
      if not s.run_in(r["target"], ps, r["rep"]):  # (the runs selected: Post-process)
        continue
      if cur is not None and r.get("point_slug") and cur[r["id"]]["subs"] is not None and ps not in cur[r["id"]]["subs"]:
        continue  # (a point of a run the study no longer has)
      local = self.local_run_dir(s, r)
      metrics = json.loads(r["metrics"] or "{}")
      if again and local.is_dir() and not r.get("point_slug"):
        metrics, problems = extract_metrics(s, local, json.loads(r["point"] or "{}"))
        if json.dumps(metrics) != (r["metrics"] or "{}") or json.dumps(problems) != (r["problems"] or "[]"):
          self.x("UPDATE runs SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), r["id"]))
      under_point = f"files/{run_dir_name(r['target'])}/{ps}/r{r['rep']}"
      under_run = f"files/{run_dir_name(r['target'])}/{r['slug']}/r{r['rep']}"  # (a file all the points of a run share: once)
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
        metrics.update(derive_values(s.derive_cols, row_env({**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}, metrics, dict(r)))[0])
      b = builds.get(r["build"])
      if r["build"] and b is None:
        b = builds[r["build"]] = (self.q("SELECT * FROM builds WHERE id=?", (r["build"],)) or [{}])[0]
      b = b or {}
      out.append({"target": r["target"], "values": {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}, "rep": r["rep"],
                  "warm": is_warm(r), "state": r["state"],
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

  @staticmethod
  def preview_pick(rows, run_id=None, code=None):
    """The row of the runs whose file the preview shows: of the run asked for (run_id: ID, or ID.SUB a point of a run
    of several: that one), else the first copied back; a point of code (the value being written: its file is that
    code's) before the others."""
    rid, _, sub = str(run_id if run_id is not None else "").partition(".")
    mine = [r for r in rows if rid.isdigit() and r["id"] == int(rid)] or [r for r in rows if Path(r["local"]).is_dir()]
    fits = lambda r: not code or json.loads(r["point"] or "{}").get("code", code) == code  # noqa: E731
    return next((r for r in mine if sub.isdigit() and r.get("sub") == int(sub)), None) or next(
      (r for r in mine if fits(r)), None) or next(iter(mine), None)

  def process_preview(self, name, post, run_id=None, file=None, every=False, rel=None, heads=None, trial=False,
                      target=None, reps=None, code=None, outdated=False) -> dict:
    """The study's post-processing as on the page (post: extract, derive, combine), tried on its finished runs' copied-
    back files (the first 200): {runs: [{id, target, slug, rep, state, values,
    metrics, derived, problems}], total, file: the file of a run, with where each text pattern matches, summary, axes,
    columns: {each file of heads (those CSV values read): {rel, run, cols: [[name, first value]]}}}. every:
    all the runs (up to 5000), no file (tab Plot). In a process of its own, stopped after a while (a pattern that takes
    too long). trial: on the trial runs. target: those of one target only (targets: the finished runs of each).
    outdated: real runs not as they would run now too (default: only those that are; each run's why: outdated). reps
    (a study with warm-up repeats): "repeats" (default: without the warm-up ones, as summary.csv), "warmup" (those
    only) or "both"; the summary of the page combines those."""
    s = self.study(name, trial)
    targets = {}
    extract = check_extract(extract_from_form(post.get("extract") or []), "values taken")
    derive = check_derive(derive_from_form(post.get("derive") or []), "derived columns")
    check_columns(extract, derive, s.codes, "Post-process")
    combine = str(post.get("combine") or "")
    only, leave_out = str(post.get("only") or "").split(), [str(x) for x in post.get("leave_out") or []]
    stub = type("Post", (), {"extract": extract, "derive_cols": derive, "warmup": s.warmup, "output_paths": s.output_paths, "hook": s.hook,
                             "axis_names": s.axis_names, "extract_stale": s.stale_extract(extract)})()
    name_of = str(file or "stdout")
    cur = self.run_currency(s) or {}  # (real runs: why each is not as it would run now; a point the study no longer has)
    why = lambda x: (cur.get(x["id"]) or {}).get("outdated") or ([f"{x['point_slug']} is no longer one of the study's points"] if x.get(  # noqa: E731
      "point_slug") and (cur.get(x["id"]) or {}).get("subs") is not None and x["point_slug"] not in cur[x["id"]]["subs"] else [])
    rows = [dict(x, local=str(self.local_run_dir(s, r)), warm=is_warm(r), outdated=why(x)) for r in self.q(
      f"SELECT * FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))}) ORDER BY target, slug, rep", (s.key, *FINAL))
      for x in point_rows(r)]  # (a run of several points: a row per point)
    n_old, warm_any = sum(1 for r in rows if r["outdated"]), any(r["warm"] for r in rows)
    if not outdated:
      rows = [r for r in rows if not r["outdated"]]
    if reps in ("warmup", "both") and any(r["warm"] for r in rows):  # (the warm-up runs too, or only: combined like the others)
      rows = [r for r in rows if reps == "both" or r["warm"]]
    elif not every:
      rows = [r for r in rows if not r["warm"]]
    for r in rows:
      targets[r["target"]] = targets.get(r["target"], 0) + 1
    if target in targets:
      rows = [r for r in rows if r["target"] == target]
    total, rows = len(rows), rows[:5000 if every else 200]
    pick = None if every else self.preview_pick(rows, run_id, code or next(
      (e.get("code") for e in extract if (e.get("file") or "stdout") == name_of and e.get("code")), None))

    shas, vers = {}, self.history_ids("studies", split_key(s.name)[0])["ids"]

    def commit_of(r):  # (the commit its build is of; of a run of several builds: CODE:SHA of each)
      ids = [(c, b) for c, b in json.loads(r.get("builds") or "{}").items() if b] or ([("", r["build"])] if r.get("build") else [])
      for _, b in ids:
        if b not in shas:
          shas[b] = (self.q("SELECT sha FROM builds WHERE id=?", (b,)) or [{"sha": None}])[0]["sha"]
      return " ".join((f"{c}:" if len(ids) > 1 else "") + shas[b][:10] for c, b in ids if shas[b]) or None
    rows = [dict(r, commit=commit_of(r), version=vers.get(str(r.get("settings"))) if r.get("settings") is not None else None) for r in rows]

    def work():
      out = []
      for r in rows:
        values, local = {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}, Path(r["local"])  # (and the computed values)
        metrics, problems = extract_metrics(stub, local, values, point_dir_of(r)) if local.is_dir() else ({}, ["its files are not copied back"])
        derived, more = derive_values(derive, row_env(values, metrics, r))
        ps = r.get("point_slug") or r["slug"]  # (a point of a run of several: its own; the run's in run_slug)
        out.append({"id": r["id"], "target": r["target"], "slug": ps, "rep": r["rep"], "state": r["state"], "warm": r.get("warm", False),
                    "outdated": r.get("outdated") or [], "commit": r["commit"], "version": r["version"],
                    "values": values, "metrics": metrics, "derived": derived, "problems": problems + more,
                    "elapsed": r["elapsed"], "node_hours": r["node_hours"], "nnodes": r["nnodes"], "name": run_name(r["target"], ps, r["rep"]),
                    **({"run_slug": r["slug"], "sub": r["sub"]} if r.get("point_slug") else {}),
                    "in": run_selected(only, leave_out, r["target"], ps, r["rep"])})
      shown = None
      if pick:
        local, values = Path(pick["local"]), {**json.loads(pick["point"] or "{}"), **json.loads(pick.get("computed") or "{}")}
        pat = file_pattern(s.output_paths.get(name_of, name_of), values, point_dir_of(pick))
        found = run_files(local, pat)
        shown = {"run": pick["id"], "sub": pick.get("sub"), "name": name_of, "pattern": pat, "files": [str(f.relative_to(local)) for f in found][:200]}
        if found:  # (the one asked for; else the one the first value of the file reads, or the first)
          ex1 = next((e for e in extract if (e.get("file") or "stdout") == name_of), {})
          f0 = next((f for f in found if str(f.relative_to(local)) == rel), None) or (pick_files(found, ex1.get("files", "all")) or found)[0]
          shown["used"] = [str(f.relative_to(local)) for f in pick_files(found, ex1.get("files", "all"))] if ex1 else []
          text = f0.read_text(errors="replace")
          shown.update(rel=str(f0.relative_to(local)), size=len(text), text=text[:300000], spans=[], reads={})
          for e in extract:
            if (e.get("file") or "stdout") != name_of:
              continue
            mine = pick_files(found, e.get("files", "all"))
            shown["reads"][e["name"]] = [str(f.relative_to(local)) for f in mine]
            reads = f0 in mine  # (a file of the pattern it does not read: all faint)
            if e.get("how") == "csv":  # (its column: the header cell, and each value; those used)
              hspan, cells = csv_cells(e, shown["text"], values)
              mt = e.get("match", "last")
              used = {mt} if isinstance(mt, int) else {"first": {0}, "last": {len(cells) - 1}}.get(mt, set(range(len(cells))))
              used = used if reads else set()
              if hspan:
                shown["spans"].append({"name": e["name"], "s": hspan[0], "e": hspan[1], "used": False, "g": None, "head": True})
              for k, (a, b) in enumerate(cells[:5000]):  # (the column faint, the value(s) taken strong)
                shown["spans"].append({"name": e["name"], "s": a, "e": b, "used": k in used, "g": [a, b] if k in used else None})
              continue
            if e.get("how", "regex") != "regex":
              continue
            rx = re.compile(e["regex"], re.M)
            g = regex_group(e, rx)
            ms = [m for m in itertools.islice(rx.finditer(shown["text"]), 500) if m.group(g) is not None]
            mt = e.get("match", "last")
            used = {mt} if isinstance(mt, int) else {"first": {0}, "last": {len(ms) - 1}}.get(mt, set(range(len(ms))))
            used = used if reads else set()
            for i, m in enumerate(ms):
              shown["spans"].append({"name": e["name"], "s": m.start(), "e": m.end(), "used": i in used,
                                     "g": list(m.span(g)) if g else None})
      columns = {}
      for h in (heads or [])[:20] if pick else []:  # (the columns a CSV value can read: of the file it reads, in the run shown)
        local, values = Path(pick["local"]), {**json.loads(pick["point"] or "{}"), **json.loads(pick.get("computed") or "{}")}
        found = run_files(local, file_pattern(s.output_paths.get(str(h), str(h)), values, point_dir_of(pick)))
        if found:
          try:
            with open(found[0], errors="replace") as fh:
              cols = csv_columns(fh.read(65536))
          except OSError:
            continue
          columns[str(h)] = {"rel": str(found[0].relative_to(local)), "run": pick["id"], "cols": cols[:500]}
      summary = None
      if combine and out and not every:
        summary = list(csv.reader(io.StringIO(summary_csv(stub, [dict(x, metrics={**x["metrics"], **x["derived"]}, warm=False) for x in out if x["in"]], combine))))
      return {"runs": out, "total": total, "file": shown, "summary": summary, "axes": s.axis_names(), "warmup": s.warmup or int(warm_any),
              "outdated": n_old,
              "same_file": [{k: x[k] for k in ("name", "code", "pattern", "why")} for x in s.same_file_values(extract)],
              "columns": columns, "targets": targets, "target": target if target in targets else None}
    return run_limited(work, 6)

  def output_matches(self, name, outputs, remote=False, run_id=None) -> dict:
    """What the output files' paths (as typed: [{name, path}]) match in a run of the study (run_id; default: the last
    finished): in its files copied back, or (remote) in its directory on the machine (what a path copies back once it
    is saved; a running run's too). {run: {id, name, state}, runs: those that can be picked (the last 200), where,
    matches: {name: [{name, size}]}, errors: {name: why}, big: the size warned about}."""
    s = self.study(name)
    views = {s.key: s, s.name + TRIAL: self.trial_view(s)}  # (a trial run's files: in trial/runs)
    states = ("completed", "failed", "timeout", "cancelled") + (("running",) if remote else ())
    rows = [r for r in self.q(f"SELECT * FROM runs WHERE study IN (?, ?) AND state IN ({','.join('?' * len(states))}) "
                              "ORDER BY COALESCE(finished, started, 0) DESC, id DESC LIMIT 200", (name, name + TRIAL, *states))]
    rows = [r for r in rows if remote and r["run_dir"] or not remote and self.local_run_dir(views[r["study"]], r).is_dir()]
    nm = lambda r: run_name(r["target"], r["slug"], r["rep"]) + (" (trial)" if r["study"] != name else "")  # noqa: E731
    out = {"run": None, "runs": [{"id": r["id"], "name": nm(r), "state": r["state"]} for r in rows],
           "where": "on the machine" if remote else "copied back", "matches": {}, "errors": {}, "big": BIG_FILE}
    if not rows:
      return out
    r = next((x for x in rows if run_id is not None and str(x["id"]) == str(run_id)), rows[0])
    out["run"] = {"id": r["id"], "name": nm(r), "state": r["state"], "last": r is rows[0]}
    values = {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}
    if remote:
      text = self.machine(r["target"]).sh(f"cd {shlex.quote(r['run_dir'])} 2>/dev/null && find . -type f -printf '%s\\t%P\\n' 2>/dev/null | head -20000; true",
                                          timeout=60).decode("utf-8", "replace")
      have = [(n, int(z)) for z, _, n in (ln.partition("\t") for ln in text.splitlines()) if z.isdigit() and n]
    else:
      local = self.local_run_dir(views[r["study"]], r)
      have = [(f.relative_to(local).as_posix(), f.stat().st_size) for f in local.rglob("*") if f.is_file()]
    for o in outputs or []:
      n, path = str(o.get("name") or "").strip() or str(o.get("path") or "").strip(), str(o.get("path") or "").strip()
      if not path:
        continue
      try:
        rx = glob_re(file_pattern(check_path(path, "the path"), values, point_dir_of(r)))
      except ValueError as e:
        out["errors"][n] = str(e)
        continue
      out["matches"][n] = sorted(({"name": f, "size": z} for f, z in have if path_matches(rx, f, path)),
                                 key=lambda x: x["name"])[:500]
    return out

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

  def captured_files(self, name) -> dict:
    """The files each output file's path captured in the study's finished runs (copied back): {files: {output: [{name,
    runs: in how many}]}, runs: how many runs were looked at}. For Post-process: a value is read from one of them."""
    s = self.study(name)
    views = {s.key: s, s.name + TRIAL: self.trial_view(s)}
    rows = self.q(f"SELECT * FROM runs WHERE study IN (?, ?) AND state IN ({','.join('?' * len(FINAL))}) ORDER BY id DESC LIMIT 1000",
                  (name, name + TRIAL, *FINAL))
    seen = {o["name"]: {} for o in s.outputs}
    n = 0
    for r in rows:
      local = self.local_run_dir(views[r["study"]], r)
      if not local.is_dir():
        continue
      n += 1
      values = {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}
      have = [f.relative_to(local).as_posix() for f in local.rglob("*") if f.is_file()]
      for o in s.outputs:
        pat = file_pattern(o["path"], values, point_dir_of(r))
        rx = glob_re(pat)
        for f in have:
          if path_matches(rx, f, pat):
            seen[o["name"]][f] = seen[o["name"]].get(f, 0) + 1
    return {"runs": n, "files": {k: [{"name": f, "runs": c} for f, c in sorted(v.items())][:300] for k, v in seen.items()}}

  def form_to_change(self, name) -> dict:
    """The study's form, to change a part of it and save it: not one whose study.toml does not read (its form is empty:
    saving it would lose the rest)."""
    sf = self.study_form(name)
    if sf["toml_error"]:
      raise ValueError(f"{sf['toml_error']}: put it right first (Settings → TOML)")
    return sf["form"]

  def save_post(self, name, post) -> dict:
    """The study's post-processing (values taken, derived columns, repeats combined) saved; the results anew."""
    form = self.form_to_change(name)
    form.update(extract=post.get("extract") or [], derive=post.get("derive") or [], combine=str(post.get("combine") or ""),
                only=str(post.get("only") or ""), leave_out=list(post.get("leave_out") or []))
    return self.save_study(name, form, origin="post-process")

  def save_plots(self, name, plots, show_repeats=None) -> dict:
    """The study's plots (tab Plot) saved into its study.toml, with show_repeats if given (the runs the plots, results and
    Post-process use; the results stay as they are)."""
    form = self.form_to_change(name)
    form["plots"] = list(plots or [])
    if show_repeats is not None:
      form["show_repeats"] = show_repeats
    return self.save_study(name, form, results=False, origin="plots")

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
