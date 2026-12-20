"""The study commands (shipyard study ...) and their parser."""

from __future__ import annotations
import argparse
import logging
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from ..common import POLL_SECONDS
from ..names import base_of, sh_path
from ..params import value_text
from ..runs.helpers import shown_run
from ..runs.steps import mixed_steps, step_no
from ..studies import FINAL, split_multi
from ..studies.selection import HELP as SPEC_HELP
from .text import MIXED, batch_text, change_lines, counts_text, day_time, first_line, gb, mpaint, paint, rpaint, rep_text, run_text, said, plan_factors, plan_targets, print_runs, label, spec_text, spec_word
from .points import (add_points_parsers, cmd_points_accept, cmd_points_cancel, cmd_points_collects, cmd_points_count, cmd_points_errors,
                     cmd_points_fetch, cmd_points_history, cmd_points_log, cmd_points_plan, cmd_points_reset, cmd_points_status, is_points, sel_args)
from .builds import follow, start_engine, run_jobs, waits_for

if TYPE_CHECKING:
  from ..yard import Yard


def ons(y: Yard, on):
  """--on: machines or MACHINE%ENV by id or title, as ids (None: all)."""
  return [y.config().resolve_target(x) for x in on] if on else None


def target_id(y: Yard, t):
  """--target: a machine or MACHINE%ENV by id or title (one no longer configured: as written)."""
  return t and (y.config().find_target(t) or t)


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
  if y.study(args.study).data_points:
    return cmd_points_plan(y, args)
  if args.attempt or args.point or args.on or args.collect or args.state or args.values or args.next:
    raise SystemExit(f"{args.study}: a study of runs: its plan is all of it (SEL, --next: of a study of data points)")
  with y.one_answer():
    p, titles = y.study_plan(args.study), y.config().titles()
  print(f"{p['name']}: {label(titles, 'codes', p['code'])}:{', '.join(p['variants'])} on "
        f"{', '.join(label(titles, 'targets', t) for t in plan_targets(p))}"
        f", {len(p['runs'])} runs ({' × '.join(plan_factors(p))})")
  for v, pin in p["pins"].items():
    ref = f" ({v.partition('@')[2]})" if "@" in v else ""
    if "error" in pin:
      print(paint(f"  commit{ref}: {pin['error']}", "failed"))
    elif p["commit"] == "follow":
      print(f"  commit{ref}: follows {label(titles, 'codes', p['code'], ':' + v)}" + (f", now {pin['sha'][:12]}" if pin.get("sha") else ""))
    else:
      print(f"  commit{ref}: {pin['sha'][:12]} " + ("(pinned)" if pin["pinned"] else "(pinned when submitted)"))
  print(f"builds ({len(p['builds'])}):")
  for b in p["builds"]:
    print(f"  {paint(b['state'], b['state']):<22} {spec_text(titles, b['code'], b['target'])}  {b['params'] or b['variant']}  ({b['runs']} runs)")
  print(f"arrays: {p['arrays']}; node-hours: " + (", ".join(f"{label(titles, 'machines', m)} {h:.1f}" for m, h in p["node_hours"].items())
                                                   or "(no time limits)"))
  print_runs(p["runs"], args, titles=titles)
  for x in p["warnings"]:
    print(paint(f"warning: {said(titles, x)}", "stale"))
  for x in p["problems"]:
    print(paint(f"problem: {said(titles, x)}", "failed"))
  return 1 if p["problems"] and not p["runs"] else 0


def cmd_study_submit(y: Yard, args):
  mode = "again" if args.again else "fill"
  batch = {k: v for k, v in (("runs", args.runs), ("warmup", args.warmup)) if v is not None} or None
  if batch and not args.again:
    raise SystemExit("--runs and --warmup: with --again")
  r = y.submit_study(args.study, mode, repin=args.repin, only=args.point or None, on=ons(y, args.on), batch=batch)
  verify_notice(y, args.study, ons(y, args.on))
  return wait_submitted(y, args, r)


def cmd_study_try(y: Yard, args):
  """One run of each of the points named on the machines named: runs of the study like any other."""
  values = {}
  for x in args.values or []:
    n, eq, vs = x.partition("=")
    if not eq or not n.strip() or not vs.strip():
      raise SystemExit(f"--values {x}: NAME=VALUE,VALUE …")
    values.setdefault(n.strip(), []).extend(v.strip() for v in vs.split(",") if v.strip())
  r = y.submit_study(args.study, "try", repin=args.repin, only=args.point, on=ons(y, args.on), values=values or None)
  verify_notice(y, args.study, ons(y, args.on))
  return wait_submitted(y, args, r)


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
    print("nothing to verify (no runs without problems)")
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


