"""The page's pure logic, its modules imported in node (tests/jsrun.py): machines and codes by title (lib/names.js)."""

import unittest

from tests.jsrun import need_node, run_js


class NamesTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def test_imports_without_a_dom(self):
    self.assertEqual(run_js("lib/names.js", "Object.keys(m).sort()"), ["inOrder", "nameHtml", "setTitles", "titleOf"])

  def test_title_of(self):
    self.assertEqual(run_js("lib/names.js", "m.titleOf('machines', 'daint')"), "daint")  # (none known: the id)
    got = run_js("lib/names.js", """(m.setTitles({machines: {'3': 'Daint GPU', local: 'local'}, codes: {q: 'Q<x>'}}),
      [m.titleOf('machines', '3'), m.titleOf('machines', '4'), m.titleOf('codes', '3'), m.nameHtml('machines', '3'),
       m.nameHtml('machines', 'local'), m.nameHtml('codes', 'q')])""")
    self.assertEqual(got, ["Daint GPU", "4", "3", '<span title="id 3">Daint GPU</span>', "local",
                           '<span title="id q">Q&lt;x&gt;</span>'])
    self.assertEqual(run_js("lib/names.js", "(m.setTitles({machines: {'3': 'A'}}), m.setTitles(undefined), m.titleOf('machines', '3'))"), "A")

  def test_in_order(self):
    """The server's order, not JSON's (number keys first); keys it does not list after."""
    self.assertEqual(run_js("lib/names.js", "m.inOrder({'10': 1, '2': 2, a: 3}, ['a', '2', '10']).map(([k]) => k)"), ["a", "2", "10"])
    self.assertEqual(run_js("lib/names.js", "m.inOrder({'10': 1, b: 2, a: 3}, ['a', 'gone']).map(([k]) => k)"), ["a", "10", "b"])
    self.assertEqual(run_js("lib/names.js", "m.inOrder({x: 1}, undefined)"), [["x", 1]])


if __name__ == "__main__":
  unittest.main()
