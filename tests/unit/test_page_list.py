"""Runs as a list, in node (runs/list.js): a row per point on a machine, grouped by point (its row: its tick, its values, how
many of each state, folded or not, how many chosen in it then); a cell's row as its cell in the matrix says it (state, run, its
Try or Run, n/of, info, others), its others below it once opened; the list's order of cells and a range in it (Shift)."""

import json
import re
import unittest

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import JS, need_node, run_js

T1, T2 = "daint%gpu", "daint%mc"
APP = f"const {{app}} = await import({json.dumps((JS / 'app.js').as_uri())});"


def entry(target, slug, n, run=None, **kw):
  """A run of a study's plan (/api/study/S) of point slug (n) on target, with its run (None: one to run)."""
  return {"target": target, "slug": slug, "values": {"n": n}, "have": {"": 0}, "run": run, **kw}


# n=1: on gpu one that completed and counts, an older one that failed; on mc never run. n=2: on gpu to run, on mc a problem
RUNS = [entry(T1, "n=1", 1, {"id": 4, "state": "failed", "batch": 1}), entry(T1, "n=1", 1, {"id": 5, "state": "completed", "batch": 1, "counts": True}, rep=1, have={"": 1}),
        entry(T2, "n=1", 1, never="QOSMaxNodePerJobLimit"), entry(T1, "n=2", 2, node_hours=2.5), entry(T2, "n=2", 2, problem="no value of size")]
STUDY = {"name": "s", "runs": RUNS, "axes": {"n": [1, 2]}, "repeats": 1, "batches": [{"id": 1, "kind": "try", "counts": True}]}


class ListTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def html(self, setup=""):
    """The list of STUDY (runsList), app set up so first."""
    return run_js("runs/list.js", f"(async () => {{ {APP} {setup}; return m.runsList({json.dumps(STUDY)}); }})()")

  def rows(self, html):
    """Its rows: ('grp', point) of a point, ('cell', target, point) of a cell, ('sub', run id) of one of a cell's others."""
    out = []
    for tr in re.findall(r"<tr[^>]*>", html.split("</thead>")[1]):
      m = re.search(r'data-ct="([^"]*)" data-cp="([^"]*)"', tr)
      out.append(("cell", m[1], m[2]) if m else ("sub", int(re.search(r'data-rid="(\d+)"', tr)[1])) if "lsub" in tr else ("grp",))
    return out

  def test_grouped_by_point(self):
    """A group row per point (its tick of the point on every machine, its values, its cells' states counted), then a row per
    machine; the cell's row: its state, its run (r1 #5), its Try, n/of, others; never run: why; to run: ~nh, never run…;
    a problem: it."""
    html = self.html()
    self.assertEqual(self.rows(html), [("grp",), ("cell", T1, "n=1"), ("cell", T2, "n=1"), ("grp",), ("cell", T1, "n=2"), ("cell", T2, "n=2")])
    self.assertIn('<input type="checkbox" data-ptsel="n=1"', html)
    self.assertIn('data-lfold="n=1" aria-expanded="true"', html)
    self.assertIn('<span class="gv mono">n 1</span>', html)
    self.assertIn('<span class="chips"><span class="badge s-completed">1 completed</span><span class="badge s-never-run">1 never run</span></span>', html)
    self.assertIn('<span class="chips"><span class="badge s-problem">1 cannot run</span><span class="badge s-new hollow">1 to run</span></span>', html)
    done = re.search(r'<tr class="rc" data-ct="daint%gpu" data-cp="n=1".*?</tr>', html, re.S)[0]
    self.assertIn('data-rid="5"', done)
    self.assertIn('<td class="mach" title="daint%gpu">daint <b>gpu</b></td>', done)
    self.assertIn(">r1</a> <span class=\"meta\">#5</span>", done)
    self.assertIn(">Try #1</a>", done)
    self.assertIn(">1/1</span>", done)
    self.assertIn('data-older="daint%gpu n=1" aria-expanded="false"', done)
    nv = re.search(r'<tr class="nvr" data-ct="daint%mc" data-cp="n=1".*?</tr>', html, re.S)[0]
    self.assertIn('<span class="why">QOSMaxNodePerJobLimit</span>', nv)
    todo = re.search(r'<tr data-ct="daint%gpu" data-cp="n=2".*?</tr>', html, re.S)[0]
    self.assertIn('badge s-new hollow">to run<', todo)
    self.assertIn(">~2.50 nh<", todo)
    self.assertIn('data-run="nevercell"', todo)
    self.assertIn("no value of size", re.search(r'<tr data-ct="daint%mc" data-cp="n=2".*?</tr>', html, re.S)[0])

  def test_others_and_folded(self):
    """A cell's others opened: a row each below it (its tick, why it is not shown); a point folded: its group row only, how
    many of it are chosen; chosen: marked, ticked."""
    html = self.html(f"app.runOlder.add('{T1} n=1')")
    self.assertEqual(self.rows(html)[:4], [("grp",), ("cell", T1, "n=1"), ("sub", 4), ("cell", T2, "n=1")])
    self.assertIn('<input type="checkbox" data-rsel="4"', html)
    self.assertIn(">not shown: failed</td>", html)
    html = self.html(f"app.runFolded.add('n=1'); app.runChosen.set('c:{T2} n=1', {{t: '{T2}', p: 'n=1', id: null}}); app.runChosen.set('r:4', {{id: 4}})")
    self.assertEqual(self.rows(html), [("grp",), ("grp",), ("cell", T1, "n=2"), ("cell", T2, "n=2")])
    self.assertIn('data-lfold="n=1" aria-expanded="false"', html)
    self.assertIn('<span class="meta"> · 2 chosen</span>', html)
    html = self.html(f"app.runChosen.set('c:{T2} n=1', {{t: '{T2}', p: 'n=1', id: null}})")
    self.assertIn('<tr class="nvr chosen" data-ct="daint%mc" data-cp="n=1" aria-selected="true"', html)
    self.assertIn('data-ptsel="n=1" title="Choose this point on every machine shown (or none): the buttons above act on the chosen" aria-label="choose n=1" data-some>', html)

  def test_order_and_range(self):
    """The list's cells in its order, a folded point's left out; Shift: the cells from one to another in that order."""
    rows = f"const {{pointRows}} = await import({json.dumps((JS / 'runs/facts.js').as_uri())}); const rows = pointRows({json.dumps(RUNS)});"
    self.assertEqual(run_js("runs/list.js", f"(async () => {{ {rows} return [m.listCells(rows, ['{T1}', '{T2}']), m.listCells(rows, ['{T1}', '{T2}'], new Set(['n=1']))]; }})()"),
                     [[[T1, "n=1"], [T2, "n=1"], [T1, "n=2"], [T2, "n=2"]], [[T1, "n=2"], [T2, "n=2"]]])
    cells = [["a", "1"], ["b", "1"], ["a", "2"], ["b", "2"]]
    self.assertEqual(run_js("runs/list.js", f"m.listRange({json.dumps(cells)}, ['b', '2'], ['b', '1'])"), [["b", "1"], ["a", "2"], ["b", "2"]])
    self.assertEqual(run_js("runs/list.js", f"m.listRange({json.dumps(cells)}, ['c', '9'], ['a', '2'])"), [["a", "2"]])


