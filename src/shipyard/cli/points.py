"""shipyard study … of a study of data points (../../docs/plan/40-data-points.md §6): plan, run, points, jobs, the
curation commands, history, errors; SEL: --attempt, --point, --on, --run, --state, --values."""

from __future__ import annotations
import re
import sys
import time
from collections import defaultdict
from typing import TYPE_CHECKING

from ..common import batch_kind
from ..names import base_of, sh_path
from ..runs.clean import CLEAN_KINDS
from ..runs.pack import plan_text
from ..runs.repeats import STATES, exit_text
from .text import day_time, label, paint, rpaint

if TYPE_CHECKING:
  from ..yard import Yard


def sel_args(q, state=True):
  """The selection of repeats (SEL) of a command of data points."""
  q.add_argument("--attempt", action="append", type=lambda x: int(x.lstrip("#")), metavar="ID", help="The repeat of this attempt (#ID; several: repeat).")
  q.add_argument("--point", action="append", help="Only this data point (its name; several: repeat).")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (several: repeat).")
  q.add_argument("--run", "--collect", dest="collect", action="append", type=lambda x: int(x.lstrip("#")), metavar="K", help="Only the attempts of Run #K (several: repeat).")
  if state:
    q.add_argument("--state", action="append", choices=STATES, help="Only repeats in this state (several: repeat).")
  q.add_argument("--values", action="append", metavar="NAME=V,V", help="Only data points with these values of NAME (several: repeat).")


def job_time_arg(q):
  q.add_argument("--up-to", type=int, metavar="N", help="Of each data point only its first N repeats (warm-ups included, as the "
                 "study's repeats count them; 1 to its repeats).")
  q.add_argument("--job-time", metavar="TIME", help="The time limit of each job of this Run (e.g. 4:00:00): every job and array "
                 "task gets it as its --time, as many data points in each as fit; a data point longer alone is left out. "
                 "Default: the study's longest job of each machine (Settings → Job), each job its steps' sum.")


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
  out = {"on": ons(y, args.on), "points": [*(args.point or []), *(getattr(args, "points", None) or [])] or None, "values": values_of(args), "states": getattr(args, "state", None) or None}
  if args.attempt:
    out["attempts"] = args.attempt
  if getattr(args, "collect", None):
    ids = [r["id"] for r in y.q(f"SELECT t.id FROM attempts t JOIN jobs j ON j.id = t.job WHERE t.study=? AND j.batch IN ({','.join('?' * len(args.collect))})",
                                (args.study, *args.collect))]
    if not ids:
      raise SystemExit(f"{args.study}: no attempt of Run {', '.join(f'#{k}' for k in args.collect)}")
    out["attempts"] = sorted({*out.get("attempts", []), *ids})
  return out


def cmd_points_plan(y: Yard, args):
  with y.one_answer():
    p = y.collect_plan(args.study, only_next=getattr(args, "next", False), job_time=getattr(args, "job_time", None), up_to=getattr(args, "up_to", None),
                       **sel_of(y, args))
    titles = y.config().titles()
  for line in plan_text(p, lambda kind, x: label(titles, kind, x)):
    print(paint(line, "failed") if line.startswith("problem:") else paint(line, "stale") if line.startswith("longer than") else line)
  return 1 if p["problems"] and not (p["repeats"] + p["warmups"]) else 0


def cmd_points_collect(y: Yard, args):
  """Run…: the plan, then its jobs submitted as their builds finish."""
  r = y.collect_study(args.study, note=args.note, only_next=args.next, job_time=getattr(args, "job_time", None), up_to=getattr(args, "up_to", None),
                      **sel_of(y, args))
  titles = y.config().titles()
  for line in plan_text(r["plan"], lambda kind, x: label(titles, kind, x)):
    print(paint(line, "failed") if line.startswith("problem:") else line)
  return collect_submitted(y, args, r)


def collect_submitted(y: Yard, args, r) -> int:
  """(Run…, Rerun…, N more…) A Run written down: its builds followed, until its jobs went in (-d: on in the
  background)."""
  from ..common import POLL_SECONDS
  from .builds import follow, start_engine, waits_for
  from .study import study_in_background
  if not r["batch"]:
    return 0
  print(f"→ #{r['batch']}: {r['attempts']} attempts in {r['jobs']} jobs" + (f"; builds: {', '.join(map(str, r['builds']))}" if r["builds"] else ""))
  from .study import verify_notice
  verify_notice(y, args.study, None)  # (its machines not verified: said; it went in anyway)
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




