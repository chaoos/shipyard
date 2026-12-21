"""Verify (the study's tab Verify, study verify): the job script's programs found in the run environment on the
machine and ldd run on them; what was verified remembered until the job script, environment or build changes."""

import re
import unittest

from tests.e2e.base import PageTest, ServerTest, expect, page_modules

TARGET = "local%default"
ON = re.compile(r"\bon\b")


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

    job = self.sb.studies / "demo" / "study.toml"  # (converted at the start: the job script's launch its step's script)
    was = job.read_text()
    job.write_text(was.replace("{prefix}/bin/demo", "{prefix}/bin/nothere"))
    try:
      self.assertEqual(self.state()["state"], "outdated")
      u, _ = self.verify()
      self.assertEqual(u["state"], "failed", u)
      p = u["result"]["programs"][0]
      self.assertFalse(p["found"])
      self.assertIn("not found", p["why"])
      job.write_text(was.replace('--n {n}\\n"', '--n {n}\\n{launcher} {prefix}/bin/demo --n 2\\n"'))
      self.assertEqual(self.sb.post("/api/study/demo/verify", {})["units"], [])  # (launched twice: no data point, a step is one launch)
      pts = self.sb.get("/api/study/demo/points")["points"]
      self.assertIn("it launches on lines 1 and 2", pts[0]["problem"])
    finally:
      job.write_text(was)
    self.assertEqual(self.state()["state"], "outdated")  # (back as it was: its last check is of the program not there)
    u, _ = self.verify()
    self.assertEqual(u["state"], "verified", u)


