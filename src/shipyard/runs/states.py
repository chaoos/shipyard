"""What each run of a study is now: its point, whether it is current, whether it counts, its place (r1, r2 …) and
whether it is the warm-up. One place for all who ask: the plan, the results, the badges, the command line."""

from __future__ import annotations
import json
import time
from collections import defaultdict
from typing import TYPE_CHECKING

from ..params import split_instance, value_text
from ..studies import (ALWAYS_COLLECT, FINAL, STD_FILES, build_id, collect_globs, file_pattern, listing_cache, point_dir_of,
                       point_rows, run_files, split_multi)
from .helpers import UNDER_WAY, code_of

if TYPE_CHECKING:
  from ..studies import Study


def run_order(r) -> tuple:
  """The order of runs everywhere: as they were submitted (an id alone does not tell: runs of before)."""
  return (r["queued"] or 0, r["id"])


def key_values(key) -> tuple[dict, str]:
  """(the values of a point's key, what comes after them in it)."""
  try:
    v, n = json.JSONDecoder().raw_decode(str(key or "{}"))
  except ValueError:
    return {}, str(key)
  return (v, str(key or "{}")[n:]) if isinstance(v, dict) else ({}, str(key))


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
    current: yes, files missing (missing: [{what, why}]), outdated or not in the study (why: [reasons]); None: it
      never got as far (waiting, submitting, its build failed); gone: why its point is not the study's now,
    points: {name of its point, or of each it has: {key: the study's point now (None), counts: it is one of the
      study's repeats, off: it is not to count (dont_count), use: it is in the results, rep: its place
      among those that count (None: it does not), warm}},
    aside: why none of it counts, whatever its own say (its Try or Run is not to count; None: it may),
    rep, warm, counts: of its first point that counts, subs_gone: its points that are no longer the study's}}."""
    if runs is None:
      runs, _ = self.runs_of(s)
    if rows is None:
      rows = self.q("SELECT * FROM runs WHERE study=?", (s.name,))
    points, out = Points(s, runs), {}
    aside = {b["id"]: f"of a {b['kind'].capitalize()} that is not to count" for b in self.q("SELECT id, kind FROM batches WHERE study=? AND counts=0", (s.name,))}
    places = defaultdict(list)  # ((target, point): the runs that count, in their order)
    for r in sorted(rows, key=run_order):
      e = out[r["id"]] = self.run_state(s, r, points, runs)
      no = json.loads(str(r["dont_count"])) if r["dont_count"] else None
      e["aside"] = aside.get(r["batch"])
      for slug, x in e["points"].items():
        mine = x["key"] is not None
        off = no == 1 or isinstance(no, list) and slug in no
        fits = mine and e["current"] in ("yes", "accepted", "files missing")
        x["counts"] = mine and not off and not e["aside"] and (r["state"] in ("waiting", "submitting") or fits and (r["state"] in UNDER_WAY or r["state"] == "completed"))
        x["off"] = off
        x["use"] = r["state"] in FINAL and not off and not e["aside"] and (fits or mine and e["current"] is None)
        x["rep"], x["warm"] = None, bool(r["warm"])
        if x["counts"]:
          places[(r["target"], x["key"])].append((r, x))
    for mine in places.values():
      n = 0
      for i, (r, x) in enumerate(mine):
        n += r["warm"] != 2
        x["rep"], x["warm"] = i + 1, r["warm"] == 2 or n <= s.warmup
    for e in out.values():
      first = next((x for x in e["points"].values() if x["counts"]), None) or next(iter(e["points"].values()))
      e.update({k: first[k] for k in ("counts", "rep", "warm")}, subs_gone=[k for k, x in e["points"].items() if x["key"] is None] if e["run"] else [])
    return out

  def run_state(self, s: Study, r, points: Points, runs) -> dict:
    """run_states of one run, but for its place."""
    run, extra = points.of(self, r)
    subs = json.loads(r["points"] or "null")
    e = {"run": run, "point": None, "instance": None, "problem": None, "current": None, "why": [], "missing": [], "gone": None, "lacks": points.lacks(r)}
    if run is None:
      e["gone"] = self.gone_why(s, r, runs)
      e["points"] = {x["slug"]: {"key": None} for x in subs or [r]}
    elif run["point"].get("subs") is None or subs is None:  # (a run of before its values were put in one run: of what the run is now)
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
    if run is None:
      return {**e, "current": "not in the study", "why": [f"no longer in the study: {e['gone']}"]}
    e["why"] = self.run_outdated(s, r, e["instance"], point=e["point"])
    if e["why"]:
      return {**e, "current": "outdated"}
    if r["state"] == "completed" and not r["copying"]:
      e["missing"] = self.missing_files(s, self.row_now(r, e))
    return {**e, "current": "files missing" if e["missing"] else "yes"}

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

  MISSING_KEPT = 60  # s what is missing of a run is kept (its directory here is looked through for it)

  def missing_files(self, s: Study, r) -> list[dict]:
    """The files the study copies back that a completed run (row_now) has none of here: [{what: an output file's name,
    or the pattern, why: what Fetch said of it, else not written (it was asked for), not asked for then, or not
    known (a run from before that was kept)}]."""
    local, memo = self.local_run_dir(s, r), self.__dict__.setdefault("_missing", {})
    try:
      stamp = local.stat().st_mtime_ns
    except OSError:
      stamp = None
    sig = (s.mtime, r["copied"], r["fetched"], r["asked"], r["point"], r["points"] and len(r["points"]), stamp)
    if (hit := memo.get(r["id"])) and hit[0] == sig and time.time() - hit[1] < self.MISSING_KEPT:
      return hit[2]
    asked, fetched, out = json.loads(r["asked"] or "null"), json.loads(r["fetched"] or "{}"), []
    with listing_cache():
      rows = point_rows(r)
      for what, path, code in self.copied_back(s, r):
        mine = [x for x in rows if code in (None, code_of(x))]
        if all(run_files(local, file_pattern(path, {**json.loads(x["point"] or "{}"), **json.loads(x["computed"] or "{}")}, point_dir_of(x))) for x in mine):
          continue
        said = (fetched.get(what) or {}).get("what")
        why = said if said and said != "copied" else "not known" if asked is None else \
          "not written" if any(g in asked for g in collect_globs(path)) else "not asked for then"
        out.append({"what": what, "why": why})
    memo[r["id"]] = (sig, time.time(), out)
    return out

  @staticmethod
  def copied_back(s: Study, r) -> list[tuple]:
    """What the study copies back of a run: [(name, path or pattern, the code whose runs have it (None: all))]: its
    output files, the files values are taken from, its further patterns; its own output always is."""
    out = {o["path"]: (o["name"], o["path"], None) for o in s.outputs}
    for e in s.extract:
      f = e.get("file") or "stdout"
      path = s.output_paths.get(f, f)
      if f not in STD_FILES and path not in out:
        out[path] = (f, path, e.get("code"))
    known = {g for p in out for g in collect_globs(p)} | set(ALWAYS_COLLECT)
    view = s.for_target(r["target"])  # (the reports of a profiler: of the runs it ran in)
    known |= set((s.profile or {}).get("collect", [])) - set((view.profile or {}).get("collect", []) if view.profiled(r["rep"]) else [])
    return [*out.values(), *((p, p, None) for p in s.collect if p not in known)]

  @staticmethod
  def gone_why(s: Study, row, runs) -> str:
    """Why a run kept is not one of the study's now: its machine, its run group, a value (no longer varied, not one of
    its values, or varied since: what it had of it not given, or given and none of its points)."""
    why = []
    if row["target"] not in {r["target"] for r in runs}:
      why.append(f"{row['target']} is not one of its machines now")
    inst = str(row["variant"] or "")
    group = "|" in inst
    if group:
      codes = [x.split(":")[0] for x in inst.split("|") if x]
      if not any(set(codes) == {x.split(":")[0] for x in str(r.get("variant") or "").split("|") if x} for r in runs if "|" in str(r.get("variant") or "")):
        why.append(f"a run of {', '.join(codes)} together (a run group); the study now runs "
                   + ("each code alone" if not s.groups else "other run groups"))
    key, now = key_values(row["pkey"])[0], [key_values(r["point"]["key"])[0] for r in runs]
    names = set().union(*now) if now else set()
    for k, v in key.items():
      if k not in names:
        why.append(f"{k} is no longer one of what varies")
      elif not any(x.get(k) == v for x in now):
        why.append(f"{k} = {value_text(v)} is no longer one of its values")
    given = {k: v for k, v in json.loads(row["assumed"] or "{}").items() if k in names and k not in key}
    for k, v in given.items():
      if not any(k in x and own_value([x[k]], v) == x[k] for x in now):
        why.append(f"{k} = {value_text(v)} (given) is not one of its values")
    more = sorted(names - set(key) - set(given) - LEAD)
    if more and (not group or not why):
      why.append(f"the study now varies {', '.join(more)} too")
    if given and not why:
      why.append(f"with {', '.join(f'{k} = {value_text(v)}' for k, v in given.items())} (given) it is not one of its points")
    return "; ".join(why) or "its point is not one of the study's now (what varies, or how its runs are made, changed)"


