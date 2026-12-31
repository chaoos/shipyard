"""A study of runs converted to a study of data points (docs/plan/40-data-points.md §7): its study.toml and job scripts to
step scripts. The job script: lines before and between its launches (but {env}, cd {point_dir}, #SBATCH, set -e, blocks)
the setup; each launch (a line with {launcher}, continuations and all) a step script, named after its program, of the code
of its # shipyard: for CODE block; #SBATCH lines the study's sbatch options and job_time. A launch and the same launch
again with {profile} (a tuning run, then the measurement): one step script, its first run a warm-up. The job scripts of some
machines ([[job]]): a [[machine]] where their setup, options, tasks or profiler differ, and [[step.machines]] where a step
script does. Outputs one step script writes: of that step; extracts of a file one step script writes (or whose name is its
program's): of that step; plots whose y are of one step: that step fixed. Pure: what is written, and where, is 306's."""

from __future__ import annotations
import copy
import difflib
import fnmatch
import math
import posixpath
import re
import shlex
import textwrap
from pathlib import Path

from .steps import LAUNCHER, SHIPYARDS
from .values import time_hours

FOR_RE = re.compile(r"^\s*#\s*shipyard:\s*for\s+(.*?)\s*$")
END_RE = re.compile(r"^\s*#\s*shipyard:\s*end\b")
SBATCH_LINE = re.compile(r"^\s*#SBATCH\s+(.*?)\s*$")
DROP_RE = re.compile(r"^\s*(?:\{(?:[\w-]+(?::[\w.-]+)?\.)?env\}|cd\s+\{(?:point|run)_dir\}/?|set\s+[-+]e|[()])\s*(?:#.*)?$")
CODE_PH = re.compile(r"\{([\w-]+)(?::[\w.-]+)?\.(\w+)\}")  # ({kronos.prefix}, {quda:a.build})
POINT_DIR = re.compile(r"^\{(?:point|run)_dir\}/")
WRITES = re.compile(r"shipyard_capture\b.*?\s-f\s+(\S+)|(?:^|\s)(?:\d|&)?>>?\s*(\S+)")
GONE_KEYS = ("script", "one_run", "run_groups", "job")
MIN_STEP = 5 * 60  # (a step's time: rounded up to 5 minutes)


# --- A job script taken apart -------------------------------------------------------------------------------------------

def logical_lines(text: str) -> list[tuple[int, list[str]]]:
  """[(line number from 1, its physical lines)]: a line continued with \\ together with its continuations."""
  out, cur, at = [], [], 0
  for n, line in enumerate(text.splitlines(), 1):
    if not cur:
      at = n
    cur.append(line)
    if not line.endswith("\\"):
      out.append((at, cur))
      cur = []
  if cur:
    out.append((at, cur))
  return out


def program_of(cmd: str) -> str:
  """The program a launch line runs: the first word after {launcher} that is not a placeholder, an option or VAR=…"""
  rest = cmd.split(LAUNCHER, 1)[1].replace("\\\n", " ")
  try:
    words = shlex.split(rest, comments=True)
  except ValueError:
    words = rest.split()
  for w in words:
    if re.fullmatch(r"\{[^{}]*\}", w) or w.startswith("-") or re.match(r"[A-Za-z_]\w*=", w):
      continue
    name = re.sub(r"[^\w.-]", "_", posixpath.basename(w.rstrip("/")))
    name = re.sub(r"^[^\w]+", "", name)
    return name or "step"
  return "step"


def written_by(cmd: str) -> list[str]:
  """The files a launch line writes (its shipyard_capture -f, its redirects), {point_dir}/ off."""
  out = []
  for m in WRITES.finditer(cmd.replace("\\\n", " ")):
    f = (m[1] or m[2] or "").strip("'\"")
    if f and not f.startswith("&") and f != "/dev/null":
      out.append(POINT_DIR.sub("", f))
  return out


def code_of(name: str, codes: list[str]) -> str | None:
  base = name.split(":", 1)[0]
  return base if base in codes else None


def last_paragraph(buf: list[str]) -> tuple[list[str], list[str]]:
  """Comment lines (and empty ones) at the top level: (those before, the last paragraph: right before what follows)."""
  while buf and not buf[-1].strip():
    buf = buf[:-1]
  k = max((i for i, x in enumerate(buf) if not x.strip()), default=-1)
  return buf[:k + 1], buf[k + 1:]


