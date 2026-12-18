"""Copying a study: a new study of its saved settings (study.toml and the files it names) and its pinned commits, nothing
else (no runs, tries, results, selections, history: its own starts with "copied from 2 (v14)")."""

from __future__ import annotations
import json
import os
import re
import shutil
import tempfile
import time
import tomllib
from pathlib import Path

from ..forms import toml_value
from ..history import study_files_of
from ..studies import NAME_RE, Study, study_sources, study_toml
from ..studies.selection import is_spec


ONE_STRING = re.compile(r"""(\s*)\S+\s*=\s*(?:"(?:[^"\\\n]|\\.)*"|'[^'\n]*')(\s*#.*)?\n?""")  # (key = a string on its line, a comment after it)


def top_line(text: str, key: str, line: str) -> str | None:
  """text with the line of key in its part before the first table (outside multi-line strings) put as line ("": taken
  out; one of a string: its indent and comment kept); None: there is none."""
  lines, quote = text.splitlines(keepends=True), None
  for i, ln in enumerate(lines):
    if quote is None:
      if re.match(r"\s*\[", ln):  # (the first table)
        return None
      if re.match(rf"\s*{re.escape(key)}\s*=", ln):
        m = ONE_STRING.fullmatch(ln)
        lines[i] = m[1] + line.rstrip("\n") + (m[2] or "") + "\n" if line and m else line
        return "".join(lines)
    for d in re.findall(r"\"\"\"|'''", ln):
      quote = d if quote is None else None if quote == d else quote
  return None


def copied_text(text: str, data: dict, title: str, name: str | None) -> tuple[str, bool]:
  """study.toml's text with title, without its name (name: with name = "NAME", for a location whose directory is not the
  id): (the text, whether its comments stayed). One the lines cannot be changed in (a title over several lines, …):
  written anew from its data (comments lost)."""
  want = {k: v for k, v in data.items() if k != "name"}
  want["title"] = title
  new = top_line(text, "name", "") if "name" in data else text
  if new is not None:
    line = f"title = {toml_value(title)}\n"
    new = top_line(new, "title", line) if "title" in data else line + new
  if new is not None and name:
    new = f"name = {toml_value(name)}\n" + new
  try:
    if new is not None and tomllib.loads(new) == ({**want, "name": name} if name else want):
      return new, True
  except tomllib.TOMLDecodeError:
    pass
  return study_toml({**({"name": name} if name else {}), **want}), False


