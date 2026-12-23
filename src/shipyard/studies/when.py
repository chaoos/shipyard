"""The condition of an output file (when = "code == kronos and nodes > 10"): of which runs' points it is copied back.
Of a point: True, False, or None (a name it reads is not known of that run: the file is expected, never missing)."""

from __future__ import annotations
import ast
import operator
import re

from ..params import value_text
from .exprs import Calc, GRID_FULL, GRID_LIT, UnknownName, grid_text
from .values import number
from .script import resources_of

QUOTED = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'')
ONE_EQ = re.compile(r"(?<![=!<>])=(?!=)")  # (= is ==)
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
OWN = ("code", "variant", "branch", "machine", "target", "env", "nodes", "ntasks", "repeat")  # (a run's own names; a value of the study's name wins)
TEXTS = {"code", "variant", "branch", "machine", "target", "env"}  # (no order: < of them is an error)
ORDER = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}
QUOTE_HINT = 'a text with -, /, :, % or spaces in quotes (env == "prgenv-gnu/25.07")'
EXAMPLE = "e.g. code == kronos and nodes > 10"


class WhenError(ValueError):
  """A condition that cannot be worked out for a point (a division by zero, a part that is not there): the file is
  expected there, and a warning says why."""


def typed(v):
  """A value as a condition compares it: a number, a grid (a list of numbers: 8x8x8x8), else its text."""
  if isinstance(v, bool):
    return value_text(v)
  if isinstance(v, (int, float)):
    return v
  if isinstance(v, (list, tuple)):
    t = [typed(x) for x in v]
    return (t if len(t) > 1 else t[0]) if t and all(isinstance(x, (int, float)) for x in t) else value_text(v)
  t = str(v).strip()
  if NUMBER.fullmatch(t):
    x = float(t)
    return int(x) if x.is_integer() and abs(x) < 1e18 else x
  if GRID_FULL.fullmatch(t):
    return [typed(x) for x in t.split("x")]
  return str(v)


def as_text(v) -> str:
  return v if isinstance(v, str) else grid_text(v)


def same(a, b) -> bool:
  """Numbers as numbers, grids whole, the rest as texts."""
  num = lambda x: isinstance(x, (int, float))  # noqa: E731
  if num(a) and num(b) or isinstance(a, list) and isinstance(b, list):
    return a == b
  return as_text(a) == as_text(b)


