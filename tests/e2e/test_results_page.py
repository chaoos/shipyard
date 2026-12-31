"""The Results tab (runs/results.js): its rows numbered as they came, the numbers kept; how many data points, repeats and
values; each column's filter (values ticked with their counts, a range, with or without a value), the search over all
columns, both together, taken back; pages; these rows downloaded; on a phone."""

import csv
import re
import unittest

from tests.e2e import test_phone as phone
from tests.e2e.base import PageTest, expect

NAME = "many"
TOML = f'''\
name = "{NAME}"
code = "demo"
targets = ["local%default", "local%e2"]
repeats = 3
warmup = 1
[axes]
n = [1, 2, 4, 8]
L = [16]
[[step]]
name = "a"
time = "00:05:00"
script = "{{launcher}} true"
[[step.output]]
name = "bench"
path = "bench.csv"
[[step]]
name = "b"
time = "00:05:00"
script = "{{launcher}} true"
[[extract]]
name = "time"
how = "csv"
file = "bench"
column = "time"
step = "a"
by = ["Kernel", "Nf"]
[[extract]]
name = "time"
regex = "t=([0-9.]+)"
step = "b"
[[extract]]
name = "iters"
regex = "iters=([0-9]+)"
step = "b"
'''
KERNELS, NFS, NS = ("M", "MMdag", "Mdag"), (1, 2), (1, 2, 4, 8)


