"""Try through the server: submitted by the API and by the page, its run followed to the end, its value taken, its files
browsed (copied back, on the machine, made here), pending ones cancelled and tried again. The runs of a Try are the
study's, as those of Run (one pool)."""

import csv
import io
import os
import re
import shutil
import unittest
from pathlib import Path

from tests.e2e.base import PageTest, ServerTest, expect, page_modules

TARGET = "local%default"
ORDER = ["waiting", "submitting", "pending", "running", "completed"]  # (the way a run goes, as it is followed)


def try_study(name: str) -> str:
  """The demo study, its out.txt copied back and its time taken from stdout."""
  return f"""\
    name = "{name}"
    code = "demo"
    targets = ["{TARGET}"]
    script = "job.sh"
    collect = ["out.txt"]

    [axes]
    n = [1, 2]

    [[extract]]
    name = "time"
    regex = 'time: ([0-9.]+)'
    """


class TryMixin:
  """Helpers on self.sb (a server running) for a study's runs."""
  name = ""

  def plan(self):
    return self.sb.get(f"/api/study/{self.name}")

  def tried(self, slug):
    """The newest run (as the plan has it) of point slug on TARGET; None: none."""
    rs = [r["run"] for r in self.plan()["runs"] if r["slug"] == slug and r["target"] == TARGET and r["run"]]
    return max(rs, key=lambda x: x["id"], default=None)

  def submit_try(self, slug, ok=True):
    return self.sb.post(f"/api/study/{self.name}/submit", {"mode": "try", "points": [slug], "on": [TARGET]}, ok=ok)

  def wait_state(self, slug, states, timeout=120, seen=None, also=lambda x: True):
    """Until the newest run of slug is in one of states (and also(run)), asking the machine now and then (as ⟳ does);
    the run."""
    n = [0]

    def look():
      n[0] += 1
      if n[0] % 10 == 0:
        self.sb.post(f"/api/study/{self.name}/poll")
      x = self.tried(slug)
      if x and seen is not None and (not seen or seen[-1] != x["state"]):
        seen.append(x["state"])
      return x if x and x["state"] in states and not x["copying"] and also(x) else None
    return self.sb.wait_for(look, timeout, every=0.1, msg=f"{self.name} {slug}: {states}")

  def local_dir(self, run_id):
    return self.sb.get(f"/api/run/{run_id}/ls?where=local")["root"]


