"""Outputs and extracted values: file patterns, run file listings, regex/csv/json extraction, CSV where filters."""

from __future__ import annotations
import ast
import contextlib
import contextvars
import csv
import fnmatch
import functools
import os
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from ..params import value_text
from .keys import BIG_FILE, OUTPUT_KEYS, STD_FILES, EXTRACT_KEYS, EXTRACT_FILES, EXTRACT_HOW, ANY_PH, RESERVED_FILES
from .values import parts_of, unit_factor, set_columns, col_of, split_names, units_text, alias_size
from .exprs import DERIVE_FUNCS, calc_names, expr_value
from .by import BY_MOST, by_names, by_order, by_text, by_value, check_by

if TYPE_CHECKING:
  from .model import Study


def check_extract(rows, where: str, outputs=()) -> list[dict]:
  """[[extract]]: the values taken from each run's files: name, file (a pattern; stdout; outputs: the names of the output
  files), how (regex: its ( ) is the value; csv: a column; json: a key), type, match (first, last, all)."""
  if not isinstance(rows, list):
    raise ValueError(f"{where}: [[extract]] tables (name, file, how, regex/column/key, type)")
  for e in rows:
    bad = set(e) - EXTRACT_KEYS
    how = e.get("how", "regex")
    if bad or not e.get("name"):
      raise ValueError(f"{where}: each value taken needs a name (and file, how, regex/column/key, type, match): {e}")
    if how not in EXTRACT_HOW:
      raise ValueError(f"{where}: {e['name']}: how = regex, csv (a column), json (a key) or file (the whole file)")
    if how == "file":
      pass
    elif how == "regex":
      if not e.get("regex"):
        raise ValueError(f"{where}: {e['name']}: the pattern (a regular expression; its ( ) is the value)")
      try:
        rx = re.compile(e["regex"], re.M)
      except re.error as x:
        raise ValueError(f"{where}: {e['name']}: the pattern: {x}") from None
      g = e.get("group")
      if g is not None and not (isinstance(g, int) and not isinstance(g, bool) and 0 <= g <= rx.groups
                                or isinstance(g, str) and g in rx.groupindex):
        raise ValueError(f"{where}: {e['name']}: group = which ( ) of the pattern is the value: 1 to {rx.groups} "
                         f"(0: the whole match){', or its name: ' + ', '.join(rx.groupindex) if rx.groupindex else ''}")
    elif not str(e.get("column" if how == "csv" else "key", "")).strip():
      raise ValueError(f"{where}: {e['name']}: " + ("the column (its name in the header, or its number from 0)"
                                                         if how == "csv" else "the key (e.g. timings.solve; list items by number)"))
    if "where" in e:
      w = e["where"]
      if how != "csv":
        raise ValueError(f"{where}: {e['name']}: where = the rows of a CSV column (how = \"csv\") only")
      if not (isinstance(w, str) or isinstance(w, list) and all(isinstance(x, str) for x in w)):
        raise ValueError(f"{where}: {e['name']}: where = a condition (e.g. 'solver == \"cg\" and N >= 16'), or a list of them")
      csv_where(w, None, f"{where}: {e['name']}: where")
    check_by(e, where)
    if str(e.get("file") or "").strip() and e["file"] not in outputs:
      check_path(e["file"], f"{where}: {e['name']}: the file")
    if e.get("type", "float") not in ("float", "int", "str"):
      raise ValueError(f"{where}: {e['name']}: type = float, int or str")
    for k in ("unit", "show"):
      if k in e and (not isinstance(e[k], str) or "\n" in e[k]):
        raise ValueError(f"{where}: {e['name']}: {k} = a text (e.g. \"s\", \"GB/s\")")
    fs = e.get("files", "all")
    if fs not in EXTRACT_FILES and not (isinstance(fs, int) and not isinstance(fs, bool) and fs >= 0):
      raise ValueError(f"{where}: {e['name']}: files = {', '.join(EXTRACT_FILES)} or a number n (the n-th, from 0; "
                       "a pattern that matches several files: which)")
    m = e.get("match", "last")
    if m not in ("first", "last", "all") and not (isinstance(m, int) and not isinstance(m, bool) and m >= 0):
      raise ValueError(f"{where}: {e['name']}: match = first, last (default), all, or a number n (the n-th, from 0)")
  for e in rows:  # (the number read, in unit, converted into show)
    if e.get("type", "float") != "str" and unit_factor(e.get("unit"), e.get("show")) is None:
      raise ValueError(f"{where}: {e['name']}{' (of ' + e['code'] + ')' if e.get('code') else ''}: its unit {str(e['unit']).strip()} cannot be "
                       f"converted into {str(e['show']).strip()} (in the results): not the same kind (s, ms, µs, min, h; GB/s, MiB/s; "
                       "GFlop/s …), or one not known")
  return rows