def parse_script(text: str, codes: list[str]) -> dict:
  """A job script taken apart: {setup, sbatch: [options], time: its --time (None), launches: [{code, text, n, program,
  writes, profile}], notes: [what was dropped or moved, said]}."""
  setup, sbatch, time, launches, notes = [], [], None, [], []
  stack: list[list[str]] = []  # (the names of each open block)
  pending: dict = {}  # (code: lines in its block before its next launch)
  comments: list[str] = []  # (comment and empty lines at the top level: their last paragraph is of what follows)
  said = []  # (comments dropped: of a line dropped)

  def drop_comments(n):
    nonlocal comments
    before, last = last_paragraph(comments)
    setup.extend(before)
    if last:
      said.append(n - len(last))
    comments = []

  last_top = None  # (setup lines after the last launch: they run before each step now)
  for n, lines in logical_lines(text):
    first, joined = lines[0], "\n".join(lines)
    if n == 1 and first.startswith("#!"):
      continue
    m = SBATCH_LINE.match(first)
    if m:
      opt = m[1].split("#", 1)[0].strip()
      key = re.split(r"[=\s]", opt, 1)[0]
      if key in ("--time", "-t"):
        time = re.split(r"[=\s]+", opt, 1)[1].strip() if re.search(r"[=\s]", opt) else None
      elif key in SHIPYARDS:
        notes.append(f"line {n}: #SBATCH {opt} dropped: shipyard's (a job's name, output, array and dependency are its own)")
      elif opt:
        sbatch.append(opt)
      continue
    m = FOR_RE.match(first)
    if m:
      if not stack:
        drop_comments(n)
      stack.append([x for x in re.split(r"[,\s]+", m[1]) if x])
      continue
    if END_RE.match(first):
      if len(stack) <= 1:
        drop_comments(n)
      names = stack.pop() if stack else []
      for c in {code_of(x, codes) for x in names} - {None}:
        left = [x for x in pending.pop(c, []) if x.strip() and not x.lstrip().startswith("#")]
        mine = [x for x in launches if x["code"] == c]
        if left and mine:
          mine[-1]["after"] += left
          notes.append(f"line {n}: after the last launch of {c}: kept after the launch of step {mine[-1]['program']}")
        elif left:
          setup.extend(left)
      continue
    if DROP_RE.match(joined) and len(lines) == 1:
      if not stack:
        drop_comments(n)
      if re.match(r"^\s*set\s+[-+]e", first):
        notes.append(f"line {n}: {first.strip()} dropped: each step is a job step of its own, its exit the data point's")
      continue
    inner = [c for names in stack for c in (code_of(x, codes) for x in names) if c]
    code = inner[-1] if inner else None
    many = len({c for names in stack for c in (code_of(x, codes) for x in names) if c} | ({code} if code else set()))
    if many > 1:
      notes.append(f"line {n}: in the blocks of several codes: of {code} only")
    if LAUNCHER in joined and not first.lstrip().startswith("#"):  # (one in a comment: an example, no launch)
      if code:
        lead = pending.pop(code, [])
      else:
        before, lead = last_paragraph(comments)
        setup.extend(before)
        comments = []
      launches.append({"code": code, "lead": lead, "lines": lines, "after": [], "n": n, "program": program_of(joined),
                       "writes": written_by(joined), "profile": "{profile}" in joined})
      last_top = None
      continue
    blank, comment = not first.strip(), first.lstrip().startswith("#")
    if code:
      if not blank:
        pending.setdefault(code, []).extend(lines)
      continue
    if comment or blank:
      comments.extend(lines)
      continue
    setup.extend(comments + lines)
    comments = []
    if not blank and launches and last_top is None:
      last_top = n
  setup.extend(comments)
  if said:
    notes.append(f"line {', '.join(map(str, said))}: the comment of a line dropped ({{env}}, cd, a block), dropped")
  if last_top is not None:
    notes.append(f"line {last_top}: after the last launch: in the setup now (it runs before each step)")
  for x in launches:
    x["text"] = textwrap.dedent("\n".join(x.pop("lead") + x.pop("lines") + x.pop("after"))).strip("\n") + "\n"
    x["text"] = CODE_PH.sub(lambda m: "{" + m[2] + "}" if code_of(m[1], codes) else m[0], x["text"]).rstrip("\n") + "\n"
  return {"setup": tidy(setup), "sbatch": sbatch, "time": time, "launches": launches, "notes": notes}


