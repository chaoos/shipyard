"""The tab Data points of a study of data points (static/js/points/grid.js, docs/plan/40-data-points.md §5): a row per data
point (its values, step last), a column per target, a square per repeat coloured by its state (the warm-ups apart), its hover
saying why and which attempt; the filter of the values; the head's counts and the list's by repeat state; bands of whole
machines when the page is narrow; a link to Runs of before lands on it; a study of runs keeps Runs."""

import re

from tests.e2e.base import PageTest, expect

NAME = "dp"
ENVS = ["default", "e2", "e3", "e4", "e5"]
TOML = f"""\
name = "{NAME}"
title = "Points study"
code = "demo"
targets = [{", ".join(f'"local%{e}"' for e in ENVS)}]
repeats = 3
warmup = 1
[axes]
n = [1, 2, 3]
[[step]]
name = "a"
time = "00:05:00"
script = "{{launcher}} {{prefix}}/bin/demo --n {{n}}"
[[step]]
name = "b"
time = "00:05:00"
script = "{{launcher}} {{prefix}}/bin/demo --n {{n}} --b"
"""


class PointsGridTest(PageTest):
  """dp: 3 values of n × 2 steps × 5 environments of local = 30 data points of 3 repeats (1 warm-up). On local%default: n=1 a
  its warm-up and r1 collected, r2 failed (exit 3); n=2 a its warm-up failed, its two repeats not run. demo: a study of runs."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      jobs = 2
      run = {{ scheduler = "slurm", launch = "srun" }}
      """ + "".join(f"[machines.local.envs.{e}]\n" for e in ENVS))
    sb.add_study(NAME, TOML)
    with sb.patched_env():
      y = sb.yard()
      try:
        b = y.x("INSERT INTO batches (study, kind, created, note) VALUES (?, 'collect', 1, 'first')", (NAME,))[0]
        cls.batch = b
        sb.add_attempt(y, NAME, "step=a_n=1", 1, batch=b)
        sb.add_attempt(y, NAME, "step=a_n=1", 2, batch=b)
        cls.failed = sb.add_attempt(y, NAME, "step=a_n=1", 3, "failed", batch=b, exit_code="3:0")
        sb.add_attempt(y, NAME, "step=a_n=2", 1, "failed", batch=b, exit_code="1:0")
        for rep in (2, 3):
          sb.add_attempt(y, NAME, "step=a_n=2", rep, "not run", batch=b, reason="not run: the warm-up failed (exit 1)")
      finally:
        y.db.close()

  def grid(self, hash_=f"#/runs/{NAME}/points"):
    return self.open(hash_, wait="table.pgrid")

  def test_a_square_per_repeat_coloured_by_state_the_warmups_apart(self):
    pg = self.grid()
    self.assertEqual(pg.locator("table.pgrid .q").count(), 30 * 3)
    for cls, n in (("s-collected", 2), ("s-failed", 2), ("s-not-run", 2), ("s-to-do", 84)):
      self.assertEqual(pg.locator(f"table.pgrid .q.{cls}").count(), n, cls)
    self.assertEqual(pg.locator("table.pgrid td.pc .wsep").count(), 30)  # (a warm-up apart in each cell)
    tip = pg.locator(f"table.pgrid .q.s-failed[data-sq$=':3']").get_attribute("title")
    self.assertIn("step=a_n=1 on local%default: r2", tip)
    self.assertIn("failed: exit 3", tip)
    self.assertIn(f"#{self.failed} of Collect #{self.batch}", tip)
    nr = pg.locator("table.pgrid .q.s-not-run").first.get_attribute("title")
    self.assertIn("not run: the warm-up failed (exit 1)", nr)
    # rows: n, then step; the values' columns
    heads = pg.locator("table.pgrid").first.locator("th.vcol").all_inner_texts()
    self.assertEqual(heads, ["n", "step"])
    first = [pg.locator("table.pgrid").first.locator("tbody tr").nth(i).locator("td.vals").all_inner_texts() for i in range(3)]
    self.assertEqual(first, [["1", "a"], ["1", "b"], ["2", "a"]])

  def test_the_filter_of_values(self):
    pg = self.grid()
    rows = lambda: pg.locator("table.pgrid").first.locator("tbody tr")  # noqa: E731
    pg.fill("#pt-q", "n=2")
    expect(rows()).to_have_count(2)
    pg.fill("#pt-q", "step=b n=1")
    expect(rows()).to_have_count(1)
    expect(pg.locator("table.pgrid .q")).to_have_count(5 * 3)
    self.assertEqual(pg.evaluate("document.activeElement.id"), "pt-q")  # (typed on: the field keeps the focus)
    pg.fill("#pt-q", "n=9")
    expect(pg.locator("#pg")).to_contain_text("No data point matches “n=9”")
    pg.fill("#pt-q", "")
    expect(rows()).to_have_count(6)

  def test_counts_by_repeat_state_in_the_head_and_the_list(self):
    pg = self.grid()
    head = pg.locator(".svhead .chips.counts")
    expect(head).to_contain_text("2 collected")
    expect(head).to_contain_text("2 failed")
    expect(head).to_contain_text("84 to do")
    self.assertEqual(head.locator("a").first.get_attribute("href"), f"#/runs/{NAME}/points")
    item = pg.locator(f"#run-items a.item[href='#/runs/{NAME}']")
    expect(item.locator(".chips.small")).to_contain_text("2 collected")
    tabs = pg.locator(".svhead .tabbar").inner_text()
    self.assertIn("Data points", tabs)
    self.assertNotIn("Runs", tabs)
    self.assertEqual(pg.locator(".svhead [data-run='try'], .svhead [data-run='run']").count(), 0)  # (Collect…, not Try and Run)

  def test_a_link_to_runs_of_before_lands_on_data_points(self):
    pg = self.grid(f"#/runs/{NAME}/runs")
    expect(pg).to_have_url(re.compile(rf"#/runs/{NAME}/points$"))

  def test_bands_of_whole_machines_when_narrow(self):
    pg = self.grid()
    self.assertEqual(pg.locator("#pg .mband").count(), 1)
    pg.set_viewport_size({"width": 420, "height": 900})
    expect(pg.locator("#pg .mband")).not_to_have_count(1)
    n = pg.locator("#pg .mband").count()
    self.assertEqual(pg.locator("table.pgrid th.eh").count(), 5)  # (each environment once, in one band or another)
    self.assertEqual(pg.locator("table.pgrid .q").count(), 30 * 3)
    self.assertGreater(n, 1)
    sideways = pg.evaluate("[...document.querySelectorAll('#pg .mband')].some(b => b.scrollWidth > b.clientWidth + 1)")
    self.assertFalse(sideways)

  def test_a_study_of_runs_keeps_runs(self):
    pg = self.open("#/runs/demo/runs", wait="#rt")
    tabs = pg.locator(".svhead .tabbar").inner_text()
    self.assertIn("Runs", tabs)
    self.assertNotIn("Data points", tabs)
    p = next(x for x in self.sb.get(f"/api/study/{NAME}/points")["points"] if x["slug"] == "step=a_n=1" and x["target"] == "local%default")
    self.assertEqual([x["state"] for x in p["slots"]], ["collected", "collected", "failed"])
