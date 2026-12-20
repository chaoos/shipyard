"""What each repeat of a study of data points is now (../../docs/plan/40-data-points.md §1): its data points (a point on a
target: values × step script, its build, never run or not), each with its repeats (slots: the first `warmup` the warm-ups,
r1 … after them; one more for each slot an attempt was asked for beyond them: N more), each repeat by its attempts:
collected, failed, not run (why), queued, running, to do, outdated, files missing, never run. One place for all who ask: the
plan of a Collect, the Overview, the grid, the results, the command line, Needs attention.

Which attempt counts: of a slot the newest that completed and is as it would run now (or its change accepted), unless not to
count (its own Don't count; its Collect not to count and not set to count by itself). A Rerun's attempt so replaces the one
that counted once it succeeds; failed, the old one still counts. The others stay, each with why it does not count."""

from __future__ import annotations
import hashlib
import json
from collections import defaultdict
from typing import TYPE_CHECKING

from ..studies import SUBMIT_FAILED
from ..studies.envs import split_multi
from ..studies.when import when_env

if TYPE_CHECKING:
  from ..studies import Study


# an attempt's own state (as following writes it) -> what its repeat is, when it is the newest of the slot
UNDER_WAY = ("waiting", "submitting", "queued", "running")
FAILED = ("failed", "timeout", "oom", "node_fail", "preempted", "lost", SUBMIT_FAILED)  # (its step ran, or its job was refused)
NOT_RUN = ("not run", "cancelled")  # (its step never started: warm-up failed, the job's time ran out, cancelled by you …)
# a repeat's state, and the order the page and the counts give them in
STATES = ("collected", "files missing", "outdated", "failed", "not run", "running", "queued", "to do", "never run")
TO_COLLECT = ("to do", "failed", "not run")  # (what Collect… takes by default)


def attempt_order(a) -> tuple:
  """The order of attempts everywhere: as they were made (their ids)."""
  return (a["id"],)


def point_key(values: dict) -> str:
  """A data point's key: its values (step, code, variant of several, the scaling's, the study's own) as JSON, sorted."""
  return json.dumps({k: values[k] for k in sorted(values)}, sort_keys=True)


