"""Every screen of the page on a phone (390x844, 360x740, 844x390): no wider than it, what stays as it scrolls not over a third
of it, what is pressed of a finger's size; and what is done there most, tapped to its end: Connect, Run…, Clean up…, Cancel,
Save of a machine, a plot (Open, Select range, Save of Settings: test_phone.py; a finger held: test_touch.py)."""

import re

from tests.e2e import test_phone as phone
from tests.e2e import test_points_page as points
from tests.e2e.base import expect

SIZES = (phone.PORTRAIT, phone.SMALL, phone.LANDSCAPE)
N, R = f"#/runs/{points.NAME}/", f"#/runs/{points.RES}/"
SCREENS = [("#/activity", "#v-activity h2"), ("#/builds", "#matrix td.cell"), ("#demo@local%25default", "#detail .detail"), ("#/runs", "#run-list a.item"), ("#/runs/+new", "#study-form"),
           (N + "overview", "#ov .ptbym"), (N + "points", "table.pgrid"), (N + "point/local%25default/step=a_n=1", "table.ptreps"), (N + "jobs", "table.jobs"), (N + "builds", "table.blist"),
           (N + "verify", "#run-view table"), (R + "process", "#pp-live [data-ppin]"), (R + "plot", "#pl"), (R + "results", "#run-view .wrap table.runs")]
SCREENS += [(N + "settings/" + s, f'#study-form [data-sftab="{s}"][aria-selected="true"]') for s in ("where", "varies", "repeats", "build", "files", "steps", "job", "preview", "outputs", "summary")]
SCREENS += [(N + "settings/where", w, f'[data-stoml="{s}"]') for s, w in (("toml", "#study-raw"), ("history", "#run-view .vhist"))]  # (tapped to: no address of their own)
SCREENS += [("#/runs/odd/settings/varies", "#study-form [data-ptbad]")]
SCREENS += [("#/config", "#cfg-list a.item"), ("#/config/cleanup", "#cfg-cleanup"), ("#/config/settings", "#set-hours")]
SCREENS += [(f"#/config/{x}{t}", "#cfg-editor h3") for x, ts in (("machines/local", ("/machine", "/envs", "/run", "/toml", "/test", "/history")), ("codes/demo", ("/code", "/build", "/by", "/variants", "/toml", "/history"))) for t in ts]
# (buttons, choices, chips, fields under 36 px high, ticks under 24; not what is of a text's size there: a word of it, a fold's mark)
SMALL = """() => [...document.querySelectorAll('main:not([hidden]) :is(button, a.btn, select, .chip, input), header button, dialog[open] :is(button, select, input)')].filter(e => {
  const r = e.getBoundingClientRect(), tick = ['checkbox', 'radio'].includes(e.type);
  return r.width && getComputedStyle(e).visibility !== 'hidden' && !e.matches('.lnk, .subtog, .tw, .ced *, [type=color]') && Math.min(r.height, tick ? r.width : 99) < (tick ? 23.5 : 35.5); }).map(e => e.outerHTML.slice(0, 120))"""


