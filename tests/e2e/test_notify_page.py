"""Desktop notifications (the browser's Notification stubbed, its notes in window.notes): asked for in Activity's head (the
browser's permission in the click, then a toggle; denied, not a secure context: said); once per news of the kinds chosen, not again in
another tab; never of what you did; more than three in one; a click opens what it is about; off: none, nor what came meanwhile once it is on
again; a hidden tab with its counts once a minute. What was there when the page came is no news. (What is news: unit/test_push.py.)"""

import re
import time

from tests.e2e.base import PageTest, expect, page_modules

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

  def told(self, pg):
    """The page has begun to tell: the server said to it what the newest is."""
    for _ in range(40):
      page_modules(pg)
      with pg.expect_response("**/api/state?**") as r:
        pg.evaluate("shipyard.refreshSoon()")
      if "news" in r.value.json():
        return pg.wait_for_timeout(200)
      pg.wait_for_timeout(200)
    self.fail("not begun")

  def notes(self, pg, n):
    """Its notes, once there are n (the server looks every 3 s)."""
    pg.wait_for_function("n => window.notes.length >= n", arg=n, timeout=15000)
    pg.wait_for_timeout(300)
    got = pg.evaluate(NOTES)
    self.assertEqual(len(got), n, got)
    return got

  def said(self, eid):
    """The news of this event is written down (no page has to say it)."""
    self.sb.wait_for(lambda: self.y.q("SELECT 1 FROM news WHERE tag=?", (f"shipyard-event-{eid}",)), timeout=15, every=.2)

  def shipyard(self, what="batch_done", summary="#2 done: 2 ✓, 1 failed (exit 15)", refs=None, who="shipyard", kind="study", subject="demo"):
    eid = self.y.event(what, kind, subject, summary, refs or ({"batch": self.batch} if what == "batch_done" else {}), who=who)
    self.addCleanup(self.y.x, "DELETE FROM events WHERE id=?", (eid,))
    return eid

  def test_another_tab_not_again(self):
    ctx = self.browser.new_context(viewport=self.viewport)
    self.addCleanup(ctx.close)
    one, two = self.page(ctx=ctx), self.page(ctx=ctx)
    self.told(one)
    two.route("**/api/news?**", lambda r: (two.wait_for_timeout(1000), r.continue_()))  # (asked at once, answered later)
    self.told(two)
    self.said(self.shipyard("build_done", "build 7 on local done", {"builds": [7]}, kind="code", subject="demo"))
    self.notes(one, 1)
    self.state(two)
    two.wait_for_timeout(1500)
    self.assertEqual((len(one.evaluate(NOTES)), len(two.evaluate(NOTES))), (1, 0))

  def test_two_tabs_apart(self):
    """The other tab said more while this one's question was under way: not again; what is newer than all it said is said, that tab closed."""
    pg = self.page()
    self.told(pg)
    page_modules(pg)
    at = self.y.q("SELECT coalesce(MAX(id), 0) AS n FROM news")[0]["n"]
    said = pg.evaluate("""async at => {
      const real = window.fetch, notes = () => window.notes.length, wait = ms => new Promise(r => setTimeout(r, ms)), out = [];
      let upto = at + 1, during = () => { };
      window.fetch = async (u, o) => { if (!String(u).includes('/api/news')) return real(u, o);
        const since = +new URL(u, location).searchParams.get('since'); during(); during = () => { };
        const ids = []; for (let i = since + 1; i <= upto; i++) ids.push(i);
        return new Response(JSON.stringify({notes: ids.map(i => ({title: 'n', body: String(i), tag: 't' + i, href: ''})), upto}), {headers: {'Content-Type': 'application/json'}}); };
      const check = async n => { shipyard.notifyCheck({news: n}); await wait(50); out.push(window.notes.map(x => x.body - at).join()); };
      during = () => localStorage.setItem('shipyard.notified', at + 2);  // (the other: 1 and 2)
      await check(at + 1);
      upto = at + 2; await check(at + 2);
      upto = at + 3; await check(at + 3);
      localStorage.setItem('shipyard.notified', at + 4);  // (said there; 5 since)
      upto = at + 5; await check(at + 4);
      localStorage.setItem('shipyard.notified', at + 900);  // (of a database of before)
      upto = at + 6; await check(at + 6);
      window.fetch = real;
      return out; }""", at)
    self.assertEqual(said, ["", "", "3", "3,5", "3,5,6"])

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

  def test_what_is_said(self):
    """A Run done: once, a click opens it; what you did, and what ended before the page came: not; four at once: one."""
    before = self.shipyard("build_failed", "build 1 on local failed", {"builds": [1]}, kind="code")
    time.sleep(3.5)  # (another test's page may be told still: looked at by then)
    pg = self.page()
    self.told(pg)
    self.shipyard("run", "Run", who="you")
    a = self.shipyard()
    self.assertEqual(self.notes(pg, 1), [["study demo", "#2 done: 2 ✓, 1 failed (exit 15)", f"shipyard-event-{a}"]])
    self.assertLess(before, a)
    pg.evaluate("window.notes[0].onclick()")
    expect(pg).to_have_url(re.compile(r"#/runs/demo/jobs$"))  # (that Run, among its jobs)
    self.y.lock.acquire()
    try:  # (all of them at one look)
      with self.y.db:
        self.y.db.executemany("INSERT INTO events (at, who, what, kind, subject, summary, attention) VALUES (1e9, 'shipyard', ?, 'code', 'demo', ?, 0)",
                              [("build_done", "a"), ("build_done", "b"), ("build_done", "c"), ("build_failed", "d")])
    finally:
      self.y.lock.release()
    self.addCleanup(self.y.x, "DELETE FROM events WHERE at=1e9")
    self.assertEqual(self.notes(pg, 2)[1][:2], ["shipyard", "3 builds done, 1 build failed"])

  def test_which(self):
    """Chosen in Settings: a job's end said, a build done not; as they were once back to the defaults. The switch there is Activity's."""
    pg = self.page()
    self.told(pg)
    pg.locator("#act-notify a").click()
    box = lambda kind: pg.locator(f"#cfg-settings [data-kind={kind}]")
    expect(box("build_done")).to_be_checked()
    expect(box("job_failed")).not_to_be_checked()
    box("build_done").uncheck()
    box("job_failed").check()
    self.assertEqual(pg.evaluate("JSON.parse(localStorage.getItem('shipyard.notify.kinds'))"), {"build_done": False, "job_failed": True})
    self.said(self.shipyard("build_done", "build 7 on local done", {"builds": [7]}, kind="code", subject="demo"))
    uid = self.y.x("INSERT INTO jobs (study, target, batch, job, state) VALUES ('demo', 'local', 3, '4711', 'running')")[0]
    self.addCleanup(self.y.x, "DELETE FROM jobs WHERE id=?", (uid,))
    self.y.x("UPDATE jobs SET state='timeout' WHERE id=?", (uid,))
    self.assertEqual(self.notes(pg, 1), [["study demo", "job 4711 of #3 on local timeout", pg.evaluate("window.notes[0].tag")]])
    self.assertRegex(pg.evaluate("window.notes[0].tag"), rf"^shipyard-job-{uid}-\d+$")
    pg.evaluate("window.notes[0].onclick()")  # (a click: that very job)
    expect(pg.locator(f"#run-view tr.jfocus[data-job='{uid}']")).to_be_in_viewport()
    pg.go_back()
    pg.locator("[data-kinds-reset]").click()
    expect(box("build_done")).to_be_checked()
    expect(pg.locator("[data-kinds-reset]")).to_be_disabled()
    pg.locator("[data-notify-try]").click()
    self.assertEqual(pg.evaluate(NOTES)[-1][2], "shipyard-on")
    pg.locator("#cfg-settings [data-notify]").uncheck()
    expect(pg.locator("[data-notify-try]")).to_have_count(0)
    self.assertFalse(pg.evaluate("document.querySelector('#act-notify input').checked"))

  def test_off_and_on(self):
    """What came while it was off is no news once it is on again."""
    pg = self.page()
    self.told(pg)
    box = pg.locator("#act-notify [data-notify]")
    box.uncheck()
    self.state(pg)
    self.said(self.shipyard())
    self.state(pg)
    pg.wait_for_timeout(100)
    page_modules(pg)
    pg.route("**/api/state?**", lambda r: r.fulfill(response=(a := r.fetch()), json={k: v for k, v in a.json().items() if k != "news"}))  # (begun anew at the server: not said yet)
    box.check()
    self.state(pg)
    pg.unroute_all()
    self.told(pg)
    a = self.shipyard("build_done", "build 8 on local done", {"builds": [8]}, kind="code")
    self.assertEqual([n[2] for n in self.notes(pg, 1)], [f"shipyard-event-{a}"])

  def test_hidden_tab(self):
    """In the background: with its counts, once a minute."""
    pg = self.page(setup=lambda p: p.clock.install())
    self.told(pg)
    pg.evaluate(HIDE, True)
    pg.wait_for_timeout(100)
    a = self.shipyard()
    self.said(a)
    pg.clock.fast_forward(20000)
    pg.wait_for_timeout(300)
    self.assertEqual(pg.evaluate(NOTES), [])  # (not yet)
    with pg.expect_response("**/api/news?**"):
      pg.clock.fast_forward(60000)
    pg.wait_for_timeout(300)
    self.assertEqual([n[2] for n in pg.evaluate(NOTES)], [f"shipyard-event-{a}"])
