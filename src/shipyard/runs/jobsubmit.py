"""Submitting a Run (../../docs/plan/40-data-points.md §3): its plan written down as jobs and attempts (waiting), the
builds they need asked for; once a job's builds are done (and the job it waits for went in), the builds are snapshotted,
each attempt resolved (its directory, step.sh, shipyard.env.sh), the job script written and submitted: a first job alone,
an array of repeats as one sbatch (afterany the job it waits for). Refused by sbatch: its attempts failed (submission
failed). A submission cut off (shipyard stopped): its job found again on the machine (jobdir/job), else claimed and
submitted anew. Machines without Slurm: the same script, a detached runner per job, one after another (the machine's
slots), an array after the job it waits for (its shipyard.done)."""

from __future__ import annotations
import json
import re
import shlex
import subprocess
import threading
import time
from collections import defaultdict
from pathlib import PurePosixPath

from ..hub import EOF, TIMESTAMPER, Disconnected, NoAnswer, job_script as detached_script
from ..common import ACTIVE, BAD, log
from ..names import base_of
from ..studies import OWNER_FILE, SUBMIT_FAILED, FINAL, Study, run_dir_name
from .helpers import cells_of, refused
from .jobscript import DONE_FILE, STEP_SCRIPT, attempt_files, job_text, step_label
from .pack import hms, step_study, step_limit
from .repeats import own_key, point_key
from .steptimes import time_seconds

JOB_LINE = r"(shell)?[0-9]+(;.*)?"
AS_SAID = {"collect": "Run…", "rerun": "Rerun…", "more": "N more…"}  # (what a Run was asked as: its event says it)
JOB_FINAL = (*FINAL, SUBMIT_FAILED, "cancelled", "completed", "failed")


def runner_text(jobdir: str, ntasks: int | None, slots: str, parallel: int, after_dir: str | None) -> str:
  """The shell launcher's runner of a job: after the job it waits for ended (its shipyard.done), each task once it has
  one of the machine's slots (shared with the runs of before: no more at once than the machine runs)."""
  q = shlex.quote
  wait = (f"while [ ! -e {q(after_dir)}/{DONE_FILE} ]; do [ -e {q(jobdir)}/job.sh ] || exit 1; sleep 2; done\n" if after_dir else "")
  take = (f"  if command -v flock >/dev/null 2>&1; then\n"
          f"    while :; do [ -e {q(jobdir)}/job.sh ] || exit 1; mkdir -p {q(slots)}; for s in $(seq 1 {parallel}); do exec 9>{q(slots)}/slot$s; flock -n 9 && break 2; exec 9>&-; done; sleep 2; done\n"
          f"  fi\n")
  if ntasks:
    return wait + f"for i in $(seq 0 {ntasks - 1}); do\n{take}  SHIPYARD_TASK=$i bash {q(jobdir)}/job.sh\n  exec 9>&-\ndone\nexit 0\n"
  return wait + f"for i in 0; do\n{take}  bash {q(jobdir)}/job.sh\n  exec 9>&-\ndone\nexit 0\n"


def attempt_dir(root: str, study: str, target: str, slug: str, aid) -> str:
  """An attempt's directory on the machine (as resolve_run names it)."""
  return f"{root}/studies/{study}/runs/{run_dir_name(target)}/{slug}/{aid}"


