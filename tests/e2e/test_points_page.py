"""The tab Data points of a study of data points (static/js/points/grid.js, docs/plan/40-data-points.md §5): a row per data
point (its values, step last), a column per target, a square per repeat coloured by its state (the warm-ups apart), its hover
saying why and which attempt; the filter of the values; the head's counts and the list's by repeat state; bands of whole
machines when the page is narrow; a link to Runs of before lands on it; a study of runs keeps Runs."""

import re
import time

from tests.e2e.base import PageTest, expect, page_modules, patched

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
    self.assertIn(f"#{self.failed} of Run #{self.batch}", tip)
    nr = pg.locator("table.pgrid .q.s-not-run").first.get_attribute("title")
    self.assertIn("not run: the warm-up failed (exit 1)", nr)
    # rows: n, then step; the values' columns
    heads = pg.locator("table.pgrid").first.locator("th.vcol").all_inner_texts()
    self.assertEqual(heads, ["n", "step"])
    first = [pg.locator("table.pgrid").first.locator("tbody tr").nth(i).locator("td.vals").all_inner_texts() for i in range(3)]
    self.assertEqual(first, [["1", "a"], ["1", "b"], ["2", "a"]])

  def test_the_conditions_chosen_of_values(self):
    pg = self.grid()
    rows = lambda: pg.locator("table.pgrid").first.locator("tbody tr")  # noqa: E731
    pg.select_option("#pt-add", "n")
    d = pg.locator("#pt-w-n")
    expect(d).to_have_attribute("open", "")  # (its boxes open, nothing ticked: no condition yet)
    expect(d.locator("label")).to_have_text(["1 2 data points", "2 2 data points", "3 2 data points"])
    expect(rows()).to_have_count(6)
    d.locator('input[value="2"]').check()
    expect(rows()).to_have_count(2)
    d.locator('input[value="3"]').check()
    expect(rows()).to_have_count(4)
    expect(d.locator("summary")).to_have_text("n: 2, 3")
    expect(d).to_have_attribute("open", "")  # (drawn anew: still open, the box focused)
    self.assertEqual(pg.evaluate("document.activeElement.value"), "3")
    pg.keyboard.press("Escape")
    pg.select_option("#pt-add", "step")
    s = pg.locator("#pt-w-step")
    s.locator('input[value=\'"b"\']').check()
    expect(rows()).to_have_count(2)
    expect(s.locator("label")).to_have_text(["a 2 data points", "b 2 data points"])  # (of the other conditions: n 2 or 3)
    expect(d.locator("label")).to_have_text(["1 1 data point", "2 1 data point", "3 1 data point"])
    expect(pg.locator("#pt-q")).to_have_count(0)  # (no filter typed: + Filter… only)
    pg.locator('[data-pwrm="n"]').click()  # (any n again)
    expect(rows()).to_have_count(3)
    expect(pg.locator("#pt-w-n")).to_have_count(0)
    self.assertEqual(pg.evaluate("document.activeElement.id"), "pt-add")

  def test_the_machines_chosen_of_the_filter(self):
    pg = self.grid()
    cols = lambda: pg.locator("table.pgrid th.eh")  # noqa: E731
    expect(cols()).to_have_count(5)
    expect(pg.locator("#run-view [data-onfilter]")).to_have_count(0)  # (no machine select of its own: + Filter… has it)
    pg.select_option("#pt-add", "@machine")
    d = pg.locator("#pt-w-\\@machine")
    expect(d.locator("label")).to_have_count(5)
    expect(d.locator("label").first).to_contain_text("6 data points")
    d.locator('input[value="local%e2"]').check()
    expect(cols()).to_have_count(1)
    d.locator('input[value="local%e3"]').check()
    expect(cols()).to_have_count(2)
    expect(pg.locator("table.pgrid .q")).to_have_count(6 * 2 * 3)
    pg.keyboard.press("Escape")
    pg.select_option("#pt-add", "n")
    pg.locator("#pt-w-n").locator('input[value="2"]').check()
    expect(d.locator("label").first).to_contain_text("2 data points")  # (of the values' conditions: n 2)
    expect(pg.locator("table.pgrid .q")).to_have_count(2 * 2 * 3)
    pg.locator('[data-pwrm="@machine"]').click()  # (every machine again)
    expect(cols()).to_have_count(5)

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
    self.assertEqual(pg.locator(".svhead [data-run='try'], .svhead [data-run='run']").count(), 0)  # (Run…, not Try and Run)

  def test_a_link_to_runs_of_before_lands_on_data_points(self):
    pg = self.grid(f"#/runs/{NAME}/runs")
    expect(pg).to_have_url(re.compile(rf"#/runs/{NAME}/points$"))

  def test_bands_of_whole_machines_when_narrow(self):
    pg = self.grid()
    self.assertEqual(pg.locator("#pg .mband").count(), 1)
    pg.set_viewport_size({"width": 900, "height": 900})
    pg.add_style_tag(content="#run-view { max-width: 380px }")  # (a narrow pane; a window as narrow as a phone: cards, test_phone)
    expect(pg.locator("#pg .mband")).not_to_have_count(1)
    n = pg.locator("#pg .mband").count()
    self.assertEqual(pg.locator("table.pgrid th.eh").count(), 5)  # (each environment once, in one band or another)
    self.assertEqual(pg.locator("table.pgrid .q").count(), 30 * 3)
    self.assertGreater(n, 1)
    sideways = pg.evaluate("[...document.querySelectorAll('#pg .mband')].some(b => b.scrollWidth > b.clientWidth + 1)")
    self.assertFalse(sideways)

  def test_a_study_of_runs_converted_at_the_start(self):
    """demo, a study of runs: converted when the server started; its Runs of before: its Data points."""
    pg = self.open("#/runs/demo/runs", wait="table.pgrid")
    tabs = pg.locator(".svhead .tabbar").inner_text()
    self.assertIn("Data points", tabs)
    self.assertNotIn("Runs", tabs)
    expect(pg).to_have_url(re.compile(r"#/runs/demo/points$"))
    p = next(x for x in self.sb.get(f"/api/study/{NAME}/points")["points"] if x["slug"] == "step=a_n=1" and x["target"] == "local%default")
    self.assertEqual([x["state"] for x in p["slots"]], ["collected", "collected", "failed"])


