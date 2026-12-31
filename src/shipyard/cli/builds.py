"""The build commands: status, update and the stages, show, explain, logs, warnings, prune, connect, machine test."""

from __future__ import annotations
import json
import logging
import re
import subprocess
import sys
import threading
import time
from collections import defaultdict
from typing import TYPE_CHECKING

from ..oneconn import SSH_BASE
from ..common import ACTIVE, HUB_DIR, JOB_KINDS, KIND_LABEL, POLL_SECONDS
from ..logs import LOG_PARTS, PhaseFilter, tests_text
from ..machinetest import test_ok
from ..names import env_of, on_branch, parse_spec, sh_path, spec_splits
from .text import (first_line, paint, gb, ago, fmt_s, remote_text, STATUS_FILTERS, like, t_ok, status_text, explain_text, label, spec_text,
                   target_word)

if TYPE_CHECKING:
  from ..yard import Yard


def cmd_status(y: Yard, args):
  mx = y.matrix()
  if not mx["machines"] or not mx["rows"]:
    print(f"Nothing configured yet ({sh_path(str(y.config_path))}): add machines and codes on the page (shipyard serve), "
          f"or start from {sh_path(str(HUB_DIR / 'shipyard.example.toml'))}")
  terms = [a for x in args.specs for t in re.split(r"[\s,]+", x) if t for a in spec_splits(t)]  # (any reading)
  states = [k for k in STATUS_FILTERS if getattr(args, k)]
  titles = mx.get("titles")

  def shown(c):
    return (not terms or any(t_ok(t, c, titles) for t in terms)) and (not states or any(STATUS_FILTERS[k](c) for k in states))
  rows = [dict(r, cells={m: c for m, c in r["cells"].items() if shown(c)}) for r in mx["rows"]]
  rows = [r for r in rows if r["cells"]]
  if (terms or states) and not rows:
    print("Nothing matches.")
  for m in mx.get("no_envs", []):
    print(f"{label(titles, 'machines', m)}: no environment, nothing is built there (add [machines.{m}.envs.NAME] with its env lines)")
  tdesc = {m["name"]: " · ".join(x for x in (first_line(m["description"]), m["env_description"]) if x) for m in mx["machines"]}
  cdesc = lambda r: " · ".join(x for x in (first_line(r["description"]), r.get("variant_description")) if x)  # noqa: E731
  grey = lambda d: "  " + paint(f"— {d}", "cancelled") if d else ""  # noqa: E731
  if args.by == "machine":  # (machines, environments; the codes built there)
    for t in [m["name"] for m in mx["machines"]]:
      cells = [(r, r["cells"][t]) for r in rows if t in r["cells"]]
      if cells:
        print(label(titles, "targets", t) + grey(tdesc.get(t)))
        for r, c in cells:
          name = label(titles, "codes", r["code"], "" if r["variant"] == "default" else f":{r['variant']}")
          print(f"  {name:<20} {paint(c['state'], c['state']):<22} {status_text(c)}" + grey(cdesc(r)))
    return
  for row in rows:
    name = label(titles, "codes", row["code"], "" if row["variant"] == "default" else f":{row['variant']}")
    local = next(iter(row["cells"].values()), {}).get("local", {}) if row["cells"] else {}
    head = (f"{local['sha'][:10]}{on_branch(local)}" + (" +changes" if local.get("dirty") else "")) if local.get("sha") \
      else local.get("error", "")
    rt = remote_text(row.get("remote") or {})
    print(f"{name}" + grey(cdesc(row)) + f"  ({sh_path(row['path'])}: {head})" + (f"  {rt}" if rt else ""))
    for m, c in row["cells"].items():
      print(f"  {label(titles, 'targets', m):<12} {paint(c['state'], c['state']):<22} {status_text(c)}" + grey(tdesc.get(m)))