def slot_name(s, rep) -> str:
  """w1, w2 (warm-ups), r1, r2 …"""
  return f"w{rep}" if rep <= s.warmup else f"r{rep - s.warmup}"


def slot_text(s, x) -> str:
  """A repeat in a few words: r2 collected (#14), r3 failed (exit 3:0) #15, r4 queued (Priority) #16."""
  st, why = x["state"], x["why"]
  aid = x["attempt"] or x["newest"]
  return f"{slot_name(s, x['rep'])} " + rpaint(st, st) + (f" ({why})" if why else "") + (f" #{aid}" if aid and not (why or "").startswith(f"#{aid} ") else "")


def chosen_of(y: Yard, args, state=True) -> dict:
  """SEL as chosen_slots takes it (collect: by itself)."""
  sel = sel_of(y, args) if hasattr(args, "values") else {"on": ons_of(y, args), "points": getattr(args, "points", None) or None}
  if not state:
    sel.pop("states", None)
  return {k: v for k, v in sel.items() if v is not None}


def ons_of(y: Yard, args):
  from .study import ons
  return ons(y, getattr(args, "on", None))


def cmd_points_status(y: Yard, args):
  """Of each data point its repeats; --batch K: those with attempts of Run #K; --all: the attempts of no data point too."""
  s = y.study(args.study)
  y.poll_runs(force_study=args.study)
  for t in y.starting:
    t.join()
  with y.one_answer():
    rs, titles = y.repeat_states(s), y.config().titles()
  sel = {"collect": [args.batch]} if getattr(args, "batch", None) is not None else {}
  _, slots = y.chosen_slots(s, sel, rs)
  if not rs["points"]:
    print(f"{args.study}: no data point (shipyard study plan {args.study})")
    return 0
  hours = sum(r["node_hours"] or 0 for r in y.q("SELECT node_hours FROM attempts WHERE study=?", (s.name,)))
  print(f"{args.study}: " + ", ".join(rpaint(f"{rs['counts'][k]} {k}", k) for k in STATES if rs["counts"].get(k)) + (f"; {hours:.2f} node-hours" if hours else ""))
  by = defaultdict(list)
  for k, x in slots:
    by[k].append(x)
  for (t, key), xs in by.items():
    p, done = rs["points"][(t, key)]["point"], [x for x in xs if x["state"] == "collected"]
    head = f"{label(titles, 'targets', t)}  {p['slug']}  "
    if len(done) == len(xs) and not sel:
      print(head + rpaint(f"✓ {len(xs)} of {len(xs)}", "collected"))
    else:
      print(head + " · ".join(slot_text(s, x) for x in xs))
  if getattr(args, "all", False) and rs["gone"]:
    for a in y.q(f"SELECT * FROM attempts WHERE id IN ({','.join('?' * len(rs['gone']))}) ORDER BY id", rs["gone"]):
      print(f"#{a['id']}  {label(titles, 'targets', a['target'])}  {a['slug']}  {slot_name(s, a['rep'])} {rpaint(a['state'], a['state'])}: no longer in the study")
  elif rs["gone"]:
    off = y.one(f"SELECT COUNT(*) AS n FROM attempts WHERE dont_count=1 AND id IN ({','.join('?' * len(rs['gone']))})", rs["gone"])["n"]
    print(f"no longer in the study: {len(rs['gone'])} attempt{'s' if len(rs['gone']) > 1 else ''}" + (f", {off} of them not to count" if off else "") + " (--all)")
  return 0


def cmd_points_points(y: Yard, args):
  """Each repeat of the selection in a line: machine, data point, repeat, state (why), the attempt that counts, all of them."""
  s = y.study(args.study)
  with y.one_answer():
    rs, slots = y.chosen_slots(s, chosen_of(y, args))
    titles = y.config().titles()
  for (t, _), x in slots:
    p = rs["points"][(t, _)]["point"]
    others = [a for a in x["attempts"] if a != (x["attempt"] or x["newest"])]
    print(f"{label(titles, 'targets', t)}  {p['slug']}  {slot_text(s, x)}" + (f"  (also {', '.join(f'#{a}' for a in others)})" if others else ""))
  if not slots:
    print("No repeat chosen.")
  return 0