def study(sb):
  """4 n on 2 targets, 3 repeats and a warm-up of each: of step a 6 results each (Kernel × Nf), of b one, iters on local%default only."""
  sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      jobs = 2
      run = {{ scheduler = "slurm", launch = "srun" }}
      [machines.local.envs.default]
      [machines.local.envs.e2]
      """)
  sb.add_study(NAME, TOML)
  with sb.patched_env():
    y = sb.yard()
    try:
      s, ids = y.study(NAME), {}
      for target in ("local%default", "local%e2"):
        for step in "ab":
          for n in NS:
            for rep in (1, 2, 3, 4):
              i = ids[(target, step, n, rep)] = sb.add_attempt(y, NAME, f"step={step}_n={n}_L=16", rep, target=target)
              d = y.attempt_local(s, y.q("SELECT * FROM attempts WHERE id=?", (i,))[0])
              d.mkdir(parents=True, exist_ok=True)
              (d / "stdout").write_text(f"t={3 / n}\n" + (f"iters={100 + n}\n" if target == "local%default" else ""))
              if step == "a":
                (d / "bench.csv").write_text("Kernel,Nf,time\n" + "".join(f"{k},{f},{(1 + j) * f * (1 + rep / 100) / n:.5f}\n" for j, k in enumerate(KERNELS) for f in NFS))
      y.write_results(s, again=True)
      return ids
    finally:
      y.db.close()


ROWS = 2 * 4 * 3 * 6 + 2 * 4 * 3  # (step a, step b)
CELLS = "l => [...document.querySelectorAll('#res-tab table.res tr:has(td)')].map(tr => tr.cells[l].innerText.trim())"


class ResultsTabTest(PageTest):
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    cls.ids = study(sb)

  def setUp(self):
    super().setUp()
    self.pg = self.open(f"#/runs/{NAME}/results", wait="#res-tab table.res tr:has(td)")

  def col(self, title):
    """The texts of a column on the page shown."""
    heads = self.pg.evaluate("[...document.querySelectorAll('#res-tab th')].map(e => e.querySelector('.ptsort') ? e.querySelector('.ptsort').innerText : e.innerText)")
    return self.pg.evaluate(CELLS, heads.index(title))

  def counts(self, text):
    expect(self.pg.locator("#res-n")).to_have_text(re.compile(r"\s*→\s*".join(map(re.escape, text.split(" → ")))))

  def pane(self, key):
    self.pg.locator(f'#res-tab [data-resf="{key}"]').click()
    p = self.pg.locator("#res-pane")
    expect(p).to_be_visible()
    return p

  def test_counts_numbers_pages(self):
    pg = self.pg
    self.counts(f"16 data points → 48 repeats → {ROWS + 12} values of 2 metrics")  # (iters: step b's, on one target)
    expect(pg.locator("#res-n span[title*='iters: 12']")).to_have_attribute("title", re.compile(rf"time: {ROWS}\niters: 12"))
    expect(pg.locator("#res .same")).to_have_text("the same in all: L 16")  # (not a column)
    self.assertNotIn("L", pg.locator("#res-tab th").all_inner_texts())
    self.assertEqual(self.col("#"), [str(i) for i in range(1, 101)])
    expect(pg.locator("#res-pages")).to_contain_text(f"1–100 of {ROWS} rows")
    pg.locator('#res-pages [data-respage="next"]').click()
    expect(pg.locator("#res-pages")).to_contain_text(f"101–{ROWS} of {ROWS} rows")
    self.assertEqual(self.col("#"), [str(i) for i in range(101, ROWS + 1)])
    pg.locator('#res-pages [data-ressize="50"]').click()  # (the first row shown stays)
    self.assertEqual(self.col("#")[0], "101")
    pg.locator('#res-pages [data-ressize="500"]').click()
    self.assertEqual(len(self.col("#")), ROWS)
    pg.reload(wait_until="load")  # (kept in the browser)
    pg.wait_for_selector("#res-tab table.res tr:has(td)")
    self.assertEqual(len(self.col("#")), ROWS)
    pg.locator('[data-reps="warm"]').click()  # (the warm-ups too: counted, numbered with them)
    self.counts(f"16 data points → 64 repeats → {ROWS // 3 * 4 + 16} values of 2 metrics")

  def test_sorted_the_numbers_stay(self):
    pg = self.pg
    pg.locator('[data-ressize="500"]').first.click()
    was = dict(zip(self.col("#"), zip(self.col("target"), self.col("n"), self.col("Kernel"), self.col("time"))))
    head = pg.locator("#res-tab th", has=pg.locator('[data-ressort="time"]'))
    pg.locator('[data-ressort="time"]').click()
    expect(head).to_have_attribute("aria-sort", "ascending")
    ts = [float(x) for x in self.col("time")]
    self.assertEqual(ts, sorted(ts))
    self.assertNotEqual(self.col("#")[:5], ["1", "2", "3", "4", "5"])
    self.assertEqual(dict(zip(self.col("#"), zip(self.col("target"), self.col("n"), self.col("Kernel"), self.col("time")))), was)
    pg.locator('[data-ressort="time"]').click()
    expect(head).to_have_attribute("aria-sort", "descending")
    ts = [float(x) for x in self.col("time")]
    self.assertEqual(ts, sorted(ts, reverse=True))
    pg.locator('[data-ressort="time"]').click()  # (as they came)
    expect(head).not_to_have_attribute("aria-sort", re.compile("."))
    self.assertEqual(self.col("#")[:3], ["1", "2", "3"])

  def test_values_ticked(self):
    pg = self.pg
    p = self.pane("Kernel")
    expect(p.locator("h4")).to_contain_text("4 values")
    expect(p.locator(".reslist label")).to_have_text([re.compile(x) for x in ("all", r"^\s*M\s+48", r"Mdag\s+48", r"MMdag\s+48", r"\(none\)\s+24")])  # (none: step b)
    p.locator("[data-resall]").click()
    expect(pg.locator(".resnone")).to_have_text("No row is as the filters ask.")
    self.counts("0 of 16 data points → 0 of 48 repeats")
    p.locator('[data-resval="M"]').check()
    p.locator('[data-resval="Mdag"]').check()
    self.assertEqual(set(self.col("Kernel")), {"M", "Mdag"})
    self.counts(f"8 of 16 data points → 24 of 48 repeats → 96 of {ROWS + 12} values of 2 metrics")
    self.assertTrue(p.locator("[data-resall]").evaluate("e => e.indeterminate"))
    expect(pg.locator(".reschip")).to_have_text("Kernel: M, Mdag")
    pg.locator('#res-tab [data-resf="Kernel"]').click()  # (its own sign: closed)
    expect(p).not_to_be_visible()
    # another column's: its counts are of the rows this one leaves
    p = self.pane(".target")
    expect(p.locator(".reslist label").nth(1)).to_have_text(re.compile(r"local%default\s+48"))
    p.locator('[data-resval="local%e2"]').uncheck()
    self.counts(f"4 of 16 data points → 12 of 48 repeats → 48 of {ROWS + 12} values of 2 metrics")
    pg.keyboard.press("Escape")
    expect(p).not_to_be_visible()
    expect(pg.locator('#res-tab [data-resf=".target"]')).to_be_focused()
    expect(pg.locator(".reschip")).to_have_text(["target: local%default", "Kernel: M, Mdag"])
    pg.locator('.reschip [data-resclear=".target"]').click()
    expect(pg.locator(".reschip")).to_have_text(["Kernel: M, Mdag"])
    pg.locator("[data-resnone]").click()
    self.counts(f"16 data points → 48 repeats → {ROWS + 12} values")
    expect(pg.locator(".reschip")).to_have_count(0)

  def test_a_range_and_the_missing(self):
    pg = self.pg
    p = self.pane("time")
    expect(p.locator(".reshist i")).to_have_count(26)
    p.locator("[data-resmin]").fill("0.5")
    p.locator("[data-resmax]").fill("1")
    ts = [float(x) for x in self.col("time")]
    self.assertTrue(ts and all(0.5 <= t <= 1 for t in ts), ts)
    expect(p.locator("[data-resmax]")).to_be_focused()  # (typed in while the table is drawn anew)
    expect(pg.locator(".reschip")).to_have_text("time: 0.5 – 1")
    p.locator("[data-resmax]").fill("one")  # (no number: said, not asked)
    expect(p.locator("[data-resmax]")).to_have_attribute("aria-invalid", "true")
    expect(pg.locator(".reschip")).to_have_text("time ≥ 0.5")
    p.locator("[data-resclear]").click()
    expect(p.locator("[data-resmin]")).to_have_value("")
    p = self.pane("iters")
    expect(p.locator(".resmiss button")).to_have_text([re.compile(x) for x in ("all rows", r"with a value\s+12", rf"without\s+{ROWS - 12}")])
    p.locator('[data-resmiss="with"]').click()
    self.assertEqual(len(self.col("#")), 12)
    self.assertNotIn("-", self.col("iters"))
    p.locator('[data-resmiss="without"]').click()
    self.assertEqual(set(self.col("iters")), {"-"})
    expect(pg.locator(".reschip")).to_have_text("iters: without a value")

  def test_search(self):
    pg, q = self.pg, self.pg.locator("#res-q")
    q.fill("e2 n>=4 Kernel=M,Mdag Nf=2")
    self.assertEqual({(a, b, c, d) for a, b, c, d in zip(self.col("target"), self.col("n"), self.col("Kernel"), self.col("Nf"))},
                     {("local%e2", n, k, "2") for n in ("4", "8") for k in ("M", "Mdag")})  # (M: not MMdag)
    self.counts("2 of 16 data points → 6 of 48 repeats → 12 of")
    expect(q).to_be_focused()
    nums = self.col("#")
    p = self.pane("Kernel")  # (and a column's filter: both)
    expect(p.locator('.reslist label', has=pg.locator('[data-resval="MMdag"]'))).to_have_class("zero")
    p.locator('[data-resval="M"]').uncheck()
    self.assertEqual(set(self.col("Kernel")), {"Mdag"})
    self.assertLess(set(self.col("#")), set(nums))
    pg.keyboard.press("Escape")
    q.fill("nope=3")
    expect(pg.locator(".resnone")).to_have_text("No column nope: a name is one of the heads above.")
    # Back: what is asked stays while the study is open; a panel open goes
    q.fill("L=16 step=b")
    self.assertEqual(len(self.col("#")), 24)
    self.pane("n")
    pg.evaluate("location.hash = location.hash.replace('/results', '/overview')")
    expect(pg.locator("#ov")).to_be_visible()
    expect(pg.locator("#res-pane")).not_to_be_visible()
    pg.go_back()
    expect(q).to_have_value("L=16 step=b")

  def test_these_rows_downloaded(self):
    pg = self.pg
    expect(pg.locator("[data-resdl]")).to_have_count(0)
    pg.locator("#res-q").fill("step=a Kernel=Mdag n<=2")
    pg.locator('[data-ressort="time"]').click()
    pg.locator('[data-ressort="time"]').click()
    b = pg.locator("[data-resdl]")
    expect(b).to_have_text("Download these 24 rows")
    with pg.expect_download() as dl:
      b.click()
    self.assertEqual(dl.value.suggested_filename, f"{NAME}-results-24-rows.csv")
    rows = list(csv.DictReader(dl.value.path().read_text().splitlines()))
    self.assertEqual([(r["n"], r["Kernel"], r["Nf"], float(r["time"])) for r in rows], [(n, k, f, float(t)) for n, k, f, t in zip(self.col("n"), self.col("Kernel"), self.col("Nf"), self.col("time"))])
    self.assertEqual({r["Kernel"] for r in rows}, {"Mdag"})
    hrefs = pg.evaluate("[...document.querySelectorAll('#res-tab a[href*=\"att=\"]')].map(a => a.href.match(/att=(\\d+)/)[1])")
    self.assertEqual([r["attempt"] for r in rows], hrefs)
    with pg.expect_download() as dl:  # (the whole file as before)
      pg.locator('#res-dl a[download]', has_text="results.csv").click()
    self.assertEqual(len(list(csv.DictReader(dl.value.path().read_text().splitlines()))), ROWS // 3 * 4)

  def test_a_poll_leaves_it(self):
    """Drawn anew by an answer: what is asked, the page, the panel open stay."""
    pg = self.pg
    pg.locator("#res-q").fill("step=a")
    pg.locator('#res-pages [data-respage="next"]').click()
    first = self.col("#")[0]
    p = self.pane("n")
    p.locator('[data-resval="1"]').uncheck()
    was = self.col("#")
    pg.evaluate("async () => { const {renderRunInnerKeep} = await import(performance.getEntriesByType('resource').map(e => e.name).find(n => n.includes('/js/runs/view.js'))); renderRunInnerKeep(); }")
    self.assertEqual(self.col("#"), was)
    self.assertNotEqual(was[0], first)
    expect(p).to_be_visible()
    expect(pg.locator(".reschip")).to_have_text("n: 2, 4, 8")
    expect(pg.locator("#res-q")).to_have_value("step=a")


class ResultsPhoneTest(phone.PhoneBase):
  @classmethod
  def prepare(cls, sb):
    cls.ids = study(sb)

  def fits(self, pg):
    self.assertLessEqual(pg.evaluate("Math.max(document.documentElement.scrollWidth - innerWidth, ...[...document.querySelectorAll('#res, #res-tab')].map(e => e.scrollWidth - e.clientWidth))"), 0)

  def test_cards_and_the_sheet(self):
    pg = self.phone(f"#/runs/{NAME}/results", phone.SMALL, "#res-tab table.res tr:has(td)")
    self.fits(pg)
    self.assertEqual(pg.locator("#res-tab table.res tr:has(td)").first.evaluate("e => getComputedStyle(e).display"), "flex")  # (a card)
    card = pg.locator("#res-tab tr:has(td)").first
    self.assertEqual(card.locator("td.rn").inner_text(), "1")
    expect(card.locator("td[data-lt]")).to_have_text("a")  # (its step)
    expect(pg.locator("#res-tab .resf").first).not_to_be_visible()
    pg.locator(".resall").tap()
    sheet = pg.locator("#ressheet")
    expect(sheet.locator("h4")).to_have_text("Filter")
    sheet.locator('[data-resgo="n"]').tap()
    expect(sheet.locator("h4")).to_contain_text("n 4 values")
    sheet.locator("[data-resall]").tap()
    expect(sheet.locator("[data-resshow]")).to_have_text("No row is so")
    sheet.locator('[data-resval="8"]').tap()
    expect(sheet.locator("[data-resshow]")).to_have_text("Show 42 rows")
    self.assertLessEqual(sheet.evaluate("e => e.scrollWidth - e.clientWidth"), 0)
    sheet.locator("[data-resback]").tap()
    expect(sheet.locator('[data-resgo="n"]')).to_contain_text("8 ›")
    sheet.locator('[data-resgo="time"]').tap()
    sheet.locator("[data-resmax]").fill("0.2")
    sheet.locator("[data-resshow]").tap()
    expect(sheet).to_have_count(0)
    expect(pg.locator(".resall")).to_have_text(re.compile(r"Filter \(2\)"))
    expect(pg.locator(".reschip")).to_have_text(["n: 8", "time ≤ 0.2"])
    self.fits(pg)
    pg.locator("[data-resnone]").tap()
    pg.locator('#res-pages2 [data-respage="next"]').tap()
    expect(card.locator("td.rn")).to_have_text("101")
    pg.wait_for_function("document.querySelector('#res-n').getBoundingClientRect().top > 0 && document.querySelector('#res-n').getBoundingClientRect().top < innerHeight / 2")


if __name__ == "__main__":
  unittest.main()
