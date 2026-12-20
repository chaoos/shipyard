"""Editing a study in the page: the settings form's tabs, saving it (study.toml on disk), the TOML tab, the marks of a
field with a problem, a new study, and the job scripts of some machines ([[job]] cards)."""

import re
import tomllib
import unittest

from tests.e2e.base import PageTest, expect, page_modules
from tests.support import DEMO_JOB

ON = re.compile(r"\bon\b")
HASERR = re.compile(r"\bhaserr\b")
FERR = re.compile(r"\bferr\b")
PRIMARY = re.compile(r"\bprimary\b")

TWO_TARGETS = """\
  name = "{name}"
  code = "demo"
  targets = ["local%default", "local%other"]
  script = "job.sh"

  [axes]
  n = [1, 2]
  """

OTHER_JOB_TOML = """
  [[job]]
  machines = ["local%other"]
  script = "job.other.sh"
  """

OTHER_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
# for local%other
{env}
{launcher} {prefix}/bin/demo --n {n}
"""


class NoRefusals(list):
  """A page's errors without the console's HTTP 400 lines (a refusal the test asks for)."""
  def __init__(self, items=()):
    super().__init__(x for x in items if not self.refusal(x))

  @staticmethod
  def refusal(x):
    return "status of 400" in x

  def append(self, x):
    if not self.refusal(x):
      super().append(x)


class StudyFormTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    # a second environment of the machine: two targets (local%default, local%other)
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      jobs = 2
      run = {{ scheduler = "slurm", launch = "srun" }}
      [machines.local.envs.default]
      [machines.local.envs.other]
      [machines.local.envs.big]
      run = {{ sbatch = ["--ntasks-per-node=4", "-c 8"], vars = {{ size = "{{q}}x1", idle = "{{r}}" }} }}
      """)
    sb.add_study("options", """\
      name = "options"
      code = "demo"
      targets = ["local%big"]
      script = "job.sh"
      tasks = 8

      [axes]
      cpus_per_task = [1]
      """, OTHER_JOB.replace("--nodes=1", "--ntasks-per-node={min(ntasks, sbatch:ntasks_per_node)}").replace("{n}", "{cpus_per_task} {sbatch:cpus_per_task * 2}"))
    sb.add_study("joboption", """\
      name = "joboption"
      code = "demo"
      targets = ["local%other", "local%big"]
      script = "job.sh"

      [axes]
      n = [1]
      """ + OTHER_JOB_TOML.replace("local%other", "local%big"))
    (sb.studies / "joboption/job.other.sh").write_text(OTHER_JOB.replace("{n}", "{sbatch:cpus_per_task}"))
    for name in ("edit", "revert", "ranges", "bad", "tasks", "leave", "back", "gone", "focus1", "focus2", "focus3", "focus4", "sumch", "head", "undo", "stale", "live", "mdtabs"):
      sb.add_study(name)
    for name in ("ckfiles", "ckfast", "ckleave", "mark1", "mark2", "mark3", "mark4", "mark5", "count1", "count2"):
      sb.add_study(name)
    sb.add_study("count3", """\
      name = "count3"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [axes]
      n = [1, 2, 5]
      L = [12]

      [computed]
      loc = "L / n"
      """, DEMO_JOB.replace("--n {n}", "--n {n} --loc {loc}"))
    sb.add_study("phbad")
    sb.add_study("progc", script=DEMO_JOB.replace("{env}", "{env}\n# e.g. {launcher} {prefix}/bin/PROGRAM"))
    sb.add_study("scal", """\
      name = "scal"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [scaling]
      kind = "strong"
      over = "nodes"
      counts = [1, 2]
      size = [8]

      [axes]
      n = [1, 2]
      """)
    sb.add_study("scalsize", """\
      name = "scalsize"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [scaling]
      kind = "strong"
      over = "nodes"
      counts = [1, 2]
      size = [8]

      [axes]
      n = [1, 2]
      """, DEMO_JOB.replace("--n {n}", "--n {n} --s {size} --g {global_size} --l {local_size}"))
    sb.add_study("ptderived", """\
      name = "ptderived"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [scaling]
      kind = "strong"
      over = "nodes"
      counts = [1, 2]
      size = [8]

      [axes]
      n = [1]

      [computed]
      half = "local_size / 2"
      late = "repeat * 2"
      """, DEMO_JOB.replace("--n {n}", "--n {n} --h {half}"))
    sb.add_study("ptpages", f"""\
      name = "ptpages"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [scaling]
      kind = "strong"
      over = "nodes"
      counts = ["1x1", "2x1", "3x1"]
      size = ["12x12", "16x16"]

      [axes]
      n = {list(range(1, 11))}
      """, DEMO_JOB.replace("--n {n}", "--n {n} --l {local_size}"))
    for name in ("toml", "tomlbad", "tomlck", "tomlln", "carry1", "carry2", "carry3", "keys1", "keys2", "keys3"):
      sb.add_study(name, f"""\
        # a comment the TOML tab keeps
        name = "{name}"
        code = "demo"
        targets = ["local%default"]
        script = "job.sh"

        [axes]
        n = [1, 2]
        """)
    sb.add_study("rmaxis", """\
      name = "rmaxis"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [axes]
      n = [1, 2]
      k = [7, 8]
      """)
    for name in ("two", "addrm"):
      sb.add_study(name, TWO_TARGETS.format(name=name))
    for name in ("twojobs", "rmjobs"):  # (a job script of its own for local%other)
      sb.add_study(name, TWO_TARGETS.format(name=name) + OTHER_JOB_TOML)
      (sb.studies / name / "job.other.sh").write_text(OTHER_JOB)
    for name, bad in (("jobline", "--nodes={max(1, nosuch)}"), ("jobtasks", "--nodes=1")):  # (a problem of its own)
      sb.add_study(name, TWO_TARGETS.format(name=name) + OTHER_JOB_TOML + ('  tasks = "{n} / 4"\n' if name == "jobtasks" else ""))
      (sb.studies / name / "job.other.sh").write_text(OTHER_JOB.replace("--nodes=1", bad))
    sb.add_study("jobunused", TWO_TARGETS.format(name="jobunused").replace("n = [1, 2]", "n = [1, 2]\n  P = [1, 2]") + OTHER_JOB_TOML,
                 DEMO_JOB.replace("{n}", "{n} -P {P}"))  # (P in the first job script only)
    (sb.studies / "jobunused" / "job.other.sh").write_text(OTHER_JOB)
    for name in ("jobedit", "jobempty", "jobsave"):
      sb.add_study(name, TWO_TARGETS.format(name=name) + OTHER_JOB_TOML)
      (sb.studies / name / "job.other.sh").write_text(OTHER_JOB)
    sb.add_study("profold", 'name = "profold"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\nrepeats = 2\n\n[axes]\nn = [1, 2]\n\n'
                 '[profile]\ntool = "nsys"\nruns = "first"\n', DEMO_JOB.replace("{launcher}", "{launcher} {profile}"))  # (runs: of before)
    sb.add_study("onetasks", TWO_TARGETS.format(name="onetasks").replace(', "local%other"', "").replace("  [axes]", '  tasks = "{n} / 4"\n\n  [axes]'))
    sb.add_study("inexpr", TWO_TARGETS.format(name="inexpr").replace(', "local%other"', "") + """
      [[files]]
      name = "input.txt"
      source = "input.txt"
      fill = true
      """)
    (sb.studies / "inexpr/input.txt").write_text("a = {n}\nb = ${nosuch} {{nosuch}} {min(n, nosuch)}\n")

    sb.add_study("sumcalc", """\
      name = "sumcalc"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [axes]
      n = [1, 2]
      k = [3]

      [computed]
      w = "n + 1"
      """, DEMO_JOB.replace("--n {n}", "--n {n * k}"))
    sb.add_study("older", """\
      name = "older"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [axes]
      n = [1, 2]

      [[use]]
      value = "n"
      as = "flag"
      text = "--n {}"
      """, DEMO_JOB.replace("--n {n}", "{args}"))
    sb.add_study("sumconf", """\
      name = "sumconf"
      code = "demo"
      targets = ["local%big"]
      script = "job.sh"

      [axes]
      q = [1]
      r = [1]
      """, DEMO_JOB.replace("{n}", "{size}"))
    sb.add_study("sumuse", """\
      name = "sumuse"
      code = "demo"
      targets = ["local%default", "local%other"]
      script = "job.sh"
      tasks = "{tt} * 2"

      [axes]
      gp = [1, 2]
      tt = [4]
      c = [1]
      d = [1]
      g = ["2x3"]
      o = [1]
      p = [2]
      z = [1]

      [computed]
      v = "c * 2"
      w = "d + 1"
      plotted = "c + 1"

      [[files]]
      name = "input.txt"
      source = "input.txt"

      [[plot]]
      name = "p1"
      x = "plotted"
      y = ["elapsed_s"]
      """ + OTHER_JOB_TOML + '  tasks = "p * 2"\n',
      DEMO_JOB.replace("--nodes=1", "--ntasks-per-node={min(gp, 8)}").replace("{n}", "{v} {g[0]} {prod(g)} ${z}"))
    (sb.studies / "sumuse/job.other.sh").write_text(OTHER_JOB.replace("{n}", "{o * 2} input.txt"))
    (sb.studies / "sumuse/input.txt").write_text("a = 1\n")
    sb.add_study("sumvia", """\
      name = "sumvia"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [axes]
      A = [1, 2]
      B = [3]
      D = [1, 2]
      F = [4]

      [computed]
      C = "A + B"
      E = "D * 2"
      G = "F * 2"
      H = "G + 1"
      """, DEMO_JOB.replace("{n}", "{C} {H}"))

  # helpers
  def settings(self, study, tab=None):
    """A page at the study's Settings (the form), on tab (its data-sftab)."""
    pg = self.open(f"#/runs/{study}/runs")
    pg.locator('[data-rtab="settings"]').first.click()
    pg.wait_for_selector("#study-form .stabs [data-sftab]")
    if tab:
      self.tab(pg, tab)
    return pg

  def tab(self, pg, tab):
    t = pg.locator(f'#study-form .stabs [data-sftab="{tab}"]')
    t.click()
    expect(t).to_have_class(ON)
    expect(pg.locator(f'[data-sfpanel="{tab}"]')).to_be_visible()

  def toml(self, study):
    return tomllib.loads((self.sb.studies / study / "study.toml").read_text())

  def changes(self, pg):
    page_modules(pg)
    return pg.evaluate("shipyard.formChanges(shipyard.readStudyForm()).map(c => c[0])")

  def axis_values(self, pg):
    return pg.locator('[data-srow="axes"] [data-r="values"]').first

  def save(self, pg):
    pg.locator('#study-form .row [data-ssave]').first.click()

  def wait_saved(self, pg, predicate_js):
    """Until the form is loaded anew from the saved study (predicate_js on runFormOrig, the form as saved)."""
    page_modules(pg)
    pg.wait_for_function(f"() => {{ const f = shipyard.app.runFormOrig; return !!(f && ({predicate_js})); }}")

  def banner_err(self, pg):
    return pg.locator("#study-form > .banner.err")

  def refusals_expected(self, pg):
    """The server's refusals (HTTP 400: a save refused, the preview of a form that is wrong) are what the test
    asks for: not errors of the page (from now on; the other errors still count)."""
    pg.errors = NoRefusals(pg.errors)

  def fill_axis(self, pg, row, name, values):
    """Name and values of an axis row; the name's change (on leaving it) draws the form anew: done before the values."""
    n = row.locator('[data-r="name"]')
    n.fill(name)
    n.blur()
    expect(row.locator('[data-r="name"]')).to_have_value(name)
    row.locator('[data-r="values"]').fill(values)

  # the tabs
  def test_tabs_show_their_panel_only(self):
    """A tab shows its panel alone; the arrows at the bottom go to the tab before and after."""
    pg = self.settings("demo")
    tabs = pg.evaluate("[...document.querySelectorAll('#study-form .stabs [data-sftab]')].map(e => e.dataset.sftab)")
    self.assertEqual(tabs[0], "where")
    self.assertIn("varies", tabs)
    self.assertIn("script", tabs)
    self.assertEqual(tabs[-1], "summary")
    for t in ("varies", "script", "where"):
      self.tab(pg, t)
      shown = pg.evaluate("[...document.querySelectorAll('[data-sfpanel]')].filter(p => !p.hidden).map(p => p.dataset.sfpanel)")
      self.assertEqual(shown, [t])
      self.assertEqual(pg.locator(".stabs [data-sftab].on").count(), 1)
    # (where → the next one; then back)
    nxt = tabs[1]
    pg.locator(f'[data-sfpanel="where"] button[data-sftab="{nxt}"]').click()
    expect(pg.locator(f'.stabs [data-sftab="{nxt}"]')).to_have_class(ON)
    expect(pg.locator(f'[data-sfpanel="{nxt}"]')).to_be_visible()
    expect(pg.locator('[data-sfpanel="where"]')).to_be_hidden()
    pg.locator(f'[data-sfpanel="{nxt}"] button[data-sftab="where"]').click()
    expect(pg.locator('.stabs [data-sftab="where"]')).to_have_class(ON)
    self.assertEqual(self.changes(pg), [])

  def test_form_shows_the_study(self):
    """The form has the study as in its files: the axis, its values, the machine ticked, the job script."""
    pg = self.settings("demo", "varies")
    expect(pg.locator('[data-srow="axes"] [data-r="name"]')).to_have_value("n")
    self.assertEqual(re.split(r"[,\s]+", self.axis_values(pg).input_value().strip()), ["1", "2"])
    self.tab(pg, "where")
    expect(pg.locator('[data-sl="targets"][value="local%default"]')).to_be_checked()
    self.tab(pg, "script")
    script = pg.locator('[data-sfpanel="script"] textarea[data-s="script"]').input_value()
    self.assertEqual(script, (self.sb.studies / "demo" / "job.sh").read_text())

  def test_description_text_and_preview(self):
    """The description: tabs text and preview over it. The preview in the field's place, as high; back on text, the
    text and its caret are there; the tab is no change (nor a redraw's: it stays); Save under preview saves what is
    typed; the arrows go from tab to tab."""
    pg = self.settings("mdtabs")
    page_modules(pg)
    box = pg.locator("#study-form .mdf").first
    desc, prev = box.locator('textarea[data-s="description"]'), box.locator(".mdprev")
    text, pv = box.locator('[data-mdtab="text"]'), box.locator('[data-mdtab="preview"]')
    expect(text).to_have_attribute("aria-selected", "true")
    expect(prev).to_be_hidden()
    expect(box.locator('[role="tablist"]')).to_have_attribute("aria-label", "description: Markdown")
    pv.click()  # (empty: said so; no change)
    expect(prev).to_have_text("nothing yet")
    text.click()
    self.assertEqual(self.changes(pg), [])
    expect(pg.locator("#study-form [data-ssave]").first).not_to_have_class(PRIMARY)
    desc.fill("**Fast** solver\n\n- one\n- two")
    desc.evaluate("e => e.setSelectionRange(4, 6)")
    h = desc.bounding_box()["height"]
    pv.click()
    expect(pv).to_have_attribute("aria-selected", "true")
    expect(desc).to_be_hidden()
    expect(prev.locator("b")).to_have_text("Fast")
    expect(prev.locator("li")).to_have_count(2)
    self.assertGreaterEqual(prev.bounding_box()["height"], h - 1)
    self.assertEqual(self.changes(pg), ["description"])
    pg.evaluate("() => { shipyard.app.runForm = shipyard.readStudyForm(); shipyard.renderRunInnerKeep(); }")  # (drawn anew: as it was)
    expect(pv).to_have_attribute("aria-selected", "true")
    expect(prev.locator("b")).to_have_text("Fast")
    text.click()
    expect(desc).to_be_visible()
    expect(desc).to_be_focused()
    expect(desc).to_have_value("**Fast** solver\n\n- one\n- two")
    self.assertEqual(desc.evaluate("e => [e.selectionStart, e.selectionEnd]"), [4, 6])
    # (by keys: the arrows, the focus on the tab)
    text.focus()
    pg.keyboard.press("ArrowRight")
    expect(pv).to_be_focused()
    expect(prev).to_be_visible()
    pg.keyboard.press("ArrowLeft")
    expect(text).to_be_focused()
    expect(desc).to_be_visible()
    pg.keyboard.press("End")
    expect(prev).to_be_visible()
    self.save(pg)
    self.sb.wait_for(lambda: self.toml("mdtabs").get("description", "").rstrip() == "**Fast** solver\n\n- one\n- two", 20, msg="the description saved")

  # changed by another page or on disk since the form was loaded
  def test_save_of_what_changed_meanwhile_asks(self):
    """A value changed, then study.toml on disk: Save refused (409), a banner says so, the file keeps the outside edit;
    Save mine anyway writes the form's."""
    f = self.sb.studies / "stale" / "study.toml"
    pg = self.settings("stale", "varies")
    self.axis_values(pg).fill("1, 2, 4")
    f.write_text('description = "from disk"\n' + f.read_text())
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/study/stale/form")) as resp:
      self.save(pg)
    self.assertEqual(resp.value.status, 409)
    banner = pg.locator("#sf-conflict .banner[role=alert]")
    expect(banner).to_contain_text("Changed since you opened it")
    self.assertEqual((self.toml("stale")["axes"]["n"], self.toml("stale")["description"]), ([1, 2], "from disk"))
    self.assertEqual(self.changes(pg), ["axes"])  # (yours kept)
    banner.locator('[data-conflict="force"]').click()
    self.sb.wait_for(lambda: self.toml("stale")["axes"]["n"] == [1, 2, 4], 20, msg="study.toml with n = [1, 2, 4]")
    self.wait_saved(pg, "f.axes && f.axes[0] && f.axes[0].values.includes('4')")
    expect(pg.locator("#sf-conflict .banner")).to_have_count(0)
    pg.errors[:] = [e for e in pg.errors if "status of 409" not in e]  # (the refusal asked for)

  def test_clean_form_loaded_again_no_false_conflict(self):
    """Post-process saved (another page): the form, nothing changed in it, loaded again with the study's base, so its
    Save is not refused; the job script changed on disk: the form shows it."""
    pg = self.settings("live", "varies")
    page_modules(pg)
    base = pg.evaluate("shipyard.app.runFormInfo.base")
    r = self.sb.post("/api/study/live/post", {"post": {"extract": [{"name": "t", "regex": "t=(\\S+)"}], "derive": []}})
    self.assertNotEqual(r["base"], base)
    pg.wait_for_function("b => shipyard.app.runFormInfo.base === b", arg=r["base"], timeout=15000)
    self.axis_values(pg).fill("1, 2, 4")
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/study/live/form")) as resp:
      self.save(pg)
    self.assertEqual(resp.value.status, 200)
    self.wait_saved(pg, "f.axes && f.axes[0] && f.axes[0].values.includes('4')")
    self.assertEqual(self.toml("live")["extract"][0]["name"], "t")  # (Post-process's kept)
    job = self.sb.studies / "live" / "job.sh"
    job.write_text(job.read_text() + "echo from disk\n")
    self.tab(pg, "script")
    expect(pg.locator('[data-sfpanel="script"] textarea[data-s="script"]')).to_have_value(re.compile("echo from disk"), timeout=15000)

  # changing and saving
  def test_change_axis_values_and_save(self):
    """A value changed: its tab marked changed, formChanges names it; Save writes study.toml, after which nothing is
    changed; a page loaded anew shows it."""
    pg = self.settings("edit", "varies")
    dot = pg.locator('.stabs [data-sftab="varies"] .chg')
    expect(dot).to_be_hidden()
    self.axis_values(pg).fill("1, 2, 4")
    expect(dot).to_be_visible()
    self.assertEqual(pg.locator("#study-form .stabs .dot").count(), 0)  # (the mark is no connection's disc)
    expect(pg.locator('.stabs [data-sftab="where"] .chg')).to_be_hidden()
    self.assertEqual(self.changes(pg), ["axes"])
    self.assertEqual(self.toml("edit")["axes"]["n"], [1, 2])  # (not saved yet)
    self.save(pg)
    self.sb.wait_for(lambda: self.toml("edit")["axes"]["n"] == [1, 2, 4], 20, msg="study.toml with n = [1, 2, 4]")
    self.wait_saved(pg, "f.axes && f.axes[0] && f.axes[0].values.includes('4')")
    self.assertEqual(self.changes(pg), [])
    expect(pg.locator('.stabs [data-sftab="varies"] .chg')).to_be_hidden()
    expect(pg.locator("#study-form [data-srevert]")).to_have_count(0)
    self.assertEqual(self.sb.get("/api/study/edit/form")["form"]["axes"][0]["name"], "n")
    pg2 = self.settings("edit", "varies")
    self.assertEqual(re.split(r"[,\s]+", self.axis_values(pg2).input_value().strip()), ["1", "2", "4"])
    self.assertEqual(self.changes(pg2), [])

  def test_save_clicked_from_the_field_typed_in(self):
    """Its change draws the form anew: after the click, which Save (a box ticked, a button) does not lose; a value
    renamed so: what uses it follows, in the one save."""
    self.sb.add_study("fromfield")
    pg = self.open("#/runs/fromfield/settings/varies", wait="#study-form")
    pg.locator('[data-srow="axes"] [data-r="name"]').first.fill("size")
    sv = pg.locator("#study-form > .shead [data-ssave]").bounding_box()
    pg.mouse.move(sv["x"] + 8, sv["y"] + 8)
    pg.mouse.down()
    pg.wait_for_timeout(120)  # (a hand's click: not at once)
    pg.mouse.up()
    expect(pg.locator("#toasts")).to_contain_text("Saved")
    d = self.sb.studies / "fromfield"
    self.assertEqual(tomllib.loads((d / "study.toml").read_text())["axes"], {"size": [1, 2]})
    self.assertIn("--n {size}", (d / "job.sh").read_text())
    expect(pg.locator("#study-form > .shead [data-ssave]")).to_be_enabled()
    expect(pg.locator("#study-form > .shead")).not_to_contain_text("not saved")
    row = pg.locator('[data-srow="axes"]').first
    row.locator('[data-r="name"]').fill("len")
    row.locator('[data-r="one_run"]').click()
    expect(row.locator('[data-r="one_run"]')).to_be_checked()
    expect(row.locator('[data-r="name"]')).to_have_value("len")

  def test_buttons_clicked_from_the_field_typed_in(self):
    """The first click counts, however long the mouse is held: what the server answers meanwhile, the checks and the
    form's drawing wait for it; the button stays where it was pressed."""
    def press(b, ms):
      pg.wait_for_timeout(100)  # (what the press before held back: drawn)
      at = b.bounding_box()
      pg.mouse.move(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2)
      pg.mouse.down()
      pg.wait_for_timeout(ms)
      self.assertEqual(b.bounding_box(), at)
      pg.mouse.up()
    self.sb.add_study("fromfield2")
    for tab, kind, field in (("varies", "axes", "name"), ("outputs", "outputs", "name"), ("outputs", "outputs", "path")):
      for ms in (0, 900):  # (longer than the form waits after a change: 600, 700 ms)
        with self.subTest(kind=kind, field=field, ms=ms):
          pg = self.open(f"#/runs/fromfield2/settings/{tab}", wait="#study-form")
          self.refusals_expected(pg)
          rows = pg.locator(f'[data-srow="{kind}"]')
          n = rows.count()
          for k in (1, 2):  # (+: the row typed in stays, another comes)
            if k == 2:
              rows.last.locator(f'[data-r="{field}"]').fill("typed")
            press(pg.locator(f'#study-form [data-sadd="{kind}"]').first, ms)
            expect(rows).to_have_count(n + k)
          expect(rows.nth(n).locator(f'[data-r="{field}"]')).to_have_value("typed")
          rows.last.locator(f'[data-r="{field}"]').fill("gone")
          press(rows.last.locator("[data-srm]"), ms)
          expect(rows).to_have_count(n + 1)
          expect(rows.last.locator(f'[data-r="{field}"]')).to_have_value("typed")
          pg.close()
          self.pages.remove(pg)

  def test_values_have_room(self):
    """What varies at the widths of a laptop: the field of the values is wide enough to type in, Remove within the form."""
    pg = self.settings("edit", "varies")
    for w in (720, 820, 1150, 1300, 1440, 1600):
      pg.set_viewport_size({"width": w, "height": 900})
      field, row = self.axis_values(pg).bounding_box(), pg.locator('#study-form .vrow[data-srow="axes"]').first
      table, rm = pg.locator("#study-form .vtab").first.bounding_box(), row.locator("[data-srm]").bounding_box()
      self.assertGreater(field["width"], 120, w)
      self.assertLessEqual(rm["x"] + rm["width"], table["x"] + table["width"] + 1, w)

  def test_revert_restores_the_saved_values(self):
    """A value added, then Revert: the form as saved again, nothing changed, the file untouched."""
    pg = self.settings("revert", "varies")
    before = (self.sb.studies / "revert" / "study.toml").read_text()
    rows = pg.locator('[data-srow="axes"]')
    expect(rows).to_have_count(1)
    pg.locator('[data-sadd="axes"]').click()
    expect(rows).to_have_count(2)
    self.fill_axis(pg, rows.last, "k", "7, 8")
    self.assertEqual(self.changes(pg), ["axes"])
    pg.locator("#study-form [data-srevert]").click()
    expect(rows).to_have_count(1)
    expect(pg.locator("#study-form [data-srevert]")).to_have_count(0)
    self.tab(pg, "varies")
    self.assertEqual(re.split(r"[,\s]+", self.axis_values(pg).input_value().strip()), ["1", "2"])
    self.assertEqual(self.changes(pg), [])
    self.assertEqual((self.sb.studies / "revert" / "study.toml").read_text(), before)

  def test_head_follows_the_changes(self):
    """A value changed: '• not saved' (after the Form/TOML switch, one of it), Revert, and a green Save in the head;
    typed back as saved: no mark, no Revert, Save not green (it still writes the study again). The Summary's Save, its
    title too, follows."""
    pg = self.settings("head", "repeats")
    dirty, revert = pg.locator("#study-form [data-sfdirty]"), pg.locator("#study-form [data-srevert]")
    save = pg.locator("#study-form [data-sfacts] [data-ssave]")
    save2 = pg.locator('#study-form [data-sfpanel="summary"] [data-ssave]')
    expect(dirty).to_have_text("")
    expect(save).not_to_have_class(PRIMARY)
    expect(save2).to_have_attribute("title", re.compile("^Nothing changed"))
    reps = pg.locator('[data-sfpanel="repeats"] [data-s="repeats"]')
    was = reps.input_value()
    reps.fill("5")
    expect(dirty).to_have_text("• not saved")
    expect(revert).to_be_visible()
    expect(revert).to_have_attribute("title", "Back to the study as saved (1 change)")
    expect(save).to_have_class(PRIMARY)
    expect(save2).to_have_class(PRIMARY)
    self.assertIsNone(save2.get_attribute("title"))  # (not 'Nothing changed')
    self.assertEqual(dirty.count(), 1)
    self.assertTrue(pg.evaluate("""() => !!(document.querySelector('#study-form [data-stoml="form"]')
      .compareDocumentPosition(document.querySelector('#study-form [data-sfdirty]')) & Node.DOCUMENT_POSITION_FOLLOWING)"""))
    reps.fill(was)
    expect(dirty).to_have_text("")
    expect(revert).to_have_count(0)
    expect(save).not_to_have_class(PRIMARY)
    expect(save2).not_to_have_class(PRIMARY)
    expect(save2).to_have_attribute("title", re.compile("^Nothing changed"))
    self.assertEqual(pg.locator("#study-form .row > .meta", has_text="changed").count(), 0)

  def test_revert_offers_undo(self):
    """Revert asks nothing: its toast's Undo brings the changes back (not saved); the file stays as it was."""
    pg = self.settings("undo", "varies")
    before = (self.sb.studies / "undo" / "study.toml").read_text()
    rows = pg.locator('[data-srow="axes"]')
    pg.locator('[data-sadd="axes"]').click()
    expect(rows).to_have_count(2)
    self.fill_axis(pg, rows.last, "k", "7, 8")
    pg.locator("#study-form [data-srevert]").click()
    expect(rows).to_have_count(1)
    undo = pg.locator("#toasts .toast .tact")
    expect(undo).to_have_text("Undo")
    expect(pg.locator("#toasts .toast .tmsg")).to_have_text("Reverted 1 change")
    undo.click()
    expect(rows).to_have_count(2)
    expect(rows.last.locator('[data-r="name"]')).to_have_value("k")
    self.assertEqual(self.changes(pg), ["axes"])
    expect(pg.locator("#study-form [data-srevert]")).to_be_visible()
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("• not saved")
    self.assertEqual((self.sb.studies / "undo" / "study.toml").read_text(), before)

  def test_range_values_note_and_save(self):
    """Values typed as a range: the note under them lists what they give; study.toml keeps the range as typed and
    the study's points are its values."""
    pg = self.settings("ranges", "varies")
    vals = self.axis_values(pg)
    vals.fill("2:6:2")
    note = pg.locator('[data-srow="axes"] [data-rng]').first
    expect(note).to_contain_text("2, 4, 6")
    expect(note).to_contain_text("3 values")
    expect(note.locator(".bad")).to_have_count(0)
    vals.fill("5:1")  # (no values: the step goes away from the stop)
    expect(note.locator(".bad")).to_have_count(1)
    expect(note.locator(".bad")).to_contain_text("5:1")
    vals.fill("2:6:2")
    expect(note.locator(".bad")).to_have_count(0)
    self.save(pg)
    self.sb.wait_for(lambda: self.toml("ranges")["axes"]["n"] == "2:6:2", 20, msg="study.toml with n = \"2:6:2\"")
    self.wait_saved(pg, "f.axes && f.axes[0] && f.axes[0].values.includes('2:6:2')")
    self.assertEqual(self.changes(pg), [])
    st = self.sb.get("/api/study/ranges")
    self.assertEqual(sorted(st["axes"]["n"]), [2, 4, 6], st.get("axes"))

  def test_save_refused_on_bad_values_keeps_the_file(self):
    """A form that is wrong is not saved: the reason in a banner, study.toml as it was, the change still there."""
    pg = self.settings("bad", "varies")
    self.refusals_expected(pg)
    before = (self.sb.studies / "bad" / "study.toml").read_text()
    self.axis_values(pg).fill("")
    self.save(pg)
    expect(self.banner_err(pg)).to_be_visible()
    expect(self.banner_err(pg)).to_contain_text(re.compile(r"\bn\b"))  # (it names the axis)
    self.assertEqual((self.sb.studies / "bad" / "study.toml").read_text(), before)
    self.assertEqual(self.changes(pg), ["axes"])
    # (put right: saved, the banner gone)
    self.tab(pg, "varies")
    self.axis_values(pg).fill("1, 3")
    self.save(pg)
    self.sb.wait_for(lambda: self.toml("bad")["axes"]["n"] == [1, 3], 20, msg="study.toml with n = [1, 3]")
    expect(self.banner_err(pg)).to_have_count(0)

  def test_bad_tasks_marks_field_and_tab(self):
    """tasks per run that is no number: once the preview has it, the field is marked (ferr, its message below it)
    and its tab (haserr); the preview's link to the field goes there; put right, the marks go."""
    pg = self.settings("tasks", "script")
    field = pg.locator('#study-form [data-s="tasks"]')
    tab = pg.locator('#study-form .stabs [data-sftab="script"]')
    expect(field).not_to_have_class(FERR)
    expect(tab).not_to_have_class(HASERR)
    field.fill("abc")
    expect(field).to_have_class(FERR)
    expect(field).to_have_attribute("aria-invalid", "true")
    expect(tab).to_have_class(HASERR)
    box = pg.locator('#study-form [data-ferr="tasks"]')
    expect(box).to_contain_text("tasks per run")
    expect(box).to_contain_text("abc")
    expect(pg.locator('#study-form .stabs [data-sftab="varies"]')).not_to_have_class(HASERR)
    # (the problem in the preview links to the field)
    self.tab(pg, "preview")
    link = pg.locator("#sf-preview a", has_text=re.compile("^tasks per run$")).first
    expect(link).to_be_visible()
    link.click()
    expect(tab).to_have_class(ON)
    expect(field).to_be_focused()
    field.fill("1")
    expect(field).not_to_have_class(FERR)
    expect(tab).not_to_have_class(HASERR)
    expect(pg.locator('#study-form [data-ferr="tasks"]')).to_have_text("")

  def test_sbatch_options_of_the_machine_under_placeholders(self):
    """{sbatch:NAME}: in the list under Machine, with its value and where it is set; a click writes it; a value of the
    study of the same name renamed leaves it alone; one the machine does not set: a problem."""
    pg = self.settings("options", "script")
    group = pg.locator("#sf-ph .phg", has=pg.locator("b", has_text=re.compile("^Machine$")))
    chip = group.locator('[data-ph="sbatch:cpus_per_task"]')
    expect(chip).to_contain_text("{sbatch:cpus_per_task}8from environment big of machine local")
    expect(group.locator('[data-ph="sbatch:ntasks_per_node"]')).to_contain_text("4")
    page_modules(pg)
    hl = pg.locator("#study-form .ced-hl")
    expect(hl.locator(".phbad")).to_have_count(0)
    f = pg.evaluate("(() => { const f = shipyard.readStudyForm(); shipyard.renameValue(f, 'cpus_per_task', 'threads'); return f.script; })()")
    self.assertIn("{threads} {sbatch:cpus_per_task * 2}", f)
    expect(hl.locator(".hp", has_text="sbatch:cpus_per_task * 2")).to_have_count(1)  # (highlighted whole)
    script = pg.locator('#study-form [data-s="script"]')
    script.focus()
    script.evaluate("e => e.setSelectionRange(e.value.length, e.value.length)")
    chip.click()
    self.assertTrue(script.input_value().endswith("{sbatch:cpus_per_task}"))
    script.fill(script.input_value().replace("{sbatch:cpus_per_task * 2}", "{sbatch:qos}"))
    expect(hl.locator(".phbad")).to_have_text(["{sbatch:qos}"])  # (the preview refused it; the option set there is not marked)
    self.tab(pg, "preview")
    expect(pg.locator("#sf-preview")).to_contain_text("no --qos with a value")
    self.tab(pg, "script")
    script.fill(script.input_value().replace("{sbatch:qos}", "{sbatch:qos * 2}"))
    expect(hl.locator(".phbad")).to_have_text(["{sbatch:qos * 2}"])  # (in arithmetic too)

  def test_sbatch_option_only_one_machine_sets(self):
    """Refused in the job script of the machine without it: the one of the machine that sets it is not marked."""
    pg = self.settings("joboption", "preview")
    expect(pg.locator("#sf-preview")).to_contain_text("#SBATCH")
    self.tab(pg, "script")
    pg.locator('[data-sfpanel="script"] a.jcaret[data-jtoggle="0"]').click()
    script = pg.locator('#study-form [data-s="script"]')
    script.fill(script.input_value() + "echo {sbatch:cpus_per_task} {nosuch}\n")
    self.tab(pg, "preview")
    expect(pg.locator("#sf-preview")).to_contain_text("{sbatch:cpus_per_task}: no --cpus-per-task with a value")
    self.tab(pg, "script")
    other = pg.locator('[data-jcard="1"]')
    expect(other.locator(".ced-hl .hp", has_text="{sbatch:cpus_per_task}")).to_have_count(1)
    expect(pg.locator("#study-form .ced-hl .phbad")).to_have_text(["{nosuch}"])

  def test_bad_value_name_marks_row_and_tab(self):
    """A value's name the server refuses: its field marked (ferr, aria-invalid), the message across its row, its tab
    '!'; put right, the marks go."""
    pg = self.settings("mark1", "varies")
    self.refusals_expected(pg)
    row = pg.locator('#study-form [data-srow="axes"]').first
    name, tab = row.locator('[data-r="name"]'), pg.locator('#study-form .stabs [data-sftab="varies"]')
    name.fill("1 bad-name")
    name.blur()
    name = row.locator('[data-r="name"]')  # (the form drawn anew)
    expect(name).to_have_class(FERR)
    expect(name).to_have_attribute("aria-invalid", "true")
    box = row.locator("[data-fmark]")
    expect(box).to_contain_text("a name")
    expect(name).to_have_attribute("aria-describedby", box.get_attribute("id"))
    expect(tab).to_have_class(HASERR)
    name.fill("n")
    name.blur()
    expect(row.locator('[data-r="name"]')).not_to_have_class(FERR)
    expect(row.locator('[data-r="name"]')).not_to_have_attribute("aria-invalid", "true")
    expect(tab).not_to_have_class(HASERR)
    expect(pg.locator("#study-form [data-fmark]")).to_have_count(0)

  def test_bad_repeats_marks_field_and_tab(self):
    """Repeats '-3': the field and the Repeats tab marked, the message under the field (marksOn: of that tab); put
    right, the marks go."""
    pg = self.settings("mark2", "repeats")
    self.refusals_expected(pg)
    field, tab = pg.locator('#study-form [data-s="repeats"]'), pg.locator('#study-form .stabs [data-sftab="repeats"]')
    field.fill("-3")
    expect(field).to_have_class(FERR)
    expect(tab).to_have_class(HASERR)
    expect(pg.locator("#study-form [data-fmark]")).to_have_text("⚠ repeats: a number (1 or more)")
    page_modules(pg)
    self.assertEqual(pg.evaluate("[shipyard.marksOn(['repeats']), shipyard.marksOn(['varies'])]"), ["repeats: a number (1 or more)", ""])
    field.fill("2")
    expect(field).not_to_have_class(FERR)
    expect(tab).not_to_have_class(HASERR)
    expect(pg.locator("#study-form [data-fmark]")).to_have_count(0)

  def test_shared_directory_in_the_grid(self):
    """Its label and help as those of the repeats, what the machines have in the fields' column."""
    pg = self.settings("edit", "repeats")
    self.assertEqual(pg.evaluate("""() => {
      const panel = document.querySelector('[data-sfpanel="repeats"]'), [a, b] = ['repeats', 'shared.scope'].map(k => panel.querySelector(`[data-s="${k}"]`));
      const label = [...panel.querySelectorAll('label')].find(l => l.textContent === 'shared directory');
      const cell = e => { while (!e.parentElement.matches('.fields')) e = e.parentElement; return e; }, size = e => getComputedStyle(cell(e).querySelector('.hint')).fontSize;
      const x = e => Math.round(e.getBoundingClientRect().left);
      return [label.parentElement === a.closest('.fields'), cell(b).previousElementSibling === label, size(a) === size(b), x(cell(a)) === x(cell(b)), x(document.querySelector('#sf-shared')) === x(cell(b))];
    }"""), [True] * 5)

  def test_duplicate_value_name_marks_it(self):
    """A second value named n as well: the first row named n is marked on its name, a message says 'twice'."""
    pg = self.settings("mark3", "varies")
    self.refusals_expected(pg)
    pg.locator('#study-form [data-sadd="axes"]').click()
    rows = pg.locator('#study-form [data-srow="axes"]')
    expect(rows).to_have_count(2)
    self.fill_axis(pg, rows.nth(1), "n", "5")
    expect(rows.nth(0).locator('[data-r="name"]')).to_have_class(FERR)
    expect(pg.locator("#study-form [data-fmark]", has_text="twice").first).to_be_visible()
    expect(pg.locator('#study-form .stabs [data-sftab="varies"]')).to_have_class(HASERR)

  def test_mark_under_its_field(self):
    """An output file without a path: the message under the path field (its row wraps), not beside it."""
    pg = self.settings("mark4", "outputs")
    self.refusals_expected(pg)
    pg.locator('[data-sadd="outputs"]').click()
    row = pg.locator('#study-form [data-srow="outputs"]').last
    row.locator('[data-r="name"]').fill("times")
    path = row.locator('[data-r="path"]')
    expect(path).to_have_class(FERR)
    box = row.locator("[data-fmark]")
    expect(box).to_contain_text("its path")
    self.assertGreaterEqual(box.bounding_box()["y"], path.bounding_box()["y"] + path.bounding_box()["height"] - 1)

  def test_job_script_mark_red(self):
    """A problem of the job script: the editor's frame red, the message under it, the tab '!'."""
    pg = self.settings("mark5", "script")
    self.refusals_expected(pg)
    script = pg.locator('#study-form textarea[data-s="script"]')
    script.evaluate("e => { e.value += '\\necho {nodse}\\n'; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    expect(script).to_have_class(FERR)
    ced = pg.locator('#study-form .ced:has(textarea[data-s="script"])')
    expect(ced).to_have_css("border-top-color", pg.evaluate("getComputedStyle(document.querySelector('.fielderr')).color"))
    expect(pg.locator("#study-form [data-fmark]")).to_contain_text("{nodse}")
    expect(pg.locator('#study-form .stabs [data-sftab="script"]')).to_have_class(HASERR)

  # the count of runs
  def test_count_line_dash_on_bad_values(self):
    """Values 1:10:0 (a step of 0): no count of runs, '–' and why; put right, the count is back."""
    pg = self.settings("count1", "varies")
    self.refusals_expected(pg)
    count = pg.locator("#sf-count")
    expect(count).to_contain_text("2 points")
    self.axis_values(pg).fill("1:10:0")
    expect(count).to_contain_text("–")
    expect(count).to_contain_text("a step of 0")
    red, muted = [pg.evaluate("""v => { const e = document.body.appendChild(document.createElement('i')); e.style.color = `var(--${v})`;
      const c = getComputedStyle(e).color; e.remove(); return c; }""", v) for v in ("err", "muted")]
    self.assertNotEqual(red, muted)
    expect(count.locator(".bad")).to_have_css("color", red)
    self.assertNotIn("runs</b>", count.inner_html())
    self.axis_values(pg).fill("1")
    expect(count).to_have_text(re.compile("= 1 run$"))
    self.axis_values(pg).fill("1, 2")
    expect(count).to_contain_text("2 points")
    expect(count).not_to_contain_text("–")
    page_modules(pg)
    self.assertEqual(pg.evaluate("""[{repeats: '0'}, {repeats: ' 3 ', warmup: 'x'}, {axes: [{name: 'n', values: ''}]}, {axes: [{name: '', values: '1:2:0'}]},
      {scaling: {kind: 'strong', over: 'nodes', counts: '1, 2xx2', size: '8'}}, {repeats: '', warmup: '', axes: [{name: 'n', values: '4:16:4'}]}].map(shipyard.countBlock)"""),
      ["repeats: a number (1 or more)", "warm-up repeats: a number below the repeats (3)", "n: its values", "", "2xx2: not a whole number (4) or a grid (2x2x1) (an x too many)", ""])

  def test_count_line_dash_on_bad_repeats(self):
    """Repeats -3: no count on Repeats nor in the Summary, '–' and why; repeats 2: the count is back."""
    pg = self.settings("count2", "repeats")
    self.refusals_expected(pg)
    field, count = pg.locator('#study-form [data-s="repeats"]'), pg.locator("#sf-rcount")
    field.fill("-3")
    expect(count).to_contain_text("–")
    expect(count).to_contain_text("repeats")
    self.tab(pg, "summary")
    expect(pg.locator('[data-sfpanel="summary"] tr', has=pg.locator('th a[data-sftab="varies"]', has_text="runs"))).to_contain_text("–")
    self.tab(pg, "repeats")
    field.fill("2")
    expect(count).to_contain_text("= 4 runs")
    self.assertIn("= <b>4 runs</b>", count.inner_html())

  def test_count_kept_with_a_problem_of_one_point(self):
    """A computed value that does not divide for one point (n = 5): a problem of that run only, the count stays."""
    pg = self.settings("count3", "varies")
    page_modules(pg)
    pg.wait_for_function("() => (shipyard.app.runPrev && shipyard.app.runPrev.runs || []).some(r => (r.problem || '').includes('does not divide'))")
    expect(pg.locator('#study-form [data-srow="computed"] [data-r="expr"]')).to_have_class(FERR)  # (marked, not blocking)
    expect(pg.locator("#sf-count")).to_contain_text("3 points")
    expect(pg.locator("#sf-count")).not_to_contain_text("–")

  # PROGRAM of the example
  def test_new_study_program_is_missing(self):
    """A new study's example job script runs PROGRAM: 'Still missing' names it, the Job script tab '!'; its link
    selects it; put right, both go."""
    pg = self.open("#/runs")
    pg.locator("#run-list [data-rnew]").click()
    form = pg.locator("#study-form")
    expect(form.locator("h3")).to_contain_text("New study")
    self.tab(pg, "summary")
    banner = pg.locator('[data-sfpanel="summary"] .banner.err')
    expect(banner).to_contain_text("PROGRAM")
    tab = form.locator('.stabs [data-sftab="script"]')
    expect(tab).to_have_class(HASERR)
    banner.locator("a.errgo", has_text="PROGRAM").click()
    expect(tab).to_have_class(ON)
    script = form.locator('textarea[data-s="script"]')
    expect(script).to_be_focused()
    self.assertIn("PROGRAM", script.evaluate("e => e.value.slice(e.selectionStart, e.selectionEnd)"))
    script.evaluate("e => { e.value = e.value.replace('PROGRAM', 'demo'); e.dispatchEvent(new Event('input', {bubbles: true})); }")
    expect(tab).not_to_have_class(HASERR)
    self.tab(pg, "summary")
    expect(pg.locator('[data-sfpanel="summary"]')).not_to_contain_text("PROGRAM")

  def test_program_in_a_comment_is_not_missing(self):
    """PROGRAM only in a comment of the job script: not missing, no '!' on the Job script tab."""
    pg = self.settings("progc", "summary")
    page_modules(pg)
    self.assertIn("bin/PROGRAM", pg.evaluate("shipyard.readStudyForm().script"))
    expect(pg.locator('[data-sfpanel="summary"] table.kv').first).to_be_visible()
    expect(pg.locator('[data-sfpanel="summary"]')).not_to_contain_text("PROGRAM")
    expect(pg.locator('#study-form .stabs [data-sftab="script"]')).not_to_have_class(HASERR)

  # placeholders no run has, marked in the job script's editor
  def test_unknown_placeholder_marked_in_editor(self):
    """Once the preview has said which placeholders there are: one it does not know is red in the editor (also after
    the preview refuses it) and listed under it; a known one and a value renamed are not."""
    pg = self.settings("phbad", "script")
    self.refusals_expected(pg)  # (the preview of a script with {nodse}: refused)
    page_modules(pg)
    expect(pg.locator("#sf-ph")).to_contain_text("Values: of")
    hl = pg.locator('.ced:has(textarea[data-s="script"]) .ced-hl')
    expect(hl.locator(".hp").first).to_be_visible()
    expect(hl.locator(".phbad")).to_have_count(0)  # (the saved script: no false alarms)
    line = pg.locator('[data-sfpanel="script"] [data-phbad]')
    expect(line).to_have_text("")
    script = pg.locator('textarea[data-s="script"]')
    script.fill(script.input_value() + "echo {nodse} {n}\n")
    expect(hl.locator(".phbad", has_text="{nodse}")).to_have_count(1)
    expect(line).to_have_text("unknown: {nodse}")
    pg.wait_for_function("() => /unknown placeholder \\{nodse\\}/.test((shipyard.app.runPrev || {}).error || '')")
    expect(hl.locator(".phbad", has_text="{nodse}")).to_have_count(1)  # (the preview refused it: still marked)
    expect(hl.locator(".phbad", has_text="{n}")).to_have_count(0)
    expect(line).to_contain_text("{nodse}")
    self.assertEqual(pg.evaluate("""shipyard.unknownIn("{nodse} {n} {{x}} {n * 2} {zz - yy} ${HOME} '{sq}' PROGRAM # {foo}")"""),
                     ["{nodse}", "{sq}", "PROGRAM", "{foo}"])  # (in a comment, a string: filled all the same; {zz - yy}: as written)
    self.tab(pg, "varies")
    name = pg.locator('[data-srow="axes"] [data-r="name"]').first
    name.fill("m")
    name.blur()
    self.tab(pg, "script")
    expect(script).to_have_value(re.compile(r"\{m\}"))
    expect(hl.locator(".hp", has_text="{m}").first).to_be_visible()
    expect(hl.locator(".phbad", has_text="{m}")).to_have_count(0)
    expect(hl.locator(".phbad", has_text="{nodse}")).to_have_count(1)
    script.fill(script.input_value() + "# was {nodze}\necho {zz - yy}\n")
    expect(hl.locator(".hc .phbad, .hc.phbad", has_text="{nodze}")).to_have_count(1)
    expect(hl.locator(".phbad", has_text="{zz - yy}")).to_have_count(0)
    expect(line).to_have_text("unknown: {nodse}, {nodze}")

  def test_the_scaling_s_sizes_given_and_derived(self):
    """Strong: {global_size} is given, {local_size} worked out of it, said below it; weak the other way round. {size}
    (its name of before) in the job script is no unknown placeholder, and the lists show {global_size} only."""
    pg = self.settings("scalsize", "varies")
    page_modules(pg)
    name = pg.locator('#study-form .vrow:has([data-s="scaling.size"]) .vname')
    expect(name.locator(".phchip").first).to_have_text("{global_size}")
    expect(name.locator(".vderived")).to_have_text(re.compile(r"\{local_size\}\s*derived: global size / nodes"))
    pg.locator('#study-form label.choice:has(input[value="weak"])').click()
    expect(name.locator(".phchip").first).to_have_text("{local_size}")
    expect(name.locator(".vderived")).to_have_text(re.compile(r"\{global_size\}\s*derived: local size × nodes"))
    pg.locator('#study-form label.choice:has(input[value="strong"])').click()
    self.tab(pg, "script")
    expect(pg.locator("#sf-ph")).to_contain_text("Values: of")
    hl = pg.locator('.ced:has(textarea[data-s="script"]) .ced-hl')
    expect(hl.locator(".hp", has_text="{size}").first).to_be_visible()
    expect(hl.locator(".phbad")).to_have_count(0)
    expect(pg.locator('[data-sfpanel="script"] [data-phbad]')).to_have_text("")
    expect(pg.locator("#sf-ph [data-ph]", has_text="{global_size}").first).to_be_visible()
    self.assertEqual(pg.locator("#sf-ph [data-ph]").evaluate_all("es => es.map(e => e.dataset.ph).filter(n => n === 'size')"), [])

  def test_the_points_table_has_what_is_derived(self):
    """The table of the points: what varies, then, set apart under *derived*, the scaling's derived values and the computed
    ones (their expressions in the tips); one not known before the job script says why."""
    pg = self.settings("ptderived", "varies")
    page_modules(pg)
    tb = pg.locator("#sf-points table")
    expect(tb.locator("tr").first.locator("th.pd")).to_have_text("derived")
    heads = tb.locator("tr").nth(1).locator("th")
    expect(heads).to_have_text(["{nodes}", "{global_size}", "{n}", "{local_size}", "{nodes_grid}", "{half}", "{late}", ""])
    expect(heads.nth(5)).to_have_attribute("title", "computed: half = local_size / 2")
    expect(heads.nth(3)).to_have_class(re.compile(r"\bpd\b"))
    row = tb.locator("tr").nth(3).locator("td")
    expect(row).to_have_text(["2", "8", "1", "4", "2", "2", "needs {repeat}: the run's own, known in its job script", ""])
    pg.locator('#study-form [data-srow="computed"] [data-r="expr"]').first.fill("local_size / 4")
    expect(row.nth(5)).to_have_text("1")  # (worked out anew as it is typed)
    pg.set_viewport_size({"width": 1200, "height": 800})  # (wider than its column: it scrolls there, under nothing beside it)
    sc = pg.locator("#sf-points .ptscroll")
    pg.wait_for_function("() => { const t = document.querySelector('#sf-points table'); return t && t.offsetWidth > t.parentElement.clientWidth; }")
    self.assertEqual(pg.evaluate("() => { const p = document.querySelector('#sf-points'); return p.scrollWidth - p.clientWidth; }"), 0)
    sc.evaluate("e => { e.scrollLeft = e.scrollWidth; }")
    self.assertGreater(sc.evaluate("e => e.scrollLeft"), 0)

  def test_the_points_table_in_pages(self):
    """60 points: 25 on a page, the pages below reach each of them; a head sorts (up, down, as the study has them); the
    filter says how many it leaves; only those with a problem (16x16 over 3x1); none of it changes the form; an edit of a value
    keeps the filter."""
    pg = self.settings("ptpages", "varies")
    page_modules(pg)
    pts = pg.locator("#sf-points")
    rows, count = pts.locator("table tr:has(td)"), pts.locator("[data-ptcount]")
    expect(count).to_have_text("60 points")
    expect(rows).to_have_count(25)
    cells = lambda: rows.evaluate_all("rs => rs.map(r => [...r.cells].slice(0, 3).map(c => c.textContent).join(' '))")
    seen = cells()
    for n in (2, 3):
      pts.get_by_role("button", name=f"page {n}", exact=True).click()
      expect(pts.get_by_role("button", name=f"page {n}", exact=True)).to_have_attribute("aria-current", "page")
      seen += cells()
    self.assertEqual(len(set(seen)), 60)
    expect(pts.get_by_role("button", name="the next page")).to_be_disabled()
    pts.get_by_role("button", name="all", exact=True).click()
    expect(rows).to_have_count(60)
    self.assertEqual(pg.evaluate("localStorage.getItem('shipyard.points')"), "0")
    pts.get_by_role("button", name="25", exact=True).click()
    expect(rows).to_have_count(25)
    head = pts.locator("th", has=pg.locator('[data-ptsort="n"]'))
    at = pts.locator("tr:has([data-ptsort])").first.locator("th").evaluate_all("hs => hs.findIndex(h => h.querySelector('[data-ptsort=n]'))")
    first = rows.first.locator("td").nth(at)
    pts.locator('[data-ptsort="n"]').click()
    expect(head).to_have_attribute("aria-sort", "ascending")
    expect(first).to_have_text("1")
    pts.locator('[data-ptsort="n"]').click()
    expect(head).to_have_attribute("aria-sort", "descending")
    expect(first).to_have_text("10")
    expect(pts.locator('[data-ptsort="n"]')).to_be_focused()
    pts.locator('[data-ptsort="n"]').click()
    expect(head).not_to_have_attribute("aria-sort", re.compile("."))
    self.assertEqual(cells()[:25], seen[:25])  # (as the study has them)
    q = pts.locator("#sf-ptq")
    q.press_sequentially("n>=9 size=16x16")
    expect(count).to_have_text("6 of 60 points")
    expect(rows).to_have_count(6)
    expect(pts.get_by_role("button", name="page 2", exact=True)).to_have_count(0)
    expect(q).to_be_focused()
    self.assertEqual(q.evaluate("e => e.selectionStart"), len("n>=9 size=16x16"))
    q.fill("")
    bad, other = pts.get_by_label("only with a problem"), pg.locator('#study-form [data-srow="axes"] [data-r="values"]').first
    self.assertLess(bad.bounding_box()["width"], 30)  # (a box, beside its words; the field as the form's others)
    self.assertEqual(q.evaluate("e => getComputedStyle(e).backgroundColor"), other.evaluate("e => getComputedStyle(e).backgroundColor"))
    bad.check()
    expect(count).to_have_text("10 of 60 points")  # (16x16 does not split over 3x1: 10 values of n)
    expect(pts.locator("table .bad")).to_have_count(10)
    pts.get_by_label("only with a problem").uncheck()
    q.fill("n=1,2 nodes<3")
    expect(count).to_have_text("8 of 60 points")
    q.blur()  # (its change)
    pg.wait_for_timeout(200)
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("")
    self.assertFalse(pg.evaluate("shipyard.formDirty()"))
    pg.locator('#study-form [data-srow="axes"] [data-r="values"]').first.fill("1, 2, 3")
    expect(count).to_have_text("8 of 18 points")
    expect(q).to_have_value("n=1,2 nodes<3")
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("• not saved")

  def test_no_marks_before_a_preview(self):
    """A new study: no editor red before a preview has answered (PROGRAM neither); once one has, PROGRAM is."""
    held, hold = [], [True]
    pg = self.open("#/runs")
    pg.route("**/api/studies/preview", lambda r: held.append(r) if hold[0] else r.continue_())
    pg.locator("#run-list [data-rnew]").click()
    form = pg.locator("#study-form")
    expect(form.locator("h3")).to_contain_text("New study")
    form.locator('[data-sl="targets"][value="local%default"]').check()
    for _ in range(100):  # (the preview asked for, not answered)
      if held:
        break
      pg.wait_for_timeout(50)
    self.assertTrue(held)
    self.tab(pg, "script")
    hl = form.locator('.ced:has(textarea[data-s="script"]) .ced-hl')
    expect(hl).to_contain_text("PROGRAM")
    expect(hl.locator(".phbad")).to_have_count(0)
    hold[0] = False
    for r in held:
      r.continue_()
    expect(pg.locator("#sf-ph")).to_contain_text("Values: of")
    expect(hl.locator(".phbad")).to_have_text(["PROGRAM"])
    expect(form.locator("[data-phbad]")).to_have_text("")  # (PROGRAM: said by its mark)

  # the draft check (/api/studies/check)
  def checked(self, pg):
    """Until the draft check has answered the form as it is now."""
    page_modules(pg)
    pg.wait_for_function("() => { const s = shipyard.app.formCheckSent; return !!(shipyard.app.formCheckRes && s && JSON.stringify(s.form) === JSON.stringify(shipyard.readStudyForm())); }")

  def test_check_marks_the_field_and_its_tab(self):
    """A value the server refuses (the scaling's counts 'x'): within 1.5 s the field is marked (aria-invalid) and its
    tab has '!', without Preview or Summary opened; a value row's field gets the message under it; put right, the
    marks go."""
    pg = self.settings("scal", "varies")
    self.refusals_expected(pg)  # (the preview of a form that is wrong)
    self.checked(pg)
    counts = pg.locator('#study-form [data-s="scaling.counts"]')
    tab = pg.locator('#study-form .stabs [data-sftab="varies"]')
    expect(counts).not_to_have_attribute("aria-invalid", "true")
    expect(tab).not_to_have_class(HASERR)
    counts.press("End")
    counts.press_sequentially(", x")
    expect(counts).to_have_attribute("aria-invalid", "true", timeout=1500)
    expect(tab).to_have_class(HASERR)
    expect(counts).to_have_class(FERR)
    expect(pg.locator('#study-form .stabs [data-sftab="preview"]')).not_to_have_class(ON)
    counts.fill("1, 2")
    expect(counts).not_to_have_attribute("aria-invalid", "true")
    expect(tab).not_to_have_class(HASERR)
    # (a value row: its field marked, the message under it)
    vals = self.axis_values(pg)
    vals.fill("")
    expect(vals).to_have_attribute("aria-invalid", "true")
    expect(pg.locator("#study-form [data-fmark]")).to_have_text("⚠ n: its values")
    expect(tab).to_have_class(HASERR)
    vals.fill("1, 2")
    expect(vals).not_to_have_attribute("aria-invalid", "true")
    expect(pg.locator("#study-form [data-fmark]")).to_have_count(0)
    expect(tab).not_to_have_class(HASERR)

  def test_check_once_per_pause(self):
    """Typing quickly (10 keys in 300 ms) asks the server to check the form at most twice."""
    pg = self.settings("ckfast", "varies")
    self.checked(pg)
    calls = []
    pg.on("request", lambda r: r.method == "POST" and r.url.endswith("/api/studies/check") and calls.append(r.url))
    vals = self.axis_values(pg)
    vals.press("End")
    vals.press_sequentially(", 3, 4, 5", delay=30)
    self.checked(pg)
    self.assertLessEqual(len(calls), 2, calls)
    self.assertGreaterEqual(len(calls), 1)

  def test_another_study_with_a_field_being_typed(self):
    """Another study opened (the changes discarded) while a field of the form is being typed: no error of the page (the
    field left as it goes: a change of a form not there); its form then as saved."""
    pg = self.settings("ckleave", "repeats")
    self.refusals_expected(pg)  # (the preview of a form that is wrong)
    pg.on("dialog", lambda dl: dl.accept())
    pg.locator('#study-form [data-s="repeats"]').fill("0")  # (still focused)
    page_modules(pg)
    pg.evaluate("location.hash = '#/runs/ckfiles/runs'")
    pg.wait_for_function("() => shipyard.app.runSel === 'ckfiles'")
    pg.locator('#run-view [data-rtab="settings"]').click()
    pg.wait_for_function("() => { const a = shipyard.app; return !!(a.runForm && a.runFormFor === a.runSel); }")
    expect(pg.locator('#study-form [data-s="repeats"]')).not_to_have_value("0")
    self.assertFalse(pg.evaluate("shipyard.formDirty()"))

  def test_summary_lists_the_files_save_changes(self):
    """Summary: 'Save changes these files', each with its diff; nothing written."""
    f = self.sb.studies / "ckfiles" / "study.toml"
    before = f.read_text()
    pg = self.settings("ckfiles", "varies")
    self.checked(pg)
    self.axis_values(pg).fill("1, 2, 7")
    self.tab(pg, "summary")
    box = pg.locator("#sf-ckfiles")
    expect(box).to_contain_text("study.toml")
    expect(box).to_contain_text("changed")
    expect(box.locator(".ckfile summary")).to_have_count(1)  # (not job.sh: as it is)
    box.locator(".ckfile summary").first.click()
    expect(box.locator(".ckfile pre")).to_contain_text("+n = [1, 2, 7]")
    expect(pg.locator("#sf-summary")).to_contain_text("Save changes these files")
    self.assertEqual(f.read_text(), before)

  def test_summary_where_each_value_is_used(self):
    """Summary: a value within arithmetic, in tasks per run, in a computed value used, only in another machine's job script
    is used; 'Not used anywhere': one only ${z} names, a computed value nothing uses and the value only in it."""
    pg = self.settings("sumuse", "summary")
    box = pg.locator("#sf-summary")
    warn = box.locator(".banner.warn", has_text="Not used anywhere")
    expect(warn).to_have_count(1)
    self.assertEqual(warn.locator('a[title]').all_inner_texts(), ["{d}", "{z}", "{w}"])
    expect(warn).to_contain_text("{d} (only via {w}), {z}, {w}.")
    expect(warn).to_contain_text("A computed value not used is only a column of the results.")
    table = box.locator("table.vplaces").first
    row = lambda n: table.locator("tr", has=pg.locator("th code", has_text=re.compile(rf"^{{{n}}}$"))).locator("td")  # noqa: E731
    for n, where in (("gp", "job script 1, line 2: #SBATCH --ntasks-per-node={min(gp, 8)}"), ("tt", "tasks per run of job script 1: {tt} * 2"),
                     ("c", "used via {v}, {plotted}"), ("v", "job script 1, line 5: "),
                     ("o", "job script 2, line 6: "), ("p", "tasks per run of job script 2: p * 2"), ("plotted", "plot p1")):
      with self.subTest(value=n):
        expect(row(n)).to_contain_text(where)
        expect(row(n)).not_to_contain_text("not used anywhere")
    for n in ("z", "w"):
      expect(row(n)).to_have_text("not used anywhere")
    expect(row("d")).to_have_text("via {w}, which is not used")
    expect(box).not_to_contain_text("Only partly used")  # ({prod(g)}: the whole grid, beside {g[0]})
    expect(box).not_to_contain_text("never named")  # (input.txt: in job script 2)

  def test_summary_used_via_a_computed_value(self):
    """The user's example: A, B only in C = A + B, C in the job script: 'used via {C}' (a link to C's row), C where it is;
    F → G → H: F via G, G via H; D only in E, which nothing uses: not used, in the warning too."""
    pg = self.settings("sumvia", "summary")
    box = pg.locator("#sf-summary")
    row = lambda n: box.locator("table.vplaces tr", has=pg.locator("th code", has_text=re.compile(rf"^{{{n}}}$"))).locator("td")  # noqa: E731
    for n, want in (("A", "used via {C}"), ("B", "used via {C}"), ("C", "job script, line 5: {launcher} {prefix}/bin/demo --n {C} {H}"),
                    ("F", "used via {G}"), ("G", "used via {H}"), ("H", "job script, line 5: "), ("D", "via {E}, which is not used"),
                    ("E", "not used anywhere")):
      with self.subTest(value=n):
        expect(row(n)).to_contain_text(want)
    for n in "ABCFGH":
      expect(row(n)).not_to_contain_text("not used")
    expect(row("D").locator(".warnt")).to_have_text("via {E}, which is not used")
    warn = box.locator(".banner.warn", has_text="Not used anywhere")
    expect(warn).to_contain_text("Not used anywhere: {D} (only via {E}), {E}.")
    row("A").locator('[data-vrow="C"]').click()
    expect(box.locator('tr[data-vname="C"]')).to_have_class(re.compile(r"\bflash\b"))
    expect(box.locator('tr[data-vname="C"]')).to_be_in_viewport()

  def test_summary_a_value_the_configuration_uses(self):
    """Only in a run var that the job script uses: used there, with a link to it; in one nothing uses: not used. Not said
    before the server has answered."""
    held, go = [], []
    pg = self.open("#/runs/sumconf/settings/summary", wait="#sf-summary", setup=lambda p: p.route("**/api/studies/preview", lambda r: r.continue_() if go else held.append(r)))
    box = pg.locator("#sf-summary")
    row = lambda n: box.locator("table.vplaces tr", has_text="{%s}" % n).locator("td")  # noqa: E731
    expect(row("q")).to_have_text("looking…")
    expect(box).not_to_contain_text("ot used anywhere")
    while not held:
      pg.wait_for_timeout(20)
    go.append(True)
    for r in held:
      r.continue_()
    expect(box.locator(".banner.warn", has_text="Not used anywhere").locator("a[title]")).to_have_text(["{r}"])
    expect(row("q")).to_have_text("run var of environment big of machine local: size = {q}x1")
    expect(row("r")).to_have_text("not used anywhere")
    row("q").locator("a").click()
    expect(pg.locator('#cfg-editor [data-cpanel="runenvs"]')).to_be_visible()

  def test_summary_a_value_not_used_in_one_of_the_job_scripts(self):
    """{P} in job script 1, not in job script 2: said of that one (Summary, its row, the tab Job script), a link to its card;
    not 'not used anywhere'. Written there too: said no more."""
    pg = self.settings("jobunused", "summary")
    box = pg.locator("#sf-summary")
    said = "{P} is not used in the job script for local%other: its runs with P = 1, 2 are all the same (nothing else they get uses it either)"
    warn = box.locator(".banner.warn", has_text="is not used in the job script")
    expect(warn).to_contain_text(said)
    expect(warn.locator("a.errgo")).to_have_text("→ job script for local%other")
    expect(box).not_to_contain_text("ot used anywhere")
    expect(box.locator(".banner.warn", has_text=said)).to_have_count(1)  # (not among the other warnings too)
    row = box.locator("table.vplaces tr", has=pg.locator("th code", has_text=re.compile(r"^\{P\}$"))).locator("td")
    expect(row.locator(".warnt")).to_have_text("not used in job script for local%other: its runs there differ only in their names")
    expect(row).to_contain_text("job script 1, line 5: ")
    warn.locator("a.errgo").click()
    two = pg.locator('[data-jcard="1"] textarea[data-j="script"]')
    expect(two).to_be_focused()
    expect(pg.locator("#sf-profwarn")).to_contain_text(said)
    two.evaluate("e => { e.value = e.value.replace('--n {n}', '--n {n} -P {P}'); e.dispatchEvent(new Event('input', {bubbles: true})); }")
    expect(pg.locator("#sf-profwarn")).not_to_contain_text("is not used", timeout=5000)
    self.tab(pg, "summary")
    expect(box).not_to_contain_text("is not used")
    expect(row).not_to_contain_text("not used")

  def test_profiling_every_run(self):
    """A profiler set profiles every run: no 'which runs'; runs of before a note, the times of repeats one; left out of what
    the form saves, the form unchanged as it opened."""
    pg = self.settings("profold", "summary")
    box = pg.locator("#sf-summary")
    expect(box).to_contain_text("profile: runs is no longer used: every run is profiled (it is dropped when the study is saved)")
    expect(box).to_contain_text("every run is profiled: its times include the profiler's overhead")
    self.tab(pg, "script")
    expect(pg.locator("#sf-profis")).to_contain_text("in the job script is, in every run:")
    expect(pg.locator('[data-sfpanel="script"]')).not_to_contain_text("which runs")
    expect(pg.locator('[data-s="profile.runs"]')).to_have_count(0)
    self.tab(pg, "repeats")
    expect(pg.locator('[data-sfpanel="repeats"]')).to_contain_text("Profiling (Job script) profiles every run: their times include the profiler's overhead.")
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("")
    reps = pg.locator('[data-sfpanel="repeats"] [data-s="repeats"]')
    reps.fill("3")
    reps.press("Control+s")
    self.sb.wait_for(lambda: self.toml("profold").get("repeats") == 3, 20, msg="study.toml with repeats = 3")
    pr = self.toml("profold")["profile"]
    self.assertEqual((pr["tool"], "runs" in pr), ("nsys", False))

  def test_summary_only_a_computed_value_unused(self):
    """Only a computed value not used: what it is then, not that the runs differ only in their names; a value in a
    placeholder with another is used (the table as the banner)."""
    pg = self.settings("sumcalc", "summary")
    warn = pg.locator("#sf-summary .banner.warn", has_text="Not used anywhere")
    expect(warn).to_have_text("Not used anywhere: {w}.\nA computed value not used is only a column of the results.")
    row = pg.locator("#sf-summary table.vplaces tr", has_text="{k}").first
    expect(row).to_contain_text("--n {n * k}")

  def test_an_older_study_opens_converted(self):
    """A study of before ([[use]], {args}): opened converted, not as a change; the Summary says where each went, Save
    is green (its title why); saved: written so, the banner gone."""
    pg = self.settings("older", "summary")
    conv = pg.locator("#sf-summary [data-converted]")
    expect(conv).to_contain_text("Converted from an older form")
    expect(conv).to_contain_text("--n {n} in the job script, where {args} was")
    self.assertEqual(self.changes(pg), [])
    save = pg.locator("#study-form > .shead [data-ssave]")
    expect(save).to_have_class(PRIMARY)
    expect(save).to_have_attribute("title", re.compile("converted from an older form"))
    conv.locator('[data-sftab="script"]').click()
    expect(pg.locator('[data-sfpanel="script"] textarea[data-s="script"]')).to_have_value(re.compile(r"/bin/demo --n \{n\}\n"))
    self.assertEqual(self.changes(pg), [])
    save.click()
    self.sb.wait_for(lambda: "use" not in self.toml("older"), 20, msg="study.toml without [[use]]")
    self.assertIn("/bin/demo --n {n}\n", (self.sb.studies / "older" / "job.sh").read_text())
    self.wait_saved(pg, "!(f.converted || []).length")
    self.tab(pg, "summary")
    expect(conv).to_have_count(0)
    expect(save).not_to_have_class(PRIMARY)

  # the TOML tab
  def test_toml_tab_checked_as_typed(self):
    """The TOML tab says whether the text typed reads as a study ('✓ valid'), or what is wrong (its line), with '!' on
    the tab; nothing is saved."""
    f = self.sb.studies / "tomlck" / "study.toml"
    before = f.read_text()
    pg = self.settings("tomlck")
    pg.locator('#study-form [data-stoml="toml"]').click()
    raw, line = pg.locator("#study-raw"), pg.locator("#study-check")
    seg = pg.locator('#study-toml [data-stoml="toml"]')
    expect(line).to_have_text("✓ valid")
    raw.fill(before + "\n[\n")
    expect(line).to_contain_text("✗", timeout=1500)
    expect(line).to_contain_text("line")
    expect(seg).to_have_class(HASERR)
    raw.fill(before.replace('code = "demo"', 'code = "nosuch"'))
    expect(line).to_contain_text("nosuch")
    raw.fill(before)
    expect(line).to_have_text("✓ valid")
    expect(seg).not_to_have_class(HASERR)
    self.assertEqual(f.read_text(), before)

  def test_toml_tab_round_trip(self):
    """The TOML tab shows study.toml as it is (its comments); saved, the file is the text typed; the form then shows
    the new values."""
    f = self.sb.studies / "toml" / "study.toml"
    pg = self.settings("toml")
    pg.locator('#study-form [data-stoml="toml"]').click()
    raw = pg.locator("#study-raw")
    expect(raw).to_be_visible()
    self.assertEqual(raw.input_value(), f.read_text())
    save = pg.locator("#study-toml [data-stomlsave]")
    expect(save).to_be_disabled()
    text = raw.input_value().replace("n = [1, 2]", "n = [3, 5]  # changed in the TOML tab")
    raw.fill(text)
    expect(save).to_be_enabled()
    expect(pg.locator("#study-toml [data-stomlstate]")).to_have_text("• not saved")
    save.click()
    self.sb.wait_for(lambda: f.read_text() == text, 20, msg="study.toml as typed")
    self.assertIn("# a comment the TOML tab keeps", f.read_text())
    self.assertEqual(self.toml("toml")["axes"]["n"], [3, 5])
    page_modules(pg)
    pg.wait_for_function("() => shipyard.runToml && shipyard.runToml.orig.includes('n = [3, 5]')")
    expect(pg.locator("#study-toml [data-stomlsave]")).to_be_disabled()
    # (the form: the values saved)
    pg.locator('#study-toml [data-stoml="form"]').click()
    pg.wait_for_selector("#study-form .stabs [data-sftab]")
    self.tab(pg, "varies")
    self.assertEqual(re.split(r"[,\s]+", self.axis_values(pg).input_value().strip()), ["3", "5"])
    self.assertEqual(self.changes(pg), [])

  def test_toml_tab_refuses_bad_text(self):
    """TOML that does not read, or a changed id, is not saved: an error shown, the file as it was; Revert puts the
    text back as in the file."""
    f = self.sb.studies / "tomlbad" / "study.toml"
    pg = self.settings("tomlbad")
    pg.locator('#study-form [data-stoml="toml"]').click()
    raw = pg.locator("#study-raw")
    expect(raw).to_be_visible()
    before = f.read_text()
    self.refusals_expected(pg)
    for bad, says in ((before + "\n[axes\n", "study.toml"), (before.replace('name = "tomlbad"', 'name = "other"'), "tomlbad")):
      self.assertNotEqual(bad, before)
      with self.subTest(says=says):
        pg.locator("#study-raw").fill(bad)
        pg.locator("#study-toml [data-stomlsave]").click()
        err = pg.locator("#study-toml > .banner.err")
        expect(err).to_be_visible()
        expect(err).to_contain_text(says)
        self.assertEqual(f.read_text(), before)
        expect(pg.locator("#study-raw")).to_have_value(bad)  # (what was typed stays, to put right)
    pg.locator("#study-toml [data-stomlrevert]").click()
    expect(pg.locator("#study-raw")).to_have_value(before)
    expect(pg.locator("#study-toml [data-stomlsave]")).to_be_disabled()
    expect(pg.locator("#study-toml > .banner.err")).to_have_count(0)
    self.assertEqual(f.read_text(), before)

  def test_toml_checked_as_typed(self):
    """A line that does not read: the TOML's check line names it, with '→ line N' that selects that line; '!' on the
    tab; nothing saved; Revert clears it."""
    f = self.sb.studies / "tomlln" / "study.toml"
    before = f.read_text()
    pg = self.settings("tomlln")
    pg.locator('#study-form [data-stoml="toml"]').click()
    raw, line = pg.locator("#study-raw"), pg.locator("[data-stomlcheck]")
    seg = pg.locator('#study-toml [data-stoml="toml"]')
    raw.fill(before + "\n[axes\n")
    expect(line).to_contain_text("line", timeout=1500)
    expect(seg).to_have_class(HASERR)
    go = line.locator("[data-stomlline]")
    n = int(go.get_attribute("data-stomlline"))
    go.click()
    self.assertEqual(pg.evaluate("(() => { const t = document.querySelector('#study-raw'); return [document.activeElement === t, t.value.slice(t.selectionStart, t.selectionEnd)]; })()"),
                     [True, (before + "\n[axes\n").split("\n")[n - 1]])
    self.assertEqual(f.read_text(), before)
    pg.locator("#study-toml [data-stomlrevert]").click()
    expect(line).to_have_text("✓ valid")
    expect(seg).not_to_have_class(HASERR)
    self.assertEqual(f.read_text(), before)
    # a line of the job script (as the server says it): no '→ line N' into the TOML
    page_modules(pg)
    pg.evaluate("""() => { const a = shipyard.app;
      a.formCheckRes = {errors: [{msg: "tomlln: the job script, line 3: # shipyard: end without a # shipyard: for before it"}]};
      a.formCheckSent = {name: 'tomlln', raw: document.querySelector('#study-raw').value}; shipyard.tomlCheckPaint(); }""")
    expect(line).to_contain_text("the job script, line 3")
    expect(line.locator("[data-stomlline]")).to_have_count(0)
    expect(seg).to_have_class(HASERR)

  def test_form_to_toml_keeps_the_edit(self):
    """Form → TOML with a change not saved: nothing asked, the TOML is the form's (said so); saved, the file has it."""
    pg = self.settings("carry1", "repeats")
    asked = []
    pg.on("dialog", lambda dl: (asked.append(dl.message), dl.dismiss()))
    pg.locator('#study-form [data-s="repeats"]').fill("3")
    pg.locator('#study-form [data-stoml="toml"]').click()
    raw = pg.locator("#study-raw")
    expect(raw).to_have_value(re.compile(r"^repeats = 3$", re.M))
    expect(pg.locator("#study-toml > .banner.info")).to_contain_text("The form's changes, as TOML")
    save = pg.locator("#study-toml [data-stomlsave]")
    expect(save).to_be_enabled()
    self.assertEqual(asked, [])
    self.assertNotIn("repeats", self.toml("carry1"))
    save.click()
    self.sb.wait_for(lambda: self.toml("carry1").get("repeats") == 3, 20, msg="repeats saved")
    self.assertEqual(self.toml("carry1")["axes"]["n"], [1, 2])
    self.assertEqual(asked, [])

  def test_toml_to_form_keeps_the_edit(self):
    """TOML → Form with a change not saved: nothing asked, the form has it (a change of the form, not saved)."""
    f = self.sb.studies / "carry2" / "study.toml"
    before = f.read_text()
    pg = self.settings("carry2")
    asked = []
    pg.on("dialog", lambda dl: (asked.append(dl.message), dl.dismiss()))
    pg.locator('#study-form [data-stoml="toml"]').click()
    raw = pg.locator("#study-raw")
    expect(raw).to_be_visible()
    raw.fill(before.replace("n = [1, 2]", "n = [1, 2, 3]"))
    pg.locator('#study-toml [data-stoml="form"]').click()
    pg.wait_for_selector("#study-form .stabs [data-sftab]")
    self.tab(pg, "varies")
    self.assertEqual(re.split(r"[,\s]+", self.axis_values(pg).input_value().strip()), ["1", "2", "3"])
    self.assertEqual(self.changes(pg), ["axes"])
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("• not saved")
    self.assertEqual(asked, [])
    self.assertEqual(f.read_text(), before)

  def test_form_to_toml_with_script_change_asks(self):
    """Form → TOML with the job script changed: asked first, naming it (the TOML does not hold it); no: the form
    stays, the change in it."""
    pg = self.settings("carry3", "script")
    script = pg.locator('#study-form textarea[data-s="script"]')
    script.fill(script.input_value() + "echo carried\n")
    with pg.expect_event("dialog") as asked:  # (asked once the server has said what the form changes)
      pg.locator('#study-form [data-stoml="toml"]').click()
    dl = asked.value
    self.assertIn("job.sh", dl.message)
    dl.dismiss()
    expect(pg.locator("#study-form")).to_be_visible()
    expect(pg.locator("#study-raw")).to_have_count(0)
    self.assertIn("echo carried", pg.locator('#study-form textarea[data-s="script"]').input_value())
    self.assertEqual(self.changes(pg), ["script"])

  # Ctrl/Cmd+S, the head in view
  def test_ctrl_s_saves_the_form(self):
    """Ctrl+S in a field changed: the form saved (not the browser's Save page), nothing changed after it."""
    pg = self.settings("keys1", "repeats")
    downloads = []
    pg.on("download", lambda d: downloads.append(d))
    reps = pg.locator('[data-sfpanel="repeats"] [data-s="repeats"]')
    reps.fill("4")
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("• not saved")
    reps.press("Control+s")
    self.sb.wait_for(lambda: self.toml("keys1").get("repeats") == 4, 20, msg="study.toml with repeats = 4")
    self.wait_saved(pg, "f.repeats == 4")
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("")
    self.assertEqual(downloads, [])

  def test_ctrl_s_on_unchanged_form_writes_nothing(self):
    """Ctrl+S with nothing changed: 'Nothing to save', study.toml not written anew (its comments kept)."""
    f = self.sb.studies / "keys2" / "study.toml"
    pg = self.settings("keys2")
    text, mtime = f.read_text(), f.stat().st_mtime_ns
    pg.keyboard.press("Control+s")
    expect(pg.locator("#toasts .toast .tmsg")).to_have_text("Nothing to save")
    pg.wait_for_timeout(500)
    self.assertEqual(f.read_text(), text)
    self.assertEqual(f.stat().st_mtime_ns, mtime)
    self.assertIn("# a comment the TOML tab keeps", text)

  def test_ctrl_s_saves_the_toml(self):
    """Ctrl+S in the TOML tab: the file is the text typed (its comment kept); with nothing changed, nothing."""
    f = self.sb.studies / "keys3" / "study.toml"
    pg = self.settings("keys3")
    pg.locator('#study-form [data-stoml="toml"]').click()
    raw = pg.locator("#study-raw")
    expect(raw).to_be_visible()
    text = raw.input_value().replace("n = [1, 2]", "n = [4, 6]")
    raw.fill(text)
    raw.press("Control+s")
    self.sb.wait_for(lambda: f.read_text() == text, 20, msg="study.toml as typed")
    self.assertIn("# a comment the TOML tab keeps", f.read_text())
    page_modules(pg)
    pg.wait_for_function("() => shipyard.runToml && shipyard.runToml.orig.includes('n = [4, 6]')")
    expect(pg.locator("#study-toml [data-stomlsave]")).to_be_disabled()
    mtime = f.stat().st_mtime_ns
    pg.locator("#study-raw").press("Control+s")
    pg.wait_for_timeout(500)
    self.assertEqual(f.stat().st_mtime_ns, mtime)

  def test_head_stays_in_view(self):
    """Scrolled to the end of a long job script: the head's Save and the step tabs stay below the page's header; the
    Placeholders beside the form stick below them."""
    pg = self.settings("demo", "script")
    pg.locator('[data-sfpanel="script"] textarea[data-s="script"]').evaluate(
      "e => { e.value += '\\n' + Array.from({length: 80}, (_, i) => `echo ${i}`).join('\\n'); e.dispatchEvent(new Event('input', {bubbles: true})); }")
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    hdr = pg.locator("header").bounding_box()
    bottom = hdr["y"] + hdr["height"]
    pg.wait_for_function(f"() => document.querySelector('#study-form .sgrid').getBoundingClientRect().top < {bottom} - 150")  # (past it)
    for el in (pg.locator("#study-form [data-sfacts] [data-ssave]"), pg.locator('#study-form .stabs [data-sftab="script"]')):
      box = el.bounding_box()
      self.assertGreaterEqual(box["y"], bottom - 1)
      self.assertLessEqual(box["y"] + box["height"], self.viewport["height"])
    # (the Placeholders stick below it: --ehead, its height)
    pg.wait_for_function("""() => { const h = document.querySelector('#study-form > .shead');
      return h.offsetHeight > 40 && parseFloat(getComputedStyle(document.querySelector('#sf-ph')).getPropertyValue('--ehead')) === h.offsetHeight; }""")

  # a new study
  def test_new_study_opened_before_the_list(self):
    """#/runs/+new opened, or + New clicked (also from a study loading), before the first list of studies is in:
    loading, not the question where studies go; once it is in, the form has the only code and its machines, and is not
    an edit (left without a question)."""
    for hash_, click in (("#/runs/+new", False), ("#/runs", True), ("#/runs/demo", True)):
      with self.subTest(hash=hash_, click=click):
        held, hold, dialogs = [], [True], []
        pg = self.open(hash_, setup=lambda p: p.route(re.compile(r"/api/studies(\?|$)"), lambda r: held.append(r) if hold[0] else r.continue_()))
        pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        if click:
          pg.locator("#run-list [data-rnew]").click()
        view, form = pg.locator("#run-view"), pg.locator("#study-form")
        for _ in range(100):
          if held:
            break
          pg.wait_for_timeout(50)
        self.assertTrue(held)
        expect(view.locator("h3")).to_contain_text("New study")
        expect(view).to_contain_text("loading")
        expect(view.locator("#rglob")).to_have_count(0)
        expect(form).to_have_count(0)
        hold[0] = False
        for r in held:
          r.continue_()
        expect(form.locator('[data-sl="codes"][value="demo"]')).to_be_checked()
        expect(form.locator('[data-sl="targets"][value="local%default"]')).to_be_visible()
        expect(pg.locator('#run-list a[href="#/runs/demo"]')).to_be_visible()
        page_modules(pg)
        self.assertEqual(pg.evaluate("[shipyard.readStudyForm().code, shipyard.formDirty()]"), ["demo", False])
        view.locator("[data-rnew-cancel]").click()
        expect(form).to_have_count(0)
        self.assertEqual(dialogs, [])

  def test_new_study_typed_while_the_list_loads(self):
    """A new study's form typed in while the studies are loaded again (Runs clicked, then + New): what is typed, the
    focus and the caret stay when the list arrives."""
    held, hold = [], [False]
    pg = self.open("#/builds")
    pg.route(re.compile(r"/api/studies(\?|$)"), lambda r: held.append(r) if hold[0] else r.continue_())
    pg.locator("#nav-run").click()
    expect(pg.locator('#run-list a[href="#/runs/demo"]')).to_be_visible()
    pg.locator("#nav-builds").click()
    hold[0] = True
    pg.locator("#nav-run").click()
    pg.locator("#run-list [data-rnew]").click()
    title = pg.locator('#study-form [data-s="title"]')
    title.fill("Typed")
    title.evaluate("e => { e.setSelectionRange(2, 2); e.was = 1; }")
    self.assertTrue(held)
    hold[0] = False
    for r in held:
      r.continue_()
    pg.wait_for_function("() => !document.querySelector('#study-form [data-s=title]').was")  # (drawn again)
    expect(title).to_have_value("Typed")
    expect(title).to_be_focused()
    self.assertEqual(title.evaluate("e => e.selectionStart"), 2)

  def test_new_study_value_renamed_over_a_refresh(self):
    """A new study's value renamed, the list of studies fetched again while its name is half typed: the job script
    follows once the name is left."""
    pg = self.open("#/runs/+new")
    self.tab(pg, "varies")
    pg.locator('[data-sadd="axes"]').first.click()
    name = pg.locator('[data-srow="axes"] [data-r="name"]').first
    name.fill("SOLVER")
    name.press("Tab")
    expect(name).to_have_value("SOLVER")
    self.tab(pg, "script")
    script = pg.locator('textarea[data-s="script"]')
    script.fill("#!/bin/bash\necho {SOLVER}\n")
    self.tab(pg, "varies")
    name.click()
    name.press("End")
    pg.keyboard.type("_")
    with pg.expect_response(re.compile(r"/api/studies(\?|$)"), timeout=20000):  # (a poll's)
      pass
    pg.wait_for_timeout(200)
    expect(name).to_be_focused()
    pg.keyboard.type("X")
    pg.keyboard.press("Tab")
    expect(name).to_have_value("SOLVER_X")
    expect(script).to_have_value("#!/bin/bash\necho {SOLVER_X}\n")

  def test_new_study_from_the_page(self):
    """+ New: a form of a new study (Create); created, it is a numbered directory with study.toml and the job
    script, and the page goes to it."""
    pg = self.open("#/runs")
    before = {p.name for p in self.sb.studies.iterdir()}
    pg.locator("#run-list [data-rnew]").click()
    form = pg.locator("#study-form")
    expect(form.locator("h3")).to_contain_text("New study")
    create = form.locator(".row [data-ssave]").first
    expect(create).to_have_text("Create")
    expect(form.locator("#sf-location")).to_be_visible()
    form.locator('[data-s="title"]').fill("From the page")
    form.locator('[data-sl="targets"][value="local%default"]').check()
    self.tab(pg, "varies")
    form.locator('[data-sadd="axes"]').click()
    self.fill_axis(pg, form.locator('[data-srow="axes"]').last, "m", "3, 4")
    self.assertEqual(self.changes(pg), [])  # (a new study: nothing to compare with)
    create.click()
    pg.wait_for_function("() => /^#\\/runs\\/\\d+$/.test(location.hash)")
    sid = pg.evaluate("location.hash").split("/")[-1]
    self.assertNotIn(sid, before)
    d = self.sb.studies / sid
    data = self.sb.wait_for(lambda: (d / "study.toml").exists() and tomllib.loads((d / "study.toml").read_text()), 20)
    self.assertEqual(data["code"], "demo")
    self.assertEqual(data["targets"], ["local%default"])
    self.assertEqual(data["title"], "From the page")
    self.assertEqual(data["axes"]["m"], [3, 4])
    self.assertTrue((d / data["script"]).read_text().strip(), "the job script written")
    expect(pg.locator("#run-list")).to_contain_text("From the page")
    self.assertIn(sid, [s["name"] for s in self.sb.get("/api/studies")["studies"]])

  def test_new_study_without_a_machine_is_not_created(self):
    """A new study with all but a machine: refused for its machines (targets), no directory made, the form kept."""
    pg = self.open("#/runs")
    self.refusals_expected(pg)  # (Create refused)
    before = {p.name for p in self.sb.studies.iterdir()}
    pg.locator("#run-list [data-rnew]").click()
    form = pg.locator("#study-form")
    expect(form.locator("h3")).to_contain_text("New study")
    form.locator('[data-s="title"]').fill("No machine")
    self.tab(pg, "varies")
    form.locator('[data-sadd="axes"]').click()
    self.fill_axis(pg, form.locator('[data-srow="axes"]').last, "m", "3, 4")
    form.locator(".row [data-ssave]").first.click()
    expect(self.banner_err(pg)).to_be_visible()
    expect(self.banner_err(pg)).to_contain_text("targets")
    self.assertEqual({p.name for p in self.sb.studies.iterdir()}, before)
    self.assertEqual(pg.evaluate("location.hash"), "#/runs/+new")
    page_modules(pg)
    self.assertEqual(pg.evaluate("shipyard.readStudyForm().title"), "No machine")  # (the form kept, to put right)
    self.assertNotIn("No machine", [s.get("title") for s in self.sb.get("/api/studies")["studies"]])

  # job scripts of some machines
  def test_one_target_has_no_add_job_button(self):
    """With one machine there is no other to give a job script of its own: no button, no cards, no caret."""
    pg = self.settings("demo", "script")
    panel = pg.locator('[data-sfpanel="script"]')
    expect(panel.locator("[data-jadd]")).to_have_count(0)
    expect(panel.locator("[data-jcard]")).to_have_count(0)
    expect(panel.locator("a.jcaret")).to_have_count(0)
    expect(panel.locator('[data-jbody="0"]')).to_be_visible()

  def test_add_job_script_for_other_machine_and_save(self):
    """+ Job script for other machines: a card (open, its machines' list open), job script 1 gets a header; a machine
    ticked there leaves job script 1; saved, study.toml has [[job]] with it and its script in a file of its own."""
    pg = self.settings("two", "script")
    self.refusals_expected(pg)
    panel = pg.locator('[data-sfpanel="script"]')
    expect(panel.locator("a.jcaret")).to_have_count(0)
    add = panel.locator("[data-jadd]")
    expect(add).to_have_text("+ Job script for other machines")
    add.click()
    card = panel.locator('[data-jcard="1"]')
    expect(card).to_be_visible()
    expect(card.locator('[data-jbody="1"]')).to_be_visible()
    expect(card.locator('details.jpick[data-job="1"]')).to_have_attribute("open", "")
    self.assertEqual(card.locator('textarea[data-j="script"]').input_value().strip(),
                     (self.sb.studies / "two" / "job.sh").read_text().strip())  # (job script 1's to start from)
    # (job script 1: a header with its caret, closed now there are several; both machines; one it has cannot be
    # unticked there)
    expect(panel.locator('a.jcaret[data-jtoggle="0"]')).to_have_text("▸")
    expect(panel.locator('[data-jbody="0"]')).to_be_hidden()
    expect(card.locator('a.jcaret[data-jtoggle="1"]')).to_have_text("▾")
    pick0 = panel.locator('details.jpick[data-job="0"] summary')
    expect(pick0).to_contain_text("local%default")
    expect(pick0).to_contain_text("local%other")
    expect(panel.locator('[data-jm="local%default"][data-job="0"]')).to_be_disabled()
    # (saving before a machine is ticked: refused)
    self.save(pg)
    expect(self.banner_err(pg)).to_contain_text("tick the machines")
    self.assertNotIn("job", self.toml("two"))
    # (local%other to job script 2)
    card = pg.locator('[data-sfpanel="script"] [data-jcard="1"]')
    if card.locator('details.jpick[data-job="1"]').get_attribute("open") is None:
      card.locator('details.jpick[data-job="1"] summary').click()
    card.locator('[data-jm="local%other"][data-job="1"]').check()
    panel = pg.locator('[data-sfpanel="script"]')
    expect(panel.locator('details.jpick[data-job="1"] summary')).to_contain_text("local%other")
    pick0 = panel.locator('details.jpick[data-job="0"] summary')
    expect(pick0).to_contain_text("local%default")
    expect(pick0).not_to_contain_text("local%other")
    panel.locator('[data-jcard="1"] textarea[data-j="script"]').fill(OTHER_JOB)
    self.assertIn("jobs", self.changes(pg))
    self.save(pg)
    self.sb.wait_for(lambda: "job" in self.toml("two"), 20, msg="study.toml with [[job]]")
    jobs = self.toml("two")["job"]
    self.assertEqual(len(jobs), 1)
    self.assertEqual(jobs[0]["machines"], ["local%other"])
    self.assertEqual((self.sb.studies / "two" / jobs[0]["script"]).read_text(), OTHER_JOB)
    self.assertNotEqual(jobs[0]["script"], self.toml("two")["script"])
    self.wait_saved(pg, "f.jobs && f.jobs.length === 1")
    self.assertEqual(self.changes(pg), [])

  def test_several_job_scripts_start_closed_and_toggle(self):
    """With several job scripts each starts closed; its caret (or its title) opens and closes it."""
    pg = self.settings("twojobs", "script")
    panel = pg.locator('[data-sfpanel="script"]')
    expect(panel.locator("[data-jcard]")).to_have_count(1)
    for k in ("0", "1"):
      expect(panel.locator(f'[data-jbody="{k}"]')).to_be_hidden()
      expect(panel.locator(f'a.jcaret[data-jtoggle="{k}"]')).to_have_text("▸")
    expect(panel.locator('details.jpick[data-job="1"] summary')).to_contain_text("local%other")
    expect(panel.locator('details.jpick[data-job="0"] summary')).not_to_contain_text("local%other")
    caret = panel.locator('a.jcaret[data-jtoggle="1"]')
    caret.click()
    expect(panel.locator('[data-jbody="1"]')).to_be_visible()
    expect(caret).to_have_text("▾")
    expect(panel.locator('[data-jbody="0"]')).to_be_hidden()  # (the other stays as it was)
    self.assertEqual(panel.locator('[data-jcard="1"] textarea[data-j="script"]').input_value(), OTHER_JOB)
    caret.click()
    expect(panel.locator('[data-jbody="1"]')).to_be_hidden()
    expect(caret).to_have_text("▸")
    panel.locator('b.jtitle[data-jtoggle="0"]').click()  # (by its title)
    expect(panel.locator('[data-jbody="0"]')).to_be_visible()
    expect(panel.locator('a.jcaret[data-jtoggle="0"]')).to_have_text("▾")
    self.assertEqual(self.changes(pg), [])  # (opening and closing changes nothing)

  def test_field_in_closed_job_script_opens_it(self):
    """The preview's link to a field with a problem (tasks per run) in a job script that is closed opens it, the
    field focused (the other job script stays closed)."""
    pg = self.settings("twojobs", "script")
    body = pg.locator('[data-sfpanel="script"] [data-jbody="0"]')
    caret = pg.locator('[data-sfpanel="script"] a.jcaret[data-jtoggle="0"]')
    # (tasks per run wrong in both job scripts: no run without the problem, the preview says it, with the link)
    caret2 = pg.locator('[data-sfpanel="script"] a.jcaret[data-jtoggle="1"]')
    caret2.click()
    pg.locator('[data-jcard="1"] [data-j="tasks"]').fill("abc")
    caret2.click()
    expect(pg.locator('[data-sfpanel="script"] [data-jbody="1"]')).to_be_hidden()
    caret.click()
    expect(body).to_be_visible()
    field = pg.locator('#study-form [data-s="tasks"]')
    field.fill("abc")
    expect(field).to_have_class(FERR)
    caret.click()
    expect(body).to_be_hidden()
    self.tab(pg, "preview")
    link = pg.locator("#sf-preview a", has_text=re.compile("^tasks per run$")).first
    expect(link).to_be_visible()
    link.click()
    expect(pg.locator('.stabs [data-sftab="script"]')).to_have_class(ON)
    expect(body).to_be_visible()
    expect(caret).to_have_text("▾")
    expect(field).to_be_focused()
    expect(pg.locator('[data-sfpanel="script"] [data-jbody="1"]')).to_be_hidden()  # (only the one with the field)

  # a problem of one of several job scripts: named, its link, its marks
  def selected(self, field):
    return field.evaluate("e => e.value.slice(e.selectionStart, e.selectionEnd)")

  def test_problem_of_a_job_script_from_the_runs_page(self):
    """The problem of job script 2 on the Runs tab names it; its link opens that one, its line there selected (the
    unknown name in it), and only it is marked."""
    pg = self.open("#/runs/jobline/runs")
    prob = pg.locator("#run-view td .bad", has_text="nosuch").first
    expect(prob).to_contain_text("the job script for local%other, line 2: ")
    prob.locator("a.errgo").click()
    card = pg.locator('#study-form [data-jcard="1"] textarea[data-j="script"]')
    expect(card).to_be_focused()
    self.assertEqual(self.selected(card), "nosuch")
    expect(card).to_have_class(FERR)
    expect(pg.locator('#study-form textarea[data-s="script"]')).not_to_have_class(FERR)
    expect(pg.locator('#study-form .stabs [data-sftab="script"]')).to_have_class(HASERR)
    expect(pg.locator('#study-form [data-jbody="0"]')).to_be_hidden()

  def test_tasks_per_run_from_the_runs_page(self):
    """'tasks per run' of a problem on the Runs tab: Settings, Job script, the field focused; of several job scripts
    the one it is of."""
    for study, css, other in (("onetasks", '[data-s="tasks"]', None), ("jobtasks", '[data-jcard="1"] [data-j="tasks"]', '[data-s="tasks"]')):
      with self.subTest(study):
        pg = self.open(f"#/runs/{study}/runs")
        pg.locator("#run-view td .bad a", has_text=re.compile("^tasks per run$")).first.click()
        expect(pg.locator('#study-form .stabs [data-sftab="script"]')).to_have_class(ON)
        field = pg.locator(f"#study-form {css}")
        expect(field).to_be_focused()
        expect(field).to_have_class(FERR)
        if other:
          expect(pg.locator(f"#study-form {other}")).not_to_have_class(FERR)

  def test_problem_of_a_job_script_in_the_form(self):
    """Typed into job script 2 (and, after, script 1): the preview's problem names it, its mark and link are its own."""
    pg = self.settings("jobedit", "script")
    one, two = pg.locator('#study-form textarea[data-s="script"]'), pg.locator('[data-jcard="1"] textarea[data-j="script"]')
    put = "(e, [a, b]) => { e.value = e.value.replace(a, b); e.dispatchEvent(new Event('input', {bubbles: true})); }"
    two.evaluate(put, ["--nodes=1", "--nodes={nodes}"])
    expect(two).to_have_class(FERR)
    expect(one).not_to_have_class(FERR)
    expect(pg.locator('[data-jcard="1"] .fielderr[data-fmark]')).to_contain_text("the job script for local%other, line 2: {nodes}")
    self.tab(pg, "preview")
    pg.locator("#sf-preview a.errgo").first.click()
    expect(two).to_be_focused()
    self.assertEqual(self.selected(two), "#SBATCH --nodes={nodes}")
    two.evaluate(put, ["--nodes={nodes}", "--nodes=1"])
    expect(two).not_to_have_class(FERR)
    one.evaluate(put, ["--nodes=1", "--nodes={nodes}"])
    expect(one).to_have_class(FERR)
    expect(two).not_to_have_class(FERR)
    self.tab(pg, "preview")
    expect(pg.locator("#sf-preview a.errgo").first).to_contain_text("job script for local%default, line 2")

  def test_machine_of_the_job_script_previewed(self):
    """Preview of a study on two machines: which one's job script is shown is seen; another chosen, its own is."""
    pg = self.settings("twojobs", "preview")
    ms = pg.locator("#sf-preview .xhead .segs a")
    expect(ms).to_have_count(2)
    shown, other = pg.locator("#sf-preview .xhead .segs a.on"), ms.nth(1)
    expect(shown).to_have_text("local%default")
    back = "e => getComputedStyle(e).backgroundColor"
    self.assertNotEqual(shown.evaluate(back), other.evaluate(back))
    other.click()
    expect(shown).to_have_text("local%other")
    expect(pg.locator("#sf-preview pre.jobscript")).to_contain_text("# for local%other")

  def test_empty_job_script_refused_by_save(self):
    """Save of an empty job script 2: refused, its link goes to that one."""
    pg = self.settings("jobempty", "script")
    self.refusals_expected(pg)
    two = pg.locator('[data-jcard="1"] textarea[data-j="script"]')
    two.evaluate("e => { e.value = ''; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    self.save(pg)
    expect(self.banner_err(pg)).to_contain_text("the job script for local%other: what each run runs")
    self.banner_err(pg).locator("a.errgo").click()
    expect(two).to_be_focused()

  def test_job_script_stays_open_on_save(self):
    """Ctrl+S within job script 2: saved, it stays open, the caret there, what is typed next goes in."""
    pg = self.settings("jobsave", "script")
    two = pg.locator('[data-jcard="1"] textarea[data-j="script"]')
    if two.is_hidden():
      pg.locator('.jcaret[data-jtoggle="1"]').click()
    two.click()
    pg.keyboard.press("Control+End")
    pg.keyboard.type("# a")
    pg.keyboard.press("Control+s")
    expect(pg.locator("#toasts .tmsg")).to_have_text("Saved")
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("")
    expect(two).to_be_focused()
    pg.keyboard.type("b")
    self.assertTrue(two.input_value().rstrip().endswith("# ab"), two.input_value())

  def test_unknown_name_in_an_expression_is_selected(self):
    """{min(n, nosuch)} of an input file: the link selects the name in it (not ${nosuch}, {{nosuch}})."""
    pg = self.settings("inexpr", "preview")
    pg.locator("#sf-preview a.errgo").first.click()
    area = pg.locator('#study-form [data-srow="files"] [data-r="text"]')
    expect(area).to_be_focused()
    self.assertEqual(self.selected(area), "nosuch")
    self.assertEqual(area.evaluate("e => e.value.slice(0, e.selectionStart)").split("\n")[-1], "b = ${nosuch} {{nosuch}} {min(n, ")

  def test_programs_error_links_to_its_field(self):
    """Programs in the build, with no run without a problem: 'tasks per run' is a link there too, no asterisks."""
    pg = self.settings("onetasks", "script")
    self.refusals_expected(pg)
    pg.locator("[data-sprogs]").click()
    err = pg.locator("#sf-progs .banner.err")
    expect(err).to_contain_text("tasks per run ({n} / 4)")
    expect(err).not_to_contain_text("*")
    err.locator("a", has_text="tasks per run").click()
    expect(pg.locator('#study-form [data-s="tasks"]')).to_be_focused()

  def test_untick_machine_gives_it_back_to_job_script_1(self):
    """A machine unticked in the job script that has it goes back to job script 1 (not saved: the form changed)."""
    pg = self.settings("twojobs", "script")
    panel = pg.locator('[data-sfpanel="script"]')
    panel.locator('details.jpick[data-job="1"] summary').click()
    box = panel.locator('[data-jm="local%other"][data-job="1"]')
    expect(box).to_be_checked()
    box.uncheck()
    expect(panel.locator('details.jpick[data-job="0"] summary')).to_contain_text("local%other")
    expect(panel.locator('details.jpick[data-job="1"] summary')).not_to_contain_text("local%other")
    self.assertEqual(self.changes(pg), ["jobs"])
    page_modules(pg)
    self.assertEqual(pg.evaluate("shipyard.readStudyForm().jobs.map(j => j.machines)"), [[]])
    self.assertEqual(self.toml("twojobs")["job"][0]["machines"], ["local%other"])

  def test_remove_job_script(self):
    """✕ Remove of a job script that differs from job script 1 asks first (no: it stays); removed, the one left is
    open with no caret; saved, study.toml has no [[job]] and its file is gone."""
    d = self.sb.studies / "rmjobs"
    pg = self.settings("rmjobs", "script")
    panel = pg.locator('[data-sfpanel="script"]')
    rm = panel.locator('[data-jdel="1"]')
    pg.once("dialog", lambda dl: dl.dismiss())
    rm.click()
    expect(panel.locator('[data-jcard="1"]')).to_have_count(1)
    self.assertEqual(self.changes(pg), [])
    pg.once("dialog", lambda dl: dl.accept())
    rm.click()
    expect(panel.locator("[data-jcard]")).to_have_count(0)
    expect(panel.locator("a.jcaret")).to_have_count(0)
    expect(panel.locator('[data-jbody="0"]')).to_be_visible()
    self.assertEqual(self.changes(pg), ["jobs"])
    self.save(pg)
    self.sb.wait_for(lambda: "job" not in self.toml("rmjobs"), 20, msg="study.toml without [[job]]")
    self.assertFalse((d / "job.other.sh").exists())
    self.assertTrue((d / "job.sh").exists())
    self.wait_saved(pg, "f.jobs && f.jobs.length === 0")
    self.assertEqual(self.changes(pg), [])


  def test_remove_axis_and_save(self):
    """An axis removed (its row's Remove): the varies tab changed; saved, study.toml has the other axis only."""
    pg = self.settings("rmaxis", "varies")
    rows = pg.locator('[data-srow="axes"]')
    expect(rows).to_have_count(2)
    self.assertEqual(rows.nth(1).locator('[data-r="name"]').input_value(), "k")
    rows.nth(1).locator('[data-srm="axes"]').click()
    expect(rows).to_have_count(1)
    expect(rows.first.locator('[data-r="name"]')).to_have_value("n")
    self.assertEqual(self.changes(pg), ["axes"])
    expect(pg.locator('.stabs [data-sftab="varies"] .chg')).to_be_visible()
    self.save(pg)
    self.sb.wait_for(lambda: "k" not in self.toml("rmaxis")["axes"], 20, msg="study.toml without the axis k")
    self.assertEqual(self.toml("rmaxis")["axes"], {"n": [1, 2]})
    self.wait_saved(pg, "f.axes && f.axes.length === 1")
    self.assertEqual(self.changes(pg), [])

  def test_leaving_unsaved_changes_asks_first(self):
    """Another tab of the study with changes not saved: asked first (no: the form stays, the change in it; yes: left,
    the file untouched). A field changed and put back as it was is no change: nothing asked."""
    pg = self.settings("leave", "varies")
    before = (self.sb.studies / "leave" / "study.toml").read_text()
    asked = []
    answer = {"accept": False}
    def on_dialog(dl):
      asked.append(dl.message)
      dl.accept() if answer["accept"] else dl.dismiss()
    pg.on("dialog", on_dialog)
    runs_tab = pg.locator('#run-view [data-rtab="runs"]')
    vals = self.axis_values(pg)
    vals.fill("1, 2, 9")
    runs_tab.click()
    self.sb.wait_for(lambda: asked, 10, every=0.05, msg="a confirmation asked")
    expect(pg.locator('#run-view [data-rtab="settings"]')).to_have_class(ON)
    expect(self.axis_values(pg)).to_have_value("1, 2, 9")
    self.assertEqual(self.changes(pg), ["axes"])
    answer["accept"] = True
    runs_tab.click()
    expect(runs_tab).to_have_class(ON)
    expect(pg.locator("#study-form")).to_have_count(0)
    self.assertEqual(len(asked), 2)
    self.assertEqual((self.sb.studies / "leave" / "study.toml").read_text(), before)
    # (back in the form: as saved; changed and put back: nothing asked on leaving)
    pg.locator('#run-view [data-rtab="settings"]').click()
    pg.wait_for_selector("#study-form .stabs [data-sftab]")
    page_modules(pg)  # (loaded anew: not the form of before, drawn meanwhile)
    pg.wait_for_function("() => { const a = shipyard.app; return !!(a.runForm && a.runFormFor === a.runSel && a.runFormInfo.base); }")
    self.tab(pg, "varies")
    vals = self.axis_values(pg)
    self.assertEqual(re.split(r"[,\s]+", vals.input_value().strip()), ["1", "2"])
    original = vals.input_value()
    vals.fill("1, 2, 9")
    vals.fill(original)
    self.assertEqual(self.changes(pg), [])
    runs_tab.click()
    expect(runs_tab).to_have_class(ON)
    self.assertEqual(len(asked), 2, asked)

  def test_leaving_by_a_link_refused_keeps_the_entries(self):
    """The Builds link with changes not saved, refused: the study's form as it was, the same URL and entries (no entry
    for the link); Back and Forward go where they went; the link once nothing is left unsaved: Builds."""
    pg = self.open("#/runs")
    page_modules(pg)
    pg.evaluate("location.hash = '#/runs/back/runs'")
    pg.locator('[data-rtab="settings"]').first.click()
    pg.wait_for_selector("#study-form .stabs [data-sftab]")
    self.tab(pg, "varies")
    self.axis_values(pg).fill("1, 2, 9")
    here = pg.evaluate("[location.hash, history.length]")
    self.assertEqual(here[0], "#/runs/back/settings/varies")
    asked, answer = [], {"accept": False}
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if answer["accept"] else d.dismiss()))
    pg.locator("#nav-builds").click()
    self.sb.wait_for(lambda: asked, 10, every=0.05, msg="a confirmation asked")
    pg.wait_for_function("() => !shipyard.app.undoing && location.hash === shipyard.app.lastHash")
    self.assertEqual(pg.evaluate("[location.hash, history.length]"), here)
    expect(pg.locator("#v-run")).to_be_visible()
    expect(self.axis_values(pg)).to_have_value("1, 2, 9")
    answer["accept"] = True
    pg.evaluate("history.back()")
    pg.wait_for_function("() => location.hash === '#/runs'")
    expect(pg.locator("#study-form")).to_have_count(0)
    pg.evaluate("history.forward()")
    pg.wait_for_function("() => location.hash === '#/runs/back/settings/varies'")
    pg.wait_for_function("() => location.hash === shipyard.app.lastHash")
    expect(pg.locator('#study-form .stabs [data-sftab="varies"]')).to_have_class(ON)  # (the step it was on)
    pg.locator("#nav-builds").click()
    expect(pg.locator("#v-builds")).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), "#/builds")
    self.assertEqual(len(asked), 2, asked)

  def test_remove_unchanged_job_script_asks_nothing(self):
    """A job script just added (job script 1's text) removed: nothing asked, the form as saved again."""
    pg = self.settings("addrm", "script")
    asked = []
    pg.on("dialog", lambda dl: (asked.append(dl.message), dl.dismiss()))
    panel = pg.locator('[data-sfpanel="script"]')
    panel.locator("[data-jadd]").click()
    expect(panel.locator('[data-jcard="1"]')).to_be_visible()
    self.assertEqual(self.changes(pg), ["jobs"])
    panel.locator('[data-jdel="1"]').click()
    expect(panel.locator("[data-jcard]")).to_have_count(0)
    expect(panel.locator("a.jcaret")).to_have_count(0)
    expect(panel.locator('[data-jbody="0"]')).to_be_visible()
    self.assertEqual(asked, [])
    self.assertEqual(self.changes(pg), [])
    self.assertNotIn("job", self.toml("addrm"))

  # a change that draws the form anew (a value renamed …): what is typed next goes where the focus went
  def test_rename_then_tab_keeps_typing(self):
    pg = self.settings("focus1", "varies")
    row = pg.locator('[data-srow="axes"]').first
    row.locator('[data-r="name"]').click()
    pg.keyboard.press("End")
    pg.keyboard.type("x")
    pg.keyboard.press("Tab")
    self.assertEqual(pg.evaluate("document.activeElement.dataset.r"), "values")
    pg.keyboard.press("End")  # (Tab selected it all: End keeps it)
    pg.keyboard.type(", 9")
    expect(row.locator('[data-r="name"]')).to_have_value("nx")
    expect(row.locator('[data-r="values"]')).to_have_value("1, 2, 9")
    self.assertIn("{nx}", pg.locator('textarea[data-s="script"]').input_value())  # (the rename followed)

  def test_rename_then_click_keeps_typing(self):
    pg = self.settings("focus2", "varies")
    row = pg.locator('[data-srow="axes"]').first
    row.locator('[data-r="name"]').click()
    pg.keyboard.press("End")
    pg.keyboard.type("x")
    row.locator('[data-r="values"]').click()
    pg.keyboard.type(", 7")
    vals = row.locator('[data-r="values"]')
    expect(vals).to_have_value(re.compile(r", 7$"))
    self.assertTrue(vals.input_value().startswith("1"), vals.input_value())
    expect(row.locator('[data-r="name"]')).to_have_value("nx")

  def test_output_rename_then_tab(self):
    pg = self.settings("focus3", "outputs")
    pg.locator('[data-sadd="outputs"]').click()
    row = pg.locator('[data-srow="outputs"]').last
    expect(row.locator('[data-r="name"]')).to_be_focused()
    pg.keyboard.type("times")
    pg.keyboard.press("Tab")
    pg.keyboard.type("out/t.txt")
    path = pg.locator('[data-srow="outputs"]').last.locator('[data-r="path"]')
    expect(path).to_have_value("out/t.txt")
    expect(path).to_be_focused()
    expect(row.locator('[data-r="name"]')).to_have_value("times")

  def test_chip_after_redraw_inserts(self):
    """The job script clicked, the form drawn anew (a value in one run, a value renamed): a placeholder chip still
    writes into the job script (not: copied, the field it knew gone)."""
    pg = self.settings("focus4", "script")
    script = pg.locator('textarea[data-s="script"]')
    script.click()
    pg.keyboard.press("Control+End")
    self.tab(pg, "varies")
    one = pg.locator('[data-srow="axes"] [data-r="one_run"]').first
    one.check()
    expect(pg.locator('[data-srow="axes"] label.onerun.on')).to_have_count(1)  # (drawn anew)
    self.tab(pg, "script")
    before = pg.locator('textarea[data-s="script"]').input_value()
    chip = pg.locator('#sf-ph [data-ph="n"]').first
    chip.click()
    expect(pg.locator('textarea[data-s="script"]')).to_have_value(before + "{n}")
    expect(pg.locator("#toasts")).not_to_contain_text("copied")

  # long help, folded
  def test_job_script_help_folded(self):
    """The Job script's help: its first sentence, the rest folded (more…), so the editor starts high up; opened, it
    stays open (another tab and back, the page loaded again: kept in this browser)."""
    pg = self.settings("demo", "script")
    panel = pg.locator('[data-sfpanel="script"]')
    help_ = panel.locator(".step > .help")
    expect(help_).to_contain_text("The script of one run")
    expect(help_.locator("ul")).to_be_hidden()
    self.assertLess(help_.bounding_box()["height"], 90)
    self.assertLess(panel.locator('.ced:has(textarea[data-s="script"])').bounding_box()["y"], 560)
    panel.locator('details[data-help="script"] > summary').click()
    expect(help_.locator("ul")).to_be_visible()
    pg.wait_for_function("() => (localStorage.getItem('shipyard.helpOpen') || '').includes('script')")
    self.tab(pg, "repeats")
    self.tab(pg, "script")
    expect(panel.locator('details[data-help="script"]')).to_have_attribute("open", "")
    pg.reload()
    pg.wait_for_selector("html[data-ready]", state="attached")
    if not pg.locator("#study-form").count():
      pg.locator('[data-rtab="settings"]').first.click()
    pg.wait_for_selector("#study-form .stabs [data-sftab]")
    self.tab(pg, "script")
    expect(pg.locator('[data-sfpanel="script"] .step > .help ul')).to_be_visible()
    self.assertEqual(pg.evaluate("JSON.parse(localStorage.getItem('shipyard.helpOpen'))"), ["script"])

  def test_placeholder_chips_before_syntax(self):
    """The Placeholders panel: its chips first, then the syntax notes, folded."""
    pg = self.settings("demo", "script")
    expect(pg.locator("#sf-ph .phc").first).to_be_visible()
    syntax = pg.locator('#sf-ph details[data-help="ph"]')
    expect(syntax).to_have_count(1)
    self.assertTrue(pg.evaluate("""() => { const c = document.querySelector('#sf-ph .phc'), d = document.querySelector('#sf-ph details[data-help="ph"]');
      return !!(c.compareDocumentPosition(d) & Node.DOCUMENT_POSITION_FOLLOWING); }"""))
    self.assertIsNone(syntax.get_attribute("open"))
    expect(syntax.locator("ul")).to_be_hidden()

  def test_summary_changes_name_every_change(self):
    """Summary → Changes: a label and readable text for a computed value, tasks per run and the shared directory."""
    pg = self.settings("sumch", "varies")
    self.refusals_expected(pg)  # (tasks per run that do not read: the preview refuses them)
    pg.locator('[data-sadd="computed"]').click()
    row = pg.locator('[data-srow="computed"]').last
    row.locator('[data-r="name"]').fill("v")
    row.locator('[data-r="expr"]').fill("n * 2")
    row.locator('[data-r="expr"]').blur()
    self.tab(pg, "script")
    pg.locator('[data-s="tasks"]').fill("abc +")
    self.tab(pg, "repeats")
    pg.locator('[data-s="shared.scope"]').select_option("target")
    self.tab(pg, "summary")
    ch = pg.locator("#sf-summary")
    expect(ch).to_contain_text("computed values")
    text = ch.inner_text()
    self.assertNotIn("undefined", text)
    self.assertNotIn("[object Object]", text)
    for x in ("v = n * 2", "tasks per run", "the points of a machine", "shared directory"):
      self.assertIn(x, text)

  def test_every_form_key_reads(self):
    """Every key of the form has a label, and its change reads: no 'undefined', no '[object Object]' (an object, a
    list of objects, a boolean); a key without a branch of its own shows as JSON."""
    pg = self.settings("sumch")
    page_modules(pg)
    out = pg.evaluate("""() => {
      const FORM_TAB = shipyard.FORM_TAB, LABELS = shipyard.LABELS, changeHtml = shipyard.changeHtml;
      const job = (m, more) => ({machines: [m], script: '#!/bin/bash', tasks: '', profile: {tool: ''}, ...more});
      const S = {  // (before, after: the shapes of normForm)
        codes: [['demo'], ['demo', 'x']], targets: [['local%default'], ['local%other']], variants: [['default'], ['default', 'x']],
        variants_of: [{demo: ['default']}, {demo: ['default', 'x']}], run_groups: ['[]', '[["demo:default","demo:x"]]'],
        scaling: [{kind: ''}, {kind: 'strong', over: 'nodes', counts: '1 2', size: '8'}],
        profile: [{tool: ''}, {tool: 'perf', command: '', setup: ''}],
        axes: [[{name: 'n', values: '1, 2', zip: '', about: ''}], [{name: 'n', values: '1, 3', zip: '', about: ''}]],
        computed: [[{name: 'a', expr: '1', about: ''}], [{name: 'a', expr: '2', about: ''}, {name: 'b', expr: 'a', about: ''}]],
        files: [[{name: 'in', text: 'a', fill: true}], [{name: 'in', text: 'b', fill: false}]],
        outputs: [[], [{name: 'o', path: 'o.txt', about: '', keep: true}]],
        never: [[], [{machine: 'local%default', when: 'n > 1', why: 'QOS'}, {machine: '', when: 'n == 2', why: ''}]],
        extract: [[], [{name: 't', file: 'stdout', how: 'regex', regex: 't=(\\S+)', match: 'last'}]],
        keep_std: [{stdout: true, stderr: true}, {stdout: false, stderr: false}],
        shared: [{scope: 'point', per_build: true}, {scope: 'study', per_build: false}],
        one_script: [false, true],
        build: [{}, {demo: {ref: 'main', markers: [{file: 'a.h', marker: '@N@', text: '{n}'}], scripts: [{src: 'here', lang: 'shell', file: '', args: '', text: 'echo', values: ['n']}], cmake_args: ['-DN={n}'], make_args: []}}],
        steps: [[{name: 'a', time: '5', code: '', tasks: '', file: '', script: 'x', outputs: [], machines: []}],
                [{name: 'a', time: '6', code: 'demo', tasks: '', file: '', script: 'y', outputs: [{name: 'o', path: 'o', when: '', about: '', keep: true}], machines: [{machines: ['local'], tasks: '', script: 'z'}]},
                 {name: 'b', time: '5', code: '', tasks: '', file: 's.sh', script: 'x', outputs: [], machines: []}]],
        machine_rows: [[], [{machines: ['local'], job_time: '01:00:00', tasks: '', sbatch: '--x', setup: ''}]],
        jobs: [[job('local%default'), job('local%other')], [job('local%default', {machines: ['local%other'], script: '#!/bin/sh', tasks: '4', profile: {tool: 'perf', command: '', setup: 'module load perf'}}), job('local%other', {script: 'x'}), job('local%default')]],
      };
      const rows = Object.keys(FORM_TAB).flatMap(k => (S[k] ? [S[k], [...S[k]].reverse()] : [['', 'x'], ['x', 'y']]).map(([a, b]) => [k, changeHtml([k, a, b])]));
      for (const [a, b] of [[{a: 1}, [{name: 'a', expr: '1'}]], [true, 'x']]) rows.push(['other', changeHtml(['other', a, b])]);
      return {missing: Object.keys(FORM_TAB).filter(k => !LABELS[k]), rows, other: rows.filter(r => r[0] === 'other').map(r => r[1])};
    }""")
    self.assertEqual(out["missing"], [])
    for k, h in out["rows"]:
      self.assertNotIn("undefined", h, k)
      self.assertNotIn("[object Object]", h, k)
    self.assertIn("{&quot;a&quot;:1}", out["other"][0])  # (JSON)
    self.assertIn("on → <code>x</code>", out["other"][1])
    jobs = next(h for k, h in out["rows"] if k == "jobs")
    for x in ("job script 2", "+ local%other", "− local%default", "tasks", "profiling", "job script 3", "added job script 4"):
      self.assertIn(x, re.sub(r"<[^>]+>", "", jobs))

  def test_delete_study(self):
    """Delete in the form asks first (no: nothing removed); yes: the study's directory gone, the page at the studies,
    the study no longer listed. Its preview asked, not answered yet: deleted once it is (asked of a study deleted: 404).
    Its plan asked, not answered yet: the same. Deleted, its answer late: the study not asked for meanwhile (a poll of it
    then: 404, failed now and then)."""
    d, held = self.sb.studies / "gone", []
    pg = self.open("#/runs/gone/runs", setup=lambda pg: pg.route("**/api/studies/preview", lambda r: held.append(r)))
    pg.locator('[data-rtab="settings"]').first.click()
    pg.wait_for_selector("#study-form .stabs [data-sftab]")
    delete = pg.locator("#study-form [data-sdelete]").first
    pg.once("dialog", lambda dl: dl.dismiss())
    delete.click()
    expect(pg.locator("#study-form")).to_be_visible()
    self.assertTrue((d / "study.toml").exists())
    while not held:  # (its preview asked)
      pg.wait_for_timeout(20)
    def late(r):  # (deleted, its answer held back: the page polls meanwhile)
      got = r.fetch()
      pg.wait_for_timeout(3000)
      r.fulfill(response=got)
    pg.route("**/api/study/gone/delete", late)
    plans = []
    pg.route("**/api/study/gone?**", lambda r: plans.append(r) if r.request.method == "GET" else r.fallback())
    pg.locator('#run-view [data-run="poll"]').first.click()
    while not plans:  # (its plan asked anew)
      pg.wait_for_timeout(20)
    pg.once("dialog", lambda dl: dl.accept())
    delete.click()
    pg.wait_for_timeout(500)
    self.assertTrue((d / "study.toml").exists())  # (its preview first)
    held.pop().continue_()
    pg.wait_for_timeout(1000)
    self.assertTrue((d / "study.toml").exists())  # (its plan first)
    pg.unroute("**/api/study/gone?**")
    for r in plans:
      r.continue_()
    pg.wait_for_function("() => location.hash === '#/runs'", timeout=20000)
    self.sb.wait_for(lambda: not d.exists(), 20, msg="the study's directory removed")
    expect(pg.locator('#run-list a[href="#/runs/gone"]')).to_have_count(0)
    self.assertNotIn("gone", [s["name"] for s in self.sb.get("/api/studies")["studies"]])
    self.assertTrue((self.sb.studies / "demo" / "study.toml").exists())  # (only it)


