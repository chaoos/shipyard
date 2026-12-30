"""A plot's lines each with a box, ticked at first: one not ticked is not in the plot, as if it were not there, the others with
their colours and markers. Saved, all again, none of them; a plot series; a baseline; the texts; the downloads; a phone."""

import csv
import io
import re
import tomllib
import unittest

from tests.e2e import test_phone as phone
from tests.e2e.base import PageTest, expect, page_modules

DAY = 1765800000
STUDY = '''name = "ln"
code = "demo"
targets = ["local%default"]
script = "job.sh"

[axes]
m = ["a", "b", "c"]
n = [1, 2, 4]

[[extract]]
name = "t"
regex = "t ([\\\\d.]+)"

[[plot]]
name = "times"
x = "n"
y = ["t"]
series = "m"

[[plot]]
name = "one"
x = "n"
y = ["t"]
fixed = {m = "a"}
'''
# the time at n of m: c much slower, without a point at 1
T = {("a", 1): 10, ("a", 2): 6, ("a", 4): 4, ("b", 1): 20, ("b", 2): 12, ("b", 4): 8, ("c", 2): 900, ("c", 4): 700}


def runs(sb):
  sb.add_study("ln", STUDY)
  y = sb.yard()
  try:
    s = y.study("ln")
    for i, r in enumerate(y.runs_of(s)[0]):
      v = r["point"]["values"]
      t = T.get((v["m"], v["n"]))
      d = y.local_run_dir(s, y.one("SELECT * FROM runs WHERE id=?", (sb.add_run(y, "ln", r["point"]["slug"], queued=DAY + i),)))
      d.mkdir(parents=True)
      (d / "stdout").write_text(f"t {t}\n" if t else "none\n")
    y.write_results(s, again=True)
  finally:
    y.db.close()


class PlotLinesTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    runs(sb)

  def plots(self, **kw):
    pg = self.open("#/runs/ln/plot", wait="#pl .plotcard svg [data-pt]", **kw)
    page_modules(pg)
    return pg

  def card(self, pg, i=0):
    return pg.locator(f'#pl [data-plot="{i}"]')

  def box(self, pg, line, i=0):
    return self.card(pg, i).locator(f'[data-pline="{line}"]')

  def drawn(self, pg, i=0):
    """The figure of plot i: the colours of its lines, the shapes of their markers, its legend's and axes' texts."""
    return pg.evaluate("""i => { const s = document.querySelector(`#pl [data-plot="${i}"] .plotfig > svg`), g = s.querySelector('g[clip-path]');
      return {lines: [...g.querySelectorAll('path[stroke-width="2"]')].map(x => x.getAttribute('stroke')), marks: [...new Set([...g.querySelectorAll('circle, rect, path[stroke-width="1.5"][fill^="#"]')].map(x => x.tagName + ' ' + x.getAttribute('fill')))],
        texts: [...s.querySelectorAll('text')].map(x => x.textContent)}; }""", i)

  def names(self, pg, i=0):
    return pg.evaluate("i => shipyard.plotAll(shipyard.app.runPlot.plots[i]).list.map(q => q.d.lines.map(l => l.label))", i)

  def set(self, pg, **kw):
    pg.evaluate("kw => { Object.assign(shipyard.app.runPlot.plots[0], kw); shipyard.rerenderPlot(); }", kw)

  def test_a_line_not_ticked(self):
    """Every line ticked at first; one that is not: gone from the figure, its axes and the legend, its row where it was; the
    others as they were. By the keyboard too: the box keeps the focus. Ticked again: nothing to save."""
    pg = self.plots()
    boxes = self.card(pg).locator("[data-pline]")
    self.assertEqual(boxes.evaluate_all("bs => bs.map(b => [b.dataset.pline, b.checked])"), [["m=a", True], ["m=b", True], ["m=c", True]])
    was = self.drawn(pg)
    self.assertEqual(len(was["lines"]), 3)
    self.assertIn("1000", was["texts"])
    self.box(pg, "m=a").uncheck()
    expect(self.card(pg).locator(".pline.off")).to_have_count(1)
    now = self.drawn(pg)
    self.assertEqual(now["lines"], was["lines"][1:])
    self.assertEqual(now["marks"], was["marks"][1:])
    self.assertNotIn("m=a", now["texts"])
    self.box(pg, "m=c").focus()
    pg.keyboard.press("Space")
    expect(self.box(pg, "m=c")).not_to_be_checked()
    expect(self.box(pg, "m=c")).to_be_focused()
    now = self.drawn(pg)
    self.assertEqual(now["lines"], was["lines"][1:2])
    self.assertNotIn("1000", now["texts"])  # (the axes: of the line shown)
    self.assertIn("m=b", now["texts"])  # (of several, the one shown is named)
    self.assertEqual(boxes.evaluate_all("bs => bs.map(b => [b.dataset.pline, b.checked])"), [["m=a", False], ["m=b", True], ["m=c", False]])
    expect(pg.locator("#pl [data-plsave]")).to_be_enabled()
    pg.keyboard.press("Space")
    self.box(pg, "m=a").check()
    self.assertEqual(self.drawn(pg), was)
    expect(pg.locator("#pl [data-plsave]")).to_be_disabled()
    self.assertEqual(pg.errors, [])

  def test_none_and_all_again(self):
    pg = self.plots()
    for m in "abc":
      self.box(pg, f"m={m}").uncheck()
    expect(self.card(pg).locator(".plotfig")).to_have_text("No line is shown: tick one of them.")
    expect(self.card(pg).locator("[data-pline]")).to_have_count(3)
    self.card(pg).locator("[data-pallon]").click()
    self.assertEqual(self.names(pg), [["m=a", "m=b", "m=c"]])
    expect(self.card(pg).locator("[data-pallon]")).to_have_count(0)
    expect(pg.locator("#pl [data-plsave]")).to_be_disabled()
    self.assertEqual(pg.errors, [])

  def test_one_line(self):
    """A plot of one line has its box as well; so has one that is the only one left by what is fixed, not ticked before."""
    pg = self.plots()
    self.card(pg, 1).locator(".subtog").click()
    expect(self.box(pg, "t", 1)).to_be_checked()
    self.box(pg, "t", 1).uncheck()
    expect(self.card(pg, 1).locator(".plotfig")).to_have_text("No line is shown: tick one of them.")
    self.box(pg, "m=b").uncheck()
    self.set(pg, fixed={"m": "b"})
    expect(self.card(pg).locator(".plotfig")).to_have_text("No line is shown: tick one of them.")
    self.box(pg, "m=b").check()
    self.assertEqual(self.names(pg), [["m=b"]])
    self.assertEqual(pg.errors, [])

  def test_saved(self):
    pg = self.plots()
    toml = lambda: tomllib.loads((self.sb.studies / "ln" / "study.toml").read_text())["plot"][0]  # noqa: E731
    save = lambda: (pg.locator("#pl [data-plsave]").click(), expect(pg.locator("#pl")).to_contain_text("as saved"))  # noqa: E731
    self.box(pg, "m=c").uncheck()
    self.box(pg, "m=a").uncheck()
    save()
    self.assertEqual(toml()["hidden"], ["m=a", "m=c"])
    pg = self.plots()
    self.assertEqual(self.names(pg), [["m=b"]])
    expect(self.box(pg, "m=a")).not_to_be_checked()
    self.box(pg, "m=a").check()
    self.box(pg, "m=a").uncheck()
    expect(pg.locator("#pl [data-plsave]")).to_be_disabled()  # (as saved, in whichever order)
    self.card(pg).locator("[data-pallon]").click()
    save()
    self.assertNotIn("hidden", toml())
    self.assertEqual(pg.errors, [])

  def test_the_texts(self):
    """What the texts name is of the lines shown: a value they have in common, how many runs."""
    pg = self.plots()
    title = lambda: self.drawn(pg)["texts"][0]  # noqa: E731
    self.set(pg, title="{m}: {nruns} runs")
    self.assertEqual(title(), "{m}: 8 runs")
    self.box(pg, "m=a").uncheck()
    self.assertEqual(title(), "{m}: 5 runs")
    self.box(pg, "m=c").uncheck()
    self.assertEqual(title(), "b: 3 runs")

  def test_two_numbers(self):
    """A line per y and m: one of them out, the other of the same runs stays."""
    pg = self.plots()
    pg.evaluate("() => { for (const r of shipyard.app.runPlot.out.runs) r.elapsed = 5; }")
    self.set(pg, y=["t", "elapsed_s"], series=None)
    self.assertEqual(self.names(pg), [["t", "elapsed_s"]])
    self.box(pg, "elapsed_s").uncheck()
    self.assertEqual(self.names(pg), [["t"]])
    self.set(pg, series="m", hidden=["t · m=a"])
    self.assertEqual(self.names(pg)[0], ["t · m=b", "t · m=c", "elapsed_s · m=a", "elapsed_s · m=b", "elapsed_s · m=c"])
    self.assertEqual(pg.errors, [])

  def test_names_along_x(self):
    """x of names: the places of the lines shown only."""
    pg = self.plots()
    self.set(pg, x="m", series="n", y=["t"])
    self.assertLessEqual({"a", "b", "c"}, set(self.drawn(pg)["texts"]))
    pg.evaluate("() => { for (const r of shipyard.app.runPlot.out.runs) if (r.values.m === 'c' && r.values.n === 2) r.metrics = {}; shipyard.rerenderPlot(); }")
    pg.evaluate("() => { shipyard.app.runPlot.out.runs = shipyard.app.runPlot.out.runs.filter(r => r.values.m !== 'c' || r.values.n === 4); shipyard.rerenderPlot(); }")
    self.box(pg, "n=4").uncheck()
    texts = self.drawn(pg)["texts"]
    self.assertLessEqual({"a", "b"}, set(texts))
    self.assertNotIn("c", texts)
    self.assertEqual(pg.errors, [])

  def test_baseline(self):
    """c has no point at the baseline: said only while it is ticked; the x offered stay."""
    pg = self.plots()
    self.set(pg, **{"as": "efficiency", "scaling": "strong", "baseline": 1})
    warn = self.card(pg).locator(".banner.warn")
    expect(warn).to_have_text("m=c: no point at the baseline, n = 1, so not drawn")
    self.set(pg, hidden=["m=c"])
    expect(warn).to_have_count(0)
    self.set(pg, hidden=["m=a", "m=b"])
    expect(self.card(pg).locator(".plotfig")).to_contain_text("No line shown has a point at the baseline (n = 1): choose another.")
    self.assertEqual(self.card(pg).locator('[data-pk="baseline"] option').all_text_contents(), ["smallest n", "n = 1", "n = 2", "n = 4"])
    self.assertEqual(self.card(pg).locator("[data-pline]").evaluate_all("bs => bs.map(b => [b.dataset.pline, b.checked])"), [["m=a", False], ["m=b", False]])
    self.assertEqual(pg.errors, [])

  def test_plot_series(self):
    """A line out of every plot of a plot series; the plot with no other line left out; the rows in their order."""
    pg = self.plots()
    pg.evaluate("""() => { const o = shipyard.app.runPlot.out; o.runs = [...o.runs, ...o.runs.filter(r => r.values.m === 'a').map(r => ({...r, id: 500 + r.id, target: 'other'}))];
      Object.assign(shipyard.app.runPlot.plots[0], {panels: 'machine'}); shipyard.rerenderPlot(); }""")
    self.assertEqual(self.names(pg), [["m=a", "m=b", "m=c"], ["m=a"]])
    colour = pg.evaluate("() => document.querySelector('#pl [data-pcol=\"m=b\"]').value")
    self.box(pg, "m=c").uncheck()
    self.assertEqual(self.names(pg), [["m=a", "m=b"], ["m=a"]])
    self.box(pg, "m=a").uncheck()
    self.assertEqual(self.names(pg), [["m=b"]])
    expect(self.card(pg).locator(".plotfig > svg > svg")).to_have_count(1)
    expect(self.card(pg).locator(".plotfig > svg > svg")).to_contain_text("m=b")  # (its legend)
    self.assertEqual(self.card(pg).locator("[data-pline]").evaluate_all("bs => bs.map(b => b.dataset.pline)"), ["m=a", "m=b", "m=c"])
    self.assertEqual(pg.evaluate("() => document.querySelector('#pl [data-plot=\"0\"] .plotfig g > path[stroke-width=\"2\"]').getAttribute('stroke')"), colour)
    self.box(pg, "m=b").uncheck()
    expect(self.card(pg).locator(".plotfig")).to_have_text("No line is shown: tick one of them.")
    expect(self.card(pg).locator("[data-pline]")).to_have_count(3)
    self.assertEqual(pg.errors, [])

  def test_downloads(self):
    """The data and the script: of the lines shown, in their colours."""
    pg = self.plots()
    self.box(pg, "m=a").uncheck()
    pg.evaluate("() => { URL.createObjectURL = b => { window.dlBlob = b; return '#'; }; HTMLAnchorElement.prototype.click = () => {}; }")

    def got(kind):
      pg.evaluate("() => { window.dlBlob = null; }")
      self.card(pg).locator(f'[data-pldl="{kind}"]').click()
      pg.wait_for_function("() => window.dlBlob")
      return pg.evaluate("async () => await window.dlBlob.text()")
    self.assertEqual({r["series"] for r in csv.DictReader(io.StringIO(got("csv")))}, {"m=b", "m=c"})
    script = got("py")
    compile(script, "plot.py", "exec")
    self.assertNotIn("m=a", script)
    self.assertIn('COLORS = {"m=b":"#f47230","m=c":"#00b894"}', script)
    self.assertNotIn("m=a", got("svg"))
    self.box(pg, "m=c").uncheck()
    self.assertRegex(got("py"), re.compile(r"ax\.legend\("))  # (one line of several: named)
    self.assertEqual(pg.errors, [])


