"""The first run: Builds with no machine or no code says what to add first (#mfirst: a machine, then a code), in place
of a filter, chips and a table of nothing; Recent hidden while there are no builds; Check remotes off. Runs says the
same in place of 'Choose a study' and of + New's form."""

import unittest

from tests.e2e.base import PageTest, expect
from tests.e2e.test_speed_page import held_back


class EmptyConfigTest(PageTest):
  """No machine and no code."""
  study = False

  @classmethod
  def prepare(cls, sb):
    (sb.cfg_dir / "machines/local.toml").unlink()
    (sb.cfg_dir / "codes/demo.toml").unlink()

  def test_builds_says_what_first(self):
    pg = self.open("")
    first = pg.locator("#mfirst")
    expect(first).to_be_visible()
    expect(first).to_contain_text("Nothing to build yet")
    for sel in (".mbar >> nth=0", "#mfilt", ".mwrap", "#recent-h", "#recent-wrap"):
      expect(pg.locator(sel)).to_be_hidden()
    expect(first.locator("a[href='#/config/machines/_new']")).to_be_visible()
    expect(first.locator("a[href='#/config/codes/_new']")).to_have_count(0)  # (after the machine)
    expect(first.locator("li.done")).to_have_count(0)
    expect(pg.locator("#check-remotes")).to_be_disabled()
    expect(pg.locator("#build-stale")).to_be_disabled()
    expect(pg.locator("#matrix")).not_to_contain_text("configured yet")  # (the old row: gone)

  def test_runs_says_what_first(self):
    """Runs: no study and nothing to make one of: the steps (a machine, a code) in place of 'Choose a study'; + New the
    same, no form (no preview asked for); a link of it leaves at once (nothing to discard)."""
    pg = self.open("#/runs", wait="#v-run:not([hidden])")
    view = pg.locator("#run-view")
    expect(pg.locator("#run-items")).to_have_text("No studies yet.")
    expect(view.locator("a[href='#/config/machines/_new']")).to_be_visible()
    expect(view.locator("a[href='#/config/codes/_new']")).to_be_visible()
    expect(view.locator("li.done")).to_have_count(0)
    expect(view).not_to_contain_text("Choose a study")
    sent, dialogs = [], []
    pg.on("request", lambda r: "/api/studies/preview" in r.url and sent.append(r.url))
    pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    pg.locator("#run-list [data-rnew]").click()
    expect(view.locator("h3")).to_contain_text("New study")
    expect(view.locator("a[href='#/config/machines/_new']")).to_be_visible()
    expect(view.locator("a[href='#/config/codes/_new']")).to_be_visible()
    expect(pg.locator("#study-form")).to_have_count(0)
    expect(pg.locator("#rglob")).to_have_count(0)
    pg.wait_for_timeout(300)
    self.assertEqual(sent, [])
    view.locator("a[href='#/config/codes/_new']").click()
    pg.wait_for_function("() => location.hash === '#/config/codes/_new'")
    expect(pg.locator("#v-config")).to_be_visible()
    self.assertEqual(dialogs, [])

  def test_new_code_needs_a_machine(self):
    """A new code with no machine: why not and the way to one, no form, nothing to add, nothing to leave."""
    pg = self.open("#/config/codes/_new", wait="#cfg-editor .editor")
    ed = pg.locator("#cfg-editor .editor")
    expect(ed.locator(".banner.info")).to_contain_text("there is none yet")
    expect(ed.locator("a[href='#/config/machines/_new']")).to_be_visible()
    expect(ed.locator("input[data-f=title]")).to_have_count(0)
    expect(ed.locator("[data-cfg=save]")).to_have_count(0)
    expect(ed.locator("[data-cmd-open]")).to_have_count(0)
    dialogs = []
    pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    ed.locator("a[href='#/config/machines/_new']").click()
    expect(pg.locator("#cfg-editor h3")).to_contain_text("New machine")
    self.assertEqual(dialogs, [])

  def test_not_while_loading(self):
    """What to add first: once the answers say so, not while they are loading."""
    for hash_, glob, first, sign in (("", "**/api/matrix?*", "#mfirst", "#matrix .pulse"), ("#/config", "**/api/config", "#cfg-editor h3", "#cfg-list .pulse")):
      with self.subTest(hash_):
        hs = []
        pg = self.open(hash_, setup=lambda p: hs.append(held_back(p, glob)))
        held, go = hs[0]
        expect(pg.locator(sign)).to_be_visible()
        self.sb.wait_for(lambda: pg.wait_for_timeout(50) or held, 5, every=0)
        pg.wait_for_timeout(300)
        expect(pg.locator(first)).to_be_hidden()
        expect(pg.locator("#v-builds.unconfigured, #cfg-banner .banner")).to_have_count(0)
        go()
        expect(pg.locator(first)).to_be_visible()

  def test_runs_and_config_open(self):
    """The other views with nothing configured: no errors of the page (tearDown)."""
    pg = self.open("#/runs", wait="#v-run:not([hidden])")
    expect(pg.locator("#run-items .pulse")).to_have_count(0)
    pg = self.open("#/config", wait="#v-config:not([hidden])")
    expect(pg.locator("#cfg-list .pulse")).to_have_count(0)


