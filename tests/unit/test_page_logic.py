"""The page's pure logic, its modules imported in node (tests/jsrun.py): machines and codes by title (lib/names.js), the
Builds filter (lib/filter.js), a selection of runs as text (lib/selection.js, as the server), the routes (lib/route.js), a run's facts (runs/facts.js: outdated, the order of the
counts, the outdated runs counted, the studies' filter), a study's counts as chips (runs/chips.js), where a code is built and what its by tables are for (config/where.js), a path shortened
and a time ago with the time itself (lib/util.js), the draft check's calls (lib/draft.js), where a problem is in the study's
form (form/spots.js), a log's lines (lib/logline.js: the timestamps), the values a text uses (form/phnames.js, as the server), the configuration editor's checks as typed (config/rules.js), the step of an error's TOML path (config/tomlpath.js), the browser tab's title (lib/title.js), values that vary together (lib/paired.js), a line of the event log (lib/eventline.js)."""

import json
import re
import unittest
from types import SimpleNamespace

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import JS, need_node, run_js
from tests.unit.test_params_names import SH_PATHS

from shipyard.runs.steps import step_at_text
from shipyard.studies import Study, calc_names, is_spec, parse_selection, patch_names, ph_names, selection_text


class NamesTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def test_parts_of_a_name(self):
    """An environment's or variant's name in its parts (util.js), escaped: a break after each '/', what leads it in the first."""
    self.assertEqual(run_js("lib/util.js", "[m.partsHtml('a/b<c'), m.partsHtml('gnu', '%'), m.partsHtml('x/y', '<i></i>:')]"),
                     ['<span class="ep">a/</span><wbr><span class="ep">b&lt;c</span>', '<span class="ep">%gnu</span>',
                      '<span class="ep"><i></i>:x/</span><wbr><span class="ep">y</span>'])

  def test_imports_without_a_dom(self):
    self.assertEqual(run_js("lib/names.js", "Object.keys(m).sort()"),
                     ["JOB_FOR", "JOB_OF", "buildMsgT", "buildT", "buildsT", "cT", "inOrder", "instT", "mT", "msgT", "nameHtml", "reasonText", "setTitles", "shownNames", "shownVal", "sizeNames", "specWord", "tT", "targetHtml",
                      "titleOf", "valueTitle"])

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

  def test_the_whole_size_by_its_name(self):
    """{global_size} of a scaling: the key size shown by it, and global_size beside it left out (the same); a study without
    the alias as it is. The form: the one given and the one worked out (sizeNames)."""
    got = run_js("lib/names.js", """[m.valueTitle('size', true), m.valueTitle('local_size', true), m.valueTitle('size', false), m.valueTitle('size'),
      m.shownNames(['nodes', 'size', 'local_size', 'global_size'], true), m.shownNames(['global_size', 'n'], true), m.shownNames(['size', 'global_size'], false)]""")
    self.assertEqual(got, ["global_size", "local_size", "size", "size", ["nodes", "size", "local_size"], ["global_size", "n"], ["size", "global_size"]])
    self.assertEqual(run_js("lib/names.js", "[m.sizeNames({kind: 'strong', over: 'nodes'}), m.sizeNames({kind: 'weak', over: ' gpus '})]"),
                     [{"given": "global_size", "derived": "local_size", "how": "global size / nodes"},
                      {"given": "local_size", "derived": "global_size", "how": "local size × gpus"}])

  def test_builds_and_values(self):
    """A build of a study (CODE:VARIANT, @REF) by its code's title; a point's value code by its title, the others as
    they are."""
    got = run_js("lib/names.js", """(m.setTitles({machines: {}, codes: {'7': 'Kokkos', demo: 'demo'}}),
      [m.buildT('7:default'), m.buildT('7:dbg@v1.2'), m.buildT('demo:x'), m.buildT('7'), m.buildT(''),
       m.shownVal('code', '7'), m.shownVal('variant', '7'), m.shownVal('n', 7), m.shownVal('code', 7)])""")
    self.assertEqual(got, ["Kokkos:default", "Kokkos:dbg@v1.2", "demo:x", "Kokkos", "", "Kokkos", "7", 7, 7])

  def test_instances(self):
    """What a run runs (its instance): of one build as it is; of a run group each by its code's title (of some of its
    builds only: CODE:VARIANT|)."""
    got = run_js("lib/names.js", """(m.setTitles({machines: {}, codes: {'7': 'Kokkos'}}),
      ['default[N=4]', '7:default|demo:dbg', '7:default|', '', null].map(m.instT))""")
    self.assertEqual(got, ["default[N=4]", "Kokkos:default + demo:dbg", "Kokkos:default", "", ""])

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

  MSGS = [  # (a server's message of a study's job script; by title on the page; on the command line)
    ("the job script for 3, 4%gnu:12, line 2: {3}: x", "the job script for Daint GPU, Alps%gnu:12, line 2: {3}: x", "the job script for Daint GPU [3], Alps%gnu:12 [4%gnu:12], line 2: {3}: x"),
    ("job script for 3: what each run runs", "job script for Daint GPU: what each run runs", "job script for Daint GPU [3]: what each run runs"),
    ("s: the job script of 7, line 3: x of 7", "s: the job script of Kokkos, line 3: x of 7", "s: the job script of Kokkos [7], line 3: x of 7"),
    ("the job script for 3 of run group 2 (7:a + demo:b), line 3: x", "the job script for Daint GPU of run group 2 (Kokkos:a + demo:b), line 3: x",
     "the job script for Daint GPU [3] of run group 2 (Kokkos:a [7:a] + demo:b), line 3: x"),
    ("the job script for no machine of 7 loads", "the job script for no machine of Kokkos loads", "the job script for no machine of Kokkos [7] loads"),
    ("4 n=1: the launch command on 3 (srun 3) needs the number of tasks: set *tasks per run* for 3, or #SBATCH --ntasks in the job script of 7",
     "Alps n=1: the launch command on Daint GPU (srun 3) needs the number of tasks: set *tasks per run* for Daint GPU, or #SBATCH --ntasks in the job script of Kokkos",
     "Alps [4] n=1: the launch command on Daint GPU [3] (srun 3) needs the number of tasks: set *tasks per run* for Daint GPU [3], or #SBATCH --ntasks in the job script of Kokkos [7]"),
    ("SLURM_PROCID: not on 3, 4 (no Slurm), so", "SLURM_PROCID: not on Daint GPU, Alps (no Slurm), so", "SLURM_PROCID: not on Daint GPU [3], Alps [4] (no Slurm), so"),
    ("and runs have several tasks (3: 4, 4%x: 8): the", "and runs have several tasks (Daint GPU: 4, Alps%x: 8): the", "and runs have several tasks (Daint GPU [3]: 4, Alps%x [4%x]: 8): the"),
    ("output file a: 2 runs on 3 write the same file", "output file a: 2 runs on Daint GPU write the same file", "output file a: 2 runs on Daint GPU [3] write the same file"),
    ("output file a: run 3 on 3 (n=1) is", "output file a: run 3 on Daint GPU (n=1) is", "output file a: run 3 on Daint GPU [3] (n=1) is"),
    ("the job script, line 3: x 7 on 3 for 4", None, None), ("the job script loads no environment", None, None), ("n: 7 values", None, None),
  ]

  def test_messages_by_title(self):
    """The machines, and the code or run group, a problem of a job script names: by title; the rest as it is."""
    from shipyard.cli.text import said
    titles = {"machines": {"3": "Daint GPU", "4": "Alps"}, "codes": {"7": "Kokkos", "demo": "demo"}}
    got = run_js("lib/names.js", f"(m.setTitles({json.dumps(titles)}), {json.dumps([x[0] for x in self.MSGS])}.map(m.msgT))")
    for (msg, page, line), g in zip(self.MSGS, got):
      with self.subTest(msg):
        self.assertEqual(g, page or msg)
        self.assertEqual(said(titles, msg), line or msg)
        self.assertEqual(said({}, msg), msg)
    self.assertEqual(run_js("lib/names.js", "[m.msgT(undefined), m.msgT(null)]"), ["", ""])

  def test_build_messages_by_title(self):
    """The machine, the code and the builds a build's error names: by title (the environment, the variant as they are); a
    number or a name that is no id of one, or not said to be, as it is."""
    msgs = [
      ("the environment (env.sh) failed on 3%meson: line 6: Ninja (exit code 127: command not found)", "the environment (env.sh) failed on Daint GPU%meson: line 6: Ninja (exit code 127: command not found)"),
      ("environment variables not set on 3%gnu/12: MPI_HOME, GCC", "environment variables not set on Daint GPU%gnu/12: MPI_HOME, GCC"),
      ("needs 7:default, which is not built (installed) on 3%gnu", "needs Kokkos:default, which is not built (installed) on Daint GPU%gnu"),
      ("7@3%gnu:dbg needs 8:default, which was never built there (update with its needs)", "Kokkos@Daint GPU%gnu:dbg needs RAJA:default, which was never built there (update with its needs)"),
      ("7@3:default: no build command (codes.7.build)", "Kokkos@Daint GPU:default: no build command (codes.7.build)"),
      ("3: Connection closed by UNKNOWN port 65535", "Daint GPU: Connection closed by UNKNOWN port 65535"), ("7: circular needs (7 -> 8 -> 7)", "Kokkos: circular needs (7 -> 8 -> 7)"),
      ("7:dbg is not built on 3%gnu", "Kokkos:dbg is not built on Daint GPU%gnu"), ("tunnel: 3 lets shipyard forward no port", "tunnel: Daint GPU lets shipyard forward no port"),
      ("3 has no environment, so nothing is built there", "Daint GPU has no environment, so nothing is built there"),
      *[(x, x) for x in ("exit code 3", "3 of 7 tests failed", "build 3 (that it needs) did not succeed", "git@3.example.org: denied", "me@3: denied", "failed on 3.4: x", "failed on 3/x", "9: gone")]]
    titles = {"machines": {"3": "Daint GPU"}, "codes": {"3": "Other", "7": "Kokkos", "8": "RAJA"}}
    got = run_js("lib/names.js", f"(m.setTitles({json.dumps(titles)}), {json.dumps([x[0] for x in msgs])}.map(m.buildMsgT))")
    for (msg, page), g in zip(msgs, got):
      with self.subTest(msg):
        self.assertEqual(g, page)
    self.assertEqual(run_js("lib/names.js", "[m.buildMsgT(undefined), m.buildMsgT('3: x')]"), ["", "3: x"])

  def test_first_line_of_a_description(self):
    """Its first line with text, without its marks or a list's dot (' · · ' in a list otherwise)."""
    got = run_js("lib/md.js", """['- **CPU:** 2× EPYC\\n- x', '\\n\\n* a', '| | |\\n|---|---|\\n| a | b |', '# T · x', '- \\n- b', '', null].map(m.mdLine)""")
    self.assertEqual(got, ["CPU: 2× EPYC", "a", "a · b", "T · x", "b", "", ""])


class FilterTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def ok(self, q, cell, titles="{machines: {'3': 'Alps'}, codes: {demo: 'Demo-app'}}"):
    return run_js("lib/filter.js", f"m.queryOk({cell}, m.parseQuery({q!r}), {titles})")

  def test_imports_without_a_dom(self):
    self.assertEqual(run_js("lib/filter.js", "Object.keys(m).sort()"), ["filterFrom", "filterQuery", "instKey", "parseQuery", "queryOk"])  # (specSplits: lib/route.js)

  def test_inst_key(self):
    """A study's build of a variant: its variant, recipe and commit (either may be left out); a variant: null."""
    self.assertEqual(run_js("lib/filter.js", "m.instKey('default[+c9b1013cf909]#ddd10e08e395')"),
                     {"base": "default", "recipe": "c9b1013cf909", "commit": "ddd10e08e395"})
    self.assertEqual(run_js("lib/filter.js", "[m.instKey('dbg[]#ddd10e0'), m.instKey('dbg[+c9b1013cf909]')]"),
                     [{"base": "dbg", "recipe": None, "commit": "ddd10e0"}, {"base": "dbg", "recipe": "c9b1013cf909", "commit": None}])
    self.assertEqual(run_js("lib/filter.js", "[m.instKey('debug'), m.instKey('gnu:12'), m.instKey('a[x]'), m.instKey(undefined)]"), [None] * 4)

  def test_filter_in_the_url(self):
    """The filter as the URL's query: what is on of it; and back, a state not known: all, empty parts dropped."""
    self.assertEqual(run_js("lib/filter.js", "m.filterQuery({q: '', st: 'all', ms: [], cs: []})"), {})
    self.assertEqual(run_js("lib/filter.js", "m.filterQuery({q: 'a', st: 'failed', ms: ['x', 'y'], cs: []})"),
                     {"q": "a", "st": "failed", "m": "x,y"})
    self.assertEqual(run_js("lib/filter.js", "m.filterFrom({st: 'bogus', m: 'a,b'}, ['new', 'failed'])"),
                     {"q": "", "st": "all", "ms": ["a", "b"], "cs": []})
    self.assertEqual(run_js("lib/filter.js", "m.filterFrom({st: 'failed', c: ''}, ['failed']).st"), "failed")
    self.assertEqual(run_js("lib/filter.js", "m.filterFrom({q: 'x', m: ',a,,b,', c: 'c'}, [])"),
                     {"q": "x", "st": "all", "ms": ["a", "b"], "cs": ["c"]})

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

  def test_a_word_is_a_prefix(self):
    """A bare word: the start of the code, machine, environment or variant, or of a title, in any case; a spec (with
    @ : % * ?) as exact and case-sensitive as before."""
    c = "{code: 'quda', machine: 'daint%gnu', variant: 'meson'}"
    for q, ok in (("qud", True), ("QUDA", True), ("Dai", True), ("gnu", True), ("mes", True), ("uda", False),
                  ("xyz", False), ("QUDA@daint", False), ("quda@", True), ("qud@", False), ("*uda", True), ("xyz Mes", True)):
      with self.subTest(q=q):
        self.assertEqual(self.ok(q, c), ok)
    t = "{code: 'demo', machine: '3%gnu', variant: 'default'}"
    for q, ok in (("alp", True), ("ALPS", True), ("demo-a", True), ("3", True), ("lps", False), ("alp@", False)):
      with self.subTest(q=q):
        self.assertEqual(self.ok(q, t), ok)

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


class SelectionTest(unittest.TestCase):
  """A selection of runs as text (lib/selection.js): read and written as the server does (studies/selection.py)."""

  def setUp(self):
    need_node(self)

  def js(self, f, *args):
    return run_js("lib/selection.js", f"{json.dumps(args)}.map(x => {{ try {{ return ({f})(x); }} catch (e) {{ return 'wrong'; }} }})")

  def test_as_the_server(self):
    texts = ["", "current", " LATEST ", "all", "batches:12,14", "batches: #14, 12,12", "Batches : 3", "versions:7,3-5", "versions:v5-v3, 9", "versions:1-2,1-2",
             "all where state=completed machine=beverin|daint", 'latest where current="files missing" n=1 n=2 n=1', 'all where note="a \\"b\\" | c\\\\" x=',
             "all where a=b|", 'batches:3 where a=""', "versions:1 WHERE constructor=1", "all where x=a=b",
             "nope", "latest night", "all where", "batches:", "batches:x", "versions:3-", "all where x", 'all where x="a', "all where 1x=2", "currently"]

    def py(t):
      try:
        return parse_selection(t)
      except ValueError:
        return "wrong"
    got = self.js("m.parseSel", *texts)
    for t, x in zip(texts, got):
      with self.subTest(t):
        self.assertEqual(x, py(t))
    self.assertEqual(self.js("m.isSpec", *texts), [is_spec(t) for t in texts])
    sels = [x for x in got if x != "wrong"]
    self.assertEqual(self.js("m.selText", *sels), [selection_text(x) for x in sels])
    self.assertEqual(self.js("x => m.parseSel(m.selText(x))", *sels), sels)

  def test_ranges(self):
    self.assertEqual(self.js("m.rangesOf", [5, 3, 4, 9, 3], [], [2]), [[[3, 5], [9, 9]], [], [[2, 2]]])


