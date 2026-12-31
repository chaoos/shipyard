"""What is new, for the notifications: of a computer's page (js/notify.js) and of the phones (push.py). Each has a kind (KINDS), and who is
told chooses which: a browser's choice is kept there and sent along, a phone's is kept with the phone (phones.kinds).

New are the outcomes the log has (events.py: a Run done, a build done or failed, …), what a job or a build does meanwhile (it starts; a
job ends before its Run does), and what comes up in Needs attention that no such event said and that is not of what you just did.
Written down (news) for all kinds, so what is chosen later needs nothing more; two servers on one database say it once (the marks, up to where each
source was looked at, are moved by whoever is first). Looked at only while someone is told: a phone, or a page that asked lately."""

from __future__ import annotations
import json
import threading
import time
from urllib.parse import quote

from .attention import study_href
from .common import KIND_LABEL
from .studies import SUBMIT_FAILED

MINE = 180  # s: what is new of a study, machine or code you did something to meanwhile is yours, no news
ITEMS_EVERY, ITEMS_PAGE = 60, 10  # s between two looks at Needs attention; while a page asks
KEPT = 172800  # s news are kept for a phone that is off (the push service: as long)
GONE = 600  # s an item of Needs attention must have been away to be new again
HEARD = 180  # s after a page last asked, it is still told (one in the background asks once a minute)
MOST = 3  # more at once are said as one
TITLE = "shipyard"

# (key, group, label, told unless one says otherwise, how several are said: one, more); those of Needs attention: its items' kinds
KINDS = [
  ("batch_ok", "Runs", "A Run is done, all of it succeeded", True, "Run done", "Runs done"),
  ("batch_failed", "Runs", "A Run is done, with failures", True, "Run done with failures", "Runs done with failures"),
  ("job_started", "Runs", "A job starts running", False, "job started", "jobs started"),
  ("job_ok", "Runs", "A job is done", False, "job done", "jobs done"),
  ("job_failed", "Runs", "A job failed, or an attempt in it", False, "job failed", "jobs failed"),
  ("stuck", "Runs", "Attempts are pending for long", True, None, None),
  ("build_started", "Builds", "A build starts", False, "build started", "builds started"),
  ("build_done", "Builds", "A build is done", True, "build done", "builds done"),
  ("build_failed", "Builds", "A build failed or was lost", True, "build failed", "builds failed"),
  ("build_skipped", "Builds", "A build is skipped: one it needs failed", False, "build skipped", "builds skipped"),
  ("outdated", "Studies", "A build outdated data points", True, None, None),
  ("verify", "Studies", "Verify failed or is outdated where attempts wait", True, None, None),
  ("fetch", "Studies", "Files are there that Fetch could copy back", True, None, None),
  ("fetched", "Studies", "A Fetch is done", False, "Fetch done", "Fetches done"),
  ("machine", "Machines", "The connection to a machine is lost with something under way there", True, None, None),
  ("reconnected", "Machines", "That connection is back", False, "connection back", "connections back"),
  ("test", "Machines", "A machine's test failed", True, None, None),
]
ITEMS = tuple(k[0] for k in KINDS if k[4] is None)
# the log's outcomes said, by their kind here (the others: Needs attention has them, or nobody waits for them)
EVENTS = {"build_done": "build_done", "build_failed": "build_failed", "build_skipped": "build_skipped", "fetch_done": "fetched", "reconnected": "reconnected"}
JOB_BAD = ("failed", "timeout", "oom", "node_fail", "preempted", "lost", SUBMIT_FAILED)


def choice_of(given) -> dict:
  """What one chose, {kind: whether}: of a form or JSON; only the kinds there are, those as they are anyway left out."""
  if isinstance(given, str):
    try:
      given = json.loads(given)
    except ValueError:
      given = None
  given = given if isinstance(given, dict) else {}
  return {k[0]: bool(given[k[0]]) for k in KINDS if k[0] in given and bool(given[k[0]]) != k[3]}


def not_told(choice: dict) -> list[str]:
  """The kinds left out by a choice."""
  return [k[0] for k in KINDS if not choice.get(k[0], k[3])]


def run_href(study, batch=None, job=None) -> str:
  """Where a Run or one of its jobs (by its id here) is to be seen: brought into sight among the study's jobs (js/points/jobs.js)."""
  return study_href(study, "jobs") + (f"?job={job}" if job is not None else f"?run={batch}" if batch is not None else "")


