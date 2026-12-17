"""Values of a study: numbers, grids, times, ranges, units and value columns."""

from __future__ import annotations
import json
import re

from ..params import value_text


def time_hours(t) -> float | None:
  """Slurm's time limit (minutes, MM:SS, HH:MM:SS, D-HH, D-HH:MM, D-HH:MM:SS) in hours."""
  t = str(t or "").strip()
  if not t:
    return None
  days = 0
  if "-" in t:
    d, t = t.split("-", 1)
    days = int(d)
    parts = [int(x) for x in t.split(":")] + [0, 0]
    h, m, s = parts[:3]
  else:
    parts = [int(x) for x in t.split(":")]
    h, m, s = {1: (0, parts[0], 0), 2: (0, *parts), 3: tuple(parts)}.get(len(parts), (0, 0, 0))
  return days * 24 + h + m / 60 + s / 3600


def zip_groups(z, where="") -> dict[str, dict]:
  """[zip] as {group: {name: values}}: its lists one group ("": the [zip] of old), each table a group of its own
  ([zip.A])."""
  out, plain = {}, {}
  for k, v in (z or {}).items():
    if isinstance(v, dict):
      if not re.fullmatch(r"[\w-]+", str(k)):
        raise ValueError(f"{where}: [zip.{k}]: a group's name: letters, digits, _ and -")
      out[str(k)] = dict(v)
    else:
      plain[k] = v
  return ({"": plain} if plain else {}) | out


def parts_of(v) -> list[str]:
  """The parts of a value like 4x4x2 (or a list); a single value is one part."""
  if isinstance(v, (list, tuple)):
    return [value_text(x) for x in v]
  return [x for x in re.split(r"[x\s,]+", str(v).strip()) if x]


def number(x, where: str):
  """A number of a size: whole ones stay whole (1e6: 1000000)."""
  if isinstance(x, bool):
    raise ValueError(f"{where}: {x!r} is not a number")
  if isinstance(x, (int, float)):
    v = x
  else:
    try:
      v = float(str(x).strip())
    except ValueError:
      raise ValueError(f"{where}: {x!r} is not a number") from None
  return int(v) if float(v).is_integer() else v


def size_value(xs: list):
  """A size as a point value: a number, or AxBxC."""
  return xs[0] if len(xs) == 1 else "x".join(value_text(x) for x in xs)


# the scaling's whole problem: {global_size}, {size} the same (its name of before: the points' keys, slugs and the rows
# of runs have size only)
def alias_size(values: dict) -> dict:
  """values with {global_size} (= size), if they are a scaling's (size and local_size) and have none."""
  if "size" in values and "local_size" in values and "global_size" not in values:
    return {**values, "global_size": values["size"]}
  return values


def own_point(values: dict) -> dict:
  """values as a row of runs keeps them: without the alias {global_size} (alias_size), as before it was."""
  if "local_size" in values and "size" in values and values.get("global_size", object()) == values["size"]:
    return {k: v for k, v in values.items() if k != "global_size"}
  return values


def point_values(row) -> dict:
  """The values of a row of runs (its point; a point of point_rows), with the alias {global_size}."""
  return alias_size(json.loads((row.get("point") if hasattr(row, "get") else row["point"]) or "{}"))


def row_points(row) -> list | None:
  """The points of a row of runs of several (None: one point), each's values with the alias {global_size}."""
  pts = json.loads((row.get("points") if hasattr(row, "get") else row["points"]) or "null")
  return [{**x, "values": alias_size(x["values"])} if "values" in x else x for x in pts] if pts else pts


GRID_RE = re.compile(r"\s*[^\sx,]+(?:\s*x\s*[^\sx,]+)*\s*")  # (2x2x1: no x at an end, none doubled)


def grid_parts(v, where: str, what: str) -> list[str]:
  """The parts of a grid of the scaling (2x2x1); x1x2 (an x too many), 2xx2: an error."""
  if not isinstance(v, (list, tuple, int, float)) and not GRID_RE.fullmatch(str(v)):
    raise ValueError(f"{where}: {value_text(v)!r}: {what}")
  return parts_of(v)


