"""A plot's legend outside of it, on the right, on the left, above or below: one for all the plots of a plot series, its labels in full, the plots
as large as without it; in the downloads too; a phone has it below, wherever it is elsewhere."""

import re
import tomllib
import unittest

from tests.e2e import test_phone as phone
from tests.e2e.base import PageTest, expect, page_modules

DAY = 1765800000
LONG = "a-name-much-too-long-for-a-legend-in-the-plot"
STUDY = f'''name = "lg"
code = "demo"
targets = ["local%default"]
script = "job.sh"

[axes]
m = ["{LONG}", "b", "c"]
k = ["one", "two", "three", "four"]
n = [1, 2, 4]

[[extract]]
name = "t"
regex = "t ([\\\\d.]+)"

[[plot]]
name = "times"
x = "n"
y = ["t"]
series = "m"
fixed = {{k = "one"}}
'''
FIG = """() => { const f = document.querySelector('#pl [data-plot="0"] .plotfig > svg'), box = e => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom].map(Math.round); };
  const own = [...f.querySelectorAll(':scope > text[font-size="11.5"]')], inner = [...f.querySelectorAll(':scope svg text[font-size="11.5"]')], plots = [...f.querySelectorAll(':scope > svg')];
  return {fig: box(f), size: f.getAttribute('viewBox').split(' ').slice(2).map(Number), own: own.map(t => t.textContent), at: own.map(box), inner: inner.map(t => t.textContent),
    plots: plots.map(s => ['x', 'y', 'width', 'height'].map(a => +s.getAttribute(a)))}; }"""


def runs(sb):
  sb.add_study("lg", STUDY)
  y = sb.yard()
  try:
    s = y.study("lg")
    for i, r in enumerate(y.runs_of(s)[0]):
      v = r["point"]["values"]
      d = y.local_run_dir(s, y.one("SELECT * FROM runs WHERE id=?", (sb.add_run(y, "lg", r["point"]["slug"], queued=DAY + i),)))
      d.mkdir(parents=True)
      (d / "stdout").write_text(f"t {(10 + len(v['k']) + 20 * (LONG, 'b', 'c').index(v['m'])) / v['n']}\n")
    y.write_results(s, again=True)
  finally:
    y.db.close()


class PlotLegendTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    runs(sb)

  def plots(self):
    pg = self.open("#/runs/lg/plot", wait="#pl .plotcard svg [data-pt]")
    page_modules(pg)
    return pg

  def legend(self, pg, v):
    pg.locator('#pl [data-plot="0"] [data-pk="legend"]').select_option(v)
    return pg.evaluate(FIG)

  def set(self, pg, **kw):
    pg.evaluate("kw => { Object.assign(shipyard.app.runPlot.plots[0], kw); shipyard.rerenderPlot(); }", kw)
    return pg.evaluate(FIG)

  def got(self, pg, kind):
    pg.evaluate("() => { URL.createObjectURL = b => { window.dlBlob = b; return 'blob:x'; }; HTMLAnchorElement.prototype.click = () => {}; window.dlBlob = null; }")
    pg.locator(f'#pl [data-plot="0"] [data-pldl="{kind}"]').click()
    pg.wait_for_function("() => window.dlBlob")
    return bytes(pg.evaluate("async () => [...new Uint8Array(await window.dlBlob.arrayBuffer())]"))

  def test_one_plot(self):
    """In the plot, its labels cut; on the right: the figure wider, the plot as large (where the page has room), the labels in full,
    beside it from its top on; below: the figure higher. Saved, and in a corner again."""
    pg = self.plots()
    pg.set_viewport_size({"width": 1800, "height": 1000})
    size = "() => Math.round(100 * document.querySelector('#pl [data-plot=\"0\"] .plotfig g[clip-path]').getScreenCTM().a) / 100"
    was, scale = pg.evaluate(FIG), pg.evaluate(size)
    self.assertEqual((was["size"], was["own"]), ([760, 440], ["m=" + LONG[:33] + "…", "m=b", "m=c"]))
    right = self.legend(pg, "outside right")
    self.assertEqual((right["own"], right["inner"], right["size"][1]), (["m=" + LONG, "m=b", "m=c"], [], 440))
    self.assertGreater(right["size"][0], 760 + 250)
    here, room = pg.evaluate(size), pg.evaluate("document.querySelector('#pl .plotfig').clientWidth")
    self.assertAlmostEqual(here, min(scale, room / right["size"][0]), delta=.02)  # (shrunk only where the page is not as wide)
    self.assertTrue(all(b[0] >= right["fig"][0] + 760 * here - 1 and b[2] <= right["fig"][2] for b in right["at"]), right)
    self.assertLess(right["at"][0][1], right["fig"][1] + 60)
    below = self.legend(pg, "outside below")
    self.assertEqual((below["own"], below["size"][0]), (right["own"], 760))
    self.assertGreater(below["size"][1], 440)
    self.assertEqual(pg.evaluate(size), scale)
    self.assertTrue(all(b[1] >= below["fig"][1] + 440 * scale - 1 and b[3] <= below["fig"][3] and b[2] <= below["fig"][2] for b in below["at"]), below)
    pg.locator("#pl [data-plsave]").click()
    expect(pg.locator("#pl")).to_contain_text("as saved")
    self.assertEqual(tomllib.loads((self.sb.studies / "lg" / "study.toml").read_text())["plot"][0]["legend"], "outside below")
    pg.reload()
    pg.wait_for_selector("#pl .plotcard svg [data-pt]")
    self.assertEqual(pg.evaluate(FIG)["own"], right["own"])
    self.assertEqual(self.legend(pg, "top right")["own"], was["own"])
    self.assertEqual(self.legend(pg, "none")["own"], [])
    self.assertEqual(pg.errors, [])

  def test_left_and_above(self):
    """On the left: the plot as large, moved to the right of it; above: under the title, the plot below it."""
    pg = self.plots()
    pg.set_viewport_size({"width": 1800, "height": 1000})
    area = """() => { const f = document.querySelector('#pl [data-plot="0"] .plotfig > svg'), m = f.getScreenCTM(), r = f.querySelector('clipPath rect').getBBox(), g = f.querySelector('g[clip-path]').getScreenCTM();
      const t = [...f.querySelectorAll('text[font-weight]')][0].getBoundingClientRect();
      return {plot: [(g.e - m.e) / m.a + r.x, (g.f - m.f) / m.d + r.y, r.width, r.height].map(Math.round), titled: Math.round((t.bottom - m.f) / m.d)}; }"""
    was = pg.evaluate(area)
    self.assertEqual(was["plot"][:2], [70, 30])
    right = self.legend(pg, "outside right")
    left = self.legend(pg, "outside left")
    self.assertEqual((left["size"], left["own"], left["inner"]), (right["size"], right["own"], []))
    now, dx = pg.evaluate(area), left["size"][0] - 760
    self.assertEqual(now["plot"], [70 + dx, 30, *was["plot"][2:]])
    scale = (left["fig"][2] - left["fig"][0]) / left["size"][0]
    self.assertTrue(all(left["fig"][0] <= b[0] and b[2] <= left["fig"][0] + dx * scale + 1 for b in left["at"]), left)
    above = self.legend(pg, "outside above")
    self.assertEqual((above["own"], above["size"][0]), (right["own"], 760))
    now, dy = pg.evaluate(area), above["size"][1] - 440
    self.assertGreater(dy, 0)
    self.assertEqual(now["plot"], [70, 30 + dy, *was["plot"][2:]])
    scale = (above["fig"][3] - above["fig"][1]) / above["size"][1]
    self.assertTrue(all((b[1] - above["fig"][1]) / scale >= now["titled"] - 2 and (b[3] - above["fig"][1]) / scale <= now["plot"][1] for b in above["at"]), (above, now))
    self.assertEqual(self.legend(pg, "outside below")["size"], above["size"])
    self.assertEqual(pg.errors, [])

  def test_points(self):
    """A point is still found under the pointer: a click names its runs."""
    pg = self.plots()
    for where in ("outside right", "outside left", "outside above"):
      self.legend(pg, where)
      pg.locator('#pl [data-plot="0"] [data-pt="0:1:1"]').click()
      expect(pg.locator("#pl .plotpick")).to_contain_text("m=b")
    self.assertEqual(pg.errors, [])

  def test_a_plot_series(self):
    """One legend for all its plots, none in the first; the plots where they were, as large."""
    pg = self.plots()
    was = self.set(pg, panels="k", fixed={}, columns=2)
    self.assertEqual((len(was["plots"]), len(was["inner"]), was["own"]), (4, 3, []))
    for where, grows, stays, moved in (("outside right", 0, 1, False), ("outside below", 1, 0, False), ("outside left", 0, 1, True), ("outside above", 1, 0, True)):
      now = self.legend(pg, where)
      by = [now["size"][0] - was["size"][0], now["size"][1] - was["size"][1]] if moved else [0, 0]  # (on the left, above: the plots after it)
      self.assertEqual(now["plots"], [[x + by[0], y + by[1], w, h] for x, y, w, h in was["plots"]])
      self.assertEqual((now["own"], now["inner"]), (["m=" + LONG, "m=b", "m=c"], []))
      self.assertGreater(now["size"][grows], was["size"][grows])
      self.assertEqual(now["size"][stays], was["size"][stays])
      self.assertTrue(all(b[2] <= now["fig"][2] and b[3] <= now["fig"][3] for b in now["at"]), now)
    self.assertEqual(pg.errors, [])

  def test_many_lines(self):
    """More of them than the plot is high: the figure as high as its legend. Below: in columns as wide as the longest."""
    pg = self.plots()
    self.set(pg, series=["m", "k", "n"], fixed={})
    right = self.legend(pg, "outside right")
    self.assertEqual(len(right["own"]), 36)
    self.assertGreater(right["size"][1], 36 * 18)
    self.assertLessEqual(max(b[3] for b in right["at"]), right["fig"][3])
    self.assertEqual(self.legend(pg, "outside left")["size"], right["size"])
    below = self.legend(pg, "outside below")
    self.assertEqual(len({b[0] for b in below["at"]}), 1)
    self.set(pg, series=["m", "k", "n"], label="{k} {n}")
    below = self.legend(pg, "outside below")
    self.assertGreater(len({b[0] for b in below["at"]}), 4)
    self.assertLessEqual(max(b[2] for b in below["at"]), below["fig"][2])
    self.assertEqual(pg.errors, [])

  def test_one_line(self):
    """One line alone: no legend, nothing left free for it; the only one ticked of several: named."""
    pg = self.plots()
    self.set(pg, fixed={"k": "one", "m": "b"})
    self.assertEqual(self.legend(pg, "outside right")["size"], [760, 440])
    self.set(pg, fixed={"k": "one"}, hidden=["m=" + LONG, "m=c"])
    now = pg.evaluate(FIG)
    self.assertEqual(now["own"], ["m=b"])
    self.assertGreater(now["size"][0], 760)
    self.assertEqual(pg.errors, [])

  def test_downloads(self):
    """The files are as large as the figure with its legend; the script puts it there, once for all the plots."""
    pg = self.plots()
    for panels in (None, "k"):
      self.set(pg, panels=panels, fixed={} if panels else {"k": "one"})
      for where in ("outside right", "outside left", "outside above", "outside below"):
        with self.subTest(panels=panels, where=where):
          w, h = self.legend(pg, where)["size"]
          svg = self.got(pg, "svg").decode()
          self.assertIn(f'viewBox="0 0 {w} {h}"', svg[:200])
          self.assertIn(f">m={LONG}</text>", svg)
          pdf = self.got(pg, "pdf").decode("latin-1")
          page = [float(v) for v in re.search(r"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", pdf).groups()]
          self.assertEqual(page, [w * .75, h * .75])
          png = self.got(pg, "png")
          self.assertEqual([int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")], [2 * w, 2 * h])
          script = self.got(pg, "py").decode()
          compile(script, "plot.py", "exec")
          self.assertEqual(len(re.findall(r"^(?:legend = )?(?:fig|ax|axes\[0\]\[-1\])\.legend\(", script, re.M)), 1)
          self.assertEqual(script.count('bbox_inches="tight"'), 2)
          self.assertLess(script.index("fig.tight_layout()"), script.index("frameon=False"))
    self.set(pg, panels=None, fixed={"k": "one"})
    self.legend(pg, "bottom left")
    script = self.got(pg, "py").decode()
    self.assertIn('loc="lower left")\nfig.tight_layout()\nfig.savefig(', script)
    self.assertNotIn("bbox_inches", script)
    self.assertEqual(pg.errors, [])


class PhonePlotLegendTest(phone.PhoneBase):
  @classmethod
  def prepare(cls, sb):
    runs(sb)

  def test_below(self):
    """On a phone below the figure, over its width, wherever it is chosen; none: none."""
    pg = self.phone("#/runs/lg/plot", phone.PORTRAIT, "#pl .plotcard .plotfig svg")
    page_modules(pg)
    figs = []
    for v in ("top right", "outside right", "outside below", "none", "outside left", "outside above"):
      pg.evaluate("v => { shipyard.app.runPlot.plots[0].legend = v; shipyard.rerenderPlot(); }", v)
      figs.append(pg.evaluate(FIG))
    self.assertEqual(figs[0]["size"], figs[1]["size"])
    self.assertEqual(figs[0]["at"], figs[1]["at"])
    self.assertEqual(figs[0]["at"], figs[2]["at"])
    self.assertEqual([f["at"] for f in figs[4:]], [figs[0]["at"]] * 2)
    self.assertEqual((len(figs[0]["own"]), figs[3]["own"]), (3, []))
    self.assertTrue(all(b[2] <= figs[0]["fig"][2] for b in figs[0]["at"]), figs[0])
    self.assertEqual(pg.errors, [])


if __name__ == "__main__":
  unittest.main()