def wait_submitted(y: Yard, args, r):
  titles = y.config().titles()
  print(f"{r['runs']} runs to submit" + (f", {r['skipped']} with problems left out" if r["skipped"] else "")
        + (f", {r['never']} never run left out" if r.get("never") else "")
        + (f"; builds: {', '.join(map(str, r['builds']))}" if r["builds"] else ""))
  for x in r["problems"]:
    print(paint(f"problem: {said(titles, x)}", "failed"))
  if not r["runs"]:
    return 0
  if args.detach:
    study_in_background(y, args.study)
    return 0
  start_engine(y)
  try:
    ids = sorted({i for i in r["builds"] if i} | {a for i in r["builds"] if i for a in waits_for(y, i)})
    if ids:
      follow(y, ids)
    while y.q("SELECT 1 FROM runs WHERE batch=? AND state IN ('waiting', 'submitting')", (r["batch"],)):
      time.sleep(POLL_SECONDS)
    for t in y.starting:
      t.join()
  except KeyboardInterrupt:
    for t in y.starting:
      t.join()
    study_in_background(y, args.study)
    return 130
  counts = defaultdict(int)
  for x in y.q("SELECT state FROM runs WHERE batch=?", (r["batch"],)):
    counts[x["state"]] += 1
  print("submitted: " + ", ".join(rpaint(f"{n} {k}", k) for k, n in counts.items())
        + f" (shipyard study status {args.study}; shipyard serve follows them)")
  return 0


def cmd_study_trials(y: Yard, args):
  raise ValueError(f"study trials is no more: what Try submitted is among the study's runs (shipyard study status {args.study}; "
                   f"shipyard study reset {args.study} ID deletes one)")


class NoTrial(argparse.Action):
  """--trial, of before: an error saying what is so now."""

  def __init__(self, option_strings, dest, **kw):
    super().__init__(option_strings, dest, nargs=0, help=argparse.SUPPRESS)

  def __call__(self, parser, namespace, values, option=None):
    parser.error("--trial is no more: what Try submitted is among the study's runs (name one by its id, as study status shows it)")


def cmd_study_build(y: Yard, args):
  """Build what the study's runs need, without submitting them (then: study submit)."""
  r, titles = y.build_runs(args.study, repin=args.repin, only=args.point or None, on=ons(y, args.on)), y.config().titles()
  for x in r["problems"]:
    print(paint(f"problem: {said(titles, x)}", "failed"))
  print(f"{r['total']} builds needed, {len(r['builds'])} to build" + ("" if r["builds"] else ": all up to date or under way"))
  return run_jobs(y, args, r["builds"]) if r["builds"] else 0


