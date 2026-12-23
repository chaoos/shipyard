"""A small JavaScript scanner for the checks of the page's modules (standard library only).

scan(src): its tokens (strings, comments and regex literals skipped as such; a template literal's ${…} parts are
code), each with its line and depth (the brackets open around it). statements(toks): the top-level statements;
top_names(stmt): the names one declares. declared(toks): every name declared anywhere (const/let/var with
destructuring, function and class names, parameters of functions, arrows and methods, catch; scopes not told apart).
imports(toks), exports(toks): what a module takes and gives. refs(toks): the names it uses (not after '.', not a key);
assigned(toks, i): whether one is assigned there. tags(src, toks, name): the HTML tags of that name in its strings and
templates.
"""

from __future__ import annotations
import re
from dataclasses import dataclass

ID = re.compile(r"[A-Za-z_$][\w$]*")
NUM = re.compile(r"\d[\w.]*|\.\d\w*")
PUNCT = re.compile(r">>>=|\.\.\.|===|!==|\*\*=|<<=|>>=|>>>|&&=|\|\|=|\?\?=|=>|==|!=|<=|>=|&&|\|\||\?\?|\?\.(?!\d)|\+\+|--"
                   r"|[-+*/%&|^]=|\*\*|<<|>>|[{}()\[\];,<>+\-*/%&|^!~?:=.@#]")
KEYWORDS = {"await", "break", "case", "catch", "class", "const", "continue", "debugger", "default", "delete", "do", "else",
            "export", "extends", "finally", "for", "function", "if", "import", "in", "instanceof", "let", "new", "return",
            "super", "switch", "this", "throw", "try", "typeof", "var", "void", "while", "with", "yield", "null", "true",
            "false", "async", "of", "as", "from", "get", "set", "static"}
BEFORE_EXPR = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do", "else", "yield",
               "await"}  # (a '/' after these starts a regex)
OPEN, CLOSE = {"(", "[", "{", "${"}, {")", "]", "}"}
ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "**=", "<<=", ">>=", ">>>=", "&=", "|=", "^=", "&&=", "||=", "??="}
BLOCK_HEADS = {"function", "async", "class", "try", "if", "for", "while", "switch", "{"}


@dataclass
class Tok:
  kind: str  # id, num, str (a string with its quotes, a regex '/', a template's text '`'), punct
  text: str
  line: int
  depth: int  # (a bracket: the depth outside it)
  at: tuple[int, int] = (0, 0)  # (a str: where its text is in the source, without its quotes)


class Toks(list):
  """The tokens of a source, with their brackets paired (pairs: index of one → index of the other)."""

  def __init__(self, toks):
    super().__init__(toks)
    self.pairs, stack = {}, []
    for i, t in enumerate(self):
      if t.kind == "punct" and t.text in OPEN:
        stack.append(i)
      elif t.kind == "punct" and t.text in CLOSE and stack:
        j = stack.pop()
        self.pairs[i], self.pairs[j] = j, i

  def at(self, i):
    return self[i] if 0 <= i < len(self) else Tok("", "", 0, -1)


def scan(src):
  out, tpl, depth, i, n, line = [], [], 0, 0, len(src), 1

  def add(kind, text, at, span=(0, 0)):
    out.append(Tok(kind, text, at, depth, span))

  def skip(i, end):  # (i: inside a string or template) → the index of its end (a quote, ` or ${)
    nonlocal line
    while i < n and not any(src.startswith(e, i) for e in end):
      if src[i] == "\\":
        i += 1
      line += i < n and src[i] == "\n"
      i += 1
    return i

  def template(i):  # (after ` or the } of a ${…}): its text, then ${ (code follows) or the closing `
    nonlocal depth
    at, start, i = line, i, skip(i, ("`", "${"))
    add("str", "`", at, (start, i))
    if src.startswith("${", i):
      add("punct", "${", line)
      tpl.append(depth)
      depth += 1
      return i + 2
    return i + 1

  while i < n:
    c = src[i]
    if c in " \t\r\n":
      line += c == "\n"
      i += 1
    elif src.startswith("//", i):
      j = src.find("\n", i)
      i = n if j < 0 else j
    elif src.startswith("/*", i):
      j = src.find("*/", i + 2)
      j = n if j < 0 else j + 2
      line += src.count("\n", i, j)
      i = j
    elif c in "'\"":
      at, j = line, skip(i + 1, (c,)) + 1
      add("str", src[i:j], at, (i + 1, j - 1))
      i = j
    elif c == "`":
      i = template(i + 1)
    elif c == "}" and tpl and tpl[-1] == depth - 1:  # (the end of a ${…})
      depth = tpl.pop()
      add("punct", "}", line)
      i = template(i + 1)
    elif c == "/" and regex_may_follow(out[-1] if out else None):
      j, cls = i + 1, False
      while j < n and src[j] != "\n" and (cls or src[j] != "/"):
        cls = (cls or src[j] == "[") and src[j] != "]"
        j += 1 + (src[j] == "\\")
      j += 1
      while j < n and src[j].isalpha():
        j += 1
      add("str", "/", line)
      i = j
    elif m := ID.match(src, i):
      add("id", m.group(), line)
      i = m.end()
    elif m := NUM.match(src, i):
      add("num", m.group(), line)
      i = m.end()
    else:
      m = PUNCT.match(src, i)
      t = m.group() if m else c
      depth -= t in CLOSE
      add("punct", t, line)
      depth += t in OPEN
      i += len(t)
  return Toks(out)