def cmd_remote(y: Yard, args):
  cfg = y.config()
  titles, pats = cfg.titles(), [spec_splits(spec)[0][0] or "*" for spec in args.specs]
  codes = [c for c in cfg.codes if any(like(titles, "codes", c, p) for p in pats)] \
    if args.specs else list(cfg.codes)
  if args.specs and not codes:
    raise ValueError("No code matches")
  if args.fetch:
    for code in codes:
      for v in cfg.variants(code):
        try:
          y.fetch_remote(code, v)
          print(f"fetched {label(titles, 'codes', code, '' if v == 'default' else f':{v}')}")
        except ValueError as e:
          print(f"{label(titles, 'codes', code, '' if v == 'default' else f':{v}')}: {e}")
  else:
    y.check_remotes(codes)  # (errors: in the lines below)
  for code in codes:
    for v in cfg.variants(code):
      r = y.remote_info(code, v, detail=args.verbose)
      name = label(titles, "codes", code, "" if v == "default" else f":{v}")
      src = f"{r.get('remote')}/{r.get('ref')}" if r.get("ref") else r.get("why", r.get("kind", ""))
      print(f"{name:<20} {src:<24} {remote_text(r, plain=True)}")
      for c in r.get("on_remote", []):
        print(f"    ↓ {c['sha'][:10]} {c['subject']} ({c['author']}, {ago(c['time'])})")
      for c in r.get("not_pushed", []):
        print(f"    ↑ {c['sha'][:10]} {c['subject']}")
      for f in r.get("changed_files", []) + r.get("untracked_files", []):
        print(f"    ✎ {f}")


def cmd_show(y: Yard, args):
  for spec in args.spec:
    for code, machine, variant in y.expand(spec):
      m = y.machine(machine)
      root = y.root(m, resolve=args.resolve) if not m.disconnected else None
      r = y.render(code, machine, variant, root)
      print(f"### {spec_text(y.config().titles(), code, machine, variant)}" + ("" if root else "  (root not resolved yet: --resolve asks the machine)"))
      if r["needs"]:
        print("# needs: " + ", ".join(f"{d}:{v}" for d, v in r["needs"].items()))
      print(f"# env.sh\n{r['env_sh']}" + (f"# configure.sh\n{r['configure_sh']}" if r["configure_sh"] else "")
            + f"# build.sh\n{r['build_sh']}")


def cmd_explain(y: Yard, args):
  for spec in args.spec:
    for code, machine, variant in y.expand(spec):
      m = y.machine(machine)
      root = y.root(m, resolve=False) if not m.disconnected else None
      r = y.render(code, machine, variant, root, explain=True)
      print(f"### {spec_text(y.config().titles(), code, machine, variant)}")
      print(explain_text(r["explain"], args.command))


def follow(y: Yard, ids: list[int], phase=None):
  """Print the logs of the builds as they run, in order (only phase: prep, configure or build);
  returns whether all succeeded."""
  pending, ok, titles = list(dict.fromkeys(ids)), True, y.config().titles()
  for bid in pending:
    offset, announced, only = 0, False, PhaseFilter(phase)
    while True:
      b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
      if b["state"] in ("queued", "starting"):
        if not announced:
          print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid}: {spec_text(titles, b['code'], b['machine'], b['variant'])} "
                      f"{b['state']}", "queued"), flush=True)
          announced = True
        time.sleep(1)
        continue
      try:
        text, offset, state, size = y.read_log(bid, offset)
      except Exception as e:
        text, state, size = f"[shipyard] reading the log failed: {e}\n", b["state"], offset
      behind = offset < size and bool(text)  # (more of the log than one read gives)
      sys.stdout.write(only(text, final=state not in ACTIVE and not behind))
      sys.stdout.flush()
      if behind:
        continue
      if state not in ACTIVE:
        b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
        t = json.loads(b["tests"] or "null")
        print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid}: {spec_text(titles, b['code'], b['machine'], b['variant'])} {b['state']}"
                    + (f" ({b['error']})" if b["error"] else "") + (f" ({tests_text(t)})" if t and b["kind"] != "test" else ""),
                    b["state"]), flush=True)
        ok = ok and b["state"] == "done"
        break
      time.sleep(2)
  return ok


def start_engine(y: Yard):
  threading.Thread(target=y.scheduler, daemon=True).start()
  threading.Thread(target=y.poller, daemon=True).start()


