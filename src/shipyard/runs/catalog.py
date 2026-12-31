"""The studies the configuration registers, creating, saving and deleting studies, the list."""

from __future__ import annotations
import contextlib
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import tomllib
from collections import defaultdict
from pathlib import Path

from ..hub import Conflict, NotFound
from ..common import ACTIVE, log
from ..config import Config
from ..events import size_said
from ..kept import mtime_of, study_stamp
from ..names import base_of
from ..status import AllJobs, brief
from ..studies import Study, build_id, study_files, study_from_form, study_sources, study_to_form, study_toml, when_field, never_field, step_field
from ..studies.values import point_values
from .helpers import UNDER_WAY, dir_kb
from .repeats import UNDER_WAY as ATT_UNDER_WAY
from .migrate import ANEW, Busy, migrate
from .storage import STORED
from .states import run_order
from .steps import loads

UNDER_WAY_SHOWN = 200  # (the runs and builds under way the list beside the tabs has at most)


class Catalog:
  """Yard: the studies registered, creating, saving and deleting studies, the list."""

  # the studies the configuration registers
  def studies(self) -> dict:
    """{name: Study, or {"error", "path"}} (read again when their files change)."""
    cfg = self.config()
    cache = getattr(self, "_studies", {})
    out, seen, changed, stamps = {}, {}, [], []
    for f in study_files(cfg):
      key = (str(f), stamp := study_stamp(f), id(cfg))
      s = cache.get(key)
      if s is not None and any(mtime_of(x) != t for x, t in study_reads(s)):  # (its job script, a patch or an input file changed)
        s = None
      if s is None:
        try:
          s = Study(f, cfg)
          s.read_mtimes = [(x, mtime_of(x)) for x in dict.fromkeys([*s.read, *named_files(f, s.data)])]
        except (ValueError, OSError) as e:
          s = {"error": str(e), "path": str(f), "name": f.parent.name, "read_mtimes": [(x, mtime_of(x)) for x in named_files(f)]}
        changed.append(s.name if isinstance(s, Study) else s["name"])
      seen[key] = s
      stamps.append((str(f), stamp, tuple((str(x), t) for x, t in study_reads(s))))
      name = s.name if isinstance(s, Study) else s["name"]
      if name in out:
        other = out[name].path if isinstance(out[name], Study) else out[name]["path"]
        s = {"error": f"two studies are called {name}: {other} and {f}", "path": str(f), "name": name}
      out[name] = s
    self._studies, self._listed = seen, out
    self.saw("studies", None, tuple(stamps))
    if self.pool_left:
      self.move_pool(set(out))
    if changed or set(out) != getattr(self, "_study_names", None):  # (what changed outside shipyard: in the history)
      self._study_names = set(out)
      self.history_scan_studies(changed, set(out))
    return out

  def study(self, name) -> Study:
    s = self.studies().get(name)
    if s is None:
      raise NotFound(f"No study {name!r} (studies: {', '.join(self.studies()) or 'none: studies = [globs] in the configuration'})")
    if not isinstance(s, Study):
      raise ValueError(s["error"])
    return s

  def move_pool(self, names):
    """The files of runs of before (runs/migrate.py) put in their place, of the studies names: they were not listed when
    the database was opened. Once each (what could not move: when shipyard starts again)."""
    tried = self.__dict__.setdefault("_pool_tried", set())
    if not names & self.pool_left - tried:  # (a plan asks each time: it waits for nobody)
      return
    with self.lock:
      files = {k: s.path for k, s in self._listed.items() if k in names & self.pool_left - tried and isinstance(s, Study)}
      tried.update(files)
    if files:
      try:
        left = migrate(self.dir / "shipyard.sqlite", files)["pending"]
      except (Busy, OSError) as e:
        log.warning(f"one pool of runs per study: {', '.join(sorted(files))}: the files are moved later: {e}")
        return
      finally:
        self.rows_anew()  # (written on a connection of its own)
      with self.lock:
        self.pool_left = self.pool_left - set(files) | left & set(files)

  def results_anew(self, name=None):
    """The results of the studies (name: of this one) whose runs were put into one pool, written anew: once, when their
    files are in their place (cut short, or they cannot be written: again when shipyard starts again)."""
    busy = self.__dict__.setdefault("_results_anew", set())
    for k in [r["key"] for r in self.q("SELECT key FROM settings WHERE substr(key, 1, ?)=?", (len(ANEW), ANEW))]:
      n = k[len(ANEW):]
      s = self.studies().get(n) if name in (None, n) else None
      if not isinstance(s, Study) or n in self.pool_left or n in busy:
        continue
      with self.lock:
        if n in self.pool_left or n in busy:
          continue
        busy.add(n)
      try:
        self.write_results(s)
      except Exception as e:
        log.warning(f"study {n}: results not rewritten: {e}")
        continue
      self.x("DELETE FROM settings WHERE key=?", (k,))
      busy.discard(n)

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
            "has_runs": bool(self.q("SELECT 1 FROM runs WHERE study=? UNION ALL SELECT 1 FROM attempts WHERE study=? LIMIT 1", (name, name))),
            "runs_had": self.runs_had(name)}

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
      r["study"] for r in self.q("SELECT DISTINCT study FROM runs UNION SELECT DISTINCT study FROM attempts"))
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
    return {"f": f, "target": f, "data": data, "files": files, "old": old, "new": new, "outputs": form.get("outputs"), "steps": form.get("steps")}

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
      try:
        s = Study(check / f.name, self.config())
        if s.when_gone:  # (a code or machine its condition names that is not there: Save refuses it)
          raise ValueError(s.when_gone[0])
      except ValueError as e:  # (an output file's or a step's condition, a rule of points never run: at its field)
        if (x := when_field(e, draft.get("outputs"))) is e and (x := never_field(e)) is e and (x := step_field(e, draft.get("steps"))) is e:
          raise
        raise x from None
      yield s
    finally:
      shutil.rmtree(check, ignore_errors=True)

  def save_study(self, name, form, location=None, results=True, origin="form", restore=None, restore_of=None,
                 base=None, force=False, had=None, renamed=None) -> dict:
    """Create (name None: in location, a studies glob) or change a study from the page's form: its study.toml, job
    script, files and hooks. Checked as a whole first (in a scratch directory); nothing is written if it is wrong.
    Each save is a version of it (history): origin, restore (the version it restores; restore_of: of a removed
    study, its history's key: the new one's history goes on from it). base: what the page had when it opened it
    (study_base): changed since, a Conflict, unless force. Its base after it, in the reply. had: what the runs there
    are had of the names this save adds ({NAME: value}), renamed: the names it renames ({old: new}); both kept with the
    runs (assume_saved), assumed: how many were given one."""
    if name and base and not force:
      self.check_study_base(name, base)
    if restore_of:
      self.history_check_restore_of("studies", restore_of)
    dr = self.study_draft(name, form, location)
    with self.history_hold("studies", dr["new"]):
      return self.save_study_held(name, dr, results, origin, restore, restore_of, had, renamed)

  def save_study_held(self, name, dr, results, origin, restore, restore_of, had=None, renamed=None) -> dict:
    f, target, data, files, old = dr["f"], dr["target"], dr["data"], dr["files"], dr["old"]
    with self.draft_study(dr) as s:
      s.points()
      had = self.assumed_values(s, had, strict=False)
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
    assumed = self.assume_saved(name, had, renamed) if name else 0
    if name and renamed:  # (and a saved selection that names one)
      self.selections_follow(lambda where: {renamed.get(k, k): ws for k, ws in where.items()}, name)
    self.changed()
    if name and results:  # (the values taken may have changed: anew from the runs' files)
      try:
        self.write_results(self.study(dr["new"]), again=True)
      except Exception as e:
        log.warning(f"study {dr['new']}: results not rewritten: {e}")
    return {"name": dr["new"], "path": str(target), "base": self.study_base(dr["new"]), "assumed": assumed}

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
      if s.when_gone:
        raise ValueError(s.when_gone[0])
      if s.name != name:
        raise ValueError(f"name = {s.name!r}: the study's id is {name!r} (its runs, its directories on the machines): "
                         f"it stays (the title shown: title = \"…\")")
      yield s
    finally:
      check.unlink(missing_ok=True)

  def save_study_raw(self, name, raw: str, restore=None, base=None, force=False, origin="TOML") -> dict:
    """A study's study.toml as typed (tab TOML: its comments stay): checked as a whole first (a file of its own next to
    it, its job script and files where they are); nothing is written if it is wrong. Its id (name, or its
    directory's) stays; the results anew (the values taken may have changed). base, force: as save_study's; origin: of its
    version (a rule of points never run added: never run)."""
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
      self.history_saved("studies", name, "restore" if restore else origin, f"restored version {int(restore)}" if restore else None)
    self.changed()
    try:  # (the values taken may have changed: anew from the runs' files)
      self.write_results(self.study(name), again=True)
    except Exception as e:
      log.warning(f"study {name}: results not rewritten: {e}")
    return {"name": name, "path": str(f), "base": self.study_base(name)}

  def delete_study(self, name) -> dict:
    """Remove a study: its directory (definition, collected outputs, results) and its runs (its attempts, jobs) in the
    database. Not while runs (attempts) are under way, or one cancelled while it went in is still looked for; the runs' directories on the
    machines stay, and what Verify left there (<root>/studies/NAME/verify)."""
    f, _ = self.study_entry(name)
    if self.q(f"SELECT 1 FROM runs WHERE study=? AND state IN ({','.join('?' * len(UNDER_WAY))}) LIMIT 1", (name, *UNDER_WAY)):
      raise ValueError(f"{name} has runs under way: cancel them first")
    if self.q(f"SELECT 1 FROM attempts WHERE study=? AND state IN ({','.join('?' * len(ATT_UNDER_WAY))}) LIMIT 1", (name, *ATT_UNDER_WAY)):
      raise ValueError(f"{name} has attempts under way: cancel them first")
    rows = self.q("SELECT * FROM runs WHERE study=?", (name,))
    self.settled(rows)
    atts = self.q("SELECT id, batch, dir FROM attempts t LEFT JOIN (SELECT id AS jid, batch FROM jobs) j ON j.jid = t.job WHERE t.study=?", (name,))
    kb = dir_kb(f.parent)  # (what goes with it, said in its event)
    there = sum(bool(r["run_dir"]) and not r["dir_gone"] for r in rows) + sum(bool(a["dir"]) for a in atts)
    n, one = (len(atts), "attempt") if atts else (len(rows), "run")
    said = "removed" + (f": {n} {one}{'s' if n != 1 else ''}" if n else "") + (f"{', ' if n else ': '}{size_said(kb)} here" if kb else "")
    said += "; its directories on the machines stay" if there else ""
    with self.lock:
      self.x("DELETE FROM accepted WHERE run IN (SELECT id FROM runs WHERE study=?)", (name,))
      for table in ("attempt_accepted", "attempt_events"):  # (of its attempts: theirs)
        self.x(f"DELETE FROM {table} WHERE attempt IN (SELECT id FROM attempts WHERE study=?)", (name,))
      for table in ("arrays", "runs", "attempts", "jobs", "batches", "selections", "version_names", "verifications"):  # (verifications: tab Verify, what it verified)
        self.x(f"DELETE FROM {table} WHERE study=?", (name,))
      self.x("DELETE FROM settings WHERE key IN (?, ?)", (ANEW + name, STORED + name))
      self.x("DELETE FROM studies WHERE name=?", (name,))
      self.history_sync("studies", name)
    with self.history_hold("studies", name), self.event_as("removed", "you", said, {"runs": n, "kb": kb, "batches": len({r["batch"] for r in [*rows, *atts] if r["batch"]})}):
      shutil.rmtree(f.parent)
      self.history_record("studies", name, {}, "deleted", path=str(f))
    self.forget(name)
    self.changed()
    return {"removed": str(f.parent)}

  def activity(self, seen: dict | None = None) -> dict:
    """What is under way, and what finished since it was looked at (the page's tabs): the builds by state (queued,
    starting, running); each study's runs (attempts: batch_items) under way by state, when its last one finished, and its runs finished after
    it was looked at, by state: seen None, when the server says (seen_times: its Runs view shown, or Mark all as seen);
    else {study: that time} (a page of before: as it last looked, in its browser)."""
    qs = lambda xs: ",".join("?" * len(xs))
    studies = defaultdict(lambda: {"active": {}, "last": 0, "new": {}})
    for r in self.q(f"SELECT study, state, COUNT(*) AS n FROM batch_items WHERE state IN ({qs(UNDER_WAY)}) GROUP BY study, state", UNDER_WAY):
      a = studies[r["study"]]["active"]
      a[r["state"]] = a.get(r["state"], 0) + r["n"]
    for r in self.q(f"SELECT study, MAX(finished) AS t FROM batch_items WHERE finished IS NOT NULL AND state NOT IN ({qs(UNDER_WAY)}) "
                    "GROUP BY study", UNDER_WAY):
      studies[r["study"]]["last"] = r["t"] or 0
    if seen is None:
      marks, every = self.seen_times()
      seen = {n: max(marks.get(n) or 0, every) for n in studies}
    for name, t in (seen or {}).items():
      if isinstance(t, (int, float)) and name in studies:
        for r in self.q(f"SELECT state, COUNT(*) AS n FROM batch_items WHERE study=? AND finished > ? AND state NOT IN ({qs(UNDER_WAY)}) "
                        "GROUP BY state", (name, t, *UNDER_WAY)):
          studies[name]["new"][r["state"]] = r["n"]
    builds = {r["state"]: r["n"] for r in self.q(f"SELECT state, COUNT(*) AS n FROM builds WHERE state IN ({qs(ACTIVE)}) GROUP BY state", ACTIVE)}
    return {"builds": builds, "studies": dict(studies)}

  def under_way(self, limit=UNDER_WAY_SHOWN) -> dict:
    """What is under way (Activity's Under way now: GET /api/active), from the database, no machine asked: the
    runs and attempts (batch_items; slot: an attempt's repeat), running first, then pending, submitting, waiting, each the longest under way first, at most limit (more: how
    many besides), each with its study's title (None: it does not read, or is gone) and since when it is in its state;
    groups: all the runs not running, counted by study, target and state; the builds, running first; batches: each with a run
    under way, its runs by state, Slurm's earliest estimated start of those pending, its machines; titles: of the studies
    that read ({name: title})."""
    qs, rank = ",".join("?" * len(UNDER_WAY)), "CASE state WHEN 'running' THEN 0 WHEN 'pending' THEN 1 WHEN 'submitting' THEN 2 ELSE 3 END"
    try:
      listed = self.studies()
    except Exception:  # (the configuration does not read: the names alone)
      listed = getattr(self, "_listed", {})
    titles = {n: s.title for n, s in listed.items() if isinstance(s, Study)}
    title = titles.get
    since = ("CASE state WHEN 'running' THEN COALESCE(started, submitted, queued) WHEN 'waiting' THEN queued "
             "ELSE COALESCE(submitted, queued) END")
    runs = [{**r, "title": title(r["study"]), "steps": loads(r["steps"])}
            for r in self.q(f"SELECT id, study, slug, target, state, {since} AS since, steps, batch, slot FROM batch_items WHERE state IN ({qs}) "
                            f"ORDER BY {rank}, since IS NULL, since, id LIMIT ?", (*UNDER_WAY, limit))]
    n = self.one(f"SELECT COUNT(*) AS n FROM batch_items WHERE state IN ({qs})", UNDER_WAY)["n"]
    groups = [{**r, "title": title(r["study"])} for r in self.q(
      f"SELECT study, target, state, COUNT(*) AS n, MIN({since}) AS since FROM batch_items WHERE state IN ({qs}) AND state != 'running' "
      f"GROUP BY study, target, state ORDER BY study, target, {rank}", UNDER_WAY)]
    qa = ",".join("?" * len(ACTIVE))
    builds = [dict(brief(b), code=b["code"], machine=b["machine"], variant=b["variant"], progress=self.progress_of(b))
              for b in self.q(f"SELECT {', '.join(AllJobs.LISTED)} FROM builds WHERE state IN ({qa}) "
                              "ORDER BY CASE state WHEN 'running' THEN 0 WHEN 'starting' THEN 1 ELSE 2 END, id LIMIT ?", (*ACTIVE, limit))]
    batches = [{**{k: v for k, v in b.items() if k != "targets"}, "machines": sorted({base_of(t) for t in (b["targets"] or "").split(",") if t})} for b in self.q(
      f"""SELECT r.batch AS id, b.study, b.kind, COUNT(*) AS n, SUM(r.state = 'completed') AS done, SUM(r.state = 'cancelled') AS cancelled,
          SUM(r.state NOT IN ({qs}) AND r.state NOT IN ('completed', 'cancelled')) AS failed, SUM(r.state = 'running') AS running,
          SUM(r.state = 'pending') AS pending, SUM(r.state IN ('waiting', 'submitting')) AS waiting,
          MIN(CASE WHEN r.state = 'pending' THEN r.est_start END) AS est_start, group_concat(DISTINCT r.target) AS targets
        FROM batch_items r JOIN batches b ON b.id = r.batch WHERE r.batch IN (SELECT batch FROM batch_items WHERE state IN ({qs}))
        GROUP BY r.batch ORDER BY r.batch""", (*UNDER_WAY, *UNDER_WAY))]
    return {"runs": runs, "more": n - len(runs), "groups": groups, "builds": builds, "batches": batches, "titles": titles}

  def study_summary(self, s: Study) -> dict:
    """The study's runs in brief (the list of studies): done: whether it has all the data it asks for (every point of
    every machine, one that cannot run too, its repeats but the warm-up ones of completed runs as they would run now:
    Run… would fill nothing, the runs under way left out; not of the points never run, [[never]]); counts: as its plan's (counts, its runs gone apart);
    node_hours: of all its runs. Kept until the study, the configuration, its runs, the builds or its pins change."""
    if s.data_points:
      return self.points_summary(s)
    rows = self.q("SELECT * FROM runs WHERE study=?", (s.name,))
    cfg = self.config()
    sig = (s.mtime, tuple(t for _, t in getattr(s, "read_mtimes", [])), id(cfg), cfg.mtime,
           tuple(tuple(r[k] for k in ("id", "state", "warm", "variant", "batch", "dont_count", "do_count", "assumed", "fetched", "copying", "fetching")) + (hash(r["copied"]),) for r in rows),
           tuple((b["id"], b["counts"]) for b in self.q("SELECT id, counts FROM batches WHERE study=?", (s.name,))),
           json.dumps(self.accepted_changes(s.name), sort_keys=True), repr(self.q("SELECT state, COUNT(*), MAX(id) FROM builds GROUP BY state")),
           json.dumps(self.pins(s.name), sort_keys=True) if s.commit == "pin" else None)
    cache = self.__dict__.setdefault("_summary", {})
    hours = sum(r["node_hours"] or 0 for r in rows)
    if s.name in cache and cache[s.name][0] == sig and not self.recording():  # (one written down: from what it is made of)
      return {**cache[s.name][1], "node_hours": hours}
    try:
      plan, _ = self.runs_of(s)
      states = self.run_states(s, rows, plan)
      self.outdated_seen(s, rows, states, (sig[0], sig[1], sig[3], sig[-1]))  # (the study, its files, the configuration, its pins)
      have = self.counting(states, rows, ended=True)
      never = self.never_of(s, plan)
      keys = {(r["target"], x["key"]) for r in plan for x in r["point"].get("subs") or [r["point"]]} - set(never)
      done = bool(keys) and all(have[k][0] >= s.repeats - s.warmup for k in keys)
      out = {"done": done, "counts": self.counts(*self.plan_rows(s, plan, rows, states, never=never))}
      about = self.summary_about(s, rows, states, (cache.get(s.name) or (None, None, None))[2])  # (Needs attention's: not sent)
    except Exception as e:  # (not worked out: not done, its runs by state)
      log.debug(f"study {s.name}: its runs not worked out: {e}")
      counts = defaultdict(int)
      for r in rows:
        counts[r["state"]] += 1
      out, about = {"done": False, "counts": dict(counts)}, None
    cache[s.name] = (sig, out, about)
    return {**out, "node_hours": hours}

  @staticmethod
  def study_is(s: Study) -> dict:
    """What a study is, none of its runs looked at: the same in its head (study_head) and its plan (study_plan)."""
    return {"name": s.name, "title": s.title, "path": str(s.path), "dir": str(s.dir), "results": str(s.results_dir), "description": s.description,
            "code": s.code, "codes": s.codes, "variants_of": s.variants_of, "targets_of": s.targets_of, "variants": s.variants, "targets": s.targets,
            "commit": s.commit, "repeats": s.repeats, "warmup": s.warmup, "launcher": s.launcher, "size_alias": s.size_alias, "data_points": s.data_points,
            "run_groups": [[build_id(*b) for b in g["builds"]] for g in s.groups]}

  def study_head(self, name) -> dict:
    """What the page shows of a study until its plan is there, at once: what it is (study_is), whether it has runs (ran), and
    what they are like as last known, nothing worked out for it: counts, done (None: not known), at: as of when, working:
    whether that is of before (None: not known). One that does not read: {name, error}, as its plan."""
    _, s = self.study_entry(name)
    if not isinstance(s, Study):
      return {"name": name, "error": s["error"]}
    a, old = self.known(f"summary:{name}")
    was = json.loads(a.data) if a else {}
    return {**self.study_is(s), "ran": bool(self.q("SELECT 1 FROM runs WHERE study=? UNION ALL SELECT 1 FROM attempts WHERE study=? LIMIT 1", (name, name))),
            "counts": was.get("counts"), "done": was.get("done"), "at": a.at if a else None, "working": old if a else None,
            "converted": self.conversion_problems(s) if s.data_points else None}  # (converted from a study of runs: the problems it said; None: not)

  def study_done(self, s: Study) -> bool:
    return self.study_summary(s)["done"]

  def study_list(self, brief=False) -> list[dict]:
    """The studies for the list; brief: without what their runs are like (study_summary)."""
    out = []
    for name, s in self.studies().items():
      if not isinstance(s, Study):
        out.append({"name": name, "title": name, "path": s["path"], "error": s["error"], "mtime": study_mtime(s)})
        continue
      out.append({"name": name, "title": s.title, "path": str(s.path), "dir": str(s.dir), "description": s.description, "code": s.code, "codes": s.codes, "error": None, "mtime": study_mtime(s),
                  "data_points": s.data_points, **({} if brief else self.study_summary(s)), "targets": sorted({t for c in s.codes for ts in s.targets_of[c].values() for t in ts})})
    return out

  def study_runs(self, name) -> list[dict]:
    """The study's runs, by target and point in their order, each with what it is now (run_shown) and its place (rep;
    None: it does not count)."""
    s = self.study(name)
    rows = self.q("SELECT * FROM runs WHERE study=?", (s.name,))
    states = self.run_states(s, rows)
    return [dict(self.run_shown(r, states[r["id"]]), target=r["target"], slug=r["slug"], rep=states[r["id"]]["rep"], variant=r["variant"],
                 gone=states[r["id"]]["gone"], values=point_values(r))
            for r in sorted(rows, key=lambda r: (r["target"], r["slug"], run_order(r)))]


def named_files(f: Path, data: dict | None = None) -> list[Path]:
  """The files of a study's directory its study.toml (f; data: its content) names; none if it does not read."""
  try:
    return [f.parent / x for x in sorted(map(str, study_sources(tomllib.loads(f.read_text()) if data is None else data)))]
  except (OSError, ValueError, AttributeError, TypeError, KeyError):
    return []


def study_reads(s) -> list[tuple]:
  """The files a study (or one that is wrong) was read from besides study.toml and its hooks, and when each was last changed then."""
  return (s.read_mtimes if isinstance(s, Study) else s.get("read_mtimes")) or []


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
