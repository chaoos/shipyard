"""A result for each: a CSV value's by = ["Nf"]: a value of it for each value of the file's column(s) Nf, not one of the
attempt. A row of the results for each then, Nf one of its values (as those of its point): results.csv, summary.csv, plots."""

from __future__ import annotations
import ast
import csv
import math
import re

from .exprs import calc_names
from .values import col_of

BY_MOST = 500  # (the most values an attempt has of one value taken)
# names a row of the results has besides its point's values: no column of a file a result is for each of
BY_RESERVED = {"target", "machine", "repeat", "warmup", "profiled", "state", "build", "commit", "fingerprint", "job", "nodes", "elapsed_s", "node_hours",
               "run", "batch", "submitted_as", "version", "at", "current", "attempt", "collect", "step", "code", "variant"}


def by_names(e: dict) -> list[str]:
  """The columns whose values a CSV value has a result for each of; none: []."""
  b = e.get("by")
  return [b] if isinstance(b, str) and b.strip() else [str(x) for x in b or []]


def check_by(e: dict, where: str):
  """by of one [[extract]] table: a CSV value's, names of columns, each once, not its own."""
  if "by" not in e:
    return
  b = e["by"]
  if e.get("how") != "csv":
    raise ValueError(f"{where}: {e['name']}: by = the columns of a CSV column's file (how = \"csv\") only")
  if not (isinstance(b, str) and b.strip() or isinstance(b, list) and all(isinstance(x, str) and x.strip() and "\n" not in x for x in b) and len(set(b)) == len(b)):
    raise ValueError(f"{where}: {e['name']}: by = [the columns whose values make a result each, by their names in the header, each once]")
  if str(e.get("column")).strip() in by_names(e):
    raise ValueError(f"{where}: {e['name']}: by = {e['column']}: its own column (a result for each value of another one)")


def check_by_names(extract: list, derive: list, values, where: str):
  """The names of by are values of the results: not one the study's points have (values), nor another column of the results."""
  cols = {n: kind for kind, xs in (("a derived column", derive), ("a value taken", extract)) for x in xs for n in (x["name"], col_of(x))}
  for e in extract:
    for n in by_names(e):
      what = "a value of the study" if n in values else cols.get(n) or ("a column of the results already" if n in BY_RESERVED else None)
      if what:
        raise ValueError(f"{where}: {e['name']}: a result for each {n}: {n} is {what}")


def by_value(cell: str):
  """A cell as a value: a whole number, a number, else its text (1, 1.0 and 1e0 are one value)."""
  t = str(cell).strip()
  try:
    x = float(t)
  except ValueError:
    return t
  return t if not math.isfinite(x) else int(x) if x.is_integer() and abs(x) < 1e15 else x


def is_by(v) -> bool:
  """Whether a value taken has a result for each (by): {by: [names], rows: [[[their values], value], …]}."""
  return isinstance(v, dict) and set(v) == {"by", "rows"}


def by_text(vals: dict) -> str:
  """Nf=8, Nc=3."""
  return ", ".join(f"{k}={v}" for k, v in vals.items())


def by_order(v) -> tuple:
  return (1, 0, v) if isinstance(v, str) else (0, v, "")


def by_rows(metrics: dict, derive=()) -> list[tuple[dict, dict, dict]]:
  """The rows of the results of an attempt's values (metrics): [(the values each is of, {Nf: 8}; its values taken; fewer:
  {a value taken, or derived column, that is not of each of them: those it is of}, [] the whole attempt's)]. One row, of
  none, where no value has a result for each. A value of fewer of them (or of the attempt) is in each row it holds for;
  values by columns none of which another has: rows apart."""
  each = {k: v for k, v in metrics.items() if is_by(v)}
  if not each:
    return [({}, metrics, {})]
  names = list(dict.fromkeys(n for v in each.values() for n in v["by"]))
  sets = {}  # ({the values as pairs}: as a dict)
  for v in each.values():
    for vals, _ in v["rows"]:
      d = dict(zip(v["by"], vals))
      sets.setdefault(frozenset(d.items()), d)
  full = [d for k, d in sets.items() if not any(k < o for o in sets)]  # (one within another: in its row)
  full.sort(key=lambda d: [(n not in d, by_order(d.get(n, 0))) for n in names])
  look = {k: {tuple(vals): x for vals, x in v["rows"]} for k, v in each.items()}
  out = []
  for d in full:
    d = {n: d[n] for n in names if n in d}
    row, fewer = {}, {}
    for k, v in metrics.items():
      if k not in each:
        row[k], fewer[k] = v, []
        continue
      at = tuple(d.get(n) for n in v["by"])
      if all(n in d for n in v["by"]) and at in look[k]:
        row[k] = look[k][at]
        if len(v["by"]) < len(d):
          fewer[k] = list(v["by"])
    of = {**{n: [n] for n in d}, **{k: fewer.get(k, list(d)) for k in row}}
    for x in derive:  # (a derived column: of what it is worked out of)
      if x["name"] in of and x["name"] not in d and x["name"] in row:
        continue
      mine = [n for n in d if any(n in of.get(c, ()) for c in calc_names(x["expr"]))]
      of[x["name"]] = of[col_of(x)] = mine
      if len(mine) < len(d):
        fewer[col_of(x)] = mine
    out.append((d, row, fewer))
  return out