class TryApiTest(TryMixin, ServerTest):
  """A Try of point n=1 through the API, followed until it completed; its value, results and files."""
  name = "tapi"

  @classmethod
  def prepare(cls, sb):
    sb.add_study(cls.name, try_study(cls.name))

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    try:
      self = cls("test_captured_value")  # (for its helpers)
      cls.reply = self.submit_try("n=1")
      cls.seen = []
      cls.tr = self.wait_state("n=1", ("completed", "failed", "cancelled", "lost"), seen=cls.seen)
    except BaseException:
      cls.tearDownClass()
      raise

  def ls(self, **q):
    return self.sb.get(f"/api/run/{self.tr['id']}/ls" + ("?" + "&".join(f"{k}={v}" for k, v in q.items()) if q else ""))

  def entries(self, **q):
    return {e["name"]: e for e in self.ls(**q)["entries"]}

  def test_try_builds_what_it_needs(self):
    """The Try asked for the build of demo there (none was made), and the run went in with it once it was done."""
    self.assertEqual(self.reply["runs"], 1, self.reply)
    self.assertEqual(self.reply["skipped"], 0)
    self.assertEqual(len(self.reply["builds"]), 1, self.reply)
    b = self.sb.get(f"/api/build/{self.reply['builds'][0]}")
    self.assertEqual((b["code"], b["machine"], b["state"]), ("demo", TARGET, "done"))
    self.assertEqual(self.tr["build"], b["id"])

  def test_states_in_order_to_completed(self):
    """The run went waiting → submitting → pending/running → completed, never back."""
    self.assertEqual(self.tr["state"], "completed", (self.tr, self.sb.server_log()[-3000:]))
    self.assertTrue(self.seen and self.seen[-1] == "completed", self.seen)
    self.assertEqual(self.seen[0], "waiting", "it waits for its build (~2 s) first")
    self.assertTrue({"pending", "running"} & set(self.seen) or "submitting" in self.seen, self.seen)
    self.assertTrue(set(self.seen) <= set(ORDER), self.seen)
    idx = [ORDER.index(s) for s in self.seen]
    self.assertEqual(idx, sorted(idx), self.seen)

  def test_job_and_run_directory(self):
    """Submitted through the (fake) Slurm as an array task, in a directory of its own on the machine (by its id)."""
    x = self.tr
    self.assertRegex(x["job"], r"^\d+_0$")
    self.assertEqual(str(x["exit_code"]).split(":")[0], "0")
    self.assertEqual(x["nodelist"], "fakenode")
    self.assertEqual(x["run_dir"], f"{self.sb.root}/studies/{self.name}/runs/local@default/n=1/{x['id']}")
    self.assertEqual(Path(self.local_dir(x["id"])), self.sb.studies / self.name / "runs" / "local@default" / "n=1" / str(x["id"]))
    self.assertTrue(os.path.isfile(os.path.join(x["run_dir"], "out.txt")))
    self.assertTrue((self.sb.root / "snapshots" / f"b{x['build']}").is_dir(), "the build's snapshot the run used")

  def test_captured_value(self):
    """time: 0.500 in its stdout is the value time (0.5 × n), with no problem."""
    self.assertEqual(self.tr["metrics"], {"time": 0.5})
    self.assertEqual(self.tr["problems"], [])
    self.assertIn("time", self.plan()["metrics"])

  def test_only_the_point_tried(self):
    """Only n=1 ran; it is the study's first repeat of it, n=2 is still to run."""
    p = self.plan()
    self.assertEqual([(r["slug"], r["rep"], r["run"] and r["run"]["state"]) for r in p["runs"]], [("n=1", 1, "completed"), ("n=2", 1, None)])
    self.assertEqual(p["counts"], {"completed": 1, "new": 1})
    self.assertEqual((p["runs"][0]["run"]["batch"], p["runs"][0]["run"]["counts"]), (self.reply["batch"], True))

  def test_in_the_studys_results(self):
    """Its value is in the study's results.csv, as a run of Run would be."""
    p = self.plan()
    self.assertIn("results.csv", p["downloads"])
    rows = list(csv.DictReader(io.StringIO(self.sb.get(f"/api/study/{self.name}/download/results.csv"))))
    self.assertEqual([(r["n"], r["repeat"], float(r["time"])) for r in rows], [("1", "1", 0.5)])

  def test_ls_copied_back_by_default(self):
    """A finished run's files: copied back by default (also on the machine); its outputs and stdout, nothing marked."""
    d = self.ls()
    self.assertEqual(d["where"], "local")
    self.assertEqual(set(d["wheres"]), {"local", "machine"})
    self.assertEqual(d["dir"], "")
    e = {x["name"]: x for x in d["entries"]}
    for f in ("out.txt", "stdout", "stderr"):
      self.assertIn(f, e)
      self.assertFalse(e[f]["dir"])
    self.assertEqual(e["out.txt"]["size"], 2)
    self.assertIn("job.sh", e, "copied back with the run")
    self.assertFalse([x for x in d["entries"] if "here" in x], "nothing made here yet")

  def test_ls_on_the_machine(self):
    """On the machine: everything the run directory has, each said copied back or not."""
    d = self.ls(where="machine")
    self.assertEqual(d["where"], "machine")
    self.assertEqual(d["root"], self.tr["run_dir"])
    e = {x["name"]: x for x in d["entries"]}
    self.assertIs(e["out.txt"]["local"], True)
    self.assertIs(e["stdout"]["local"], True)
    self.assertIs(e["job.sh"]["local"], True)

  def test_times_of_the_files(self):
    """Copied back: each file's modification time as it was there, to the ns; the original's change and creation times
    with it (in the list and a file's head); on the machine: its own."""
    there = os.stat(os.path.join(self.tr["run_dir"], "out.txt"))
    self.assertEqual(os.stat(os.path.join(self.local_dir(self.tr["id"]), "out.txt")).st_mtime_ns, there.st_mtime_ns)
    e, m = self.entries()["out.txt"], self.entries(where="machine")["out.txt"]
    f = self.sb.get(f"/api/run/{self.tr['id']}/file?where=local&path=out.txt")
    for x in (e, f):
      self.assertAlmostEqual(x["mtime"], there.st_mtime, places=5)
      self.assertAlmostEqual(x["ctime_there"], there.st_ctime, places=5)
      self.assertIn("btime_there", x)
    self.assertAlmostEqual(m["mtime"], there.st_mtime, places=5)
    self.assertAlmostEqual(m["ctime"], there.st_ctime, places=5)
    f = self.sb.get(f"/api/run/{self.tr['id']}/file?where=machine&path=out.txt")
    self.assertEqual((f["mtime"], f["ctime"]), (int(there.st_mtime), int(there.st_ctime)))

  def test_ls_search_below(self):
    """q with deep: the names below the directory with q in them."""
    d = self.ls(q="out", deep="1")
    self.assertEqual(d["q"], "out")
    self.assertEqual(sorted(x["name"] for x in d["entries"]), ["out.txt", "stdout"])

  def test_file_view(self):
    """A file of the run: copied back (its end, or its start) and on the machine."""
    rid = self.tr["id"]
    f = self.sb.get(f"/api/run/{rid}/file?where=local&path=stdout")
    self.assertEqual((f["where"], f["path"], f["cut"]), ("local", "stdout", False))
    self.assertIn("time: 0.500", f["text"])
    self.assertEqual(f["size"], len(f["text"].encode()))
    self.assertEqual(self.sb.get(f"/api/run/{rid}/file?where=local&path=out.txt&from=start")["text"], "1\n")
    m = self.sb.get(f"/api/run/{rid}/file?where=machine&path=job.sh")
    self.assertRegex(m["text"], r"bin/demo --n 1\b")
    self.assertEqual(self.sb.get(f"/api/run/{rid}/download?path=out.txt"), "1\n")

  def test_file_paths_outside_refused(self):
    """No path out of the run's directory; a file that is not there: not found."""
    rid = self.tr["id"]
    for path in (f"/api/run/{rid}/file?where=local&path=../../study.toml", f"/api/run/{rid}/ls?dir=..",
                 f"/api/run/{rid}/file?where=local&path=", f"/api/run/{rid}/ls?where=elsewhere"):
      with self.subTest(path=path), self.assertRaises(Exception) as e:
        self.sb.get(path)
      self.assertEqual(getattr(e.exception, "code", None), 400, path)
    for path in (f"/api/run/{rid}/file?where=local&path=nothing.txt", f"/api/run/{rid}/download?path=shipyard.started"):
      with self.subTest(path=path), self.assertRaises(Exception) as e:
        self.sb.get(path)
      self.assertEqual(getattr(e.exception, "code", None), 404, path)

  def test_job_script_copied_back(self):
    """Its job.sh copied back (the log says so: script local), not one of the files it wrote; shipyard's own counted."""
    rid = self.tr["id"]
    log = self.sb.get(f"/api/run/{rid}/log")
    self.assertEqual(log["script"], "local")
    self.assertIn("job.sh", self.entries(where="local"))
    self.assertNotIn("job.sh", [f["name"] for f in log["files"]])
    self.assertGreaterEqual(log["more"]["own"], 3)

  def test_made_here_and_changed_here(self):
    """A file written here after the copy back: made here; a directory with only such files: made here; a file
    copied back and written here since: changed here."""
    root = self.local_dir(self.tr["id"])
    made, sub, err = os.path.join(root, "notes.txt"), os.path.join(root, "plots"), os.path.join(root, "stderr")
    st, before = os.stat(err), Path(err).read_bytes()
    self.addCleanup(os.utime, err, ns=(st.st_atime_ns, st.st_mtime_ns))
    self.addCleanup(Path(err).write_bytes, before)
    self.addCleanup(lambda: os.path.exists(made) and os.remove(made))
    self.addCleanup(shutil.rmtree, sub, ignore_errors=True)
    with open(made, "w") as f:
      f.write("a note\n")
    os.mkdir(sub)
    with open(os.path.join(sub, "a.txt"), "w") as f:
      f.write("x\n")
    with open(err, "a") as f:
      f.write("written here\n")
    e = self.entries()
    self.assertEqual(e["notes.txt"].get("here"), "made")
    self.assertEqual(e["plots"].get("here"), "made")
    self.assertTrue(e["plots"]["dir"])
    self.assertEqual(e["stderr"].get("here"), "changed")
    for f in ("out.txt", "stdout"):
      self.assertNotIn("here", e[f], f)
    self.assertEqual(self.entries(dir="plots")["a.txt"].get("here"), "made")
    self.assertFalse([x for x in self.ls(where="machine")["entries"] if "here" in x], "on the machine: no such marks")

  def test_try_needs_points_and_machines(self):
    """A Try without points or machines, or a mode there is not: refused, nothing submitted."""
    url = f"/api/study/{self.name}/submit"
    for body in ({"mode": "try", "on": [TARGET]}, {"mode": "try", "points": ["n=2"]}, {"mode": "nope", "points": ["n=2"], "on": [TARGET]}):
      with self.subTest(body=body):
        status, reply = self.sb.post(url, body, ok=False)
        self.assertEqual(status, 400, reply)
        self.assertTrue(reply.get("error"), reply)
    self.assertIsNone(self.tried("n=2"))

  def test_try_on_another_machine_is_refused(self):
    """A Try on a machine not a target of the study, or of a point it does not have, is refused, naming it
    (not a silent Try of nothing)."""
    for points, on, named in ((["n=2"], ["elsewhere"], "elsewhere"), (["n=9"], [TARGET], "n=9")):
      with self.subTest(points=points, on=on):
        code, r = self.sb.post(f"/api/study/{self.name}/submit", {"mode": "try", "points": points, "on": on}, ok=False)
        self.assertEqual(code, 400, r)
        self.assertIn(named, r["error"])
    self.assertIsNone(self.tried("n=2"))

  def test_cancel_with_nothing_under_way(self):
    """Cancel with no run under way cancels none (the completed one stays completed)."""
    self.assertEqual(self.sb.post(f"/api/study/{self.name}/cancel", {})["cancelled"], 0)
    self.assertEqual(self.tried("n=1")["state"], "completed")


