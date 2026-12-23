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


class PhoneSightTest(phone.PhoneBase):
  @classmethod
  def prepare(cls, sb):
    phone.PhoneTablesTest.prepare.__func__(cls, sb)
    p = sb.studies / points.NAME / "study.toml"
    p.write_text(p.read_text() + '\n[computed]\ntwice = "2 * n"\n\n[[never]]\nmachine = "local%e5"\nwhen = "n > 2"\nwhy = "too large"\n')
    with sb.patched_env():
      y = sb.yard()
      try:
        y.x("UPDATE attempts SET elapsed=60 * rep WHERE slug='step=a_n=1'")
        b = y.x("INSERT INTO batches (study, kind, created, note) VALUES (?, 'collect', 4, 'many jobs')", (points.NAME,))[0]
        for i in range(12):
          j = y.x("INSERT INTO jobs (study, target, batch, kind, state, job, shape, reason) VALUES (?, 'local%e3', ?, 'repeat', 'queued', ?, '[]', 'Priority')", (points.NAME, b, str(900 + i)))[0]
          sb.add_attempt(y, points.NAME, "step=b_n=1", 2, "queued", target="local%e3", batch=b, job=j)
      finally:
        y.db.close()

  def top(self, loc):
    return loc.evaluate("e => e.getBoundingClientRect().top")

  def tap_at(self, pg, loc):
    """A finger there, wherever that is (tap() would wait, and scroll)."""
    b = loc.bounding_box()
    pg.touchscreen.tap(b["x"] + min(b["width"] / 2, 60), b["y"] + b["height"] / 2)

  def middle(self, loc):
    loc.evaluate("e => e.scrollIntoView({block: 'center'})")
    loc.page.wait_for_timeout(100)

  def test_placeholders_open_take_no_other_tap(self):
    """Unfolded, the placeholders lie over nothing else, and make the page no wider."""
    for size in (PORTRAIT, LANDSCAPE):
      for hash_, fold, tab, wait in ((S + "settings/steps", "#sf-phfold", "[data-stoml='history']", "#study-hist"), ("#/config/codes/demo", "#cfg-phfold", "[data-ctab='history']", "#cfg-editor .vhist, #cfg-editor .vhlist")):
        with self.subTest(size=size, hash=hash_):
          pg = self.phone(hash_, size, fold)
          pg.locator(f"{fold} > summary").tap()
          expect(pg.locator(fold)).to_have_attribute("open", "")
          self.assertGreater(pg.locator(f"{fold} .phfrom").count(), 3)
          self.assertEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])
          self.scroll(pg, 0)
          t = pg.locator(tab).first
          self.assertTrue(t.evaluate(HIT))
          self.tap_at(pg, t)
          expect(pg.locator(wait).first).to_be_visible()

  def test_the_first_tap_after_typing(self):
    """What is typed is taken as the finger leaves the field: the placeholders tapped then open, though they are drawn anew."""
    for step, field in (("job", '#study-form [data-s="sbatch"]'), ("varies", '#study-form [data-srow="axes"] [data-r="name"]')):
      with self.subTest(step=step):
        pg = self.phone(S + "settings/" + step, wait="#sf-phfold")
        pg.locator(field).first.tap()
        pg.keyboard.type("x")
        head = pg.locator("#sf-phfold > summary")
        self.middle(head)
        self.tap_at(pg, head)
        expect(pg.locator("#sf-phfold")).to_have_attribute("open", "")
        pg.wait_for_timeout(500)
        expect(pg.locator("#sf-phfold")).to_have_attribute("open", "")

  def test_suggestions_beside_save(self):
    """A field's list opens above it where the bar with Save is below: Save takes the tap."""
    for size in SIZES:
      with self.subTest(size=size):
        pg = self.phone("#/config/machines/local/machine", size, "#cfg-editor [data-f='host']")
        host, save = pg.locator("#cfg-editor [data-f='host']"), pg.locator("#cfg-editor .ehead [data-cfg=save]")
        host.evaluate("e => scrollBy(0, e.getBoundingClientRect().bottom - innerHeight + 60)")
        host.tap()
        pg.keyboard.type("zz")
        pop = pg.locator(".combo-pop:visible")
        expect(pop).to_have_count(1)
        self.assertTrue(save.evaluate(HIT))
        self.assertInSight(pop)
        self.assertLessEqual(pop.bounding_box()["y"] + pop.bounding_box()["height"], save.bounding_box()["y"])
        pg.evaluate("scrollBy(0, -400)")  # (its field gone under the bar: the list too)
        pg.wait_for_timeout(100)
        self.assertTrue(save.evaluate(HIT))

  def test_fields_say_what_they_are(self):
    """What varies, Never run: each field with its column's name, from the headings a wide window has above them."""
    pg = self.phone(S + "settings/varies", wait="#study-form")
    said = "e => getComputedStyle(e.closest('span'), '::before').content"
    for row, fields in (("axes", {"about": "description", "name": "name", "values": "values"}), ("computed", {"name": "name", "expr": "worked out as"})):
      for f, name in fields.items():
        self.assertEqual(pg.locator(f'#study-form [data-srow="{row}"] [data-r="{f}"]').first.evaluate(said), f'"{name}"')
    pg.locator('#study-form [data-sftab="where"]').first.tap()
    row = pg.locator('#study-form [data-srow="never"]').first
    self.middle(row)
    self.assertInSight(row.locator("[data-r='machine']"))
    self.assertEqual(row.evaluate("e => getComputedStyle(e, '::before').content"), '"machine\\a only if\\a why"')
    pg = self.open(S + "settings/varies", wait="#study-form")
    expect(pg.locator("#study-form [data-srow][data-l]")).to_have_count(0)

  def test_the_page_stays_as_it_is_drawn_anew(self):
    """Jobs, far down: a job's attempts tapped open, then each answer of a poll that differs: what was tapped stays there."""
    for size in (PORTRAIT, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone(S + "jobs", size, "table.jobs")
        page_modules(pg)
        link = pg.locator("[data-jatts]").nth(8)
        self.middle(link)
        y, at = pg.evaluate("scrollY"), self.top(link)
        self.assertGreater(y, 300)
        link.tap()
        expect(pg.locator("tr.jatts")).to_have_count(1)
        pg.wait_for_timeout(200)
        self.assertAlmostEqual(self.top(link), at, delta=2)
        n = [0]

        def other(d):
          n[0] += 1
          d["changed"] = n[0]
        patched(pg, re.compile(r"/api/study/[^/]+/jobs"), other)
        for _ in range(3):
          link.evaluate("e => { e.old = true; }")
          pg.evaluate("shipyard.loadJobs(true).then(() => shipyard.renderRun())")
          pg.wait_for_function("!document.querySelectorAll('[data-jatts]')[8].old")
          pg.wait_for_timeout(150)
          self.assertAlmostEqual(self.top(link), at, delta=2)

  def test_a_cell_closed(self):
    """Builds: a cell's detail opened below the matrix, closed: back at the cell."""
    pg = self.phone("#/builds", wait="#matrix td.cell a.cl")
    pg.add_style_tag(content="#recent-wrap { min-height: 2000px; }")  # (a page as long as with many builds)
    cell = pg.locator("#matrix td.cell a.cl").last
    self.middle(cell)
    y = pg.evaluate("scrollY")
    cell.tap()
    pg.locator("#detail .detail").wait_for()
    pg.wait_for_function("y => scrollY > y + 50", arg=y)
    pg.locator("#detail [data-do='close']").tap()
    expect(pg.locator("#detail .detail")).to_have_count(0)
    self.assertAlmostEqual(pg.evaluate("scrollY"), y, delta=2)
    self.assertInSight(pg.locator("#matrix td.cell a.cl").last)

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
