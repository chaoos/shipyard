"""The form of a study of data points (../../docs/plan/40-data-points.md §5, Settings): its step scripts ([[step]]: name,
time, code, the script (its text, or a file of the study's directory), tasks, its outputs [[step.output]], versions for
other machines [[step.machines]]), setup, and the tab Job: job_time, tasks per data point, the study's sbatch options and
what some machines have instead ([[machine]]: setup, sbatch, job_time, tasks; each one given replaces the study's)."""

from __future__ import annotations
import re

from ..common import FieldError
from .exprs import check_calc
from .keys import ANY_PH, NAME_RE
from .values import time_hours

SHIPYARDS = ("--time", "-t", "--array", "-a", "--job-name", "-J", "--output", "-o", "--error", "-e", "--dependency", "-d")


def _lines(x) -> str:
  return "\n".join(str(o) for o in x) if isinstance(x, list) else str(x or "")


def steps_form(data: dict, read) -> dict:
  """The form's part of a study of data points (read: a file of the study's directory, its text; "" if none)."""
  keep = data.get("keep")  # (None: every file in results/)
  out_row = lambda o: {"name": str(o.get("name") or o.get("path", "")), "path": str(o.get("path", "")), "about": str(o.get("about", "")),  # noqa: E731
                       "when": str(o.get("when", "") or ""), "keep": keep is None or str(o.get("name") or o.get("path", "")) in keep}
  text = lambda x: read(x["file"]) if x.get("file") else str(x.get("script") or "")  # noqa: E731
  steps = [{"name": str(s.get("name", "")), "time": str(s.get("time", "")), "warm_time": str(s.get("warm_time") or ""), "code": str(s.get("code") or ""), "tasks": str(s.get("tasks") or ""),
            "when": str(s.get("when") or ""), "file": str(s.get("file") or ""), "script": text(s),
            "outputs": [out_row(o) for o in s.get("output") or [] if isinstance(o, dict)],
            "machines": [{"machines": [str(t) for t in m.get("machines") or []], "file": str(m.get("file") or ""), "script": text(m),
                          "tasks": str(m.get("tasks") or "")} for m in s.get("machines") or [] if isinstance(m, dict)]}
           for s in data.get("step") or [] if isinstance(s, dict)]
  machines = [{"machines": [str(t) for t in m.get("machines") or []], "setup": str(m.get("setup") or ""), "sbatch": _lines(m.get("sbatch")),
               "job_time": str(m.get("job_time") or ""), "core_dumps": str(m.get("core_dumps") or ""),
               "tasks": str(m.get("tasks") or ""), **({"profile": m["profile"]} if m.get("profile") else {})}
              for m in data.get("machine") or [] if isinstance(m, dict)]
  return {"points": True, "steps": steps, "setup": str(data.get("setup") or ""), "job_time": str(data.get("job_time") or ""),
          "core_dumps": str(data.get("core_dumps") or "off"), "sbatch": _lines(data.get("sbatch")), "machine_rows": machines}


def _cores(v, path, what) -> str:
  if v not in ("off", "all"):
    raise FieldError(f"{what}: off or all", path, "job")
  return v


def sbatch_from(text, path, what) -> list[str]:
  """The sbatch options of a field (one per line), checked as the study reads them."""
  out = []
  for x in (y.strip() for y in str(text or "").replace("\r\n", "\n").split("\n")):
    if not x or x.startswith("#") and not x.startswith("#SBATCH"):
      continue
    x = re.sub(r"^#SBATCH\s+", "", x)
    if not x.startswith("-"):
      raise FieldError(f"{what}: {x!r}: an option, e.g. --partition=gpu (one per line)", path, "job")
    key = re.split(r"[=\s]", x, 1)[0]
    if key in SHIPYARDS:
      raise FieldError(f"{what}: {key} is shipyard's (a job's time: the sum of its steps', at most the longest job)", path, "job")
    out.append(x)
  return out


