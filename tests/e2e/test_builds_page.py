"""The builds matrix: a cell of code@machine, its Update button, its detail (the log by phase, the stages, the
history), #/build/ID, a failing build shown as failed with its error, and a cell opened brought into sight."""

import json
import os
import re
import signal
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from tests.e2e.base import PageTest, expect, page_modules, patched
from tests.support import git
from shipyard.common import ACTIVE

CELL = 'td.cell[data-code="{code}"][data-machine="local%default"][data-variant="default"]'
ON = re.compile(r"\bon\b")

BROKEN_CMAKE = """\
cmake_minimum_required(VERSION 3.16)
project(broken CXX)
add_executable(broken main.cpp)
install(TARGETS broken)
"""
BROKEN_MAIN = "int main() { return this_is_not_defined; }\n"

# a build that waits (its build step: a script that writes its pid, then sleeps) until it is cancelled
SLOW_CMAKE = """\
cmake_minimum_required(VERSION 3.16)
project(slow NONE)
add_custom_target(wait ALL COMMAND sh {script})
"""


def cell(pg, code="demo"):
  return pg.locator(CELL.format(code=code))


def wait_build(sb, bid, timeout=180):
  """The build once it has ended (through the API)."""
  return sb.wait_for(lambda: (b := sb.get(f"/api/build/{bid}"))["state"] not in ACTIVE and b, timeout, msg=f"build {bid}")


def queue(sb, code):
  return sb.post("/api/build", {"builds": [{"code": code, "machine": "local%default"}], "deps": True})["ids"][0]


def pane(pg, name):
  return pg.locator(f'#detail .segs [data-pane="{name}"]')


def drop_errors(pg, status):
  """The browser's 'Failed to load resource' lines of this status (the expected ones) out of pg.errors; the rest."""
  pg.errors[:] = [e for e in pg.errors if not re.fullmatch(rf"console: Failed to load resource: .*\b{status}\b.*", e)]
  return pg.errors


def alive(pid):
  """The process runs (not gone, not a zombie)."""
  try:
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
  except (OSError, IndexError):
    return False


def kill_sleep(pid):
  """Stop the slow build's sleep if it is still there (only it: its command line checked)."""
  try:
    if alive(pid) and b"sleep" in Path(f"/proc/{pid}/cmdline").read_bytes():
      os.kill(pid, signal.SIGKILL)
  except OSError:
    pass


def git_code(sb, name, files, **toml):
  """A code NAME (CMake) in a git repository of its own under the sandbox."""
  d = sb.tmp / name
  d.mkdir()
  for f, text in files.items():
    (d / f).write_text(text)
  git("init", "-q", "-b", "main", cwd=d)
  git("add", "-A", cwd=d)
  git("commit", "-q", "-m", name, cwd=d)
  sb.write(f"codes/{name}.toml", f"""\
    [codes.{name}]
    path = "{d}"
    machines = ["local"]
    build_system = "cmake"
    """)
  return d


class NeverBuiltCellTest(PageTest):
  """A cell nothing was built in yet: what it shows, and its detail."""
  study = False

  def test_cell_never_built_with_update(self):
    pg = self.open("")
    c = cell(pg)
    expect(c.locator(".badge")).to_have_text("never built")
    btn = c.locator("button[data-build]")
    expect(btn).to_be_enabled()
    plan = self.sb.get("/api/state")["rows"][0]["cells"]["local%default"]["plan"]
    self.assertEqual(btn.get_attribute("title"), f"Update: {plan}")  # (says what an update would do)
    expect(c.locator(".cellerr")).to_have_count(0)
    expect(pg.locator("#recent tr[data-id]")).to_have_count(0)
    expect(pg.locator("#recent")).to_contain_text("No builds yet.")  # (no builds: said so, not just the header)

  def test_toolbar_disabled_before_state(self):
    """Before /api/matrix: Update all stale and Check remotes off, the matrix 'loading the builds…'. After it: still off (nothing
    stale; the demo builds from no remote), Check remotes saying why."""
    held = []
    pg = self.open("", setup=lambda p: p.route("**/api/matrix*", lambda r: held.append(r)))
    self.assertTrue(held)
    expect(pg.locator("#build-stale")).to_be_disabled()
    expect(pg.locator("#check-remotes")).to_be_disabled()
    expect(pg.locator("#matrix")).to_contain_text("loading the builds…")
    pg.keyboard.press("/")  # (the filter typed into meanwhile: no error; drawn with the state)
    pg.keyboard.type("demo")
    expect(pg.locator("#matrix")).to_contain_text("loading the builds…")
    for r in held:
      r.continue_()
    pg.unroute("**/api/matrix*")  # (a request held meanwhile: let through)
    expect(cell(pg)).to_be_visible()
    expect(pg.locator("#build-stale")).to_be_disabled()
    expect(pg.locator("#check-remotes")).to_be_disabled()
    expect(pg.locator("#check-remotes")).to_have_attribute("title", re.compile(r"^No code builds from a branch or tag"))
    expect(pg.locator("#mfirst")).to_be_hidden()
    expect(pg.locator("#mq")).to_have_value("demo")

  def test_cell_closed_before_state(self):
    """A cell's route opened and closed (Escape) before /api/matrix: no error; the matrix once it is there."""
    held = []
    pg = self.open("#demo@local%25default", setup=lambda p: p.route("**/api/matrix*", lambda r: held.append(r)))
    self.assertTrue(held)
    expect(pg.locator("#detail h3")).to_be_visible()
    pg.keyboard.press("Escape")
    expect(pg.locator("#detail h3")).to_have_count(0)
    for r in held:
      r.continue_()
    pg.unroute("**/api/matrix*")
    expect(cell(pg)).to_be_visible()

  def test_click_cell_opens_detail(self):
    pg = self.open("")
    cell(pg).locator(".badge").click()
    d = pg.locator("#detail .detail")
    expect(d.locator("h3")).to_have_accessible_name("demo@local%default")
    expect(d).to_contain_text("Never built.")
    expect(d.locator(".hist")).to_have_text("none")
    expect(cell(pg)).to_have_class(re.compile(r"\bsel\b"))
    expect(d.locator('[data-do="update"]')).to_be_enabled()
    self.assertEqual(pg.evaluate("location.hash"), "#demo@local%25default")

  def test_click_shows_header_while_loading(self):
    """A click answers at once: the header, the buttons as the matrix has them and 'loading the log…' while /api/cell is
    under way."""
    pg = self.open("")
    held = []
    pg.route("**/api/cell*", lambda r: held.append(r))
    cell(pg).locator(".badge").click()
    d = pg.locator("#detail .detail")
    expect(d.locator("h3")).to_have_accessible_name("demo@local%default")
    expect(d.locator(".pulse").first).to_contain_text("loading the log…")
    expect(d.locator('[data-do="update"]')).to_be_enabled()
    expect(d).not_to_contain_text("Never built.")
    self.assertTrue(held)
    for r in held:
      r.continue_()
    pg.unroute("**/api/cell*")  # (a request held meanwhile: let through)
    expect(d).to_contain_text("Never built.")
    expect(d.locator('[data-do="update"]')).to_be_enabled()

  def test_click_asks_no_instances_of_a_cell_without(self):
    """The cell has no study builds (the matrix says so): no /api/instances along with /api/cell."""
    pg = self.open("")
    asked = []
    pg.on("request", lambda r: asked.append(urllib.parse.urlparse(r.url).path))
    with pg.expect_response(lambda r: "/api/cell?" in r.url):
      cell(pg).locator(".badge").click()
    expect(pg.locator("#detail .detail")).to_contain_text("Never built.")
    self.assertIn("/api/cell", asked)
    self.assertNotIn("/api/instances", asked)

  REMOTE = {"kind": "branch", "branch": "main", "remote": "origin", "ref": "main", "local": "main", "builds_changes": "tracked",
            "remote_sha": "f" * 40, "changed": 0, "untracked": 0}

  def open_with_remote(self, **remote):
    """The cell's page, the answer of /api/cell with this state of the clone against its remote (the demo has none)."""
    def cell_of(route):
      d = route.fetch().json()
      d["remote"] = {**self.REMOTE, "checked": time.time(), **remote}
      route.fulfill(json=d)
    pg = self.open("#demo@local%25default", setup=lambda p: p.route("**/api/cell?**", cell_of))
    expect(pg.locator("#detail .remote")).to_be_visible()
    return pg

  @staticmethod
  def commits(n, what="commit"):
    return [{"sha": f"{i:08x}", "subject": f"{what} {i}", "author": "me", "time": time.time() - 60 * i} for i in range(n)]

  def test_long_commit_lists_folded(self):
    """More than 5 commits not pushed, or on the remote only: folded, how many in the line; at most 30 come, how many
    are left out below them. Opened: still open once the detail is drawn anew."""
    pg = self.open_with_remote(ahead=52, not_pushed=self.commits(30), behind=7, on_remote=self.commits(7, "theirs"))
    folds = pg.locator("#detail details.rfold")
    expect(folds).to_have_count(2)
    down, up = folds.nth(0), folds.nth(1)
    expect(pg.locator("#detail details.rfold[open]")).to_have_count(0)
    expect(up.locator("summary")).to_have_text("↑ 52 not pushed (built here, but on no remote)")
    expect(down.locator("summary")).to_have_text("↓ 7 on origin, not in what is built from")
    expect(pg.locator("#detail")).to_contain_text("diverged: git pull --rebase")  # (what to do: in sight)
    expect(up.locator(".rlist")).to_be_hidden()
    up.locator("summary").click()
    expect(up.locator(".rlist .mono")).to_have_count(30)
    expect(up.locator(".rlist")).to_contain_text("… and 22 more (git log origin/main..main in the clone)")
    expect(down).not_to_contain_text("more")
    up.locator(".rlist").evaluate("e => { e.scrollTop = 100; e.dataset.old = '1'; }")
    pg.locator("#detail [data-tab]:not(.on)").first.click()
    expect(up.locator(".rlist:not([data-old])")).to_have_count(1)  # (drawn anew)
    expect(up).to_have_attribute("open", "")
    expect(down).not_to_have_attribute("open", "")
    self.assertEqual(up.locator(".rlist").evaluate("e => e.scrollTop"), 100)

  def test_short_commit_lists_as_they_are(self):
    pg = self.open_with_remote(ahead=4, not_pushed=self.commits(4))
    expect(pg.locator("#detail .rlist .mono")).to_have_count(4)
    expect(pg.locator("#detail")).to_contain_text("↑ 4 not pushed (built here, but on no remote)")
    expect(pg.locator("#detail details.rfold")).to_have_count(0)
    expect(pg.locator("#detail .rlist")).not_to_contain_text("more")

  def test_cell_hash_opens_detail_and_close_clears_it(self):
    pg = self.open("#demo@local%25default")
    d = pg.locator("#detail .detail")
    expect(d.locator("h3")).to_have_accessible_name("demo@local%default")
    expect(cell(pg)).to_have_class(re.compile(r"\bsel\b"))
    close = pg.locator("#detail").get_by_role("button", name="Close", exact=True)
    expect(close).to_have_text("")  # (an icon, named)
    expect(close.locator("svg.nic-x")).to_be_visible()
    close.click()
    expect(pg.locator("#detail")).to_be_empty()
    expect(cell(pg)).not_to_have_class(re.compile(r"\bsel\b"))
    self.assertEqual(pg.evaluate("location.hash"), "#/builds")

  def assertScript(self, pre, text):
    """The script view shows this script, line by line (once it has it)."""
    want = [l for l in text.splitlines() if l.strip()]
    expect(pre).to_contain_text(want[-1])
    self.assertEqual([l for l in pre.inner_text().splitlines() if l.strip()], want)

  def test_script_tabs_show_next_build(self):
    """Never built: the script tabs show what the next build would run (the cmake commands of the code)."""
    pg = self.open("#demo@local%25default")
    d = pg.locator("#detail .detail")
    expect(d.locator("h3")).to_be_visible()
    pre = d.locator("pre[data-scriptv]")
    preview = self.sb.get("/api/cell?" + urllib.parse.urlencode(
      {"code": "demo", "machine": "local%default", "variant": "default"}))["preview"]
    d.locator('.tabs [data-tab="build"]').click()
    expect(d.locator('.tabs [data-tab="build"]')).to_have_class(ON)
    self.assertScript(pre, preview["build_sh"])  # (the script of the next build, as the server makes it)
    expect(pre).to_contain_text("cmake --build")
    expect(pre).to_contain_text(str(self.sb.root / "envs/default/build/demo/default"))
    d.locator('.tabs [data-tab="configure"]').click()
    expect(d.locator('.tabs [data-tab="configure"]')).to_have_class(ON)
    self.assertScript(pre, preview["configure_sh"])
    expect(pre).to_contain_text("-DCMAKE_BUILD_TYPE=Release")  # (build_type of the code)


