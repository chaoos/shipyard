"""Never run on the page: from a run sbatch refused (as jureca's QOSMaxNodePerJobLimit at 32 nodes), Never run… shows a rule
that catches its point only (its machine, its values, sbatch's why), widened there; saved: the points it catches grey in the
matrix with why (their runs there are stay: one sbatch refused shown as one that failed, the rule's badge beside it), the
counts '2 never run', Run… fewer; Try and Run say how
many they leave out; a point to run makes one in its cell; the rules in Settings → What runs where, one taken out there: its
points to run again."""
import json
import re
import unittest

from tests.e2e.base import PageTest, expect
from tests.unit.test_never import A100, CPU, JOB, P1, P32, P64, QOS_RULE, STUDY
from tests.unit.test_refused import QOS


class NeverPageTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    p = sb.cfg_dir / "machines/local.toml"
    p.write_text(p.read_text() + "[machines.local.envs.gpu]\n")
    sb.add_study("kron", STUDY.format("kron", "", ""), JOB)
    sb.add_study("kron2", STUDY.format("kron2", "", QOS_RULE), JOB)

  def refused(self, name, slug=P32):
    """A run of slug on jureca's a100 sbatch refused (QOSMaxNodePerJobLimit): its id."""
    y = self.sb.yard()
    try:
      s = y.study(name)
      r = next(x for x in y.runs_of(s)[0] if x["point"]["slug"] == slug and x["target"] == A100)
      p = r["point"]
      return y.x("INSERT INTO runs (study, target, pkey, rep, slug, point, points, variant, state, error, queued, finished) VALUES (?, ?, ?, 1, ?, ?, ?, ?, 'submission failed', ?, 1, 2)",
                 (name, A100, p["key"], slug, json.dumps(p["values"]), json.dumps([{"slug": x["slug"], "values": x["values"]} for x in p["subs"]]),
                  r["instance"], QOS))[0]
    finally:
      y.db.close()

  def cell(self, pg, target, slug):
    """A point's cell of a machine in the matrix."""
    cols = pg.evaluate("[...document.querySelectorAll('#run-view table.runs')[0].querySelectorAll('th.eh')].map(c => c.dataset.t)")
    row = pg.locator("#run-view table.runs").first.locator("tr", has=pg.locator(f'[data-ptsel="{slug}"]'))
    return row.locator("> td").nth(cols.index(target) - len(cols))  # (the targets' columns: the last ones)

  def test_a_from_a_refused_run(self):
    """Its view: Never run… shows the rule of its point (machine, nodes and size, sbatch's why) and what it catches (1 of 8);
    widened to nodes >= 32: 2; saved: those cells never run (64's grey, why; 32's its refused run, a failed run, the rule's
    badge beside it); the counts; the run's view: Never run… off, why. The rule in Settings → What runs where; taken out there and saved: to run again."""
    rid = self.refused("kron")
    pg = self.open(f"#/runs/kron/run/{rid}", wait="#run-detail")
    expect(pg.locator("#run-view .chips.counts").first).to_have_text(re.compile(r"^1 failed\s*8 to run$"))  # (sbatch refused it: failed)
    pg.locator('#run-detail [data-run="never1"]').click()
    dl = pg.locator("dialog[open]")
    expect(dl.locator("h4")).to_have_text("Never run")
    expect(dl.locator('[data-nv="machine"]')).to_have_value(A100)
    expect(dl.locator('[data-nv="when"]')).to_have_value('nodes == 32 and size == "64x64x64x128"')
    expect(dl.locator('[data-nv="why"]')).to_have_value("QOSMaxNodePerJobLimit")
    expect(dl.locator("[data-nvsays]")).to_have_text(f"It catches 1 of the 8 points on their machines: {A100} {P32}.")
    dl.locator('[data-nv="when"]').fill("nodes >=")
    expect(dl.locator("[data-nverr]")).to_contain_text("when = 'nodes >='")
    expect(dl.locator("[data-nvgo]")).to_be_disabled()
    dl.locator('[data-nv="when"]').fill("nodes >= 32")
    expect(dl.locator("[data-nvsays]")).to_have_text(f"It catches 2 of the 8 points on their machines: {A100} {P32}, {A100} {P64}.")
    expect(dl.locator("[data-nverr]")).to_have_text("")
    dl.locator("[data-nvgo]").click()
    expect(pg.locator("#toasts .tmsg").last).to_have_text("Never run: 2 points left out by Try and Run")
    expect(pg.locator("#run-view .chips.counts").first).to_have_text(re.compile(r"6 to run\s*2 never run"))
    expect(pg.locator('[data-run="run"]')).to_have_text("Run 6…")
    pg.locator('[data-rtab="runs"]').click()  # (the cells: Runs')
    c = self.cell(pg, A100, P64)
    expect(c).to_have_class("nv")
    expect(c.locator(".badge").first).to_have_text("never run")
    expect(c.locator(".why")).to_have_text("QOSMaxNodePerJobLimit")
    c = self.cell(pg, A100, P32)  # (its run sbatch refused: shown as one that failed is, the rule beside it)
    expect(c).to_have_attribute("data-rid", str(rid))
    expect(c.locator(".badge")).to_have_text(["submission failed", "never run"])
    expect(c.locator(".badge").nth(1)).to_have_attribute("title", re.compile("^never run: QOSMaxNodePerJobLimit"))
    grey = pg.evaluate("getComputedStyle(document.querySelector('#run-view td.nv')).backgroundColor")
    self.assertNotIn(grey, ("rgba(0, 0, 0, 0)", "transparent"))
    expect(self.cell(pg, CPU, P32).locator(".badge").first).to_have_text("to run")
    pg.locator(f'#run-view .svhead [role=tab][data-rtab="run:{rid}"]').click()
    expect(pg.locator('#run-detail [data-run="never1"]')).to_be_disabled()
    expect(pg.locator('#run-detail [data-run="never1"]')).to_have_attribute("title", re.compile("is never run on .*: QOSMaxNodePerJobLimit"))
    expect(pg.locator('#run-detail [data-run="again1"]')).to_be_disabled()  # (it would be left out)
    expect(pg.locator('#run-detail [data-run="again1"]')).to_have_attribute("title", re.compile("is never run on .*: QOSMaxNodePerJobLimit"))
    box = pg.locator("#run-detail .banner.err.runerr")
    expect(box).to_contain_text("nothing ran; its point is never run there: QOSMaxNodePerJobLimit (a rule of the study")
    expect(box).not_to_contain_text("still to run")
    toml = (self.sb.studies / "kron/study.toml").read_text()
    self.assertTrue(toml.endswith(QOS_RULE), toml)
    pg.goto(self.url + "/#/runs/kron/settings/where")
    rows = pg.locator('#study-form [data-srow="never"]')
    expect(rows).to_have_count(1)
    expect(rows.locator('[data-r="machine"]')).to_have_value(A100)
    expect(rows.locator('[data-r="when"]')).to_have_value("nodes >= 32")
    expect(rows.locator('[data-r="why"]')).to_have_value("QOSMaxNodePerJobLimit")
    rows.locator('[data-r="when"]').fill("nodes >=")  # (wrong: at its field, across the row, its Remove beside it still)
    pg.locator("#study-form .row [data-ssave]").first.click()
    expect(rows.locator(".fielderr")).to_contain_text("never run 1: when = 'nodes >='")
    expect(rows.locator('[data-r="when"]')).to_have_attribute("aria-invalid", "true")
    top = lambda sel: rows.locator(sel).bounding_box()["y"]  # noqa: E731
    self.assertLess(abs(top('[data-r="when"]') - top('[data-srm="never"]')), 8)
    self.assertGreater(top(".fielderr"), top('[data-r="when"]'))
    pg.errors[:] = [e for e in pg.errors if "status of 400" not in e]  # (Save refused, as asked)
    rows.locator('[data-srm="never"]').click()
    expect(rows).to_have_count(0)
    pg.locator("#study-form .row [data-ssave]").first.click()
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("")
    self.sb.wait_for(lambda: "[[never]]" not in (self.sb.studies / "kron/study.toml").read_text(), 15, msg="saved without the rule")
    pg.goto(self.url + "/#/runs/kron/runs")
    expect(pg.locator("#run-view .chips.counts").first).to_have_text(re.compile(r"^1 failed\s*8 to run$"))
    expect(pg.locator("#run-view td.nv")).to_have_count(0)

  def test_b_try_run_and_a_cell(self):
    """A rule there: Try of all says 6 runs, 2 left out; Run… its cells never run, Run 6; a point to run: never run… in its
    cell shows the rule of that point (no why); Cancel: nothing written."""
    pg = self.open("#/runs/kron2/runs", wait="#run-view table.runs")
    expect(pg.locator("#run-view .chips.counts").first).to_have_text(re.compile(r"6 to run\s*2 never run"))
    pg.locator('[data-run="try"]').click()
    dl = pg.locator("dialog[open]")
    dl.locator("[data-tall]").first.click()
    for t in (CPU, A100):
      dl.locator(f'[data-ton="{t}"]').check()
    expect(dl.locator("[data-tsum]")).to_have_text("6 runs")
    expect(dl.locator("[data-tnever]")).to_have_text("· 2 never run, left out (a rule of the study)")
    dl.get_by_role("button", name="Cancel").click()
    pg.locator('[data-run="run"]').click()
    dl = pg.locator("dialog[open]")
    expect(dl.locator(f'[data-rc^="{A100}"] .meta')).to_have_count(2)
    expect(dl.locator(f'[data-rc^="{A100}"] .meta').first).to_have_text("never run")
    expect(dl.locator("[data-rsum]")).to_have_text("6 runs")
    expect(dl.locator("[data-rnever]")).to_have_text("· 2 never run, left out (a rule of the study)")
    dl.get_by_role("button", name="Cancel").click()
    c = self.cell(pg, CPU, P1)
    c.locator('[data-run="nevercell"]').focus()  # (by Tab too: seen once it has the focus)
    expect(c.locator('[data-run="nevercell"]')).to_be_focused()
    self.assertEqual(pg.evaluate("getComputedStyle(document.activeElement).opacity"), "1")
    c.hover()
    c.locator('[data-run="nevercell"]').click()
    dl = pg.locator("dialog[open]")
    expect(dl.locator('[data-nv="machine"]')).to_have_value(CPU)
    expect(dl.locator('[data-nv="when"]')).to_have_value('nodes == 1 and size == "64x64x64x128"')
    expect(dl.locator('[data-nv="why"]')).to_have_value("")
    expect(dl.locator("[data-nvsays]")).to_have_text(f"It catches 1 of the 8 points on their machines: {CPU} {P1}.")
    was = (self.sb.studies / "kron2/study.toml").read_text()
    dl.get_by_role("button", name="Cancel").click()
    expect(pg.locator("dialog[open]")).to_have_count(0)
    self.assertEqual((self.sb.studies / "kron2/study.toml").read_text(), was)


if __name__ == "__main__":
  unittest.main()