class StudyRunCountsTest(PageTest):
  """Two completed runs of demo, n=1's outdated (the job script changed since): the list of studies and the study's
  header count them the same, the outdated one apart."""

  @classmethod
  def prepare(cls, sb):
    with sb.patched_env():
      y = sb.yard()
      sb.add_run(y, "demo", "n=1")
      job = sb.studies / "demo" / "job.sh"
      job.write_text(job.read_text() + "echo changed\n")
      sb.add_run(y, "demo", "n=2")
      y.db.close()

  def test_list_and_header_agree(self):
    pg = self.open("#/runs/demo/runs")
    head = pg.locator("#run-view .detail .row:has(h3) .chips.counts .badge")
    expect(head).to_have_text(["1 completed", "1 outdated", "1 to run"])
    expect(pg.locator('#run-list a[href="#/runs/demo"] .chips.counts .badge')).to_have_text(["1 completed", "1 outdated", "1 to run"])
    expect(head.nth(1)).to_have_class(re.compile(r"\bs-stale\b"))


class StudyFormTitlesTest(PageTest):
  """The machine local titled Box, the code demo titled 'Demo app': the studies, a study's header, its runs and the
  form show the titles; the study.toml keeps the ids."""

  @classmethod
  def prepare(cls, sb):
    sb.set_title("machines", "local", "Box")
    sb.set_title("codes", "demo", "Demo app")

  settings, tab, toml, save, wait_saved = (StudyFormTest.settings, StudyFormTest.tab, StudyFormTest.toml, StudyFormTest.save,
                                           StudyFormTest.wait_saved)

  def test_list_header_and_runs_by_title(self):
    pg = self.open("#/runs/demo")
    item = pg.locator('#run-list a[href="#/runs/demo"]')
    expect(item.locator("> .meta")).to_have_text("Demo app · 1 machine")
    expect(item).to_have_attribute("title", re.compile(r"codes: Demo app\nmachines: Box%default\n"))
    view = pg.locator("#run-view .detail")
    expect(view.locator("#ov details.about")).to_contain_text("Demo app · targets Box%default")
    view.locator('[data-rtab="runs"]').click()
    expect(view.locator("table.runs th.mh")).to_have_text("Box")  # (the machine over its environment, by its title)
    expect(view.locator("table.runs th.eh")).to_have_attribute("title", re.compile(r"^Box%default(\n|$)"))
    view.locator('[data-rtab="builds"]').click()
    expect(view.locator("table.runs td").nth(1)).to_have_text("Box%default")

  def test_where_by_title_saved_by_id(self):
    """The targets check reads Box%default (its value the id), the code's Demo app; saved: the ids."""
    pg = self.settings("demo", "where")
    t = pg.locator('[data-sl="targets"][value="local%default"]')
    expect(t).to_be_checked()
    expect(t.locator("xpath=..")).to_have_text("Box%default")
    expect(pg.locator('[data-sl="codes"][value="demo"]').locator("xpath=..")).to_have_text("Demo app")
    pg.locator('#study-form [data-s="title"]').fill("Titled")
    self.save(pg)
    self.wait_saved(pg, "f.title === 'Titled'")
    data = self.toml("demo")
    self.assertEqual((data["code"], data["targets"], data["title"]), ("demo", ["local%default"], "Titled"))

  def test_summary_and_preview_by_title(self):
    """The Summary's program and machines, the Preview's layers (the machine's, its environment's, the code's)."""
    pg = self.settings("demo", "summary")
    summary = pg.locator('[data-sfpanel="summary"]')
    expect(summary).to_contain_text("Demo app, variant")
    expect(summary.locator("tr", has=pg.locator('a[data-sftab="where"]', has_text="machines"))).to_contain_text("Box%default")
    self.tab(pg, "preview")
    pv = pg.locator("#sf-preview")
    for name in ("machine Box", "environment Box%default", "code Demo app"):
      expect(pv.locator("table.xtab b", has_text=name).first).to_be_visible()