class KeptOverRefreshTest(PageTest):
  """A refresh with nothing new leaves the matrix alone (the focus on its button kept); a poll's while text is selected
  in Recent waits until the selection is gone."""
  study = False

  def test_refresh_with_nothing_new_writes_nothing(self):
    pg = self.open("")
    expect(cell(pg).locator(".badge")).to_have_text("never built")
    page_modules(pg)
    pg.wait_for_timeout(500)  # (the first refreshes done)
    n = pg.evaluate("""async () => { const recs = [], o = new MutationObserver(m => recs.push(...m));
      o.observe(document.querySelector('#matrix'), {childList: true, subtree: true, characterData: true, attributes: true});
      await shipyard.refresh(); await shipyard.refresh(); await new Promise(r => setTimeout(r, 50));
      o.disconnect(); return recs.length; }""")
    self.assertEqual(n, 0)
    cell(pg).locator("button[data-build]").focus()
    self.assertTrue(pg.evaluate("""async () => { const b = document.activeElement; await shipyard.refresh();
      return b.matches('button[data-build]') && document.activeElement === b && b.isConnected; }"""))

  def test_selection_in_recent_waits(self):
    pg = self.open("")
    expect(pg.locator("#recent")).to_contain_text("No builds yet.")
    page_modules(pg)
    pg.evaluate("""() => { const r = document.createRange(), s = document.getSelection();
      r.selectNodeContents(document.querySelector('#recent td')); s.removeAllRanges(); s.addRange(r); }""")
    bid = queue(self.sb, "demo")
    pg.evaluate("shipyard.refresh(true)")  # (as a poll: the HTML differs, the user is selecting there)
    expect(pg.locator(f'#recent tr[data-id="{bid}"]')).to_have_count(0)
    self.assertIn("No builds yet.", pg.evaluate("document.getSelection().toString()"))
    pg.evaluate("document.getSelection().removeAllRanges()")
    expect(pg.locator(f'#recent tr[data-id="{bid}"]')).to_have_count(1)
    wait_build(self.sb, bid)


class UpdateFromMatrixTest(PageTest):
  """The Update button of a cell builds it; the cell follows it to up to date, marked new until clicked."""
  study = False

  def test_update_button_builds_the_cell(self):
    pg = self.open("")
    c = cell(pg)
    expect(c.locator(".badge")).to_have_text("never built")
    c.locator("button[data-build]").click()
    expect(c.locator("button[data-build]")).to_be_disabled()  # (no second click while it is queued or runs)
    expect(pg.locator("#toasts")).to_contain_text("Queued: update")
    bid = self.sb.wait_for(lambda: [b["id"] for b in self.sb.get("/api/state")["builds"] if b["code"] == "demo"],
                           msg="the build of the page")[0]
    b = wait_build(self.sb, bid)
    self.assertEqual(b["state"], "done", self.sb.get(f"/api/build/{bid}/log?offset=0")["text"])
    self.assertEqual((b["code"], b["machine"], b["variant"]), ("demo", "local%default", "default"))
    expect(c.locator(".badge")).to_have_text("up to date", timeout=30000)
    expect(c).to_contain_text(f"build {bid}")
    expect(c).to_contain_text(b["sha"][:10])
    expect(c.locator("button[data-build]")).to_be_enabled()
    # finished since it was looked at: a yellow border, counted in the tab Builds, until it is clicked
    expect(c).to_have_class(re.compile(r"\bnew\b"))
    expect(pg.locator("#nact-builds .ok")).to_have_text("✓ 1")
    c.locator(".badge").click()
    expect(cell(pg)).not_to_have_class(re.compile(r"\bnew\b"))
    expect(pg.locator("#nact-builds .ok")).to_have_count(0)
    expect(pg.locator(f'#detail .hist [data-b="{bid}"]')).to_have_class(ON)
    expect(pg.locator(f'#recent tr[data-id="{bid}"] .badge')).to_have_text("done")


class UpdateFromDetailTest(PageTest):
  """Update in a cell's detail: the job shows in its history and its log, by phase, as it goes."""
  study = False

  def test_update_in_detail_shows_log_and_stages(self):
    pg = self.open("#demo@local%25default")
    d = pg.locator("#detail .detail")
    expect(d).to_contain_text("Never built.")
    for s in ("configure", "compile", "install"):  # (never ran: no mark)
      expect(d.locator(f'[data-do="{s}"] .sm')).to_have_count(0)
    d.locator('[data-do="update"]').click()
    hist = pg.locator("#detail .hist [data-b]")
    expect(hist).to_have_count(1, timeout=30000)
    bid = int(hist.first.get_attribute("data-b"))
    b = wait_build(self.sb, bid)
    self.assertEqual(b["state"], "done")
    expect(pg.locator(f'#detail .hist [data-b="{bid}"] .badge')).to_have_text("done", timeout=30000)
    expect(pg.locator("#detail h3 + .badge")).to_have_text("up to date")
    expect(cell(pg).locator(".badge")).to_have_text("up to date")
    # each stage it ran: succeeded (✓)
    for s in ("configure", "compile", "install"):
      expect(pg.locator(f'#detail [data-do="{s}"] .sm.ok')).to_have_text("✓")
    # the log: the part shown follows the phase (the last: install); every part it ran has text, test none
    expect(pane(pg, "install")).to_have_class(ON)
    expect(pg.locator("#logpre")).to_contain_text("Installing:")
    expect(pg.locator("#logpre")).to_contain_text("install/demo/default/bin/demo")
    for p in ("prep", "configure", "build", "install"):
      expect(pane(pg, p)).not_to_have_class(re.compile(r"\bempty\b"))
    expect(pane(pg, "test")).to_have_class(re.compile(r"\bempty\b"))
    self.assertTrue((self.sb.root / "envs/default/install/demo/default/bin/demo").is_file())