def cmd_points_jobs(y: Yard, args):
  """The study's jobs (of Run #K), the newest last: their Slurm job, state, why, attempts."""
  s = y.study(args.study)
  ks = getattr(args, "collect", None) or []
  rows = y.q("SELECT j.*, (SELECT COUNT(*) FROM attempts t WHERE t.job = j.id) AS n FROM jobs j WHERE j.study=?"
             + (f" AND j.batch IN ({','.join('?' * len(ks))})" if ks else "") + " ORDER BY j.id", (s.name, *ks))
  titles = y.config().titles()
  for j in rows:
    print(f"j{j['id']}  #{j['batch']}  {label(titles, 'targets', j['target'])}  {j['kind']}  {j['job'] or '-'}  " + rpaint(j["state"], j["state"])
          + (f" ({j['reason']})" if j["reason"] else "") + (f": {j['error']}" if j["error"] else "") + f"  {j['n']} attempt{'s' if j['n'] != 1 else ''}"
          + (f"  after j{j['after']}" if j["after"] else ""))
  if not rows:
    print(f"{args.study}: no jobs" + (f" of {', '.join(f'#{k}' for k in ks)}" if ks else ""))
  return 0


def cmd_points_collects(y: Yard, args):
  """batches of a study of data points: its Runs, the newest first; a note, to count or not."""
  s = y.study(args.study)
  if args.delete is not None:
    raise SystemExit(f"{args.study}: a Run's attempts: shipyard study delete {args.study} --run {args.delete}")
  for bid, kw in [*([(args.note[0], {"note": args.note[1]})] if args.note else []), *((i, {"counts": False}) for i in args.dont_count or []),
                  *((i, {"counts": True}) for i in args.count or [])]:
    if not str(bid).isdigit():
      raise ValueError(f"--note {bid}: the number of a Run, then its note")
    y.set_batch(args.study, bid, **kw)
  for b in y.q("SELECT * FROM batches WHERE study=? ORDER BY id DESC", (s.name,)):
    n, by_self = defaultdict(int), 0
    for a in y.q("SELECT t.state, t.do_count FROM attempts t JOIN jobs j ON j.id = t.job WHERE j.batch=?", (b["id"],)):
      n[a["state"]] += 1
      by_self += bool(a["do_count"])
    k = sum(n.values())
    off = " · does not count" + (f" ({by_self} of its attempts count{'s' if by_self == 1 else ''})" if by_self else "") if not b["counts"] else ""
    print(f"#{b['id']} · {batch_kind(b['kind'])} · {k} attempt{'s' if k != 1 else ''}" + (": " + ", ".join(rpaint(f"{v} {st}", st) for st, v in n.items()) if n else "")
          + f" · {day_time(b['created'])}" + (f' · "{b["note"]}"' if b["note"] else "") + off)
  return 0


def find_attempt(y: Yard, s, point, target=None, rep=None) -> dict:
  """An attempt by #ID, or a data point's (its slug; --target, --rep rN): of its repeat the attempt that counts, else the newest."""
  from .study import target_id
  if re.fullmatch(r"#?\d+", point):
    a = y.q("SELECT * FROM attempts WHERE id=? AND study=?", (int(point.lstrip("#")), s.name))
    if not a:
      raise ValueError(f"{s.name}: no attempt {point}")
    return a[0]
  target, titles = target_id(y, target), y.config().titles()
  rs = y.repeat_states(s)
  slots = [(k, x) for k, o in rs["points"].items() if o["point"]["slug"] == point and (not target or target in (k[0], base_of(k[0])))
           for x in o["slots"] if (x["attempt"] or x["newest"]) and (not rep or x["rep"] == rep + s.warmup)]
  if not slots:
    raise ValueError(f"{s.name}: no attempt of {point}" + (f" on {label(titles, 'targets', target)}" if target else "") + (f", r{rep}" if rep else "")
                     + " (shipyard study points)")
  if len(slots) > 1:
    raise ValueError(f"{s.name} {point}: {len(slots)} repeats (" + ", ".join(f"{label(titles, 'targets', k[0])} {slot_name(s, x['rep'])} #{x['attempt'] or x['newest']}"
                                                                          for k, x in slots) + "): --target and --rep choose, or #ID")
  x = slots[0][1]
  return y.one("SELECT * FROM attempts WHERE id=?", (x["attempt"] or x["newest"],))