def counts_of(v, where: str) -> list[int]:
  """A count of the scaled resource: a whole number, or a grid (2x2x1: 4, split per direction)."""
  what = "a whole number (4) or a grid (2x2x1)"
  try:
    out = [int(x) for x in grid_parts(v, where, what)]
  except ValueError:
    out = []
  if not out or any(x < 1 for x in out):
    raise ValueError(f"{where}: {value_text(v)!r}: a whole number (4) or a grid (2x2x1)")
  return out


def time_hours_or_none(t) -> float | None:
  try:
    return time_hours(t)
  except (ValueError, TypeError):
    return None


# A value's unit (unit: the number as read, or as a derived column's expression gives it) and the unit it is in in
# the results (show; default: unit): converted when it is read. A name taken of each code (or a derived column of it) is
# one column when they all show the same unit; else one column of each (NAME [UNIT]). SI and binary prefixes on s, min,
# h, B, bit, Flop, flops, Hz, …; a rate X/Y.
UNIT_PREFIX = {"": 1, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "P": 1e15, "E": 1e18, "m": 1e-3, "u": 1e-6, "µ": 1e-6,
               "μ": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "Ki": 2 ** 10, "Mi": 2 ** 20, "Gi": 2 ** 30, "Ti": 2 ** 40, "Pi": 2 ** 50}
UNIT_BASE = {"s": ("s", 1), "sec": ("s", 1), "min": ("s", 60), "h": ("s", 3600), "B": ("B", 1), "byte": ("B", 1), "bytes": ("B", 1),
             "bit": ("bit", 1), "b": ("bit", 1), "Flop": ("flop", 1), "flop": ("flop", 1), "FLOP": ("flop", 1),
             "Flops": ("flop/s", 1), "flops": ("flop/s", 1), "FLOPS": ("flop/s", 1), "Hz": ("Hz", 1)}


def unit_scale(u) -> tuple[str, float] | None:
  """(its kind, its size in the kind's unit) of a unit: s, ms, µs, min, h, GB/s, GiB, GFlop/s, Gflops, it/s (of a
  count, X/s: X its kind); None: not one known."""
  u = str(u or "").strip().replace(" ", "")
  if u.count("/") == 1:
    a, b = u.split("/")
    x, y = unit_scale(a) or ((a, 1.0) if re.fullmatch(r"[A-Za-z_]+", a) else None), unit_scale(b)
    return (f"{x[0]}/{y[0]}", x[1] / y[1]) if x and y else None
  for base in sorted(UNIT_BASE, key=len, reverse=True):
    if u.endswith(base) and u[:-len(base)] in UNIT_PREFIX:
      kind, f = UNIT_BASE[base]
      return kind, UNIT_PREFIX[u[:-len(base)]] * f
  return None


def unit_factor(src, dst) -> float | None:
  """What a value in unit src is multiplied by to be in unit dst (1: the same, or one of them none); None: it cannot
  be (not the same kind: s and GB/s; or one not known)."""
  src, dst = str(src or "").strip(), str(dst or "").strip()
  if not src or not dst or src == dst:
    return 1.0
  a, b = unit_scale(src), unit_scale(dst)
  return a[1] / b[1] if a and b and a[0] == b[0] else None


def show_unit(x) -> str:
  """The unit a value taken or derived column is in in the results: its show, else its unit ("": none)."""
  return str(x.get("show") or x.get("unit") or "").strip()


def column_keys(cols) -> list[str]:
  """The column of each value taken and derived column (in order): its name, or (a name in more than one unit in the
  results, show_unit: one column of each) NAME [UNIT] (the one without a unit: NAME)."""
  shows = {}
  for x in cols:
    shows.setdefault(x["name"], set()).add(show_unit(x))
  return [f"{x['name']} [{show_unit(x)}]" if len(shows[x["name"]]) > 1 and show_unit(x) else x["name"] for x in cols]


def set_columns(cols):
  """Each value taken and derived column: its column (_col, column_keys)."""
  for x, k in zip(cols, column_keys(cols)):
    x["_col"] = k