class RouteTest(unittest.TestCase):
  """The page's routes (lib/route.js): a hash read into a route and written back, the same."""

  def setUp(self):
    need_node(self)

  def parse(self, h):
    return run_js("lib/route.js", f"m.parseRoute({h!r})")

  def test_imports_without_a_dom(self):
    self.assertEqual(run_js("lib/route.js", "Object.keys(m).sort()"), ["DATA_TABS", "cellHash", "formatRoute", "parseRoute", "specSplits"])

  def test_round_trips(self):
    """Each hash as written is the one its route writes, and its route read again is the same route."""
    for h in ("#atl:bad@scratchm%25default", "#/build/12?tab=env", "#/builds?q=quda&st=failed", "#/runs/demo/settings/script",
              "#/runs/demo/run/7", "#/config/codes/demo/where", "#/config/machines/_new",
              "#/runs/+new", "#/activity", "#/activity?study=2&who=shipyard", "#/activity?machine=beverin", "#/activity?code=demo&who=you",
              "#/builds", "#demo@local%25default?tab=why&q=demo%20x&m=local,3&c=demo", "#/runs", "#/runs/demo/plot",
              "#/runs/demo/verify", "#/runs/demo/runs", "#/runs/demo/runs?batch=12", "#/runs/demo/run/7?batch=12", "#/runs/demo",
              "#/runs/demo/results?data=batches:12,14", "#/runs/demo/plot?data=latest%20where%20state%3Dcompleted%20n%3D%221%202%22",
              "#/runs/demo/process?data=before%20the%20fix",
              "#/runs/demo/run/7?open=5,7", "#/runs/demo/run/7?batch=12&open=7,5", "#/runs/demo?open=5,7", "#/runs/demo/runs?batch=3&open=5",
              "#/runs/demo/settings/script?open=9", "#/runs/demo/plot?data=all&open=9",
              "#/config", "#/config/machines/local/toml", "#/config/codes/demo/history", "#/config/machines/local/test",
              "#/config/machines/_new/test", "#/config/cleanup", "#/config/cleanup?machine=local",
              "#/runs/dp/point/local%25a/n=1_step=a", "#/runs/dp/point/local%25a/n=1_step=a?att=7&popen=local%25b/n=2_step=a,local%25a/n=1_step=a",
              "#/runs/dp/points?popen=local/x", "#/runs/dp/settings?open=9&popen=local/x"):
      with self.subTest(h=h):
        self.assertEqual(run_js("lib/route.js", f"m.formatRoute(m.parseRoute({h!r}))"), h)
        self.assertTrue(run_js("lib/route.js", f"(r => JSON.stringify(m.parseRoute(m.formatRoute(r))) === JSON.stringify(r))(m.parseRoute({h!r}))"))

  def test_routes(self):
    # Activity, the start page: also the bare address and '#'; Builds by its path, or a query of its own without one (a link of before)
    act = {"view": "activity", "study": "", "machine": "", "code": "", "who": ""}
    self.assertEqual([self.parse(h) for h in ("", "#", "#/", "#/activity")], [act] * 4)
    self.assertEqual(self.parse("#/activity?study=2&machine=x&who=outside"), {**act, "study": "2", "who": "outside"})  # (of one: the first)
    self.assertEqual(self.parse("#/activity?code=a%20b&who=nobody"), act)
    self.assertEqual([self.parse(h)["view"] for h in ("#/builds", "#?q=quda", "#?st=failed", "#?m=local", "#/build/3", "#demo@local%25default")], ["builds"] * 6)
    self.assertEqual(self.parse("#?q=quda")["q"], "quda")
    self.assertEqual(self.parse("#/run/124"), {"view": "runid", "run": 124})
    self.assertEqual(self.parse("#/run/demo"), {"view": "runs", "study": "demo", "isNew": False, "tab": "overview", "step": None, "run": None, "batch": None, "data": None, "open": None, "as": None, "point": None, "att": None, "popen": None})  # (an old link of a study)
    self.assertEqual(self.parse("#/nope"), {"view": "unknown", "raw": "/nope"})
    self.assertEqual(self.parse("#atl:bad@scratchm%25default")["cell"], {"code": "atl", "machine": "scratchm%default", "variant": "bad"})
    self.assertEqual(self.parse("#/runs/demo/verify")["tab"], "verify")
    self.assertEqual([(r["tab"], r["run"], r["batch"]) for r in map(self.parse, ("#/runs/demo?batch=12", "#/runs/demo/run/7?batch=12"))],
                     [("runs", None, 12), ("run", 7, 12)])
    # (a study opens on its Overview; its runs: /runs; a batch's link of before, /runs/S?batch=: Runs, that batch)
    self.assertEqual([(r["tab"], r["batch"]) for r in map(self.parse, ("#/runs/demo", "#/runs/demo/overview", "#/runs/demo/runs", "#/runs/demo/runs?batch=3", "#/runs/demo/verify?batch=3"))],
                     [("overview", None), ("overview", None), ("runs", None), ("runs", 3), ("verify", None)])
    self.assertEqual([run_js("lib/route.js", f"m.formatRoute({r})") for r in ("{view: 'runs', study: 'demo', batch: 4}", "{view: 'runs', study: 'demo', tab: 'overview', batch: 4}",
                                                                              "{view: 'runs', study: 'demo', run: 5}", "{view: 'runs', study: 'demo', tab: 'runs'}")],
                     ["#/runs/demo/runs?batch=4", "#/runs/demo", "#/runs/demo/run/5", "#/runs/demo/runs"])
    self.assertEqual([self.parse(h)["data"] for h in ("#/runs/demo/results?data=versions:3-5", "#/runs/demo/plot?data=", "#/runs/demo?data=all", "#/runs/demo/verify?data=all")],
                     ["versions:3-5", None, None, None])  # (of the tabs with the Data selector)
    self.assertEqual(self.parse("#/config/machines/_new"), {"view": "config", "kind": "machines", "name": None, "isNew": True, "tab": "form",
                                                            "step": None})
    self.assertEqual([self.parse(h)["tab"] for h in ("#/config/machines/local/test", "#/config/codes/demo/test")], ["test", "form"])
    self.assertEqual(run_js("lib/route.js", "m.formatRoute({view: 'config', kind: 'codes', name: 'demo', tab: 'test'})"), "#/config/codes/demo")
    # (Clean up: of all machines, or of one; no name)
    self.assertEqual(self.parse("#/config/cleanup?machine=local"), {"view": "config", "kind": "cleanup", "name": None, "isNew": False, "tab": "form",
                                                                    "step": None, "machine": "local"})
    self.assertEqual([self.parse(h)["machine"] for h in ("#/config/cleanup", "#/config/cleanup?machine=", "#/config/cleanup?machine=a%20b")], [None, None, None])
    self.assertEqual(run_js("lib/route.js", "m.formatRoute({view: 'config', kind: 'cleanup', machine: 'beverin'})"), "#/config/cleanup?machine=beverin")
    # (an older link code@machine:variant: each reading, the first as its cell)
    r = self.parse("#q@daint%25gnu:12")
    self.assertEqual(r["alts"], [["q", "daint%gnu:12", ""], ["q", "daint%gnu", "12"]])
    self.assertEqual(r["cell"], {"code": "q", "machine": "daint%gnu:12", "variant": "default"})

  def test_run_tabs(self):
    """A run's own tab (#/runs/S/run/ID); the run tabs open (?open=, in their order) on every tab of the study; written back so."""
    self.assertEqual([(r["tab"], r["run"], r["open"]) for r in map(self.parse, ("#/runs/demo/run/7", "#/runs/demo/run/7?open=5,7", "#/runs/demo/run/7?open=7,5",
                                                                              "#/runs/demo?open=5,7", "#/runs/demo/verify?open=7", "#/runs/demo/runs?open=x"))],
                     [("run", 7, None), ("run", 7, [5, 7]), ("run", 7, [7, 5]), ("overview", None, [5, 7]), ("verify", None, [7]), ("runs", None, None)])
    fmt = lambda r: run_js("lib/route.js", f"m.formatRoute({r})")
    self.assertEqual([fmt(r) for r in ("{view: 'runs', study: 'demo', tab: 'run', run: 7, open: [7]}", "{view: 'runs', study: 'demo', tab: 'run', run: 7, open: [3, 7]}",
                                      "{view: 'runs', study: 'demo', tab: 'overview', open: [3, 7]}", "{view: 'runs', study: 'demo', tab: 'runs', open: []}",
                                      "{view: 'runs', study: 'demo', tab: 'settings', step: 'script', open: [3]}")],
                     ["#/runs/demo/run/7", "#/runs/demo/run/7?open=3,7", "#/runs/demo?open=3,7", "#/runs/demo/runs", "#/runs/demo/settings/script?open=3"])

  def test_point_tabs(self):
    """A data point's tab (#/runs/S/point/TARGET/SLUG, ?att= the attempt shown); those open (?popen=TARGET/SLUG,…) on every tab,
    the one shown among them; a key with a comma or without its two parts: none."""
    r = self.parse("#/runs/dp/point/local%25a/n=1_step=a?att=7&popen=local%25b/x")
    self.assertEqual((r["tab"], r["point"], r["att"], r["popen"]), ("point", "local%a/n=1_step=a", 7, ["local%b/x", "local%a/n=1_step=a"]))
    self.assertEqual([self.parse(h)["popen"] for h in ("#/runs/dp?popen=a/b,c,d/e/f", "#/runs/dp/points?popen=")], [["a/b"], None])
    self.assertEqual(self.parse("#/runs/dp/point/local")["tab"], "overview")  # (no slug: the study)
    fmt = lambda r: run_js("lib/route.js", f"m.formatRoute({r})")
    self.assertEqual([fmt(r) for r in ("{view: 'runs', study: 'dp', tab: 'point', point: 'local/n=1', att: 3, popen: ['local/n=1']}",
                                      "{view: 'runs', study: 'dp', tab: 'points', point: null, att: 3, popen: ['local/n=1', 'local/n=2']}",
                                      "{view: 'runs', study: 'dp', tab: 'point', point: null, popen: []}")],
                     ["#/runs/dp/point/local/n=1?att=3", "#/runs/dp/points?popen=local/n=1,local/n=2", "#/runs/dp"])

  def test_canonical(self):
    """What is so anyway is not written; a value not of the route's left out; a segment more: its base."""
    for h, want in (("#/runs/demo/settings/where", "#/runs/demo/settings"), ("#/config/codes/demo/code", "#/config/codes/demo"),
                    ("#/build/3?tab=log", "#/build/3"), ("#?st=bogus&tab=nope", "#/builds"), ("#?tab=env&q=x", "#/builds?q=x"), ("#/runs/demo/overview", "#/runs/demo"),
                    ("#", "#/activity"), ("", "#/activity"), ("#?study=2", "#/activity?study=2"), ("#/builds?tab=env", "#/builds"), ("#?q=quda&st=failed", "#/builds?q=quda&st=failed"),
                    ("#/runs/demo/plot/x", "#/runs/demo/plot"), ("#/runs/demo/plot?data=current", "#/runs/demo/plot"), ("#/runs/demo/verify?data=all", "#/runs/demo/verify"), ("#/config/machines/local/where", "#/config/machines/local"),
                    ("#/run", "#/runs"), ("#%2Fruns%2Fdemo", "#/runs/demo"), ("#demo@local%default", "#demo@local%25default"),
                    # (links of before one pool of runs: the study)
                    ("#/runs/demo?trial", "#/runs/demo"), ("#/runs/demo?kept=2", "#/runs/demo"), ("#/runs/demo/run/7?trial", "#/runs/demo/run/7"),
                    ("#/runs/demo/plot?batch=12", "#/runs/demo/plot"),
                    # (the run tabs open: the run shown alone not written; each once; not ids left out; the run shown open too)
                    ("#/runs/demo/run/7?open=7", "#/runs/demo/run/7"), ("#/runs/demo?open=5,x,5,6", "#/runs/demo?open=5,6"), ("#/runs/demo?open=", "#/runs/demo"),
                    ("#/runs/demo/run/7?open=5", "#/runs/demo/run/7?open=5,7"), ("#/runs/demo?batch=x", "#/runs/demo"), ("#/runs/demo?batch=12", "#/runs/demo/runs?batch=12"),
                    ("#/runs/demo?data=all", "#/runs/demo"), ("#/run/demo", "#/runs/demo"),
                    ("#/runs/demo/settings/patch", "#/runs/demo/settings/build"),  # (the tab Patch of before: in Build)
                    ("#/config/codes/demo/test", "#/config/codes/demo"),  # (a machine's tab: a code has none)
                    ("#/config/cleanup/x?machine=local&q=1", "#/config/cleanup?machine=local")):
      with self.subTest(h=h):
        self.assertEqual(run_js("lib/route.js", f"m.formatRoute(m.parseRoute({h!r}))"), want)
    self.assertEqual(run_js("lib/route.js", "m.formatRoute({view: 'builds', cell: null, q: 'a b', st: 'all'})"), "#/builds?q=a%20b")

  def test_cell_hash(self):
    self.assertEqual(run_js("lib/route.js", "m.cellHash({code: 'demo', machine: 'local%default', variant: 'default'})"), "#demo@local%25default")
    self.assertEqual(run_js("lib/route.js", "m.cellHash({code: 'q', machine: 'd%gnu', variant: 'dbg'})"), "#q:dbg@d%25gnu")

  def test_spec_splits(self):
    self.assertEqual(run_js("lib/route.js", "m.specSplits('q@d%gnu:12:dbg')"), [["q", "d%gnu:12:dbg", ""], ["q", "d%gnu", "12:dbg"], ["q", "d%gnu:12", "dbg"]])
    self.assertEqual(run_js("lib/route.js", "m.specSplits('q:dbg@d')"), [["q", "d", "dbg"]])


