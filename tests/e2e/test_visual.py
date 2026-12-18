"""How the page looks where it is easy to get wrong: paths shortened where they would be cut off (~ for the home
directory, '…/' and the last two parts of a long one; the full path in a title); the header on one line (the config
path cut to fit); a narrow window's list of studies (a short box above the study, the study chosen in its sight); class
names two rules share (the Builds subtitle no box, the heading's buttons not bold, the study flush with the list); a
time ago with the time itself in its title; what is disabled or counts 0 still readable,
and what deletes in red; the matrix's environments and variants broken only at '/'; the Builds bar in one size;
a study's builds as a badge where Build has nothing to do; the marks of the list of studies (an edge of one meaning each)."""

import shutil
import unittest

from tests.e2e.base import PageTest, expect, patched
from shipyard.common import ACTIVE


class PathsTest(PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    """demo2 a clone deeper down (its path ends as demo's does), demo3 one in the home directory."""
    for name, to in (("demo2", sb.tmp / "clones" / "x" / "demo"), ("demo3", sb.home / "src" / "demo")):
      shutil.copytree(sb.code, to)
      sb.write(f"codes/{name}.toml", f"""\
        [codes.{name}]
        path = "{to}"
        machines = ["local"]
        build_system = "cmake"
        """)
    cls.paths = {"demo": str(sb.code), "demo2": str(sb.tmp / "clones" / "x" / "demo"), "demo3": str(sb.home / "src" / "demo")}

  def test_home_in_the_state_and_config(self):
    self.assertEqual(self.sb.get("/api/state")["home"], str(self.sb.home))
    self.assertEqual(self.sb.get("/api/config")["home"], str(self.sb.home))

  def metas(self, pg, sel):  # [the title (of the link it is in, its second line: after the id), the text, it fits]
    return pg.eval_on_selector_all(sel, "els => els.map(e => [e.title || e.closest('a').title.split('\\n')[1], e.textContent.trim(), e.scrollWidth <= e.clientWidth + 1])")

  def test_config_list(self):
    """Opened directly (the home from /api/config): each code's path whole in the title, shortened to fit."""
    pg = self.open("#/config", wait='#cfg-list a.item[href="#/config/codes/demo3"]')
    got = {t: (text, fits) for t, text, fits in self.metas(pg, '#cfg-list a.item[href^="#/config/codes/"] .meta')}
    self.assertEqual(set(got), set(self.paths.values()))
    for title, (text, fits) in got.items():
      self.assertTrue(fits, f"cut off: {text}")
    self.assertNotEqual(got[self.paths["demo"]][0], got[self.paths["demo2"]][0])
    self.assertEqual(got[self.paths["demo2"]][0], "…/x/demo")
    self.assertEqual(got[self.paths["demo3"]][0], "~/src/demo")

  def test_matrix(self):
    pg = self.open("#/builds", wait="#matrix td.code .meta[title]")
    got = {t: text for t, text, _ in self.metas(pg, "#matrix td.code .meta[title]")}
    self.assertEqual(got.get(self.paths["demo2"]), "…/x/demo")
    self.assertEqual(got.get(self.paths["demo3"]), "~/src/demo")
    expect(pg.locator("#matrix th .host").first).to_have_text("this computer")  # (a machine without a host)


class CollisionsTest(PageTest):
  """A rule meant for one thing that styled another too."""
  viewport = {"width": 1280, "height": 900}

  def test_builds_heading(self):
    """The subtitle is text, not a config block's box; the buttons in the heading normal-sized, not its bold 15px."""
    pg = self.open("#/builds", wait="#v-builds h2 .hsub")
    st = pg.eval_on_selector("#v-builds h2 .hsub", "e => { const s = getComputedStyle(e); return [s.borderTopWidth, s.paddingTop]; }")
    self.assertEqual(st, ["0px", "0px"])
    self.assertLess(pg.eval_on_selector("#v-builds h2", "e => e.getBoundingClientRect().height"), 40)
    st = pg.eval_on_selector("#check-remotes", "e => { const s = getComputedStyle(e); return [s.fontSize, s.fontWeight]; }")
    self.assertEqual(st, ["13px", "400"])

  def top(self, pg, sel):
    return pg.eval_on_selector(sel, "e => e.getBoundingClientRect().top")

  def test_run_view_flush(self):
    """The study's panel starts where the list does (as the config editor does)."""
    pg = self.open("#/runs/demo/runs", wait="#run-view .detail h3")
    self.assertLessEqual(abs(pg.evaluate("document.querySelector('#run-view').firstElementChild.getBoundingClientRect().top")
                             - self.top(pg, "#run-list")), 1)
    pg = self.open("#/config/machines/local", wait="#cfg-editor .editor")
    self.assertLessEqual(abs(self.top(pg, "#cfg-editor .editor") - self.top(pg, "#cfg-list")), 1)


class HeaderTest(PageTest):
  """The header on one line: a long config path takes the room left and is cut, not a second line."""
  viewport = {"width": 1280, "height": 800}
  long = "/tmp/" + "x" * 140 + "/cfg/shipyard.toml"

  def long_path(self, pg):
    def answer(route):
      r = route.fetch()
      route.fulfill(response=r, json={**r.json(), "config_path": self.long})
    pg.route("**/api/state*", answer)

  def test_header_one_line(self):
    for h in ("#", "#/runs/demo", "#/config/machines/local"):
      with self.subTest(view=h):
        pg = self.open(h, wait="#cfg code", setup=self.long_path)
        expect(pg.locator("#cfg")).to_have_attribute("title", self.long)
        self.assertTrue(pg.locator("#cfg code").inner_text().startswith("/tmp/xxx"))
        self.assertLess(pg.evaluate("document.querySelector('header').offsetHeight"), 60)
        self.assertGreater(*pg.eval_on_selector("#cfg", "e => [e.scrollWidth, e.clientWidth]"))
        self.assertEqual(pg.eval_on_selector("#cfg", "e => getComputedStyle(e).textOverflow"), "ellipsis")

  def test_home_as_tilde(self):
    """Under the (server's) home: ~ for it."""
    home = self.sb.get("/api/state")["home"]
    def answer(route):
      r = route.fetch()
      route.fulfill(response=r, json={**r.json(), "config_path": home + "/.config/shipyard/shipyard.toml"})
    pg = self.open("#/config", wait="#cfg code", setup=lambda p: p.route("**/api/state*", answer))
    expect(pg.locator("#cfg code")).to_have_text("~/.config/shipyard/shipyard.toml")


class NarrowListTest(PageTest):
  """30 studies more than demo: a long list."""

  @classmethod
  def prepare(cls, sb):
    for i in range(1, 31):
      sb.add_study(f"s{i:02}")

  def at(self, w, h, hash_):
    self.viewport = {"width": w, "height": h}
    return self.open(hash_, wait="#run-list a.item.on")

  def rect(self, pg, sel):
    return pg.eval_on_selector(sel, "e => { const r = e.getBoundingClientRect(); return {top: r.top, bottom: r.bottom, left: r.left, right: r.right}; }")

  def test_narrow_list(self):
    pg = self.at(800, 900, "#/runs/demo/runs")
    self.assertLessEqual(pg.eval_on_selector("#run-list", "e => e.clientHeight"), 0.35 * 900 + 1)
    self.assertLess(self.rect(pg, "#run-view")["top"], 450)
    pg = self.at(800, 900, "#/runs/s30/runs")
    on, box = self.rect(pg, "#run-list a.item.on"), self.rect(pg, "#run-list")
    self.assertGreaterEqual(on["top"], box["top"])
    self.assertLessEqual(on["bottom"], box["bottom"])
    pg.evaluate("location.hash = '#/runs/s02/runs'")  # (another, out of the box's sight: the box scrolled to it, not the page)
    expect(pg.locator("#run-view h3")).to_have_text("s02")
    on, box = self.rect(pg, "#run-list a.item.on"), self.rect(pg, "#run-list")
    self.assertTrue(box["top"] <= on["top"] and on["bottom"] <= box["bottom"], (on, box))
    self.assertEqual(pg.evaluate("scrollY"), 0)

  def test_wide_two_columns(self):
    pg = self.at(1280, 900, "#/runs/demo/runs")
    self.assertGreaterEqual(self.rect(pg, "#run-view")["left"], self.rect(pg, "#run-list")["right"])


# every text node 'N[smhd] ago' (an <option>'s aside: it cannot hold a span): [its text, in a span.when with a year in
# its title, the HTML around it]
AGOS = """() => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), out = []; let n;
  while ((n = w.nextNode())) { const p = n.parentElement;
    if (!p || p.closest('option, script') || !/\\b\\d+[smhd] ago\\b/.test(n.nodeValue)) continue;
    out.push([n.nodeValue, p.matches('span.when[title]') && /\\d{4}/.test(p.title), p.parentElement.outerHTML.slice(0, 300)]); }
  return out; }"""


class AgoTitledTest(PageTest):
  """A time ago, wherever it is shown: the time itself in its title."""

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    ids = cls.sb.post("/api/build", {"builds": [{"code": "demo", "machine": "local%default", "variant": "default"}]})["ids"]
    for i in ids:
      cls.sb.wait_for(lambda i=i: cls.sb.get(f"/api/build/{i}")["state"] not in ACTIVE, 300, msg=f"build {i}")

  def agos(self, pg):
    got = pg.evaluate(AGOS)
    for text, titled, around in got:
      self.assertTrue(titled, f"{text!r} without the time: {around}")
    return got

  def test_builds(self):
    pg = self.open("#/builds", wait="#recent .when")
    self.assertTrue(self.agos(pg))  # (the Recent 'when' cell, the cell's 'build N · …')
    pg = self.open("#demo@local%25default", wait=".hist .when")
    self.assertTrue(self.agos(pg))
    expect(pg.locator(".detail > div.meta", has_text="took").locator(".when")).to_have_count(1)  # (the build's line)

  def test_study_builds(self):
    pg = self.open("#/runs/demo/builds", wait="#run-view .when")
    self.assertTrue(self.agos(pg))


# {opacity, style: the top border's, contrast: of its text on what is behind it (WCAG; the first background up from it
# that is not transparent), color, bg (that background), border, cursor} of an element
LOOK = """e => {
  const rgb = c => (c.match(/[\\d.]+/g) || []).map(Number), st = getComputedStyle(e);
  const lum = c => { const [r, g, b] = rgb(c).map(v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b; };
  let p = e, bg;
  do { bg = getComputedStyle(p).backgroundColor; p = p.parentElement; } while (p && rgb(bg)[3] === 0);
  const [a, b] = [lum(st.color), lum(bg)].sort((x, y) => y - x);
  return {opacity: st.opacity, style: st.borderTopStyle, contrast: (a + .05) / (b + .05), color: st.color, bg, border: st.borderTopColor, cursor: st.cursor}; }"""


class ControlsTest(PageTest):
  """Buttons and chips in both themes: what a look says (disabled, 0, it deletes) without making it hard to read."""

  @classmethod
  def prepare(cls, sb):
    """spare: a machine no code names (its Delete is not refused)."""
    sb.write("machines/spare.toml", f"""\
      [machines.spare]
      root = "{sb.tmp / "spare"}"
      """)

  def in_themes(self, pg, check):
    for theme in ("light", "dark"):
      pg.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)
      with self.subTest(view=pg.url, theme=theme):
        check()

  def look(self, pg, sel):
    return pg.locator(sel).first.evaluate(LOOK)

  def assertReadable(self, look):
    self.assertEqual(look["opacity"], "1")
    self.assertGreaterEqual(look["contrast"], 4.5)

  def test_disabled_readable(self):
    """A disabled button, one of no effect here (aria-disabled) and a chip that counts 0: on a dashed frame, not faded."""
    for h, sel in (("#/runs/demo/runs", "#run-view button:disabled:not(.busy)"), ("#/builds", "#mchips .chip.zero"),
                   ("#/config/machines/local", '#cfg-editor button[aria-disabled="true"]')):
      pg = self.open(h, wait=sel)
      def check():
        look = self.look(pg, sel)
        self.assertReadable(look)
        self.assertEqual(look["style"], "dashed")
        if "aria-" in sel:
          self.assertEqual(look["cursor"], "not-allowed")
      self.in_themes(pg, check)

  def test_disabled_keeps_its_marks(self):
    """The ✗ of a stage that cannot run now: in its red; a disabled primary button reads disabled too; a busy one not."""
    pg = self.open("#/builds", wait="#mchips .chip")
    pg.evaluate("""() => { const d = document.createElement('div'); d.id = 'probe'; document.querySelector('#v-builds').append(d);
      d.innerHTML = '<span class="stages"><button disabled>Install<span class="sm bad">✗</span></button></span>'
        + '<button class="primary" id="p-dis" disabled>Run</button><button class="primary busy" id="p-busy" disabled>Run</button><button class="primary" id="p-on">Run</button><i style="color: var(--err)"></i>'; }""")
    def check():
      mark = self.look(pg, "#probe .sm.bad")
      self.assertReadable(mark)
      self.assertEqual(mark["color"], self.look(pg, "#probe i")["color"])
      self.assertReadable(self.look(pg, "#probe .stages button"))
      self.assertReadable(self.look(pg, "#p-dis"))
      on, busy, dis = (self.look(pg, s) for s in ("#p-on", "#p-busy", "#p-dis"))
      self.assertEqual((busy["color"], busy["border"], busy["style"]), (on["color"], on["border"], "solid"))
      self.assertNotEqual((dis["color"], dis["border"]), (on["color"], on["border"]))
    self.in_themes(pg, check)

  def test_danger_buttons(self):
    """What deletes: its text in --err, filled with it where it deletes now (but for the disabled); Delete not beside Save."""
    err = "() => { const i = document.createElement('i'); i.style.color = 'var(--err)'; document.body.append(i); const c = getComputedStyle(i).color; i.remove(); return c; }"
    for h in ("#/config/machines/spare", "#/config/codes/demo"):
      pg = self.open(h, wait='#cfg-editor [data-cfg="save"]')
      dele = pg.locator('#cfg-editor [data-cfg="delete"]')
      def check():
        look = self.look(pg, '#cfg-editor [data-cfg="delete"]')
        self.assertEqual(look["color"], pg.evaluate(err))
        self.assertReadable(look)
      self.in_themes(pg, check)
      self.assertTrue(dele.evaluate("""e => { const s = document.querySelector('#cfg-editor [data-cfg="save"]');
        return !!(e.compareDocumentPosition(s) & Node.DOCUMENT_POSITION_FOLLOWING) && s.previousElementSibling !== e; }"""))
    pg = self.open("#/config/machines/local", wait='#cfg-editor [data-cfg="delete"][aria-disabled="true"]')  # (refused: muted)
    self.assertNotEqual(self.look(pg, '#cfg-editor [data-cfg="delete"]')["color"], pg.evaluate(err))
    pg = self.open("#/runs/demo/runs", wait='#run-view button.danger[data-run="delruns"]')
    pg.locator('[data-rtab="settings"]').click()
    for view in ("form", "toml", "history"):
      pg.locator(f'#run-view [data-stoml="{view}"]').click()
      expect(pg.locator("#run-view button.danger[data-sdelete]")).to_have_count(1)

  def test_clean_dialog(self):
    """Clean: red, and filled in its dialog."""
    self.build()
    pg = self.open("#demo@local%25default", wait='#detail .stages button.danger[data-do="clean"]:enabled')
    pg.locator('#detail [data-do="clean"]').click()
    def check():
      look = self.look(pg, 'dialog.ask button[value="ok"]')
      self.assertReadable(look)
      self.assertEqual(look["bg"], self.look(pg, '#detail [data-do="clean"]')["color"])
    self.in_themes(pg, check)
    pg.locator('dialog.ask button[value="no"]').click()


