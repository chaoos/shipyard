"""Files missing and Fetch on the page: an output added since runs ran; a run's badge, its view (which, why), Fetch of one
run, of a Try or Run, of the points chosen, of a point's older runs; while it is at it, what came; deleting says what goes."""

import fcntl
import json
import re
import unittest

from tests.e2e.base import PageTest, expect

STUDY = 'name = "{}"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\nrepeats = 2\n\n[axes]\nn = [1, 2]\n{}'
OUT = ('\n[[output]]\nname = "o"\npath = "out.json"\n\n[[output]]\nname = "log"\npath = "log.txt"\n\n'
       '[[extract]]\nname = "t"\nfile = "o"\nhow = "json"\nkey = "t"\n')


class FetchPageTest(PageTest):
  """2 repeats of 2 points, all run before its outputs were added: of each test a study of its own."""

  def ran(self, name):
    """The study's runs, in their directories on the machine out.json, and log.txt but of n=2; its outputs added after: their ids."""
    self.name = name
    self.sb.add_study(name, STUDY.format(name, ""))
    y, ids = self.sb.yard(), []
    try:
      self.batches = [y.x("INSERT INTO batches (study, kind, created) VALUES (?, ?, ?)", (name, k, 1765800000))[0] for k in ("run", "try")]
      for i, (slug, b) in enumerate((("n=1", 0), ("n=2", 0), ("n=1", 1))):
        d = self.sb.root / "studies" / name / "runs/local" / slug / str(i)
        d.mkdir(parents=True)
        (d / "out.json").write_text(json.dumps({"t": i + 0.5}))
        if slug == "n=1":
          (d / "log.txt").write_text("log")
        ids.append(self.sb.add_run(y, name, slug, queued=1765800000 + i, batch=self.batches[b], run_dir=str(d), copied="{}", asked="[]"))
        here = y.local_run_dir(y.study(name), y.one("SELECT * FROM runs WHERE id=?", (ids[-1],)))
        here.mkdir(parents=True)
        (here / "stdout").write_text("ran\n")
    finally:
      y.db.close()
    self.sb.add_study(name, STUDY.format(name, OUT))
    return ids

  def page(self, hash_=""):
    return self.open(f"#/runs/{self.name}{hash_}", wait="#run-view td.rc")

  def toast(self, pg):
    return pg.locator("#toasts .tmsg").last

  def test_a_one_run(self):
    """Its badge, its view: which and why; Fetch there by the keyboard: its value, its history, nothing missing; one not there: why."""
    one, two, _ = self.ran("fa")
    pg = self.page(f"/run/{one}")
    expect(pg.locator("#run-view .chips.counts").first).to_contain_text("3 with files missing")
    view = pg.locator("#run-detail")
    expect(view.locator(".runnow")).to_have_text("2 files missing the study copies back, not here: o: not asked for then; log: not asked for then")
    btn = view.locator("[data-fetch]")
    expect(btn).to_have_text("Fetch")
    btn.press("Enter")
    expect(self.toast(pg)).to_have_text("1 run has all its files now")
    expect(btn).to_have_count(0)
    expect(pg.locator("#run-head")).to_be_focused()
    expect(view.locator(".runnow")).to_have_text("current: as the study would run it now")
    expect(view.locator(".runhist")).to_have_text(re.compile(r" · fetched .*\d.* \(2 copied\)$"))
    expect(view.locator(".runvals")).to_have_text("values: t = 0.5")
    pg.locator(f'#run-view td.rc[data-rid="{two}"] a.rclink').click()
    view.get_by_text("Files (").click()
    expect(view.locator("#br-list")).to_contain_text("stdout")
    expect(view.locator("#br-list")).not_to_contain_text("out.json")
    view.locator("[data-fetch]").click()
    expect(self.toast(pg)).to_have_text("1 run still misses some: log: not there")
    expect(view.locator(".runnow")).to_have_text("1 file missing the study copies back, not here: log: not there")
    expect(pg.locator(f'#run-view td.rc[data-rid="{two}"] .badge')).to_have_text(["completed", "1 file missing"])
    expect(view.locator("#br-list")).to_contain_text("out.json")
    expect(view.locator("[data-fetch]")).to_have_text("Fetch")  # (looked for again, if asked)
    expect(pg.locator(".batchbar [data-fetch]")).to_have_text("Fetch missing files (1 run)")  # (the Try's: not what is said not to be there)

  def test_b_of_those_shown(self):
    """Of the points chosen, of a Try, of a point's runs opened below its row: each only those."""
    one, two, tri = self.ran("fb")
    pg, asked = self.page(), []
    pg.on("request", lambda r: r.url.endswith("/fetch") and asked.append(r.post_data_json["runs"]))
    bar = pg.locator(".batchbar [data-fetch]")
    expect(bar).to_have_text("Fetch missing files (3 runs)")
    pg.locator('#run-view input[data-ptsel="n=2"]').check()
    expect(bar).to_have_text("Fetch missing files of the chosen (1 run)")
    bar.click()
    expect(self.toast(pg)).to_contain_text("1 run still misses some: log: not there")
    expect(bar).to_have_count(0)
    pg.locator('#run-view [data-run="clearpts"]').click()
    pg.locator("#run-batch").select_option(str(self.batches[1]))
    expect(bar).to_have_text("Fetch missing files (1 run)")
    bar.click()
    expect(self.toast(pg)).to_have_text("1 run has all its files now")
    pg.locator("#run-batch").select_option("")
    pg.locator("#run-view [data-older]").click()
    pg.locator("#run-view tr.older [data-fetch]").click()
    expect(pg.locator("#run-view tr.older .badge.s-stale")).to_have_count(0)
    self.assertEqual(asked, [[two], [tri], [one]])

  def test_c_while_it_is_at_it(self):
    """Another shipyard's Fetch from the machine first: the run says fetching, its buttons wait, the others go on."""
    one, *_ = self.ran("fc")
    pg = self.page(f"/run/{one}")
    (self.sb.state / "fetch").mkdir(exist_ok=True)
    with open(self.sb.state / "fetch/local.lock", "w") as f:
      fcntl.flock(f, fcntl.LOCK_EX)
      pg.locator("#run-detail [data-fetch]").click()
      expect(pg.locator("#run-detail .badge.pulse")).to_have_text("fetching")
      expect(pg.locator("#run-detail [data-fetch]")).to_have_class(re.compile("busy"))
      expect(pg.locator(".batchbar [data-fetch]")).to_have_text("Fetch missing files (2 runs)")
      expect(pg.locator(f'#run-view tr.older tr[data-rid="{one}"]')).to_contain_text(re.compile(r"\ds · fetching its missing files…"))
      pg.locator("#run-detail [data-fetch]").click()  # (nothing asked twice)
    expect(self.toast(pg)).to_have_text("1 run has all its files now")
    expect(pg.locator("#run-detail .badge.pulse")).to_have_count(0)

  def test_d_deleting_says_so(self):
    """Delete… of a run, and of the study: how many of those ticked miss files that Fetch could copy back."""
    one, two, _ = self.ran("fd")
    pg = self.page(f"/run/{one}")
    dl = pg.locator("dialog.ask")
    miss = dl.locator("[data-dmiss]")
    pg.locator('#run-detail [data-run="reset1"]').click()
    expect(miss).to_have_text("It still misses files that Fetch could copy back: once deleted, Fetch no longer can")
    dl.locator("[data-dthere]").check()
    expect(miss).to_have_text("It still misses files that Fetch could copy back: gone with its directory then")
    dl.locator('button[value="no"]').click()
    expect(dl).to_have_count(0)
    self.sb.post(f"/api/study/{self.name}/fetch", {"runs": [two]})
    self.sb.wait_for(lambda: not any(r["run"] and r["run"]["fetching"] for r in self.sb.get(f"/api/study/{self.name}")["runs"]), 30, msg="fetched")
    pg.locator('#run-view [data-run="delruns"]').click()
    expect(dl.locator("[data-did]")).to_have_count(3)
    expect(miss).to_be_hidden()
    dl.locator('[data-dkind="all"]').click()
    expect(miss).to_have_text("2 of them still miss files that Fetch could copy back: once deleted, Fetch no longer can")
    dl.locator("[data-dthere]").check()
    expect(miss).to_have_text("2 of them still miss files that Fetch could copy back: gone with their directories then")
    dl.locator('button[value="no"]').click()

  def test_e_phone_width(self):
    one, *_ = self.ran("fe")
    pg = self.page(f"/run/{one}")
    pg.set_viewport_size({"width": 420, "height": 900})
    expect(pg.locator("#run-detail [data-fetch]")).to_be_visible()
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 420)


if __name__ == "__main__":
  unittest.main()