class TitleTest(unittest.TestCase):
  def test_page_title(self):
    """The browser tab's title: what runs and failed first, what is open, the view."""
    need_node(self)
    got = run_js("lib/title.js", """[{view: 'builds'}, {view: 'run', what: 'sweep', running: 2, failed: 1}, {view: 'config', what: 'code demo'},
      {view: 'builds', failed: 3}, {view: 'activity', running: 1}, {view: 'run', what: 'sweep', tab: 'Overview', failed: 1}, {view: 'run', what: 'sweep', tab: '#7'},
      {view: 'run', tab: 'Overview'}].map(m.pageTitle)""")
    self.assertEqual(got, ["Builds — Shipyard", "▶2 ✕1 sweep · Runs — Shipyard", "code demo · Configuration — Shipyard", "✕3 Builds — Shipyard",
                           "▶1 Activity — Shipyard", "✕1 Overview · sweep — Shipyard", "#7 · sweep — Shipyard", "Runs — Shipyard"])

  def test_tab_counts(self):
    """What the title counts, of the page shown and of a hidden one: running (a build starting too) and, of what was not
    looked at, what failed (cancelled, lost, skipped too; not a job its cell was seen with), of both tabs."""
    need_node(self)
    got = run_js("lib/title.js", """[m.tabCounts(undefined, {}, () => true), m.tabCounts(
      {builds: {queued: 4, starting: 1, running: 2},
       studies: {a: {active: {waiting: 1, pending: 2, running: 3}, last: 5, new: {completed: 6, failed: 1, oom: 2}}, b: {active: {running: 1}, last: 0, new: {}}}},
      {'c@m:default': [7, 'failed'], 'c@m:dbg': [8, 'cancelled'], 'd@m:default': [9, 'done'], 'e@m:default': [3, 'failed'], 'f@m:default': [0, null]},
      (k, id) => id > 5)]""")
    none = {"running": 0, "queued": 0, "done": 0, "failed": 0}
    self.assertEqual(got, [{"builds": none, "runs": none},
                           {"builds": {"running": 3, "queued": 4, "done": 1, "failed": 2}, "runs": {"running": 4, "queued": 3, "done": 6, "failed": 3}}])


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

  def test_builds_by_point(self):
    """The builds of each point where run groups make them differ; null where all are the same, or nothing is grouped."""
    runs = [{"slug": "a", "point": "a", "code": None, "variant": "demo:default|demo:x"}, {"slug": "b", "code": "other", "variant": "default"},
            {"slug": "c", "code": None, "variant": "y"}]
    got = lambda **d: run_js("runs/facts.js", f"(m => m && [...m])(m.buildsByPoint({json.dumps({'code': 'demo', 'run_groups': [['demo:default', 'demo:x']], 'runs': runs, **d})}))")  # noqa: E731
    self.assertEqual(got(), [["a", ["demo:default", "demo:x"]], ["b", ["other:default"]], ["c", ["demo:y"]]])
    self.assertIsNone(got(runs=runs[:1]))
    self.assertIsNone(got(run_groups=[]))

  def test_count_entries(self):
    self.assertEqual(run_js("runs/facts.js", "m.countEntries({new: 1, completed: 2, failed: 1}).map(([k]) => k)"), ["completed", "failed", "new"])
    self.assertEqual(run_js("runs/facts.js", "m.countEntries({odd: 1, new: 1, outdated: 1, running: 1}).map(([k]) => k)"),
                     ["running", "outdated", "new", "odd"])

  def test_of_a_batch(self):
    """One Try's or Run's runs only, none to run; no batch: the study as it is."""
    got = run_js("runs/facts.js", """(d => [m.ofBatch(d, {id: 2}), m.ofBatch(d, null) === d, m.batchText(m.batchOf(d, {batch: 2})), m.batchText(m.batchOf(d, {batch: 9}))])(
      {name: 's', batches: [{id: 2, kind: 'try'}], runs: [{run: {id: 1, batch: 2}}, {run: {id: 3, batch: 4}}, {run: null}], gone: [{run: {id: 5, batch: 2}}, {run: {id: 6}}]})""")
    self.assertEqual(got, [{"name": "s", "batches": [{"id": 2, "kind": "try"}], "runs": [{"run": {"id": 1, "batch": 2}}], "gone": [{"run": {"id": 5, "batch": 2}}]}, True, "Try #2", ""])

  def test_batch_label(self):
    label = lambda **b: run_js("runs/chips.js", f"m.batchLabel({json.dumps({**dict(id=12, kind='try', what='P=2 · Beverin mi300 · 1 run ✓', created=None, note=None, counts=True), **b} if 'id' not in b else b)})")  # noqa: E731
    self.assertEqual(label(), "#12 · Try · P=2 · Beverin mi300 · 1 run ✓")
    self.assertRegex(label(id=3, kind="run", what="all values · daint · 8 runs ✓", created=1765800000, note="after the fix", counts=False),
                     r"^#3 · Run · all values · daint · 8 runs ✓ · .*\d+.* · “after the fix” · does not count$")
    self.assertEqual(label(counts=False, counting=1), "#12 · Try · P=2 · Beverin mi300 · 1 run ✓ · does not count (1 of its runs counts)")
    self.assertTrue(label(counts=False, counting=2).endswith("does not count (2 of its runs count)"))

  def test_files_missing(self):
    """The files a run misses, counted (330: the csv of 62 of its 93 points: 62, it said 1), where, the first ten and how many more."""
    x = {"missing": [{"what": "csv", "why": "not written", "points": [62, 93], "n": 62, "names": [f"code=grid_L={i}_P=1/bench_out/*.csv" for i in range(4, 24, 2)]},
                     {"what": "log", "why": "not there"}]}
    got = run_js("runs/facts.js", f"(x => [m.missingN(x), m.missingNamed(x), m.missingN({{}})])({json.dumps(x)})")
    self.assertEqual(got, [63, ["csv: not written (62 of its 93 points)\n" + "".join(f"  code=grid_L={i}_P=1/bench_out/*.csv\n" for i in range(4, 24, 2)) + "  and 52 more",
                                "log: not there"], 0])

  def test_count_off(self):
    """Not to count, by itself or as its Try or Run: its button says Count (it then counts by itself)."""
    got = run_js("runs/facts.js", "[{off: false}, {off: true}, {off: false, aside: 'of a Try that is not to count'}].map(x => m.countOff({run: x}))")
    self.assertEqual(got, [False, True, True])

  def test_step_of_a_run_running(self):
    """At which job step a run running is, as the CLI says it (runs/steps.py step_at_text); its title the step's program."""
    cases = [({"of": 93, "about": False, "n": 12}, "running"), ({"of": 20, "about": True, "n": 12}, "running"), ({"of": 1, "about": True, "n": 7}, "running"),
             ({"of": 12, "about": False, "n": 13}, "running"), ({"of": 1, "about": False, "n": 1}, "running"), ({"of": 93, "about": False}, "running"),
             ({"of": 93, "n": 12}, "completed"), (None, "running")]
    got = run_js("runs/facts.js", f"{json.dumps(cases)}.map(([s, state]) => m.stepText({{steps: s, state}}))")
    self.assertEqual(got, [step_at_text(st, state) for st, state in cases])
    self.assertEqual(got[:4], ["step 12 of 93", "step 12 of about 20", "step 7", "step 13"])
    self.assertEqual(run_js("runs/facts.js", "m.stepTip({steps: {of: 20, about: true, n: 12, what: 'demo in a → o.txt'}})"),
                     "step 12: demo in a → o.txt (as Slurm says)\nsrun lines in a loop or if: how many run is not known before")

  def test_machine_badge(self):
    for k, want in (("ok", ("s-done", "✓ ok")), ("outdated", ("s-outdated", "outdated")), ("failed", ("s-failed", "failed")), ("no values", ("s-failed", "no values")),
                    ("under way", ("s-running", "under way")), ("none", ("s-new hollow", "not run"))):
      with self.subTest(k=k):
        self.assertEqual(run_js("runs/chips.js", f"m.machineBadge({{state: {k!r}, text: 'a<b'}})"), f'<span class="badge {want[0]}" title="a&lt;b">{want[1]}</span>')

  def test_files_missing_chip(self):
    """After the completed ones, as a warning, in words."""
    self.assertRegex(run_js("runs/chips.js", "m.countChips({outdated: 1, 'files missing': 2, completed: 3})"),
                     r"3 completed</span><span class=\"badge s-stale\" title=\"[^\"]+\">2 with files missing</span><span [^>]+>1 outdated<")

  def test_missing_text(self):
    """A run's missing files in words, the points it is about only where not all."""
    self.assertEqual(run_js("runs/facts.js", "[m.missingText({}), m.missingText({missing: [{what: 'csv', why: 'not written', points: [4, 6]}, {what: 'err', why: 'directory gone'}]})]"),
                     [[], ["csv: not written (4 of its 6 points)", "err: directory gone"]])

  def test_left_out_text(self):
    """The data points Current leaves out, by what their newest run is: only the parts that are not 0; none, or a server of before: ''."""
    self.assertEqual(run_js("runs/facts.js", "[m.leftOutText({outdated: 6, off: 2, gone: 1}), m.leftOutText({outdated: 1, off: 0, gone: 0}), m.leftOutText({outdated: 0, off: 0, gone: 1})]"),
                     ["6 outdated data points, 2 whose runs do not count, 1 no longer in the study (Data above: “Latest per point” or “All” shows them)",
                      "1 outdated data point (Data above: “Latest per point” or “All” shows it)", "1 no longer in the study (Data above: “Latest per point” or “All” shows it)"])
    self.assertEqual(run_js("runs/facts.js", "[m.leftOutText({outdated: 0, off: 0, gone: 0}), m.leftOutText(undefined)]"), ["", ""])

  def test_table_rows(self):
    """The runs of the plan (as they were submitted, then those to run) by point and machine: the newest first; by the
    study's name of the point, not the run's own of before."""
    got = run_js("runs/facts.js", """(rows => rows.map(r => [r.slug, Object.fromEntries(Object.entries(r.by).map(([t, c]) => [t, [c.runs.map(x => x.run.id), c.todo.length]]))]))(m.pointRows([
      {slug: 'n=1', point: 'n=1_Q=1', target: 'a', run: {id: 9}}, {slug: 'n=1_Q=1', point: 'n=1_Q=1', target: 'a', run: {id: 4}},
      {slug: 'n=1_Q=1', point: 'n=1_Q=1', target: 'b', run: null}, {slug: 'n=1_Q=1', point: 'n=1_Q=1', target: 'b', run: null}, {slug: 'n=2', target: 'a', run: null}]))""")
    self.assertEqual(got, [["n=1_Q=1", {"a": [[4, 9], 0], "b": [[], 2]}], ["n=2", {"a": [[], 1]}]])

  def test_the_run_a_cell_shows(self):
    """Of a point's runs (the newest first): the newest that counts and is no warm-up, else the newest that counts (one under
    way does), else the newest; each other with why it is not shown."""
    runs = """[{run: {id: 322, state: 'completed', counts: false, off: true, outdated: ['the job script changed']}},
      {run: {id: 300, state: 'failed', counts: false}}, {run: {id: 253, state: 'completed', counts: true}, rep: 1},
      {run: {id: 250, state: 'completed', counts: true}, rep: null, warm: true}, {run: {id: 240, state: 'completed', counts: false, aside: 'of a Try that is not to count'}},
      {run: {id: 230, state: 'completed', counts: true}, rep: 2}, {run: {id: 220, state: 'completed', counts: false}}]"""
    got = run_js("runs/facts.js", f"(rs => {{ const x = m.shownOf(rs); return [x.run.id, rs.map(r => m.whyNotShown(r, x))]; }})({runs})")
    self.assertEqual(got, [253, ["outdated", "failed", "", "a warm-up run", "does not count", "counts too (r2)", "older"]])
    got = run_js("runs/facts.js", """[
      [{run: {id: 3, state: 'failed', counts: false}}, {run: {id: 2, state: 'completed', counts: false, outdated: ['x']}}],
      [{run: {id: 3, state: 'running', counts: true}}, {run: {id: 2, state: 'completed', counts: true}, rep: 1}],
      [{run: {id: 3, state: 'pending', counts: true}, warm: true}, {run: {id: 2, state: 'completed', counts: true}, warm: true}],
      [{run: {id: 3, state: 'completed', counts: false, off: true}}, {run: {id: 2, state: 'completed', counts: false, off: true}}],
      [{run: {id: 3, state: 'completed', counts: false}}, {run: {id: 2, state: 'completed', counts: true}}]].map(rs => m.shownOf(rs).run.id)""")
    self.assertEqual(got, [3, 3, 3, 3, 2])  # (none counts: the newest; under way counts; warm-ups only: the newest of them)
    self.assertEqual(run_js("runs/facts.js", "(rs => m.whyNotShown(rs[0], rs[1]))([{run: {id: 3, state: 'completed', counts: false}}, {run: {id: 2, state: 'completed', counts: true}}])"), "newer")

  def test_submission_failed(self):
    """A run sbatch refused (the shapes of 480: jureca's QOSMaxNodePerJobLimit, its directory made; 127: beverin's, none) is a
    failed run like any other: its cell shows it as it shows one that failed (the newest, none counting; behind one that
    counts, said failed), beside another its state's word; it never ran, nothing on the machine to ask for, its view says why
    (not its cell); in the counts with the failed (the server's: 'failed')."""
    qos = "submit: jureca: sbatch: error: QOSMaxNodePerJobLimit\nsbatch: error: Batch job submission failed: Job violates accounting/QOS policy"
    procs = "submit: beverin: sbatch: error: Batch job submission failed: More processors requested than permitted"
    runs = f"""[{{run: {{id: 480, state: 'submission failed', counts: false, job: null, run_dir: '/x/480', error: {json.dumps(qos)}}}}},
      {{run: {{id: 300, state: 'failed', counts: false, job: '7_0', run_dir: '/x/300'}}}}, {{run: {{id: 127, state: 'submission failed', counts: false, error: {json.dumps(procs)}}}}}]"""
    got = run_js("runs/facts.js", f"""(rs => {{ const x = m.shownOf(rs), only = m.shownOf([rs[2]]);
      return [x.run.id, rs.map(r => m.whyNotShown(r, x)), only.run.id, rs.map(r => [m.neverRan(r.run), m.saysWhy(r.run), m.refused(r.run), m.RUN_FAILED.includes(r.run.state)]),
        rs.map(r => m.refusedWhy(r.run))]; }})({runs})""")
    self.assertEqual(got, [480, ["", "failed", "submission failed"], 127,
                           [[True, False, True, True], [False, False, False, True], [True, False, True, True]],
                           ["QOSMaxNodePerJobLimit", "", "Batch job submission failed: More processors requested than permitted"]])
    got = run_js("runs/facts.js", """(rs => m.whyNotShown(rs[0], rs[1]))([{run: {id: 480, state: 'submission failed', counts: false}},
      {run: {id: 400, state: 'completed', counts: true}, rep: 1}])""")
    self.assertEqual(got, "submission failed")  # (newer, behind one that counts: as one that failed)

  def test_how_many_count(self):
    """Of those the study wants but its warm-up; of a run of several points: the fewest of theirs."""
    got = run_js("runs/facts.js", """[m.countsOf({have: {'': 2}, warmed: {'': 1}}, {repeats: 4, warmup: 1}), m.countsOf({have: {x: 3, y: 1}, warmed: {x: 0, y: 0}}, {repeats: 2, warmup: 0}),
      m.studyRuns({repeats: 3, runs: [{slug: 'a', target: 'm', run: {}}, {slug: 'a', target: 'm', run: null}, {slug: 'a', target: 'k'}]})]""")
    self.assertEqual(got, [{"n": 2, "of": 3, "warm": 1, "each": []}, {"n": 1, "of": 2, "warm": 0, "each": [["x", 3], ["y", 1]]}, 6])

  def test_node_hours(self):
    """By machine: the estimate of what Run would submit, and what the runs there are used (those no longer in the study
    too); none of a machine whose runs used none."""
    got = run_js("runs/facts.js", """[m.nodeHours({node_hours: {a: 1}, runs: [{target: 'a%x', run: {node_hours: 0.25}}, {target: 'a%y', run: {node_hours: 0.5}}, {target: 'a%x', run: {node_hours: null}},
      {target: 'a%x', run: null, node_hours: 1}], gone: [{target: 'b%x', run: {node_hours: 2}, node_hours: 2}, {target: 'c%x', run: {node_hours: 0}}]}), m.nodeHours({node_hours: {}, runs: []})]""")
    self.assertEqual(got, [{"toRun": {"a": 1}, "used": {"a": 0.75, "b": 2}}, {"toRun": {}, "used": {}}])

  def test_node_hours_text(self):
    self.assertEqual(run_js("lib/util.js", "[0.001, 0.0049, 0.005, 0, 0.5, 12, null].map(h => m.fmtH(h))"), ["<0.01", "<0.01", "0.01", "0", "0.50", "12.0", ""])
    self.assertEqual(run_js("lib/util.js", "[0.001, 0.5, 0, null].map(h => m.fmtH(h, '~'))"), ["<0.01", "~0.50", "~0", ""])

  def test_not_counted(self):
    """Marked: a run that would count but for a tick; not one that failed, is outdated or of no point of the study."""
    got = run_js("runs/facts.js", """[{run: {counts: false, state: 'completed'}}, {run: {counts: false, state: 'failed'}}, {run: {counts: true, state: 'completed'}},
      {run: {counts: false, state: 'completed', outdated: ['x']}}, {gone: 'g', run: {counts: false, state: 'completed'}}].map(m.notCounted)""")
    self.assertEqual(got, [True, False, False, False, False])
    self.assertEqual(run_js("runs/facts.js", "[m.repSay({rep: 2, run: {id: 7}}), m.repSay({rep: null, run: {id: 7}})]"), ["r2", "#7"])

  def test_study_match(self):
    """The studies' filter: each word in the name, title, codes or machines (any case); none typed: all."""
    st = "{name: 'sweep', title: 'CG sweep', codes: ['quda'], targets: ['daint%gnu']}"
    got = run_js("runs/facts.js", f"['cg', 'QUDA daint', 'swe', '', '  ', 'qudax', 'sweep x'].map(q => m.studyMatch({st}, q))")
    self.assertEqual(got, [True, True, True, True, True, False, False])
    # by the titles of its codes and machines too (the list's cT, tT); one code (code), no targets: an error's
    got = run_js("runs/facts.js", f"""[m.studyMatch({st}, 'kokkos alps', {{cT: c => 'Kokkos', tT: t => 'Alps%gnu'}}),
      m.studyMatch({st}, 'kokkos'), m.studyMatch({{name: 'x', code: 'demo'}}, 'dem'), m.studyMatch({{name: 'x', title: 'x'}}, 'y')]""")
    self.assertEqual(got, [True, False, True, False])

  def test_never_ran(self):
    """A failed run without a job or a directory never ran (its build failed); one that ran, or did not fail: did."""
    got = run_js("runs/facts.js", """[m.neverRan({state: 'failed', run_dir: null, job: null}), m.neverRan({state: 'failed', run_dir: '/x', job: '5'}),
      m.neverRan({state: 'completed', run_dir: null, job: null}), m.neverRan(null)]""")
    self.assertEqual(got, [True, False, False, False])

  def test_the_matrix_says_no_error(self):
    """A failed run's cell says its state (and the badge of its failed steps), not why: the shapes of 435 (aborted, 8 of 14
    steps failed as it was counted then), 334 (terminated), a refused sbatch (127: no job) and a run whose build failed say
    nothing beside it; a cancelled one, one out of time neither. Completed ones (433, 330), one running or pending: as before."""
    runs = {
      "435": {"state": "failed", "job": "16020484_0", "run_dir": "/x/435", "exit_code": "134:0",
              "error": "aborted (exit 134): [KMem] Allocation failed for view with label 'GlobalCoordsField' (in solver.log)",
              "steps": {"of": 12, "about": False, "n": 14, "failed": 8, "from": "slurm+captures", "first": ["step 4 (bash): exit 134"]}},
      "334": {"state": "failed", "job": "16017618_0", "run_dir": "/x/334", "exit_code": "143:0", "problems": ["time: no match"],
              "error": "terminated (exit 143): Benchmark_wilson: Cartesian_red_black.h:214: ...", "steps": {"of": 93, "n": 103, "failed": 24, "from": "slurm+captures"}},
      "127": {"state": "failed", "job": None, "run_dir": None, "steps": {"n": 0, "failed": 0, "from": "none"},
              "error": "submit: m: sbatch: error: Batch job submission failed: More processors requested than permitted"},
      "build": {"state": "failed", "job": None, "run_dir": None, "error": "build 242 of demo@x failed"},
      "cancelled": {"state": "cancelled", "job": "7", "run_dir": "/x/7", "error": "cancelled by you"},
      "timeout": {"state": "timeout", "job": "8", "run_dir": "/x/8", "exit_code": "0:15"},
      "433": {"state": "completed", "exit_code": "0:0", "steps": {"of": 12, "n": 28, "failed": 2, "from": "slurm"}},
      "330": {"state": "completed", "exit_code": "0:0", "steps": {"n": 93, "failed": 0, "from": "captures"}},
      "running": {"state": "running"}, "pending": {"state": "pending", "reason": "Priority"}}
    got = run_js("runs/facts.js", f"Object.fromEntries(Object.entries({json.dumps(runs)}).map(([k, x]) => [k, [m.saysWhy(x), m.stepsText(x)]]))")
    self.assertEqual(got, {"435": [False, "8 of 14 steps failed"], "334": [False, "24 of 103 steps failed"], "127": [False, ""], "build": [False, ""],
                           "cancelled": [False, ""], "timeout": [False, ""], "433": [True, "2 of 28 steps failed"], "330": [True, ""],
                           "running": [True, ""], "pending": [True, ""]})
    self.assertFalse(run_js("runs/facts.js", "m.saysWhy(null)"))

  def test_the_line_of_the_red_block(self):
    """A run's red block closed says one line: how it failed, its failed steps, how many error messages. The shapes of 435
    (its steps as Slurm numbers them: 6 of 12), 334, 433 (completed, two steps failed: its exit, partially completed), 330 (steps of its
    captures), one error, a set -e that ended early, more than the reader keeps."""
    errs = lambda n: [{"text": f"e{i}"} for i in range(n)]  # noqa: E731
    cases = {
      "435": [{"state": "failed", "exit_code": "134:0", "steps": {"of": 12, "n": 12, "failed": 6, "from": "slurm+captures"}},
              {"how": "aborted (exit 134)", "errors": errs(42), "more": 0, "not_launched": 0}],
      "334": [{"state": "failed", "exit_code": "143:0", "steps": {"of": 93, "n": 103, "failed": 24, "from": "slurm+captures"}},
              {"how": "terminated (exit 143)", "errors": errs(10), "more": 0, "not_launched": 0}],
      "433": [{"state": "completed", "exit_code": "0:0", "steps": {"of": 12, "n": 28, "failed": 2, "from": "slurm"}},
              {"how": "exit 0", "errors": errs(2), "more": 0, "not_launched": 0}],
      "330": [{"state": "completed", "exit_code": "0:0", "steps": {"n": 93, "failed": 15, "from": "captures"}},
              {"how": "exit 0", "errors": errs(2), "more": 0, "not_launched": 0}],
      "one": [{"state": "timeout", "exit_code": "0:15", "steps": {"n": 1, "failed": 1, "from": "slurm"}}, {"how": "", "errors": errs(1)}],
      "set -e": [{"state": "failed", "exit_code": "1:0", "steps": {"of": 93, "n": 12, "failed": 1, "from": "slurm"}},
                 {"how": "exit 1", "errors": errs(3), "not_launched": 81}],
      "many": [{"state": "failed", "exit_code": "1:0"}, {"how": "exit 1", "errors": errs(100), "more": 7}]}
    got = run_js("runs/facts.js", f"Object.fromEntries(Object.entries({json.dumps(cases)}).map(([k, [x, d]]) => [k, m.errorsLine(x, d)]))")
    self.assertEqual(got, {"435": "failed: aborted (exit 134) · 6 of 12 steps failed · 42 error messages",
                           "334": "failed: terminated (exit 143) · 24 of 103 steps failed · 10 error messages",
                           "433": "completed (exit 0) · 2 of 28 steps failed · 2 error messages",
                           "330": "completed (exit 0) · 15 of 93 steps failed · 2 error messages",
                           "one": "timeout · 1 error message",
                           "set -e": "failed: exit 1 · 1 of 12 steps failed · 81 of its launches did not run · 3 error messages",
                           "many": "failed: exit 1 · 100+ error messages"})

  def test_steps_as_slurm_numbers_them(self):
    """The badge of failed steps and its title: the batch step apart ('+ batch'), which by Slurm's ids. The shapes of 435
    as worked out again (6 of 12, and the batch), 334 (19 of 93: more than the ids kept), 330 (captures only: no batch)."""
    runs = {
      "435": {"state": "failed", "steps": {"n": 12, "failed": 6, "from": "slurm+captures", "batch": "exit 134", "ids": ["3", "4", "5", "9", "10", "11"]}},
      "334": {"state": "failed", "steps": {"n": 93, "failed": 19, "from": "slurm+captures", "batch": "exit 143", "ids": ["63", "65"]}},
      "330": {"state": "completed", "steps": {"n": 93, "failed": 15, "from": "captures", "ids": ["64", "66"]}},
      "old": {"state": "completed", "steps": {"n": 3, "failed": 1, "from": "slurm"}},
      "one": {"state": "failed", "steps": {"n": 1, "failed": 1, "from": "slurm", "batch": "exit 1", "ids": ["0"]}}}
    got = run_js("runs/facts.js", f"Object.fromEntries(Object.entries({json.dumps(runs)}).map(([k, x]) => [k, [m.stepsText(x), m.stepsWhich(x)]]))")
    self.assertEqual(got, {"435": ["6 of 12 steps failed + batch", "6 of 12 steps failed + batch: 3, 4, 5, 9, 10, 11"],
                           "334": ["19 of 93 steps failed + batch", "19 of 93 steps failed + batch: 63, 65 …"],
                           "330": ["15 of 93 steps failed", "15 of 93 steps failed: 64, 66 …"],
                           "old": ["1 of 3 steps failed", "1 of 3 steps failed"], "one": ["", ""]})

  def test_partially_completed(self):
    """Some of a run's steps failed, not all: 'partially completed' (mixedSteps), its title its true state, with its exit, and
    its steps. The shapes of 435 (failed, 6 of 12 and the batch), 334, 433 (completed, 2 of 28), 330; not: all failed, none,
    one step, cancelled, running."""
    runs = {
      "435": {"state": "failed", "exit_code": "134:0", "steps": {"n": 12, "failed": 6, "from": "slurm+captures", "batch": "exit 134", "ids": ["3", "4", "5", "9", "10", "11"]}},
      "334": {"state": "failed", "exit_code": "143:0", "steps": {"n": 93, "failed": 19, "from": "slurm+captures", "batch": "exit 143"}},
      "433": {"state": "completed", "exit_code": "0:0", "steps": {"n": 28, "failed": 2, "from": "slurm+captures", "ids": ["3", "25"]}},
      "330": {"state": "completed", "exit_code": "0:0", "steps": {"n": 107, "failed": 15, "from": "slurm+captures"}},
      "timeout": {"state": "timeout", "steps": {"n": 5, "failed": 1, "from": "slurm"}},
      "all": {"state": "failed", "steps": {"n": 3, "failed": 3, "from": "slurm"}},
      "one": {"state": "failed", "steps": {"n": 1, "failed": 1, "from": "slurm", "batch": "exit 1"}},
      "none": {"state": "completed", "steps": {"n": 12, "failed": 0, "from": "slurm"}},
      "cut": {"state": "cancelled", "steps": {"n": 28, "failed": 2, "from": "slurm"}},
      "running": {"state": "running", "steps": {"n": 4, "of": 12, "about": False}},
      "old": {"state": "completed"}}
    got = run_js("runs/facts.js", f"Object.fromEntries(Object.entries({json.dumps(runs)}).map(([k, x]) => [k, m.mixedSteps(x)]))")
    self.assertEqual(got, {"435": True, "334": True, "433": True, "330": True, "timeout": True, "all": False, "one": False, "none": False,
                           "cut": False, "running": False, "old": False})
    self.assertFalse(run_js("runs/facts.js", "m.mixedSteps(null)"))
    self.assertEqual(run_js("runs/facts.js", "m.MIXED"), "partially completed")
    self.assertEqual(run_js("runs/facts.js", f"['435', '433', 'timeout'].map(k => m.mixedTip({json.dumps(runs)}[k]))"),
                     ["its state: failed (exit 134); 6 of 12 steps failed + batch: 3, 4, 5, 9, 10, 11; 6 did not",
                      "its state: completed (exit 0); 2 of 28 steps failed: 3, 25; 26 did not", "its state: timeout; 1 of 5 steps failed; 4 did not"])

  def test_build_links(self):
    """'build N' in an escaped text: a link to that build in Builds; other words as they were."""
    got = run_js("runs/facts.js", "m.buildLinks('build 242 of demo@x failed')")
    self.assertIn('href="#/build/242"', got)
    self.assertTrue(got.endswith('</a> of demo@x failed'), got)
    self.assertEqual(run_js("runs/facts.js", "m.buildLinks('rebuild 3, builds 4')"), 'rebuild 3, builds 4')