class EnvHeaderTest(PageTest):
  """A long environment and a variant with '/', at the matrix's columns and at its rows."""
  viewport = {"width": 1280, "height": 900}
  env = "mi300/prgenv-gnu/25.07-6.3.3:v12"
  variant = "feature/some-longer-thing/x"

  @classmethod
  def prepare(cls, sb):
    for f, t in (("machines/local.toml", f'[machines.local.envs."{cls.env}"]'), ("codes/demo.toml", f'[codes.demo.variants."{cls.variant}"]')):
      p = sb.config.parent / f
      p.write_text(p.read_text() + f"\n{t}\n")

  # [the parts' texts, the highest part / its line, the name's height / its line, whether its head is as wide as its column]
  LOOK = """a => { const line = e => parseFloat(getComputedStyle(e).lineHeight), h = e => e.getBoundingClientRect().height, ps = [...a.querySelectorAll('.ep')], c = a.closest('th, td');
    return [ps.map(p => p.textContent), Math.max(...ps.map(p => h(p) / line(p))), a.offsetHeight / line(a), c.scrollWidth <= c.clientWidth]; }"""

  def look(self, pg, name):
    a = pg.locator(f'#matrix :is(th.envh, td.leaf) a.focus[title*="{name}"]')
    expect(a).to_have_count(1)
    return a.evaluate(self.LOOK)

  def test_parts_whole(self):
    """Detailed: each part on one line; compact: the whole name on one, in full in its title. Either way round."""
    pg = self.open("#/builds", wait="#matrix th.envh")
    for rows in ("code", "machine"):
      pg.locator(f'[data-mrows="{rows}"]').click()
      for name, parts in ((self.env, ["%mi300/", "prgenv-gnu/", "25.07-6.3.3:v12"]), (self.variant, [":feature/", "some-longer-thing/", "x"])):
        with self.subTest(rows=rows, name=name):
          pg.locator('[data-mcompact="0"]').click()
          got = self.look(pg, name)
          self.assertEqual(got[0], parts)
          self.assertLessEqual(got[1], 1.6)
          self.assertTrue(got[3])
          pg.locator('[data-mcompact="1"]').click()
          got = self.look(pg, name)
          self.assertLessEqual(got[2], 1.6)
          self.assertTrue(got[3])

  def test_bar_one_size(self):
    """The chips, their labels, the toggles and the filter: 12px, all of the bar on one line."""
    pg = self.open("#/builds", wait="#mchips .chip")
    self.assertEqual(pg.evaluate("[...new Set([...document.querySelectorAll('.mbar .chip, .mbar .mflabel, .mbar .seg button, #mq')].map(e => getComputedStyle(e).fontSize))]"), ["12px"])
    self.assertLess(pg.eval_on_selector(".mbar", "e => e.offsetHeight"), 40)

  def test_filter_placeholder_whole(self):
    """What the filter takes, read to its end (the / key)."""
    pg = self.open("#/builds", wait="#mchips .chip")
    self.assertTrue(pg.eval_on_selector("#mq", """e => { const s = getComputedStyle(e), c = document.createElement('canvas').getContext('2d');
      c.font = `${getComputedStyle(e, '::placeholder').fontStyle} ${s.fontSize} ${s.fontFamily}`;
      return c.measureText(e.placeholder).width <= e.offsetWidth - 2 - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight); }"""), "the placeholder is cut off")

  def test_one_line_under_the_steps(self):
    """The step tabs' line of a machine's and a code's form, no second one of the step shown."""
    for h in ("#/config/machines/local", "#/config/codes/demo"):
      with self.subTest(h=h):
        pg = self.open(h, wait="#cfg-editor .csteps")
        self.assertEqual(pg.eval_on_selector("#cfg-editor .csteps", "e => getComputedStyle(e).borderBottomWidth"), "1px")
        self.assertEqual(pg.eval_on_selector_all("#cfg-editor [data-cpanel] > .step", "xs => [...new Set(xs.map(x => getComputedStyle(x).borderTopWidth))]"), ["0px"])