class TryAgainTest(TryMixin, ServerTest):
  """n=1 tried, then tried again: two runs of the study, the first as it was; the tick of Post-process takes one out."""
  name = "tagain"

  @classmethod
  def prepare(cls, sb):
    sb.add_study(cls.name, try_study(cls.name))

  def test_two_runs(self):
    ids = []
    for _ in range(2):
      self.assertEqual(self.submit_try("n=1")["runs"], 1)
      x = self.wait_state("n=1", ("completed", "failed", "cancelled", "lost"), also=lambda x: x["id"] not in ids)
      self.assertEqual((x["state"], x["attempt"]), ("completed", 1), self.sb.server_log()[-3000:])
      ids.append(x["id"])
    of = lambda: [(r["rep"], r["run"] and r["run"]["id"]) for r in self.plan()["runs"] if r["slug"] == "n=1"]  # noqa: E731
    self.assertEqual(of(), [(1, ids[0]), (2, ids[1])])
    self.assertEqual(self.plan()["counts"], {"completed": 2, "new": 1})  # (n=2: to run; n=1 has more than it needs)
    self.assertEqual(len({self.local_dir(i) for i in ids}), 2)
    self.assertEqual(self.sb.post(f"/api/study/{self.name}/dont_count", {"runs": [[ids[0], None]], "off": True}), {"changed": 1})
    self.assertEqual(of(), [(None, ids[0]), (1, ids[1])])
    rows = list(csv.DictReader(io.StringIO(self.sb.get(f"/api/study/{self.name}/download/results.csv"))))
    self.assertEqual([r["repeat"] for r in rows], ["1"])
    self.assertEqual(self.sb.get(f"/api/run/{ids[1]}")["rep"], 1)


