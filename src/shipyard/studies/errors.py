"""Why a run failed, in full: the error messages in what it left (stderr, stdout, the files of its failed job steps, the
other files it wrote), each once (the same but for numbers, nodes, ranks, addresses and points: one entry, with where
each was), and under each failed step those of its file. Of each file its first HEAD and last TAIL bytes, ALL in all:
a file of 100 MB is not read whole (the lines of its end: their numbers not known here)."""

from __future__ import annotations
import re
from pathlib import Path

from ..capture import CAPTURE_RE, MANIFEST as CAPTURES, parse_captures
from .keys import RESERVED_FILES, STD_FILES
from .results import SIGNALS, log_files, log_reason

HEAD, TAIL, ALL = 256_000, 2_000_000, 60_000_000  # (bytes read of a file's start, of its end, of all files)
MSG_LINES, MSG_BYTES = 40, 8000  # (a message: lines at most (a Traceback: to its end), then cut)
MAX_ERRORS, MAX_PLACES, MAX_FILES = 100, 100, 50  # (entries; places of one; files read besides those of failed steps)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# an error line: WHY_RES's words (and fault), and what programs, MPI and Slurm write when they fail
WORDS = re.compile(r"(?i)\b(error|fatal|exception|not found|no such file|cannot|could not|failed|out of memory|"
                   r"segmentation fault|fault|undefined symbol)\b")
MARKS = re.compile(r"\bAssertion\b|terminate called|^Traceback \(most recent call last\)|^\*\*\*.*\b(?:error|signal|detected|abort\w*|terminat\w*|fail\w*|kill\w*|crash\w*|fault|corrupt\w*)\b.*\*\*\*\s*$|\bAborted\b|"
                   r"core dumped|^srun: error:|^slurmstepd(?:-[\w.-]+)?: error:|error: \*\*\* (?:STEP|JOB) .*CANCELLED|"
                   r"prterun noticed|\bwhat\(\):|^\[shipyard\] ")
NOT = re.compile(r"^srun: (?:Terminating|Force Terminated)|Waiting up to \d+ seconds|^shipyard: output ")
WARN = re.compile(r"(?i)\bwarn(?:ing)?s?\b")
ERR_FATAL = re.compile(r"(?i)\b(?:error|fatal)\b")
NONE_ = re.compile(r"(?i)\b(?:0|no) errors?\b")
RULE = re.compile(r"^\s*[-=*_#~]{3,}\s*$")  # (a line across: as a blank one)
SLURM = re.compile(r"^(?:srun|slurmstepd)\b|^\[[\dT:.-]+\] error: |error: \*\*\* (?:STEP|JOB) ")  # (srun's, slurmstepd's)
# the same message but for: key=value (a point's name), addresses, numbers (nodes, ranks, times …), task(s)
SAME = [(re.compile(r"\b([A-Za-z_][\w.]*)=[^\s/,;:'\"()\[\]]+"), r"\1=#"), (re.compile(r"0x[0-9a-fA-F]+"), "#"),
        (re.compile(r"\d+"), "#"), (re.compile(r"#(?:[-,.:]#)+"), "#"), (re.compile(r"\btasks\b"), "task")]


def exit_how(exit_code) -> str:
  """An exit code in words: 'aborted (exit 134)', 'command not found (exit 127)', 'exit 1'; '' none."""
  code = str(exit_code or "").split(":")[0]
  if not code.isdigit():
    return ""
  n = int(code)
  return (f"{SIGNALS.get(n - 128, f'signal {n - 128}')} (exit {n})" if 128 < n <= 192 else "command not found (exit 127)" if n == 127
          else "not executable (exit 126)" if n == 126 else f"exit {n}")


def is_error(t: str) -> bool:
  """Whether a line says something failed (not a warning, unless it says error or fatal too; not srun's own lines
  as it ends the others, nor '0 errors')."""
  if NOT.search(t):
    return False
  t2 = NONE_.sub("", t)
  if WARN.search(t2) and not ERR_FATAL.search(t2):
    return False
  return bool(MARKS.search(t2) or WORDS.search(t2))


def kind_of(t: str) -> str:
  return "shipyard" if t.startswith(("[shipyard] ", "shipyard: ")) else "slurm" if SLURM.search(t) else "program"


def same_key(text: str) -> str:
  for rx, to in SAME:
    text = rx.sub(to, text)
  return text


