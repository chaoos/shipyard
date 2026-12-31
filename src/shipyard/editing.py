"""Editing the configuration (the page)."""

from __future__ import annotations
import contextlib
import difflib
import hashlib
import json
import re
import socket
import time
import tomllib
from pathlib import Path

from .clones import clone_refs
from .hub import Conflict, NotFound
from .common import ACTIVE, HUB_DIR, FieldError, log
from .config import BY_DEFAULT, BY_UNSET, Config, TYPES
from .inherit import inherited
from .impact import Impact, env_changes, removed_refs, study_data, study_targets, studies_on
from .forms import entity_text, entity_toml, from_form, set_toml_key, to_form
from .history import TOML_KEY, toml_changes
from .logs import STANDARD_BUILD_TYPES, project_build_types
from .buildsys import (RESERVED, SCAN_AGE, SCANNED, SPEC, configured_targets, make_dirs, path_problem, scan_cmake, scan_project,
                       visible_presets)
from .machines import Machine
from .machinetest import machine_fingerprint
from .names import base_of, env_of
from .runs.helpers import UNDER_WAY
from .runs.repeats import UNDER_WAY as ATT_UNDER_WAY
from .studies import run_dir_name


class Editing(Impact):
  """Yard: editing the configuration."""

  # editing the configuration (the page)
  def config_view(self) -> dict:
    out = {"path": str(self.config_path), "dir": str(self.config_path.parent), "error": None, "machines": {},
           "codes": {}, "deleted": [], "example": str(HUB_DIR / "shipyard.example.toml"),
           "titles": {"machines": {}, "codes": {}}, "order": {"machines": [], "codes": []}, "next_id": {},
           "hostname": socket.gethostname().split(".")[0] or "this computer"}  # (Add this computer: its title)
    try:
      cfg = self.config()
    except ValueError as e:
      out["error"] = str(e)
    # (after reading it: that read records a file removed on disk)
    out["deleted"] = self.history_deleted(("machines", "codes"))
    if out["error"]:
      return out
    sd = study_data(cfg)
    st = study_targets(cfg, sd)
    for kind in ("machines", "codes"):
      for name, d in getattr(cfg, kind).items():
        f, alone = cfg.origin[(kind, name)], cfg.alone(kind, name)
        raw = self.entity_now(cfg, kind, name)
        out[kind][name] = {"id": name, "title": cfg.title(kind, name), "form": to_form(kind, d), "file": str(f), "alone": alone,
                           "raw": raw, "base": text_base(raw), "named_in": self.named_in(cfg, kind, name)}  # (Delete: refused)
        if kind == "machines":  # (Delete: they no longer plan without it)
          out[kind][name]["studies"] = [{"id": n, "title": st[n][2]} for n, _ in studies_on(cfg, name, st)]
          out[kind][name]["env_named"] = self.env_named(cfg, name, sd)  # (renaming an environment rewrites them)
          out[kind][name]["root_resolved"] = self.root(Machine(self, name, d), resolve=False)  # (as last asked there, or None)
        if kind == "codes":
          out[kind][name]["refs"] = clone_refs(d.get("path", ""), kinds=True)  # (for its branch field)
          try:
            out[kind][name]["build_types"] = project_build_types(d.get("path", ""))
          except Exception:
            out[kind][name]["build_types"] = []
          listed = []  # (the targets offered for targets: those its configuration names, and what its builds listed)
          for row in self.q("SELECT targets FROM listings WHERE code=? AND targets IS NOT NULL ORDER BY at DESC", (name,)):
            listed += [t for t in json.loads(row["targets"]) if t not in listed]
          out[kind][name]["targets_known"] = {"configured": configured_targets(d), "listed": listed[:3000]}
    out["titles"], out["order"] = cfg.titles(), {kind: list(getattr(cfg, kind)) for kind in ("machines", "codes")}
    out["next_id"] = {kind: self.new_entity_id(kind, cfg) for kind in ("machines", "codes")}  # (shown only: given when added)
    out["renamed_outside"] = self.renamed_outside(cfg, out["deleted"])  # (a banner: shipyard renamed takes them along)
    out["standard_build_types"], out["ssh_hosts"] = STANDARD_BUILD_TYPES, ssh_hosts()
    return out

  def renamed_outside(self, cfg: Config, deleted: list[dict]) -> list[dict]:
    """Machines and codes renamed by hand, as it seems, their builds and history not taken along (shipyard renamed):
    [{kind, old, new, old_title, new_title}]: one removed outside shipyard that still has builds, and one (only one)
    found within a minute of that with the same settings (its one table, whatever its key). Not once dismissed
    (setting renamed_hint:KIND:OLD). deleted: history_deleted's."""
    out = []
    for d in deleted:
      kind, old = d["kind"], d["key"]
      if kind not in ("machines", "codes") or "~" in old or d["note"] != "outside shipyard" or self.setting(f"renamed_hint:{kind}:{old}"):
        continue
      if not (self.q("SELECT 1 FROM builds WHERE machine=? OR substr(machine, 1, ?)=? LIMIT 1", (old, len(old) + 1, old + "%"))
              if kind == "machines" else self.q("SELECT 1 FROM builds WHERE code=? LIMIT 1", (old,))):
        continue
      before = self.q("SELECT * FROM versions WHERE kind=? AND name=? AND n<? ORDER BY n DESC LIMIT 1", (kind, old, d["n"]))
      was = self.history_files(before[0]).get(TOML_KEY) if before else None
      if was is None:
        continue
      found = [v["name"] for v in self.q(  # (as found: the first version of one, or its first since it was removed)
        """SELECT * FROM versions v WHERE kind=? AND origin='found' AND at BETWEEN ? AND ? AND NOT EXISTS
           (SELECT 1 FROM versions w WHERE w.kind=v.kind AND w.name=v.name AND w.n > v.n AND w.origin='deleted')""",
        (kind, d["at"] - 60, d["at"] + 60))
        if v["name"] in getattr(cfg, kind) and toml_changes(was, self.history_files(v).get(TOML_KEY, ""), kind) == []]
      if len(found) == 1:
        out.append({"kind": kind, "old": old, "new": found[0], "old_title": d["title"] or old, "new_title": cfg.title(kind, found[0])})
    return out

  def named_in(self, cfg: Config, kind, name) -> list[dict]:
    """Where codes name the machine or code: [{code, where (e.g. .needs, .on.M, .variants.V.machines)}]."""
    out = []
    for c, d in cfg.codes.items():
      layers = [("", d), *[(f".on.{m}", l) for m, l in d.get("on", {}).items()],
                *[(f".variants.{v}", l) for v, l in d.get("variants", {}).items()]]
      for where, l in layers:
        if kind == "codes" and name in cfg.needs_of(l) and c != name:
          out.append({"code": c, "where": f"{where}.needs"})
        if kind == "machines" and any(base_of(m) == name for m in l.get("machines", [])):
          out.append({"code": c, "where": f"{where}.machines"})
      if kind == "machines":
        out += [{"code": c, "where": f".on.{m}"} for m in d.get("on", {}) if base_of(m) == name]
    return out

  def references(self, cfg: Config, kind, name) -> list[str]:
    """named_in as TOML paths: codes.C.needs, …."""
    return [f"codes.{r['code']}{r['where']}" for r in self.named_in(cfg, kind, name)]

  def without(self, cfg: Config, kind, name) -> tuple[Path, str | None]:
    """(the file the machine or code is in, its text without it; None: remove the file)."""
    f = cfg.origin[(kind, name)]
    if cfg.alone(kind, name):
      return f, None
    text = cfg.read(f)
    rest = entity_text(text, kind, name)[1]
    expect = tomllib.loads(text)
    del expect[kind][name]
    got = tomllib.loads(rest)
    norm = lambda d: {k: v for k, v in d.items() if v not in ({}, [])}  # noqa: E731
    if norm(got) != norm(expect):
      raise ValueError(f"{kind[:-1]} {name} cannot be taken out of {f} by itself (is it written as dotted keys or an "
                       "inline table?): move it into a file of its own by hand")
    return f, rest

  def entity_plan(self, kind, name, form=None, raw=None, create=False, data=None, renames=None, draft=False,
                  restore_of=None) -> dict:
    """What saving a machine or code would write, after every check that comes before writing (its TOML, its id, its
    title, the file it goes into; environments renamed: not while builds or runs are under way there): {cfg (the
    configuration now), new (its id), data (its table), text (its TOML), overrides {file: text}, target (its file),
    also [the codes and studies a rename rewrites: rename_overrides], notes [a machine's: machine_notes]}; a code that
    names an environment removed: refused (removed_refs). draft: a title missing or taken is not refused
    (its Summary says so). restore_of: a removed one made again from the form keeps its id (kept_id).
    To be saved: under self.lock."""
    if kind not in ("machines", "codes"):
      raise NotFound(f"No such kind: {kind} (machines, codes)")
    what = kind[:-1]
    cfg = self.config()
    if not create and (kind, name) not in cfg.origin:
      raise NotFound(f"No {what} {name}")
    if raw is not None:
      try:
        parsed = tomllib.loads(raw)
      except tomllib.TOMLDecodeError as e:
        raise ValueError(f"TOML: {e}") from None
      names = list(parsed.get(kind, {}))
      if set(parsed) != {kind} or len(names) != 1:
        raise ValueError(f"Expected the tables of one {what}: [{kind}.ID], [{kind}.ID.…]")
      new, text = names[0], raw.strip("\n") + "\n"
      data = parsed[kind][new]
      if not create and new != name:
        raise FieldError(f"[{kind}.{new}]: the id of {what} {cfg.title(kind, name)} is {name} and does not change (its builds, "
                         "runs and directories go by it): change its title", ["id"])
      if not re.fullmatch(r"[\w-]+", new):
        raise ValueError(f"[{kind}.{new}]: an id is letters, digits, _ and -")
      if create and (kind, new) in cfg.origin:
        raise ValueError(f"There is a {what} {new} already")
      j = create and next((j for j in getattr(cfg, kind) if (cfg.explicit_title(kind, j) or "").casefold() == new.casefold()), None)
      if j:
        raise ValueError(f"{new} is the title of {what} {j}: choose another id")
    else:
      new = (self.kept_id(kind, cfg, restore_of) or self.new_entity_id(kind, cfg)) if create else name
      if data is None:
        form = form or {}
        data = from_form(kind, form, new)
        if kind == "codes":
          needs_by_id(cfg, data)
        if not create:  # (what the form does not show stays: edit it as TOML)
          old = getattr(cfg, kind)[name]
          if "run" in old and "run_env" not in form:
            data["run"] = old["run"]
          if "title" in old and "title" not in form:
            data["title"] = old["title"]
          if kind == "machines":
            if "flags" in old and "flags" not in form:
              data["flags"] = old["flags"]
            back = {n: o for o, n in (renames or {}).items()}
            for e, el in data.get("envs", {}).items():
              was = (old.get("envs") or {}).get(back.get(e, e), {})
              if "run" in was and "run_env" not in (form.get("envs") or {}).get(e, {}):
                el["run"] = was["run"]
              if "flags" in was and "flags" not in (form.get("envs") or {}).get(e, {}):
                el["flags"] = was["flags"]
        if not draft:
          bad = self.title_problem(cfg, kind, new, data.get("title"), create)
          if bad:
            raise FieldError(bad, ["title"], what)
      text = entity_toml(kind, new, data)
    overrides, target = {}, cfg.dir / kind / f"{new}.toml"
    if not create:
      old, rest = self.without(cfg, kind, name)
      if rest is None:
        target = old  # (a file of its own already: it stays where it is)
      else:
        overrides[old] = rest
    if target.exists() and target not in overrides and not (not create and target == cfg.origin[(kind, name)]):
      raise ValueError(f"{target} exists already (and is not this {what}'s)")
    overrides[target] = text
    also, notes = [], []
    if kind == "machines" and isinstance(data, dict):
      if not create:
        real, gone = env_changes(cfg, data, name, renames)
        if renames:
          was = set(cfg.machines[name].get("envs") or {})
          self.refuse_under_way(cfg, name, [o for o in renames if o in was or not o])
          also = self.rename_overrides(cfg, name, real, overrides)
        refs = removed_refs(cfg, data, name, renames)
        if refs:  # (all of them, not only the first one Config's check finds)
          gone = [f"{name}%{e}" for e in gone]
          raise ValueError(f"{', '.join(gone)} {'is' if len(gone) == 1 else 'are'} named in {', '.join(refs)}: change those first")
      notes = self.machine_notes(cfg, data, new, renames, create)
    return {"cfg": cfg, "new": new, "data": data, "text": text, "overrides": overrides, "target": target, "also": also,
            "notes": notes}

  def refuse_under_way(self, cfg: Config, machine, envs):
    """Environments of the machine are not renamed while builds, runs or attempts are under way there ("": the machine's own)."""
    for e in envs:
      t = target_of(machine, e)
      b = self.one(f"SELECT COUNT(*) AS n FROM builds WHERE machine=? AND state IN ({','.join('?' * len(ACTIVE))})",
                   (t, *ACTIVE))["n"]
      r = self.one(f"SELECT COUNT(*) AS n FROM runs WHERE target=? AND state IN ({','.join('?' * len(UNDER_WAY))})",
                   (t, *UNDER_WAY))["n"]
      at = self.one(f"SELECT COUNT(*) AS n FROM attempts WHERE target=? AND state IN ({','.join('?' * len(ATT_UNDER_WAY))})",
                    (t, *ATT_UNDER_WAY))["n"]
      if b or r or at:
        what = " and ".join(([f"{b} builds"] if b else []) + ([f"{r} runs"] if r else []) + ([f"{at} attempts"] if at else []))
        where = f"environment {e}" if e else "the builds without environment"
        raise ValueError(f"{where} of {cfg.title('machines', machine)}: {what} under way there: rename it once they "
                         "ended (or cancel them)")

  def save_entity(self, kind, name, form=None, raw=None, create=False, data=None, renames=None,
                  origin=None, restore=None, restore_of=None, base=None, force=False, note=None) -> dict:
    """Create or change a machine or code (kind: machines, codes), from the page's form or as TOML.
    It goes into a file of its own, <config dir>/<kind>/<id>.toml (taken out of a file it shares
    with others); the whole configuration is checked before anything is written. Its id never changes (a new one
    from the form: the next number, a removed one made again its own; as TOML: the table's key), its title can. Renaming variants of a code or
    environments of a machine (renames {old: new}; "": the machine without environments) moves their builds
    (rename_history); an environment's runs too, and the codes and studies that name it are rewritten in the same
    write (rename_overrides), each a version of its own. What it would write, without writing: config_draft. Each
    save is a version of it (history): origin (default: TOML or form), restore: the version it restores (restore_of:
    of a removed one, its history's key: the new one's history goes on from it), note: the user's (its first line,
    up to 200 characters). base: what the page had when it opened it (entity_base): changed since (its file, another
    page), a Conflict, unless force."""
    with self.lock, contextlib.ExitStack() as ends:
      if not create and base and not force:
        self.check_base(kind, name, base)
      p = self.entity_plan(kind, name, form=form, raw=raw, create=create, data=data, renames=renames, restore_of=restore_of)
      cfg, new, text, overrides, target, what = p["cfg"], p["new"], p["text"], p["overrides"], p["target"], kind[:-1]
      after = Config(cfg.path, overrides)
      self.check_renders(cfg, after, self.was_key(cfg, after, kind, name, renames))  # (raises if it would not be valid)
      if create and restore_of:
        self.history_check_restore_of(kind, restore_of)
      if not create:
        self.history_sync(kind, name)  # (as it was: if the history does not have it yet)
      also = [a for a in p["also"] if a["rewritten"]]
      for a in also:
        self.history_sync(a["kind"], a["name"])
      if parts := self.renamed_parts(cfg, after, kind, name, renames) if not create else {}:
        self._renaming = True  # (who only shows waits, too, until its builds and runs have gone along: config)
        ends.callback(setattr, self, "_renaming", False)
      with contextlib.ExitStack() as held:
        for k, n in [(kind, new), *((a["kind"], a["name"]) for a in also)]:
          held.enter_context(self.history_hold(k, n))
        self.write_config(overrides)
        if create and restore_of:  # (restored from a removed one: that one's history goes on)
          self.history_rename(kind, restore_of, new)
        notes = [f"restored version {int(restore)}" + (f" of removed {what} {restore_of.split('~')[0]}" if restore_of else "")] if restore else []
        notes += [x[:200] for x in str(note or "").strip().splitlines()[:1]]
        version = self.history_saved(kind, new, "restore" if restore else "created" if create else origin or ("TOML" if raw is not None else "form"),
                                     "; ".join(notes) or None, {"TOML": text})
        for a in also:
          self.history_saved(a["kind"], a["name"], "rename", a["note"])
      moved = []
      for o, n in parts.items():
        if kind == "codes":
          moved.append(f"variant {o} → {n}: {self.rename_history('variants', o, n, code=name)} builds")
          continue
        runs = {}
        k = self.rename_machine(target_of(name, o), target_of(name, n), runs)
        if k or runs["moved"] or runs["attempts"]:
          moved.append(f"{'environment ' + o if o else 'builds without environment'} → {n or '(none)'}: {k} builds, "
                       f"{runs['moved']} runs" + (f", {runs['attempts']} attempts" if runs["attempts"] else ""))
      return {"name": new, "id": new, "title": after.title(kind, new), "file": str(target), "moved": moved, "version": version,
              "also": [{k: a[k] for k in ("file", "kind", "name", "title", "why")} for a in also]}

  def renamed_parts(self, cfg: Config, after: Config, kind, name, renames) -> dict:
    """Of renames ({old: new}: variants of code name, environments of machine name, "": its builds without one) those
    that happen with after: the old one gone, the new one new."""
    if not renames or (kind, name) not in after.origin:
      return {}
    if kind == "codes":
      was, now = set(cfg.variants(name)), set(after.variants(name))
    else:
      was = {env_of(t) or "" for t in cfg.target_names(name)} | ({""} if name in cfg.no_envs else set())  # ("": its builds without one)
      now = {env_of(t) or "" for t in after.target_names(name)}
    return {o: n for o, n in renames.items() if o in was and o not in now and n in now and n not in was}

  def was_key(self, cfg: Config, after: Config, kind, name, renames):
    """(code, machine, variant) of a build with after -> the same build as saved: of a renamed variant or environment
    (renamed_parts), the old one."""
    back = {n: o for o, n in (self.renamed_parts(cfg, after, kind, name, renames) if name else {}).items()}

    def was_key(k):
      c, m, v = k
      if kind == "codes" and c == name and v in back:
        return c, m, back[v]
      if kind == "machines" and base_of(m) == name and (env_of(m) or "") in back:
        return c, target_of(name, back[env_of(m) or ""]), v
      return k
    return was_key

  def config_draft(self, kind, name, form=None, raw=None, renames=None, base=None, restore_of=None) -> dict:
    """A machine or code as the page's form (or TOML) has it, checked as Save checks it, nothing written (its
    Summary). It never raises for a problem of the draft (only NotFound). {toml, file, name and id (a new one's: the
    next number), errors [{msg, path, step}] (what Save refuses before the builds), error (the first, or the first
    build Save refuses), targets [{code, machine, variant, error, was, stale, changes, new}] (the builds of the code, or
    on the machine, and any other that fails anew: error with it, was as saved; changes: its recipe changes; stale: and
    it was built; new: no such build as saved), dropped and stale [{code, machine, variant}] (no longer built; to build again),
    files [{file, action (write, create, remove; unchanged: a note only), diff [lines], same (its own file: what it holds
    stays), why (a code or study a rename rewrites: what in it)}], changed
    (a file's text changes), base (entity_base now), stale_base (base given, and it changed since), form (of raw),
    notes [{msg, step, level}] (a machine's: what else saving it does, machine_notes), warnings [a code's path that is
    no git clone here: path_problem; Save does not refuse it]}.
    Renamed variants and environments (renames) count as the same builds; restore_of: as Save's."""
    if kind not in ("machines", "codes"):
      raise NotFound(f"No such kind: {kind} (machines, codes)")
    out = {"toml": None, "file": None, "name": None, "id": None, "errors": [], "error": None, "targets": [], "dropped": [],
           "stale": [], "files": [], "changed": False, "base": None, "stale_base": False, "notes": [], "warnings": [], "fingerprint": None}

    def refused(e):
      out["errors"].append({"msg": str(e), "path": getattr(e, "path", None), "step": getattr(e, "step", None)})
      out["error"] = out["errors"][0]["msg"]
      return out
    with self.one_answer():
      try:
        cfg = self.config()
      except ValueError as e:
        return refused(e)
      if name and (kind, name) not in cfg.origin:
        raise NotFound(f"No {kind[:-1]} {name}")
      out["base"] = self.entity_base(cfg, kind, name) if name else None
      out["stale_base"] = bool(base) and base != out["base"]
      try:
        p = self.entity_plan(kind, name, form=form, raw=raw, create=not name, renames=renames, draft=True, restore_of=restore_of)
      except ValueError as e:
        return refused(e)
      new, target = p["new"], p["target"]
      out.update(toml=p["text"], file=str(target), name=new, id=new, notes=p["notes"])
      w = kind == "codes" and isinstance(p["data"], dict) and path_problem(p["data"].get("path"))
      out["warnings"] = [w] if w else []  # (not refused: the clone may come later)
      for f, text in sorted(p["overrides"].items(), key=lambda x: x[0] != target):  # (its own file first)
        was = f.read_text() if f.exists() else ""
        x = {"file": str(f), "action": "remove" if text is None else "write" if f.exists() else "create",
             "diff": list(difflib.unified_diff(was.splitlines(), (text or "").splitlines(), lineterm="", n=3))[2:]}
        if f == target:
          x["same"] = bool(name) and same_toml(self.entity_now(cfg, kind, name), text)
        why = next((a["why"] for a in p["also"] if a["file"] == str(f)), None)
        if why is not None:
          x["why"] = why
        out["files"].append(x)
      out["files"] += [{"file": a["file"], "action": "unchanged", "diff": [], "why": a["why"]}  # (a note only)
                       for a in p["also"] if not a["rewritten"]]
      out["changed"] = any(x["diff"] for x in out["files"])
      try:
        after = Config(cfg.path, p["overrides"])  # (checked: its form can be made)
        out["fingerprint"] = machine_fingerprint(after.machines[new]) if kind == "machines" else None  # (of a Test of it)
        if raw is not None:
          out["form"] = to_form(kind, p["data"])
        before, now = self.render_all(cfg), self.render_all(after)
      except Exception as e:  # (any problem of the configuration with it: shown, not raised)
        return refused(e)
      was_key = self.was_key(cfg, after, kind, name, renames)
      out["error"] = render_problem({k: r["error"] for k, r in before.items() if "error" in r},
                                    {k: r["error"] for k, r in now.items() if "error" in r}, was_key)
      mine = (lambda k: k[0] == new) if kind == "codes" else (lambda k: base_of(k[1]) == new)
      as_dict = lambda k: {"code": k[0], "machine": k[1], "variant": k[2]}  # noqa: E731
      seen = set()
      for k, r in now.items():
        o = was_key(k)
        seen.add(o)
        w = before.get(o)
        changes = bool(w and "recipe" in w and "recipe" in r and w["recipe"] != r["recipe"])
        stale = changes and self.last(*o) is not None
        if stale:
          out["stale"].append(as_dict(k))
        if mine(k) or (r.get("error") and r.get("error") != (w or {}).get("error")):
          out["targets"].append(dict(as_dict(k), error=r.get("error"), was=(w or {}).get("error"), stale=stale, changes=changes,
                                     new=w is None))
      out["dropped"] = [as_dict(k) for k in before if k not in seen and (k[0] == name if kind == "codes" else base_of(k[1]) == name)]
      return out

  def config_explain(self, name, form=None, raw=None, want=None) -> dict:
    """How the commands of a build of a code would come about with the form (or TOML) as it is, not saved
    (explain_draft; name None: a new one)."""
    with self.one_answer():
      p = self.entity_plan("codes", name, form=form, raw=raw, create=not name, draft=True)
      return self.explain_draft(p["cfg"], p["overrides"], p["new"], want or {})

  @staticmethod
  def entity_now(cfg: Config, kind, name) -> str:
    """The text of a machine or code as it is now (config_view's raw: the whole file when it is alone in it)."""
    text = cfg.read(cfg.origin[(kind, name)])
    return text if cfg.alone(kind, name) else entity_text(text, kind, name)[0]

  def entity_base(self, cfg: Config, kind, name) -> str:
    """What a page had when it opened a machine or code: of its text now (entity_now), text_base."""
    return text_base(self.entity_now(cfg, kind, name))

  def check_base(self, kind, name, base):
    """A Conflict (409, with its text now: current) when the machine or code is no longer as the page had it (base)."""
    cfg = self.config()
    if (kind, name) in cfg.origin and self.entity_base(cfg, kind, name) != base:
      raise Conflict(f"{kind[:-1]} {cfg.title(kind, name)} changed since you opened it (in its file or another page)",
                     current=self.entity_now(cfg, kind, name))

  def title_problem(self, cfg: Config, kind, id, title, create=False) -> str | None:
    """What is wrong with the title of machine or code id (None: nothing): one line, no other's id, nor another's title
    (without case); a new one needs one."""
    if not title:
      return f"a title: the name shown (the id is given: {id})" if create else None
    ok, what = TYPES["title"]
    if not ok(title):
      return f"{kind}.{id}.title: expected {what}, not {title!r}"
    j = next((j for j in getattr(cfg, kind) if j != id and j.casefold() == title.casefold()), None)
    if j is not None:
      return f'{kind}.{id}.title: "{title}" is the id of {kind[:-1]} {j} (titles are unique, and no other\'s id)'
    j = next((j for j in getattr(cfg, kind) if j != id and (cfg.explicit_title(kind, j) or "").casefold() == title.casefold()), None)
    if j is not None:
      return f'{kind}.{id}.title: "{title}" is also the title of {kind[:-1]} {j} (titles are unique)'
    return None

  @staticmethod
  def kept_id(kind, cfg: Config, restore_of) -> str | None:
    """Of a removed one made again (restore_of: its history's key), its own id, as its TOML keeps it: while no other
    has it (id, file, title); else None (the next number)."""
    i = (restore_of or "").split("~")[0]
    if not re.fullmatch(r"[\w-]+", i) or (kind, i) in cfg.origin or (cfg.dir / kind / f"{i}.toml").exists():
      return None
    return None if any((cfg.explicit_title(kind, j) or "").casefold() == i.casefold() for j in getattr(cfg, kind)) else i

  def new_entity_id(self, kind, cfg: Config) -> str:
    """The id of a new machine or code: the next number not taken, never one used before. Taken: the ids, the files
    of kind, every title; what the database names (builds, runs, settings, pins, history: of one removed too)."""
    taken = {*getattr(cfg, kind), *(p.stem for p in (cfg.dir / kind).glob("*.toml")),
             *(t.casefold() for i in getattr(cfg, kind) if (t := cfg.explicit_title(kind, i)))}
    col = "machine" if kind == "machines" else "code"
    for table in ("builds", "checks", "listings", "cmake_cache"):
      taken |= {base_of(r[col]) for r in self.q(f"SELECT DISTINCT {col} FROM {table}")}
    if kind == "machines":
      for table in ("runs", "arrays"):
        taken |= {base_of(r["target"] or "") for r in self.q(f"SELECT DISTINCT target FROM {table}")}
      taken |= {r["key"].split(":")[1] for r in self.q("SELECT key FROM settings WHERE key LIKE 'disconnected:%' OR key LIKE 'root:%'")}
    else:
      for r in self.q("SELECT DISTINCT deps FROM builds WHERE deps IS NOT NULL"):
        taken |= set(json.loads(r["deps"] or "{}"))
      for r in self.q("SELECT pins FROM studies WHERE pins IS NOT NULL"):
        taken |= {k.split(":")[0] for k in json.loads(r["pins"] or "{}")}
    taken |= {r["name"].split("~")[0] for r in self.q("SELECT DISTINCT name FROM versions WHERE kind=?", (kind,))}
    n = 1 + max((int(x) for x in taken if x.isdigit()), default=0)
    while str(n) in taken:
      n += 1
    return str(n)

  def renamed_by_hand(self, kind, old, new, code=None) -> int:
    """After renaming a machine or code (or a variant of code) in the files by hand (shipyard renamed): its builds go to
    the new id (rename_history), and its history along: the file as it is now a version changed outside shipyard,
    renamed. Returns the number of builds moved."""
    self.config()  # (read: what is there now is in the history)
    n = self.rename_history(kind, old, new, code=code)
    if kind in ("machines", "codes") and "%" not in old + new:
      with self.lock:
        scans = []  # (the scan's versions: their events go with them)
        last = self.history_last(kind, old)
        if last and last["origin"] == "deleted" and last["note"] == "outside shipyard":  # (the scan's: it was renamed)
          self.x("DELETE FROM versions WHERE id=?", (last["id"],))
          scans.append(last["id"])
        last = self.history_last(kind, new)
        if last and last["origin"] == "found":  # (the scan's: the file is old's)
          self.x("DELETE FROM versions WHERE id=?", (last["id"],))
          scans.append(last["id"])
        self.events_unversioned(scans)
        self.history_aside(kind, new)  # (a removed one's of that name: kept apart)
        self.x("UPDATE versions SET name=? WHERE kind=? AND name=?", (new, kind, old))
        self.events_rename(kind, old, new)
      with self.event_as("rename") as said:  # (the file as it is now: the rename's event)
        self.history_sync(kind, new)
      if not said:
        self.event("rename", kind[:-1], new, f"renamed {old} → {new}", loud=True)
    return n

  def rename_history(self, kind, old, new, code=None) -> int:
    """The builds (and environment checks) of a renamed machine, code or variant (of code) go to the
    new name. A machine's builds stay as they were (the same directories there); those of a code or
    variant are in directories of the old name: renamed_from says so (stale until built again).
    Returns the number of builds moved."""
    col = {"machines": "machine", "codes": "code", "variants": "variant"}[kind]
    where, args = f"{col}=?", [old]
    if kind == "variants":
      where, args = "code=? AND variant=?", [code, old]
    if kind == "machines":
      return self.rename_machine(old, new)
    with self.lock:
      n = self.one(f"SELECT COUNT(*) AS n FROM builds WHERE {where}", args)["n"]
      mark = "" if kind == "machines" else ", renamed_from=COALESCE(renamed_from, code || ':' || variant)"
      self.x(f"UPDATE builds SET {col}=?{mark} WHERE {where}", [new, *args])
      if kind == "variants":  # (its study builds: VARIANT[...]: in directories of the old name too)
        n += self.one("SELECT COUNT(*) AS n FROM builds WHERE code=? AND substr(variant, 1, ?)=?", (code, len(old) + 1, old + "["))["n"]
        self.x(f"UPDATE builds SET variant=? || substr(variant, ?){mark} WHERE code=? AND substr(variant, 1, ?)=?",
               (new, len(old) + 1, code, len(old) + 1, old + "["))
      self.x("UPDATE builds SET renamed_from=NULL WHERE renamed_from = code || ':' || variant")  # (renamed back)
      self.x(f"DELETE FROM checks WHERE {where}", [*args[:-1], new])  # (an older check of the new name)
      self.x(f"UPDATE checks SET {col}=? WHERE {where}", [new, *args])
      if kind == "codes":  # what other builds were built against
        for b in self.q("SELECT id, deps FROM builds WHERE deps LIKE ?", (f'%"{old}"%',)):
          deps = json.loads(b["deps"] or "{}")
          if old in deps:
            deps[new] = deps.pop(old)
            self.x("UPDATE builds SET deps=? WHERE id=?", (json.dumps(deps), b["id"]))
    log.info(f"{kind[:-1]} {old} renamed to {new}" + (f" (of {code})" if code else "") + f": {n} builds moved")
    return n

  def rename_machine(self, old, new, runs=None) -> int:
    """A machine renamed (its environments go along: old%E is new%E), or a target moved: M to M%E (a machine
    that now has environments), M%E to M%F, ... A target that changes its environment builds in other
    directories: its builds are stale until built again (renamed_from says where they were built). Its runs go along
    (their rows; here, each one's directory in its study's runs/, and the results anew; on the machine their directories
    stay, which the rows name), and so do attempts and their jobs. runs: a dict that gets {moved (runs), attempts}."""
    moves, seen = {}, set()
    for table, col in (("builds", "machine"), ("checks", "machine"), ("runs", "target"), ("arrays", "target"),
                       ("attempts", "target"), ("jobs", "target")):
      seen |= {r[col] for r in self.q(f"SELECT DISTINCT {col} FROM {table}") if r[col]}
    for t in seen:
      if "%" in old or "%" in new:
        if t == old:
          moves[t] = new
      elif base_of(t) == old:  # (the machine: and its environments)
        moves[t] = new + t[len(old):]
    n, moved, atts, keys = 0, 0, 0, {}
    with self.lock:
      for a, b in moves.items():
        for r in self.q("SELECT study FROM runs WHERE target=? UNION SELECT study FROM attempts WHERE target=?", (a, a)):
          keys.setdefault(r["study"], []).append((a, b))
        for r in self.q("SELECT id, dest FROM moves WHERE done=0 AND run IN (SELECT id FROM runs WHERE target=?)", (a,)):
          top, _, rest = r["dest"].partition("/")  # (files not yet in their run's directory (the study not listed): there, then)
          self.x("UPDATE moves SET dest=? WHERE id=?", (f"{top}/{run_dir_name(b)}/{rest.partition('/')[2]}", r["id"]))
        moved += self.x("UPDATE runs SET target=? WHERE target=?", (b, a))[1]
        self.x("UPDATE arrays SET target=? WHERE target=?", (b, a))
        atts += self.x("UPDATE attempts SET target=? WHERE target=?", (b, a))[1]
        self.x("UPDATE jobs SET target=? WHERE target=?", (b, a))
        n += self.one("SELECT COUNT(*) AS n FROM builds WHERE machine=?", (a,))["n"]
        mark = (", renamed_from=COALESCE(renamed_from, code || ':' || variant || '@' || machine)"
                if env_of(a) != env_of(b) else "")
        self.x(f"UPDATE builds SET machine=?{mark} WHERE machine=?", (b, a))
        self.x("UPDATE builds SET renamed_from=NULL WHERE renamed_from = code || ':' || variant || '@' || machine")  # (back)
        self.x("DELETE FROM checks WHERE machine=?", (b,))
        self.x("UPDATE checks SET machine=? WHERE machine=?", (b, a))
      if "%" not in old + new:  # (its last Test: the machine's status)
        self.x("DELETE FROM machine_tests WHERE machine=?", (new,))
        self.x("UPDATE machine_tests SET machine=? WHERE machine=?", (new, old))
    of = lambda w: new if w == old else new + w[len(old):] if "%" not in old + new and base_of(w) == old else w  # noqa: E731  (in a saved selection)
    self.selections_follow(lambda where: {k: [of(w) if k in ("machine", "target") else w for w in ws] for k, ws in where.items()})
    for key, pairs in keys.items():  # (the runs' directories copied back, and the results)
      try:
        s = self.study(key)
      except Exception as e:
        log.warning(f"study {key}: its runs' directories not moved: {e}")
        continue
      for a, b in pairs:
        src, dst = s.runs_dir / run_dir_name(a), s.runs_dir / run_dir_name(b)
        for d in sorted(src.glob("*/*")) if src.is_dir() and src != dst else []:  # (POINT/ID, into those the new one has)
          to = dst / d.relative_to(src)
          if to.exists():
            log.warning(f"study {key}: {d} stays: {to} is there already")
            continue
          to.parent.mkdir(parents=True, exist_ok=True)
          d.rename(to)
          self.rmdir_empty(d)
          self.local_moved(s, d, to)
      try:
        self.write_results(s, again=True)
      except Exception as e:
        log.warning(f"study {key}: results not rewritten: {e}")
    if runs is not None:
      runs.update(moved=moved, attempts=atts)
    log.info(f"machine {old} renamed to {new}: {n} builds, {moved} runs, {atts} attempts moved")
    return n

  def local_moved(self, s, d, to):
    """The attempts whose files here are in d (converted runs of before name it: relative to the study, or absolute) in to."""
    for was, now in ((str(d.relative_to(s.dir)), str(to.relative_to(s.dir))), (str(d), str(to))):
      self.x("UPDATE attempts SET local=? || substr(local, ?) WHERE study=? AND (local=? OR local LIKE ? ESCAPE '\\')",
             (now, len(was) + 1, s.name, was, was.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"))

  def explain_draft(self, cfg: Config, overrides: dict, code: str, want: dict) -> dict:
    """{targets [[machine, variant]], machine, variant, explain, inherited | error} of a code as a form would save it
    (want: {machine, variant}; another build of the code if it has no such one; inherited: what the build takes from
    before the code's own settings)."""
    try:
      after = Config(cfg.path, overrides)
    except ValueError as e:
      return {"targets": [], "error": str(e)}
    targets = [[m, v] for v in after.variants(code) for m in after.machines_of(code, v)]
    if not targets:
      return {"targets": [], "error": f"{code} is built nowhere (no machine, or none of its machines has an environment)"}
    m, v = want.get("machine"), want.get("variant") or "default"
    if [m, v] not in targets:
      m, v = next(([a, b] for a, b in targets if a == m), None) or next(([a, b] for a, b in targets if b == v), None) or targets[0]
    try:
      with self.as_config(after):
        r = self.render(code, m, v, explain=True)
        return {"targets": targets, "machine": m, "variant": v, "explain": self.explain_cache(r["explain"], code, m, v),
                "inherited": inherited(after, code, m, v, r["explain"], r["order"])}
    except ValueError as e:
      return {"targets": targets, "machine": m, "variant": v, "error": str(e)}

  def project_names(self, code=None, system=None, path=None) -> dict:
    """What the form's build-system fields offer for a code: {system, maps: {field: [{name, help, default, type, src}]}};
    cmake: the options its clone declares and those in CMake's caches of its builds (not advanced ones), its configure
    presets; make: the variables its Makefiles assign (?= ones also for the environment); autotools: configure's
    --enable and --with; meson: its options. A code not saved (code None, or not there): of its clone at path."""
    codes = self.config().codes
    c = codes[code] if code in codes else {"path": path or ""}
    system = system or c.get("build_system") or "custom"
    if system == "cmake":
      sc = scan_cmake(c.get("path", ""))
      opts = {o["name"]: dict(o, src=o["at"]) for o in sc["options"]}
      for row in self.q("SELECT machine, variant, entries FROM cmake_cache WHERE code=? ORDER BY at DESC", (code,)) if code in codes else []:
        for e in json.loads(row["entries"]):
          if (not e["advanced"] and e["type"] not in ("UNINITIALIZED", "INTERNAL") and e["name"] not in opts
                  and e["name"] not in RESERVED and e["name"] != "CMAKE_INSTALL_PREFIX"):
            opts[e["name"]] = {"name": e["name"], "default": e["value"], "help": e["help"], "type": e["type"],
                               "src": f"CMake's cache on {row['machine']}"}
      return {"system": system, "found": sc["found"], "path": sc["path"],
              "maps": {"options": sorted(opts.values(), key=lambda o: o["name"].lower())},
              "presets": visible_presets(sc["presets"]), "error": sc["error"]}
    if system not in SPEC:
      return {"system": system, "found": False, "maps": {}}
    sc = scan_project(system, c.get("path", ""), c.get(system) or {})
    maps = {}
    for x in sc["names"]:
      for k in [x["map"]] + (["variables"] if system == "make" and x["map"] == "environment" else []):
        maps.setdefault(k, []).append(x)
    return {"system": system, "found": sc["found"], "path": sc["path"], "error": sc.get("error"),
            "maps": {k: sorted(v, key=lambda o: o["name"].lower()) for k, v in maps.items()},
            **({"dirs": make_dirs(c.get("path", ""))} if system == "make" else {})}

  def render_all(self, cfg: Config) -> dict:
    """{(code, machine, variant): {recipe} or {error}} of every build of a configuration (render: placeholders, layers,
    the CMake preset). The saved configuration's is kept until it, a machine's root or a scan of a clone (its CMake
    files, its presets) changes."""
    roots = tuple((r["key"], r["value"]) for r in self.q("SELECT key, value FROM settings WHERE key LIKE 'root:%' ORDER BY key"))
    saved, kept, now = cfg is self._config, self._render_all, time.time()
    if (saved and kept and kept[0] is cfg and kept[1] == (cfg.mtime, roots)
            and all(SCANNED.get(k, (None,))[0] == t and now - t < SCAN_AGE for k, t in kept[3].items())):
      return kept[2]
    out = {}
    with self.as_config(cfg):
      for code in cfg.codes:
        for v in cfg.variants(code):
          for m in cfg.machines_of(code, v):
            try:
              out[(code, m, v)] = {"recipe": self.render(code, m, v)["recipe"]}
            except ValueError as e:
              out[(code, m, v)] = {"error": str(e)}
    if saved:  # (with the scans it read: a draft scanning anew renders the saved one anew too)
      now = time.time()
      self._render_all = (cfg, (cfg.mtime, roots), out, {k: t for k, (t, _) in SCANNED.items() if now - t < SCAN_AGE})
    return out

  def render_errors(self, cfg: Config) -> dict:
    """{(code, machine, variant): error} of the builds of a configuration that do not resolve."""
    return {k: r["error"] for k, r in self.render_all(cfg).items() if "error" in r}

  def check_renders(self, old: Config, new: Config, was_key=None):
    """Refuses a change that makes a build fail to resolve (placeholders, layers) that did before (was_key: of a
    build with new, the same build with old)."""
    bad = render_problem(self.render_errors(old), self.render_errors(new), was_key)
    if bad:
      raise ValueError(bad)

  def build_type_layer(self, cfg: Config, code, machine, variant) -> str:
    """Where the build type of code@machine:variant comes from: variant, machine or code (the most
    specific layer that sets it; code if none does)."""
    c = cfg.codes[code]
    v = c.get("variants", {}).get(variant, {}) if variant != "default" else {}
    on = c.get("on", {}).get(machine, {})
    by = [(f"by:{var}:{key}", layer) for var, _, key, layer in reversed(cfg.by_layers(code, machine))]
    for name, layer in (("variant", v), ("machine", on), *by, ("code", c)):
      if "build_type" in layer or "build_type" in layer.get("vars", {}):
        return name
    return "code"

  def build_types(self, code, machine, variant) -> dict:
    """What the page offers to choose from: the project's own build types and cmake's, the one set and where."""
    cfg = self.config()
    cfg.check_cell(code, machine, variant)
    r = self.render(code, machine, variant)
    snap = self.snapshot(code, variant)
    rev = snap.get("sha") if snap.get("checked_out") is False else None
    return {"project": project_build_types(cfg.codes[code]["path"], rev), "standard": STANDARD_BUILD_TYPES,
            "set": r["build_type"], "detected": r["build_type_detected"],
            "scope": self.build_type_layer(cfg, code, machine, variant), "unused": r["build_type_unused"],
            "by": [{"scope": f"by:{var}:{key}", "label": f"{var} not set" if key == BY_UNSET else f"{var} = {key}" + ("" if key != BY_DEFAULT else " (default)")}
                   for var, _, key, _ in cfg.by_layers(code, machine)],
            "variants": variant != "default"}

  def set_build_type(self, code, machine, variant, value, scope=None) -> dict:
    """Set (or with an empty value, remove) the build type of a code: for all machines (scope code), only
    on this machine (machine) or for the variant (variant); by default where it is set now. Only that
    line of its TOML changes (comments stay) when it can; else the code is written anew."""
    value = (value or "").strip()
    if value and not re.fullmatch(r"[\w.+-]+", value):
      raise ValueError(f"Build type {value!r}: letters, digits, _ . + and - only")
    with self.lock:
      cfg = self.config()
      cfg.check_cell(code, machine, variant)
      scope = scope or self.build_type_layer(cfg, code, machine, variant)
      if scope == "variant" and variant == "default":
        raise ValueError("The default variant has no layer of its own: choose code or machine")
      path = {"code": ["codes", code], "machine": ["codes", code, "on", machine],
              "variant": ["codes", code, "variants", variant]}.get(scope)
      if scope.startswith("by:") and scope.count(":") == 2:  # by:VAR:VALUE, of the tables this machine uses
        _, var, key = scope.split(":")
        if (var, key) not in [(v, k) for v, _, k, _ in cfg.by_layers(code, machine)]:
          raise ValueError(f"{machine} does not use codes.{code}.by.{var}.{key}")
        path = ["codes", code, "by", var, key]
      if not path:
        raise ValueError(f"scope must be code, machine, variant or by:VAR:VALUE, not {scope!r}")
      data = json.loads(json.dumps(cfg.codes[code]))
      layer = data
      for k in path[2:]:
        layer = layer.setdefault(k, {})
      if value:
        layer["build_type"] = value
      else:
        layer.pop("build_type", None)
      if scope == "machine" and not data["on"][machine]:
        del data["on"][machine]
        if not data["on"]:
          del data["on"]
      f = cfg.origin[("codes", code)]
      text = cfg.read(f) if cfg.alone("codes", code) else entity_text(cfg.read(f), "codes", code)[0]
      new_text = set_toml_key(text, path, "build_type", value)
      try:
        ok = new_text is not None and tomllib.loads(new_text) == {"codes": {code: data}}
      except tomllib.TOMLDecodeError:
        ok = False
      r = self.save_entity("codes", code, raw=new_text, origin="build type") if ok else self.save_entity("codes", code, data=data, origin="build type")
      return dict(r, scope=scope, value=value or None, kept_comments=ok)

  def delete_entity(self, kind, name) -> dict:
    if kind not in ("machines", "codes"):
      raise NotFound(f"No such kind: {kind} (machines, codes)")
    with self.lock:
      cfg = self.config()
      if (kind, name) not in cfg.origin:
        raise NotFound(f"No {kind[:-1]} {name}")
      refs = self.references(cfg, kind, name)
      if refs:
        raise ValueError(f"{name} is named in {', '.join(refs)}: change those first")
      f, rest = self.without(cfg, kind, name)
      Config(cfg.path, {f: rest})
      self.history_sync(kind, name)
      with self.history_hold(kind, name):
        self.write_config({f: rest})
        self.history_record(kind, name, {}, "deleted", path=str(f))
      if kind == "machines":  # (one restored, or made anew with its id: never tested)
        self.x("DELETE FROM machine_tests WHERE machine=?", (name,))
      return {"file": str(f)}

  def write_config(self, files: dict):
    for f, text in files.items():
      f = Path(f)
      if text is None:
        f.unlink(missing_ok=True)
        continue
      f.parent.mkdir(parents=True, exist_ok=True)
      tmp = f.with_name(f".{f.name}.tmp")
      tmp.write_text(text)
      tmp.replace(f)
    self._config = None
    self.snapshots.clear()
    self.changed()


def render_problem(before: dict, after: dict, was_key=None) -> str | None:
  """What check_renders refuses (render_errors before and after): the first error that is new, and how many more. A
  build renamed (was_key gives its old key) that failed before: not new (its error names it anew)."""
  worse = [e for k, e in after.items() if before.get(k) != e and not (was_key and was_key(k) != k and was_key(k) in before)]
  return worse[0] + (f" (and {len(worse) - 1} more)" if len(worse) > 1 else "") if worse else None


def same_toml(a: str, b: str | None) -> bool:
  """Whether two TOML texts hold the same (their layout and comments aside)."""
  try:
    return b is not None and tomllib.loads(a) == tomllib.loads(b)
  except tomllib.TOMLDecodeError:
    return False


def text_base(text: str) -> str:
  """The first 16 hex digits of the sha256 of a text."""
  return hashlib.sha256(text.encode()).hexdigest()[:16]


def target_of(machine, env) -> str:
  """M%E, or M for the builds without an environment ("")."""
  return machine + (f"%{env}" if env else "")


def needs_by_id(cfg: Config, data: dict):
  """A code's needs as the form gives them, in every layer (code, on, by, variants): a code typed by its title (or
  its id without case) saved as its id (files name codes by id)."""
  def to_id(x):
    return x if x in cfg.codes else cfg.find("codes", x) or x
  layers = [data, *data.get("on", {}).values(), *(l for t in data.get("by", {}).values() for l in t.values()),
            *data.get("variants", {}).values()]
  for l in layers:
    n = l.get("needs")
    if isinstance(n, list):
      l["needs"] = list(dict.fromkeys(to_id(x) for x in n))
    elif isinstance(n, dict):
      l["needs"] = {to_id(x): v for x, v in n.items()}


def ssh_hosts() -> list[str]:
  """The hosts named in ~/.ssh/config (and the files it includes), without patterns: what a machine's host can be."""
  import glob
  out, seen, todo = [], set(), [Path.home() / ".ssh" / "config"]
  while todo and len(seen) < 50:
    f = todo.pop(0)
    if f in seen or not f.is_file():
      continue
    seen.add(f)
    try:
      lines = f.read_text(errors="replace").splitlines()
    except OSError:
      continue
    for line in lines:
      w = line.strip().split()
      if len(w) < 2 or w[0].startswith("#"):
        continue
      if w[0].lower() == "include":
        for pat in w[1:]:
          pat = str(Path(pat).expanduser()) if pat.startswith(("/", "~")) else str(Path.home() / ".ssh" / pat)
          todo += [Path(x) for x in sorted(glob.glob(pat))]
      elif w[0].lower() == "host":
        out += [h for h in w[1:] if not any(c in h for c in "*?!") and h not in out]
  return out

