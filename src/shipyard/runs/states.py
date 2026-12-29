"""What each run of a study is now: its point, whether it is current, whether it counts, its place (r1, r2 …) and
whether it is the warm-up. One place for all who ask: the plan, the results, the badges, the command line."""

from __future__ import annotations
import json
import time
from collections import defaultdict
from typing import TYPE_CHECKING

from ..common import batch_kind
from ..params import split_instance, value_text
from ..studies import (ALWAYS_COLLECT, FINAL, PROFILERS, STD_FILES, build_id, collect_globs, dirs_stamp, file_pattern, glob_re, listing_cache,
                       path_matches, point_dir_of, point_rows, run_files, split_multi)
from ..studies.values import point_values, row_points
from .helpers import UNDER_WAY, code_of, ran_profiled, reports_left

if TYPE_CHECKING:
  from ..studies import Study


def run_order(r) -> tuple:
  """The order of runs everywhere: as they were submitted (an id alone does not tell: runs of before)."""
  return (r["queued"] or 0, r["id"])


def to_accept(r, e) -> bool:
  """Whether the change since a run (its row, run_states: e) ran can be accepted: not of one of which it is not known which
  point it is of (short), nor of one that ended without completing: it does not count either way."""
  return e["current"] == "outdated" and not e["short"] and r["state"] in (*UNDER_WAY, "completed")


def key_values(key) -> tuple[dict, str]:
  """(the values of a point's key, what comes after them in it)."""
  try:
    v, n = json.JSONDecoder().raw_decode(str(key or "{}"))
  except ValueError:
    return {}, str(key)
  return (v, str(key or "{}")[n:]) if isinstance(v, dict) else ({}, str(key))


def copy_failed(problem: str) -> bool:
  """Whether a problem of a run is that its copy back failed (nothing of it is here), not that some file could not be read."""
  return problem.startswith("collect: ") and not problem.startswith("collect: not copied back")


# (why a file is missing that a Fetch would say again)
NO_USE = ("not there", "directory gone", "changed after this ", "may be another ")  # (… run, … attempt's)


def fetchable(missing: list[dict]) -> bool:
  """Whether Fetch could copy back one of the files a run misses (missing_files), as far as is known."""
  return any(not x["why"].startswith(NO_USE) for x in missing)


LEAD = {"code", "variant", "run_group"}  # (of a point: what a run's own build says)


def own_names(r) -> set:
  """The names a run (row) has a value of itself: of its point, and of those of a run of several points."""
  return set(key_values(r["pkey"])[0]) | {k for x in json.loads(r["points"] or "null") or [] for k in x["values"]}


def own_value(values, v):
  """One of the values that is v, or reads as it (2 and "2", 2 and 2.0); else v."""
  num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)  # noqa: E731
  return next((a for a in values if a == v and num(a) == num(v)), None) or next((a for a in values if value_text(a) == value_text(v) or num(a) and num(v) and a == v), v)


