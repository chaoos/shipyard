"""A run's logs and files: browsing them, here and on the machine."""

from __future__ import annotations
import io
import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

from ..hub import NotFound
from ..names import base_of, sh_path
from ..common import MARK, read_end
from ..capture import MANIFEST as CAPTURES, parse_captures
from ..studies import (point_rows, glob_re, path_matches, log_files, log_order, RESERVED_FILES, file_pattern,
                       FINAL, Study, point_dir_of, RUN_SCRIPT, run_dir_name, split_key, exit_how, run_errors)
from ..studies.values import point_values
from .helpers import RUN_FILES_SHOWN
from .steps import last_round, launches


class Browsing:
  """Yard: a run's logs and files."""

  SHARED_TAB = "@shared/"  # (a file of the run's shared directory, as run_log names it)
  PANE_SSH = 20  # s what a pane shows waits for the machine (ConnectTimeout is 15)

  def run_info(self, run_id) -> dict:
    """A run by its id alone (#/run/ID): {id, study, target, slug, rep (its place among those of its point that count;
    None: it does not), state}. The id a further copy of it had before (a trial kept aside): the run's."""
    get = "SELECT id, study, target, slug, state FROM runs WHERE id="
    r = (self.q(get + "?", (run_id,)) or [None])[0] or self.one(get + "(SELECT run FROM moves WHERE old_run=?)", (run_id,), f"No run {run_id}")
    s = self.studies().get(r["study"])
    if s is None:
      raise NotFound(f"No run {run_id}: its study {r['study']} is gone")
    return {**r, "rep": self.run_states(s)[r["id"]]["rep"] if isinstance(s, Study) else None}

  def moved_to(self, path) -> list[dict]:
    """Where the files of a path of before are now (a note has it). Before a study's runs were one pool they were in runs/T/P/rN,
    trial/runs/T/P/rN, trial/kept/K/runs/T/P/rN (T: the machine, P: the point). Of a run, of a file in it, or of all runs below
    path: [{run, study, path, stays: its files are where they were (not moved), state (None: deleted since), at: when it was submitted,
    there, before: it was there until the trial was kept, when its point was tried again}], the newest first."""
    p, name, rel = Path(os.path.abspath(Path(path).expanduser())), None, None
    for n, s in self.studies().items():
      d = s.dir if isinstance(s, Study) else Path(s["path"]).parent
      for a, b in ((p, d), (Path(os.path.realpath(p)), Path(os.path.realpath(d)))):
        if a.is_relative_to(b):
          name, top, rel = n, d, a.relative_to(b).as_posix()
    if name is None:
      raise ValueError(f"{sh_path(str(p))}: not in the directory of a study")
    if not rel.startswith("trial/") and (m := re.search(r"(?:^|/)files/([^/]+/[^/]+/r[0-9]+(?:/.*)?)$", rel)):
      rel = f"runs/{m[1]}"  # (kept in the results folder: the run's own file)
    out = {}
    for m in self.q("SELECT moves.*, runs.target, runs.slug, runs.state, COALESCE(runs.submitted, runs.queued) AS at FROM moves LEFT JOIN runs ON runs.id = moves.run ORDER BY moves.id"):
      src = m["src"] or ""
      was = re.sub(r"^trial/kept/[0-9]+/", "trial/", src) if rel.startswith("trial/runs/") else src
      if split_key(m["old_study"])[0] != name or not src:
        continue
      if rel == was or rel.startswith(was + "/"):
        below = rel[len(was) + 1:]
      elif rel == "." or was.startswith(rel + "/"):
        below = ""
      else:
        continue
      d = top / (src if m["done"] != 1 else f"runs/{run_dir_name(m['target'])}/{m['slug']}/{m['run']}" if m["state"] else m["dest"])
      x = {"run": m["run"], "study": name, "path": str(d / below if below else d), "stays": m["done"] != 1, "state": m["state"], "at": m["at"],
           "there": (d / below).exists(), "before": was != src}
      if m["run"] not in out or (out[m["run"]]["before"], out[m["run"]]["stays"]) > (x["before"], x["stays"]):  # (of its copies: the one moved)
        out[m["run"]] = x
    return sorted(out.values(), key=lambda x: (x["before"], -(x["at"] or 0)))

  def run_log(self, run_id, nbytes=20000, file=None) -> dict:
    """run_files_log, and the files of the run's shared directory ({shared_dir}, on the machine: shared with other
    runs, never copied back): shared {dir, files [{name, size, text}], error}; file @shared/PATH: the end of that one."""
    shared = file[len(self.SHARED_TAB):] if file and file.startswith(self.SHARED_TAB) else None
    if shared is not None and (not shared or shared.startswith("/") or ".." in Path(shared).parts):
      raise ValueError(f"not a file of the shared directory: {shared}")
    out = self.run_files_log(run_id, nbytes, None if shared is not None else file)
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,), f"No run {run_id}")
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
                    "printf '%s\\t%s\\t%s\\n' \"$z\" \"$t\" \"${f#./}\"; done\ntrue\n", timeout=self.PANE_SSH).decode("utf-8", "replace")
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
      data = m.sh(f"tail -c {int(nbytes)} {q(sd + '/' + shared)} 2>/dev/null; true", timeout=self.PANE_SSH)
      size = next((f["size"] for f in out["shared"]["files"] if f["name"] == shared), len(data))
      out.update(file=self.SHARED_TAB + shared, text=data.decode("utf-8", "replace"), cut=size > nbytes)
    return out

  def asks_machine(self, run_id, where=None, file=None) -> str | None:
    """The machine a run's log (where None; file: of it), its files (where: as run_ls) are asked of, when they are; None: what
    is here (a run that ended, copied back), or no such run (then its error, at once)."""
    rows = self.q("SELECT target, state, copying, run_dir, dir_gone, study, slug, rep, id FROM runs WHERE id=?", (run_id,))
    if not rows:
      return None
    r, on = rows[0], base_of(rows[0]["target"])
    if where in ("machine", "shared") or file and file.startswith(self.SHARED_TAB):
      return on
    if r["state"] not in FINAL or r["copying"]:
      return on if r["run_dir"] and not r["dir_gone"] and where != "local" else None
    if where == "local":
      return None
    try:
      here = self.local_run_dir(self.study(r["study"]), r).is_dir()
    except (ValueError, NotFound):
      here = False
    return None if here or not r["run_dir"] or r["dir_gone"] else on

  BROWSE_MAX = 2000  # (the entries of a directory a run's file browser lists; more: cut, said)

  BROWSE_FIND = 500  # (the names a search below finds, at most)

  BROWSE_WHERE = {"local": "copied back", "machine": "on the machine", "shared": "the shared directory"}

  def browse_root(self, r, where: str):
    """(the directory, the machine or None) a run's files are browsed in: local, its files copied back; machine, its
    directory there (not one that is another run's now); shared, its shared directory there."""
    if where == "local":
      return self.local_run_dir(self.study(r["study"]), r), None
    if where == "machine":
      if r["dir_gone"]:
        raise NotFound("only its files copied back: its directory on the machine is another run's now")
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
      raise ValueError(f"not a path in the run's directory: {sh_path(p)}")
    return "" if p in ("", ".") else p

  def browse_wheres(self, r) -> list[str]:
    """Where a run's files can be browsed: copied back (there), on the machine, its shared directory."""
    out = []
    try:
      if self.local_run_dir(self.study(r["study"]), r).is_dir():
        out.append("local")
    except (ValueError, NotFound):
      pass
    if r["run_dir"] and not r["dir_gone"]:
      out.append("machine")
    if json.loads(r["run_env"] or "{}").get("shared_dir"):
      out.append("shared")
    return out

  def run_ls(self, run_id, where=None, rel="", q="", deep=False) -> dict:
    """One directory of a run's files (where: local, machine, shared; default: on the machine while it is under way,
    else copied back): {where, wheres, root, dir, entries [{name, dir, size, mtime, n (a directory's entries), local
    (on the machine: copied back too)}], cut}; q with deep: the names below it that have q in them (name: its path from
    dir), the first BROWSE_FIND."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,), f"No run {run_id}")
    wheres = self.browse_wheres(r)
    if not wheres:
      raise NotFound("no files yet: it has no directory on the machine, and nothing was copied back")
    where = where or ("machine" if (r["state"] not in FINAL or r["copying"]) and "machine" in wheres else wheres[0])
    rel = self.browse_rel(rel)
    root, m = self.browse_root(r, where)
    q = str(q or "").strip()
    out = {"where": where, "wheres": wheres, "root": str(root), "dir": rel, **self.ls_at(root, m, r["target"], where, rel, q, deep)}
    if m is not None:
      if r["state"] in FINAL and "local" in wheres and where == "machine":  # (each: copied back too, or there only)
        local = self.local_run_dir(self.study(r["study"]), r) / rel
        for e in out["entries"]:
          e["local"] = (local / e["name"]).exists()
    if where == "local":  # (what shipyard did not copy back: made here, changed here)
      self.mark_made_here(r, Path(root), rel, out["entries"])
      self.times_there(r, rel, out["entries"])
    if where != "shared":  # (an output file of the study: marked, as in the tabs)
      marks = self.output_of(r, [{"name": f"{rel}/{e['name']}" if rel else e["name"]} for e in out["entries"]])
      for e, x in zip(out["entries"], marks):
        e.update({k: x[k] for k in ("output", "output_path", "not_expected") if k in x})
    out["entries"].sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return out

  def ls_at(self, root, m, target, where, rel, q="", deep=False) -> dict:
    """One directory's entries, here (m None) or on the machine: {entries, cut, q}; q with deep: the names below that have q."""
    out = {"entries": [], "cut": False, "q": q if deep else ""}
    if m is not None:
      return {**out, **self.browse_remote(m, target, str(root), rel, q if deep else "")}
    base = Path(root) / rel
    if not base.is_dir():
      raise NotFound(f"no directory {sh_path(rel) or '.'} {self.BROWSE_WHERE[where]}")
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
    return out

  @staticmethod
  def times_there(r, rel: str, entries: list) -> None:
    """Entries of a run's files copied back, each one shipyard copied since it kept their times with the times of the
    original: ctime_there, btime_there (None: its file system keeps none)."""
    times = json.loads(r.get("times") or "{}")
    for e in entries if times else ():
      if t := times.get(f"{rel}/{e['name']}" if rel else e["name"]):
        e.update(ctime_there=t[1], btime_there=t[2])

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
    fmt = '-printf "$fmt"'  # (with the change and creation times; a find that knows no %B: without it)
    body0 = ("fmt='%y\\t%s\\t%T@\\t%C@\\t%B@\\t%P\\n'; find . -maxdepth 0 -printf '%B@' >/dev/null 2>&1 || "
             "fmt='%y\\t%s\\t%T@\\t%C@\\t-\\t%P\\n'\n")
    if q:
      pat = "*" + re.sub(r"([*?\[\]\\])", r"\\\1", q) + "*"
      body = f"find . -mindepth 1 -iname {shlex.quote(pat)} {fmt} 2>/dev/null | head -{self.BROWSE_FIND + 1}"
    else:
      body = (f"find . -mindepth 1 -maxdepth 1 {fmt} 2>/dev/null | head -{self.BROWSE_MAX + 1}; echo '{MARK}'; "
              "find . -mindepth 2 -maxdepth 2 -printf '%h\\n' 2>/dev/null | head -200000 | sort | uniq -c")
    text = m.sh(f"cd {d} 2>/dev/null || {{ echo NODIR; exit 0; }}\n{body0}{body}\ntrue\n", timeout=self.PANE_SSH).decode("utf-8", "replace")
    if text.startswith("NODIR"):
      raise NotFound(f"no directory {sh_path(rel) or '.'} on the machine (any more)")
    listing, _, counts = text.partition(MARK + "\n")
    n = {}
    for ln in counts.splitlines():
      c, _, h = ln.strip().partition(" ")
      if c.isdigit():
        n[h.strip().removeprefix("./")] = int(c)
    entries = []
    for ln in listing.splitlines():
      y, z, t, c, b, name = (ln.split("\t", 5) + [""] * 5)[:6]
      if not name:
        continue
      dd, at = y == "d", lambda t: float(t) if re.fullmatch(r"[\d.]+", t) and float(t) > 0 else None
      entries.append({"name": name, "dir": dd, "size": None if dd else (int(z) if z.isdigit() else None),
                      "mtime": at(t), "ctime": at(c), "btime": at(b), **({"n": n.get(name, 0)} if dd else {})})
    cap = self.BROWSE_FIND if q else self.BROWSE_MAX
    out = {"entries": entries[:cap], "cut": len(entries) > cap}
    cache[key] = (time.time(), out)
    if len(cache) > 200:
      cache.pop(next(iter(cache)))
    return out

  def run_file(self, run_id, where, rel, start=False, nbytes=20000, at=None) -> dict:
    """A slice of one of a run's files (run_ls's where): its end (start: its beginning; at: around that byte, begun at a
    line), nbytes of it: {where, path, size, cut, text; with at: from (its first byte), from_line (the lines before it),
    at_line (the line of byte at, from 0)} or, not text, {binary: True, kind (as file says)}."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,), f"No run {run_id}")
    rel = self.browse_rel(rel)
    if not rel:
      raise ValueError("which file?")
    nbytes = max(1000, min(int(nbytes), 4_000_000))
    root, m = self.browse_root(r, where)
    out = {"where": where, "path": rel, "start": bool(start)}
    if where != "shared":
      out.update({k: v for k, v in self.output_of(r, [{"name": rel}])[0].items() if k in ("output", "output_path", "not_expected")})
    return {**out, **self.file_at(root, m, where, rel, start, nbytes, at, json.loads(r["times"] or "{}") if where == "local" else None)}

  def file_at(self, root, m, where, rel, start=False, nbytes=20000, at=None, times=None) -> dict:
    """run_file of a file below root, here (m None) or on the machine (times: the originals' of files copied back)."""
    out = {"where": where, "path": rel, "start": bool(start)}
    # (its stdout, stderr not there (yet: a run under way, nothing written): empty, as the log has them)
    empty = {**out, "size": 0, "cut": False, "text": ""} if where != "shared" and rel in ("stdout", "stderr") else None
    if m is None:
      f = Path(root) / rel
      if not f.is_file():
        if empty:
          return empty
        raise NotFound(f"no file {sh_path(rel)} {self.BROWSE_WHERE[where]}")
      st = f.stat()
      size, out["mtime"] = st.st_size, st.st_mtime
      if times and (t := times.get(rel)):  # (the original's: copied back since they are kept)
        out.update(ctime_there=t[1], btime_there=t[2])
      with open(f, "rb") as fh:
        head = fh.read(4096)
        if b"\0" in head:
          try:
            kind = subprocess.run(["file", "-b", str(f)], capture_output=True, timeout=10).stdout.decode(errors="replace").strip()
          except (OSError, subprocess.SubprocessError):
            kind = ""
          return {**out, "size": size, "binary": True, "kind": kind[:200]}
        if at is not None:
          return {**out, **self.slice_at(fh, size, int(at), nbytes)}
        fh.seek(0 if start else max(0, size - nbytes))
        data = fh.read(nbytes)
      return {**out, "size": size, "cut": size > nbytes, "text": data.decode("utf-8", "replace")}
    f = shlex.quote(f"{root}/{rel}")
    text = m.sh(f"f={f}; [ -f \"$f\" ] || {{ echo NOFILE; exit 0; }}\n"
                "z=$(stat -c %s:%Y:%Z:%W \"$f\"); a=$(head -c 4096 \"$f\" | wc -c); b=$(head -c 4096 \"$f\" | tr -d '\\000' | wc -c)\n"
                "if [ \"$a\" != \"$b\" ]; then echo \"$z bin $(file -b \"$f\" 2>/dev/null | head -c 200)\"; exit 0; fi\n"
                f"echo \"$z text\"; {self.remote_slice(start, nbytes, at)}\n", timeout=self.PANE_SSH)
    first, _, data = text.partition(b"\n")
    first = first.decode("utf-8", "replace")
    if first.startswith("NOFILE") and empty:
      return empty
    if first.startswith("NOFILE") or not first.split(" ", 1)[0].split(":")[0].isdigit():
      raise NotFound(f"no file {sh_path(rel)} {self.BROWSE_WHERE[where]}")
    zt, kind, rest = (first.split(" ", 2) + ["", ""])[:3]
    z, *ts = zt.split(":")
    out.update({k: float(v) if v.isdigit() and int(v) > 0 else None for k, v in zip(("mtime", "ctime", "btime"), ts)})
    if kind == "bin":
      return {**out, "size": int(z), "binary": True, "kind": rest.strip()}
    if at is not None:  # (the lines before it, then the slice: as slice_at)
      before, _, data = data.partition(b"\n")
      first = int(before) if before.strip().isdigit() else 0
      return {**out, **self.slice_at(io.BytesIO(data), int(z), int(at), nbytes, (self.slice_from(int(at), nbytes), first))}
    return {**out, "size": int(z), "cut": int(z) > nbytes, "text": data.decode("utf-8", "replace")}

  @staticmethod
  def slice_from(at: int, nbytes: int) -> int:
    """Where what is read of a slice around byte at begins: a third of it before at, a byte more (whether a line begins
    there: the newline before it)."""
    return max(0, at - nbytes // 3 - 1)

  @classmethod
  def remote_slice(cls, start, nbytes, at) -> str:
    """The shell of run_file's text on the machine: its start, its end, or (at) how many lines are before the slice, and
    the slice (from slice_from)."""
    if at is None:
      return f"{'head' if start else 'tail'} -c {nbytes} \"$f\""
    b = cls.slice_from(int(at), nbytes)
    return f"head -c {b} \"$f\" | wc -l; tail -c +{b + 1} \"$f\" | head -c {nbytes + 1}"

  @classmethod
  def slice_at(cls, fh, size: int, at: int, nbytes: int, known=None) -> dict:
    """The slice of an open file around byte at, begun at a line (known: (where it was read from, the lines before
    that), fh then what was read; else counted here, the file read in blocks to there): {cut, text, from (its first
    byte), from_line (the lines before it), at_line (the line of byte at, from 0)}."""
    at = max(0, min(at, size))
    if known is None:
      b, n = cls.slice_from(at, nbytes), 0
      fh.seek(0)
      while fh.tell() < b:
        n += fh.read(min(1 << 20, b - fh.tell())).count(b"\n")
      data = fh.read(nbytes + 1)
    else:
      (b, n), data = known, fh.read(nbytes + 1)
    if b > 0:  # (from the line after the first newline, where that is before at)
      k = data.find(b"\n")
      if 0 <= k and b + k < at:
        data, b, n = data[k + 1:], b + k + 1, n + 1
      else:
        data, b = data[1:], b + 1
    data = data[:nbytes]
    return {"size": size, "cut": b > 0 or b + len(data) < size, "text": data.decode("utf-8", "replace"), "from": b, "from_line": n,
            "at_line": n + data[:max(0, at - b)].count(b"\n")}

  def run_failures(self, run_id) -> dict:
    """What went wrong in a run, of its files here (studies/errors.py run_errors): {id, how, steps (its failed ones, each
    with its errors), errors, more; there: its files are not here, on the machine (Fetch); ask_slurm: a Slurm job whose
    steps Slurm was not asked for (POST /api/run/ID/steps); not_launched: launches of its job script that did not run}."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,), f"No run {run_id}")
    st = json.loads(r["steps"] or "null") or {}
    out = {"id": run_id, "how": exit_how(r["exit_code"]), "steps": [], "errors": [], "more": 0,
           "ask_slurm": r["state"] in FINAL and "slurm" not in str(st.get("from", "")) and bool(self.slurm_runs([run_id])),
           "not_launched": max(0, (st.get("of") or 0) - (st.get("n") or 0)) if st.get("of") and not st.get("about") and st.get("from", "none") != "none" else 0}
    try:
      local = self.local_run_dir(self.study(r["study"]), r)
    except (ValueError, NotFound):
      local = None
    if local is None or not local.is_dir():
      return {**out, "there": bool(r["run_dir"] and not r["dir_gone"])}
    try:
      caps = last_round(parse_captures((local / CAPTURES).read_text(errors="replace")))
    except OSError:
      caps = []
    if out["not_launched"] and "slurm" not in st.get("from", ""):  # (its captures alone say it where each launch has one)
      try:
        ls = launches((local / RUN_SCRIPT).read_text(errors="replace"))[0]
      except (OSError, ValueError):
        ls = []
      if not ls or not all(x["file"] for x in ls):
        out["not_launched"] = 0
    rows = self.run_steps(run_id)  # (with those not counted: .batch, a capture in no step of Slurm's)
    return {**out, **run_errors(local, r["exit_code"], rows, caps)}

  def run_file_path(self, run_id, rel) -> Path:
    """A file of a run copied back (to download)."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,), f"No run {run_id}")
    rel = self.browse_rel(rel)
    f = self.local_run_dir(self.study(r["study"]), r) / rel
    if not rel or not f.is_file():
      raise NotFound(f"no file {sh_path(rel)} copied back")
    return f

  def run_files_log(self, run_id, nbytes=20000, file=None) -> dict:
    """The end of a run's stdout and stderr, the other text files it wrote (files: name, size), its shipyard_capture
    calls (captures: parse_captures), where its job.sh is (script: local, machine or None) and, with file, the end of
    that one: what was collected once it ended, else from its machine."""
    r = self.one("SELECT * FROM runs WHERE id=?", (run_id,), f"No run {run_id}")
    # (its job.sh on the machine, if its directory there is still its own)
    machine_script = "machine" if r["run_dir"] and not r["dir_gone"] else None
    out = {"state": r["state"], "stdout": "", "stderr": "", "files": [], "source": self.run_source(r), "script": machine_script}
    if file and (file.startswith("/") or ".." in Path(file).parts or file in RESERVED_FILES):
      raise ValueError(f"not a file of the run: {file}")
    if r["state"] in FINAL and not r["copying"]:  # (being copied back: as it is on the machine, until it is here)
      try:
        local = self.local_run_dir(self.study(r["study"]), r)
        for k in ("stdout", "stderr"):
          f = local / k
          if f.exists():
            out[k] = read_end(f, nbytes)[0].decode("utf-8", "replace")
        more = {"over": 0, "other": 0, "own": sum((local / f).is_file() for f in RESERVED_FILES), "where": "copied back"}
        files = log_files(local, RUN_FILES_SHOWN, more) if local.is_dir() else []
        out["files"] = self.output_of(r, [{"name": str(f.relative_to(local)), "size": f.stat().st_size} for f in files])
        out["more"] = more  # (the files not shown: text files past the first RUN_FILES_SHOWN, the others; own: shipyard's)
        if (local / CAPTURES).is_file():  # (shipyard_capture: its calls, each file it wrote)
          out["captures"] = parse_captures((local / CAPTURES).read_text(errors="replace"))
        if out["stdout"] or out["stderr"] or files:
          if file:
            f = local / file
            if not f.is_file():
              raise NotFound(f"{sh_path(file)} was not copied back (collect names the files copied back)")
            data, size = read_end(f, nbytes)
            out.update(file=file, text=data.decode("utf-8", "replace"), cut=size > nbytes)
          if (local / RUN_SCRIPT).is_file():  # (copied back with it; runs copied back before: on the machine)
            out["script"] = "local"
          return out
      except (ValueError, NotFound):
        if file:
          raise
    if not r["run_dir"] or r["dir_gone"]:
      return out
    d = shlex.quote(r["run_dir"])
    # (the files, each with its size and whether it is text: not empty, under 50 MB, text (looked at for the first 300 of those))
    ls = ("cd " + d + " 2>/dev/null && find . -type f -printf '%s\\t%P\\n' 2>/dev/null | head -20000 | { k=0; while IFS=$'\\t' read -r z f; do t=0; "
          "if [ \"$z\" -gt 0 ] && [ \"$z\" -lt 52428800 ]; then if [ $k -lt 300 ]; then k=$((k+1)); grep -Iq . \"$f\" 2>/dev/null && t=1; else t=2; fi; fi; "
          "printf '%s\\t%s\\t%s\\n' \"$z\" \"$t\" \"$f\"; done; }")
    tail = f'tail -c {int(nbytes)} {d}/{shlex.quote(file)} 2>/dev/null; ' if file else ""
    text = self.machine(r["target"]).sh(f'tail -c {int(nbytes)} {d}/stdout 2>/dev/null; echo "{MARK}"; '
                                        f'tail -c {int(nbytes)} {d}/stderr 2>/dev/null; echo "{MARK}"; ({ls}); echo "{MARK}"; '
                                        f'tail -c 1000000 {d}/{CAPTURES} 2>/dev/null; echo "{MARK}"; {tail}true', timeout=self.PANE_SSH).decode("utf-8", "replace")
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
    of the run, of each of its points) with it: output (its name), output_path; not_expected: its condition, False of that
    point (a file copied back before the condition was set: it stays)."""
    try:
      s = self.study(r["study"])
    except Exception:  # (a study that does not load: its files unmarked)
      return files
    pats, now = [], self.row_now(r, None)
    for o in s.outputs:
      has = self.expected(s, now, s.whens.get(o["name"]))
      for p in point_rows(now):
        pat = file_pattern(o["path"], {**point_values(p), **json.loads(p.get("computed") or "{}")}, point_dir_of(p))
        pats.append((o, glob_re(pat), pat, has.get(self.slug_of(now, p)) is False))
    for f in files:
      o, _, _, off = next((x for x in pats if path_matches(x[1], f["name"], x[2])), (None,) * 4)
      if o:
        f.update(output=o["name"], output_path=o.get("there") or o["path"], **({"not_expected": s.whens[o["name"]].text} if off else {}))
    return files
