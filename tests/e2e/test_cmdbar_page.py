"""Runs' bar of commands (runs/cmdbar.js): always the same buttons in the same places, each with how many of the chosen it acts
on, off at none with why; what each leaves out said before it acts; Cancel always asks (one run too), Run again, Count and Don't
count of more than one; Delete… with the chosen's runs ticked; ⋯ the rest (Open in tabs). Nothing chosen: what the study's
commands did (Run…, Try…, Cancel, Delete… with nothing ticked; of a Try or Run shown its Delete…, its runs ticked)."""

import re
import unittest

from tests.e2e import test_chosen_page as ch
from tests.e2e.base import PageTest, expect, patched
from tests.unit.test_never import A100, CPU, JOB, P1, P32, P64, QOS_RULE, STUDY

P2 = ch.P2
BAR = ["run", "try", "again", "cancel", "count", "nocount", "accept", "fetch", "never", "delete"]


class CmdBarPageTest(PageTest):
  """cb: as ch (test_chosen_page): 4 points on two environments, a100's nodes >= 32 never run; runs put in as they ended: cpu
  n=1 completed, a100 n=1 failed, cpu n=2 timed out; the rest to run, two never run."""
  name = "cb"
  put = classmethod(ch.ChosenPageTest.put.__func__)
  cell = ch.ChosenPageTest.cell

  @classmethod
  def prepare(cls, sb):
    p = sb.cfg_dir / "machines/local.toml"
    p.write_text(p.read_text() + "[machines.local.envs.gpu]\n")
    sb.add_study(cls.name, STUDY.format(cls.name, "", QOS_RULE), JOB)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.ids = {k: cls.put(*k) for k in [(CPU, P1, "completed"), (A100, P1, "failed"), (CPU, P2, "timeout")]}
    except BaseException:
      cls.tearDownClass()
      raise

  def page(self):
    return self.open(f"#/runs/{self.name}/runs", wait="#run-view table.runs.fit")

  def btn(self, pg, cmd):
    return pg.locator(f'#run-view .cmdbar [data-cmd="{cmd}"]')

  def cmds(self, pg):
    return pg.locator("#run-view .cmdbar .cmds > button").evaluate_all("bs => bs.map(b => b.dataset.cmd)")

  def state(self, rid):
    d = self.sb.get(f"/api/study/{self.name}")
    return next(r["run"]["state"] for r in d["runs"] + d["gone"] if r["run"] and r["run"]["id"] == rid)

  def test_a_the_same_places(self):
    """Nothing chosen: the study's on (Run…, Try…, Delete…), the rest off, why; chosen: the same buttons in the same order,
    each with how many it acts on, off at none with why, what it leaves out in its title."""
    pg = self.page()
    bar = pg.locator("#run-view .cmdbar")
    self.assertEqual(self.cmds(pg), BAR)
    expect(bar.locator(".cmds > button")).to_have_text([re.compile(r"^Run…\d+$"), "Try…", "Run again", "Cancel", "Count", "Don't count", "Accept…", "Fetch…", "Never run…", "Delete…"])
    for c in ("again", "count", "nocount", "accept", "fetch", "never"):
      with self.subTest(c):
        expect(self.btn(pg, c)).to_be_disabled()
        expect(self.btn(pg, c)).to_have_attribute("title", "Choose runs or cells first")
    expect(self.btn(pg, "cancel")).to_have_attribute("title", "Nothing is under way")
    for c in ("run", "try", "delete"):
      expect(self.btn(pg, c)).to_be_enabled()
    self.cell(pg, CPU, P1).locator("input[data-csel]").click()
    self.cell(pg, A100, P1).locator("input[data-csel]").click()
    self.cell(pg, A100, P2).click(position={"x": 3, "y": 3})  # (to run)
    self.cell(pg, A100, P64).click(position={"x": 3, "y": 3})  # (never run)
    expect(bar.locator(".said")).to_have_text("4 chosen: 1 completed · 1 failed · 1 to run · 1 never run · clear")
    self.assertEqual(self.cmds(pg), BAR)
    expect(bar.locator(".cmds > button")).to_have_text([re.compile(r"^Run…\d$"), "Try…3", "Run again2", "Cancel", "Count", "Don't count1", "Accept…", "Fetch…", "Never run…3", "Delete…2"])
    expect(self.btn(pg, "cancel")).to_have_attribute("title", "None of the 4 chosen is under way")
    expect(self.btn(pg, "count")).to_have_attribute("title", re.compile(r"^None of the 4 chosen is set not to count \(1 counts already · 1 failed or cancelled"))
    expect(self.btn(pg, "nocount")).to_have_attribute("title", re.compile(r"; left out: 3 of the 4 chosen: 1 failed or cancelled: does not count anyway · 1 to run: nothing ran \(Run…\) · 1 never run: nothing ran$"))
    expect(self.btn(pg, "try")).to_have_attribute("title", re.compile(r"left out: 1 of the 4 chosen: 1 never run there$"))
    expect(self.btn(pg, "never")).to_be_enabled()  # (a rule per machine)
    expect(self.btn(pg, "never")).to_have_attribute("title", re.compile(r"^Rules of the study that catch these 3 points on their machines, one per machine"))
    for c in ("accept", "fetch", "cancel", "count"):
      expect(self.btn(pg, c)).to_be_disabled()
    pg.locator('#run-view [data-run="clearsel"]').click()
    expect(bar.locator(".cmds > button")).to_have_text([re.compile(r"^Run…\d+$"), "Try…", "Run again", "Cancel", "Count", "Don't count", "Accept…", "Fetch…", "Never run…", "Delete…"])

  def test_c_count_at_once_for_one(self):
    """Don't count of one: at once; then Count it again (Don't count off, why). One that timed out: off, why."""
    pg = self.page()
    self.cell(pg, CPU, P2).locator("input[data-csel]").click()
    expect(self.btn(pg, "nocount")).to_be_disabled()
    expect(self.btn(pg, "nocount")).to_have_attribute("title", "The one chosen: failed or cancelled: does not count anyway")
    pg.locator('#run-view [data-run="clearsel"]').click()
    self.cell(pg, CPU, P1).locator("input[data-csel]").click()
    self.btn(pg, "nocount").click()
    expect(pg.locator("dialog.ask")).to_have_count(0)  # (one: not asked)
    expect(pg.locator("#toasts")).to_contain_text("1 run not to count any more")
    expect(self.btn(pg, "count")).to_have_text("Count1")
    expect(self.btn(pg, "nocount")).to_have_attribute("title", "The one chosen: not to count already")
    self.btn(pg, "count").click()
    expect(pg.locator("#toasts")).to_contain_text("1 run to count")
    expect(self.btn(pg, "nocount")).to_have_text("Don't count1")

  def test_d_cancel_always_asks(self):
    """One under way of two chosen: asked (what stops, what is left out), kept by 'Keep it'; then asked to cancel it (it had
    ended meanwhile: so said)."""
    done = self.ids[(CPU, P1, "completed")]

    def running(d):  # (on the page: under way)
      for r in d["runs"]:
        if r["run"] and r["run"]["id"] == done:
          r["run"].update(state="running", finished=None)
    pg = self.open(f"#/runs/{self.name}/runs", wait="#run-view table.runs.fit", setup=lambda p: patched(p, re.compile(rf"/api/study/{self.name}(\?|$)"), running))
    sent = []
    pg.on("request", lambda r: r.url.endswith("/cancel") and sent.append(r.post_data_json))
    self.cell(pg, CPU, P1).locator("input[data-csel]").click()
    self.cell(pg, A100, P1).locator("input[data-csel]").click()
    expect(self.btn(pg, "cancel")).to_have_text("Cancel1")
    expect(self.btn(pg, "cancel")).to_have_attribute("title", re.compile(r"asks first; left out: 1 of the 2 chosen: 1 not under way$"))
    self.btn(pg, "cancel").click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_have_text("Cancel 1 run of cb")
    expect(dl.locator("ul.blist li")).to_have_text([f"local default: 1 running {P1} #1"])
    expect(dl.locator(".bleft")).to_have_text("Left out: 1 of the 2 chosen: 1 not under way")
    dl.get_by_role("button", name="Keep it").click()
    expect(dl).to_have_count(0)
    self.assertEqual(sent, [])
    self.btn(pg, "cancel").click()
    expect(dl.locator("[data-bgo]")).to_have_text("Cancel 1")
    dl.locator("[data-bgo]").click()
    expect(pg.locator("#toasts")).to_contain_text("None cancelled: it had ended meanwhile")
    self.assertEqual(sent, [{"ids": [done]}])

  def test_e_delete_ticks_the_chosen(self):
    """Delete… of the chosen: the Delete dialog, their runs ticked, 'the chosen' first of the quick picks, what is left out."""
    pg = self.page()
    self.cell(pg, CPU, P2).locator("input[data-csel]").click()
    self.cell(pg, A100, P1).locator("input[data-csel]").click()
    self.cell(pg, CPU, P32).click(position={"x": 3, "y": 3})
    want = sorted(int(x) for x in pg.locator("#run-view td.chosen[data-rid]").evaluate_all("ts => ts.map(t => t.dataset.rid)"))
    expect(self.btn(pg, "delete")).to_have_text("Delete…2")
    self.btn(pg, "delete").click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_have_text("Delete runs of cb: the 3 chosen")
    self.assertEqual(sorted(pg.eval_on_selector_all("dialog.ask [data-did]:checked", "xs => xs.map(x => +x.dataset.did)")), want)
    expect(dl.locator("[data-dkind]").first).to_have_text("the chosen (2)")
    expect(dl.locator(".bleft")).to_have_text("Left out: 1 of the 3 chosen: 1 to run: nothing ran (Run…)")
    expect(dl.locator("[data-ddel]")).to_have_text("Delete 2")
    dl.locator('button[value="no"]').click()
    self.assertEqual(sorted(set(want) & {r["run"]["id"] for r in self.sb.get(f"/api/study/{self.name}")["runs"] if r["run"]}), want)  # (none gone)

  def test_f_more_open_in_tabs(self):
    """⋯: the rest; Open in tabs: a run tab each, Runs still shown; a click closes the menu."""
    pg = self.page()
    self.cell(pg, CPU, P1).locator("input[data-csel]").click()
    self.cell(pg, CPU, P2).locator("input[data-csel]").click()
    more = pg.locator("#run-view .cmdbar details.cmore")
    more.locator("summary").click()
    expect(more.locator(".cmenu > *")).to_have_text(["Give a value…", re.compile(r"^Build what they need"), "Open in tabs2", "Undo accepted…", "Rules…", "Copy run ids2"])
    self.btn(pg, "open").click()
    expect(more).not_to_have_attribute("open", "")
    expect(pg.locator('#run-view [role=tab][data-rtab^="run:"]')).to_have_count(2)
    expect(pg.locator('#run-view [data-rtab="runs"]')).to_have_class("on")

  def test_g_nothing_chosen_a_try_shown(self):
    """Nothing chosen, a Try shown: Delete… its runs, ticked, how many on its button."""
    self.sb.post(f"/api/study/{self.name}/submit", {"mode": "try", "on": [CPU], "points": [P1]})
    b = self.sb.get(f"/api/study/{self.name}")["batches"][0]["id"]
    pg = self.open(f"#/runs/{self.name}/runs?batch={b}", wait="#run-view td.rc")
    expect(pg.locator("#run-view .batchbar button:not([data-runsas])")).to_have_count(0)  # (its commands: in the bar; Matrix | List there)
    expect(self.btn(pg, "delete")).to_have_attribute("title", re.compile(rf"^Delete runs of Try #{b}"))


  def test_h_run_again_asks_first(self):
    """Of two: what goes in, by machine, what is left out; then one new run of each (verified first), said."""
    pg = self.page()
    self.cell(pg, CPU, P2).locator("input[data-csel]").click()
    self.cell(pg, A100, P1).locator("input[data-csel]").click()
    self.cell(pg, CPU, P32).click(position={"x": 3, "y": 3})
    before = len(self.sb.get(f"/api/study/{self.name}")["batches"])
    self.btn(pg, "again").click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_have_text("Run again: 2 runs of cb")
    expect(dl.locator("ul.blist li")).to_have_count(2)
    expect(dl.locator(".bleft")).to_have_text("Left out: 1 of the 3 chosen: 1 to run: nothing ran (Run…)")
    dl.locator('button[value="no"]').click()
    self.assertEqual(len(self.sb.get(f"/api/study/{self.name}")["batches"]), before)  # (nothing went in)
    self.btn(pg, "again").click()
    dl.locator("[data-bgo]").click()
    nv = pg.locator("dialog.ask", has_text="Not verified")
    expect(nv).to_be_visible()
    nv.locator('button[value="anyway"]').click()
    expect(pg.locator("#toasts")).to_contain_text(re.compile(r"Run #\d+: 2 runs"))
    d = self.sb.get(f"/api/study/{self.name}")
    self.assertEqual(len(d["batches"]), before + 1)
    self.assertEqual(sorted(r["target"] for r in d["runs"] if r["run"] and r["run"]["batch"] == d["batches"][0]["id"]), sorted([CPU, A100]))
    expect(pg.locator("#run-view td.chosen")).to_have_count(3)  # (kept)
    expect(pg.locator("#run-view .cmdbar .said")).to_contain_text("2 chosen cells now show newer runs")  # (still those that ran)

if __name__ == "__main__":
  unittest.main()
