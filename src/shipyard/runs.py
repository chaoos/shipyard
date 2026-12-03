"""Running studies: their builds, snapshots, job arrays, the minimal monitoring of their jobs, outputs and results."""

from __future__ import annotations
import hashlib
import io
import json
import re
import shlex
import shutil
import tarfile
import threading
import time
from collections import defaultdict
from pathlib import Path

from .hub import EOF, NotFound, TIMESTAMPER, job_script as detached_script, job_state_sh
from .common import ACTIVE, BAD, MARK, log
from .config import text_of
from .names import base_of
from .params import param_values, split_instance, value_text
from .render import build_paths
from .studies import (ALWAYS_COLLECT, FAILED, FINAL, Study, extract_metrics, job_script, merge_run, results_csv,
                      run_dir_name, run_layers, shell_runner, study_files, task_file, write_if_changed)

UNDER_WAY = ("waiting", "submitting", "pending", "running")
SLURM_STATES = {"COMPLETED": "completed", "FAILED": "failed", "TIMEOUT": "timeout", "OUT_OF_MEMORY": "oom",
                "NODE_FAIL": "node_fail", "CANCELLED": "cancelled", "PREEMPTED": "preempted", "BOOT_FAIL": "failed",
                "DEADLINE": "timeout", "REVOKED": "cancelled"}
POLL_RUNNING, POLL_PENDING = 20, 90  # s between looks at a machine's jobs: some running, only pending ones
LOST_AFTER = 600  # s a submitted job may be in neither squeue nor sacct before it counts as lost


def sacct_time(t) -> float | None:
  try:
    return time.mktime(time.strptime(t, "%Y-%m-%dT%H:%M:%S"))
  except (TypeError, ValueError):
    return None


