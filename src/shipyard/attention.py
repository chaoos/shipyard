"""Needs attention (../docs/activity.md §3a): no log, a list worked out from the state each time (never stored: it cannot go
stale), each item with what deals with it: a Try or Run that ended with failures, one done and not looked at, a build that
failed, the builds done and not looked at (one item), a study's outdated runs, files Fetch could copy back, Verify failed or
outdated where runs wait, a machine not connected with something under way there, runs pending long, a machine whose last
test of its saved settings failed. From the database and what is in memory: no plan worked out (a study's: its last
summary, kept.py, asked for without waiting), no machine asked. An item goes by itself once dealt with; looked at
(event_seen batch:N, build:N) and dismissed (while its sig is the same) are the server's: the same in every browser and the
CLI. What ended before the log began (events_began) is no item: the log's past is for reading."""

from __future__ import annotations
import hashlib
import json
import shlex
import time
from urllib.parse import quote

from .common import ACTIVE, KIND_LABEL, log
from .events import BUILD_ENDED, failed_why, listed, rows_about, runs_said, took_said
from .machinetest import machine_fingerprint, test_problem
from .names import base_of
from .params import base_variant

# the order: what failed, then not connected, stuck, test, verify, outdated, fetch, then what is done
ORDER = ("failed", "build", "machine", "stuck", "test", "verify", "outdated", "fetch", "done", "builds")
# a later build of a cell that does the same or more: a failed one is dealt with by it
SAME_OR_MORE = {"configure": ("configure", "build"), "compile": ("compile", "build"), "install": ("install", "build")}
KNOWN = ("batch", "build", "builds", "machine", "stuck", "test")  # (items whose kind is always known: no summary needed)


def run_counts(r, batch_counts) -> bool:
  """Whether a run counts by its ticks: its own Don't count (all of it), its own Count, else its Try's or Run's."""
  no = json.loads(str(r["dont_count"])) if r["dont_count"] else None
  yes = json.loads(str(r["do_count"])) if r["do_count"] else None
  return no != 1 and (bool(batch_counts) or bool(yes))


def word(name) -> str:
  return shlex.quote(str(name))


def study_href(name, tab="runs", batch=None) -> str:  # (the page's route: its runs, or the tab given)
  return f"#/runs/{quote(str(name), safe='')}" + (f"/{tab}" if tab else "") + (f"?batch={batch}" if batch is not None else "")


