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


def cmd_points_collect(y: Yard, args):
  """Collect…: the plan, then its jobs submitted as their builds finish."""
  import time
  from collections import defaultdict
  from ..common import POLL_SECONDS
  from .builds import follow, start_engine, waits_for
  from .study import study_in_background
  from .text import rpaint
  r = y.collect_study(args.study, note=args.note, only_next=args.next, **sel_of(y, args))
  titles = y.config().titles()
  for line in plan_text(r["plan"], lambda kind, x: label(titles, kind, x)):
    print(paint(line, "failed") if line.startswith("problem:") else line)
  if not r["batch"]:
    return 0
  print(f"→ #{r['batch']}: {r['attempts']} attempts in {r['jobs']} jobs" + (f"; builds: {', '.join(map(str, r['builds']))}" if r["builds"] else ""))
  if args.detach:
    study_in_background(y, args.study)
    return 0
  start_engine(y)
  try:
    ids = sorted({i for i in r["builds"] if i} | {a for i in r["builds"] if i for a in waits_for(y, i)})
    if ids:
      follow(y, ids)
    while y.q("SELECT 1 FROM attempts t JOIN jobs j ON j.id = t.job WHERE j.batch=? AND t.state IN ('waiting', 'submitting')", (r["batch"],)):
      time.sleep(POLL_SECONDS)
    for t in y.starting:
      t.join()
  except KeyboardInterrupt:
    for t in y.starting:
      t.join()
    study_in_background(y, args.study)
    return 130
  counts = defaultdict(int)
  for x in y.q("SELECT t.state FROM attempts t JOIN jobs j ON j.id = t.job WHERE j.batch=?", (r["batch"],)):
    counts[x["state"]] += 1
  print("submitted: " + ", ".join(rpaint(f"{n} {k}", k) for k, n in counts.items()) + f" (shipyard study status {args.study}; shipyard serve follows them)")
  return 0


def add_points_parsers(ss):
  """The commands of a study of data points (§6)."""
  q = ss.add_parser("collect", help="Collect… of a study of data points: the repeats chosen (default: those to do, failed or "
                    "not run) as jobs (study plan shows them), submitted as their builds finish.")
  q.add_argument("study")
  sel_args(q)
  q.add_argument("--next", action="store_true", help="Of each data point only the next repeat (its warm-up first).")
  q.add_argument("--note", help="A note of this Collect (shown with it).")
  q.add_argument("-d", "--detach", action="store_true", help="Return at once (the builds and the submission go on).")
  q.set_defaults(fn=cmd_points_collect)