class FinishedBuildsTest(PageTest):
  """Two updates of demo (the second skips configure) and a failing build of a code that does not compile."""
  study = False

  @classmethod
  def prepare(cls, sb):
    git_code(sb, "broken", {"CMakeLists.txt": BROKEN_CMAKE, "main.cpp": BROKEN_MAIN})

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      sb = cls.sb
      cls.d1 = wait_build(sb, queue(sb, "demo"))
      cls.d2 = wait_build(sb, queue(sb, "demo"))
      cls.f1 = wait_build(sb, queue(sb, "broken"))
      # (checked here: a failure in setUpClass skips tearDownClass, which stops the server and removes the sandbox)
      assert cls.d1["state"] == cls.d2["state"] == "done", (cls.d1, cls.d2)
      assert cls.f1["state"] == "failed", cls.f1
    except BaseException:
      cls.tearDownClass()
      raise

  def test_done_cell(self):
    pg = self.open("")
    c = cell(pg)
    expect(c.locator(".badge")).to_have_text("up to date")
    expect(c).to_contain_text(f"build {self.d2['id']}")
    expect(c).to_contain_text(self.d2["sha"][:10])
    expect(c.locator(".bt")).to_have_text("Release")  # (the build type it was built as)
    expect(c.locator(".cellerr")).to_have_count(0)
    expect(c.locator("button[data-build]")).to_be_enabled()

  def test_failed_cell_shows_error(self):
    pg = self.open("")
    c = cell(pg, "broken")
    expect(c.locator(".badge")).to_have_text("failed")
    err = c.locator(".cellerr")
    expect(err).to_have_count(1)
    expect(err).to_contain_text(f"build {self.f1['id']}: {self.f1['error']}")
    expect(c.locator("button[data-build]")).to_be_enabled()  # (it can be tried again)
    row = pg.locator(f'#recent tr[data-id="{self.f1["id"]}"]')
    expect(row.locator(".badge")).to_have_text("failed")
    expect(row).to_contain_text(self.f1["error"])
    # the tab Builds: nothing running, nothing new (all of it there before the page was first opened)
    expect(pg.locator("#nact-builds span")).to_have_count(0)

  def test_build_route_shows_log_by_phase(self):
    bid = self.d1["id"]
    pg = self.open(f"#/build/{bid}")
    d = pg.locator("#detail .detail")
    expect(d.locator("h3")).to_have_accessible_name("demo@local%default")
    expect(pg.locator(f'#detail .hist [data-b="{bid}"]')).to_have_class(ON)
    expect(pg.locator(f'#detail .hist [data-b="{self.d2["id"]}"]')).not_to_have_class(ON)
    expect(cell(pg)).to_have_class(re.compile(r"\bsel\b"))
    log = pg.locator("#logpre")
    expect(pane(pg, "install")).to_have_class(ON)  # (finished: the last part it ran)
    self.assertEqual(pg.evaluate("location.hash"), f"#/build/{bid}")  # (not its cell's route: that opens on another)
    want = {"prep": f"[shipyard] update {bid}: demo@local%default:default, {self.d1['sha'][:10]}",
            "configure": "[shipyard] configure (first time in this build directory)",
            "build": "Built target demo",
            "install": "[shipyard] install"}
    for p, text in want.items():
      with self.subTest(part=p):
        pane(pg, p).click()
        expect(pane(pg, p)).to_have_class(ON)
        expect(log).to_contain_text(text)
    # shipyard's own lines marked as such; a part holds only its own phase
    pane(pg, "prep").click()
    expect(log.locator(".sy").first).to_contain_text(f"[shipyard] update {bid}")
    expect(log).not_to_contain_text("Built target demo")
    pane(pg, "build").click()
    expect(log).not_to_contain_text("[shipyard] configure (")
    expect(log).not_to_contain_text("Installing:")

  def test_part_not_run_shows_the_job_before(self):
    """Build 2 skipped configure: its Configure part is build 1's, said so; History switches the job shown."""
    d1, d2 = self.d1["id"], self.d2["id"]
    pg = self.open(f"#/build/{d2}")
    expect(pg.locator(f'#detail .hist [data-b="{d2}"]')).to_have_class(ON)
    expect(pane(pg, "configure")).to_contain_text(f"· {d1}")
    pane(pg, "configure").click()
    expect(pg.locator("#detail .partver")).to_contain_text(f"update {d1}")
    expect(pg.locator("#detail .partver")).to_contain_text(f"update {d2} did not run this part")
    expect(pg.locator("#logpre")).to_contain_text("[shipyard] configure (first time in this build directory)")
    pane(pg, "prep").click()
    expect(pg.locator("#logpre")).to_contain_text("[shipyard] configure: skipped")
    expect(pg.locator("#logpre")).to_contain_text(f"[shipyard] update {d2}:")
    pg.locator(f'#detail .hist [data-b="{d1}"]').click()
    expect(pg.locator(f'#detail .hist [data-b="{d1}"]')).to_have_class(ON)
    pane(pg, "prep").click()
    expect(pg.locator("#logpre")).to_contain_text(f"[shipyard] update {d1}:")
    expect(pg.locator("#logpre")).not_to_contain_text(f"[shipyard] update {d2}:")

  def test_failed_build_route_shows_failing_part(self):
    fid = self.f1["id"]
    pg = self.open(f"#/build/{fid}")
    d = pg.locator("#detail .detail")
    expect(d.locator("h3")).to_have_accessible_name("broken@local%default")
    expect(pg.locator("#detail h3 + .badge")).to_have_text("failed")
    expect(pg.locator(f'#detail .hist [data-b="{fid}"] .badge')).to_have_text("failed")
    expect(d).to_contain_text(f"update {fid}: failed")
    expect(d).to_contain_text(self.f1["error"])
    # the stage it failed in: ✗; the one before it: ✓; the one after it never ran
    expect(d.locator('[data-do="compile"] .sm.bad')).to_have_text("✗")
    expect(d.locator('[data-do="configure"] .sm.ok')).to_have_text("✓")
    expect(d.locator('[data-do="install"] .sm')).to_have_count(0)
    # the log stops in the build part, with the compiler's error
    expect(pane(pg, "build")).to_have_class(ON)
    expect(pane(pg, "install")).to_have_class(re.compile(r"\bempty\b"))
    expect(pg.locator("#logpre")).to_contain_text("this_is_not_defined")
    expect(pg.locator("#logpre")).to_contain_text("error:")

  def test_error_row_opens_log_line(self):
    """A row of Warnings & errors: its line in the log, marked, in sight; '✖ first error' of the part does the same."""
    pg = self.open(f"#/build/{self.f1['id']}", setup=lambda p: p.set_viewport_size({"width": 1200, "height": 320}))
    hit = pg.locator("#logpre .ll.hit")
    expect(pane(pg, "build")).to_have_class(ON)
    expect(hit).to_have_count(0)
    pg.locator('#detail [data-tab="warn"]').click()
    pg.locator("#detail .diag tr.error .loc button").first.click()
    expect(pg.locator('#detail [data-tab="log"]')).to_have_class(ON)
    self.hit_shown(pg, "error:")
    pg.locator('#detail [data-tab="warn"]').click()
    pg.locator("#detail .diag tr.error .loc button").first.press("Enter")
    expect(hit).to_be_focused()  # (Tab goes on from there; after a refresh too)
    self.hit_shown(pg, "error:")
    expect(hit).to_be_focused()
    pg.locator('#detail [data-tab="warn"]').click()
    pg.locator('#detail [data-tab="log"]').click()
    pane(pg, "prep").click()
    expect(hit).to_have_count(0)
    expect(pg.locator("#detail .segs + [data-logat]")).to_have_count(0)  # (no error in it)
    pane(pg, "build").click()
    pg.locator("#detail .segs + [data-logat]").click()
    self.hit_shown(pg, "error:")

  def hit_shown(self, pg, text):
    """One line marked, with this text, in sight in the log and on the page; the next refresh leaves the log where it is
    scrolled to."""
    hit = pg.locator("#logpre .ll.hit")
    expect(hit).to_have_count(1)
    expect(hit).to_contain_text(text)
    pg.wait_for_function("""() => { const h = document.querySelector('#logpre .ll.hit').getBoundingClientRect(), p = document.querySelector('#logpre').getBoundingClientRect();
      return h.top >= p.top && h.bottom <= p.bottom && h.top >= document.querySelector('header').offsetHeight && h.bottom <= innerHeight; }""")
    settled = "() => new Promise(r => { let n = 8; const f = () => n-- ? requestAnimationFrame(f) : r(); f(); })"
    pg.evaluate(settled)
    page_modules(pg)
    pg.evaluate("async () => { document.querySelector('#logpre').scrollTop = 0; shipyard.refreshSoon(); await shipyard.loadCell(); shipyard.renderDetail(); }")
    pg.evaluate(settled)
    self.assertEqual(pg.locator("#logpre").evaluate("e => e.scrollTop"), 0)
    expect(hit).to_have_count(1)  # (still marked)

  def test_log_stamps(self):
    """The time of day before each line, its day once above each part's first; or the seconds since that; a part of another
    job too."""
    clock, drawn = re.compile(r"^\d\d:\d\d:\d\d$"), "e => [getComputedStyle(e, '::before').content, Math.round(e.getBoundingClientRect().width)]"
    for b, parts in ((self.d1, ("prep", "build")), (self.d2, ("configure",))):
      pg = self.open(f"#/build/{b['id']}")
      for p in parts:
        with self.subTest(build=b["id"], part=p):
          pane(pg, p).click()
          expect(pane(pg, p)).to_have_class(ON)
          ts = pg.locator("#logpre .ts")
          expect(ts.first).to_have_attribute("data-c", clock)
          expect(ts.nth(1)).to_have_attribute("title", re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d, \d+ s after the start$"))
          expect(pg.locator("#logpre .day")).to_have_count(1)
          expect(pg.locator("#logpre .day")).to_be_visible()
          (a, w), (_, w2) = ts.first.evaluate(drawn), ts.nth(1).evaluate(drawn)
          self.assertEqual((a, w), (f'"{ts.first.get_attribute("data-c")}"', w2))
          pg.locator("#detail [data-logtime=s]").click()
          expect(pg.locator("#logpre .day")).to_be_hidden()
          self.assertEqual(ts.first.evaluate(drawn)[0], '"0"')
          pg.locator("#detail [data-logtime=c]").click()

  def test_log_wrap(self):
    """Long lines wrapped, when chosen: nothing to scroll sideways; remembered. With autoscroll, its end stays in view."""
    pg = self.open(f"#/build/{self.f1['id']}", setup=lambda p: p.set_viewport_size({"width": 720, "height": 700}))
    log, box = pg.locator("#logpre"), pg.locator('#detail [data-logopt="wrap"]')
    wide = "() => { const e = document.querySelector('#logpre'); e.scrollIntoView(); return e.scrollWidth > e.clientWidth; }"  # (out of view: not drawn, no width)
    expect(log).to_contain_text("error:")
    expect(box).not_to_be_checked()
    pg.wait_for_function(wide)
    pg.locator('#detail [data-logopt="as"]').check()
    box.check()
    expect(log).to_have_class(re.compile(r"\bwrapped\b"))
    self.assertEqual(log.evaluate("e => getComputedStyle(e).whiteSpace"), "pre-wrap")
    pg.wait_for_function("() => { const e = document.querySelector('#logpre'); return e.scrollHeight - e.clientHeight - e.scrollTop <= 1 && e.scrollWidth <= e.clientWidth; }")
    pg.reload()
    expect(box).to_be_checked()
    expect(log).to_have_class(re.compile(r"\bwrapped\b"))
    box.uncheck()
    expect(log).not_to_have_class(re.compile(r"\bwrapped\b"))
    pg.wait_for_function(wide)

  def test_log_as_text(self):
    """/api/build/ID/log.txt: the whole log, or a part, without colours, under a name of its own."""
    def get(path):
      with urllib.request.urlopen(self.url + path, timeout=30) as r:
        return r.read().decode(), r.headers
    d1 = self.d1["id"]
    raw = Path(self.sb.get(f"/api/build/{d1}")["log_file"]).read_text()
    self.assertIn("\x1b", raw)  # (CMake's colours, in the file)
    text, head = get(f"/api/build/{d1}/log.txt")
    self.assertIn("[shipyard] configure (", text)
    self.assertNotIn("\x1b", text)
    self.assertRegex(text, r"(?m)^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \[shipyard\] build$")  # (its timestamps kept)
    self.assertEqual((head["Content-Type"], head["Cache-Control"]), ("text/plain; charset=utf-8", "no-store"))
    self.assertRegex(head["Content-Disposition"], rf'^inline; filename="build-{d1}\.log"')
    part, head = get(f"/api/build/{d1}/log.txt?part=build")
    self.assertIn("Built target demo", part)
    self.assertNotIn("[shipyard] configure (", part)
    self.assertIn(part, text)
    self.assertRegex(head["Content-Disposition"], rf'^inline; filename="build-{d1}-build\.log"')
    self.assertEqual(get(f"/api/build/{self.d2['id']}/log.txt?part=configure")[0], "")  # (it did not run it)
    with self.assertRaises(urllib.error.HTTPError) as e:
      get("/api/build/9999/log.txt")
    with e.exception:
      self.assertEqual(e.exception.code, 404)

  def test_log_links(self):
    d1, d2 = self.d1["id"], self.d2["id"]
    pg = self.open(f"#/build/{d1}")
    expect(pane(pg, "install")).to_have_class(ON)
    row = pg.locator("#detail .logfile")
    expect(row.locator("a").first).to_have_attribute("href", f"/api/build/{d1}/log.txt?part=install")
    expect(row.locator("a").nth(1)).to_have_attribute("href", f"/api/build/{d1}/log.txt")
    expect(row).to_contain_text(f"shipyard log {d1} -p install")
    f = self.sb.get(f"/api/build/{d1}")["log_file"]
    self.assertTrue(f.endswith(f"/{d1}.log"), f)
    expect(row).to_contain_text(f)
    expect(row.locator("[data-copy]")).to_have_attribute("data-copy", f)
    with pg.context.expect_page() as p:
      row.locator("a").first.click()
    expect(p.value.locator("body")).to_contain_text("[shipyard] install")
    p.value.close()
    # a part another job ran: that job's, its file not (the page has not asked for it)
    pg.locator(f'#detail .hist [data-b="{d2}"]').click()
    expect(row).to_contain_text(self.sb.get(f"/api/build/{d2}")["log_file"])
    pane(pg, "configure").click()
    expect(row.locator("a").first).to_have_attribute("href", f"/api/build/{d1}/log.txt?part=configure")
    expect(row).to_contain_text(f"shipyard log {d1} -p configure")
    expect(row.locator("[data-copy]")).to_have_count(0)

  def test_recent_row_opens_its_build(self):
    pg = self.open("")
    pg.locator(f'#recent tr[data-id="{self.d1["id"]}"] td').first.click()
    expect(pg.locator("#detail h3")).to_have_accessible_name("demo@local%default")
    expect(pg.locator(f'#detail .hist [data-b="{self.d1["id"]}"]')).to_have_class(ON)
    self.assertEqual(pg.evaluate("location.hash"), f"#/build/{self.d1['id']}")  # (not the cell's newest: that build's route)
    pg.locator(f'#recent tr[data-id="{self.f1["id"]}"] td').first.click()
    expect(pg.locator("#detail h3")).to_have_accessible_name("broken@local%default")
    expect(pg.locator(f'#detail .hist [data-b="{self.f1["id"]}"]')).to_have_class(ON)
    expect(cell(pg, "broken")).to_have_class(re.compile(r"\bsel\b"))
    expect(cell(pg)).not_to_have_class(re.compile(r"\bsel\b"))
    pg.wait_for_function("() => location.hash === '#broken@local%25default'")  # (the cell's newest: the cell's route)

  def test_history_pick_in_url(self):
    """An older build picked in History: #/build/ID, and the newest the cell's route again; Back and a reload show it."""
    d1, d2 = self.d1["id"], self.d2["id"]
    pg = self.open("#demo@local%25default", wait=f'#detail .hist [data-b="{d1}"]')
    page_modules(pg)
    pg.locator(f'#detail .hist [data-b="{d1}"]').click()
    self.assertEqual(pg.evaluate("location.hash"), f"#/build/{d1}")
    self.assertEqual(pg.evaluate("shipyard.shownHash()"), f"#/build/{d1}")  # (the URL's path, without the filter)
    pg.locator(f'#detail .hist [data-b="{d2}"]').click()
    self.assertEqual(pg.evaluate("location.hash"), "#demo@local%25default")
    self.assertEqual(pg.evaluate("shipyard.shownHash()"), "#demo@local%25default")
    pg.go_back()
    expect(pg.locator(f'#detail .hist [data-b="{d1}"]')).to_have_class(ON)
    self.assertEqual(pg.evaluate("location.hash"), f"#/build/{d1}")
    pg.goto(self.url + f"/#/build/{d1}")
    pg.reload()
    expect(pg.locator(f'#detail .hist [data-b="{d1}"]')).to_have_class(ON)
    expect(pg.locator(f'#detail .hist [data-b="{d2}"]')).not_to_have_class(ON)
    self.assertEqual(pg.evaluate("location.hash"), f"#/build/{d1}")

  def test_filter_in_url(self):
    """The filter typed, its state chip and ✕ clear: in the URL; a link's filter shown (a state not known: all), and
    not remembered; the one remembered in the URL as the page opens."""
    pg = self.open("")
    pg.locator("#mq").fill("broken")
    pg.wait_for_function("() => location.hash === '#/builds?q=broken'")
    pg.locator('#mchips [data-mst="failed"]').click()
    self.assertIn("st=failed", pg.evaluate("location.hash"))
    pg.locator("#mchips [data-mclear]").click()
    pg.wait_for_function("() => !location.hash.includes('?')")
    pg.locator("#mq").fill("broken")  # (remembered: in the URL as the page opens without one)
    pg.wait_for_function("() => location.hash === '#/builds?q=broken'")
    pg.evaluate("history.replaceState(null, '', location.pathname + '#/builds')")
    pg.reload()
    expect(pg.locator("#mq")).to_have_value("broken")
    pg.wait_for_function("() => location.hash === '#/builds?q=broken'")
    expect(pg.locator("#mchips [data-mclear]")).to_have_count(1)
    link = self.open("#?q=demo")
    expect(link.locator("#mq")).to_have_value("demo")
    expect(cell(link)).to_have_count(1)
    expect(cell(link, "broken")).to_have_count(0)
    link.locator('#mopts [data-mcompact="1"]').click()  # (the view saved: not the link's filter with it)
    link.evaluate("history.replaceState(null, '', location.pathname + '#/builds')")
    link.reload()
    expect(link.locator("#mq")).to_have_value("")
    expect(cell(link, "broken")).to_have_count(1)
    self.assertEqual(link.evaluate("location.hash"), "#/builds")
    bogus = self.open("#?st=bogus")
    expect(bogus.locator('#mchips [data-mst="all"]')).to_have_class(ON)

  def test_unknown_build_route_says_so(self):
    pg = self.open("#/build/9999")
    expect(pg.locator("#toasts")).to_contain_text("build 9999:")
    expect(pg.locator("#detail .detail")).to_have_count(0)
    # (the 404 of /api/build/9999, logged by the browser, is the expected one: nothing else)
    other = [e for e in pg.errors if not re.fullmatch(r"console: Failed to load resource: .*\b404\b.*", e)]
    self.assertEqual(other, [])
    pg.errors.clear()

  def test_mark_as_unread(self):
    """Mark as unread: the detail closes, the cell is new again (yellow, counted in the tab Builds) until clicked."""
    pg = self.open(f"#/build/{self.d2['id']}")
    expect(pg.locator(f'#detail .hist [data-b="{self.d2["id"]}"]')).to_have_class(ON)
    expect(cell(pg)).not_to_have_class(re.compile(r"\bnew\b"))
    pg.locator('#detail [data-do="unread"]').click()
    expect(pg.locator("#detail .detail")).to_have_count(0)
    expect(cell(pg)).to_have_class(re.compile(r"\bnew\b"))
    expect(cell(pg, "broken")).not_to_have_class(re.compile(r"\bnew\b"))
    expect(pg.locator("#nact-builds .ok")).to_have_text("✓ 1")
    expect(pg.locator("#nact-builds .err")).to_have_count(0)
    cell(pg).locator(".badge").click()
    expect(cell(pg)).not_to_have_class(re.compile(r"\bnew\b"))
    expect(pg.locator("#nact-builds .ok")).to_have_count(0)

  def test_detail_wording(self):
    """The tab Warnings & errors counts them by sign (⚠ W, ✖ E; nothing without any); History is a heading, with Mark as
    unread in it, its commits of 10 characters as elsewhere."""
    f1, d2 = self.f1, self.d2
    pg = self.open(f"#/build/{f1['id']}")
    tab = pg.locator('#detail [data-tab="warn"]')
    expect(tab).to_have_text(re.compile(r"^Warnings & errors(?: ⚠ \d+)? ✖ [1-9]\d*$"))
    expect(tab.locator(".wn.err")).to_have_text(re.compile(r"^✖ \d+$"))
    head = pg.locator("#detail h4.histh")
    expect(head).to_have_text(re.compile(r"^History"))
    expect(pg.locator(f'#detail .hist [data-b="{f1["id"]}"] .mono')).to_have_text(f1["sha"][:10])
    expect(pg.locator('#detail [data-do="unread"]')).to_have_count(1)
    expect(head.locator('[data-do="unread"]')).to_have_text("Mark as unread")
    self.assertTrue(pg.evaluate("""() => { const mid = e => { const r = document.querySelector(e).getBoundingClientRect(); return (r.top + r.bottom) / 2; };
      return Math.abs(mid('#detail .histh') - mid('#detail [data-tab="log"]')) <= 2; }"""))  # (level with the tabs)
    self.assertEqual((d2["warnings"], d2["errors"]), (0, 0))
    pg = self.open(f"#/build/{d2['id']}")
    expect(pg.locator(f'#detail .hist [data-b="{d2["id"]}"]')).to_have_class(ON)
    expect(pg.locator('#detail [data-tab="warn"]')).to_have_text("Warnings & errors")

  def test_unread_once_the_matrix_is_there(self):
    """A build's route whose cell is loaded before the matrix: Mark as unread once that is there, not only after a change."""
    held = []
    pg = self.open(f"#/build/{self.f1['id']}", setup=lambda p: p.route("**/api/matrix?**", lambda r: held.append(r)))
    expect(pg.locator("#detail .logfile")).to_contain_text(f"/{self.f1['id']}.log")
    unread = pg.locator('#detail .histh [data-do="unread"]')
    expect(unread).to_have_count(0)
    for r in held:
      r.continue_()
    pg.unroute("**/api/matrix?**")
    expect(unread).to_have_count(1)

  def test_target_hint_one_piece(self):
    """The hints without a build_target or test_target command: one piece of text each, not a flex item per word of it."""
    def answer(r):
      a = r.fetch()
      d = a.json()
      d["preview"].update(build_target=False, test_target=False, test_sh="ctest",
                          targets={"cmake": ["demo", "other"]}, tests={"configured": ["t1", "t2", "t3"]})
      r.fulfill(response=a, json=d)
    pg = self.open("#demo@local%25default", setup=lambda p: p.route("**/api/cell?**", answer))
    rows = pg.locator("#detail .btrow.meta")
    expect(rows).to_have_count(2)
    for i, (key, n) in enumerate((("build_target", "targets found"), ("test_target", "tests found"))):
      with self.subTest(hint=key):
        self.assertEqual(rows.nth(i).evaluate("e => [...e.childNodes].map(x => x.nodeName)"), ["SPAN"])
        expect(rows.nth(i).locator("> span")).to_contain_text(key)
        expect(rows.nth(i).locator("> span")).to_contain_text(re.compile(rf"\) — \d+ {n}$"))

  def test_state_chip_and_query_filter_the_matrix(self):
    pg = self.open("")
    expect(cell(pg)).to_have_count(1)
    expect(cell(pg, "broken")).to_have_count(1)
    failed = pg.locator('#mchips [data-mst="failed"]')
    expect(failed).to_have_text(re.compile(r"failed\s+1$"))
    failed.click()
    expect(failed).to_have_class(ON)
    expect(cell(pg, "broken")).to_have_count(1)
    expect(cell(pg)).to_have_count(0)  # (up to date: left out)
    pg.locator('#mchips [data-mclear]').click()
    expect(cell(pg)).to_have_count(1)
    pg.locator("#mq").fill("demo")
    expect(cell(pg)).to_have_count(1)
    expect(cell(pg, "broken")).to_have_count(0)

  def test_a_word_is_a_prefix(self):
    """A bare word: the start of a name in any case; a code's name clicked: exactly that code (a spec)."""
    pg = self.open("")
    pg.locator("#mq").fill("DEM")
    expect(cell(pg)).to_have_count(1)
    expect(cell(pg, "broken")).to_have_count(0)
    expect(pg.locator("#matrix")).not_to_contain_text("Nothing matches")
    pg.locator("#mq").fill("")
    pg.locator("#matrix a.focus").filter(has_text=re.compile(r"^\s*demo$")).click()
    expect(pg.locator("#mq")).to_have_value("demo@")
    expect(cell(pg)).to_have_count(1)
    expect(cell(pg, "broken")).to_have_count(0)

  def test_new_chip_keeps_new(self):
    """Builds' new (built, not looked at yet) is not the run state 'new' (labelled 'to run' on Runs): it reads new."""
    pg = self.open("")
    expect(pg.locator('#mchips [data-mst="new"]')).to_have_text(re.compile(r"^new\s+\d+$"))

  def test_recent_follows_the_filter(self):
    """Recent: the builds the filter shows, at once (not at the next poll), counted in its heading; none: said so."""
    pg = self.open("")
    rows = pg.locator("#recent tr[data-id]")
    expect(rows).to_have_count(3)
    pg.locator("#mq").fill("broken")
    self.assertEqual(pg.eval_on_selector_all("#recent tr[data-id]", "rs => rs.map(r => r.dataset.code)"), ["broken"])
    expect(pg.locator("#recent-n")).to_have_text("1 of 3")
    pg.locator("#mq").fill("zzz")
    expect(rows).to_have_count(0)
    expect(pg.locator("#recent")).to_contain_text("None of the last 3 builds is shown by the filter.")
    pg.locator("#mq").fill("")
    expect(rows).to_have_count(3)
    expect(pg.locator("#recent-n")).to_have_text("")

  def test_recent_more(self):
    """As many builds as asked for: 'older builds' asks for more."""
    pg = self.open("")
    expect(pg.locator("#recent tr[data-id]")).to_have_count(3)
    expect(pg.locator("#recent [data-rmore]")).to_have_count(0)
    page_modules(pg)
    pg.evaluate("shipyard.app.recentLimit = 2, shipyard.refreshSoon()")
    expect(pg.locator("#recent tr[data-id]")).to_have_count(2)
    pg.locator("#recent [data-rmore]").click()
    expect(pg.locator("#recent tr[data-id]")).to_have_count(3)
    expect(pg.locator("#recent [data-rmore]")).to_have_count(0)
    self.assertEqual(pg.evaluate("shipyard.app.recentLimit"), 102)

  def test_recent_columns(self):
    """The last column says it is the error; the short ones on one line; what: as the hash has it; when: the time too."""
    pg = self.open("")
    expect(pg.locator("#recent th:nth-child(7)")).to_have_text("error")
    self.assertEqual(pg.eval_on_selector("#recent tr[data-id] td:nth-child(5)", "e => getComputedStyle(e).whiteSpace"), "nowrap")
    row = pg.locator(f'#recent tr[data-id="{self.d1["id"]}"]')
    expect(row.locator("td:nth-child(3)")).to_have_text(re.compile(r"^demo@local%default"))
    self.assertRegex(row.locator("td:nth-child(5) .when").get_attribute("title"), r"\d{4}")  # (the time, its year too)

  def test_machine_in_an_error_by_title(self):
    """A build's error names its machine as the rest of the row and the cell do: by title."""
    def matrix(d):
      d.update(json.loads(json.dumps(d).replace(json.dumps(self.f1["error"]), json.dumps("the environment (env.sh) failed on local%default: line 6: x"))))

    def setup(p):
      patched(p, "**/api/matrix?**", matrix)
      patched(p, "**/api/state?**", lambda d: d["titles"]["machines"].update(local="Box one"))
    pg = self.open("", setup=setup)
    said = "the environment (env.sh) failed on Box one%default: line 6: x"
    expect(pg.locator(f'#recent tr[data-id="{self.f1["id"]}"] td:nth-child(7)')).to_have_text(said)
    expect(cell(pg, "broken").locator(".cellerr").first).to_contain_text(said)
    expect(cell(pg, "broken").locator(".cellerr").first).to_have_attribute("title", said)

  def test_narrow_detail(self):
    """A phone's width: the row of stages in two, the page not wider than the screen."""
    for w in (390, 420):
      with self.subTest(width=w):
        pg = self.open("#demo@local%25default", wait="#detail .stages", setup=lambda p: p.set_viewport_size({"width": w, "height": 900}))  # noqa: B023
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), w)
        self.assertLessEqual(pg.locator('#detail .stages [data-do="clean"], #detail .stages button').last.bounding_box()["x"], w - 40)

  def test_recent_study_build(self):
    """A study's build: its variant and a chip, not the key; filtered as its variant's cell."""
    key = "default[+c9b1013cf909]#ddd10e08e395"

    def matrix(d):
      for b in d["builds"]:
        if b["id"] == self.d1["id"]:
          b["variant"] = key
    pg = self.open("", setup=lambda p: patched(p, "**/api/matrix?**", matrix))
    row = pg.locator(f'#recent tr[data-id="{self.d1["id"]}"]')
    expect(row.locator("td:nth-child(3)")).to_have_text(re.compile(r"^demo@local%default\s*study build"))
    self.assertIn("+c9b1013cf909, commit ddd10e08e395", row.locator(".partchip").get_attribute("title"))
    self.assertEqual(row.get_attribute("data-variant"), key)
    pg.locator("#mq").fill("demo:default")
    expect(row).to_have_count(1)
    expect(pg.locator("#recent-n")).to_have_text("2 of 3")

  def test_state_limit(self):
    """The last builds, as many as asked for (at least one)."""
    self.assertEqual(len(self.sb.get("/api/state?limit=2")["builds"]), 2)
    self.assertEqual(len(self.sb.get("/api/state?limit=0")["builds"]), 1)
    self.assertEqual(len(self.sb.get("/api/state")["builds"]), 3)


