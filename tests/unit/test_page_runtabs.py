"""A study's run tabs, worked out (runs/tabfacts.js, in node): which are open after a route (a link keeps those open, Back and a
URL as it is say them all, a tab closed is never opened again by Back), which fit in the strip's line, what a tab says."""

import json
import unittest

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import need_node, run_js


class RunTabsFactsTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def js(self, expr):
    return run_js("runs/tabfacts.js", expr)

  def after(self, cur, r, **kw):
    opts = ", ".join(f"{k}: {v}" for k, v in kw.items())
    return self.js(f"m.tabsAfter({json.dumps(cur)}, {json.dumps(r)}, {{{opts}}})")

  def test_tabs_after_a_link(self):
    """A link, a command: those open stay; the run it shows opened, last; one already open stays where it is; open: all of them."""
    self.assertEqual(self.after([4, 9], {"open": None, "run": None}), [4, 9])
    self.assertEqual(self.after([4, 9], {"open": None, "run": 7}), [4, 9, 7])
    self.assertEqual(self.after([4, 9, 7], {"open": None, "run": 4}), [4, 9, 7])
    self.assertEqual(self.after([4, 9], {"open": [9, 3], "run": None}), [9, 3])
    self.assertEqual(self.after([4], {"open": None, "run": 4}, closed="new Set([4])"), [4])  # (opened again by a link: open)

  def test_tabs_after_back(self):
    """Back, Forward, a URL as it is: the tabs it names, no others; one closed since stays closed, the run it shows too."""
    self.assertEqual(self.after([4, 9], {"open": None, "run": None}, exact="true"), [])  # (Back right after opening: closed again)
    self.assertEqual(self.after([4], {"open": [4, 9], "run": 9}, exact="true"), [4, 9])
    self.assertEqual(self.after([], {"open": None, "run": 9}, exact="true"), [9])  # (a URL loaded: its run)
    self.assertEqual(self.after([4], {"open": [4, 9], "run": 9}, exact="true", closed="new Set([9])"), [4])  # (Back never reopens)
    self.assertEqual(self.after([], {"open": [5, 5, 6], "run": None}, exact="true"), [5, 6])

  def test_fit(self):
    """All that fit; else the first that fit with 'N more' beside them; the one shown always there, in place of the last."""
    fit = lambda ws, room, more, active=-1: self.js(f"m.fitTabs({json.dumps(ws)}, {room}, {more}, {active})")
    self.assertEqual(fit([100, 100, 100], 300, 60), [0, 1, 2])
    self.assertEqual(fit([100, 100, 100, 100], 300, 60), [0, 1])
    self.assertEqual(fit([100, 100, 100, 100], 300, 60, 3), [0, 3])
    self.assertEqual(fit([100, 100, 100, 100], 300, 60, 1), [0, 1])
    self.assertEqual(fit([400, 100], 300, 60, 0), [0])  # (too wide alone: there all the same)
    self.assertEqual(fit([100, 100], 50, 60), [])

  def test_label(self):
    """'#435 a100 · nodes 1': its id, its environment's short name, the values of its point that vary in the study."""
    self.assertEqual(self.js("m.runTabLabel(435, 'a100', [['nodes', '1']])"), "#435 a100 · nodes 1")
    self.assertEqual(self.js("m.runTabLabel(442, 'gpu/mi300', [['nodes', '8'], ['kind', 'weak']])"), "#442 gpu/mi300 · nodes 8 · kind weak")
    self.assertEqual(self.js("m.runTabLabel(7, '', [])"), "#7")
    axes = {"nodes": [1, 2, 4], "size": ["64x64", "64x64"], "kind": ["strong", "weak"], "w": [0, 1]}
    self.assertEqual(self.js(f"m.varyingNames({json.dumps(axes)}, ['kind', 'w'])"), ["nodes"])
    self.assertEqual(self.js("m.varyingNames(undefined)"), [])


if __name__ == "__main__":
  unittest.main()
