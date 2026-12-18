"""A study's batches (each Try and each Run): what one was of in a line, its note, whether its runs count, deleting one;
how a machine's runs went, of both."""

from __future__ import annotations
import json
from collections import defaultdict
from typing import TYPE_CHECKING

from ..common import log
from ..events import runs_said
from ..hub import NotFound
from ..names import base_of, env_of
from ..params import value_text
from ..studies import FAILED, SUBMIT_FAILED, point_rows
from ..studies.values import point_values, row_points
from .helpers import UNDER_WAY, shown_run
from .states import key_values, run_order

if TYPE_CHECKING:
  from ..studies import Study

VALUES_SHOWN = 4  # (of a value with more of them in a batch: the first and the last, and how many)


def points_of(run) -> list[dict]:
  """The points of a run of the plan: its own, or each of those it has (values in one run)."""
  return run["point"].get("subs") or [run["point"]]


class Batches:
  """Yard: a study's batches, and how its machines' runs went."""

  def batch_list(self, s: Study, plan=None, rows=None, states=None) -> list[dict]:
    """The study's Tries and Runs that have runs, the newest first: [{id, kind (try, run), created, note, counts, runs:
    how many, counting: how many of them are set to count by themselves (do_count), of one that does not, what: of which values,
    where, and how its runs are now: P=2 · Beverin mi300 · 1 run ✓}]. plan, rows,
    states: its runs_of, rows of runs and run_states, worked out already."""
    plan = self.runs_of(s)[0] if plan is None else plan
    rows = self.q("SELECT * FROM runs WHERE study=?", (s.name,)) if rows is None else rows
    states = self.run_states(s, rows, plan) if states is None else states
    mine, titles = defaultdict(list), self.config().titles()
    for r in sorted(rows, key=run_order):
      mine[r["batch"]].append(r)
    keys = {x["key"] for run in plan for x in points_of(run)}
    targets = list(dict.fromkeys(run["target"] for run in plan))
    out = []
    for b in self.q("SELECT id, kind, created, note, counts FROM batches WHERE study=? ORDER BY COALESCE(created, 0) DESC, id DESC", (s.name,)):
      if rs := mine[b["id"]]:
        ts = sorted(dict.fromkeys(r["target"] for r in rs), key=lambda t: targets.index(t) if t in targets else len(targets))
        what = [self.batch_values(s, rs, states, keys, titles), self.batch_machines(ts, titles), self.batch_runs(rs, states)]
        mine_count = sum(any(not x["aside"] and not x["off"] for x in states[r["id"]]["points"].values()) for r in rs) if not b["counts"] else 0
        out.append({**b, "counts": bool(b["counts"]), "runs": len(rs), "counting": mine_count, "what": " · ".join(x for x in what if x)})
    return out

  @staticmethod
  def batch_values(s: Study, rows, states, keys: set, titles) -> str:
    """Which values runs (rows) have, of what varies: 'all values' (every point of the study: keys), else each name's:
    P=2 N=1…64 (7) Q=all. A value the study has no more is among them, as it ran."""
    axes, of, have = s.all_values(), defaultdict(list), set()
    for r in rows:
      e = states[r["id"]]
      if e["run"]:
        pts = points_of(e)
      else:
        old = {k: v for k, v in key_values(r["pkey"])[0].items() if k not in ("code", "variant", "run_group")}
        pts = [{"key": None, "values": {**{k: v for k, v in x["values"].items() if k in axes}, **old}, "old": old}
               for x in row_points(r) or [{"values": point_values(r)}]]
      for x in pts:
        have.add(x["key"])
        vals = {**x["values"], **(x.get("axes") or {})}
        for n in dict.fromkeys((*axes, *(x.get("old") or ()))):
          if n in vals and vals[n] not in of[n]:
            of[n].append(vals[n])
    if axes and have >= keys and None not in have:
      return "all values" if len(keys) > 1 else ""
    full = {n for n, vs in axes.items() if len(of[n]) == len(vs) and all(v in of[n] for v in vs)}
    names = [n for n in of if of[n] and not (n in full and len(axes[n]) == 1)]  # (one value for all: not said)

    def text(n):
      vs = of[n]
      if n in full:
        return f"{n}=all"
      if n in axes:
        vs = sorted(vs, key=lambda v: axes[n].index(v) if v in axes[n] else len(axes[n]))
      ts = [titles["codes"].get(v, v) if n == "code" else value_text(v) for v in vs]
      return f"{n}=" + (",".join(ts) if len(ts) <= VALUES_SHOWN else f"{ts[0]}…{ts[-1]} ({len(ts)})")
    n = len(have & keys)
    return " ".join(text(x) for x in names) + (f" ({n} of {len(keys)} points)" if n and names and full >= set(names) else "")

  @staticmethod
  def batch_machines(targets, titles) -> str:
    """Targets, a machine's name once, its environments after it: Beverin mi300 zen3, Daint."""
    by = {}
    for t in targets:
      by.setdefault(base_of(t), []).append(env_of(t))
    return ", ".join(" ".join([titles["machines"].get(m, m), *(e for e in es if e)]) for m, es in by.items())

  @staticmethod
  def batch_runs(rows, states) -> str:
    """How many runs, and how they are now: 1 run ✓; 4 runs ✓ (2 outdated), (outdated): all; 4 runs: 2 ✓, 1 failed, 1 running."""
    n, done = defaultdict(int), [r for r in rows if r["state"] == "completed"]
    for r in rows:
      n[r["state"]] += 1
    now = [(sum(states[r["id"]]["current"] == k for r in done), t) for k, t in
           (("outdated", "outdated"), ("not in the study", "no longer in the study"), ("files missing", "with files missing"))]
    now.append((sum(bool(states[r["id"]]["accepted"]) for r in done), "accepted"))
    more = ", ".join(t if k == len(done) else f"{k} {t}" for k, t in now if k)
    ok, total = "✓" + (f" ({more})" if more else ""), f"{len(rows)} run{'s' if len(rows) > 1 else ''}"
    if len(done) == len(rows):
      return f"{total} {ok}"
    if len(n) == 1:
      return f"{total} {rows[0]['state']}"
    order = ("completed", "running", "pending", "submitting", "waiting", *FAILED, SUBMIT_FAILED)
    return f"{total}: " + ", ".join(f"{n[k]} {ok if k == 'completed' else k}" for k in order if n[k])

  def study_batches(self, name) -> list[dict]:
    return self.batch_list(self.study(name))

  def batch_of(self, s: Study, bid) -> dict:
    b = self.q("SELECT * FROM batches WHERE id=? AND study=?", (int(bid), s.name))
    if not b:
      raise NotFound(f"{s.name}: no Try or Run #{bid}")
    return b[0]

  def set_batch(self, name, bid, note=None, counts=None) -> dict:
    """A batch's note ('': none), and whether its runs count (counts: no: none of them a repeat of the study, nor in its
    results; at once, the results anew); None: as it is. The batch."""
    s = self.study(name)
    self.batch_of(s, bid)
    if note is not None:
      self.x("UPDATE batches SET note=? WHERE id=?", (" ".join(str(note).split()) or None, int(bid)))
    if counts is not None and self.x("UPDATE batches SET counts=? WHERE id=? AND counts!=?", (int(bool(counts)), int(bid), int(bool(counts))))[1]:
      if counts:  # (its runs set to count by themselves say nothing then: a later Don't count of it is for all of them)
        self.x("UPDATE runs SET do_count=NULL WHERE batch=? AND do_count IS NOT NULL", (int(bid),))
      self.write_results(s)
      ids = [r["id"] for r in self.q("SELECT id FROM runs WHERE batch=?", (int(bid),))]
      self.event("count" if counts else "dont_count", "study", s.name, f"#{bid} {'counts again' if counts else 'does not count'} ({runs_said(len(ids))})",
                 {"batch": int(bid), "runs": ids}, of=self.runs_about(ids, s.code))
    self.changed()
    b = self.batch_of(s, bid)
    return {k: b[k] for k in ("id", "kind", "created", "note")} | {"counts": bool(b["counts"])}

  def batch_runs_kept(self, name, bid) -> dict:
    """The runs of a batch with what each takes, to delete them, and its machines not reached (runs_kept: {runs,
    machines}); none of them under way."""
    s = self.study(name)
    self.batch_of(s, bid)
    rows = self.q("SELECT id, state FROM runs WHERE study=? AND batch=?", (s.name, int(bid)))
    busy = sum(r["state"] in UNDER_WAY for r in rows)
    if busy:
      raise ValueError(f"{name}: #{bid} has {busy} run{'s' if busy > 1 else ''} under way: cancel {'them' if busy > 1 else 'it'} first")
    ids, kept = {r["id"] for r in rows}, self.runs_kept(name)
    runs = [r for r in kept["runs"] if r["id"] in ids]
    return {"runs": runs, "machines": [m for m in kept["machines"] if m["machine"] in {base_of(r["target"]) for r in runs}]}

  def machine_states(self, s: Study, plan, rows, states, never=()) -> dict:
    """How the study went on each of its targets, by the run of each of its points there its row shows (shown_run: the one
    that counts, else the newest; a cancelled one, or one sbatch refused, only where there is no other): {target: {state,
    text, run and batch: those of the run that says so (None: none)}}. state: failed, submission failed (sbatch refused
    one: nothing ran), no values (it ran as the study is now: one of them did), else ok (some completed as the study is
    now), else under way, else outdated (completed, the study changed since) or failed (then too, or cancelled), none
    (no run of its points). Of a point never run there (never: its (target, key)), a run that failed or sbatch refused
    says nothing: the machine will not take it."""
    at, points = defaultdict(list), defaultdict(set)
    for run in plan:
      points[run["target"]].add(run["point"]["key"])
    for r in sorted(rows, key=run_order):
      if (run := states[r["id"]]["run"]) and not ((r["target"], run["point"]["key"]) in never and r["state"] in (*FAILED, SUBMIT_FAILED)):
        at[(r["target"], run["point"]["key"])].append(r)
    # (cancelled, refused by sbatch: it says nothing of how the one before it went; it never counts)
    newest = {k: shown_run([r for r in rs if r["state"] not in ("cancelled", SUBMIT_FAILED)] or [r for r in rs if r["state"] != SUBMIT_FAILED] or rs,
                           lambda r: states[r["id"]]["counts"], lambda r: states[r["id"]]["warm"]) for k, rs in at.items()}
    kinds = {b["id"]: b["kind"].capitalize() for b in self.q("SELECT id, kind FROM batches WHERE study=?", (s.name,))}
    gone = {r["target"] for r in rows}
    out = {}
    for t, keys in points.items():
      by, asked = defaultdict(list), False
      for r in sorted((r for (rt, _), r in newest.items() if rt == t), key=run_order):
        e, why = states[r["id"]], None
        if r["state"] in UNDER_WAY or r["copying"]:
          k = "under way"
        elif r["state"] == SUBMIT_FAILED:
          k = SUBMIT_FAILED
        elif r["state"] in FAILED:
          k = "then" if e["why"] or r["state"] == "cancelled" else "failed"
        elif e["why"]:
          k = "then"
        else:
          asks, why = self.values_missing(s, self.row_now(r, e))
          asked, k = asked or asks, "no values" if why else "ok"
        by[k].append((r, e, why))
      k = next((k for k in ("failed", SUBMIT_FAILED, "no values", "ok", "under way", "then") if by[k]), None)
      if k is None:
        out[t] = {"state": "none", "text": "only runs no longer in the study" if t in gone else "never run", "run": None, "batch": None}
        continue
      r, e, why = by[k][-1]
      state = k if k != "then" else "failed" if r["state"] in FAILED else "outdated"
      n_acc = sum(bool(x["accepted"]) for _, x, _ in by["ok"])
      n = sum((x["state"] in FAILED) == (state == "failed") for x, _, _ in by[k])
      of = f"{n} of {len(keys)} points" if len(keys) > 1 else "its point"
      if state == "failed":
        text = (f"{of} failed, " if n > 1 else "") + f"{r['slug']}: {r['error'] or r['state']}" + (f"; the study changed since: {'; '.join(e['why'])}" if e["why"] else "")
      elif state == SUBMIT_FAILED:  # (nothing ran: to run)
        text = (f"{len(by[k])} of {len(keys)} points refused by sbatch, " if len(by[k]) > 1 else "sbatch refused ") + f"{r['slug']}: {r['error']}"
      else:
        text = {"ok": f"{of} completed as the study is now" + (f" ({n_acc} accepted as current)" if n_acc else "") + (", with values" if asked else ""),
                "no values": f"completed as the study is now, but {why}",
                "under way": f"{of} under way",
                "outdated": f"completed, but the study changed since: {'; '.join(e['why'])}"}[state]
      if k != "under way" and by["under way"]:
        text += f"; {len(by['under way'])} under way"
      out[t] = {"state": state, "text": text, "run": r["id"], "batch": r["batch"]}
      if state != "ok" and r["batch"] in kinds:
        out[t]["text"] += f" ({kinds[r['batch']]} #{r['batch']})"
    return out

  @staticmethod
  def values_missing(s: Study, r) -> tuple[bool, str | None]:
    """(whether the study takes values of a completed run (row_now), why it has none: None, it has those of one point)."""
    asked, problems = False, []
    for x in point_rows(r):
      code = point_values(x).get("code")
      if any(e.get("code") in (None, "", code) or code is None for e in s.extract):
        asked, mine = True, json.loads(x["problems"] or "[]")
        if json.loads(x["metrics"] or "{}") and not mine:
          return True, None
        problems += mine
    ps = list(dict.fromkeys(problems))
    return asked, (ps[0] + (f" (and {len(ps) - 1} more)" if len(ps) > 1 else "") if ps else "no values taken") if asked else None

  def delete_batch(self, name, bid) -> dict:
    """The runs of a batch deleted (runs_kept: by hand only, none under way), and it. {deleted, machines: [{machine,
    error}]}."""
    ids = [r["id"] for r in self.batch_runs_kept(name, bid)["runs"]]
    out = self.runs_kept(name, ids) if ids else {"deleted": 0, "machines": []}  # (its event: "deleted #12: 6 runs, …")
    if self.x("DELETE FROM batches WHERE id=? AND study=? AND id NOT IN (SELECT batch FROM runs WHERE batch IS NOT NULL)", (int(bid), name))[1] and not ids:
      self.event("delete", "study", name, f"deleted #{bid}: no runs", {"batch": int(bid)})
    log.info(f"study {name}: batch #{bid} deleted ({out['deleted']} runs)")
    return {k: out[k] for k in ("deleted", "machines")}