class TryCancelTest(TryMixin, ServerTest):
  """A run kept pending (the fake Slurm's pend), cancelled, then tried again."""
  name = "tcan"

  @classmethod
  def prepare(cls, sb):
    sb.add_study(cls.name, try_study(cls.name))

  def test_pending_cancelled_tried_again(self):
    pend = self.sb.slurm / "pend"
    pend.touch()
    self.addCleanup(lambda: pend.unlink(missing_ok=True))
    self.assertEqual(self.submit_try("n=2")["runs"], 1)
    x = self.wait_state("n=2", ("pending",), also=lambda x: x["reason"])  # (once the machine was asked)
    self.assertEqual(x["reason"], "Priority", "the pending reason, as squeue says")
    self.assertIsNone(x["started"])
    task = self.sb.slurm / f"run_{x['job']}"
    self.assertIn("PENDING", task.read_text())
    d = self.sb.get(f"/api/run/{x['id']}/ls")
    self.assertEqual((d["where"], d["wheres"], d["root"]), ("machine", ["machine"], x["run_dir"]), "under way: on the machine")
    self.assertIn("job.sh", {e["name"] for e in d["entries"]})

    # (a cancel of another point, or on another machine leaves it)
    for body in ({"points": ["n=1"]}, {"on": ["elsewhere"]}):
      with self.subTest(cancel=body):
        self.assertEqual(self.sb.post(f"/api/study/{self.name}/cancel", body)["cancelled"], 0)
    self.assertEqual(self.tried("n=2")["state"], "pending")

    self.assertEqual(self.sb.post(f"/api/study/{self.name}/cancel", {"points": ["n=2"]})["cancelled"], 1)
    x = self.wait_state("n=2", ("cancelled",), timeout=60)
    self.assertFalse(task.exists(), "scancel: the task is gone from the queue")
    self.assertIn("CANCELLED", (self.sb.slurm / f"done_{x['job']}").read_text())
    self.assertEqual(self.plan()["counts"], {"cancelled": 1, "new": 2})

    # tried again (pend gone): a new run, which completes; the cancelled one stays
    pend.unlink()
    r = self.submit_try("n=2")
    self.assertEqual(r["runs"], 1, r)
    self.assertEqual(r["builds"], [], "built already")
    y = self.wait_state("n=2", ("completed", "failed", "lost"))
    self.assertEqual(y["state"], "completed", self.sb.server_log()[-3000:])
    self.assertGreater(y["id"], x["id"])
    self.assertNotEqual((y["job"], y["run_dir"]), (x["job"], x["run_dir"]))
    self.assertEqual(y["metrics"], {"time": 1.0})
    self.assertIsNone(y["error"])
    p = self.plan()
    self.assertEqual([(r["slug"], r["run"] and r["run"]["state"]) for r in p["runs"]], [("n=1", None), ("n=2", "cancelled"), ("n=2", "completed")])
    self.assertEqual(p["counts"], {"completed": 1, "new": 1})  # (of n=2 the one that counts)
    rows = list(csv.DictReader(io.StringIO(self.sb.get(f"/api/study/{self.name}/download/results.csv"))))
    self.assertEqual([(r["n"], float(r["time"])) for r in rows if r["state"] == "completed"], [("2", 1.0)])