class Repeats:
  """Yard: the data points of a study of data points, and what each repeat of them is now."""

  def data_points(self, s: Study) -> tuple[list[dict], list[str]]:
    """Every data point of the study: [{target, code, variant, key, slug, values, axes, step, instance, commit, problem,
    never: why a rule leaves it out (None: none does), fp: what an attempt of it would run now (point_print)}], problems
    (of the study, of its points)."""
    points, problems = s.points()
    out, commits = [], {}
    for c in s.codes:
      for v in s.variants_of[c]:
        sv = s.view(c) if s.multi else s
        mine = [p for p in points if p["axes"].get("code", c) == c and p["axes"].get("variant", v) == v]
        for p in mine:
          problem, commit, inst = p["problem"], None, None
          ref = None
          if not problem:
            try:
              ref = sv.ref_of(p["values"]) if sv.has_ref() else None
              if (c, v, ref) not in commits:
                commits[(c, v, ref)] = self.pin_of(sv, v, ref=ref)[0]
              commit = commits[(c, v, ref)]
              inst = sv.instance(v, p["values"], commit)
            except ValueError as e:
              problem = str(e)
          for t in s.targets_of[c][v]:
            values = {**p["values"], "code": c, "variant": v}
            never = s.never_why(t, when_env(p["values"], code=c, variant=v, branch=ref, target=t))
            out.append({"target": t, "code": c, "variant": v, "key": p["key"], "slug": p["slug"], "values": p["values"], "axes": p["axes"],
                        "step": p["values"].get("step"), "instance": inst, "commit": commit, "problem": problem or (s.step_for(p["values"]["step"], t)["problem"] if p["values"].get("step") else None),
                        "never": never, "fp": None if problem else self.point_print(s, t, values, inst)})
    if s.script_problem and s.script_problem not in problems:
      problems = [s.script_problem, *problems]
    return out, [*s.when_problems(), *problems]

  def point_print(self, s: Study, target: str, values: dict, instance: str | None) -> str:
    """What an attempt of a data point runs, as a fingerprint: its step script (of its machine), setup, input files, the
    study's sbatch options and tasks, the profiler, the build. Another one now than an attempt ran with: it is outdated."""
    st, ts = s.step_for(values["step"], target), s.target_settings(target)
    files = []
    for f in s.files:
      if f.get("code") in (None, values.get("code")) and f.get("step") in (None, values["step"]):
        try:
          files.append([f["name"], f["fill"], (s.dir / f["source"]).read_text()])
        except OSError as e:
          files.append([f["name"], f["fill"], f"({e.strerror})"])
    what = {"step": st["text"], "setup": ts["setup"], "files": files, "sbatch": ts["sbatch"], "tasks": st["tasks"] or ts["tasks"],
            "profile": ts["profile"], "build": instance}
    return hashlib.sha256(json.dumps(what, sort_keys=True, default=str).encode()).hexdigest()[:16]

  def accepted_prints(self, s: Study) -> dict[int, set]:
    """{attempt: {(fingerprint then, now)}}: the changes accepted for each of the study's attempts."""
    out = defaultdict(set)
    for r in self.q("SELECT a.attempt, a.fp_then, a.fp_now FROM attempt_accepted a JOIN attempts t ON t.id = a.attempt WHERE t.study=?", (s.name,)):
      out[r["attempt"]].add((r["fp_then"], r["fp_now"]))
    return out

  def repeat_states(self, s: Study, rows=None, points=None, missing=None) -> dict:
    """The study's repeats now: {points: {(target, key): {point: the data point, slots: [{rep, warm, state, why, attempt: the one
    that counts (else None), newest: its newest attempt, attempts: [ids]}], counts: {state: n}}}, attempts: {id: {key: its data
    point's (None: no longer the study's), rep, current (yes, accepted, outdated; None: not ended or not completed), why,
    counts, aside: why it does not count whatever its tick}}, gone: [ids of attempts of no data point now], counts: {state: n}}.
    rows: the attempts (default: all of the study's); points: data_points; missing: {attempt: [files it misses]}."""
    if points is None:
      points, _ = self.data_points(s)
    if rows is None:
      rows = self.q("SELECT t.*, j.batch FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.study=?", (s.name,))
    aside = {b["id"]: "of a Collect that is not to count" for b in self.q("SELECT id FROM batches WHERE study=? AND counts=0", (s.name,))}
    if missing is None:  # (an output of a completed attempt's step not here: attcopy.py)
      missing = self.attempts_missing(s, rows)
    return slot_states(s, points, rows, self.accepted_prints(s), missing, aside, self.attempts_rebuilt(s, rows))

  def attempts_rebuilt(self, s: Study, rows) -> dict:
    """{attempt: (why, the builds now)} of the completed attempts whose build was built anew since: another build of its
    variant there whose environment differs (built_anew), as of a run (run_outdated)."""
    out, memo = {}, {}
    for a in rows:
      if a["state"] != "completed" or not a.get("build") or not a.get("variant"):
        continue
      k = (a["target"], a["variant"], a["build"])
      if k not in memo:
        code = json.loads(a["point"] or "{}").get("code") or (s.base or s).code
        now = [self.built(c, a["target"], i) for c, i in split_multi(a["variant"]) or [(code, a["variant"])]]
        ids = [b["id"] for b in now] if now and all(now) else None
        memo[k] = ids and self.built_anew([a["build"]], ids) and (
          f"built anew since: build {', '.join(map(str, ids))} (it ran build {a['build']})", ",".join(map(str, ids)))
      if memo[k]:
        out[a["id"]] = memo[k]
    return out


def attempt_print(a) -> str | None:
  """The fingerprint of what an attempt ran (run_env's fp, as submitted)."""
  try:
    return (json.loads(a["run_env"] or "{}") or {}).get("fp")
  except (ValueError, TypeError, AttributeError):
    return None


def exit_text(code) -> str | None:
  """An exit code as Slurm or the shell gives it, in words: 3:0 → exit 3, 0:9 → signal 9; 0 or none: None."""
  ex, _, sig = str(code or "").partition(":")
  return f"exit {ex}" if ex not in ("", "0") else f"signal {sig}" if sig not in ("", "0") else None


def before_why(a) -> list[str]:
  """Why a run of before was outdated, of its attempts (runs/topoints.py: run_env's why)."""
  try:
    why = (json.loads(a["run_env"] or "{}") or {}).get("why") or []
  except (ValueError, TypeError, AttributeError):
    return []
  return [f"before the conversion: {w}" for w in why]


def own_key(a) -> str:
  """An attempt's data point as it ran: its key, with what it was given of values added since (assumed)."""
  if not a.get("assumed"):
    return a["pkey"]
  try:
    return point_key({**json.loads(a["pkey"]), **json.loads(a["assumed"])})
  except (ValueError, TypeError, AttributeError):
    return a["pkey"]


