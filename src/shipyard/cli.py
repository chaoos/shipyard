"""
Shipyard: get code to the machines and build it there, against the machine's own environment
(modules, uenv, spack, ...) and against your other codes. It does not run anything else.

One TOML file (keep it in a git repository of its own) says, per machine, how to enter its
environment and, per code, how to build it; settings come in layers: machine, code, code on a
machine, variant. The code always comes from your local clones: the commit you have checked out,
with its uncommitted changes as a commit of their own (git add -u into a temporary index), is
pushed over ssh into a bare repository on the machine and checked out in a worktree there; the
build directory stays, so a rebuild is incremental. Nothing goes through GitHub, nothing is pulled.

Every build is recorded: the commit (and branch, uncommitted changes), the resolved env.sh and
build.sh (also written next to the build, to rerun or source by hand), the builds of the codes it
was built against, and a fingerprint of the environment (loaded modules, compilers, MPI, CUDA/ROCm,
paths). A build is stale when the code, its recipe or a code it needs changed since, and Check
compares the fingerprint with the machine now (e.g. after maintenance changed default modules).

  shipyard status                       the codes x machines matrix
  shipyard update quda@daint            what is needed (the codes it needs first, if stale), follow the log
  shipyard configure quda@daint         one stage alone: configure, build, install, test or clean
  shipyard show openqcd@mi300:debug     the env.sh and build.sh it would run
  shipyard serve                        the same as a web page, http://localhost:8766

Builds run detached on the machine (setsid) and report through files, like plot_hub's jobs: they
survive this program and the ssh connection, and are followed again when it starts (also by
another shipyard process: the database is shared). The ssh connection is the one plot_hub uses.
State (SQLite database, logs, token) lives in --state-dir (default ~/.shipyard).
"""

from __future__ import annotations
import argparse
import fnmatch
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

from .hub import SSH_BASE, NotFound, add_server_args, serve
from .common import ACTIVE, BAD, DEFAULT_CONFIG, HUB_DIR, JOB_KINDS, KIND_LABEL, POLL_SECONDS, log
from .logs import LOG_PARTS, PhaseFilter, tests_text
from .names import base_of, env_of, on_branch, parse_spec, spec_splits
from .web import Handler
from .yard import Yard


# --- Command line ---------------------------------------------------------------------------------------

COLORS = {"up to date": "32", "done": "32", "stale": "33", "running": "35", "starting": "35", "queued": "36",
          "failed": "31", "lost": "31", "skipped": "31", "cancelled": "90", "never built": "90"}


def paint(text, state):
  return f"\033[{COLORS.get(state, '0')}m{text}\033[0m" if sys.stdout.isatty() else text


def gb(kb) -> str:
  return f"{kb / 1048576:.1f} GB" if kb >= 1048576 * 0.95 else f"{kb / 1024:.0f} MB"


def ago(t) -> str:
  if not t:
    return ""
  s = time.time() - t
  return f"{int(s)}s ago" if s < 90 else f"{int(s / 60)}m ago" if s < 5400 else \
         f"{int(s / 3600)}h ago" if s < 129600 else f"{int(s / 86400)}d ago"