class Attention:
  """Yard: Needs attention."""

  ATTN_KEPT = 2  # s an answer is kept (the page's state asks it each poll)
  ATTN_LOOKED = 90  # s after a page last asked, the sweep still asks for the studies' summaries

  def attention(self, dismissed=False, ask=True) -> dict:
    """{items: [{item (its key), sig, kind, title (of what it is about, as now), text, at, red, of: {study, machine, code: [ids]},
    href, acts: [{act, label}], cmd, + what its acts need (study, batch, runs, on, builds, machine)}] in their order, dismissed: how many are
    hidden (dismissed: they too, each with dismissed true), unknown: [studies not worked out yet], stamp}. Kept ATTN_KEPT s while
    this shipyard wrote nothing (version). ask: the studies' summaries asked for anew (not waited for); else what is known of
    them (the page's state: it asks for nothing)."""
    kept = self.__dict__.get("_attn")
    if kept and time.monotonic() - kept[0] < self.ATTN_KEPT and kept[2] == self.version and kept[3] >= ask:
      out = kept[1]
    else:
      v = self.version
      out = self.attention_now(ask)
      self._attn = (time.monotonic(), out, v, ask)
    if dismissed:
      return out
    return {**out, "items": [x for x in out["items"] if not x.get("dismissed")]}

  def attention_anew(self):
    self.__dict__.pop("_attn", None)

  def attention_here(self, dismissed=False) -> dict:
    """attention, for the command line (no worker, nothing kept from before): the studies' summaries worked out here, in one
    look (written down: Verify's units too, as the worker's)."""
    self.attention_anew()
    with self.one_answer(record=True):
      self._one.until = self.kept_clock() + self.GOOD  # (as make_answer's)
      out = self.attention_now("here")
    return out if dismissed else {**out, "items": [x for x in out["items"] if not x["dismissed"]]}

  def attention_now(self, ask=True) -> dict:
    from .studies import Study
    began = self.setting("events_began")
    items, unknown = [], []
    try:  # (their titles of now; not asking: as last read, none read yet: none)
      listed_ = self.studies() if ask else self.__dict__.get("_listed", {})
    except ValueError:
      listed_ = {}
    self._attn_studies = {n: s for n, s in listed_.items() if isinstance(s, Study)}
    parts = [("batches", lambda: self.attn_batches(float(began), items)), ("builds", lambda: self.attn_builds(float(began), items)),
             ("machines", lambda: self.attn_machines(items)), ("stuck", lambda: self.attn_stuck(items)), ("tests", lambda: self.attn_tests(items)),
             ("studies", lambda: self.attn_studies(items, unknown, ask))]
    for name, fn in parts:
      if began is None and name in ("batches", "builds"):
        continue
      try:
        fn()
      except Exception as e:  # (a part that fails: the others are said)
        log.warning(f"attention: {name}: {e}")
    items.sort(key=lambda x: (ORDER.index(x["kind"]), -(x["at"] or 0)))
    gone = {r["item"]: r["sig"] for r in self.q("SELECT item, sig FROM dismissed")}
    for x in items:
      x["dismissed"] = gone.get(x["item"]) == x["sig"]
    shown = [x for x in items if not x["dismissed"]]
    stamp = hashlib.sha1(json.dumps([[x["item"], x["sig"]] for x in shown] + [len(items) - len(shown)]).encode()).hexdigest()[:12]
    return {"items": items, "dismissed": len(items) - len(shown), "unknown": unknown, "stamp": stamp}

  def attention_brief(self) -> dict:
    """What the page's state carries: {n (items shown), stamp, of: {study: {id: n}, machine: {}, code: {}}} (the number beside
    Activity, the red badges in the lists). It asks for nothing: the sweep does, while a page asks for this (ATTN_LOOKED)."""
    self._attn_asked = time.monotonic()
    try:
      a = self.attention(ask=False)
    except Exception as e:
      log.warning(f"attention: {e}")
      return {"n": 0, "stamp": "", "of": {"study": {}, "machine": {}, "code": {}}}
    of: dict = {"study": {}, "machine": {}, "code": {}}
    for x in a["items"]:
      for k, names in x["of"].items():
        for n in names:
          of[k][n] = of[k].get(n, 0) + 1
    return {"n": len(a["items"]), "stamp": a["stamp"], "of": of}

  # the items
  def title_now(self, kind, name) -> str:
    if kind == "study":
      s = self.__dict__.get("_attn_studies", {}).get(name)
      return getattr(s, "title", None) or name
    return self.title_of({"machine": "machines", "code": "codes"}.get(kind, kind), name)

  def attn_batches(self, began, items):
    """batch:N: a Try or Run that ended (since the log began) with runs that failed, that count and have no later run of their point
    on their machine but cancelled ones (else its own Try or Run has it); else done and not looked at."""
    from .runs.helpers import UNDER_WAY
    bs = {b["id"]: b for b in self.q("SELECT id, study, kind, counts, ended FROM batches WHERE ended > ?", (began,))}
    if not bs:
      return
    looked = {int(r["key"][6:]) for r in self.q("SELECT key FROM event_seen WHERE key LIKE 'batch:%'") if r["key"][6:].isdigit()}
    runs: dict = {}
    for r in self.q(f"SELECT id, batch, study, target, pkey, variant, point, state, exit_code, error, dont_count, do_count, finished, slot FROM batch_items "
                    f"WHERE batch IN ({','.join('?' * len(bs))}) ORDER BY id", tuple(bs)):
      runs.setdefault(r["batch"], []).append(r)
    studies = sorted({b["study"] for b in bs.values()})
    last = {(r["study"], r["target"], r["pkey"], r["slot"]): r["n"] for r in self.q(  # (of an attempt: of its repeat)
      f"SELECT study, target, pkey, slot, MAX(id) AS n FROM batch_items WHERE state != 'cancelled' AND study IN ({','.join('?' * len(studies))}) "
      "GROUP BY study, target, pkey, slot", tuple(studies))}
    ok = ("completed", "cancelled", *UNDER_WAY)
    for bid, rows in runs.items():
      b = bs[bid]
      states = [r["state"] for r in rows]
      if all(s == "cancelled" for s in states):  # (Cancel says it)
        continue
      bad = [r for r in rows if r["state"] not in ok and run_counts(r, b["counts"]) and last.get((r["study"], r["target"], r["pkey"], r["slot"]), 0) <= r["id"]]
      at = max((r["finished"] or 0 for r in rows), default=0) or b["ended"]
      kind = {"try": "Try", "collect": "Collect"}.get(b["kind"], "Run")
      name = b["study"]
      base = {"title": self.title_now("study", name), "at": at, "study": name, "href": study_href(name, "points") if b["kind"] == "collect" else study_href(name, batch=bid)}
      if bad:
        failed = [r for r in bad if r["state"] != "not run"]  # (not run: a Collect's, its warm-up failed or its job ended first)
        why = [w for r in failed if (w := failed_why(r["state"], r["exit_code"], r["error"]))]  # (sbatch refused it: submission failed)
        said = [(runs_said(len(failed), b["kind"]) if len(failed) == len(rows) else f"{len(failed)} of {runs_said(len(rows), b['kind'])}") + " failed"
                + (f" ({listed(why)})" if why else "")] if failed else []
        said += [f"{len(bad) - len(failed)} not run" if failed else f"{len(bad)} of {runs_said(len(rows), b['kind'])} not run"] if len(bad) > len(failed) else []
        items.append({**base, "item": f"batch:{bid}", "sig": ",".join(str(r["id"]) for r in bad), "kind": "failed", "red": True,
                      "text": f"{kind} #{bid}: " + ", ".join(said), "of": self.attn_of(("study", name), *rows_about(bad, self.code_of_study(name))),
                      "acts": [{"act": "open", "label": "Open"}, {"act": "rerun", "label": "Rerun…"} if b["kind"] == "collect" else {"act": "again", "label": "Try again"}],
                      **({"points": True} if b["kind"] == "collect" else {}),
                      "runs": [r["id"] for r in bad],
                      "on": sorted({r["target"] for r in bad}),
                      "batch": bid, "cmd": f"shipyard study status {word(name)} --batch {bid}"})
      elif bid not in looked:
        n = states.count("completed")
        items.append({**base, "item": f"batch:{bid}", "sig": "done", "kind": "done", "red": False,
                      "text": f"{kind} #{bid} done: " + ", ".join([f"{n} ✓"] + [f"{states.count(s)} {s}" for s in dict.fromkeys(states) if s != "completed"]),
                      "of": self.attn_of(("study", name)), "acts": [{"act": "open", "label": "Open"}], "batch": bid, **({"points": True} if b["kind"] == "collect" else {}),
                      "cmd": f"shipyard study status {word(name)} --batch {bid}"})

  def attn_builds(self, began, items):
    """build:N: one that failed or was lost (since the log began), its cell still configured, no later one of that cell of a kind
    that does the same or more but cancelled; builds: those done and not looked at, one item for all."""
    rows = self.q(f"SELECT id, code, machine, variant, state, kind, error, finished FROM builds WHERE noted > ? AND state IN ({','.join('?' * len(BUILD_ENDED))}) "
                  "ORDER BY id", (began, *BUILD_ENDED))
    if not rows:
      return
    try:
      cfg = self.config()
    except ValueError:
      cfg = None
    later: dict = {}
    for r in self.q("SELECT code, machine, variant, coalesce(kind, 'build') AS kind, MAX(id) AS n FROM builds WHERE state != 'cancelled' "
                    "GROUP BY code, machine, variant, coalesce(kind, 'build')"):
      later[(r["code"], r["machine"], r["variant"], r["kind"])] = r["n"]
    looked = {int(r["key"][6:]) for r in self.q("SELECT key FROM event_seen WHERE key LIKE 'build:%'") if r["key"][6:].isdigit()}
    done = []
    for b in rows:
      kind = b["kind"] or "build"
      if b["state"] == "done":
        if b["id"] not in looked:
          done.append(b)
        continue
      if b["state"] not in ("failed", "lost"):
        continue
      if any(later.get((b["code"], b["machine"], b["variant"], k), 0) > b["id"] for k in SAME_OR_MORE.get(kind, (kind,))):
        continue
      if cfg is None or b["code"] not in cfg.codes or base_variant(b["variant"]) not in cfg.variants(b["code"]) \
         or b["machine"] not in cfg.machines_of(b["code"], base_variant(b["variant"])):
        continue
      label = KIND_LABEL.get(kind, "build")
      items.append({"item": f"build:{b['id']}", "sig": b["state"], "kind": "build", "red": True, "title": self.title_now("code", b["code"]),
                    "text": f"{label} {b['id']}{'' if b['variant'] == 'default' else ' of ' + b['variant']} on {self.title_of('targets', b['machine'])} "
                            f"{b['state']}" + (f": {b['error'][:300]}" if b["error"] else ""),
                    "at": b["finished"], "of": self.attn_of(("code", b["code"]), ("machine", b["machine"])), "href": f"#/build/{b['id']}",
                    "acts": [{"act": "log", "label": "Log"}], "builds": [b["id"]], "cmd": f"shipyard log {b['id']}"})
    if done:
      items.append({"item": "builds", "sig": ",".join(str(b["id"]) for b in done), "kind": "builds", "red": False, "title": "",
                    "text": f"{len(done)} build{'s' if len(done) != 1 else ''} finished",
                    "at": max(b["finished"] or 0 for b in done),
                    "of": self.attn_of(*(("code", b["code"]) for b in done), *(("machine", b["machine"]) for b in done)), "href": "#/builds",
                    "acts": [{"act": "looked", "label": "All looked at"}], "cmd": "shipyard builds",
                    "builds": [{"id": b["id"], "text": f"{KIND_LABEL.get(b['kind'] or 'build', 'build')} {b['id']}: {self.title_of('codes', b['code'])}"
                                f"{'' if b['variant'] == 'default' else ':' + b['variant']} on {self.title_of('targets', b['machine'])}", "at": b["finished"],
                                "code": b["code"], "machine": b["machine"]}  # (code, machine: a study's Overview, those of its own)
                               for b in reversed(done)]})

  def attn_machines(self, items):
    """machine:M: not connected (disconnected, closed, or its ssh failing for OFF_AFTER s) with runs, attempts or builds under way there."""
    from .runs.helpers import UNDER_WAY
    going: dict = {}
    for r in self.q(f"SELECT target, slot IS NOT NULL AS att, COUNT(*) AS n FROM batch_items WHERE state IN ({','.join('?' * len(UNDER_WAY))}) "
                    "GROUP BY target, att", UNDER_WAY):  # (slot: an attempt's)
      going.setdefault(base_of(r["target"]), [0, 0, 0])[2 if r["att"] else 0] += r["n"]
    for r in self.q(f"SELECT machine, COUNT(*) AS n FROM builds WHERE state IN ({','.join('?' * len(ACTIVE))}) GROUP BY machine", ACTIVE):
      going.setdefault(base_of(r["machine"]), [0, 0, 0])[1] += r["n"]
    if not going:
      return
    now = time.time()
    for name, c in self.connections().items():
      if name not in going or c["state"] not in ("disconnected", "closed", "error"):
        continue
      since = (self.contact.get(name) or {}).get("error_since")
      if c["state"] == "error" and since and now - since < self.OFF_AFTER:
        continue
      runs, builds, atts = going[name]
      what = listed([x for x in (runs and runs_said(runs), atts and runs_said(atts, "collect"), builds and f"{builds} build{'s' if builds != 1 else ''}") if x])
      err = str(c.get("error") or c.get("poll_error") or "").strip().splitlines()
      state = {"disconnected": "disconnected", "closed": "not connected"}.get(c["state"], "connection failing")
      items.append({"item": f"machine:{name}", "sig": "offline", "kind": "machine", "red": True, "title": self.title_now("machine", name),
                    "text": f"{state}, {what} under way there" + (f": {err[-1][:300]}" if err and c["state"] == "error" else ""),
                    "at": since, "of": self.attn_of(("machine", name)), "href": f"#/config/machines/{quote(name, safe='')}",
                    "acts": [{"act": "connect", "label": "Connect"}], "machine": name, "cmd": f"shipyard connect {word(name)}"})

  def attn_stuck(self, items):
    """stuck:N: runs of a Try or Run, attempts of a Collect (their job's), pending for over a day."""
    for r in self.q("SELECT batch, study, COUNT(*) AS n, MIN(coalesce(submitted, queued)) AS since, MIN(est_start) AS est, "
                    "(SELECT kind FROM batches WHERE id = batch) AS bkind FROM batch_items WHERE state='pending' AND batch IS NOT NULL AND coalesce(submitted, queued) < ? GROUP BY batch", (time.time() - self.STUCK_AFTER,)):
      est = r["est"] if r["est"] and r["est"] not in ("N/A", "Unknown") else None
      items.append({"item": f"stuck:{r['batch']}", "sig": "stuck", "kind": "stuck", "red": True, "title": self.title_now("study", r["study"]),
                    "text": f"#{r['batch']}: {runs_said(r['n'], r['bkind'])} pending for {took_said(time.time() - r['since'])}"
                            + (f" (Slurm's estimated start: {est.replace('T', ' ')})" if est else ""),
                    "at": r["since"], "of": self.attn_of(("study", r["study"])),
                    "href": study_href(r["study"], "points") if r["bkind"] == "collect" else study_href(r["study"], batch=r["batch"]),
                    "acts": [{"act": "open", "label": "Open"}], "study": r["study"], "batch": r["batch"], **({"points": True} if r["bkind"] == "collect" else {}),
                    "cmd": f"shipyard study status {word(r['study'])} --batch {r['batch']}"})

  def attn_tests(self, items):
    """test:M: the machine's last test of the settings saved now failed."""
    rows = self.q("SELECT machine, at, fingerprint, result FROM machine_tests WHERE ok=0")
    if not rows:
      return
    machines = self.config().machines
    for r in rows:
      if r["machine"] not in machines or machine_fingerprint(machines[r["machine"]]) != r["fingerprint"]:
        continue
      problem = test_problem(json.loads(r["result"] or "{}"))
      items.append({"item": f"test:{r['machine']}", "sig": repr(r["at"]), "kind": "test", "red": True, "title": self.title_now("machine", r["machine"]),
                    "text": "its test failed" + (f": {problem[:300]}" if problem else ""), "at": r["at"], "of": self.attn_of(("machine", r["machine"])),
                    "href": f"#/config/machines/{quote(r['machine'], safe='')}/test", "acts": [{"act": "test", "label": "Test again"}],
                    "machine": r["machine"], "cmd": f"shipyard machine test {word(r['machine'])}"})

  def attn_studies(self, items, unknown, ask=True):
    """outdated:S, fetch:S, verify:S: of what the study's last summary found (ask: asked for anew, not waited for; none known
    yet: unknown; "here": worked out here, attention_here)."""
    for name in self._attn_studies:
      try:
        if ask == "here":
          self.study_summary(self.study(name))
          a = error = None
        else:
          a, _ = self.answer(f"summary:{name}", lambda n=name: self.study_summary(self.study(n)), wait=0) if ask else self.known(f"summary:{name}")
          error = a and a.error
      except Exception as e:  # (it could not be worked out: no items of it)
        log.debug(f"attention: study {name}: {e}")
        continue
      got = self.__dict__.get("_summary", {}).get(name)  # (study_summary's: made by the first one)
      if (a is None and ask != "here") or got is None or len(got) < 3 or ask == "here" and got[2] is None:  # (here: it could not be)
        unknown.append(name)
        continue
      if error is not None or got[2] is None:
        continue
      out, about, title, of = got[1], got[2], self.title_now("study", name), self.attn_of(("study", name))
      base = {"title": title, "of": of, "study": name, "at": None}  # (since when: not known)
      pts = about.get("kind") == "points"  # (of a study of data points: repeats, attempts)
      if n := (out.get("counts") or {}).get("outdated"):
        items.append({**base, "item": f"outdated:{name}", "sig": str(n), "kind": "outdated", "red": False,
                      "text": f"{n} outdated {'repeat' if pts else 'data point'}{'s' if n > 1 else ''}: collected, but not as {'they' if n > 1 else 'it'} would run now"
                              if pts else f"{n} outdated data point{'s' if n > 1 else ''}: completed, but not as {'they' if n > 1 else 'it'} would run now", "href": study_href(name),
                      "runs": about["outdated"], **({"points": True} if pts else {}), "acts": [{"act": "plan", "label": "Plan"}], "cmd": f"shipyard study plan {word(name)}"})
      if ids := about["fetchable"]:
        items.append({**base, "item": f"fetch:{name}", "sig": str(len(ids)), "kind": "fetch", "red": False,
                      "text": f"files missing of {runs_said(len(ids), 'collect' if pts else None)}: Fetch can copy them back", "href": study_href(name), "runs": ids,
                      **({"points": True} if pts else {}),
                      "acts": [{"act": "fetch", "label": "Fetch…"}], "cmd": f"shipyard study fetch {word(name)}"})
      if us := about["verify"]:
        where = listed(self.title_of("targets", u["target"]) + f" ({u['state']})" for u in us)
        items.append({**base, "item": f"verify:{name}", "sig": ",".join(sorted(f"{u['target']}:{u['instance']}:{u['state']}" for u in us)), "kind": "verify",
                      "red": any(u["state"] == "failed" for u in us), "text": f"Verify, where {'attempts' if pts else 'runs'} wait: {where}", "href": study_href(name, "verify"),
                      "acts": [{"act": "verify", "label": "Verify"}], "cmd": f"shipyard study verify {word(name)}"})

  @staticmethod
  def attn_of(*pairs) -> dict:
    out: dict = {"study": [], "machine": [], "code": []}
    for k, n in pairs:
      n = base_of(n) if k == "machine" else n
      if k in out and n and n not in out[k]:
        out[k].append(n)
    return out

  # what a study's summary finds (runs/catalog.py study_summary: beside its answer, not in it)
  def summary_about(self, s, rows, states, was=None) -> dict:
    """{outdated: [ids of completed runs, outdated, not all of them Don't count], fetchable: [ids of those whose missing files
    Fetch could copy back, not being fetched], verify: [{target, code, instance, label, state}: units failed or outdated on the
    machines where runs wait or are pending]}; verify only in the answers' worker (the plan again), else as it was."""
    from .runs.states import fetchable
    old, fetch = [], []
    for r in rows:
      e = states.get(r["id"])
      if not e or r["state"] != "completed":
        continue
      if e["current"] == "outdated" and not all(x["off"] for x in e["points"].values()):
        old.append(r["id"])
      if e["missing"] and fetchable(e["missing"]) and not r["fetching"]:
        fetch.append(r["id"])
    return {"outdated": old, "fetchable": fetch, "verify": self.summary_verify(s, {r["target"] for r in rows if r["state"] in ("waiting", "pending")}, was)}

  def summary_verify(self, s, on, was=None) -> list[dict]:
    """[{target, code, instance, label, state}]: the units failed or outdated on the machines where runs (attempts) wait (on);
    only in the answers' worker (the plan again), else as it was."""
    verify = (was or {}).get("verify", [])
    if self.recording():
      verify = []
      if on := sorted(on):
        try:
          verify = [{k: u[k] for k in ("target", "code", "instance", "label", "state")}
                    for u in self.verify_state(s.name, on)["units"] if u["state"] in ("failed", "outdated")]
        except Exception as e:
          log.debug(f"attention: verify of {s.name}: {e}")
    return verify

  def verify_known(self, name, units):
    """verify_study's own answer, at once: the units it verified as they are now (the summary's next look says the same)."""
    got = self.__dict__.get("_summary", {}).get(name)
    if not got or len(got) < 3 or got[2] is None:
      return
    now = {(u["target"], u["code"], u["instance"]): u["state"] for u in units}
    got[2]["verify"] = [u for u in got[2]["verify"] if now.get((u["target"], u["code"], u["instance"]), u["state"]) in ("failed", "outdated")]
    self.attention_anew()

  # looked at, dismissed
  def looked_at(self, batches=(), builds=(), off=False) -> dict:
    """Batches and builds looked at (their study's Runs view shown with them in sight, a build's log, Open of an item): only
    those that ended. off: not looked at any more (the matrix's Mark as unread). {batches, builds: how many}."""
    bs = [int(x) for x in batches or ()]
    ds = [int(x) for x in builds or ()]
    if bs:
      bs = [r["id"] for r in self.q(f"SELECT id FROM batches WHERE ended IS NOT NULL AND id IN ({','.join('?' * len(bs))})", bs)]
    if ds:
      ds = [r["id"] for r in self.q(f"SELECT id FROM builds WHERE state IN ({','.join('?' * len(BUILD_ENDED))}) AND id IN ({','.join('?' * len(ds))})",
                                    (*BUILD_ENDED, *ds))]
    keys = [f"batch:{i}" for i in bs] + [f"build:{i}" for i in ds]
    if keys:
      with self.lock:
        try:
          if off:
            self.db.executemany("DELETE FROM event_seen WHERE key=?", [(k,) for k in keys])
          else:
            now = time.time()
            self.db.executemany("INSERT INTO event_seen (key, at) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET at=excluded.at", [(k, now) for k in keys])
          self.db.commit()
        except BaseException:
          self.db.rollback()
          raise
      self.rows_anew()
      self.attention_anew()
      self.changed()
    return {"batches": len(bs), "builds": len(ds)}

  def dismiss(self, item, sig, answer=True) -> dict | None:
    """An item hidden while its sig is that; answer: attention as it is then."""
    if not item or sig is None:
      raise ValueError("dismiss: {item, sig} of an item of Needs attention")
    self.x("INSERT OR REPLACE INTO dismissed (item, sig, at) VALUES (?, ?, ?)", (str(item), str(sig), time.time()))
    self.attention_anew()
    self.changed()
    return self.attention() if answer else None

  def undismiss(self, item=None) -> dict:
    """Shown again: one item, or (none) all."""
    if item:
      self.x("DELETE FROM dismissed WHERE item=?", (str(item),))
    else:
      self.x("DELETE FROM dismissed")
    self.attention_anew()
    self.changed()
    return self.attention()

  def sweep_attention(self):
    """(events_sweep) While a page looked lately (ATTN_LOOKED): the studies' summaries asked for anew, not waited for (what a run
    that ended outdated, files to fetch). A dismissal whose item is gone, of a kind known now (a study's: its summary known),
    goes: the next time it is new."""
    looked = time.monotonic() - self.__dict__.get("_attn_asked", -1e9) < self.ATTN_LOOKED
    rows = self.q("SELECT item FROM dismissed")
    if not rows and not looked:
      return
    a = self.attention(dismissed=True, ask=looked)
    if not rows:
      return
    there, unknown = {x["item"] for x in a["items"]}, set(a["unknown"])
    gone = [r["item"] for r in rows if r["item"] not in there and (r["item"].split(":")[0] in KNOWN or r["item"].partition(":")[2] not in unknown
                                                                 and r["item"].partition(":")[2] in self.__dict__.get("_summary", {}))]
    if gone:
      with self.lock:
        self.db.executemany("DELETE FROM dismissed WHERE item=?", [(i,) for i in gone])
        self.db.commit()
      self.rows_anew()
      self.attention_anew()
