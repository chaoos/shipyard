"""A log as the page shows it (static/js/lib/log.js): a file of shipyard_capture without its marks, the times in a column as wide
in each line, as seconds or as the time of day, stderr's lines red; what is chosen holds for every log and is kept; on a phone
long lines wrapped, one line over the log, the choices in a sheet."""

import json
import re
import time

from tests.e2e import test_phone as phone
from tests.e2e import test_points_page as points
from tests.e2e.base import PageTest, expect

T0 = time.mktime((2025, 12, 17, 23, 59, 55, 0, 0, -1)) + .25  # (its step's start: just before midnight)
LONG = "a line far longer than a phone is wide, " * 6 + "its end"
LINES = [("0.500", "out", "setup done"), ("0.500", "err", "a warning of it"), ("7.250", "out", LONG), ("7.250", "out", "after it"), ("1307.125", "err", "error: at the end"), ("1307.130", "out", "bye")]
CLOCKS = ["23:59:55", "23:59:55", "00:00:02", "00:00:02", "00:21:42", "00:21:42"]
ON = re.compile(r"\bon\b")
# of each line: what is drawn as its time (None: hidden), where its text begins, how wide its time is
ROWS = """e => [...e.querySelectorAll('.ll')].map(l => { const t = l.querySelector('.ts'), s = getComputedStyle(t), r = document.createRange(), x = [...l.childNodes].pop();
  r.selectNodeContents(x); const c = getComputedStyle(t, '::before').content;
  return [s.display === 'none' || s.visibility === 'hidden' ? null : c.replaceAll('"', ''), Math.round(r.getClientRects()[0].left), Math.round(t.getBoundingClientRect().width)]; })"""


def prepare(cls, sb):
  points.PointTabTest.prepare.__func__(cls, sb)
  with sb.patched_env():
    y = sb.yard()
    try:
      d = y.attempt_local(y.study(points.NAME), y.one("SELECT * FROM attempts WHERE id=?", (cls.failed,)))
      (d / "run.out").write_text("".join(f"{t} {s}| {x}\n" for t, s, x in LINES))
      (d / "shipyard.capture").write_text("start\t1\t0.010\tb\tt\tperl\trun.out\nend\t1\t1307.2\t0\nstart\t2\t1307.3\tb\tt\tnoperl\tplain.out\n")
      (d / "plain.out").write_text("no perl here\n")
      (d / "shipyard.step").write_text(f"3 {T0} {T0 + 1308}\n")
    finally:
      y.db.close()