def tidy(lines: list[str]) -> str:
  """Setup lines as a text: dedented, runs of empty lines one, none at either end."""
  text = re.sub(r"\n{3,}", "\n\n", textwrap.dedent("\n".join(lines)).strip("\n"))
  return text + "\n" if text.strip() else ""


def without_profile(text: str) -> str:
  body = [x for x in text.splitlines() if not x.lstrip().startswith("#")]
  return " ".join(" ".join(body).replace("\\", " ").replace("{profile}", " ").split())


def tunes(launches: list[dict]) -> list[int]:
  """The launches that only tune: one right before the same launch again (with {profile} or not), of the same code."""
  out = []
  for i in range(len(launches) - 1):
    a, b = launches[i], launches[i + 1]
    if a["code"] == b["code"] and not a["profile"] and without_profile(a["text"]) == without_profile(b["text"]) and i - 1 not in out:
      out.append(i)
  return out


# --- The study ------------------------------------------------------------------------------------------------------------

def seconds_of(t) -> float | None:
  try:
    return time_hours(t) * 3600
  except (ValueError, TypeError):
    return None


def hms(sec: float) -> str:
  sec = max(MIN_STEP, math.ceil(sec / MIN_STEP) * MIN_STEP)
  return f"{int(sec // 3600):02d}:{int(sec % 3600 // 60):02d}:00"


def names_of(launches: list[dict]) -> list[str]:
  """Each launch's step name: its program's, _2, _3 … for the same program again."""
  seen, out = {}, []
  for x in launches:
    p = x["program"]
    seen[p] = seen.get(p, 0) + 1
    out.append(p if seen[p] == 1 else f"{p}_{seen[p]}")
  return out


def read_script(d: Path, rel: str, codes: list[str], problems: list[str], backups: bool = False) -> dict | None:
  """A job script taken apart (backups: its copy of before the conversion, SCRIPT.before-points, if there is one)."""
  f = d / rel
  if backups and (d / f"{rel}.before-points").is_file():
    f = d / f"{rel}.before-points"
  try:
    return parse_script(f.read_text(), codes)
  except OSError as e:
    problems.append(f"{rel}: {e.strerror}")
    return None


