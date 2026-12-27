"""Builds on a phone (js/builds/phone.js): the whole matrix on one screen, a square per environment, always in the same place; the
sheet of a cell and of a name; one machine alone; the filter and the rest behind two buttons; a cell's detail on a screen of its
own, and back to where one was; Recent's last few. The matrix is one like a user's (MACHINES, CODES), the server's answer in its place."""

import json
import re

from tests.e2e import test_phone as phone
from tests.e2e.base import expect, patched

# (a machine's environments; 'one' has a single one)
MACHINES = {"alps": ["gpu/mi300/prgenv-gnu/25.07:v12", "gpu/mi200/prgenv-gnu/25.07:v12", "cpu/mi300/prgenv-gnu/25.07:v12", "cpu/mi200/prgenv-gnu/25.07:v12"],
            "one": ["default"], "jura": ["a100/st26_gcc-14_ompi", "a100/st26_gcc-14_psmpi", "epyc/st26_gcc-14_ompi"], "qbig": ["gpu", "cpu"]}
CODES = {"grid": ["default", "bench"], "a_long_connector": ["default"], "kronos": ["default", "great-merge-1", "main"]}
NAMES = "#matrix thead [data-mone]"


def cell(code, variant, target, state="never built", build=0, **more):
  done = {"id": build, "state": "done", "kind": "build", "finished": 1700000000 + build, "sha": "a" * 40, "branch": "main", "queued": 1700000000}
  return {"code": code, "machine": target, "variant": variant, "state": state, "ok": done if build else None, "last": None, "tests": None, "partial": None, "active": [], "reasons": [],
          "error": None, "local": {"sha": "b" * 40, "base": "b" * 40, "branch": "main", "dirty": False, "checked_out": True, "current": False, "subject": "the last commit"}, "remote_behind": None, "missing": [],
          "requires_env": [], "layers": ["code"], "build_type": None, "stages": {"update": None, "configure": None}, "plan": "build", "instances": 0, **more}


def fake(change=None, machines=MACHINES, codes=CODES, about=""):
  """The answer /api/matrix with these machines (about: their description) and codes (change(its cells by 'CODE:VARIANT@M%E', the rows)), its builds as
  they are."""
  def matrix(d):
    ms = [{"name": f"{m}%{e}", "machine": m, "env": e, "host": f"{m}.invalid", "facts": {}, "description": about, "env_description": ""} for m, es in machines.items() for e in es]
    rows = [{"code": c, "variant": v, "path": f"/src/{c}", "description": "", "variant_description": "", "remote": {"kind": "branch", "remote": "origin", "ref": "main", "branch": "main", "local": "main", "checked": 1700000000, "remote_sha": "b" * 40, "ahead": 0, "behind": 0},
             "cells": {m["name"]: cell(c, v, m["name"]) for m in ms}} for c, vs in codes.items() for v in vs]
    cells = {f"{r['code']}:{r['variant']}@{t}": x for r in rows for t, x in r["cells"].items()}
    if change:
      change(cells, rows)
    d.update(machines=ms, rows=rows)
  return lambda pg: patched(pg, "**/api/matrix*", matrix)


def usual(cells, rows):
  """grid not on 'one', on alps in its two gpu environments only; one build failed, one up to date, one running."""
  for r in rows[:2]:
    r["cells"] = {t: x for t, x in r["cells"].items() if not t.startswith("one%") and "%cpu/" not in t}
  a, j = "alps%gpu/mi300/prgenv-gnu/25.07:v12", "jura%a100/st26_gcc-14_ompi"
  cells["kronos:default@" + a].update(state="failed", last={"id": 7, "state": "failed", "kind": "build", "error": "exit code 1", "finished": 1700000007})
  cells["grid:bench@" + a].update(cell("grid", "bench", a, "up to date", 5))
  cells["kronos:main@" + j].update(cell("kronos", "main", j, "up to date", 6))
  cells["kronos:main@" + j].update(state="running", active=[{"id": 9, "state": "running", "kind": "build", "queued": 1700000000, "started": 1700000000, "progress": {"pct": 42, "done": 42, "total": 100}}])


class PhoneBuildsBase(phone.PhoneBase):
  def builds(self, size=phone.PORTRAIT, change=usual, hash_="#/builds", setup=None, mv=None, **kw):
    def ready(pg):
      if mv:
        pg.add_init_script(f"localStorage.setItem('shipyard.matrix', {json.dumps(json.dumps(mv))})")
      fake(change, **kw)(pg)
      if setup:
        setup(pg)
    return self.phone(hash_, size, "#matrix td.cell", ready)

  def cell(self, pg, name):
    """The cell of 'CODE[:VARIANT] on MACHINE', by what is said of it."""
    return pg.locator("#matrix td.cell").get_by_role("button", name=re.compile(rf"^{re.escape(name)}: "))

  def squares(self, loc):
    return loc.locator(".sq").evaluate_all("es => es.map(e => [...e.classList].filter(c => c !== 'sq').join(' '))")


