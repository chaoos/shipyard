"""A cell of the Runs tab's matrix, in node (runs/cell.js, the table's in runs/matrix.js): what a cell is (cellKind: by the
run it shows, else never run, cannot run, to run; a run no longer in the study), and what a cell of each shows (the run that
counts, else the newest, its state and values, how many count, its others; to run: ~nh, never run…; never run: the rule's
why); a run's others below its row; what a run waits for; when it ran."""

import json
import re
import unittest

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import JS, need_node, run_js

T = "daint%gpu"
ROWS = f"const {{pointRows}} = await import({json.dumps((JS / 'runs/facts.js').as_uri())});"  # (the rows of the matrix)


def entry(slug="n=1", run=None, **kw):
  """A run of a study's plan (/api/study/S): of a point on T, with its run (None: one to run)."""
  return {"target": T, "slug": slug, "values": {"n": 1}, "have": {"": 0}, "run": run, **kw}


def run(i, state, **kw):
  return {"id": i, "state": state, "batch": 1, **kw}


class CellTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def js(self, expr):
    return run_js("runs/cell.js", expr)

  def kind(self, runs):
    return run_js("runs/cell.js", f"""(async () => {{ {ROWS}
      return m.cellKind(pointRows({json.dumps(runs)})[0].by[{json.dumps(T)}]); }})()""")

  def cell(self, runs, d=None):
    """The HTML of the cell of T of the one point of these runs (pointCell)."""
    return run_js("runs/cell.js", f"""(async () => {{ {ROWS}
      const runs = {json.dumps(runs)}; return m.pointCell({{runs, repeats: 1, ...{json.dumps(d or {})}}}, {json.dumps(T)}, pointRows(runs)[0]); }})()""")

  def test_kinds_by_the_run_shown(self):
    """U under way, C completed (of failed steps too), F failed (submission failed and lost too), X cancelled; of several:
    the one the cell shows (the one that counts, else the newest)."""
    for state, k in [("waiting", "U"), ("submitting", "U"), ("pending", "U"), ("running", "U"), ("completed", "C"), ("failed", "F"),
                     ("timeout", "F"), ("oom", "F"), ("lost", "F"), ("submission failed", "F"), ("cancelled", "X")]:
      with self.subTest(state=state):
        self.assertEqual(self.kind([entry(run=run(4, state))]), k)
    mixed = run(5, "completed", steps={"failed": 2, "of": 9})
    self.assertEqual(self.kind([entry(run=mixed)]), "C")
    # (plan order: the oldest first) a newer failed run, an older one that counts: the cell shows that one
    self.assertEqual(self.kind([entry(run=run(4, "completed", counts=True)), entry(run=run(5, "failed"))]), "C")
    self.assertEqual(self.kind([entry(run=run(4, "failed")), entry(run=run(5, "cancelled"))]), "X")

  def test_kinds_without_a_run(self):
    """N never run (its runs there shown all the same), P cannot run (a problem), T to run."""
    self.assertEqual(self.kind([entry(never="QOSMaxNodePerJobLimit")]), "N")
    self.assertEqual(self.kind([entry(run=run(4, "submission failed"), never="QOSMaxNodePerJobLimit")]), "F")
    self.assertEqual(self.kind([entry(problem="no value of size")]), "P")
    self.assertEqual(self.kind([entry()]), "T")
    self.assertEqual(self.kind([entry(node_hours=2.5)]), "T")

  def test_kind_of_a_run(self):
    """A run itself (one of a cell's others, a run no longer in the study): as a cell showing it; G gone."""
    self.assertEqual(self.js(f"m.cellKind({json.dumps(entry(run=run(4, 'running')))})"), "U")
    self.assertEqual(self.js(f"m.cellKind({json.dumps(entry(run=run(4, 'completed'), gone='its point is not in the study now'))})"), "G")

  def test_a_run_cell(self):
    """The run shown (its id, state, values, place r1, 1/1 that count), its others with how many failed."""
    html = self.cell([entry(run=run(4, "completed", counts=True, metrics={"t": 1.234567}), rep=1, have={"": 1}),
                      entry(run=run(5, "failed"))])
    self.assertIn('<td class="rc" data-ct="daint%gpu" data-cp="n=1" aria-selected="false" aria-label="daint%gpu, n=1: completed" data-rid="4"', html)
    self.assertIn('<input type="checkbox" class="cb" data-csel aria-label="choose daint%gpu, n=1"', html)  # (its tick: runs/chosen.js)
    self.assertIn(">completed</span>", html)
    self.assertIn("t=1.2346", html)
    self.assertIn(">r1</a> · <span", html)
    self.assertIn(">1/1</span>", html)
    self.assertIn('data-older="daint%gpu n=1" aria-expanded="false"', html)
    self.assertIn('1 other (<span class="fl">1 failed</span>) ▸', html)

  def test_cells_without_a_run(self):
    """To run: the hollow badge, ~nh, 0/1, never run…; never run: the rule's badge and why; a problem: it, no never run…."""
    todo = self.cell([entry(node_hours=2.5)])
    self.assertIn('badge s-new hollow">to run<', todo)
    self.assertIn(">~2.50 nh<", todo)
    self.assertIn(">0/1</span>", todo)
    self.assertIn('data-run="nevercell" data-t="daint%gpu" data-p="n=1"', todo)
    nv = self.cell([entry(never="QOSMaxNodePerJobLimit")])
    self.assertTrue(nv.startswith('<td class="nv" data-ct="daint%gpu" data-cp="n=1" aria-selected="false" aria-label="daint%gpu, n=1: never run"><input type="checkbox" class="cb" data-csel'), nv)
    self.assertIn('<span class="why">QOSMaxNodePerJobLimit</span>', nv)
    bad = self.cell([entry(problem="no value of size")])
    self.assertIn("no value of size", bad)
    self.assertNotIn("nevercell", bad)
    self.assertEqual(run_js("runs/cell.js", "m.pointCell({runs: []}, 'x', {slug: 'a', by: {}})"), "<td></td>")

  def test_the_others_below(self):
    """olderHtml: the one shown first, then the newest first, each with why it is not shown."""
    runs = [entry(run=run(4, "completed", counts=True), rep=1, have={"": 1}), entry(run=run(5, "failed")), entry(run=run(6, "cancelled"))]
    html = run_js("runs/cell.js", f"""(async () => {{ {ROWS}
      const runs = {json.dumps(runs)}; return m.olderHtml({{runs, repeats: 1}}, {json.dumps(T)}, pointRows(runs)[0], null); }})()""")
    self.assertIn("its 3 runs, the one shown first, then the newest first", html)
    self.assertEqual([int(x) for x in re.findall(r'data-rid="(\d+)"', html)], [4, 6, 5])
    self.assertEqual(re.findall(r"data-why title=\"[^\"]*\">([^<]*)<", html), ["shown", "cancelled", "failed"])

  def test_waits_and_when(self):
    """What a run waiting waits for (its build, short and long); when it ran, by its state."""
    ws = [{"code": "demo", "variant": "default", "id": 7, "state": "running", "progress": None}]
    self.assertIn('<a href="#/build/7"', self.js(f"m.waitsHtml({json.dumps(ws)})"))
    self.assertEqual(self.js("m.waitsHtml([], true)"), "Waiting for its build.")
    self.assertEqual(self.js("m.runWhen({state: 'waiting'})"), ["", ""])
    self.assertTrue(self.js("m.runWhen({state: 'completed', finished: 1, started: 1})")[0].startswith("ended "))
    self.assertEqual(self.js("[m.copyingBack({state: 'completed', copying: 1}), m.copyingBack({state: 'running', copying: 1})]"), [True, False])


if __name__ == "__main__":
  unittest.main()
