"""The command line's output: states in colour, a build's status and explanation, the runs of a study."""

from __future__ import annotations
import fnmatch
import re
import sys
import time
from collections import defaultdict

from ..common import BAD
from ..logs import tests_text
from ..names import as_word, on_branch
from ..runs.helpers import refused_why
from ..runs.steps import mixed_steps, step_at_text, steps_text
from ..studies.keys import FAILED, SUBMIT_FAILED


# --- Command line ---------------------------------------------------------------------------------------

COLORS = {"up to date": "32", "done": "32", "stale": "33", "running": "35", "starting": "35", "queued": "36",
          "failed": "31", "lost": "31", "skipped": "31", "cancelled": "90", "never built": "90"}


def first_line(text) -> str:
  """A description (Markdown, maybe several lines) in a line: its first line with text, without its # or - in front, a
  quote's >, a task's [ ], ~~ of struck text; a fence (```, ~~~) or a rule is none."""
  for line in str(text or "").splitlines():
    s = re.sub(r"^(>\s*)+", "", line.strip())
    if s and not set(s) <= set("|-:=*_ ") and not re.match(r"(`{3,}|~{3,})", s):
      s = re.sub(r"^(#+|[-*+]|\|)\s*", "", s)
      return re.sub(r"~~(?=\S)(.+?)~~", r"\1", re.sub(r"^\[[ xX]\]\s+", "", s)).strip(" |")
  return ""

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


STATUS_FILTERS = {"stale": lambda c: c["state"] == "stale", "failed": lambda c: c["state"] in ("failed", "lost", "skipped"),
                  "running": lambda c: bool(c["active"]), "never": lambda c: c["state"] == "never built"}


# names: a machine or code by its title (Config.titles(); none: the id, also of one removed); specs printed paste back
def title_of(titles, kind, id) -> str:
  return (titles or {}).get(kind, {}).get(id) or id


def target_title(titles, t) -> str:
  m, _, e = t.partition("%")
  return title_of(titles, "machines", m) + ("%" + e if e else "")


def label(titles, kind, id, suffix="") -> str:
  """The title, with [the id] when they differ (kind targets: M%E): Box [local], Demo app:debug [demo:debug]."""
  t = target_title(titles, id) if kind == "targets" else title_of(titles, kind, id)
  return t + suffix + ("" if t == id else f" [{id}{suffix}]")


# what a problem of a study's job script names by id (studies' job_said, runs' ntasks_user): its machines, the code or run
# group it is of, where a launch command or runs are (as the page's MSG_NAMES, lib/names.js)
NAMES = r"[^\s,]+(?:, (?!line \d|or )[^\s,]+)*"
MSG_NAMES = re.compile(rf"(?P<job>\b[Jj]ob script|\btasks per run\*?)(?: for (?:(?P<none>no machine)|(?P<for>{NAMES})))?"
                       r"(?: of (?:(?P<group>run group \d+) \((?P<builds>[^)]*)\)|(?P<code>(?!run group \d)[^\s,:;()]+)))?"
                       r"|(?P<at>\bthe (?:launch command|rank wrapper|run env|sbatch option --.+?) on |\b(?:\d+ runs|run \d+) on )(?P<on>\S+)"
                       rf"|(?P<not>: not on )(?P<noslurm>{NAMES})(?= \(no Slurm\))"
                       r"|(?P<tasks>\bruns have several tasks \()(?P<each>[^)]*)|^(?P<point>\S+)(?= \S+: )")


def said(titles, text) -> str:
  """A problem with its machines and codes by title (label)."""
  def name(kind, words):
    return re.sub(r"[^\s,]+?(?=[:;.)]*(?:[\s,]|$))", lambda m: label(titles, kind, m[0]), words)

  def put(m):
    if m["job"]:
      return (m["job"] + (" for no machine" if m["none"] else f" for {name('targets', m['for'])}" if m["for"] else "")
              + (f" of {m['group']} ({' + '.join(label(titles, 'codes', c, colon + v) for c, colon, v in (b.partition(':') for b in m['builds'].split(' + ')))})"
                 if m["group"] else f" of {label(titles, 'codes', m['code'])}" if m["code"] else ""))
    if m["tasks"]:
      return m["tasks"] + re.sub(r"[^\s,]+(?=: \d)", lambda x: label(titles, "targets", x[0]), m["each"])
    return (m["at"] or m["not"] or "") + name("targets", m["on"] or m["noslurm"] or m["point"])
  return MSG_NAMES.sub(put, str(text))


