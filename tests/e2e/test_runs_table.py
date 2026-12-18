"""The table of a study's runs: a row per point, a cell the run there that counts (else the newest), how many count and the
others, opened below the row (Try twice with a change between, then Run…); Try again in a run's view; what a run is against the study
as it is now, there and in its cell."""

import re
import unittest

from tests.e2e.base import PageTest, expect
from tests.e2e.test_study_try import TARGET, TryMixin, try_study


class RunsTableTest(TryMixin, PageTest):
  """rt, 2 repeats of 2 points: n=1 tried, its job script changed (the run outdated), tried again."""
  name = "rt"

  @classmethod
  def prepare(cls, sb):
    sb.add_study(cls.name, try_study(cls.name).replace('script = "job.sh"', 'script = "job.sh"\n    repeats = 2'))

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      self = cls("test_a_the_newest_and_the_older")
      self.submit_try("n=1")
      cls.old = self.wait_state("n=1", ("completed",))["id"]
      job = cls.sb.studies / cls.name / "job.sh"
      job.write_text(job.read_text() + "# changed\n")
      self.submit_try("n=1")
      cls.new = self.wait_state("n=1", ("completed",), also=lambda x: x["id"] != cls.old)["id"]
      cls.sb.post(f"/api/study/{cls.name}/verify", {})
      cls.sb.wait_for(lambda: cls.sb.get(f"/api/study/{cls.name}/verify")["ok"], 60, msg="verified")
    except BaseException:
      cls.tearDownClass()
      raise

  def runs(self, slug="n=1"):
    """[(id, its place)] of a point's runs, as they were submitted."""
    return [(r["run"]["id"], r["rep"]) for r in self.plan()["runs"] if r["slug"] == slug and r["run"]]

  def table(self, hash_="/runs"):  # (a run: its own tab)
    return self.open(f"#/runs/{self.name}{hash_}", wait="#run-detail #run-head" if hash_.startswith("/run/") else "#run-view td.rc")

  def cell(self, pg, slug="n=1"):
    return pg.locator(f'#run-view tr:has(> td > input[data-ptsel="{slug}"]) > td').last

  def test_a_the_newest_and_the_older(self):
    """A row per point; n=1: the second try, 1 of 2; n=2: to run. 1 other, by the keyboard: both, the one shown first, the
    other outdated, its Try named."""
    pg = self.open(f"#/runs/{self.name}", wait="#ov details.about")
    expect(pg.locator("#ov details.about > summary")).to_contain_text("4 runs (2 repeats)")
    pg.locator('[data-rtab="runs"]').click()
    expect(pg.locator("#run-view input[data-ptsel]")).to_have_count(2)
    cell = self.cell(pg)
    expect(cell).to_have_attribute("data-rid", str(self.new))
    expect(cell.locator(".badge")).to_have_text("completed")
    expect(cell.locator(".rcnt")).to_have_text(re.compile(r"^r1 · 1/2 · 1 other ▸$"))
    expect(self.cell(pg, "n=2").locator(".badge")).to_have_text("to run")
    expect(self.cell(pg, "n=2").locator(".rcnt")).to_have_text("0/2")
    older = cell.locator("[data-older]")
    expect(older).to_have_attribute("aria-expanded", "false")
    older.press("Enter")
    expect(older).to_have_attribute("aria-expanded", "true")
    expect(older).to_be_focused()
    expect(pg.locator("#run-detail")).to_have_count(0)  # (the run not opened)
    rows = pg.locator("#run-view tr.older tr[data-rid]")
    self.assertEqual([r.get_attribute("data-rid") for r in rows.all()], [str(self.new), str(self.old)])
    batch = {b["id"]: b for b in self.plan()["batches"]}
    for row, rid, name in ((rows.nth(0), self.new, "r1"), (rows.nth(1), self.old, f"#{self.old}")):
      expect(row.locator("a.rclink")).to_have_text(name)
      b = next(r["run"]["batch"] for r in self.plan()["runs"] if r["run"] and r["run"]["id"] == rid)
      self.assertEqual((batch[b]["kind"], batch[b]["counts"]), ("try", True))
      expect(row.locator("td").nth(2)).to_have_text(f"Try #{b}")  # (after its tick and its name)
      expect(row.locator("td").nth(2).locator("a")).to_have_attribute("href", f"#/runs/{self.name}/runs?batch={b}")
      expect(row).to_contain_text("time=0.5")
    expect(rows.nth(0).locator("[data-outdated]")).to_have_count(0)
    expect(rows.nth(1).locator("[data-outdated]")).to_have_text("outdated")
    expect(pg.locator("#run-view tr.older td[data-why]")).to_have_text(["shown", "outdated"])
    older.press("Enter")
    expect(pg.locator("#run-view tr.older")).to_have_count(0)

  def test_b_an_older_run_opened(self):
    """By its link: its own tab, its view says why it is outdated, marked among its point's runs; closed: the focus back on
    its link. By its route: its tab, marked among them; closed: the Runs tab, nothing opened there."""
    pg = self.table()
    self.cell(pg).locator("[data-older]").click()
    link = pg.locator(f'#run-view tr.older tr[data-rid="{self.old}"] a.rclink')
    link.press("Enter")
    expect(pg.locator("#run-head")).to_have_text(f"{TARGET} · n=1 · #{self.old}")
    self.assertEqual(pg.evaluate("[location.hash, history.state.n]"), [f"#/runs/{self.name}/run/{self.old}", 1])
    expect(pg.locator("#run-detail .runnow")).to_have_text("outdated the job script or its files changed (what changed)")
    expect(pg.locator("#run-detail .runhist")).to_have_text(re.compile("^queued .* · submitted .* · started .* · ended .* · copied back .*"))
    tab = pg.locator(f'#run-view .svhead [role=tablist] [data-rtab="run:{self.old}"]')
    expect(tab).to_have_attribute("aria-selected", "true")
    expect(pg.locator("#run-detail .ptruns tr.rc.sel")).to_have_attribute("data-rid", str(self.old))
    pg.keyboard.press("Escape")
    expect(link).to_be_focused()
    expect(tab).to_have_count(0)
    pg = self.table(f"/run/{self.old}")
    tab = pg.locator(f'#run-view .svhead [role=tablist] [data-rtab="run:{self.old}"]')
    expect(pg.locator(f'#run-detail .ptruns tr.sel[data-rid="{self.old}"]')).to_be_visible()
    expect(tab).to_have_attribute("aria-selected", "true")
    pg.keyboard.press("Escape")
    expect(tab).to_have_count(0)
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{self.name}/runs")
    expect(pg.locator("#run-view tr.older")).to_have_count(0)
    expect(pg.locator("#run-view td.rc.sel")).to_have_count(0)

  def test_c_sorted_with_its_row(self):
    """Sorted by a column: what is opened below a row stays below it."""
    pg = self.table()
    self.cell(pg).locator("[data-older]").click()
    order = lambda: pg.evaluate("""[...document.querySelector('#run-view table.runs').tBodies[0].rows]
      .map(tr => tr.className === 'older' ? 'older' : tr.querySelector('[data-ptsel]').dataset.ptsel)""")  # noqa: E731
    self.assertEqual(order(), ["n=1", "older", "n=2"])
    th = pg.locator("#run-view table.runs").first.locator("th", has_text=re.compile("^n$"))
    th.click()
    self.assertEqual(order(), ["n=1", "older", "n=2"])
    th.click()
    self.assertEqual(order(), ["n=2", "n=1", "older"])

  def test_d_a_file_missing(self):
    """An output added since that the runs never wrote: the current one's cell and view say so, it counts all the same."""
    toml = self.sb.studies / self.name / "study.toml"
    text = toml.read_text()
    self.addCleanup(toml.write_text, text)
    toml.write_text(text.replace('collect = ["out.txt"]', 'collect = ["out.txt", "trace/*"]'))
    pg = self.table(f"/run/{self.new}")
    expect(pg.locator("#run-detail .runnow")).to_contain_text("trace/*: not asked for then")
    pg.locator('[data-rtab="runs"]').click()
    expect(self.cell(pg).locator(".badge")).to_have_text(["completed", "1 file missing"])
    expect(self.cell(pg).locator(".rcnt")).to_contain_text("r1 · 1/2")

  def test_d_the_one_that_counts(self):
    """Study 3's #253 and #322: the newer run not to count, the older one accepted as current: the cell shows the older one, the
    newer behind '1 other', said why; none counts: the newest, said so. Opened by its route: its row shown."""
    self.addCleanup(self.sb.post, f"/api/study/{self.name}/dont_count", {"runs": [[self.new, None]], "off": False})
    pg = self.table(f"/run/{self.new}")
    pg.locator('#run-detail [data-run="count1"]').click()
    expect(pg.locator('#run-detail [data-run="count1"]')).to_have_text("Count")  # (done: then the Runs tab)
    pg.locator('[data-rtab="runs"]').click()
    cell = self.cell(pg)
    expect(cell.locator(".rcnt")).to_have_text(re.compile(rf"^#{self.new} · 0/2 · 1 other ▸$"))  # (none counts: the newest)
    expect(cell.locator(".badge")).to_have_text(["completed", "does not count"])
    self.addCleanup(self.sb.post, f"/api/study/{self.name}/accept", {"runs": [self.old], "undo": True})
    self.sb.post(f"/api/study/{self.name}/accept", {"runs": [self.old]})
    pg = self.table()
    cell = self.cell(pg)
    expect(cell).to_have_attribute("data-rid", str(self.old))
    expect(cell.locator(".badge")).to_have_text(["completed", "accepted"])
    other = cell.locator("[data-older]")
    expect(other).to_have_text("1 other ▸")
    self.assertIn("not shown: 1 does not count", other.get_attribute("title"))
    pg.locator('[data-rtab="overview"]').click()  # (how it went there: by that run too)
    expect(pg.locator("#ov table.bym a .badge")).to_have_text("✓ ok")
    expect(pg.locator("#ov table.bym a:has(.badge)")).to_have_attribute("href", re.compile(rf"/run/{self.old}$"))
    pg.locator('[data-rtab="runs"]').click()
    other.click()
    rows = pg.locator("#run-view tr.older tr[data-rid]")
    self.assertEqual([r.get_attribute("data-rid") for r in rows.all()], [str(self.old), str(self.new)])
    expect(rows.locator("td[data-why]")).to_have_text(["shown", "does not count"])
    self.assertIn("set so by hand", rows.nth(1).locator("td[data-why]").get_attribute("title"))
    pg = self.table(f"/run/{self.new}")
    expect(pg.locator(f'#run-detail .ptruns tr.sel[data-rid="{self.new}"]')).to_be_visible()
    expect(pg.locator("#run-detail .ptruns tr[data-rid]")).to_have_count(2)

  def test_e_try_again_then_run(self):
    """Try again in the first try's view, nothing asked (verified): a new run, the two before as they ran. Run… counts
    the tries: only n=2 is short."""
    before = self.runs()
    pg = self.table(f"/run/{self.old}")
    again = pg.locator('#run-detail [data-run="again1"]')
    expect(again).to_have_text("Try again")
    again.click()
    self.sb.wait_for(lambda: len(self.runs()) == 3, 30, msg="a new run")
    self.wait_state("n=1", ("completed",), also=lambda x: x["id"] not in (self.old, self.new))
    self.assertEqual(self.runs()[:2], before)
    self.assertEqual([b["kind"] for b in self.plan()["batches"]], ["try"] * 3)
    pg.locator('[data-rtab="runs"]').click()
    expect(self.cell(pg).locator(".rcnt")).to_have_text(re.compile("^r2 · 2/2 · 2 others"), timeout=30000)
    expect(self.cell(pg).locator(".badge")).to_have_text("completed", timeout=30000)
    pg.locator('button[data-run="run"]').click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("tr", has_text="n=1").locator("[data-rc]")).to_have_text("2/2")
    expect(dl.locator("tr", has_text="n=2").locator("[data-rc]")).to_have_text("0/2 +2")
    dl.locator("[data-rgo]").click()
    self.wait_state("n=2", ("completed",), also=lambda _: all(r["run"] and r["run"]["state"] == "completed" for r in self.plan()["runs"]))
    self.assertEqual(self.plan()["batches"][0]["kind"], "run")
    expect(self.cell(pg, "n=2").locator(".rcnt")).to_have_text(re.compile("^r2 · 2/2 · 1 other"), timeout=30000)
    self.cell(pg, "n=2").locator(".badge").first.click()
    expect(pg.locator('#run-detail [data-run="again1"]')).to_have_text("Run again")