def check_path(path: str, where: str) -> str:
  """A path in a run's directory (a pattern), not an absolute one."""
  p = str(path or "").strip().removeprefix("./")
  if not p or p.startswith(("/", "~", "$")) or ".." in Path(p).parts:
    raise ValueError(f"{where}: {p!r}: a path in the run's directory (where its job script runs: e.g. out/timings.json), "
                     f"not an absolute one. A file written elsewhere: make it an output file ([[output]], tab Output), its path as "
                     f"it is there ($SCRATCH/out.json): shipyard copies it into the run's directory")
  return p


VAR_RE = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})")  # ($SCRATCH, ${SCRATCH}: the shell's)


def is_elsewhere(path: str) -> bool:
  """Whether an output file's path is one outside the run's directory: /…, ~/…, $VAR/…."""
  return str(path or "").strip().startswith(("/", "~", "$"))


def run_path(path: str, where: str) -> str:
  """The path (a pattern) an output file has in a run's directory: its own; of one written elsewhere the file's name,
  in its point's directory (shipyard copies it there when the job script ends, outputs.py): *, what a shell variable
  and {repeat} are in it. ValueError: not a path an output file can have."""
  if not is_elsewhere(path):
    return check_path(path, where)
  p = str(path).strip()
  left = VAR_RE.sub("", p)
  if "$" in left or "`" in left or not p.isprintable():
    raise ValueError(f"{where}: {p!r}: a shell variable in it as $NAME or ${{NAME}}, nothing else of the shell's")
  if p.startswith("~") and not p.startswith("~/"):
    raise ValueError(f"{where}: {p!r}: ~/ is your home directory there; another's: its full path")
  if any("point_dir" in names_in(m[0]) for m in ANY_PH.finditer(p)):
    raise ValueError(f"{where}: {p!r}: {{point_dir}} is in the run's directory: it begins the path ({{point_dir}}/out.json)")
  name = p.rsplit("/", 1)[-1] if "/" in p else ""
  if name in ("", ".", "..") or not ANY_PH.sub("", VAR_RE.sub("", name)).strip("*?") and VAR_RE.search(name):
    raise ValueError(f"{where}: {p!r}: the path of a file: its name at the end ($SCRATCH/out.json), not only a variable")
  if name in RESERVED_FILES:
    raise ValueError(f"{where}: {p!r}: {name} is the name of a file of shipyard's in the run's directory")
  return "{point_dir}/" + ANY_PH.sub(lambda m: "*" if "repeat" in names_in(m[0]) else m[0], VAR_RE.sub("*", name))


def names_in(ph: str) -> set[str]:
  """The names in one placeholder, arithmetic too."""
  return set(re.findall(r"[A-Za-z_]\w*", ph))


def shell_path(path: str, values: dict) -> str:
  """The path of an output file written elsewhere as a run has it, to write between double quotes in bash: its
  placeholders filled in, its shell variables left to the shell (not set: an error there). A wildcard stays one."""
  def text(x):
    return re.sub(r'([\\"`$])', r"\\\1", file_pattern(x, values))
  p = re.sub(r"^~(?=/)", "$HOME", str(path).strip())
  name = p.rsplit("/", 1)[-1]
  if "/" in text(name):
    raise ValueError(f"output file {path}: its name has a / in it as {text(name)}: in the run's directory it is one file, by its name")
  out, at = "", 0
  for m in VAR_RE.finditer(p):
    out += text(p[at:m.start()]) + f"${{{m[1] or m[2]}:?not set, in the path of an output file}}"
    at = m.end()
  return out + text(p[at:])


def same_name(a: str, b: str) -> bool:
  """Whether the files of two paths (patterns, placeholders in them) may have the same name."""
  a, b = (ANY_PH.sub("*", x.removeprefix("{point_dir}/")) for x in (a, b))
  return a == b or fnmatch.fnmatchcase(a, b) or fnmatch.fnmatchcase(b, a)


def check_outputs(rows, where: str, files=()) -> list[dict]:
  """[[output]]: the files a run writes: name (what Data from each run calls it; default: its path), path (in the
  run's directory: a pattern, with the run's values; or elsewhere: $SCRATCH/out_{N}.json), about, when (copied back only
  of the points where it holds: when.py). They are copied back. [{name, path (in the run's directory: run_path), about,
  there (its path, one elsewhere), when}]. files: the names of the run's input files."""
  if not isinstance(rows, list):
    raise ValueError(f"{where}: [[output]] tables (name, path, about)")
  out, names = [], set()
  for o in rows:
    if not isinstance(o, dict) or set(o) - OUTPUT_KEYS or not str(o.get("path") or "").strip():
      raise ValueError(f"{where}: each output file needs a path (and name, about): {o}")
    path, there = run_path(o["path"], f"{where}: output file"), str(o["path"]).strip() if is_elsewhere(o["path"]) else None
    name = str(o.get("name") or "").strip() or there or path
    if name in STD_FILES or name in names:
      raise ValueError(f"{where}: output file {name!r}: " + ("stdout and stderr are always there" if name in STD_FILES else "the name twice"))
    names.add(name)
    if not isinstance(o.get("when", ""), str) or "\n" in o.get("when", ""):
      raise ValueError(f"{where}: output file {name!r}: when = a condition, one line (e.g. \"code == kronos and nodes > 10\")")
    when = o.get("when", "").strip()
    out.append({"name": name, "path": path, "about": str(o.get("about") or "").strip(), **({"there": there} if there else {}), **({"when": when} if when else {})})
  for i, o in enumerate(out):  # (copied into the run's directory by its name: no other file there)
    if "there" not in o:
      continue
    has = lambda p: p.removeprefix("{point_dir}/") == o["path"].removeprefix("{point_dir}/")  # noqa: E731, B023
    other = next((x.get("there") or x["path"] for j, x in enumerate(out) if j != i and (
      same_name(x["path"], o["path"]) if "there" in x else has(x["path"]))), None) or next((f"the input file {f}" for f in files if has(f)), None)
    if other:
      raise ValueError(f"{where}: output file {o['there']}: it is copied into the run's directory by its name, as {other} "
                       "may be there: give them names of their own")
  return out


