"""Computed values and derived columns: their expressions, checked and evaluated."""

from __future__ import annotations
import ast
import math
import re

from ..params import value_text
from .keys import EXPR_NAME
from .values import parts_of, number, unit_factor, col_of, SPLIT_COL


DERIVE_FUNCS = {"abs": abs, "min": min, "max": max, "round": round, "sqrt": math.sqrt, "log": math.log, "log2": math.log2,
                "log10": math.log10, "exp": math.exp, "int": int, "float": float, "len": len, "sum": sum,
                "mean": lambda x: sum(x) / len(x), "prod": math.prod}  # (len, sum, mean, prod: of a list, or a grid's parts)


# --- Arithmetic of values and grids: {a[0] * b[0]} in a placeholder, and the study's computed values ------------
# A grid (2x3x4) goes part by part: 2x3x4 * 3 = 6x9x12, 2x3x4 * 5x6x7 = 10x18x28; / must divide (// rounds down)
GRID_FULL = re.compile(r"\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)+")  # (a value that is a grid: 16x16x16x16)
GRID_LIT = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)+(?![\w.])")  # (a grid written in: 1x1x2x2)
REDUCE_FUNCS = {"prod": math.prod, "sum": sum, "len": len, "mean": lambda x: sum(x) / len(x)}  # (a grid: one number)
PART_FUNCS = {"abs": abs, "round": round, "int": int, "float": float, "sqrt": math.sqrt, "log": math.log, "log2": math.log2,
              "log10": math.log10, "exp": math.exp}  # (part by part)
CALC_FUNCS = {*REDUCE_FUNCS, *PART_FUNCS, "min", "max"}


class UnknownName(ValueError):
  """A name in an expression that is not a value (yet): .name."""
  def __init__(self, name):
    super().__init__(f"unknown placeholder {{{name}}}")
    self.name = name


def grid_text(v) -> str:
  """A number (whole: without .0) or a grid (2x3x4) as text."""
  one = lambda x: str(int(x)) if isinstance(x, (int, float)) and float(x).is_integer() else repr(x)  # noqa: E731
  return "x".join(one(x) for x in v) if isinstance(v, list) else one(v)


def as_grid(v, name):
  """A value as a number, or a grid (a list of numbers: 4x4x2, [4, 4, 2])."""
  ps = [value_text(x) for x in v] if isinstance(v, (list, tuple)) else parts_of(v)
  try:
    xs = [number(x, name) for x in ps]
  except ValueError:
    raise ValueError(f"{name} = {value_text(v)!r}: not a number or a grid") from None
  if not xs:
    raise ValueError(f"{name}: empty")
  return xs[0] if len(xs) == 1 else xs


def calc_names(expr: str) -> list[str]:
  """The names of values an expression uses (not its functions, not grids written in)."""
  try:
    tree = ast.parse(GRID_LIT.sub("0", str(expr)).strip(), mode="eval")
  except SyntaxError:
    return []
  return list(dict.fromkeys(n.id for n in ast.walk(tree) if isinstance(n, ast.Name)
                            and not any(isinstance(c, ast.Call) and c.func is n for c in ast.walk(tree))))


