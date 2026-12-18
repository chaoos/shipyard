"""Accept as current on the page: what changed of one run, accepted, its badge and view, undone; of the runs shown (a Try or
Run, the points chosen) those of the same change together; a change made meanwhile; Run… does not ask for them."""

import json
import re
import unittest

from tests.e2e.base import PageTest, expect
from tests.support import DEMO_JOB

STUDY = 'name = "{}"\ncode = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\nrepeats = 2\n\n[axes]\nn = [1, 2]\n'
NOW = DEMO_JOB.replace("{env}\n", "{env}\necho now\n")


class AcceptPageTest(PageTest):
  """n=1 run with a job script of before (Run), n=1 and n=2 with the one before the last change (Try): of each test a study of its own."""

  def ran(self, name):
    from shipyard.runs.helpers import run_texts
    self.name = name
    y, ids = self.sb.yard(), []
    try:
      self.batches = [y.x("INSERT INTO batches (study, kind, created) VALUES (?, ?, ?)", (name, k, 1765800000 + i))[0] for i, k in enumerate(("run", "try"))]
      for i, (slug, b, script) in enumerate((("n=1", 0, DEMO_JOB.replace("{env}", "export OLD=1\n{env}")), ("n=1", 1, DEMO_JOB), ("n=2", 1, DEMO_JOB))):
        self.sb.add_study(name, STUDY.format(name), script=script)
        ids.append(self.sb.add_run(y, name, slug, queued=1765800000 + i, batch=self.batches[b], copied="{}", asked="[]", metrics="{}"))
        s, r = y.study(name), y.one("SELECT * FROM runs WHERE id=?", (ids[-1],))
        run = next(x for x in y.runs_of(s)[0] if x["point"]["slug"] == slug)
        root = y.root(y.machine(r["target"]), resolve=False) or y.machine(r["target"]).root_expr
        t = run_texts(y.resolve_run(s, {"id": "new", "target": r["target"], "instance": run["instance"], "rep": 1, "res": {}, "point": run["point"]}, root, None), root)
        env = {**json.loads(r["run_env"]), "fp_src": {"files": {k: y.blob_put(v) for k, v in t["files"].items()}, "env": t["env"], "sbatch": t["sbatch"]}}
        y.x("UPDATE runs SET run_env=? WHERE id=?", (json.dumps(env), ids[-1]))
        y.local_run_dir(s, r).mkdir(parents=True)
    finally:
      y.db.close()
    self.sb.add_study(name, STUDY.format(name), script=NOW)
    return ids

  def page(self, hash_="/runs"):  # (a run: its own tab)
    return self.open(f"#/runs/{self.name}{hash_}", wait="#run-detail #run-head" if hash_.startswith("/run/") else "#run-view td.rc")

  def toast(self, pg):
    return pg.locator("#toasts .tmsg").last

  def choose_all(self, pg):
    """Every cell (the corner), and the runs of n=1 below its row: its 3 runs."""
    pg.locator("#run-view [data-older]").click()
    pg.locator("#run-view input[data-ptsel-all]").click()
    for tick in pg.locator("#run-view tr.older input[data-rsel]").all():
      tick.check()
    expect(pg.locator("#run-view .cmdbar .said")).to_contain_text("3 chosen")

  def test_a_one_run(self):
    """From its view: what changed, accepted: its badge there and in its cell, the counts, when; undone from its line."""
    _, two, _ = self.ran("aa")
    pg = self.page(f"/run/{two}")
    view, dlg = pg.locator("#run-detail"), pg.locator("#old-dlg")
    expect(pg.locator("#run-view .chips.counts").first).to_have_text(re.compile("2 outdated.*4 to run"))
    view.get_by_role("button", name="Accept as current…").press("Enter")
    expect(dlg.locator(".da")).to_contain_text("+echo now")
    dlg.get_by_role("button", name="Accept as current").click()
    expect(self.toast(pg)).to_have_text("1 run accepted as current")
    expect(pg.locator("#run-head")).to_be_focused()
    expect(view.locator(".runnow")).to_contain_text("accepted as current, though the job script or its files changed (what changed)")
    expect(view.locator(".runhist")).to_have_text(re.compile(r" · accepted as current .*\d"))
    expect(view.get_by_role("button", name="Accept as current…")).to_have_count(0)
    pg.locator('[data-rtab="runs"]').click()
    expect(pg.locator(f'#run-view td.rc[data-rid="{two}"] .badge')).to_have_text(["completed", "accepted"])
    expect(pg.locator(f'#run-view td.rc[data-rid="{two}"] .rcnt')).to_contain_text("r1 · 1/2")
    expect(pg.locator("#run-view .chips.counts").first).to_have_text(re.compile("1 completed.*1 outdated.*3 to run"))
    expect(pg.locator('#run-view .cmdbar [data-cmd="run"]')).to_have_text("Run…3")
    pg.locator('[data-rtab="results"]').click()
    expect(pg.locator("#run-view table.runs .badge.accepted")).to_have_count(1)
    pg.locator("#run-view .badge.accepted").click()
    expect(dlg.locator("h4")).to_have_text(f"Run {two}: accepted as current")
    pg.keyboard.press("Escape")
    pg.locator(f'[role=tab][data-rtab="run:{two}"]').click()
    view.get_by_role("button", name="Undo").click()
    expect(self.toast(pg)).to_have_text("1 run outdated again")
    pg.locator('[data-rtab="runs"]').click()
    expect(pg.locator(f'#run-view td.rc[data-rid="{two}"] .badge')).to_have_text(["completed", "outdated"])

  def test_b_of_those_shown(self):
    """All chosen: each change with its runs, none ticked; a point's; a Try's shown, one change: ticked; undone of several (⋯)."""
    self.ran("ab")
    pg, sent = self.page(), []
    pg.on("request", lambda r: r.url.endswith("/accept") and sent.append(r.post_data_json))
    bar, dlg = pg.locator('#run-view .cmdbar [data-cmd="accept"]'), pg.locator("#old-dlg")
    expect(bar).to_be_disabled()  # (nothing chosen, every run shown)
    self.choose_all(pg)
    expect(bar).to_have_text("Accept…3")
    bar.click()
    expect(dlg.locator(".chg > label")).to_have_text([re.compile("2 runs"), re.compile("1 run")])
    expect(dlg.locator(".chg").first.locator("summary")).to_contain_text("the others: the same change")
    expect(dlg.locator("[data-go]")).to_be_disabled()
    expect(dlg.locator("[data-gsum]")).to_have_text("tick a change")
    pg.keyboard.press("Escape")
    pg.locator('#run-view [data-run="clearsel"]').click()
    pg.locator('#run-view input[data-ptsel="n=2"]').check()
    expect(bar).to_have_text("Accept…1")
    pg.locator('#run-view [data-run="clearsel"]').click()
    pg.locator("#run-batch").select_option(str(self.batches[1]))
    expect(bar).to_have_text("Accept…2")
    bar.click()
    expect(dlg.locator("[data-gi]")).to_be_checked()
    dlg.locator("[data-go]").click()
    expect(self.toast(pg)).to_have_text("2 runs accepted as current")
    expect(pg.locator("#run-view td.rc .badge.accepted")).to_have_count(2)
    expect(pg.locator("#run-batch option:checked")).to_contain_text("2 runs ✓ (accepted)")
    expect(bar).to_be_disabled()
    expect(bar).to_have_attribute("title", re.compile(r"^None of the runs of Try #\d+ is outdated"))
    pg.locator("#run-view .cmore summary").click()
    undo = pg.locator('#run-view .cmenu [data-cmd="unaccept"]')
    expect(undo).to_have_text("Undo accepted…2")
    undo.click()
    dlg.get_by_role("button", name="Undo").click()
    expect(self.toast(pg)).to_have_text("2 runs outdated again")
    expect(pg.locator("#run-view td.rc .badge.s-stale")).to_have_count(2)
    self.assertEqual([x["undo"] for x in sent], [False, True])

  def test_c_one_that_failed(self):
    """Not offered, where it changes nothing: not in its view, nor of those shown; what changed is. Where its files still are, when
    they could not be moved."""
    one, two, three = self.ran("ad")
    y = self.sb.yard()
    try:
      y.x("UPDATE runs SET state='failed' WHERE id=?", (two,))
      root = y.study(self.name).path.parent
      (root / "real/r1").mkdir(parents=True)
      y.x("INSERT INTO moves (run, old_run, old_study, old_rep, src, dest, done) VALUES (?, ?, ?, 1, 'real/r1', '', 0)", (two, two, self.name))
    finally:
      y.db.close()
    pg = self.page(f"/run/{two}")
    view, dlg = pg.locator("#run-detail"), pg.locator("#old-dlg")
    expect(view.locator(".runnow").first).to_contain_text("outdated")
    expect(view.get_by_role("button", name="Accept as current…")).to_have_count(0)
    expect(view.locator(".runnow", has_text="still where they were before")).to_contain_text("real/r1")
    pg.locator('[data-rtab="runs"]').click()
    self.choose_all(pg)
    acc = pg.locator('#run-view .cmdbar [data-cmd="accept"]')
    expect(acc).to_have_attribute("data-accept", re.compile(f"^({one},{three}|{three},{one})$"))
    expect(acc).to_have_attribute("title", re.compile(r"; left out: 1 of the 3 chosen: 1 failed or cancelled: does not count anyway$"))
    pg.locator('#run-view [data-run="clearsel"]').click()
    pg.locator(f'[role=tab][data-rtab="run:{two}"]').click()
    view.locator("a[data-outdated]").click()
    expect(dlg.locator(".da")).to_contain_text("+echo now")
    expect(dlg.locator(".oldact")).to_have_text("It did not complete: it does not count either way.")
    expect(dlg.locator("[data-go]")).to_have_count(0)

  def test_d_changed_meanwhile(self):
    """The study changed after what changed was shown: not accepted, shown as it is now."""
    _, two, _ = self.ran("ac")
    pg = self.page()
    dlg = pg.locator("#old-dlg")
    pg.locator(f'#run-view td.rc[data-rid="{two}"] .badge.oldb').click()
    expect(dlg.locator(".da")).to_contain_text("+echo now")
    self.sb.add_study(self.name, STUDY.format(self.name), script=NOW.replace("echo now", "echo later"))
    dlg.locator("[data-go]").click()
    expect(self.toast(pg)).to_contain_text("1 run changed again since: look again")
    expect(dlg.locator(".da")).to_contain_text("+echo later")
    expect(pg.locator("#run-view .badge.accepted")).to_have_count(0)


if __name__ == "__main__":
  unittest.main()
