"""On a phone, what a tap opens is in sight and what is in sight takes the tap: an attempt below its data point, a step of
Settings in landscape, a list of suggestions beside Save, a dialog's fields above its buttons; the page stays where it is as it
is drawn anew. What is of a phone alone: not on paper, not on a tablet. (The screens themselves: test_phone.py.)"""

import re
import time

from tests.e2e import test_phone as phone
from tests.e2e import test_points_page as points
from tests.e2e.base import PageTest, expect, page_modules, patched

PORTRAIT, SMALL, LANDSCAPE = phone.PORTRAIT, phone.SMALL, phone.LANDSCAPE
SIZES = (PORTRAIT, SMALL, LANDSCAPE)
S = f"#/runs/{points.NAME}/"
# (what a finger in the middle of an element would hit is it, or in it)
HIT = "e => { const r = e.getBoundingClientRect(), h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!h && (e.contains(h) || h.contains(e) && !h.matches('.row, form, dialog, main')); }"


class NotAPhoneTest(PageTest):
  """What is of a phone alone: not on paper, not on a tablet; and an attempt's output, on any page."""
  viewport = {"width": 1500, "height": 1000}

  @classmethod
  def prepare(cls, sb):
    points.PointsGridTest.prepare.__func__(cls, sb)
    with sb.patched_env():
      y = sb.yard()
      try:
        d = y.attempt_local(y.study(points.NAME), y.one("SELECT * FROM attempts WHERE id=?", (cls.failed,)))
        d.mkdir(parents=True, exist_ok=True)
        (d / "stdout").write_text("hello out\n")
      finally:
        y.db.close()

  def test_printed(self):
    """A sheet of paper is narrow too: a wide window's page printed is as it was, nothing drawn anew by it."""
    pg = self.open(S + "points", wait="table.pgrid")
    pg.wait_for_timeout(300)
    pg.evaluate("""() => { window.drawn = 0; new MutationObserver(rs => { drawn += rs.length; }).observe(document.querySelector('#run-view'), {childList: true, subtree: true, attributes: true});
      window.paper = []; addEventListener('beforeprint', () => paper.push('printed')); }""")
    pg.route("**/api/**", lambda r: r.abort())  # (no poll meanwhile)
    pg.pdf(format="A4", margin={k: "0.5in" for k in ("top", "right", "bottom", "left")})
    self.assertEqual(pg.evaluate("[paper.length, drawn]"), [1, 0])
    pg.set_viewport_size({"width": 660, "height": 900})
    expect(pg.locator(".pgrid td[data-l]").first).to_be_visible()  # (a window as narrow: a phone's)
    pg.emulate_media(media="print")
    expect(pg.locator(".pgrid [data-l], .still")).to_have_count(0)
    self.assertEqual(pg.locator("table.pgrid tbody tr").first.evaluate("e => getComputedStyle(e).display"), "table-row")

  def test_a_tablet_fits_its_page(self):
    """The browser may fit a wide table to a tablet's screen, as ever; a phone's page is never zoomed out."""
    for size, held in (((1024, 768), False), (PORTRAIT, True), (LANDSCAPE, True)):
      with self.subTest(size=size):
        ctx = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, is_mobile=True, has_touch=True)
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        pg.goto(f"{self.url}/#/builds")
        pg.wait_for_selector("html[data-ready]", state="attached")
        self.assertEqual("minimum-scale=1" in pg.locator("meta[name=viewport]").get_attribute("content"), held)
        pg.evaluate("document.body.insertAdjacentHTML('beforeend', '<div style=\"width: 1300px; height: 1px\"></div>')")
        pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("innerWidth") > size[0], not held)

  def test_output_drawn_once_it_is_in(self):
    """An attempt opened by its address, the page drawn by the data points' answer while its stdout is under way: drawn again
    once that is in."""
    points_, file_ = [], []

    def hold(pg):
      pg.route(re.compile(r"/api/study/[^/]+/points"), lambda r: points_.append(r))
      pg.route(re.compile(r"/api/attempt/\d+/file"), lambda r: file_.append(r))
    pg = self.open(S + f"point/local%25default/step=a_n=1?att={self.failed}", wait=None, setup=hold)
    for _ in range(100):
      if points_ and file_:
        break
      pg.wait_for_timeout(50)
    pg.route("**/api/**", lambda r: r.abort())  # (no poll draws it)
    points_[0].continue_()
    expect(pg.locator(".attview")).to_contain_text("loading…")
    file_[0].continue_()
    expect(pg.locator(".attview pre")).to_contain_text("hello out", timeout=1500)

  def test_output_asked_for_twice_at_once(self):
    """An attempt's stdout asked for again while its first answer is under way: drawn once that is in, not at the next poll."""
    held = []
    pg = self.open(S + f"point/local%25default/step=a_n=1?att={self.failed}", wait=None, setup=lambda pg: pg.route(re.compile(r"/api/attempt/\d+/file"), lambda r: held.append(r)))
    page_modules(pg)
    for _ in range(100):
      if held:
        break
      pg.wait_for_timeout(50)
    self.assertEqual(len(held), 1)
    pg.evaluate("() => { window.again = shipyard.loadPoint(true).then(() => { window.drawn = true; shipyard.renderRun(); }); }")
    pg.wait_for_timeout(300)
    self.assertEqual((len(held), pg.evaluate("window.drawn")), (1, None))  # (not asked twice, and not drawn as loading till the next poll: waited for)
    pg.route(re.compile(r"/api/attempt/\d+$"), lambda r: r.abort())  # (no poll draws it)
    t = time.time()
    held[0].continue_()
    pg.evaluate("window.again")
    expect(pg.locator(".attview pre")).to_contain_text("hello out", timeout=1500)
    self.assertLess(time.time() - t, 2)
