"""The matrix of a study's runs fits the page (runs/matrix.js), never sideways, no box of its own: a column per target, each
as wide as the page lets it, the machine over its environments by their shortest names (its state's badge), the values the
same in every point in the line above, the cells wrapping; narrower than 110px a column: bands of whole machines under one
another, each with the same rows, drawn anew as the window is resized; the bar of commands in sight as the page scrolls."""

import json
import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules, patched
from tests.unit.test_never import CPU, JOB, STUDY
from tests.unit.test_page_matrix import ALL, BEV, DAINT, JURECA

LONG = "QOSMaxJobsPerUserLimitAndSomeMoreOfIt"  # (a word longer than a column: broken where it must)
NODES = "nid[002538,002542,002544,002546,002548,002552,002554,002556]"


def eight(d):
  """The study's plan as if it had study 1's 8 targets (its runs of local%default on each), a run pending and one running
  on beverin's first, jureca's a100 failed (the machine's badge)."""
  base = [r for r in d["runs"] if r["target"] == CPU]
  d["runs"] = [dict(json.loads(json.dumps(r)), target=t) for t in ALL for r in base]
  d["runs"][0]["run"] = {"id": 9001, "state": "pending", "batch": None, "rep": 1, "reason": LONG, "est_start": "2026-12-18T21:22:00", "submitted": 1}
  d["runs"][1]["run"] = {"id": 9002, "state": "running", "batch": None, "rep": 1, "started": 1, "nodelist": NODES}
  d["machines"] = {JURECA[0]: {"state": "failed", "text": "nodes=1: sbatch refused it"}}


