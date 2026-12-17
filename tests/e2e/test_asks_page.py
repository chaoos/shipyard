"""What the page asks a machine that does not answer (tests/support.py slow_ssh): asked in the background, the pane says whom it
waits for, the rest of the page goes on; its error above what was shown, the machine left alone a minute, Retry now asks it."""

from __future__ import annotations
import time

from tests.e2e.base import PageTest, expect, page_modules
from shipyard.common import MARK

PANE = "#run-detail"


class AsksPageTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    cls.ssh = sb.slow_ssh()
    sb.write("machines/far.toml", """\
      [machines.far]
      host = "far.invalid"
      root = "/far/root"
      run = { scheduler = "slurm", launch = "srun" }
      [machines.far.envs.default]
      """)
    sb.write("codes/demo.toml", f'[codes.demo]\npath = "{sb.code}"\nmachines = ["local", "far"]\nbuild_system = "cmake"\n')
    sb.add_study("remote", 'name = "remote"\ncode = "demo"\ntargets = ["far%default"]\nscript = "job.sh"\n\n[axes]\nn = [1, 2]\n')
    with sb.patched_env():
      y = sb.yard()
      cls.rid = sb.add_run(y, "remote", "n=1", "running", run_dir="/far/root/runs/1", submitted=time.time(), finished=None)
      y.db.close()

  def light(self) -> float:
    """How long the page's light state takes now (s)."""
    t = time.monotonic()
    self.sb.get("/api/state?light=1")
    return time.monotonic() - t

  def test_a_machine_that_does_not_answer(self):
    (self.ssh / "answer").write_text(f"hello from far\n{MARK}\n{MARK}\n10\t1\tstdout\n{MARK}\n{MARK}\n")
    (self.ssh / "file").write_text("15 text\nhello from far\n")
    pg = self.open(f"#/runs/remote/run/{self.rid}", wait=PANE)
    expect(pg.locator(PANE)).to_contain_text("hello from far")
    page_modules(pg)
    (self.ssh / "answer").unlink()
    (self.ssh / "file").unlink()
    pg.evaluate("() => { shipyard.loadRunLog().then(shipyard.renderRun); }")
    expect(pg.locator(f"{PANE} .asking")).to_contain_text("asking far…")
    expect(pg.locator(PANE)).to_contain_text("hello from far")  # (what was shown stays)
    self.assertLess(self.light(), 2)
    # (more asks of it than a browser has connections: the page still gets its state)
    pg.evaluate(f"""() => {{ for (let i = 0; i < 8; i++) fetch('/api/run/{self.rid}/ls?where=machine&dir=d' + i, {{headers: {{'X-Shipyard-Ask': '1'}}}}); }}""")
    self.assertLess(pg.evaluate("async () => { const t = performance.now(); await fetch('/api/state?light=1'); return performance.now() - t; }"), 2000)
    for hash_, there in (("#/builds", "#matrix"), ("#/config", "#cfg-list")):
      pg.evaluate(f"location.hash = {hash_!r}")
      expect(pg.locator(there)).to_be_visible()
    self.assertLess(self.light(), 2)
    pg.evaluate(f"location.hash = '#/runs/remote/run/{self.rid}'")
    expect(pg.locator(PANE)).to_be_visible()
    (self.ssh / "go").write_text("")
    err = pg.locator(f"{PANE} .banner.err[role=alert]")
    expect(err).to_contain_text("far: ssh: connect to host far.invalid port 22: Connection timed out", timeout=10000)
    expect(err).to_contain_text("asked again at")
    expect(pg.locator(PANE)).to_contain_text("hello from far")
    expect(pg.locator(f"{PANE} .asking")).to_have_count(0)
    time.sleep(1)  # (the eight end too)
    n = self.sb.logins()
    pg.evaluate("() => { shipyard.loadRunLog().then(shipyard.renderRun); }")
    pg.wait_for_timeout(500)
    self.assertEqual(self.sb.logins(), n, "left alone a minute")
    expect(err).to_contain_text("asked again at")
    err.locator("[data-retry=runlog]").click()
    self.sb.wait_for(lambda: self.sb.logins() == n + 1, 10, every=0.05, msg="Retry now: asked")
    pg.wait_for_timeout(500)
    self.assertEqual(self.sb.logins(), n + 1)
    expect(err).to_contain_text("asked again at")
    pg.errors[:] = [e for e in pg.errors if "status of 400" not in e]  # (its answers)
    pg.close()
