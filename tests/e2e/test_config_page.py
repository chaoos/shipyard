"""The configuration pages: the editors of a machine and a code (#/config/machines/NAME, #/config/codes/NAME), the
form and its save (the TOML file on disk changes, what the form does not show stays), the TOML tab (comments stay),
what is refused (nothing written), a new machine and a new code, deleting one, the History of each (its versions,
what each changed, restoring one; a removed one restored from the list), and the configuration read again by the
server when its files change on disk."""

import os
import re
import time
import tomllib
import unittest

from tests.e2e.base import PageTest, expect
from tests.e2e.cfghelp import EDITOR, ON, ConfigHelpers


def bump(p):
  """Its modification time clearly later (the server reads a file again when its time changed)."""
  t = time.time() + 2
  os.utime(p, (t, t))


class ConfigPageTest(ConfigHelpers, PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    # machines and codes of their own for the tests that change or remove them (local and demo stay as they are)
    for name in ("spare", "spare2", "outside", "oldname", "stale", "live", "mdbox"):
      sb.write(f"machines/{name}.toml", f"""\
        [machines.{name}]
        root = "{sb.tmp / (name + '-root')}"
        jobs = 1
        [machines.{name}.envs.default]
        """)
    sb.write("codes/tomlcode.toml", f"""\
      # a comment of the file
      [codes.tomlcode]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"  # the generated commands
      """)
    sb.write("codes/formcode.toml", f"""\
      [codes.formcode]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      [codes.formcode.cmake]
      options = {{ DEMO_FLAG = "ON" }}
      """)
    sb.write("codes/markcode.toml", f"""\
      [codes.markcode]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      [codes.markcode.cmake]
      generator = "Ninja"  # (before options: not in the order of the form's fields)
      options = {{ DEMO_FLAG = "ON" }}
      """)
    sb.write("codes/boxcode.toml", f"""\
      [codes.boxcode]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      """)
    sb.write("codes/mdcode.toml", f"""\
      [codes.mdcode]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      """)
    # a machine and a code with titles (shown by them; files keep the ids)
    sb.write("machines/titled.toml", f"""\
      [machines.titled]
      title = "Titled box"
      root = "{sb.tmp / 'titled-root'}"
      [machines.titled.envs.default]
      """)
    sb.write("machines/rooted.toml", """\
      [machines.rooted]
      root = "$HOME/rooted"
      [machines.rooted.envs.default]
      """)
    sb.write("codes/titledcode.toml", f"""\
      [codes.titledcode]
      title = "Titled code"
      path = "{sb.code}"
      machines = ["titled"]
      build = "make"
      [codes.titledcode.on."titled%default"]
      wrapper = "nice --"
      [codes.titledcode.variants.v]
      machines = ["titled"]
      """)
    # a machine written by hand (jobs before root: not the form's order), for the Summary of what Save changes only
    sb.write("machines/sumbox.toml", f"""\
      [machines.sumbox]
      jobs = 1
      root = "{sb.tmp / 'sumbox-root'}"
      [machines.sumbox.envs.default]
      """)
    # a machine of two environments, a code built on it, a study that runs on one of them (removing it: the Summary says so)
    sb.write("machines/twoenv.toml", f"""\
      [machines.twoenv]
      root = "{sb.tmp / 'twoenv-root'}"
      [machines.twoenv.envs.default]
      [machines.twoenv.envs.two]
      """)
    sb.write("codes/twoenvcode.toml", f"""\
      [codes.twoenvcode]
      path = "{sb.code}"
      machines = ["twoenv"]
      build_system = "cmake"
      """)
    sb.add_study("twoenvstudy", """\
      name = "twoenvstudy"
      code = "twoenvcode"
      targets = ["twoenv%two"]
      script = "job.sh"

      [axes]
      n = [1]
      """)
    # what the list says under a title: a machine's host, description, environments; a code's path (only listed)
    sb.write("machines/metabox.toml", f"""\
      [machines.metabox]
      host = "metabox.invalid"
      root = "{sb.tmp / 'metabox-root'}"
      [machines.metabox.envs.default]
      [machines.metabox.envs.gnu]
      """)
    sb.write("machines/metahere.toml", f"""\
      [machines.metahere]
      root = "{sb.tmp / 'metahere-root'}"
      [machines.metahere.envs.default]
      """)
    sb.write("codes/deepcode.toml", f"""\
      [codes.deepcode]
      path = "{sb.tmp}/x/y/z/proj"
      machines = ["titled"]
      build = "make"
      """)
    # a code with a variant that does not resolve, as saved
    sb.write("codes/presetcode.toml", f"""\
      [codes.presetcode]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      [codes.presetcode.variants.mine.cmake]
      preset = "nosuch"
      """)

  # the editors as they open
  def test_machine_editor_shows_its_settings(self):
    pg = self.edit("#/config/machines/local")
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Machine local")
    expect(pg.locator(f'#cfg-list a.item[href="#/config/machines/local"]')).to_have_class(ON)
    expect(pg.locator(EDITOR)).to_contain_text(str(self.cfg("machines/local.toml")))
    expect(self.field(pg, "machine", "root")).to_have_value(str(self.sb.root))
    expect(self.field(pg, "machine", "host")).to_have_value("")
    self.step(pg, "builds")
    expect(self.field(pg, "builds", "jobs")).to_have_value("2")
    # its environment default, a block of the form (in the step Build environments)
    self.step(pg, "envs")
    expect(pg.locator('#cfg-envs .sub[data-layer="envs"] [data-key]')).to_have_value("default")
    # every machine and code in the list
    for href in ("#/config/machines/spare", "#/config/codes/demo", "#/config/codes/tomlcode"):
      expect(pg.locator(f'#cfg-list a.item[href="{href}"]')).to_have_count(1)

  def test_code_editor_shows_its_settings(self):
    pg = self.edit("#/config/codes/demo")
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Code demo")
    expect(self.field(pg, "code", "title")).to_have_value("")  # (none: its id shown)
    expect(self.field(pg, "code", "title")).to_have_attribute("placeholder", "demo")
    expect(pg.locator(f"{EDITOR} .idchip")).to_have_text("id demo")
    expect(self.field(pg, "code", "path")).to_have_value(str(self.sb.code))
    self.step(pg, "where")
    boxes = self.field(pg, "where", "machines").locator("input[type=checkbox]")
    expect(boxes.and_(pg.locator('[value="local"]'))).to_be_checked()
    expect(boxes.and_(pg.locator('[value="spare"]'))).not_to_be_checked()
    self.step(pg, "build")
    expect(self.field(pg, "build", "build_system")).to_have_value("cmake")

  # the form
  def test_form_save_writes_the_file_and_keeps_the_rest(self):
    """A description typed into the form of local: its file has it; root, jobs, run and the environment stay."""
    f = self.cfg("machines/local.toml")
    before = tomllib.loads(f.read_text())["machines"]["local"]
    pg = self.edit("#/config/machines/local")
    self.field(pg, "machine", "description").fill("The machine *here*")
    self.assertEqual(self.save(pg)["file"], str(f))
    after = tomllib.loads(f.read_text())["machines"]["local"]
    self.assertEqual(after["description"], "The machine *here*")
    for k in ("root", "jobs", "run", "envs"):
      self.assertEqual(after.get(k), before.get(k), k)
    # the server has it, and the save is a version of it
    self.assertEqual(self.sb.get("/api/config")["machines"]["local"]["form"]["description"], "The machine *here*")
    v = self.history("machines", "local")[0]
    self.assertEqual(v["origin"], "form")
    self.assertIn('description = "The machine *here*"', v["changes"])
    expect(self.field(pg, "machine", "description")).to_have_value("The machine *here*")

  def test_code_form_save_keeps_what_it_does_not_change(self):
    """A build type set in the form of a code: written; its path, machines, build system and CMake options stay."""
    f = self.cfg("codes/formcode.toml")
    before = tomllib.loads(f.read_text())["codes"]["formcode"]
    pg = self.edit("#/config/codes/formcode")
    self.step(pg, "build")
    self.field(pg, "build", "build_type").fill("Debug")
    self.save(pg)
    after = tomllib.loads(f.read_text())["codes"]["formcode"]
    self.assertEqual(after, {**before, "build_type": "Debug"})
    self.assertEqual(self.history("codes", "formcode")[0]["origin"], "form")

  def test_code_form_machines_checked_are_saved(self):
    """The machines a code builds on, checked and unchecked in the form: written as its machines; its builds matrix
    has it on the one checked."""
    f = self.cfg("codes/boxcode.toml")
    pg = self.edit("#/config/codes/boxcode")
    self.step(pg, "where")
    boxes = self.field(pg, "where", "machines").locator("input[type=checkbox]")
    boxes.and_(pg.locator('[value="spare2"]')).check()
    boxes.and_(pg.locator('[value="local"]')).uncheck()
    self.save(pg)
    after = tomllib.loads(f.read_text())["codes"]["boxcode"]
    self.assertEqual(after["machines"], ["spare2"])
    self.assertEqual(after["path"], str(self.sb.code))
    self.assertEqual(self.sb.get("/api/config")["codes"]["boxcode"]["form"]["machines"], ["spare2"])
    v = self.history("codes", "boxcode")[0]
    self.assertEqual(v["origin"], "form")
    self.assertTrue(any("machines" in c for c in v["changes"]), v["changes"])
    expect(boxes.and_(pg.locator('[value="spare2"]'))).to_be_checked()  # (the editor shown again, as saved)
    expect(boxes.and_(pg.locator('[value="local"]'))).not_to_be_checked()

  def test_where_and_on_show_titles(self):
    """A code's Where checks, its on blocks and its Summary (a variant's machines too) name machines by title; the
    values, and the file saved, by id."""
    f = self.cfg("codes/titledcode.toml")
    pg = self.edit("#/config/codes/titledcode")
    self.step(pg, "where")
    box = self.field(pg, "where", "machines").locator("label", has=pg.locator('input[value="titled"]'))
    expect(box).to_have_text("Titled box")
    expect(box.locator("input")).to_be_checked()
    self.step(pg, "on")
    sel = pg.locator(f"{EDITOR} #cfg-on .sub select[data-key]")
    expect(sel).to_have_value("titled%default")
    expect(sel.locator("option:checked")).to_have_text("Titled box%default")
    expect(sel.locator('option[value="titled"]')).to_have_text("Titled box")
    expect(pg.locator(f"{EDITOR} #cfg-add-on option[value='titled%default']")).to_have_text("Titled box%default")
    self.step(pg, "summary")
    expect(pg.locator("#cfg-summary")).to_contain_text("Titled box%default")
    expect(pg.locator("#cfg-summary tr", has_text="variants")).to_contain_text("machines Titled box")  # (a variant's machines too)
    self.step(pg, "env")
    self.field(pg, "env", "wrapper").fill("time --")
    self.save(pg)
    c = tomllib.loads(f.read_text())["codes"]["titledcode"]
    self.assertEqual((c["machines"], list(c["on"]), c["variants"]["v"]["machines"]), (["titled"], ["titled%default"], ["titled"]))
    self.assertEqual(c["wrapper"], "time --")
    self.assertIn('machines = ["titled"]', f.read_text())

  def test_title_in_the_form_changes_only_the_title(self):
    """A title typed: the same file, id and address; the list, the heading and the state show it."""
    f = self.cfg("machines/oldname.toml")
    pg = self.edit("#/config/machines/oldname")
    self.field(pg, "machine", "title").fill("New name")
    r = self.save(pg)
    self.assertEqual((r["id"], r["title"], r["file"]), ("oldname", "New name", str(f)))
    m = tomllib.loads(f.read_text())["machines"]
    self.assertEqual(list(m), ["oldname"])
    self.assertEqual(m["oldname"]["title"], "New name")
    self.assertTrue(f.read_text().startswith('[machines.oldname]\ntitle = "New name"\n'))
    self.assertEqual(m["oldname"]["root"], str(self.sb.tmp / "oldname-root"))
    expect(pg).to_have_url(re.compile(r"#/config/machines/oldname$"))
    item = pg.locator('#cfg-list a.item[href="#/config/machines/oldname"]')
    expect(item).to_contain_text("New name")
    expect(item).to_have_attribute("title", "id oldname\n1 env")
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Machine New name")
    expect(pg.locator(f"{EDITOR} .idchip")).to_have_text("id oldname")
    vs = self.history("machines", "oldname")
    self.assertEqual([v["origin"] for v in vs], ["form", "found"])
    self.assertIn('title = "New name"', vs[0]["changes"])
    self.assertEqual(self.sb.get("/api/state")["titles"]["machines"]["oldname"], "New name")
    # a title that is no word of a spec: the CLI names it by its id
    expect(pg.locator(f"{EDITOR} [data-clinote]")).to_contain_text("the CLI names it by its id, oldname")
    self.field(pg, "machine", "title").fill("Newname")
    expect(pg.locator(f"{EDITOR} [data-clinote]")).to_have_text("")

  def test_form_refuses_what_is_not_valid(self):
    """max_builds 0, and a title that is another's id: refused with the reason; the file as it was."""
    f = self.cfg("machines/local.toml")
    text = f.read_text()
    n = len(self.history("machines", "local"))
    pg = self.edit("#/config/machines/local")
    self.step(pg, "builds")
    self.field(pg, "builds", "max_builds").fill("0")
    self.save_refused(pg, "max_builds")
    self.field(pg, "builds", "max_builds").fill("")
    self.step(pg, "machine")
    self.field(pg, "machine", "title").fill("spare")
    self.save_refused(pg, "is the id of machine spare")
    self.assertEqual(f.read_text(), text)
    self.assertEqual(len(self.history("machines", "local")), n)
    self.assertIn("local", self.sb.get("/api/config")["machines"])

  def test_refused_save_leaves_an_error_toast(self):
    """A code titled as another code's id: refused; the reason also in an error toast, which stays."""
    pg = self.edit("#/config/codes/boxcode")
    self.field(pg, "code", "title").fill("tomlcode")
    self.save_refused(pg, "tomlcode")
    t = pg.locator('#toasts .toast[role="alert"]')
    expect(t).to_have_count(1)
    expect(t).to_contain_text("tomlcode")

  def test_bad_values_are_marked_at_the_field(self):
    """Values the page checks as typed (a title that is another's id, max_builds, an environment's vars and name): each
    field red with its message under it, its step '!', a block with one open; nothing saved. Put right, the marks go."""
    f = self.cfg("machines/local.toml")
    text = f.read_text()
    pg = self.edit("#/config/machines/local")
    saves = []
    pg.on("request", lambda r: r.method == "POST" and r.url.endswith("/api/config/machines/local") and saves.append(r.url))
    tab = lambda s: pg.locator(f'{EDITOR} .csteps [data-cstep="{s}"]')  # noqa: E731
    bad = re.compile(r"\bhaserr\b")
    title = self.field(pg, "machine", "title")
    title.fill("spare")
    expect(title).to_have_class(re.compile(r"\binvalid\b"))
    expect(pg.locator(f'{EDITOR} [data-cpanel="machine"] .verr.cli')).to_have_text("\"spare\" is the id of machine spare (titles are unique, and no other's id)")
    expect(tab("machine")).to_have_class(bad)
    self.step(pg, "builds")
    mb = self.field(pg, "builds", "max_builds")
    mb.fill("-3")
    expect(mb).to_have_class(re.compile(r"\binvalid\b"))
    expect(tab("builds")).to_have_class(bad)
    pg.wait_for_timeout(1000)  # (the draft check's answer, which says it too: not said twice)
    expect(pg.locator(f'{EDITOR} [data-cpanel="builds"] .verr')).to_have_text(["a number, 1 or more"])
    self.step(pg, "envs")
    block = pg.locator('#cfg-envs .sub[data-layer="envs"]').first
    expect(block).to_have_class(re.compile(r"\bclosed\b"))
    pg.evaluate("""() => { const t = document.querySelector('#cfg-envs .sub [data-f="vars"]');
      t.value = 'this is not a var'; t.dispatchEvent(new Event('input', {bubbles: true})); }""")  # (closed: typed in as a script would)
    expect(tab("envs")).to_have_class(bad)
    expect(block).not_to_have_class(re.compile(r"\bclosed\b"))
    expect(block.locator(".verr.cli")).to_have_text("line 1: expected name = value")
    name = block.locator("[data-key]")
    name.fill("/x")
    expect(name).to_have_class(re.compile(r"\binvalid\b"))
    expect(block.locator(":scope > .verr.cli")).to_contain_text("letters, digits")
    name.fill("default")
    expect(name).not_to_have_class(re.compile(r"\binvalid\b"))
    block.locator('[data-f="vars"]').fill("a = 1")
    expect(tab("envs")).not_to_have_class(bad)
    self.step(pg, "builds")
    mb.fill("")
    expect(tab("builds")).not_to_have_class(bad)
    expect(tab("machine")).to_have_class(bad)
    pg.wait_for_timeout(800)  # (the draft check's answers in)
    self.assertEqual((saves, f.read_text()), ([], text))
    self.drop_failed_requests(pg, r"/api/config(-draft)?/")

  def test_server_error_goes_to_its_field(self):
    """A value only the server refuses (a flags line): Save's error at its field, on its step (shown), the cursor in
    it, the message without the machine it names; typed in, it goes."""
    pg = self.edit("#/config/machines/spare")
    self.step(pg, "builds")
    fl = self.field(pg, "builds", "flags")
    fl.fill("zz = -O3")
    self.step(pg, "machine")
    self.save_refused(pg, "flags, line 1")
    expect(pg.locator(f'{EDITOR} [data-cpanel="builds"]')).to_be_visible()
    expect(fl).to_have_class(re.compile(r"\binvalid\b"))
    expect(fl).to_be_focused()
    msg = pg.locator(f'{EDITOR} [data-cpanel="builds"] .verr.srv')
    expect(msg).to_contain_text("flags, line 1: KIND = -flag")
    self.assertFalse(msg.text_content().startswith("machines."), msg.text_content())
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="builds"]')).to_have_class(re.compile(r"\bhaserr\b"))
    fl.fill("cxx = -O3")
    expect(fl).not_to_have_class(re.compile(r"\binvalid\b"))
    expect(msg).to_have_count(0)
    self.drop_failed_requests(pg, r"/api/config(-draft)?/")

  def test_draft_error_at_its_field(self):
    """A value only the server refuses, in a run environment: the draft check's error at its field as typed, its block
    opened, its step '!'; put right, gone."""
    pg = self.edit("#/config/machines/spare/runenvs")
    block = pg.locator('#cfg-runenvs .sub[data-layer="runenvs"]').first
    block.locator(".subtog").click()
    sb = block.locator('[data-f="run_sbatch"]')
    sb.fill("account=x")
    msg = block.locator(".verr.srv")
    expect(msg).to_contain_text("run: sbatch options, line 1: 'account=x' is no option", timeout=3000)
    expect(sb).to_have_class(re.compile(r"\binvalid\b"))
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="runenvs"]')).to_have_class(re.compile(r"\bhaserr\b"))
    sb.fill("--account=x")
    expect(msg).to_have_count(0, timeout=3000)
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="runenvs"]')).not_to_have_class(re.compile(r"\bhaserr\b"), timeout=3000)

  def test_leaving_changes_not_saved_asks_first(self):
    """Another one chosen with changes not saved: asked first; dismissed, the changes stay; accepted, they are gone
    (nothing written)."""
    f = self.cfg("machines/local.toml")
    text = f.read_text()
    pg = self.edit("#/config/machines/local")
    self.field(pg, "machine", "root").fill("/elsewhere")
    asked = []
    pg.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    self.until(pg, lambda: asked, msg="the question")
    self.assertIn("Discard the changes", asked[0])
    self.assertTrue(pg.evaluate("location.hash").endswith("/config/machines/local"))
    expect(self.field(pg, "machine", "root")).to_have_value("/elsewhere")
    # accepted: the code's editor, the machine as it was; asked once (not again as the hash changes)
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept()))
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Code demo")
    pg.wait_for_timeout(500)
    self.assertEqual(len(asked), 2, asked)
    self.assertEqual(f.read_text(), text)
    # back to the machine: as it is, and nothing to ask about when leaving it unchanged
    n = len(asked)
    pg.locator('#cfg-list a.item[href="#/config/machines/local"]').click()
    expect(self.field(pg, "machine", "root")).to_have_value(str(self.sb.root))
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Code demo")
    self.assertEqual(len(asked), n)

  def test_leaving_changes_not_saved_for_a_new_one_asks_once(self):
    """+ New with changes not saved: asked once (not again as the hash changes), then the new one's editor."""
    f = self.cfg("machines/local.toml")
    text = f.read_text()
    pg = self.edit("#/config/machines/local")
    self.field(pg, "machine", "root").fill("/elsewhere")
    asked = []
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept()))
    pg.locator('#cfg-list [data-cfg-new="machines"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("New machine")
    pg.wait_for_timeout(500)
    self.assertEqual(len(asked), 1, asked)
    self.assertIn("Discard the changes", asked[0])
    self.assertEqual(f.read_text(), text)

  def test_add_again_begins_anew(self):
    """+ New while a new one's form is shown, filled in: asked once, then the form empty, on its first step or another;
    refused: as typed."""
    for kind, step in (("machines", "machine"), ("codes", "code")):
      pg = self.edit(f"#/config/{kind}/_new")
      asked, yes = [], [False]
      pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if yes[0] else d.dismiss()))
      add, title = pg.locator(f'#cfg-list [data-cfg-new="{kind}"]'), self.field(pg, step, "title")
      title.fill("typed")
      add.click()
      expect(title).to_have_value("typed")
      yes[0] = True
      add.click()
      expect(title).to_have_value("")
      add.click()  # (nothing typed: not asked)
      self.assertEqual(len(asked), 2, asked)
      title.fill("typed")
      self.step(pg, "summary")
      add.click()
      expect(title).to_be_visible()
      expect(title).to_have_value("")
      self.assertEqual(len(asked), 3, asked)

  def test_changes_not_saved_the_one_shown_or_a_removed_one_clicked(self):
    """The one shown clicked with changes not saved: asked once; dismissed, they stay; accepted, it is shown as saved.
    A removed one clicked: its history opened, not asked (nothing left); the changes still asked about when leaving."""
    raw = f'[machines.goner]\nroot = "{self.sb.tmp / "goner-root"}"\n[machines.goner.envs.default]\n'
    self.sb.post("/api/config/machines", {"raw": raw})
    self.sb.post("/api/config/machines/goner/delete", {})
    root = str(self.sb.root)
    pg = self.edit("#/config/machines/local")
    item = pg.locator('#cfg-list a.item[href="#/config/machines/local"]')
    self.field(pg, "machine", "root").fill("/elsewhere")
    asked = []
    pg.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    item.click()
    self.until(pg, lambda: asked, msg="the question")
    pg.wait_for_timeout(300)
    self.assertEqual(len(asked), 1, asked)
    expect(self.field(pg, "machine", "root")).to_have_value("/elsewhere")
    pg.once("dialog", lambda d: (asked.append(d.message), d.accept()))
    item.click()
    expect(self.field(pg, "machine", "root")).to_have_value(root)
    self.assertEqual(len(asked), 2, asked)
    # unchanged now: the one shown clicked again, nothing asked, nothing shown anew
    item.click()
    pg.wait_for_timeout(300)
    self.assertEqual(len(asked), 2, asked)
    # a removed one: its history, not asked; the changes stay changed (asked when leaving them)
    self.field(pg, "machine", "root").fill("/elsewhere")
    pg.on("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    pg.locator("#cfg-list details.cfgdel summary").click()
    pg.locator('#cfg-list [data-hdel="machines"][data-hkey="goner"]').click()
    expect(pg.locator("#vhist-dlg tr[data-hv]").first).to_be_visible()
    self.assertEqual(len(asked), 2, asked)
    pg.locator("#vhist-dlg [data-hclose]").click()
    expect(pg.locator("#vhist-dlg")).to_have_count(0)
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    self.until(pg, lambda: len(asked) > 2, msg="the question when leaving")
    self.assertTrue(pg.evaluate("location.hash").endswith("/config/machines/local"))
    expect(self.field(pg, "machine", "root")).to_have_value("/elsewhere")

  def test_machine_test_runs_there(self):
    """Test (a machine without host: here): its root, git, each environment (✓); below the form, not in the editor's
    sticky head."""
    pg = self.edit("#/config/machines/local")
    pg.locator(f'{EDITOR} button[data-cfg="test"]').click()
    expect(pg.locator('#cfg-test .mtest tr[data-env="default"]')).to_contain_text("✓", timeout=60000)
    out = pg.locator("#cfg-test details pre")
    expect(out).to_contain_text(f"root: {self.sb.root}")
    expect(out).to_contain_text("git version")
    expect(pg.locator("#cfg-test")).not_to_contain_text("as edited")
    self.assertLess(pg.locator(f"{EDITOR} .ehead").bounding_box()["height"], 200)
    expect(pg.locator("#cfg-rootis")).to_contain_text(str(self.sb.root))

  def test_test_in_sight(self):
    """Test pressed on a long step: what it says, below the form, is brought into sight (it ran unseen), also its
    answer; the focus on Test again after."""
    pg = self.edit("#/config/machines/local")
    self.step(pg, "summary")
    expect(pg.locator(f"{EDITOR} .tomlview, {EDITOR} [data-cpanel=summary] pre").last).to_be_visible()
    pg.set_viewport_size({"width": 1300, "height": 420})
    out, test = pg.locator("#cfg-test"), pg.locator(f'{EDITOR} button[data-cfg="test"]')
    self.assertGreater(out.evaluate("e => e.getBoundingClientRect().top"), 420)
    test.focus()
    pg.keyboard.press("Enter")
    expect(out.locator('.mtest tr[data-env="default"]')).to_contain_text("✓", timeout=60000)
    expect(out.locator("summary")).to_be_in_viewport()
    expect(test).to_be_focused()

  def test_root_as_resolved(self):
    """Under the root: what it is there, once asked (Test); of a root or host changed, not saved: not that of the saved
    one, its own once tested; the saved one's again on discarding, and on opening the page anew."""
    home = str(self.sb.home)
    pg = self.edit("#/config/machines/rooted")
    ris, root, host = pg.locator("#cfg-rootis"), self.field(pg, "machine", "root"), self.field(pg, "machine", "host")
    test = pg.locator(f'{EDITOR} button[data-cfg="test"]')
    done = pg.locator('#cfg-test .mtest tr[data-env="default"]')
    expect(ris).to_have_text("not resolved yet: Test resolves it")
    test.click()
    expect(ris.locator("code")).to_have_text(f"{home}/rooted", timeout=60000)
    expect(ris).to_contain_text("there, as of the last Test or connection")
    host.fill("elsewhere")
    expect(ris).to_have_text("resolved there on Save and Test")
    host.fill("")
    expect(ris.locator("code")).to_have_text(f"{home}/rooted")
    root.fill("$HOME/other")
    expect(ris).to_have_text("resolved there on Save and Test")
    test.click()
    expect(ris.locator("code")).to_have_text(f"{home}/other", timeout=60000)
    expect(done).to_contain_text("✓")
    root.fill("$HOME/rooted")
    expect(ris.locator("code")).to_have_text(f"{home}/rooted")
    pg.reload()
    expect(ris.locator("code")).to_have_text(f"{home}/rooted")

  def test_test_uses_the_form_as_edited(self):
    """Test of the machine as the form has it, not saved: an environment that does not load ✗ (why), ticking while
    it runs; the file as it was."""
    f = self.cfg("machines/local.toml")
    before = f.read_text()
    pg = self.edit("#/config/machines/local")
    pg.evaluate("""() => { const t = document.querySelector('#cfg-envs .sub[data-layer="envs"] [data-f="env"]');
      t.value = 'return 3'; t.dispatchEvent(new Event('input', {bubbles: true})); }""")
    test = pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]')
    expect(test).to_have_attribute("title", re.compile(r"as edited \(not saved\)"))
    pg.evaluate("""() => { window.__outs = []; const o = document.querySelector('#cfg-test');
      new MutationObserver(() => window.__outs.push(o.textContent)).observe(o, {childList: true, subtree: true, characterData: true}); }""")
    test.click()
    row = pg.locator('#cfg-test .mtest tr[data-env="default"]')
    expect(row).to_contain_text("✗", timeout=60000)
    expect(row).to_contain_text("loading failed")
    expect(pg.locator("#cfg-test")).to_contain_text("as edited, not saved")
    self.assertEqual(f.read_text(), before)
    self.assertTrue(any("Testing…" in o for o in pg.evaluate("window.__outs")))
    pg.once("dialog", lambda d: d.accept())  # (Discard the changes?)
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("demo")

  def test_test_one_at_a_time(self):
    """Test off while it runs, also in its editor drawn anew (the TOML tab, left and back), where its answer comes; on
    again after it. A new machine begun anew meanwhile: not its."""
    pg = self.edit("#/config/machines/local")
    held = []
    pg.route(re.compile(r"/api/machine/\w+/test$"), lambda r: held.append(r))
    test, out = pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]'), pg.locator("#cfg-test")
    test.click()
    expect(test).to_be_disabled()
    pg.locator(f'{EDITOR} [data-ctab="toml"]').click()
    expect(pg.locator("#cfg-raw")).to_be_visible()
    expect(test).to_be_disabled()
    expect(out).to_contain_text("Testing…")
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("demo")
    expect(out).to_be_empty()
    pg.locator('#cfg-list a.item[href="#/config/machines/local"]').click()
    expect(test).to_be_disabled()
    self.assertEqual(len(held), 1)
    held[0].fulfill(json={"root": "/r", "envs": [{"env": "default", "ok": True}], "requires": [], "output": "done"})
    expect(out.locator(".mtest")).to_contain_text("✓")
    expect(test).to_be_enabled()
    pg.locator('#cfg-list [data-cfg-new="machines"]').click()
    title = self.field(pg, "machine", "title")
    title.fill("one")
    test.click()
    expect(out).to_contain_text("Testing…")
    pg.once("dialog", lambda d: d.accept())  # (Discard the changes?)
    pg.locator('#cfg-list [data-cfg-new="machines"]').click()
    expect(title).to_have_value("")
    title.fill("two")
    expect(test).to_be_enabled()
    self.until(pg, lambda: len(held) == 2, msg="its test")
    held[1].fulfill(json={"root": "/r", "envs": [], "requires": [], "output": "done"})
    pg.wait_for_timeout(1200)  # (longer than a tick)
    expect(out).to_be_empty()
    pg.once("dialog", lambda d: d.accept())
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("demo")

  def test_test_ended_meanwhile(self):
    """Its answer comes while another editor is open: there on coming back (when it was), until seen and left."""
    pg = self.edit("#/config/machines/local")
    held = []
    pg.route(re.compile(r"/api/machine/\w+/test$"), lambda r: held.append(r))
    test, out = pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]'), pg.locator("#cfg-test")
    demo, local = (pg.locator(f'#cfg-list a.item[href="#/config/{x}"]') for x in ("codes/demo", "machines/local"))
    test.click()
    expect(out).to_contain_text("Testing…")
    demo.click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("demo")
    with pg.expect_response(lambda r: r.url.endswith("/test")):
      held[0].fulfill(json={"root": "/r", "envs": [{"env": "default", "ok": True}], "requires": [], "output": "done"})
    pg.wait_for_timeout(300)  # (its code's editor marked anew meanwhile, as when typed in)
    expect(out).to_be_empty()
    local.click()
    expect(out.locator(".mtest")).to_contain_text("✓")
    expect(out).to_contain_text("Tested ")
    expect(test).to_be_enabled()
    pg.locator(f'{EDITOR} [data-ctab="toml"]').click()
    expect(out.locator(".mtest")).to_contain_text("✓")
    demo.click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("demo")
    local.click()
    expect(test).to_be_enabled()
    expect(out).to_be_empty()

  def test_new_machine_test_once_titled(self):
    """A new machine: Test once it has a title, of the form as it is; nothing written (not its id taken either)."""
    nid = self.sb.get("/api/config")["next_id"]["machines"]
    pg = self.edit("#/config/machines/_new")
    test = pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]')
    expect(test).to_be_hidden()
    self.field(pg, "machine", "title").fill("probe")
    self.field(pg, "machine", "root").fill(str(self.sb.tmp / "probe-root"))
    expect(test).to_be_visible()
    test.click()
    expect(pg.locator('#cfg-test .mtest tr[data-env="default"]')).to_contain_text("✓", timeout=60000)
    expect(pg.locator("#cfg-test")).to_contain_text("as edited, not saved")
    expect(pg.locator("#cfg-rootis code")).to_have_text(str(self.sb.tmp / "probe-root"))
    self.assertFalse(self.cfg(f"machines/{nid}.toml").exists())
    self.assertEqual(self.sb.get("/api/config")["next_id"]["machines"], nid)
    pg.once("dialog", lambda d: d.accept())  # (Discard the changes?)
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("demo")

  # Save and what it said in reach: the editor's head sticks below the page's header
  def head_bottom(self, pg):
    return pg.evaluate("document.querySelector('header').getBoundingClientRect().bottom")

  def test_save_error_in_sight(self):
    """A step scrolled to its bottom, Save refused: the reason in sight (in the head, under the file line), and an
    error toast that stays until it is saved."""
    pg = self.edit("#/config/machines/spare")
    pg.set_viewport_size({"width": 1280, "height": 600})
    self.step(pg, "builds")
    self.field(pg, "builds", "max_builds").fill("0")
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    save = pg.locator(f'{EDITOR} .ehead button[data-cfg="save"]')
    expect(save).to_be_visible()
    self.assertGreaterEqual(save.bounding_box()["y"], self.head_bottom(pg) - 1)
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/config/machines/spare")) as resp:
      save.click()
    self.assertEqual(resp.value.status, 400)
    err = pg.locator(f"{EDITOR} .ehead #cfg-out .err-inline")
    expect(err).to_contain_text("max_builds")
    b = err.bounding_box()
    self.assertGreaterEqual(b["y"], self.head_bottom(pg) - 1)
    self.assertLessEqual(b["y"] + b["height"], 600)
    t = pg.locator('#toasts .toast[role="alert"]', has_text="Not saved")
    expect(t).to_contain_text("max_builds")
    pg.wait_for_timeout(5000)
    expect(t).to_be_visible()
    self.drop_failed_requests(pg)
    self.field(pg, "builds", "max_builds").fill("2")
    save.click()
    expect(pg.locator("#toasts .toast", has_text="Saved ")).to_be_visible()
    expect(t).to_have_count(0)  # (no longer so)

  def test_save_button_stays_in_sight(self):
    """A code's long step scrolled down: Save still in sight below the header, the Placeholders aside below the
    editor's head; clicked, it saves."""
    pg = self.edit("#/config/codes/formcode")
    pg.set_viewport_size({"width": 1500, "height": 700})
    self.step(pg, "build")
    pg.evaluate("window.scrollBy(0, 1500)")
    self.until(pg, lambda: pg.evaluate("window.scrollY") > 300, msg="the page scrolled")
    head = pg.locator(f"{EDITOR} .ehead")
    save = head.locator('button[data-cfg="save"]')
    expect(save).to_be_visible()
    b = save.bounding_box()
    self.assertGreaterEqual(b["y"], self.head_bottom(pg) - 1)
    self.assertLessEqual(b["y"] + b["height"], 700)
    hb = head.bounding_box()
    self.until(pg, lambda: pg.locator("#cfg-ph").bounding_box()["y"] >= hb["y"] + hb["height"] - 1, msg="the aside below the head")
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/config/codes/formcode"), timeout=30000) as resp:
      save.click()
    self.assertTrue(resp.value.ok, resp.value.text())

  def test_below_the_head_what_is_gone_to(self):
    """Scrolled down, the next step (its tabs brought into sight) and each field tabbed to back up: below the
    editor's sticky head, not under it."""
    pg = self.edit("#/config/codes/formcode")
    pg.set_viewport_size({"width": 1280, "height": 600})
    bottom = lambda sel: pg.evaluate(f"document.querySelector('{sel}').getBoundingClientRect().bottom")
    head = lambda: bottom("#cfg-editor .ehead")
    self.step(pg, "env")
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    pg.locator(f'{EDITOR} [data-cpanel="env"] button[data-cstep="build"]').click()
    expect(pg.locator(f'{EDITOR} [data-cpanel="build"]')).to_be_visible()
    self.until(pg, lambda: pg.evaluate("document.querySelector('#cfg-editor .csteps').getBoundingClientRect().top")
               >= head() - 1, msg="the steps' tabs below the head")
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    pg.locator(f'{EDITOR} [data-cpanel="build"] button[data-cstep]').last.focus()
    seen = 0
    for _ in range(40):
      pg.keyboard.press("Shift+Tab")
      if pg.evaluate("!document.activeElement.closest('#cfg-editor [data-cpanel]')"):
        break
      pg.wait_for_timeout(50)  # (a textarea's: after the frame)
      seen += 1
      self.assertGreaterEqual(pg.evaluate("document.activeElement.getBoundingClientRect().top"), head() - 1,
                              pg.evaluate("document.activeElement.outerHTML.slice(0, 80)"))
    self.assertGreater(seen, 5)

  # the marks of changes not saved
  def visible_marks(self, pg):
    """The steps whose tab is marked changed."""
    return pg.evaluate("[...document.querySelectorAll('#cfg-editor .csteps .chg')].filter(c => !c.hidden).map(c => c.parentNode.dataset.cstep)")

  def test_unsaved_marks_follow_the_edit(self):
    """A field changed: its step's tab marked, and '• not saved' beside the title; typed back as it was, both go
    (Save not needed); another step and back: no mark; the TOML tab: '• not saved' as its text differs. The tab's mark
    is a •, not the grey disc of a connection (.dot)."""
    pg = self.edit("#/config/machines/spare")
    mark, unsaved = pg.locator(f'{EDITOR} .csteps [data-cstep="machine"] .chg'), pg.locator("#cfg-unsaved")
    expect(unsaved).to_be_hidden()
    self.field(pg, "machine", "root").focus()
    pg.keyboard.press("End")
    pg.keyboard.type("X")
    expect(mark).to_be_visible()
    expect(unsaved).to_be_visible()
    expect(unsaved).to_have_text("• not saved")
    self.assertEqual(self.visible_marks(pg), ["machine"])
    self.assertEqual(pg.locator(f"{EDITOR} .csteps .dot").count(), 0)
    self.assertEqual(mark.evaluate("e => [getComputedStyle(e).backgroundColor, getComputedStyle(e).borderRadius]"), ["rgba(0, 0, 0, 0)", "0px"])
    pg.keyboard.press("Backspace")
    pg.wait_for_timeout(300)
    self.assertFalse(mark.is_visible())
    self.assertFalse(unsaved.is_visible())
    self.step(pg, "builds")
    self.step(pg, "machine")
    pg.wait_for_timeout(300)
    self.assertEqual(self.visible_marks(pg), [])
    self.tab(pg, "toml")  # (nothing to ask: nothing changed)
    expect(unsaved).to_be_hidden()
    pg.locator("#cfg-raw").click()
    pg.keyboard.press("Control+End")
    pg.keyboard.type(" ")
    expect(unsaved).to_be_visible()
    pg.keyboard.press("Backspace")
    expect(unsaved).to_be_hidden()

  def test_unsaved_marks_of_a_block_added_and_removed(self):
    """An environment added: its steps marked; removed again: no mark, nothing not saved."""
    pg = self.edit("#/config/machines/spare2")
    self.step(pg, "envs")
    pg.locator(f'{EDITOR} [data-cfg-add="envs"]').click()
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="envs"] .chg')).to_be_visible()
    expect(pg.locator("#cfg-unsaved")).to_be_visible()
    pg.locator(f'{EDITOR} [data-cpanel="envs"] .sub').last.locator("[data-cfg-rm]").click()
    pg.wait_for_timeout(300)
    self.assertEqual(self.visible_marks(pg), [])
    self.assertFalse(pg.locator("#cfg-unsaved").is_visible())

  def test_copy_environment(self):
    """Copy of an environment: a new one below it, default-copy (then default-copy2), open, its name focused and
    selected, with the settings as typed and its run block; saved: both environments, nothing renamed."""
    pg = self.edit("#/config/machines/outside")
    self.step(pg, "envs")
    envs = pg.locator('#cfg-envs .sub[data-layer="envs"]')
    src = envs.filter(has=pg.locator('[data-key][data-orig="default"]'))
    src.locator(".subtog").click()
    src.locator('[data-f="env"]').fill("module load x")
    src.locator("[data-cfg-copy]").click()
    expect(envs).to_have_count(2)
    cp = envs.nth(1)
    name = cp.locator("[data-key]")
    expect(name).to_have_value("default-copy")
    expect(name).to_be_focused()
    self.assertEqual(name.evaluate("e => [e.selectionStart, e.selectionEnd]"), [0, len("default-copy")])
    expect(cp).not_to_have_class(re.compile(r"\bclosed\b"))
    expect(cp.locator('[data-f="env"]')).to_have_value("module load x")
    expect(pg.locator('#cfg-runenvs .sub[data-layer="runenvs"][data-subname="default-copy"]')).to_have_count(1)
    src.locator("[data-cfg-copy]").click()
    expect(envs).to_have_count(3)
    expect(envs.nth(1).locator("[data-key]")).to_have_value("default-copy2")
    expect(pg.locator('#cfg-runenvs .sub[data-layer="runenvs"]')).to_have_count(3)
    reply = self.save(pg)
    self.assertEqual(reply["moved"], [])
    saved = tomllib.loads(self.cfg("machines/outside.toml").read_text())["machines"]["outside"]["envs"]
    self.assertEqual(sorted(saved), ["default", "default-copy", "default-copy2"])
    self.assertEqual({k: e.get("env") for k, e in saved.items()}, dict.fromkeys(saved, "module load x"))
    self.drop_failed_requests(pg, r"/api/config-draft/")
    self.assertNoPageErrors(pg)

  def test_environment_fields_in_order(self):
    """An environment's fields: env lines first; its long hints (build vars, flags, run vars) folded under a short
    one; the machine's Build settings and Runs keep them whole."""
    pg = self.edit("#/config/machines/spare")
    self.step(pg, "envs")
    b = pg.locator('#cfg-envs .sub[data-layer="envs"]').first
    b.locator(".subtog").click()
    self.assertEqual([x.strip() for x in b.locator(":scope > .fields > label").all_text_contents()],
                     ["description", "env", "wrapper", "build vars", "jobs", "flags"])
    for key in ("vars", "flags"):
      h = b.locator(f'div:has([data-f="{key}"]) > details.hint')
      expect(h).to_have_count(1)
      self.assertFalse(h.evaluate("e => e.open"), key)
    expect(b.locator('div:has([data-f="vars"]) > details.hint > summary')).to_contain_text("{name}")
    b.locator('div:has([data-f="vars"]) > details.hint > summary').click()
    expect(b.locator('div:has([data-f="vars"]) > details.hint')).to_contain_text("Build vars: your own placeholders")
    self.step(pg, "runenvs")
    r = pg.locator('#cfg-runenvs .sub[data-layer="runenvs"]').first
    r.locator(".subtog").click()
    expect(r.locator('div:has([data-f="run_vars"]) > details.hint > summary')).to_be_visible()
    self.step(pg, "builds")
    expect(pg.locator(f'{EDITOR} [data-cpanel="builds"] div:has([data-f="vars"]) > div.hint').first).to_contain_text("Build vars: your own placeholders")
    self.step(pg, "run")
    expect(pg.locator(f'{EDITOR} [data-cpanel="run"] div:has([data-f="run_vars"]) > div.hint').first).to_contain_text("Run vars: your own placeholders")
    self.assertNoPageErrors(pg)

  def test_build_and_run_labels(self):
    """Build settings: its step, 'builds at once' (the Summary too); a machine's scheduler: Slurm once (as its file has
    it written: kept so), or none; runs at once dimmed while Slurm decides (an environment's: its own scheduler, else
    the machine's; a code's: only where it says Slurm), never disabled."""
    off = re.compile(r"\boff\b")
    sched = lambda pg: self.field(pg, "run", "run_launcher")  # noqa: E731
    values = lambda s: s.locator("option").evaluate_all("os => os.map(o => o.value)")  # noqa: E731
    def dimmed(p, yes):
      for x in (p, p.locator("xpath=../preceding-sibling::label[1]")):
        (expect(x).to_have_class if yes else expect(x).not_to_have_class)(off)
      expect(p.locator("xpath=..").locator(".hint")).to_have_text(re.compile("^only without a scheduler: " if yes else "^without a scheduler: "), use_inner_text=True)
      expect(p).to_be_enabled()
    pg = self.edit("#/config/machines/spare")
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="builds"]')).to_contain_text("Build settings")
    expect(pg.locator(f'{EDITOR} [data-cpanel="machine"] button[data-cstep="builds"]')).to_have_text("Build settings →")
    self.step(pg, "builds")
    expect(pg.locator(f'{EDITOR} [data-cpanel="builds"] label', has_text=re.compile("^builds at once$"))).to_be_visible()
    self.field(pg, "builds", "max_builds").fill("3")
    self.step(pg, "run")
    self.assertEqual(values(sched(pg)), ["", "shell"])
    own = self.field(pg, "run", "run_parallel")
    dimmed(own, True)
    # its environment's: as the machine's, unless it has its own
    self.step(pg, "runenvs")
    r = pg.locator('#cfg-runenvs .sub[data-layer="runenvs"]').first
    r.locator(".subtog").click()
    env, es = r.locator('[data-f="run_parallel"]'), r.locator('[data-f="run_launcher"]')
    self.assertEqual(values(es), ["", "slurm", "shell"])
    dimmed(env, True)
    es.select_option("shell")
    dimmed(env, False)
    es.select_option("")
    self.step(pg, "run")
    sched(pg).select_option("shell")
    dimmed(own, False)
    self.step(pg, "runenvs")
    dimmed(env, False)
    es.select_option("slurm")
    dimmed(env, True)
    self.step(pg, "summary")
    expect(pg.locator("#cfg-summary tr", has_text="build settings")).to_contain_text("builds at once 3")
    # scheduler = "slurm" written in the file: chosen, and kept by a save (test_form_save_writes_the_file_and_keeps_the_rest)
    pg = self.edit("#/config/machines/local/run")
    self.assertEqual(values(sched(pg)), ["", "shell", "slurm"])
    expect(sched(pg)).to_have_value("slurm")
    dimmed(self.field(pg, "run", "run_parallel"), True)
    # a code: its machine not known
    pg = self.edit("#/config/codes/formcode/run")
    self.assertEqual(values(sched(pg)), ["", "slurm", "shell"])
    dimmed(self.field(pg, "run", "run_parallel"), False)
    sched(pg).select_option("slurm")
    dimmed(self.field(pg, "run", "run_parallel"), True)
    self.assertNoPageErrors(pg)

  def test_unsaved_marks_of_build_system_settings(self):
    """A code with CMake settings, each step opened: no mark; an option added: Build marked; the options as they were:
    no mark (the settings' JSON, written anew in the order of the fields, is no change)."""
    pg = self.edit("#/config/codes/markcode")
    for k in pg.locator(f"{EDITOR} .csteps [data-cstep]").evaluate_all("es => es.map(e => e.dataset.cstep)"):
      self.step(pg, k)
    pg.wait_for_timeout(500)
    self.assertEqual(self.visible_marks(pg), [])
    self.assertFalse(pg.locator("#cfg-unsaved").is_visible())
    self.step(pg, "build")
    opts = pg.locator(f'{EDITOR} [data-cpanel="build"] details.bsys[data-sys="cmake"] textarea[data-c="options"]').first
    was = opts.input_value()
    self.assertIn("DEMO_FLAG", was)
    opts.fill("OTHER = 1\n" + was)
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="build"] .chg')).to_be_visible()
    opts.fill(was)
    pg.wait_for_timeout(300)
    self.assertEqual(self.visible_marks(pg), [])
    self.assertFalse(pg.locator("#cfg-unsaved").is_visible())

  # the TOML tab
  def test_toml_tab_saves_as_typed_with_comments(self):
    f = self.cfg("codes/tomlcode.toml")
    pg = self.edit("#/config/codes/tomlcode")
    expect(pg.locator(EDITOR)).to_contain_text("without its comments")  # (the form's note: the file has some)
    self.tab(pg, "toml")
    expect(pg.locator("#cfg-raw")).to_have_value(f.read_text())
    new = f.read_text().replace('build_system = "cmake"', 'build_system = "cmake"\nbuild_type = "Debug"  # for now')
    self.raw(pg, new)
    self.save(pg)
    self.assertEqual(f.read_text(), new)
    self.assertEqual(self.sb.get("/api/config")["codes"]["tomlcode"]["form"]["build_type"], "Debug")
    v = self.history("codes", "tomlcode")[0]
    self.assertEqual(v["origin"], "TOML")
    self.assertIn('build_type = "Debug"', v["changes"])
    expect(pg.locator("#cfg-raw")).to_have_value(new)  # (the TOML tab again, as saved)

  def test_toml_tab_refuses_what_is_not_valid(self):
    f = self.cfg("codes/tomlcode.toml")
    text, versions = f.read_text(), self.history("codes", "tomlcode")
    pg = self.edit("#/config/codes/tomlcode")
    self.tab(pg, "toml")
    for bad, why in (('[codes.tomlcode\npath = "x"\n', "TOML"),
                     (text + "bogus = 1\n", "bogus"),
                     (text.replace('machines = ["local"]', 'machines = ["nowhere"]'), "nowhere"),
                     ('[codes.a]\npath = "x"\n[codes.b]\npath = "y"\n', "one code")):
      with self.subTest(why=why):
        self.raw(pg, bad)
        self.save_refused(pg, why)
        pg.evaluate("document.querySelector('#cfg-out').innerHTML = ''")
    self.assertEqual(f.read_text(), text)
    self.assertFalse(self.cfg("codes/a.toml").exists())
    self.assertEqual(self.history("codes", "tomlcode"), versions)

  # new ones
  def test_new_machine_from_the_form(self):
    pg = self.edit("#/config")
    pg.locator('#cfg-list [data-cfg-new="machines"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("New machine")
    self.assertTrue(pg.evaluate("location.hash").endswith("/config/machines/_new"))
    n = self.sb.get("/api/config")["next_id"]["machines"]
    expect(pg.locator(f"{EDITOR} .idchip")).to_have_text(f"id {n} when added")
    expect(pg.locator(f'{EDITOR} input[data-f="name"]')).to_have_count(0)  # (no id to type)
    f = self.cfg(f"machines/{n}.toml")
    expect(pg.locator(EDITOR)).to_contain_text(f"goes into {f}")
    # the Summary: what is missing, then what Add writes
    self.step(pg, "summary")
    expect(pg.locator("#cfg-summary .banner.err")).to_contain_text("a title")
    self.step(pg, "machine")
    root = self.sb.tmp / "newbox-root"
    self.field(pg, "machine", "title").fill("newbox")
    self.field(pg, "machine", "root").fill(str(root))
    self.step(pg, "summary")
    expect(pg.locator("#cfg-summary pre[data-lang=toml]")).to_contain_text(re.compile(rf'\[machines\.{n}\]\s*title = "newbox"'))
    expect(pg.locator("#cfg-summary")).to_contain_text("Ready")
    self.assertFalse(f.exists())  # (the Summary writes nothing)
    r = self.save(pg)
    self.assertEqual((r["id"], r["file"]), (n, str(f)))
    m = tomllib.loads(f.read_text())["machines"][n]
    self.assertEqual((m["title"], m["root"]), ("newbox", str(root)))
    self.assertIn("default", m["envs"])  # (a new machine's form has an environment default)
    expect(pg).to_have_url(re.compile(rf"#/config/machines/{n}$"))
    item = pg.locator(f'#cfg-list a.item[href="#/config/machines/{n}"]')
    expect(item).to_have_class(ON)
    expect(item).to_contain_text("newbox")
    self.assertEqual([v["origin"] for v in self.history("machines", n)], ["created"])
    # one titled as another's id, or as another's title (case aside): refused, nothing written
    files = {p.name: p.read_text() for p in self.cfg("machines").iterdir()}
    versions = self.history("machines", "local")
    pg.locator('#cfg-list [data-cfg-new="machines"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("New machine")
    self.field(pg, "machine", "title").fill("local")
    self.field(pg, "machine", "root").fill(str(self.sb.tmp / "other-root"))
    self.save_refused(pg, "is the id of machine local")
    self.field(pg, "machine", "title").fill("NEWBOX")
    self.save_refused(pg, f"also the title of machine {n}")
    self.assertEqual({p.name: p.read_text() for p in self.cfg("machines").iterdir()}, files)
    self.assertEqual(self.history("machines", "local"), versions)

  def test_new_code_as_toml(self):
    pg = self.edit("#/config")
    with pg.expect_response(lambda r: r.url.endswith("/api/config/explain")) as resp:
      pg.locator('#cfg-list [data-cfg-new="codes"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("New code")
    self.assertEqual(resp.value.status, 200)  # (its id given: no values yet, nothing refused)
    expect(pg.locator("#cfg-ph")).to_contain_text("once it has a path")
    self.tab(pg, "toml")
    expect(pg.locator("#cfg-raw")).to_have_value(re.compile(r"^\[codes\.\d+\]\ntitle = \"\""))  # (a start: the next number, a title to fill in)
    text = f'[codes.newcode]\npath = "{self.sb.code}"  # the clone\nmachines = ["local"]\nbuild_system = "cmake"\n'
    self.raw(pg, text)
    f = self.cfg("codes/newcode.toml")
    self.assertEqual(self.save(pg)["file"], str(f))
    self.assertEqual(f.read_text(), text)
    expect(pg).to_have_url(re.compile(r"#/config/codes/newcode/toml$"))  # (its tab in the URL)
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Code newcode")
    expect(pg.locator(f'{EDITOR} .tabs [data-ctab="toml"]')).to_have_class(ON)  # (on the tab it was added from)
    expect(pg.locator("#cfg-raw")).to_have_value(text)
    c = self.sb.get("/api/config")["codes"]["newcode"]
    self.assertEqual(c["form"]["path"], str(self.sb.code))
    # the builds matrix has its row now
    self.assertIn("newcode", {r["code"] for r in self.sb.get("/api/state")["rows"]})

  def test_toml_id_change_refused(self):
    """The table's key is the id: changed in the TOML, refused (its title changes instead); the file as it was."""
    f = self.cfg("machines/spare2.toml")
    pg = self.edit("#/config/machines/spare2")
    self.tab(pg, "toml")
    text = pg.locator("#cfg-raw").input_value()
    self.raw(pg, text.replace("[machines.spare2", "[machines.spare3"))
    self.save_refused(pg, "does not change")
    self.assertEqual(f.read_text(), text)
    self.assertFalse(self.cfg("machines/spare3.toml").exists())
    expect(pg.locator(f'{EDITOR} .tabs [data-ctab="toml"]')).to_have_class(ON)  # (still on the TOML, as typed)
    expect(pg.locator("#cfg-raw")).to_have_value(text.replace("[machines.spare2", "[machines.spare3"))

  def test_new_code_no_explain_without_a_title(self):
    """A new code's draft has its id: the placeholders' values asked for without a title, nothing refused."""
    pg = self.edit("#/config/codes/_new")
    pg.wait_for_timeout(1000)
    self.assertEqual([f for f in pg.failed if "/api/config/explain" in f[1]], [])
    self.field(pg, "code", "title").fill("a b")
    pg.wait_for_timeout(1000)
    self.assertEqual(pg.failed, [])

  def test_draft_of_toml_and_base(self):
    """/api/config-draft: a TOML draft gives its form (or its error, not a 400), the base said stale once the file changed."""
    v = self.sb.get("/api/config")["machines"]["spare"]
    raw = re.sub(r"(?m)^jobs = \d+$", "jobs = 37", v["raw"])
    r = self.sb.post("/api/config-draft/machines", {"raw": raw, "orig": "spare", "base": v["base"]})
    self.assertEqual((r["form"]["jobs"], r["error"], r["base"], r["stale_base"]), ("37", None, v["base"], False))
    self.assertEqual([(x["action"], x["same"]) for x in r["files"]], [("write", False)])
    self.assertIn("+jobs = 37", r["files"][0]["diff"])
    r = self.sb.post("/api/config-draft/machines", {"raw": "[machines.spare", "orig": "spare", "base": "0" * 16})
    self.assertTrue(r["error"].startswith("TOML:"), r["error"])
    self.assertEqual((r["toml"], r["stale_base"]), (None, True))
    self.assertEqual(self.sb.post("/api/config-draft/machines", {"form": {}, "orig": "nosuch"}, ok=False)[0], 404)

  # the draft check: as typed, one call per pause
  def test_toml_tab_checked_as_typed(self):
    """The TOML tab says whether its text is valid (its line, '!' on the tab), as typed: nothing saved."""
    f = self.cfg("codes/demo.toml")
    text, versions = f.read_text(), self.history("codes", "demo")
    pg = self.edit("#/config/codes/demo/toml")
    check, tab = pg.locator("#cfg-check"), pg.locator(f'{EDITOR} .tabs [data-ctab="toml"]')
    expect(check).to_have_text("✓ valid")
    pg.locator("#cfg-raw").fill(pg.locator("#cfg-raw").input_value() + "\n[\n")
    expect(check).to_contain_text("✗", timeout=1500)
    expect(check).to_contain_text("line")
    expect(tab).to_have_class(re.compile(r"\bhaserr\b"))
    pg.locator("#cfg-raw").fill(text)
    expect(check).to_have_text("✓ valid", timeout=1500)
    expect(tab).not_to_have_class(re.compile(r"\bhaserr\b"))
    self.assertEqual((f.read_text(), self.history("codes", "demo")), (text, versions))

  def test_draft_once_per_pause(self):
    """Ten keystrokes in 300 ms: one draft call or two (the one as drawn), the last with all of them."""
    pg = self.edit("#/config/codes/demo")
    pg.wait_for_timeout(800)  # (the draft as drawn: sent)
    posts = []
    pg.on("request", lambda r: r.method == "POST" and "/api/config-draft/" in r.url and posts.append(r.post_data_json))
    self.field(pg, "code", "description").press_sequentially("0123456789", delay=30)
    pg.wait_for_timeout(1500)
    self.assertTrue(1 <= len(posts) <= 2, len(posts))
    self.assertTrue(posts[-1]["form"]["description"].endswith("0123456789"), posts[-1])

  def test_step_marked_by_the_draft(self):
    """A build that would not resolve with what is typed: '!' on the step of the field its error names (env:
    Environment; not a variant's, no machine's block), not on Build; the Summary's red banner goes there."""
    pg = self.edit("#/config/codes/demo")
    env_step, build = (pg.locator(f'{EDITOR} .csteps [data-cstep="{s}"]') for s in ("env", "build"))
    self.step(pg, "env")
    env = self.field(pg, "env", "env")
    env.fill("echo {nosuch}")
    expect(env_step).to_have_class(re.compile(r"\bhaserr\b"), timeout=1500)
    expect(build).not_to_have_class(re.compile(r"\bhaserr\b"))
    self.step(pg, "summary")
    banner = pg.locator("#cfg-summary .banner.err", has_text="would fail")
    expect(banner).to_contain_text("env: unknown placeholder {nosuch}")
    expect(banner.locator("[data-cstep]")).to_have_text("Environment")
    banner.locator("[data-cstep]").click()
    expect(env).to_be_visible()
    env.fill("")
    expect(env_step).not_to_have_class(re.compile(r"\bhaserr\b"), timeout=1500)

  def test_summary_not_ready_with_a_build_that_does_not_resolve(self):
    """A variant that does not resolve as saved too (Save does not refuse it): not 'Ready'."""
    pg = self.edit("#/config/codes/presetcode/summary")
    box = pg.locator("#cfg-summary")
    expect(box.locator("pre[data-lang=toml]")).to_contain_text("[codes.presetcode]")
    expect(box.locator(".banner.warn")).to_contain_text("nosuch")
    expect(box.locator(".banner.warn")).to_contain_text("already so before this change")
    expect(box).not_to_contain_text("Ready")

  def test_summary_says_what_removing_an_environment_does(self):
    """An environment removed in the form: the Summary names the study that runs there (a warning, its link to Build
    environments); nothing is written."""
    f = self.cfg("machines/twoenv.toml")
    was = f.read_text()
    pg = self.edit("#/config/machines/twoenv")
    self.step(pg, "envs")
    pg.locator('#cfg-envs .sub[data-layer="envs"]', has=pg.locator('[data-key][data-orig="two"]')).locator("[data-cfg-rm]").click()
    expect(pg.locator('#cfg-envs .sub[data-layer="envs"]')).to_have_count(1)
    self.step(pg, "summary")
    warn = pg.locator("#cfg-summary .banner.warn", has_text="twoenvstudy")
    expect(warn).to_have_text("study twoenvstudy runs on twoenv%two: it no longer plans without it")
    warn.locator("a[data-cstep]").click()
    expect(pg.locator(f'{EDITOR} [data-cpanel="envs"]')).to_be_visible()
    self.assertEqual(f.read_text(), was)
    self.drop_failed_requests(pg, r"/api/config-draft/")
    self.assertNoPageErrors(pg)

  def test_summary_shows_what_save_changes(self):
    """Untouched: 'Nothing changed' in place of Ready; another description: Ready, and its line in the diff of its
    file; a code's build type likewise (nothing saved)."""
    f = self.cfg("machines/sumbox.toml")
    was = f.read_text()
    pg = self.edit("#/config/machines/sumbox/summary")
    box = pg.locator("#cfg-summary")
    expect(box.locator(".banner.info")).to_have_text("Nothing changed since it was saved: Save writes it again (in the form's layout).")
    expect(box).not_to_contain_text("✓ Ready")
    expect(box.locator(".vhfile", has_text=str(f))).to_contain_text("the same values")
    self.step(pg, "machine")
    self.field(pg, "machine", "description").fill("Z")
    self.step(pg, "summary")
    expect(box).to_contain_text("✓ Ready")
    expect(box).not_to_contain_text("Nothing changed")
    file = box.locator(".vhfile", has=pg.locator(".sdiff .da", has_text='description = "Z"'))
    expect(file.locator("code").first).to_have_text(str(f))
    expect(file).to_contain_text("changed")
    expect(box.locator("tr", has_text="builds there")).to_have_count(0)  # (no code builds there)
    pg = self.edit("#/config/codes/formcode")
    self.step(pg, "build")
    self.field(pg, "build", "build_type").fill("RelWithDebInfo")
    self.step(pg, "summary")
    expect(pg.locator("#cfg-summary .sdiff .da", has_text='build_type = "RelWithDebInfo"')).to_have_count(1)
    self.assertNotIn("RelWithDebInfo", self.cfg("codes/formcode.toml").read_text())
    self.assertEqual(f.read_text(), was)

  def test_renamed_variant_failing_as_before_not_refused(self):
    """A variant renamed that does not resolve as saved either (its error names it anew): Save does not refuse it, the
    Summary says it was so before (its '!' stays: it fails)."""
    pg = self.edit("#/config/codes/presetcode/variants")
    variants = pg.locator(f'{EDITOR} .csteps [data-cstep="variants"]')
    expect(variants).to_have_class(re.compile(r"\bhaserr\b"))
    with pg.expect_response(lambda r: "/api/config-draft/" in r.url and any(t["variant"] == "mine2" for t in r.json()["targets"])):
      pg.locator('#cfg-variants .sub [data-key]').fill("mine2")
    pg.wait_for_timeout(100)
    expect(variants).to_have_class(re.compile(r"\bhaserr\b"))
    self.step(pg, "summary")
    box = pg.locator("#cfg-summary")
    expect(box.locator(".banner.warn")).to_contain_text("presetcode:mine2 on local%default")
    expect(box.locator(".banner.warn")).to_contain_text("already so before this change")
    expect(box.locator(".banner.err")).to_have_count(0)
    expect(box).to_contain_text("✓ Save works, but 1 build fails")

  def test_id_shown_read_only(self):
    pg = self.edit("#/config/machines/spare")
    chip = pg.locator(f"{EDITOR} .idchip")
    expect(chip).to_have_text("id spare")
    expect(chip).to_have_attribute("title", re.compile("never changes"))
    expect(pg.locator(f'{EDITOR} button[data-copy="spare"]')).to_have_count(1)
    expect(pg.locator(f'{EDITOR} input[value="spare"]')).to_have_count(0)  # (no field holds it)
    expect(self.field(pg, "machine", "title")).to_have_attribute("placeholder", "spare")

  # what the list and the file's line say
  def test_machine_list_meta(self):
    f = self.sb.get("/api/config")["machines"]["metabox"]["form"]
    self.sb.post("/api/config/machines/metabox", {"form": {**f, "description": "**A100** box\n\nbelow the desk"}})
    pg = self.edit("#/config/machines/local")
    item = lambda n: pg.locator(f'#cfg-list a.item[href="#/config/machines/{n}"]')  # noqa: E731
    expect(item("metahere").locator(".meta")).to_have_text("this computer · 1 env")
    expect(item("metabox").locator(".meta")).to_have_text("metabox.invalid · A100 box · 2 envs")
    expect(item("metabox")).to_have_attribute("title", "id metabox\nmetabox.invalid\n2 envs\nA100 box\n\nbelow the desk")
    expect(self.field(pg, "machine", "host")).to_have_attribute("placeholder", "empty: this computer")

  def test_description_text_and_preview(self):
    """A machine's and a code's description: tabs text and preview over it, the preview in its place and as high; back
    on text, the text and its caret are there; the tab is no change; Save under preview saves what is typed (the form
    drawn anew keeps the tab); another one opened: text; by keys: the arrows."""
    for kind, name, step in (("machines", "mdbox", "machine"), ("codes", "mdcode", "code")):
      pg = self.edit(f"#/config/{kind}/{name}")
      box = pg.locator(f'{EDITOR} [data-cpanel="{step}"] .mdf').first
      desc, prev = self.field(pg, step, "description"), box.locator(".mdprev")
      text, pv = box.locator('[data-mdtab="text"]'), box.locator('[data-mdtab="preview"]')
      expect(text).to_have_attribute("aria-selected", "true")
      expect(prev).to_be_hidden()
      pv.click()
      text.click()
      expect(pg.locator("#cfg-unsaved")).to_be_hidden()
      desc.fill("**A100** box\n\n| a | b |\n|---|---|\n| 1 | 2 |")
      desc.evaluate("e => e.setSelectionRange(2, 6)")
      h = desc.bounding_box()["height"]
      pv.click()
      expect(desc).to_be_hidden()
      expect(prev.locator("b")).to_have_text("A100")
      expect(prev.locator("td")).to_have_count(2)
      self.assertGreaterEqual(prev.bounding_box()["height"], h - 1)
      text.click()
      expect(desc).to_be_focused()
      self.assertEqual(desc.evaluate("e => [e.selectionStart, e.selectionEnd]"), [2, 6])
      text.focus()
      pg.keyboard.press("ArrowRight")
      expect(pv).to_be_focused()
      expect(prev).to_be_visible()
      self.save(pg)
      self.assertEqual(self.sb.get("/api/config")[kind][name]["form"]["description"], "**A100** box\n\n| a | b |\n|---|---|\n| 1 | 2 |")
      expect(pg.locator("#cfg-unsaved")).to_be_hidden()
      expect(box.locator('[data-mdtab="preview"]')).to_have_attribute("aria-selected", "true")
      expect(box.locator(".mdprev b")).to_have_text("A100")
    pg.locator('#cfg-list a.item[href="#/config/codes/boxcode"]').click()
    expect(pg.locator(f'{EDITOR} [data-cpanel="code"] .mdf [data-mdtab="text"]')).to_have_attribute("aria-selected", "true")
    expect(self.field(pg, "code", "description")).to_be_visible()
    pg.locator('#cfg-list a.item[href="#/config/codes/mdcode"]').click()
    expect(self.field(pg, "code", "description")).to_have_value(re.compile("A100"))
    expect(pg.locator(f'{EDITOR} [data-cpanel="code"] .mdf [data-mdtab="text"]')).to_have_attribute("aria-selected", "true")

  def test_code_list_shows_the_path_tail(self):
    pg = self.open("#/config", wait="#cfg-list a.item")
    item = pg.locator('#cfg-list a.item[href="#/config/codes/deepcode"]')
    expect(item.locator(".meta")).to_have_text("…/z/proj")
    expect(item).to_have_attribute("title", f"id deepcode\n{self.sb.tmp}/x/y/z/proj")

  def test_file_line_with_home_as_tilde(self):
    """The file a machine is in: ~ for the home, whole in its title; narrow, it breaks after a '/' only."""
    home, d = self.sb.get("/api/config")["home"], "/.config/a-long-directory/of-shipyard/configuration"
    def answer(route):
      c = route.fetch()
      j = c.json()
      j["machines"]["spare"]["file"] = f"{home}{d}/machines/spare.toml"
      route.fulfill(response=c, json={**j, "dir": home + d})
    self.viewport = {"width": 420, "height": 800}
    try:
      pg = self.open("#/config", wait="#cfg-list a.item")
      pg.route(re.compile(r"/api/config(\?|$)"), answer)
      pg.goto(self.url + "/#/config/machines/spare")
      pg.reload()
      pg.wait_for_selector(EDITOR)
    finally:
      del self.viewport
    code = pg.locator(f"{EDITOR} .ehead .meta code", has_text="spare.toml")
    expect(code).to_have_text(f"~{d}/machines/spare.toml")
    expect(code).to_have_attribute("title", f"{home}{d}/machines/spare.toml")
    expect(pg.locator("#cfg-list .help code").first).to_have_text("~" + d)
    lines = code.evaluate("""e => { const out = []; let y = null;  // (its text, line by line)
      const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
      for (let n; (n = w.nextNode());)
        for (let i = 0; i < n.length; i++) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1);
          const b = r.getBoundingClientRect(); if (y === null || b.top > y + 4) { out.push(''); y = b.top; } out[out.length - 1] += n.data[i]; }
      return out; }""")
    self.assertGreater(len(lines), 1)
    for x in lines[:-1]:
      self.assertTrue(x.endswith("/"), lines)

  def test_long_directory_stays_in_the_list(self):
    """The configuration's directory below the list: a name with '-' longer than the list is wide, broken, not cut off."""
    name = "2cc5259f-d4e9-4214-ba9e-89c6240ef897"
    pg = self.open("#/config", wait="#cfg-list a.item")
    def answer(route):
      c = route.fetch()
      route.fulfill(response=c, json={**c.json(), "dir": f"/tmp/{name}/cfg"})
    pg.route(re.compile(r"/api/config(\?|$)"), answer)
    pg.reload()
    code = pg.locator("#cfg-list .help code").first
    expect(code).to_have_text(f"/tmp/{name}/cfg")
    self.assertLessEqual(*code.evaluate("""e => [Math.max(...[...e.querySelectorAll('*')].map(x => x.getBoundingClientRect().right)),
      e.closest('#cfg-list').getBoundingClientRect().right]"""))

  # deleting
  def test_delete_machine_and_restore_it_from_the_deleted(self):
    """Delete: the file gone, the machine under Deleted; its history there, a version of it restored: a new machine
    of that name whose history goes on."""
    raw = f'[machines.doomed]\nroot = "{self.sb.tmp / "doomed-root"}"  # kept\njobs = 3\n[machines.doomed.envs.default]\n'
    self.sb.post("/api/config/machines", {"raw": raw})
    f = self.cfg("machines/doomed.toml")
    self.assertTrue(f.exists())
    pg = self.edit("#/config/machines/doomed")
    self.assertTrue(self.delete(pg).ok)
    self.assertFalse(f.exists())
    expect(pg).to_have_url(re.compile(r"#/config$"))
    expect(pg.locator('#cfg-list a.item[href="#/config/machines/doomed"]')).to_have_count(0)
    self.assertNotIn("doomed", self.sb.get("/api/config")["machines"])
    self.assertEqual([v["origin"] for v in self.history("machines", "doomed")], ["deleted", "created"])
    # under Deleted: its history, the version before the removal chosen; Restore… loads it into a new machine
    pg.locator("#cfg-list details.cfgdel summary").click()
    pg.locator('#cfg-list [data-hdel="machines"][data-hkey="doomed"]').click()
    dlg = pg.locator("#vhist-dlg")
    expect(dlg.locator("tr[data-hv]")).to_have_count(2)
    expect(dlg.locator('tr[data-hv="1"]')).to_have_class(ON)
    dlg.locator('button[data-hrestore="1"]').click()
    expect(pg).to_have_url(re.compile(r"#/config/machines/_new/toml$"))
    expect(pg.locator(f"{EDITOR} .banner.info")).to_contain_text("removed machine doomed")
    expect(pg.locator("#cfg-raw")).to_have_value(raw)
    expect(pg.locator(f"{EDITOR} .idchip")).to_have_text("id doomed when added")  # (its own id, not the next number)
    expect(pg.locator(EDITOR)).to_contain_text(f"goes into {f}")
    self.assertFalse(f.exists())  # (not saved yet)
    self.save(pg)
    self.assertEqual(f.read_text(), raw)  # (its comment too)
    vs = self.history("machines", "doomed")
    self.assertEqual([v["origin"] for v in vs], ["restore", "deleted", "created"])
    self.assertIn("restored version 1 of removed machine doomed", vs[0]["note"])
    expect(pg).to_have_url(re.compile(r"#/config/machines/doomed/toml$"))  # (added from its TOML: on it)

  def test_added_while_the_list_of_before_is_still_on_its_way(self):
    """The configuration asked for before a Save, its answer after it: the one just added stays open, in the list."""
    pg, held = self.edit("#/config/machines/local"), []
    def hold(route):
      if held:
        return route.continue_()
      held.append(route)
      held.append(route.fetch())
    pg.route("**/api/config", hold)
    pg.locator('#cfg-list [data-cfg-new="machines"]').click()
    pg.locator(f'{EDITOR} [data-ctab="toml"]').click()
    pg.locator("#cfg-raw").fill(f'[machines.lately]\nroot = "{self.sb.tmp / "lately-root"}"\n[machines.lately.envs.default]\n')
    self.until(pg, lambda: len(held) == 2, msg="the list asked for as New was opened")
    self.save(pg)
    expect(pg).to_have_url(re.compile(r"#/config/machines/lately/toml$"))
    route, answer = held
    self.assertNotIn("lately", answer.json()["machines"])
    with pg.expect_response("**/api/config"):
      route.fulfill(response=answer)
    pg.wait_for_timeout(200)
    expect(pg).to_have_url(re.compile(r"#/config/machines/lately/toml$"))
    expect(pg.locator('#cfg-list a.item[href="#/config/machines/lately"]')).to_have_attribute("aria-current", "page")
    expect(pg.locator('#toasts .toast[role="alert"]')).to_have_count(0)

  def test_delete_refused_while_a_code_names_it(self):
    """Delete of a machine a code names: refused at once, not asked first nor sent; the codes named, by title and
    the key there (the TOML path in its tooltip)."""
    f = self.cfg("machines/local.toml")
    text, versions = f.read_text(), self.history("machines", "local")
    pg = self.edit("#/config/machines/local")
    asked, posted = [], []
    pg.on("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    pg.on("request", lambda r: r.method == "POST" and posted.append(r.url))
    btn = pg.locator(f'{EDITOR} button[data-cfg="delete"]')
    expect(btn).to_have_attribute("aria-disabled", "true")
    expect(btn).to_have_attribute("title", re.compile(r"named in .*demo \(\.machines\)"))
    btn.click(force=True)  # (aria-disabled: Playwright takes it for disabled; it is clicked as any button)
    toast = pg.locator('#toasts .toast[role="alert"] .tmsg')
    expect(toast).to_contain_text(re.compile(r"^local is named in .*demo \(\.machines\).*: change those first"))
    expect(pg.locator('#cfg-out .err-inline span[title="codes.demo.machines"]')).to_have_text("demo (.machines)")
    pg.wait_for_timeout(300)  # (a request it made would be under way by now)
    self.assertEqual(asked, [])
    self.assertEqual([u for u in posted if u.endswith("/delete")], [])
    self.assertEqual(f.read_text(), text)
    self.assertEqual(self.history("machines", "local"), versions)
    self.assertIn("local", self.sb.get("/api/config")["machines"])

  def test_delete_names_the_studies_that_run_there(self):
    """Delete of a machine studies run on (no code names it): asked first, the studies named by title."""
    d = self.sb.studies / "onoutside"
    d.mkdir()
    self.addCleanup(lambda: (d / "study.toml").unlink(missing_ok=True) or d.rmdir())
    (d / "study.toml").write_text('title = "On outside"\ncode = "demo"\ntargets = ["outside%default"]\n')
    pg = self.edit("#/config/machines/outside")
    asked = []
    pg.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    expect(pg.locator(f'{EDITOR} button[data-cfg="delete"]')).not_to_have_attribute("aria-disabled", "true")
    pg.locator(f'{EDITOR} button[data-cfg="delete"]').click()
    self.until(pg, lambda: asked, msg="the question")
    self.assertIn("Studies On outside run there: they no longer plan without it.", asked[0])
    self.assertTrue(self.cfg("machines/outside.toml").exists())

  def test_delete_asks_first(self):
    """Delete: asked first; dismissed, nothing is sent and the code stays."""
    f = self.cfg("codes/tomlcode.toml")
    pg = self.edit("#/config/codes/tomlcode")
    asked, posted = [], []
    pg.on("request", lambda r: r.method == "POST" and posted.append(r.url))
    pg.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    pg.locator(f'{EDITOR} button[data-cfg="delete"]').click()
    self.until(pg, lambda: asked, msg="the question")
    self.assertIn("code tomlcode", asked[0])
    pg.wait_for_timeout(300)  # (a request it made would be under way by now)
    self.assertEqual([u for u in posted if u.endswith("/delete")], [])
    self.assertTrue(f.exists())
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Code tomlcode")
    self.assertIn("tomlcode", self.sb.get("/api/config")["codes"])

  def test_delete_code(self):
    """A code no other names, deleted: its file gone, its row gone from the builds matrix, its removal in its
    history."""
    raw = f'[codes.gonecode]\npath = "{self.sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\n'
    self.sb.post("/api/config/codes", {"raw": raw})
    f = self.cfg("codes/gonecode.toml")
    self.assertIn("gonecode", {r["code"] for r in self.sb.get("/api/state")["rows"]})
    pg = self.edit("#/config/codes/gonecode")
    self.assertTrue(self.delete(pg).ok)
    self.assertFalse(f.exists())
    expect(pg).to_have_url(re.compile(r"#/config$"))
    expect(pg.locator('#cfg-list a.item[href="#/config/codes/gonecode"]')).to_have_count(0)
    expect(pg.locator('#cfg-list [data-hdel="codes"][data-hkey="gonecode"]')).to_have_count(1)
    self.assertNotIn("gonecode", self.sb.get("/api/config")["codes"])
    self.assertNotIn("gonecode", {r["code"] for r in self.sb.get("/api/state")["rows"]})
    self.assertEqual([v["origin"] for v in self.history("codes", "gonecode")], ["deleted", "created"])
    self.assertTrue(self.cfg("codes/demo.toml").exists())  # (only it)

  # the history
  def test_commands_not_on_history(self):
    """The Commands drawer is the form's: not on History (nor its button); back on the Form, open again."""
    pg = self.edit("#/config/codes/formcode")
    pg.locator(f"{EDITOR} [data-cmd-open]").click()
    expect(pg.locator("#cmdpanel")).to_be_visible()
    self.tab(pg, "history")
    expect(pg.locator(f"{EDITOR} .vhist")).to_be_visible()
    expect(pg.locator("#cmdpanel")).to_have_count(0)
    expect(pg.locator("[data-cmd-open]")).to_have_count(0)
    self.tab(pg, "form")
    expect(pg.locator("#cmdpanel")).to_be_visible()
    pg.locator("[data-cmd-close]").click()

  def test_other_entry_opens_on_form(self):
    """The tab is the entry's: another machine or code opens on its Form; Open in History → still lands on History."""
    pg = self.edit("#/config/codes/formcode")
    self.tab(pg, "history")
    pg.locator('#cfg-list a.item[href="#/config/codes/tomlcode"]').click()
    expect(pg).to_have_url(re.compile(r"#/config/codes/tomlcode$"))
    expect(pg.locator(f'{EDITOR} .tabs [data-ctab="form"]')).to_have_class(ON)
    expect(pg.locator(f"{EDITOR} .csteps")).to_be_visible()
    # a version of another (as a build links it): its dialog, then its History
    pg.evaluate("""document.querySelector('#cfg-editor').insertAdjacentHTML('beforeend',
      '<a id="vref" data-hopen="codes" data-hkey="formcode" data-hn="1" data-hlabel="Code formcode: version 1">v1</a>')""")
    pg.locator("#vref").click()
    pg.locator("#vhist-dlg [data-hgoto]").click()
    expect(pg).to_have_url(re.compile(r"#/config/codes/formcode/history$"))
    expect(pg.locator(f'{EDITOR} .tabs [data-ctab="history"]')).to_have_class(ON)
    # and back to the first: its Form
    pg.locator('#cfg-list a.item[href="#/config/codes/tomlcode"]').click()
    expect(pg.locator(f'{EDITOR} .tabs [data-ctab="form"]')).to_have_class(ON)

  def test_tabs_by_keyboard(self):
    """The arrows in the steps (down and up too) and in Form, TOML, History: the tab there, shown, the focus on it; one
    refused (changes not saved, kept): on the one shown. Commands: the focus in the drawer, back on its button."""
    pg = self.open("#/config/codes/demo", wait=EDITOR)
    step = lambda k: pg.locator(f'{EDITOR} .csteps [data-cstep="{k}"]')
    tab = lambda k: pg.locator(f'{EDITOR} [data-ctab="{k}"]')
    step("code").focus()
    for _ in range(3):
      pg.keyboard.press("ArrowDown")
    expect(step("build")).to_have_attribute("aria-selected", "true")
    expect(step("build")).to_be_focused()
    expect(pg.locator(f'{EDITOR} [data-cpanel="build"]')).to_be_visible()
    expect(step("code")).to_have_attribute("tabindex", "-1")
    tab("form").focus()
    pg.keyboard.press("ArrowRight")
    expect(pg.locator("#cfg-raw")).to_be_visible()
    expect(tab("toml")).to_be_focused()
    pg.keyboard.press("End")
    expect(tab("history")).to_have_attribute("aria-selected", "true")
    expect(tab("history")).to_be_focused()
    pg.keyboard.press("Home")
    expect(tab("form")).to_be_focused()
    pg.locator(f'{EDITOR} [data-cmd-open]').press("Enter")
    expect(pg.locator("#cmdpanel b").first).to_be_focused()
    pg.locator("[data-cmd-close]").press("Enter")
    expect(pg.locator(f'{EDITOR} [data-cmd-open]')).to_be_focused()
    step("code").click()
    pg.locator(f'{EDITOR} [data-f="description"]').first.fill("typed")
    tab("form").focus()
    pg.once("dialog", lambda d: d.dismiss())
    pg.keyboard.press("End")
    expect(tab("form")).to_be_focused()
    expect(pg.locator(f'{EDITOR} [data-f="description"]').first).to_have_value("typed")

  def test_keyboard_reaches_tabs_and_blocks(self):
    """By Tab: the step on, from the title back, and a block's ▸, a button that says whether it is open (by whatever
    opened it, also drawn anew); Enter opens and closes it. Ctrl+S in the TOML saves."""
    f = self.cfg("machines/spare.toml")
    pg = self.edit("#/config/machines/spare")
    downloads = []
    pg.on("download", lambda d: downloads.append(d))
    on = lambda sel: pg.evaluate("sel => document.activeElement.matches(sel)", sel)

    def tab_to(sel, key="Tab", most=10):  # (key until the focus is on sel)
      for _ in range(most):
        pg.keyboard.press(key)
        if on(sel):
          return
      self.fail(f"{most} times {key}: {sel} not reached")

    self.field(pg, "machine", "title").focus()
    tab_to(f'{EDITOR} button[role="tab"][data-cstep="machine"]', "Shift+Tab")
    tab_to('[data-cstep="envs"]', "ArrowRight")
    expect(pg.locator(f'{EDITOR} [data-cpanel="envs"]')).to_be_visible()
    block = pg.locator("#cfg-envs .sub", has=pg.locator('[data-orig="default"]'))
    tog, shut = block.locator(".subtog"), re.compile(r"\bclosed\b")
    expect(tog).to_have_attribute("aria-expanded", "false")
    tab_to("#cfg-envs .sub .subtog")
    expect(tog).to_be_focused()
    self.assertNotEqual(tog.evaluate("e => getComputedStyle(e).outlineStyle"), "none")
    pg.keyboard.press("Enter")
    expect(tog).to_have_attribute("aria-expanded", "true")
    expect(block).not_to_have_class(shut)
    expect(tog).to_be_focused()
    pg.keyboard.press("Tab")
    expect(block.locator("[data-key]")).to_be_focused()
    self.tab(pg, "toml")
    self.tab(pg, "form")  # (drawn anew: open as it was)
    expect(tog).to_have_attribute("aria-expanded", "true")
    expect(block).not_to_have_class(shut)
    tog.press("Space")
    expect(tog).to_have_attribute("aria-expanded", "false")
    expect(block).to_have_class(shut)
    block.locator(".row b").click()  # (its line)
    expect(tog).to_have_attribute("aria-expanded", "true")
    tog.click()
    expect(block).to_have_class(shut)
    expect(tog).to_have_attribute("aria-expanded", "false")
    pg.locator(f'{EDITOR} [data-cfg-add="envs"]').click()  # (a new one: open)
    expect(pg.locator("#cfg-envs .sub").last.locator(".subtog")).to_have_attribute("aria-expanded", "true")
    pg.locator("#cfg-envs .sub").last.locator("[data-cfg-rm]").click()

    self.tab(pg, "toml")
    raw = pg.locator("#cfg-raw")
    raw.fill(f.read_text() + "# by its key\n")
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/config/machines/spare"), timeout=30000) as resp:
      raw.press("Control+s")
    self.assertTrue(resp.value.ok, resp.value.text())
    self.assertTrue(f.read_text().endswith("# by its key\n"), f.read_text())
    expect(pg.locator("#cfg-unsaved")).to_be_hidden()
    self.assertEqual(downloads, [])

  def test_step_kept_across_machines(self):
    """Another machine (another code) clicked in the list: on the same step, the URL too, Back and Forward each as it
    was; a code after a machine, a new one, a link without a step: the first step."""
    item = lambda x: pg.locator(f'#cfg-list a.item[href="#/config/{x}"]')  # noqa: E731
    panel = lambda s: pg.locator(f'{EDITOR} [data-cpanel="{s}"]')  # noqa: E731
    pg = self.edit("#/config/machines/spare")
    self.step(pg, "envs")
    item("machines/outside").click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Machine outside")
    expect(panel("envs")).to_be_visible()
    expect(pg.locator(f'{EDITOR} .csteps [data-cstep="envs"]')).to_have_class(ON)
    expect(pg).to_have_url(re.compile(r"#/config/machines/outside/envs$"))
    self.step(pg, "run")  # (a step both kinds have: kept among machines only)
    pg.go_back()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Machine spare")
    expect(panel("envs")).to_be_visible()
    pg.go_forward()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Machine outside")
    expect(panel("run")).to_be_visible()
    item("codes/formcode").click()
    expect(panel("code")).to_be_visible()
    self.step(pg, "build")
    item("codes/tomlcode").click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Code tomlcode")
    expect(panel("build")).to_be_visible()
    # changes not saved: asked once, then on the step
    self.field(pg, "build", "build_type").fill("Debug")
    asked = []
    pg.once("dialog", lambda d: (asked.append(d.message), d.accept()))
    item("codes/formcode").click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Code formcode")
    expect(panel("build")).to_be_visible()
    self.assertEqual(len(asked), 1, asked)
    item("machines/spare").click()
    expect(panel("machine")).to_be_visible()
    self.step(pg, "envs")
    pg.locator('#cfg-list [data-cfg-new="machines"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("New machine")
    expect(panel("machine")).to_be_visible()
    self.step(pg, "envs")
    item("machines/spare").click()  # (from a new one: its first)
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("Machine spare")
    expect(panel("machine")).to_be_visible()
    self.assertNoPageErrors(pg)

  def test_history_shows_versions_and_restores_one(self):
    f = self.cfg("machines/spare.toml")
    v1 = f.read_text()
    self.sb.post("/api/config/machines/spare", {"raw": v1.replace("jobs = 1", "jobs = 2")})
    v2 = f.read_text()
    self.assertIn("jobs = 2", v2)
    pg = self.edit("#/config/machines/spare")
    self.tab(pg, "history")
    rows = pg.locator(f"{EDITOR} .vhist tr[data-hv]")
    expect(rows).to_have_count(2)
    newest = pg.locator(f'{EDITOR} .vhist tr[data-hv="2"]')
    expect(newest).to_have_class(ON)  # (the newest chosen)
    expect(newest).to_contain_text("(now)")
    expect(newest.locator(".vhsum")).to_contain_text("jobs: 1 → 2")
    expect(pg.locator(f'{EDITOR} .vhist tr[data-hv="1"]')).to_contain_text("as found")
    diff = pg.locator(f"{EDITOR} .vhist .vdiff")
    expect(diff.locator(".da")).to_contain_text(["+jobs = 2"])
    expect(diff.locator(".dr")).to_contain_text(["-jobs = 1"])
    expect(pg.locator(f'{EDITOR} button[data-hrestore], {EDITOR} [data-hagainst="now"]')).to_have_count(0)  # (how it is now)
    # version 1: against now; then restored into the TOML tab, saved
    pg.locator(f'{EDITOR} .vhist tr[data-hv="1"]').click()
    expect(pg.locator(f'{EDITOR} .vhist tr[data-hv="1"]')).to_have_class(ON)
    pg.locator(f'{EDITOR} [data-hagainst="now"]').click()
    expect(pg.locator(f'{EDITOR} [data-hagainst="now"]')).to_have_class(ON)
    expect(pg.locator(f"{EDITOR} .vhist .vdiff .da")).to_contain_text(["+jobs = 2"])
    pg.locator(f'{EDITOR} button[data-hrestore="1"]').click()
    expect(pg.locator(f'{EDITOR} .tabs [data-ctab="toml"]')).to_have_class(ON)
    expect(pg.locator(f"{EDITOR} .banner.info")).to_contain_text("Version 1")
    expect(pg.locator("#cfg-raw")).to_have_value(v1)
    self.assertEqual(f.read_text(), v2)  # (not saved yet)
    self.save(pg)
    self.assertEqual(f.read_text(), v1)
    vs = self.history("machines", "spare")
    self.assertEqual([v["origin"] for v in vs], ["restore", "TOML", "found"])
    self.assertEqual(vs[0]["note"], "restored version 1")
    self.assertIn("jobs: 2 → 1", vs[0]["changes"])
    self.assertEqual(self.sb.get("/api/config")["machines"]["spare"]["form"]["jobs"], "1")

  def test_history_compare_two_versions(self):
    """Any two versions: 'against v…' of a version. The newest, how it is now: nothing to restore, no Against now."""
    self.sb.post("/api/config/codes", {"raw": f'[codes.cmpcode]\npath = "{self.sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\n'})
    pg = self.edit("#/config/codes/cmpcode/build")
    for bt in ("Debug", "Release"):
      self.field(pg, "build", "build_type").fill(bt)
      expect(pg.locator("#cfg-unsaved")).to_be_visible()
      pg.locator(EDITOR).evaluate("e => { e.dataset.was = 1; }")
      self.save(pg)
      expect(pg.locator(f"{EDITOR}[data-was]")).to_have_count(0)  # (drawn anew, as saved: what is typed before that is lost)
    self.assertEqual([v["n"] for v in self.history("codes", "cmpcode")], [3, 2, 1])
    self.tab(pg, "history")
    hist = pg.locator(f"{EDITOR} .vhist")
    row = lambda n: hist.locator(f'tr[data-hv="{n}"]')  # noqa: E731
    against = hist.locator("select[data-hagainst-n]")
    expect(row(3)).to_have_class(ON)
    expect(against.locator("option")).to_have_text(["against v…", "against v2", "against v1"])
    expect(hist.locator("[data-hagainst=now], [data-hrestore]")).to_have_count(0)
    expect(hist.locator("[data-hagainst=prev]")).to_have_class(ON)
    # the newest against the first: Debug is not in between
    against.select_option("1")
    expect(hist.locator(".vdiff .da")).to_contain_text(['build_type = "Release"'])
    expect(hist.locator(".vdiff")).not_to_contain_text("Debug")
    # (the first itself, chosen then: what it changed)
    row(1).click()
    expect(hist.locator("[data-hagainst=prev]")).to_have_class(ON)
    expect(hist.locator("[data-hagainst=now], [data-hrestore]")).to_have_count(2)
    row(2).click()
    with pg.expect_request(lambda r: "/codes/cmpcode/2/diff" in r.url and "against=3" in r.url):
      against.select_option("3")
    expect(hist.locator(".segs .on")).to_have_count(0)
    expect(against).to_have_value("3")
    expect(hist).to_contain_text("− v3, + v2")
    expect(hist.locator(".vdiff .dr")).to_contain_text(['build_type = "Release"'])
    expect(hist.locator(".vdiff .da")).to_contain_text(['build_type = "Debug"'])
    # now, then the newest: there is no against now
    hist.locator("[data-hagainst=now]").click()
    expect(against).to_have_value("")
    expect(hist).to_contain_text("− v2, + now")
    row(3).click()
    expect(hist.locator("[data-hagainst=prev]")).to_have_class(ON)
    expect(hist.locator(".vdiff .dr")).to_contain_text(['build_type = "Debug"'])
    self.assertNoPageErrors(pg)

  def test_note_survives_summary_refresh(self):
    """The note beside Save in the Summary: there after a change elsewhere and on the TOML tab, no change by itself;
    with Save in the version. A Save that changes nothing makes none: said."""
    self.sb.post("/api/config/codes", {"raw": f'[codes.notecode]\npath = "{self.sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\n'})
    pg = self.edit("#/config/codes/notecode/summary")
    note = pg.locator("#cfg-note")
    note.fill("Kokkos 4.5")
    pg.wait_for_timeout(400)  # (the marks' timer)
    expect(pg.locator("#cfg-unsaved")).to_be_hidden()
    self.step(pg, "build")
    self.field(pg, "build", "build_type").fill("Debug")
    self.step(pg, "summary")
    expect(pg.locator("#cfg-summary pre[data-lang=toml]")).to_contain_text('build_type = "Debug"')
    expect(note).to_have_value("Kokkos 4.5")
    self.tab(pg, "toml")
    expect(note).to_have_value("Kokkos 4.5")
    self.save(pg)
    expect(note).to_have_value("")
    self.assertEqual(self.history("codes", "notecode")[0]["note"], "Kokkos 4.5")
    self.tab(pg, "history")
    expect(pg.locator(f'{EDITOR} .vhist tr[data-hv="2"] .vhnote')).to_have_text("· Kokkos 4.5")
    self.tab(pg, "toml")
    note.fill("nothing new")
    self.save(pg)
    expect(pg.locator(".toast", has_text="the note is not kept")).to_be_visible()
    self.assertEqual(len(self.history("codes", "notecode")), 2)
    self.assertNoPageErrors(pg)

  def test_history_restore_back_to_now(self):
    """A version loaded and not wanted: Back to how it is now (nothing written)."""
    f = self.cfg("machines/spare2.toml")
    self.sb.post("/api/config/machines/spare2", {"raw": f.read_text().replace("jobs = 1", "jobs = 4")})
    now = f.read_text()
    versions = self.history("machines", "spare2")
    pg = self.edit("#/config/machines/spare2")
    self.tab(pg, "history")
    pg.locator(f'{EDITOR} .vhist tr[data-hv="1"]').click()
    pg.locator(f'{EDITOR} button[data-hrestore="1"]').click()
    expect(pg.locator(f"{EDITOR} .banner.info")).to_contain_text("Version 1")
    expect(pg.locator("#cfg-raw")).to_have_value(re.compile(r"jobs = 1\b"))  # (version 1 loaded)
    pg.once("dialog", lambda d: d.accept())  # (Discard the changes?)
    pg.locator(f"{EDITOR} [data-hback]").click()
    expect(pg.locator(f"{EDITOR} .banner.info")).to_have_count(0)
    expect(pg.locator("#cfg-raw")).to_have_value(now)
    self.assertEqual(f.read_text(), now)
    self.assertEqual(self.history("machines", "spare2"), versions)

  # the files changed on disk
  def test_change_on_disk_is_read_again_and_kept_in_the_history(self):
    f = self.cfg("machines/outside.toml")
    self.assertEqual(self.sb.get("/api/config")["machines"]["outside"]["form"]["description"], "")
    self.history("machines", "outside")  # (as found, before the change)
    f.write_text(f.read_text().replace("jobs = 1", 'jobs = 1\ndescription = "changed on disk"'))
    bump(f)
    self.assertEqual(self.sb.get("/api/config")["machines"]["outside"]["form"]["description"], "changed on disk")
    vs = self.history("machines", "outside")
    self.assertEqual(vs[0]["origin"], "outside")
    self.assertIn('description = "changed on disk"', vs[0]["changes"])
    pg = self.edit("#/config/machines/outside")
    expect(self.field(pg, "machine", "description")).to_have_value("changed on disk")
    self.tab(pg, "history")
    expect(pg.locator(f'{EDITOR} .vhist tr[data-hv="{vs[0]["n"]}"]')).to_contain_text("changed outside shipyard")

  def test_save_of_what_changed_on_disk_meanwhile_asks(self):
    """A field changed, then the file on disk: Save refused (409), a banner says so, the file keeps the outside edit;
    Save mine anyway writes the form's value."""
    f = self.cfg("machines/stale.toml")
    pg = self.edit("#/config/machines/stale")
    self.field(pg, "machine", "description").fill("mine")
    f.write_text(f.read_text().replace("jobs = 1", "jobs = 3"))
    bump(f)
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/config/machines/stale")) as resp:
      pg.locator(f'{EDITOR} .ehead button[data-cfg="save"]').click()
    self.assertEqual(resp.value.status, 409)
    banner = pg.locator("#cfg-out .banner[role=alert]")
    expect(banner).to_contain_text("Changed since you opened it")
    self.assertIn("jobs = 3", f.read_text())
    self.assertNotIn("mine", f.read_text())
    expect(self.field(pg, "machine", "description")).to_have_value("mine")  # (yours kept)
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/config/machines/stale")) as resp:
      banner.locator('[data-conflict="force"]').click()
    self.assertTrue(resp.value.ok)
    self.sb.wait_for(lambda: tomllib.loads(f.read_text())["machines"]["stale"].get("description") == "mine", 10, msg="saved")
    expect(pg.locator("#cfg-out .banner")).to_have_count(0)
    pg.errors[:] = [e for e in pg.errors if not re.search(r"status of 409\b", e)]  # (the refusal asked for)

  def test_clean_editor_loaded_again_when_the_file_changes(self):
    """Nothing changed in the editor: the file changed on disk shows in it, without a reload of the page; changed in
    it: not loaded, a banner says so (Load it: as on disk)."""
    f = self.cfg("machines/live.toml")
    pg = self.edit("#/config/machines/live")
    pg.wait_for_timeout(500)  # (the page's first state seen)
    f.write_text(f.read_text().replace("jobs = 1", 'jobs = 1\ndescription = "from disk"'))
    bump(f)
    expect(self.field(pg, "machine", "description")).to_have_value("from disk", timeout=6000)
    self.field(pg, "machine", "description").fill("mine")
    f.write_text(f.read_text().replace("from disk", "from disk again"))
    bump(f)
    banner = pg.locator("#cfg-out .banner[role=alert]")
    expect(banner).to_contain_text("Changed on disk meanwhile", timeout=6000)
    expect(self.field(pg, "machine", "description")).to_have_value("mine")
    pg.once("dialog", lambda d: d.accept())  # (Discard the changes?)
    banner.locator('[data-conflict="load"]').click()
    expect(self.field(pg, "machine", "description")).to_have_value("from disk again")
    expect(pg.locator("#cfg-out .banner")).to_have_count(0)

  def test_file_removed_on_disk_is_a_removal(self):
    f = self.sb.write("machines/vanish.toml", f'[machines.vanish]\nroot = "{self.sb.tmp / "vanish-root"}"\n[machines.vanish.envs.default]\n')
    bump(f)
    self.assertIn("vanish", self.sb.get("/api/config")["machines"])
    f.unlink()
    self.assertNotIn("vanish", self.sb.get("/api/config")["machines"])
    # (the read after this one: config_view lists the deleted before it reads the configuration again, so the read
    # that notices the removal does not list it yet; not checked here, as it is not meant so)
    c = self.sb.get("/api/config")
    self.assertIn(("machines", "vanish"), {(d["kind"], d["name"]) for d in c["deleted"]})
    self.assertEqual([v["origin"] for v in self.history("machines", "vanish")], ["deleted", "found"])
    pg = self.edit("#/config")
    expect(pg.locator('#cfg-list a.item[href="#/config/machines/vanish"]')).to_have_count(0)
    expect(pg.locator('#cfg-list [data-hdel="machines"][data-hkey="vanish"]')).to_have_count(1)
    pg = self.edit("#/config/machines/vanish")
    expect(pg.locator(".toast[role=alert]")).to_contain_text("No machine vanish")  # (said, and the lists shown)
    expect(pg).to_have_url(re.compile(r"#/config/machines$"))

  def test_broken_file_on_disk_shown_until_put_right(self):
    f = self.sb.write("machines/broken.toml", "[machines.broken\nroot = 1\n")
    self.addCleanup(lambda: f.unlink(missing_ok=True))
    bump(f)
    c = self.sb.get("/api/config")
    self.assertIn("broken.toml", c["error"] or "")
    self.assertEqual(c["machines"], {})
    pg = self.open("#/config", wait="#cfg-banner .banner.err")
    expect(pg.locator("#cfg-banner .banner.err")).to_contain_text("broken.toml")
    f.unlink()
    c = self.sb.get("/api/config")
    self.assertIsNone(c["error"])
    self.assertIn("local", c["machines"])
    pg = self.edit("#/config")
    expect(pg.locator("#cfg-banner .banner.err")).to_have_count(0)
    expect(pg.locator('#cfg-list a.item[href="#/config/machines/local"]')).to_have_count(1)


class EmptyConfigPageTest(PageTest):
  """Nothing configured: the editor's pane offers this computer or a machine over ssh, the new machine's form begun."""
  study = False

  @classmethod
  def prepare(cls, sb):
    cls.local = (sb.cfg_dir / "machines/local.toml").read_text()
    (sb.cfg_dir / "machines/local.toml").unlink()
    (sb.cfg_dir / "codes/demo.toml").unlink()

  def test_new_code_once_a_machine_is_there(self):
    """New code with no machine, then one added on disk: the form, not 'there is none yet' as drawn before."""
    pg = self.open("#/config/codes/_new", wait="#cfg-editor .banner.info")
    f = self.sb.cfg_dir / "machines/local.toml"
    try:
      f.write_text(self.local)
      expect(pg.locator("#cfg-list a.item[href='#/config/machines/local']")).to_have_count(1, timeout=15000)
      expect(pg.locator(f'{EDITOR} input[data-f="title"]')).to_be_visible()
      expect(pg.locator(f"{EDITOR} .banner.info")).to_have_count(0)
    finally:
      f.unlink()

  def test_first_machine(self):
    pg = self.open("#/config", wait="#v-config:not([hidden])")
    expect(pg.locator("#cfg-editor")).to_contain_text("No machines yet.")
    expect(pg.locator("#cfg-banner")).to_contain_text("Add a machine")
    expect(pg.locator("#cfg-list .help")).to_contain_text("shipyard.toml")
    dialogs = []
    pg.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
    pg.locator('#cfg-editor [data-cfg-first="here"]').click()
    pg.wait_for_function("() => location.hash === '#/config/machines/_new'")
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("New machine")
    expect(pg.locator(f'{EDITOR} input[data-f="title"]')).to_have_value(self.sb.get("/api/config")["hostname"])
    expect(pg.locator(f'{EDITOR} input[data-f="host"]')).to_have_value("")
    expect(pg.locator(f'{EDITOR} input[data-f="root"]')).to_be_focused()
    expect(pg.locator("#cfg-unsaved")).to_be_visible()  # (the title given counts as typed)
    pg.go_back()
    pg.wait_for_function("() => location.hash === '#/config'")
    self.assertEqual(len(dialogs), 1, dialogs)  # (leaving asked, accepted)
    expect(pg.locator("#cfg-editor")).to_contain_text("No machines yet.")
    pg.locator('#cfg-editor [data-cfg-first="ssh"]').click()
    pg.wait_for_function("() => location.hash === '#/config/machines/_new'")
    expect(pg.locator(f'{EDITOR} input[data-f="host"]')).to_be_focused()
    expect(pg.locator(f'{EDITOR} input[data-f="title"]')).to_have_value("")
    pg.go_back()
    pg.wait_for_function("() => location.hash === '#/config'")
    self.assertEqual(len(dialogs), 1, dialogs)  # (nothing given: nothing to discard)


class NoCodeConfigPageTest(PageTest):
  """A machine and no code: the editor's pane offers the code next."""
  study = False

  @classmethod
  def prepare(cls, sb):
    (sb.cfg_dir / "codes/demo.toml").unlink()

  def test_code_next(self):
    pg = self.open("#/config", wait="#v-config:not([hidden])")
    expect(pg.locator("#cfg-editor")).to_contain_text("No codes yet.")
    expect(pg.locator("#cfg-banner")).not_to_contain_text("Nothing configured")
    pg.locator('#cfg-editor [data-cfg-new="codes"]').click()
    pg.wait_for_function("() => location.hash === '#/config/codes/_new'")
    expect(pg.locator(f'{EDITOR} input[data-f="title"]')).to_be_visible()
    expect(pg.locator(f"{EDITOR} .banner.info")).to_have_count(0)  # (a machine: the form, not 'there is none yet')


class NoMachineConfigPageTest(ConfigHelpers, PageTest):
  """A code and no machine: its Where step and Summary say that nothing is built, and the way to a machine; a new
  code: the banner in place of the form (no machine to build it on)."""
  study = False

  @classmethod
  def prepare(cls, sb):
    (sb.cfg_dir / "machines/local.toml").unlink()
    sb.write("codes/demo.toml", (sb.cfg_dir / "codes/demo.toml").read_text().replace('machines = ["local"]', "machines = []"))

  def test_no_machine_yet(self):
    pg = self.edit("#/config/codes/demo")
    self.step(pg, "where")
    where = pg.locator(f'{EDITOR} [data-cpanel="where"]')
    expect(where.locator(".cellerr")).to_contain_text("No machine yet")
    expect(where.locator(".cellerr a[href='#/config/machines/_new']")).to_be_visible()
    expect(where.locator(".mrow")).to_have_count(0)
    self.step(pg, "summary")
    box = pg.locator("#cfg-summary")
    expect(box.locator("tr", has=pg.locator("th", has_text=re.compile(r"^where$")))).to_contain_text("no machine yet")
    expect(box.locator(".banner.warn", has_text="no machine yet: nothing is built")).to_have_count(1)
    expect(box).not_to_contain_text("✓ Ready")
    expect(box).not_to_contain_text("Nothing changed")
    pg = self.edit("#/config/codes/_new")
    expect(pg.locator(f"{EDITOR} .banner.info")).to_contain_text("there is none yet")
    expect(pg.locator(f"{EDITOR} input[data-f=title]")).to_have_count(0)
    self.assertNoPageErrors(pg)


if __name__ == "__main__":
  unittest.main()
