"""A study with a job script per code and run group: a problem of one names it (its code, its run group), its link shows
that script and selects the text, only it is marked; the machines and codes in such a message by title, as the page names
them elsewhere (the command line: the title, with [the id])."""

import re
import unittest

from tests.e2e.base import PageTest, expect
from tests.e2e.test_study_form import NoRefusals
from tests.support import DEMO_JOB

ON = re.compile(r"\bon\b")
HASERR = re.compile(r"\bhaserr\b")
FERR = re.compile(r"\bferr\b")
SCRIPT = '#study-form textarea[data-s="script"]'
MINI_JOB = DEMO_JOB.replace("bin/demo", "bin/demo --mini")
GROUP_JOB = DEMO_JOB.replace("{env}", "(\n{demo.env}").replace("{launcher} {prefix}/bin/demo --n {n}", "{launcher} {demo.prefix}/bin/demo)\n(\n{mini.env}\n{launcher} {mini.prefix}/bin/demo)")
TWO = """\
  name = "{name}"
  code = ["demo", "mini"]
  targets = ["local%default"]
  script = {{ demo = "job.demo.sbatch", mini = "job.mini.sbatch" }}
  [axes]
  n = [1]
  """
BAD = ("--nodes=1", "--nodes={max(1, nosuch)}")
PUT = "(e, [a, b]) => { e.value = e.value.replace(a, b); e.dispatchEvent(new Event('input', {bubbles: true})); }"


