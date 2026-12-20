"""The event log (../docs/activity.md): what happened, a line each, never deleted by shipyard: an action of the user's
(who you), an outcome of shipyard's (who shipyard), a change noticed from outside (who outside). Every version of a
machine, code or study writes one (history.py history_record). One event per action: what an action calls of other
actions is quiet (quiet). events has the line as it was (its subject's title not in front: the page and the CLI put
the one of now there), refs what never changes its name (batch, builds, runs, version); event_of the studies,
machines and codes an event is about, a row each: a rename is one UPDATE there."""

from __future__ import annotations
import contextlib
import hashlib
import json
import re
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


def runs_said(n, kind=None) -> str:
  """'1 run', '3 runs'; of a Collect (kind collect): '3 attempts'."""
  w = "attempt" if kind == "collect" else "run"
  return f"{n} {w}{'s' if n != 1 else ''}"


def listed(names, most=3) -> str:
  """'a, b, c, +2 more'."""
  names = list(dict.fromkeys(names))
  return ", ".join(names[:most]) + (f", +{len(names) - most} more" if len(names) > most else "")


def batches_said(bids) -> str:
  """'#82', '#82, #83' (none: '')."""
  return ", ".join(f"#{b}" for b in sorted({b for b in bids if b is not None}))


def group_of(what, who) -> str:
  return "change" if what in CHANGES else "action" if who == "you" else "outcome"


