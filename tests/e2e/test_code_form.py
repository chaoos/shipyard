"""The form of a code (#/config/codes/ID) against machines with vars and several environments: what its by tables
are for (the builds of the code, as its Where step and variants are now), which steps are flagged, the builds that
would fail (Summary, steps, the builds to choose from)."""

import json
import re
import unittest

from tests.e2e.base import PageTest, expect
from tests.e2e.cfghelp import EDITOR, ConfigHelpers
from tests.support import git


HASERR = re.compile(r"\bhaserr\b")


class CodeFormTest(ConfigHelpers, PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    # gpua and gpun set a var gpu (gpun in two environments), plain does not
    for name, head, envs in (("gpua", 'vars = { gpu = "amd" }\n', ["default"]), ("gpun", 'vars = { gpu = "nvidia" }\n', ["default", "cuda"]),
                             ("plain", "", ["default"])):
      sb.write(f"machines/{name}.toml", f'[machines.{name}]\nroot = "{sb.tmp / (name + "-root")}"\n{head}'
               + "".join(f"[machines.{name}.envs.{e}]\n" for e in envs))
    sb.write("codes/bycode.toml", f"""\
      [codes.bycode]
      path = "{sb.code}"
      build_system = "cmake"
      machines = ["gpua", "gpun"]
      [codes.bycode.by.gpu.amd.cmake]
      options = {{ HIP = "ON" }}
      [codes.bycode.by.gpu.default.cmake]
      options = {{ CUDA = "ON" }}
      """)
    # a build type no command uses: the variant's configure is flagged, not the code's (generated, hidden)
    sb.write("codes/btcode.toml", f"""\
      [codes.btcode]
      path = "{sb.code}"
      build_system = "cmake"
      machines = ["gpua"]
      build_type = "Release"
      [codes.btcode.variants.main]
      configure = "cmake -S {{src}} -B {{build}}"
      """)
    # a clone whose variant's preset is only in CMakeUserPresets.json (not committed: not in shipyard's checkout)
    pc = sb.tmp / "pc"
    pc.mkdir()
    (pc / "CMakeLists.txt").write_text('project(pc)\noption(PC_FAST "fast" OFF)\n')
    (pc / "CMakePresets.json").write_text(json.dumps({"version": 3, "configurePresets": [{"name": "base"}]}))
    git("init", "-q", "-b", "main", cwd=pc)
    git("add", "-A", cwd=pc)
    git("commit", "-q", "-m", "pc", cwd=pc)
    (pc / "CMakeUserPresets.json").write_text(json.dumps({"version": 3, "configurePresets": [{"name": "mine", "inherits": "base"}]}))
    sb.write("codes/presetcode.toml", f"""\
      [codes.presetcode]
      path = "{pc}"
      build_system = "cmake"
      machines = ["gpua"]
      [codes.presetcode.variants.mine.cmake]
      preset = "mine"
      """)

  @staticmethod
  def by(pg, i):
    """The i-th by table (bycode: gpu = amd, gpu = default)."""
    return pg.locator('#cfg-by .sub[data-layer="by"]').nth(i)

  def test_by_default_lists_only_its_builds(self):
    pg = self.edit("#/config/codes/bycode")
    self.step(pg, "by")
    amd, default = self.by(pg, 0).locator(".bymatch"), self.by(pg, 1).locator(".bymatch")
    expect(default).to_have_text("for gpun%default, gpun%cuda")  # (as it opens: not gpua, nor plain or local, not built)
    self.assertEqual(set(default.inner_text().removeprefix("for ").split(", ")), {"gpun%default", "gpun%cuda"})
    expect(amd).to_have_text("for gpua%default")
    self.step(pg, "where")
    boxes = self.field(pg, "where", "machines")
    boxes.locator('input[value="gpun"]').uncheck()
    self.step(pg, "by")
    expect(default.locator(".cellerr")).to_have_text("no other machine")
    self.step(pg, "where")
    boxes.locator('input[value="plain"]').check()
    self.step(pg, "by")
    expect(default).to_have_text("for plain%default")
    # a value only a machine it is not built on has
    self.by(pg, 0).locator("[data-key2]").fill("nvidia")
    expect(amd.locator(".cellerr")).to_have_text("no build of it has gpu = nvidia")
    expect(default).to_have_text("for gpua%default, plain%default")

  def test_build_step_not_flagged_for_a_hidden_field(self):
    """Under a generated build system the code's empty configure is the generated one (it has {cmake_build_type}):
    not flagged; the variant's, written by hand, is."""
    pg = self.edit("#/config/codes/btcode")
    variants = pg.locator(f'{EDITOR} .csteps [data-cstep="variants"]')
    expect(variants).to_have_class(HASERR)
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="build"]')).not_to_have_class(HASERR)
    self.step(pg, "variants")
    expect(pg.locator('#cfg-variants .sub .verr:not(.bs-err)')).to_contain_text("no command uses it")
    expect(pg.locator(f'{EDITOR} [data-cpanel="build"] [data-f="configure"].invalid')).to_have_count(0)

  def test_summary_names_builds_that_fail(self):
    """A variant that fails as saved too, without an edit: '!' on its step, the Summary names the build (a link to its
    cell), the message and its step, not Ready; the builds to choose from mark it."""
    pg = self.edit("#/config/codes/presetcode")  # (no edit: the draft check of the form as drawn)
    variants = pg.locator(f'{EDITOR} .csteps [data-cstep="variants"]')
    expect(variants).to_have_class(HASERR)
    expect(variants).to_have_attribute("title", re.compile("CMakeUserPresets.json"))
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="build"]')).not_to_have_class(HASERR)
    self.step(pg, "summary")
    box = pg.locator("#cfg-summary")
    banner = box.locator(".banner.warn", has_text="would fail")
    expect(banner).to_contain_text("1 of 2 builds would fail: presetcode:mine on gpua%default")
    expect(banner).to_contain_text("CMakeUserPresets.json")
    expect(banner).to_contain_text("already so before this change")
    expect(banner.locator("a", has_text="presetcode:mine")).to_have_attribute("href", "#presetcode:mine@gpua%25default")
    expect(box).not_to_contain_text("✓ Ready")
    expect(box).to_contain_text("✓ Save works, but 1 build fails")
    expect(pg.locator('#cph-target option[value=\'["gpua%default","mine"]\']')).to_have_text("gpua%default:mine ✗")
    expect(pg.locator('#cph-target option[value=\'["gpua%default","default"]\']')).to_have_text("gpua%default")
    banner.locator("[data-cstep]").click()
    expect(pg.locator(f'{EDITOR} [data-cpanel="variants"]')).to_be_visible()
    self.assertNoPageErrors(pg)


if __name__ == "__main__":
  unittest.main()