class Points:
  """The points of a study's plan (runs_of), to find those of its runs: by the point's key; else by the values of the
  run's key with what it is taken to have had of those added since (assumed), and its own code, variant and builds."""

  def __init__(self, s: Study, runs: list[dict]):
    self.s, self.at, self.by, self.memo, self.names = s, {}, defaultdict(dict), {}, set()
    self.values = s.all_values()
    for run in runs:
      t, key = run["target"], run["point"]["key"]
      if (t, key) not in self.at:
        self.at[(t, key)] = run
        v, more = key_values(key)
        self.by[(t, frozenset(v))].setdefault((json.dumps(v, sort_keys=True), more), run)
        self.names |= set(v) | {k for x in run["point"].get("subs") or [] for k in key_values(x["key"])[0]}

  def of(self, yard, r) -> tuple[dict | None, dict]:
    """(the run of the plan that is the run's point now, or None; {name: value} what its own names of points lack)."""
    run = self.at.get((r["target"], r["pkey"]))
    names = self.names
    have, more = key_values(r["pkey"])
    extra = {k: own_value(self.values.get(k, ()), v) for k, v in json.loads(r["assumed"] or "{}").items() if k in names and k not in have}
    if LEAD & names - set(have):
      extra.update({k: v for k, v in self.own_lead(yard, r).items() if k in names and k not in have})
    if run is None and extra:
      for (t, ks), at in self.by.items():
        if t == r["target"] and set(have) <= ks:
          v = {**extra, **have}
          if ks <= set(v) and (run := at.get((json.dumps({k: v[k] for k in ks}, sort_keys=True), more))):
            break
    return run, extra if run else {}

  def lacks(self, r) -> dict:
    """What a run lacks of what the study varies (run_states)."""
    key, given = set(key_values(r["pkey"])[0]), json.loads(r["assumed"] or "{}")
    if key - self.names - LEAD:
      return {}
    need = (self.names if r["points"] else {n for _, ks in self.by for n in ks}) - own_names(r) - LEAD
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
