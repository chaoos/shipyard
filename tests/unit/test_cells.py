"""What the page chose on Runs, done to exactly those (runs/submit.py, runs/never.py): Run… and Try… of the chosen cells
submit those points on those machines only, not the points × machines rectangle around them; Never run… of many cells
drafts a rule per machine (nodes in [32, 64] where one value differs, else or), checked as typed (each alone, together,
how many of the chosen), saved in one version. The fixture: test_never's (study 1's shape: two environments, 4 points,
kind/w in one run)."""

import unittest

from tests.unit.test_never import A100, CPU, P1, P32, NeverCase

from shipyard.studies import never_when_of

P2 = "nodes=1x1x1x2_size=64x64x64x128"
SIZE = 'size == "64x64x64x128"'


class WhenOfTest(unittest.TestCase):
  def test_drafted(self):
    """One point: its values; points differing in one value: the others == and that one in [its values], in the plan's order;
    in more, or a value one has not: each point's, or'ed (in parentheses where it has several)."""
    a, b, c = ({"nodes": 32, "size": "64x64x64x128"}, ["nodes", "size"]), ({"nodes": 64, "size": "64x64x64x128"}, ["nodes", "size"]), ({"nodes": 64, "size": "8x8"}, ["nodes", "size"])
    self.assertEqual(never_when_of([a]), f"nodes == 32 and {SIZE}")
    self.assertEqual(never_when_of([b, a]), f"nodes in [64, 32] and {SIZE}")
    self.assertEqual(never_when_of([a, b, b]), f"nodes in [32, 64] and {SIZE}")
    self.assertEqual(never_when_of([a, c]), f'(nodes == 32 and {SIZE}) or (nodes == 64 and size == "8x8")')
    self.assertEqual(never_when_of([({"n": 1}, ["n"]), ({"n": 2, "m": "x"}, ["n", "m"])]), 'n == 1 or (n == 2 and m == "x")')
    self.assertEqual(never_when_of([({"mode": "a b"}, ["mode"]), ({"mode": "c"}, ["mode"])]), 'mode in ["a b", "c"]')


class CellsTest(NeverCase):
  def test_run_of_the_cells(self):
    """Run… (fill, more of each) and Try… of cells on two machines and points: those only, not cpu's 32 nor a100's 1."""
    self.kronos()
    cells = {(CPU, P1), (A100, P32)}
    for mode in ("fill", "again", "try"):
      with self.subTest(mode=mode):
        new, left = self.fill(mode, cells=cells, **({"batch": {"runs": 1, "warmup": 0}} if mode == "again" else {}))
        self.assertEqual(self.slots(new), sorted(cells))
        self.assertEqual(left, [])
    new, _ = self.fill("fill", only=[P1, P32], on=[CPU, A100])
    self.assertEqual(len(self.slots(new)), 4)  # (the rectangle: what it was)


class ManyNeverTest(NeverCase):

  def test_wrong_one(self):
    """A rule that does not read: which of them (at), what is wrong; nothing written."""
    self.kronos(tail=f'\n[[never]]\nmachine = "{CPU}"\nwhen = "nodes > 100"\n')
    f = self.y.study_entry(self.name)[0]
    was = f.read_text()
    x = self.y.add_nevers(self.name, [{"machine": CPU, "when": "nodes == 1"}, {"machine": A100, "when": "nodez > 1"}], dry=True)
    self.assertEqual((x["at"], x["error"][:6]), (1, "when ="))
    self.assertEqual(self.y.add_nevers(self.name, [{"why": "x"}], dry=True)["at"], 0)
    with self.assertRaisesRegex(ValueError, "nodez"):
      self.y.add_nevers(self.name, [{"machine": CPU, "when": "nodes == 1"}, {"machine": A100, "when": "nodez > 1"}])
    self.assertEqual(f.read_text(), was)


if __name__ == "__main__":
  unittest.main()
