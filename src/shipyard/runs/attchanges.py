"""What changed since an attempt ran (../../docs/plan/40-data-points.md §4, Accept as current… as of runs): of each part of
what it runs that differs (its step script, setup, input files, sbatch options, tasks, profiler, build: repeats.py PARTS),
as it ran (its texts kept in blobs when it was submitted: run_env's parts) against as it would run now; its build built
anew since; the outdated attempts chosen, those of the same change together."""

from __future__ import annotations
import json
from typing import TYPE_CHECKING

from .helpers import udiff
from .repeats import PARTS, attempt_parts, part_texts, parts_changed

if TYPE_CHECKING:
  from ..studies import Study


class AttemptChanges:
  """Yard: what changed since attempts ran."""

  def attempt_changes(self, s: Study, a, p: dict, e: dict) -> list[dict]:
    """Of an outdated attempt (a: its row; p: its data point now, data_points'; e: repeat_states' of it) each reason with
    what changed, as outdatedItems on the page shows a run's: [{why, kind (build, script, sbatch, instance; none: the why
    alone), …}]."""
    out = []
    for rb in self.attempts_rebuilt(s, [a]).values():
      brief = lambda b: b and {k: b[k] for k in ("id", "code", "variant", "finished", "sha", "subject")}  # noqa: E731
      out.append({"why": rb[0], "kind": "build", "builds": [{"then": brief(x), "now": brief(y), "diff": d}
                                                            for x, y, d in self.built_anew([a["build"]], [int(i) for i in rb[1].split(",")])]})
    then, now = attempt_parts(a), p.get("parts")
    texts = part_texts(self.point_what(s, p["target"], {**p["values"], "code": p["code"], "variant": p["variant"]}, p["instance"])) if now else {}
    for k in parts_changed(then, now):
      x = {"why": f"{PARTS[k]} changed"}
      if k in ("step", "setup", "files"):
        was = {n: then[k] for n in ["step"]} if k == "step" else {"setup": then[k]} if k == "setup" else {f[0]: f[2] for f in then[k]}
        new = {"step": texts["step"]} if k == "step" else {"setup": texts["setup"]} if k == "setup" else {f[0]: f[2] for f in texts["files"]}
        x |= {"kind": "script", "as": "recorded", "files": []}
        for n in dict.fromkeys([*was, *new]):
          a_, b_ = self.blob_get(was[n]) if n in was else None, new.get(n)
          if n in was and a_ is None:  # (its text not kept: it differs, how is not known)
            x["files"].append({"name": self.part_name(k, n, p), "status": "changed (as it ran: not kept)", "diff": []})
          elif a_ != b_:
            x["files"].append({"name": self.part_name(k, n, p), "status": "added" if a_ is None else "removed" if b_ is None else "changed",
                               "diff": udiff((a_ or "").splitlines(), (b_ or "").splitlines())})
      elif k == "sbatch":
        was = self.blob_get(then[k])
        x |= {"kind": "sbatch", "as": "recorded", "diff": udiff(json.loads(was) if was else ["(not kept)"], json.loads(texts[k]))}
      elif k == "build":
        x |= {"kind": "instance", "builds": self.instance_changes(s, {**a, "builds": None}, [(p["code"], p["instance"])])}
      else:  # (tasks, the profiler: then → now)
        was = self.blob_get(then[k])
        x["why"] += f": {json.loads(was) if was else '?'} → {json.loads(texts[k])}"
      out.append(x)
    if not out:  # (what it ran not kept part by part: its why only, e.g. one converted from a run of before)
      out = [{"why": w} for w in e.get("why") or []]
    return out

  @staticmethod
  def part_name(k, n, p) -> str:
    return f"the step script of {p['step']}" if k == "step" else "the setup" if k == "setup" else f"input file {n}"

  def attempt_changes_of(self, name, sel: dict) -> dict:
    """What changed since the outdated attempts chosen ran (those Accept as current… takes), those of the same change together,
    the most first: {groups: [{attempts: [{id, target, slug, rep}], items (attempt_changes, of the newest of them), of: its
    id}], other: how many attempts chosen are not outdated}."""
    s = self.points_study(name)
    rs, slots = self.chosen_slots(s, sel)
    ids = [aid for _, x in slots for aid in x["attempts"] if not sel.get("attempts") or aid in sel["attempts"]]
    rows = {a["id"]: a for a in self.q(f"SELECT * FROM attempts WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))} if ids else {}
    points = {(o["point"]["target"], o["point"]["key"]): o["point"] for o in rs["points"].values()}
    groups, other = {}, 0
    for aid in sorted(rows, reverse=True):
      a, e = rows[aid], rs["attempts"][aid]
      p = points.get((a["target"], e.get("key")))
      if e["current"] != "outdated" or p is None:
        other += 1
        continue
      items = self.attempt_changes(s, a, p, e)
      key = json.dumps([[i["why"], i.get("kind"), [f.get("diff") for f in i.get("files") or []], i.get("diff")] for i in items], sort_keys=True, default=str)
      g = groups.setdefault(key, {"attempts": [], "items": items, "of": aid})
      g["attempts"].append({"id": aid, "target": a["target"], "slug": a["slug"], "rep": a["rep"]})
    return {"groups": sorted(groups.values(), key=lambda g: -len(g["attempts"])), "other": other}
