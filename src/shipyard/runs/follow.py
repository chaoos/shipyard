"""Following the jobs of Runs (../../docs/plan/40-data-points.md §3): per machine in one call, squeue of the jobs, sacct
of the jobs (-X) and of their steps by name (sy<ATTEMPT>: no guessing by order), each attempt's shipyard.step and
shipyard.started, the shell launcher's runners. A step's state and exit are Slurm's; shipyard.step where Slurm has none (the
shell launcher, a step skipped). Steps a job did not reach are not run, with why (its time ran out, a node failed, cancelled,
the warm-up failed). The repeat tasks left with nothing to run once the warm-up job ended are cancelled. Once a job ended
its attempts are marked to copy back (copying)."""

from __future__ import annotations
import shlex
import time
from collections import defaultdict
from functools import partial

from ..hub import job_state_sh
from ..common import MARK, log
from ..names import base_of
from .helpers import SLURM_STATES, POLL_RUNNING, POLL_PENDING, LOST_AFTER, sacct_ids, sacct_time
from .jobscript import DONE_FILE, read_step

PENDING = ("PENDING", "CONFIGURING", "REQUEUED", "SUSPENDED", "REQUEUE_HOLD", "REQUEUE_FED", "RESV_DEL_HOLD")
ATT_FINAL = ("completed", "failed", "timeout", "oom", "node_fail", "preempted", "lost", "cancelled", "not run", "submission failed")
JOB_DONE = ("completed", "failed", "timeout", "oom", "node_fail", "preempted", "lost", "cancelled")
# an attempt that ended by itself (its step's record written): copied back at once, its job still under way (the others: once
# it ended)
ATT_OWN_END = ("completed", "failed", "timeout", "oom")
LEFT_NONE = ("cancelled", "not run", "submission failed")  # (a job whose attempts are all so has nothing left to run)


def job_ended_why(st: str | None) -> str:
  """Why an attempt its job did not reach is not run."""
  return {"timeout": "the job's time ran out before it", "node_fail": "a node of the job failed before it",
          "cancelled": "the job was cancelled before it", "preempted": "the job was preempted before it",
          "lost": "its job was lost"}.get(st or "", "the job ended before it")


def step_state(slurm: str, ex: str) -> str:
  """An attempt's state of its step's state in sacct."""
  st = SLURM_STATES.get(slurm.split()[0] if slurm else "", "failed")
  return "failed" if st == "completed" and ex and not ex.startswith("0") else st


