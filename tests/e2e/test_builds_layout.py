"""The Builds matrix's layout on a wide configuration: the box fits the first screen (its sideways scrollbar in sight),
a cell opened (the URL, #/build/ID, Recent, a click) brought into the box's and the window's sight, its row and column
marked, and a reveal done once."""

import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules
from shipyard.common import ACTIVE

SEL = re.compile(r"\bsel\b")
M09 = 'td.cell[data-code="demo"][data-machine="m09%default"]'
M01 = 'td.cell[data-code="demo"][data-machine="m01%default"]'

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

if __name__ == "__main__":
  unittest.main()