class ScriptOfTest(PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      jobs = 2
      run = {{ scheduler = "slurm", launch = "srun" }}
      [machines.local.envs.default]
      [machines.local.envs.other]
      """)
    demo = (sb.cfg_dir / "codes/demo.toml").read_text()
    sb.write("codes/mini.toml", demo.replace("codes.demo", "codes.mini"))
    sb.write("codes/demo.toml", demo + '[codes.demo.variants.dbg]\nbuild_type = "Debug"\n')
    sb.set_title("machines", "local", "Box")
    sb.set_title("codes", "mini", "Mini app")

    def add(name, toml=TWO, **scripts):
      d = sb.add_study(name, toml.replace("{name}", name).replace("{{", "{").replace("}}", "}"))
      for k, text in {"demo": DEMO_JOB, "mini": MINI_JOB, **scripts}.items():
        (d / f"job.{k}.sbatch").write_text(text)
    add("line", mini=MINI_JOB.replace(*BAD))
    add("edit")
    add("empty")
    add("noenv", mini=MINI_JOB.replace("{env}\n", ""))
    add("noprog", TWO.replace("code = ", 'variant = {{ demo = "dbg", mini = "default" }}\n  code = '), mini=MINI_JOB.replace("{launcher} {prefix}/bin/demo", "echo"))
    add("group", TWO.replace("code = ", 'variant = {{ demo = ["default", "dbg"], mini = "default" }}\n  code = ').replace(', mini = "job.mini.sbatch"', "").replace(
      "  [axes]", '  run_groups = [{{ builds = ["demo:default", "mini:default"], script = "job.group1.sbatch" }}]\n  [axes]'), group1=GROUP_JOB.replace(*BAD))
    add("ntasks", mini=MINI_JOB.replace("{launcher}", "mpirun -n {ntasks}").replace("--nodes=1", "--gpus=4"))
    add("jobs", TWO.replace('["local%default"]', '["local%default", "local%other"]') + '[[job]]\n  machines = ["local%other"]\n  script = "job.other.sbatch"\n',
        mini=MINI_JOB.replace(*BAD), other=DEMO_JOB)
    add("tasks", TWO.replace('["local%default"]', '["local%default", "local%other"]') + '[[job]]\n  machines = ["local%other"]\n  script = "job.other.sbatch"\n  tasks = "{n} / 4"\n',
        other=DEMO_JOB)

  def selected(self, field):
    return field.evaluate("e => e.value.slice(e.selectionStart, e.selectionEnd)")

  def settings(self, study, tab):
    pg = self.open(f"#/runs/{study}/runs")
    pg.locator('[data-rtab="settings"]').first.click()
    self.tab(pg, tab)
    return pg

  def tab(self, pg, tab):
    pg.locator(f'#study-form .stabs [data-sftab="{tab}"]').click()
    expect(pg.locator(f'[data-sfpanel="{tab}"]')).to_be_visible()

  def shown(self, pg, unit):
    """The script of the switcher: unit's, marked."""
    expect(pg.locator(SCRIPT)).to_have_attribute("data-unit", unit)
    expect(pg.locator(f'#study-form [data-sfscode="{unit}"]')).to_have_class(ON)

  def other(self, pg, unit):
    """The switcher to unit's script: it is not marked, only the tab is (the problem is another's)."""
    pg.locator(f'#study-form [data-sfscode="{unit}"]').click()
    self.shown(pg, unit)
    expect(pg.locator('#study-form .stabs [data-sftab="script"]')).to_have_class(HASERR)
    expect(pg.locator(SCRIPT)).not_to_have_class(FERR)

  def test_summary_names_them_all(self):
    """The Summary: every code of the study with its variants, what runs together, and each job script's options."""
    for study, programs, scripts in (
        ("edit", ["demo, variant default; Mini app, variant default", "a run of each"], ["of demo: --nodes=1", "of Mini app: --nodes=1"]),
        ("group", ["demo, variants dbg default; Mini app, variant default", "in one run: demo:default + Mini app:default; the others a run of each"],
         ["of demo: --nodes=1", "of run group 1: --nodes={max(1, nosuch)}"])):
      with self.subTest(study=study):
        pg = self.settings(study, "summary")
        row = lambda n: pg.locator("#sf-summary tr", has=pg.locator("th a", has_text=re.compile(f"^{n}$"))).first.locator("td")  # noqa: E731
        for text in programs:
          expect(row("programs")).to_contain_text(text)
        for text in scripts:
          expect(row("job script")).to_contain_text(text)

  def test_from_the_runs_page(self):
    """Of a code, of a run group, of a code on the machines of one of several: named by title, the link to it."""
    for study, unit, said, other in (
        ("line", "mini", "the job script of Mini app, line 2: ", "demo"),
        ("group", "group:1", "the job script of run group 1 (demo:default + Mini app:default), line 2: ", "demo"),
        ("jobs", "mini", "the job script for Box%default of Mini app, line 2: ", "demo")):
      with self.subTest(study):
        pg = self.open(f"#/runs/{study}/runs")
        prob = pg.locator("#run-view td .bad", has_text="nosuch").first
        expect(prob).to_contain_text(said)
        self.assertNotIn("local", prob.get_attribute("title"))
        prob.locator("a.errgo").click()
        self.shown(pg, unit)
        expect(pg.locator(SCRIPT)).to_be_focused()
        self.assertEqual(self.selected(pg.locator(SCRIPT)), "nosuch")
        expect(pg.locator(SCRIPT)).to_have_class(FERR)
        expect(pg.locator("#study-form .fielderr[data-fmark]").first).to_contain_text(said)
        expect(pg.locator("#study-form .ferr")).to_have_count(1)
        self.other(pg, other)

  def test_in_the_form(self):
    """Typed into the script shown, then the other shown: the preview and the Summary name it, their links go back to it."""
    pg = self.settings("edit", "script")
    self.shown(pg, "demo")
    script = pg.locator(SCRIPT)
    script.evaluate(PUT, list(BAD))
    expect(script).to_have_class(FERR)
    self.other(pg, "mini")
    for tab, box in (("preview", "#sf-preview"), ("summary", "#sf-summary")):
      with self.subTest(tab):
        self.tab(pg, tab)
        link = pg.locator(f"{box} a.errgo", has_text="job script of demo, line 2").first
        link.click()
        self.shown(pg, "demo")
        expect(script).to_be_focused()
        self.assertEqual(self.selected(script), "nosuch")
        self.other(pg, "mini")

  def test_tasks_of_a_codes_job_script(self):
    """Nothing gives its tasks: the preview (its run shown is the other code's) says whose; tasks per run is the study's:
    the link to it leaves the script shown."""
    pg = self.settings("ntasks", "preview")
    prob = pg.locator("#sf-preview .banner.err").first
    expect(prob).to_contain_text("the job script of Mini app ({ntasks}) needs the number of tasks")
    prob.locator("a", has_text=re.compile("^tasks per run$")).first.click()
    expect(pg.locator('#study-form [data-s="tasks"]')).to_be_focused()
    self.shown(pg, "demo")
    expect(pg.locator("#study-form .ferr")).to_have_count(1)

  def test_refused_by_save(self):
    """An empty script of a code: Save says whose, the link shows it."""
    pg = self.settings("empty", "script")
    pg.errors = NoRefusals(pg.errors)  # (the preview of an empty script: 400)
    pg.locator('#study-form [data-sfscode="mini"]').click()
    self.shown(pg, "mini")
    pg.locator(SCRIPT).evaluate("e => { e.value = ''; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    self.other(pg, "demo")
    self.tab(pg, "summary")
    link = pg.locator("#sf-summary a.errgo", has_text="job script of Mini app")
    expect(link).to_be_visible()
    link.click()
    self.shown(pg, "mini")
    expect(pg.locator(SCRIPT)).to_be_focused()

  def test_a_script_without_an_environment(self):
    """A problem of the whole script (the Runs page's banner): the code by title, once; the link shows it."""
    pg = self.open("#/runs/noenv/runs")
    err = pg.locator("#run-view .banner.err").first
    expect(err).to_contain_text("the job script of Mini app loads no environment")
    expect(err).not_to_contain_text("mini:")
    err.locator("a.errgo").first.click()
    self.shown(pg, "mini")

  def test_verify_names_it(self):
    pg = self.open("#/runs/noprog/runs")
    pg.locator('[data-rtab="verify"]').first.click()
    err = pg.locator("#run-view .cellerr", has_text="no program found").first
    expect(err).to_contain_text("no program found in the job script of Mini app")
    err.locator("a.errgo").click()
    self.shown(pg, "mini")

  def test_tasks_per_run_by_the_machines_title(self):
    """A problem of one of several job scripts: its machine as its card has it, not by id."""
    pg = self.open("#/runs/tasks/runs")
    prob = pg.locator("#run-view td .bad", has_text="tasks per run").first
    expect(prob).to_contain_text("tasks per run for Box%other ({n} / 4)")
    prob.locator("a", has_text=re.compile("^tasks per run$")).click()
    expect(pg.locator('#study-form [data-jcard="1"] [data-j="tasks"]')).to_be_focused()
    expect(pg.locator('#study-form [data-jcard="1"] .fielderr[data-fmark]')).to_contain_text("tasks per run for Box%other")

  def test_the_command_line(self):
    """study plan: as it names machines and codes elsewhere, the title with [the id]."""
    self.assertIn("problem: the job script of Mini app [mini] loads no environment", self.sb.cli("study", "plan", "noenv", check=False).stdout)
    self.assertIn("the job script for Box%default [local%default] of Mini app [mini], line 2: ", self.sb.cli("study", "plan", "jobs", check=False).stdout)


if __name__ == "__main__":
  unittest.main()