class When:
  """A condition (when = …) of the names a run's point has (when_env): and, or, not, ( ), = == != < > <= >= (chains too),
  in [1, 2], not in (…); on each side the arithmetic of the placeholders (/ as usual); {nodes}: the name. A word that is
  no name: a text, only as a whole side of =, != or in a list, opposite a name. names: those there are; known: {name:
  (what it is, {its word (an id or title): its id})} of those whose texts must be one of them (code, machine, target).
  test(env) -> True, False or None (a name not known of that run); WhenError: it cannot be worked out there. lax: one of
  those that is none of them (renamed in the configuration) is no ValueError but said in gone, and test() is None then
  (nothing worked out of it)."""

  def __init__(self, text: str, names, known: dict | None = None, where="when", lax=False):
    self.text, self.where, self.known, self.lax, self.gone = str(text).strip(), where, known or {}, lax, []
    self.all = set(names) | set(OWN)
    if not self.text:
      raise self.bad(f"a condition ({EXAMPLE})")
    parts = re.split(f"({QUOTED.pattern})", self.text)  # (outside the quotes: {x} is x, = is ==, a grid a name of its own)
    out, self.lits = [], {}
    for i, p in enumerate(parts):
      if i % 2:
        out.append(p)
        continue
      if re.search(r"""['"]""", p):
        raise self.bad("a text not ended (its quote)")
      out.append(GRID_LIT.sub(self.lit, ONE_EQ.sub("==", re.sub(r"\{([^{}]*)\}", r"(\1)", p))))
    try:
      self.tree = ast.parse("".join(out).strip(), mode="eval")
    except SyntaxError as e:
      raise self.bad(f"{e.msg}" + (f" ({QUOTE_HINT})" if re.search(r"[-/:%]", QUOTED.sub("", self.text)) else "")) from None
    self.words, self.names = {}, []  # (id of a node: the text it stands for; the names it reads)
    self.cond(self.tree.body)

  def lit(self, m) -> str:
    k = f"_grid{len(self.lits)}_"
    self.lits[k] = [number(x, m[0]) for x in m[0].split("x")]
    return k

  def bad(self, why) -> ValueError:
    return ValueError(f"{self.where} = {self.text!r}: {why}")

  # checked once
  def cond(self, n):
    if isinstance(n, ast.BoolOp):
      for x in n.values:
        self.cond(x)
    elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
      self.cond(n.operand)
    elif isinstance(n, ast.Compare):
      sides = [n.left, *n.comparators]
      for k, op in enumerate(n.ops):
        a, b = sides[k], sides[k + 1]
        if isinstance(op, (ast.In, ast.NotIn)):
          if not isinstance(b, (ast.List, ast.Tuple)) or not b.elts:
            raise self.bad(f"in: a list of what it may be ({ast.unparse(a)} in [1, 2])")
          for x in b.elts:
            self.side(x, a, True)
          self.side(a, None, False)
        elif isinstance(op, (ast.Eq, ast.NotEq)):
          self.side(a, b, True)
          self.side(b, a, True)
        elif type(op) in ORDER:
          for x in (a, b):
            if isinstance(x, ast.Name) and x.id not in self.all and x.id not in self.lits:
              raise self.unknown(x.id)
            if self.is_text(x):
              raise self.bad(f"{self.shown(a)} {self.op_text(op)} {self.shown(b)}: a text or a grid has no order (< > <= >= compare "
                             "numbers: prod(lattice) < …)")
            self.side(x, None, False)
        else:
          raise self.bad(f"only = == != < > <= >=, in, not in ({EXAMPLE})")
    else:
      raise self.bad(f"{self.shown(n)} is no yes or no ({EXAMPLE})")

  @staticmethod
  def op_text(op) -> str:
    return {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}[type(op)]

  def shown(self, n) -> str:
    t = ast.unparse(n)
    for k, v in self.lits.items():
      t = t.replace(k, grid_text(v))
    return t

  def is_text(self, n) -> bool:
    """Whether a side is a text (one written in, a name of a text) or a grid written in: no order."""
    return (isinstance(n, ast.Constant) and isinstance(n.value, str) or isinstance(n, ast.Name) and (n.id in self.lits or n.id in TEXTS)
            or isinstance(n, (ast.List, ast.Tuple)))

  def side(self, n, other, word_ok):
    """One side of a comparison checked: a word (no name) a text only where word_ok, opposite a name (other)."""
    name = other.id if isinstance(other, ast.Name) and other.id in self.all and other.id not in self.lits else None
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
      if not word_ok:
        raise self.bad(f"{n.value!r}: a text, compared with = != or in only")
      self.words[id(n)] = self.of_known(name, n.value)
      return
    if isinstance(n, ast.Name) and n.id not in self.all and n.id not in self.lits:
      if not (word_ok and name):
        raise self.unknown(n.id)
      self.words[id(n)] = self.of_known(name, n.id)
      return
    if isinstance(n, ast.Constant) and (isinstance(n.value, bool) or not isinstance(n.value, (int, float))):
      raise self.bad(f"{self.shown(n)}: only names, numbers, grids (8x8x8x8), texts and their arithmetic ({EXAMPLE})")
    for x in ast.walk(n):  # (arithmetic: its names; checked as calc checks it)
      if isinstance(x, (ast.Compare, ast.BoolOp, ast.List, ast.Tuple)) or isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.Not):
        raise self.bad(f"{self.shown(n)}: a yes or no where a value is compared (( ) around it?)")
      if isinstance(x, ast.Constant) and isinstance(x.value, str):
        raise self.bad(f"{self.shown(n)}: arithmetic of a text")
    funcs = {id(c.func) for c in ast.walk(n) if isinstance(c, ast.Call)}
    for x in ast.walk(n):
      if isinstance(x, ast.Name) and id(x) not in funcs and x.id not in self.lits:
        if x.id not in self.all:
          raise self.unknown(x.id)
        if x.id not in self.names:
          self.names.append(x.id)
    try:
      Calc({k: 1 for k in self.all}, self.lits, exact=False).value(n)
    except UnknownName as e:
      raise self.unknown(e.name) from None
    except ValueError as e:
      if not re.search(r"divi|grids of|part\(s\)|not a number", str(e)):
        raise self.bad(f"{self.shown(n)}: {e}") from None

  def of_known(self, name, word) -> str:
    """A text opposite a name whose texts are ids (code, machine, target): its id, by id or title."""
    if name not in self.known:
      return word
    what, ids = self.known[name]
    hit = ids.get(word) or next((i for w, i in ids.items() if w.casefold() == word.casefold()), None)
    if hit is None:
      e = self.bad(f"{what} {word!r} is not one of the study's ({', '.join(dict.fromkeys(ids.values()))}): renamed?")
      if not self.lax:
        raise e
      self.gone.append(str(e))
      return word
    return hit

  def unknown(self, w) -> ValueError:
    return self.bad(f"{w}: no name of a run's (the names: {', '.join(sorted(self.all))}); a word that is none is a text only opposite a "
                    f"name (code == kronos, code in [kronos, tmlqcd]), {QUOTE_HINT}")

  # of a point
  def test(self, env: dict) -> bool | None:
    """Whether a point (its names: when_env) has the file: True, False, None (not known of that run; a code or machine
    named that is not there: of none)."""
    return None if self.gone else self.ev(self.tree.body, env)

  def ev(self, n, env):
    if isinstance(n, ast.BoolOp):
      vs, stop = [], isinstance(n.op, ast.Or)  # (and: False wins, or: True; else one not known: not known)
      for x in n.values:
        v = self.ev(x, env)
        if v is stop:
          return stop
        vs.append(v)
      return None if None in vs else not stop
    if isinstance(n, ast.UnaryOp):
      v = self.ev(n.operand, env)
      return None if v is None else not v
    sides = [n.left, *n.comparators]
    vals = {}

    def val(k):
      if k not in vals:
        vals[k] = self.value(sides[k], env)
      return vals[k]
    out = True
    for k, op in enumerate(n.ops):
      if isinstance(op, (ast.In, ast.NotIn)):
        a = val(k)
        items = [self.value(x, env) for x in sides[k + 1].elts]
        hit = None if a is None else True if any(same(a, x) for x in items if x is not None) else None if None in items else False
        r = None if hit is None else hit != isinstance(op, ast.NotIn)
      else:
        a, b = val(k), val(k + 1)
        if a is None or b is None:
          r = None
        elif isinstance(op, (ast.Eq, ast.NotEq)):
          r = same(a, b) != isinstance(op, ast.NotEq)
        else:
          if not all(isinstance(x, (int, float)) for x in (a, b)):
            raise WhenError(f"{self.where} = {self.text!r}: {as_text(a)} {self.op_text(op)} {as_text(b)}: < > <= >= compare numbers")
          r = ORDER[type(op)](a, b)
      if r is False:
        return False
      if r is None:
        out = None
    return out

  def value(self, n, env):
    """A side's value at a point: a text, a number, a grid; None: a name it reads is not known there."""
    if id(n) in self.words:
      return self.words[id(n)]
    if isinstance(n, ast.Name) and n.id not in self.lits:
      v = env.get(n.id)
      return None if v is None else typed(v)
    try:
      return Calc({k: v for k, v in env.items() if v is not None}, self.lits, exact=False).value(n)
    except UnknownName:
      return None
    except ValueError as e:
      raise WhenError(f"{self.where} = {self.text!r}: {self.shown(n)}: {e}") from None


