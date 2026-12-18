"""The event log (../docs/activity.md): what happened, a line each, never deleted by shipyard: an action of the user's
(who you), an outcome of shipyard's (who shipyard), a change noticed from outside (who outside). Every version of a
machine, code or study writes one (history.py history_record). One event per action: what an action calls of other
actions is quiet (quiet). events has the line as it was (its subject's title not in front: the page and the CLI put
the one of now there), refs what never changes its name (batch, builds, runs, version); event_of the studies,
machines and codes an event is about, a row each: a rename is one UPDATE there."""

from __future__ import annotations
import contextlib
import json
import threading
import time

from .common import log
from .names import base_of
from .studies import split_multi

# the versions' kinds (history.py) as the log's
KIND_OF = {"studies": "study", "machines": "machine", "codes": "code"}
KINDS = ("study", "machine", "code")
# what changes the settings (the History's Changes); else an action (who you) or an outcome
CHANGES = ("save", "changed_outside", "removed_outside", "removed", "found", "rename")
GROUPS = ("change", "action", "outcome")
REFS_RUNS = 200  # (an event's refs.runs at most; more: only their number, in detail)
BUILD_ENDED = ("done", "failed", "cancelled", "lost", "skipped")


def size_said(kb) -> str:
  """12 kB, 340 MB, 1.2 GB."""
  kb = kb or 0
  return f"{kb / 1048576:.1f} GB" if kb >= 1048576 * 0.95 else f"{kb / 1024:.0f} MB" if kb >= 1024 * 0.95 else f"{kb} kB"


def runs_said(n) -> str:
  return f"{n} run{'s' if n != 1 else ''}"


def listed(names, most=3) -> str:
  """'a, b, c, +2 more'."""
  names = list(dict.fromkeys(names))
  return ", ".join(names[:most]) + (f", +{len(names) - most} more" if len(names) > most else "")


def batches_said(bids) -> str:
  """'#82', '#82, #83' (none: '')."""
  return ", ".join(f"#{b}" for b in sorted({b for b in bids if b is not None}))


def group_of(what, who) -> str:
  return "change" if what in CHANGES else "action" if who == "you" else "outcome"


def batch_said(n, states: list[str]) -> str:
  """'#82 done: 10 ✓, 2 failed' of a batch's runs' states (submission failed and cancelled apart)."""
  ok = sum(s == "completed" for s in states)
  refused = sum(s == "submission failed" for s in states)
  cancelled = sum(s == "cancelled" for s in states)
  failed = len(states) - ok - refused - cancelled
  parts = [f"{ok} ✓"] if ok or not states else []
  parts += [f"{k} {w}" for k, w in ((failed, "failed"), (refused, "submission failed"), (cancelled, "cancelled")) if k]
  return f"#{n} done: " + ", ".join(parts)


def version_said(origin, note, n, changes: list[str]) -> str:
  """The line of a version: 'saved v14: job.sh: +2 −0 lines, …', 'created', 'restored version 3', 'copied from 2 (v14)'."""
  listed = ", ".join(changes[:3]) + (f", +{len(changes) - 3} more" if len(changes) > 3 else "")
  if origin == "deleted":
    return "removed outside shipyard" if note == "outside shipyard" else "removed"
  if origin == "found":
    return "found again" if note == "again" else "found"
  if origin == "created":
    return "created"
  if origin in ("restore", "copied") and note:
    return note.split("; ")[0]
  if origin == "outside":
    return f"changed outside shipyard, v{n}" + (f": {listed}" if listed else "")
  return f"saved v{n}" + (f": {listed}" if listed else "")


def version_who(origin, note) -> tuple[str, str]:
  """(who, what) of a version by its origin."""
  if origin == "outside":
    return "outside", "changed_outside"
  if origin == "found":
    return "outside", "found"
  if origin == "deleted":
    return ("outside", "removed_outside") if note == "outside shipyard" else ("you", "removed")
  return "you", "save"