class States:
  """Yard: what each run of a study is now."""

  def run_states(self, s: Study, rows=None, runs=None) -> dict[int, dict]:
    """Each run of the study (rows of runs; default: all of them, in the order run_order) as it is now: {id: {
    run: the run of the plan (runs_of: runs) that is its point now (None: none), point: that point, with the run's
      own name and, of a run of several points, its own points (their names; key None: no longer the study's), instance
      (the builds it would run now), problem,
    lacks: {name: what it was given of it (assumed), None: nothing} of those the study varies since it ran, where its
      own names are all still the study's (else a value of them does not make it one of its points),
    short: why a run of one point is none of those the study now makes in one run (what it had of a value put there is not
      known: outdated until it is given), else None,
    current: yes, accepted (it differs, and that change was accepted for it), files missing, outdated or not in the study
      (why: [reasons]); None: it never got as far (waiting,
      submitting, its build failed); gone: why its point is not the study's now,
    accepted: {at, why: [what changed]} of one whose change was accepted (also with files missing), else None,
    missing: the files it lacks (missing_files), of a completed one, whatever it is else,
    stay: where files of it still are that runs/migrate.py did not move to its place (files_stay),
    points: {name of its point, or of each it has: {key: the study's point now (None), counts: it is one of the
      study's repeats, off: it is not to count (dont_count), aside: why it does not count whatever its tick (its Try or
      Run is not to count, and it was not set to count by itself: do_count; None: it may), use: it is in the results,
      rep: its place among those that count (None: it does not), warm}},
    aside: that of all its points, if they have the same (else None),
    rep, warm, counts: of its first point that counts, subs_gone: its points that are no longer the study's}}."""
    if runs is None:
      runs, _ = self.runs_of(s)
    if rows is None:
      rows = self.q("SELECT * FROM runs WHERE study=?", (s.name,))
    points, out, accepted = Points(s, runs), {}, self.accepted_changes(s.name)
    aside = {b["id"]: f"of a {batch_kind(b['kind'])} that is not to count" for b in self.q("SELECT id, kind FROM batches WHERE study=? AND counts=0", (s.name,))}
    stay = self.files_stay(s)
    places = defaultdict(list)  # ((target, point): the runs that count, in their order)
    for r in sorted(rows, key=run_order):
      e = out[r["id"]] = self.run_state(s, r, points, runs, accepted.get(r["id"]))
      no, yes = (json.loads(str(r[k])) if r[k] else None for k in ("dont_count", "do_count"))
      e["stay"] = [x["at"] for x in stay.get(r["id"], []) if not x["copy"] or e["missing"]]
      for slug, x in e["points"].items():  # (its own Don't count, then its own Count, then its batch's)
        mine = x["key"] is not None
        off = no == 1 or isinstance(no, list) and slug in no
        x["aside"] = None if yes == 1 or isinstance(yes, list) and slug in yes else aside.get(r["batch"])
        fits = mine and e["current"] in ("yes", "accepted", "files missing")
        x["counts"] = mine and not off and not x["aside"] and (r["state"] in ("waiting", "submitting") or fits and (r["state"] in UNDER_WAY or r["state"] == "completed"))
        x["off"] = off
        x["use"] = r["state"] in FINAL and not off and not x["aside"] and (fits or mine and e["current"] is None)
        x["rep"], x["warm"] = None, bool(r["warm"])
        if x["counts"]:
          places[(r["target"], x["key"])].append((r, x))
      e["aside"] = next(iter(why)) if len(why := {x["aside"] for x in e["points"].values()}) == 1 else None
    for mine in places.values():
      n = 0
      for i, (r, x) in enumerate(mine):
        n += r["warm"] != 2
        x["rep"], x["warm"] = i + 1, r["warm"] == 2 or n <= s.warmup
    for e in out.values():
      first = next((x for x in e["points"].values() if x["counts"]), None) or next(iter(e["points"].values()))
      e.update({k: first[k] for k in ("counts", "rep", "warm")}, subs_gone=[k for k, x in e["points"].items() if x["key"] is None] if e["run"] else [])
    return out

  def run_state(self, s: Study, r, points: Points, runs, accepted=None) -> dict:
    """run_states of one run, but for its place. accepted: the changes accepted for it ({change: when})."""
    run, extra = points.of(self, r)
    subs = row_points(r)
    e = {"run": run, "point": None, "instance": None, "problem": None, "current": None, "why": [], "missing": [], "gone": None, "accepted": None, "lacks": points.lacks(r),
         "short": None}
    sub, e["short"] = points.sub_of(run, r, extra) if run is not None and subs is None else (None, None)
    if run is None:
      e["gone"] = self.gone_why(s, r, points)
      e["points"] = {x["slug"]: {"key": None} for x in subs or [r]}
    elif sub:  # (a run of one point, of before its values were put in one run: of that point of what the run is now)
      inst, problem = self.narrow_run(s, run, [sub])
      e["point"], e["problem"] = dict(run["point"], slug=r["slug"], values=sub["values"], subs=[sub]), run["problem"] or problem
      e["instance"] = run["instance"] if e["problem"] else inst
      e["points"], e["lacks"] = {r["slug"]: {"key": sub["key"]}}, {k: v for k, v in e["lacks"].items() if v is not None}
    elif run["point"].get("subs") is None or subs is None:  # (or what it had of them is not known: none of its points)
      e["point"], e["instance"], e["problem"] = dict(run["point"], slug=r["slug"]), run["instance"], run["problem"]
      # (or of several values that the study no longer puts in one run: none of its points is the study's)
      e["points"] = {x["slug"]: {"key": None} for x in subs} if subs else {r["slug"]: {"key": run["point"]["key"]}}
    else:  # (its points: the study's of the same name; one the study no longer has, as it ran)
      now = points.subs(run, extra)
      have = [{**now[x["slug"]], "slug": x["slug"]} if x["slug"] in now else {"values": x["values"], "slug": x["slug"], "key": None} for x in subs or []]
      inst, problem = self.narrow_run(s, run, have)
      e["point"], e["problem"] = dict(run["point"], slug=r["slug"], subs=have), run["problem"] or problem
      e["instance"] = run["instance"] if e["problem"] else inst
      e["points"] = {x["slug"]: {"key": x["key"]} for x in have} or {r["slug"]: {"key": None}}
    if r["state"] in ("waiting", "submitting") or r["state"] in FINAL and not r["run_env"]:
      return e
    if r["state"] == "completed" and not r["copying"]:
      e["missing"] = self.missing_files(s, self.row_now(r, e))
    if run is None:
      return {**e, "current": "not in the study", "why": [f"no longer in the study: {e['gone']}"]}
    e["why"] = self.run_outdated(s, r, e["instance"], point=e["point"])
    if e["why"] and (at := self.accepted_at(accepted, accepted and self.run_change(s, r, e["instance"], e["point"]))):
      e["accepted"], e["why"] = {"at": at, "why": e["why"]}, []
    if e["short"]:  # (not a change one can accept: which of its points it is is not known)
      e["accepted"], e["why"] = None, [e["short"], *(e["accepted"] or {"why": e["why"]})["why"]]
    if e["why"]:
      return {**e, "current": "outdated"}
    return {**e, "current": "files missing" if e["missing"] else "accepted" if e["accepted"] else "yes"}

  @staticmethod
  def left_out(rows, states) -> dict:
    """The data points (a point on a machine) with completed runs of which none is used, by their newest one: {outdated, off:
    not to count, gone: not in the study} how many. rows: runs, states: run_states of them."""
    at = {}
    for r in sorted((r for r in rows if r["state"] == "completed" and r["id"] in states), key=run_order):
      e = states[r["id"]]
      for slug, x in e["points"].items():
        k = (r["target"], x["key"] or slug)
        if at.get(k) != "used":
          at[k] = "used" if x["use"] else "gone" if x["key"] is None else "outdated" if e["current"] == "outdated" else "off"
    return {k: sum(v == k for v in at.values()) for k in ("outdated", "off", "gone")}

  def files_stay(self, s: Study) -> dict[int, list[dict]]:
    """The files of runs of before that are still where they were (runs/migrate.py): {run: [{at: the directory, copy: a
    further copy of them, not the same; else they could not be moved}]}."""
    out = defaultdict(list)
    for m in self.q("SELECT run, src, done FROM moves WHERE done!=1 AND run IN (SELECT id FROM runs WHERE study=?) ORDER BY id", (s.name,)):
      there = (at := s.path.parent / m["src"]).is_dir()
      self.saw("is_dir", str(at), there)
      if there:
        out[m["run"]].append({"at": str(at), "copy": m["done"] == 2})
    return out

  @staticmethod
  def row_now(r, e) -> dict:
    """A run (row) with the values its point has now (run_states: e), as the results take them; those the study no
    longer has as they ran."""
    r = dict(r)
    if not e or not e["run"]:
      return r
    r["point"] = json.dumps(e["point"]["values"])
    if r["points"]:
      now = {x["slug"]: x["values"] for x in e["point"].get("subs") or []}
      r["points"] = json.dumps([{**x, "values": now.get(x["slug"], x["values"])} for x in json.loads(r["points"])])
    return r

  # s what is missing of a run is kept while no directory of it here changed (a link to a file elsewhere may go without);
  # of one changed this moment: a file that comes in the same tick of the clock would not be seen
  MISSING_KEPT, SETTLES = 600, 2
  MISSING_NAMED = 10  # (of a file missing of many points: where, of so many of them)

  def missing_files(self, s: Study, r) -> list[dict]:
    """The files the study copies back that a completed run (row_now) has none of here: [{what: an output file's name,
    or the pattern, why: removed here since, what Fetch said of it, else directory gone (another run's now), not written (it was asked for), not
    asked for then, or not known (a run from before that was kept); points: (of a run of several points) of how many of them, when not all;
    of one missing more than once (of several points: a file of each, the same one once): n, how many, names: where (MISSING_NAMED
    of them)}]."""
    memo, key = self.__dict__.setdefault("_missing", {}), ("a" if r.get("of_attempt") else "r", r["id"])  # (an attempt's as a run: attcopy.py)
    hit = memo.get(key)
    local = self.local_run_dir(s, r)
    stamp = dirs_stamp(local, hit and hit[0][-1])
    self.saw("dirs", str(local), stamp)
    failed = r["copied"] is None and any(map(copy_failed, json.loads(r["problems"] or "[]")))
    sig = (s.mtime, r["copied"], r["fetched"], r["asked"], r["dir_gone"], failed, r["rep"], r["point"], r["computed"], r["points"] and hash(r["points"]), stamp,
           tuple((w.text, bool(w.gone)) for w in s.whens.values()))  # (gone: a code or machine it names renamed in the configuration)
    now = time.time()
    if hit and hit[0] == sig and now < hit[1]:
      self.good_for(hit[1] - now)
      return hit[2]
    asked, fetched, out = json.loads(r["asked"] or "null"), json.loads(r["fetched"] or "{}"), []
    had = json.loads(r["copied"] or "{}")
    for x, lack, n in self.lacking(s, r):
      said = fetched.get(x["what"]) or {}
      if had and any(path_matches(rx, f, p) for p in self.paths_of(x, lack) for rx in [glob_re(p)] for f in had):
        why = "removed here since"
      elif said and said["what"] != "copied" and said.get("of") == x["of"]:  # (of the path it has now)
        why = said["what"] + (f" ({said['more']})" if said.get("more") else "")
      elif r["dir_gone"] and not x["there"]:
        why = "directory gone"
      elif failed or asked is None:
        why = "its copy back failed" if failed else "not known"
      else:
        written = any(g in asked for p in x["paths"] for g in collect_globs(p)) or set(self.paths_of(x, lack)) <= set(asked)  # (of some points only: theirs)
        why = "not written" if written else "not asked for then"
      files = list(dict.fromkeys(tuple(self.paths_of(x, [y])) for y in lack))  # (points whose file is the same one: once)
      out.append({"what": x["what"], "why": why, **({"points": [len(lack), n]} if len(lack) < n else {}),
                  **({"n": len(files), "names": [f[0] for f in files[:self.MISSING_NAMED]]} if len(files) > 1 else {})})
    fresh = stamp and max(x[2] for x in stamp) / 1e9 > now - self.SETTLES
    memo[key] = (sig, now + (kept := self.SETTLES if fresh else self.MISSING_KEPT), out)
    self.good_for(kept)
    return out

  def lacking(self, s: Study, r) -> list[tuple]:
    """Of what the study copies back of a run (row_now; copied_back) what is not here: [(it, the points (point_rows) it
    lacks it of, how many of them have it)]. Of a point its condition (when) is False of: not had; not known of: not lacked."""
    local, out = self.local_run_dir(s, r), []
    with listing_cache():
      rows = point_rows(r)
      for x in self.copied_back(s, r):
        mine = [y for y in rows if x["code"] in (None, code_of(y)) and (x["step"] is None or not r.get("of_attempt") or point_values(y).get("step") == x["step"])]  # (an extract of a step: its attempts')
        if x["when"] is not None:
          has = self.expected(s, r, x["when"], mine)
          mine = [y for y in mine if has[self.slug_of(r, y)] is not False]
          sure = [y for y in mine if has[self.slug_of(r, y)]]
        else:
          sure = mine
        lack = [y for y in sure if not any(run_files(local, p) for p in self.paths_of(x, [y]))]
        if lack:
          out.append((x, lack, len(mine)))
    return out

  @staticmethod
  def slug_of(r, y) -> str:
    """The name of a point (point_rows: y) of a run r."""
    return y.get("point_slug") or r["slug"]

  def expected(self, s: Study, r, w, rows=None) -> dict:
    """Of a run (row_now) whether a condition (When; None: always) holds of each of its points: {slug: True, False, None (not
    known of it, or not to be worked out there)}. rows: those of its points (point_rows) asked of."""
    rows = point_rows(r) if rows is None else rows
    if w is None:
      return {self.slug_of(r, y): True for y in rows}
    branch = self.build_branch(r["build"])
    return {self.slug_of(r, y): s.holds(w, s.row_when_env(r, y, branch)) for y in rows}

  def not_expected(self, s: Study, r) -> dict:
    """{slug: the output files (their names, paths) not expected of that point of a run (row_now)}, of the points that have such."""
    out = {}
    for o in s.outputs:
      if (w := s.whens.get(o["name"])) is None:
        continue
      for slug, v in self.expected(s, r, w).items():
        if v is False:
          out.setdefault(slug, set()).update(k for k in (o["name"], o.get("there"), o["path"]) if k)
    return out

  def collect_now(self, s: Study, r) -> tuple[list, list]:
    """What a run's copy back asks for of the output files copied back only where their condition holds: (the patterns (of
    a run of several points with {point_dir}: those of its points it is not False of, paths_of), what is kept as asked)."""
    pats, asked, rows = [], [], point_rows(r)
    for w, path, globs in s.collect_if:
      has = self.expected(s, r, w, rows)
      yes = [y for y in rows if has[self.slug_of(r, y)] is not False]
      if not yes:
        continue
      some = len(yes) < len(rows) and "{point_dir}" in path and all(y.get("point_slug") for y in yes)
      mine = self.paths_of({"paths": [path]}, yes) if some else globs
      pats += mine
      asked += [g for g in mine if g not in asked]
    return list(dict.fromkeys(pats)), asked

  def build_branch(self, build) -> str | None:
    """The branch a build was built of (its row), kept: it does not change."""
    memo = self.__dict__.setdefault("_build_branch", {})
    if build not in memo:
      b = self.q("SELECT branch FROM builds WHERE id=?", (build,)) if build else []
      memo[build] = b[0]["branch"] if b else None
    return memo[build]

  @staticmethod
  def paths_of(x, rows) -> list[str]:
    """Where one of what the study copies back (copied_back) is in a run's directory, of its points rows: its patterns filled in."""
    return [file_pattern(p, {**point_values(y), **json.loads(y["computed"] or "{}")}, point_dir_of(y)) for y in rows for p in x["paths"]]

  @staticmethod
  def copied_back(s: Study, r) -> list[dict]:
    """What the study copies back of a run: [{what: an output's name, or the pattern, paths: where it is in the run's
    directory (several: any of them will do), there: its path of one written elsewhere, code: whose runs have it (None:
    all), step: (a file values are taken from of a step's) whose attempts have it, of: what it is, as study.toml has it, when: its condition (None: always)}]: its output files, the files values
    are taken from, its further patterns, the reports of the profiler it ran in; its own output (stdout) only where its copy
    back failed."""
    it = lambda what, *paths, code=None, step=None, there=None, when=None: {"what": what, "paths": list(paths), "there": there, "code": code, "step": step,  # noqa: E731
                                                                         "of": there or paths[0], "when": when}
    out = {o["path"]: it(o["name"], o["path"], there=o.get("there"), when=s.whens.get(o["name"])) for o in s.outputs}
    for i, e in enumerate(s.extract):
      if i in getattr(s, "extract_elsewhere", ()):  # (a file it never has: the value is said to be wrong, not the file missing)
        continue
      f = e.get("file") or "stdout"
      path = s.output_paths.get(f, f)
      if f not in STD_FILES and path not in out:
        out[path] = it(f, path, code=e.get("code"), step=e.get("step"), when=s.when_of.get(f))
    known = {g for p in out for g in collect_globs(p)} | set(ALWAYS_COLLECT) | {g for *_, gs in s.collect_if for g in gs}
    if s.data_points:  # (its machine's profiler: [[machine]]'s, else the study's)
      mine, profiles = s.target_settings(r["target"])["profile"], [s.profile, *(m.get("profile") for m in s.machine_rows)]
    else:
      mine, profiles = s.for_target(r["target"]).profile, [j.profile for j in s.all_jobs()]
    mine = mine if ran_profiled(s, r) else None
    left = reports_left(s, r)  # (a warm-up's: they stay on the machine, not missing)
    reports = [p for p in (mine or {}).get("collect", []) if p not in known and p not in left]
    tool = [p for p in reports if p in PROFILERS[mine["tool"]]["collect"]]  # (as its version names them: one of them)
    known |= {p for pr in profiles for p in (pr or {}).get("collect", [])}  # (another machine's, or of runs not profiled: not missing)
    more = [p for p in s.collect if p not in known] + [p for p in reports if p not in tool]
    own = [it("stdout", "stdout")] if r["copied"] is None and any(map(copy_failed, json.loads(r["problems"] or "[]"))) else []
    return [*own, *out.values(), *([it(" or ".join(tool), *tool)] if tool else []), *(it(p, p) for p in more)]

  @staticmethod
  def gone_why(s: Study, row, points: Points) -> str:
    """Why a run kept is not one of the study's now: its machine, its run group, a value (no longer varied, not one of
    its values, or varied since: what it had of it not given, or given and none of its points)."""
    why, runs = [], points.runs
    if row["target"] not in {r["target"] for r in runs}:
      why.append(f"{row['target']} is not one of its machines now")
    inst = str(row["variant"] or "")
    group = "|" in inst
    if group:
      codes = [x.split(":")[0] for x in inst.split("|") if x]
      if not any(set(codes) == {x.split(":")[0] for x in str(r.get("variant") or "").split("|") if x} for r in runs if "|" in str(r.get("variant") or "")):
        why.append(f"a run of {', '.join(codes)} together (a run group); the study now runs "
                   + ("each code alone" if not s.groups else "other run groups"))
    key, now, names = key_values(row["pkey"])[0], points.all_values(), points.names
    for k, v in key.items():
      if k not in names:
        why.append(f"{k} is no longer one of what varies")
      elif not any(x.get(k) == v for x in now):
        why.append(f"{k} = {value_text(v)} is no longer one of its values")
    given = {k: v for k, v in json.loads(row["assumed"] or "{}").items() if k in names and k not in key}
    for k, v in given.items():
      if not any(k in x and own_value([x[k]], v) == x[k] for x in now):
        why.append(f"{k} = {value_text(v)} (given) is not one of its values")
    more = sorted(names - own_names(row) - set(given) - LEAD)
    if more and (not group or not why):
      why.append(f"the study now varies {', '.join(more)} too")
    if given and not why:
      why.append(f"with {', '.join(f'{k} = {value_text(v)}' for k, v in given.items())} (given) it is not one of its points")
    return "; ".join(why) or "its point is not one of the study's now (what varies, or how its runs are made, changed)"


