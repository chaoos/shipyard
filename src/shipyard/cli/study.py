"""The study commands (shipyard study ...) and their parser."""

from __future__ import annotations
import argparse
import logging
import subprocess
import sys
import time
from typing import TYPE_CHECKING

from ..common import POLL_SECONDS
from ..names import base_of, sh_path
from ..params import value_text
from ..studies import split_multi
from ..studies.selection import HELP as SPEC_HELP
from .text import counts_text, day_time, first_line, paint, rpaint, said, label, spec_word
from .points import (add_points_parsers, cmd_points_accept, cmd_points_cancel, cmd_points_collects, cmd_points_count, cmd_points_errors,
                     cmd_points_fetch, cmd_points_history, cmd_points_log, cmd_points_plan, cmd_points_reset, cmd_points_status, sel_args)
from .builds import start_engine, run_jobs

if TYPE_CHECKING:
  from ..yard import Yard


def ons(y: Yard, on):
  """--on: machines or MACHINE%ENV by id or title, as ids (None: all)."""
  return [y.config().resolve_target(x) for x in on] if on else None


def target_id(y: Yard, t):
  """--target: a machine or MACHINE%ENV by id or title (one no longer configured: as written)."""
  return t and (y.config().find_target(t) or t)


def need_points(y: Yard, name):
  """A study's command: of a study of data points (one not converted at the start, as its study.toml did not convert: an error
  saying so)."""
  if not y.study(name).data_points:
    raise SystemExit(f"{name}: not converted to data points yet: shipyard study convert {name} --show says why (put it right in "
                     f"Settings, then Convert…)")


def cmd_study_list(y: Yard, args):
  with y.one_answer():
    rows, titles = y.study_list(), y.config().titles()
  if not rows:
    print("No studies: register them in the configuration, studies = [\"~/studies/*/study.toml\"]")
  for s in rows:
    if s["error"]:
      print(paint(f"{s['name']}: {said(titles, s['error'])}", "failed"))
      continue
    counts = counts_text(s["counts"]) if set(s["counts"]) - {"new", "problem"} else "not submitted"  # (only new ones, or problems)
    print(f"{s['name']:<20} " + (f"{s['title']}: " if s["title"] != s["name"] else "") + f"{label(titles, 'codes', s['code'])} on "
          f"{', '.join(label(titles, 'targets', t) for t in s['targets'])}: {counts}"
          + (f", {s['node_hours']:.1f} node-hours" if s["node_hours"] else "") + (f"  — {first_line(s['description'])}" if s["description"] else ""))


def cmd_study_plan(y: Yard, args):
  need_points(y, args.study)
  return cmd_points_plan(y, args)


def verify_notice(y: Yard, name, on):
  """Runs submitted: a notice if their machines are not verified (study verify); they went in anyway."""
  note = y.verify_notice(name, on)
  if note:
    print(paint(note, "stale"), file=sys.stderr)


