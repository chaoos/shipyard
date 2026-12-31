"""A result for each (by = ["Nf"] of a CSV value): ticked in Post-process, what fixed Nf in the condition out of it, the plots
of before as they were; its rows in the results; Nf a value of the plots as the points' own: a plot series of steps and Nf in
a grid (a row per step, a column per Nf), a line per Nf, x; a step without Nf in each; the downloads; on a phone."""

import csv
import io
import re
import shutil
import subprocess
import sys
import tomllib
import unittest

from tests.e2e import test_phone as phone
from tests.e2e.base import PageTest, expect, page_modules

TOML = '''\
name = "{name}"
code = "demo"
targets = ["local%default"]
repeats = 2
warmup = 0
[axes]
n = [1, 2, 4]
[[step]]
name = "a"
time = "00:05:00"
script = "{{launcher}} true"
[[step.output]]
name = "bench"
path = "bench.csv"
[[step]]
name = "b"
time = "00:05:00"
script = "{{launcher}} true"
[[step]]
name = "c"
time = "00:05:00"
script = "{{launcher}} true"
[[step.output]]
name = "benchc"
path = "benchc.csv"
[[extract]]
name = "time"
how = "csv"
file = "bench"
column = "time"
where = '{where}'
step = "a"
{by}
[[extract]]
name = "time"
how = "csv"
file = "benchc"
column = "time"
where = '{where}'
step = "c"
{by}
[[extract]]
name = "time"
regex = "t=([0-9.]+)"
step = "b"
[[plot]]
name = "times"
x = "n"
y = ["time"]
panels = "step"
{fixed}
'''
WHERE = 'Kernel == "M" and Nf==8'
PLOTS = """i => [...document.querySelectorAll(`#pl [data-plot="${i}"] .plotfig > svg > svg`)].map(s => ({at: ['x', 'y'].map(a => Math.round(+s.getAttribute(a))),
  title: ([...s.querySelectorAll('text[font-weight]')][0] || {}).textContent, pts: s.querySelectorAll('[data-pt]').length}))"""


def study(sb, name, by=False):
  """name: steps a and c (a row per Nf in their file: 1, 2, 8; of c no Nf = 2), b without Nf; n = 1, 2, 4; two repeats of each."""
  sb.add_study(name, TOML.format(name=name, launcher="{launcher}", where='Kernel == "M"' if by else WHERE, by='by = ["Nf"]' if by else "", fixed="fixed = {Nf = 8}" if by else ""))
  with sb.patched_env():
    y = sb.yard()
    try:
      s, ids = y.study(name), {}
      for step in "abc":
        for n in (1, 2, 4):
          for rep in (1, 2):
            i = ids[(step, n, rep)] = sb.add_attempt(y, name, f"step={step}_n={n}", rep)
            d = y.attempt_local(s, y.q("SELECT * FROM attempts WHERE id=?", (i,))[0])
            d.mkdir(parents=True, exist_ok=True)
            (d / "stdout").write_text(f"t={3 / n}\n")
            if step != "b":
              (d / ("bench.csv" if step == "a" else "benchc.csv")).write_text("Kernel,Nc,Nf,time\n" + "".join(
                f"M,2,{f},99\nM,3,{f},{(f + rep / 10) * (1 if step == 'a' else 2) / n:.4f}\nD,3,{f},77\n" for f in (1, 2, 8) if (step, f) != ("c", 2)))
      y.write_results(s, again=True)
      return ids
    finally:
      y.db.close()


