"""What each repeat of a study of data points is now (../../docs/plan/40-data-points.md §1): its data points (a point on a
target: values × step script, its build, never run or not), each with its repeats (slots: the first `warmup` the warm-ups,
r1 … after them; one more for each slot an attempt was asked for beyond them: N more), each repeat by its attempts:
collected, failed, not run (why), queued, running, to do, outdated, files missing, never run. One place for all who ask: the
plan of a Run, the Overview, the grid, the results, the command line, Needs attention.

Which attempt counts: of a slot the newest that completed and is as it would run now (or its change accepted), unless not to
count (its own Don't count; its Run not to count and not set to count by itself). A Rerun's attempt so replaces the one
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
TO_COLLECT = ("to do", "failed", "not run", "outdated")  # (what Run… takes by default)
AGAIN = ("collected", "files missing")  # (what Run… takes of the repeats chosen if asked: run again, the new attempt replacing the one that counts once it succeeds)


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
    never: why a rule leaves it out (None: none does), fp: what an attempt of it would run now (point_print), parts: of it, each
    part's (what_parts)}], problems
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
              if s.computed:  # (a computed value that does not work out of the point's values: 12 / 5 does not divide)
                sv.computed_of(dict(p["values"]), partial=True)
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
            what = None if problem else self.point_what(s, t, values, inst)
            out.append({"target": t, "code": c, "variant": v, "key": p["key"], "slug": p["slug"], "values": p["values"], "axes": p["axes"],
                        "step": p["values"].get("step"), "instance": inst, "commit": commit, "problem": problem or (s.step_for(p["values"]["step"], t)["problem"] if p["values"].get("step") else None),
                        "never": never, "fp": what and what_print(what), "parts": what and what_parts(what)})
    if s.script_problem and s.script_problem not in problems:
      problems = [s.script_problem, *problems]
    return out, [*s.when_problems(), *problems]

  @staticmethod
  def point_what(s: Study, target: str, values: dict, instance: str | None) -> dict:
    """What an attempt of a data point runs: its step script (of its machine), setup, input files ([name, fill, text]), the
    study's sbatch options and tasks, the profiler, the build."""
    st, ts = s.step_for(values["step"], target), s.target_settings(target)
    files = []
    for f in s.files:
      if f.get("code") in (None, values.get("code")) and f.get("step") in (None, values["step"]):
        try:
          files.append([f["name"], f["fill"], (s.dir / f["source"]).read_text()])
        except OSError as e:
          files.append([f["name"], f["fill"], f"({e.strerror})"])
    return {"step": st["text"], "setup": ts["setup"], "files": files, "sbatch": ts["sbatch"], "tasks": st["tasks"] or ts["tasks"],
            "profile": ts["profile"], "build": instance}

  def point_print(self, s: Study, target: str, values: dict, instance: str | None) -> str:
    """What an attempt of a data point runs (point_what), as a fingerprint. Another one now than an attempt ran with: it is outdated."""
    return what_print(self.point_what(s, target, values, instance))

  def keep_what(self, s: Study, p: dict) -> dict:
    """What an attempt of the data point p runs, its parts' texts into blobs: its parts (what_parts), for run_env."""
    texts = part_texts(self.point_what(s, p["target"], {**p["values"], "code": p["code"], "variant": p["variant"]}, p["instance"]))
    for k, v in texts.items():
      for x in ([f[2] for f in v] if k == "files" else [v]):
        self.blob_put(x)
    return what_parts_of(texts)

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
    aside = {b["id"]: "of a Run that is not to count" for b in self.q("SELECT id FROM batches WHERE study=? AND counts=0", (s.name,))}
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


# the parts of what an attempt runs (point_what), as its why says them changed
PARTS = {"step": "its step script", "setup": "the setup", "files": "its input files", "sbatch": "the sbatch options", "tasks": "its tasks",
         "profile": "the profiler", "build": "the build it runs"}


def what_print(what: dict) -> str:
  """point_what as a fingerprint."""
  return hashlib.sha256(json.dumps(what, sort_keys=True, default=str).encode()).hexdigest()[:16]


def part_texts(what: dict) -> dict:
  """Each part of point_what as a text (an input file's: its own, of each [name, fill, text]): what blobs keeps of it."""
  return {"step": what["step"] or "", "setup": what["setup"] or "", "files": [[n, fill, text] for n, fill, text in what["files"]],
          **{k: json.dumps(what[k], sort_keys=True, default=str) for k in ("sbatch", "tasks", "profile", "build")}}


def what_parts(what: dict) -> dict:
  """Of each part of point_what its text's hash (blob_hash: blobs has the text by it, once an attempt of it was submitted):
  what an attempt keeps of what it ran (run_env's parts), to say which of them changed and how."""
  return what_parts_of(part_texts(what))


def what_parts_of(texts: dict) -> dict:
  """what_parts of part_texts' texts (each by its hash, as history.py blob_hash)."""
  h = lambda x: hashlib.sha1(x.encode()).hexdigest()  # noqa: E731
  return {k: [[n, fill, h(x)] for n, fill, x in v] if k == "files" else h(v) for k, v in texts.items()}


def parts_changed(then: dict | None, now: dict | None) -> list[str]:
  """Which parts (PARTS) differ between what an attempt ran (run_env's parts) and what it would run now; [] not known."""
  if not then or not now:
    return []
  return [k for k in PARTS if then.get(k) != now.get(k)]


def attempt_print(a) -> str | None:
  """The fingerprint of what an attempt ran (run_env's fp, as submitted)."""
  try:
    return (json.loads(a["run_env"] or "{}") or {}).get("fp")
  except (ValueError, TypeError, AttributeError):
    return None


def attempt_parts(a) -> dict | None:
  """Of what an attempt ran each part's fingerprint (run_env's parts, as submitted; what_parts); None: not kept."""
  try:
    return (json.loads(a["run_env"] or "{}") or {}).get("parts")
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
          [] if same else [f"{PARTS[k]} changed" for k in parts_changed(attempt_parts(a), p.get("parts"))] or before_why(a)
          or ["it ran another step script, setup, input file, sbatch option or build than it would now"])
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
