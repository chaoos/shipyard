"""The results' table as data (static/js/runs/restable.js), its cells and pages (lib/cells.js, lib/pages.js): in node."""

import csv
import io
import json
import unittest

from tests.jsrun import need_node, run_js

# (rows as results.js makes them, simpler: {target, n, kernel, time, rep}; state: only looked for)
SETUP = """
  const {resModel, resFilter, resSort, resValues, resTick, resHist, resSaid, resAsked, resCounts, limitOf} = m;
  const R = (target, n, kernel, time, rep = 1, state = '') => ({target, n, kernel, time, rep, state, size: '16x16'});
  const cols = [{key: '.target', title: 'target', fixed: true, val: r => r.target}, {key: 'n', title: 'nodes', val: r => r.n}, {key: 'size', title: 'size', val: r => r.size}, {key: 'kernel', title: 'kernel', val: r => r.kernel},
    {key: '.rep', title: 'rep', fixed: true, val: r => r.rep}, {key: 'time', title: 'time', measured: true, metric: true, val: r => r.time ?? ''}];
  const make = rows => resModel(rows, cols, r => r.state);
  const M = make([R('a%e', 1, 'M', 4), R('a%e', 2, 'M', 2), R('a%e', 16, 'MMdag', 0.5, 1, 'failed'), R('b%e', 1, 'M', 8), R('b%e', 2, 'Mdag', undefined), R('b%e', 16, 'Mdag', 1), R('b%e', 4, 'M', 3, 2)]);
  const ns = got => (got.rows || got).map(x => x.n), F = (f, q = '') => ns(resFilter(M, {q, f})), C = k => M.cols.find(c => c.key === k);
"""


def js(body):
  return run_js("runs/restable.js", f"(() => {{ {SETUP} {body} }})()")


class ResultsTableTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    need_node(cls)

  def test_columns(self):
    got = js("return {same: M.same.map(c => c.key), n: C('n'), time: C('time'), kernel: C('kernel'), one: make([R('a', 1, 'M', 1)]).same.length};")
    self.assertEqual(got["same"], ["size"])  # (one value in all; not where the target or a metric is)
    self.assertEqual(got["one"], 0)  # (of one row each column has one value)
    self.assertEqual([got["n"][k] for k in ("num", "list", "range", "min", "max", "missing")], [True, True, True, 1, 16, 0])
    self.assertEqual([got["time"][k] for k in ("num", "list", "range", "min", "max", "missing")], [True, False, True, 0.5, 8, 1])
    self.assertEqual([got["kernel"][k] for k in ("num", "list", "range")], [False, True, False])

  def test_filters(self):
    got = js("""return {none: F({}), ticked: F({kernel: {in: ['M']}}), untouched: F({kernel: {in: []}}), two: F({kernel: {in: ['M']}, n: {in: ['2', '4']}}), range: F({n: {min: '2', max: '4'}}), from: F({time: {min: '3'}}),
      nan: F({time: {min: 'x'}}), txt: F({'.target': {txt: 'B'}}), with: F({time: {miss: 'with'}}), without: F({time: {miss: 'without'}}), gone: F({other: {in: []}}),
      word: F({}, 'failed'), words: F({}, 'b%e mdag'), cond: F({}, 'nodes>=4 kernel=M,Mdag'), title: F({}, 'target=a%e n!=1'), both: F({n: {max: '2'}}, 'kernel=M'),
      unknown: resFilter(M, {q: 'nope=1', f: {}}).unknown, asked: resAsked(M, {n: {min: ' '}, kernel: {txt: ''}, time: {max: '2'}, '.target': {in: ['a%e']}}).map(([c]) => c.key)};""")
    self.assertEqual(got, {"none": [1, 2, 3, 4, 5, 6, 7], "ticked": [1, 2, 4, 7], "untouched": [], "two": [2, 7], "range": [2, 5, 7], "from": [1, 4, 7], "nan": [1, 2, 3, 4, 5, 6, 7],
                           "txt": [4, 5, 6, 7], "with": [1, 2, 3, 4, 6, 7], "without": [5], "gone": [1, 2, 3, 4, 5, 6, 7], "word": [3], "words": [5, 6], "cond": [6, 7], "title": [2, 3], "both": [1, 2, 4],
                           "unknown": ["nope"], "asked": [".target", "time"]})

  def test_sorted_its_numbers_kept(self):
    got = js("return [ns(resSort(M, M.rows, 'time', 1)), ns(resSort(M, M.rows, 'time', -1)), ns(resSort(M, resFilter(M, {f: {kernel: {in: ['M']}}}).rows, 'n', -1)), ns(resSort(M, M.rows, 'gone', 1))];")
    self.assertEqual(got, [[3, 6, 2, 7, 1, 4, 5], [4, 1, 7, 2, 6, 3, 5], [7, 2, 1, 4], [1, 2, 3, 4, 5, 6, 7]])  # (a missing value last either way)

  def test_values_to_tick(self):
    """With how many rows the other columns' filters and the words leave of each; its own do not count."""
    got = js("""const S = {q: '', f: {n: {in: ['2', '16']}, kernel: {in: ['M']}}}, k = C('kernel');
      const many = resModel([...Array(500).keys()].map(i => R('a', i, 'k' + i, 1)), cols);
      const v = resValues(many, {q: '', f: {}}, many.cols[3]), w = resValues(many, {q: '', f: {kernel: {txt: 'k49'}}}, many.cols[3]);
      return {k: resValues(M, S, k).vals, n: resValues(M, S, C('n')).vals, long: [v.vals.length, v.more, v.all.length], has: [w.vals.length, w.more, w.all[0]],
        off: resTick(k, undefined, ['M'], false), on: resTick(k, {in: ['M']}, ['Mdag', 'MMdag'], true) ?? 'all', none: resTick(k, {in: ['M']}, ['M'], false)};""")
    self.assertEqual(got["k"], [["M", 1, True], ["Mdag", 2, False], ["MMdag", 1, False]])
    self.assertEqual(got["n"], [["1", 2, False], ["2", 1, True], ["4", 1, False], ["16", 0, True]])  # (by their value)
    self.assertEqual((got["long"], got["has"]), ([200, 300, 500], [11, 0, "k49"]))
    self.assertEqual((got["off"], got["on"], got["none"]), (["MMdag", "Mdag"], "all", []))

  def test_how_they_spread(self):
    got = js("""const T = resModel([...Array(40).keys()].map(i => R('a', 1, 'M', 10 ** (i / 10))), cols), c = T.cols[5], h = f => resHist(T, {q: '', f: f ? {time: f} : {}}, c);
      return {all: h(), part: h({min: '10', max: '100'}), few: resHist(M, {q: '', f: {kernel: {in: ['M']}}}, C('time'))};""")
    self.assertTrue(got["all"]["log"])  # (over orders of magnitude)
    self.assertEqual((sum(n for n, _ in got["all"]["bars"]), all(x for _, x in got["all"]["bars"])), (40, True))
    on = [i for i, (_, x) in enumerate(got["part"]["bars"]) if x]
    self.assertTrue(0 < on[0] < on[-1] < 25, on)
    self.assertEqual(sum(n for n, _ in got["part"]["bars"]), 40)  # (its own range leaves none out)
    self.assertEqual(got["few"], {"bars": None, "missing": 0, "n": 4})

  def test_said(self):
    got = js("""const K = C('kernel'), T = C('time'), long = resModel([...'abcdefghij'].map((x, i) => R(x.repeat(12), i, 'M', 1)), cols).cols[0], ts = [...long.texts.keys()];
      return [resSaid(K, {in: ['M']}), resSaid(K, {in: []}), resSaid(T, {max: '0.1'}), resSaid(T, {min: '1', max: '2'}), resSaid(T, {miss: 'without'}), resSaid(K, {txt: 'dag'}),
        resSaid(long, {in: ts.slice(1)}), resSaid(long, {in: ts.slice(0, 5)}), resSaid(long, {in: ts.slice(0, 1)}), limitOf('10m'), limitOf(' '), limitOf('1x')];""")
    self.assertEqual(got, ["kernel: M", "kernel: none", "time ≤ 0.1", "time: 1 – 2", "time: without a value", "kernel has “dag”", "target: not aaaaaaaaaaaa", "target: 5 of 10", "target: aaaaaaaaaaaa", 600, None, None])

  def test_counts(self):
    got = js("const c = resCounts(resFilter(M, {q: 'b%e'}).rows, [C('time')], r => r.target + r.n, r => r.target); return [c.points, c.attempts, c.values, c.of.map(([x, n]) => [x.key, n])];")
    self.assertEqual(got, [4, 1, 3, [["time", 3]]])

  def test_csv_taken_apart(self):
    """The records as they are written (csv's quotes, a line break in a value), their fields as csv reads them."""
    rows = [["a", "b,c", "d"], ['say "x"', "two\nlines", ""], ["1", "2", "3"], ["", "", ""]]
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    recs, fields = run_js("runs/restable.js", f"(r => [r, r.map(m.csvFields)])(m.csvRecords({json.dumps(out.getvalue())}))")
    self.assertEqual("\n".join(recs) + "\n", out.getvalue())
    self.assertEqual(fields, rows)

  def test_pages(self):
    got = run_js("lib/pages.js", """(nums => [nums({page: 0, pages: 1}), nums({page: 10, pages: 20}), m.pageTo('prev', 3), m.pageTo('next', 3), m.pageTo('7', 3)])(
      o => [...m.pagesHtml({size: 50, sizes: [50, 0], at: 'x', what: 'rows', ...o}).matchAll(/data-xpage="(\\w+)"/g)].map(x => x[1]))""")
    self.assertEqual(got, [[], ["prev", "0", "8", "9", "10", "11", "12", "19", "next"], 2, 4, 7])


if __name__ == "__main__":
  unittest.main()