def cmd_status(y: Yard, args):
  mx = y.matrix()
  if not mx["machines"] or not mx["rows"]:
    print(f"Nothing configured yet ({y.config_path}): add machines and codes on the page (shipyard serve), "
          f"or start from {HUB_DIR / 'shipyard.example.toml'}")
  terms = [a for x in args.specs for t in re.split(r"[\s,]+", x) if t for a in spec_splits(t)]  # (any reading)
  states = [k for k in STATUS_FILTERS if getattr(args, k)]

  def shown(c):
    return (not terms or any(t_ok(t, c) for t in terms)) and (not states or any(STATUS_FILTERS[k](c) for k in states))
  rows = [dict(r, cells={m: c for m, c in r["cells"].items() if shown(c)}) for r in mx["rows"]]
  rows = [r for r in rows if r["cells"]]
  if (terms or states) and not rows:
    print("Nothing matches.")
  for m in mx.get("no_envs", []):
    print(f"{m}: no environment, nothing is built there (add [machines.{m}.envs.NAME] with its env lines)")
  tdesc = {m["name"]: " · ".join(x for x in (m["description"], m["env_description"]) if x) for m in mx["machines"]}
  cdesc = lambda r: " · ".join(x for x in (r["description"], r.get("variant_description")) if x)  # noqa: E731
  grey = lambda d: "  " + paint(f"— {d}", "cancelled") if d else ""  # noqa: E731
  if args.by == "machine":  # (machines, environments; the codes built there)
    for t in [m["name"] for m in mx["machines"]]:
      cells = [(r, r["cells"][t]) for r in rows if t in r["cells"]]
      if cells:
        print(t + grey(tdesc.get(t)))
        for r, c in cells:
          name = r["code"] + ("" if r["variant"] == "default" else f":{r['variant']}")
          print(f"  {name:<20} {paint(c['state'], c['state']):<22} {status_text(c)}" + grey(cdesc(r)))
    return
  for row in rows:
    name = row["code"] + ("" if row["variant"] == "default" else f":{row['variant']}")
    local = next(iter(row["cells"].values()), {}).get("local", {}) if row["cells"] else {}
    head = (f"{local['sha'][:10]}{on_branch(local)}" + (" +changes" if local.get("dirty") else "")) if local.get("sha") \
      else local.get("error", "")
    rt = remote_text(row.get("remote") or {})
    print(f"{name}" + grey(cdesc(row)) + f"  ({row['path']}: {head})" + (f"  {rt}" if rt else ""))
    for m, c in row["cells"].items():
      print(f"  {m:<12} {paint(c['state'], c['state']):<22} {status_text(c)}" + grey(tdesc.get(m)))


def remote_text(r: dict, plain=False) -> str:
  """The remote and local changes of a code's clone, short: ↓ 3 on origin, ↑ 1 not pushed, ✎ 2 changed."""
  if not r or r.get("kind") == "none":
    return ""
  out = []
  origin = r.get("remote") or "origin"
  if r.get("error"):
    out.append(paint(f"remote: {r['error']}", "failed"))
  elif r.get("kind") == "pinned":
    out.append("pinned")
  elif r.get("kind") == "detached":
    out.append("detached")
  elif r.get("absent"):
    out.append(paint(f"{r.get('ref')} is not on {origin}", "failed"))
  elif r.get("behind"):
    out.append(paint(f"↓ {r['behind']} on {origin}", "running"))
  elif r.get("moved"):
    out.append(paint(f"↓ {origin} moved (fetch)", "running"))
  elif r.get("remote_sha"):
    out.append(f"in sync with {origin}" if not r.get("ahead") else "")
  if r.get("ahead"):
    out.append(f"↑ {r['ahead']} not pushed" + (f" (no {origin}/{r.get('ref')})" if r.get("no_remote_branch") else ""))
  if r.get("behind") and r.get("ahead"):
    out.append("diverged: pull --rebase or merge")
  if r.get("changed") or r.get("untracked"):
    ch = ", ".join(x for x in (f"{r['changed']} changed" if r.get("changed") else "",
                               f"{r['untracked']} untracked" if r.get("untracked") else "") if x)
    out.append(f"✎ {ch}" + (" (not built)" if r.get("builds_changes") == "none" else ""))
  if not r.get("checked") and r.get("kind") in ("branch", "tag"):
    out.append("remote not checked")
  elif r.get("checked") and not plain:
    out.append(f"(checked {ago(r['checked'])})")
  return ", ".join(x for x in out if x)


def cmd_remote(y: Yard, args):
  cfg = y.config()
  codes = sorted({c for spec in args.specs for c in fnmatch.filter(cfg.codes, spec_splits(spec)[0][0] or "*")}) \
    if args.specs else list(cfg.codes)
  if args.specs and not codes:
    raise ValueError("No code matches")
  if args.fetch:
    for code in codes:
      for v in cfg.variants(code):
        try:
          y.fetch_remote(code, v)
          print(f"fetched {code}" + ("" if v == "default" else f":{v}"))
        except ValueError as e:
          print(f"{code}" + ("" if v == "default" else f":{v}") + f": {e}")
  else:
    y.check_remotes(codes)  # (errors: in the lines below)
  for code in codes:
    for v in cfg.variants(code):
      r = y.remote_info(code, v, detail=args.verbose)
      name = code + ("" if v == "default" else f":{v}")
      src = f"{r.get('remote')}/{r.get('ref')}" if r.get("ref") else r.get("why", r.get("kind", ""))
      print(f"{name:<20} {src:<24} {remote_text(r, plain=True)}")
      for c in r.get("on_remote", []):
        print(f"    ↓ {c['sha'][:10]} {c['subject']} ({c['author']}, {ago(c['time'])})")
      for c in r.get("not_pushed", []):
        print(f"    ↑ {c['sha'][:10]} {c['subject']}")
      for f in r.get("changed_files", []) + r.get("untracked_files", []):
        print(f"    ✎ {f}")


