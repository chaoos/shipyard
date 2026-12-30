"""The page as an app (web_app.py, js/homeapp.js, css/phone.css [data-app]): opened by the icon of a Home Screen (navigator.standalone,
said here by the test), its tabs at the bottom, what is there when the computer cannot be reached; a tab of a browser as it was."""

import json
import re
import urllib.request

from tests.e2e import test_builds_page as builds
from tests.e2e import test_phone as phone
from tests.e2e import test_points_page as points
from tests.e2e.base import expect, page_modules

APP = "Object.defineProperty(navigator, 'standalone', {value: true});"
TABS = {"activity": "Activity", "builds": "Builds", "run": "Runs", "config": "Configuration"}
BOX = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map(Math.round); }"


class AppBase(phone.PhoneBase):
  @classmethod
  def prepare(cls, sb):
    points.PointsGridTest.prepare.__func__(cls, sb)

  def home(self, hash_="#/activity", size=phone.PORTRAIT, wait="#act-log-body", script=APP):
    pg = self.phone(hash_, size, wait, lambda pg: script and pg.add_init_script(script))
    page_modules(pg)
    return pg

  def nav(self, pg):
    return pg.locator("header nav")


class AppTabsTest(AppBase):
  def test_tabs_at_the_bottom(self):
    """Each a finger's size, all four in sight, on the lowest line of the screen; one opens its view; the page ends above them."""
    for size in (phone.PORTRAIT, phone.SMALL, (375, 667)):
      with self.subTest(size=size):
        pg = self.home(size=size)
        self.assertEqual(self.nav(pg).evaluate(BOX), [0, size[1] - 50, size[0], size[1]])
        self.assertLess(pg.locator("header").bounding_box()["height"], 50)
        for view, label in TABS.items():
          a = pg.locator(f"#nav-{view}")
          b = a.bounding_box()
          self.assertGreaterEqual(min(b["width"], b["height"]), 48)
          expect(a.locator(".nic")).to_be_visible()
          self.assertTrue(a.evaluate("e => e.scrollWidth <= e.clientWidth"), f"{label}: cut off")
          a.tap()
          expect(pg.locator(f"#v-{view}")).to_be_visible()
          self.assertEqual(a.get_attribute("aria-current"), "page")
        pg.locator("#nav-builds").tap()
        pg.wait_for_selector("#matrix td.cell")
        self.scroll(pg, 100000)
        self.assertLessEqual(pg.evaluate("document.querySelector('#v-builds').lastElementChild.getBoundingClientRect().bottom"), size[1] - 50)
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), size[0])

  def test_what_is_under_way(self):
    """The numbers beside the signs: within their tab, a tap on them opens it."""
    pg = self.home(size=phone.SMALL)
    pg.route("**/api/state*", lambda r: self.numbers(r))
    expect(pg.locator("#nav-attn")).to_have_text("12", timeout=20000)  # (with the page's next look at the state)
    expect(pg.locator("#nact-builds .run")).to_be_visible()
    for el, tab in (("#nav-attn", "#nav-activity"), ("#nact-builds", "#nav-builds")):
      x0, y0, x1, y1 = pg.locator(el).evaluate(BOX)
      a = pg.locator(tab).evaluate(BOX)
      self.assertTrue(a[0] <= x0 < x1 <= a[2] and a[1] <= y0 < y1 <= a[3], (el, x0, y0, x1, y1, a))
    x0, y0, x1, y1 = pg.locator("#nact-builds").evaluate(BOX)
    at = [(x0 + x1) / 2, (y0 + y1) / 2]
    pg.wait_for_function("at => document.elementFromPoint(...at)?.closest('#nav-builds')", arg=at)  # (the tab, not the number; none takes a tap in its first 0.4 s: tabsback in css/phone.css)
    pg.touchscreen.tap(*at)
    expect(pg.locator("#v-builds")).to_be_visible()

  def numbers(self, route):
    r = route.fetch()
    j = r.json()
    j["attention"] = {**j.get("attention", {}), "n": 12}
    j["activity"] = {**j.get("activity", {}), "builds": {"running": 12, "queued": 3}}
    route.fulfill(response=r, json=j)

  def test_save_and_the_commands(self):
    """Save above the tabs; changes not saved, and commands on what is chosen: in their place, till saved, reverted, ended."""
    pg = self.home(f"#/runs/{points.NAME}/settings", wait="#study-form")
    save, nav, h = pg.locator(".shead [data-ssave]"), self.nav(pg), phone.PORTRAIT[1]
    expect(nav).to_be_visible()
    self.assertLessEqual(save.evaluate(BOX)[3], h - 50)
    f = pg.locator("#study-form :is(textarea, input:not([type]), input[type=text]):visible").first
    was = f.input_value()
    f.fill(was + "x")
    expect(nav).to_be_hidden()
    self.assertGreater(save.evaluate(BOX)[3], h - 10)
    pg.locator(".shead [data-srevert]").tap()
    expect(nav).to_be_visible()
    pg.goto(self.url + f"/#/runs/{points.NAME}/points")
    pg.wait_for_selector("table.pgrid .q[data-sq]")
    pg.locator("table.pgrid .q[data-sq]").nth(1).tap()
    bar = pg.locator(".cmdbar.footbar")
    expect(bar).to_be_visible()
    expect(nav).to_be_hidden()
    self.assertEqual(bar.evaluate(BOX)[3], h)
    bar.locator(".fend button").last.tap()
    expect(nav).to_be_visible()
    pg.goto(self.url + "/#/config/codes/demo")
    pg.wait_for_selector("#cfg-editor .editor")
    expect(nav).to_be_visible()
    self.assertLessEqual(pg.locator(".ehead [data-cfg=save]").evaluate(BOX)[3], h - 50)

  def test_no_notifications_offered(self):
    """Those of a tab in the background (notify.js) are none here: not offered, nor told how to allow them; in a browser they are."""
    for script, there in ((APP, False), (None, True)):
      with self.subTest(script=script):
        el = self.home(script=script).locator("#act-notify")
        (expect(el).to_be_visible if there else expect(el).to_be_hidden)()

  def test_landscape(self):
    """The menu in the header's one line, as in a browser."""
    for size in (phone.LANDSCAPE, (667, 375)):
      with self.subTest(size=size):
        pg = self.home(size=size)
        self.assertLess(self.nav(pg).evaluate(BOX)[3], 50)

  def test_links_stay_in_it(self):
    """No other tab to open: a link of the page's own opens in place, those to a log's text are not there."""
    pg = self.home("#/builds", wait="#matrix td.cell")
    pg.evaluate("document.querySelector('#v-builds').insertAdjacentHTML('afterbegin', '<a id=lk target=_blank href=\"#/config\">x</a>')")
    pg.locator("#lk").tap()
    expect(pg.locator("#v-config")).to_be_visible()
    self.assertEqual(len(pg.context.pages), 1)
    b = builds.wait_build(self.sb, builds.queue(self.sb, "demo"))["id"]
    pg.goto(self.url + f"/#/build/{b}")
    row = pg.locator("#detail .logfile")
    expect(row).to_contain_text(f"shipyard log {b}")
    expect(row.locator("a[target=_blank]")).to_have_count(0)

  def test_a_link_asks_first(self):
    """The build view from a study's settings, in place of the form (its tip says so): changes not saved are asked about."""
    pg = self.home(f"#/runs/{points.NAME}/settings", wait="#study-form")
    f = pg.locator("#study-form :is(textarea, input:not([type]), input[type=text]):visible").first
    was = f.input_value()
    f.fill(was + "x")
    pg.locator("#study-form [role=tab][data-sftab=build]").tap()
    a = pg.locator("#study-form a", has_text="build view").first
    expect(a).to_be_visible()
    self.assertIn("in place of this form", a.get_attribute("title"))
    self.assertNotIn("↗", a.text_content())
    said = []
    pg.once("dialog", lambda d: (said.append(d.message), d.dismiss()))
    a.tap()
    expect(pg.locator("#study-form")).to_be_visible()
    self.assertEqual(len(said), 1)
    pg.once("dialog", lambda d: d.accept())
    a.tap()
    expect(pg.locator("#v-builds")).to_be_visible()
    self.assertEqual(len(pg.context.pages), 1)

  def test_a_download_is_handed_over(self):
    """As an iPhone's app: a file made here and one of the server's to the phone's sheet, the page left as it is; the tap too long
    ago: another; refused by the server: why; a kind of file the sheet does not take: as in a browser."""
    share = APP + """window.shared = []; window.refuse = 0; window.takes = true;
      navigator.canShare = d => takes && !!d.files.length;
      navigator.share = async d => { if (refuse-- > 0) throw new DOMException('late', 'NotAllowedError'); shared.push([d.files[0].name, d.files[0].type, await d.files[0].text()]); };"""
    pg = self.home(script=share)
    link = """([href, name]) => { document.querySelector('#dl')?.remove();
      document.querySelector('#v-activity').insertAdjacentHTML('afterbegin', '<a id=dl download style="display:block;padding:20px">x</a>');
      const a = document.querySelector('#dl'); a.href = href || URL.createObjectURL(new Blob(['a,b'], {type: 'text/csv'})); a.download = name; }"""
    files = lambda n: (pg.wait_for_function("n => shared.length === n", arg=n), pg.evaluate("shared"))[1]
    pg.evaluate(link, [None, "p.csv"])
    pg.locator("#dl").tap()
    self.assertEqual(files(1)[0], ["p.csv", "text/csv", "a,b"])
    pg.route("**/api/study/x/download/results.csv", lambda r: r.fulfill(body="n,t", headers={"Content-Type": "text/csv; charset=utf-8", "Content-Disposition": "attachment; filename=\"x-results.csv\"; filename*=UTF-8''x-results.csv"}))
    pg.evaluate("refuse = 1")
    pg.evaluate(link, ["/api/study/x/download/results.csv", ""])
    pg.locator("#dl").tap()
    toast = pg.locator(".toast", has_text="x-results.csv is ready")
    toast.locator(".tact").tap()
    self.assertEqual(files(2)[1], ["x-results.csv", "text/csv", "n,t"])
    asked = []
    pg.route("**/api/study/slow/download/results.csv", lambda r: asked.append(r))
    pg.evaluate(link, ["/api/study/slow/download/results.csv", ""])
    for _ in range(2):  # (tapped again while it comes: got once)
      pg.locator("#dl").tap()
    expect(pg.locator(".toast", has_text="Getting the file")).to_be_visible()
    self.assertEqual(len(asked), 1)
    asked[0].fulfill(body="s", headers={"Content-Type": "text/csv"})
    self.assertEqual(files(3)[2][2], "s")
    pg.evaluate(link, ["/api/study/none/download/results.csv", ""])
    pg.locator("#dl").tap()
    expect(pg.locator(".toast.err")).to_contain_text("Not downloaded: ")
    pg.evaluate("takes = false")
    pg.evaluate(link, [None, "p.py"])
    with pg.expect_download() as d:
      pg.locator("#dl").tap()
    self.assertEqual(d.value.suggested_filename, "p.py")
    self.assertTrue(pg.url.endswith("#/activity"))

  def test_edges_of_the_screen(self):
    """A phone with a notch and a line at the bottom: what can be read and pressed is within them, held upright and sideways."""
    for size, edges in ((phone.PORTRAIT, {"top": 47, "bottom": 34}), (phone.LANDSCAPE, {"left": 59, "right": 59, "bottom": 21})):
      with self.subTest(size=size):
        pg = self.home("#/builds", size, "#matrix td.cell")
        pg.context.new_cdp_session(pg).send("Emulation.setSafeAreaInsetsOverride", {"insets": edges})
        pg.wait_for_timeout(100)
        e = {"top": 0, "left": 0, "right": 0, "bottom": 0, **edges}
        inside = lambda b, what: self.assertTrue(b[0] >= e["left"] and b[1] >= e["top"] and b[2] <= size[0] - e["right"] and b[3] <= size[1] - e["bottom"], (what, b))
        for view in TABS:
          inside(pg.locator(f"#nav-{view}").evaluate(BOX), view) if size == phone.LANDSCAPE else self.assertLessEqual(pg.locator(f"#nav-{view} .nic").evaluate(BOX)[3], size[1] - 34)
        self.assertGreaterEqual(pg.locator("#theme").evaluate(BOX)[1], e["top"])
        pg.evaluate("document.querySelector('.mwrap table').style.height = '3000px'; scrollTo(0, 900)")  # (the machines' names stay below the header)
        pg.wait_for_timeout(200)
        self.assertAlmostEqual(pg.locator("#matrix thead").evaluate(BOX)[1], pg.locator("header").evaluate(BOX)[3], delta=1.5)
        pg.evaluate("""() => { const d = document.createElement('dialog'); d.id = 'dt'; d.innerHTML = '<form><h4>T</h4><div class="row"><button type="button" id="dq">OK</button><button type="button" id="dr" style="margin-left:auto">No</button></div></form>'; document.body.append(d); d.showModal(); }""")
        for s in ("#dt h4", "#dq", "#dr"):
          inside(pg.locator(s).evaluate(BOX), s)
        pg.evaluate("document.querySelector('#dt').remove()")
        pg.goto(self.url + "/#/config/codes/demo")
        pg.wait_for_selector("#cfg-editor .editor")
        inside(pg.locator(".ehead [data-cfg=save]").evaluate(BOX), "Save")

  def test_the_tabs_back(self):
    """Where Revert was, once they are back: a second tap there opens none of them."""
    pg = self.home(f"#/runs/{points.NAME}/settings", wait="#study-form")
    pg.evaluate("""() => { const nav = document.querySelector('header nav'); nav.style.display = 'none'; document.body.offsetTop; nav.style.display = ''; }""")
    at = "() => { const r = document.querySelector('#nav-activity').getBoundingClientRect(); return document.elementFromPoint(r.left + 20, r.top + 20).tagName; }"
    self.assertEqual(pg.evaluate(at), "NAV")
    pg.wait_for_function(at.replace("tagName", "closest('a')?.id") )

  def test_its_bar(self):
    """The phone's own bar above in the header's colour, in the theme shown."""
    pg = self.home()
    colour = "[document.querySelector('meta[name=theme-color]').content, getComputedStyle(document.querySelector('header')).backgroundColor]"
    seen = set()
    for _ in range(3):
      bar, head = pg.evaluate(colour)
      self.assertEqual(bar, head)
      seen.add(bar)
      pg.locator("#theme").tap()
    self.assertEqual(len(seen), 2)
    self.assertIn("viewport-fit=cover", pg.locator("meta[name=viewport]").get_attribute("content"))

  def test_a_browser_as_it_was(self):
    pg = self.home(script=None)
    self.assertLess(self.nav(pg).evaluate(BOX)[1], 60)
    expect(pg.locator("#nav-activity .nic")).to_be_hidden()
    expect(pg.locator("meta[name=theme-color]")).to_have_count(0)
    self.assertNotIn("viewport-fit", pg.locator("meta[name=viewport]").get_attribute("content"))
    pg.wait_for_timeout(300)
    self.assertEqual(pg.evaluate("async () => (await navigator.serviceWorker.getRegistrations()).length"), 0)


