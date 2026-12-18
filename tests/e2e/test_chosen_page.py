"""Runs and cells chosen on Runs (runs/chosen.js): by their ticks (a cell's, a row's, a column's, all of them; Shift: a
rectangle), a click on a cell not run, Ctrl-click on one that ran (a plain click opens its run's tab); a chosen cell keeps the
run it showed (a newer one shown later: said, chosen by a click); runs of a cell's others by theirs; kept through a reload, a
tab and another study, not cleared by Escape (by clear); those deleted dropped, said once. What the bar's buttons then act on."""

import json
import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules
from tests.unit.test_never import A100, CPU, JOB, P1, P32, P64, QOS_RULE, STUDY
from tests.unit.test_refused import QOS

P2 = "nodes=1x1x1x2_size=64x64x64x128"


class ChosenPageTest(PageTest):
  """ch: 4 points on two environments (cpu: local%default, a100: local%gpu), a100's nodes >= 32 never run; runs put in as they
  ended: a cell each that completed, failed, timed out, sbatch refused; the rest to run, one never run."""
  name = "ch"

  @classmethod
  def prepare(cls, sb):
    p = sb.cfg_dir / "machines/local.toml"
    p.write_text(p.read_text() + "[machines.local.envs.gpu]\n")
    sb.add_study(cls.name, STUDY.format(cls.name, "", QOS_RULE), JOB)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.ids = {k: cls.put(*k) for k in [(CPU, P1, "completed"), (A100, P1, "failed"), (A100, P32, "submission failed"), (CPU, P2, "timeout")]}
    except BaseException:
      cls.tearDownClass()
      raise

  @classmethod
  def put(cls, target, slug, state):
    """A run of slug on target that ended so (the newest last): its id."""
    y = cls.sb.yard()
    try:
      r = next(x for x in y.runs_of(y.study(cls.name))[0] if x["point"]["slug"] == slug and x["target"] == target)
      p = r["point"]
      return y.x("INSERT INTO runs (study, target, pkey, rep, slug, point, points, variant, state, error, queued, started, finished) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, 1, 2, 3)",
                 (cls.name, target, p["key"], slug, json.dumps(p["values"]), json.dumps([{"slug": x["slug"], "values": x["values"]} for x in p["subs"]]),
                  r["instance"], state, QOS if state == "submission failed" else None))[0]
    finally:
      y.db.close()

  def page(self):
    return self.open(f"#/runs/{self.name}/runs", wait="#run-view table.runs.fit")

  def cell(self, pg, target, slug):
    return pg.locator(f'#run-view td[data-ct="{target}"][data-cp="{slug}"]')

  def said(self, pg):
    return pg.locator("#run-view .cmdbar .said")

  def chosen(self, pg):
    """The cells chosen: [(target, point)], as the table marks them."""
    return sorted(tuple(x) for x in pg.locator("#run-view td.chosen").evaluate_all("ts => ts.map(t => [t.dataset.ct, t.dataset.cp])"))

  def acted_on(self, pg):
    """The runs (ids) the bar's buttons act on now (runIn), and the cells whose runs to run Run… does ([target, point])."""
    page_modules(pg)
    return pg.evaluate("""() => { const d = shipyard.app.runData, of = d.runs.filter(shipyard.runIn);
      return [of.filter(r => r.run).map(r => r.run.id), [...new Set(of.filter(shipyard.toRun).map(r => r.target + ' ' + (r.point ?? r.slug)))].sort()]; }""")

  def test_a_by_ticks_and_clicks(self):
    """A cell's tick, a click on one to run or never run (no tab opens); all (the corner), a row, a column, each ticked when all
    its cells are, indeterminate when some; Shift: the rectangle from the last cell; Ctrl-click on a cell that ran chooses it,
    a plain click opens its tab."""
    pg = self.page()
    hash_, done = pg.evaluate("location.hash"), self.ids[(CPU, P1, "completed")]
    expect(self.said(pg)).to_have_text(re.compile(r"^Nothing chosen: tick cells or runs"))
    self.cell(pg, CPU, P1).locator("input[data-csel]").click()
    expect(self.cell(pg, CPU, P1)).to_have_attribute("aria-selected", "true")
    expect(self.said(pg)).to_have_text("1 chosen: 1 completed · clear")
    expect(pg.locator("#run-view .cmdbar")).to_have_class(re.compile(r"\bon\b"))
    self.cell(pg, CPU, P32).click(position={"x": 3, "y": 3})
    self.cell(pg, A100, P64).click(position={"x": 3, "y": 3})
    expect(self.said(pg)).to_have_text("3 chosen: 1 completed · 1 to run · 1 never run · clear")
    self.assertEqual(pg.evaluate("location.hash"), hash_)  # (nothing to open)
    self.assertEqual(self.acted_on(pg), [[done], sorted([f"{CPU} {P1}", f"{CPU} {P32}"])])  # (n=1 short of its repeats there; never run: none)
    self.cell(pg, A100, P64).click(position={"x": 3, "y": 3})  # (again: not chosen)
    expect(self.cell(pg, A100, P64)).to_have_attribute("aria-selected", "false")
    every = pg.locator("#run-view input[data-ptsel-all]")
    self.assertTrue(every.evaluate("e => e.indeterminate && !e.checked"))
    every.click()
    expect(pg.locator("#run-view td.chosen")).to_have_count(8)
    expect(self.said(pg)).to_have_text("8 chosen: 1 completed · 1 failed · 1 timeout · 1 submission failed · 3 to run · 1 never run · clear")
    expect(every).to_be_checked()
    pg.locator('#run-view [data-run="clearsel"]').click()
    expect(pg.locator("#run-view td.chosen")).to_have_count(0)
    pg.locator(f'#run-view input[data-ptsel="{P1}"]').click()
    self.assertEqual(self.chosen(pg), [(CPU, P1), (A100, P1)])
    expect(pg.locator(f'#run-view input[data-ptsel="{P1}"]')).to_be_checked()
    col = pg.locator(f'#run-view input[data-colsel="{A100}"]')
    self.assertTrue(col.evaluate("e => e.indeterminate"))
    col.click()
    expect(col).to_be_checked()
    self.assertEqual(self.chosen(pg), sorted([(CPU, P1), (A100, P1), (A100, P2), (A100, P32), (A100, P64)]))
    pg.locator('#run-view [data-run="clearsel"]').click()
    self.cell(pg, CPU, P1).locator("input[data-csel]").click()
    self.cell(pg, A100, P32).locator("input[data-csel]").click(modifiers=["Shift"])
    self.assertEqual(self.chosen(pg), sorted((t, p) for t in (CPU, A100) for p in (P1, P2, P32)))
    timeout = self.ids[(CPU, P2, "timeout")]
    self.cell(pg, CPU, P2).click(position={"x": 3, "y": 3}, modifiers=["Control"])  # (one that ran: Ctrl-click, not chosen now)
    self.assertNotIn((CPU, P2), self.chosen(pg))
    self.assertNotIn(timeout, self.acted_on(pg)[0])
    self.assertEqual(pg.evaluate("location.hash"), hash_)
    self.cell(pg, CPU, P2).click(position={"x": 3, "y": 3}, modifiers=["Control"])
    self.assertIn(timeout, self.acted_on(pg)[0])
    self.cell(pg, CPU, P1).click(position={"x": 3, "y": 3})  # (a plain click: its run's tab)
    expect(pg).to_have_url(re.compile(rf"#/runs/{self.name}/run/{done}"))

  def test_b_kept_till_cleared(self):
    """Through a reload, another tab of the study, another study and back; Escape clears nothing; clear does, for a reload too."""
    pg = self.page()
    self.cell(pg, CPU, P32).click(position={"x": 3, "y": 3})
    self.cell(pg, A100, P1).locator("input[data-csel]").click()
    want = sorted([(CPU, P32), (A100, P1)])
    self.assertEqual(self.chosen(pg), want)
    pg.reload()
    pg.wait_for_selector("#run-view table.runs.fit")
    self.assertEqual(self.chosen(pg), want)
    expect(self.said(pg)).to_have_text("2 chosen: 1 failed · 1 to run · clear")
    pg.locator("#run-view table.runs.fit").first.click(position={"x": 2, "y": 2})
    pg.keyboard.press("Escape")
    self.assertEqual(self.chosen(pg), want)
    pg.locator('#run-view [data-rtab="overview"]').click()
    expect(pg.locator("#ov")).to_be_visible()
    pg.locator('#run-view [data-rtab="runs"]').click()
    self.assertEqual(self.chosen(pg), want)
    pg.evaluate("location.hash = '#/runs/demo/runs'")
    expect(pg.locator('#run-view .svhead h3')).to_contain_text("demo")
    expect(pg.locator("#run-view td.chosen")).to_have_count(0)  # (its own: none)
    pg.evaluate(f"location.hash = '#/runs/{self.name}/runs'")
    expect(pg.locator("#run-view td.chosen")).to_have_count(2)
    pg.locator('#run-view [data-run="clearsel"]').click()
    pg.reload()
    pg.wait_for_selector("#run-view table.runs.fit")
    expect(self.said(pg)).to_have_text(re.compile(r"^Nothing chosen"))

  def test_c_a_cell_keeps_its_run(self):
    """Chosen with the run it showed (a100 n=1: the one that failed); a newer one shown there (completed, it counts): the bar
    says so, the buttons still act on that one; 'choose that': on the newer one."""
    pg = self.page()
    failed = self.ids[(A100, P1, "failed")]
    self.cell(pg, A100, P1).locator("input[data-csel]").click()
    self.assertEqual(self.acted_on(pg)[0], [failed])
    newer = self.put(A100, P1, "completed")
    with pg.expect_response(re.compile(rf"/api/study/{self.name}\?")):
      pg.locator('#run-view .svhead [data-run="poll"]').click()
    expect(self.cell(pg, A100, P1)).to_have_attribute("data-rid", str(newer))
    expect(self.cell(pg, A100, P1)).to_have_class(re.compile(r"\bchosen\b"))
    expect(self.said(pg)).to_have_text("1 chosen: 1 failed · clear · 1 chosen cell now shows a newer run · choose that")
    self.assertEqual(self.acted_on(pg)[0], [failed])
    pg.locator('#run-view [data-run="choosenewer"]').click()
    expect(self.said(pg)).to_have_text("1 chosen: 1 completed · clear")
    self.assertEqual(self.acted_on(pg)[0], [newer])

  def test_d_runs_by_theirs_gone_once(self):
    """A run of a cell's others by its tick (a row of them, marked); one deleted meanwhile: dropped, said once."""
    pg = self.page()
    failed = self.ids[(A100, P1, "failed")]
    self.cell(pg, A100, P1).locator("button[data-older]").click()
    tick = pg.locator(f'#run-view tr.older input[data-rsel="{failed}"]')
    tick.click()
    expect(pg.locator(f'#run-view tr.older tr.rc[data-rid="{failed}"]')).to_have_class(re.compile(r"\bchosen\b"))
    self.cell(pg, CPU, P2).locator("input[data-csel]").click()
    expect(self.said(pg)).to_have_text("2 chosen: 1 failed · 1 timeout · clear")
    self.sb.post(f"/api/study/{self.name}/runs", {"delete": [failed], "there": False, "runs": []})
    pg.locator('#run-view .svhead [data-run="poll"]').click()
    expect(pg.locator("#toasts")).to_contain_text("1 chosen is gone: deleted, or no longer in the study")
    expect(self.said(pg)).to_have_text("1 chosen: 1 timeout · clear")
    pg.reload()
    pg.wait_for_selector("#run-view table.runs.fit")
    expect(self.said(pg)).to_have_text("1 chosen: 1 timeout · clear")
    expect(pg.locator("#toasts")).not_to_contain_text("chosen is gone")  # (once)


if __name__ == "__main__":
  unittest.main()