class CountChipsTest(unittest.TestCase):
  """A study's counts as the list and its header show them: one order, the outdated and gone runs apart."""

  def setUp(self):
    need_node(self)

  def chips(self, args):
    return run_js("runs/chips.js", f"m.countChips({args})")

  def test_imports_without_a_dom(self):
    self.assertIn("✓ done", run_js("runs/chips.js", "m.DONE_CHIP"))

  def test_order(self):
    got = self.chips("{failed: 1, completed: 2}")
    self.assertLess(got.index("2 completed"), got.index("1 failed"))

  def test_outdated_apart_none_of_0(self):
    got = self.chips("{completed: 0, outdated: 4, new: 4}")
    self.assertIn("4 outdated", got)
    self.assertIn("4 to run", got)
    self.assertNotIn("completed", re.sub(r'title="[^"]*"', "", got))
    self.assertLess(got.index("4 outdated"), got.index("4 to run"))

  def test_failed_of_a_done_study_quiet(self):
    """Done: its failed runs muted (each point has its data), no other chip changed; else in red."""
    got = self.chips("{completed: 2, failed: 1, timeout: 3, outdated: 1}, {done: true}")
    self.assertRegex(got, r'<span class="badge quiet" title="failed runs; each point has its data anyway [^"]+">1 failed</span><span class="badge quiet"[^>]+>3 timeout</span>')
    self.assertIn('<span class="badge s-completed">2 completed</span>', got)
    self.assertEqual(got.count("quiet"), 2)
    self.assertIn('<span class="badge s-failed">1 failed</span>', self.chips("{completed: 2, failed: 1}"))

  def test_links_to_runs(self):
    """The head's: each a link to Runs, its own title kept, said where it goes; the list's (in its link) none."""
    got = self.chips("{completed: 3, outdated: 1, new: 2}, {href: '#/runs/a%20b/runs'}")
    self.assertIn('<a href="#/runs/a%20b/runs" class="badge s-completed" title="(a click: Runs)">3 completed</a>', got)
    self.assertIn('<a href="#/runs/a%20b/runs" class="badge s-new hollow" title="(a click: Runs)">2 to run</a>', got)
    self.assertRegex(got, r'<a href="#/runs/a%20b/runs" class="badge s-stale" title="points none of whose runs count [^"]+&#10;\(a click: Runs\)">1 outdated</a>')
    self.assertEqual(got.count("<a "), 3)
    self.assertNotIn("<a ", self.chips("{completed: 3, outdated: 1}, {small: true}"))

  def test_build_mark(self):
    """In Build's place when none is to build: under way, an error of the configuration (also of runs that cannot run for
    it), built; nothing when the runs need none."""
    ok, bad = "{target: 'daint', state: 'up to date'}", "{target: 'daint', state: 'stale', reasons: ['code changed'], error: 'unknown {x}'}"
    mark = lambda args: run_js("runs/chips.js", f"m.buildMark({args})")  # noqa: E731
    self.assertIn('s-running" title="Builds are under way (tab Builds)">building 2<', mark(f"[{ok}], [{ok}, {bad}], 2, 0"))
    self.assertEqual(mark(f"[{ok}], [{ok}, {bad}], 0, 0"), '<span class="badge s-failed" title="daint: unknown {x}">1 with a config error</span>')
    self.assertIn('title="daint: config error">1 with', mark("[], [{target: 'daint', state: 'error', reasons: []}], 0, 0"))
    self.assertEqual(mark(f"[{ok}], [{ok}], 0, 0"), '<span class="badge s-up-to-date" title="Everything the runs need is built">✓ built</span>')
    self.assertIn('title="The chosen builds are built"', mark(f"[{ok}], [{ok}], 0, 1"))
    self.assertEqual(mark("[], [{target: 'daint', state: 'stale'}], 0, 0"), "")  # (its runs cannot run, for another reason)

  def test_builds_of(self):
    """The builds of the runs asked for: of a run group's run, each of the group's."""
    d = """{builds: [{code: 'a', target: 't', variant: 'default'}, {code: 'b', target: 't', variant: 'n[x=1:2]'}, {code: 'b', target: 'u', variant: 'n[x=1:2]'}, {code: 'c', target: 't', variant: 'default'}],
      runs: [{code: null, target: 't', instance: 'a:default|b:n[x=1:2]'}, {code: 'c', target: 't', instance: 'default', problem: 'no'}, {code: 'c', target: 't', instance: null}]}"""
    of = lambda ok: run_js("runs/facts.js", f"m.buildsOf({d}, {ok}).map(b => b.code + '@' + b.target)")  # noqa: E731
    self.assertEqual(of("r => !r.problem"), ["a@t", "b@t"])
    self.assertEqual(of("r => true"), ["a@t", "b@t", "c@t"])

  def test_shorter_in_the_list(self):
    """The list's (small): shorter words, the full ones in the title."""
    for k, words, short in (("gone", "no longer in the study", "not in the study"), ("files missing", "with files missing", "files missing")):
      with self.subTest(k=k):
        self.assertIn(f">1 {words}</span>", self.chips(f"{{{k!r}: 1}}"))
        small = self.chips(f"{{{k!r}: 1}}, {{small: true}}")
        self.assertIn(f">1 {short}</span>", small)
        self.assertIn(f'title="1 {words}: ', small)

  def test_gone(self):
    self.assertIn("1 no longer in the study", self.chips("{gone: 1}"))

  def test_set_aside(self):
    """Ended and not to count, by itself or as its Try or Run: what the number above leaves out of those no longer in the study."""
    runs = [{"state": "completed", "off": True}, {"state": "failed", "aside": "Try #3 is not to count"}, {"state": "running", "off": True}, {"state": "completed", "off": False, "aside": None}]
    self.assertEqual(run_js("runs/facts.js", f"{json.dumps(runs)}.map(x => m.setAside({{run: x}}))"), [True, True, False, False])

  def test_small(self):
    self.assertIn('class="chips counts small"', self.chips("{new: 1}, {small: true}"))
    self.assertIn('class="chips counts"', self.chips("{new: 1}"))


# machines as /api/config gives them (their forms): gpua and gpun with a var gpu, plain without, bare without environments
MACHINES = """{gpua: {form: {vars: 'gpu = "amd"', envs: {default: {}}}},
  gpun: {form: {vars: "gpu = 'nvidia'", envs: {default: {}, cuda: {vars: 'cc = 90'}}}},
  plain: {form: {vars: '', envs: {default: {}}}}, bare: {form: {vars: 'gpu = amd', envs: {}}}}"""
BYCODE = "{machines: ['gpua', 'gpun'], envs: [], variants: {}}"


class WhereTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def js(self, expr):
    return run_js("config/where.js", f"(ms => {expr})({MACHINES})")

  def test_imports_without_a_dom(self):
    self.assertEqual(run_js("config/where.js", "Object.keys(m).sort()"), ["byMatches", "codeBuilds", "codeTargets", "targetVars", "targetsOfMachine", "whereTargets"])

  def test_targets_of_a_machine(self):
    """Each environment; none: nothing is built there (not the machine itself)."""
    self.assertEqual(self.js("[m.targetsOfMachine(ms, 'gpun'), m.targetsOfMachine(ms, 'bare'), m.targetsOfMachine(ms, 'gone')]"),
                     [["gpun%default", "gpun%cuda"], [], []])
    self.assertEqual(self.js("[m.targetVars(ms, 'gpun%cuda'), m.targetVars(ms, 'gpua%default'), m.targetVars(ms, 'plain%default')]"),
                     [{"gpu": "nvidia", "cc": "90"}, {"gpu": "amd"}, {}])

  def test_where_targets(self):
    """As Config.machines_of: nothing checked, every M%E (none of a machine without environments); a machine, each of
    its environments; M%E, only it; envs, only those; a variant's machines replace the code's."""
    got = self.js("""[m.whereTargets(ms, {}), m.whereTargets(ms, {machines: [], envs: []}), m.whereTargets(ms, {machines: ['gpun']}),
      m.whereTargets(ms, {machines: ['gpun%cuda']}), m.whereTargets(ms, {envs: ['cuda']}), m.whereTargets(ms, {machines: ['gpun', 'plain%default'], envs: ['cuda']}),
      m.whereTargets(ms, {machines: ['gpua']}, {machines: ['plain'], envs: []}), m.whereTargets(ms, {machines: ['gpun'], envs: ['cuda']}, {envs: ['default']}),
      m.whereTargets(ms, {machines: ['bare']})]""")
    self.assertEqual(got, [["gpua%default", "gpun%default", "gpun%cuda", "plain%default"]] * 2 + [
      ["gpun%default", "gpun%cuda"], ["gpun%cuda"], ["gpun%cuda"], ["gpun%cuda", "plain%default"], ["plain%default"], ["gpun%default"], []])

  def test_code_targets(self):
    """The code's and its variants', once each, in machine order."""
    self.assertEqual(self.js(f"m.codeTargets(ms, {BYCODE})"), ["gpua%default", "gpun%default", "gpun%cuda"])
    self.assertEqual(self.js("m.codeTargets(ms, {machines: ['gpun'], variants: {v: {machines: ['plain', 'gpua']}, w: {machines: []}}})"),
                     ["gpua%default", "gpun%default", "gpun%cuda", "plain%default"])

  def test_code_builds(self):
    """Its builds: the default variant's and each variant's (on the same target too), as the Summary counts them."""
    self.assertEqual(self.js(f"m.codeBuilds(ms, {BYCODE})"), 3)
    self.assertEqual(self.js("m.codeBuilds(ms, {machines: ['gpun'], variants: {v: {machines: ['plain', 'gpua']}, w: {machines: []}}})"), 2 + 2 + 2)
    self.assertEqual(self.js("m.codeBuilds(ms, {machines: ['bare']})"), 0)

  def test_by_matches(self):
    """unset: without the var; default: the others (not one another table of the var is for); a value: those with it;
    only the targets given."""
    every = "m.whereTargets(ms, {})"
    got = self.js(f"""[m.byMatches(ms, {every}, 'gpu', 'default', new Set(['amd'])), m.byMatches(ms, m.codeTargets(ms, {BYCODE}), 'gpu', 'default', new Set(['amd'])),
      m.byMatches(ms, {every}, 'gpu', 'default', new Set(['amd', 'unset'])), m.byMatches(ms, {every}, 'gpu', 'unset', new Set()),
      m.byMatches(ms, {every}, 'gpu', 'nvidia', new Set()), m.byMatches(ms, m.codeTargets(ms, {BYCODE}), 'gpu', 'unset', new Set())]""")
    self.assertEqual(got, [["gpun%default", "gpun%cuda", "plain%default"], ["gpun%default", "gpun%cuda"], ["gpun%default", "gpun%cuda"],
                           ["plain%default"], ["gpun%default", "gpun%cuda"], []])


class RulesTest(unittest.TestCase):
  """The configuration editor's own checks as typed (config/rules.js), in the server's words."""

  def setUp(self):
    need_node(self)

  def js(self, expr):
    return run_js("config/rules.js", expr)

  def test_imports_without_a_dom(self):
    self.assertEqual(self.js("Object.keys(m).sort()"), ["countProblem", "envNameProblem", "fieldMessage", "titleProblem", "varsProblems"])

  def test_vars(self):
    """Every problem with its line, as forms.parse_vars says it; a list over several lines is one entry (its brackets
    in strings and comments not counted)."""
    self.assertEqual(self.js(r"m.varsProblems('a = 1\nthis is not\nb = [1,\n2]\na = 3')"),
                     [{"line": 2, "msg": "expected name = value"}, {"line": 5, "msg": "a again (first on line 1)"}])
    self.assertEqual(self.js(r"""m.varsProblems('# a comment\n\nl = [\n  "]",  # ]\n  2,\n]\n1x = 2\nx = "a # b"')"""),
                     [{"line": 7, "msg": "'1x' is no name (letters, digits, _)"}])
    self.assertEqual(self.js("[m.varsProblems(''), m.varsProblems(undefined)]"), [[], []])

  def test_count(self):
    self.assertEqual(self.js("[m.countProblem('-3'), m.countProblem('many'), m.countProblem('0'), m.countProblem(''), m.countProblem(' 2 ')]"),
                     ["a number, 1 or more"] * 3 + [None, None])

  def test_title(self):
    """One line of at most 80; not another's id nor another's title (without case); a new one needs one; its own id
    or title is fine; spaces are."""
    titles = "{local: 'local', spare: 'spare', '3': 'Titled box'}"
    got = self.js(f"""[m.titleProblem('jureca booster', 'machines', 'local', {titles}), m.titleProblem('Spare', 'machines', 'local', {titles}),
      m.titleProblem('titled BOX', 'machines', 'local', {titles}), m.titleProblem('Titled box', 'machines', '3', {titles}),
      m.titleProblem('local', 'machines', 'local', {titles}), m.titleProblem('', 'machines', 'local', {titles}),
      m.titleProblem(' ', 'codes', '4', {{}}, true), m.titleProblem('x'.repeat(81), 'codes', '4', {{}})]""")
    self.assertEqual(got, [None, "\"Spare\" is the id of machine spare (titles are unique, and no other's id)",
                           '"titled BOX" is also the title of machine 3 (titles are unique)', None, None, None,
                           "a title: the name shown (the id is given: 4)", "one line of text, at most 80 characters"])

  def test_environment_name(self):
    """names.VARIANT_RE, in VARIANT_RULE's words."""
    rule = "letters, digits, _, -, . and : (not first), parts separated by /"
    self.assertEqual(self.js("['/x', ':x', 'a b', 'gnu/12', 'gnu:12', 'default', 'é'].map(m.envNameProblem)"),
                     [rule, rule, rule, None, None, None, None])
    self.assertEqual(self.js("m.envNameProblem('')"), "a name: " + rule)

  def test_field_message(self):
    """The server's message at its field: without the machine or code and the block it names (whose name may have :
    and /), the rest as it is."""
    msgs = ["machines.local flags, line 1: KIND = -flag", "machines.beverin.envs.mi300/gnu-25.07:v12 flags, line 1: KIND",
            "machines.m.envs.e run: runs at once: a number, 1 or more", "codes.m.variants.gnu:12: build only these targets: b!",
            "codes.m.on.jureca%a100/st:v1 vars, line 1: expected name = value", "codes.m.by.gpu.nvidia: tunnel: all",
            "machines.m: max_builds must be a number of builds (1 or more)", 'machines.3.title: "x" is the id of machine x',
            "a title: the name shown (the id is given: 1)"]
    self.assertEqual(self.js(f"{json.dumps(msgs)}.map(m.fieldMessage)"),
                     ["flags, line 1: KIND = -flag", "flags, line 1: KIND", "run: runs at once: a number, 1 or more",
                      "build only these targets: b!", "vars, line 1: expected name = value", "tunnel: all",
                      "max_builds must be a number of builds (1 or more)", '"x" is the id of machine x',
                      "a title: the name shown (the id is given: 1)"])


