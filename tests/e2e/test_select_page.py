"""The results of a selection of runs: downloaded (a table, a ZIP with the files), saved selections; a plot that takes
runs of its own (data); the Data selector of Results, Post-process and Plot; a name for a study's version; warm-up runs
Results does not show; values that vary together fixed together in Plot; a plot's series and plot series of several values."""

import csv
import io
import json
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import quote, unquote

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

  def rows(self, pg):
    """Results: (the run's Try or Run, the value t) of each row shown."""
    return [(b.strip(), t.strip()) for b, t in pg.eval_on_selector_all(
      "#run-view .detail > .wrap table.runs tr:has(td)", """rs => rs.map(r => { const at = n => [...r.closest('table').rows[0].cells].findIndex(c => c.innerText.trim() === n);
        return [r.cells[at('of')].innerText, r.cells[at('t')].innerText]; })""")]

  def hash_of(self, pg):
    return unquote(pg.evaluate("location.hash"))

  def test_data_chosen(self):
    """Tries and Runs ticked in Results: their rows, its downloads of them; the same in Post-process and Plot, in the URL."""
    pg = self.open(f"#/runs/{NAME}/results", wait="#run-view a[download]")
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(2)
    expect(pg.locator("#data-use option")).to_have_text(["Current", "Latest per point", "Tries and Runs…", "Versions…", "All", "tries"])
    pg.select_option("#data-use", "batches")
    tri, run = f"Try #{self.tri}", f"Run #{self.run_}"
    expect(pg.locator("#run-view table.runs a", has_text=tri)).to_have_count(2)  # (the newest at first, its boxes open)
    self.assertEqual(self.rows(pg), [(tri, "5"), (tri, "6")])
    expect(pg.locator("#run-view table.runs .badge")).to_have_text(["does not count"] * 2)  # (not: outdated)
    self.assertEqual(self.hash_of(pg), f"#/runs/{NAME}/results?data=batches:{self.tri}")
    box = pg.locator(f'[data-dv="batches"][value="{self.run_}"]')
    expect(box).to_be_visible()
    box.focus()
    pg.keyboard.press("Space")
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(4)
    self.assertEqual(self.rows(pg), [(run, "2"), (tri, "5"), (run, "4"), (tri, "6")])  # (without the 2 warm-up ones)
    expect(pg.locator("#run-view")).to_contain_text("2 warm-up runs not shown")
    expect(box).to_be_focused()
    spec = f"batches:{self.run_},{self.tri}"
    self.assertEqual(self.hash_of(pg), f"#/runs/{NAME}/results?data={spec}")
    self.assertEqual({unquote(a.split("?")[1]) for a in pg.eval_on_selector_all("#run-view a[download]", "xs => xs.map(x => x.href)")}, {f"data={spec}"})
    pg.keyboard.press("Escape")  # (its boxes closed, nothing else)
    expect(box).to_be_hidden()
    pg.locator('#run-view [data-rtab="process"]').click()
    expect(pg.locator("#pp-live")).to_contain_text("4 runs (without the warm-up runs)")
    expect(pg.locator("#pp-live")).to_contain_text("of those chosen · 4 taken")
    self.assertEqual(self.hash_of(pg), f"#/runs/{NAME}/process?data={spec}")
    off = pg.locator("#pp-live tr[data-pprun]", has_text="does not count").locator("[data-ppin]")
    expect(off).to_have_count(2)
    expect(off.first).to_be_enabled()  # (of a Try that does not count: ticked, it counts by itself)
    expect(off.first).to_have_attribute("title", re.compile(r"of a Try that is not to count \(tick: this run counts by itself"))
    pg.locator('#run-view [data-rtab="plot"]').click()
    pg.wait_for_selector("#pl .plotcard")
    usual = pg.locator('#pl [data-plot="2"]')
    usual.locator(".subtog").click()
    usual.locator("[data-pt]").first.click()
    expect(usual.locator(".plotpick td.num")).to_have_text(["2", "5"])
    expect(usual.locator("[data-plout]")).to_have_count(0)  # (what is chosen: not by whether it counts)
    expect(pg.locator('#pl [data-plot="0"] .plotdata')).to_contain_text("data: tries")  # (its own)
    pg.select_option("#data-use", "current")
    expect(usual.locator(".plotpick")).to_have_count(0)
    usual.locator("[data-pt]").first.click()
    expect(usual.locator(".plotpick td.num")).to_have_text(["2"])
    expect(usual.locator("[data-plout]")).to_have_count(1)
    self.assertEqual(self.hash_of(pg), f"#/runs/{NAME}/plot")
    pg = self.open(f"#/runs/{NAME}/plot?data=latest", wait="#pl .plotcard")  # (by its URL)
    expect(pg.locator("#data-use")).to_have_value("latest")

  def test_no_paths_of_kept_outputs(self):
    """The columns of All are those of Current: what the study takes (a file's text too), not where the outputs kept are."""
    pg = self.open(f"#/runs/{NAME}/results?data=all", wait="#run-view table.runs")
    expect(pg.locator("#run-view table.runs th", has_text="version")).to_have_count(1)
    th = pg.locator("#run-view table.runs th").all_inner_texts()
    self.assertEqual([x for x in th if x.split("\n")[0] in ("t", "f", "stdout", "stderr")], ["t", "f"], th)

  def test_data_filtered(self):
    """Conditions: begun with nothing ticked, one with its boxes, gone with the last of them or ✕; in what is shown."""
    pg = self.open(f"#/runs/{NAME}/results?data=all", wait="#run-view a[download]")
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(4)
    pg.select_option("#data-add", "submitted_as")
    boxes = pg.locator('[data-dv="w-submitted_as"]')
    expect(boxes).to_have_count(2)
    self.assertEqual(self.hash_of(pg), f"#/runs/{NAME}/results?data=all")
    pg.locator('[data-dv="w-submitted_as"][value="try"]').check()
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(2)
    pg.select_option("#data-add", "n")
    pg.locator('[data-dv="w-n"][value="2"]').check()
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(1)
    self.assertEqual(self.hash_of(pg), f"#/runs/{NAME}/results?data=all where submitted_as=try n=2")
    expect(pg.locator("#databar code")).to_have_text("all where submitted_as=try n=2")
    pg.locator('[data-dwrm="submitted_as"]').click()
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(2)
    pg.locator('#data-d-w-n summary').click()
    pg.locator('[data-dv="w-n"][value="2"]').uncheck()
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(4)
    self.assertEqual(self.hash_of(pg), f"#/runs/{NAME}/results?data=all")

  def test_data_saved(self):
    """Save as… a name: in the list, in the URL; changed: no longer it; deleted: what it was stays chosen."""
    pg = self.open(f"#/runs/{NAME}/results?data=versions:1", wait="#run-view a[download]")
    pg.locator("[data-dsave]").click()
    dl, ok = pg.locator("dialog.ask"), pg.locator("dialog.ask button.primary")
    expect(ok).to_be_disabled()
    dl.locator("input").fill("all")
    expect(ok).to_be_disabled()  # (a selection itself)
    dl.locator("input").fill("tries")
    expect(dl).to_contain_text("It replaces the one saved as “tries”")
    dl.locator("input").fill("with two values")
    dl.locator("input").press("Enter")
    expect(dl).to_have_count(0)
    expect(pg.locator("#data-use")).to_have_value("=with two values")
    self.assertEqual(self.hash_of(pg), f"#/runs/{NAME}/results?data=with two values")
    self.assertIn({"name": "with two values", "data": "versions:1"}, self.sb.get(f"/api/study/{NAME}/selections")["selections"])
    pg.once("dialog", lambda d: d.accept())
    pg.locator("[data-dforget]").click()
    expect(pg.locator("#data-use")).to_have_value("versions")
    self.assertEqual(self.sb.get(f"/api/study/{NAME}/selections")["selections"], [{"name": "tries", "data": f"batches:{self.tri}"}])

  def test_data_not_there(self):
    """What the URL names is not there, or only a part of it: said, another can be chosen."""
    pg = self.open(f"#/runs/{NAME}/results?data=last%20week", wait="#run-view .banner.err")
    expect(pg.locator("#run-view .banner.err")).to_contain_text("no selection saved as 'last week'")
    expect(pg.locator("#data-use option:checked")).to_have_text("last week (not there)")
    self.assertEqual([e for e in pg.errors if "404" not in e], [])  # (its answer: not found)
    pg.errors.clear()
    pg.select_option("#data-use", "all")
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(4)
    pg = self.open(f"#/runs/{NAME}/results?data=batches:{self.tri},999", wait="#databar .banner.warn")
    expect(pg.locator("#databar .banner.warn")).to_have_text("no Try or Run #999 (deleted?)")
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(2)

  def test_no_answer(self):
    """The results of what is chosen not answered: said, Retry asks again."""
    pg = self.open(f"#/runs/{NAME}/results", wait="#run-view a[download]")
    pg.route("**/results?data=*", lambda r: r.fulfill(status=500, content_type="application/json", body='{"error": "no luck"}'))
    pg.select_option("#data-use", "all")
    expect(pg.locator("#run-view .banner.err")).to_contain_text("no luck")
    pg.unroute("**/results?data=*")
    pg.locator("#run-view .banner.err button", has_text="Retry").click()
    expect(pg.locator("#run-view table.runs tr:has(td)")).to_have_count(4)
    self.assertEqual([e for e in pg.errors if "500" not in e], [])
    pg.errors.clear()

  def test_series_by_version_and_batch(self):
    """Old and new beside each other: a line per version, or per Try or Run, by the names they have."""
    pg = self.open(f"#/runs/{NAME}/plot?data=all", wait="#pl .plotcard")
    usual = pg.locator('#pl [data-plot="2"]')
    usual.locator(".subtog").click()
    expect(usual.locator(".banner.warn")).to_have_count(0)  # (a point of several Tries and Runs: as its repeats are)
    usual.locator("#pl2-series summary").click()
    usual.locator('[data-pser="series"][value="batch"]').check()
    expect(usual.locator(".plotfig svg")).to_contain_text(re.compile(rf"batch=Run #{self.run_}.*batch=Try #{self.tri}"))
    usual.locator("[data-pt]").first.click()
    expect(usual.locator(".plotpick td.num")).to_have_text(["2"])

  def test_data_phone_width(self):
    self.viewport = {"width": 420, "height": 900}
    pg = self.open(f"#/runs/{NAME}/results?data=batches:{self.tri}", wait="#run-view a[download]")
    pg.locator("#data-d-batches summary").click()
    expect(pg.locator('[data-dv="batches"]').first).to_be_visible()
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 420)

  def test_a_value_renamed_in_the_form(self):
    """A plot's data follows: the name of a condition, not a value of the same text."""
    pg = self.open(f"#/runs/{NAME}/runs")
    page_modules(pg)
    data = ["all where n=1|2 state=n m=n", "latest where state=completed n=1", "nn where n=1", "batches:1"]
    self.assertEqual(pg.evaluate("""data => { const f = {axes: [], script: '', plots: data.map(d => ({name: 'p', x: 'n', y: ['t'], data: d}))};
      shipyard.renameValue(f, 'n', 'size'); return f.plots.map(p => p.data); }""", data),
                     ["all where size=1|2 state=n m=n", "latest where state=completed size=1", "nn where n=1", "batches:1"])
    self.assertEqual(pg.evaluate("""() => { const f = {axes: [], script: '', plots: [{name: 'p', x: 'm', y: ['t'], series: ['m2', 'n'], panels: 'n'}]};
      shipyard.renameValue(f, 'n', 'size'); return [f.plots[0].series, f.plots[0].panels]; }"""), [["m2", "size"], "size"])  # (series of several too)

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

  def test_the_repeats_shown_are_no_change(self):
    """Ticked in Plot: Save keeps them, but leaving does not ask; the same in the study's other tabs."""
    pg = self.open(f"#/runs/{NAME}/plot", wait="#pl .plotcard")
    asked = []
    pg.on("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    pg.locator("#pl [data-reps=warm]").click()
    expect(pg.locator("#pl [data-plsave]")).to_be_enabled()
    expect(pg.locator("#pl")).to_contain_text("shown with other repeats than saved")
    pg.locator('[data-rtab="results"]').click()
    expect(pg.locator("#run-view [data-reps=warm]")).to_be_checked()
    pg.locator('[data-rtab="plot"]').click()
    expect(pg.locator("#pl [data-reps=warm]")).to_be_checked()
    pg.locator("#nav-builds").click()
    expect(pg.locator("#v-builds")).to_be_visible()
    self.assertEqual(asked, [])


PAIRED = '''name = "pz"
code = "demo"
targets = ["local%default"]
script = "job.sh"

[axes]
n = [1, 2]

[zip]
kind = ["strong", "weak"]
w = [0, 1]

[[extract]]
name = "t"
regex = "t (\\\\d+)"

[[plot]]
name = "free"
x = "n"
y = ["t"]

[[plot]]
name = "half"
x = "n"
y = ["t"]
fixed = {kind = "weak"}
'''


class PairedPlotTest(PageTest):
  """pz: kind and w paired ([zip]), a run of each point. One fixed fixes the other, all frees both; one x decides is not
  offered; a saved plot with one of them fixed shows the other as going with it, unchanged."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("pz", PAIRED)
    y = sb.yard()
    try:
      s = y.study("pz")
      for i, slug in enumerate(r["point"]["slug"] for r in y.runs_of(s)[0]):
        d = y.local_run_dir(s, y.one("SELECT * FROM runs WHERE id=?", (sb.add_run(y, "pz", slug, queued=DAY + i),)))
        d.mkdir(parents=True)
        (d / "stdout").write_text(f"t {i + 1}\n")
      y.write_results(s, again=True)
    finally:
      y.db.close()

  def test_fixed_together(self):
    pg = self.open("#/runs/pz/plot", wait="#pl .plotcard svg [data-pt]")
    card = pg.locator('#pl [data-plot="0"]')
    kind, w = card.locator('[data-pfix="kind"]'), card.locator('[data-pfix="w"]')
    expect(card.locator(".banner.warn")).to_contain_text("different kind (with w): fix it")  # (the pair named once)
    kind.select_option("weak")
    expect(w).to_have_value("1")
    w.select_option("0")
    expect(kind).to_have_value("strong")
    kind.select_option("")
    expect(w).to_have_value("")
    expect(kind).to_have_value("")
    w.select_option("1")
    expect(kind).to_have_value("weak")
    expect(card.locator(".banner.warn")).to_have_count(0)
    pg.locator("#pl [data-plsave]").click()
    expect(pg.locator("#pl [data-plsave]")).to_be_disabled()  # (disabled while it is saved too: the file waited for)
    fixed = lambda: tomllib.loads((self.sb.studies / "pz" / "study.toml").read_text())["plot"][0].get("fixed")
    self.assertEqual(self.sb.wait_for(fixed, 10, msg="saved"), {"kind": "weak", "w": 1})
    card.locator('[data-pk="x"]').select_option("kind")  # (x decides w: neither is fixed, w is not offered)
    expect(card.locator('[data-pfix="kind"]')).to_have_count(0)
    expect(card.locator('[data-pfix="w"]')).to_have_count(0)
    expect(card.locator('[data-pfix="n"]')).to_have_count(1)
    self.assertEqual(pg.errors, [])

  def test_saved_with_one_of_them(self):
    pg = self.open("#/runs/pz/plot", wait="#pl .plotcard")
    card = pg.locator('#pl [data-plot="1"]')
    card.locator(".subtog").click()
    w = card.locator('[data-pfix="w"]')
    expect(w).to_have_value("")
    expect(w.locator("option:checked")).to_have_text("1 (with kind)")
    self.assertIn("goes with kind = weak", w.locator("xpath=..").get_attribute("title"))
    expect(pg.locator("#pl [data-plsave]")).to_be_disabled()  # (looking changes nothing)
    self.assertEqual(pg.errors, [])


SEVERAL = '''name = "ms"
code = "demo"
targets = ["local%default"]
script = "job.sh"

[axes]
n = [1, 2]
a = [1, 2]
b = ["x", "y"]

[[extract]]
name = "t"
regex = "t (\\\\d+)"

[[plot]]
name = "one"
x = "n"
y = ["t"]
series = "a"
fixed = {b = "x"}
colors = {"a=2" = "#123456"}

[[plot]]
name = "free"
x = "n"
y = ["t"]
'''


class SeveralNamesPlotTest(PageTest):
  """ms: n, a, b, a run of each point but those of a = 2, b = y. A line, a plot per combination there is of the names ticked;
  one name as it always was."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("ms", SEVERAL)
    y = sb.yard()
    try:
      s = y.study("ms")
      for i, r in enumerate(r for r in y.runs_of(s)[0] if (r["point"]["values"]["a"], r["point"]["values"]["b"]) != (2, "y")):
        d = y.local_run_dir(s, y.one("SELECT * FROM runs WHERE id=?", (sb.add_run(y, "ms", r["point"]["slug"], queued=DAY + i),)))
        d.mkdir(parents=True)
        (d / "stdout").write_text(f"t {i + 1}\n")
      y.write_results(s, again=True)
    finally:
      y.db.close()

  def test_lines_of_several(self):
    pg = self.open("#/runs/ms/plot", wait="#pl .plotcard svg [data-pt]")
    page_modules(pg)
    keys = """p => shipyard.plotData(p).lines.map(l => [l.label, l.key, l.shown])"""
    one = {"name": "x", "x": "n", "y": ["t"]}
    self.assertEqual(pg.evaluate(keys, {**one, "series": "a"}), [["a=1", "1", "a=1"], ["a=2", "2", "a=2"]])
    self.assertEqual(pg.evaluate(keys, {**one, "series": ["a"]}), pg.evaluate(keys, {**one, "series": "a"}))  # (a list of one: the same keys)
    self.assertEqual([x[0] for x in pg.evaluate(keys, {**one, "series": ["a", "b"]})], ["a=1 · b=x", "a=1 · b=y", "a=2 · b=x"])  # (those there are)
    self.assertEqual([x[0] for x in pg.evaluate(keys, {**one, "series": ["b", "a"]})], ["b=x · a=1", "b=x · a=2", "b=y · a=1"])  # (in the order ticked)
    self.assertEqual(pg.evaluate("p => shipyard.plotLineLabel(p)", {**one, "series": ["machine", "a"]}), "{machine} · a={a}")
    card = pg.locator('#pl [data-plot="0"]')
    expect(card.locator('[data-pcol="a=2"]')).to_have_value("#123456")  # (a saved plot's colours, as they were)
    expect(card.locator("#pl0-series summary")).to_have_text("a")
    self.assertEqual(pg.errors, [])

  def test_ticked_and_saved(self):
    """Two boxes one after the other, the dropdown open; saved as a list, one as a text; the others leave what x takes."""
    pg = self.open("#/runs/ms/plot", wait="#pl .plotcard")
    card = pg.locator('#pl [data-plot="1"]')
    card.locator(".subtog").click()
    card.locator("#pl1-series summary").click()
    card.locator('[data-pser="series"][value="b"]').check()
    expect(card.locator("#pl1-series")).to_have_attribute("open", "")
    expect(card.locator('[data-pser="series"][value="b"]')).to_be_focused()
    card.locator('[data-pser="series"][value="a"]').check()
    expect(card.locator("#pl1-series summary")).to_have_text("b, a")
    expect(card.locator('[data-pser="series"]:checked')).to_have_count(2)
    expect(card.locator('[data-pser="panels"]')).to_have_count(0)  # (n is x, a and b the series: none of them)
    expect(card.locator(".plotfig svg")).to_contain_text("b=y · a=1")
    expect(card.locator(".plsum")).to_have_text(re.compile("a line per b, a"))
    pg.keyboard.press("Escape")
    expect(card.locator("#pl1-series")).not_to_have_attribute("open", "")
    pg.locator("#pl [data-plsave]").click()
    expect(pg.locator("#pl")).to_contain_text("as saved")
    toml = lambda: tomllib.loads((self.sb.studies / "ms" / "study.toml").read_text())["plot"][1]  # noqa: E731
    self.assertEqual(toml()["series"], ["b", "a"])
    card.locator('[data-pk="x"]').select_option("a")  # (x: no longer of the series)
    expect(card.locator("#pl1-series summary")).to_have_text("b")
    pg.locator("#pl [data-plsave]").click()
    expect(pg.locator("#pl")).to_contain_text("as saved")
    self.assertEqual((toml()["x"], toml()["series"]), ("a", "b"))
    self.assertEqual(pg.errors, [])

  def test_plot_series_of_two(self):
    """A plot per combination there is: their titles, a column each in the data, the script compiles (one name too)."""
    pg = self.open("#/runs/ms/plot", wait="#pl .plotcard")
    card = pg.locator('#pl [data-plot="1"]')
    card.locator(".subtog").click()
    card.locator("#pl1-panels summary").click()
    card.locator('[data-pser="panels"][value="a"]').check()
    card.locator('[data-pser="panels"][value="b"]').check()
    expect(card.locator(".plotfig svg > svg > text:first-of-type")).to_have_text(["a = 1 · b = x", "a = 1 · b = y", "a = 2 · b = x"])
    expect(card.locator('[data-pk="panel_title"]')).to_have_attribute("placeholder", "a = {a} · b = {b}")
    pg.evaluate("() => { URL.createObjectURL = b => { window.dlBlob = b; return '#'; }; HTMLAnchorElement.prototype.click = () => {}; }")  # (a download: what it would save)
    got = lambda kind: (card.locator(f'[data-pldl="{kind}"]').click(), pg.evaluate("window.dlBlob.text()"))[1]  # noqa: E731
    rows = list(csv.DictReader(io.StringIO(got("csv"))))
    self.assertEqual(list(rows[0])[:3], ["a", "b", "series"])
    self.assertEqual(sorted({(r["a"], r["b"]) for r in rows}), [("1", "x"), ("1", "y"), ("2", "x")])
    for panels in (["a", "b"], ["a"]):
      with self.subTest(panels=panels):
        if panels == ["a"]:
          card.locator("#pl1-panels summary").click()  # (closed by the click on a download)
          card.locator('[data-pser="panels"][value="b"]').uncheck()
          expect(card.locator(".plotfig svg > svg > text:first-of-type")).to_have_text(["a = 1", "a = 2"])
        script = got("py")
        compile(script, "plot.py", "exec")
        self.assertIn('[r["a"], r["b"]] == key' if len(panels) > 1 else 'r["a"] == key', script)
    self.assertEqual(pg.errors, [])

  def test_pdf(self):
    """A plot as PDF, all of them in one (a page each, closed ones too, those without points left out): the text of the
    SVG as text in it."""
    pg = self.open("#/runs/ms/plot", wait="#pl .plotcard svg [data-pt]")
    card = pg.locator('#pl [data-plot="0"]')
    texts = pg.evaluate("() => [...document.querySelectorAll('#pl [data-plot=\"0\"] .plotfig svg text')].map(t => t.textContent)")
    self.assertIn("a=2", texts)

    pg.evaluate("() => { URL.createObjectURL = b => { window.dlBlob = b; return '#'; }; HTMLAnchorElement.prototype.click = function () { window.dlName = this.download; }; }")  # (a download: what it would save)

    def pdf(button):
      pg.evaluate("() => { window.dlBlob = null; }")
      button.click()
      pg.wait_for_function("() => window.dlBlob")
      name, kind, b = pg.evaluate("async () => [window.dlName, window.dlBlob.type, Array.from(new Uint8Array(await window.dlBlob.arrayBuffer()))]")
      self.assertEqual(kind, "application/pdf")
      return name, bytes(b)
    name, one = pdf(card.locator('[data-pldl="pdf"]'))
    self.assertEqual(name, "ms-one.pdf")
    self.assertTrue(one.startswith(b"%PDF-1.4") and one.endswith(b"%%EOF\n"))
    self.assertIn(b"/Count 1 ", one)
    if shutil.which("pdftotext"):
      with tempfile.TemporaryDirectory() as d:
        (Path(d) / "a.pdf").write_bytes(one)
        got = subprocess.run(["pdftotext", str(Path(d) / "a.pdf"), "-"], capture_output=True, text=True, timeout=60).stdout
      self.assertEqual([t for t in texts if t not in got], [])
    page_modules(pg)
    pg.evaluate("() => shipyard.app.runPlot.plots.push({name: 'none', x: 'n', y: ['t'], fixed: {b: 'zz'}})")  # (no run has it)
    expect(card.locator(".plotfig")).to_have_count(1)
    expect(pg.locator('#pl [data-plot="1"] .plotfig')).to_have_count(0)  # (closed: in it all the same)
    name, all_ = pdf(pg.locator("#pl [data-plpdf]"))
    self.assertEqual(name, "ms-plots.pdf")
    self.assertIn(b"/Count 2 ", all_)
    self.assertEqual(all_.count(b"/Type /Page "), 2)
    expect(pg.locator("#toasts .tmsg").last).to_have_text("1 plot without points left out")
    self.assertEqual(pg.errors, [])


if __name__ == "__main__":
  unittest.main()
