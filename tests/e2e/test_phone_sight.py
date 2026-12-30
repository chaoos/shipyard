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

  def number(self, sql):
    with self.sb.patched_env():
      y = self.sb.yard()
      try:
        return y.q(sql)[0]["n"]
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

  def test_an_attempt_in_sight(self):
    """Tapped in Jobs, in the repeats, or opened from the bar: its head in sight; the page left alone by what is drawn after."""
    for size in SIZES:
      with self.subTest(size=size):
        pg = self.phone(S + "jobs", size, "table.jobs")
        page_modules(pg)
        one = pg.locator(f"tr[data-job='{self.jobs[1]}']")
        one.locator("[data-jopen]").tap()
        pg.locator("tr.jpanel [data-jatt]").first.tap()
        head = pg.locator(".attview #att-head")
        self.assertInSight(head)
        was = head.inner_text()
        other = pg.locator(".attbtn[aria-pressed='false']").first
        self.middle(other)
        other.tap()
        expect(head).not_to_have_text(was)
        self.assertInSight(head)
        self.scroll(pg, 0)
        pg.evaluate("shipyard.loadPoint(true).then(() => shipyard.renderRun())")
        pg.wait_for_timeout(300)
        self.assertEqual(pg.evaluate("scrollY"), 0)
        pg = self.phone(S + "points", size, "table.pgrid")
        pg.locator("table.pgrid .q.s-failed").first.tap()
        pg.locator(".footbar [data-ptact='open']").tap()
        self.assertInSight(pg.locator(".attview #att-head"))

  def test_the_job_of_a_notification(self):
    """Its address (news.py run_href) leads to the very job, of a Run folded below another's twelve: in sight, marked, its attempts listed; the app
    started by it, open elsewhere, or there already. It stays in sight as the rest comes in, till the user scrolls."""
    job, last = self.jobs[1], self.number("SELECT MAX(id) AS n FROM jobs")
    row, attempts, there = f"tr.jfocus[data-job='{job}']", "tr.jpanel [data-jatt]", f"location.hash === '{S}jobs'"
    for size in SIZES:
      with self.subTest(size=size):
        pg = self.phone(f"{S}jobs?job={job}", size, row)
        page_modules(pg)
        self.assertInSight(pg.locator(row).locator("td").first)
        expect(pg.locator(attempts).first).to_be_visible()
        pg.wait_for_function(there)  # (the tab's address again)
        was = self.top(pg.locator(row))
        pg.evaluate("document.querySelector('#v-run').insertAdjacentHTML('afterbegin', '<div id=above style=\"height: 300px\">x</div>'); shipyard.renderRunInnerKeep()")
        self.assertAlmostEqual(self.top(pg.locator(row)), was, delta=2)
        pg.evaluate("document.querySelector('#above').remove(); shipyard.renderRunInnerKeep()")
        # another one, of the Run above, tapped while the tab is there; and the first again
        for j in (last, job, job):
          self.scroll(pg, 0)
          pg.evaluate(f"location.hash = '{S}jobs?job={j}'")
          self.assertInSight(pg.locator(f"tr.jfocus[data-job='{j}'] td").first)
          expect(pg.locator("tr.jfocus")).to_have_count(1)
          pg.wait_for_function(there)
        # (the user scrolls: left alone)
        self.scroll(pg, 0)
        pg.evaluate("shipyard.loadJobs(true).then(() => shipyard.renderRun())")
        pg.wait_for_timeout(300)
        self.assertEqual(pg.evaluate("scrollY"), 0)
        # from elsewhere, and Back there
        pg = self.phone("#/activity", size, "#act-log-body")
        pg.evaluate(f"location.hash = '{S}jobs?job={job}'")
        self.assertInSight(pg.locator(row).locator("td").first)
        pg.go_back()
        expect(pg.locator("#v-activity")).to_be_visible()

  def test_the_run_of_a_notification(self):
    """A Run done: it unfolded, its first job in sight. One deleted since is said, a job too: the tab Jobs then."""
    run = self.number(f"SELECT batch AS n FROM jobs WHERE id={self.jobs[1]}")
    for size in SIZES:
      with self.subTest(size=size):
        pg = self.phone(f"{S}jobs?run={run}", size, f"details[open] > summary[data-jcfold='{run}']")
        self.assertInSight(pg.locator(f"summary[data-jcfold='{run}']"))
        self.assertInSight(pg.locator(f"details:has(> summary[data-jcfold='{run}']) tr[data-job] td").first)
    for what, said in (("job=9999", "That job is no longer there"), ("run=9999", "Run #9999 is no longer there")):
      pg = self.phone(f"{S}jobs?{what}", wait="table.jobs")
      expect(pg.locator(".toast", has_text=said)).to_be_visible()
      pg.wait_for_function(f"location.hash === '{S}jobs'")

  def test_the_times_readable(self):
    """Times…: the figure's texts at their size inside it, the table a card per machine; the phone turned: drawn for that."""
    pg = self.phone(S + "point/local%25default/step=a_n=1", wait="[data-pttimes]")
    pg.locator("[data-pttimes]").tap()
    d, fig = pg.locator("dialog[open]"), pg.locator("dialog svg.tmplot")
    expect(fig).to_be_visible()
    for size in SIZES:
      with self.subTest(size=size):
        pg.set_viewport_size({"width": size[0], "height": size[1]})
        pg.wait_for_function("document.querySelector('svg.tmplot').viewBox.baseVal.width === document.querySelector('.tmbody').clientWidth")
        self.assertEqual(fig.evaluate("""s => { const f = s.getBoundingClientRect(), k = f.width / s.viewBox.baseVal.width; return [...s.querySelectorAll('text')].filter(t => { const r = t.getBoundingClientRect();
          return r.left < f.left || r.right > f.right || k * t.getAttribute('font-size') < 10.5; }).map(t => t.textContent); }"""), [])
        self.assertLessEqual(d.evaluate("e => e.scrollWidth - e.clientWidth"), 0)
        self.assertEqual(d.evaluate("d => [...d.querySelectorAll('.tmtable td')].filter(e => e.getBoundingClientRect().right > innerWidth).length"), 0)
        self.assertEqual(d.locator(".tmtable tbody tr").first.locator("td").evaluate_all("tds => tds.map(e => e.dataset.l || '')")[1:4], ["points", "n", "min"])

  def test_a_step_in_sight_in_landscape(self):
    """A step tapped, what it shows begins on the screen, above the bar with Save: Settings, Configuration."""
    for hash_, strip, attr, panel, steps, bar in ((S + "settings/where", "#study-form .stabs", "data-sftab", "data-sfpanel", ("repeats", "varies", "job"), "#study-form > .shead [data-ssave]"),
                                                  ("#/config/codes/demo", "#cfg-editor .csteps", "data-cstep", "data-cpanel", ("build", "code"), "#cfg-editor .ehead [data-cfg=save]")):
      with self.subTest(hash=hash_):
        pg = self.phone(hash_, LANDSCAPE, strip)
        for s in steps:
          t = pg.locator(f'{strip} [{attr}="{s}"]')
          t.tap()
          expect(t).to_have_attribute("aria-selected", "true")
          pg.wait_for_timeout(100)
          self.assertInSight(t)
          self.assertLess(self.top(pg.locator(f'[{panel}="{s}"]')), pg.locator(bar).bounding_box()["y"] - 60, s)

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

  def test_settings_head_stays(self):
    """Form, TOML, History: each where it was under the finger."""
    for size in (PORTRAIT, SMALL):
      pg = self.phone(S + "settings/where", size, "#study-form")
      at = "() => [...document.querySelectorAll('[data-stoml], [data-sdelete]')].map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top)]; })"
      was = pg.evaluate(at)
      pg.locator("[data-stoml='history']").tap()
      expect(pg.locator("#study-hist")).to_be_visible()
      for a, b in zip(was, pg.evaluate(at), strict=True):
        self.assertAlmostEqual(a[0], b[0], delta=2)
        self.assertAlmostEqual(a[1], b[1], delta=8)

  def test_the_page_stays_as_it_is_drawn_anew(self):
    """Jobs, far down: a job's attempts tapped open, then each answer of a poll that differs: what was tapped stays there."""
    for size in (PORTRAIT, LANDSCAPE):
      with self.subTest(size=size):
        pg = self.phone(S + "jobs", size, "table.jobs")
        page_modules(pg)
        link = pg.locator("[data-jopen]").nth(8)
        self.middle(link)
        y, at = pg.evaluate("scrollY"), self.top(link)
        self.assertGreater(y, 300)
        link.tap()
        expect(pg.locator("tr.jpanel")).to_have_count(1)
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
          pg.wait_for_function("!document.querySelectorAll('[data-jopen]')[8].old")
          pg.wait_for_timeout(150)
          self.assertAlmostEqual(self.top(link), at, delta=2)

  def test_a_dialogs_fields_above_its_buttons(self):
    """Run…, from field to field in a low window: none under the row of buttons; turned: the one in focus in sight still."""
    pg = self.phone(S + "points", wait="table.pgrid")
    pg.locator(".svhead button.primary").tap()
    d = pg.locator("dialog[open]")
    expect(d.locator("table.pjobs")).to_be_visible()
    note = d.locator("[data-pcnote]")
    note.focus()
    for size in (LANDSCAPE, (390, 430)):
      pg.set_viewport_size({"width": size[0], "height": size[1]})
      pg.wait_for_timeout(200)
      self.assertTrue(note.evaluate(HIT), size)
    for size in (LANDSCAPE, (390, 430)):
      pg.set_viewport_size({"width": size[0], "height": size[1]})
      d.evaluate("e => { e.scrollTop = 0; }")
      seen = set()
      for _ in range(40):
        pg.keyboard.press("Tab")
        pg.wait_for_timeout(30)
        on = pg.locator("dialog[open] :focus")
        if on.count() and on.evaluate("e => e.matches('input, select')"):
          seen.add(on.evaluate("e => e.outerHTML.slice(0, 60)"))
          self.assertTrue(on.evaluate(HIT), (size, on.evaluate("e => e.outerHTML.slice(0, 90)")))
      self.assertGreater(len(seen), 4)

  def test_commands_scroll(self):
    """Commands: all of it scrolls, its title and ✕ in sight; in landscape the choice of the build beside them."""
    for size, most in ((PORTRAIT, 60), (LANDSCAPE, 60)):
      with self.subTest(size=size):
        pg = self.phone("#/config/codes/demo", size, "#cfg-editor [data-cmd-open]")
        pg.locator("#cfg-editor [data-cmd-open]").tap()
        panel = pg.locator("#cmdpanel")
        expect(panel.locator("#cmd-body pre").first).to_be_visible()
        panel.evaluate("e => { e.scrollTop = 150; }")
        pg.wait_for_timeout(100)
        self.assertGreater(panel.evaluate("e => e.scrollTop"), 100)
        close = pg.locator("[data-cmd-close]")
        self.assertTrue(close.evaluate(HIT))
        self.assertLess(close.bounding_box()["y"] + close.bounding_box()["height"], panel.bounding_box()["y"] + most)
        self.assertLess(self.top(panel.locator(".help").first), panel.bounding_box()["y"] + 10)

  def test_the_first_data_point_on_the_first_screen(self):
    for size in (PORTRAIT, SMALL):
      with self.subTest(size=size):
        pg = self.phone(S + "points", size, "table.pgrid")
        self.assertInSight(pg.locator("table.pgrid .q").first)
        how = pg.locator("#pt-how")
        expect(how).not_to_have_attribute("open", "")
        how.locator("summary").tap()
        expect(how).to_contain_text("Tap a square to choose a repeat")
        pg.locator("table.pgrid .q").first.tap()
        expect(pg.locator(".footbar")).to_be_visible()
        expect(how).to_have_attribute("open", "")


