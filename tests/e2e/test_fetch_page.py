"""Files missing and Fetch on the page: an output added since runs ran; a run's badge, its view (which, why), Fetch of one
run, of a Try or Run, of the points chosen, of a point's older runs, each first in its dialog (what is missing, whether it
is there, what it would copy); while it is at it, what came; deleting says what goes."""

import fcntl
import json
import re
import unittest

from tests.e2e.base import PageTest, expect
from tests.unit.test_states import ONE_RUN

STUDY = 'name = "{}"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\nrepeats = 2\n\n[axes]\nn = [1, 2]\n{}'
OUT = ('\n[[output]]\nname = "o"\npath = "out.json"\n\n[[output]]\nname = "log"\npath = "log.txt"\n\n'
       '[[extract]]\nname = "t"\nfile = "o"\nhow = "json"\nkey = "t"\n')
FETCH1 = "[data-fetch]:not(.badge)"
BAR = '#run-view .cmdbar [data-cmd="fetch"]'  # (the bar's: of the chosen, or of the Try or Run shown)  # (a Fetch button; the badge 'N files missing' opens it too)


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

  def page(self, hash_="/runs"):  # (a run: its own tab)
    return self.open(f"#/runs/{self.name}{hash_}", wait="#run-detail #run-head" if hash_.startswith("/run/") else "#run-view td.rc")

  def toast(self, pg):
    return pg.locator("#toasts .tmsg").last

  def go(self, pg, says=None):
    """Fetch, in its dialog once it has looked (says: its button's text)."""
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_contain_text("Fetch missing files")
    go = dl.locator("[data-fgo]")
    expect(go).to_be_enabled()
    if says:
      expect(go).to_have_text(says)
    go.click()
    expect(dl).to_have_count(0)

  def test_a_one_run(self):
    """Its badge, its view: which and why; Fetch there by the keyboard: its value, its history, nothing missing; one not there: why."""
    one, two, _ = self.ran("fa")
    pg = self.page(f"/run/{one}")
    expect(pg.locator("#run-view .chips.counts").first).to_contain_text("3 with files missing")
    view = pg.locator("#run-detail")
    expect(view.locator(".runnow")).to_have_text("2 files missing the study copies back, not here: o: not asked for then; log: not asked for then")
    btn = view.locator(FETCH1)
    expect(btn).to_have_text("Fetch")
    btn.press("Enter")
    dl = pg.locator("dialog.ask")
    expect(dl.locator('[data-fwhat="o"]')).to_have_text(re.compile(r"^o: not asked for then → there, copied: out\.json 10 B · \S"))
    expect(dl.locator('[data-fwhat="log"]')).to_contain_text("log: not asked for then → there, copied: log.txt")
    dl.locator("[data-fgo]").focus()
    expect(dl.locator("[data-fgo]")).to_have_text("Fetch 2 files (13 B) of 1 run")
    pg.keyboard.press("Enter")
    expect(dl).to_have_count(0)
    expect(self.toast(pg)).to_have_text("1 run has all its files now")
    expect(btn).to_have_count(0)
    expect(pg.locator("#run-head")).to_be_focused()
    expect(view.locator(".runnow")).to_have_text("current: as the study would run it now")
    expect(view.locator(".runhist")).to_have_text(re.compile(r" · fetched .*\d.* \(2 copied\)$"))
    expect(view.locator(".runvals")).to_have_text("values: t = 0.5")
    pg.locator('[data-rtab="runs"]').click()
    pg.locator(f'#run-view td.rc[data-rid="{two}"] a.rclink').click()
    view.get_by_text("Files (").click()
    expect(view.locator("#br-list")).to_contain_text("stdout")
    expect(view.locator("#br-list")).not_to_contain_text("out.json")
    view.locator(FETCH1).click()
    expect(pg.locator('dialog.ask [data-fwhat="log"]')).to_have_text("log: not asked for then → not there")
    self.go(pg, "Fetch 1 file (10 B) of 1 run")
    expect(self.toast(pg)).to_have_text("1 run still misses some: log: not there")
    expect(view.locator(".runnow")).to_have_text("1 file missing the study copies back, not here: log: not there")
    expect(view.locator("#br-list")).to_contain_text("out.json")
    expect(view.locator(FETCH1)).to_have_text("Fetch")  # (looked for again, if asked)
    pg.locator('[data-rtab="runs"]').click()
    expect(pg.locator(f'#run-view td.rc[data-rid="{two}"] .badge')).to_have_text(["completed", "1 file missing"])
    fetch = pg.locator(BAR)
    pg.locator("#run-batch").select_option(str(self.batches[0]))
    expect(fetch).to_be_disabled()  # (the Run's: not what is said not to be there)
    expect(fetch).to_have_attribute("title", re.compile(r"^None of the runs of Run #\d+ misses files"))
    pg.locator("#run-batch").select_option(str(self.batches[1]))
    expect(fetch).to_have_text("Fetch…1")

  def test_b_of_those_shown(self):
    """Of the points chosen, of a Try, of a point's runs opened below its row: each only those."""
    one, two, tri = self.ran("fb")
    pg, asked = self.page(), []
    pg.on("request", lambda r: r.url.endswith("/fetch") and asked.append(r.post_data_json["runs"]))
    bar = pg.locator(BAR)
    expect(bar).to_be_disabled()  # (nothing chosen, every run shown: of the chosen, or of a Try or Run)
    expect(bar).to_have_attribute("title", "Choose runs or cells first")
    pg.locator('#run-view input[data-ptsel="n=2"]').check()
    expect(bar).to_have_text("Fetch…1")
    bar.click()
    self.go(pg)
    expect(self.toast(pg)).to_contain_text("1 run still misses some: log: not there")
    expect(bar).to_be_disabled()
    expect(bar).to_have_attribute("title", "The one chosen: misses no files")
    pg.locator('#run-view [data-run="clearsel"]').click()
    pg.locator("#run-batch").select_option(str(self.batches[1]))
    expect(bar).to_have_text("Fetch…1")
    bar.click()
    self.go(pg)
    expect(self.toast(pg)).to_have_text("1 run has all its files now")
    pg.locator("#run-batch").select_option("")
    pg.locator("#run-view [data-older]").click()
    pg.locator(f"#run-view tr.older {FETCH1}").click()
    self.go(pg)
    expect(pg.locator("#run-view tr.older .badge.s-stale")).to_have_count(0)
    self.assertEqual(asked, [[two], [tri], [one]])

  def test_c_while_it_is_at_it(self):
    """Another shipyard's Fetch from the machine first: the run says fetching, its buttons wait, the others go on."""
    one, *_ = self.ran("fc")
    pg = self.page(f"/run/{one}")
    (self.sb.state / "fetch").mkdir(exist_ok=True)
    with open(self.sb.state / "fetch/local.lock", "w") as f:
      fcntl.flock(f, fcntl.LOCK_EX)
      pg.locator(f"#run-detail {FETCH1}").click()
      self.go(pg)  # (looking takes no lock)
      expect(pg.locator("#run-detail .badge.pulse")).to_have_text("fetching")
      expect(pg.locator(f"#run-detail {FETCH1}")).to_have_class(re.compile("busy"))
      expect(pg.locator(f'#run-detail .ptruns tr[data-rid="{one}"]')).to_contain_text(re.compile(r"\ds · fetching its missing files…"))  # (the runs of its point)
      pg.locator('[data-rtab="runs"]').click()
      pg.locator("#run-batch").select_option(str(self.batches[0]))
      expect(pg.locator(BAR)).to_have_text("Fetch…1")  # (of the Run's two: the other)
      pg.locator(f'[role=tab][data-rtab="run:{one}"]').click()
      pg.locator(f"#run-detail {FETCH1}").click()  # (nothing asked twice)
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
    pg.locator('[data-rtab="runs"]').click()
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

  def test_f_looks_first(self):
    """The dialog at once with what is known here while the machine is looked at; then what is there, what Fetch would copy,
    what is in its directory; Esc: nothing fetched. Every file there and one run: still the dialog."""
    one, two, tri = self.ran("ff")
    pg = self.page()
    held, posts = [], []
    pg.route("**/fetch/look", lambda r: held.append(r))
    pg.on("request", lambda r: r.url.endswith("/fetch") and posts.append(r))
    pg.locator("#run-view [data-older]").click()
    pg.locator("#run-view input[data-ptsel-all]").click()
    for tick in pg.locator("#run-view tr.older input[data-rsel]").all():
      tick.check()  # (the run the cell shows twice: once)
    expect(pg.locator(BAR)).to_have_text("Fetch…3")
    pg.locator(BAR).click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_have_text("Fetch missing files of 3 runs")
    expect(dl.locator(".fmachine")).to_contain_text("looking…")
    expect(dl.locator(f'[data-fkey="r{two}"] [data-fwhat="log"]')).to_have_text("log: not asked for then")
    expect(dl.locator("[data-fgo]")).to_be_disabled()
    expect(dl.locator("[data-fsum]")).to_have_text("still looking on local…")
    self.assertEqual(len(held), 1)
    self.assertEqual(held[0].request.post_data_json["machine"], "local")
    self.assertEqual(sorted(held[0].request.post_data_json["runs"]), [one, two, tri])
    held[0].continue_()
    expect(dl.locator(f'[data-fkey="r{two}"] [data-fwhat="log"]')).to_have_text("log: not asked for then → not there")
    expect(dl.locator(f'[data-fkey="r{two}"] [data-fshort]')).to_have_text("1 file (10 B) to copy")
    expect(dl.locator("[data-fgo]")).to_have_text("Fetch 5 files (36 B) of 3 runs")
    expect(dl.locator("[data-fsum]")).to_have_text("")
    lst = dl.locator(f'[data-fkey="l{two}"]')
    lst.locator("summary").click()
    expect(lst.locator("tr")).to_have_text([re.compile(r"^out\.json10 B\S")])
    pg.keyboard.press("Escape")
    expect(dl).to_have_count(0)
    expect(pg.locator(BAR)).to_have_text("Fetch…3")
    self.assertEqual(posts, [])
    self.sb.post(f"/api/study/{self.name}/fetch", {"runs": [one]})
    self.sb.wait_for(lambda: not any(r["run"] and r["run"]["fetching"] for r in self.sb.get(f"/api/study/{self.name}")["runs"]), 30, msg="fetched")
    self.sb.add_study(self.name, STUDY.format(self.name, OUT + '\n[[output]]\nname = "s"\npath = "stdout2"\n'))
    pg = self.page(f"/run/{one}")
    dl = pg.locator("dialog.ask")
    pg.locator(f"#run-detail {FETCH1}").click()
    expect(dl.locator('[data-fwhat="s"]')).to_have_text("s: not asked for then → not there")
    expect(dl.locator("[data-fgo]")).to_be_disabled()
    expect(dl.locator("[data-fsum]")).to_have_text("Nothing to copy")
    dl.locator('button[value="no"]').click()
    expect(pg.locator(f"#run-detail {FETCH1}")).to_be_focused()

  def test_g_not_connected(self):
    """A machine not connected: said, with Connect; then it is looked at."""
    one, *_ = self.ran("fg")
    pg = self.page(f"/run/{one}")
    self.connected(False)
    pg.route("**/api/machine/local/connect", lambda r: (self.connected(True), r.fulfill(json={"output": "connected"})))  # (local: no connection of its own)
    try:
      pg.locator(f"#run-detail {FETCH1}").click()
      dl = pg.locator("dialog.ask")
      expect(dl.locator(".banner.warn")).to_contain_text("is not connected (disconnected: connect it first)")
      expect(dl.locator(f'[data-fkey="r{one}"] [data-fshort]')).to_have_text("not asked")
      expect(dl.locator("[data-fgo]")).to_be_disabled()
      dl.locator("[data-fconnect]").click()
      expect(dl.locator("[data-fgo]")).to_have_text("Fetch 2 files (13 B) of 1 run")
      self.go(pg)
      expect(self.toast(pg)).to_have_text("1 run has all its files now")
    finally:
      self.connected(True)

  def test_h_badge(self):
    """The badge 'N files missing' opens Fetch's dialog of its run, the run not opened: from the table, from a point's other
    runs, by the keyboard, in the run's view; closed, the focus back on it."""
    one, two, _ = self.ran("fh")
    pg = self.page()
    dl = pg.locator("dialog.ask")
    badge = pg.locator(f'#run-view td.rc[data-rid="{two}"] .badge[data-fetch]')
    expect(badge).to_have_text("2 files missing")
    badge.click()
    expect(dl.locator("h4")).to_have_text("Fetch missing files")
    expect(dl.locator(f'[data-fkey="r{two}"] [data-fwhat="log"]')).to_have_text("log: not asked for then → not there")
    expect(dl.locator("[data-fgo]")).to_have_text("Fetch 1 file (10 B) of 1 run")
    expect(pg.locator("#run-detail")).to_have_count(0)
    self.assertNotIn("/run/", pg.url)
    dl.locator('button[value="no"]').click()
    expect(dl).to_have_count(0)
    expect(badge).to_be_focused()
    pg.locator("#run-view [data-older]").click()
    older = pg.locator(f'#run-view tr.older tr[data-rid="{one}"] .badge[data-fetch]')
    older.focus()
    pg.keyboard.press("Enter")
    expect(dl.locator(f'[data-fkey="r{one}"] [data-fshort]')).to_have_text("2 files (13 B) to copy")
    pg.keyboard.press("Escape")
    expect(dl).to_have_count(0)
    expect(older).to_be_focused()
    expect(pg.locator("#run-detail")).to_have_count(0)
    pg.keyboard.press("Enter")
    self.go(pg, "Fetch 2 files (13 B) of 1 run")
    expect(self.toast(pg)).to_have_text("1 run has all its files now")
    expect(older).to_have_count(0)
    expect(pg.locator("#run-detail")).to_have_count(0)
    pg.locator(f'#run-view td.rc[data-rid="{two}"] a.rclink').click()
    pg.locator("#run-detail .runnow .badge[data-fetch]").click()
    expect(dl.locator(f'[data-fkey="r{two}"] [data-fwhat="o"]')).to_contain_text("→ there, copied")
    dl.locator('button[value="no"]').click()
    expect(pg.locator("#run-detail .runnow .badge[data-fetch]")).to_be_focused()

  def test_i_said_of_the_new(self):
    """What came of a Fetch is said of the study as it is now, not of its last known answer (being worked out anew: then it waits)."""
    one, two, _ = self.ran("fi")
    old, posted = [], []

    def plan(route):  # (the first answer after the Fetch: the one of before, as the last known while the new one is worked out)
      if posted and old and len(old) == 1:
        old.append(1)
        return route.fulfill(status=200, body=old[0], content_type="application/json", headers={"X-Shipyard-Working": "1", "X-Shipyard-At": "1765800000"})
      r = route.fetch(headers={k: v for k, v in route.request.headers.items() if k != "if-none-match"})
      if not posted:
        old[:] = [r.body()]
      route.fulfill(response=r)

    def setup(pg):
      pg.on("request", lambda r: r.method == "POST" and r.url.endswith("/fetch") and posted.append(1))
      pg.route(re.compile(rf"/api/study/{self.name}\?"), plan)
    pg = self.open(f"#/runs/{self.name}/run/{one}", wait="#run-detail #run-head", setup=setup)
    pg.locator('[data-rtab="runs"]').click()
    pg.locator(f'#run-view td.rc[data-rid="{two}"] a.rclink').click()
    pg.locator(f"#run-detail {FETCH1}").click()
    self.go(pg, "Fetch 1 file (10 B) of 1 run")
    expect(self.toast(pg)).to_have_text("1 run still misses some: log: not there")
    self.assertEqual(len(old), 2)  # (the one of before was given)

  def connected(self, yes):
    y = self.sb.yard()
    try:
      y.set_setting("disconnected:local", "0" if yes else "1")
    finally:
      y.db.close()

  def test_e_phone_width(self):
    one, *_ = self.ran("fe")
    pg = self.page(f"/run/{one}")
    pg.set_viewport_size({"width": 420, "height": 900})
    expect(pg.locator(f"#run-detail {FETCH1}")).to_be_visible()
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 420)

  def test_j_of_several_points(self):
    """A run of several points (330's shape: the csv of 62 of its 93 points, it said 1 file missing): a file of each point
    counted, its title says where, the first ten and how many more."""
    self.name, text = "fj", STUDY.replace("repeats = 2\n", 'one_run = ["n"]\n').replace("n = [1, 2]", f"n = {list(range(1, 13))}")
    self.sb.add_study(self.name, text.format(self.name, ""), script=ONE_RUN)
    y = self.sb.yard()
    try:
      slug = y.runs_of(y.study(self.name))[0][0]["point"]["slug"]
      d = self.sb.root / "studies" / self.name / "runs/local" / slug / "1"
      (d / "n=12/bench_out").mkdir(parents=True)
      (d / "n=12/bench_out/a.csv").write_text("1")
      rid = self.sb.add_run(y, self.name, slug, run_dir=str(d), copied="{}", asked='["*/bench_out/*.csv"]')
      here = y.local_run_dir(y.study(self.name), y.one("SELECT * FROM runs WHERE id=?", (rid,)))
      (here / "n=12/bench_out").mkdir(parents=True)
      (here / "n=12/bench_out/a.csv").write_text("1")
    finally:
      y.db.close()
    self.sb.add_study(self.name, text.format(self.name, '\n[[output]]\nname = "csv"\npath = "{point_dir}/bench_out/*.csv"\n'), script=ONE_RUN)
    pg = self.page()
    badge = pg.locator(f'#run-view td.rc[data-rid="{rid}"] .badge[data-fetch]').first
    expect(badge).to_have_text("11 files missing")
    expect(badge).to_have_attribute("title", "What the study copies back, and this run has not here:\ncsv: not written (11 of its 12 points)\n"
                                    + "".join(f"  n={i}/bench_out/*.csv\n" for i in range(1, 11)) + "  and 1 more\n(click: whether it is on the machine, and Fetch)")
    pg.locator(f'#run-view td.rc[data-rid="{rid}"] a.rclink').first.click()
    expect(pg.locator("#run-detail .runnow")).to_have_text("11 files missing the study copies back, not here: csv: not written (11 of its 12 points)")
    expect(pg.locator(f"#run-detail {FETCH1}")).to_have_attribute("title", re.compile(r"^Its 11 missing: "))


if __name__ == "__main__":
  unittest.main()
