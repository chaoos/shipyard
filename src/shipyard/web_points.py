"""The web server: the routes of a study of data points, its attempts, jobs and Collects (a part of Handler;
../../docs/plan/40-data-points.md §5)."""

from __future__ import annotations


class PointsRoutes:
  """Handler: a study of data points."""

  def get_study_points(self, arg, name):  # (its data points by target, their repeats and why: runs/pointsview.py)
    self.send_kept(arg, f"points:{name}", lambda: self.hub.points_view(name))


POINTS_ROUTES = [
  ("GET", r"/api/study/([\w.-]+)/points", PointsRoutes.get_study_points),
]