class TryRunningCancelTest(TryMixin, ServerTest):
  """A run kept running (the fake Slurm's hold), its files on the machine meanwhile, cancelled."""
  name = "trun"

  @classmethod
  def prepare(cls, sb):
    sb.add_study(cls.name, try_study(cls.name))

  def test_running_cancelled(self):
    hold = self.sb.slurm / "hold"
    hold.touch()
    self.addCleanup(lambda: hold.unlink(missing_ok=True))
    # (a held task never ends by itself: gone from the fake queue in any case, or tearDown's wait_jobs waits on it)
    self.addCleanup(lambda: [f.unlink(missing_ok=True) for f in self.sb.slurm.glob("run_*")])
    self.assertEqual(self.submit_try("n=1")["runs"], 1)
    x = self.wait_state("n=1", ("running",), also=lambda x: x["nodelist"])
    self.assertEqual(x["nodelist"], "fakenode")
    self.assertIsNotNone(x["started"])
    self.assertIsNone(x["finished"])
    self.assertEqual(self.plan()["counts"], {"running": 1, "new": 1})
    d = self.sb.get(f"/api/run/{x['id']}/ls")
    self.assertEqual((d["where"], d["wheres"]), ("machine", ["machine"]), "under way: its files on the machine")
    self.assertIn("job.sh", {e["name"] for e in d["entries"]})
    r = self.sb.post(f"/api/study/{self.name}/submit", {"mode": "fill", "points": ["n=1"], "on": [TARGET]})
    self.assertEqual((r["runs"], r["batch"]), (0, None), "under way: it counts, nothing to fill")

    self.assertEqual(self.sb.post(f"/api/study/{self.name}/cancel", {})["cancelled"], 1)
    self.assertFalse((self.sb.slurm / f"run_{x['job']}").exists(), "scancel: gone from the queue")
    y = self.wait_state("n=1", ("cancelled", "completed", "failed", "lost"), timeout=60)
    self.assertEqual(y["state"], "cancelled", y)
    self.assertIsNotNone(y["finished"])
    self.assertEqual(self.plan()["counts"], {"cancelled": 1, "new": 2})
    self.assertEqual(self.sb.post(f"/api/study/{self.name}/cancel", {})["cancelled"], 0, "nothing under way")


class DeletedListTest(PageTest):
  """A study removed: under Deleted (N) in the list of studies, which stays open as the list is drawn anew."""

  @classmethod
  def prepare(cls, sb):
    sb.add_study("gone1")

  def test_deleted_stays_open(self):
    self.sb.post("/api/study/gone1/delete", {})
    pg = self.open("#/runs")
    d = pg.locator('#run-list details[data-k="deleted"]')
    expect(d.locator("summary")).to_have_text("Deleted (1)")
    d.locator("summary").click()
    expect(d).to_have_attribute("open", "")
    page_modules(pg)
    pg.evaluate("shipyard.loadRun(true)")
    pg.wait_for_timeout(3000)  # (its 'removed … ago' another text)
    pg.evaluate("shipyard.loadRun(true)")
    expect(d).to_have_attribute("open", "")
    expect(d.locator("a.item")).to_contain_text("gone1")


