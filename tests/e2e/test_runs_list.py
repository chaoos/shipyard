"""Runs as a list and back (runs/list.js): Matrix | List above the runs, the choice in the URL (as=list) and kept in this
browser; a row per point on a machine, grouped by point (folded by its ▾); the same ticks as the matrix's (a row's, a point's,
all, Shift a range in the list's order, a click on one not run, Ctrl-click on one that ran; a run of the others by its own)
and the same bar; the chosen kept across matrix and list."""

import re
import unittest

from tests.e2e import test_chosen_page as ch
from tests.e2e.base import PageTest, expect, page_modules
from tests.unit.test_never import A100, CPU, JOB, P1, P32, P64, QOS_RULE, STUDY

P2 = ch.P2


class RunsListPageTest(PageTest):
  """rl: as ch (test_chosen_page): 4 points on two environments, a100's nodes >= 32 never run; runs put in as they ended: cpu
  n=1 completed, a100 n=1 failed, then completed (one other), cpu n=2 timed out; the rest to run."""
  name = "rl"
  put = classmethod(ch.ChosenPageTest.put.__func__)
  said = ch.ChosenPageTest.said

  @classmethod
  def prepare(cls, sb):
    p = sb.cfg_dir / "machines/local.toml"
    p.write_text(p.read_text() + "[machines.local.envs.gpu]\n")
    sb.add_study(cls.name, STUDY.format(cls.name, "", QOS_RULE), JOB)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.ids = {k: cls.put(*k) for k in [(CPU, P1, "completed"), (A100, P1, "failed"), (A100, P1, "completed"), (CPU, P2, "timeout")]}
    except BaseException:
      cls.tearDownClass()
      raise

  def page(self, q=""):
    return self.open(f"#/runs/{self.name}/runs{q}", wait="#run-view #rt table.runs")

  def row(self, pg, target, slug):
    return pg.locator(f'#run-view table.runlist tr[data-ct="{target}"][data-cp="{slug}"]')

  def chosen(self, pg):
    """The cells chosen: [(target, point)], as the list or the matrix marks them."""
    return sorted(tuple(x) for x in pg.locator("#run-view :is(td, tr)[data-ct].chosen").evaluate_all("ts => ts.map(t => [t.dataset.ct, t.dataset.cp])"))

  def as_(self, pg, which):
    pg.locator(f'#run-view .asseg [data-runsas="{which}"]').click()
    expect(pg.locator("#run-view #rt table.runs.runlist" if which == "list" else "#run-view #rt table.runs.fit").first).to_be_visible()

  def test_a_list_and_back(self):
    """List: a group row per point, a row per machine (state, run, never run's why, to run), in the URL; Matrix: back; the
    choice kept in this browser (a link without as= opens it so, the URL then says it); the URL's own first."""
    pg = self.page()
    seg = pg.locator("#run-view .batchbar .asseg button")
    expect(seg).to_have_text(["Matrix", "List"])
    expect(seg.first).to_have_attribute("aria-pressed", "true")
    self.as_(pg, "list")
    expect(pg).to_have_url(re.compile(rf"#/runs/{self.name}/runs\?as=list$"))
    expect(seg.nth(1)).to_have_class("on")
    expect(pg.locator("#run-view table.runlist tr.grp")).to_have_count(4)
    expect(pg.locator("#run-view table.runlist tr[data-ct]")).to_have_count(8)
    expect(pg.locator("#run-view table.runlist tr.grp").first).to_contain_text("2 completed")
    done = self.row(pg, A100, P1)
    expect(done).to_have_attribute("data-rid", str(self.ids[(A100, P1, "completed")]))
    expect(done.locator("td.st")).to_have_text(re.compile(r"^completed"))
    expect(done.locator("td.oth")).to_have_text("1 other ▸")
    expect(self.row(pg, A100, P64)).to_have_class(re.compile(r"\bnvr\b"))
    expect(self.row(pg, A100, P64)).to_contain_text("QOSMaxNodePerJobLimit")
    expect(self.row(pg, CPU, P32).locator("td.st")).to_have_text("to run")
    pg.reload()
    pg.wait_for_selector("#run-view table.runlist")
    self.as_(pg, "matrix")
    expect(pg).to_have_url(re.compile(rf"#/runs/{self.name}/runs$"))
    expect(pg.locator("#run-view table.runlist")).to_have_count(0)
    self.as_(pg, "list")
    pg.evaluate(f"location.hash = '#/runs/{self.name}'")
    expect(pg.locator("#ov")).to_be_visible()
    pg.locator('#run-view [data-rtab="runs"]').click()  # (Runs again: as left)
    expect(pg.locator("#run-view table.runlist")).to_be_visible()
    expect(pg).to_have_url(re.compile(r"\?as=list$"))
    pg2 = self.open(f"#/runs/{self.name}/runs?as=list", wait="#run-view table.runlist")  # (another browser: the URL's)
    pg2.locator('#run-view [data-runsas="matrix"]').click()
    pg2.goto(self.url + f"/#/runs/{self.name}/runs")
    pg2.wait_for_selector("#run-view table.runs.fit")  # (none in the URL: as chosen last there)
    pg2.goto(self.url + f"/#/runs/{self.name}/runs?as=list")
    pg2.wait_for_selector("#run-view table.runlist")
    pg.goto(self.url + f"/#/runs/{self.name}/runs?batch=1")  # (none in the URL: the list, as chosen last here; then said)
    pg.wait_for_selector("#run-view table.runlist")
    expect(pg).to_have_url(re.compile(r"\?as=list&batch=1$"))

  def test_b_ticks_as_the_matrix(self):
    """A row's tick, a click on one not run (no tab), Ctrl-click on one that ran, a point's tick, Shift: the rows between in the
    list's order; the bar says them; the matrix has them chosen too, and back; a plain click opens the run's tab."""
    pg = self.page("?as=list")
    hash_ = pg.evaluate("location.hash")
    self.row(pg, CPU, P1).locator("input[data-csel]").click()
    expect(self.row(pg, CPU, P1)).to_have_attribute("aria-selected", "true")
    expect(self.said(pg)).to_have_text("1 chosen: 1 completed · clear")
    self.row(pg, CPU, P32).locator("td.mach").click()
    self.row(pg, A100, P64).locator("td.mach").click()
    expect(self.said(pg)).to_have_text("3 chosen: 1 completed · 1 to run · 1 never run · clear")
    self.assertEqual(pg.evaluate("location.hash"), hash_)
    self.row(pg, CPU, P2).locator("td.mach").click(modifiers=["Control"])
    self.assertIn((CPU, P2), self.chosen(pg))
    self.assertEqual(pg.evaluate("location.hash"), hash_)
    want = sorted([(CPU, P1), (CPU, P2), (CPU, P32), (A100, P64)])
    self.assertEqual(self.chosen(pg), want)
    self.as_(pg, "matrix")
    self.assertEqual(self.chosen(pg), want)
    expect(self.said(pg)).to_have_text("4 chosen: 1 completed · 1 timeout · 1 to run · 1 never run · clear")
    self.as_(pg, "list")
    pg.locator('#run-view [data-run="clearsel"]').click()
    pg.locator(f'#run-view table.runlist input[data-ptsel="{P2}"]').click()
    self.assertEqual(self.chosen(pg), sorted([(CPU, P2), (A100, P2)]))
    expect(pg.locator(f'#run-view table.runlist input[data-ptsel="{P2}"]')).to_be_checked()
    self.assertTrue(pg.locator("#run-view table.runlist input[data-ptsel-all]").evaluate("e => e.indeterminate"))
    pg.locator('#run-view [data-run="clearsel"]').click()
    self.row(pg, A100, P1).locator("input[data-csel]").click()  # (order: P1, P2, P32, P64 as the plan has them)
    order = pg.locator("#run-view table.runlist tr[data-ct]").evaluate_all("ts => ts.map(t => [t.dataset.ct, t.dataset.cp])")
    i = order.index([A100, P1])
    self.row(pg, *order[i + 3]).locator("input[data-csel]").click(modifiers=["Shift"])
    self.assertEqual(self.chosen(pg), sorted(tuple(x) for x in order[i:i + 4]))
    done = self.ids[(CPU, P1, "completed")]
    self.row(pg, CPU, P1).locator("td.mach").click()  # (a plain click on one that ran: its tab)
    expect(pg).to_have_url(re.compile(rf"#/runs/{self.name}/run/{done}"))

  def test_c_folded_and_others(self):
    """A point's ▾ folds its rows (how many of it chosen said), ▸ shows them; a cell's others below it, a row each with why it is
    not shown, chosen by its tick; the bar's commands act on the chosen of the list."""
    pg = self.page("?as=list")
    failed, newer = self.ids[(A100, P1, "failed")], self.ids[(A100, P1, "completed")]
    self.row(pg, A100, P1).locator("button[data-older]").click()
    sub = pg.locator(f'#run-view table.runlist tr.lsub[data-rid="{failed}"]')
    expect(sub).to_contain_text("not shown: failed")
    sub.locator(f'input[data-rsel="{failed}"]').click()
    expect(sub).to_have_class(re.compile(r"\bchosen\b"))
    self.row(pg, CPU, P1).locator("input[data-csel]").click()
    expect(self.said(pg)).to_have_text("2 chosen: 1 completed · 1 failed · clear")
    page_modules(pg)
    self.assertEqual(sorted(pg.evaluate("() => shipyard.app.runData.runs.filter(shipyard.runIn).filter(r => r.run).map(r => r.run.id)")),
                     sorted([failed, self.ids[(CPU, P1, "completed")]]))
    self.assertNotIn(newer, pg.evaluate("() => shipyard.app.runData.runs.filter(shipyard.runIn).filter(r => r.run).map(r => r.run.id)"))
    fold = pg.locator(f'#run-view table.runlist [data-lfold="{P1}"]')
    fold.click()
    expect(fold).to_have_attribute("aria-expanded", "false")
    expect(self.row(pg, CPU, P1)).to_have_count(0)
    expect(pg.locator("#run-view table.runlist tr.grp").first).to_contain_text("· 2 chosen")
    expect(self.said(pg)).to_have_text("2 chosen: 1 completed · 1 failed · clear")
    fold.click()
    expect(self.row(pg, CPU, P1)).to_have_class(re.compile(r"\bchosen\b"))


if __name__ == "__main__":
  unittest.main()