class PhoneMatrixTest(PhoneBuildsBase):
  def test_all_on_one_screen(self):
    """No scrolling sideways; a column per machine, its name over it; each cell and name a finger's size, all of it pressed."""
    for size in (phone.PORTRAIT, phone.SMALL, phone.LANDSCAPE):
      with self.subTest(size=size):
        pg = self.builds(size)
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])
        self.assertLessEqual(pg.locator(".mwrap").evaluate("e => e.scrollWidth - e.clientWidth"), 0)
        expect(pg.locator(NAMES)).to_have_text(["alps", "one", "jura", "qbig"])
        self.assertEqual(pg.locator("#matrix :is(.cl, .pname, thead button)").evaluate_all("es => es.filter(e => { const r = e.getBoundingClientRect(); return r.height < 35.5 || r.width < 35.5; }).length"), 0)
        self.assertEqual(pg.locator("#matrix td.cell").evaluate_all("""es => es.filter(e => { e.scrollIntoView({block: 'center'}); const r = e.getBoundingClientRect();
          return [[r.left + 3, r.top + 3], [r.right - 3, r.bottom - 3]].some(p => !document.elementFromPoint(...p)?.closest('.cl') || !e.contains(document.elementFromPoint(...p))); }).length"""), 0)
        if size == phone.PORTRAIT:  # (the matrix begins in the first quarter, and is whole on the first screen)
          self.scroll(pg, 0)
          self.assertLess(pg.locator("#matrix").bounding_box()["y"], size[1] / 4)
          self.assertInSight(pg.locator("#matrix tr").last)

  def test_a_square_per_environment(self):
    """Each in its place, a gap where the code is not built; what the cell is, is said in words."""
    pg = self.builds()
    c = self.cell(pg, "grid:bench on alps")
    self.assertEqual(self.squares(c), ["s-up-to-date", "s-never-built", "gap", "gap"])
    expect(c).to_have_attribute("aria-label", "grid:bench on alps: 1 never built, 1 up to date")
    expect(pg.locator("#matrix td.na")).to_have_count(2)
    self.assertEqual(self.squares(self.cell(pg, "kronos on alps")), ["s-failed", "s-never-built", "s-never-built", "s-never-built"])
    self.assertEqual(self.squares(self.cell(pg, "kronos:main on jura"))[0], "s-running")
    self.assertEqual(self.squares(self.cell(pg, "a_long_connector on one")), ["s-never-built"])
    self.assertEqual(pg.locator("#matrix .q:not([aria-hidden=true])").count(), 0)

  def test_the_names_stay(self):
    """The machines' names below the header as the page scrolls."""
    pg = self.builds(phone.LANDSCAPE)
    self.scroll(pg, 220)
    head, top = pg.locator("#matrix thead").bounding_box(), pg.locator("header").bounding_box()
    self.assertAlmostEqual(head["y"], top["y"] + top["height"], delta=1.5)

  def test_filtered(self):
    """A state's chip, only those there are; the squares it leaves out dimmed, in their place."""
    pg = self.builds()
    expect(pg.locator("#mchips .chip")).to_have_text([re.compile(x) for x in ("^all ", "^failed 1", "^running 1", "^never built ")])
    pg.locator("#mchips [data-mst=failed]").tap()
    expect(pg.locator("#matrix tbody tr")).to_have_count(1)
    expect(pg.locator("#matrix thead")).to_contain_text("alps")
    self.assertEqual(pg.locator("#matrix td .sq").evaluate_all("es => es.map(e => e.matches('.off'))"), [False, True, True, True])
    pg.locator("#mchips [data-mst=running]").tap()
    self.assertEqual(pg.locator("#matrix td .sq:not(.off)").count(), 1)
    pg.locator("#mchips [data-mst=all]").tap()
    expect(pg.locator("#matrix td .sq.off")).to_have_count(0)

  def test_the_filter_behind_a_button(self):
    pg = self.builds()
    b, field = pg.locator("#mfbtn"), pg.locator("#mq")
    expect(field).to_be_hidden()
    expect(pg.locator("#mfilt")).to_be_hidden()
    b.tap()
    expect(b).to_have_attribute("aria-expanded", "true")
    expect(pg.locator("#mopts [aria-label=Cells]")).to_be_hidden()  # (detailed, compact: a wide window's)
    field.fill("nothing-like-it")
    expect(b).to_have_text("Filter: 1 on")
    expect(pg.locator("#matrix")).to_contain_text("Nothing matches the filter")
    pg.locator("#matrix [data-mclear]").tap()
    expect(b).to_have_text("Filter")
    expect(self.cell(pg, "kronos on alps")).to_be_visible()
    b.tap()
    expect(field).to_be_hidden()
    pg.keyboard.press("/")  # (a narrow window of a computer)
    expect(field).to_be_focused()

  def test_more(self):
    """⋯: Check remotes, what the colours mean; Update N stale in sight without it once there is something stale."""
    def stale(cells, rows):
      usual(cells, rows)
      cells["kronos:main@one%default"].update(cell("kronos", "main", "one%default", "stale", 3), reasons=["source changed"])
      cells["kronos:default@one%default"].update(cell("kronos", "default", "one%default", "stale", 4), reasons=["source changed"])
    pg = self.builds()
    expect(pg.locator("#build-stale")).to_be_hidden()
    expect(pg.locator("#check-remotes")).to_be_hidden()
    pg.locator("#mmore").tap()
    expect(pg.locator("#check-remotes")).to_be_visible()
    expect(pg.locator("#mlegend")).to_contain_text("not built in that environment")
    pg = self.builds(phone.SMALL, stale)
    b = pg.locator("#build-stale")
    expect(b).to_have_text("Update 2 stale")
    self.assertAlmostEqual(b.bounding_box()["y"], pg.locator("#mmore").bounding_box()["y"], delta=1)  # (one line)
    pg.set_viewport_size({"width": 320, "height": 640})
    pg.locator(NAMES).nth(1).tap()
    expect(pg.locator("#mfbtn")).to_have_text("Filter: 1 on")
    self.assertAlmostEqual(b.bounding_box()["y"], pg.locator("#mmore").bounding_box()["y"], delta=1)
    asked = []
    pg.route("**/api/build", lambda r: (asked.append(r.request.post_data_json), r.fulfill(json={"ids": [1, 2]})))
    b.tap()
    expect(pg.locator("#toasts")).to_contain_text("Queued")
    self.assertEqual([x["variant"] for x in asked[0]["builds"]], ["default", "main"])

  def test_one_machine_alone(self):
    """Its name tapped: its environments the columns, by what tells them apart; the others a tap away, all of them back."""
    pg = self.builds()
    pg.locator(NAMES).first.tap()
    expect(pg.locator("#matrix thead th button")).to_have_text(["gpu mi300", "gpu mi200", "cpu mi300", "cpu mi200"])
    expect(pg.locator("#mone .chip.on")).to_have_text("alps")
    self.assertIn("m=alps", pg.evaluate("location.hash"))
    self.assertEqual(self.squares(pg.locator("#matrix tr", has_text="great-merge-1")), ["s-never-built"] * 4)
    pg.locator("#mone .chip", has_text="qbig").tap()
    expect(pg.locator("#matrix thead th button")).to_have_text(["gpu", "cpu"])
    self.assertTrue(self.in_strip(pg.locator("#mone .chip.on")))
    pg.locator("#matrix td.cell").first.tap()
    expect(pg.locator("#msheet .shl")).to_have_count(1)
    pg.locator("#msheet [data-shclose]").tap()
    pg.locator("#mone .chip", has_text="all machines").tap()
    expect(pg.locator(NAMES)).to_have_count(4)
    expect(pg.locator("#mone")).to_be_hidden()

  def test_one_machine_as_the_page_is_scrolled(self):
    """Its name at the left of the head says which it is, in sight; tapped: all of them."""
    pg = self.builds(phone.LANDSCAPE)
    self.scroll(pg, 220)
    pg.locator(NAMES).first.tap()
    back = pg.locator("#matrix td.corner button")
    expect(back).to_have_text("‹ alps")
    self.assertInSight(back)
    back.tap()
    expect(pg.locator(NAMES)).to_have_text(["alps", "one", "jura", "qbig"])

  def test_its_chip_in_sight(self):
    """Opened on a build of the machine picked, then ‹ Builds: that machine in sight in the line of them."""
    many = {**{f"machine{i}": ["a", "b"] for i in range(9)}, "last": ["a", "b"]}
    pg = self.phone("#kronos@last%25a?m=last", phone.PORTRAIT, "#detail [data-do=close]", fake(machines=many))
    pg.locator("#detail [data-do=close]").tap()
    expect(pg.locator("#mone .chip.on")).to_have_text("last")
    self.assertTrue(self.in_strip(pg.locator("#mone .chip.on")))

  def test_the_focus_goes_on(self):
    """What was pressed is gone, the focus on what says the same: the machine chosen, its name again, the filter's button."""
    pg = self.builds()
    pg.locator(NAMES).nth(2).focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("#mone .chip.on")).to_be_focused()
    pg.keyboard.press("Enter")
    expect(pg.locator(NAMES).nth(2)).to_be_focused()
    pg.evaluate("location.hash = '#/builds?q=nothing-like-it'")
    pg.locator("#matrix [data-mclear]").focus()
    pg.keyboard.press("Enter")
    expect(pg.locator("#mfbtn")).to_be_focused()

  def test_five_on_a_small_phone(self):
    """320 pixels: five machines without scrolling sideways, no name broken within a word."""
    pg = self.builds((320, 640), machines={m: ["a", "b", "c", "d"] for m in ("beverin", "daint-alps", "itpchaos", "jureca", "qbig18")}, change=None)
    self.assertLessEqual(pg.locator(".mwrap").evaluate("e => e.scrollWidth - e.clientWidth"), 0)
    self.assertEqual(pg.locator(NAMES).evaluate_all("""es => es.map(e => { const r = document.createRange(); r.selectNodeContents(e); return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; })"""), [1, 2, 1, 1, 1])

  def test_long_names_and_few_columns(self):
    """Two machines with names wider than their columns: whole, in smaller letters; the one chosen too, at the left."""
    lines = "es => es.map(e => { const r = document.createRange(); r.selectNodeContents(e); return new Set([...r.getClientRects()].filter(x => x.width > 8).map(x => Math.round(x.top))).size; })"
    pg = self.builds(machines={"workstationofmine": list("abcdef"), "supercomputer25": ["a"]}, change=None)
    self.assertEqual(pg.locator(NAMES).evaluate_all(lines), [1, 1])
    pg.locator(NAMES).first.tap()
    expect(pg.locator("#matrix td.corner")).to_have_text("‹ workstationofmine")
    self.assertEqual(pg.locator("#matrix td.corner button").evaluate_all(lines), [1])

  def test_many_environments_of_the_one_found(self):
    """A machine found by the filter's field, its environments more than fit: its name in sight, wherever that is scrolled to."""
    pg = self.builds(machines={"big": [f"e{i}" for i in range(12)], "one": ["a"]}, change=None, hash_="#/builds?q=%40big")
    for x in (0, 150):
      pg.locator(".mwrap").evaluate("(e, x) => { e.scrollLeft = x; }", x)
      self.assertInSight(pg.locator(NAMES))

  def test_new_and_a_problem(self):
    """A build finished since one looked: a ring, said too; looked at only once opened. A variant's problem: a sign, its words in the sheet."""
    def change(cells, rows):
      usual(cells, rows)
      for x in rows[3]["cells"].values():
        x["missing"] = ["LIBX"]
    pg = self.builds(change=change, setup=lambda pg: pg.add_init_script("localStorage.setItem('shipyard.seen', JSON.stringify({'grid@alps%gpu/mi300/prgenv-gnu/25.07:v12:bench': 4}))"))
    c = self.cell(pg, "grid:bench on alps")
    expect(c.locator(".sq.new")).to_have_count(1)
    expect(c).to_have_attribute("aria-label", re.compile(", new$"))
    c.tap()
    expect(pg.locator("#msheet .shl .newb")).to_have_count(1)
    pg.locator("#msheet [data-shclose]").tap()
    expect(c.locator(".sq.new")).to_have_count(1)
    c.tap()
    pg.locator("#msheet .shl", has=pg.locator(".newb")).locator(".shn").tap()
    pg.locator("#detail [data-do=close]").tap()
    expect(c).to_be_visible()
    expect(c.locator(".sq.new")).to_have_count(0)
    expect(pg.locator("#matrix .pwarn")).to_have_count(1)
    pg.locator("#matrix .pname", has=pg.locator(".pwarn")).tap()
    expect(pg.locator("#msheet .shinfo .cellerr")).to_contain_text("LIBX")

  def test_one_waits_behind(self):
    """A build that runs with a job queued after it: running, with how far it is."""
    def change(cells, rows):
      usual(cells, rows)
      cells["kronos:main@jura%a100/st26_gcc-14_ompi"]["active"].append({"id": 10, "state": "queued", "kind": "test", "queued": 1700000000})
    pg = self.builds(change=change)
    c = self.cell(pg, "kronos:main on jura")
    expect(c).to_have_attribute("aria-label", re.compile("1 running, 2 never built$"))
    self.assertEqual(self.squares(c)[0], "s-running")
    c.tap()
    expect(pg.locator("#msheet .shl").first).to_contain_text("42%")

  def test_turned(self):
    """Machines × codes: a row per environment, a square per variant; a code's name tapped, that code alone."""
    pg = self.builds(mv={"rows": "machine"})
    expect(pg.locator(NAMES)).to_have_text(["grid", "a_long_connector", "kronos"])
    expect(pg.locator("#matrix .pname").nth(1)).to_have_text("gpu mi300")
    pg.locator("#matrix td.cell").first.tap()
    expect(pg.locator("#msheet h4")).to_have_text("grid on alps%gpu/mi300/prgenv-gnu/25.07:v12")
    expect(pg.locator("#msheet .shn")).to_have_text(["default", "bench"])
    pg.locator("#msheet [data-shclose]").tap()
    pg.locator("#matrix .pname").nth(1).tap()
    expect(pg.locator("#msheet .shl")).to_have_count(6)
    pg.locator("#msheet [data-shclose]").tap()
    pg.locator(NAMES, has_text="kronos").tap()
    expect(pg.locator("#matrix thead th button")).to_have_text(["default", "great-merge-1", "main"])
    expect(pg.locator("#matrix td.corner")).to_have_text("‹ kronos")

  def test_more_than_fit(self):
    """Many machines: the table scrolls in its box, the codes' names stay. Many environments: how many of each state."""
    many = {**{f"m{i}": ["a", "b"] for i in range(10)}, "big": [f"e{i}" for i in range(9)], "six": [f"e{i}" for i in range(6)]}
    def some(cells, rows):
      for i in range(3):
        cells[f"kronos:main@big%e{i}"].update(cell("kronos", "main", f"big%e{i}", "up to date", i + 1))
      cells["kronos:main@big%e5"]["state"] = "failed"
    pg = self.builds(change=some, machines=many)
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), phone.PORTRAIT[0])
    box = pg.locator(".mwrap")
    self.assertGreater(box.evaluate("e => e.scrollWidth - e.clientWidth"), 100)
    box.evaluate("e => e.scrollLeft = 9999")
    self.assertAlmostEqual(pg.locator("#matrix th.code").last.bounding_box()["x"], box.bounding_box()["x"], delta=2)
    big, six = self.cell(pg, "kronos:main on big"), self.cell(pg, "kronos:main on six")
    expect(big.locator(".sq")).to_have_text(["✗1", "5", "3"])
    self.assertGreaterEqual(pg.locator("#matrix th[colspan] .pname").last.bounding_box()["x"], box.bounding_box()["x"])  # (a code's own row says its name as far to the right)
    pg.locator("#mmore").tap()
    expect(pg.locator("#mlegend")).to_contain_text("more than 6 environments")
    self.assertEqual(len(self.squares(six)), 6)
    for c in (big, six):
      self.assertLessEqual(c.locator(".q").evaluate("e => e.getBoundingClientRect().width - e.closest('td').getBoundingClientRect().width"), 0)
      self.assertLessEqual(c.locator(".q").evaluate("e => e.getBoundingClientRect().height - e.closest('td').getBoundingClientRect().height"), 0)

  def test_more_than_fit_both_ways(self):
    """Many machines, many codes: its box no higher than the screen below the header, the machines' names stay as it scrolls."""
    pg = self.builds(change=None, machines={f"m{i}": ["a", "b"] for i in range(10)}, codes={f"code{i}": ["default"] for i in range(30)})
    box, head = pg.locator(".mwrap"), pg.locator("#matrix thead")
    box.evaluate("e => scrollTo(0, scrollY + e.getBoundingClientRect().top - document.querySelector('header').offsetHeight)")
    box.evaluate("e => { e.scrollTop = 400; }")
    self.assertGreater(box.evaluate("e => e.scrollTop"), 300)
    b, h, top = box.bounding_box(), head.bounding_box(), pg.locator("header").bounding_box()
    self.assertLessEqual(b["y"] + b["height"], phone.PORTRAIT[1])
    self.assertGreaterEqual(h["y"], top["y"] + top["height"] - 1.5)
    self.assertAlmostEqual(h["y"], b["y"], delta=2)

  def test_by_keyboard(self):
    """A narrow window: Tab stops once in the matrix, the arrows go on, over a code's heading too; Enter, Escape: back on the cell."""
    pg = self.builds()
    self.assertEqual(pg.locator("#matrix .cl[tabindex='0']").count(), 1)
    self.cell(pg, "grid on alps").focus()
    for key, name in (("ArrowRight", "grid on jura"), ("ArrowDown", "grid:bench on jura"), ("ArrowDown", "a_long_connector on jura"), ("ArrowDown", "kronos on jura"), ("ArrowLeft", "kronos on one"), ("End", "kronos on qbig")):
      pg.keyboard.press(key)
      expect(self.cell(pg, name)).to_be_focused()
    pg.keyboard.press("Enter")
    expect(pg.locator("#msheet")).to_be_visible()
    pg.keyboard.press("Escape")
    expect(pg.locator("#msheet")).to_have_count(0)
    expect(self.cell(pg, "kronos on qbig")).to_be_focused()

  def test_a_wide_window_has_none_of_it(self):
    """Drawn wide: the table of a wide window, the sheet gone; narrow again: the phone's."""
    pg = self.builds()
    self.cell(pg, "kronos on alps").tap()
    pg.set_viewport_size({"width": 1200, "height": 900})
    expect(pg.locator("#msheet")).to_have_count(0)
    expect(pg.locator("#matrix a.cl").first).to_be_visible()
    for s in ("#mfbtn", "#mmore", "#mone", "#matrix.phm", "#matrix .q", "#mlegend"):
      expect(pg.locator(s).locator("visible=true")).to_have_count(0)
    expect(pg.locator("#mq")).to_be_visible()
    self.assertGreater(pg.locator("#matrix").evaluate("e => parseFloat(e.style.minWidth)"), 1000)
    pg.set_viewport_size({"width": 390, "height": 844})
    expect(self.cell(pg, "kronos on alps")).to_be_visible()
    self.assertEqual(pg.locator("#matrix").evaluate("e => e.style.minWidth"), "")


