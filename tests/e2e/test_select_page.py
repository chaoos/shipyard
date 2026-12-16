"""The results of a selection of runs: downloaded (a table, a ZIP with the files), saved selections; a plot that takes
runs of its own (data); a name for a study's version; warm-up runs Results does not show."""

import csv
import io
import json
import unittest
import urllib.error
import urllib.request
import zipfile
from urllib.parse import quote

from tests.e2e.base import PageTest, expect, page_modules

NAME = "sp"
T = "local%default"
DAY = 1765800000
STUDY = '''name = "{0}"
code = "demo"
targets = ["local%default"]
script = "job.sh"
repeats = 2
warmup = 1

[axes]
n = [1, 2{1}]

[[extract]]
name = "t"
regex = "t (\\\\d+)"

[[extract]]
name = "f"
how = "file"
file = "out.txt"

[[plot]]
name = "mine"
x = "n"
y = ["t"]
data = "tries"

[[plot]]
name = "gone"
x = "n"
y = ["t"]
data = "last week"

[[plot]]
name = "usual"
x = "n"
y = ["t"]
'''


class SelectPageTest(PageTest):
  """sp, 2 repeats, the first a warm-up: a Run (n=1 twice, the first its warm-up; n=2 twice), then a Try of n=1 and n=2 not to
  count; saved: tries. Two versions: n = 3 came later."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study(NAME, STUDY.format(NAME, ""))
    y = sb.yard()
    try:
      v = y.history_current_id("studies", NAME)
      sb.add_study(NAME, STUDY.format(NAME, ", 3"))
      cls.run_, cls.tri = (y.x("INSERT INTO batches (study, kind, created, counts) VALUES (?, ?, ?, ?)", (NAME, k, DAY + i, c))[0]
                           for i, (k, c) in enumerate((("run", 1), ("try", 0))))
      cls.ids = [sb.add_run(y, NAME, slug, queued=DAY + i, batch=b, settings=v)
                 for i, (slug, b) in enumerate((("n=1", cls.run_), ("n=1", cls.run_), ("n=2", cls.run_), ("n=2", cls.run_), ("n=1", cls.tri), ("n=2", cls.tri)))]
      s = y.study(NAME)
      for i, rid in enumerate(cls.ids):
        d = y.local_run_dir(s, y.one("SELECT * FROM runs WHERE id=?", (rid,)))
        d.mkdir(parents=True)
        (d / "stdout").write_text(f"t {i + 1}\n")
        (d / "out.txt").write_text(f"out {i + 1}")
      y.write_results(s, again=True)
    finally:
      y.db.close()

  def setUp(self):
    super().setUp()
    self.sb.post(f"/api/study/{NAME}/selections", {"name": "tries", "data": f"batches:{self.tri}"})

  def fetched(self, path):
    """(status, the name to save it as, the bytes)."""
    try:
      with urllib.request.urlopen(self.url + path, timeout=60) as r:
        return r.status, r.headers.get("Content-Disposition"), r.read()
    except urllib.error.HTTPError as e:
      return e.code, None, e.read()

  def test_downloads(self):
    at = f"/api/study/{NAME}/download/"
    status, name, body = self.fetched(f"{at}results.csv?data={quote(f'batches:{self.tri}')}")
    self.assertEqual((status, [r["run"] for r in csv.DictReader(io.StringIO(body.decode()))]), (200, [str(x) for x in self.ids[4:]]))
    self.assertIn(f'filename="{NAME}-batches-{self.tri}-results.csv"', name)
    self.assertIn(f'filename="{NAME}-tries-results.csv"', self.fetched(f"{at}results.csv?data=tries")[1])
    own = self.fetched(f"{at}results.csv")[2]  # (the folder's)
    self.assertEqual(own, self.fetched(f"{at}results.csv?data=current")[2])
    self.assertEqual([r["run"] for r in csv.DictReader(io.StringIO(own.decode()))], [str(x) for x in self.ids[:4]])
    status, name, body = self.fetched(f"{at}results.zip?data=tries")
    with zipfile.ZipFile(io.BytesIO(body)) as z:
      self.assertIsNone(z.testzip())
      rows = list(csv.DictReader(io.StringIO(z.read("results.csv").decode())))
      self.assertEqual([z.read(r["f"]).decode() for r in rows], ["out 5", "out 6"])
      self.assertNotIn("summary.csv", z.namelist())
    for q, code, why in (("results.csv?data=nope", 404, "no selection saved as 'nope'"), ("results.csv?data=batches:x", 400, "x is no number"),
                         ("summary.csv?data=all", 404, "not combined")):
      with self.subTest(q):
        status, _, body = self.fetched(at + q)
        self.assertEqual(status, code)
        self.assertIn(why, json.loads(body)["error"])

  def test_saved_and_rows(self):
    at = f"/api/study/{NAME}/selections"
    self.assertEqual(self.sb.post(at, {"name": "x", "data": {"use": "latest"}})["selections"], [{"name": "tries", "data": f"batches:{self.tri}"}, {"name": "x", "data": "latest"}])
    self.assertEqual(self.sb.post(at, {"delete": "x"}), self.sb.get(at))
    self.assertEqual(self.sb.post(at, {"name": "all", "data": "all"}, ok=False)[0], 400)
    r = self.sb.get(f"/api/study/{NAME}/results?data=all")
    self.assertEqual((r["data"], len(r["rows"]), r["warm"]), ("all", 6, 2))
    self.assertEqual([x["metrics"]["t"] for x in r["rows"]], [1, 2, 5, 3, 4, 6])

  def test_a_plot_s_own_runs(self):
    """Those of its data, whatever counts; a saved one not there: the current runs, and it says so."""
    pg = self.open(f"#/runs/{NAME}/plot", wait="#pl .plotcard")
    for i in (1, 2):
      if not pg.locator(f'#pl [data-plot="{i}"] .plotfig').count():
        pg.locator(f'#pl [data-plot="{i}"] .subtog').click()
    mine, gone, usual = (pg.locator(f'#pl [data-plot="{i}"]') for i in range(3))
    expect(mine.locator(".plotdata")).to_have_text(f"data: tries (batches:{self.tri}), 2 runs")
    expect(gone.locator(".plotdata")).to_contain_text("data: current")
    expect(gone.locator(".banner.warn").first).to_contain_text("no selection saved as 'last week': the current runs instead")
    expect(usual.locator(".plotdata")).to_have_count(0)
    for card, ts in ((mine, ["5", "6"]), (gone, ["2", "4"]), (usual, ["2", "4"])):  # (without the warm-up ones)
      pts = card.locator("[data-pt]")
      expect(pts).to_have_count(2)
      for j, t in enumerate(ts):
        pts.nth(j).click()
        expect(card.locator(".plotpick td.num")).to_have_text([t])
    mine.locator(".subtog").first.click()
    expect(mine.locator(".plsum")).to_contain_text("data: tries")

  def test_a_value_renamed_in_the_form(self):
    """A plot's data follows: the name of a condition, not a value of the same text."""
    pg = self.open(f"#/runs/{NAME}")
    page_modules(pg)
    data = ["all where n=1|2 state=n m=n", "latest where state=completed n=1", "nn where n=1", "batches:1"]
    self.assertEqual(pg.evaluate("""data => { const f = {axes: [], script: '', plots: data.map(d => ({name: 'p', x: 'n', y: ['t'], data: d}))};
      shipyard.renameValue(f, 'n', 'size'); return f.plots.map(p => p.data); }""", data),
                     ["all where size=1|2 state=n m=n", "latest where state=completed size=1", "nn where n=1", "batches:1"])

  def test_a_version_named(self):
    """In History as the field is left or with Enter, Escape: as it was; shown in a run's view."""
    n = min(v["n"] for v in self.sb.get(f"/api/history/studies/{NAME}")["versions"])
    pg = self.open(f"#/runs/{NAME}/settings", wait="#run-view [data-stoml=history]")
    pg.locator("#run-view [data-stoml=history]").click()
    row = pg.locator(f'#run-view tr[data-hv="{n}"]')
    row.click()
    field = pg.locator("#run-view [data-hname]")
    expect(field).to_have_attribute("aria-label", f"name of version {n}")
    field.fill("before n = 3")
    field.press("Enter")
    expect(row.locator(".vn")).to_have_text(f"v{n} before n = 3")
    field.fill("other")
    field.press("Escape")
    expect(field).to_have_value("before n = 3")
    field.fill("two values")
    pg.locator(f'#run-view tr[data-hv="{n + 1}"]').click()  # (left by a click on another: this one's still)
    expect(row.locator(".vn")).to_have_text(f"v{n} two values")
    expect(field).to_have_attribute("aria-label", f"name of version {n + 1}")
    expect(field).to_have_value("")
    pg = self.open(f"#/runs/{NAME}/run/{self.ids[0]}", wait="#run-detail")
    expect(pg.locator("#run-detail [data-hopen=studies]")).to_have_text(f"study v{n} “two values”")

  def test_warm_up_not_shown(self):
    pg = self.open(f"#/runs/{NAME}/results", wait="#run-view a[download]")
    expect(pg.locator("#run-view")).to_contain_text("2 warm-up runs not shown")
    expect(pg.locator(f'#run-view a[href="/api/study/{NAME}/download/results.zip"]')).to_be_visible()
    pg.locator("#run-view [data-reps=warm]").click()
    expect(pg.locator("#run-view")).not_to_contain_text("not shown")


if __name__ == "__main__":
  unittest.main()
