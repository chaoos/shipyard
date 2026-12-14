"""Form ↔ TOML in the editor of a machine or code with changes not saved: they go along, as the server reads them (the
form's as the TOML its Save writes, the TOML's as its form), said so in a banner, nothing asked; what does not go
across (a TOML that does not read, changes that are comments only) is asked; Save takes what is shown (the renames of
the form along)."""

import re
import time
import tomllib
import unittest

from tests.e2e.base import PageTest, expect
from tests.e2e.cfghelp import EDITOR, ON, SAVE, ConfigHelpers


class CarryTest(ConfigHelpers, PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    for name in ("carry", "carry2", "carry3"):
      sb.write(f"machines/{name}.toml", f"""\
        [machines.{name}]
        root = "{sb.tmp / (name + '-root')}"
        jobs = 1
        [machines.{name}.envs.default]
        """)
    sb.write("machines/gonebox.toml", f"""\
      [machines.gonebox]
      title = "Gone box"
      root = "{sb.tmp / 'gonebox-root'}"
      [machines.gonebox.envs.default]
      """)
    sb.write("machines/renbox.toml", f"""\
      [machines.renbox]
      root = "{sb.tmp / 'renbox-root'}"
      [machines.renbox.envs.e1]
      """)
    sb.write("codes/formcode.toml", f"""\
      # the file's comment
      [codes.formcode]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      """)

  def dialogs(self, pg, accept=None):
    """The dialogs that open (their messages); accept None: none expected, dismissed if one does."""
    asked = []
    pg.on("dialog", lambda d: (asked.append(d.message), d.accept() if accept else d.dismiss()))
    return asked

  def test_form_to_toml_keeps_the_edit(self):
    f = self.cfg("machines/carry.toml")
    pg = self.edit("#/config/machines/carry")
    asked = self.dialogs(pg)
    self.field(pg, "machine", "description").fill("Carried")
    self.step(pg, "builds")
    self.field(pg, "builds", "jobs").fill("3")
    self.tab(pg, "toml")
    raw = pg.locator("#cfg-raw")
    expect(raw).to_have_value(re.compile(r'description = "Carried"'))
    expect(raw).to_have_value(re.compile(r"jobs = 3\b"))
    expect(pg.locator(f"{EDITOR} .banner.info")).to_contain_text("From the form, not saved.")
    expect(pg.locator("#cfg-unsaved")).to_be_visible()
    self.assertEqual(asked, [])
    self.assertNotIn("Carried", f.read_text())
    self.save(pg)
    d = tomllib.loads(f.read_text())["machines"]["carry"]
    self.assertEqual((d["description"], d["jobs"]), ("Carried", 3))
    self.assertEqual(self.history("machines", "carry")[0]["origin"], "TOML")
    expect(pg.locator(f"{EDITOR} .banner.info")).to_have_count(0)  # (saved: as it is now)
    self.assertEqual(asked, [])

  def test_toml_to_form_keeps_the_edit(self):
    pg = self.edit("#/config/machines/carry2/toml")
    asked = self.dialogs(pg, accept=True)
    text = pg.locator("#cfg-raw").input_value()
    self.raw(pg, text.replace("jobs = 1", "jobs = 7"))
    self.tab(pg, "form")
    expect(pg.locator(f"{EDITOR} .banner.info")).to_contain_text("From the TOML, not saved.")
    self.step(pg, "builds")
    expect(self.field(pg, "builds", "jobs")).to_have_value("7")
    expect(pg.locator("#cfg-unsaved")).to_be_visible()
    self.assertEqual(asked, [])
    # the form as saved: asked, then jobs 1
    pg.locator(f"{EDITOR} .banner.info [data-hback]").click()
    expect(self.field(pg, "builds", "jobs")).to_have_value("1")
    expect(pg.locator(f"{EDITOR} .banner.info")).to_have_count(0)
    self.assertEqual(len(asked), 1)
    # carried again; leaving for another machine asks to discard
    self.tab(pg, "toml")
    self.assertEqual(len(asked), 1)  # (nothing changed: not asked)
    self.raw(pg, text.replace("jobs = 1", "jobs = 7"))
    self.tab(pg, "form")
    self.assertEqual(len(asked), 1)
    pg.locator('#cfg-list a.item[href="#/config/machines/carry3"]').click()
    expect(pg.locator(f"{EDITOR} .idchip")).to_contain_text("id carry3")
    self.assertEqual(len(asked), 2)
    self.assertIn("Discard", asked[1])
    pg.go_back()  # (discarded: as saved again)
    expect(pg.locator(f"{EDITOR} .idchip")).to_contain_text("id carry2")
    expect(pg.locator(f"{EDITOR} .banner.info")).to_have_count(0)
    self.assertEqual(tomllib.loads(self.cfg("machines/carry2.toml").read_text())["machines"]["carry2"]["jobs"], 1)

  def test_toml_title_carried_to_the_form(self):
    pg = self.edit("#/config/machines/carry3/toml")
    asked = self.dialogs(pg, accept=True)
    text = pg.locator("#cfg-raw").input_value()
    self.raw(pg, text.replace("[machines.carry3]\n", '[machines.carry3]\ntitle = "Carry 3"\n'))
    self.tab(pg, "form")
    expect(self.field(pg, "machine", "title")).to_have_value("Carry 3")
    self.assertEqual(asked, [])
    pg.locator('#cfg-list a.item[href="#/config/machines/carry"]').click()  # (left unsaved: discarded)
    expect(pg.locator(f"{EDITOR} .idchip")).to_contain_text("id carry")
    self.assertEqual(len(asked), 1)
    self.assertNotIn("title", self.cfg("machines/carry3.toml").read_text())

  def test_toml_that_does_not_parse_asks_before_the_form(self):
    pg = self.edit("#/config/machines/carry3/toml")
    text = pg.locator("#cfg-raw").input_value()
    bad = text.replace("jobs = 1", "jobs = = 1")
    self.raw(pg, bad)
    asked = []
    pg.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    pg.locator(f'{EDITOR} .tabs [data-ctab="form"]').click()
    self.until(pg, lambda: asked, msg="asked to discard")
    self.assertIn("Discard", asked[0])
    expect(pg.locator(f'{EDITOR} .tabs [data-ctab="toml"]')).to_have_class(ON)
    expect(pg.locator("#cfg-raw")).to_have_value(bad)
    expect(pg.locator("#toasts .toast").last).to_contain_text("Not carried over: TOML")
    pg.once("dialog", lambda d: (asked.append(d.message), d.accept()))
    self.tab(pg, "form")
    self.step(pg, "builds")
    expect(self.field(pg, "builds", "jobs")).to_have_value("1")
    self.assertEqual(len(asked), 2)
    self.drop_failed_requests(pg, r"/api/config-draft/")

  def test_toml_comments_only_are_asked(self):
    pg = self.edit("#/config/machines/carry3/toml")
    text = pg.locator("#cfg-raw").input_value()
    self.raw(pg, "# a note\n" + text)
    asked = []
    pg.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    pg.locator(f'{EDITOR} .tabs [data-ctab="form"]').click()
    self.until(pg, lambda: asked, msg="asked")
    self.assertIn("not values", asked[0])
    expect(pg.locator(f'{EDITOR} .tabs [data-ctab="toml"]')).to_have_class(ON)
    expect(pg.locator("#cfg-raw")).to_have_value("# a note\n" + text)
    pg.once("dialog", lambda d: (asked.append(d.message), d.accept()))
    self.tab(pg, "form")
    expect(pg.locator(f"{EDITOR} .banner.info")).to_have_count(0)  # (the form as saved: nothing carried)
    expect(pg.locator("#cfg-unsaved")).to_be_hidden()

  def test_code_form_to_toml_keeps_the_edit(self):
    f = self.cfg("codes/formcode.toml")
    was = f.read_text()
    pg = self.edit("#/config/codes/formcode")
    asked = self.dialogs(pg, accept=True)
    self.field(pg, "code", "branch").fill("develop")
    self.step(pg, "build")
    self.field(pg, "build", "build_type").fill("Debug")
    self.tab(pg, "toml")
    raw = pg.locator("#cfg-raw")
    expect(raw).to_have_value(re.compile(r'build_type = "Debug"'))
    expect(raw).to_have_value(re.compile(r'branch = "develop"'))
    expect(pg.locator(f"{EDITOR} .banner.info")).to_contain_text("From the form, not saved: the file's comments are not in it.")
    self.assertEqual(asked, [])
    self.assertEqual(f.read_text(), was)  # (not saved)
    # the TOML as saved: asked, the file's text with its comment
    pg.locator(f"{EDITOR} .banner.info [data-hback]").click()
    expect(raw).to_have_value(was)
    self.assertEqual(len(asked), 1)

  def test_form_rename_carried_to_toml(self):
    """An environment renamed in the form, then TOML: Save sends the renames (its builds go along); form → TOML →
    form keeps it a rename."""
    f = self.cfg("machines/renbox.toml")
    with self.sb.patched_env():  # (a build there: it moves along)
      y = self.sb.yard()
      try:
        y.x("INSERT INTO builds (code, machine, variant, state, kind, queued, finished) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("demo", "renbox%e1", "default", "done", "build", time.time() - 5, time.time()))
      finally:
        y.db.close()
    pg = self.edit("#/config/machines/renbox")
    asked = self.dialogs(pg)
    self.step(pg, "envs")
    key = pg.locator('#cfg-envs .sub[data-layer="envs"] [data-key]')
    key.fill("e2")
    self.tab(pg, "toml")
    expect(pg.locator("#cfg-raw")).to_have_value(re.compile(r"\[machines\.renbox\.envs\.e2\]"))
    self.tab(pg, "form")  # (back: still a rename of e1)
    self.step(pg, "envs")
    expect(key).to_have_value("e2")
    expect(key).to_have_attribute("data-orig", "e1")
    self.tab(pg, "toml")
    with pg.expect_request(lambda r: r.method == "POST" and SAVE.search(r.url)) as req:
      r = self.save(pg)
    self.assertEqual(req.value.post_data_json["renames"], {"e1": "e2"})
    self.assertEqual(r["moved"], ["environment e1 → e2: 1 builds, 0 runs"])
    self.assertEqual(list(tomllib.loads(f.read_text())["machines"]["renbox"]["envs"]), ["e2"])
    self.assertEqual(asked, [])

  def test_removed_one_restored_keeps_its_id_from_the_form(self):
    """A removed machine's version restored into the TOML, carried into the form and changed there, then Add: its own
    id again (its builds and history go by it), not the next number."""
    pg = self.edit("#/config/machines/gonebox")
    self.assertTrue(self.delete(pg).ok)
    asked = self.dialogs(pg)
    pg.locator("#cfg-list details.cfgdel summary").click()
    pg.locator('#cfg-list [data-hdel="machines"][data-hkey="gonebox"]').click()
    pg.locator('#vhist-dlg button[data-hrestore="1"]').click()
    expect(pg.locator(f"{EDITOR} .idchip")).to_have_text("id gonebox when added")
    self.tab(pg, "form")
    expect(pg.locator(f"{EDITOR} .banner.info")).to_contain_text("From the TOML, not saved.")
    expect(pg.locator(f"{EDITOR} .idchip")).to_have_text("id gonebox when added")
    self.field(pg, "machine", "description").fill("Back again")
    self.tab(pg, "toml")  # (and there: its table)
    expect(pg.locator("#cfg-raw")).to_have_value(re.compile(r"^\[machines\.gonebox\]"))
    self.tab(pg, "form")
    r = self.save(pg)
    self.assertEqual(r["name"], "gonebox")
    d = tomllib.loads(self.cfg("machines/gonebox.toml").read_text())["machines"]["gonebox"]
    self.assertEqual((d["title"], d["description"]), ("Gone box", "Back again"))
    self.assertEqual([v["origin"] for v in self.history("machines", "gonebox")][:2], ["restore", "deleted"])  # (its history goes on)
    self.assertEqual(asked, [])


if __name__ == "__main__":
  unittest.main()