class PhoneSheetTest(PhoneBuildsBase):
  def test_a_cells_builds(self):
    """Its environments whole, state, error, Update; opened it counts as nothing looked at; ✕ and beside it: closed."""
    pg = self.builds()
    self.cell(pg, "kronos on alps").tap()
    d = pg.locator("#msheet")
    expect(d.locator("h4")).to_have_text("kronos on alps")
    expect(d.locator(".shn")).to_have_text(MACHINES["alps"])
    expect(d.locator(".shl").first).to_contain_text("build 7: exit code 1")
    expect(d.locator(".shl").first.locator(".badge").first).to_have_text("failed")
    self.assertEqual(pg.evaluate("location.hash"), "#/builds")
    self.assertInSight(d.locator(".shl").last)
    pg.touchscreen.tap(195, 40)
    expect(d).to_have_count(0)
    self.cell(pg, "kronos on alps").tap()
    d.locator("[data-shclose]").tap()
    expect(d).to_have_count(0)

  def test_gone_with_back(self):
    """The browser's Back with a sheet open: the page before, without the sheet over it."""
    pg = self.builds()
    pg.evaluate("location.hash = '#/activity'")
    pg.wait_for_selector("#v-activity", state="visible")
    pg.evaluate("location.hash = '#/builds'")
    self.cell(pg, "kronos on alps").tap()
    expect(pg.locator("#msheet")).to_be_visible()
    pg.go_back()
    expect(pg.locator("#v-activity")).to_be_visible()
    expect(pg.locator("dialog[open]")).to_have_count(0)

  def test_update_in_it(self):
    """What it says is read above the sheet, which stays; then how far the build is."""
    state, asked = {}, []
    def change(cells, rows):
      usual(cells, rows)
      cells["kronos:default@alps%cpu/mi300/prgenv-gnu/25.07:v12"].update(state)
    pg = self.builds(change=change)
    pg.route("**/api/build", lambda r: (asked.append(r.request.post_data_json["builds"]), r.fulfill(json={"ids": [99]}) if len(asked) > 1 else r.fulfill(status=400, json={"error": "alps: not connected"})))
    self.cell(pg, "kronos on alps").tap()
    d = pg.locator("#msheet")
    line = d.locator(".shl").nth(2)
    line.locator("[data-build]").tap()
    self.assertInSight(d.locator(".toast.err"))
    self.assertEqual(asked, [[{"code": "kronos", "machine": "alps%cpu/mi300/prgenv-gnu/25.07:v12", "variant": "default"}]])
    d.locator(".toast .tx").tap()
    expect(pg.locator(".toast")).to_have_count(0)
    d.locator("[data-shclose]").tap()
    expect(d).to_have_count(0)
    # the same words again, the first still on the page: in the sheet
    pg.route("**/api/build", lambda r: r.fulfill(status=400, json={"error": "alps: not connected"}), times=2)
    for size in (phone.PORTRAIT, phone.LANDSCAPE):
      pg.set_viewport_size({"width": size[0], "height": size[1]})
      self.cell(pg, "kronos on alps").tap()
      line.locator("[data-build]").tap()
      expect(d.locator(".toast.err")).to_contain_text("not connected")
      self.assertInSight(d.locator(".toast.err"))
      if size == phone.PORTRAIT:
        d.locator("[data-shclose]").tap()
    expect(d.locator(".toast.err")).to_contain_text("×2")
    d.locator(".toast .tx").tap()
    pg.set_viewport_size({"width": phone.PORTRAIT[0], "height": phone.PORTRAIT[1]})
    state.update(state="running", active=[{"id": 99, "state": "running", "kind": "build", "queued": 1700000000, "started": 1700000000, "progress": {"pct": 10, "done": 1, "total": 10}}])
    line.locator("[data-build]").tap()
    expect(line).to_contain_text("10%")
    expect(line.locator("[data-build]")).to_be_disabled()
    d.locator("[data-shclose]").tap()
    self.assertEqual(self.squares(self.cell(pg, "kronos on alps"))[2], "s-running")
    pg.wait_for_function("document.querySelector('#toasts').parentNode === document.body")  # (its close is told a moment later)

  def test_a_message_leaves_its_head_free(self):
    """In a sheet as high as the screen, the app's header a line: its name and its ✕ above the message."""
    pg = self.builds(setup=lambda pg: pg.add_init_script("Object.defineProperty(navigator, 'standalone', {value: true})"))
    pg.route("**/api/build", lambda r: r.fulfill(status=400, json={"error": "alps: not connected, and what else there is to say of it in a line or two"}))
    pg.locator("#matrix .pname", has_text="main").tap()
    d = pg.locator("#msheet")
    d.locator("[data-build]").first.tap()
    self.assertInSight(d.locator(".toast.err"))
    self.assertLess(d.bounding_box()["y"], 30)
    top = d.locator(".toast.err").bounding_box()["y"]
    for s in ("h4", "[data-shclose]"):
      b = d.locator(s).bounding_box()
      self.assertLessEqual(b["y"] + b["height"], top, s)

  def test_a_names(self):
    """A variant: its commit, its remote, its builds on every machine. A code of several: its variants, each a tap away, and back."""
    def moved(cells, rows):
      usual(cells, rows)
      rows[4]["remote"].update(behind=3)
      rows[4]["description"] = "what it is"
    pg = self.builds(change=moved)
    expect(pg.locator("#matrix .rdown")).to_have_count(1)
    pg.locator("#matrix .pname", has_text=re.compile("^kronos$")).tap()
    d = pg.locator("#msheet")
    expect(d.locator(".shn")).to_have_text(CODES["kronos"])
    expect(d.locator(".shl").nth(1)).to_contain_text("3 on origin")
    d.locator(".shl button").nth(1).tap()
    expect(d.locator("h4")).to_have_text("kronos:great-merge-1")
    expect(d).to_contain_text("the last commit")
    expect(d.locator("h5")).to_have_text(list(MACHINES))
    expect(d.locator(".shl")).to_have_count(10)
    d.locator("[data-shback]").tap()
    expect(d.locator("h4")).to_have_text("kronos")
    expect(d.locator("[data-shback]")).to_be_hidden()

  def test_a_long_description(self):
    """Folded to a line, what is built in sight below it; an environment's sheet has its own only."""
    pg = self.builds(mv={"rows": "machine"}, about="**Nodes** 13\n\n" + "what it has, " * 200)
    pg.locator("#matrix .pname", has_text=re.compile("^alps$")).tap()
    d = pg.locator("#msheet")
    self.assertInSight(d.locator(".shl").first)
    d.locator("summary").tap()
    expect(d.locator(".md b")).to_have_text("Nodes")
    d.locator("[data-shclose]").tap()
    pg.locator("#matrix .pname", has_text="gpu mi300").tap()
    expect(d.locator(".shl").first).to_be_visible()
    expect(d.locator("details")).to_have_count(0)

  def test_gone_with_a_link_above_it(self):
    """Why a build is stale, asked in the sheet: its log's link opens the build, the sheet not over it."""
    def change(cells, rows):
      usual(cells, rows)
      cells["kronos:main@one%default"].update(cell("kronos", "main", "one%default", "stale", 3), reasons=["source changed"])
    pg = self.builds(change=change)
    pg.route("**/api/stale*", lambda r: r.fulfill(json={"build": {"id": 1, "state": "done", "kind": "build", "finished": 1700000000, "sha": "a" * 40, "branch": "main"}, "items": [], "state": "stale"}))
    self.cell(pg, "kronos:main on one").tap()
    pg.locator("#msheet .shl .badge", has_text="stale").tap()
    pg.locator("dialog a", has_text="its log").tap()
    expect(pg.locator("dialog[open]")).to_have_count(0)
    self.assertEqual(pg.evaluate("location.hash"), "#/build/1")

  def test_a_message_goes_down_with_what_was_above(self):
    """It came while another dialog was open above the sheet: that one closed, it is in the sheet, not below it."""
    def change(cells, rows):
      usual(cells, rows)
      cells["kronos:main@one%default"].update(cell("kronos", "main", "one%default", "stale", 3), reasons=["source changed"])
    pg, held = self.builds(change=change), []
    pg.route("**/api/build", lambda r: held.append(r))
    pg.route("**/api/stale*", lambda r: r.fulfill(json={"build": None, "items": [], "state": "stale"}))
    self.cell(pg, "kronos:main on one").tap()
    pg.locator("#msheet [data-build]").tap()
    pg.locator("#msheet .shl .badge", has_text="stale").tap()
    above = pg.locator("dialog:not(#msheet)")
    expect(above).to_be_visible()
    held[0].fulfill(status=400, json={"error": "one: not connected"})
    expect(above.locator(".toast.err")).to_be_visible()
    above.locator("[data-oldclose]").first.tap()
    self.assertInSight(pg.locator("#msheet .toast.err"))
    pg.locator("#msheet [data-shclose]").tap()
    self.assertInSight(pg.locator("body > .toasts .toast.err"))

  def test_show_only_this(self):
    pg = self.builds()
    pg.locator("#matrix .pname", has_text="main").tap()
    pg.locator("#msheet [data-focus]").tap()
    expect(pg.locator("#msheet")).to_have_count(0)
    expect(pg.locator("#matrix tbody tr")).to_have_count(1)
    expect(pg.locator("#mfbtn")).to_have_text("Filter: 1 on")
    pg.locator("#mchips [data-mclear]").tap()
    expect(pg.locator("#matrix tbody tr")).to_have_count(8)

  def test_gone(self):
    """Its code removed meanwhile, the page gone back: closed."""
    gone = []
    def change(cells, rows):
      usual(cells, rows)
      if gone:
        del rows[3:]
    pg = self.builds(change=change)
    self.cell(pg, "kronos on alps").tap()
    expect(pg.locator("#msheet")).to_be_visible()
    gone.append(1)
    expect(pg.locator("#msheet")).to_have_count(0, timeout=20000)