STATUS_FILTERS = {"stale": lambda c: c["state"] == "stale", "failed": lambda c: c["state"] in ("failed", "lost", "skipped"),
                  "running": lambda c: bool(c["active"]), "never": lambda c: c["state"] == "never built"}


def t_ok(t, c) -> bool:
  code, machine, variant = t
  return ((not code or fnmatch.fnmatchcase(c["code"], code)) and (not variant or fnmatch.fnmatchcase(c["variant"], variant))
          and (not machine or fnmatch.fnmatchcase(c["machine"], machine) or fnmatch.fnmatchcase(base_of(c["machine"]), machine)))


def status_text(c) -> str:
  """What status says of a cell after its state: the build there, why it is stale, what runs."""
  ok = c["ok"]
  what = f"{ok['sha'][:10]}{on_branch(ok)}{' +changes' if ok['dirty'] else ''}, build {ok['id']}, {ago(ok['finished'])}" if ok else ""
  why = f" ({', '.join(c['reasons'])})" if c["reasons"] else ""
  if c["state"] in BAD and c["last"]:
    why += f" (build {c['last']['id']}: {c['last']['error']})"
  if c["error"]:
    why += f" [{c['error']}]"
  if c.get("missing"):
    why += f" [not set there: {', '.join(c['missing'])}]"
  if c.get("tests"):
    what += f", {tests_text(c['tests'])}"
  if ok and ok.get("warnings"):
    what += f", {ok['warnings']} warnings" + (f" ({ok['warnings_new']} new)" if ok.get("warnings_new") else "")
  if c["state"] in BAD and c["last"] and c["last"].get("errors"):
    why += f" [{c['last']['errors']} errors]"
  bt = c.get("build_type") or {}
  if bt.get("unused"):
    why += f" [build_type {bt['set']} is set, but no command uses it]"
  if bt.get("built") or bt.get("next"):
    what += (f" [{bt['built'] or '-'}" + (f" -> {bt['next'] or '-'}" if bt.get("next") != bt.get("built") else "") + "]"
             if ok else f" [{bt['next']}]")
  p = next((a["progress"] for a in c["active"] if a.get("progress")), None)
  if p:
    why += " [" + ("configuring" if p.get("phase") == "configure" else "building" if "pct" not in p else
                   f"{int(p['pct'])}%" + (f" ({p['done']}/{p['total']})" if p.get("total") else "")
                   + (f", ~{max(1, round(p['eta'] / 60))}m left" if p.get("eta") else ""))
    if p.get("counts") and (p["counts"]["warnings"] or p["counts"]["errors"]):
      why += f", {p['counts']['warnings']} warning lines" + (f", {p['counts']['errors']} errors" if p["counts"]["errors"] else "")
    if p.get("mem"):
      mm = p["mem"]
      why += f", {gb(mm['rss'])} in {mm['procs']} processes, {gb(mm['avail'])} of {gb(mm['total'])} free"
    why += "]"
  return what + why


def cmd_show(y: Yard, args):
  for spec in args.spec:
    for code, machine, variant in y.expand(spec):
      m = y.machine(machine)
      root = y.root(m, resolve=args.resolve) if not m.disconnected else None
      r = y.render(code, machine, variant, root)
      print(f"### {code}@{machine}:{variant}" + ("" if root else "  (root not resolved yet: --resolve asks the machine)"))
      if r["needs"]:
        print("# needs: " + ", ".join(f"{d}:{v}" for d, v in r["needs"].items()))
      print(f"# env.sh\n{r['env_sh']}" + (f"# configure.sh\n{r['configure_sh']}" if r["configure_sh"] else "")
            + f"# build.sh\n{r['build_sh']}")