class JobSubmitting:
  """Yard: submitting a Run's jobs."""

  def collect_study(self, name, note=None, only_next=False, repin=False, as_="collect", **sel) -> dict:
    """Run…: the plan of the repeats chosen (collect_plan's selection) written down as a Run (a batch, kind collect),
    its jobs and attempts, waiting for their builds (asked for). {batch (None: nothing to run), attempts, jobs,
    builds: ids asked for, left, problems, plan}."""
    s = self.study(name)
    if not s.data_points:
      raise ValueError(f"{name}: a study of runs: Run… and Try… submit it (shipyard study submit, try), or convert it first (shipyard study convert {name})")
    if s.script_problem or s.when_gone:
      raise ValueError(s.script_problem or s.when_problems()[0])
    with self.lock:
      self.pin_study(s, repin)
      plan = self.collect_plan(name, only_next=only_next, **sel)
      if not plan["repeats"] + plan["warmups"]:
        return {"batch": None, "attempts": 0, "jobs": 0, "builds": [], "left": plan["left"], "problems": plan["problems"], "plan": plan}
      now, ids, jobs, cells = time.time(), [], [], set()
      settings = self.history_current_id("studies", s.name)
      try:
        bid = self.db.execute("INSERT INTO batches (study, kind, created, note) VALUES (?, 'collect', ?, ?)", (s.name, now, note)).lastrowid
        for sh in plan["shapes"]:
          wait_job = sh["after"] if (sh["after"] or 0) > 0 else None  # (the job of the warm-ups its data points wait for)
          for ch in sh["chunks"]:
            warm_of, first = {}, None
            if ch["first"]:
              first = self.add_job(s.name, bid, sh, "warm" if ch["warm"] else "first", None, hms(ch["first"]["limit"]) if ch["first"]["limit"] else None, now)
              jobs.append(first)
              for i, x in enumerate(ch["first"]["steps"]):
                aid = self.add_attempt(s, x, first, i, warm_of.get(x["key"]), settings)
                ids.append(aid)
                if x["warm"]:
                  warm_of[x["key"]] = aid
                cells.update(cells_of(x["point"]["code"], x["target"], x["point"]["instance"]))
            if ch["array"]:
              arr = None
              for k, tk in enumerate(ch["array"]["tasks"]):
                jid = self.add_job(s.name, bid, sh, "repeat", first if ch["warm"] else wait_job, hms(ch["array"]["limit"]) if ch["array"]["limit"] else None, now, arr, k)
                arr = arr or jid
                jobs.append(jid)
                for i, x in enumerate(tk):
                  ids.append(self.add_attempt(s, x, jid, i, warm_of.get(x["key"]) or x.get("wait"), settings))
                  cells.update(cells_of(x["point"]["code"], x["target"], x["point"]["instance"]))
        self.db.commit()
      except BaseException:
        self.db.rollback()
        raise
      memo, todo = {}, []
      for key in sorted(cells):
        try:
          if self.cell(*key, memo)["state"] not in ("up to date", "running", "starting", "queued"):
            todo.append(key)
        except Exception as e:
          plan["problems"].append(f"{key[0]}@{key[1]}:{key[2]}: {e}")
      with self.quiet():
        builds = self.request(todo) if todo else []
    machines = sorted({base_of(sh["target"]) for sh in plan["shapes"]})
    n = len(ids)
    head = (f"{AS_SAID.get(as_, 'Run…')} → #{bid}: {n} repeat{'s' if n != 1 else ''} of {plan['points']} data point{'s' if plan['points'] != 1 else ''}"
            + (f" on {self.title_of('machines', machines[0])}" if len(machines) == 1 else f" on {len(machines)} machines")
            + f", {len(jobs)} job{'s' if len(jobs) != 1 else ''}" + (f": {note}" if note else ""))
    self.event("collect", "study", s.name, head, {"batch": bid, **({"builds": sorted(set(builds))} if builds else {})},
               {"attempts": n, "jobs": len(jobs), **({"left": plan["left"]} if plan["left"] else {}), **({"as": as_} if as_ != "collect" else {})},
               of=[*{("machine", m): 1 for m in machines}, *{("code", c): 1 for c, _, _ in cells}])
    self.wake.set()
    return {"batch": bid, "attempts": n, "jobs": len(jobs), "builds": builds, "left": plan["left"], "problems": plan["problems"], "plan": plan}

  def add_job(self, study, bid, sh, kind, after, limit, now, array=None, task=None) -> int:
    jid = self.db.execute("INSERT INTO jobs (study, target, batch, kind, shape, after, array, task, state, time_limit, queued) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?)",
                          (study, sh["target"], bid, kind, json.dumps(sh["sbatch"]), after, array, task, limit, now)).lastrowid
    if task == 0 and array is None:
      self.db.execute("UPDATE jobs SET array=? WHERE id=?", (jid, jid))
    return jid

  def add_attempt(self, s: Study, x, job, seq, after, settings) -> int:
    p = x["point"]
    return self.db.execute(
      "INSERT INTO attempts (study, target, pkey, slug, point, rep, warm, job, seq, after, replaces, variant, state, settings, limit_s) "
      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?)",
      (s.name, x["target"], x["key"], p["slug"], json.dumps({**p["values"], **({"code": p["code"]} if s.multi else {})}), x["rep"],
       int(bool(x["warm"])), job, seq, after, x.get("replaces"), p["instance"], settings,
       time_seconds(step_limit(s.step_for(p["step"], x["target"]), bool(x["warm"]))))).lastrowid

  def fail_attempts(self, rows, error, jobs=()) -> None:
    """Attempts that did not go in: failed; refused by sbatch: submission failed. jobs: theirs, likewise."""
    st, now = SUBMIT_FAILED if refused(error) else "failed", time.time()
    for r in rows:
      self.x("UPDATE attempts SET state=?, error=?, finished=? WHERE id=? AND state IN ('waiting', 'submitting')", (st, error, now, r["id"]))
    for j in jobs:
      self.x("UPDATE jobs SET state=?, error=?, finished=?, job=COALESCE(job, '') WHERE id=? AND state IN ('waiting', 'submitting')", (st, error, now, j))

  def attempts_step(self, ids, text) -> None:
    if ids:
      self.x(f"UPDATE attempts SET reason=? WHERE state='submitting' AND id IN ({','.join('?' * len(ids))})", (text, *ids))

  @property
  def submitting_jobs(self) -> set:
    return self.__dict__.setdefault("_submitting_jobs", set())

  def advance_collects(self):
    """(scheduler) The jobs of Runs waiting: once their builds are done (and the job they wait for went in), submitted
    (an array's tasks together); one whose build failed: its attempts fail. Those of a submission cut off: found again."""
    self.submitting_ids  # noqa: B018 (when this process began: cut_off)
    self.recover_jobs()
    units = defaultdict(list)
    for j in self.q("SELECT * FROM jobs WHERE state='waiting' ORDER BY id"):
      units[j["array"] or j["id"]].append(j)
    if not units:
      return
    studies = self.studies()
    for uid, js in units.items():
      jids = [j["id"] for j in js]
      qs = ",".join("?" * len(jids))
      atts = self.q(f"SELECT * FROM attempts WHERE job IN ({qs}) AND state='waiting' ORDER BY job, seq", jids)
      if not atts:  # (all cancelled meanwhile)
        self.x(f"UPDATE jobs SET state='cancelled', finished=?, job=COALESCE(job, '') WHERE state='waiting' AND id IN ({qs})", (time.time(), *jids))
        continue
      s = studies.get(js[0]["study"])
      if not isinstance(s, Study) or not s.data_points:
        self.fail_attempts(atts, f"study {js[0]['study']}: " + (s["error"] if isinstance(s, dict) else "no longer a study of data points" if s else "no longer in the configuration"), jids)
        continue
      if js[0]["after"]:
        a = self.one("SELECT id, state FROM jobs WHERE id=?", (js[0]["after"],))
        if a and a["state"] in ("waiting", "submitting"):
          self.x(f"UPDATE attempts SET reason=? WHERE job IN ({qs}) AND state='waiting' AND reason IS NOT ?", (f"after job j{a['id']}", *jids, f"after job j{a['id']}"))
          continue
      outs, bad, busy = {}, {}, False
      for a in atts:
        code = json.loads(a["point"] or "{}").get("code") or s.code
        for k in cells_of(code, a["target"], a["variant"]):
          if k in outs or k in bad:
            continue
          if self.last(*k, ACTIVE, kind=None):
            busy = True
            continue
          out, last = self.output(*k), self.last(*k, kind=None)
          if last and last["state"] in BAD and (not out or last["id"] > out["id"]):
            bad[k] = f"build {last['id']} of {k[0]}@{k[1]}:{k[2]} {last['state']}: {last['error'] or ''}".rstrip(": ")
          elif out:
            outs[k] = out["id"]
          else:
            with self.quiet():
              self.request([k])
            busy = True
      gone = [a for a in atts if any(k in bad for k in cells_of(json.loads(a["point"] or "{}").get("code") or s.code, a["target"], a["variant"]))]
      for a in gone:
        self.fail_attempts([a], next(bad[k] for k in cells_of(json.loads(a["point"] or "{}").get("code") or s.code, a["target"], a["variant"]) if k in bad))
      if busy or len(gone) == len(atts):
        continue
      began, out_ids = time.time(), {a["id"] for a in gone}
      self.submitting_jobs.update(jids)
      for a in atts:
        if a["id"] in out_ids:
          continue
        code = json.loads(a["point"] or "{}").get("code") or s.code
        self.x("UPDATE attempts SET state='submitting', reason='preparing', build=? WHERE id=? AND state='waiting'",
               (outs[cells_of(code, a["target"], a["variant"])[0]], a["id"]))
      if self.x(f"UPDATE jobs SET state='submitting', submitted=? WHERE state='waiting' AND id IN ({qs})", (began, *jids))[1]:
        t = threading.Thread(target=self.submit_unit, args=(s, uid, jids, began), daemon=True)
        self.starting = [x for x in self.starting if x.is_alive()] + [t]
        t.start()
      else:
        self.submitting_jobs.difference_update(jids)

  def submit_unit(self, s: Study, uid, jids, began):
    """A job (or an array's tasks: one sbatch) of a Run: snapshots, its attempts resolved, their directories and the
    job script written, submitted."""
    qs = ",".join("?" * len(jids))
    js = self.q(f"SELECT * FROM jobs WHERE id IN ({qs}) AND submitted=? ORDER BY COALESCE(task, 0), id", (*jids, began))
    atts = self.q(f"SELECT * FROM attempts WHERE job IN ({qs}) AND state='submitting' ORDER BY job, seq", jids)
    ids = [a["id"] for a in atts]
    try:
      if not js:
        return
      target = js[0]["target"]
      self.attempts_step(ids, f"connecting to {base_of(target)}")
      m = self.machine(target)
      m.first = True
      root = self.root(m)
      snaps = {}
      for b in sorted({a["build"] for a in atts}):
        d, sn = self.snapshot_build(m, root, b, step=lambda text: self.attempts_step(ids, text))
        snaps[b] = (d, {k: v for k, v in sn.items() if k != "_replace"}, sn.get("_replace") or {})
      self.attempts_step(ids, "writing the job script")
      pts = {(p["target"], p["key"]): p for p in self.data_points(s)[0]}
      resolved, dirs = [], {}
      for a in atts:
        p = pts.get((a["target"], own_key(a))) or pts.get((a["target"], a["pkey"]))  # (with what it was taken to have had of a value added since)
        if not p or p["problem"]:
          self.fail_attempts([a], "no longer a data point of the study" if not p else p["problem"])
          continue
        d, sn, _ = snaps[a["build"]]
        try:
          rr = self.resolve_point(s, p, root, sn, a["id"], a["rep"], a["build"], warm=bool(a["warm"]))
        except ValueError as e:
          self.fail_attempts([a], str(e))
          continue
        rr["env_sh"] = f"{d}/env.sh"
        resolved.append((a, p, rr))
        dirs[a["id"]] = rr["run_dir"]
      groups = defaultdict(list)
      for a, p, rr in resolved:
        groups[(a["build"], p["step"], p["code"])].append((a, p, rr))
      for (b, _, _), items in groups.items():
        try:
          ss, look = step_study(s, items[0][1]), [(a, rr) for a, _, rr in items]
          missing, broken = self.missing_programs(m, ss, b, look, snaps[b][2])
          if broken:  # (in the build, not in its snapshot: one cut short; made again, looked at again)
            log.warning(f"study {s.name}: snapshot{'s' if len(broken) > 1 else ''} {', '.join(broken)} incomplete (a program of the build not in it): made again")
            for d in broken:
              bid = int(PurePosixPath(d).name[1:])
              self.snapshot_build(m, root, bid, anew={bid}, step=lambda text: self.attempts_step(ids, text))
            missing, _ = self.missing_programs(m, ss, b, look, snaps[b][2])
        except Exception as e:
          log.warning(f"study {s.name}: the programs of build {b}: {e}")
          missing = {}
        for a, _, _ in items:
          if a["id"] in missing:
            self.fail_attempts([a], missing[a["id"]])
        resolved = [x for x in resolved if x[0]["id"] not in missing]
      if not resolved:
        self.x(f"UPDATE jobs SET state='failed', error='none of its attempts could go in', finished=? WHERE id IN ({qs}) AND state='submitting'", (time.time(), *jids))
        return
      self.send_unit(m, s, root, js, resolved, dirs)
    except Exception as e:
      log.warning(f"study {s.name}: submitting job j{uid}: {e}")
      left = self.q(f"SELECT * FROM attempts WHERE job IN ({qs}) AND state='submitting'", jids)
      self.fail_attempts(left, f"submit: {e}", jids)
    finally:
      self.submitting_jobs.difference_update(jids)
      self.wake.set()

  def send_unit(self, m, s: Study, root, js, resolved, dirs) -> None:
    q, owner, uid = shlex.quote, self.owner(), js[0]["array"] or js[0]["id"]
    target = js[0]["target"]
    launcher = resolved[0][2]["launcher"]
    jobdir = f"{root}/studies/{s.name}/jobs/j{uid}"
    if js[0]["dir"]:  # (submitted anew after a cut-off: another directory, the one before claimed)
      n = re.search(r"\.(\d+)$", js[0]["dir"])
      jobdir += f".{int(n[1]) + 1 if n else 2}"
    by_job = defaultdict(list)
    for a, p, rr in resolved:
      by_job[a["job"]].append((a, p, rr))
    after_dirs = {}
    want = sorted({a["after"] for a, _, _ in resolved if a["after"] and a["after"] not in dirs})
    for r in self.q(f"SELECT id, dir, target, slug FROM attempts WHERE id IN ({','.join('?' * len(want))})", want) if want else []:
      after_dirs[r["id"]] = r["dir"] or attempt_dir(root, s.name, r["target"], r["slug"], r["id"])
    tasks = []
    for j in js:
      tasks.append([{"id": a["id"], "dir": rr["run_dir"], "limit": time_seconds(step_limit(s.step_for(p["step"], p["target"]), bool(a["warm"]))),
                     "after": dirs.get(a["after"]) or after_dirs.get(a["after"]) if a["after"] else None,
                     "label": step_label({**p, "code": p["code"] if s.multi else None}, a["id"], a["rep"], bool(a["warm"]), s.warmup, bool(a["after"]))} for a, p, rr in by_job[j["id"]]])
    array = len(js) > 1 or js[0]["task"] is not None
    jinfo = {"id": uid, "target": target, "jobdir": jobdir, "sbatch": json.loads(js[0]["shape"] or "[]"), "time": js[0]["time_limit"],
             "ntasks": len(js) if array else None, "cores": s.target_settings(target)["core_dumps"]}
    script = job_text(s.name, jinfo, tasks, launcher)
    dep, after_dir = None, None
    if js[0]["after"]:
      aj = self.one("SELECT * FROM jobs WHERE id=?", (js[0]["after"],))
      if aj and aj["job"] and aj["state"] not in JOB_FINAL:
        dep, after_dir = aj["job"], aj["dir"]
    parts = {}  # (what each data point runs, its texts into blobs: before the lock, blob_put takes it)
    for _, p, _ in resolved:
      k = (p["target"], p["key"])
      if k not in parts:
        parts[k] = self.keep_what(s, p)
    limits = {x["id"]: x["limit"] for t in tasks for x in t}  # (as the job script has them: the study's may have changed since the Run)
    with self.lock:
      for j in js:
        self.db.execute("UPDATE jobs SET dir=? WHERE id=?", (jobdir, j["id"]))
      for a, p, rr in resolved:
        self.db.execute("UPDATE attempts SET dir=?, limit_s=?, run_env=? WHERE id=?", (rr["run_dir"], limits[a["id"]], json.dumps({
          "fp": p["fp"], "parts": parts[(p["target"], p["key"])], "env": rr["run_env"], "launch": f"bash {STEP_SCRIPT}", "sbatch": rr["sbatch"], "env_file": True,
          "res": {k: rr["res"][k] for k in ("nodes", "ntasks") if k in (rr.get("res") or {})}, "profiled": bool(rr.get("profiled")),
          **({"shared_dir": rr["shared_dir"]} if rr["shared_used"] else {})}), a["id"]))
      self.db.commit()
    w = [f"""set -e
d={q(jobdir)}
take() {{  # DIRECTORY, whose: made now, or left by a submission of it cut off; not another's, nor one that ran
  mkdir "$1" || [ -d "$1" ] || exit 1
  [ -n "$(ls -A "$1")" ] || (set -C; echo "$2" > "$1/{OWNER_FILE}") || true
  [ "$(cat "$1/{OWNER_FILE}" 2>/dev/null)" = "$2" ] && [ ! -e "$1/shipyard.started" ] && [ ! -e "$1/shipyard.step" ] && [ ! -h "$1/claim" ]
}}
no=
mkdir -p "$(dirname "$d")"
take "$d" {q(f'{owner} job {uid}')} || {{ echo "TAKEN job"; exit 0; }}"""]
    for a, p, rr in resolved:
      rd, aid = q(rr["run_dir"]), a["id"]  # (aid: no quote of the f-string inside it, Python 3.11)
      w.append(f'mkdir -p "$(dirname {rd})"\ntake {rd} {q(f"{owner} attempt {aid}")} || {{ echo "TAKEN {aid}"; no=1; }}')
    w.append(f"[ -z \"$no\" ] || exit 0\ncat > \"$d/job.sh\" <<'{EOF}'\n{script}{EOF}")
    for a, p, rr in resolved:
      rd = q(rr["run_dir"])
      if rr.get("shared_used"):
        w.append(f"mkdir -p {q(rr['shared_dir'])}")
      for name, text in attempt_files(s.name, a["id"], p, a["rep"], rr, rr["env_sh"]).items():
        w.append(f"mkdir -p \"$(dirname {rd}/{q(name)})\"; cat > {rd}/{q(name)} <<'{EOF}'\n{text}{'' if text.endswith(chr(10)) else chr(10)}{EOF}")
    if launcher == "slurm":
      w.append(f'cd "$d"\nsbatch --parsable {"--dependency=afterany:" + dep + " " if dep else ""}job.sh > job')
    else:
      par = max(rr.get("parallel") or 1 for _, _, rr in resolved)
      w.append(f"""mkdir -p "$d/runner"
cat > "$d/runner/cmd.sh" <<'{EOF}'
{runner_text(jobdir, jinfo["ntasks"], f"{root}/studies/.slots", par, after_dir)}{EOF}
cat > "$d/runner/ts.py" <<'{EOF}'
{TIMESTAMPER}{EOF}
cat > "$d/runner/job.sh" <<'{EOF}'
{detached_script("")}{EOF}
cd "$d/runner" && touch heartbeat && {{ setsid nohup bash job.sh shipyard_job_{uid}. </dev/null >/dev/null 2>&1 & }}
echo "shell$!" > "$d/job" """)
    w.append('echo "JOB $(tail -n 1 "$d/job")"')
    self.attempts_step([a["id"] for a, _, _ in resolved], f"submitting ({'sbatch' if launcher == 'slurm' else 'shell launcher'})")
    try:
      out = m.sh("\n".join(w) + "\n", timeout=300).decode("utf-8", "replace").splitlines()
    except Exception as e:  # (it may have gone in all the same: what the machine knows of it)
      try:
        job = self.look_job(m, {"dir": jobdir})
      except Exception as e2:
        log.warning(f"study {s.name}: job j{uid}: {e}; whether it went in is not known ({e2}): looked for again")
        self.look_jobs_at[uid] = time.time() + self.LOOK_AGAIN
        return
      if job:
        self.jobs_in(m, js, job, launcher)
        return
      if isinstance(e, (NoAnswer, Disconnected, OSError, subprocess.TimeoutExpired)):  # (it did not go in: anew)
        log.warning(f"study {s.name}: job j{uid}: {e}; it did not go in: submitted anew")
        self.anew([j["id"] for j in js], f"submitted anew: {e}")
        return
      raise
    said = [x.split(" ", 1)[1] for x in out if x.startswith("JOB ")]
    job = said[-1].split(";")[0].strip() if said and re.fullmatch(JOB_LINE, said[-1].strip()) else None
    if "TAKEN job" in out:
      raise RuntimeError(f"its job's directory exists already (another shipyard's?): {jobdir}")
    for a, _, rr in resolved:
      if f"TAKEN {a['id']}" in out:
        self.fail_attempts([a], f"its directory exists already (another shipyard's?): {rr['run_dir']}")
    if not job:
      if said or any(x.startswith("TAKEN ") for x in out):
        left = [a for a, _, _ in resolved if f"TAKEN {a['id']}" not in out]
        if said:
          err = f"submit: {base_of(target)}: sbatch: error: " + " ".join(said).replace("sbatch: error: ", "").strip()[-300:] if "error" in " ".join(said) else f"submit: sbatch said: {' '.join(said)[-300:]}"
        else:
          err = "submit: other attempts' directories were there already"
        self.fail_attempts(left, err, [j["id"] for j in js])
        return
      raise RuntimeError(f"sbatch said nothing: {' '.join(out)[-300:]}")
    self.jobs_in(m, js, job, launcher)
    log.info(f"study {s.name}: job j{uid} ({sum(len(t) for t in tasks)} steps on {target}) submitted: {job}" + (f" (afterany {dep})" if dep else ""))

  def jobs_in(self, m, js, job, launcher) -> None:
    """A job (an array) went in: its rows queued, their attempts queued; those cancelled meanwhile: their steps skipped."""
    now = time.time()
    with self.lock:
      for j in js:
        mine = f"{job}_{j['task']}" if launcher == "slurm" and j["task"] is not None else job
        self.db.execute("UPDATE jobs SET state='queued', job=?, submitted=?, reason=NULL WHERE id=? AND state='submitting'", (mine, now, j["id"]))
        self.db.execute("UPDATE attempts SET state='queued', reason=NULL WHERE job=? AND state='submitting'", (j["id"],))
      self.db.commit()
    gone = self.q(f"SELECT dir FROM attempts WHERE job IN ({','.join('?' * len(js))}) AND state='cancelled' AND dir IS NOT NULL", [j["id"] for j in js])
    if gone:
      try:
        m.sh("\n".join(f"touch {shlex.quote(r['dir'])}/shipyard.cancel" for r in gone) + "\ntrue\n", timeout=60)
      except Exception as e:
        log.warning(f"jobs {job}: cancelling the steps cancelled while it went in: {e}")
    self.changed()
    self._job_poll_at = {**getattr(self, "_job_poll_at", {}), m.name: 0}  # (look soon)

  # submissions cut off
  @property
  def look_jobs_at(self) -> dict:
    return self.__dict__.setdefault("_look_jobs_at", {})

  def recover_jobs(self) -> None:
    """(scheduler) Jobs left submitting by a submission that is no more: without a directory yet they wait again; with
    one, whether it went in is looked at on the machine (its job adopted, or claimed and submitted anew)."""
    for j in self.q("SELECT * FROM jobs WHERE state='submitting' AND (array IS NULL OR array=id) ORDER BY id"):
      if j["id"] in self.submitting_jobs or not (self.cut_off(j["submitted"]) or j["id"] in self.look_jobs_at):
        continue
      if time.time() < self.look_jobs_at.get(j["id"], 0):
        continue
      unit = self.q("SELECT * FROM jobs WHERE (id=? OR array=?) AND state='submitting' ORDER BY COALESCE(task, 0), id", (j["id"], j["id"]))
      jids = [x["id"] for x in unit]
      qs = ",".join("?" * len(jids))
      if not j["dir"]:
        self.anew(jids, "submitted anew: its submission was cut off (shipyard stopped while it went in)")
        continue
      try:
        m = self.machine(j["target"])
        job = self.look_job(m, j)
        if job:
          self.jobs_in(m, unit, job, "slurm" if not job.startswith("shell") else "shell")
          log.warning(f"study {j['study']}: the submission of job j{j['id']} was cut off: its job {job} is there")
        else:
          self.anew(jids, "submitted anew: its submission was cut off before it went in")
        self.look_jobs_at.pop(j["id"], None)
      except Exception as e:
        self.look_jobs_at[j["id"]] = time.time() + self.LOOK_AGAIN
        self.x(f"UPDATE attempts SET reason=? WHERE job IN ({qs}) AND state='submitting'",
               (f"its submission was cut off: {base_of(j['target'])} is asked for its job once it answers ({e})", *jids))

  def anew(self, jids, why) -> None:
    qs = ",".join("?" * len(jids))
    with self.lock:
      self.db.execute(f"UPDATE jobs SET state='waiting', submitted=NULL WHERE id IN ({qs}) AND state='submitting'", jids)  # (its dir kept: the next one another)
      self.db.execute(f"UPDATE attempts SET state='waiting', reason=?, dir=NULL, run_env=NULL WHERE job IN ({qs}) AND state='submitting'", (why, *jids))
      self.db.commit()

  def look_job(self, m, j) -> str | None:
    """Whether a job whose submission was cut off went in: its job (None: it did not, and will not: claimed)."""
    q = shlex.quote
    out = m.sh(f"""d={q(j["dir"])}
mkdir -p "$d"
c=$(readlink "$d/claim" 2>/dev/null || true)
if [ -z "$c" ] && tail -n 1 "$d/job" 2>/dev/null | grep -qxE {q(JOB_LINE)}; then c=$(tail -n 1 "$d/job")
elif [ -z "$c" ]; then ln -s again "$d/claim" 2>/dev/null || true; c=$(readlink "$d/claim"); fi
echo "JOB $c"
""", timeout=60).decode("utf-8", "replace").splitlines()
    job = next((x[4:] for x in out if x.startswith("JOB ")), "again").split(";")[0].strip()
    return None if job in ("again", "") or not re.fullmatch(JOB_LINE, job) else job


__all__ = ["JobSubmitting", "point_key"]
