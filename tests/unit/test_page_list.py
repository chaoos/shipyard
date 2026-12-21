"""The list's order of cells and a range in it (Shift), in node (runs/list.js). (Runs as a list is gone with Runs: its
rows, as=list in the URL.)"""

import json
import unittest

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import JS, need_node, run_js

T1, T2 = "daint%gpu", "daint%mc"


def entry(target, slug, n, run=None, **kw):
  """A run of a study's plan (/api/study/S) of point slug (n) on target, with its run (None: one to run)."""
  return {"target": target, "slug": slug, "values": {"n": n}, "have": {"": 0}, "run": run, **kw}


# n=1: on gpu one that completed and counts, an older one that failed; on mc never run. n=2: on gpu to run, on mc a problem
RUNS = [entry(T1, "n=1", 1, {"id": 4, "state": "failed", "batch": 1}), entry(T1, "n=1", 1, {"id": 5, "state": "completed", "batch": 1, "counts": True}, rep=1, have={"": 1}),
        entry(T2, "n=1", 1, never="QOSMaxNodePerJobLimit"), entry(T1, "n=2", 2, node_hours=2.5), entry(T2, "n=2", 2, problem="no value of size")]


class ListTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def test_order_and_range(self):
    """The list's cells in its order, a folded point's left out; Shift: the cells from one to another in that order."""
    rows = f"const {{pointRows}} = await import({json.dumps((JS / 'runs/facts.js').as_uri())}); const rows = pointRows({json.dumps(RUNS)});"
    self.assertEqual(run_js("runs/list.js", f"(async () => {{ {rows} return [m.listCells(rows, ['{T1}', '{T2}']), m.listCells(rows, ['{T1}', '{T2}'], new Set(['n=1']))]; }})()"),
                     [[[T1, "n=1"], [T2, "n=1"], [T1, "n=2"], [T2, "n=2"]], [[T1, "n=2"], [T2, "n=2"]]])
    cells = [["a", "1"], ["b", "1"], ["a", "2"], ["b", "2"]]
    self.assertEqual(run_js("runs/list.js", f"m.listRange({json.dumps(cells)}, ['b', '2'], ['b', '1'])"), [["b", "1"], ["a", "2"], ["b", "2"]])
    self.assertEqual(run_js("runs/list.js", f"m.listRange({json.dumps(cells)}, ['c', '9'], ['a', '2'])"), [["a", "2"]])


if __name__ == "__main__":
  unittest.main()