def slot_states(s: Study, points: list[dict], rows, accepted: dict, missing: dict, aside: dict, rebuilt=None) -> dict:
  """repeat_states of these data points and attempts (pure: what the database and the files say is given). rebuilt:
  attempts_rebuilt; a completed attempt's prints: (what it ran, what it would run now), its build in them where it was built
  anew since (Accept as current takes them)."""
  by_point = {(p["target"], p["key"]): p for p in points}
  out_points = {k: {"point": p, "slots": [], "counts": {}} for k, p in by_point.items()}
  attempts, gone, slots = {}, [], defaultdict(lambda: defaultdict(list))
  for a in sorted(rows, key=attempt_order):
    k = (a["target"], own_key(a))
    p = by_point.get(k) or by_point.get((a["target"], a["pkey"]))
    e = attempts[a["id"]] = {"key": p["key"] if p else None, "rep": a["rep"], "current": None, "why": [], "counts": False,
                             "aside": None if a.get("do_count") else aside.get(a.get("batch"))}
    if not p:
      gone.append(a["id"])
      e["why"] = ["no longer in the study"]
      continue
    if a["state"] == "completed":
      fp_then, fp_now, rb = attempt_print(a), p["fp"], (rebuilt or {}).get(a["id"])
      same = fp_then == fp_now
      if rb and fp_then and fp_now:
        fp_then, fp_now = f"{fp_then}@{a['build']}", f"{fp_now}@{rb[1]}"
      e["prints"] = (fp_then, fp_now)
      if fp_now is None or fp_then is None:
        e["current"], e["why"] = "outdated", ["what it would run now is not known" if fp_now is None else "what it ran is not known"]
      elif fp_then == fp_now:
        e["current"] = "yes"
      elif (fp_then, fp_now) in accepted.get(a["id"], set()):
        e["current"] = "accepted"
      else:
        e["current"], e["why"] = "outdated", ([rb[0]] if rb else []) + (
          [] if same else before_why(a) or ["it ran another step script, setup, input file, sbatch option or build than it would now"])
    e["missing"] = list(missing.get(a["id"]) or [])
    e["counts"] = a["state"] == "completed" and e["current"] in ("yes", "accepted") and not a.get("dont_count") and not e["aside"]
    slots[(p["target"], p["key"])][a["rep"]].append(a)
  counts = dict.fromkeys(STATES, 0)
  for k, o in out_points.items():
    p, have = o["point"], slots.get(k, {})
    n = max([s.repeats, *(r for r, xs in have.items() if xs)])
    for rep in range(1, n + 1):
      xs = have.get(rep, [])
      newest = xs[-1] if xs else None
      done = next((a for a in reversed(xs) if attempts[a["id"]]["counts"]), None)
      x = {"rep": rep, "warm": rep <= s.warmup, "attempt": done["id"] if done else None, "newest": newest["id"] if newest else None,
           "attempts": [a["id"] for a in xs], "state": None, "why": None}
      if done:
        x["state"] = "files missing" if attempts[done["id"]]["missing"] else "collected"
        if newest is not done and newest["state"] in UNDER_WAY:  # (a Rerun under way: it counts still)
          x["why"] = f"#{newest['id']} {newest['state']} (a rerun)"
      elif newest is None:
        x["state"], x["why"] = ("never run", p["never"]) if p["never"] else ("to do", None)
      else:
        e, st = attempts[newest["id"]], newest["state"]
        if st in UNDER_WAY:
          x["state"] = "running" if st == "running" else "queued"
          x["why"] = newest.get("reason")
        elif st == "completed" and e["current"] == "outdated":
          x["state"], x["why"] = "outdated", "; ".join(e["why"])
        elif st == "completed":  # (not to count)
          x["state"] = "never run" if p["never"] else "to do"
          x["why"] = f"#{newest['id']} " + (e["aside"] or "not to count")
        elif st in NOT_RUN:
          x["state"], x["why"] = "not run", newest.get("reason") or ("cancelled" if st == "cancelled" else None)
        elif st in FAILED:
          x["state"] = "failed"
          x["why"] = newest.get("error") or ("submission failed" if st == SUBMIT_FAILED else newest.get("reason")) or exit_text(newest.get("exit_code")) or st
        else:  # (a state not known here: as failed, said)
          x["state"], x["why"] = "failed", st
        if p["never"] and x["state"] in TO_COLLECT:
          x["state"], x["why"] = "never run", p["never"]
      o["slots"].append(x)
      o["counts"][x["state"]] = o["counts"].get(x["state"], 0) + 1
      counts[x["state"]] += 1
  return {"points": out_points, "attempts": attempts, "gone": gone, "counts": {k: v for k, v in counts.items() if v}}
