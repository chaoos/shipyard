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

ON = re.compile(r"\bon\b")
EDITOR = "#cfg-editor .editor"
SAVE = re.compile(r"/api/config/(machines|codes)(/[\w-]+)?$")  # (what Save and Add post to)


def bump(p):
  """Its modification time clearly later (the server reads a file again when its time changed)."""
  t = time.time() + 2
  os.utime(p, (t, t))


class ConfigPageTest(PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    # machines and codes of their own for the tests that change or remove them (local and demo stay as they are)
    for name in ("spare", "spare2", "outside", "oldname"):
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
    # a machine and a code with titles (shown by them; files keep the ids)
    sb.write("machines/titled.toml", f"""\
      [machines.titled]
      title = "Titled box"
      root = "{sb.tmp / 'titled-root'}"
      [machines.titled.envs.default]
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

  # helpers
  def cfg(self, rel):
    return self.sb.cfg_dir / rel

  def open(self, hash_="", wait="#nav-builds"):
    """PageTest.open, with the API requests that failed in pg.failed ([status, path]) from the first one on."""
    pg = self.browser.new_page(viewport=self.viewport)
    pg.errors, pg.failed = [], []
    pg.on("pageerror", lambda e: pg.errors.append(f"pageerror: {e}"))
    pg.on("console", lambda m: m.type == "error" and pg.errors.append(f"console: {m.text}"))
    pg.on("response", lambda r: r.status >= 400 and pg.failed.append([r.status, r.url.split(self.url, 1)[-1]]))
    pg.set_default_timeout(15000)
    self.pages.append(pg)
    pg.goto(self.url + "/" + hash_)
    pg.wait_for_selector("html[data-ready]", state="attached")
    if wait:
      pg.wait_for_selector(wait)
    return pg

  def edit(self, hash_):
    """A page at the editor (hash_)."""
    return self.open(hash_, wait=EDITOR)

  def field(self, pg, step, key):
    """The machine's or code's own field key (in the form's step), not one of an environment or variant."""
    return pg.locator(f'{EDITOR} [data-cpanel="{step}"] [data-f="{key}"]').first

  @staticmethod
  def until(pg, what, timeout=10, msg=""):
    """what() true, waited for while the page goes on (its events come in only while Playwright waits)."""
    end = time.time() + timeout
    while not what():
      if time.time() > end:
        raise AssertionError(f"timed out after {timeout}s: {msg}")
      pg.wait_for_timeout(100)

  def step(self, pg, step):
    pg.locator(f'{EDITOR} .csteps [data-cstep="{step}"]').click()
    expect(pg.locator(f'{EDITOR} [data-cpanel="{step}"]')).to_be_visible()

  def drop_failed_requests(self, pg, paths=r"/api/config/"):
    """The console lines of requests refused as meant (4xx: the editor shows why) are no errors of the page; every
    request that failed was one of paths (a pattern), refused (400), not one that broke (500) or another."""
    for status, path in pg.failed:
      self.assertTrue(status == 400 and re.match(paths, path), f"a request failed: {status} {path}")
    pg.errors[:] = [e for e in pg.errors if not re.search(r"status of 400\b", e)]

  def save(self, pg):
    """Save (Add) clicked; the server's reply (JSON) once it has written the file and kept the version."""
    with pg.expect_response(lambda r: r.request.method == "POST" and SAVE.search(r.url), timeout=30000) as resp:
      pg.locator(f'{EDITOR} > .row button[data-cfg="save"]').click()
    self.assertTrue(resp.value.ok, f"save: {resp.value.status} {resp.value.text()}")
    return resp.value.json()

  def save_refused(self, pg, text):
    """Save (Add) clicked, the server refuses it: the reason (with text in it) shown below the editor."""
    with pg.expect_response(lambda r: r.request.method == "POST" and SAVE.search(r.url)) as resp:
      pg.locator(f'{EDITOR} > .row button[data-cfg="save"]').click()
    self.assertEqual(resp.value.status, 400)
    self.out_error(pg, text)

  def delete(self, pg):
    """Delete clicked and confirmed; the server's reply once the file is gone and the removal kept."""
    pg.once("dialog", lambda d: d.accept())
    with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/delete"), timeout=30000) as resp:
      pg.locator(f'{EDITOR} button[data-cfg="delete"]').click()
    return resp.value

  def out_error(self, pg, text):
    """The error the editor shows (below it), with text in it; the failed request's console line dropped (expected)."""
    expect(pg.locator("#cfg-out .err-inline")).to_contain_text(text)
    self.drop_failed_requests(pg)

  def history(self, kind, name):
    return self.sb.get(f"/api/history/{kind}/{name}")["versions"]

  def tab(self, pg, name):
    t = pg.locator(f'{EDITOR} .tabs [data-ctab="{name}"]')
    t.click()
    expect(t).to_have_class(ON)

  def raw(self, pg, text):
    ta = pg.locator("#cfg-raw")
    ta.fill(text)
    return ta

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
    expect(item).to_have_attribute("title", "id oldname")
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
    """+ Add with changes not saved: asked once (not again as the hash changes), then the new one's editor."""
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
    """Test (a machine without host: here): its root, git, each environment."""
    pg = self.edit("#/config/machines/local")
    pg.locator(f'{EDITOR} button[data-cfg="test"]').click()
    out = pg.locator("#cfg-out pre")
    expect(out).to_contain_text(f"root: {self.sb.root}", timeout=60000)
    expect(out).to_contain_text("git version")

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
    expect(pg.locator("#cfg-summary pre")).to_contain_text(re.compile(rf'\[machines\.{n}\]\s*title = "newbox"'))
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
    expect(pg).to_have_url(re.compile(r"#/config/codes/newcode$"))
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

  def test_id_shown_read_only(self):
    pg = self.edit("#/config/machines/spare")
    chip = pg.locator(f"{EDITOR} .idchip")
    expect(chip).to_have_text("id spare")
    expect(chip).to_have_attribute("title", re.compile("never changes"))
    expect(pg.locator(f'{EDITOR} button[data-copy="spare"]')).to_have_count(1)
    expect(pg.locator(f'{EDITOR} input[value="spare"]')).to_have_count(0)  # (no field holds it)
    expect(self.field(pg, "machine", "title")).to_have_attribute("placeholder", "spare")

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
    expect(pg).to_have_url(re.compile(r"#/config/machines/_new$"))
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
    expect(pg).to_have_url(re.compile(r"#/config/machines/doomed$"))

  def test_delete_refused_while_a_code_names_it(self):
    f = self.cfg("machines/local.toml")
    text, versions = f.read_text(), self.history("machines", "local")
    pg = self.edit("#/config/machines/local")
    self.assertEqual(self.delete(pg).status, 400)
    self.out_error(pg, "codes.demo.machines")
    self.assertEqual(f.read_text(), text)
    self.assertEqual(self.history("machines", "local"), versions)
    self.assertIn("local", self.sb.get("/api/config")["machines"])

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
    expect(pg.locator(f'{EDITOR} button[data-hrestore="2"]')).to_be_disabled()  # (how it is now)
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
    expect(pg.locator(EDITOR)).to_contain_text("No machine vanish")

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


if __name__ == "__main__":
  unittest.main()