def parts_of(f: Path, size: int, left: int) -> list[tuple[int, bytes, bool]]:
  """(where it begins, the bytes, whether its lines' numbers are known) of a file: whole, or its first HEAD and its last
  TAIL bytes (each begun and ended at a line), left at most."""
  with open(f, "rb") as fh:
    if size <= min(HEAD + TAIL, left):
      return [(0, fh.read(size), True)]
    head = fh.read(min(HEAD, left))
    head = head[:head.rfind(b"\n") + 1] or head
    out = [(0, head, True)]
    n = min(TAIL, left - len(head), size - len(head))
    if n > 0:
      fh.seek(size - n)
      tail = fh.read(n)
      cut = tail.find(b"\n")
      if cut >= 0:
        out.append((size - n + cut + 1, tail[cut + 1:], False))
  return out


def lines_of(data: bytes, start: int, numbered: bool, std: str | None, captured: bool) -> list[tuple]:
  """(line (from 1; None: not known), byte it begins at, stream (out, err; None: not known), text) of each line: \\r ends
  one too (the same number), its colours and the capture's marks taken off."""
  out, at, n = [], start, 1
  for raw in data.split(b"\n"):
    t = ANSI.sub("", raw.decode("utf-8", "replace"))
    st = std
    m = CAPTURE_RE.match(t)
    if m[2] or captured and m.end():  # (out| err|: also of a file not known to be one; its time alone: of one known)
      st, t = m[2] or st, t[m.end():]
    for seg in [s for s in t.split("\r") if s.strip()] or [""]:  # (a blank line: one too, it ends a message)
      out.append((n if numbered else None, at, st, seg.rstrip()))
    at += len(raw) + 1
    n += 1
  return out


def messages(lines: list[tuple]) -> list[dict]:
  """The error messages of a file's lines: an error line, then those that go on with it (of the same stream; to a blank
  line, the next error line or warning, srun's own lines; MSG_LINES at most; a Traceback: to its last line; an indented
  line always goes on; a blank line or one across ends it). An indented line begins one only on stderr (on stdout it
  is likelier a table's: 'relative error  1e-12')."""
  out, i = [], 0
  while i < len(lines):
    n, at, st, t = lines[i]
    if not t or t[:1] in " \t" and st != "err" or not is_error(t):  # (indented: of what came before; on stderr, by itself)
      i += 1
      continue
    msg, j, tb = [t.lstrip()], i + 1, t.startswith("Traceback (most recent call last)")
    while j < len(lines) and (tb or len(msg) < MSG_LINES):
      _, _, st2, t2 = lines[j]
      if not t2 or RULE.match(t2) or (st and st2 and st2 != st):
        break
      ind = t2[:1] in " \t"
      if tb:
        msg.append(t2)
        j += 1
        if not ind:  # (its last line: the exception)
          break
        continue
      if not ind and (is_error(t2) or WARN.search(t2) or SLURM.search(t2) or NOT.search(t2)):
        break
      msg.append(t2)
      j += 1
    text = "\n".join(msg)
    out.append({"text": text[:MSG_BYTES], "cut": len(text) > MSG_BYTES, "line": n, "at": at, "stream": st, "kind": kind_of(t)})
    i = j
  return out


def failed_files(steps: list[dict]) -> list[str]:
  """The files of a run's failed steps (their captures'), in their order."""
  return list(dict.fromkeys(x["file"] for x in steps if x.get("failed") and x.get("file")))


