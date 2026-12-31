"""A machine's Test, a tab of its editor (Form · TOML · Test · History; a new one: Form · TOML · Test): the settings as
they are here tested (saved or not), on the server in the background (leaving the page or reloading it loses nothing),
each check ✓/✗ with its output and time; the tab's title says how it went; a result of other settings: from before
your changes; the header's Test goes to the tab and starts it; nothing of it below the form. In the list: each machine's
last test beside it, Test all."""

import re
import sqlite3
import time
from contextlib import closing

from tests.e2e.base import PageTest, expect
from tests.e2e.cfghelp import EDITOR, ON, ConfigHelpers

TAB = f'{EDITOR} .tabs [data-ctab="test"]'
OUT = "#cfg-test"
ROW = '#cfg-test .mtest tr[data-env="default"]'
LONG = 60000  # (a test: ssh here, git, the environment)


class MachineTestTabTest(ConfigHelpers, PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    # a machine each (a test's result is kept on the server: one test's would be another's)
    for name in ("tsaved", "tedit", "ttyped", "tslow", "tcancel", "tother", "tbefore"):
      sb.write(f"machines/{name}.toml", f"""\
        [machines.{name}]
        root = "{sb.tmp / (name + '-root')}"
        [machines.{name}.envs.default]
        """)
    sb.write("machines/thand.toml", f"""\
      [machines.thand]
      title = "By hand"
      root = "{sb.tmp / 'thand-root'}"
      [machines.thand.envs.default]
      env = '''
      true
      '''
      """)  # (as one writes it by hand: the form has env = "true")
    sb.write("machines/rooted.toml", """\
      [machines.rooted]
      root = "$HOME/rooted"
      [machines.rooted.envs.default]
      """)

  def env_lines(self, pg, text):
    """The first environment's env lines in the form, as typed."""
    pg.evaluate("""t => { const e = document.querySelector('#cfg-envs .sub[data-layer="envs"] [data-f="env"]');
      e.value = t; e.dispatchEvent(new Event('input', {bubbles: true})); }""", text)

  def run_test(self, pg):
    pg.locator('#cfg-test [data-test="run"]').first.click()

  def leave(self, pg):
    pg.once("dialog", lambda d: d.accept())  # (Discard the changes?)
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("demo")

  def test_tab_runs_the_saved_settings(self):
    """Its tabs; Run test there: ssh, the root, git, each environment ✓ with its output and time, as saved; the tab's
    title ✓; kept: after a reload too; nothing of it below the form."""
    pg = self.edit("#/config/machines/tsaved")
    expect(pg.locator(f"{EDITOR} .tabs [data-ctab]")).to_have_text(["Form", "TOML", "Test", "History"])
    expect(pg.locator(OUT)).to_be_hidden()
    self.tab(pg, "test")
    self.assertTrue(pg.evaluate("location.hash").endswith("/config/machines/tsaved/test"))
    expect(pg.locator(f"{EDITOR} .cedit")).to_be_hidden()
    expect(pg.locator(OUT)).to_contain_text("Tests the settings as saved")
    expect(pg.locator(OUT)).to_contain_text("not tested yet")
    self.run_test(pg)
    expect(pg.locator(ROW)).to_contain_text("✓", timeout=LONG)
    expect(pg.locator('#cfg-test .mtest tr[data-step="head"]')).to_contain_text("✓")
    expect(pg.locator(TAB)).to_have_text("Test ✓")
    expect(pg.locator(OUT)).to_contain_text("Tested as saved")
    expect(pg.locator(OUT)).to_contain_text(re.compile(r"tested .*, took \d+s"))
    out = pg.locator('#cfg-test details[data-k="out"] pre')
    expect(out).to_contain_text(f"root: {self.sb.tmp / 'tsaved-root'}")
    expect(out).to_contain_text("git version")
    self.assertLess(pg.locator(f"{EDITOR} .ehead").bounding_box()["height"], 200)
    kept = self.sb.get("/api/machine/tsaved/test")["kept"]
    self.assertTrue(kept["ok"] and kept["current"], kept)
    pg.reload()
    expect(pg.locator(TAB)).to_have_text("Test ✓")
    expect(pg.locator(TAB)).to_have_class(ON)
    expect(pg.locator(ROW)).to_contain_text("✓")
    self.tab(pg, "form")
    expect(pg.locator(OUT)).to_be_hidden()
    expect(pg.locator(f"{EDITOR} [data-cpanel=machine]")).to_be_visible()
    expect(pg.locator(TAB)).to_have_text("Test ✓")

  def test_written_by_hand_not_from_before(self):
    """A machine whose file is not as the form writes it (one line in a text of several): its kept test is of these
    settings (no "from older settings"), and one of the form with only its title changed is kept as its status."""
    pg = self.edit("#/config/machines/thand/test")
    self.run_test(pg)
    expect(pg.locator(ROW)).to_contain_text("✓", timeout=LONG)
    pg.reload()
    expect(pg.locator(TAB)).to_have_text("Test ✓")
    expect(pg.locator(OUT)).to_contain_text("tested")
    pg.wait_for_timeout(1000)  # (the draft check in)
    expect(pg.locator("#cfg-test .tbefore")).to_have_count(0)
    self.tab(pg, "form")
    self.field(pg, "machine", "title").fill("By hand, renamed")
    pg.locator(f'{EDITOR} .ehead [data-cfg="test"]').click()
    expect(pg.locator(OUT)).to_contain_text("as they are here (not saved)")
    st = self.sb.wait_for(lambda: (s := self.sb.get("/api/machine/thand/test"))["edited"] and s["edited"]["state"] == "done" and s, 60)
    expect(pg.locator(ROW)).to_contain_text("✓", timeout=LONG)
    expect(pg.locator("#cfg-test .tbefore")).to_have_count(0)
    self.assertTrue(st["edited"]["as_edited"])
    self.assertEqual(st["edited"]["fingerprint"], st["fingerprint"])
    self.assertGreaterEqual(st["kept"]["at"], st["edited"]["started"])  # (the edited one's, kept as its status)

  def test_header_test_from_toml_with_edits(self):
    """The header's Test on the TOML tab with edits: to the Test tab, started, as edited (an environment that does
    not load ✗, why); the file as it was, the machine's kept status not this one; back on TOML: what was typed."""
    f = self.cfg("machines/tedit.toml")
    before = f.read_text()
    pg = self.edit("#/config/machines/tedit")
    self.tab(pg, "toml")
    typed = before.rstrip() + "\nenv = 'return 3'\n"
    self.raw(pg, typed)
    test = pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]')
    expect(test).to_have_attribute("title", re.compile(r"as edited \(not saved\)"))
    test.click()
    expect(pg.locator(TAB)).to_have_class(ON)
    self.assertTrue(pg.evaluate("location.hash").endswith("/tedit/test"))
    expect(pg.locator(OUT)).to_contain_text("Tests the settings as they are here (not saved)")
    expect(pg.locator(ROW)).to_contain_text("✗", timeout=LONG)
    expect(pg.locator(ROW)).to_contain_text("loading failed")
    expect(pg.locator(f'{ROW} details[open] pre')).to_be_visible()  # (where it failed: its output open)
    expect(pg.locator(OUT)).to_contain_text("as edited, not saved")
    expect(pg.locator(TAB)).to_have_text("Test ✗")
    self.assertEqual(f.read_text(), before)
    self.assertIsNone(self.sb.get("/api/machine/tedit/test")["kept"])
    self.tab(pg, "toml")
    expect(pg.locator("#cfg-raw")).to_have_value(typed)
    expect(pg.locator("#cfg-unsaved")).to_be_visible()
    self.leave(pg)

  def test_typed_stays_and_saved_from_the_tab(self):
    """What is typed in the form stays over Test and back; Save on the Test tab saves it; then the test of before is
    from before the changes, and Test again tests them."""
    pg = self.edit("#/config/machines/ttyped")
    self.tab(pg, "test")
    self.run_test(pg)
    expect(pg.locator(ROW)).to_contain_text("✓", timeout=LONG)
    self.tab(pg, "form")
    self.step(pg, "builds")
    self.field(pg, "builds", "jobs").fill("3")
    self.tab(pg, "test")
    expect(pg.locator(OUT)).to_contain_text("Tests the settings as they are here (not saved)")
    expect(pg.locator("#cfg-test .tbefore")).to_contain_text("From before your changes")
    expect(pg.locator(TAB)).to_have_text("Test ✓")  # (the machine's status: its saved settings')
    self.tab(pg, "form")
    expect(self.field(pg, "builds", "jobs")).to_have_value("3")
    self.tab(pg, "test")
    self.save(pg)
    self.assertIn("jobs = 3", self.cfg("machines/ttyped.toml").read_text())
    expect(pg.locator(TAB)).to_have_class(ON)
    expect(pg.locator(OUT)).to_contain_text("Tests the settings as saved")
    expect(pg.locator("#cfg-test .tbefore")).to_contain_text("From older settings")
    expect(pg.locator(TAB)).to_have_text("Test")
    pg.locator('#cfg-test .tbefore [data-test="run"]').click()
    expect(pg.locator(TAB)).to_have_text("Test ✓", timeout=LONG)
    expect(pg.locator("#cfg-test .tbefore")).to_have_count(0)
    self.tab(pg, "form")
    expect(self.field(pg, "builds", "jobs")).to_have_value("3")

  def test_goes_on_in_the_background(self):
    """A test that takes a while: each step as it comes, the tab's title Test …, Test off meanwhile; another editor
    and back, a reload: still followed, then its end."""
    pg = self.edit("#/config/machines/tslow")
    self.env_lines(pg, "sleep 4")
    test = pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]')
    test.click()
    expect(pg.locator(TAB)).to_have_text("Test …")
    expect(test).to_be_disabled()
    expect(pg.locator('#cfg-test [data-test="cancel"]')).to_be_visible()
    expect(pg.locator(f"{ROW} .pulse")).to_be_visible(timeout=LONG)  # (the environment's step under way)
    self.leave(pg)
    pg.locator('#cfg-list a.item[href="#/config/machines/tslow"]').click()
    expect(pg.locator(TAB)).to_have_text("Test …")
    pg.reload()
    expect(pg.locator(TAB)).to_have_text("Test …")
    expect(pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]')).to_be_disabled()
    expect(pg.locator(TAB)).to_have_text("Test", timeout=LONG)  # (ended: of edits not saved, not the machine's status)
    self.tab(pg, "test")
    expect(pg.locator(ROW)).to_contain_text("✓")
    expect(pg.locator("#cfg-test .tbefore")).to_contain_text("Of the settings as they were edited then")  # (the edits gone with the reload)
    self.assertIsNone(self.sb.get("/api/machine/tslow/test")["kept"])

  def test_cancel(self):
    """Cancel while it tests: said, nothing kept, Test on again."""
    pg = self.edit("#/config/machines/tcancel/test")
    self.tab(pg, "form")
    self.env_lines(pg, "sleep 60")
    self.tab(pg, "test")
    self.run_test(pg)
    cancel = pg.locator('#cfg-test [data-test="cancel"]')
    expect(pg.locator(f"{ROW} .pulse")).to_be_visible(timeout=LONG)
    cancel.click()
    expect(pg.locator(OUT)).to_contain_text("cancelled", timeout=LONG)
    expect(cancel).to_have_count(0)
    expect(pg.locator('#cfg-test [data-test="run"]').first).to_be_enabled()
    self.assertIsNone(self.sb.get("/api/machine/tcancel/test")["kept"])
    self.leave(pg)

  def test_another_machines_editor(self):
    """A test under way is its machine's: another machine's Test tab says nothing of it, its Test on."""
    pg = self.edit("#/config/machines/tother")
    self.env_lines(pg, "sleep 3")
    pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]').click()
    expect(pg.locator(TAB)).to_have_text("Test …")
    pg.once("dialog", lambda d: d.accept())
    pg.locator('#cfg-list a.item[href="#/config/machines/tbefore"]').click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("tbefore")
    expect(pg.locator(TAB)).to_have_text("Test")
    expect(pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]')).to_be_enabled()
    self.tab(pg, "test")
    expect(pg.locator(OUT)).to_contain_text("not tested yet")
    expect(pg.locator(ROW)).to_have_count(0)

  def test_new_machine(self):
    """A new machine: Form · TOML · Test; Test once it has a title, of the form as it is; nothing written (not its id
    taken either)."""
    nid = self.sb.get("/api/config")["next_id"]["machines"]
    pg = self.edit("#/config/machines/_new")
    expect(pg.locator(f"{EDITOR} .tabs [data-ctab]")).to_have_text(["Form", "TOML", "Test"])
    test = pg.locator(f'{EDITOR} .ehead button[data-cfg="test"]')
    expect(test).to_be_hidden()
    self.tab(pg, "test")
    expect(pg.locator('#cfg-test [data-test="run"]')).to_be_disabled()
    self.tab(pg, "form")
    self.field(pg, "machine", "title").fill("probe")
    self.field(pg, "machine", "root").fill(str(self.sb.tmp / "probe-root"))
    expect(test).to_be_visible()
    test.click()
    expect(pg.locator(ROW)).to_contain_text("✓", timeout=LONG)
    expect(pg.locator(OUT)).to_contain_text("as edited, not saved")
    expect(pg.locator(TAB)).to_have_text("Test ✓")
    expect(pg.locator("#cfg-rootis code")).to_have_text(str(self.sb.tmp / "probe-root"))
    self.assertFalse(self.cfg(f"machines/{nid}.toml").exists())
    self.assertEqual(self.sb.get("/api/config")["next_id"]["machines"], nid)
    self.tab(pg, "form")
    expect(self.field(pg, "machine", "title")).to_have_value("probe")
    self.leave(pg)

  def test_root_as_resolved(self):
    """Under the root: what it is there, once asked (Test); of a root or host changed, not saved: not that of the saved
    one, its own once tested; the saved one's again on discarding, and on opening the page anew."""
    home = str(self.sb.home)
    pg = self.edit("#/config/machines/rooted")
    ris, root, host = pg.locator("#cfg-rootis"), self.field(pg, "machine", "root"), self.field(pg, "machine", "host")
    test = pg.locator(f'{EDITOR} button[data-cfg="test"]')
    expect(ris).to_have_text("not resolved yet: Test resolves it")
    test.click()
    expect(ris.locator("code")).to_have_text(f"{home}/rooted", timeout=LONG)
    expect(ris).to_contain_text("there, as of the last Test or connection")
    self.tab(pg, "form")
    host.fill("elsewhere")
    expect(ris).to_have_text("resolved there on Save and Test")
    host.fill("")
    expect(ris.locator("code")).to_have_text(f"{home}/rooted")
    root.fill("$HOME/other")
    expect(ris).to_have_text("resolved there on Save and Test")
    test.click()
    expect(ris.locator("code")).to_have_text(f"{home}/other", timeout=LONG)
    expect(pg.locator(ROW)).to_contain_text("✓")
    self.tab(pg, "form")
    root.fill("$HOME/rooted")
    expect(ris.locator("code")).to_have_text(f"{home}/rooted")
    pg.reload()
    expect(ris.locator("code")).to_have_text(f"{home}/rooted")


