"""The page by keyboard and by its names: what opens something is a link with the URL of it (a click, Enter, another tab)."""

from tests.e2e.base import PageTest, expect, page_modules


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
