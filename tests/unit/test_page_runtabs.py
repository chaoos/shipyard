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


if __name__ == "__main__":
  unittest.main()
