"""The web server: the routes of a study of data points, its attempts, jobs and Collects (a part of Handler;
../../docs/plan/40-data-points.md §5)."""

from __future__ import annotations


class PointsRoutes:
  """Handler: a study of data points."""

  def get_study_points(self, arg, name):  # (its data points by target, their repeats and why: runs/pointsview.py)
    self.send_kept(arg, f"points:{name}", lambda: self.hub.points_view(name))

  def post_study_plan(self, arg, name):  # (Collect…'s plan of the repeats chosen: sel; none: all to collect)
    self.send_asked(arg, "the plan", None, lambda: self.hub.points_plan(name, arg.get("sel") or None, bool(arg.get("next"))))

  def post_study_collect(self, arg, name):  # (Collect… submitted: its attempts and jobs written down, the builds asked for)
    self.send_asked(arg, "Collect", None, lambda: self.hub.points_collect(name, arg.get("sel") or None, arg.get("note"), bool(arg.get("next")),
                                                                          bool(arg.get("repin"))))

  def post_study_attempts(self, arg, name):  # (a command of the bar on the repeats chosen: {act, sel, n, note, there, why})
    act = str(arg.get("act") or "")
    self.send_asked(arg, act.replace("_", " ").capitalize() or "the command", None, lambda: self.hub.points_act(
      name, act, arg.get("sel") or {}, int(arg.get("n") or 1), arg.get("note"), bool(arg.get("there")), str(arg.get("why") or "")))


POINTS_ROUTES = [
  ("GET", r"/api/study/([\w.-]+)/points", PointsRoutes.get_study_points),
  ("POST", r"/api/study/([\w.-]+)/plan", PointsRoutes.post_study_plan),
  ("POST", r"/api/study/([\w.-]+)/collect", PointsRoutes.post_study_collect),
  ("POST", r"/api/study/([\w.-]+)/attempts", PointsRoutes.post_study_attempts),
]
