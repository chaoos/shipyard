"""Verifying a study's job scripts on the machines (tab Verify): every program their {launcher} lines launch (launched.py)
found in the run environment, and every library each needs found by the loader (ldd). What was verified is remembered: a run
on a machine not verified (or its job script, environment or build changed since) is noticed before it goes in."""

from __future__ import annotations
import hashlib
import json
import re
import shlex
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from ..events import listed
from ..hub import EOF
from ..names import as_word, base_of, sh_path, variant_dir
from ..studies import uenv_run, uenv_start, job_script, split_multi, run_dir_name, option_key
from .helpers import cells_of, view_of, on_target
from .pack import step_study
from .launched import launched, shown, written

if TYPE_CHECKING:
  from ..studies import Study

# libraries often only on compute nodes (the GPU driver, the network): not found on a login node, a warning only
NODE_ONLY = re.compile(r"^(libcuda\.so|libnvidia-|libnvcuvid|libcxi\.so|libpmi2?\.so)")
ROOT = "\x00shipyard-root"  # (the machine's root while the check is worked out: the same whether it is resolved yet)
OF_BUILD = re.compile(r"(?:.+\.)?(?:prefix|build|src)")  # ({prefix}, {CODE.build} …)
REPEAT = re.compile(r"\{[^{}\n]*\brepeat\b")
NOT_SALLOC = {"--array", "--output", "--error", "--job-name", "--dependency"}  # (sbatch's options of the job array, not of an allocation)
# On the machine: a word of the job script looked for (kind: program, script: one given to a shell, inner: a command of a
# bash -c '…', arg: a word that is a path, a program only if it is an executable file), as launched.py's words are, quoted: it
# is only looked for (type -P, ldd), never run
CHECK_SH = r"""shipyard_prog() {
  local p= b=$3 x
  echo "@@prog $1"
  if [ "$2" = arg ] && ! { [ -f "$b" ] && [ -x "$b" ]; }; then echo "@@arg"; return; fi
  if [ "$2" = script ]; then [ -f "$b" ] && [ -r "$b" ] && p=$b
  else p=$(type -P -- "$b"); fi
  if [ -z "$p" ] && [ "$2" = inner ] && command -v -- "$b" >/dev/null 2>&1; then echo "@@shell"; return; fi
  if [ -z "$p" ] || [ -d "$p" ]; then if [ -e "$b" ]; then echo "@@notexec $b"; else echo "@@missing $b"; fi; return; fi
  echo "@@path $p"
  if [ "$(head -c 2 -- "$p" 2>/dev/null | tr -d '\0')" = '#!' ]; then
    IFS=$' \t\r' read -r -a x < <(head -n 1 -- "$p" | cut -c 3-)
    while [ "${x[0]##*/}" = env ] && [ ${#x[@]} -gt 1 ]; do x=("${x[@]:1}"); while [[ ${x[0]-} == -* || ${x[0]-} == *=* ]]; do x=("${x[@]:1}"); done; done
    if [ "$2" = script ] || [ -n "$(type -P -- "${x[0]-}")" ]; then echo "@@script ${x[0]-}"; else echo "@@nointerp ${x[0]-}"; fi
  elif [ "$2" = script ]; then echo "@@script"
  else ldd "$p" 2>&1; echo "@@rc $?"; fi
}"""


def quoted(segs, fix=lambda x: x) -> str:
  """A word of the job script for a script of shipyard's: what the shell would make of it ($VAR, ~), and nothing run."""
  out = ""
  for k, x in enumerate(segs):
    if x[0] == "v" and len(x) > 5:  # (${NAME:-…})
      other = "".join(re.sub(r'([\\"$`])', r"\\\1", fix(y[1])) if y[0] == "t" else "${HOME}" if y[0] == "~" else f"${{{y[1]}-}}" for y in x[5])
      out += f'"${{{x[1]}:-"{other}"}}"'
    elif x[0] == "v":
      out += f'"${{{x[1]}-}}"'
    elif x[0] == "~":
      out += x[1] + "/"
    elif x[1]:
      out += shlex.quote(fix(x[1][1:] if k and segs[k - 1][0] == "~" else x[1]))
  return out or "''"


def sh_word(segs, fix=lambda x: x) -> str:
  """A word of the job script to type in a shell: a path as Tab types it (sh_path), one with $VAR or ~ quoted as the check has it."""
  return sh_path(fix(shown(segs))) if all(x[0] == "t" for x in segs) else quoted(segs, fix)


def unit_dir(unit: str) -> str:
  """The directory of a unit's files on the machine (under verify/TARGET/): CODE.VARIANT, of a run group each, by commas."""
  return ",".join(f"{c}.{variant_dir(i)}" for c, i in split_multi(unit) or [unit.split(":", 1)])


def env_name(e: str, several: bool) -> str:
  """The file of an environment of a unit there: env.sh; of a run group, one each: env-CODE.sh (env-CODE=VARIANT.sh)."""
  return f"env-{variant_dir(e.strip(chr(0)).partition(':')[2])}.sh" if several else "env.sh"