def cmd_study_moved(y: Yard, args):
  """Where the files of runs are whose path is one of before (trial/runs/…/r1, e.g. in a note)."""
  tries = list(dict.fromkeys([args.path, re.sub(r"\\(.)", r"\1", args.path)]))  # (one pasted inside quotes: its backslashes, as the page shows it, out)
  got = path = None
  for p in tries:
    try:
      g = y.moved_to(p)
    except ValueError:
      if got is None and p == tries[-1]:
        raise
      continue
    if got is None or g or Path(p).expanduser().exists():
      got, path = g, p
    if got or Path(p).expanduser().exists():
      break
  before = False
  for x in got:
    if x["before"] and not before:
      before = True
      print("There before it (each kept aside when its point was tried again): a note of then means the one of its time")
    print(f"{sh_path(x['path'])}  (run #{x['run']}" + (f", {day_time(x['at'])}" if x["at"] else "") + (", deleted since" if x["state"] is None else "" if not x["stays"] else ": not moved")
          + (": not there" if x["state"] and not x["there"] else "") + ")")
  if not got:
    there = Path(path).expanduser().exists()
    print(f"{sh_path(path)}: " + ("there (no run's files moved from it)" if there else "no run had its files there"))
    return 0 if there else 1
  return 0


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
  if is_points(y, args):
    return cmd_points_status(y, args)
  y.study(args.study)
  y.poll_runs(force_study=args.study)
  for t in y.starting:
    t.join()
  with y.one_answer():
    p, titles = y.study_plan(args.study), y.config().titles()
  runs, gone = [r for r in p["runs"] if r["run"]], p["gone"]
  if args.batch is not None:  # (its runs only, each)
    b = next((b for b in p["batches"] if b["id"] == args.batch), None)
    if not b:
      raise ValueError(f"{args.study}: no Try or Run #{args.batch} with runs (shipyard study batches {args.study})")
    print(batch_text(b))
    print_runs([r for r in runs + gone if r["run"]["batch"] == b["id"]], args, titles=titles)
    return 0
  if not runs and not gone:
    print(f"{args.study}: nothing submitted yet (shipyard study plan {args.study})")
    return 0
  hours = sum(r["run"]["node_hours"] or 0 for r in runs + gone)
  print(f"{args.study}: {counts_text(p['counts'])}" + (f"; {hours:.2f} node-hours" if hours else ""))
  for t, m in p["machines"].items():
    print(f"{label(titles, 'targets', t)}: {m['state']}: {m['text']}")
  if args.all:
    print_runs(runs + gone, args, titles=titles)
    return 0
  at = defaultdict(list)  # (a point on a target: its runs, the newest last)
  for r in sorted(runs, key=lambda r: (r["run"]["queued"] or 0, r["run"]["id"])):
    at[(r["target"], r["point"])].append(r)
  print_runs([dict(shown_run(rs, lambda r: r["run"]["counts"], lambda r: r["warm"]), slug=k[1]) for k, rs in at.items()], args, titles=titles,
             note=lambda rs: f"  ({min(rs[0]['have'].values())}/{max(1, p['repeats'] - p['warmup'])}"
             + (f", {n} other{'s' if n > 1 else ''}" if (n := len(at[(rs[0]['target'], rs[0]['slug'])]) - 1) else "") + ")")
  if gone:
    off = sum(r["run"]["state"] in FINAL and bool(r["run"]["off"] or r["run"]["aside"]) for r in gone)  # (the line above leaves them out)
    print(f"no longer in the study: {len(gone)} run{'s' if len(gone) > 1 else ''}" + (f", {off} of them not to count" if off else "") + " (--all)")
  return 0


def cmd_study_batches(y: Yard, args):
  """The study's Tries and Runs, the newest first; their notes, whether they count; one deleted."""
  if is_points(y, args):
    return cmd_points_collects(y, args)
  if args.delete is not None:
    b = next((b for b in y.study_batches(args.study) if b["id"] == args.delete), None)
    kept = y.batch_runs_kept(args.study, args.delete)
    runs = kept["runs"]
    print(batch_text(b) if b else f"#{args.delete}: no runs")
    kb = lambda k: gb(sum(r[k] or 0 for r in runs))  # noqa: E731
    print(f"Deleted: its {len(runs)} run{'s' if len(runs) != 1 else ''}, {kb('kb')} here (their files copied back), {kb('remote_kb')} on the machines (their directories). It cannot be undone.")
    if n := sum(r["fetchable"] for r in runs):
      print(paint(f"{n} run{'s' if n > 1 else ''} still miss{'es' if n == 1 else ''} files that Fetch could copy back: shipyard study fetch {args.study} --batch {args.delete}", "outdated"))
    for m in kept["machines"]:  # (what they take there is not known, and cannot be deleted)
      print(paint(f"{m['machine']}: {m['error']}: its directories there stay", "failed"))
    if not args.yes and (not sys.stdin.isatty() or input("Delete them? [y/N] ").strip().lower() not in ("y", "yes")):
      print("Nothing deleted.")
      return 0
    out = y.delete_batch(args.study, args.delete)
    print(f"{out['deleted']} deleted" + "".join(paint(f"; {m['machine']}: {m['error']}", "failed") for m in out["machines"]))
    return 1 if out["machines"] else 0
  for bid, kw in [*([(args.note[0], {"note": args.note[1]})] if args.note else []), *((i, {"counts": False}) for i in args.dont_count or []),
                  *((i, {"counts": True}) for i in args.count or [])]:
    if not str(bid).isdigit():
      raise ValueError(f"--note {bid}: the number of a Try or Run, then its note")
    y.set_batch(args.study, bid, **kw)
  with y.one_answer():
    batches = y.study_batches(args.study)
  for b in batches:
    print(batch_text(b))
  if not batches:
    print(f"{args.study}: nothing submitted yet (shipyard study plan {args.study})")
  return 0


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
  if is_points(y, args):
    return cmd_points_fetch(y, args)
  if args.look:
    return cmd_study_fetch_look(y, args)
  titles = y.config().titles()
  got = y.fetch_runs(args.study, args.run or None, args.batch, args.point, ons(y, args.on), wait=True)
  rows = [r for r in y.study_runs(args.study) if r["id"] in got["runs"]]
  for r in rows:
    print(fetched_line(titles, r, r["fetched"], r["missing"]))
  return fetched_end(titles, got, rows, lambda r: r["missing"], "run")


