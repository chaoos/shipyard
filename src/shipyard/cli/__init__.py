"""
Shipyard: get code to the machines and build it there, against the machine's own environment
(modules, uenv, spack, ...) and against your other codes; and run studies (scaling runs, parameter
scans) on what it built, as Slurm job arrays, and collect their results.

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
  shipyard study try NAME …             one run of some points of a study, to see that it works; study submit: the rest
  shipyard study status NAME            how its runs are (shipyard study -h: plan, verify, batches, results, fetch …)
  shipyard activity --since last        what happened since you last looked; shipyard attention: what needs you
  shipyard serve                        the same as a web page, http://localhost:8766
  shipyard phone                        a QR code that opens that page on your phone (over Tailscale)

Builds run detached on the machine (setsid) and report through files, like plot_hub's jobs: they
survive this program and the ssh connection, and are followed again when it starts (also by
another shipyard process: the database is shared). The ssh connection is the one plot_hub uses.
State (SQLite database, logs, token) lives in --state-dir (default ~/.shipyard).
"""

from __future__ import annotations
import argparse
import logging
import os
import sqlite3
import sys
import time
from pathlib import Path

from ..hub import NotFound, add_server_args, serve
from ..common import DEFAULT_CONFIG, log
from ..logs import LOG_PARTS
from ..phones import Phones
from ..web import Handler
from ..yard import Yard
from .text import (COLORS, first_line, said, paint, gb, ago, remote_text, STATUS_FILTERS, t_ok, status_text, explain_text,
                   RUN_COLORS, rpaint, run_text, fmt_s, plan_factors, print_runs)
from .builds import (cmd_status, cmd_remote, cmd_show, cmd_explain, follow, start_engine, cmd_update, cmd_stage,
                     run_jobs, drive_in_background, cmd_drive, waits_for, resolve_build, part_source, cmd_log,
                     cmd_builds, cmd_cancel, cmd_check, cmd_test, cmd_warnings, cmd_build_type, cmd_prune, cmd_renamed,
                     cmd_connect, cmd_machine_test)
from .phone import add_phone_parser
from .activity import cmd_activity, cmd_attention, add_activity_parser
from .study import (cmd_study_list, cmd_study_plan, cmd_study_build,
                    study_in_background, cmd_study_drive, cmd_study_status, cmd_study_results,
                    cmd_study_cancel, cmd_study_log, cmd_study_reset, add_study_parser)


def cmd_serve(y: Yard, args):
  start_engine(y)
  y.start_looks()
  phones = Phones(y, args.port)
  phones.push.start()
  serve(Handler, y, args, "Shipyard", "shipyard", phones)


