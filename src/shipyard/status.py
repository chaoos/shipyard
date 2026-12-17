"""What is built where: cells and the matrix."""

from __future__ import annotations
import difflib
import json
import re

from .common import ACTIVE, BAD, BUILT, JOB_KINDS
from .config import text_of
from .logs import detect_build_type, log_sections, missing_of
from .params import is_instance


BRIEF = ("id", "state", "sha", "base", "branch", "dirty", "subject", "queued", "started", "finished", "exit_code", "error", "node",
         "configured", "reconfigure", "phase", "clean", "peak_mem", "build_type", "warnings", "warnings_total", "warnings_new",
         "errors", "cmake_warnings", "kind", "tests_of", "run_tests", "target")


def brief(b) -> dict | None:
  if not b:
    return None
  return {k: b[k] for k in BRIEF} | {"tests": json.loads(b["tests"]) if b.get("tests") else None,
                                     "diag_parts": json.loads(b["diag_parts"]) if b.get("diag_parts") else None}


# Which job is which: of a row of AllJobs as the queries of last, built, installed beside them say it
def is_built(b, targets_too=False) -> bool:
  return b["state"] == "done" and b["kind"] in BUILT and (targets_too or b["target"] is None)


def is_installed(b) -> bool:
  return b["state"] == "done" and (b["kind"] == "install" or b["kind"] == "build" and bool(b["installs"]))


class AllJobs:
  """The jobs of all cells, read at once for the matrix: of each what says which it is, newest first, and of the few a cell
  shows (pick) the rest."""
  WHICH = ("id, code, machine, variant, state, COALESCE(kind, 'build') AS kind, target, tests_of, install_sh IS NOT NULL AS installs, "
           "config_state, tests IS NOT NULL AS tested")
  LISTED = (*BRIEF, "code", "machine", "variant", "tests", "diag_parts")
  REST = (*LISTED, "recipe", "deps", "renamed_from", "fingerprint", "configure_sh", "build_sh")

  def __init__(self, y, cells):
    self.y, self.cells, self.of, self.studies = y, {}, {}, {}
    for b in y.q(f"SELECT {self.WHICH} FROM builds ORDER BY id DESC"):
      self.cells.setdefault((b["code"], b["machine"], b["variant"]), []).append(b)
      if b["tested"] and b["target"] is None:  # (the newest test result of a build: tests_of)
        for i in {b["id"], b["tests_of"]} - {None}:
          self.of.setdefault(i, b)
    for (c, m, v), bs in self.cells.items():  # (study builds: how many of a variant are there)
      if bs[0]["state"] != "pruned" and "[" in v:
        k = c, m, v.partition("[")[0]
        self.studies[k] = self.studies.get(k, 0) + 1
    ids = sorted({b["id"] for k in cells for b in self.shown(k)})
    self.rest = {b["id"]: b for b in y.q(f"SELECT {', '.join(self.REST)} FROM builds WHERE id IN ({','.join(map(str, ids))})")} if ids else {}
    self.checks = {(c["code"], c["machine"], c["variant"]): c for c in y.q("SELECT * FROM checks")}

  def shown(self, key) -> list[dict]:
    """The jobs of a cell that are looked into: the newest, what is built, installed or cleaned, its tests, those under way."""
    bs = self.cells.get(key, [])
    first = lambda ok: next(filter(ok, bs), None)  # noqa: E731
    built = first(is_built)
    out = [first(lambda b: b["kind"] in JOB_KINDS), built, first(lambda b: is_built(b, True)), first(is_installed), self.of.get(built["id"]) if built else None,
           first(lambda b: b["kind"] == "clean" and b["state"] == "done")]
    return [b for b in out if b] + [b for b in bs if b["state"] in ACTIVE]

  def pick(self, key, ok) -> dict | None:
    """The newest job of a cell that is ok."""
    return self.whole(next(filter(ok, self.cells.get(key, [])), None))

  def whole(self, b) -> dict | None:
    return b and (self.rest.get(b["id"]) or self.y.one("SELECT * FROM builds WHERE id=?", (b["id"],)))