class LogViewTest(PageTest):
  viewport = {"width": 1300, "height": 900}
  prepare = classmethod(prepare)

  def log(self, setup=None):
    """The file, open in its attempt's view."""
    return self.opened(self.open("#/runs", setup=setup))

  def opened(self, pg):
    pg.goto(f"{self.url}/#/runs/{points.NAME}/point/local%25default/step=a_n=1?att={self.failed}")
    pg.locator(".attview [data-attpane='files']").click()
    pg.locator(".attview tr[data-attopen='run.out']").click()
    expect(pg.locator(".attview pre.log")).to_contain_text("setup done")
    return pg, pg.locator(".attview pre.log")

  def test_the_times_and_the_streams(self):
    pg, pre = self.log()
    lines, times = pre.locator(".ll"), pg.locator(".attview .logtime button")
    self.assertEqual(lines.all_text_contents(), [x for _, _, x in LINES])  # (no mark, no time in the text)
    red = pg.evaluate("() => { const p = document.createElement('p'); p.style.color = 'var(--err)'; document.body.append(p); const c = getComputedStyle(p).color; p.remove(); return c; }")
    self.assertEqual(lines.evaluate_all("(ls, red) => ls.map(l => getComputedStyle([...l.children].pop()).color === red && l.children.length === 2)", red), [s == "err" for _, s, _ in LINES])
    expect(times).to_have_text(["no time", "seconds", "clock"])
    expect(times.nth(1)).to_have_class(ON)  # (seconds, until chosen)
    rows = pre.evaluate(ROWS)
    self.assertEqual([t for t, _, _ in rows], [t for t, _, _ in LINES])
    self.assertEqual((len({x for _, x, _ in rows}), len({w for _, _, w in rows})), (1, 1))  # (a column)
    expect(pre.locator(".day").first).to_be_hidden()
    times.nth(2).click()
    expect(times.nth(2)).to_have_attribute("aria-pressed", "true")
    rows = pre.evaluate(ROWS)
    self.assertEqual([t for t, _, _ in rows], CLOCKS)
    self.assertEqual(len({x for _, x, _ in rows}), 1)
    self.assertEqual([re.findall(r"\b1[78]\b|\b2025\b", d) for d in pre.locator(".day").evaluate_all("ds => ds.filter(d => d.checkVisibility()).map(d => d.dataset.day)")], [["17", "2025"], ["18", "2025"]])
    self.assertEqual(lines.nth(4).locator(".ts").get_attribute("title"), "2025-12-18 00:21:42, 1307.125 s after the start")
    times.nth(0).click()
    self.assertEqual({t for t, _, _ in pre.evaluate(ROWS)}, {None})
    expect(pre.locator(".day").first).to_be_hidden()

  def test_what_is_chosen_is_kept(self):
    pg, pre = self.log()
    pg.locator(".attview [data-logtime=c]").click()
    pg.locator(".attview [data-logopt=wrap]").check()
    self.assertEqual(json.loads(pg.evaluate("localStorage.getItem('shipyard.logopts')")), {"time": "c", "wrap": True})
    pg.reload()
    pg, pre = self.opened(pg)
    expect(pre).to_have_class("log tC wrapped")
    pg.goto(f"{self.url}/#/config/settings")
    expect(pg.locator("#set-logs [data-logtime=c]")).to_have_class(ON)
    pg.locator("#set-logs [data-logtime=none]").click()
    pg, pre = self.opened(pg)
    expect(pre).to_have_class("log wrapped")

  def test_as_kept_before(self):
    """The choices of before (all three with the first one): timestamps off, a box ticked still hold, the others were not
    chosen."""
    for kept, cls in (({"ts": True, "ln": False, "wrap": False}, "log tS"), ({"ts": False, "ln": True, "wrap": False}, "log lnum"), ({"ts": True, "ln": False, "wrap": True}, "log tS wrapped")):
      with self.subTest(kept):
        pg, pre = self.log(lambda pg: pg.add_init_script(f"localStorage.setItem('shipyard.logopts', {json.dumps(json.dumps(kept))})"))
        expect(pre).to_have_class(cls)

  def test_long_lines(self):
    """Not wrapped: the time stays as the lines are scrolled sideways, nothing of them left of it. Wrapped: they go on beside it,
    no line between them; with the line numbers too."""
    pg, pre = self.log()
    self.assertTrue(pre.evaluate("e => e.scrollWidth > e.clientWidth"))
    at = "e => [e.getBoundingClientRect().left, e.querySelector('.ts').getBoundingClientRect().left].map(Math.round)"
    pre.evaluate("e => { e.scrollLeft = 9999; }")
    (box, left) = pre.evaluate(at)
    self.assertLess(left - box, 15)
    self.assertEqual(pre.locator(".ts").evaluate_all("(ts, x) => ts.filter(t => Math.round(t.getBoundingClientRect().left) !== x).length", left), 0)  # (of a short line too)
    self.assertTrue(pre.evaluate("e => { const t = e.querySelectorAll('.ts')[2].getBoundingClientRect(); return document.elementFromPoint(t.left + 5, t.top + 5).className.startsWith('ts'); }"))
    for ln in (False, True):
      with self.subTest(ln=ln):
        pg.locator(".attview [data-logopt=wrap]").check()
        pg.locator(".attview [data-logopt=ln]").set_checked(ln)
        self.assertFalse(pre.evaluate("e => e.scrollWidth > e.clientWidth"))
        self.assertEqual(len({x for _, x, _ in pre.evaluate(ROWS)}), 1)
        rects = pre.locator(".ll").nth(2).evaluate("l => { const r = document.createRange(); r.selectNodeContents([...l.childNodes].pop()); const at = {}; for (const x of r.getClientRects()) at[x.top] = Math.min(at[x.top] ?? 1e9, Math.round(x.left)); return Object.values(at); }")
        self.assertGreater(len(rects), 1)  # (each of its rows)
        self.assertEqual(len(set(rects)), 1, rects)
        tops = pre.locator(".ll").evaluate_all("ls => ls.map(l => { const r = l.getBoundingClientRect(); return [r.top, r.bottom]; })")
        for (_, b), (t, _) in zip(tops, tops[1:]):
          self.assertLess(abs(t - b), 2)
    pg.locator(".attview [data-logopt=wrap]").uncheck()
    self.assertTrue(pre.evaluate("e => e.scrollWidth > e.clientWidth"))

  def test_copied_as_text(self):
    """What is selected of it has the lines alone."""
    pg, pre = self.log()
    for wrap in (False, True):
      with self.subTest(wrap=wrap):
        pg.locator(".attview [data-logopt=wrap]").set_checked(wrap)
        got = pre.evaluate("e => { const r = document.createRange(); r.selectNodeContents(e); const s = getSelection(); s.removeAllRanges(); s.addRange(r); return s.toString(); }")
        self.assertEqual(got.strip("\n").split("\n"), [x for _, _, x in LINES])

  def test_a_log_without_times(self):
    pg, _ = self.log()
    pg.locator(".attview [data-attpane='stdout']").click()
    expect(pg.locator(".attview pre.log")).to_contain_text("hello out")
    expect(pg.locator(".attview pre.log")).to_have_class("log")
    expect(pg.locator(".attview .logtime")).to_have_attribute("title", "No times: this log has none")
    self.assertEqual(pg.locator(".attview .logtime button").evaluate_all("bs => bs.map(b => b.disabled)"), [True] * 3)
    expect(pg.locator(".attview .logbar")).to_be_hidden()  # (a phone's)

  def test_times_asked_for_and_not_written(self):
    """No perl on its node: said, not as of a log that never had any."""
    pg, _ = self.log()
    pg.locator(".attview [data-attpane='files']").click()
    pg.locator(".attview tr[data-attopen='plain.out']").click()
    expect(pg.locator(".attview pre.log")).to_contain_text("no perl here")
    expect(pg.locator(".attview .logtime")).to_have_attribute("title", re.compile("the step asked for them, but the perl of its node could not"))
    self.assertEqual(pg.locator(".attview .logtime button").evaluate_all("bs => bs.map(b => b.disabled)"), [True] * 3)


