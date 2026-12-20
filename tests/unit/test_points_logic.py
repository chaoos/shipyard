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


# a study of two data points on two machines: a (m%a, Collect 3: collected, failed; Collect 4 queued), b (n%b, Collect 3: not run)
Q = {"axes": ["n", "step"], "targets": ["m%a", "n%b"],
     "attempts": {"1": {"collect": 3, "state": "completed", "counts": True}, "2": {"collect": 3, "state": "failed"}, "3": {"collect": 4, "state": "queued"},
                  "4": {"collect": 3, "state": "not run"}},
     "points": [pt("m%a", 1, "x", [{"rep": 1, "state": "collected", "attempt": 1, "newest": 1}, {"rep": 2, "state": "queued", "newest": 3, "attempts": [2, 3]},
                                    {"rep": 3, "state": "to do"}]),
                pt("n%b", 1, "x", [{"rep": 1, "state": "not run", "newest": 4, "why": "not run: the warm-up failed (exit 1)"}, {"rep": 2, "state": "to do"}]),
                pt("m%a", 2, "x", [{"rep": 1, "state": "to do"}, {"rep": 2, "state": "to do"}])]}


class OverviewLogicTest(unittest.TestCase):
  """The Overview's counts that choose (ovKeys), a Collect by its attempts (collectCounts), the repeats Needs attention asks for
  (askKeys), the arrows on the grid (sqMove)."""

  def setUp(self):
    need_node(self)

  def js(self, expr):
    return run_js("points/facts.js", f"(Q => {expr})({json.dumps(Q)})")

  def test_counts_that_choose(self):
    self.assertEqual(self.js("m.ovKeys(Q, {state: 'to do'})"), ["m%a\tstep=x_n=1\t3", "n%b\tstep=x_n=1\t2", "m%a\tstep=x_n=2\t1", "m%a\tstep=x_n=2\t2"])
    self.assertEqual(self.js("m.ovKeys(Q, {state: 'to do', machine: 'n'})"), ["n%b\tstep=x_n=1\t2"])
    self.assertEqual(self.js("m.ovKeys(Q, {collect: 3})"), ["m%a\tstep=x_n=1\t1", "m%a\tstep=x_n=1\t2", "n%b\tstep=x_n=1\t1"])
    self.assertEqual(self.js("m.ovKeys(Q, {collect: 3, state: 'failed'})"), ["m%a\tstep=x_n=1\t2"])  # (its attempt's word, not the repeat's)

  def test_a_collect_by_its_attempts(self):
    self.assertEqual(self.js("m.collectCounts(Q, 3)"), {"words": {"collected": 1, "failed": 1, "not run": 1}, "where": {}, "why": {"not run": "the warm-up failed (exit 1)"}})
    self.assertEqual(self.js("m.collectCounts(Q, 4)"), {"words": {"queued": 1}, "where": {"queued": ["m"]}, "why": {}})

  def test_what_needs_attention_asks_for(self):
    self.assertEqual(self.js("m.askKeys(Q, {attempts: [2, 4]})"), ["m%a\tstep=x_n=1\t2", "n%b\tstep=x_n=1\t1"])
    self.assertEqual(self.js("m.askKeys(Q, {collect: 4})"), ["m%a\tstep=x_n=1\t2"])
    self.assertEqual(self.js("m.askKeys(Q, {states: ['not run']})"), ["n%b\tstep=x_n=1\t1"])

  def test_the_arrows(self):
    moves = self.js("(g => [['ArrowRight', 0, 2], ['ArrowRight', 0, 3], ['ArrowLeft', 1, 1], ['ArrowDown', 0, 3], ['ArrowUp', 2, 1], ['ArrowUp', 0, 1], ['ArrowRight', 1, 2]]"
                    ".map(([k, i, rep]) => { const p = Q.points[i], to = m.sqMove(g, p, rep, k); return to && [to.p.slug, to.p.target, to.rep]; }))"
                    "({targets: Q.targets, rows: m.gridRows(Q)})")
    self.assertEqual(moves, [["step=x_n=1", "m%a", 3], ["step=x_n=1", "n%b", 1], ["step=x_n=1", "m%a", 3], ["step=x_n=2", "m%a", 2], ["step=x_n=1", "m%a", 1], None, None])


class ResultsLogicTest(unittest.TestCase):
  """Results, Post-process and Plot of a study of data points: collects:N in a selection (lib/selection.js, as the server's);
  a value taken of one step's extract offered with that step only, and step fixed to it once it is a plot's y (plot/data.js)."""

  def setUp(self):
    need_node(self)

  def test_collects_in_a_selection(self):
    got = run_js("lib/selection.js", "[m.parseSel('Collects: #108,105 where step=a'), m.selText({use: 'collects', collects: [105, 108]}), m.isSpec('collects:3'),"
                 " (() => { try { m.parseSel('collects:x'); } catch (e) { return e.message; } })()]")
    self.assertEqual(got, [{"use": "collects", "collects": [105, 108], "where": {"step": ["a"]}}, "collects:105,108", True,
                           "collects:x: x is no number of a Collect"])

  def test_a_value_of_one_step(self):
    runs = [{"values": {"step": "a", "n": 1}, "metrics": {"t": 1}, "elapsed": 3}, {"values": {"step": "a", "n": 2}, "metrics": {"t": 2}, "elapsed": 4},
            {"values": {"step": "b", "n": 1}, "metrics": {"u": 5}, "elapsed": 5}]
    got = run_js("plot/data.js", f"(R => {{ const p = {{x: 'n', y: ['t'], fixed: {{}}}}, q = {{x: 'step', y: ['t']}}, e = {{x: 'n', y: ['elapsed_s']}};"
                 " m.plotStepFix(R, p); m.plotStepFix(R, q); m.plotStepFix(R, e);"
                 f" return [m.plotNumbers(R, {{}}).sort(), m.plotNumbers(R, {{fixed: {{step: 'b'}}}}).sort(), p.fixed, q.fixed || null, e.fixed || null]; }})({json.dumps(runs)})")
    self.assertEqual(got, [["elapsed_s", "t", "u"], ["elapsed_s", "u"], {"step": "a"}, None, None])
