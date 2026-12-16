"""The Builds matrix's layout on a wide configuration: the box fits the first screen (its sideways scrollbar in sight),
a cell opened (the URL, #/build/ID, Recent, a click) brought into the box's and the window's sight, its row and column
marked, and a reveal done once; an error of the configuration every cell of a row has, said once at the row."""

import re
import time
import unittest

from tests.e2e.base import PageTest, expect, page_modules
from shipyard.common import ACTIVE

SEL = re.compile(r"\bsel\b")
M09 = 'td.cell[data-code="demo"][data-machine="m09%default"]'
M01 = 'td.cell[data-code="demo"][data-machine="m01%default"]'

ERR = "codes.demo: a long error of its configuration, the same on every machine: " + "what is wrong and how to put it right, " * 4 + "at last"

# the selected cell in the matrix box's sight (right of the sticky code column, within the box), the detail's top in
# the window's, below the sticky header
SEL_SHOWN = """() => {
  const w = document.querySelector('.mwrap'), c = document.querySelector('td.cell.sel'), d = document.querySelector('#detail');
  if (!c || !d.querySelector('.detail h3')) return false;
  const wr = w.getBoundingClientRect(), r = c.getBoundingClientRect(), hdr = document.querySelector('header').getBoundingClientRect().bottom;
  const code = document.querySelector('#matrix td.code'), top = d.getBoundingClientRect().top;
  return r.left >= Math.max(wr.left, code.getBoundingClientRect().right) - 1 && r.right <= wr.left + w.clientWidth + 1
    && top >= hdr - 1 && top < innerHeight;
}"""