def main() -> int:
  parser = argparse.ArgumentParser(prog="shipyard", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("-c", "--config", type=Path, default=Path(os.environ.get("SHIPYARD_CONFIG", DEFAULT_CONFIG)),
                      help=f"The configuration (default: $SHIPYARD_CONFIG or {DEFAULT_CONFIG}).")
  parser.add_argument("--state-dir", type=Path, default=Path("~/.shipyard").expanduser(),
                      help="Database, logs and access token (default: ~/.shipyard).")
  sub = parser.add_subparsers(dest="cmd", required=True)
  p = sub.add_parser("status", help="What is built where, and what is stale (only some: code@machine%%env:variant, "
                     "parts left out, * and ?, a code or machine by its id or title, e.g. quda @daint @*%%gnu quda:debug).")
  p.add_argument("specs", nargs="*")
  for k, h in (("stale", "stale"), ("failed", "failed (or lost, skipped)"), ("running", "with a job queued or running"),
               ("never", "never built")):
    p.add_argument(f"--{k}", action="store_true", help=f"Only those {h} (several: any of them).")
  p.add_argument("--by", choices=["code", "machine"], default="code", help="Grouped by code (default) or by machine.")
  p.set_defaults(fn=cmd_status)
  p = sub.add_parser("remote", help="Look whether the remotes of the codes have commits the clones do not (git ls-remote; "
                     "uses gh or glab for github and gitlab if git cannot log in), and what is only local.")
  p.add_argument("specs", nargs="*", help="Codes, by id or title (* and ?; default: all).")
  p.add_argument("--fetch", action="store_true", help="git fetch the branches the variants build from (no pull, no merge).")
  p.add_argument("-v", "--verbose", action="store_true", help="The commits and changed files too.")
  p.set_defaults(fn=cmd_remote)
  p = sub.add_parser("update", help="Make code@machine:variant (parts left out: all; code@machine: each its id or its title) "
                     "up to date: the codes it needs first if stale, configure if needed, build, install.")
  p.add_argument("spec", nargs="+")
  p.add_argument("--no-deps", action="store_true", help="Against what is built of the codes it needs, even if stale.")
  p.add_argument("-t", "--test", action="store_true", help="Run the test step after building (of the builds named).")
  p.add_argument("-d", "--detach", action="store_true", help="Start the jobs and return (follow them with log -f).")
  p.set_defaults(fn=cmd_update)
  for name, what in (("configure", "Run the configure step of code@machine:variant (even if nothing changed), nothing else."),
                     ("build", "Run the build step only (no configure, no install, not the codes it needs): like make in "
                               "the build directory, with the code as it is now."),
                     ("install", "Run the install step only, of what is built."),
                     ("clean", "Remove the build directory (and untracked files in shipyard's checkout); the install prefix "
                               "stays (--install: it goes too).")):
    p = sub.add_parser(name, help=what)
    p.add_argument("spec", nargs="+")
    p.add_argument("-d", "--detach", action="store_true", help="Start the jobs and return (follow them with log -f).")
    if name == "build":
      p.add_argument("-t", "--target", action="append", help="Build only this target (repeatable): the code's build_target "
                                                               "command, in the same build directory.")
    if name == "clean":
      p.add_argument("-y", "--yes", action="store_true", help="Without asking.")
      p.add_argument("--install", action="store_true", help="Remove the install prefix too: what an earlier install left "
                                                             "there (which a configure may find again, e.g. find_package).")
    p.set_defaults(fn=cmd_stage, cmd=name)
  p = sub.add_parser("show", help="The env.sh and build.sh of code@machine:variant (code@machine: each its id or its title), "
                     "as they would run.")
  p.add_argument("spec", nargs="+")
  p.add_argument("--resolve", action="store_true", help="Ask the machine for its root directory if not known yet.")
  p.set_defaults(fn=cmd_show)
  p = sub.add_parser("explain", help="How the commands of code@machine:variant (code@machine: each its id or its title) "
                     "come about: the layers that apply and why, "
                     "every option and flag with where it was set or changed, each command's parts.")
  p.add_argument("spec", nargs="+")
  p.add_argument("-c", "--command", choices=("configure", "build", "install", "test", "build_target", "test_target",
                                             "list_targets", "list_tests"), help="Only this command.")
  p.set_defaults(fn=cmd_explain)
  p = sub.add_parser("log", help="The log of a build (id or code@machine:variant; default: the last build).")
  p.add_argument("build", nargs="?")
  p.add_argument("-f", "--follow", action="store_true", help="Follow it until it ends.")
  p.add_argument("-p", "--phase", choices=["prep", "configure", "build", "install", "test"],
                 help="Only this part: prep (checkout, clean, environment), configure, build, install or test.")
  p.set_defaults(fn=cmd_log)
  add_activity_parser(sub)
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
  p.add_argument("-t", "--test", help="Only this test (a name or regex): the code's test_target command.")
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
  p = sub.add_parser("prune", help="Remove the directories on a machine (its id or title) of codes and variants no longer built there "
                     "(renamed, removed, or not on it any more), and study builds and snapshots no study used for days, after "
                     "showing them, each with its name. --all: on every connected machine; only what --only names, or what is "
                     "typed at the question, is removed. Names: beverin:kronos:v12, beverin:kronos (the whole code), "
                     "beverin:b312 (a snapshot); in an environment beverin%%gpu:kronos:v12.")
  p.add_argument("machine", nargs="?")
  p.add_argument("--all", action="store_true", help="Every machine connected (one not connected is not looked at, nor connected).")
  p.add_argument("--only", nargs="+", metavar="NAME", help="Remove only these (the names listed).")
  p.add_argument("-y", "--yes", action="store_true", help="Without asking (with --all: only what --only names).")
  p.add_argument("--days", type=int, default=30, help="Study builds and snapshots no study used for this long "
                 "(default 30) go too.")
  p.set_defaults(fn=cmd_prune)
  p = sub.add_parser("renamed", help="After renaming a code, variant or machine in the configuration by hand: its builds "
                     "go to the new name, a code's or machine's history too (the page renames variants and environments "
                     "itself; of a code or machine only the title, never the id). quda:old quda:new, oldcode newcode, "
                     "@oldmachine @newmachine, "
                     "@daint @daint%%gnu (a machine's builds into one of its environments).")
  p.add_argument("old")
  p.add_argument("new")
  p.set_defaults(fn=cmd_renamed)
  p = sub.add_parser("connect", help="Open the shared ssh connection to a machine (its id or title) here (password, MFA).")
  p.add_argument("machine")
  p.set_defaults(fn=cmd_connect)
  p = sub.add_parser("machine", help="A machine's own commands: test.")
  msub = p.add_subparsers(dest="machine_cmd", required=True)
  p = msub.add_parser("test", help="Test machines (ids or titles; --all: every one) with their saved settings, as the page's Test: "
                      "ssh, the root, git, each environment, the variables the codes built there require; 4 at a time, each "
                      "as it ends. One not connected is not tested (shipyard connect it first). Exit 1: one failed or was not tested.")
  p.add_argument("machines", nargs="*")
  p.add_argument("--all", action="store_true", help="Every machine.")
  p.set_defaults(fn=cmd_machine_test)
  p = sub.add_parser("drive")  # (internal: --detach)
  p.add_argument("ids", nargs="+", type=int)
  p.set_defaults(fn=cmd_drive)
  add_study_parser(sub)
  p = sub.add_parser("serve", help="The web page.")
  add_server_args(p, 8766, None)
  p.set_defaults(fn=cmd_serve)
  add_phone_parser(sub)
  args = parser.parse_args()
  logging.basicConfig(level=logging.DEBUG if getattr(args, "verbose", False) else logging.INFO if args.cmd == "serve"
                      else logging.WARNING, format="%(asctime)s | %(levelname)-5s | %(message)s")
  try:
    y = Yard(args.state_dir.expanduser().resolve(), args.config.expanduser().resolve())
  except (RuntimeError, sqlite3.Error, OSError) as e:  # (its database: another shipyard has it open, no room, …)
    print(f"shipyard: {e}", file=sys.stderr)
    return 1
  n = y.x("UPDATE builds SET state='failed', finished=?, error='interrupted while starting' WHERE state='starting' "
          "AND started < ?", (time.time(), time.time() - 3600))[1]
  if n:
    log.warning(f"{n} build(s) were being started an hour ago: marked as failed")
  try:
    if args.cmd not in ("serve", "phone"):
      y.config()
    if args.cmd not in ("drive", "phone"):  # (every study of the old kind: converted to data points, once; serve: logged)
      for c in y.convert_left():
        if args.cmd != "serve" and (c["done"] or c.get("new")):  # (one not converted: said once)
          print(f"shipyard: study {c['study']}: " + (f"converted to data points ({c['attempts']} attempts"
                + (f"; {c['stopped']} runs under way are not followed any more: failed" if c["stopped"] else "") + ")" if c["done"]
                else f"not converted to data points: {c['refused']} (put it right in its study.toml)"), file=sys.stderr)
    return args.fn(y, args) or 0
  except (ValueError, RuntimeError, NotFound) as e:
    try:
      text = said(y.config().titles(), e)
    except (ValueError, RuntimeError, OSError):  # (the configuration does not read: that is what is said)
      text = e
    print(f"shipyard: {text}", file=sys.stderr)
    return 2