class VerifyPageTest(PageTest):
  """The tab Verify between Builds and Post-process; a row's Verify, its check shown (Collect… while not verified asks first:
  test_points_verify)."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("vpage")

  def test_tab_and_gate(self):
    self.build()
    pg = self.open("#/runs/vpage/points")
    expect(pg.locator('[data-rtab="verify"]')).to_be_visible()
    tabs = pg.locator("[data-rtab]").evaluate_all("xs => xs.map(x => x.dataset.rtab)")
    self.assertEqual(tabs[:6], ["overview", "points", "jobs", "builds", "verify", "process"])
    pg.locator('[data-rtab="verify"]').click()
    row = pg.locator("table.runs tr", has_text="local%default").first
    expect(row.locator(".badge")).to_have_text("not verified")
    self.assertIsNone(self.sb.get("/api/study/vpage/verify")["units"][0]["offline"])  # (this machine: never disconnected)
    expect(row).to_contain_text("{prefix}/bin/demo")

    row.locator('button[data-verify="0"]').click()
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
    self.assertEqual(self.sb.get("/api/study/vpage/points")["counts"], {"to do": 2}, "nothing submitted")


BOOM = {"status": 500, "content_type": "application/json", "body": '{"error": "boom"}'}


class VerifyPlaceTest(PageTest):
  """The tab Verify as the others: in the URL, machines and codes by title, loading, failed and not answered, the
  changes not saved asked before Verify first leaves them. Nothing is built; machine 7 ('Far') is not connected."""
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.set_title("machines", "local", "Box one")
    sb.set_title("codes", "demo", "Demo app")
    sb.write("machines/7.toml", """\
      [machines.7]
      title = "Far"
      host = "far.invalid"
      root = "/nowhere"
      run = { scheduler = "slurm", launch = "srun" }
      [machines.7.envs.default]
      """)
    f = sb.cfg_dir / "codes" / "demo.toml"
    f.write_text(f.read_text().replace('machines = ["local"]', 'machines = ["local", "7"]'))
    toml = (sb.add_study("vtab") / "study.toml")
    toml.write_text(toml.read_text().replace('["local%default"]', '["local%default", "7%default"]'))
    sb.add_study("vone")
    with sb.patched_env():
      y = sb.yard()
      try:
        y.set_setting("disconnected:7", "1")
      finally:
        y.db.close()

  def tearDown(self):
    for pg in self.pages:  # (the answers refused on purpose, as the browser logs them)
      pg.errors[:] = [e for e in pg.errors if "Failed to load resource" not in e]
    super().tearDown()

  def row(self, pg, target):
    return pg.locator("#run-view table.runs tr", has_text=target)

  def test_tab_in_the_url(self):
    """The tab in the URL: kept on a reload, and on Back from another view."""
    pg = self.open("#/runs/vtab/runs")
    tab = pg.locator('[data-rtab="verify"]')
    tab.click()
    expect(self.row(pg, "Box one%default")).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), "#/runs/vtab/verify")
    box, text, btn = (pg.locator(x).bounding_box() for x in ("#run-view .wrap", "#run-view .wrap > .row > .meta", '#run-view [data-verify="all"]'))
    self.assertGreaterEqual(min(text["x"] - box["x"], text["y"] - box["y"], box["x"] + box["width"] - btn["x"] - btn["width"]), 8)  # (not at the frame)
    pg.reload()
    expect(tab).to_have_class(ON)
    expect(self.row(pg, "Box one%default")).to_be_visible()
    pg.locator("#nav-config").click()
    expect(pg.locator("#v-config")).to_be_visible()
    pg.go_back()
    expect(tab).to_have_class(ON)
    expect(self.row(pg, "Box one%default")).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), "#/runs/vtab/verify")

  def test_failed_and_retry(self):
    """Not loaded: why, with Retry; a verification that fails: a toast that stays, what was shown too."""
    pg = self.open("#/runs/vtab/runs", setup=lambda p: p.route("**/api/study/vtab/verify*", lambda r: r.fulfill(**BOOM)))
    pg.locator('[data-rtab="verify"]').click()
    retry = pg.locator('#run-view .banner.err [data-retry="verify"]')
    expect(pg.locator("#run-view .banner.err", has_text="boom")).to_be_visible()
    expect(retry).to_be_visible()
    pg.unroute("**/api/study/vtab/verify*")
    retry.click()
    expect(self.row(pg, "Box one%default")).to_be_visible()
    pg.route("**/api/study/vtab/verify*", lambda r: r.fulfill(**BOOM) if r.request.method == "POST" else r.continue_())
    pg.locator('[data-verify="all"]').click()
    expect(pg.locator("#toasts .toast.err .tmsg")).to_have_text("boom")
    expect(self.row(pg, "Box one%default").locator("[data-verify]")).to_be_enabled()

  def test_no_answer_keeps_it(self):
    """No answer: the connection's banner, the table as it was."""
    pg = self.open("#/runs/vtab/verify")
    expect(self.row(pg, "Far%default")).to_be_visible()
    page_modules(pg)
    pg.route("**/api/study/vtab/verify*", lambda r: r.abort())
    pg.evaluate("shipyard.loadVerify()")
    self.assertIn("No answer from shipyard serve", pg.locator("#conn-banner").inner_text())
    expect(self.row(pg, "Far%default")).to_be_visible()
    expect(pg.locator("#run-view .banner.err")).to_have_count(0)

  def test_late_answer_dropped(self):
    """The answer of a study no longer open: not shown as the one's chosen since, nor one asked for before a
    verification ended."""
    held = []
    pg = self.open("#/runs/vtab/runs", setup=lambda p: p.route("**/api/study/vtab/verify*", lambda r: held.append(r)))
    page_modules(pg)
    pg.locator('[data-rtab="verify"]').click()
    expect(pg.locator("#run-view [role=status]")).to_contain_text("loading")
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or held, 15, every=0, msg="vtab's asked for")
    pg.locator('#run-list a.item[href="#/runs/vone"]').click()
    pg.locator('[data-rtab="verify"]').click()
    expect(self.row(pg, "Box one%default")).to_be_visible()
    for r in held:
      r.continue_()
    pg.wait_for_timeout(500)
    self.assertEqual(pg.evaluate("[shipyard.app.runVerify.name, shipyard.app.runVerify.data.study]"), ["vone", "vone"])
    expect(self.row(pg, "Far%default")).to_have_count(0)
    # the state asked for, then verified: the older answer (here: of no runs) after it
    late = []
    pg.route("**/api/study/vone/verify*", lambda r: r.continue_() if r.request.method == "POST" else late.append(r))
    pg.evaluate("void shipyard.loadVerify()")
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or late, 15, every=0, msg="vone's asked for")
    pg.locator('[data-verify="all"]').click()
    expect(pg.locator("#toasts .tmsg")).to_have_text("1 failed (click the state for why)")
    late[0].fulfill(status=200, content_type="application/json", body='{"study": "vone", "units": [], "ok": true}')
    pg.wait_for_timeout(300)
    expect(self.row(pg, "Box one%default").locator(".badge")).to_have_text("failed")


if __name__ == "__main__":
  unittest.main()