class TomlPathTest(unittest.TestCase):
  """The code form's step of a server's error (config/tomlpath.js): by the TOML path it starts with."""

  def setUp(self):
    need_node(self)

  def js(self, expr):
    return run_js("config/tomlpath.js", expr)

  def test_imports_without_a_dom(self):
    self.assertEqual(self.js("Object.keys(m).sort()"), ["pathOf", "stepOfPath"])

  def test_step_of_path(self):
    paths = ["codes.demo.variants.mine.cmake.preset", "codes.x.cmake.options", "codes.x.by.gpu.amd.env", "codes.x.path",
             "machines.daint.vars", "codes.x.machines", "codes.x.vars", "codes.x.tunnel", "codes.x.on.daint%gnu.env", "codes.x.run",
             "codes.x", "", None]
    self.assertEqual(self.js(f"{json.dumps(paths)}.map(p => m.stepOfPath(p))"),
                     ["variants", "build", "by", "code", None, "where", "env", "tunnel", "on", "run", "code", None, None])

  def test_path_of(self):
    """The leading dotted path before the first ':' (a variant's name with ':' cuts it early, its step still right)."""
    msgs = ["codes.a.b: msg", "no path here", "codes.demo.variants.mine.cmake.preset: mine: only in CMakeUserPresets.json",
            "codes.m.variants.gnu:12: build only these targets: b!", "TOML: Expected '=' (line 3)", "x: y", ""]
    self.assertEqual(self.js(f"{json.dumps(msgs)}.map(m.pathOf)"),
                     ["codes.a.b", None, "codes.demo.variants.mine.cmake.preset", "codes.m.variants.gnu", None, None, None])


class PathTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def test_short_path(self):
    """~ for the home directory (not another's that starts the same); a long one '…/' and its last two parts."""
    got = run_js("lib/util.js", """(m.setHome('/home/u'), ['/home/u/projects/kronos', '/home/u', '/home/user2/x',
      '/tmp/claude-1000/-home-x-proj/sandbox/codes/at', '/home/u/.config/shipyard/shipyard.toml', '/a/b', ''].map(m.shortPath))""")
    self.assertEqual(got, ["~/projects/kronos", "~", "/home/user2/x", "…/codes/at", "~/…/shipyard/shipyard.toml", "/a/b", ""])

  def test_tilde_path(self):
    """~ for the home only (a whole part), nothing cut (the header's config path: cut to fit by its CSS)."""
    got = run_js("lib/util.js", """(m.setHome('/home/u'), ['/home/u/.config/shipyard/shipyard.toml', '/home/u', '/home/ux/y',
      '/etc/x'].map(p => m.shTilde(p)))""")
    self.assertEqual(got, ["~/.config/shipyard/shipyard.toml", "~", "/home/ux/y", "/etc/x"])

  def test_file_html(self):
    """Whole, ~ for the home, a break after each '/', none after a name's '-' (but for a long one), escaped as in a shell
    and as HTML; its full path in the title."""
    got = run_js("lib/util.js", "(m.setHome('/home/u'), ['/a/b', '/home/u/a<b/c', '/a-b/c-d', '/' + '-'.repeat(37)].map(m.fileHtml))")
    self.assertEqual(got, ['<code title="/a/b">/<wbr>a/<wbr>b</code>', '<code title="/home/u/a\\&lt;b/c">~/<wbr>a\\&lt;b/<wbr>c</code>',
                           '<code title="/a-b/c-d">/<wbr><span class="nobr">a-b/</span><wbr><span class="nobr">c-d</span></code>',
                           f'<code title="/{"-" * 37}">/<wbr>{"-" * 37}</code>'])

  def test_sh_path(self):
    """As Tab in bash types it: the same as names.sh_path (test_params_names.py)."""
    self.assertEqual(run_js("lib/util.js", f"{json.dumps([p for p, _ in SH_PATHS])}.map(m.shPath)"), [w for _, w in SH_PATHS])

  def test_sh_path_with_home(self):
    """The ~ shipyard put for the home stays (and what follows it is escaped), a name's own ~ first is escaped; shortened
    first, then escaped."""
    got = run_js("lib/util.js", r"""(m.setHome('/home/u'), [m.shTilde('/home/u/a=b/~c'), m.shTilde('/home/u'), m.shTilde('/home/u/a\nb'),
      m.shTilde('~x/y'), m.shTilde('/x/#y'), m.shortPath('/home/u/aaaa/bbbb/cccc/dddd/c@d/e f'), m.shortPath('/aaaa/bbbb/cccc/dddd/eeee/dd=dddd/e:f'), m.shortPath('/home/u/a@b')])""")
    self.assertEqual(got, ["~/a\\=b/~c", "~", "~/$'a\\nb'", "\\~x/y", "/x/#y", "~/…/c\\@d/e\\ f", "…/dd\\=dddd/e\\:f", "~/a\\@b"])

  def test_path_in_the_middle(self):
    """pathCopy's max: one over max characters: its first part, '/…/', as many of its last as fit, at least one; nothing left out: as it is."""
    got = run_js("lib/util.js", """[['/a/b/c', 60], ['/home/u/aaaa/bbbb/cccc/dd', 20], ['/home/u/aaaa/bbbb/cccc/dd', 19],
      ['/home/u/aaaa/bbbb', 5], ['/home/uuuuuuuu', 5], ['a/b/cccccc/dd', 9], ['~/aaaa/bbbb/cc', 12]].map(([p, n]) => />([^<]*)</.exec(m.pathCopy(p, 'it', n))[1])""")
    self.assertEqual(got, ["/a/b/c", "/home/…/bbbb/cccc/dd", "/home/…/cccc/dd", "/home/…/bbbb", "/home/uuuuuuuu", "a/…/dd", "\\~/…/bbbb/cc"])  # (a name ~: not the home)

  def test_path_copy(self):
    """With max: shown shortened, its full text in the title and copied; without: as it is. Escaped as in a shell: shown,
    in the title and copied (max: of the path as it is; a cut never after a backslash)."""
    a, b = run_js("lib/util.js", "[m.pathCopy('/tmp/aa/bb', 'it', 8), m.pathCopy('/tmp/aa/bb')]")
    self.assertIn('<span class="mono" title="/tmp/aa/bb">/tmp/…/bb</span>', a)
    self.assertIn('data-copy="/tmp/aa/bb"', a)
    self.assertIn('<span class="mono">/tmp/aa/bb</span>', b)
    a, b = run_js("lib/util.js", "[m.pathCopy('/s/runs/l@x/n=1/r 2', 'it', 14), m.pathCopy(\"/s/it's\")]")
    self.assertIn('<span class="mono" title="/s/runs/l\\@x/n\\=1/r\\ 2">/s/…/n\\=1/r\\ 2</span>', a)
    self.assertIn('data-copy="/s/runs/l\\@x/n\\=1/r\\ 2"', a)
    self.assertIn('<span class="mono">/s/it\\&#39;s</span>', b)
    self.assertIn('data-copy="/s/it\\&#39;s"', b)

  def test_no_home_yet(self):
    self.assertEqual(run_js("lib/util.js", "m.shortPath('/home/u/projects/kronos')"), "/home/u/projects/kronos")


A = '<a href="{0}" target="_blank" rel="noopener">{1}</a>'
# input → its HTML (mdBlock: in <div class="md">)
MARKDOWN = [
  ("a\nb\n\nc", "<p>a<br>b</p><p>c</p>"),  # (a line break stays one)
  ("a  \nb\\\nc", "<p>a<br>b<br>c</p>"),  # (hard breaks: as any)
  ("# T #\n### three\n#### four\n#nohead", '<div class="mdh mdh1">T</div><div class="mdh mdh3">three</div><div class="mdh mdh3">four</div><p>#nohead</p>'),
  ("Title\n===\nSub\n---\ntext", '<div class="mdh mdh1">Title</div><div class="mdh mdh2">Sub</div><p>text</p>'),
  ("**b** *i* _i_ snake_case_x __b__ ***bi*** ~~s~~ ~t~ ~/a and ~/b 2*3*4", "<p><b>b</b> <i>i</i> <i>i</i> snake_case_x <b>b</b> <b><i>bi</i></b> <del>s</del> <del>t</del> ~/a and ~/b 2*3*4</p>"),
  ("\\*no\\* \\_no\\_ \\~~no~~ \\# \\[x](#y) `a \\* b` `` x ` y ``", "<p>*no* _no_ ~~no~~ # [x](#y) <code>a \\* b</code> <code>x ` y</code></p>"),
  ("- a\n  - b\n    - c\n- d", "<ul><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li><li>d</li></ul>"),
  ("1. a\n  - b\n2. c", "<ol><li>a<ul><li>b</li></ul></li><li>c</li></ol>"),  # (deeper than its item's marker: inside it)
  ("3. x\n4) y", '<ol start="3"><li>x</li></ol><ol start="4"><li>y</li></ol>'),
  ("- a\nlazy\n- b\n\n  more of b", "<ul><li><p>a<br>lazy</p></li><li><p>b</p><p>more of b</p></li></ul>"),
  ("* one\n+ two", "<ul><li>one</li></ul><ul><li>two</li></ul>"),
  ("- [ ] todo\n- [x] done **b**\n- [y] not", '<ul><li class="task"><input type="checkbox" disabled> todo</li>'
   '<li class="task"><input type="checkbox" disabled checked> done <b>b</b></li><li>[y] not</li></ul>'),
  ("- [ ] a\n\n- [X] b", '<ul><li class="task"><p><input type="checkbox" disabled> a</p></li><li class="task"><p><input type="checkbox" disabled checked> b</p></li></ul>'),
  ("> quote\nlazy\n> > deep\n\nafter", "<blockquote><p>quote<br>lazy</p><blockquote><p>deep</p></blockquote></blockquote><p>after</p>"),
  ("> - a\n> ```\n> x\n> ```", "<blockquote><ul><li>a</li></ul><pre>x</pre></blockquote>"),
  ("---\n***\n- - -\n___", "<hr><hr><hr><hr>"),
  ("| a | :b: | c |\n|:--|:-:|--:|\n| `x\\|y` | 2 \\| 3 | `p | q` |\n| only |",
   '<div class="mdtab"><table><tr><th style="text-align:left">a</th><th style="text-align:center">:b:</th><th style="text-align:right">c</th></tr>'
   '<tr><td style="text-align:left"><code>x|y</code></td><td style="text-align:center">2 | 3</td><td style="text-align:right"><code>p | q</code></td></tr>'
   '<tr><td style="text-align:left">only</td><td style="text-align:center"></td><td style="text-align:right"></td></tr></table></div>'),
  ("x | y\n-|-\n1 | 2 | 3", '<div class="mdtab"><table><tr><th>x</th><th>y</th></tr><tr><td>1</td><td>2</td></tr></table></div>'),
  ("| | |\n|---|---|\n| a | b |", '<div class="mdtab"><table><tr><td>a</td><td>b</td></tr></table></div>'),
  ("| a | b |\n|---|", "<p>| a | b |<br>|---|</p>"),  # (not as many cells: no table)
  ("```py\nx = 1\n\n<b>\n```\n~~~\nunclosed\n```", "<pre>x = 1\n\n&lt;b&gt;</pre><pre>unclosed\n```</pre>"),
  ("````\n```\n````\n  ```\n  a\n   b\n  ```", "<pre>```</pre><pre>a\n b</pre>"),
  ("see https://x.org/a_b_c. and www.e.org/x), (https://e.org/a(b)c) <https://y.org/?a=1&b=2> https:// x",
   "<p>see " + A.format("https://x.org/a_b_c", "https://x.org/a_b_c") + ". and " + A.format("http://www.e.org/x", "www.e.org/x") + "), ("
   + A.format("https://e.org/a(b)c", "https://e.org/a(b)c") + ") " + A.format("https://y.org/?a=1&amp;b=2", "https://y.org/?a=1&amp;b=2") + " https:// x</p>"),
  ("[a `b|c` **d**](https://x.org/a_b) [](#x) [m](mailto:a@b.c \"t\")",
   "<p>" + A.format("https://x.org/a_b", "a <code>b|c</code> <b>d</b>") + " " + A.format("#x", "#x") + " " + A.format("mailto:a@b.c", "m") + "</p>"),
  ("![a plot](https://e.org/p.png) ![x](javascript:alert(1))",
   '<p><a href="https://e.org/p.png" class="mdimg" title="image: https://e.org/p.png" target="_blank" rel="noopener">a plot</a> ![x](javascript:alert(1))</p>'),
  ("footnote[^1]\n\n[^1]: the note", "<p>footnote[^1]</p><p>[^1]: the note</p>"),  # (as text)
  # no HTML of its own, no other links
  ("<script>alert(1)</script>\n<img src=x onerror=alert(1)>", "<p>&lt;script&gt;alert(1)&lt;/script&gt;<br>&lt;img src=x onerror=alert(1)&gt;</p>"),
  ("[x](javascript:alert(1)) [y](JavaScript:x) [z](data:text/html,x) <javascript:x> [q](https://a.org\" onclick=\"x)",
   "<p>[x](javascript:alert(1)) [y](JavaScript:x) [z](data:text/html,x) &lt;javascript:x&gt; [q](" + A.format("https://a.org", "https://a.org")
   + "&quot; onclick=&quot;x)</p>"),  # (a quote ends a bare link)
  ("`<b>` **<i>x</i>** [<b>](#a) \u0000 0 \u0000", "<p><code>&lt;b&gt;</code> <b>&lt;i&gt;x&lt;/i&gt;</b> " + A.format("#a", "&lt;b&gt;") + " � 0 �</p>"),
]


class MarkdownTest(unittest.TestCase):
  """A description's Markdown, GitHub flavored (lib/md.js): blocks, then the inline marks; no HTML of its own."""

  def setUp(self):
    need_node(self)

  def test_html(self):
    got = run_js("lib/md.js", f"{json.dumps([x for x, _ in MARKDOWN])}.map(m.mdBlock)")
    for (md, want), g in zip(MARKDOWN, got):
      with self.subTest(md):
        self.assertEqual(g, f'<div class="md">{want}</div>')
    self.assertEqual(run_js("lib/md.js", "['', '  \\n ', null].map(m.mdBlock)"), ["", "", ""])

  def test_plain(self):
    """As plain text (a tooltip) and its first line (a list): the new marks go too."""
    got = run_js("lib/md.js", """['> - [ ] **todo** ~~x~~\\n> 1. b', '```\\ncode\\n```\\n~~~\\nmore', '***\\n\\\\*a\\\\* \\\\| <https://x.org>', '| a \\\\| b | c |\\n|--|--|',
      '![p](https://e.org/p.png)'].map(t => [m.mdPlain(t), m.mdLine(t)])""")
    self.assertEqual(got, [["· todo x\n1. b", "todo x"], ["code\nmore", "code"], ["*a* | https://x.org", "*a* | https://x.org"],
                           ["a | b · c", "a | b · c"], ["p", "p"]])

  def test_first_line_as_the_page(self):
    """The CLI's line of a description strips the new marks as the page's does."""
    from shipyard.cli.text import first_line
    xs = ["> quote", "- [ ] todo", "- [x] ~~done~~ now", "```sh\nmodule load x\n```", "***\n> > # deep", "~~~\n\n=== \nTitle", "> \n\nx"]
    self.assertEqual([first_line(x) for x in xs], ["quote", "todo", "done now", "module load x", "deep", "Title", "x"])
    self.assertEqual([first_line(x) for x in xs], run_js("lib/md.js", f"{json.dumps(xs)}.map(m.mdLine)"))

  def test_in_a_moment(self):
    """5000 lines, and texts that would take long to read with a careless pattern: each in a moment."""
    got = run_js("lib/md.js", r"""(() => {
      const big = Array.from({length: 5000}, (_, i) => [`- item **${i}** \`x\` [l](https://x.org/${i})`, '| a | b |', '|---|---|', '  - deep *i* ~~s~~', '> q', '```', 'code', '```',
        'para https://e.org/a_b', '1. one', ''][i % 11]).join('\n');
      const bad = ['**a '.repeat(5000), '`' + ' ``'.repeat(3000) + ' ```'.repeat(3000), '- '.repeat(3000), '> '.repeat(2000) + 'x', '['.repeat(5000) + '](', 'https://' + 'a('.repeat(3000),
        '*a '.repeat(5000), '~a '.repeat(5000), '_a '.repeat(5000), '|'.repeat(5000) + '\n' + '|-'.repeat(2500), '> a\n'.repeat(3000), Array.from({length: 1000}, (_, i) => '>'.repeat(i) + ' x').join('\n'),
        Array.from({length: 3000}, (_, i) => ' '.repeat(i) + '- x').join('\n'), '[a](' + '('.repeat(5000), 'x\n'.repeat(20000), '| a |\n|---|\n' + '| b |\n'.repeat(5000)];
      return [big, ...bad].map(t => { const t0 = Date.now(); m.mdBlock(t); m.mdLine(t); return Date.now() - t0; });
    })()""")
    self.assertLess(max(got), 1500, got)


class AgoTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def test_days_after_a_day(self):
    """Hours up to 24, then days."""
    self.assertEqual(run_js("lib/util.js", "[25, 23].map(h => m.ago(Date.now() / 1000 - h * 3600))"), ["1d ago", "23h ago"])

  def test_the_time_itself(self):
    """In HTML: a span with the time (its year, to the second) in its title; in a title: the time after it."""
    t, at = run_js("lib/util.js", "(t => [m.agoT(t), [m.agoT(0), m.agoTip(0)]])(Date.now() / 1000 - 60)")
    self.assertRegex(t, r'^<span class="when" title="[^"]*\d{4}[^"]*">60s ago</span>$')
    self.assertEqual(at, ["", ""])
    tip, a, t = run_js("lib/util.js", "(t => [m.agoTip(t), m.ago(t), m.agoT(t)])(Date.now() / 1000 - 3 * 86400)")
    st = re.search(r'title="([^"]*)"', t)[1]
    self.assertEqual(tip, f"{a} ({st})")
    self.assertEqual(a, "3d ago")
    self.assertRegex(st, r"\d\d:\d\d:\d\d")  # (the seconds: a build matched to a Slurm job)


class EventLineTest(unittest.TestCase):
  """A line of the event log (lib/eventline.js): where it links to (its batch, build, run, version, else what it is about;
  one deleted since: its study), its mark, who it is about when that is not the thing whose History it is in."""

  def setUp(self):
    need_node(self)

  def links(self, *events):
    return run_js("lib/eventline.js", f"{json.dumps(events)}.map(m.eventLink)")

  def test_where_it_links(self):
    S = {"kind": "study", "subject": "2"}
    got = self.links(
      {**S, "refs": {"batch": 82, "runs": [1, 2], "builds": [5]}},
      {**S, "refs": {"batch": 82, "runs": [1, 2]}, "gone": {"batch": True, "runs": [1, 2]}},
      {"kind": "code", "subject": "demo", "refs": {"builds": [521]}},
      {**S, "refs": {"runs": [12]}},
      {**S, "refs": {"runs": [12]}, "gone": {"runs": [12]}},
      {**S, "refs": {"builds": [5, 6]}},
      {"kind": "code", "subject": "demo", "refs": {"version": 40}, "detail": {"n": 3}},
      {**S, "refs": {"version": 41}},
      {"kind": "machine", "subject": "local", "refs": {}},
      {"kind": "machine", "subject": None, "refs": {}},
      {"kind": "study", "subject": "a b", "refs": {}},
      {"kind": "machine", "subject": "local", "refs": {"batch": 3}, "of": {"study": ["7"]}})
    self.assertEqual(got, [
      ["#/runs/2/runs?batch=82", "#82"], ["#/runs/2", ""], ["#/build/521", "build 521"], ["#/run/12", "run 12"], ["#/runs/2", ""],
      ["#/runs/2/builds", "2 builds"], ["#/config/codes/demo/history", "v3"], ["#/runs/2/settings", "its version"],
      ["#/config/machines/local", ""], ["", ""], ["#/runs/a%20b", ""], ["#/runs/7/runs?batch=3", "#3"]])

  def test_mark_and_about(self):
    got = run_js("lib/eventline.js", """[['run', 'action'], ['batch_done', 'outcome'], ['odd', 'action'], ['odd', 'outcome'], ['odd', 'change']]
      .map(([what, group]) => m.eventIcon({what, group}))""")
    self.assertEqual(got, ["▶", "●", "•", "●", "✎"])
    got = run_js("lib/eventline.js", f"""(await import({json.dumps((JS / 'lib/names.js').as_uri())})).setTitles({{machines: {{'3': 'Daint'}}, codes: {{q: 'Quda'}}}}) || [
      m.eventAbout({{kind: 'study', subject: '2'}}, 'study', '2'), m.eventAbout({{kind: 'study', subject: '2'}}, 'machine', '3'),
      m.eventAbout({{kind: 'machine', subject: '3'}}, 'machine', 'local'), m.eventAbout({{kind: 'code', subject: 'q'}}, 'study', '2'),
      m.eventAbout({{kind: 'machine', subject: null}}, 'machine', '3')]""")
    self.assertEqual(got, ["", "study 2: ", "machine Daint: ", "code Quda: ", ""])


class LogLineTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def stamps(self, expr):
    return re.findall(r'data-ts="([^"]*)"(?: title="([^"]*)")?', run_js("lib/logline.js", expr))

  def test_stamps(self):
    """The date where the day changes, else the time (the date in its title)."""
    got = self.stamps("m.fmtLog('2026-10-04 23:59:58 a\\nno stamp\\n2026-10-04 23:59:59 b\\n2026-10-05 00:00:01 \\x1b[31mc')")
    self.assertEqual(got, [("2026-10-04 23:59:58 ", ""), ("23:59:59 ", "2026-10-04"), ("2026-10-05 00:00:01 ", "")])

  def test_stamps_by_part(self):
    """Each part of a log begins with the date, and goes on where it was (a log read in pieces)."""
    got = self.stamps("""['prep', 'build', 'prep', 'build'].map((p, i) => m.fmtLog(`2026-10-04 10:00:0${i} x`, p)).join('')""")
    self.assertEqual([t for t, _ in got], ["2026-10-04 10:00:00 ", "2026-10-04 10:00:01 ", "10:00:02 ", "10:00:03 "])

  def test_part_read_in_pieces(self):
    """A line cut where a piece ends is one line (the server's line numbers count on it); its end without a newline too."""
    def lines(*texts):
      html, asked = run_js("lib/logline.js", f"""(async texts => {{
        const size = texts.join('').length, asked = []; let offset = 0;
        globalThis.fetch = async url => {{ asked.push(url); const text = texts.shift(); offset += text.length; return {{ok: true, status: 200, json: async () => ({{text, offset, size}})}}; }};
        const o = {{html: '', pending: '', offset: 0, size: null, ansi: {{}}, day: {{}}}};
        await m.readPart(o, '/log?part=build');
        return [o.html, asked]; }})({json.dumps(texts)})""")
      self.assertEqual(asked, [f"/log?part=build&offset={len(''.join(texts[:i]))}" for i in range(len(texts))])
      return re.sub("<.*?>", "|", html)
    self.assertEqual(lines("a\nbb", "b\nc\n"), "|a|\n|bbb|\n|c|\n")
    self.assertEqual(lines("a\n", "\nb", "b"), "|a|\n||\n|bb|\n")
    self.assertEqual(lines("a", "b", "c\n\n"), "|abc|\n||\n")
    self.assertEqual(lines(""), "")


class ErrSpotTest(unittest.TestCase):
  """The field of a problem, from the server's messages (the form's, and the study's with 'STUDY: ' before them)."""
  def setUp(self):
    need_node(self)

  def spots(self, *msgs):
    keys = ["css", "row", "name", "field", "line", "soft"]
    return [None if sp is None else {k: sp[k] for k in keys if k in sp} for sp in run_js("form/spots.js", f"{list(msgs)!r}.map(m.errSpot)")]

  def test_imports_without_a_dom(self):
    self.assertEqual(run_js("form/spots.js", "Object.keys(m)"), ["errSpot"])

  def test_err_spot_reads_the_servers_messages(self):
    name, values = (lambda n: {"row": "axes", "name": n, "field": "name"}), (lambda n: {"row": "axes", "name": n, "field": "values"})
    self.assertEqual(self.spots("'1 bad-name': a name (letters, digits, _; not first a digit)",
                                "sweep: value '1x': a name (letters, digits, _; not first a digit)"), [name("1 bad-name"), name("1x")])
    self.assertEqual(self.spots("n twice", "n twice (a value and a computed value)", "sweep: n twice"), [name("n")] * 3)
    self.assertEqual(run_js("form/spots.js", "m.errSpot('n twice (a value and a computed value)').or"), {"row": "computed", "name": "n", "field": "name"})
    self.assertEqual(self.spots("lattice = '1..4': not a number or a grid"), [values("lattice")])
    self.assertEqual(run_js("form/spots.js", "m.errSpot(\"lattice = '1..4': not a number or a grid\").or"), {"css": '[data-s="scaling.counts"]', "over": "lattice"})
    self.assertEqual(self.spots("n: 1:10:0: a step of 0 (start:stop:step)", "n: its values", "n: 1:20000: 20000 values (at most 10000)"),
                     [{**values("n"), "soft": True}] * 3)
    self.assertEqual(run_js("form/spots.js", "m.errSpot('sweep: n: its values').names"), ["sweep", "n"])  # (the first value row there)
    self.assertEqual(self.spots("repeats: a number (1 or more)", "warm-up repeats: a number below the repeats (2): those run first, the others after them",
                                "scaling: 'x y': a name (letters, digits, _), e.g. nodes"),
                     [{"css": '[data-s="repeats"]'}, {"css": '[data-s="warmup"]'}, {"css": '[data-s="scaling.over"]'}])
    self.assertEqual(self.spots("the job script, line 3: {nn}: unknown placeholder {nn}"), [{"css": '[data-s="script"]', "line": 3}])
    self.assertEqual(self.spots("no runs yet", "x: unknown placeholder {x}"), [None, {}])  # (the field with {x})
    self.assertEqual(self.spots("s: output file big: when = 'm > 1': m: no name", "s: output file 'o.json': when = a condition, one line (e.g. ...)",
                                "output file a: 2 runs on 3 write the same file"),
                     [{"row": "outputs", "name": "big", "field": "when"}, {"row": "outputs", "name": "o.json", "field": "when"}, {"row": "outputs", "name": "a", "field": "path"}])
    self.assertEqual(self.spots("sweep: tasks per run = abc(: not arithmetic", "sweep: tasks per run uses {n}, which vary within a run"), [{"css": '[data-s="tasks"]'}] * 2)
    self.assertEqual(self.spots('on.a"b env: a line'), [{"css": '[data-srow="on"][data-key="a\\"b"] [data-r="env"]'}])  # (no CSS.escape: no DOM)

  def test_err_spot_of_the_changes_to_the_build(self):
    """[build]'s messages: the field of that kind and text (of the code named), tab Build; a patch: the tab."""
    spots = run_js("form/spots.js", repr([
      "sweep: [build] marker @N@ in include/a.h.in: {code}: what is built is the same for every code (here: the study's values)",
      "duo: [build.demo] CMake argument '-DN={x}': {x}: what is built is the same for every run (here: the study's values)",
      "s: [build] make argument 'V={y}': {y}: …", "s: [build] script tools/set.py: {z}: …", "s: [build] script: the script: written here (text) or a file",
      "s: [build.kronos] ref = 'a b': not a branch, tag or commit", "s: [build] target = [the targets of the code it builds, e.g. \"check2\"]",
      "s: [build] order = [the kinds …]", "s: patch of src/a.c: {N}: …"]) + ".map(m.errSpot).map(x => [x.css || x.row || null, x.name || null, x.field || null, x.tab || null, x.label])")
    self.assertEqual(spots, [
      ["markers", "@N@", "text", "build", "Build: marker @N@ in include/a.h.in"],
      ["cmake_args", "-DN={x}", "arg", "build", "Build: CMake argument -DN={x} (demo)"],
      ["make_args", "V={y}", "arg", "build", "Build: make argument V={y}"],
      ["scripts", "tools/set.py", "args", "build", "Build: script tools/set.py"],
      [None, None, None, "build", "Build: script on the source"],
      ['[data-bcode="kronos"] [data-b="ref"]', None, None, "build", "Build: source (kronos)"],
      ['[data-b="target"]', None, None, "build", "Build: build target"],
      [None, None, None, "build", "Build"],
      [None, None, None, "build", "patch of src/a.c"]])

  def test_err_spot_of_a_value_in_one_run_compiled_in(self):
    """A value in one run in a change to the build (the server refuses it): that field, the value selected in it."""
    msg = "s: {} is in one run, but used at compile time ({}): a build per value cannot be in one run (yet)"
    spots = run_js("form/spots.js", repr([msg.format("L", w) for w in ["CMake arguments", "make arguments (kronos)", "marker @N@ in a.h.in", "script t.py", "the branch (k)", "script on the source"]])
                   + ".map(m.errSpot).map(x => [x.css || x.row || null, x.name || null, x.field || null, x.in || null, x.ph, x.label])")
    self.assertEqual(spots, [["cmake_args", None, "arg", None, "L", "Build: CMake arguments"], ["make_args", None, "arg", '[data-bcode="kronos"]', "L", "Build: make arguments (kronos)"],
                             ["markers", "@N@", "text", None, "L", "Build: marker @N@ in a.h.in"], ["scripts", "t.py", "args", None, "L", "Build: script t.py"],
                             ['[data-bcode="k"] [data-b="ref"]', None, None, None, "L", "Build: the branch (k)"], [None, None, None, None, "L", "Build: script on the source"]])


  def test_err_spot_of_several_job_scripts(self):
    """Which one (job): its machines, or its number; its line; its tasks per run. One job script: none named."""
    def job(*msgs):
      return [[x.get("job"), x.get("line"), x["css"][9:-2], x["label"]] for x in run_js("form/spots.js", f"{list(msgs)!r}.map(m.errSpot)")]
    self.assertEqual(job("the job script for daint, line 3: {nn}: unknown placeholder {nn}", "eiger n=1: job script for daint, eiger%gnu:12, line 14: x",
                         "the job script for eiger%gnu:12: what each run runs", "the #SBATCH lines of the job script for daint use {n}, which vary",
                         "sweep: the job script for no machine, line 2: x", "job script 2: tick the machines it is of (or remove it)"),
                     [[{"on": ["daint"]}, 3, "script", "job script for daint, line 3"],
                      [{"on": ["daint", "eiger%gnu:12"]}, 14, "script", "job script for daint, eiger%gnu:12, line 14"],
                      [{"on": ["eiger%gnu:12"]}, None, "script", "job script for eiger%gnu:12"],
                      [{"on": ["daint"]}, None, "script", "job script for daint"],
                      [{"on": []}, 2, "script", "job script for no machine, line 2"],
                      [{"n": 2}, None, "script", "job script 2"]])
    self.assertEqual(job("*tasks per run* for daint ({n} / 2): x", "the job script for daint, line 2: {ntasks}: nothing else gives the number of tasks: set *tasks per run*, or …",
                         "sweep: job script 2: tasks = abc(: x"),
                     [[{"on": ["daint"]}, None, "tasks", "tasks per run for daint"]] * 2 + [[{"n": 2}, None, "tasks", "tasks per run of job script 2"]])
    self.assertEqual(job("set *tasks per run* for daint, or #SBATCH --ntasks in the job script")[0][0], {"on": ["daint"]})
    self.assertEqual(job("the job script, line 3: x", "*tasks per run* (abc): x"), [[None, 3, "script", "job script, line 3"], [None, None, "tasks", "tasks per run"]])

  def test_err_spot_of_a_codes_job_script(self):
    """Whose (of: the code, or the run group by its number and builds), also of the machines of one of several."""
    def of(*msgs):
      return [[x.get("job"), x.get("of"), x.get("line"), x["label"]] for x in run_js("form/spots.js", f"{list(msgs)!r}.map(m.errSpot)")]
    self.assertEqual(of("n=1: the job script of mini-app, line 3: x", "the job script for daint, eiger of 7, line 2: x", "the #SBATCH lines of the job script of mini use {n}",
                        "the job script of run group 2 (a:x + b:y/z), line 4: x", "job script of mini: unknown placeholder {x}",
                        "the launch command on daint needs the number of tasks: set *tasks per run*, or … in the job script of mini", "the job script loads no environment of mini"),
                     [[None, {"code": "mini-app"}, 3, "job script of mini-app, line 3"],
                      [{"on": ["daint", "eiger"]}, {"code": "7"}, 2, "job script for daint, eiger of 7, line 2"],
                      [None, {"code": "mini"}, None, "job script of mini"],
                      [None, {"group": 2, "builds": ["a:x", "b:y/z"]}, 4, "job script of run group 2, line 4"],
                      [None, {"code": "mini"}, None, "job script of mini"],
                      [None, {"code": "mini"}, None, "tasks per run"], [None, None, None, "job script"]])


# A server for lib/draft.js in node: fetch answers each POST after 30 ms with its body (n: which call), or rejects as
# aborted; document only hidden or not, its listeners kept (D.shown() calls them)
DRAFT_ENV = """(() => {
  const D = globalThis.D = {posts: [], applied: [], listeners: [], fail: false};
  globalThis.document = {hidden: false, addEventListener: (e, f) => D.listeners.push(f), removeEventListener: (e, f) => { D.listeners = D.listeners.filter(x => x !== f); }};
  D.shown = () => { document.hidden = false; D.listeners.slice().forEach(f => f()); };
  globalThis.fetch = (url, o) => new Promise((ok, no) => {
    const b = JSON.parse(o.body), n = D.posts.push(b);
    if (D.fail) return no(new TypeError('Failed to fetch'));
    const t = setTimeout(() => ok({ok: true, status: 200, json: async () => ({n, b})}), 30);
    o.signal.addEventListener('abort', () => { clearTimeout(t); no(Object.assign(new Error('aborted'), {name: 'AbortError'})); });
  });
  D.wait = ms => new Promise(r => setTimeout(r, ms));
  D.body = {v: 0};
  D.d = m.drafter({url: () => '/api/x', body: () => D.body, apply: (r, sent) => D.applied.push([r, sent]), ms: 50});
  return D;
})()"""