def attempt_head(y: Yard, s, a) -> str:
  titles = y.config().titles()
  return f"{s.name}: {label(titles, 'targets', a['target'])} {a['slug']} {slot_name(s, a['rep'])} (attempt #{a['id']}): " + rpaint(a["state"], a["state"])


def cmd_points_history(y: Yard, args):
  s = y.study(args.study)
  a = find_attempt(y, s, args.point, args.target, args.rep)
  print(attempt_head(y, s, a))
  for e in y.attempt_history(s.name, a["id"]):
    print(f"{time.localtime(e['at']).tm_mday:2d} {time.strftime('%b %H:%M:%S', time.localtime(e['at']))}  {rpaint(e['what'], e['what'])}" + (f" ({e['text']})" if e["text"] else ""))
  return 0


def errors_found(x: dict):
  """(study errors) The errors found in the files of a run or attempt (run_errors): under each failed step those of its
  file, then the others, each with its file:line."""
  from ..runs.steps import step_no
  where = lambda f, line: sh_path(f) + (f":{line}" if line else " (near its end)")  # noqa: E731

  def entry(e, f, line, ind="  "):
    lines = e["text"].splitlines()
    print(ind + rpaint(lines[0], "failed"))
    for t in lines[1:]:
      print(ind + "  " + t)
    print(ind + "    " + where(f, line) + (f" (and in {e['files'] - 1} other file{'s' if e['files'] > 2 else ''})" if e["files"] > 1 else ""))
  shown = set()
  for s in x["steps"]:
    if s["job_step"] == "batch":  # (as Slurm numbers them, as the page: the batch, a capture in no step of Slurm's apart)
      print(f"batch · the job script itself · {s['how']}")
    else:
      print(("no step" if s.get("counts") is False else f"step {step_no(s)}") + (f" · {s['what']}" if s["what"] else "") + f" · {s['how']}")
    for i, line, _ in s["errors"]:
      shown.add(i)
      entry(x["errors"][i], s["file"], line)
  rest = [(i, e) for i, e in enumerate(x["errors"]) if i not in shown]
  if rest:
    print("other errors" if x["steps"] else "errors")
    for _, e in rest:
      entry(e, e["file"], e["line"])
  if x["more"]:
    print(f"and {x['more']} more")


def cmd_points_errors(y: Yard, args):
  s = y.study(args.study)
  a = find_attempt(y, s, args.point, args.target, args.rep)
  e = y.attempt_errors(s.name, a["id"])
  print(attempt_head(y, s, a) + (f" ({exit_text(e['exit'])})" if exit_text(e["exit"]) else ""))
  for k in ("error", "reason"):
    if e[k]:
      print(f"  {e[k]}")
  for x in e["problems"]:
    print(paint(f"  {x}", "stale"))
  if e["found"] and e["found"]["errors"]:  # (each once, with its file and line)
    errors_found(e["found"])
  elif e["stderr"]:
    print("--- stderr (its end)\n" + e["stderr"].rstrip("\n"))
  elif e["stderr"] is None:
    print(f"  its files are not here: {sh_path(str(y.attempt_local(s, a)))}" + (f" (on the machine: {a['dir']})" if a["dir"] else ""))
  return 0


def cmd_points_log(y: Yard, args):
  s = y.study(args.study)
  a = find_attempt(y, s, args.point, args.target, args.rep)
  local = y.attempt_local(s, a)
  for k in ("stdout", "stderr"):
    f = local / k
    if f.exists():
      text = f.read_bytes()[-args.bytes:].decode(errors="replace")
      print(f"--- {k}\n" + text.rstrip("\n"), file=sys.stderr if k == "stderr" else sys.stdout, flush=True)
  print(paint("--- " + attempt_head(y, s, a), "done"))
  return 0


def cmd_points_rerun(y: Yard, args):
  r = y.rerun(args.study, chosen_of(y, args), note=args.note)
  return collect_submitted(y, args, r)


