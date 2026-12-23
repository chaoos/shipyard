"""Job arrays on a machine: the warm-up runs each run waits for, the array submitted once and no more (its directories
its own, its job known again after a submission that was cut off)."""

from __future__ import annotations
import json
import re
import secrets
import shlex
import subprocess
import threading
import time
from collections import Counter

from ..hub import EOF, TIMESTAMPER, Disconnected, NoAnswer, job_script as detached_script
from ..common import log
from ..names import base_of
from ..studies import ENV_FILE, FINAL, OWNER_FILE, RUN_SCRIPT, Study, env_file, is_warm, job_script, shell_runner, task_file
from .helpers import waiting_arrays
from .steps import steps_planned

JOB_LINE = r"(shell)?[0-9]+(;.*)?"  # (what sbatch --parsable says; the shell launcher: shellPID)


def not_warm(rid) -> str:
  """Why a run that waited for the warm-up run rid is not run."""
  return f"not run: the warm-up run #{rid} did not complete (Run… submits another, and this one again)"


def warm_up_text(ids) -> str:
  """What a run waiting for warm-up runs says (its reason)."""
  return f"for the warm-up run{'s' if len(ids) > 1 else ''} {', '.join(f'#{i}' for i in ids)}"


class Arrays:
  """Yard: the job arrays of runs: what they wait for, sending them, finding their jobs again."""

  # the warm-up runs a run waits for (after)
  def warm_waits(self, rows) -> dict[int, dict]:
    """What runs wait for of the warm-up runs of their points (after: those completed, or deleted since, no more): {id:
    {dead: [ids of those that ended otherwise], hold: [those not submitted yet], shell: [those under way without Slurm],
    tasks: [(id, its task (JOB_INDEX), its directory)] of those under way with Slurm (the last ones: a warm-up run waits
    for the one before it itself)}}."""
    want = {r["id"]: json.loads(r["after"] or "[]") for r in rows}
    ids = sorted(set().union(*want.values())) if want else []
    there = {x["id"]: x for x in self.q(
      "SELECT runs.id, runs.state, runs.after, runs.job, runs.run_dir, arrays.launcher FROM runs LEFT JOIN arrays ON arrays.id = runs.array "
      f"WHERE runs.id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
    out = {}
    for rid, mine in want.items():
      xs = [there[a] for a in mine if a in there and there[a]["state"] != "completed"]
      way = [x for x in xs if x["state"] in ("pending", "running")]
      before = {a for x in xs for a in json.loads(x["after"] or "[]")}
      out[rid] = {"dead": [x["id"] for x in xs if x["state"] in FINAL], "hold": [x["id"] for x in xs if x["state"] in ("waiting", "submitting")],
                  "shell": [x["id"] for x in way if x["launcher"] != "slurm"],
                  "tasks": [(x["id"], x["job"], x["run_dir"]) for x in way if x["launcher"] == "slurm" and x["id"] not in before]}
    return out

  def not_warmed(self, rows, rid) -> None:
    """Runs whose warm-up run rid did not complete: not run, as Slurm cancels those of a job that waits for it."""
    for r in rows:
      self.x("UPDATE runs SET state='cancelled', error=?, finished=? WHERE id=? AND state IN ('waiting', 'submitting')",
             (not_warm(rid), time.time(), r["id"]))

  def hold_back(self, s: Study, target, rows) -> list:
    """(scheduler) Of the runs of a build that could go in now, those that do. One whose warm-up run has no job yet (or,
    without Slurm, has not ended: the arrays of the shell launcher run beside each other) stays waiting, and says so; one
    whose warm-up run did not complete is not run."""
    known = [r for r in rows if r["after"] is None]  # (from before shipyard kept it: the warm-up runs beside it)
    for r in known:
      mine = [x["id"] for x in rows if x["pkey"] == r["pkey"] and is_warm(x) and (not is_warm(r) or x["id"] < r["id"])]
      r["after"] = json.dumps(mine)
      self.x("UPDATE runs SET after=? WHERE id=?", (r["after"], r["id"]))
    if all(r["after"] == "[]" for r in rows):
      return rows
    slurm = (s.name, target) not in self.sent_by_shell and {m["launcher"] for m in self.machines_run(s) if m["target"] == target} <= {"slurm"}
    waits, out = self.warm_waits(rows), {r["id"]: r for r in rows}
    while True:
      n = len(out)
      for r in list(out.values()):
        w = waits[r["id"]]
        held = [a for a in w["hold"] if a not in out] + w["shell"] + ([] if slurm else [t[0] for t in w["tasks"]])
        if w["dead"]:
          self.not_warmed([r], w["dead"][0])
        elif held:
          self.x("UPDATE runs SET reason=? WHERE id=? AND state='waiting' AND reason IS NOT ?", (warm_up_text(held), r["id"], warm_up_text(held)))
        else:
          continue
        del out[r["id"]]
      if len(out) == n:
        return list(out.values())

  @property
  def sent_by_shell(self) -> set:
    """The (study, target) whose runs turned out to be the shell launcher's when they were submitted."""
    return self.__dict__.setdefault("_sent_by_shell", set())

  # submitting
  TAKEN_MAX = 20  # job directories there already (another shipyard's) tried in a row

  def submit_runs(self, m, s: Study, target, inst, build_id, launcher, sbatch, req, env_sh, items) -> None:
    """Submit runs of the same options ([(row, resolved)]): with Slurm an array of those that wait for nothing, then those
    that wait for their warm-up runs (waiting_arrays), these under way from an earlier submission too; the shell launcher
    runs one after another: one array, the warm-up runs first. Looked at anew before each array: what was cancelled, or
    did not complete, meanwhile."""
    left, broke, taken = list(items), 0, 0
    key = lambda it: (not is_warm(it[0]), it[0]["rep"], it[0]["id"])  # noqa: E731
    while left:
      now = {r["id"] for r in self.still_submitting([row for row, _ in left])}
      left = [it for it in left if it[0]["id"] in now]
      waits, ready, aside = self.warm_waits([row for row, _ in left]), [], False
      for it in left:
        w, rid = waits[it[0]["id"]], it[0]["id"]
        held = [a for a in w["hold"] if a not in now] + w["shell"] + ([t[0] for t in w["tasks"]] if launcher != "slurm" else [])
        if w["dead"]:
          self.not_warmed([it[0]], w["dead"][0])
        elif held:  # (it waits again: advance_studies)
          if launcher != "slurm":
            self.sent_by_shell.add((s.name, target))
          self.x("UPDATE runs SET state='waiting', submitted=NULL, reason=? WHERE id=? AND state='submitting'", (warm_up_text(held), rid))
        else:
          if launcher != "slurm" or not w["hold"]:
            ready.append(it)
          continue
        aside = True
      if aside or not ready:
        continue
      its, kind, job = sorted(ready, key=key), None, None
      if launcher == "slurm":  # (those most runs wait for first: the arrays after them are as long as theirs, task i after task i)
        n = Counter(a for w in waits.values() for a in w["hold"])
        its, kind, job = waiting_arrays(sorted(ready, key=lambda it: (-n[it[0]["id"]], key(it))), lambda it: [t[1] for t in waits[it[0]["id"]]["tasks"]])[0]
      after = list({t[0]: t for it in its for t in waits[it[0]["id"]]["tasks"]}.values())
      self.submit_step([row["id"] for row, _ in its], f"writing the run directories, submitting ({'sbatch' if launcher == 'slurm' else 'shell launcher'})")
      what, error = self.submit_array(m, s, target, inst, build_id, launcher, sbatch, req, env_sh, its, (kind, job, after))
      broke, taken = broke + (what == "broke"), taken + (what == "taken")
      if broke > 1 or taken > self.TAKEN_MAX:
        raise error

  def owner(self) -> str:
    """Who this shipyard is, in the directories it makes on the machines (shipyard.owner): a random id of its database."""
    with self.lock:
      o = self.setting("owner")
      if not o:
        o = secrets.token_hex(8)
        self.set_setting("owner", o)
    return o

  def submit_array(self, m, s: Study, target, inst, build_id, launcher, sbatch, req, env_sh, items, after) -> tuple:
    """A job array of runs. after: (kind (None, aftercorr, afterok), the job of aftercorr, [(run, task, directory)] of the
    warm-up runs waited for: one that ended meanwhile is no dependency (Slurm forgets a job)). The array, the place of
    each run in it and its directory are known here before the machine is told, and the job's number is written there
    (jobdir/job) as Slurm says it: a submission cut off anywhere is found again (look_array). Each run and the job has a
    directory of its own, made here (shipyard.owner). (what, error): in (submitted); aside (some could not go in and say
    why; look again at the others), taken (the job's directory was another's), broke (the connection broke, it did not go in)."""
    q = shlex.quote
    root, owner, now = self.root(m), self.owner(), time.time()
    with self.lock:
      if len(self.still_submitting([row for row, _ in items])) < len(items):
        return "aside", None  # (cancelled meanwhile)
      aid = self.x("INSERT INTO arrays (study, target, variant, build, launcher, submitted) VALUES (?, ?, ?, ?, ?, ?)",
                   (s.name, target, inst, build_id, launcher, now))[0]
      jobdir = f"{root}/studies/{s.name}/jobs/a{aid}"
      script = job_script(s, {"id": aid, "jobdir": jobdir, "ntasks": len(items), "target": target, "sbatch": sbatch, "env_sh": env_sh,
                              "requires_run_env": req, "launcher": launcher})
      self.sending.add(aid)
      self.db.execute("UPDATE arrays SET jobdir=?, script=? WHERE id=?", (jobdir, script, aid))
      for i, (row, rr) in enumerate(items):
        if row["points"] and rr.get("point_computed"):  # (each point's computed values, as submitted)
          self.db.execute("UPDATE runs SET points=? WHERE id=?", (json.dumps(
            [{**x, "computed": c} if c else x for x, c in zip(json.loads(row.get("own_points") or row["points"]), rr["point_computed"])]), row["id"]))
        self.db.execute("UPDATE runs SET array=?, task=?, run_dir=?, steps=?, run_env=?, computed=? WHERE id=?", (
          aid, i, rr["run_dir"], json.dumps(steps_planned(rr["files"].get(RUN_SCRIPT), rr.get("launch_word"))),
          json.dumps({"env": rr["run_env"], "launch": rr["launch"], "sbatch": rr["sbatch"], "env_file": True, "fp": rr.get("fp"), "fp_src": rr.get("fp_src"),
                      "res": {k: rr["res"][k] for k in ("nodes", "ntasks") if k in (rr.get("res") or {})},  # (what a condition of an output reads: when.py)
                      "profiled": bool(rr.get("profiled")),  # (its job script had the profiler: results' profiled, the reports it has)
                      **({"shared_dir": rr["shared_dir"]} if rr["shared_used"] else {})}),
          json.dumps({k: rr["values"][k] for k in rr["groups"]["computed"]}) if rr["groups"]["computed"] else None, row["id"]))
      self.db.commit()
    try:
      w = [f"""set -e
d={q(jobdir)}
take() {{  # DIRECTORY, whose: made now, or left by a submission of it cut off; not another's, nor one that ran
  mkdir "$1" || [ -d "$1" ] || exit 1
  [ -n "$(ls -A "$1")" ] || (set -C; echo "$2" > "$1/{OWNER_FILE}") || true
  [ "$(cat "$1/{OWNER_FILE}" 2>/dev/null)" = "$2" ] && [ ! -e "$1/shipyard.started" ] && [ ! -e "$1/shipyard.exit" ] && [ ! -h "$1/claim" ]
}}
no=
mkdir -p "$(dirname "$d")"
take "$d" {q(f'{owner} array {aid}')} || {{ echo "TAKEN job"; exit 0; }}
dep="""]
      kind, of, waited = after
      for rid, task, rd in waited:  # (ended since: its exit code)
        w.append(f'case "$(cat {q(rd)}/shipyard.exit 2>/dev/null)" in "") dep="$dep:{task}" ;; 0|"0 "*) ;; *) echo "AFTER {rid}"; no=1 ;; esac')
      w.append('[ -z "$no" ] || exit 0')
      for row, rr in items:
        rd, rid = q(rr["run_dir"]), row["id"]
        w.append(f'mkdir -p "$(dirname {rd})"\ntake {rd} {q(f"{owner} run {rid}")} || {{ echo "TAKEN {rid}"; no=1; }}')
      w.append(f"[ -z \"$no\" ] || exit 0\nmkdir -p \"$d/tasks\"\ncat > \"$d/job.sh\" <<'{EOF}'\n{script}\n{EOF}")
      for i, (row, rr) in enumerate(items):
        rd = q(rr["run_dir"])
        w.append(f"cat > \"$d/tasks/{i}.sh\" <<'{EOF}'\n{task_file(rr)}{EOF}")
        w += [f"mkdir -p {q(x)}" for x in rr.get("point_dirs") or []]
        for name, text in rr["files"].items():
          w.append(f"mkdir -p \"$(dirname {rd}/{q(name)})\"; cat > {rd}/{q(name)} <<'{EOF}'\n{text}{'' if text.endswith(chr(10)) else chr(10)}{EOF}")
        w.append(f"cat > {rd}/{ENV_FILE} <<'{EOF}'\n{env_file(row['id'], s.name, target, row['slug'], row['rep'], rr, env_sh)}{EOF}")
      if launcher == "slurm":
        w.append(f'cd "$d"\nsbatch --parsable ${{dep:+--dependency="{kind}{":" + of if kind == "aftercorr" else "$dep"}" --kill-on-invalid-dep=yes}} job.sh > job')
      else:  # (the shell launcher: the tasks one after another, detached, with a heartbeat)
        w.append(f"""mkdir -p "$d/runner"
cat > "$d/runner/cmd.sh" <<'{EOF}'
{shell_runner(jobdir, len(items), f"{root}/studies/.slots", max(rr.get("parallel") or 1 for _, rr in items))}{EOF}
cat > "$d/runner/ts.py" <<'{EOF}'
{TIMESTAMPER}{EOF}
cat > "$d/runner/job.sh" <<'{EOF}'
{detached_script("")}{EOF}
cd "$d/runner" && touch heartbeat && {{ setsid nohup bash job.sh shipyard_study_{aid}. </dev/null >/dev/null 2>&1 & }}
echo "shell$!" > "$d/job" """)
      w.append('echo "JOB $(tail -n 1 "$d/job")"')
      job, own, error = None, [], None
      try:
        out = m.sh("\n".join(w) + "\n", timeout=300).decode("utf-8", "replace").splitlines()
        said = [x.split(" ", 1)[1] for x in out if x.startswith("JOB ")]
        job = said[-1].split(";")[0].strip() if said and re.fullmatch(JOB_LINE, said[-1].strip()) else None
        if said and not job:
          raise RuntimeError(f"sbatch said: {' '.join(said)[-300:].strip() or 'nothing'}")
      except Exception as e:  # (it may have gone in all the same: what the machine knows of it)
        error, out = e, []
        try:
          job, own = self.look_array(m, {"id": aid, "jobdir": jobdir})
        except Exception as e2:
          log.warning(f"study {s.name}: array {aid}: {e}; whether it went in is not known ({e2}): looked for again")
          self.look_at[aid] = time.time() + self.LOOK_AGAIN
          raise e from None
      if job:
        self.array_in(m, s.name, aid, job, launcher, range(len(items)))
        log.info(f"study {s.name}: array {aid} ({len(items)} runs on {target}) submitted: {job}" + (f" (after {', '.join(f'#{x[0]}' for x in after[2])})" if after[2] else ""))
        return "in", None
      self.array_out(aid, own)
      if error:
        if isinstance(error, (NoAnswer, Disconnected, OSError, subprocess.TimeoutExpired)):
          log.warning(f"study {s.name}: array {aid}: {error}; it did not go in")
          return "broke", error
        raise error
      if "TAKEN job" in out:
        return "taken", RuntimeError(f"its job's directory exists already (another shipyard's?): {jobdir}")
      for row, rr in items:
        if f"TAKEN {row['id']}" in out:
          self.fail_runs([row], f"its directory exists already (another shipyard's?): {rr['run_dir']}")
      for rid in (int(x.split()[1]) for x in out if x.startswith("AFTER ")):
        waits = self.warm_waits([row for row, _ in items])
        self.not_warmed([row for row, _ in items if rid in [t[0] for t in waits[row["id"]]["tasks"]]], rid)
      return "aside", None
    finally:
      self.sending.discard(aid)

  def array_in(self, m, study, aid, job, launcher, tasks=None) -> None:
    """An array went in as job: its runs submitting are pending now; the tasks (default: those of its runs) of the others
    (cancelled while it went in) are cancelled, not of those that have this job already (another shipyard, the server or
    the CLI, found it at the same time)."""
    q, now, pending = shlex.quote, time.time(), {}
    with self.lock:
      self.db.execute("UPDATE arrays SET job=? WHERE id=?", (job, aid))  # (first: the database is this one's from here to the commit)
      rows = self.q("SELECT id, task, job, run_dir FROM runs WHERE array=?", (aid,))
      for r in rows:
        mine = f"{job}_{r['task']}" if launcher == "slurm" else job
        if self.db.execute("UPDATE runs SET state='pending', reason=NULL, job=?, submitted=? WHERE id=? AND state='submitting'",
                           (mine, now, r["id"])).rowcount or r["job"] == mine:
          pending[r["task"]] = r["id"]
      self.db.commit()
    self.changed()
    gone = [i for i in (tasks if tasks is not None else [r["task"] for r in rows]) if i not in pending]
    if gone:
      log.warning(f"study {study}: array {aid}: {len(gone)} runs cancelled while submitted: their tasks cancelled")
      at = {r["task"]: r["run_dir"] for r in rows}
      try:
        m.sh(f"{{ scancel {' '.join(q(f'{job}_{i}') for i in gone)}; }}\n" if launcher == "slurm" else  # (in braces: cut off on its way, half a job's number is another's)
             "\n".join(f"touch {q(at[i])}/shipyard.cancel" for i in gone if at.get(i)) + "\ntrue", timeout=60)
      except Exception as e:
        log.warning(f"study {study}: array {aid}: cancelling them: {e}")
    self._run_poll_at = {**getattr(self, "_run_poll_at", {}), m.name: 0}  # (look soon)

  def array_out(self, aid, own=(), reason=None) -> None:
    """An array did not go in, and will not: its runs have no job, nor a directory on the machine but those of own (ids:
    made by it, theirs). reason: those still submitting wait again, why."""
    with self.lock:
      self.db.execute("UPDATE arrays SET job='' WHERE id=?", (aid,))
      self.db.execute(f"UPDATE runs SET run_dir=NULL WHERE array=? AND job IS NULL AND id NOT IN ({','.join('?' * len(own))})", (aid, *own))
      if reason:
        self.db.execute("UPDATE runs SET state='waiting', submitted=NULL, run_dir=NULL, reason=? WHERE array=? AND state='submitting'", (reason, aid))
      self.db.execute("UPDATE runs SET array=NULL, task=NULL, steps=NULL, run_env=NULL, computed=NULL WHERE array=? AND job IS NULL", (aid,))
      self.db.commit()
    self.changed()

  # submissions cut off
  LOOK_AGAIN = 60  # s between looks at a machine for the job of a submission that was cut off

  @property
  def sending(self) -> set:
    """The arrays this process is submitting, or looking for."""
    return self.__dict__.setdefault("_sending", set())

  @property
  def look_at(self) -> dict:
    """{array: when to look for its job (again)}: those whose submission broke, not known whether they went in."""
    return self.__dict__.setdefault("_look_at", {})

  def look_array(self, m, a) -> tuple[str | None, list[int]]:
    """Whether an array whose submission was cut off went in: (its job, or None, [the runs whose directories are theirs]).
    None is final: it is claimed there (jobdir/claim, made by one only), so its script stops if it is still on its way,
    and a job it may have submitted unseen does nothing (a job that started before claimed it itself: adopted)."""
    q, mine = shlex.quote, self.owner()
    rows = self.q("SELECT id, run_dir FROM runs WHERE array=? AND run_dir IS NOT NULL", (a["id"],))
    out = m.sh(f"""set -e
d={q(a["jobdir"])}
mkdir -p "$(dirname "$d")"
mkdir "$d" 2>/dev/null || [ -d "$d" ]
o=$(cat "$d/{OWNER_FILE}" 2>/dev/null || true); c=$(readlink "$d/claim" || true)
if [ "$o" != {q(f'{mine} array {a["id"]}')} ] && [ -n "$(ls -A "$d")" ]; then c=again  # (another's)
elif [ -z "$c" ] && tail -n 1 "$d/job" 2>/dev/null | grep -qxE {q(JOB_LINE)}; then c=$(tail -n 1 "$d/job")
elif [ -z "$c" ]; then ln -s again "$d/claim" || true; c=$(readlink "$d/claim"); fi
echo "JOB $c"
""" + "\n".join(f'[ "$(cat {q(r["run_dir"])}/{OWNER_FILE} 2>/dev/null)" != {q(mine + " run " + str(r["id"]))} ] || echo "OWN {r["id"]}"' for r in rows) + "\ntrue\n",
               timeout=60).decode("utf-8", "replace").splitlines()
    job = next(x[4:] for x in out if x.startswith("JOB ")).split(";")[0].strip()
    return None if job == "again" else job, [int(x[4:]) for x in out if x.startswith("OWN ")]

  def cut_off(self, began) -> bool:
    """Whether a submission begun then that this process knows nothing of is one cut off: of an earlier process (stopped
    in between: at once), or one that died (after SUBMIT_STUCK)."""
    now, began = time.time(), began or 0
    return began < self._started_at - 5 and now - began > 60 or now - began > self.SUBMIT_STUCK

  def recover_submitting(self):
    """(scheduler) Runs of a submission cut off: without an array yet they wait again, to be submitted anew; an array of
    which it is not known whether it went in: its job is looked for on the machine (recover_array)."""
    live = self.submitting_ids
    for r in self.q("SELECT id, study, submitted FROM runs WHERE state='submitting' AND array IS NULL"):
      if r["id"] in live or not self.cut_off(r["submitted"]):
        continue
      if self.x("UPDATE runs SET state='waiting', submitted=NULL, reason=? WHERE id=? AND state='submitting' AND array IS NULL",
                ("submitted anew: its submission was cut off (shipyard stopped while it went in)", r["id"]))[1]:
        log.warning(f"study {r['study']}: run {r['id']} was left submitting: submitted anew")
    for a in self.q("SELECT * FROM arrays WHERE job IS NULL AND jobdir IS NOT NULL AND EXISTS "
                    "(SELECT 1 FROM runs WHERE array=arrays.id AND job IS NULL AND state IN ('submitting', 'cancelled'))"):
      at = self.look_at.get(a["id"])
      if a["id"] in self.sending or (time.time() < at if at else not self.cut_off(a["submitted"])):
        continue
      self.sending.add(a["id"])
      t = threading.Thread(target=self.recover_array, args=(a,), daemon=True)
      self.starting = [x for x in self.starting if x.is_alive()] + [t]
      t.start()

  def recover_array(self, a) -> None:
    """The array of a submission cut off: its job there is adopted; else its runs wait again, to be submitted anew. The
    machine does not answer: asked again later."""
    try:
      m = self.machine(a["target"])
      job, own = self.look_array(m, a)
      if job:
        self.array_in(m, a["study"], a["id"], job, a["launcher"])
        log.warning(f"study {a['study']}: the submission of array {a['id']} was cut off: its job {job} is there")
      else:
        self.array_out(a["id"], own, "submitted anew: its submission was cut off before it went in")
        log.warning(f"study {a['study']}: the submission of array {a['id']} was cut off: submitted anew")
      self.look_at.pop(a["id"], None)
    except Exception as e:
      if a["id"] not in self.look_at:
        log.warning(f"study {a['study']}: array {a['id']}: its submission was cut off, its job is looked for: {e}")
      self.look_at[a["id"]] = time.time() + self.LOOK_AGAIN
      self.submit_step([r["id"] for r in self.q("SELECT id FROM runs WHERE array=? AND state='submitting'", (a["id"],))],
                       f"its submission was cut off: {base_of(a['target'])} is asked for its job once it answers")
    finally:
      self.sending.discard(a["id"])
      self.wake.set()
