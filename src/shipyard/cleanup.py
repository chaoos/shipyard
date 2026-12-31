"""Directories a machine no longer builds, and core dumps of studies: the clean-up of a machine (orphans, prune), in the
background for the page."""

from __future__ import annotations
import json
import re
import shlex
import time

from .common import ACTIVE, log
from .events import size_said
from .names import base_of, dir_name, env_of, variant_dir
from .params import base_variant, instance_dir

# Core dumps under studies/ (an attempt's step that crashed, with core dumps on: Settings → Job): files named core, core.*
# or *.core that are an ELF core file (magic 7f 45 4c 46, e_type 4 in either byte order), not written to in the last 5
# minutes: "core KB MTIME PATH" each. Nothing else is ever one of them (an output named core.dat is not an ELF core).
CORES_SH = r"""[ -d studies ] || exit 0
find studies -type f \( -name core -o -name 'core.*' -o -name '*.core' \) -size +0 -mmin +5 -exec sh -c '
for f; do
  case $(od -An -tx1 -N18 "$f" 2>/dev/null | tr -d " \n") in
    7f454c46????????????????????????0400|7f454c46????????????????????????0004)
      echo "core $(du -k "$f" | cut -f1) $(stat -c %Y "$f" 2>/dev/null || stat -f %m "$f") $f";;
  esac
done' sh {} +
true"""


