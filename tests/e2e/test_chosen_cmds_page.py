"""Run…, Try… and Never run… of the chosen on Runs (runs/cmdbar.js, runs/dialogs.js, runs/never.js): Run… opens with a box
in each cell, exactly the chosen to run ticked (a point's or a machine's box ticks all of its), and submits those cells only,
not the points × machines around them; Try… ticks their points and machines, of those the chosen cells only (a box: or all);
Never run… of many: a rule per machine drafted to catch the chosen there only, what each catches as typed, one wrong said at
it, a rule left out by ✕, saved in one version."""

import re
import tomllib
import unittest

from tests.e2e import test_chosen_page as ch
from tests.e2e.base import PageTest, expect
from tests.unit.test_never import A100, CPU, JOB, P1, P32, P64, QOS_RULE, STUDY

P2 = ch.P2
SIZE = 'size == "64x64x64x128"'


class ChosenCmdsPageTest(PageTest):
  """cc: as ch (test_chosen_page): 4 points on two environments, a100's nodes >= 32 never run; runs put in as they ended: cpu
  n=1 completed, a100 n=1 failed, cpu n=2 timed out, a100 n=32 refused by sbatch; the rest to run."""
  name = "cc"
  put = classmethod(ch.ChosenPageTest.put.__func__)
  cell = ch.ChosenPageTest.cell

  @classmethod
  def prepare(cls, sb):
    p = sb.cfg_dir / "machines/local.toml"
    p.write_text(p.read_text() + "[machines.local.envs.gpu]\n")
    sb.add_study(cls.name, STUDY.format(cls.name, "", QOS_RULE), JOB)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.ids = {k: cls.put(*k) for k in [(CPU, P1, "completed"), (A100, P1, "failed"), (CPU, P2, "timeout"), (A100, P32, "submission failed")]}
    except BaseException:
      cls.tearDownClass()
      raise

  def page(self):
    return self.open(f"#/runs/{self.name}/runs", wait="#run-view table.runs.fit")

  def btn(self, pg, cmd):
    return pg.locator(f'#run-view .cmdbar [data-cmd="{cmd}"]')

  def pick(self, pg, *cells):
    for t, p in cells:
      self.cell(pg, t, p).locator("input[data-csel]").click()

  def batch_cells(self, bid):
    d = self.sb.get(f"/api/study/{self.name}")
    return sorted((r["target"], r["point"]) for r in d["runs"] if r["run"] and r["run"]["batch"] == bid)

  def anyway(self, pg):
    nv = pg.locator("dialog.ask", has_text="Not verified")
    expect(nv).to_be_visible()
    nv.locator('button[value="anyway"]').click()

  def test_a_run_exactly_the_cells(self):
    """cpu's n=2 (timed out) and a100's n=1 (failed) chosen: Run… ticks those two cells only (not a100's n=2, to run, in the
    rectangle around them); n=2's box ticks its cells, again none; submitted: a Run of those two, nothing else."""
    pg = self.page()
    self.pick(pg, (CPU, P2), (A100, P1))
    expect(self.btn(pg, "run")).to_have_text("Run…2")
    expect(self.btn(pg, "run")).to_have_attribute("title", re.compile(r"^Run the 2 chosen cells to run: the Run dialog, exactly those ticked"))
    sent = []
    pg.on("request", lambda r: r.url.endswith("/submit") and sent.append(r.post_data_json))
    self.btn(pg, "run").click()
    dl = pg.locator("dialog.ask", has_text="Shared data")
    expect(dl).to_contain_text("Exactly the cells ticked: the 2 chosen to run")
    ticked = lambda: sorted(tuple(x) for x in dl.locator("[data-rcell]:checked").evaluate_all("xs => xs.map(x => [x.dataset.rct, x.dataset.rcp])"))
    self.assertEqual(ticked(), sorted([(CPU, P2), (A100, P1)]))
    expect(dl.locator("[data-rsum]")).to_have_text("2 runs")
    row = dl.locator(f'[data-rpt="{P2}"]')
    self.assertTrue(row.evaluate("e => e.indeterminate"))
    row.click()
    expect(dl.locator("[data-rsum]")).to_have_text("3 runs")
    self.assertEqual(ticked(), sorted([(CPU, P2), (A100, P1), (A100, P2)]))
    row.click()
    self.assertEqual(ticked(), [(A100, P1)])
    expect(dl.locator("[data-rsum]")).to_have_text("1 run")
    dl.locator(f'[data-rcell][data-rct="{CPU}"][data-rcp="{P2}"]').check()
    expect(dl.locator("[data-rgo]")).to_have_text("Run 2")
    expect(dl.locator(f'[data-rcell][data-rct="{A100}"][data-rcp="{P64}"]')).to_be_disabled()  # (never run)
    dl.locator("[data-rgo]").click()
    self.anyway(pg)
    expect(pg.locator("#toasts")).to_contain_text("2 run(s) queued")
    self.assertEqual(sorted(tuple(c) for c in sent[0]["cells"]), sorted([(CPU, P2), (A100, P1)]))
    self.assertNotIn("points", sent[0])
    self.assertEqual(self.batch_cells(self.sb.get(f"/api/study/{self.name}")["batches"][0]["id"]), sorted([(CPU, P2), (A100, P1)]))

  def test_b_try_exactly_the_cells(self):
    """cpu's n=1 and a100's n=2 chosen: Try… ticks n=1 and n=2, both machines, of those the 2 chosen only (2 runs, not 4);
    the box off: all 4, on again: 2; tried: those two."""
    pg = self.page()
    self.pick(pg, (CPU, P1), (A100, P2))
    expect(self.btn(pg, "try")).to_have_text("Try…2")
    self.btn(pg, "try").click()
    dl = pg.locator("dialog.ask", has_text="One run of each")
    self.assertEqual(sorted(dl.locator("[data-tpt]:checked").evaluate_all("xs => xs.map(x => x.dataset.tpt)")), sorted([P1, P2]))
    self.assertEqual(sorted(dl.locator("[data-ton]:checked").evaluate_all("xs => xs.map(x => x.dataset.ton)")), sorted([CPU, A100]))
    only = dl.locator("[data-tonly]")
    expect(only).to_be_checked()
    expect(dl.locator("label.askopt:has([data-tonly])")).to_contain_text("only the 2 chosen cells of these")
    expect(dl.locator("[data-tsum]")).to_have_text("2 runs")
    only.uncheck()
    expect(dl.locator("[data-tsum]")).to_have_text("4 runs")
    only.check()
    expect(dl.locator("[data-tsum]")).to_have_text("2 runs")
    dl.locator(f'[data-ton="{A100}"]').uncheck()
    expect(dl.locator("[data-tsum]")).to_have_text("1 run")
    dl.locator(f'[data-ton="{A100}"]').check()
    before = {b["id"] for b in self.sb.get(f"/api/study/{self.name}")["batches"]}
    dl.locator("[data-tgo]").click()
    self.anyway(pg)
    expect(pg.locator("#toasts")).to_contain_text("2 run(s) queued")
    b = next(x for x in self.sb.get(f"/api/study/{self.name}")["batches"] if x["id"] not in before)
    self.assertEqual(b["kind"], "try")
    self.assertEqual(self.batch_cells(b["id"]), sorted([(CPU, P1), (A100, P2)]))

  def test_c_never_run_of_many(self):
    """cpu's n=32 and n=64 and a100's n=2 chosen, and a100's n=32 (never run already: left out): a rule per machine, cpu's
    nodes in [32, 64], a100's its n=2; what each catches, together all 3; one wrong: said at it, Save off; a100's left out by
    ✕: Save, one rule more in study.toml, cpu's 32 and 64 never run."""
    f = self.sb.studies / self.name / "study.toml"
    was = f.read_text()
    pg = self.page()
    self.pick(pg, (CPU, P32), (CPU, P64), (A100, P2), (A100, P32))
    expect(self.btn(pg, "never")).to_be_enabled()
    expect(self.btn(pg, "never")).to_have_text("Never run…3")
    self.btn(pg, "never").click()
    dl = pg.locator("dialog.ask", has_text="Never run: 3 points on their machines")
    rules = dl.locator(".nvrule")
    expect(rules).to_have_count(2)
    self.assertEqual([r.locator('[data-nv="machine"]').input_value() for r in rules.all()], [CPU, A100])
    self.assertEqual([r.locator('[data-nv="when"]').input_value() for r in rules.all()], [f"nodes in [32, 64] and {SIZE}", f"nodes == 2 and {SIZE}"])
    expect(rules.nth(0).locator("[data-nvsays]")).to_have_text(re.compile(r"^It catches 2 of the 8 points on their machines"))
    expect(rules.nth(1).locator("[data-nvsays]")).to_have_text(re.compile(r"^It catches 1 of the 8 points on their machines"))
    expect(dl.locator("[data-nvall]")).to_have_text("Together they catch 3 of the 8 points on their machines; all 3 chosen.")
    expect(dl.locator(".bleft")).to_have_text("Left out: 1 of the 4 chosen: 1 never run already")
    expect(dl.locator("[data-nvgo]")).to_have_text("Save 2 rules")
    rules.nth(1).locator('[data-nv="when"]').fill("nodez > 1")
    expect(rules.nth(1).locator("[data-nverr]")).to_contain_text("nodez")
    expect(dl.locator("[data-nvgo]")).to_be_disabled()
    rules.nth(1).locator("[data-nvrm]").click()
    expect(rules).to_have_count(1)
    expect(dl.locator("[data-nvgo]")).to_have_text("Save")
    expect(dl.locator("[data-nvgo]")).to_be_enabled()
    expect(dl.locator("[data-nvall]")).to_have_text("2 of the 3 chosen (the others not).")
    rules.nth(0).locator('[data-nv="when"]').fill("nodes >= 32")
    rules.nth(0).locator('[data-nv="why"]').fill("too many nodes")
    expect(rules.nth(0).locator("[data-nvsays]")).to_have_text(re.compile(r"^It catches 2 of the 8"))
    dl.locator("[data-nvgo]").click()
    expect(pg.locator("#toasts")).to_contain_text("Never run: 2 points left out by Try and Run (1 rule)")
    self.assertTrue(f.read_text().startswith(was))
    self.assertEqual(tomllib.loads(f.read_text())["never"][1:], [{"machine": CPU, "when": "nodes >= 32", "why": "too many nodes"}])
    expect(self.cell(pg, CPU, P64).locator(".badge").first).to_have_text("never run")
    expect(self.cell(pg, CPU, P32).locator(".badge").first).to_have_text("never run")


if __name__ == "__main__":
  unittest.main()