class PhNamesTest(unittest.TestCase):
  """The names of values a text uses (form/phnames.js), the same cases read by the server (studies: ph_names, calc_names)."""
  TEXTS = {
    "#SBATCH --ntasks-per-node={min(gp, 8)}": ["gp"], "{a} {b[1]} {a}": ["a", "b"], "{a[0] * b[0]} {prod(g)}": ["a", "b", "g"],
    "{max ( a , min(b[1],2) ) // 2x2x1}": ["a", "b"], "{-a}": ["a"], "{a%2}": ["a"], "{(a)}": ["a"], "{a[-1]}": ["a"],
    "{min} {min + 1}": ["min"],  # (a value of a function's name)
    "{sbatch:gp} {sbatch:gp * 2} {a + sbatch:cpus_per_task}": ["a"], "{demo.prefix} {7.prefix} {demo:dbg.env} {demo-x:dbg.prefix}": [],
    "{{a}} {{a * b}} ${a} ${a * b}": [], "${{a}}": ["a"], "{{{a}}}": [], "{{a} {b}": ["a", "b"], "{a}} {b * 2}}": ["a"],
    "{a-1,b-2} {a,b} {1..3} {a b} {} { a } {x-y}": ["a", "b", "x", "y"], "awk '{print $1 * a}'": [], "awk '{print a-1}'": ["a", "print"],
    "{gp2 * 1e5} {2 * gp_2} {3x3 * a}": ["a", "gp2", "gp_2"], "{a *\n b}": [], "{größe} {größe * 2} {n_é[0]}": ["größe", "n_é"], "": [], "gp * 2": [],
  }
  EXPRS = {"c * 2": ["c"], "prod(g) / n[0] + 2x2x1": ["g", "n"], "2": [], "min * 2": ["min"],
           "sbatch:gp + a": ["a"], "größe // 2": ["größe"]}
  TASKS = {"{tt} * 2": ["tt"], "tt * 2": ["tt"], "min({n}, prod(g)) * {a[0] * b}": ["a", "b", "g", "n"], "{sbatch:x} * 8": [], "": [], "8": []}

  def setUp(self):
    need_node(self)

  def both(self, js, cases, py):
    """The page's names of each text, and the server's, are those told (sbatch:NAME, CODE.prefix: not values)."""
    got = run_js("form/phnames.js", f"{json.dumps(list(cases))}.map(t => [...new Set(m.{js}(t).map(u => u.name))].sort())")
    for (t, want), page in zip(cases.items(), got):
      with self.subTest(text=t):
        self.assertEqual(page, want)
        self.assertEqual(sorted(n for n in py(t) if not re.search("[.:]", n)), want)

  def test_names_of_a_text(self):
    self.both("phUses", self.TEXTS, ph_names)

  def test_names_of_an_expression(self):
    """A computed value, without braces."""
    self.both("calcUses", self.EXPRS, calc_names)

  def test_names_of_tasks_per_run(self):
    self.both("tasksUses", self.TASKS, lambda t: Study.tasks_names(SimpleNamespace(tasks=t)))

  def test_names_of_a_patch(self):
    """{a}, {a[0]} only, also in other braces (a patch's lines: no arithmetic)."""
    self.both("patchUses", {"int n[] = {{a}, {b[1]}}; f{c * 2} {d, e} ${g}": ["a", "b", "g"]}, lambda t: patch_names("+" + t))

  def test_parts(self):
    """Its [i] each time, null: the whole (an index worked out too)."""
    self.assertEqual(run_js("form/phnames.js", "m.phUses('{g[1]} {g} {g[0] * h[2]} {prod(g)} {g[i]}').map(u => [u.name, u.part])"),
                     [["g", 1], ["g", None], ["g", 0], ["h", 2], ["g", None]])

  def test_nothing(self):
    self.assertEqual(run_js("form/phnames.js", "[undefined, null, ''].flatMap(t => [m.phUses(t), m.calcUses(t), m.tasksUses(t), m.patchUses(t)].flat())"), [])

  def via(self, computed, own):
    """viaUses of the computed values ({name: expr}), and the names usedVia says are used of those used themselves."""
    return run_js("form/phnames.js", f"(v => [v, [...m.usedVia(v, new Set({json.dumps(own)}))].sort()])"
                                     f"(m.viaUses(Object.entries({json.dumps(computed)}).map(([name, expr]) => ({{name, expr}}))))")

  def test_used_via_a_computed_value(self):
    """A, B in C = A + B, C used: both used via C, the user's example."""
    self.assertEqual(self.via({"C": "A + B"}, ["C"]), [{"A": ["C"], "B": ["C"]}, ["A", "B", "C"]])

  def test_used_via_a_chain(self):
    """A → B → C: A via B only (the direct ones), used through both."""
    self.assertEqual(self.via({"B": "A * 2", "C": "B + 1"}, ["C"]), [{"A": ["B"], "B": ["C"]}, ["A", "B", "C"]])

  def test_used_via_an_unused_end(self):
    """C used nowhere: neither are A and B; a value of its own name (C = C + 1, refused by the server) and a cycle stop."""
    self.assertEqual(self.via({"B": "A * 2", "C": "B + 1"}, []), [{"A": ["B"], "B": ["C"]}, []])
    self.assertEqual(self.via({"C": "C + A", "D": "E", "E": "D"}, []), [{"A": ["C"], "E": ["D"], "D": ["E"]}, []])

  def test_used_via_two_ways(self):
    """A in C (not used) and in D (used): used, both said; a name of Object's own (constructor) is a name too."""
    self.assertEqual(self.via({"C": "A + 1", "D": "A * constructor"}, ["D"]),
                     [{"A": ["C", "D"], "constructor": ["D"]}, ["A", "D", "constructor"]])


class PlacesTest(unittest.TestCase):
  """Where each value is used (form/places.js): the places of each kind with their spots (the field, the line, the
  placeholder), and what is said under the value's row in What varies (usedIn)."""
  def setUp(self):
    need_node(self)

  FORM = {"code": "k", "codes": ["k"], "axes": [{"name": "A", "values": "1, 2"}, {"name": "B", "values": "x, y"}, {"name": "Z", "values": "1, 2"}],
          "computed": [{"name": "C", "expr": "A * 2"}],
          "script": "#SBATCH -N 1\nrun --a {A} --c {C}", "jobs": [{"machines": ["m2"], "script": "run {B}", "tasks": "{A} * 2"}],
          "files": [{"name": "in.txt", "text": "b = {B}\n"}], "outputs": [{"name": "o", "path": "out_{A}.json"}],
          "build": {"k": {"ref": "", "markers": [{"file": "a.h.in", "marker": "@X@", "text": ""}, {"file": "b.h.in", "marker": "@B@", "text": "{B}"}],
                          "scripts": [{"src": "repo", "file": "t.py", "args": "--n {A}", "values": ["B"]}], "cmake_args": ["", "-DC={C}"], "make_args": ["M={B}"]}},
          "patches": [{"file": "src/a.c", "diff": "+int b = {B};\n"}]}
  SCRIPTS = [{"text": "#SBATCH -N 1\nrun --a {A} --c {C}", "label": "job script 1"}, {"text": "run {B}", "label": "job script 2", "k": 1}]

  def places(self, form=None, config=None):
    return run_js("form/places.js", f"m.valuePlaces({json.dumps(form or self.FORM)}, {{scripts: {json.dumps(self.SCRIPTS)}, codes: ['k'], config: {json.dumps(config)}}})")

  def test_places_of_each_kind(self):
    """A job script's line (of job script 2: its card), tasks per run, an output's path, an input file's line, each
    change to the build by its row (an empty one before it counts), a patch, the configuration's; the placeholder."""
    vs = {v["name"]: v for v in self.places(config={"B": [{"label": "machine m2: env", "line": "X={B}", "kind": "machines", "id": "m2", "step": "runs"}]})}
    pick = lambda n: [[x["label"], x.get("spot", {}).get("css") or x.get("spot", {}).get("row"), x.get("spot", {}).get("line") or x.get("spot", {}).get("i"),  # noqa: E731
                       x.get("spot", {}).get("ph"), x.get("spot", {}).get("job"), x.get("tab") or x.get("href")] for x in vs[n]["places"]]
    self.assertEqual(pick("A"), [["Build: script t.py", "scripts", 0, "A", None, "build"],
                                 ["job script 1, line 2", '[data-s="script"]', 2, "A", None, "script"],
                                 ["tasks per run of job script 2", '[data-s="tasks"]', None, "A", {"n": 2}, "script"],
                                 ["output file o", "outputs", None, "A", None, "outputs"]])
    self.assertEqual(pick("B"), [["patch of src/a.c (compile time)", '[data-ptfile="src/a.c"]', None, None, None, "build"],
                                 ["Build: marker @B@ in b.h.in", "markers", 1, "B", None, "build"], ["Build: script t.py", "scripts", 0, "B", None, "build"],
                                 ["Build: make arguments", "make_args", 0, "B", None, "build"], ["job script 2, line 1", '[data-s="script"]', 1, "B", {"n": 2}, "script"],
                                 ["input file in.txt, line 1", "files", 1, "B", None, "files"], ["machine m2: env", None, None, None, None, "#/config/machines/m2"]])
    self.assertEqual(pick("C"), [["Build: CMake arguments", "cmake_args", 1, "C", None, "build"], ["job script 1, line 2", '[data-s="script"]', 2, "C", None, "script"]])
    self.assertEqual([vs[n]["used"] for n in "ABCZ"], [True, True, True, False])
    self.assertEqual(vs["A"]["via"], ["C"])
    self.assertEqual(vs["B"]["jobs"], [True, True])  # (job script 1 gets it too: its files, its build)
    self.assertEqual({k: v for k, v in vs["A"]["places"][1]["spot"].items() if k in ("only", "tab", "label")}, {"only": True, "tab": "script", "label": "job script 1, line 2"})

  def test_the_build_of_several_codes(self):
    """Each code's fields within its own part (in); a scaling's {size} counts for {global_size}."""
    form = {"code": "a", "codes": ["a", "b"], "scaling": {"kind": "strong", "over": "nodes"}, "build": {"a": {"cmake_args": ["-DN={size}"]}, "b": {"ref": "r/{global_size}"}}}
    got = run_js("form/places.js", f"m.valuePlaces({json.dumps(form)}, {{codes: ['a', 'b']}}).find(v => v.name === 'global_size').places.map(x => [x.label, x.spot])")
    self.assertEqual(got, [["Build: CMake arguments (a)", {"row": "cmake_args", "in": '[data-bcode="a"]', "i": 0, "field": "arg", "tab": "build", "label": "Build: CMake arguments (a)", "only": True, "ph": "size"}],
                           ["Build: the branch (b)", {"css": '[data-bcode="b"] [data-b="ref"]', "tab": "build", "label": "Build: the branch (b)", "only": True, "ph": "global_size"}]])

  def used(self, name, **o):
    return run_js("form/places.js", f"(vs => m.usedIn(vs.find(v => v.name === {json.dumps(name)}), {{vs, ...{json.dumps(o)}}}))(m.valuePlaces({json.dumps(self.FORM)}, {{scripts: {json.dumps(self.SCRIPTS)}, codes: ['k']}}))")

  def test_used_in(self):
    """At most max places, the others counted; through which computed values; the badge's where; not used, or not
    known yet; the job scripts it is not in; in one run."""
    b = self.used("B", max=3, build={"B": ["patch of src/a.c", "marker @B@ in b.h.in"]})
    self.assertEqual([b["state"], [x["label"] for x in b["places"]], b["more"], b["via"], b["build"], b["one"]],
                     ["used", ["patch of src/a.c (compile time)", "Build: marker @B@ in b.h.in", "Build: script t.py"], 3, [], ["patch of src/a.c", "marker @B@ in b.h.in"], False])
    a = self.used("A", byJob=[{"name": "A", "job": 1, "text": "{A} is not used in job script 2: …"}, {"name": "B", "job": 1, "text": "…"}])
    self.assertEqual([a["state"], a["via"], a["viaOff"], a["more"], [x["job"] for x in a["notIn"]]], ["used", ["C"], [], 1, [1]])
    self.assertEqual([self.used("Z")["state"], self.used("Z", asking=True)["state"], self.used("Z", partner="A")["state"], self.used("Z", partner="A")["partner"]],
                     ["unused", "looking", "partner", "A"])
    self.assertEqual(self.used("B", build={"B": ["CMake arguments"]}, one=True)["one"], True)

  def test_one_run_names(self):
    """In one run, or paired with one that is; a computed value worked out of one (through another too)."""
    form = {"axes": [{"name": "a", "one_run": True, "zip": "A"}, {"name": "b", "zip": "A"}, {"name": "c", "zip": "B"}, {"name": " d ", "one_run": True}],
            "computed": [{"name": "w", "expr": "v + 1"}, {"name": "v", "expr": "prod(d)"}, {"name": "u", "expr": "c * 2"}]}
    self.assertEqual(run_js("form/places.js", f"m.oneRunNames({json.dumps(form)})"), ["a", "b", "d", "v", "w"])


class DraftTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def run_draft(self, steps):
    return run_js("lib/draft.js", f"(async D => {{ {steps}; return [D.posts, D.applied]; }})({DRAFT_ENV})")

  def test_one_call_per_pause(self):
    """Ten edits 5 ms apart: one call, with the last body, applied once."""
    posts, applied = self.run_draft("for (let i = 1; i <= 10; i++) { D.body = {v: i}; D.d.kick(); await D.wait(5); } await D.wait(150)")
    self.assertEqual(posts, [{"v": 10}])
    self.assertEqual(applied, [[{"n": 1, "b": {"v": 10}}, {"v": 10}]])

  def test_the_same_body_not_sent_again(self):
    """Its answer applied again instead; a body on its way not sent twice."""
    posts, applied = self.run_draft("D.d.now(); D.d.now(); await D.wait(80); D.d.now(); await D.wait(80)")
    self.assertEqual(posts, [{"v": 0}])
    self.assertEqual([r["n"] for r, _ in applied], [1, 1])

  def test_an_older_answer_never_applied(self):
    """A newer body aborts the call on its way: only its answer applied."""
    posts, applied = self.run_draft("D.d.now(); await D.wait(10); D.body = {v: 1}; D.d.now(); await D.wait(100)")
    self.assertEqual(posts, [{"v": 0}, {"v": 1}])
    self.assertEqual(applied, [[{"n": 2, "b": {"v": 1}}, {"v": 1}]])

  def test_back_to_the_body_answered_before(self):
    """Its answer applied again at once, and the call on its way (of a body no longer there) never applied."""
    posts, applied = self.run_draft("await D.d.now(); D.body = {v: 1}; D.d.now(); await D.wait(10); D.body = {v: 0}; D.d.now(); await D.wait(80)")
    self.assertEqual(posts, [{"v": 0}, {"v": 1}])
    self.assertEqual([r["n"] for r, _ in applied], [1, 1])

  def test_cancel(self):
    """Nothing on its way applied, nothing debounced sent; the same body sent anew after."""
    posts, applied = self.run_draft("D.d.now(); D.d.cancel(); D.d.kick(); D.d.cancel(); await D.wait(100); D.d.now(); await D.wait(80)")
    self.assertEqual(posts, [{"v": 0}, {"v": 0}])
    self.assertEqual([r["n"] for r, _ in applied], [2])

  def test_no_answer_and_problems_of_the_body(self):
    """No answer: fail, and the same body sent again next time; a body that throws: fail with its message, nothing
    sent; none (no editor): nothing at all."""
    posts, applied = self.run_draft("""D.fail = true; await D.d.now(); D.fail = false; await D.d.now(); await D.wait(80);
      D.body = null; await D.d.now(); D.d = m.drafter({url: () => '/api/x', body: () => { throw new Error('a name twice'); },
      apply: (r, sent) => D.applied.push([r, sent])}); await D.d.now()""")
    self.assertEqual(posts, [{"v": 0}, {"v": 0}])
    self.assertEqual(applied, [[{"fail": "No answer from shipyard serve", "status": 0, "data": {}}, {"v": 0}],
                               [{"n": 2, "b": {"v": 0}}, {"v": 0}], [{"fail": "a name twice"}, None]])

  def test_not_sent_while_hidden(self):
    """Sent once the page is shown again."""
    posts, applied = self.run_draft("document.hidden = true; D.d.kick(); await D.wait(100); D.n = D.posts.length; D.shown(); await D.wait(80); D.posts.unshift(D.n)")
    self.assertEqual(posts, [0, {"v": 0}])
    self.assertEqual(len(applied), 1)



class PartsTest(unittest.TestCase):
  """The parts of a study, each drawn when it is in (runs/parts.js)."""
  def setUp(self):
    need_node(self)

  def run_parts(self, what):
    """What was drawn: [part, data or its error], and what part() gave."""
    return run_js("runs/parts.js", """await (async () => {
      const {app} = await import(new URL('../app.js', URL_)), drawn = [], gave = {};
      const draw = k => (r, e) => { drawn.push([k, e ? 'error: ' + e.message : r]); };
      const later = () => { let go, no; const p = new Promise((a, b) => { go = a; no = b; }); return {p, go, no}; };
      app.runSel = 'a';
      WHAT
      return [drawn, gave]; })()""".replace("URL_", json.dumps((JS / "runs/parts.js").as_uri())).replace("WHAT", what))

  def test_each_when_it_is_in(self):
    self.assertEqual(self.run_parts("""const x = later(), y = later(), ps = [m.part('x', x.p, draw('x')), m.part('y', y.p, draw('y'))];
      y.go(1); await ps[1]; drawn.push('-'); x.go(2); gave.x = await ps[0];"""), [[["y", 1], "-", ["x", 2]], {"x": True}])

  def test_late(self):
    """One asked for before: drawn while the later is not in yet, dropped after it."""
    self.assertEqual(self.run_parts("""const a = later(), b = later(), c = later(), ps = [a, b, c].map(l => m.part('x', l.p, draw('x')));
      a.go(1); gave.a = await ps[0]; c.go(3); gave.c = await ps[2]; b.go(2); gave.b = await ps[1];"""),
                     [[["x", 1], ["x", 3]], {"a": True, "b": False, "c": True}])

  def test_moved(self):
    """Another study chosen meanwhile: not drawn, but for what is of no study (the list)."""
    self.assertEqual(self.run_parts("""const a = later(), b = later(), ps = [m.part('x', a.p, draw('x')), m.part('list', b.p, draw('list'), {any: true})];
      app.runSel = 'b'; a.go(1); b.go(2); gave.a = await ps[0]; gave.b = await ps[1];"""), [[["list", 2]], {"a": False, "b": True}])

  def test_error(self):
    self.assertEqual(self.run_parts("""const a = later(), b = later(), ps = [m.part('x', a.p, draw('x')), m.part('y', b.p, draw('y'))];
      a.no(new Error('boom')); gave.a = await ps[0]; app.runSel = 'b'; b.no(new Error('late')); gave.b = await ps[1];"""),
                     [[["x", "error: boom"]], {"a": True, "b": False}])

  def test_plans_kept(self):
    """The last four seen, none that did not read, none of a study no longer listed."""
    self.assertEqual(self.run_parts("""for (const k of ['a', 'b', 'c', 'a', 'd', 'e']) m.keepPlan(k, {name: k}, 1);
      gave.four = [...app.runKept.keys()]; m.keepPlan('a', {error: 'x'}, 2); m.keepPlansOf(['c', 'd']); gave.then = [...app.runKept.keys()];"""),
                     [[], {"four": ["c", "a", "d", "e"], "then": ["c", "d"]}])

  def test_head_now(self):
    """The study's entry of the list, then its head; its counts null while not known."""
    got = self.run_parts("""const L = [{name: 'a', title: 'A', counts: {new: 2}, done: false}];
      gave.none = m.headNow(null); gave.listed = m.headNow(L).counts; app.runHead = {name: 'a', title: 'A2', counts: null, dir: '/d'};
      gave.head = m.headNow(L); app.runHead.name = 'b'; gave.other = m.headNow(L).title;""")[1]
    self.assertEqual(got, {"none": {"name": "a", "title": "a", "counts": None, "done": None}, "listed": {"new": 2}, "other": "A",
                           "head": {"name": "a", "title": "A2", "counts": {"new": 2}, "done": False, "dir": "/d"}})