class ByPostTest(PageTest):
  """Post-process: the choice, the condition, the note, the table, Save; Results after it."""
  viewport = {"width": 1500, "height": 1300}

  @classmethod
  def prepare(cls, sb):
    cls.ids = {n: study(sb, n) for n in ("mf", "me")}
    study(sb, "mg", by=True)

  def process(self, name):
    pg = self.open(f"#/runs/{name}/process", wait="#pp-live table.runs")
    page_modules(pg)
    return pg

  def row(self, pg, i):
    r = pg.locator('#pp-editor [data-pprow="extract"]').nth(i)
    if r.locator("[data-ppby]").count() == 0 or not r.locator("[data-ppby]").is_visible():
      r.locator("[data-pptog]").click()
    expect(r.locator("[data-ppby]")).to_be_visible()
    return r

  def tick(self, r, name, on=True):
    if r.locator("[data-ppby] details[open]").count() == 0:
      r.locator("[data-ppby] summary").click()
    r.locator(f'[data-ppby] input[value="{name}"]').set_checked(on)

  def toml(self, name):
    return tomllib.loads(next(self.sb.tmp.rglob(f"studies/{name}/study.toml")).read_text())

  def test_ticked_saved_and_in_the_results(self):
    pg = self.process("mf")
    r = self.row(pg, 0)
    where = r.locator('[data-r="where"]')
    expect(where).to_have_value(WHERE)
    expect(r.locator("[data-ppby] summary")).to_contain_text("none: one result")
    r.locator("[data-ppby] summary").click()
    items = r.locator("[data-ppby] label")
    expect(items.filter(has_text="Nf:")).to_have_text(re.compile(r"Nf: 1, 2, 8 \(takes Nf==8 out of the condition\)"))
    expect(items.filter(has_text="Nc:")).to_have_text(re.compile("Nc: 2, 3"))
    expect(items.filter(has_text="time")).to_have_count(0)  # (its own column)
    self.tick(r, "Nf")
    expect(where).to_have_value('Kernel == "M"')
    by = r.locator("[data-ppby]")
    expect(by).to_contain_text("3 results per attempt: Nf = 1, 2, 8")
    expect(by).to_contain_text("several rows for one Nf, which differ in Nc (2, 3): the last is taken")
    expect(by.locator("details[open]")).to_have_count(1)  # (open as it was, while the file's columns come in anew)
    self.tick(r, "Nf", on=False)
    expect(where).to_have_value(WHERE)
    self.tick(r, "Nf")
    expect(where).to_have_value('Kernel == "M"')
    pg.keyboard.press("Escape")
    where.fill('Kernel == "M" and Nc == 3')
    expect(by).not_to_contain_text("several rows")
    r = self.row(pg, 1)
    self.tick(r, "Nf")
    pg.keyboard.press("Escape")
    r.locator('[data-r="where"]').fill('Kernel == "M" and Nc == 3')
    live = pg.locator("#pp-live")
    expect(live).to_contain_text("18 runs (a row for each Nf)")
    rows = live.locator(f'[data-pprun="{self.ids["mf"][("a", 1, 1)]}"]')
    expect(rows).to_have_count(3)
    self.assertEqual([re.sub(r"\s+", " ", t).strip().split(" ")[-1] for t in rows.all_inner_texts()], ["1.1", "2.1", "8.1"])
    expect(rows.locator("[data-ppin]")).to_have_count(1)  # (an attempt counts, or not, as a whole)
    pg.locator("[data-ppsave]").click()
    expect(pg.locator(".toast")).to_contain_text("Saved: results.csv written anew; the plot “times” as before, with Nf fixed to 8")
    s = self.toml("mf")
    self.assertEqual([(e.get("by"), e.get("where")) for e in s["extract"]], [(["Nf"], 'Kernel == "M" and Nc == 3')] * 2 + [(None, None)])
    self.assertEqual(s["plot"][0]["fixed"], {"Nf": 8})
    pg.locator('[data-rtab="plot"]').click()
    expect(pg.locator('#pl [data-pfix="Nf"]')).to_have_value("8")
    self.assertFalse(pg.evaluate("shipyard.plotsDirty()"))
    self.assertEqual([p["pts"] for p in pg.evaluate(PLOTS, 0)], [3, 3, 3])  # (b, that has no Nf, too)
    pg.locator('[data-rtab="results"]').click()
    head = pg.locator("#run-view table.runs tr").first
    expect(head).to_contain_text("Nf")
    expect(pg.locator("#run-view table.runs tr")).to_have_count(1 + 6 * 3 + 6 + 6 * 2)
    got = list(csv.DictReader(io.StringIO(next(self.sb.tmp.rglob("mf/results/results.csv")).read_text())))
    self.assertEqual({(r["step"], r["Nf"]) for r in got}, {("a", "1"), ("a", "2"), ("a", "8"), ("b", ""), ("c", "1"), ("c", "8")})

  def test_a_condition_that_keeps_values_out(self):
    """Ticked, and Nf fixed in the condition again: said, with a button that takes it out."""
    pg = self.process("mg")
    r = self.row(pg, 0)
    where, by = r.locator('[data-r="where"]'), r.locator("[data-ppby]")
    expect(by.locator("summary")).to_contain_text("Nf")
    where.fill('Kernel == "M" and Nf==8')
    expect(by).to_contain_text("the condition has Nf==8: without it Nf = 1, 2, 8")
    by.locator('[data-ppcut="Nf"]').click()
    expect(where).to_have_value('Kernel == "M"')
    expect(by).to_contain_text("3 results per attempt")
    expect(by.locator("[data-ppcut]")).to_have_count(0)

  def test_a_name_of_the_study_not_offered_and_undone(self):
    pg = self.process("me")
    r = self.row(pg, 0)
    self.tick(r, "Nf")
    pg.keyboard.press("Escape")
    expect(pg.locator("[data-ppsave]")).to_be_enabled()
    pg.locator("[data-pprevert]").click()
    r = self.row(pg, 0)
    expect(r.locator('[data-r="where"]')).to_have_value(WHERE)
    expect(r.locator("[data-ppby] summary")).to_contain_text("none: one result")