def file_pattern(pat: str, values: dict, point_dir: str | None = "") -> str:
  """The file a value is taken from, for a run: its placeholders ({N}, {N[0]}, {prod(N)}: the run's values) filled in,
  as a pattern (one the run has not: any name, *). {point_dir}: the point's directory in the run's (point_dir: its
  name; "": a run of one point, the run's own; None: any point's, *)."""
  esc = lambda t: re.sub(r"([*?\[])", r"[\1]", t)  # noqa: E731
  pd = "*" if point_dir is None else esc(point_dir)
  pat = re.sub(r"(?<![{$])\{point_dir\}(?!\})/*", lambda m: (pd + "/" if pd else "") if m[0].endswith("/") else pd or "*", pat)

  def one(m):
    if m[1] is not None or m[3] is not None:  # ({{name}}: as it is)
      return "{" + (m[1] if m[1] is not None else m[3]) + "}"
    if m[2] is not None:
      try:
        v = expr_value(m[2], values, "", True)
      except ValueError:
        v = None
      return "*" if v is None else esc(v)
    name, idx = m[4], m[5]
    if name not in values:
      return "*"
    if idx is None:
      return esc(value_text(values[name]))
    ps, i = parts_of(values[name]), int(idx)
    return esc(ps[i]) if i < len(ps) else "*"
  return ANY_PH.sub(one, pat)


def check_columns(extract: list, derive: list, codes: list, where: str):
  """The columns of the values taken and the derived columns: a name once, or once of each code (code = …; one
  without a code is of every code: then it is the only one of its name); those of a name showing the same unit in the
  results (show_unit) one column, each code's rows by its own definition, else one of each unit (column_keys). A
  derived column uses a name in one unit only (of its code: that code's), not values of several units at once. Each
  its column: _col (set_columns)."""
  seen = []
  both = lambda x, y, k: (x.get(k) or None) is None or (y.get(k) or None) in (None, x[k])  # noqa: E731  (of the same runs: code, step)
  for kind, x in [("value taken", e) for e in extract] + [("derived column", d) for d in derive]:
    c = x.get("code") or None
    if c is not None and codes and c not in codes:
      raise ValueError(f"{where}: {kind} {x['name']}: code = {c!r} is not a code of the study ({', '.join(codes)})")
    clash = next(((k, y) for k, y in seen if y["name"] == x["name"] and both(x, y, "code") and both(x, y, "step")), None)
    if clash:
      k, y = clash
      of = lambda z: (f" of {z['code']}" if z.get("code") else " of every code") + (f" (step {z['step']})" if z.get("step") else "")  # noqa: E731
      raise ValueError(f"{where}: {x['name']}: a column twice ({k}{of(y)}, {kind}{of(x)}): a name is one column of values taken and "
                       f"derived columns each of another code (code = …) or step script (step = …), or one of every code alone")
    seen.append((kind, x))
  cols = [*extract, *derive]
  for d in derive:
    c = d.get("code") or None
    for n in dict.fromkeys(calc_names(d["expr"])):
      mine = [x for x in cols if x["name"] == n and x is not d and both(d, x, "code") and both(d, x, "step")]
      us = split_names(mine).get(n)
      if us:
        raise ValueError(f"{where}: derived column {d['name']}{' (of ' + c + ')' if c else ''}: {n} is in {len(us)} units in the results "
                         f"({units_text(us)}): it would work with numbers of different units. Give {n} one unit in the results "
                         "(show), or make this column of one code")
  set_columns(cols)


@functools.lru_cache(8192)
def glob_re(pat: str) -> re.Pattern:
  """A path pattern as bash (globstar) matches it: * and ? within a directory (not a name's leading .), **/ any
  directories, [..] a character; e.g. bench_out/*.csv, **/*.log, * (the files in the run's directory)."""
  out, i, start = [], 0, True  # (start: at the start of a name)
  while i < len(pat):
    c = pat[i]
    if pat.startswith("**/", i):
      out.append(r"(?:[^/.][^/]*/)*")
      i += 3
      continue
    if c == "*":
      out.append(("(?!\\.)" if start else "") + "[^/]*")
    elif c == "?":
      out.append(("(?!\\.)" if start else "") + "[^/]")
    elif c == "[" and "]" in pat[i + 2:]:
      j = pat.index("]", i + 2)
      body = pat[i + 1:j]
      out.append("[" + ("^" + body[1:] if body.startswith("!") else body).replace("\\", "\\\\") + "]")
      i = j + 1
      start = False
      continue
    else:
      out.append(re.escape(c))
    start = c == "/"
    i += 1
  return re.compile("".join(out))


