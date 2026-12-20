"""The web server."""

from __future__ import annotations
import contextlib
import gzip
import json
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from .buildsys import configured_targets, path_check
from .clones import clone_root
from .hub import BaseHandler, NoAnswer, NotFound, body_etag
from .logs import project_targets
from .names import base_of
from .common import ICONS, INDEX_FILE, STATIC_DIR, static_version
from .status import AllJobs, brief
from .web_points import POINTS_ROUTES, PointsRoutes
from .web_studies import StudyRoutes, nothing, shows


# --- Web server ---------------------------------------------------------------------------------------

# Module scripts need a JavaScript type (not mimetypes' guess)
STATIC_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
_STATIC: dict = {}  # {path: (mtime_ns, size, data, gzipped)}: the page files, read again when one changes


def static_file(p: Path) -> tuple[bytes, bytes]:
  """A page file and its gzip."""
  st = p.stat()
  got = _STATIC.get(p)
  if not got or got[:2] != (st.st_mtime_ns, st.st_size):
    data = p.read_bytes()
    _STATIC[p] = got = st.st_mtime_ns, st.st_size, data, gzip.compress(data, 6)
  return got[2], got[3]


class Handler(StudyRoutes, PointsRoutes, BaseHandler):
  server_version = "shipyard"
  ICONS, TITLE, SCRIPT = ICONS, "Shipyard", "shipyard"

  def page(self, arg):
    """The shell, with the page files' version in their URLs and a modulepreload for each module (all asked for at
    once, not one import after the other: each request is a round trip, over an ssh tunnel too)."""
    v, js = static_version(), STATIC_DIR / "js"
    preload = "\n".join(f'<link rel="modulepreload" href="/static/{v}/js/{p.relative_to(js).as_posix()}">'
                        for p in sorted(js.rglob("*.js")) if p.name != "theme0.js")  # (no module)
    page = INDEX_FILE.read_text(encoding="utf-8").replace("{{v}}", v).replace("{{preload}}", preload)
    data = page.encode()
    self.send_body(data, "text/html; charset=utf-8", "no-cache", etag=body_etag(data))

  def get_static(self, arg, version, rel):
    """A page file (JavaScript or CSS); kept by the browser when its version is today's (an old one gets today's
    file, not kept)."""
    p = (STATIC_DIR / rel).resolve()
    if not (p.is_relative_to(STATIC_DIR) and p.is_file() and p.suffix in STATIC_TYPES):
      raise NotFound(f"No such address: /static/{version}/{rel}")
    data, gz = static_file(p)  # (no ETag: today's version is kept, an old one is asked for only by an old tab)
    kept = version == static_version()
    self.send_body(data, STATIC_TYPES[p.suffix], "max-age=31536000, immutable" if kept else "no-cache", gz=gz)

  def send_kept(self, arg, key, make):
    """An answer kept while nothing it was made from changed (kept.py), worked out by make. kept=1 (the page): the last
    known when the new one is not there soon (X-Shipyard-Working; X-Shipyard-At: as of when), none yet: 202 {"working":
    true}; now=1: after an action of the user's, waited for longer. Without kept: waited for."""
    a, working = self.hub.answer(key, make, **self.kept_how(arg))
    if a is None:
      return self.send_json({"working": True}, 202)
    if a.error is not None:
      raise a.error.with_traceback(None)
    self.send_body(a.data, "application/json", "no-store", etag=a.etag, gz=a.gz, headers=self.kept_headers(a.at, working))

  ASK_WAIT = 0.3  # s a request that asks a machine waits for its answer before it says whom it waits for

  def send_asked(self, arg, what, on, fn):
    """An answer that asks a machine (on: its name; None: several, or none), asked in the background (asks.py). The page (header
    X-Shipyard-Ask: 1): the answer if it is there within ASK_WAIT, else 202 {ask, what, on, since}, and GET /api/ask/ID until it
    is; what only shows, of a machine whose last contact failed a moment ago: that error at once, with when it is asked again
    (again_at; now=1, a click: asked all the same). Without the header (a page of before, curl): waited for, as ever."""
    y = self.hub
    if self.headers.get("X-Shipyard-Ask") != "1":
      return self.send_json(fn())
    get, shows, where = self.command == "GET", y.only_shows(), f"{self.command} {self.path}"
    if get and on and arg.get("now") != "1" and (alone := y.left_alone(on)):
      return self.send_json(alone, 400)

    def run():
      try:
        with y.showing() if shows else contextlib.nullcontext():  # (as the request: a thread of its own)
          return json.dumps(fn()).encode(), 200
      except Exception as e:
        out, status = self.error_answer(e, where)
        if isinstance(e, (subprocess.TimeoutExpired, NoAnswer)) and on and (alone := y.left_alone(on)):
          out = {**out, **alone}  # (said as the next asks will say it)
        return json.dumps(out).encode(), status
    key = (urlparse(self.path).path, tuple(sorted((k, v) for k, v in arg.items() if k != "now"))) if get else None
    a = y.ask(what, on, run, key)
    if a.done.wait(self.ASK_WAIT):
      return self.send_body(a.data, "application/json", "no-store", code=a.status)
    self.send_json(a.said(), 202)

  def get_ask(self, arg, ask_id):
    """What send_asked said it waits for: still (202), or its answer."""
    a = self.hub.asked(ask_id)
    if a is None:  # (not the 404 of an answer)
      return self.send_json({"error": "Not known: shipyard was restarted meanwhile?", "ask_gone": True}, 404)
    if not a.done.is_set():
      return self.send_json(a.said(), 202)
    self.send_body(a.data, "application/json", "no-store", code=a.status)

  def machine_of(self, table, row_id) -> str | None:
    """The machine of a run or build (None: there is none such: its route says so)."""
    rows = self.hub.q(f"SELECT {'target' if table == 'runs' else 'machine'} AS m FROM {table} WHERE id=?", (int(row_id),))
    return base_of(rows[0]["m"]) if rows else None

  def kept_how(self, arg) -> dict:
    kept = arg.get("kept") == "1"
    return {"now": not kept or arg.get("now") == "1", "wait": self.hub.WAIT if kept else None}

  @staticmethod
  def kept_headers(at, working) -> dict:
    return {"X-Shipyard-At": f"{at:.3f}", **({"X-Shipyard-Working": "1"} if working else {})}

  def get_state(self, arg):
    """The page's state. light=1 (the page): without the matrix and the list of builds (get_matrix), which it asks for when
    builds_stamp or config_mtime says they changed. Both are read before the matrix: what changes while it is made (a code
    deleted: still there in all of it) is seen the next time."""
    y = self.hub
    with contextlib.suppress(ValueError):
      y.config()
    mtime = y.config_mtime()  # (changed: an open editor of the configuration loaded again)
    with y.one_answer():
      out = self.state(y, arg)
    if arg.get("light") == "1":
      out["light"] = True
    else:
      a, _ = y.answer(*self.matrix_of(arg), now=True)
      if a.error is not None:
        raise a.error.with_traceback(None)
      out.update(json.loads(a.data))
    self.send_json({**out, "config_mtime": mtime})

  def get_matrix(self, arg):
    """What is built where, and the last builds (limit: how many, Recent's 'older builds' asks for more)."""
    self.send_kept(arg, *self.matrix_of(arg))

  def matrix_of(self, arg) -> tuple:
    y, limit = self.hub, max(1, min(int(arg.get("limit", 50)), 1000))

    def matrix():
      y.partly()  # (a clone on a disk that hangs: the others' cells)
      try:
        out = y.matrix()
      except ValueError as e:
        y.good_for(y.GOOD_ERROR)
        out = {"machines": [], "rows": [], "titles": {"machines": {}, "codes": {}}, "config_error": str(e)}
      out["builds"] = [dict(brief(b), code=b["code"], machine=b["machine"], variant=b["variant"], progress=y.progress_of(b))
                       for b in y.q(f"SELECT {', '.join(AllJobs.LISTED)} FROM builds ORDER BY id DESC LIMIT ?", (limit,))]
      return out
    return f"matrix::{limit}", matrix

  def state(self, y, arg) -> dict:
    b = y.one("SELECT MAX(id) AS id, MAX(finished) AS f FROM builds")
    out = {"version": y.version, "config_path": str(y.config_path), "home": str(Path.home()), "connections": y.connections(),
           "token": bool(self.server.token), "public": bool(self.server.public),  # (the header: a 'no token' chip)
           "builds_stamp": f"{b['id'] or 0}:{b['f'] or 0}"}  # (one added, one ended)
    try:
      out.update(titles=y.config().titles(), config_error=None)
    except ValueError as e:
      out.update(titles={"machines": {}, "codes": {}}, config_error=str(e))
    out["activity"] = self.activity(arg)
    out["unread"] = y.unread()  # (beside each study, machine and code)
    out["events"] = {"newest": y.one("SELECT MAX(id) AS n FROM events")["n"] or 0, "left_off": int(y.setting("events_seen") or 0)}
    out["attention"] = y.attention_brief()  # (the number beside Activity, the red badges)
    return out

  def activity(self, arg) -> dict:
    """What runs, and what finished since it was looked at: when, the server's (seen_times); a page of before sends its own
    (seen: {study: time})."""
    if "seen" not in arg:
      return self.hub.activity()
    try:
      seen = json.loads(arg.get("seen") or "{}")
    except ValueError:
      seen = {}
    return self.hub.activity(seen if isinstance(seen, dict) else {})

  def get_counts(self, arg):
    """What the page's title counts (a hidden page asks once a minute): the state's activity, and the newest finished job
    of each cell of its matrix; for its notifications the state's events (newest) and attention (n, stamp). From the
    database and what is kept alone: no machine and no clone is asked, nothing rendered."""
    y, a = self.hub, self.hub.attention_brief()
    self.send_json({"activity": self.activity(arg), "ended": y.ended(), "events": {"newest": y.one("SELECT MAX(id) AS n FROM events")["n"] or 0},
                    "attention": {"n": a["n"], "stamp": a["stamp"]}})

  def get_active(self, arg):
    """What is under way, each run with its study, each build, each batch with a run under way (Activity's Under way now):
    from the database alone."""
    self.send_json(self.hub.under_way())

  def get_activity(self, arg):
    """The event log (events.py), newest first: since, before (an id or a time), kind and subject, who, group (change,
    action, outcome; several: by commas), limit."""
    keys = ("since", "before", "kind", "subject", "who", "group", "limit")
    self.send_json(self.hub.events_of(**{k: arg[k] for k in keys if arg.get(k) not in (None, "")}))

  def post_activity_seen(self, arg):
    """Seen up to id (none: the newest): the whole log (Mark all as seen), or of one study, machine or code ({study: NAME}, …:
    its Runs view or its editor shown in a page)."""
    kind = next((k for k in ("study", "machine", "code") if arg.get(k) not in (None, "")), None)
    self.send_json(self.hub.events_mark(arg.get("id"), kind, arg.get(kind) if kind else None))

  def get_attention(self, arg):
    """Needs attention (attention.py); dismissed=1: those dismissed too (each with dismissed true)."""
    self.send_json(self.hub.attention(arg.get("dismissed") == "1"))

  def post_attention_dismiss(self, arg):  # ({item, sig}: hidden while its sig is that)
    self.send_json(self.hub.dismiss(arg.get("item"), arg.get("sig")))

  def post_attention_undismiss(self, arg):  # ({item}: shown again; none: all)
    self.send_json(self.hub.undismiss(arg.get("item") or None))

  def post_activity_looked(self, arg):
    """Batches and builds looked at ({batches: [ids], builds: [ids]}; off: not any more): a study's Runs view shown with them in
    sight, a build's log, Open of an item."""
    self.send_json(self.hub.looked_at(arg.get("batches") or (), arg.get("builds") or (), bool(arg.get("off"))))

  def get_events(self, arg):
    """Server-sent events: the version whenever it changes (the page then fetches what it shows), at most about
    four times a second; a comment every 15 seconds without one keeps the connection (and a proxy) open. The
    first one comes at once: what changed while the page was not connected."""
    y, version = self.hub, None
    self.send_response(200)
    self.send_header("Content-Type", "text/event-stream")
    self.send_header("Cache-Control", "no-store")
    self.send_header("X-Accel-Buffering", "no")  # (nginx: do not hold it back)
    self.end_headers()
    self.close_connection = True
    while True:
      v = y.wait_change(version, 15)
      if v == version:
        self.wfile.write(b": still here\n\n")
      else:
        time.sleep(0.25)  # (a burst of changes: one event)
        version = y.version
        self.wfile.write(f"data: {version}\n\n".encode())
      self.wfile.flush()

  def get_build(self, arg, bid):
    b = self.hub.one("SELECT * FROM builds WHERE id=?", (int(bid),), f"No build {bid}")
    b["after"], b["deps"] = json.loads(b["after"] or "[]"), json.loads(b["deps"] or "{}")
    f = self.hub.logs / f"{b['id']}.log"
    b["log_file"] = str(f.absolute()) if f.exists() else None  # (here, once it ended)
    b["settings"] = self.hub.build_settings_view(b)  # (the versions of the code, machine, … it was made from)
    self.send_json(b)

  def get_diagnostics(self, arg, bid):
    self.send_json(self.hub.diagnostics(int(bid)) or {"items": [], "running": True})

  def get_config_log(self, arg, bid):
    self.send_json(self.hub.config_log(int(bid)))

  def get_log(self, arg, bid):
    def log_():
      text, offset, state, size = self.hub.read_log(int(bid), int(arg.get("offset", 0)), arg.get("part"))
      return {"text": text, "offset": offset, "state": state, "size": size}
    running = not arg.get("part") and self.hub.q("SELECT 1 FROM builds WHERE id=? AND state='running'", (int(bid),))  # (read on its machine)
    if not running:
      return self.send_json(log_())
    self.send_asked(arg, "the build's log", self.machine_of("builds", bid), log_)

  def get_log_text(self, arg, bid):  # (as text, for another tab, a download or curl)
    part = arg.get("part")
    self.send_body(self.hub.log_bytes(int(bid), part), "text/plain; charset=utf-8", "no-store",
                   name=f"build-{int(bid)}{'-' + part if part else ''}.log")

  def get_stale(self, arg):  # (why a build is stale: what changed)
    key = (arg["code"], arg["machine"], arg.get("variant") or "default")
    with self.hub.one_answer():
      if key[0] not in self.hub.config().codes:  # (deleted since)
        raise NotFound(f"No code {key[0]!r}")
      out = self.hub.stale_detail(*key)
    self.send_json(out)

  def get_cell(self, arg):
    with self.hub.one_answer():
      out = self.cell_view(arg)
    self.send_json(out)

  def cell_view(self, arg) -> dict:
    key = (arg["code"], arg["machine"], arg.get("variant", "default"))
    cfg = self.hub.config()  # (a broken configuration: a 400)
    try:
      cfg.check_cell(*key)
      gone = None
    except ValueError as e:  # (no such code, machine or variant, or not built there: its builds only, if any)
      gone = str(e)
    builds = self.hub.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? ORDER BY id DESC LIMIT 30", key)

    def builds_view(rows):
      return [dict(brief(b), progress=self.hub.progress_of(b), sections=list(self.hub.sections_of(b) or {}),
                   config_log=(self.hub.logs / f"{b['id']}.config.log").exists())  # (autotools: its configure's)
              for b in rows]
    if gone:
      if not builds:
        raise NotFound(gone)
      return {"cell": None, "gone": gone, "error": gone, "preview": None, "remote": {"kind": "none"}, "builds": builds_view(builds)}
    try:
      r = self.hub.render(*key, explain=True)
      self.hub.explain_cache(r["explain"], *key)
      preview, error = {k: r[k] for k in ("env_sh", "configure_sh", "build_sh", "install_sh", "test_sh", "test_wrapper",
                                          "wrapper", "needs", "recipe", "requires_env", "build_target", "test_target", "explain",
                                          "targets", "targets_from", "targets_table", "install_target")}, None
      code = cfg.codes[key[0]]
      try:
        found = project_targets(code["path"], r["commands"])
      except Exception as e:
        found = {"make": [], "cmake": [], "files": [], "error": str(e)}
      preview["restrict"] = {k: preview.pop(k) for k in ("targets", "targets_from", "targets_table", "install_target")}  # (what it builds only)
      preview["targets"] = {"configured": configured_targets(code), **found}
      ok = self.hub.built(*key)
      failed = [t["name"] for t in ((self.hub.tests_of(ok["id"]) or {}).get("failed_tests") or [])] if ok else []
      preview["listing"], preview["lists"] = self.hub.listing(*key), sorted(r["lists_sh"])
      preview["tests"] = {"configured": code.get("test_targets", []), "failed": failed, "ctest": found.get("tests", [])}
    except ValueError as e:
      preview, error = None, str(e)
    try:
      remote = self.hub.remote_info(key[0], key[2], detail=True)
    except Exception as e:
      remote = {"kind": "none", "why": str(e)}
    return {"cell": self.hub.cell(*key), "remote": remote, "builds": builds_view(builds), "preview": preview, "error": error}

  def post_build(self, arg):
    specs = [(s["code"], s["machine"], s.get("variant", "default")) for s in arg.get("builds", [])]
    self.send_json({"ids": self.hub.request(specs, bool(arg.get("deps", True)), bool(arg.get("reconfigure")),
                                            2 if arg.get("clean") == "install" else int(bool(arg.get("clean"))), bool(arg.get("tests")))})

  def post_stage(self, arg):
    specs = [(s["code"], s["machine"], s.get("variant", "default")) for s in arg.get("builds", [])]
    self.send_json({"ids": self.hub.request_stage(specs, arg.get("stage"), arg.get("target") or None, bool(arg.get("install")))})

  def post_test(self, arg):
    specs = [(s["code"], s["machine"], s.get("variant", "default")) for s in arg.get("builds", [])]
    self.send_json({"ids": self.hub.request_tests(specs, arg.get("target") or None)})

  def post_cancel(self, arg, bid):
    self.send_asked(arg, "Cancel", self.machine_of("builds", bid), lambda: nothing(self.hub.cancel(int(bid))))

  def post_list(self, arg):  # (the targets and tests of a build, as its list_targets and list_tests print them)
    self.send_asked(arg, "List", base_of(arg["machine"]), lambda: self.hub.list_names(arg["code"], arg["machine"], arg.get("variant", "default")))

  def post_check(self, arg):
    self.send_asked(arg, "Check", base_of(arg["machine"]), lambda: self.hub.check(arg["code"], arg["machine"], arg.get("variant", "default")))

  def post_remotes_check(self, arg):  # (the codes' remotes: git, maybe over the network)
    self.send_asked(arg, "the remotes", None, lambda: {"results": self.hub.check_remotes(arg.get("codes") or None)})

  def post_remote_fetch(self, arg):
    self.send_asked(arg, "Fetch", None, lambda: {"remote": self.hub.fetch_remote(arg["code"], arg.get("variant", "default"))})

  def get_config(self, arg):
    mtime = self.hub.config_mtime()  # (before it is read: a change meanwhile is seen as one)
    with self.hub.one_answer():
      out = self.hub.config_view()
    self.send_json({**out, "home": str(Path.home()), "config_mtime": mtime})  # (a view opened directly: before /api/state)

  def post_config_create(self, arg, kind):
    self.send_json(self.hub.save_entity(kind, None, form=arg.get("form"), raw=arg.get("raw"), create=True,
                                        restore=arg.get("restore") or None, restore_of=arg.get("restore_of") or None,
                                        note=arg.get("note")))

  def post_config_save(self, arg, kind, name):  # (renames: of the form, or of the form carried into the TOML)
    self.send_json(self.hub.save_entity(kind, name, form=arg.get("form"), raw=arg.get("raw"),
                                        renames=arg.get("renames") or (arg.get("form") or {}).get("renames"), restore=arg.get("restore") or None,
                                        base=arg.get("base") or None, force=bool(arg.get("force")), note=arg.get("note")))

  def post_cmake_cache(self, arg):
    """Read CMake's cache in a build's directory on the machine now."""
    def read():
      r = self.hub.read_cmake_cache(arg["code"], arg["machine"], arg.get("variant", "default"))
      return {"at": r["at"], "build": r["build"], "entries": len(r["entries"])}
    self.send_asked(arg, "CMake's cache", base_of(arg["machine"]), read)

  def get_project_names(self, arg):  # (a code not saved yet: of its path)
    self.send_json(self.hub.project_names(arg.get("code") or None, arg.get("system"), arg.get("path")))

  def get_path_check(self, arg):  # (a code's path on this computer: there, a clone, its build system; reads only)
    self.send_json(path_check(arg.get("path", "")))

  @shows
  def post_config_explain(self, arg):
    """How the commands of a build of a code would come about with the form (or TOML) as it is, not saved."""
    self.send_json(self.hub.config_explain(arg.get("name") or None, form=arg.get("form"), raw=arg.get("raw"),
                                           want={"machine": arg.get("machine"), "variant": arg.get("variant")}))

  @shows
  def post_config_draft(self, arg, kind):
    """The form (or TOML) as Save would check and write it, nothing written: the Summary (config_draft)."""
    self.send_json(self.hub.config_draft(kind, arg.get("orig") or None, form=arg.get("form"), raw=arg.get("raw"),
                                         renames=arg.get("renames") or (arg.get("form") or {}).get("renames"), base=arg.get("base"),
                                         restore_of=arg.get("restore_of") or None))

  def post_config_delete(self, arg, kind, name):
    self.send_json(self.hub.delete_entity(kind, name))

  def post_renamed_hint(self, arg, kind, name):  # (the banner of one renamed by hand, as it seems: dismissed)
    self.hub.set_setting(f"renamed_hint:{kind}:{name}", "1")
    self.send_json({"ok": True})

  def get_history(self, arg, kind, name):  # (the versions of a machine, code or study)
    self.send_json(self.hub.history(kind, name))

  def get_history_diff(self, arg, kind, name, n):
    self.send_json(self.hub.history_diff(kind, name, int(n), arg.get("against") or "prev"))

  def get_history_restore(self, arg, kind, name, n):
    self.send_json(self.hub.history_restore(kind, name, int(n)))

  def post_version_name(self, arg, name, n):  # (a name for a study's version; empty: none)
    self.send_json(self.hub.name_version(name, int(n), arg.get("name")))

  def post_machine_test(self, arg, name):  # (the form or TOML as edited, not saved: a new one's, _new; background: its state, GET follows it)
    kw = {"form": arg.get("form"), "raw": arg.get("raw"), "renames": arg.get("renames") or (arg.get("form") or {}).get("renames")}
    if arg.get("background"):
      return self.send_json(self.hub.test_start(name, key=arg.get("key"), **kw))
    self.send_json(self.hub.test_machine(None if name == "_new" else name, **kw))  # (a page of before: waited for)

  def get_machine_test(self, arg, name):
    self.send_json(self.hub.test_state(name, arg.get("key")))

  def post_machine_test_cancel(self, arg, name):
    self.send_json(self.hub.test_cancel(name, arg.get("key")))

  def post_machines_test(self, arg):  # (Test all: the saved settings of all machines or {names}, in the background; not those not connected)
    self.send_json(self.hub.test_all(arg.get("names") or None))

  def get_machines_test(self, arg):  # (each machine's test as the list shows it; no machine asked)
    self.send_json(self.hub.tests_all())

  def get_cleanups(self, arg):  # (every machine's clean-up, in one; no machine asked)
    self.send_json(self.hub.cleanups())

  def post_cleanup_look(self, arg):  # (Look: {names} or all, in the background; not those not connected)
    self.send_json(self.hub.cleanup_look_all(arg.get("names") or None, int(arg.get("days", 30))))

  def post_orphans(self, arg, name):  # (the clean-up: in the background; its state, as get_cleanup)
    self.send_json(self.hub.cleanup_look(name, int(arg.get("days", 30))))

  def post_prune(self, arg, name):
    self.send_json(self.hub.cleanup_remove(name, arg.get("items") or [], int(arg.get("days", 30))))

  def get_cleanup(self, arg, name):
    self.send_json(self.hub.cleanup_state(name))

  def post_cleanup_cancel(self, arg, name):
    self.send_json(self.hub.cleanup_cancel(name))

  def post_cleanup_close(self, arg, name):
    self.send_json(self.hub.cleanup_close(name))

  def refs_of(self, path) -> dict:  # (refs: the names, ref_kinds: [name, branch | origin | tag])
    rk = self.hub.clone_look("refs", (clone_root(path),))
    return {"refs": [n for n, _ in rk], "ref_kinds": rk}

  def targets_found(self, code, c) -> dict:
    """The targets of a code beyond those its configuration names: what list_targets printed in its build directories (any
    machine, newest first), and what its Makefiles and CMake files declare."""
    listed = []
    for row in self.hub.q("SELECT targets FROM listings WHERE code=? AND targets IS NOT NULL ORDER BY at DESC", (code,)):
      listed += [t for t in json.loads(row["targets"]) if t not in listed]
    commands = [str(c.get("build_target") or c.get("build") or "")]
    src = self.hub.clone_look("targets", (clone_root(c["path"]), tuple(commands)))
    return {"listed": listed[:3000], "make": src.get("make", []), "cmake": src.get("cmake", [])}

  def get_instances(self, arg):
    self.send_json({"instances": self.hub.instances(arg["code"], arg["machine"], arg.get("variant", "default"))})

  def post_connection(self, arg, name, action):
    self.send_asked(arg, action.capitalize(), base_of(name), lambda: {"output": self.hub.connection(name, action)})