class Events:
  """Yard: the event log."""

  def events_init(self):
    """(After COLUMNS: the index names a column of it.) The past, once: the first shipyard with the log writes one event
    per version and one per batch that ended, in one transaction with events_began (cut short: again at the next start;
    two at once: one of them)."""
    self.db.execute("CREATE INDEX IF NOT EXISTS builds_unnoted ON builds (id) WHERE noted IS NULL")
    self.db.commit()
    if self.setting("events_began") is not None:
      return
    with self.lock:
      try:
        now = time.time()
        if self.db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('events_began', ?)", (repr(now),)).rowcount != 1:
          self.db.commit()
          return
        self.events_past(now)
        self.db.commit()
      except Exception as e:  # (never in the way of opening the database: again at the next start)
        self.db.rollback()
        log.warning(f"events: the past not written: {e}")
    self.rows_anew()

  def events_past(self, now):
    """The versions and the batches that ended before the log began, in the order of their time (short: their texts as
    the History has them); what ended is noted (batches.ended, builds.noted): no news of it."""
    from .runs.helpers import UNDER_WAY  # (runs/ says its actions here: not at the top)
    db, out = self.db, []
    for v in db.execute("SELECT id, kind, name, n, at, origin, note FROM versions"):
      who, what = version_who(v["origin"], v["note"])
      how = {"found": "as found", "outside": "changed outside shipyard"}.get(v["origin"], v["origin"])
      out.append((v["at"] or 0, who, what, KIND_OF.get(v["kind"], v["kind"]), v["name"],
                  "removed" if v["origin"] == "deleted" else f"v{v['n']} ({how})", {"version": v["id"]}, ()))
    q = ",".join("?" * len(UNDER_WAY))
    ended = [b for b in db.execute(f"""SELECT b.id, b.study, b.created, MAX(coalesce(r.finished, r.submitted, r.queued)) AS at,
                                        group_concat(r.state, char(10)) AS states FROM batches b JOIN runs r ON r.batch=b.id
                                        GROUP BY b.id HAVING SUM(r.state IN ({q})) = 0""", UNDER_WAY)]
    for b in ended:
      states = (b["states"] or "").split("\n")
      if all(s == "cancelled" for s in states):  # (all cancelled: Cancel says it)
        continue
      of = [("machine", base_of(r[0])) for r in db.execute("SELECT DISTINCT target FROM runs WHERE batch=?", (b["id"],))]
      of += [("code", r[0]) for r in db.execute(
        "SELECT DISTINCT bu.code FROM runs r JOIN builds bu ON bu.id=r.build WHERE r.batch=?", (b["id"],))]
      out.append((b["at"] or b["created"] or 0, "shipyard", "batch_done", "study", b["study"], batch_said(b["id"], states),
                  {"batch": b["id"]}, of))
    for at, who, what, kind, subject, summary, refs, of in sorted(out, key=lambda e: e[0]):
      self.event_row(at, who, what, kind, subject, summary, refs, {"backfilled": True}, False, of, None)
    if ended:
      db.execute(f"UPDATE batches SET ended=? WHERE ended IS NULL AND id IN ({','.join('?' * len(ended))})", (now, *(b["id"] for b in ended)))
    db.execute(f"UPDATE builds SET noted=? WHERE noted IS NULL AND state IN ({','.join('?' * len(BUILD_ENDED))})", (now, *BUILD_ENDED))
    newest = db.execute("SELECT MAX(id) FROM events").fetchone()[0] or 0
    db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('events_seen', ?)", (str(newest),))

  def event_row(self, at, who, what, kind, subject, summary, refs, detail, attention, of, once) -> int | None:
    """(In a transaction of the caller's.) The event's id; None: one of that once is there."""
    cur = self.db.execute(
      "INSERT OR IGNORE INTO events (at, who, what, kind, subject, summary, detail, refs, attention, once) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
      (at, who, what, kind, subject, summary, json.dumps(detail) if detail else None, json.dumps(refs) if refs else None,
       1 if attention else 0, once))
    if cur.rowcount != 1:
      return None
    eid = cur.lastrowid
    about = {(kind, subject)} if kind in KINDS and subject else set()
    about |= {(k, base_of(n) if k == "machine" else n) for k, n in of if k in KINDS and n}
    self.db.executemany("INSERT OR IGNORE INTO event_of (kind, name, event) VALUES (?, ?, ?)", [(k, n, eid) for k, n in about])
    return eid

  def ev_local(self) -> threading.local:
    return self.__dict__.setdefault("_events_local", threading.local())

  @contextlib.contextmanager
  def quiet(self):
    """What an action calls of other actions writes no event of its own (one event per action); a version writes its
    own all the same."""
    t = self.ev_local()
    t.depth = getattr(t, "depth", 0) + 1
    try:
      yield
    finally:
      t.depth -= 1

  @contextlib.contextmanager
  def event_as(self, what, who="you", summary=None, detail=None):
    """The versions written in it say this what and who (shipyard renamed: the file found renamed is the rename), and
    summary and detail if given (a study removed: what went with it); yields a list that gets the ids of their events."""
    t = self.ev_local()
    was, t.as_ = getattr(t, "as_", None), (what, who, [], summary, detail)
    try:
      yield t.as_[2]
    finally:
      t.as_ = was

  def event(self, what, kind, subject, summary, refs=None, detail=None, who="you", attention=False, of=(), once=None,
            at=None, loud=False) -> int | None:
    """An event (after the action's own commit: it commits): its id; None: quiet, one of that once is there, or it
    failed (logged: the log never stands in the way of what it logs). kind, subject: the study, machine or code it is
    about (its id); of: further (kind, id) it is about; refs: {batch, builds, runs, version}."""
    if getattr(self.ev_local(), "depth", 0) and not loud:
      return None
    refs = dict(refs or {})
    if len(refs.get("runs") or ()) > REFS_RUNS:
      detail = {**(detail or {}), "runs": len(refs.pop("runs"))}
    try:
      with self.lock:
        try:
          eid = self.event_row(time.time() if at is None else at, who, what, kind, str(subject) if subject is not None else None,
                               summary, refs, detail, attention, of, once)
          self.db.commit()
        except BaseException:
          self.db.rollback()
          raise
    except Exception as e:
      log.warning(f"events: {what} of {kind} {subject} not written: {e}")
      return None
    self.rows_anew()
    if eid is not None:
      self.changed()
    return eid

  def runs_about(self, ids, code=None) -> list[tuple]:
    """The machines and codes runs (ids) are on, as event's of: [(kind, id)]; code: of those whose point names none (a
    study of one code). Never raises (none then)."""
    from .runs.helpers import code_of
    try:
      out = {}
      for r in self.q("SELECT target, variant, point FROM runs WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(list(ids)),)):
        out[("machine", base_of(r["target"]))] = 1
        for c in [c for c, _ in split_multi(r["variant"]) or []] or [code_of(r) or code]:
          if c:
            out[("code", c)] = 1
      return list(out)
    except Exception as e:
      log.warning(f"events: {e}")
      return []

  def code_of_study(self, name) -> str | None:
    """A study's code (of several: the first), for runs_about; None: it does not read."""
    try:
      return self.study(name).code
    except Exception:
      return None

  def version_now(self, name) -> str | None:
    """A study's version as it is now, as an action names it: 'v14 added Q', 'v14' (None: not known)."""
    try:
      vid = self.history_current_id("studies", name)  # (as it is now: one changed outside shipyard kept first)
      v = vid and self.one("SELECT id, n FROM versions WHERE id=?", (vid,))
      if not v:
        return None
      named = self.q("SELECT name FROM version_names WHERE study=? AND version=?", (name, v["id"]))
      return f"v{v['n']}" + (f" {named[0]['name']}" if named else "")
    except Exception as e:
      log.warning(f"events: {e}")
      return None

  def version_event(self, kind, name, vid, n, origin, note, last: dict | None, files: dict) -> int | None:
    """The event of a version just written (history_record; last: the version before it): never raises into the save."""
    from .history import changes
    try:
      before = self.history_files(last) if last and last["origin"] != "deleted" else None
      shown = name.split("~")[0]
      renamed = f"{last['as_name']} → {shown}" if before is not None and last["as_name"] and last["as_name"] != shown else None
      who, what = version_who(origin, note)
      as_ = getattr(self.ev_local(), "as_", None)
      if as_:
        what, who = as_[0], as_[1]
      ch = changes(kind, before, files, renamed) if before is not None and origin != "deleted" else []
      eid = self.event(what, KIND_OF.get(kind, kind), name, as_ and as_[3] or version_said(origin, note, n, ch), {"version": vid},
                       {"n": n, "origin": origin, **({"changes": ch} if ch else {}), **(as_ and as_[4] or {})}, who=who, loud=True)
      if as_ and eid is not None:
        as_[2].append(eid)
      return eid
    except Exception as e:
      log.warning(f"events: version {n} of {kind} {name}: {e}")
      return None

  def events_rename(self, kind, old, new):
    """A machine's, code's or study's events go to its new name (a rename, a history kept apart: NAME~ID)."""
    kind = KIND_OF.get(kind, kind)
    if old == new:
      return
    try:
      with self.lock:
        try:
          self.db.execute("UPDATE OR IGNORE event_of SET name=? WHERE kind=? AND name=?", (new, kind, old))
          self.db.execute("DELETE FROM event_of WHERE kind=? AND name=?", (kind, old))  # (an event of both: had new already)
          self.db.execute("UPDATE events SET subject=? WHERE kind=? AND subject=?", (new, kind, old))
          self.db.commit()
        except BaseException:
          self.db.rollback()
          raise
    except Exception as e:
      log.warning(f"events: {kind} {old} → {new} not followed: {e}")
    self.rows_anew()

  def events_unversioned(self, ids):
    """The events of versions taken back (shipyard renamed: the scan's removed and found of what was renamed)."""
    if not ids:
      return
    try:
      with self.lock:
        try:
          gone = [r[0] for r in self.db.execute(
            f"SELECT id FROM events WHERE json_extract(refs, '$.version') IN ({','.join('?' * len(ids))})", tuple(ids))]
          for eid in gone:
            self.db.execute("DELETE FROM event_of WHERE event=?", (eid,))
            self.db.execute("DELETE FROM events WHERE id=?", (eid,))
          self.db.commit()
        except BaseException:
          self.db.rollback()
          raise
    except Exception as e:
      log.warning(f"events: {e}")
    self.rows_anew()

  def events_gone(self, events):
    """Each event's gone: {batch: true, builds: [ids], runs: [ids]} of what its refs name and is deleted since (a link
    to it goes to its study then); one query each."""
    want = {k: {i for e in events for i in ([e["refs"].get(k)] if k == "batch" else e["refs"].get(k) or ()) if i is not None}
            for k in ("batch", "builds", "runs")}
    there = {k: {r["id"] for r in self.q(f"SELECT id FROM {t} WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(want[k])),))}
             if want[k] else set() for k, t in (("batch", "batches"), ("builds", "builds"), ("runs", "runs"))}
    for e in events:
      r, g = e["refs"], {}
      if r.get("batch") is not None and r["batch"] not in there["batch"]:
        g["batch"] = True
      for k in ("builds", "runs"):
        if gone := [i for i in r.get(k) or () if i not in there[k]]:
          g[k] = gone
      e["gone"] = g

  def events_of(self, since=None, before=None, kind=None, subject=None, who=None, group=None, limit=100) -> dict:
    """{events: [{id, at, who, what, group, kind, subject, summary, detail, refs, attention, of: {study: [ids], machine,
    code}, gone (events_gone)}] newest first, more (older ones there), newest (the log's newest id), left_off (events_seen: what was seen
    up to)}. since, before: an id, or a time (a number over 10^9); kind (study, machine, code) and subject: of it;
    who, group (change, action, outcome): one, or several (a list, or separated by commas)."""
    where, args = [], []
    for v, op in ((since, ">"), (before, "<")):
      if v not in (None, ""):
        v = float(v)
        where.append(f"e.at {op} ?" if v > 1e9 else f"e.id {op} ?")
        args.append(v)
    if kind:
      kind = KIND_OF.get(kind, kind)
      if subject not in (None, ""):
        where.append("e.id IN (SELECT event FROM event_of WHERE kind=? AND name=?)")
        args += [kind, str(subject)]
      else:
        where.append("e.id IN (SELECT event FROM event_of WHERE kind=?)")
        args.append(kind)
    some = lambda v: [x.strip() for x in (v.split(",") if isinstance(v, str) else v) if x and x.strip()]  # noqa: E731
    if who:
      ws = some(who)
      where.append(f"e.who IN ({','.join('?' * len(ws))})")
      args += ws
    if group:
      gs, ch, ors = some(group), ",".join("?" * len(CHANGES)), []
      for g in gs:
        if g not in GROUPS:
          raise ValueError(f"group: {g!r}: change, action or outcome")
        ors.append(f"e.what IN ({ch})" if g == "change" else f"(e.what NOT IN ({ch}) AND e.who {'=' if g == 'action' else '!='} 'you')")
        args += [*CHANGES]
      where.append("(" + " OR ".join(ors) + ")")
    limit = max(1, min(int(limit or 100), 1000))
    rows = self.q(f"SELECT e.* FROM events e{' WHERE ' + ' AND '.join(where) if where else ''} ORDER BY e.id DESC LIMIT ?", (*args, limit + 1))
    more, rows = len(rows) > limit, rows[:limit]
    of: dict = {}
    if rows:
      for r in self.q(f"SELECT * FROM event_of WHERE event IN ({','.join('?' * len(rows))}) ORDER BY name", tuple(r["id"] for r in rows)):
        of.setdefault(r["event"], {}).setdefault(r["kind"], []).append(r["name"])
    events = [{"id": r["id"], "at": r["at"], "who": r["who"], "what": r["what"], "group": group_of(r["what"], r["who"]),
               "kind": r["kind"], "subject": r["subject"], "summary": r["summary"], "detail": json.loads(r["detail"] or "null"),
               "refs": json.loads(r["refs"] or "{}"), "attention": bool(r["attention"]), "of": of.get(r["id"], {})} for r in rows]
    self.events_gone(events)
    newest = self.q("SELECT MAX(id) AS n FROM events")[0]["n"] or 0
    return {"events": events, "more": more, "newest": newest, "left_off": int(self.setting("events_seen") or 0)}
