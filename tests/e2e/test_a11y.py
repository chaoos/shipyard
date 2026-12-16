"""The page by keyboard and by its names: what opens something is a link with the URL of it (a click, Enter, another tab);
the browser tab's title says what is open, what runs and what failed."""

from tests.e2e.base import PageTest, expect, page_modules
from tests.e2e.test_builds_page import SLOW_CMAKE, git_code, kill_sleep


class OpenersTest(PageTest):
  study = False

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.old, cls.new = (cls.build(cls)[0]["id"] for _ in range(2))
    except BaseException:
      cls.tearDownClass()
      raise

  def detail(self):
    pg = self.open("#demo@local%25default", wait=f'#detail .hist a[data-b="{self.old}"]')
    self.shown(pg, self.new)
    return pg

  def entry(self, pg, build):
    return pg.locator(f'#detail .hist a[data-b="{build}"]')

  def shown(self, pg, build):
    expect(pg.locator("#detail .hist a.on")).to_have_attribute("data-b", str(build))

  def at(self, pg):
    return pg.evaluate("[location.hash, history.length]")

  def test_history_entries(self):
    """Each entry of History a link: the one the cell opens on the cell's, an older one #/build/ID; picked: a new entry
    of the browser's history, once; a reload and Back show what the URL says."""
    pg = self.detail()
    expect(pg.locator("#detail .hist a")).to_have_count(2)
    expect(self.entry(pg, self.old)).to_have_attribute("href", f"#/build/{self.old}")
    expect(self.entry(pg, self.new)).to_have_attribute("href", "#demo@local%25default")
    n = self.at(pg)[1]
    self.entry(pg, self.old).click()
    self.shown(pg, self.old)
    self.assertEqual(self.at(pg), [f"#/build/{self.old}", n + 1])
    pg.locator('#detail [data-tab="env"]').click()
    self.entry(pg, self.old).click()  # (the one shown: nothing)
    expect(pg.locator('#detail [data-tab="env"]')).to_have_attribute("aria-selected", "true")
    self.assertEqual(self.at(pg), [f"#/build/{self.old}?tab=env", n + 1])
    pg.reload()
    self.shown(pg, self.old)
    pg.go_back()
    self.shown(pg, self.new)
    self.assertEqual(self.at(pg)[0], "#demo@local%25default")

  def test_history_by_keyboard(self):
    """Enter on an entry: shown, the focus still on it, also once a new build is the one the cell opens on."""
    pg = self.detail()
    self.entry(pg, self.old).focus()
    pg.keyboard.press("Enter")
    self.shown(pg, self.old)
    expect(self.entry(pg, self.old)).to_be_focused()
    self.entry(pg, self.new).focus()
    def cell(route):  # (the cell as after another build)
      r = route.fetch()
      d = r.json()
      d["builds"].insert(0, {**d["builds"][0], "id": self.new + 100})
      route.fulfill(response=r, json=d)
    pg.route("**/api/cell?*", cell)
    page_modules(pg)
    pg.evaluate("shipyard.loadCell()")
    expect(self.entry(pg, self.new)).to_have_attribute("href", f"#/build/{self.new}")
    expect(self.entry(pg, self.new)).to_be_focused()

  def test_history_in_another_tab(self):
    pg = self.detail()
    was = self.at(pg)
    with pg.context.expect_page() as other:
      self.entry(pg, self.old).click(modifiers=["Control"])
    self.assertTrue(other.value.url.endswith(f"/#/build/{self.old}"), other.value.url)
    self.shown(other.value, self.old)
    other.value.close()
    self.assertEqual(self.at(pg), was)
    self.shown(pg, self.new)

  def test_recent(self):
    """Recent: a link in each row, its only stop of Tab; Enter: that build."""
    pg = self.open("", wait="#recent tr[data-id]")
    for b in (self.old, self.new):
      expect(pg.locator(f'#recent tr[data-id="{b}"] a[href="#/build/{b}"]')).to_have_count(1)
      expect(pg.locator(f'#recent tr[data-id="{b}"] :is(a, button, [tabindex])')).to_have_count(1)
    pg.locator(f'#recent a[href="#/build/{self.old}"]').focus()
    pg.keyboard.press("Enter")
    self.shown(pg, self.old)
    self.assertEqual(self.at(pg)[0], f"#/build/{self.old}")

  def test_update_button_named(self):
    """The Update of a cell says of what (a folded group's: test_builds_page.py)."""
    pg = self.open("", wait="#matrix td.cell")
    expect(pg.get_by_role("button", name="Update demo@local%default", exact=True)).to_have_count(1)


