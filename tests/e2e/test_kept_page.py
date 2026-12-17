"""The study's answers the server keeps (kept.py), in the page: one unchanged comes without its body, what is shown is said
to be worked out anew meanwhile, and the new one is drawn once it is there."""

from __future__ import annotations
import time
import unittest

from tests.e2e.base import PageTest, expect, page_modules, patched

CHIP, LIST = "#run-view [data-working]", "#run-items a.item"


class KeptPageTest(PageTest):
  def worked_out(self, pg, glob):
    """The server's answers to glob as ones being worked out anew; returns their number so far (a list)."""
    n = []
    def handle(route):
      n.append(1)
      r = route.fetch(headers={k: v for k, v in route.request.headers.items() if k != "if-none-match"})
      route.fulfill(response=r, headers={**r.headers, "x-shipyard-working": "1", "x-shipyard-at": str(time.time() - 60)})
    pg.route(glob, handle)
    return n

  def test_unchanged_without_body(self):
    pg = self.open("#/runs/demo", wait="#run-view table")
    page_modules(pg)
    got = []
    pg.on("response", lambda r: "/api/stud" in r.url and got.append((r.url.partition("/api/")[2].partition("?")[0], r.status)))
    def again():  # (the list's counts may still be worked out, the first time)
      got.clear()
      pg.evaluate("shipyard.loadRun('open')")
      return sorted(set(got))
    self.sb.wait_for(lambda: again() == [("studies", 304), ("study/demo", 304)], 15, every=0.1)
    expect(pg.locator(LIST)).to_have_count(1)

  def test_said_meanwhile_then_drawn(self):
    """The chip beside the title, the list's counts too; what is new drawn as soon as the server says so, well before the next poll."""
    pg = self.open("#/runs/demo", wait="#run-view table")
    expect(pg.locator(CHIP)).to_be_hidden()
    n = self.worked_out(pg, "**/api/study/demo?*")
    page_modules(pg)
    pg.evaluate("shipyard.loadRun('open')")
    expect(pg.locator(CHIP)).to_be_visible()
    self.assertIn("as of", pg.locator(CHIP).get_attribute("title"))
    self.sb.wait_for(lambda: pg.wait_for_timeout(100) or len(n) > 2, 10, every=0, msg="asked again soon")
    pg.unroute("**/api/study/demo?*")
    toml = self.sb.studies / "demo" / "study.toml"
    was = toml.read_text()
    self.addCleanup(toml.write_text, was)
    toml.write_text(was.replace("[1, 2]", "[1, 2, 3]"))
    expect(pg.locator(CHIP)).to_be_hidden(timeout=8000)
    expect(pg.locator("#run-view .chips.counts")).to_contain_text("3", timeout=8000)

  def test_none_known_yet(self):
    """The first time: loading, the study's counts in the list '…', then what there is."""
    def setup(pg):
      pg.route("**/api/study/demo?*", lambda r: r.fulfill(status=202, json={"working": True}))
    pg = self.open("#/runs/demo", wait=LIST, setup=setup)
    expect(pg.locator("#run-view .pulse")).to_be_visible()
    expect(pg.locator(CHIP)).to_be_visible()
    pg.unroute("**/api/study/demo?*")
    expect(pg.locator("#run-view table").first).to_be_visible(timeout=6000)
    expect(pg.locator(CHIP)).to_be_hidden()

  def test_counts_not_known_yet(self):
    pg = self.open("#/runs", wait=LIST, setup=lambda p: patched(p, "**/api/studies?*", lambda d: d["studies"][0].update(counts=None, done=None, working=True)))
    expect(pg.locator(LIST + " > .meta")).to_have_text("…")

  def test_an_action_is_waited_for(self):
    """After an action of the user's the new one is asked for (now=1), not by a poll nor on opening."""
    pg = self.open("#/runs/demo", wait="#run-view table")
    page_modules(pg)
    asked = []
    pg.on("request", lambda r: "/api/study/demo?" in r.url and asked.append(r.url.partition("?")[2]))
    for how in ("true", "'open'"):
      pg.evaluate(f"shipyard.loadRun({how})")
    self.assertEqual(asked[:2], ["kept=1&now=1", "kept=1"])


if __name__ == "__main__":
  unittest.main()