def _time(v, path, tab, what, zero=False) -> str:
  try:
    h = time_hours(v)
    ok = h is not None and bool(h or zero)  # (zero: 00:00:00 too, a step without a limit of its own)
  except (ValueError, TypeError):
    ok = False
  if not ok:
    raise FieldError(f"{what}: minutes, MM:SS, HH:MM:SS or D-HH:MM:SS (e.g. 00:10:00{'; or untick limit: none of its own' if zero else ''})", path, tab)
  return str(v).strip()


def _tasks(v, path, tab, what):
  try:
    check_calc(ANY_PH.sub("1", v), what)
  except ValueError as e:
    raise FieldError(str(e), path, tab) from None
  return int(v) if v.isdigit() else v


def steps_from_form(f: dict, codes: list[str], files: dict) -> tuple[dict, list[str], list[str]]:
  """(the study.toml part of the form of a study of data points, the names of its steps' outputs, those of them kept in
  results/); a step's file (file = …) written into files."""
  t = lambda k, src: str(src.get(k) or "").strip()  # noqa: E731
  text = lambda x: str(x.get("script") or "").replace("\r\n", "\n")  # noqa: E731
  data = {}
  setup = str(f.get("setup") or "").replace("\r\n", "\n")
  if setup.strip():
    data["setup"] = setup  # (as typed: the same text, the same study.toml)
  if t("job_time", f):
    data["job_time"] = _time(t("job_time", f), ["job_time"], "job", "longest job")
  if t("core_dumps", f) not in ("", "off"):
    data["core_dumps"] = _cores(t("core_dumps", f), ["core_dumps"], "core dumps")
  sb = sbatch_from(f.get("sbatch"), ["sbatch"], "sbatch options")
  if sb:
    data["sbatch"] = sb
  steps, names, kept = [], [], []
  for i, s in enumerate(f.get("steps") or []):
    if not isinstance(s, dict):
      continue
    name = t("name", s)
    if not name and not text(s).strip():
      continue
    w = f"step {name or i + 1}"
    if not name or not NAME_RE.fullmatch(name):
      raise FieldError(f"{w}: a name (letters, digits, _, - and .): {{step}} of its data points, a value of the results",
                       ["steps", i, "name"], "steps")
    if any(x["name"] == name for x in steps):
      raise FieldError(f"step {name} twice", ["steps", i, "name"], "steps")
    if not t("time", s):
      raise FieldError(f"{w}: its time, the limit of one of its data points (e.g. 00:10:00)", ["steps", i, "time"], "steps")
    st = {"name": name, "time": _time(t("time", s), ["steps", i, "time"], "steps", f"{w}: time", zero=True)}
    if t("warm_time", s):  # (its warm-ups' own; none: as its repeats)
      st["warm_time"] = _time(t("warm_time", s), ["steps", i, "warm_time"], "steps", f"{w}: time of its warm-ups", zero=True)
    if t("code", s):
      if t("code", s) not in codes:
        raise FieldError(f"{w}: code {t('code', s)} is not one of the study's ({', '.join(codes)})", ["steps", i, "code"], "steps")
      st["code"] = t("code", s)
    if not text(s).strip():
      raise FieldError(f"{w}: its script: the line that launches its program ({{launcher}} {{build}}/bin/app …)", ["steps", i, "script"], "steps")
    if t("file", s):
      st["file"] = t("file", s)
      if st["file"].startswith(("/", "~")) or ".." in st["file"].split("/"):
        raise FieldError(f"{w}: file: a file in the study's directory (e.g. steps/{name}.sh)", ["steps", i, "file"], "steps")
      files[st["file"]] = text(s).rstrip("\n") + "\n"
    else:
      st["script"] = text(s)
    if t("tasks", s):
      st["tasks"] = _tasks(t("tasks", s), ["steps", i, "tasks"], "steps", f"{w}: tasks")
    if t("when", s):
      if "\n" in t("when", s):
        raise FieldError(f"{w}: only if: one line (e.g. L % 4 == 0)", ["steps", i, "when"], "steps")
      st["when"] = t("when", s)
    outs = []
    for k, o in enumerate(s.get("outputs") or []):
      if not isinstance(o, dict) or not t("path", o) and not t("name", o):
        continue
      if not t("path", o):
        raise FieldError(f"{w}: output {t('name', o)}: its path in the attempt's directory", ["steps", i, "outputs", k, "path"], "steps")
      n = t("name", o) or t("path", o)
      outs.append({"name": n, "path": t("path", o)} | ({"about": t("about", o)} if t("about", o) else {}) | ({"when": t("when", o)} if t("when", o) else {}))
      names.append(n)
      if o.get("keep", True) is not False:
        kept.append(n)
    if outs:
      st["output"] = outs
    vs, seen = [], set()
    for k, m in enumerate(s.get("machines") or []):
      if not isinstance(m, dict):
        continue
      ms = [str(x) for x in m.get("machines") or [] if str(x).strip()]
      if not ms and not text(m).strip():
        continue
      at = ["steps", i, "machines", k]
      if not ms:
        raise FieldError(f"{w}: a version for other machines: which machines", at + ["machines"], "steps")
      twice = sorted(set(ms) & seen)
      if twice:
        raise FieldError(f"{w}: {', '.join(twice)} in two of its versions", at + ["machines"], "steps")
      seen |= set(ms)
      if not text(m).strip():
        raise FieldError(f"{w} for {', '.join(ms)}: its script", at + ["script"], "steps")
      v = {"machines": ms}
      if t("file", m):
        v["file"] = t("file", m)
        files[v["file"]] = text(m).rstrip("\n") + "\n"
      else:
        v["script"] = text(m)
      if t("tasks", m):
        v["tasks"] = _tasks(t("tasks", m), at + ["tasks"], "steps", f"{w} for {', '.join(ms)}: tasks")
      vs.append(v)
    if vs:
      st["machines"] = vs
    steps.append(st)
  if not steps:
    raise FieldError("the step scripts: one at least (+ Step), each a program's data points", ["steps"], "steps")
  data["step"] = steps
  rows, seen = [], set()
  for k, m in enumerate(f.get("machine_rows") or []):
    if not isinstance(m, dict):
      continue
    ms = [str(x) for x in m.get("machines") or [] if str(x).strip()]
    given = [x for x in ("setup", "sbatch", "job_time", "core_dumps", "tasks") if t(x, m)]
    if not ms and not given:
      continue
    at = ["machine_rows", k]
    if not ms:
      raise FieldError("what some machines have instead: which machines", at + ["machines"], "job")
    twice = sorted(set(ms) & seen)
    if twice:
      raise FieldError(f"{', '.join(twice)} in two of what some machines have instead", at + ["machines"], "job")
    seen |= set(ms)
    w = f"for {', '.join(ms)}"
    r = {"machines": ms}
    if t("setup", m):
      r["setup"] = str(m["setup"]).replace("\r\n", "\n")
    if t("sbatch", m):
      r["sbatch"] = sbatch_from(m["sbatch"], at + ["sbatch"], f"{w}: sbatch options")
    if t("job_time", m):
      r["job_time"] = _time(t("job_time", m), at + ["job_time"], "job", f"{w}: longest job")
    if t("core_dumps", m):
      r["core_dumps"] = _cores(t("core_dumps", m), at + ["core_dumps"], f"{w}: core dumps")
    if t("tasks", m):
      r["tasks"] = _tasks(t("tasks", m), at + ["tasks"], "job", f"{w}: tasks")
    if isinstance(m.get("profile"), dict) and m["profile"]:  # (not in the form: kept as it was)
      r["profile"] = m["profile"]
    rows.append(r)
  if rows:
    data["machine"] = rows
  return data, names, kept
