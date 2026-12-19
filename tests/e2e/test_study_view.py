"""A study's page: it opens on its Overview (the description, how each machine went, its node-hours, what it is folded),
the first of its fixed tabs; the slim head on every tab (its counts links to Runs; Try… and Run…, held in place on Runs,
whose bar has them with Cancel and Delete…); Build in the tab Builds; the head and tabs in sight as the page scrolls."""

import re
import unittest

from tests.e2e.base import PageTest, expect

NAME = "sv"
TOML = f"""\
name = "{NAME}"
title = "Scaling view"
description = "How the solver *scales*.\\n\\n- strong\\n- weak"
code = "demo"
targets = ["local%default"]
script = "job.sh"
repeats = 2

[axes]
n = [1, 2, 3, 4, 5, 6, 7, 8]
"""
ON = re.compile(r"\bon\b")


class StudyViewTest(PageTest):
  """sv: 8 points of 2 repeats, a run of n=1 completed and one of n=2 failed, in a Run."""
  viewport = {"width": 1280, "height": 700}

  @classmethod
  def prepare(cls, sb):
    sb.add_study(NAME, TOML)
    y = sb.yard()
    try:
      b = y.x("INSERT INTO batches (study, kind, created) VALUES (?, ?, ?)", (NAME, "run", 1765800000))[0]
      cls.ids = [sb.add_run(y, NAME, slug, state, queued=1765800000, batch=b) for slug, state in (("n=1", "completed"), ("n=2", "failed"))]
    finally:
      y.db.close()

  def box(self, loc):
    """Its box, once it has one (drawn anew meanwhile, by a part come in: none for a moment)."""
    return self.sb.wait_for(loc.bounding_box, 5, every=0.1, msg="a box")

  def tab(self, pg, k):
    pg.locator(f'#run-view [data-rtab="{k}"]').click()
    expect(pg.locator(f'#run-view [data-rtab="{k}"]')).to_have_class(ON)

  def test_opens_on_its_overview(self):
    """Its item in the list: its Overview, the first tab (no tab in the URL); the description there, how the machine went,
    what it is folded; none of these in the head."""
    pg = self.open("#/runs", wait=f'#run-list a.item[href="#/runs/{NAME}"]')
    pg.locator(f'#run-list a.item[href="#/runs/{NAME}"]').click()
    expect(pg.locator('#run-view [data-rtab="overview"]')).to_have_attribute("aria-selected", "true")
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}")
    expect(pg).to_have_title("Overview · Scaling view — Shipyard")
    expect(pg.locator("#run-view .svhead [role=tab]")).to_have_text(["Overview", "Runs", "Builds (1)", "Verify 1", "Post-process", "Plot", "Results", "Settings"])  # (Verify's state: the Overview's line asked for it)
    ov = pg.locator("#ov")
    expect(ov.locator(".sdesc i")).to_have_text("scales")
    expect(ov.locator(".sdesc li")).to_have_text(["strong", "weak"])
    expect(ov.locator("table.bym td").first).to_have_text("local")  # (By machine: the machine, its environment by its short name)
    expect(ov.locator("table.bym a[data-ovon]")).to_have_text("default")
    about = ov.locator("details.about")
    expect(about.locator("summary")).to_contain_text("demo · 1 target · 16 runs (2 repeats) in 1 job array")
    expect(about.locator(".meta", has_text="commit:")).to_be_hidden()
    about.locator("summary").click()
    expect(about.locator(".meta", has_text="commit:")).to_be_visible()
    expect(about.locator(".pathline")).to_contain_text("results/")
    head = pg.locator("#run-view .svhead")
    expect(head.locator('.sdesc, .bym, .pathline, select, [data-run="build"], [data-run="cancel"], [data-run="delruns"]')).to_have_count(0)
    with pg.expect_response("**/api/study/sv?*"):  # (drawn anew: The study as it was left)
      head.locator('[data-run="poll"]').click()
    expect(about.locator(".meta", has_text="commit:")).to_be_visible()

  def test_counts_link_to_runs(self):
    """The head's counts, on every tab: each a link to Runs."""
    pg = self.open(f"#/runs/{NAME}/settings", wait="#study-form")
    chips = pg.locator("#run-view .svhead .chips.counts a.badge")
    expect(chips).to_have_text(["1 completed", "1 failed", "15 to run"])
    for c in chips.all():
      expect(c).to_have_attribute("href", f"#/runs/{NAME}/runs")
    expect(chips.nth(1)).to_have_attribute("title", re.compile(r"\(a click: Runs\)$"))
    chips.nth(1).click()
    expect(pg.locator('#run-view [data-rtab="runs"]')).to_have_class(ON)
    expect(pg.locator("#run-view td.rc").first).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), f"#/runs/{NAME}/runs")

  def test_runs_has_the_buttons(self):
    """Try… and Run… in the head on every tab but Runs, where they are held in their place (nothing moves) and its bar has
    them, with the other commands, always in the same places (⋯ the rest); the bar says what they act on."""
    pg = self.open(f"#/runs/{NAME}", wait='#run-view .svhead [data-run="run"]:enabled')
    head = pg.locator("#run-view .svhead")
    expect(head.locator('[data-run="try"]')).to_be_enabled()
    expect(head.locator('[data-run="run"]')).to_have_text("Run 15…")
    expect(pg.locator('#run-view [data-run="cancel"], #run-view [data-run="delruns"]')).to_have_count(0)
    copy = self.box(head.locator("[data-scopy]"))
    self.tab(pg, "runs")
    expect(head.locator('[data-run="try"], [data-run="run"]')).to_have_count(0)
    expect(head.locator("button.held")).to_have_text(["Try…", "Run 15…"])
    self.assertEqual([b.evaluate("e => getComputedStyle(e).visibility") for b in head.locator("button.held").all()], ["hidden", "hidden"])
    self.assertEqual(self.box(head.locator("[data-scopy]")), copy)
    bar = pg.locator("#run-view .cmdbar")
    expect(bar).to_contain_text("Nothing chosen: tick cells or runs")
    expect(bar.locator(".cmds > button")).to_have_text(["Run…15", "Try…", "Run again", "Cancel", "Count", "Don't count", "Accept…", "Fetch…", "Never run…", "Delete…"])
    expect(bar.locator('[data-run="cancel"]')).to_be_disabled()  # (none under way)
    expect(bar.locator('[data-run="delruns"]')).to_be_enabled()
    pg.locator('#run-view input[data-ptsel="n=1"]').click()
    expect(bar.locator(".said")).to_have_text("1 chosen: 1 completed · clear")
    expect(bar.locator('[data-run="run"]')).to_have_text("Run…1")
    expect(bar.locator('[data-run="delruns"]')).to_have_attribute("title", re.compile(r"^Delete runs \(1 chosen\)"))
    bar.locator('[data-run="delruns"]').click()
    dl = pg.locator("dialog.ask")
    expect(dl).to_be_visible()
    dl.locator('button[value="no"]').click()
    self.tab(pg, "overview")
    expect(head.locator('[data-run="run"]')).to_have_text("Run 1…")  # (of the chosen, as its title says)
    self.assertEqual(self.box(head.locator("[data-scopy]")), copy)

  def test_build_in_builds(self):
    """Build: in the bar of the tab Builds (what the runs need, else the builds ticked); in ⋯ of Runs' (what they need); in no other tab."""
    pg = self.open(f"#/runs/{NAME}/builds", wait='#run-view .cmdbar [data-run="build"]')
    bar = pg.locator("#run-view .cmdbar")
    expect(bar).to_contain_text("Build builds what the runs need: tick some for those only")
    expect(bar.locator('[data-run="build"]')).to_have_text("Build 1")
    pg.locator("#run-view input[data-bsel]").click()
    expect(bar).to_contain_text("1 build chosen: Build builds it · clear")
    expect(bar.locator('[data-run="build"]')).to_have_attribute("title", re.compile(r"^Build the 1 chosen"))
    bar.get_by_role("link", name="clear").click()
    expect(pg.locator("#run-view input[data-bsel]")).not_to_be_checked()
    expect(pg.locator("#run-view .wrap")).to_have_count(0)  # (no box of its own: the page scrolls)
    for k in ("overview", "runs", "verify", "settings"):
      with self.subTest(tab=k):
        self.tab(pg, k)
        expect(pg.locator('#run-view [data-run="build"]')).to_have_count(1 if k == "runs" else 0)
        expect(pg.locator('#run-view .cmenu [data-run="build"]')).to_have_count(1 if k == "runs" else 0)

  def test_head_stays_in_sight(self):
    """Scrolled down a long tab: the head and its tabs stay below the page's header (--svh their height), the form's own
    head below them, the Builds' header row too; another tab chosen there."""
    pg = self.open(f"#/runs/{NAME}/settings/varies", wait="#study-form")
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    pg.wait_for_function("() => scrollY > 300")
    hdr, top, h = pg.evaluate("""() => { const s = document.querySelector('#run-view .svhead').getBoundingClientRect();
      return [document.querySelector('header').offsetHeight, s.top, s.height]; }""")
    self.assertAlmostEqual(top, hdr, delta=1)
    self.assertEqual(pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--svh')"), f"{round(h)}px")
    self.assertAlmostEqual(pg.evaluate("document.querySelector('#study-form > .shead').getBoundingClientRect().top"), hdr + h, delta=1)
    expect(pg.locator('#run-view [data-rtab="builds"]')).to_be_in_viewport()
    self.tab(pg, "builds")
    self.assertAlmostEqual(pg.evaluate("parseFloat(getComputedStyle(document.querySelector('#bt .runs th')).top)"), hdr + h, delta=1)
    pg.locator("#nav-builds").click()  # (another view: no study's head there, nothing kept below the header)
    pg.wait_for_function("() => getComputedStyle(document.documentElement).getPropertyValue('--svh') === '0px'")


if __name__ == "__main__":
  unittest.main()