class LongLogTest(PageTest):
  """Warnings and errors in a long log: the line a row goes to is the one the server found, also in a log read in pieces
  (a line cut where one ends) and in a part another job ran; with lines wrapped and autoscroll on too."""
  study = False

  @classmethod
  def prepare(cls, sb):
    (sb.state / "logs").mkdir(parents=True, exist_ok=True)
    with sb.patched_env():
      y = sb.yard()
      try:
        add = lambda state: y.x("INSERT INTO builds (code, machine, variant, state, kind, queued, started, finished) VALUES ('demo', 'local%default', 'default', ?, 'build', ?, ?, ?)",
                                (state, time.time() - 60, time.time() - 50, time.time() - 40))[0]
        cls.b1, cls.b2 = add("failed"), add("failed")
        noise = [f"[{i}/2000] cc {'x' * (i % 400)}\rcompiling {i}" for i in range(2000)]
        (y.logs / f"{cls.b1}.log").write_text("\n".join(
          ["prep", "[shipyard] configure (first)", *noise[:700], "conf.c:5:1: error: in configure", *noise[:700],
           "[shipyard] build", *noise[:1200], "a.c:7:3: error: the first", *noise[:900], "a.c:9:3: error: the second", ""]))
        (y.logs / f"{cls.b2}.log").write_text("\n".join(
          ["prep", "[shipyard] build", *noise[:800], "b.c:1:1: error: only one", *noise[:100], "/usr/bin/ld: error: no file", ""]))
      finally:
        y.db.close()

  def hit(self, pg, text):
    expect(pg.locator("#logpre .ll.hit")).to_have_count(1)
    expect(pg.locator("#logpre .ll.hit")).to_have_text(text)
    pg.wait_for_function("""() => { const h = document.querySelector('#logpre .ll.hit').getBoundingClientRect(), p = document.querySelector('#logpre').getBoundingClientRect();
      return h.top >= p.top && h.bottom <= p.bottom && h.bottom <= innerHeight; }""")

  def pieces(self, n):
    """The log read n characters at a time."""
    def setup(pg):
      def answer(route):
        u = urllib.parse.urlsplit(route.request.url)
        arg = dict(urllib.parse.parse_qsl(u.query))
        at = int(arg.pop("offset"))
        d = self.sb.get(f"{u.path}?{urllib.parse.urlencode({**arg, 'offset': 0})}")
        route.fulfill(json={**d, "text": d["text"][at:at + n], "offset": min(at + n, d["size"])})
      pg.route("**/api/build/*/log?*", answer)
    return setup

  def test_rows_and_first_error(self):
    for name, setup in (("whole", None), ("in pieces", self.pieces(50021))):
      with self.subTest(name):
        pg = self.open(f"#/build/{self.b1}", setup=setup)
        pg.locator("#detail .segs + [data-logat]").click()
        self.hit(pg, "a.c:7:3: error: the first")
        pg.locator('#detail [data-tab="warn"]').click()
        pg.get_by_role("button", name="a.c:9:3").click()
        self.hit(pg, "a.c:9:3: error: the second")
        # a part another job ran: loaded then
        pg.goto(f"{self.url}/#/build/{self.b2}")
        expect(pg.locator(f'#detail .hist [data-b="{self.b2}"]')).to_have_class(ON)
        pg.locator('#detail [data-tab="warn"]').click()
        pane(pg, "configure").click()
        pg.get_by_role("button", name="conf.c:5:1").click()
        expect(pane(pg, "configure")).to_have_class(ON)
        self.hit(pg, "conf.c:5:1: error: in configure")

  def test_wrapped_and_autoscroll(self):
    pg = self.open(f"#/build/{self.b2}", setup=lambda p: p.set_viewport_size({"width": 800, "height": 600}))
    for o in ("wrap", "as"):
      pg.locator(f'#detail [data-logopt="{o}"]').check()
    pg.locator('#detail [data-tab="warn"]').click()
    pane(pg, "build").click()
    pg.get_by_role("button", name="b.c:1:1").click()
    self.hit(pg, "b.c:1:1: error: only one")

  def test_wrapped_stays_where_read(self):
    """Wrapped or not, and drawn anew meanwhile: the line read stays where it is (the heights of the blocks not drawn yet
    are estimates); a line far down in a block is drawn when gone to; the log's box is as it was."""
    pg = self.open(f"#/build/{self.b1}", setup=lambda p: p.set_viewport_size({"width": 720, "height": 800}))
    page_modules(pg)
    log, box = pg.locator("#logpre"), pg.locator('#detail [data-logopt="wrap"]')
    first = """() => { const p = document.querySelector('#logpre'), at = p.getBoundingClientRect().top + 5, below = e => e.getBoundingClientRect().bottom > at;
      const l = [...[...p.querySelectorAll('.lc')].find(below).querySelectorAll('.ll')].find(below); return l && l.textContent.slice(0, 12); }"""
    look = "e => { const s = getComputedStyle(e); return [s.backgroundColor, s.borderTopWidth, s.borderTopLeftRadius]; }"
    expect(log).to_contain_text("a.c:7:3")
    was = log.evaluate(look)
    log.evaluate("e => { e.scrollIntoView({block: 'center'}); e.scrollTop = 1.45 * parseFloat(getComputedStyle(e).fontSize) * 720; }")
    pg.wait_for_timeout(300)
    line = pg.evaluate(first)
    self.assertRegex(line, r"^\[\d+/2000\]")
    for what, do in (("wrapped", box.check), ("drawn anew", None), ("not wrapped", box.uncheck), ("drawn anew", None)):
      with self.subTest(what):
        if do:
          do()
        else:  # (as a poll that finds something new)
          pg.evaluate("() => { shipyard.app.cellData.remote = {...shipyard.app.cellData.remote, kind: 'none', why: 'n' + Math.random()}; shipyard.renderDetail({poll: true}); }")
        pg.wait_for_timeout(300)
        self.assertEqual(pg.evaluate(first), line)
        self.assertEqual(log.evaluate(look), was)
    box.check()
    pg.locator('#detail [data-tab="warn"]').click()
    pane(pg, "build").click()
    pg.get_by_role("button", name="a.c:9:3").click()
    self.hit(pg, "a.c:9:3: error: the second")
    pg.wait_for_function("""() => { const h = document.querySelector('#logpre .ll.hit').getBoundingClientRect();
      const e = document.elementFromPoint(h.left + 10, h.top + 5); return !!e && !!e.closest('.hit'); }""")


