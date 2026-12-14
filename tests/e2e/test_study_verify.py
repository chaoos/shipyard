"""Verify (the study's tab Verify, study verify): the job script's programs found in the run environment on the
machine and ldd run on them; what was verified remembered until the job script, environment or build changes."""

import re
import unittest

from tests.e2e.base import PageTest, ServerTest, expect
from tests.support import DEMO_JOB

TARGET = "local%default"


class VerifyTest(ServerTest):
  """The demo study: not built (nothing to check), built (verified), its job script changed (outdated), a program
  that is not there (failed)."""

  def state(self):
    st = self.sb.get("/api/study/demo/verify")
    self.assertEqual(len(st["units"]), 1, st)
    return st["units"][0]

  def verify(self):
    st = self.sb.post("/api/study/demo/verify", {})
    return st["units"][0], st

  def test_verify(self):
    u = self.state()
    self.assertEqual((u["target"], u["state"]), (TARGET, "not verified"))
    self.assertEqual([p["word"] for p in u["programs"]], ["{prefix}/bin/demo"])
    self.assertEqual(u["not_built"], ["demo:default"])

    u, st = self.verify()  # (not built: nothing to look at)
    self.assertEqual(u["state"], "failed", u)
    self.assertIn("not built yet", u["result"]["error"])
    self.assertFalse(st["ok"])

    self.build()
    self.assertEqual(self.state()["state"], "outdated")  # (built since)
    u, st = self.verify()
    self.assertEqual(u["state"], "verified", u)
    self.assertTrue(st["ok"])
    p = u["result"]["programs"][0]
    self.assertTrue(p["found"] and p["ok"], p)
    self.assertTrue(p["path"].endswith("/bin/demo"), p)
    self.assertIn("libc.so", p["ldd"])
    self.assertEqual(p["missing"], [])
    res = u["result"]
    self.assertTrue(res["launcher"]["ok"] and res["launcher"]["path"].endswith("/srun"), res["launcher"])
    self.assertTrue(res["slurm"]["ok"], res["slurm"])
    self.assertIn("would start at", res["slurm"]["summary"])
    self.assertEqual((res["changed"], res["warnings"]), ([], 0))  # (the environment as it was built)
    self.assertIn("sbatch --test-only job.sh", res["commands"])

    (self.sb.slurm / "reject").write_text("Invalid account or account/partition combination specified")
    try:  # (Slurm rejects the job array: failed, with its message)
      u, _ = self.verify()
      self.assertEqual(u["state"], "failed", u)
      self.assertFalse(u["result"]["slurm"]["ok"])
      self.assertIn("Invalid account", u["result"]["slurm"]["text"])
    finally:
      (self.sb.slurm / "reject").unlink()
    u, _ = self.verify()
    self.assertEqual(u["state"], "verified", u)

    job = self.sb.studies / "demo" / "job.sh"
    job.write_text(DEMO_JOB.replace("{prefix}/bin/demo", "{prefix}/bin/nothere"))
    try:
      self.assertEqual(self.state()["state"], "outdated")
      u, _ = self.verify()
      self.assertEqual(u["state"], "failed", u)
      p = u["result"]["programs"][0]
      self.assertFalse(p["found"])
      self.assertIn("not found", p["why"])
      job.write_text(DEMO_JOB + "{launcher} {prefix}/bin/demo --n 2\n")  # (launched twice: checked once)
      u, _ = self.verify()
      self.assertEqual(u["state"], "verified", u)
      self.assertEqual(len(u["programs"]), 1, u)
      self.assertEqual(len(u["result"]["programs"]), 1, u)
    finally:
      job.write_text(DEMO_JOB)
    # (back to one launch of it: the same program, environment and build as the last check: still verified)
    self.assertEqual(self.state()["state"], "verified")


class VerifyPageTest(PageTest):
  """The tab Verify between Builds and Post-process; Run… while not verified asks first (Verify first: the tab, verified)."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("vpage")

  def test_tab_and_gate(self):
    self.build()
    pg = self.open("#/runs/vpage")
    expect(pg.locator('[data-rtab="verify"]')).to_be_visible()
    tabs = pg.locator("[data-rtab]").evaluate_all("xs => xs.map(x => x.dataset.rtab)")
    self.assertEqual(tabs[:3], ["runs", "builds", "verify"])
    pg.locator('[data-rtab="verify"]').click()
    row = pg.locator("table.runs tr", has_text="local%default").first
    expect(row.locator(".badge")).to_have_text("not verified")
    self.assertIsNone(self.sb.get("/api/study/vpage/verify")["units"][0]["offline"])  # (this machine: never disconnected)
    expect(row).to_contain_text("{prefix}/bin/demo")

    pg.locator('[data-rtab="runs"]').click()  # (Run…: not verified, asks; Verify first: the tab, verified)
    pg.locator('button[data-run="run"]').click()
    pg.locator("dialog.ask [data-rgo]").click()  # (Run…'s own dialog: what goes in)
    gate = pg.locator("dialog.ask", has_text="Not verified")
    expect(gate).to_contain_text("local%default")
    gate.locator('button[value="verify"]').click()
    expect(pg.locator('[data-rtab="verify"]')).to_have_class(re.compile(r"\bon\b"))
    expect(row.locator(".badge")).to_have_text("verified", timeout=60000)
    expect(pg.locator('[data-rtab="verify"]')).to_contain_text("✓")
    at = self.sb.get("/api/study/vpage/verify")["units"][0]["at"]
    row.locator('button[data-verify="0"]').click()  # (the row's own Verify)
    self.sb.wait_for(lambda: self.sb.get("/api/study/vpage/verify")["units"][0]["at"] > at, 60, msg="verified again by the row's button")
    expect(row.locator(".badge")).to_have_text("verified")
    row.locator('[data-vshow="0"]').click()  # (the state: all of the check, in a modal)
    dl = pg.locator("dialog.ask", has_text="What ran")
    expect(dl).to_contain_text("ldd ")
    expect(dl).to_contain_text("libc.so")
    dl.locator('button[value="close"]').click()
    expect(dl).to_have_count(0)
    self.assertEqual(self.sb.get("/api/study/vpage")["counts"], {"new": 2}, "nothing submitted")


if __name__ == "__main__":
  unittest.main()