class RunsAsTest(unittest.TestCase):
  """Runs as a list in the URL (as=list; on Runs only), else as last chosen in this browser (none: the matrix)."""

  def setUp(self):
    need_node(self)

  def test_in_the_url(self):
    parse = lambda h: run_js("lib/route.js", f"m.parseRoute({h!r})")
    self.assertEqual([parse(h)["as"] for h in ("#/runs/demo/runs?as=list", "#/runs/demo/runs", "#/runs/demo/runs?as=x", "#/runs/demo?as=list", "#/runs/demo/plot?as=list")],
                     ["list", None, None, None, None])
    for h in ("#/runs/demo/runs?as=list", "#/runs/demo/runs?as=list&batch=3&open=5"):
      self.assertEqual(run_js("lib/route.js", f"m.formatRoute(m.parseRoute({h!r}))"), h)
    self.assertEqual(run_js("lib/route.js", "m.formatRoute({view: 'runs', study: 'demo', tab: 'verify', as: 'list'})"), "#/runs/demo/verify")

  def test_the_last_choice(self):
    """None in the URL: as chosen last (kept in this browser), else the matrix; the URL's first."""
    store = "globalThis.localStorage = {v: {}, getItem(k) { return this.v[k] ?? null; }, setItem(k, x) { this.v[k] = x; }};"
    self.assertEqual(run_js("runs/list.js", f"(async () => {{ {APP} const a = m.runsAs(); {store} const b = m.runsAs(); localStorage.setItem('shipyard.runsas', 'list'); const c = m.runsAs(); app.runAs = 'matrix'; return [a, b, c, m.runsAs()]; }})()"),
                     ["matrix", "matrix", "list", "matrix"])


if __name__ == "__main__":
  unittest.main()