class Copying:
  """Yard: copying a study (its settings and pinned commits)."""

  def copy_files(self, d: Path, data: dict) -> tuple[list[str], list[dict]]:
    """(the files of the study in d its study.toml names, to copy: their paths in it; those not copied: [{name, why}],
    an absolute path or one outside its directory: the copy names the same file)."""
    files, absent = [], []
    for rel in sorted(str(x) for x in study_sources(data) if isinstance(x, str) and x):
      norm = os.path.normpath(rel)
      if os.path.isabs(rel) or norm == ".." or norm.startswith("../"):
        absent.append({"name": rel, "why": "outside the study's directory: the copy names the same file"})
      elif not (d / norm).is_file():
        raise ValueError(f"{rel}: not there ({d / norm}): put it right first")
      else:
        files.append(norm)
    return files, absent

  def copy_locations(self, f: Path) -> tuple[list[dict], str | None]:
    """(the study locations, each with its next id; the pattern of the one f is in, else of the first)."""
    locs = [{**x, "id": self.new_study_id(x)} for x in self.study_locations()]
    f = Path(os.path.normpath(f))
    for x in locs:
      if f.is_relative_to(x["dir"]) and len(parts := f.relative_to(x["dir"]).parts) > 1 and Path(*parts[1:]) == Path(x["file"]):
        return locs, x["pattern"]
    return locs, locs[0]["pattern"] if locs else None

  def copy_title(self, title: str) -> str:
    """title (copy); (copy 2), … if a study has it already."""
    have = {s.title for s in self.studies().values() if isinstance(s, Study)}
    n = 1
    while (t := f"{title} (copy{'' if n == 1 else f' {n}'})") in have:
      n += 1
    return t

  def copy_selections(self, data: dict) -> list[dict]:
    """The saved selections its plots take ([{name, plots}]): not copied, those plots of the copy take the current runs."""
    out = {}
    for i, p in enumerate(x for x in data.get("plot") or [] if isinstance(x, dict)):
      if isinstance(p.get("data"), str) and p["data"].strip() and not is_spec(p["data"]):
        out.setdefault(p["data"].strip(), []).append(str(p.get("name") or p.get("title") or f"plot {i + 1}"))
    return [{"name": k, "plots": v} for k, v in out.items()]

  def copy_source(self, name) -> tuple[Path, Study, dict]:
    """(its study.toml, the study, its version now: {id, n, text (of study.toml), data (as it reads: not the study's, which
    reading it fills in)}) of a study to copy; one that does not read: a ValueError."""
    f, s = self.study_entry(name)
    if not isinstance(s, Study):
      raise ValueError(f"{name} does not read: put it right first ({s['error']})")
    self.history_sync("studies", name)  # (changed by hand: kept as such first, the copy is of that version)
    v = self.history_last("studies", name)
    try:
      text = f.read_text()
      data = tomllib.loads(text)
    except (OSError, tomllib.TOMLDecodeError) as e:
      raise ValueError(f"{name} does not read: put it right first ({e})") from None
    return f, s, {"id": v["id"] if v else None, "n": v["n"] if v else None, "text": text, "data": data}

  def copy_look(self, name) -> dict:
    """What copying a study would do (the dialog): {name, title (of the copy, as proposed), version (n), files (copied),
    absent [{name, why}], commit, pins {key: sha}, selections [{name, plots}], locations [{pattern, dir, file, id}], location
    (where it is), error}."""
    out = {"name": name, "title": None, "version": None, "files": [], "absent": [], "commit": None, "pins": {},
           "selections": [], "locations": [], "location": None, "error": None}
    try:
      f, s, v = self.copy_source(name)
      files, absent = self.copy_files(f.parent, v["data"])
      locs, own = self.copy_locations(f)
    except ValueError as e:
      return {**out, "error": str(e)}
    out.update(title=self.copy_title(s.title), version=v["n"], files=[f.name, *files], absent=absent, commit=s.commit,
               pins=self.pins(name) if s.commit == "pin" else {}, selections=self.copy_selections(v["data"]), locations=locs,
               location=own)
    if not locs:
      out["error"] = "no place for new studies: studies = [\"DIR/*/study.toml\"] in the configuration"
    return out

  def copy_id(self, new, loc: dict):
    """A ValueError if new cannot be the copy's id in location loc."""
    if not new or not NAME_RE.fullmatch(new):
      raise ValueError(f"id {new!r}: letters, digits, _, - and . (not first)")
    why = ("a study has it" if new in self.studies() else
           f"{Path(loc['dir']) / new} is there" if os.path.lexists(Path(loc["dir"]) / new) else
           "runs of a study of that id are kept" if self.q("SELECT 1 FROM runs WHERE study=? LIMIT 1", (new,)) else
           "Tries or Runs of a study of that id are kept" if self.q("SELECT 1 FROM batches WHERE study=? LIMIT 1", (new,)) else
           "a study of that id has pinned commits" if self.q("SELECT 1 FROM studies WHERE name=?", (new,)) else None)
    if why:
      raise ValueError(f"id {new} is taken: {why}")

  def copy_study(self, name, id=None, title=None, location=None) -> dict:
    """A new study of a study's settings as saved (study.toml, its title changed, and the files it names, as they are)
    and its pinned commits, nothing else: id (default: the next number), title (default: "… (copy)"), location (a
    studies glob or its directory; default: where it is). Checked as a whole first (in a scratch directory beside it);
    nothing is written if it is wrong. Its history: one version, copied from the original's. {name, title, path, pins,
    from: {name, n}, files, absent, selections, notes}."""
    f, s, v = self.copy_source(name)
    files, absent = self.copy_files(f.parent, v["data"])
    locs, own = self.copy_locations(f)
    where = str(location or "").strip() or own
    loc = next((x for x in locs if where in (x["pattern"], x["dir"]) or os.path.normpath(os.path.abspath(os.path.expanduser(where))) == x["dir"]), None)
    if not loc:
      raise ValueError(f"location {where!r}: one of " + (", ".join(x["dir"] for x in locs) or "none (studies = [\"DIR/*/study.toml\"] in the configuration)"))
    new = str(id).strip() if id not in (None, "") else loc["id"]
    self.copy_id(new, loc)
    title = " ".join(str(title or "").split()) or self.copy_title(s.title)
    target = Path(loc["dir"]) / new
    study_rel = Path(loc["file"])  # (study.toml, or def/study.toml: a directory whose name is not the id)
    for rel in [x["name"] for x in absent if not os.path.isabs(x["name"])]:  # (named relative to it: the same file from there?)
      if os.path.normpath(target / study_rel.parent / rel) != os.path.normpath(f.parent / rel):
        raise ValueError(f"{rel}: outside the study's directory, from {loc['dir']} another file: copy it to "
                         f"{os.path.dirname(f.parent)}, or name it by its absolute path first")
    text, kept = copied_text(v["text"], v["data"], title, new if study_rel.parent != Path(".") else None)
    notes = [] if kept else ["study.toml written anew (its comments not kept): its title could not be changed in its lines"]
    notes += [f"{x['name']}: not copied, {x['why']}" for x in absent]
    sel = self.copy_selections(v["data"])
    notes += [f"plots {', '.join(x['plots'])}: take the saved selection {x['name']}, not copied: the current runs instead" for x in sel]
    target.parent.mkdir(parents=True, exist_ok=True)
    check = Path(tempfile.mkdtemp(prefix=f".{new}.check-", dir=target.parent))  # (hidden: no study glob finds it)
    try:
      d = check / study_rel.parent
      d.mkdir(parents=True, exist_ok=True)
      for rel in files:
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_bytes((f.parent / rel).read_bytes())
      (d / study_rel.name).write_text(text if study_rel.parent != Path(".") else f"name = {toml_value(new)}\n" + text)
      try:
        c = Study(d / study_rel.name, self.config())
        if c.when_gone:
          raise ValueError(c.when_gone[0])
        c.points()
      except ValueError as e:
        raise ValueError(str(e).replace(str(check), str(target))) from None
      (d / study_rel.name).write_text(text)
      with self.history_hold("studies", new):
        try:
          check.rename(target)
        except OSError:
          raise ValueError(f"id {new} is taken: {target} is there") from None
        self.history_aside("studies", new)  # (a removed study's of that id: kept apart)
        self.history_record("studies", new, study_files_of(target / study_rel), "copied", f"copied from {name} (v{v['n']})",
                            str(target / study_rel), source=v["id"])
        pins = self.pins(name) if s.commit == "pin" else {}
        self.x("INSERT INTO studies (name, path, pins, created) VALUES (?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
               "path=excluded.path, pins=excluded.pins", (new, str(target / study_rel), json.dumps(pins), time.time()))
    finally:
      shutil.rmtree(check, ignore_errors=True)
    self.changed()
    self.event("copy", "study", name, f"copied to {new}", {"version": v["id"]}, {"copy": new, "title": title, "n": v["n"]})
    return {"name": new, "title": title, "path": str(target / study_rel), "dir": str(target), "pins": pins,
            "from": {"name": name, "title": s.title, "n": v["n"]}, "files": [study_rel.name, *files], "absent": absent,
            "selections": sel, "notes": notes}