if __name__ == "__main__":
  import unittest
  unittest.main()


class MachineTestListTest(ConfigHelpers, PageTest):
  """Each machine's last test beside it in the list (✓ 2 h, ✗, – never, ✓? of older settings, … while tested), a link to
  its Test tab; Test all: the saved settings of every machine, on the server; one not connected not tested, said so with
  Connect."""
  study = False

  @classmethod
  def prepare(cls, sb):
    for name in ("la", "lb"):
      sb.write(f"machines/{name}.toml", f"""\
        [machines.{name}]
        root = "{sb.tmp / (name + '-root')}"
        [machines.{name}.envs.default]
        """)
    sb.write("machines/lbad.toml", f"""\
      [machines.lbad]
      root = "{sb.tmp / 'lbad-root'}"
      [machines.lbad.envs.default]
      env = "return 3"
      """)
    sb.write("machines/lfar.toml", """\
      [machines.lfar]
      host = "far.invalid"
      root = "/x"
      [machines.lfar.envs.default]
      """)

  def mark(self, pg, name):
    return pg.locator(f'#cfg-list a.tmark[data-m="{name}"]')

  def test_marks_test_all_and_a_click(self):
    with closing(sqlite3.connect(self.sb.state / "shipyard.sqlite")) as db, db:
      db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('disconnected:lfar', '1')")
      db.execute("INSERT OR REPLACE INTO machine_tests (machine, at, ok, fingerprint, result) VALUES ('lb', ?, 1, 'older', ?)",
                 (time.time() - 7200, '{"envs": [], "requires": []}'))
    pg = self.edit("#/config/machines/la")
    expect(self.mark(pg, "la")).to_have_text("–")
    expect(self.mark(pg, "la")).to_have_attribute("title", re.compile("never tested"))
    expect(self.mark(pg, "lb")).to_have_text("✓? 2 h")
    expect(self.mark(pg, "lb")).to_have_attribute("title", re.compile("of older settings: they were changed since"))
    expect(self.mark(pg, "lb")).to_have_attribute("href", "#/config/machines/lb/test")
    far = pg.locator('#cfg-list .irow:has(a.tmark[data-m="lfar"]) .tconn')
    expect(far).to_have_text("disconnected: Connect")
    pg.locator("#cfg-list [data-tall]").click()
    expect(pg.locator(".toast")).to_contain_text("Not tested, not connected: lfar")
    expect(pg.locator("#cfg-list [data-tall]")).to_have_text("Test all", timeout=LONG)
    for name in ("la", "lb", "local"):
      expect(self.mark(pg, name)).to_have_text(re.compile(r"^✓ \d+ s$"))
    expect(self.mark(pg, "lbad")).to_have_text(re.compile(r"^✗ \d+ s$"))
    expect(self.mark(pg, "lbad")).to_have_attribute("title", re.compile("environment default: env: loading failed"))
    expect(self.mark(pg, "lfar")).to_have_text("–")
    expect(self.mark(pg, "lfar")).to_have_attribute("title", re.compile("not tested by Test all: not connected"))
    expect(pg.locator(TAB)).to_have_text("Test ✓")  # (the one shown: its tab follows)
    self.mark(pg, "lbad").click()
    expect(pg.locator(f"{EDITOR} h3")).to_contain_text("lbad")
    expect(pg.locator(TAB)).to_have_class(ON)
    expect(pg.locator(TAB)).to_have_text("Test ✗")
    expect(pg.locator('#cfg-test .mtest tr[data-env="default"]')).to_contain_text("loading failed")
    self.assertNoPageErrors(pg)

  def test_mark_of_the_one_shown_keeps_what_is_typed(self):
    """Its own mark: its Test tab, what is typed still there (nothing asked)."""
    pg = self.edit("#/config/machines/la")
    expect(self.mark(pg, "la")).to_be_visible()
    title = self.field(pg, "machine", "title")
    title.fill("Typed")
    pg.on("dialog", lambda d: self.fail(f"asked: {d.message}"))
    self.mark(pg, "la").click()
    expect(pg.locator(TAB)).to_have_class(ON)
    self.tab(pg, "form")
    expect(self.field(pg, "machine", "title")).to_have_value("Typed")
