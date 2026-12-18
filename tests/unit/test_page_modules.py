"""The page's modules (static/js) as a whole: imports resolve, every export is used, no name at the top level of two
modules, every name declared, no import assigned, side effects only in wire functions; index.html links what is
there; the package data takes every static file. (Each module's syntax: test_page_script.)"""

import posixpath
import re
import tomllib
import unittest
from fnmatch import fnmatchcase

from tests import jsscan
from tests.support import REPO, SRC

STATIC = SRC / "shipyard" / "static"
JS = STATIC / "js"
MAIN = "main.js"  # (the module index.html loads: it wires the page up)
CLASSIC = "theme0.js"  # (no module: a classic script in the head, before the stylesheets; its own work when loaded)
# the language's and the browser's globals the page uses
GLOBALS = frozenset({
  "AbortController", "Array", "Blob", "Boolean", "CSS", "Date", "Error", "Event", "EventSource", "Image", "Infinity", "Int32Array", "Intl",
  "JSON", "Map", "Math", "MutationObserver", "Number", "Object", "Promise", "RegExp", "ResizeObserver", "Set", "String", "Uint8Array",
  "URL", "URLSearchParams", "clearInterval", "clearTimeout", "confirm", "decodeURIComponent", "document", "encodeURIComponent", "fetch",
  "getComputedStyle", "history", "innerHeight", "innerWidth", "isFinite", "isNaN", "localStorage", "location",
  "matchMedia", "navigator", "parseFloat", "parseInt", "queueMicrotask", "requestAnimationFrame", "sessionStorage",
  "setInterval", "setTimeout", "undefined", "WeakMap", "WeakSet", "window"})
# what only a wire function (or MAIN) may do when a module is loaded: listen, observe, poll, touch the DOM
SIDE_EFFECTS = {"addEventListener", "observe", "setInterval", "onclick", "document", "$"}  # ($: called)


def load_time(toks):
  """For each token: whether it runs when the module is loaded (not in the body of a function, arrow or method)."""
  inside = [False] * len(toks)
  for i, t in enumerate(toks):
    body = None
    if t.kind == "id" and t.text == "function" or jsscan.is_method(toks, i):
      j = next((k for k in range(i + 1, len(toks)) if toks[k].text == "("), None)
      if j is not None and j in toks.pairs and toks.at(toks.pairs[j] + 1).text == "{":
        body = (j, toks.pairs[toks.pairs[j] + 1])  # (its parameters' defaults too)
    elif t.kind == "punct" and t.text == "=>":
      start = toks.pairs.get(i - 1, i) if toks.at(i - 1).text == ")" else i
      body = (start, toks.pairs[i + 1]) if toks.at(i + 1).text == "{" else (start, jsscan.skip_expr(toks, i + 1))
    if body:
      inside[body[0]:body[1] + 1] = [True] * (body[1] + 1 - body[0])
  return [not x for x in inside]


class PageModulesTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.toks = {p.relative_to(JS).as_posix(): jsscan.scan(p.read_text(encoding="utf-8")) for p in sorted(JS.rglob("*.js"))
                if p.name != CLASSIC}
    cls.imports = {m: jsscan.imports(t) for m, t in cls.toks.items()}
    cls.exports = {m: jsscan.exports(t) for m, t in cls.toks.items()}

  def resolve(self, mod, source):
    return posixpath.normpath(posixpath.join(posixpath.dirname(mod), source))

  def test_main_there(self):
    self.assertIn(MAIN, self.toks)

  def test_imports_resolve(self):
    """import {a, b} from './x.js' only: relative, .js, the file there and exporting each name; one line a source."""
    for m, imps in self.imports.items():
      for name, source, line in imps:
        with self.subTest(module=m, line=line, name=name, source=source):
          self.assertNotEqual(name, "*", "only named imports (import {a, b} from './x.js')")
          self.assertRegex(source, r"^\.\.?/.*\.js$", "a relative path, ending in .js")
          there = self.resolve(m, source)
          self.assertIn(there, self.toks, f"{there}: no such module")
          self.assertIn(name, {n for n, _ in self.exports[there]}, f"{there} does not export {name}")
      lines = {}
      for _, source, line in imps:
        lines.setdefault(self.resolve(m, source), set()).add(line)
      with self.subTest(module=m):
        self.assertEqual({s: ls for s, ls in lines.items() if len(ls) > 1}, {}, "one import line a source module")

  def test_exports_used(self):
    """Each export imported by another module (wire functions by MAIN), or read by the e2e tests (shipyard.NAME)."""
    imported = {(self.resolve(m, s), n) for m, imps in self.imports.items() for n, s, _ in imps}
    by_main = {(self.resolve(MAIN, s), n) for n, s, _ in self.imports[MAIN]}
    tests = {n for p in (REPO / "tests" / "e2e").glob("*.py") for n in re.findall(r"\bshipyard\.(\w+)", p.read_text())}
    for m, exps in self.exports.items():
      for name, line in exps:
        with self.subTest(module=m, line=line, name=name):
          self.assertNotEqual(name, "*", "exports as export function/const/let only (no lists, no default)")
          if name.startswith("wire"):
            self.assertIn((m, name), by_main, f"{name}: not called by {MAIN}")
          else:
            self.assertTrue((m, name) in imported or name in tests, f"{name}: exported, imported nowhere")

  def test_top_level_names_unique(self):
    where = {}
    for m, t in self.toks.items():
      for s in jsscan.statements(t):
        for n in jsscan.top_names(s):
          where.setdefault(n, []).append(m)
    self.assertEqual({n: ms for n, ms in where.items() if len(ms) > 1}, {}, "a name at the top level of several modules")

  def test_names_declared(self):
    """Each name a module uses: declared in it (any scope), imported, or one of GLOBALS."""
    for m, t in self.toks.items():
      known = jsscan.declared(t) | {n for n, _, _ in self.imports[m]} | GLOBALS
      with self.subTest(module=m):
        self.assertEqual(sorted({(n, line) for n, line, _ in jsscan.refs(t) if n not in known}), [],
                         "names neither declared, imported nor a global (name, line)")

  def test_no_assignment_to_imports(self):
    """(A TypeError, and only when it runs: a shared variable is a property of app.) A local of the name may be."""
    for m, t in self.toks.items():
      imported, local = {n for n, _, _ in self.imports[m]}, jsscan.declared(t)
      with self.subTest(module=m):
        self.assertEqual([(n, line) for n, line, i in jsscan.refs(t) if n in imported and n not in local
                          and jsscan.assigned(t, i)], [], "imports assigned (name, line)")

  def test_side_effects_only_in_wire(self):
    """Outside MAIN a module's top level only declares and sets up its own state: listeners, observers, timers and
    the DOM in its wire functions, which MAIN calls in the page's order."""
    for m, t in self.toks.items():
      if m == MAIN:
        continue
      now = load_time(t)
      with self.subTest(module=m):
        self.assertEqual([(x.text, x.line) for i, x in enumerate(t) if now[i] and x.kind == "id" and x.text in SIDE_EFFECTS
                          and (x.text != "$" or t.at(i + 1).text == "(")], [], "side effects when the module is loaded (name, line)")

  def test_danger_buttons(self):
    """Every button that deletes, or opens the dialog that does, is of class danger (the red one)."""
    marks = ('data-cfg="delete"', 'data-cfg="orphans"', 'data-clean="remove"', "data-sdelete", "data-ddel", "data-stdel", "data-shdel",
             "data-dforget", 'data-run="reset1"', 'data-run="delbatch"')
    seen = set()
    for p in sorted(JS.rglob("*.js")):
      for tag in re.findall(r"<button\b.*?</button>", p.read_text(encoding="utf-8"), re.S):
        for m in (m for m in marks if m in tag):
          seen.add(m)
          with self.subTest(module=p.relative_to(JS).as_posix(), button=m):
            self.assertRegex(tag, r'^[^`]*?\bclass="[^"]*\bdanger\b')
    self.assertEqual(seen, set(marks))

  def test_hrefless_links_activatable(self):
    """Every <a> without href in the page's HTML is reached and pressed by keyboard (asBtn, foldBtn of lib/util.js, as
    written in a plain string, or a tab); no module that takes these has a local of the name over them."""
    ok, n = re.compile(r'\bhref=|\$\{(asBtn|foldBtn)\(|role="button" tabindex="0"|role="tab"'), 0
    for m, t in self.toks.items():
      src = (JS / m).read_text(encoding="utf-8")
      for line, tag, quote in jsscan.tags(src, t, "a"):
        n += 1
        with self.subTest(module=m, line=line):
          self.assertRegex(tag, ok)
          self.assertFalse(quote != "`" and "${" in tag, "a ${…} in a plain string")
      taken = {"asBtn", "foldBtn", "ROW_TAB"} & {name for name, _, _ in self.imports[m]}
      with self.subTest(module=m):
        self.assertEqual(taken & jsscan.declared(t), set())
    self.assertGreater(n, 100)

  def test_no_glyph_buttons(self):
    """No button that is only a ✕ typed in: closeBtn (lib/util.js), an icon with a name."""
    for p in sorted(JS.rglob("*.js")):
      with self.subTest(module=p.relative_to(JS).as_posix()):
        self.assertEqual(re.findall(r">\s*[✕✖×]\s*</button>", p.read_text(encoding="utf-8")), [])

  def test_no_smooth_scrolls(self):
    """A smooth scroll only by motion() (lib/reveal.js: none where the system asks for less motion)."""
    for p in sorted(JS.rglob("*.js")):
      m = p.relative_to(JS).as_posix()
      with self.subTest(module=m):
        self.assertEqual(len(re.findall(r"""['"`]smooth['"`]""", p.read_text(encoding="utf-8"))), int(m == "lib/reveal.js"))

  def test_index_references(self):
    """index.html: each /static/{{v}}/ file there, every stylesheet linked, the one script MAIN as a module; before
    the stylesheets CLASSIC (the theme before the first paint), neither async nor deferred."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    refs = re.findall(r'"/static/\{\{v\}\}/([^"]+)"', html)
    for r in refs:
      with self.subTest(ref=r):
        self.assertTrue((STATIC / r).is_file(), f"{r}: no such file")
    self.assertEqual(sorted(r for r in refs if r.endswith(".css")),
                     sorted(p.relative_to(STATIC).as_posix() for p in (STATIC / "css").glob("*.css")))
    self.assertEqual(re.findall(r"<script[^>]*>", html), [f'<script src="/static/{{{{v}}}}/js/{CLASSIC}">',
                                                          f'<script type="module" src="/static/{{{{v}}}}/js/{MAIN}">'])
    self.assertLess(html.index(CLASSIC), html.index('rel="stylesheet"'))
    self.assertEqual(jsscan.imports(jsscan.scan((JS / CLASSIC).read_text(encoding="utf-8"))), [])

  def test_package_data_covers_static(self):
    """(CI installs editable: a file the patterns miss would be missing only from a wheel.)"""
    with open(REPO / "pyproject.toml", "rb") as f:
      pats = [p.split("/") for p in tomllib.load(f)["tool"]["setuptools"]["package-data"]["shipyard"]]
    for p in sorted(STATIC.rglob("*")):
      if p.is_file() and "__pycache__" not in p.parts:
        r = p.relative_to(SRC / "shipyard").as_posix()
        with self.subTest(file=r):
          parts = r.split("/")
          self.assertTrue(any(len(x) == len(parts) and all(map(fnmatchcase, parts, x)) for x in pats),
                          f"{r}: no pattern of [tool.setuptools.package-data] takes it")


if __name__ == "__main__":
  unittest.main()