class WideMatrixTest(PageTest):
  """demo on local, m01..m09 and multi (four environments); spare built on by nothing (its column all '—'); demo@m09
  built. A 1280x800 window: the matrix scrolls sideways."""
  study = False
  viewport = {"width": 1280, "height": 800}

  @classmethod
  def prepare(cls, sb):
    for i in range(1, 10):
      sb.write(f"machines/m{i:02}.toml", f"""\
        [machines.m{i:02}]
        root = "{sb.tmp / f'root-m{i:02}'}"
        [machines.m{i:02}.envs.default]
        """)
    sb.write("machines/multi.toml", f"""\
      [machines.multi]
      root = "{sb.tmp / 'root-multi'}"
      [machines.multi.envs."a100/st25"]
      [machines.multi.envs.b]
      [machines.multi.envs.c]
      [machines.multi.envs.d]
      """)
    sb.write("machines/spare.toml", f"""\
      [machines.spare]
      root = "{sb.tmp / 'root-spare'}"
      [machines.spare.envs.default]
      """)
    ms = ", ".join(f'"m{i:02}"' for i in range(1, 10))
    sb.write("codes/demo.toml", f"""\
      [codes.demo]
      path = "{sb.code}"
      machines = ["local", {ms}, "multi"]
      build_system = "cmake"
      """)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      bid = cls.sb.post("/api/build", {"builds": [{"code": "demo", "machine": "m09%default"}]})["ids"][0]
      cls.b = cls.sb.wait_for(lambda: (b := cls.sb.get(f"/api/build/{bid}"))["state"] not in ACTIVE and b, 300, msg=f"build {bid}")
      assert cls.b["state"] == "done", cls.b
    except BaseException:
      cls.tearDownClass()
      raise

  def assertMarked(self, pg):
    """The selected cell's row head says demo; the one column head marked is m09's (its environment, under m09)."""
    expect(pg.locator("#matrix td.code.selrow")).to_contain_text("demo")
    expect(pg.locator("#matrix th.selcol")).to_have_count(1)
    expect(pg.locator("#matrix th.selcol")).to_contain_text("%default")
    self.assertTrue(pg.evaluate("""() => { const c = document.querySelector('td.cell.sel').getBoundingClientRect();
      const h = document.querySelector('#matrix th.selcol').getBoundingClientRect();
      const m = [...document.querySelectorAll('#matrix thead th')].find(t => /m09/.test(t.textContent)).getBoundingClientRect();
      return Math.abs(h.left - c.left) <= 1 && Math.abs(h.right - c.right) <= 1 && m.left <= c.left + 1 && m.right >= c.right - 1; }"""))

  def test_matrix_fits_first_screen(self):
    pg = self.open("")
    expect(pg.locator(M09)).to_have_count(1)
    expect(pg.locator('#matrix th:has-text("spare")')).to_have_count(1)
    self.assertTrue(pg.evaluate("""() => { const w = document.querySelector('.mwrap');
      return w.getBoundingClientRect().bottom <= innerHeight && w.scrollWidth > w.clientWidth; }"""))
    expect(pg.locator("#matrix td.code.selrow, #matrix th.selcol")).to_have_count(0)  # (no cell open: nothing marked)
    # (fitted: the box may reach down to 16px above the window's bottom; again when the window changes)
    fitted = "() => { const w = document.querySelector('.mwrap'); return Math.abs(parseFloat(w.style.maxHeight) - (innerHeight - w.getBoundingClientRect().top - scrollY - 16)) <= 1; }"
    pg.wait_for_function(fitted)
    pg.set_viewport_size({"width": 1280, "height": 650})
    pg.wait_for_function(fitted)
    self.assertTrue(pg.evaluate("document.querySelector('.mwrap').getBoundingClientRect().bottom <= innerHeight"))

  def test_deep_link_reveals_cell(self):
    pg = self.open("#demo@m09%25default")
    expect(pg.locator(M09)).to_have_class(SEL)
    pg.wait_for_function(SEL_SHOWN)
    self.assertMarked(pg)

  def test_build_route_reveals_cell(self):
    pg = self.open(f"#/build/{self.b['id']}")
    expect(pg.locator(M09)).to_have_class(SEL)
    pg.wait_for_function(SEL_SHOWN)
    self.assertMarked(pg)

  def test_recent_click_scrolls_matrix(self):
    pg = self.open("")
    expect(pg.locator(f'#recent tr[data-id="{self.b["id"]}"]')).to_have_count(1)
    self.assertEqual(pg.evaluate("document.querySelector('.mwrap').scrollLeft"), 0)
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    pg.locator(f'#recent tr[data-id="{self.b["id"]}"] td').first.click()
    expect(pg.locator(M09)).to_have_class(SEL)
    pg.wait_for_function(SEL_SHOWN)
    self.assertGreater(pg.evaluate("document.querySelector('.mwrap').scrollLeft"), 0)
    self.assertMarked(pg)

  def test_click_visible_cell_keeps_matrix_still(self):
    pg = self.open("")
    expect(pg.locator(M01)).to_have_count(1)
    left = pg.evaluate("document.querySelector('.mwrap').scrollLeft")
    pg.locator(M01 + " .badge").click()
    expect(pg.locator("#detail .detail h3")).to_contain_text("m01")
    pg.wait_for_function("""() => { const h = document.querySelector('#detail .detail h3').getBoundingClientRect();
      return h.top >= document.querySelector('header').getBoundingClientRect().bottom - 1 && h.bottom <= innerHeight; }""")
    self.assertEqual(pg.evaluate("document.querySelector('.mwrap').scrollLeft"), left)
    expect(pg.locator("#matrix th.selcol")).to_have_count(1)

  def test_update_on_hover(self):
    """An up-to-date cell's Update: seen only while the cell is pointed at, its button focused (Tab reaches it) or the
    cell selected, nothing moved by it; a never-built, stale or building cell's always; always on a touch screen."""
    pg = self.open("")
    btn, other = pg.locator(M09 + " button[data-build]"), pg.locator(M01 + " button[data-build]")
    expect(btn).to_have_css("opacity", "0")
    expect(other).to_have_css("opacity", "1")
    box = pg.locator(M09).bounding_box()
    pg.locator(M09).hover()
    expect(btn).to_have_css("opacity", "1")
    self.assertEqual(pg.locator(M09).bounding_box()["height"], box["height"])
    pg.locator("#mq").hover()
    expect(btn).to_have_css("opacity", "0")
    pg.locator('td.cell[data-code="demo"][data-machine="m08%default"] button[data-build]').focus()
    expect(btn).to_have_css("opacity", "0")
    pg.keyboard.press("Tab")
    expect(btn).to_be_focused()
    expect(btn).to_have_css("opacity", "1")
    pg.locator("#mq").focus()
    expect(btn).to_have_css("opacity", "0")
    pg.locator(M09 + " .badge").click()
    pg.locator("#mq").hover()
    expect(pg.locator(M09)).to_have_class(SEL)
    expect(btn).to_have_css("opacity", "1")

    def change(c):  # (stale on m09, up to date but building again on m01)
      if c["machine"] == "m09%default":
        c.update(state="stale", reasons=["code"])
      elif c["machine"] == "m01%default":
        c.update(state="up to date", active=[{"id": 99, "state": "queued", "kind": "build"}])
    pg = self.open_with(change)
    expect(pg.locator(M09 + " .badge")).to_have_text("stale")
    for m in (M09, M01):
      expect(pg.locator(m + " button[data-build]")).to_have_css("opacity", "1")

    touch = self.browser.new_page(viewport=self.viewport, has_touch=True, is_mobile=True)
    self.addCleanup(touch.close)
    touch.goto(self.url)
    expect(touch.locator(M09 + " .badge")).to_have_text("up to date")
    expect(touch.locator(M09 + " button[data-build]")).to_have_css("opacity", "1")

  def test_reveal_not_replayed(self):
    """Revealed once: a refresh after it (the window scrolled back up) leaves the window where it is."""
    pg = self.open("#demo@m09%25default", setup=lambda p: p.emulate_media(reduced_motion="reduce"))  # (no smooth scroll still under way)
    pg.wait_for_function(SEL_SHOWN)
    page_modules(pg)
    pg.wait_for_function("() => shipyard.app.reveal === null")
    self.assertGreater(pg.evaluate("scrollY"), 0)
    pg.evaluate("window.scrollTo(0, 0)")
    pg.evaluate("shipyard.refreshSoon()")
    pg.wait_for_timeout(1000)
    self.assertEqual(pg.evaluate("scrollY"), 0)

  def test_reveal_of_another_cell_dropped(self):
    """A reveal asked for a cell no longer the one open (another chosen meanwhile): dropped, nothing moves."""
    pg = self.open("#demo@m01%25default", setup=lambda p: p.emulate_media(reduced_motion="reduce"))
    pg.wait_for_function(SEL_SHOWN)
    page_modules(pg)
    pg.wait_for_function("() => shipyard.app.reveal === null")
    pg.evaluate("window.scrollTo(0, 0)")
    pg.evaluate("shipyard.app.reveal = {key: 'demo@m09%default:default', block: 'start', cell: true}; shipyard.applyReveal()")
    self.assertIsNone(pg.evaluate("shipyard.app.reveal"))
    self.assertEqual(pg.evaluate("[scrollY, document.querySelector('.mwrap').scrollLeft]"), [0, 0])

  def test_back_to_open_cell_reveals(self):
    """The cell open, another view, then Builds again (the same cell's route): it and its detail brought into sight
    again, though the box was scrolled away and the window up meanwhile."""
    pg = self.open("#demo@m09%25default", setup=lambda p: p.emulate_media(reduced_motion="reduce"))
    pg.wait_for_function(SEL_SHOWN)
    pg.evaluate("document.querySelector('.mwrap').scrollLeft = 0")
    pg.locator("#nav-config").click()
    expect(pg.locator("#v-builds")).to_be_hidden()
    pg.evaluate("window.scrollTo(0, 0)")
    pg.locator("#nav-builds").click()
    pg.wait_for_function("() => location.hash === '#demo@m09%25default'")
    pg.wait_for_function(SEL_SHOWN)
    self.assertGreater(pg.evaluate("document.querySelector('.mwrap').scrollLeft"), 0)
    self.assertGreater(pg.evaluate("scrollY"), 0)
    self.assertMarked(pg)

  def open_with(self, change, hash_=""):
    """The page, each cell of demo in /api/state changed (change(cell)) before it gets there."""
    def state(r):
      a = r.fetch()
      s = a.json()
      for row in s.get("rows", []):
        for c in row["cells"].values():
          change(c)
      r.fulfill(response=a, json=s)
    return self.open(hash_, setup=lambda p: p.route("**/api/state*", state))

  def test_shared_error_once(self):
    """An error every cell of a row has: in full once, at the row (two lines, its title in full), '⚠ config' in its
    cells with it in their titles; codes as columns: at its column; compact: in the squares' titles only."""
    pg = self.open_with(lambda c: c.update(error=ERR))
    expect(pg.locator(M01)).to_have_count(1)
    where = "e => [...document.querySelectorAll(e)].filter(x => !x.children.length && x.textContent.includes('codes.demo: a long')).length"
    row = pg.locator("#matrix td.code .rowerr")
    expect(row).to_have_text(ERR)
    expect(row).to_have_attribute("title", ERR)
    self.assertEqual(pg.evaluate(where, "#matrix *"), 1)
    self.assertEqual(row.evaluate("e => getComputedStyle(e).webkitLineClamp"), "2")
    self.assertTrue(row.evaluate("e => e.scrollHeight > e.clientHeight"))  # (cut, really)
    cells = pg.locator("#matrix td.cell")
    expect(cells).to_have_count(14)
    expect(pg.locator("#matrix td.cell .cellerr")).to_have_text(["⚠ config"] * 14)
    self.assertEqual(pg.evaluate("e => [...document.querySelectorAll(e)].filter(x => x.title === " + repr(ERR) + ").length", "#matrix td.cell .cellerr"), 14)
    pg.locator('[data-mrows="machine"]').click()
    expect(pg.locator("#matrix thead .rowerr")).to_have_text(ERR)
    self.assertEqual(pg.evaluate(where, "#matrix *"), 1)
    expect(pg.locator(M01 + " .cellerr")).to_have_text("⚠ config")
    pg.locator('[data-mcompact="1"]').click()
    expect(pg.locator(M01 + " .sq")).to_have_count(1)
    expect(pg.locator("#matrix .cellerr")).to_have_count(0)
    expect(pg.locator(M01)).to_have_attribute("title", re.compile(re.escape(ERR)))

  def test_unshared_error_stays_in_cell(self):
    """An error of one cell: there, in full, nothing at the row; another in each cell (variables not set): in each."""
    def change(c):
      if c["machine"] == "m01%default":
        c["error"] = ERR
      c["missing"] = ["ROOT_" + c["machine"][:3].upper()]
    pg = self.open_with(change)
    err = pg.locator(M01 + " .cellerr")
    expect(err).to_have_text([ERR, "not set: ROOT_M01"])
    expect(err.first).to_have_attribute("title", ERR)
    expect(pg.locator(M09 + " .cellerr")).to_have_text(["not set: ROOT_M09"])
    expect(pg.locator("#matrix .rowerr")).to_have_count(0)

  def test_wide_page(self):
    """A wide window: Builds as wide, the other pages as they were."""
    pg = self.open("")
    pg.set_viewport_size({"width": 1920, "height": 1000})
    width = "e => e.getBoundingClientRect().width"
    self.assertGreater(pg.locator("main#v-builds").evaluate(width), 1850)
    pg.locator("#nav-config").click()
    expect(pg.locator("main#v-config")).to_be_visible()
    self.assertEqual(pg.locator("main#v-config").evaluate(width), 1500)

  def test_empty_column_narrow(self):
    """spare, built on by nothing: its column 64px, its name cut, in full in its title; a '—' says what is not built
    where; as a row: it says the same; a folded group's '—' too; compact: as wide as the others."""
    pg = self.open("")
    expect(pg.locator(M01)).to_have_count(1)
    expect(pg.locator("#matrix col.nacol")).to_have_count(1)
    head = pg.locator("#matrix th.envh.nacol")
    expect(head).to_have_attribute("title", "spare%default: no code is built there")
    expect(pg.locator("#matrix th.mgroup.nacol")).to_have_attribute("title", "spare: no code is built there")
    width = "e => e.getBoundingClientRect().width"
    self.assertAlmostEqual(head.evaluate(width), 64, delta=1)
    self.assertAlmostEqual(pg.locator(M01).evaluate(width), 190, delta=1)
    self.assertTrue(pg.evaluate("[...document.querySelectorAll('#matrix th.nacol')].every(e => e.scrollWidth <= e.clientWidth)"))
    na = pg.locator("#matrix td.na")
    expect(na).to_have_count(1)
    expect(na).to_have_attribute("title", "demo is not built on spare%default (Configuration → demo: Where)")
    pg.locator('[data-mcompact="1"]').click()
    self.assertAlmostEqual(head.evaluate(width), pg.locator(M01).evaluate(width), delta=1)
    pg.locator('[data-mcompact="0"]').click()
    pg.locator('[data-mrows="machine"]').click()
    expect(na).to_have_attribute("title", "demo is not built on spare%default (Configuration → demo: Where)")
    expect(pg.locator("#matrix .nacol")).to_have_count(0)  # (demo's: built somewhere)

  def test_folded_group_dash(self):
    """The '—' of a folded group: none of it is built there, or none of it is shown by the filter."""
    def state(r):  # (demo failed on m01, solo on m01 only, other failed on multi only)
      a = r.fetch()
      s = a.json()
      demo = s["rows"][0]
      for code, on, failed in (("solo", "m01", ""), ("other", "multi", "multi"), ("demo", "", "m01%default")):
        cells = {k: {**c, "code": code, "state": "failed" if failed and k.startswith(failed) else "never built"} for k, c in demo["cells"].items() if k.startswith(on)}
        s["rows"].append({**demo, "code": code, "cells": cells})
      del s["rows"][0]
      r.fulfill(response=a, json=s)
    pg = self.open("", setup=lambda p: p.route("**/api/state*", state))
    pg.locator('#matrix [data-toggle="machine:multi"]').click()
    row = lambda code: pg.locator("#matrix tbody tr").filter(has=pg.locator("td.code .name", has_text=code))
    expect(row("solo").locator('td.na[title="none of them is built here"]')).to_have_count(1)
    expect(row("demo").locator("td.cell.sum")).to_have_count(1)
    expect(pg.locator("#matrix td.na:not([title])")).to_have_count(0)
    pg.locator('#mchips [data-mst="failed"]').click()
    expect(row("demo").locator("td.na")).to_have_attribute("title", "none of them is shown by the filter")
    expect(row("solo")).to_have_count(0)

  def test_group_label_sticks(self):
    """Scrolled sideways over multi's environments: its name stays beside the code column, in the box; as the first
    column, not scrolled: where the cell's text begins (compact too, with less padding)."""
    pg = self.open("")
    expect(pg.locator(M01)).to_have_count(1)
    for compact, width in (("0", 900), ("1", 340)):
      with self.subTest(compact=compact):
        pg.locator(f'[data-mcompact="{compact}"]').click()
        pg.locator("#mq").fill("multi")
        expect(pg.locator("#matrix .mglab")).to_have_count(1)
        self.assertAlmostEqual(pg.locator("#matrix .mglab").evaluate("""e => { const th = e.closest('th');
          return e.getBoundingClientRect().left - th.getBoundingClientRect().left - th.clientLeft - parseFloat(getComputedStyle(th).paddingLeft); }"""), 0, delta=1)
        pg.locator("#mq").fill("")
        pg.set_viewport_size({"width": width, "height": 800})  # (it scrolls past multi's first)
        got = pg.evaluate("""() => { const w = document.querySelector('.mwrap'), box = e => e.getBoundingClientRect();
          const l = [...document.querySelectorAll('#matrix .mglab')].find(e => /multi/.test(e.textContent)), th = l.closest('th');
          const edge = box(document.querySelector('#matrix td.code')).right;
          w.scrollLeft = 0; w.scrollLeft = box(th).left - edge + 25;
          const r = box(l), b = box(w);
          return {under: box(th).left < edge, left: r.left >= edge - 1, inside: r.left >= b.left && r.right <= b.right + 1}; }""")
        self.assertEqual(got, {"under": True, "left": True, "inside": True})

  def test_compact_legend(self):
    """Compact: above the matrix what the squares say; each with its sign (not its color alone) and its state's name;
    a closed group: how many; detailed: no legend."""
    states = {"m02%default": "failed", "m03%default": "stale", "m04%default": "running", "m05%default": "queued", "m06%default": "lost", "multi%b": "skipped"}
    pg = self.open_with(lambda c: c.update(state=states.get(c["machine"], c["state"])))
    expect(pg.locator(M01)).to_have_count(1)
    expect(pg.locator("#mlegend")).to_be_hidden()
    pg.locator('[data-mcompact="1"]').click()
    expect(pg.locator("#mlegend")).to_be_visible()
    self.assertGreaterEqual(pg.locator("#mlegend .sq").count(), 6)
    for w in ("up to date", "stale", "failed", "running", "queued", "never built / cleaned / configured", "new", "remote ahead", "a group", "not built there"):
      expect(pg.locator("#mlegend")).to_contain_text(w)
    sq = lambda m: pg.locator(f'td.cell[data-code="demo"][data-machine="{m}"] .sq')
    for m, state, sign in (("m01%default", "never built", ""), ("m09%default", "up to date", ""), ("m02%default", "failed", "✗"), ("m03%default", "stale", "↻"),
                           ("m04%default", "running", "▶"), ("m05%default", "queued", "◷"), ("m06%default", "lost", "✗"), ("multi%b", "skipped", "✗")):
      with self.subTest(state=state):
        expect(sq(m)).to_have_attribute("aria-label", state)
        expect(sq(m)).to_have_text(sign)
    # (the legend's squares: the colors of the matrix's)
    color = "e => getComputedStyle(e).backgroundColor"
    for k, m in (("s-up-to-date", "m09%default"), ("s-failed", "m02%default"), ("s-never-built", "m01%default")):
      self.assertEqual(pg.locator(f"#mlegend .sq.{k}").first.evaluate(color), sq(m).evaluate(color))
    pg.locator('#matrix [data-toggle="machine:multi"]').click()
    expect(pg.locator("#matrix td.sum .sq")).to_have_text("4")
    pg.locator('[data-mcompact="0"]').click()
    expect(pg.locator("#mlegend")).to_be_hidden()

  def open_remote(self, remote):
    def state(r):
      a = r.fetch()
      s = a.json()
      for row in s.get("rows", []):
        row["remote"] = {"kind": "branch", "remote": "origin", "ref": "main", "local": "main", "checked": time.time(), **remote}
      r.fulfill(response=a, json=s)
    return self.open("", setup=lambda p: p.route("**/api/state*", state))

  def test_compact_short_badges(self):
    """Compact: a remote's badges as sign and number, the words first in their titles, the code's row one line high;
    codes as columns: none wider than its column; detailed: in words."""
    pg = self.open_remote({"ahead": 1395, "behind": 3, "changed": 7, "untracked": 2, "builds_changes": "none", "remote_sha": "a" * 40})
    up = pg.locator("#matrix .rbs .rb.up")
    expect(up).to_have_text("↑ 1395 not pushed")
    expect(up).to_have_attribute("title", "commits of main that are not on origin")
    pg.locator('[data-mcompact="1"]').click()
    expect(pg.locator("#matrix .rbs .rb")).to_have_text(["↓3", "↑1395", "✎9"])
    expect(up).to_have_attribute("title", "↑ 1395 not pushed: commits of main that are not on origin")
    expect(pg.locator("#matrix .rbs .rb.down")).to_have_attribute("title", re.compile("^↓ 3 on origin: "))
    expect(pg.locator("#matrix .rbs .rb.edit")).to_have_attribute("title", re.compile("^✎ 7 changed, 2 untracked: "))
    self.assertLess(pg.locator("#matrix tbody tr").first.evaluate("e => e.offsetHeight"), 32)
    expect(pg.locator("#matrix td.code .name")).to_be_visible()
    pg.locator('[data-mrows="machine"]').click()
    expect(pg.locator("#matrix thead .rb.up")).to_have_text("↑1395")
    pg.set_viewport_size({"width": 340, "height": 800})
    self.assertTrue(pg.evaluate("[...document.querySelectorAll('#matrix thead th')].every(e => e.scrollWidth <= e.clientWidth + 1)"))
    pg.locator('[data-mcompact="0"]').click()
    expect(up).to_have_text("↑ 1395 not pushed")

  def test_compact_badge_signs(self):
    """The other badges, compact: ↓ moved, ✓ in sync, ! what failed, • nothing to follow; their words in their titles."""
    for remote, sign, words in (({"moved": True, "remote_sha": "a" * 40}, "↓", "↓ origin moved: "), ({"remote_sha": "a" * 40}, "✓", "in sync: "),
                                ({"error": "no <login>", "login": True, "need": "gh"}, "!", "gh: log in: no <login>"), ({"absent": True}, "!", "main not on origin: "),
                                ({"kind": "pinned", "branch": "abc"}, "•", "pinned: "), ({"kind": "detached"}, "•", "detached: ")):
      with self.subTest(words=words):
        pg = self.open_remote(remote)
        pg.locator('[data-mcompact="1"]').click()
        expect(pg.locator("#matrix .rbs .rb")).to_have_text(sign)
        expect(pg.locator("#matrix .rbs .rb")).to_have_attribute("title", re.compile("^" + re.escape(words)))
        pg.unroute_all(behavior="ignoreErrors")  # (a poll's, as the page closes)

  def test_compact_rows_one_line(self):
    """Machines as rows, compact: each one line high, a long environment's name on one line, cut."""
    pg = self.open("")
    pg.locator('[data-mrows="machine"]').click()
    pg.locator('[data-mcompact="1"]').click()
    label = pg.locator('#matrix td.leaf a.focus[title*="multi%a100/st25"]')
    expect(label).to_have_css("white-space", "nowrap")
    expect(pg.locator("#matrix td.grp .name").first).to_have_css("white-space", "nowrap")
    hs = pg.evaluate("[...document.querySelectorAll('#matrix tbody tr')].map(e => e.offsetHeight)")
    self.assertEqual(len(hs), 15)
    self.assertLess(max(hs), 32)
    # (a group's caret and its name: beside each other)
    self.assertTrue(pg.evaluate("""() => { const t = document.querySelector('#matrix td.grp .tw').getBoundingClientRect(), n = document.querySelector('#matrix td.grp:has(.tw) .name').getBoundingClientRect();
      return n.left >= t.left + 10 && n.top < t.bottom && n.bottom > t.top; }"""))

  def test_error_in_detail(self):
    """The cell opened: its error in a banner, with a link to the code."""
    def cell(r):
      a = r.fetch()
      d = a.json()
      d["cell"]["error"] = ERR
      r.fulfill(response=a, json=d)
    pg = self.open("#demo@m01%25default", setup=lambda p: p.route("**/api/cell?*", cell))
    b = pg.locator("#detail .banner.err")
    expect(b).to_contain_text(ERR)
    expect(b.locator("a")).to_have_attribute("href", "#/config/codes/demo")


if __name__ == "__main__":
  unittest.main()