def where_all(hrefs: list[str]) -> str:
  """What several are all about: the same page, else the same study; else the log."""
  for of in (lambda h: h, lambda h: h.split("?")[0], lambda h: "/".join(h.split("?")[0].split("/")[:3]) if h.startswith("#/runs/") else None):
    if len(got := {of(h) for h in hrefs}) == 1 and None not in got:
      return got.pop()
  return "#/activity"


def grouped(notes: list[dict]) -> dict:
  """More than MOST as one: '7 builds done, 1 build failed, 2 new in Needs attention'."""
  n: dict = {}
  for x in notes:
    n[x["what"]] = n.get(x["what"], 0) + 1
  parts = [f"{n[k]} {more if n[k] > 1 else one}" for k, _, _, _, one, more in KINDS if one and k in n]
  other, more = sum(i for k, i in n.items() if k in ITEMS), sum(i for k, i in n.items() if k not in {x[0] for x in KINDS})  # (more: of a shipyard of before)
  body = ", ".join([*parts, *([f"{other} new in Needs attention"] if other else []), *([f"{more} more"] if more else [])])
  return {"title": TITLE, "body": body, "tag": f"shipyard-{notes[-1]['id']}", "href": where_all([x["href"] for x in notes])}


def as_shown(rows: list[dict]) -> list[dict]:
  """The notifications of these news."""
  return [grouped(rows)] if len(rows) > MOST else [{k: x[k] for k in ("title", "body", "tag", "href")} for x in rows]