class PhoneLogTest(phone.PhoneBase):
  """Activity's log by whom, of what: another filter leaves the page where it is, what was tapped under the finger."""

  @classmethod
  def prepare(cls, sb):
    with sb.patched_env():
      y = sb.yard()
      try:
        now = time.time()
        # (half of them yours, never new; a single one from outside: shorter than the screen)
        y.db.executemany("INSERT INTO events (at, who, what, kind, subject, summary, attention) VALUES (?, ?, 'x', 'study', 'demo', ?, 0)",
                         [(now - 3000 * (60 - i), "outside" if i == 30 else "you" if i % 2 else "shipyard", f"event {i} of the log, a line of it on a phone") for i in range(60)])
        y.db.commit()
      finally:
        y.db.close()

  def place(self, pg):
    """How far the page is scrolled, where the choices are on the screen, how far they are scrolled sideways."""
    return pg.locator("#act-filt .chips").evaluate("e => [scrollY, e.getBoundingClientRect().top, e.scrollLeft].map(Math.round)")

  def tap_chip(self, pg, who):
    """A finger there, wherever that is (tap() would scroll)."""
    chip = pg.locator(f'[data-actwho="{who}"]')
    b = chip.bounding_box()
    pg.touchscreen.tap(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    expect(chip).to_have_attribute("aria-pressed", "true")

  def under_header(self, pg, by):
    pg.locator("#act-filt .chips").evaluate("(e, by) => scrollBy(0, e.getBoundingClientRect().top - document.querySelector('header').getBoundingClientRect().bottom - by)", by)
    pg.wait_for_timeout(100)

  def holding(self, pg):
    """Whether the log's answers are held back, set."""
    on, routes = [False], []
    pg.route("**/api/activity?*", lambda r: routes.append(r) if on[0] else r.continue_())

    def hold(yes):
      on[0] = yes
      while routes and not yes:
        routes.pop().continue_()
    return hold

  def test_by_whom(self):
    """While it loads (its answer held back) and once it is there; far fewer of them, and all again."""
    for size in SIZES:
      pg = self.phone("#/activity", size, "#act-log-body li")
      hold = self.holding(pg)
      for by in (4, 200):
        for who, n in (("outside", 1), ("you", 30), ("shipyard", 29), ("outside", 1), ("", 60)):
          with self.subTest(size=size, by=by, who=who):
            self.under_header(pg, by)
            was = self.place(pg)
            self.assertGreater(was[0], 0)
            hold(True)
            self.tap_chip(pg, who)
            expect(pg.locator("#act-log-body")).to_have_text("loading…")
            self.assertEqual(self.place(pg), was)
            hold(False)
            expect(pg.locator("#act-log-body li", has_text="of the log")).to_have_count(n)
            self.assertEqual(self.place(pg), was)
      self.assertNoPageErrors(pg)

  def test_of_what(self):
    """The same of one machine (next to nothing of it); the menu's Activity: all of it again, no room left below it."""
    pg = self.phone("#/activity", PORTRAIT, "#act-log-body li")
    self.under_header(pg, 60)
    was = self.place(pg)
    pg.locator("[data-actof]").select_option("machine:local")
    expect(pg.locator("#act-log-body .pulse, #act-log-body li:has-text('of the log')")).to_have_count(0)
    self.assertEqual(self.place(pg), was)
    room = "e => e.offsetHeight - e.lastElementChild.offsetTop - e.lastElementChild.offsetHeight + e.offsetTop"
    self.assertGreater(pg.locator("#act-log-body").evaluate(room), 300)
    pg.locator("#nav-activity").tap()
    expect(pg.locator("#act-log-body li", has_text="of the log")).to_have_count(60)
    self.assertLess(pg.locator("#act-log-body").evaluate(room), 40)

  def test_the_choices_scrolled(self):
    """More of them than the screen is wide (a larger text): those tapped stay in sight."""
    pg = self.phone("#/activity", (250, 740), "#act-log-body li")
    chips = pg.locator("#act-filt .chips")
    self.under_header(pg, 60)
    chips.evaluate("e => { e.scrollLeft = 999; }")
    was = self.place(pg)
    self.assertGreater(was[2], 20)
    self.tap_chip(pg, "outside")
    expect(pg.locator("#act-log-body li", has_text="of the log")).to_have_count(1)
    self.assertEqual(self.place(pg), was)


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
