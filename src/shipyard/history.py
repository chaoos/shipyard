"""The history of machines, codes and studies: a version per save (form, TOML, …), kept in the database.

A version is the files of the thing as they were then: a machine's or code's own TOML (key "TOML"), a study's
study.toml and the files it names (job scripts, files, hooks, patches). Their texts are in blobs (each once, by its
hash); versions has, per thing, its number n (1, 2, …), when, how it came about (origin) and its files' hashes.
Before a save, what is there now is compared with the last version: the first time it is kept as found, a change
made outside shipyard as such; so is one shipyard notices when it reads the files again (they changed), and one
removed outside shipyard (deleted). A machine or code renamed by hand takes its history along (shipyard renamed;
ids do not change otherwise, titles do). A name has one history: a machine or code removed and made again (or
restored) goes on in it; a study's id, given anew, starts its own (the one before kept apart: KEY~ID), as does a
history a rename lands on. A removed one can be restored from (a new one)."""

from __future__ import annotations
import contextlib
import difflib
import hashlib
import json
import re
import sqlite3
import tempfile
import time
import tomllib
from pathlib import Path

from .common import log
from .forms import entity_text
from .hub import NotFound

KINDS = ("machines", "codes", "studies")
# origin: how a version came about (shown as such)
ORIGINS = {"found": "as found", "outside": "changed outside shipyard", "form": "form", "TOML": "TOML",
           "created": "created", "restore": "restored", "build type": "build type", "post-process": "Post-process",
           "plots": "Plot", "deleted": "deleted", "rename": "rename", "copied": "copied", "convert": "converted to data points"}
TOML_KEY = "TOML"  # (a machine's or code's file in a version)


def blob_hash(text: str) -> str:
  return hashlib.sha1(text.encode()).hexdigest()


def version_host(files: dict[str, str]) -> str:
  """The ssh host of a version of a machine ("": this computer)."""
  return str(next(iter(tomllib.loads(files.get(TOML_KEY, "")).get("machines", {}).values()), {}).get("host", "")).strip()


def study_files_of(f: Path) -> dict[str, str]:
  """{path in the study's directory: text} of a study: its study.toml and the files it names (that are there)."""
  from .studies import study_sources
  text = f.read_text()
  out = {f.name: text}
  try:
    data = tomllib.loads(text)
  except tomllib.TOMLDecodeError:
    return out
  for rel in sorted(study_sources(data)):
    p = f.parent / rel
    try:
      if p.is_file():
        out[rel] = p.read_text()
    except (OSError, UnicodeDecodeError):
      pass
  return out


def flat(d, pre="") -> dict:
  """{dotted key: value} of a TOML's data (a list of tables: KEY[i].…)."""
  out = {}
  if isinstance(d, dict) and d:
    for k, v in d.items():
      out.update(flat(v, f"{pre}.{k}" if pre else str(k)))
  elif isinstance(d, list) and d and all(isinstance(x, dict) for x in d):
    for i, x in enumerate(d):
      out.update(flat(x, f"{pre}[{i}]"))
  else:
    out[pre] = d
  return out


def value_text(v) -> str:
  if isinstance(v, str) and "\n" in v.strip():
    return f"({len(v.strip().splitlines())} lines)"
  t = json.dumps(v, ensure_ascii=False)
  return t if len(t) <= 40 else t[:37] + "…"


def toml_changes(a: str, b: str, kind: str) -> list[str] | None:
  """What changed between two TOMLs, key by key (a machine's or code's: its keys without [kind.NAME]); None: one of
  them does not read."""
  try:
    da, db = tomllib.loads(a), tomllib.loads(b)
  except tomllib.TOMLDecodeError:
    return None
  if kind in ("machines", "codes"):  # (its one table, whatever its name was)
    da, db = (next(iter((d.get(kind) or {}).values()), {}) for d in (da, db))
  fa, fb = flat(da), flat(db)
  out = []
  for k in list(dict.fromkeys([*fb, *fa])):
    if k in fa and k in fb:
      x, y = fa[k], fb[k]
      if x == y:
        continue
      if isinstance(x, list) and isinstance(y, list) and not any(isinstance(e, (dict, list)) for e in x + y):
        plus = [value_text(e) for e in y if e not in x]
        minus = [value_text(e) for e in x if e not in y]
        out.append(f"{k}: " + " ".join([f"+ {e}" for e in plus] + [f"− {e}" for e in minus] or ["order"]))
      else:
        out.append(f"{k}: {value_text(x)} → {value_text(y)}")
    elif k in fb:
      out.append(f"{k} = {value_text(fb[k])}")
    else:
      out.append(f"{k} removed")
  return out


