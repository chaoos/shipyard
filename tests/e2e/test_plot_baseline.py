"""A scaling plot's baseline: the x whose time is t₀ of the speedup, the efficiency and the ideal line; the plot from this x
on. Chosen, saved, gone with another x; a line without a point there; a plot series; the downloads; x not numbers."""

import csv
import io
import tomllib
import unittest

from tests.e2e.base import PageTest, expect, page_modules

DAY = 1765800000
STUDY = '''name = "bl"
code = "demo"
targets = ["local%default"]
script = "job.sh"

[axes]
m = ["a", "b"]

[zip]
n = [1, 2, 4, 8]
V = [1, 2, 2, 2]

[[extract]]
name = "t"
regex = "t ([\\\\d.]+)"

[[plot]]
name = "weak"
template = "weak"
x = "n"
y = ["t"]
series = "m"
as = "efficiency"
scaling = "weak"
ideal = true

[[plot]]
name = "strong"
template = "strong"
x = "n"
y = ["t"]
series = "m"
scaling = "strong"
ideal = true
title = "V = {V}"

[[plot]]
name = "free"
x = "n"
y = ["t"]
series = "m"
'''
# the time at n of m: a slow first point (its efficiency above 1), b none at 2
T = {("a", 1): 30, ("a", 2): 20, ("a", 4): 25, ("a", 8): 40, ("b", 1): 10, ("b", 4): 20, ("b", 8): 50}


class PlotBaselineTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    sb.add_study("bl", STUDY)
    y = sb.yard()
    try:
      s = y.study("bl")
      for i, r in enumerate(y.runs_of(s)[0]):
        v = r["point"]["values"]
        t = T.get((v["m"], v["n"]))
        d = y.local_run_dir(s, y.one("SELECT * FROM runs WHERE id=?", (sb.add_run(y, "bl", r["point"]["slug"], queued=DAY + i),)))
        d.mkdir(parents=True)
        (d / "stdout").write_text(f"t {t}\n" if t else "none\n")
      y.write_results(s, again=True)
    finally:
      y.db.close()

  def plots(self, setup=None):
    pg = self.open("#/runs/bl/plot", wait="#pl .plotcard svg [data-pt]")
    page_modules(pg)
    return pg

  def lines(self, pg, i=0):
    """What plot i draws: {line: [[x, y rounded], …]}, and its ideal lines."""
    return pg.evaluate("""i => { const P = shipyard.plotAll(shipyard.app.runPlot.plots[i]), r = v => Math.round(v * 1000) / 1000, of = f => Object.fromEntries(P.list.flatMap((q, k) => q.d.lines.map(l => [(P.panels ? k + ' ' : '') + l.label, f(l)])));
      return [of(l => l.pts.map(q => [q.x, r(q.y)])), of(l => l.ideal.map(q => [q[0], r(q[1])]))]; }""", i)

  def base(self, pg, i=0):
    return pg.locator(f'#pl [data-plot="{i}"] [data-pk="baseline"]')

  def test_efficiency(self):
    """Weak: divided by the time at the baseline, from there on; strong with x₀ too; none: each line's smallest x, as before."""
    pg = self.plots()
    card = pg.locator('#pl [data-plot="0"]')
    self.assertEqual(self.base(pg).locator("option").all_text_contents(), ["smallest n", "n = 1", "n = 2", "n = 4", "n = 8"])
    expect(self.base(pg)).to_have_value("")
    self.assertEqual(self.lines(pg)[0], {"m=a": [[1, 1], [2, 1.5], [4, 1.2], [8, .75]], "m=b": [[1, 1], [4, .5], [8, .2]]})
    self.base(pg).select_option("4")
    expect(card.locator("[data-pt]")).to_have_count(4)
    pts, ideal = self.lines(pg)
    self.assertEqual(pts, {"m=a": [[4, 1], [8, .625]], "m=b": [[4, 1], [8, .4]]})
    self.assertEqual(ideal, {"m=a": [[4, 1], [8, 1]], "m=b": [[4, 1], [8, 1]]})
    self.assertEqual(self.base(pg).locator("option").count(), 5)  # (the smaller ones still offered)
    expect(card.locator(".banner.warn")).to_have_count(0)
    card.locator('[data-pk="scaling"]').select_option("strong")
    self.assertEqual(self.lines(pg)[0], {"m=a": [[4, 1], [8, .313]], "m=b": [[4, 1], [8, .2]]})
    card.locator('[data-pk="as"]').select_option("speedup")
    pts, ideal = self.lines(pg)
    self.assertEqual((pts["m=a"], ideal["m=a"]), ([[4, 1], [8, .625]], [[4, 1], [8, 2]]))
    self.base(pg).select_option("")
    self.assertEqual(self.lines(pg)[0]["m=a"], [[1, 1], [2, 1.5], [4, 1.2], [8, .75]])
    self.assertFalse(pg.evaluate("() => 'baseline' in shipyard.app.runPlot.plots[0]"))
    self.assertEqual(pg.errors, [])

  def test_the_error_bars(self):
    """The baseline's own point has none (it is 1 by definition), those after it both errors."""
    pg = self.plots()
    got = pg.evaluate("""() => { const p = shipyard.app.runPlot.plots[0]; p.baseline = 2; p.error = 'minmax'; p.series = undefined; p.fixed = {m: 'a'};
      for (const r of [...shipyard.app.runPlot.out.runs]) if (r.values.m === 'a') shipyard.app.runPlot.out.runs.push({...r, id: 1000 + r.id, metrics: {...r.metrics, t: r.metrics.t * 1.2}});
      return shipyard.plotAll(p).d.lines[0].pts.map(q => [q.x, q.n, q.lo < q.y && q.y < q.hi]); }""")
    self.assertEqual(got, [[2, 2, False], [4, 2, True], [8, 2, True]])

  def test_a_line_without_it(self):
    """b has no point at 2: not in the efficiency, said; its times are drawn, without an ideal line, said."""
    pg = self.plots()
    self.base(pg).select_option("2")
    card = pg.locator('#pl [data-plot="0"]')
    expect(card.locator(".banner.warn")).to_have_text("m=b: no point at the baseline, n = 2, so not drawn")
    self.assertEqual(self.lines(pg)[0], {"m=a": [[2, 1], [4, .8], [8, .5]]})
    card = pg.locator('#pl [data-plot="1"]')
    card.locator(".subtog").click()
    self.base(pg, 1).select_option("2")
    expect(card.locator(".banner.warn")).to_have_text("m=b: no point at the baseline, n = 2, so no ideal line")
    pts, ideal = self.lines(pg, 1)
    self.assertEqual(pts, {"m=a": [[2, 20], [4, 25], [8, 40]], "m=b": [[4, 20], [8, 50]]})
    self.assertEqual(ideal, {"m=a": [[2, 20], [4, 10], [8, 5]], "m=b": []})
    expect(card.locator(".plotfig > svg")).to_contain_text("V = 2")  # (the texts: of the runs it shows; n = 1 has V = 1)
    card.locator('[data-pk="ideal"]').uncheck()
    expect(card.locator(".banner.warn")).to_have_count(0)  # (nothing starts from it)
    expect(self.base(pg, 1)).to_have_value("2")  # (still from 2 on: still to be changed)
    self.base(pg, 1).select_option("")
    expect(card.locator(".plotfig > svg")).to_contain_text("V = {V}")
    card.locator('[data-pk="title"]').focus()
    pg.evaluate("() => shipyard.rerenderPlot()")
    expect(self.base(pg, 1)).to_have_count(1)  # (strong scaling: offered also without its ideal line)
    self.assertEqual(pg.errors, [])

  def test_no_line_has_it(self):
    pg = self.plots()
    pg.evaluate("() => { const p = shipyard.app.runPlot.plots[0]; p.fixed = {m: 'b'}; delete p.series; p.baseline = 2; shipyard.rerenderPlot(); }")
    fig = pg.locator('#pl [data-plot="0"] .plotfig')
    expect(fig).to_contain_text("No line has a point at the baseline (n = 2): choose another.")
    expect(fig.locator(".banner.warn")).to_have_count(0)  # (said once)
    expect(self.base(pg).locator("option:checked")).to_have_text("2 (not in the runs)")
    pg.evaluate("() => { const p = shipyard.app.runPlot.plots[0]; p.baseline = 16; p.as = 'value'; p.ideal = false; shipyard.rerenderPlot(); }")
    expect(fig).to_contain_text("No points from the baseline on (n = 16): choose another.")
    self.assertEqual(self.base(pg).locator("option").all_text_contents(), ["smallest n", "n = 1", "n = 4", "n = 8", "16 (not in the runs)"])
    self.base(pg).select_option("4")
    expect(fig.locator("[data-pt]")).to_have_count(2)
    self.assertEqual(pg.errors, [])

  def test_saved(self):
    """Written as a number, read again, said in the closed card; another x: gone; a plot of no scaling: not offered."""
    pg = self.plots()
    toml = lambda: tomllib.loads((self.sb.studies / "bl" / "study.toml").read_text())["plot"][0]  # noqa: E731
    save = lambda: (pg.locator("#pl [data-plsave]").click(), expect(pg.locator("#pl")).to_contain_text("as saved"))  # noqa: E731
    self.base(pg).select_option("2")
    save()
    self.assertEqual(toml()["baseline"], 2)
    pg = self.plots()
    expect(self.base(pg)).to_have_value("2")
    expect(pg.locator("#pl [data-plsave]")).to_be_disabled()
    card = pg.locator('#pl [data-plot="0"]')
    card.locator(".subtog").click()
    expect(card.locator(".plsum")).to_have_text("t (parallel efficiency) over n from 2, a line per m")
    card.locator(".subtog").click()
    card.locator('[data-pk="x"]').select_option("V")
    expect(self.base(pg)).to_have_value("")
    card.locator('[data-pk="x"]').select_option("n")
    save()
    self.assertNotIn("baseline", toml())
    pg.locator('#pl [data-plot="2"] .subtog').click()
    expect(pg.locator('#pl [data-plot="2"] [data-pk="ideal"]')).to_have_count(1)
    as_, ideal = (pg.locator(f'#pl [data-plot="2"] [data-pk="{k}"]') for k in ("as", "ideal"))
    for v, n in (("speedup", 1), ("value", 0), ("efficiency", 1), ("per_x", 0)):
      as_.select_option(v)
      expect(self.base(pg, 2)).to_have_count(n)
    ideal.check()
    expect(self.base(pg, 2)).to_have_count(1)
    self.assertEqual(pg.errors, [])

  def test_kept_under_the_keys(self):
    """By keyboard to "smallest" in a plot that is of no scaling any more: the field stays while it is in it, so one can go back."""
    pg = self.plots()
    pg.locator('#pl [data-plot="2"] .subtog').click()
    pg.evaluate("() => { shipyard.app.runPlot.plots[2].baseline = 1; shipyard.rerenderPlot(); }")
    self.base(pg, 2).focus()
    pg.keyboard.press("ArrowUp")
    pg.wait_for_function("() => !('baseline' in shipyard.app.runPlot.plots[2])")
    expect(self.base(pg, 2)).to_be_focused()
    pg.keyboard.press("ArrowDown")
    pg.wait_for_function("() => shipyard.app.runPlot.plots[2].baseline === 1")
    self.assertEqual(pg.errors, [])

  def test_per_x(self):
    """The value per x is divided by nothing: every line drawn from the baseline on; its ideal line from there."""
    pg = self.plots()
    pg.evaluate("() => Object.assign(shipyard.app.runPlot.plots[2], {as: 'per_x', baseline: 2})")
    self.assertEqual(self.lines(pg, 2), [{"m=a": [[2, 10], [4, 6.25], [8, 5]], "m=b": [[4, 5], [8, 6.25]]}, {"m=a": [], "m=b": []}])
    warn = "() => shipyard.plotAll(shipyard.app.runPlot.plots[2]).warn"
    self.assertEqual(pg.evaluate(warn), [])
    pg.evaluate("() => { shipyard.app.runPlot.plots[2].ideal = true; }")
    self.assertEqual(self.lines(pg, 2)[1], {"m=a": [[2, 10], [4, 10], [8, 10]], "m=b": []})
    self.assertEqual(pg.evaluate(warn), ["m=b: no point at the baseline, <code>n</code> = 2, so no ideal line"])

  def test_the_x_offered(self):
    """Those of points of the lines, above 0, each as it is (not rounded as on an axis)."""
    pg = self.plots()
    pg.evaluate("""() => { const rs = shipyard.app.runPlot.out.runs, a = rs.find(r => r.values.m === 'a' && r.values.n === 1), add = (id, values) => rs.push({...a, id, values});
      add(9001, {...a.values, n: 0}); add(9002, {n: 16, V: 2}); add(9003, {...a.values, n: 16384}); add(9004, {...a.values, n: 131072}); shipyard.rerenderPlot(); }""")
    self.assertEqual(self.base(pg).locator("option").all_text_contents(), ["smallest n", "n = 1", "n = 2", "n = 4", "n = 8", "n = 16384", "n = 131072"])
    self.base(pg).select_option("16384")
    expect(pg.locator('#pl [data-plot="0"] .banner.warn')).to_have_text("m=b: no point at the baseline, n = 16384, so not drawn")
    self.assertEqual(pg.errors, [])

  def test_many_without_it(self):
    """More than eight lines without a point there: the first ones named, how many more; names as texts."""
    pg = self.plots()
    said = pg.evaluate("n => shipyard.plotNoBase({x: 'n', baseline: 2, as: 'speedup'}, [{d: {noBase: ['<b>', ...Array(n - 1).keys()].map(String)}}])", 10)
    self.assertEqual(said, ["&lt;b&gt;, 0, 1, 2, 3, 4, 5, 6 and 2 more: no point at the baseline, <code>n</code> = 2, so not drawn"])
    self.assertEqual(pg.evaluate("() => shipyard.plotNoBase({x: 'n', baseline: 2}, [{d: {noBase: []}}])"), [])

  def test_a_line_before_it_only(self):
    """b's points all below the baseline, its runs from there on without a number: named as well, not "needs x as positive numbers"."""
    pg = self.plots()
    for gone in ("r.metrics = {}", "r.values = {...r.values, n: .5}"):  # (runs without a number; no runs)
      with self.subTest(gone):
        pg.evaluate(f"""() => {{ for (const r of shipyard.app.runPlot.out.runs) if (r.values.m === 'b' && r.values.n > 1) {{ {gone}; }} }}""")
        pg.evaluate("() => { shipyard.app.runPlot.plots[0].baseline = 4; shipyard.rerenderPlot(); }")
        expect(pg.locator('#pl [data-plot="0"] .banner.warn')).to_have_text("m=b: no point at the baseline, n = 4, so not drawn")
        self.assertEqual(self.lines(pg)[0], {"m=a": [[4, 1], [8, .625]]})
    self.assertEqual(pg.errors, [])

  def test_the_colours_stay(self):
    """a without a point at the baseline, not drawn: b has the colour and marker it has in the plot of the times, a function
    drawn too its own; in the figure, the form and the script."""
    pg = self.plots()
    got = pg.evaluate("""() => { const ps = shipyard.app.runPlot.plots, rs = shipyard.app.runPlot.out.runs;
      for (const r of rs) if (r.values.n === 4 && r.values.m === 'a') r.metrics = {};
      for (const p of ps) { p.baseline = 4; p.functions = [{expr: '1'}]; }
      shipyard.app.runPlot.open = [true, true, true]; shipyard.rerenderPlot();
      return [0, 1].map(i => { const c = document.querySelector(`#pl [data-plot="${i}"]`); return [c.querySelector('[data-pcol="m=b"]').value, c.querySelector('[data-pmk="m=b"]').options[0].text, c.querySelector('[data-pfn] [type=color]').value,
        [...c.querySelectorAll('.plotfig g > path[stroke-width="2"]')].map(x => x.getAttribute('stroke')).at(-1), [...c.querySelectorAll('.plotfig g > path[stroke-width="1.8"]')].map(x => x.getAttribute('stroke'))[0]]; }); }""")
    self.assertEqual(self.lines(pg)[0], {"m=b": [[4, 1], [8, .4]]})
    self.assertEqual(got[0], got[1])
    self.assertEqual(len({got[0][0], got[0][2]}), 2)  # (the function: not the line's colour)
    self.assertEqual((got[0][0], got[0][2]), (got[0][3], got[0][4]))  # (the form: as in the figure)
    self.assertIn("square", got[0][1])
    self.assertEqual(pg.errors, [])

  def test_mixed_only_where_drawn(self):
    """A point of b mixes two machines, b is not drawn: nothing said of it."""
    pg = self.plots()
    warn = "i => shipyard.plotAll(shipyard.app.runPlot.plots[i]).warn.filter(w => /mixes/.test(w)).length"
    pg.evaluate("""() => { const rs = shipyard.app.runPlot.out.runs, b = rs.find(r => r.values.m === 'b' && r.values.n === 4);
      rs.push({...b, id: 9001, target: 'other'}); for (const p of shipyard.app.runPlot.plots) p.baseline = 2; }""")
    self.assertEqual([pg.evaluate(warn, 0), pg.evaluate(warn, 1)], [0, 1])

  def test_plot_series_with_an_empty_one(self):
    """The first plot without points at the baseline: the legend and the shared y-axis' numbers are at the first one drawn; the last
    one of a column: the shared x-axis' under the one above it. The script: those drawn only."""
    pg = self.plots()
    pg.evaluate("""() => { const rs = shipyard.app.runPlot.out.runs; for (const r of [...rs]) rs.push({...r, id: 500 + r.id, target: 'other', metrics: r.metrics.t ? {t: 2 * r.metrics.t} : {}});
      Object.assign(shipyard.app.runPlot.plots[0], {series: 'machine', panels: 'm', share_x: true, share_y: true, baseline: 2, x_also: ['V']}); shipyard.rerenderPlot(); }""")
    texts = """() => [...document.querySelectorAll('#pl [data-plot="0"] .plotfig > svg > svg')].map(s => { const t = [...s.querySelectorAll('text')].map(x => x.textContent);
      return ['ideal', 'parallel efficiency', 'n', 'V', 'no points'].filter(x => t.includes(x)); })"""
    everything = ["ideal", "parallel efficiency", "n", "V"]
    self.assertEqual(pg.evaluate(texts), [everything, ["no points"]])
    swap = "() => { const q = shipyard.app.runPlot.out.runs; for (const r of q) r.values = {...r.values, m: r.values.m === 'a' ? 'b' : 'a'}; shipyard.rerenderPlot(); }"
    pg.evaluate(swap)  # (now a, the first one, has none)
    self.assertEqual(pg.evaluate(texts), [["no points"], everything])
    pg.evaluate("() => { shipyard.app.runPlot.plots[0].columns = 1; shipyard.rerenderPlot(); }")
    self.assertEqual(pg.evaluate(texts), [["no points"], everything])
    pg.evaluate(swap)
    self.assertEqual(pg.evaluate(texts), [everything, ["no points"]])
    self.assertEqual(pg.evaluate("() => document.querySelector('#pl [data-plot=\"0\"] .plotfig > svg').getAttribute('height')"), str(34 + 432 + 400))
    pg.evaluate("() => { URL.createObjectURL = b => { window.dlBlob = b; return '#'; }; HTMLAnchorElement.prototype.click = () => {}; }")
    pg.locator('#pl [data-plot="0"] [data-pldl="py"]').click()
    pg.wait_for_function("() => window.dlBlob")
    script = pg.evaluate("async () => await window.dlBlob.text()")
    compile(script, "plot.py", "exec")
    self.assertIn('PLOTS = [["a","m = a"]]', script)
    self.assertIn("plt.subplots(1, COLUMNS,", script)
    self.assertEqual(pg.errors, [])

  def test_the_runs_counted(self):
    """{nruns} in the title and the legend of a plot series: of the runs drawn, not of the plot without the baseline."""
    pg = self.plots()
    got = """() => { const p = shipyard.app.runPlot.plots[0], P = shipyard.plotAll(p); return [shipyard.plotTitle(p, P.d), P.lines.map(l => l.text)]; }"""
    pg.evaluate("""() => { Object.assign(shipyard.app.runPlot.plots[0], {series: 'machine', panels: 'm', title: '{nruns} runs', label: 'of {nruns}'}); }""")
    self.assertEqual(pg.evaluate(got), ["7 runs", ["of 7"]])
    pg.evaluate("() => { shipyard.app.runPlot.plots[0].baseline = 2; }")
    self.assertEqual(pg.evaluate(got), ["3 runs", ["of 3"]])

  def test_names_in_one_plot(self):
    """x numbers in one plot of a plot series, names in the other: names in the figure, the baseline used in none."""
    pg = self.plots()
    pg.evaluate("""() => { for (const r of shipyard.app.runPlot.out.runs) if (r.values.m === 'b') r.values = {...r.values, n: `${r.values.n}x1`};
      Object.assign(shipyard.app.runPlot.plots[1], {series: 'machine', panels: 'm', baseline: 2}); }""")
    self.assertEqual([len(v) for v in self.lines(pg, 1)[0].values()], [4, 3])
    self.assertEqual(pg.evaluate("() => shipyard.plotAll(shipyard.app.runPlot.plots[1]).warn"), ["the baseline needs x as numbers: not used"])

  def test_plot_series(self):
    """A plot per m: each from the baseline on, the one without it empty, its line named with its plot."""
    pg = self.plots()
    pg.evaluate("() => { const p = shipyard.app.runPlot.plots[0]; delete p.series; p.panels = 'm'; p.share_x = true; p.baseline = 2; shipyard.rerenderPlot(); }")
    card = pg.locator('#pl [data-plot="0"]')
    expect(card.locator(".banner.warn")).to_have_text("m = b: t: no point at the baseline, n = 2, so not drawn")
    self.assertEqual(self.lines(pg)[0], {"0 t": [[2, 1], [4, .8], [8, .5]]})
    expect(card.locator(".plotfig > svg > svg").nth(1)).to_contain_text("no points")
    self.assertEqual(pg.errors, [])

  def test_downloads(self):
    pg = self.plots()
    self.base(pg).select_option("4")
    pg.evaluate("() => { URL.createObjectURL = b => { window.dlBlob = b; return '#'; }; HTMLAnchorElement.prototype.click = () => {}; }")
    def got(kind):
      pg.evaluate("() => { window.dlBlob = null; }")
      pg.locator(f'#pl [data-plot="0"] [data-pldl="{kind}"]').click()
      pg.wait_for_function("() => window.dlBlob")
      return pg.evaluate("async () => await window.dlBlob.text()")
    rows = list(csv.DictReader(io.StringIO(got("csv"))))
    self.assertEqual([(r["series"], r["n"], r["value"], r["ideal"]) for r in rows], [("m=a", "4", "1", "1"), ("m=a", "8", "0.625", "1"), ("m=b", "4", "1", "1"), ("m=b", "8", "0.4", "1")])
    script = got("py")
    compile(script, "plot.py", "exec")
    self.assertNotIn("m=a,t,1,", script)
    self.assertEqual(pg.errors, [])

  def test_x_not_numbers(self):
    pg = self.plots()
    card = pg.locator('#pl [data-plot="1"]')
    card.locator(".subtog").click()
    pg.evaluate("() => { const p = shipyard.app.runPlot.plots[1]; p.x = 'm'; delete p.series; shipyard.rerenderPlot(); }")
    expect(self.base(pg, 1)).to_have_count(0)  # (names: nothing to start from)
    pg.evaluate("() => { shipyard.app.runPlot.plots[1].baseline = 2; shipyard.rerenderPlot(); }")
    expect(card.locator(".banner.warn")).to_contain_text("the baseline needs x as numbers: not used")
    self.base(pg, 1).select_option("")
    card.locator('[data-pk="title"]').focus()
    pg.evaluate("() => shipyard.rerenderPlot()")
    expect(self.base(pg, 1)).to_have_count(0)
    self.assertEqual(pg.errors, [])


if __name__ == "__main__":
  unittest.main()
