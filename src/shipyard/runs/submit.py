"""Submitting runs: the new ones of a Try or a Run, their builds, snapshots of builds (the job arrays: arrays.py)."""

from __future__ import annotations
import hashlib
import json
import shlex
import threading
import time
from collections import defaultdict
from pathlib import Path, PurePosixPath

from ..hub import EOF
from ..common import ACTIVE, BAD, log
from ..names import base_of
from ..params import split_instance
from ..render import build_paths
from ..studies import SUBMIT_FAILED, build_slots, split_multi, Study, is_warm, own_point, point_values, row_points
from .helpers import cells_of, view_of, code_of, program_paths, refused, run_fp, run_texts, on_target


class Submitting:
  """Yard: submitting runs, snapshots of builds."""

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
      with self.quiet():
        ids = self.request(todo) if todo else []
    self.wake.set()
    if ids:
      self.event("build", "study", s.name, f"Build: {len(set(ids))} build{'s' if len(set(ids)) > 1 else ''}", {"builds": sorted(set(ids))},
                 of=[*{("machine", base_of(k[1])): 1 for k in todo}, *{("code", k[0]): 1 for k in todo}])
    return {"builds": ids, "total": len(want), "problems": problems}

  def submit_study(self, name, mode="fill", repin=False, only=None, runs_=None, on=None, batch=None, values=None, cells=None) -> dict:
    """Submit runs: new ones (those there are stay as they ran), each call a batch: fill (Run): each point up to the
    study's repeats of runs that count; again: N more of each (batch: {runs, warmup}: after so many warm-up runs); try:
    one of each of the points and machines named (values: {name: [values]}, of a run of several points those only); runs_:
    [run ids]: each of these again, one run (a batch of the kind theirs is). new_runs says which. Their builds are
    requested (the study builds, with the codes they need) and each group goes in once its build is done. only: [slugs]
    (default: all points); on: [targets or machines] (default: all); cells: [[target, slug]]: of these points on these
    machines only (those chosen on the page, not a points × machines rectangle). {runs: how many, batch: its id (None: nothing to
    submit), skipped: those with a problem, never: points on a machine left out, never run ([[never]]), builds: [ids], problems}."""
    if mode not in ("fill", "again", "try"):
      raise ValueError(f"mode {mode!r}: fill, again or try")
    s = self.study(name)
    if s.data_points:
      raise ValueError(f"{name}: a study of data points: Collect… collects it (shipyard study collect), not Try or Run")
    if mode == "try" and runs_ is None and not (only and on) and cells is None:
      raise ValueError("Try: choose the points and the machines")
    if cells is not None:
      try:
        cells = {(str(t), str(p)) for t, p in cells}
      except (TypeError, ValueError):
        raise ValueError("cells: [[target, point]]") from None
      if not cells:
        raise ValueError(f"{name}: choose the cells (points on their machines)")
    values = s.check_try_values(values)
    if s.script_problem or s.when_gone:
      raise ValueError(s.script_problem or s.when_problems()[0])
    with self.lock:
      pins = self.pins(s.name) if s.commit == "pin" else {}
      self.pin_study(s, repin)
      runs, problems = self.runs_of(s)
      if (only or on) and runs_ is None:  # (the points and machines named: each one of these runs; else a typo submits nothing)
        slugs, ts = list(dict.fromkeys(r["point"]["slug"] for r in runs)), list(dict.fromkeys(r["target"] for r in runs))
        bad = [x for x in only or [] if x not in slugs]
        if bad:
          raise ValueError(f"{s.name}: no point {', '.join(bad)} (its points: {', '.join(slugs[:10])}{' …' if len(slugs) > 10 else ''})")
        bad = [x for x in on or [] if not any(on_target(t, [x]) for t in ts)]
        if bad:
          raise ValueError(f"{s.name}: not on {', '.join(bad)} (its machines: {', '.join(ts)})")
      if cells is not None and runs_ is None:
        bad = sorted(cells - {(r["target"], r["point"]["slug"]) for r in runs})
        if bad:
          raise ValueError(f"{s.name}: no point {bad[0][1]} on {bad[0][0]}{f' (and {len(bad) - 1} more)' if len(bad) > 1 else ''}")
      rows = self.q("SELECT * FROM runs WHERE study=?", (s.name,))
      ids, kind = None, "try" if mode == "try" else "run"
      if runs_ is not None:
        ids = {int(x) for x in runs_}
        mine = [r for r in rows if r["id"] in ids]
        if len(mine) < len(ids) or not ids:
          raise ValueError(f"{s.name}: no run {', '.join(str(x) for x in sorted(ids - {r['id'] for r in mine})) or 'named'}")
        kinds = {b["kind"] for b in self.q(f"SELECT kind FROM batches WHERE id IN ({','.join('?' * len(mine))})", [r["batch"] for r in mine])}
        kind = "try" if kinds == {"try"} else "run"
      left = []  # (of points never run: not submitted)
      new = self.new_runs(s, runs, rows, self.run_states(s, rows, runs), mode, ids, batch, only, on, values, left=left, cells=cells)
      chosen, want, now, bid = [r for r in new if not r["problem"]], set(), time.time(), None
      warm = defaultdict(list)  # ((target, point): the warm-up runs of this batch)
      own = own_point if s.size_alias else lambda v: v
      try:  # (all of them, or none)
        if chosen:
          bid = self.db.execute("INSERT INTO batches (study, kind, created) VALUES (?, ?, ?)", (s.name, kind, now)).lastrowid
        for run in chosen:
          p, keys = run["point"], [(run["target"], k) for k in run["keys"]]
          rid = self.db.execute(
            "INSERT INTO runs (study, target, pkey, rep, slug, point, points, variant, state, attempt, queued, warm, group_inst, batch, after) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting', 1, ?, ?, ?, ?, ?)",
            (s.name, run["target"], p["key"], run["rep"], p["slug"], json.dumps(own(p["values"])),  # (no {global_size}: as rows of before)
             json.dumps([{"slug": x["slug"], "values": own(x["values"])} for x in p["subs"]]) if p.get("subs") else None,
             run["instance"], now, run["warm"], run["group_inst"] if run["group_inst"] != run["instance"] else None, bid,
             json.dumps(sorted({*run["after"], *(i for k in keys for i in warm[k])})))).lastrowid
          for k in run["warm_of"]:
            warm[(run["target"], k)].append(rid)
          want.update(cells_of(run["code"], run["target"], run["instance"]))
        self.db.commit()
      except BaseException:
        self.db.rollback()
        raise
      memo, requested, builds, failed = {}, [], [], None
      try:
        for key in sorted(want):
          c = self.cell(*key, memo)
          if c["state"] not in ("up to date", "running", "starting", "queued"):
            requested.append(key)
        with self.quiet():
          builds = self.request(requested) if requested else []
      except Exception as e:
        failed = str(e) or type(e).__name__
        raise
      finally:  # (the batch is there: said, also when its builds could not be asked for)
        if bid is not None:
          self.submit_said(s, mode, kind, runs_, bid, chosen, new, left, builds, failed,
                           {k: v for k, v in self.pins(s.name).items() if pins.get(k) != v} if s.commit == "pin" and pins else {})
    self.wake.set()
    return {"runs": len(chosen), "batch": bid, "skipped": len(new) - len(chosen), "never": len(left), "builds": builds, "problems": problems}

  def submit_said(self, s: Study, mode, kind, runs_, bid, chosen, new, left, builds, failed, repinned):
    """The event of a Try or Run submitted (batch bid): 'Run… → #82: 32 runs on 4 machines (with v14 added Q)'."""
    machines = list(dict.fromkeys(base_of(r["target"]) for r in chosen))
    if runs_ is not None:
      ids = sorted(int(x) for x in runs_)
      head = f"{kind.capitalize()} again → #{bid}: " + (f"run {ids[0]}" if len(ids) == 1 else f"runs {', '.join(map(str, ids))}" if len(ids) <= 5 else f"{len(chosen)} runs")
    else:
      head = f"{'Try…' if mode == 'try' else 'Run… (more of each)' if mode == 'again' else 'Run…'} → #{bid}: {len(chosen)} run{'s' if len(chosen) != 1 else ''}"
    head += f" on {self.title_of('machines', machines[0])}" if len(machines) == 1 and runs_ is None else f" on {len(machines)} machines" if len(machines) > 1 else ""
    v = self.version_now(s.name)
    head += f" (with {v})" if v else ""
    if failed:
      head += f"; its builds could not be asked for: {failed}"
    detail = {k: v for k, v in (("skipped", len(new) - len(chosen)), ("never", len(left)), ("repinned", repinned), ("error", failed)) if v}
    ids = [r[0] for r in self.db.execute("SELECT id FROM runs WHERE batch=?", (bid,))]
    self.event("try" if mode == "try" else "again" if runs_ is not None or mode == "again" else "run", "study", s.name, head,
               {"batch": bid, "runs": ids, **({"builds": sorted(set(builds))} if builds else {})}, detail or None,
               of=self.runs_about(ids, s.code))

  def advance_studies(self):
    """(scheduler) Runs waiting for their build: once it is done (and their warm-up run has a job: hold_back), snapshot it
    and submit their arrays; if it failed, they fail. Runs left submitting by a submission that is no more (shipyard
    stopped in between, or it died): their job is adopted, or they go in anew (recover_submitting)."""
    self.recover_submitting()
    self.advance_collects()  # (the jobs of Collects: jobsubmit.py)
    self.results_anew()
    waiting = self.q("SELECT * FROM runs WHERE state='waiting' ORDER BY id")
    groups = defaultdict(list)
    for r in waiting:
      groups[(r["study"], r["target"], r["variant"], code_of(r))].append(r)
    if not groups:
      return
    studies = self.studies()
    for (name, target, inst, code), rs in groups.items():
      s = studies.get(name)
      if not isinstance(s, Study):
        self.fail_runs(rs, f"study {name}: " + (s["error"] if s else "no longer in the configuration"))
        continue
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
        with self.quiet():  # (shipyard's own: no action)
          self.request([k for k, o in outs.items() if not o])  # (e.g. it was never requested: shipyard restarted in between)
        continue
      rs = self.hold_back(s, target, rs)  # (a warm-up run of an earlier Try or Run first)
      if not rs:
        continue
      ids, began = [r["id"] for r in rs], time.time()
      first = outs[cells[0]]["id"]
      by_code = ({sl: outs[k]["id"] for (sl, _, _), k in zip(build_slots([(k[0], k[2]) for k in cells], getattr(s, "several", ())), cells)}
                 if split_multi(inst) else None)  # (each build by its slot: the code, or CODE:VARIANT)
      self.submitting_ids.update(ids)
      if self.x(f"UPDATE runs SET state='submitting', reason='preparing', build=?, builds=?, submitted=?, settings=? WHERE state='waiting' AND id IN ({','.join('?' * len(ids))})",
                (first, json.dumps(by_code) if by_code else None, began, self.history_current_id("studies", s.name), *ids))[1]:
        t = threading.Thread(target=self.submit_group, args=(s, target, inst, by_code or first, ids, began), daemon=True)
        self.starting = [x for x in self.starting if x.is_alive()] + [t]
        t.start()
      else:
        self.submitting_ids.difference_update(ids)  # (another process took them)

  def submit_step(self, ids, text: str) -> None:
    """What a submission is doing now (the runs' reason while submitting: shown beside them)."""
    if ids:
      self.x(f"UPDATE runs SET reason=? WHERE state='submitting' AND id IN ({','.join('?' * len(ids))})", (text, *ids))

  def still_submitting(self, rows) -> list:
    """Of the rows a submission began with, those still of it: submitting since then (not cancelled in between, nor
    waiting again since: then another submission's)."""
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

  def fail_runs(self, rs, error):
    """Runs that did not go in: failed; refused by sbatch (QOSMaxNodePerJobLimit …): submission failed, nothing ran."""
    for r in rs:
      self.x("UPDATE runs SET state=?, error=?, finished=? WHERE id=? AND state IN ('waiting', 'submitting')",
             (SUBMIT_FAILED if refused(error) else "failed", error, time.time(), r["id"]))

  def refused_init(self):
    """(Runs sbatch refused, kept as failed by a shipyard of before (no job, error "submit: …: sbatch: error: …"):
    submission failed, their history too, as if so from the first.)"""
    ids = [r[0] for r in self.db.execute("SELECT id FROM runs WHERE state='failed' AND COALESCE(job, '')='' AND error LIKE 'submit: %sbatch: error: %'")]
    if not ids:
      return
    qs, last = ",".join("?" * len(ids)), self.db.execute("SELECT COALESCE(MAX(id), 0) FROM run_events").fetchone()[0]
    self.db.execute(f"UPDATE runs SET state=? WHERE id IN ({qs})", (SUBMIT_FAILED, *ids))
    self.db.execute(f"DELETE FROM run_events WHERE id > ? AND run IN ({qs})", (last, *ids))  # (the trigger's: not a change of now)
    self.db.execute(f"UPDATE run_events SET what=? WHERE what='failed' AND run IN ({qs})", (SUBMIT_FAILED, *ids))
    self.db.commit()
    log.info(f"{len(ids)} run{'s' if len(ids) > 1 else ''} sbatch refused: submission failed (they were failed)")

  def submit_group(self, s: Study, target, inst, build_id, ids, began):
    """Snapshot the build, write the job script, the task table and the inputs, submit (an array per resource shape).
    began: when these runs were taken to submit them (their submitted: another process may have taken others of them).
    build_id: {slot: build} for runs of several builds (a snapshot of each: {CODE.prefix}, {CODE.build}, {CODE.env}; the
    slot: the code, or CODE:VARIANT of a code with several builds there)."""
    rows = self.q(f"SELECT * FROM runs WHERE id IN ({','.join('?' * len(ids))}) AND submitted=? ORDER BY id", (*ids, began))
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
      rows = self.still_submitting(rows)  # (the snapshot takes a while: cancelled since, not this one's)
      if not rows:
        return
      step("writing the job scripts")
      shapes, resolved = defaultdict(list), []
      given = self.run_states(s) if any(row["assumed"] for row in rows) else {}
      for row in rows:
        if row["assumed"]:  # (a value added since it was queued, what it has of it given: the study's point with it)
          row = {**self.row_now(row, given.get(row["id"])), "own_points": row["points"]}
        run = {"id": row["id"], "target": target, "instance": inst, "rep": row["rep"], "build": build_id,
               "point": {"slug": row["slug"], "values": point_values(row), "subs": row_points(row)}}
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
      for (launcher, sbatch, req), items in sorted(shapes.items(), key=lambda x: min((not is_warm(row), row["rep"]) for row, _ in x[1])):  # (warm-up runs first)
        self.submit_runs(m, s, target, inst, build_id, launcher, list(sbatch), list(req), f"{snap_dir}/env.sh", items)
    except Exception as e:
      log.warning(f"study {s.name}: submitting {target} {inst}: {e}")
      # (not those of an array of which it is not known whether it went in: recover_submitting)
      left = self.still_submitting(rows)
      known = {r["id"] for r in self.q(f"SELECT id FROM runs WHERE array IS NULL AND id IN ({','.join('?' * len(left))})", [r["id"] for r in left])}
      self.fail_runs([r for r in left if r["id"] in known], f"submit: {e}")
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