def spec_word(titles, kind, id) -> str:
  """The title where a spec can have it, else the id."""
  return as_word(title_of(titles, kind, id), id)


def target_word(titles, t) -> str:
  m, _, e = t.partition("%")
  return spec_word(titles, "machines", m) + (f"%{e}" if e else "")


def spec_text(titles, code, target, variant=None) -> str:
  """code@machine%env:variant by title, as the command line takes it back."""
  return f"{spec_word(titles, 'codes', code)}@{target_word(titles, target)}" + ("" if variant is None else f":{variant}")


def like(titles, kind, id, pat) -> bool:
  """A code or machine matches a glob: its id as written, its title in any case."""
  t = title_of(titles, kind, id)
  return fnmatch.fnmatchcase(id, pat) or t != id and fnmatch.fnmatchcase(t.casefold(), pat.casefold())


def like_target(titles, t, pat) -> bool:
  """A target (M%E) matches a glob: its machine's, or of the whole, as *alps*gnu: what of it the title has in any case,
  the environment as written."""
  m, sep, e = t.partition("%")
  if like(titles, "machines", m, pat) or fnmatch.fnmatchcase(t, pat):
    return True
  title = title_of(titles, "machines", m)
  if not sep or title == m:
    return False
  parts = re.findall(r"\[!?\]?[^\]]*\]|.", pat, re.S)  # (where the title ends in it: before a part that has the %, or within a *)
  return any(fnmatch.fnmatchcase(title.casefold(), "".join(parts[:i + (x == "*")]).casefold()) and fnmatch.fnmatchcase(sep + e, "".join(parts[i:]))
             for i, x in enumerate(parts))


def t_ok(t, c, titles=None) -> bool:
  """A cell (of status) matches a spec of globs: each part its id or its title (the title in any case)."""
  code, machine, variant = t
  return ((not code or like(titles, "codes", c["code"], code))
          and (not variant or fnmatch.fnmatchcase(c["variant"], variant))
          and (not machine or like_target(titles, c["machine"], machine)))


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
  if c.get("instances"):
    what += f", +{c['instances']} study build{'s' if c['instances'] > 1 else ''}"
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


