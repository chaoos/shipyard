"""css/phone.css: a wide window's page is as if it were not there. No rule of it outside of the two conditions of a phone
(a parse of it: comments, strings, nested at-rules), loaded last, the same conditions in lib/phone.js."""

import re
import unittest

from tests.support import SRC

STATIC = SRC / "shipyard" / "static"
PHONE = ("screen and (max-width: 700px)", "screen and (max-height: 500px) and (pointer: coarse)")  # (screen: a sheet of paper is as narrow)
NARROWER = {"(pointer: coarse)", "(hover: none)", "(orientation: portrait)"}  # (what may be added to one of them)


def blocks(css):
  """The top level of a stylesheet: [(prelude, line, has a block)], comments left out; ValueError: it does not end as it
  should (a brace, a comment or a string open, a brace too many), or has an url( without quotes, in which a /* begins no
  comment (as a browser reads it: it would see an end of a block where this does not)."""
  out, text, depth, start, line, i = [], [], 0, 0, 1, 0
  while i < len(css):
    c, n = css[i], 1
    if css.startswith("/*", i):
      end = css.find("*/", i + 2)
      if end < 0:
        raise ValueError(f"line {line}: a comment not closed")
      n, c = end + 2 - i, " "
    elif c in "\"'":
      m = re.compile(r"""(["'])(?:\\.|(?!\1)[^\\\n])*\1""", re.S).match(css, i)
      if not m:
        raise ValueError(f"line {line}: a string not closed")
      n, c = m.end() - i, m.group()
    elif re.compile(r"url\(\s*[^\s\"']", re.I).match(css, i):
      raise ValueError(f"line {line}: an url( without quotes")
    elif c == "\\":
      n, c = 2, css[i:i + 2]
    if c == "{":
      if not depth:
        out.append(("".join(text).strip(), start, True))
      depth += 1
    elif c == "}":
      depth -= 1
      if depth < 0:
        raise ValueError(f"line {line}: a }} too many")
      text = []
    elif c == ";" and not depth:
      out.append(("".join(text).strip(), start, False))
      text = []
    elif not depth:
      if not "".join(text).strip():
        start = line
      text.append(c)
    line += css.count("\n", i, i + n)
    i += n
  if depth:
    raise ValueError(f"{depth} {{ not closed")
  if "".join(text).strip():
    out.append(("".join(text).strip(), start, False))
  return out


def outside(css):
  """What of a stylesheet's top level is no @media of a phone: [(line, prelude)]."""
  def phone(part):
    part = " ".join(part.split())
    return any(part == p or part.startswith(p + " and ") and set(part[len(p) + 5:].split(" and ")) <= NARROWER for p in PHONE)
  return [(line, p) for p, line, block in blocks(css)
          if not (block and (m := re.match(r"@media\b(.*)", p, re.S)) and all(phone(x) for x in m.group(1).split(",")))]


class PhoneCssTest(unittest.TestCase):
  def test_every_rule_in_the_conditions(self):
    css = (STATIC / "css" / "phone.css").read_text(encoding="utf-8")
    self.assertEqual(outside(css), [], "phone.css: outside of the two conditions (line, what)")
    self.assertGreater(len(blocks(css)), 0)

  def test_a_rule_outside_is_seen(self):
    """The check itself: what it takes, and each way out of the conditions."""
    one, two = PHONE
    for css in (f"@media {one} {{ a {{ b: c }} }}", f"@media {two} {{ a {{}} }}", f"@media {one}, {two} {{ a {{}} }}",
                f"@media {one} and (hover: none) {{ a {{}} }}", f"/* a {{ }} */ @media {one} {{ @media (hover: none) {{ a {{}} }} b {{}} }}",
                f"@media {one} {{ a::before {{ content: '}}' }} b {{}} }}", f"@media  {one} ,\n  {two}\n{{ a {{}} }}"):
      with self.subTest(css=css):
        self.assertEqual(outside(css), [])
    for css, line in ((f"@media {one} {{ a {{}} }}\nb {{ color: red }}", 2), ("a { b: c }", 1), ("@media (max-width: 701px) { a {} }", 1), ("@media (max-width: 900px) { a {} }", 1),
                      (f"@media {one}, (hover: none) {{ a {{}} }}", 1), (f"@media not {one} {{ a {{}} }}", 1), ("@media (max-height: 500px) { a {} }", 1), ("@media screen { a {} }", 1),
                      (f"@media {one} and (min-width: 1px) {{ a {{}} }}", 1), ("@media (max-width: 700px) { a {} }", 1), (f"@media {one}, (max-width: 700px) {{ a {{}} }}", 1), ("@import 'x.css';", 1), ("@keyframes k { from { a: b } }", 1), (f"@supports (a: b) {{ @media {one} {{ a {{}} }} }}", 1),
                      (f"/* @media {one} {{ */ a {{ b: c }} /* }} */", 1), (f"@media {one} {{ a {{}} }}\n\n:root {{ --x: 1 }}", 3), (f"@media {one} {{}} b {{}}", 1), ("@media { a {} }", 1)):
      with self.subTest(css=css):
        self.assertEqual([n for n, _ in outside(css)], [line])
    for css in (f"@media {one} {{ a {{}} }} }} b {{}}", f"@media {one} {{ a {{}} ", "/* a", f"@media {one} {{ a {{ content: 'x }} }}",
                f"@media {one} {{ a {{ background: url(/*) }} }}\nheader {{ background: red }} /* */ }} }}", f"@media {one} {{ a {{ background: URL( x.png) }} }}"):
      with self.subTest(css=css), self.assertRaises(ValueError):
        outside(css)

  def test_the_page_asks_the_same(self):
    """lib/phone.js isPhone(): the two conditions, as they are written here."""
    js = (STATIC / "js" / "lib" / "phone.js").read_text(encoding="utf-8")
    self.assertEqual(re.findall(r"const PHONE = '([^']*)'", js), [", ".join(PHONE)])

  def test_loaded_last(self):
    """After every other stylesheet: its rules win at the same weight; nowhere else a phone's landscape."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    self.assertEqual(re.findall(r'href="[^"]*/css/([^"]+)"', html)[-1], "phone.css")
    for p in sorted((STATIC / "css").glob("*.css")):
      if p.name != "phone.css":
        self.assertNotIn("pointer: coarse", p.read_text(encoding="utf-8"), p.name)


if __name__ == "__main__":
  unittest.main()
