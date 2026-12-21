"""The runs of a study converted to step scripts (studies/tosteps.py) as jobs and attempts (docs/plan/40-data-points.md §7):
each run a job (its batch the Collect of the same number); each of its points × the step scripts of its code an attempt,
its slot the run's place (a tuning launch: the warm-up), its state what Slurm or its capture said of that launch (the
run's steps, runs/steps.py), else what the run says; current then, current now (an outdated one stays so, with its reason
of before). Its directory: the point's directory of the run; several steps' attempts in one (studies 1, 4): each its own
here, with hard links of the files its outputs and extracts match (the rest stays the job's). On the machines nothing moves.
Worked out first (runs_as_attempts), then written in one transaction (write_attempts), then the links (link_attempts: one
attempt at a time, again if cut short)."""

from __future__ import annotations
import fnmatch
import json
import os
import re
import shutil
import sqlite3
import time
import tomllib
from pathlib import Path

from ..common import log
from ..studies import SUBMIT_FAILED, Study
from ..studies.tosteps import convert_study, toml_diff
from ..studies.form import study_toml
from ..studies.script import run_dir_name
from ..studies.keys import STD_FILES
from ..studies.values import col_of, point_values, row_points
from .helpers import UNDER_WAY
from .repeats import point_key
from .steps import SAY

SLURM = {"COMPLETED": "completed", "FAILED": "failed", "TIMEOUT": "timeout", "OUT_OF_MEMORY": "oom", "NODE_FAIL": "node_fail",
         "PREEMPTED": "preempted", "CANCELLED": "cancelled", "BOOT_FAIL": "failed", "DEADLINE": "timeout"}
JOB_COLS = ("study", "target", "batch", "kind", "job", "dir", "state", "reason", "est_start", "queued", "submitted", "started", "finished",
            "exit_code", "nodelist", "nnodes", "elapsed", "node_hours", "error", "settings", "old_run")
ATTEMPT_COLS = ("study", "target", "pkey", "slug", "point", "rep", "warm", "seq", "variant", "build", "state", "reason", "exit_code",
                "started", "finished", "elapsed", "node_hours", "dir", "local", "run_env", "settings", "computed", "metrics", "problems",
                "error", "dont_count", "do_count", "assumed", "asked", "fetched", "copied", "copied_at", "times")
PH = re.compile(r"\{[^{}]*\}")
BEFORE = ".before-points"  # (the backups: the database once, study.toml and its job scripts)


def step_rows(rows: list[dict], slugs: set, alone: str) -> dict[str, list[dict]]:
  """A run's job steps by the point they were of ('PROG in SLUG'; a run of one point: alone), in order; not a launch (the
  batch script, a step of a tool): left out."""
  out: dict = {}
  for x in sorted(rows, key=lambda x: x["n"]):
    if x["job_step"] == "batch" or x["what"] in (None, "batch"):
      continue
    prog, _, slug = x["what"].partition(" in ")
    words = prog.split()
    slug = slug.strip() or alone
    if words and slug in slugs:
      out.setdefault(slug, []).append({**x, "program": os.path.basename(words[-1])})
  return out


def matched(launches: list[dict], rows: list[dict]) -> list[dict | None]:
  """Each launch's job step: as many as launches, in their order; else the next of its program, then those of a program
  no launch has (env …: what the launcher's options began with) in order for the launches left."""
  if len(rows) == len(launches):
    return list(rows)
  out, at = [], 0
  for ln in launches:
    k = next((i for i in range(at, len(rows)) if rows[i]["program"] == ln["program"]), None)
    out.append(rows[k] if k is not None else None)
    if k is not None:
      at = k + 1
  progs = {ln["program"] for ln in launches}
  rest = iter([x for x in rows if x["program"] not in progs])
  return [x if x is not None else next(rest, None) for x in out]