def explain_text(x: dict, only=None) -> str:
  """How a build's commands came about (render(explain=True)), as text."""
  out, L = [], x["layers"]
  name = lambda n: "default" if n is None else f"{n} {L[n]['name']}"  # noqa: E731
  on, off = ("ON", "OFF") if x["build_system"] == "cmake" else ("true", "false")
  show = lambda v: "–" if v is None else (on if v is True else off if v is False else " ".join(map(str, v)) if isinstance(v, list) else str(v))  # noqa: E731
  out.append(f"build system: {x['build_system']}" + (" (the commands are written in the layers)" if x["build_system"] == "custom" else
                                                      f" (the commands are generated from the [{x['build_system']}] tables; one written in a layer wins)"))
  out.append("\nlayers, in order (a later one wins):")
  for l in L:
    if l["empty"] and not l["table"]:
      continue
    out.append(f"  {l['n']} {l['name']:<34} {('(nothing set) ' if l['empty'] else '') + l['why']}")
    if l["table"]:
      out.append(f"    {'':<34} [{l['table']}] {l['file']}")
    if l["decides"]:
      out.append(f"    {'':<34} decides: {', '.join(l['decides'])}")
  for l in x["inactive"]:
    out.append(f"  – {l['name']:<34} {l['why']}")
  pj = x.get("project")
  if pj and "facts" in pj:
    out.append(f"\nthe project (its local clone {pj['path']}):")
    out += [f"  {a:<34} {b}" for a, b in pj["facts"]]
  elif pj:
    out.append(f"\nthe project (its local clone {pj['path']}): " + (f"{pj['files']} CMake files, {pj['options']} options declared"
               + f"; install() rules: {', '.join(pj['install']) or 'none'}; tests: {', '.join(pj['tests']) or 'none'}"
               + f"; configure presets: {', '.join(pj['presets']) or 'none'}" if pj["found"] else "no CMakeLists.txt there")
               + (f" ({pj['error']})" if pj.get("error") else ""))
  if x["values"]:
    out.append("\nhow each value came about:")
    for v in x["values"]:
      steps = []
      for e in v["events"]:
        act = e["action"]
        val = show(e["value"])
        step = {"default": f"{val} (default)", "set": f"{val} ({name(e['layer'])})",
                "same": f"{val} again ({name(e['layer'])})", "change": f"→ {val} ({name(e['layer'])}, was {show(e['before'])})",
                "unset": f"removed ({name(e['layer'])})", "append": f"+ {val} ({name(e['layer'])})",
                "reset": f"reset ({name(e['layer'])}, dropped {show(e['before'])})", "expand": f"none ({name(e['layer'])})", "preset": f"{val} (the configure preset)", "note": "note"}[act]
        steps.append(step + (f" [{e['why']}]" if e.get("why") else ""))
      mark = "  changed" if v["changed"] else ""
      final = ("yes" if v["final"] else "no") if v["key"] in ("install", "tests") else show(v["final"])
      out.append(f"  {v['key']:<34} = {final}{mark}")
      out.append(f"    {'':<32} " + "; ".join(steps))
  for k, c in x["commands"].items():
    if only and k != only:
      continue
    src = (f"generated (build system {x['build_system']})" if c["source"] == "generated" else c["why"] if c["source"] == "layer" else c["why"])
    out.append(f"\n{k}: {src}")
    if c["text"]:
      out += ["  " + ln for ln in c["text"].splitlines()]
      if c["source"] == "layer" and c["generated"]:
        out.append("  instead of the generated:")
        out += ["    " + l for l in c["generated"].splitlines()]
      parts = [t for t in (c["tokens"] or []) if t["key"] and t["key"] not in ("build_target", "test_target", "install")]
      if parts:
        out.append("  where each part comes from:")
        for t in parts:
          txt = t["text"].split("=", 1)[0] if t["text"].startswith("-D") else t["text"]
          out.append(f"    {txt[:48] or '(empty)':<48} ← {t['key']} ({name(t['layer'])})")
  env = x.get("environment")
  if env and (env["lines"] or env["notes"]) and not only:
    out.append("\nenvironment (env.sh, sourced before every step; the same line once):")
    for i, ln in enumerate(env["lines"]):
      src = f"code {ln['of']} it needs" if ln["of"] else name(ln["layer"])
      out.append(f"  {ln['text']:<60} ({src})")
      out += [f"    {'!' if n['level'] == 'warn' else '·'} {n['var']}: {n['note']}" for n in env["notes"] if n["line"] == i]
    out += [f"  ! {n['var']}: {n['note']}" for n in env["notes"] if n["line"] is None]
    if env["lines"]:
      out.append("  (a change here makes the builds stale, but make and ninja do not notice a changed variable: "
                 "objects built before stay; Clean to rebuild them all)")
  if x["placeholders"]:
    out.append("\nplaceholders in the commands:")
    for n, p in x["placeholders"].items():
      out.append(f"  {{{n}}} = {p['value']!r:<40} {p['source']}")
  return "\n".join(out)


# --- Studies ----------------------------------------------------------------------------------------------

RUN_COLORS = {"completed": "32", "waiting": "36", "submitting": "36", "pending": "36", "running": "35", "new": "90",
              "problem": "31", "failed": "31", "timeout": "31", "oom": "31", "node_fail": "31", "lost": "31",
              "cancelled": "90", "preempted": "33", "outdated": "33", "files missing": "33", "gone": "90",
              "submission failed": "31", "never run": "90"}  # (sbatch refused it: failed)