def calc(expr: str, env: dict, exact=True):
  """The value of an expression of values (a number, or a grid: a list): + - * / // % **, ( ), x[0], prod, sum, len,
  mean (a grid: one number), min, max (of a grid, or part by part), abs, round, sqrt … (part by part). exact (a
  placeholder: sizes, counts): / of whole numbers must divide; else (a derived column) / is as usual (5 / 2: 2.5)."""
  lits = {}

  def lit(m):
    k = f"_grid{len(lits)}_"
    lits[k] = [number(x, m[0]) for x in m[0].split("x")]
    return k
  try:
    tree = ast.parse(GRID_LIT.sub(lit, str(expr)).strip(), mode="eval")
  except SyntaxError as e:
    raise ValueError(f"{e.msg}") from None

  def each(f, *args):  # (part by part; a number goes with every part)
    grids = [a for a in args if isinstance(a, list)]
    if not grids:
      return f(*args)
    n = len(grids[0])
    if any(len(g) != n for g in grids):
      raise ValueError(f"{' and '.join(grid_text(g) for g in grids)}: grids of {' and '.join(str(len(g)) for g in grids)} parts")
    return [f(*(a[i] if isinstance(a, list) else a for a in args)) for i in range(n)]

  def div(a, b, how):
    if b == 0:
      raise ValueError("division by zero")
    if how == "/":
      if exact and isinstance(a, int) and isinstance(b, int):
        if a % b:
          raise ValueError(f"{a} / {b} does not divide (// rounds down)")
        return a // b
      return a / b
    return a // b if how == "//" else a % b

  def ev(n):
    if isinstance(n, ast.Expression):
      return ev(n.body)
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
      return n.value
    if isinstance(n, ast.Name):
      if n.id in lits:
        return lits[n.id]
      if n.id not in env:
        raise UnknownName(n.id)
      return as_grid(env[n.id], n.id)
    if isinstance(n, ast.Subscript):
      v, i = ev(n.value), ev(n.slice)
      if not isinstance(i, int):
        raise ValueError("[i]: a whole number")
      ps = v if isinstance(v, list) else [v]
      if not -len(ps) <= i < len(ps):
        raise ValueError(f"[{i}]: {grid_text(v)} has {len(ps)} part(s), counted from 0")
      return ps[i]
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
      return each((lambda x: -x) if isinstance(n.op, ast.USub) else (lambda x: x), ev(n.operand))
    if isinstance(n, ast.BinOp):
      a, b, op = ev(n.left), ev(n.right), type(n.op)
      f = {ast.Add: lambda x, y: x + y, ast.Sub: lambda x, y: x - y, ast.Mult: lambda x, y: x * y,
           ast.Div: lambda x, y: div(x, y, "/"), ast.FloorDiv: lambda x, y: div(x, y, "//"), ast.Mod: lambda x, y: div(x, y, "%"),
           ast.Pow: lambda x, y: x ** y if isinstance(x, int) and isinstance(y, int) and y >= 0 else float(x) ** float(y)}.get(op)
      if f:
        return each(f, a, b)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in CALC_FUNCS and not n.keywords:
      name, args = n.func.id, [ev(a) for a in n.args]
      if name in REDUCE_FUNCS:
        if len(args) != 1:
          raise ValueError(f"{name}(): one value")
        return REDUCE_FUNCS[name](args[0] if isinstance(args[0], list) else [args[0]])
      if name in ("min", "max"):
        f = min if name == "min" else max
        if len(args) == 1:
          return f(args[0]) if isinstance(args[0], list) else args[0]
        return each(lambda *xs: f(xs), *args)
      try:
        return each(PART_FUNCS[name], *args)
      except (TypeError, ValueError) as e:
        raise ValueError(f"{name}(): {e}") from None
    raise ValueError("only values, numbers, grids (2x2x1), + - * / // % **, ( ), x[0] and "
                     f"{', '.join(sorted(CALC_FUNCS))}")
  try:
    return ev(tree)
  except (OverflowError, ZeroDivisionError) as e:
    raise ValueError(str(e)) from None


def check_calc(expr: str, where: str):
  """An expression of values (calc) checked for what it is made of (its names: 1s; dividing, grids of other sizes: not
  known yet)."""
  try:
    calc(expr, {n: 1 for n in calc_names(expr)})
  except UnknownName:
    pass
  except ValueError as e:
    if not re.search(r"divi|grids of|part\(s\)", str(e)):
      raise ValueError(f"{where} = {expr}: {e}") from None


def computed_order(d: dict, taken: set, where: str) -> dict:
  """[computed] of a study (NAME = "expression"), checked, in the order they are worked out (one may use another)."""
  if not isinstance(d, dict):
    raise ValueError(f"{where}: [computed]: NAME = \"expression\" (e.g. ranks_grid = \"nodes_grid * node_ranks\")")
  deps = {}
  for k, expr in d.items():
    w = f"{where}: computed value {k}"
    if not re.fullmatch(r"[A-Za-z_]\w*", k):
      raise ValueError(f"{w}: a name (letters, digits, _; not first a digit)")
    if k in taken:
      raise ValueError(f"{w}: the name of a value of What varies: rename one")
    if not isinstance(expr, (str, int, float)) or isinstance(expr, bool) or not str(expr).strip():
      raise ValueError(f"{w}: an expression (e.g. \"nodes_grid * node_ranks\")")
    check_calc(str(expr), w)  # (checked: what it may hold)
    deps[k] = [n for n in calc_names(str(expr)) if n in d]
    if k in deps[k]:
      raise ValueError(f"{w} = {expr}: uses itself")
  out, todo = {}, dict(deps)
  while todo:
    ready = [k for k, ds in todo.items() if all(x in out for x in ds)]
    if not ready:
      raise ValueError(f"{where}: computed values {', '.join(todo)}: each needs another (a cycle)")
    for k in ready:
      out[k] = str(d[k]).strip()
      del todo[k]
  return out


