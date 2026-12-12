"""Requesting builds, running them on the machines, following them."""

from __future__ import annotations
import json
import re
import shlex
import threading
import time
from collections import defaultdict
from pathlib import Path

from ..hub import EOF, SSH, TIMESTAMPER, git, job_script, job_state_sh
from ..common import (ACTIVE, BAD, CONFIG_LOG_MAX, CONFIGURED, JOB_KINDS, KEEP_JOBS, KIND_LABEL, LOG_CHUNK, MARK, POLL_SECONDS, STAGES,
                      log)
from ..logs import (COUNT_SH, parse_listing, PROGRESS_GREP, fingerprint_diff, fingerprint_sh, log_sections, missing_of, parse_progress,
                    parse_tests, scan_diagnostics, tests_text)
from ..machines import Machine
from ..buildsys import cache_compare, parse_cache
from ..names import base_of, on_branch, parse_spec, ref_name
from ..tunnel import PREFLIGHT


class Jobs:
  """Yard: requesting and running builds."""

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
    return out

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
    return out

  def expand(self, spec: str) -> list[tuple]:
    """code@machine:variant with parts left out: all of them (variant: default)."""
    cfg = self.config()
    code, machine, variant = parse_spec(spec, cfg)
    for part, known, what in ((code, cfg.codes, "code"), (machine, [*cfg.machines, *cfg.targets], "machine")):
      if part and part not in known:
        raise ValueError(f"No {what} {part!r} (known: {', '.join(dict.fromkeys(known))})")
    if code and variant and variant not in cfg.variants(code):
      raise ValueError(f"{code} has no variant {variant!r} (variants: {', '.join(cfg.variants(code))})")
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

  def start(self, build_id):
    """Ship the code and launch the build job on the machine."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    if b["kind"] == "test":
      return self.start_tests(b)
    if b["kind"] in STAGES:
      return self.start_stage(b)
    try:
      cfg = self.config()
      m = self.machine(b["machine"])
      root = self.root(m)
      r = self.render(b["code"], b["machine"], b["variant"], root, build_id)
      self.x("UPDATE builds SET settings=? WHERE id=?", (self.build_settings(b["code"], b["machine"], r["needs"]), build_id))
      run_tests = bool(r["test_sh"]) and (bool(b["run_tests"]) or r["test_on_build"])
      deps = {}
      for d, dv in r["needs"].items():
        dok = self.output(d, b["machine"], dv)
        if not dok:
          raise RuntimeError(f"needs {d}:{dv}, which is not built (installed) on {b['machine']}")
        deps[d] = dok["id"]
      snap = self.snapshot(b["code"], b["variant"], fresh=True)
      if "error" in snap:
        raise RuntimeError(snap["error"])
      self.x("UPDATE builds SET sha=?, base=?, branch=?, dirty=?, subject=?, recipe=?, env_sh=?, build_sh=?, wrapper=?, "
             "deps=?, configure_sh=?, build_type=?, install_sh=?, test_sh=?, run_tests=? WHERE id=?",
             (snap["sha"], snap["base"], snap["branch"], int(snap["dirty"]), snap["subject"], r["recipe"], r["env_sh"],
              r["build_sh"], r["wrapper"], json.dumps(deps), r["configure_sh"], r["build_type_detected"],
              r["install_sh"], r["test_sh"] if run_tests else None, int(run_tests), build_id))
      repo = f"{root}/repos/{b['code']}.git"
      self.push(m, cfg.codes[b["code"]]["path"], repo, snap["sha"], b["machine"], b["variant"])
      if self.one("SELECT state FROM builds WHERE id=?", (build_id,))["state"] != "starting":
        return  # cancelled meanwhile
      jobdir = f"{root}/jobs/{build_id}"
      pid, node = self.launch(m, build_id, jobdir, repo, snap, r, clean=int(b["clean"] or 0),
                              configure="force" if b["reconfigure"] else "auto", test=run_tests)
      self.x("UPDATE builds SET state='running', pid=?, node=?, jobdir=? WHERE id=? AND state='starting'",
             (pid, node, jobdir, build_id))
      log.info(f"build {build_id}: {b['code']}@{b['machine']}:{b['variant']} started on {node}")
    except Exception as e:
      log.warning(f"build {build_id}: {e}")
      self.x("UPDATE builds SET state='failed', finished=?, error=? WHERE id=? AND state IN ('starting', 'queued')",
             (time.time(), str(e), build_id))
    finally:
      self.wake.set()

  def start_stage(self, b):
    """A job of one stage: configure or compile (the code as it is now checked out, nothing else), install (what
    is built), or clean (the build directory)."""
    build_id, kind = b["id"], b["kind"]
    try:
      cfg = self.config()
      m = self.machine(b["machine"])
      root = self.root(m)
      r = self.render(b["code"], b["machine"], b["variant"], root, build_id, targets=(b["target"] or "").split() or None)
      self.x("UPDATE builds SET settings=? WHERE id=?", (self.build_settings(b["code"], b["machine"], r["needs"]), build_id))
      repo, jobdir = f"{root}/repos/{b['code']}.git", f"{root}/jobs/{build_id}"
      if kind in ("configure", "compile"):
        deps = {}
        for d, dv in r["needs"].items():
          dok = self.output(d, b["machine"], dv)
          if dok:
            deps[d] = dok["id"]
          elif kind == "compile":
            raise RuntimeError(f"needs {d}:{dv}, which is not built (installed) on {b['machine']}")
        snap = self.snapshot(b["code"], b["variant"], fresh=True)
        if "error" in snap:
          raise RuntimeError(snap["error"])
        self.x("UPDATE builds SET sha=?, base=?, branch=?, dirty=?, subject=?, recipe=?, env_sh=?, build_sh=?, wrapper=?, "
               "deps=?, configure_sh=?, build_type=? WHERE id=?",
               (snap["sha"], snap["base"], snap["branch"], int(snap["dirty"]), snap["subject"], r["recipe"], r["env_sh"],
                r["build_sh"] if kind == "compile" else None, r["wrapper"], json.dumps(deps), r["configure_sh"],
                r["build_type_detected"], build_id))
        self.push(m, cfg.codes[b["code"]]["path"], repo, snap["sha"], b["machine"], b["variant"])
        if self.one("SELECT state FROM builds WHERE id=?", (build_id,))["state"] != "starting":
          return  # cancelled meanwhile
        pid, node = self.launch(m, build_id, jobdir, repo, snap, r, configure="force" if kind == "configure" else "require",
                                build=kind == "compile", install=False, keep_build_sh=bool(b["target"]),
                                label=KIND_LABEL[kind] + (f" of {b['target']}" if b["target"] else ""))
      elif kind == "install":
        ok = self.built(b["code"], b["machine"], b["variant"])
        if not ok:
          raise RuntimeError("nothing built: nothing to install")
        self.x("UPDATE builds SET sha=?, base=?, branch=?, dirty=?, subject=?, recipe=?, env_sh=?, wrapper=?, deps=?, "
               "install_sh=?, build_type=? WHERE id=?",
               (ok["sha"], ok["base"], ok["branch"], ok["dirty"], ok["subject"], ok["recipe"], r["env_sh"], r["wrapper"],
                ok["deps"], r["install_sh"], ok["build_type"], build_id))
        pid, node = self.launch(m, build_id, jobdir, repo, ok, r, checkout=False, configure="none", build=False, install=True,
                                label="install")
      else:  # clean
        pid, node = self.launch(m, build_id, jobdir, repo, None, r, checkout=False, clean=max(1, int(b["clean"] or 0)), configure="none",
                                build=False, install=False, env=False, label="clean")
      self.x("UPDATE builds SET state='running', pid=?, node=?, jobdir=? WHERE id=? AND state='starting'",
             (pid, node, jobdir, build_id))
      log.info(f"{KIND_LABEL[kind]} {build_id}: {b['code']}@{b['machine']}:{b['variant']} started on {node}")
    except Exception as e:
      log.warning(f"{KIND_LABEL.get(kind, kind)} {build_id}: {e}")
      self.x("UPDATE builds SET state='failed', finished=?, error=? WHERE id=? AND state IN ('starting', 'queued')",
             (time.time(), str(e), build_id))
    finally:
      self.wake.set()

  def start_tests(self, b):
    """A test run: the test step against the build that is there (its source, build directory and
    environment), in a job of its own."""
    try:
      m = self.machine(b["machine"])
      root = self.root(m)
      ok = self.built(b["code"], b["machine"], b["variant"], targets_too=True)
      if not ok:
        raise RuntimeError("nothing built: nothing to test")
      r = self.render(b["code"], b["machine"], b["variant"], root, b["id"], test=b["target"])
      self.x("UPDATE builds SET settings=? WHERE id=?", (self.build_settings(b["code"], b["machine"], r["needs"]), b["id"]))
      if not r["test_sh"]:
        raise RuntimeError(f"no test step (codes.{b['code']}.test)")
      self.x("UPDATE builds SET sha=?, base=?, branch=?, dirty=?, subject=?, tests_of=?, env_sh=?, test_sh=?, wrapper=?, "
             "build_type=? WHERE id=?", (ok["sha"], ok["base"], ok["branch"], ok["dirty"], ok["subject"], ok["id"],
                                         ok["env_sh"], r["test_sh"], r["wrapper"], ok["build_type"], b["id"]))
      v = r["values"]
      jobdir = f"{root}/jobs/{b['id']}"
      cmd = f"""d=$(pwd)