def path_matches(rx: re.Pattern, rel: str, pat: str) -> bool:
  """Whether a file (its path in the run's directory) is one a pattern copies back: it matches, or a directory it is
  in does (bench_out: all of it; *: every file); not shipyard's own (job.sh, shipyard.*, stdout: unless named)."""
  if rel in RESERVED_FILES and rel != pat:
    return False
  parts = rel.split("/")
  return any(rx.fullmatch("/".join(parts[:i])) for i in range(1, len(parts) + 1))


_LISTINGS: contextvars.ContextVar = contextvars.ContextVar("run_listings", default=None)


@contextlib.contextmanager
def listing_cache():
  """Within it run_files lists a run's directory once, not again for every pattern (a run of 93 points, 8 values
  taken from its files: 775 walks of its 221 files when its results are written anew)."""
  token = _LISTINGS.set({}) if _LISTINGS.get() is None else None
  try:
    yield
  finally:
    if token is not None:
      _LISTINGS.reset(token)


def run_listing(run_dir: Path) -> list[tuple[Path, str]]:
  """[(file, its path in the run's directory)] of a run's directory, in order of their names (a directory's parts:
  as sorted Paths); once within listing_cache."""
  return listed(run_dir)[0]


def listed(run_dir: Path) -> tuple[list, dict]:
  """(run_listing, {a file's path, or a directory's: what is listed of it or in it, in the same order})."""
  cache, key = _LISTINGS.get(), str(run_dir)
  if cache is not None and key in cache:
    return cache[key]
  out, at = [], {}
  for d, _, names in os.walk(key):
    rel = os.path.relpath(d, key)
    for n in names:
      f = os.path.join(d, n)
      if os.path.isfile(f):
        out.append((Path(f), n if rel == "." else f"{rel.replace(os.sep, '/')}/{n}"))
  out.sort(key=lambda x: x[1].split("/"))
  for x in out:
    p = x[1]
    while p:
      at.setdefault(p, []).append(x)
      p = p.rpartition("/")[0]
  if cache is not None:
    cache[key] = out, at
  return out, at


def dirs_stamp(run_dir: Path, known: tuple | None = None) -> tuple | None:
  """When each directory in a run's directory (itself too) last changed, by name; None: it is not there. A file added,
  removed or renamed in one changes it (one written again does not). known: what it was before, returned while it is
  still so: only the directories it has are looked at (one more changes the one it is in)."""
  def look(d):  # (the change time too: a copy back may set the other to the original's)
    st = os.stat(d)
    return d, st.st_mtime_ns, st.st_ctime_ns
  top = str(run_dir)
  with contextlib.suppress(OSError):
    if known and known[0][0] == top and all(look(x[0]) == x for x in known):
      return known
  out, todo = [], [top]
  while todo:
    d = todo.pop()
    try:
      out.append(look(d))  # (before what is in it: what comes meanwhile is seen next time)
      with os.scandir(d) as there:
        todo += [x.path for x in there if x.is_dir(follow_symlinks=False)]
    except OSError:
      continue
  return tuple(sorted(out)) or None


def run_files(run_dir: Path, pat: str) -> list[Path]:
  """The files of a run's directory a pattern (of an output file, filled in) matches, by name: as the run's
  directory has them (bash's globstar: what is copied back), with the files of a directory it matches (path_matches;
  one without * ? [ is looked up, of one with them only the files in the directory it begins with are looked at)."""
  files, at = listed(run_dir)
  wild = re.search(r"[*?\[]", pat)
  if not wild:
    return [f for f, rel in at.get(pat, ()) if rel == pat or rel not in RESERVED_FILES]
  rx, first = glob_re(pat), pat[:wild.start()].rpartition("/")[0]
  return [f for f, rel in (at.get(first, ()) if first else files) if path_matches(rx, rel, pat)]


def pick_files(files: list[Path], how) -> list[Path]:
  """Of the files a pattern matched, those a value is read from: all (in order of their names), the first, the
  last (by name), the n-th (a number, from 0; none if there are fewer), the newest (last changed)."""
  if isinstance(how, int) and not isinstance(how, bool) or str(how).isdigit():
    return files[int(how):int(how) + 1]
  if how == "first":
    return files[:1]
  if how == "last":
    return files[-1:]
  if how == "newest":
    return [max(files, key=lambda f: (f.stat().st_mtime, str(f)))] if files else []
  return files


def big_binary(f: Path) -> bool:
  """Whether a file is not text and over BIG_FILE: one no value is in, and too much to hold in memory."""
  if f.stat().st_size <= BIG_FILE:
    return False
  with open(f, "rb") as fh:
    return b"\0" in fh.read(4096)


