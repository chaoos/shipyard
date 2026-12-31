"""What a study takes on disk (its Overview's Storage, beside its node-hours): here, its directory by what is in it, each
target's files copied back and what was made of them here (e.g. a report exported to .sqlite by a script), its results and
own files; on its machines, their directories of it as du says them, when asked for (a scratch file system takes a while),
the last answer of each kept. In kB as on disk (du's), a file with several links once."""

from __future__ import annotations
import json
import os
import shlex
import time
from collections import Counter
from typing import TYPE_CHECKING

from ..names import base_of
from ..studies import run_dir_name

if TYPE_CHECKING:
  from ..studies import Study

STORED = "storage:"  # (a setting per study: {machine: {at, kb: {directory below its own there: kB}}})
MADE_OF = 3  # (the kinds of files made here that are named, the largest first)


class Storing:
  """Yard: what a study takes on disk, here and on its machines."""

  def study_storage(self, name) -> dict:
    """{here: {targets: {target: kB}, other: {name in its directory: kB}, kb (all of it), copied, made (kB: of its runs' files,
    copied back or made here), made_of: [the kinds of those, the largest first]}, there: {machine: {at, targets, other, kb} as
    last measured (storage_there); None: not yet}} (each machine it has runs or attempts on, or runs on now)."""
    s = self.study(name)
    targets = self.storage_targets(s)
    try:
      had = json.loads(self.setting(STORED + s.name) or "{}")
    except ValueError:
      had = {}
    there = {m: self.storage_by(had[m], m, targets) if m in had else None for m in dict.fromkeys(map(base_of, targets))}
    return {"here": self.storage_here(s, targets), "there": there}

  def storage_targets(self, s: Study) -> list[str]:
    """The targets of a study now, then those only its runs or attempts of before are of."""
    now = [t for c in s.codes for ts in s.targets_of[c].values() for t in ts]
    was = [r["target"] for r in self.q("SELECT DISTINCT target FROM attempts WHERE study=? UNION SELECT DISTINCT target FROM runs WHERE study=? ORDER BY 1",
                                       (s.name, s.name))]
    return list(dict.fromkeys([*now, *was]))

  def storage_here(self, s: Study, targets) -> dict:
    """(study_storage) Its directory here."""
    of_dir = {run_dir_name(t): t for t in targets}
    copied, recorded = set(), set()  # (the files copied back; the directories of which it is known what was)
    for a in self.q("SELECT target, slug, id, local, copied FROM attempts WHERE study=? AND copied IS NOT NULL", (s.name,)):
      d = str(self.attempt_local(s, a))
      recorded.add(d)
      copied.update(f"{d}/{f}" for f in json.loads(a["copied"]))
    seen, by, other, made, kinds = set(), Counter(), Counter(), 0, Counter()
    try:
      own = os.stat(s.dir).st_blocks * 512
      tops = sorted(os.scandir(s.dir), key=lambda e: (e.name != s.runs_dir.name, e.name))  # (its runs first: a result kept whole is a link to one's file)
    except OSError:
      own, tops = 0, []
    for top in tops:
      runs = top.name == s.runs_dir.name
      for path, size, known in on_disk(top, seen, recorded):
        if runs:
          rest = path[len(top.path) + 1:].split("/", 1)
          by[of_dir.get(rest[0], rest[0])] += size  # (one of a target it is no longer known to have: its directory's name)
          if known and path not in copied:
            made += size
            kinds[os.path.splitext(path)[1] or os.path.basename(path)] += size
        else:
          other[top.name] += size
    kb = lambda c: {k: n // 1024 for k, n in sorted(c.items()) if k}
    every = sum(by.values())
    return {"targets": kb(by), "other": kb(other), "kb": (own + every + sum(other.values())) // 1024, "copied": (every - made) // 1024, "made": made // 1024,
            "made_of": [k for k, _ in kinds.most_common(MADE_OF)]}

  def storage_there(self, name, machine) -> dict:
    """What a study takes on a machine, asked now (du of its directory there), and kept: {at, targets: {target: kB}, other:
    {shared, jobs, …: kB}, kb}."""
    s = self.study(name)
    targets = self.storage_targets(s)
    if machine not in map(base_of, targets):
      raise ValueError(f"{machine}: not a machine of the study")
    m = self.machine(machine)
    text = m.sh(f"cd {shlex.quote(f'{self.root(m)}/studies/{s.name}')} 2>/dev/null || exit 0; du -k --max-depth=2 . 2>/dev/null; true", timeout=1800)
    kb = {}
    for ln in text.decode("utf-8", "replace").splitlines():
      n, _, p = ln.partition("\t")
      if n.isdigit() and p and (p.count("/") < 2 or p.startswith("./runs/")):  # (its directories, and those of runs/: a target each)
        kb[p.removeprefix("./")] = int(n)
    e = {"at": time.time(), "kb": kb}
    with self.lock:  # (another machine's answer meanwhile: kept too)
      self.set_setting(STORED + s.name, json.dumps({**json.loads(self.setting(STORED + s.name) or "{}"), machine: e}))
    return self.storage_by(e, machine, targets)

  @staticmethod
  def storage_by(e: dict, machine, targets) -> dict:
    """(storage_there) A machine's answer by target."""
    kb, of_dir = e["kb"], {run_dir_name(t): t for t in targets}
    runs = {p[5:]: n for p, n in kb.items() if p.startswith("runs/")}
    other = {p: n for p, n in kb.items() if "/" not in p and p not in (".", "runs")}
    return {"at": e["at"], "targets": {of_dir.get(d, d): n for d, n in sorted(runs.items())}, "other": dict(sorted(other.items())), "kb": kb.get(".", 0)}


def on_disk(top, seen: set, recorded: set):
  """(path, bytes on disk, whether it is in one of the directories recorded) of an entry of a directory and all below it; a
  file with several links once (seen). What is gone meanwhile, or not to be read: left out."""
  left = [(top, False)]
  while left:
    e, known = left.pop()
    try:
      st, is_dir = e.stat(follow_symlinks=False), e.is_dir(follow_symlinks=False)
      if st.st_nlink > 1 and not is_dir:
        if (st.st_dev, st.st_ino) in seen:
          continue
        seen.add((st.st_dev, st.st_ino))
      if is_dir:
        known = known or e.path in recorded
        with os.scandir(e.path) as entries:
          left += [(x, known) for x in entries]
    except OSError:
      continue
    yield e.path, st.st_blocks * 512, known and not is_dir
