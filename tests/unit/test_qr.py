"""QR codes (qr.py). SQUARES: of all eight masks of a text, as the library qrcode 8 draws them (compared square by square for each
length up to 213 bytes when qr.py was written, and read back by ZXing without an error to correct)."""

import hashlib
import re
import unittest

from tests import support  # noqa: F401  (puts src/ on sys.path)
from shipyard import qr

SQUARES = [("a", 21, "824bb77b584916d4"), ("https://pc.tail1234.ts.net/", 29, "d3897576dba1b915"),
           ("https://shipyard.tail0000ff.ts.net/phone#AbCdEfGhIjKlMnOpQrStUv", 37, "3938d8104d8c0f6d"),
           ("x" * 122, 45, "a12ea278ad1e1bf2"), ("é" * 106, 57, "41703e5196e90b94")]  # (text, squares a side, SHA-256)


class QrTest(unittest.TestCase):
  def test_squares(self):
    for text, size, want in SQUARES:
      h = hashlib.sha256()
      for mask in range(8):
        m = qr.modules(text, mask)
        h.update("\n".join("".join("01"[d] for d in r) for r in m).encode())
      with self.subTest(text=text):
        self.assertEqual((len(m), h.hexdigest()[:16]), (size, want))

  def test_the_mask_read_best(self):
    text = SQUARES[2][0]
    self.assertEqual(qr.penalty(qr.modules(text)), min(qr.penalty(qr.modules(text, k)) for k in range(8)))

  def test_too_long(self):
    qr.modules("x" * 213)
    with self.assertRaisesRegex(ValueError, "214 bytes"):
      qr.modules("x" * 214)

  def test_svg(self):
    """The picture: its dark squares, each where it is, white around them."""
    m, s = qr.modules("hello"), qr.svg("hello")
    got = {(int(y), int(x) + i) for x, y, n in re.findall(r"M(\d+) (\d+)h(\d+)v1", s) for i in range(int(n))}
    self.assertEqual(got, {(y + qr.QUIET, x + qr.QUIET) for y, r in enumerate(m) for x, d in enumerate(r) if d})
    self.assertIn(f'viewBox="0 0 {len(m) + 8} {len(m) + 8}"', s)

  def test_terminal(self):
    """Two rows of squares a line, all of them, white around them."""
    m = qr.modules("hello")
    out = [re.sub(r"\x1b\[[\d;]*m", "", line) for line in qr.terminal("hello").splitlines()]
    self.assertEqual({len(line) for line in out}, {len(m) + 2 * qr.QUIET})
    rows = [r for line in out for r in ([c in "▀█" for c in line], [c in "▄█" for c in line])]
    q = qr.QUIET
    self.assertEqual([r[q:-q] for r in rows[q:q + len(m)]], m)
    self.assertFalse(any(map(any, rows[:q] + rows[q + len(m):])))
    self.assertGreaterEqual(len(rows), len(m) + 2 * q)


if __name__ == "__main__":
  unittest.main()