class MatrixFitTest(PageTest):
  name = "fit"

  @classmethod
  def prepare(cls, sb):
    p = sb.cfg_dir / "machines/local.toml"
    p.write_text(p.read_text() + "[machines.local.envs.gpu]\n")
    sb.add_study(cls.name, STUDY.format(cls.name, "", ""), JOB)

  def at(self, width):
    self.viewport = {"width": width, "height": 900}
    return self.open(f"#/runs/{self.name}/runs", wait="#run-view table.runs.fit th.eh",
                     setup=lambda p: patched(p, re.compile(rf"/api/study/{self.name}(\?|$)"), eight))

  def heads(self, pg):
    """Of each band: its machines (and how many columns each), its environments' labels."""
    return pg.evaluate("""() => [...document.querySelectorAll('#run-view .mband table.fit')].map(t => [
      [...t.querySelectorAll('th.mh')].map(h => [h.textContent, h.colSpan]), [...t.querySelectorAll('th.eh .el')].map(e => e.textContent)])""")

  def test_a_fits(self):
    """At 1440: one table, 8 columns of the same width (more than 110px), nothing sideways, no box; the machines over their
    environments; nodes a column, the size the same in every point and how many points a run does in the line above."""
    pg = self.at(1440)
    expect(pg.locator("#run-view .wrap")).to_have_count(0)
    self.assertEqual(self.heads(pg), [[[["beverin", 4], ["daint-alps", 2], ["jureca", 2]],
                                       ["gpu/mi300", "gpu/mi200", "cpu/mi300", "cpu/mi200", "hopper", "grace", "a100", "epyc7742"]]])
    a100 = pg.locator(f'#run-view th.eh[data-t="{JURECA[0]}"]')
    expect(a100).to_have_attribute("title", f"{JURECA[0]}\nnodes=1: sbatch refused it")
    expect(a100.locator(".badge")).to_have_text("failed")
    expect(pg.locator("#run-view table.fit th.vcol")).to_have_text(["nodes"])
    expect(pg.locator("#run-same")).to_have_text(re.compile(r"^global_size 64x64x64x128 in every point · each run does 2 points: kind, w$"))
    widths = pg.locator("#run-view th.eh").evaluate_all("hs => hs.map(h => h.getBoundingClientRect().width)")
    self.assertEqual(len(widths), 8)
    self.assertLess(max(widths) - min(widths), 1.5, widths)
    self.assertGreater(min(widths), 110)
    self.assertTrue(pg.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    # (the cells wrap: a long reason, a long list of nodes, within their column)
    for rid, text in ((9001, LONG), (9002, NODES)):
      with self.subTest(run=rid):
        cell = pg.locator(f'#run-view td.rc[data-rid="{rid}"]')
        expect(cell).to_contain_text(text)
        self.assertTrue(cell.evaluate("e => e.scrollWidth <= e.clientWidth && [...e.children].every(c => c.getBoundingClientRect().right <= e.getBoundingClientRect().right + 0.5)"))
        self.assertGreater(cell.locator(".why").first.evaluate("e => e.getClientRects().length > 1 || e.offsetHeight > 1.5 * parseFloat(getComputedStyle(e).lineHeight)"), 0)

  def test_b_the_bar_in_sight(self):
    """The page scrolls (no box): the bar of commands stays below the study's head and tabs, the table's head does not."""
    pg = self.at(1440)
    pg.set_viewport_size({"width": 1440, "height": 500})
    pg.evaluate("scrollTo(0, 400)")
    pg.wait_for_function("scrollY > 200")
    head, bar, th = (pg.locator(s).first.bounding_box() for s in ("#run-view .svhead", "#run-view .cmdbar", "#run-view th.mh"))
    self.assertLess(abs(bar["y"] - (head["y"] + head["height"])), 2, (head, bar))
    self.assertLess(th["y"], head["y"])  # (scrolled away with the table)

  def test_c_bands(self):
    """At 1024 a column would be narrower than 110px: beverin in a band, daint-alps and jureca in the next (its heading), each
    with the same rows; the window wider: one table again, narrower: the bands again."""
    pg = self.at(1024)
    page_modules(pg)
    two = [[[["beverin", 4]], ["gpu/mi300", "gpu/mi200", "cpu/mi300", "cpu/mi200"]],
           [[["daint-alps", 2], ["jureca", 2]], ["hopper", "grace", "a100", "epyc7742"]]]
    self.assertEqual(self.heads(pg), two)
    expect(pg.locator("#run-view .bandh")).to_have_text(["daint-alps · jureca"])
    slugs = pg.locator("#run-view .mband table.fit").evaluate_all("ts => ts.map(t => [...t.querySelectorAll('input[data-ptsel]')].map(i => i.dataset.ptsel))")
    self.assertEqual(len(slugs[0]), 4)
    self.assertEqual(slugs[0], slugs[1])
    self.assertGreaterEqual(min(pg.locator("#run-view th.eh").evaluate_all("hs => hs.map(h => h.getBoundingClientRect().width)")), 110)
    # (the bands bandsOf gives for the room the second has, the widest)
    room = pg.locator("#run-view .mband").nth(1).locator("th.eh").evaluate_all("hs => hs.reduce((a, h) => a + h.getBoundingClientRect().width, 0)")
    self.assertEqual(pg.evaluate("([ts, room]) => shipyard.bandsOf(ts, room)", [ALL, room]), [BEV, DAINT + JURECA])
    expect(pg.locator("#run-view .mband table.fit[data-nosort]")).to_have_count(2)  # (sorted, a band's rows would not line up)
    self.assertTrue(pg.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
    pg.set_viewport_size({"width": 1440, "height": 900})
    expect(pg.locator("#run-view .mband table.fit")).to_have_count(1)
    expect(pg.locator("#run-view .bandh")).to_have_count(0)
    pg.set_viewport_size({"width": 1024, "height": 900})
    expect(pg.locator("#run-view .mband table.fit")).to_have_count(2)
    self.assertEqual(self.heads(pg), two)
    # (a point chosen in one band: in the other too)
    pg.locator("#run-view .mband").nth(1).locator("input[data-ptsel]").first.check()
    expect(pg.locator("#run-view .mband").first.locator("input[data-ptsel]").first).to_be_checked()

  def test_d_others_wrap(self):
    """At 1280 (columns of 111px) a cell's '3 others (2 under way) ▸' wraps within it, not over the next cell; opened at
    1024, its runs wrap within their band."""
    def more(d):
      eight(d)
      first = d["runs"][0]
      d["runs"][1:1] = [dict(json.loads(json.dumps(first)), run=dict(first["run"], id=9100 + i, rep=i + 2)) for i in range(3)]
      d["runs"][1]["run"].update(state="completed", metrics={f"metric_{k}": 1.2345 for k in range(10)})  # (its values: long)
    self.viewport = {"width": 1280, "height": 900}
    pg = self.open(f"#/runs/{self.name}/runs", wait="#run-view table.runs.fit th.eh",
                   setup=lambda p: patched(p, re.compile(rf"/api/study/{self.name}(\?|$)"), more))
    b = pg.locator("#run-view td [data-older]").first
    expect(b).to_contain_text("3 others (2 under way)")
    self.assertTrue(b.evaluate("""b => { const td = b.closest('td'), r = b.getBoundingClientRect();
      return r.right <= td.getBoundingClientRect().right + 0.5 && td.scrollWidth <= td.clientWidth && b.getClientRects().length >= 1 && r.height > 20; }"""))
    # (opened at 1024, in beverin's band: its runs wrap within the band, nothing sideways)
    pg.set_viewport_size({"width": 1024, "height": 900})
    expect(pg.locator("#run-view .mband table.fit")).to_have_count(2)
    pg.locator("#run-view td [data-older]").first.click()
    band = pg.locator("#run-view .mband:has(tr.older)")
    expect(band.locator('tr.older tr[data-rid="9100"]')).to_contain_text("metric_9=1.2345")
    self.assertTrue(band.evaluate("b => b.scrollWidth <= b.clientWidth"), band.evaluate("b => [b.scrollWidth, b.clientWidth]"))

  def test_e_gone_wraps(self):
    """At 1024 the runs no longer in the study wrap within the page too: their box does not scroll sideways."""
    def gone(d):
      eight(d)
      d["gone"] = [dict(json.loads(json.dumps(d["runs"][2])), run=dict(d["runs"][2]["run"] or {}, id=9200, state="completed"),
                        gone="its point is not one of the study's now (what varies, or how its runs are made, changed)")]
    self.viewport = {"width": 1024, "height": 900}
    pg = self.open(f"#/runs/{self.name}/runs", wait="#run-view table.runs.gone",
                   setup=lambda p: patched(p, re.compile(rf"/api/study/{self.name}(\?|$)"), gone))
    box = pg.locator("#run-view .mband:has(table.gone)")
    expect(box.locator('tr[data-rid="9200"]')).to_contain_text("its point is not one of the study's now")
    self.assertTrue(box.evaluate("b => b.scrollWidth <= b.clientWidth"), box.evaluate("b => [b.scrollWidth, b.clientWidth]"))


if __name__ == "__main__":
  unittest.main()
