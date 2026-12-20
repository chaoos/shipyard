"""results.csv and summary.csv, the runs selected, why a run failed."""

from __future__ import annotations
import csv
import fnmatch
import io
import json
import re
import statistics
from pathlib import Path
from typing import TYPE_CHECKING

from ..common import read_end
from ..params import value_text
from .keys import STD_FILES, RESERVED_FILES
from .values import col_of

if TYPE_CHECKING:
  from .model import Study


def run_name(target, slug, rep) -> str:
  """A run's name in a study: MACHINE/POINT/rN (what the run selection matches; rep: its place among those of its point
  that count)."""
  return f"{target}/{slug}/r{rep}"


def run_selected(only: list, target, slug, rep) -> bool:
  """Whether a run is one of those selected: it matches one of only (a pattern with * ? [ ]: the whole name; else a
  part of it, e.g. SOLVER=cg), if there are any."""
  n = run_name(target, slug, rep)
  hit = lambda p: fnmatch.fnmatchcase(n, p) if any(c in p for c in "*?[") else p in n  # noqa: E731
  return not only or any(hit(p) for p in only)


def is_warm(r) -> bool:
  """Whether a run is a warm-up run: a row of runs as it was submitted (1, 2: an extra one asked for), a run of the
  results as it counts now."""
  return bool(r.get("warm"))


def alias_of(study, axes) -> set:
  """{global_size}, if it is {size}'s other name (alias_size): no column of its own (scripts read size)."""
  return set() if "global_size" in {*axes, *getattr(study, "computed", {})} else {"global_size"}


def summary_csv(study, runs: list[dict], how: str) -> str:
  """The repeats of each point combined (its completed runs, per machine; the warm-up repeats left out): each number
  the mean, median, min or max of its repeats (with mean: NAME_std too), and repeats: how many there were."""
  axes = study.axis_names()
  derived = sorted({k for r in runs for k in r["values"] if k not in axes} - alias_of(study, axes))
  groups = {}
  for r in runs:
    if r["state"] == "completed" and not is_warm(r):
      groups.setdefault((r["target"], json.dumps(r["values"], sort_keys=True)), []).append(r)
  num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
  nums = lambda r: {**{k: v for k, v in r["metrics"].items() if num(v)},  # noqa: E731
                    **{k: v for k, v in (("elapsed_s", r.get("elapsed")), ("node_hours", r.get("node_hours"))) if num(v)}}
  cols = list(dict.fromkeys([col_of(e) for e in study.extract] + [col_of(x) for x in study.derive_cols]
                            + [k for r in runs for k in nums(r)]))
  cols = [c for c in cols if any(c in nums(r) for rs in groups.values() for r in rs)]
  stat = {"mean": statistics.fmean, "median": statistics.median, "min": min, "max": max}[how]
  fmt = lambda x: f"{x:.12g}" if isinstance(x, float) else str(x)  # noqa: E731
  buf = io.StringIO()
  w = csv.writer(buf, lineterminator="\n")
  w.writerow(["target", *axes, *derived, "repeats", *[y for c in cols for y in ([c, f"{c}_std"] if how == "mean" else [c])]])
  for (target, _), rs in groups.items():
    v = rs[0]["values"]
    row = [target, *[value_text(v.get(k, "")) for k in axes + derived], len(rs)]
    for c in cols:
      xs = [nums(r)[c] for r in rs if c in nums(r)]
      row.append(fmt(stat(xs)) if xs else "")
      if how == "mean":
        row.append(fmt(statistics.stdev(xs)) if len(xs) > 1 else "")
    w.writerow(row)
  return buf.getvalue()


# which run a row of the results is, after its values: its id, its Try or Run (batch) and which of the two it was
# (submitted_as), the study's version it ran with, when it was submitted, what it is now (current: yes, accepted, files
# missing, outdated, not in the study; none: it never ran)
RUN_COLUMNS = ("run", "batch", "submitted_as", "version", "at", "current")
# of a study of data points: which attempt, its Collect (its step, its job's id: columns of their own before)
ATTEMPT_COLUMNS = ("attempt", "collect", "version", "at", "current")


def results_csv(study: Study, runs: list[dict]) -> str:
  """The results table: one row per finished run, with its point, provenance, metrics and which run it is (RUN_COLUMNS:
  but those the study has a value of the name of; of a study of data points a row per attempt, ATTEMPT_COLUMNS)."""
  axes = study.axis_names()
  derived = sorted({k for r in runs for k in r["values"] if k not in axes} - alias_of(study, axes))
  metrics = list(dict.fromkeys([col_of(e) for e in study.extract] + [col_of(x) for x in getattr(study, "derive_cols", [])]
                               + [k for r in runs for k in r["metrics"]]))
  prof = ["profiled"] if any(r.get("profiled") for r in runs) or any(j.profile for j in study.all_jobs()) else []  # (what each ran with: ran_profiled)
  warm = ["warmup"] if any(r.get("warm") for r in runs) or getattr(study, "warmup", 0) else []  # (a warm-up run: yes)
  head = ["target", *axes, *derived, "repeat", *warm, *prof, "state", "build", "commit", "fingerprint", "job", "nodes",
          "elapsed_s", "node_hours", *metrics]
  own = [c for c in (ATTEMPT_COLUMNS if study.data_points else RUN_COLUMNS) if c not in {*axes, *derived, *metrics}]
  buf = io.StringIO()
  w = csv.writer(buf, lineterminator="\n")
  w.writerow(head + own)
  for r in runs:
    v, m = r["values"], r["metrics"]
    w.writerow([r["target"], *[value_text(v.get(k, "")) for k in axes + derived], r["rep"],
                *(["yes" if r.get("warm") else "no"] if warm else []), *(["yes" if r.get("profiled", study.for_target(r["target"]).profiled()) else "no"] if prof else []), r["state"], r["build"] or "",
                r["commit"] or "", r["fingerprint"] or "", r["job"] or "", r["nnodes"] or "",
                "" if r["elapsed"] is None else round(r["elapsed"]),
                "" if r["node_hours"] is None else f"{r['node_hours']:.4f}",
                *[json.dumps(m[k]) if isinstance(m.get(k), list) else m.get(k, "") for k in metrics],
                *["" if r.get(c) is None else r[c] for c in own]])
  return buf.getvalue()