def cmd_update(y: Yard, args):
  """Update: what is needed (the codes it needs first if stale), configure if needed, build, install."""
  specs = [s for spec in args.spec for s in y.expand(spec)]
  ids = y.request(specs, deps=not args.no_deps, tests=args.test)
  return run_jobs(y, args, ids)


def cmd_stage(y: Yard, args):
  """One stage alone: configure, build (compile), install, or clean."""
  stage = {"build": "compile"}.get(args.cmd, args.cmd)
  specs = [s for spec in args.spec for s in y.expand(spec)]
  wipe = stage == "clean" and getattr(args, "install", False)
  if stage == "clean" and not args.yes and sys.stdin.isatty():
    names = ", ".join(spec_text(y.config().titles(), *s) for s in specs)
    what = ("the build directory and the install prefix" if wipe else "the build directory")
    if input(f"Remove {what} of {names} (and untracked files in shipyard's checkout"
             f"{'' if wipe else '; the install prefix stays'})? [y/N] ").strip().lower() not in ("y", "yes"):
      print("Nothing removed.")
      return 0
  return run_jobs(y, args, y.request_stage(specs, stage, " ".join(getattr(args, "target", None) or []) or None, wipe))


def run_jobs(y: Yard, args, ids):
  every, titles = sorted({i for i in ids if i} | {a for i in ids if i for a in waits_for(y, i)}), y.config().titles()
  for bid in every:
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    print(f"{KIND_LABEL[b['kind'] or 'build']} {bid}: {spec_text(titles, b['code'], b['machine'], b['variant'])} ({b['state']})")
  if args.detach:
    drive_in_background(y, args, every)
    return 0
  start_engine(y)
  try:
    return 0 if follow(y, every) else 1
  except KeyboardInterrupt:
    for t in y.starting:  # (a build being shipped: launched, or not, but not half)
      t.join()
    drive_in_background(y, args, every)
    return 130


def drive_in_background(y: Yard, args, ids):
  """A process of its own that starts the builds (also those that wait for others) and follows
  them until they ended; its output goes to drive.log in the state directory."""
  ids = [i for i in ids if y.one("SELECT state FROM builds WHERE id=?", (i,))["state"] in ACTIVE]
  if not ids:
    return
  with open(y.dir / "drive.log", "ab") as out:
    subprocess.Popen([sys.executable, "-m", "shipyard", "-c", str(y.config_path), "--state-dir", str(y.dir),
                      "drive", *map(str, ids)], stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
  print(f"The builds go on in the background (`shipyard log -f {ids[-1]}`, `shipyard status`, or the web page).")


def cmd_drive(y: Yard, args):
  logging.getLogger().setLevel(logging.INFO)
  start_engine(y)
  while y.q(f"SELECT 1 FROM builds WHERE id IN ({','.join('?' * len(args.ids))}) AND state IN ('queued', 'starting', 'running')",
            args.ids):
    time.sleep(POLL_SECONDS)
  time.sleep(1)


def waits_for(y: Yard, bid, seen=None) -> set:
  seen = set() if seen is None else seen
  for a in json.loads(y.one("SELECT after FROM builds WHERE id=?", (bid,))["after"] or "[]"):
    if a not in seen:
      seen.add(a)
      waits_for(y, a, seen)
  return seen


def resolve_build(y: Yard, what) -> int:
  if what is None:
    rows = y.q("SELECT id FROM builds ORDER BY id DESC LIMIT 1")
    if not rows:
      raise ValueError("No builds yet")
    return rows[0]["id"]
  if str(what).isdigit():
    return int(what)
  cfg = y.config()
  code, machine, variant = parse_spec(what, cfg)
  last = lambda t: y.last(code, t, variant or "default", kind=(*JOB_KINDS, "test"))  # noqa: E731
  if code and machine in cfg.machines and machine not in cfg.targets:  # (a machine, not its environment: the one built in)
    built = [t for t in cfg.target_names(machine) if last(t)]
    if len(built) > 1:
      titles = cfg.titles()
      raise ValueError(f"{what}: built in {' and '.join(target_word(titles, t) for t in built)}: name the environment "
                       f"({target_word(titles, machine)}%ENV)")
    machine = built[0] if built else machine
  b = last(machine) if code and machine else None
  if not b:
    raise ValueError(f"No build of {what}")
  return b["id"]


def part_source(y: Yard, args, part) -> int:
  """The job asked for; with a part and code@machine:variant, the last job that ran that part (e.g. the configure
  step before a Build alone)."""
  bid = resolve_build(y, args.build)
  if part and part != "prep" and args.build and not str(args.build).isdigit():
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    if b["state"] not in ACTIVE and part not in (y.sections_of(b) or {}):
      for o in y.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND id<? ORDER BY id DESC LIMIT 200",
                   (b["code"], b["machine"], b["variant"], bid)):
        if part in (y.sections_of(o) or {}):
          print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid} did not run {part}: "
                      f"that of {KIND_LABEL[o['kind'] or 'build']} {o['id']}", "queued"))
          return o["id"]
  return bid