class PhoneCellTest(PhoneBuildsBase):
  """A cell's detail, of the sandbox's own demo (its environments default, e2, e3)."""

  @classmethod
  def prepare(cls, sb):
    super().prepare(sb)
    with sb.patched_env():
      y = sb.yard()
      try:
        for i in range(12):
          y.x("INSERT INTO builds (code, machine, variant, state, kind, queued, started, finished) VALUES ('demo', 'local%default', 'default', 'done', 'build', ?, ?, ?)", (1700000000 + i, 1700000000 + i, 1700000001 + i))
      finally:
        y.db.close()

  def open_cell(self, pg):
    """The page scrolled, the last cell's first build opened from its sheet: where the page was."""
    pg.add_style_tag(content="#v-builds:not(.cellon) #recent-wrap { min-height: 1500px; }")
    pg.locator("#matrix td.cell .cl").last.evaluate("e => scrollTo(0, 90)")
    y = pg.evaluate("scrollY")
    self.assertGreater(y, 50)
    pg.locator("#matrix td.cell .cl").last.tap()
    pg.locator("#msheet .shl").first.tap()
    expect(pg.locator("#msheet")).to_have_count(0)
    pg.locator("#detail .detail .tabs").wait_for()
    return y

  def assertBack(self, pg, y):
    expect(pg.locator("#detail .detail")).to_have_count(0)
    expect(pg.locator("#matrix td.cell .cl").last).to_be_visible()
    pg.wait_for_timeout(200)
    self.assertAlmostEqual(pg.evaluate("scrollY"), y, delta=2)

  def test_a_screen_of_its_own(self):
    """From its top, nothing else of Builds; ‹ Builds: back where one was, the focus on its cell."""
    pg = self.phone(wait="#matrix td.cell")
    y = self.open_cell(pg)
    self.assertRegex(pg.evaluate("location.hash"), "^#demo@local")
    self.assertInSight(pg.locator("#detail [data-do=close]"))
    self.assertLess(pg.evaluate("scrollY"), 30)
    for s in ("#matrix", "#mchips", "#recent-wrap", "#v-builds > h2 >> nth=0"):
      expect(pg.locator(s)).to_be_hidden()
    expect(pg.locator("#detail [data-do=close]")).to_have_count(1)
    pg.locator("#detail [data-do=close]").tap()
    self.assertBack(pg, y)
    expect(pg.locator("#matrix td.cell .cl").last).to_be_focused()

  def test_back_too(self):
    """The browser's Back, and the menu's Builds: to the matrix, where one was."""
    for how in ("back", "menu"):
      with self.subTest(how=how):
        pg = self.phone(wait="#matrix td.cell")
        y = self.open_cell(pg)
        pg.go_back() if how == "back" else pg.locator("#nav-builds").tap()
        self.assertBack(pg, y)
        self.assertEqual(pg.evaluate("location.hash"), "#/builds")

  def test_the_menu_from_elsewhere(self):
    """From Runs back to the cell as it was left; tapped again: the matrix."""
    pg = self.phone("#demo@local%25default", wait="#detail .detail .tabs")
    pg.locator("#nav-run").tap()
    pg.locator("#nav-builds").tap()
    expect(pg.locator("#detail .detail")).to_be_visible()
    pg.locator("#nav-builds").tap()
    expect(pg.locator("#matrix td.cell").first).to_be_visible()

  def test_from_a_link_to_its_top(self):
    """A build opened by a link, scrolled down, then the menu's Builds: the matrix from its top."""
    pg = self.phone("#/build/1", wait="#detail .detail .tabs")
    pg.add_style_tag(content="#v-builds > #detail, #v-builds #recent-wrap { min-height: 2500px; }")
    self.scroll(pg, 700)
    pg.locator("#nav-builds").tap()
    expect(pg.locator("#matrix td.cell").first).to_be_visible()
    pg.wait_for_timeout(200)
    self.assertEqual(pg.evaluate("scrollY"), 0)

  def test_from_the_matrix_by_a_link(self):
    """A build opened by a link while the matrix is there (why it is stale, its log): back where one was."""
    pg = self.phone(wait="#matrix td.cell")
    pg.add_style_tag(content="#v-builds:not(.cellon) #recent-wrap { min-height: 1500px; }")
    for back in ("#detail [data-do=close]", "#nav-builds"):
      with self.subTest(back=back):
        self.scroll(pg, 90)
        pg.evaluate("() => { const a = document.createElement('a'); a.href = '#/build/1'; document.body.append(a); a.click(); a.remove(); }")
        pg.locator("#detail .detail .tabs").wait_for()
        pg.locator(back).tap()
        self.assertBack(pg, 90)

  def test_a_build_looked_up(self):
    """A build by its number, slow to be found: ‹ Builds is there meanwhile."""
    pg = self.phone(wait="#matrix td.cell")
    held = []
    pg.route("**/api/build/1", lambda r: held.append(r))
    pg.evaluate("location.hash = '#/build/1'")
    pg.locator("#detail [data-do=close]").tap()
    expect(pg.locator("#matrix td.cell").first).to_be_visible()
    self.assertEqual(pg.evaluate("location.hash"), "#/builds")
    held[0].continue_()
    pg.wait_for_timeout(300)
    expect(pg.locator("#detail .detail")).to_have_count(0)

  def test_recent(self):
    """The last five, then the others at a tap."""
    pg = self.phone(wait="#recent tr[data-id]")
    rows = pg.locator("#recent tr[data-id]")
    expect(rows).to_have_count(5)
    n = int(pg.locator("#recent [data-rall]").inner_text().split()[0])
    pg.locator("#recent [data-rall]").tap()
    expect(rows).to_have_count(5 + n)
    expect(pg.locator("#recent [data-rall]")).to_have_count(0)
    rows.first.tap()
    expect(pg.locator("#detail .detail")).to_be_visible()