class StaleShownTest(PageTest):
  """demo on two machines, its variant other on one, built and then made stale by a commit: what the filter, the state
  chips and the picks show is what 'Update stale shown' counts and takes, and what Recent lists."""
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.write("machines/far.toml", f"""\
      [machines.far]
      root = "{sb.tmp / 'far-root'}"
      [machines.far.envs.default]
      """)
    sb.write("codes/demo.toml", f"""\
      [codes.demo]
      path = "{sb.code}"
      machines = ["local", "far"]
      build_system = "cmake"
      [codes.demo.variants.other]
      machines = ["local"]
      """)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      sb = cls.sb
      ids = sb.post("/api/build", {"builds": [{"code": "demo", "machine": m, "variant": v} for m, v in
                                              (("local%default", "default"), ("far%default", "default"), ("local%default", "other"))]})["ids"]
      cls.builds = [wait_build(sb, i) for i in ids]
      assert all(b["state"] == "done" for b in cls.builds), cls.builds
      (sb.code / "main.cpp").write_text((sb.code / "main.cpp").read_text() + "// changed\n")
      git("commit", "-qam", "changed", cwd=sb.code)
      stale = lambda: sorted((c["machine"], c["variant"]) for r in sb.get("/api/state")["rows"] for c in r["cells"].values()
                             if c["state"] == "stale")
      sb.wait_for(lambda: stale() == [("far%default", "default"), ("local%default", "default"), ("local%default", "other")],
                  30, msg="three stale cells")
    except BaseException:
      cls.tearDownClass()
      raise

  def test_update_stale_shown_takes_the_cells_shown(self):
    pg = self.open("")
    btn = pg.locator("#build-stale")
    expect(btn).to_have_text("Update all stale (3)")
    expect(btn).to_have_class(re.compile(r"\bprimary\b"))  # (something to update)
    sent = []
    pg.route("**/api/build", lambda r: (sent.append(r.request.post_data_json),
                                        r.fulfill(json={"ids": []})))
    pg.locator('#mfilt [data-mpick="ms"][data-name="local"]').click()  # (the machine local only)
    expect(btn).to_have_text("Update stale shown (2)")
    btn.click()
    expect(btn).not_to_have_class(re.compile(r"\bbusy\b"))
    self.assertEqual(len(sent), 1)
    self.assertEqual(sorted((b["machine"], b["variant"]) for b in sent[0]["builds"]),
                     [("local%default", "default"), ("local%default", "other")])
    # a state chip too: none stale under 'failed'
    pg.locator('#mchips [data-mst="failed"]').click()
    expect(btn).to_have_text("Update stale shown")
    expect(btn).to_be_disabled()
    expect(btn).not_to_have_class(re.compile(r"\bprimary\b"))

  def test_update_of_a_folded_group_names_its_cells(self):
    pg = self.open("")
    pg.locator("#matrix tbody [data-toggle]").first.click()  # (demo's variants)
    many = pg.locator("#matrix [data-build-many]")
    expect(many).to_have_text(["Update 1", "Update 2"])
    expect(pg.get_by_role("button", name="Update demo@local%default, demo:other@local%default", exact=True)).to_have_text("Update 2")
    expect(pg.get_by_role("button", name="Update demo@far%default", exact=True)).to_have_text("Update 1")

  def test_recent_follows_the_filter(self):
    pg = self.open("")
    rows = pg.locator("#recent tr[data-id]")
    expect(rows).to_have_count(3)
    pg.locator("#mq").fill("demo:other")
    expect(rows).to_have_count(1)
    self.assertEqual(rows.first.get_attribute("data-variant"), "other")
    expect(pg.locator("#recent-n")).to_have_text("1 of 3")
    pg.locator("#mq").fill("")
    pg.locator('#mfilt [data-mpick="ms"][data-name="far"]').click()
    expect(rows).to_have_count(1)
    self.assertEqual(rows.first.get_attribute("data-machine"), "far%default")
    pg.locator('#mchips [data-mst="failed"]').click()  # (a state chip: as the build's cell is)
    expect(rows).to_have_count(0)
    expect(pg.locator("#recent")).to_contain_text("None of the last 3 builds is shown by the filter.")
    pg.locator("#mchips [data-mclear]").click()
    expect(rows).to_have_count(3)
    expect(pg.locator("#mq")).to_have_value("")
    expect(pg.locator("#recent-n")).to_have_text("")


