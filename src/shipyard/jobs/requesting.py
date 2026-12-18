"""Requesting builds, and scheduling them."""

from __future__ import annotations
import json
import re
import threading
import time
from collections import defaultdict

from ..common import ACTIVE, BAD, JOB_KINDS, KIND_LABEL, POLL_SECONDS, STAGES, log
from ..names import base_of, parse_spec


class Requesting:
  """Yard: requesting builds and scheduling them."""

  # requesting builds
  def request(self, specs: list[tuple], deps=True, reconfigure=False, clean=False, tests=False) -> list[int]:
    """Queue builds of (code, machine, variant), and of the codes they need that are stale or
    were never built (deps). Returns the ids of the builds asked for. reconfigure: run their
    configure step even if nothing changed (not that of the codes they need). clean: remove their
    build directory first (and untracked files in their checkout: in-source builds), which configures anew;
    2: their install prefix too.
    tests: run their test step after building (the codes they need: only if test_on_build)."""
    cfg = self.config()
    planned, out, memo = {}, [], {}

    def plan(code, machine, variant, explicit, stack=()):
      key = (code, machine, variant)
      if key in planned:
        return planned[key]
      if key in stack:
        raise ValueError(f"circular needs: {' -> '.join(c for c, _, _ in stack)} -> {code}")
      cfg.check_cell(*key)
      after = []
      for d, dv in cfg.needs(*key).items():
        if deps:
          dep = plan(d, machine, dv, False, stack + (key,))
          if dep:
            after.append(dep)
        else:  # (as it is, after what is under way for it)
          dact = self.last(d, machine, dv, ACTIVE, kind=None)
          if dact:
            after.append(dact["id"])
          elif not self.output(d, machine, dv):
            raise ValueError(f"{code}@{machine}:{variant} needs {d}:{dv}, which was never built there (update with its needs)")
      queued = self.last(*key, ("queued",), kind=None)  # (joined only if it is an update: the jobs of a cell run in order)
      queued = queued if queued and (queued["kind"] or "build") == "build" else None
      if not explicit and not after:
        c = self.cell(*key, memo)
        if c["state"] in ("up to date", "running", "starting") or queued:
          active = self.last(*key, ("queued", "starting", "running"), kind=None)
          planned[key] = active["id"] if active else None
          return planned[key]
      if queued:
        old = json.loads(queued["after"] or "[]")
        self.x("UPDATE builds SET after=?, reconfigure=MAX(COALESCE(reconfigure, 0), ?), clean=MAX(COALESCE(clean, 0), ?), "
               "run_tests=MAX(COALESCE(run_tests, 0), ?) WHERE id=?",
               (json.dumps(sorted(set(old + after))), int(reconfigure and explicit), int(clean) if explicit else 0,
                int(tests and explicit), queued["id"]))
        planned[key] = queued["id"]
      else:
        planned[key] = self.x("INSERT INTO builds (code, machine, variant, state, after, queued, reconfigure, clean, run_tests) "
                              "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?)",
                              (*key, json.dumps(after), time.time(), int(reconfigure and explicit), int(clean) if explicit else 0,
                               int(tests and explicit)))[0]
      return planned[key]

    with self.lock:
      for spec in specs:
        out.append(plan(*spec, True))
    self.wake.set()
    self.builds_said("build", specs, [i for i in planned.values() if i is not None])
    return out

  def builds_said(self, what, specs, ids, target=None):
    """The event of builds asked for (what: build, an update; configure, compile, install, clean, test): 'Update: grid, quda
    on 3 machines (5 builds)'."""
    ids = sorted(set(ids))
    if not ids:
      return
    cfg = self.config()
    codes, machines = list(dict.fromkeys(k[0] for k in specs)), list(dict.fromkeys(base_of(k[1]) for k in specs))
    on = cfg.title("machines", machines[0]) if len(machines) == 1 else f"{len(machines)} machines"
    label = {"build": "Update", "compile": "Build", "test": "Test"}.get(what, what.capitalize())
    text = f"{label}{' ' + target if target else ''}: {', '.join(cfg.title('codes', c) for c in codes[:3])}{f', +{len(codes) - 3} more' if len(codes) > 3 else ''} on {on}"
    self.event(what, "code", codes[0] if len(codes) == 1 else None, text + f" ({len(ids)} build{'s' if len(ids) > 1 else ''})" if what == "build" else text,
               {"builds": ids}, of=[*(("code", c) for c in codes), *(("machine", m) for m in machines)])

  def request_tests(self, specs: list[tuple], target=None) -> list[int]:
    """Queue test runs: the test step against what is built (after a build of it that is queued or
    running), nothing rebuilt. Returns their ids. target: only this test (a name or regex; the code's
    test_target command); its result is not the build's (tests_of)."""
    target = (target or "").strip() or None
    if target and (len(target) > 300 or not target.isprintable()):
      raise ValueError("A test: a name or regex, in a line")
    out = []
    with self.lock:
      for key in specs:
        self.config().check_cell(*key)
        if not self.render(*key, test=target)["test_sh"]:
          raise ValueError(f"{'@'.join(key[:2])}:{key[2]} has no test step (codes.{key[0]}.test)")
        queued = self.last(*key, ("queued",), kind=(*JOB_KINDS, "test"))
        if queued and queued["kind"] == "test" and queued["target"] == target:  # (the last of the cell's queue: joined)
          out.append(queued["id"])
          continue
        doing = self.stage_under_way(key, "test")
        if doing:
          raise ValueError(f"{'@'.join(key[:2])}:{key[2]}: {doing}")
        before, done = self.last(*key, ACTIVE, kind=None), self.built(*key, targets_too=True)
        if not before and not done:
          raise ValueError(f"{'@'.join(key[:2])}:{key[2]} was never built: build it first (or build and test)")
        if not before and done["renamed_from"]:
          raise ValueError(f"{'@'.join(key[:2])}:{key[2]} was built as {done['renamed_from']} (in its directories): build it first (or build and test)")
        out.append(self.x("INSERT INTO builds (code, machine, variant, state, after, queued, kind, target) "
                          "VALUES (?, ?, ?, 'queued', ?, ?, 'test', ?)",
                          (*key, json.dumps([before["id"]] if before else []), time.time(), target))[0])
    self.wake.set()
    self.builds_said("test", specs, out, target)
    return out

  def stage_under_way(self, key, stage) -> str | None:
    """Why a stage of a cell cannot be asked for again now: a job of it is queued or running, or a running job
    (an update) is in that phase; None if it can."""
    part = {"compile": "build"}.get(stage, stage)
    tests_too = None
    for b in self.q(f"SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state IN ({','.join('?' * len(ACTIVE))}) "
                    "ORDER BY id", (*key, *ACTIVE)):
      kind = b["kind"] or "build"
      if kind == stage:
        return f"{KIND_LABEL[kind]} {b['id']} is {b['state']} already"
      if kind == "build" and stage in ("update", "configure", "compile", "install", "test"):  # (an update does those)
        if stage == "test":
          if tests_too is None:
            try:
              tests_too = bool(self.render(*key)["test_on_build"])
            except Exception:
              tests_too = False
          if not (b["run_tests"] or tests_too):
            continue
        does = "configures (if needed), builds and installs" + (" and tests" if stage == "test" else "")
        return f"update {b['id']} is {b['state']}: it {does}"
      if b["state"] == "running" and (self.progress_of(b) or {}).get("phase") == part:
        return f"{KIND_LABEL[kind]} {b['id']} is running its {part} step"
    return None

  def request_stage(self, specs: list[tuple], stage, target=None, install=False) -> list[int]:
    """Queue jobs of one stage (configure, compile, install, clean) of (code, machine, variant): only that, on
    what is there (never the codes it needs), after the jobs queued for it already. Returns their ids.
    target: compile only these targets (names separated by spaces; the code's build_target command), in the
    same build directory; such a Build leaves the build as it was (built() is the last Build of all).
    install: a clean that removes the install prefix too."""
    if stage not in STAGES:
      raise ValueError(f"No stage {stage!r} ({', '.join(STAGES)})")
    if install and stage != "clean":
      raise ValueError("Only a clean removes the install prefix")
    targets = (target or "").split() or None
    if targets and stage != "compile":
      raise ValueError("Only Build builds some targets")
    for t in targets or []:
      if not re.fullmatch(r"[\w.+/:-]+", t):
        raise ValueError(f"Target {t!r}: letters, digits and . _ + / : - only")
    target = " ".join(targets) if targets else None
    out = []
    with self.lock:
      for key in specs:
        self.config().check_cell(*key)
        r, what = self.render(*key, targets=targets), f"{key[0]}@{key[1]}:{key[2]}"
        busy = self.last(*key, ACTIVE, kind=None)  # (it decides what is there when this one runs)
        queued = self.last(*key, ("queued",), kind=(*JOB_KINDS, "test"))
        joins = queued and queued["kind"] == stage and queued["target"] == target  # (the last of the cell's queue: joined)
        doing = None if joins else self.stage_under_way(key, stage)
        if doing:
          raise ValueError(f"{what}: {doing}")
        if stage == "configure" and not r["configure_sh"]:
          raise ValueError(f"{what} has no configure step (codes.{key[0]}.configure)")
        if stage == "install" and not r["install_sh"]:
          raise ValueError(f"{what} has no install step (codes.{key[0]}.install)")
        if not busy and stage == "install" and not self.built(*key):
          raise ValueError(f"{what}: nothing built to install (Build or Update first)")
        if not busy and stage == "compile" and r["configure_sh"]:
          cs = self.configured_as(*key)
          if not ((cs not in ("", "unfinished")) if cs is not None else self.built(*key)):
            raise ValueError(f"{what} is not configured: Configure first (or Update)")
        after = []
        if stage in ("configure", "compile"):  # (the codes it needs: as they are, after what is under way for them)
          for d, dv in r["needs"].items():
            dact = self.last(d, key[1], dv, ACTIVE, kind=None)
            if dact:
              after.append(dact["id"])
            elif stage == "compile" and not self.output(d, key[1], dv):
              raise ValueError(f"{what} needs {d}:{dv}, which is not built there (Update builds it first)")
        level = (2 if install else 1) if stage == "clean" else None  # (a clean: 2, the install prefix too)
        if joins:
          if level:
            self.x("UPDATE builds SET clean=MAX(COALESCE(clean, 0), ?) WHERE id=?", (level, queued["id"]))
          old = json.loads(queued["after"] or "[]")
          if set(after) - set(old):  # (after what is under way for its needs now too)
            self.x("UPDATE builds SET after=? WHERE id=?", (json.dumps(sorted(set(old + after))), queued["id"]))
          out.append(queued["id"])
          continue
        out.append(self.x("INSERT INTO builds (code, machine, variant, state, after, queued, kind, target, clean) "
                          "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?)", (*key, json.dumps(after), time.time(), stage, target,
                                                                         level))[0])
    self.wake.set()
    self.builds_said(stage, specs, out, target or ("with the install prefix" if install else None))
    return out

  def expand(self, spec: str) -> list[tuple]:
    """code@machine:variant with parts left out: all of them (variant: default); a code or machine by its id or
    its title."""
    cfg = self.config()
    code, machine, variant = parse_spec(spec, cfg)
    # (a part parse_spec left as written names nothing: these raise, with what there is by title and id; no
    # cfg.unknown: a title is taken here, so it would only mislead, e.g. on Alps%nosuchenv)
    if code and code not in cfg.codes:
      cfg.resolve("codes", code)
    if machine and machine not in cfg.machines and machine not in cfg.targets:
      cfg.resolve_target(machine)
    if code and variant and variant not in cfg.variants(code):
      raise ValueError(f"{cfg.title('codes', code)} has no variant {variant!r} (variants: {', '.join(cfg.variants(code))})")
    out = [(c, m, variant or "default") for c in ([code] if code else cfg.codes) if (variant or "default") in cfg.variants(c)
           for m in cfg.machines_of(c, variant or "default") if not machine or machine in (m, base_of(m))]
    if not out and machine in cfg.no_envs:
      raise ValueError(f"{machine} has no environment, so nothing is built there: add one ([machines.{machine}.envs.NAME], "
                       f"with the env lines that load it)")
    if not out:
      raise ValueError(f"{spec}: nothing to build there")
    return out

  # running builds
  def scheduler(self):
    while True:
      try:
        self.schedule()
        self.advance_studies()
      except Exception:
        log.exception("scheduler")
      self.wake.wait(POLL_SECONDS)
      self.wake.clear()

  def schedule(self):
    builds = self.q("SELECT * FROM builds WHERE state IN ('queued', 'starting', 'running') ORDER BY id")
    busy = defaultdict(int)
    cells = set()  # cells with a job running, or one queued before that waits: the jobs of a cell run in order
    for b in builds:
      if b["state"] != "queued":
        busy[base_of(b["machine"])] += 1  # (max_builds: of the machine, all its environments together)
        cells.add((b["code"], b["machine"], b["variant"]))
    for b in builds:
      if b["state"] != "queued":
        continue
      after = json.loads(b["after"] or "[]")
      states = {r["id"]: r["state"] for r in self.q(f"SELECT id, state FROM builds WHERE id IN ({','.join('?' * len(after))})", after)} if after else {}
      failed = [i for i in after if states.get(i) in BAD]
      if failed:
        self.x("UPDATE builds SET state='skipped', finished=?, error=? WHERE id=? AND state='queued'",
               (time.time(), f"build {failed[0]} (that it needs) did not succeed", b["id"]))
        continue
      key = (b["code"], b["machine"], b["variant"])
      if any(states.get(i) != "done" for i in after):
        cells.add(key)
        continue
      try:
        m = self.machine(b["machine"])
      except ValueError as e:
        self.x("UPDATE builds SET state='failed', finished=?, error=? WHERE id=?", (time.time(), str(e), b["id"]))
        continue
      if m.disconnected or busy[m.name] >= m.max_builds or key in cells:
        cells.add(key)
        continue
      if self.x("UPDATE builds SET state='starting', started=? WHERE id=? AND state='queued'", (time.time(), b["id"]))[1]:
        busy[m.name] += 1
        cells.add(key)
        t = threading.Thread(target=self.start, args=(b["id"],), daemon=True)
        self.starting = [x for x in self.starting if x.is_alive()] + [t]
        t.start()