def extract_metrics(study: Study, run_dir: Path, values: dict, point_dir: str | None = "", off=()) -> tuple[dict, list[str]]:
  """({metric: value}, problems) from the collected files of a run: each [[extract]] (a regex's first group, a CSV
  column, a JSON key: the last value found, or the first, or all), then hooks.extract(run_dir, point). A CSV value with a
  result for each (by): {by: [names], rows: [[[their values], value], …]} (by.by_rows). off: the output
  files not expected there (their condition: names and paths): their values none, and no problem."""
  out, problems = {}, []
  outputs = getattr(study, "output_paths", {})
  stale = getattr(study, "extract_stale", {})
  for i, e in enumerate(study.extract):
    if e.get("code") and values.get("code", e["code"]) != e["code"]:  # (of another code's runs)
      continue
    if e.get("step") and values.get("step", e["step"]) != e["step"]:  # (of another step script's data points)
      continue
    if i in stale:
      problems.append(f"{e['name']}: {stale[i]}")
      continue
    f = e.get("file") or "stdout"
    if off and (f in off or outputs.get(f, f) in off):
      continue
    pat, how = file_pattern(outputs.get(f, f), values, point_dir), e.get("how", "regex")
    found_files = run_files(run_dir, pat)
    files = pick_files(found_files, e.get("files", "all"))
    if not files:
      problems.append(f"{e['name']}: " + (f"{pat} matches {len(found_files)} file{'s' if len(found_files) != 1 else ''}, so there is "
                                          f"no number {e.get('files')} (from 0)" if found_files else f"no file {pat}"))
      continue
    if how == "file":  # (kept whole, each file it matches: its path in the run's directory; several: a list)
      rels = [str(x.relative_to(run_dir)) for x in files]
      out[col_of(e)] = rels[0] if len(rels) == 1 else rels
      continue
    found, why, keys = [], None, [] if by_names(e) else None  # (keys: with by, what each value found is of)
    for f in files:
      rel = f.relative_to(run_dir).as_posix()
      try:
        if rel != pat and big_binary(f):  # (a wildcard that matches a profile's database too: not read for it)
          why = why or f"{rel}: not text, over {BIG_FILE // 10**6} MB: not read"
          continue
        text = f.read_text(errors="replace")
      except OSError as x:
        why = str(x)
        continue
      try:
        found += extract_from(e, how, text, values, keys)
      except ValueError as x:
        why = f"{rel}: {x}"
    if not found:
      problems.append(f"{e['name']}: " + (why or {"regex": f"no match in {pat}", "csv": f"no rows in {pat}" + (f" where {where_text(e.get('where'))}" if where_text(e.get("where")) else ""),
                                                  "json": f"no {e.get('key')} in {pat}"}[how]))
      continue
    try:
      if keys is None:
        out[col_of(e)] = value_taken(e, found)
      else:
        got, more = values_by(e, found, keys)
        problems += more
        if got:
          out[col_of(e)] = {"by": by_names(e), "rows": got}
    except ValueError as x:
      problems.append(f"{e['name']}: {x}")
  try:
    more = study.hook("extract", run_dir, dict(values))
    if more:
      out.update(more)
  except ValueError as e:
    problems.append(str(e))
  return out, problems


def value_taken(e: dict, found: list):
  """The value of those found (as text, or what JSON has): of its type, in its unit; the last, the first, the n-th, or all."""
  conv = {"float": float, "int": int, "str": str}[e.get("type", "float")]
  try:
    vals = [conv(x) for x in found]
  except ValueError:
    raise ValueError(f"{found[-1]!r} is not a {e.get('type', 'float')}") from None
  k = unit_factor(e.get("unit"), e.get("show")) if conv is not str else 1.0
  if k not in (1.0, None):  # (e.g. µs, shown in s: × 1e-06)
    vals = [float(f"{v * k:.12g}") for v in vals]
  m = e.get("match", "last")
  if isinstance(m, int):  # (the n-th, from 0)
    if m >= len(vals):
      raise ValueError(f"found {len(vals)} time{'s' if len(vals) != 1 else ''}, so there is no number {m} (from 0)")
    return vals[m]
  return {"first": vals[0], "last": vals[-1], "all": vals}[m]


def values_by(e: dict, found: list, keys: list) -> tuple[list, list[str]]:
  """([[the values of by's columns, the value of theirs]], in their order, problems) of the values found, each with what it
  is of (keys)."""
  each, out, problems = {}, [], []
  for x, k in zip(found, keys):
    each.setdefault(k, []).append(x)
  if len(each) > BY_MOST:
    raise ValueError(f"a result for each {', '.join(by_names(e))}: {len(each)} of them in one run, more than {BY_MOST}")
  for k in sorted(each, key=lambda k: [by_order(v) for v in k]):
    try:
      out.append([list(k), value_taken(e, each[k])])
    except ValueError as x:
      problems.append(f"{e['name']}: {by_text(dict(zip(by_names(e), k)))}: {x}")
  return out, problems