class News:
  """What is new (y: the Yard)."""

  def __init__(self, y):
    self.y = y
    self.heard = -1e9  # (when a page that tells what is new last asked)
    self.looked = -1e9  # (when Needs attention was last looked at)
    self.version = -1  # (the Yard's then: nothing changed since, no look but for what comes by time alone)
    self.stamp: str | None = None
    self.beginning = threading.Lock()
    self.asked = False  # (a page is the first to be told: begin, by the thread that looks (push.py): what only shows writes nothing)

  # --- who is told ---------------------------------------------------------------------------------
  def phones(self) -> list[dict]:
    return self.y.q("SELECT s.*, p.kinds FROM phone_push s JOIN phones p ON p.id=s.phone ORDER BY s.phone")

  def paged(self) -> bool:
    return time.monotonic() - self.heard < HEARD

  def hear(self, new=False) -> int | None:
    """A page asks what is new: the newest; None: not begun yet. new: it did not ask till now: what is there is no news, if nobody was
    told so far. (One that did, and a server started since, or a page the browser put to sleep: what came meanwhile is.)"""
    if new and not self.paged() and not self.phones():
      self.asked = True
    self.heard = time.monotonic()
    return None if self.asked else self.newest()

  def newest(self) -> int:
    return self.y.q("SELECT coalesce(MAX(id), 0) AS n FROM news")[0]["n"]

  def since(self, last: int, choice: dict, phone: int | None = None) -> list[dict]:
    """The news after this one, of the kinds chosen; phone: that one's own too."""
    no = not_told(choice)
    return self.y.q(f"SELECT id, what, title, body, tag, href FROM news WHERE id > ? AND (phone IS NULL OR phone=?) AND at > ? AND what NOT IN ({','.join('?' * len(no))}) ORDER BY id",
                    (last, phone, time.time() - KEPT, *no))

  # --- what is new -------------------------------------------------------------------------------
  def marks_now(self) -> dict:
    """Where each source is now."""
    y = self.y
    now, a = time.time(), y.attention()
    items = {**{i: now for i in self.unknown(a)}, **{x["item"]: None for x in a["items"]}}
    return {"push_items": json.dumps(items, sort_keys=True), "push_event": str(y.q("SELECT MAX(id) AS n FROM events")[0]["n"] or 0),
            "push_jobs": json.dumps(self.last_job_event()), "push_builds": json.dumps([b["id"] for b in self.building()])}

  def begin(self):
    """From here on: what there is now is no news. To one who was told till now it is (by another server, or before this one started): written down,
    before this one is told of a newest."""
    y, self.looked = self.y, -1e9
    self.collect()  # (it makes the marks that are missing)
    now, old = time.time(), y.setting("push_items")
    was = json.loads(old)
    new = json.dumps({**was, **{i: now for i in self.unknown(y.attention()) if was.get(i, 0) is not None}}, sort_keys=True)
    if new != old:
      self.note("push_items", old, new, [])
    self.asked = False

  @staticmethod
  def unknown(a) -> list[str]:
    """The items the studies not worked out yet may have: no news either."""
    return [f"{k}:{s}" for s in a.get("unknown", ()) for k in ("outdated", "fetch", "verify")]

  def collect(self) -> bool:
    """What is new since the last look, written down; whether there was any."""
    y, some = self.y, False
    was = {k: y.setting(k) for k in ("push_event", "push_jobs", "push_builds", "push_items")}
    if None in was.values():  # (told by a shipyard of before, which had fewer sources: those from now on)
      now = self.marks_now()
      for k in [k for k, v in was.items() if v is None]:
        y.x("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, now[k]))
        was[k] = y.setting(k)
    for part in (self.new_events, self.new_builds, self.new_jobs):
      some = part(was) or some
    now = time.monotonic()
    if now - self.looked >= (ITEMS_PAGE if self.paged() and y.version != self.version else ITEMS_EVERY):
      self.looked, self.version = now, y.version
      stamp = y.attention_brief()["stamp"]  # (it asks, as a page in the background does, for the studies' summaries: not waited for)
      if stamp != self.stamp:
        some = self.new_items() or some
        self.stamp = stamp
    if some:
      y.tell()
    return some

  def new_events(self, marks) -> bool:
    """The log's outcomes."""
    y, was = self.y, int(marks["push_event"])
    newest = y.q("SELECT MAX(id) AS n FROM events")[0]["n"] or 0
    if newest == was:
      return False
    notes = []
    if newest > was:
      for e in reversed(y.events_of(since=was, who="shipyard", group="outcome", limit=1000)["events"]):
        what = ("batch_failed" if e["attention"] else "batch_ok") if e["what"] == "batch_done" else EVENTS.get(e["what"])
        if what and e["id"] <= newest:
          notes.append(self.of_event(e, what))
    return self.note("push_event", str(was), str(newest), notes)

  def titled(self, kind, name) -> str:
    title = self.y.title_now(kind, name) if name else TITLE
    return f"{kind} {title}" if title == name else title  # (one without a title: 'study 2')

  def of_event(self, e, what) -> dict:
    refs, s = e["refs"], e["subject"] if e["kind"] == "study" else None
    builds, runs = refs.get("builds") or [], refs.get("runs") or []
    href = (run_href(s, refs["batch"]) if refs.get("batch") is not None and s else f"#/build/{builds[0]}" if len(builds) == 1
            else f"#/run/{runs[0]}" if len(runs) == 1 else study_href(s, None) if s
            else f"#/config/machines/{quote(str(e['subject']), safe='')}" if e["kind"] == "machine" and e["subject"] else "#/activity")
    return {"what": what, "title": self.titled(e["kind"], e["subject"]), "body": e["summary"], "tag": f"shipyard-event-{e['id']}", "href": href}

  def building(self) -> list[dict]:
    return self.y.q("SELECT id, code, machine, variant, kind FROM builds WHERE state IN ('starting', 'running') ORDER BY id")

  def new_builds(self, marks) -> bool:
    """Builds that started (the log has their end only)."""
    y, was, now = self.y, set(json.loads(marks["push_builds"])), self.building()
    if was == {b["id"] for b in now}:
      return False
    return self.note("push_builds", marks["push_builds"], json.dumps([b["id"] for b in now]), [
      {"what": "build_started", "title": self.titled("code", b["code"]), "tag": f"shipyard-build-{b['id']}", "href": f"#/build/{b['id']}",
       "body": f"{KIND_LABEL.get(b['kind'] or 'build', 'build')} {b['id']}{'' if b['variant'] == 'default' else ' of ' + b['variant']} on {y.title_of('targets', b['machine'])} started"}
      for b in now if b["id"] not in was])

  def last_job_event(self) -> list:
    """[its id, when it was written]: a job deleted takes its events along, and their ids are given out again."""
    rows = self.y.q("SELECT id, seen FROM job_events ORDER BY id DESC LIMIT 1")
    return [rows[0]["id"], rows[0]["seen"]] if rows else [0, 0]

  def new_jobs(self, marks) -> bool:
    """Jobs of Runs that started or ended (their history: job_events). One seen only once it had ended: its end alone; one cancelled: none."""
    y, was, last, notes = self.y, json.loads(marks["push_jobs"]), self.last_job_event(), []
    if last == was:
      return False
    newest, after = last[0], y.q("SELECT coalesce(MAX(id), 0) AS n FROM job_events WHERE id <= ? AND seen <= ?", was)[0]["n"]
    if newest > after:
      ends = ("completed", *JOB_BAD)
      rows = y.q(f"""SELECT e.id, e.what, j.id AS uid, j.study, j.target, j.batch, j.job, j.state FROM job_events e JOIN jobs j ON j.id=e.job
                     WHERE e.id > ? AND e.id <= ? AND (e.what IN ({','.join('?' * len(ends))}) OR e.what='running' AND j.state='running'
                       AND NOT EXISTS (SELECT 1 FROM job_events b WHERE b.job=e.job AND b.what='running' AND b.id < e.id)) ORDER BY e.id""", (after, newest, *ends))
      for r in rows:
        job = f"job {r['job'] or 'j' + str(r['uid'])}" + (f" of #{r['batch']}" if r["batch"] is not None else "") + f" on {y.title_of('targets', r['target'])}"
        what, body = "job_started", f"{job} started"
        if r["what"] != "running":
          states = [a["state"] for a in y.q("SELECT state FROM attempts WHERE job=?", (r["uid"],))]
          ok, off = states.count("completed"), sum(s in ("cancelled", "not run") for s in states)
          bad = len(states) - ok - off
          what = "job_failed" if r["what"] != "completed" or bad else "job_ok"
          said = r["what"].replace("_", " ") if r["what"] in JOB_BAD else "done" if what == "job_ok" else "ended"
          counts = ", ".join(x for x in (ok and f"{ok} ✓", bad and f"{bad} failed", off and f"{off} not run") if x)
          body = f"{job} {said}" + (f": {counts}" if counts else "")
        notes.append({"what": what, "title": self.titled("study", r["study"]), "body": body, "tag": f"shipyard-job-{r['uid']}-{r['id']}", "href": run_href(r["study"], job=r["uid"])})
    return self.note("push_jobs", marks["push_jobs"], json.dumps(last), notes)

  def new_items(self) -> bool:
    """Needs attention's items not there at the last look, nor in the GONE s before: a study not worked out yet (after a start:
    none is), a machine not asked yet or a file that does not read for once takes its items off the list for a while. push_items: {item: since when it is
    gone, None: it is there}."""
    y, now, first = self.y, time.time(), self.stamp is None
    old = y.setting("push_items")
    was, items = json.loads(old or "{}"), y.attention(ask=False)["items"]
    away = {i: now if first or at is None else at for i, at in was.items()}
    seen = {i for i, at in away.items() if now - at <= GONE}
    new = json.dumps({**{i: away[i] for i in seen}, **{x["item"]: None for x in items}}, sort_keys=True)
    if new == old:
      return False
    mine = set()
    for e in y.events_of(since=time.time() - MINE, who="you", limit=1000)["events"]:
      mine |= {(e["kind"], e["subject"]), *((k, n) for k, ns in e["of"].items() for n in ns)}
    notes = [{"what": x["kind"], "title": x["title"] or TITLE, "body": x["text"], "tag": f"shipyard-{x['item']}",
              "href": run_href(x["study"], x["batch"]) if x.get("batch") is not None else x["href"]}  # (what is pending long: its Run)
             for x in items if x["item"] not in seen and x["kind"] in ITEMS and not (x["kind"] == "stuck" and now - float(y.setting("pending_hours_at") or 0) < MINE) and not any((k, n) in mine for k, ns in x["of"].items() for n in ns)]
    return self.note("push_items", old, new, notes)

  def note(self, key, old, new, notes) -> bool:
    """Written down, and the mark moved on from old: by the first of several servers on this database only."""
    y, some = self.y, False
    with y.lock:
      try:
        if y.db.execute("UPDATE settings SET value=? WHERE key=? AND value IS ?", (new, key, old)).rowcount == 1:
          at, some = time.time(), bool(notes)
          y.db.executemany("INSERT INTO news (at, what, title, body, tag, href) VALUES (?, ?, ?, ?, ?, ?)",
                           [(at, n["what"], str(n["title"])[:200], str(n["body"])[:500], n["tag"], n["href"]) for n in notes])
          if notes:
            y.db.execute("DELETE FROM news WHERE at < ?", (at - KEPT,))
        y.db.commit()
      except BaseException:
        y.db.rollback()
        raise
    y.rows_anew()
    return some