def step_state(x: dict) -> tuple[str, str | None]:
  """(state, reason) of a job step as Slurm or its capture said it. One Slurm calls cancelled that had started: it ran, and
  failed (a program that aborts, SIGABRT, is cancelled to Slurm): not cancelled, which is a repeat that never started now."""
  if x["state"] is None:
    return "failed", "it did not end"
  st = SLURM.get(str(x["state"]).split()[0], "failed")
  code, _, sig = str(x["exit"] or "0").partition(":")
  if st == "completed" and code not in ("", "0"):
    return "failed", f"exit {x['exit']}"
  if st == "cancelled" and x.get("started"):
    return "failed", killed_by(sig)
  return st, (f"exit {x['exit']}" if st == "failed" and x["exit"] else None)


SIGNALS = {"4": "SIGILL", "6": "SIGABRT", "7": "SIGBUS", "8": "SIGFPE", "9": "SIGKILL", "11": "SIGSEGV", "15": "SIGTERM"}
CRASHES = ("4", "6", "7", "8", "11")  # (the program's own: an assertion, a bad address, …)


def killed_by(sig: str) -> str:
  """Why a step Slurm said was cancelled after it started ended, by the signal that ended it."""
  name = f"signal {sig}" + (f" ({SIGNALS[sig]})" if sig in SIGNALS else "")
  if sig in CRASHES:
    return f"it crashed: {name}"
  return f"cancelled while it ran: {name}" if sig not in ("", "0") else "cancelled while it ran"


NOT_RAN = ("not run", "cancelled", SUBMIT_FAILED)
FIXED = "1"  # (fix_converted: the attempts of a conversion of before put right, once)


def own_problems(problems: list, others: set, state: str) -> list:
  """The problems of a run's point that are an attempt's: not of another step's values; of one that did not complete, only
  its copy back's (a value not found in the files of one that failed: what its failure says already)."""
  out = [x for x in problems if not (isinstance(x, str) and x.split(":", 1)[0] in others)]
  return out if state == "completed" else [x for x in out if isinstance(x, str) and x.startswith("collect:")]


def glob_of(path: str) -> str:
  """An output's or extract's path as a pattern of files: placeholders any text, {point_dir}/ off."""
  return PH.sub("*", re.sub(r"^\{(?:point|run)_dir\}/", "", path))


def without_step(slug: str, step: str) -> str:
  """A data point's name as its point's of before: step=NAME off."""
  for x in (f"step={step}_", f"_step={step}", f"step={step}"):
    if x in slug:
      return slug.replace(x, "", 1)
  return slug