class AppAwayTest(AppBase):
  def worker(self, pg):
    pg.evaluate("async () => { await navigator.serviceWorker.ready; if (!navigator.serviceWorker.controller) await new Promise(f => navigator.serviceWorker.oncontrollerchange = f); }")

  def test_no_answer(self):
    """Opened with the computer out of reach: shipyard's own page, where it was once it answers, by itself."""
    pg = self.home("#/builds", wait="#matrix td.cell")
    self.worker(pg)
    pg.context.set_offline(True)
    pg.reload()
    expect(pg.locator("h1")).to_have_text("Cannot reach shipyard")
    expect(pg.locator("#why")).to_contain_text("Is Tailscale switched on")
    pg.locator("#again").tap()
    expect(pg.locator("#say")).to_contain_text("No answer yet")
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), phone.PORTRAIT[0])
    pg.context.set_offline(False)
    pg.wait_for_selector("#matrix td.cell")
    self.assertTrue(pg.url.endswith("#/builds"))

  def test_a_tap_while_it_asks(self):
    """The computer asleep (no answer at all, not refused): a tap is seen, though the page is asking by itself; in the theme chosen."""
    pg = self.home("#/builds", wait="#matrix td.cell")
    self.worker(pg)
    pg.evaluate("localStorage.setItem('shipyard.theme', 'dark')")
    held = []
    pg.context.route("**/icon.png", lambda r: held.append(r) if r.request.resource_type == "fetch" else r.continue_())
    pg.context.set_offline(True)
    pg.reload()
    expect(pg.locator("h1")).to_have_text("Cannot reach shipyard")
    self.assertEqual(pg.evaluate("[getComputedStyle(document.body).backgroundColor, document.querySelector('meta[name=theme-color]').content]"), ["rgb(22, 22, 24)"] * 2)
    pg.wait_for_function("asking")
    expect(pg.locator("#say")).to_contain_text("by itself")
    pg.locator("#again").tap()
    expect(pg.locator("#say")).to_have_text("Trying…")
    expect(pg.locator("#say")).to_contain_text("No answer yet", timeout=10000)
    expect(pg.locator("#again")).to_be_enabled()

  def test_a_server_not_there(self):
    """Tailscale's 502 for a server that does not run: said so; what is no page of its (a log, a download) goes past the worker."""
    cx = self.browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    self.addCleanup(cx.close)
    cx.add_init_script(APP)
    pg = cx.new_page()
    pg.goto(self.url + "/#/activity")
    pg.wait_for_selector("html[data-ready]", state="attached")
    self.worker(pg)
    cx.route(re.compile(r"^http://[^/]+/$"), lambda r: r.fulfill(status=502, body="Bad Gateway"))
    pg.reload()
    expect(pg.locator("h1")).to_have_text("Cannot reach shipyard")
    expect(pg.locator("#why")).to_contain_text("shipyard is not running on it")
    cx.unroute_all()
    cx.route(re.compile(r"^http://[^/]+/(icon\.png)?$"), lambda r: r.fulfill(status=403, json={"error": "Forbidden host"}))
    expect(pg.locator("#why")).to_contain_text("refuses this address")
    pg.reload()
    expect(pg.locator("#why")).to_contain_text("refuses this address")
    cx.unroute_all()
    pg.wait_for_selector("html[data-ready]", state="attached")
    r = pg.goto(self.url + "/api/study/demo/download/none.csv")
    self.assertFalse(r.from_service_worker)
    self.assertGreaterEqual(r.status, 400)


