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

  def test_what_each_command_does_of_the_chosen(self):
    q = {"attempts": {"1": {"state": "completed", "counts": True}, "2": {"state": "failed"}, "3": {"state": "completed", "counts": False},
                      "4": {"state": "queued"}, "5": {"state": "completed", "counts": True}}}
    a, b = pt("m%a", 1, "x"), pt("m%a", 2, "x")
    chosen = [[a, {"rep": 1, "state": "collected", "attempt": 1, "newest": 1}], [a, {"rep": 2, "state": "failed", "newest": 2}],
              [a, {"rep": 3, "state": "to do", "newest": 3, "why": "#3 not to count"}], [b, {"rep": 1, "state": "queued", "newest": 4}],
              [b, {"rep": 2, "state": "to do"}], [b, {"rep": 3, "state": "files missing", "attempt": 5, "newest": 5}]]
    got = run_js("points/facts.js", f"m.cmdCounts({json.dumps(q)}, {json.dumps(chosen)})")
    self.assertEqual(got["collect"], {"n": 3, "of": "repeats", "left": {"collected: Rerun… them": 1, "under way": 1, "files missing: Rerun… them": 1}})
    self.assertEqual(got["rerun"], {"n": 4, "of": "repeats", "left": {"under way": 1, "to do, never tried: Collect… them": 1}})
    self.assertEqual((got["more"]["n"], got["never"]["n"]), (2, 2))
    self.assertEqual((got["dont_count"]["n"], got["count"]["n"], got["cancel"]["n"], got["fetch"]["n"], got["accept"]["n"]), (2, 1, 1, 1, 0))
    self.assertEqual(got["delete"], {"n": 4, "of": "attempts", "left": {"under way: Cancel them first": 1, "no attempt": 1}})
