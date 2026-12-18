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

  def test_resolved_now(self):
    """In a plan of later: a cell whose run was deleted, or whose point is no longer in the study, and a run deleted: gone; a
    cell that shows a newer run now (also one chosen without a run): newer, chosen anew by chooseShown; a run no longer in the
    study: still there."""
    before = plan(run(A, "n=1", 1), run(A, "n=2", 2), run(B, "n=1", 3), todo=[(B, "n=2")])
    after = plan(run(A, "n=1", 1), run(B, "n=1", 3), run(B, "n=1", 4), run(B, "n=2", 6),
                 gone=[{**run(A, "n=2", 2), "gone": "no longer a point"}])
    got = self.js("m.chooseCells(sel, b0, [[a, 'n=1'], [a, 'n=2'], [b, 'n=1'], [b, 'n=2']], true); m.chooseRun(sel, 3, true); m.chooseRun(sel, 99, true);"
                  "const r = m.resolveChosen(sel, a0); m.chooseShown(sel, a0, r.newer);"
                  "return [r.items.map(i => [i.k, i.r && i.r.run.id]), r.gone, r.newer, [...sel.values()].map(v => v.id)];",
                  b0=before, a0=after, a=A, b=B)
    self.assertEqual(got[0], [[f"c:{A} n=1", 1], [f"c:{B} n=1", 3], [f"c:{B} n=2", None], ["r:3", 3]])
    self.assertEqual(got[1], [f"c:{A} n=2", "r:99"])
    self.assertEqual(got[2], [f"c:{B} n=1", f"c:{B} n=2"])
    self.assertEqual(got[3], [1, 2, 4, 6, 3, 99])

  def test_what_the_commands_act_on(self):
    """Of a chosen cell its run (not a newer one of it) and what is to run there; a run chosen by itself; nothing else."""
    d = plan(run(A, "n=1", 1), run(A, "n=1", 2, "running"), run(B, "n=1", 3), todo=[(A, "n=1"), (B, "n=2")])
    got = self.js("m.chooseCells(sel, d, [[a, 'n=1']], true); d.runs.push({...d.runs[0], run: {id: 8, state: 'completed', counts: true}}); m.chooseRun(sel, 3, true);"
                  "return d.runs.filter(r => m.chosenIn(sel, r)).map(r => r.run ? r.run.id : 'to run ' + r.target);", d=d, a=A)
    self.assertEqual(got, [2, 3, f"to run {A}"])

  def test_how_many_and_what(self):
    """A run chosen as a cell's and by itself counts once; what they are, the most pressing first: under way, ended, then
    those that cannot run, to run, never run (as the study's counts); partially completed said so."""
    mixed = {**run(B, "n=1", 3), "run": {"id": 3, "state": "completed", "counts": True, "steps": {"n": 4, "failed": 1}}}
    d = plan(run(A, "n=1", 1, "failed", counts=False), run(A, "n=2", 2, "running"), mixed, todo=[(B, "n=2")], never=[(A, "n=3", "QOSMaxNodePerJobLimit")])
    d["runs"].append({"target": A, "slug": "n=4", "values": {}, "have": {"": 0}, "problem": "no build"})
    got = self.js("m.chooseCells(sel, d, [[a, 'n=1'], [a, 'n=2'], [b, 'n=1'], [b, 'n=2'], [a, 'n=3'], [a, 'n=4']], true); m.chooseRun(sel, 2, true);"
                  "return m.chosenSum(m.resolveChosen(sel, d).items);", d=d, a=A, b=B)
    self.assertEqual(got, {"n": 6, "by": [["running", 1], ["failed", 1], ["cannot run", 1], ["to run", 1], ["never run", 1], ["partially completed", 1]]})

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