class PointsChooseTest(PageTest):
  """Choosing on the grid and the command bar (static/js/points/choose.js, cmdbar.js): a square, a cell, a row's and a
  machine's tick, a state's chip, a Run, Shift's rectangle; each command with how many it does and what it leaves out;
  Run… with its plan, kept through a reload; Don't count and Count done."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    PointsGridTest.prepare.__func__(cls, sb)

  def grid(self):
    pg = self.open(f"#/runs/{NAME}/points", wait="table.pgrid")
    page_modules(pg)  # (a page of its own: its choice kept for it alone)
    return pg

  def sq(self, pg, slug, rep, env="default"):
    i = pg.evaluate(f"shipyard.app.ptData.data.points.findIndex(p => p.slug === {slug!r} && p.target === 'local%{env}')")
    return pg.locator(f"table.pgrid .q[data-sq='{i}:{rep}']")

  def bar(self, pg):
    return pg.locator(".ptbar")

  def test_a_square_a_cell_a_state_and_what_the_commands_do(self):
    pg = self.grid()
    expect(self.bar(pg)).to_contain_text("Choose repeats")
    self.sq(pg, "step=a_n=1", 3).click()  # (failed)
    expect(self.bar(pg)).to_contain_text("1 repeat chosen of 1 data point")
    expect(self.sq(pg, "step=a_n=1", 3)).to_have_class(re.compile(r"\bon\b"))
    expect(pg.locator(".ptbar [data-ptact='collect']")).to_have_text("Run 1…")
    expect(pg.locator(".ptbar [data-ptact='rerun']")).to_have_count(0)  # (Run… does it)
    expect(pg.locator(".ptbar [data-ptact='cancel']")).to_be_disabled()
    self.assertIn("left out: 1 not under way", pg.locator(".ptbar [data-ptact='cancel']").get_attribute("title"))
    pg.locator("table.pgrid td.pc").first.click(position={"x": 70, "y": 6})  # (beside the squares: the cell, all its repeats)
    expect(self.bar(pg)).to_contain_text("3 repeats chosen of 1 data point")  # (r2 chosen already: all three now)
    expect(pg.locator(".ptbar [data-ptact='dont_count']")).to_have_text("Don't count 2")
    pg.locator(".ptline [data-ptstate='not run']").click()
    expect(self.bar(pg)).to_contain_text("5 repeats chosen of 2 data points")
    expect(pg.locator(".svhead [data-ptact='collect']")).to_have_text("Run 3…")  # (the head's: of the chosen)
    pg.locator(".ptbar [data-ptact='clear']").click()
    expect(self.bar(pg)).to_contain_text("Choose repeats")
    expect(pg.locator(".svhead [data-ptact='collect']")).to_have_text("Run 88…")  # (all to run: 84 to do, 2 failed, 2 not run)

  def test_run_of_failed_and_collected_ones_ticked(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=1", 3).click()  # (failed)
    self.sq(pg, "step=a_n=1", 2).click(modifiers=["Control"])  # (collected)
    expect(self.bar(pg)).to_contain_text("2 repeats chosen")
    b = pg.locator(".ptbar [data-ptact='collect']")
    expect(b).to_have_text("Run 1…")
    self.assertIn("left out: 1 collected: unless ticked in Run…", b.get_attribute("title"))
    b.click()
    dl = pg.locator("dialog")
    expect(dl.locator("[data-pcstate='failed']")).to_be_checked()
    expect(dl.locator("[data-pcstate='collected']")).not_to_be_checked()  # (again: only if ticked)
    expect(dl.locator(".pcstates")).to_contain_text("again, the new attempt replacing the one that counts")
    expect(dl.locator("[data-pcgo]")).to_have_text("Run 1")
    dl.locator("[data-pcstate='collected']").check()
    expect(dl.locator("[data-pcgo]")).to_have_text("Run 2")
    dl.locator("[data-pcstate='failed']").uncheck()
    dl.locator("[data-pcstate='collected']").uncheck()
    expect(dl.locator("[data-pcplan]")).to_contain_text("No state ticked")
    expect(dl.locator("[data-pcgo]")).to_be_disabled()
    dl.locator("button[value='no']").click()

  def test_ticks_a_collect_and_shift(self):
    pg = self.grid()
    pg.locator("table.pgrid input[data-ptcol='local%e2']").check()
    expect(self.bar(pg)).to_contain_text("18 repeats chosen of 6 data points")
    pg.locator("table.pgrid input[data-ptrow='0']").check()
    expect(self.bar(pg)).to_contain_text("30 repeats chosen of 10 data points")  # (row 0: 15, 3 of them on e2 chosen already)
    expect(pg.locator("table.pgrid input[data-ptall]")).to_have_js_property("indeterminate", True)
    pg.locator(".ptbar [data-ptact='clear']").click()
    pg.select_option("select[data-ptcollect]", str(self.batch))
    expect(self.bar(pg)).to_contain_text("6 repeats chosen of 2 data points")
    pg.locator(".ptbar [data-ptact='clear']").click()
    self.sq(pg, "step=a_n=1", 2, "e2").click()
    self.sq(pg, "step=b_n=2", 3, "e3").click(modifiers=["Shift"])  # (rows 0 to 3 × e2, e3 × r1, r2)
    expect(self.bar(pg)).to_contain_text("16 repeats chosen of 8 data points")
    pg.reload()
    pg.wait_for_selector("table.pgrid")
    page_modules(pg)
    expect(self.bar(pg)).to_contain_text("16 repeats chosen of 8 data points")  # (kept for the browser tab)

  def test_collect_shows_its_plan(self):
    pg = self.grid()
    self.sq(pg, "step=b_n=3", 1, "e5").click()
    self.sq(pg, "step=b_n=3", 2, "e5").click()
    pg.locator(".ptbar [data-ptact='collect']").click()
    dl = pg.locator("dialog")
    facts = dl.locator("table.pfacts")
    expect(facts.locator("tr")).to_have_text([re.compile(r"^runs\s*2 repeats of 1 data point on 1 machine \(1 warm-up, 1 repeat\)"),
                                             re.compile(r"^Slurm jobs\s*1 job \(1 single job\)"), re.compile(r"^steps per job\s*2 \(2 steps in all"),
                                             re.compile(r"^longest job\s*0:10 \(its --time\)"),
                                             re.compile(r"^node-hours\s*at most 0.17 .* about 0.17 \(none ran before: each step at its time limit\)"),
                                             re.compile(r"^builds first")])
    jobs = dl.locator("table.pjobs tbody tr")
    expect(jobs.first).to_contain_text("local%e5 · 1 node · 1 data point")  # (its machine and environment, its nodes, data points)
    expect(jobs.nth(1)).to_have_text(re.compile(r"job: warm-ups, each with its r1\s*1\s*2\s*0:10\s*0.17\s*0.17"))
    expect(dl.locator("details.ptext pre.ptplan")).to_contain_text("Run 2 repeats of 1 data point on 1 machine: 1 warm-up, 1 repeat")  # (folded: as the CLI says it)
    expect(dl.locator("[data-pcgo]")).to_have_text("Run 2")
    dl.locator("[data-pcnext]").check()  # (only the next: its warm-up)
    expect(facts).to_contain_text("1 repeat of 1 data point")
    dl.locator("[data-pcwhich='all']").check()
    expect(facts).to_contain_text("2 repeats of 1 data point")
    up = dl.locator("input[data-pcupto]")  # (up to N of each: of the study's 3, its warm-up among them)
    expect(up).to_have_value("2")
    expect(dl.locator("[data-pcuptoof]")).to_have_text("w1 r1")
    up.fill("1")
    up.press("Enter")  # (the plan again, the dialog open)
    expect(dl.locator("[data-pcwhich='upto']")).to_be_checked()
    expect(dl.locator("[data-pcuptoof]")).to_have_text("w1")
    expect(facts).to_contain_text("1 repeat of 1 data point on 1 machine (1 warm-up, 0 repeats)")
    expect(dl.locator("[data-pcplan]")).to_contain_text("Left out: 1 past the first 1 of its data point (up to 1)")
    expect(dl.locator("[data-pcgo]")).to_have_text("Run 1")
    up.fill("9")
    up.press("Enter")  # (at most the study's repeats)
    expect(up).to_have_value("3")
    expect(facts).to_contain_text("2 repeats of 1 data point")
    dl.locator("button[value='no']").click()

  def test_collect_the_time_limit_of_each_job_the_plan_again(self):
    pg = self.grid()
    pg.locator(".svhead [data-ptact='collect']").click()  # (all to run: no job_time, a job per shape)
    dl = pg.locator("dialog")
    jobs = lambda: dl.locator("table.pfacts tr", has_text="Slurm jobs")  # noqa: E731
    count = lambda: int(re.search(r"Slurm jobs\s*(\d+) job", jobs().inner_text()).group(1))  # noqa: E731
    expect(jobs()).to_contain_text("job")
    before = count()
    f, h, m, sec = dl.locator("input[data-pcjt]"), dl.locator(".pjt [data-hmh]"), dl.locator(".pjt [data-hmm]"), dl.locator(".pjt [data-hms]")
    expect(f).to_have_value("")  # (empty: the study's)
    expect(h).to_have_attribute("placeholder", "")
    hint = dl.locator("[data-pcjth]")
    expect(hint).to_contain_text("empty: the study's (no limit)")
    m.fill("10")
    m.press("Enter")  # (the plan again, the dialog open)
    expect(dl).to_be_visible()
    expect(f).to_have_value("00:10:00")
    expect(h).to_have_value("0")
    expect(sec).to_have_value("0")
    expect(jobs()).not_to_contain_text(f"{before} job")
    self.assertGreater(count(), before)
    expect(dl.locator("table.pfacts tr", has_text="longest job")).to_contain_text("0:10")  # (each job its --time)
    expect(dl.locator("table.pjobs tbody tr:not(.pshape)").first).to_contain_text("0:10")
    expect(hint).to_contain_text("the study's (no limit)")
    expect(dl.locator("details.ptext pre.ptplan")).to_contain_text("time limit of each job: 00:10:00 for this Run (the study's longest job: no limit)")
    hint.locator("a", has_text="fewest jobs from").click()  # (the time from which there are as few as with no limit)
    expect(jobs()).to_contain_text(f"{before} job")
    h.fill("0")
    m.fill("3")  # (each step 5 minutes: none fits, all left out, said)
    m.press("Enter")
    expect(hint).to_contain_text("left out, longer alone")
    expect(dl.locator("[data-pcplan] .banner.warn")).to_contain_text("Left out, each longer alone than a job may take")
    expect(dl.locator("[data-pcgo]")).to_be_disabled()
    hint.locator("a", has_text="raise to 0:05").click()
    expect(m).to_have_value("5")
    expect(hint).not_to_contain_text("left out")
    expect(dl.locator("[data-pcgo]")).to_be_enabled()
    m.press("ArrowDown")  # (each arrow: the plan again once they rest)
    m.press("ArrowDown")
    expect(f).to_have_value("00:03:00")
    expect(hint).to_contain_text("left out, longer alone")
    h.fill("")
    m.fill("")
    m.press("Enter")  # (empty: the study's again)
    expect(f).to_have_value("")
    expect(jobs()).to_contain_text(f"{before} job")
    dl.locator("button[value='no']").click()

  def test_dont_count_then_count(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=1", 2).click()
    pg.locator(".ptbar [data-ptact='dont_count']").click()
    expect(self.sq(pg, "step=a_n=1", 2)).to_have_class(re.compile(r"s-to-do"))
    self.assertIn("not to count", self.sq(pg, "step=a_n=1", 2).get_attribute("title"))
    expect(pg.locator(".ptbar [data-ptact='count']")).to_have_text("Count 1")
    pg.locator(".ptbar [data-ptact='count']").click()
    expect(self.sq(pg, "step=a_n=1", 2)).to_have_class(re.compile(r"s-collected"))


class PointTabTest(PageTest):
  """A data point's tab (static/js/points/ptab.js, attempt.js): opened by a double click on a square (its attempt shown) or a
  cell; its repeats, each with its attempts; an attempt's view: what it is, why it failed, its errors found (file:line), stdout,
  stderr, its files, its history; several tabs in the URL, kept through a reload, each closed by its ✕ or Escape; Don't count and Count of one."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    PointsGridTest.prepare.__func__(cls, sb)
    with sb.patched_env():
      y = sb.yard()
      try:
        a = y.one("SELECT * FROM attempts WHERE id=?", (cls.failed,))
        d = y.attempt_local(y.study(NAME), a)
        d.mkdir(parents=True, exist_ok=True)
        (d / "stdout").write_text("hello out\n")
        (d / "stderr").write_text("boom: it broke\nerror: the solver diverged\n")
        (d / "out.txt").write_text("result 42\n")
        y.x("INSERT INTO attempt_events (attempt, at, seen, what, text) VALUES (?, 2, 2, 'failed', 'exit 3')", (cls.failed,))
        sd = sb.root / "studies" / NAME / "shared" / "dp"  # (its shared directory, {shared_dir}: on the machine, where the study's are)
        (sd / "sub").mkdir(parents=True, exist_ok=True)
        (sd / "ktune_cache.dat").write_text("tuned 7\n")
        (sd / "sub" / "old.dat").write_text("old\n")
        (sd.parent / "old").mkdir(exist_ok=True)  # (another: Run…'s Shared data deletes it)
        (sd.parent / "old" / "x.dat").write_text("x\n")
        y.x("UPDATE attempts SET run_env=json_set(COALESCE(run_env, '{}'), '$.shared_dir', ?) WHERE id=?", (str(sd), cls.failed))
        cls.long = sb.add_attempt(y, NAME, "step=b_n=3", 1, "failed", batch=cls.batch, exit_code="1:0")  # (a long stderr, its error in the middle)
        d = y.attempt_local(y.study(NAME), y.one("SELECT * FROM attempts WHERE id=?", (cls.long,)))
        d.mkdir(parents=True, exist_ok=True)
        (d / "stdout").write_text("")
        (d / "stderr").write_text("".join(f"step {i} fine\n" if i != 2000 else "error: deep trouble\n" for i in range(1, 5001)))
      finally:
        y.db.close()

  def grid(self):
    pg = self.open(f"#/runs/{NAME}/points", wait="table.pgrid")
    page_modules(pg)
    return pg

  def sq(self, pg, slug, rep, env="default"):
    return PointsChooseTest.sq(self, pg, slug, rep, env)

  def test_a_double_click_elsewhere_opens_nothing(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=1", 3).click()  # (the one clicked last: not opened by a double click beside the grid)
    pg.locator("#run-view .ptbar [data-ptact='clear']").click()
    expect(pg.locator("#run-view .ptbar")).to_contain_text("Choose repeats")
    pg.locator("#run-view .ptbar .said").dblclick()
    pg.locator("table.pgrid thead th.mh").first.dblclick()
    pg.locator(".ptline > .meta").first.dblclick()
    expect(pg.locator(".svhead [data-rtab^='pt:']")).to_have_count(0)
    self.assertIn(f"#/runs/{NAME}/points", pg.url)

  def test_a_long_file_its_start_its_end_more_and_around_an_error(self):
    pg = self.grid()
    self.sq(pg, "step=b_n=3", 1).dblclick()
    v = pg.locator(".attview")
    v.locator("[data-attpane='stderr']").click()
    head, pre = v.locator(".attfile"), v.locator("pre[data-keep]")
    expect(head).to_contain_text("its end shown")
    expect(pre).to_contain_text("step 5000 fine")
    expect(pre).not_to_contain_text("step 1 fine\n")
    v.locator("[data-attfrom='start']").click()
    expect(head).to_contain_text("its start shown")
    expect(pre).to_contain_text("step 1 fine")
    expect(pre).not_to_contain_text("step 5000 fine")
    v.locator("[data-attmore]").click()  # (4 times as much: here all of it, 72 kB)
    expect(pre).to_contain_text("step 5000 fine")
    expect(pre).to_contain_text("step 1 fine")
    expect(head).not_to_contain_text("shown")
    expect(v.locator("[data-attfrom], [data-attmore]")).to_have_count(0)
    err = v.locator(".atterrs [data-attopen='stderr']")
    expect(err).to_have_text("stderr:2000")
    err.click()  # (an error's line: the file around it, the line marked)
    expect(head).to_contain_text("around line 2000 shown")
    expect(pre.locator(".ll.hit")).to_have_text(re.compile("error: deep trouble"))
    expect(v.locator("[data-attfrom]")).to_have_text(["the start", "the end"])

  def test_a_square_opens_its_data_point_with_its_attempt(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=1", 3).dblclick()
    expect(pg.locator("#pt-head")).to_have_text("Data point step=a_n=1")
    self.assertIn(f"#/runs/{NAME}/point/local%25default/step=a_n=1?att={self.failed}", pg.url)
    expect(pg.locator(".svhead [data-rtab^='pt:']")).to_have_count(1)
    expect(pg.locator(".svhead [data-rtab^='pt:'].on")).to_contain_text("local default · step=a · n=1")
    rows = pg.locator("table.ptreps tr")
    expect(rows).to_have_count(4)  # (its head, w1, r1, r2)
    expect(rows.nth(3)).to_contain_text("failed")
    v = pg.locator(".attview")
    expect(v.locator("#att-head")).to_have_text(f"Attempt #{self.failed}")
    expect(v).to_contain_text("exit 3")
    expect(v).to_contain_text(f"Run #{self.batch}")
    expect(v.locator(".atterrs [data-attopen='stderr']")).to_have_text("stderr:2")  # (its errors found, each with its file and line)
    expect(v.locator(".atterrs").last).to_contain_text("error: the solver diverged")
    expect(v.locator(".logview, pre").first).to_contain_text("hello out")  # (stdout first)
    v.locator("[data-attpane='stderr']").click()
    expect(pg.locator(".attview")).to_contain_text("boom: it broke")
    pg.locator(".attview [data-attpane='files']").click()
    expect(pg.locator(".attview tr[data-attopen='out.txt']")).to_be_visible()
    pg.locator(".attview tr[data-attopen='out.txt']").click()
    expect(pg.locator(".attview")).to_contain_text("result 42")
    v.locator("[data-attwhere='shared']").click()  # (its shared directory: its files, never stdout of it)
    expect(v.locator("[data-attpane='files']")).to_have_class(re.compile(r"\bon\b"))
    v.locator("tr[data-attopen='ktune_cache.dat']").click()
    expect(v).to_contain_text("tuned 7")
    v.locator("[data-attpane='stdout']").click()  # (stdout: its own again)
    expect(v.locator("[data-attwhere].on")).to_have_text("copied back")
    expect(v.locator(".logview, pre").first).to_contain_text("hello out")
    pg.locator(".attview [data-attpane='history']").click()
    expect(pg.locator(".attview table.atthist")).to_contain_text("exit 3")

  def test_delete_of_a_directory_of_its_shared_directory(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=1", 3).dblclick()
    v = pg.locator(".attview")
    v.locator("[data-attwhere='shared']").click()
    expect(v.locator("[data-attshdel]")).to_be_visible()  # (of its shared directory itself, at its top)
    v.locator("tr[data-attdir='sub']").click()
    expect(v.locator("tr[data-attopen='sub/old.dat']")).to_be_visible()
    asked = []
    pg.once("dialog", lambda d: (asked.append(d.message), d.accept()))
    v.locator("[data-attshdel]").click()
    expect(v.locator("tr[data-attopen='ktune_cache.dat']")).to_be_visible()  # (then the directory above)
    expect(v.locator("tr[data-attdir='sub']")).to_have_count(0)
    self.assertIn("/shared/dp/sub", asked[0])
    self.assertFalse((self.sb.root / "studies" / NAME / "shared" / "dp" / "sub").exists())

  def test_runs_shared_data_deleted_first(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=1", 3).click()  # (failed: Run… of it)
    pg.locator(".ptbar [data-ptact='collect']").click()
    dl = pg.locator("dialog")
    box = dl.locator("[data-pcshared]")
    expect(box).to_contain_text("Shared data is still there")
    box.locator("input[data-pcshsel='local'][value='old']").check()
    pg.once("dialog", lambda d: d.accept())
    box.locator("[data-pcshdel='local']").click()
    expect(box.locator("input[value='dp']")).to_be_visible()
    expect(box.locator("input[value='old']")).to_have_count(0)
    self.assertFalse((self.sb.root / "studies" / NAME / "shared" / "old").exists())
    dl.locator("button[value='no']").click()

  def test_reports_left_on_the_machine(self):
    """A warm-up's profiler reports are not copied back: its view says so, and how to have them; one that left none says nothing."""
    pg = self.grid()
    left = []
    patched(pg, re.compile(rf"/api/attempt/{self.failed}(\?|$)"), lambda d: d.update(left=left))
    self.sq(pg, "step=a_n=1", 3).dblclick()
    v = pg.locator(".attview")
    expect(v.locator("#att-head")).to_have_text(f"Attempt #{self.failed}")
    expect(v).not_to_contain_text("stay on the machine")
    left += ["*.nsys-rep", "rocprof"]
    pg.reload()
    say = v.locator("p.meta", has_text="stay on the machine")
    expect(say).to_have_text("Its profiler's reports (*.nsys-rep, rocprof) stay on the machine: a warm-up's are not copied back")
    self.assertIn('collect = ["*.nsys-rep", "rocprof"]', say.get_attribute("title"))

  def test_an_attempts_job_and_run_in_the_tab_jobs(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=1", 3).dblclick()
    v = pg.locator(".attview")
    expect(v.locator("#att-head")).to_have_text(f"Attempt #{self.failed}")
    job = pg.evaluate(f"shipyard.app.ptAtts.get({self.failed}).data.job")
    v.locator("[data-attjob]").click()  # (its job: in Jobs, its Run unfolded, it marked, its attempts listed)
    expect(pg.locator(".svhead [data-rtab='jobs']")).to_have_attribute("aria-selected", "true")
    row = pg.locator("#run-view table.jobs tr.jfocus")
    expect(row).to_have_count(1)
    expect(row).to_have_attribute("data-job", str(job["id"]))
    expect(row).to_contain_text(job["job"])
    expect(row).to_be_in_viewport()
    expect(pg.locator("#run-view tr.jpanel tr.attfocus")).to_contain_text(f"#{self.failed}")
    pg.go_back()  # (back: the data point's tab, the attempt shown)
    expect(pg.locator(".attview #att-head")).to_have_text(f"Attempt #{self.failed}")
    pg.locator(".attview [data-attrun]").click()  # (its Run: in Jobs, unfolded)
    expect(pg.locator(f"#run-view details.jcollect:has(summary[data-jcfold='{self.batch}'])")).to_have_attribute("open", "")
    pg.locator("#run-view tr.jpanel tr.attfocus a[data-jatt]").click()  # (and to the attempt again)
    expect(pg.locator(".attview #att-head")).to_have_text(f"Attempt #{self.failed}")

  def test_several_tabs_kept_through_a_reload_and_closed(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=1", 1).dblclick()
    expect(pg.locator("#pt-head")).to_have_text("Data point step=a_n=1")
    pg.locator(".svhead [data-rtab='points']").click()
    pg.wait_for_selector("table.pgrid")
    pg.locator("table.pgrid td.pc").nth(5).dblclick(position={"x": 70, "y": 6})  # (a cell: no attempt shown)
    expect(pg.locator(".svhead [data-rtab^='pt:']")).to_have_count(2)
    expect(pg.locator("#ptatt")).to_contain_text("An attempt: its history")
    self.assertIn("popen=", pg.url)
    pg.reload()
    pg.wait_for_selector("#pt-head")
    expect(pg.locator(".svhead [data-rtab^='pt:']")).to_have_count(2)
    pg.locator(".svhead [data-rtab^='pt:'].on + [data-ptclose]").click()
    expect(pg.locator(".svhead [data-rtab^='pt:']")).to_have_count(1)
    expect(pg.locator("#pt-head")).to_have_text("Data point step=a_n=1")  # (the one on its left)
    pg.locator("table.ptreps").click()
    pg.keyboard.press("Escape")
    pg.wait_for_selector("table.pgrid")
    expect(pg.locator(".svhead [data-rtab^='pt:']")).to_have_count(0)

  def test_dont_count_then_count_of_an_attempt(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=1", 2).dblclick()
    v = pg.locator(".attview")
    expect(v.locator(".atthead")).to_contain_text("counts")
    v.locator("[data-attact='dont_count']").click()
    expect(pg.locator(".attview .atthead")).to_contain_text("does not count (Don't count)")
    expect(pg.locator("table.ptreps tr").nth(2)).to_contain_text("to do")
    pg.locator(".attview [data-attact='count']").click()
    expect(pg.locator(".attview [data-attact='dont_count']")).to_be_visible()
    expect(pg.locator("table.ptreps tr").nth(2)).to_contain_text("collected")


class PointsFetchTest(PageTest):
  """Fetch of data points' attempts (points/cmdbar.js ptFetch, runs/fetch.js's dialog): what each misses, looked at on the
  machine first, then fetched; from the bar (of the repeats chosen) and from an attempt's view."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    sb.add_study("df", 'name = "df"\ncode = "demo"\ntargets = ["local%default"]\n[axes]\nn = [1, 2]\n[[step]]\nname = "a"\ntime = "00:05:00"\n'
                       'script = "{launcher} {prefix}/bin/demo --n {n}"\n[[output]]\nname = "o"\npath = "out.json"\n')
    with sb.patched_env():
      y = sb.yard()
      try:
        cls.ids = []
        for n in (1, 2):
          d = sb.root / "studies" / "df" / "runs" / "local" / f"n={n}"
          d.mkdir(parents=True)
          (d / "out.json").write_text('{"t": 1}\n' if n == 1 else "{}")
          cls.ids.append(sb.add_attempt(y, "df", f"step=a_n={n}", 1, dir=str(d), copied="{}", asked="[]"))
      finally:
        y.db.close()

  def grid(self):
    pg = self.open("#/runs/df/points", wait="table.pgrid")
    page_modules(pg)
    return pg

  def sq(self, pg, slug):
    i = pg.evaluate(f"shipyard.app.ptData.data.points.findIndex(p => p.slug === {slug!r})")
    return pg.locator(f"table.pgrid .q[data-sq='{i}:1']")

  def test_from_the_bar_and_an_attempts_view(self):
    pg = self.grid()
    expect(self.sq(pg, "step=a_n=1")).to_have_class(re.compile(r"s-files-missing"))
    self.sq(pg, "step=a_n=1").click()
    b = pg.locator(".ptbar [data-ptact='fetch']")
    expect(b).to_have_text("Fetch 1…")
    b.click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_have_text("Fetch missing files")
    expect(dl.locator('[data-fwhat="o"]')).to_contain_text("o: not asked for then → there, copied: out.json")
    expect(dl.locator("[data-fgo]")).to_have_text("Fetch 1 file (9 B) of 1 attempt")
    dl.locator("button[value='no']").click()  # (closed: nothing fetched)
    expect(dl).to_have_count(0)
    expect(self.sq(pg, "step=a_n=1")).to_have_class(re.compile(r"s-files-missing"))
    b.click()
    dl.locator("[data-fgo]").click()
    expect(dl).to_have_count(0)
    expect(pg.locator("#toasts .tmsg").last).to_have_text("Fetch: 1 attempt")
    expect(self.sq(pg, "step=a_n=1")).to_have_class(re.compile(r"s-collected"))
    self.sq(pg, "step=a_n=2").dblclick()
    v = pg.locator(".attview")
    v.locator("button.small[data-attact='fetch']").click()
    expect(dl.locator("[data-fgo]")).to_have_text("Fetch 1 file (2 B) of 1 attempt")
    dl.locator("button[value='no']").click()
    m = v.locator("button.missb")  # (its badge opens it too)
    expect(m).to_have_text("1 file missing")
    expect(m).to_have_attribute("title", re.compile(r"o: not asked for then"))
    m.click()
    expect(dl.locator("[data-fgo]")).to_have_text("Fetch 1 file (2 B) of 1 attempt")
    dl.locator("button[value='no']").click()
    r = pg.locator("table.ptreps button[data-ptfetch]")  # (and its repeat's state)
    expect(r).to_have_text("files missing")
    r.click()
    expect(dl.locator("[data-fgo]")).to_have_text("Fetch 1 file (2 B) of 1 attempt")
    dl.locator("[data-fgo]").click()
    expect(pg.locator(".attview [data-attact='fetch']")).to_have_count(0)
    expect(r).to_have_count(0)


class PointsAcceptTest(PageTest):
  """Accept as current… of attempts (points/accept.js): what changed since they ran (as it ran, against now), those of the same
  change together, then accepted; from the bar and from an attempt's view (closed: nothing accepted)."""
  viewport = {"width": 1500, "height": 1000}
  STUDY = 'name = "da"\ncode = "demo"\ntargets = ["local%default"]\n[axes]\nn = [1, 2]\n[[step]]\nname = "a"\ntime = "00:05:00"\nscript = """{}"""\n'

  @classmethod
  def prepare(cls, sb):
    sb.add_study("da", cls.STUDY.format("echo one\n{launcher} {prefix}/bin/demo --n {n}\n"))
    with sb.patched_env():
      y = sb.yard()
      try:
        cls.ids = [sb.add_attempt(y, "da", f"step=a_n={n}", 1) for n in (1, 2)]
      finally:
        y.db.close()
    sb.add_study("da", cls.STUDY.format("echo two\n{launcher} {prefix}/bin/demo --n {n}\n"))

  def sq(self, pg, slug):
    return PointsFetchTest.sq(self, pg, slug)

  def test_from_the_bar_and_an_attempts_view(self):
    pg = self.open("#/runs/da/points", wait="table.pgrid")
    page_modules(pg)
    expect(self.sq(pg, "step=a_n=1")).to_have_class(re.compile(r"s-outdated"))
    self.sq(pg, "step=a_n=2").dblclick()  # (its view: Accept…, closed)
    pg.locator(".attview [data-attact='accept']").click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator(".olditem.chg")).to_have_count(1)
    expect(dl.locator(".olditem.chg")).to_contain_text("1 attempt")
    expect(dl.locator(".oldwhy")).to_have_text("its step script changed")
    expect(dl.locator(".vhfile")).to_contain_text("the step script of a")
    expect(dl.locator(".vhfile")).to_contain_text("echo one")
    dl.locator("[data-paclose]").click()
    expect(dl).to_have_count(0)
    expect(pg.locator(".attview [data-attact='accept']")).to_be_visible()
    pg.locator(".rtabs [data-rtab='points'], [data-rtab='points']").first.click()
    pg.wait_for_selector("table.pgrid")
    self.sq(pg, "step=a_n=1").click()
    self.sq(pg, "step=a_n=2").click(modifiers=["Shift"])
    b = pg.locator(".ptbar [data-ptact='accept']")
    expect(b).to_have_text("Accept 2…")
    b.click()
    expect(dl.locator(".olditem.chg")).to_contain_text("2 attempts")
    expect(dl.locator("[data-pago]")).to_have_text("Accept as current")
    dl.locator("[data-pago]").click()
    expect(dl).to_have_count(0)
    expect(pg.locator("#toasts .tmsg").last).to_have_text("2 attempts accepted as current")
    expect(self.sq(pg, "step=a_n=1")).to_have_class(re.compile(r"s-collected"))
    expect(self.sq(pg, "step=a_n=2")).to_have_class(re.compile(r"s-collected"))


class JobsTabTest(PageTest):
  """The tab Jobs (static/js/points/jobs.js): the study's jobs by Run, the newest unfolded, each with its state and its
  attempts by state; the attempts listed, one opening its data point's tab; a job's own files; of a machine not connected
  its jobs under way as last known, since when; Cancel of a job's attempts under way."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    PointsGridTest.prepare.__func__(cls, sb)
    with sb.patched_env():
      y = sb.yard()
      try:
        b = y.x("INSERT INTO batches (study, kind, created, note) VALUES (?, 'collect', 2, 'second')", (NAME,))[0]
        cls.second = b
        d = sb.root / "jobdir"
        d.mkdir(exist_ok=True)
        (d / "job.sh").write_text("#!/bin/bash\necho the job\n")
        (d / "stdout").write_text("job says hi\n")
        j = y.x("INSERT INTO jobs (study, target, batch, kind, state, job, dir, shape, reason) VALUES (?, 'local%e2', ?, 'warm', 'running', '777', ?, ?, 'None')",
                (NAME, b, str(d), '["--nodes=1", "--time=00:05:00"]'))[0]
        cls.job = j
        cls.going = sb.add_attempt(y, NAME, "step=a_n=3", 1, "running", target="local%e2", batch=b, job=j)
        sb.add_attempt(y, NAME, "step=a_n=3", 2, "queued", target="local%e2", batch=b, job=j)
        k = y.x("INSERT INTO jobs (study, target, batch, kind, state, job, dir, shape, reason) VALUES (?, 'local%e3', ?, 'repeat', 'queued', '778', ?, '[]', 'Priority')", (NAME, b, str(d)))[0]
        cls.job2 = k
        for slug in ("step=a_n=3", "step=b_n=3"):
          sb.add_attempt(y, NAME, slug, 2, "queued", target="local%e3", batch=b, job=k)
      finally:
        y.db.close()

  def jobs(self):
    pg = self.open(f"#/runs/{NAME}/jobs", wait="details.jcollect")
    page_modules(pg)
    return pg

  def test_jobs_by_collect_their_attempts_and_files(self):
    pg = self.jobs()
    cs = pg.locator("details.jcollect")
    expect(cs).to_have_count(2)
    expect(cs.nth(0).locator("summary")).to_contain_text(f"Run #{self.second}")
    expect(cs.nth(0)).to_have_attribute("open", "")
    expect(cs.nth(1)).not_to_have_attribute("open", "")  # (older, nothing under way)
    row = pg.locator(f"tr[data-job='{self.job}']")
    expect(row).to_contain_text("777")
    expect(row).to_contain_text("--nodes=1 --time=00:05:00")
    expect(row).not_to_contain_text("None")  # (Slurm's reason of a job waiting: of one queued only)
    expect(row.locator(".chips .badge")).not_to_have_count(0)  # (its attempts by state, as following has them: running, queued)
    expect(row.locator(".jprog")).to_have_attribute("aria-valuenow", "0")  # (its steps: none ended yet)
    expect(row.locator(".jprog + .meta")).to_have_text("0 of 2 steps ended")
    expect(pg.locator(f"tr[data-job='{self.job2}'] .jprog")).to_have_count(0)  # (queued: not started)
    row.locator("[data-jopen]").click()
    at = self.panel(pg, self.job)
    expect(at.get_by_role("tab", selected=True)).to_have_text("Attempts 2")
    expect(at).to_contain_text("step=a_n=3")
    at.get_by_role("tab", name="stdout").click()
    expect(at).to_contain_text("job says hi")
    at.get_by_role("tab", name="job.sh").click()
    expect(at).to_contain_text("echo the job")
    at.get_by_role("tab", name="Attempts").click()
    cs.nth(1).locator("summary").click()
    expect(cs.nth(1)).to_have_attribute("open", "")
    expect(cs.nth(1).locator(".jprog .jp-ok").first).to_be_visible()  # (jobs ended: their steps by how they ended)
    expect(cs.nth(1).locator(".jprog .jp-err").first).to_be_attached()
    expect(cs.nth(1).locator(".jprog + .meta").first).to_have_text(re.compile(r"^1 of 1 step ended$"))
    at.locator(f"[data-jatt='{self.going}']").click()
    expect(pg.locator("#pt-head")).to_have_text("Data point step=a_n=3")
    expect(pg.locator(".attview #att-head")).to_have_text(f"Attempt #{self.going}")

  def panel(self, pg, job):
    return pg.locator(f"tr.jpanel[data-of='{job}']")

  def test_a_job_opened_and_closed(self):
    """By its caret, or a click anywhere in its row but on some text chosen; several at once, each with its own tab, kept once it is closed."""
    pg = self.jobs()
    row, caret, at = [[pg.locator(sel.format(j)) for j in (self.job, self.job2)] for sel in ("tr[data-job='{}']", "tr[data-job='{}'] [data-jopen]", "tr.jpanel[data-of='{}']")]
    expect(caret[0]).to_have_attribute("aria-expanded", "false")
    row[0].locator("td").nth(1).click(position={"x": 5, "y": 5})
    expect(caret[0]).to_have_attribute("aria-expanded", "true")
    at[0].get_by_role("tab", name="stdout").click()
    expect(at[0]).to_contain_text("job says hi")
    caret[1].focus()
    pg.keyboard.press("Enter")
    expect(at[1]).to_contain_text("step=b_n=3")
    expect(caret[1]).to_be_focused()
    at[1].get_by_role("tab", name="Attempts").focus()
    pg.keyboard.press("ArrowRight")
    expect(at[1].get_by_role("tab", selected=True)).to_have_text(re.compile("^History"))
    pg.keyboard.press("End")  # (stderr: nothing in it; the other's as it was)
    expect(at[1].get_by_role("tab", name="stderr")).to_be_focused()
    expect(at[1]).to_contain_text("(empty)")
    expect(at[0]).to_contain_text("job says hi")
    row[0].locator("td").nth(4).click()
    expect(at[0]).to_have_count(0)
    caret[0].click()
    expect(at[0].get_by_role("tab", selected=True)).to_have_text("stdout")
    expect(at[0]).to_contain_text("job says hi")
    b = row[0].locator(".jshape .nobr").last.bounding_box()  # (some of its text chosen: open still)
    pg.mouse.move(b["x"] + 2, b["y"] + b["height"] / 2)
    pg.mouse.down()
    pg.mouse.move(b["x"] + b["width"] - 4, b["y"] + b["height"] / 2, steps=4)
    pg.mouse.up()
    self.assertIn("time", pg.evaluate("getSelection().toString()"))
    expect(at[0]).to_have_count(1)

  def test_how_long_an_attempt_took(self):
    """Minutes from 60 s on; so far, of the one running (it goes on); none of one queued or not run; a dash where it is not known."""
    def said(d):
      for j in (j for c in d["collects"] for j in c["jobs"] if j["id"] == self.job):
        a = j["attempts"][0]
        j["started"] = 1
        j["attempts"] = [{**a, "id": 9000 + i, "state": s, **more} for i, (s, more) in enumerate((("completed", {"took": 41.2}), ("completed", {"took": 86}), ("failed", {"took": 3725}), ("completed", {}), ("running", {"since": time.time() - 70}), ("queued", {}), ("not run", {})))]
    pg = self.open(f"#/runs/{NAME}/jobs", wait="details.jcollect", setup=lambda pg: patched(pg, re.compile(r"/api/study/[^/]+/jobs"), said))
    pg.locator(f"tr[data-job='{self.job}'] [data-jopen]").click()
    took = self.panel(pg, self.job).locator("td.jtook")
    expect(took).to_have_text(["41s", "1m 26s", "1h 2m", "–", re.compile(r"^1m 1\ds so far$"), "", ""])
    was = took.nth(4).inner_text()
    expect(took.nth(4)).not_to_have_text(was)
    expect(took.nth(4)).to_have_text(re.compile(r"^1m \d+s so far$"))

  def test_times_of_their_limits(self):
    """A job's time and each attempt's beside its limit: red once it ran out of it, amber close to it; the limit alone
    before it started; nothing of one not known, "no limit" of a step without one."""
    def said(d):
      jobs = [j for c in d["collects"] for j in c["jobs"]]
      j, k = (next(j for j in jobs if j["id"] == i) for i in (self.job, self.job2))
      a = j["attempts"][0]
      j.update(started=time.time() - 700, limit=10800)
      k.update(limit=5400)
      j["attempts"] = [{**a, "id": 9000 + i, "since": None, "took": None, "exit": None, "state": s, **more} for i, (s, more) in enumerate((
        ("completed", {"took": 75, "limit": 600}), ("timeout", {"took": 605, "limit": 600, "exit": "0:15"}), ("completed", {"took": 541, "limit": 600}),
        ("timeout", {"took": 40, "limit": 600, "exit": "1:0"}), ("completed", {"took": 20, "limit": 0}), ("completed", {"took": 20}), ("running", {"since": time.time() - 70, "limit": 900}),
        ("queued", {"limit": 5400}), ("not run", {"limit": 90}), ("queued", {"limit": 0}), ("queued", {})))]
      for c in d["collects"][1:]:
        c["jobs"][0].update(elapsed=739, limit=720, state="timeout")
        c["jobs"][1].update(elapsed=3725, limit=None)
    pg = self.open(f"#/runs/{NAME}/jobs", wait="details.jcollect", setup=lambda pg: patched(pg, re.compile(r"/api/study/[^/]+/jobs"), said))
    row = pg.locator(f"tr[data-job='{self.job}']")
    expect(row.locator(".jtime")).to_have_text(re.compile(r"^11m \d+s so far of 3h$"))
    expect(row.locator(".jprog + .meta")).to_have_text(re.compile(r"^7 of 11 steps ended · step 7 running, 1m \d+s of 15m$"))
    expect(pg.locator(f"tr[data-job='{self.job2}'] .jtime")).to_have_text("limit 1h 30m")
    row.locator("[data-jopen]").click()
    at = self.panel(pg, self.job).locator(".jattl tr")
    cells = [" ".join(x.split()) for x in at.evaluate_all("rs => rs.map(r => r.querySelector('.jtook').innerText + ' ' + r.querySelector('.jlimit').innerText)")]
    self.assertRegex(cells.pop(6), r"^1m \d+s of 15m$")
    self.assertEqual(cells, ["1m 15s of 10m", "10m 5s of 10m", "9m 1s of 10m", "40s of 10m", "20s no limit", "20s", "limit 1h 30m", "limit 1m 30s", "no limit", ""])
    self.assertEqual(at.evaluate_all("rs => rs.map(r => r.querySelector('.lout') ? 'out' : r.querySelector('.lnear') ? 'near' : '')"), ["", "out", "near", *[""] * 8])
    expect(at.nth(1)).not_to_contain_text("exit")  # (Slurm ended it at its limit; another's is said)
    expect(at.nth(3)).to_contain_text("exit 1:0")
    pg.locator("details.jcollect").nth(1).locator("summary").click()
    old = pg.locator("details.jcollect").nth(1).locator(".jtime")
    expect(old.nth(0)).to_have_text("took 12m 19s of 12m")
    expect(old.nth(0).locator(".lout")).to_have_text("12m 19s")
    expect(old.nth(1)).to_have_text("took 1h 2m")

  def test_fits_a_narrow_page(self):
    """Also a job of many nodes (its node list long), with an error naming a long path: broken, the table in its box."""
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        nodes = "nid[" + ",".join(f"{2400 + 2 * i:06d}" for i in range(40)) + "]"
        path = "/scratch/somewhere/shipyard/studies/dp/shared/local@e3/b500/nodes=2x2x2x4_size=64x64x64x128/ktune_cache.dat"
        k = y.x("INSERT INTO jobs (study, target, batch, kind, state, job, shape, nnodes, nodelist, error) VALUES (?, 'local%e3', ?, 'repeat', 'failed', '780', '[]', 40, ?, ?)",
                (NAME, self.second, nodes, f"exit 15: Memory access fault (in {path})"))[0]
      finally:
        y.db.close()
    self.addCleanup(self.drop_job, k)
    pg = self.jobs()
    expect(pg.locator(f"#run-view tr[data-job='{k}']")).to_contain_text("40 nodes", timeout=20000)  # (written behind the server's back: once its answer is anew)
    pg.set_viewport_size({"width": 1024, "height": 900})
    pg.wait_for_timeout(200)
    self.assertFalse(pg.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
    self.assertLessEqual(*pg.evaluate("[document.querySelector('table.jobs').getBoundingClientRect().right, document.querySelector('details.jcollect').getBoundingClientRect().right]"))

  def drop_job(self, k):
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        y.x("DELETE FROM jobs WHERE id=?", (k,))
      finally:
        y.db.close()

  def test_cancel_a_jobs_attempts(self):
    pg = self.jobs()
    expect(pg.locator(f"tr[data-job='{self.job2}']")).to_contain_text("Priority")  # (Slurm's reason of a job waiting)
    pg.locator(f"tr[data-job='{self.job2}'] [data-jcancel]").click()
    expect(pg.locator(f"tr[data-job='{self.job2}']")).to_contain_text("2 cancelled")
    expect(pg.locator(f"tr[data-job='{self.job2}'] td").nth(3)).to_contain_text("cancelled by you")  # (pending, scancel'd: the job cancelled too)
    expect(pg.locator(f"tr[data-job='{self.job2}'] td .badge").first).to_have_text("cancelled")
    expect(pg.locator(f"tr[data-job='{self.job2}'] [data-jcancel]")).to_have_count(0)
    pg.locator(f"tr[data-job='{self.job2}'] [data-jopen]").click()
    hist = self.panel(pg, self.job2)
    hist.get_by_role("tab", name=re.compile(r"^History \d+$")).click()  # (made, cancel asked)
    expect(hist.locator(".atthist tr").first).to_contain_text("made")
    expect(hist).to_contain_text("cancel asked")
    expect(hist).to_contain_text("of 2 attempts")


class PointsOverviewTest(PageTest):
  """The Overview of a study of data points (static/js/points/overview.js): its repeats as a bar and counts, by machine, its
  Runs by their attempts; each count chooses those repeats on Data points; Needs attention's Open and Rerun… there; the
  keyboard on the grid (arrows, Space, Shift, Enter)."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    PointsGridTest.prepare.__func__(cls, sb)
    with sb.patched_env():
      y = sb.yard()
      try:  # (node-hours on two machines and environments: an attempt there is; one of a data point gone, counted nowhere)
        a = y.q("SELECT id, target FROM attempts WHERE study=? ORDER BY id", (NAME,))[0]
        y.x("UPDATE attempts SET node_hours=1.5 WHERE id=?", (a["id"],))
        other = next(f"local%{e}" for e in ENVS if f"local%{e}" != a["target"])
        y.x("INSERT INTO attempts (study, target, pkey, slug, point, rep, warm, state, node_hours, finished) VALUES (?, ?, 'gone', 'step=z', '{}', 1, 0, 'completed', 0.25, 1)", (NAME, other))
        cls.hours_on = sorted([a["target"], other])
      finally:
        y.db.close()

  def overview(self):
    pg = self.open(f"#/runs/{NAME}", wait="#ov .ptov-bar")
    page_modules(pg)
    return pg

  def bar(self, pg):
    return pg.locator(".ptbar")

  def test_what_it_takes_on_disk_here_and_once_asked_on_its_machines(self):
    here, there = self.sb.studies / NAME / "runs" / "local@default" / "p" / "1", self.sb.root / "studies" / NAME
    for d, n in ((here, 3 << 20), (there / "runs" / "local@default" / "p" / "1", 7 << 20), (there / "shared", 2 << 20)):
      d.mkdir(parents=True, exist_ok=True)
      (d / "big").write_bytes(b"x" * n)
    pg = self.overview()
    table, note = pg.locator("#ov table.ptstore"), pg.locator("#ov table.ptstore + .meta")
    row = table.locator("tr", has_text=re.compile("default"))
    expect(row).to_have_text(re.compile(r"default\s*3 MB$"))  # (here only: the machine is not asked by itself)
    expect(table.locator("tr.sum")).to_have_text(re.compile(r"in all here\s*3 MB"))
    expect(note).to_contain_text("Here: 3 MB copied back")
    pg.locator("[data-ovmeasure]").click()
    expect(row).to_have_text(re.compile(r"default\s*3 MB\s*7 MB$"))
    expect(table.locator("tr", has_text="shared data")).to_have_text(re.compile(r"–\s*2 MB$"))
    expect(table.locator("tr.sum")).to_have_text(re.compile(r"in all\s*3 MB\s*9 MB"))
    expect(note).to_contain_text("On the machines: as of")
    expect(pg.locator("[data-ovmeasure]")).to_have_text("Measure the machines again")
    pg.reload()
    expect(row).to_have_text(re.compile(r"default\s*3 MB\s*7 MB$"))  # (kept)
    pg.route("**/storage", lambda r: r.fulfill(status=400, json={"error": "no answer from it"}) if r.request.method == "POST" else r.continue_())
    pg.locator("[data-ovmeasure]").click()  # (it does not answer: said, what was measured stays)
    expect(pg.locator("#ov p.bad")).to_contain_text("no answer from it")
    expect(row).to_have_text(re.compile(r"default\s*3 MB\s*7 MB$"))
    pg.errors.clear()  # (the 400)

  def test_the_repeats_by_machine_and_collects_each_count_chooses(self):
    pg = self.overview()
    ov = pg.locator("#ov")
    for said in ("2 collected", "2 failed", "2 not run", "84 to do"):
      expect(ov.locator(".chips.counts").first).to_contain_text(said)
    expect(ov.locator("table.ptbym")).to_contain_text("local")
    expect(ov).to_contain_text("30 data points × 3 repeats (1 warm-up) · 2 steps: a, b")
    hours = ov.locator("table.ptbyh tr")  # (node-hours of each machine and environment, then in all)
    a, b = self.hours_on
    expect(hours).to_have_text([re.compile(rf"{a}\s*(1\.5|0\.25)"), re.compile(rf"{b}\s*(1\.5|0\.25)"), re.compile(r"in all\s*1\.75")])
    line = ov.locator(".bl").first
    expect(line).to_contain_text("#1")
    expect(line).to_contain_text("2 failed")
    expect(line).to_contain_text("the warm-up failed (exit 1)")
    ov.locator(".chips.counts").first.locator("[data-ovst='failed']").click()
    pg.wait_for_selector("table.pgrid")
    expect(self.bar(pg)).to_contain_text("2 repeats chosen of 2 data points")
    pg.go_back()
    pg.wait_for_selector("#ov .ptov-bar")
    pg.locator("#ov .bl a[data-ovc='%d']:not([data-ovst])" % self.batch).click()
    expect(self.bar(pg)).to_contain_text("6 repeats chosen of 2 data points")

  def test_needs_attention_opens_data_points_and_runs_them(self):
    pg = self.overview()
    item = pg.locator("#ov li[data-ovitem^='batch:']")
    expect(item).to_contain_text(f"Run #{self.batch}")
    item.locator("[data-ovattn='open']").click()
    expect(self.bar(pg)).to_contain_text("4 repeats chosen of 2 data points")  # (those that failed or did not run)
    pg.go_back()
    pg.wait_for_selector("#ov li[data-ovitem^='batch:']")
    pg.locator("#ov li[data-ovitem^='batch:'] [data-ovattn='run']").click()
    dl = pg.locator("dialog")
    expect(dl.get_by_role("heading")).to_contain_text("Run of the 4 chosen")  # (Run…, those chosen)
    expect(dl.locator("[data-pcstate]:checked")).to_have_count(2)  # (failed, not run)
    dl.locator("button[value='no']").click()

  def test_the_keyboard_on_the_grid(self):
    pg = self.open(f"#/runs/{NAME}/points", wait="table.pgrid")
    page_modules(pg)
    sq = lambda slug, rep, env="default": PointsChooseTest.sq(self, pg, slug, rep, env)
    sq("step=a_n=1", 1).focus()
    pg.keyboard.press("ArrowRight")
    expect(sq("step=a_n=1", 2)).to_be_focused()
    pg.keyboard.press("Space")
    expect(self.bar(pg)).to_contain_text("1 repeat chosen")
    expect(sq("step=a_n=1", 2)).to_be_focused()  # (drawn anew, still there)
    pg.keyboard.press("Shift+ArrowDown")
    expect(sq("step=b_n=1", 2)).to_be_focused()
    expect(self.bar(pg)).to_contain_text("2 repeats chosen of 2 data points")
    pg.keyboard.press("ArrowRight")
    pg.keyboard.press("ArrowRight")
    expect(sq("step=b_n=1", 1, "e2")).to_be_focused()  # (past the last repeat: the next machine's)
    pg.keyboard.press("Enter")
    expect(pg.locator("#pt-head")).to_have_text("Data point step=b_n=1")


RES = "dpr"


class PointsResultsTest(PageTest):
  """Results, Post-process and Plot of a study of data points (runs/attsel.py, runs/data.js, plot/data.js): its attempts are
  the rows (Current too the server's: of each repeat the one that counts), each with its Run and a link to its attempt;
  Data's Runs… (collects:N); Post-process names attempts (#ID, its file); Plot: y a value of one step's extract fixes step
  to it, with step fixed only that step's values are offered as y."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    PointsGridTest.prepare.__func__(cls, sb)
    sb.add_study(RES, re.sub(r"targets = .*", 'targets = ["local%default"]', TOML.replace(f'name = "{NAME}"', f'name = "{RES}"')) + """
[[extract]]
name = "t"
regex = "t=([0-9]+)"
step = "a"
[[extract]]
name = "u"
regex = "u=([0-9]+)"
step = "b"
""")
    with sb.patched_env():
      y = sb.yard()
      try:
        s = y.study(RES)
        cls.first = y.x("INSERT INTO batches (study, kind, created, note) VALUES (?, 'collect', 1, 'first')", (RES,))[0]
        cls.second = y.x("INSERT INTO batches (study, kind, created, note) VALUES (?, 'collect', 2, 'second')", (RES,))[0]
        cls.ids = {}
        for slug, rep, b, st in (("step=a_n=1", 1, cls.first, "completed"), ("step=a_n=1", 2, cls.first, "completed"), ("step=a_n=1", 3, cls.second, "failed"),
                                 ("step=a_n=2", 1, cls.second, "completed"), ("step=a_n=2", 2, cls.second, "completed"), ("step=b_n=1", 2, cls.second, "completed")):
          i = cls.ids[(slug, rep)] = sb.add_attempt(y, RES, slug, rep, st, batch=b, exit_code="3:0" if st == "failed" else None)
          a = y.q("SELECT * FROM attempts WHERE id=?", (i,))[0]
          d = y.attempt_local(s, a)
          d.mkdir(parents=True, exist_ok=True)
          (d / "stdout").write_text(f"t={i}0\nu={i}5\n")
        y.write_results(s)
      finally:
        y.db.close()

  def test_results_a_row_per_repeat_its_attempt_and_collect(self):
    pg = self.open(f"#/runs/{RES}/results", wait="#run-view table.runs")
    page_modules(pg)
    rows = pg.locator("#run-view table.runs tr")
    expect(rows).to_have_count(1 + 3)  # (the repeats that count, without the warm-ups; the failed one: not)
    head = rows.first.inner_text()
    for w in ("step", "n", "rep", "of", "t", "u"):
      self.assertIn(w, head.split())
    self.assertNotIn("stdout", head.split())  # (the files kept: in results.csv, not as columns of paths)
    a = self.ids[("step=a_n=1", 2)]
    row = pg.locator("#run-view table.runs tr", has=pg.locator(f'a[href*="att={a}"]'))
    expect(row).to_contain_text(f"#{self.first}")
    expect(row).to_contain_text(f"{a}0")
    row.locator(f'a[href*="att={a}"]').click()
    expect(pg.locator("#pt-head")).to_have_text("Data point step=a_n=1")
    expect(pg.locator(".attview #att-head")).to_have_text(f"Attempt #{a}")

  def test_data_collects(self):
    pg = self.open(f"#/runs/{RES}/results", wait="#run-view table.runs")
    pg.select_option("#data-use", "collects")
    expect(pg).to_have_url(re.compile(rf"data=collects(:|%3A){self.second}$"))
    expect(pg.locator("#data-d-collects")).to_have_attribute("open", "")  # (opened for the choice)
    expect(pg.locator("#data-d-collects")).to_contain_text("“first”")
    pg.locator(f'#data-d-collects [data-dv="collects"][value="{self.first}"]').check()
    expect(pg).to_have_url(re.compile(rf"data=collects(:|%3A){self.first}(,|%2C){self.second}$"))
    rows = pg.locator("#run-view table.runs tr")
    expect(rows.filter(has_text="failed")).to_have_count(1)  # (of every attempt of these Runs: the failed one too)
    expect(rows.filter(has=pg.locator(f'a[href*="att={self.ids[("step=a_n=1", 3)]}"]'))).to_contain_text(f"#{self.second}")

  def test_post_process_and_plot_with_step(self):
    pg = self.open(f"#/runs/{RES}/process", wait="#pp-run")
    expect(pg.locator("#run-view table.runs tr").first).to_contain_text("attempt")
    expect(pg.locator("#pp-run option").first).to_have_text(re.compile(r"^#\d+: "))
    expect(pg.locator('[data-pprow="extract"] [data-r="step"]').nth(0)).to_have_value("a")  # (t: of step a; u: of b)
    expect(pg.locator('[data-pprow="extract"] [data-r="step"]').nth(1)).to_have_value("b")
    pg.locator('[data-rtab="plot"]').click()
    pg.locator("#pl [data-pladd]").select_option("free")
    card = pg.locator("#pl .plotcard").last
    card.locator('[data-pk="x"]').select_option("n")
    card.locator('[data-py="0"]').select_option("u")
    expect(card.locator('[data-pfix="step"]')).to_have_value("b")  # (u: of step b only)
    self.assertNotIn("t", card.locator('[data-py="0"] option').all_inner_texts())
    card.locator('[data-pfix="step"]').select_option("a")
    self.assertIn("t", card.locator('[data-py="0"] option').all_inner_texts())
    card.locator('[data-py="0"]').select_option("t")
    pg.locator("#pl [data-plsave]").click()
    expect(pg.locator("#pl")).to_contain_text("as saved")
    self.assertIn('step = "a"', (self.sb.studies / RES / "study.toml").read_text().split("[[plot]]", 1)[1])


class CleanUpTest(PageTest):
  """Clean up… (static/js/points/clean.js): of the whole study from the head, of the chosen from the bar; the attempts that
  ended and do not count by kind, of repeats that succeeded (none here), still to do if ticked."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    PointsGridTest.prepare.__func__(cls, sb)

  def grid(self):
    pg = self.open(f"#/runs/{NAME}/points", wait="table.pgrid")
    page_modules(pg)
    return pg

  def sq(self, pg, slug, rep, env="default"):
    return PointsChooseTest.sq(self, pg, slug, rep, env)

  def test_clean_up_of_the_chosen_then_of_the_study(self):
    pg = self.grid()
    self.sq(pg, "step=a_n=2", 2).click()  # (not run: its warm-up failed)
    b = pg.locator(".ptbar [data-ptact='clean']")
    expect(b).to_have_text("Clean up 1…")
    expect(pg.locator(".svhead [data-ptact='clean']")).to_have_text("Clean up 1…")
    b.click()
    dl = pg.locator("dialog")
    expect(dl.locator("h4")).to_contain_text("Clean up of the chosen")
    expect(dl.locator("[data-clkind='not run']")).to_be_checked()
    expect(dl.locator("[data-clsum]")).to_have_text("Nothing ticked to clean up")  # (of a repeat still to do: only if ticked)
    expect(dl.locator("[data-clgo]")).to_be_disabled()
    dl.locator("[data-clopen]").check()
    expect(dl.locator("[data-clgo]")).to_have_text("Clean up 1")
    dl.locator("[data-clgo]").click()
    expect(self.sq(pg, "step=a_n=2", 2)).to_have_class(re.compile(r"s-to-do|s-todo"))
    pg.locator(".ptbar [data-ptact='clear']").click()
    pg.locator(".svhead [data-ptact='clean']").click()  # (nothing chosen: of the whole study)
    dl = pg.locator("dialog")
    expect(dl.locator("h4")).to_have_text(re.compile(r"Clean up$"))
    expect(dl.locator(".cltab")).to_contain_text("failed")
    expect(dl.locator(".cltab")).to_contain_text("not run")
    dl.locator("[data-clopen]").check()
    expect(dl.locator("[data-clgo]")).to_have_text("Clean up 3")  # (n=1 r2, n=2 w1 failed, n=2 r3 not run)
    dl.locator("[data-clkind='failed']").uncheck()
    expect(dl.locator("[data-clgo]")).to_have_text("Clean up 1")
    dl.locator("button[value='no']").click()