class PhoneLogViewTest(phone.PhoneBase):
  prepare = classmethod(prepare)

  def log(self, size=phone.PORTRAIT):
    pg = self.phone(f"#/runs/{points.NAME}/point/local%25default/step=a_n=1?att={self.failed}", size, ".attview")
    pg.locator(".attview [data-attpane='files']").tap()
    pg.locator(".attview tr[data-attopen='run.out']").tap()
    expect(pg.locator(".attview pre.log")).to_contain_text("setup done")
    return pg, pg.locator(".attview pre.log")

  def test_the_log_and_its_sheet(self):
    for size in (phone.PORTRAIT, phone.SMALL, phone.LANDSCAPE):
      with self.subTest(size=size):
        pg, pre = self.log(size)
        say, sheet = pg.locator(".attview .logbar .meta"), pg.locator("#logsheet")
        expect(pg.locator(".attview .logopts")).to_be_hidden()
        expect(say).to_have_text("seconds since the start · long lines wrapped")
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])
        self.assertFalse(pre.evaluate("e => e.scrollWidth > e.clientWidth"))
        rows = pre.evaluate(ROWS)
        self.assertEqual([t for t, _, _ in rows], ["0.500", None, "7.250", None, "1307.125", "1307.130"])  # (once: the next has the same)
        self.assertEqual(len({x for _, x, _ in rows}), 1)
        pg.locator(".attview [data-logview]").tap()
        expect(sheet).to_be_visible()
        small = "e => [...e.querySelectorAll('button, label')].filter(x => x.getBoundingClientRect().height < 35.5).map(x => x.textContent)"
        self.assertEqual(sheet.evaluate(small), [])
        self.assertEqual(sheet.locator("label.lrow").evaluate_all("ls => new Set(ls.map(l => l.getBoundingClientRect().width)).size"), 1)
        sheet.locator("[data-logtime=c]").tap()
        expect(sheet.locator("[data-logtime=c]")).to_have_attribute("aria-pressed", "true")
        self.assertEqual([t for t, _, _ in pre.evaluate(ROWS)], ["23:59:55", None, "00:00:02", None, "00:21:42", None])
        expect(say).to_have_text("clock time · long lines wrapped")
        sheet.locator("label.lrow", has_text="Wrap long lines").tap()
        expect(say).to_have_text("clock time · lines not wrapped")
        self.assertTrue(pre.evaluate("e => e.scrollWidth > e.clientWidth"))
        sheet.locator("label.lrow", has_text="Line numbers").tap()
        sheet.locator("[data-logtime=none]").tap()
        expect(say).to_have_text("no times · lines not wrapped · line numbers")
        sheet.locator("[data-lvclose]").tap()
        expect(sheet).to_have_count(0)
        expect(pg.locator(".attview [data-logview]")).to_be_focused()
        self.assertEqual(json.loads(pg.evaluate("localStorage.getItem('shipyard.logopts')")), {"time": "none", "wrap": False, "ln": True})
        self.assertNoPageErrors(pg)

  def test_times_asked_for_and_not_written(self):
    pg, _ = self.log()
    pg.locator(".attview [data-attpane='files']").tap()
    pg.locator(".attview tr[data-attopen='plain.out']").tap()
    expect(pg.locator(".attview .logbar .meta")).to_have_text("times not recorded · long lines wrapped")
    pg.locator(".attview [data-logview]").tap()
    expect(pg.locator("#logsheet .times")).to_contain_text("the step asked for them, but the perl of its node could not write them")

  def test_beside_the_sheet(self):
    pg, _ = self.log()
    pg.locator(".attview [data-logview]").tap()
    expect(pg.locator("#logsheet")).to_be_visible()
    pg.touchscreen.tap(20, 60)
    expect(pg.locator("#logsheet")).to_have_count(0)