def regex_may_follow(prev):
  if prev is None:
    return True
  if prev.kind == "id":
    return prev.text in BEFORE_EXPR
  return prev.kind == "punct" and prev.text not in CLOSE


def statements(toks):
  """The top-level statements, each a list of tokens: one ends at ';' at depth 0, or a block statement (a function,
  try, if …) at its closing '}' unless else, catch or finally follows."""
  out, cur = [], []
  for i, t in enumerate(toks):
    cur.append(t)
    if t.depth or t.kind != "punct":
      continue
    head = cur[1].text if cur[0].text == "export" and len(cur) > 1 else cur[0].text
    if t.text == ";" or (t.text == "}" and head in BLOCK_HEADS and toks.at(i + 1).text not in ("else", "catch", "finally")):
      out.append(Toks(cur))
      cur = []
  return out + ([Toks(cur)] if cur else [])


def skip_expr(toks, i):
  """The index of the ',' or ';' that ends the expression at i, or of the bracket around it that closes."""
  d = toks.at(i).depth
  while i < len(toks) and toks[i].depth >= d and not (toks[i].depth == d and toks[i].text in (",", ";")):
    i += 1
  return i


def pattern(toks, i, names):
  """A binding pattern at i (a name, {…} or […], defaults inside): its names into names; the index after it."""
  t = toks.at(i)
  if t.kind == "id":
    names.append(t.text)
    return i + 1
  if t.text not in ("{", "[") or i not in toks.pairs:
    return i + 1
  end, i = toks.pairs[i], i + 1
  while i < end:
    if toks[i].text == ",":
      i += 1
      continue
    if toks[i].text == "...":
      i = pattern(toks, i + 1, names)
    elif t.text == "{":
      key = toks[i]
      i = toks.pairs[i] + 1 if key.text == "[" else i + 1  # (a computed key)
      if toks.at(i).text == ":":
        i = pattern(toks, i + 1, names)
      elif key.kind == "id":
        names.append(key.text)
    else:
      i = pattern(toks, i, names)
    if toks.at(i).text == "=":
      i = skip_expr(toks, i + 1)
  return end + 1


def params(toks, i, names):
  """The names of the parameters in the brackets opening at i."""
  end, i = toks.pairs.get(i, i), i + 1
  while i < end:
    i = pattern(toks, i + (toks[i].text == "..."), names)
    if toks.at(i).text == "=":
      i = skip_expr(toks, i + 1)
    i += 1  # (the ',')
  return names


def declarators(toks, i, names):
  """The names of the declarators of the const/let/var at i."""
  i += 1
  while i < len(toks):
    i = pattern(toks, i, names)
    if toks.at(i).text == "=":
      i = skip_expr(toks, i + 1)
    if toks.at(i).text != ",":
      return names
    i += 1
  return names


