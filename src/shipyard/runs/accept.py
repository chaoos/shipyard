"""Accept as current: a change that does not matter (a comment, an echo), accepted by hand for the outdated runs it made so.
They count then as the others; any further change makes them outdated again. Never decided here."""

from __future__ import annotations
import hashlib
import json
import time
from collections import defaultdict
from typing import TYPE_CHECKING

from ..common import log
from ..logs import fingerprint_diff, fingerprint_lines
from ..params import recipe_id, split_instance
from ..studies import split_multi
from .helpers import FP_PARTS, code_of
from .states import run_order, to_accept

if TYPE_CHECKING:
  from ..studies import Study

SEP = ":"  # (of a change: what changed, then of each build of the run how its environment did)
NO_BUILD = "?"  # (its build is not there now: not known)


def digest(x) -> str:
  return hashlib.sha1(json.dumps(x, sort_keys=True).encode()).hexdigest()[:16]


def said_lines(item) -> list:
  """What an item of outdated_detail says changed, without what differs from run to run around it: to tell whether
  two runs have the same change."""
  lines = lambda d: [x for x in d or [] if x[:1] in "+-"]  # noqa: E731
  if item["kind"] == "script":
    return [item["as"], [[f["name"], f["status"], lines(f["diff"])] for f in item.get("files") or []]]
  if item["kind"] in ("env", "sbatch"):
    return [item["as"], lines(item["diff"])]
  if item["kind"] == "build":
    return [[b["then"]["code"], b["diff"] if b["diff"] is not None else b["now"] and b["now"]["id"]] for b in item["builds"]]
  return [{k: v for k, v in item.items() if k != "why"}]