def run_errors(local: Path, exit_code, steps: list[dict], captures: list[dict]) -> dict:
  """A run's errors, of its files here: {how (its exit code in words), steps: [its failed steps: {n, what, file, state,
  exit, how, job_step, counts (not: .batch, a capture in no step of Slurm's), errors: [[the entry, line, at] in its file:
  the program's own first, srun's last]}], errors:
  [{text, cut, file, line (None: in the end of a large file, not numbered), at (byte), stream, kind (shipyard, program,
  slurm), places: [[file, line, at]] (of each time it was there, the first MAX_PLACES), n (how often), files (in how
  many)}], more (entries past MAX_ERRORS), read (bytes)}. steps: the rows of its steps (run_steps), captures: its calls
  of shipyard_capture."""
  local = Path(local)
  steps = steps or [{"n": i + 1, "what": Path(c["file"]).name, "file": c["file"], "state": None, "exit": str(c["exit"]), "failed": True}
                    for i, c in enumerate(captures) if c.get("exit") not in (None, 0) and c.get("file")]  # (not known yet: its captures that failed)
  fails = failed_files(steps)
  capped = {c["file"] for c in captures if c.get("perl") and (c.get("mode") == "b" or c.get("timestamp"))}
  names = [*STD_FILES[::-1], *fails]
  names += [str(f.relative_to(local)) for f in (log_files(local, MAX_FILES) if local.is_dir() else []) if str(f.relative_to(local)) not in names]
  errors, by, more, left = [], {}, 0, ALL
  for name in names:
    f = local / name
    if left <= 0 or name.startswith("/") or ".." in Path(name).parts or (name in RESERVED_FILES and name not in STD_FILES):
      continue
    try:
      size = f.stat().st_size
      if not f.is_file() or not size:
        continue
      with open(f, "rb") as fh:
        if b"\0" in fh.read(4096):
          continue
      parts = parts_of(f, size, left)
    except OSError:
      continue
    for start, data, numbered in parts:
      left -= len(data)
      std = "err" if name == "stderr" else "out" if name == "stdout" else None
      for m in messages(lines_of(data, start, numbered, std, name in capped)):
        k = same_key(m["text"])
        e = by.get(k)
        if e is None:  # (a new one)
          if len(errors) >= MAX_ERRORS:
            more += 1
            continue
          e = by[k] = {**m, "file": name, "places": [], "n": 0, "files": 0, "_files": set()}
          errors.append(e)
        e["n"] += 1
        new = name not in e["_files"]
        if new:
          e["_files"].add(name)
          e["files"] += 1
        if new or len(e["places"]) < MAX_PLACES:  # (of each file one at least: its step's)
          e["places"].append([name, m["line"], m["at"]])
  out_steps = []
  index = {id(e): i for i, e in enumerate(errors)}
  for x in steps:
    if not x.get("failed"):
      continue
    mine = []
    for e in errors:
      p = next((p for p in e["places"] if p[0] == x.get("file")), None) if x.get("file") else None
      if p:
        mine.append([index[id(e)], p[1], p[2]])
    mine.sort(key=lambda y: errors[y[0]]["kind"] == "slurm")  # (the program's own message first)
    out_steps.append({k: x.get(k) for k in ("n", "what", "file", "state", "exit", "job_step")} | {"how": step_how(x), "errors": mine, "counts": bool(x.get("counts", True))})
  for e in errors:
    e.pop("_files")
  return {"how": exit_how(exit_code), "steps": out_steps, "errors": errors, "more": more, "read": ALL - left}


STEP_SAY = {"TIMEOUT": "time limit", "OUT_OF_MEMORY": "out of memory", "NODE_FAIL": "node failure", "CANCELLED": "cancelled",
            "PREEMPTED": "preempted", "BOOT_FAIL": "boot failure", "DEADLINE": "deadline"}


def step_how(x: dict) -> str:
  """How a step ended, in words: 'exit 134 (aborted)', 'out of memory', 'cancelled' …"""
  st, ex = x.get("state"), str(x.get("exit") or "")
  if st in STEP_SAY:
    return STEP_SAY[st]
  code, _, sig = ex.partition(":")
  if code.isdigit() and int(code):
    n = int(code)
    return f"exit {n}" + (f" ({SIGNALS.get(n - 128, f'signal {n - 128}')})" if 128 < n <= 192 else "")  # (255: srun's own, no signal)
  if sig.isdigit() and int(sig):
    return SIGNALS.get(int(sig), f"signal {sig}")
  return (st or "").lower() or "did not end"


def failure_reason(local: Path, exit_code, steps: list[dict] | None = None, captures: list[dict] | None = None) -> str:
  """Why a run failed, in a line (the table, the CLI): the first error of its first failed step (steps: the rows of
  run_steps; else its captures that failed, of its shipyard.capture), 300 characters at most, the file it is in after
  it; none: log_reason (its stderr, stdout …)."""
  local = Path(local)
  if captures is None:
    try:
      captures = parse_captures((local / CAPTURES).read_text(errors="replace"))
    except OSError:
      captures = []
  x = run_errors(local, exit_code, steps or [], captures) if steps or captures else {"steps": []}
  e = next((x["errors"][s["errors"][0][0]] | {"file": s["file"]} for s in x["steps"] if s["errors"]), None)
  if e is None:
    return log_reason(local, exit_code)
  line = e["text"].split("\n")[0].strip()
  line = (line[:300] + "…" if len(line) > 300 else line) + ("" if e["file"] in STD_FILES else f" (in {e['file']})")
  code, how = str(exit_code or "").split(":")[0], x["how"]
  how = f"exit {code}" if code in ("126", "127") else how  # (127: also a program whose libraries do not load; the line says which)
  return f"{how}: {line}" if how else line