def declared(toks):
  """Every name declared anywhere in these tokens (scopes not told apart)."""
  names = []
  for i, t in enumerate(toks):
    prev, nxt = toks.at(i - 1), toks.at(i + 1)
    if prev.text in (".", "?."):
      continue
    if t.kind == "id" and t.text in ("const", "let", "var"):
      declarators(toks, i, names)
    elif t.kind == "id" and t.text in ("function", "class"):
      j = i + 1 + (nxt.text == "*")
      if toks.at(j).kind == "id" and toks[j].text != "extends":
        names.append(toks[j].text)
        j += 1
      if t.text == "function" and toks.at(j).text == "(":
        params(toks, j, names)
    elif t.kind == "id" and t.text == "catch" and nxt.text == "(":
      pattern(toks, i + 2, names)
    elif t.kind == "punct" and t.text == "=>":
      if prev.kind == "id":
        names.append(prev.text)
      elif prev.text == ")" and i - 1 in toks.pairs:
        params(toks, toks.pairs[i - 1], names)
    elif is_method(toks, i):
      params(toks, i + 1, names)
  return set(names)


def is_method(toks, i):
  """name(…) {…} at i: a method of an object or a class (a call is never followed by a block)."""
  t = toks[i]
  if t.kind != "id" or t.text in KEYWORDS or toks.at(i - 1).text in (".", "?.", "function") or toks.at(i + 1).text != "(":
    return False
  return toks.at(toks.pairs.get(i + 1, -2) + 1).text == "{"


def top_names(stmt):
  """The names a top-level statement declares (export or not)."""
  s = Toks(stmt[1:] if stmt and stmt[0].text == "export" else stmt)
  s = Toks(s[1:] if s and s[0].text == "async" else s)
  if s and s[0].text in ("const", "let", "var"):
    return declarators(s, 0, [])
  if s and s[0].text in ("function", "class"):
    j = 1 + (s.at(1).text == "*")
    return [s[j].text] if s.at(j).kind == "id" else []
  return []


def imports(toks):
  """[(name, source, line)] of the import statements (import {a, b} from './x.js'); ('*', …) for any other form
  (default, namespace, as, side effect only)."""
  out = []
  for s in statements(toks):
    if s[0].text != "import" or s.at(1).text in ("(", "."):
      continue
    src = s.at(len(s) - 2) if s[-1].text == ";" else s[-1]
    source = src.text[1:-1] if src.kind == "str" else ""
    if s.at(1).text != "{" or s.at(s.pairs.get(1, 0) + 1).text != "from":
      out.append(("*", source, s[0].line))
      continue
    k = 2
    while k < s.pairs[1]:
      if s[k].kind == "id":
        out.append((s[k].text if s.at(k + 1).text != "as" else "*", source, s[k].line))
        k += 1 if s.at(k + 1).text != "as" else 3
      else:
        k += 1
  return out


def exports(toks):
  """[(name, line)] of the exported declarations (export function, export const …); ('*', line) for any other form
  (export lists, default)."""
  out = []
  for s in statements(toks):
    if s[0].text != "export":
      continue
    names = top_names(s)
    out += [(x, s[0].line) for x in names] if names else [("*", s[0].line)]
  return out


def refs(toks):
  """[(name, line, index)] of the identifiers that are names in use: not after '.', not an object's key or a method's
  name, not a keyword."""
  out = []
  for i, t in enumerate(toks):
    if t.kind != "id" or t.text in KEYWORDS or toks.at(i - 1).text in (".", "?."):
      continue
    if toks.at(i + 1).text == ":" and toks.at(i - 1).text in ("{", ","):
      continue  # (a key: {name: …})
    if is_method(toks, i):
      continue
    out.append((t.text, t.line, i))
  return out


def assigned(toks, i):
  """Whether the name at i is assigned (=, +=, …, ++, --; not one of its properties: ++x.n)."""
  nxt = toks.at(i + 1).text
  return nxt in ASSIGN | {"++", "--"} or (toks.at(i - 1).text in ("++", "--") and nxt not in (".", "?.", "["))


def tags(src, toks, name):
  """The opening tags <name …> in the strings and templates: (line, the tag with its ${…} as written, quote). One a
  string does not close (a piece of HTML put together, or looked for in some) is none."""
  for t in toks:
    if t.kind != "str" or t.at == (0, 0):
      continue
    for m in re.finditer(rf"<{name}(?=[\s>]|\$\{{)", src[t.at[0]:t.at[1] + 2]):
      start, depth = t.at[0] + m.start(), 0
      for i in range(start, len(src) if t.text == "`" else t.at[1]):
        c = src[i]
        depth += (c == "{" and (depth > 0 or src[i - 1] == "$")) - (c == "}" and depth > 0)
        if c == ">" and not depth:
          yield src.count("\n", 0, start) + 1, src[start:i + 1], t.text[0]
          break
