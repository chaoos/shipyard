"""The web server: the routes of the studies and their runs (a part of Handler)."""

from __future__ import annotations
import contextlib
import functools
import json
import logging
import mimetypes
import re
import zipfile

from .buildsys import configured_targets
from .hub import NotFound
from .names import base_of


def repin_arg(x):
  """repin: true (all the study's pins), a list of them (CODE:VARIANT[@REF]), or none."""
  return [str(k) for k in x] if isinstance(x, list) else bool(x)


def nothing(_) -> dict:
  """The answer of an action that says nothing (what it returns is not for the page)."""
  return {}


def shows(fn):
  """What only shows (each GET, and a POST that is a form's preview): it waits for no Submit and no Save under way (yard.py
  showing)."""
  @functools.wraps(fn)
  def wrapped(self, *args):
    with self.hub.showing():
      return fn(self, *args)
  return wrapped


class StudyRoutes:
  """Handler: the studies, their runs."""

  def get_studies(self, arg):
    """The studies: what they are, and (a kept answer each: one unknown yet, kept=1: counts and done None) what their runs
    are like. working: what is as of before."""
    y, how = self.hub, self.kept_how(arg)

    def view():
      y.partly()  # (a clone on a disk that hangs: its branches and targets come later)
      return self.studies_view(y)
    a, working = y.answer("studies", view, **how)
    if a is None:
      return self.send_json({"working": True}, 202)
    if a.error is not None:
      raise a.error.with_traceback(None)
    out, at = {**json.loads(a.data), **({"working": True} if working else {})}, a.at
    asks = {f"summary:{x['name']}": lambda n=x["name"]: y.study_summary(y.study(n)) for x in out["studies"] if not x["error"]}
    got = y.answers(asks, how["now"], how["wait"] if how["now"] else y.QUICK)
    for x in out["studies"]:
      if x["error"]:
        continue
      b, busy = got[f"summary:{x['name']}"]
      x.update(json.loads(b.data) if b and b.error is None else {"counts": None, "done": None}, **({"working": True} if busy else {}))
      at, working = min(at, b.at) if b else at, working or busy
    self.send_json(out, headers=self.kept_headers(at, working))

  def studies_view(self, y) -> dict:
    out = {"studies": y.study_list(brief=True), "locations": [], "codes": {}, "deleted": y.history_deleted(("studies",))}
    try:
      cfg = y.config()
      out["locations"] = y.study_locations()
      out["codes"] = {c: {"variants": {v: cfg.machines_of(c, v) for v in cfg.variants(c)},
                          "build_targets": configured_targets(cfg.codes[c]),
                          "targets": cfg.codes[c].get("targets") or [],  # (what it builds only, the code's own: a study's replace them)
                          "build_target": cfg.codes[c].get("build_system", "custom") != "custom" or any(l.get("build_target") for l in [cfg.codes[c], *cfg.codes[c].get("variants", {}).values(),
                                                                             *cfg.codes[c].get("on", {}).values()]),
                          **self.refs_of(cfg.codes[c]["path"]),
                          "targets_found": self.targets_found(c, cfg.codes[c])} for c in cfg.codes}
      out["machines"] = {m: cfg.target_names(m) for m in cfg.machines}
      out["titles"], out["order"] = cfg.titles(), {"machines": list(cfg.machines), "codes": list(cfg.codes)}  # (JSON puts number keys first)
      out["config_path"] = str(y.config_path)
    except ValueError as e:
      out["config_error"] = str(e)
    return out

  def post_study_create(self, arg):
    self.send_json(self.hub.save_study(None, arg.get("form") or {}, arg.get("location"), restore=arg.get("restore") or None,
                                       restore_of=arg.get("restore_of") or None))

  @shows
  def post_study_preview(self, arg):
    self.send_json(self.hub.study_preview(arg.get("name") or None, arg.get("form") or {}, arg.get("location"), arg.get("pick")))

  @shows
  def post_study_check(self, arg):  # (the form, or its study.toml as typed: raw, checked as Save would)
    raw = arg.get("raw")
    self.send_json(self.hub.study_check(arg.get("name") or None, None if raw is not None else arg.get("form") or {},
                                        None if raw is None else str(raw), arg.get("location"), arg.get("base")))

  @shows
  def post_study_extract(self, arg):
    self.send_json(self.hub.try_extract(arg.get("name") or None, arg.get("form") or {}, arg.get("run"), arg.get("sample")))

  @shows
  def post_study_profile_check(self, arg):
    self.send_json(self.hub.profile_check(arg.get("name") or None, arg.get("form") or {}, arg.get("location"), int(arg.get("job") or 0)))

  @shows
  def post_study_builds(self, arg):
    self.send_json(self.hub.study_builds(arg.get("name") or None, arg.get("form") or {}, arg.get("location")))

  def post_study_build(self, arg):
    self.send_json(self.hub.build_study(arg.get("name") or None, arg.get("form") or {}, arg.get("location"), arg.get("only")))

  @shows
  def post_study_programs(self, arg):
    self.send_asked(arg, "the programs", None, lambda: self.hub.build_programs(arg.get("name") or None, arg.get("form") or {}, arg.get("location"), arg.get("pick"), arg.get("build")))

  @shows
  def post_study_source_preview(self, arg):
    self.send_json(self.hub.source_preview(arg.get("name") or None, arg.get("form") or {}, arg.get("location"), arg.get("pick")))

  @shows
  def post_source_files(self, arg):  # (tab Patch: the files of the source it is made on)
    self.send_json(self.hub.source_files(arg.get("name") or None, arg.get("form") or {}))

  @shows
  def post_source_file(self, arg):  # (a file of it to edit, with the study's patch of it)
    self.send_json(self.hub.source_file(arg.get("name") or None, arg.get("form") or {}, arg.get("file"), arg.get("diff")))

  @shows
  def post_patch_diff(self, arg):  # (an edited file: its diff)
    self.send_json(self.hub.patch_diff(arg.get("name") or None, arg.get("form") or {}, arg.get("file"), arg.get("text") or ""))

  def post_study_test(self, arg):
    self.send_asked(arg, "Test", None, lambda: self.hub.test_study_script(arg.get("name") or None, arg.get("form") or {}, arg.get("location"), arg.get("pick")))

  def post_studies_glob(self, arg):
    self.send_json(self.hub.add_studies_glob(arg.get("glob", "")))

  def get_study_form(self, arg, name):
    self.send_json(self.hub.study_form(name))

  def post_study_form(self, arg, name):
    self.send_json(self.hub.save_study(name, arg.get("form") or {}, restore=arg.get("restore") or None,
                                       base=arg.get("base") or None, force=bool(arg.get("force")),
                                       had=arg.get("had") or None, renamed=arg.get("renamed") or None))

  def post_study_toml(self, arg, name):
    self.send_json(self.hub.save_study_raw(name, arg.get("raw"), restore=arg.get("restore") or None,
                                           base=arg.get("base") or None, force=bool(arg.get("force"))))

  def post_study_delete(self, arg, name):
    self.send_json(self.hub.delete_study(name))

  def get_study_convert(self, arg, name):  # (Convert…: what it would be as a study of data points, nothing written: study convert --show)
    self.send_json(self.hub.convert_to_points(name))

  def post_study_convert(self, arg, name):  # (Convert: backups, its runs as jobs and attempts, study.toml: study convert)
    self.send_json(self.hub.convert_to_points(name, write=True))

  def get_study_copy(self, arg, name):  # (what Copy… would copy, the next id of each location)
    self.send_json(self.hub.copy_look(name))

  def post_study_copy(self, arg, name):  # (a new study of its settings and pinned commits: {id?, title?, location?})
    self.send_json(self.hub.copy_study(name, arg.get("id") or None, arg.get("title") or None, arg.get("location") or None))

  def get_study_head(self, arg, name):  # (what it is and what is known of its runs: at once, its plan may take a while)
    with self.hub.one_answer():
      out = self.hub.study_head(name)
    self.send_json(out)

  def get_study(self, arg, name):
    y = self.hub

    def plan():
      try:
        return y.study_plan(name)
      except ValueError as e:
        y.good_for(y.GOOD_ERROR)
        return {"name": name, "error": str(e)}
    self.send_kept(arg, f"plan:{name}", plan)

  def get_study_download(self, arg, name, file):
    """The study's results.csv or summary.csv, as a file to save (STUDY-results.csv), or both with the files kept whole
    (results.zip); data: of this selection, worked out (else those of the results folder)."""
    data = arg.get("data")
    if data or file == "results.zip":
      r = self.hub.selection_results(name, data)
      of = f"{name}-" + (re.sub(r"[^\w.=+-]+", "-", r["name"] or r["data"]).strip("-")[:80] + "-" if data else "")
      texts = {"results.csv": r["csv"], "summary.csv": r["summary"]}
      if file == "results.zip":
        return self.send_zip(of + file, {k: t for k, t in texts.items() if t is not None}, r["files"])
      if texts[file] is None:
        raise NotFound(f"{name}: no {file}: the repeats are not combined (Post-process)")
      return self.send_text_file(of + file, texts[file])
    p = self.hub.study(name).results_dir / file
    if not p.is_file():
      raise NotFound(f"{name}: no {file} yet")
    self.send_path(p, "text/csv; charset=utf-8", name=f"{name}-{file}", attachment=True)

  def send_text_file(self, name, text):
    self.send_response(200)
    data = text.encode()
    self.send_header("Content-Type", "text/csv; charset=utf-8")
    self.send_header("Content-Length", str(len(data)))
    self.attachment(name)
    self.end_headers()
    self.wfile.write(data)

  def send_zip(self, name, texts, files):
    """A ZIP of texts ({name: text}) and files ({name: path}), written as it is sent (its length is not known before: the
    end of the connection is its end); a file gone meanwhile is left out."""
    self.close_connection = True
    self.send_response(200)
    self.send_header("Content-Type", "application/zip")
    self.send_header("Connection", "close")
    self.attachment(name)
    self.end_headers()
    try:
      with zipfile.ZipFile(self.wfile, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
        for k, t in texts.items():
          z.writestr(k, t)
        for k, f in files.items():
          with contextlib.suppress(FileNotFoundError, PermissionError):
            z.write(f, k)
    except (OSError, ValueError, RuntimeError, zipfile.LargeZipFile) as e:  # (the answer has begun: it ends here, no other; the ZIP is cut short)
      if not isinstance(e, (BrokenPipeError, ConnectionResetError)):
        logging.getLogger(self.server_version).exception(f"{self.path}: cut short")

  def attachment(self, name):
    self.disposition(name, attachment=True)
    self.send_header("Cache-Control", "no-cache")

  def get_study_results(self, arg, name):  # (the results of a selection, data: its rows as results.csv has them)
    def results():
      r = self.hub.selection_results(name, arg.get("data"))
      return {k: r[k] for k in ("data", "name", "said", "rows", "warm", "downloads")}
    self.send_kept(arg, f"results:{name}:{arg.get('data') or ''}", results)

  def get_study_selections(self, arg, name):
    self.send_json({"selections": self.hub.selections(self.hub.study(name))})

  def post_study_selections(self, arg, name):  # (one saved under a name: {name, data}; or deleted: {delete: its name})
    y = self.hub
    self.send_json({"selections": y.delete_selection(name, arg["delete"]) if arg.get("delete") else y.save_selection(name, arg.get("name"), arg.get("data"))})

  def post_study_submit(self, arg, name):
    self.send_json(self.hub.submit_study(name, arg.get("mode", "fill"), repin_arg(arg.get("repin")), arg.get("points") or None,
                                         arg.get("runs") or None, arg.get("on") or None, arg.get("batch") or None,
                                         arg.get("values") or None, arg.get("cells")))  # (cells: those chosen; [] none)

  def post_study_never(self, arg, name):  # (a rule of points never run: made from a run or a point ({run} or {target, point}), or {rule} checked (dry) or added;
    y = self.hub                            # of many: drafted from {cells, runs}, a rule per machine, {rules, cells} checked or added in one version)
    if isinstance(arg.get("rules"), list):
      return self.send_json(y.add_nevers(name, arg["rules"], bool(arg.get("dry")), arg.get("base") or None, bool(arg.get("force")), arg.get("cells")))
    if isinstance(arg.get("cells"), list):
      rules = y.never_drafts(name, arg["cells"], arg.get("runs") or [])
      return self.send_json({"rules": rules, **y.add_nevers(name, rules, dry=True, cells=arg["cells"])})
    if isinstance(arg.get("rule"), dict):
      return self.send_json(y.add_never(name, arg["rule"], bool(arg.get("dry")), arg.get("base") or None, bool(arg.get("force"))))
    rule = y.never_draft(name, arg.get("run"), arg.get("target"), arg.get("point"))
    self.send_json({"rule": rule, **y.add_never(name, rule, dry=True)})

  def get_study_verify(self, arg, name):  # (tab Verify: what is verified where; asks the machines nothing)
    on = [x for x in str(arg.get("on") or "").split(",") if x]
    self.send_kept(arg, f"verify:{name}:{','.join(on)}", lambda: self.hub.verify_state(name, on or None))

  def post_study_verify(self, arg, name):  # (verify the job scripts on the machines: env, programs, ldd; units: [[target, instance, code]])
    units = [list(x) for x in arg.get("units") or []] or None
    on = {base_of(str(x[0])) for x in units or []} | {base_of(str(x)) for x in arg.get("on") or []}
    self.send_asked(arg, "Verify", on.pop() if len(on) == 1 else None, lambda: self.hub.verify_study(name, arg.get("on") or None, units))

  def post_study_build_runs(self, arg, name):
    self.send_json(self.hub.build_runs(name, repin_arg(arg.get("repin")), arg.get("points") or None, arg.get("on") or None,
                                       [list(x) for x in arg.get("builds") or []] or None))

  @shows
  def post_study_process(self, arg, name):
    self.send_json(self.hub.process_preview(name, arg.get("post") or {}, arg.get("run"), arg.get("file"),
                                            bool(arg.get("all")), arg.get("rel") or None, arg.get("heads") or None,
                                            arg.get("target") or None, arg.get("reps") or None,
                                            arg.get("code") or None, bool(arg.get("outdated")), arg.get("data") or None,
                                            arg.get("sets") or None))

  def post_study_shared(self, arg, name):
    self.send_asked(arg, "the shared directories", None, lambda: self.hub.study_shared(name, arg.get("delete") or None))

  def get_study_captured(self, arg, name):
    self.send_kept(arg, f"captured:{name}", lambda: self.hub.captured_files(name))

  @shows
  def post_study_outputs(self, arg, name):
    out = lambda: self.hub.output_matches(name, arg.get("outputs") or [], bool(arg.get("remote")), arg.get("run"))  # noqa: E731
    if not arg.get("remote"):
      return self.send_json(out())
    self.send_asked(arg, "the run's files", self.machine_of("runs", arg["run"]) if arg.get("run") else None, out)

  def post_study_plots(self, arg, name):
    self.send_json(self.hub.save_plots(name, arg.get("plots") or [], arg.get("show_repeats")))

  def post_study_post_save(self, arg, name):
    self.send_json(self.hub.save_post(name, arg.get("post") or {}))

  def post_study_cancel(self, arg, name):
    ids = [int(x) for x in arg.get("ids") or []] or None
    self.send_asked(arg, "Cancel", self.machine_of("runs", ids[0]) if ids and len(ids) == 1 else None,
                    lambda: {"cancelled": self.hub.cancel_study(name, arg.get("points") or None, arg.get("on") or None, ids)})

  def post_study_runs(self, arg, name):  # (delete: [ids], those first; there false: not their directories on the machines; runs: [ids] listed, none: all; data: a selection)
    d = arg.get("delete")
    self.send_asked(arg, "Delete" if d else "the runs' directories", None, lambda: self.hub.runs_kept(
      name, [int(x) for x in d] if isinstance(d, list) else None, there=bool(arg.get("there", True)), data=arg.get("data"), ids=arg.get("runs")))

  def post_study_dont_count(self, arg, name):  # (runs: [[id, a point of it or null]]; off: not to count any more)
    self.send_json({"changed": self.hub.dont_count(name, arg.get("runs") or [], bool(arg.get("off", True)))})

  def post_study_fetch(self, arg, name):  # (the files completed runs miss, copied back in the background; runs: ids, null: all)
    self.send_json(self.hub.fetch_runs(name, arg.get("runs"), arg.get("batch")))

  @shows
  def post_study_fetch_look(self, arg, name):  # (what runs of a machine miss, what of it is there and Fetch would copy: only looked at)
    m = str(arg.get("machine") or "")
    self.send_asked(arg, "what is there", base_of(m), lambda: self.hub.fetch_missing(name, base_of(m), arg.get("runs") or []))

  def post_study_assume(self, arg, name):  # (what runs had of a value added since: {NAME: value, null: not known}; runs: ids, null: all that lack it)
    self.send_json(self.hub.assume(name, arg.get("values") or {}, arg.get("runs")))

  @shows
  def post_study_outdated(self, arg, name):  # (what changed since runs ran, those of the same change together; accepted: of those accepted)
    self.send_asked(arg, "what changed", None, lambda: self.hub.changes_of(name, arg.get("runs"), arg.get("batch"), bool(arg.get("accepted"))))

  def post_study_accept(self, arg, name):  # (Accept as current; changes: {run: the change as shown}; undo: not any more)
    self.send_asked(arg, "Accept", None, lambda: self.hub.accept(name, arg.get("runs"), arg.get("batch"), bool(arg.get("undo")), arg.get("changes")))

  def get_study_batches(self, arg, name):  # (its Tries and Runs, each with what it was of and how its runs are)
    self.send_kept(arg, f"batches:{name}", lambda: {"batches": self.hub.study_batches(name)})

  def post_study_batches(self, arg, name):  # (one's note, or whether it counts)
    self.send_json(self.hub.set_batch(name, int(arg.get("id") or 0), arg.get("note"), arg.get("counts")))

  def post_study_poll(self, arg, name):
    self.send_asked(arg, "⟳", None, lambda: nothing(self.hub.poll_runs(name)))

  def post_run_reset(self, arg, rid):
    self.send_asked(arg, "Delete", self.machine_of("runs", rid), lambda: self.hub.reset_run(int(rid)))

  def get_run(self, arg, rid):
    self.send_json(self.hub.run_info(int(rid)))

  def get_run_history(self, arg, rid):  # (each state it went through, what was done with it: runs/history.py)
    self.send_json({"id": int(rid), "events": self.hub.run_history(int(rid))})

  def get_run_steps(self, arg, rid):  # (its job steps, a row each: runs/steps.py)
    self.send_json({"id": int(rid), "steps": self.hub.run_steps(int(rid))})

  def post_run_steps(self, arg, rid):  # (Slurm asked of them now: "Ask Slurm" of its errors)
    self.send_asked(arg, "Slurm", self.machine_of("runs", rid), lambda: self.hub.ask_run_steps(int(rid)))

  def get_run_errors(self, arg, rid):  # (what went wrong, of its files here: studies/errors.py)
    self.send_json(self.hub.run_failures(int(rid)))

  def send_run(self, arg, rid, what, where, fn, file=None):
    """What of a run is asked of its machine (asked in the background), or is here (answered now)."""
    on = self.hub.asks_machine(int(rid), where, file)
    self.send_asked(arg, what, on, fn) if on else self.send_json(fn())

  def get_run_log(self, arg, rid):
    file = arg.get("file") or None
    self.send_run(arg, rid, "the run's output", None, lambda: self.hub.run_log(int(rid), int(arg.get("bytes", 20000)), file), file)

  def get_run_outdated(self, arg, rid):  # (its files as written then, on the machine: not of one left alone, outdated.py)
    self.send_asked(arg, "what changed", None, lambda: self.hub.outdated_detail(int(rid)))

  def get_run_ls(self, arg, rid):
    where = arg.get("where") or None
    self.send_run(arg, rid, "the run's files", where, lambda: self.hub.run_ls(int(rid), where, arg.get("dir") or "", arg.get("q") or "", arg.get("deep") in ("1", "true")))

  def get_run_file(self, arg, rid):
    where = arg.get("where") or "local"
    at = int(arg["at"]) if (arg.get("at") or "").isdigit() else None  # (around that byte: an error's line)
    self.send_run(arg, rid, "the file", where, lambda: self.hub.run_file(int(rid), where, arg.get("path") or "", arg.get("from") == "start", int(arg.get("bytes", 20000)), at))

  def get_run_download(self, arg, rid):
    """A file of a run copied back, to save."""
    f = self.hub.run_file_path(int(rid), arg.get("path") or "")
    self.send_path(f, mimetypes.guess_type(f.name)[0] or "application/octet-stream", attachment=True)
