"""Verifying a study's job scripts on the machines (tab Verify): the programs they launch found in the run
environment, and every library they need found by the loader (ldd). What was verified is remembered: a run on a
machine not verified (or its job script, environment or build changed since) is noticed before it goes in."""

from __future__ import annotations
import hashlib
import json
import re
import shlex
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from ..hub import EOF
from ..names import as_word
from ..studies import split_key, uenv_run, SKIP_LINE, script_header_end, job_script
from .helpers import cells_of, view_of, on_target

if TYPE_CHECKING:
  from ..studies import Study

# libraries often only on compute nodes (the GPU driver, the network): not found on a login node, a warning only
NODE_ONLY = re.compile(r"^(libcuda\.so|libnvidia-|libnvcuvid|libcxi\.so|libpmi2?\.so)")
ROOT = "\x00shipyard-root"  # (the machine's root while the check is worked out: the same whether it is resolved yet)
BUILD_PATH = re.compile(r"\{(?:[A-Za-z_][\w-]*(?::[\w-]+)?\.)?(?:prefix|build|src)\}")


def words_of(line: str) -> list[str]:
  """The words of a line of a job script, spaces inside {…} kept ({a * b} is one word)."""
  out, cur, depth = [], "", 0
  for ch in line:
    if ch == "{":
      depth += 1
    elif ch == "}" and depth:
      depth -= 1
    if ch.isspace() and not depth:
      if cur:
        out.append(cur)
      cur = ""
    else:
      cur += ch
  return out + ([cur] if cur else [])


def program_of(words: list[str]) -> str | None:
  """The program of the words after a launcher: the first that is not an option (nor VAR=value, nor the value of
  an option before it); one with a path ({prefix}/…, a /) first. None: none."""
  cands, values, after_opt = [], [], False
  for w in words:
    if w in (";", "&&", "||", "|", "&") or w.startswith((">", "2>", "<", "#")):
      break
    if w.startswith("-") and len(w) > 1:
      after_opt = "=" not in w  # (-n 4, --ntasks 4: the next word may be its value)
      continue
    pathlike = bool(BUILD_PATH.search(w)) or "/" in w
    if after_opt and not pathlike:
      after_opt = False
      values.append(w)
      continue
    after_opt = False
    if not re.match(r"^[A-Za-z_]\w*=", w):
      cands.append(w)
  cands = cands or [w for w in values if not re.match(r"^[\d{}.]+$", w)]  # (--exclusive prog: prog)
  return next((w for w in cands if BUILD_PATH.search(w) or "/" in w), cands[0] if cands else None)


def launched_programs(text: str) -> list[dict]:
  """The programs a job script launches: on each line with {launcher}, the program after it; on a line that begins
  with a program of a build ({prefix}/…, {CODE.prefix}/…, {build}/…: the shell launcher), that. [{line, word}]."""
  lines, out = text.splitlines(), []
  for n in range(script_header_end(lines), len(lines)):
    x = lines[n].strip()
    if not x or x.startswith("#") or SKIP_LINE in x:
      continue
    ws = words_of(x)
    if "{launcher}" in x:
      at = next((k for k, w in enumerate(ws) if "{launcher}" in w), None)
      w = program_of(ws[at + 1:]) if at is not None else None
    else:
      w = next((v for v in ws if not re.match(r"^[A-Za-z_]\w*=", v)), None)
      w = w if w and BUILD_PATH.match(w) else None
    if w and not any(o["word"] == w for o in out):
      out.append({"line": n + 1, "word": w})
  return out


def ldd_result(text: str, rc: int) -> dict:
  """What ldd said of a program: {ok, missing: [libraries not found], node_only: [those often only on compute
  nodes], static, error}."""
  missing, node_only, error = [], [], None
  static = "not a dynamic executable" in text or "statically linked" in text
  for line in text.splitlines():
    m = re.match(r"^\s*(\S+)\s*=>\s*not found", line)
    if m:
      (node_only if NODE_ONLY.match(m[1]) else missing).append(m[1])
    elif re.search(r"version `[^']+' not found", line) or "symbol lookup error" in line or "error while loading" in line:
      missing.append(line.strip())
  if rc and not static and not missing and not node_only:
    error = text.strip()[-400:] or f"ldd failed ({rc})"
  return {"ok": not missing and not error, "missing": missing, "node_only": node_only, "static": static, "error": error}