def cmd_log(y: Yard, args):
  bid = part_source(y, args, args.phase)
  if args.follow:
    start_engine(y)
    return 0 if follow(y, [bid], args.phase) else 1
  text, offset, state, size = "", 0, None, 1
  while offset < size:  # (in chunks)
    chunk, offset, state, size = y.read_log(bid, offset)
    text += chunk
    if not chunk:
      break
  sys.stdout.write(PhaseFilter(args.phase)(text, final=True))
  b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
  print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid}: {spec_text(y.config().titles(), b['code'], b['machine'], b['variant'])} "
              f"{state}", state))
  y.looked_at(builds=[bid])  # (looked at: out of Needs attention; one not ended: nothing)


def cmd_builds(y: Yard, args):
  titles = y.config().titles()
  for b in y.q("SELECT * FROM builds ORDER BY id DESC LIMIT ?", (args.n,)):
    sha = f"{b['sha'][:10]}{on_branch(b)}{' +changes' if b['dirty'] else ''}" if b["sha"] else ""
    name = spec_text(titles, b["code"], b["machine"], b["variant"]) + (f" (of {b['tests_of']})" if b["kind"] == "test" and b["tests_of"] else "")
    t = json.loads(b["tests"] or "null")
    if t and b["kind"] != "test":
      b = dict(b, error=(b["error"] + "; " if b["error"] else "") + tests_text(t))
    print(f"{b['id']:>5}  {paint(format(b['state'], '<10'), b['state'])} {KIND_LABEL[b['kind'] or 'build']:<9} {name:<28} {sha:<28} "
          f"{ago(b['finished'] or b['started'] or b['queued']):>8}" + (f"  {b['error']}" if b["error"] else ""))


def cmd_cancel(y: Yard, args):
  for bid in args.ids:
    y.cancel(int(bid))
    print(f"build {bid}: cancelled" if y.one("SELECT state FROM builds WHERE id=?", (int(bid),))["state"] == "cancelled"
          else f"build {bid}: asked to stop")


def cmd_check(y: Yard, args):
  bad = False
  for spec in args.spec:
    for code, machine, variant in y.expand(spec):
      r = y.check(code, machine, variant)
      name = spec_text(y.config().titles(), code, machine, variant)
      if r["missing"]:
        bad = True
        print(paint(f"{name}: required environment variables not set: {', '.join(r['missing'])} "
                    f"(requires_env; set them in the env of the machine or of the code)", "failed"))
      if r["build"] is None:
        print(f"{name}: never built; the environment now:\n{r['fingerprint']}")
      elif r["diff"]:
        bad = True
        print(paint(f"{name}: the environment changed since build {r['build']}:", "stale"))
        print("\n".join("  " + l for l in r["diff"]))
      else:
        print(paint(f"{name}: the environment is as for build {r['build']}", "up to date"))
  return 1 if bad else 0


def cmd_test(y: Yard, args):
  """Test runs: the test step against what is built, nothing rebuilt."""
  ids = y.request_tests([s for spec in args.spec for s in y.expand(spec)], args.test)
  for bid in ids:
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    print(f"test run {bid}: {spec_text(y.config().titles(), b['code'], b['machine'], b['variant'])} ({b['state']})")
  if args.detach:
    drive_in_background(y, args, ids)
    return 0
  start_engine(y)
  try:
    ok = follow(y, ids, args.phase)
  except KeyboardInterrupt:
    drive_in_background(y, args, ids)
    return 130
  for bid in ids:
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    t = json.loads(b["tests"] or "null")
    for f in (t or {}).get("failed_tests", []):
      print(paint(f"  failed: {f['name']} ({f['why']})", "failed"))
  return 0 if ok else 1