def col_of(x) -> str:
  """The column of a value taken or derived column (set_columns; else its name)."""
  return x.get("_col") or x["name"]


def column_units(cols) -> dict:
  """{column: its unit in the results} (column_keys, show_unit)."""
  return {k: show_unit(x) for x, k in zip(cols, column_keys(cols)) if show_unit(x)}


def split_names(cols) -> dict:
  """{name: {unit in the results: [the codes of those in it ("" of every code)]}} of the names in more than one."""
  out = {}
  for x in cols:
    out.setdefault(x["name"], {}).setdefault(show_unit(x), []).append(str(x.get("code") or ""))
  return {n: us for n, us in out.items() if len(us) > 1}


def units_text(us: dict) -> str:
  """GFlop/s: kronos, quda; MFlop/s: grid (split_names)."""
  return "; ".join(f"{u or 'no unit'}: {', '.join(c or 'every code' for c in cs)}" for u, cs in us.items())


SPLIT_COL = re.compile(r"(.+) \[[^\[\]]*\]")  # (NAME [UNIT]: a name in several units, column_keys)


def list_text(vals) -> str:
  return ", ".join(value_text(v) for v in vals)


RANGE_RE = re.compile(r"\s*(-?\d+)\s*:\s*(-?\d+)\s*(?::\s*(-?\d+)\s*)?")
RANGE_MAX = 10000


def range_values(x: str) -> list[int] | None:
  """start:stop:step (or start:stop, step 1) as its whole numbers, stop included (4:16:4: 4, 8, 12, 16; 16:4:-4: 16, 12,
  8, 4); None: not one."""
  m = RANGE_RE.fullmatch(x)
  if not m:
    return None
  a, b, k = int(m[1]), int(m[2]), int(m[3]) if m[3] is not None else 1
  if k == 0:
    raise ValueError(f"{x.strip()}: a step of 0 (start:stop:step)")
  if (b - a) * k < 0:
    raise ValueError(f"{x.strip()}: no values: from {a} the step {k} goes away from {b}" + (" (down: a step below 0, e.g. "
                     f"{a}:{b}:-1)" if b < a else ""))
  n = (b - a) // k + 1
  if n > RANGE_MAX:
    raise ValueError(f"{x.strip()}: {n} values (at most {RANGE_MAX})")
  return list(range(a, b + (1 if k > 0 else -1), k))


def has_range(text) -> bool:
  """Whether values as typed have a range (start:stop:step) in them."""
  text = str(text or "").strip()
  return any(RANGE_RE.fullmatch(i) for i in (re.split(r"[,\n]+", text) if re.search(r"[,\n]", text) else text.split()))


def axis_values(v, where: str) -> list:
  """A value's values in study.toml: a list, or a text as typed (L = "4:16:4", "1, 2, 8:32:8": its ranges as their values)."""
  if isinstance(v, str):
    try:
      return parse_list(v)
    except ValueError as e:
      raise ValueError(f"{where}: {e}") from None
  return v


def values_text(v) -> str:
  """A value's values as the form shows them: a text as written (4:16:4), a list joined (a text that would read as a
  range in quotes: "4:16")."""
  return v if isinstance(v, str) else ", ".join(f'"{x}"' if isinstance(x, str) and RANGE_RE.fullmatch(x) else value_text(x) for x in v)


def parse_list(text: str) -> list:
  """Values as typed: separated by commas or new lines (or else spaces); numbers stay numbers; start:stop:step (or
  start:stop) its whole numbers, stop included (range_values); one in quotes as it is ("4:16")."""
  text = str(text or "").strip()
  items = re.split(r"[,\n]+", text) if re.search(r"[,\n]", text) else text.split()
  out = []
  for i in items:
    r = range_values(i)
    if r is not None:
      out.extend(r)
      continue
    x = i.strip().strip("\"'")
    if not x:
      continue
    if re.fullmatch(r"-?\d+", x):
      out.append(int(x))
    elif re.fullmatch(r"-?(\d+\.\d*|\.\d+|\d+(\.\d*)?[eE][-+]?\d+)", x):
      out.append(float(x))
    else:
      out.append(x)
  return out
