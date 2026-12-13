"""An environment renamed in a machine's form (#/config/machines/ID): its name field says which codes and studies Save
rewrites too, the Summary lists every file, and Save rewrites them in the same write (their comments stay), each a
version of its own."""

import tomllib
import unittest

from tests.e2e.base import PageTest, expect
from tests.e2e.cfghelp import EDITOR, ConfigHelpers


class EnvRenameTest(ConfigHelpers, PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.write("machines/named.toml", f"""\
      [machines.named]
      title = "Named box"
      root = "{sb.tmp / 'named-root'}"
      [machines.named.envs.default]
      """)
    sb.write("codes/namedcode.toml", f"""\
      # the code of named
      [codes.namedcode]
      title = "Named code"
      path = "{sb.code}"
      machines = ["named%default"]  # only there
      build_system = "cmake"
      """)
    sb.add_study("namedstudy", """\
      name = "namedstudy"
      title = "Named study"
      code = "namedcode"
      targets = ["named%default"]  # there
      script = "job.sh"

      [axes]
      n = [1]
      """)

  def test_rename_environment_rewrites_codes_and_studies(self):
    code, study = self.cfg("codes/namedcode.toml"), self.sb.studies / "namedstudy" / "study.toml"
    pg = self.edit("#/config/machines/named")
    self.step(pg, "envs")
    block = pg.locator('#cfg-envs .sub[data-layer="envs"]')
    help_ = block.locator(".envren")
    expect(help_).to_be_hidden()
    block.locator("[data-key]").fill("gnu")
    expect(help_).to_have_text("renaming also rewrites codes Named code; studies Named study (Summary: what changes)")
    block.locator("[data-key]").fill("default")  # (back: nothing to say)
    expect(help_).to_be_hidden()
    block.locator("[data-key]").fill("gnu")
    self.step(pg, "summary")
    box = pg.locator("#cfg-summary")
    expect(box.locator(".subhead", has_text="Save also changes")).to_have_count(1)
    expect(box.locator(".meta", has_text=str(code))).to_have_text(f"{code}: machines")
    expect(box.locator(".meta", has_text=str(study))).to_have_text(f"{study}: targets")
    r = self.save(pg)
    self.assertEqual(r["also"], [
      {"file": str(code), "kind": "codes", "name": "namedcode", "title": "Named code", "why": "machines"},
      {"file": str(study), "kind": "studies", "name": "namedstudy", "title": "Named study", "why": "targets"}])
    expect(pg.locator("#toasts .toast").last).to_contain_text("Also rewritten: codes Named code; studies Named study.")
    text = code.read_text()
    self.assertEqual(tomllib.loads(text)["codes"]["namedcode"]["machines"], ["named%gnu"])
    self.assertIn("# the code of named", text)
    self.assertIn('machines = ["named%gnu"]  # only there', text)
    self.assertIn('targets = ["named%gnu"]  # there', study.read_text())
    self.assertEqual(list(tomllib.loads(self.cfg("machines/named.toml").read_text())["machines"]["named"]["envs"]), ["gnu"])
    s = next(x for x in self.sb.get("/api/studies")["studies"] if x["name"] == "namedstudy")
    self.assertEqual((s["error"], s["targets"]), (None, ["named%gnu"]))
    for kind, name in (("codes", "namedcode"), ("studies", "namedstudy")):
      v = self.history(kind, name)[0]
      self.assertEqual((v["origin"], v["note"]), ("rename", "environment default of Named box renamed to gnu"))
    # the form as saved: the help is gone with the old name
    self.step(pg, "envs")
    expect(block.locator("[data-key]")).to_have_attribute("data-orig", "gnu")
    expect(help_).to_be_hidden()
    self.assertNoPageErrors(pg)


if __name__ == "__main__":
  unittest.main()