class TitlesTest(PageTest):
  """The machine local titled 'Workstation': the matrix, its chips, Recent and the cell's detail show the title; the
  id stays in data-* and the hash, and shows in the tooltips. The filter takes either."""
  study = False

  @classmethod
  def prepare(cls, sb):
    sb.set_title("machines", "local", "Workstation")

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.b = wait_build(cls.sb, queue(cls.sb, "demo"))
      assert cls.b["state"] == "done", cls.b
    except BaseException:
      cls.tearDownClass()
      raise

  def test_matrix_and_chips_by_title(self):
    pg = self.open("")
    head = pg.locator('#matrix th a.focus').filter(has_text="Workstation")
    expect(head).to_have_count(1)
    self.assertIn("id local", head.get_attribute("title"))
    self.assertIn("(click: only Workstation)", head.get_attribute("title"))
    expect(pg.locator('#mfilt [data-mpick="ms"][data-name="local"]')).to_have_text(re.compile(r"^Workstation 1$"))
    expect(cell(pg)).to_have_count(1)  # (data-* keep the id)

  def test_recent_and_detail_by_title(self):
    pg = self.open("")
    expect(pg.locator(f'#recent tr[data-id="{self.b["id"]}"]')).to_contain_text("demo@Workstation%default")
    cell(pg).locator(".badge").click()
    h3 = pg.locator("#detail .detail h3")
    expect(h3).to_have_accessible_name("demo@Workstation%default")
    expect(h3.locator('[title="id local"]')).to_have_text("Workstation")
    self.assertEqual(pg.evaluate("location.hash"), "#demo@local%25default")  # (routes keep the id)
    expect(pg.locator("#detail .detail")).to_contain_text("machine Workstation v1")  # (made from: the versions by title)

  def test_filter_by_id_or_title(self):
    pg = self.open("")
    for q in ("demo@Workstation", "demo@local", "@Work*", "@Workstation%default", "demo@Nope", "WORK", "loc", "Nope", ""):
      pg.locator("#mq").fill(q)
      expect(cell(pg)).to_have_count(0 if "Nope" in q else 1)
    pg.locator('#matrix th a.focus').filter(has_text="Workstation").click()  # (a spec word: by its title)
    expect(pg.locator("#mq")).to_have_value("@Workstation")
    expect(cell(pg)).to_have_count(1)


