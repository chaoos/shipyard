"""Desktop notifications (the browser's Notification stubbed, its notes in window.notes): asked for in Activity's head (the
browser's permission in the click, then a toggle; denied, not a secure context: said); once per event of a Try or Run done,
a build done or failed, not again in another tab; never of what you did; more than three in one; a click opens what it is
about; off: none; something new in Needs attention (not what such an event said, not of what you did); a hidden tab with its
counts once a minute. What was there when the page came is no news."""

import re

from tests.e2e.base import PageTest, expect, page_modules, patched

STUB = """(() => {
  window.notes = [];
  class N { constructor(title, o) { Object.assign(this, o, {title}); window.notes.push(this); } close() { this.closed = true; } }
  N.permission = localStorage.getItem('test.perm') || 'default';
  N.requestPermission = async () => (N.permission = localStorage.getItem('test.answer') || 'granted');
  window.Notification = N;
})();"""
NOTES = "() => window.notes.map(n => [n.title, n.body, n.tag])"
HIDE = """on => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => on});
  document.dispatchEvent(new Event('visibilitychange')); }"""


def item(key, kind, study="demo", text="3 runs pending for over a day"):
  return {"item": key, "sig": "1", "kind": kind, "title": "demo", "text": text, "at": None, "red": False, "dismissed": False,
          "of": {"study": [study], "machine": [], "code": []}, "href": f"#/runs/{study}", "acts": [], "cmd": ""}


