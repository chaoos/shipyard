"""Copy… on the page (runs/copy.js): in the study's header and its Settings; the dialog says what is copied (its version,
files, pinned commits, a plot's saved selection) and what not; copied: the copy's Settings, its History one version that links
the original's; an id taken: said under the field, the dialog stays; changes not saved: asked first (Cancel, Copy saved, Save
first), nothing typed lost."""

import json

from tests.e2e.base import PageTest, expect

STUDY = """\
name = "{0}"
title = "{1}"
code = "demo"
targets = ["local%default"]
script = "job.sh"
{2}
[axes]
n = [1, 2]
{3}"""
PLOT = '\n[[plot]]\nname = "time"\nx = "n"\ny = ["elapsed_s"]\ndata = "mine"\n'
SHA = "3232b438f2cf" + "0" * 28


class StudyCopyPageTest(PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.add_study("orig", STUDY.format("orig", "Wilson Dirac", 'commit = "pin"', PLOT))
    sb.add_study("fol", STUDY.format("fol", "Follows", "", ""))
    sb.add_study("ed", STUDY.format("ed", "Edited", "", ""))
    y = sb.yard()
    try:
      y.x("INSERT INTO studies (name, path, pins, created) VALUES ('orig', ?, ?, 1)", (str(sb.studies / "orig/study.toml"), json.dumps({"demo:default": SHA})))
    finally:
      y.db.close()

  def ids(self):  # (the studies' directories; not the scratch ones of a check, which come and go)
    return {p.name for p in self.sb.studies.iterdir() if not p.name.startswith(".")}

  def dialog(self, pg, where="#run-view .row [data-scopy]"):
    pg.locator(where).first.click()
    dl = pg.locator("#copy-dlg")
    expect(dl.locator("[data-ctitle]")).to_be_enabled()
    return dl

  def test_unsaved_changes(self):
    """Cancel: nothing; Copy saved: the copy of the saved one, what is typed stays (the page too: a toast opens it); Save
    first: saved, then copied and opened."""
    pg = self.open("#/runs/ed/settings", wait="#study-form")
    pg.on("dialog", lambda d: d.dismiss())  # (no discarding: Open would ask)
    title = pg.locator('#study-form [data-s="title"]')
    title.fill("Typed")
    expect(pg.locator("#study-form [data-sfdirty]")).to_have_text("• not saved")
    dl = self.dialog(pg, "#study-form [data-scopy]")
    expect(dl.locator("[data-cdirty]")).to_contain_text("This study has changes not saved (Settings)")
    expect(dl.locator("[data-cgo]")).to_have_text(["Copy saved v2", "Save first"])  # (v2: converted at the start)
    dl.locator('button[value="no"]').click()
    expect(dl).to_have_count(0)
    expect(title).to_have_value("Typed")
    before = self.ids()
    dl = self.dialog(pg, "#study-form [data-scopy]")
    expect(dl.locator("[data-ctitle]")).to_have_value("Edited (copy)")
    dl.locator('[data-cgo="saved"]').click()
    expect(dl).to_have_count(0)
    toast = pg.locator(".toast", has_text="Copied to ")
    expect(toast).to_be_visible()
    (new,) = self.ids() - before
    self.assertIn('title = "Edited (copy)"', (self.sb.studies / new / "study.toml").read_text())
    self.assertIn('title = "Edited"', (self.sb.studies / "ed/study.toml").read_text())  # (not saved)
    self.assertTrue(pg.evaluate("location.hash").startswith("#/runs/ed"))
    expect(title).to_have_value("Typed")
    toast.locator(".tact").click()  # (Open: leaving asked, refused: it stays)
    expect(title).to_have_value("Typed")
    before.add(new)
    dl = self.dialog(pg, "#study-form [data-scopy]")
    dl.locator('[data-cgo="save"]').click()
    expect(dl).to_have_count(0)
    pg.wait_for_function("() => !location.hash.startsWith('#/runs/ed')")
    (new2,) = self.ids() - before
    self.assertIn(f"#/runs/{new2}", pg.evaluate("location.hash"))
    self.assertIn('title = "Typed"', (self.sb.studies / "ed/study.toml").read_text())  # (saved first)
    self.assertIn("Typed (copy)", (self.sb.studies / new2 / "study.toml").read_text())