class Verifying:
  """Yard: verifying a study's job scripts on its machines."""

  def verify_units(self, s: Study, on=None) -> list[dict]:
    """The things to verify of a study: per machine (MACHINE%ENV) and build of its runs (a run group: its builds),
    a run of it, the programs its job script launches and the fingerprint of what the check depends on. [{target,
    instance, unit, run, rr, programs, builds: {cell: build id or None}, fingerprint, problem}]."""
    runs, _ = self.runs_of(s)
    out, seen = [], set()
    count = {}  # (the runs of each unit: its job array's size, for sbatch --test-only)
    for run in runs:
      if not run["problem"] and run["instance"]:
        count[(run["target"], run["instance"])] = count.get((run["target"], run["instance"]), 0) + 1
    for run in runs:
      key = (run["target"], run["instance"])
      if run["problem"] or not run["instance"] or key in seen or not on_target(run["target"], on):
        continue
      seen.add(key)
      u = {"target": run["target"], "instance": run["instance"], "slug": run["point"]["slug"], "code": run.get("code"),
           "programs": [], "builds": {}, "problem": None, "rr": None, "ntasks": count[key], "view": None, "launch": None}
      out.append(u)
      try:
        for c, t, i in cells_of(run["code"], run["target"], run["instance"]):
          b = self.built(c, t, i)
          u["builds"][f"{c}:{i}"] = b["id"] if b else None
        rr = self.resolve_run(s, run, ROOT, None)
        u["rr"] = rr
        vs = view_of(s, run)
        u["view"] = vs
        u["launch"] = str(rr["values"].get("launcher") or "").strip() or None  # ({launcher}: srun, mpirun -n {ntasks} …)
        progs = []
        for p in launched_programs(vs.script_text):
          try:
            path = vs.fill(p["word"], rr["values"], f"the job script, line {p['line']}", lenient=True)
          except ValueError as e:
            path, why = None, str(e)
          else:
            why = None
            if re.search(r"(?<![$\\])\{[^{}]*\}", path):
              path, why = None, "a value of the run's point not known before it runs"
            elif not path.startswith(("/", "$", "~", ROOT)) and "/" in path:
              path, why = None, "a path relative to the run's directory (it does not exist before the run)"
          if path is None or not any(x["path"] == path for x in progs):  # (one program launched several times: once)
            progs.append({"line": p["line"], "word": p["word"], "path": path, "why": why})
        if not progs:
          u["problem"] = vs.job_said("no program found in the job script ({launcher} PROGRAM, or a line beginning with {prefix}/…)")
        u["programs"] = progs
      except ValueError as e:
        u["problem"] = str(e)
      fp = {"programs": [p["path"] or p["word"] for p in u["programs"]], "builds": u["builds"], "problem": u["problem"]}
      if u["rr"]:
        rr = u["rr"]
        fp.update(env_sh=rr["env_sh"], run_env=rr["run_env"], req=rr["requires_run_env"], uenv=uenv_run(rr["sbatch"]),
                  sbatch=rr["sbatch"], launcher=rr["launcher"], launch=u["launch"])
      u["fingerprint"] = hashlib.sha256(json.dumps(fp, sort_keys=True, default=str).encode()).hexdigest()[:20]
    return out

  def verify_state(self, name, on=None) -> dict:
    """The study's verification (nothing is asked of the machines): {units: [{target, instance, state (verified,
    failed, outdated, not verified, not built), at, result, programs, problem}], ok: all verified}."""
    s = self.study(split_key(name)[0])
    rows = {(r["target"], r["unit"]): r for r in self.q("SELECT * FROM verifications WHERE study=?", (s.name,))}
    conns, units = self.connections(), []  # (as the page's connections have them, at most 5 s old: no ssh here)
    for u in self.verify_units(s, on):
      r = rows.get((u["target"], u["instance"]))
      res = json.loads(r["result"]) if r and r["result"] else None
      unbuilt = [k for k, b in u["builds"].items() if b is None]
      state = ("not verified" if not r else "outdated" if r["fingerprint"] != u["fingerprint"]
               else "verified" if r["ok"] else "failed")
      units.append({"target": u["target"], "instance": u["instance"], "slug": u["slug"], "code": u["code"], "state": state,
                    "at": r["at"] if r else None, "result": res, "problem": u["problem"], "not_built": unbuilt, "error": None,
                    "offline": self.offline_of(conns, u["target"]),
                    "programs": [{k: p[k] for k in ("line", "word", "why")} for p in u["programs"]]})
    return {"study": s.name, "units": units, "ok": all(x["state"] == "verified" for x in units)}

  def verify_notice(self, name, on=None) -> str | None:
    """Before runs go in: the machines not verified (None: all are), as a line to show."""
    try:
      st = self.verify_state(name, on)
    except Exception:
      return None
    bad = [x for x in st["units"] if x["state"] != "verified"]
    if not bad:
      return None
    title = self.config().target_title
    return ("not verified: " + ", ".join(f"{title(x['target'])} ({x['state']})" for x in bad)
            + " — verify first: the study's tab Verify, or shipyard study verify " + st["study"])

  def verify_study(self, name, on=None, units=None) -> dict:
    """Verify the job scripts on the machines (on: [targets or machines]; units: [[target, instance]], only these):
    on a login node, in the run's uenv, the build's env.sh and the run environment are loaded, the variables it must
    set checked, each program it launches found and ldd run on it (the same check of several builds: once).
    Remembered per machine and build; a machine not connected: nothing checked, the last check kept (its unit's
    error: why). -> verify_state."""
    s = self.study(split_key(name)[0])
    todo = [u for u in self.verify_units(s, on) if not units or [u["target"], u["instance"]] in units]
    conn = {}
    preps = [self.verify_prep(u, conn) for u in todo]
    checks = list(dict.fromkeys((p["target"], p["script"]) for p in preps if "script" in p))
    cells = list(dict.fromkeys(k for p in preps if "script" in p for k in p["cells"]))  # (each build once: shipyard check)
    with ThreadPoolExecutor(max_workers=8) as pool:
      envs = pool.map(self.verify_env, cells)
      ran = dict(zip(checks, pool.map(lambda k: self.verify_run(*k), checks)))
      envs = dict(zip(cells, envs))
    errors = {}
    for u, p in zip(todo, preps):
      if p.get("offline"):
        errors[(u["target"], u["instance"])] = p["offline"]
        continue
      res = p["result"] if "result" in p else self.verify_result(ran[(p["target"], p["script"])], p, [envs[k] for k in p["cells"]])
      self.x("INSERT INTO verifications (study, target, unit, fingerprint, ok, at, result) VALUES (?, ?, ?, ?, ?, ?, ?) "
             "ON CONFLICT(study, target, unit) DO UPDATE SET fingerprint=excluded.fingerprint, ok=excluded.ok, at=excluded.at, "
             "result=excluded.result", (s.name, u["target"], u["instance"], u["fingerprint"], int(res["ok"]), time.time(), json.dumps(res)))
    self.conn_cache = (0.0, {})  # (connections as they are now)
    st = self.verify_state(s.name, on)
    for x in st["units"]:
      x["error"] = errors.get((x["target"], x["instance"]))
      if x["error"] and not x["offline"]:
        x["offline"] = {"state": "closed", "error": x["error"], "hint": "", "host": None}
    return st

  @staticmethod
  def offline_of(conns: dict, target: str) -> dict | None:
    """The machine of target not connected (connections(): no entry, this machine): {state (disconnected, closed,
    error), error (ssh's), hint (how to connect it)}; None: connected."""
    c = conns.get(target.split("%")[0])
    if not c or c["state"] == "open":
      return None
    return {"state": c["state"], "error": c.get("error") or c.get("poll_error") or "", "hint": c.get("hint", ""), "host": c.get("host")}

  def not_connected(self, m) -> str | None:
    """Why shipyard cannot reach the machine now (None: it can): disconnected, or its shared connection not open."""
    if m.local or not m.disconnected and m.connected() is not None:
      return None
    title = self.config().title("machines", m.name)
    why = f"{title} is disconnected" if m.disconnected else f"no connection to {title} ({m.host}) is open"
    return f"not connected: {why} (connect it: the connections on the page, or shipyard connect {as_word(title, m.name)})"

  def verify_prep(self, u: dict, conn: dict) -> dict:
    """The check of one machine and build as a script for the machine: {target, script, programs (those checked),
    wrap}; or {result} (nothing to check: why), or {offline: why} (the machine not connected). conn: {machine:
    why not connected}, asked once per machine."""
    cfg, out = self.config(), {"ok": False, "env": None, "programs": [], "uenv": None, "error": None}
    if u["problem"]:
      return {"result": dict(out, error=u["problem"])}
    unbuilt = [f"{cfg.title('codes', c)}:{i}" for c, i in (k.split(":", 1) for k, b in u["builds"].items() if b is None)]
    if unbuilt:
      return {"result": dict(out, error=f"not built yet: {', '.join(unbuilt)} (Build first; then verify)")}
    try:
      m = self.machine(u["target"])
      if m.name not in conn:
        conn[m.name] = self.not_connected(m)
      if conn[m.name]:
        return {"offline": conn[m.name]}
      root = self.root(m)
    except Exception as e:
      return {"result": dict(out, error=str(e))}
    rr = u["rr"]
    fix = lambda x: x.replace(ROOT, root)  # noqa: E731
    wrap = uenv_run(rr["sbatch"])
    lines = ["echo '@@env'", fix(rr["env_sh"]), *map(fix, rr["run_env"]), "echo '@@env-ok'"]
    lines += [f'[ -n "${{{v}+x}}" ] || echo "@@unset {v}"' for v in rr["requires_run_env"]]
    launcher = words_of(u["launch"])[0] if u["launch"] else None  # (the launch command's program: srun, mpirun …)
    if launcher:
      lines += [f"l={fix(launcher)}", 'p=$(command -v -- "$l" 2>/dev/null) && echo "@@launcher $p" || echo "@@nolauncher $l"']
    progs = []  # (each program once: the same one launched several times, or by two words, is checked once)
    for p in u["programs"]:
      if p["path"] and not any(fix(p["path"]) == x["path"] for x in progs):
        progs.append({"word": p["word"], "path": fix(p["path"])})
    for k, p in enumerate(progs):
      lines += [f"echo '@@prog {k}'", f"b={p['path']}",
                'p=$(command -v -- "$b" 2>/dev/null) || p=',
                'if [ -z "$p" ]; then if [ -e "$b" ]; then echo "@@notexec $b"; else echo "@@missing $b"; fi; '
                'else echo "@@path $p"; ldd "$p" 2>&1; echo "@@rc $?"; fi']
    body = "\n".join(lines)
    slurm = rr["launcher"] == "slurm"
    if slurm:  # (sbatch --test-only of the job array as submitted: Slurm accepts its options? nothing runs)
      a = {"id": "N", "jobdir": f"{root}/studies/{u['view'].name}/jobs/aN", "ntasks": u["ntasks"], "target": u["target"],
           "sbatch": [fix(o) for o in rr["sbatch"]], "env_sh": f"{root}/snapshots/b…/env.sh",
           "requires_run_env": rr["requires_run_env"], "launcher": "slurm"}
      array = fix(job_script(u["view"], a))
    test = (f"""cat > "$d/job.sh" <<'{EOF}'
{array}
{EOF}
echo '@@sbatch'; (cd "$d" && sbatch --test-only job.sh 2>&1); echo "@@sbatch-rc $?"
""" if slurm else "")
    script = f"""d=$(mktemp -d) || exit 0
cat > "$d/check.sh" <<'{EOF}'
{body}
{EOF}
(cd "$d" && {wrap + ' ' if wrap else ''}bash -l "$d/check.sh" 2>&1)
{test}rm -rf "$d"
"""
    unchecked = [p for p in u["programs"] if not p["path"]]
    shown = [f"# on a login node of {cfg.title('machines', m.name)}" + (f", in the run's uenv: {wrap} bash -l" if wrap else ": bash -l"),
             "# 1. the build's env.sh", fix(rr["env_sh"]).rstrip(), "# 2. the run environment", *map(fix, rr["run_env"])]
    shown += ["# 3. the variables it must set (requires_run_env)", *[f'[ -n "${{{v}+x}}" ]' for v in rr["requires_run_env"]]] if rr["requires_run_env"] else []
    shown += ["# 4. the launcher", f"command -v {fix(launcher)}"] if launcher else []
    shown += ["# 5. each program launched: found, and its libraries"] + [x for p in progs for x in (f"command -v {p['path']}", f"ldd {p['path']}")]
    shown += ["# 6. outside the uenv, in a temporary directory: the job array's script (the Settings' Array script), not submitted",
              "sbatch --test-only job.sh"] if slurm else []
    shown += ["# 7. for each build: the environment now, against the one it was built with (shipyard check)"]
    return {"target": u["target"], "script": script, "programs": progs, "unchecked": unchecked, "wrap": wrap, "commands": "\n".join(shown),
            "launcher": launcher, "slurm": slurm, "cells": [k for k in cells_of(u["code"], u["target"], u["instance"])]}

  def verify_env(self, cell) -> dict:
    """A build's environment now against the one it was built with (shipyard check): {build (CODE:VARIANT), id,
    diff: [changes], missing: [requires_env not set], error}."""
    code, machine, variant = cell
    out = {"build": f"{code}:{variant}", "id": None, "diff": [], "missing": [], "error": None}
    try:
      r = self.check(code, machine, variant)
      out.update(id=r["build"], diff=r["diff"], missing=r["missing"])
    except Exception as e:
      out["error"] = str(e)
    return out

  def verify_run(self, target, script) -> str | Exception:
    """What the check printed on the machine (an exception: it could not run)."""
    try:
      return self.machine(target).sh(script, timeout=180).decode("utf-8", "replace")
    except Exception as e:
      return e

  @staticmethod
  def verify_result(text, prep: dict, envs=()) -> dict:
    """The check of one machine and build from what it printed: {ok, env: {ok, text, unset}, programs: [{word,
    path, found, ldd, ok, missing, node_only, static, error, why}], launcher: {command, path, ok} (None: none),
    slurm: {ok, text} (sbatch --test-only; None: the shell launcher), changed: [verify_env of each build: its
    environment since it was built, a warning], warnings (how many), uenv, error}."""
    out = {"ok": False, "env": None, "programs": [], "uenv": prep["wrap"], "error": None, "commands": prep["commands"],
           "launcher": None, "slurm": None, "changed": [e for e in envs if e["diff"] or e["missing"] or e["error"]], "warnings": 0}
    if isinstance(text, Exception):
      out["error"] = str(text)
      return out
    env_lines, cur, env_ok, unset, section, sb, sb_rc = [], None, False, [], None, [], None
    if prep["launcher"]:
      out["launcher"] = {"command": prep["launcher"], "path": None, "ok": None}
    per = {k: {"word": p["word"], "path": None, "found": False, "ldd": "", "why": None} for k, p in enumerate(prep["programs"])}
    for line in text.splitlines():
      if line == "@@env":
        section = "env"
      elif line == "@@env-ok":
        env_ok, section = True, None
      elif line.startswith("@@unset "):
        unset.append(line[8:])
      elif line.startswith("@@launcher ") and out["launcher"]:
        out["launcher"].update(path=line[11:], ok=True)
      elif line.startswith("@@nolauncher ") and out["launcher"]:
        out["launcher"]["ok"] = False
      elif line == "@@sbatch":
        cur, section = None, "sbatch"
      elif line.startswith("@@sbatch-rc "):
        sb_rc, section = int(line[12:] or 1), None
      elif section == "sbatch":
        sb.append(line)
      elif line.startswith("@@prog "):
        cur, section = per[int(line[7:])], "prog"
      elif cur is not None and line.startswith("@@missing "):
        cur["why"] = f"not found: {line[10:]}"
      elif cur is not None and line.startswith("@@notexec "):
        cur["why"] = f"not executable: {line[10:]}"
      elif cur is not None and line.startswith("@@path "):
        cur["path"], cur["found"] = line[7:], True
      elif cur is not None and line.startswith("@@rc "):
        cur.update(ldd_result(cur["ldd"], int(line[5:] or 0)))
      elif section == "env":
        env_lines.append(line)
      elif section == "prog" and cur is not None and cur["found"]:
        cur["ldd"] += line + "\n"
    out["env"] = {"ok": env_ok and not unset, "unset": unset,
                  "text": "\n".join(env_lines[-40:]) if env_ok or env_lines else text.strip()[-2000:]}
    for p in per.values():
      p.setdefault("ok", False)
      p.setdefault("missing", [])
      p.setdefault("node_only", [])
      out["programs"].append(p)
    out["programs"] += [{"word": p["word"], "path": None, "found": False, "ok": None, "why": f"not checked: {p['why']}",
                         "missing": [], "node_only": []} for p in prep["unchecked"]]
    if prep["slurm"]:
      sbt = "\n".join(sb).strip()
      when = re.search(r"to start at (\S+)", sbt)
      out["slurm"] = {"ok": sb_rc == 0, "text": sbt[-3000:] or "no answer",
                      "summary": (f"Slurm accepts it; it would start at {when[1].replace('T', ' ')}" if sb_rc == 0 and when else
                                  "Slurm accepts it" if sb_rc == 0 else "Slurm rejects it")}
    out["warnings"] = len(out["changed"]) + sum(1 for p in out["programs"] if p.get("node_only"))
    out["ok"] = (out["env"]["ok"] and bool(per) and all(p["ok"] for p in out["programs"] if p["ok"] is not None)
                 and (out["launcher"] or {}).get("ok") is not False and (out["slurm"] or {}).get("ok") is not False)
    return out
