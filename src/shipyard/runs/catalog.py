"""The studies the configuration registers, the trials kept, creating, saving and deleting studies, the list."""

from __future__ import annotations
import contextlib
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import tomllib
from collections import defaultdict
from pathlib import Path

from ..hub import Conflict, NotFound
from ..common import ACTIVE, log
from ..config import Config
from ..studies import (TRIAL, KEPT, kept_of, split_key, FINAL, Study, study_files, study_from_form, study_sources,
                       study_to_form, study_toml)
from .helpers import UNDER_WAY, dir_kb, mtime_of


class Catalog:
  """Yard: the studies registered, trials kept, creating, saving and deleting studies, the list."""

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
    return {"form": form, "raw": raw, "toml_error": parse, "base": self.study_base(name), "mtime": study_mtime(s),
            "error": None if isinstance(s, Study) else s["error"], "path": str(f), "dir": str(f.parent),
            "has_runs": bool(self.q("SELECT 1 FROM runs WHERE study IN (?, ?) LIMIT 1", (name, name + TRIAL)))}

  def study_base(self, name) -> str:
    """What a page had when it opened a study: the first 16 hex digits of the sha256 of its study.toml and of the files
    it names (study_sources: job script, files, patches, hooks), as they are now."""
    f, _ = self.study_entry(name)
    try:
      raw = f.read_text()
    except OSError:
      raw = ""
    try:
      rels = sorted(str(x) for x in study_sources(tomllib.loads(raw)))
    except (tomllib.TOMLDecodeError, AttributeError, TypeError):
      rels = []
    h = hashlib.sha256(raw.encode())
    for rel in rels:
      try:
        t = (f.parent / rel).read_text()
      except (OSError, UnicodeDecodeError):
        t = None
      h.update(json.dumps([rel, t]).encode())
    return h.hexdigest()[:16]

  def check_study_base(self, name, base):
    """A Conflict (409, with its study.toml now: current) when the study is no longer as the page had it (base)."""
    if self.study_base(name) != base:
      f, s = self.study_entry(name)
      raise Conflict(f"study {s.title if isinstance(s, Study) else name} changed since you opened it (in its files or "
                     "another page)", current=f.read_text() if f.exists() else "")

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

  def save_study(self, name, form, location=None, results=True, origin="form", restore=None, restore_of=None,
                 base=None, force=False) -> dict:
    """Create (name None: in location, a studies glob) or change a study from the page's form: its study.toml, job
    script, files and hooks. Checked as a whole first (in a scratch directory); nothing is written if it is wrong.
    Each save is a version of it (history): origin, restore (the version it restores; restore_of: of a removed
    study, its history's key: the new one's history goes on from it). base: what the page had when it opened it
    (study_base): changed since, a Conflict, unless force. Its base after it, in the reply."""
    if name and base and not force:
      self.check_study_base(name, base)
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
    return {"name": dr["new"], "path": str(target), "base": self.study_base(dr["new"])}

  @contextlib.contextmanager
  def raw_study(self, name, raw: str):
    """The study of a study.toml as typed (a file of its own next to it, removed afterwards; its job script and files
    where they are): a ValueError if it does not read, or names another id."""
    f, _ = self.study_entry(name)
    try:
      tomllib.loads(raw)
    except tomllib.TOMLDecodeError as e:
      raise ValueError(f"study.toml: {e}") from None
    check = f.with_name(f".{f.name}.check-{os.getpid()}-{threading.get_ident()}")  # (hidden: no study glob finds it)
    try:
      check.write_text(raw)
      s = Study(check, self.config())
      if s.name != name:
        raise ValueError(f"name = {s.name!r}: the study's id is {name!r} (its runs, its directories on the machines): "
                         f"it stays (the title shown: title = \"…\")")
      yield s
    finally:
      check.unlink(missing_ok=True)

  def save_study_raw(self, name, raw: str, restore=None, base=None, force=False) -> dict:
    """A study's study.toml as typed (tab TOML: its comments stay): checked as a whole first (a file of its own next to
    it, its job script and files where they are); nothing is written if it is wrong. Its id (name, or its
    directory's) stays; the results anew (the values taken may have changed). base, force: as save_study's."""
    f, _ = self.study_entry(name)
    if base and not force:
      self.check_study_base(name, base)
    raw = str(raw or "")
    with self.raw_study(name, raw) as s:
      s.points()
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
    return {"name": name, "path": str(f), "base": self.study_base(name)}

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
      self.x("DELETE FROM verifications WHERE study=?", (name,))  # (tab Verify: what it verified)
      self.x("DELETE FROM studies WHERE name=?", (name,))
      self.history_sync("studies", name)
    with self.history_hold("studies", name):
      shutil.rmtree(f.parent)
      self.history_record("studies", name, {}, "deleted", path=str(f))
    self.changed()
    return {"removed": str(f.parent)}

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

  def study_summary(self, s: Study) -> dict:
    """The study's runs in brief (the list of studies): done: whether it has all the data it asks for (every point of
    every machine, one that cannot run too, its repeats but the warm-up ones of completed runs as they would run now:
    Run… would fill nothing, the runs under way left out); counts: as its plan's (counts, its runs gone apart);
    node_hours: of all its runs. Kept until the study, the configuration, its runs, the builds or its pins change."""
    rows = self.q("SELECT * FROM runs WHERE study=?", (s.key,))
    cfg = self.config()
    sig = (s.mtime, tuple(t for _, t in getattr(s, "read_mtimes", [])), id(cfg), cfg.mtime,
           tuple((r["id"], r["state"], r["rep"], r["warm"], r["variant"]) for r in rows), self.one("SELECT MAX(id) AS n FROM builds")["n"],
           json.dumps(self.pins(s.name), sort_keys=True) if s.commit == "pin" else None)
    cache = self.__dict__.setdefault("_summary", {})
    hours = sum(r["node_hours"] or 0 for r in rows)
    if s.key in cache and cache[s.key][0] == sig:
      return {**cache[s.key][1], "node_hours": hours}
    try:
      plan, _ = self.runs_of(s)
      fps = {}
      done = bool(plan) and all(e["row"] is not None for e in self.real_plan(s, plan, [r for r in rows if r["state"] == "completed"], "fill", fps=fps)[0])
      entries, gone = self.plan_rows(s, plan, rows, fps)
      out = {"done": done, "counts": self.counts(entries, gone=gone)}
    except Exception as e:  # (not worked out: not done, its runs by state)
      log.debug(f"study {s.name}: its runs not worked out: {e}")
      counts = defaultdict(int)
      for r in rows:
        counts[r["state"]] += 1
      out = {"done": False, "counts": dict(counts)}
    cache[s.key] = (sig, out)
    return {**out, "node_hours": hours}

  def study_done(self, s: Study) -> bool:
    return self.study_summary(s)["done"]

  def study_list(self) -> list[dict]:
    out = []
    for name, s in self.studies().items():
      if not isinstance(s, Study):
        out.append({"name": name, "title": name, "path": s["path"], "error": s["error"], "mtime": study_mtime(s)})
        continue
      out.append({"name": name, "title": s.title, "path": str(s.path), "dir": str(s.dir), "description": s.description, "code": s.code, "codes": s.codes, "error": None, "mtime": study_mtime(s),
                  **self.study_summary(s), "targets": sorted({t for c in s.codes for ts in s.targets_of[c].values() for t in ts})})
    return out

  def study_runs(self, name, trial=False) -> list[dict]:
    return [dict(self.run_brief(r), target=r["target"], slug=r["slug"], rep=r["rep"], variant=r["variant"],
                 values=json.loads(r["point"] or "{}"))
            for r in self.q("SELECT * FROM runs WHERE study=? ORDER BY target, slug, rep", (name + (TRIAL if trial else ""),))]


def study_mtime(s) -> float:
  """The newest modification time of a study's files (study.toml and those its base is of, study_sources: job script,
  files, patches, hooks; of one that does not read: its file): the page's live reload of its form."""
  if not isinstance(s, Study):
    return (mtime_of(Path(s["path"])) or 0) / 1e9
  try:
    rels = study_sources(s.data)
  except (AttributeError, TypeError):
    rels = set()
  return max([s.mtime, *((mtime_of(s.dir / str(x)) or 0) / 1e9 for x in rels)])
