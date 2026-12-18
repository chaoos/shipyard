"""Activity's Needs attention: a Try that failed (Try again makes it go, through its dialog and the one of a machine not verified),
a Run done and not looked at (Open: looked at, gone), the builds done in one item (folded out, All looked at), Dismiss and Show
again, the number beside Activity, the red badge beside the study in the list."""

import contextlib
import re
import sqlite3
import time

from tests.e2e.base import PageTest, expect


class AttentionTest(PageTest):
  study = False

  @classmethod
  def prepare(cls, sb):
    d = sb.add_study("alpha")
    f = d / "study.toml"
    f.write_text(f.read_text().replace('name = "alpha"\n', 'name = "alpha"\ntitle = "Alpha study"\n'))
    with sb.patched_env():
      y = sb.yard()  # (the log begins: what ends after it is news)
      try:
        now = time.time()
        cls.bad = y.x("INSERT INTO batches (study, kind, created) VALUES ('alpha', 'try', ?)", (now,))[0]
        cls.failed = sb.add_run(y, "alpha", "n=1", "failed", exit_code="15:0", finished=now, batch=cls.bad)
        cls.ok = y.x("INSERT INTO batches (study, kind, created) VALUES ('alpha', 'run', ?)", (now,))[0]
        sb.add_run(y, "alpha", "n=2", "completed", finished=now, batch=cls.ok)
        cls.builds = [y.x("INSERT INTO builds (code, machine, variant, state, kind, started, finished) VALUES ('demo', 'local%default', 'default', 'done', ?, ?, ?)",
                          (kind, now - 60, now))[0] for kind in ("configure", "install")]
      finally:
        y.db.close()

  def db(self):
    return contextlib.closing(sqlite3.connect(self.sb.state / "shipyard.sqlite"))

  def test_items_and_what_deals_with_them(self):
    pg = self.open_start()
    attn = pg.locator("#act-attn-body")
    bad, ok, builds = (attn.locator(f'li[data-item="{k}"]') for k in (f"batch:{self.bad}", f"batch:{self.ok}", "builds"))
    expect(bad).to_contain_text(f"Alpha study: Try #{self.bad}: 1 run failed (exit 15)")
    expect(ok).to_contain_text(f"Alpha study: Run #{self.ok} done: 1 ✓")
    expect(builds).to_contain_text("2 builds finished")
    expect(pg.locator("#nav-attn")).to_have_text("3")
    expect(pg.locator("#nav-activity")).to_have_attribute("aria-label", "Activity, 3 things need you: Needs attention")
    # the builds: folded out, each a link to its log; All looked at: gone
    builds.locator("[data-attnfold]").click()
    expect(builds.locator("ul.attnb li a")).to_have_text([f"install {self.builds[1]}: demo on local%default", f"configure {self.builds[0]}: demo on local%default"])
    builds.locator('[data-attn="looked"]').click()
    expect(builds).to_have_count(0)
    expect(pg.locator("#nav-attn")).to_have_text("2")
    # dismissed: hidden, said; Show again
    bad.locator("[data-attnoff]").click()
    expect(bad).to_have_count(0)
    attn.locator("[data-attngone]").click()
    expect(attn.locator("li.gone")).to_contain_text(f"Try #{self.bad}")
    attn.locator("li.gone [data-attnback]").click()
    expect(bad).to_be_visible()
    expect(attn.locator("[data-attngone]")).to_have_count(0)
    # the red badge beside the study; Open: looked at, out of the list (the failure stays)
    ok.locator('[data-attn="open"]').click()
    expect(pg).to_have_url(re.compile(rf"#/runs/alpha/runs\?batch={self.ok}$"))
    expect(pg.locator("#run-list a.item", has_text="Alpha study").locator(".ucount.att")).to_be_visible()
    pg.locator("#nav-activity").click()
    expect(ok).to_have_count(0)
    expect(bad).to_be_visible()
    with self.db() as db:
      self.assertEqual(db.execute("SELECT key FROM event_seen WHERE key LIKE 'batch:%' ORDER BY key").fetchall(), [(f"batch:{self.ok}",)])
    # Try again: its dialog, the machine not verified asked too; the run in again: gone (looked at: not there as done either)
    bad.locator('[data-attn="again"]').click()
    dl = pg.locator("dialog[open]")
    expect(dl).to_contain_text("The run that failed once more")
    dl.locator('button[value="ok"]').click()
    ask = pg.locator("dialog[open]", has_text="Not verified")
    ask.locator('button[value="anyway"]').click()
    expect(bad).to_have_count(0)
    with self.db() as db:
      self.assertEqual(db.execute("SELECT COUNT(*) FROM runs WHERE study='alpha' AND slug='n=1' AND id > ?", (self.failed,)).fetchone()[0], 1)
    self.assertNoPageErrors(pg)