class TwoCodesTest(PageTest):
  """Two codes (demo, other): + New chooses none (not the first by name); Summary says a code is missing, the machines
  row to choose one first, no preview asked for; demo ticked: the example job script of one code."""
  study = False
  tab = StudyFormTest.tab

  @classmethod
  def prepare(cls, sb):
    sb.write("codes/other.toml", (sb.cfg_dir / "codes/demo.toml").read_text().replace("[codes.demo]", "[codes.other]"))

  def test_no_code_chosen(self):
    sent = []
    pg = self.open("#/runs", wait="#v-run:not([hidden])")
    pg.on("request", lambda r: re.search(r"/api/studies/(preview|builds)$", r.url) and sent.append(r.url))
    pg.locator("#run-list [data-rnew]").click()
    form = pg.locator("#study-form")
    expect(form.locator('[data-sl="codes"]')).to_have_count(2)
    expect(form.locator('[data-sl="codes"]:checked')).to_have_count(0)
    expect(form.locator('[data-sfpanel="where"]')).to_contain_text("choose a code first")
    self.tab(pg, "summary")
    expect(form.locator('[data-sfpanel="summary"] .banner.err')).to_contain_text("a code")
    self.tab(pg, "preview")
    expect(pg.locator("#sf-preview")).to_contain_text("Shown as soon as the form gives a run")
    self.tab(pg, "script")
    self.tab(pg, "build")
    expect(pg.locator("#sf-builds")).to_contain_text("no runs yet (choose a code and machines)")
    pg.wait_for_timeout(300)
    self.assertEqual(sent, [])
    self.tab(pg, "where")
    form.locator('[data-sl="codes"][value="demo"]').check()
    expect(form.locator('[data-sl="targets"][value="local%default"]')).to_be_visible()
    self.tab(pg, "script")
    expect(pg.locator('[data-sfpanel="script"] textarea[data-s="script"]')).to_have_value(re.compile(r"\{env\}[\s\S]*\{launcher\} \{prefix\}/bin/PROGRAM"))
    self.tab(pg, "build")  # (a code, no machine: still none to ask for)
    expect(pg.locator("#sf-builds")).to_contain_text("no runs yet")
    self.assertEqual(sent, [])
    self.tab(pg, "where")
    form.locator('[data-sl="targets"][value="local%default"]').check()
    self.tab(pg, "build")
    expect(pg.locator("#sf-builds table.runs")).to_contain_text("never built")

  def test_only_code_left(self):
    """No code chosen of two, a title typed; one removed from the configuration: the next list gives the form the only
    code left, the title, its focus and caret as they are; the form not edited stays so."""
    other = self.sb.cfg_dir / "codes/other.toml"
    self.addCleanup(other.write_text, other.read_text())
    typed, clean = (self.open("#/runs/+new") for _ in range(2))
    for pg in (typed, clean):
      expect(pg.locator('#study-form [data-sl="codes"]')).to_have_count(2)
      page_modules(pg)
    title = typed.locator('#study-form [data-s="title"]')
    title.fill("Typed")
    title.evaluate("e => e.setSelectionRange(2, 2)")
    other.unlink()
    for pg, dirty in ((typed, True), (clean, False)):
      code = pg.locator('#study-form [data-sl="codes"]')
      expect(code).to_have_count(1, timeout=20000)
      expect(code).to_be_checked()
      expect(pg.locator('#study-form [data-sl="targets"][value="local%default"]')).to_be_visible()
      self.assertEqual(pg.evaluate("shipyard.formDirty()"), dirty)
    expect(title).to_have_value("Typed")
    expect(title).to_be_focused()
    self.assertEqual(title.evaluate("e => e.selectionStart"), 2)


