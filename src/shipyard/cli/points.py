"""shipyard study … of a study of data points (../../docs/plan/40-data-points.md §6): plan, collect, points, jobs, the
curation commands, history, errors; SEL: --attempt, --point, --on, --collect, --state, --values."""

from __future__ import annotations
from typing import TYPE_CHECKING

from ..runs.pack import plan_text
from ..runs.repeats import STATES
from .text import label, paint

if TYPE_CHECKING:
  from ..yard import Yard


def sel_args(q, state=True):
  """The selection of repeats (SEL) of a command of data points."""
  q.add_argument("--attempt", action="append", type=lambda x: int(x.lstrip("#")), metavar="ID", help="The repeat of this attempt (#ID; several: repeat).")
  q.add_argument("--point", action="append", help="Only this data point (its name; several: repeat).")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (several: repeat).")
  q.add_argument("--collect", action="append", type=lambda x: int(x.lstrip("#")), metavar="K", help="Only the attempts of Collect #K (several: repeat).")
  if state:
    q.add_argument("--state", action="append", choices=STATES, help="Only repeats in this state (several: repeat).")
  q.add_argument("--values", action="append", metavar="NAME=V,V", help="Only data points with these values of NAME (several: repeat).")


def values_of(args) -> dict | None:
  out = {}
  for x in getattr(args, "values", None) or []:
    n, eq, vs = x.partition("=")
    if not eq or not n.strip() or not vs.strip():
      raise SystemExit(f"--values {x}: NAME=VALUE,VALUE …")
    out.setdefault(n.strip(), []).extend(v.strip() for v in vs.split(",") if v.strip())
  return out or None


def sel_of(y: Yard, args) -> dict:
  """The selection as collect_plan (and the commands of §4) take it."""
  from .study import ons
  out = {"on": ons(y, args.on), "points": args.point or None, "values": values_of(args), "states": getattr(args, "state", None) or None}
  if args.attempt:
    out["attempts"] = args.attempt
  if getattr(args, "collect", None):
    ids = [r["id"] for r in y.q(f"SELECT t.id FROM attempts t JOIN jobs j ON j.id = t.job WHERE t.study=? AND j.batch IN ({','.join('?' * len(args.collect))})",
                                (args.study, *args.collect))]
    if not ids:
      raise SystemExit(f"{args.study}: no attempt of Collect {', '.join(f'#{k}' for k in args.collect)}")
    out["attempts"] = sorted({*out.get("attempts", []), *ids})
  return out


def cmd_points_plan(y: Yard, args):
  with y.one_answer():
    p, titles = y.collect_plan(args.study, only_next=getattr(args, "next", False), **sel_of(y, args)), y.config().titles()
  for line in plan_text(p, lambda kind, x: label(titles, kind, x)):
    print(paint(line, "failed") if line.startswith("problem:") else paint(line, "stale") if line.startswith("longer than") else line)
  return 1 if p["problems"] and not (p["repeats"] + p["warmups"]) else 0
