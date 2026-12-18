"""Verify (the study's tab Verify, study verify): the job script's programs found in the run environment on the
machine and ldd run on them; what was verified remembered until the job script, environment or build changes."""

import re
import shutil
import time
import unittest
from pathlib import Path

from tests.e2e.base import PageTest, ServerTest, expect, page_modules
from tests.support import DEMO_JOB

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
    pg = self.open("#/runs/vpage/runs")
    expect(pg.locator('[data-rtab="verify"]')).to_be_visible()
    tabs = pg.locator("[data-rtab]").evaluate_all("xs => xs.map(x => x.dataset.rtab)")
    self.assertEqual(tabs[:4], ["overview", "runs", "builds", "verify"])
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
    expect(pg.locator('[data-rtab="verify"]')).to_have_class(ON)
    self.assertEqual(pg.evaluate("location.hash"), "#/runs/vpage/verify")  # (as by a click on the tab)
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

  def test_by_title(self):
    """Machines and codes by title: the table, the toast, a state's modal (the command to paste too), Not verified."""
    self.sb.post("/api/study/vtab/verify", {"units": [["local%default", "default"]]})  # (not built: failed)
    pg = self.open("#/runs/vtab/verify")
    box, far = self.row(pg, "Box one%default"), self.row(pg, "Far%default")
    expect(box.locator(".badge")).to_have_text("failed")
    expect(far.locator(".badge")).to_have_text("disconnected")
    self.assertRegex(box.locator(".when").get_attribute("title"), r"\d{4}")  # (checked 5s ago: when, to the second)
    self.assertNotIn("local%", pg.locator("#run-view table.runs").inner_text())
    box.locator("[data-vshow]").click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_contain_text("Box one%default")
    expect(dl).to_contain_text("not built yet: Demo app:default")
    dl.locator('button[value="close"]').click()
    far.locator("[data-vshow]").click()
    expect(dl.locator("h4")).to_contain_text("Far%default")
    expect(dl).to_contain_text("Far is not connected")
    expect(dl.locator("code", has_text="shipyard connect")).to_have_text("shipyard connect Far")
    dl.locator('button[value="close"]').click()
    far.locator("[data-verify]").click()
    expect(pg.locator("#toasts .tmsg")).to_have_text("Far%default: disconnected (click the state for why)")
    pg.locator('button[data-run="run"]').click()
    pg.locator("dialog.ask [data-rgo]").click()
    gate = pg.locator("dialog.ask", has_text="Not verified")
    expect(gate.locator("li b")).to_have_text(["Box one%default", "Far%default"])
    gate.locator('button[value="no"]').click()
    expect(gate).to_have_count(0)
    out = self.sb.cli("study", "verify", "vtab", "--show", "--on", "Far", check=False).stdout
    self.assertRegex(out, r"^disconnected\s+Far%default \[7%default\]  Demo app:default \[demo:default\]")
    self.assertIn("\n    connect it: shipyard connect Far\n", out)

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

  def test_verify_first_asks_before_leaving_changes(self):
    """Verify first from the Settings with changes not saved: asked; refused, they stay; else the tab, in the URL."""
    pg = self.open("#/runs/vone/settings", wait='#study-form [data-s="title"]')
    title = pg.locator('#study-form [data-s="title"]')
    title.fill("changed")
    asked, answer = [], {"accept": False}
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if answer["accept"] else d.dismiss()))
    for accept in (False, True):
      answer["accept"] = accept
      pg.locator('button[data-run="run"]').click()
      pg.locator("dialog.ask [data-rgo]").click()
      pg.locator("dialog.ask", has_text="Not verified").locator('button[value="verify"]').click()
      if not accept:
        self.sb.wait_for(lambda: pg.wait_for_timeout(50) or asked, 15, every=0, msg="asked")
        expect(title).to_have_value("changed")
        self.assertTrue(pg.evaluate("location.hash").startswith("#/runs/vone/settings"))
    expect(pg.locator('[data-rtab="verify"]')).to_have_class(ON)
    expect(self.row(pg, "Box one%default")).to_be_visible()
    self.assertEqual((len(asked), pg.evaluate("location.hash")), (2, "#/runs/vone/verify"), asked)
    self.assertEqual(self.sb.get("/api/study/vone")["counts"], {"new": 2}, "nothing submitted")