class StudyBuiltTest(PageTest):
  """Build in the bar of a study's tab Builds: a button while there is something to build, else a badge of how the builds
  are; none in its head."""
  row = "#run-view .cmdbar"

  def test_built(self):
    pg = self.open("#/runs/demo/builds", wait='#run-view button[data-run="build"]')
    build = pg.locator('button[data-run="build"]')
    expect(build).to_be_enabled()
    self.assertRegex(build.inner_text(), r"^Build \d+$")
    self.build("demo", "local%default")
    pg = self.open("#/runs/demo/builds", wait=f"{self.row} .badge.s-up-to-date")
    expect(pg.locator('button[data-run="build"]')).to_have_count(0)
    expect(pg.locator(f"{self.row} .badge.s-up-to-date")).to_have_text("✓ built")
    for tab in ("overview", "runs"):
      pg.locator(f'[data-rtab="{tab}"]').click()
      expect(pg.locator('#run-view .svhead :is([data-run="build"], .badge.s-up-to-date)')).to_have_count(0)

  def test_config_error_badge(self):
    def broken(d):
      for b in d["builds"]:
        b.update(state="error", reasons=["config error"])
    pg = self.open("#/runs/demo/builds", wait=f"{self.row} .badge.s-failed", setup=lambda pg: patched(pg, "**/api/study/demo*", broken))
    expect(pg.locator(f"{self.row} .badge.s-failed")).to_contain_text("with a config error")
    expect(pg.locator(f"{self.row} .badge.s-up-to-date")).to_have_count(0)