echo "[shipyard] test {b['id']}{' of ' + shlex.quote(b['target']) if b['target'] else ''}: {v['code']}@{v['machine']}:{v['variant']}, of build {ok['id']} ({ok['sha'][:10]}{on_branch(ok)})"
set +e
bash -l "$d/fingerprint.sh" {shlex.quote(v['build'])}/env.sh > "$d/fingerprint" 2> /dev/null < /dev/null
echo "[shipyard] build directory: {v['build']}"
{self.requires_step(r)}export CLICOLOR_FORCE=1 FORCE_COLOR=1
{self.test_step(r)}exit $(cat "$d/test_exit")
"""
      pid, node = self.start_job(m, b["id"], jobdir, {"test.sh": r["test_sh"], "fingerprint.sh": fingerprint_sh(r["requires_env"]),
                                                      "cmd.sh": cmd}, r["wrapper"])
      self.x("UPDATE builds SET state='running', pid=?, node=?, jobdir=? WHERE id=? AND state='starting'", (pid, node, jobdir, b["id"]))
      log.info(f"test run {b['id']}: {b['code']}@{b['machine']}:{b['variant']} (build {ok['id']}) started on {node}")
    except Exception as e:
      log.warning(f"test run {b['id']}: {e}")
      self.x("UPDATE builds SET state='failed', finished=?, error=? WHERE id=? AND state IN ('starting', 'queued')",
             (time.time(), str(e), b["id"]))
    finally:
      self.wake.set()

  def start_job(self, m: Machine, build_id, jobdir, files: dict, wrapper, tunnel=None) -> tuple[int, str]:
    """Write files (with cmd.sh) into a fresh job directory on the machine and start the job detached. tunnel:
    its downloads through shipyard (the code's tunnel: "all" or hosts; tunnel.py), in the job's environment."""
    q = shlex.quote
    tlines, tenv = self.tunnel_job(m, tunnel, f"build {build_id}") if tunnel else ("", None)
    writes = "".join(f"cat > \"$d/{name}\" <<'{EOF}'\n{text}{'' if text.endswith(chr(10)) else chr(10)}{EOF}\n"
                     for name, text in files.items())
    out = m.sh(f"""set -e
d={q(jobdir)}
rm -rf "$d"; mkdir -p "$d"
{writes}cat > "$d/ts.py" <<'{EOF}'
{TIMESTAMPER}{EOF}
cat > "$d/job.sh" <<'{EOF}'
{job_script(wrapper)}{EOF}
cd "$d"
touch heartbeat
{tlines}setsid nohup bash job.sh shipyard_build_{build_id}. </dev/null >/dev/null 2>&1 &
echo "$! $(hostname)"
(cd .. && for old in $(ls -1t | tail -n +{KEEP_JOBS + 1}); do [ -e "$old/exit" ] && rm -rf "$old"; done) || true  # (finished ones)
""", timeout=120, env=tenv)
    pid, node = out.decode().split()[-2:]
    return int(pid), node

  @staticmethod
  def test_step(r) -> str:
    """Shell of the job: the test step (inside test_wrapper, e.g. srun on a node with GPUs); its exit code
    goes to test_exit, and failing tests do not fail the build."""
    return f"""echo test > "$d/phase"
echo "[shipyard] test"
{r['test_wrapper'] + ' ' if r['test_wrapper'] else ''}bash -l "$d/test.sh" < /dev/null
echo $? > "$d/test_exit"
"""

  def push(self, m: Machine, path, repo, sha, target, variant):
    """The commit into the bare repository on the machine (created if needed), over the shared ssh connection;
    the ref keeps it: refs/shipyard/VARIANT (VARIANT%ENV in an environment: the repository is the machine's)."""
    # (made beside it and moved in whole: two builds of the code starting at once both make it, one wins)
    m.sh(f"""r={shlex.quote(repo)}
[ -d "$r" ] || {{ mkdir -p "$(dirname "$r")" && t=$(mktemp -d "$r.XXXXXX") && chmod "$(umask -S)" "$t" && git init -q --bare "$t" \\
  && {{ mv "$t" "$r" 2>/dev/null; rm -rf "${{t:?}}" "${{r:?}}/${{t##*/}}"; [ -d "$r" ]; }}; }}""", timeout=60)
    url = repo if m.local else f"{m.host}:{repo}"
    git("push", "-q", "--no-verify", url, f"+{sha}:refs/shipyard/{ref_name(target, variant)}", cwd=Path(path).expanduser(),
        env={"GIT_SSH_COMMAND": shlex.join(SSH)}, timeout=3600)

  def launch(self, m: Machine, build_id, jobdir, repo, snap, r, *, checkout=True, clean=False, configure="auto",
             build=True, install=None, test=False, env=True, label="update", keep_build_sh=False) -> tuple[int, str]:
    """Write a job into a fresh job directory on the machine and start it. The steps, in this order: checkout
    (of snap), clean (1: the build directory; 2: the install prefix too), (the environment, if env), configure (auto: when needed, force, require: only that it was,
    none), build, install (None: if the code has an install step), test."""
    v = r["values"]
    q = shlex.quote
    src, build_dir, prefix = q(v["src"]), q(v["build"]), q(v["prefix"])
    install = bool(r["install_sh"]) if install is None else install
    what = f"{v['code']}@{v['machine']}{'%' + v['env'] if v.get('env') else ''}:{r.get('variant') or v['variant']}"
    desc = (f", {snap['sha'][:10]}{on_branch(snap)}" + (" (with uncommitted changes)" if snap["dirty"] else "")) if snap else ""
    marker = f"{build_dir}/{CONFIGURED}"
    cmd = [f"""d=$(pwd)
config_state() {{ cat {marker} > "$d/config_state" 2> /dev/null || : > "$d/config_state"; }}  # (how the build directory is configured now)
trap config_state EXIT
echo "[shipyard] {label} {build_id}: {what}{desc}"
set -e
"""]
    tunnel = r.get("tunnel") if env else None
    if tunnel:
      cmd.append(PREFLIGHT)
    if checkout:
      sha = q(snap["sha"])
      cmd.append(f"""git --git-dir={q(repo)} worktree prune
if [ -e {src}/.git ]; then
  git -C {src} checkout -q --detach -f {sha}
else
  mkdir -p "$(dirname {src})"
  git --git-dir={q(repo)} worktree add -q --detach -f {src} {sha}
fi
if [ -f {src}/.gitmodules ]; then git -C {src} submodule update -q --init --recursive; fi
echo "[shipyard] source: {v['src']}"
""")
      if r.get("prepare_sh"):  # (a study's changes to the source: its files of the code filled in, its scripts)
        cmd.append('echo "[shipyard] the study\'s changes to the source"\nbash -l "$d/prepare.sh" "$d/env.sh" < /dev/null || exit $?\n')
    if clean:
      cmd.append(self.clean_step(src, build_dir, prefix if clean >= 2 else None))
    if env:
      scripts = '"$d/env.sh"' if keep_build_sh else '"$d/env.sh" "$d/build.sh"'  # (a Build of some targets: the scripts stay)
      copies = "" if keep_build_sh else " ".join(f'cp "$d/{k}.sh" {build_dir}/;' if r[k + "_sh"] else f'rm -f {build_dir}/{k}.sh;'
                                                 for k in ("configure", "install", "test"))
      cmd.append(f"""mkdir -p {build_dir} {prefix}
{f'cp {scripts} {build_dir}/' + chr(10) + copies if checkout else ''}
set +e
rm -f "$d/env_errors" "$d/env_errors.stderr"
bash -l "$d/fingerprint.sh" "$d/env.sh" "$d/env_errors" > "$d/fingerprint" 2> /dev/null < /dev/null
echo "[shipyard] modules: $(grep -m1 '^modules' "$d/fingerprint" | cut -c9- | grep . || echo '(no module command)')"
echo "[shipyard] build directory: {v['build']}"
{self.env_step()}{self.requires_step(r)}# Colored output although it goes to a file (the page shows the colors; env.sh may switch it off again):
# ninja, make and cmake (CLICOLOR_FORCE), compiler diagnostics in cmake projects (CMAKE_COLOR_DIAGNOSTICS,
# cmake 3.24+, set when configuring), and other tools (FORCE_COLOR).
export CLICOLOR_FORCE=1 CMAKE_COLOR_DIAGNOSTICS=ON FORCE_COLOR=1
""")
    else:
      cmd.append("set +e\n")
    if configure in ("auto", "force"):
      cmd.append(self.configure_step(build_dir, r, configure == "force", src))
    elif configure == "require":
      cmd.append(self.require_configured(build_dir, r))
    if build:
      cmd.append('echo build > "$d/phase"\necho "[shipyard] build"\nbash -l "$d/build.sh" < /dev/null || exit $?\n')
    if install:
      cmd.append('echo install > "$d/phase"\necho "[shipyard] install"\nbash -l "$d/install.sh" < /dev/null || exit $?\n')
      # (an install step that copies elsewhere: studies would run an empty {prefix}; a warning of the install part)
      cmd.append(f'[ -n "$(ls -A {prefix} 2> /dev/null)" ] || echo "warning: the install step put nothing into {{prefix}} '
                 f'({v["prefix"]}): studies run what is there. Copy the programs into it (mkdir -p {{prefix}}/bin; '
                 f'cp app {{prefix}}/bin/), or leave the install step out (then they run {{build}}/...)"\n')
    if test:
      cmd.append(self.test_step(r))
    cmd.append("exit 0\n")
    files = {"env.sh": r["env_sh"], "build.sh": r["build_sh"], "configure.sh": r["configure_sh"] or "",
             "install.sh": r["install_sh"] or "", "test.sh": r["test_sh"] or "",
             "fingerprint.sh": fingerprint_sh(r["requires_env"]), "cmd.sh": "".join(cmd),
             **({"prepare.sh": r["prepare_sh"]} if checkout and r.get("prepare_sh") else {})}
    return self.start_job(m, build_id, jobdir, files, r["wrapper"] if env else "", tunnel)

  @staticmethod
  def require_configured(build, r) -> str:
    """Shell of the job (Build, the stage): stop unless the build directory is configured (the code has a configure
    step); say so if it was configured differently from what the configure step is now."""
    if not r["configure_sh"]:
      return ""
    marker, key = f"{build}/{CONFIGURED}", shlex.quote(r["configure_key"])
    return f"""last=$(cat {marker} 2> /dev/null)
if [ -z "$last" ] || [ "$last" = unfinished ]; then
  echo unconfigured > "$d/phase"
  echo "[shipyard] not configured$([ "$last" = unfinished ] && echo ' (the last configure step did not finish)'): Configure first (or Update)"
  exit 4
fi
if [ "$last" != {key} ]; then
  echo "[shipyard] note: configured with another configure step, environment or wrapper than now: Configure (or Update) applies them"
fi
"""

  @staticmethod
  def clean_step(src, build, prefix=None) -> str:
    """Shell of the job: a clean build. The build directory goes (with the cmake cache, and the marker
    of the configure step), and so does what is not tracked in the checkout (objects of in-source
    builds); both are shipyard's own (under its root), never the local clone. The install prefix stays,
    unless given: then it goes too (what an earlier install left there, which a configure may find again:
    find_package searches the install prefix)."""
    wipe = f"""case {prefix} in */install/*) ;; *) echo "[shipyard] clean: {prefix} does not look like an install prefix of shipyard's: not removed"; exit 2;; esac
echo "[shipyard] clean: removing the install prefix {prefix}"
rm -rf {prefix}
""" if prefix else ""
    return f"""case {build} in */build/*) ;; *) echo "[shipyard] clean: {build} does not look like a build directory"; exit 2;; esac
{wipe}echo "[shipyard] clean: removing the build directory and untracked files in the checkout"
rm -rf {build}
if [ -e {src}/.git ]; then
  git -C {src} clean -q -ffdx
  if [ -f {src}/.gitmodules ]; then git -C {src} submodule foreach -q --recursive git clean -q -ffdx; fi
fi
echo "[shipyard] clean: done{' (the install prefix too)' if prefix else ' (the install prefix stays)'}"
"""

  @staticmethod
  def env_step() -> str:
    """Shell of the job: stop before anything is configured or built if a line of env.sh failed (a command not
    found, a module that does not load …), with the line and what it printed."""
    return r"""if [ -s "$d/env_errors" ]; then
  echo env > "$d/phase"
  echo "[shipyard] the environment (env.sh) failed:"
  head -n 5 "$d/env_errors" | sed 's/^line \([0-9]*\): /env.sh:\1: error: /'  # (as an error: Warnings & errors lists it)
  if [ -s "$d/env_errors.stderr" ]; then echo "[shipyard] it printed:"; tail -n 20 "$d/env_errors.stderr"; fi
  echo "[shipyard] fix the env lines of the machine, its environment or the code (Commands: env.sh)"
  exit 3
fi
"""

  @staticmethod
  def requires_step(r) -> str:
    """Shell of the job: stop before anything is configured or built if a variable the code
    requires (requires_env) is not set by the environment (as fingerprint.sh found it)."""
    if not r["requires_env"]:
      return ""
    return f"""missing=$(grep '^missing ' "$d/fingerprint" | cut -c9- | tr '\\n' ' ' | sed 's/ *$//')
if [ -n "$missing" ] || [ ! -s "$d/fingerprint" ]; then
  echo env > "$d/phase"
  echo "${{missing:-{' '.join(r['requires_env'])}}}" > "$d/missing"
  echo "[shipyard] environment variables not set: ${{missing:-(could not check: {' '.join(r['requires_env'])})}}"
  echo "error: environment variables not set (requires_env): ${{missing:-{' '.join(r['requires_env'])} (could not check)}}"
  echo "[shipyard] {r['values']['code']} requires them (requires_env): set them in the env of the machine or of the code"
  exit 3
fi
grep '^required ' "$d/fingerprint" | sed 's/^required /[shipyard] required: /'
"""

  @staticmethod
  def configure_step(build, r, reconfigure, src=None) -> str:
    """Shell of the job: the configure step, if the code has one and it is needed: the first time in
    this build directory, when the environment, the configure step or the wrapper changed, or asked for.
    The config.log it wrote (autotools: in the build directory, or the source's for one in the source), also
    when it failed: into the job directory (the build view shows it)."""
    if not r["configure_sh"]:
      return 'echo "[shipyard] configure: none (no configure step)"\n'
    marker, key = f"{build}/{CONFIGURED}", shlex.quote(r["configure_key"])
    return f"""last=$(cat {marker} 2> /dev/null)
if [ {int(reconfigure)} = 1 ]; then why="asked for"
elif [ -z "$last" ]; then why="first time in this build directory"
elif [ "$last" = unfinished ]; then why="the last one did not finish"
elif [ "$last" != {key} ]; then why="the environment, the configure step or the wrapper changed"
else why=; fi
if [ -n "$why" ]; then
  echo "[shipyard] configure ($why)"
  echo configure > "$d/phase"
  echo unfinished > {marker}
  bash -l "$d/configure.sh" < /dev/null; rc=$?
  for f in {build}/config.log {src or build}/config.log; do  # (written by this configure: newer than the job's scripts)
    if [ -f "$f" ] && [ "$f" -nt "$d/configure.sh" ]; then cp "$f" "$d/config.log"; break; fi
  done
  [ $rc = 0 ] || exit $rc
  echo {key} > {marker}
  echo ran > "$d/configured"
else
  echo "[shipyard] configure: skipped (as last time; Configure runs it anyway)"
  echo skipped > "$d/configured"
fi
"""

  def poller(self):
    while True:
      try:
        self.poll()
        self.poll_runs()
      except Exception:
        log.exception("poller")
      time.sleep(POLL_SECONDS)

  @staticmethod
  def memory_sh(b) -> str:
    """Shell on the machine: the resident memory (kB) and number of the build's processes (its session),
    and the machine's total and available memory (kB); nothing if it runs on another node (it cannot be seen)."""
    d = shlex.quote(b["jobdir"])
    return (f's=$(cat {d}/session 2>/dev/null); if [ -n "$s" ] && [ "$(hostname)" = {shlex.quote(b["node"] or "")} ]; then '
            f'echo "$(ps -o rss= -s "$s" 2>/dev/null | awk \'{{t+=$1; n++}} END {{print t+0, n+0}}\') '
            f'$(awk \'/^MemTotal:/ {{t=$2}} /^MemAvailable:/ {{a=$2}} END {{print t+0, a+0}}\' /proc/meminfo)"; fi')

  def poll(self):
    running = self.q("SELECT * FROM builds WHERE state='running'")
    by_machine = defaultdict(list)
    for b in running:
      by_machine[base_of(b["machine"])].append(b)  # (one call per machine)
    for name, builds in by_machine.items():
      try:
        m = self.machine(name)
        if m.disconnected:
          continue
        # its state, the end of its log, and the last line that says where it is (from the whole log:
        # the end may be all warnings)
        parts = [f'echo "{MARK} {b["id"]} {job_state_sh(shlex.quote(b["jobdir"]))}"; '
                 f'tail -c 6000 {shlex.quote(b["jobdir"])}/log 2>/dev/null; echo; echo "{MARK}P"; '
                 f'{PROGRESS_GREP} {shlex.quote(b["jobdir"])}/log 2>/dev/null | tail -n 1; echo "{MARK}M"; '
                 f'{self.memory_sh(b)}; echo "{MARK}W"; {COUNT_SH.replace("{log}", shlex.quote(b["jobdir"]) + "/log")}'
                 for b in builds]
        out = m.sh("\n".join(parts) + "\ntrue", timeout=60).decode("utf-8", "replace")
        self.poll_errors.pop(name, None)
      except Exception as e:
        self.poll_errors[name] = str(e)
        continue
      for chunk in out.split(MARK + " ")[1:]:
        head, _, rest = chunk.partition("\n")
        rest, _, counts = rest.rpartition(MARK + "W\n")
        rest, _, mem = rest.rpartition(MARK + "M\n")
        tail, _, where = rest.rpartition(MARK + "P\n")
        bid, state = (head.split() + ["lost"])[:2]
        bid = int(bid)
        self.track_memory(bid, mem)
        self.track_counts(bid, counts)
        if self.tails.get(bid) != tail:
          self.tails[bid] = tail
          self.track_progress(bid, where or tail)
          self.changed()
        if state != "running":
          self.finish(m, bid, int(state) if state.lstrip("-").isdigit() else None)

  def track_progress(self, bid, tail):
    """The progress of a running build and the time it needs still, at the pace since its first
    progress line (a configure step in between starts over)."""
    p = parse_progress(tail)
    old = self.progress.get(bid) or {}
    if p is None:
      return
    if "pct" not in p:
      if old.get("phase") == p["phase"] and p["phase"] == "build" and "pct" in old:
        return  # (warnings after the last progress line, or the log tail is all diagnostics)
      self.progress[bid] = p
      self.save_progress(bid)
      return
    now = time.time()
    if old.get("phase") != "build" or "t0" not in old or p["pct"] < old.get("p0", 0):
      p["t0"], p["p0"] = now, p["pct"]
    else:
      p["t0"], p["p0"] = old["t0"], old["p0"]
    gained, spent = p["pct"] - p["p0"], now - p["t0"]
    p["eta"] = spent * (100 - p["pct"]) / gained if gained > 0 and spent > 5 else None
    self.progress[bid] = p
    self.save_progress(bid)

  def track_counts(self, bid, text):
    nums = [int(x) for x in text.split() if x.isdigit()]
    if len(nums) == 2 and self.live_counts.get(bid) != nums:
      self.live_counts[bid] = nums
      self.x("UPDATE builds SET live_counts=? WHERE id=?", (json.dumps({"warnings": nums[0], "errors": nums[1]}), bid))

  def track_memory(self, bid, text):
    nums = text.split()
    if len(nums) != 4 or not all(n.isdigit() for n in nums):
      return
    rss, procs, total, avail = map(int, nums)
    if not procs:
      return
    old = self.memory.get(bid) or {}
    m = {"rss": rss, "procs": procs, "total": total, "avail": avail, "peak": max(rss, old.get("peak", 0))}
    if m != old:
      self.memory[bid] = m
      self.x("UPDATE builds SET memory=?, peak_mem=? WHERE id=?", (json.dumps(m), m["peak"], bid))

  def save_progress(self, bid):
    """(in the database: other shipyard processes, e.g. status, show it too)"""
    p = self.progress.get(bid)
    self.x("UPDATE builds SET progress=? WHERE id=?", (json.dumps(dict(p, at=time.time())) if p else None, bid))

  def progress_of(self, b) -> dict | None:
    if not b or b["state"] != "running":
      return None
    p = self.progress.get(b["id"])
    if p is None:  # (followed by another shipyard process)
      p = json.loads(self.one("SELECT progress FROM builds WHERE id=?", (b["id"],))["progress"] or "null")
      if p and p.get("eta") is not None:
        p["eta"] = max(0, p["eta"] - (time.time() - p["at"]))
    p = {k: v for k, v in p.items() if k not in ("t0", "p0", "at")} if p else {}
    mem = self.memory.get(b["id"])
    if mem is None:
      mem = json.loads(self.one("SELECT memory FROM builds WHERE id=?", (b["id"],))["memory"] or "null")
    if mem:
      p["mem"] = mem
    counts = json.loads(self.one("SELECT live_counts FROM builds WHERE id=?", (b["id"],))["live_counts"] or "null")
    if counts:
      p["counts"] = counts
    return p or None

  def finish(self, m: Machine, build_id, rc):
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    d = shlex.quote(b["jobdir"])
    try:
      out = m.sh(f'cat {d}/phase {d}/configured 2>/dev/null; echo "test_exit=$(cat {d}/test_exit 2>/dev/null)"; '
                 f'echo "config_state=$(cat {d}/config_state 2>/dev/null || echo "?")"; '
                 f'echo "{MARK}"; cat {d}/missing 2>/dev/null; echo "{MARK}"; head -n 1 {d}/env_errors 2>/dev/null; echo "{MARK}"; '
                 f'cat {d}/fingerprint 2>/dev/null; echo "{MARK}"; cat {d}/log 2>/dev/null; true', timeout=300)
      head, missing, env_err, fp, text = out.split(MARK.encode() + b"\n", 4)
      missing = missing.decode().split()
      env_err = env_err.decode("utf-8", "replace").strip()
      (self.logs / f"{build_id}.log").write_bytes(text)  # (as it is: offsets stay those of the log on the machine)
      self.x("UPDATE builds SET sections=? WHERE id=?", (json.dumps(log_sections(text)), build_id))
      fp = fp.decode("utf-8", "replace")
      words = head.decode().split()
      phase = next((w for w in words if w in ("env", "configure", "unconfigured", "build", "install", "test")), None)
      config_state = next((w[13:] for w in words if w.startswith("config_state=")), "?")
      config_state = None if config_state == "?" else config_state
      configured = next((w for w in words if w in ("ran", "skipped")), None)
      test_exit = next((int(w[10:]) for w in words if w.startswith("test_exit=") and w[10:].lstrip("-").isdigit()), None)
    except Exception as e:
      log.warning(f"build {build_id}: could not fetch its log: {e}")
      fp, phase, configured, missing, text, test_exit, config_state, env_err = "", None, None, [], b"", None, None, ""
    try:  # (the config.log of its configure step, if it wrote one: autotools)
      cl = m.sh(f'[ -f {d}/config.log ] && tail -c {CONFIG_LOG_MAX} {d}/config.log; true', timeout=300)
      if cl:
        (self.logs / f"{build_id}.config.log").write_bytes(cl)
    except Exception as e:
      log.warning(f"build {build_id}: could not fetch its config.log: {e}")
    tests = parse_tests(text, test_exit) if test_exit is not None else None
    cancelled = b["error"] == "cancelling"
    state = "lost" if rc is None else "done" if rc == 0 else "cancelled" if cancelled else "failed"
    error = (f"No heartbeat for a while (killed? the machine rebooted?): see {b['jobdir']}" if rc is None
             else None if rc == 0 else "cancelled" if cancelled
             else f"the environment (env.sh) failed on {b['machine']}: {env_err}" if phase == "env" and env_err
             else f"environment variables not set on {b['machine']}: {', '.join(missing)}" if phase == "env"
             else f"configure step failed: exit code {rc}" if phase == "configure"
             else "not configured: Configure first (or Update)" if phase == "unconfigured"
             else f"install step failed: exit code {rc}" if phase == "install"
             else tests_text(tests) if b["kind"] == "test" and tests else f"exit code {rc}")
    if b["kind"] == "test" and b["target"] and tests and tests.get("total") == 0 and state == "done":
      state, error = "failed", f"no test matches {b['target']}"
    if error and rc and re.search(rb"Does not match the generator used previously|CMakeCache\.txt directory .* is different", text or b""):
      error += "; the build directory was configured differently before: Clean, then Update starts it anew"
    self.x("UPDATE builds SET state=?, exit_code=?, finished=?, error=?, fingerprint=?, phase=?, configured=?, tests=?, "
           "config_state=? WHERE id=? AND state='running'", (state, rc, time.time(), error, fp or None, phase, configured,
                                                             json.dumps(tests) if tests else None, config_state, build_id))
    self.tails.pop(build_id, None)
    self.progress.pop(build_id, None)
    self.memory.pop(build_id, None)
    self.live_counts.pop(build_id, None)
    self.x("UPDATE builds SET progress=NULL, memory=NULL, live_counts=NULL WHERE id=?", (build_id,))
    self.diagnostics(build_id)
    log.info(f"build {build_id}: {b['code']}@{b['machine']}:{b['variant']} {state}")
    if state == "done" and (b["kind"] or "build") in ("build", "compile", "configure"):  # (its targets and tests now)
      threading.Thread(target=self.list_after_build, args=(b["code"], b["machine"], b["variant"]), daemon=True).start()
    if state in ("done", "failed") and (b["kind"] or "build") in ("build", "configure") and configured == "ran":  # (what CMake made of it)
      threading.Thread(target=self.cache_after_build, args=(b["code"], b["machine"], b["variant"], build_id), daemon=True).start()
    self.wake.set()

  def diagnostics(self, build_id) -> dict | None:
    """The warnings and errors of a finished job (scanned from its log once, then kept), by part of the log;
    new: the warnings of a part that the last successful job before it that ran that part did not have."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    if b["state"] in ACTIVE:
      return None
    f = self.logs / f"{build_id}.log"
    if b["warnings"] is None or (b["diag_parts"] is None and f.exists()):  # (also: scanned before it had parts)
      if not f.exists():
        return None
      d = scan_diagnostics(f.read_bytes())
      earlier = self.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state='done' AND id<? "
                       "ORDER BY id DESC LIMIT 30", (b["code"], b["machine"], b["variant"], build_id))
      new, compared = 0, False
      for part in {x["phase"] for x in d["items"]}:
        prev = next((e for e in earlier if part == "prep" or part in (self.sections_of(e) or {})), None)
        before = self.diagnostics(prev["id"]) if prev else None
        if before is None:
          continue
        compared = True
        # new: not in that part before, by file and message (a warning that only moved a few lines is old)
        old = {(x["kind"], x["file"], x["msg"]) for x in before["items"] if x.get("phase", "build") == part}
        for x in d["items"]:
          if x["phase"] == part and x["kind"] == "warning" and (x["kind"], x["file"], x["msg"]) not in old:
            x["new"] = True
            new += 1
      new = new if compared else None
      self.x("UPDATE builds SET warnings=?, warnings_total=?, warnings_new=?, errors=?, cmake_warnings=?, diagnostics=?, "
             "diag_parts=? WHERE id=?", (d["warnings"], d["warnings_total"], new, d["errors"], d["cmake_warnings"],
                                         json.dumps(d["items"]), json.dumps(d["parts"]), build_id))
      return dict(d, warnings_new=new)
    return {"warnings": b["warnings"], "warnings_total": b["warnings_total"], "warnings_new": b["warnings_new"],
            "errors": b["errors"], "cmake_warnings": b["cmake_warnings"], "items": json.loads(b["diagnostics"] or "[]"),
            "parts": json.loads(b["diag_parts"] or "{}")}

  def cancel(self, build_id):
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    if b["state"] in ("queued", "starting"):
      self.x("UPDATE builds SET state='cancelled', finished=?, error='cancelled' WHERE id=? AND state IN ('queued', 'starting')",
             (time.time(), build_id))
    elif b["state"] == "running":
      self.x("UPDATE builds SET error='cancelling' WHERE id=?", (build_id,))
      self.machine(b["machine"]).sh(f"touch {shlex.quote(b['jobdir'])}/cancel", timeout=30)
    else:
      raise ValueError(f"Build {build_id} is {b['state']}")
    self.wake.set()

  def config_log(self, build_id) -> dict:
    """The config.log of a build's configure step (autotools), or of the last one before it that has one (its
    configure skipped: the build directory as that one configured it): {build (whose), text, size, cut (only its
    end: a long one)}; build None: none."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    for x in [b] + self.q("SELECT id FROM builds WHERE code=? AND machine=? AND variant=? AND id<? ORDER BY id DESC LIMIT 200",
                          (b["code"], b["machine"], b["variant"], build_id)):
      f = self.logs / f"{x['id']}.config.log"
      if f.exists():
        data = f.read_bytes()
        return {"build": x["id"], "text": data.decode("utf-8", "replace"), "size": len(data), "cut": len(data) >= CONFIG_LOG_MAX}
    return {"build": None, "text": "", "size": 0, "cut": False}

  def read_log(self, build_id, offset=0, part=None) -> tuple[str, int, str, int]:
    """(log text from byte offset, at most LOG_CHUNK bytes, the new offset, state, the size of the whole log).
    A running build is read on its machine. part: only that part of a finished job's log (offsets within it)."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    f = self.logs / f"{build_id}.log"
    if part:
      rng = (self.sections_of(b) or {}).get(part)
      if not rng or not f.exists():
        return "", 0, b["state"], 0
      start, end = rng
      with open(f, "rb") as fh:
        fh.seek(start + int(offset))
        data = fh.read(max(0, min(LOG_CHUNK, end - start - int(offset))))
      cut = len(data)
      while cut and (data[cut - 1] & 0xC0) == 0x80:
        cut -= 1
      if cut and data[cut - 1] >= 0xC0:
        cut -= 1
      cut = cut if cut else len(data)
      return data[:cut].decode("utf-8", "replace"), int(offset) + cut, b["state"], end - start
    if b["state"] == "running" and b["jobdir"]:
      log_ = shlex.quote(b["jobdir"]) + "/log"
      out = self.machine(b["machine"]).sh(f'echo "$(wc -c < {log_} 2>/dev/null || echo 0)"; '
                                          f"tail -c +{int(offset) + 1} {log_} 2>/dev/null | head -c {LOG_CHUNK}; true", timeout=60)
      head, _, data = out.partition(b"\n")
      size = int(head) if head.strip().isdigit() else 0
    elif f.exists():
      size = f.stat().st_size
      with open(f, "rb") as fh:
        fh.seek(int(offset))
        data = fh.read(LOG_CHUNK)
    else:
      data, size = b"", 0
    if b["error"] and b["state"] in BAD and not f.exists() and offset == 0:
      data += f"[shipyard] {b['error']}\n".encode()
    cut = len(data)
    while cut and (data[cut - 1] & 0xC0) == 0x80:  # (not in the middle of a character)
      cut -= 1
    if cut and data[cut - 1] >= 0xC0:
      cut -= 1
    cut = cut if cut else len(data)
    return data[:cut].decode("utf-8", "replace"), int(offset) + cut, b["state"], max(size, int(offset) + cut)

  def list_names(self, code, machine, variant) -> dict:
    """Run the code's list_targets and list_tests in its build directory on the machine (in its environment and
    wrapper) and keep what they print (listings): {at, targets, tests, error}."""
    m = self.machine(machine)
    r = self.render(code, machine, variant, self.root(m))
    if not r["lists_sh"]:
      raise ValueError(f"{code} has no list_targets or list_tests command (Configuration → {code})")
    build = shlex.quote(r["values"]["build"])
    script = [f'd=$(mktemp -d)\nif [ ! -f {build}/env.sh ]; then echo "{MARK}nobuild"; rm -rf "$d"; exit 0; fi']
    for k, sh in r["lists_sh"].items():
      script.append(f'cat > "$d/{k}.sh" <<\'{EOF}\'\n{sh}{EOF}\n'
                    f'{r["wrapper"]} bash -l "$d/{k}.sh" > "$d/{k}.out" 2> "$d/{k}.err" < /dev/null; rc=$?\n'
                    f'echo "{MARK}{k} $rc"; head -c 4000000 "$d/{k}.out"; echo "{MARK}err"; tail -c 2000 "$d/{k}.err"')
    script.append('rm -rf "$d"')
    out = m.sh("\n".join(script) + "\n", timeout=300).decode("utf-8", "replace")
    if f"{MARK}nobuild" in out:
      raise ValueError(f"{code}@{machine}:{variant} is not built there yet (no build directory): build it first")
    got, errors = {}, []
    for part in out.split(MARK)[1:]:
      head, _, body = part.partition("\n")
      w = head.split()
      if len(w) == 2 and w[0] in ("targets", "tests"):
        k, rc = w[0], w[1]
        got[k] = parse_listing(body, k)
        last = k
      elif w and w[0] == "err" and got:
        if rc != "0" or not got[last]:
          errors.append(f"list_{last}: exit code {rc}" + (f": {body.strip()[-300:]}" if body.strip() else "")
                        + ("" if got[last] else " (no names in its output)"))
    row = {"at": time.time(), "targets": got.get("targets"), "tests": got.get("tests"), "error": "; ".join(errors) or None}
    self.x("INSERT OR REPLACE INTO listings VALUES (?, ?, ?, ?, ?, ?, ?)",
           (code, machine, variant, row["at"], json.dumps(row["targets"]) if row["targets"] is not None else None,
            json.dumps(row["tests"]) if row["tests"] is not None else None, row["error"]))
    return row

  def list_after_build(self, code, machine, variant):
    try:
      if self.render(code, machine, variant)["lists_sh"]:
        self.list_names(code, machine, variant)
    except Exception as e:
      log.info(f"listing the targets of {code}@{machine}:{variant}: {e}")

  def read_cmake_cache(self, code, machine, variant, build_id=None) -> dict:
    """Read CMakeCache.txt in the build directory on the machine and keep its entries: {at, build, entries} (build: the
    job whose configure wrote it, if known: else the last one that configured)."""
    m = self.machine(machine)
    r = self.render(code, machine, variant, self.root(m))
    f = shlex.quote(r["values"]["build"] + "/CMakeCache.txt")
    out = m.sh(f'if [ -f {f} ]; then head -c 20000000 {f}; else echo "{MARK}none"; fi\n', timeout=120).decode("utf-8", "replace")
    if out.startswith(f"{MARK}none"):
      raise ValueError(f"{code}@{machine}:{variant}: no CMakeCache.txt in its build directory (not configured with CMake yet)")
    if build_id is None:
      last = self.q("SELECT id FROM builds WHERE code=? AND machine=? AND variant=? AND configured='ran' ORDER BY id DESC LIMIT 1",
                    (code, machine, variant))
      build_id = last[0]["id"] if last else None
    entries = parse_cache(out)
    row = {"at": time.time(), "build": build_id, "entries": entries}
    self.x("INSERT OR REPLACE INTO cmake_cache VALUES (?, ?, ?, ?, ?, ?)", (code, machine, variant, row["at"], build_id, json.dumps(entries)))
    return row

  def cache_after_build(self, code, machine, variant, build_id):
    try:
      self.read_cmake_cache(code, machine, variant, build_id)
    except Exception as e:
      log.info(f"reading the CMake cache of {code}@{machine}:{variant}: {e}")

  def cmake_cache(self, code, machine, variant) -> dict | None:
    rows = self.q("SELECT * FROM cmake_cache WHERE code=? AND machine=? AND variant=?", (code, machine, variant))
    return {"at": rows[0]["at"], "build": rows[0]["build"], "entries": json.loads(rows[0]["entries"])} if rows else None

  def explain_cache(self, x: dict, code, machine, variant, cache=None) -> dict:
    """x (an explain) with "cache": what CMake's cache in the build directory says of the -D of its configure command."""
    c = cache if cache is not None else self.cmake_cache(code, machine, variant)
    conf = (x.get("commands") or {}).get("configure") or {}
    if c and conf.get("text"):
      preset = {v["key"][7:]: v["final"] for v in x.get("values", []) if v["key"].startswith("option ") and v["events"]
                and v["events"][-1]["action"] == "preset"}
      x["cache"] = {"at": c["at"], "build": c["build"], "compare": cache_compare(conf["text"], c["entries"], preset),
                    "entries": c["entries"]}
    return x

  def listing(self, code, machine, variant) -> dict | None:
    rows = self.q("SELECT * FROM listings WHERE code=? AND machine=? AND variant=?", (code, machine, variant))
    if not rows:
      return None
    x = rows[0]
    return {"at": x["at"], "error": x["error"], **{k: json.loads(x[k]) if x[k] else None for k in ("targets", "tests")}}

  def check(self, code, machine, variant) -> dict:
    """The environment on the machine now, compared with the fingerprint of the last build."""
    ok = self.built(code, machine, variant)
    m = self.machine(machine)
    root = self.root(m)
    r = self.render(code, machine, variant, root)
    script = (f'd=$(mktemp -d)\ncat > "$d/env.sh" <<\'{EOF}\'\n{r["env_sh"]}{EOF}\n'
              f'cat > "$d/fp.sh" <<\'{EOF}\'\n{fingerprint_sh(r["requires_env"])}{EOF}\n'
              f'{r["wrapper"]} bash -l "$d/fp.sh" "$d/env.sh" 2> /dev/null < /dev/null\nrm -rf "$d"\n')
    now = m.sh(script, timeout=180).decode("utf-8", "replace")
    then = (ok or {}).get("fingerprint") or ""
    diff = fingerprint_diff(then, now) if ok else []
    self.x("INSERT OR REPLACE INTO checks VALUES (?, ?, ?, ?, ?, ?, ?)",
           (code, machine, variant, ok["id"] if ok else None, time.time(), now, "\n".join(diff)))
    return {"build": ok["id"] if ok else None, "fingerprint": now, "diff": diff, "missing": missing_of(now),
            "requires_env": r["requires_env"]}