def cmd_points_more(y: Yard, args):
  r = y.more(args.study, chosen_of(y, args, state=False), args.n, note=args.note)
  return collect_submitted(y, args, r)


def cmd_points_count(y: Yard, args):
  ids = [int(str(i).lstrip("#")) for i in args.runs]
  n = y.count_attempts(args.study, ids, off=args.off)
  s = y.study(args.study)
  rs = y.repeat_states(s)
  for i in dict.fromkeys(ids):
    e = rs["attempts"].get(i) or {}
    say = "not to count" if args.off else "counts" if e.get("counts") else \
      f"set to count, but it does not: {'outdated (study accept, if the change does not matter)' if e.get('current') == 'outdated' else e.get('aside') or 'it did not complete'}"
    print(f"#{i}: {say}")
  print(f"{n} changed" if n else "Nothing changed: they were so already.")
  return 0


def change_lines(items) -> list[str]:
  """What changed since an attempt ran (attempt_changes' items): each reason, its lines below it."""
  out = []
  for e in items:
    out.append(e["why"])
    kind = e.get("kind")
    if kind == "script":
      for f in e.get("files") or []:
        out += [f"  {f['name']} ({f['status']})", *(f"    {x}" for x in f["diff"])]
    elif kind == "sbatch":
      out += [f"    {x}" for x in e["diff"]]
    elif kind == "build":
      out += [f"    {x}" for b in e["builds"] for x in (b["diff"] if b["diff"] is not None else ["(how their environments differ is not known)"])]
    elif kind == "instance":
      out += [f"  {b['code']}: {b['then']} → {b['now']}" for b in e["builds"]] + [f"    {x}" for b in e["builds"] for x in b.get("recipe") or []]
  return out


def cmd_points_accept(y: Yard, args):
  """What changed since the outdated attempts chosen ran, shown; then (asked at a terminal, or -y) accepted as current for
  them; --undo: those accepted, outdated again."""
  sel = {"attempts": args.run or None, **({"collect": [args.batch]} if args.batch is not None else {})}
  if not sel["attempts"] and "collect" not in sel:
    raise ValueError("which attempts? --attempt ID or --run K")
  sel = {k: v for k, v in sel.items() if v}
  titles = y.config().titles()
  if args.undo:
    s = y.points_study(args.study)
    rs, slots = y.chosen_slots(s, sel)
    ids = [aid for _, x in slots for aid in x["attempts"] if (not sel.get("attempts") or aid in sel["attempts"]) and rs["attempts"][aid].get("current") == "accepted"]
    if not ids:
      print("None of them is accepted as current.")
      return 0
    n = len(ids)
    print(", ".join(f"#{i}" for i in ids))
  else:
    got = y.attempt_changes_of(args.study, sel)
    n = sum(len(g["attempts"]) for g in got["groups"])
    if not n:
      print("None of them is outdated: nothing to accept.")
      return 0
    for g in got["groups"]:
      print(", ".join(f"#{a['id']} {label(titles, 'targets', a['target'])} {a['slug']} r{a['rep']}" for a in g["attempts"]))
      print("\n".join(f"  {x}" for x in change_lines(g["items"])))
      if len(g["attempts"]) > 1:
        print(f"  (of #{g['of']}; the others have the same change)")
  of = f"{n} attempt{'s' if n > 1 else ''}"
  if not args.yes and (not sys.stdin.isatty() or input(f"{of}: " + ("not accepted any more: outdated again? [y/N] " if args.undo else "accept as current: this change does not matter? [y/N] ")).strip().lower() not in ("y", "yes")):
    print("Nothing changed (-y: without asking).")
    return 0
  k = y.accept_attempts(args.study, sel, undo=args.undo)
  print(f"{k} attempt{'s' if k != 1 else ''} " + ("outdated again" if args.undo else "accepted as current"))
  return 0


