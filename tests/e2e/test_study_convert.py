"""Convert… on the page (runs/convert.js): in the head of a study of runs only (one added after the start: those there then
are converted at the start); its dialog says what the study would be as a
study of data points, nothing written (study.toml as a diff, its runs as attempts by state); Convert writes it (as `study
convert`) and the page shows a study of data points; refused while runs are under way, and while Settings has changes not
saved; Cancel writes nothing."""

import json

from tests.e2e.base import PageTest, expect
from tests.unit.test_topoints import JOB, OLD

POINTS = ('name = "dp"\ncode = "demo"\ntargets = ["local%default"]\n[axes]\nn = [1]\n[[step]]\nname = "a"\ntime = "00:05:00"\n'
          'script = "{launcher} {prefix}/bin/demo\\n"\n')


class StudyConvertPageTest(PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.add_study("dp", POINTS)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.late(cls.sb)
    except BaseException:
      cls.tearDownClass()
      raise

  @classmethod
  def late(cls, sb):
    """Studies of runs added after the server started (those there at its start are converted then)."""
    sb.add_study("old", OLD.replace('name = "old"', 'name = "old"\ntitle = "Old kind"'), script=JOB)
    sb.add_study("busy", OLD.replace('name = "old"', 'name = "busy"'), script=JOB)
    sb.add_study("ed", OLD.replace('name = "old"', 'name = "ed"'), script=JOB)
    y = sb.yard()
    try:
      for n, state in ((1, "completed"), (2, "failed")):  # (its state each attempt's: what Slurm said of its job steps not kept here)
        r = sb.add_run(y, "old", f"n={n}", state=state, started=1, run_dir=f"/far/old/n={n}/1")
        y.x("UPDATE runs SET points=? WHERE id=?", (json.dumps([{"slug": f"n={n}_kind={k}", "values": {"n": n, "kind": k}, "metrics": {}} for k in "ab"]), r))
      sb.add_run(y, "busy", "n=1", state="running")
    finally:
      y.db.close()

  def dialog(self, pg):
    pg.locator("#run-view .svhead [data-sconvert]").click()
    dl = pg.locator("#convert-dlg")
    expect(dl.locator("[data-vsaid] .pulse")).to_have_count(0)
    return dl

  def test_shown_then_converted(self):
    pg = self.open("#/runs/old", wait="#run-view .svhead [data-sconvert]")
    dl = self.dialog(pg)
    expect(dl.locator("h4")).to_have_text("Convert “Old kind” (old) to data points")
    expect(dl.locator("[data-vcounts]")).to_contain_text("2 runs → 8 attempts: 4 completed 4 failed")
    expect(dl.locator("[data-vdiff]")).to_contain_text('-script = "job.sh"')
    expect(dl.locator("[data-vdiff]")).to_contain_text("+[[step]]")
    expect(dl.locator("[data-vrefused]")).to_have_count(0)
    d = self.sb.studies / "old"
    self.assertIn('script = "job.sh"', (d / "study.toml").read_text())  # (nothing written yet)
    self.assertFalse((d / "study.toml.before-points").exists())
    expect(dl.locator("[data-vgo]")).to_be_focused()
    dl.locator("[data-vgo]").click()
    expect(dl).to_have_count(0)
    expect(pg.locator(".toast", has_text="old converted: 2 runs → 8 attempts")).to_be_visible()
    expect(pg.locator("#run-view .tabbar")).to_contain_text("Data points")  # (the page: a study of data points)
    expect(pg.locator("#run-view .svhead [data-sconvert]")).to_have_count(0)
    self.assertIn("[[step]]", (d / "study.toml").read_text())
    self.assertTrue((d / "study.toml.before-points").exists())
    y = self.sb.yard()
    try:
      self.assertEqual({x["state"]: x["n"] for x in y.q("SELECT state, count(*) n FROM attempts WHERE study='old' GROUP BY state")},
                       {"completed": 4, "failed": 4})
    finally:
      y.db.close()

  def test_refused_while_runs_are_under_way(self):
    pg = self.open("#/runs/busy/overview", wait="#run-view .svhead [data-sconvert]")
    dl = self.dialog(pg)
    expect(dl.locator("[data-vrefused]")).to_have_text("Not converted: 1 of its runs under way (or being copied back): when they ended (or are cancelled).")
    expect(dl.locator("[data-vdiff]")).to_contain_text("+[[step]]")  # (what it would be all the same)
    expect(dl.locator("[data-vgo]")).to_be_disabled()
    dl.locator('button[value="no"]').click()
    expect(dl).to_have_count(0)
    self.assertFalse((self.sb.studies / "busy/study.toml.before-points").exists())

  def test_not_with_settings_not_saved(self):
    pg = self.open("#/runs/ed/settings", wait="#study-form")
    pg.locator('#study-form [data-s="title"]').fill("Typed")
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("• not saved")
    dl = self.dialog(pg)  # (a study not converted: its Settings only, Convert… in its head)
    expect(dl.locator("[data-vdirty]")).to_contain_text("Settings has changes not saved: save or revert them first")
    expect(dl.locator("[data-vcounts]")).to_have_count(0)
    expect(dl.locator("[data-vsaid]")).to_contain_text("It has no runs: nothing but study.toml changes.")
    expect(dl.locator("[data-vgo]")).to_be_disabled()
    dl.locator('button[value="no"]').click()
    self.assertNotIn("[[step]]", (self.sb.studies / "ed/study.toml").read_text())

  def test_none_on_a_study_of_data_points(self):
    pg = self.open("#/runs/dp/overview", wait="#run-view .svhead [data-scopy]")
    expect(pg.locator("#run-view .tabbar")).to_contain_text("Data points")
    expect(pg.locator("#run-view [data-sconvert]")).to_have_count(0)


if __name__ == "__main__":
  import unittest
  unittest.main()
