"""The answers the server keeps (kept.py), in the page: one unchanged comes without its body, what is shown is said
to be worked out anew meanwhile, and the new one is drawn once it is there."""

from __future__ import annotations
import time
import unittest

from tests.e2e.base import PageTest, expect, page_modules, patched
from tests.support import git

CHIP, LIST = "#run-view [data-working]", "#run-items a.item"


def worked_out(pg, glob):
  """The server's answers to glob as ones being worked out anew; returns their number so far (a list)."""
  n = []

  def handle(route):
    n.append(1)
    r = route.fetch(headers={k: v for k, v in route.request.headers.items() if k != "if-none-match"})
    try:
      route.fulfill(response=r, headers={**r.headers, "x-shipyard-working": "1", "x-shipyard-at": str(time.time() - 60)})
    except Exception as e:  # (unrouted while it was fetched: let through then)
      if "already handled" not in str(e):
        raise
  pg.route(glob, handle)
  return n


class KeptPageTest(PageTest):
  def test_unchanged_without_body(self):
    pg = self.open("#/runs/demo/points", wait="#run-view table")
    page_modules(pg)
    got = []
    pg.on("response", lambda r: "/api/stud" in r.url and got.append((r.url.partition("/api/")[2].partition("?")[0], r.status)))
    def again():  # (the list's counts may still be worked out, the first time)
      got.clear()
      pg.evaluate("shipyard.loadRun('open')")
      return sorted(set(got))
    self.sb.wait_for(lambda: again() == [("studies", 304), ("study/demo", 304), ("study/demo/points", 304)], 15, every=0.1)
    expect(pg.locator(LIST)).to_have_count(1)

  def test_said_meanwhile_then_drawn(self):
    """The chip beside the title, the list's counts too; what is new drawn as soon as the server says so, well before the next poll."""
    pg = self.open("#/runs/demo/points", wait="#run-view table")
    expect(pg.locator(CHIP)).to_be_hidden()
    n = worked_out(pg, "**/api/study/demo?*")
    page_modules(pg)
    pg.evaluate("shipyard.loadRun('open')")
    expect(pg.locator(CHIP)).to_be_visible()
    self.assertIn("as of", pg.locator(CHIP).get_attribute("title"))
    self.sb.wait_for(lambda: pg.wait_for_timeout(100) or len(n) > 2, 10, every=0, msg="asked again soon")
    toml = self.sb.studies / "demo" / "study.toml"
    was = toml.read_text()
    self.addCleanup(toml.write_text, was)
    toml.write_text(was.replace("[1, 2]", "[1, 2, 3]"))
    pg.unroute("**/api/study/demo?*")  # (after the change: one let through before it would be the last for a while)
    expect(pg.locator(CHIP)).to_be_hidden(timeout=8000)
    expect(pg.locator("#run-view .chips.counts").first).to_contain_text("3", timeout=8000)

  def test_none_known_yet(self):
    """The first time: loading, the study's counts in the list '…', then what there is."""
    working = ("**/api/study/demo?*", "**/api/study/demo/points?*")  # (its points too: else drawn before the pulse is looked for)
    def setup(pg):
      for glob in working:
        pg.route(glob, lambda r: r.fulfill(status=202, json={"working": True}))
    pg = self.open("#/runs/demo/points", wait=LIST, setup=setup)
    expect(pg.locator("#run-view .pulse")).to_be_visible()
    expect(pg.locator(CHIP)).to_be_visible()
    for glob in working:
      pg.unroute(glob)
    expect(pg.locator("#run-view table").first).to_be_visible(timeout=6000)
    expect(pg.locator(CHIP)).to_be_hidden()

  def test_counts_not_known_yet(self):
    pg = self.open("#/runs", wait=LIST, setup=lambda p: patched(p, "**/api/studies?*", lambda d: d["studies"][0].update(counts=None, done=None, working=True)))
    expect(pg.locator(LIST + " > .meta")).to_have_text("…")

  def test_an_action_is_waited_for(self):
    """After an action of the user's the new one is asked for (now=1), not by a poll nor on opening."""
    pg = self.open("#/runs/demo/points", wait="#run-view table")
    page_modules(pg)
    asked = []
    pg.on("request", lambda r: "/api/study/demo?" in r.url and asked.append(r.url.partition("?")[2]))
    for how in ("true", "'open'"):
      pg.evaluate(f"shipyard.loadRun({how})")
    self.assertEqual(asked[:2], ["kept=1&now=1", "kept=1"])


class KeptMatrixTest(PageTest):
  """Builds: the matrix (/api/matrix) beside the state."""
  CELL, SAID = '#matrix td.cell[data-code="demo"]', "#mworking"

  def test_none_known_yet(self):
    """The first time: the page's head and the conversation with the server as ever, the matrix 'loading the builds…', then drawn."""
    pg = self.open("", setup=lambda p: p.route("**/api/matrix?*", lambda r: r.fulfill(status=202, json={"working": True})))
    expect(pg.locator("#cfg")).to_contain_text(str(self.sb.config))
    expect(pg.locator("#matrix .pulse")).to_have_text("loading the builds…")
    expect(pg.locator(self.SAID)).to_be_hidden()
    pg.locator("#mq").fill("de")  # (nothing to draw it with yet: no error)
    pg.unroute("**/api/matrix?*")
    expect(pg.locator(self.CELL)).to_have_count(1, timeout=6000)

  def test_said_meanwhile(self):
    """The last known drawn, said to be worked out anew; asked for again soon, and no more once it is there."""
    pg = self.open("", wait=self.CELL)
    expect(pg.locator(self.SAID)).to_be_hidden()
    n = worked_out(pg, "**/api/matrix?*")
    page_modules(pg)
    pg.evaluate("shipyard.refreshSoon()")
    expect(pg.locator(self.SAID)).to_be_visible()
    self.assertIn("as of", pg.locator(self.SAID).get_attribute("title"))
    expect(pg.locator(self.CELL)).to_have_count(1)
    self.sb.wait_for(lambda: pg.wait_for_timeout(100) or len(n) > 1, 10, every=0, msg="asked again soon")
    pg.unroute("**/api/matrix?*")
    expect(pg.locator(self.SAID)).to_be_hidden(timeout=6000)

  def test_changed_in_the_clone(self):
    """Built, then committed in the clone: stale in the page open within seconds, nothing done there (the clone is
    looked at in the background)."""
    self.assertEqual(self.build()[0]["state"], "done")
    pg = self.open("", wait=self.CELL)
    expect(pg.locator(self.CELL)).to_contain_text("up to date")
    f = self.sb.code / "README"
    f.write_text("more\n")
    git("add", "README", cwd=self.sb.code)
    git("commit", "-q", "-m", "more", cwd=self.sb.code)
    self.addCleanup(git, "reset", "-q", "--hard", "HEAD~1", cwd=self.sb.code)
    expect(pg.locator(self.CELL)).to_contain_text("stale", timeout=20000)


if __name__ == "__main__":
  unittest.main()