class Cleanup:
  """Yard: the clean-up of a machine."""

  # the clean-up of a machine in the background (the page: it goes on while the page shows something else)
  def cleanup_state(self, name) -> dict:
    """{state: none, looking, found, removing, removed, cancelled, error; items (found); removed; error; progress:
    {files, done, kb, current}; started}: the clean-up of machine name as it is now."""
    with self.cleanups_lock:
      st = getattr(self, "_cleanups", {}).get(name)
      return json.loads(json.dumps(st)) if st else {"state": "none"}

  def _cleanup_set(self, name, **kw):
    with self.cleanups_lock:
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
    with self.cleanups_lock:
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
    with self.cleanups_lock:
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
      with self.cleanups_lock:
        p = self._cleanups[name]["progress"]
        p.update(done=n, current=path or p["current"])

    def work():
      try:
        kb = {(i["code"], i["dir"], i["env"]): i.get("kb") for i in self._cleanups[name].get("items") or []}
        got = self.prune(name, [{"code": c, "dir": d, "env": e, "kb": kb.get((c, d, e))} for c, d, e in self._cleanups[name]["chosen"]], days, progress,
                         lambda: self._cleanups[name].get("cancel"))
        if got is None:
          self._cleanup_set(name, state="cancelled")
        else:
          gone = {(i["code"], i["dir"], i["env"]) for i in got}
          with self.cleanups_lock:
            st = self._cleanups[name]
            st["removed"] = [i for i in st.get("items") or [] if (i["code"], i["dir"], i["env"]) in gone]
            st["items"] = [i for i in st.get("items") or [] if (i["code"], i["dir"], i["env"]) not in gone]
            st["state"], st["finished"] = "removed", time.time()
      except Exception as e:  # noqa: BLE001
        self._cleanup_set(name, state="error", error=str(e))
    threading.Thread(target=work, daemon=True, name=f"cleanup-remove-{name}").start()
    return self.cleanup_state(name)

  def cleanup_cancel(self, name) -> dict:
    with self.cleanups_lock:
      if self.cleanup_state(name)["state"] == "removing":
        self._cleanup_set(name, cancel=True)
    return self.cleanup_state(name)

  def cleanup_close(self, name) -> dict:
    """Forgets the clean-up of machine name (not while it is busy)."""
    with self.cleanups_lock:
      st = self.cleanup_state(name)
      if st["state"] in ("looking", "removing"):
        raise ValueError(f"{name}: the clean-up is busy ({st['state']}): wait, or cancel it")
      getattr(self, "_cleanups", {}).pop(name, None)
    return {"state": "none"}

  # the clean-up of all machines (the page Clean up; one per machine as above, side by side)
  def cleanups(self) -> dict:
    """{machine: its clean-up as cleanup_state has it, and offline (not connected now: disconnected or closed, as last
    looked at; None: connected, or this computer), hint (how to connect it), skipped (why the last Look passed it by: not
    connected; None)}: every machine configured, in order. No machine is asked."""
    try:
      machines = self.config().machines
    except ValueError:
      machines = {}
    conns = self.connections()
    with self.cleanups_lock:
      skipped = dict(getattr(self, "_cleanup_skipped", {}))
      out = {}
      for n in machines:
        c = conns.get(n) or {}
        out[n] = {**self.cleanup_state(n), "offline": c["state"] if c.get("state") in ("disconnected", "closed") else None,
                  "hint": c.get("hint"), "skipped": skipped.get(n)}
    return out

  def cleanup_look_all(self, names=None, days=30) -> dict:
    """Looks at machines (names; None: all) in the background, each in its own thread (cleanup_look: one busy goes on). One
    not connected now is not looked at, nor connected: skipped, what was found there before stays. cleanups' answer."""
    cfg = self.config()
    names = list(dict.fromkeys(names)) if names else list(cfg.machines)
    if missing := [n for n in names if n not in cfg.machines]:
      raise ValueError(f"No machine {', '.join(missing)}")
    for n in names:
      why = self.not_connected(self.machine(n))
      with self.cleanups_lock:
        if not hasattr(self, "_cleanup_skipped"):
          self._cleanup_skipped = {}
        if why:
          self._cleanup_skipped[n] = why
        else:
          self._cleanup_skipped.pop(n, None)
      if not why:
        self.cleanup_look(n, days)
    return self.cleanups()

  # directories on a machine of codes and variants it no longer builds
  def orphans(self, name, days=30, sizes=True, cores=True) -> list[dict]:
    """What is left on machine name of codes and variants no longer built there (renamed, removed, no longer
    on it, or in an environment it no longer has): [{code, dir, variant, env, whole, paths, kb, files}]; whole: the
    code is not built there at all (its repository goes too, and its directories in every environment).
    Also study builds (kind params) and snapshots (kind snapshot) no study has used for days, and the core dumps of each
    study (kind cores: {study, newest (when the last was written)}, cores: False not looked for). files: how many files
    and directories (what removing them goes through). sizes: False: without kb, files (quick; not of core dumps)."""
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
    used = self.builds_used() if snaps else {}
    for bid, path in snaps:  # (snapshots: of builds no run under way uses, not used for days)
      busy, t = used.get(bid, (False, 0))
      if not busy and t < cutoff:
        items.append({"code": None, "dir": path, "env": None, "variant": None, "whole": False, "kind": "snapshot",
                      "build": bid, "paths": [path]})
    paths = [p for i in items for p in i["paths"]]
    items += self.core_dumps(m, root) if cores else []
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
      if i.get("kind") == "cores":
        continue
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

  @staticmethod
  def core_dumps(m, root) -> list[dict]:
    """The core dumps under root/studies on machine m, a clean-up item per study (CORES_SH): [{kind cores, study, dir
    (studies/STUDY), paths, kb, files, newest}], by study."""
    out = m.sh(f"cd {shlex.quote(root)} 2>/dev/null || exit 0\n{CORES_SH}", timeout=1800).decode("utf-8", "replace")
    by: dict = {}
    for line in out.splitlines():
      f = line.split(" ", 3)
      if len(f) == 4 and f[0] == "core" and f[1].isdigit() and f[3].startswith("studies/") and f[3].count("/") >= 2:
        x = by.setdefault(f[3].split("/")[1], {"paths": [], "kb": 0, "newest": 0})
        x["paths"].append(f[3])
        x["kb"] += int(f[1])
        x["newest"] = max(x["newest"], int(f[2]) if f[2].isdigit() else 0)
    return [{"code": None, "dir": f"studies/{st}", "env": None, "variant": None, "whole": False, "kind": "cores", "study": st,
             "paths": sorted(x["paths"]), "kb": x["kb"], "files": len(x["paths"]), "newest": x["newest"] or None, "last": None}
            for st, x in sorted(by.items())]

  def builds_used(self) -> dict[int, tuple[bool, float]]:
    """{build: (whether a run or attempt under way uses its snapshot, when one last did)}: each build of a run (a run
    group's: several) or attempt, and those they were built against, all levels."""
    deps, out = {r["id"]: json.loads(r["deps"] or "{}").values() for r in self.q("SELECT id, deps FROM builds")}, {}
    for r in self.q("SELECT build, builds, state IN ('waiting', 'submitting', 'pending', 'running') AS busy, "
                    "MAX(COALESCE(finished, submitted, queued, 0)) AS t FROM runs WHERE build IS NOT NULL GROUP BY build, builds, busy "
                    "UNION ALL SELECT t.build, NULL, t.state IN ('waiting', 'submitting', 'queued', 'running'), "
                    "MAX(COALESCE(t.finished, j.submitted, j.queued, 0)) FROM attempts t LEFT JOIN jobs j ON j.id = t.job "
                    "WHERE t.build IS NOT NULL GROUP BY t.build, t.state IN ('waiting', 'submitting', 'queued', 'running')"):
      todo, seen = [r["build"], *json.loads(r["builds"] or "{}").values()], set()
      while todo:
        if (b := todo.pop()) not in seen:
          seen.add(b)
          todo += deps.get(b, ())
      for b in seen:
        busy, t = out.get(b, (False, 0))
        out[b] = (busy or bool(r["busy"]), max(t, r["t"] or 0))
    return out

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
    items = self.orphans(name, days, sizes=False, cores=chosen is None or any(str(c.get("dir") or "").startswith("studies/") for c in chosen))
    kb = {}  # (the sizes chosen ones were found with: what is said of it)
    if chosen is not None:
      want = {(c.get("code"), c.get("dir"), c.get("env")) for c in chosen}
      kb = {(c.get("code"), c.get("dir"), c.get("env")): c["kb"] for c in chosen if c.get("kb")}
      items = [i for i in items if (i["code"], i["dir"], i["env"]) in want]
    if not items:
      return []
    m, root = self.machine(name), self.root(self.machine(name))
    paths, gone = [p for i in items for p in i["paths"]], [0]
    if paths:  # (first their files, counted as they go: the most of the time; then the rest, as before)
      def line(text):
        n, _, p = text.partition(" ")
        if n.isdigit():
          gone[0] = int(n)
        if progress and n.isdigit():
          progress(int(n), re.sub(r"^removed (directory )?'(.*)'$", r"\2", p))
      done = m.sh_lines(f"{{\ncd {shlex.quote(root)} || exit 1\nLC_ALL=C rm -rfv -- {' '.join(shlex.quote(p) for p in paths)} | "  # (in braces: all of it, or nothing: a line cut off with the connection ends in half a path)
                        "awk '{n++} n % 200 == 0 {print n, $0; fflush()} END {print n + 0, \"\"}'\n}\n", line, cancelled)
      if not done:
        log.info(f"cleaning up on {name}: cancelled")
        self.event("prune", "machine", name, f"clean-up stopped after {gone[0]} files and directories removed", detail={"items": len(items)})
        return None
    lines = [f"cd {shlex.quote(root)} || exit 1"]
    for i in items:
      if i.get("kind") == "cores":  # (its files, removed above: nothing else)
        continue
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
    m.sh("{\n" + "\n".join(lines) + "\ntrue\n}\n", timeout=600)
    for i in items:  # (a study build that is gone: built again when a study needs it)
      if i.get("kind") == "params" and i["variant"]:
        self.x("UPDATE builds SET state='pruned' WHERE machine=? AND variant=? AND state='done'",
               (name + (f"%{i['env']}" if i["env"] else ""), i["variant"]))
    what = [f"core dumps of {i['study']}" if i.get("kind") == "cores" else i["dir"] if i.get("kind") == "snapshot" else f"{i['code']}" + (f":{i['variant']}" if i["dir"] else "") + (f" ({i['env']})" if i["env"] else "")
            for i in items]
    log.info(f"pruned on {name}: " + ", ".join(what))
    size = sum(kb.get((i["code"], i["dir"], i["env"]), 0) for i in items)
    dirs, cores = sum(i.get("kind") != "cores" for i in items), sum(len(i["paths"]) for i in items if i.get("kind") == "cores")
    said = [f"{dirs} director{'ies' if dirs > 1 else 'y'}" if dirs else "", f"{cores} core dump{'s' if cores > 1 else ''}" if cores else ""]
    self.event("prune", "machine", name, "cleaned up: " + ", ".join(x for x in said if x) + (f", {size_said(size)}" if size else ""),
               detail={"removed": what[:200], "kb": size}, of=[("code", i["code"]) for i in items if i.get("code")])
    return items