def metrics_text(metrics: dict) -> str:
  """An attempt's values in a line: time=0.38 (Nf=1), 0.73 (Nf=2); no lists."""
  out = []
  for k, v in metrics.items():
    if is_by(v):
      out.append(f"{k}=" + ", ".join(f"{x} ({by_text(dict(zip(v['by'], vals)))})" for vals, x in v["rows"] if not isinstance(x, list)))
    elif not isinstance(v, list):
      out.append(f"{k}={v}")
  return " ".join(out)


# --- the condition (where) taken apart: Kernel == "M" and Nf==8: by Nf, its Nf==8 is out of place -----------------
def where_parts(text: str) -> list[str]:
  """The parts of a condition all of which must hold, as written (split at its and; one with an or: itself)."""
  marks = []

  def mask(m):  # (what is quoted or a placeholder: not looked into)
    marks.append(m[0])
    return "_" * len(m[0])
  flat = re.sub(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`[^`]*`|\{[^{}]*\}', mask, text)
  while (m := re.fullmatch(r"\s*\((.*)\)\s*", flat, re.S)) and balanced(m[1]):  # (all of it in ( ))
    text, flat = text[m.start(1):m.end(1)], m[1]
  out, depth, start = [], 0, 0
  for m in re.finditer(r"[()]|\b(?:and|or)\b", flat):
    if m[0] in "()":
      depth += 1 if m[0] == "(" else -1
    elif depth == 0 and m[0] == "or":
      return [text.strip()]
    elif depth == 0:
      out.append(text[start:m.start()].strip())
      start = m.end()
  out.append(text[start:].strip())
  more = [where_parts(p) if p.startswith("(") and p.endswith(")") and balanced(p[1:-1]) else [p] for p in out]  # ((a and b) and c)
  return [q for p, qs in zip(out, more) for q in (qs if len(qs) > 1 else [p]) if q]


def balanced(text: str) -> bool:
  """Whether each ( of a text has its ) after it."""
  d = 0
  for c in text:
    d += (c == "(") - (c == ")")
    if d < 0:
      return False
  return d == 0


def pinned(part: str) -> tuple[str, object] | None:
  """(a column, the value) of a part of a condition that fixes one: Nf == 8, 8 == Nf, `my col` == "a"; else None."""
  cols = []

  def col(m):
    cols.append(m[1].strip())
    return f"_c{len(cols) - 1}_"
  if "{" in part:
    return None
  try:
    n = ast.parse(re.sub(r"`([^`]*)`", col, part.strip()), mode="eval").body
  except SyntaxError:
    return None
  if not (isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.Eq)):
    return None
  a, b = n.left, n.comparators[0]
  a, b = (b, a) if isinstance(b, ast.Name) else (a, b)
  if not (isinstance(a, ast.Name) and isinstance(b, ast.Constant) and isinstance(b.value, (int, float, str)) and not isinstance(b.value, bool)):
    return None
  m = re.fullmatch(r"_c(\d+)_", a.id)
  return (cols[int(m[1])] if m else a.id), by_value(b.value) if isinstance(b.value, str) else int(b.value) if float(b.value).is_integer() else b.value


def uses_column(part: str, name: str) -> bool:
  """Whether a part of a condition reads the column of a name."""
  if f"`{name}`" in part:
    return True
  bare = re.sub(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`[^`]*`|\{[^{}]*\}', " ", part)
  return bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", bare))


def pins_dropped(old: list, new: list, derive=()) -> list[tuple[str, dict]]:
  """[(the column of a value taken, {name: value})] of the values that have a result for each name now, and had a condition
  fixing it before (Nf == 8), which is gone: what the plots of it showed until then; and of the derived columns worked out
  of them (of those too)."""
  from .extract import where_text
  out = []
  for e in new:
    was = next((o for o in old if o.get("name") == e["name"] and all((o.get(k) or None) == (e.get(k) or None) for k in ("code", "step"))), None)
    if not was or was.get("how") != "csv":
      continue
    parts = lambda x: [p for p in map(pinned, where_parts(where_text(x.get("where")))) if p]  # noqa: E731
    now, mine = dict(parts(e)), {n: v for n, v in parts(was) if n in by_names(e) and n not in by_names(was)}
    mine = {n: v for n, v in mine.items() if n not in now}
    if mine:
      out.append((e["name"], mine))
  left, more = list(derive), True
  while more:
    more = [(x, [(x["name"], mine) for col, mine in out if col in calc_names(x["expr"])]) for x in left]
    more = [(x, got) for x, got in more if got]
    out += [p for _, got in more for p in got]
    left = [x for x in left if not any(x is y for y, _ in more)]
  return out


def plots_freed(plots: list, gone) -> list[dict]:
  """The plots with one of the names gone (no result for each of them any more) fixed: no longer (it would leave every run out).
  [{plot, fixed: {name: None}}]."""
  out = []
  for p in plots:
    mine = [n for n in p.get("fixed") or {} if n in gone]
    if mine:
      p["fixed"] = {k: v for k, v in p["fixed"].items() if k not in mine}
      out.append({"plot": str(p.get("name") or ""), "fixed": dict.fromkeys(mine)})
  return out


def plots_fixed(plots: list, pins: list, names=lambda v: [v] if isinstance(v, str) and v else list(v or [])) -> list[dict]:
  """The plots ([[plot]] tables, changed where they are) of values with a result for each name now: as they were before,
  the name fixed to the value the condition had, where they do not use it. [{plot, fixed: {name: value}}] of those changed."""
  out = []
  for p in plots:
    ys, uses = set(names(p.get("y"))), {p.get("x"), *names(p.get("series")), *names(p.get("panels")), *names(p.get("x_also")), *(p.get("fixed") or {})}
    want: dict = {}
    for col, mine in pins:
      if any(y == col or y.startswith(f"{col} [") for y in ys):
        for n, v in mine.items():
          want.setdefault(n, []).append(v)
    add = {n: vs[0] for n, vs in want.items() if n not in uses and len(set(map(str, vs))) == 1}  # (conditions of two values: not one of them)
    if add:
      p["fixed"] = {**(p.get("fixed") or {}), **add}
      out.append({"plot": str(p.get("name") or ""), "fixed": add})
  return out


# --- what a file has for a value to have a result for each of (the page's choice) --------------------------------
def csv_facts(e: dict, text: str, values: dict, skip=()) -> dict | None:
  """Of a CSV value and a file it is read from, for the page: {cond: its condition (what this is of), cols: [[a column, its values in the rows the condition
  leaves (the first 9), how many there are]], free: {a column the condition reads in parts of its own: {vals, n: without
  these, cut: them, where: the condition without}}, n: how many results by gives, differ: [[a column, its values]] in which
  rows of one result differ}. Columns of whole numbers and texts, not of measured numbers; skip: names left out. None: no
  header row, or not read."""
  from .extract import csv_rows_where, where_text
  lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
  if len(lines) < 2:
    return None
  try:
    dialect = csv.Sniffer().sniff(lines[0], delimiters=",;\t |")
  except csv.Error:
    dialect = csv.excel
  rows = [[c.strip() for c in r] for r in csv.reader(lines, dialect)]
  head, rows = rows[0], rows[1:]
  if all(not isinstance(by_value(c), str) for c in head):
    return None
  own, width = str(e.get("column")).strip(), max(len(r) for r in [head, *rows])
  offer = [(i, h) for i, h in enumerate(head) if h and h != own and head.index(h) == i and h not in skip and str(i) != own]

  def left(where):  # (the rows a condition leaves)
    keep = csv_rows_where({**e, "where": where}, values, head, width)
    return [r for r in rows if keep is None or keep(r)]

  def vals(rs, i):
    vs = {}
    for r in rs:
      if i < len(r) and r[i]:
        vs.setdefault(by_value(r[i]))
    return sorted(vs, key=by_order)
  few = lambda vs: vs and not any(isinstance(v, float) for v in vs)  # noqa: E731
  offered = lambda vs, rs: len(vs) <= BY_MOST and (few(vs) or 1 < len(vs) <= len(rs) / 2)  # noqa: E731  (0.1, 0.2 in several rows each: no time)
  cond = where_text(e.get("where"))
  try:
    mine = left(cond)
  except ValueError:  # (said by the value taken)
    return None
  out = {"cond": cond, "cols": [[h, vs[:9], len(vs)] for i, h in offer for vs in [vals(mine, i)] if offered(vs, mine)], "free": {}, "n": 0, "differ": []}
  parts = where_parts(cond) if cond else []
  for i, h in offer:
    cut = [p for p in parts if uses_column(p, h)]
    if cut and all(not uses_column(p, o) for p in cut for _, o in offer if o != h):  # (parts of it alone)
      rest = " and ".join(p for p in parts if p not in cut)
      rs = left(rest)
      vs = vals(rs, i)
      if offered(vs, rs):
        out["free"][h] = {"vals": vs[:9], "n": len(vs), "cut": " and ".join(cut), "where": rest}
  by = [head.index(n) for n in by_names(e) if n in head]
  if by_names(e):
    groups = {}
    for r in mine:
      if all(i < len(r) and r[i] for i in by):
        groups.setdefault(tuple(by_value(r[i]) for i in by), []).append(r)
    out["n"] = len(groups)
    for i, h in offer:
      two = next((vs for rs in groups.values() for vs in [vals(rs, i)] if len(vs) > 1), None)
      if i not in by and two and few(two):
        out["differ"].append([h, two[:9]])
  return out