def point_metrics(study, local: Path, r, off=None) -> list[dict]:
  """A run of several points (one_run): [{slug, values, computed, metrics, problems}], each point's values taken from
  the files of its run (its output paths filled with its values). off: {slug: the output files not expected there}."""
  out = []
  with listing_cache():  # (the run's files: listed once for all its points)
    for x in json.loads(r["points"] or "[]"):
      m, pr = extract_metrics(study, local, {**alias_size(x["values"]), **x.get("computed", {})}, x["slug"], (off or {}).get(x["slug"], ()))
      out.append({**x, "metrics": m, "problems": pr})
  return out


def collect_globs(path: str) -> list[str]:
  """The patterns an output file's path is copied back by (its placeholders: any name, *): {point_dir}/ in it is a
  point's directory in the run's, or the run's own (a run of one point), so both."""
  out = [re.sub(r"\{[^{}]*\}", "*", re.sub(r"\{point_dir\}/*", lambda m: "\x00" if m[0].endswith("/") else "\x01", path)).replace("\x00", "*/").replace("\x01", "*")]
  if "{point_dir}/" in path:
    out.append(re.sub(r"\{[^{}]*\}", "*", re.sub(r"\{point_dir\}/+", "", path)))
  return out


def point_dir_of(r) -> str | None:
  """{point_dir} of a row of runs, as file_pattern takes it: a point of a run of several (point_rows) its slug, a run
  of one point "" (its own directory), a run of several as a whole None (any point's)."""
  return r.get("point_slug") or (None if r.get("points") else "")


def point_rows(r) -> list[dict]:
  """A row of runs as the rows of the results: itself, or (a run of several points) one per point, with the point's
  values (point), slug (point_slug; slug stays the run's: its directory), computed values, metrics and problems."""
  r = dict(r)
  pts = json.loads(r.get("points") or "null")
  if not pts:
    return [r]
  comp = json.loads(r.get("computed") or "{}")
  by_code = json.loads(r.get("builds") or "{}")  # (a run of several builds: each point's build, by code or CODE:VARIANT)

  def slot(v):  # (CODE:VARIANT of a code with several builds in the run; one code: no value code)
    for k in by_code:
      kc, _, kv = k.partition(":")
      if kv and kv == v.get("variant") and v.get("code") in (None, kc):
        return k
    return v.get("code")
  return [{**r, **({"build": by_code[slot(x["values"])]} if slot(x["values"]) in by_code else {}),
           "point_slug": x["slug"], "point": json.dumps(x["values"]), "computed": json.dumps({**comp, **x.get("computed", {})}),
           "metrics": json.dumps(x["metrics"]) if "metrics" in x else None, "problems": json.dumps(x.get("problems") or []), "sub": k}
          for k, x in enumerate(pts)]


def regex_group(e: dict, rx: re.Pattern):
  """Which group of a value's pattern is the value: its group, else the first ( ), else the whole match."""
  g = e.get("group")
  return g if g is not None else 1 if rx.groups else 0


def csv_columns(text: str) -> list:
  """A CSV text's columns, as a CSV value reads them: [(its name (with no header row: its number), the first row's
  value)], for the page to offer them."""
  lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")][:2]
  if not lines:
    return []
  try:
    dialect = csv.Sniffer().sniff(lines[0], delimiters=",;\t |")
  except csv.Error:
    dialect = csv.excel
  rows = [[c.strip() for c in r] for r in csv.reader(lines, dialect)]
  try:  # (no header row: every cell of the first is a number)
    [float(c) for c in rows[0]]
    return [(str(i), c) for i, c in enumerate(rows[0])]
  except ValueError:
    first = rows[1] if len(rows) > 1 else []
    return [(h, first[i] if i < len(first) else "") for i, h in enumerate(rows[0]) if h]


def csv_cells(e: dict, text: str, values: dict | None = None, keys: list | None = None) -> tuple:
  """Where a value's CSV column is in a text, as extract_from reads it: (its header cell (start, end) or None,
  [(start, end) of each value cell, row by row: those where its condition holds]), for the page to mark them. keys: a
  list, what each of them is of (by) put into it."""
  offs, pos = [], 0
  for ln in text.splitlines(keepends=True):
    line = ln.rstrip("\r\n")
    if line.strip() and not line.lstrip().startswith("#"):
      offs.append((pos, line))
    pos += len(ln)
  if not offs:
    return None, []
  try:
    dialect = csv.Sniffer().sniff(offs[0][1], delimiters=",;\t |")
  except csv.Error:
    dialect = csv.excel

  def cells(start, line):
    out, p = [], 0
    for v in next(csv.reader([line], dialect), []):
      i = line.find(v, p) if v else p
      i = p if i < 0 else i
      out.append((start + i, start + i + len(v), v))
      p = i + len(v) + 1
    return out
  head, col = cells(*offs[0]), str(e.get("column")).strip()
  names = [c[2].strip() for c in head]
  named = names
  if col in names:
    i, hspan, rows = names.index(col), head[names.index(col)][:2], offs[1:]
  elif col.isdigit():
    i, hspan, rows, named = int(col), None, offs, None
    try:
      float(head[i][2])
    except (ValueError, IndexError):
      hspan, rows, named = (head[i][:2] if i < len(head) else None), offs[1:], names
  else:
    return None, []
  rows = [(start, line, cells(start, line)) for start, line in rows]
  try:
    keep = csv_rows_where(e, values, named, max(len(c) for _, _, c in [(0, "", head), *rows]))
    key = row_key(e, named)
  except ValueError:  # (said by the values taken)
    return hspan, []
  vals = []
  for start, line, cs in rows:
    if i < len(cs) and cs[i][2].strip() and (keep is None or keep([c[2].strip() for c in cs])):
      k = key([c[2].strip() for c in cs])
      if k is None:
        continue
      vals.append(cs[i][:2])
      if keys is not None:
        keys.append(k)
  return hspan, vals