class Points:
  """The points of a study's plan (runs_of), to find those of its runs: by the point's key; else by the values of the
  run's key with what it is taken to have had of those added since (assumed), and its own code, variant and builds."""

  def __init__(self, s: Study, runs: list[dict]):
    self.s, self.runs, self.at, self.by, self.by_sub, self.memo, self.names = s, runs, {}, defaultdict(dict), defaultdict(dict), {}, set()
    self.values = s.all_values()
    for run in runs:
      t, key = run["target"], run["point"]["key"]
      if (t, key) not in self.at:
        self.at[(t, key)] = run
        v, more = key_values(key)
        self.by[(t, frozenset(v))].setdefault((json.dumps(v, sort_keys=True), more), run)
        self.names |= set(v)
        for x in run["point"].get("subs") or []:
          v1, more = key_values(x["key"])
          if not LEAD & (set(v1) - set(v)):  # (a run of before its values were put in one run has such a key)
            self.by_sub[(t, frozenset(v1))].setdefault((json.dumps(v1, sort_keys=True), more), run)
          self.names |= set(v1)

  def of(self, yard, r) -> tuple[dict | None, dict]:
    """(the run of the plan that is the run's point now, or None; {name: value} what its own names of points lack)."""
    run = self.at.get((r["target"], r["pkey"]))
    names = self.names
    have, more = key_values(r["pkey"])
    extra = {k: own_value(self.values.get(k, ()), v) for k, v in json.loads(r["assumed"] or "{}").items() if k in names and k not in have}
    if LEAD & names - set(have):
      extra.update({k: v for k, v in self.own_lead(yard, r).items() if k in names and k not in have})
    for by in [self.by, *([] if r["points"] else [self.by_sub])] if run is None else []:
      for (t, ks), at in by.items():
        if t == r["target"] and set(have) <= ks:
          v = {**extra, **have}
          if ks <= set(v) and (run := at.get((json.dumps({k: v[k] for k in ks}, sort_keys=True), more))):
            return run, extra
    return run, extra if run else {}

  def sub_of(self, run, r, extra: dict) -> tuple[dict | None, str | None]:
    """Of a run of one point that is of a run of several now (run): (which of its points, by the run's own values and those
    it was given (extra); None: not known; why not: nothing known of the values put in one run, or none of them)."""
    subs = run["point"].get("subs")
    if not subs:
      return None, None
    axes = lambda x: x.get("axes") or key_values(x["key"])[0]  # noqa: E731
    v, inner = {**extra, **key_values(r["pkey"])[0]}, set().union(*map(axes, subs)) - set(key_values(run["point"]["key"])[0])
    known = [k for k in sorted(inner - LEAD) if k in v]
    mine = [x for x in subs if all(axes(x)[k] == a for k, a in v.items() if k in axes(x))]
    if inner <= LEAD:  # (a run group)
      return None, None
    if len(mine) == 1 and known:
      return mine[0], None
    if known and not mine:
      return None, f"{', '.join(f'{k} = {value_text(v[k])}' for k in known)} (given) is not one of its points"
    return None, f"the study now varies {', '.join(sorted(inner - LEAD - set(known)))} too"

  def all_values(self) -> list[dict]:
    """The values of each of the study's points, by what varies (of a run of several: each of its points)."""
    if "all" not in self.memo:
      self.memo["all"] = [{**key_values(r["point"]["key"])[0], **key_values(x["key"])[0]} for r in self.runs for x in r["point"].get("subs") or [r["point"]]]
    return self.memo["all"]

  def lacks(self, r) -> dict:
    """What a run lacks of what the study varies (run_states)."""
    key, given = set(key_values(r["pkey"])[0]), json.loads(r["assumed"] or "{}")
    if key - self.names - LEAD:
      return {}
    need = self.names - own_names(r) - LEAD
    return {k: given.get(k) for k in self.values if k in need}

  def own_lead(self, yard, r) -> dict:
    """What a run's own build says of its point: {code, variant}, or the run group it is of."""
    pairs = split_multi(r["group_inst"] or r["variant"])
    if pairs:
      mine = [(c, split_instance(i)[0]) for c, i in pairs]
      g = next((g for g in (self.s.base or self.s).groups if set(g["builds"]) == set(mine)), None)
      return {"run_group": "+".join(build_id(*b) for b in g["builds"])} if g else {}
    b = yard.q("SELECT code FROM builds WHERE id=?", (r["build"],)) if r["build"] else []
    return {"code": code_of(r) or (b[0]["code"] if b else self.s.code), **({"variant": split_instance(r["variant"])[0]} if r["variant"] else {})}

  def subs(self, run, extra: dict) -> dict:
    """{name: point} of the points a run of the plan has (values in one run), each by the name it had in a run without
    the values extra; one that has others of them: not of such a run."""
    k = (run["target"], run["point"]["key"], json.dumps(extra, sort_keys=True))
    if k not in self.memo:
      out = self.memo[k] = {}
      for x in run["point"]["subs"]:
        axes = x.get("axes") or key_values(x["key"])[0]
        if all(axes[n] == v for n, v in extra.items() if n in axes):
          out.setdefault(self.s.slug({n: v for n, v in axes.items() if n not in extra}) if extra else x["slug"], x)
    return self.memo[k]