class PhonePlotLinesTest(phone.PhoneBase):
  @classmethod
  def prepare(cls, sb):
    runs(sb)

  def test_tapped(self):
    """The box beside its line's name, large enough for a finger; the settings stay open; folded they say that lines are not shown."""
    for size in (phone.PORTRAIT, phone.SMALL):
      with self.subTest(size=size):
        pg = self.phone("#/runs/ln/plot", size, "#pl .plotcard .plotfig svg")
        card, fold = pg.locator("#pl .plotcard").first, pg.locator("#pl .plotset").first
        summary = fold.locator("> summary")
        expect(summary).to_have_text("Settings, download")
        summary.tap()
        box = card.locator('[data-pline="m=c"]')
        lab = box.locator("xpath=..")
        expect(lab).to_have_text("m=c")
        self.assertGreaterEqual(lab.bounding_box()["height"], 36)
        lab.tap()
        expect(box).not_to_be_checked()
        expect(fold).to_have_attribute("open", "")
        expect(summary).to_have_text("Settings, download (1 line not shown)")
        expect(card.locator(".plotfig > svg")).not_to_contain_text("m=c")
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])
        card.locator('[data-pline="m=b"]').tap()
        expect(summary).to_have_text("Settings, download (2 lines not shown)")
        expect(card.locator(".plotfig > svg")).to_contain_text("m=a")  # (the one left: named)
        card.locator("[data-pallon]").tap()
        expect(summary).to_have_text("Settings, download")


if __name__ == "__main__":
  unittest.main()