def follow(y: Yard, ids: list[int], phase=None):
  """Print the logs of the builds as they run, in order (only phase: prep, configure or build);
  returns whether all succeeded."""
  pending, ok = list(dict.fromkeys(ids)), True
  for bid in pending:
    offset, announced, only = 0, False, PhaseFilter(phase)
    while True:
      b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
      if b["state"] in ("queued", "starting"):
        if not announced:
          print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']} "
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
        print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']} {b['state']}"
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
  if stage == "clean" and not args.yes and sys.stdin.isatty():
    names = ", ".join(f"{c}@{m}:{v}" for c, m, v in specs)
    if input(f"Remove the build directory of {names} (and untracked files in shipyard's checkout; the install prefix stays)? [y/N] "
             ).strip().lower() not in ("y", "yes"):
      print("Nothing removed.")
      return 0
  return run_jobs(y, args, y.request_stage(specs, stage))


def run_jobs(y: Yard, args, ids):
  every = sorted({i for i in ids if i} | {a for i in ids if i for a in waits_for(y, i)})
  for bid in every:
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    print(f"{KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']} ({b['state']})")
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
  code, machine, variant = parse_spec(what, y.config())
  b = y.last(code, machine, variant or "default", kind=(*JOB_KINDS, "test")) if code and machine else None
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
  print(paint(f"--- {KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']} {state}", state))


