"""Why a run is outdated: what changed since it ran."""

from __future__ import annotations
import contextlib
import json
import re
import shlex
from pathlib import Path
from typing import TYPE_CHECKING

from ..hub import git
from ..common import MARK
from ..logs import fingerprint_diff
from ..names import base_of
from ..params import recipe_id, split_instance
from ..render import build_paths
from ..studies import split_multi
from ..studies.values import point_values, row_points
from .helpers import code_of, FP_PARTS, files_fp, own_files, run_norm, run_fp, run_texts, udiff, recipe_lines
from .states import to_accept

if TYPE_CHECKING:
  from ..studies import Study


class Outdated:
  """Yard: why a run is outdated."""

  def run_outdated(self, s: Study, row, inst, point=None, detail: list | None = None, ask=True) -> list[str]:
    """Why a run (row) is not as it would be submitted now (none: it is; one without a fingerprint: it never got as far):
    the build it runs (inst: its instance now, of the run's points), built anew since (another build of its instance,
    other than it: its environment's fingerprint differs), its job script and files, run environment, sbatch options.
    A build not up to date (e.g. its clone moved on) is the build's: its runs are outdated once it is built anew;
    a study that pins its commits and was pinned anew since: at once (the commit it ran is not the study's).
    point: what it is of now (run_states: the study's values of its point; default: as it ran): its job script is worked
    out with them, with its own names and its own {repeat} (the fingerprint is kept until the configuration or the study
    changes). detail: a list to get, of each reason, what changed (outdated_detail: {why, kind, …}); ask no: the
    machine is not asked for the files of a run that were not kept. A change accepted for the run counts still: run_states."""
    run_env = json.loads(row["run_env"] or "{}")
    fp = run_env.get("fp")
    if not inst:
      return []
    if not fp:  # (submitted before shipyard recorded how; none: never submitted, e.g. its build failed)
      why = ["submitted before shipyard recorded how: not known to be as it would be now"] if row["run_env"] else []
      if detail is not None and why:
        detail.append({"why": why[0], "kind": "unknown"})
      return why
    why = []
    pairs = split_multi(inst) or [(code_of(row) or (s.base or s).code, inst)]
    if row["variant"] != inst:
      why.append("the build it runs changed (the commit, or the changes to the build)")
      if detail is not None:
        detail.append({"why": why[-1], "kind": "instance", "builds": self.instance_changes(s, row, pairs)})
    else:
      then, now = self.builds_ran(row), [self.built(c, row["target"], i) for c, i in pairs]
      if then and now and all(now) and (changes := self.built_anew(then, [b["id"] for b in now])):
        why.append(f"built anew since: build {', '.join(str(b['id']) for b in now)} (it ran build {', '.join(str(x) for x in then)})")
        if detail is not None:
          brief = lambda b: b and {k: b[k] for k in ("id", "code", "variant", "finished", "sha", "subject")}  # noqa: E731
          detail.append({"why": why[-1], "kind": "build", "builds": [{"then": brief(a), "now": brief(b), "diff": d} for a, b, d in changes]})
      for c, had, want in self.pinned_anew(s, row, pairs) if not why else []:
        why.append(f"pinned anew since: {c} at {want[:12]} (it ran {had[:12]})")
        if detail is not None:
          detail.append({"why": why[-1], "kind": "pin", "code": c, "then": self.commit_brief(c, had), "now": self.commit_brief(c, want),
                         "between": self.commits_between(c, had, want)})
    now, rr, root = self.would_run(s, row, inst, point, anew=detail is not None)
    if now:
      changed = self.parts_changed(run_env, now)
      why += [f"{FP_PARTS[part]} changed" for part in changed]
      if detail is not None and changed and rr:
        detail += self.fp_changes(s, row, run_env, run_texts(rr, root), root, changed, pairs, ask)
    return why

  @staticmethod
  def builds_ran(row) -> list[int]:
    """The builds a run ran."""
    return list(json.loads(row["builds"] or "{}").values()) or ([row["build"]] if row["build"] else [])

  def built_anew(self, then, now) -> list[tuple]:
    """The builds a run ran (ids then) each with the one of its code and variant now, where their environments differ: as
    fingerprint_diff has it, not the host (login nodes differ) nor a path list's entry twice: [(then, now or None, the
    diff; None: not known)]."""
    if sorted(now) == sorted(then):
      return []
    rows = lambda ids: self.q(f"SELECT * FROM builds WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids)  # noqa: E731
    old, new, out = rows(then), rows(now), []
    for a in old:
      b = next((x for x in new if (x["code"], x["variant"]) == (a["code"], a["variant"])), None) or \
        next((x for x in new if x["code"] == a["code"] and split_instance(x["variant"])[0] == split_instance(a["variant"])[0]), None)
      diff = fingerprint_diff(a["fingerprint"] or "", b["fingerprint"] or "") if b and a["fingerprint"] and b["fingerprint"] else None
      if b is None or diff != []:
        out.append((a, b, diff))
    return out

  def pinned_anew(self, s: Study, row, pairs) -> list[tuple[str, str, str]]:
    """Of a study that pins its commits those pinned anew since the run: [(code, the commit it ran, the pin now)]."""
    then = self.builds_ran(row)
    if s.commit != "pin" or not then:
      return []
    pins = self.pins((s.base or s).name)
    shas = {x["code"]: x["sha"] for x in self.q(f"SELECT code, sha FROM builds WHERE id IN ({','.join('?' * len(then))})", then)}
    out = [(c, shas.get(c), pins.get(f"{c}:{split_instance(i)[0]}")) for c, i in pairs]
    return [(c, had, want) for c, had, want in out if want and had and want != had]

  def would_run(self, s: Study, row, inst, point=None, anew=False) -> tuple:
    """(the fingerprint of a run as it would run now (run_fp; None: it cannot be worked out), that run as resolved, its
    root: anew only; kept until the configuration or the study changes). A run of before in repeats 2, 3, … (not
    profiled then, by the profiler's runs = "first"): as it would run without the profiler, where that is as it ran."""
    point = {"slug": row["slug"], "values": point["values"], "subs": point.get("subs") and [
      {"slug": x["slug"], "values": x["values"]} for x in point["subs"]]} if point else \
      {"slug": row["slug"], "values": point_values(row), "subs": row_points(row)}
    cache, cfg = self.__dict__.setdefault("_fp_now", {}), self.config()
    root = None
    with contextlib.suppress(Exception):
      m = self.machine(row["target"])
      root = self.root(m, resolve=False) or m.root_expr

    def of(profiled):
      k = (s.name, row["target"], row["rep"], json.dumps(point), inst, id(cfg), cfg.mtime, s.mtime, tuple(t for _, t in getattr(s, "read_mtimes", [])), root, profiled)
      if k in cache and not anew:
        return cache[k], None
      rr = None
      try:
        if root is None:
          raise ValueError(f"No machine {row['target']!r}")
        rr = self.resolve_run(s, {"id": row["id"], "target": row["target"], "instance": inst, "rep": row["rep"], "res": {}, "point": point,
                                  "profiled": profiled}, root, None)
        now = run_fp(rr, root)
      except Exception:
        now = None
      if len(cache) > 20000:
        cache.clear()
      cache[k] = now
      return now, rr
    now, rr = of(True)
    run_env = json.loads(row["run_env"] or "{}")
    if now and run_env.get("fp") and "profiled" not in run_env and str(row["rep"]) != "1" and s.for_target(row["target"]).profile \
       and self.parts_changed(run_env, now):
      was, rw = of(False)
      if was and not self.parts_changed(run_env, was):
        return was, rw, root
    return now, rr, root

  def parts_changed(self, run_env: dict, now: dict) -> list[str]:
    """The parts (FP_PARTS) of a run that differ from how it would run now (would_run)."""
    fp = run_env.get("fp") or {}
    changed = [part for part in FP_PARTS if fp.get(part) != now[part]]
    if "script" in changed and self.own_fp(run_env) == now["script"]:  # (the lines shipyard adds, counted when it was submitted)
      changed.remove("script")
    return changed

  def own_fp(self, run_env: dict) -> str | None:
    """The fingerprint of a run's files as submitted (kept: fp_src), of the study's lines only as it is worked out now
    (one of before may have counted what shipyard adds to the job script); None: not kept."""
    src = (run_env.get("fp_src") or {}).get("files")
    if not src:
      return None
    memo, k = self.__dict__.setdefault("_own_fp", {}), json.dumps(src, sort_keys=True)
    if k not in memo:
      memo[k] = files_fp({n: self.blob_get(h) for n, h in src.items()})
    return memo[k]

  def fp_changes(self, s: Study, row, run_env, now: dict, root, parts, pairs, ask=True) -> list[dict]:
    """How the parts (FP_PARTS) of a run changed: of each {why, kind (script, env, sbatch), files (script: [{name,
    status, diff}]) or diff, as: how the side then is known (recorded: as submitted; version: the study's files
    of the version it was made from, the job script not resolved; submitted: as submitted, with the snapshot's
    paths; none: not known)}. now: run_texts of the run as it would be submitted now."""
    src, out = run_env.get("fp_src") or {}, []
    norm = run_norm(row["run_dir"], run_env.get("shared_dir"), root)
    builds = {}  # (as the plan has them, the builds' own directories: as a job has them, of their snapshot)
    for c, i in pairs:
      for k, path in build_paths(root, row["target"], c, i).items():
        if k in ("prefix", "build"):
          builds[norm(path)] = "{root}/snapshots/b…/" + k

    def snap(x):  # (the snapshot of its build, b…: as the plan has it)
      x = re.sub(r"/snapshots/b\d+", "/snapshots/b…", norm(x))
      for a in sorted(builds, key=len, reverse=True):
        x = x.replace(a, builds[a])
      return x
    for part in parts:
      e = {"why": f"{FP_PARTS[part]} changed", "kind": part}
      if part == "script":
        if src.get("files") is not None:
          then = own_files({k: self.blob_get(h) for k, h in src["files"].items()})
          e["as"], e["files"] = "recorded", []
          for name in dict.fromkeys([*then, *now["files"]]):
            a, b = then.get(name), now["files"].get(name)
            if a != b:
              e["files"].append({"name": name, "status": "added" if a is None else "removed" if b is None else "changed",
                                 "diff": udiff((a or "").splitlines(), (b or "").splitlines())})
        elif ask and (there := self.run_files_there(row, list(now["files"]))) is not None:  # (from before shipyard kept them: as written there)
          e["as"], e["files"], there = "there", [], own_files(there)
          fix = lambda t: t if t.endswith("\n") else t + "\n"  # noqa: E731  (as written: a line end at the end)
          for name, b in now["files"].items():
            a, b = there.get(name), snap(fix(b))
            a = snap(a) if a is not None else None
            if a != b:
              e["files"].append({"name": name, "status": "added" if a is None else "changed",
                                 "diff": udiff((a or "").splitlines(), b.splitlines())})
        else:  # (nor there: the study's files of the version it was made from, and now)
          ref = self.history_ref(row.get("settings"))
          if ref:
            d = self.history_diff("studies", ref["key"], ref["n"], "now")
            e["as"], e["version"] = "version", ref
            e["files"] = [{k: f[k] for k in ("name", "status", "diff")} for f in d["files"] if f["status"] != "same"]
          else:
            e["as"] = "none"
      else:
        a = src[part] if part in src else [snap(x) for x in run_env.get(part) or []]
        e["as"] = "recorded" if part in src else "submitted"
        e["diff"] = udiff(a, now[part] if part in src else [snap(x) for x in now[part]])
      out.append(e)
    return out

  def run_files_there(self, row, names) -> dict | None:
    """The files of a run (names) as written into its directory on the machine when it was submitted: {name: text
    (none: not there)}; None: its directory is not there (or another run's now: dir_gone), or the machine not
    reachable."""
    if row["dir_gone"] or not row["run_dir"] or not names or self.left_alone(base_of(row["target"])):  # (one that did not answer: asked again later)
      return None
    q = shlex.quote
    try:
      text = self.machine(row["target"]).sh(f"cd {q(row['run_dir'])} 2>/dev/null || exit 0\n" + "".join(
        f"echo {q(f'{MARK} {n}')}; cat {q(n)} 2>/dev/null || echo {q(MARK + '-missing')}\n" for n in names), timeout=30).decode("utf-8", "replace")
    except Exception:
      return None
    out, cur = {}, None
    for ln in text.splitlines(keepends=True):
      if ln.rstrip("\n") == MARK + "-missing":
        out.pop(cur, None)
      elif ln.startswith(MARK + " "):
        cur = ln[len(MARK) + 1:].rstrip("\n")
        out[cur] = ""
      elif cur is not None:
        out[cur] += ln
    return out or None

  def instance_changes(self, s: Study, row, pairs) -> list[dict]:
    """How the builds a run ran (its instance, row variant) differ from those it would run now (pairs [(code,
    instance)]): of each code [{code, then, now (instances), variant (then, now: if it differs), commit (then, now:
    commit_brief), recipe (diff of the study's changes to the build)}]."""
    then = dict(split_multi(row["variant"]) or [(code_of(row) or (s.base or s).code, row["variant"])])
    built = {x["code"]: x["sha"] for x in self.q(
      f"SELECT code, sha FROM builds WHERE id IN ({','.join('?' * len(ids))})", ids)} if (
      ids := list(json.loads(row["builds"] or "{}").values()) or ([row["build"]] if row["build"] else [])) else {}
    out = []
    for c, i in pairs:
      a = then.get(c)
      if a == i:
        continue
      e = {"code": c, "then": a, "now": i}
      va, _, ca = split_instance(a) if a else (None, None, None)
      vb, _, cb = split_instance(i)
      if va != vb:
        e["variant"] = [va, vb]
      if ca != cb:
        e["commit"] = [self.commit_brief(c, ca or built.get(c)), self.commit_brief(c, cb) if cb else None]
        if ca and cb:
          e["between"] = self.commits_between(c, ca, cb)
      ra, rb = recipe_id(a) if a else None, recipe_id(i)
      if ra != rb:
        rec = lambda h: (s.recipes.get(h) if h in s.recipes else  # noqa: E731
                         json.loads((self.q("SELECT data FROM recipes WHERE hash=?", (h,)) or [{"data": "[]"}])[0]["data"])) if h else []
        e["recipe"] = udiff(recipe_lines(rec(ra)), recipe_lines(rec(rb)))
      out.append(e)
    return out

  def commit_brief(self, code, sha) -> dict | None:
    """{sha, subject, date} of a commit of the code (its local clone), as far as known."""
    if not sha:
      return None
    out = {"sha": sha}
    try:
      text = git("show", "-s", "--format=%H%x00%s%x00%cs", sha, cwd=Path(self.config().codes[code]["path"]).expanduser(), timeout=10)
      h, subj, date = (text.decode() if isinstance(text, bytes) else text).strip().split("\0")
      out.update(sha=h, subject=subj, date=date)
    except Exception:
      pass
    return out

  def commits_between(self, code, a, b, limit=30) -> dict | None:
    """The commits from a to b (b's, not a's: git log a..b; a after b: those back from a, back=True)."""
    try:
      path = Path(self.config().codes[code]["path"]).expanduser()
      def log_of(x, y):
        text = git("log", "--format=%h%x00%s%x00%cs", f"{x}..{y}", cwd=path, timeout=10)
        return [dict(zip(("sha", "subject", "date"), ln.split("\0"))) for ln in (text.decode() if isinstance(text, bytes) else text).splitlines() if ln]
      fwd = log_of(a, b)
      back = [] if fwd else log_of(b, a)
      xs = fwd or back
      return {"commits": xs[:limit], "more": max(0, len(xs) - limit), "back": bool(back)}
    except Exception:
      return None

  def outdated_detail(self, run_id) -> dict:
    """Why a run is outdated, and of each reason what changed (run_outdated's detail): {run {id, target, slug, rep,
    submitted, settings: the study's version it was made from (history_ref)}, items, current, change: what differs as a hash, to
    accept it (run_change; None: it cannot be: to_accept), accepted: when this change was accepted (None: it was not)}."""
    row = self.one("SELECT * FROM runs WHERE id=?", (int(run_id),), f"No run {run_id}")
    s = self.study(row["study"])
    states = self.run_states(s)  # (of all: its place among them)
    e, items = states[row["id"]], []
    if e["gone"]:
      items.append({"why": f"no longer in the study: {e['gone']}", "kind": "gone"})
    elif row["state"] not in ("waiting", "submitting"):
      if e["short"]:
        items.append({"why": e["short"], "kind": "short"})
      self.run_outdated(s, row, e["instance"], e["point"], detail=items)
      if e["subs_gone"]:  # (a run of several points: of them, those the study no longer has)
        items.append({"why": f"of its points, no longer the study's: {', '.join(e['subs_gone'])}", "kind": "gone"})
    return {"run": {"id": row["id"], "target": row["target"], "slug": row["slug"], "rep": e["rep"], "state": row["state"],
                    "submitted": row["submitted"], "variant": row["variant"], "settings": self.history_ref(row.get("settings"))},
            "items": items, "current": e["current"], "accepted": e["accepted"] and e["accepted"]["at"],
            "change": self.run_change(s, row, e["instance"], e["point"]) if to_accept(row, e) else None}
