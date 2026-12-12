"""The layout of src/shipyard: no source file over 1000 lines (those still to split capped in OVER), every name
defined, relative imports resolve (also those inside functions), no name in two of the Yard's parts."""

import ast
import builtins
import collections
import importlib
import importlib.util
import unittest

from tests.support import SRC

PKG = SRC / "shipyard"
MAX = 1000
KINDS = {".py", ".js", ".mjs", ".css", ".html"}
# the files still over MAX (paths under src/shipyard), each with a cap that may only go down; the commit that
# splits one removes its entry (or renames it, for a file moved into a package first)
OVER = {"studies.py": 4415, "runs.py": 4259, "cli.py": 1177, "buildsys/__init__.py": 1032, "jobs.py": 1016,
        "shipyard.html": 9495}
# names a module has without binding them
MODULE_NAMES = {"__file__", "__name__", "__doc__", "__path__", "__spec__", "__package__", "__loader__",
                "__builtins__", "__class__"}


def sources(kinds):
  """The files under src/shipyard with these suffixes, __pycache__ skipped."""
  return sorted(p for p in PKG.rglob("*") if p.is_file() and p.suffix in kinds and "__pycache__" not in p.parts)


def rel(p):
  return p.relative_to(PKG).as_posix()


def lines(p):
  return len(p.read_text(encoding="utf-8").splitlines())


def module_of(p):
  """The module's dotted name and its package (the module itself for an __init__.py)."""
  parts = list(p.relative_to(SRC).with_suffix("").parts)
  if parts[-1] == "__init__":
    name = ".".join(parts[:-1])
    return name, name
  return ".".join(parts), ".".join(parts[:-1])


def bound(tree):
  """Every name the module binds somewhere (any scope): assigned, deleted, def/class, argument, import, except,
  match, global/nonlocal."""
  names = set()
  for x in ast.walk(tree):
    if isinstance(x, ast.Name) and isinstance(x.ctx, (ast.Store, ast.Del)):
      names.add(x.id)
    elif isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
      names.add(x.name)
    elif isinstance(x, ast.arg):
      names.add(x.arg)
    elif isinstance(x, (ast.Import, ast.ImportFrom)):
      names.update((a.asname or a.name).split(".")[0] for a in x.names)
    elif isinstance(x, ast.ExceptHandler) and x.name:
      names.add(x.name)
    elif isinstance(x, (ast.MatchAs, ast.MatchStar)) and x.name:
      names.add(x.name)
    elif isinstance(x, ast.MatchMapping) and x.rest:
      names.add(x.rest)
    elif isinstance(x, (ast.Global, ast.Nonlocal)):
      names.update(x.names)
  return names


class LayoutTest(unittest.TestCase):
  def test_source_files_short(self):
    for p in sources(KINDS):
      n = lines(p)
      with self.subTest(file=rel(p), lines=n):
        if rel(p) in OVER:
          self.assertLessEqual(n, OVER[rel(p)], f"{rel(p)}: over its cap in OVER (caps only go down)")
        else:
          self.assertLessEqual(n, MAX, f"{rel(p)}: {n} lines, over {MAX}")

  def test_over_still_long(self):
    for name in OVER:
      p = PKG / name
      with self.subTest(file=name):
        self.assertTrue(p.is_file(), f"{name} is gone: remove it from OVER (or rename it)")
        self.assertGreater(lines(p), MAX, f"{name} is at most {MAX} lines now: remove it from OVER")

  def test_names_defined(self):
    known = set(dir(builtins)) | MODULE_NAMES
    for p in sources({".py"}):
      tree = ast.parse(p.read_text(encoding="utf-8"), str(p))
      have = bound(tree) | known
      missing = sorted({(x.id, x.lineno) for x in ast.walk(tree)
                        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load) and x.id not in have})
      with self.subTest(file=rel(p)):
        self.assertEqual(missing, [], f"{rel(p)}: names used but never defined (name, line)")

  def test_relative_imports_resolve(self):
    for p in sources({".py"}):
      _, package = module_of(p)
      tree = ast.parse(p.read_text(encoding="utf-8"), str(p))
      for x in ast.walk(tree):
        if not (isinstance(x, ast.ImportFrom) and x.level):
          continue
        what = "." * x.level + (x.module or "")
        with self.subTest(file=rel(p), line=x.lineno, module=what):
          base = importlib.util.resolve_name(what, package)
          mod = importlib.import_module(base)
          for a in x.names:
            if a.name == "*":
              continue
            there = hasattr(mod, a.name) or (hasattr(mod, "__path__")
                                             and importlib.util.find_spec(f"{base}.{a.name}") is not None)
            self.assertTrue(there, f"{rel(p)}:{x.lineno}: {base} has no {a.name}")

  def test_yard_parts_disjoint(self):
    from shipyard.yard import Yard
    where = collections.defaultdict(list)
    for k in Yard.__mro__[:-1]:  # Yard and its parts, not object
      for name in vars(k):
        if not (name.startswith("__") and name.endswith("__")):
          where[name].append(k.__name__)
    self.assertEqual({name: ks for name, ks in where.items() if len(ks) > 1}, {})


if __name__ == "__main__":
  unittest.main()