def convert_study(d: Path, data: dict, measured: dict | None = None, backups: bool = False) -> dict:
  """The study (its study.toml as read: data) as a study of data points: {data: the new study.toml's, steps: [{name, code,
  program, writes}], launches: {None or a [[job]]'s index: [{step, code, program, tune: the warm-up of the next} per launch of
  its script, in order]} (the runs of before: which step each of their launches was), notes, problems}. measured: {step name: the longest it took,
  seconds} (its time: × 2, else the old --time ÷ its launches)."""
  data = copy.deepcopy(data)  # (its tables are changed: the caller's stay as they were)
  codes = data["code"] if isinstance(data.get("code"), list) else [data.get("code")]
  notes, problems = [], []
  if isinstance(data.get("script"), dict) or any(isinstance(g, dict) and g.get("script") for g in data.get("run_groups") or []):
    problems.append("a job script per code or run group: not converted (one job script for all first: script = \"file\")")
    return {"data": None, "steps": [], "launches": {}, "notes": notes, "problems": problems}
  main = read_script(d, data.get("script") or "job.sbatch", codes, problems, backups)
  if main is None:
    return {"data": None, "steps": [], "launches": {}, "notes": notes, "problems": problems}
  notes += [f"{data.get('script') or 'job.sbatch'}: {x}" for x in main["notes"]]
  tuning = tunes(main["launches"])
  kept = [x for i, x in enumerate(main["launches"]) if i not in tuning]
  if not kept:
    problems.append("the job script launches nothing ({launcher}): no step script")
  names = names_of(kept)
  whole = seconds_of(main["time"]) if main["time"] else None
  if main["time"] and whole is None:
    notes.append(f"#SBATCH --time={main['time']}: not a time: no job_time (the machine's limit), each step 30 minutes")
  per = whole / max(1, len(main["launches"])) if whole else None
  steps = []
  for name, x in zip(names, kept):
    took = (measured or {}).get(name)
    t = hms(took * 2) if took else hms(per) if per else "00:30:00"
    steps.append({"name": name, "time": t, **({"code": x["code"]} if x["code"] and len(codes) > 1 else {}), "script": x["text"]})
  out = {k: v for k, v in data.items() if k not in GONE_KEYS}
  if tuning:
    out["warmup"] = data.get("warmup", 0) + 1
    out["repeats"] = data.get("repeats", 1) + 1
    notes.append(f"a tuning launch before the same launch again: the warm-up of step {', '.join(names[i - k] for k, i in enumerate(tuning))} "
                 f"(warmup = {out['warmup']}, repeats = {out['repeats']}): each repeat runs it once")
  if main["setup"]:
    out["setup"] = main["setup"]
  if main["sbatch"]:
    out["sbatch"] = main["sbatch"]
  if whole:
    out["job_time"] = main["time"]
  launches = {None: launch_names(main["launches"], tuning, names)}
  machines = []
  for j, job in enumerate(data.get("job") or []):
    m, ln = convert_job(d, job, codes, main, kept, names, steps, notes, problems, backups)
    launches[j] = ln
    if m:
      machines.append(m)
  if machines:
    out["machine"] = machines
  step_outputs(out, steps, kept, notes)
  step_extracts(out, steps, kept, codes, notes, problems)
  step_plots(out, steps, notes)
  out["step"] = steps
  dropped = [k for k in ("one_run", "run_groups") if data.get(k)]
  if dropped:
    notes.append(f"{', '.join(dropped)} dropped: each value is a data point of its own; a job carries data points of every code of one shape")
  info = [{"name": n, "code": x["code"], "program": x["program"], "writes": x["writes"]} for n, x in zip(names, kept)]
  return {"data": out, "steps": info, "launches": launches, "notes": notes, "problems": problems}


def launch_names(launches: list[dict], tuning: list[int], names: list[str | None]) -> list[dict]:
  """Each launch of a job script, in order: {step: its step's name (None: a tuning launch, the warm-up of the next; or one
  left out), code, program}."""
  out, k = [], 0
  for i, x in enumerate(launches):
    name = None
    if i not in tuning:
      name, k = names[k], k + 1
    out.append({"step": name, "code": x["code"], "program": x["program"], "tune": i in tuning})
  return out


def convert_job(d: Path, job: dict, codes: list[str], main: dict, kept: list[dict], names: list[str], steps: list[dict],
                notes: list[str], problems: list[str], backups: bool = False) -> tuple[dict | None, list]:
  """A [[job]]: its [[machine]] (what differs from the study's; None: nothing) and its [[step.machines]] (in steps)."""
  ms = list(job.get("machines") or [])
  w = f"[[job]] of {', '.join(ms)}"
  sc = read_script(d, job["script"], codes, problems, backups) if job.get("script") else None
  m = {"machines": ms}
  ln = []
  if sc:
    notes += [f"{job['script']}: {x}" for x in sc["notes"]]
    tuning = tunes(sc["launches"])
    mine = [x for i, x in enumerate(sc["launches"]) if i not in tuning]
    if len(tuning) != len(tunes(main["launches"])):
      problems.append(f"{w}: its tuning launches are not the study's: its warm-ups are the study's")
    if sc["setup"] != main["setup"]:
      m["setup"] = sc["setup"]
    if sc["sbatch"] != main["sbatch"]:
      m["sbatch"] = sc["sbatch"]
    if sc["time"] and sc["time"] != main["time"] and seconds_of(sc["time"]):
      m["job_time"] = sc["time"]
    used, mine_names = set(), []
    for x in mine:  # (each launch: the study's step of its program and code, in order)
      k = next((i for i, y in enumerate(kept) if i not in used and y["program"] == x["program"] and y["code"] == x["code"]), None)
      mine_names.append(names[k] if k is not None else None)
      if k is None:
        problems.append(f"{w}: line {x['n']} launches {x['program']}, which the study's job script does not: left out")
        continue
      used.add(k)
      if x["text"] != kept[k]["text"]:
        steps[k].setdefault("machines", []).append({"machines": ms, "script": x["text"]})
    for k in sorted(set(range(len(kept))) - used):
      problems.append(f"{w}: no launch of {names[k]}: its data points there run the study's step script")
    ln = launch_names(sc["launches"], tuning, mine_names)
  if job.get("tasks") is not None:
    m["tasks"] = job["tasks"]
  if job.get("profile"):
    m["profile"] = job["profile"]
  return (m if len(m) > 1 else None), ln