def where_text(w) -> str:
  """A CSV value's condition (where): a text, or a list of them, each of which must hold: as one text."""
  if isinstance(w, list):
    ws = [str(x).strip() for x in w if str(x).strip()]
    return " and ".join(f"({x})" for x in ws) if len(ws) > 1 else "".join(ws)
  return str(w or "").strip()


WHERE_TOKEN = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`([^`]*)`|\{([^{}]*)\}')
WHERE_CMP = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b,
             ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b}
WHERE_NODES = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.UAdd, ast.Compare, *WHERE_CMP,
               ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.Constant, ast.Name, ast.Load,
               ast.Call)


def cell_value(t):
  """A CSV cell (or a placeholder's value) in a condition: a number if it is one, else its text."""
  t = str(t).strip()
  try:
    return float(t)
  except ValueError:
    return t


def csv_where(w, values: dict | None, where: str):
  """A CSV value's condition (where = 'solver == "cg" and Nx*Ny*Nz*Nt == {prod(lattice)}'): which of its rows count.
  Columns by name (`a name` in backticks: any name, or a column's number from 0), numbers, "texts", the run's
  values as placeholders ({lattice[0]}, {prod(lattice)}, {solver}; also inside "…"), + - * / // % **, the functions
  of derived columns, == != < <= > >=, and, or, not, ( ). A number compares as a number; with a text, as text.
  (test(row: {column: cell}) -> bool, the columns it uses); values None: only checked (its placeholders not filled)."""
  text = where_text(w)
  if not text:
    raise ValueError(f"{where}: a condition (e.g. solver == \"cg\" and N >= 16)")

  def ph(inner):
    if values is None:
      return "0"
    n = inner.strip()
    if n in values:
      return value_text(values[n])
    v = expr_value(n, values, where)
    if v is None:
      raise ValueError(f"{where}: {{{n}}}: not a value of the run (its values: {', '.join(sorted(values)) or 'none'})")
    return v
  cols, consts = {}, {}

  def tok(m):
    if m[1] is not None:  # (`a column`)
      k = f"_c{len(cols)}_"
      cols[k] = m[1].strip()
      return k
    if m[2] is not None:  # ({a placeholder}: its value)
      k = f"_p{len(consts)}_"
      consts[k] = ph(m[2])
      return k
    q = m[0][0]  # ("a text": its placeholders filled in)
    return q + re.sub(r"\{([^{}]*)\}", lambda x: ph(x[1]).replace("\\", "\\\\").replace(q, "\\" + q), m[0][1:-1]) + q
  try:
    tree = ast.parse(WHERE_TOKEN.sub(tok, text), mode="eval")
  except SyntaxError as x:
    hint = " (== to compare)" if re.search(r"(?<![=!<>])=(?!=)", text) else ""
    raise ValueError(f"{where}: {text!r}: {x.msg}{hint}") from None
  funcs = set()
  for n in ast.walk(tree):
    bad = not isinstance(n, WHERE_NODES)
    bad = bad or isinstance(n, ast.Constant) and (isinstance(n.value, bool) or not isinstance(n.value, (int, float, str)))
    if isinstance(n, ast.Call):
      bad = bad or not isinstance(n.func, ast.Name) or n.func.id not in DERIVE_FUNCS or n.keywords
      if not bad:
        funcs.add(id(n.func))
    if bad:
      raise ValueError(f"{where}: {text!r}: only columns, numbers, \"texts\", placeholders {{…}}, + - * / // % **, "
                       f"== != < <= > >=, and, or, not, ( ) and {', '.join(DERIVE_FUNCS)}")
  used = list(dict.fromkeys(cols.get(n.id, n.id) for n in ast.walk(tree)
                            if isinstance(n, ast.Name) and n.id not in consts and id(n) not in funcs))
  as_text = lambda v: v if isinstance(v, str) else str(int(v)) if float(v).is_integer() else repr(float(v))  # noqa: E731

  def ev(n, row):
    if isinstance(n, ast.Expression):
      return ev(n.body, row)
    if isinstance(n, ast.Constant):
      return n.value
    if isinstance(n, ast.Name):
      if n.id in consts:
        return cell_value(consts[n.id])
      return cell_value(row[cols.get(n.id, n.id)])
    if isinstance(n, ast.BoolOp):
      return (all if isinstance(n.op, ast.And) else any)(ev(v, row) for v in n.values)
    if isinstance(n, ast.UnaryOp):
      v = ev(n.operand, row)
      return (not v) if isinstance(n.op, ast.Not) else -v if isinstance(n.op, ast.USub) else +v
    if isinstance(n, ast.Compare):
      a = ev(n.left, row)
      for op, c in zip(n.ops, n.comparators):
        b = ev(c, row)
        x, y = (as_text(a), as_text(b)) if isinstance(a, str) or isinstance(b, str) else (a, b)
        if not WHERE_CMP[type(op)](x, y):
          return False
        a = b
      return True
    if isinstance(n, ast.Call):
      return DERIVE_FUNCS[n.func.id](*[ev(a, row) for a in n.args])
    a, b = ev(n.left, row), ev(n.right, row)
    if isinstance(a, str) or isinstance(b, str):
      raise ValueError("arithmetic on a text")
    return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b,
            ast.FloorDiv: lambda: a // b, ast.Mod: lambda: a % b, ast.Pow: lambda: a ** b}[type(n.op)]()

  def test(row):
    try:
      return bool(ev(tree, row))
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):  # (a cell that is not a number, empty …: not this row)
      return False
  return test, used


def csv_rows_where(e: dict, values: dict | None, head: list | None, width: int):
  """A CSV value's condition as a test of a row's cells (a list), or None (it has none); head: the header's names (None:
  no header row: the columns by their number). A column it uses that the file has not: an error."""
  if not where_text(e.get("where")):
    return None
  test, used = csv_where(e["where"], values or {}, "where")
  names = [h for h in head or [] if h]
  missing = [c for c in used if c not in names and not (c.isdigit() and int(c) < width)]
  if missing:
    raise ValueError(f"where: no column {', '.join(missing)} (" + (f"the header: {', '.join(names)}" if names else
                     f"no header row: the columns by number, `0` to `{width - 1}`") + ")")

  def keep(cells):
    row = {str(i): c for i, c in enumerate(cells)}
    row.update({h: c for h, c in zip(head or [], cells) if h})
    return test(row) if all(c in row for c in used) else False
  return keep


def row_key(e: dict, head: list | None):
  """What a CSV row's value is of (by): a function of its cells, the values of by's columns (none: ()); None: one of them
  empty, a row of none. A column the file has not: an error."""
  by = by_names(e)
  if not by:
    return lambda cells: ()
  missing = [n for n in by if n not in (head or [])]
  if missing:
    raise ValueError(f"a result for each {', '.join(by)}: no column {', '.join(missing)} (" + (f"the header: {', '.join(h for h in head if h)}" if head else "no header row") + ")")
  at = [head.index(n) for n in by]

  def key(cells):
    k = tuple(by_value(cells[i]) if i < len(cells) else "" for i in at)
    return None if "" in k else k
  return key


def extract_from(e: dict, how: str, text: str, values: dict | None = None, keys: list | None = None) -> list:
  """The values one file has for a value taken (as text, or what JSON has): a regex's group (each match), a CSV
  column (each row; those where its condition holds, with the run's values), a JSON key (dotted: a.b.0.c). keys: a list,
  what each CSV value is of (by) put into it."""
  if how == "regex":
    rx = re.compile(e["regex"], re.M)
    g = regex_group(e, rx)
    return [m.group(g) for m in rx.finditer(text) if m.group(g) is not None]
  if how == "csv":
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if not lines:
      return []
    try:
      dialect = csv.Sniffer().sniff(lines[0], delimiters=",;\t |")
    except csv.Error:
      dialect = csv.excel
    rows = list(csv.reader(lines, dialect))
    col, head = str(e.get("column")).strip(), [c.strip() for c in rows[0]]
    width, named = max(len(r) for r in rows), head
    if col in head:
      i, rows = head.index(col), rows[1:]
    elif col.isdigit():
      i, named = int(col), None
      try:  # (a header row: left out if its cell is not a number)
        float(rows[0][i])
      except (ValueError, IndexError):
        rows, named = rows[1:], head
    else:
      raise ValueError(f"no column {col!r} (the header: {', '.join(head)})")
    keep = csv_rows_where(e, values, named, width)
    key, out = row_key(e, named), []
    for r in rows:
      if i < len(r) and r[i].strip() and (keep is None or keep([c.strip() for c in r])):
        k = key([c.strip() for c in r])
        if k is None:
          continue
        out.append(r[i].strip())
        if keys is not None:
          keys.append(k)
    return out
  try:
    data = json.loads(text)
  except json.JSONDecodeError as x:
    raise ValueError(f"not JSON ({x})") from None
  for part in str(e.get("key")).split("."):
    if isinstance(data, list) and part.lstrip("-").isdigit() and -len(data) <= int(part) < len(data):
      data = data[int(part)]
    elif isinstance(data, dict) and part in data:
      data = data[part]
    else:
      return []
  return data if isinstance(data, list) else [data]