class NotifyTest(PageTest):
  @classmethod
  def prepare(cls, sb):
    cls.y = sb.yard()
    cls.batch = cls.y.x("INSERT INTO batches (study, kind, created) VALUES ('demo', 'try', 1)")[0]
    cls.y.event("batch_done", "study", "demo", "#1 done: 1 ✓", {"batch": 1}, who="shipyard")  # (before the page: no news)

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    super().tearDownClass()

  def page(self, perm="granted", on=True, secure=True, setup=None, ctx=None):
    """Activity with the stub: the browser's permission perm, notifications on in this browser or not."""
    pre = f"localStorage.setItem('test.perm', {perm!r}); localStorage.setItem('shipyard.notify', {'1' if on else '0'!r});"
    init = pre + STUB + ("" if secure else "Object.defineProperty(window, 'isSecureContext', {get: () => false});")

    def first(p):
      p.add_init_script(init)
      if setup:
        setup(p)
    if ctx is None:
      return self.open_start(setup=first)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(f"pageerror: {e}"))
    self.pages.append(pg)
    first(pg)
    pg.goto(self.url + "/")
    pg.wait_for_selector("html[data-ready]", state="attached")
    return pg

  def state(self, pg):
    """The state asked for now, as a poll does: its notifications checked."""
    page_modules(pg)
    with pg.expect_response("**/api/state?**"):
      pg.evaluate("shipyard.refreshSoon()")
    pg.wait_for_timeout(400)

  def shipyard(self, what="batch_done", summary="#2 done: 2 ✓, 1 failed (exit 15)", refs=None, who="shipyard", kind="study", subject="demo"):
    eid = self.y.event(what, kind, subject, summary, refs or ({"batch": self.batch} if what == "batch_done" else {}), who=who)
    self.addCleanup(self.y.x, "DELETE FROM events WHERE id=?", (eid,))
    return eid

  def test_once_not_yours_grouped_click(self):
    pg = self.page()
    expect(pg.locator("#act-notify input[data-notify]")).to_be_checked()
    self.state(pg)
    self.assertEqual(pg.evaluate(NOTES), [])  # (what was there: no news)
    self.shipyard("run", "Run… → #3: 1 run", {"batch": 3}, who="you")  # (yours: never)
    a = self.shipyard()
    self.state(pg)
    self.assertEqual(pg.evaluate(NOTES), [["study demo", "#2 done: 2 ✓, 1 failed (exit 15)", f"shipyard-event-{a}"]])
    self.state(pg)
    self.assertEqual(len(pg.evaluate(NOTES)), 1)  # (once)
    # a click: this tab, the Try or Run's runs
    pg.evaluate("window.notes[0].onclick()")
    expect(pg).to_have_url(re.compile(rf"#/runs/demo/runs\?batch={self.batch}$"))
    # more than three at once: one, to Activity
    for i in range(4):
      self.shipyard("build_done", f"build {i} on local done", {"builds": [100 + i]}, kind="code")
    self.shipyard("build_failed", "build 104 on local failed", {"builds": [104]}, kind="code")
    self.state(pg)
    notes = pg.evaluate(NOTES)
    self.assertEqual(len(notes), 2)
    self.assertEqual(notes[1][:2], ["shipyard", "4 builds done, 1 failed"])
    pg.evaluate("window.notes[1].onclick()")
    expect(pg.locator("#v-activity")).to_be_visible()
    # off: none
    pg.locator("#act-notify input[data-notify]").uncheck()
    self.assertEqual(pg.evaluate("localStorage.getItem('shipyard.notify')"), "0")
    self.shipyard("build_failed", "build 105 on local failed", {"builds": [105]}, kind="code")
    self.state(pg)
    self.assertEqual(len(pg.evaluate(NOTES)), 2)
    # on again: what came meanwhile is no news
    pg.locator("#act-notify input[data-notify]").check()
    self.state(pg)
    self.assertEqual(len(pg.evaluate(NOTES)), 2)
    self.assertNoPageErrors(pg)

  def test_another_tab_not_again(self):
    ctx = self.browser.new_context(viewport=self.viewport)
    self.addCleanup(ctx.close)
    one, two = self.page(ctx=ctx), self.page(ctx=ctx)
    self.state(one)
    self.state(two)
    self.shipyard("build_done", "build 7 on local done", {"builds": [7]}, kind="code")
    self.state(one)
    self.state(two)
    self.assertEqual((len(one.evaluate(NOTES)), len(two.evaluate(NOTES))), (1, 0))

  def test_asked_for(self):
    """Not asked yet: a button, the browser asked in its click; denied: said, where to allow it; not a secure context: said."""
    pg = self.page("default", on=False)
    b = pg.locator("#act-notify button[data-notify]")
    expect(b).to_have_text("Notify me on this computer")
    b.click()
    expect(pg.locator("#act-notify input[data-notify]")).to_be_checked()
    self.assertEqual(pg.evaluate("localStorage.getItem('shipyard.notify')"), "1")
    no = self.page("default", on=False, setup=lambda p: p.add_init_script("localStorage.setItem('test.answer', 'denied')"))
    no.locator("#act-notify button[data-notify]").click()
    expect(no.locator("#act-notify")).to_contain_text("blocked for this page")
    self.assertEqual(no.evaluate("localStorage.getItem('shipyard.notify')"), "0")
    http = self.page(secure=False)
    expect(http.locator("#act-notify")).to_contain_text("the browser allows them on localhost or https only")
    expect(http.locator("#act-notify")).to_contain_text("ssh -L")
    expect(http.locator("#act-notify [data-notify]")).to_have_count(0)
    self.shipyard()
    self.state(http)
    self.assertEqual(http.evaluate(NOTES), [])

  def test_needs_attention(self):
    """A new item: said; one of a Try, Run or build (its event says it): not; one of a study you just did something to: not."""
    now = {"stamp": "a", "items": [item("stuck:1", "stuck")]}

    def setup(p):
      patched(p, "**/api/state?*", lambda d: d["attention"].update(stamp=now["stamp"], n=len(now["items"])))
      p.route("**/api/attention*", lambda r: r.fulfill(json={"items": now["items"], "dismissed": 0, "unknown": [], "stamp": now["stamp"]}))
    pg = self.page(setup=setup)
    self.state(pg)
    now.update(stamp="b", items=[*now["items"], item("verify:demo", "verify", text="Verify, where runs wait: local (failed)"), item("batch:9", "failed")])
    self.state(pg)
    self.assertEqual(pg.evaluate(NOTES), [["demo", "Verify, where runs wait: local (failed)", "shipyard-verify:demo"]])
    pg.evaluate("window.notes[0].onclick()")
    expect(pg).to_have_url(re.compile(r"#/runs/demo$"))
    # yours: a save of the study, then its runs outdated
    self.shipyard("save", "saved (v2)", {}, who="you")
    now.update(stamp="c", items=[*now["items"], item("outdated:demo", "outdated", text="2 outdated data points")])
    self.state(pg)
    self.assertEqual(len(pg.evaluate(NOTES)), 1)

  def test_hidden_tab(self):
    """In the background: with its counts, once a minute."""
    pg = self.page(setup=lambda p: p.clock.install())
    self.state(pg)
    pg.evaluate(HIDE, True)
    pg.wait_for_timeout(100)
    a = self.shipyard()
    pg.clock.fast_forward(20000)
    pg.wait_for_timeout(300)
    self.assertEqual(pg.evaluate(NOTES), [])  # (not yet)
    with pg.expect_response("**/api/activity?**"):
      pg.clock.fast_forward(60000)
    pg.wait_for_timeout(300)
    self.assertEqual([n[2] for n in pg.evaluate(NOTES)], [f"shipyard-event-{a}"])