class RunGroupsTableTest(PageTest):
  """Two builds that share runs and one that runs alone: each value of n twice, its builds beside it."""

  @classmethod
  def prepare(cls, sb):
    sb.write("codes/demo.toml", (sb.cfg_dir / "codes/demo.toml").read_text() + '[codes.demo.variants.a]\n[codes.demo.variants.b]\n[codes.demo.variants.c]\n')
    sb.add_study("rg", 'name = "rg"\ncode = "demo"\nvariant = ["a", "b", "c"]\ntargets = ["local%default"]\nscript = "job.sh"\n'
                 'run_groups = [["demo:a", "demo:b"]]\n\n[axes]\nn = [1, 2]\n',
                 script="#!/bin/bash\n#SBATCH --nodes=1\n# shipyard: for demo\n(\n  {demo.env}\n  {launcher} {demo.prefix}/bin/demo --n {n} > {point_dir}/out.txt\n)\n# shipyard: end\n")

  def test_their_builds(self):
    pg = self.open("#/runs/rg/runs", wait="#run-view table.runs")
    expect(pg.locator("#run-view table.runs th")).to_contain_text(["", "builds", "n", "points", "local", "default"])  # (the machine over its environment)
    rows = pg.locator("#run-view table.runs tr:has(input[data-ptsel])")
    self.assertEqual([r.locator("td").all_inner_texts()[1:3] for r in rows.all()],
                     [["demo:a + demo:b", "1"], ["demo:a + demo:b", "2"], ["demo:c", "1"], ["demo:c", "2"]])
    for what, sel in (("run", "tr:has([data-rpt])"), ("try", "label:has([data-tpt])")):
      pg.locator(f'button[data-run="{what}"]').click()
      got = pg.locator("dialog.ask").locator(sel)
      expect(got).to_have_count(4)
      expect(got).to_contain_text(["n=1 demo:a + demo:b", "n=2 demo:a + demo:b", "n=1 demo:c", "n=2 demo:c"])
      pg.keyboard.press("Escape")
    pg = self.open("#/runs/demo/runs", wait="#run-view table.runs")
    expect(pg.locator("#run-view table.runs th", has_text="builds")).to_have_count(0)


if __name__ == "__main__":
  unittest.main()
