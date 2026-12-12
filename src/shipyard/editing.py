"""Editing the configuration (the page), and directories a machine no longer builds."""

from __future__ import annotations
import json
import re
import shlex
import time
import tomllib
from pathlib import Path

from .clones import clone_refs
from .hub import EOF, NotFound
from .common import ACTIVE, HUB_DIR, MARK, log
from .config import BY_DEFAULT, BY_UNSET, Config, PLACEHOLDER, as_lines, elements_of, expand_patterns, text_of
from .forms import entity_text, entity_toml, from_form, set_toml_key, to_form
from .logs import FINGERPRINT, STANDARD_BUILD_TYPES, fingerprint_sh, project_build_types
from .buildsys import RESERVED, SPEC, configured_targets, make_dirs, scan_cmake, scan_project, visible_presets
from .names import base_of, dir_name, env_of, variant_dir
from .params import base_variant, instance_dir


class Editing:
  """Yard: editing the configuration."""

  # editing the configuration (the page)
  def config_view(self) -> dict:
    out = {"path": str(self.config_path), "dir": str(self.config_path.parent), "error": None, "machines": {},
           "codes": {}, "deleted": [], "example": str(HUB_DIR / "shipyard.example.toml")}
    try:
      cfg = self.config()
    except ValueError as e:
      out["error"] = str(e)
    # (after reading it: that read records a file removed on disk)
    out["deleted"] = self.history_deleted(("machines", "codes"))
    if out["error"]:
      return out
    for kind in ("machines", "codes"):
      for name, d in getattr(cfg, kind).items():
        f, alone = cfg.origin[(kind, name)], cfg.alone(kind, name)
        text = cfg.read(f)
        out[kind][name] = {"form": to_form(kind, d), "file": str(f), "alone": alone,
                           "raw": text if alone else entity_text(text, kind, name)[0]}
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
    out["standard_build_types"], out["ssh_hosts"] = STANDARD_BUILD_TYPES, ssh_hosts()
    return out

  def references(self, cfg: Config, kind, name) -> list[str]:
    out = []
    for c, d in cfg.codes.items():
      layers = [("", d), *[(f".on.{m}", l) for m, l in d.get("on", {}).items()],
                *[(f".variants.{v}", l) for v, l in d.get("variants", {}).items()]]
      for where, l in layers:
        if kind == "codes" and name in cfg.needs_of(l) and c != name:
          out.append(f"codes.{c}{where}.needs")
        if kind == "machines" and any(base_of(m) == name for m in l.get("machines", [])):
          out.append(f"codes.{c}{where}.machines")
      if kind == "machines":
        out += [f"codes.{c}.on.{m}" for m in d.get("on", {}) if base_of(m) == name]
    return out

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

  def save_entity(self, kind, name, form=None, raw=None, new_name=None, create=False, data=None, renames=None,
                  explain=None, dry=False, origin=None, restore=None, restore_of=None) -> dict:
    """Create or change a machine or code (kind: machines, codes), from the page's form or as TOML.
    It goes into a file of its own, <config dir>/<kind>/<name>.toml (taken out of a file it shares
    with others); the whole configuration is checked before anything is written. Renaming it (or
    variants of a code, environments of a machine: renames {old: new}; "": the machine without environments)
    moves its builds to the new name (rename_history). dry: nothing written, the TOML it would write, where, and
    what would be wrong with the configuration then (error: None if nothing). Each save is a version of it (history):
    origin (default: TOML or form), restore: the version it restores (restore_of: of a removed one, its history's key:
    the new one's history goes on from it)."""
    if kind not in ("machines", "codes"):
      raise NotFound(kind)
    with self.lock:
      cfg = self.config()
      if raw is not None:
        try:
          data = tomllib.loads(raw)
        except tomllib.TOMLDecodeError as e:
          raise ValueError(f"TOML: {e}") from None
        names = list(data.get(kind, {}))
        if set(data) != {kind} or len(names) != 1:
          raise ValueError(f"Expected the tables of one {kind[:-1]}: [{kind}.NAME], [{kind}.NAME.…]")
        new, text = names[0], raw.strip("\n") + "\n"
      else:
        new = (new_name or name or "").strip()
        if not re.fullmatch(r"[\w-]+", new):
          raise ValueError(f"Name {new!r}: use letters, digits, _ and -")
        if data is None:
          form = form or {}
          data = from_form(kind, form, new)
          if not create and (kind, name) in cfg.origin:  # (what the form does not show stays: edit it as TOML)
            old = getattr(cfg, kind)[name]
            if "run" in old and "run_env" not in form:
              data["run"] = old["run"]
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
        text = entity_toml(kind, new, data)
      if not re.fullmatch(r"[\w-]+", new):
        raise ValueError(f"Name {new!r}: use letters, digits, _ and -")
      if create and (kind, new) in cfg.origin:
        raise ValueError(f"There is a {kind[:-1]} {new} already")
      if not create and (kind, name) not in cfg.origin:
        raise NotFound(f"{kind[:-1]} {name}")
      if not create and new != name:
        if (kind, new) in cfg.origin:
          raise ValueError(f"There is a {kind[:-1]} {new} already")
        refs = self.references(cfg, kind, name)
        if refs:
          raise ValueError(f"{name} is named in {', '.join(refs)}: rename it there too (or change those first)")
      overrides, target = {}, cfg.dir / kind / f"{new}.toml"
      if not create:
        old, rest = self.without(cfg, kind, name)
        if rest is None and new == name:
          target = old  # (a file of its own already: it stays where it is)
        else:
          overrides[old] = rest
      if target.exists() and target not in overrides and not (not create and target == cfg.origin[(kind, name)]):
        raise ValueError(f"{target} exists already (and is not this {kind[:-1]}'s)")
      overrides[target] = text
      if dry:
        try:
          self.check_renders(cfg, Config(cfg.path, overrides))
          err = None
        except Exception as e:  # (any problem of the configuration with it: shown, not raised)
          err = str(e)
        return {"toml": text, "file": str(target), "error": err}
      if explain is not None:  # (nothing written: how the commands of a build would come about with these settings)
        return self.explain_draft(cfg, overrides, new, explain)
      after = Config(cfg.path, overrides)
      self.check_renders(cfg, after)  # (raises if the configuration would not be valid)
      if create and restore_of:
        self.history_check_restore_of(kind, restore_of)
      if not create:
        self.history_sync(kind, name)  # (as it was: if the history does not have it yet)
      with self.history_hold(kind, new), self.history_hold(kind, name):
        self.write_config(overrides)
        if create:  # (a new one: the history of its name goes on; restored from a removed one: that one's)
          if restore_of:
            self.history_rename(kind, restore_of, new)
        else:
          self.history_rename(kind, name, new)
        notes = [f"restored version {int(restore)}" + (f" of removed {kind[:-1]} {restore_of.split('~')[0]}" if restore_of else "")] if restore else []
        notes += [f"renamed from {name}"] if not create and new != name else []
        self.history_saved(kind, new, "restore" if restore else "created" if create else origin or ("TOML" if raw is not None else "form"),
                           "; ".join(notes) or None, {"TOML": text})
      moved = []
      if not create and new != name:
        moved.append(f"{name} → {new}: {self.rename_history(kind, name, new)} builds")
      if kind == "codes" and not create:
        was, now = cfg.variants(name), after.variants(new)
        for old_v, new_v in (renames or {}).items():
          if old_v in was and old_v not in now and new_v in now and new_v not in was:
            moved.append(f"variant {old_v} → {new_v}: {self.rename_history('variants', old_v, new_v, code=new)} builds")
      if kind == "machines" and not create:
        was = {env_of(t) or "" for t in cfg.target_names(name)} | ({""} if name in cfg.no_envs else set())  # ("": its builds without one)
        now = {env_of(t) or "" for t in after.target_names(new)}
        for old_e, new_e in (renames or {}).items():
          if old_e in was and old_e not in now and new_e in now and new_e not in was:
            a, b = new + (f"%{old_e}" if old_e else ""), new + (f"%{new_e}" if new_e else "")
            n = self.rename_history("machines", a, b)
            if n:
              moved.append(f"{'environment ' + old_e if old_e else 'builds without environment'} → {new_e or '(none)'}: {n} builds")
      return {"name": new, "file": str(target), "moved": moved}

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

  def rename_machine(self, old, new) -> int:
    """A machine renamed (its environments go along: old%E is new%E), or a target moved: M to M%E (a machine
    that now has environments), M%E to M%F, ... A target that changes its environment builds in other
    directories: its builds are stale until built again (renamed_from says where they were built)."""
    moves = {}
    for t in {r["machine"] for r in self.q("SELECT DISTINCT machine FROM builds")} | \
             {r["machine"] for r in self.q("SELECT DISTINCT machine FROM checks")}:
      if "%" in old or "%" in new:
        if t == old:
          moves[t] = new
      elif base_of(t) == old:  # (the machine: and its environments)
        moves[t] = new + t[len(old):]
    n = 0
    with self.lock:
      for a, b in moves.items():
        n += self.one("SELECT COUNT(*) AS n FROM builds WHERE machine=?", (a,))["n"]
        mark = (", renamed_from=COALESCE(renamed_from, code || ':' || variant || '@' || machine)"
                if env_of(a) != env_of(b) else "")
        self.x(f"UPDATE builds SET machine=?{mark} WHERE machine=?", (b, a))
        self.x("UPDATE builds SET renamed_from=NULL WHERE renamed_from = code || ':' || variant || '@' || machine")  # (back)
        self.x("DELETE FROM checks WHERE machine=?", (b,))
        self.x("UPDATE checks SET machine=? WHERE machine=?", (b, a))
    log.info(f"machine {old} renamed to {new}: {n} builds moved")
    return n

  # the clean-up of a machine in the background (the page: it goes on while the page shows something else)
  def cleanup_state(self, name) -> dict:
    """{state: none, looking, found, removing, removed, cancelled, error; items (found); removed; error; progress:
    {files, done, kb, current}; started}: the clean-up of machine name as it is now."""
    with self.lock:
      st = getattr(self, "_cleanups", {}).get(name)
      return json.loads(json.dumps(st)) if st else {"state": "none"}

  def _cleanup_set(self, name, **kw):
    with self.lock:
      if not hasattr(self, "_cleanups"):
        self._cleanups = {}
      st = self._cleanups.setdefault(name, {})
      if kw.pop("fresh", False):
        st.clear()
      st.update(kw)
      return st

  def cleanup_look(self, name, days=30) -> dict:
    """Starts looking at machine name for what is left (orphans), in the background."""
    import threading
    self.machine(name)
    with self.lock:
      if self.cleanup_state(name)["state"] in ("looking", "removing"):
        return self.cleanup_state(name)
      self._cleanup_set(name, fresh=True, state="looking", started=time.time())

    def work():
      try:
        self._cleanup_set(name, state="found", items=self.orphans(name, days), looked=time.time())
      except Exception as e:  # noqa: BLE001
        self._cleanup_set(name, state="error", error=str(e))
    threading.Thread(target=work, daemon=True, name=f"cleanup-look-{name}").start()
    return self.cleanup_state(name)

  def cleanup_remove(self, name, chosen: list[dict], days=30) -> dict:
    """Starts removing the chosen of what was found on machine name, in the background, its progress counted by
    the files and directories found (cleanup_state)."""
    import threading
    with self.lock:
      st = self.cleanup_state(name)
      if st["state"] in ("looking", "removing"):
        raise ValueError(f"{name}: the clean-up is busy ({st['state']})")
      want = {(c.get("code"), c.get("dir"), c.get("env")) for c in chosen}
      items = [i for i in st.get("items") or [] if (i["code"], i["dir"], i["env"]) in want]
      if not items:
        raise ValueError("Nothing chosen (look again: Clean up…)")
      self.prune_check(name)  # (an error to show; what was found stays as it is)
      self._cleanup_set(name, state="removing", chosen=[[i["code"], i["dir"], i["env"]] for i in items], error=None, cancel=False,
                        progress={"files": sum(i.get("files") or 0 for i in items), "kb": sum(i.get("kb") or 0 for i in items),
                                  "done": 0, "current": ""}, removing_since=time.time())

    def progress(n, path):
      with self.lock:
        p = self._cleanups[name]["progress"]
        p.update(done=n, current=path or p["current"])

    def work():
      try:
        got = self.prune(name, [{"code": c, "dir": d, "env": e} for c, d, e in self._cleanups[name]["chosen"]], days, progress,
                         lambda: self._cleanups[name].get("cancel"))
        if got is None:
          self._cleanup_set(name, state="cancelled")
        else:
          gone = {(i["code"], i["dir"], i["env"]) for i in got}
          with self.lock:
            st = self._cleanups[name]
            st["removed"] = [i for i in st.get("items") or [] if (i["code"], i["dir"], i["env"]) in gone]
            st["items"] = [i for i in st.get("items") or [] if (i["code"], i["dir"], i["env"]) not in gone]
            st["state"], st["finished"] = "removed", time.time()
      except Exception as e:  # noqa: BLE001
        self._cleanup_set(name, state="error", error=str(e))
    threading.Thread(target=work, daemon=True, name=f"cleanup-remove-{name}").start()
    return self.cleanup_state(name)

  def cleanup_cancel(self, name) -> dict:
    with self.lock:
      if self.cleanup_state(name)["state"] == "removing":
        self._cleanup_set(name, cancel=True)
    return self.cleanup_state(name)

  def cleanup_close(self, name) -> dict:
    """Forgets the clean-up of machine name (not while it is busy)."""
    with self.lock:
      st = self.cleanup_state(name)
      if st["state"] in ("looking", "removing"):
        raise ValueError(f"{name}: the clean-up is busy ({st['state']}): wait, or cancel it")
      getattr(self, "_cleanups", {}).pop(name, None)
    return {"state": "none"}

  # directories on a machine of codes and variants it no longer builds
  def orphans(self, name, days=30, sizes=True) -> list[dict]:
    """What is left on machine name of codes and variants no longer built there (renamed, removed, no longer
    on it, or in an environment it no longer has): [{code, dir, variant, env, whole, paths, kb, files}]; whole: the
    code is not built there at all (its repository goes too, and its directories in every environment).
    Also study builds (kind params) and snapshots (kind snapshot) no study has used for days. files: how many
    files and directories (what removing them goes through). sizes: False: without kb, files (quick)."""
    cfg, m = self.config(), self.machine(name)
    root = self.root(m)
    keep = {(variant_dir(env_of(t) or ""), c, variant_dir(v)) for c in cfg.codes for v in cfg.variants(c)
            for t in cfg.machines_of(c, v) if base_of(t) == name}
    codes = {c for _, c, _ in keep}
    out = m.sh(f"""cd {shlex.quote(root)} 2>/dev/null || exit 0
for d in src/*/* build/*/* install/*/* envs/*/src/*/* envs/*/build/*/* envs/*/install/*/*; do [ -d "$d" ] && echo "dir $d"; done
for r in repos/*.git; do [ -d "$r" ] && echo "repo $r" && git --git-dir="$r" for-each-ref --format="ref $r %(refname)" refs/shipyard/; done
for d in params/src/*/*/* params/build/*/*/* params/install/*/*/* envs/*/params/src/*/*/* envs/*/params/build/*/*/* envs/*/params/install/*/*/*; do [ -d "$d" ] && echo "pdir $d"; done
for d in snapshots/b*; do [ -d "$d" ] && echo "snap $d"; done
true""", timeout=60).decode("utf-8", "replace")
    found: dict = {}  # (env or "", code, dir; None: the whole code) -> paths
    stale = self.stale_instances(name, days)
    known = {}  # (env dir, code, variant dir/p-HASH) -> instance, of the study builds the database knows
    for r in self.q("SELECT DISTINCT code, machine, variant FROM builds WHERE variant LIKE '%[%'"):
      if base_of(r["machine"]) == name:
        known[(variant_dir(env_of(r["machine"]) or ""), r["code"], f"{variant_dir(base_variant(r['variant']))}/{instance_dir(r['variant'])}")] = r
    pfound: dict = {}  # (env dir, code, variant dir/p-HASH) -> paths, of study builds that may go
    snaps, left = [], []  # (snapshots; ones cut short or replaced)
    name_ok, dir_ok = re.compile(r"[\w-]+").fullmatch, re.compile(r"[\w.+=-]+").fullmatch
    for line in out.splitlines():
      what, _, rest = line.partition(" ")
      if what == "dir":
        parts = rest.split("/")
        e, (_, c, d) = (parts[1], parts[2:5]) if parts[0] == "envs" and len(parts) == 5 else ("", (parts + ["", ""])[:3])
        if name_ok(c) and dir_ok(d) and (e == "" or dir_ok(e)) and (e, c, d) not in keep:
          found.setdefault(("", c, None) if c not in codes else (e, c, d), []).append(rest)
      elif what == "repo":
        c = rest[len("repos/"):-len(".git")]
        if name_ok(c) and c not in codes:
          found.setdefault(("", c, None), []).append(rest)
      elif what == "pdir":
        parts = rest.split("/")
        e, parts = (parts[1], parts[2:]) if parts[0] == "envs" else ("", parts)
        if len(parts) == 5:
          k = (e, parts[2], f"{parts[3]}/{parts[4]}")
          r = known.get(k)
          if r is None or (r["code"], r["machine"], r["variant"]) in stale or (base_variant(r["variant"]) not in cfg.variants(r["code"])
                                                                               if r["code"] in cfg.codes else True):
            pfound.setdefault(k, []).append(rest)
      elif what == "snap":
        bid = rest[len("snapshots/b"):]
        if bid.isdigit():
          snaps.append((int(bid), rest))
        elif (mt := re.fullmatch(r"(\d+)\.(tmp|old)(\.\w+)?", bid)) and not self.snap_lock(m.name, int(mt[1])).locked():
          left.append((int(mt[1]), rest))  # (one being made cut short, an incomplete one replaced: no one makes it now)
      elif what == "ref":  # (a variant only pushed so far)
        repo, ref = rest.split(" ", 1)
        c, (d, _, e) = repo[len("repos/"):-len(".git")], ref[len("refs/shipyard/"):].partition("%")
        if name_ok(c) and dir_ok(d) and c in codes and (e, c, d) not in keep:
          found.setdefault((e, c, d), [])
    items = [{"code": c, "dir": d, "env": dir_name(e) or None, "variant": dir_name(d) if d else None, "whole": d is None,
              "paths": sorted(ps)}
             for (e, c, d), ps in sorted(found.items(), key=lambda kv: (kv[0][1], kv[0][0], kv[0][2] or ""))]
    for (e, c, d), ps in sorted(pfound.items()):
      r = known.get((e, c, d))
      items.append({"code": c, "dir": d, "env": dir_name(e) or None, "variant": r["variant"] if r else None, "whole": False,
                    "kind": "params", "paths": sorted(ps)})
    cutoff = time.time() - days * 86400
    items += [{"code": None, "dir": path, "env": None, "variant": None, "whole": False, "kind": "snapshot", "build": bid, "partial": True,
               "paths": [path]} for bid, path in left]
    for bid, path in snaps:  # (snapshots: of builds no run under way uses, not used for days)
      used = self.q("SELECT MAX(COALESCE(finished, submitted, queued)) AS t, SUM(state IN ('waiting', 'submitting', 'pending', "
                    "'running')) AS busy FROM runs WHERE build=?", (bid,))[0]
      deps_of = [r["id"] for r in self.q("SELECT id, deps FROM builds WHERE deps LIKE ?", (f"%{bid}%",))
                 if bid in json.loads(r["deps"] or "{}").values()]
      busy_dep = any(self.q("SELECT 1 FROM runs WHERE build=? AND state IN ('waiting', 'submitting', 'pending', 'running')", (d,))
                     for d in deps_of)
      if not used["busy"] and not busy_dep and (used["t"] or 0) < cutoff:
        items.append({"code": None, "dir": path, "env": None, "variant": None, "whole": False, "kind": "snapshot",
                      "build": bid, "paths": [path]})
    paths = [p for i in items for p in i["paths"]]
    kbs, counts = {}, {}
    if paths and sizes:  # (the size; and how many files and directories, which removing goes through)
      qp = " ".join(shlex.quote(p) for p in paths)
      du = m.sh(f"cd {shlex.quote(root)} && du -sk -- {qp} 2>/dev/null; du -s --inodes -- {qp} 2>/dev/null | sed 's/^/n /'; true",
                timeout=3600).decode("utf-8", "replace")
      for line in du.splitlines():
        n, _, p = line.partition("\t")
        if n.startswith("n ") and n[2:].isdigit():
          counts[p] = int(n[2:])
        elif n.isdigit():
          kbs[p] = int(n)
    for i in items:
      i["kb"] = sum(kbs.get(p, 0) for p in i["paths"])
      i["files"] = sum(counts.get(p, 0) for p in i["paths"])
      i.setdefault("kind", "code" if i["whole"] else "variant")
      if i["kind"] == "snapshot":
        i["last"] = dict(self.one("SELECT id, finished, state FROM builds WHERE id=?", (i["build"],))) if \
          self.q("SELECT 1 FROM builds WHERE id=?", (i["build"],)) else None
        continue
      target = name + (f"%{i['env']}" if i["env"] else "")
      if i["kind"] == "params":
        last = self.q("SELECT id, finished, state FROM builds WHERE machine=? AND variant=? ORDER BY id DESC LIMIT 1",
                      (target, i["variant"])) if i["variant"] else []
        i["last"] = dict(last[0]) if last else None
        continue
      if i["whole"]:  # (its builds: under its name, or renamed since)
        sql, args = ("(machine=? OR substr(machine, 1, ?)=?) AND (code=? OR renamed_from LIKE ?)",
                     (name, len(name) + 1, name + "%", i["code"], i["code"] + ":%"))
      else:
        sql, args = ("((machine=? AND ((code=? AND variant=?) OR renamed_from=?)) OR renamed_from=?)",
                     (target, i["code"], i["variant"], f"{i['code']}:{i['variant']}", f"{i['code']}:{i['variant']}@{target}"))
      last = self.q(f"SELECT id, finished, state FROM builds WHERE {sql} ORDER BY id DESC LIMIT 1", args)
      i["last"] = dict(last[0]) if last else None
    return items

  def prune_check(self, name):
    """Raises ValueError: builds are queued or running on machine name (no clean-up then)."""
    with self.lock:
      if any(base_of(r["machine"]) == name for r in
             self.q(f"SELECT machine FROM builds WHERE state IN ({','.join('?' * len(ACTIVE))})", ACTIVE)):
        raise ValueError(f"Builds are queued or running on {name}: clean up when they are done")

  def prune(self, name, chosen: list[dict] | None = None, days=30, progress=None, cancelled=lambda: False) -> list[dict]:
    """Removes on machine name what orphans finds (chosen: [{code, dir}] of those; None: all), not while a
    build runs there. Returns what was removed. progress(n, path): every so many files and directories removed
    (how many so far, the last); cancelled(): true: stopped (what is removed by then is gone; returns None)."""
    self.prune_check(name)
    items = self.orphans(name, days, sizes=False)
    if chosen is not None:
      want = {(c.get("code"), c.get("dir"), c.get("env")) for c in chosen}
      items = [i for i in items if (i["code"], i["dir"], i["env"]) in want]
    if not items:
      return []
    m, root = self.machine(name), self.root(self.machine(name))
    paths = [p for i in items for p in i["paths"]]
    if paths:  # (first their files, counted as they go: the most of the time; then the rest, as before)
      def line(text):
        n, _, p = text.partition(" ")
        if progress and n.isdigit():
          progress(int(n), re.sub(r"^removed (directory )?'(.*)'$", r"\2", p))
      done = m.sh_lines(f"cd {shlex.quote(root)} || exit 1\nLC_ALL=C rm -rfv -- {' '.join(shlex.quote(p) for p in paths)} | "
                        "awk '{n++} n % 200 == 0 {print n, $0; fflush()} END {print n + 0, \"\"}'\n", line, cancelled)
      if not done:
        log.info(f"cleaning up on {name}: cancelled")
        return None
    lines = [f"cd {shlex.quote(root)} || exit 1"]
    for i in items:
      if i.get("kind") == "snapshot":
        lines.append(f"rm -rf {shlex.quote(i['dir'])}")
        continue
      c = shlex.quote(i["code"])
      if i.get("kind") == "params":
        e = i["env"]
        p = f"envs/{shlex.quote(variant_dir(e))}/" if e else ""
        vd, pd = i["dir"].split("/")
        ref = f"params/{shlex.quote(vd)}/{shlex.quote(pd)}" + (f"%{shlex.quote(variant_dir(e))}" if e else "")
        lines += [f"[ -d repos/{c}.git ] && git --git-dir=repos/{c}.git worktree remove --force {p}params/src/{c}/{shlex.quote(i['dir'])} 2>/dev/null",
                  f"rm -rf {p}params/src/{c}/{shlex.quote(i['dir'])} {p}params/build/{c}/{shlex.quote(i['dir'])} "
                  f"{p}params/install/{c}/{shlex.quote(i['dir'])}",
                  f"[ -d repos/{c}.git ] && {{ git --git-dir=repos/{c}.git update-ref -d refs/shipyard/{ref} 2>/dev/null; "
                  f"git --git-dir=repos/{c}.git worktree prune; }}"]
        continue
      if i["whole"]:
        lines.append(f"rm -rf src/{c} build/{c} install/{c} repos/{c}.git envs/*/src/{c} envs/*/build/{c} envs/*/install/{c} "
                     f"params/*/{c} envs/*/params/*/{c}")
      else:
        d, e = shlex.quote(i["dir"]), i["env"]
        p, ref = (f"envs/{shlex.quote(variant_dir(e))}/", f"{d}%{shlex.quote(variant_dir(e))}") if e else ("", d)
        lines += [f"[ -d repos/{c}.git ] && git --git-dir=repos/{c}.git worktree remove --force {p}src/{c}/{d} 2>/dev/null",
                  f"rm -rf {p}src/{c}/{d} {p}build/{c}/{d} {p}install/{c}/{d}",
                  f"[ -d repos/{c}.git ] && {{ git --git-dir=repos/{c}.git update-ref -d refs/shipyard/{ref} 2>/dev/null; "
                  f"git --git-dir=repos/{c}.git worktree prune; }}",
                  f"rmdir {p}src/{c} {p}build/{c} {p}install/{c} 2>/dev/null"]
    lines.append("rmdir envs/*/src envs/*/build envs/*/install envs/* envs 2>/dev/null")  # (an environment left empty)
    m.sh("\n".join(lines) + "\ntrue\n", timeout=600)
    for i in items:  # (a study build that is gone: built again when a study needs it)
      if i.get("kind") == "params" and i["variant"]:
        self.x("UPDATE builds SET state='pruned' WHERE machine=? AND variant=? AND state='done'",
               (name + (f"%{i['env']}" if i["env"] else ""), i["variant"]))
    log.info(f"pruned on {name}: " + ", ".join(i["dir"] if i.get("kind") == "snapshot" else f"{i['code']}" + (f":{i['variant']}" if i["dir"] else "")
                                               + (f" ({i['env']})" if i["env"] else "") for i in items))
    return items

  def explain_draft(self, cfg: Config, overrides: dict, code: str, want: dict) -> dict:
    """{targets [[machine, variant]], machine, variant, explain | error} of a code as a form would save it (want:
    {machine, variant}; another build of the code if it has no such one). Under self.lock."""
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
    keep = self._config
    self._config = after  # (render reads the configuration from here)
    try:
      x = self.render(code, m, v, explain=True)["explain"]
      return {"targets": targets, "machine": m, "variant": v, "explain": self.explain_cache(x, code, m, v)}
    except ValueError as e:
      return {"targets": targets, "machine": m, "variant": v, "error": str(e)}
    finally:
      self._config = keep

  def project_names(self, code, system=None) -> dict:
    """What the form's build-system fields offer for a code: {system, maps: {field: [{name, help, default, type, src}]}};
    cmake: the options its clone declares and those in CMake's caches of its builds (not advanced ones), its configure
    presets; make: the variables its Makefiles assign (?= ones also for the environment); autotools: configure's
    --enable and --with; meson: its options."""
    c = self.config().codes[code]
    system = system or c.get("build_system") or "custom"
    if system == "cmake":
      sc = scan_cmake(c.get("path", ""))
      opts = {o["name"]: dict(o, src=o["at"]) for o in sc["options"]}
      for row in self.q("SELECT machine, variant, entries FROM cmake_cache WHERE code=? ORDER BY at DESC", (code,)):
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

  def render_errors(self, cfg: Config) -> dict:
    """{(code, machine, variant): error} of the builds of a configuration that do not resolve."""
    keep, out = self._config, {}
    self._config = cfg  # (render reads the configuration from here; under self.lock)
    try:
      for code in cfg.codes:
        for v in cfg.variants(code):
          for m in cfg.machines_of(code, v):
            try:
              self.render(code, m, v)
            except ValueError as e:
              out[(code, m, v)] = str(e)
    finally:
      self._config = keep
    return out

  def check_renders(self, old: Config, new: Config):
    """Refuses a change that makes a build fail to resolve (placeholders, layers) that did before."""
    before, after = self.render_errors(old), self.render_errors(new)
    worse = [e for k, e in after.items() if before.get(k) != e]
    if worse:
      raise ValueError(worse[0] + (f" (and {len(worse) - 1} more)" if len(worse) > 1 else ""))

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
      raise NotFound(kind)
    with self.lock:
      cfg = self.config()
      if (kind, name) not in cfg.origin:
        raise NotFound(f"{kind[:-1]} {name}")
      refs = self.references(cfg, kind, name)
      if refs:
        raise ValueError(f"{name} is named in {', '.join(refs)}: change those first")
      f, rest = self.without(cfg, kind, name)
      Config(cfg.path, {f: rest})
      self.history_sync(kind, name)
      with self.history_hold(kind, name):
        self.write_config({f: rest})
        self.history_record(kind, name, {}, "deleted", path=str(f))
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

  def test_machine(self, name) -> str:
    """Whether shipyard can work there: ssh, the root, git, and the environment (with its wrapper)."""
    cfg = self.config()
    m = self.machine(name)
    root = m.resolve_root()
    self.set_setting(f"root:{m.name}:{m.root_expr}", root)
    targets = cfg.target_names(m.name)  # (each environment of it: loaded, and what it has)
    blocks = []
    for t in targets:
      mc = cfg.targets[t]
      values = {**{k: text_of(v) for k, v in mc.get("vars", {}).items()}, "root": root, "machine": m.name, "env": env_of(t) or ""}
      lists = {k: elements_of(v) for k, v in mc.get("vars", {}).items()}
      env = PLACEHOLDER.sub(lambda x: values.get(x[1], x[0]), expand_patterns("\n".join(as_lines(mc.get("env"))), lists, t))
      wrapper = text_of(mc.get("wrapper", ""))
      blocks.append(("" if not env_of(t) else f'echo; echo "--- environment {env_of(t)}"\n') + f'''d=$(mktemp -d)
cat > "$d/env.sh" <<'{EOF}'
{env}
{EOF}
cat > "$d/fp.sh" <<'{EOF}'
source "$1" > /dev/null 2>&1 || echo "env: loading failed (exit code $?)"
{FINGERPRINT}{EOF}
{wrapper} bash -l "$d/fp.sh" "$d/env.sh" 2>&1 < /dev/null | grep -v '^env '
rm -rf "$d"
''')
    out = m.sh(f'''echo "root: {root}"
echo "git: $(git --version 2>&1)"
''' + "".join(blocks), timeout=180 * len(blocks)).decode("utf-8", "replace").strip()
    # the environment variables the codes built here require (with the environment of each)
    parts, lines = [], []
    for code in cfg.codes:
      for v, t in [(v, t) for v in cfg.variants(code) for t in cfg.machines_of(code, v) if t in targets]:
        at = f"@{t}" if env_of(t) else ""
        try:
          r = self.render(code, t, v, root)
        except ValueError as e:
          lines.append(f"{code}{at}:{v}: {e}")
          continue
        if r["requires_env"]:
          parts.append((f"{code}{at}:{v}", f'''d=$(mktemp -d)
cat > "$d/env.sh" <<'{EOF}'
{r["env_sh"]}{EOF}
cat > "$d/fp.sh" <<'{EOF}'
{fingerprint_sh(r["requires_env"])}{EOF}
echo "{MARK} {code}{at}:{v}"
{r["wrapper"]} bash -l "$d/fp.sh" "$d/env.sh" 2> /dev/null < /dev/null | grep -E '^(required|missing) '
rm -rf "$d"
'''))
    if parts:
      res = m.sh("\n".join(p for _, p in parts), timeout=60 + 60 * len(parts)).decode("utf-8", "replace")
      for chunk in res.split(MARK + " ")[1:]:
        what, _, body = chunk.partition("\n")
        missing = [l.split()[1] for l in body.splitlines() if l.startswith("missing ")]
        lines.append(f"{what}: " + (f"NOT SET: {', '.join(missing)}" if missing else "required variables set"))
        lines += ["  " + l.split(" ", 1)[1] for l in body.splitlines() if l.startswith("required ")]
    if not targets:
      out += f"\n\n{m.name} has no environment yet: nothing is built there until it has one (with the env lines that load it)"
    return out + ("\n\nrequires_env of the codes built here:\n" + "\n".join(lines) if lines else "")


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

