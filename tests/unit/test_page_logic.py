"""The page's pure logic, its modules imported in node (tests/jsrun.py): machines and codes by title (lib/names.js), the
Builds filter (lib/filter.js), a run's facts (runs/facts.js: outdated, the order of the counts)."""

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


class FilterTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def ok(self, q, cell, titles="{machines: {'3': 'Alps'}, codes: {demo: 'Demo-app'}}"):
    return run_js("lib/filter.js", f"m.queryOk({cell}, m.parseQuery({q!r}), {titles})")

  def test_imports_without_a_dom(self):
    self.assertEqual(run_js("lib/filter.js", "Object.keys(m).sort()"), ["parseQuery", "queryOk", "specSplits"])

  def test_id_or_title(self):
    """A machine or code by its id or by its title, globs on either; the environment after either."""
    c = "{code: 'demo', machine: '3%gnu', variant: 'default'}"
    for q in ("demo@Alps", "demo@3", "demo@Al*", "@Alps%gnu", "@3%gnu", "Demo-app@Alps", "Demo*:default", "demo@A*%g*", ""):
      with self.subTest(q=q):
        self.assertTrue(self.ok(q, c))
    for q in ("demo@Alps%cray", "demo@alps", "@Daint", "Demo-app:debug", "x@3", "@Alps:debug"):
      with self.subTest(q=q):
        self.assertFalse(self.ok(q, c))
    self.assertFalse(self.ok("demo@Alps", c, "undefined"))  # (no titles: ids only)
    self.assertTrue(self.ok("demo@3", c, "undefined"))

  def test_parse_query(self):
    """Terms separated by spaces or commas; a term with a colon after its machine: a reading each."""
    self.assertEqual(run_js("lib/filter.js", "['', ' , ', 'a', 'a b,c', 'a,, b', 'q@d%gnu:12'].map(q => m.parseQuery(q).length)"),
                     [0, 0, 1, 3, 2, 2])

  def test_the_spec(self):
    """The CLI's code@machine%env:variant."""
    c = "{code: 'quda', machine: 'daint%gnu', variant: 'debug'}"
    for q, ok in (("quda@daint", True), ("quda@daint%cray", False), ("*@*%gnu", True), ("quda:debug@mi300", False),
                  ("quda:debug", True), (":release", False)):
      with self.subTest(q=q):
        self.assertEqual(self.ok(q, c), ok)

  def test_spec_readings(self):
    """Today's meaning kept: colons in an environment, either order of variant and machine, several terms or'd."""
    c = "{code: 'quda', machine: 'daint%gnu:12', variant: 'debug'}"
    for q in ("quda@daint%gnu:12:debug", "quda:debug@daint", "*@*%gnu*", "nope quda", "nope,@daint"):
      with self.subTest(q=q):
        self.assertTrue(self.ok(q, c))
    for q in ("quda@daint%cray", "quda:debug@mi300", "quda@daint:release"):
      with self.subTest(q=q):
        self.assertFalse(self.ok(q, c))


class RunFactsTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def test_outdated_of_either_shape(self):
    """A run of the plan (its run's outdated) and one of /runs (its own)."""
    self.assertEqual(run_js("runs/facts.js", "m.outdatedOf({run: {outdated: ['a']}})"), ["a"])
    self.assertEqual(run_js("runs/facts.js", "m.outdatedOf({outdated: ['b'], run: {}})"), ["b"])
    self.assertEqual(run_js("runs/facts.js", "[m.outdatedOf({}), m.outdatedOf(null), m.isOutdated({outdated: []}), m.isOutdated({run: {outdated: ['c']}})]"),
                     [[], [], False, True])

  def test_old_why(self):
    """As the Results table reads it: a run the study no longer has, or one of its points, outdated too."""
    got = run_js("runs/facts.js", """[m.oldWhy({run: {outdated: ['x']}, outdated: null}), m.oldWhy({gone: 'g', run: {state: 'completed'}}),
      m.oldWhy({slug: 'n=1', run: {points: [{}], subs_gone: ['n=1']}}), m.oldWhy({run: null})]""")
    self.assertEqual(got, [["x"], ["g"], ["no longer one of the study's points"], []])

  def test_count_entries(self):
    self.assertEqual(run_js("runs/facts.js", "m.countEntries({new: 1, completed: 2, failed: 1}).map(([k]) => k)"), ["completed", "failed", "new"])
    self.assertEqual(run_js("runs/facts.js", "m.countEntries({odd: 1, new: 1, outdated: 1, running: 1}).map(([k]) => k)"),
                     ["running", "outdated", "new", "odd"])


if __name__ == "__main__":
  unittest.main()
