"""Running studies: their builds, snapshots, job arrays, the minimal monitoring of their jobs, outputs and results."""

from __future__ import annotations
import contextlib
import csv
import difflib
import hashlib
import io
import itertools
import json
import multiprocessing
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import tomllib
from collections import defaultdict
from pathlib import Path, PurePosixPath

from ..hub import EOF, NotFound, git, TIMESTAMPER, job_script as detached_script, job_state_sh
from ..common import ACTIVE, BAD, MARK, log
from ..config import Config, text_of
from ..names import base_of
from ..logs import fingerprint_diff
from ..capture import MANIFEST as CAPTURES, add_capture, parse_captures, strip_capture
from ..params import recipe_id, split_instance, value_text
from ..render import BUILTIN, build_paths, prepare_body, recipe_text, script_label, template_dest
from ..studies import (TRIAL, KEPT, outside_blocks_of, kept_of, column_units, col_of, split_names, build_id, build_slots, env_block, env_levels, env_token, multi_inst, split_multi, put_env, ph_names, point_metrics, uenv_run, point_rows, split_key, ALWAYS_COLLECT, ANY_PH, csv_cells, csv_columns, ENV_FILE, env_file, uenv_start, BIG_FILE, check_path, glob_re, path_matches, pick_files, EXPR_NAME, calc_names, failure_reason, log_files, log_order, RESERVED_FILES, patch_names, source_path, regex_group, run_name, run_selected, check_derive, check_columns, derive_from_form, derive_values, file_pattern, row_env, run_files, listing_cache, summary_csv, FAILED, FINAL, RUN_SCRIPT, Study, check_extract, check_outputs, check_path, extract_from_form, outputs_from_form, extract_metrics, job_script, merge_options,
                       merge_run, results_csv, run_dir_name, run_layers, set_lines, shell_runner, study_files, study_from_form,
                       study_sources, study_to_form, study_toml, task_file, write_if_changed, own_options, ph_tokens, sbatch_options,
                       script_header_end, as_lines, value_text, SHORT_OPTIONS, ENV_TOKEN, drop_skipped, point_dir_of, is_warm)
from ..config import PLACEHOLDER, run_table

UNDER_WAY = ("waiting", "submitting", "pending", "running")
RUN_FILES_SHOWN = 50  # (the files of a run the run view shows, besides stdout and stderr: the others counted)
SLURM_STATES = {"COMPLETED": "completed", "FAILED": "failed", "TIMEOUT": "timeout", "OUT_OF_MEMORY": "oom",
                "NODE_FAIL": "node_fail", "CANCELLED": "cancelled", "PREEMPTED": "preempted", "BOOT_FAIL": "failed",
                "DEADLINE": "timeout", "REVOKED": "cancelled"}
POLL_RUNNING, POLL_PENDING = 20, 90  # s between looks at a machine's jobs: some running, only pending ones
LOST_AFTER = 600  # s a submitted job may be in neither squeue nor sacct before it counts as lost


def run_limited(fn, timeout: float):
  """fn() in a process of its own (forked: no pickling of fn), stopped after timeout seconds (a regular expression
  that backtracks for ever has no timeout of its own). Its result, or ValueError."""
  ctx = multiprocessing.get_context("fork")
  rd, wr = ctx.Pipe(duplex=False)

  def child():
    try:
      res = ("ok", fn())
    except Exception as e:  # noqa: BLE001 (any: reported)
      res = ("error", str(e) or type(e).__name__)
    wr.send(res)
    wr.close()
  p = ctx.Process(target=child, daemon=True)
  p.start()
  wr.close()
  try:
    if not rd.poll(timeout):
      p.kill()
      raise ValueError(f"it takes too long (over {timeout:g} s): a text pattern that backtracks a lot (e.g. (.*)* or "
                       f"nested repeats)? Make it more precise")
    try:
      kind, res = rd.recv()
    except EOFError:
      raise ValueError("it ended without a result") from None
  finally:
    p.join(2)
    rd.close()
  if kind == "error":
    raise ValueError(res)
  return res
# a program of a build the job script runs: {prefix}/bin/app, {build}/app, {CODE.prefix}/bin/tool (up to a space, ;, |, &, …)
PROGRAM_RE = re.compile(r"\{(?:prefix|build|[A-Za-z_][\w-]*\.(?:prefix|build))\}/[^\s;|&<>()'\"`]+")


def dir_kb(d: Path) -> int:
  """The size of the files in directory d, in kB (a file with several links in it: once)."""
  seen, n = set(), 0
  for f in d.rglob("*") if d.is_dir() else []:
    try:
      st = f.lstat()
    except OSError:
      continue
    if f.is_file() and (st.st_dev, st.st_ino) not in seen:
      seen.add((st.st_dev, st.st_ino))
      n += st.st_size
  return n // 1024


def cells_of(code, target, inst) -> list[tuple]:
  """The builds a run needs: [(code, target, instance)]; a run of several builds (a run group): each."""
  m = split_multi(inst)
  return [(c, target, i) for c, i in m] if m else [(code, target, inst)]


def view_of(s: Study, run) -> Study:
  """The study as a run sees it (a run of runs_of or a row of runs): its code's view, or its group's (a run of
  several builds: a run group), with the job script of its machine."""
  if "target" in run.keys() and run["target"]:
    s = s.for_target(run["target"])
  c = code_of(run)
  if c:
    return s.view(c)
  pairs = split_multi(run["instance"] if "instance" in run.keys() and run["instance"] else run["variant"])
  if not pairs:
    return s
  k = s.group_of_builds([(x, split_instance(i)[0]) for x, i in pairs])
  if k is None:
    raise ValueError(f"the builds {' + '.join(f'{x}:{split_instance(i)[0]}' for x, i in pairs)} are no longer a run group of {s.name} (run_groups)")
  return s.group_view(k)


def one_build_of(s: Study, run, code=None, variant=None) -> tuple[Study, dict]:
  """A run as one of its builds (a run of several: code's first, or its variant's; default the first): (its code's
  view, the run with that build's code, variant and instance)."""
  pairs = split_multi(run["instance"])
  if not pairs:
    return view_of(s, run), run
  c, i = next(((x, y) for x, y in pairs if code in (None, x) and variant in (None, split_instance(y)[0])), pairs[0])
  return s.view(c), dict(run, code=c, variant=split_instance(i)[0], instance=i)


def unit_label(s: Study, unit) -> str:
  """A unit of a study's runs, as the page names it: the code (its builds that run alone), or run group N."""
  return f"run group {unit + 1}" if isinstance(unit, int) else unit[0]


def code_of(run) -> str | None:
  """The code a run runs (a study of several codes: a value of its point), from a run of runs_of or a row of runs."""
  if "code" in run.keys() and run["code"]:
    return run["code"]
  p = run["point"]
  vals = p["values"] if isinstance(p, dict) else json.loads(p or "{}")
  return vals.get("code")


def program_paths(s: Study, values: dict) -> list[tuple[str, str]]:
  """[(as written, its path in the run)] of the programs of builds the job script runs; one the run's values do not
  fill (a shell variable in it, an unknown placeholder) is left out."""
  out = []
  for written in dict.fromkeys(PROGRAM_RE.findall(s.script_text)):
    try:
      path = s.fill(written, values, "the job script")
    except ValueError:
      continue
    if "$" not in path and "{" not in path:
      out.append((written, path))
  return out


def sacct_ids(job_id: str) -> list[str]:
  """The jobs a line of sacct is of: an array's tasks that have not started (or were cancelled before they did) are
  one line, 123_[0-3,5%2] (a limit after %): 123_0, 123_1, …"""
  m = re.fullmatch(r"(\d+)_\[([\d,\-]+)(?:%\d+)?\]", job_id)
  if not m:
    return [job_id]
  out = []
  for part in m[2].split(","):
    a, _, b = part.partition("-")
    if a.isdigit() and (b.isdigit() or not b):
      out += [f"{m[1]}_{i}" for i in range(int(a), int(b or a) + 1)]
  return out


def sacct_time(t) -> float | None:
  try:
    return time.mktime(time.strptime(t, "%Y-%m-%dT%H:%M:%S"))
  except (TypeError, ValueError):
    return None



def warmup_arrays(warmup: int, items: list, rep_of=lambda it: it[0]["rep"]) -> list:
  """The runs of a study with warm-up repeats as job arrays, in the order they are submitted: [(items, (index of the
  array it waits for, dependency kind) or None)], an array per repeat. Repeat r of a point waits for its repeat r-1
  while that is a warm-up, the later ones for the last warm-up. Task i of an array waits for task i of the other
  (aftercorr: the same points in the same order); if this submission has not the same points in both (failed ones
  again), for the whole of it (afterok). A run whose warm-up is not in this submission (done) does not wait."""
  by_rep = defaultdict(list)
  for it in items:
    by_rep[rep_of(it)].append(it)
  out, where = [], {}  # where: repeat -> (index of its array, [its points in order])
  for rep in sorted(by_rep):
    prev = where.get(min(rep - 1, warmup))
    wait = [it for it in by_rep[rep] if prev and it[0]["pkey"] in prev[1]]
    free = [it for it in by_rep[rep] if not (prev and it[0]["pkey"] in prev[1])]
    if free:
      out.append((free, None))
    if wait:
      if sorted(it[0]["pkey"] for it in wait) == sorted(prev[1]):
        pos = {k: i for i, k in enumerate(prev[1])}
        out.append((sorted(wait, key=lambda it: pos[it[0]["pkey"]]), (prev[0], "aftercorr")))
      else:
        out.append((wait, (prev[0], "afterok")))
    if rep <= warmup:  # (only a warm-up is waited for: one array of it)
      its = wait + free
      if wait and free:  # (both: one array waited for, those without theirs one too; keep them together)
        out[-2:] = [(its, (out[-1][1][0], "afterok"))]
      where[rep] = (len(out) - 1, [it[0]["pkey"] for it in out[-1][0]])
  return out

def batch_arrays(items: list, warm_of) -> list:
  """warmup_arrays of the runs of a submission by their warm-up flags (warm_of(row)): each point's runs in order, its
  warm-up runs first (a batch: those of a Run, a Run again); the points with as many warm-up runs together, each
  run's place among its point's the repeat warmup_arrays goes by. A point without warm-up runs: one array."""
  by_point, pos, nwarm = defaultdict(list), {}, {}
  for it in items:
    by_point[it[0]["pkey"]].append(it)
  for k, its in by_point.items():
    its.sort(key=lambda it: (not warm_of(it[0]), it[0]["rep"]))
    nwarm[k] = sum(1 for it in its if warm_of(it[0]))
    for i, it in enumerate(its):
      pos[id(it)] = i + 1
  groups, out = defaultdict(list), []
  for it in items:
    groups[nwarm[it[0]["pkey"]]].append(it)
  for w, its in sorted(groups.items()):
    if not w:
      out.append((its, None))
      continue
    off = len(out)
    out += [(a, (d[0] + off, d[1]) if d else None) for a, d in warmup_arrays(w, its, lambda it: pos[id(it)])]
  return out


# What makes a run what it is, beside its build (a fingerprint at submission, compared with what it would be now:
# outdated): its job script and files, its run environment, its sbatch options; its directories and the root left out
# (a trial run's differ from the real one's)
FP_PARTS = {"script": "the job script or its files", "env": "the run environment", "sbatch": "the sbatch options"}


def run_norm(run_dir, shared_dir, root):
  """A text of a run without its directories and the root ({run_dir}, {shared_dir}, {root}: they never count)."""
  pairs = [(a, b) for a, b in ((run_dir, "{run_dir}"), (shared_dir, "{shared_dir}"), (root, "{root}")) if a]

  def f(text: str) -> str:
    for a, b in pairs:
      text = text.replace(a, b)
    return text
  return f


def run_fp(rr: dict, root: str) -> dict:
  norm = run_norm(rr["run_dir"], rr["shared_dir"], root)
  h = lambda x: hashlib.sha1(norm(json.dumps(x, sort_keys=True)).encode()).hexdigest()[:16]  # noqa: E731
  return {"script": h(own_files(rr)), "env": h(rr["run_env"]), "sbatch": h(rr["sbatch"])}


def own_files(rr: dict) -> dict:
  """A run's files as the study has them: its job script without shipyard_capture's function (shipyard's)."""
  return {k: strip_capture(v) if k == RUN_SCRIPT else v for k, v in rr["files"].items()}


def run_texts(rr: dict, root: str) -> dict:
  """What the fingerprint of a run is of, as text (to show how it changed): {files: {name: text}, env, sbatch}."""
  norm = run_norm(rr["run_dir"], rr["shared_dir"], root)
  return {"files": {k: norm(v) for k, v in own_files(rr).items()}, "env": [norm(x) for x in rr["run_env"]],
          "sbatch": [norm(x) for x in rr["sbatch"]]}


def udiff(a: list[str], b: list[str]) -> list[str]:
  """The lines of a unified diff of a (then) and b (now), without its two file lines."""
  return list(difflib.unified_diff(a, b, lineterm="", n=3))[2:]


def recipe_lines(rec) -> list[str]:
  """A study's changes to a build (a recipe), a line each (a text of one, e.g. a patch: its lines below it)."""
  out = []
  for x in rec or []:
    out.append(recipe_text([x]))
    out += [f"    {ln}" for k, v in sorted(x.items()) if isinstance(v, str) and "\n" in v for ln in v.splitlines()]
  return out


def mtime_of(p: Path):
  try:
    return p.stat().st_mtime_ns
  except OSError:
    return None


def on_target(target, on) -> bool:
  """Whether a run's target (MACHINE or MACHINE%ENV) is one of on (targets or machines; none: all)."""
  return not on or target in on or base_of(target) in on


def run_layer_name(where: str) -> str:
  """A run layer (machines.M.run, machines.M.envs.E.run, codes.C.run) as the page names it."""
  parts = where.split(".")
  if parts[0] == "machines":
    return f"environment {'.'.join(parts[3:-1])} of machine {parts[1]}" if len(parts) > 3 and parts[2] == "envs" else f"machine {parts[1]}"
  return f"code {parts[1]}" if len(parts) > 1 else where


