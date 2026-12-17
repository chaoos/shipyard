"""The tab Build of a study's settings: the changes to the build (the branch, markers, scripts, CMake and make
arguments, the target; the patches) and the builds they give, in one place; Patch is in it (its address too)."""

import re
import tomllib
import unittest

from tests.e2e.base import PageTest, expect, page_modules
from tests.e2e.test_study_form import NoRefusals

ON = re.compile(r"\bon\b")

TWO_CODES = """\
  name = "duo"
  code = ["demo", "other"]
  targets = ["local%default"]
  script = { demo = "job.sh", other = "job.sh" }

  [axes]
  n = [1, 2]
  """


class BuildTabTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    sb.write("codes/other.toml", (sb.cfg_dir / "codes/demo.toml").read_text().replace("[codes.demo]", "[codes.other]"))
    for s in ("typed", "closed", "wrong", "route"):
      sb.add_study(s)
    sb.add_study("duo", TWO_CODES)
    sb.add_study("set", """\
      name = "set"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [axes]
      n = [1, 2]

      [build]
      cmake_args = ["-DN={n}"]
      """)

  def toml(self, study):
    return tomllib.loads((self.sb.studies / study / "study.toml").read_text())

  def tab(self, pg, tab):
    t = pg.locator(f'#study-form .stabs [data-sftab="{tab}"]')
    t.click()
    expect(t).to_have_class(ON)

  def code(self, pg, c="demo"):
    return pg.locator(f'[data-sfpanel="build"] [data-bcode="{c}"]')

  def add(self, pg, box, kind, text):
    """KIND's block opened, a row added, TEXT typed in its first field."""
    blk = box.locator(f'[data-bblock$=":{kind}"]')
    if blk.get_attribute("open") is None:
      blk.locator("> summary").click()
    blk.locator(f'[data-badd="{kind}"]').click()
    pg.keyboard.type(text)

  def test_tabs_patch_moved_into_build(self):
    """No tab Patch: Build after Repeats, before Input; the Patches block is in it."""
    pg = self.open("#/runs/route/settings", wait="#study-form .stabs [data-sftab]")
    tabs = pg.locator("#study-form .stabs [data-sftab]")
    names = [tabs.nth(i).get_attribute("data-sftab") for i in range(tabs.count())]
    self.assertNotIn("patch", names)
    self.assertEqual(names[names.index("repeats") + 1:names.index("repeats") + 3], ["build", "files"])
    self.tab(pg, "build")
    expect(pg.locator('[data-sfpanel="build"] [data-bblock="patches"]')).to_have_count(1)
    expect(pg.locator("#sf-boverview")).to_contain_text("No changes")

  def test_old_address_of_patch_shows_build(self):
    pg = self.open("#/runs/route/settings/patch", wait="#study-form .stabs [data-sftab]")
    expect(pg.locator('#study-form .stabs [data-sftab="build"]')).to_have_class(ON)
    expect(pg.locator('[data-sfpanel="build"]')).to_be_visible()

  def test_each_field_saved_and_its_builds_at_once(self):
    """A CMake argument with {n}: a build per n in the list at once (a column n), the overview says so; the branch, a
    marker, a script, make arguments and the target typed too: Save writes them all to [build]."""
    pg = self.open("#/runs/typed/settings/build", wait='[data-sfpanel="build"] [data-bcode]')
    box = self.code(pg)
    self.add(pg, box, "cmake_args", "-DN={n}")
    expect(pg.locator("#sf-builds th", has_text=re.compile("^n$"))).to_have_count(1)
    expect(pg.locator("#sf-builds table tr")).to_have_count(3)
    expect(pg.locator("#sf-boverview")).to_contain_text("2 builds")
    blk = box.locator('[data-bblock$=":ref"]')
    blk.locator("> summary").click()
    blk.locator('[data-b="ref"]').fill("main")
    self.add(pg, box, "markers", "src/config.h")
    r = box.locator('[data-srow="markers"]').first
    r.locator('[data-r="marker"]').fill("@N@")
    r.locator('[data-r="text"]').fill("{n}")
    self.add(pg, box, "scripts", "echo hi")
    self.add(pg, box, "make_args", "V=1")
    blk = box.locator('[data-bblock$=":target"]')
    blk.locator("> summary").click()
    blk.locator('[data-s="build_target"]').fill("demo")
    page_modules(pg)
    self.assertIn("build", pg.evaluate("shipyard.formChanges(shipyard.readStudyForm()).map(c => c[0])"))
    pg.locator("#study-form > .shead [data-ssave]").click()
    self.sb.wait_for(lambda: "build" in self.toml("typed"), 20, msg="study.toml with [build]")
    b = self.toml("typed")["build"]
    self.assertEqual(b["cmake_args"], ["-DN={n}"])
    self.assertEqual(b["make_args"], ["V=1"])
    self.assertEqual(b["ref"], "main")
    self.assertEqual([(m["file"], m["marker"], m["text"]) for m in b["marker"]], [("src/config.h", "@N@", "{n}")])
    self.assertEqual([s["text"].strip() for s in b["script"]], ["echo hi"])
    self.assertEqual(b["target"], ["demo"])

  def test_blocks_closed_when_empty_open_when_set(self):
    pg = self.open("#/runs/set/settings/build", wait='[data-sfpanel="build"] [data-bcode]')
    box = self.code(pg)
    expect(box.locator('[data-bblock="demo:cmake_args"]')).to_have_attribute("open", "")
    for k in ("ref", "markers", "scripts", "make_args"):
      expect(box.locator(f'[data-bblock="demo:{k}"]')).not_to_have_attribute("open", "")
    expect(box.locator('[data-bblock="demo:cmake_args"] [data-bsum]')).to_have_text("1")
    expect(pg.locator("#sf-boverview")).to_contain_text("2 builds")
    pg2 = self.open("#/runs/closed/settings/build", wait='[data-sfpanel="build"] [data-bcode]')
    expect(pg2.locator('[data-sfpanel="build"] details.bblock[open]')).to_have_count(0)

  def test_problem_link_opens_the_block_and_lands_in_the_field(self):
    """A CMake argument with a value the study has not: the problem's link (its block closed meanwhile) opens the
    block and puts the cursor in the field."""
    pg = self.open("#/runs/wrong/settings/build", wait='[data-sfpanel="build"] [data-bcode]')
    pg.errors = NoRefusals(pg.errors)  # (the builds asked of a form the server refuses: 400)
    box = self.code(pg)
    self.add(pg, box, "cmake_args", "-DX={nosuch}")
    go = pg.locator('[data-sfpanel="build"] a.errgo', has_text="CMake argument").first
    expect(go).to_be_visible(timeout=20000)
    box.locator('[data-bblock="demo:cmake_args"] > summary').click()
    expect(box.locator('[data-bblock="demo:cmake_args"]')).not_to_have_attribute("open", "")
    go = pg.locator('[data-sfpanel="build"] a.errgo', has_text="CMake argument").first
    go.click()
    expect(box.locator('[data-bblock="demo:cmake_args"]')).to_have_attribute("open", "")
    expect(box.locator('[data-srow="cmake_args"] [data-r="arg"]').first).to_be_focused()

  def test_two_codes(self):
    """Two codes: one section each, one Patches block; a CMake argument of one code names it in the overview; the
    builds of both listed."""
    pg = self.open("#/runs/duo/settings/build", wait='[data-sfpanel="build"] [data-bcode]')
    expect(pg.locator('[data-sfpanel="build"] [data-bcode]')).to_have_count(2)
    expect(pg.locator('[data-sfpanel="build"] [data-bblock="patches"]')).to_have_count(1)
    self.add(pg, self.code(pg, "other"), "cmake_args", "-DN={n}")
    expect(pg.locator("#sf-boverview")).to_contain_text("3 builds")
    expect(pg.locator("#sf-builds table tr")).to_have_count(4)
    pg.locator("#study-form > .shead [data-ssave]").click()
    self.sb.wait_for(lambda: "build" in self.toml("duo"), 20, msg="study.toml with [build]")
    self.assertEqual(self.toml("duo")["build"], {"other": {"cmake_args": ["-DN={n}"]}})


if __name__ == "__main__":
  unittest.main()
