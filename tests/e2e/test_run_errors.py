"""A failed run's errors in its view: its failed step with the error of its file, a link to its line (the file's tab,
loaded around it far from its end, the line marked, its number right; also in stderr), a long one folded (its caret by
keyboard, open after the page is drawn anew), a completed run's behind its badge; in the matrix its state only. The red block
closed when the run is opened: one line. A completed run whose step Slurm says CANCELLED 0:6 (aborted, as 433's): failed.
A run some of whose steps failed, not all: 'partially completed', half red, half green; its title and a click on it say its
true state. One sbatch refused (QOSMaxNodePerJobLimit): submission failed,
a failed run like any other, its word its own."""
import copy
import re
import unittest

from tests.e2e.base import PageTest, expect, page_modules, patched
from tests.e2e.test_submission_states import FINAL, TARGET, Runs

RE_STUDY = f"""\
name = "rerr"
code = "demo"
targets = ["{TARGET}"]
script = "job.sh"
collect = ["*.log"]
[axes]
n = [1]
"""
# a step (captured, timed) whose error is far from the end of its file; on stderr a message of three lines and a Traceback
RE_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
{env}
set +e
shipyard_capture -f solver.log -b -t -- bash -c 'seq -f "iteration %g" 1 4000; sleep 0.5; echo "error: the solver diverged at n={n}" >&2; sleep 0.5; seq -f "after %g" 1 3000; exit 3'
{launcher} {prefix}/bin/demo --n {n}
printf 'Error: the lattice is odd:\\n  L = 7\\n  P = 2\\n\\n' >&2
printf 'Traceback (most recent call last):\\n  File "run.py", line 3, in <module>\\nValueError: no such lattice\\n' >&2
exit 1
"""
# rabort: its second step aborted, as Slurm says it of 433's (CANCELLED 0:6); the script goes on: it completes
RA_STUDY = RE_STUDY.replace('"rerr"', '"rabort"')
RF_STUDY = RE_STUDY.replace('"rerr"', '"rrefused"')  # (sbatch refuses it, as jureca's QOSMaxNodePerJobLimit)
REFUSED = "QOSMaxNodePerJobLimit\nBatch job submission failed: Job violates accounting/QOS policy (job submit limit, user's size and/or time limits)\n"
RA_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
{env}
set +e
{launcher} {prefix}/bin/demo --n {n} > demo.log
FAKESLURM_STEP="CANCELLED 0:6" {launcher} bash -c 'echo "error: halo exchange aborted" >&2'
{launcher} {prefix}/bin/demo --n {n}
"""