class VerifyCodesTest(PageTest):
  """Two codes that run alone with the same variant: a row each; a program by a value of the points: one line, the path that
  fails said; a {launcher} without a program. (The builds as if done, their programs put in place: copies of /bin/true.)"""
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.write("codes/mini.toml", (sb.cfg_dir / "codes" / "demo.toml").read_text().replace("codes.demo", "codes.mini"))
    sb.set_title("codes", "mini", "Mini app")
    sb.add_study("two", """\
      code = ["demo", "mini"]
      targets = ["local%default"]
      script = "job.sh"
      [axes]
      prog = ["a", "b", "c"]
      """, "#!/bin/bash\n{env}\n{launcher} nice -n 1 \\\n  {prefix}/bin/{prog} --n 1\n")
    sb.add_study("bare", """\
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"
      """, "#!/bin/bash\n{env}\n{launcher} {prefix}/bin/a\n{launcher} -n 2\n")
    with sb.patched_env():
      y = sb.yard()
      try:
        for c, names in (("demo", "abc"), ("mini", "ab")):
          y.x("INSERT INTO builds (code, machine, variant, state, kind, finished) VALUES (?, 'local%default', 'default', 'done', 'build', ?)", (c, time.time()))
          d = Path(y.render(c, "local%default", "default", str(sb.root))["values"]["prefix"]) / "bin"
          d.mkdir(parents=True)
          for x in names:
            shutil.copy("/bin/true", d / x)
      finally:
        y.db.close()

  def test_two_codes(self):
    pg = self.open("#/runs/two/verify")
    rows = pg.locator("#run-view table.runs tr").filter(has=pg.locator("[data-verify]"))
    demo, mini = rows.nth(0), rows.nth(1)
    expect(rows).to_have_count(2)
    expect(demo.locator("td").nth(1)).to_have_text("demo")
    expect(mini.locator("td").nth(1)).to_have_text("Mini app")
    expect(mini.locator("td").nth(3)).to_have_text(re.compile(r"^nice\s*\{prefix\}/bin/\{prog\} \(3 programs\)$"))
    demo.locator("[data-verify]").click()  # (that row alone)
    expect(demo.locator(".badge").first).to_have_text("verified")
    expect(mini.locator(".badge").first).to_have_text("not verified")
    pg.locator('button[data-run="run"]').click()
    pg.locator("dialog.ask [data-rgo]").click()
    gate = pg.locator("dialog.ask", has_text="Not verified")
    expect(gate.locator("li")).to_have_text([re.compile("local%default Mini app:default: not verified")])
    gate.locator('button[value="verify"]').click()  # (only it)
    expect(mini.locator(".badge").first).to_have_text("failed")
    mini.locator("[data-vshow]").click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_contain_text("Mini app:default")
    expect(dl).to_contain_text("line 4: {prefix}/bin/{prog} --n 1")
    expect(dl).to_contain_text(re.compile(r"3 programs [\s\S]*✗ \S+/mini/\S+/bin/c not found\s"))
    # in a shell there: open (it failed), the program that failed first, the others folded; Copy gives its line
    sec = dl.locator("details.guidesec")
    expect(sec).to_have_attribute("open", "")
    steps = sec.locator("ol.guide > li")
    expect(steps.first).to_contain_text("the build's env.sh and the run environment")
    expect(steps.first.locator("pre")).to_have_text(re.compile(r"^source /\S+/studies/two/verify/local\\@default/mini\.default/env\.sh$"))
    bad = steps.filter(has_text="line 4: {prefix}/bin/{prog}").first
    expect(bad.locator("pre")).to_have_text(re.compile(r"^ldd /\S+/mini/\S+/bin/c$"))
    expect(sec.locator("details.guidefold summary")).to_have_text("3 other programs (those that did not fail)")
    expect(sec.locator("details.guidefold ol.guide > li").first).not_to_be_visible()
    line = bad.locator("pre").inner_text()
    bad.locator(".guidecmd button[data-copy]").click()
    expect(pg.locator("#toasts .tmsg").last).to_have_text(f"Copied: {line}")
    self.assertIn(f"\n{line}\n", sec.locator("button", has_text="Copy all").get_attribute("data-copy"))
    dl.locator('button[value="close"]').click()
    demo.locator("[data-vshow]").click()  # (verified: closed)
    expect(dl.locator("details.guidesec")).to_be_visible()
    expect(dl.locator("details.guidesec")).not_to_have_attribute("open", "")
    out = self.sb.cli("study", "verify", "two", "--show", check=False).stdout
    self.assertRegex(out, r"(?s)verified\S*\s+local%default  demo:default.*failed\S*\s+local%default  Mini app:default.*FAILED \{prefix\}/bin/\{prog\} "
                          r"\(line 4\): 3 programs, 1 fail\n\s+\S+/bin/c: not found")
    self.assertEqual(out.count("in a shell there (the check by hand):"), 1)  # (the failed one's)
    self.assertRegex(out, r"\n    in a shell there \(the check by hand\):\n      1\. the build's env.sh and the run environment, as the job loads them\n"
                          r"         source /\S+/verify/local\\@default/mini\.default/env\.sh\n")
    self.assertIn(f"\n         {line}\n", out)
    self.assertEqual(self.sb.cli("study", "verify", "two", "--show", "--commands", check=False).stdout.count("in a shell there"), 2)

  def test_no_program(self):
    """Said in the table and in the state's dialog, before the check and after; never verified."""
    pg = self.open("#/runs/bare/verify")
    row = pg.locator("#run-view table.runs tr").filter(has=pg.locator("[data-verify]"))
    expect(row.locator(".cellerr")).to_have_text("(no program to check)")
    for state in ("not verified", "failed"):
      expect(row.locator(".badge").first).to_have_text(state)
      row.locator("[data-vshow]").click()
      dl = pg.locator("dialog.ask")
      expect(dl).to_contain_text("line 4: {launcher} -n 2")
      expect(dl).to_contain_text("no program found after {launcher}")
      dl.locator('button[value="close"]').click()
      expect(dl).to_have_count(0)
      row.locator("[data-verify]").click()
    self.assertEqual(self.sb.post("/api/study/bare/verify", {"units": [["local%default", "default"]]})["units"][0]["state"], "failed")


if __name__ == "__main__":
  unittest.main()