class ByPlotTest(PageTest):
  viewport = {"width": 1500, "height": 1300}

  @classmethod
  def prepare(cls, sb):
    study(sb, "mg", by=True)

  def plot(self, **kw):
    pg = self.open("#/runs/mg/plot", wait="#pl .plotcard svg [data-pt]")
    page_modules(pg)
    if kw:
      self.set(pg, **kw)
    return pg

  def set(self, pg, **kw):
    pg.evaluate("kw => { Object.assign(shipyard.app.runPlot.plots[0], kw); shipyard.rerenderPlot(); }", kw)

  def got(self, pg, kind):
    pg.evaluate("() => { URL.createObjectURL = b => { window.dlBlob = b; return 'blob:x'; }; HTMLAnchorElement.prototype.click = () => {}; window.dlBlob = null; }")
    pg.locator(f'#pl [data-plot="0"] [data-pldl="{kind}"]').click()
    pg.wait_for_function("window.dlBlob")
    return pg.evaluate("() => dlBlob.text()")

  def rows(self, pg):
    return list(csv.DictReader(io.StringIO(self.got(pg, "csv"))))

  def test_a_grid_of_steps_and_nf(self):
    pg = self.plot()
    card = pg.locator('#pl [data-plot="0"]')
    self.assertEqual([p["title"] for p in pg.evaluate(PLOTS, 0)], ["step = a", "step = b", "step = c"])
    cols = card.locator('[data-pk="columns"]')
    expect(cols).to_have_value("")
    expect(cols.locator("option").first).to_have_text("auto (3)")
    box = card.locator('[data-pser="panels"][value="Nf"]')
    box.evaluate("e => { e.closest('details').open = true; }")
    box.check()
    expect(cols).to_have_value("Nf")  # (beside another: a column per Nf)
    expect(card.locator('[data-pfix="Nf"]')).to_have_count(0)
    ps = pg.evaluate(PLOTS, 0)
    self.assertEqual(sorted(p["title"] for p in ps), sorted([f"step = a · Nf = {f}" for f in (1, 2, 8)] + ["step = b"] + [f"step = c · Nf = {f}" for f in (1, 8)]))
    at = {p["title"]: p["at"] for p in ps}
    xs = sorted({p["at"][0] for p in ps})
    self.assertEqual(len(xs), 3)
    for f, x in zip((1, 2, 8), xs):  # (a column per Nf, a row per step; no plot of c with Nf = 2: its place empty)
      self.assertEqual(at[f"step = a · Nf = {f}"][0], x)
    self.assertEqual((at["step = c · Nf = 1"][0], at["step = c · Nf = 8"][0], at["step = b"][0]), (xs[0], xs[2], xs[0]))
    self.assertEqual(len({p["at"][1] for p in ps}), 3)
    self.assertEqual({p["pts"] for p in ps}, {3})
    rows = self.rows(pg)
    self.assertEqual(len(rows), 6 * 3)
    self.assertEqual({(r["step"], r["Nf"]) for r in rows}, {("a", "1"), ("a", "2"), ("a", "8"), ("b", ""), ("c", "1"), ("c", "8")})
    self.assertAlmostEqual(float(next(r["value"] for r in rows if (r["step"], r["Nf"], r["n"]) == ("a", "2", "2"))), 1.075)
    cols.select_option("2")
    self.assertEqual(len({p["at"][0] for p in pg.evaluate(PLOTS, 0)}), 2)
    cols.select_option("")
    self.assertEqual(len({p["at"][1] for p in pg.evaluate(PLOTS, 0)}), 2)
    cols.select_option("Nf")
    box.evaluate("e => { e.closest('details').open = true; }")
    box.uncheck()  # (no plot series any more: nor its columns)
    expect(cols).to_have_value("")
    self.assertIsNone(pg.evaluate("shipyard.app.runPlot.plots[0].columns ?? null"))

  def test_saved(self):
    """columns = "Nf" kept in study.toml as chosen."""
    pg = self.plot(panels=["step", "Nf"], columns="Nf", fixed={})
    pg.locator("[data-plsave]").first.click()
    expect(pg.locator(".toast").first).to_contain_text("Plots saved")
    f = next(self.sb.tmp.rglob("studies/mg/study.toml"))
    try:
      p = tomllib.loads(f.read_text())["plot"][0]
      self.assertEqual((p["panels"], p["columns"], p.get("fixed") or {}), (["step", "Nf"], "Nf", {}))
    finally:
      self.set(pg, panels="step", columns=None, fixed={"Nf": 8})
      pg.locator("[data-plsave]").first.click()
      expect(pg.locator("[data-plsave]").first).to_be_disabled()

  def test_a_line_for_each_and_as_x(self):
    pg = self.plot(series="Nf", fixed={})
    rows = self.rows(pg)
    self.assertEqual({(r["step"], r["series"]) for r in rows}, {("a", "Nf=1"), ("a", "Nf=2"), ("a", "Nf=8"), ("b", "time"), ("c", "Nf=1"), ("c", "Nf=8")})
    self.set(pg, series="n", x="Nf", panels="step", fixed={})
    rows = self.rows(pg)
    self.assertEqual({r["step"] for r in rows}, {"a", "c"})  # (b has no Nf to be at)
    self.assertEqual(len(rows), 3 * 3 + 3 * 2)
    expect(pg.locator('#pl [data-plot="0"] .banner.warn')).to_have_count(0)

  def test_a_number_of_the_whole_attempt_counts_once(self):
    """elapsed_s is of the attempt: in each of its rows, one value of a point; a point that mixes Nf of a value says so."""
    pg = self.plot(y=["repeat"], fixed={})
    self.assertEqual({r["repeats"] for r in self.rows(pg)}, {"2"})
    self.assertNotIn("differ", " ".join(pg.locator('#pl [data-plot="0"] .banner').all_inner_texts()))
    self.set(pg, y=["time"])
    expect(pg.locator('#pl [data-plot="0"]')).to_contain_text("Nf")
    warn = " ".join(pg.locator('#pl [data-plot="0"] .banner').all_inner_texts())
    self.assertRegex(warn, r"mixes .*Nf")

  @unittest.skipUnless(shutil.which("python3"), "no python3")
  def test_the_script(self):
    pg = self.plot(panels=["step", "Nf"], columns="Nf", fixed={})
    texts = []
    for kw in ({}, {"legend": "outside right"}, {"legend": "outside left"}, {"legend": "outside above", "title": "Times"}, {"share_x": True, "share_y": True}):
      self.set(pg, **kw)
      texts.append(self.got(pg, "py"))
      compile(texts[-1], "plot.py", "exec")
      self.assertIn("AT = [0,1,2,3,6,8]", texts[-1])  # (their places: row by row, three columns)
      self.assertIn("COLUMNS = 3", texts[-1])
    py = next((p for p in (sys.executable, "/usr/bin/python3") if subprocess.run([p, "-c", "import matplotlib"], capture_output=True).returncode == 0), None)
    if py is None:
      self.skipTest("no matplotlib")
    for i, t in enumerate(texts):
      d = self.sb.tmp / f"script{i}"
      d.mkdir()
      (d / "plot.py").write_text(t)
      r = subprocess.run([py, "plot.py"], cwd=d, capture_output=True, text=True, timeout=120, env={"PATH": "/usr/bin:/bin", "MPLBACKEND": "Agg", "HOME": str(d)})
      self.assertEqual(r.returncode, 0, r.stderr)