def follow_job(j, atts, seen: dict, now: float, launcher: str) -> tuple[dict, dict]:
  """What a job and its attempts are now (pure): ({the job's columns that change}, {attempt: its columns}). seen:
  {sq: {job: {state, reason, start, nodes}}, sa: {job: {state, exit, start, end, elapsed, nodes, nnodes}}, steps: {name:
  {state, exit, start, end, nnodes}}, files: {attempt: {step, started, cancel}}, runner: {state, cancel} (the shell
  launcher's)}. An attempt cancelled stays; one final stays (but for its times)."""
  jid = j["job"]
  sq, sa = seen["sq"].get(jid), seen["sa"].get(jid)
  ju = {}
  if launcher == "slurm":
    if sq and sq["state"] == "COMPLETING" and sa and sa["state"] in SLURM_STATES:  # (ended in sacct, its nodes not cleaned up yet: ended)
      sq = None
    if sq and sq["state"] in PENDING:
      ju = {"state": "queued", "reason": sq["reason"], "est_start": sq["start"] if sq["start"] not in ("N/A", "") else None}
    elif sq:
      ju = {"state": "running", "reason": "completing: Slurm ends it on its nodes" if sq["state"] == "COMPLETING" else None,
            "nodelist": sq["nodes"], "started": j["started"] or now}
    elif sa and sa["state"] in (*PENDING, "RUNNING", "COMPLETING"):
      ju = {"state": "queued" if sa["state"] in PENDING else "running"}
    elif sa:
      st = SLURM_STATES.get(sa["state"], "failed")
      ju = {"state": st, "exit_code": sa["exit"], "started": sa["start"], "finished": sa["end"] or now, "elapsed": sa["elapsed"],
            "nodelist": sa["nodes"], "nnodes": sa["nnodes"], "node_hours": (sa["nnodes"] or 0) * (sa["elapsed"] or 0) / 3600, "reason": None}
    elif atts and all(a["state"] in LEFT_NONE for a in atts):  # (cancelled before it started: Slurm keeps no record of it)
      ju = {"state": "cancelled", "finished": now, "reason": "nothing left to run: its attempts cancelled"}
    elif now - (j["submitted"] or now) > LOST_AFTER:
      ju = {"state": "lost", "error": "in neither squeue nor sacct", "finished": now}
  else:
    ru = seen.get("runner") or {"state": "lost", "cancel": False}
    anyone = any((seen["files"].get(a["id"]) or {}).get("started") for a in atts)
    if ru["state"] == "running":
      ju = {"state": "running", "reason": None} if anyone else {"state": "queued", "reason": "waiting for its turn: jobs on this machine run one after another"}
    elif ru["state"] in ("", None):
      ju = {}
    else:
      ex = ru["state"]
      st = "cancelled" if ru["cancel"] else "completed" if ex == "0" else "lost" if ex == "lost" else "failed"
      ju = {"state": st, "exit_code": None if ex == "lost" else ex, "finished": now, "reason": None,
            "error": "the shell launcher ended without running it to the end" if ex == "lost" and not ru["cancel"] else None}
  state = ju.get("state", j["state"])
  ended = state in JOB_DONE
  n = len(atts)
  out = {}
  for a in atts:
    if a["state"] in ATT_FINAL and not ended:
      continue
    f = seen["files"].get(a["id"]) or {}
    rec = read_step(f.get("step"))
    stp = seen["steps"].get(f"sy{a['id']}")
    nn = None
    started = f.get("started")
    u = {}
    if a["state"] in ATT_FINAL:  # (its times, once Slurm has them)
      if stp and stp["end"] and not a["finished"]:
        u = {"started": stp["start"], "finished": stp["end"]}
    elif stp and stp["state"] not in ("RUNNING", "PENDING", "") and (stp["end"] or ended):
      st = step_state(stp["state"], stp["exit"])
      if st == "cancelled" and (f.get("cancel") or ju.get("state") == "cancelled"):
        u = {"state": "cancelled", "error": None}
      elif st == "cancelled" and rec and rec["state"] != "skipped":  # (a step's abort: as its record says)
        st = rec["state"]
      if not u:
        u = {"state": st, "exit_code": stp["exit"], "error": None}  # (why: of its files once copied back, failure_reason)
      u.update(started=stp["start"] or (rec or {}).get("started"), finished=stp["end"] or (rec or {}).get("finished") or now)
      nn = stp["nnodes"]
    elif rec and rec["state"] == "skipped":
      u = {"state": "not run", "reason": f"not run: {rec['why']}", "finished": now}
    elif rec and rec["state"] == "cancelled":
      u = {"state": "cancelled", "finished": rec["finished"] or now}
    elif rec and (launcher != "slurm" or ended):  # (Slurm has none of it: the shell launcher, a step it forgot)
      u = {"state": rec["state"], "exit_code": rec["exit"], "started": rec["started"], "finished": rec["finished"] or now,
           "error": None if rec["state"] == "completed" else rec["why"]}
    elif ended:
      u = {"state": "cancelled" if f.get("cancel") else "not run", "reason": None if f.get("cancel") else f"not run: {job_ended_why(state)}",
           "finished": now}
    elif started or (stp and stp["state"] == "RUNNING"):
      u = {"state": "running", "reason": f"step {(a['seq'] or 0) + 1} of {n}", "started": (stp or {}).get("start") or started}
    elif state == "running":
      u = {"state": "queued", "reason": f"step {(a['seq'] or 0) + 1} of {n}: the steps before it first"}
    elif state == "queued":
      u = {"state": "queued", "reason": ju.get("reason", j["reason"])}
    if u.get("state") in ATT_FINAL and "reason" not in u:
      u["reason"] = None
    if u.get("started") and u.get("finished") and "elapsed" not in u:
      u["elapsed"] = max(0.0, u["finished"] - u["started"])
      u["node_hours"] = (nn or j.get("nnodes") or 1) * u["elapsed"] / 3600
    u = {k: v for k, v in u.items() if a.get(k) != v}
    if u:
      out[a["id"]] = u
  return ({k: v for k, v in ju.items() if j.get(k) != v}, out)