def cmd_warnings(y: Yard, args):
  """The warnings and errors of a job, by part of its log (-p: one part; with code@machine:variant, of the last
  job that ran it), grouped by flag; the new ones (since the last successful job that ran that part) marked."""
  bid = part_source(y, args, args.part)
  b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
  d = y.diagnostics(bid)
  name = f"{KIND_LABEL[b['kind'] or 'build']} {bid}: {spec_text(y.config().titles(), b['code'], b['machine'], b['variant'])}"
  if d is None:
    print(f"{name} is {b['state']}: its warnings are counted when it ended")
    return 0
  every = [x for x in d["items"] if not args.part or x.get("phase", "build") == args.part]
  items = [x for x in every if not args.new or x.get("new")]
  order = {p: i for i, p in enumerate(LOG_PARTS)}
  items.sort(key=lambda x: (order.get(x.get("phase"), 9), x["kind"] != "error", not x.get("new"), x["flag"] or "~",
                            x["file"], x["line"] or 0))
  part = None
  for x in items:
    if x.get("phase") != part and not args.part:
      part = x.get("phase")
      print(paint(f"[{part}]", "queued"))
    loc = x["file"] + (f":{x['line']}" if x["line"] else "") + (f":{x['col']}" if x["col"] else "")
    tag = paint("error", "failed") if x["kind"] == "error" else paint("new", "stale") if x.get("new") else "     "
    print(f"{tag:<5} {loc}: {x['msg']}" + (f"  (x{x['n']})" if x["n"] > 1 else ""))
  flags = defaultdict(int)
  for x in every:
    if x["kind"] == "warning":
      flags[x["flag"] or "(no flag)"] += 1
  if args.part:
    w, e = sum(x["kind"] == "warning" for x in every), sum(x["kind"] == "error" for x in every)
    n = sum(1 for x in every if x.get("new"))
    print(f"--- {name}, {args.part}: {w} warning{'' if w == 1 else 's'}" + (f", {n} new" if n else "") + f", {e} errors")
  else:
    print(f"--- {name}: {d['warnings']} warning{'' if d['warnings'] == 1 else 's'} ({d['warnings_total']} lines)"
          + (f", {d['warnings_new']} new" if d.get("warnings_new") else "") + f", {d['errors']} errors"
          + (f", {d['cmake_warnings']} CMake warnings" if d["cmake_warnings"] else "")
          + (" — " + ", ".join(f"{p}: {v[0]}" + (f" + {v[1]} errors" if v[1] else "") for p, v in
                                sorted(d.get("parts", {}).items(), key=lambda kv: order.get(kv[0], 9))) if len(d.get("parts") or {}) > 1 else ""))
  if flags:
    print("    " + ", ".join(f"{k} {v}" for k, v in sorted(flags.items(), key=lambda kv: -kv[1])))


def cmd_build_type(y: Yard, args):
  """Show or set the build type (CMAKE_BUILD_TYPE) of code@machine:variant."""
  for code, machine, variant in y.expand(args.spec):
    name = spec_text(y.config().titles(), code, machine, variant)
    if args.value is None and not args.unset:
      bt = y.build_types(code, machine, variant)
      cell = y.cell(code, machine, variant).get("build_type") or {}
      where = ("by " + " = ".join(bt["scope"].split(":")[1:])) if bt["scope"].startswith("by:") else f"for the {bt['scope']}"
      print(f"{name}: {bt['detected'] or '(none)'}" + (f" (set {where})" if bt["set"] else "")
            + (f", built: {cell.get('built')}" if cell.get("built") and cell.get("built") != bt["detected"] else ""))
      if bt["unused"]:
        print(paint(f"  build_type {bt['set']} is set, but no command uses it: add {{cmake_build_type}} "
                    "(or -DCMAKE_BUILD_TYPE={build_type}) to the configure command", "failed"))
      print("  choices: " + ", ".join(bt["project"] + [t for t in bt["standard"] if t not in bt["project"]]) + " (or any other)")
      continue
    r = y.set_build_type(code, machine, variant, None if args.unset else args.value, args.scope)
    where = {"code": f"codes.{code}", "machine": f"codes.{code}.on.{machine}", "variant": f"codes.{code}.variants.{variant}"}
    print(f"{name}: build type {r['value'] or 'removed'} in {where[r['scope']]} ({sh_path(str(r['file']))})"
          + ("" if r["kept_comments"] else ", written anew") + "; the next build configures with it")


