"""The matrix of a study's runs (runs/matrix.js, its cells runs/cell.js): each cell what it is (cellKind) as it shows it — a
run that completed, failed, was cancelled, one sbatch refused (failed, the rule's badge beside it), never run (the rule's
why), to run (~nh, never run…); its others opened below the row, each with why it is not shown; a run's cell opens its tab."""

import json
import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules
from tests.unit.test_never import A100, CPU, JOB, P1, P32, P64, QOS_RULE, STUDY
from tests.unit.test_refused import QOS

P2 = "nodes=1x1x1x2_size=64x64x64x128"


class MatrixCellsTest(PageTest):
  """mx: 4 points on two environments, a100's nodes >= 32 never run; runs put in as they ended."""
  name = "mx"

  @classmethod
  def prepare(cls, sb):
    p = sb.cfg_dir / "machines/local.toml"
    p.write_text(p.read_text() + "[machines.local.envs.gpu]\n")
    sb.add_study(cls.name, STUDY.format(cls.name, "", QOS_RULE), JOB)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.ids = {k: cls.put(*k[:2], k[2], **kw) for k, kw in [
        ((CPU, P1, "completed"), {}), ((A100, P1, "failed"), {}), ((A100, P1, "cancelled"), {}),
        ((A100, P32, "submission failed"), {"error": QOS}), ((CPU, P2, "timeout"), {})]}
    except BaseException:
      cls.tearDownClass()
      raise

  @classmethod
  def put(cls, target, slug, state, error=None):
    """A run of slug on target that ended so (in the order put: the newest last): its id."""
    y = cls.sb.yard()
    try:
      s = y.study(cls.name)
      r = next(x for x in y.runs_of(s)[0] if x["point"]["slug"] == slug and x["target"] == target)
      p = r["point"]
      return y.x("INSERT INTO runs (study, target, pkey, rep, slug, point, points, variant, state, error, queued, started, finished) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, 1, 2, 3)",
                 (cls.name, target, p["key"], slug, json.dumps(p["values"]), json.dumps([{"slug": x["slug"], "values": x["values"]} for x in p["subs"]]),
                  r["instance"], state, error))[0]
    finally:
      y.db.close()

  def cells(self, pg):
    """{(target, slug): [cellKind, the td's class, its run id, its first badge]} of every cell of the matrix."""
    page_modules(pg)
    return {tuple(k.split(" ", 1)): v for k, v in pg.evaluate("""() => {
      const t = document.querySelector('#run-view table.runs'), d = shipyard.app.runData, out = {};
      const heads = [...t.querySelectorAll('th.eh')].map(c => c.dataset.t);  // (the targets' columns, the last ones)
      for (const row of shipyard.pointRows(d.runs)) {
        const tr = t.querySelector(`input[data-ptsel="${CSS.escape(row.slug)}"]`).closest('tr');
        for (const target of Object.keys(row.by)) {
          const td = tr.cells[tr.cells.length - heads.length + heads.indexOf(target)], b = td.querySelector('.badge');
          out[target + ' ' + row.slug] = [shipyard.cellKind(row.by[target]), td.className, td.dataset.rid ? +td.dataset.rid : null, b && b.textContent];
        }
      }
      return out; }""").items()}

  def test_a_each_cell_as_it_is(self):
    """C, F, X, refused (F with the rule's badge), N with why, T to run with never run…; every cell's kind as it shows."""
    pg = self.open(f"#/runs/{self.name}/runs", wait="#run-view table.runs")
    got = self.cells(pg)
    ids = self.ids
    self.assertEqual(got[(CPU, P1)], ["C", "rc", ids[(CPU, P1, "completed")], "completed"])
    self.assertEqual(got[(A100, P1)], ["X", "rc", ids[(A100, P1, "cancelled")], "cancelled"])  # (the newest: none counts)
    self.assertEqual(got[(A100, P32)], ["F", "rc", ids[(A100, P32, "submission failed")], "submission failed"])
    self.assertEqual(got[(CPU, P2)], ["F", "rc", ids[(CPU, P2, "timeout")], "timeout"])
    self.assertEqual(got[(A100, P64)][:3], ["N", "nv", None])
    self.assertEqual(got[(CPU, P32)][:3], ["T", "", None])
    self.assertEqual(got[(CPU, P32)][3], "to run")
    for (target, slug), (kind, klass, rid, badge) in got.items():
      with self.subTest(target=target, slug=slug):
        self.assertEqual(kind in "UCFX", rid is not None)
        self.assertEqual(kind == "N", klass == "nv")
        if kind == "T":
          self.assertEqual(badge, "to run")
    t = pg.locator("#run-view table.runs").first
    refused = t.locator(f'td[data-rid="{ids[(A100, P32, "submission failed")]}"]')
    expect(refused.locator(".badge")).to_have_text(["submission failed", "never run"])
    never = t.locator("td.nv").first
    expect(never.locator(".why")).to_have_text("QOSMaxNodePerJobLimit")
    expect(t.locator("tr", has=pg.locator(f'[data-ptsel="{P32}"]')).locator('button[data-run="nevercell"]')).to_have_count(1)

  def test_b_its_others_and_its_tab(self):
    """'1 other ▸' opens the cell's runs below its row (the one shown first, then the newest first, why each is
    not shown); a click on the cell opens its run's tab."""
    pg = self.open(f"#/runs/{self.name}/runs", wait="#run-view table.runs")
    shown, older = self.ids[(A100, P1, "cancelled")], self.ids[(A100, P1, "failed")]
    cell = pg.locator(f'#run-view td[data-rid="{shown}"]')
    btn = cell.locator("button[data-older]")
    expect(btn).to_have_text(re.compile(r"^1 other ▸\s*$"))  # (an older run that failed: not said)
    expect(btn).to_have_attribute("title", re.compile(r"not shown: 1 failed$"))
    btn.click()
    sub = pg.locator("#run-view tr.older")
    expect(sub.locator("tr.rc")).to_have_count(2)
    self.assertEqual([int(x) for x in sub.locator("tr.rc").evaluate_all("rs => rs.map(r => r.dataset.rid)")], [shown, older])
    expect(sub.locator("td[data-why]")).to_have_text(["shown", "failed"])
    expect(pg.locator(f'#run-view td[data-rid="{shown}"] button[data-older]')).to_have_attribute("aria-expanded", "true")
    pg.locator(f'#run-view table.runs td[data-rid="{self.ids[(CPU, P1, "completed")]}"]').first.click(position={"x": 4, "y": 4})
    expect(pg).to_have_url(re.compile(rf"#/runs/{self.name}/run/{self.ids[(CPU, P1, 'completed')]}"))
    expect(pg.locator("#run-detail")).to_be_visible()


if __name__ == "__main__":
  unittest.main()