class StudyConfigErrorTest(PageTest):
  """A build the configuration makes no command of: its runs cannot run, the header says so (not 'built')."""

  @classmethod
  def prepare(cls, sb):
    p = sb.config.parent / "codes/demo.toml"
    p.write_text(p.read_text() + '\n[codes.demo.cmake.options]\nDEMO_X = "{nope}"\n')

  def test_said(self):
    self.assertIn("{nope}", self.sb.get("/api/study/demo")["builds"][0]["error"])
    pg = self.open("#/runs/demo/builds", wait="#run-view .cmdbar .badge.s-failed")
    expect(pg.locator("#run-view .cmdbar .badge.s-failed")).to_have_text("1 with a config error")
    self.assertIn("{nope}", pg.locator("#run-view .cmdbar .badge.s-failed").get_attribute("title"))
    expect(pg.locator('button[data-run="build"]')).to_have_count(0)


class StudyListMarksTest(PageTest):
  """demo with all its data and a failed run; long: a title too long for the list."""
  item = '#run-items a.item[href="#/runs/demo"]'

  @classmethod
  def prepare(cls, sb):
    sb.add_study("long")
    p = sb.studies / "long" / "study.toml"
    p.write_text(f'title = "{"A title that is " * 6}long"\n' + p.read_text())

  def at(self, hash_, done, wait=None, counts=None):
    counts = counts or {"completed": 2, "failed": 1}
    def setup(pg):
      patched(pg, "**/api/studies?*", lambda d: [s.update(done=done, counts=counts) for s in d["studies"]])
      patched(pg, "**/api/study/demo*", lambda d: d.update(counts=counts))
    return self.open(hash_, wait=wait or self.item, setup=setup)

  def shadow(self, pg, sel):
    return pg.eval_on_selector(sel, "e => getComputedStyle(e).boxShadow")

  def color(self, pg, var):
    return pg.evaluate("""v => { const e = document.body.appendChild(document.createElement('i')); e.style.color = `var(${v})`;
      const c = getComputedStyle(e).color; e.remove(); return c; }""", var)

  def test_counts_whole(self):
    """Many states: every count to be read in the list, on no more than four lines; two on one."""
    many = {"running": 5, "pending": 35, "completed": 17, "files missing": 12, "outdated": 17, "failed": 9, "new": 233, "gone": 12}
    for counts, lines in ((many, 4), ({"completed": 10, "gone": 12}, 1)):
      with self.subTest(counts=counts):
        pg = self.at("#/runs", False, counts=counts)
        chips = pg.locator(f"{self.item} .chips.counts .badge")
        expect(chips).to_have_count(len(counts))
        box, rs = pg.eval_on_selector(f"{self.item} > .meta", "x => x.getBoundingClientRect().toJSON()"), chips.evaluate_all("xs => xs.map(x => x.getBoundingClientRect().toJSON())")
        for r in rs:
          self.assertTrue(r["left"] >= box["left"] and r["right"] <= box["right"] and r["bottom"] <= box["bottom"], (r, box))
        self.assertLessEqual(box["height"], lines * 22)
    expect(chips.last).to_have_text("12 not in the study")
    self.assertIn("12 no longer in the study", chips.last.get_attribute("title"))

  def test_one_run(self):
    """A study of one run: '1 run' in its Overview."""
    pg = self.open("#/runs/demo", wait="#run-view .chips.counts", setup=lambda p: patched(p, "**/api/study/demo*", lambda d: d.update(runs=d["runs"][:1], repeats=1)))
    expect(pg.locator("#ov details.about > summary")).to_contain_text("· 1 run (1 repeat)")

  def test_done(self):
    """A ✓ after the title (in sight after a long one too), no edge; the edge is the chosen study's; failed runs muted."""
    pg = self.at("#/runs", True)
    self.assertEqual(self.shadow(pg, self.item), "none")
    expect(pg.locator(f"{self.item} .donemark")).to_have_text("✓")
    self.assertTrue(pg.evaluate("""() => { const a = document.querySelector('#run-items a.item[href="#/runs/long"]'), m = a.querySelector('.donemark'), t = a.querySelector('.tcut');
      return t.scrollWidth > t.clientWidth && m.getBoundingClientRect().right <= a.getBoundingClientRect().right && m.offsetWidth > 5; }"""))
    expect(pg.locator(f"{self.item} .quiet")).to_have_text("1 failed")
    pg = self.at("#/runs/demo/runs", True, wait="#run-view .chips.counts")
    self.assertIn(self.color(pg, "--accent"), self.shadow(pg, "#run-list a.item.on"))
    pg.evaluate("document.querySelector('#run-list a.item.on').classList.add('new')")  # (over: not seen yet)
    self.assertIn(self.color(pg, "--accent"), self.shadow(pg, "#run-list a.item.on"))
    expect(pg.locator("#run-view .chips.counts .badge.quiet")).to_have_text("1 failed")
    expect(pg.locator("#run-view .badge.donechip")).to_have_count(1)
    pg = self.open("#/config/codes/demo", wait="#cfg-list a.item.on")
    self.assertIn(self.color(pg, "--accent"), self.shadow(pg, "#cfg-list a.item.on"))

  def test_not_done(self):
    pg = self.at("#/runs/demo/runs", False, wait="#run-view .chips.counts")
    expect(pg.locator(".badge.quiet, .donemark, .donechip")).to_have_count(0)
    expect(pg.locator("#run-view .chips.counts .badge.s-failed")).to_have_text("1 failed")


if __name__ == "__main__":
  unittest.main()