class PhoneScreensTest(phone.PhoneBase):
  @classmethod
  def prepare(cls, sb):
    points.PointsResultsTest.prepare.__func__(cls, sb)
    sb.add_study("odd", phone.ODD)
    ssh = sb.slow_ssh() / "ssh"  # (one that refuses at once)
    ssh.write_text(f'#!/bin/sh\n[ "$9" = -G ] && {{ echo "controlpath {ssh.parent}/none"; exit; }}\necho login >> "{ssh.parent}/calls"\necho "x@far.invalid: Permission denied (publickey)." >&2\nexit 255\n')
    sb.write("machines/far.toml", '[machines.far]\nhost = "far.invalid"\nroot = "/x"\n[machines.far.envs.default]\n')
    with sb.patched_env():
      y = sb.yard()
      try:
        y.x("INSERT OR REPLACE INTO settings (key, value) VALUES ('disconnected:far', '1')")
        b = y.x("INSERT INTO batches (study, kind, created) VALUES (?, 'collect', 2)", (points.NAME,))[0]
        cls.job = y.x("INSERT INTO jobs (study, target, batch, kind, state, job, shape, reason) VALUES (?, 'local%e3', ?, 'repeat', 'queued', '778', '[]', 'Priority')", (points.NAME, b))[0]
        for slug in ("step=a_n=3", "step=b_n=3"):
          sb.add_attempt(y, points.NAME, slug, 2, "queued", target="local%e3", batch=b, job=cls.job)
      finally:
        y.db.close()

  def assertScreen(self, pg, size):
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])
    self.scroll(pg, 300)
    self.assertLessEqual(pg.evaluate(phone.PINNED), size[1] / 3)
    self.assertEqual(pg.evaluate(SMALL), [])

  def test_every_screen(self):
    pg = self.phone("#/activity")
    for hash_, wait, *tap in SCREENS:
      pg.set_viewport_size({"width": SIZES[0][0], "height": SIZES[0][1]})
      pg.goto(f"{self.url}/{hash_}")
      for t in tap:
        pg.locator(t).first.tap()
      pg.locator(wait).first.wait_for()
      for size in SIZES:
        with self.subTest(hash=hash_, size=size):
          pg.set_viewport_size({"width": size[0], "height": size[1]})
          pg.wait_for_timeout(60)
          self.assertScreen(pg, size)

  def test_points_of_what_varies(self):
    """Its table goes on past the screen, in its own box; a point's problem, out of sight there, does not make its row high.
    Safari does not enlarge texts by itself there; a wide window's page says nothing of it."""
    adjust = "getComputedStyle(document.documentElement).webkitTextSizeAdjust"
    pg = self.phone("#/runs/odd/settings/varies", wait="#study-form [data-ptbad]")
    self.assertGreater(pg.locator(".ptscroll").evaluate("e => e.scrollWidth - e.clientWidth"), 0)
    self.assertLess(pg.locator(".ptable tr", has=pg.locator(".bad, td .meta")).first.bounding_box()["height"], 60)
    self.assertEqual(pg.evaluate(adjust), "100%")
    pg.set_viewport_size({"width": 1200, "height": 900})
    self.assertEqual(pg.evaluate(adjust), "auto")

  def test_connect(self):
    """A machine's button in the header, Connect in what it opens: it logs in, and why it could not is said there."""
    pg = self.phone("#/activity", phone.SMALL)
    pg.locator("#conns .conn", has_text="far").tap()
    pop = pg.locator("#pop .pop")
    go = pop.locator('[data-act="connect"]')
    self.assertInSight(go)
    expect(pop).not_to_contain_text("Permission denied")
    was = self.sb.logins()
    go.tap()
    expect(pop).to_contain_text("Permission denied")
    self.assertGreater(self.sb.logins(), was)
    self.assertInSight(pop)
    pop.locator("[data-close]").tap()
    expect(pop).to_have_count(0)

  def test_run_submitted(self):
    """Two repeats chosen, Run… to its plan, Run: submitted (its builds first), said so; then in Jobs."""
    pg = self.phone(N + "points", phone.SMALL, "table.pgrid")
    qs = pg.locator("table.pgrid tbody tr").last.locator("td.pc").last.locator(".q")
    qs.nth(0).tap()
    qs.nth(1).tap()
    pg.locator(".footbar [data-ptact='collect']").tap()
    d = pg.locator("dialog[open]")
    go = d.locator("[data-pcgo]")
    expect(go).to_have_text("Run 2")
    expect(d.locator("table.pfacts")).to_contain_text("2 repeats of 1 data point")
    self.assertEqual(pg.evaluate(SMALL), [])
    self.assertInSight(go)
    go.tap()
    expect(d.locator("h4")).to_have_text("Not verified")
    self.assertInSight(d.locator("button[value='verify']"))
    d.locator("button[value='anyway']").tap()
    expect(d).to_have_count(0)
    expect(pg.locator("#toasts .toast").first).to_contain_text(re.compile(r"Run #\d+: 2 attempts in \d job"))

  def test_clean_up(self):
    """Clean up… of the study: the attempts of repeats still to do ticked too, deleted."""
    pg = self.phone(R + "points", phone.LANDSCAPE, "table.pgrid")
    expect(pg.locator("table.pgrid .q.s-failed")).to_have_count(1)
    pg.locator(".svhead [data-ptact='clean']").tap()
    d = pg.locator("dialog[open]")
    d.locator("label", has=pg.locator("[data-clopen]")).tap()
    go = d.locator("[data-clgo]")
    expect(go).to_have_text("Clean up 1")
    self.assertInSight(go)
    go.tap()
    expect(d).to_have_count(0)
    expect(pg.locator("table.pgrid .q.s-failed")).to_have_count(0)

  def test_cancel(self):
    pg = self.phone(N + "jobs", wait="table.jobs")
    one = pg.locator(f"tr[data-job='{self.job}']")
    one.locator("[data-jcancel]").tap()
    expect(one).to_contain_text("2 cancelled")
    expect(one.locator("[data-jcancel]")).to_have_count(0)

  def test_a_machine_saved(self):
    pg = self.phone("#/config/machines/far/machine", wait="#cfg-editor [data-f='title']")
    pg.locator("#cfg-editor [data-f='title']").fill("Far away")
    pg.locator("#cfg-editor .ehead [data-cfg='save']").tap()
    expect(pg.locator("#conns .conn", has_text="Far away")).to_have_count(1)
    self.assertIn('title = "Far away"', (self.sb.cfg_dir / "machines" / "far.toml").read_text())
    expect(pg.locator("#cfg-unsaved")).to_be_hidden()

  def test_placeholders_folded(self):
    """Below the form, folded; open, it stays so as it is drawn anew; one tapped is written where the cursor is."""
    pg = self.phone(N + "settings/job", wait="#sf-phfold")
    fold = pg.locator("#sf-phfold")
    expect(fold).not_to_have_attribute("open", "")
    fold.locator("summary").first.tap()
    expect(fold).to_have_attribute("open", "")
    pg.locator('#study-form [data-s="sbatch"]').fill("--nodes=")
    expect(fold.locator("[data-ph='n']")).to_be_visible()
    fold.locator("[data-ph='n']").tap()
    expect(pg.locator('#study-form [data-s="sbatch"]')).to_have_value("--nodes={n}")
    expect(fold).to_have_attribute("open", "")

  def test_plot(self):
    """As wide as the screen, its texts of their own size, none cut off; its settings folded below it; a point tapped: its
    runs, in sight. In a wide window: as it was, the settings above it."""
    pg = self.phone(R + "plot", wait="#pl")
    pg.locator("#pl select[data-pladd]").select_option(index=1)
    card = pg.locator(".plotcard").first
    fold = card.locator("details.plotset")
    expect(fold).not_to_have_attribute("open", "")
    fold.locator("summary").first.tap()
    card.locator('[data-pk="x"]').select_option("n")
    card.locator('[data-py="0"]').select_option("t")
    expect(fold).to_have_attribute("open", "")
    fig = card.locator(".plotfig > svg")
    for size in SIZES:
      with self.subTest(size=size):
        pg.set_viewport_size({"width": size[0], "height": size[1]})
        pg.wait_for_function("w => (s => Math.abs(s.getBoundingClientRect().width - w) < 24 && Math.abs(s.viewBox.baseVal.width - s.getBoundingClientRect().width) < 4)(document.querySelector('.plotfig > svg'))", arg=size[0])
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])
        self.assertEqual(fig.evaluate("""s => { const f = s.getBoundingClientRect(), k = f.width / s.viewBox.baseVal.width; return [...s.querySelectorAll('text')].filter(t => { const r = t.getBoundingClientRect();
          return r.left < f.left - 1 || r.right > f.right + 1 || k * t.getAttribute('font-size') < 10; }).map(t => t.textContent); }"""), [])
        self.assertLess(fig.bounding_box()["y"], fold.bounding_box()["y"])
    card.locator("[data-pt]").first.evaluate("e => e.scrollIntoView({block: 'center'})")
    b = card.locator("[data-pt]").first.bounding_box()
    pg.touchscreen.tap(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    expect(card.locator(".plotpick")).to_contain_text(re.compile(r"at n = 1: \d run"))
    self.assertInSight(card.locator(".plotpick b"))
    pg.set_viewport_size({"width": 1200, "height": 900})
    expect(card.locator("details.plotset")).to_have_count(0)
    self.assertGreater(fig.bounding_box()["y"], card.locator('[data-pk="x"]').bounding_box()["y"])
