"""An output file's condition naming a code that is not there (its title changed in the configuration): the study loads with
its attempts (converted at the start), its head says to put it right (a link to the field), the field red with why, the
Summary too, Collect… refused;
the field put right and saved: all clear, nothing outdated."""
import re
import unittest

from tests.e2e.base import PageTest, expect

TARGET = "local%default"
STUDY = (f'name = "wr"\ncode = "demo"\ntargets = ["{TARGET}"]\nscript = "job.sh"\n[axes]\nn = [1, 2]\n'
         "[[output]]\nname = \"res\"\npath = \"$SCRATCH/res_{n}.log\"\nwhen = \"code == 'Demo app' and n == 2\"\n")
JOB = "#!/bin/bash\n#SBATCH --nodes=1\n{env}\n{launcher} {prefix}/bin/demo --n {n}\n"
FERR = re.compile(r"\bferr\b")


class WhenRenamedTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    cls.cfg = sb.cfg_dir / "codes/demo.toml"
    cls.was = cls.cfg.read_text()
    sb.set_title("codes", "demo", "Demo app")
    sb.add_study("wr", STUDY, JOB)

  def counts(self):
    """Its repeats by state (none outdated)."""
    y = self.sb.yard()
    try:
      return y.points_summary(y.study("wr"))["counts"]
    finally:
      y.db.close()

  def test_put_right_in_the_settings(self):
    y = self.sb.yard()
    try:
      for n in (1, 2):
        self.sb.add_attempt(y, "wr", f"step=demo_n={n}")
    finally:
      y.db.close()
    self.cfg.write_text(self.was)
    self.sb.set_title("codes", "demo", "Kronos")  # (renamed)
    pg = self.open("#/runs/wr/points", wait="#run-view")
    ban = pg.locator("#run-view .banner.err").first
    expect(ban).to_contain_text("output file res: when = \"code == 'Demo app' and n == 2\": code 'Demo app' is not one of the study's (demo): renamed?")
    expect(ban).to_contain_text("Put it right in the settings (Collect… refuses until then).")
    self.assertEqual(self.counts(), {"collected": 2})
    status, body = self.sb.post("/api/study/wr/collect", {}, ok=False)
    self.assertEqual(status, 400)
    self.assertIn("renamed? Put it right in the settings", str(body))
    ban.locator("a.errgo", has_text="output file res: only if").click()
    when = pg.locator('[data-srow="outputs"] [data-r="when"]').first
    expect(when).to_be_focused()
    expect(when).to_have_class(FERR)
    expect(pg.locator('[data-srow="outputs"] .fielderr').first).to_contain_text("code 'Demo app' is not one of the study's (demo): renamed?")
    pg.locator('.stabs [data-sftab="summary"]').click()
    link = pg.locator("#sf-summary .banner.err a.errgo", has_text="output file res: only if")
    expect(pg.locator("#sf-summary .banner.err")).to_contain_text("renamed?")
    link.click()
    expect(when).to_be_focused()
    when.fill("code == Kronos and n == 2")
    expect(when).not_to_have_class(FERR)
    pg.locator("#study-form > .shead [data-ssave]").click()
    expect(pg.locator("#toasts")).to_contain_text("Saved")
    pg.locator('[data-rtab="points"]').first.click()
    expect(pg.locator("#run-view .chips.counts").first).to_be_visible()
    expect(pg.locator("#run-view .banner.err")).to_have_count(0)
    self.assertEqual(self.sb.get("/api/study/wr")["problems"], [])
    self.assertEqual(self.counts(), {"collected": 1, "files missing": 1})  # (res of n=2 an output file of it again: not there)
    pg.errors = [e for e in pg.errors if "400 (Bad Request)" not in str(e)]  # (the form refused it while it stood: asked for)


if __name__ == "__main__":
  unittest.main()