def prune_name(machine, i) -> str:
  """What shipyard prune names an item it found by (--only takes it): MACHINE[%ENV]:CODE:VARIANT, MACHINE:CODE (the whole
  code), MACHINE[%ENV]:CODE:VARIANT/p-HASH (a study build), MACHINE:bID (a snapshot), MACHINE:cores:STUDY (its core dumps)."""
  if i.get("kind") == "cores":
    return f"{machine}:cores:{i['study']}"
  if i.get("kind") == "snapshot":
    return f"{machine}:{i['dir'].rsplit('/', 1)[-1]}"
  at = machine + (f"%{i['env']}" if i["env"] else "")
  return f"{at}:{i['code']}" + ("" if i["whole"] else f":{i['dir'] if i.get('kind') == 'params' else i['variant'] or i['dir']}")


def orphans_text(titles, machine, items, days) -> str:
  """What shipyard prune found on a machine: each with its name, what it is, its size, its last build, its paths."""
  on = label(titles, "machines", machine)
  if not items:
    return (f"Nothing to clean up on {on}: every directory there belongs to a code and variant built there "
            f"(and study builds and snapshots were used in the last {days} days; no core dumps of studies).")
  out = [f"On {on}, of codes and variants it no longer builds (renamed, removed, or not on it any more), "
         f"study builds and snapshots no study used for {days} days, and core dumps of studies:"]
  for i in items:
    kind = i.get("kind")
    if kind == "cores":  # (only the files that are core dumps: never the outputs beside them)
      out.append(f"  {prune_name(machine, i):28} {'core dumps of study ' + i['study']:32} {gb(i['kb']):>9}"
                 + (f", the last {ago(i['newest'])}" if i.get("newest") else ""))
      out.append(f"      {len(i['paths'])} core file{'s' if len(i['paths']) > 1 else ''} under {i['dir']}/")
      continue
    what = (f"snapshot of build {i['build']}" if kind == "snapshot"
            else label(titles, "codes", i["code"], f":{i['variant'] or i['dir']}") + ("" if i["variant"] else " (unknown study build)")
            + (f" in {i['env']}" if i["env"] else "")
            if kind == "params" else label(titles, "codes", i["code"]) + " (the whole code)" if i["whole"]
            else label(titles, "codes", i["code"], f":{i['variant']}") + (f" in {i['env']}" if i["env"] else ""))
    last = f", last build {i['last']['id']}, {ago(i['last']['finished'])}" if i["last"] else ""
    out.append(f"  {prune_name(machine, i):28} {what:32} {gb(i['kb']):>9}{last}")
    out += [f"      {p}" for p in i["paths"]]
  out.append(f"  {'':28} {'total':32} {gb(sum(i['kb'] for i in items)):>9}")
  return "\n".join(out)