class Accepting:
  """Yard: changes accepted for runs (Accept as current)."""

  @staticmethod
  def accepted_at(accepted: dict | None, change: str | None) -> float | None:
    """When a change (run_change) was accepted, of those accepted for the run ({change: when}); None: it was not. While a
    build is not there (cleaned), its environment is not known to be another than the one accepted."""
    if not accepted or not change:
      return None
    if change in accepted or NO_BUILD not in change:
      return accepted.get(change)
    like = lambda x: len(x) == len(now) and all(b in (NO_BUILD, a) for a, b in zip(x, now))  # noqa: E731
    base, _, envs = change.partition(SEP)
    now = envs.split(",")
    return max((at for k, at in accepted.items() if k.partition(SEP)[0] == base and like(k.partition(SEP)[2].split(","))), default=None)

  def run_change(self, s: Study, row, inst, point=None) -> str | None:
    """What differs of a run from how it would run now (inst, point: as run_outdated), as one text: the parts of its
    fingerprint as they would be now, what another instance has that its own has not, the pins set anew; then how each of
    its builds' environments is now (empty: as the run had it; NO_BUILD). Not the ids of its builds: the same built again
    is the same change. None: not known (it cannot be worked out now)."""
    run_env, pairs = json.loads(row["run_env"] or "{}"), split_multi(inst) or [(code_of(row) or (s.base or s).code, inst)]
    now = self.would_run(s, row, inst, point)[0] if inst else None
    if not now:
      return None
    parts = self.parts_changed(run_env, now) if run_env.get("fp") else list(FP_PARTS)
    what, ran = {p: now[p] for p in parts}, dict(split_multi(row["variant"]) or [(pairs[0][0], row["variant"])])
    if row["variant"] != inst:  # (by place, not by name: a code or variant renamed is the same)
      of = lambda i: dict(zip(("variant", "commit", "recipe"), (*split_instance(i)[::2], recipe_id(i)))) if i else {}  # noqa: E731
      what["builds"] = [{k: v for k, v in of(i).items() if of(ran.get(c)).get(k, "") != v} for c, i in pairs]
    if pins := self.pinned_anew(s, row, pairs):
      what["pins"] = [want for _, _, want in pins]
    ids = self.builds_ran(row)
    old = {b["code"]: b for b in self.q(f"SELECT id, code, fingerprint FROM builds WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}

    def env(c, i):
      a, b = old.get(c), self.built(c, row["target"], i)
      if not b:
        return NO_BUILD
      if a and (a["id"] == b["id"] or a["fingerprint"] and b["fingerprint"] and not fingerprint_diff(a["fingerprint"], b["fingerprint"])):
        return ""
      return digest(sorted(set(fingerprint_lines(b["fingerprint"])))) if b["fingerprint"] else f"#{b['id']}"
    return digest(what) + SEP + ",".join(env(c, i) for c, i in pairs)

  def run_then(self, row) -> str:
    """What a run ran, as one hash (kept with a change accepted)."""
    ids = self.builds_ran(row)
    builds = self.q(f"SELECT code, sha, fingerprint FROM builds WHERE id IN ({','.join('?' * len(ids))}) ORDER BY code", ids) if ids else []
    return digest([json.loads(row["run_env"] or "{}").get("fp"), row["variant"],
                   [[b["code"], b["sha"], sorted(set(fingerprint_lines(b["fingerprint"] or "")))] for b in builds]])

  def accepted_changes(self, name) -> dict[int, dict]:
    """The changes accepted for the study's runs: {run: {change: when}}."""
    out = defaultdict(dict)
    for a in self.q("SELECT run, fp_now, at FROM accepted WHERE run IN (SELECT id FROM runs WHERE study=?)", (name,)):
      out[a["run"]][a["fp_now"]] = a["at"]
    return dict(out)

  def accept_rows(self, s: Study, runs=None, batch=None) -> list:
    """The runs (ids; those of batch; None: all) of the study, in their order."""
    if batch is not None:
      self.batch_of(s, batch)
    rows = self.q("SELECT * FROM runs WHERE study=?", (s.name,))
    if runs is not None:
      want = {int(x) for x in runs}
      if bad := want - {r["id"] for r in rows}:
        raise ValueError(f"{s.name}: no run {', '.join(map(str, sorted(bad)))}")
      rows = [r for r in rows if r["id"] in want]
    return sorted((r for r in rows if batch is None or r["batch"] == int(batch)), key=run_order)

  def changes_of(self, name, runs=None, batch=None, accepted=False) -> dict:
    """What changed since the outdated ones of these runs ran (accept_rows, to_accept; accepted: those whose change was accepted),
    the runs of the same change together, the most first: {groups: [{runs: [{id, target, slug, rep, state, batch,
    change: to accept it (None: it cannot be)}], items: what changed (outdated_detail's), of the newest of them, of: its
    id, sure: the others are known to have the same (their files were kept)}], other: how many runs are neither, short: of
    them those that lack a value put in one run since (run_states), failed: the outdated ones that did not complete}."""
    s = self.study(name)
    rows, states, groups, n = self.accept_rows(s, runs, batch), self.run_states(s), {}, 0
    for r in reversed(rows):
      e = states[r["id"]]
      if not (e["accepted"] if accepted else to_accept(r, e)):
        n += 1
        continue
      items = []
      self.run_outdated(s, r, e["instance"], e["point"], detail=items, ask=False)
      key = json.dumps([[i["kind"], said_lines(i)] for i in items], sort_keys=True)
      g = groups.setdefault(key, {"runs": [], "items": items, "row": r})
      g["runs"].append({"id": r["id"], "target": r["target"], "slug": r["slug"], "rep": e["rep"], "state": r["state"], "batch": r["batch"],
                        "change": self.run_change(s, r, e["instance"], e["point"])})
    short = sum(bool(states[r["id"]]["short"]) for r in rows)
    out = []
    for g in sorted(groups.values(), key=lambda g: -len(g["runs"])):
      r, sure = g.pop("row"), all(i["as"] == "recorded" for i in g["items"] if i["kind"] == "script")
      if not sure:  # (its files not kept here: as written there, of one of them)
        g["items"] = []
        self.run_outdated(s, r, states[r["id"]]["instance"], states[r["id"]]["point"], detail=g["items"])
      out.append({**g, "of": r["id"], "sure": sure or len(g["runs"]) == 1})
    return {"groups": out, "other": n, "short": short,
            "failed": sum(e["current"] == "outdated" and not e["short"] and not to_accept(r, e) for r in rows for e in [states[r["id"]]])}

  def accept(self, name, runs=None, batch=None, undo=False, changes=None) -> dict:
    """The change since they ran accepted for the outdated ones of these runs (accept_rows), or (undo) not any more: at
    once, the results anew. changes: {id: the change as it was shown (changes_of)}: one that changed further since stays
    outdated. {runs: [ids], count: how many of them count now, changed: [ids] changed since shown, unknown: [ids] whose
    change is not known (their job script does not work out now)}."""
    if runs is None and batch is None and changes is None:
      raise ValueError("which runs?")
    s = self.study(name)
    rows = self.accept_rows(s, changes if runs is None and changes is not None else runs, batch)
    seen = {int(k): v for k, v in (changes or {}).items()} if changes is not None else None
    out = {"runs": [], "count": 0, "changed": [], "unknown": []}
    with self.lock:
      states = self.run_states(s)
      for r in rows:
        e = states[r["id"]]
        if undo:
          if e["accepted"]:
            self.x("DELETE FROM accepted WHERE run=? AND at=?", (r["id"], e["accepted"]["at"]))
            out["runs"].append(r["id"])
          continue
        if not to_accept(r, e):
          continue
        change = self.run_change(s, r, e["instance"], e["point"])
        if not change:
          out["unknown"].append(r["id"])
        elif seen is not None and seen.get(r["id"]) != change:
          out["changed"].append(r["id"])
        else:  # (a build not there now: its environment, once it is, the one the run had, or it is a further change)
          self.x("INSERT OR REPLACE INTO accepted (run, fp_then, fp_now, at) VALUES (?, ?, ?, ?)",
                 (r["id"], self.run_then(r), change.replace(NO_BUILD, ""), time.time()))
          out["runs"].append(r["id"])
    if out["runs"]:
      log.info(f"study {s.name}: the change since {len(out['runs'])} run(s) ran {'no longer ' if undo else ''}accepted: {', '.join(map(str, out['runs']))}")
      states = self.run_states(s)
      out["count"] = sum(states[i]["counts"] for i in out["runs"])
      self.write_results(s)
      self.changed()
      ids = out["runs"]
      self.event("unaccept" if undo else "accept", "study", s.name,
                 f"{'no longer ' if undo else ''}accepted as current: " + (f"run {ids[0]}" if len(ids) == 1 else f"{len(ids)} runs"),
                 {"runs": out["runs"], **({"batch": int(batch)} if batch is not None else {})}, {"count": out["count"]} if not undo else None,
                 of=self.runs_about(out["runs"], s.code))
    return out