def step_outputs(out: dict, steps: list[dict], kept: list[dict], notes: list[str]) -> None:
  """Outputs a single step script writes: that step's [[step.output]] ({point_dir}/ off: the attempt's directory)."""
  rest = []
  for o in out.get("output") or []:
    p = POINT_DIR.sub("", str(o.get("path", "")))
    who = [i for i, x in enumerate(kept) if any(f == p or fnmatch.fnmatchcase(f, p) for f in x["writes"])]
    if len(who) == 1:
      steps[who[0]].setdefault("output", []).append({**o, "path": p})
    else:
      rest.append(o)
  moved = len(out.get("output") or []) - len(rest)
  if moved:
    notes.append(f"{moved} output(s) of one step script each: that step's [[step.output]]")
  if rest:
    out["output"] = rest
  else:
    out.pop("output", None)


def word_in(name: str, path: str) -> bool:
  """Whether a program's name is in a path as a word of its own (not WilsonDirac in WilsonDiracSchur_*.csv)."""
  return re.search(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", path) is not None


def step_extracts(out: dict, steps: list[dict], kept: list[dict], codes: list[str], notes: list[str], problems: list[str]) -> None:
  """An extract's step: of the file it reads, written by one step script of its code (or named after one's program)."""
  for e in out.get("extract") or []:
    f = e.get("file")
    if not f or e.get("step"):
      continue
    other = not POINT_DIR.match(f) and not f.startswith("{") and "/" in f and "=" in f.split("/", 1)[0]
    if other:
      problems.append(f"extract {e.get('name')}: {f} is of another point's directory: each data point has its own now; fix it after converting")
      continue
    p = POINT_DIR.sub("", f)
    mine = [i for i, x in enumerate(kept) if e.get("code") in (None, x["code"]) or x["code"] is None]
    if len(mine) <= 1:
      continue  # (its code's one step: no step needed)
    who = [i for i in mine if any(w == p or fnmatch.fnmatchcase(w, p) for w in kept[i]["writes"])]
    if not who:
      who = [i for i in mine if word_in(kept[i]["program"], p)]
    if not who:  # (bench_out/WilsonDiracDynamic*.csv: the start of one program's name)
      lit = re.split(r"[*?\[{]", posixpath.basename(p), 1)[0]
      who = [i for i in mine if len(lit) >= 3 and kept[i]["program"].startswith(lit)] if lit != posixpath.basename(p) else []
    if len(who) == 1:
      e["step"] = steps[who[0]]["name"]
    else:
      notes.append(f"extract {e.get('name')}: {f} is of no single step script: read in every step's data points")


def step_plots(out: dict, steps: list[dict], notes: list[str]) -> None:
  """A plot whose y are all of one step: that step fixed."""
  names = {s["name"] for s in steps}
  if len(names) < 2:
    return
  of: dict = {}
  for e in out.get("extract") or []:
    of.setdefault(e.get("name"), set()).add(e.get("step"))
  for e in out.get("derive") or []:
    ins = set(re.findall(r"[A-Za-z_]\w*", str(e.get("expr", "")))) & set(of)
    got = {e.get("step")} if e.get("step") else set().union(*(of[x] for x in ins)) if ins else {None}
    of.setdefault(e.get("name"), set()).update(got)
  for p in out.get("plot") or []:
    fixed = p.get("fixed") or {}
    if "step" in fixed or "step" in (p.get("series"), p.get("panels"), p.get("x")):
      continue
    ys = p.get("y") or []
    got = set().union(*(of.get(y, {None}) for y in ys)) if ys else {None}
    if len(got) == 1 and None not in got:
      p["fixed"] = {**fixed, "step": next(iter(got))}
      notes.append(f"plot {p.get('name')}: its y are of step {p['fixed']['step']}: step fixed")


def toml_diff(before: str, after: str, name: str = "study.toml") -> str:
  return "".join(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True), name, f"{name} (converted)"))
