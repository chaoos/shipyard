"""The cells and runs chosen on Runs, in node (runs/chosen.js): a cell chosen keeps the run it showed then (not a newer one
shown later), one without a run stands for its point there; what the chosen are now in a plan (those deleted or no longer in
the study gone, the cells showing newer runs); which of the plan's entries the commands act on; how many and what they are (a
run chosen twice counts once); a rectangle of cells; kept per study in sessionStorage."""

import json
import unittest

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import need_node, run_js

A, B = "beverin%gpu/mi300", "jureca%a100"


def run(target, slug, id_, state="completed", counts=True):
  return {"target": target, "slug": slug, "values": {}, "have": {"": 0}, "run": {"id": id_, "state": state, "counts": counts}}


def plan(*runs, todo=(), never=(), gone=()):
  """A study's plan: its runs (newest last), cells to run ([target, slug]), never run ([target, slug, why])."""
  return {"name": "s", "runs": [*runs, *({"target": t, "slug": p, "values": {}, "have": {"": 0}} for t, p in todo),
                                *({"target": t, "slug": p, "values": {}, "have": {"": 0}, "never": w} for t, p, w in never)],
          "gone": list(gone), "repeats": 1, "batches": []}


class ChosenTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def js(self, expr, **data):
    lets = "".join(f"const {k} = {json.dumps(v)};" for k, v in data.items())
    return run_js("runs/chosen.js", f"(() => {{ {lets} const sel = new Map(); {expr} }})()")

  def test_a_cell_keeps_its_run(self):
    """Chosen with the run it shows (the one that counts, else the newest); chosen again: still that one; without a run:
    none; a cell not there: nothing."""
    d = plan(run(A, "n=1", 5, "failed", counts=False), run(A, "n=1", 7), todo=[(B, "n=1")])
    got = self.js("m.chooseCells(sel, d, [[a, 'n=1'], [b, 'n=1'], [b, 'n=9']], true); const one = [...sel];"
                  "d.runs.push({...d.runs[1], run: {id: 9, state: 'completed', counts: true}}); m.chooseCells(sel, d, [[a, 'n=1']], true);"
                  "return [one, [...sel]];", d=d, a=A, b=B)
    want = [[f"c:{A} n=1", {"t": A, "p": "n=1", "id": 7}], [f"c:{B} n=1", {"t": B, "p": "n=1", "id": None}]]
    self.assertEqual(got, [want, want])
    self.assertEqual(self.js("m.chooseCells(sel, d, [[a, 'n=1']], true); m.chooseCells(sel, d, [[a, 'n=1']], false); return sel.size;",
                             d=d, a=A), 0)

  def test_a_rectangle(self):
    """From one cell to another, either way round: the points and targets between them, in the table's order."""
    pts, ts = ["n=1", "n=2", "n=4", "n=8"], [A, "daint%hopper", B]
    got = run_js("runs/chosen.js", f"m.rectOf({json.dumps(pts)}, {json.dumps(ts)}, [{json.dumps(B)}, 'n=4'], [{json.dumps(A)}, 'n=2'])")
    self.assertEqual(got, [[A, "n=2"], ["daint%hopper", "n=2"], [B, "n=2"], [A, "n=4"], ["daint%hopper", "n=4"], [B, "n=4"]])
    self.assertEqual(run_js("runs/chosen.js", f"m.rectOf(['n=1'], [{json.dumps(A)}], ['x', 'n=9'], [{json.dumps(A)}, 'n=1'])"), [[A, "n=1"]])

  def test_kept_per_study(self):
    """In sessionStorage, by study; none chosen: nothing kept; nothing there (or no storage): none."""
    got = run_js("runs/chosen.js", """(() => { const st = new Map(); globalThis.sessionStorage = {getItem: k => st.get(k) ?? null, setItem: (k, v) => st.set(k, v), removeItem: k => st.delete(k)};
      const sel = new Map([['r:4', {id: 4}]]); m.chosenSave('s1', sel); const back = [...m.chosenLoad('s1')], other = m.chosenLoad('s2').size;
      m.chosenSave('s1', new Map()); return [back, other, [...st.keys()]]; })()""")
    self.assertEqual(got, [[["r:4", {"id": 4}]], 0, []])


if __name__ == "__main__":
  unittest.main()