def nothing_left(atts, warm_state: dict) -> bool:
  """Whether a repeat task has nothing to run: some of its attempts are still to run, and each of those waits for a warm-up
  that ended not completed. All of them final: it ran (the shell launcher's, its row behind them): nothing to cancel."""
  left = [a for a in atts if a["state"] not in ATT_FINAL]
  return bool(left) and all(a["after"] and warm_state.get(a["after"]) in ATT_FINAL and warm_state.get(a["after"]) != "completed" for a in left)


class JobFollowing:
  """Yard: following the jobs of Runs."""

  def poll_jobs(self, force_study=None) -> list:
    """(poller) The jobs under way, each machine on a thread of its own, as often as they need: [threads]."""
    mine, args = (" AND study=?", (force_study,)) if force_study else ("", ())
    by_machine = defaultdict(list)
    for j in self.q(f"SELECT target, state FROM jobs WHERE state IN ('queued', 'running'){mine}", args):
      by_machine[base_of(j["target"])].append(j)
    due = self._job_poll_at = getattr(self, "_job_poll_at", {})
    now, out = time.time(), []
    for name, js in by_machine.items():
      if not force_study and now < due.get(name, 0):
        continue
      if t := self.apart(("jobs", name), partial(self.poll_machine_jobs_safe, name)):
        due[name] = now + (POLL_RUNNING if any(j["state"] == "running" for j in js) else POLL_PENDING)
        out.append(t)
    return out

  def poll_machine_jobs_safe(self, name):
    try:
      self.poll_machine_jobs(name)
      self.poll_errors.pop(f"jobs:{name}", None)
    except Exception as e:
      if self.poll_errors.get(f"jobs:{name}") != str(e):
        log.warning(f"jobs on {name}: {e}")
      self.poll_errors[f"jobs:{name}"] = str(e)

  def poll_machine_jobs(self, name):
    js = [j for j in self.q("SELECT * FROM jobs WHERE state IN ('queued', 'running') ORDER BY id") if base_of(j["target"]) == name]
    m = self.machine(name)
    if m.disconnected or not js:
      return
    q = shlex.quote
    ids = [j["id"] for j in js]
    atts = self.q(f"SELECT * FROM attempts WHERE job IN ({','.join('?' * len(ids))}) ORDER BY job, seq", ids)
    by_job = defaultdict(list)
    for a in atts:
      by_job[a["job"]].append(a)
    shell = {j["id"]: j for j in js if j["job"] and j["job"].startswith("shell")}
    slurm_ids = sorted({j["job"] for j in js if j["job"] and j["id"] not in shell})
    bases = sorted({x.split("_")[0] for x in slurm_ids})
    parts = ["export SLURM_TIME_FORMAT=standard"]
    if bases:
      parts.append(f"squeue --me -h -r -j {','.join(bases)} -o '%i|%T|%r|%S|%N' 2>/dev/null; true")
    parts.append(f'echo "{MARK}"')
    if bases:
      parts.append(f"sacct -X -n -P -j {','.join(bases)} --format=JobID,State,ExitCode,Start,End,ElapsedRaw,NodeList,NNodes 2>/dev/null; true")
    parts.append(f'echo "{MARK}"')
    running = sorted({j["job"] for j in js if j["id"] not in shell and j["job"]})
    if running:  # (the steps of these jobs, by their names)
      parts.append(f"sacct -n -P -j {','.join(running)} --format=JobID,State,ExitCode,Start,End,NNodes,NTasks,JobName 2>/dev/null; true")
    parts.append(f'echo "{MARK}"')
    for a in atts:
      if a["dir"] and (a["state"] not in ATT_FINAL or not a["finished"]):
        d = q(a["dir"])
        parts.append(f'echo "A {a["id"]}|$(cat {d}/shipyard.step 2>/dev/null)|$(cat {d}/shipyard.started 2>/dev/null)|$([ -e {d}/shipyard.cancel ] && echo c)"')
    for uid, j in shell.items():
      parts.append(f'echo "R {uid}|{job_state_sh(q(j["dir"] + "/runner"))}|$([ -e {q(j["dir"])}/runner/cancel ] && echo c)"')
    out = m.sh("\n".join(parts) + "\n", timeout=120).decode("utf-8", "replace")
    sq_text, sa_text, st_text, files_text = (out.split(MARK + "\n") + ["", "", "", ""])[:4]
    seen = {"sq": {}, "sa": {}, "steps": {}, "files": {}}
    for line in sq_text.splitlines():
      f = line.split("|")
      if len(f) >= 5:
        seen["sq"][f[0]] = {"state": f[1], "reason": f[2], "start": f[3], "nodes": f[4]}
    for line in sa_text.splitlines():
      f = line.split("|")
      if len(f) >= 8:
        for x in sacct_ids(f[0]):
          seen["sa"][x] = {"state": f[1].split()[0] if f[1] else "", "exit": f[2], "start": sacct_time(f[3]), "end": sacct_time(f[4]),
                           "elapsed": int(f[5]) if f[5].isdigit() else None, "nodes": f[6], "nnodes": int(f[7]) if f[7].isdigit() else None}
    for line in st_text.splitlines():
      f = line.split("|")
      if len(f) >= 8 and "." in f[0] and f[7].startswith("sy"):
        seen["steps"][f[7]] = {"state": f[1].split()[0] if f[1] else "", "exit": f[2], "start": sacct_time(f[3]), "end": sacct_time(f[4]),
                               "nnodes": int(f[5]) if f[5].isdigit() else None}
    runners = {}
    for line in files_text.splitlines():
      if line.startswith("A "):
        aid, step, started, canc = (line[2:].split("|") + ["", "", ""])[:4]
        seen["files"][int(aid)] = {"step": step.strip(), "started": float(started.split()[0]) if started.split() and started.split()[0].replace(".", "", 1).isdigit() else None,
                                   "cancel": bool(canc.strip())}
      elif line.startswith("R "):
        uid, st, canc = (line[2:].split("|") + ["", ""])[:3]
        runners[int(uid)] = {"state": st.strip(), "cancel": bool(canc.strip())}
    now, ended, early, idle = time.time(), [], [], []
    for j in js:
      seen["runner"] = runners.get(j["id"])
      ju, aus = follow_job(dict(j), [dict(a) for a in by_job[j["id"]]], seen, now, "shell" if j["id"] in shell else "slurm")
      done = [a["id"] for a in by_job[j["id"]] if ju.get("state") not in JOB_DONE and a["dir"] and a["copying"] is None and a["copied_at"] is None
              and (aus.get(a["id"]) or {}).get("state", a["state"]) in ATT_OWN_END and (a["state"] in ATT_FINAL or (seen["files"].get(a["id"]) or {}).get("step"))]
      with self.lock:
        for aid, u in aus.items():
          self.db.execute(f"UPDATE attempts SET {', '.join(f'{k}=?' for k in u)} WHERE id=?", (*u.values(), aid))
        for aid in done:  # (ended, its job not: copied back now)
          if self.db.execute("UPDATE attempts SET copying=? WHERE id=? AND copying IS NULL AND copied_at IS NULL", (now, aid)).rowcount:
            early.append(aid)
        if ju:
          if ju.get("state") in JOB_DONE:
            self.db.execute("UPDATE attempts SET copying=? WHERE job=? AND dir IS NOT NULL AND copying IS NULL AND copied_at IS NULL", (now, j["id"]))
          self.db.execute(f"UPDATE jobs SET {', '.join(f'{k}=?' for k in ju)} WHERE id=?", (*ju.values(), j["id"]))
        self.db.commit()
      if (j["id"] not in shell and ju.get("state", j["state"]) == "queued" and by_job[j["id"]]
          and all((aus.get(a["id"]) or {}).get("state", a["state"]) in LEFT_NONE for a in by_job[j["id"]])):
        idle.append(j)  # (pending with nothing left to run: cancelled while it was submitted, or its attempts since)
      if ju.get("state") in JOB_DONE:
        ended.append(j["id"])
        if j["id"] in shell and ju["state"] != "completed":  # (an array waiting for it: on, its steps check their warm-ups)
          try:
            m.sh(f"touch {q(j['dir'])}/{DONE_FILE}\n", timeout=60)
          except Exception as e:
            log.warning(f"job j{j['id']}: {e}")
    if idle:
      ended += self.cancel_idle(m, idle)
    if ended:
      self.changed()
      self.nothing_to_run(m, ended)
      self.attempts_ended(name, ended)
    if early:
      self.changed()
      self.copy_attempts_apart(name, early)

  def cancel_idle(self, m, idle) -> list[int]:
    """Jobs pending in Slurm with nothing left to run (their attempts all cancelled or not run): cancelled (scancel), as
    cancelled here. Their ids."""
    try:
      m.sh(f"scancel {' '.join(shlex.quote(j['job']) for j in idle)}\n", timeout=60)
    except Exception as e:
      log.warning(f"cancelling jobs with nothing left to run: {e}")
      return []
    now = time.time()
    with self.lock:
      for j in idle:
        self.db.execute("UPDATE jobs SET state='cancelled', reason='nothing left to run: its attempts cancelled', finished=? WHERE id=? AND state='queued'", (now, j["id"]))
      self.db.commit()
    return [j["id"] for j in idle]

  def nothing_to_run(self, m, ended) -> None:
    """The warm-up jobs that ended: the repeat tasks waiting for them with nothing left to run are cancelled (their attempts
    not run: the warm-up failed)."""
    waiting = self.q(f"SELECT * FROM jobs WHERE after IN ({','.join('?' * len(ended))}) AND state IN ('queued', 'waiting')", ended)
    if not waiting:
      return
    ids = [j["id"] for j in waiting]
    atts = self.q(f"SELECT * FROM attempts WHERE job IN ({','.join('?' * len(ids))})", ids)
    warm = {a["after"] for a in atts if a["after"]}
    state = {r["id"]: r["state"] for r in self.q(f"SELECT id, state FROM attempts WHERE id IN ({','.join('?' * len(warm))})", sorted(warm))} if warm else {}
    gone, now = [], time.time()
    for j in waiting:
      mine = [a for a in atts if a["job"] == j["id"]]
      if mine and nothing_left(mine, state):
        gone.append(j)
        with self.lock:
          for a in mine:
            if a["state"] not in ATT_FINAL:
              why = f"not run: the warm-up #{a['after']} " + ("did not run" if state.get(a["after"]) in ("not run", "cancelled") else "failed")
              self.db.execute("UPDATE attempts SET state='not run', reason=?, finished=? WHERE id=?", (why, now, a["id"]))
          self.db.execute("UPDATE jobs SET state='cancelled', reason='nothing left to run (its warm-ups failed)', finished=? WHERE id=?", (now, j["id"]))
          self.db.commit()
    slurm = [j["job"] for j in gone if j["job"] and not j["job"].startswith("shell")]
    if slurm:
      try:
        m.sh(f"{{ scancel {' '.join(shlex.quote(x) for x in slurm)}; }}\ntrue\n", timeout=60)
      except Exception as e:
        log.warning(f"cancelling repeat tasks with nothing left to run: {e}")
