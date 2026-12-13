"""The page's pure logic, its modules imported in node (tests/jsrun.py): machines and codes by title (lib/names.js)."""

import unittest

from tests.jsrun import need_node, run_js


class NamesTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def test_imports_without_a_dom(self):
    self.assertEqual(run_js("lib/names.js", "Object.keys(m).sort()"),
                     ["buildT", "cT", "inOrder", "mT", "nameHtml", "reasonText", "setTitles", "shownVal", "specWord", "tT", "targetHtml",
                      "titleOf"])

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

  def test_targets_and_codes(self):
    """A target by its machine's title (the environment as it is); a code by its title."""
    got = run_js("lib/names.js", """(m.setTitles({machines: {'3': 'Daint GPU', local: 'local'}, codes: {'7': 'Kokkos'}}),
      [m.tT('3%gnu'), m.tT('3'), m.tT('local%default'), m.tT('9%x'), m.mT('3'), m.cT('7'), m.cT('demo'),
       m.targetHtml('3%gnu'), m.targetHtml('local%default')])""")
    self.assertEqual(got, ["Daint GPU%gnu", "Daint GPU", "local%default", "9%x", "Daint GPU", "Kokkos", "demo",
                           '<span title="id 3">Daint GPU</span>%gnu', "local%default"])

  def test_builds_and_values(self):
    """A build of a study (CODE:VARIANT, @REF) by its code's title; a point's value code by its title, the others as
    they are."""
    got = run_js("lib/names.js", """(m.setTitles({machines: {}, codes: {'7': 'Kokkos', demo: 'demo'}}),
      [m.buildT('7:default'), m.buildT('7:dbg@v1.2'), m.buildT('demo:x'), m.buildT('7'), m.buildT(''),
       m.shownVal('code', '7'), m.shownVal('variant', '7'), m.shownVal('n', 7), m.shownVal('code', 7)])""")
    self.assertEqual(got, ["Kokkos:default", "Kokkos:dbg@v1.2", "demo:x", "Kokkos", "", "Kokkos", "7", 7, 7])

  def test_spec_word(self):
    """What one types in a spec: the title if it is one word, else the id."""
    got = run_js("lib/names.js", """(m.setTitles({machines: {'3': 'Daint GPU', '4': 'Alps', local: 'local'}, codes: {}}),
      [m.specWord('machines', '3'), m.specWord('machines', '4'), m.specWord('machines', 'local'), m.specWord('codes', 'x')])""")
    self.assertEqual(got, ["3", "Alps", "local", "x"])

  def test_reason_text(self):
    """A cell's reasons name the codes it needs by id (the server's): shown by title; the others as they are."""
    got = run_js("lib/names.js", """(m.setTitles({machines: {}, codes: {'7': 'Kokkos', demo: 'demo'}}),
      ['7 stale', '7 rebuilt', '7 not built', 'code changed', 'renamed: built as 7:default', 'demo stale'].map(m.reasonText))""")
    self.assertEqual(got, ["Kokkos stale", "Kokkos rebuilt", "Kokkos not built", "code changed", "renamed: built as 7:default",
                           "demo stale"])


if __name__ == "__main__":
  unittest.main()