class Runs:
  """Yard: studies."""

  # the studies the configuration registers
  def studies(self) -> dict:
    """{name: Study, or {"error", "path"}} (read again when their files change)."""
    cfg = self.config()
    cache = getattr(self, "_studies", {})
    out, seen, changed = {}, {}, []
    for f in study_files(cfg):
      hooks_mtime = max((p.stat().st_mtime for p in f.parent.glob("*.py")), default=0)
      key = (str(f), f.stat().st_mtime, hooks_mtime, id(cfg))
      s = cache.get(key)
      if isinstance(s, Study) and any(mtime_of(x) != t for x, t in s.read_mtimes):  # (its job script or a patch changed)
        s = None
      if s is None:
        try:
          s = Study(f, cfg)
          s.read_mtimes = [(x, mtime_of(x)) for x in s.read]
        except (ValueError, OSError) as e:
          s = {"error": str(e), "path": str(f), "name": f.parent.name}
        changed.append(s.name if isinstance(s, Study) else s["name"])
      seen[key] = s
      name = s.name if isinstance(s, Study) else s["name"]
      if name in out:
        other = out[name].path if isinstance(out[name], Study) else out[name]["path"]
        s = {"error": f"two studies are called {name}: {other} and {f}", "path": str(f), "name": name}
      out[name] = s
    self._studies = seen
    if changed or set(out) != getattr(self, "_study_names", None):  # (what changed outside shipyard: in the history)
      self._study_names = set(out)
      self.history_scan_studies(changed, set(out))
    return out

  def study(self, name, trial=False) -> Study:
    """The study name (its trial runs: trial, or its key NAME#trial; a kept trial: trial "kept:K", or its key
    NAME#kept:K)."""
    name, t = split_key(name)
    s = self.studies().get(name)
    if s is None:
      raise NotFound(f"No study {name!r} (studies: {', '.join(self.studies()) or 'none: studies = [globs] in the configuration'})")
    if not isinstance(s, Study):
      raise ValueError(s["error"])
    t = trial or t
    v = self.trial_view(s, kept_of(t)) if t else s
    done = self.__dict__.setdefault("_warm_set", set())
    if v.key not in done:  # (runs from before each run said whether it is a warm-up run: by the study's warm-up, once)
      self.x("UPDATE runs SET warm = (rep <= ?) WHERE study=? AND warm IS NULL", (v.warmup or 0, v.key))
      done.add(v.key)
    return v

  def trial_view(self, s: Study, kept: int | None = None) -> Study:
    """The study's trial runs (Study.as_trial), with the repeats and warm-up of the last Try; kept: a kept trial K,
    with those it had."""
    if kept is not None:
      info = self.kept_info(s, kept)
      if info is None:
        raise NotFound(f"{s.name}: no kept trial {kept} (kept: {', '.join(str(x['k']) for x in self.kept_trials(s)) or 'none'})")
      return s.as_trial(info.get("repeats"), info.get("warmup"), kept, info.get("values"))
    st = json.loads(self.setting(f"trial:{s.name}") or "{}")
    return s.as_trial(st.get("repeats"), st.get("warmup"), values=st.get("values"))

  # kept trials: the trial runs as they were before a Try replaced some of them (always: nothing is lost by trying)
  def kept_info(self, s: Study, k: int) -> dict | None:
    """What kept trial k of the study is (trial/kept/K/kept.json): {k, at, why, runs, repeats, warmup, values (those
    it was of, of the names not all tried; none: all), version (the
    id of the study's version then, in its history); before: study (its study.toml then), files ({name: text}: its
    job scripts …, then)}; None: there is none."""
    f = s.dir / "trial" / "kept" / str(int(k)) / "kept.json"
    try:
      return json.loads(f.read_text())
    except (OSError, ValueError):
      return None

  def kept_trials(self, s: Study, sizes=False) -> list[dict]:
    """The study's kept trials, the newest first: [{k, at, why, runs, repeats, warmup, kb (sizes)}]."""
    base, out = s.dir / "trial" / "kept", []
    for d in sorted(base.iterdir() if base.is_dir() else [], key=lambda p: -int(p.name) if p.name.isdigit() else 0):
      info = self.kept_info(s, int(d.name)) if d.name.isdigit() else None
      if info is None:
        continue
      x = {k: info.get(k) for k in ("k", "at", "why", "runs", "repeats", "warmup")}
      x["runs"] = self.one("SELECT COUNT(*) AS n FROM runs WHERE study=?", (f"{s.name}{KEPT}{info['k']}",))["n"]  # (as it is now: some deleted)
      if sizes:
        x["kb"] = dir_kb(d)
      out.append(x)
    return out

  def trial_anew(self, s: Study, why: str):
    """The trial now begun anew (a Try of other values): its runs kept first (a kept trial), then out of it (here: its
    rows, its files copied back and results; on the machines its directories stay, the new runs' replace them). Not
    while runs of it are under way."""
    key = s.name + TRIAL
    with self.lock:
      rows = self.q("SELECT state FROM runs WHERE study=?", (key,))
      busy = sum(r["state"] in UNDER_WAY for r in rows)
      if busy:
        raise ValueError(f"{busy} trial run(s) of {s.name} are under way, of the values tried before: cancel them first "
                         f"(or wait), or Try the same values")
    if not rows:
      return
    self.keep_trial(self.trial_view(s), why)
    with self.lock:
      self.x("DELETE FROM arrays WHERE study=? OR id IN (SELECT array FROM runs WHERE study=?)", (key, key))
      self.x("DELETE FROM runs WHERE study=?", (key,))
    for d in ("runs", "results"):
      shutil.rmtree(s.dir / "trial" / d, ignore_errors=True)
    log.info(f"study {s.name}: the trial now begun anew ({why})")

  def keep_trial(self, s: Study, why: str) -> int | None:
    """The study's trial runs that ended, as they are, kept (before a Try replaces some of them): their rows under
    NAME#kept:K, their files copied back (hard links) in trial/kept/K/runs, with the study.toml and the files it
    read (job scripts …) as they are now; their results written there. K (None: no ended trial runs)."""
    base = s.as_trial()
    with self.lock:
      rows = self.q(f"SELECT * FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))})", (base.key, *FINAL))
      if not rows:
        return None
      have = [int(split_key(r["study"])[1][5:]) for r in self.q("SELECT DISTINCT study FROM runs WHERE substr(study, 1, ?)=?",
                                                               (len(s.name + KEPT), s.name + KEPT))]
      kdir = s.dir / "trial" / "kept"
      have += [int(p.name) for p in (kdir.iterdir() if kdir.is_dir() else []) if p.name.isdigit()]
      k = max(have, default=0) + 1
      st = json.loads(self.setting(f"trial:{s.name}") or "{}")
      cols = [c["name"] for c in self.q("PRAGMA table_info(runs)") if c["name"] not in ("id", "study")]
      self.x(f"INSERT INTO runs (study, {', '.join(cols)}) SELECT ?, {', '.join(cols)} FROM runs WHERE study=? AND state IN "
             f"({','.join('?' * len(FINAL))})", (f"{s.name}{KEPT}{k}", base.key, *FINAL))
    kept = base.as_trial(st.get("repeats"), st.get("warmup"), k)
    for r in rows:  # (their files: hard links, cheap; a file the next run writes anew is a new file)
      src = self.local_run_dir(base, r)
      if src.is_dir():
        dest = self.local_run_dir(kept, r)
        dest.parent.mkdir(parents=True, exist_ok=True)
        def link(a, b):
          try:
            os.link(a, b)
          except OSError:
            shutil.copy2(a, b)
        shutil.copytree(src, dest, copy_function=link, dirs_exist_ok=True)
    files = {}
    for f in [p for p in getattr(s, "read", []) if p != s.path]:
      try:
        files[str(Path(f).relative_to(s.dir))] = Path(f).read_text()
      except (OSError, ValueError, UnicodeDecodeError):
        pass
    info = {"k": k, "at": time.time(), "why": why, "runs": len(rows), "repeats": st.get("repeats") or 1, "warmup": st.get("warmup") or 0}
    if st.get("values"):
      info["values"] = st["values"]
    vid = self.history_current_id("studies", s.name)
    if vid is not None:  # (the study then: its version in the history)
      info["version"] = vid
    else:  # (no history to point to: a copy, as before)
      info.update({"study": s.path.read_text() if s.path.is_file() else "", "files": files})
    (s.dir / "trial" / "kept" / str(k)).mkdir(parents=True, exist_ok=True)
    (s.dir / "trial" / "kept" / str(k) / "kept.json").write_text(json.dumps(info, indent=1))
    try:
      self.write_results(kept)
    except Exception as e:
      log.warning(f"study {s.name}: kept trial {k}: results not written: {e}")
    log.info(f"study {s.name}: trial kept as {k} ({len(rows)} runs; {why})")
    return k

  # creating and editing studies (the page)
  def study_locations(self) -> list[dict]:
    """Where new studies can go: the studies globs with one * as a whole directory name (DIR/*/study.toml)."""
    out = []
    for pat in self.config().study_patterns:
      parts = Path(os.path.normpath(pat)).parts
      wild = [i for i, x in enumerate(parts) if any(c in x for c in "*?[")]
      if len(wild) == 1 and parts[wild[0]] == "*" and 0 < wild[0] < len(parts) - 1:
        i = wild[0]
        out.append({"pattern": os.path.normpath(pat), "dir": str(Path(*parts[:i])), "file": str(Path(*parts[i + 1:]))})
    return out

  def add_studies_glob(self, pattern: str) -> dict:
    """Add studies = [pattern] to the main configuration file (only if it has none: then edit it by hand)."""
    pattern = pattern.strip()
    if not pattern.endswith(".toml") or "*" not in pattern:
      raise ValueError(f"{pattern!r}: a glob of study files, e.g. ~/studies/*/study.toml")
    f = self.config_path
    text = f.read_text() if f.exists() else ""  # (a configuration of machines/ and codes/ only: the file is new)
    if re.search(r"^\s*studies\s*=", text, re.M):
      raise ValueError(f"{f} has studies = [...] already: add the glob there")
    new = f"studies = [{json.dumps(pattern)}]\n" + ("\n" if text.strip() else "") + text
    Config(f, {f: new})  # (checked first)
    self.write_config({f: new})
    return {"locations": self.study_locations()}

  def study_entry(self, name) -> tuple[Path, dict | Study]:
    s = self.studies().get(name)
    if s is None:
      raise NotFound(f"No study {name!r}")
    return Path(s.path if isinstance(s, Study) else s["path"]), s

  def study_form(self, name) -> dict:
    """A study as the page's form shows it (also one that is wrong, if its file reads at all)."""
    f, s = self.study_entry(name)
    try:
      raw = f.read_text()
    except OSError as e:
      raise ValueError(f"{f}: {e}") from None
    try:
      form, parse = study_to_form(tomllib.loads(raw), f.parent), None
    except tomllib.TOMLDecodeError as e:  # (a file that does not read: its TOML only, to put right)
      form, parse = {}, f"{f}: {e}"
    form["name"] = name
    return {"form": form, "raw": raw, "toml_error": parse,
            "error": None if isinstance(s, Study) else s["error"], "path": str(f), "dir": str(f.parent),
            "has_runs": bool(self.q("SELECT 1 FROM runs WHERE study IN (?, ?) LIMIT 1", (name, name + TRIAL)))}

  def new_study_id(self, loc: dict) -> str:
    """The next number not taken in location loc, nor by any study (its id and directory: 1, 2, …)."""
    taken = set(self.studies()) | {p.name for p in Path(loc["dir"]).glob("*")} | set(
      r["study"] for r in self.q("SELECT DISTINCT study FROM runs"))
    n = 1 + max((int(x) for x in taken if x.isdigit()), default=0)
    while str(n) in taken:
      n += 1
    return str(n)

  def study_draft(self, name, form, location=None) -> dict:
    """What saving the page's form would write: {f (study.toml now), target (where it goes), data, files, old, new}.
    name None: a new study in location (a studies glob), its id the next number. A study's id (its directory, its
    runs, its paths on the machines) never changes; its title (the name shown) is any text."""
    if name is None:
      loc = next((x for x in self.study_locations() if x["pattern"] == location), None)
      if not loc:
        raise ValueError("choose where the study goes (a studies glob DIR/*/study.toml)")
      new = self.new_study_id(loc)
      f = Path(loc["dir"]) / new / loc["file"]
      old = {}
    else:
      new = name
      f, _ = self.study_entry(name)
      try:
        old = tomllib.loads(f.read_text())
      except (tomllib.TOMLDecodeError, OSError):
        old = {}
    data, files = study_from_form(form, old)
    return {"f": f, "target": f, "data": data, "files": files, "old": old, "new": new}

  @contextlib.contextmanager
  def draft_study(self, draft: dict):
    """The study of a draft, in a scratch directory next to where it goes (removed afterwards)."""
    f, new, data = draft["f"], draft["new"], draft["data"]
    parent = draft["target"].parent.parent
    parent.mkdir(parents=True, exist_ok=True)
    check = Path(tempfile.mkdtemp(prefix=f".{new}.check-", dir=parent))  # (hidden: no study glob finds it)
    try:
      (check / f.name).parent.mkdir(parents=True, exist_ok=True)
      for rel, t in draft["files"].items():
        (check / rel).parent.mkdir(parents=True, exist_ok=True)
        (check / rel).write_text(t)
      text = study_toml(data)
      (check / f.name).write_text(f"name = {json.dumps(new)}\n" + (text if "name" not in data else text.split("\n", 1)[1]))
      yield Study(check / f.name, self.config())
    finally:
      shutil.rmtree(check, ignore_errors=True)

  def save_study(self, name, form, location=None, results=True, origin="form", restore=None, restore_of=None) -> dict:
    """Create (name None: in location, a studies glob) or change a study from the page's form: its study.toml, job
    script, files and hooks. Checked as a whole first (in a scratch directory); nothing is written if it is wrong.
    Each save is a version of it (history): origin, restore (the version it restores; restore_of: of a removed
    study, its history's key: the new one's history goes on from it)."""
    if restore_of:
      self.history_check_restore_of("studies", restore_of)
    dr = self.study_draft(name, form, location)
    with self.history_hold("studies", dr["new"]):
      return self.save_study_held(name, dr, results, origin, restore, restore_of)

  def save_study_held(self, name, dr, results, origin, restore, restore_of) -> dict:
    f, target, data, files, old = dr["f"], dr["target"], dr["data"], dr["files"], dr["old"]
    with self.draft_study(dr) as s:
      s.points()
    if name:
      self.history_sync("studies", name)  # (as it was: if the history does not have it yet)
    if target != f:
      f.parent.rename(target.parent)
    target.parent.mkdir(parents=True, exist_ok=True)
    for rel in study_sources(old) - set(files):  # (files the form no longer has)
      (target.parent / rel).unlink(missing_ok=True)
    for rel, t in {**files, f.name: study_toml(data)}.items():
      p = target.parent / rel
      p.parent.mkdir(parents=True, exist_ok=True)
      tmp = p.with_name(f".{p.name}.tmp")
      tmp.write_text(t)
      tmp.replace(p)
    if not name:  # (a new one: its own history, or the one it is restored from)
      if restore_of:
        self.history_rename("studies", restore_of, dr["new"])
      else:
        self.history_aside("studies", dr["new"])
    self.history_saved("studies", dr["new"], "restore" if restore else origin if name else "created",
                       f"restored version {int(restore)}" + (f" of removed study {restore_of.split('~')[0]}" if restore_of else "") if restore else None)
    self.changed()
    if name and results:  # (the values taken may have changed: anew from the runs' files)
      try:
        self.write_results(self.study(dr["new"]), again=True)
        if self.q("SELECT 1 FROM runs WHERE study=? LIMIT 1", (dr["new"] + TRIAL,)):  # (and the trial runs')
          self.write_results(self.study(dr["new"], trial=True), again=True)
      except Exception as e:
        log.warning(f"study {dr['new']}: results not rewritten: {e}")
    return {"name": dr["new"], "path": str(target)}

  def save_study_raw(self, name, raw: str, restore=None) -> dict:
    """A study's study.toml as typed (tab TOML: its comments stay): checked as a whole first (a file of its own next to
    it, its job script and files where they are); nothing is written if it is wrong. Its id (name, or its
    directory's) stays; the results anew (the values taken may have changed)."""
    f, _ = self.study_entry(name)
    raw = str(raw or "")
    try:
      tomllib.loads(raw)
    except tomllib.TOMLDecodeError as e:
      raise ValueError(f"study.toml: {e}") from None
    check = f.with_name(f".{f.name}.check-{os.getpid()}")  # (hidden: no study glob finds it)
    try:
      check.write_text(raw)
      s = Study(check, self.config())
      if s.name != name:
        raise ValueError(f"name = {s.name!r}: the study's id is {name!r} (its runs, its directories on the machines): "
                         f"it stays (the title shown: title = \"…\")")
      s.points()
    finally:
      check.unlink(missing_ok=True)
    with self.history_hold("studies", name):
      self.history_sync("studies", name)
      tmp = f.with_name(f".{f.name}.tmp")
      tmp.write_text(raw)
      tmp.replace(f)
      self.history_saved("studies", name, "restore" if restore else "TOML", f"restored version {int(restore)}" if restore else None)
    self.changed()
    try:  # (the values taken may have changed: anew from the runs' files)
      self.write_results(self.study(name), again=True)
      if self.q("SELECT 1 FROM runs WHERE study=? LIMIT 1", (name + TRIAL,)):
        self.write_results(self.study(name, trial=True), again=True)
    except Exception as e:
      log.warning(f"study {name}: results not rewritten: {e}")
    return {"name": name, "path": str(f)}

  def preview_run(self, s: Study, pick: dict | None) -> tuple:
    """(the chosen run, or the first without a problem; how it runs; its array; all runs (brief); problems) of a study
    (for the page: before it is saved). Where on the machine: its root as configured (not asked for)."""
    runs, problems = self.runs_of(s)
    brief = [{"code": r["code"], "unit": r["unit"], "target": r["target"], "slug": r["point"]["slug"], "rep": r["rep"], "values": r["point"]["values"],
              "problem": r["problem"], "node_hours": r["node_hours"], "instance": r["instance"]} for r in runs]
    pick = pick or {}
    run = next((r for r in runs if r["target"] == pick.get("target") and r["point"]["slug"] == pick.get("slug")
                and r["rep"] == int(pick.get("rep") or 1)), None)
    run = run or next((r for r in runs if not r["problem"]), None) or (runs[0] if runs else None)
    if run is None:
      raise ValueError("no runs: choose targets")
    if run["problem"] or not run["instance"]:
      raise ValueError(f"{run['target']} {run['point']['slug']}: {run['problem']}")
    m = self.machine(run["target"])
    root = self.root(m, resolve=False) or m.root_expr
    rr = self.resolve_run(s, run, root, None, explain=True)
    rr["all_runs"] = runs  # (study_preview: {launcher} on each machine)
    a = {"id": "N", "jobdir": f"{root}/studies/{s.name}/jobs/aN", "ntasks": sum(
           1 for r in runs if r["target"] == run["target"] and r["code"] == run["code"] and r["instance"] == run["instance"] and not r["problem"]),
         "target": run["target"], "sbatch": rr["sbatch"], "env_sh": f"{root}/snapshots/b…/env.sh",
         "requires_run_env": rr["requires_run_env"], "launcher": rr["launcher"]}
    return run, rr, a, brief, problems

  def study_preview(self, name, form, location=None, pick=None) -> dict:
    """The page's form, worked out without saving it: its runs, and for one run its job script, its files, the
    placeholders it has and the script of its job array."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      out = {"runs": [], "problems": []}
      try:
        run, rr, a, out["runs"], out["problems"] = self.preview_run(s, pick)
      except ValueError as e:
        out["error"] = str(e)
        out["source_files"] = s.source_checks
        if not out["runs"]:
          try:
            pts, _ = s.points()
            out["runs"] = [{"target": "", "slug": p["slug"], "rep": 1, "values": p["values"], "problem": p["problem"]} for p in pts]
          except ValueError:
            pass
        return out
      out["source_files"] = s.source_checks
      out["pick"] = {"target": run["target"], "slug": run["point"]["slug"], "rep": run["rep"], "code": run["code"], "unit": run["unit"]}
      out.update({k: rr[k] for k in ("script", "files", "sbatch", "dropped", "launcher", "run_dir", "run_env", "res")})
      out["files"] = {k: v for k, v in rr["files"].items() if k != RUN_SCRIPT}
      rd = rr["render"]
      if rd.get("study_recipe"):  # (the study changes the build: how)
        out["build"] = {"instance": run["instance"], "changes": recipe_text(rd["study_recipe"]),
                        "scripts": {k: rd[k + "_sh"] for k in ("prepare", "configure", "build", "install") if rd.get(k + "_sh")},
                        "edits": sum(1 for x in rd["study_recipe"] if x["as"] in ("patch", "template", "script"))}
      out["array_script"] = job_script(s, a)
      out["job"] = rr["explain"]  # (how its job script comes about: the page's one view of it)
      out["job"].update(own=[{"text": o, "why": w} for o, w in own_options(s, a)] if a["launcher"] == "slurm" else [],
                        ntasks=a["ntasks"], jobdir=a["jobdir"], env_sh=a["env_sh"], run_dir=rr["run_dir"], study=s.name,
                        task=task_file(rr), files=sorted(k for k in rr["files"] if k != RUN_SCRIPT))
      out["machines"] = self.machines_run(s)
      out["warnings"] = s.profile_warnings([{"target": r["target"], "rep": r["rep"], "res": r["res"], "problem": r["problem"]}
                                            for r in rr["all_runs"]], {m["target"]: m["launcher"] for m in out["machines"]})
      for mr in out["machines"]:  # (the run there: {launcher}, its job script; the point picked, else the first there)
        there = [r for r in rr["all_runs"] if r["target"] == mr["target"] and r["unit"] == mr.get("code", r["unit"])
                 and not r["problem"] and r["instance"]]
        o = run if mr["target"] == run["target"] and mr.get("code", run["unit"]) == run["unit"] else next(
          (r for r in there if r["point"]["slug"] == run["point"]["slug"] and r["rep"] == run["rep"]), there[0] if there else None)
        if not o:
          mr["launch_error"] = "no run there without a problem"
          continue
        try:
          if o is run:
            r2 = rr
          else:
            m = self.machine(o["target"])
            r2 = self.resolve_run(s, o, self.root(m, resolve=False) or m.root_expr, None)
        except ValueError as e:
          mr["launch_error"] = str(e)
          continue
        mr.update({"launch": r2["values"].get("launcher", ""), "script": r2["script"], "run_sbatch": r2["sbatch"], "res": r2["res"],
                   "slug": o["point"]["slug"], "rep": o["rep"]})
      out["node_hours"] = s.node_hours(rr["res"])
      shown = set()
      ph = []
      def add(group, keys, src=None):
        for k in keys:
          if k in rr["values"] and k not in shown:
            shown.add(k)
            ph.append({"name": k, "value": value_text(rr["values"][k]), "group": group, **({"where": src[k]} if src else {})})
      lead = list(s.lead_axes())
      over = (s.scaling or {}).get("over")
      add("scaling", [over, f"{over}_grid", "size", "local_size"] if over else [])
      add("point", [k for k in rr["groups"]["point"] if k not in lead])
      add("computed", rr["groups"]["computed"], {k: f"= {s.computed[k]}" for k in rr["groups"]["computed"]})
      add("launch", rr["groups"]["launch"])
      add("run", rr["groups"]["run"])
      add("build", sorted(rr["groups"]["build"]))
      add("machine", sorted(rr["groups"]["machine"]))
      add("vars", sorted(rr["groups"]["vars"]), rr["groups"]["vars"])
      add("runvars", sorted(rr["groups"]["runvars"]), rr["groups"]["runvars"])
      for x in ph:  # ({env}, {CODE.env}: several lines; in the list what they are)
        if x["name"] == "env" or x["name"].endswith(".env") and x["value"].startswith("# {"):
          b = x["value"].split("\n")
          n = sum(1 for y in b[2:] if not y.startswith(("[ -n", "{ echo")))
          x["value"] = f"source {b[1].split(' ', 1)[1]} + {n} line{'s' if n != 1 else ''} of the run settings"
      out["placeholders"] = ph
      return out

  def machines_run(self, s: Study) -> list[dict]:
    """How a study runs on each of its targets (the Summary's check): [{target, launcher (what it runs with), own (the
    configuration's launcher), sbatch (the configuration's options and the study's own there), on (it has its own)}]."""
    cfg, out, seen = self.config(), [], set()
    labels = list(dict.fromkeys(unit_label(s, u) for u in s.units))
    for unit in s.units:  # (the builds that run alone: by code; each run group)
      label = unit_label(s, unit)
      bs = s.groups[unit]["builds"] if isinstance(unit, int) else [b for b in s.builds if b[0] == unit[0] and b not in s.group_of]
      c = bs[0][0]
      ts = [x for x in dict.fromkeys(y for b in bs for y in s.targets_of[b[0]][b[1]])
            if not isinstance(unit, int) or all(x in s.targets_of[b[0]][b[1]] for b in bs)]
      for t in ts:
        if (label, t) in seen:
          continue
        seen.add((label, t))
        ct = cfg.targets[t]
        layers = [(None, cfg.machines[ct["_machine"]].get("run", {})), (None, ct.get("_env_run", {})), (None, cfg.codes[c].get("run", {}))]
        merged = merge_run(layers)
        own = merged["launcher"] or "slurm"
        out.append({"target": t, "launcher": s.launcher or own, "own": own, "sbatch": merge_options(merged["sbatch"]),
                    "config_sbatch": merged["sbatch"]}
                   | ({"code": label} if len(labels) > 1 else {}))
    return out

  def source_preview(self, name, form, location=None, pick=None) -> dict:
    """The study's changes to the source (its templates and scripts) for one run's point, tried on a throwaway copy
    of the code at the commit its build uses (a shared clone of the local clone, in a temporary directory: the
    clone is not touched), here, not on the machine. {sha, variant, slug, values, steps: [{as, label, ok, output,
    diff, file?, dest?, before?, after?}]}: each step's diff from the state before it."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      run, *_ = self.preview_run(s, pick)
      s, run = one_build_of(s, run)
      _, rec = s.recipe({**run["point"]["values"], "code": run["code"], "variant": run["variant"]})
      edits = [x for x in rec if x["as"] in ("patch", "template", "script")]
      if not edits:
        raise ValueError("the study changes no files of the source (no patch, no marker in a file, no script on the source)")
      commit = split_instance(run["instance"])[2] or self.pin_of(s, run["variant"])[0]
      if not commit:
        snap = self.snapshot(s.code, run["variant"])
        if "error" in snap:
          raise ValueError(f"{s.code}:{run['variant']}: {snap['error']}")
        commit = snap["sha"]
      path = Path(self.config().codes[s.code]["path"]).expanduser()
      out = {"sha": commit[:12], "variant": run["variant"], "slug": run["point"]["slug"],
             "values": {k: value_text(v) for k, v in run["point"]["values"].items()}, "steps": []}
      with tempfile.TemporaryDirectory(prefix="shipyard-source-") as tmp:
        git("clone", "-q", "--shared", "--no-checkout", str(path), tmp, timeout=300)
        git("checkout", "-q", "--detach", commit, cwd=tmp, timeout=300)
        who = {"GIT_AUTHOR_NAME": "shipyard", "GIT_AUTHOR_EMAIL": "shipyard@localhost",
               "GIT_COMMITTER_NAME": "shipyard", "GIT_COMMITTER_EMAIL": "shipyard@localhost"}

        def read(rel):
          f = Path(tmp, rel)
          try:
            return f.read_text(errors="replace")[:200000] if f.is_file() else None
          except OSError:
            return None
        for x in edits:
          if x["as"] == "patch":
            step = {"as": "patch", "file": x["file"], "label": f"patch of {x['file']}" + (
              f" with {', '.join(f'{k} → {v}' for k, v in x['values'].items())}" if x.get("values") else "")}
          elif x["as"] == "template":
            step = {"as": "template", "file": x["file"], "dest": template_dest(x["file"]),
                    "label": f"{x['marker']} in {x['file']} → {x['value']}", "before": read(x["file"])}
          elif x.get("file"):
            step = {"as": "script", "file": x["file"], "label": f"{x['file']} {x['args']}".strip() + f" ({script_label(x)})"}
          else:
            step = {"as": "script", "label": f"{x['lang']} script of the study ({script_label(x)})"}
          git("add", "-A", cwd=tmp, timeout=300)
          try:
            r = subprocess.run(["bash", "-c", "set -eo pipefail\n" + prepare_body([x])], cwd=tmp, capture_output=True,
                               text=True, timeout=120, stdin=subprocess.DEVNULL)
            step["ok"], step["output"] = r.returncode == 0, (r.stdout + r.stderr)[-20000:]
            if r.returncode:
              step["output"] += f"(it ended with exit status {r.returncode})\n"
          except subprocess.TimeoutExpired:
            step["ok"], step["output"] = False, "stopped: it ran longer than 2 minutes"
          git("add", "-A", "-N", cwd=tmp, timeout=300)
          step["diff"] = subprocess.run(["git", "diff", "--no-color", "--no-ext-diff"], cwd=tmp, capture_output=True,
                                        text=True, timeout=300).stdout[:200000]
          if x["as"] == "template":
            step["after"] = read(step["dest"])
          git("add", "-A", cwd=tmp, timeout=300)
          git("-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "--no-verify", "-m", "step", cwd=tmp, env=who, timeout=300)
          out["steps"].append(step)
      return out

  # the study's patches (tab Patch): edits of the code's files, as git diffs of the source the study builds
  def patch_base(self, name, form) -> dict:
    """The source the form's patches are made on: {code, variant, sha, path (the local clone)}: the commit the
    study's builds of its first variant use (pinned; else the variant's, as it is now)."""
    cfg = self.config()
    code = str(form.get("patch_code") or "") if str(form.get("patch_code") or "") in (form.get("codes") or []) else str(form.get("code") or "")
    if code not in cfg.codes:
      raise ValueError("choose the code first (Where)")
    vo = form.get("variants_of") if isinstance(form.get("variants_of"), dict) else {}
    v = str(((vo.get(code) if vo.get(code) else None) or (form.get("variants") if code == form.get("code") else None) or ["default"])[0] or "default")
    sha = self.pins(name).get(f"{code}:{v}") if name and str(form.get("commit") or "pin") == "pin" else None
    if not sha:
      snap = self.snapshot(code, v)
      if "error" in snap:
        raise ValueError(f"{code}:{v}: {snap['error']}")
      sha = snap["sha"]
    return {"code": code, "variant": v, "sha": sha, "path": Path(cfg.codes[code]["path"]).expanduser()}

  def source_files(self, name, form) -> dict:
    """The files of the source the patches are made on: {code, variant, sha, files}."""
    b = self.patch_base(name, form)
    out = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", b["sha"]], cwd=b["path"], capture_output=True,
                         timeout=120)
    if out.returncode:
      raise ValueError(f"{b['code']}: {out.stderr.decode(errors='replace').strip()}")
    return {"code": b["code"], "variant": b["variant"], "sha": b["sha"][:12],
            "files": [f for f in out.stdout.decode(errors="replace").split("\0") if f]}

  def source_text(self, b: dict, file) -> str:
    f = source_path(file, "the file")
    r = subprocess.run(["git", "show", f"{b['sha']}:{f}"], cwd=b["path"], capture_output=True, timeout=120)
    if r.returncode:
      raise ValueError(f"{f}: not in {b['code']} at {b['sha'][:12]}")
    if b"\0" in r.stdout[:65536] or len(r.stdout) > 2_000_000:
      raise ValueError(f"{f}: not a text file (or larger than 2 MB): it cannot be edited here")
    return r.stdout.decode(errors="replace")

  def source_file(self, name, form, file, diff=None) -> dict:
    """A file of the source to edit: {file, sha, original, text (with the study's patch of it, if any), error?}."""
    b = self.patch_base(name, form)
    original = self.source_text(b, file)
    out = {"file": source_path(file, "the file"), "sha": b["sha"][:12], "original": original, "text": original}
    if diff:
      with tempfile.TemporaryDirectory(prefix="shipyard-patch-") as tmp:
        p = Path(tmp, out["file"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(original.encode())
        r = subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=tmp, input=diff.encode(), capture_output=True,
                           timeout=120, env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(Path(tmp).parent)))
        if r.returncode:
          out["error"] = (f"the edit does not apply to {out['file']} at {out['sha']} (the code changed): the file is shown "
                          f"as it is there; edit it again. {r.stderr.decode(errors='replace').strip()}")
        else:
          out["text"] = p.read_bytes().decode(errors="replace")
    return out

  def patch_diff(self, name, form, file, text) -> dict:
    """The git diff of an edited file of the source (text) from the source the patches are made on: {file, diff}
    (empty: no change)."""
    b = self.patch_base(name, form)
    f = source_path(file, "the file")
    original = self.source_text(b, f)
    text = str(text)
    if "\r\n" in original and "\r\n" not in text:  # (the page has only \n)
      text = text.replace("\n", "\r\n")
    with tempfile.TemporaryDirectory(prefix="shipyard-patch-") as tmp:
      for side, t in (("a", original), ("b", text)):
        p = Path(tmp, side, f)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(t.encode())
      r = subprocess.run(["git", "diff", "--no-index", "--no-color", "--no-ext-diff", "--src-prefix=", "--dst-prefix=",
                          "--", f"a/{f}", f"b/{f}"], cwd=tmp, capture_output=True, timeout=120,
                         env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(Path(tmp).parent)))
      if r.returncode not in (0, 1):
        raise ValueError(f"git diff: {r.stderr.decode(errors='replace').strip()}")
    return {"file": f, "sha": b["sha"][:12], "diff": r.stdout.decode(errors="replace")}

  def study_builds(self, name, form, location=None, fresh=False) -> dict:
    """The builds the form's runs need (the study as on the page, saved or not), with their state: {code, compile
    (the values used at compile time), builds: [{target, variant (the build's instance), base, values, label, runs,
    slug, state, reasons, ok, last, active, error}], problems}. The same builds as submitting asks for (a build is
    named by its compile-time changes and commit): a study submitted later uses them. fresh: the code's commits
    looked at anew (as submitting does)."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      if fresh:
        for c in s.codes:
          for v in s.variants_of[c]:
            self.snapshot(c, v, fresh=True)
          for ref in self.study_refs(s.view(c)):
            self.ref_snapshot(c, ref, fresh=True)
      runs, problems = self.runs_of(s)
      names = [n for u in s.uses if u["as"] in ("cmake", "make", "template", "script", "branch")
               for n in (u.get("values") or [u["value"]])]
      names += [m for x in s.patches for m in patch_names(x["diff"])]  # (values in the patches: compile time)
      names = list(dict.fromkeys(names))
      builds = {}
      for run in runs:
        if not run["instance"] or run["problem"]:
          continue
        for key in cells_of(run["code"], run["target"], run["instance"]):
          if key not in builds:
            vals = run["point"]["values"]
            builds[key] = {"code": key[0], "target": key[1], "variant": key[2], "base": split_instance(key[2])[0],
                           "values": {n: value_text(vals[n]) for n in names if n in vals},
                           "label": self.render_params(s, key[2]), "runs": 0, "slug": run["point"]["slug"]}
          builds[key]["runs"] += 1
    memo = {}
    for b in builds.values():
      try:
        c = self.cell(b["code"], b["target"], b["variant"], memo)
        b.update(state=c["state"], reasons=c["reasons"], ok=c["ok"], last=c["last"], active=c["active"], error=c.get("error"))
      except Exception as e:
        b.update(state="error", reasons=[], ok=None, last=None, active=[], error=str(e))
    return {"code": s.code, "codes": s.codes, "compile": names, "builds": list(builds.values()), "problems": problems}

  def build_study(self, name, form, location=None, only=None) -> dict:
    """Build what the form's runs need (only: [[target, instance]]; default: all) that is not up to date and not
    under way, with the codes they need: the same builds as submitting asks for. Then study_builds."""
    info = self.study_builds(name, form, location, fresh=True)
    want = {tuple(x) for x in only} if only else None
    with self.lock:
      todo = [(b["code"], b["target"], b["variant"]) for b in info["builds"]
              if (want is None or (b["target"], b["variant"]) in want or (b["target"], b["variant"], b["code"]) in want)
              and b["state"] not in ("up to date", "running", "starting", "queued")]
      ids = self.request(todo) if todo else []
    self.wake.set()
    return {**self.study_builds(name, form, location), "requested": ids}

  def build_programs(self, name, form, location=None, pick=None, build=None) -> dict:
    """What the build of a run of the study (the form's; pick: which run) has on its machine, for the job script:
    the programs (executable files) in its {prefix}, or, without an install step, in its {build} (what a snapshot
    takes). build: CODE:VARIANT, which of the study's builds (a run that has it, on the run's machine if one there
    has; default the run's first). {target, variant, instance, install_step, places: [{ph, path, of, exists, files,
    programs}], build, builds (the study's, CODE:VARIANT)}."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      run, rr, *_ = self.preview_run(s, pick)
      builds = [build_id(c, v) for c, v in s.builds]
      want = tuple(str(build).split(":", 1)) if build and str(build) in builds else None

      def has(r):  # (the run has the build wanted)
        pairs = split_multi(r["instance"]) or [((code_of(r) or s.code), r["instance"])]
        return any((x, split_instance(i)[0]) == want for x, i in pairs)
      if want and not has(run):
        there = [r for r in rr["all_runs"] if r["instance"] and not r["problem"] and has(r)]
        run = next((r for r in there if r["target"] == run["target"]), there[0] if there else run)
      sv, run = one_build_of(s, run, *(want or ()))
      code = code_of(run) or sv.code
    target, variant, inst = run["target"], run["variant"], run["instance"] or run["variant"]
    try:
      install = bool(self.render(code, target, variant)["install_sh"])
    except Exception:
      install = True
    m = self.machine(target)
    root = self.root(m)
    _, ps, _ = split_instance(inst)
    ph = "prefix" if install else "build"
    places = []
    if ps is not None:  # (the run's study build, then the variant's own: the study build may not be built yet)
      places.append({"ph": ph, "path": build_paths(root, target, code, inst)[ph], "of": "this run's study build"})
    places.append({"ph": ph, "path": build_paths(root, target, code, variant)[ph], "of": f"the build of {build_id(code, variant) if len(s.codes) > 1 else variant}"})
    q = shlex.quote
    script = "".join(f'echo "@@ {i}"; if [ -d {q(p["path"])} ]; then echo "DIR $(find {q(p["path"])} -type f 2> /dev/null | head -100000 | wc -l)"; '
                     f'find {q(p["path"])} -maxdepth 4 \\( -name CMakeFiles -o -name .git -o -name "_deps" \\) -prune -o -type f -perm -u+x -print '
                     f'2> /dev/null | head -400; fi\n' for i, p in enumerate(places))
    out = m.sh(script, timeout=120).decode("utf-8", "replace").splitlines()
    cur = None
    for p in places:
      p.update(exists=False, files=0, programs=[])
    for line in out:
      if line.startswith("@@ "):
        cur = places[int(line[3:])]
      elif cur is not None and line.startswith("DIR "):
        cur["exists"], cur["files"] = True, int(line[4:] or 0)
      elif cur is not None and line.startswith(cur["path"] + "/"):
        rel = line[len(cur["path"]) + 1:]
        if not re.search(r"\.(so(\.[\d.]+)?|a|o|dylib|cmake)$", rel):
          cur["programs"].append(rel)
    for p in places:  # (bin/ first, then by depth and name)
      p["programs"].sort(key=lambda r: (not r.startswith("bin/"), r.count("/"), r))
      p["programs"] = p["programs"][:120]
    return {"target": target, "variant": variant, "instance": inst, "install_step": install, "places": places,
            "build": build_id(code, split_instance(inst)[0]), "builds": builds}

  def try_extract(self, name, form, run_id=None, sample=None) -> dict:
    """The values taken (the form's, without hooks) from a finished run's copied-back files (run_id: of the study
    name), or from a sample (text) as one of its files: {values, problems, files}."""
    rows = check_extract(extract_from_form(form.get("extract") or []), "values taken")
    if not rows:
      raise ValueError("no values to take yet: add one")
    outputs = {o["name"]: o["path"] for o in check_outputs(outputs_from_form(form.get("outputs") or []), "output files")}
    stub = type("Stub", (), {"extract": rows, "output_paths": outputs, "hook": staticmethod(lambda *a: None)})()
    with tempfile.TemporaryDirectory() as tmp:
      if run_id:
        r = self.one("SELECT * FROM runs WHERE id=? AND study IN (?, ?)", (int(run_id), name, name + TRIAL))
        s = self.study(r["study"])
        d = self.local_run_dir(s, r)
        if not d.exists():
          raise ValueError(f"run {run_id}: its files are not copied back (it has not ended)")
        values = json.loads(point_rows(r)[0]["point"] or "{}")  # (a run of several points: its first)
        pdir = point_dir_of(point_rows(r)[0])
      else:
        sample = sample or {}
        rel = str(sample.get("file") or "stdout").strip()
        rel = re.sub(r"\{[^{}]*\}|[*?]|\[[^\]]*\]", "x", re.sub(r"\{point_dir\}/*", "", outputs.get(rel, rel))).replace("**/", "")  # (a file the pattern has)
        check_path(rel, "the file the sample is")
        d = Path(tmp)
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(str(sample.get("text") or ""))
        values, pdir = {}, ""
      metrics, problems = extract_metrics(stub, d, values, pdir)
      files = sorted(str(f.relative_to(d)) for f in d.rglob("*") if f.is_file())
    return {"values": metrics, "problems": problems, "files": files[:200]}

  def profile_check(self, name, form, location=None, job=0) -> dict:
    """Whether the study's profiler is on each of its machines, in the environment a profiled run of it has there,
    as its job has it before the launch: the build's env.sh, then the run environment (the machine's, its
    environment's, the codes', the study's, the profiler's setup), in its uenv (#SBATCH --uenv, --view), on a login
    node. job: of the machines of that job script (0: the study's own). {tool, results: [{target, ok, path, version,
    text, uenv}]}."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      job = int(job or 0)
      if job > len(s.jobs):
        raise ValueError(f"no job script {job + 1}")
      js = s.job_study(job)
      if not js.profile:
        raise ValueError("choose a profiler first")
      pr, out, why = js.profile, [], {}
      runs, _ = self.runs_of(s)
      for run in runs:
        t = run["target"]
        if any(x["target"] == t for x in out) or s.job_of(t) != job:
          continue
        if run["problem"] or not run["instance"] or not js.profiled(run["rep"]):
          why.setdefault(t, run["problem"])
          continue
        wrap = None
        try:
          m = self.machine(t)
          rr = self.resolve_run(s, run, self.root(m, resolve=False) or m.root_expr, None)
          wrap = uenv_run(rr["sbatch"])
          body = "\n".join([rr["env_sh"], *rr["run_env"]])
          exe = shlex.quote(pr["exe"])
          text = m.sh(f"""d=$(mktemp -d) || exit 0
cat > "$d/check.sh" <<'{EOF}'
{body}
p=$(command -v {exe}) || {{ echo "shipyard-missing"; exit 0; }}
echo "shipyard-path=$p"
{exe} --version 2>&1 | head -4
{EOF}
{wrap + ' ' if wrap else ''}bash -l "$d/check.sh" 2>&1 | tail -8; rm -rf "$d"
""", timeout=180).decode("utf-8", "replace")
          lines = text.splitlines()
          at = next((k for k, line in enumerate(lines) if line.startswith("shipyard-path=")), None)
          out.append({"target": t, "ok": at is not None, "path": lines[at].split("=", 1)[1] if at is not None else None,
                      "version": next((x.strip() for x in lines[at + 1:] if x.strip()), "") if at is not None else "",
                      "text": "" if at is not None else text.replace("shipyard-missing", "").strip()[-400:], "uenv": wrap})
        except Exception as e:
          out.append({"target": t, "ok": False, "path": None, "version": "", "text": str(e), "uenv": wrap})
      for t, p in why.items():  # (a machine with no run to look in: why)
        if not any(x["target"] == t for x in out):
          out.append({"target": t, "ok": False, "path": None, "version": "", "uenv": None,
                      "text": f"no run of it to look in: {p}" if p else "no profiled run on it"})
    return {"tool": pr["exe"], "results": out}

  def test_study_script(self, name, form, location=None, pick=None) -> dict:
    """sbatch --test-only of a run's job array on its machine: whether Slurm accepts the options (and when it would
    start). Nothing runs: the script goes to a temporary directory there, which is removed again."""
    dr = self.study_draft(name, {**form, "name": str(form.get("name") or "").strip() or "untitled"}, location)
    with self.draft_study(dr) as s:
      run, rr, a, _, _ = self.preview_run(s, pick)
      if rr["launcher"] != "slurm":
        return {"ok": None, "text": f"{run['target']} runs without Slurm (the shell launcher): nothing to test"}
      m = self.machine(run["target"])
      script = job_script(s, a)
    out = m.sh(f"""d=$(mktemp -d) || exit 0