Handler.PUBLIC = [
  ("GET", r"/static/([\w-]+)/((?:[\w-]+/)*[\w-]+\.(?:js|css))", Handler.get_static),
]
Handler.ROUTES = [
  ("GET", r"/", Handler.page),
  ("GET", r"/api/state", Handler.get_state),
  ("GET", r"/api/matrix", Handler.get_matrix),
  ("GET", r"/api/counts", Handler.get_counts),
  ("GET", r"/api/active", Handler.get_active),
  ("GET", r"/api/events", Handler.get_events),
  ("GET", r"/api/activity", Handler.get_activity),
  ("POST", r"/api/activity/seen", Handler.post_activity_seen),
  ("POST", r"/api/activity/looked", Handler.post_activity_looked),
  ("GET", r"/api/attention", Handler.get_attention),
  ("POST", r"/api/attention/dismiss", Handler.post_attention_dismiss),
  ("POST", r"/api/attention/undismiss", Handler.post_attention_undismiss),
  ("GET", r"/api/ask/(\w+)", Handler.get_ask),
  ("GET", r"/api/build/(\d+)", Handler.get_build),
  ("GET", r"/api/build/(\d+)/log", Handler.get_log),
  ("GET", r"/api/build/(\d+)/log\.txt", Handler.get_log_text),
  ("GET", r"/api/build/(\d+)/config_log", Handler.get_config_log),
  ("GET", r"/api/build/(\d+)/diagnostics", Handler.get_diagnostics),
  ("GET", r"/api/cell", Handler.get_cell),
  ("GET", r"/api/stale", Handler.get_stale),
  ("POST", r"/api/build", Handler.post_build),
  ("POST", r"/api/test", Handler.post_test),
  ("POST", r"/api/stage", Handler.post_stage),
  ("POST", r"/api/build/(\d+)/cancel", Handler.post_cancel),
  ("POST", r"/api/check", Handler.post_check),
  ("POST", r"/api/list", Handler.post_list),
  ("POST", r"/api/remotes/check", Handler.post_remotes_check),
  ("POST", r"/api/remote/fetch", Handler.post_remote_fetch),
  ("POST", r"/api/machine/([^/]+)/(connect|disconnect|reconnect)", Handler.post_connection),
  ("POST", r"/api/machine/([^/]+)/test", Handler.post_machine_test),
  ("GET", r"/api/machine/([^/]+)/test", Handler.get_machine_test),
  ("POST", r"/api/machine/([^/]+)/test/cancel", Handler.post_machine_test_cancel),
  ("POST", r"/api/machines/test", Handler.post_machines_test),
  ("GET", r"/api/machines/test", Handler.get_machines_test),
  ("GET", r"/api/cleanup", Handler.get_cleanups),
  ("POST", r"/api/cleanup/look", Handler.post_cleanup_look),
  ("POST", r"/api/machine/([^/]+)/orphans", Handler.post_orphans),
  ("POST", r"/api/machine/([^/]+)/prune", Handler.post_prune),
  ("GET", r"/api/machine/([^/]+)/cleanup", Handler.get_cleanup),
  ("POST", r"/api/machine/([^/]+)/cleanup/cancel", Handler.post_cleanup_cancel),
  ("POST", r"/api/machine/([^/]+)/cleanup/close", Handler.post_cleanup_close),
  ("GET", r"/api/studies", Handler.get_studies),
  ("POST", r"/api/studies", Handler.post_study_create),
  ("POST", r"/api/studies/glob", Handler.post_studies_glob),
  ("POST", r"/api/studies/preview", Handler.post_study_preview),
  ("POST", r"/api/studies/check", Handler.post_study_check),
  ("POST", r"/api/studies/test", Handler.post_study_test),
  ("POST", r"/api/studies/extract", Handler.post_study_extract),
  ("POST", r"/api/studies/profile-check", Handler.post_study_profile_check),
  ("POST", r"/api/studies/source-preview", Handler.post_study_source_preview),
  ("POST", r"/api/studies/source-files", Handler.post_source_files),
  ("POST", r"/api/studies/source-file", Handler.post_source_file),
  ("POST", r"/api/studies/patch-diff", Handler.post_patch_diff),
  ("POST", r"/api/studies/programs", Handler.post_study_programs),
  ("POST", r"/api/studies/builds", Handler.post_study_builds),
  ("POST", r"/api/studies/build", Handler.post_study_build),
  ("GET", r"/api/study/([\w.-]+)", Handler.get_study),
  ("GET", r"/api/study/([\w.-]+)/head", Handler.get_study_head),
  ("GET", r"/api/study/([\w.-]+)/form", Handler.get_study_form),
  ("POST", r"/api/study/([\w.-]+)/form", Handler.post_study_form),
  ("POST", r"/api/study/([\w.-]+)/toml", Handler.post_study_toml),
  ("POST", r"/api/study/([\w.-]+)/delete", Handler.post_study_delete),
  ("GET", r"/api/study/([\w.-]+)/convert", Handler.get_study_convert),
  ("POST", r"/api/study/([\w.-]+)/convert", Handler.post_study_convert),
  ("GET", r"/api/study/([\w.-]+)/copy", Handler.get_study_copy),
  ("POST", r"/api/study/([\w.-]+)/copy", Handler.post_study_copy),
  ("POST", r"/api/study/([\w.-]+)/submit", Handler.post_study_submit),
  ("POST", r"/api/study/([\w.-]+)/shared", Handler.post_study_shared),
  ("POST", r"/api/study/([\w.-]+)/never", Handler.post_study_never),
  ("POST", r"/api/study/([\w.-]+)/runs", Handler.post_study_runs),
  ("POST", r"/api/study/([\w.-]+)/dont_count", Handler.post_study_dont_count),
  ("POST", r"/api/study/([\w.-]+)/fetch", Handler.post_study_fetch),
  ("POST", r"/api/study/([\w.-]+)/fetch/look", Handler.post_study_fetch_look),
  ("POST", r"/api/study/([\w.-]+)/assume", Handler.post_study_assume),
  ("POST", r"/api/study/([\w.-]+)/outdated", Handler.post_study_outdated),
  ("POST", r"/api/study/([\w.-]+)/accept", Handler.post_study_accept),
  ("GET", r"/api/study/([\w.-]+)/batches", Handler.get_study_batches),
  ("POST", r"/api/study/([\w.-]+)/batches", Handler.post_study_batches),
  ("POST", r"/api/study/([\w.-]+)/cancel", Handler.post_study_cancel),
  ("POST", r"/api/study/([\w.-]+)/build", Handler.post_study_build_runs),
  ("GET", r"/api/study/([\w.-]+)/verify", Handler.get_study_verify),
  ("POST", r"/api/study/([\w.-]+)/verify", Handler.post_study_verify),
  ("POST", r"/api/study/([\w.-]+)/process", Handler.post_study_process),
  ("POST", r"/api/study/([\w.-]+)/outputs", Handler.post_study_outputs),
  ("GET", r"/api/study/([\w.-]+)/captured", Handler.get_study_captured),
  ("POST", r"/api/study/([\w.-]+)/post", Handler.post_study_post_save),
  ("POST", r"/api/study/([\w.-]+)/plots", Handler.post_study_plots),
  ("GET", r"/api/study/([\w.-]+)/download/(results\.csv|summary\.csv|results\.zip)", Handler.get_study_download),
  ("GET", r"/api/study/([\w.-]+)/results", Handler.get_study_results),
  ("GET", r"/api/study/([\w.-]+)/selections", Handler.get_study_selections),
  ("POST", r"/api/study/([\w.-]+)/selections", Handler.post_study_selections),
  ("POST", r"/api/study/([\w.-]+)/poll", Handler.post_study_poll),
  ("GET", r"/api/run/(\d+)", Handler.get_run),
  ("GET", r"/api/run/(\d+)/log", Handler.get_run_log),
  ("GET", r"/api/run/(\d+)/history", Handler.get_run_history),
  ("GET", r"/api/run/(\d+)/steps", Handler.get_run_steps),
  ("POST", r"/api/run/(\d+)/steps", Handler.post_run_steps),
  ("GET", r"/api/run/(\d+)/errors", Handler.get_run_errors),
  ("GET", r"/api/run/(\d+)/ls", Handler.get_run_ls),
  ("GET", r"/api/run/(\d+)/outdated", Handler.get_run_outdated),
  ("GET", r"/api/run/(\d+)/file", Handler.get_run_file),
  ("GET", r"/api/run/(\d+)/download", Handler.get_run_download),
  ("POST", r"/api/run/(\d+)/reset", Handler.post_run_reset),
  ("GET", r"/api/instances", Handler.get_instances),
  ("GET", r"/api/config", Handler.get_config),
  ("GET", r"/api/history/(machines|codes|studies)/([\w.~-]+)", Handler.get_history),
  ("GET", r"/api/history/(machines|codes|studies)/([\w.~-]+)/(\d+)/diff", Handler.get_history_diff),
  ("GET", r"/api/history/(machines|codes|studies)/([\w.~-]+)/(\d+)/restore", Handler.get_history_restore),
  ("POST", r"/api/history/studies/([\w.~-]+)/(\d+)/name", Handler.post_version_name),
  ("POST", r"/api/config/explain", Handler.post_config_explain),
  ("POST", r"/api/cmake-cache", Handler.post_cmake_cache),
  ("GET", r"/api/project-names", Handler.get_project_names),
  ("GET", r"/api/path-check", Handler.get_path_check),
  ("POST", r"/api/config-draft/(machines|codes)", Handler.post_config_draft),
  ("POST", r"/api/config/(machines|codes)", Handler.post_config_create),
  ("POST", r"/api/config/(machines|codes)/([\w-]+)", Handler.post_config_save),
  ("POST", r"/api/config/(machines|codes)/([\w-]+)/delete", Handler.post_config_delete),
  ("POST", r"/api/config/(machines|codes)/([\w-]+)/renamed-hint", Handler.post_renamed_hint),
  *POINTS_ROUTES,
]
Handler.ROUTES = [(m, pattern, shows(fn) if m == "GET" else fn) for m, pattern, fn in Handler.ROUTES]
