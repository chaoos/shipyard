"""An environment renamed in a machine's form (#/config/machines/ID): its name field says which codes and studies Save
rewrites too, the Summary lists every file, and Save rewrites them in the same write (their comments stay), each a
version of its own. A machine renamed by hand: the list says so, with the command that takes its builds along."""

import time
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

      [axes]
      n = [1]

      [[step]]
      name = "a"
      time = "00:05:00"
      script = "{launcher} {prefix}/bin/demo --n {n}"
      """)  # (a study of data points: one of runs is converted at the start, its comments then in study.toml.before-points)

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
    expect(box.locator(".subhead", has_text="What Save changes")).to_have_count(1)
    files = box.locator(".vhfile")
    expect(files.nth(0).locator("code").first).to_have_text(str(self.cfg("machines/named.toml")))  # (its own first)
    for i, f, why, line in ((1, code, "machines", '+machines = ["named%gnu"]  # only there'), (2, study, "targets", '+targets = ["named%gnu"]  # there')):
      expect(files.nth(i).locator("code").first).to_have_text(str(f))
      expect(files.nth(i).locator(".meta").first).to_have_text(f"changed: {why}")
      expect(files.nth(i).locator(".sdiff .da > span:last-child")).to_have_text([line])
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


class HandRenameTest(ConfigHelpers, PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    root = sb.tmp / "hand-root"
    sb.write("machines/handbox.toml", f'[machines.handbox]\ntitle = "Hand box"\nroot = "{root}"\n[machines.handbox.envs.default]\n')

  def test_renamed_by_hand_banner(self):
    """machines/handbox.toml renamed by hand (file and key) while it has a build: the list's banner names the
    command; ✕ hides it for good."""
    self.sb.get("/api/config")  # (as found)
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        y.x("INSERT INTO builds (code, machine, variant, state, kind, queued, finished) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("demo", "handbox%default", "default", "done", "build", time.time() - 5, time.time()))
      finally:
        y.db.close()
    text = self.cfg("machines/handbox.toml").read_text().replace("machines.handbox", "machines.handbox2")
    self.cfg("machines/handbox.toml").unlink()
    self.sb.write("machines/handbox2.toml", text)
    pg = self.open("#/config", wait="#cfg-list .item")
    banner = pg.locator("#cfg-banner [data-renamed]")
    expect(banner).to_have_text("machine Hand box (id handbox) was removed and machine Hand box (id handbox2) added outside "
                                "shipyard, with the same settings: renamed by hand? Its builds and history are still under "
                                "handbox: shipyard renamed @handbox @handbox2 takes them along.")
    expect(banner.locator("code")).to_have_text("shipyard renamed @handbox @handbox2")
    banner.locator("[data-renamed-hide]").click()
    expect(banner).to_have_count(0)
    pg.reload()
    pg.wait_for_selector("#cfg-list .item")
    expect(pg.locator("#cfg-banner [data-renamed]")).to_have_count(0)
    self.assertNoPageErrors(pg)


if __name__ == "__main__":
  unittest.main()
