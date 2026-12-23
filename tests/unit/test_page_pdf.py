"""A plot as PDF (plot/pdf.js), its text in the PDF's own fonts (plot/pdffont.js): in node, the file as a string of its
bytes. Its structure (offsets, lengths, pages), the text as text where the SVG has it, what it does not know: an error."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import need_node, run_js

# what svg.js draws, of each kind: a rect with round corners, lines, a path, a circle, texts (anchored, bold, turned),
# a clipPath with a g in it, an svg in an svg
FIG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200" width="400" height="200" font-family="system-ui">'
       '<rect width="400" height="200" fill="#ffffff"/>'
       '<text x="70" y="22" font-size="14" font-weight="600" fill="#191919">Speed &amp; α &lt;µs&gt;</text>'
       '<text x="200" y="190" text-anchor="middle" font-size="12" fill="#666666">nodes</text>'
       '<text transform="translate(16 100) rotate(-90)" text-anchor="middle" font-size="12" fill="#666666">time [s]</text>'
       '<line x1="70" x2="390" y1="150" y2="150" stroke="#c2c2c2"/>'
       '<clipPath id="pc1"><rect x="70" y="30" width="320" height="130"/></clipPath><g clip-path="url(#pc1)">'
       '<path d="M80,140L200,100L300,60" fill="none" stroke="#257de0" stroke-width="2" stroke-linejoin="round" stroke-dasharray="7 4"/>'
       '<path d="M200,90V110M196,90h8M196,110h8" stroke="#257de0" stroke-width="1.5" fill="none"/>'
       '<circle cx="200" cy="100" r="4.5" fill="#257de0" stroke="#ffffff" stroke-width="1.5"/>'
       '<circle cx="NaN" cy="100" r="4.5" fill="#257de0"/></g>'
       '<rect x="300" y="40" width="80" height="30" rx="5" fill="#ffffff" fill-opacity=".88" stroke="#e7e7e7"/>'
       '<svg x="10" y="10" width="50" height="40"><text x="5" y="20" font-size="11" fill="#191919">10⁻³ Ж</text></svg></svg>')


def pdf_of(figs, title="t"):
  """{text: the file (each byte a character), odd}."""
  return run_js("plot/pdf.js", f"(r => ({{text: Array.from(r.bytes, b => String.fromCharCode(b)).join(''), odd: r.odd}}))"
                f"(m.pdfOf({json.dumps(figs)}, {json.dumps(title)}))")


class PdfTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def test_structure(self):
    figs = [{"svg": FIG, "W": 400, "H": 200}, {"svg": FIG, "W": 760, "H": 440}]
    r = pdf_of(figs, "study: plots")
    s = r["text"]
    self.assertTrue(s.startswith("%PDF-1.4\n"))
    self.assertTrue(s.endswith("%%EOF\n"))
    xref = int(re.search(r"startxref\n(\d+)\n", s).group(1))
    self.assertTrue(s[xref:].startswith("xref\n0 "))
    offs = [int(x) for x in re.findall(r"^(\d{10}) 00000 n $", s, re.M)]
    self.assertEqual(len(offs), 11)  # (catalog, pages, info, 3 fonts, resources, a page and its contents each)
    for n, at in enumerate(offs, 1):
      self.assertTrue(s[at:].startswith(f"{n} 0 obj\n"), n)
    self.assertIn("/Count 2 /Kids [8 0 R 10 0 R]", s)
    self.assertIn("/MediaBox [0 0 300 150]", s)  # (a pixel: 0.75 pt)
    self.assertIn("/MediaBox [0 0 570 330]", s)
    for m in re.finditer(r"<< /Length (\d+) >>\nstream\n", s):
      self.assertEqual(s[m.end() + int(m.group(1)):][:len("\nendstream")], "\nendstream")
    self.assertIn("/Title <FEFF" + "".join(f"{ord(c):04x}" for c in "study: plots") + ">", s)
    self.assertEqual(pdf_of(figs, "study: plots"), r)  # (the same plots: the same file)

  def test_text(self):
    r = pdf_of([{"svg": FIG, "W": 400, "H": 200}])
    s = r["text"]
    # α in Symbol (61), µ in Helvetica (b5); &amp; &lt; unescaped; bold in F2
    self.assertIn("/F2 14 Tf 0 Ts <5370656564202620> Tj\n/F3 14 Tf 0 Ts <61> Tj\n/F2 14 Tf 0 Ts <203cb5733e> Tj", s)
    # centred: starts at x - w/2 (nodes: 2724 of 1000 at 12 pt)
    w = (556 * 4 + 500) * 12 / 1000
    self.assertIn(f"1 0 0 -1 {200 - w / 2:g} 190 Tm\n/F1 12 Tf 0 Ts <6e6f646573> Tj", s)
    self.assertIn("0 -1 -1 0 16 119.338 Tm", s)  # (turned: time [s], 38.676 wide at 12 pt, up from its middle)
    self.assertIn("/F1 11 Tf 0 Ts <3130> Tj\n/F3 7.26 Tf 3.96 Ts <2d> Tj\n/F1 7.26 Tf 3.96 Ts <33> Tj\n/F1 11 Tf 0 Ts <203f> Tj", s)  # (10⁻³: −3 smaller, raised; Ж: ?)
    self.assertEqual(r["odd"], ["Ж"])
    self.assertIn("/G0 << /ca 0.88 /CA 1 >>", s)
    self.assertNotIn("NaN", s)

  def test_what_it_does_not_know(self):
    for svg, err in [('<svg width="9" height="9"><ellipse cx="1"/></svg>', "<ellipse>: not known"),
                     ('<svg width="9" height="9"><rect width="2" height="2" fill="red"/></svg>', "red: no colour a PDF can have"),
                     ('<svg width="9" height="9"><path d="M0,0C1,1 2,2 3,3" stroke="#000000"/></svg>', "path C: not known")]:
      with self.subTest(err=err):
        with self.assertRaises(AssertionError) as e:
          pdf_of([{"svg": svg, "W": 9, "H": 9}])
        self.assertIn(err, str(e.exception))

  def test_widths(self):
    self.assertEqual(run_js("plot/pdffont.js", "[m.textWidth('Hello', 1000), m.textWidth('Hello', 1000, true), m.textWidth('x²', 10)]"),
                     [2278, 2445, 8.6696])
    # each table: the characters 32–255 (Latin-1's, and WinAnsi's of 128–159), ÿ the last
    chars = [chr(c) for c in range(32, 256) if not 127 <= c < 160] + list("€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ")
    got = run_js("plot/pdffont.js", f"{json.dumps(chars)}.map(c => [m.textRuns(c).runs.map(r => r.codes), m.textWidth(c, 1000), m.textWidth(c, 1000, true)])")
    self.assertEqual([c for c, (_, w, b) in zip(chars, got) if not (isinstance(w, (int, float)) and w > 0 and isinstance(b, (int, float)) and b > 0)], [])
    self.assertEqual(got[chars.index("ÿ")][1:], [500, 556])
    self.assertEqual(got[chars.index("€")], [[[128]], 556, 556])
    self.assertEqual(got[chars.index("Ÿ")], [[[159]], 667, 667])
    self.assertEqual(run_js("plot/pdffont.js", "[m.textRuns('ő ﬁ ✓').runs.map(r => r.codes), m.textRuns('ő ﬁ ✓').odd]"),
                     [[[111, 32, 102, 105, 32, 63]], ["✓"]])

  def test_viewers_read_it(self):
    """Where poppler or ghostscript is installed: no complaint, the text as it is (searchable)."""
    if not shutil.which("pdftotext"):
      self.skipTest("pdftotext is not installed")
    s = pdf_of([{"svg": FIG, "W": 400, "H": 200}], "a title")["text"]
    with tempfile.TemporaryDirectory() as d:
      f = Path(d) / "a.pdf"
      f.write_bytes(s.encode("latin-1"))
      p = subprocess.run(["pdftotext", str(f), "-"], capture_output=True, text=True, timeout=60)
      self.assertEqual(p.stderr, "")
      for t in ["Speed & α <µs>", "nodes", "time [s]"]:
        self.assertIn(t, p.stdout)
      if shutil.which("pdfinfo"):
        self.assertIn("a title", subprocess.run(["pdfinfo", str(f)], capture_output=True, text=True, timeout=60).stdout)


if __name__ == "__main__":
  unittest.main()