class ToRunPageTest(PageTest):
  """The study demo, no run yet: its runs read 'to run' (hollow badges), not 'new' (Builds' word); stored as 'new'."""

  def test_not_run_reads_to_run(self):
    pg = self.open("#/runs/demo/runs")
    chips = pg.locator("#run-view .detail .row:has(h3) .chips.counts .badge")
    expect(chips).to_have_text(["2 to run"])
    expect(chips.first).to_have_class(re.compile(r"\bhollow\b"))
    tds = pg.locator("#run-view table.runs td .badge.s-new")
    expect(tds).to_have_count(2)
    expect(tds).to_have_text(["to run", "to run"])
    for i in range(2):
      expect(tds.nth(i)).to_have_class(re.compile(r"\bhollow\b"))
    self.assertEqual(self.sb.get("/api/study/demo")["counts"], {"new": 2})


class TryPairedPageTest(TryMixin, PageTest):
  """Try… of a study with paired values: one block of them, a box each pair (a value there twice: once); what is
  submitted is the pairs ticked, rows, not a list of each."""
  name = "tpair"

  @classmethod
  def prepare(cls, sb):
    sb.add_study(cls.name, try_study(cls.name).replace("n = [1, 2]", 'n = [1]\n\n    [zip]\n    kind = ["strong", "weak", "weak"]\n    w = [0, 1, 2]'))

  def test_pairs_ticked_together(self):
    pg = self.open(f"#/runs/{self.name}/runs")
    pg.locator('button[data-run="try"]').click()
    dl = pg.locator("dialog.ask")
    block = dl.locator(".tvals > div")
    expect(block).to_have_count(1)
    expect(block.locator("b")).to_contain_text("kind, w")
    expect(block.locator("b")).to_contain_text("(paired)")
    expect(block.locator("label")).to_have_text(["strong, 0", "weak, 1", "weak, 2"])
    block.locator('[data-ti="1"]').uncheck()
    dl.locator("[data-tall='1']").click()
    expect(dl.locator("[data-tpt]:visible")).to_have_count(2)
    dl.locator(f'[data-ton="{TARGET}"]').check()
    expect(dl.locator("[data-tsum]")).to_have_text("2 runs")
    with pg.expect_request(lambda r: r.url.endswith("/submit") and r.method == "POST") as rq:
      dl.locator("[data-tgo]").click()
      pg.locator("dialog.ask", has_text="Not verified").locator('button[value="anyway"]').click()
    self.assertEqual(rq.value.post_data_json["values"], {"kind,w": [["strong", 0], ["weak", 2]]})
    self.sb.wait_for(lambda: self.tried("n=1_kind=weak_w=2"), 30, msg="the Try's runs")
    self.assertTrue(self.tried("n=1_kind=strong_w=0"))
    self.assertIsNone(self.tried("n=1_kind=weak_w=1"), "the pair not ticked")
    self.assertEqual(pg.errors, [])