# the order of a study's counts (as the page has them): under way, ended, then those not run yet, those it no longer has
COUNT_ORDER = ("running", "pending", "submitting", "waiting", "completed", "files missing", "outdated", *FAILED, "problem", "new", "never run", "gone")
COUNT_LABEL = {"new": "to run", "gone": "no longer in the study", "files missing": "with files missing"}


def count_entries(counts) -> list:
  """A study's counts in COUNT_ORDER (a state it does not know: last)."""
  return sorted(counts.items(), key=lambda kv: COUNT_ORDER.index(kv[0]) if kv[0] in COUNT_ORDER else len(COUNT_ORDER))


def rpaint(text, state):
  return f"\033[{RUN_COLORS.get(state, '0')}m{text}\033[0m" if sys.stdout.isatty() else text


MIXED = "partially completed"  # (a run some of whose job steps failed, not all: mixed_steps)


def mpaint(text, state, mixed=False):
  """rpaint; of a run partially completed (mixed): those words half red, half green, the rest in its state's colour."""
  a, m, b = text.partition(MIXED) if mixed and sys.stdout.isatty() else (text, "", "")
  return "".join([rpaint(a, state) if a else "", f"\033[31m{m[:9]}\033[0m{m[9]}\033[32m{m[10:]}\033[0m" if m else "", rpaint(b, state) if b else ""])


def run_text(r) -> str:
  """A run's state in a few words: pending (Priority, ~10:00), running 3m on nid001 · step 2 of 6, failed (exit 7), completed
  (2 of 6 steps failed); some of its steps failed, not all: partially completed (completed · 2 of 28 steps failed), partially
  completed (failed, exit 134 · 6 of 12 steps failed + batch) (its error: shipyard study errors)."""
  if not r:
    return "new"
  st, out = r["state"], r["state"]
  if mixed_steps(r.get("steps"), st):
    ex = str(r.get("exit_code") or "").split(":")[0]
    return f"{MIXED} ({st}{f', exit {ex}' if ex and st != 'completed' else ''} · {steps_text(r['steps'], st)})"
  if st == "pending" and r.get("reason"):
    out += f" ({r['reason']}" + (f", ~{r['est_start'][11:16]}" if r.get("est_start") and "T" in r["est_start"] else "") + ")"
  elif st == "waiting" and r.get("reason"):
    out += f" ({r['reason']})"
  elif st == "running" and r.get("started"):
    out += f" {fmt_s(time.time() - r['started'])}" + (f" on {r['nodelist']}" if r.get("nodelist") else "")
  elif st == "cancelled" and r.get("error"):
    out += f" ({r['error']})"
  elif st == SUBMIT_FAILED and r.get("error"):  # (submission failed (QOSMaxNodePerJobLimit): what sbatch said first)
    out += f" ({refused_why(r['error'])})"
  elif st in ("failed", "timeout", "oom", "node_fail", "lost") and (r.get("error") or r.get("exit_code")):
    out += f" ({r.get('error') or 'exit ' + str(r['exit_code']).split(':')[0]})"
  if steps := steps_text(r.get("steps"), st):  # (completed (15 of 93 steps failed))
    out += f" ({steps})"
  if at := step_at_text(r.get("steps"), st):  # (running 41m on nid001 · step 12 of 93)
    out += f" · {at}"
  return out


def counts_text(counts) -> str:
  return ", ".join(rpaint(f"{n} {COUNT_LABEL.get(k, k)}", k) for k, n in count_entries(counts))


def day_time(t) -> str:
  """15 Dec 14:02"""
  at = time.localtime(t)
  return f"{at.tm_mday} {time.strftime('%b %H:%M', at)}"


def batch_text(b) -> str:
  """A Try or Run in a line (batch_list): #12 · Try · P=2 · Beverin mi300 · 1 run ✓ · 15 Dec 14:02 · "its note" · does not count."""
  return " · ".join(x for x in (f"#{b['id']}", b["kind"].capitalize(), b["what"], b["created"] and day_time(b["created"]),
                                b["note"] and f'"{b["note"]}"', "" if b["counts"] else "does not count" + counting_text(b)) if x)