class NewStudyStepsTest(PageTest):
  """#/runs/+new with nothing configured, left open while the configuration is written."""
  study = False

  def test_new_study_once_configured(self):
    """Not reading yet: its error with Retry, not a form without codes; once it reads: the form, with the only code."""
    files = {f: self.sb.cfg_dir / f for f in ("machines/local.toml", "codes/demo.toml")}
    text = {f: p.read_text() for f, p in files.items()}
    for p in files.values():
      p.unlink()
    pg = self.open("#/runs/+new", wait="#v-run:not([hidden])")
    view = pg.locator("#run-view")
    expect(view.locator("a[href='#/config/codes/_new']")).to_be_visible()
    files["codes/demo.toml"].write_text("x = 1\n")
    expect(view.locator(".banner.err")).to_contain_text("unknown section 'x'", timeout=20000)
    expect(view.locator("[data-retry]")).to_be_visible()
    expect(pg.locator("#study-form")).to_have_count(0)
    for f, p in files.items():
      p.write_text(text[f])
    expect(pg.locator('#study-form [data-sl="codes"][value="demo"]')).to_be_checked(timeout=20000)
    pg.errors = [e for e in pg.errors if "400 (Bad Request)" not in str(e)]  # (the list refused: asked for)


class StepsTest(PageTest):
  """The steps as the configuration grows: a machine (step 1 done), a code without a machine, both (the matrix); then
  builds and the code removed: Recent stays, the way to their history."""
  study = False

  @classmethod
  def prepare(cls, sb):
    cls.files = {}
    for f in ("machines/local.toml", "codes/demo.toml"):
      cls.files[f] = (sb.cfg_dir / f).read_text()
      (sb.cfg_dir / f).unlink()

  def test_steps(self):
    sb = self.sb
    pg = self.open("")
    first = pg.locator("#mfirst")
    expect(first.locator("a[href='#/config/machines/_new']")).to_be_visible()
    # a machine, no code
    (sb.cfg_dir / "machines/local.toml").write_text(self.files["machines/local.toml"])
    pg.reload()
    expect(first.locator("li.done")).to_have_count(1)
    expect(first.locator("li.done")).to_contain_text("✓ a machine")
    expect(first.locator("a[href='#/config/machines/local']")).to_be_visible()
    expect(first.locator("a[href='#/config/codes/_new']")).to_be_visible()
    expect(pg.locator("#recent-wrap")).to_be_hidden()  # (no builds)
    expect(pg.locator(".mwrap")).to_be_hidden()
    # a code (on every machine: there is none), no machine
    (sb.cfg_dir / "machines/local.toml").unlink()
    sb.write("codes/demo.toml", self.files["codes/demo.toml"].replace('machines = ["local"]', "machines = []"))
    pg.reload()
    expect(first.locator("a[href='#/config/codes/demo']")).to_be_visible()
    expect(first.locator("a[href='#/config/machines/_new']")).to_be_visible()
    expect(first.locator("li.done")).to_have_count(1)
    # both: the matrix
    for f, text in self.files.items():
      (sb.cfg_dir / f).write_text(text)
    pg.reload()
    expect(pg.locator("td.cell")).to_have_count(1)
    expect(first).to_be_hidden()
    expect(pg.locator(".mwrap")).to_be_visible()
    expect(pg.locator("#mfilt")).to_be_visible()
    # a build, then the code removed: the steps again, with Recent (its build's history)
    self.build()
    (sb.cfg_dir / "codes/demo.toml").unlink()
    pg.reload()
    expect(first).to_be_visible()
    expect(first.locator("a[href='#/config/codes/_new']")).to_be_visible()
    expect(pg.locator("#recent-wrap")).to_be_visible()
    expect(pg.locator("#recent tr[data-id]")).to_have_count(1)
    expect(pg.locator(".mwrap")).to_be_hidden()


class ConfigErrorTest(PageTest):
  """A configuration that does not load: its error, not the steps."""
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.write("codes/demo.toml", "[codes.demo\n")

  def test_error_not_steps(self):
    pg = self.open("")
    expect(pg.locator("#banner .banner.err")).to_be_visible()
    expect(pg.locator("#mfirst")).to_be_hidden()


if __name__ == "__main__":
  unittest.main()