def expr_value(expr: str, values: dict, where: str, lenient=False) -> str | None:
  """{a[0] * b[0]}: its value, as a text (a whole number without .0, a grid 2x3x4). None: not one (no value of the run
  in it: e.g. {x-y} of a text), or (lenient) one that cannot be worked out yet."""
  names = EXPR_NAME.findall(expr)
  if not any(n in values for n, _ in names) and not any(i for _, i in names):
    return None
  try:
    return grid_text(calc(expr, values))
  except ValueError as e:
    if lenient:
      return None
    raise ValueError(f"{where}: {{{expr.strip()}}}: {e}") from None


def parse_expr(expr, where: str) -> ast.Expression:
  """A derived column's expression, checked: numbers, names, + - * / // % **, ( ), x[0] and the functions of
  DERIVE_FUNCS (nothing else of Python)."""
  try:
    tree = ast.parse(str(expr).strip(), mode="eval")
  except SyntaxError as e:
    raise ValueError(f"{where}: {str(expr).strip()!r}: {e.msg}") from None
  allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load, ast.Call, ast.Subscript, ast.Add,
             ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd)
  for n in ast.walk(tree):
    bad = not isinstance(n, allowed)
    bad = bad or (isinstance(n, ast.Constant) and (isinstance(n.value, bool) or not isinstance(n.value, (int, float))))
    bad = bad or (isinstance(n, ast.Call) and (not isinstance(n.func, ast.Name) or n.func.id not in DERIVE_FUNCS or n.keywords))
    if bad:
      raise ValueError(f"{where}: {str(expr).strip()!r}: only numbers, names, + - * / // % **, ( ), x[0] and "
                       f"{', '.join(DERIVE_FUNCS)}")
  return tree


def number_of(v, name):
  """A value of a derived column's: a number, or a list (taken with "all"; a grid, 16x16x8: its parts, 16, 16, 8)."""
  if isinstance(v, bool):
    raise ValueError(f"{name} is not a number")
  if isinstance(v, (int, float)):
    return v
  if isinstance(v, list):
    return [number_of(x, name) for x in v]
  if GRID_FULL.fullmatch(str(v).strip()):
    return [number(x, name) for x in str(v).strip().split("x")]
  try:
    return float(str(v))
  except ValueError:
    raise ValueError(f"{name} = {v!r} is not a number") from None


def eval_expr(tree: ast.Expression, env: dict):
  """The value of a checked expression (parse_expr) with the names of env."""
  def ev(n):
    if isinstance(n, ast.Expression):
      return ev(n.body)
    if isinstance(n, ast.Constant):
      return n.value
    if isinstance(n, ast.Name):
      if n.id not in env:
        raise ValueError(f"no {n.id} (in this run)")
      return number_of(env[n.id], n.id)
    if isinstance(n, ast.UnaryOp):
      v = ev(n.operand)
      return -v if isinstance(n.op, ast.USub) else v
    if isinstance(n, ast.Subscript):
      v, i = ev(n.value), ev(n.slice)
      if not isinstance(v, list) or not isinstance(i, int) or not -len(v) <= i < len(v):
        raise ValueError("[i]: of a list (a value taken with \"all\") or a grid (16x16x8), within it")
      return v[i]
    if isinstance(n, ast.Call):
      args = [ev(a) for a in n.args]
      try:
        return DERIVE_FUNCS[n.func.id](*args)
      except (TypeError, ValueError, ZeroDivisionError) as e:
        raise ValueError(f"{n.func.id}(): {e}") from None
    a, b = ev(n.left), ev(n.right)
    if isinstance(a, list) or isinstance(b, list):
      raise ValueError("arithmetic on a list (a value taken with \"all\") or a grid (16x16x8): prod(x), mean(x), sum(x), x[0] …")
    try:
      op = type(n.op)
      if op is ast.Pow:
        return float(a) ** float(b)
      return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b,
              ast.FloorDiv: lambda: a // b, ast.Mod: lambda: a % b}[op]()
    except ZeroDivisionError:
      raise ValueError("division by zero") from None
  return ev(tree)


