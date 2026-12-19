"""A study's Tries and Runs on its page: one chosen above the runs' table (?batch=), its note, whether it counts; a run's
Try or Run, its history and Don't count; how each machine went, in the header and the Run dialog."""

import re
import unittest

from tests.e2e.base import PageTest, expect

NAME = "bp"
T = "local%default"
LONG = "a_long_directory_" * 5


class BatchesPageTest(PageTest):
  """bp, 2 repeats: a Run of n=1 and n=2 (that one failed), then a Try of n=1."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study(NAME, f'name = "{NAME}"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\nrepeats = 2\n\n[axes]\nn = [1, 2]\n')
    y = sb.yard()
    try:
      cls.run_, cls.tri = (y.x("INSERT INTO batches (study, kind, created) VALUES (?, ?, ?)", (NAME, k, 1765800000 + i))[0] for i, k in enumerate(("run", "try")))
      cls.ids = [sb.add_run(y, NAME, slug, state, queued=1765800000 + i, batch=b)
                 for i, (slug, state, b) in enumerate((("n=1", "completed", cls.run_), ("n=2", "failed", cls.run_), ("n=1", "completed", cls.tri)))]
      y.x("UPDATE runs SET copied_at=1765803600 WHERE id=?", (cls.ids[0],))
      y.x("UPDATE runs SET run_dir=? WHERE id=?", (f"/scratch/{LONG}/r1", cls.ids[2]))
    finally:
      y.db.close()

  def page_at(self, hash_="/runs"):  # (?batch=: a link of before the Overview, Runs that batch; a run: its own tab)
    return self.open(f"#/runs/{NAME}{hash_}", wait="#run-detail #run-head" if hash_.startswith("/run/") else "#run-batch")

  def tab(self, pg, tab="runs"):  # (Runs or a run's tab: what it shows)
    pg.locator(f'#run-view .svhead [role=tablist] [data-rtab="{tab}"]').click()

  def picked(self, pg):
    return pg.locator("#run-batch option:checked")

  def rows(self, pg):
    return [x.get_attribute("data-rid") for x in pg.locator("#run-view #rt td.rc").all()]

  def cells(self, pg):
    return pg.locator("#run-view input[data-ptsel]")

  def hash(self, pg):
    return pg.evaluate("location.hash")

  def test_a_one_chosen(self):
    """The newest first; chosen: in the URL, its runs only (none to run), a run opened there too (in its tab, kept when
    another is chosen); another tab without it."""
    run, one, two = self.run_, *self.ids[:2]
    pg = self.page_at()
    texts = pg.locator("#run-batch option").all_inner_texts()
    self.assertEqual(texts[0], "All runs")
    self.assertRegex(texts[1], rf"^#{self.tri} · Try · n=1 · local default · 1 run ✓ · ")
    self.assertRegex(texts[2], rf"^#{run} · Run · all values · local default · 2 runs: 1 ✓, 1 failed · ")
    expect(pg.locator("#batch-note")).to_have_count(0)
    pg.locator("#run-batch").select_option(str(self.tri))
    self.assertEqual(self.hash(pg), f"#/runs/{NAME}/runs?batch={self.tri}")
    expect(self.cells(pg)).to_have_count(1)
    self.assertEqual(self.rows(pg), [str(self.ids[2])])
    expect(pg.locator("#run-view #rt")).not_to_contain_text("to run")
    pg = self.page_at(f"?batch={run}")
    expect(self.cells(pg)).to_have_count(2)
    self.assertEqual(self.rows(pg), [str(one), str(two)])
    pg.locator("#run-view td.rc a.rclink").first.click()
    expect(pg.locator("#run-detail")).to_be_visible()
    self.assertEqual(self.hash(pg), f"#/runs/{NAME}/run/{one}?batch={run}")
    expect(pg.locator("#run-batch")).to_have_count(0)  # (Runs': not in a run's tab)
    self.tab(pg)
    pg.locator("#run-batch").select_option(str(self.tri))  # (the run opened is not of it: its tab stays)
    expect(pg.locator("#run-detail")).to_have_count(0)
    self.assertEqual(self.hash(pg), f"#/runs/{NAME}/runs?batch={self.tri}&open={one}")
    pg.locator('#run-view [data-rtab="verify"]').click()
    expect(pg.locator("#run-batch")).to_have_count(0)
    self.assertEqual(self.hash(pg), f"#/runs/{NAME}/verify?open={one}")
    pg = self.page_at("?batch=999")
    expect(pg.locator(".batchbar")).to_contain_text("No Try or Run #999 with runs here")
    expect(self.cells(pg)).to_have_count(2)

  def test_b_its_note(self):
    """Saved as the field is left or with Enter (there still), Escape: as it was; kept while drawn anew."""
    pg = self.page_at(f"?batch={self.tri}")
    note = pg.locator("#batch-note")
    note.fill("after the fix")
    note.press("Enter")
    expect(self.picked(pg)).to_contain_text("“after the fix”")
    expect(note).to_be_focused()
    note.fill("something else")
    note.press("Escape")
    expect(note).to_have_value("after the fix")
    expect(pg.locator("#run-batch")).to_be_visible()
    self.assertEqual(self.sb.get(f"/api/study/{NAME}/batches")["batches"][0]["note"], "after the fix")
    note.fill("")
    pg.locator("#run-batch").focus()
    expect(self.picked(pg)).not_to_contain_text("after the fix")
    self.assertIsNone(self.sb.get(f"/api/study/{NAME}/batches")["batches"][0]["note"])

  def test_b_typed_and_gone(self):
    """A note typed, the field not left: saved by the browser's Back, also to another study, and by a reload."""
    note = lambda: self.sb.get(f"/api/study/{NAME}/batches")["batches"][0]["note"]  # noqa: E731
    for first in ("#/runs/demo", f"#/runs/{NAME}"):
      with self.subTest(first=first):
        pg = self.open(first, wait="#run-view .detail")
        pg.evaluate("h => { location.hash = h; }", f"#/runs/{NAME}/runs?batch={self.tri}")
        pg.locator("#batch-note").fill(f"typed at {first}")
        pg.go_back()
        expect(pg.locator("#batch-note")).to_have_count(0)
        self.sb.wait_for(lambda: note() == f"typed at {first}", 10, msg="the note saved")  # noqa: B023
        pg.go_forward()
        expect(pg.locator("#batch-note")).to_have_value(f"typed at {first}")
    pg.locator("#batch-note").fill("typed, then loaded anew")
    pg.reload()
    self.sb.wait_for(lambda: note() == "typed, then loaded anew", 10, msg="the note saved")
    self.sb.post(f"/api/study/{NAME}/batches", {"id": self.tri, "note": ""})

  def test_b_typed_while_saved(self):
    """Enter, then as it was before while that is being saved: saved too (the note before was taken for the one there)."""
    note = lambda: self.sb.get(f"/api/study/{NAME}/batches")["batches"][0]["note"]  # noqa: E731
    pg, held = self.page_at(f"?batch={self.tri}"), []
    pg.route("**/batches", lambda r: held.append((r, r.fetch())) if r.request.method == "POST" and not held else r.continue_())
    pg.locator("#batch-note").fill("first")
    pg.keyboard.press("Enter")
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or held, 10, msg="the first saved")
    self.assertEqual(note(), "first")
    pg.locator("#batch-note").fill("")
    pg.locator("#batch-note").blur()
    held[0][0].fulfill(response=held[0][1])
    self.sb.wait_for(lambda: pg.wait_for_timeout(50) or not note(), 10, msg="the second saved")
    expect(pg.locator("#batch-note")).to_have_value("")

  def test_c_whether_it_counts(self):
    """Unticked: its runs no repeats, one more to run; its run's own button counts it alone."""
    pg = self.page_at(f"?batch={self.tri}")
    chips = pg.locator("#run-view .detail .row:has(h3) .chips.counts")
    expect(chips).to_have_text(re.compile(r"2 completed\s*1 failed\s*2 to run"))
    pg.locator("#batch-counts").uncheck()
    expect(self.picked(pg)).to_contain_text("does not count")
    expect(chips).to_have_text(re.compile(r"1 completed\s*1 failed\s*3 to run"))
    expect(pg.locator("#run-view td.rc")).to_contain_text("does not count")
    pg.locator("#run-view td.rc a.rclink").click()
    btn = pg.locator('#run-detail [data-run="count1"]')
    expect(btn).to_have_text("Count")
    expect(btn).to_be_enabled()
    self.assertIn("Count this run only: its Try stays not to count", btn.get_attribute("title"))
    expect(chips).to_have_text(re.compile(r"1 completed\s*1 failed\s*3 to run"))  # (the study's head: on every tab)
    self.tab(pg)
    pg.locator("#batch-counts").check()
    expect(chips).to_have_text(re.compile(r"2 completed\s*1 failed\s*2 to run"))
    self.tab(pg, f"run:{self.ids[2]}")
    expect(btn).to_have_text("Don't count")

  def test_c_whether_one_counts(self):
    """Of a Try that does not count, one run counts by itself: the Try stays unticked, says so; its other run stays out.
    Don't count, Count; the Try ticked again: all count, nothing of their own is left."""
    y = self.sb.yard()
    try:
      other = self.sb.add_run(y, NAME, "n=2", "completed", queued=1765800009, batch=self.tri)
    finally:
      y.db.close()
    try:
      pg = self.page_at(f"/runs?batch={self.tri}&open={self.ids[2]}")  # (its run's tab open: the Try's bar is Runs')
      chips = pg.locator("#run-view .detail .row:has(h3) .chips.counts")
      pg.locator("#batch-counts").uncheck()
      expect(chips).to_have_text(re.compile(r"1 completed\s*1 failed\s*3 to run"))
      btn, said, run = pg.locator('#run-detail [data-run="count1"]'), pg.locator("#batch-counting"), f"run:{self.ids[2]}"
      self.tab(pg, run)
      expect(btn).to_have_text("Count")
      btn.click()
      expect(btn).to_have_text("Don't count")
      self.tab(pg)
      expect(pg.locator("#batch-counts")).not_to_be_checked()
      expect(said).to_have_text("(1 of its runs counts)")
      expect(self.picked(pg)).to_contain_text("does not count (1 of its runs counts)")
      expect(pg.locator(f'#run-view td.rc[data-rid="{other}"]')).to_contain_text("does not count")
      expect(pg.locator(f'#run-view td.rc[data-rid="{self.ids[2]}"]')).not_to_contain_text("does not count")
      self.tab(pg, run)
      btn.click()
      expect(btn).to_have_text("Count")
      self.tab(pg)
      expect(said).to_have_count(0)
      self.tab(pg, run)
      btn.click()
      expect(btn).to_have_text("Don't count")
      self.tab(pg)
      expect(said).to_have_count(1)
      pg.locator("#batch-counts").check()
      expect(said).to_have_count(0)
      expect(pg.locator(f'#run-view td.rc[data-rid="{other}"]')).not_to_contain_text("does not count")
      self.tab(pg, run)
      expect(btn).to_have_text("Don't count")
    finally:
      y = self.sb.yard()
      try:
        y.x("UPDATE batches SET counts=1 WHERE id=?", (self.tri,))
        y.x("DELETE FROM runs WHERE id=?", (other,))
        self.assertEqual(y.one("SELECT dont_count, do_count FROM runs WHERE id=?", (self.ids[2],)), {"dont_count": None, "do_count": None})
      finally:
        y.db.close()

  def test_d_a_run(self):
    """Its Run a link to the runs of it; what happened to it, when; Don't count, and Count again."""
    one = self.ids[0]
    pg = self.page_at(f"/run/{one}")
    expect(pg.locator("#run-detail .runhist")).to_have_text(re.compile(r"^queued .*\d.* · copied back .*\d"))
    btn = pg.locator('#run-detail [data-run="count1"]')
    expect(btn).to_have_text("Don't count")
    btn.press("Enter")
    expect(btn).to_have_text("Count")
    expect(btn).to_be_focused()
    expect(pg.locator("#run-detail .runnow")).to_contain_text(["current", "does not count no repeat of its point"])
    expect(pg.locator("#run-head")).to_contain_text(f"#{one}")
    btn.click()
    expect(btn).to_have_text("Don't count")
    expect(pg.locator("#run-head")).to_contain_text("r1")
    pg.locator("#run-detail").get_by_role("link", name=f"Run #{self.run_}").first.click()  # (its head's; then its point's runs')
    expect(self.picked(pg)).to_contain_text(f"#{self.run_} · Run")
    self.assertEqual(self.hash(pg), f"#/runs/{NAME}/runs?batch={self.run_}&open={one}")  # (its tab stays)

  def test_e_how_a_machine_went(self):
    """Its newest run of n=2 failed: a badge in its Overview, a link to that run; the Run dialog says why."""
    pg = self.page_at(f"?batch={self.tri}")
    pg.locator('#run-view [data-run="run"]').click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("th .badge")).to_have_text("failed")
    expect(dl).to_contain_text(f"n=2: failed (Run #{self.run_})")
    dl.locator('button[value="no"]').click()
    pg.locator('#run-view [data-rtab="overview"]').click()
    expect(pg.locator("#ov table.bym a[data-ovon]")).to_have_text("default")
    badge = pg.locator("#ov table.bym .bymt a:not([data-ovon])")
    expect(badge).to_have_text("failed")
    self.assertIn(f"n=2: failed (Run #{self.run_})", badge.get_attribute("title"))
    badge.press("Enter")
    expect(pg.locator("#run-head")).to_have_text(f"{T} · n=2 · #{self.ids[1]}")
    self.assertEqual(self.hash(pg), f"#/runs/{NAME}/run/{self.ids[1]}")

  def test_f_run_again(self):
    """Run again with a batch chosen: all runs are shown then, the new one among them."""
    pg = self.page_at(f"/run/{self.ids[0]}?batch={self.run_}")
    pg.route("**/submit", lambda r: r.fulfill(json={"runs": 1, "builds": [], "skipped": 0}))
    pg.locator('#run-detail [data-run="again1"]').click()
    pg.locator("dialog.ask", has_text="Not verified").locator('button[value="anyway"]').click()
    expect(pg.locator("#toasts .tmsg")).to_contain_text("1 run(s) queued")
    expect(pg.locator("#run-detail")).to_be_visible()
    self.assertEqual(self.hash(pg), f"#/runs/{NAME}/run/{self.ids[0]}")
    self.tab(pg)
    expect(self.picked(pg)).to_have_text("All runs")

  def test_g_phone_width(self):
    """The page not wider than the screen: a batch chosen, a run open whose directory is a long word."""
    pg = self.page_at(f"/run/{self.ids[2]}?batch={self.tri}")
    pg.set_viewport_size({"width": 420, "height": 900})
    path = pg.locator("#run-detail .pathline .mono").first
    expect(path).to_have_text("/scratch/…/r1")
    expect(path).to_have_attribute("title", f"/scratch/{LONG}/r1")
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 420)

  def test_h_nothing_run(self):
    """No Show, no note, no badges while nothing was ever run (the line: Matrix | List only)."""
    pg = self.open("#/runs/demo/runs", wait="#run-view table.runs")
    expect(pg.locator("#run-batch, #batch-note, #ov table.bym .badge")).to_have_count(0)
    expect(pg.locator("#run-view .batchbar")).to_have_text("MatrixList")
    pg.locator('#run-view [data-rtab="overview"]').click()
    expect(pg.locator("#run-view details.about")).to_be_visible()
    expect(pg.locator(".batchbar, #ov table.bym .badge")).to_have_count(0)


if __name__ == "__main__":
  unittest.main()