def cmd_prune(y: Yard, args):
  """What a machine no longer builds, listed; removed: all of it (after a question, or -y), or only what --only names.
  --all: every connected machine, side by side (4 at a time); only what --only names, or what is typed at the question,
  is removed (shipyard removes nothing on its own). Exit 1: a machine could not be looked at, or refused."""
  from concurrent.futures import ThreadPoolExecutor
  if bool(args.machine) == bool(args.all):
    raise ValueError("Which machine? Name one (its id or title), or --all for every connected one")
  if args.all and args.yes and not args.only:
    raise ValueError("-y with --all removes only what --only names (the names it lists): name them")
  cfg = y.config()
  titles = cfg.titles()
  machines = list(cfg.machines) if args.all else [cfg.resolve("machines", args.machine)]

  def look(n):  # (machine, what is found, why not)
    if args.all and (why := y.not_connected(y.machine(n))):
      return n, None, why
    try:
      return n, y.orphans(n, args.days), None
    except Exception as e:  # noqa: BLE001
      if not args.all:
        raise
      return n, None, str(e)
  with ThreadPoolExecutor(min(4, len(machines) or 1)) as ex:
    looked = list(ex.map(look, machines))
  bad, named = 0, {}  # (name: (machine, item))
  for n, items, why in looked:
    if items is None:
      bad += 1
      print(f"{label(titles, 'machines', n)}: {paint('not looked at', 'failed')}: {why}")
      continue
    print(orphans_text(titles, n, items, args.days))
    for i in items:
      named.setdefault(prune_name(n, i), []).append((n, i))
  if not named:
    return 1 if bad else 0

  def pick(names):
    if unknown := [x for x in names if x not in named]:
      raise ValueError(f"Not listed: {', '.join(unknown)} (the names are the first column above)")
    if two := [x for x in names if len(named[x]) > 1]:
      raise ValueError(f"Two of the same name: {', '.join(two)} (remove them on the page: Configuration, Clean up)")
    return [named[x][0] for x in dict.fromkeys(names)]
  if args.only:
    chosen = pick(args.only)
  elif not args.all:
    chosen = [x for xs in named.values() for x in xs]
  elif not sys.stdin.isatty():
    print("Nothing removed: name what goes with --only (the names above), or ask in a terminal.")
    return 1 if bad else 0
  else:
    chosen = pick(input("Remove which? Their names, separated by spaces (nothing: none): ").split())
    if not chosen:
      print("Nothing removed.")
      return 1 if bad else 0
  if not args.yes and (args.only or not args.all):
    what = "these" if not args.only else ", ".join(dict.fromkeys(args.only))
    if not sys.stdin.isatty() or input(f"Remove {what}? [y/N] ").strip().lower() not in ("y", "yes"):
      print("Nothing removed." + ("" if sys.stdin.isatty() else " (-y: without asking)" if args.only else ""))
      return 1 if bad else 0
  for n in dict.fromkeys(m for m, _ in chosen):
    on = label(titles, "machines", n)
    try:
      removed = y.prune(n, [{"code": i["code"], "dir": i["dir"], "env": i["env"], "kb": i.get("kb")} for m, i in chosen if m == n], args.days)
    except ValueError as e:  # (builds queued or running there: the others go on)
      bad += 1
      print(f"{on}: {paint('nothing removed', 'failed')}: {e}")
      continue
    print(f"Removed {len(removed)}." if not args.all else f"Removed {len(removed)} on {on}.")
  return 1 if bad else 0


def cmd_renamed(y: Yard, args):
  """After renaming in the configuration by hand: the builds of the old name go to the new one (and the history of a
  machine or code along)."""
  cfg = y.config()
  if args.old.startswith("@") and args.new.startswith("@"):
    kind, old, new, code = "machines", args.old[1:], args.new[1:], None
    known = [*cfg.targets, *(m for m in cfg.machines if "%" not in old + new)]
  elif ":" in args.old or ":" in args.new:
    (code, old), (code2, new) = args.old.split(":", 1), args.new.split(":", 1)
    if code != code2:
      raise SystemExit("shipyard: a variant is renamed within its code: quda:old quda:new")
    if code not in cfg.codes:
      raise SystemExit(f"shipyard: no code {code}")
    kind, known = "variants", cfg.variants(code)
  else:
    kind, old, new, code, known = "codes", args.old, args.new, None, cfg.codes
  if new not in known:
    raise SystemExit(f"shipyard: {args.new} is not in the configuration (rename it there first)")
  if old in known:
    raise SystemExit(f"shipyard: {args.old} is still in the configuration")
  print(f"{args.old} → {args.new}: {y.renamed_by_hand(kind, old, new, code=code)} builds moved"
        + ("" if kind == "machines" and env_of(old) == env_of(new)
           else " (stale until built again; shipyard prune MACHINE removes the old directories)"))