def cmd_builds(y: Yard, args):
  for b in y.q("SELECT * FROM builds ORDER BY id DESC LIMIT ?", (args.n,)):
    sha = f"{b['sha'][:10]}{on_branch(b)}{' +changes' if b['dirty'] else ''}" if b["sha"] else ""
    name = f"{b['code']}@{b['machine']}:{b['variant']}" + (f" (of {b['tests_of']})" if b["kind"] == "test" and b["tests_of"] else "")
    t = json.loads(b["tests"] or "null")
    if t and b["kind"] != "test":
      b = dict(b, error=(b["error"] + "; " if b["error"] else "") + tests_text(t))
    print(f"{b['id']:>5}  {paint(f'{b['state']:<10}', b['state'])} {KIND_LABEL[b['kind'] or 'build']:<9} {name:<28} {sha:<28} "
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
      name = f"{code}@{machine}:{variant}"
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
  ids = y.request_tests([s for spec in args.spec for s in y.expand(spec)])
  for bid in ids:
    b = y.one("SELECT * FROM builds WHERE id=?", (bid,))
    print(f"test run {bid}: {b['code']}@{b['machine']}:{b['variant']} ({b['state']})")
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
  name = f"{KIND_LABEL[b['kind'] or 'build']} {bid}: {b['code']}@{b['machine']}:{b['variant']}"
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
    name = f"{code}@{machine}:{variant}"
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
    print(f"{name}: build type {r['value'] or 'removed'} in {where[r['scope']]} ({r['file']})"
          + ("" if r["kept_comments"] else ", written anew") + "; the next build configures with it")
    if y.commit_note:
      print(y.commit_note)


def cmd_prune(y: Yard, args):
  items = y.orphans(args.machine)
  if not items:
    print(f"Nothing to clean up on {args.machine}: every directory there belongs to a code and variant built there.")
    return
  print(f"On {args.machine}, of codes and variants it no longer builds (renamed, removed, or not on it any more):")
  for i in items:
    what = f"{i['code']} (the whole code)" if i["whole"] else f"{i['code']}:{i['variant']}" + (f" in {i['env']}" if i["env"] else "")
    last = f", last build {i['last']['id']}, {ago(i['last']['finished'])}" if i["last"] else ""
    print(f"  {what:32} {gb(i['kb']):>9}{last}")
    for p in i["paths"]:
      print(f"      {p}")
  print(f"  {'total':32} {gb(sum(i['kb'] for i in items)):>9}")
  if not args.yes:
    if not sys.stdin.isatty() or input("Remove these? [y/N] ").strip().lower() not in ("y", "yes"):
      print("Nothing removed.")
      return
  removed = y.prune(args.machine, [{"code": i["code"], "dir": i["dir"], "env": i["env"]} for i in items])
  print(f"Removed {len(removed)}.")


def cmd_renamed(y: Yard, args):
  """After renaming in the configuration by hand: the builds of the old name go to the new one."""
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
  print(f"{args.old} → {args.new}: {y.rename_history(kind, old, new, code=code)} builds moved"
        + ("" if kind == "machines" and env_of(old) == env_of(new)
           else " (stale until built again; shipyard prune MACHINE removes the old directories)"))


def cmd_connect(y: Yard, args):
  """In this terminal: password and MFA prompts work (no BatchMode)."""
  m = y.machine(args.machine)
  if m.local:
    raise ValueError("This machine needs no connection")
  if m.connected() is not None:
    print(f"{m.name}: already connected")
  else:
    rc = subprocess.call([*["BatchMode=no" if a == "BatchMode=yes" else a for a in SSH_BASE], "-o", "ControlMaster=yes",
                          "-o", "ControlPersist=yes", "-fN", m.host])
    if rc:
      return rc
    print(f"{m.name}: connected")
  y.set_setting(f"disconnected:{m.name}", "0")
  return 0


def cmd_serve(y: Yard, args):
  start_engine(y)
  serve(Handler, y, args, "Shipyard", "shipyard")


def main() -> int:
  parser = argparse.ArgumentParser(prog="shipyard", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("-c", "--config", type=Path, default=Path(os.environ.get("SHIPYARD_CONFIG", DEFAULT_CONFIG)),
                      help=f"The configuration (default: $SHIPYARD_CONFIG or {DEFAULT_CONFIG}).")
  parser.add_argument("--state-dir", type=Path, default=Path("~/.shipyard").expanduser(),
                      help="Database, logs and access token (default: ~/.shipyard).")
  sub = parser.add_subparsers(dest="cmd", required=True)
  p = sub.add_parser("status", help="What is built where, and what is stale (only some: code@machine%%env:variant, "
                     "parts left out, * and ?, e.g. quda @daint @*%%gnu quda:debug).")
  p.add_argument("specs", nargs="*")
  for k, h in (("stale", "stale"), ("failed", "failed (or lost, skipped)"), ("running", "with a job queued or running"),
               ("never", "never built")):
    p.add_argument(f"--{k}", action="store_true", help=f"Only those {h} (several: any of them).")
  p.add_argument("--by", choices=["code", "machine"], default="code", help="Grouped by code (default) or by machine.")
  p.set_defaults(fn=cmd_status)
  p = sub.add_parser("remote", help="Look whether the remotes of the codes have commits the clones do not (git ls-remote; "
                     "uses gh or glab for github and gitlab if git cannot log in), and what is only local.")
  p.add_argument("specs", nargs="*", help="Codes (* and ?; default: all).")
  p.add_argument("--fetch", action="store_true", help="git fetch the branches the variants build from (no pull, no merge).")
  p.add_argument("-v", "--verbose", action="store_true", help="The commits and changed files too.")
  p.set_defaults(fn=cmd_remote)
  p = sub.add_parser("update", help="Make code@machine:variant (parts left out: all) up to date: the codes it needs first "
                     "if stale, configure if needed, build, install.")
  p.add_argument("spec", nargs="+")
  p.add_argument("--no-deps", action="store_true", help="Against what is built of the codes it needs, even if stale.")
  p.add_argument("-t", "--test", action="store_true", help="Run the test step after building (of the builds named).")
  p.add_argument("-d", "--detach", action="store_true", help="Start the jobs and return (follow them with log -f).")
  p.set_defaults(fn=cmd_update)
  for name, what in (("configure", "Run the configure step of code@machine:variant (even if nothing changed), nothing else."),
                     ("build", "Run the build step only (no configure, no install, not the codes it needs): like make in "
                               "the build directory, with the code as it is now."),
                     ("install", "Run the install step only, of what is built."),
                     ("clean", "Remove the build directory (and untracked files in shipyard's checkout); the install prefix stays.")):
    p = sub.add_parser(name, help=what)
    p.add_argument("spec", nargs="+")
    p.add_argument("-d", "--detach", action="store_true", help="Start the jobs and return (follow them with log -f).")
    if name == "clean":
      p.add_argument("-y", "--yes", action="store_true", help="Without asking.")
    p.set_defaults(fn=cmd_stage, cmd=name)
  p = sub.add_parser("show", help="The env.sh and build.sh of code@machine:variant, as they would run.")
  p.add_argument("spec", nargs="+")
  p.add_argument("--resolve", action="store_true", help="Ask the machine for its root directory if not known yet.")
  p.set_defaults(fn=cmd_show)
  p = sub.add_parser("log", help="The log of a build (id or code@machine:variant; default: the last build).")
  p.add_argument("build", nargs="?")
  p.add_argument("-f", "--follow", action="store_true", help="Follow it until it ends.")
  p.add_argument("-p", "--phase", choices=["prep", "configure", "build", "install", "test"],
                 help="Only this part: prep (checkout, clean, environment), configure, build, install or test.")
  p.set_defaults(fn=cmd_log)
  p = sub.add_parser("builds", help="The latest builds.")
  p.add_argument("-n", type=int, default=20)
  p.set_defaults(fn=cmd_builds)
  p = sub.add_parser("cancel", help="Cancel builds (ids).")
  p.add_argument("ids", nargs="+")
  p.set_defaults(fn=cmd_cancel)
  p = sub.add_parser("check", help="Compare the environment on the machine now with the one of the last build.")
  p.add_argument("spec", nargs="+")
  p.set_defaults(fn=cmd_check)
  p = sub.add_parser("test", help="Run the test step against what is built of code@machine:variant (nothing rebuilt).")
  p.add_argument("spec", nargs="+")
  p.add_argument("-d", "--detach", action="store_true", help="Start them and return.")
  p.add_argument("-p", "--phase", choices=["prep", "test"], help="Only this part of the log.")
  p.set_defaults(fn=cmd_test)
  p = sub.add_parser("warnings", aliases=["errors"],
                     help="The compiler warnings and errors of a job, by part of its log (id or code@machine:variant; default: the last).")
  p.add_argument("build", nargs="?")
  p.add_argument("-p", "--part", choices=LOG_PARTS, help="Only this part of the log (with code@machine:variant: "
                 "of the last job that ran it).")
  p.add_argument("--new", action="store_true", help="Only those the last successful job that ran that part did not have.")
  p.set_defaults(fn=cmd_warnings)
  p = sub.add_parser("build-type", help="Show or set the build type (CMAKE_BUILD_TYPE) of code@machine:variant.")
  p.add_argument("spec")
  p.add_argument("value", nargs="?", help="e.g. Release, Debug, RelWithDebInfo, or the project's own (STRICT, ...).")
  p.add_argument("--unset", action="store_true", help="Remove it.")
  g = p.add_mutually_exclusive_group()
  g.add_argument("--all-machines", dest="scope", action="store_const", const="code", help="For the code on every machine.")
  g.add_argument("--only-here", dest="scope", action="store_const", const="machine", help="Only on this machine.")
  g.add_argument("--variant", dest="scope", action="store_const", const="variant", help="For the variant.")
  p.set_defaults(fn=cmd_build_type)
  p = sub.add_parser("prune", help="Remove the directories on a machine of codes and variants no longer built there "
                     "(renamed, removed, or not on it any more), after showing them.")
  p.add_argument("machine")
  p.add_argument("-y", "--yes", action="store_true", help="Without asking.")
  p.set_defaults(fn=cmd_prune)
  p = sub.add_parser("renamed", help="After renaming a code, variant or machine in the configuration by hand: its builds "
                     "go to the new name (the page does this itself). quda:old quda:new, oldcode newcode, @oldmachine @newmachine, "
                     "@daint @daint%%gnu (a machine's builds into one of its environments).")
  p.add_argument("old")
  p.add_argument("new")
  p.set_defaults(fn=cmd_renamed)
  p = sub.add_parser("connect", help="Open the shared ssh connection to a machine here (password, MFA).")
  p.add_argument("machine")
  p.set_defaults(fn=cmd_connect)
  p = sub.add_parser("drive")  # (internal: --detach)
  p.add_argument("ids", nargs="+", type=int)
  p.set_defaults(fn=cmd_drive)
  p = sub.add_parser("serve", help="The web page.")
  add_server_args(p, 8766, None)
  p.set_defaults(fn=cmd_serve)
  args = parser.parse_args()
  logging.basicConfig(level=logging.DEBUG if getattr(args, "verbose", False) else logging.INFO if args.cmd == "serve"
                      else logging.WARNING, format="%(asctime)s | %(levelname)-5s | %(message)s")
  y = Yard(args.state_dir.expanduser().resolve(), args.config.expanduser().resolve())
  n = y.x("UPDATE builds SET state='failed', finished=?, error='interrupted while starting' WHERE state='starting' "
          "AND started < ?", (time.time(), time.time() - 3600))[1]
  if n:
    log.warning(f"{n} build(s) were being started an hour ago: marked as failed")
  try:
    if args.cmd != "serve":
      y.config()
    return args.fn(y, args) or 0
  except (ValueError, RuntimeError, NotFound) as e:
    print(f"shipyard: {e}", file=sys.stderr)
    return 2
