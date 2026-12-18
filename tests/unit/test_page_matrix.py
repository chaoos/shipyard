"""The Runs tab's matrix as it fits the page, in node (runs/matrix.js): the targets in bands of whole machines under one
another where a column would be narrower than 110px (a machine wider than a band alone: in bands of its own); the values
the same in every point apart from those that vary; the table's header, the machine over its environments by their shortest
names; sorted by its full name (not by the badge's word)."""

import json
import re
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

  def test_the_header(self):
    """The machine over its environments (colspan), each by its shortest name telling it apart, its full name and the machine's
    state in its title and badge; the values that vary a column each; those the same in every point: the line above, not a
    column (of one point: its row has them)."""
    runs = [{"target": t, "slug": f"nodes={n}_size=64", "values": {"nodes": n, "size": 64}, "have": {"": 0}, "run": None, "todo": [{}]}
            for n in (1, 2) for t in ALL]
    d = {"name": "s", "runs": runs, "axes": {"nodes": [1, 2], "size": [64]}, "repeats": 1, "batches": [], "gone": [],
         "machines": {JURECA[0]: {"state": "failed", "text": "sbatch refused"}}}
    html = run_js("runs/matrix.js", f"(async () => {{ const d = {json.dumps(d)}; return [m.runsTable(d), m.matrixLine(d)]; }})()")
    table, line = html
    self.assertEqual(re.findall(r'<th class="mh" colspan="(\d+)"[^>]*>([^<]*)</th>', table), [("4", "beverin"), ("2", "daint-alps"), ("2", "jureca")])
    self.assertEqual(re.findall(r'<span class="el"><input[^>]*>([^<]*)</span>', table), ["gpu/mi300", "gpu/mi200", "cpu/mi300", "cpu/mi200", "hopper", "grace", "a100", "epyc7742"])
    self.assertIn(f'data-t="{JURECA[0]}" data-sortas="{JURECA[0]}" title="{JURECA[0]}\nsbatch refused">', table)
    self.assertEqual(re.findall(r'<th class="vcol"[^>]*>([^<]*)</th>', table), ["nodes"])
    self.assertIn('<table class="runs fit" role="grid" aria-multiselectable="true"', table)
    self.assertRegex(line, r'<span class="mono">size</span> 64 in every point')
    one = {**d, "runs": [r for r in runs if r["values"]["nodes"] == 1]}  # (one point, e.g. of a Try shown: its values in its row)
    table, line = run_js("runs/matrix.js", f"(async () => {{ const d = {json.dumps(one)}; return [m.runsTable(d), m.matrixLine(d)]; }})()")
    self.assertEqual(re.findall(r'<th class="vcol"[^>]*>([^<]*)</th>', table), ["nodes", "size"])
    self.assertNotIn("in every point", line)


if __name__ == "__main__":
  unittest.main()
