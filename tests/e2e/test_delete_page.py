"""Delete… on the page: of the study, of a Try or Run, of one run: what is offered, with its sizes, nothing ticked; the ones
ticked at a click (outdated, older, failed …); their directories on the machines only when asked; how many runs are no longer
in the study, the same in the header and below the table."""

import json
import time
import unittest

from tests.e2e.base import PageTest, expect

STUDY = 'name = "{}"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\nrepeats = 2\n\n[axes]\nn = [{}]\n'
SCRIPT = "#!/bin/bash\n#SBATCH --time=00:05:00\n{env}\n{launcher} {prefix}/bin/demo --n {n}\n"


class DeletePageTest(PageTest):
  """Of each test a study of its own: a Run of 40 days ago (n=1, n=2: outdated since, the larger), a Try of now (n=1 current,
  n=2 failed, n=2 under way)."""

  def ran(self, name):
    self.name, now = name, time.time()
    self.sb.add_study(name, STUDY.format(name, "1, 2"), script=SCRIPT)
    y = self.sb.yard()
    try:
      self.old, self.new = (y.x("INSERT INTO batches (study, kind, created) VALUES (?, ?, ?)", (name, k, at))[0] for k, at in (("run", now - 40 * 86400), ("try", now)))
      self.ids, self.dirs = [], []
      for i, (slug, b, state) in enumerate((("n=1", self.old, "completed"), ("n=2", self.old, "completed"), ("n=1", self.new, "completed"),
                                            ("n=2", self.new, "failed"), ("n=2", self.new, "running"))):
        if i == 2:
          self.sb.add_study(name, STUDY.format(name, "1, 2"), script=SCRIPT.replace("--n {n}", "--n {n} --again"))
        d = self.sb.root / "studies" / name / "runs/local" / slug / str(i)
        d.mkdir(parents=True)
        (d / "big").write_bytes(b"x" * (200000 if b == self.old else 2000))
        self.ids.append(self.sb.add_run(y, name, slug, state, queued=now - (40 * 86400 if b == self.old else 60) + i, batch=b, run_dir=str(d), copied=json.dumps({"stdout": 1}), asked="[]"))
        self.dirs.append(d)
        here = y.local_run_dir(y.study(name), y.one("SELECT * FROM runs WHERE id=?", (self.ids[-1],)))
        here.mkdir(parents=True)
        (here / "stdout").write_text("ran\n")
    finally:
      y.db.close()

  def left(self):
    d = self.sb.get(f"/api/study/{self.name}")
    return sorted(r["run"]["id"] for r in d["runs"] + d["gone"] if r["run"]), [b["id"] for b in d["batches"]]

  def ticked(self, pg):
    return sorted(pg.eval_on_selector_all("dialog.ask [data-did]:checked", "xs => xs.map(x => +x.dataset.did)"))

  def test_of_the_study(self):
    self.ran("da")
    pg, said = self.open(f"#/runs/{self.name}/runs", wait="#run-view td.rc"), []
    pg.on("dialog", lambda d: (said.append(d.message), d.accept()))
    button = pg.locator('#run-view [data-run="delruns"]')
    expect(button).to_have_text("Delete…")
    button.click()
    dl, go = pg.locator("dialog.ask"), pg.locator("dialog.ask [data-ddel]")
    expect(dl.locator("[data-dsaid]")).to_contain_text("4 runs not under way")
    self.assertEqual(self.ticked(pg), [])
    expect(go).to_be_disabled()
    expect(dl.locator("[data-did]")).to_have_count(5)
    expect(dl.locator(f'[data-did="{self.ids[4]}"]')).to_be_disabled()  # (under way)
    self.assertEqual(dl.locator("[data-dbatch]").evaluate_all("xs => xs.map(x => +x.dataset.dbatch)"), [self.old, self.new])  # (the largest first)
    for kind, n in (("oldb", [0, 1]), ("outdated", [0, 1]), ("failed", [3]), ("all", [0, 1, 2, 3]), ("none", []), ("days", [0, 1])):
      with self.subTest(kind):
        dl.locator(f'[data-dkind="{kind}"]').click()
        self.assertEqual(self.ticked(pg), [self.ids[i] for i in n])
    dl.locator("[data-ddays]").fill("41")
    expect(dl.locator('[data-dn="days"]')).to_have_text("0")
    dl.locator(f'[data-dbatch="{self.old}"]').uncheck()
    self.assertEqual(self.ticked(pg), [])
    dl.locator(f'[data-did="{self.ids[0]}"]').check()
    self.assertTrue(dl.locator(f'[data-dbatch="{self.old}"]').evaluate("x => x.indeterminate"))
    expect(dl.locator("[data-dsum]")).to_contain_text("1 run: ")
    expect(dl.locator("[data-dsum]")).not_to_contain_text("on the machines")
    expect(dl.locator("[data-dthere]")).not_to_be_checked()
    go.click()
    expect(pg.locator("#toasts, .toast").first).to_contain_text("1 run deleted; on the machines their directories stay")
    self.assertEqual(self.left(), (self.ids[1:], [self.new, self.old]))
    self.assertEqual([d.is_dir() for d in self.dirs], [True] * 5)  # (its directory there: not asked for)
    self.assertEqual(said, ["Delete 1 run of da? It cannot be undone."])

  def test_of_a_try_or_run(self):
    """It shown, nothing chosen, the bar's Delete…: all its runs, ticked; with their directories there, when asked; it goes with them."""
    self.ran("db")
    pg, said = self.open(f"#/runs/{self.name}?batch={self.old}", wait="#run-view td.rc"), []
    pg.on("dialog", lambda d: (said.append(d.message), d.accept()))
    expect(pg.locator(".batchbar button:not([data-runsas])")).to_have_count(0)  # (its commands: the bar's; Matrix | List there)
    btn = pg.locator('#run-view .cmdbar [data-cmd="delete"]')
    expect(btn).to_have_text("Delete…2")
    btn.click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_have_text(f"Delete Run #{self.old} of db")
    self.assertEqual(self.ticked(pg), self.ids[:2])
    dl.locator("[data-dthere]").check()
    expect(dl.locator("[data-dsum]")).to_contain_text("on the machines")
    dl.locator("[data-ddel]").click()
    expect(pg.locator("#run-batch")).to_have_value("")
    self.assertEqual(self.left(), (self.ids[2:], [self.new]))
    self.assertEqual([d.is_dir() for d in self.dirs], [False, False, True, True, True])
    self.assertEqual(said, ["Delete 2 runs of db, with their directories on the machines? It cannot be undone."])
    self.assertNotIn("batch=", pg.evaluate("location.hash"))

  def test_of_one_run(self):
    self.ran("dc")
    pg = self.open(f"#/runs/{self.name}/run/{self.ids[2]}", wait="#run-detail")
    pg.locator('#run-detail [data-run="reset1"]').click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("h4")).to_contain_text("Delete the run")
    self.assertEqual(self.ticked(pg), [self.ids[2]])
    pg.keyboard.press("Escape")
    expect(dl).to_have_count(0)
    self.assertEqual(len(self.left()[0]), 5)
    pg.locator('#run-detail [data-run="reset1"]').click()
    dl.locator("[data-ddel]").click()
    expect(pg.locator("#run-detail")).to_have_count(0)
    self.assertNotIn(self.ids[2], self.left()[0])

  def test_no_longer_in_the_study(self):
    """Of 2 runs of n=1 one is not to count: the header says 1, the heading below the table says why it has 2."""
    self.ran("dd")
    self.sb.add_study(self.name, STUDY.format(self.name, "2"), script=SCRIPT)
    self.sb.post(f"/api/study/{self.name}/dont_count", {"runs": [[self.ids[0], None]], "off": True})
    pg = self.open(f"#/runs/{self.name}/runs", wait="#run-view table.gone")
    expect(pg.locator("#run-view .detail .row:has(h3) .badge.gone")).to_have_text("1 no longer in the study")
    expect(pg.locator("#run-view .subhead", has_text="Runs no longer in the study")).to_contain_text("Runs no longer in the study (2, 1 of them not to count)")

  def test_phone_width(self):
    self.viewport = {"width": 420, "height": 900}
    self.ran("de")
    pg = self.open(f"#/runs/{self.name}/runs", wait="#run-view td.rc")
    pg.locator('#run-view [data-run="delruns"]').click()
    expect(pg.locator("dialog.ask [data-dsaid]")).to_contain_text("not under way")
    self.assertLessEqual(pg.evaluate("document.querySelector('dialog.ask').scrollWidth - document.querySelector('dialog.ask').clientWidth"), 0)


if __name__ == "__main__":
  unittest.main()
