"""Starting builds on the machines: their job scripts."""

from __future__ import annotations
import json
import shlex
import time
from pathlib import Path
from typing import TYPE_CHECKING

from ..hub import EOF, SSH, TIMESTAMPER, git, job_script
from ..common import CONFIGURED, KEEP_JOBS, KIND_LABEL, STAGES, log
from ..logs import fingerprint_sh
from ..names import on_branch, ref_name
from ..tunnel import PREFLIGHT

if TYPE_CHECKING:
  from ..machines import Machine


class Launching:
  """Yard: starting builds on the machines."""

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
