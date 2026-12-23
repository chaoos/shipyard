"""The form of a code (#/config/codes/ID) against machines with vars and several environments: what its by tables
are for (the builds of the code, as its Where step and variants are now), which steps are flagged, the builds that
would fail (Summary, steps, the builds to choose from); what Save changes (its diff, the builds that go stale, 'Nothing
changed')."""

import json
import re
import time
import unittest

from tests.e2e.base import PageTest, expect
from tests.e2e.cfghelp import EDITOR, ConfigHelpers
from tests.support import git


HASERR = re.compile(r"\bhaserr\b")


class CodeFormTest(ConfigHelpers, PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    # gpua and gpun set a var gpu (gpun in two environments), plain does not; bare has no environment (nothing built)
    for name, head, envs in (("gpua", 'vars = { gpu = "amd" }\n', ["default"]), ("gpun", 'vars = { gpu = "nvidia" }\n', ["default", "cuda"]),
                             ("plain", "", ["default"]), ("bare", "", [])):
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

    # written by hand (not in the form's layout), built on gpua: an option of the amd block makes that build stale
    for code in ("stalecode", "savedcode"):
      sb.write(f"codes/{code}.toml", f"""\
        # by hand
        [codes.{code}]
        build_system = "cmake"  # (before path: not the form's order)
        path = "{sb.code}"
        machines = ["gpua", "gpun"]
        [codes.{code}.by.gpu.amd.cmake]
        options = {{ A = "1" }}
        [codes.{code}.by.gpu.default.cmake]
        options = {{ B = "1" }}
        """)
    # what a code takes from its machine and environment: their env lines, the run settings
    sb.write("machines/inhm.toml", f"""\
      [machines.inhm]
      root = "{sb.tmp / 'inhm-root'}"
      run = {{ scheduler = "slurm", launch = "srun --cpu-bind=cores" }}
      [machines.inhm.envs.default]
      env = "export FOO=1"
      [machines.inhm.envs.two]
      env = "export FOO=2\\nmodule load gcc"
      wrapper = "w2 --"
      run = {{ sbatch = ["--partition=two"] }}
      """)
    sb.write("codes/inhcode.toml", f"""\
      [codes.inhcode]
      path = "{sb.code}"
      build_system = "cmake"
      machines = ["inhm"]
      requires_env = ["FOO", "BAR"]
      [codes.inhcode.by.gpu.default]
      """)
    sb.write("codes/tuncode.toml", f'[codes.tuncode]\npath = "{sb.code}"\nmachines = ["gpua"]\ntunnel = "all"\n')
    for code, more in (("mkcode", ""), ("mkpre", 'pre_configure = "echo hi"\n[codes.mkpre.variants.v]\npre_configure = "echo v"\n')):  # (make: no configure step)
      sb.write(f"codes/{code}.toml", f'[codes.{code}]\npath = "{sb.code}"\nbuild_system = "make"\nmachines = ["gpua"]\n{more}')
    with sb.patched_env():
      y = sb.yard()
      try:
        for code in ("stalecode", "savedcode"):
          y.x("INSERT INTO builds (code, machine, variant, state, kind, queued, finished) VALUES (?, ?, ?, ?, ?, ?, ?)",
              (code, "gpua%default", "default", "done", "build", time.time() - 5, time.time()))
      finally:
        y.db.close()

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

  def test_where_rows_and_count(self):
    """Where: a row per machine (its environments beside it, no other's), the builds it makes as checked, the
    environment names folded (each naming the machines that have it); a variant's builds as the code's or its own."""
    pg = self.edit("#/config/codes/bycode")
    self.step(pg, "where")
    boxes = self.field(pg, "where", "machines")
    rows = boxes.locator(".mrow")
    self.assertGreater(rows.count(), 0)
    for i in range(rows.count()):
      vals = rows.nth(i).locator("input").evaluate_all("xs => xs.map(x => x.value)")
      machines = [v for v in vals if "%" not in v]
      self.assertEqual(len(machines), 1, vals)
      self.assertTrue(all(v.startswith(machines[0] + "%") for v in vals if "%" in v), vals)
    count = pg.locator("#cfg-wherecount")
    expect(count).to_have_text(re.compile(r"^builds: 3 — "))
    self.assertEqual(set(count.inner_text().split(" — ", 1)[1].split(", ")), {"gpua%default", "gpun%default", "gpun%cuda"})
    names = pg.locator(f'{EDITOR} [data-cpanel="where"] details.envnames')
    expect(names).not_to_have_attribute("open", "")
    title = names.locator("label", has=pg.locator('input[value="default"]')).get_attribute("title")
    for m in ("gpua", "gpun", "plain"):
      self.assertIn(m, title)
    self.assertNotIn("gpun", names.locator("label", has=pg.locator('input[value="cuda"]')).get_attribute("title").replace("cuda: gpun", ""))
    boxes.locator('input[value="gpun"]').uncheck()
    expect(count).to_have_text("builds: 1 — gpua%default")
    # a variant: as the code until it has machines of its own
    self.step(pg, "variants")
    pg.locator(f'{EDITOR} [data-cfg-add="variants"]').click()
    v = pg.locator("#cfg-variants .sub[data-layer=variants]").last
    expect(v.locator(".wherecount")).to_have_text("builds: 1 (as for the code)")
    v.locator('[data-f="machines"] input[value="gpun%cuda"]').check()
    expect(v.locator(".wherecount")).to_have_text("builds: 1 — gpun%cuda")
    self.assertNoPageErrors(pg)

  def test_summary_where_counts(self):
    pg = self.edit("#/config/codes/bycode")
    self.step(pg, "summary")
    where = pg.locator("#cfg-summary tr", has=pg.locator("th", has_text=re.compile(r"^where$")))
    expect(where).to_contain_text("gpua, gpun (3 builds)")
    # every machine: how many, and none built (a machine without an environment only)
    self.step(pg, "where")
    for m in ("gpua", "gpun"):
      self.field(pg, "where", "machines").locator(f'input[value="{m}"]').uncheck()
    self.step(pg, "summary")
    expect(where).to_contain_text("every machine (6 machines, 7 builds)")  # (local, gpua, gpun twice, plain, inhm twice; not bare)
    expect(pg.locator("#cfg-summary .banner", has_text="built nowhere")).to_have_count(0)
    # only a machine without an environment: built nowhere, not Ready
    self.step(pg, "where")
    self.field(pg, "where", "machines").locator('input[value="bare"]').check()
    expect(pg.locator("#cfg-wherecount")).to_have_text("builds: 0 — built nowhere")
    self.step(pg, "summary")
    expect(where).to_contain_text("bare (0 builds)")
    expect(pg.locator("#cfg-summary .banner.warn", has_text="built nowhere: none of the machines checked has an environment")).to_have_count(1)
    expect(pg.locator("#cfg-summary")).not_to_contain_text("Ready")
    self.assertNoPageErrors(pg)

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

  def amd_option(self, pg, value):
    """The amd block's CMake options (by gpu = amd) set to value."""
    self.step(pg, "by")
    amd = self.by(pg, 0)
    if "closed" in (amd.get_attribute("class") or ""):
      amd.locator(":scope > .row").click()
    bs = amd.locator('details.bsys[data-sys="cmake"]')
    if bs.get_attribute("open") is None:
      bs.locator("summary").first.click()
    bs.locator('textarea[data-c="options"]').fill(value)

  def builds_row(self, pg):
    return pg.locator("#cfg-summary tr", has=pg.locator("th", has_text=re.compile(r"^builds$")))

  def test_summary_shows_what_changes(self):
    """An option of the amd block changed: the Summary shows the line in the file's diff, the build it makes stale (a
    link to its cell); Commands says it of the build it shows."""
    pg = self.edit("#/config/codes/stalecode")
    self.amd_option(pg, "A = 2")
    self.step(pg, "summary")
    box = pg.locator("#cfg-summary")
    expect(box.locator(".subhead", has_text="What Save changes")).to_have_count(1)
    f = box.locator(".vhfile", has_text="codes/stalecode.toml")
    expect(f).to_contain_text("changed")
    expect(f.locator(".sdiff .da", has_text=re.compile(r'\bA = "?2'))).to_have_count(1)
    row = self.builds_row(pg)
    expect(row).to_contain_text("stale with it: 1 of 3 — gpua%default")
    expect(row.locator("a", has_text="gpua%default")).to_have_attribute("href", "#stalecode@gpua%25default")
    expect(box).to_contain_text("✓ Ready")
    expect(box).not_to_contain_text("Nothing changed")
    pg.locator(f"{EDITOR} [data-cmd-open]").click()
    pg.locator("#cmd-target").select_option('["gpua%default","default"]')
    expect(pg.locator("#cmd-change")).to_have_text("· stale with this change")
    pg.locator("#cmd-target").select_option('["gpun%default","default"]')
    expect(pg.locator("#cmd-change")).to_have_text("· unchanged")
    self.assertNoPageErrors(pg)

  def test_summary_no_changes(self):
    """Untouched, its file not in the form's layout: 'Nothing changed' (in place of Ready), the layout's diff folded,
    no build stale, Save there."""
    pg = self.edit("#/config/codes/stalecode")
    self.step(pg, "summary")
    box = pg.locator("#cfg-summary")
    expect(box.locator(".banner.info")).to_have_text("Nothing changed since it was saved: Save writes it again (in the form's "
                                                     "layout, without the comments of the file).")
    expect(box).not_to_contain_text("✓ Ready")
    f = box.locator(".vhfile", has_text="codes/stalecode.toml")
    expect(f).to_contain_text("the same values")
    fold = f.locator("details")
    expect(fold.locator("summary")).to_have_text("layout only, its comments go")
    expect(fold).not_to_have_attribute("open", "")
    expect(fold.locator(".sdiff .dr", has_text="# by hand")).to_be_hidden()
    expect(self.builds_row(pg)).to_contain_text("none of its 3 builds becomes stale")
    expect(pg.locator(f'{EDITOR} .ehead button[data-cfg="save"]')).to_be_enabled()
    self.assertNoPageErrors(pg)

  def test_summary_of_a_new_code(self):
    """A new code's builds are all new: none 'becomes stale'."""
    pg = self.edit("#/config/codes/_new")
    self.field(pg, "code", "path").fill(str(self.sb.code))
    self.step(pg, "summary")
    row = self.builds_row(pg)
    expect(row).to_contain_text("new: gpua%default")
    expect(row).not_to_contain_text("stale")
    self.assertNoPageErrors(pg)

  def test_new_code_detects_and_checks(self):
    """A new code: the file it goes into is the next id's, whatever its title; its path checked as typed: the build
    system its clone has (CMake, its presets counted) chosen, what its options offer of that clone; a path not there:
    a warning under it and in the Summary (Add not refused)."""
    n = self.sb.get("/api/config")["next_id"]["codes"]
    pg = self.edit("#/config/codes/_new")
    line = pg.locator(f"{EDITOR} .ehead .meta", has_text="goes into")
    self.field(pg, "code", "title").fill("zz")
    expect(line).to_have_text(re.compile(rf"codes/{re.escape(n)}\.toml$"))
    bsys = self.field(pg, "build", "build_system")
    self.assertEqual(bsys.input_value(), "custom")
    path = self.field(pg, "code", "path")
    path.fill(str(self.sb.tmp / "pc"))
    expect(bsys).to_have_value("cmake")
    note = pg.locator(f'{EDITOR} [data-cpanel="build"] .vdetect')
    expect(note).to_contain_text("detected: CMake")
    expect(note).to_contain_text("1 preset")
    expect(pg.locator(f'{EDITOR} [data-cpanel="code"] .vwarn')).to_be_hidden()
    expect(pg.locator('#bs-cmake-options option[value="PC_FAST"]')).to_have_count(1)
    path.fill("/nonexistent/x")
    warn = pg.locator(f'{EDITOR} [data-cpanel="code"] .vwarn')
    expect(warn).to_have_text("not a directory here")
    expect(bsys).to_have_value("custom")  # (no longer detected: back to custom, as it was)
    self.step(pg, "summary")
    expect(pg.locator("#cfg-summary .banner.warn", has_text="path: /nonexistent/x is not a directory here")).to_have_count(1)
    expect(line).to_have_text(re.compile(rf"codes/{re.escape(n)}\.toml$"))
    # a build system chosen is never changed
    self.step(pg, "build")
    bsys.select_option("make")
    self.step(pg, "code")
    path.fill(str(self.sb.tmp / "pc"))
    expect(warn).to_be_hidden()
    self.assertEqual(bsys.input_value(), "make")
    self.tab(pg, "toml")  # (with what was typed: the TOML of it)
    expect(pg.locator("#cfg-raw")).to_have_value(re.compile(r'build_system = "make"'))
    self.assertNoPageErrors(pg)

  def test_inherited_shown(self):
    """Under the code's own fields, what its build ('Values of') takes from before: the environment's env lines
    (folded), which required variables a line sets, the machine's launcher as the field's placeholder."""
    pg = self.edit("#/config/codes/inhcode")
    self.step(pg, "env")
    inh = pg.locator(f'{EDITOR} [data-cpanel="env"] .inh[data-inh="env"]')
    expect(inh.locator("summary")).to_contain_text("1 line from environment default of inhm (for inhm%default)")
    expect(inh).not_to_have_attribute("open", "")
    inh.locator("summary").click()
    expect(inh.locator("pre")).to_contain_text("export FOO=1")
    req = pg.locator(f'{EDITOR} [data-cpanel="env"] .inh[data-inh="requires"]')
    expect(req).to_contain_text("set by: FOO (environment default of inhm)")
    expect(req).to_contain_text("not set by a line: BAR")
    self.field(pg, "env", "env").fill("export BAR=2")  # (its own line: BAR no longer missing; the block stays open)
    expect(req).not_to_contain_text("BAR")
    expect(inh).to_have_attribute("open", "")
    self.field(pg, "env", "vars").fill("not a var")  # (a form that cannot be read: nothing of it shown, then open again)
    expect(inh).to_have_count(0)
    pg.errors[:] = [e for e in pg.errors if "status of 400" not in e]  # (the refusal asked for)
    self.field(pg, "env", "vars").fill("")
    expect(inh).to_have_attribute("open", "")
    self.step(pg, "run")
    expect(pg.locator(f'{EDITOR} [data-cpanel="run"] .inh')).to_have_count(0)  # (no run env, no sbatch options before it)
    expect(self.field(pg, "run", "run_srun")).to_have_attribute("placeholder", re.compile(r"srun --cpu-bind=cores \(machine inhm\)"))
    expect(self.field(pg, "run", "run_launcher").locator('option[value=""]')).to_have_text("as set before (Slurm, machine inhm)")
    # another build: what that one takes
    pg.locator("#cph-target").select_option(label="inhm%two")
    sb = pg.locator(f'{EDITOR} [data-cpanel="run"] .inh[data-inh="run_sbatch"]')
    expect(sb.locator("summary")).to_have_text("inherited: 1 line from environment two of inhm (for inhm%two)")
    self.step(pg, "env")
    expect(inh.locator("summary")).to_contain_text("2 lines from environment two of inhm (for inhm%two)")
    expect(self.field(pg, "env", "wrapper")).to_have_attribute("placeholder", "as before: w2 -- (environment two of inhm)")
    expect(self.field(pg, "env", "wrapper")).to_have_attribute("title", "as before: w2 -- (environment two of inhm)")
    expect(pg.locator(f"{EDITOR} .sub .inh")).to_have_count(0)  # (only the code's own fields)
    expect(inh.locator("a")).to_have_attribute("href", "#/config/machines/inhm")
    # opened: still open on the form again, after the TOML tab
    expect(inh).to_have_attribute("open", "")
    pg.locator('#cfg-editor [data-ctab="toml"]').click()
    expect(pg.locator("#cfg-raw")).to_be_visible()
    pg.locator('#cfg-editor [data-ctab="form"]').click()
    self.step(pg, "env")
    expect(inh).to_have_attribute("open", "")
    self.assertNoPageErrors(pg)

  def test_empty_editors_look_empty(self):
    """An editor with nothing in it: a dashed frame, no line number, until something is typed (also one with no example,
    in a by block); the examples start with 'e.g.', those of needs other codes than this one."""
    pg = self.edit("#/config/codes/bycode")
    look = '''ta => { const b = ta.closest('.ced'), s = getComputedStyle(b), l = b.querySelector('.ced-hl .l');
      return [s.borderTopStyle, getComputedStyle(l, '::before').content, getComputedStyle(ta, '::placeholder').fontStyle]; }'''
    empty, typed = ["dashed", "none", "italic"], ["solid", '"1"', "italic"]
    self.step(pg, "build")
    ta = self.field(pg, "build", "pre_build")
    expect(ta).to_have_attribute("placeholder", re.compile(r"^e\.g\. "))
    self.assertEqual(ta.evaluate(look), empty)
    ta.fill("x")
    self.assertEqual(ta.evaluate(look), typed)
    ta.fill("")
    self.assertEqual(ta.evaluate(look), empty)
    expect(self.field(pg, "build", "targets")).to_have_attribute("placeholder", "e.g. app app_test")
    unset = pg.locator(f'{EDITOR} [data-cpanel="build"] details.bsys[data-sys="cmake"] [data-c="unset"]').first
    expect(unset).to_have_attribute("placeholder", "e.g. BUILD_OPENMP")
    self.step(pg, "env")
    needs = self.field(pg, "env", "needs").get_attribute("placeholder")
    others = [c for c in self.sb.get("/api/config")["codes"] if c != "bycode"]
    self.assertRegex(needs, r"^e\.g\. [\w-]+, [\w-]+$")
    self.assertTrue(set(needs[5:].split(", ")) <= set(others), needs)
    self.step(pg, "by")
    by = self.by(pg, 0)
    by.locator(":scope > .row").click()
    by.locator('[data-lfadd="pre_build"]').click()
    ta = by.locator('[data-f="pre_build"]')
    self.assertEqual(ta.evaluate(look), empty)
    ta.fill("x")
    self.assertEqual(ta.evaluate(look), typed)
    self.assertNoPageErrors(pg)

  def test_pre_configure_only_with_a_configure_step(self):
    """make has no configure step: the code's pre configure is not there until a configure is written by hand (also in a
    layer); one with lines stays and says that they never run, a variant's too."""
    pg = self.edit("#/config/codes/mkcode")
    self.step(pg, "build")
    pre, conf = self.field(pg, "build", "pre_configure"), self.field(pg, "build", "configure")
    label = pg.locator(f'{EDITOR} [data-cpanel="build"] .fields > label', has_text=re.compile("^pre configure$"))
    expect(self.field(pg, "build", "pre_build")).to_be_visible()
    expect(pre).to_be_hidden()
    expect(label).to_be_hidden()
    pg.locator(f"{EDITOR} [data-bh-all]").click()
    conf.fill("./configure")
    expect(pre).to_be_visible()
    expect(label).to_be_visible()
    conf.fill("")
    expect(pre).to_be_hidden()
    # written in a variant: a step too
    self.step(pg, "variants")
    pg.locator(f'{EDITOR} [data-cfg-add="variants"]').click()
    v = pg.locator("#cfg-variants .sub").last
    v.locator('[data-lfadd="configure"]').click()
    v.locator('[data-f="configure"]').fill("./configure")
    self.step(pg, "build")
    expect(pre).to_be_visible()
    # the build system: cmake has one, custom only what is written
    self.step(pg, "variants")
    v.locator('[data-f="configure"]').fill("")
    self.step(pg, "build")
    expect(pre).to_be_hidden()
    self.field(pg, "build", "build_system").select_option("cmake")
    expect(pre).to_be_visible()
    self.field(pg, "build", "build_system").select_option("custom")
    expect(pre).to_be_hidden()
    self.assertNoPageErrors(pg)
    # lines in it: it stays, with why they do nothing
    pg = self.edit("#/config/codes/mkpre")
    self.step(pg, "build")
    pre = self.field(pg, "build", "pre_configure")
    err = pg.locator(f'{EDITOR} [data-cpanel="build"] .fields > div', has=pg.locator('[data-f="pre_configure"]')).locator(".verr")
    expect(pre).to_be_visible()
    expect(err).to_contain_text("no configure step")
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="build"]')).to_have_class(HASERR)
    verr = pg.locator("#cfg-variants .sub .verr.conf")
    expect(verr).to_contain_text("no configure step")
    pre.fill("")  # (the cursor in it: it stays)
    expect(err).to_have_count(0)
    expect(pre).to_be_visible()
    pre.fill("echo hi")
    expect(err).to_have_count(1)
    pg.locator(f"{EDITOR} [data-bh-all]").click()
    self.field(pg, "build", "configure").fill("./configure")
    expect(err).to_have_count(0)
    expect(verr).to_have_count(0)
    self.assertNoPageErrors(pg)

  def test_build_type_after_build_system(self):
    """custom: the build type right after the build system, before pre configure and configure; cmake: in its box."""
    pg = self.edit("#/config/codes/bycode")
    self.step(pg, "build")
    sys, bt = self.field(pg, "build", "build_system"), self.field(pg, "build", "build_type")
    in_box = "e => { const d = e.closest('details.bsys'); return d && d.dataset.sys; }"
    self.assertEqual(bt.evaluate(in_box), "cmake")
    sys.select_option("custom")
    self.assertIsNone(bt.evaluate(in_box))
    expect(bt).to_be_visible()
    order = pg.evaluate("""() => { const p = document.querySelector('#cfg-editor [data-cpanel="build"]'), f = k => p.querySelector(`[data-f="${k}"]`);
      const after = (a, b) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
      const label = f('build_type').closest('.fields > div').previousElementSibling;
      return [label.textContent, after(f('build_system'), label), after(label, f('pre_configure')), after(label, f('configure')), after(label, f('targets'))]; }""")
    self.assertEqual(order, ["build type", True, True, True, True])
    sys.select_option("cmake")
    self.assertEqual(bt.evaluate(in_box), "cmake")
    self.assertNoPageErrors(pg)

  def test_tunnel_help_folded(self):
    """The tunnel's long explanation: folded, the field in sight without scrolling; open where a tunnel is set."""
    pg = self.edit("#/config/codes/bycode")
    pg.set_viewport_size({"width": 1280, "height": 800})
    self.step(pg, "tunnel")
    more = pg.locator(f'{EDITOR} [data-cpanel="tunnel"] details.tunmore')
    expect(more).not_to_have_attribute("open", "")
    expect(pg.locator(f'{EDITOR} [data-cpanel="tunnel"] .tunhelp').first).to_contain_text("With a tunnel the build's downloads go out")
    expect(more.locator("li").first).to_be_hidden()
    box = self.field(pg, "tunnel", "tunnel").bounding_box()
    self.assertLess(box["y"] + box["height"], 800)
    self.assertEqual(pg.evaluate("scrollY"), 0)
    more.locator("summary").click()
    expect(more.locator("li").first).to_be_visible()
    pg = self.edit("#/config/codes/tuncode")
    self.step(pg, "tunnel")
    expect(pg.locator(f'{EDITOR} [data-cpanel="tunnel"] details.tunmore')).to_have_attribute("open", "")
    self.assertNoPageErrors(pg)

  def test_values_follow_the_open_block(self):
    """Opening a by, on or variant block: the values shown are of a build it is for (not with its Remove
    or its ▸ focused), also once what it is for changes; a build chosen by hand stays, until another code is opened."""
    pg = self.edit("#/config/codes/bycode")
    shown = pg.locator("#cph-target")
    expect(shown).to_have_value('["gpua%default","default"]')
    self.step(pg, "by")
    row = lambda i: self.by(pg, i).locator(":scope > .row .subtog")
    row(1).click()
    expect(shown).to_have_value('["gpun%default","default"]')
    row(0).click()
    expect(shown).to_have_value('["gpua%default","default"]')
    self.by(pg, 0).locator("[data-key2]").fill("nvidia")  # (as typed)
    expect(shown).to_have_value('["gpun%default","default"]')
    self.by(pg, 0).locator("[data-key2]").fill("amd")
    expect(shown).to_have_value('["gpua%default","default"]')
    for e in (self.by(pg, 1).locator("[data-cfg-rm]"), row(1)):
      e.focus()
      pg.wait_for_timeout(300)
      expect(shown).to_have_value('["gpua%default","default"]')
    self.by(pg, 1).locator('[data-sys="cmake"] [data-c="options"]').focus()  # (into a block already open)
    expect(shown).to_have_value('["gpun%default","default"]')
    row(0).click()  # (closed, opened: the focus in none; then back into the one that had it)
    row(0).click()
    expect(shown).to_have_value('["gpua%default","default"]')
    self.by(pg, 1).locator('[data-sys="cmake"] [data-c="options"]').focus()
    expect(shown).to_have_value('["gpun%default","default"]')
    # on a machine: in its first environment; in one of them: that one
    self.step(pg, "on")
    pg.locator("#cfg-add-on").select_option("gpua")
    pg.locator(f'{EDITOR} [data-cfg-add="on"]').click()
    on = pg.locator("#cfg-on .sub").last
    on.locator("[data-key]").focus()
    expect(shown).to_have_value('["gpua%default","default"]')
    on.locator("[data-key]").select_option("gpun%cuda")
    expect(shown).to_have_value('["gpun%cuda","default"]')
    # the build shown stays where the block is for it too (here not the first of it, gpun%default)
    self.step(pg, "by")
    with pg.expect_response(lambda r: r.url.endswith("/api/config/explain")):
      self.by(pg, 1).locator('[data-sys="cmake"] [data-c="options"]').fill("CUDA = true")
    expect(shown).to_have_value('["gpun%cuda","default"]')
    # a variant: on the machine shown where it is built there, else on its first; its name as typed
    self.step(pg, "variants")
    pg.locator(f'{EDITOR} [data-cfg-add="variants"]').click()
    v = pg.locator("#cfg-variants .sub").last
    v.locator("[data-key]").fill("dbg")
    expect(shown).to_have_value('["gpun%cuda","dbg"]')
    # chosen by hand: it stays
    shown.select_option('["gpun%cuda","default"]')
    self.step(pg, "by")
    row(0).click()
    with pg.expect_response(lambda r: r.url.endswith("/api/config/explain")):
      row(0).click()
      self.by(pg, 0).locator('[data-sys="cmake"] [data-c="options"]').fill("HIP = OFF")
    expect(shown).to_have_value('["gpun%cuda","default"]')
    # another code: it follows again
    pg.once("dialog", lambda d: d.accept())
    pg.locator('#cfg-list a[href="#/config/codes/stalecode"]').click()
    expect(pg.locator(f"{EDITOR} .idchip")).to_have_text("id stalecode")
    self.step(pg, "by")
    expect(shown).to_have_value('["gpun%cuda","default"]')  # (the one chosen last)
    row(0).click()
    expect(shown).to_have_value('["gpua%default","default"]')
    self.assertNoPageErrors(pg)

  def test_values_not_moved_by_marks(self):
    """A block the marks open (an error in it) does not change the build shown."""
    pg = self.edit("#/config/codes/btcode")
    expect(pg.locator("#cfg-variants .sub:not(.closed)")).to_have_count(1)
    expect(pg.locator("#cph-target option")).to_have_count(2)
    pg.wait_for_timeout(700)
    expect(pg.locator("#cph-target")).to_have_value('["gpua%default","default"]')
    self.assertNoPageErrors(pg)

  def test_collapsed_rows_say_what(self):
    """A closed block's line: the values it sets, long ones cut, all of them in its title; the builds it is for too."""
    pg = self.edit("#/config/codes/bycode")
    self.step(pg, "by")
    amd, default = self.by(pg, 0), self.by(pg, 1)
    line = amd.locator(":scope > .row .subsum")
    expect(line).to_have_text("CMake: options HIP=ON")
    expect(line).to_have_attribute("title", "CMake: options HIP=ON")
    expect(default.locator(".bymatch")).to_have_attribute("title", "for\ngpun%default\ngpun%cuda")
    amd.locator(":scope > .row .subtog").click()
    long = "x" * 60
    amd.locator('[data-sys="cmake"] [data-c="options"]').fill(f"HIP = true\nLONG = {long}")
    amd.locator('[data-lfadd="pre_build"]').click()
    amd.locator('[data-f="pre_build"]').fill("echo one\necho two")
    amd.locator(":scope > .row .subtog").click()
    expect(line).to_have_text(f"CMake: options HIP=true LONG={'x' * 39}… · pre build: echo one …")
    expect(line).to_have_attribute("title", f"CMake: options HIP=true LONG={long}\npre build: echo one\necho two")
    self.assertNoPageErrors(pg)

  def test_commands_drawer_leaves_room(self):
    """Commands open on a narrower page: the list makes room for the form; its width dragged at its left edge, kept; on
    a narrow one over the form; closed, the list is there again."""
    pg = self.edit("#/config/codes/bycode")
    width = lambda s: pg.locator(s).bounding_box()["width"]  # noqa: E731
    kept = lambda: pg.evaluate("localStorage.getItem('shipyard.cmdw')")  # noqa: E731
    def drag(dx):
      b = pg.locator(".cmdgrip").bounding_box()
      x, y = b["x"] + b["width"] / 2, b["y"] + 300
      pg.mouse.move(x, y)
      pg.mouse.down()
      pg.mouse.move(x + dx / 2, y)
      pg.mouse.move(x + dx, y)
      pg.mouse.up()
    pg.set_viewport_size({"width": 1280, "height": 850})
    btn, lst, panel = pg.locator(f"{EDITOR} [data-cmd-open]"), pg.locator("#cfg-list"), pg.locator("#cmdpanel")
    expect(lst).to_be_visible()
    btn.click()
    expect(panel).to_be_visible()
    expect(lst).to_be_hidden()
    self.assertGreaterEqual(width(f"{EDITOR} .smain"), 560)
    w = width("#cmdpanel")
    drag(0)  # (a click: nothing)
    self.assertIsNone(kept())
    drag(-100)
    self.assertAlmostEqual(width("#cmdpanel"), w + 100, delta=3)
    self.assertEqual(int(kept()), round(width("#cmdpanel")))
    right = pg.locator("#cfg-editor").bounding_box()
    self.assertLessEqual(right["x"] + right["width"], panel.bounding_box()["x"])  # (the form beside it, not under it)
    pg.reload()
    btn.click()
    expect(panel).to_be_visible()
    self.assertAlmostEqual(width("#cmdpanel"), w + 100, delta=3)
    drag(900)  # (not below 320)
    self.assertAlmostEqual(width("#cmdpanel"), 320, delta=1)
    drag(-1000)  # (nor over 70 %)
    self.assertAlmostEqual(width("#cmdpanel"), 1280 * .7, delta=1)
    pg.locator(".cmdgrip").dblclick(position={"x": 4, "y": 300})
    self.assertAlmostEqual(width("#cmdpanel"), w, delta=1)
    self.assertIsNone(kept())
    # another view: its own width, the drawer is the form's
    pg.locator("#nav-builds").click()
    expect(pg.locator("#v-builds")).to_be_visible()
    self.assertEqual(pg.locator("#v-builds").evaluate("e => getComputedStyle(e).marginRight"), "0px")
    pg.go_back()
    expect(panel).to_be_visible()
    pg.set_viewport_size({"width": 1600, "height": 850})
    expect(lst).to_be_visible()
    pg.set_viewport_size({"width": 1000, "height": 850})
    self.assertGreater(width("#cfg-editor"), 900)
    pg.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    expect(lst).to_be_visible()
    self.assertNoPageErrors(pg)

  def test_save_says_which_builds_go_stale(self):
    pg = self.edit("#/config/codes/savedcode")
    self.amd_option(pg, "A = 3")
    self.step(pg, "summary")
    expect(self.builds_row(pg)).to_contain_text("stale with it: 1 of 3")
    self.save(pg)
    expect(pg.locator("#toasts .toast").last).to_contain_text("1 build stale: savedcode on gpua%default.")
    self.assertNoPageErrors(pg)


if __name__ == "__main__":
  unittest.main()