def counting_text(b) -> str:
  """Of a Try or Run that does not count, its runs set to count by themselves: ' (1 of its runs counts)'."""
  n = b.get("counting") or 0
  return f" ({n} of its runs count{'s' if n == 1 else ''})" if n else ""


def change_lines(items) -> list[str]:
  """What changed since a run ran (outdated_detail's items): each reason, its lines below it."""
  out = []
  for e in items:
    out.append(e["why"])
    if e["kind"] == "script":
      for f in e.get("files") or []:
        out += [f"  {f['name']} ({f['status']})", *(f"    {x}" for x in f["diff"])]
      if e["as"] != "recorded":
        out.append({"there": "  (as written into its directory on the machine)", "none": "  (how it ran was not kept)"}.get(e["as"], "  (the study's files of then: the job script it ran was not kept)"))
    elif e["kind"] in ("env", "sbatch"):
      out += [f"    {x}" for x in e["diff"]]
    elif e["kind"] == "build":
      out += [f"    {x}" for b in e["builds"] for x in (b["diff"] if b["diff"] is not None else ["(how their environments differ is not known)"])]
    elif e["kind"] == "instance":
      out += [f"  {b['code']}: {b['then']} → {b['now']}" for b in e["builds"]] + [f"    {x}" for b in e["builds"] for x in b.get("recipe") or []]
  return out


def rep_text(r) -> str:
  """A run among those of its point: r1, r2 … of those that count, #ID of one that does not."""
  return f"r{r['rep']}" if r.get("rep") else f"#{r['id']}"


def fmt_s(s) -> str:
  s = int(s or 0)
  return f"{s}s" if s < 90 else f"{s // 60}m" if s < 5400 else f"{s // 3600}h{s % 3600 // 60:02d}"


def plan_targets(p) -> list[str]:
  """The targets of the plan, each once (one where several builds run)."""
  return list(dict.fromkeys(t for ts in p["targets"].values() for t in ts))


def plan_factors(p) -> list[str]:
  """What the runs multiply out of: each axis with its count, each group of paired values once (they go through
  their values together), the targets and the repeats."""
  paired = {k for g in p.get("zip", {}).values() for k in g}
  out = [f"{k} {len(v)}" for k, v in p["axes"].items() if k not in paired]
  out += [f"{', '.join(g)} paired {len(next(iter(g.values())))}" for g in p.get("zip", {}).values() if g]
  targets = len(plan_targets(p))
  if targets > 1:
    out.append(f"{targets} targets")
  if p["repeats"] > 1:
    out.append(f"{p['repeats']} repeats")
  return out


def print_runs(runs, args, metrics=(), titles=None, note=lambda rs: ""):
  """The runs (of study_runs, or of the plan) by target and point. note: what comes after a point's runs."""
  by_target = defaultdict(lambda: defaultdict(list))
  for r in runs:
    by_target[r["target"]][r["slug"]].append(r)
  for t, points in by_target.items():
    print(label(titles, "targets", t))
    for slug, rs in points.items():
      cells = []
      for r in rs:
        run = r.get("run") if "run" in r else r
        st = "problem" if r.get("problem") else (run or {}).get("state", "new")
        text = said(titles, run_text(run)) if run else ("problem" if r.get("problem") else "new")
        m = (run or {}).get("metrics") or {}
        if m:
          text += " " + " ".join(f"{k}={v}" for k, v in m.items() if not isinstance(v, list))
        if run and (len(rs) > 1 or not r.get("rep")):
          text = f"{rep_text(dict(run, rep=r.get('rep')))} {text}"
        if run and run.get("current") in ("outdated", "not in the study", "files missing", "accepted"):
          text += f" ({run['current']}{', accepted' if run.get('accepted') and run['current'] != 'accepted' else ''})"
        cells.append(mpaint(text, st, run and mixed_steps(run.get("steps"), st)))
      print(f"  {slug:<30} " + "  |  ".join(cells) + note(rs))
