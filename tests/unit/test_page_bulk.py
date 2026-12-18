"""The commands for the chosen on Runs, in node (runs/bulk.js): of the chosen what each acts on (runs, or cells: a point on a
machine), how many (a run chosen twice once), what each leaves out and why, with the command that fits those instead; what
a command that acts on none of them says; Try again or Run again by the Tries and Runs they are of."""

import json
import unittest

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import need_node, run_js
from tests.unit.test_page_chosen import A, B, plan, run


def entry(target, slug, id_, state="completed", **x):
  r = run(target, slug, id_, state, counts=x.pop("counts", state not in ("failed", "timeout", "cancelled")))
  r["run"].update(x)
  return r


# a: on A, n=1 completed (1), n=2 failed and outdated (2), n=3 waiting (3), n=4 completed set not to count (4), n=5 completed outdated and
# missing files (5, of a Try); on B n=2 to run, n=3 never run; a run no longer in the study (9)
D = plan(entry(A, "n=1", 1, batch=7), entry(A, "n=2", 2, "failed", outdated=["the job script changed"], batch=7), entry(A, "n=3", 3, "waiting", batch=7),
         entry(A, "n=4", 4, counts=False, off=True, batch=7), entry(A, "n=5", 5, outdated=["the job script changed"], fetchable=True, batch=8),
         todo=[(B, "n=2")], never=[(B, "n=3", "QOSMaxNodePerJobLimit")], gone=[{**entry(A, "n=9", 9, batch=7), "gone": "no longer a point"}])
D["batches"] = [{"id": 7, "kind": "run"}, {"id": 8, "kind": "try"}]
CELLS = [[A, f"n={i}"] for i in range(1, 6)] + [[B, "n=2"], [B, "n=3"]]


class BulkTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def of(self, cells=CELLS, runs=(9, 1), expr="return m.bulkOf(items);"):
    """bulkOf of the cells and runs chosen in D."""
    return run_js("runs/bulk.js", f"""(async () => {{ const c = await import({json.dumps((support.SRC / 'shipyard/static/js/runs/chosen.js').as_uri())});
      const d = {json.dumps(D)}, sel = new Map(); c.chooseCells(sel, d, {json.dumps(list(cells))}, true); for (const id of {json.dumps(list(runs))}) c.chooseRun(sel, id, true);
      const items = c.resolveChosen(sel, d).items; {expr} }})()""")

  def test_what_each_acts_on(self):
    """Of 8 chosen (run 1 chosen as its cell's and by itself: once): each command's runs or cells, in the order chosen."""
    got = self.of()
    self.assertEqual(got["n"], 8)
    acts = {k: v["cells"] or v["ids"] for k, v in got["of"].items()}
    self.assertEqual(acts, {
      "run": [[B, "n=2"]], "try": [[A, "n=1"], [A, "n=2"], [A, "n=4"], [A, "n=5"], [B, "n=2"]], "again": [1, 2, 4, 5],
      "cancel": [3], "count": [4], "nocount": [1, 3, 5, 9], "accept": [5], "unaccept": [], "fetch": [5], "give": [],
      "never": [[A, f"n={i}"] for i in range(1, 6)] + [[B, "n=2"]], "rules": [[B, "n=3"]], "delete": [1, 2, 4, 5, 9], "open": [1, 2, 3, 4, 5, 9]})
    self.assertEqual({k: v["n"] for k, v in got["of"].items()}, {k: len(v) for k, v in acts.items()})

  def test_what_each_leaves_out(self):
    """Why, by reason, with the command that fits them: under way (Cancel first), to run (Run…), …"""
    left = {k: dict(v["left"]) for k, v in self.of()["of"].items()}
    self.assertEqual(left["run"], {"already has its runs": 5, "never run there": 1, "no longer in the study": 1})
    self.assertEqual(left["try"], {"under way (Cancel first)": 1, "never run there": 1, "no longer in the study": 1})
    self.assertEqual(left["again"], {"under way (Cancel first)": 1, "to run: nothing ran (Run…)": 1, "never run: nothing ran": 1, "no longer in the study": 1})
    self.assertEqual(left["cancel"], {"not under way": 7})
    self.assertEqual(left["count"], {"counts already": 4, "failed or cancelled: does not count anyway": 1, "to run: nothing ran (Run…)": 1, "never run: nothing ran": 1})
    self.assertEqual(left["nocount"], {"failed or cancelled: does not count anyway": 1, "not to count already": 1, "to run: nothing ran (Run…)": 1, "never run: nothing ran": 1})
    self.assertEqual(left["delete"], {"under way (Cancel first)": 1, "to run: nothing ran (Run…)": 1, "never run: nothing ran": 1})
    self.assertEqual(left["never"], {"never run already": 1, "no longer in the study": 1})
    self.assertEqual(left["accept"], {"not outdated": 4, "failed or cancelled: does not count anyway": 1, "to run: nothing ran (Run…)": 1, "never run: nothing ran": 1})

  def test_said(self):
    """What it leaves out, in a line; one that acts on none: why (of one chosen, its reason)."""
    self.assertEqual(self.of(expr="const b = m.bulkOf(items); return [m.leftText(b.of.cancel, b.n), m.leftText(b.of.open, b.n), m.noneText('unaccept', b.of.unaccept, b.n)];"),
                     ["7 of the 8 chosen: 7 not under way", "2 of the 8 chosen: 1 to run: nothing ran (Run…) · 1 never run: nothing ran",
                      "None of the 8 chosen is accepted as current (6 not accepted as current · 1 to run: nothing ran (Run…) · 1 never run: nothing ran)"])
    self.assertEqual(self.of(cells=[[A, "n=3"]], runs=(), expr="const b = m.bulkOf(items); return [m.noneText('cancel', b.of.count, b.n), m.leftText(b.of.cancel, b.n)];"),
                     ["The one chosen: counts already", ""])

  def test_again_of_tries_or_runs(self):
    """Try again of runs all of Tries; Run again of any of a Run; none: Run."""
    expr = "const b = m.bulkOf(items); return m.againKind(d, b.of.again.its);".replace("d,", f"{json.dumps(D)},")
    self.assertEqual(self.of(cells=[[A, "n=5"]], runs=(), expr=expr), "Try")
    self.assertEqual(self.of(cells=[[A, "n=5"], [A, "n=1"]], runs=(), expr=expr), "Run")
    self.assertEqual(self.of(cells=[[B, "n=2"]], runs=(), expr=expr), "Run")


if __name__ == "__main__":
  unittest.main()