class Status:
  """Yard: what is built where."""

  # (jobs: of all cells, read before (the matrix); None: asked for here)
  def last(self, code, machine, variant, states=None, kind="build", jobs=None) -> dict | None:
    """The latest job of code@machine:variant of kind (a kind, several, or None: any but test runs), in one of states."""
    kinds = JOB_KINDS if kind is None else (kind,) if isinstance(kind, str) else tuple(kind)
    if jobs:
      return jobs.pick((code, machine, variant), lambda b: b["kind"] in kinds and (not states or b["state"] in states))
    sql = f"SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND COALESCE(kind, 'build') IN ({','.join('?' * len(kinds))})"
    args = [code, machine, variant, *kinds]
    if states:
      sql += f" AND state IN ({','.join('?' * len(states))})"
      args += list(states)
    rows = self.q(sql + " ORDER BY id DESC LIMIT 1", args)
    return rows[0] if rows else None

  def built(self, code, machine, variant, targets_too=False, jobs=None) -> dict | None:
    """The job whose build is in the build directory: the latest successful one that compiled (an update or a
    Build of all targets), unless a Clean came after it. targets_too: also a Build of some targets (what a test
    run tests: the build directory as it is)."""
    if jobs:
      b = jobs.pick((code, machine, variant), lambda b: is_built(b, targets_too))
    else:
      rows = self.q(f"SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state='done' "
                    f"{'' if targets_too else 'AND target IS NULL '}AND "
                    f"COALESCE(kind, 'build') IN ({','.join('?' * len(BUILT))}) ORDER BY id DESC LIMIT 1", (code, machine, variant, *BUILT))
      b = rows[0] if rows else None
    c = self.last(code, machine, variant, ("done",), "clean", jobs)
    return None if not b or (c and c["id"] > b["id"]) else b

  def installed(self, code, machine, variant, jobs=None) -> dict | None:
    """The latest job that installed into the prefix (an update with an install step, or an Install)."""
    if jobs:
      return jobs.pick((code, machine, variant), is_installed)
    rows = self.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state='done' AND "
                  "(kind='install' OR (COALESCE(kind, 'build')='build' AND install_sh IS NOT NULL)) ORDER BY id DESC LIMIT 1",
                  (code, machine, variant))
    return rows[0] if rows else None

  def output(self, code, machine, variant, jobs=None) -> dict | None:
    """What the codes built against this one use: what is installed (a Clean leaves the prefix), or for a code
    without an install step, what is built."""
    try:
      install = bool(self.render(code, machine, variant)["install_sh"])
    except Exception:
      install = False
    return self.installed(code, machine, variant, jobs) if install else self.built(code, machine, variant, jobs=jobs)

  def configured_as(self, code, machine, variant, jobs=None) -> str | None:
    """The configure key the build directory was configured with, as the last job saw it ("": not configured,
    unfinished: the configure step did not finish), None if no job told."""
    if jobs:
      return next((b["config_state"] for b in jobs.cells.get((code, machine, variant), []) if b["config_state"] is not None), None)
    rows = self.q("SELECT config_state FROM builds WHERE code=? AND machine=? AND variant=? AND config_state IS NOT NULL "
                  "ORDER BY id DESC LIMIT 1", (code, machine, variant))
    return rows[0]["config_state"] if rows else None

  def sections_of(self, b) -> dict | None:
    """The parts of a finished job's log (log_sections), worked out once; None while it runs or without a log."""
    if b["sections"]:
      return json.loads(b["sections"])
    f = self.logs / f"{b['id']}.log"
    if b["state"] in ACTIVE or not f.exists():
      return None
    sec = log_sections(f.read_bytes())
    self.x("UPDATE builds SET sections=? WHERE id=?", (json.dumps(sec), b["id"]))
    return sec

  def tests_of(self, build_id, jobs=None) -> dict | None:
    """The latest test result of a build (its own test step, or a test run of it), with the id of the run."""
    if jobs:
      rows = [b for b in [jobs.whole(jobs.of.get(build_id))] if b]
    else:
      rows = self.q("SELECT id, tests, kind FROM builds WHERE (id=? OR tests_of=?) AND tests IS NOT NULL AND target IS NULL "
                    "ORDER BY id DESC LIMIT 1", (build_id, build_id))
    return dict(json.loads(rows[0]["tests"]), run=rows[0]["id"], kind=rows[0]["kind"] or "build") if rows else None

  def render_then(self, code, machine, variant) -> dict:
    """render, to compare with what is built: of a machine whose host was changed with the root it had (root_was)."""
    return self.render(code, machine, variant, self.root_was(self.machine(machine)))

  def cell(self, code, machine, variant, memo=None) -> dict:
    """What is built of code:variant on machine, and why it is stale (reasons). memo: those looked at so far, each once (and
    memo["jobs"]: AllJobs, what they are read from)."""
    memo = {} if memo is None else memo
    key = (code, machine, variant)
    if key not in memo:
      memo[key] = {"state": "checking", "reasons": []}  # (a cycle: render reports it)
      try:
        memo[key] = self.cell_now(*key, memo)
      except BaseException:  # (asked again: its error again)
        del memo[key]
        raise
    return memo[key]

  def cell_now(self, code, machine, variant, memo) -> dict:
    """cell, worked out."""
    key, jobs = (code, machine, variant), memo.get("jobs")
    ok, last = self.built(*key, jobs=jobs), self.last(*key, kind=None, jobs=jobs)
    active = [jobs.whole(b) for b in reversed(jobs.cells.get(key, [])) if b["state"] in ACTIVE] if jobs else \
      self.q(f"SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state IN ({','.join('?' * len(ACTIVE))}) "
             "ORDER BY id", (*key, *ACTIVE))
    out = {"code": code, "machine": machine, "variant": variant, "ok": brief(ok), "last": brief(last),
           "tests": self.tests_of(ok["id"], jobs) if ok else None,
           "partial": brief(part) if (part := self.built(*key, targets_too=True, jobs=jobs)) and part["target"] and (not ok or part["id"] > ok["id"]) else None,
           "active": [dict(brief(b), progress=self.progress_of(b)) for b in active], "reasons": [], "error": None}
    try:
      r = self.render_then(*key)
    except Exception as e:
      r, out["error"] = None, str(e)
    snap = self.snapshot(code, variant)
    out["local"] = snap
    try:
      out["remote_behind"] = self.remote_behind(code, variant, ok)
    except Exception:
      out["remote_behind"] = None
    cfg_state = self.configured_as(*key, jobs)
    configured = (cfg_state not in ("", "unfinished")) if cfg_state is not None else bool(ok)
    if ok:
      if ok["renamed_from"]:  # (its paths differ: the recipe too)
        out["reasons"].append(f"renamed: built as {ok['renamed_from']}")
      if snap.get("sha") and snap["sha"] != ok["sha"]:
        out["reasons"].append("code changed")
      m = self.machine(machine)
      recipe_changed = bool(r and (self.root(m, resolve=False) or self.root_was(m)) and r["recipe"] != ok["recipe"])
      if recipe_changed and not ok["renamed_from"]:
        out["reasons"].append("recipe changed")
      elif r and r["configure_sh"] and cfg_state and cfg_state != r["configure_key"] and not ok["renamed_from"]:
        out["reasons"].append("configure changed")  # (built without configuring again: Build)
      if r and r["install_sh"]:
        inst = self.installed(*key, jobs)
        if not inst or inst["id"] < ok["id"]:
          out["reasons"].append("not installed")
      built_against = json.loads(ok["deps"] or "{}")
      for d, dv in (r["needs"] if r else {}).items():
        dok = self.output(d, machine, dv, jobs)
        if not dok:
          out["reasons"].append(f"{d} not built")
        elif dok["id"] != built_against.get(d):
          out["reasons"].append(f"{d} rebuilt")
        elif self.cell(d, machine, dv, memo)["reasons"]:
          out["reasons"].append(f"{d} stale")
    chk = [c for c in [jobs.checks.get(key)] if c] if jobs else self.q("SELECT * FROM checks WHERE code=? AND machine=? AND variant=?", key)
    if ok:
      if chk and chk[0]["build"] == ok["id"] and chk[0]["diff"]:
        out["reasons"].append("environment changed")
      out["check"] = chk[0] if chk and chk[0]["build"] == ok["id"] else None
    last_end = (last or {}).get("finished") or 0
    # variables it requires that the environment does not set: as the last check found them (if newer
    # than the last build), else as the last build found them
    if chk and chk[0]["at"] > last_end:
      out["missing"] = missing_of(chk[0]["fingerprint"]) if r is None or r["requires_env"] else []
    else:
      out["missing"] = missing_of((last or {}).get("fingerprint")) if last and last.get("fingerprint") else []
    if r:
      out["missing"] = [v for v in out["missing"] if v in r["requires_env"]]
      out["requires_env"] = r["requires_env"]
      out["layers"] = r["layers"]
      out["build_type"] = {"next": r["build_type_detected"], "set": r["build_type"], "built": ok and (ok.get("build_type") or detect_build_type(ok.get("configure_sh"), ok.get("build_sh"))),
                           "unused": r["build_type_unused"]}
    if active:
      out["state"] = "running" if any(b["state"] == "running" for b in active) else active[-1]["state"]
    elif last and last["state"] in BAD and (not ok or last["id"] > ok["id"]):
      out["state"] = last["state"]
    elif not ok:
      out["state"] = ("configured" if r and r["configure_sh"] and cfg_state and cfg_state != "unfinished"
                      else "cleaned" if self.last(*key, ("done",), "clean", jobs) else "never built")
    else:
      out["state"] = "stale" if out["reasons"] else "up to date"
    # the stages one can run on their own now (None), or why not; with jobs queued or running, those decide
    busy = bool(active)
    under = {k: self.stage_under_way(key, k) for k in ("update", "configure", "compile", "install", "test", "clean")} if busy else {}
    out["stages"] = {
      "configure": None if r and r["configure_sh"] else "no configure step",
      "compile": None if r and (busy or not r["configure_sh"] or configured) else "not configured: Configure first (or Update)",
      "install": "no install step" if not (r and r["install_sh"]) else None if ok or busy else "nothing built",
      "test": "no test step" if not (r and r["test_sh"]) else None if ok or busy or self.built(*key, targets_too=True, jobs=jobs) else "nothing built",
      "clean": None if busy or last or cfg_state else "nothing to remove", "update": None}
    if r is None:  # (it cannot be made: Update says why)
      out["stages"]["update"] = out["error"]
    for k, why in under.items():
      if why and not out["stages"][k]:
        out["stages"][k] = why
    out["plan"] = self.plan_text(code, machine, variant, r, cfg_state, memo) if r else None
    if not is_instance(variant):  # (its study builds: listed in its detail, not in the matrix)
      out["instances"] = jobs.studies.get(key, 0) if jobs else self.one("SELECT COUNT(*) AS n FROM builds b WHERE code=? AND machine=? AND substr(variant, 1, ?)=? "
                                  "AND state != 'pruned' AND id = (SELECT MAX(id) FROM builds WHERE code=b.code AND "
                                  "machine=b.machine AND variant=b.variant)", (code, machine, len(variant) + 1, variant + "["))["n"]
    return out

  STALE_SCRIPTS = (("env_sh", "env.sh"), ("configure_sh", "configure.sh"), ("build_sh", "build.sh"),
                   ("install_sh", "install.sh"), ("wrapper", "the wrapper"))

  def stale_detail(self, code, machine, variant) -> dict:
    """Why a build is stale, and of each reason what changed (as the cell has the reasons): {code, machine, variant,
    state, build (the one built), items [{why, kind: text, code (commits), scripts (each script's diff, as built
    against now), env (the environment check's diff), dep (the build of a code it needs: then, now, its reasons)}]}."""
    c = self.cell(code, machine, variant)
    ok = self.built(code, machine, variant)
    try:
      r = self.render_then(code, machine, variant)
    except Exception:
      r = None
    own = lambda t: re.sub(r"^(# shipyard: .*?) \(build \d+\)$", r"\1", t or "", flags=re.M)  # noqa: E731  (its header: the build's id)
    diff = lambda a, b: list(difflib.unified_diff(own(a).splitlines(), own(b).splitlines(), lineterm="", n=3))[2:]  # noqa: E731
    commit = lambda x: {"sha": x.get("sha"), "subject": x.get("subject")} if x and x.get("sha") else None  # noqa: E731
    built_against = json.loads((ok or {}).get("deps") or "{}")
    items = []
    for why in c["reasons"]:
      it = {"why": why, "kind": "text"}
      if why == "code changed":
        snap = self.snapshot(code, variant)
        it.update(kind="code", then=commit(ok), now=commit(snap), dirty=bool(snap.get("dirty")),
                  between=self.commits_between(code, ok["sha"], snap["sha"]) if ok and snap.get("sha") else None)
      elif why in ("recipe changed", "configure changed") and r:
        then = ok
        if why == "configure changed":  # (the last job that configured: its configure script)
          rows = self.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state='done' AND configured='ran' "
                        "AND configure_sh IS NOT NULL ORDER BY id DESC LIMIT 1", (code, machine, variant))
          then = rows[0] if rows else ok
        keys = [("configure_sh", "configure.sh")] if why == "configure changed" else self.STALE_SCRIPTS
        files = []
        for k, name in keys:
          a, b = (then or {}).get(k), r.get(k)
          if a is None and not b:
            continue
          if a is None:
            files.append({"name": name, "status": "not kept" if k == "build_sh" else "new now", "diff": []})
          elif own(a) != own(b):
            files.append({"name": name, "status": "removed" if not b else "changed", "diff": diff(a, b)})
        it.update(kind="scripts", build=(then or {}).get("id"), files=files)
      elif why == "environment changed":
        chk = self.q("SELECT * FROM checks WHERE code=? AND machine=? AND variant=?", (code, machine, variant))
        it.update(kind="env", diff=(chk[0]["diff"] or "").splitlines() if chk else [], at=chk[0]["at"] if chk else None)
      elif r and why.split(" ")[0] in (r["needs"] or {}) and why.endswith((" not built", " rebuilt", " stale")):
        d = why.split(" ")[0]
        dv = r["needs"][d]
        now = self.output(d, machine, dv)
        then_id = built_against.get(d)
        then_b = self.q("SELECT * FROM builds WHERE id=?", (then_id,)) if then_id else []
        it.update(kind="dep", code=d, variant=dv, machine=machine,
                  then={"id": then_id, "finished": then_b[0]["finished"] if then_b else None} if then_id else None,
                  now={"id": now["id"], "finished": now["finished"]} if now else None,
                  reasons=self.cell(d, machine, dv)["reasons"] if why.endswith(" stale") else [])
      items.append(it)
    return {"code": code, "machine": machine, "variant": variant, "state": c["state"],
            "build": {"id": ok["id"], "finished": ok["finished"], "sha": ok["sha"], "subject": ok["subject"]} if ok else None,
            "items": items}

  def plan_text(self, code, machine, variant, r, cfg_state, memo) -> str:
    """What an update would do now: the codes it needs first, configure (and why), build, install, test."""
    steps = []
    for d, dv in r["needs"].items():
      dc = self.cell(d, machine, dv, memo)
      if dc["state"] not in ("up to date", "running", "starting", "queued", "checking"):
        steps.append(f"{d} first ({dc['state']})")
    if r["configure_sh"]:
      why = ("first time" if not cfg_state and cfg_state is not None else "the last one did not finish" if cfg_state == "unfinished"
             else "changed" if cfg_state and cfg_state != r["configure_key"] else None)
      steps.append(f"configure ({why})" if why else "configure only if needed")
    steps.append("build")
    if r["install_sh"]:
      steps.append("install")
    if r["test_on_build"]:
      steps.append("test")
    return " → ".join(steps)

  def ended(self) -> dict:
    """Each cell of the matrix ("CODE@MACHINE:VARIANT", as the page names it): its newest finished job and how it ended,
    [id, state] ([0, None]: none), of those its cell has: the last job, while it runs what is built."""
    try:
      cfg = self.config()
    except ValueError:  # (as the matrix: no cells)
      return {}
    out, jobs = {}, AllJobs(self, self.cells_of(cfg))
    for code in cfg.codes:
      for v in cfg.variants(code):
        for m in cfg.machines_of(code, v):
          b = self.last(code, m, v, kind=None, jobs=jobs)
          if b and not b["finished"]:
            b = self.built(code, m, v, targets_too=True, jobs=jobs)
          out[f"{code}@{m}:{v}"] = [b["id"], b["state"]] if b and b["finished"] else [0, None]
    return out

  @staticmethod
  def cells_of(cfg) -> list[tuple]:
    return [(c, m, v) for c in cfg.codes for v in cfg.variants(c) for m in cfg.machines_of(c, v)]

  def matrix(self) -> dict:
    with self.one_answer():
      return self._matrix(self.config())

  def _matrix(self, cfg) -> dict:
    memo, rows = {"jobs": AllJobs(self, self.cells_of(cfg))}, []
    for code in cfg.codes:
      for v in cfg.variants(code):
        ms = cfg.machines_of(code, v)
        try:
          remote = self.remote_info(code, v)
        except Exception as e:
          remote = {"kind": "none", "why": str(e)}
        rows.append({"code": code, "variant": v, "path": cfg.codes[code]["path"], "remote": remote,
                     "description": cfg.codes[code].get("description", ""),
                     "variant_description": cfg.codes[code].get("variants", {}).get(v, {}).get("description", ""),
                     "cells": {m: self.cell(code, m, v, memo) for m in ms}})
    by_vars = list(dict.fromkeys(v for c in cfg.codes.values() for v in c.get("by", {})))
    machines = [{"name": n, "machine": m["_machine"], "env": m["_env"], "host": m.get("host", ""),
                 "root": m.get("root", "~/shipyard"), "description": m.get("description", ""),
                 "env_description": m.get("_env_description", ""),
                 "facts": {v: text_of(m["vars"][v]) for v in by_vars if v in m.get("vars", {})}}  # (what codes choose by)
                for n, m in cfg.targets.items()]
    checked = self.q("SELECT max(at) AS at FROM remote_checks")
    return {"machines": machines, "rows": rows, "remotes_checked": checked[0]["at"] if checked else None,
            "no_envs": cfg.no_envs, "titles": cfg.titles()}