class RunErrorsPageTest(Runs, PageTest):
  @classmethod
  def prepare(cls, sb):
    sb.add_study("rerr", RE_STUDY, RE_JOB)
    sb.add_study("rabort", RA_STUDY, RA_JOB)
    sb.add_study("rrefused", RF_STUDY, RA_JOB)

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      cls.build_demo()
      cls.sb.post("/api/study/rerr/submit", {"mode": "fill", "on": [TARGET]})
      cls.rid = cls.sb.wait_for(lambda: (r := next((r["run"] for r in cls.sb.get("/api/study/rerr")["runs"] if r["run"]), None))
                                and r["state"] == "failed" and not r["copying"] and r["steps"] and "from" in r["steps"] and r["id"], 300, every=0.5,
                                msg="rerr: its run failed")
      cls.sb.post("/api/study/rabort/submit", {"mode": "fill", "on": [TARGET]})
      cls.aborted = cls.sb.wait_for(lambda: (r := next((r["run"] for r in cls.sb.get("/api/study/rabort")["runs"] if r["run"]), None))
                                    and r["state"] in FINAL and not r["copying"] and r["steps"] and "from" in r["steps"] and r, 300, every=0.5,
                                    msg="rabort: its run ended")
      (cls.sb.slurm / "refuse").write_text(REFUSED)
      try:
        cls.sb.post("/api/study/rrefused/submit", {"mode": "fill", "on": [TARGET]})
        cls.refused = cls.sb.wait_for(lambda: (r := next((r["run"] for r in cls.sb.get("/api/study/rrefused")["runs"] if r["run"]), None))
                                      and r["state"] not in ("waiting", "submitting") and r, 300, every=0.5, msg="rrefused: its submission ended")
      finally:
        (cls.sb.slurm / "refuse").unlink()
    except BaseException:
      cls.tearDownClass()
      raise

  def opened(self):
    pg = self.open("#/runs/rerr/runs", wait="#run-view td.rc")
    page_modules(pg)
    pg.locator(f'#run-view td.rc[data-rid="{self.rid}"]').click()
    box = pg.locator("#run-detail .runerrs")
    expect(box).to_contain_text("error: the solver diverged at n=1")
    expect(box).not_to_have_attribute("open", "")  # (closed: its line)
    box.locator("> summary").click()
    expect(box.locator(".errstep").first).to_be_visible()
    return pg, box

  def hit_line(self, pg, keep):
    """The number of the line marked (from 1), and whether it is in sight in its log."""
    return pg.evaluate("""keep => { const p = [...document.querySelectorAll('#run-detail pre[data-keep]')].find(p => p.dataset.keep === keep);
      const el = p && p.querySelector('.ll.hit'); if (!el) return null;
      const lc = el.closest('.lc'), r = el.getBoundingClientRect(), q = p.getBoundingClientRect();
      return [+lc.dataset.from + [...lc.querySelectorAll('.lci > .ll')].indexOf(el) + 1, el.textContent, r.top >= q.top && r.bottom <= q.bottom]; }""", keep)

  def test_its_step_and_the_link_to_the_line(self):
    pg, box = self.opened()
    step = box.locator(".errstep").first
    expect(step).to_contain_text("no step · solver.log · exit 3")  # (its capture of bash: in no step of Slurm's, not counted)
    link = step.locator("a[data-errline='solver.log']")
    f = next((self.sb.studies / "rerr" / "runs").rglob("solver.log")).read_text().splitlines()
    self.assertIn("error: the solver diverged", f[4000])  # (line 4001: the streams in their order)
    expect(link).to_have_text("solver.log:4001")
    link.click()
    k = "@b:local:solver.log"
    expect(pg.locator(f"#run-detail .tabs [data-logtab='{k}']")).to_have_class(re.compile(r"\bon\b"))
    expect(pg.locator("#run-detail .brat")).to_have_text("around line 4001 shown")
    keep = f"log:{self.rid}:{k}"
    pg.wait_for_function("keep => [...document.querySelectorAll('#run-detail pre[data-keep]')].some(p => p.dataset.keep === keep && p.querySelector('.ll.hit'))", arg=keep)
    pg.wait_for_timeout(300)
    n, text, seen = self.hit_line(pg, keep)
    self.assertEqual(n, 4001)
    self.assertIn("error: the solver diverged at n=1", text)
    self.assertTrue(seen)
    pg.evaluate("shipyard.loadRun(true)")  # (drawn anew: still marked)
    pg.wait_for_timeout(500)
    self.assertEqual(self.hit_line(pg, keep)[0], 4001)
    pg.locator("#run-detail [data-brfrom='end']").click()  # (its end, as before)
    expect(pg.locator("#run-detail .brat")).to_have_count(0)
    self.assertEqual(pg.errors, [])

  ONE_LINE = "e => e.offsetHeight < 1.6 * parseFloat(getComputedStyle(e).lineHeight)"

  def test_closed_one_line(self):
    """Its red block closed when the run is opened, one line with its caret (how it failed · its failed steps · how many error
    messages), nothing of it below, also in a narrow window (the whole line in its title); opened by a click or by keyboard it
    stays so when drawn anew and when the run is opened again, closed the same. The shape of 435 (its steps as Slurm numbers
    them, 42 error messages)."""
    def steps(d):
      next(r for r in d["runs"] if r["run"] and r["run"]["id"] == self.rid)["run"]["steps"] = {"of": 12, "about": False, "n": 12, "failed": 6, "from": "slurm+captures"}
    def errors(d):
      d.update(how="aborted (exit 134)", errors=(d["errors"] * 42)[:42], more=0, ask_slurm=False)
    line = "failed: aborted (exit 134) · 6 of 12 steps failed · 42 error messages"
    pg = self.open("#/runs/rerr/runs", wait="#run-view td.rc", setup=lambda pg: (patched(pg, "**/api/study/rerr?*", steps), patched(pg, f"**/api/run/{self.rid}/errors*", errors)))
    page_modules(pg)
    pg.locator(f'#run-view td.rc[data-rid="{self.rid}"]').click()
    box = pg.locator("#run-detail .runerrs")
    head = box.locator("> summary")
    expect(head).to_have_text(line)
    expect(box).to_have_class(re.compile(r"\berr\b"))
    expect(box).not_to_have_attribute("open", "")
    expect(box.locator(".errstep").first).to_be_hidden()
    expect(box.locator(".errrow").first).to_be_hidden()
    self.assertTrue(head.evaluate(self.ONE_LINE))
    head.focus()
    pg.keyboard.press("Enter")  # (by keyboard: open)
    expect(box).to_have_attribute("open", "")
    expect(box.locator(".errstep").first).to_contain_text("no step · solver.log · exit 3")
    expect(box.locator(".errstep").first).to_be_visible()
    pg.evaluate("shipyard.loadRun(true)")  # (drawn anew: still open)
    pg.wait_for_timeout(500)
    expect(box).to_have_attribute("open", "")
    pg.locator(f'#run-view .svhead [role=tablist] [data-rtclose="{self.rid}"]').click()  # (its tab closed)
    pg.locator(f'#run-view td.rc[data-rid="{self.rid}"]').click()  # (opened again: as it was left)
    expect(box).to_have_attribute("open", "")
    head.click()  # (closed)
    expect(box.locator(".errstep").first).to_be_hidden()
    pg.evaluate("shipyard.loadRun(true)")
    pg.wait_for_timeout(500)
    expect(box).not_to_have_attribute("open", "")
    pg.set_viewport_size({"width": 520, "height": 800})  # (narrow: still one line, the whole of it in its title)
    expect(head).to_have_attribute("title", line)
    self.assertTrue(head.evaluate(self.ONE_LINE))
    self.assertEqual(pg.errors, [])

  def test_the_matrix_says_its_state_not_its_error(self):
    """A failed run's cell: its state (and the badge of its failed steps), not its error: that is in its view's red block. The
    shapes of 435 (aborted, 8 of 14 steps failed, values not taken) and of a refused sbatch (127: no job) among the others of
    its point: their errors neither in the cells nor in the rows of the others, nor in their titles."""
    x = next(r["run"] for r in self.sb.get("/api/study/rerr")["runs"] if r["run"] and r["run"]["id"] == self.rid)
    self.assertTrue(x["error"])
    pg = self.open("#/runs/rerr/runs", wait="#run-view td.rc")
    cell = pg.locator(f'#run-view td.rc[data-rid="{self.rid}"]')
    expect(cell.locator(".badge").first).to_have_text("failed")
    expect(cell.locator(".bad, .why")).to_have_count(0)
    self.assertNotIn(x["error"], cell.inner_text())
    self.assertIn("why it failed", cell.get_attribute("title"))
    cell.click()
    expect(pg.locator("#run-detail .runerrs")).to_contain_text("error: the solver diverged at n=1")

    big = "aborted (exit 134): [KMem] Allocation failed for view with label 'GlobalCoordsField'"
    refused = "submit: m: sbatch: error: Batch job submission failed: More processors requested than permitted"
    def shapes(d):
      i, r = next((i, r) for i, r in enumerate(d["runs"]) if r["run"] and r["run"]["id"] == self.rid)
      r["run"].update(exit_code="134:0", error=big, problems=["time: no match"],
                      steps={"of": 12, "about": False, "n": 14, "failed": 8, "from": "slurm+captures", "first": ["step 4 (bash): exit 134"]})
      o = copy.deepcopy(r)
      o["run"].update(id=self.rid + 1000, job=None, run_dir=None, exit_code=None, error=refused, problems=[], steps={"n": 0, "failed": 0, "from": "none"})
      d["runs"].insert(i, o)  # (older: the cell shows 435's)
    pg = self.open("#/runs/rerr/runs", wait="#run-view td.rc", setup=lambda pg: patched(pg, "**/api/study/rerr?*", shapes))
    cell = pg.locator(f'#run-view td.rc[data-rid="{self.rid}"]')
    expect(cell.locator(".badge")).to_have_text(["partially completed", "8 of 14 steps failed"])  # (some of its steps failed, not all)
    expect(cell.locator(".bad, .why")).to_have_count(0)
    cell.locator("[data-older]").click()
    rows = pg.locator("#run-view tr.older tr[data-rid]")
    expect(rows).to_have_count(2)
    expect(rows.nth(1).locator("td[data-why]")).to_have_text("failed")
    expect(rows.nth(1).locator("td[data-why]")).to_have_attribute("title", "failed: why, in its view (a click)")
    expect(rows.nth(1).locator(".badge")).to_have_text("failed")
    expect(rows.nth(0).locator(".badge")).to_have_text(["partially completed", "8 of 14 steps failed"])
    said = pg.evaluate("""() => [...document.querySelectorAll('#run-view table.runs, #run-view table.runs *')].flatMap(e => [e.textContent,
      ...[...e.attributes].map(a => a.value)]).join('\\n')""")
    for t in ("aborted", "KMem", "sbatch", "time: no match"):  # (the badge of its steps says how each failed: exit 134)
      self.assertNotIn(t, said)
    self.assertEqual(pg.errors, [])

  def test_steps_as_slurm_numbers_them(self):
    """Its steps by Slurm's numbers, the batch step apart: of the run itself, its capture of bash in no step of Slurm's (not
    counted, no badge); the shape of 435 worked out again: its badge '6 of 12 steps failed + batch', its title which (3, 4,
    5, 9, 10, 11), its red block step 3 … and the batch step (the job script itself)."""
    pg, box = self.opened()
    expect(box.locator(".errstep")).to_have_count(1)
    expect(pg.locator("#run-detail .stepsb")).to_have_count(0)
    expect(box.locator(".errstep").nth(0).locator("b").first).to_have_attribute("title", re.compile(r"in no step of Slurm's .*not counted"))
    which = "6 of 12 steps failed + batch: 3, 4, 5, 9, 10, 11"
    def steps(d):
      next(r for r in d["runs"] if r["run"] and r["run"]["id"] == self.rid)["run"]["steps"] = {
        "of": 12, "about": False, "n": 12, "failed": 6, "from": "slurm+captures", "v": 3, "batch": "exit 134", "ids": ["3", "4", "5", "9", "10", "11"],
        "first": ["step 3 (sendrecv_2d in k=strong): exit 255", "step 4 (dynamic_mf in k=strong): exit 255"]}
    def errors(d):
      s = lambda n, k, p, w: {"n": n, "job_step": k, "what": f"{p} in {w}", "file": f"{w}/{p}.log", "state": "FAILED", "exit": "255:0", "how": "exit 255", "errors": [], "counts": True}  # noqa: E731
      d.update(how="aborted (exit 134)", steps=[s(4, "3", "sendrecv_2d", "k=strong"), s(5, "4", "dynamic_mf", "k=strong"), s(6, "5", "static_mf", "k=strong"),
                                                s(10, "9", "sendrecv_2d", "k=weak"), s(11, "10", "dynamic_mf", "k=weak"), s(12, "11", "static_mf", "k=weak"),
                                                {"n": 13, "job_step": "batch", "what": "batch", "file": None, "state": "FAILED", "exit": "134:0", "how": "exit 134 (aborted)", "errors": [], "counts": False}])
    pg = self.open("#/runs/rerr/runs", wait="#run-view td.rc", setup=lambda pg: (patched(pg, "**/api/study/rerr?*", steps), patched(pg, f"**/api/run/{self.rid}/errors*", errors)))
    cell = pg.locator(f'#run-view td.rc[data-rid="{self.rid}"]')
    expect(cell.locator(".stepsb")).to_have_text("6 of 12 steps failed + batch")
    t = cell.locator(".stepsb").get_attribute("title")
    self.assertTrue(t.startswith(which + "\n"), t)
    self.assertIn("as Slurm says, numbered as Slurm does", t)
    self.assertIn("step 3 (sendrecv_2d in k=strong): exit 255", t)
    self.assertTrue(t.endswith("batch (the job script itself): exit 134"), t)
    cell.click()
    box = pg.locator("#run-detail .runerrs")
    expect(box.locator("> summary")).to_have_text(re.compile(r"^failed: aborted \(exit 134\) · 6 of 12 steps failed \+ batch · \d+ error messages?$"))
    box.locator("> summary").click()
    heads = box.locator(".errstep .errsteph")
    expect(heads).to_have_count(7)
    expect(heads.nth(0)).to_contain_text("step 3 · sendrecv_2d in k=strong · exit 255")
    expect(heads.nth(5)).to_contain_text("step 11 · static_mf in k=weak · exit 255")
    expect(heads.nth(6)).to_have_text("batch · the job script itself · exit 134 (aborted)")
    self.assertEqual(pg.errors, [])

  def test_aborted_step_of_a_completed_run(self):
    """A completed run whose step Slurm says CANCELLED 0:6 (433's two said nothing): that step failed, its badge '1 of 3 steps
    failed' in its cell and its head, it counts all the same; its block (by the badge) says the step, cancelled."""
    x = self.aborted
    self.assertEqual((x["state"], x["counts"], x["steps"]["n"], x["steps"]["failed"], x["steps"]["ids"]), ("completed", True, 3, 1, ["1"]))
    self.assertEqual([(s["job_step"], s["state"], s["exit"], s["failed"]) for s in self.sb.get(f"/api/run/{x['id']}/steps")["steps"]],
                     [("0", "COMPLETED", "0:0", 0), ("1", "CANCELLED", "0:6", 1), ("2", "COMPLETED", "0:0", 0)])
    pg = self.open("#/runs/rabort/runs", wait="#run-view td.rc")
    cell = pg.locator(f'#run-view td.rc[data-rid="{x["id"]}"]')
    expect(cell.locator(".badge")).to_have_text(["partially completed", "1 of 3 steps failed"])
    self.assertIn("step 1 (echo): cancelled", cell.locator(".stepsb").get_attribute("title"))
    cell.click()
    expect(pg.locator("#run-detail > .row .stepsb")).to_have_text("1 of 3 steps failed")
    pg.locator("#run-detail > .row .stepsb").click()
    box = pg.locator("#run-detail .runerrs")
    expect(box).to_have_class(re.compile(r"\bwarn\b"))
    expect(box.locator(".errstep .errsteph")).to_have_count(1)
    expect(box.locator(".errstep .errsteph")).to_contain_text("step 1 · echo · cancelled")
    expect(box.locator("> summary")).to_have_text(re.compile(r"^completed \(exit 0\) · 1 of 3 steps failed · \d+ error messages?$"))
    self.assertEqual(pg.errors, [])

  def test_partially_completed(self):
    """Some of a run's steps failed, not all: 'partially completed', half red, half green (the colours of failed and of
    completed; no yellow), its title its true state: 433's shape (completed, 1 of 3) in its cell and its head, a click on it
    there: its true state and its failed steps (the block, opened), again: closed; 435's (failed, exit 134, 6 of 12 and the
    batch) in its cell, its head and its history's end. A failed run none of whose steps failed: 'failed', red as before."""
    def colours(cls):  # (of a badge of that class: color, background)
      return pg.evaluate("""c => { const e = document.createElement('span'); e.className = 'badge ' + c; document.body.append(e);
        const s = getComputedStyle(e), r = [s.color, s.backgroundColor]; e.remove(); return r; }""", cls)
    def halved(el):  # (its two halves red and green, color and background each, as drawn last: the view is drawn anew once its parts are in)
      expect(el).to_have_text("partially completed")
      for i, (c, bg) in enumerate((red, green)):
        expect(el.locator("> i").nth(i)).to_have_css("color", c)
        expect(el.locator("> i").nth(i)).to_have_css("background-color", bg)
    x = self.aborted
    pg = self.open("#/runs/rabort/runs", wait="#run-view td.rc")
    red, green, yellow = colours("s-failed"), colours("s-completed"), colours("s-stale")
    self.assertNotEqual(red, green)
    cell = pg.locator(f'#run-view td.rc[data-rid="{x["id"]}"]')
    expect(cell.locator(".badge")).to_have_text(["partially completed", "1 of 3 steps failed"])
    st = cell.locator(".badge.mixed")
    expect(st).to_have_class(re.compile(r"\bs-completed\b.*\bmixed\b"))  # (its true state)
    expect(st).to_have_attribute("title", "its state: completed (exit 0); 1 of 3 steps failed: 1; 2 did not")
    halved(st)
    self.assertNotIn(yellow[1], (red[1], green[1]))
    w = pg.evaluate("s => [...document.querySelector(s).children].map(c => c.getBoundingClientRect().width)", f'#run-view td.rc[data-rid="{x["id"]}"] .badge.mixed')
    self.assertLess(abs(w[0] - w[1]), 0.25 * max(w), w)  # (split about down the middle)
    expect(pg.locator(f'#run-view td.rc[data-rid="{x["id"]}"] .rcnt')).to_contain_text("1/1")  # (it counts: completed)
    cell.click()  # (the matrix: the click opens the run, as before)
    head = pg.locator("#run-detail > .row .badge.mixed")
    expect(head).to_have_attribute("role", "button")
    expect(head).to_have_attribute("aria-expanded", "false")
    self.assertTrue(head.get_attribute("title").startswith("its state: completed (exit 0); 1 of 3 steps failed: 1; 2 did not\n"))
    halved(head)
    box = pg.locator("#run-detail .runerrs")
    expect(box).to_have_count(0)  # (behind its badges)
    head.click()  # (its true state and its failed steps)
    expect(box).to_have_attribute("open", "")
    expect(box.locator("> summary")).to_have_text(re.compile(r"^completed \(exit 0\) · 1 of 3 steps failed · \d+ error messages?$"))
    expect(box.locator(".errstep")).to_contain_text("step 1 · echo · cancelled")
    expect(box.locator(".errstep")).to_be_visible()
    expect(pg.locator("#run-detail > .row .badge.mixed")).to_have_attribute("aria-expanded", "true")
    pg.locator("#run-detail > .row .badge.mixed").click()  # (again: closed)
    expect(box).to_have_count(0)
    expect(pg.locator("#run-detail > .row .badge.mixed")).to_have_attribute("aria-expanded", "false")
    pg.locator("#run-detail > .row .badge.mixed").focus()
    pg.keyboard.press("Enter")  # (by keyboard too)
    expect(box.locator(".errstep")).to_be_visible()
    pg = self.open("#/runs/rerr/runs", wait="#run-view td.rc")  # (its steps none failed: 'failed', red)
    st = pg.locator(f'#run-view td.rc[data-rid="{self.rid}"] .badge').first
    expect(st).to_have_text("failed")
    expect(st).not_to_have_class(re.compile(r"\bmixed\b"))
    expect(st).to_have_css("color", red[0])
    def steps(d):
      run = next(r for r in d["runs"] if r["run"] and r["run"]["id"] == self.rid)["run"]
      run["exit_code"], run["steps"] = "134:0", {
        "of": 12, "about": False, "n": 12, "failed": 6, "from": "slurm+captures", "v": 3, "batch": "exit 134", "ids": ["3", "4", "5", "9", "10", "11"],
        "first": ["step 3 (sendrecv_2d in k=strong): exit 255"]}
    pg = self.open("#/runs/rerr/runs", wait="#run-view td.rc", setup=lambda pg: patched(pg, "**/api/study/rerr?*", steps))
    cell = pg.locator(f'#run-view td.rc[data-rid="{self.rid}"]')
    st = cell.locator(".badge.mixed")
    expect(st).to_have_class(re.compile(r"\bs-failed\b.*\bmixed\b"))
    expect(st).to_have_attribute("title", "its state: failed (exit 134); 6 of 12 steps failed + batch: 3, 4, 5, 9, 10, 11; 6 did not")
    halved(st)
    expect(cell.locator(".rcnt")).to_contain_text("0/1")  # (it does not count: failed)
    expect(cell.locator('.rclink')).to_have_attribute("aria-label", re.compile(r": partially completed \(failed \(exit 134\)\)$"))
    cell.click()
    head = pg.locator("#run-detail > .row .badge.mixed")
    halved(head)
    box = pg.locator("#run-detail .runerrs")
    expect(box).not_to_have_attribute("open", "")  # (a failed run's block: there, closed)
    head.click()
    expect(box).to_have_attribute("open", "")
    expect(box.locator("> summary")).to_contain_text("6 of 12 steps failed + batch")
    pg.locator("#run-detail [data-runhist]").click()
    end = pg.locator("#run-detail .runtl tr.h-failed")
    expect(end).to_have_class(re.compile(r"\bmixed\b"))
    expect(end.locator(".badge.mixed")).to_have_text("partially completed")
    expect(end.locator("td").last).to_contain_text(re.compile(r"^partially completed \(failed"))
    halved(end.locator(".badge.mixed"))
    self.assertEqual(pg.errors, [])

  def test_stderr_and_a_long_one_folded(self):
    pg, box = self.opened()
    row = box.locator(".errrow", has_text="Error: the lattice is odd")
    expect(row.locator("pre.errmsg")).to_have_count(0)
    caret = row.locator("[data-errfold]")
    caret.focus()
    pg.keyboard.press("Enter")
    expect(row.locator("pre.errmsg")).to_have_text("Error: the lattice is odd:\n  L = 7\n  P = 2")
    expect(box.locator(".errrow", has_text="Error: the lattice is odd").locator("[data-errfold]")).to_be_focused()
    pg.evaluate("shipyard.loadRun(true)")  # (drawn anew: still open)
    pg.wait_for_timeout(500)
    expect(row.locator("pre.errmsg")).to_have_count(1)
    tb = box.locator(".errrow", has_text="Traceback")
    expect(tb).to_contain_text("Traceback (most recent call last):")
    tb.locator("[data-errline='stderr']").click()
    expect(pg.locator("#run-detail .tabs [data-logtab='stderr']")).to_have_class(re.compile(r"\bon\b"))
    pg.wait_for_function("() => !!document.querySelector('#run-detail pre[data-keep] .ll.hit')")
    self.assertIn("Traceback", pg.locator("#run-detail pre[data-keep] .ll.hit").text_content())
    pg.keyboard.press("Shift+Tab")  # (nothing breaks by keyboard after it)
    self.assertEqual(pg.errors, [])

  def test_submission_failed(self):
    """sbatch refused it (as jureca's QOSMaxNodePerJobLimit): submission failed, a failed run like any other: its cell shows
    it (its word, in failed's red), the counts '1 failed' (and the point to run, as one whose run failed), how the machine
    went failed (Run…'s head and what it says); its view says sbatch's words whole in its red block, nothing on the machine,
    its history ends red; Delete… ticks it with the failed (no kind of its own)."""
    x = self.refused
    self.assertEqual(x["state"], "submission failed", x)
    self.assertIn("sbatch: error: QOSMaxNodePerJobLimit\nsbatch: error: Batch job submission failed", x["error"])
    d = self.sb.get("/api/study/rrefused")
    self.assertEqual(d["counts"], {"failed": 1, "new": 1})
    self.assertEqual(d["machines"][TARGET]["state"], "failed")
    pg = self.open("#/runs/rrefused/runs", wait="#run-view table.runs")
    red = pg.evaluate("""(() => { const f = document.createElement('span'); f.className = 'badge s-failed'; document.body.append(f);
      const g = getComputedStyle(f), d = [g.color, g.backgroundColor]; f.remove(); return d; })()""")
    cell = pg.locator(f'#run-view td.rc[data-rid="{x["id"]}"]')
    expect(cell.locator(".badge").first).to_have_text("submission failed")
    expect(cell.locator(".badge").first).to_have_css("color", red[0])
    expect(cell.locator(".badge").first).to_have_css("background-color", red[1])
    expect(cell).not_to_contain_text("QOSMaxNodePerJobLimit")  # (why: in its view)
    expect(cell.locator("[data-older]")).to_have_count(0)
    expect(pg.locator("#run-view td .badge", has_text="to run")).to_have_count(0)
    chips = pg.locator("#run-view .detail .chips.counts").first
    expect(chips).to_have_text(re.compile(r"^1 failed\s*1 to run$"))
    expect(chips.locator(".badge").first).to_have_class(re.compile(r"\bs-failed\b"))
    pg.locator('[data-run="run"]').click()
    expect(pg.locator("dialog[open]")).to_have_count(1)
    if "Not verified" in pg.locator("dialog[open]").text_content():
      pg.locator("dialog[open]").locator('button[value="anyway"]').click()
    dl = pg.locator("dialog[open]", has_text="Run ")
    expect(dl.locator("th .badge")).to_have_text("failed")
    expect(dl.locator(".meta", has=pg.locator(".badge"))).to_contain_text("QOSMaxNodePerJobLimit")
    expect(dl.locator("[data-rsum]")).to_have_text("1 run")  # (as one that failed: short of its runs that count)
    dl.locator('button[value="no"]').click()
    expect(pg.locator("dialog[open]")).to_have_count(0)
    cell.locator("a.rclink").click()
    head = pg.locator("#run-detail > .row .badge").first
    expect(head).to_have_text("submission failed")
    expect(head).to_have_css("color", red[0])
    box = pg.locator("#run-detail .banner.err.runerr")
    expect(box).to_contain_text("submission failed: sbatch refused the job, nothing ran")
    expect(box).not_to_contain_text("to run")
    expect(box.locator("pre.errmsg")).to_have_text(x["error"])
    expect(pg.locator("#run-detail")).to_contain_text("It never ran: nothing on the machine.")
    pg.locator("#run-detail [data-runhist]").click()
    expect(pg.locator("#run-detail .runtl tr").last).to_have_class(re.compile(r"\bh-submission-failed\b"))
    expect(pg.locator("#run-detail .runtl tr").last.locator("td").last).to_have_css("color", red[0])
    self.assertEqual(pg.errors, [])
    y = self.sb.yard()  # (and one that failed beside it: Delete… of several)
    try:
      other = y.x("INSERT INTO runs (study, target, pkey, rep, slug, point, points, variant, state, error, queued, finished) SELECT study, target, pkey, rep, "
                  "slug, point, points, variant, 'failed', 'exit 3', queued, finished FROM runs WHERE id=?", (x["id"],))[0]
    finally:
      y.db.close()
    pg = self.open("#/runs/rrefused/runs", wait=f'#run-view td.rc[data-rid="{other}"]')
    pg.locator('#run-view [data-run="delruns"]').click()
    dl = pg.locator("dialog.ask")
    expect(dl.locator('[data-dkind="failed"]')).to_have_text("failed (2)")
    expect(dl.locator('[data-dkind="refused"]')).to_have_count(0)
    dl.locator('[data-dkind="failed"]').click()
    for i in (x["id"], other):
      expect(dl.locator(f'[data-did="{i}"]')).to_be_checked()
    dl.locator('button[value="no"]').click()
    self.assertEqual(pg.errors, [])

if __name__ == "__main__":
  unittest.main()
