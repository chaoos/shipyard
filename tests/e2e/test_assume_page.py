"""What the runs there are had of a value the study varies since: asked beside a value added in the form (never of one
renamed), Give them a value… at the runs no longer in the study (some of them, others another), Change… in a run's view."""

import unittest

from tests.e2e.base import PageTest, expect, page_modules

NAME = "ap"


class AssumePageTest(PageTest):
  """ap, n = 1, 2: a run of each, and an older one of n=1."""

  @classmethod
  def prepare(cls, sb):
    for name in (NAME, "fresh", "inone"):
      sb.add_study(name)
    y = sb.yard()
    try:
      cls.ids = [sb.add_run(y, NAME, slug, queued=1765800000 + i) for i, slug in enumerate(("n=1", "n=1", "n=2"))]
    finally:
      y.db.close()

  def form(self, study=NAME):
    pg = self.open(f"#/runs/{study}/settings", wait="#study-form")
    pg.locator('[data-sftab="varies"]').first.click()
    return pg

  def add(self, pg, name, values):
    pg.locator('[data-sadd="axes"]').click()
    r = pg.locator('[data-srow="axes"]').last
    r.locator('[data-r="name"]').fill(name)
    r.locator('[data-r="values"]').fill(values)
    r.locator('[data-r="values"]').blur()
    return r

  def toml(self):
    return (self.sb.studies / NAME / "study.toml").read_text()

  def save(self, pg, said):
    pg.locator("#study-form > .shead [data-ssave]").click()
    expect(pg.locator("#toasts")).to_contain_text(said)

  def gone(self):
    return {r["run"]["id"] for r in self.sb.get(f"/api/study/{NAME}")["gone"]}

  def toast(self, pg, text):
    expect(pg.locator("#toasts")).to_contain_text(text)

  def test_a_none_to_ask(self):
    """A study without runs, a value renamed: nothing asked."""
    pg = self.form("fresh")
    self.add(pg, "q", "1, 2")
    expect(pg.locator('[data-srow="axes"]')).to_have_count(2)
    expect(pg.locator('[data-s^="had."]')).to_have_count(0)
    pg = self.form()
    name = pg.locator('[data-srow="axes"] [data-r="name"]')
    name.fill("size")
    name.blur()
    expect(pg.locator("#study-form > .shead")).to_contain_text("not saved")
    expect(pg.locator('[data-s^="had."]')).to_have_count(0)

  def test_b_not_known(self):
    """A value added, two values typed (marked, not saved), then none: the runs are not in the study, and it says so."""
    pg = self.form()
    self.add(pg, "q", "1, 2")
    had, note = pg.locator('[data-s="had.q"]'), pg.locator("[data-hadnote]")
    expect(pg.locator(".had")).to_contain_text("The 3 runs there are had:")
    expect(note).to_contain_text("not in the study")
    had.fill("2")
    expect(note).to_have_text("they are then runs of its points with that value")
    had.fill("5")
    expect(note).to_contain_text("not one of its values")
    had.fill("1, 2")
    pg.locator("#study-form > .shead [data-ssave]").click()
    expect(pg.locator(".fielderr", has_text="one value, not 1, 2")).to_be_visible()
    self.assertNotIn("q", self.toml().split("[axes]")[1])
    pg.errors[:] = [e for e in pg.errors if "status of 400" not in e]  # (the refusal asked for)
    had.fill("")
    self.save(pg, "Saved")
    self.assertEqual(self.gone(), set(self.ids))

  def test_c_some_one_others_another(self):
    """Of the runs no longer in the study: one given 1, the rest 2."""
    pg = self.open(f"#/runs/{NAME}/runs", wait="table.gone")
    dl = pg.locator("dialog.ask")
    pg.locator("#run-view [data-assume]").click()
    expect(dl.locator("[data-ago]")).to_be_disabled()
    dl.locator('[data-aval][data-v="1"]').click()
    expect(dl.locator("[data-asum]")).to_have_text("tick the runs that had it")
    dl.locator(f'[data-arun="{self.ids[0]}"]').check()
    expect(dl.locator("[data-asum]")).to_have_text("q = 1: 1 run")
    dl.locator("[data-ago]").click()
    self.toast(pg, "1 run given: 1 current")
    expect(pg.locator("table.gone td.rc, table.gone [data-rid]")).to_have_count(2)
    pg.locator("#run-view [data-assume]").click()
    expect(dl.locator("[data-arun]")).to_have_count(2)
    dl.locator("[data-atick='all']").click()
    dl.locator('[data-av="q"]').fill("2")
    dl.locator('[data-av="q"]').press("Enter")
    self.toast(pg, "2 runs given: 2 current")
    expect(pg.locator("table.gone")).to_have_count(0)
    self.assertEqual(self.gone(), set())
    self.assertNotIn("assumed", self.toml())

  def test_d_changed_in_its_view(self):
    """One run's: what it was given, not known again; at phone width too."""
    a = self.ids[0]
    pg = self.open(f"#/runs/{NAME}/run/{a}", wait="#run-detail")
    pg.set_viewport_size({"width": 420, "height": 900})
    line = pg.locator("#run-detail .runnow", has=pg.locator("[data-assume]"))
    expect(line).to_contain_text("q = 1 (given")
    line.locator("[data-assume]").click()
    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 420)
    pg.locator("dialog [data-anone]").check()
    expect(pg.locator("dialog [data-av]")).to_be_disabled()
    pg.locator("dialog [data-ago]").click()
    self.toast(pg, "1 run, not known again: 1 not in the study (the study now varies q too)")
    expect(line).to_contain_text("what it had of it is not known")
    self.assertEqual(self.gone(), {a})

  def test_e_given_with_the_save(self):
    """Another value added, what they had of it typed: in the Summary, then the runs' (the one given no q still not in
    the study); the first one renamed in the same save: theirs follows."""
    pg = self.form()
    self.add(pg, "m", "3, 4")
    pg.locator('[data-s="had.m"]').fill("3")
    name = pg.locator('[data-srow="axes"] [data-r="name"]').nth(1)
    self.assertEqual(name.input_value(), "q")
    name.fill("quda")
    name.blur()
    pg.locator('[data-sftab="summary"]').first.click()
    expect(pg.locator("#sf-summary")).to_contain_text("the runs there are had")
    expect(pg.locator("#sf-summary")).to_contain_text("m = 3")
    self.save(pg, "Saved: 3 runs taken to have had m = 3")
    self.assertEqual(self.gone(), {self.ids[0]})
    d = self.sb.get(f"/api/study/{NAME}")
    lacks = {r["run"]["id"]: r["run"]["lacks"] for r in d["runs"] + d["gone"] if r["run"]}
    self.assertEqual(lacks[self.ids[2]], {"quda": 2, "m": 3})
    self.assertEqual(lacks[self.ids[0]], {"quda": None, "m": 3})

  def test_f_what_is_asked(self):
    """form/had.js: a name added that runs lack; not one the study has, one renamed, one all have of before, nor for
    runs of a value the study has no more. A value as typed: "cg" is cg, 2.0 is 2."""
    n, nq = {"names": ["n"], "more": None, "n": 2}, {"names": ["n", "q"], "more": None, "n": 1}
    form = lambda axes, was=None: {"scaling": {}, "axes": [{"name": a, "values": v} for a, v in axes.items()], "had": {"q": " 1 "}, "was": was or {}}  # noqa: E731
    pg = self.open()
    page_modules(pg)
    for axes, was, runs, orig, want in (
      ({"n": "1", "q": "1, 2"}, {}, [n], {"n": "1"}, [{"q": "1"}, {}]),
      ({"n": "1", "q": "1, 2"}, {}, [n, nq], {"n": "1"}, [{"q": "1"}, {}]),
      ({"n": "1", "q": "1, 2"}, {}, [nq], {"n": "1"}, [{}, {}]),
      ({"n": "1", "q": "1, 2"}, {}, [n], {"n": "1", "q": "1"}, [{}, {}]),
      ({"n": "1", "q": "1, 2"}, {"q": "p"}, [n], {"n": "1", "p": "1"}, [{}, {"p": "q"}]),
      ({"n": "1"}, {}, [n], {"n": "1"}, [{}, {}]),
      ({"q": "1, 2"}, {}, [n], {"n": "1"}, [{}, {}]),
    ):
      with self.subTest(axes=axes, was=was, runs=runs, orig=orig):
        self.assertEqual(pg.evaluate("""([f, runs, orig]) => { const {app, hadOf, renamedOf} = shipyard; app.runFormOrig = orig; app.runFormInfo = {runs_had: {runs, given: {}}};
          return [hadOf(f), renamedOf(f)]; }""", [form(axes, was), runs, form(orig)]), want)
    self.assertEqual(pg.evaluate("""() => [['cg', '"cg"'], ['2', '2.0'], ['', '0'], ['2x2', '2x1']].map(([a, b]) => shipyard.sameTyped(a, b))"""), [True, True, False, False])


  def test_g_put_in_one_run(self):
    """A value added and put in one run: asked as well; not answered, the runs are outdated until they are given it (above
    the table, in a run's view), not to be accepted before that."""
    y = self.sb.yard()
    try:
      n = y.x("INSERT INTO batches (study, kind, created, counts) VALUES ('inone', 'run', 1765800000, 1)")[0]
      a, b = [self.sb.add_run(y, "inone", slug, queued=1765800000, batch=n) for slug in ("n=1", "n=2")]
    finally:
      y.db.close()
    job = self.sb.studies / "inone" / "job.sh"
    job.write_text("\n".join(x if "--n {n}" not in x else "for q in {q}; do\n" + x + " --q $q\ndone" for x in job.read_text().split("\n")))
    pg = self.form("inone")
    self.add(pg, "q", "1, 2").locator('[data-r="one_run"]').check()
    expect(pg.locator(".had")).to_contain_text("The 2 runs there are had:")
    expect(pg.locator("[data-hadnote]")).to_contain_text("none of its points")
    self.save(pg, "Saved")
    pg = self.open(f"#/runs/inone/run/{a}", wait="#run-detail")
    line = pg.locator("#run-detail .runnow", has=pg.locator("[data-assume]"))
    expect(line).to_contain_text("q")
    expect(pg.locator("#run-detail [data-accept]")).to_have_count(0)
    pg.locator("#run-detail [data-outdated]").first.click()
    expect(pg.locator("dialog.ask")).to_contain_text("the study now varies q too")
    expect(pg.locator("dialog.ask")).not_to_contain_text("cannot be accepted")
    expect(pg.locator("dialog.ask")).not_to_contain_text("has a problem")
    pg = self.open("#/runs/inone/runs", wait="#run-view table.runs")
    pg.locator("#run-view input[data-ptsel-all]").click()  # (all chosen: ⋯ Give a value… of those that lack it)
    pg.locator("#run-view .cmore summary").click()
    give = pg.locator('#run-view .cmenu [data-cmd="give"]')
    expect(give).to_have_text("Give a value…2")
    give.click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator("[data-arun]")).to_have_count(2)
    dl.locator("[data-atick='all']").click()
    dl.locator('[data-av="q"]').fill("1")
    dl.locator('[data-av="q"]').press("Enter")
    self.toast(pg, "2 runs given")
    expect(give).to_be_disabled()
    d = self.sb.get("/api/study/inone")
    self.assertEqual({r["run"]["id"]: r["run"]["lacks"] for r in d["runs"] if r["run"]}, {a: {"q": 1}, b: {"q": 1}})


if __name__ == "__main__":
  unittest.main()