def cmd_study_accept(y: Yard, args):
  """The change since runs ran, shown, then accepted for them (or not any more): they are current, and count."""
  if is_points(y, args):
    return cmd_points_accept(y, args)
  if not args.run and args.batch is None:
    raise ValueError("which runs? --run ID or --batch N")
  titles, runs = y.config().titles(), args.run or None
  got = y.changes_of(args.study, runs, args.batch, accepted=args.undo)
  n = sum(len(g["runs"]) for g in got["groups"])
  if got["short"] and not args.undo:
    print(f"{got['short']} run{'s lack' if got['short'] > 1 else ' lacks'} a value the study puts in one run since: give it first (study assume {args.study})")
  if got["failed"] and not args.undo:
    print(f"{got['failed']} outdated run{'s' if got['failed'] > 1 else ''} did not complete: {'they do' if got['failed'] > 1 else 'it does'} not count either way")
  if not n:
    print("None of them is accepted as current." if args.undo else "Nothing to accept." if got["short"] or got["failed"] else "None of them is outdated: nothing to accept.")
    return 0
  for g in got["groups"]:
    print(", ".join(f"#{r['id']} {label(titles, 'targets', r['target'])} {r['slug']}" for r in g["runs"]))
    print("\n".join(f"  {x}" for x in change_lines(g["items"])))
    if len(g["runs"]) > 1:
      print(f"  (of #{g['of']}; " + ("the others have the same change" if g["sure"] else "how the others ran was not kept: not known to be the same") + ")")
  of = f"{n} run{'s' if n > 1 else ''}"
  if not args.yes and (not sys.stdin.isatty() or input(f"{of}: " + ("not accepted any more: outdated again? [y/N] " if args.undo else "accept as current: this change does not matter? [y/N] ")).strip().lower() not in ("y", "yes")):
    print("Nothing changed (-y: without asking).")
    return 0
  out = y.accept(args.study, undo=args.undo, changes={r["id"]: r["change"] for g in got["groups"] for r in g["runs"]})
  k = len(out["runs"])
  print(f"{k} run{'s' if k != 1 else ''} " + ("outdated again" if args.undo else f"accepted as current, {out['count']} count{'s' if out['count'] == 1 else ''}"))
  for ids, why in ((out["changed"], "changed since: look again"), (out["unknown"], "not accepted: how it would run now does not work out (study plan says why)")):
    if ids:
      print(paint(f"{', '.join(f'#{i}' for i in ids)}: {why}", "failed"))
  return 1 if out["changed"] or out["unknown"] else 0


def cmd_study_count(y: Yard, args):
  """Runs to count again, also those of a Try or Run that does not (they by themselves), or (dont-count) not any more: at once, the results anew."""
  if is_points(y, args):
    return cmd_points_count(y, args)
  n = y.dont_count(args.study, [[i, None] for i in args.runs], off=args.off)
  s = y.study(args.study)
  states = y.run_states(s, y.q(f"SELECT * FROM runs WHERE study=? AND id IN ({','.join('?' * len(args.runs))})", (s.name, *args.runs)))
  for i in dict.fromkeys(args.runs):
    e = states[i]
    say = "not to count" if args.off else "counts" if e["counts"] else \
      f"set to count, but it does not: {'outdated (study accept, if the change does not matter)' if e['current'] == 'outdated' else e['current'] or 'it did not complete'}"
    print(f"#{i}: {say}")
  print(f"{n} changed" if n else "Nothing changed: they were so already.")
  return 0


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
  if is_points(y, args):
    return cmd_points_cancel(y, args)
  n = y.cancel_study(args.study, args.points or None, ons(y, args.on))
  print(f"{n} runs cancelled" + (" (submitted ones: once their jobs are gone; shipyard study status shows it)" if n else ""))


def find_run(y: Yard, study, point, target=None, rep=None) -> dict:
  target, titles = target_id(y, target), y.config().titles()
  rows = [r for r in y.study_runs(study) if (point.isdigit() and r["id"] == int(point)) or r["slug"] == point]
  rows = [r for r in rows if (not target or target in (r["target"], base_of(r["target"]))) and (not rep or r["rep"] == rep)]
  if not rows:
    raise ValueError(f"{study}: no run {point}" + (f" on {label(titles, 'targets', target)}" if target else "") + (f", repeat {rep}" if rep else "")
                     + " (points: shipyard study status)")
  if len(rows) > 1:
    raise ValueError(f"{study} {point}: {len(rows)} runs (" + ", ".join(f"{label(titles, 'targets', r['target'])} {rep_text(r)}, id {r['id']}" for r in rows)
                     + "): --target and --rep choose, or its id")
  return rows[0]