cat > "$d/job.sh" <<'{EOF}'
{script}
{EOF}
cd "$d" && sbatch --test-only job.sh 2>&1; echo "shipyard-rc=$?"
rm -rf "$d"
""", timeout=90).decode("utf-8", "replace")
    m_rc = re.search(r"shipyard-rc=(\d+)", out)
    text = re.sub(r"shipyard-rc=\d+\s*", "", out).strip()
    ok = bool(m_rc) and m_rc[1] == "0"
    when = re.search(r"to start at (\S+)", text)
    return {"ok": ok, "target": run["target"], "raw": text,
            "text": (f"Slurm accepts it; it would start at {when[1].replace('T', ' ')}" if ok and when else
                     "Slurm accepts it" if ok else f"Slurm rejects it: {text[:500] or 'no answer'}")}

  def delete_study(self, name) -> dict:
    """Remove a study: its directory (definition, collected outputs, results) and its runs in the database. Not
    while runs are under way; the runs' directories on the machines stay (prune)."""
    f, _ = self.study_entry(name)
    if self.q(f"SELECT 1 FROM runs WHERE study IN (?, ?) AND state IN ({','.join('?' * len(UNDER_WAY))}) LIMIT 1", (name, name + TRIAL, *UNDER_WAY)):
      raise ValueError(f"{name} has runs under way (or trial runs): cancel them first")
    with self.lock:
      self.x("DELETE FROM arrays WHERE study IN (?, ?) OR id IN (SELECT array FROM runs WHERE study IN (?, ?))", (name, name + TRIAL) * 2)
      self.x("DELETE FROM runs WHERE study IN (?, ?) OR substr(study, 1, ?)=?", (name, name + TRIAL, len(name + KEPT), name + KEPT))
      self.x("DELETE FROM settings WHERE key=?", (f"trial:{name}",))
      self.x("DELETE FROM studies WHERE name=?", (name,))
      self.history_sync("studies", name)
    with self.history_hold("studies", name):
      shutil.rmtree(f.parent)
      self.history_record("studies", name, {}, "deleted", path=str(f))
    self.changed()
    return {"removed": str(f.parent)}

  def pins(self, name) -> dict:
    rows = self.q("SELECT pins FROM studies WHERE name=?", (name,))
    return json.loads(rows[0]["pins"] or "{}") if rows else {}

  def pin_of(self, s: Study, variant, fresh=False, ref=None) -> tuple[str | None, bool]:
    """(the commit the study's builds of variant use, whether pinned already); None: follows the variant. ref: of
    that branch, tag or commit (a value used as the branch): its commit always (pinned, else as it is now)."""
    if ref is not None:
      pinned = self.pins(s.name).get(f"{s.code}:{variant}@{ref}") if s.commit == "pin" else None
      if pinned:
        return pinned, True
      snap = self.ref_snapshot(s.code, ref, fresh=fresh)
      if "error" in snap:
        raise ValueError(snap["error"])
      return snap["sha"], False
    if s.commit != "pin":
      return None, False
    pinned = self.pins(s.name).get(f"{s.code}:{variant}")
    if pinned:
      return pinned, True
    snap = self.snapshot(s.code, variant, fresh=fresh)
    if "error" in snap:
      raise ValueError(f"{s.code}:{variant}: {snap['error']}")
    return snap["sha"], False

  # plan
  def runs_of(self, s: Study, root_of=None) -> tuple[list[dict], list[str]]:
    """Every run of the study: [{variant, target, point, rep, instance, problem, res, node_hours}], problems. A point
    of values in one run: subs, the points it has."""
    points, problems = s.run_groups()
    out = []
    for unit in s.units:  # (a build alone: its code's view of the study; a run group: a run has each)
      mine = [p for p in points if p["unit"] == unit]
      if isinstance(unit, int):
        runs = self.runs_of_group(s.group_view(unit), mine, problems)
      else:
        runs = self.runs_of_variant(s.view(unit[0]), unit[1], mine, problems)
      out += [dict(r, unit=unit_label(s, unit)) for r in runs]
    self.keep_recipes(s)
    if s.script_problem and s.script_problem not in problems:  # (a new list: s.points() keeps its own)
      problems = [s.script_problem, *problems]
    return out, problems

  def runs_of_group(self, g: Study, points: list[dict], problems: list[str]) -> list[dict]:
    """The runs of a run group (g: the group's view of the study): each with each build (its
    instance: multi_inst, CODE:INSTANCE|…), on the targets where every one of them is built."""
    cfg, out, launches = self.config(), [], {}
    base, bs = g.base or g, g.unit
    (c0, v0) = bs[0]
    every = [x for x in base.targets_of[c0][v0] if all(x in base.targets_of[c][v] for c, v in bs)]
    for x in dict.fromkeys(y for c, v in bs for y in base.targets_of[c][v]):
      if x not in every:
        problems.append(f"{x}: not every build of {base.group_name(g.group)} is built there "
                        f"({', '.join(build_id(c, v) for c, v in bs if x not in base.targets_of[c][v])} is not): no runs there")
    commits = {}
    narrow = bool({"code", "variant"} & set(getattr(base, "try_values", None) or {}))
    outside = [c for c in dict.fromkeys(c for c, _ in bs) if outside_blocks_of(g.script_raw, c)]  # (a run without them: a problem)

    def commit_of(c, v, p):
      sv = base.view(c)
      ref = sv.ref_of(p["values"]) if any(u["as"] == "branch" for u in sv.uses) else None
      if (c, v, ref) not in commits:
        try:
          sha = self.pin_of(sv, v, ref=ref)[0]
          commits[(c, v, ref)] = (sha, self.source_missing(sv, v, sha))
        except ValueError as e:
          commits[(c, v, ref)] = (None, str(e))
      return commits[(c, v, ref)]
    for t in every:
      tvars = {k: text_of(x) for k, x in cfg.targets[t].get("vars", {}).items()}
      try:
        tvars.update({k: text_of(x) for k, x in merge_run(run_layers(cfg, c0, t, v0, []))["vars"].items()})
      except ValueError:
        pass
      for p in points:
        problem, insts, res, every_inst = p["problem"], [], {}, []
        mine = bs
        if narrow:  # (a trial of some codes or variants only: the builds of the run's points; the others' blocks not written)
          have = {base.build_of(x["values"]) for x in p.get("subs") or []}
          mine = [b for b in bs if b in have] or bs
          left = [c for c in dict.fromkeys(c for c, _ in bs if c not in {x for x, _ in mine}) if c in outside]
          if left and not problem:
            problem = (f"{', '.join(left)} not tried, but the job script uses {'their' if len(left) > 1 else 'its'} placeholders "
                       f"outside a # shipyard: for {left[0]} block (put {'their' if len(left) > 1 else 'its'} lines in one to try without {'them' if len(left) > 1 else 'it'})")
        try:
          for c, v in bs:  # (each build's instance: a run of some of the points has those of its points, narrow_run)
            if problem:
              break
            sha, problem = commit_of(c, v, p)
            if not problem:
              every_inst.append((c, base.view(c).instance(v, {**p["values"], "code": c, "variant": v}, sha)))
              if (c, v) in mine:
                insts.append(every_inst[-1])
                cfg.check_cell(c, t, insts[-1][1])
          if not problem:
            res = self.run_resources(g, t, p["values"], tvars)
            if res.get("ntasks_from") is None and t not in launches:
              launches[t] = self.ntasks_user(g, t, insts[0][1])
            if res.get("ntasks_from") is None and launches[t]:
              problem = (f"{launches[t]} needs the number of tasks, and nothing gives it: set *tasks per run*, "
                         f"or #SBATCH --ntasks (or --ntasks-per-node, or --gpus with --gpus-per-task)")
        except ValueError as e:
          problem = str(e)
        inst = multi_inst(insts) + ("|" if len(insts) == 1 else "") if not problem else None  # (one: still a group's run)
        for rep in range(1, base.repeats + 1):
          out.append({"code": None, "variant": multi_inst([(c, v) for c, v in bs]), "target": t, "point": p, "rep": rep, "instance": inst,
                      "problem": problem, "res": res, "node_hours": base.node_hours(res) if res else None,
                      "insts": every_inst if not problem else None, "outside": outside, "builds_of": {build_id(c, v): (c, v) for c, v in bs}})
    return out

  def runs_of_variant(self, s: Study, v: str, points: list[dict], problems: list[str]) -> list[dict]:
    """The runs of a variant of a code (s: the study as the code sees it) at points."""
    out, launches = [], {}  # (launches: by (target, instance), what uses {ntasks} there)
    cfg = self.config()
    branch = any(u["as"] == "branch" for u in s.uses)
    commits, missing = {}, {}  # (by the branch of a point: its commit, or the problem; what is not in the source)

    def commit_of(p):
      ref = s.ref_of(p["values"]) if branch else None
      if ref not in commits:
        try:
          commits[ref] = (self.pin_of(s, v, ref=ref)[0], None)
        except ValueError as e:
          commits[ref] = (None, str(e))
          if ref is None:
            problems.append(str(e))
        c = commits[ref][0]
        if c not in missing:
          missing[c] = self.source_missing(s, v, c)
      c, err = commits[ref]
      return c, (err if ref is not None else None) or missing[c]
    for t in s.targets[v]:
      tvars = {k: text_of(x) for k, x in cfg.targets[t].get("vars", {}).items()}
      try:  # (and its run vars: the job script's #SBATCH lines may use them)
        tvars.update({k: text_of(x) for k, x in merge_run(run_layers(cfg, s.code, t, v, []))["vars"].items()})
      except ValueError:
        pass
      for p in points:
        problem, inst, res, commit = p["problem"], None, {}, None
        if not problem:
          try:
            commit, problem = commit_of(p)
          except ValueError as e:
            problem = str(e)
        if not problem:
          try:
            inst = s.instance(v, p["values"], commit)
            cfg.check_cell(s.code, t, inst)
            res = self.run_resources(s, t, p["values"], tvars)
            if res.get("ntasks_from") is None and (t, inst) not in launches:
              launches[(t, inst)] = self.ntasks_user(s, t, inst)
            if res.get("ntasks_from") is None and launches[(t, inst)]:
              problem = (f"{launches[(t, inst)]} needs the number of tasks, and nothing gives it: set *tasks per run* "
                         f"(e.g. {{{(s.scaling or {}).get('over') or 'nodes'}}}), "
                         f"or #SBATCH --ntasks (or --ntasks-per-node, or --gpus with --gpus-per-task)")
          except ValueError as e:
            problem = str(e)
        for rep in range(1, s.repeats + 1):
          out.append({"code": s.code, "variant": v, "target": t, "point": p, "rep": rep, "instance": inst, "problem": problem,
                      "res": res, "node_hours": s.node_hours(res) if res else None})
    return out

  @staticmethod
  def study_refs(s: Study) -> list[str]:
    """The branches, tags or commits of the code the study's points are of (a value used as the branch)."""
    if not any(u["as"] == "branch" for u in s.uses):
      return []
    out = []
    for p in s.points()[0]:
      try:
        ref = s.ref_of(p["values"])
      except ValueError:
        continue
      if ref and ref not in out:
        out.append(ref)
    return out

  def source_missing(self, s: Study, variant, commit) -> str | None:
    """Whether the scripts of the code the study runs (a value used as a script of the code: its path) are in the
    code's repository at the commit its builds use (pinned, else the clone's now); what is not, or None. Each look
    goes to s.source_checks: [{variant, file, ok, sha}]."""
    files = [u["file"] for u in s.uses if u["as"] == "script" and u.get("file")]
    if not files:
      return None
    sha = commit or self.snapshot(s.code, variant).get("sha")
    if not sha:
      return None  # (no snapshot: that problem is reported on its own)
    path, bad = Path(self.config().codes[s.code]["path"]).expanduser(), []
    for f in dict.fromkeys(files):
      try:
        git("cat-file", "-e", f"{sha}:{f}", cwd=path, timeout=30)
        ok = True
      except Exception:
        ok = False
        bad.append(f)
      s.source_checks.append({"variant": variant, "file": f, "ok": ok, "sha": sha[:12]})
    return f"{', '.join(bad)}: not in {s.code}'s repository at {sha[:10]} (a script of the code the study runs)" if bad else None

  def keep_recipes(self, s: Study):
    """The recipes of the study's instances into the database (by their hash: a build finds its own there)."""
    known = {r["hash"] for r in self.q("SELECT hash FROM recipes")} if s.recipes else set()
    for rid, rec in s.recipes.items():
      if rid not in known:
        self.x("INSERT OR IGNORE INTO recipes (hash, data, created) VALUES (?, ?, ?)", (rid, json.dumps(rec), time.time()))

  def ntasks_user(self, s: Study, target, inst) -> str | None:
    """What of a run on target uses {ntasks} (its launch command, or the job script itself), as words; None."""
    s = s.for_target(target)
    try:
      layers = run_layers(self.config(), s.code, target, inst, [])
    except Exception:
      return None
    merged = merge_run(layers)
    launcher = s.launcher or merged["launcher"] or "slurm"
    srun = merged["srun"] if merged["srun"] is not None else ("srun" if launcher == "slurm" else "")
    uses = lambda text: any(m[4] == "ntasks" or (m[2] and "ntasks" in (n for n, _ in EXPR_NAME.findall(m[2])))  # noqa: E731
                            for m in ANY_PH.finditer(text or ""))  # ({ntasks}, {ntasks / 4})
    script = s.script_text if isinstance(getattr(s, "script_text", None), str) else ""
    if uses(srun) and re.search(r"(?<!\$)\{(launcher|srun)\}", script):
      return f"the launch command on {target} ({srun})"
    if uses(merged["rank_wrapper"]) and re.search(r"(?<!\$)\{(launcher|srun)\}", script):
      return f"the rank wrapper on {target}"
    if uses(script):
      return "the job script ({ntasks})"
    return None

  @staticmethod
  def run_resources(s: Study, target, values, tvars) -> dict:
    """{nodes, ntasks, time} of a point's job script (its #SBATCH lines; placeholders not known yet stay)."""
    s = s.for_target(target)
    vals = {**tvars, **values, "study": s.name, "target": target}
    res = s.script_of(vals, lenient=True)["res"]
    if s.tasks and not (res.get("ntasks_from") or "").startswith("tasks"):  # (tasks per run that does not work out: why)
      s.tasks_of({"nodes": res["nodes"], **vals})
    return res

  def shared_dir(self, s: Study, study_dir, target, inst, slug, build=None) -> str:
    """{shared_dir}: the directory on the machine that runs of the study share ([shared]: by scope, the repeats of a
    point, the points of a target, the study's runs there; per_build: a new one for each build). build: the run's
    build (None: the last done build of its instance, for the page; none yet: bNEW)."""
    sh = s.shared
    if sh["per_build"] and build is None:
      b = self.q("SELECT id FROM builds WHERE code=? AND machine=? AND variant=? AND state='done' ORDER BY id DESC LIMIT 1",
                 (s.code, target, inst or ""))
      build = b[0]["id"] if b else "NEW"
    bpart = [f"b{build}"] if sh["per_build"] else []
    parts = {"point": [run_dir_name(target), *bpart, slug], "target": [run_dir_name(target), *bpart],
             "study": bpart}[sh["scope"]]
    return "/".join([f"{study_dir}/shared", *parts])

  def resolve_run(self, s: Study, run: dict, root: str, snap: dict | None, explain=False) -> dict:
    """How a run runs: {run_dir, run_env, launch, sbatch (options of its array), requires_run_env, launcher,
    files {name: text} (with the job script), script, dropped, values, groups}. snap: the snapshot's paths (None: the
    build's own, for the plan)."""
    cfg = self.config()
    s = view_of(s, run)  # (a study of several codes: as the run's code sees it; several builds: as their group does)
    t, inst, p = run["target"], run["instance"], run["point"]
    pairs = split_multi(inst)  # (a run of several builds, a run group: [(code, its instance)])
    slots = build_slots(pairs, getattr(s, "several", ())) if pairs else []  # ([(slot, code, instance)]: the code, or CODE:VARIANT of a code with several there)
    insts, code_at = {sl: i for sl, _, i in slots}, {sl: c for sl, c, _ in slots}
    c0, i0 = (slots[0][1], slots[0][2]) if slots else (s.code, inst)
    sl0 = slots[0][0] if slots else c0
    r = self.render(c0, t, i0, root)
    renders = {sl: r if sl == sl0 else self.render(code_at[sl], t, i, root) for sl, i in insts.items()} if insts else {c0: r}
    many = {sl for sl in insts if sl != code_at[sl]}  # (the builds of a code with several there: its # shipyard: for CODE block)
    v = r["values"]
    study_dir = f"{root}/studies/{s.name}"
    run_dir = f"{study_dir}/{s.remote}runs/{run_dir_name(t)}/{p['slug']}/r{run['rep']}"
    values = {k: x for k, x in v.items() if k not in ("jobs",)}
    if insts:  # (a build of each code: {CODE.prefix}, {CODE.build}, {CODE.src}, not one {prefix}; several of a code: each point's)
      for k in ("prefix", "build", "src"):
        values.pop(k, None)
      for sl, rc in renders.items():  # (several builds of a code: {CODE:VARIANT.prefix} …, each by name)
        values.update({f"{sl}.{k}": rc["values"][k] for k in ("prefix", "build", "src", "variant")})
    if snap:  # (what the job runs: the snapshot, {CODE:VARIANT.prefix} of a build of a code with several there too)
      values.update({k: x for k, x in snap.items() if not k.startswith("_")})
    values["env_name"] = values.get("env", "")  # ({env} of the job script: its environment, env_block)
    shared_dir = self.shared_dir(s, study_dir, t, split_multi(run["group_inst"])[0][1] if run.get("group_inst") and split_multi(run["group_inst"]) else i0,
                                 p["slug"], run.get("shared_build") or run.get("build"))
    run_vals = {"study": s.name, "study_dir": study_dir, "target": t, "repeat": str(run["rep"]), "point": p["slug"],
                "run_dir": run_dir, "point_dir": run_dir, "shared_dir": shared_dir, "instance": inst}
    values.update(run_vals)
    layers = run_layers(cfg, c0, t, i0, r["order"])
    merged = merge_run(layers)
    merged_of = {sl: merged if sl == sl0 else merge_run(run_layers(cfg, code_at[sl], t, insts[sl], renders[sl]["order"])) for sl in renders}
    launcher = s.launcher or merged["launcher"] or "slurm"
    srun = merged["srun"] if merged["srun"] is not None else ("srun" if launcher == "slurm" else "")
    values["launcher"] = ""  # (filled with the job script: {nodes}, {ntasks} of its #SBATCH lines, e.g. mpirun -n {ntasks})
    # run vars ([... .run] vars of the machine, environment, codes): over a build var of the name, not over shipyard's own
    rv = {k: text_of(x) for k, x in merged["vars"].items()}
    own = (set(values) - set(r["var_src"])) | {"nodes", "ntasks", "args", "profile"}
    for k in rv:
      if k in own:
        raise ValueError(f"{merged['vars_src'][k]}.vars: {k} is the name of one of shipyard's placeholders ({{{k}}}): rename it")
    for _ in range(5):  # (they may use the build's placeholders, the run's, and each other)
      rv = {k: PLACEHOLDER.sub(lambda m: str({**values, **rv}.get(m[1], m[0])), v) for k, v in rv.items()}
    values.update(rv)
    for k in p["values"]:
      if k in values and k not in ("code", "variant"):  # (the code and variant as values: the build's anyway)
        raise ValueError(f"the value {k} has the name of one of shipyard's placeholders ({{{k}}}): rename it")
    values.update({k: value_text(x) for k, x in p["values"].items()})
    for k in rv:  # (and the point's values)
      values[k] = PLACEHOLDER.sub(lambda m: values[m[1]] if m[1] in p["values"] else m[0], values[k])
    launch = [srun, merged["rank_wrapper"]]
    subs = [{**x["values"], "point_dir": f"{run_dir}/{x['slug']}"} for x in p.get("subs") or []] or None  # (a run of several points: each its own directory)
    if subs and many:  # (several builds of a code: each point its build's {CODE.prefix} …, {CODE.env}: its block's)
      def own(x):
        sl = f"{x.get('code') or s.code}:{x.get('variant')}"  # (one code: no value code)
        if sl not in many:
          return x
        c, rv = code_at[sl], renders[sl]["values"]
        y = {**x, **{f"{c}.{k}": rv[k] for k in ("prefix", "build", "src", "variant")}, f"{c}.env": env_token(sl)}
        y.update({f"{c}.{k}": (snap or {})[f"{sl}.{k}"] for k in ("prefix", "build") if f"{sl}.{k}" in (snap or {})})
        return y
      subs = [own(x) for x in subs]
    tree = [] if explain else None  # (the page: the job script's blocks with their copies)
    sc = s.script_of(values, late={"launcher": launch}, subs=subs, tree=tree)
    values = sc["values"]
    fill = lambda text, where: s.fill(text, values, where)  # noqa: E731
    env_of = {c: [fill(line, "run env") for line in m["env"]] + sc["runtime"]["env"]
              for c, m in merged_of.items()}
    run_env = list(dict.fromkeys(x for e in env_of.values() for x in e))
    sbatch = merge_options([fill(o, "sbatch") for m in merged_of.values() for o in m["sbatch"]] + sc["sbatch"])
    files = {}
    for x in s.files:
      try:
        text = (s.dir / x["source"]).read_text()
      except OSError as e:
        raise ValueError(f"file {x['name']}: {e}") from None
      vary = s.one_run_dep | ({"point_dir"} if subs else set())
      if x["fill"] and ph_names(text) & vary:
        raise ValueError(f"file {x['name']}: it uses {', '.join('{' + n + '}' for n in sorted(ph_names(text) & vary))}, which "
                         "vary within a run (in one run): write what each value needs in the job script, inside its # shipyard: for block")
      files[x["name"]] = fill(text, f"file {x['name']}") if x["fill"] else text
    for name, lines in sc["runtime"]["lines"].items():  # (values used as lines of a file: replaced, or added at its end)
      files[name] = set_lines(files.get(name, ""), lines)
    req_of = {c: m["requires_run_env"] + [v for v in s.data.get("run", {}).get("requires_run_env", []) if v not in m["requires_run_env"]]
              for c, m in merged_of.items()}
    req = list(dict.fromkeys(x for q in req_of.values() for x in q))
    if insts:  # ({CODE.env}: each build's env.sh and run settings)
      blocks = {sl: env_block((snap or {}).get(f"_env_sh:{sl}") or f"{root}/snapshots/b…/env.sh", env_of[sl], req_of[sl], code=sl)
                for sl in insts}
      sc["text"] = put_env(sc["text"], {env_token(sl): b for sl, b in blocks.items()})
      block = blocks[sl0]
      for sl in many:  # (several builds of a code: {CODE.env} as the page shows it, the first's; {CODE:VARIANT.env} each)
        blocks.setdefault(code_at[sl], blocks[sl])
    else:
      env_sh = (snap or {}).get("_env_sh") or f"{root}/snapshots/b…/env.sh"  # (the plan: the snapshot not made yet)
      block = env_block(env_sh, run_env, req)
      blocks = None
      sc["text"] = put_env(sc["text"], block)
    sc["text"] = add_capture(sc["text"], script_header_end)  # (shipyard_capture: its function, if the script uses it)
    files[RUN_SCRIPT] = sc["text"]
    groups = {"run": list(run_vals), "launch": [*(list(dict.fromkeys([*(f"{c}.env" for c in code_at.values()), *(f"{sl}.env" for sl in many)])) if insts else ["env"]),
                                                "launcher", "nodes", "ntasks", "args"],
              "point": list(p["values"]),
              "build": [k for k in r["values"] if k not in ("jobs", "study_cmake_args", "study_make_args") and k not in r["machine_keys"]
                        and k not in r["var_src"] and (not insts or k not in ("prefix", "build", "src"))]
                       + [f"{c}.{k}" for c in dict.fromkeys(code_at.values()) for k in ("prefix", "build", "src", "variant")]
                       + [f"{sl}.{k}" for sl in many for k in ("prefix", "build", "src", "variant")],
              "machine": [k if k != "env" else "env_name" for k in r["machine_keys"] if k in r["values"] and k != "jobs" and k not in r["var_src"]],
              "vars": {k: r["var_src"][k] for k in r["var_src"] if k not in rv},
              "runvars": {k: run_layer_name(merged["vars_src"][k]) for k in rv},
              "computed": [k for k in s.computed if k in values]}
    shared_used = any(shared_dir in x for x in [sc["text"], *files.values(), *run_env])  # (only then made, and exported)
    out = {"run_dir": run_dir, "point_dirs": [x["point_dir"] for x in subs or []], "shared_dir": shared_dir, "shared_used": shared_used, "point_computed": sc.get("points"),
           "run_env": run_env, "launch": f"bash {RUN_SCRIPT}", "sbatch": sbatch, "launcher": launcher,
           "parallel": merged["parallel"] or 1,
           "requires_run_env": req, "files": files, "env_sh": "\n".join(rc["env_sh"] for rc in renders.values()), "script": sc["text"],
           "dropped": sc["dropped"], "values": values, "groups": groups, "res": sc["res"], "render": r}
    if explain:
      per_copy = {code_at[sl] for sl in many}  # ({CODE.env} of a code with several builds here: each block copy's, not one)
      envs = {f"{k}.env": "\n".join(x) for k, x in (blocks or {}).items() if k not in per_copy}  # ({CODE.env}, {CODE:VARIANT.env}: placeholders of the script)
      out["explain"] = self.explain_job(s, run, layers, merged, sc, {**values, **envs}, run_vals, r, launcher, sbatch, fill, snap)
      ex = out["explain"]
      for tok in ex["script"]:
        if tok.get("ph") == "env" and not blocks:
          tok["value"] = "\n".join(block)
        elif blocks and str(tok.get("ph") or "").endswith(".env") and tok["ph"][:-4] in blocks and tok["ph"][:-4] not in per_copy:
          tok["value"] = "\n".join(blocks[tok["ph"][:-4]])
      if tree:  # (values in one run, several builds: the script as written, then each block with its copies, their own values)
        env_of_tok = {env_token(sl): "\n".join(b) for sl, b in (blocks or {}).items() if sl in insts}

        def put(items):
          for x in items:
            if "block" in x:
              for cp in x["block"]["copies"]:
                put(cp["items"])
            elif isinstance(x.get("value"), str) and "\x00shipyard-env" in x["value"]:
              x["value"] = env_of_tok.get(x["value"].strip(), "\n".join(block) if x["value"].strip() == ENV_TOKEN else x["value"])
        put(tree)
        lines = s.script_text.splitlines(keepends=True)
        ex["script_tree"] = ph_tokens(drop_skipped("".join(lines[:script_header_end(lines)])), values) + tree
      for c, b in (blocks or {None: block}).items():
        ex["placeholders"][f"{c}.env" if c else "env"] = {
          "value": "\n".join(b), "layer": None, "used": True,
          "source": f"the environment of {'the run' if not c else c}: the build's env.sh (when submitted: of its snapshot), then the run env "
                    "(machine, environment, codes, study) and the check of requires_run_env"}
      ex["placeholders"]["env_name"] = {"value": values["env_name"], "layer": None, "used": "{env_name}" in s.script_text,
                                        "source": "the environment of the machine (MACHINE%ENV: ENV)"}
      ex["env_block"] = block
      # each build's env.sh (what its environment sources; the page can show it): by the name of its environment, env or SLOT
      ex["env_files"] = {sl: rc["env_sh"] for sl, rc in renders.items()} if insts else {"env": r["env_sh"]}
    values["env"] = "\n".join(block)  # (as the page shows it; the files were filled with the environment's name)
    for c, b in (blocks or {}).items():
      values[f"{c}.env"] = "\n".join(b)
    if blocks:
      values.pop("env")
    if subs:  # ({point_dir} outside a block: each point's)
      values["point_dir"] = " ".join(x["point_dir"] for x in subs)
    for k in sorted(s.one_run) if subs else []:  # (a value in one run: as outside a block, all of them)
      values[k] = " ".join(dict.fromkeys(value_text(x[k]) for x in subs if k in x))
      groups["point"].append(k)
    for k in s.computed if subs else []:  # (and a computed value of them)
      if k not in values and any(k in x for x in sc["points"] or []):
        values[k] = " ".join(dict.fromkeys(value_text(x[k]) for x in sc["points"] if k in x))
        groups["computed"].append(k)
    return out

  def explain_job(self, s: Study, run, layers, merged, sc, values, run_vals, r, launcher, sbatch, fill, snap) -> dict:
    """How a run's job script comes about (the page's Preview: like a build's Commands): {layers [{n, name, table,
    why, ref, decides}], own [{text, why}] (the options shipyard sets), sbatch [{name, text, tokens, layer, why, events}]
    (the options as the job gets them, each with what set it and what it replaced), dropped, env [{tokens, text, layer,
    why}], requires, launch {srun, rank_wrapper}, script (the run's job.sh: tokens), placeholders {name: {value, source,
    layer, used}}}. The layers: the run settings of the configuration (machine, environment, the codes it needs, the
    code), the job script, the study's own on the machine, then where the other placeholders come from."""
    cfg = self.config()
    t, p = run["target"], run["point"]
    tt = cfg.targets[t]
    mach, env = tt["_machine"], tt["_env"]
    L = []

    def layer(name, table, why, ref=None):
      L.append({"n": len(L), "name": name, "table": table, "why": why, "ref": ref, "decides": []})
      return len(L) - 1
    cl = []  # (the configuration's layers: their index, or None for an environment the target does not have)
    for where, _ in layers:
      if where.startswith("machines.") and ".envs." in where:
        cl.append(layer(f"environment {t}", where, "the environment its build is in", ["machine", mach]) if env else None)
      elif where.startswith("machines."):
        cl.append(layer(f"machine {mach}", where, "the machine the run is on", ["machine", mach]))
      else:
        c = where.split(".")[1]
        cl.append(layer(f"code {c}", where, "the code the study runs" if c == s.code else "a code its build needs: its run settings come along",
                        ["code", c]))
    sd = s.data.get("script")
    script_name = s.script_file or str((sd.get(s.code) if isinstance(sd, dict) else sd) or "") or "the job script"
    js = layer(f"job script {script_name}" if s.data.get("script") or s.script_file else "the job script", f"{s.name}/{script_name}",
               "the study's job script" + (f" for {s.job_label(s.job)}" if s.jobs else "") + ": its #SBATCH lines (and tasks per run), the script of each run",
               ["study", "script"])
    pl = layer(f"this point ({p['slug']})", f"{s.name}: values", "the study's values at this point (What varies, and the values worked out of them)",
               ["study", "values"])
    rl = layer(f"this run (repeat {run['rep']})", "", "the run itself: its own directory, its repeat")
    bl = layer(f"the build {s.code}:{run['instance']}", "", "what the run runs: the directories and vars of its build"
               + ("" if snap else " (when it is submitted: a snapshot of the build, a copy of its install)"), ["build"])

    # the sbatch options: each from where it is set, a later one with the same name replacing it
    ev = {}

    def key(o):
      n = o.split("=", 1)[0].strip()
      return SHORT_OPTIONS.get(n, n)

    def opt(tpl, text, n, why=None):
      k, prev = key(text), ev.get(key(text))
      act = "set" if not prev else "same" if prev[-1]["text"] == text else "change"
      ev.setdefault(k, []).append({"layer": n, "text": text, "tokens": ph_tokens(tpl, values) if tpl else [{"t": text}],
                                    "action": act, "why": why})
    for (where, tbl), n in zip(layers, cl):
      for o in run_table(tbl, where).get("sbatch", []):
        opt(o, fill(o, "sbatch"), n)
    lines = s.script_text.splitlines(keepends=True)
    tpls, _ = sbatch_options("".join(lines[:script_header_end(lines)]))
    own_js = [o for o in sc["sbatch"] if o not in sc["added"]]
    for i, o in enumerate(own_js):
      opt(tpls[i] if len(tpls) == len(own_js) else None, o, js)
    for o in sc["added"]:
      opt(None, o, js, f"of tasks per run ({s.tasks})")
    opts = []
    for o in sbatch:
      e = ev[key(o)][-1]
      opts.append({"name": key(o), "text": o, "tokens": e["tokens"], "layer": e["layer"], "why": e["why"], "events": ev[key(o)]})
      if e["layer"] is not None:
        L[e["layer"]]["decides"].append(key(o))

    # the run environment: the configuration's lines (each once), the study's on the machine, the values used as env
    env_lines, seen = [], set()
    for (where, tbl), n in zip(layers, cl):
      for line in as_lines(run_table(tbl, where).get("env")):
        if line not in seen:
          seen.add(line)
          env_lines.append({"tokens": ph_tokens(line, values), "text": fill(line, "run env"), "layer": n})
    for line, v in zip(sc["runtime"]["env"], sc["runtime"]["env_from"]):
      env_lines.append({"tokens": [{"t": line}], "text": line, "layer": js if v == "profile" else pl,
                        "why": "the profiler's setup (Profile)" if v == "profile" else f"the value {v}, used as an environment variable"})
    for e in env_lines:
      if e["layer"] is not None:
        L[e["layer"]]["decides"].append("run env")

    # {launcher}: the launch command and the rank wrapper
    srun_l = next((n for (where, tbl), n in reversed(list(zip(layers, cl))) if "srun" in run_table(tbl, where)), None)
    rw_l = next((n for (where, tbl), n in reversed(list(zip(layers, cl))) if "rank_wrapper" in run_table(tbl, where)), None)
    for n, what in ((srun_l, "launch"), (rw_l, "rank_wrapper")):
      if n is not None:
        L[n]["decides"].append(what)
    launch_src = (f"the launch command of {L[srun_l]['name']} ({L[srun_l]['table']}" + (".launch)" if srun_l in cl else ": launch)")
                  if srun_l is not None else ("srun: the default with Slurm" if launcher == "slurm" else "empty: no scheduler (none is configured)"))
    if rw_l is not None:
      launch_src += f", then the rank wrapper of {L[rw_l]['name']} ({L[rw_l]['table']}.rank_wrapper)"

    # the placeholders: their values and where they come from
    res = sc["res"]
    run_desc = {"study": "the study's name", "study_dir": "the study's directory on the machine", "target": "the machine (and environment) of the run",
                "repeat": "the repeat of the point (1, 2 …)", "point": "the point's name (its directory)",
                "run_dir": "the run's own directory: it runs there, its files are there",
                "point_dir": "the point's own directory: in a run of several points (values in one run, a run group) a directory of each in the run's, named after the point "
                             "(inside a # shipyard: for block that point's; outside all of them), else the run's own; made before the job script runs. "
                             "{point_dir}/out.txt as an output file is each point's",
                "shared_dir": "a directory runs share (a tune cache …): [shared] scope, by default the repeats of the point on this machine, a new one per build; made by the job, never emptied by shipyard, not copied back",
                "instance": "the build the study runs (its variant, commit, parameters)"}
    scaling = (s.scaling or {}).get("over")
    used = set()
    for e in [*(x for o in opts for x in o["tokens"]), *(x for e in env_lines for x in e["tokens"])]:
      if "ph" in e:
        used.update(e.get("names") or [e["ph"]])  # (an expression: each value in it)
    script = ph_tokens(drop_skipped(s.script_text), values)
    used |= {n for e in script if "ph" in e for n in e.get("names") or [e["ph"]]}
    for k in reversed(list(s.computed)):  # (a computed value used: the values it is worked out of too)
      if k in used:
        used |= set(calc_names(s.computed[k]))
    ph = {}
    for k, v in values.items():
      if k in run_vals:
        src, n = run_desc.get(k, "the run"), rl
      elif k in p["values"]:
        n = pl
        src = ("varies (What varies)" if k in s.axes else "varies, paired with others (What varies)" if k in s.zip
               else "the scaling: worked out of the problem size" if scaling and k in (scaling, f"{scaling}_grid", "size", "local_size")
               else "a value of the study, worked out for this point")
      elif k in s.computed:
        src, n = f"computed (What varies): {k} = {s.computed[k]}", pl
      elif k == "nodes":
        src, n = "--nodes of the job script's #SBATCH lines (1 without)", js
      elif k == "ntasks":
        src, n = (f"the job script: {res['ntasks_from']}" if res.get("ntasks_from") else "a guess: nothing gives the number of tasks (tasks per run, or --ntasks …)"), js
      elif k == "launcher":
        src, n = launch_src, srun_l if srun_l is not None else rw_l
      elif k == "args":
        src, n = "the values used as flags (Values: used as a flag)", pl
      elif k == "profile":
        src, n = "the profiler's command (Profile), in the repeats it profiles" + ("" if v else ": not this one"), js
      elif k in merged["vars"]:
        w = merged["vars_src"][k]
        src, n = f"a run var of {run_layer_name(w)} ({w}.vars)", next((c for (wh, _), c in zip(layers, cl) if wh == w), None)
      elif k in r["var_src"]:
        src, n = f"a build var of {r['var_src'][k]}", bl
      elif k in r["values"]:
        src, n = BUILTIN.get(k) or ("of a code it needs" if "." in k else "a var of its build (vars of the machine, environment or code)"), bl
        if not snap and k in ("prefix", "build"):
          src += " (when submitted: in its snapshot)"
      else:
        src, n = "shipyard", None
      ph[k] = {"value": value_text(v), "source": src, "layer": n, "used": k in used}
    for k in sorted(used):
      if k in ph and ph[k]["layer"] is not None and k not in L[ph[k]["layer"]]["decides"]:
        L[ph[k]["layer"]]["decides"].append("{" + k + "}")
    for x in L:
      x["decides"] = list(dict.fromkeys(x["decides"]))
    req = merged["requires_run_env"] + [v for v in s.data.get("run", {}).get("requires_run_env", []) if v not in merged["requires_run_env"]]
    return {"layers": L, "sbatch": opts, "dropped": sc["dropped"], "env": env_lines, "requires": req, "script": script,
            "launch_source": launch_src, "placeholders": ph, "launcher": launcher}

  def run_outdated(self, s: Study, row, inst, cell, fps, detail: list | None = None) -> list[str]:
    """Why a run (row) is not as it would be submitted now (none: it is; one without a fingerprint: it never got as far):
    the build it runs (inst: its instance now, of the run's points), built anew since (another build of its instance,
    other than it: its environment's fingerprint differs), its job script and files, run environment, sbatch options.
    A build not up to date (e.g. its clone moved on) is the build's: its runs are outdated once it is built anew;
    a study that pins its commits and was pinned anew since: at once (the commit it ran is not the study's).
    cell: unused (kept for callers). fps: {(target, slug, rep): the fingerprint now} (worked out once). detail: a
    list to get, of each reason, what changed (outdated_detail: {why, kind, …})."""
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
      then = list(json.loads(row["builds"] or "{}").values()) or ([row["build"]] if row["build"] else [])
      now = [self.built(c, row["target"], i) for c, i in pairs]
      if then and now and all(now) and sorted(b["id"] for b in now) != sorted(then):
        rows = lambda ids: self.q(f"SELECT * FROM builds WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids)  # noqa: E731
        old, new = rows(then), rows([b["id"] for b in now])
        changes = []  # (each build it ran and the one of its code and variant now, when their environments differ: as
        for a in old:  # fingerprint_diff has it, not the host (login nodes differ) nor a path list's entry twice)
          b = next((x for x in new if (x["code"], x["variant"]) == (a["code"], a["variant"])), None) or \
            next((x for x in new if x["code"] == a["code"] and split_instance(x["variant"])[0] == split_instance(a["variant"])[0]), None)
          diff = fingerprint_diff(a["fingerprint"] or "", b["fingerprint"] or "") if b and a["fingerprint"] and b["fingerprint"] else None
          if b is None or diff != []:
            changes.append((a, b, diff))
        if changes:
          why.append(f"built anew since: build {', '.join(str(b['id']) for b in now)} (it ran build {', '.join(str(x) for x in then)})")
          if detail is not None:
            brief = lambda b: b and {k: b[k] for k in ("id", "code", "variant", "finished", "sha", "subject")}  # noqa: E731
            detail.append({"why": why[-1], "kind": "build", "builds": [{"then": brief(a), "now": brief(b), "diff": d} for a, b, d in changes]})
      if then and s.commit == "pin" and not why:  # (its build of another commit than the study's pin now: pinned anew since)
        pins = self.pins((s.base or s).name)
        shas = {x["code"]: x["sha"] for x in self.q(f"SELECT code, sha FROM builds WHERE id IN ({','.join('?' * len(then))})", then)}
        for c, i in pairs:
          want, had = pins.get(f"{c}:{split_instance(i)[0]}"), shas.get(c)
          if want and had and want != had:
            why.append(f"pinned anew since: {c} at {want[:12]} (it ran {had[:12]})")
            if detail is not None:
              detail.append({"why": why[-1], "kind": "pin", "code": c, "then": self.commit_brief(c, had), "now": self.commit_brief(c, want),
                             "between": self.commits_between(c, had, want)})
    k = (row["target"], row["slug"], row["rep"])
    cache = getattr(self, "_fp_now", {})  # (until the configuration or the study changes)
    cfg = self.config()  # (the run itself too: a trial run of the same slug and repeat (trial_states, as the study is now) has other points)
    ck = (s.key, row["study"], k, run_env.get("ran_rep"), row["point"], row["points"], inst, id(cfg), cfg.mtime, s.mtime, tuple(t for _, t in getattr(s, "read_mtimes", [])))
    if k not in fps and ck in cache and detail is None:
      fps[k] = cache[ck]
    rr = root = None
    if k not in fps or detail is not None:
      try:
        m = self.machine(row["target"])
        root = self.root(m, resolve=False) or m.root_expr
        run = {"target": row["target"], "instance": inst, "rep": run_env.get("ran_rep", row["rep"]), "res": {},
               "point": {"slug": row["slug"], "values": json.loads(row["point"] or "{}"), "subs": json.loads(row["points"] or "null")}}
        rr = self.resolve_run(s, run, root, None)
        fps[k] = run_fp(rr, root)
      except Exception:
        fps[k] = None
      if len(cache) > 20000:
        cache.clear()
      cache[ck] = fps[k]
      self._fp_now = cache
    if fps[k]:
      changed = [part for part in FP_PARTS if fp.get(part) != fps[k][part]]
      why += [f"{FP_PARTS[part]} changed" for part in changed]
      if detail is not None and changed and rr:
        detail += self.fp_changes(s, row, run_env, run_texts(rr, root), root, changed, pairs)
    return why

  def fp_changes(self, s: Study, row, run_env, now: dict, root, parts, pairs) -> list[dict]:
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
          then = {k: self.blob_get(h) for k, h in src["files"].items()}
          e["as"], e["files"] = "recorded", []
          for name in dict.fromkeys([*then, *now["files"]]):
            a, b = then.get(name), now["files"].get(name)
            if a != b:
              e["files"].append({"name": name, "status": "added" if a is None else "removed" if b is None else "changed",
                                 "diff": udiff((a or "").splitlines(), (b or "").splitlines())})
        elif (there := self.run_files_there(row, list(now["files"]))) is not None:  # (from before shipyard kept them: as written there)
          e["as"], e["files"] = "there", []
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
    (none: not there)}; None: its directory is not there (or another run's: a kept trial's), or the machine not
    reachable."""
    if KEPT in row["study"] or not row["run_dir"] or not names:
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
    submitted, settings: the study's version it was made from (history_ref)}, items}."""
    row = self.one("SELECT * FROM runs WHERE id=?", (int(run_id),))
    s = self.study(row["study"])
    runs, _ = self.runs_of(s)
    inst, gone, e = None, None, None
    if s.trial:
      run = next((r for r in runs if r["target"] == row["target"] and r["point"]["key"] == row["pkey"]), None) or \
        next((r for r in runs if r["target"] == row["target"] and r["point"]["slug"] == row["slug"]), None)
      if run:
        inst = self.narrow_run(s, run, json.loads(row["points"] or "null"))[0]
      else:
        gone = self.gone_why(s, row, runs)
    else:
      entries, _ = self.real_plan(s, runs, [row], None)
      e = next((x for x in entries if x["row"] is not None), None)
      if e:
        inst = e["instance"] or e["group_inst"]
      else:
        gone = self.gone_why(s, row, runs)
    items = []
    if gone:
      items.append({"why": f"no longer in the study: {gone}", "kind": "gone"})
    elif row["state"] not in ("waiting", "submitting"):
      self.run_outdated(s, row, inst, None, {}, detail=items)
      if e and e.get("subs_gone"):  # (a run of several points: of them, those the study no longer has)
        items.append({"why": f"of its points, no longer the study's: {', '.join(e['subs_gone'])}", "kind": "gone"})
    return {"run": {"id": row["id"], "target": row["target"], "slug": row["slug"], "rep": row["rep"], "state": row["state"],
                    "submitted": row["submitted"], "variant": row["variant"], "settings": self.history_ref(row.get("settings"))},
            "items": items}

  @staticmethod
  def narrow_run(s: Study, run, subs) -> tuple[str | None, str | None]:
    """The instance of a run of a run group (runs_of_group) with only these of its points (subs: a run that adds
    some of its points, e.g. a code's): the builds of those points, and the problem if the job script needs one of
    the others outside its # shipyard: for block. (instance, problem); a run of one build: its instance."""
    if not run.get("insts") or subs is None:
      return run["instance"], None
    base = s.base or s
    have = {base.build_of(x["values"]) for x in subs}
    mine = [(c, i) for c, i in run["insts"] if (c, split_instance(i)[0]) in have] or run["insts"]
    left = [c for c in run.get("outside") or [] if c not in {x for x, _ in mine}]
    problem = (f"a run of {', '.join(dict.fromkeys(c for c, _ in mine))} only, but the job script uses the placeholders of "
               f"{', '.join(left)} outside a # shipyard: for {left[0]} block (put them in one)") if left else None
    return multi_inst(mine) + ("|" if len(mine) == 1 else ""), problem

  COUNTED = (*UNDER_WAY, "completed")  # (a run that counts for its point: under way, or completed and current)

  def real_plan(self, s: Study, runs: list, rows: list, mode="fill", pick=None, fps=None, batch=None) -> tuple[list, list]:
    """A study's real runs, kept as they ran (a run again: the next repeat of its point), and those that would go
    in: (entries, gone). entries: of each run of the plan (runs_of), a run per row of runs it has (row: it; rep, warm,
    outdated: why it is not as it would run now; subs_gone: its points the study no longer has) and the new ones
    (row None) mode asks for: fill (Run): each point (of a run of several: each of its points) up to the study's
    repeats but its warm-up ones of current runs (under way, or completed and not outdated; warm-up runs do not
    count), a batch with the points short of them, the study's warm-up runs first; again: a batch of every point
    (batch: {runs: those that count, warmup}, default the study's); None: none. pick: {(target, slug, rep)}: those
    runs again (each one run, of its points the study has; a warm-up run again one too). gone: the
    rows of runs the study no longer has (a point, machine or run group)."""
    fps = {} if fps is None else fps
    slots, by, gone, out = {}, defaultdict(list), [], []
    for run in runs:
      slots.setdefault((run["target"], run["point"]["key"]), run)
    for r in rows:
      (by[(r["target"], r["pkey"])] if (r["target"], r["pkey"]) in slots else gone).append(r)
    target = s.repeats - s.warmup  # (the runs of a point that count: its repeats but the warm-up ones)
    warmup = int((batch or {}).get("warmup", s.warmup) or 0)
    reps = int((batch or {}).get("runs") or target)
    for k, run in slots.items():
      p, planned = run["point"], run["point"].get("subs")
      have, start = sorted(by.get(k, []), key=lambda r: r["rep"]), len(out)

      def entry(rep, subs, warm, row=None):
        inst, problem = self.narrow_run(s, run, subs) if planned is not None else (run["instance"], None)
        return dict(run, rep=rep, warm=warm, row=row, instance=None if run["problem"] or problem else inst, group_inst=run["instance"],
                    problem=run["problem"] or problem, point=dict(p, subs=subs) if planned is not None else p)
      counts, mine = defaultdict(int), {}
      for r in have:
        subs = None
        if planned is not None:  # (its points: those of the plan; one the study no longer has as it ran)
          now = {x["slug"]: x for x in planned}
          subs = [now.get(x["slug"]) or {"values": x["values"], "slug": x["slug"], "key": None} for x in json.loads(r["points"] or "null") or []]
        e = entry(r["rep"], subs, is_warm(r), r)
        e["outdated"] = [] if r["state"] in ("waiting", "submitting") else self.run_outdated(s, r, e["instance"] or run["instance"], None, fps)
        e["subs_gone"] = [x["slug"] for x in subs or [] if x["key"] is None]
        if not e["warm"] and (r["state"] in UNDER_WAY or r["state"] == "completed" and not e["outdated"]):
          for x in subs if subs is not None else [{"slug": "", "key": ""}]:
            if x["key"] is not None:
              counts[x["slug"]] += 1
        mine[r["rep"]] = subs
        out.append(e)
      nxt = max([r["rep"] for r in have], default=0) + 1
      for r in have:  # (a run again: one, of its points the study has)
        if pick and (r["target"], r["slug"], r["rep"]) in pick:
          subs = [x for x in mine[r["rep"]] if x["key"] is not None] if planned is not None else None
          if subs != []:
            out.append(entry(nxt, subs, is_warm(r)))
            nxt += 1
      slugs = [x["slug"] for x in planned] if planned is not None else [""]
      tally = {x: counts[x] for x in slugs}  # (of each point: its runs that count now; a run of one point: "")
      for e in out[start:]:
        e["have"] = tally
      if mode == "fill":
        need = {x: max(0, target - counts[x]) for x in slugs}
      elif mode == "again":
        need = dict.fromkeys(slugs, reps)
      else:
        continue
      top = max(need.values(), default=0)
      for i in range(warmup + top if top else 0):  # (the batch: its warm-up runs, then the runs each point is short of)
        warm = i < warmup
        subs = [x for x in planned if need[x["slug"]] >= (1 if warm else i - warmup + 1)] if planned is not None else None
        out.append(dict(entry(nxt, subs, warm), have=tally))
        nxt += 1
    return out, gone

  def run_currency(self, s: Study) -> dict | None:
    """Which of the study's kept runs are current (as they would run now): {row id: {outdated: why not (gone: a point,
    machine or run group the study no longer has), subs: the slugs of its points the study has (a run of several)}};
    None: a trial (its runs are as they were tried: all of them)."""
    if s.trial:
      return None
    runs, _ = self.runs_of(s)
    rows = self.q("SELECT * FROM runs WHERE study=?", (s.key,))
    entries, gone = self.real_plan(s, runs, rows, None)
    out = {}
    for e in entries:
      if e["row"] is not None:
        subs = e["point"].get("subs")
        out[e["row"]["id"]] = {"outdated": e["outdated"], "subs": None if subs is None else {x["slug"] for x in subs if x["key"] is not None}}
    for r in gone:
      out[r["id"]] = {"outdated": [f"no longer in the study: {self.gone_why(s, r, runs)}"], "subs": None}
    return out

  def trial_states(self, s: Study, plan: list) -> dict:
    """Per target: how its trial runs went, as the study is now: {target: {state (ok, outdated, failed, no values,
    under way, none), text, runs}}. plan: the runs of the study (runs_of; or of its trial: the points tried)."""
    out, fps = {}, {}
    runs = {(r["target"], r["point"]["slug"]): r for r in plan}
    rows = self.q("SELECT * FROM runs WHERE study=? ORDER BY id", (s.name + TRIAL,))
    for t in dict.fromkeys(t for c in s.codes for ts in s.targets_of[c].values() for t in ts):
      rs = [r for r in rows if r["target"] == t]
      if not rs:
        out[t] = {"state": "none", "text": "not tried", "runs": 0}
        continue
      busy = [r for r in rs if r["state"] in UNDER_WAY]
      done = [r for r in rs if r["state"] == "completed"]
      bad = [r for r in rs if r["state"] in FAILED]
      cur, old = [], {}
      for r in done:
        run = runs.get((t, r["slug"]))
        inst = self.narrow_run(s, run, json.loads(r["points"] or "null"))[0] if run else None  # (a trial of some of its points: their builds)
        why = self.run_outdated(s, r, inst, None, fps)
        if why:
          old[r["id"]] = why
        else:
          cur.append(r)
      good = [r for r in cur if not s.extract or any(json.loads(x["metrics"] or "{}") and not json.loads(x["problems"] or "[]") for x in point_rows(r))]
      if good:
        e = {"state": "ok", "text": f"{len(good)} trial run{'s' if len(good) > 1 else ''} completed with the study as it is now"
                                    + (", its values found" if s.extract else " (no values to take yet: Post-process)")}
      elif cur:
        p = [q for x in point_rows(cur[-1]) for q in json.loads(x["problems"] or "[]")]
        e = {"state": "no values", "text": "completed as the study is now, but " + ("; ".join(p) if p else "no values taken")}
      elif old:
        e = {"state": "outdated", "text": "completed, but the study changed since: " + "; ".join(dict.fromkeys(w for ws in old.values() for w in ws))}
      elif busy:
        e = {"state": "under way", "text": f"{len(busy)} trial run{'s' if len(busy) > 1 else ''} under way"}
      else:
        e = {"state": "failed", "text": "failed: " + (bad[-1]["error"] or bad[-1]["state"])}
      if busy and e["state"] != "under way":
        e["text"] += f" ({len(busy)} more under way)"
      out[t] = {**e, "runs": len(rs)}
    return out

  @staticmethod
  def gone_why(s: Study, row, runs) -> str:
    """Why a run kept is not one of the study's now: its machine, its run group, a value (no longer varied, or not
    one of its values), its repeat."""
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
    def kd(k):  # (a point's key: its values as JSON, maybe more after them: a build's mark)
      try:
        v = json.JSONDecoder().raw_decode(str(k or "{}"))[0]
      except ValueError:
        return {}
      return v if isinstance(v, dict) else {}
    key, now = kd(row["pkey"]), [kd(r["point"]["key"]) for r in runs]
    names = set().union(*now) if now else set()
    for k, v in key.items():
      if k not in names:
        why.append(f"{k} is no longer one of what varies")
      elif not any(x.get(k) == v for x in now):
        why.append(f"{k} = {value_text(v)} is no longer one of its values")
    if not group:
      more = sorted(names - set(key) - {"code", "variant"})
      if more:
        why.append(f"the study now varies {', '.join(more)} too")
    if s.trial and row["rep"] > s.repeats:  # (a real run's repeat: the next of its point, as many as it ran)
      why.append(f"repeat {row['rep']}: the study has {s.repeats} now")
    return "; ".join(why) or "its point is not one of the study's now (what varies, or how its runs are made, changed)"

  def retake_stale(self, s: Study):
    """The values taken anew from the runs' files (write_results again), once, when those kept are under a name now in
    several units (NAME [UNIT] columns: taken before, one column of the first's unit; or study.toml changed by hand)."""
    split = split_names([*s.extract, *s.derive_cols])
    done = self.__dict__.setdefault("_retaken", set())
    sig = (s.key, json.dumps(split, sort_keys=True))
    if not split or sig in done:
      return
    rows = self.q(f"SELECT metrics, points FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))})", (s.key, *FINAL))
    keys = {k for r in rows for m in [json.loads(r["metrics"] or "{}"), *(x.get("metrics") or {} for x in json.loads(r["points"] or "[]"))] for k in m}
    done.add(sig)
    if keys & set(split):
      try:
        self.write_results(s, again=True)
      except Exception as e:
        log.warning(f"study {s.key}: results not rewritten: {e}")

  def study_plan(self, name, trial=False) -> dict:
    """What the study is, and what submitting it would do: its runs (with their state so far), the builds they need,
    node-hours per machine, problems. Submits nothing. trial: its trial runs (only those tried; points: every point)."""
    s = self.study(name, trial)
    name = s.name
    self.retake_stale(s)
    rows = {(r["target"], r["pkey"], r["rep"]): r for r in self.q("SELECT * FROM runs WHERE study=?", (s.key,))}
    if s.trial:  # (every repeat tried: also of a Try with more repeats than the last)
      s.repeats = max([s.repeats] + [k[2] for k in rows])
    plan, problems = self.runs_of(s)
    fps = {}
    if s.trial:  # (a run per repeat of each point: as tried)
      runs, gone_rows = [dict(r, warm=r["rep"] <= s.warmup, row=rows.get((r["target"], r["point"]["key"], r["rep"]))) for r in plan], None
    else:  # (the runs kept, and those Run would submit: each point up to its repeats of current runs)
      runs, gone_rows = self.real_plan(s, plan, list(rows.values()), "fill", fps=fps)
    for k, r in rows.items():  # (a run that failed before shipyard said why: from what was copied back, once)
      if r["state"] in FAILED and r["state"] != "cancelled" and not r["error"] and self.local_run_dir(s, r).is_dir():
        why = failure_reason(self.local_run_dir(s, r), r["exit_code"])
        if why:
          self.x("UPDATE runs SET error=? WHERE id=?", (why, r["id"]))
          rows[k] = {**r, "error": why}
          for e in runs:
            if e["row"] is not None and e["row"]["id"] == r["id"]:
              e["row"] = rows[k]
    builds, memo, hours, checked, waits = {}, {}, defaultdict(float), set(), {}
    out_runs, shared_used, failed = [], False, {}
    for run in runs:
      t, p = run["target"], run["point"]
      row = run["row"]
      code = run["code"]
      for key in cells_of(code, t, run["instance"]) if run["instance"] else []:
        if key not in builds:
          kc, _, ki = key
          try:
            c = self.cell(*key, memo)
            state, reasons, more = c["state"], c.get("reasons") or [], {"ok": c["ok"], "last": c["last"], "active": c["active"]}
            if c.get("error"):
              problems.append(f"{kc}@{t}:{ki}: {c['error']}")
          except Exception as e:
            state, reasons, more = "error", [], {}
            problems.append(f"{kc}@{t}:{ki}: {e}")
          builds[key] = {"code": kc, "target": t, "variant": ki, "state": state,
                         "reasons": reasons, **more, "runs": 0, "params": self.render_params(s, ki)}
        builds[key]["runs"] += 1
      if run["instance"] and not run["problem"] and (code, t, run["variant"], p["slug"]) in failed:  # (another repeat of the point)
        run["problem"] = failed[(code, t, run["variant"], p["slug"])]
      # (how a run runs: worked out of each build's first point that runs, and of each point before it that does not)
      if run["instance"] and not run["problem"] and (code, t, run["variant"]) not in checked:
        try:
          rr = self.resolve_run(s, run, self.root(self.machine(t), resolve=False) or self.machine(t).root_expr, None)
          shared_used = shared_used or rr["shared_used"]
          text = "\n".join(rr["run_env"]) + "\n" + rr["env_sh"]
          for var in rr["requires_run_env"]:
            if not re.search(rf"(^|\s){re.escape(var)}=", text, re.M):
              problems.append(f"{t}: {var} is set by no run table (requires_run_env)")
          checked.add((code, t, run["variant"]))
        except ValueError as e:
          run["problem"] = failed[(code, t, run["variant"], p["slug"])] = str(e)
      if run["node_hours"] and not run["problem"] and (s.trial or row is None):  # (real runs: of those Run would submit)
        hours[base_of(t)] += run["node_hours"]
      out_runs.append({"code": code, "target": t, "variant": run["variant"], "slug": p["slug"], "key": p["key"], "values": p["values"],
                       **({"npoints": len(p["subs"]), "subs": [x["slug"] for x in p["subs"]]} if p.get("subs") else {}),
                       "rep": run["rep"], "warm": run["warm"], "instance": run["instance"], "problem": run["problem"],
                       **({"have": run["have"]} if run.get("have") is not None else {}), "pins": self.run_pins(s, code, run),
                       "res": run["res"], "node_hours": run["node_hours"],
                       "in": s.run_in(t, run["point"]["slug"], run["rep"]),
                       "run": dict(self.run_brief(row), warm=run["warm"]) if row else None, "row": row,
                       **({"outdated": run["outdated"], "subs_gone": run["subs_gone"]} if "outdated" in run else {})})
    cells = builds  # ((code, target, instance): its build's state)
    used = {(r["target"], r["key"], r["rep"]) for r in out_runs}
    gone = []  # (runs kept of a point, machine or run group the study no longer has: shown apart, why)
    for k, row in rows.items():
      if k not in used and (gone_rows is None or row["id"] in {x["id"] for x in gone_rows}):
        vals = json.loads(row["point"] or "{}")
        gone.append({"code": vals.get("code"), "target": row["target"], "variant": row["variant"], "slug": row["slug"], "key": row["pkey"],
                     "values": vals, "rep": row["rep"], "warm": is_warm(row), "instance": None, "problem": None, "res": None, "node_hours": row["node_hours"],
                     "in": s.run_in(row["target"], row["slug"], row["rep"]), "gone": self.gone_why(s, row, plan),
                     "run": dict(self.run_brief(row), warm=is_warm(row)), "row": row})
    gone.sort(key=lambda r: (r["target"], r["slug"], r["rep"]))
    for r in out_runs + gone:  # (a run not as it would be submitted now: why)
      row = r.pop("row")
      if r["run"] and s.derive_cols:  # (its derived columns, as results.csv has them: with its values taken; of each point)
        rd = dict(row)
        for x in r["run"].get("points") or [r["run"]]:
          vals = {**json.loads(rd["point"] or "{}"), **json.loads(rd.get("computed") or "{}")} if x is r["run"] else \
            {**x["values"], **json.loads(rd.get("computed") or "{}"), **x.get("computed", {})}  # (as point_rows)
          got, why = derive_values(s.derive_cols, row_env(vals, x.get("metrics") or {}, rd))
          x["metrics"] = {**(x.get("metrics") or {}), **got}
          x["problems"] = [*(x.get("problems") or []), *why]
      if r["run"] and row["state"] == "waiting":  # (what it waits for: its builds)
        r["run"]["waits"] = self.run_waits(row, r["code"] or code_of(row) or s.code, waits)
      if r["run"] and "outdated" in r:  # (a real run: worked out with the plan)
        r["run"]["outdated"], r["run"]["subs_gone"] = r.pop("outdated"), r.pop("subs_gone")
      elif r["run"] and row["state"] not in ("waiting", "submitting") and not r.get("gone"):
        r["run"]["outdated"] = self.run_outdated(s, row, r["instance"], cells.get((r["code"], r["target"], r["instance"])), fps)
      else:
        r.pop("outdated", None), r.pop("subs_gone", None)
    for r in out_runs + gone:  # (a run of several points: whether each is in the results)
      for x in (r["run"] or {}).get("points") or []:
        x["in"] = s.run_in(r["target"], x["slug"], r["rep"])
    points = self.try_points(plan if not getattr(s, "try_values", None) else
                             self.runs_of(self.study(name).as_trial(s.repeats, s.warmup))[0])  # (Try: of every value)
    every = out_runs
    if s.trial:  # (only the runs tried; their node-hours)
      out_runs = [r for r in out_runs if r["run"]]
      hours = defaultdict(float)
      for r in out_runs:
        hours[base_of(r["target"])] += r["run"]["node_hours"] if r["run"]["node_hours"] is not None else r["node_hours"] or 0
    for r in out_runs:
      if r["problem"] and f"{r['slug']}: {r['problem']}" not in problems:
        problems.append(f"{r['target']} {r['slug']}: {r['problem']}")
    pins = {}
    for c in s.codes:  # (by variant; several codes: CODE:VARIANT)
      sv = s.view(c)
      refs = self.study_refs(sv)
      for v in sv.variants:
        for ref in refs or [None]:
          k = (f"{c}:" if s.multi else "") + (v if ref is None else f"{v}@{ref}")
          try:
            sha, pinned = self.pin_of(sv, v, ref=ref)
            pins[k] = {"sha": sha, "pinned": pinned, "key": f"{c}:{v}" + (f"@{ref}" if ref else "")}
            if pinned and s.commit == "pin":  # (the clone now: its commit, if it moved on since)
              now = self.ref_snapshot(c, ref) if ref else self.snapshot(c, v)
              if now.get("sha") and now["sha"] != sha:
                pins[k].update(now=now["sha"], subject=now.get("subject"))
          except ValueError as e:
            pins[k] = {"error": str(e)}
    warnings = []  # (what may go wrong, but need not: shown, nothing refused)
    if shared_used and s.shared["scope"] == "point" and s.repeats > 1 and not s.warmup:
      warnings.append("{shared_dir}: the repeats of a point share it, and without warm-up repeats they may run at the same "
                      "time (writing the same files at once): warmup = 1 runs the first repeat before the others")
    if shared_used and s.shared["scope"] != "point":
      warnings.append(f"{{shared_dir}}: [shared] scope = \"{s.shared['scope']}\": runs of different points share it and may "
                      "run at the same time (writing the same files at once)")
    seen = set()
    for x in s.same_file_values():  # (values taken from a file every point of a run shares: the same value for each)
      if x["pattern"] not in seen:
        seen.add(x["pattern"])
        warnings.append(f"{x['name']} {x['why']}")
    warnings += s.profile_warnings(out_runs, {m["target"]: m["launcher"] for m in self.machines_run(s)})
    for j in s.all_jobs():
      for u in s.units:
        sv = j.unit_view(u)
        if isinstance(u, int):  # (two environments in one shell)
          warnings += [(f"the job script for {s.job_label(j.job)}: " if s.jobs else "") + (f"{s.group_name(u)}: {x}" if len(s.units) > 1 else x)
                       for x in env_levels(sv.script_text, sv.several)]
    groups = {(r["code"], r["target"], r["instance"], json.dumps(r["res"], sort_keys=True), r["rep"] if s.warmup else 0)
              for r in out_runs if r["instance"] and not r["problem"]}  # (warm-up repeats: an array per repeat)
    trials = self.trial_states(self.study(name), plan)
    return {"name": s.name, "trial": s.trial, "kept": s.kept, "kept_trials": self.kept_trials(self.study(name)) if s.trial else [],
            "kept_info": ({k: v for k, v in (self.kept_info(s, s.kept) or {}).items() if k != "files"} if s.kept is not None else None),
            "trial_runs": sum(x["runs"] for x in trials.values()), "trials": trials,
            "versions": self.history_ids("studies", s.name),  # (its runs' settings: vN of its history)
            "trial_repeats": self.trial_view(s).repeats, "trial_warmup": self.trial_view(s).warmup,
            "trial_values": self.trial_view(self.study(name)).try_values, "values_tried": getattr(s, "try_values", None),
            "points": points, "all_targets": list(dict.fromkeys(r["target"] for r in every)),
            "per_run": {f"{r['target']} {r['point']['slug']}": r["node_hours"] for r in plan if r["rep"] == 1},
            "title": s.title, "path": str(s.path), "dir": str(s.dir), "description": s.description, "code": s.code,
            "codes": s.codes, "variants_of": s.variants_of, "targets_of": s.targets_of,
            "variants": s.variants, "targets": s.targets, "commit": s.commit, "pins": pins, "repeats": s.repeats,
            "warmup": s.warmup, "show_repeats": s.show_repeats,
            "downloads": [n for n in ("results.csv", "summary.csv") if (s.results_dir / n).is_file()],
            "axes": s.all_values(), "zip": s.zip_groups, "one_run": sorted(s.one_run | ({"code", "variant"} if s.groups else set())),
            "run_groups": [[build_id(*b) for b in g["builds"]] for g in s.groups], "results": str(s.results_dir), "launcher": s.launcher,
            "runs": out_runs, "gone": gone, "builds": list(builds.values()), "node_hours": dict(hours), "arrays": len(groups),
            "problems": list(dict.fromkeys(problems)), "warnings": warnings, "shared": {**s.shared, "used": shared_used},
            "definition": s.path.read_text(),
            "metrics": list(dict.fromkeys(col_of(x) for x in [*s.extract, *s.derive_cols])), "counts": self.counts(out_runs, *(gone + self.kept_rows(s) if s.trial and s.kept is None else [])),  # (trial: all its trial runs)
            "units": column_units([*s.extract, *s.derive_cols]), "split": split_names([*s.extract, *s.derive_cols])}

  @staticmethod
  def try_points(runs) -> list[dict]:
    """The points of the runs, as Try chooses them: [{slug, values, res, problem, axes (its values the points go
    through), npoints, subs (values in one run: those of each point it has)}]."""
    out = {}
    for r in runs:
      p = r["point"]
      out[p["slug"]] = {"slug": p["slug"], "values": p["values"], "res": r["res"], "problem": r["problem"], "axes": p.get("axes") or {},
                        **({"npoints": len(p["subs"]), "subs": [json.loads(x["key"]) for x in p["subs"]]} if p.get("subs") else {})}
    return list(out.values())

  @staticmethod
  def counts(runs, *more) -> dict:
    """Runs by state (more: other runs counted too)."""
    out = defaultdict(int)
    for r in [*runs, *more]:
      out[(r["run"] or {}).get("state") or ("problem" if r["problem"] else "new")] += 1
    return dict(out)

  def kept_rows(self, s: Study) -> list:
    """The runs of the study's kept trials, as counts() takes them."""
    return [{"run": r, "problem": None} for r in
            self.q("SELECT state FROM runs WHERE substr(study, 1, ?)=?", (len(s.name + KEPT), s.name + KEPT))]

  def render_params(self, s: Study, inst) -> str:
    commit = split_instance(inst or "")[2]
    rid = recipe_id(inst or "")
    return (recipe_text(self.recipe_data(rid)) if rid else "") + (f" @ {commit}" if commit else "")

  def run_waits(self, row, code, memo: dict) -> list[dict]:
    """The builds a run waiting for them waits for: [{code, variant, id, state (queued, starting, running; done:
    built, the run goes in next; none: not requested yet, it will be), progress, after (the builds it waits for in
    turn: of the codes it needs)}]. memo: {(code, target, variant): that} of the runs before."""
    out = []
    for k in cells_of(code, row["target"], row["variant"]):
      if k not in memo:
        b = self.last(*k, ACTIVE, kind=None)
        if b:
          w = {"id": b["id"], "state": b["state"], "progress": self.progress_of(b) if b["state"] == "running" else None,
               "after": [x for x in json.loads(b["after"] or "[]") if (self.one("SELECT state FROM builds WHERE id=?", (x,)) or {}).get("state") in ACTIVE]}
        else:
          o = self.output(*k)
          w = {"id": o["id"] if o else None, "state": "done" if o else "none"}
        memo[k] = {"code": k[0], "variant": k[2], **w}
      out.append(memo[k])
    return out

  @staticmethod
  def run_brief(r) -> dict:
    return {k: r[k] for k in ("id", "state", "reason", "build", "array", "task", "job", "attempt", "queued", "submitted",
                              "started", "finished", "exit_code", "nodelist", "nnodes", "elapsed", "node_hours", "est_start",
                              "error", "run_dir", "settings", "copying")} | {"metrics": json.loads(r["metrics"] or "{}"),
                                                     "problems": json.loads(r["problems"] or "[]"),
                                                     **({"points": json.loads(r["points"])} if r["points"] else {})}

  def activity(self, seen: dict | None = None) -> dict:
    """What is under way, and what finished since it was looked at (the page's tabs): the builds by state (queued,
    starting, running); each study's runs under way by state, when its last one finished, and (seen: {study: that
    time, as the page last looked}) its runs finished after it, by state."""
    qs = lambda xs: ",".join("?" * len(xs))
    studies = defaultdict(lambda: {"active": {}, "last": 0, "new": {}})
    for r in self.q(f"SELECT study, state, COUNT(*) AS n FROM runs WHERE state IN ({qs(UNDER_WAY)}) GROUP BY study, state", UNDER_WAY):
      a = studies[split_key(r["study"])[0]]["active"]
      a[r["state"]] = a.get(r["state"], 0) + r["n"]
    for r in self.q(f"SELECT study, MAX(finished) AS t FROM runs WHERE finished IS NOT NULL AND state NOT IN ({qs(UNDER_WAY)}) "
                    "GROUP BY study", UNDER_WAY):
      k = split_key(r["study"])[0]
      studies[k]["last"] = max(studies[k]["last"], r["t"] or 0)
    for name, t in (seen or {}).items():
      if isinstance(t, (int, float)) and name in studies:
        for r in self.q(f"SELECT state, COUNT(*) AS n FROM runs WHERE study=? AND finished > ? AND state NOT IN ({qs(UNDER_WAY)}) "
                        "GROUP BY state", (name, t, *UNDER_WAY)):
          studies[name]["new"][r["state"]] = r["n"]
    builds = {r["state"]: r["n"] for r in self.q(f"SELECT state, COUNT(*) AS n FROM builds WHERE state IN ({qs(ACTIVE)}) GROUP BY state", ACTIVE)}
    return {"builds": builds, "studies": dict(studies)}

  def study_done(self, s: Study) -> bool:
    """Whether the study has all the data it asks for: every point of every machine (one that cannot run too) its
    repeats but the warm-up ones of completed runs as they would run now (Run… would fill nothing, the runs under way
    left out). Kept until the study, the configuration, its runs, the builds or its pins change."""
    rows = self.q("SELECT * FROM runs WHERE study=? AND state='completed'", (s.key,))
    cfg = self.config()
    sig = (s.mtime, tuple(t for _, t in getattr(s, "read_mtimes", [])), id(cfg), cfg.mtime,
           tuple((r["id"], r["rep"], r["warm"], r["variant"]) for r in rows), self.one("SELECT MAX(id) AS n FROM builds")["n"],
           json.dumps(self.pins(s.name), sort_keys=True) if s.commit == "pin" else None)
    cache = self.__dict__.setdefault("_done", {})
    if s.key in cache and cache[s.key][0] == sig:
      return cache[s.key][1]
    try:
      plan, _ = self.runs_of(s)
      done = bool(plan) and all(e["row"] is not None for e in self.real_plan(s, plan, rows, "fill")[0])
    except Exception as e:  # (not worked out: not done)
      log.debug(f"study {s.name}: whether it is done not worked out: {e}")
      done = False
    cache[s.key] = (sig, done)
    return done

  def study_list(self) -> list[dict]:
    out = []
    for name, s in self.studies().items():
      if not isinstance(s, Study):
        out.append({"name": name, "title": name, "path": s["path"], "error": s["error"]})
        continue
      counts = defaultdict(int)
      for r in self.q("SELECT state FROM runs WHERE study=?", (name,)):
        counts[r["state"]] += 1
      out.append({"name": name, "title": s.title, "path": str(s.path), "dir": str(s.dir), "description": s.description, "code": s.code, "codes": s.codes, "error": None,
                  "counts": dict(counts), "done": self.study_done(s), "targets": sorted({t for c in s.codes for ts in s.targets_of[c].values() for t in ts}),
                  "node_hours": sum(r["node_hours"] or 0 for r in self.q("SELECT node_hours FROM runs WHERE study=?", (name,)))})
    return out

  # submit
  @staticmethod
  def run_pins(s: Study, code, run) -> list[str]:
    """The pins (CODE:VARIANT[@REF], as pin_study names them) a run's builds are of: none, unless the study pins."""
    if s.commit != "pin":
      return []
    out = []
    for c, v in split_multi(run.get("group_inst") or run.get("instance") or "") or [(code, run["variant"])]:
      try:
        ref = s.view(c).ref_of(run["point"]["values"]) if c in s.codes else None
      except ValueError:
        ref = None
      out.append(f"{c}:{split_instance(v)[0]}" + (f"@{ref}" if ref else ""))
    return out

  def pin_study(self, s: Study, repin=False):
    """(under the lock) The study recorded; a study that pins its commits: those not pinned yet (and those of repin:
    True all, or a list of CODE:VARIANT[@REF] as the plan's pins name them, key) pinned as the clone is now (and the
    branches it compares)."""
    name = s.name
    if s.commit == "pin":
      pins = self.pins(name)
      for c in s.codes:
        refs = self.study_refs(s.view(c))
        for v in s.variants_of[c]:
          for ref in refs or [None]:
            key = f"{c}:{v}" + (f"@{ref}" if ref else "")
            if repin is True or isinstance(repin, (list, set, tuple)) and key in repin or not pins.get(key):
              snap = self.ref_snapshot(c, ref, fresh=True) if ref else self.snapshot(c, v, fresh=True)
              if "error" in snap:
                raise ValueError(f"{c}:{v}{'@' + ref if ref else ''}: {snap['error']}")
              pins[key] = snap["sha"]
      self.x("INSERT INTO studies (name, path, pins, created) VALUES (?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
             "path=excluded.path, pins=excluded.pins", (name, str(s.path), json.dumps(pins), time.time()))
    else:
      self.x("INSERT INTO studies (name, path, pins, created) VALUES (?, ?, '{}', ?) ON CONFLICT(name) DO UPDATE SET "
             "path=excluded.path", (name, str(s.path), time.time()))

  def build_runs(self, name, repin=False, only=None, on=None, builds=None) -> dict:
    """Build what the study's runs need (only: [slugs]; default: all; on: [targets or machines]; builds: [[target,
    instance]], only these) that is not up to date and not under way, with
    the codes they need, without submitting the runs: their commits are pinned first (as submitting does), so the
    runs submitted later use these builds. {builds: ids asked for, total: builds the runs need, problems}."""
    s = self.study(name)
    with self.lock:
      self.pin_study(s, repin)
      runs, problems = self.runs_of(s)
      want = sorted({k for r in runs if r["instance"] and not r["problem"] and (not only or r["point"]["slug"] in only) and on_target(r["target"], on)
                     for k in cells_of(r["code"], r["target"], r["instance"])
                     if not builds or [r["target"], r["instance"]] in builds or [k[1], k[2], k[0]] in builds})
      memo = {}
      todo = [k for k in want if self.cell(*k, memo)["state"] not in ("up to date", "running", "starting", "queued")]
      ids = self.request(todo) if todo else []
    self.wake.set()
    return {"builds": ids, "total": len(want), "problems": problems}

  def submit_study(self, name, mode="fill", repin=False, only=None, runs_=None, on=None, trial=None, batch=None) -> dict:
    """Submit runs. The real runs are kept (each new one the next repeat of its point; Delete removes runs): fill
    (Run): each point up to the study's repeats of current runs (real_plan); again: a batch of each point (batch:
    {runs, warmup}; default the study's repeats and warm-up); runs_: [{target, slug, rep}]: each of these again (one
    run). Trial runs: try: the runs chosen not under way (never submitted, or ended: the new one replaces it, what
    was copied back and its row in the results gone until it is done); again (of a kept trial): its finished ones.
    Their builds are requested (the study builds, with the codes they need) and each group goes in once its build is
    done. only: [slugs] (default: all points); on: [targets or machines] (default: all). trial: the study's trial
    runs (True: as they are; {repeats, warmup}: those of this Try, kept for the next ones)."""
    if mode not in (("again", "try") if trial else ("fill", "again")):
      raise ValueError(f"mode {mode!r}: " + ("try or again (trial runs)" if trial else "fill or again (try: trial runs)"))
    if kept_of(trial) is not None or kept_of(split_key(name)[1]) is not None:
      raise ValueError("A kept trial is as it was: nothing runs in it (the trial runs: Try)")
    pick = {(str(x.get("target")), str(x.get("slug")), int(x.get("rep") or 1)) for x in runs_ or []}

    def named(s, runs):  # (the points and machines named: each one of these runs; else a typo submits nothing)
      if (only or on) and not pick:
        slugs, ts = list(dict.fromkeys(r["point"]["slug"] for r in runs)), list(dict.fromkeys(r["target"] for r in runs))
        bad = [x for x in only or [] if x not in slugs]
        if bad:
          raise ValueError(f"{s.name}: no point {', '.join(bad)} (its points: {', '.join(slugs[:10])}{' …' if len(slugs) > 10 else ''})")
        bad = [x for x in on or [] if not any(on_target(t, [x]) for t in ts)]
        if bad:
          raise ValueError(f"{s.name}: not on {', '.join(bad)} (its machines: {', '.join(ts)})")

    if isinstance(trial, dict):
      try:
        reps, warm = int(trial.get("repeats")), int(trial.get("warmup") or 0)
      except (TypeError, ValueError):
        raise ValueError("Try: repeats = a whole number (1 or more), warm-up = a whole number (fewer than the repeats)") from None
      if reps < 1 or warm < 0 or warm >= reps:
        raise ValueError(f"Try: {reps} repeat(s), {warm} warm-up: the repeats 1 or more, the warm-up fewer than them")
      name = split_key(name)[0]
      base = self.study(name)
      values = base.check_try_values(trial.get("values"))
      t = base.as_trial(reps, warm, values=values)
      named(t, self.runs_of(t)[0])  # (before anything of this Try is kept)
      if (json.loads(self.setting(f"trial:{name}") or "{}").get("values") or None) != values:
        self.trial_anew(base, "before a Try of other values")  # (the trial now: only what was tried of these values)
      self.set_setting(f"trial:{name}", json.dumps({"repeats": reps, "warmup": warm, **({"values": values} if values else {})}))
    s = self.study(name, bool(trial))
    if mode == "try" and not (only or pick) or mode == "try" and not on:
      raise ValueError("Try: choose the points and the machines")
    if s.script_problem:
      raise ValueError(s.script_problem)
    with self.lock:
      self.pin_study(s, repin)
      runs, problems = self.runs_of(s)
      if not isinstance(trial, dict):
        named(s, runs)
      rows = {(r["target"], r["pkey"], r["rep"]): r for r in self.q("SELECT * FROM runs WHERE study=?", (s.key,))}
      chosen, skipped, want = [], 0, set()
      if not s.trial:  # (real runs are kept: those that go in are new, each the next repeat of its point)
        how = None if pick else mode
        for run in self.real_plan(s, runs, list(rows.values()), how, pick or None, batch=batch)[0]:
          if run["row"] is not None or (only and run["point"]["slug"] not in only) or not on_target(run["target"], on):
            continue
          if run["problem"]:
            skipped += 1
            continue
          chosen.append(run)
      for run in runs if s.trial else []:
        if (only and run["point"]["slug"] not in only) or not on_target(run["target"], on):
          continue
        if pick and (run["target"], run["point"]["slug"], run["rep"]) not in pick:
          continue
        row = rows.get((run["target"], run["point"]["key"], run["rep"]))
        state = row["state"] if row else None
        if run["problem"]:
          skipped += 1
          continue
        if (mode == "again" and state in FINAL) or (mode == "try" and (state is None or state in FINAL)):
          chosen.append(dict(run, warm=run["rep"] <= s.warmup))
      if s.trial and any((rows.get((run["target"], run["point"]["key"], run["rep"])) or {"state": None})["state"] in FINAL for run in chosen):
        n = sum((rows.get((run["target"], run["point"]["key"], run["rep"])) or {"state": None})["state"] in FINAL for run in chosen)
        self.keep_trial(s, f"before {n} of its runs {'were' if n > 1 else 'was'} tried again")  # (nothing lost)
      now = time.time()
      for run in chosen if s.trial else []:  # (what a trial run before it copied back: away, the new one replaces it)
        old = s.runs_dir / run_dir_name(run["target"]) / run["point"]["slug"] / f"r{run['rep']}"
        if old.is_dir():
          shutil.rmtree(old, ignore_errors=True)
      for run in chosen:
        p = run["point"]
        self.x("INSERT INTO runs (study, target, pkey, rep, slug, point, points, variant, state, attempt, queued, warm, group_inst) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting', 1, ?, ?, ?) ON CONFLICT(study, target, pkey, rep) DO UPDATE SET "
               "slug=excluded.slug, point=excluded.point, points=excluded.points, variant=excluded.variant, state='waiting', attempt=attempt+1, "
               "queued=excluded.queued, warm=excluded.warm, group_inst=excluded.group_inst, build=NULL, builds=NULL, array=NULL, task=NULL, job=NULL, submitted=NULL, started=NULL, "
               "finished=NULL, exit_code=NULL, nodelist=NULL, nnodes=NULL, elapsed=NULL, node_hours=NULL, est_start=NULL, "
               "reason=NULL, metrics=NULL, problems=NULL, error=NULL",
               (s.key, run["target"], p["key"], run["rep"], p["slug"], json.dumps(p["values"]),
                json.dumps([{"slug": x["slug"], "values": x["values"]} for x in p["subs"]]) if p.get("subs") else None,
                run["instance"], now, int(bool(run["warm"])),
                run.get("group_inst") if run.get("group_inst") and run.get("group_inst") != run["instance"] else None))
        want.update(cells_of(run["code"], run["target"], run["instance"]))
      memo, requested = {}, []
      for key in sorted(want):
        c = self.cell(*key, memo)
        if c["state"] not in ("up to date", "running", "starting", "queued"):
          requested.append(key)
      ids = self.request(requested) if requested else []
    if chosen and s.trial:  # (their old values: out of the results until they are done)
      try:
        self.write_results(s)
      except Exception as e:
        log.warning(f"study {name}: results not rewritten: {e}")
    self.wake.set()
    return {"runs": len(chosen), "skipped": skipped, "builds": ids, "problems": problems}

  def advance_studies(self):
    """(scheduler) Runs waiting for their build: once it is done, snapshot it and submit their arrays; if it
    failed, they fail. Runs left submitting by a submission that is no more (shipyard stopped in between, or it
    died): waiting again, so they go in."""
    self.recover_submitting()
    waiting = self.q("SELECT * FROM runs WHERE state='waiting' ORDER BY id")
    groups = defaultdict(list)
    for r in waiting:
      groups[(r["study"], r["target"], r["variant"], code_of(r))].append(r)
    if not groups:
      return
    studies = self.studies()
    for (key, target, inst, code), rs in groups.items():
      name, trial = split_key(key)
      s = studies.get(name)
      if not isinstance(s, Study):
        self.fail_runs(rs, f"study {name}: " + (s["error"] if s else "no longer in the configuration"))
        continue
      if trial:
        s = self.trial_view(s)
      try:
        s = view_of(s, rs[0])
      except ValueError as e:  # (a code no longer of the study, builds no longer a run group)
        self.fail_runs(rs, str(e))
        continue
      cells = cells_of(s.code, target, inst)  # (a run of several builds: each, all done)
      if any(self.last(*k, ACTIVE, kind=None) for k in cells):
        continue
      outs, bad = {}, None
      for k in cells:
        out = self.output(*k)
        last = self.last(*k, kind=None)
        if last and last["state"] in BAD and (not out or last["id"] > out["id"]):
          bad = f"build {last['id']} of {k[0]}@{target}:{k[2]} {last['state']}: {last['error'] or ''}".rstrip(": ")
          break
        outs[k] = out
      if bad:
        self.fail_runs(rs, bad)
        continue
      if not all(outs.values()):
        self.request([k for k, o in outs.items() if not o])  # (e.g. it was never requested: shipyard restarted in between)
        continue
      ids = [r["id"] for r in rs]
      first = outs[cells[0]]["id"]
      by_code = ({sl: outs[k]["id"] for (sl, _, _), k in zip(build_slots([(k[0], k[2]) for k in cells], getattr(s, "several", ())), cells)}
                 if split_multi(inst) else None)  # (each build by its slot: the code, or CODE:VARIANT)
      self.submitting_ids.update(ids)
      if self.x(f"UPDATE runs SET state='submitting', reason='preparing', build=?, builds=?, submitted=?, settings=? WHERE state='waiting' AND id IN ({','.join('?' * len(ids))})",
                (first, json.dumps(by_code) if by_code else None, time.time(), self.history_current_id("studies", s.name), *ids))[1]:
        t = threading.Thread(target=self.submit_group, args=(s, target, inst, by_code or first, ids), daemon=True)
        self.starting = [x for x in self.starting if x.is_alive()] + [t]
        t.start()

  def submit_step(self, ids, text: str) -> None:
    """What a submission is doing now (the runs' reason while submitting: shown beside them)."""
    if ids:
      self.x(f"UPDATE runs SET reason=? WHERE state='submitting' AND id IN ({','.join('?' * len(ids))})", (text, *ids))

  def still_submitting(self, rows) -> list:
    """Of the rows a submission began with, those still of it: submitting since then (not cancelled in between, nor
    tried anew: then another submission's)."""
    if not rows:
      return []
    now = {r["id"]: r for r in self.q(f"SELECT id, state, submitted FROM runs WHERE id IN ({','.join('?' * len(rows))})", [r["id"] for r in rows])}
    return [r for r in rows if r["id"] in now and now[r["id"]]["state"] == "submitting" and now[r["id"]]["submitted"] == r["submitted"]]

  SUBMIT_STUCK = 900  # s a submission may take (its steps all have time limits) before its runs count as cut off

  @property
  def submitting_ids(self) -> set:
    """The runs a submission of this process is under way for."""
    if not hasattr(self, "_submitting_ids"):
      self._submitting_ids, self._started_at = set(), time.time()
    return self._submitting_ids

  def recover_submitting(self):
    """Runs submitting with no submission of this process under way: one of an earlier process (stopped in
    between: at once) or one that died (after SUBMIT_STUCK) is cut off; they wait again, to be submitted anew."""
    live, now = self.submitting_ids, time.time()
    for r in self.q("SELECT id, study, submitted FROM runs WHERE state='submitting'"):
      began = r["submitted"] or 0
      if r["id"] in live or not (began < self._started_at - 5 and now - began > 60 or now - began > self.SUBMIT_STUCK):
        continue
      if self.x("UPDATE runs SET state='waiting', submitted=NULL, reason=? WHERE id=? AND state='submitting'",
                ("submitted anew: its submission was cut off (shipyard stopped while it went in)", r["id"]))[1]:
        log.warning(f"study {r['study']}: run {r['id']} was left submitting: submitted anew")

  def fail_runs(self, rs, error):
    for r in rs:
      self.x("UPDATE runs SET state='failed', error=?, finished=? WHERE id=? AND state IN ('waiting', 'submitting')",
             (error, time.time(), r["id"]))

  def submit_group(self, s: Study, target, inst, build_id, ids):
    """Snapshot the build, write the job script, the task table and the inputs, submit (an array per resource shape).
    build_id: {slot: build} for runs of several builds (a snapshot of each: {CODE.prefix}, {CODE.build}, {CODE.env}; the
    slot: the code, or CODE:VARIANT of a code with several builds there)."""
    rows = self.q(f"SELECT * FROM runs WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids)
    step = lambda text: self.submit_step(ids, text)  # noqa: E731
    try:
      step(f"connecting to {base_of(target)}")
      m = self.machine(target)
      root = self.root(m)
      replace = {}  # (the build's own paths: their snapshot's)
      if isinstance(build_id, dict):
        done, snaps = {}, {}
        for c, bid in build_id.items():
          snaps[c] = self.snapshot_build(m, root, bid, done, step=step)
          replace.update(snaps[c][1]["_replace"])
        snap = {k: v for _, sn in snaps.values() for k, v in sn.items() if "." in k and not k.startswith("_")}  # (the codes they need)
        for c, (d, sn) in snaps.items():  # (each code's own build in the run: over a build of it they need)
          snap.update({f"{c}.prefix": sn["prefix"], f"{c}.build": sn["build"], f"_env_sh:{c}": f"{d}/env.sh"})
        snap_dir, build_id = snaps[next(iter(snaps))][0], next(iter(build_id.values()))
      else:
        snap_dir, snap = self.snapshot_build(m, root, build_id, step=step)
        replace = snap["_replace"]
        snap = {k: v for k, v in snap.items() if k != "_replace"}
      rows = self.still_submitting(rows)  # (the snapshot takes a while: cancelled since, or tried anew, not this one's)
      if not rows:
        return
      step("writing the job scripts")
      shapes, resolved = defaultdict(list), []
      for row in rows:
        run = {"target": target, "instance": inst, "rep": row["rep"], "build": build_id,
               "point": {"slug": row["slug"], "values": json.loads(row["point"]), "subs": json.loads(row["points"] or "null")}}
        if row["group_inst"] and split_multi(row["group_inst"]):  # (a run of some of a group's builds: {shared_dir} the group's, of its first build)
          first = self.output(*[(c, target, i) for c, i in split_multi(row["group_inst"])][0])
          run["shared_build"] = first["id"] if first else build_id
        run["res"] = {}
        rr = self.resolve_run(s, run, root, snap)
        rr["env_sh"] = f"{snap_dir}/env.sh"
        try:  # (as the plan works it out: the build's own paths, not the snapshot's; what it is of kept: how it changed, later)
          rp = self.resolve_run(s, run, root, None)
          rr["fp"], t = run_fp(rp, root), run_texts(rp, root)
          rr["fp_src"] = {"files": {k: self.blob_put(v) for k, v in t["files"].items()}, "env": t["env"], "sbatch": t["sbatch"]}
        except Exception as e:
          rr["fp"] = None
          log.warning(f"study {s.name}: run {row['id']}: no fingerprint: {e}")
        resolved.append((row, rr))
      step("checking the programs are in the build")
      missing, broken = self.missing_programs(m, s, build_id, resolved, replace)
      if broken:  # (in the build, not in its snapshot: one cut short; made again, looked at again)
        log.warning(f"study {s.name}: snapshot{'s' if len(broken) > 1 else ''} {', '.join(broken)} incomplete (a program of the build not in it): made again")
        for d in broken:
          bid = int(PurePosixPath(d).name[1:])
          self.snapshot_build(m, root, bid, anew={bid}, step=step)
        missing, _ = self.missing_programs(m, s, build_id, resolved, replace)
      for row, rr in resolved:
        if row["id"] in missing:
          self.fail_runs([row], missing[row["id"]])
          continue
        shapes[(rr["launcher"], tuple(rr["sbatch"]), tuple(rr["requires_run_env"]))].append((row, rr))
      for (launcher, sbatch, req), items in shapes.items():
        arrays, warm = [(items, None)], is_warm
        if any(warm(it[0]) for it in items) and launcher == "slurm":
          arrays = batch_arrays(items, warm)
        elif any(warm(it[0]) for it in items):  # (the shell launcher runs its tasks one after another: the warm-up runs first)
          arrays = [(sorted(items, key=lambda it: (not warm(it[0]), it[0]["rep"])), None)]
        jobs = []
        for its, after in arrays:
          now = {r["id"] for r in self.still_submitting([row for row, _ in its])}
          its = [it for it in its if it[0]["id"] in now]
          if not its:
            jobs.append(None)
            continue
          dep = f"{after[1]}:{jobs[after[0]]}" if after and jobs[after[0]] else None
          step(f"writing the run directories, submitting ({'sbatch' if launcher == 'slurm' else 'shell launcher'})")
          jobs.append(self.submit_array(m, s, target, inst, build_id, launcher, list(sbatch), list(req),
                                                     f"{snap_dir}/env.sh", its, dep))
    except Exception as e:
      log.warning(f"study {s.name}: submitting {target} {inst}: {e}")
      self.fail_runs(rows, f"submit: {e}")
    finally:
      self.submitting_ids.difference_update(ids)
      self.wake.set()

  def missing_programs(self, m, s: Study, build_id, resolved, replace=None) -> tuple[dict, set]:
    """The runs whose job script runs a program the build does not have (in its snapshot, executable): ({run id: why},
    the snapshots that miss one the build itself has (replace: the build's paths -> the snapshot's): incomplete).
    One look on the machine for all of them; what the directory has instead is part of why."""
    q, wanted = shlex.quote, {}
    for row, rr in resolved:
      for written, path in program_paths(s, rr["values"]):
        wanted.setdefault(path, written)
    if not wanted:
      return {}, set()
    paths = list(wanted)
    back = sorted(((v, k) for k, v in (replace or {}).items()), key=lambda x: len(x[0]), reverse=True)  # (snapshot path -> the build's)
    def own(p):
      for v, k in back:
        if p == v or p.startswith(v + "/"):
          return k + p[len(v):], str(PurePosixPath(v).parent)
      return None, None
    # a program (in a bin/): an executable file; anything else (a data file or directory of the build): there
    test = lambda p: '[ ! -f "$p" ] || [ ! -x "$p" ]' if Path(p).parent.name == "bin" else '[ ! -e "$p" ]'
    script = "".join(f'p={q(p)}; if {test(p)}; then echo "MISSING {i}"; '
                     f'[ -e "$p" ] && echo "HAVE {i} (not an executable file)" || '
                     f'echo "HAVE {i} $(ls -1 "$(dirname "$p")" 2>/dev/null | head -20 | tr "\\n" " ")"; '
                     + (f'[ -e {q(own(p)[0])} ] && echo "BUILD {i}"; ' if own(p)[0] else '') + 'fi\n'
                     for i, p in enumerate(paths)) + "true\n"  # (the last one not there: not the look's exit code)
    out = m.sh(script, timeout=120).decode("utf-8", "replace").splitlines()
    gone, have, broken = set(), {}, set()
    for line in out:
      kind, _, rest = line.partition(" ")
      i, _, text = rest.partition(" ")
      if kind == "MISSING" and i.isdigit():
        gone.add(paths[int(i)])
      elif kind == "BUILD" and i.isdigit():
        broken.add(own(paths[int(i)])[1])
      elif kind == "HAVE" and i.isdigit():
        have[paths[int(i)]] = text.strip()
    why = {}
    for p in gone:
      inside = have.get(p, "")
      what = inside if inside.startswith("(") else (f"its {Path(p).parent.name}/ has: {', '.join(inside.split())}" if inside.split()
                                                    else f"it has no {Path(p).parent.name}/ or it is empty")
      why[p] = (f"{wanted[p]}: not in build {build_id} ({Path(p).name} is not there; {what}). "
                f"The job script names a program the build does not install: correct its name, or the build")
    out = {}
    for row, rr in resolved:
      bad = [why[p] for _, p in program_paths(s, rr["values"]) if p in why]
      if bad:
        out[row["id"]] = "; ".join(bad)
    if out and not broken:
      log.warning(f"study {s.name}: {len(out)} runs not submitted: {next(iter(why.values()))}")
    return out, broken

  def submit_array(self, m, s: Study, target, inst, build_id, launcher, sbatch, req, env_sh, items, after=None) -> str:
    """after: a Slurm dependency (aftercorr:JOB, afterok:JOB): the array waits for it; never satisfied, it is
    cancelled."""
    q = shlex.quote
    aid = self.x("INSERT INTO arrays (study, target, variant, build, launcher, submitted) VALUES (?, ?, ?, ?, ?, ?)",
                 (s.key, target, inst, build_id, launcher, time.time()))[0]
    root = self.root(m)
    jobdir = f"{root}/studies/{s.name}/{s.remote}jobs/a{aid}"
    a = {"id": aid, "jobdir": jobdir, "ntasks": len(items), "target": target, "sbatch": sbatch, "env_sh": env_sh,
         "requires_run_env": req, "launcher": launcher}
    script = job_script(s, a)
    w = [f"set -e\nd={q(jobdir)}\nrm -rf \"$d\"; mkdir -p \"$d/tasks\"",
         f"cat > \"$d/job.sh\" <<'{EOF}'\n{script}\n{EOF}"]
    for i, (row, rr) in enumerate(items):
      w.append(f"cat > \"$d/tasks/{i}.sh\" <<'{EOF}'\n{task_file(rr)}{EOF}")
      rd = q(rr["run_dir"])
      w.append(f"rm -rf {rd}; mkdir -p {rd}" + "".join(f" {q(x)}" for x in rr.get("point_dirs") or []))  # (anew: nothing of a run before it is taken for this one's; its points' directories)
      for name, text in rr["files"].items():
        w.append(f"mkdir -p \"$(dirname {rd}/{q(name)})\"; cat > {rd}/{q(name)} <<'{EOF}'\n{text}{'' if text.endswith(chr(10)) else chr(10)}{EOF}")
      w.append(f"cat > {rd}/{ENV_FILE} <<'{EOF}'\n{env_file(row['id'], s.name, target, row['slug'], row['rep'], rr, env_sh)}{EOF}")
    if launcher == "slurm":
      w.append(f'cd "$d" && sbatch --parsable {f"--dependency={after} --kill-on-invalid-dep=yes " if after else ""}job.sh')
    else:  # (the shell launcher: the tasks one after another, detached, with a heartbeat)
      w.append(f"""mkdir -p "$d/runner"
cat > "$d/runner/cmd.sh" <<'{EOF}'
{shell_runner(jobdir, len(items), f"{root}/studies/.slots", max(rr.get("parallel") or 1 for _, rr in items))}{EOF}
cat > "$d/runner/ts.py" <<'{EOF}'
{TIMESTAMPER}{EOF}
cat > "$d/runner/job.sh" <<'{EOF}'
{detached_script("")}{EOF}
cd "$d/runner" && touch heartbeat && {{ setsid nohup bash job.sh shipyard_study_{aid}. </dev/null >/dev/null 2>&1 & }}
echo "shell$!" """)
    out = m.sh("\n".join(w) + "\n", timeout=300).decode("utf-8", "replace").strip().splitlines()
    job = (out[-1] if out else "").split(";")[0].strip()
    if launcher == "slurm" and not job.isdigit():
      raise RuntimeError(f"sbatch said: {' '.join(out)[-300:] or 'nothing'}")
    self.x("UPDATE arrays SET job=?, jobdir=?, script=? WHERE id=?", (job, jobdir, script, aid))
    gone = []
    for i, (row, rr) in enumerate(items):
      if row["points"] and rr.get("point_computed"):  # (each point's computed values, as submitted)
        pts = json.loads(row["points"])
        self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps([{**x, "computed": c} if c else x for x, c in zip(pts, rr["point_computed"])]), row["id"]))
      args = (aid, i, f"{job}_{i}" if launcher == "slurm" else job, rr["run_dir"],
              json.dumps({"env": rr["run_env"], "launch": rr["launch"], "sbatch": rr["sbatch"], "env_file": True, "fp": rr.get("fp"), "fp_src": rr.get("fp_src"),
                         **({"shared_dir": rr["shared_dir"]} if rr["shared_used"] else {})}), time.time(),
              json.dumps({k: rr["values"][k] for k in rr["groups"]["computed"]}) if rr["groups"]["computed"] else None, row["id"])
      if not self.x("UPDATE runs SET state='pending', reason=NULL, array=?, task=?, job=?, run_dir=?, run_env=?, submitted=?, computed=? "
                    "WHERE id=? AND state='submitting' AND submitted=?", (*args, row["submitted"]))[1]:
        gone.append(f"{job}_{i}" if launcher == "slurm" else None)
    if gone:  # (cancelled, or tried anew, while it went in: its task is not this run's)
      log.warning(f"study {s.name}: array {aid}: {len(gone)} runs cancelled or tried anew while submitted: their tasks cancelled")
      if launcher == "slurm":
        try:
          m.sh("scancel " + " ".join(q(j) for j in gone), timeout=60)
        except Exception as e:
          log.warning(f"study {s.name}: array {aid}: scancel: {e}")
    self._run_poll_at = {**getattr(self, "_run_poll_at", {}), m.name: 0}  # (look soon)
    log.info(f"study {s.name}: array {aid} ({len(items)} runs on {target}) submitted: {job}" + (f" ({after})" if after else ""))
    return job

  # snapshots of builds (§5.3): what a job runs, immutable
  def snapshot_build(self, m, root, build_id, done=None, anew=(), step=None) -> tuple[str, dict]:
    """step: told what it does (a submission's runs: their reason)."""
    lock = self.snap_lock(m.name, build_id)  # (two submissions of runs of the same build: one makes it, the other waits)
    if step and lock.locked():
      step(f"waiting for the snapshot of build {build_id} (another submission makes it)")
    with lock:
      return self._snapshot_build(m, root, build_id, done, anew, step)

  def snap_lock(self, machine: str, build_id) -> threading.Lock:
    with self.lock:
      locks = self.__dict__.setdefault("_snap_locks", {})
      return locks.setdefault((machine, build_id), threading.Lock())

  def _snapshot_build(self, m, root, build_id, done=None, anew=(), step=None) -> tuple[str, dict]:
    """<root>/snapshots/b<id>: a copy of the build's install prefix (of its build directory, if the code has no install
    step), its env.sh (pointing at the snapshots of the codes it was built against) and a manifest. Made once
    (also for the builds it needs, all levels). Returns (its directory, {prefix, build, CODE.prefix, ...})."""
    done = {} if done is None else done
    if build_id in done:
      return done[build_id]
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,))
    deps = json.loads(b["deps"] or "{}")
    replace, values = {}, {}
    for d, did in deps.items():
      ddir, dvals = self.snapshot_build(m, root, did, done, anew, step)
      db = self.one("SELECT * FROM builds WHERE id=?", (did,))
      for k, path in build_paths(root, db["machine"], db["code"], db["variant"]).items():
        if k in ("prefix", "build"):
          replace[path] = dvals[k]
      values.update({f"{d}.prefix": dvals["prefix"], f"{d}.build": dvals["build"]})
      values.update({k: x for k, x in dvals.items() if "." in k and not k.startswith("_")})
      replace.update(dvals.get("_replace", {}))
    paths = build_paths(root, b["machine"], b["code"], b["variant"])
    installed = bool(b["install_sh"]) or b["kind"] == "install"
    if not installed:
      inst = self.installed(b["code"], b["machine"], b["variant"])
      installed = bool(inst)
    s = f"{root}/snapshots/b{build_id}"
    replace[paths["prefix"]] = f"{s}/prefix"
    if not installed:
      replace[paths["build"]] = f"{s}/build"
    env_sh = b["env_sh"] or ""
    for old in sorted(replace, key=len, reverse=True):
      env_sh = env_sh.replace(old, replace[old])
    env_sh = f"# shipyard: snapshot of build {build_id} ({b['code']}@{b['machine']}:{b['variant']})\n" + env_sh
    manifest = {"build": build_id, "code": b["code"], "machine": b["machine"], "variant": b["variant"], "sha": b["sha"],
                "branch": b["branch"], "dirty": bool(b["dirty"]),
                "fingerprint": hashlib.sha1((b["fingerprint"] or "").encode()).hexdigest()[:12],
                "deps": deps, "created": time.time(), "prefix_of": paths["prefix"]}
    q = shlex.quote
    # (made in a directory of its own, moved in whole: never one another maker of it is still copying into or deleting;
    # anew: the one there is incomplete (a program of the build not in it): moved aside, made again, the old one removed)
    copy_build = "" if installed else f'[ -d {q(paths["build"])} ] && cp -a --reflink=auto {q(paths["build"])} "$t/build"\n'
    if step:  # (made once: then only looked at)
      there = build_id not in anew and m.sh(f'[ -e {q(s)}/manifest.json ] && echo yes; true', timeout=60).strip() == b"yes"
      step(f"snapshot of build {build_id}: there already" if there else
           f"snapshot of build {build_id}{' again (incomplete)' if build_id in anew else ''}: copying " + ("the install" if installed else "the build directory (no install step)"))
    m.sh(f"""set -e
s={q(s)}
{f'if [ -e "$s/manifest.json" ]; then old=$(mktemp -d "$s.old.XXXXXX"); mv -T "$s" "$old/s"; fi' if build_id in anew else ''}
if [ ! -e "$s/manifest.json" ]; then
  mkdir -p "$(dirname "$s")"; t=$(mktemp -d "$s.tmp.XXXXXX"); o=; trap 'rm -rf "$t" ${{o:+"$o"}}' EXIT
  if [ -d {q(paths["prefix"])} ]; then cp -a --reflink=auto {q(paths["prefix"])} "$t/prefix"; else mkdir "$t/prefix"; fi
  {copy_build}cat > "$t/env.sh" <<'{EOF}'
{env_sh}{EOF}
  cat > "$t/manifest.json" <<'{EOF}'
{json.dumps(manifest, indent=1)}
{EOF}
  # (another maker (another shipyard) moved its own in first: that one kept, this copy dropped (the trap); one there
  # without a manifest (cut short): moved aside, this one moved in; a whole one moved aside meanwhile: put back)
  n=0
  until mv -T "$t" "$s" || [ -e "$s/manifest.json" ]; do
    [ $((n += 1)) -le 10 ]; o=${{o:-$(mktemp -d "$s.old.XXXXXX")}}; rm -rf "$o/s"
    mv -T "$s" "$o/s" || true
    [ ! -e "$o/s/manifest.json" ] || mv -T "$o/s" "$s" || true
  done
fi
[ -z "${{old:-}}" ] || rm -rf "$old"
""", timeout=3600)
    values.update({"prefix": f"{s}/prefix", "build": f"{s}/build" if not installed else paths["build"],
                   "_replace": replace, "_env_sh": f"{s}/env.sh"})
    done[build_id] = (s, values)
    return s, values

  # following the jobs (§7)
  def poll_runs(self, force_study=None):
    """(poller) The state of the jobs of runs that are not final yet, per machine in one call, as often as they
    need (running: every POLL_RUNNING s, only pending: every POLL_PENDING s). force_study: now, that study's."""
    rows = self.q("SELECT runs.*, arrays.launcher, arrays.jobdir, arrays.job AS array_job FROM runs "
                  "JOIN arrays ON arrays.id = runs.array WHERE runs.state IN ('pending', 'running')")
    by_machine = defaultdict(list)
    for r in rows:
      by_machine[base_of(r["target"])].append(r)
    due = getattr(self, "_run_poll_at", {})
    self._run_poll_at = due
    now = time.time()
    copying = getattr(self, "_copying", set())
    for r in self.q("SELECT id, target FROM runs WHERE copying IS NOT NULL"):  # (a copy cut short: shipyard stopped)
      try:
        m = self.machine(base_of(r["target"]))
        if r["id"] not in copying and not m.disconnected:
          self.run_finished(m, r["id"])
      except Exception as e:
        log.warning(f"run {r['id']}: copying its files back: {e}")
    for name, rs in by_machine.items():
      forced = force_study and any(split_key(r["study"])[0] == force_study for r in rs)
      if not forced and now < due.get(name, 0):
        continue
      busy = any(r["state"] == "running" or r["launcher"] == "shell" for r in rs)  # (the shell launcher: they start soon)
      due[name] = now + (POLL_RUNNING if busy else POLL_PENDING)
      try:
        self.poll_machine_runs(name, rs)
      except Exception as e:
        self.poll_errors[name] = f"runs: {e}"
        log.warning(f"runs on {name}: {e}")

  def poll_machine_runs(self, name, rs):
    m = self.machine(name)
    if m.disconnected:
      return
    q = shlex.quote
    jobs = sorted({r["array_job"] for r in rs if r["launcher"] == "slurm" and r["array_job"]})
    runners = {r["array"]: r["jobdir"] for r in rs if r["launcher"] == "shell"}
    # (times as dates, whatever the login sets: SLURM_TIME_FORMAT=relative gives "Tomorr 08:30", "22:00:28")
    parts = ["export SLURM_TIME_FORMAT=standard"]
    if jobs:
      ids = ",".join(jobs)
      parts.append(f"squeue --me -h -r -j {ids} -o '%i|%T|%r|%S|%N' 2>/dev/null; true")
    parts.append(f'echo "{MARK}"')
    if jobs:
      parts.append(f"sacct -X -n -P -j {ids} --format=JobID,State,ExitCode,Start,End,ElapsedRaw,NodeList,NNodes 2>/dev/null; true")
    parts.append(f'echo "{MARK}"')
    for r in rs:
      d = q(r["run_dir"])
      parts.append(f'echo "R {r["id"]}|$(cat {d}/shipyard.started 2>/dev/null)|$(cat {d}/shipyard.exit 2>/dev/null)|'
                   f'$([ -e {d}/shipyard.cancel ] && echo c)"')
    for aid, jd in runners.items():
      parts.append(f'echo "A {aid}|{job_state_sh(q(jd + "/runner"))}|$([ -e {q(jd)}/runner/cancel ] && echo c)"')
    out = m.sh("\n".join(parts) + "\n", timeout=120).decode("utf-8", "replace")
    self.poll_errors.pop(name, None)
    sq_text, sa_text, files_text = (out.split(MARK + "\n") + ["", "", ""])[:3]
    sq = {}
    for line in sq_text.splitlines():
      f = line.split("|")
      if len(f) >= 5:
        sq[f[0]] = {"state": f[1], "reason": f[2], "start": f[3], "nodes": f[4]}
    sa = {}
    for line in sa_text.splitlines():
      f = line.split("|")
      if len(f) >= 8:
        for jid in sacct_ids(f[0]):
          sa[jid] = {"state": f[1].split()[0] if f[1] else "", "exit": f[2], "start": sacct_time(f[3]), "end": sacct_time(f[4]),
                      "elapsed": int(f[5]) if f[5].isdigit() else None, "nodes": f[6], "nnodes": int(f[7]) if f[7].isdigit() else None}
    marks, runner = {}, {}
    for line in files_text.splitlines():
      if line.startswith("R "):
        rid, started, ex, canc = (line[2:].split("|") + ["", "", ""])[:4]
        ex = ex.split()  # (exit code and the time it ended)
        marks[int(rid)] = {"started": started.split(), "exit": ex[0] if ex else "", "cancel": bool(canc.strip()),
                           "ended": float(ex[1]) if len(ex) > 1 and ex[1].isdigit() else None}
      elif line.startswith("A "):
        aid, st, canc = (line[2:].split("|") + ["", ""])[:3]
        runner[int(aid)] = {"state": st.strip(), "cancel": bool(canc.strip())}
    now = time.time()
    for r in rs:
      mk = marks.get(r["id"], {"started": [], "exit": "", "cancel": False})
      started = float(mk["started"][0]) if mk["started"] and mk["started"][0].isdigit() else None
      host = mk["started"][1] if len(mk["started"]) > 1 else None
      upd = {}
      if r["launcher"] == "slurm":
        j, e, a = sq.get(r["job"]), sa.get(r["job"]), None
        if j and j["state"] in ("PENDING", "CONFIGURING", "REQUEUED", "SUSPENDED"):
          upd = {"state": "pending", "reason": j["reason"], "est_start": j["start"] if j["start"] not in ("N/A", "") else None}
        elif j:
          upd = {"state": "running", "reason": None, "nodelist": j["nodes"], "started": started or r["started"] or now}
        elif e and e["state"] in ("PENDING", "RUNNING", "REQUEUED", "SUSPENDED", "COMPLETING"):
          upd = {"state": "running" if e["state"] != "PENDING" else "pending", "started": e["start"] or started}
        elif e:
          a = SLURM_STATES.get(e["state"], "failed")
          if a == "completed" and mk["exit"] not in ("", "0"):
            a = "failed"
          if a == "cancelled" and not e["start"] and (r["reason"] or "").startswith("Dependency"):
            upd["error"] = "not run: the warm-up repeat it waited for did not complete (Rerun failed runs both)"
          upd = {**upd, "state": a, "exit_code": e["exit"], "started": e["start"] or started, "finished": e["end"] or now,
                 "elapsed": e["elapsed"], "nodelist": e["nodes"], "nnodes": e["nnodes"],
                 "node_hours": (e["nnodes"] or 0) * (e["elapsed"] or 0) / 3600}
        elif mk["exit"] != "":
          a = "completed" if mk["exit"] == "0" else "cancelled" if mk["exit"] == "cancelled" else "failed"
          end = mk.get("ended") or now
          upd = {"state": a, "exit_code": mk["exit"], "finished": end, "started": started,
                 "elapsed": end - started if started else None}
        elif mk["cancel"]:
          upd = {"state": "cancelled", "finished": now, "started": started}
        elif now - (r["submitted"] or now) > LOST_AFTER:
          upd = {"state": "lost", "error": "in neither squeue nor sacct", "finished": now}
      else:
        ru = runner.get(r["array"], {"state": "lost", "cancel": False})
        nn = int(r["nnodes"] or 1)
        if mk["exit"] != "":
          a = "completed" if mk["exit"] == "0" else "cancelled" if mk["exit"] == "cancelled" else "failed"
          end = mk.get("ended") or now
          upd = {"state": a, "exit_code": mk["exit"], "finished": end, "started": started, "nodelist": host, "nnodes": nn, "reason": None,
                 "elapsed": end - started if started else None, "node_hours": nn * (end - started) / 3600 if started else None}
        elif ru["state"] == "running":
          upd = ({"state": "running", "started": started, "nodelist": host, "nnodes": nn, "reason": None} if started
                 else {"state": "pending", "reason": "waiting for its turn: runs on this machine one after another "
                                                      "(Configuration → machine → Running studies: runs at once)"})
        else:
          gone = "cancelled" if ru["cancel"] or mk["cancel"] else "lost"
          upd = {"state": gone, "finished": now, "started": started,
                 "error": None if gone == "cancelled" else "the shell launcher ended without running it to the end"}
      if upd and any(r.get(k) != v for k, v in upd.items()):
        if upd["state"] in FINAL:  # (it ended: its files being copied back, said with its state)
          upd["copying"] = time.time()
        self.x(f"UPDATE runs SET {', '.join(f'{k}=?' for k in upd)} WHERE id=?", (*upd.values(), r["id"]))
        if upd["state"] in FINAL:
          self.run_finished(m, r["id"])

  def run_finished(self, m, run_id):
    """A run ended: copy its outputs back (collect), extract its metrics, write the study's results table; then it
    is no longer copying (a copy cut short, shipyard stopped: done again, poll_runs)."""
    self._copying = getattr(self, "_copying", set())
    if run_id in self._copying:
      return
    self._copying.add(run_id)
    try:
      self.copy_back(m, run_id)
    finally:
      self._copying.discard(run_id)
      self.x("UPDATE runs SET copying=NULL WHERE id=?", (run_id,))

  def copy_back(self, m, run_id):
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    try:
      s = self.study(r["study"])
    except (ValueError, NotFound) as e:
      self.x("UPDATE runs SET problems=? WHERE id=?", (json.dumps([str(e)]), run_id))
      return
    problems, metrics = [], {}
    try:
      local = self.collect_run(m, s, r)
      if r["points"]:  # (several points: the values of each, from its files)
        self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps(point_metrics(s, local, r)), run_id))
      else:
        metrics, problems = extract_metrics(s, local, json.loads(r["point"]))
      if r["state"] in FAILED and r["state"] != "cancelled" and not r["error"]:  # (why: from its output)
        self.x("UPDATE runs SET error=? WHERE id=?", (failure_reason(local, r["exit_code"]) or None, run_id))
    except Exception as e:
      problems.append(f"collect: {e}")
    self.x("UPDATE runs SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), run_id))
    self.write_results(s)

  def local_run_dir(self, s: Study, r) -> Path:
    return s.runs_dir / run_dir_name(r["target"]) / r["slug"] / f"r{r['rep']}"

  def collect_run(self, m, s: Study, r) -> Path:
    """The run's files (stdout, stderr, what collect names) into <study dir>/runs/TARGET/POINT/rN/."""
    pats = " ".join(shlex.quote(p) for p in ALWAYS_COLLECT + s.collect)  # (expanded once, below: a name with spaces stays one)
    skip = " ".join(sorted(RESERVED_FILES - set(ALWAYS_COLLECT)))  # (shipyard's own: not with a wildcard such as *)
    # (a directory a pattern matches: the files in it; each file once)
    data = m.sh(f"cd {shlex.quote(r['run_dir'])} 2>/dev/null || exit 0\nshopt -s nullglob globstar\nf=()\ndeclare -A seen\n"
                f"for x in {skip}; do seen[$x]=1; done\n"
                f"IFS=\nadd() {{ [ -z \"${{seen[$1]}}\" ] && seen[$1]=1 && f+=(\"$1\"); }}\n"
                f"for p in {pats}; do for x in $p; do if [ -f \"$x\" ]; then add \"$x\"; elif [ -d \"$x\" ]; then "
                f"while IFS= read -r -d '' y; do add \"$y\"; done < <(find \"$x\" -type f -print0); fi; done; done\n"
                f"[ ${{#f[@]}} -gt 0 ] && tar cf - \"${{f[@]}}\" 2>/dev/null\ntrue\n",
                timeout=1800)
    local = self.local_run_dir(s, r)
    if local.exists():
      shutil.rmtree(local)
    local.mkdir(parents=True)
    if data:
      with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(local, filter="data")
    copied = {}  # (what shipyard copied, as it then was: a file made or changed here later is told apart)
    for f in local.rglob("*"):
      if f.is_file() and not f.is_symlink():
        st = f.stat()
        copied[str(f.relative_to(local))] = [st.st_size, int(st.st_mtime)]
    self.x("UPDATE runs SET copied=? WHERE id=?", (json.dumps(copied), r["id"]))
    return local

  @staticmethod
  def mark_made_here(r, root: Path, rel: str, entries: list) -> None:
    """Entries of a run's files copied back that shipyard did not copy: here "made" (a script that read them wrote it
    here, …; a directory: nothing copied in it), "changed" (copied, changed here since). Runs copied back before shipyard
    kept what it copied: a file whose change time is its modification time was written here (what shipyard unpacked
    has the time it had on the machine)."""
    copied = json.loads(r.get("copied") or "null")
    dirs = {str(p) for k in copied or {} for p in Path(k).parents} if copied is not None else set()
    for e in entries:
      p = f"{rel}/{e['name']}" if rel else e["name"]
      if copied is not None:
        if e["dir"]:
          if p not in dirs:
            e["here"] = "made"
        elif p not in copied:
          e["here"] = "made"
        elif e.get("size") is not None and e.get("mtime") is not None and [e["size"], int(e["mtime"])] != copied[p]:
          e["here"] = "changed"
      else:  # (a directory: each file in it, the first 500, made here)
        fs = [root / p] if not e["dir"] else list(itertools.islice((f for f in (root / p).rglob("*") if not f.is_dir()), 501))
        try:
          if 0 < len(fs) <= 500 and all((st := f.lstat()).st_mtime_ns == st.st_ctime_ns for f in fs):
            e["here"] = "made"
        except OSError:
          continue

  def write_results(self, s: Study, again=False) -> bool:
    """The results folder: results.csv (a row per finished run) and files/TARGET/POINT/rN/… (the files kept whole;
    their column has the path in the folder). again: the values are taken anew from the runs' copied-back files
    (after the values taken changed). Each run's directory is listed once."""
    with listing_cache():
      return self._write_results(s, again)

  def _write_results(self, s: Study, again=False) -> bool:
    rows = self.q(f"SELECT * FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))}) ORDER BY target, slug, rep",
                  (s.key, *FINAL))
    cur = self.run_currency(s)  # (real runs: only those as they would run now, of points the study has)
    if cur is not None:
      rows = [r for r in rows if r["id"] in cur and not cur[r["id"]]["outdated"]]
    whole = [col_of(e) for e in s.extract if e.get("how") == "file"]
    keep = set()
    builds = {}
    out, expanded = [], []
    for r in rows:  # (a run of several points: a row per point)
      if again and r["points"] and self.local_run_dir(s, r).is_dir():
        pts = point_metrics(s, self.local_run_dir(s, r), r)
        if json.dumps(pts) != r["points"]:
          self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps(pts), r["id"]))
        r = {**dict(r), "points": json.dumps(pts)}
      expanded += point_rows(r)
    for r in expanded:
      ps = r.get("point_slug") or r["slug"]
      if not s.run_in(r["target"], ps, r["rep"]):  # (the runs selected: Post-process)
        continue
      if cur is not None and r.get("point_slug") and cur[r["id"]]["subs"] is not None and ps not in cur[r["id"]]["subs"]:
        continue  # (a point of a run the study no longer has)
      local = self.local_run_dir(s, r)
      metrics = json.loads(r["metrics"] or "{}")
      if again and local.is_dir() and not r.get("point_slug"):
        metrics, problems = extract_metrics(s, local, json.loads(r["point"] or "{}"))
        if json.dumps(metrics) != (r["metrics"] or "{}") or json.dumps(problems) != (r["problems"] or "[]"):
          self.x("UPDATE runs SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), r["id"]))
      under_point = f"files/{run_dir_name(r['target'])}/{ps}/r{r['rep']}"
      under_run = f"files/{run_dir_name(r['target'])}/{r['slug']}/r{r['rep']}"  # (a file all the points of a run share: once)
      rc = json.loads(r["point"] or "{}").get("code")
      ex_file = {col_of(e): e.get("file") or "stdout" for e in s.extract if e.get("code") in (None, rc)}
      dep = s.one_run_dep | ({"code", "variant"} if r.get("point_slug") and s.groups else set()) | ({"point_dir"} if r.get("point_slug") else set())  # (a run of several builds: each its code, variant)
      under = lambda name: under_point if ph_names(s.output_paths.get(name, name)) & dep else under_run  # noqa: E731
      for name in whole:
        if name in metrics and name in ex_file:
          metrics[name] = self.keep_files(s, local, under(ex_file[name]), metrics[name], keep, r.get("point_slug") if under(ex_file[name]) == under_point else None)
      if local.is_dir():  # (the files kept: their column has their path in the folder)
        values = {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}
        for name in s.keep:
          rels = [str(f.relative_to(local)) for f in run_files(local, file_pattern(s.output_paths.get(name, name), values, point_dir_of(r)))]
          if rels:
            metrics[name] = self.keep_files(s, local, under(name), rels[0] if len(rels) == 1 else rels, keep, r.get("point_slug") if under(name) == under_point else None)
      if s.derive_cols:  # (the derived columns: of the values taken and the run's)
        metrics.update(derive_values(s.derive_cols, row_env({**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}, metrics, dict(r)))[0])
      b = builds.get(r["build"])
      if r["build"] and b is None:
        b = builds[r["build"]] = (self.q("SELECT * FROM builds WHERE id=?", (r["build"],)) or [{}])[0]
      b = b or {}
      out.append({"target": r["target"], "values": {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}, "rep": r["rep"],
                  "warm": is_warm(r), "state": r["state"],
                  "build": r["build"], "commit": b.get("sha"),
                  "fingerprint": hashlib.sha1(b["fingerprint"].encode()).hexdigest()[:12] if b.get("fingerprint") else None,
                  "job": r["job"], "nnodes": r["nnodes"], "elapsed": r["elapsed"], "node_hours": r["node_hours"],
                  "metrics": metrics})
    files = s.results_dir / "files"
    if files.is_dir():  # (what is no longer kept: away)
      for p in sorted(files.rglob("*"), key=lambda p: -len(p.parts)):
        if p.is_file() and p not in keep:
          p.unlink()
        elif p.is_dir() and not any(p.iterdir()):
          p.rmdir()
    summary = s.results_dir / "summary.csv"
    if s.combine:
      write_if_changed(summary, summary_csv(s, out, s.combine))
    elif summary.exists():
      summary.unlink()
    return write_if_changed(s.results, results_csv(s, out))

  @staticmethod
  def preview_pick(rows, run_id=None, code=None):
    """The row of the runs whose file the preview shows: of the run asked for (run_id: ID, or ID.SUB a point of a run
    of several: that one), else the first copied back; a point of code (the value being written: its file is that
    code's) before the others."""
    rid, _, sub = str(run_id if run_id is not None else "").partition(".")
    mine = [r for r in rows if rid.isdigit() and r["id"] == int(rid)] or [r for r in rows if Path(r["local"]).is_dir()]
    fits = lambda r: not code or json.loads(r["point"] or "{}").get("code", code) == code  # noqa: E731
    return next((r for r in mine if sub.isdigit() and r.get("sub") == int(sub)), None) or next(
      (r for r in mine if fits(r)), None) or next(iter(mine), None)

  def process_preview(self, name, post, run_id=None, file=None, every=False, rel=None, heads=None, trial=False,
                      target=None, reps=None, code=None, outdated=False) -> dict:
    """The study's post-processing as on the page (post: extract, derive, combine), tried on its finished runs' copied-
    back files (the first 200): {runs: [{id, target, slug, rep, state, values,
    metrics, derived, problems}], total, file: the file of a run, with where each text pattern matches, summary, axes,
    columns: {each file of heads (those CSV values read): {rel, run, cols: [[name, first value]]}}}. every:
    all the runs (up to 5000), no file (tab Plot). In a process of its own, stopped after a while (a pattern that takes
    too long). trial: on the trial runs. target: those of one target only (targets: the finished runs of each).
    outdated: real runs not as they would run now too (default: only those that are; each run's why: outdated). reps
    (a study with warm-up repeats): "repeats" (default: without the warm-up ones, as summary.csv), "warmup" (those
    only) or "both"; the summary of the page combines those."""
    s = self.study(name, trial)
    targets = {}
    extract = check_extract(extract_from_form(post.get("extract") or []), "values taken")
    derive = check_derive(derive_from_form(post.get("derive") or []), "derived columns")
    check_columns(extract, derive, s.codes, "Post-process")
    combine = str(post.get("combine") or "")
    only, leave_out = str(post.get("only") or "").split(), [str(x) for x in post.get("leave_out") or []]
    stub = type("Post", (), {"extract": extract, "derive_cols": derive, "warmup": s.warmup, "output_paths": s.output_paths, "hook": s.hook,
                             "axis_names": s.axis_names, "extract_stale": s.stale_extract(extract)})()
    name_of = str(file or "stdout")
    cur = self.run_currency(s) or {}  # (real runs: why each is not as it would run now; a point the study no longer has)
    why = lambda x: (cur.get(x["id"]) or {}).get("outdated") or ([f"{x['point_slug']} is no longer one of the study's points"] if x.get(  # noqa: E731
      "point_slug") and (cur.get(x["id"]) or {}).get("subs") is not None and x["point_slug"] not in cur[x["id"]]["subs"] else [])
    rows = [dict(x, local=str(self.local_run_dir(s, r)), warm=is_warm(r), outdated=why(x)) for r in self.q(
      f"SELECT * FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))}) ORDER BY target, slug, rep", (s.key, *FINAL))
      for x in point_rows(r)]  # (a run of several points: a row per point)
    n_old, warm_any = sum(1 for r in rows if r["outdated"]), any(r["warm"] for r in rows)
    if not outdated:
      rows = [r for r in rows if not r["outdated"]]
    if reps in ("warmup", "both") and any(r["warm"] for r in rows):  # (the warm-up runs too, or only: combined like the others)
      rows = [r for r in rows if reps == "both" or r["warm"]]
    elif not every:
      rows = [r for r in rows if not r["warm"]]
    for r in rows:
      targets[r["target"]] = targets.get(r["target"], 0) + 1
    if target in targets:
      rows = [r for r in rows if r["target"] == target]
    total, rows = len(rows), rows[:5000 if every else 200]
    pick = None if every else self.preview_pick(rows, run_id, code or next(
      (e.get("code") for e in extract if (e.get("file") or "stdout") == name_of and e.get("code")), None))

    shas, vers = {}, self.history_ids("studies", split_key(s.name)[0])["ids"]

    def commit_of(r):  # (the commit its build is of; of a run of several builds: CODE:SHA of each)
      ids = [(c, b) for c, b in json.loads(r.get("builds") or "{}").items() if b] or ([("", r["build"])] if r.get("build") else [])
      for _, b in ids:
        if b not in shas:
          shas[b] = (self.q("SELECT sha FROM builds WHERE id=?", (b,)) or [{"sha": None}])[0]["sha"]
      return " ".join((f"{c}:" if len(ids) > 1 else "") + shas[b][:10] for c, b in ids if shas[b]) or None
    rows = [dict(r, commit=commit_of(r), version=vers.get(str(r.get("settings"))) if r.get("settings") is not None else None) for r in rows]

    def work():
      out = []
      for r in rows:
        values, local = {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}, Path(r["local"])  # (and the computed values)
        metrics, problems = extract_metrics(stub, local, values, point_dir_of(r)) if local.is_dir() else ({}, ["its files are not copied back"])
        derived, more = derive_values(derive, row_env(values, metrics, r))
        ps = r.get("point_slug") or r["slug"]  # (a point of a run of several: its own; the run's in run_slug)
        out.append({"id": r["id"], "target": r["target"], "slug": ps, "rep": r["rep"], "state": r["state"], "warm": r.get("warm", False),
                    "outdated": r.get("outdated") or [], "commit": r["commit"], "version": r["version"],
                    "values": values, "metrics": metrics, "derived": derived, "problems": problems + more,
                    "elapsed": r["elapsed"], "node_hours": r["node_hours"], "nnodes": r["nnodes"], "name": run_name(r["target"], ps, r["rep"]),
                    **({"run_slug": r["slug"], "sub": r["sub"]} if r.get("point_slug") else {}),
                    "in": run_selected(only, leave_out, r["target"], ps, r["rep"])})
      shown = None
      if pick:
        local, values = Path(pick["local"]), {**json.loads(pick["point"] or "{}"), **json.loads(pick.get("computed") or "{}")}
        pat = file_pattern(s.output_paths.get(name_of, name_of), values, point_dir_of(pick))
        found = run_files(local, pat)
        shown = {"run": pick["id"], "sub": pick.get("sub"), "name": name_of, "pattern": pat, "files": [str(f.relative_to(local)) for f in found][:200]}
        if found:  # (the one asked for; else the one the first value of the file reads, or the first)
          ex1 = next((e for e in extract if (e.get("file") or "stdout") == name_of), {})
          f0 = next((f for f in found if str(f.relative_to(local)) == rel), None) or (pick_files(found, ex1.get("files", "all")) or found)[0]
          shown["used"] = [str(f.relative_to(local)) for f in pick_files(found, ex1.get("files", "all"))] if ex1 else []
          text = f0.read_text(errors="replace")
          shown.update(rel=str(f0.relative_to(local)), size=len(text), text=text[:300000], spans=[], reads={})
          for e in extract:
            if (e.get("file") or "stdout") != name_of:
              continue
            mine = pick_files(found, e.get("files", "all"))
            shown["reads"][e["name"]] = [str(f.relative_to(local)) for f in mine]
            reads = f0 in mine  # (a file of the pattern it does not read: all faint)
            if e.get("how") == "csv":  # (its column: the header cell, and each value; those used)
              hspan, cells = csv_cells(e, shown["text"], values)
              mt = e.get("match", "last")
              used = {mt} if isinstance(mt, int) else {"first": {0}, "last": {len(cells) - 1}}.get(mt, set(range(len(cells))))
              used = used if reads else set()
              if hspan:
                shown["spans"].append({"name": e["name"], "s": hspan[0], "e": hspan[1], "used": False, "g": None, "head": True})
              for k, (a, b) in enumerate(cells[:5000]):  # (the column faint, the value(s) taken strong)
                shown["spans"].append({"name": e["name"], "s": a, "e": b, "used": k in used, "g": [a, b] if k in used else None})
              continue
            if e.get("how", "regex") != "regex":
              continue
            rx = re.compile(e["regex"], re.M)
            g = regex_group(e, rx)
            ms = [m for m in itertools.islice(rx.finditer(shown["text"]), 500) if m.group(g) is not None]
            mt = e.get("match", "last")
            used = {mt} if isinstance(mt, int) else {"first": {0}, "last": {len(ms) - 1}}.get(mt, set(range(len(ms))))
            used = used if reads else set()
            for i, m in enumerate(ms):
              shown["spans"].append({"name": e["name"], "s": m.start(), "e": m.end(), "used": i in used,
                                     "g": list(m.span(g)) if g else None})
      columns = {}
      for h in (heads or [])[:20] if pick else []:  # (the columns a CSV value can read: of the file it reads, in the run shown)
        local, values = Path(pick["local"]), {**json.loads(pick["point"] or "{}"), **json.loads(pick.get("computed") or "{}")}
        found = run_files(local, file_pattern(s.output_paths.get(str(h), str(h)), values, point_dir_of(pick)))
        if found:
          try:
            with open(found[0], errors="replace") as fh:
              cols = csv_columns(fh.read(65536))
          except OSError:
            continue
          columns[str(h)] = {"rel": str(found[0].relative_to(local)), "run": pick["id"], "cols": cols[:500]}
      summary = None
      if combine and out and not every:
        summary = list(csv.reader(io.StringIO(summary_csv(stub, [dict(x, metrics={**x["metrics"], **x["derived"]}, warm=False) for x in out if x["in"]], combine))))
      return {"runs": out, "total": total, "file": shown, "summary": summary, "axes": s.axis_names(), "warmup": s.warmup or int(warm_any),
              "outdated": n_old,
              "same_file": [{k: x[k] for k in ("name", "code", "pattern", "why")} for x in s.same_file_values(extract)],
              "columns": columns, "targets": targets, "target": target if target in targets else None}
    return run_limited(work, 6)

  def output_matches(self, name, outputs, remote=False, run_id=None) -> dict:
    """What the output files' paths (as typed: [{name, path}]) match in a run of the study (run_id; default: the last
    finished): in its files copied back, or (remote) in its directory on the machine (what a path copies back once it
    is saved; a running run's too). {run: {id, name, state}, runs: those that can be picked (the last 200), where,
    matches: {name: [{name, size}]}, errors: {name: why}, big: the size warned about}."""
    s = self.study(name)
    views = {s.key: s, s.name + TRIAL: self.trial_view(s)}  # (a trial run's files: in trial/runs)
    states = ("completed", "failed", "timeout", "cancelled") + (("running",) if remote else ())
    rows = [r for r in self.q(f"SELECT * FROM runs WHERE study IN (?, ?) AND state IN ({','.join('?' * len(states))}) "
                              "ORDER BY COALESCE(finished, started, 0) DESC, id DESC LIMIT 200", (name, name + TRIAL, *states))]
    rows = [r for r in rows if remote and r["run_dir"] or not remote and self.local_run_dir(views[r["study"]], r).is_dir()]
    nm = lambda r: run_name(r["target"], r["slug"], r["rep"]) + (" (trial)" if r["study"] != name else "")  # noqa: E731
    out = {"run": None, "runs": [{"id": r["id"], "name": nm(r), "state": r["state"]} for r in rows],
           "where": "on the machine" if remote else "copied back", "matches": {}, "errors": {}, "big": BIG_FILE}
    if not rows:
      return out
    r = next((x for x in rows if run_id is not None and str(x["id"]) == str(run_id)), rows[0])
    out["run"] = {"id": r["id"], "name": nm(r), "state": r["state"], "last": r is rows[0]}
    values = {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}
    if remote:
      text = self.machine(r["target"]).sh(f"cd {shlex.quote(r['run_dir'])} 2>/dev/null && find . -type f -printf '%s\\t%P\\n' 2>/dev/null | head -20000; true",
                                          timeout=60).decode("utf-8", "replace")
      have = [(n, int(z)) for z, _, n in (ln.partition("\t") for ln in text.splitlines()) if z.isdigit() and n]
    else:
      local = self.local_run_dir(views[r["study"]], r)
      have = [(f.relative_to(local).as_posix(), f.stat().st_size) for f in local.rglob("*") if f.is_file()]
    for o in outputs or []:
      n, path = str(o.get("name") or "").strip() or str(o.get("path") or "").strip(), str(o.get("path") or "").strip()
      if not path:
        continue
      try:
        rx = glob_re(file_pattern(check_path(path, "the path"), values, point_dir_of(r)))
      except ValueError as e:
        out["errors"][n] = str(e)
        continue
      out["matches"][n] = sorted(({"name": f, "size": z} for f, z in have if path_matches(rx, f, path)),
                                 key=lambda x: x["name"])[:500]
    return out

  def study_shared(self, name, delete=None) -> dict:
    """The study's shared directories ({shared_dir}) on each of its machines, with their sizes: {machines: [{machine,
    dir, dirs: [{path (in it), kb, depth}], error}]}. delete: {machine, paths}: those removed first (and then listed
    anew); not while the study has runs under way on that machine."""
    s = self.study(name)
    q, machines = shlex.quote, list(dict.fromkeys(base_of(t) for c in s.codes for ts in s.targets_of[c].values() for t in ts))
    if delete:
      mname, paths = str(delete.get("machine") or ""), [str(p) for p in delete.get("paths") or []]
      if mname not in machines:
        raise ValueError(f"{mname}: not a machine of the study")
      bad = [p for p in paths if not p or p.startswith(("/", "-")) or ".." in Path(p).parts or p in (".", "./")]
      if bad or not paths:
        raise ValueError(f"not a shared directory of the study: {', '.join(bad) or '(none)'}")
      busy = [r for r in self.q(f"SELECT target FROM runs WHERE study IN (?, ?) AND state IN ({','.join('?' * len(UNDER_WAY))})",
                                (name, name + TRIAL, *UNDER_WAY)) if base_of(r["target"]) == mname]
      if busy:
        raise ValueError(f"{name} has {len(busy)} run(s) under way on {mname}: they may use it (cancel them, or wait)")
      m = self.machine(mname)
      d = f"{self.root(m)}/studies/{s.name}/shared"
      m.sh(f"cd {q(d)} && rm -rf -- {' '.join(q(p) for p in paths)}", timeout=600)
      log.info(f"study {name}: shared directories removed on {mname}: {', '.join(paths)}")
    out = []
    for mname in machines:
      e = {"machine": mname, "dirs": []}
      try:
        m = self.machine(mname)
        e["dir"] = d = f"{self.root(m)}/studies/{s.name}/shared"
        text = m.sh(f"cd {q(d)} 2>/dev/null || exit 0; du -k --max-depth=3 . 2>/dev/null | head -3000", timeout=120).decode("utf-8", "replace")
        for ln in text.splitlines():
          kb, _, p = ln.partition("\t")
          p = p.removeprefix("./")
          if kb.isdigit() and p and p != ".":
            e["dirs"].append({"path": p, "kb": int(kb), "depth": p.count("/") + 1})
        e["dirs"].sort(key=lambda x: x["path"])
      except Exception as x:  # (a machine not reachable: said, the others listed)
        e["error"] = str(x)
      out.append(e)
    return {"machines": out}

  def study_trials(self, name, delete=None) -> dict:
    """The study's trial data: the trial (its runs, their files copied back and results in trial/, their directories on
    each machine, <root>/studies/NAME/trial) and its kept trials (trial/kept/K: here only), with sizes: {runs,
    under_way, local: {dir, kb}, machines: [{machine, dir, kb, error}], kept: [{k, at, why, runs, kb, dir}]}. delete:
    True: all of it; or a list of "trial" (the trial: not its kept ones) and "kept:K": those removed first (not the
    trial while runs of it are under way); a machine not reached keeps its directory (said; Delete again later)."""
    s = self.study(name)
    q, key = shlex.quote, s.name + TRIAL
    rows = self.q("SELECT target, state FROM runs WHERE study=?", (key,))
    machines = list(dict.fromkeys([base_of(t) for c in s.codes for ts in s.targets_of[c].values() for t in ts] + [base_of(r["target"]) for r in rows]))
    local = s.dir / "trial"
    errors = {}
    if delete:
      which = {"trial", *(f"kept:{x['k']}" for x in self.kept_trials(s))} if delete is True else {str(x) for x in delete}
      bad = [w for w in which if w != "trial" and kept_of(w) is None]
      if bad:
        raise ValueError(f"{', '.join(bad)}: not a trial of {name} (trial, kept:K)")
      if "trial" in which:
        busy = [r for r in rows if r["state"] in UNDER_WAY]
        if busy:
          raise ValueError(f"{len(busy)} trial run(s) of {name} are under way: cancel them first (or wait)")
        for mname in machines:
          try:
            m = self.machine(mname)
            m.sh(f"rm -rf -- {q(self.root(m) + '/studies/' + s.name + '/trial')}", timeout=600)
          except Exception as e:  # (not reached: its directory stays, said)
            errors[mname] = f"not deleted: {e}"
        with self.lock:
          self.x("DELETE FROM arrays WHERE study=? OR id IN (SELECT array FROM runs WHERE study=?)", (key, key))
          self.x("DELETE FROM runs WHERE study=?", (key,))
          self.x("DELETE FROM settings WHERE key=?", (f"trial:{s.name}",))
        for d in ("runs", "results"):
          shutil.rmtree(local / d, ignore_errors=True)
        rows = []
      for w in sorted(which - {"trial"}):
        k = kept_of(w)
        with self.lock:
          self.x("DELETE FROM runs WHERE study=?", (f"{s.name}{KEPT}{k}",))
        shutil.rmtree(local / "kept" / str(k), ignore_errors=True)
      for d in (local / "kept", local):  # (left empty: away)
        with contextlib.suppress(OSError):
          d.rmdir()
      log.info(f"study {name}: trial data deleted: {', '.join(sorted(which))}" + (f" ({'; '.join(f'{k}: {v}' for k, v in errors.items())})" if errors else ""))
      self.changed()
    kb = sum(dir_kb(local / d) for d in ("runs", "results"))
    out = []
    for mname in machines:
      e = {"machine": mname, "kb": None}
      try:
        m = self.machine(mname)
        e["dir"] = d = f"{self.root(m)}/studies/{s.name}/trial"
        text = m.sh(f"[ -d {q(d)} ] && du -sk {q(d)} 2>/dev/null; true", timeout=120).decode("utf-8", "replace").split()
        e["kb"] = int(text[0]) if text and text[0].isdigit() else None
      except Exception as x:
        e["error"] = str(x)
      if mname in errors:
        e["error"] = errors[mname] + (f"; {e['error']}" if e.get("error") else "")
      out.append(e)
    kept = [{**x, "dir": str(local / "kept" / str(x["k"]))} for x in self.kept_trials(s, sizes=True)]
    return {"runs": len(rows), "under_way": sum(r["state"] in UNDER_WAY for r in rows), "deleted": bool(delete),
            "local": {"dir": str(local), "kb": kb}, "machines": out, "kept": kept}

  def move_runs(self, name, ids: list[int], to: str) -> dict:
    """Runs of the study that ended made runs of the other side: to "real", trial runs (of the trial now or a kept
    trial) real runs, each the next repeat of its point there; to "trial", real runs trial runs of the trial now, each
    the first repeat of its point free there. Each keeps its id, state, values, log and warm-up flag; its files copied
    back move along, its directory on the machine too (a kept trial's: only its files here, that directory is the
    trial's now). A run whose directory there cannot move stays as it is (said). The results of both written anew.
    {moved: [{id, from, to, rep}], errors: [text]}."""
    if to not in ("real", "trial"):
      raise ValueError(f"move to real or trial, not {to!r}")
    s = self.study(name)
    s = s.base or s
    real, trial = self.study(s.name), self.trial_view(s)
    dest = real if to == "real" else trial
    froms = (lambda k: k == trial.key or k.startswith(s.name + KEPT)) if to == "real" else (lambda k: k == real.key)
    want = {int(x) for x in ids or []}
    if not want:
      raise ValueError("no runs to move")
    q = shlex.quote
    with self.lock:
      rows = self.q(f"SELECT * FROM runs WHERE id IN ({','.join('?' * len(want))})", tuple(want))
      bad = [r for r in rows if not froms(r["study"])]
      if bad or len(rows) < len(want):
        raise ValueError(f"{len(want) - len(rows) + len(bad)} of the runs: not {'trial' if to == 'real' else 'real'} runs of {s.name}")
      busy = [r for r in rows if r["state"] not in FINAL or r["copying"]]
      if busy:
        raise ValueError(f"{len(busy)} of the runs have not ended (or their files are being copied back): cancel them first, or wait")
      taken = defaultdict(set)  # ((target, pkey): the repeats there)
      for x in self.q("SELECT target, pkey, rep FROM runs WHERE study=?", (dest.key,)):
        taken[(x["target"], x["pkey"])].add(x["rep"])
      plan = []
      for r in sorted(rows, key=lambda r: (r["target"], r["pkey"], r["rep"], r["id"])):
        reps = taken[(r["target"], r["pkey"])]
        rep = max(reps, default=0) + 1 if to == "real" else next(i for i in itertools.count(1) if i not in reps)
        reps.add(rep)
        plan.append((r, rep))
    moved, errors, gone = [], [], set()  # (gone: ids not moved)
    for t in dict.fromkeys(r["target"] for r, _ in plan):  # (their directories on the machine, each machine at once)
      here = [(r, rep) for r, rep in plan if r["target"] == t]
      mv = [(r, rep) for r, rep in here if r["run_dir"] and KEPT not in r["study"]]
      if not mv:
        continue
      try:
        m = self.machine(t)
        top = f"{self.root(m)}/studies/{s.name}/"
        lines = ["mv1() {", '  [ -d "$1" ] || { echo "none $3"; return; }',
                 '  if [ -e "$2" ]; then [ "$4" = 1 ] && rm -rf -- "$2" || { echo "there $3"; return; }; fi',  # (the trial's: a directory no run has)
                 '  mkdir -p -- "$(dirname -- "$2")" && mv -- "$1" "$2" && { rmdir -- "$(dirname -- "$1")" 2>/dev/null; echo "ok $3"; } || echo "failed $3"', "}"]
        for r, rep in mv:
          if not r["run_dir"].startswith(top) or "/../" in r["run_dir"]:
            raise ValueError(f"{r['run_dir']}: not in the study's directory there")
          new = f"{top}{dest.remote}runs/{run_dir_name(t)}/{r['slug']}/r{rep}"
          lines.append(f"mv1 {q(r['run_dir'])} {q(new)} {r['id']} {int(to == 'trial')}")
        out = m.sh("\n".join(lines) + "\ntrue\n", timeout=600).decode("utf-8", "replace")
        said = dict(reversed(ln.split(" ", 1)) for ln in out.split("\n") if " " in ln)
        for r, rep in mv:
          how = said.get(str(r["id"]))
          if how == "there":
            errors.append(f"run {r['id']}: {top}{dest.remote}runs/{run_dir_name(t)}/{r['slug']}/r{rep} is already on {base_of(t)}: not moved")
          elif how not in ("ok", "none"):
            errors.append(f"run {r['id']}: its directory on {base_of(t)} could not move ({how or 'no answer'}): not moved")
          else:
            continue
          gone.add(r["id"])
      except Exception as e:  # (not reached: those runs stay as they are)
        errors.append(f"{base_of(t)}: {e}: its runs not moved")
        gone.update(r["id"] for r, _ in mv)
    views, arrays = {}, {}
    for r, rep in plan:
      if r["id"] in gone:
        continue
      src = views.setdefault(r["study"], self.study(r["study"]))
      m_root = None
      try:
        m_root = self.root(self.machine(r["target"]))
      except Exception:  # (a machine no longer configured: its directory as it was)
        pass
      new_dir = f"{m_root}/studies/{s.name}/{dest.remote}runs/{run_dir_name(r['target'])}/{r['slug']}/r{rep}" if m_root else r["run_dir"]
      env = json.loads(r["run_env"] or "{}")
      if env:
        env.setdefault("ran_rep", r["rep"])  # (the repeat it ran as: what its job script had, for outdated)
      old_local, new_row = self.local_run_dir(src, r), {**dict(r), "rep": rep}
      new_local = self.local_run_dir(dest, new_row)
      with self.lock:
        if r["array"] and r["array"] not in arrays:  # (its array: the side's own, gone with the side's runs)
          a = self.one("SELECT * FROM arrays WHERE id=?", (r["array"],)) if self.q("SELECT 1 FROM arrays WHERE id=?", (r["array"],)) else None
          if a:
            cols = [k for k in a.keys() if k not in ("id", "study")]
            arrays[r["array"]] = self.x(f"INSERT INTO arrays (study, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})",
                                        (dest.key, *[a[k] for k in cols]))[0]
        n = self.x(f"UPDATE runs SET study=?, rep=?, run_dir=?, run_env=?, array=? WHERE id=? AND study=? AND state IN ({','.join('?' * len(FINAL))})",
                   (dest.key, rep, new_dir, json.dumps(env) if env else r["run_env"], arrays.get(r["array"], r["array"]), r["id"], r["study"], *FINAL))[1]
      if not n:
        errors.append(f"run {r['id']}: changed meanwhile: not moved")
        continue
      if old_local.is_dir():
        shutil.rmtree(new_local, ignore_errors=True)  # (the trial's: files of a run no longer there)
        new_local.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(old_local, new_local)
        for d in (old_local.parent, old_local.parent.parent):
          with contextlib.suppress(OSError):
            d.rmdir()
      moved.append({"id": r["id"], "from": r["study"], "to": dest.key, "rep": rep})
    for v in [*views.values(), dest] if moved else []:
      try:
        self.write_results(v)
      except Exception as e:
        log.warning(f"study {v.key}: results not rewritten: {e}")
    if moved:
      log.info(f"study {s.name}: {len(moved)} run(s) made {to} runs" + (f" ({'; '.join(errors)})" if errors else ""))
      self.changed()
    return {"moved": moved, "errors": errors}

  def runs_kept(self, name, delete=None) -> dict:
    """The study's real runs kept that are not under way, with what each takes: {runs: [{id, target, slug, rep, state,
    warm, outdated: why it is not as it would run now, npoints, kb: its files copied back, remote_kb: its directory on
    the machine}], machines: [{machine, error}]}. delete: [run ids]: those deleted first, each as reset_run (its
    directory on the machine, its files copied back, its row in the results and its state; the shared directory
    stays), one command per machine, the results written anew once; deleted: how many. A machine not reached keeps
    their directories (said)."""
    s = self.study(name)
    if s.trial:
      raise ValueError("trial runs: Delete trial data")
    q = shlex.quote
    errors = {}

    def rows_of():
      return self.q(f"SELECT * FROM runs WHERE study=? AND state NOT IN ({','.join('?' * len(UNDER_WAY))}) ORDER BY target, slug, rep",
                    (s.key, *UNDER_WAY))
    n = 0
    if delete:
      ids = {int(x) for x in delete}
      rows = [r for r in rows_of() if r["id"] in ids]
      if len(rows) < len(ids):
        raise ValueError(f"{len(ids) - len(rows)} of the runs: not runs of {name}, or under way (cancel them first)")
      for t in dict.fromkeys(r["target"] for r in rows):
        dirs = [r["run_dir"] for r in rows if r["target"] == t and r["run_dir"]]
        if not dirs:
          continue
        try:
          m = self.machine(t)
          top = f"{self.root(m)}/studies/{s.name}/"
          bad = [d for d in dirs if not d.startswith(top) or "/../" in d]
          if bad:
            raise ValueError(f"{bad[0]}: not in the study's directory there")
          for i in range(0, len(dirs), 200):  # (and each one's point directory, if empty now)
            part = " ".join(q(d) for d in dirs[i:i + 200])
            m.sh(f"rm -rf -- {part}; for d in {part}; do rmdir -- \"$(dirname -- \"$d\")\" 2>/dev/null; done; true", timeout=600)
        except Exception as e:  # (not reached: their directories stay there, said; deleted here anyway)
          errors[base_of(t)] = f"their directories there stay: {e}"
      for r in rows:
        local = self.local_run_dir(s, r)
        shutil.rmtree(local, ignore_errors=True)
        for d in (local.parent, local.parent.parent):
          with contextlib.suppress(OSError):
            d.rmdir()
      with self.lock:
        self.x(f"DELETE FROM runs WHERE id IN ({','.join('?' * len(rows))}) AND state NOT IN ({','.join('?' * len(UNDER_WAY))})",
               (*[r["id"] for r in rows], *UNDER_WAY))
      n = len(rows)
      try:
        self.write_results(s)
      except Exception as e:
        log.warning(f"study {s.name}: results not rewritten: {e}")
      log.info(f"study {name}: {n} run(s) deleted" + (f" ({'; '.join(f'{k}: {v}' for k, v in errors.items())})" if errors else ""))
      self.changed()
    rows, cur = rows_of(), self.run_currency(s) or {}
    there = {}
    for t in dict.fromkeys(r["target"] for r in rows):
      dirs = [r["run_dir"] for r in rows if r["target"] == t and r["run_dir"]]
      try:
        m = self.machine(t)
        for i in range(0, len(dirs), 200):
          text = m.sh(f"du -sk -- {' '.join(q(d) for d in dirs[i:i + 200])} 2>/dev/null; true", timeout=300).decode("utf-8", "replace")
          for line in text.splitlines():
            kb, _, d = line.partition("\t")
            if kb.strip().isdigit():
              there[(t, d)] = int(kb)
      except Exception as e:
        errors.setdefault(base_of(t), str(e))
    out = [{"id": r["id"], "target": r["target"], "slug": r["slug"], "rep": r["rep"], "state": r["state"], "warm": is_warm(r),
            "outdated": (cur.get(r["id"]) or {}).get("outdated") or [], "npoints": len(json.loads(r["points"])) if r["points"] else None,
            "kb": dir_kb(self.local_run_dir(s, r)), "remote_kb": there.get((r["target"], r["run_dir"]))} for r in rows]
    return {"runs": out, "deleted": n, "machines": [{"machine": k, "error": v} for k, v in errors.items()]}

  def captured_files(self, name) -> dict:
    """The files each output file's path captured in the study's finished runs (copied back): {files: {output: [{name,
    runs: in how many}]}, runs: how many runs were looked at}. For Post-process: a value is read from one of them."""
    s = self.study(name)
    views = {s.key: s, s.name + TRIAL: self.trial_view(s)}
    rows = self.q(f"SELECT * FROM runs WHERE study IN (?, ?) AND state IN ({','.join('?' * len(FINAL))}) ORDER BY id DESC LIMIT 1000",
                  (name, name + TRIAL, *FINAL))
    seen = {o["name"]: {} for o in s.outputs}
    n = 0
    for r in rows:
      local = self.local_run_dir(views[r["study"]], r)
      if not local.is_dir():
        continue
      n += 1
      values = {**json.loads(r["point"] or "{}"), **json.loads(r.get("computed") or "{}")}
      have = [f.relative_to(local).as_posix() for f in local.rglob("*") if f.is_file()]
      for o in s.outputs:
        pat = file_pattern(o["path"], values, point_dir_of(r))
        rx = glob_re(pat)
        for f in have:
          if path_matches(rx, f, pat):
            seen[o["name"]][f] = seen[o["name"]].get(f, 0) + 1
    return {"runs": n, "files": {k: [{"name": f, "runs": c} for f, c in sorted(v.items())][:300] for k, v in seen.items()}}

  def form_to_change(self, name) -> dict:
    """The study's form, to change a part of it and save it: not one whose study.toml does not read (its form is empty:
    saving it would lose the rest)."""
    sf = self.study_form(name)
    if sf["toml_error"]:
      raise ValueError(f"{sf['toml_error']}: put it right first (Settings → TOML)")
    return sf["form"]

  def save_post(self, name, post) -> dict:
    """The study's post-processing (values taken, derived columns, repeats combined) saved; the results anew."""
    form = self.form_to_change(name)
    form.update(extract=post.get("extract") or [], derive=post.get("derive") or [], combine=str(post.get("combine") or ""),
                only=str(post.get("only") or ""), leave_out=list(post.get("leave_out") or []))
    return self.save_study(name, form, origin="post-process")

  def save_plots(self, name, plots, show_repeats=None) -> dict:
    """The study's plots (tab Plot) saved into its study.toml, with show_repeats if given (the runs the plots, results and
    Post-process use; the results stay as they are)."""
    form = self.form_to_change(name)
    form["plots"] = list(plots or [])
    if show_repeats is not None:
      form["show_repeats"] = show_repeats
    return self.save_study(name, form, results=False, origin="plots")

  def keep_files(self, s: Study, local: Path, under: str, rels, keep: set, point_dir: str | None = None):
    """A run's files kept whole (rels: a path in its copied-back directory, or a list) into the results folder, under
    under/ (a hard link where it can, else a copy; one already there and the same: left): their paths there. point_dir:
    the point's directory in the run's (under/ is the point's already: a file in it without it)."""
    def one(rel):
      src = local / rel
      if point_dir and rel.startswith(point_dir + "/"):
        rel = rel[len(point_dir) + 1:]
      dest = s.results_dir / under / rel
      keep.add(dest)
      try:
        if dest.exists() and (os.path.samefile(src, dest) or (dest.stat().st_size, int(dest.stat().st_mtime))
                                                               == (src.stat().st_size, int(src.stat().st_mtime))):
          return f"{under}/{rel}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.tmp")
        tmp.unlink(missing_ok=True)
        try:
          os.link(src, tmp)
        except OSError:
          shutil.copy2(src, tmp)
        tmp.replace(dest)
      except OSError as e:
        log.warning(f"study {s.name}: {src} not kept in the results: {e}")
      return f"{under}/{rel}"
    return [one(x) for x in rels] if isinstance(rels, list) else one(rels)

  # actions
  def cancel_study(self, name, slugs=None, on=None, trial=False, ids=None) -> int:
    """Cancel the study's runs that are under way (only those of the points slugs): waiting ones at once, submitted
    ones with scancel (Slurm) or by the shell launcher (not started: skipped; the running one: the whole array)."""
    rows = self.q("SELECT runs.*, arrays.launcher, arrays.jobdir FROM runs LEFT JOIN arrays ON arrays.id = runs.array "
                  f"WHERE runs.study=? AND runs.state IN ({','.join('?' * len(UNDER_WAY))})", (name + (TRIAL if trial else ""), *UNDER_WAY))
    rows = [r for r in rows if (not slugs or r["slug"] in slugs) and on_target(r["target"], on) and (not ids or r["id"] in ids)]
    by_machine = defaultdict(list)
    n = 0
    for r in rows:
      if r["state"] in ("waiting", "submitting"):
        n += self.x("UPDATE runs SET state='cancelled', finished=?, error='cancelled before it was submitted' WHERE id=? "
                    "AND state IN ('waiting', 'submitting')", (time.time(), r["id"]))[1]
      else:
        by_machine[base_of(r["target"])].append(r)
    q = shlex.quote
    for mname, rs in by_machine.items():
      m = self.machine(mname)
      cmds, slurm = [], [r["job"] for r in rs if r["launcher"] == "slurm"]
      if slurm:  # (and the mark: gone from squeue without sacct saying how, it counts as cancelled)
        cmds.append(f"scancel {' '.join(q(j) for j in slurm)}")
        cmds += [f"[ -d {q(r['run_dir'])} ] && touch {q(r['run_dir'])}/shipyard.cancel" for r in rs if r["launcher"] == "slurm" and r["run_dir"]]
      arrays = defaultdict(list)
      for r in rs:
        if r["launcher"] == "shell":
          arrays[r["array"]].append(r)
          cmds.append(f"touch {q(r['run_dir'])}/shipyard.cancel")
      for aid, ars in arrays.items():
        left = self.q("SELECT COUNT(*) AS n FROM runs WHERE array=? AND state IN ('pending', 'running')", (aid,))[0]["n"]
        if any(r["state"] == "running" for r in ars) or left == len(ars):
          cmds.append(f"touch {q(ars[0]['jobdir'])}/runner/cancel")
      m.sh("\n".join(cmds) + "\ntrue\n", timeout=60)
      n += len(rs)
      self._run_poll_at = {**getattr(self, "_run_poll_at", {}), mname: 0}
    self.changed()
    return n

  def run_source(self, r) -> dict | None:
    """What to source on the machine for a run's environment (as its job had it before the launch): {lines (its
    shipyard.env.sh), uenv (the command starting the uenv it ran in), shared_dir}. None: not submitted (or before
    shipyard.env.sh was written)."""
    rj = json.loads(r["run_env"] or "{}")
    if not r["run_dir"] or r["array"] is None or not rj.get("env_file"):
      return None
    return {"uenv": uenv_start(rj.get("sbatch")), "shared_dir": rj.get("shared_dir"),
            "lines": [f"source {shlex.quote(r['run_dir'] + '/' + ENV_FILE)}"]}

  def reset_run(self, run_id) -> dict:
    """A run back to new, as if never submitted: its directory on the machine, its files copied back, its row in the
    results (and the files kept there) and its state gone. Not while it is under way; the shared directory
    ({shared_dir}, of other runs too) stays. {run, study, trial, error: its directory on the machine not removed}."""
    r = self.one("SELECT * FROM runs WHERE id=?", (int(run_id),))
    if r["state"] in UNDER_WAY:
      raise ValueError(f"run {run_id} is {r['state']}: cancel it first")
    s = self.study(r["study"])
    error = None
    if r["run_dir"] and s.kept is None:  # (a kept trial's run: its directory there is the trial's again, not its own)
      try:
        m = self.machine(r["target"])
        if not r["run_dir"].startswith(f"{self.root(m)}/studies/{s.name}/"):
          raise ValueError(f"{r['run_dir']}: not in the study's directory there")
        d = shlex.quote(r["run_dir"])  # (and its point's directory, if that is empty now)
        m.sh(f"rm -rf -- {d} && rmdir -- \"$(dirname -- {d})\" 2>/dev/null; true", timeout=300)
      except Exception as e:  # (not reached: it stays there, said; reset anyway)
        error = f"its directory on {base_of(r['target'])} stays ({r['run_dir']}): {e}"
    local = self.local_run_dir(s, r)
    shutil.rmtree(local, ignore_errors=True)
    for d in (local.parent, local.parent.parent):  # (the point's and the machine's directories, if empty now)
      with contextlib.suppress(OSError):
        d.rmdir()
    self.x("DELETE FROM runs WHERE id=? AND state NOT IN (" + ",".join("?" * len(UNDER_WAY)) + ")", (r["id"], *UNDER_WAY))
    try:
      self.write_results(s)
    except Exception as e:
      log.warning(f"study {s.name}: results not rewritten: {e}")
    log.info(f"study {r['study']}: run {r['id']} ({r['target']} {r['slug']} r{r['rep']}) reset" + (f"; {error}" if error else ""))
    return {"run": r["id"], "study": s.name, "trial": s.trial, "error": error}

  SHARED_TAB = "@shared/"  # (a file of the run's shared directory, as run_log names it)

  def run_log(self, run_id, nbytes=20000, file=None) -> dict:
    """run_files_log, and the files of the run's shared directory ({shared_dir}, on the machine: shared with other
    runs, never copied back): shared {dir, files [{name, size, text}], error}; file @shared/PATH: the end of that one."""
    shared = file[len(self.SHARED_TAB):] if file and file.startswith(self.SHARED_TAB) else None
    if shared is not None and (not shared or shared.startswith("/") or ".." in Path(shared).parts):
      raise ValueError(f"not a file of the shared directory: {shared}")
    out = self.run_files_log(run_id, nbytes, None if shared is not None else file)
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    sd = json.loads(r["run_env"] or "{}").get("shared_dir")
    if shared is None:  # (its files: browsed, run_ls)
      return out
    if not sd:
      raise NotFound(f"run {run_id} has no shared directory")
    m, q = self.machine(r["target"]), shlex.quote
    cache = getattr(self, "_shared_ls", {})
    hit = cache.get((r["target"], sd))
    if hit and time.time() - hit[0] < 30:  # (the page asks every few seconds)
      out["shared"] = hit[1]
    else:
      e = {"dir": sd, "files": []}
      try:  # (each file: size, whether it is text; at most 300, 4 levels down; how many there are)
        text = m.sh(f"cd {q(sd)} 2>/dev/null || exit 0\necho \"total $(find . -type f 2>/dev/null | wc -l)\"\n"
                    "find . -maxdepth 4 -type f 2>/dev/null | head -300 | while IFS= read -r f; do "
                    "z=$(stat -c %s \"$f\" 2>/dev/null); t=0; [ \"${z:-0}\" -gt 0 ] && grep -Iq . \"$f\" 2>/dev/null && t=1; "
                    "printf '%s\\t%s\\t%s\\n' \"$z\" \"$t\" \"${f#./}\"; done\ntrue\n", timeout=60).decode("utf-8", "replace")
        for ln in text.splitlines():
          if ln.startswith("total ") and ln[6:].strip().isdigit():
            e["total"] = int(ln[6:])
            continue
          z, t, name = (ln.split("\t", 2) + ["", ""])[:3]
          if name and z.isdigit():
            e["files"].append({"name": name, "size": int(z), "text": t == "1"})
        e["files"].sort(key=lambda f: f["name"])
        e["more"] = max(0, e.pop("total", len(e["files"])) - len(e["files"]))  # (past the first 300, or deeper than 4 levels)
      except Exception as x:  # (the machine not reached: said)
        e["error"] = str(x)
      cache[(r["target"], sd)] = (time.time(), e)
      self._shared_ls = cache
      out["shared"] = e
    if shared is not None:
      data = m.sh(f"tail -c {int(nbytes)} {q(sd + '/' + shared)} 2>/dev/null; true", timeout=60)
      size = next((f["size"] for f in out["shared"]["files"] if f["name"] == shared), len(data))
      out.update(file=self.SHARED_TAB + shared, text=data.decode("utf-8", "replace"), cut=size > nbytes)
    return out

  BROWSE_MAX = 2000  # (the entries of a directory a run's file browser lists; more: cut, said)
  BROWSE_FIND = 500  # (the names a search below finds, at most)
  BROWSE_WHERE = {"local": "copied back", "machine": "on the machine", "shared": "the shared directory"}

  def browse_root(self, r, where: str):
    """(the directory, the machine or None) a run's files are browsed in: local, its files copied back; machine, its
    directory there; shared, its shared directory there (a kept trial: copied back only, its directory on the machine is
    the trial's now)."""
    if where == "local":
      return self.local_run_dir(self.study(r["study"]), r), None
    if KEPT in r["study"]:
      raise ValueError("a run of a kept trial: only its files copied back (its directory on the machine is the trial's now)")
    if where == "machine":
      if not r["run_dir"]:
        raise NotFound("it has no directory on the machine yet")
      return r["run_dir"], self.machine(r["target"])
    if where == "shared":
      sd = json.loads(r["run_env"] or "{}").get("shared_dir")
      if not sd:
        raise NotFound("it has no shared directory")
      return sd, self.machine(r["target"])
    raise ValueError(f"where = local, machine or shared, not {where!r}")

  @staticmethod
  def browse_rel(p) -> str:
    """A path in the directory browsed (no absolute one, no ..): '' its top."""
    p = str(p or "").strip().strip("/")
    if p.startswith("~") or ".." in Path(p).parts:
      raise ValueError(f"not a path in the run's directory: {p}")
    return "" if p in ("", ".") else p

  def browse_wheres(self, r) -> list[str]:
    """Where a run's files can be browsed: copied back (there), on the machine, its shared directory."""
    out = []
    try:
      if self.local_run_dir(self.study(r["study"]), r).is_dir():
        out.append("local")
    except (ValueError, NotFound):
      pass
    if KEPT not in r["study"]:
      if r["run_dir"]:
        out.append("machine")
      if json.loads(r["run_env"] or "{}").get("shared_dir"):
        out.append("shared")
    return out

  def run_ls(self, run_id, where=None, rel="", q="", deep=False) -> dict:
    """One directory of a run's files (where: local, machine, shared; default: on the machine while it is under way,
    else copied back): {where, wheres, root, dir, entries [{name, dir, size, mtime, n (a directory's entries), local
    (on the machine: copied back too)}], cut}; q with deep: the names below it that have q in them (name: its path from
    dir), the first BROWSE_FIND."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    wheres = self.browse_wheres(r)
    if not wheres:
      raise NotFound("no files yet: it has no directory on the machine, and nothing was copied back")
    where = where or ("machine" if (r["state"] not in FINAL or r["copying"]) and "machine" in wheres else wheres[0])
    rel = self.browse_rel(rel)
    root, m = self.browse_root(r, where)
    q = str(q or "").strip()
    out = {"where": where, "wheres": wheres, "root": str(root), "dir": rel, "entries": [], "cut": False, "q": q if deep else ""}
    if m is None:
      base = Path(root) / rel
      if not base.is_dir():
        raise NotFound(f"no directory {rel or '.'} {self.BROWSE_WHERE[where]}")
      if deep and q:
        for f in base.rglob("*"):
          if q.lower() in f.name.lower():
            if len(out["entries"]) >= self.BROWSE_FIND:
              out["cut"] = True
              break
            out["entries"].append(self.browse_entry(f, str(f.relative_to(base))))
      else:
        with os.scandir(base) as it:
          for e in it:
            if len(out["entries"]) >= self.BROWSE_MAX:
              out["cut"] = True
              break
            out["entries"].append(self.browse_entry(Path(e.path), e.name))
    else:
      out.update(self.browse_remote(m, r["target"], str(root), rel, q if deep else ""))
      if r["state"] in FINAL and "local" in wheres and where == "machine":  # (each: copied back too, or there only)
        local = self.local_run_dir(self.study(r["study"]), r) / rel
        for e in out["entries"]:
          e["local"] = (local / e["name"]).exists()
    if where == "local":  # (what shipyard did not copy back: made here, changed here)
      self.mark_made_here(r, Path(root), rel, out["entries"])
    if where != "shared":  # (an output file of the study: marked, as in the tabs)
      marks = self.output_of(r, [{"name": f"{rel}/{e['name']}" if rel else e["name"]} for e in out["entries"]])
      for e, x in zip(out["entries"], marks):
        e.update({k: x[k] for k in ("output", "output_path") if k in x})
    out["entries"].sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return out

  @staticmethod
  def browse_entry(p: Path, name: str) -> dict:
    try:
      st, d = p.stat(), p.is_dir()
    except OSError:
      return {"name": name, "dir": False, "size": None, "mtime": None}
    n = None
    if d:
      try:
        n = len(os.listdir(p))
      except OSError:
        pass
    return {"name": name, "dir": d, "size": None if d else st.st_size, "mtime": st.st_mtime, **({"n": n} if d else {})}

  def browse_remote(self, m, target, root, rel, q) -> dict:
    """run_ls on the machine: one find (its entries; a directory's entry count) or a search below; kept 10 s (the page
    asks again while a run is under way)."""
    cache = self.__dict__.setdefault("_browse_ls", {})
    key = (target, root, rel, q)
    hit = cache.get(key)
    if hit and time.time() - hit[0] < 10:
      return hit[1]
    d = shlex.quote(root + ("/" + rel if rel else ""))
    fmt = "-printf '%y\\t%s\\t%T@\\t%P\\n'"
    if q:
      pat = "*" + re.sub(r"([*?\[\]\\])", r"\\\1", q) + "*"
      body = f"find . -mindepth 1 -iname {shlex.quote(pat)} {fmt} 2>/dev/null | head -{self.BROWSE_FIND + 1}"
    else:
      body = (f"find . -mindepth 1 -maxdepth 1 {fmt} 2>/dev/null | head -{self.BROWSE_MAX + 1}; echo '{MARK}'; "
              "find . -mindepth 2 -maxdepth 2 -printf '%h\\n' 2>/dev/null | head -200000 | sort | uniq -c")
    text = m.sh(f"cd {d} 2>/dev/null || {{ echo NODIR; exit 0; }}\n{body}\ntrue\n", timeout=60).decode("utf-8", "replace")
    if text.startswith("NODIR"):
      raise NotFound(f"no directory {rel or '.'} on the machine (any more)")
    listing, _, counts = text.partition(MARK + "\n")
    n = {}
    for ln in counts.splitlines():
      c, _, h = ln.strip().partition(" ")
      if c.isdigit():
        n[h.strip().removeprefix("./")] = int(c)
    entries = []
    for ln in listing.splitlines():
      y, z, t, name = (ln.split("\t", 3) + ["", "", ""])[:4]
      if not name:
        continue
      dd = y == "d"
      entries.append({"name": name, "dir": dd, "size": None if dd else (int(z) if z.isdigit() else None),
                      "mtime": float(t) if re.fullmatch(r"[\d.]+", t) else None, **({"n": n.get(name, 0)} if dd else {})})
    cap = self.BROWSE_FIND if q else self.BROWSE_MAX
    out = {"entries": entries[:cap], "cut": len(entries) > cap}
    cache[key] = (time.time(), out)
    if len(cache) > 200:
      cache.pop(next(iter(cache)))
    return out

  def run_file(self, run_id, where, rel, start=False, nbytes=20000) -> dict:
    """A slice of one of a run's files (run_ls's where): its end (start: its beginning), nbytes of it: {where, path,
    size, cut, text} or, not text, {binary: True, kind (as file says)}."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    rel = self.browse_rel(rel)
    if not rel:
      raise ValueError("which file?")
    nbytes = max(1000, min(int(nbytes), 4_000_000))
    root, m = self.browse_root(r, where)
    out = {"where": where, "path": rel, "start": bool(start)}
    if where != "shared":
      out.update({k: v for k, v in self.output_of(r, [{"name": rel}])[0].items() if k in ("output", "output_path")})
    # (its stdout, stderr not there (yet: a run under way, nothing written): empty, as the log has them)
    empty = {**out, "size": 0, "cut": False, "text": ""} if where != "shared" and rel in ("stdout", "stderr") else None
    if m is None:
      f = Path(root) / rel
      if not f.is_file():
        if empty:
          return empty
        raise NotFound(f"no file {rel} {self.BROWSE_WHERE[where]}")
      size = f.stat().st_size
      with open(f, "rb") as fh:
        head = fh.read(4096)
        if b"\0" in head:
          try:
            kind = subprocess.run(["file", "-b", str(f)], capture_output=True, timeout=10).stdout.decode(errors="replace").strip()
          except (OSError, subprocess.SubprocessError):
            kind = ""
          return {**out, "size": size, "binary": True, "kind": kind[:200]}
        fh.seek(0 if start else max(0, size - nbytes))
        data = fh.read(nbytes)
      return {**out, "size": size, "cut": size > nbytes, "text": data.decode("utf-8", "replace")}
    f = shlex.quote(f"{root}/{rel}")
    text = m.sh(f"f={f}; [ -f \"$f\" ] || {{ echo NOFILE; exit 0; }}\n"
                "z=$(stat -c %s \"$f\"); a=$(head -c 4096 \"$f\" | wc -c); b=$(head -c 4096 \"$f\" | tr -d '\\000' | wc -c)\n"
                "if [ \"$a\" != \"$b\" ]; then echo \"$z bin $(file -b \"$f\" 2>/dev/null | head -c 200)\"; exit 0; fi\n"
                f"echo \"$z text\"; {'head' if start else 'tail'} -c {nbytes} \"$f\"\n", timeout=60)
    first, _, data = text.partition(b"\n")
    first = first.decode("utf-8", "replace")
    if first.startswith("NOFILE") and empty:
      return empty
    if first.startswith("NOFILE") or not first.split(" ", 1)[0].isdigit():
      raise NotFound(f"no file {rel} {self.BROWSE_WHERE[where]}")
    z, kind, rest = (first.split(" ", 2) + ["", ""])[:3]
    if kind == "bin":
      return {**out, "size": int(z), "binary": True, "kind": rest.strip()}
    return {**out, "size": int(z), "cut": int(z) > nbytes, "text": data.decode("utf-8", "replace")}

  def run_file_path(self, run_id, rel) -> Path:
    """A file of a run copied back (to download)."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    rel = self.browse_rel(rel)
    f = self.local_run_dir(self.study(r["study"]), r) / rel
    if not rel or not f.is_file():
      raise NotFound(f"no file {rel} copied back")
    return f

  def run_files_log(self, run_id, nbytes=20000, file=None) -> dict:
    """The end of a run's stdout and stderr, the other text files it wrote (files: name, size), its shipyard_capture
    calls (captures: parse_captures) and, with file, the end of that one: what was collected once it ended, else from its
    machine."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
    out = {"state": r["state"], "stdout": "", "stderr": "", "files": [], "source": self.run_source(r)}
    if file and (file.startswith("/") or ".." in Path(file).parts or file in RESERVED_FILES):
      raise ValueError(f"not a file of the run: {file}")
    if r["state"] in FINAL and not r["copying"]:  # (being copied back: as it is on the machine, until it is here)
      try:
        local = self.local_run_dir(self.study(r["study"]), r)
        for k in ("stdout", "stderr"):
          f = local / k
          if f.exists():
            out[k] = f.read_bytes()[-nbytes:].decode("utf-8", "replace")
        more = {"over": 0, "other": 0, "where": "copied back"}
        files = log_files(local, RUN_FILES_SHOWN, more) if local.is_dir() else []
        out["files"] = self.output_of(r, [{"name": str(f.relative_to(local)), "size": f.stat().st_size} for f in files])
        out["more"] = more  # (the files not shown: text files past the first RUN_FILES_SHOWN, the others)
        if (local / CAPTURES).is_file():  # (shipyard_capture: its calls, each file it wrote)
          out["captures"] = parse_captures((local / CAPTURES).read_text(errors="replace"))
        if out["stdout"] or out["stderr"] or files:
          if file:
            f = local / file
            if not f.is_file():
              raise NotFound(f"{file} was not copied back (collect names the files copied back)")
            data = f.read_bytes()
            out.update(file=file, text=data[-nbytes:].decode("utf-8", "replace"), cut=len(data) > nbytes)
          return out
      except (ValueError, NotFound):
        if file:
          raise
    if not r["run_dir"]:
      return out
    d = shlex.quote(r["run_dir"])
    # (the files, each with its size and whether it is text: not empty, under 50 MB, text (looked at for the first 300 of those))
    ls = ("cd " + d + " 2>/dev/null && find . -type f -printf '%s\\t%P\\n' 2>/dev/null | head -20000 | { k=0; while IFS=$'\\t' read -r z f; do t=0; "
          "if [ \"$z\" -gt 0 ] && [ \"$z\" -lt 52428800 ]; then if [ $k -lt 300 ]; then k=$((k+1)); grep -Iq . \"$f\" 2>/dev/null && t=1; else t=2; fi; fi; "
          "printf '%s\\t%s\\t%s\\n' \"$z\" \"$t\" \"$f\"; done; }")
    tail = f'tail -c {int(nbytes)} {d}/{shlex.quote(file)} 2>/dev/null; ' if file else ""
    text = self.machine(r["target"]).sh(f'tail -c {int(nbytes)} {d}/stdout 2>/dev/null; echo "{MARK}"; '
                                        f'tail -c {int(nbytes)} {d}/stderr 2>/dev/null; echo "{MARK}"; ({ls}); echo "{MARK}"; '
                                        f'tail -c 1000000 {d}/{CAPTURES} 2>/dev/null; echo "{MARK}"; {tail}true', timeout=60).decode("utf-8", "replace")
    out["stdout"], out["stderr"], listing, caps, ftext = (text.split(MARK + "\n", 4) + ["", "", "", ""])[:5]
    if caps.strip():
      out["captures"] = parse_captures(caps)
    files, more = [], {"over": 0, "other": 0, "where": "in its directory on the machine"}
    for ln in listing.splitlines():
      size, t, name = (ln.split("\t", 2) + ["", ""])[:3]
      if not name or not size.isdigit() or name in RESERVED_FILES:
        continue
      if t == "1":
        files.append({"name": name, "size": int(size)})
      elif t == "2":  # (not looked at: past the first 300)
        more["over"] += 1
      else:
        more["other"] += 1
    files.sort(key=lambda f: log_order(f["name"]))
    more["over"] += max(0, len(files) - RUN_FILES_SHOWN)
    out["files"] = self.output_of(r, files[:RUN_FILES_SHOWN])
    out["more"] = more
    if file:
      out.update(file=file, text=ftext, cut=any(f["name"] == file and f["size"] > nbytes for f in files))
    return out

  def output_of(self, r, files: list[dict]) -> list[dict]:
    """A run's files, each that an output file of the study names (Settings → Output; its path filled in with the values
    of the run, of each of its points) with it: output (its name), output_path."""
    try:
      s = self.study(r["study"])
    except Exception:  # (a study that does not load: its files unmarked)
      return files
    pats = []
    for o in s.outputs:
      for p in point_rows(r):
        pat = file_pattern(o["path"], {**json.loads(p.get("point") or "{}"), **json.loads(p.get("computed") or "{}")}, point_dir_of(p))
        pats.append((o, glob_re(pat), pat))
    for f in files:
      o = next((o for o, rx, pat in pats if path_matches(rx, f["name"], pat)), None)
      if o:
        f.update(output=o["name"], output_path=o["path"])
    return files

  def study_runs(self, name, trial=False) -> list[dict]:
    return [dict(self.run_brief(r), target=r["target"], slug=r["slug"], rep=r["rep"], variant=r["variant"],
                 values=json.loads(r["point"] or "{}"))
            for r in self.q("SELECT * FROM runs WHERE study=? ORDER BY target, slug, rep", (name + (TRIAL if trial else ""),))]

  def instances(self, code, machine, variant) -> list[dict]:
    """The studies' builds of a variant on a target (for its cell): commit, last build, studies, last use."""
    rows = self.q("SELECT variant, MAX(id) AS last FROM builds WHERE code=? AND machine=? AND substr(variant, 1, ?)=? "
                  "GROUP BY variant ORDER BY last DESC", (code, machine, len(variant) + 1, variant + "["))
    out = []
    for r in rows:
      commit = split_instance(r["variant"])[2]
      b = self.one("SELECT * FROM builds WHERE id=?", (r["last"],))
      if b["state"] == "pruned":  # (its directories are gone)
        continue
      used = self.q("SELECT study, MAX(COALESCE(submitted, queued)) AS at FROM runs WHERE variant=? AND target=? GROUP BY study",
                    (r["variant"], machine))
      out.append({"variant": r["variant"], "recipe": recipe_id(r["variant"]), "commit": commit, "build": b["id"], "state": b["state"],
                  "finished": b["finished"], "studies": list(dict.fromkeys(split_key(u["study"])[0] for u in used)),
                  "last_used": max([u["at"] or 0 for u in used] + [b["queued"] or 0])})
    return out

  def stale_instances(self, name, days) -> set[str]:
    """(prune) The study builds on machine name no study has used for days (their directories may go)."""
    cutoff = time.time() - days * 86400
    out = set()
    for r in self.q("SELECT DISTINCT code, machine, variant FROM builds WHERE variant LIKE '%[%'"):
      if base_of(r["machine"]) != name:
        continue
      if self.q(f"SELECT 1 FROM builds WHERE code=? AND machine=? AND variant=? AND state IN ({','.join('?' * len(ACTIVE))})",
                (r["code"], r["machine"], r["variant"], *ACTIVE)):
        continue
      if self.q(f"SELECT 1 FROM runs WHERE target=? AND variant=? AND state IN ({','.join('?' * len(UNDER_WAY))})",
                (r["machine"], r["variant"], *UNDER_WAY)):
        continue
      last = max([x["t"] or 0 for x in self.q("SELECT MAX(COALESCE(finished, submitted, queued)) AS t FROM runs WHERE target=? "
                                              "AND variant=?", (r["machine"], r["variant"]))]
                 + [x["t"] or 0 for x in self.q("SELECT MAX(COALESCE(finished, queued)) AS t FROM builds WHERE code=? AND "
                                                "machine=? AND variant=?", (r["code"], r["machine"], r["variant"]))])
      if last < cutoff:
        out.add((r["code"], r["machine"], r["variant"]))
    return out