class Runs:
  """Yard: studies."""

  # the studies the configuration registers
  def studies(self) -> dict:
    """{name: Study, or {"error", "path"}} (read again when their files change)."""
    cfg = self.config()
    cache = getattr(self, "_studies", {})
    out, seen = {}, {}
    for f in study_files(cfg):
      hooks_mtime = max((p.stat().st_mtime for p in f.parent.glob("*.py")), default=0)
      key = (str(f), f.stat().st_mtime, hooks_mtime, id(cfg))
      s = cache.get(key)
      if s is None:
        try:
          s = Study(f, cfg)
        except (ValueError, OSError) as e:
          s = {"error": str(e), "path": str(f), "name": f.parent.name}
      seen[key] = s
      name = s.name if isinstance(s, Study) else s["name"]
      if name in out:
        other = out[name].path if isinstance(out[name], Study) else out[name]["path"]
        s = {"error": f"two studies are called {name}: {other} and {f}", "path": str(f), "name": name}
      out[name] = s
    self._studies = seen
    return out

  def study(self, name) -> Study:
    s = self.studies().get(name)
    if s is None:
      raise NotFound(f"No study {name!r} (studies: {', '.join(self.studies()) or 'none: studies = [globs] in the configuration'})")
    if not isinstance(s, Study):
      raise ValueError(s["error"])
    return s

  def pins(self, name) -> dict:
    rows = self.q("SELECT pins FROM studies WHERE name=?", (name,))
    return json.loads(rows[0]["pins"] or "{}") if rows else {}

  def pin_of(self, s: Study, variant, fresh=False) -> tuple[str | None, bool]:
    """(the commit the study's builds of variant use, whether pinned already); None: follows the variant."""
    if s.commit != "pin":
      return None, False
    pinned = self.pins(s.name).get(f"{s.code}:{variant}")
    if pinned:
      return pinned, True
    snap = self.snapshot(s.code, variant, fresh=fresh)
    if "error" in snap:
      raise ValueError(f"{s.code}:{variant}: {snap['error']}")
    return snap["sha"], False

  # plan
  def runs_of(self, s: Study, root_of=None) -> tuple[list[dict], list[str]]:
    """Every run of the study: [{variant, target, point, rep, instance, problem, res, node_hours}], problems."""
    points, problems = s.points()
    out = []
    cfg = self.config()
    for v in s.variants:
      try:
        commit, _ = self.pin_of(s, v)
      except ValueError as e:
        problems.append(str(e))
        commit = None
      for t in s.targets[v]:
        tvars = {k: text_of(x) for k, x in cfg.targets[t].get("vars", {}).items()}
        for p in points:
          problem, inst, res = p["problem"], None, {}
          if not problem:
            try:
              inst = s.instance(v, p["values"], commit)
              cfg.check_cell(s.code, t, inst)
              res = s.resources({**tvars, **p["values"]})
            except ValueError as e:
              problem = str(e)
          for rep in range(1, s.repeats + 1):
            out.append({"variant": v, "target": t, "point": p, "rep": rep, "instance": inst, "problem": problem,
                        "res": res, "node_hours": s.node_hours(res) if res else None})
    return out, problems

  def resolve_run(self, s: Study, run: dict, root: str, snap: dict | None) -> dict:
    """How a run runs: {run_dir, run_env, launch, sbatch (options of its array), requires_run_env, launcher,
    inputs {name: text}}. snap: the snapshot's paths (None: the build's own, for the plan)."""
    cfg = self.config()
    t, inst, p = run["target"], run["instance"], run["point"]
    r = self.render(s.code, t, inst, root)
    v = r["values"]
    study_dir = f"{root}/studies/{s.name}"
    run_dir = f"{study_dir}/runs/{run_dir_name(t)}/{p['slug']}/r{run['rep']}"
    values = {k: x for k, x in v.items() if k not in ("jobs",)}
    if snap:  # (what the job runs: the snapshot)
      values.update(snap)
    values.update({"study": s.name, "study_dir": study_dir, "target": t, "repeat": str(run["rep"]), "point": p["slug"],
                   "run_dir": run_dir, "instance": inst})
    for k in p["values"]:
      if k in values and k not in r["params"] and k not in param_values(r["params"]):
        raise ValueError(f"point value {k} has the name of a placeholder of shipyard's ({{{k}}}): rename the axis")
    values.update({k: value_text(x) for k, x in p["values"].items()})
    res = run["res"]
    values.update(nodes=str(res.get("nodes", 1)), ntasks=str(res.get("ntasks", 1)))
    layers = run_layers(cfg, s.code, t, inst, r["order"]) + [(f"{s.name}: run", s.data.get("run", {}))]
    merged = merge_run(layers)
    launcher = s.launcher or merged["launcher"] or "slurm"
    fill = lambda text, where: s.fill(text, values, where)  # noqa: E731
    run_env = [fill(line, "run env") for line in merged["env"]]
    srun = merged["srun"] if merged["srun"] is not None else ("srun" if launcher == "slurm" else "")
    launch = " ".join(x for x in (fill(srun, "srun"), fill(merged["rank_wrapper"], "rank_wrapper"),
                                  fill(s.command, "command")) if x.strip())
    sbatch = s.sbatch_lines(res) + [fill(o, "sbatch") for o in merged["sbatch"]]
    inputs = {}
    for name, tmpl in s.data.get("inputs", {}).items():
      if "/" in name and ".." in Path(name).parts or name.startswith("/"):
        raise ValueError(f"inputs: {name!r}: a path inside the run's directory")
      try:
        inputs[name] = fill((s.dir / tmpl).read_text(), f"inputs.{name}")
      except OSError as e:
        raise ValueError(f"inputs.{name}: {e}") from None
    return {"run_dir": run_dir, "run_env": run_env, "launch": launch, "sbatch": sbatch, "launcher": launcher,
            "requires_run_env": merged["requires_run_env"], "inputs": inputs, "env_sh": r["env_sh"]}

  def study_plan(self, name) -> dict:
    """What the study is, and what submitting it would do: its runs (with their state so far), the builds they need,
    node-hours per machine, problems. Submits nothing."""
    s = self.study(name)
    runs, problems = self.runs_of(s)
    rows = {(r["target"], r["pkey"], r["rep"]): r for r in self.q("SELECT * FROM runs WHERE study=?", (name,))}
    builds, memo, hours, checked = {}, {}, defaultdict(float), set()
    out_runs = []
    for run in runs:
      t, p = run["target"], run["point"]
      row = rows.get((t, p["key"], run["rep"]))
      if run["instance"] and (s.code, t, run["instance"]) not in builds:
        try:
          c = self.cell(s.code, t, run["instance"], memo)
          state = c["state"]
          if c.get("error"):
            problems.append(f"{s.code}@{t}:{run['instance']}: {c['error']}")
        except Exception as e:
          state = "error"
          problems.append(f"{s.code}@{t}:{run['instance']}: {e}")
        builds[(s.code, t, run["instance"])] = {"code": s.code, "target": t, "variant": run["instance"], "state": state,
                                                "runs": 0, "params": self.render_params(s, run["instance"])}
      if run["instance"]:
        builds[(s.code, t, run["instance"])]["runs"] += 1
      if run["node_hours"] and not run["problem"]:
        hours[base_of(t)] += run["node_hours"]
      if run["instance"] and not run["problem"] and (t, run["variant"]) not in checked:
        checked.add((t, run["variant"]))
        try:
          rr = self.resolve_run(s, run, self.root(self.machine(t), resolve=False) or self.machine(t).root_expr, None)
          text = "\n".join(rr["run_env"]) + "\n" + rr["env_sh"]
          for var in rr["requires_run_env"]:
            if not re.search(rf"(^|\s){re.escape(var)}=", text, re.M):
              problems.append(f"{t}: {var} is set by no run table (requires_run_env)")
        except ValueError as e:
          run["problem"] = str(e)
      out_runs.append({"target": t, "variant": run["variant"], "slug": p["slug"], "key": p["key"], "values": p["values"],
                       "rep": run["rep"], "instance": run["instance"], "problem": run["problem"],
                       "res": run["res"], "node_hours": run["node_hours"],
                       "run": self.run_brief(row) if row else None})
    for r in out_runs:
      if r["problem"] and f"{r['slug']}: {r['problem']}" not in problems:
        problems.append(f"{r['target']} {r['slug']}: {r['problem']}")
    pins = {}
    for v in s.variants:
      try:
        sha, pinned = self.pin_of(s, v)
        pins[v] = {"sha": sha, "pinned": pinned}
      except ValueError as e:
        pins[v] = {"error": str(e)}
    groups = {(r["target"], r["instance"], json.dumps(r["res"], sort_keys=True)) for r in out_runs if r["instance"] and not r["problem"]}
    return {"name": s.name, "path": str(s.path), "dir": str(s.dir), "description": s.description, "code": s.code,
            "variants": s.variants, "targets": s.targets, "commit": s.commit, "pins": pins, "repeats": s.repeats,
            "axes": {**s.axes, **s.zip}, "results": str(s.results), "launcher": s.launcher,
            "runs": out_runs, "builds": list(builds.values()), "node_hours": dict(hours), "arrays": len(groups),
            "problems": list(dict.fromkeys(problems)), "definition": s.path.read_text(),
            "metrics": [e["name"] for e in s.extract], "counts": self.counts(out_runs)}

  @staticmethod
  def counts(runs) -> dict:
    out = defaultdict(int)
    for r in runs:
      out[(r["run"] or {}).get("state") or ("problem" if r["problem"] else "new")] += 1
    return dict(out)

  def render_params(self, s: Study, inst) -> str:
    _, ps, commit = split_instance(inst or "")
    return ", ".join(f"{k}={v}" for k, v in (ps or {}).items()) + (f" @ {commit}" if commit else "")

  @staticmethod
  def run_brief(r) -> dict:
    return {k: r[k] for k in ("id", "state", "reason", "build", "array", "task", "job", "attempt", "queued", "submitted",
                              "started", "finished", "exit_code", "nodelist", "nnodes", "elapsed", "node_hours", "est_start",
                              "error", "run_dir")} | {"metrics": json.loads(r["metrics"] or "{}"),
                                                     "problems": json.loads(r["problems"] or "[]")}

  def study_list(self) -> list[dict]:
    out = []
    for name, s in self.studies().items():
      if not isinstance(s, Study):
        out.append({"name": name, "path": s["path"], "error": s["error"]})
        continue
      counts = defaultdict(int)
      for r in self.q("SELECT state FROM runs WHERE study=?", (name,)):
        counts[r["state"]] += 1
      out.append({"name": name, "path": str(s.path), "description": s.description, "code": s.code, "error": None,
                  "counts": dict(counts), "targets": sorted({t for ts in s.targets.values() for t in ts}),
                  "node_hours": sum(r["node_hours"] or 0 for r in self.q("SELECT node_hours FROM runs WHERE study=?", (name,)))})
    return out

  # submit
  def submit_study(self, name, mode="both", repin=False, only=None) -> dict:
    """Submit the runs that were never submitted (missing), those that failed (failed), or both. Their builds are
    requested (the parameter builds, with the codes they need) and each group goes in once its build is done.
    only: [slugs] (default: all points)."""
    s = self.study(name)
    with self.lock:
      if s.commit == "pin":
        pins = self.pins(name)
        for v in s.variants:
          if repin or not pins.get(f"{s.code}:{v}"):
            snap = self.snapshot(s.code, v, fresh=True)
            if "error" in snap:
              raise ValueError(f"{s.code}:{v}: {snap['error']}")
            pins[f"{s.code}:{v}"] = snap["sha"]
        self.x("INSERT INTO studies (name, path, pins, created) VALUES (?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
               "path=excluded.path, pins=excluded.pins", (name, str(s.path), json.dumps(pins), time.time()))
      else:
        self.x("INSERT INTO studies (name, path, pins, created) VALUES (?, ?, '{}', ?) ON CONFLICT(name) DO UPDATE SET "
               "path=excluded.path", (name, str(s.path), time.time()))
      runs, problems = self.runs_of(s)
      rows = {(r["target"], r["pkey"], r["rep"]): r for r in self.q("SELECT * FROM runs WHERE study=?", (name,))}
      chosen, skipped, want = [], 0, set()
      for run in runs:
        if only and run["point"]["slug"] not in only:
          continue
        row = rows.get((run["target"], run["point"]["key"], run["rep"]))
        state = row["state"] if row else None
        if run["problem"]:
          skipped += 1
          continue
        if (mode in ("both", "missing") and state is None) or (mode in ("both", "failed") and state in FAILED):
          chosen.append(run)
      now = time.time()
      for run in chosen:
        p = run["point"]
        self.x("INSERT INTO runs (study, target, pkey, rep, slug, point, variant, state, attempt, queued) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, 'waiting', 1, ?) ON CONFLICT(study, target, pkey, rep) DO UPDATE SET "
               "slug=excluded.slug, point=excluded.point, variant=excluded.variant, state='waiting', attempt=attempt+1, "
               "queued=excluded.queued, build=NULL, array=NULL, task=NULL, job=NULL, submitted=NULL, started=NULL, "
               "finished=NULL, exit_code=NULL, nodelist=NULL, nnodes=NULL, elapsed=NULL, node_hours=NULL, est_start=NULL, "
               "reason=NULL, metrics=NULL, problems=NULL, error=NULL",
               (name, run["target"], p["key"], run["rep"], p["slug"], json.dumps(p["values"]), run["instance"], now))
        want.add((s.code, run["target"], run["instance"]))
      memo, requested = {}, []
      for key in sorted(want):
        c = self.cell(*key, memo)
        if c["state"] not in ("up to date", "running", "starting", "queued"):
          requested.append(key)
      ids = self.request(requested) if requested else []
    self.wake.set()
    return {"runs": len(chosen), "skipped": skipped, "builds": ids, "problems": problems}

  def advance_studies(self):
    """(scheduler) Runs waiting for their build: once it is done, snapshot it and submit their arrays; if it
    failed, they fail."""
    waiting = self.q("SELECT * FROM runs WHERE state='waiting' ORDER BY id")
    groups = defaultdict(list)
    for r in waiting:
      groups[(r["study"], r["target"], r["variant"])].append(r)
    if not groups:
      return
    studies = self.studies()
    for (name, target, inst), rs in groups.items():
      s = studies.get(name)
      if not isinstance(s, Study):
        self.fail_runs(rs, f"study {name}: " + (s["error"] if s else "no longer in the configuration"))
        continue
      key = (s.code, target, inst)
      if self.last(*key, ACTIVE, kind=None):
        continue
      out = self.output(*key)
      last = self.last(*key, kind=None)
      if last and last["state"] in BAD and (not out or last["id"] > out["id"]):
        self.fail_runs(rs, f"build {last['id']} of {s.code}@{target}:{inst} {last['state']}: {last['error'] or ''}".rstrip(": "))
        continue
      if not out:
        self.request([key])  # (e.g. it was never requested: shipyard restarted in between)
        continue
      ids = [r["id"] for r in rs]
      if self.x(f"UPDATE runs SET state='submitting', build=? WHERE state='waiting' AND id IN ({','.join('?' * len(ids))})",
                (out["id"], *ids))[1]:
        t = threading.Thread(target=self.submit_group, args=(s, target, inst, out["id"], ids), daemon=True)
        self.starting = [x for x in self.starting if x.is_alive()] + [t]
        t.start()

  def fail_runs(self, rs, error):
    for r in rs:
      self.x("UPDATE runs SET state='failed', error=?, finished=? WHERE id=? AND state IN ('waiting', 'submitting')",
             (error, time.time(), r["id"]))

  def submit_group(self, s: Study, target, inst, build_id, ids):
    """Snapshot the build, write the job script, the task table and the inputs, submit (an array per resource shape)."""
    rows = self.q(f"SELECT * FROM runs WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids)
    try:
      m = self.machine(target)
      root = self.root(m)
      snap_dir, snap = self.snapshot_build(m, root, build_id)
      snap = {k: v for k, v in snap.items() if k != "_replace"}
      shapes = defaultdict(list)
      for row in rows:
        run = {"target": target, "instance": inst, "rep": row["rep"],
               "point": {"slug": row["slug"], "values": json.loads(row["point"])}}
        run["res"] = s.resources({**{k: text_of(x) for k, x in self.config().targets[target].get("vars", {}).items()},
                                  **run["point"]["values"]})
        rr = self.resolve_run(s, run, root, snap)
        rr["env_sh"] = f"{snap_dir}/env.sh"
        shapes[(rr["launcher"], tuple(rr["sbatch"]), tuple(rr["requires_run_env"]))].append((row, rr))
      for (launcher, sbatch, req), items in shapes.items():
        self.submit_array(m, s, target, inst, build_id, launcher, list(sbatch), list(req), f"{snap_dir}/env.sh", items)
    except Exception as e:
      log.warning(f"study {s.name}: submitting {target} {inst}: {e}")
      self.fail_runs(rows, f"submit: {e}")
    finally:
      self.wake.set()

  def submit_array(self, m, s: Study, target, inst, build_id, launcher, sbatch, req, env_sh, items):
    q = shlex.quote
    aid = self.x("INSERT INTO arrays (study, target, variant, build, launcher, submitted) VALUES (?, ?, ?, ?, ?, ?)",
                 (s.name, target, inst, build_id, launcher, time.time()))[0]
    root = self.root(m)
    jobdir = f"{root}/studies/{s.name}/jobs/a{aid}"
    a = {"id": aid, "jobdir": jobdir, "ntasks": len(items), "target": target, "sbatch": sbatch, "env_sh": env_sh,
         "requires_run_env": req, "launcher": launcher}
    script = job_script(s, a)
    w = [f"set -e\nd={q(jobdir)}\nrm -rf \"$d\"; mkdir -p \"$d/tasks\"",
         f"cat > \"$d/job.sh\" <<'{EOF}'\n{script}\n{EOF}"]
    for i, (row, rr) in enumerate(items):
      w.append(f"cat > \"$d/tasks/{i}.sh\" <<'{EOF}'\n{task_file(rr)}{EOF}")
      rd = q(rr["run_dir"])
      w.append(f"mkdir -p {rd}; rm -f {rd}/shipyard.exit {rd}/shipyard.started {rd}/shipyard.cancel")
      for name, text in rr["inputs"].items():
        w.append(f"mkdir -p \"$(dirname {rd}/{q(name)})\"; cat > {rd}/{q(name)} <<'{EOF}'\n{text}{'' if text.endswith(chr(10)) else chr(10)}{EOF}")
    if launcher == "slurm":
      w.append('cd "$d" && sbatch --parsable job.sh')
    else:  # (the shell launcher: the tasks one after another, detached, with a heartbeat)
      w.append(f"""mkdir -p "$d/runner"
cat > "$d/runner/cmd.sh" <<'{EOF}'
{shell_runner(jobdir, len(items))}{EOF}
cat > "$d/runner/ts.py" <<'{EOF}'
{TIMESTAMPER}{EOF}
cat > "$d/runner/job.sh" <<'{EOF}'
{detached_script("")}{EOF}
cd "$d/runner" && touch heartbeat && setsid nohup bash job.sh shipyard_study_{aid}. </dev/null >/dev/null 2>&1 &
echo "shell$!" """)
    out = m.sh("\n".join(w) + "\n", timeout=300).decode("utf-8", "replace").strip().splitlines()
    job = (out[-1] if out else "").split(";")[0].strip()
    if launcher == "slurm" and not job.isdigit():
      raise RuntimeError(f"sbatch said: {' '.join(out)[-300:] or 'nothing'}")
    self.x("UPDATE arrays SET job=?, jobdir=?, script=? WHERE id=?", (job, jobdir, script, aid))
    for i, (row, rr) in enumerate(items):
      self.x("UPDATE runs SET state='pending', array=?, task=?, job=?, run_dir=?, run_env=?, submitted=? WHERE id=?",
             (aid, i, f"{job}_{i}" if launcher == "slurm" else job, rr["run_dir"],
              json.dumps({"env": rr["run_env"], "launch": rr["launch"], "sbatch": rr["sbatch"]}), time.time(), row["id"]))
    self._run_poll_at = {**getattr(self, "_run_poll_at", {}), m.name: 0}  # (look soon)
    log.info(f"study {s.name}: array {aid} ({len(items)} runs on {target}) submitted: {job}")

  # snapshots of builds (§5.3): what a job runs, immutable
  def snapshot_build(self, m, root, build_id, done=None) -> tuple[str, dict]:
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
      ddir, dvals = self.snapshot_build(m, root, did, done)
      db = self.one("SELECT * FROM builds WHERE id=?", (did,))
      for k, path in build_paths(root, db["machine"], db["code"], db["variant"]).items():
        if k in ("prefix", "build"):
          replace[path] = dvals[k]
      values.update({f"{d}.prefix": dvals["prefix"], f"{d}.build": dvals["build"]})
      values.update({k: x for k, x in dvals.items() if "." in k})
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
                "branch": b["branch"], "dirty": bool(b["dirty"]), "params": split_instance(b["variant"])[1],
                "fingerprint": hashlib.sha1((b["fingerprint"] or "").encode()).hexdigest()[:12],
                "deps": deps, "created": time.time(), "prefix_of": paths["prefix"]}
    q = shlex.quote
    copy_build = "" if installed else f'[ -d {q(paths["build"])} ] && cp -a --reflink=auto {q(paths["build"])} "$s.tmp/build"\n'
    m.sh(f"""set -e
s={q(s)}
if [ ! -e "$s/manifest.json" ]; then
  rm -rf "$s.tmp"; mkdir -p "$s.tmp"
  if [ -d {q(paths["prefix"])} ]; then cp -a --reflink=auto {q(paths["prefix"])} "$s.tmp/prefix"; else mkdir "$s.tmp/prefix"; fi
  {copy_build}cat > "$s.tmp/env.sh" <<'{EOF}'
{env_sh}{EOF}
  cat > "$s.tmp/manifest.json" <<'{EOF}'
{json.dumps(manifest, indent=1)}
{EOF}
  rm -rf "$s"; mv "$s.tmp" "$s"
fi
""", timeout=3600)
    values.update({"prefix": f"{s}/prefix", "build": f"{s}/build" if not installed else paths["build"],
                   "_replace": replace})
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
    parts = []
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
        sa[f[0]] = {"state": f[1].split()[0] if f[1] else "", "exit": f[2], "start": sacct_time(f[3]), "end": sacct_time(f[4]),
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
          upd = {"state": a, "exit_code": e["exit"], "started": e["start"] or started, "finished": e["end"] or now,
                 "elapsed": e["elapsed"], "nodelist": e["nodes"], "nnodes": e["nnodes"],
                 "node_hours": (e["nnodes"] or 0) * (e["elapsed"] or 0) / 3600}
        elif mk["exit"] != "":
          a = "completed" if mk["exit"] == "0" else "cancelled" if mk["exit"] == "cancelled" else "failed"
          end = mk.get("ended") or now
          upd = {"state": a, "exit_code": mk["exit"], "finished": end, "started": started,
                 "elapsed": end - started if started else None}
        elif now - (r["submitted"] or now) > LOST_AFTER:
          upd = {"state": "lost", "error": "in neither squeue nor sacct", "finished": now}
      else:
        ru = runner.get(r["array"], {"state": "lost", "cancel": False})
        nn = int(r["nnodes"] or 1)
        if mk["exit"] != "":
          a = "completed" if mk["exit"] == "0" else "cancelled" if mk["exit"] == "cancelled" else "failed"
          end = mk.get("ended") or now
          upd = {"state": a, "exit_code": mk["exit"], "finished": end, "started": started, "nodelist": host, "nnodes": nn,
                 "elapsed": end - started if started else None, "node_hours": nn * (end - started) / 3600 if started else None}
        elif ru["state"] == "running":
          upd = ({"state": "running", "started": started, "nodelist": host, "nnodes": nn} if started
                 else {"state": "pending", "reason": "earlier runs of the array first"})
        else:
          gone = "cancelled" if ru["cancel"] or mk["cancel"] else "lost"
          upd = {"state": gone, "finished": now, "started": started,
                 "error": None if gone == "cancelled" else "the shell launcher ended without running it to the end"}
      if upd and any(r.get(k) != v for k, v in upd.items()):
        self.x(f"UPDATE runs SET {', '.join(f'{k}=?' for k in upd)} WHERE id=?", (*upd.values(), r["id"]))
        if upd["state"] in FINAL:
          self.run_finished(m, r["id"])

  def run_finished(self, m, run_id):
    """A run ended: copy its outputs back (collect), extract its metrics, write the study's results table."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    try:
      s = self.study(r["study"])
    except (ValueError, NotFound) as e:
      self.x("UPDATE runs SET problems=? WHERE id=?", (json.dumps([str(e)]), run_id))
      return
    problems, metrics = [], {}
    try:
      local = self.collect_run(m, s, r)
      metrics, problems = extract_metrics(s, local, json.loads(r["point"]))
    except Exception as e:
      problems.append(f"collect: {e}")
    self.x("UPDATE runs SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), run_id))
    self.write_results(s)

  def local_run_dir(self, s: Study, r) -> Path:
    return s.dir / "runs" / run_dir_name(r["target"]) / r["slug"] / f"r{r['rep']}"

  def collect_run(self, m, s: Study, r) -> Path:
    """The run's files (stdout, stderr, what collect names) into <study dir>/runs/TARGET/POINT/rN/."""
    pats = " ".join(ALWAYS_COLLECT + s.collect)
    data = m.sh(f"cd {shlex.quote(r['run_dir'])} 2>/dev/null || exit 0\nshopt -s nullglob globstar\nf=()\n"
                f"for p in {pats}; do f+=($p); done\n[ ${{#f[@]}} -gt 0 ] && tar cf - \"${{f[@]}}\" 2>/dev/null\ntrue\n",
                timeout=1800)
    local = self.local_run_dir(s, r)
    if local.exists():
      shutil.rmtree(local)
    local.mkdir(parents=True)
    if data:
      with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(local, filter="data")
    return local

  def write_results(self, s: Study) -> bool:
    rows = self.q(f"SELECT * FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))}) ORDER BY target, slug, rep",
                  (s.name, *FINAL))
    builds = {}
    out = []
    for r in rows:
      b = builds.get(r["build"])
      if r["build"] and b is None:
        b = builds[r["build"]] = (self.q("SELECT * FROM builds WHERE id=?", (r["build"],)) or [{}])[0]
      b = b or {}
      _, ps, _ = split_instance(r["variant"] or "")
      out.append({"target": r["target"], "values": json.loads(r["point"] or "{}"), "rep": r["rep"], "state": r["state"],
                  "build": r["build"], "commit": b.get("sha"), "params": " ".join(f"{k}={v}" for k, v in (ps or {}).items()),
                  "fingerprint": hashlib.sha1(b["fingerprint"].encode()).hexdigest()[:12] if b.get("fingerprint") else None,
                  "job": r["job"], "nnodes": r["nnodes"], "elapsed": r["elapsed"], "node_hours": r["node_hours"],
                  "metrics": json.loads(r["metrics"] or "{}")})
    return write_if_changed(s.results, results_csv(s, out))

  # actions
  def cancel_study(self, name, slugs=None) -> int:
    """Cancel the study's runs that are under way (only those of the points slugs): waiting ones at once, submitted
    ones with scancel (Slurm) or by the shell launcher (not started: skipped; the running one: the whole array)."""
    rows = self.q("SELECT runs.*, arrays.launcher, arrays.jobdir FROM runs LEFT JOIN arrays ON arrays.id = runs.array "
                  f"WHERE runs.study=? AND runs.state IN ({','.join('?' * len(UNDER_WAY))})", (name, *UNDER_WAY))
    rows = [r for r in rows if not slugs or r["slug"] in slugs]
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
      if slurm:
        cmds.append(f"scancel {' '.join(q(j) for j in slurm)}")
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

  def run_log(self, run_id, nbytes=20000) -> dict:
    """The end of a run's stdout and stderr: from its machine while it runs, else what was collected."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    out = {"state": r["state"], "stdout": "", "stderr": ""}
    if r["state"] in FINAL:
      try:
        local = self.local_run_dir(self.study(r["study"]), r)
        for k in ("stdout", "stderr"):
          f = local / k
          if f.exists():
            data = f.read_bytes()
            out[k] = data[-nbytes:].decode("utf-8", "replace")
        if out["stdout"] or out["stderr"]:
          return out
      except (ValueError, NotFound):
        pass
    if not r["run_dir"]:
      return out
    d = shlex.quote(r["run_dir"])
    text = self.machine(r["target"]).sh(f'tail -c {int(nbytes)} {d}/stdout 2>/dev/null; echo "{MARK}"; '
                                        f'tail -c {int(nbytes)} {d}/stderr 2>/dev/null; true', timeout=60).decode("utf-8", "replace")
    out["stdout"], _, out["stderr"] = text.partition(MARK + "\n")
    return out

  def study_runs(self, name) -> list[dict]:
    return [dict(self.run_brief(r), target=r["target"], slug=r["slug"], rep=r["rep"], variant=r["variant"],
                 values=json.loads(r["point"] or "{}"))
            for r in self.q("SELECT * FROM runs WHERE study=? ORDER BY target, slug, rep", (name,))]

  def instances(self, code, machine, variant) -> list[dict]:
    """The parameter builds of a variant on a target (for its cell): parameters, commit, last build, studies, last use."""
    rows = self.q("SELECT variant, MAX(id) AS last FROM builds WHERE code=? AND machine=? AND substr(variant, 1, ?)=? "
                  "GROUP BY variant ORDER BY last DESC", (code, machine, len(variant) + 1, variant + "["))
    out = []
    for r in rows:
      _, ps, commit = split_instance(r["variant"])
      b = self.one("SELECT * FROM builds WHERE id=?", (r["last"],))
      if b["state"] == "pruned":  # (its directories are gone)
        continue
      used = self.q("SELECT study, MAX(COALESCE(submitted, queued)) AS at FROM runs WHERE variant=? AND target=? GROUP BY study",
                    (r["variant"], machine))
      out.append({"variant": r["variant"], "params": ps, "commit": commit, "build": b["id"], "state": b["state"],
                  "finished": b["finished"], "studies": [u["study"] for u in used],
                  "last_used": max([u["at"] or 0 for u in used] + [b["queued"] or 0])})
    return out

  def stale_instances(self, name, days) -> set[str]:
    """(prune) The parameter builds on machine name no study has used for days (their directories may go)."""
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

