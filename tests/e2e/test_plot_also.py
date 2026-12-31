"""More labels under a plot's x-axis (x_also): another value of the same points, at each of them; the figure higher, the
plot as large; shared x of a plot series: under the bottom row only; in the downloads; ticked, named, saved; renamed."""

import csv
import io
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from tests.e2e.base import PageTest, expect, page_modules

DAY = 1765800000
STUDY = '''name = "xa"
code = "demo"
targets = ["local%default"]
script = "job.sh"

[axes]
L = [8, 16, 24, 32]
a = [1, 2]
n = [1]

[[extract]]
name = "t"
regex = "t (\\\\d+)"

[[extract]]
name = "size"
regex = "size (\\\\d+)"

[[plot]]
name = "one"
x = "size"
y = ["t"]
series = "a"
x_also = ["L"]

[[plot]]
name = "free"
x = "size"
y = ["t"]
series = "a"
'''
FIG = '#pl [data-plot="{}"] .plotfig > svg'


class PlotAlsoTest(PageTest):
  """xa: a run of each point, size = 10 L (a = 1) or 10 (L - 8) (a = 2): at size 160 L = 16 and 24."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("xa", STUDY)
    y = sb.yard()
    try:
      s = y.study("xa")
      for i, r in enumerate(y.runs_of(s)[0]):
        v = r["point"]["values"]
        d = y.local_run_dir(s, y.one("SELECT * FROM runs WHERE id=?", (sb.add_run(y, "xa", r["point"]["slug"], queued=DAY + i),)))
        d.mkdir(parents=True)
        (d / "stdout").write_text(f"t {i + 1}\nsize {10 * (v['L'] - 8 * (v['a'] - 1))}\n")
      y.write_results(s, again=True)
    finally:
      y.db.close()

  def rows(self, pg, i=0):
    """The texts under the x-axis's label: [[x, text]], and the names of the rows."""
    return pg.evaluate("""fig => { const s = document.querySelector(fig), ax = s.querySelector(':scope > text[font-size="12"]:not([transform])');  // (the x label)
      const below = [...s.querySelectorAll(':scope > text')].filter(t => +t.getAttribute('y') > +ax.getAttribute('y'));
      return [below.filter(t => t.getAttribute('font-size') === '11').map(t => [+t.getAttribute('x'), t.textContent]),
              below.filter(t => t.getAttribute('font-size') === '12').map(t => t.textContent)]; }""", FIG.format(i))

  def test_under_the_points(self):
    pg = self.open("#/runs/xa/plot", wait="#pl .plotcard svg [data-pt]")
    page_modules(pg)
    at, names = self.rows(pg)
    self.assertEqual(names, ["L"])
    self.assertEqual([t for _, t in at], ["8", "8–16", "16–24", "24–32", "32"])  # (two lines at one x: both)
    cx = sorted({float(c) for c in pg.evaluate(f"() => [...document.querySelectorAll('{FIG.format(0)} [data-pt]')].map(c => c.getAttribute('cx'))")})
    self.assertEqual([x for x, _ in at], cx)  # (at the points)
    self.assertEqual(pg.evaluate(f"() => document.querySelector('{FIG.format(0)}').getAttribute('height')"), "472")  # (a row: 32 higher)
    pg.locator(f"{FIG.format(0)} [data-pt]").first.hover()
    expect(pg.locator('#pl [data-plot="0"] .plottip')).to_contain_text("L = 8")
    axis = """i => { const l = [...document.querySelectorAll(`#pl [data-plot="${i}"] .plotfig > svg > line`)].find(l => l.getAttribute('x1') === '70' && l.getAttribute('x2') === '70');
      return +l.getAttribute('y2') - +l.getAttribute('y1'); }"""  # (the y-axis: the plot's height)
    pg.locator('#pl [data-plot="1"] .subtog').click()
    expect(pg.locator(FIG.format(1))).to_have_attribute("height", "440")
    self.assertEqual(pg.evaluate(axis, 0), pg.evaluate(axis, 1))  # (the plot as large)
    pg.evaluate("() => { const p = shipyard.app.runPlot.plots[1]; p.x_also = ['nope']; }")
    pg.locator('#pl [data-plot="1"] [data-pk="title"]').fill("x")
    expect(pg.locator('#pl [data-plot="1"] .banner.warn')).to_contain_text("no value of nope in these runs")
    self.assertEqual(self.rows(pg, 1)[0], [])  # (the row empty, its name stays)
    self.assertEqual(self.rows(pg, 1)[1], ["nope"])
    self.assertEqual(pg.errors, [])

  def test_more_runs_than_it_gets_said(self):
    """More runs than the server sends the tab Plot (EVERY): a warning above the plots, how many of how many."""
    def cut(route):
      r = route.fetch()
      out = r.json()
      if "total" in out:
        out["total"] = len(out["runs"]) + 20000
      route.fulfill(response=r, json=out)
    pg = self.open("#/runs/xa/plot", wait="#pl .plotcard svg [data-pt]", setup=lambda p: p.route("**/api/study/xa/process", cut))
    expect(pg.locator("#pl [data-plcut]")).to_have_text(re.compile(r"^Only the first 8 of 20,008 runs are plotted \(by machine, then data point\)"))
    pg.unroute("**/api/study/xa/process")
    pg.locator("#pl [data-plrefresh]").click()
    expect(pg.locator("#pl [data-plcut]")).to_have_count(0)
    self.assertEqual(pg.errors, [])

  def test_thinned(self):
    """31 values close together: no two texts overlap, the first and the last shown, a mark at each."""
    pg = self.open("#/runs/xa/plot", wait="#pl .plotcard svg [data-pt]")
    page_modules(pg)
    got = pg.evaluate("""() => {
      const pts = [...Array(31).keys()].map(i => ({x: 100 + i, y: i, lo: i, hi: i, n: 1, runs: [], also: {L: [1000 + i]}}));
      const p = {name: 'many', x: 'size', y: ['t'], x_also: ['L']}, lines = [{label: 't', text: 't', y: 't', pts, ideal: []}], d = {lines, all: lines, cat: false, cats: [], vars: {}};
      const div = document.createElement('div'); div.innerHTML = shipyard.plotFigSvg(p, {panels: false, d, list: [{d}], lines, all: lines, at: (l, j) => j, n: 1}, 'light', false); document.body.append(div);
      const ts = [...div.querySelectorAll('svg > text[font-size="11"]')].filter(t => /^10[0-3]\\d$/.test(t.textContent)).map(t => { const b = t.getBBox(); return [b.x, b.x + b.width, t.textContent]; });
      const marks = [...div.querySelectorAll('svg > line')].filter(l => +l.getAttribute('y2') - +l.getAttribute('y1') === 3).length;
      div.remove(); return {ts, marks}; }""")
    ts = got["ts"]
    self.assertEqual((ts[0][2], ts[-1][2], got["marks"]), ("1000", "1030", 31))
    self.assertLess(len(ts), 31)
    self.assertTrue(all(a[1] <= b[0] for a, b in zip(ts, ts[1:])), ts)
    self.assertEqual(pg.errors, [])

  def test_shared_x(self):
    """A plot series with shared x: the rows under the bottom row only, of all the plots of the column; not shared: each its own."""
    pg = self.open("#/runs/xa/plot", wait="#pl .plotcard svg [data-pt]")
    page_modules(pg)
    names = "() => [...document.querySelectorAll('#pl [data-plot=\"0\"] .plotfig > svg > svg')].map(s => [...s.querySelectorAll(':scope > text[font-size=\"12\"]')].filter(t => t.textContent === 'L').length)"
    pg.evaluate("() => { const p = shipyard.app.runPlot.plots[0]; p.panels = 'a'; delete p.series; p.columns = 1; p.share_x = true; shipyard.rerenderPlot(); }")
    expect(pg.locator('#pl [data-plot="0"] .plotfig > svg > svg')).to_have_count(2)
    self.assertEqual(pg.evaluate(names), [0, 1])
    texts = pg.evaluate("() => [...document.querySelectorAll('#pl [data-plot=\"0\"] .plotfig > svg > svg')[1].querySelectorAll(':scope > text[font-size=\"11\"]')].map(t => t.textContent)")
    self.assertIn("16–24", texts)  # (the points of both plots)
    self.assertEqual(pg.evaluate("() => document.querySelector('#pl [data-plot=\"0\"] .plotfig > svg').getAttribute('height')"), str(34 + 400 + 400 + 32))  # (the title, the plots, a row)
    pg.locator('#pl [data-plot="0"] [data-pk="share_x"]').uncheck()
    expect(pg.locator('#pl [data-plot="0"] .plotfig > svg')).to_have_attribute("height", str(34 + 2 * (400 + 32)))
    self.assertEqual(pg.evaluate(names), [1, 1])
    self.assertEqual(pg.errors, [])

  def test_downloads(self):
    """The data: a column at the end; the script compiles and has them; the PDF their texts."""
    pg = self.open("#/runs/xa/plot", wait="#pl .plotcard svg [data-pt]")
    card = pg.locator('#pl [data-plot="0"]')
    pg.evaluate("() => { URL.createObjectURL = b => { window.dlBlob = b; return '#'; }; HTMLAnchorElement.prototype.click = () => {}; }")
    got = lambda kind: (pg.evaluate("() => { window.dlBlob = null; }"), card.locator(f'[data-pldl="{kind}"]').click(), pg.wait_for_function("() => window.dlBlob"),  # noqa: E731
                        pg.evaluate("async () => Array.from(new Uint8Array(await window.dlBlob.arrayBuffer()))"))[3]
    rows = list(csv.DictReader(io.StringIO(bytes(got("csv")).decode())))
    self.assertEqual(list(rows[0])[-1], "L")
    self.assertEqual(sorted({(r["size"], r["L"]) for r in rows}), [("0", "8"), ("160", "16"), ("160", "24"), ("240", "24"), ("240", "32"), ("320", "32"), ("80", "16"), ("80", "8")])
    script = bytes(got("py")).decode()
    compile(script, "plot.py", "exec")
    self.assertIn('ALSO = [["L",[[0,"8"],[80,"8–16"],[160,"16–24"],[240,"24–32"],[320,"32"]]]]', script)
    self.assertIn("figsize=(7.6, 4.72)", script)
    pdf = bytes(got("pdf"))
    if shutil.which("pdftotext"):
      with tempfile.TemporaryDirectory() as d:
        (Path(d) / "a.pdf").write_bytes(pdf)
        text = subprocess.run(["pdftotext", str(Path(d) / "a.pdf"), "-"], capture_output=True, text=True, timeout=60).stdout
      for t in ("16–24", "24–32"):
        self.assertIn(t, text)
    self.assertEqual(pg.errors, [])

  def test_ticked_named_saved(self):
    """Ticked in its dropdown, a row's own name typed (the figure only), saved; x chosen that is in it: out of it."""
    pg = self.open("#/runs/xa/plot", wait="#pl .plotcard")
    card = pg.locator('#pl [data-plot="1"]')
    card.locator(".subtog").click()
    card.locator("#pl1-x_also summary").click()
    expect(card.locator('[data-pser="x_also"][value="size"]')).to_have_count(0)  # (not x)
    card.locator('[data-pser="x_also"][value="L"]').check()
    expect(card.locator("#pl1-x_also summary")).to_have_text("L")
    name = card.locator('[data-palso="L"]')
    expect(name).to_have_attribute("placeholder", "L")
    name.fill("lattice {a}")
    expect(card.locator(".plotfig > svg")).to_contain_text("lattice {a}")
    expect(name).to_be_focused()
    pg.locator("#pl [data-plsave]").click()
    expect(pg.locator("#pl")).to_contain_text("as saved")
    toml = lambda: tomllib.loads((self.sb.studies / "xa" / "study.toml").read_text())["plot"][1]  # noqa: E731
    self.assertEqual((toml()["x_also"], toml()["x_also_labels"]), (["L"], {"L": "lattice {a}"}))
    card.locator('[data-pk="x"]').select_option("L")
    expect(card.locator("#pl1-x_also summary")).to_have_text("none")
    expect(card.locator('[data-palso]')).to_have_count(0)
    pg.locator("#pl [data-plsave]").click()
    expect(pg.locator("#pl")).to_contain_text("as saved")
    self.assertEqual({k for k in ("x_also", "x_also_labels") if k in toml()}, set())
    self.assertEqual(pg.errors, [])

  def test_renamed_in_the_form(self):
    pg = self.open("#/runs/xa/plot", wait="#pl .plotcard")
    page_modules(pg)
    self.assertEqual(pg.evaluate("""() => { const f = {axes: [], script: '', plots: [{name: 'p', x: 'size', y: ['t'], x_also: ['L', 'a'], x_also_labels: {L: 'lattice {L}', a: 'with {L}'}}]};
      shipyard.renameValue(f, 'L', 'side'); return [f.plots[0].x_also, f.plots[0].x_also_labels]; }"""), [["side", "a"], {"side": "lattice {side}", "a": "with {side}"}])
    self.assertTrue(re.search("plot p", str(pg.evaluate("""() => shipyard.valuePlaces({axes: [], script: '', computed: [{name: 'c', expr: '1'}],
      plots: [{name: 'p', x: 'size', y: ['t'], x_also: ['L'], x_also_labels: {L: 'with {c}'}}]}).find(v => v.name === 'c').places.map(x => x.label)"""))))
    self.assertEqual(pg.errors, [])


if __name__ == "__main__":
  unittest.main()