def cmd_connect(y: Yard, args):
  """In this terminal: password and MFA prompts work (no BatchMode)."""
  cfg = y.config()
  m = y.machine(cfg.resolve("machines", args.machine))
  name = label(cfg.titles(), "machines", m.name)
  if m.local:
    raise ValueError("This machine needs no connection")
  with m.opening() as path:
    if m.connected() is not None:
      print(f"{name}: already connected")
      if not m.disconnected:  # (nothing done)
        return 0
    elif stuck := m.clear_socket(path):
      raise RuntimeError(f"{name}: {stuck}")
    else:
      rc = subprocess.call([*["BatchMode=no" if a == "BatchMode=yes" else a for a in SSH_BASE], "-o", "ControlMaster=yes",
                            "-o", "ControlPersist=yes", "-fN", m.host])
      if rc:
        return rc
      print(f"{name}: connected")
  y.connected_by_hand(m.name)
  return 0


def cmd_machine_test(y: Yard, args):
  """Machines tested with their saved settings, 4 at a time (Test all of the page), a block each as it ends; one not
  connected is not tested (nor connected). Exit 1: one failed or was not tested."""
  if not args.machines and not args.all:
    raise ValueError("Which machines? Name them (their ids or titles), or --all for every one")
  cfg = y.config()
  titles, names = cfg.titles(), None if args.all else [cfg.resolve("machines", n) for n in args.machines]
  r = y.test_all(names)
  bad = len(r["skipped"])
  for n, why in r["skipped"].items():
    print(f"{label(titles, 'machines', n)}  {paint('not tested', 'failed')}: {why}")
  todo = [n for n in dict.fromkeys(names or cfg.machines) if n not in r["skipped"]]
  try:
    while todo:
      for n in list(todo):
        st = y.test_state(n)["now"]
        if st and st["state"] != "testing":
          todo.remove(n)
          bad += st["state"] != "done" or not test_ok(st["result"])
          print(machine_test_text(titles, n, st), flush=True)
      time.sleep(0.3 if todo else 0)
  except KeyboardInterrupt:
    for n in todo:
      y.test_cancel(n)
    for _ in range(100):  # (their scripts stopped, there too)
      if all((y.test_state(n)["now"] or {}).get("state") != "testing" for n in todo):
        break
      time.sleep(0.1)
    print(f"Cancelled: {', '.join(label(titles, 'machines', n) for n in todo)}", file=sys.stderr)
    return 130
  return 1 if bad else 0


def machine_test_text(titles, name, st) -> str:
  """A machine's test as it ended: ✓ or ✗ and how long it took, then each check, what failed with its problem."""
  took = fmt_s((st["ended"] or time.time()) - st["started"])
  head = label(titles, "machines", name)
  if st["state"] == "cancelled":
    return f"{head}  {paint('cancelled', 'cancelled')}"
  if st["state"] == "error":
    return f"{head}  {paint('✗', 'failed')} ({took}): {st['error']}"
  res, out = st["result"], []
  envs = {e["env"]: e for e in res["envs"]}
  for s in st["steps"]:
    ok = s["state"] == "ok"
    env = envs.get(s["what"].removeprefix("environment ")) if s["what"].startswith("environment ") else None
    line = f"  {paint('✓', 'done') if ok else paint('✗', 'failed')} {s['what']}"
    if s["what"] == "ssh, the root and git":
      line += f": root {res['root']}"
    if env and env["problem"]:
      line += f": {env['problem']}"
    out.append(line)
    if not ok and s.get("output") and not env and not s["what"].startswith("variables"):  # (an environment's: its problem)
      out += [f"      {l}" for l in s["output"].splitlines()[:8]]
  for q in res["requires"]:
    if not q["ok"]:
      out.append(f"      {q['what']}: " + (f"NOT SET: {', '.join(q['missing'])}" if q["missing"] else (q["lines"] or ["does not render"])[0]))
  if not res["envs"]:
    out.append("  no environment yet: nothing is built there until it has one")
  return f"{head}  {paint('✓', 'done') if test_ok(res) else paint('✗', 'failed')} ({took})\n" + "\n".join(out)
