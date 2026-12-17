"""The tab Build of a study's settings: the changes to the build (the branch, markers, scripts, CMake and make
arguments, the target; the patches) and the builds they give, in one place; Patch is in it (its address too)."""

import re
import tomllib
import unittest

from tests.e2e.base import PageTest, expect, page_modules
from tests.e2e.test_study_form import NoRefusals
from tests.support import DEMO_JOB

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

    sb.add_study("tgt", """\
      name = "tgt"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [axes]
      n = [1, 2]

      [build]
      target = ["demo"]
      """)

    sb.add_study("uses", """\
      name = "uses"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [axes]
      n = [1, 2]
      b = [8, 16]
      m = [3, 4]
      z = [1, 2]

      [computed]
      h = "b // 2"

      [build]
      cmake_args = ["-DH={h}"]
      """, DEMO_JOB.replace("{n}", "{n} {m}\necho {m}\necho {m}\necho {m}"))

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

  def test_a_target_alone_is_a_change(self):
    """Only some targets built (the user's study 3): a build of its own, not "No changes"."""
    pg = self.open("#/runs/tgt/settings/build", wait='[data-sfpanel="build"] [data-bcode]')
    expect(pg.locator("#sf-boverview")).to_contain_text("No value in them → 1 build")
    expect(pg.locator("#sf-boverview")).not_to_contain_text("No changes")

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
    blk.locator('[data-b="target"]').fill("demo")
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

  def test_where_each_value_is_used(self):
    """What varies: under each value where it is used, as links (to the line, to the field of the Build tab, its block
    opened); through which computed value; a build per value; not used; at most three, the others in the Summary."""
    pg = self.open("#/runs/uses/settings/varies", wait='#study-form [data-used="n"] a')
    used = lambda n: pg.locator(f'#study-form [data-sfpanel="varies"] [data-used="{n}"]')  # noqa: E731
    expect(used("n")).to_have_text("used in job script line 5")
    expect(used("h")).to_contain_text("used in Build: CMake arguments")
    expect(used("h").locator(".badge")).to_have_text("a build per value")
    expect(used("b")).to_have_text("used via {h} a build per value")
    expect(used("z")).to_have_text("not used", timeout=20000)  # (once the configuration's uses are known)
    expect(used("m").locator("a")).to_have_text(["job script line 5", "job script line 6", "job script line 7", "and 1 more"])
    expect(used("n").locator(".badge")).to_have_count(0)
    used("n").locator("a").click()
    ta = pg.locator('#study-form textarea[data-s="script"]')
    expect(ta).to_be_focused()
    self.assertEqual(pg.evaluate("(t => t.value.slice(t.selectionStart, t.selectionEnd))(document.activeElement)"), "{n}")
    self.tab(pg, "build")
    self.code(pg).locator('[data-bblock="demo:cmake_args"] > summary').click()  # (closed: the link opens it)
    self.tab(pg, "varies")
    used("h").locator("a.errgo").first.click()
    expect(self.code(pg).locator('[data-bblock="demo:cmake_args"]')).to_have_attribute("open", "")
    expect(self.code(pg).locator('[data-srow="cmake_args"] [data-r="arg"]')).to_be_focused()
    self.tab(pg, "varies")
    used("m").locator("a", has_text="and 1 more").click()
    expect(pg.locator('[data-sfpanel="summary"]')).to_be_visible()
    expect(pg.locator('#sf-summary tr[data-vname="m"]')).to_have_class(re.compile(r"\bflash\b"))
    page_modules(pg)
    self.assertFalse(pg.evaluate("shipyard.formDirty()"))

  def test_a_build_per_value_while_typing(self):
    """The badge comes and goes as the computed value is typed: b in it, compiled in; not, not used."""
    pg = self.open("#/runs/uses/settings/varies", wait='#study-form [data-used="b"] .badge')
    b = pg.locator('#study-form [data-used="b"]')
    expr = pg.locator('#study-form [data-srow="computed"] [data-r="expr"]')
    expr.fill("8")
    expect(b.locator(".badge")).to_have_count(0)
    expect(b).to_contain_text("not used")
    expr.fill("b * 2")
    expect(b.locator(".badge")).to_have_text("a build per value")
    expect(b).to_contain_text("used via {h}")

  def test_a_value_in_one_run_compiled_in(self):
    """In one run and in a change to the build: the server's error leads to the field; the row says it cannot be, no badge."""
    pg = self.open("#/runs/uses/settings/varies", wait='#study-form [data-used="b"] .badge')
    pg.errors = NoRefusals(pg.errors)
    row = pg.locator('#study-form [data-sfpanel="varies"] [data-srow="axes"]', has=pg.locator('[data-r="name"][value="b"]'))
    row.locator('[data-r="one_run"]').check()
    b = pg.locator('#study-form [data-used="b"]')
    expect(b.locator(".badge")).to_have_count(0)
    expect(b).to_contain_text("in one run: cannot be compiled in (CMake arguments)")
    self.tab(pg, "summary")
    go = pg.locator("#sf-summary a.errgo", has_text="Build: CMake arguments")
    expect(go).to_be_visible(timeout=20000)
    go.click()
    expect(self.code(pg).locator('[data-srow="cmake_args"] [data-r="arg"]')).to_be_focused()


if __name__ == "__main__":
  unittest.main()