class CancelRunningBuildTest(PageTest):
  """A build that runs until cancelled: the cell and the detail while it runs, Cancel in the detail stops it."""
  study = False

  @classmethod
  def prepare(cls, sb):
    cls.pidfile = sb.tmp / "slow.pid"
    script = sb.tmp / "wait.sh"
    script.write_text(f'echo $$ > "{cls.pidfile}"\nexec sleep 120\n')
    git_code(sb, "slow", {"CMakeLists.txt": SLOW_CMAKE.format(script=script)})

  def test_running_build_cancelled_from_detail(self):
    sb = self.sb
    pg = self.open("#slow@local%25default")
    d = pg.locator("#detail .detail")
    expect(d).to_contain_text("Never built.")
    expect(d.locator('[data-do="cancel"]')).to_have_count(0)  # (nothing to cancel)
    d.locator('[data-do="update"]').click()
    pid = int(sb.wait_for(lambda: self.pidfile.exists() and self.pidfile.read_text().strip(), 120,
                          msg="the slow build's build step"))
    self.addCleanup(kill_sleep, pid)
    hist = pg.locator("#detail .hist [data-b]")
    expect(hist).to_have_count(1)
    bid = int(hist.first.get_attribute("data-b"))
    self.assertEqual(sb.get(f"/api/build/{bid}")["state"], "running")
    # while it runs: the cell's Update disabled (saying why), the tab Builds counts it, its log follows the build part
    btn = cell(pg, "slow").locator("button[data-build]")
    expect(btn).to_be_disabled()
    expect(btn).to_have_attribute("title", "a job of it is running")
    expect(pg.locator("#nact-builds .run")).to_have_text("▶ 1")
    expect(pane(pg, "build")).to_have_class(ON, timeout=30000)
    expect(pane(pg, "build").locator(".live")).to_have_count(1)
    expect(pg.locator("#detail .queue")).to_contain_text(f"{bid} (running)")
    # where its log is: on the machine while it runs, here once it ended
    row = pg.locator("#detail .logfile")
    expect(row).to_contain_text(f"on local%default: {sb.get(f'/api/build/{bid}')['jobdir']}/log")
    with urllib.request.urlopen(f"{self.url}/api/build/{bid}/log.txt?part=build", timeout=30) as r:
      self.assertIn("[shipyard] build", r.read().decode())
    pg.locator('#detail [data-do="cancel"]').click()
    b = wait_build(sb, bid, timeout=60)
    self.assertEqual(b["state"], "cancelled", b)
    sb.wait_for(lambda: not alive(pid), 30, msg="the build step stopped")
    expect(pg.locator(f'#detail .hist [data-b="{bid}"] .badge')).to_have_text("cancelled", timeout=30000)
    expect(pg.locator('#detail [data-do="cancel"]')).to_have_count(0)
    expect(btn).to_be_enabled()
    expect(pg.locator("#nact-builds .run")).to_have_count(0)
    expect(pane(pg, "build").locator(".live")).to_have_count(0)
    expect(row).to_contain_text(sb.get(f"/api/build/{bid}")["log_file"])
    expect(row).not_to_contain_text("on local")


class DeadCellTest(PageTest):
  """A link to a cell that is not there (no such code, no such variant) and was never built: why, and nothing to do."""
  study = False

  def test_unknown_code_says_so(self):
    pg = self.open("#nope@local%25default")
    d = pg.locator("#detail .detail")
    expect(d.locator(".banner.err")).to_contain_text("No code 'nope'")
    expect(d).not_to_contain_text("Never built.")
    up = d.locator('[data-do="update"]')
    expect(up).to_be_disabled()
    self.assertIn("No code 'nope'", up.get_attribute("title"))
    expect(d.locator(".tabs")).to_have_count(0)
    self.assertEqual(drop_errors(pg, 404), [])  # (the 404 of /api/cell: expected)

  def test_unknown_variant_says_so(self):
    pg = self.open("#demo:zzz@local%25default")
    d = pg.locator("#detail .detail")
    expect(d.locator(".banner.err")).to_contain_text("demo has no variant 'zzz'")
    acts = d.locator("[data-do]:not([data-do=close])")
    self.assertGreater(acts.count(), 0)
    for i in range(acts.count()):
      expect(acts.nth(i)).to_be_disabled()
    expect(d.locator('[data-do="close"]')).to_be_enabled()
    self.assertEqual(drop_errors(pg, 404), [])

  def test_api_answers_404(self):
    with self.assertRaises(urllib.error.HTTPError) as e:
      self.sb.get("/api/cell?code=nope&machine=local%25default")
    self.assertEqual(e.exception.code, 404)
    err = json.loads(e.exception.read())["error"]
    self.assertTrue(err.startswith("No code 'nope'"), err)  # (not a KeyError, not a 500)