def cmd_study_log(y: Yard, args):
  if is_points(y, args):
    return cmd_points_log(y, args)
  r = find_run(y, args.study, args.point, args.target, args.rep)
  shown = {"stdout": "", "stderr": ""}
  while True:
    out = y.run_files_log(r["id"], args.bytes)
    for k in ("stdout", "stderr"):
      text = out[k]
      if text != shown[k]:
        new = text[len(shown[k]):] if text.startswith(shown[k]) else text
        if new:
          print((f"--- {k}\n" if not shown[k] else "") + new.rstrip("\n"), file=sys.stderr if k == "stderr" else sys.stdout, flush=True)
        shown[k] = text
    if not args.follow or out["state"] not in ("waiting", "submitting", "pending", "running"):
      break
    y.poll_runs(force_study=args.study)
    time.sleep(3)
  print(paint(f"--- {label(y.config().titles(), 'targets', r['target'])} {r['slug']} {rep_text(r)}: {run_text(y.run_brief(y.one('SELECT * FROM runs WHERE id=?', (r['id'],))))}", "done"))


def cmd_study_history(y: Yard, args):
  if is_points(y, args):
    return cmd_points_history(y, args)
  r = find_run(y, args.study, args.point, args.target, args.rep)
  print(f"{args.study}: {label(y.config().titles(), 'targets', r['target'])} {r['slug']} {rep_text(r)} (run {r['id']})")
  when = lambda t: f"{time.localtime(t).tm_mday:2d} {time.strftime('%b %H:%M:%S', time.localtime(t))}"  # noqa: E731
  kept, evs = False, y.run_history(r["id"])
  end = next((e for e in reversed(evs) if e["what"] == r["state"]), None) if mixed_steps(r.get("steps"), r["state"]) else None
  for e in evs:
    if not e["known"] and not kept:
      kept = True
      print("  (of before, shipyard kept its times only, not each state:)")
    late = f"  (seen {when(e['seen'])})" if e["seen"] and e["at"] and e["seen"] - e["at"] > 60 else ""
    say = f"{MIXED} ({e['say']})" if e is end else e["say"]  # (its end, of a run some of whose steps failed, not all)
    print(f"{when(e['at'])}  {mpaint(say, e['what'], e is end)}{late}")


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
  if is_points(y, args):
    return cmd_points_errors(y, args)
  r = find_run(y, args.study, args.point, args.target, args.rep)
  x = y.run_failures(r["id"])
  where = lambda f, line: sh_path(f) + (f":{line}" if line else " (near its end)")  # noqa: E731
  print(f"{args.study}: {label(y.config().titles(), 'targets', r['target'])} {r['slug']} {rep_text(r)} (run {r['id']}): "
        + run_text(y.run_brief(y.one("SELECT * FROM runs WHERE id=?", (r["id"],)))))
  if x.get("there"):
    print("  its files are not here: in its directory on the machine (shipyard study fetch copies back what it misses)")
  if x["not_launched"]:
    print(f"  {x['not_launched']} of its job script's launches did not run")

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
  if not x["errors"] and not x.get("there"):
    print("  no error message in its files here" + (f": {r['error']}" if r.get("error") else ""))