GROUP_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
# shipyard: for demo
(
{demo.env}
{launcher} {demo.prefix}/bin/demo --n {n}
)
# shipyard: end
"""


class UnitsTest(PageTest):
  """A job script of its own for demo's build alone (opt) and for run group 1 (default + dbg): the placeholders' values
  and the preview are of a run of the one shown."""
  study = False
  tab, settings = StudyFormTest.tab, StudyFormTest.settings

  @classmethod
  def prepare(cls, sb):
    sb.write("codes/demo.toml", (sb.cfg_dir / "codes/demo.toml").read_text() + "[codes.demo.variants.dbg]\n[codes.demo.variants.opt]\n")
    d = sb.add_study("units", """\
      name = "units"
      code = "demo"
      variant = ["default", "dbg", "opt"]
      targets = ["local%default"]
      run_groups = [{ builds = ["demo:default", "demo:dbg"], script = "group.sh" }]
      script = "job.sh"

      [axes]
      n = [1, 2]
      """)
    (d / "group.sh").write_text(GROUP_JOB)

  def shows(self, pg, unit, env):
    """Job script: the panel's values are of unit's runs; {env} (a placeholder of theirs) has one."""
    ph = pg.locator("#sf-ph")
    expect(ph).to_contain_text(re.compile(rf"Values: of \S+ on local\S* \(the runs of {unit}\)\."))
    expect(ph.locator(f'[data-ph="{env}"] > .mono')).to_contain_text("source ")
    (self.assertIn if "group" in unit else self.assertNotIn)("run_group=", ph.inner_text())

  def test_placeholders_of_the_job_script_shown(self):
    pg = self.settings("units", "script")
    self.shows(pg, "demo", "env")  # (the first shown)
    pg.locator("[data-sfscode='group:1']").click()
    self.shows(pg, "run group 1", "demo:default.env")
    pg.locator("[data-sfscode='demo']").click()
    self.shows(pg, "demo", "env")
    expect(pg.locator('#sf-ph [data-ph="demo:default.env"]')).to_have_count(0)

  def test_preview_of_the_job_script_shown(self):
    """Preview: a run of it; another picked there stays, until Job script is opened again."""
    pg = self.settings("units", "script")
    pg.locator("[data-sfscode='group:1']").click()
    self.shows(pg, "run group 1", "demo:default.env")
    self.tab(pg, "preview")
    pick = pg.locator("#sf-pick")
    expect(pick).to_have_value(re.compile("run_group"))
    pick.select_option(index=next(i for i, t in enumerate(pick.locator("option").all_inner_texts()) if "run_group=" not in t))
    expect(pg.locator("#sf-ph")).to_contain_text("(the runs of demo)")
    expect(pick).not_to_have_value(re.compile("run_group"))
    expect(pg.locator("#sf-preview")).to_contain_text(re.compile(r" · in /\S*/runs/\S*\\@\S*\\="))  # (its directory, escaped as in a shell)
    self.tab(pg, "script")
    self.shows(pg, "run group 1", "demo:default.env")

  def test_job_script_whose_runs_have_a_problem(self):
    """Every run of demo's has one: said; shown again after the other's, the values are the other's and say so; mended:
    of its own again."""
    pg = self.settings("units", "script")
    self.shows(pg, "demo", "env")
    script, ph = pg.locator('#study-form textarea[data-s="script"]'), pg.locator("#sf-ph")
    good = script.input_value()
    script.fill(good.replace("--nodes=1", "--gpus=4").replace("{launcher}", "mpirun -n {ntasks}"))
    expect(pg.locator("#sf-preview")).to_contain_text("needs the number of tasks")
    expect(ph).to_contain_text("once the form gives a run")
    pg.locator("[data-sfscode='group:1']").click()
    self.shows(pg, "run group 1", "demo:default.env")
    pg.locator("[data-sfscode='demo']").click()
    expect(ph).to_contain_text("(the runs of run group 1: demo has none without a problem)")
    script.fill(good)
    self.shows(pg, "demo", "env")


if __name__ == "__main__":
  unittest.main()
