"""Verify of a study of data points (runs/verify.py verify_point_units, static/js/runs/verify.js; docs/plan/40-data-points.md
§5): a row per machine, build and step script; Collect… asks first while its machines are not verified (the step scripts,
Collect anyway, Verify first), Cancel collects nothing."""

from tests.e2e.base import PageTest, expect

NAME = "pv"
TOML = f"""\
name = "{NAME}"
code = "demo"
targets = ["local%default"]
repeats = 2
[axes]
n = [1, 2]
[[step]]
name = "a"
time = "00:05:00"
script = "{{launcher}} {{prefix}}/bin/one --n {{n}}"
[[step]]
name = "b"
time = "00:05:00"
script = "{{launcher}} {{prefix}}/bin/two --n {{n}}"
"""


class PointsVerifyTest(PageTest):
  viewport = {"width": 1440, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      run = {{ scheduler = "slurm", launch = "srun" }}
      [machines.local.envs.default]
      """)
    sb.add_study(NAME, TOML)

  def test_a_row_per_step_script(self):
    pg = self.open(f"#/runs/{NAME}/verify", wait="#run-view table.runs")
    head = pg.locator("#run-view table.runs tr").first
    expect(head).to_contain_text("step")
    rows = pg.locator("#run-view table.runs tr")
    expect(rows).to_have_count(3)
    expect(rows.nth(1)).to_contain_text("{prefix}/bin/one")
    expect(rows.nth(2)).to_contain_text("{prefix}/bin/two")
    expect(rows.nth(1).locator("td").nth(2)).to_have_text("a")
    expect(pg.locator("#run-view")).to_contain_text("Each machine's step scripts")
    rows.nth(2).locator("[data-vshow]").click()
    expect(pg.locator("dialog[open]")).to_contain_text("step script, line 1")

  def test_collect_asks_first(self):
    pg = self.open(f"#/runs/{NAME}/points", wait="#run-view [data-ptact='collect']:not([disabled])")
    pg.locator("#run-view [data-ptact='collect']").click()
    go = pg.locator("dialog[open] [data-pcgo]")
    expect(go).to_be_enabled()
    go.click()
    dl = pg.locator("dialog[open]")
    expect(dl).to_contain_text("The step scripts are not verified")
    expect(dl).to_contain_text("step a")
    expect(dl.locator('button[value="anyway"]')).to_have_text("Collect anyway")
    dl.locator('button[value="no"]').click()
    expect(pg.locator("dialog[open]")).to_have_count(0)
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        self.assertEqual(y.q("SELECT COUNT(*) AS n FROM attempts WHERE study=?", (NAME,))[0]["n"], 0)
      finally:
        y.db.close()