class ByPhoneTest(phone.PhoneBase):
  @classmethod
  def prepare(cls, sb):
    study(sb, "mg", by=True)

  def test_the_grid_one_after_another(self):
    """No room for a column per Nf: the plots one below the other, without the empty places."""
    pg = self.phone("#/runs/mg/plot", wait="#pl .plotcard svg [data-pt]")
    page_modules(pg)
    pg.evaluate("() => { Object.assign(shipyard.app.runPlot.plots[0], {panels: ['step', 'Nf'], columns: 'Nf', fixed: {}}); shipyard.rerenderPlot(); }")
    ps = pg.evaluate(PLOTS, 0)
    self.assertEqual([p["title"] for p in ps], ["step = a · Nf = 1", "step = a · Nf = 2", "step = a · Nf = 8", "step = b", "step = c · Nf = 1", "step = c · Nf = 8"])
    ys = [p["at"][1] for p in ps]
    self.assertEqual((len({p["at"][0] for p in ps}), ys), (1, sorted(set(ys))))
    gaps = {round(b - a, -1) for a, b in zip(ys, ys[1:])}
    self.assertEqual(len(gaps), 1, ys)  # (no empty place between them)
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 390)

  def test_the_choice(self):
    pg = self.phone("#/runs/mg/process", wait="#pp-live table.runs")
    r = pg.locator('#pp-editor [data-pprow="extract"]').first
    if not r.locator("[data-ppby]").is_visible():
      r.locator("[data-pptog]").tap()
    r.locator("[data-ppby] summary").tap()
    box = r.locator('[data-ppby] input[value="Nc"]')
    box.scroll_into_view_if_needed()
    self.assertInSight(box)
    box.check()
    expect(r.locator("[data-ppby]")).to_contain_text("6 results per attempt")
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 390)


if __name__ == "__main__":
  unittest.main()
