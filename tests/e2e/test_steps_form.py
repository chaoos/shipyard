"""Settings of a study of data points (static/js/form/steps.js, studies/stepform.py, runs/ptpreview.py; docs/plan/40-data-points.md
§5): the tabs Steps (setup, a tab per step script: name, time, code, the script, its outputs, versions for other machines;
+ Step, Copy from, Remove) and Job (longest job, tasks, sbatch options, what some machines have instead) instead of Job
script; no run groups, no in one run; what changed, saved into study.toml; a step's field the server refuses marked, its
step's tab shown; Preview of an attempt (its step.sh, its job); the Summary's data points and where each value is used."""

import tomllib

from tests.e2e.base import PageTest, expect, page_modules
from tests.e2e.test_study_form import HASERR, ON, NoRefusals

NAME = "sf"
TOML = f"""\
name = "{NAME}"
title = "Steps study"
code = "demo"
targets = ["local%default", "local%e2"]
repeats = 3
warmup = 1
sbatch = ["--nodes=1"]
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


class StepsFormTest(PageTest):
  viewport = {"width": 1440, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      run = {{ scheduler = "slurm", launch = "srun" }}
      [machines.local.envs.default]
      [machines.local.envs.e2]
      """)

  def setUp(self):
    super().setUp()
    self.sb.add_study(NAME, TOML)  # (each test: the study as it was)

  def settings(self, tab):
    pg = self.open(f"#/runs/{NAME}/points")
    pg.locator('[data-rtab="settings"]').first.click()
    pg.wait_for_selector("#study-form .stabs [data-sftab]")
    t = pg.locator(f'#study-form .stabs [data-sftab="{tab}"]')
    t.click()
    expect(t).to_have_class(ON)
    return pg

  def toml(self):
    return tomllib.loads((self.sb.studies / NAME / "study.toml").read_text())

  def changes(self, pg):
    page_modules(pg)
    return pg.evaluate("shipyard.formChanges(shipyard.readStudyForm()).map(c => c[0])")

  def save(self, pg, until):
    pg.locator('#study-form .row [data-ssave]').first.click()
    page_modules(pg)
    pg.wait_for_function(f"() => {{ const f = shipyard.app.runFormOrig; return !!(f && ({until})); }}")

  def test_steps_and_job_instead_of_the_job_script(self):
    pg = self.settings("steps")
    tabs = pg.locator("#study-form .stabs [data-sftab]")
    self.assertEqual([t.get_attribute("data-sftab") for t in tabs.all()], ["where", "varies", "repeats", "build", "files", "steps", "job", "preview", "outputs", "summary"])
    strip = pg.locator("#study-form .sttabs [data-sttab]")
    expect(strip).to_have_text(["a", "b"])
    a, b = pg.locator('[data-step="0"]'), pg.locator('[data-step="1"]')
    expect(a).to_be_visible()
    expect(b).to_be_hidden()
    strip.nth(1).click()
    expect(b).to_be_visible()
    expect(a).to_be_hidden()
    expect(b.locator('[data-st="script"]')).to_have_value("{launcher} {prefix}/bin/demo --n {n} --b")
    pg.locator('#study-form .stabs [data-sftab="varies"]').click()
    expect(pg.locator('[data-srow="axes"] [data-r="one_run"]')).to_have_count(0)  # (no values in one run)
    self.assertEqual(self.changes(pg), [])  # (the form as loaded: nothing changed)

  def test_edit_add_copy_and_save(self):
    pg = self.settings("steps")
    a = pg.locator('[data-step="0"]')
    st = a.locator('[data-hm]:has([data-st="time"])')  # (hours, minutes and seconds)
    expect(st.locator("[data-hmm]")).to_have_value("5")
    st.locator("[data-hmm]").fill("6")
    st.locator("[data-hms]").fill("60")
    st.locator("[data-hms]").press("Enter")  # (60 seconds: carried into the minutes)
    expect(st.locator("[data-hmm]")).to_have_value("7")
    expect(st.locator("[data-hms]")).to_have_value("0")
    expect(a.locator('[data-st="time"]')).to_have_value("00:07:00")
    a.locator("[data-stwarmown]").check()  # (its warm-ups their own: from the repeats' as it is now)
    wt = a.locator('[data-hm]:has([data-st="warm_time"])')
    expect(wt.locator("[data-hmm]")).to_have_value("7")
    wt.locator("[data-hmm]").fill("20")
    wt.locator("[data-hmm]").press("Enter")
    pg.locator("#study-form .sttabs [data-sttab='1']").click()
    pg.locator('[data-step="1"] [data-hm]:has([data-st="time"]) [data-hmon]').uncheck()  # (b: no limit of its own)
    pg.locator("#study-form .sttabs [data-sttab='0']").click()
    a.locator("[data-stoutadd]").click()
    out = pg.locator('[data-step="0"] [data-stout]')
    out.locator('[data-r="name"]').fill("wd")
    out.locator('[data-r="path"]').fill("wd.log")
    pg.locator("#study-form [data-stadd]").click()
    c = pg.locator('[data-step="2"]')
    expect(c).to_be_visible()
    expect(c.locator('[data-st="name"]')).to_be_focused()
    c.locator('[data-st="name"]').fill("c")
    expect(pg.locator('#study-form .sttabs [data-sttab="2"]')).to_have_text("c")  # (its tab: its name as typed)
    c.locator('[data-st="script"]').fill("{launcher} {prefix}/bin/demo --c {n}")
    pg.select_option("#study-form [data-stcopy]", "1")  # (a copy of b)
    expect(pg.locator('#study-form .sttabs [data-sttab="3"]')).to_have_text("b_2")
    expect(pg.locator('[data-step="3"] [data-st="script"]')).to_have_value("{launcher} {prefix}/bin/demo --n {n} --b")
    pg.locator('[data-step="3"] [data-strm]').click()  # (a copy as it was: no question)
    expect(pg.locator("#study-form [data-step]")).to_have_count(3)
    pg.locator('#study-form .stabs [data-sftab="job"]').click()
    pg.locator('#study-form [data-s="sbatch"]').fill("--nodes=1\n--partition=gpu")
    jt = pg.locator('#study-form [data-hm]:has([data-s="job_time"])')  # (hours, minutes and seconds)
    jt.locator("[data-hmh]").fill("1")
    jt.locator("[data-hmm]").fill("120")
    jt.locator("[data-hmm]").press("Enter")  # (120 minutes: carried into the hours)
    expect(jt.locator("[data-hmh]")).to_have_value("3")
    expect(jt.locator("[data-hmm]")).to_have_value("0")
    jt.locator("[data-hmh]").fill("2")
    jt.locator("[data-hmh]").press("Tab")
    expect(pg.locator('#study-form [data-s="job_time"]')).to_have_value("02:00:00")
    pg.locator("#study-form [data-mrowadd]").click()
    row = pg.locator("#study-form [data-mrow]")
    row.locator('[data-r="mm"][value="local%e2"]').check()
    expect(row.locator("[data-hmh]")).to_have_attribute("placeholder", "2")  # (empty: the study's)
    row.locator("[data-hmm]").fill("59")
    row.locator("[data-hmm]").press("ArrowUp")  # (past 59: an hour)
    expect(row.locator("[data-hmh]")).to_have_value("1")
    expect(row.locator("[data-hmm]")).to_have_value("0")
    expect(row.locator("[data-hms]")).to_have_value("0")
    expect(pg.locator('#study-form [data-s="core_dumps"]')).to_have_value("off")  # (the default)
    expect(row.locator('[data-r="core_dumps"] option:checked')).to_have_text("the study's (off)")
    row.locator('[data-r="core_dumps"]').select_option("all")
    self.assertEqual(sorted(self.changes(pg)), ["job_time", "machine_rows", "sbatch", "steps"])
    expect(pg.locator('#study-form .stabs [data-sftab="steps"] .chg')).to_be_visible()
    expect(pg.locator('#study-form .stabs [data-sftab="job"] .chg')).to_be_visible()
    self.save(pg, "(f.steps || []).length === 3")
    d = self.toml()
    self.assertEqual([s["name"] for s in d["step"]], ["a", "b", "c"])
    self.assertEqual((d["step"][0]["time"], d["step"][0]["output"]), ("00:07:00", [{"name": "wd", "path": "wd.log"}]))
    self.assertEqual((d["step"][0]["warm_time"], d["step"][1]["time"]), ("00:20:00", "00:00:00"))
    self.assertNotIn("warm_time", d["step"][1])  # (as its repeats)
    self.assertEqual(d["step"][2]["script"], "{launcher} {prefix}/bin/demo --c {n}")
    self.assertEqual((d["sbatch"], d["job_time"]), (["--nodes=1", "--partition=gpu"], "02:00:00"))
    self.assertEqual(d["machine"], [{"machines": ["local%e2"], "job_time": "01:00:00", "core_dumps": "all"}])
    self.assertNotIn("core_dumps", d)  # (off: the default)
    self.assertNotIn("script", d)  # (no job script)
    self.assertEqual(self.changes(pg), [])

  def test_a_step_field_refused_is_marked_its_step_shown(self):
    pg = self.settings("steps")
    pg.errors = NoRefusals(pg.errors)  # (the preview of a form that is wrong: refused)
    pg.locator("#study-form .sttabs [data-sttab='1']").click()
    t = pg.locator('[data-step="1"] [data-st="name"]')
    t.fill("b c")  # (not its time: no time typed is wrong now, 0 h 0 min 0 s being 00:00:00)
    expect(t).to_have_attribute("aria-invalid", "true", timeout=3000)
    expect(pg.locator('#study-form .stabs [data-sftab="steps"]')).to_have_class(HASERR)
    pg.locator("#study-form .sttabs [data-sttab='0']").click()
    expect(t).to_be_hidden()
    pg.locator('#study-form .stabs [data-sftab="summary"]').click()
    err = pg.locator("#sf-summary .banner.err")
    expect(err).to_contain_text("step b c: a name")
    err.locator("a.errgo").first.click()  # (to the field: its step's tab shown)
    expect(t).to_be_visible()
    expect(t).to_be_focused()

  def test_a_step_only_if(self):
    pg = self.settings("steps")
    pg.errors = NoRefusals(pg.errors)  # (the preview of a form that is wrong: refused)
    w = pg.locator('[data-step="1"] [data-st="when"]')
    pg.locator("#study-form .sttabs [data-sttab='1']").click()
    w.fill("k > 1")  # (no such value: refused at its field)
    expect(w).to_have_attribute("aria-invalid", "true", timeout=3000)
    w.fill("n % 2 == 1")
    expect(w).not_to_have_attribute("aria-invalid", "true", timeout=3000)
    pg.locator('#study-form .stabs [data-sftab="summary"]').click()
    s = pg.locator("#sf-summary")
    expect(s).to_contain_text("at most 6 data points")
    expect(s).to_contain_text("only if n % 2 == 1")
    self.save(pg, "((f.steps || [])[1] || {}).when === 'n % 2 == 1'")
    self.assertEqual(self.toml()["step"][1]["when"], "n % 2 == 1")
    pg = self.open(f"#/runs/{NAME}")
    expect(pg.locator("#v-run")).to_contain_text("10 data points × 3 repeats")  # (of each target: a 3, b n = 1 and 3; was 12)

  def test_preview_of_an_attempt(self):
    pg = self.settings("preview")
    pick = pg.locator("#sf-pick")
    expect(pick).to_contain_text("local%default · step=a_n=1")
    expect(pg.locator("#study-form [data-stest]")).to_have_count(0)  # (no Slurm test of a job array)
    tabs = pg.locator('#sf-preview [data-sptab]')
    expect(tabs).to_have_text(["step.sh", "its job", "shipyard.env.sh"])
    sh = pg.locator("#sf-preview pre.jobscript")  # (step.sh as it comes about: its placeholders as written, each where it is from)
    expect(sh).to_contain_text("{launcher}")
    expect(sh).to_contain_text("# 2. its step.sh")
    launcher = pg.locator('#sf-preview tr[data-xphrow="launcher"]')
    expect(launcher).to_contain_text("--job-name=syN --time=00:05:00")
    expect(pg.locator("#sf-preview .xtab")).to_contain_text(["step a"])  # (the layer of the step script)
    pg.locator("#sf-preview [data-jfill]").check()
    expect(sh).to_contain_text("--job-name=syN --time=00:05:00")
    expect(sh).to_contain_text("bin/demo --n 1")
    ph = sh.locator('[data-xph="n"]').first  # (a value inline, as the text around it: a long one wraps as it does, not as a box)
    self.assertEqual(ph.evaluate("e => getComputedStyle(e).display"), "inline")
    pre = pg.locator("#sf-preview pre.log")
    tabs.nth(1).click()
    expect(pre).to_contain_text("#SBATCH --nodes=1")
    expect(pre).to_contain_text("sy_step N")
    pick.select_option("local%25e2 step%3Db_n%3D3 1")
    tabs.first.click()
    expect(sh).to_contain_text("bin/demo --n 3 --b")

  def test_summary_counts_data_points_and_uses(self):
    pg = self.settings("summary")
    s = pg.locator("#sf-summary")
    expect(s).to_contain_text("6 data points × 2 targets × 3 repeats = 36 repeats (12 warm-up)")
    expect(s).to_contain_text("It gives data points")
    expect(s).to_contain_text("step a, line 1")
    expect(s.locator(".banner.err")).to_have_count(0)
    expect(s).not_to_contain_text("job script")