def changes(kind: str, a: dict, b: dict, renamed: str | None = None) -> list[str]:
  """What changed from files a to files b ({name: text}), as short lines (renamed: "OLD → NEW", a machine or code)."""
  out = [f"renamed {renamed}"] if renamed else []
  for k in list(dict.fromkeys([*b, *a])):
    if k not in a:
      out.append(f"{k} added")
    elif k not in b:
      out.append(f"{k} removed")
    elif a[k] != b[k]:
      t = toml_changes(a[k], b[k], kind) if k == TOML_KEY or k.endswith(".toml") else None
      if t is not None:
        out += t or ([] if renamed else ["only comments or layout"])
      else:
        d = list(difflib.unified_diff(a[k].splitlines(), b[k].splitlines(), lineterm="", n=0))
        plus = sum(1 for x in d if x.startswith("+") and not x.startswith("+++"))
        minus = sum(1 for x in d if x.startswith("-") and not x.startswith("---"))
        out.append(f"{k}: +{plus} −{minus} lines")
  return out


class History:
  """Yard: the versions of machines, codes and studies."""

  def history_init(self):
    """(A history kept apart was NAME#ID: now NAME~ID, as an address can have it.)"""
    self.db.execute("UPDATE versions SET name=replace(name, '#', '~') WHERE name LIKE '%#%'")
    self.db.commit()

  @contextlib.contextmanager
  def history_hold(self, kind, name):
    """While shipyard saves it: what it writes is not taken for a change made outside shipyard."""
    held = self.__dict__.setdefault("_hist_hold", set())
    key = (kind, name)
    held.add(key)
    try:
      yield
    finally:
      held.discard(key)

  def history_held(self, kind, name) -> bool:
    return (kind, name) in self.__dict__.get("_hist_hold", ())

  def history_where(self, kind, name) -> str | None:
    """The file it is in now (a study: its study.toml)."""
    try:
      if kind in ("machines", "codes"):
        return str(self.config().origin[(kind, name)])
      return str(self.study_entry(name)[0])
    except Exception:
      return None

  def history_live(self, kind) -> dict[str, dict]:
    """{name: its last version} of the histories of kind that do not end with deleted (none kept apart)."""
    rows = self.q("""SELECT v.* FROM versions v JOIN (SELECT name, MAX(n) AS n FROM versions WHERE kind=? GROUP BY name) m
                     ON v.name=m.name AND v.n=m.n WHERE v.kind=? AND v.origin != 'deleted' AND v.name NOT LIKE '%~%'""", (kind, kind))
    return {r["name"]: r for r in rows}

  def history_scan_config(self, cfg):
    """The configuration read anew (a file of it changed): each machine and code as it is now kept if the history
    does not have it (the first time: as found; else changed outside shipyard), one no longer there: deleted."""
    try:
      for kind in ("machines", "codes"):
        names = getattr(cfg, kind)
        for name in names:
          if not self.history_held(kind, name):
            self.history_sync(kind, name)
        for name, last in self.history_live(kind).items():
          if name not in names and not self.history_held(kind, name):
            self.history_record(kind, name, {}, "deleted", "outside shipyard", last["path"])
    except Exception as e:  # (the history never stands in the way of reading the configuration)
      log.warning(f"history: {e}")

  def history_scan_studies(self, changed: list[str], names: set[str]):
    """Studies read anew (changed: their names) kept as for the configuration; one no longer there whose study.toml
    is gone: deleted (not one only no longer in the studies globs)."""
    try:
      for name in changed:
        if not self.history_held("studies", name):
          self.history_sync("studies", name)
      for name, last in self.history_live("studies").items():
        if name in names or self.history_held("studies", name):
          continue
        if last["path"] and not Path(last["path"]).exists():
          self.history_record("studies", name, {}, "deleted", "outside shipyard", last["path"])
    except Exception as e:
      log.warning(f"history: {e}")

  def history_deleted(self, kinds=KINDS) -> list[dict]:
    """The removed machines, codes and studies whose history is kept: [{kind, key (of its history), name, n, at,
    title (as it was before the removal; None: none)}], the last removed first."""
    out = []
    for kind in kinds:
      rows = self.q("""SELECT v.* FROM versions v JOIN (SELECT name, MAX(n) AS n FROM versions WHERE kind=? GROUP BY name) m
                       ON v.name=m.name AND v.n=m.n WHERE v.kind=? AND v.origin = 'deleted'""", (kind, kind))
      for r in rows:
        name = r["name"].split("~")[0]
        before = self.q("SELECT * FROM versions WHERE kind=? AND name=? AND n<? ORDER BY n DESC LIMIT 1", (kind, r["name"], r["n"]))
        out.append({"kind": kind, "key": r["name"], "name": name, "n": r["n"], "at": r["at"], "note": r["note"],
                    "title": self.version_title(before[0]) if before else None})
    return sorted(out, key=lambda x: -x["at"])

  def version_title(self, v: dict) -> str | None:
    """The title a version has in its files (a machine's or code's TOML, a study's study.toml; None: none)."""
    files = self.history_files(v)
    try:
      if v["kind"] in ("machines", "codes"):
        t = next(iter((tomllib.loads(files.get(TOML_KEY, "")).get(v["kind"]) or {}).values()), {}).get("title")
      else:
        t = tomllib.loads(next(iter(files.values()), "")).get("title")
    except (tomllib.TOMLDecodeError, AttributeError):
      return None
    return t if isinstance(t, str) and t else None

  def history_now(self, kind, name) -> dict[str, str] | None:
    """The files of a machine, code or study as they are now (None: there is none)."""
    if kind in ("machines", "codes"):
      cfg = self.config()
      if (kind, name) not in cfg.origin:
        return None
      text = cfg.read(cfg.origin[(kind, name)])
      return {TOML_KEY: text if cfg.alone(kind, name) else entity_text(text, kind, name)[0]}
    try:
      f, _ = self.study_entry(name)
    except NotFound:
      return None
    try:
      return study_files_of(f)
    except OSError:
      return None

  def blob_put(self, text: str) -> str:
    """A text into blobs (once, by its hash): its hash."""
    h = blob_hash(text)
    with self.lock:
      self.db.execute("INSERT OR IGNORE INTO blobs (hash, text) VALUES (?, ?)", (h, text))
      self.db.commit()
    return h

  def blob_get(self, h: str) -> str | None:
    r = self.q("SELECT text FROM blobs WHERE hash=?", (h,))
    return r[0]["text"] if r else None

  def history_last(self, kind, name) -> dict | None:
    rows = self.q("SELECT * FROM versions WHERE kind=? AND name=? ORDER BY n DESC LIMIT 1", (kind, name))
    return rows[0] if rows else None

  def history_files(self, v: dict) -> dict[str, str]:
    """{name: text} of a version."""
    hashes = json.loads(v["files"] or "{}")
    texts = {r["hash"]: r["text"] for r in self.q(
      f"SELECT hash, text FROM blobs WHERE hash IN ({','.join('?' * len(hashes))})", tuple(hashes.values()))} if hashes else {}
    return {k: texts.get(h, "") for k, h in hashes.items()}

  def history_record(self, kind, name, files: dict[str, str], origin: str, note: str | None = None,
                     path: str | None = None, source: int | None = None) -> int | None:
    """A new version of it (files as they are now; not if they are those of its last version, unless deleted):
    its number. path: the file it is in (a study: its study.toml; default: where it is now); source: the id of the
    version it was copied from (a study's copy)."""
    hashes = {k: blob_hash(t) for k, t in files.items()}
    with self.lock:
      last = self.history_last(kind, name)
      if last and origin != "deleted" and last["origin"] != "deleted" and json.loads(last["files"] or "{}") == hashes:
        if path and not last["path"]:
          self.db.execute("UPDATE versions SET path=? WHERE id=?", (path, last["id"]))
          self.db.commit()
        return None
      if last and origin == "deleted" and last["origin"] == "deleted":
        return None
      for k, t in files.items():
        self.db.execute("INSERT OR IGNORE INTO blobs (hash, text) VALUES (?, ?)", (hashes[k], t))
      n = (last["n"] if last else 0) + 1
      try:
        vid = self.db.execute("INSERT INTO versions (kind, name, n, at, origin, note, as_name, files, path, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (kind, name, n, time.time(), origin, note, name.split("~")[0], json.dumps(hashes),
                         path or (last or {}).get("path") if origin == "deleted" else path or self.history_where(kind, name), source)).lastrowid
        self.db.commit()
      except sqlite3.IntegrityError:  # (another shipyard, e.g. the CLI, kept it just now)
        self.db.rollback()
        return None
      if kind == "machines" and origin != "deleted":
        self.forget_roots(name, n)
      self.version_event(kind, name, vid, n, origin, note, last, files)  # (never raises)
    return n

  def forget_roots(self, name, n):
    """A machine whose version n has another host than the one before (also one removed since): its root as resolved there
    forgotten, asked anew where it is needed; until then what was built is compared with it as it was (root_was)."""
    rows = self.q("SELECT * FROM versions WHERE kind='machines' AND name=? AND n<=? AND origin!='deleted' ORDER BY n DESC LIMIT 2", (name, n))
    if len({version_host(self.history_files(v)) for v in rows}) > 1:
      of = (len(f"root:{name}:"), f"root:{name}:")
      self.x("INSERT OR REPLACE INTO settings SELECT 'old_' || key, value FROM settings WHERE substr(key, 1, ?)=?", of)
      self.x("DELETE FROM settings WHERE substr(key, 1, ?)=?", of)

  def history_sync(self, kind, name):
    """Before a change: what is there now kept as a version first if the history does not have it (the first
    time: as found; else changed outside shipyard)."""
    now = self.history_now(kind, name)
    if now is None:
      return
    last = self.history_last(kind, name)
    if last and last["origin"] == "deleted" and kind == "studies":  # (a new study of that id: its own history)
      self.history_aside(kind, name)
      last = None
    if last and last["origin"] != "deleted" and last["path"] and json.loads(last["files"] or "{}") == {k: blob_hash(t) for k, t in now.items()}:
      return  # (nothing to write: who only looks waits for nobody)
    self.history_record(kind, name, now, "found" if last is None or last["origin"] == "deleted" else "outside",
                        "again" if last and last["origin"] == "deleted" else None)

  def history_aside(self, kind, name):
    """The history a name has from before (a machine, code or study of that name removed): kept apart, the new one's
    starts anew."""
    last = self.history_last(kind, name)
    if last:
      self.x("UPDATE versions SET name=? WHERE kind=? AND name=?", (f"{name}~{last['id']}", kind, name))
      self.events_rename(kind, name, f"{name}~{last['id']}")

  def history_rename(self, kind, old, new):
    """A renamed machine or code takes its history along (so does one restored from a removed one's: old its key)."""
    if old == new:
      return
    with self.lock:
      self.history_aside(kind, new)
      self.x("UPDATE versions SET name=? WHERE kind=? AND name=?", (new, kind, old))
      self.events_rename(kind, old, new)

  def history_check_restore_of(self, kind, key):
    """A removed one's history (its key) that a new one is restored from."""
    last = self.history_last(kind, key)
    if not last or last["origin"] != "deleted":
      raise ValueError(f"no removed {kind[:-1]} {key} to restore")

  def history_saved(self, kind, name, origin, note=None, files=None) -> int | None:
    """After a save: the version it made, its number (none: nothing changed). files: as written; else read."""
    files = files if files is not None else self.history_now(kind, name)
    return self.history_record(kind, name, files, origin, note) if files is not None else None

  # what builds and runs were made from
  def history_current_id(self, kind, name) -> int | None:
    """The id of its version as it is now (kept first if the history does not have it)."""
    try:
      self.history_sync(kind, name)
      last = self.history_last(kind, name)
      return last["id"] if last and last["origin"] != "deleted" else None
    except Exception as e:
      log.warning(f"history: {kind} {name}: {e}")
      return None

  def build_settings(self, code, machine, needs) -> str:
    """JSON {code, machine: version id, needs: {code: version id}} of a build starting now."""
    from .names import base_of
    return json.dumps({"code": self.history_current_id("codes", code), "machine": self.history_current_id("machines", base_of(machine)),
                       "needs": {d: self.history_current_id("codes", d) for d in needs or {}}})

  def history_ref(self, vid) -> dict | None:
    """A version by its id: {kind, key (its history's, as it is now), shown (its name), name (a study's version given one), n, now (the last n),
    deleted (the history ends with the removal)}."""
    if vid is None:
      return None
    rows = self.q("SELECT * FROM versions WHERE id=?", (int(vid),))
    if not rows:
      return None
    v = rows[0]
    last = self.history_last(v["kind"], v["name"])
    shown = v["as_name"] or v["name"].split("~")[0]
    named = self.version_names(v["name"]).get(v["id"]) if v["kind"] == "studies" else None
    return {"kind": v["kind"], "key": v["name"], "shown": shown, **({"name": named} if named else {}), "title": self.version_title(v) or shown, "n": v["n"],
            "now": last["n"] if last else v["n"], "deleted": bool(last and last["origin"] == "deleted")}

  def build_settings_view(self, b) -> list[dict]:
    """The versions a build was made from (history_ref, with role: code, machine, needs)."""
    try:
      d = json.loads(b.get("settings") or "{}")
    except ValueError:
      return []
    out = []
    for role, vid in [("code", d.get("code")), ("machine", d.get("machine")), *[("needs", x) for x in (d.get("needs") or {}).values()]]:
      ref = self.history_ref(vid)
      if ref:
        out.append({"role": role, **ref})
    return out

  def history_ids(self, kind, name) -> dict:
    """{ids: {version id: n}, now: the last n} of its history (a study's: its runs' settings shown as vN; and names: {n:
    the name it was given})."""
    rows = self.q("SELECT id, n FROM versions WHERE kind=? AND name=? ORDER BY n", (kind, name))
    out = {"ids": {str(r["id"]): r["n"] for r in rows}, "now": rows[-1]["n"] if rows else None}
    if kind == "studies":
      named = self.version_names(name)
      out["names"] = {str(r["n"]): named[r["id"]] for r in rows if r["id"] in named}
    return out

  def version_names(self, study) -> dict:
    """{version id: its name} of a study's versions given one."""
    return {r["version"]: r["name"] for r in self.q("SELECT version, name FROM version_names WHERE study=?", (study,))}

  def name_version(self, study, n, text) -> dict:
    """A name for version n of a study ("v2: added Q"; empty: none), shown where its version is: {n, name}."""
    v, text = self.history_version("studies", study, n), " ".join(str(text or "").split())
    if len(text) > 80:
      raise ValueError("a version's name: up to 80 characters")
    was = self.version_names(study).get(v["id"])
    if text:
      self.x("INSERT INTO version_names (study, version, name) VALUES (?, ?, ?) ON CONFLICT (study, version) DO UPDATE SET name=excluded.name", (study, v["id"], text))
    else:
      self.x("DELETE FROM version_names WHERE study=? AND version=?", (study, v["id"]))
    self.changed()
    if (text or None) != was:
      self.event("name_version", "study", study, f"v{v['n']} named {text}" if text else f"v{v['n']}'s name {was} taken away", {"version": v["id"]})
    return {"n": v["n"], "name": text or None}

  # the page
  def history(self, kind, name) -> dict:
    """{versions: [{id, n, name (a study's, given one), at, origin, how, note, as_name, files [names], changes [lines: from the one before],
    ran (a study's: {batches, runs, attempts (those it has)} of its runs and attempts made of it)}], newest first}. What is there now is kept first if the history does
    not have it yet."""
    if kind not in KINDS:
      raise NotFound(f"No such kind: {kind} (machines, codes, studies)")
    there = "~" not in name and self.history_now(kind, name) is not None
    if there:
      self.history_sync(kind, name)
    rows = self.q("SELECT * FROM versions WHERE kind=? AND name=? ORDER BY n", (kind, name))
    if not rows:
      raise NotFound(f"No {kind[:-1]} {name}")
    out, prev, prev_name, named = [], {}, None, self.version_names(name) if kind == "studies" else {}
    ran = {r["v"]: {"batches": r["b"], **{k: r[k] for k in ("runs", "attempts") if r[k]}} for r in self.q(  # (by the version's id: not another study's of that name)
      """SELECT v, SUM(a = 0) AS runs, SUM(a) AS attempts, COUNT(DISTINCT b) AS b FROM (
           SELECT settings AS v, batch AS b, 0 AS a FROM runs WHERE study=? AND id NOT IN (SELECT old_run FROM jobs WHERE old_run IS NOT NULL)
           UNION ALL SELECT t.settings, j.batch, 1 FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.study=?)
         GROUP BY v""", (name.split("~")[0],) * 2)} if kind == "studies" else {}
    for v in rows:
      files = self.history_files(v)
      first = not out or out[-1]["origin"] == "deleted"
      out.append({"id": v["id"], "n": v["n"], "name": named.get(v["id"]), **({"ran": ran[v["id"]]} if v["id"] in ran else {}), "at": v["at"], "origin": v["origin"], "how": ORIGINS.get(v["origin"], v["origin"]),
                  "note": v["note"], "as_name": v["as_name"], "files": list(files),
                  **({"source": self.history_ref(v["source"])} if v.get("source") else {}),  # (a copy: the version it was copied from)
                  "changes": [] if first or v["origin"] == "deleted" else changes(
                    kind, prev, files, f"{prev_name} → {v['as_name']}" if prev_name and prev_name != v["as_name"] else None)})
      prev, prev_name = files, v["as_name"]
    if there and kind in ("machines", "codes"):  # (its title as it is now)
      title = self.config().title(kind, name)
    else:  # (a study's, a removed one's: as its last version has it)
      title = next((self.version_title(v) for v in rows[::-1] if v["origin"] != "deleted"), None)
    return {"kind": kind, "name": name, "versions": out[::-1], "deleted": not there,
            "shown": name.split("~")[0], "title": title or name.split("~")[0]}

  def history_version(self, kind, name, n) -> dict:
    rows = self.q("SELECT * FROM versions WHERE kind=? AND name=? AND n=?", (kind, name, int(n)))
    if not rows:
      raise NotFound(f"No version {n} of {kind[:-1]} {name}")
    return rows[0]

  def history_diff(self, kind, name, n, against="prev") -> dict:
    """The files of version n against the version before it (against prev), another version (a number) or what is
    there now (now): {a, b (what each side is), files: [{name, status (added, removed, changed, same), diff
    [lines], text}]}."""
    v = self.history_version(kind, name, n)
    new = self.history_files(v)
    if against == "now":
      old, new = new, self.history_now(kind, name) or {}
      a, b = f"version {n}", "now"
    else:
      m = int(n) - 1 if against in ("prev", None, "") else int(against)
      rows = self.q("SELECT * FROM versions WHERE kind=? AND name=? AND n=?", (kind, name, m)) if m > 0 else []
      old = self.history_files(rows[0]) if rows else {}
      a, b = (f"version {m}" if rows else "nothing"), f"version {n}"
    files = []
    for k in list(dict.fromkeys([*new, *old])):
      x, y = old.get(k), new.get(k)
      status = "added" if x is None else "removed" if y is None else "same" if x == y else "changed"
      diff = [] if status == "same" else list(difflib.unified_diff(
        (x or "").splitlines(), (y or "").splitlines(), fromfile=f"{k} ({a})", tofile=f"{k} ({b})", lineterm="", n=3))[2:]
      files.append({"name": k, "status": status, "diff": diff, "text": y if y is not None else x})
    return {"a": a, "b": b, "files": files}

  def history_restore(self, kind, name, n) -> dict:
    """What the page loads to restore version n (not saved: it is saved as any change, checked as a whole):
    {raw: the TOML (a study: its study.toml), toml_only: a study whose other files are as they are now (its TOML
    is enough: its comments stay), form: else the study's form of that version}."""
    v = self.history_version(kind, name, n)
    if v["origin"] == "deleted":
      raise ValueError(f"version {n} is the removal: restore the one before it")
    files = self.history_files(v)
    gone = self.history_last(kind, name)["origin"] == "deleted"
    if kind in ("machines", "codes"):  # (one of before a rename: under the name it has now, as saving it renames it)
      raw = files.get(TOML_KEY, "")
      if v["as_name"] != name and not gone:
        raw = re.sub(rf"^(\s*\[\[?\s*{kind}\.){re.escape(v['as_name'])}(?=\s*[\].])", lambda m: m[1] + name, raw, flags=re.M)
      return {"raw": raw}
    from .studies import study_to_form
    now = {} if gone else self.history_now(kind, name) or {}
    main = Path(self.history_where(kind, name) or v["path"] or "study.toml").name if not gone else next(iter(files), "study.toml")
    raw = files.get(main, next(iter(files.values()), ""))
    rest = lambda d: {k: t for k, t in d.items() if k != main}  # noqa: E731
    if not gone and rest(files) == rest(now):
      return {"raw": raw, "toml_only": True}
    try:
      data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as e:
      raise ValueError(f"its {main} does not read as TOML ({e}), and its other files are not those of now") from None
    with tempfile.TemporaryDirectory() as d:
      for k, t in rest(files).items():
        p = Path(d) / k
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(t)
      form = study_to_form(data, Path(d))
    if gone:  # (a new study: its id the next one; its title as it was)
      form.pop("name", None)
    else:
      form["name"] = name
    return {"raw": raw, "toml_only": False, "form": form, "deleted": gone}
