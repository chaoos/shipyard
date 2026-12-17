"""A run's job steps: each launch of its job script (srun, mpirun …), what Slurm says of each step, and the calls of
shipyard_capture (shipyard.capture: start, end and exit of each); which of them failed. Slurm is asked once, when the run
ended: on the machine's thread of copies, one sacct for all that ended in that poll (steps it still says are running,
its database being late: asked again at the next polls, three times at most). Runs of before get theirs from their
files here (shipyard.capture), no machine asked. Kept: run_steps (a row each), runs.steps (how many: every plan reads it).
A run under way: how many launches its job script has (of, at submission), and at which step it is (n, in the poll's own
ssh: squeue -s of the jobs with a run running)."""

from __future__ import annotations
import bisect
import json
import posixpath
import re
import time

from ..capture import MANIFEST as CAPTURES, STRIP_RE, parse_captures
from ..common import log
from ..names import base_of
from ..studies import FINAL
from ..studies.keys import RUN_SCRIPT
from .helpers import POLL_RUNNING, sacct_time
from .launched import KEYWORDS, MPIRUN, SHELLS, SRUN, Word, paren_end, segments, shown, skip, text_of_word, tokens

LAUNCHERS = {"srun", "mpirun", "mpiexec", "orterun", "prterun", "jsrun", "aprun"}  # (a launch, with the launcher's own word)
OPTIONS = {"srun": SRUN, "mpirun": MPIRUN, "mpiexec": MPIRUN, "orterun": MPIRUN, "prterun": MPIRUN}
LEADS = {"exec", "command", "builtin", "nohup", "time"}  # (what follows them is the command)
SETUP = {"cd", "pushd", "mkdir", "module", "ml", "source", ".", "export", "ulimit", "umask", "set"}  # (A && srun: srun runs as sure as A)
LOOPS, CONDS = {"while", "until", "for", "select"}, {"if", "case"}
ENDS = {"done": LOOPS, "fi": {"if"}, "esac": {"case"}}
FAILS = {"FAILED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "BOOT_FAIL", "DEADLINE", "PREEMPTED"}
NOT_YET = {"RUNNING", "PENDING", "REQUEUED", "COMPLETING", "SUSPENDED", "RESIZING", ""}  # (Slurm's database is late)
SAY = {"TIMEOUT": "time limit", "OUT_OF_MEMORY": "out of memory", "NODE_FAIL": "node failure", "CANCELLED": "cancelled",
       "PREEMPTED": "preempted", "BOOT_FAIL": "boot failure", "DEADLINE": "deadline", None: "did not end"}
TRIES = 3  # (Slurm asked at most so often of a run's steps)
STEPS_V = 3  # (how its steps were worked out, in runs.steps: lower, by a shipyard of before: worked out again, steps_of_before)
IDS = 100  # (the numbers of failed steps kept in runs.steps at most)
STEP_ID = re.compile(r"(\d+(?:_\d+)?)(?:\.(\w+)(?:\+(\d+))?)?\|")
FIELDS = "JobID,State,ExitCode,Start,End,NNodes,NTasks,JobName"
STEP_NOW = re.compile(r"(\d+(?:_\d+)?)\.(\d+)(?:\+\d+)?\|")  # (squeue -s: 809562_3.12|)


# what the job script launches
def blank_capture(text: str) -> str:
  """The job script with shipyard's function shipyard_capture as blank lines: no launch in it, its lines where they are."""
  return STRIP_RE.sub(lambda m: "\n" * m[0].count("\n"), text)


def bare(raw: str) -> str:
  """A word as a text: its quotes off (a variable as written)."""
  try:
    return shown(segments(raw))
  except ValueError:
    return raw


def launches(text: str, word: str | None = None) -> tuple[list[dict], bool]:
  """The launches of a job script (as the run got it: its blocks written out): ([{line, prog: the program launched, what:
  it and the cd before it, file: of its shipyard_capture, loop: in a loop, about}], about): commands whose program is srun,
  mpirun, mpiexec … or word (the launcher's first word), also after shipyard_capture … --. about: one of them is in a loop,
  an if or case, a function, a $(…), or after || or && (not after a cd, module … &&): how many run is not known before."""
  t = blank_capture(text)
  nl = [i for i, c in enumerate(t) if c == "\n"]
  line = lambda pos: bisect.bisect_left(nl, pos) + 1  # noqa: E731
  out, state = [], {"about": False, "cd": None}
  scan(t, 0, LAUNCHERS | ({word} if word else set()), out, state, line, False)
  return out, state["about"]


def scan(t: str, base: int, progs: set, out: list, state: dict, line, inner: bool) -> None:
  """The commands of a script (t, from base in the whole): their launches added to out."""
  try:
    toks = list(tokens(t))
  except ValueError:
    return
  stack, cmd, cond, fn, last = [], [], False, False, None  # (stack: what is open, LOOPS/CONDS words, "{" of a function or not, "(")

  def done(op):
    nonlocal cmd, cond, fn, last
    ws = cmd
    cmd = []
    first = bare(ws[0][0]) if ws else None
    if first in ENDS:
      while stack and stack[-1] not in ENDS[first] | {"{", "{f", "("}:
        stack.pop()
      if stack and stack[-1] in ENDS[first]:
        stack.pop()
      ws = ws[1:]
      first = bare(ws[0][0]) if ws else None
    if first in LOOPS | CONDS:
      stack.append(first)
    if first == "function" or len(ws) == 1 and op == "(":
      fn = True
    for raw, pos in ws:  # (a $(…) in a word: its own commands, maybe run, maybe not)
      for m in re.finditer(r"\$\((?!\()|`", raw):
        try:
          end = paren_end(raw, m.start() + 1) - 1 if m[0] != "`" else raw.index("`", m.end())
        except ValueError:
          continue
        scan(raw[m.end():end], base + pos + m.end(), progs, out, state, line, True)
    if ws and op not in ("(",):
      x = launch_of(ws, progs)
      if x:
        about = inner or cond or any(s in LOOPS | CONDS or s == "{f" for s in stack)
        state["about"] |= about
        out.append({"line": line(base + ws[0][1]), **x, "what": x["prog"] + (f" in {state['cd']}" if state["cd"] else ""),
                    "loop": any(s in LOOPS for s in stack), "about": about})
      elif first == "cd" and len(ws) > 1 and not inner:
        state["cd"] = posixpath.basename(bare(ws[1][0]).rstrip("/")) or bare(ws[1][0])
    last = first if ws else last
    cond = op in ("&&", "||") and not (op == "&&" and last in SETUP)

  for word, x, pos in toks:
    if word:
      if not cmd and x in LOOPS | CONDS and x in KEYWORDS:  # (if, while, until: what follows is its condition)
        stack.append(x)
        continue
      if not cmd and x in KEYWORDS and x not in ("{", "}", "fi", "done"):
        continue
      if x == "{" and (not cmd or len(cmd) == 2 and bare(cmd[0][0]) == "function"):  # (function NAME {)
        stack.append("{f" if fn or cmd else "{")
        cmd, fn = [], False
        continue
      if not cmd and x == "}":
        if stack and stack[-1] in ("{", "{f"):
          stack.pop()
        continue
      cmd.append((x, pos))
    elif x == "(":
      if cmd:
        done("(")
      else:
        stack.append("(")
    elif x == ")":
      if cmd:
        done(")")
      if stack and stack[-1] == "(":
        stack.pop()
      if fn:
        cond = False
    elif x in ("||", "&&") and not cmd:
      cond = x == "||" or last not in SETUP
    else:
      done(x)
  done("\n")


def launch_of(ws: list[tuple[str, int]], progs: set) -> dict | None:
  """A command (its words) as a launch: {prog, file (of its shipyard_capture, as written)}; None: not one."""
  try:
    words = skip_lead([Word(segments(raw), (0, 0)) for raw, _ in ws])
  except ValueError:  # (a quote without its end)
    return None
  file = None
  if words and text_of_word(words[0]) == "shipyard_capture":
    rest, words = words[1:], []
    for k, w in enumerate(rest):
      o = text_of_word(w)
      if o == "--":
        words = skip_lead(rest[k + 1:])
        break
      if o in ("-f", "--file") and k + 1 < len(rest):
        file = shown(rest[k + 1].segs)
      elif o and o.startswith("--file="):
        file = o.split("=", 1)[1]
  if not words:
    return None
  name = posixpath.basename(shown(words[0].segs))
  if name not in progs:
    return None
  valued, two, flags = OPTIONS.get(name, (set(), set(), set()))
  rest = skip(words[1:], valued, two, flags)
  prog = posixpath.basename(shown(rest[0].segs)) if rest else name
  if prog in SHELLS and len(rest) > 2 and text_of_word(rest[1]) == "-c":  # (bash -c '…': what it runs first; '…; exec "$@"' -- PROG: PROG)
    inner = first_program(shown(rest[2].segs)) or prog
    prog = posixpath.basename(shown(rest[4].segs)) if inner.startswith("$") and len(rest) > 4 else inner
  return {"prog": prog, "file": file, "launcher": name}


def skip_lead(words: list[Word]) -> list[Word]:
  """The words of a command from its program on: NAME=value, exec, env … left out."""
  while words:
    o = text_of_word(words[0])
    s = shown(words[0].segs)
    if re.match(r"[A-Za-z_]\w*=", s) or o in LEADS or o in KEYWORDS:
      words = words[1:]
    elif o == "env":
      words = words[1:]
      while words and (shown(words[0].segs).startswith("-") or re.match(r"[A-Za-z_]\w*=", shown(words[0].segs))):
        words = words[1:]
    else:
      break
  return words


def first_program(text: str) -> str | None:
  """Of a shell's -c text: the program of its first command that is not a cd, export …"""
  try:
    toks = list(tokens(text))
  except ValueError:
    return None
  begins = True
  for word, x, _ in toks:
    if not word:
      begins = True
      continue
    if begins:
      w = bare(x)
      if re.match(r"[A-Za-z_]\w*=", w) or w in LEADS or w in KEYWORDS:
        continue
      if w not in SETUP:
        return posixpath.basename(w)
      begins = False
  return None


# what Slurm says
def sacct_sh(jobs: list[str]) -> str:
  """sacct of the jobs' steps; without SubmitLine where it does not know it."""
  ids = ",".join(jobs)
  return (f"export SLURM_TIME_FORMAT=standard\nsacct -n -P -j {ids} --format={FIELDS},SubmitLine 2>/dev/null || "
          f"sacct -n -P -j {ids} --format={FIELDS} 2>/dev/null; true\n")


def sacct_steps(text: str) -> dict[str, list[dict]]:
  """{job: [its steps, by their number; .batch last]} of sacct_sh's output: {job_step, state, exit, started, finished,
  nodes, tasks, name, submit}. SubmitLine is last: it may hold | and newlines (a line that begins with no job id is the
  one before's). A heterogeneous step: its first part (12+0). CANCELLED by 1234: CANCELLED."""
  lines = []
  for ln in text.splitlines():
    if STEP_ID.match(ln) or not lines:
      lines.append(ln)
    else:
      lines[-1] += "\n" + ln
  out: dict[str, list[dict]] = {}
  for ln in lines:
    m = STEP_ID.match(ln)
    f = ln.split("|", 8)
    if not m or len(f) < 8 or m[2] is None or m[2] == "extern" or m[3] not in (None, "0"):
      continue
    out.setdefault(m[1], []).append({
      "job_step": m[2], "state": f[1].split()[0] if f[1].strip() else "", "exit": f[2], "started": sacct_time(f[3]), "finished": sacct_time(f[4]),
      "nodes": int(f[5]) if f[5].isdigit() else None, "tasks": int(f[6]) if f[6].isdigit() else None, "name": f[7], "submit": f[8] if len(f) > 8 else None})
  for steps in out.values():
    steps.sort(key=lambda s: (not s["job_step"].isdigit(), int(s["job_step"]) if s["job_step"].isdigit() else 0))
  return out


# the steps of a run
def last_round(captures: list[dict]) -> list[dict]:
  """The captures of the job script's last run (one requeued ran in the same directory: its shipyard.capture has the
  calls of each, the times of each from its own start)."""
  at = 0
  for k in range(1, len(captures)):
    a, b = captures[k - 1]["start"], captures[k]["start"]
    if a is not None and b is not None and b < a:
      at = k
  return captures[at:]


def file_re(written: str | None):
  """The files a capture's -f as written may be ($NAME, ${…}: anything)."""
  if not written:
    return None
  parts = re.split(r"\$\{[^}]*\}|\$\w+|\$\([^)]*\)", written)
  return re.compile("(?:.*/)?" + ".*".join(re.escape(p.removeprefix("./")) for p in parts))


def steps_of(launched: list[dict], slurm: list[dict] | None, captures: list[dict], t0=None, completed=True, cancelled=False) -> list[dict]:
  """A run's steps: [{n, job_step, line, what, file, state, exit, started, finished, nodes, tasks, failed, counts}].
  Where Slurm has steps, they are the steps, in the order of their ids (shown by them: step_no): each to its line of the
  job script (launched: in order where their numbers are equal and the programs agree, a shell its -c's too, else the
  next line of that program, else a loop's line again, else none: a step the program starts itself); a capture is the
  file of a step, never a step of its own: by order, the next one of its line's file to each step whose line has a
  shipyard_capture (no script known: the k-th capture to the k-th step), not by time (Slurm's clock and the node's
  differ: on jureca by some 20 s); one in no step (a command the script runs itself, an srun that failed before Slurm
  made a step): a row after them, not counted. Without them (mpirun, srun made none, runs of before): each capture a step
  (its times from t0, the script's start), as now. .batch only where it did not complete (the script itself ran out of
  memory …), not counted. A step's state and exit are Slurm's (its capture's exit where Slurm has none, or does not know yet);
  failed: FAILED, TIMEOUT, OUT_OF_MEMORY, NODE_FAIL … or an exit; CANCELLED too (an abort is CANCELLED 0:6), unless the
  run was cancelled (the cancel ended it); no end, in a run that completed or was cancelled (completed: a monitor in the
  background ends with the job): not."""
  abs_t = lambda x: None if x is None or t0 is None else t0 + x  # noqa: E731
  ofile = lambda x, c: bool(x["file"] and (rx := file_re(x["file"])) and rx.fullmatch(c["file"] or ""))  # noqa: E731
  nums = [s for s in slurm or [] if s["job_step"] != "batch"]
  batch = [{**s, "cap": None, "counts": False} for s in slurm or [] if s["job_step"] == "batch" and s["state"] and s["state"] != "COMPLETED"]
  own = lambda c, counts: {"job_step": None, "state": None if c["exit"] is None else "COMPLETED" if c["exit"] == 0 else "FAILED",  # noqa: E731
                           "exit": None if c["exit"] is None else str(c["exit"]), "started": abs_t(c["start"]), "finished": abs_t(c["end"]),
                           "nodes": None, "tasks": None, "name": None, "submit": None, "cap": c, "counts": counts}
  rows = [{**s, "cap": None, "counts": True} for s in nums] if nums else [own(c, True) for c in captures]
  nxt = 0
  for r in rows:  # (each to its line)
    c, k = r["cap"], int(r["job_step"]) if (r["job_step"] or "").isdigit() else None
    name = posixpath.basename(r["name"] or "") or None
    fits = lambda x, name=name, c=c: (name is None or name in (x["prog"], x["launcher"]) or name in SHELLS) and (  # noqa: E731
      c is None or x["file"] is None or ofile(x, c))
    hit = k if k is not None and nxt <= k < len(launched) and fits(launched[k]) else next((i for i in range(nxt, len(launched)) if fits(launched[i])), None)
    if hit is not None:
      r["line"], nxt = launched[hit], hit + 1
    else:  # (a loop: its line again)
      r["line"] = next((launched[i] for i in range(min(nxt, len(launched)) - 1, -1, -1) if launched[i]["loop"] and fits(launched[i])), None)
  if nums and captures:  # (the captures to Slurm's steps, by order)
    if launched:
      ci = 0
      for r in rows:
        x = r["line"]
        j = next((j for j in range(ci, len(captures)) if ofile(x, captures[j])), None) if x and x["file"] else None
        if j is not None:
          r["cap"], ci = captures[j], j + 1
    else:
      for r, c in zip(rows, captures):
        r["cap"] = c
    took = {id(r["cap"]) for r in rows if r["cap"] is not None}  # (one in no step of Slurm's: a command the script runs
    for c in captures:  # itself, an srun that failed before Slurm made its step: a row apart, not counted)
      if id(c) not in took:
        rows.append({**own(c, False), "line": next((x for x in launched if ofile(x, c)), None)})
  out = []
  for n, r in enumerate(rows + [{**b, "line": None} for b in batch]):
    c, line, st, exit_ = r["cap"], r["line"], r["state"], r["exit"]
    slurm_late = r["job_step"] is not None and st in NOT_YET  # (Slurm does not know yet)
    if c is not None and c["exit"] is not None and (exit_ in (None, "") or slurm_late):
      exit_ = str(c["exit"])
    if st == "CANCELLED":
      failed = not cancelled
    elif st is None:
      failed = not completed
    elif slurm_late:
      failed = c is not None and c["exit"] not in (None, 0)
    else:
      failed = st in FAILS or exit_ not in (None, "", "0", "0:0")
    name = posixpath.basename(r["name"] or "") or None
    out.append({"n": n + 1, "job_step": r["job_step"], "line": line["line"] if line else None,
                "what": line["what"] if line else (r["name"] if r["job_step"] == "batch" else name or (posixpath.basename(c["file"]) if c and c["file"] else None)),
                "file": c["file"] if c else None, "state": st, "exit": exit_, "started": r["started"], "finished": r["finished"],
                "nodes": r["nodes"], "tasks": r["tasks"], "failed": bool(failed), "counts": r["counts"]})
  return out


def step_say(x: dict) -> str:
  """How a step went, in a word or two: exit 134, out of memory, time limit, cancelled …"""
  st, ex = x["state"], str(x["exit"] or "")
  if st in SAY:
    return SAY[st]
  code, _, sig = ex.partition(":")
  return f"exit {code}" if code not in ("", "0") else f"signal {sig}" if sig not in ("", "0") else (st or "").lower()


def step_no(x: dict) -> str:
  """A step's number as shown: Slurm's id of it (0, 1 …), batch; without Slurm's steps its place (1, 2 …)."""
  return x["job_step"] if x.get("job_step") and (x["job_step"].isdigit() or x["job_step"] == "batch") else str(x["n"])


def steps_counts(rows: list[dict], sources: list[str]) -> dict:
  """runs.steps of a run's steps: {n, failed, from, v (the way they were worked out: STEPS_V), batch: how .batch failed
  (not counted), ids: the numbers of the failed (IDS at most), first: the first five failed, as step N (what): how}."""
  mine = [x for x in rows if x["counts"]]
  bad = [x for x in mine if x["failed"]]
  batch = next((x for x in rows if x["job_step"] == "batch" and x["failed"]), None)
  return {"n": len(mine), "failed": len(bad), "from": "+".join(sources) or "none", "v": STEPS_V, **({"batch": step_say(batch)} if batch else {}),
          **({"ids": [step_no(x) for x in bad[:IDS]], "first": [f"step {step_no(x)}" + (f" ({x['what']})" if x["what"] else "") + f": {step_say(x)}"
                                                                for x in bad[:5]]} if bad else {})}


def steps_text(steps, state=None) -> str:
  """15 of 93 steps failed; 6 of 12 steps failed + batch (the job script itself failed too); '' where none did (one step
  of one that failed: it said so already)."""
  if not isinstance(steps, dict) or not steps.get("failed"):
    return ""
  if steps["n"] == 1 and steps["failed"] == 1 and state in FINAL and state != "completed":
    return ""
  return f"{steps['failed']} of {steps['n']} step{'s' if steps['n'] != 1 else ''} failed" + (" + batch" if steps.get("batch") else "")


def mixed_steps(steps, state) -> bool:
  """Some of a run that ended failed of its job steps, not all (the batch not counted): its state's word stays (completed,
  failed: as Slurm says), in yellow, neither green nor red (433: completed, 2 of 28; 435: failed, 6 of 12); not of one
  cancelled (grey)."""
  return isinstance(steps, dict) and 0 < (steps.get("failed") or 0) < (steps.get("n") or 0) and state in FINAL and state != "cancelled"


def kept_slurm(rows: list[dict]) -> list[dict]:
  """What Slurm said of a run's steps, as sacct_steps, of its rows kept (run_steps: worked out again). Its name where no
  line was found for it (else None: any line fits); an exit without ':' was its capture's, over Slurm's 0:0."""
  out = []
  for x in rows:
    if x["job_step"] is None:  # (a capture: read again of its file)
      continue
    ex = x["exit"]
    if x["job_step"] != "batch" and ex not in (None, "") and ":" not in str(ex):
      ex = "" if x["state"] in NOT_YET else "0:0"
    out.append({"job_step": x["job_step"], "state": x["state"], "exit": ex, "started": x["started"], "finished": x["finished"],
                "nodes": x["nodes"], "tasks": x["tasks"], "name": x["what"] if x["line"] is None else None, "submit": None})
  out.sort(key=lambda s: (not s["job_step"].isdigit(), int(s["job_step"]) if s["job_step"].isdigit() else 0))
  return out


# where a run under way is
def steps_planned(script: str | None, word: str | None = None) -> dict:
  """runs.steps of a run as it goes in: {of: how many launches its job script has (launches), about: how many run is not
  known before (one in a loop, an if …)}."""
  try:
    ls, about = launches(script or "", word)
  except Exception as e:  # (one that cannot be read: none known)
    log.warning(f"a job script not read for its steps: {e}")
    ls, about = [], False
  return {"of": len(ls), "about": about}


def steps_asked(steps) -> bool:
  """Whether squeue is asked where a run running is: more than one launch in its job script, or one in a loop or if."""
  return isinstance(steps, dict) and ((steps.get("of") or 0) > 1 or bool(steps.get("about")) and (steps.get("of") or 0) > 0)


def squeue_sh(jobs: list[str]) -> str:
  """squeue of the steps running of the jobs (array tasks: JOB_TASK): slurmctld lists theirs only."""
  return f"squeue -s -h -j {','.join(jobs)} -o '%i|%j|%M|%N' 2>/dev/null; true"


def squeue_steps(text: str) -> dict[str, dict]:
  """{job: {n: the step it is at (the highest of those running, + 1: Slurm counts from 0), name: that step's}} of squeue_sh's
  output. A job with none running (between two; .batch, .extern only) not in it: nothing is known of it then."""
  out: dict[str, dict] = {}
  for ln in text.splitlines():
    m = STEP_NOW.match(ln)
    if m and int(m[2]) + 1 > out.get(m[1], {}).get("n", 0):
      out[m[1]] = {"n": int(m[2]) + 1, "name": (ln.split("|") + [""])[1].strip() or None}
  return out


def step_what(launched: list[dict], n: int, name: str | None) -> str | None:
  """What step n of a run running is: its line's program (and the cd before it, its capture's file) where that line's
  program is the step's (an srun that made no step moves the numbers); else the step's name as Slurm says it."""
  x = launched[n - 1] if 0 < n <= len(launched) else None
  if x and (name is None or name in (x["prog"], x["launcher"]) or name in SHELLS):
    return x["what"] + (f" → {x['file']}" if x["file"] else "")
  return name


def step_at_text(steps, state=None) -> str:
  """Where a run running is: step 12 of 93, step 12 of about 20, step 13 (more than its job script has); '' not known,
  or one step in all."""
  if state != "running" or not isinstance(steps, dict) or not steps.get("n") or not steps_asked(steps):
    return ""
  n, of = steps["n"], steps["of"]
  return f"step {n}" if n > of else f"step {n} of {'about ' if steps.get('about') else ''}{of}"


def loads(text) -> dict | None:
  try:
    v = json.loads(text) if text else None
  except ValueError:
    return None
  return v if isinstance(v, dict) else None


class Steps:
  """Yard: a run's job steps."""

  STEPS_EACH = 20  # (runs of before looked at each time the poller is idle)

  def ask_steps(self, m, rows) -> dict | None:
    """{run: its steps as Slurm says them (sacct_steps)} of runs (rows with id, job) of a machine, in one sacct; None:
    it could not be asked."""
    jobs = sorted({r["job"] for r in rows if r["job"]})
    if not jobs:
      return {}
    try:
      out = m.sh(sacct_sh(jobs), timeout=120).decode("utf-8", "replace")
    except Exception as e:
      log.warning(f"runs on {m.name}: their job steps not known (sacct): {e}")
      return None
    by = sacct_steps(out)
    return {r["id"]: by.get(r["job"], []) for r in rows}

  def slurm_runs(self, ids) -> list[dict]:
    """Of the runs, those Slurm ran (their job known): id, job, steps."""
    if not ids:
      return []
    return self.q(f"SELECT runs.id, runs.job, runs.steps FROM runs JOIN arrays ON arrays.id = runs.array WHERE runs.id IN ({','.join('?' * len(ids))}) "
                  "AND arrays.launcher = 'slurm' AND runs.job IS NOT NULL AND runs.job != ''", list(ids))

  def write_steps(self, run_id, slurm=None, tries=None, kept=False) -> dict | None:
    """A run's steps (steps_of) into run_steps and runs.steps, of its files here (job.sh, shipyard.capture) and what Slurm
    said (slurm; None: not asked (tries None), or it could not be). tries: how often Slurm was asked so far: while it says
    a step runs, or could not be asked, it is again (runs.steps: late, asked) until TRIES. kept: worked out again, what
    Slurm said as it was kept (kept_slurm), no machine asked. The steps, or None: the run is gone (kept: or its captures,
    read then, are not here now: left as it is)."""
    rs = self.q("SELECT * FROM runs WHERE id=?", (run_id,))
    if not rs:
      return None
    r, now = rs[0], time.time()
    was = loads(r["steps"]) or {}
    if slurm is None and tries and tries > 1 and "from" in was:  # (asked again, not answered: what it had stays)
      steps = {k: v for k, v in was.items() if k not in ("late", "asked")}
      if tries < TRIES:
        steps.update(late=tries, asked=now)
      self.x("UPDATE runs SET steps=? WHERE id=?", (json.dumps(steps), run_id))
      return steps
    script, caps = self.step_files(r)
    if kept:
      had = self.run_steps(run_id)
      if not caps and any(x["file"] or x["job_step"] is None for x in had):
        return None
      slurm = kept_slurm(had) if "slurm" in str(was.get("from", "")) else None
    try:
      launched, _ = launches(script) if script else ([], False)
    except Exception as e:  # (one that cannot be read: no lines)
      log.warning(f"run {run_id}: its job script not read for its steps: {e}")
      launched = []
    rows = steps_of(launched, slurm, caps, r["started"], completed=r["state"] in ("completed", "cancelled"),
                    cancelled=r["state"] == "cancelled") if slurm or caps else []
    sources = (["slurm"] if slurm is not None else []) + (["captures"] if caps else [])
    steps = {**{k: v for k, v in was.items() if k in ("of", "about")}, **steps_counts(rows, sources)}
    if tries is not None and tries < TRIES and (slurm is None or any(s["state"] in NOT_YET for s in slurm)):
      steps.update(late=tries, asked=now)
    with self.lock:
      if self.db.execute("UPDATE runs SET steps=? WHERE id=?", (json.dumps(steps), run_id)).rowcount:
        self.db.execute("DELETE FROM run_steps WHERE run=?", (run_id,))
        self.db.executemany("INSERT INTO run_steps (run, n, job_step, line, what, file, state, exit, started, finished, nodes, tasks, failed, counts) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            [(run_id, x["n"], x["job_step"], x["line"], x["what"], x["file"], x["state"], x["exit"], x["started"], x["finished"],
                              x["nodes"], x["tasks"], int(x["failed"]), int(x["counts"])) for x in rows])
      self.db.commit()
    self.rows_anew()
    self.tell()
    return steps

  def step_files(self, r) -> tuple[str | None, list[dict]]:
    """(its job.sh, its captures) of a run's files here; else the job script as submitted (fp_src), no captures."""
    script, caps = None, []
    try:
      local = self.local_run_dir(self.study(r["study"]), r)
    except Exception:
      local = None
    if local is not None:
      try:
        script = (local / RUN_SCRIPT).read_text(errors="replace")
      except OSError:
        pass
      try:
        caps = last_round(parse_captures((local / CAPTURES).read_text(errors="replace")))
      except OSError:
        pass
    return script if script is not None else self.submitted_script(r), caps

  def submitted_script(self, r) -> str | None:
    """A run's job script as it was submitted (fp_src: without the lines shipyard adds); None: not known."""
    try:
      h = ((json.loads(r["run_env"] or "{}").get("fp_src") or {}).get("files") or {}).get(RUN_SCRIPT)
      return self.blob_get(h) if h else None
    except (ValueError, AttributeError, TypeError):
      return None

  def steps_first(self, r) -> dict:
    """(poller) runs.steps of a run under way that went in before its launches were counted: of its job script as
    submitted, once (written)."""
    steps = {**(loads(r["steps"]) or {}), **steps_planned(self.submitted_script(r))}
    self.x("UPDATE runs SET steps=? WHERE id=?", (json.dumps(steps), r["id"]))
    return steps

  def steps_now(self, rows, said: dict) -> None:
    """(poller) Where runs running are (said: squeue_steps of their machine): runs.steps' n (and what: that step's program
    or file) written where it changed. A run of which nothing is said (between two steps; squeue could not tell) keeps
    its last. No state changes: no line in its history."""
    for r in rows:
      x = said.get(r["job"])
      steps = loads((self.q("SELECT steps FROM runs WHERE id=?", (r["id"],)) or [{}])[0].get("steps"))
      if not x or steps is None or steps.get("n") == x["n"]:
        continue
      launched = launches(self.submitted_script(r) or "")[0] if 0 < x["n"] <= steps.get("of", 0) else []
      steps.update(n=x["n"], what=step_what(launched, x["n"], x["name"]))
      self.x("UPDATE runs SET steps=? WHERE id=? AND state='running'", (json.dumps(steps), r["id"]))

  def steps_again(self, name, ids) -> None:
    """(the machine's thread of copies) Of runs whose steps Slurm said were running, or could not be asked: asked again."""
    try:
      m = self.machine(name)
      rows = self.slurm_runs(ids)
      if m.disconnected or not rows:
        return
      said = self.ask_steps(m, rows)
      for r in rows:
        k = (loads(r["steps"]) or {}).get("late") or 0
        self.write_steps(r["id"], None if said is None else said.get(r["id"], []), tries=k + 1)
    finally:
      self._steps_asking.difference_update(ids)

  def steps_due(self, mine="", args=(), copies: list | None = None) -> None:
    """(poller) The runs whose steps are to be asked of Slurm again: on their machine's thread of copies (added to copies)."""
    asking = self.__dict__.setdefault("_steps_asking", set())
    by, now = {}, time.time()
    for r in self.q(f"SELECT id, target, steps FROM runs WHERE steps LIKE '%\"late\"%' AND copying IS NULL{mine}", args):
      st = loads(r["steps"]) or {}
      if r["id"] not in asking and st.get("late") and now >= (st.get("asked") or 0) + POLL_RUNNING:
        by.setdefault(base_of(r["target"]), []).append(r["id"])
    for name, ids in by.items():
      try:
        if self.machine(name).disconnected:
          continue
      except ValueError:  # (a machine no longer configured: as it was)
        continue
      asking.update(ids)
      t = self.apart(("copies", name), lambda name=name, ids=ids: self.steps_again(name, ids), after=True)
      if copies is not None:
        copies.append(t)

  def steps_of_before(self) -> None:
    """(poller, idle) Ended runs whose steps were not looked at yet (runs of before, a shipyard stopped in between): from
    their files here, no machine asked; STEPS_EACH at a time. Nothing there: none, not looked at again. Those worked out
    by a shipyard of before (v below STEPS_V; not late: Slurm is asked of them again): worked out again of what is kept
    (write_steps kept); their captures not here now: left as they are."""
    skip_ = self.__dict__.setdefault("_steps_skip", set())
    rows = self.q(f"SELECT id, study, steps FROM runs WHERE state IN ({','.join('?' * len(FINAL))}) AND copying IS NULL "
                  f"AND (steps IS NULL OR steps NOT LIKE '%\"from\"%' OR steps NOT LIKE '%\"v\": {STEPS_V}%' AND steps NOT LIKE '%\"late\"%') "
                  "ORDER BY id DESC LIMIT ?", (*FINAL, self.STEPS_EACH + len(skip_)))
    for r in [r for r in rows if r["id"] not in skip_][:self.STEPS_EACH]:
      try:
        self.study(r["study"])
      except Exception:  # (its study does not read now: left as it is)
        skip_.add(r["id"])
        continue
      try:
        was = loads(r["steps"]) or {}
        if "from" not in was:
          self.write_steps(r["id"])
        elif was.get("v") != STEPS_V and self.write_steps(r["id"], kept=True) is None:
          skip_.add(r["id"])
      except Exception as e:
        skip_.add(r["id"])
        log.warning(f"run {r['id']}: its job steps: {e}")

  def ask_run_steps(self, run_id) -> dict:
    """Slurm asked now of a run's steps (sacct; a run of before, or one it could not tell then), written as when it ended:
    {steps (runs.steps), found (how many steps Slurm knows)}."""
    rows = self.slurm_runs([run_id])
    if not rows:
      raise ValueError(f"run {run_id} was no Slurm job (or its job is not known): Slurm has no steps of it")
    r = self.one("SELECT target FROM runs WHERE id=?", (run_id,))
    m = self.machine(r["target"])
    by = sacct_steps(m.sh(sacct_sh([rows[0]["job"]]), timeout=120).decode("utf-8", "replace"))
    said = by.get(rows[0]["job"], [])
    return {"steps": self.write_steps(run_id, said), "found": len(said)}

  def run_steps(self, run_id) -> list[dict]:
    """The rows of a run's steps (run_steps), in their order."""
    self.one("SELECT id FROM runs WHERE id=?", (run_id,), f"No run {run_id}")
    return self.q("SELECT n, job_step, line, what, file, state, exit, started, finished, nodes, tasks, failed, counts FROM run_steps WHERE run=? ORDER BY n", (run_id,))