def env_text(e: dict, fix, name: str, several: bool) -> str:
  """What a unit's env.sh has: the build's env.sh and the run environment, as the job loads them; a variable not set that
  it must set (requires_run_env) said, nothing that exits (it is sourced in one's own shell)."""
  of = f" ({e_slot})" if several and (e_slot := name[4:-3]) else ""
  out = [f"# shipyard study verify: the environment of its runs{of}, as the job loads it (source it)", "# the build's env.sh",
         fix(e["env_sh"]).rstrip(), "# the run environment", *map(fix, e["run_env"])]
  out += ["# the variables it must set (requires_run_env)", *(f'[ -n "${{{v}+x}}" ] || echo "[shipyard] {v} is not set (requires_run_env)" >&2'
                                                             for v in e["requires"])] if e["requires"] else []
  return "\n".join(out) + "\n"


def guide_of(items: list[dict], wrote: set, per: dict) -> list[dict]:
  """What to type in a shell there to do the check by hand, as it went: [{what, text, why, path (a program's), failed}]: a line of
  a file not written left out, each program by the path found (a missing one as written, one of the shell's own left out),
  those that failed first; the launch with the first that failed (else the first)."""
  out, progs, seen = [], [], set()
  for g in items:
    g = dict(g)
    if g["what"] == "source":  # (another environment: its programs anew)
      seen = set()
    if any(f not in wrote for f in g.pop("files", ())):
      continue
    if "k" in g:
      p = per.get(g.pop("k"))
      pre = g.pop("pre")
      if p is None or p.get("ok") and not p["path"].startswith("/"):  # (an argument, no program; the shell's own)
        continue
      path = p["path"] if p["path"].startswith("/") else None  # (found: as found; else as the check had it)
      cmd = (f"head -n 1 {sh_path(path)}" if p.get("script") is not None else f"ldd {sh_path(path)}") if path else f"command -v {g['word']}"
      g = {"what": "program", "text": "\n".join([*pre, cmd]), "why": g["why"], "path": path, "failed": p.get("ok") is False, "pre": pre}
      if g["text"] in seen:
        continue
      seen.add(g["text"])
      progs.append(g)
    out.append(g)
  for i in range(len(out)):  # (in each environment those that failed first)
    if out[i]["what"] == "program" and (i == 0 or out[i - 1]["what"] != "program"):
      j = next((j for j in range(i, len(out)) if out[j]["what"] != "program"), len(out))
      out[i:j] = sorted(out[i:j], key=lambda g: not g["failed"])
  first = next((g for g in progs if g["failed"] and g["path"]), None) or next((g for g in progs if g["path"]), None)
  for g in out:
    if g["what"] == "launch" and first:
      g["text"] = "\n".join([*first["pre"], f"{g.pop('launch')} {sh_path(first['path'])}"])
  for g in progs:
    del g["pre"]
  return [g for g in out if "text" in g]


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
    """The things to verify of a study: per machine (MACHINE%ENV), code (a run group: its builds) and build of its runs, what
    the job scripts of all of them launch: [{target, code, instance, label (the code, or run group N), unit (its key),
    slug, ntasks, builds {cell: build id or None}, problem, fingerprint, before (the fingerprint of a check of before that
    looked for the same), rr (its first run: what of resolve_run the check needs), launch (its launch command), programs
    [{line, word (as written), text (that line), path, segs, kind, envs, more (lines of other runs' environment), sets, why
    (not looked for), bad (an error)}]}]. A study of data points: verify_point_units."""
    if s.data_points:
      return self.verify_point_units(s, on)
    runs, _ = self.runs_of(s)
    units = {}
    for run in runs:
      if not run["problem"] and run["instance"] and on_target(run["target"], on):
        units.setdefault((run["target"], run.get("code"), run["instance"]), []).append(run)
    out = []
    for (target, code, inst), mine in units.items():
      builds = {}
      for c, t, i in cells_of(code, target, inst):
        b = self.built(c, t, i)
        builds[f"{c}:{i}"] = b["id"] if b else None
      u = {"target": target, "code": code, "instance": inst, "label": mine[0].get("unit") or code, "slug": mine[0]["point"]["slug"],
           "unit": inst if split_multi(inst) else f"{code}:{inst}", "ntasks": len(mine), "builds": builds, "programs": [], "problem": None,
           "rr": None, "launch": None, "view": None, "runs": mine}
      out.append(u)
      self.unit_checked(s, u)
    return out

  def verify_point_units(self, s: Study, on=None) -> list[dict]:
    """verify_units of a study of data points: per machine, build and step script (its version there, as an attempt of it
    runs it: the environment, the setup and the step script), its data points (step: the step script's name; unit:
    CODE:INSTANCE/STEP; label: the step, of several codes the code too)."""
    groups = {}
    for p in self.data_points(s)[0]:
      if not p["problem"] and p["instance"] and not p["never"] and on_target(p["target"], on):
        groups.setdefault((p["target"], p["code"], p["instance"], p["step"]), []).append(p)
    out = []
    for (target, code, inst, step), mine in groups.items():
      builds = {}
      for c, t, i in cells_of(code, target, inst):
        b = self.built(c, t, i)
        builds[f"{c}:{i}"] = b["id"] if b else None
      runs = [{"id": None, "target": target, "instance": inst, "rep": 1, "build": None, "code": code, "step_name": "sy0",
               "step_time": s.step_for(step, target)["time"], "point": {"slug": p["slug"], "key": p["key"], "values": p["values"], "subs": None}} for p in mine]
      u = {"target": target, "code": code, "instance": inst, "step": step, "label": f"{code} · {step}" if s.multi else step, "slug": mine[0]["slug"],
           "unit": f"{code}:{inst}/{step}", "ntasks": len(mine), "builds": builds, "programs": [], "problem": None, "rr": None, "launch": None,
           "view": step_study(s, mine[0]), "runs": runs}
      out.append(u)
      self.unit_checked(s, u)
    return out

  def unit_checked(self, s: Study, u: dict, was=False):
    """u's programs (unit_programs; was: as a shipyard of before had them), its problem, its fingerprints."""
    try:
      if not u.get("step"):  # (an attempt's: its step study, given)
        u["view"] = view_of(s, u["runs"][0])
      self.unit_programs(s, u, u["runs"], was)
      if u.get("step"):  # (an attempt's script: #SBATCH lines, {env}, setup, the step script; a line as the user wrote it: of its step or the setup)
        ts = s.target_settings(u["target"])
        head, n_setup = 2 + len(ts["sbatch"]), len(ts["setup"].rstrip("\n").splitlines()) if ts["setup"].strip() else 0
        for p in u["programs"]:
          p["in"] = "setup" if head < p["line"] <= head + n_setup else "step"
          p["line"] -= head if p["in"] == "setup" else head + n_setup
      if not u["programs"]:
        u["problem"] = (f"no program found in step {u['step']} ({{launcher}} PROGRAM)" if u.get("step")
                        else u["view"].job_said("no program found in the job script ({launcher} PROGRAM, or a line beginning with {prefix}/…)"))
    except ValueError as e:
      u["problem"] = str(e)
    self.fingerprints(u)

  def unit_programs(self, s: Study, u: dict, runs: list[dict], was=False):
    """The programs of a unit (u: programs, rr, launch), of each of its runs; of those that differ in nothing but the repeat
    one. was: as a shipyard of before looked, whose profiler was in repeat 1 only: also one of repeat 2, without it."""
    cfg, vs, done = self.config(), u["view"], set()
    every = REPEAT.search(vs.script_text) or REPEAT.search(str((vs.run_uses, vs.build, cfg.machines, cfg.codes))) or any("repeat" in str(x) for x in vs.computed.values())
    lines = vs.script_raw.splitlines()
    for run in runs:
      for rep in [run["rep"]] if every else [1, 2] if was else [1]:
        key = (run["point"]["key"], rep)
        if key not in done:
          done.add(key)
          self.run_programs(s, u, dict(run, rep=rep, profiled=not was or str(rep) == "1"), lines)

  def fingerprints_was(self, s: Study, u: dict) -> tuple:
    """u's fingerprint and before as a shipyard of before worked them out (a check stored then): where its profiler was in
    repeat 1 only (runs = "first", the default), the programs of a run with it and of one without; () where they are as now."""
    if "was" not in u:
      u["was"], vs = (), u["view"]
      if vs is not None and vs.profile and vs.profile.get("old_runs", "first") != "all":
        w = dict(u, programs=[], problem=None, rr=None, launch=None)
        self.unit_checked(s, w, was=True)
        u["was"] = tuple(x for x in (w["fingerprint"], w["before"]) if x and x not in (u["fingerprint"], u["before"]))
    return u["was"]

  def run_programs(self, s: Study, u: dict, run: dict, lines: list[str]):
    """unit_programs of one run: those u has not yet. Kept with the study (read anew when its files or the configuration
    changed), its first run whole."""
    kept = s.__dict__.setdefault("verify_kept", {})
    key = (u["target"], u["unit"], run["point"]["key"], run["rep"], tuple(u["builds"].values()), run.get("profiled", True), u.get("step"))
    if key not in kept:
      rr = self.resolve_run(u["view"] if u.get("step") else s, dict(run, id="new"), ROOT, None, mark=True)  # (an attempt's: as its step study has it)
      dirs = tuple(dict.fromkeys(str(v) for k, v in rr["values"].items() if OF_BUILD.fullmatch(k) and len(str(v)) > 1))
      small = {k: rr[k] for k in ("env_sh", "run_env", "requires_run_env", "sbatch", "launcher", "envs")}
      kept[key] = small, str(rr["values"].get("launcher") or "").strip() or None, *launched(rr["marked"], dirs)
    rr, launch, found, launchers = kept[key]
    if u["rr"] is None:
      u["rr"], u["launch"], u["launcher"], u["seen"] = rr, launch, launchers[0] if launchers else None, set()
    base = u["rr"]["envs"]
    for x in [*found, *(y for y in launchers if not u["launcher"] or y["word"].segs != u["launcher"]["word"].segs)]:
      envs = tuple(e for e in x["envs"] if e in base) or tuple(base)[:1]
      more = tuple(dict.fromkeys(line for e in envs for line in rr["envs"][e]["run_env"] if line not in base[e]["run_env"])) if not x["why"] else ()
      segs = x["word"].segs
      names = [v[1] for v in segs if v[0] == "v"]  # (a path with $VAR: in each environment that sets it)
      k = (segs if not x["bad"] else x["at"], envs, x["sets"], x["why"], more if any(re.search(rf"\b{n}\b", line) for n in names for line in more) else None)
      if k in u["seen"]:
        continue
      u["seen"].add(k)
      n = x["at"][0]
      u["programs"].append({"line": n, "word": written(lines, x["at"], shown(segs)).replace(ROOT, "…"), "text": lines[n - 1].strip() if 0 < n <= len(lines) else "",
                            "path": shown(segs), "segs": segs, "kind": x["kind"], "envs": envs, "more": more, "sets": x["sets"],
                            "why": x["why"], "bad": x["bad"]})

  @staticmethod
  def fingerprints(u: dict):
    """u's fingerprint: of what its check depends on; before: that of the checks of before (one run looked at, a program a
    line), None where those could not have looked for all there is."""
    h = lambda fp: hashlib.sha256(json.dumps(fp, sort_keys=True, default=str).encode()).hexdigest()[:20]  # noqa: E731
    ps, rr = u["programs"], u["rr"]
    fp = {"programs": list(dict.fromkeys(p["word"] if p["why"] else p["path"] for p in ps)), "builds": u["builds"], "problem": u["problem"]}
    if rr:
      fp.update(env_sh=rr["env_sh"], run_env=rr["run_env"], req=rr["requires_run_env"], uenv=uenv_run(rr["sbatch"]), sbatch=rr["sbatch"],
                launcher=rr["launcher"], launch=u["launch"])
    simple = not any(p["bad"] or p["more"] or p["sets"] or p["kind"] != "program" for p in ps)
    u["before"] = h(fp) if simple and not u["problem"] else None
    of = [[p["path"], p["kind"], p["envs"], p["more"], p["sets"], p["why"], p["line"] if p["bad"] else None] for p in ps]
    u["fingerprint"] = h(dict(fp, programs=of, envs=rr and rr["envs"]))

  def verified_rows(self, s: Study, units: list[dict]) -> dict:
    """What is remembered of the units: {(target, unit): row}. A row of before is of the instance without its code (a
    shipyard of before still writes those, its key the same): of the unit it looked at, the first of several."""
    rows = {(r["target"], r["unit"]): r for r in self.q("SELECT * FROM verifications WHERE study=?", (s.name,))}
    out, taken = {}, set()
    for u in sorted(units, key=lambda u: (rows.get((u["target"], u["instance"])) or {}).get("fingerprint") != u["before"]):  # (the one it says it is of first)
      key, old = (u["target"], u["unit"]), (u["target"], u["instance"])
      r, o = rows.get(key), rows.get(old) if old not in taken and old != key else None
      same = o and (u["before"] and o["fingerprint"] == u["before"] or o["fingerprint"] in self.fingerprints_was(s, u))
      if o:
        taken.add(old)
      out[key] = o if o and (not r or same and o["at"] > r["at"]) else r
    return out

  def verify_state(self, name, on=None) -> dict:
    """The study's verification (nothing is asked of the machines): {units: [{target, code (None: a run group), instance,
    label (the code, or run group N), script (its job script's file, where the study has several), state (verified, failed,
    outdated, not verified, not built), at, result, programs [{line, word, text (the job script's, as written), why, bad, n
    (how many paths)}], problem}], ok: all verified}."""
    s = self.study(name)
    conns, units, us = self.connections(), [], self.verify_units(s, on)  # (as the page's connections have them: no ssh here)
    rows = self.verified_rows(s, us)
    for u in us:
      r = rows[(u["target"], u["unit"])]
      res = json.loads(r["result"]) if r and r["result"] else None
      unbuilt = [k for k, b in u["builds"].items() if b is None]
      state = ("not verified" if not r else "outdated" if r["fingerprint"] not in (u["fingerprint"], u["before"]) and r["fingerprint"] not in self.fingerprints_was(s, u)
               else "verified" if r["ok"] else "failed")
      units.append({"target": u["target"], "code": u["code"], "instance": u["instance"], "label": u["label"], "slug": u["slug"], "state": state, "step": u.get("step"),
                    "script": getattr(u["view"], "script_file", None), "at": r["at"] if r else None, "result": res, "problem": u["problem"],
                    "not_built": unbuilt, "error": None, "offline": self.offline_of(conns, u["target"]),
                    "programs": [{"line": ps[0]["line"], "word": w, "text": ps[0]["text"], "n": len({p["path"] for p in ps}),
                                  "why": next((p["why"] for p in ps if p["why"]), None), "bad": any(p["bad"] for p in ps), **({"in": ps[0]["in"]} if "in" in ps[0] else {})}
                                 for w, ps in by_word(p for p in u["programs"] if p["kind"] != "arg").items()]})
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
    cfg = self.config()
    several = len({(x["code"], x["instance"]) for x in st["units"]}) > 1
    what = lambda x: f" {' + '.join(cfg.title('codes', c) + ':' + i for c, i in split_multi(x['instance']) or [(x['code'], x['instance'])])}" if several else ""  # noqa: E731
    return ("not verified: " + ", ".join(f"{cfg.target_title(x['target'])}{what(x)} ({x['state']})" for x in bad)
            + " — verify first: the study's tab Verify, or shipyard study verify " + st["study"])

  def verify_study(self, name, on=None, units=None) -> dict:
    """Verify the job scripts on the machines (on: [targets or machines]; units: [[target, instance, code]], only these; code:
    None a run group's, left out: of each code): on a login node, in the run's uenv, the build's env.sh and the run
    environment are loaded, the variables it must set checked, each program it launches found and ldd run on it (the same
    check of several builds: once). Remembered per machine, code and build; a machine not connected: nothing checked, the
    last check kept (its unit's error: why). -> verify_state."""
    s = self.study(name)
    todo = [u for u in self.verify_units(s, on) if not units or any([u["target"], u["instance"], u["code"], u.get("step")][:len(x)] == x for x in units)]
    conn = {}
    preps = [self.verify_prep(u, conn) for u in todo]
    checks = list(dict.fromkeys((p["target"], p["script"]) for p in preps if "script" in p))
    cells = list(dict.fromkeys(k for p in preps if "script" in p for k in p["cells"]))  # (each build once: shipyard check)
    with ThreadPoolExecutor(max_workers=8) as pool:
      envs = pool.map(self.verify_env, cells)
      ran = dict(zip(checks, pool.map(lambda k: self.verify_run(*k), checks)))
      envs = dict(zip(cells, envs))
    errors, checked = {}, []
    for u, p in zip(todo, preps):
      if p.get("offline"):
        errors[(u["target"], u["code"], u["instance"])] = p["offline"]
        continue
      res = p["result"] if "result" in p else self.verify_result(ran[(p["target"], p["script"])], p, [envs[k] for k in p["cells"]])
      checked.append((u, res))
      self.x("INSERT INTO verifications (study, target, unit, fingerprint, ok, at, result) VALUES (?, ?, ?, ?, ?, ?, ?) "
             "ON CONFLICT(study, target, unit) DO UPDATE SET fingerprint=excluded.fingerprint, ok=excluded.ok, at=excluded.at, "
             "result=excluded.result", (s.name, u["target"], u["unit"], u["fingerprint"], int(res["ok"]), time.time(), json.dumps(res)))
    self.hosts_anew(*(m.host for m in map(self.machine, conn) if not m.local))  # (connections as they are now)
    if checked:
      ok = sum(bool(x["ok"]) for _, x in checked)
      parts = [f"{ok} ✓"] if ok else []
      parts += [f"{len(checked) - ok} ✗"] if ok < len(checked) else []
      parts += [f"{len(errors)} not connected"] if errors else []
      of = [*{("machine", base_of(u["target"])): 1 for u, _ in checked}, *{("code", c): 1 for u, _ in checked for c in
                                                                         [c for c, _ in split_multi(u["instance"]) or []] or [u["code"]] if c}]
      self.event("verify", "study", s.name, "Verify: " + ", ".join(parts), detail={"ok": ok, "failed": len(checked) - ok, "offline": len(errors)}, of=of)
      if bad := [(u, res) for u, res in checked if not res["ok"]]:  # (an outcome too: with Actions off what failed is seen)
        several = len({(u["code"], u["instance"]) for u, _ in checked}) > 1
        where = [self.title_of("targets", u["target"]) + (f" ({' + '.join(self.title_of('codes', c) + ':' + i for c, i in split_multi(u['instance']) or [(u['code'], u['instance'])])})"
                                                  if several else "") for u, _ in bad]
        self.event("verify_failed", "study", s.name, f"Verify failed on {listed(where)}: {first_problem(bad[0][1])}",
                   detail={"failed": [{"target": u["target"], "instance": u["instance"], "problem": first_problem(res)} for u, res in bad]},
                   who="shipyard", attention=True, of=[x for x in of if x[0] == "code"] + [("machine", base_of(u["target"])) for u, _ in bad], loud=True)
    st = self.verify_state(s.name, on)
    for x in st["units"]:
      x["error"] = errors.get((x["target"], x["code"], x["instance"]))
      if x["error"] and not x["offline"]:
        x["offline"] = {"state": "closed", "error": x["error"], "hint": "", "host": None}
    self.verify_known(s.name, st["units"])  # (Needs attention: at once)
    return st

  @staticmethod
  def offline_of(conns: dict, target: str) -> dict | None:
    """The machine of target not connected (connections(): no entry, this machine; checking: not known yet): {state (disconnected, closed,
    error), error (ssh's), hint (how to connect it)}; None: connected."""
    c = conns.get(target.split("%")[0])
    if not c or c["state"] in ("open", "checking"):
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
    progs, unchecked, by = [], [], {}
    for p in u["programs"]:
      x = {"word": p["word"], "line": p["line"], "text": p["text"], "path": fix(p["path"]), "kind": p["kind"], "segs": p["segs"]}
      if p["why"]:
        unchecked.append(dict(x, path=None, why=p["why"], bad=p["bad"]))
      else:  # (by the environments loaded where it runs, then by what another run's has besides)
        by.setdefault(p["envs"], {}).setdefault((p["more"], p["sets"]), []).append((len(progs), x))
        progs.append(x)
    by = by or {tuple(rr["envs"])[:1]: {}}
    launcher = u["launcher"]
    lines, shown_, several = [CHECK_SH], [], len(rr["envs"]) > 1
    vdir = f"{root}/studies/{u['view'].name}/verify/{run_dir_name(u['target'])}/{unit_dir(u['unit'])}"  # (the check's files, to do it by hand)
    files = {e: env_name(e, several) for e in rr["envs"]}
    start = uenv_start(rr["sbatch"])
    guide = ([] if m.local else [{"what": "ssh", "text": f"ssh {shlex.quote(m.host)}", "why": f"a login node of {cfg.title('machines', m.name)}"}])
    guide += [{"what": "uenv", "text": start, "why": "the run's uenv: a shell in it"}] if start else []
    sources = []
    for envs, parts in by.items():  # (each environment in a subshell of its own, as the job has them)
      es = [rr["envs"][e] for e in envs]
      req = list(dict.fromkeys(v for e in es for v in e["requires"]))
      load = [x for e in es for x in (fix(e["env_sh"]), *map(fix, e["run_env"]))]
      lines += ["(", "echo '@@env'", *load, "echo '@@env-ok'", *[f'[ -n "${{{v}+x}}" ] || echo "@@unset {v}"' for v in req], "set +eu"]
      if launcher:
        lines += [f"l={quoted(launcher['word'].segs, fix)}", 'p=$(command -v -- "$l" 2>/dev/null) && echo "@@launcher $p" || echo "@@nolauncher $l"']
      slots = [e.strip("\x00").partition(":")[2].partition(":") for e in envs]  # (of a run group: CODE, or CODE:VARIANT)
      of = f" ({', '.join(cfg.title('codes', c) + colon + v for c, colon, v in slots)})" if several else ""
      shown_ += [f"# the build's env.sh{of}", *(fix(e["env_sh"]).rstrip() for e in es), "# the run environment", *(fix(x) for e in es for x in e["run_env"])]
      shown_ += ["# the variables it must set (requires_run_env)", *[f'[ -n "${{{v}+x}}" ]' for v in req]] if req else []
      shown_ += ["# the launcher", f"command -v {fix(shown(launcher['word'].segs))}"] if launcher else []
      shown_ += ["# each program launched: found, and its libraries (a script: its interpreter)"] if parts else []
      src = {"what": "source", "text": "\n".join(f"source {sh_path(vdir + '/' + files[e])}" for e in envs), "files": [files[e] for e in envs],
             "why": "the build's env.sh and the run environment, as the job loads them" + (f"{of}, each in a shell of its own" if several and len(by) > 1 else "")}
      sources.append(src)
      guide.append(src)
      if launcher and len(sources) == 1:
        guide.append({"what": "launcher", "text": f"command -v {sh_word(launcher['word'].segs, fix)}", "why": "the launcher"})
      for (more, sets), ps in parts.items():
        own = [*map(fix, more), *(f"export {n}={quoted(v, fix)}" for n, v in sets)]
        lines += (["(", *own] if own else []) + [f"shipyard_prog {k} {p['kind']} {quoted(p['segs'], fix)}" for k, p in ps] + ([")"] if own else [])
        shown_ += own + [x for _, p in ps for q in [quoted(p["segs"], fix)] for x in ([f"command -v {q}", f"ldd {q}"] if p["kind"] != "arg" else [f"[ ! -x {q} ] || ldd {q}"])]
        guide += [{"what": "program", "k": k, "pre": own, "word": sh_word(p["segs"], fix), "why": f"line {p['line']}: {p['word']}" if p["line"] else p["word"]}
                  for k, p in ps]
      lines.append(")")
    body = "\n".join(lines)
    slurm = rr["launcher"] == "slurm"
    if slurm:  # (sbatch --test-only of the job array as submitted: Slurm accepts its options? nothing runs)
      a = {"id": "N", "jobdir": f"{root}/studies/{u['view'].name}/jobs/aN", "ntasks": u["ntasks"], "target": u["target"],
           "sbatch": [fix(o) for o in rr["sbatch"]], "env_sh": f"{root}/snapshots/b…/env.sh",
           "requires_run_env": rr["requires_run_env"], "launcher": "slurm"}
      array = fix(job_script(u["view"], a))
      opts = [fix(o) for o in rr["sbatch"] if option_key(o) not in NOT_SALLOC]
      guide += [{"what": "sbatch", "text": f"sbatch --test-only {sh_path(vdir + '/job.sh')}", "files": ["job.sh"],
                 "why": "Slurm accepts the job array? (its script as the check had it; nothing is submitted)"},
                {"what": "salloc", "text": " ".join(["salloc", *opts]), "why": "on a compute node: an allocation with the job's options (not --array, --output, --error, --job-name, --dependency)"},
                *([{"what": "uenv", "text": start, "why": "in the allocation's shell: the uenv again"}] if start else []),
                {**sources[0], "why": "in the allocation's shell: the environment again"},
                *([{"what": "launch", "launch": fix(u["launch"]), "why": "the program on a compute node, as the job launches it"}] if u["launch"] else [])]
    # the files of the guide: written by a temporary name, then renamed; one that is not (a root read-only, full): its line not shown
    put = lambda name, how: (f"""{{ mkdir -p -- "$v" && {how.format(f'"$v/.{name}.$$"')} && mv -f -- "$v/.{name}.$$" "$v/{name}" && echo "@@wrote {name}"; }} """  # noqa: E731
                             f"""2>/dev/null || rm -f -- "$v/.{name}.$$" 2>/dev/null""")
    keep = "".join(f"""{put(files[e], f"cat > {{}} <<'{EOF}'")}
{env_text(rr["envs"][e], fix, files[e], several)}{EOF}
""" for e in rr["envs"])
    job, test = (f"""cat > "$d/job.sh" <<'{EOF}'
{array}
{EOF}
{put("job.sh", 'cp -- "$d/job.sh" {}')}
""", """echo '@@sbatch'; (cd "$d" && sbatch --test-only job.sh 2>&1); echo "@@sbatch-rc $?"
""") if slurm else ("", "")
    script = f"""d=$(mktemp -d) || exit 0
cat > "$d/check.sh" <<'{EOF}'
{body}
{EOF}
v={shlex.quote(vdir)}
{keep}{job}(cd "$d" && {wrap + ' ' if wrap else ''}bash -l "$d/check.sh" 2>&1)
{test}rm -rf "$d"
"""
    shown_ = [f"# on a login node of {cfg.title('machines', m.name)}" + (f", in the run's uenv: {wrap} bash -l" if wrap else ": bash -l"), *shown_]
    shown_ += ["# outside the uenv, in a temporary directory: the job array's script (the Settings' Array script), not submitted",
               "sbatch --test-only job.sh"] if slurm else []
    shown_ += ["# for each build: the environment now, against the one it was built with (shipyard check)"]
    return {"target": u["target"], "script": script, "programs": progs, "unchecked": unchecked, "wrap": wrap, "commands": "\n".join(shown_),
            "launcher": fix(shown(launcher["word"].segs)) if launcher else None, "slurm": slurm, "envs": len(by), "guide": guide,
            "cells": [k for k in cells_of(u["code"], u["target"], u["instance"])]}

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
    """The check of one machine and build from what it printed: {ok, env: {ok, text, unset}, programs: [a word of the job
    script each: {word, line, text (that line), path, found, ldd, ok (None: not checked), missing, node_only, static, script
    (its interpreter), error, why; n (several paths): how many, failed: those that fail, each so}], launcher: {command, path, ok} (None: none),
    slurm: {ok, text} (sbatch --test-only; None: the shell launcher), changed: [verify_env of each build: its
    environment since it was built, a warning], warnings (how many), uenv, error}."""
    out = {"ok": False, "env": None, "programs": [], "uenv": prep["wrap"], "error": None, "commands": prep["commands"],
           "launcher": None, "slurm": None, "changed": [e for e in envs if e["diff"] or e["missing"] or e["error"]], "warnings": 0}
    if isinstance(text, Exception):
      out["error"] = str(text)
      return out
    env_lines, cur, loaded, unset, section, sb, sb_rc, wrote = [], None, 0, [], None, [], None, set()
    if prep["launcher"]:
      out["launcher"] = {"command": prep["launcher"], "path": None, "ok": None}
    per = {k: {"word": p["word"], "line": p.get("line"), "text": p.get("text"), "path": p["path"], "found": False, "ldd": "", "why": None}
           for k, p in enumerate(prep["programs"])}
    for line in text.splitlines():
      if line.startswith("@@wrote "):  # (a file of the guide written)
        wrote.add(line[8:])
      elif line == "@@env":
        section = "env"
      elif line == "@@env-ok":
        loaded, section = loaded + 1, None
      elif line.startswith("@@unset "):
        unset += [line[8:]] if line[8:] not in unset else []
      elif line.startswith("@@launcher ") and out["launcher"]:
        out["launcher"].update(path=line[11:], ok=out["launcher"]["ok"] is not False)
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
      elif cur is not None and line == "@@arg":  # (a path, no program: an argument)
        del per[next(k for k, p in per.items() if p is cur)]
        cur = None
      elif cur is not None and line == "@@shell":  # (of the shell itself: no libraries)
        cur.update(found=True, ok=True)
      elif cur is not None and line.startswith("@@script"):
        cur.update(ok=True, script=line[9:])
      elif cur is not None and line.startswith("@@nointerp "):
        cur.update(script=line[11:], why=f"a script whose interpreter is not found: {line[11:]}")
      elif cur is not None and line.startswith("@@path "):
        cur["path"], cur["found"] = line[7:], True
      elif cur is not None and line.startswith("@@rc "):
        cur.update(ldd_result(cur["ldd"], int(line[5:] or 0)))
      elif section == "env":
        env_lines.append(line)
      elif section == "prog" and cur is not None and cur["found"] and "ok" not in cur:
        cur["ldd"] += line + "\n"
    env_ok = loaded >= prep.get("envs", 1)
    out["env"] = {"ok": env_ok and not unset, "unset": unset,
                  "text": "\n".join(env_lines[-40:]) if env_ok or env_lines else text.strip()[-2000:]}
    for p in per.values():
      for k, v in (("ok", False), ("missing", []), ("node_only", [])):
        p.setdefault(k, v)
    ps = [*per.values(), *({**{k: p.get(k) for k in ("word", "line", "text")}, "path": None, "found": False, "ok": False if p.get("bad") else None,
                            "why": p["why"] if p.get("bad") else f"not checked: {p['why']}", "missing": [], "node_only": []} for p in prep["unchecked"])]
    out["programs"] = [one_word(x) for x in by_word(sorted(ps, key=lambda p: p["line"] or 0)).values()]
    if prep["slurm"]:
      sbt = "\n".join(sb).strip()
      when = re.search(r"to start at (\S+)", sbt)
      out["slurm"] = {"ok": sb_rc == 0, "text": sbt[-3000:] or "no answer",
                      "summary": (f"Slurm accepts it; it would start at {when[1].replace('T', ' ')}" if sb_rc == 0 and when else
                                  "Slurm accepts it" if sb_rc == 0 else "Slurm rejects it")}
    out["warnings"] = len(out["changed"]) + sum(1 for p in out["programs"] if p.get("node_only"))
    if "guide" in prep:
      out["guide"] = guide_of(prep["guide"], wrote, per)
    if env_ok and not per and not any(p["ok"] is False for p in ps):
      out["error"] = "none of the programs launched can be checked before the run (why: below)"
    out["ok"] = (out["env"]["ok"] and bool(per) and all(p["ok"] for p in out["programs"] if p["ok"] is not None)
                 and (out["launcher"] or {}).get("ok") is not False and (out["slurm"] or {}).get("ok") is not False)
    return out