class PointTableTest(unittest.TestCase):
  """The points' table of What varies (form/points.js): what varies, then what is derived of it (the scaling's, the
  computed values); a point whose computed values differ by machine: a row each, with the machine."""
  STRONG = {"scaling": {"kind": "strong", "over": "nodes"}, "computed": [{"name": "half", "expr": "local_size / 2"}, {"name": "ranks", "expr": "nodes * r"}]}

  def setUp(self):
    need_node(self)

  def rows(self, runs, form):
    return run_js("form/points.js", f"m.pointTable({json.dumps(runs)}, {json.dumps(form)})")

  @staticmethod
  def one(target, nodes, computed, rep=1, problem=None, **more):
    return {"target": target, "unit": "demo", "slug": f"nodes={nodes}", "rep": rep, "problem": problem, "computed": computed,
            "values": {"nodes": nodes, "size": 64, "nodes_grid": str(nodes), "local_size": 64 // nodes, "global_size": 64}, **more}

  def test_columns(self):
    """{global_size} given, {local_size} and {nodes_grid} derived (weak: {global_size}, by its key size), the computed values in
    the form's order, each with its expression."""
    got = self.rows([self.one("a", 1, {"ranks": "2", "half": "32"})], self.STRONG)
    self.assertEqual([(c["key"], c["title"], c.get("derived", False)) for c in got["cols"]],
                     [("nodes", "nodes", False), ("size", "global_size", False), ("local_size", "local_size", True), ("nodes_grid", "nodes_grid", True),
                      ("half", "half", True), ("ranks", "ranks", True)])
    self.assertEqual([c["tip"] for c in got["cols"][2:]], ["derived: global size / nodes", "derived: {nodes} as a grid, part by part (a count alone: the count)",
                                                          "computed: half = local_size / 2", "computed: ranks = nodes * r"])
    self.assertEqual(got["rows"], [{"slug": "nodes=1", "problem": None, "where": None, "cells": ["1", "64", "64", "1", "32", "2"]}])
    weak = self.rows([self.one("a", 1, {})], {"scaling": {"kind": "weak", "over": "nodes"}})["cols"]
    self.assertEqual([(c["key"], c["title"], c.get("derived", False)) for c in weak],
                     [("nodes", "nodes", False), ("local_size", "local_size", False), ("size", "global_size", True), ("nodes_grid", "nodes_grid", True)])

  def test_by_machine_only_where_they_differ(self):
    """nodes=1 the same on both machines: a row; nodes=2 differs: a row each, with its machine; repeat 2 left out."""
    got = self.rows([self.one("a", 1, {"half": "32", "ranks": "2"}), self.one("b", 1, {"half": "32", "ranks": "2"}),
                     self.one("a", 2, {"half": "16", "ranks": "4"}), self.one("b", 2, {"half": "16", "ranks": "8"}),
                     self.one("a", 2, {"half": "0", "ranks": "0"}, rep=2)], self.STRONG)
    self.assertEqual([(r["slug"], r["where"], r["cells"][-1]) for r in got["rows"]],
                     [("nodes=1", None, "2"), ("nodes=2", [{"target": "a", "unit": None}], "4"), ("nodes=2", [{"target": "b", "unit": None}], "8")])
    self.assertTrue(got["where"])

  def test_not_known_here_and_problems(self):
    """A computed value not known here: why, in its cell; a point with a problem: its values, no computed ones."""
    got = self.rows([self.one("a", 1, {"half": "32", "ranks": {"why": "needs {r}: unknown placeholder {r}"}}),
                     self.one("a", 3, None, problem="64 / 3 does not divide")], self.STRONG)
    self.assertEqual([(r["cells"], r["problem"]) for r in got["rows"]],
                     [(["1", "64", "64", "1", "32", {"why": "needs {r}: unknown placeholder {r}"}], None),
                      (["3", "64", "21", "3", "", ""], "64 / 3 does not divide")])
    self.assertFalse(got["where"])

  def test_values_in_one_run(self):
    """A run of several points (subs): a row of each, with its own computed values; a page of before (no computed): none."""
    runs = [{"target": "a", "slug": "m=3", "rep": 1, "problem": None, "values": {"m": 3}, "computed": {"k": {"why": "needs {n}"}, "j": "6"},
             "subs": [{"slug": "n=1_m=3", "values": {"n": 1, "m": 3}, "computed": {"k": "3", "j": "6"}},
                      {"slug": "n=2_m=3", "values": {"n": 2, "m": 3}, "computed": {"k": "6", "j": "6"}}]}]
    got = self.rows(runs, {"computed": [{"name": "k", "expr": "n * m"}, {"name": "j", "expr": "m * 2"}]})
    self.assertEqual(([c["key"] for c in got["cols"]], [r["cells"] for r in got["rows"]]), (["n", "m", "k", "j"], [["1", "3", "3", "6"], ["2", "3", "6", "6"]]))
    old = self.rows([{"target": "a", "slug": "n=1", "rep": 1, "problem": None, "values": {"n": 1}}], {"computed": [{"name": "k", "expr": "n"}]})
    self.assertEqual(([c["key"] for c in old["cols"]], old["rows"][0]["cells"]), (["n"], ["1"]))


class PointsSortFilterTest(unittest.TestCase):
  """The points' table sorted by a head and filtered (form/points.js sortPoints, filterPoints): numbers as numbers, grids
  part by part (by their product where the number of parts differs), texts with their numbers; empty last; the order
  they came where the same. Words anywhere in a row; NAME=, !=, <, >, <=, >= on a column by its name or title."""
  COLS = [{"key": "n", "title": "n"}, {"key": "size", "title": "global_size"}, {"key": "S", "title": "S"}, {"key": "c", "title": "c"}]
  ROWS = [{"slug": f"s{i}", "cells": c, "where": None, "problem": p} for i, (c, p) in enumerate([
    (["2", "2x2x1", "cg", ""], None), (["10", "4x1x1", "gmres", "x"], None), (["1", "2x2", "cg", {"why": "needs {repeat}"}], None),
    (["", "1x1x1x1", "bicg", ""], "64 / 3 does not divide"), (["3", "2x1x1", "CG", ""], None), (["2", "8", "r10", ""], None)])]

  def setUp(self):
    need_node(self)

  def sort(self, col, way=1, rows=None):
    return run_js("form/points.js", f"m.sortPoints({json.dumps(rows or self.ROWS)}, {json.dumps(col)}, {way}).map(r => r.slug)")

  def filter(self, q):
    return run_js("form/points.js", f"(x => [x.rows.map(r => r.slug), x.unknown])(m.filterPoints({json.dumps(self.ROWS)}, {json.dumps(q)}, {json.dumps(self.COLS)}))")

  def test_numbers_and_empty(self):
    """10 after 3 (not as text); empty last, down too; s0 and s5 (both 2) as they came, either way."""
    self.assertEqual(self.sort(0), ["s2", "s0", "s5", "s4", "s1", "s3"])
    self.assertEqual(self.sort(0, -1), ["s1", "s4", "s0", "s5", "s2", "s3"])
    self.assertEqual(self.sort(None), [f"s{i}" for i in range(6)])

  def test_grids(self):
    """Part by part where they have as many (2x1x1 < 2x2x1 < 4x1x1), else by the product (1x1x1x1 first, 8 last; 2x2 before
    2x2x1: as large, fewer parts)."""
    self.assertEqual(self.sort(1), ["s3", "s4", "s2", "s0", "s1", "s5"])

  def test_texts(self):
    """In any case, with their numbers (r10); a value not known here (why) as empty."""
    self.assertEqual(self.sort(2), ["s3", "s0", "s2", "s4", "s1", "s5"])
    self.assertEqual(self.sort(3), ["s1", "s0", "s2", "s3", "s4", "s5"])

  def test_by_machine(self):
    rows = [{"slug": "a", "cells": [], "where": [{"target": "zeta", "unit": None}], "problem": None},
            {"slug": "b", "cells": [], "where": None, "problem": None}, {"slug": "c", "cells": [], "where": [{"target": "alpha", "unit": None}], "problem": None}]
    self.assertEqual(self.sort("where", 1, rows), ["c", "a", "b"])

  def test_words(self):
    """Each word somewhere in the row, in any case: a value, part of one, the problem."""
    self.assertEqual(self.filter("cg"), [["s0", "s2", "s3", "s4"], []])
    self.assertEqual(self.filter("CG 2x2"), [["s0", "s2"], []])
    self.assertEqual(self.filter("divide"), [["s3"], []])
    self.assertEqual(self.filter("  "), [[f"s{i}" for i in range(6)], []])

  def test_by_name(self):
    """= (==) one of a list, != none of it; a range by two; a column by its title too ({size}: {global_size}); a name no
    column has: nothing, and said."""
    self.assertEqual(self.filter("n>=2 n<=3"), [["s0", "s4", "s5"], []])
    self.assertEqual(self.filter("n<3"), [["s0", "s2", "s5"], []])
    self.assertEqual(self.filter("S=cg,gmres"), [["s0", "s1", "s2", "s4"], []])
    self.assertEqual(self.filter("S==gmres"), [["s1"], []])
    self.assertEqual(self.filter("S!=cg,CG"), [["s1", "s3", "s5"], []])
    self.assertEqual(self.filter("global_size=2x2x1"), [["s0"], []])
    self.assertEqual(self.filter("{size}>=4"), [["s0", "s1", "s2", "s5"], []])  # (a grid against a number: by its product)
    self.assertEqual(self.filter("{size}>4 size<=2x2x2"), [["s5"], []])
    self.assertEqual(self.filter("n="), [["s3"], []])
    self.assertEqual(self.filter("nodes=1 cg"), [[], ["nodes"]])


if __name__ == "__main__":
  unittest.main()


class BuildTabTest(unittest.TestCase):
  """The tab Build's own reading of the form (form/phnames.js buildNames, buildFactors; form/points.js overviewText):
  which values are compiled in, which go together, the line over the changes."""
  def setUp(self):
    need_node(self)

  def names(self, form, code="null"):
    return run_js("form/phnames.js", f"m.buildNames({json.dumps(form)}, {code})")

  def test_build_names(self):
    """As the server's build_names: the fields of each code, a computed value with what it is made of, the patches' lines
    (those values only); a script's values and its arguments; a run time value nowhere."""
    form = {"code": "k", "codes": ["k"], "axes": [{"name": "size"}, {"name": "B"}, {"name": "S"}], "computed": [{"name": "half", "expr": "size // 2"}],
            "build": {"k": {"ref": "release/{B}", "markers": [{"file": "a.h.in", "marker": "@H@", "text": "{half}"}],
                            "scripts": [{"src": "repo", "file": "t.py", "args": "--n {size[0]}", "values": ["S"]}, {"src": "here", "text": "echo {x}", "values": []}],
                            "cmake_args": ["-DN={size}"], "make_args": []}},
            "patches": [{"file": "a.c", "diff": "+int n = {S};\n+int m = {half};\n-old {B}\n"}, {"file": "b.c", "diff": "+x {B} {S}\n", "values": ["S"]}],
            "script": "{solver}"}
    self.assertEqual(self.names(form), {"B": ["the branch"], "half": ["marker @H@ in a.h.in", "patch of a.c"], "size": ["marker @H@ in a.h.in", "script t.py", "CMake arguments"],
                                        "S": ["script t.py", "patch of a.c", "patch of b.c"]})
    self.assertEqual(self.names({**form, "build": {}, "patches": []}), {})  # (only in the job script: none)

  def test_build_names_of_several_codes(self):
    form = {"code": "a", "codes": ["a", "b"], "build": {"a": {"cmake_args": ["-DN={n}"]}, "b": {"make_args": ["M={m}"]}, "gone": {"ref": "{g}"}},
            "patches": [{"file": "x.c", "diff": "+{p}\n", "code": "b"}]}
    self.assertEqual(self.names(form), {"n": ["CMake arguments (a)"], "m": ["make arguments (b)"], "p": ["patch of x.c"]})
    self.assertEqual(self.names(form, "'b'"), {"m": ["make arguments (b)"], "p": ["patch of x.c"]})

  def test_factors(self):
    """Paired values one factor; the scaling's count and grid, {global_size} and {size}, too; a computed value none."""
    form = {"scaling": {"kind": "strong", "over": "nodes"}, "axes": [{"name": "A", "zip": "A"}, {"name": "B", "zip": "A"}, {"name": "C", "zip": ""}], "computed": [{"name": "h"}]}
    self.assertEqual(run_js("form/phnames.js", f"m.buildFactors({json.dumps(form)}, ['C', 'A', 'h', 'nodes', 'B', 'nodes_grid', 'size', 'global_size', 'local_size'])"),
                     [["C"], ["A", "B"], ["nodes", "nodes_grid"], ["size", "global_size"], ["local_size"]])

  def text(self, points, factors, builds, changed=False):
    return run_js("form/points.js", f"m.overviewText({json.dumps(points)}, {json.dumps(factors)}, {json.dumps(builds)}, {json.dumps(changed)})")

  def test_overview(self):
    pts = [{"size": s, "B": b, "C": c, "n": 1} for s in (8, 16) for b, c in (("x", 1), ("y", 2)) for _ in range(2)]
    bs = lambda *ts: [{"target": t} for t in ts]  # noqa: E731
    self.assertEqual(self.text(pts, [], None), "No changes: every run uses the variant's build as it is.")
    self.assertEqual(self.text(pts, [], bs("d", "e"), True), "No value in them → 1 build per machine, 2 machines")
    self.assertEqual(self.text(pts, [["size"], ["B", "C"]], bs(*["d"] * 4, *["e"] * 4)), "size (2) × B, C (2) → 4 builds per machine, 2 machines")
    self.assertEqual(self.text(pts, [["size"]], bs("d", "d", "e")), "size (2) → 3 builds on 2 machines")  # (machines that need not the same)
    self.assertEqual(self.text(pts, [["size"]], bs("d", "d")), "size (2) → 2 builds on 1 machine")
    self.assertEqual(self.text(None, [["size"]], None), "size (…) → … builds")  # (the preview and the builds not in yet)
    self.assertEqual(self.text(pts, [["size"]], []), "size (2) → no builds")



class PairedTest(unittest.TestCase):
  """Values that vary together (lib/paired.js): one fixed fixes the others as far as it decides them; all frees those that
  alone would still decide it; x and the series are never fixed by it."""

  def setUp(self):
    need_node(self)

  def fix(self, zip_, cases, builds=False):
    d = json.dumps(zip_)
    return run_js("lib/paired.js", f"(g => {json.dumps(cases)}.map(([f, n, v, skip]) => m.fixPaired(f, g, n, v ?? undefined, skip || [])))(m.pairedOf({d}, {json.dumps(builds)}))")

  def test_a_pair(self):
    z = {"zip": {"z": {"kind": ["strong", "weak"], "w": [0, 1]}}}
    self.assertEqual(self.fix(z, [[{}, "kind", "weak"], [{"kind": "strong", "w": 0, "P": 1}, "w", "1"], [{"kind": "strong", "w": 0}, "kind", None],
                                  [{}, "kind", "weak", ["w"]], [{"w": 0}, "kind", "old"]]),
                     [{"kind": "weak", "w": 1}, {"w": "1", "P": 1, "kind": "weak"}, {}, {"kind": "weak"}, {"w": 0, "kind": "old"}])
    self.assertEqual(run_js("lib/paired.js", f"(g => [m.pairImplied({{kind: 'weak'}}, g, 'w'), m.pairImplied({{}}, g, 'w')])(m.pairedOf({json.dumps(z)}))"),
                     [{"v": 1, "by": ["kind"]}, None])

  def test_three_names_a_value_twice(self):
    z = {"zip": {"z": {"a": [1, 1, 2], "b": ["x", "y", "y"], "c": [5, 6, 7]}}}
    self.assertEqual(self.fix(z, [[{}, "a", 1], [{"a": 1}, "b", "y"], [{"a": 2, "b": "y", "c": 7}, "a", 1], [{"a": 1, "b": "y", "c": 6}, "b", None]]),
                     [{"a": 1}, {"a": 1, "b": "y", "c": 6}, {"a": 1, "b": "y", "c": 6}, {"a": 1}])

  def test_code_and_variant(self):
    """In a plot: code with its variants, if both vary; of one [zip] name: no pair."""
    d = {"axes": {"code": ["q", "k"], "variant": ["m", "n"]}, "variants_of": {"q": ["m"], "k": ["m", "n"]}}
    self.assertEqual(self.fix(d, [[{"code": "k", "variant": "n"}, "code", "q"], [{}, "variant", "m"]], True), [{"code": "q", "variant": "m"}, {"variant": "m"}])
    self.assertEqual(run_js("lib/paired.js", f"[m.pairedOf({json.dumps(d)}).length, m.pairedOf({{zip: {{'': {{a: [1, 2]}}}}}}).length, m.pairedOf(null).length]"), [0, 0, 0])