class TitleTest(PageTest):
  """The browser tab's title: the view, what is open in it (by title), also as it changes without another view."""

  @classmethod
  def prepare(cls, sb):
    git_code(sb, "7", {"CMakeLists.txt": "project(seven NONE)\n"})
    sb.set_title("codes", "7", "Seven")
    d = sb.add_study("named")
    (d / "study.toml").write_text('title = "A sweep"\n' + (d / "study.toml").read_text())
    y = sb.yard()
    try:
      cls.run_id = sb.add_run(y, "named", "n=1")
    finally:
      y.db.close()

  def test_builds(self):
    old, new = (self.build()[0]["id"] for _ in range(2))
    pg = self.open("")
    expect(pg).to_have_title("Builds — Shipyard")
    pg.locator('#matrix td.cell[data-code="demo"] a.cl').click()
    expect(pg).to_have_title("demo@local%default · Builds — Shipyard")
    pg.locator(f'#detail .hist a[data-b="{old}"]').click()  # (not the one the cell opens on: said)
    expect(pg).to_have_title(f"demo@local%default build {old} · Builds — Shipyard")
    pg.locator(f'#detail .hist a[data-b="{new}"]').click()
    expect(pg).to_have_title("demo@local%default · Builds — Shipyard")
    pg.keyboard.press("Escape")
    expect(pg).to_have_title("Builds — Shipyard")
    pg = self.open("#7@local%25default")
    expect(pg).to_have_title("Seven@local%default · Builds — Shipyard")

  def test_runs(self):
    pg = self.open("#/runs/demo")
    expect(pg).to_have_title("demo · Runs — Shipyard")
    pg.locator('#run-list a.item[href="#/runs/named"]').click()
    expect(pg).to_have_title("A sweep · Runs — Shipyard")
    pg.locator(f'#run-view .rc[data-rid="{self.run_id}"] a.rclink').click()
    expect(pg).to_have_title(f"A sweep run {self.run_id} · Runs — Shipyard")
    pg.locator('#run-view [data-rtab="builds"]').click()
    expect(pg).to_have_title("A sweep · Runs — Shipyard")
    pg.locator("#run-list [data-rnew]").click()
    expect(pg).to_have_title("New study · Runs — Shipyard")

  def test_config(self):
    pg = self.open("#/config")
    expect(pg).to_have_title("Configuration — Shipyard")
    pg.locator('#cfg-list a.item[href="#/config/codes/demo"]').click()
    expect(pg).to_have_title("code demo · Configuration — Shipyard")
    pg.locator('#cfg-list a.item[href="#/config/codes/7"]').click()
    expect(pg).to_have_title("code Seven · Configuration — Shipyard")
    pg = self.open("#/config/machines/_new")
    expect(pg).to_have_title("new machine · Configuration — Shipyard")


class TitleCountsTest(PageTest):
  """What runs, and what failed since it was looked at, at the title's start in every view."""

  @classmethod
  def prepare(cls, sb):
    cls.pidfile = sb.tmp / "slow.pid"
    script = sb.tmp / "wait.sh"
    script.write_text(f'echo $$ > "{cls.pidfile}"\nexec sleep 120\n')
    git_code(sb, "slow", {"CMakeLists.txt": SLOW_CMAKE.format(script=script)})

  def test_counts(self):
    sb = self.sb
    pg = self.open("", wait="#matrix td.cell")  # (before: what finishes later is new)
    expect(pg).to_have_title("Builds — Shipyard")
    bid = sb.post("/api/build", {"builds": [{"code": "slow", "machine": "local%default", "variant": "default"}]})["ids"][-1]
    pid = int(sb.wait_for(lambda: self.pidfile.exists() and self.pidfile.read_text().strip(), 120, msg="the slow build's build step"))
    self.addCleanup(kill_sleep, pid)
    expect(pg).to_have_title("▶1 Builds — Shipyard", timeout=30000)
    pg.locator("#nav-run").click()
    expect(pg).to_have_title("▶1 Runs — Shipyard")
    sb.post(f"/api/build/{bid}/cancel", {})
    expect(pg).to_have_title("✕1 Runs — Shipyard", timeout=30000)  # (cancelled counts as failed, as in the tab Builds)
    pg.locator("#nav-builds").click()
    expect(pg).to_have_title("✕1 Builds — Shipyard")
    pg.locator('#matrix td.cell[data-code="slow"] a.cl').click()
    expect(pg).to_have_title("slow@local%default · Builds — Shipyard")  # (looked at)