def first_problem(res: dict) -> str:
  """The first thing a check (verify_result) found wrong, in a line."""
  env, lw, sl = res.get("env") or {}, res.get("launcher") or {}, res.get("slurm") or {}
  if res.get("error"):
    return res["error"]
  if env and not env.get("ok"):
    return f"not set: {', '.join(env['unset'])}" if env.get("unset") else "the run environment failed"
  if lw.get("ok") is False:
    return f"the launcher {lw.get('command')} is not found"
  if sl.get("ok") is False:
    last = (sl.get("text") or "").strip().splitlines()
    return "Slurm rejects it" + (f": {last[-1][:200]}" if last else "")
  for p in res.get("programs") or []:
    if p.get("ok") is False:
      why = p.get("why") or (f"not found: {', '.join(p['missing'][:3])}" if p.get("missing") else p.get("error")) or "it fails"
      return f"{p.get('path') or p['word']}: {why}"
  return "it failed"


def by_word(programs) -> dict[str, list[dict]]:
  """Programs by the word of the job script they are, in order."""
  out = {}
  for p in programs:
    out.setdefault(p["word"], []).append(p)
  return out


def one_word(ps: list[dict]) -> dict:
  """The results of a word's programs (a path each: the points') as one: the first that fails, else the first; n: how many,
  failed: those that fail."""
  ps = list({(p["path"], p["why"]): p for p in reversed(ps)}.values())[::-1]
  if len(ps) == 1:
    return ps[0]
  bad = [p for p in ps if p["ok"] is False]
  lists = {k: list(dict.fromkeys(x for p in ps for x in p[k])) for k in ("missing", "node_only")}
  return {**(bad or [p for p in ps if p["ok"]] or ps)[0], **lists, "n": len(ps), "ok": False if bad else True if any(p["ok"] for p in ps) else None,
          "failed": [{k: p.get(k) for k in ("path", "why", "missing", "error")} for p in bad]}