def check_derive(rows, where: str) -> list[dict]:
  """[[derive]]: columns worked out of a run's values: name, expr (parse_expr), unit, code (of that code's runs only;
  a name of each code, or of a value taken of another code: one column, check_columns)."""
  if not isinstance(rows, list):
    raise ValueError(f"{where}: [[derive]] tables (name, expr)")
  out = []
  for x in rows:
    if not isinstance(x, dict) or set(x) - {"name", "expr", "unit", "show", "code"} or not str(x.get("name") or "").strip() or not str(x.get("expr") or "").strip():
      raise ValueError(f"{where}: each derived column needs a name and an expression: {x}")
    n = str(x["name"]).strip()
    if not re.fullmatch(r"[A-Za-z_]\w*", n):
      raise ValueError(f"{where}: derived column {n!r}: a name (letters, digits, _)")
    check_calc(str(x["expr"]), f"{where}: derived column {n}")
    for k in ("unit", "show"):
      if k in x and (not isinstance(x[k], str) or "\n" in x[k]):
        raise ValueError(f"{where}: derived column {n}: {k} = a text (e.g. \"GFlop/s\")")
    if unit_factor(x.get("unit"), x.get("show")) is None:
      raise ValueError(f"{where}: derived column {n}: its unit {x['unit'].strip()} cannot be converted into {x['show'].strip()} (in the "
                       "results): not the same kind (s, ms, µs, min, h; GB/s, MiB/s; GFlop/s …), or one not known")
    if "code" in x and not isinstance(x["code"], str):
      raise ValueError(f"{where}: derived column {n}: code = the code whose runs it is of (a text)")
    out.append({"name": n, "expr": str(x["expr"]).strip(), **{k: x[k].strip() for k in ("unit", "show") if str(x.get(k) or "").strip()},
                **({"code": x["code"].strip()} if str(x.get("code") or "").strip() else {})})
  return out


def derive_values(derive: list, env: dict) -> tuple[dict, list[str]]:
  """({column: value}, problems): the derived columns of a run, one after another (a later one can use an earlier):
  the arithmetic of placeholders (calc: a grid, 16x16x8, part by part; prod, sum, min, max …; a value taken with
  "all" is a list, as a grid), / as usual. One of a code (code = …): of that code's runs only. Its value (in its unit)
  converted into the unit it shows (show), under its column (col_of); a later one uses it by its name."""
  env, out, problems = dict(env), {}, []
  for x in derive:
    if x.get("code") and env.get("code", x["code"]) != x["code"]:  # (of another code's runs)
      continue
    try:
      v = calc(x["expr"], env, exact=False)
    except UnknownName as e:
      problems.append(f"{x['name']}: no {e.name} (in this run)")
      continue
    except (ValueError, OverflowError) as e:
      problems.append(f"{x['name']}: {e}")
      continue
    if isinstance(v, float):
      v = float(f"{v:.12g}")
    if isinstance(v, list) and not any(isinstance(env.get(n), list) for n in calc_names(x["expr"])):
      v = grid_text(v)  # (of grids, 16x16 * 2: a grid, 32x32, as a placeholder gives; of a list taken with "all": a list)
    k = unit_factor(x.get("unit"), x.get("show"))
    if k not in (1.0, None) and isinstance(v, (int, float)) and not isinstance(v, bool):  # (e.g. µs, shown in s: × 1e-06)
      v = float(f"{v * k:.12g}")
    env[x["name"]] = out[col_of(x)] = v
  return out, problems


def row_env(values: dict, metrics: dict, run: dict) -> dict:
  """The names a derived column can use: the run's values, the values taken, its repeat, elapsed_s, node_hours
  and nodes (unless a value has the name); a value taken whose name is in several units (NAME [UNIT]) by its name too
  (a run has one of them: its code's)."""
  env = {k: v for k, v in (("repeat", run.get("rep")), ("elapsed_s", run.get("elapsed")),
                           ("node_hours", run.get("node_hours")), ("nodes", run.get("nnodes"))) if v is not None}
  split = {m[1]: v for k, v in metrics.items() if (m := SPLIT_COL.fullmatch(k))}
  return {**env, **values, **split, **metrics}
