"""The page's pure logic of a study of data points (static/js/points/facts.js), in node: the grid's rows (a data point's
values, of each target its data point; in the order of the study's values, step last), the filter of values, what a square
says, the counts as chips."""

import json
import unittest

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import need_node, run_js


def pt(target, n, step, slots=None):
  key = json.dumps({"n": n, "step": step}, sort_keys=True)
  return {"target": target, "key": key, "slug": f"step={step}_n={n}", "values": {"step": step, "n": n}, "slots": slots or []}


P = {"axes": ["n", "step"], "attempts": {"7": {"collect": 3, "job": "1234_1", "finished": None}},
     "points": [pt("m%a", 2, "x"), pt("m%a", 10, "x"), pt("m%a", 2, "y"), pt("m%b", 10, "y"), pt("m%a", 10, "y")]}


class PointsLogicTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def test_rows_in_the_order_of_the_values_step_last(self):
    rows = run_js("points/facts.js", f"m.gridRows({json.dumps(P)}).map(r => [r.slug, Object.keys(r.by)])")
    self.assertEqual(rows, [["step=x_n=2", ["m%a"]], ["step=y_n=2", ["m%a"]], ["step=x_n=10", ["m%a"]], ["step=y_n=10", ["m%b", "m%a"]]])
    rows = run_js("points/facts.js", f"m.gridRows({json.dumps(P)}, ['m%b']).map(r => r.slug)")
    self.assertEqual(rows, ["step=y_n=10"])  # (the targets shown only)

  def test_the_filter(self):
    q = ["n=1", "n=10 step=y", "y", "step", "zz", "", "N=2"]
    got = run_js("points/facts.js", f"(rows => {json.dumps(q)}.map(q => rows.filter(r => m.rowMatch(r, q)).map(r => r.slug)))(m.gridRows({json.dumps(P)}))")
    self.assertEqual(got, [["step=x_n=10", "step=y_n=10"], ["step=y_n=10"], ["step=y_n=2", "step=y_n=10"], ["step=x_n=2", "step=y_n=2", "step=x_n=10", "step=y_n=10"],
                           [], ["step=x_n=2", "step=y_n=2", "step=x_n=10", "step=y_n=10"], ["step=x_n=2", "step=y_n=2"]])

  def test_a_squares_tip_and_the_chips(self):
    p = pt("m%a", 2, "x")
    x = {"rep": 3, "state": "failed", "why": "exit 3", "newest": 7, "attempts": [5, 7]}
    tip = run_js("points/facts.js", f"m.slotTip({json.dumps(P)}, {json.dumps(p)}, {json.dumps(x)}, 1)")
    self.assertEqual(tip, "step=x_n=2 on m%a: r2\nfailed: exit 3\n#7 of Collect #3, job 1234_1\n2 attempts")
    chips = run_js("points/facts.js", "m.stateChips({'to do': 5, collected: 1200, failed: 0})")
    self.assertRegex(chips, r"1,200 collected.*5 to do")
    self.assertNotIn("failed", chips)