def cmd_study_verify(y: Yard, args):
  """Verify the job scripts on the machines: the run environment loads, the programs launched are there, ldd finds
  every library they need (on a login node, in the run's uenv)."""
  on, titles = ons(y, args.on), y.config().titles()
  build = lambda b: (lambda c, _, v: label(titles, "codes", c, ":" + v))(*b.partition(":"))  # noqa: E731  (CODE:VARIANT by title)
  st = y.verify_state(args.study, on) if args.show else y.verify_study(args.study, on)
  for u in st["units"]:
    res, off = u["result"] or {}, u.get("offline")
    state = "disconnected" if off else u["state"]
    inst = " + ".join(build(f"{c}:{i}") for c, i in split_multi(u["instance"]) or [(u["code"], u["instance"])])  # (a run group: each build)
    print(f"{paint(state, {'verified': 'done', 'failed': 'failed', 'disconnected': 'failed'}.get(state, 'stale')):<24} {label(titles, 'targets', u['target'])}  {inst}"
          + (f"  step {u['step']}" if u.get("step") else "")
          + (f"  ({said(titles, u['problem'])})" if u["problem"] else "") + (f"  (the last check: {u['state']})" if off and u["at"] else ""))
    if off:  # (nothing checked there: why, how to connect it)
      print(paint(f"    {u.get('error') or off.get('error') or 'not connected'}", "failed"))
      print(f"    connect it: shipyard connect {spec_word(titles, 'machines', base_of(u['target']))}")
      continue
    if res.get("error"):
      print(paint(f"    {res['error']}", "failed"))
    env = res.get("env") or {}
    if env and not env.get("ok"):
      print(paint("    the run environment: " + (f"not set: {', '.join(env['unset'])}" if env.get("unset") else "it failed"), "failed"))
      for line in (env.get("text") or "").splitlines()[-10:]:
        print(f"      {line}")
    lw = res.get("launcher")
    if lw:
      print(f"    {'ok' if lw['ok'] else '?' if lw['ok'] is None else 'FAILED':<7}launcher {lw['command']}"
            + (f"  {sh_path(lw['path'])}" if lw.get("path") else "  not found in the run environment" if lw["ok"] is False else ""))
    sl = res.get("slurm")
    if sl:
      print(f"    {'ok' if sl['ok'] else 'FAILED':<7}sbatch --test-only: {sl['summary']}")
      if not sl["ok"]:
        for line in sl["text"].splitlines()[-6:]:
          print(paint(f"             {line}", "failed"))
    for e in res.get("changed") or []:
      print(paint(f"    warn   {build(e['build'])}: " + (e["error"] or f"the environment changed since build {e['id']}"), "stale"))
      for line in (e.get("diff") or [])[:12]:
        print(f"             {line}")
      if e.get("missing"):
        print(paint(f"             not set: {', '.join(e['missing'])} (requires_env)", "failed"))
    if not u["result"]:  # (never checked: what of the job script cannot be)
      for p in (x for x in u["programs"] if x["why"]):
        print(paint(f"    line {p['line']}: {p['word']}: {p['why']}", "failed" if p["bad"] else "stale"))
    for p in res.get("programs") or []:
      mark = "ok" if p.get("ok") else "?" if p.get("ok") is None else "FAILED"
      many = p.get("n", 1) > 1  # (a word of the job script that is several paths: those that fail)
      at = f" (line {p['line']}: {p['word']})" if p.get("line") else ""
      print(f"    {mark:<7}" + (f"{p['word']} (line {p['line']}): {p['n']} programs" + (f", {len(p['failed'])} fail" if p["failed"] else "") if many
            else f"{sh_path(p['path']) if p.get('path') else p['word']}{at}" + (f"  {said(titles, p['why'])}" if p.get("why") else ""))
            + (" (static)" if p.get("static") else f" (a script: {p['script']})" if p.get("script") else ""))
      for x in p["failed"] if many else []:
        print(paint(f"             {sh_path(x['path']) if x['path'] else p['word']}: {x['why'] or x['error'] or 'not found: ' + ', '.join(x['missing'])}", "failed"))
      for lib in p.get("missing") or []:
        print(paint(f"             not found: {lib}", "failed"))
      for lib in p.get("node_only") or []:
        print(paint(f"             not found here: {lib} (often only on compute nodes)", "stale"))
      if p.get("error"):
        print(paint(f"             {p['error']}", "failed"))
    if res and (args.commands or state == "failed"):  # (the check by hand)
      guide_print(res)
  if not st["units"]:
    print("nothing to verify (no data points without problems)")
  return 0 if st["ok"] else 1


def guide_print(res: dict):
  """What to type in a shell on the machine to do a check of Verify by hand (its guide), numbered."""
  if not res.get("guide"):  # (a check of before; one that did not run: nothing)
    if res.get("env"):
      print(paint("    in a shell there: verify again to have the commands", "stale"))
    return
  print("    in a shell there (the check by hand):")
  for n, g in enumerate(res["guide"], 1):
    print(paint(f"      {n}. {g['why']}", "failed") if g.get("failed") else f"      {n}. {g['why']}")
    for line in g["text"].splitlines():
      print(f"         {line}")