def cmd_study_reset(y: Yard, args):
  if is_points(y, args):
    return cmd_points_reset(y, args)
  r = find_run(y, args.study, args.point, args.target, args.rep)
  out = y.reset_run(r["id"])
  print(f"{args.study}: {label(y.config().titles(), 'targets', r['target'])} {r['slug']} {rep_text(r)} deleted" + (paint(f"; {out['error']}", "failed") if out["error"] else ""))
  return 1 if out["error"] else 0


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
  p = sub.add_parser("study", help="Studies: runs of a code over parameters (shipyard study -h).")
  ss = p.add_subparsers(dest="scmd", required=True)
  q = ss.add_parser("list", help="The studies the configuration registers (studies = [globs]), with their runs.")
  q.set_defaults(fn=cmd_study_list)
  q = ss.add_parser("plan", help="Its runs, the builds they need, node-hours, problems (submits nothing). Of a study of data "
                    "points: what Collect… of the repeats chosen would do (default: those to do, failed or not run): shapes, jobs, times.")
  q.add_argument("study")
  sel_args(q)
  q.add_argument("--next", action="store_true", help="Of each data point only the next repeat (its warm-up first).")
  q.set_defaults(fn=cmd_study_plan)
  add_points_parsers(ss)
  q = ss.add_parser("submit", help="Build what its runs need and submit them as their builds finish: each point up to "
                    "the study's repeats of runs that count (under way, or completed and not outdated; a Try's too). The runs "
                    "there are stay as they ran: a new one is the next repeat of its point.")
  q.add_argument("study")
  q.add_argument("--again", action="store_true", help="A batch more of each point (with --point: of those points): the "
                 "study's repeats (warm-up ones first); the runs there are stay.")
  q.add_argument("--runs", type=int, metavar="N", help="With --again: N runs of each point (default: the study's "
                 "repeats but its warm-up ones).")
  q.add_argument("--warmup", type=int, metavar="N", help="With --again: N more warm-up runs first (default: none but those a "
                 "point has not yet).")
  q.add_argument("--repin", action="store_true", help="Pin the commit the variant builds now (commit = \"pin\").")
  q.add_argument("--point", action="append", help="Only this point (its name in status; several: repeat).")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (its id or title; several: repeat; "
                 "default: all), e.g. not again on the others.")
  q.add_argument("-d", "--detach", action="store_true", help="Return at once (the builds and the submission go on).")
  q.set_defaults(fn=cmd_study_submit)
  q = ss.add_parser("try", help="One run of each of the points named on the machines named, to check that the study runs and "
                    "its values come back. It is a run of the study like any other: study submit adds what is missing.")
  q.add_argument("study")
  q.add_argument("--point", action="append", required=True, help="This point (its name in status; several: repeat).")
  q.add_argument("--on", action="append", required=True, metavar="MACHINE", help="On this machine or MACHINE%%ENV (its id or title; several: repeat).")
  q.add_argument("--values", action="append", metavar="NAME=V,V", help="Only these values of NAME (also of the code, the "
                 "variant, values in one run: a run has only those); several names: repeat.")
  q.add_argument("--repin", action="store_true", help="Pin the commit the variant builds now (commit = \"pin\").")
  q.add_argument("-d", "--detach", action="store_true", help="Return at once (the builds and the submission go on).")
  q.set_defaults(fn=cmd_study_try)
  q = ss.add_parser("verify", help="Verify its job scripts on the machines (with what is built): on a login node, in "
                    "the run's uenv, the run environment is loaded, the programs launched found and ldd run on them (every "
                    "library found?). submit and try notice machines not verified (or changed since).")
  q.add_argument("study")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (its id or title; several: repeat; "
                 "default: all).")
  q.add_argument("--show", action="store_true", help="Only show what is verified (asks the machines nothing).")
  q.add_argument("--commands", action="store_true", help="What to type in a shell on the machine to do the check by hand, for each "
                 "(without: for those that failed).")
  q.set_defaults(fn=cmd_study_verify)
  q = ss.add_parser("trials")  # (of before: says what is so now)
  q.add_argument("study")
  q.add_argument("--delete", action="store_true", help=argparse.SUPPRESS)
  q.set_defaults(fn=cmd_study_trials)
  q = ss.add_parser("moved", help="Where a run's files are now whose path is one of before a study's runs were one pool (in a note, a "
                    "script): DIR/trial/runs/…/r1, DIR/trial/kept/…, DIR/runs/…/r1, a file in it, or a directory above (each run's).")
  q.add_argument("path")
  q.set_defaults(fn=cmd_study_moved)
  q = ss.add_parser("build", help="Build what its runs need (not up to date), without submitting them: check the "
                    "builds, then study submit (which uses them).")
  q.add_argument("study")
  q.add_argument("--repin", action="store_true", help="Pin the commit the variant builds now (commit = \"pin\").")
  q.add_argument("--point", action="append", help="Only what this point needs (its name in status; several: repeat).")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (its id or title; several: repeat; "
                 "default: all), e.g. not again on the others.")
  q.add_argument("-d", "--detach", action="store_true", help="Return at once (the builds go on).")
  q.set_defaults(fn=cmd_study_build)
  q = ss.add_parser("status", help="Its runs (asks the machines now), with their state and metrics: of each point the one that counts "
                    "(else the newest), how many count of the study's repeats, how many others it has.")
  q.add_argument("study")
  q.add_argument("--batch", type=int, metavar="N", help="The runs of this Try or Run only (its number in study batches).")
  q.add_argument("--all", action="store_true", help="Every run, also those no longer in the study.")
  q.add_argument("--trial", action=NoTrial)
  q.set_defaults(fn=cmd_study_status)
  q = ss.add_parser("batches", help="Its Tries and Runs, the newest first: which values, where, how their runs are now, when, "
                    "their note.")
  q.add_argument("study")
  q.add_argument("--note", nargs=2, metavar=("N", "TEXT"), help="A note on Try or Run #N ('': none).")
  q.add_argument("--dont-count", type=int, action="append", metavar="N", help="The runs of #N do not count: no repeats of the study, "
                 "not in its results (several: repeat).")
  q.add_argument("--count", type=int, action="append", metavar="N", help="They count again.")
  q.add_argument("--delete", type=int, metavar="N", help="Delete the runs of #N (as study reset does each), after showing what goes.")
  q.add_argument("-y", "--yes", action="store_true", help="With --delete: without asking.")
  q.set_defaults(fn=cmd_study_batches)
  q = ss.add_parser("fetch", help="Copy back the files its completed runs miss (files missing: e.g. an output added since they "
                    "ran), from their directories on the machines, and take their values anew. Nothing here is replaced.")
  q.add_argument("study")
  q.add_argument("--batch", type=int, metavar="N", help="Only of the runs of this Try or Run (its number in study batches).")
  q.add_argument("--run", type=int, action="append", metavar="ID", help="Only of this run (its id; several: repeat).")
  q.add_argument("--point", action="append", help="Only of the runs of this point (its name in status; several: repeat).")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (its id or title; several: repeat; "
                 "default: all).")
  q.add_argument("--look", action="store_true", help="Only look: what each run misses, whether it is on the machine, what Fetch "
                 "would copy; nothing is copied.")
  q.set_defaults(fn=cmd_study_fetch)
  q = ss.add_parser("accept", help="Accept as current: shows what changed since outdated runs ran, and takes them as current for "
                    "this change (one that does not matter, e.g. a comment). A further change makes them outdated again.")
  q.add_argument("study")
  q.add_argument("--run", type=int, action="append", metavar="ID", help="This run (its id; several: repeat).")
  q.add_argument("--batch", type=int, metavar="N", help="The outdated runs of this Try or Run (its number in study batches).")
  q.add_argument("--undo", action="store_true", help="Not any more: outdated again.")
  q.add_argument("-y", "--yes", action="store_true", help="Without asking.")
  q.set_defaults(fn=cmd_study_accept)
  for cmd, off, say in (("count", False, "Count these runs again (repeats of their points, in the results), also those of a Try or Run that does not "
                        "count: they by themselves (an outdated one once it is accepted)."),
                       ("dont-count", True, "These runs do not count: no repeats of their points, not in the results (they stay; Run… then runs what is "
                        "missing). For all the runs of a Try or Run: study batches --dont-count.")):
    q = ss.add_parser(cmd, help=say)
    q.add_argument("study")
    q.add_argument("runs", nargs="+", type=int, metavar="RUN", help="Its id (in study status).")
    q.set_defaults(fn=cmd_study_count, off=off)
  q = ss.add_parser("assume", help="What the runs there are had of a value the study varies since they ran (Q=1): they are then "
                    "runs of its points with it, current or outdated; their own values stay as they ran. No value: the runs that lack one.")
  q.add_argument("study")
  q.add_argument("values", nargs="*", metavar="NAME=VALUE", help="One value each (NAME=: not known again).")
  q.add_argument("--run", type=int, action="append", metavar="ID", help="Only this run, also if it was given one before (its id; several: "
                 "repeat; default: all that lack the name and were given none).")
  q.add_argument("--batch", type=int, metavar="N", help="Only the runs of this Try or Run (its number in study batches), also if given one before.")
  q.set_defaults(fn=cmd_study_assume)
  q = ss.add_parser("results", help="Write its results table, of the runs that count (if it changed), and print it; --data: print that of other runs.")
  q.add_argument("study")
  q.add_argument("--data", metavar="SPEC", help=f"The runs: {SPEC_HELP.replace('%', '%%')}; or the name of a saved selection (study select). Printed only.")
  q.add_argument("--summary", action="store_true", help="With --data: the repeats combined (summary.csv), if the study combines them.")
  q.add_argument("--trial", action=NoTrial)
  q.set_defaults(fn=cmd_study_results)
  q = ss.add_parser("select", help="Its saved selections of runs (study results --data NAME; data = \"NAME\" of a plot): which runs each takes.")
  q.add_argument("study")
  q.add_argument("--save", nargs=2, metavar=("NAME", "SPEC"), help=f"Save one under NAME (instead of one saved under it before): {SPEC_HELP.replace('%', '%%')}.")
  q.add_argument("--delete", metavar="NAME", help="Delete a saved one (the runs stay).")
  q.set_defaults(fn=cmd_study_select)
  q = ss.add_parser("cancel", help="Cancel its runs under way (only of these points).")
  q.add_argument("study")
  q.add_argument("points", nargs="*")
  q.add_argument("--on", action="append", metavar="MACHINE", help="Only on this machine or MACHINE%%ENV (its id or title; several: repeat; "
                 "default: all), e.g. not again on the others.")
  q.add_argument("--trial", action=NoTrial)
  q.set_defaults(fn=cmd_study_cancel)
  q = ss.add_parser("log", help="The end of a run's stdout and stderr.")
  q.add_argument("study")
  q.add_argument("point", help="Its point as status names it (or the run's id).")
  q.add_argument("--target", help="The machine or MACHINE%%ENV, its id or title (if it runs on several).")
  q.add_argument("--rep", type=int, help="Which of its runs that count: 1, 2 … (if there are several).")
  q.add_argument("-f", "--follow", action="store_true", help="Until it ends.")
  q.add_argument("--bytes", type=int, default=20000, help="How much of the end (default 20000).")
  q.add_argument("--trial", action=NoTrial)
  q.set_defaults(fn=cmd_study_log)
  q = ss.add_parser("history", help="A run's history: each state it went through with its time (as shipyard saw it), and "
                    "what was done with it (copied back, fetched, accepted, …); the first on top.")
  q.add_argument("study")
  q.add_argument("point", help="Its point as status names it (or the run's id).")
  q.add_argument("--target", help="The machine or MACHINE%%ENV, its id or title (if it runs on several).")
  q.add_argument("--rep", type=int, help="Which of its runs that count: 1, 2 … (if there are several).")
  q.set_defaults(fn=cmd_study_history)
  q = ss.add_parser("errors", help="A run's errors, each once (where else it was too), under each failed job step those of its "
                    "file, each with its file:line; of its files copied back.")
  q.add_argument("study")
  q.add_argument("point", help="Its point as status names it (or the run's id).")
  q.add_argument("--target", help="The machine or MACHINE%%ENV, its id or title (if it runs on several).")
  q.add_argument("--rep", type=int, help="Which of its runs that count: 1, 2 … (if there are several).")
  q.set_defaults(fn=cmd_study_errors)
  q = ss.add_parser("reset", help="Delete a run: its directory on the machine, its files copied back, its row in the "
                    "results and its state removed (not while it is under way); the other runs of its point stay "
                    "(submit runs the point anew if it is then short of its repeats).")
  q.add_argument("study")
  q.add_argument("point", help="Its point as status names it (or the run's id).")
  q.add_argument("--target", help="The machine or MACHINE%%ENV, its id or title (if it runs on several).")
  q.add_argument("--rep", type=int, help="Which of its runs that count: 1, 2 … (if there are several).")
  q.add_argument("--trial", action=NoTrial)
  q.set_defaults(fn=cmd_study_reset)
  q = ss.add_parser("copy", help="A new study of its settings as saved (study.toml, its title changed, and the files it names) and "
                    "its pinned commits, nothing else: no runs, Tries, results, selections; its history starts anew (copied from "
                    "it). Prints the new id and the commits it took.")
  q.add_argument("study", help="The study to copy, its id or title.")
  q.add_argument("--id", help="The new study's id (default: the next number).")
  q.add_argument("--title", help="Its title (default: \"… (copy)\").")
  q.add_argument("--location", help="Where it goes: a directory of the studies globs, or the glob (default: the original's).")
  q.set_defaults(fn=cmd_study_copy)
  q = ss.add_parser("convert", help="Make it a study of data points: its job script's launches step scripts, its runs jobs and attempts "
                    "(the same files, here and on the machines). Shows the new study.toml as a diff and what its runs become; backups "
                    "first (study.toml, its job scripts, the database once: *.before-points). Not while runs of it are under way.")
  q.add_argument("study")
  q.add_argument("--show", action="store_true", help="Only show what it would be; nothing is written.")
  q.set_defaults(fn=cmd_study_convert)
  q = ss.add_parser("drive")  # (internal: submit -d)
  q.add_argument("study")
  q.set_defaults(fn=cmd_study_drive)