def cmd_points_fetch(y: Yard, args):
  """study fetch of a study of data points: the files its completed attempts miss copied back, now (--look: what Fetch would
  copy); what came of each. Of the attempts that count (--run: of those), of points, a Run, on machines."""
  from .study import cmd_study_fetch_look, fetched_end, fetched_line
  s = y.study(args.study)
  sel = {"attempts": args.run or None, "points": args.point or None, "on": ons_of(y, args), **({"collect": [args.batch]} if args.batch is not None else {})}
  rows = y.chosen_attempts(s, {k: v for k, v in sel.items() if v}, "counted" if not args.run else "all")
  rs = y.repeat_states(s)
  ids = [a["id"] for a in rows if args.run or rs["attempts"].get(a["id"], {}).get("missing")]
  if args.look:
    return cmd_study_fetch_look(y, args, ids)
  got = y.fetch_runs(s.name, ids, wait=True) if ids else {"runs": [], "machines": []}
  titles, rs = y.config().titles(), y.repeat_states(s)
  missing = lambda a: rs["attempts"].get(a["id"], {}).get("missing") or []  # noqa: E731
  done = [a for a in y.q("SELECT * FROM attempts WHERE study=? ORDER BY id", (s.name,)) if a["id"] in got["runs"]]
  for a in done:
    print(fetched_line(titles, a, y.fetched_said(a), missing(a)))
  return fetched_end(titles, got, done, missing, "attempt")


def cmd_points_cancel(y: Yard, args):
  sel = chosen_of(y, args)
  r = y.cancel_attempts(args.study, sel)
  print(f"{r['cancelled']} attempts cancelled" + (f", {r['jobs']} jobs" if r["jobs"] else "") + (" (running ones: once the machine says so; shipyard study status shows it)" if r["cancelled"] else ""))
  return 0


def cmd_points_delete(y: Yard, args):
  sel = chosen_of(y, args)
  s = y.study(args.study)
  rows = y.chosen_attempts(s, sel)
  if not rows:
    print("No attempt chosen.")
    return 0
  print(f"{len(rows)} attempt{'s' if len(rows) != 1 else ''}: their files here" + (" and on the machines" if args.there else "") + ", their history. It cannot be undone.")
  if not args.yes and (not sys.stdin.isatty() or input("Delete them? [y/N] ").strip().lower() not in ("y", "yes")):
    print("Nothing deleted (-y: without asking).")
    return 0
  r = y.delete_attempts(args.study, sel, there=args.there)
  print(f"{r['deleted']} deleted" + (f"; {r['kept']} under way kept (cancel them first)" if r["kept"] else ""))
  return 0


def cmd_points_clean(y: Yard, args):
  sel = chosen_of(y, args) or None
  kinds = args.kind or [k for k in CLEAN_KINDS if k != "replaced"]
  look = y.clean_look(args.study, sel)
  bs = ["fixed", *(["open"] if args.open else []), *(["gone"] if args.gone else [])]
  heads = {"fixed": "of repeats that succeeded", "open": "of repeats still to do", "gone": "of data points gone"}
  cols = [b for b in heads if b != "gone" or look["whole"]]
  if not look["kinds"]:
    print("Nothing to clean up: every attempt that ended counts, or is under way.")
    return 0
  print(f"{'':24}" + "".join(f"{heads[b]:>27}" for b in cols))
  n = 0
  for k in look["kinds"]:
    on = k["kind"] in kinds
    print(f"{('[x] ' if on else '[ ] ') + k['kind']:24}" + "".join(f"{k[b]['n']:>27}" for b in cols))
    n += sum(k[b]["n"] for b in bs) if on else 0
  print(f"{n} attempt{'s' if n != 1 else ''} to delete ({', '.join(heads[b] for b in bs)}): their files here" + (" and on the machines" if args.there else "")
        + ", their history. It cannot be undone." + ("" if args.open else " (--open: of the repeats still to do too)"))
  if not n:
    return 0
  if not args.yes and (not sys.stdin.isatty() or input("Clean them up? [y/N] ").strip().lower() not in ("y", "yes")):
    print("Nothing deleted (-y: without asking).")
    return 0
  r = y.clean_attempts(args.study, sel, kinds, args.open, args.gone, args.there)
  print(f"{r['deleted']} deleted")
  return 0

def cmd_points_reset(y: Yard, args):
  s = y.study(args.study)
  a = find_attempt(y, s, args.point, args.target, args.rep)
  r = y.delete_attempts(args.study, {"attempts": [a["id"]]}, there=True)
  print(f"{attempt_head(y, s, a)}: " + ("deleted" if r["deleted"] else "under way: cancel it first"))
  return 0 if r["deleted"] else 1