class GoneWithHistoryTest(PageTest):
  """A cell whose code was removed after a build of it: its history stays readable, it says why, nothing to do."""
  study = False

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      sb = cls.sb
      cls.bid = wait_build(sb, queue(sb, "demo"))["id"]
      (sb.cfg_dir / "codes/demo.toml").unlink()
    except BaseException:
      cls.tearDownClass()
      raise

  def test_api_keeps_its_builds(self):
    r = self.sb.get("/api/cell?code=demo&machine=local%25default")
    self.assertTrue(r["gone"].startswith("No code 'demo'"), r["gone"])
    self.assertIsNone(r["cell"])
    self.assertEqual([b["id"] for b in r["builds"]], [self.bid])

  def test_page_shows_gone_with_history(self):
    pg = self.open("#demo@local%25default")
    d = pg.locator("#detail .detail")
    expect(d.locator(".badge.s-gone")).to_have_text("gone")
    expect(d.locator(".banner.err").first).to_contain_text("No code 'demo'")
    expect(d.locator(f'.hist [data-b="{self.bid}"]')).to_have_count(1)
    expect(d.locator('[data-do="update"]')).to_be_disabled()


class FailedLoadTest(PageTest):
  """The cell's detail could not be loaded (a 500): it says so, with Try again; not 'Never built.'."""
  study = False

  def test_failed_load_then_try_again(self):
    pg = self.open("")
    expect(cell(pg).locator(".badge")).to_have_text("never built")
    pg.route("**/api/cell*", lambda r: r.fulfill(status=500, content_type="application/json", body='{"error": "boom"}'))
    cell(pg).locator(".badge").click()
    d = pg.locator("#detail .detail")
    expect(d.locator(".banner.err")).to_contain_text("Could not load it: boom")
    again = d.locator('[data-do="reload"]')
    expect(again).to_have_text("Try again")
    expect(d).not_to_contain_text("Never built.")
    expect(d.locator('[data-do="update"]')).to_be_disabled()
    pg.unroute("**/api/cell*")
    again.click()
    expect(d).to_contain_text("Never built.")
    expect(d.locator('[data-do="update"]')).to_be_enabled()
    self.assertEqual(drop_errors(pg, 500), [])


class RenderErrorTest(PageTest):
  """A code whose build cannot be made (its render fails): Update says why and is disabled, in the cell and the detail."""
  study = False

  @classmethod
  def prepare(cls, sb):
    git_code(sb, "hides", {"CMakeLists.txt": "project(hides NONE)\n"})
    with open(sb.cfg_dir / "codes/hides.toml", "a") as f:
      f.write("[codes.hides.vars]\nprefix = \"x\"\n")

  def test_update_disabled_with_why(self):
    c = self.sb.get("/api/state")["rows"]
    c = next(r for r in c if r["code"] == "hides")["cells"]["local%default"]
    self.assertTrue(c["error"])
    self.assertEqual(c["stages"]["update"], c["error"])
    pg = self.open("")
    btn = cell(pg, "hides").locator("button[data-build]")
    expect(btn).to_be_disabled()
    expect(btn).to_have_attribute("title", c["error"])
    cell(pg, "hides").locator(".badge").click()
    d = pg.locator("#detail .detail")
    expect(d.locator(".banner.err").first).to_contain_text(c["error"])
    up = d.locator('[data-do="update"]')
    expect(up).to_be_disabled()
    expect(up).to_have_attribute("title", c["error"])


# the matrix's selected cell in its box's sight (right of the sticky code columns, within the box), and the detail's
# top in the window's, below the sticky header
SEL_SHOWN = """() => {
  const w = document.querySelector('.mwrap'), c = document.querySelector('td.cell.sel'), d = document.querySelector('#detail');
  if (!c || !d.querySelector('.detail')) return false;
  const wr = w.getBoundingClientRect(), r = c.getBoundingClientRect(), hdr = document.querySelector('header').offsetHeight;
  const code = c.parentElement.querySelector('td.code') || document.querySelector('#matrix td.code');
  const top = d.getBoundingClientRect().top;
  return r.left >= code.getBoundingClientRect().right - 1 && r.right <= wr.left + w.clientWidth + 1
    && top >= hdr - 1 && top < innerHeight;
}"""


class RevealTest(PageTest):
  """demo on seven machines in a small window (the matrix scrolls sideways), demo@m6 built: a cell opened from the URL
  or from Recent is brought into sight, in the matrix's box and its detail below the header, also when it wraps."""
  study = False
  viewport = {"width": 1000, "height": 700}
  FAR = 'td.cell[data-code="demo"][data-machine="m6%default"]'

  @classmethod
  def prepare(cls, sb):
    for i in range(1, 7):
      sb.write(f"machines/m{i}.toml", f"""\
        [machines.m{i}]
        root = "{sb.tmp / f'root-m{i}'}"
        [machines.m{i}.envs.default]
        """)
    sb.write("codes/demo.toml", f"""\
      [codes.demo]
      path = "{sb.code}"
      machines = ["local", "m1", "m2", "m3", "m4", "m5", "m6"]
      build_system = "cmake"
      """)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.b = wait_build(cls.sb, cls.sb.post("/api/build", {"builds": [{"code": "demo", "machine": "m6%default"}]})["ids"][0])
      assert cls.b["state"] == "done", cls.b
    except BaseException:
      cls.tearDownClass()
      raise

  def assertFarOff(self, pg):
    """The m6 cell is out of the matrix box's sight as the page opens (else the tests would show nothing)."""
    expect(pg.locator(self.FAR)).to_have_count(1)
    self.assertTrue(pg.evaluate(f"""() => {{ const w = document.querySelector('.mwrap');
      return document.querySelector('{self.FAR}').getBoundingClientRect().left > w.getBoundingClientRect().left + w.clientWidth; }}"""))

  def test_deep_link_reveals_cell(self):
    pg = self.open("")
    self.assertFarOff(pg)
    pg = self.open("#demo@m6%25default")
    expect(pg.locator(self.FAR)).to_have_class(re.compile(r"\bsel\b"))
    pg.wait_for_function(SEL_SHOWN)
    left = pg.evaluate("document.querySelector('.mwrap').scrollLeft")
    self.assertGreater(left, 0)
    page_modules(pg)
    pg.evaluate("shipyard.revealSel()")  # (in sight already: nothing moves)
    self.assertEqual(pg.evaluate("document.querySelector('.mwrap').scrollLeft"), left)

  def test_build_route_reveals_cell(self):
    pg = self.open(f"#/build/{self.b['id']}")
    expect(pg.locator(self.FAR)).to_have_class(re.compile(r"\bsel\b"))
    pg.wait_for_function(SEL_SHOWN)

  def test_recent_click_scrolls_matrix(self):
    pg = self.open("")
    self.assertFarOff(pg)
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    pg.locator(f'#recent tr[data-id="{self.b["id"]}"] td').first.click()
    expect(pg.locator(self.FAR)).to_have_class(re.compile(r"\bsel\b"))
    pg.wait_for_function(SEL_SHOWN)
    self.assertGreater(pg.evaluate("document.querySelector('.mwrap').scrollLeft"), 0)

  def test_header_offset_when_it_wraps(self):
    pg = self.open("")
    pg.set_viewport_size({"width": 460, "height": 700})  # (the config path is cut to fit: the nav and the chips wrap it)
    pg.wait_for_function("() => document.querySelector('header').offsetHeight > 60")  # (two lines)
    pg.wait_for_function("() => getComputedStyle(document.documentElement).getPropertyValue('--hdr')"
                         " === document.querySelector('header').offsetHeight + 'px'")
    pg.locator("#matrix td.cell .cl").first.click()  # (as narrow, a phone's matrix: the cell's sheet, its line)
    pg.locator("#msheet .shl").first.click()
    expect(pg.locator("#detail .detail h3")).to_have_accessible_name("demo@local%default")
    pg.wait_for_function("""() => { const h = document.querySelector('#detail .detail h3').getBoundingClientRect().top;
      return h >= document.querySelector('header').offsetHeight && h < innerHeight; }""")

  def test_motion_reduced(self):
    pg = self.open("")
    page_modules(pg)
    self.assertEqual(pg.evaluate("shipyard.motion()"), "smooth")
    pg.emulate_media(reduced_motion="reduce")
    self.assertEqual(pg.evaluate("shipyard.motion()"), "auto")

  def test_fit_height(self):
    """fitHeight: the box ends a gap above the first screen's bottom, the page scrolled or not; not below its floor."""
    pg = self.open("")
    page_modules(pg)
    fit = """() => { const w = document.querySelector('.mwrap'); shipyard.fitHeight(w);
      return [parseFloat(w.style.maxHeight), innerHeight - (w.getBoundingClientRect().top + scrollY) - 16]; }"""
    got, want = pg.evaluate(fit)
    self.assertAlmostEqual(got, want, delta=1)
    pg.evaluate("window.scrollTo(0, 200)")
    got2, want2 = pg.evaluate(fit)
    self.assertAlmostEqual(got2, want, delta=1)
    pg.set_viewport_size({"width": 1000, "height": 400})
    self.assertEqual(pg.evaluate(fit)[0], 300)


if __name__ == "__main__":
  unittest.main()