def when_env(values: dict, code=None, variant=None, branch=None, target=None, res=None, repeat=None) -> dict:
  """The names a condition reads of a run's point: its values (and computed ones), code, variant, branch, target
  (MACHINE%ENV), machine, env, nodes and ntasks (res: of the job), repeat; a value of the study of the same name wins.
  One not known: not there."""
  m, _, e = str(target or "").partition("%")
  res = res or {}
  num = lambda x: x if isinstance(x, (int, float)) and not isinstance(x, bool) or NUMBER.fullmatch(str(x).strip()) else None  # noqa: E731
  own = {"code": code, "variant": variant, "branch": branch, "target": target, "machine": m, "env": e, "nodes": num(res.get("nodes")),
         "ntasks": num(res.get("ntasks")), "repeat": repeat}
  return {**{k: v for k, v in own.items() if v not in (None, "")}, **{k: v for k, v in values.items() if v is not None}}


def run_res(run_env: dict) -> dict:
  """{nodes, ntasks} of a run as it was submitted (run_env: its "res"; a run of before: its sbatch options; else {})."""
  if isinstance(run_env.get("res"), dict):
    return run_env["res"]
  opts = run_env.get("sbatch")
  if not opts or not isinstance(opts, list):
    return {}
  r = resources_of(opts)
  return {"nodes": r["nodes"], **({"ntasks": r["ntasks"]} if r.get("ntasks_from") else {})}