class AppFilesTest(AppBase):
  def get(self, path):
    with urllib.request.urlopen(self.url + path, timeout=30) as r:
      return r.headers, r.read()

  def test_what_the_phone_reads(self):
    """The manifest and its icons: as large as they say, without a hole; the worker; named in the page."""
    h, data = self.get("/manifest.webmanifest")
    m = json.loads(data)
    self.assertEqual((h.get_content_type(), m["display"], m["start_url"], m["name"]), ("application/manifest+json", "standalone", "/", "Shipyard"))
    for i in m["icons"]:
      png = self.get(i["src"])[1]
      size = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
      self.assertEqual((f"{size[0]}x{size[1]}", png[:4], png[25]), (i["sizes"], b"\x89PNG", 2))  # (2: colours without transparency)
    page = self.get("/")[1].decode()
    self.assertIn('rel="manifest" href="/manifest.webmanifest"', page)
    for href in re.findall(r'rel="(?:apple-touch-icon|manifest)" href="([^"]+)"', page):
      self.assertTrue(self.get(href)[1])
    h, js = self.get("/sw.js")
    self.assertEqual((h.get_content_type(), h["Cache-Control"]), ("application/javascript", "no-cache"))
    with self.assertRaises(urllib.error.HTTPError) as e:
      self.get("/app-icon-7.png")
    self.assertEqual(e.exception.code, 404)
    e.exception.close()
