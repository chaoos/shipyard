"""The Runs tab's matrix as it fits the page, in node (runs/matrix.js): the targets in bands of whole machines under one
another where a column would be narrower than 110px (a machine wider than a band alone: in bands of its own); the values
the same in every point apart from those that vary; the table's header, the machine over its environments by their shortest
names; sorted by its full name (not by the badge's word)."""

import json
import unittest

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import need_node, run_js

# (study 1 of the user's: beverin's four environments, daint-alps' two, jureca's two)
BEV = [f"beverin%{x}/prgenv-gnu/25.07-6.3.3:v12" for x in ("gpu/mi300", "gpu/mi200", "cpu/mi300", "cpu/mi200")]
DAINT = ["daint-alps%hopper/linalg-complex/25.10:v1", "daint-alps%grace/linalg-complex/25.10:v1"]
JURECA = ["jureca%a100/st26_gcc-14-3_cuda-13_ompi", "jureca%epyc7742/st26_gcc-14-3_ompi"]
ALL = BEV + DAINT + JURECA


class MatrixFitTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def bands(self, targets, room):
    return run_js("runs/matrix.js", f"m.bandsOf({json.dumps(targets)}, {room})")

  def test_one_band_while_columns_fit(self):
    """8 targets in 880px or more (110 each): one band, in the order given."""
    for room in (880, 1040, 5000):
      with self.subTest(room=room):
        self.assertEqual(self.bands(ALL, room), [ALL])

  def test_bands_of_whole_machines(self):
    """Narrower: as many machines in a band as fit whole, the next in the next band (study 1 at 1024: beverin | daint-alps and
    jureca); a machine's environments together though given apart."""
    self.assertEqual(self.bands(ALL, 620), [BEV, DAINT + JURECA])
    self.assertEqual(self.bands(ALL, 879), [BEV + DAINT, JURECA])
    self.assertEqual(self.bands([BEV[0], DAINT[0], BEV[1], JURECA[0]], 250), [[BEV[0], BEV[1]], [DAINT[0], JURECA[0]]])
    self.assertEqual(self.bands(ALL, 440), [BEV, DAINT + JURECA])

  def test_a_machine_wider_than_a_band(self):
    """A machine with more environments than a band has columns for: in bands of its own, the others after it."""
    self.assertEqual(self.bands(ALL, 330), [BEV[:3], BEV[3:], DAINT, JURECA])
    self.assertEqual(self.bands(ALL, 100), [[t] for t in ALL])  # (one column at least)
    self.assertEqual(self.bands([], 800), [[]])


class ShortNamesTest(unittest.TestCase):
  """A phone's Builds: a machine's environments each by what tells it from the others (lib/names.js shortNames)."""
  def setUp(self):
    need_node(self)

  def test_what_tells_them_apart(self):
    for names, want in (([x.split("%")[1] for x in BEV], ["gpu mi300", "gpu mi200", "cpu mi300", "cpu mi200"]),
                        # (what comes together: the first of it)
                        (["hopper/linalg-complex/25.10:v1", "hopper/prgenv-gnu/25.6:v2", "grace/linalg-complex/25.10:v1", "grace/prgenv-gnu/25.6:v2"], ["hopper linalg-complex", "hopper prgenv-gnu", "grace linalg-complex", "grace prgenv-gnu"]),
                        (["a100/st26_gcc-14-3_cuda-13_ompi", "a100/st26_gcc-14-3_cuda-13_psmpi", "epyc7742/st26_gcc-14-3_ompi", "epyc7742/st26_gcc-14-3_psmpi"], ["a100 ompi", "a100 psmpi", "epyc7742 ompi", "epyc7742 psmpi"]),
                        (["gpu", "cpu"], ["gpu", "cpu"])):
      with self.subTest(names=names):
        self.assertEqual(run_js("lib/names.js", f"m.shortNames({json.dumps(names)})"), want)

  def test_as_they_are(self):
    """One alone, one that is all of another's and no more, the same parts in another order: whole."""
    for names in (["gpu/mi300"], ["gnu", "gnu/debug"], ["a/b", "b/a"], []):
      with self.subTest(names=names):
        self.assertEqual(run_js("lib/names.js", f"m.shortNames({json.dumps(names)})"), names)


if __name__ == "__main__":
  unittest.main()
