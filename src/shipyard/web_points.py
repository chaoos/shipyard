"""The web server: the routes of a study of data points, its attempts, jobs and Runs (a part of Handler;
../../docs/plan/40-data-points.md §5)."""

from __future__ import annotations


class PointsRoutes:
  """Handler: a study of data points."""

  def get_study_points(self, arg, name):  # (its data points by target, their repeats and why: runs/pointsview.py)
    self.send_kept(arg, f"points:{name}", lambda: self.hub.points_view(name))

  def post_study_plan(self, arg, name):  # (Run…'s plan of the repeats chosen: sel; none: all to run; job_time: the time limit of each job; up_to: N repeats of each; states: which)
    self.send_asked(arg, "the plan", None, lambda: self.hub.points_plan(name, arg.get("sel") or None, bool(arg.get("next")), arg.get("job_time"), arg.get("up_to"),
                                                                                    arg.get("states")))

  def post_study_collect(self, arg, name):  # (Run… submitted: its attempts and jobs written down, the builds asked for)
    self.send_asked(arg, "Run", None, lambda: self.hub.points_collect(name, arg.get("sel") or None, arg.get("note"), bool(arg.get("next")),
                                                                          bool(arg.get("repin")), arg.get("job_time"), arg.get("up_to"), arg.get("states")))

  def post_study_attempts(self, arg, name):  # (a command of the bar on the repeats chosen: {act, sel, n, note, there, why, look})
    act = str(arg.get("act") or "")
    self.send_asked(arg, act.replace("_", " ").capitalize() or "the command", None, lambda: self.hub.points_act(
      name, act, arg.get("sel") or {}, int(arg.get("n") or 1), arg.get("note"), bool(arg.get("there")), str(arg.get("why") or ""), bool(arg.get("look"))))

  def post_study_clean(self, arg, name):  # (Clean up…: {sel (none: the whole study), look: what it would delete; kinds, open, gone, there})
    sel = arg.get("sel") or None
    self.send_asked(arg, "Clean up", None, lambda: self.hub.clean_look(name, sel) if arg.get("look") else self.hub.clean_attempts(
      name, sel, arg.get("kinds") or [], bool(arg.get("open")), bool(arg.get("gone")), bool(arg.get("there"))))

  def get_study_storage(self, arg, name):  # (what it takes on disk here, and on its machines as last measured: runs/storage.py)
    self.send_asked(arg, "the study's size", None, lambda: self.hub.study_storage(name))

  def post_study_storage(self, arg, name):  # ({machine}: measured there now)
    m = str(arg.get("machine") or "")
    self.send_asked(arg, "the study's size", m, lambda: self.hub.storage_there(name, m))

  def get_study_point(self, arg, name):  # (a data point's tab: its repeats and their attempts: runs/attview.py)
    target, slug = arg.get("target") or "", arg.get("slug") or ""
    self.send_kept(arg, f"point:{name}:{target}:{slug}", lambda: self.hub.point_detail(name, target, slug))

  def get_study_steptimes(self, arg, name):  # (what a step's data points took on each machine, or one data point's: runs/steptimes.py)
    step, key = arg.get("step") or "", arg.get("key") or ""
    self.send_kept(arg, f"steptimes:{name}:{step}:{key}", lambda: self.hub.step_times(name, step, key))

  def get_attempt(self, arg, aid):  # (an attempt's view: its Run and job, history, errors, where its files are)
    self.send_kept(arg, f"attempt:{aid}", lambda: self.hub.attempt_info(int(aid)))

  def get_attempt_ls(self, arg, aid):
    where = arg.get("where") or None
    self.send_attempt(arg, aid, "the attempt's files", where, lambda: self.hub.attempt_ls(int(aid), where, arg.get("dir") or "", arg.get("q") or "",
                                                                                       arg.get("deep") in ("1", "true")))

  def get_attempt_file(self, arg, aid):
    where = arg.get("where") or "local"
    self.send_attempt(arg, aid, "the file", where, lambda: self.hub.attempt_file(int(aid), where, arg.get("path") or "", arg.get("from") == "start",
                                                                            int(arg.get("bytes", 20000)), int(arg["at"]) if arg.get("at", "").isdigit() else None))

  def get_study_jobs(self, arg, name):  # (the tab Jobs: its jobs by Run, their attempts: runs/jobsview.py)
    self.send_kept(arg, f"jobs:{name}", lambda: self.hub.points_jobs(name))

  def get_job_file(self, arg, jid):  # (a job's own job.sh, stdout, stderr: on its machine)
    on = self.hub.job_asks(int(jid))
    fn = lambda: self.hub.job_file(int(jid), arg.get("which") or "stdout", int(arg.get("bytes", 20000)))
    self.send_asked(arg, "the job's file", on, fn) if on else self.send_json(fn())

  def send_attempt(self, arg, aid, what, where, fn):
    """What of an attempt is asked of its machine (in the background), or is here (answered now)."""
    on = self.hub.attempt_asks(int(aid), where)
    self.send_asked(arg, what, on, fn) if on else self.send_json(fn())


POINTS_ROUTES = [
  ("GET", r"/api/study/([\w.-]+)/points", PointsRoutes.get_study_points),
  ("POST", r"/api/study/([\w.-]+)/plan", PointsRoutes.post_study_plan),
  ("POST", r"/api/study/([\w.-]+)/collect", PointsRoutes.post_study_collect),
  ("POST", r"/api/study/([\w.-]+)/attempts", PointsRoutes.post_study_attempts),
  ("POST", r"/api/study/([\w.-]+)/clean", PointsRoutes.post_study_clean),
  ("GET", r"/api/study/([\w.-]+)/storage", PointsRoutes.get_study_storage),
  ("POST", r"/api/study/([\w.-]+)/storage", PointsRoutes.post_study_storage),
  ("GET", r"/api/study/([\w.-]+)/point", PointsRoutes.get_study_point),
  ("GET", r"/api/study/([\w.-]+)/steptimes", PointsRoutes.get_study_steptimes),
  ("GET", r"/api/attempt/(\d+)", PointsRoutes.get_attempt),
  ("GET", r"/api/attempt/(\d+)/ls", PointsRoutes.get_attempt_ls),
  ("GET", r"/api/attempt/(\d+)/file", PointsRoutes.get_attempt_file),
  ("GET", r"/api/study/([\w.-]+)/jobs", PointsRoutes.get_study_jobs),
  ("GET", r"/api/job/(\d+)/file", PointsRoutes.get_job_file),
]