def cmd_points_never(y: Yard, args):
  out = y.never_points(args.study, chosen_of(y, args, state=False), why=args.why or "")
  print(f"never run: {out['catches']} data point{'s' if out['catches'] != 1 else ''}" + (f" ({', '.join(out['points'])})" if out["points"] else ""))
  return 0


def add_points_parsers(ss):
  """The commands of a study of data points (§6)."""
  q = ss.add_parser("run", aliases=["collect"], help="Run… of a study of data points: the repeats chosen (default: those to do, failed, not run or "
                    "outdated) as jobs (study plan shows them), submitted as their builds finish.")
  q.add_argument("study")
  sel_args(q)
  q.add_argument("--next", action="store_true", help="Of each data point only the next repeat (its warm-up first).")
  job_time_arg(q)
  q.add_argument("--note", help="A note of this Run (shown with it).")
  q.add_argument("-d", "--detach", action="store_true", help="Return at once (the builds and the submission go on).")
  q.set_defaults(fn=cmd_points_collect)
  q = ss.add_parser("points", help="Of a study of data points: each repeat chosen in a line (machine, data point, w1 r1 …, its state and why, "
                    "the attempt that counts, its others).")
  q.add_argument("study")
  sel_args(q)
  q.set_defaults(fn=cmd_points_points)
  q = ss.add_parser("jobs", help="Of a study of data points: its jobs (their Slurm job, state, why, how many attempts).")
  q.add_argument("study")
  q.add_argument("--run", "--collect", dest="collect", action="append", type=lambda x: int(x.lstrip("#")), metavar="K", help="Only those of Run #K (several: repeat).")
  q.set_defaults(fn=cmd_points_jobs)
  q = ss.add_parser("rerun", help="Rerun… the repeats chosen (not those under way): a new attempt each, replacing the one that counts once it succeeds.")
  q.add_argument("study")
  sel_args(q)
  q.add_argument("--note", help="A note of this Run.")
  q.add_argument("-d", "--detach", action="store_true", help="Return at once (the builds and the submission go on).")
  q.set_defaults(fn=cmd_points_rerun)
  q = ss.add_parser("more", help="N more…: more repeats of the data points chosen, run at once.")
  q.add_argument("study")
  sel_args(q, state=False)
  q.add_argument("-n", type=int, default=1, help="How many more of each (default 1).")
  q.add_argument("--note", help="A note of this Run.")
  q.add_argument("-d", "--detach", action="store_true", help="Return at once (the builds and the submission go on).")
  q.set_defaults(fn=cmd_points_more)
  q = ss.add_parser("delete", help="Delete… the attempts of the repeats chosen that ended: their files here (--there: on the machines too), their rows and history.")
  q.add_argument("study")
  sel_args(q)
  q.add_argument("--there", action="store_true", help="Their directories on the machines too.")
  q.add_argument("-y", "--yes", action="store_true", help="Without asking.")
  q.set_defaults(fn=cmd_points_delete)
  q = ss.add_parser("clean", help="Clean up…: the attempts of the repeats chosen (none: of the whole study) that ended and do not count, deleted "
                   "(never the one that counts, nor one under way): of repeats one of whose attempts counts; --open: of those still to do too.")
  q.add_argument("study")
  sel_args(q)
  q.add_argument("--kind", action="append", choices=CLEAN_KINDS,
                 help="Only attempts of this kind (several: repeat; default: all but replaced, completed ones that another attempt of their repeat replaced).")
  q.add_argument("--open", action="store_true", help="Also of repeats none of whose attempts counts: they are to do again, why they failed gone with them.")
  q.add_argument("--gone", action="store_true", help="Also the attempts of data points the study no longer has (of the whole study only).")
  q.add_argument("--there", action="store_true", help="Their directories on the machines too.")
  q.add_argument("-y", "--yes", action="store_true", help="Without asking.")
  q.set_defaults(fn=cmd_points_clean)
  q = ss.add_parser("never", help="Never run… the data points chosen: a rule per machine of study.toml catching them only.")
  q.add_argument("study")
  sel_args(q, state=False)
  q.add_argument("--why", help="Why (shown with them).")
  q.set_defaults(fn=cmd_points_never)