def cmd_study_build(y: Yard, args):
  """Build what the study's data points need, without collecting them (then: study collect)."""
  r, titles = y.build_runs(args.study, repin=args.repin, only=args.point or None, on=ons(y, args.on)), y.config().titles()
  for x in r["problems"]:
    print(paint(f"problem: {said(titles, x)}", "failed"))
  print(f"{r['total']} builds needed, {len(r['builds'])} to build" + ("" if r["builds"] else ": all up to date or under way"))
  return run_jobs(y, args, r["builds"]) if r["builds"] else 0


def study_in_background(y: Yard, name):
  with open(y.dir / "drive.log", "ab") as out:
    subprocess.Popen([sys.executable, "-m", "shipyard", "-c", str(y.config_path), "--state-dir", str(y.dir),
                      "study", "drive", name], stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
  print(f"The builds and the submission go on in the background (shipyard study status {name}).")


def cmd_study_drive(y: Yard, args):
  logging.getLogger().setLevel(logging.INFO)
  start_engine(y)
  while y.q("SELECT 1 FROM runs WHERE study=? AND state IN ('waiting', 'submitting') UNION ALL "
            "SELECT 1 FROM attempts WHERE study=? AND state IN ('waiting', 'submitting')", (args.study, args.study)):
    time.sleep(POLL_SECONDS)
  for t in y.starting:
    t.join()


def cmd_study_status(y: Yard, args):
  need_points(y, args.study)
  return cmd_points_status(y, args)


def cmd_study_batches(y: Yard, args):
  """The study's Collects, the newest first; their notes, whether they count."""
  need_points(y, args.study)
  return cmd_points_collects(y, args)


def size_text(n) -> str:
  return f"{n} B" if n < 1024 else f"{n / 1024:.0f} kB" if n < 1048576 else f"{n / 1048576:.1f} MB"


LOOK_SAYS = {"here": "one of that name is here, it stays", "directory gone": "its directory is gone"}


def look_line(e) -> str:
  """What looking found of a file a run misses: o (n=2): not asked for then → there: out.json 8 B, 16 Dec 10:02, is copied."""
  of = f" ({e['point']})" if e.get("point") else ""
  head = f"{e['what']}{of}: {e['why']} → "
  if e["state"] is None:
    return head + "not looked at"
  if e["state"] == "there":
    return head + rpaint("there", "completed") + ": " + ", ".join(f"{sh_path(f['there'])} ({size_text(f['size'])}, {day_time(f['mtime'])})" for f in e["files"][:5]) \
      + (f" and {len(e['files']) - 5} more" if len(e["files"]) > 5 else "") + ": copied by Fetch"
  return head + rpaint(LOOK_SAYS.get(e["state"], e["state"]), "outdated") + (f" ({e['said']})" if e.get("said") else "") \
    + (f": {', '.join(e['kept'][:5])}" if e["kept"] else "")


def cmd_study_fetch_look(y: Yard, args, ids=None):
  """What Fetch would copy (--look): of each run what it misses, whether it is on the machine, what is there; nothing copied.
  ids: of a study of data points, of these attempts."""
  titles, files, size, runs, bad = y.config().titles(), 0, 0, 0, False
  s, one = y.study(args.study), "attempt" if ids is not None else "run"
  got = y.fetch_looks(s.name, ids) if ids is not None else y.fetch_looks(s.name, args.run or None, args.batch, args.point, ons(y, args.on))
  rows = {r["id"]: r for r in y.q(f"SELECT id, target, slug FROM {y.fetch_table(s)} WHERE study=?", (s.name,))}
  for m in got["machines"]:
    if "runs" not in m:
      bad = True
      print(paint(f"{label(titles, 'machines', m['machine'])}: {m.get('offline') or m['error']}", "failed"))
      continue
    for x in m["runs"]:
      r = rows.get(x["id"]) or {"target": m["machine"], "slug": ""}
      print(f"#{x['id']:<6} {label(titles, 'targets', r['target'])}  {r['slug']}" + ("  (another Fetch is at it)" if x["fetching"] else "")
            + ("  (its directory is gone)" if x.get("gone") else ""))
      for e in x["missing"]:
        print("  " + look_line(e))
    files, size, runs = files + m["files"], size + m["bytes"], runs + sum(any(e["files"] for e in x["missing"]) for x in m["runs"])
  if not got["machines"]:
    print("No files missing.")
  elif files:
    print(f"Fetch would copy {files} file{'s' if files > 1 else ''} ({size_text(size)}) of {runs} {one}{'s' if runs > 1 else ''}: shipyard study fetch without --look")
  else:
    print("Nothing to copy.")
  return 1 if bad else 0


def fetched_line(titles, r, said, missing) -> str:
  """What a Fetch came to of a run or attempt (r: its row): #ID target  point  N copied, N missing (what: why), the one here kept."""
  said = said or {"copied": 0, "kept": []}
  miss = "; ".join(f"{x['what']}: {x['why']}" + (f" ({x['points'][0]} of its {x['points'][1]} points)" if "points" in x else "") for x in missing)
  return f"#{r['id']:<6} {label(titles, 'targets', r['target'])}  {r['slug']}  " + ", ".join(x for x in (
    said["copied"] and rpaint(f"{said['copied']} copied", "completed"), missing and rpaint(f"{sum(x.get('n', 1) for x in missing)} missing", "outdated") + f" ({miss})",
    said["kept"] and f"the one here kept: {', '.join(said['kept'])}") if x)


def fetched_end(titles, got, rows, missing_of, one) -> int:
  """The end of study fetch: the machines not asked, how many of the runs or attempts asked (rows) have all their files now."""
  for m in got["machines"]:
    print(paint(f"{label(titles, 'machines', m['machine'])}: {m['error']}", "failed"))
  n = sum(not missing_of(r) for r in rows)
  print(f"{n} of {len(rows)} {one}{'s' if len(rows) > 1 else ''} with files missing {'have' if n != 1 else 'has'} them all now" if rows else "Nothing asked." if got["machines"] else "No files missing.")
  return 1 if got["machines"] or n < len(rows) else 0


def cmd_study_fetch(y: Yard, args):
  """The files completed runs miss (the study copies them back) copied back, now; what came of each."""
  need_points(y, args.study)
  return cmd_points_fetch(y, args)


def cmd_study_accept(y: Yard, args):
  """The change since attempts ran, shown, then accepted for them (or not any more): they are current, and count."""
  need_points(y, args.study)
  return cmd_points_accept(y, args)


def cmd_study_count(y: Yard, args):
  """Attempts to count again, also those of a Collect that does not (they by themselves), or (dont-count) not any more: at once, the results anew."""
  need_points(y, args.study)
  return cmd_points_count(y, args)


def cmd_study_assume(y: Yard, args):
  """What runs had of a value the study varies since they ran (Q=1); no value: the runs that lack one."""
  titles = y.config().titles()
  if not args.values:
    rows = y.runs_lacking(args.study)
    for r in rows:
      had = ", ".join(f"{k} = {value_text(v)} (given)" if v is not None else f"{k}: not known" for k, v in r["lacks"].items())
      print(f"#{r['id']:<6} {label(titles, 'targets', r['target'])}  {r['slug']}  {rpaint(r['state'], r['state'])}" + (f" ({r['current']})" if r["current"] not in (None, "yes") else "") + f"  {had}")
    none = sum(None in r["lacks"].values() for r in rows)
    one = "attempt" if y.study(args.study).data_points else "run"
    print(f"{len(rows)} {one}{'s' if len(rows) != 1 else ''} from before the study varied a value" + (f", {none} given none: shipyard study assume {args.study} NAME=VALUE" if none else ""))
    return 0
  values = {}
  for x in args.values:
    n, eq, v = x.partition("=")
    if not eq or not n.strip():
      raise ValueError(f"{x}: NAME=VALUE (NAME=: not known again)")
    values[n.strip()] = v.strip() or None
  if None in values.values() and not args.run and args.batch is None:
    raise ValueError(f"{next(n for n, v in values.items() if v is None)}=: of which runs? (--run, --batch)")
  r = y.assume(args.study, values, args.run or None, args.batch)
  one = "attempt" if y.study(args.study).data_points else "run"
  print(f"{r['runs']} {one}{'s' if r['runs'] != 1 else ''}: " + ", ".join(f"{n} = {v}" if v is not None else f"{n} not known" for n, v in values.items()) + (
    " (now: " + ", ".join(f"{n} {'current' if k == 'yes' else k}" for k, n in r["now"].items()) + ")" if r["runs"] else " (nothing changed)"))
  for why, n in r["gone"].items():
    print(f"  {n} not in the study: {why}")
  return 0


def cmd_study_results(y: Yard, args):
  s = y.study(args.study)
  if args.data is not None:  # (of a selection: printed only, the results folder stays)
    r = y.selection_results(args.study, args.data)
    for x in r["said"]:
      print(paint(x, "failed"), file=sys.stderr)
    if args.summary and r["summary"] is None:
      raise ValueError(f"{args.study}: the repeats are not combined (combine in study.toml)")
    sys.stdout.write(r["summary"] if args.summary else r["csv"])
    return
  if args.summary:
    raise ValueError(f"--summary: with --data (the study's own: {sh_path(str(s.results_dir))}/summary.csv)")
  changed = y.write_results(s, again=True)
  print(f"{sh_path(str(s.results))} ({'written' if changed else 'unchanged'})", flush=True)
  n = y.left_out(*y.rows_states(s))["outdated"]
  if n:  # (stdout stays the table)
    print(f"{n} outdated data point{'s' if n > 1 else ''} left out (--data latest shows them)", file=sys.stderr, flush=True)
  if s.results.exists():
    sys.stdout.write(s.results.read_text())


def cmd_study_select(y: Yard, args):
  """The study's saved selections of runs; one saved, or deleted."""
  if args.save:
    y.save_selection(args.study, *args.save)
  if args.delete is not None:
    y.delete_selection(args.study, args.delete)
  s = y.study(args.study)
  xs = y.selections(s)
  for x in xs:
    got = y.selection(s, x["name"], fall=True)
    n, one = len(y.chosen_runs(s, got["sel"])), "attempt" if s.data_points else "run"
    print(f"{x['name']}: {x['data']}  ({n} {one}{'s' if n != 1 else ''})" + "".join(paint(f"; {w}", "failed") for w in got["said"]))
  if not xs:
    print(f"{args.study}: no selections saved (shipyard study select {args.study} --save NAME SPEC)")


def cmd_study_cancel(y: Yard, args):
  need_points(y, args.study)
  return cmd_points_cancel(y, args)


def cmd_study_log(y: Yard, args):
  need_points(y, args.study)
  return cmd_points_log(y, args)


def cmd_study_history(y: Yard, args):
  need_points(y, args.study)
  return cmd_points_history(y, args)


def cmd_study_copy(y: Yard, args):
  """A new study of a study's settings and pinned commits (no runs, results, history)."""
  src = args.study
  if src not in y.studies():  # (by its title)
    src = next((k for k, s in y.studies().items() if getattr(s, "title", None) == args.study), src)
  r = y.copy_study(src, args.id, args.title, args.location)
  f = r["from"]
  print(f"{f['name']}" + (f" ({f['title']})" if f["title"] != f["name"] else "") + f" copied to {r['name']}: {sh_path(r['dir'])}")
  n = len(r["files"]) - 1
  print(f"  settings of v{f['n']}: {r['files'][0]}" + (f" and {n} file{'s' if n != 1 else ''}" if n else ""))
  if r["pins"]:
    print("  pinned: " + ", ".join(f"{k} {sha[:12]}" for k, sha in r["pins"].items()))
  for x in r["notes"]:
    print(paint(f"  {x}", "stale"))


def cmd_study_errors(y: Yard, args):
  need_points(y, args.study)
  return cmd_points_errors(y, args)


def cmd_study_reset(y: Yard, args):
  need_points(y, args.study)
  return cmd_points_reset(y, args)


def cmd_study_convert(y: Yard, args):
  out = y.convert_to_points(args.study, write=not args.show)
  if out["diff"]:
    print(out["diff"], end="" if out["diff"].endswith("\n") else "\n")
  for x in out["notes"]:
    print(f"note: {x}")
  for x in out["problems"]:
    print(paint(f"problem: {x}", "stale"))
  if out.get("attempts"):
    print(f"{out['jobs']} runs → {out['attempts']} attempts: " + ", ".join(f"{n} {st}" for st, n in sorted(out["counts"].items(), key=lambda x: -x[1])))
  if out["refused"]:
    print(paint(f"{args.study}: not converted: {out['refused']}", "failed"))
    return 0 if args.show else 1
  if out["done"] and out.get("again"):
    print(f"{args.study}: converted already" + (f" ({out['linked']} files linked that were not yet)" if out["linked"] else ""))
  elif out["done"]:
    print(paint(f"{args.study}: converted", "done") + f" ({out['linked']} files linked; backups: study.toml.before-points, "
          "its job scripts as SCRIPT.before-points, the database as shipyard.sqlite.before-points)")
  else:
    print(f"{args.study}: nothing written (--show)")
  return 0


def add_study_parser(sub):
  p = sub.add_parser("study", help="Studies: data points of a code over values, each repeated, collected in jobs (shipyard study -h).")
  ss = p.add_subparsers(dest="scmd", required=True)
  q = ss.add_parser("list", help="The studies the configuration registers (studies = [globs]), with their repeats by state.")
  q.set_defaults(fn=cmd_study_list)
  q = ss.add_parser("plan", help="What Collect… of the repeats chosen would do (default: those to do, failed or not run): shapes, "
                    "jobs, times, the builds they need, problems (submits nothing).")
  q.add_argument("study")
  sel_args(q)
  q.add_argument("--next", action="store_true", help="Of each data point only the next repeat (its warm-up first).")
  q.set_defaults(fn=cmd_study_plan)
  add_points_parsers(ss)
  q = ss.add_parser("verify", help="Verify its step scripts on the machines (with what is built): on a login node, in "
                    "the run's uenv, the run environment is loaded, the programs launched found and ldd run on them (every "
                    "library found?). collect notices machines not verified (or changed since).")
  q.add_argument("study")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (its id or title; several: repeat; "
                 "default: all).")
  q.add_argument("--show", action="store_true", help="Only show what is verified (asks the machines nothing).")
  q.add_argument("--commands", action="store_true", help="What to type in a shell on the machine to do the check by hand, for each "
                 "(without: for those that failed).")
  q.set_defaults(fn=cmd_study_verify)
  q = ss.add_parser("build", help="Build what its data points need (not up to date), without collecting them: check the "
                    "builds, then study collect (which uses them).")
  q.add_argument("study")
  q.add_argument("--repin", action="store_true", help="Pin the commit the variant builds now (commit = \"pin\").")
  q.add_argument("--point", action="append", help="Only what this data point needs (its name; several: repeat).")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (its id or title; several: repeat; "
                 "default: all), e.g. not again on the others.")
  q.add_argument("-d", "--detach", action="store_true", help="Return at once (the builds go on).")
  q.set_defaults(fn=cmd_study_build)
  q = ss.add_parser("status", help="Its repeats (asks the machines now) by state, of each data point its repeats: the attempt that "
                    "counts, why one is to do again.")
  q.add_argument("study")
  q.add_argument("--collect", "--batch", dest="batch", type=lambda x: int(x.lstrip("#")), metavar="K", help="Those with attempts of Collect #K only.")
  q.add_argument("--all", action="store_true", help="The attempts no longer of a data point of the study too.")
  q.set_defaults(fn=cmd_study_status)
  q = ss.add_parser("collects", aliases=["batches"], help="Its Collects, the newest first: their attempts by state, when, their note, "
                    "whether they count.")
  q.add_argument("study")
  q.add_argument("--note", nargs=2, metavar=("K", "TEXT"), help="A note on Collect #K ('': none).")
  q.add_argument("--dont-count", type=int, action="append", metavar="K", help="The attempts of #K do not count (several: repeat).")
  q.add_argument("--count", type=int, action="append", metavar="K", help="They count again.")
  q.add_argument("--delete", type=int, metavar="K", help=argparse.SUPPRESS)  # (study delete --collect K)
  q.set_defaults(fn=cmd_study_batches)
  q = ss.add_parser("fetch", help="Copy back the files its completed attempts miss (e.g. an output added since they "
                    "ran), from their directories on the machines, and take their values anew. Nothing here is replaced.")
  q.add_argument("study")
  q.add_argument("--collect", "--batch", dest="batch", type=lambda x: int(x.lstrip("#")), metavar="K", help="Only of the attempts of Collect #K.")
  q.add_argument("--attempt", "--run", dest="run", type=lambda x: int(x.lstrip("#")), action="append", metavar="ID", help="Only of this attempt (#ID; several: repeat).")
  q.add_argument("--point", action="append", help="Only of this data point (its name; several: repeat).")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (its id or title; several: repeat; "
                 "default: all).")
  q.add_argument("--look", action="store_true", help="Only look: what each attempt misses, whether it is on the machine, what Fetch "
                 "would copy; nothing is copied.")
  q.set_defaults(fn=cmd_study_fetch)
  q = ss.add_parser("accept", help="Accept as current: outdated attempts taken as current for the change since they ran (one that "
                    "does not matter, e.g. a comment). A further change makes them outdated again.")
  q.add_argument("study")
  q.add_argument("--attempt", "--run", dest="run", type=lambda x: int(x.lstrip("#")), action="append", metavar="ID", help="This attempt (#ID; several: repeat).")
  q.add_argument("--collect", "--batch", dest="batch", type=lambda x: int(x.lstrip("#")), metavar="K", help="The outdated attempts of Collect #K.")
  q.add_argument("--undo", action="store_true", help="Not any more: outdated again.")
  q.add_argument("-y", "--yes", action="store_true", help="Without asking (what changed is shown first; not at a terminal: nothing accepted without it).")
  q.set_defaults(fn=cmd_study_accept)
  for cmd, off, say in (("count", False, "Count these attempts again (their repeat's result), also those of a Collect that does not "
                        "count (an outdated one once it is accepted)."),
                       ("dont-count", True, "These attempts do not count: their repeats are to do again (they stay). For all those of a "
                        "Collect: study collects --dont-count.")):
    q = ss.add_parser(cmd, help=say)
    q.add_argument("study")
    q.add_argument("runs", nargs="+", metavar="ATTEMPT", help="Its id (#ID, in study points).")
    q.set_defaults(fn=cmd_study_count, off=off)
  q = ss.add_parser("assume", help="What the attempts there are had of a value the study varies since they ran (Q=1): they are then "
                    "attempts of its data points with it, current or outdated; their own values stay as they ran. No value: those that lack one.")
  q.add_argument("study")
  q.add_argument("values", nargs="*", metavar="NAME=VALUE", help="One value each (NAME=: not known again).")
  q.add_argument("--attempt", "--run", dest="run", type=lambda x: int(x.lstrip("#")), action="append", metavar="ID", help="Only this attempt, also if it was "
                 "given one before (several: repeat; default: all that lack the name and were given none).")
  q.add_argument("--collect", "--batch", dest="batch", type=lambda x: int(x.lstrip("#")), metavar="K", help="Only the attempts of Collect #K, also if given one before.")
  q.set_defaults(fn=cmd_study_assume)
  q = ss.add_parser("results", help="Write its results table, of the attempts that count (if it changed), and print it; --data: print that of others.")
  q.add_argument("study")
  q.add_argument("--data", metavar="SPEC", help=f"The attempts: {SPEC_HELP.replace('%', '%%')}; or the name of a saved selection (study select). Printed only.")
  q.add_argument("--summary", action="store_true", help="With --data: the repeats combined (summary.csv), if the study combines them.")
  q.set_defaults(fn=cmd_study_results)
  q = ss.add_parser("select", help="Its saved selections of attempts (study results --data NAME; data = \"NAME\" of a plot): which each takes.")
  q.add_argument("study")
  q.add_argument("--save", nargs=2, metavar=("NAME", "SPEC"), help=f"Save one under NAME (instead of one saved under it before): {SPEC_HELP.replace('%', '%%')}.")
  q.add_argument("--delete", metavar="NAME", help="Delete a saved one (the attempts stay).")
  q.set_defaults(fn=cmd_study_select)
  q = ss.add_parser("cancel", help="Cancel its attempts under way (of the repeats chosen; default: all): waiting or queued, skipped; "
                    "running, its step cancelled.")
  q.add_argument("study")
  q.add_argument("points", nargs="*", help="Only these data points (their names; as --point).")
  sel_args(q, state=False)
  q.set_defaults(fn=cmd_study_cancel)
  ATT = "An attempt: #ID, or a data point (its name) whose repeat's attempt that counts (else its newest)"
  for cmd, say, more in (("log", "The end of an attempt's stdout and stderr.", True),
                         ("history", "An attempt's history: each state it went through with its time (as shipyard saw it), and what "
                          "was done with it (copied back, fetched, accepted, …); the first on top.", False),
                         ("errors", "An attempt's errors, each once (where else it was too), under each failed shipyard_capture those "
                          "of its file, each with its file:line; of its files copied back.", False),
                         ("reset", "Delete an attempt: its directory on the machine, its files copied back, its row (not while it is "
                          "under way); its repeat is then to do again unless another attempt of it counts.", False)):
    q = ss.add_parser(cmd, help=say)
    q.add_argument("study")
    q.add_argument("point", help=f"{ATT}.")
    q.add_argument("--target", help="The machine or MACHINE%%ENV, its id or title (if it runs on several).")
    q.add_argument("--rep", type=int, help="Which repeat: 1, 2 … (r1, r2; if there are several).")
    if more:
      q.add_argument("-f", "--follow", action="store_true", help=argparse.SUPPRESS)
      q.add_argument("--bytes", type=int, default=20000, help="How much of the end (default 20000).")
    q.set_defaults(fn={"log": cmd_study_log, "history": cmd_study_history, "errors": cmd_study_errors, "reset": cmd_study_reset}[cmd])
  q = ss.add_parser("copy", help="A new study of its settings as saved (study.toml, its title changed, and the files it names) and "
                    "its pinned commits, nothing else: no attempts, Collects, results, selections; its history starts anew (copied from "
                    "it). Prints the new id and the commits it took.")
  q.add_argument("study", help="The study to copy, its id or title.")
  q.add_argument("--id", help="The new study's id (default: the next number).")
  q.add_argument("--title", help="Its title (default: \"… (copy)\").")
  q.add_argument("--location", help="Where it goes: a directory of the studies globs, or the glob (default: the original's).")
  q.set_defaults(fn=cmd_study_copy)
  q = ss.add_parser("convert", help="A study of before (a job script) as a study of data points, as at the start (one whose study.toml "
                    "did not convert then, put right): its job script's launches step scripts, its runs jobs and attempts (the same "
                    "files, here and on the machines). Shows the new study.toml as a diff and what its runs become; backups first "
                    "(study.toml, its job scripts, the database once: *.before-points). Not while runs of it are under way.")
  q.add_argument("study")
  q.add_argument("--show", action="store_true", help="Only show what it would be; nothing is written.")
  q.set_defaults(fn=cmd_study_convert)
  q = ss.add_parser("drive")  # (internal: collect -d)
  q.add_argument("study")
  q.set_defaults(fn=cmd_study_drive)