class TryPageTest(TryMixin, PageTest):
  """The run view: Try… (its dialog), the run's cell, its Files tab; Cancel of a pending run."""
  name = "tpage"

  @classmethod
  def prepare(cls, sb):
    sb.add_study(cls.name, try_study(cls.name))

  def open_runs(self):
    pg = self.open(f"#/runs/{self.name}/runs")
    expect(pg.locator("#v-run")).to_be_visible()
    expect(pg.locator('button[data-run="try"]')).to_be_enabled()
    return pg

  def completed_run(self, slug="n=1"):
    """The completed run of slug (tried through the API if it is not)."""
    x = self.tried(slug)
    if not x or x["state"] != "completed":
      self.submit_try(slug)
    return self.wait_state(slug, ("completed",))

  def cell(self, pg, run_id):
    return pg.locator(f'td.rc[data-rid="{run_id}"]')

  def test_a_try_dialog(self):
    """Try… asks for the points and machines (Try disabled until they are chosen), then (not verified
    there) whether to run anyway; the run it submits shows in its cell, completed with its value."""
    pg = self.open_runs()
    pg.locator('button[data-run="try"]').click()
    dl = pg.locator("dialog.ask")
    expect(dl).to_be_visible()
    go = dl.locator("[data-tgo]")
    expect(go).to_be_disabled()
    self.assertEqual(sorted(dl.locator("[data-tpt]").evaluate_all("xs => xs.map(x => x.dataset.tpt)")), ["n=1", "n=2"])
    dl.locator('[data-tpt="n=1"]').check()
    expect(go).to_be_disabled()
    dl.locator(f'[data-ton="{TARGET}"]').check()
    expect(dl.locator("[data-tsum]")).to_have_text("1 run")
    expect(go).to_be_enabled()
    go.click()
    gate = pg.locator("dialog.ask", has_text="Not verified")  # (never verified there: Verify first, or Run anyway)
    expect(gate).to_contain_text(TARGET)
    gate.locator('button[value="anyway"]').click()
    expect(dl).to_have_count(0)
    x = self.sb.wait_for(lambda: self.tried("n=1"), 30, msg="the Try's run")
    self.assertIsNone(self.tried("n=2"), "only the point ticked")
    x = self.wait_state("n=1", ("completed", "failed", "cancelled", "lost"))
    self.assertEqual(x["state"], "completed", self.sb.server_log()[-3000:])
    cell = self.cell(pg, x["id"])
    expect(cell.locator(".badge")).to_have_text("completed", timeout=30000)
    expect(cell).to_contain_text("time=0.5", timeout=30000)  # (the run view reloads at most every 5 s)
    expect(pg.locator("[data-rmode]")).to_have_count(0)  # (one pool: no Trials)

  def test_b_files_tab_made_here(self):
    """A run's Files tab lists its files copied back; one written here after is tagged made here; a file opens."""
    x = self.completed_run()
    root = self.local_dir(x["id"])
    pg = self.open_runs()
    self.cell(pg, x["id"]).click()
    pg.locator('[data-logtab="@files"]').first.click()
    table = pg.locator("#br-table")
    expect(table.locator('[data-bropen="out.txt"]')).to_be_visible()
    expect(table.locator(".heretag")).to_have_count(0)
    expect(table.locator("th").nth(2)).to_have_text("modified")
    sec = r"\d{1,2}:\d\d:\d\d"  # (to the second)
    expect(table.locator('[data-bropen="out.txt"] td').nth(2)).to_have_attribute(
      "title", re.compile(rf"^modified [^·]*{sec}[^·]* · changed there [^·]*{sec}[^·]* · created there ([^·]*{sec}[^·]*|–)$"))
    made = os.path.join(root, "made.txt")
    with open(made, "w") as f:
      f.write("written after the run 4242\n")
    self.addCleanup(lambda: os.path.exists(made) and os.remove(made))
    pg.locator("[data-brref]").click()
    row = table.locator('[data-bropen="made.txt"]')
    expect(row.locator(".heretag")).to_have_text("made here")
    expect(table.locator(".heretag")).to_have_count(1)
    expect(row.locator("td").nth(2)).to_have_attribute("title", re.compile(r"^modified [^·]+$"))  # (not copied back: only its own)
    row.click()
    expect(pg.locator(f'pre[data-keep="log:{x["id"]}:@b:local:made.txt"]')).to_contain_text("written after the run 4242")
    pg.locator('[data-logtab="@files"]').first.click()  # (a file opens in a tab of its own: back to the list)
    table.locator('[data-bropen="out.txt"]').click()
    expect(pg.locator(f'pre[data-keep="log:{x["id"]}:@b:local:out.txt"]')).to_have_text(re.compile(r"^\s*1\s*$"))
    expect(pg.locator("#run-view div.row.meta .brtimes")).to_contain_text("changed there")

  def test_b_files_escaped(self):
    """Names and paths in Files as Tab in a shell types them (the list, its title, the tab opened, the directory copied);
    the filter finds a name pasted so."""
    x = self.completed_run()
    root = self.local_dir(x["id"])
    name = "a=b @c.txt"
    with open(os.path.join(root, name), "w") as f:
      f.write("odd name 77\n")
    self.addCleanup(lambda: os.path.exists(os.path.join(root, name)) and os.remove(os.path.join(root, name)))
    pg = self.open_runs()
    self.cell(pg, x["id"]).click()
    pg.locator('[data-logtab="@files"]').first.click()
    row = pg.locator(f'#br-table [data-bropen="{name}"]')
    expect(row.locator("td.mono")).to_have_text("a\\=b\\ \\@c.txt")
    self.assertTrue(row.get_attribute("title").startswith("a\\=b\\ \\@c.txt"))
    self.assertIn("/n=1/", root)  # (its point's directory)
    expect(pg.locator(".brfull button")).to_have_attribute("data-copy", re.compile(r"/n\\=1/[0-9]+$"))
    expect(pg.locator(".brfull .mono")).to_contain_text("n\\=1/")
    pg.locator("#br-q").fill("a\\=b\\ \\@")
    expect(pg.locator("#br-table tr[data-bropen]")).to_have_count(1)
    expect(row).to_be_visible()
    row.click()
    expect(pg.locator(f'pre[data-keep="log:{x["id"]}:@b:local:{name}"]')).to_contain_text("odd name 77")
    expect(pg.locator("[data-logtab].on")).to_contain_text("a\\=b\\ \\@c.txt")
    expect(pg.locator("#run-view div.row.meta > code").filter(has_text="c.txt")).to_have_text("a\\=b\\ \\@c.txt")

  def test_c_cancel_pending(self):
    """A pending run shows pending with its reason; Cancel (confirmed) cancels it."""
    pend = self.sb.slurm / "pend"
    pend.touch()
    self.addCleanup(lambda: pend.unlink(missing_ok=True))
    x = self.tried("n=2")
    if x and x["state"] not in ("completed", "failed", "cancelled", "lost"):
      self.fail(f"n=2 under way already: {x}")
    self.submit_try("n=2")
    x = self.wait_state("n=2", ("pending",), also=lambda x: x["reason"])  # (once the machine was asked)
    pg = self.open_runs()
    cell = self.cell(pg, x["id"])
    expect(cell.locator(".badge")).to_have_text("pending")
    expect(cell).to_contain_text("Priority")
    cancel = pg.locator('button[data-run="cancel"]')
    expect(cancel).to_be_enabled()
    asked = []
    pg.once("dialog", lambda d: (asked.append(d.type), d.accept()))
    cancel.click()
    expect(cell.locator(".badge")).to_have_text("cancelled", timeout=30000)
    self.assertEqual(asked, ["confirm"], "it asks first")
    self.assertEqual(self.tried("n=2")["state"], "cancelled")
    self.assertFalse((self.sb.slurm / f"run_{x['job']}").exists(), "scancel: gone from the queue")
    expect(cancel).to_be_disabled()

  def test_d_an_old_link(self):
    """A link of before one pool of runs (?trial, ?kept=K): the study's runs, the run open (in its tab)."""
    x = self.completed_run()
    for q in ("trial", "kept=1"):
      pg = self.open(f"#/runs/{self.name}/run/{x['id']}?{q}", wait="#run-detail #run-head")
      expect(pg.locator(f'#run-view .svhead [role=tab][data-rtab="run:{x["id"]}"]')).to_have_attribute("aria-selected", "true")
      pg.locator('[data-rtab="runs"]').click()
      expect(pg.locator(f'#run-view td.rc[data-rid="{x["id"]}"]')).to_have_count(1)

  def test_e_the_tick_of_post_process(self):
    """Unticked in Post-process: at once no repeat of its point, the others' places with it, not part of Save; the table of
    Runs marks it; ticked again: as it was."""
    for _ in range(2):
      x = self.tried("n=1")
      self.submit_try("n=1")
      self.wait_state("n=1", ("completed",), also=lambda y, x=x: not x or y["id"] > x["id"])
    places = lambda: {r["run"]["id"]: r["rep"] for r in self.plan()["runs"] if r["slug"] == "n=1" and r["run"]}  # noqa: E731
    was = places()
    first = next(i for i, rep in was.items() if rep == 1)
    pg = self.open(f"#/runs/{self.name}/process", wait=f'[data-ppin="{first}"]')
    tick = pg.locator(f'[data-ppin="{first}"]')
    expect(tick).to_be_checked()
    tick.click()
    expect(pg.locator("[data-ppall]")).to_be_visible()
    self.sb.wait_for(lambda: places()[first] is None, 20, msg="no repeat any more")
    self.assertEqual({i: r for i, r in places().items() if i != first}, {i: r - 1 for i, r in was.items() if i != first})
    expect(pg.locator("[data-ppsave]")).to_be_disabled()  # (nothing to save)
    expect(pg.locator(f'tr[data-pprun="{first}"]')).to_contain_text(f"#{first}")
    pg.locator('[data-rtab="runs"]').click()
    pg.locator("#run-view [data-older]").first.click()
    row = pg.locator(f'#run-view tr.older tr[data-rid="{first}"]')
    expect(row).to_contain_text("does not count")
    expect(row).to_contain_text(f"#{first}")
    pg.locator('[data-rtab="process"]').click()
    pg.locator("[data-ppall]").click()
    self.sb.wait_for(lambda: places() == was, 20, msg="as it was")
    expect(tick).to_be_checked()


if __name__ == "__main__":
  unittest.main()