class ToPoints:
  """Yard: a study's runs as jobs and attempts (study convert)."""

  def runs_as_attempts(self, old: Study, new: Study, conv: dict, rows=None) -> dict:
    """What the runs of old (the study as it was) are in new (converted by conv: convert_study): {jobs: [rows], attempts:
    [rows, with job: the index of its job, link: files to link into its own directory (None: it uses the run's)],
    accepted: [(attempt index, fp_then, fp_now)], counts: {state: n}, problems}."""
    if rows is None:
      rows = self.q("SELECT * FROM runs WHERE study=? ORDER BY id", (old.name,))
    states = self.run_states(old, rows)
    points, _ = self.data_points(new)
    by_slug = {(p["target"], p["step"], without_step(p["slug"], p["step"])): p for p in points}
    by_key = {(p["target"], p["key"]): p for p in points}
    extra = new.warmup - old.warmup  # (a tuning launch made a warm-up: each slot of before one later)
    accepted = self.accepted_changes(old.name)
    rs = {}
    for x in self.q("SELECT * FROM run_steps WHERE run IN (SELECT id FROM runs WHERE study=?)", (old.name,)):
      rs.setdefault(x["run"], []).append(x)
    jobs, attempts, acc, problems = [], [], [], []
    for r in rows:
      st = states.get(r["id"]) or {"points": {}, "current": None, "why": []}
      jobs.append({**{k: r.get(k) for k in JOB_COLS if k in r}, "kind": "run", "old_run": r["id"]})
      subs = row_points(r) or [{"slug": r["slug"], "values": point_values(r), "metrics": json.loads(r["metrics"] or "{}"),
                                "problems": json.loads(r["problems"] or "[]")}]
      many = row_points(r) is not None
      unit = next((j for j, job in enumerate(old.data.get("job") or []) if r["target"] in (job.get("machines") or [])
                   or r["target"].split("%", 1)[0] in (job.get("machines") or [])), None)
      launches = conv["launches"].get(unit) or conv["launches"].get(None) or []
      by_point = step_rows(rs.get(r["id"], []), {x["slug"] for x in subs}, r["slug"])
      known = bool(rs.get(r["id"]))  # (Slurm or its captures said of its steps)
      ran = {x["program"] for xs in by_point.values() for x in xs}  # (a completed run's programs: one never among them was not in its job script then)
      builds = json.loads(r["builds"] or "null") or {}
      local = old.runs_dir / run_dir_name(r["target"]) / r["slug"] / str(r["id"])
      assumed = json.loads(r["assumed"] or "null") or {}
      for sub in subs:
        values = {**sub["values"], **assumed}
        code = values.get("code") or (old.codes[0] if len(old.codes) == 1 else None)
        mine = [ln for ln in launches if ln["code"] in (None, code)]
        made = matched(mine, by_point.get(sub["slug"], []))
        x = st["points"].get(sub["slug"]) or {}
        steps_here = {ln["step"] for ln in mine if ln["step"]}
        for i, (ln, row) in enumerate(zip(mine, made)):
          name = next((y["step"] for y in mine[i + 1:] if y["step"]), None) if ln["tune"] else ln["step"]
          if name is None or not row and known and r["state"] == "completed" and ln["program"] not in ran:
            continue
          state, reason = self.attempt_state(r, row, known, len(subs) == 1 and len(mine) == 1)
          was = x.get("key") or (None if many else r["pkey"])  # (its point's key of before: the study's then, step added)
          p = by_key.get((r["target"], point_key({**json.loads(was), "step": name}))) if was else None
          p = p or by_slug.get((r["target"], name, sub["slug"]))
          slot = 1 if ln["tune"] else (x.get("rep") or r["rep"]) + extra
          warm = 1 if ln["tune"] or x.get("warm") or (not x.get("rep") and r["warm"]) else 0
          fp, env = None, {}
          if p and st["current"] in ("yes", "files missing"):
            fp = p["fp"]
          elif p and st["current"] == "accepted":
            fp = f"run:{r['id']}"
            acc.append((len(attempts), fp, p["fp"]))
          else:
            fp, env = f"run:{r['id']}", {"why": st.get("why") or []}
          off = json.loads(str(r["dont_count"])) if r["dont_count"] else None
          on = json.loads(str(r["do_count"])) if r["do_count"] else None
          others = {col_of(e) for e in new.extract if e.get("step") not in (None, name)} - \
                   {col_of(e) for e in new.extract if e.get("step") in (None, name)}  # (of another step only: not this one's)
          here = local / sub["slug"] if many else local
          link = None
          if len(steps_here) > 1:
            pats = [glob_of(o["path"]) for o in new.outputs if o.get("step") in (None, name)] + \
                   [glob_of(e["file"]) for e in new.extract if e.get("step") in (None, name) and e.get("file")]  # (its own, and of every step)
            link = {"src": str(here), "patterns": list(dict.fromkeys(pats)), "std": str(local)}  # (the job's stdout, stderr: its too)
          started = row["started"] if row else None if many or len(mine) > 1 else r["started"]
          finished = row["finished"] if row else None if many or len(mine) > 1 else r["finished"]
          elapsed = finished - started if started and finished else None
          nodes = (row or {}).get("nodes") or r["nnodes"]
          attempts.append({
            "job": len(jobs) - 1, "link": link, "study": new.name, "target": r["target"],
            "pkey": p["key"] if p else point_key({**values, "step": name}), "slug": p["slug"] if p else f"step={name}_{sub['slug']}",
            "point": json.dumps(p["values"] if p else {**values, "step": name}), "rep": slot, "warm": warm,
            "seq": sum(1 for a in attempts if a["job"] == len(jobs) - 1), "variant": r["variant"],
            "build": builds.get(code, r["build"]) if builds else r["build"], "state": state, "reason": reason,
            "exit_code": row["exit"] if row else r["exit_code"] if not many and len(mine) == 1 else None,
            "started": started, "finished": finished, "elapsed": elapsed,
            "node_hours": elapsed * nodes / 3600 if elapsed and nodes else None,
            "dir": (r["run_dir"] + "/" + sub["slug"] if many else r["run_dir"]) if r["run_dir"] else None,
            "local": None if link else str(here.relative_to(new.dir)) if here.is_relative_to(new.dir) else str(here),
            "run_env": json.dumps({"fp": fp, **env}), "settings": r["settings"],
            "computed": json.dumps(sub["computed"]) if sub.get("computed") else r.get("computed"),
            "metrics": json.dumps({} if state in NOT_RAN else {k: v for k, v in (sub.get("metrics") or {}).items() if k not in others}),
            "problems": json.dumps(own_problems(sub.get("problems") or [], others, state)), "error": r["error"] if state == r["state"] else None,
            "dont_count": int(off == 1 or isinstance(off, list) and sub["slug"] in off),
            "do_count": int(on == 1 or isinstance(on, list) and sub["slug"] in on) or None,
            "assumed": r["assumed"], "asked": r["asked"], "fetched": r["fetched"],
            **self.copied_of(r, sub["slug"] if many else None, link)})
    counts: dict = {}
    for a in attempts:
      counts[a["state"]] = counts.get(a["state"], 0) + 1
    return {"jobs": jobs, "attempts": attempts, "accepted": acc, "counts": counts, "problems": problems}

  @staticmethod
  def attempt_state(r, row, known: bool, alone: bool) -> tuple[str, str | None]:
    """(state, reason) of an attempt: its job step's; a run cancelled before it started: not run; one whose other steps
    Slurm or its captures told of: not run; else the run's (one point, one launch; a completed run), said as not known."""
    if row:
      return step_state(row)
    if r["state"] == SUBMIT_FAILED:
      return SUBMIT_FAILED, r["reason"]
    if not r["started"] and r["state"] != "completed":  # (a completed one of before kept no start: it ran)
      return "not run", SAY.get(r["state"], r["state"])
    if known:  # (Slurm or its captures told of the others)
      return "not run", "no job step of it ran" if r["state"] == "completed" else f"the job ended before it ({SAY.get(r['state'], r['state'])})"
    if r["state"] == "cancelled":  # (it had started: it ran, and was ended)
      return "failed", killed_by(str(r["exit_code"] or "").partition(":")[2])
    if alone or r["state"] == "completed":
      return r["state"], r["reason"]
    return r["state"], f"the run {SAY.get(r['state'], r['state'])}: which of its steps is not known"

  @staticmethod
  def copied_of(r, sub: str | None, link: dict | None) -> dict:
    """What of the run's files copied back are the attempt's: its point's (sub/ off), those its links match."""
    out = {"copied_at": r.get("copied_at")}
    for k in ("copied", "times"):
      try:
        d = json.loads(r.get(k) or "null")
      except ValueError:
        d = None
      if not isinstance(d, dict):
        out[k] = None
        continue
      std = {p: v for p, v in d.items() if p in STD_FILES} if link else {}
      if sub:
        d = {p[len(sub) + 1:]: v for p, v in d.items() if p.startswith(sub + "/")}
      if link:
        d = {**std, **{p: v for p, v in d.items() if any(fnmatch.fnmatchcase(p, g) for g in link["patterns"])}}
      out[k] = json.dumps(d)
    return out

  def write_attempts(self, name: str, plan: dict) -> list[int]:
    """The plan's jobs and attempts in the database, in one transaction; the study's batches its Collects. The attempts' ids."""
    ids = []
    with self.lock:
      try:
        jobs = []
        for j in plan["jobs"]:
          cols = [k for k in JOB_COLS if k in j]
          jobs.append(self.db.execute(f"INSERT INTO jobs ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [j[k] for k in cols]).lastrowid)
        for a in plan["attempts"]:
          cols = [k for k in ATTEMPT_COLS if k in a]
          ids.append(self.db.execute(f"INSERT INTO attempts (job, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})",
                                     [jobs[a["job"]], *(a[k] for k in cols)]).lastrowid)
        self.db.executemany("INSERT OR IGNORE INTO attempt_accepted (attempt, fp_then, fp_now, at) VALUES (?, ?, ?, strftime('%s', 'now'))",
                            [(ids[i], then, now) for i, then, now in plan["accepted"]])
        self.db.execute("UPDATE batches SET kind='collect' WHERE study=?", (name,))
        self.old_times(f"IN ({','.join('?' * len(ids))})", ids)
        self.db.commit()
      except BaseException:
        self.db.rollback()
        raise
    self.rows_anew()
    self.tell()
    return ids

  @staticmethod
  def link_attempts(new: Study, plan: dict, ids: list[int]) -> int:
    """Each attempt of a directory of several steps: its own here (runs/TARGET/SLUG/ID), with hard links of the files of its
    outputs and extracts (its step's and every step's) and of the job's stdout and stderr; done again it links what is not
    there yet. How many files linked."""
    n = 0
    for a, aid in zip(plan["attempts"], ids):
      if not a["link"] or aid is None:
        continue
      src, dest = Path(a["link"]["src"]), new.runs_dir / run_dir_name(a["target"]) / a["slug"] / str(aid)
      if not src.is_dir():
        continue
      wanted = [(Path(a["link"]["std"]) / x, x) for x in STD_FILES] if a["link"].get("std") else []  # (the job's stdout, stderr)
      for f in sorted(src.rglob("*")):
        rel = f.relative_to(src).as_posix()
        if any(fnmatch.fnmatchcase(rel, g) for g in a["link"]["patterns"]):
          wanted.append((f, rel))
      for f, rel in wanted:
        to = dest / rel
        if not f.is_file() or to.exists():
          continue
        to.parent.mkdir(parents=True, exist_ok=True)
        os.link(f, to)
        n += 1
    return n

  def convert_to_points(self, name: str, write: bool = False) -> dict:
    """study convert: the study as a study of data points: {diff: of study.toml, notes, problems, counts: its attempts by
    state, jobs, attempts, refused: why it is not converted (None), done, linked}. write: backups first (the database once,
    study.toml and its job scripts), then the jobs and attempts in one transaction, study.toml, the links; again after it
    was cut short: what is not done yet."""
    s = self.study(name)
    backup = s.path.with_name(s.path.name + BEFORE)
    converted = bool(self.q("SELECT 1 FROM jobs WHERE study=? AND old_run IS NOT NULL LIMIT 1", (name,)))
    if s.data_points:
      if not (converted and backup.exists()):
        return {"refused": f"{name} is a study of data points already", "diff": "", "notes": [], "problems": [], "counts": {}}
      old, new = Study(backup, self.config()), s  # (cut short after study.toml: the links left)
      old.name = name
    else:
      old, new = s, None
    text = old.path.read_text()
    conv = convert_study(old.dir, tomllib.loads(text))
    out = {"diff": "", "notes": conv["notes"], "problems": conv["problems"], "counts": {}, "jobs": 0, "attempts": 0, "refused": None, "done": False}
    if conv["data"] is None:
      return {**out, "refused": "; ".join(conv["problems"])}
    tmp = old.dir / ".study.points.toml"
    try:
      tmp.write_text(study_toml(conv["data"]))
      first = Study(tmp, self.config())
    except (OSError, ValueError) as e:
      return {**out, "refused": f"the converted study: {e}"}
    finally:
      tmp.unlink(missing_ok=True)
    first.name = name
    plan = self.runs_as_attempts(old, first, conv)
    took = {}  # (each step's longest of before: its time × 2)
    for a in plan["attempts"]:
      if a["state"] == "completed" and a["elapsed"]:
        step = json.loads(a["point"]).get("step")
        took[step] = max(took.get(step, 0), a["elapsed"])
    conv = convert_study(old.dir, tomllib.loads(text), took)
    after = study_toml(conv["data"])
    out.update(diff=toml_diff(text, after), notes=conv["notes"], counts=plan["counts"], jobs=len(plan["jobs"]), attempts=len(plan["attempts"]))
    busy = self.q(f"SELECT count(*) n FROM runs WHERE study=? AND (state IN ({','.join('?' * len(UNDER_WAY))}) OR copying IS NOT NULL "
                  "OR fetching IS NOT NULL)", (name, *UNDER_WAY))[0]["n"]
    if busy and not converted:
      out["refused"], out["busy"] = f"{busy} of its runs under way (or being copied back): when they ended (or are cancelled)", busy
    if not write or out["refused"]:
      return out
    if not converted:
      self.backup_db()
      for rel in [old.data.get("script") or "job.sbatch", *(j.get("script") for j in old.data.get("job") or [] if isinstance(j.get("script"), str))]:
        f = old.dir / rel
        if f.is_file() and not f.with_name(f.name + BEFORE).exists():
          shutil.copy2(f, f.with_name(f.name + BEFORE))
      if not backup.exists():
        shutil.copy2(old.path, backup)
      ids = self.write_attempts(name, plan)
    else:  # (written before: its ids, by the job of each run and its place there)
      have = {(x["old_run"], x["seq"]): x["id"] for x in self.q(
        "SELECT j.old_run, t.seq, t.id FROM attempts t JOIN jobs j ON j.id = t.job WHERE t.study=? AND j.old_run IS NOT NULL", (name,))}
      ids = [have.get((plan["jobs"][a["job"]]["old_run"], a["seq"])) for a in plan["attempts"]]
    summary = f"converted to step scripts: {len(plan['jobs'])} runs → {len(plan['attempts'])} attempts"
    detail, said = {"counts": plan["counts"], "backup": backup.name}, []
    if new is None:
      with self.history_hold("studies", name):  # (its version the conversion's event: not one changed outside shipyard)
        self.history_sync("studies", name)
        with self.event_as("convert", "you", summary, detail) as said:
          part = s.path.with_name(f".{s.path.name}.converting")
          part.write_text(after)
          part.replace(s.path)
          self.history_saved("studies", name, "convert")
      new = Study(s.path, self.config())
    out["linked"] = self.link_attempts(new, plan, ids)
    out["done"], out["again"] = True, converted
    self.changed()
    try:  # (results.csv as a study of data points' now: its attempts' columns)
      self.write_results(new)
    except Exception as e:
      log.warning(f"study {name}: its results: {e}")
    if not converted and not said:  # (no version written: an event of its own)
      self.event("convert", "study", name, summary, detail=detail)
    return out

  def convert_left(self) -> list[dict]:
    """At start (serve, the command line): every study of the old kind (a job script) converted, as Convert… does (backups
    first); its runs still under way failed ("under way when it was converted": they are not followed any more). [{study,
    done, refused, attempts, stopped, new: its refusal not said before}] of each one there was; one that cannot be (its study.toml does not convert): said, it stays
    as it is (to put right in its file, then converted at the next start), its runs untouched; why: a warning when it
    is new (else at debug only: the page's banner says it)."""
    out = []
    try:
      studies = self.studies()
    except Exception as e:  # (the configuration does not read: nothing converted now)
      log.warning(f"studies not converted: {e}")
      return out
    for name, s in studies.items():
      if not hasattr(s, "data_points") or s.data_points:
        continue
      n = 0
      try:
        r = self.convert_to_points(name)  # (would it: else its runs stay as they are)
        if r.get("refused") and not r.get("busy"):
          raise ValueError(r["refused"])
        now = time.time()
        with self.lock:
          n = self.db.execute(f"UPDATE runs SET state='failed', error='under way when it was converted', finished=COALESCE(finished, ?) "
                              f"WHERE study=? AND state IN ({','.join('?' * len(UNDER_WAY))})", (now, name, *UNDER_WAY)).rowcount
          self.db.execute("UPDATE runs SET copying=NULL, fetching=NULL WHERE study=? AND (copying IS NOT NULL OR fetching IS NOT NULL)", (name,))
          self.db.commit()
        r = self.convert_to_points(name, write=True)
      except Exception as e:
        r = {"done": False, "refused": str(e), "attempts": 0}
      out.append({"study": name, "done": bool(r.get("done")), "refused": r.get("refused"), "attempts": r.get("attempts", 0), "stopped": n if r.get("done") else 0})
      if r.get("done"):
        log.info(f"study {name}: converted to data points ({r.get('attempts', 0)} attempts; {n} runs under way failed)" if n else
                 f"study {name}: converted to data points ({r.get('attempts', 0)} attempts)")
        self.x("DELETE FROM settings WHERE key=?", (f"unconverted:{name}",))
      else:
        said = f"study {name}: not converted to data points: {r.get('refused')}"
        if self.setting(f"unconverted:{name}") != r.get("refused"):  # (said once: not again at each command)
          log.warning(said)
          self.set_setting(f"unconverted:{name}", r.get("refused"))
          out[-1]["new"] = True
        else:
          log.debug(said)
    try:
      self.fix_converted()
    except Exception as e:  # (said, and tried again at the next start)
      log.warning(f"the attempts of studies converted before: not put right: {e}")
    if out:
      self.changed()
    return out

  def conversion_notes(self, name: str) -> dict | None:
    """How a study was converted to data points, worked out again from its backups (study.toml.before-points, its job
    scripts'): {at: when (the backup's time), notes, problems (as Convert… said them: some may be put right since), diff (of
    study.toml then and now)}; None: not a converted one."""
    s = self.study(name)
    backup = s.path.with_name(s.path.name + BEFORE)
    if not s.data_points or not backup.is_file():
      return None
    text = backup.read_text()
    conv = convert_study(s.dir, tomllib.loads(text), backups=True)
    return {"at": backup.stat().st_mtime, "notes": conv["notes"], "problems": conv["problems"], "diff": toml_diff(text, s.path.read_text())}

  def conversion_problems(self, s: Study) -> int | None:
    """How many problems the conversion of a study said (conversion_notes; kept by its backup's time); None: not converted."""
    backup = s.path.with_name(s.path.name + BEFORE)
    try:
      stamp = (str(backup), backup.stat().st_mtime_ns)
    except OSError:
      return None
    memo = self.__dict__.setdefault("_conv_probs", {})
    if memo.get(s.name, (None,))[0] != stamp:
      try:
        conv = convert_study(s.dir, tomllib.loads(backup.read_text()), backups=True)
        memo[s.name] = (stamp, len(conv["problems"]))
      except (OSError, ValueError):
        memo[s.name] = (stamp, 0)
    return memo[s.name][1]

  def old_times(self, which: str, args) -> None:
    """The history of attempts converted (which: SQL of their ids) at the times of their runs, not the conversion's: asked
    when its job was, its state when it ended (or started). Under the lock, not committed."""
    self.db.execute(f"""UPDATE attempt_events SET at = COALESCE((SELECT COALESCE(j.queued, j.submitted, j.started, t.started) FROM attempts t
      JOIN jobs j ON j.id = t.job WHERE t.id = attempt_events.attempt), at) WHERE what = 'asked' AND attempt {which}""", args)
    self.db.execute(f"""UPDATE attempt_events SET at = COALESCE((SELECT COALESCE(t.finished, t.started) FROM attempts t
      WHERE t.id = attempt_events.attempt), at) WHERE what NOT IN ('asked', 'running') AND attempt {which} AND seen = (SELECT min(e.seen)
      FROM attempt_events e WHERE e.attempt = attempt_events.attempt)""", args)

  def fix_converted(self) -> int:
    """Once: the attempts of studies converted before the conversion did these (FIXED): one Slurm said was cancelled
    that had started failed (it ran: cancelled is one that never started now), the problems of one that did not complete
    only its copy back's, none of another step's values, no values of one that never ran; their history at the times of
    their runs. How many changed."""
    if self.setting("points_fixed") == FIXED:
      return 0
    rows = self.q("SELECT t.id, t.study, t.state, t.exit_code, t.started, t.point, t.problems, t.metrics FROM attempts t "
                  "JOIN jobs j ON j.id = t.job WHERE j.old_run IS NOT NULL")
    others: dict = {}
    for name in {r["study"] for r in rows}:
      try:
        s = self.study(name)
      except Exception:  # (gone, or it does not read: its own values only)
        continue
      ex = getattr(s, "extract", [])
      for st in {e.get("step") for e in ex} | {x["name"] for x in getattr(s, "steps", [])}:
        others[(name, st)] = {col_of(e) for e in ex if e.get("step") not in (None, st)} - {col_of(e) for e in ex if e.get("step") in (None, st)}
    n, failed = 0, []
    with self.lock:
      try:
        for r in rows:
          state, reason = r["state"], None
          if state == "cancelled" and r["started"]:
            state, reason = "failed", killed_by(str(r["exit_code"] or "").partition(":")[2])
            failed.append(r["id"])
          step = (json.loads(r["point"] or "{}") or {}).get("step")
          probs = own_problems(json.loads(r["problems"] or "[]"), others.get((r["study"], step), set()), state)
          metrics = "{}" if state in NOT_RAN else r["metrics"]
          if state != r["state"] or probs != json.loads(r["problems"] or "[]") or metrics != r["metrics"]:
            n += 1
            self.db.execute("UPDATE attempts SET state=?, reason=COALESCE(?, reason), problems=?, metrics=? WHERE id=?",
                            (state, reason, json.dumps(probs), metrics, r["id"]))
        if failed:  # (its cancelled of the conversion: failed now, said by the trigger when it ended)
          self.db.execute(f"DELETE FROM attempt_events WHERE what='cancelled' AND attempt IN ({','.join('?' * len(failed))})", failed)
        self.old_times("IN (SELECT t.id FROM attempts t JOIN jobs j ON j.id = t.job WHERE j.old_run IS NOT NULL)", ())
        self.db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('points_fixed', ?)", (FIXED,))
        self.db.commit()
      except BaseException:
        self.db.rollback()
        raise
    if n:
      log.info(f"{n} attempts of studies converted before put right ({len(failed)} cancelled after they started: failed)")
      self.rows_anew()
      self.changed()
    return n

  def backup_db(self) -> Path:
    """The database as it was before the first study was converted (once): shipyard.sqlite.before-points."""
    to = self.dir / f"shipyard.sqlite{BEFORE}"
    if not to.exists():
      part = to.with_name(to.name + ".part")
      dst = sqlite3.connect(part)
      try:
        with self.lock:
          self.db.backup(dst)
      finally:
        dst.close()
      part.replace(to)
    return to