def write_if_changed(path: Path, text: str) -> bool:
  """Rewrite a file only if its content changes (temporary file, atomic rename): plot_hub marks plots outdated by
  size and mtime."""
  try:
    if path.read_text() == text:
      return False
  except OSError:
    pass
  path.parent.mkdir(parents=True, exist_ok=True)
  tmp = path.with_name(f".{path.name}.tmp")
  tmp.write_text(text)
  tmp.replace(path)
  return True


SIGNALS = {4: "illegal instruction", 6: "aborted", 7: "bus error", 8: "floating-point exception", 9: "killed",
           11: "segmentation fault", 13: "broken pipe", 15: "terminated"}
# a line of a failed run's output that says why (the first that matches, in this order: shipyard's own, an
# exception's what(), an error line of the program; srun's and the backtrace's lines only if nothing else)
WHY_RES = [re.compile(r"^\[shipyard\] (.+)$"), re.compile(r"\bwhat\(\):\s*(.+)$"),
           re.compile(r"(?i)^(?!srun: |slurmstepd: |shipyard: output |\[[\w.-]+:\d+\] )(.*\b(error|fatal|exception|not found|no such file|"
                      r"cannot|could not|failed|out of memory|segmentation fault|undefined symbol)\b.*)$"),
           re.compile(r"^(?:srun|slurmstepd): (?:error: )?(.+)$")]


def log_order(name: str):
  """The likeliest logs first: *.err, then *.log and *.out, then the others."""
  return (not name.endswith((".err", ".log", ".out")), not name.endswith(".err"), name)


def log_files(local: Path, limit=50, counts: dict | None = None) -> list[Path]:
  """The text files a run wrote itself (not stdout, stderr, shipyard's), as collected into its local directory, the
  first limit. counts: {over, other} counted into it: the text files past the limit, the others (not text, empty,
  50 MB or more)."""
  out = []
  for f in sorted((f for f in local.rglob("*") if f.is_file() and f.name not in RESERVED_FILES),
                  key=lambda f: log_order(str(f.relative_to(local)))):
    if len(out) >= limit and counts is None:
      break
    try:
      with f.open("rb") as fh:
        binary = b"\0" in fh.read(4096)
      if not 0 < f.stat().st_size < 50_000_000 or binary:
        if counts is not None:
          counts["other"] = counts.get("other", 0) + 1
        continue
    except OSError:
      continue
    if len(out) >= limit:
      counts["over"] = counts.get("over", 0) + 1
      continue
    out.append(f)
  return out


def log_reason(local: Path, exit_code) -> str:
  """Why a run failed, from what it left (the end of its stderr, then of its stdout …) and its exit code: e.g. "aborted
  (exit 134): what(): no CUDA-capable device is detected" (failure_reason: where no failed step says it)."""
  code = str(exit_code or "").split(":")[0]
  how = ""
  if code.isdigit():
    n = int(code)
    how = (f"{SIGNALS.get(n - 128, f'signal {n - 128}')} (exit {n})" if 128 < n <= 192 else "command not found (exit 127)" if n == 127
           else "not executable (exit 126)" if n == 126 else f"exit {n}")
  line = ""
  for f in [local / "stderr", local / "stdout", *log_files(local)[:20]]:  # (then the files it wrote itself, *.err first)
    try:
      data = read_end(f, 200000)[0]
    except OSError:
      continue
    lines = [ln.strip() for ln in re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", data.decode("utf-8", "replace")).splitlines() if ln.strip()]
    for rx in WHY_RES:
      i, hit = next(((i, m.group(1).strip()) for i, ln in enumerate(lines) for m in [rx.search(ln)] if m), (None, None))
      if hit:
        if hit.endswith(":") and i + 1 < len(lines):  # (Error in …: and the message on the next line)
          hit += " " + lines[i + 1]
        line = hit + ("" if f.name in STD_FILES else f" (in {f.relative_to(local)})")
        break
    if line:
      break
  if len(line) > 300:
    line = line[:300] + "…"
  if line and code in ("126", "127"):  # (127: also a program whose libraries do not load; the line says which)
    how = f"exit {code}"
  return f"{how}: {line}" if how and line else how or line