def took_said(s) -> str:
  """40 s, 12 min, 3 h 12 min, 2 d 3 h."""
  s = max(0, int(s or 0))
  if s < 60:
    return f"{s} s"
  if s < 3600:
    return f"{s // 60} min"
  if s < 86400:
    return f"{s // 3600} h" + (f" {s % 3600 // 60} min" if s % 3600 // 60 else "")
  return f"{s // 86400} d" + (f" {s % 86400 // 3600} h" if s % 86400 // 3600 else "")


def exit_said(code) -> str | None:
  """A run's exit code as its history says it: 'exit 15', 'exit 0:9'; None: none, or 0."""
  code = str(code or "").strip()
  if code in ("", "0", "0:0"):
    return None
  return f"exit {code[:-2] if code.endswith(':0') else code}"


def failed_why(state, code, error) -> str | None:
  """What a run that failed says of it, short: its state (timeout, oom, …), its exit, 'build 245 failed', or its error's head."""
  if state != "failed":
    return state
  if said := exit_said(code):
    return said
  error = str(error or "").strip()
  if m := re.match(r"build (\d+) of .* failed", error):
    return f"build {m[1]} failed"
  return "not submitted" if error.startswith("submit: ") else error.split(": ")[0][:60] or None


def batch_said(n, states: list[str], why=(), took=None, hours=None, ended=None) -> str:
  """'#82 done: 10 ✓, 2 failed (exit 15), 3 h 12 min, 41 node-hours' of a batch's runs' states (cancelled apart; one
  sbatch refused with the failed: 'submission failed' its why); why: what the failed ones say, took: s from its first
  submit to its last end, hours: its node-hours, ended: when that was, said if long before it was noticed ('03:12')."""
  ok = sum(s == "completed" for s in states)
  cancelled = sum(s == "cancelled" for s in states)
  not_run = sum(s == "not run" for s in states)  # (a Collect's: its warm-up failed, its job ended before it)
  failed = len(states) - ok - cancelled - not_run
  parts = [f"{ok} ✓"] if ok or not states else []
  parts += [f"{k} {w}" + (f" ({listed(why)})" if w == "failed" and why else "") for k, w in ((failed, "failed"), (not_run, "not run"), (cancelled, "cancelled")) if k]
  parts += [took_said(took)] if took else []
  parts += [f"{hours:.0f} node-hours" if hours >= 9.5 else f"{hours:.1f} node-hours"] if hours and hours >= 0.05 else []
  return f"#{n} done: " + ", ".join(parts) + (f" (ended {ended})" if ended else "")


def clock_said(t, now=None) -> str:
  """'03:12' of today, else '2026-12-16 03:12'."""
  lt, ln = time.localtime(t), time.localtime(time.time() if now is None else now)
  return time.strftime("%H:%M" if lt[:3] == ln[:3] else "%Y-%m-%d %H:%M", lt)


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
  if origin == "convert":
    return f"converted to data points, v{n}" + (f": {listed}" if listed else "")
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


def rows_about(rows, code=None) -> list[tuple]:
  """The machines and codes runs (rows: target, variant, point) are on: [(kind, id)] (runs_about)."""
  from .runs.helpers import code_of  # (runs/ says its actions here: not at the top)
  out = {}
  for r in rows:
    out[("machine", base_of(r["target"]))] = 1
    for c in [c for c, _ in split_multi(r["variant"]) or []] or [code_of(r) or code]:
      if c:
        out[("code", c)] = 1
  return list(out)


class Events:
  """Yard: the event log."""

  def events_init(self):
    """(After COLUMNS: the index names a column of it.) The past, once: the first shipyard with the log writes one event
    per version and one per batch that ended, in one transaction with events_began (cut short: again at the next start;
    two at once: one of them)."""
    self.db.execute("CREATE INDEX IF NOT EXISTS builds_unnoted ON builds (id) WHERE noted IS NULL")
    self.db.execute("CREATE INDEX IF NOT EXISTS runs_batch ON runs (batch)")  # (the sweep: the runs of the batches not ended)
    self.db.execute("CREATE INDEX IF NOT EXISTS event_of_event ON event_of (event)")  # (what is unread: from the newest events)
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
                                        group_concat(r.state, char(10)) AS states FROM batches b JOIN batch_items r ON r.batch=b.id
                                        GROUP BY b.id HAVING SUM(r.state IN ({q})) = 0""", UNDER_WAY)]
    for b in ended:
      states = (b["states"] or "").split("\n")
      if all(s == "cancelled" for s in states):  # (all cancelled: Cancel says it)
        continue
      of = [("machine", base_of(r[0])) for r in db.execute("SELECT DISTINCT target FROM batch_items WHERE batch=?", (b["id"],))]
      of += [("code", r[0]) for r in db.execute(
        "SELECT DISTINCT bu.code FROM batch_items r JOIN builds bu ON bu.id=r.build WHERE r.batch=?", (b["id"],))]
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
    try:
      return rows_about(self.q("SELECT target, variant, point FROM batch_items WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(list(ids)),)), code)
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
          self.db.execute("UPDATE OR IGNORE event_seen SET key=? WHERE key=?", (f"{kind}:{new}", f"{kind}:{old}"))
          self.db.execute("DELETE FROM event_seen WHERE key=?", (f"{kind}:{old}",))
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
    up to); of one (kind and subject): mark (its own: seen up to), seen_at (when it, or all, were last seen)}. since, before: an id, or a time (a number over 10^9); kind (study, machine, code) and subject: of it;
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
    out = {"events": events, "more": more, "newest": newest, "left_off": int(self.setting("events_seen") or 0)}
    if kind in KINDS and subject not in (None, ""):  # (of one: its own mark too, and when it or all were last seen)
      m = self.q("SELECT at, event FROM event_seen WHERE key=?", (f"{kind}:{base_of(str(subject)) if kind == 'machine' else subject}",))
      out["mark"] = int(m[0]["event"] or 0) if m else 0
      out["seen_at"] = max((m[0]["at"] or 0) if m else 0, float(self.setting("events_seen_at") or 0)) or None
    return out

  # what is unread: the log's events over where you left off (events_seen: Mark all as seen) and over the mark of the
  # study, machine or code they are about (event_seen kind:name: its Runs view or its editor shown), not yours
  def unread(self) -> dict:
    """{study: {name: n}, machine: {…}, code: {…}}: one query, kept until the log's newest or a mark changes."""
    sig = tuple(self.one("SELECT (SELECT MAX(id) FROM events) AS n, (SELECT value FROM settings WHERE key='events_seen') AS s, "
                         "(SELECT MAX(at) FROM event_seen) AS m, (SELECT COUNT(*) FROM event_seen) AS k").values())
    kept = self.__dict__.get("_unread")
    if kept and kept[0] == sig:
      return kept[1]
    out: dict = {k: {} for k in KINDS}
    for r in self.q("""SELECT o.kind, o.name, COUNT(*) AS n FROM events e JOIN event_of o ON o.event=e.id
                       LEFT JOIN event_seen s ON s.key=o.kind || ':' || o.name
                       WHERE e.id > ? AND e.who != 'you' AND e.id > coalesce(s.event, 0) GROUP BY o.kind, o.name""", (int(sig[1] or 0),)):
      out.setdefault(r["kind"], {})[r["name"]] = r["n"]
    self._unread = (sig, out)
    return out

  def events_mark(self, upto=None, kind=None, name=None) -> dict:
    """Seen up to the event upto (none: the newest): the whole log (where you left off: Mark all as seen), or one study's,
    machine's or code's (kind, name). Never back. {newest, left_off}."""
    newest = self.one("SELECT MAX(id) AS n FROM events")["n"] or 0
    upto = max(0, min(int(upto), newest)) if upto not in (None, "") else newest
    if kind is not None:
      kind = KIND_OF.get(kind, kind)
      if kind not in KINDS or name in (None, ""):
        raise ValueError(f"seen: {kind!r} {name!r}: a study, machine or code by its name")
      name = base_of(str(name)) if kind == "machine" else str(name)
    now = time.time()
    with self.lock:
      try:
        if kind is not None:
          self.db.execute("INSERT INTO event_seen (key, at, event) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET at=excluded.at, "
                          "event=max(coalesce(event, 0), excluded.event)", (f"{kind}:{name}", now, upto))
        else:
          was = self.db.execute("SELECT value FROM settings WHERE key='events_seen'").fetchone()
          self.db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('events_seen', ?)", (str(max(upto, int(was[0] or 0) if was else 0)),))
          self.db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('events_seen_at', ?)", (repr(now),))
        self.db.commit()
      except BaseException:
        self.db.rollback()
        raise
    self.rows_anew()
    self.changed()  # (the other pages: their counts)
    return {"newest": newest, "left_off": int(self.setting("events_seen") or 0)}

  def seen_times(self) -> tuple[dict, float]:
    """When each study was looked at (its mark's time), and all of them (Mark all as seen; none yet: from now on, written so:
    a study never looked at counts its runs finished since)."""
    every = self.setting("events_seen_at")
    if every is None:
      with self.lock:
        self.db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('events_seen_at', ?)", (repr(time.time()),))
        self.db.commit()
      self.rows_anew()
      every = self.setting("events_seen_at")
    return {r["key"][6:]: r["at"] or 0 for r in self.q("SELECT key, at FROM event_seen WHERE key LIKE 'study:%'")}, float(every or 0)

  # what came of it (outcomes): one look in the poller (events_sweep), not where states change: no way to end is forgotten,
  # and of all shipyards (the server, the CLI) one writes each
  OFF_AFTER = 60  # s an ssh error stands before a machine with something under way is said to be disconnected
  STUCK_AFTER = 86400  # s pending
  CONN = ("connect", "disconnect", "disconnected", "reconnected")

  def events_sweep(self):
    """(poller, each POLL_SECONDS) Batches and builds that ended, a connection lost or back, runs pending long, the
    outdated runs a summary found: each an event, once; Needs attention's summaries asked for, its dismissals whose item is gone
    (attention.py). Never raises; a part that fails does not stop the others."""
    for part in ("sweep_batches", "sweep_builds", "sweep_news", "sweep_connections", "sweep_stuck", "sweep_attention"):
      try:
        getattr(self, part)()
      except Exception as e:
        log.warning(f"events: {part}: {e}")

  def event_noted(self, mark, args, *event) -> int | None:
    """An outcome noted once of all shipyards: the UPDATE mark (args) that notes it, and only if it changed a row the event
    (event_row's arguments but at; none: noted only), in one transaction. Its id."""
    eid = None
    with self.lock:
      try:
        if self.db.execute(mark, args).rowcount == 1 and event:
          eid = self.event_row(time.time(), *event)
        self.db.commit()
      except BaseException:
        self.db.rollback()
        raise
    self.rows_anew()
    if eid is not None:
      self.changed()
    return eid

  def title_of(self, kind, id) -> str:
    """A machine's (also a target's) or code's title; the configuration does not read: the id (what an event says never
    stands in the way of the action it is of)."""
    try:
      cfg = self.config()
      return cfg.target_title(id) if kind == "targets" else cfg.title(kind, id)
    except Exception:
      return id

  def sweep_batches(self):
    """batch_done: a batch whose runs all ended ('#82 done: 10 ✓, 2 failed (exit 15), 3 h 12 min, 41 node-hours'),
    noted when that was seen (one that ended while shipyard was off: at its start, with when); all its runs cancelled:
    noted, no event (Cancel says it). Its files may still be copied back: not waited for."""
    from .runs.helpers import UNDER_WAY
    open_ = [r["id"] for r in self.q("SELECT id FROM batches WHERE ended IS NULL")]
    if not open_:
      return
    q = ",".join("?" * len(UNDER_WAY))
    going = {r["batch"] for r in self.q(f"SELECT DISTINCT batch FROM batch_items WHERE state IN ({q})", UNDER_WAY)}
    ended = [b for b in open_ if b not in going]
    if not ended:
      return
    runs: dict = {}
    for r in self.q(f"SELECT id, study, batch, state, exit_code, error, target, variant, point, submitted, queued, finished, node_hours FROM batch_items "
                    f"WHERE batch IN ({','.join('?' * len(ended))}) ORDER BY id", ended):
      runs.setdefault(r["batch"], []).append(r)
    now = time.time()
    for bid, rows in runs.items():  # (one without runs: none)
      states = [r["state"] for r in rows]
      mark = ("UPDATE batches SET ended=? WHERE id=? AND ended IS NULL", (now, bid))
      if all(x == "cancelled" for x in states):
        self.event_noted(*mark)
        continue
      bad = [r for r in rows if r["state"] not in ("completed", "cancelled")]
      why = [failed_why(r["state"], r["exit_code"], r["error"]) for r in bad if r["state"] != "not run"]
      start = min((r["submitted"] or r["queued"] for r in rows if r["submitted"] or r["queued"]), default=None)
      end = max((r["finished"] for r in rows if r["finished"]), default=None)
      hours = sum(r["node_hours"] or 0 for r in rows)
      study = rows[0]["study"]
      text = batch_said(bid, states, [w for w in why if w], end - start if start and end and end > start else None, hours,
                        clock_said(end, now) if end and now - end > 900 else None)
      detail = {"runs": len(rows), "ok": states.count("completed"), "failed": len(bad), "refused": states.count("submission failed"),
                "cancelled": states.count("cancelled"), "node_hours": round(hours, 2)}
      self.event_noted(*mark, "shipyard", "batch_done", "study", study, text, {"batch": bid}, detail,
                       bool(bad), rows_about(rows, self.code_of_study(study)), None)

  def sweep_builds(self):
    """build_done, build_failed (also lost), build_skipped (what it needs did not succeed: no attention) of builds that
    ended, noted; one cancelled: noted only (Cancel says it). A build done: the studies' summaries asked for, not waited for
    (the runs it outdated: summary_news)."""
    from .common import KIND_LABEL
    from .logs import tests_text
    q = ",".join("?" * len(BUILD_ENDED))
    rows = self.q(f"SELECT id, code, machine, variant, state, kind, error, started, finished, tests FROM builds "
                  f"WHERE noted IS NULL AND state IN ({q}) ORDER BY id", BUILD_ENDED)
    built, now = False, time.time()
    for b in rows:
      mark = ("UPDATE builds SET noted=? WHERE id=? AND noted IS NULL", (now, b["id"]))
      if b["state"] == "cancelled":
        self.event_noted(*mark)
        continue
      label = KIND_LABEL.get(b["kind"] or "build", "build")
      head = f"{label} {b['id']}{'' if b['variant'] == 'default' else ' of ' + b['variant']} on {self.title_of('targets', b['machine'])}"
      tests = json.loads(b["tests"] or "null")
      took = took_said(b["finished"] - b["started"]) if b["started"] and b["finished"] and b["finished"] > b["started"] else None
      if b["kind"] == "test" and tests and b["state"] in ("done", "failed"):
        text = f"{head}: tests: " + (f"{tests['failed']} of {tests['total']} failed" if tests.get("total") is not None and tests.get("failed")
                                      else tests_text(tests))
      elif b["state"] == "done":
        text = f"{head} done" + (f" in {took}" if took else "")
      else:
        text = f"{head} {b['state']}" + (f": {b['error']}" if b["error"] else "")
      what = {"done": "build_done", "skipped": "build_skipped"}.get(b["state"], "build_failed")
      self.event_noted(*mark, "shipyard", what, "code", b["code"], text[:500], {"builds": [b["id"]]},
                       {"state": b["state"], "kind": b["kind"] or "build", **({"error": b["error"]} if b["error"] else {})},
                       what == "build_failed", [("machine", b["machine"])], None)
      built = built or b["state"] == "done"
    if built:
      self.summaries_asked()

  def summaries_asked(self):
    """The studies' kept summaries made anew (summary:N), not waited for: what a build outdated is found there. Only those
    kept (one never asked for has no before to find new ones against; the command line keeps none)."""
    try:
      with self._kept_cv:
        names = [k[8:] for k in self._kept if k.startswith("summary:")]
      if names:
        self.answers({f"summary:{n}": (lambda n=n: self.study_summary(self.study(n))) for n in names}, wait=0)
    except Exception as e:  # (one that failed before: asked again by the page)
      log.debug(f"events: summaries not asked: {e}")

  def outdated_seen(self, s, rows, states, stamp):
    """(study_summary, as a kept summary is made anew) The study's runs (its attempts: points_summary) outdated by a build
    that ended since it was made last: an event, written by the sweep. None by a change of the study, its pins or the configuration (stamp: a save says
    its own), none the first time (just started)."""
    if not self.recording():
      return
    from .runs.helpers import UNDER_WAY
    try:
      ids = frozenset(r["id"] for r in rows if r["state"] in (*UNDER_WAY, "completed") and (states.get(r["id"]) or {}).get("current") == "outdated")
      done = {b["id"]: b for b in self.rows_now("SELECT id, code, machine, variant FROM builds WHERE state='done' "
                                                "AND coalesce(kind, 'build') NOT IN ('test', 'clean')")}
      kept = self.__dict__.setdefault("_outdated_was", {})
      was, kept[s.name] = kept.get(s.name), (ids, stamp, frozenset(done))
      if not was or was[1] != stamp or not (new := ids - was[0]):
        return
      built = [b for i, b in sorted(done.items()) if i not in was[2]]  # (those that ended since)
      if not built:
        return
      from .runs.helpers import code_of
      mine = [r for r in rows if r["id"] in new]
      about = rows_about(mine, s.code)
      cells = {(c, r["target"], i) for r in mine for c, i in split_multi(r["variant"]) or [(code_of(r) or s.code, r["variant"])]}
      built = [b for b in built if (b["code"], b["machine"], b["variant"]) in cells] or built  # (those of its runs' builds)
      text = (f"{listed(self.title_of('codes', b['code']) for b in built)} rebuilt on {listed(self.title_of('targets', b['machine']) for b in built)}: "
              f"{runs_said(len(new), 'collect' if s.data_points else None)} outdated")
      once = f"outdated:{s.name}:" + hashlib.sha1(",".join(map(str, sorted(new))).encode()).hexdigest()[:12]
      self.__dict__.setdefault("_news", []).append(
        dict(what="outdated", kind="study", subject=s.name, summary=text, refs={"runs": sorted(new), "builds": [b["id"] for b in built]},
             detail={"outdated": len(new)}, who="shipyard", of=about, once=once))
    except Exception as e:
      log.warning(f"events: outdated runs of {s.name}: {e}")

  def sweep_news(self):
    """The events found where no write is made (outdated_seen: the summaries' thread only reads)."""
    news = self.__dict__.get("_news")
    while news:
      self.event(**news.pop(0), loud=True)

  def under_way_on(self) -> set:
    """The machines with runs or builds under way."""
    from .common import ACTIVE
    from .runs.helpers import UNDER_WAY
    out = {base_of(r["target"]) for r in self.q(f"SELECT DISTINCT target FROM batch_items WHERE state IN ({','.join('?' * len(UNDER_WAY))})", UNDER_WAY)}
    return out | {base_of(r["machine"]) for r in self.q(f"SELECT DISTINCT machine FROM builds WHERE state IN ({','.join('?' * len(ACTIVE))})", ACTIVE)}

  def conn_last(self, name) -> dict | None:
    """The machine's last event of its connection (connect, disconnect, disconnected, reconnected)."""
    got = self.q(f"SELECT id, what, at FROM events WHERE kind='machine' AND subject=? AND what IN ({','.join('?' * len(self.CONN))}) "
                 "ORDER BY id DESC LIMIT 1", (name, *self.CONN))
    return got[0] if got else None

  def sweep_connections(self):
    """disconnected: a machine with runs or builds under way whose ssh error stands OFF_AFTER s, not said yet (its last
    event of the connection is another); reconnected: it answers again after that (the user's own Connect: an action, no
    outcome). Once of all shipyards: by the event before it (once)."""
    now, off = time.time(), self.__dict__.setdefault("_said_off", None)
    if off is None:  # (once: those said disconnected last)
      off = self._said_off = {r["subject"] for r in self.q(
        f"SELECT subject, what FROM events WHERE id IN (SELECT MAX(id) FROM events WHERE kind='machine' AND what IN ({','.join('?' * len(self.CONN))}) "
        "GROUP BY subject)", self.CONN) if r["what"] == "disconnected"}
    contact = dict(self.contact)
    long_ = [n for n, c in contact.items() if c.get("error") and now - (c.get("error_since") or now) >= self.OFF_AFTER and n not in off]
    going = self.under_way_on() if long_ else set()
    for name in long_:
      if name not in going or self.setting(f"disconnected:{name}") == "1":
        continue
      last = self.conn_last(name)
      if last and last["what"] == "disconnected":
        off.add(name)
        continue
      err = str(contact[name]["error"]).strip().splitlines()
      if self.event("disconnected", "machine", name, "connection lost" + (f": {err[-1][:300]}" if err else ""), who="shipyard", attention=True,
                    once=f"disconnected:{name}:{last['id'] if last else 0}", loud=True) is not None or (self.conn_last(name) or {}).get("what") == "disconnected":
        off.add(name)
    for name in [n for n in off if (c := contact.get(n)) and not c.get("error") and c.get("ok_at")]:
      last = self.conn_last(name)
      if not last or last["what"] != "disconnected":
        off.discard(name)
      elif contact[name]["ok_at"] > last["at"]:
        self.event("reconnected", "machine", name, f"connection back after {took_said(contact[name]['ok_at'] - last['at'])}", who="shipyard",
                   once=f"reconnected:{name}:{last['id']}", loud=True)
        off.discard(name)

  def sweep_stuck(self):
    """stuck: a batch with runs pending for over a day, once."""
    rows = self.q("SELECT batch, study, COUNT(*) AS n, MIN(coalesce(submitted, queued)) AS since, MIN(est_start) AS est, "
                  "(SELECT kind FROM batches WHERE id = batch) AS bkind FROM batch_items WHERE state='pending' AND batch IS NOT NULL AND coalesce(submitted, queued) < ? GROUP BY batch", (time.time() - self.STUCK_AFTER,))
    said = self.__dict__.setdefault("_stuck_said", set())
    rows = [r for r in rows if r["batch"] not in said]
    if not rows:
      return
    there = {r["once"] for r in self.q(f"SELECT once FROM events WHERE once IN ({','.join('?' * len(rows))})", [f"stuck:{r['batch']}" for r in rows])}
    for r in rows:
      if f"stuck:{r['batch']}" not in there:
        ids = [x["id"] for x in self.q("SELECT id FROM batch_items WHERE batch=? AND state='pending' ORDER BY id", (r["batch"],))]
        est = r["est"] if r["est"] and r["est"] not in ("N/A", "Unknown") else None
        self.event("stuck", "study", r["study"], f"#{r['batch']}: {runs_said(r['n'], r['bkind'])} pending for {took_said(time.time() - r['since'])}"
                   + (f" (Slurm's estimated start: {est.replace('T', ' ')})" if est else ""), {"batch": r["batch"], "runs": ids},
                   who="shipyard", attention=True, of=self.runs_about(ids, self.code_of_study(r["study"])), once=f"stuck:{r['batch']}", loud=True)
      said.add(r["batch"])
