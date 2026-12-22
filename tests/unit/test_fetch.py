"""Fetch (runs/fetch.py) of a study of data points: the files the study copies back that completed attempts miss, copied
from their directories on the machine or from where they were written; nothing here is replaced; what came of each; and
what of it is missing at all (runs/states.py missing_files, of an attempt as of a run: attcopy.py attempt_missing).

Of runs of before, not here: a run of several points (one_run: no attempt is), what was missing of each of its points and
how many files of them (CountTest), deleting runs (runs_kept: Delete… of attempts says nothing of files missing)."""

import json
import os
import time
from unittest import mock

from tests.pointcase import STEP, PointCase

from shipyard.hub import NoAnswer

OUT = '[[output]]\nname = "o"\npath = "{}"'
VALUE = '\n[[extract]]\nname = "t"\nfile = "o"\nhow = "json"\nkey = "t"'
NOW = int(time.time())
OWN = {"stdout": "x", "step.sh": "#!/bin/bash\n"}  # (an attempt's own files, copied back)


class FetchCase(PointCase):
  def ran(self, slug="n=1", k=1, files=None, here=None, began=NOW - 1000, ended=NOW - 900, rep=1, **cols):
    """An attempt of the point n=… completed (its job's queued: k), with the files of its directory on the machine and those
    copied back (here)."""
    d = self.sb.root / "studies" / self.name / "runs" / "local" / slug / str(k)
    aid = self.att(f"step=a_{slug}", rep, queued=k, started=began, finished=ended, dir=str(d), copied=json.dumps({"stdout": [1, ended]}), asked="[]", **cols)
    for top, fs in ((d, {**OWN, **(files or {})}), (self.local(aid), {**OWN, **(here or {})})):
      for n, text in fs.items():
        (top / n).parent.mkdir(parents=True, exist_ok=True)
        (top / n).write_text(text)
        os.utime(top / n, (ended, ended))
    return aid

  def put(self, name, text="{}", at=NOW - 950):
    """A file written elsewhere ($SCRATCH)."""
    p = self.scratch / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    os.utime(p, (at, at))
    return p

  @property
  def scratch(self):
    return self.sb.tmp / "scratch"

  def row(self, aid):
    return self.y.one("SELECT * FROM attempts WHERE id=?", (aid,))

  def states(self):
    return self.y.fetch_view(self.y.study(self.name))[1]

  def fetch(self, *ids, **kw):
    got = self.y.fetch_runs(self.name, list(ids) or None, wait=True, **kw)
    self.assertEqual(self.y.q("SELECT id FROM attempts WHERE fetching IS NOT NULL"), [])
    return got

  def why(self, aid):
    return {x["what"]: x["why"] for x in self.states()[aid]["missing"]}

  def here(self, aid):
    d = self.y.attempt_local(self.y.study(self.name), self.row(aid))
    self.assertEqual(list(d.parent.glob(".*copying*")), [])
    return {str(p.relative_to(d)): p.read_text() for p in d.rglob("*") if p.is_file()}

  def set_job(self, aid, **cols):
    """Columns of the attempt's job."""
    self.y.x(f"UPDATE jobs SET {', '.join(f'{k}=?' for k in cols)} WHERE id=(SELECT job FROM attempts WHERE id=?)", (*cols.values(), aid))


class FetchTest(FetchCase):
  def test_copied(self):
    """Only what is missing, with the files of a directory it matches; its values, the results, and what shipyard copied."""
    self.study()
    a = self.ran(files={"out.json": '{"t": 3}', "trace/r0/x.txt": "0", "trace/r1/x.txt": "1", "big.bin": "no"}, here={"mine.txt": "made here"})
    b = self.ran("n=2", 2, files={"out.json": '{"t": 4}', "trace/x": ""})
    self.study(tail=OUT.format("out.json") + VALUE + '\n[[output]]\npath = "trace"')
    self.assertEqual(self.why(a), {"o": "not asked for then", "trace": "not asked for then"})
    self.assertEqual(self.fetch(a), {"runs": [a], "machines": []})
    self.assertEqual(self.here(a), {**OWN, "mine.txt": "made here", "out.json": '{"t": 3}', "trace/r0/x.txt": "0", "trace/r1/x.txt": "1"})
    r, e = self.row(a), self.states()
    self.assertEqual((e[a]["current"], e[a]["missing"], e[b]["current"]), ("yes", [], "files missing"))
    self.assertEqual(json.loads(r["metrics"]), {"t": 3})
    self.assertEqual(json.loads(r["copied"])["out.json"], [8, NOW - 900])  # (its time there)
    self.assertNotIn("mine.txt", json.loads(r["copied"]))
    self.assertEqual({k: v["what"] for k, v in json.loads(r["fetched"]).items()}, {"o": "copied", "trace": "copied"})
    self.assertIn(",3", self.y.study(self.name).results.read_text())
    self.assertEqual(self.fetch()["runs"], [b])  # (all that miss some)
    self.assertEqual(self.fetch(), {"runs": [], "machines": []})

  def test_times_to_the_ns(self):
    """Fetched files keep their modification time to the ns, the original's change and creation times are kept with the
    attempt, with those it had of the files copied back before; one written elsewhere too (its time, not its link's)."""
    self.study()
    had = {"stdout": [NOW - 900.5, NOW - 800.25, None]}
    a = self.ran(files={"out.json": "1"}, times=json.dumps(had))
    d = self.sb.root / "studies" / self.name / "runs/local/n=1/1"
    os.utime(d / "out.json", ns=(1, (NOW - 950) * 10**9 + 123456789))
    p = self.put("w.json", at=NOW - 940)
    os.utime(p, ns=(1, (NOW - 940) * 10**9 + 987654321))
    (d / "w.json").symlink_to(p)
    self.study(tail=OUT.format("out.json") + '\n[[output]]\nname = "w"\npath = "w.json"')
    self.fetch(a)
    times, here = json.loads(self.row(a)["times"]), self.local(a)
    self.assertEqual(sorted(times), ["out.json", "stdout", "w.json"])
    self.assertEqual(times["stdout"], had["stdout"])
    for n, f, ns in (("out.json", d / "out.json", 123456789), ("w.json", p, 987654321)):
      self.assertEqual(f.stat().st_mtime_ns % 10**9 // 1000, ns // 1000, n)  # (to the ns where its file system keeps them: some to 100 ns, the CI's)
      self.assertEqual((here / n).stat().st_mtime_ns, f.stat().st_mtime_ns, n)
      self.assertAlmostEqual(times[n][0], f.stat().st_mtime, places=5)
      self.assertAlmostEqual(times[n][1], f.stat().st_ctime, places=5)
    self.assertEqual(json.loads(self.row(a)["copied"])["out.json"], [1, NOW - 950])

  def test_not_there(self):
    """It stays missing, why; the others of the attempt come; asked again it is looked for again."""
    self.study()
    a = self.ran(files={"b.txt": "b"})
    self.study(tail=OUT.format("out.json") + '\n[[output]]\nname = "b"\npath = "b.txt"')
    self.fetch(a)
    e = self.states()[a]
    self.assertEqual((e["current"], e["missing"], e["counts"]), ("files missing", [{"what": "o", "why": "not there"}], True))
    self.y.points_summary(self.y.study(self.name))
    self.assertEqual(self.y._summary[self.name][2]["fetchable"], [])  # (Needs attention: no Fetch of it again)
    self.study(tail=OUT.format("other.json"))  # (the output of the name is another now: not what was said of it)
    self.assertEqual(self.why(a), {"o": "not asked for then"})
    (self.sb.root / "studies" / self.name / "runs/local/n=1/1/other.json").write_text("1")
    self.fetch(a)
    self.assertEqual(self.why(a), {})

  def test_directory_gone(self):
    self.study()
    a, b = self.ran(files={"out.json": "1"}), self.ran(k=2, rep=2, files={"out.json": "another attempt's"}, dir_gone=1)
    self.study(tail=OUT.format("out.json"))
    os.rename(self.row(a)["dir"], self.row(a)["dir"] + "-away")
    self.assertEqual(self.why(b), {"o": "directory gone"})
    self.fetch()
    self.assertEqual((self.why(a), self.why(b)), ({"o": "directory gone"},) * 2)
    self.assertNotIn("out.json", self.here(b))

  def test_never_replaced(self):
    """A file here of the same name stays, said; one removed here since comes again."""
    self.study()
    a = self.ran(files={"d/1.txt": "there", "d/2.txt": "there"}, here={"d/1.txt": "changed here"})
    self.study(tail=OUT.format("d/2.txt") + '\n[[output]]\nname = "d"\npath = "d/[12].txt"\n[[output]]\nname = "e"\npath = "d/3.txt"')
    self.fetch(a)
    self.assertEqual((self.here(a)["d/1.txt"], self.here(a)["d/2.txt"], self.why(a)), ("changed here", "there", {"e": "not there"}))
    self.study(tail=OUT.format("d/*.txt") + '\n[[output]]\nname = "e"\npath = "d/3.txt"')
    (self.local(a) / "d/2.txt").unlink()
    (self.local(a) / "d/1.txt").rename(self.local(a) / "d/9.log")
    self.assertEqual(self.why(a)["o"], "removed here since")
    (self.local(a) / "d/3.txt").mkdir()  # (no file: the output is missing still, and nothing is put over it)
    self.fetch(a)
    self.assertEqual({k for k in self.here(a) if k.startswith("d/")}, {"d/1.txt", "d/2.txt", "d/9.log"})

  def test_a_file_where_a_directory_goes(self):
    """A file made here in the way of a directory: it stays, said; the other files, and the other attempts, still come."""
    self.study()
    a, b = self.ran(files={"d/1.txt": "there", "e.txt": "e"}, here={"d": "made here"}), self.ran("n=2", 2, files={"d/1.txt": "there", "e.txt": "e"})
    self.study(tail=OUT.format("d/*.txt") + '\n[[output]]\nname = "e"\npath = "e.txt"')
    self.fetch()
    self.assertEqual((self.here(a)["d"], self.here(a)["e.txt"], self.here(b)["d/1.txt"], self.why(b)), ("made here", "e", "there", {}))
    self.assertEqual(json.loads(self.row(a)["fetched"])["o"]["kept"], ["d/1.txt"])

  def test_which_attempts(self):
    """Of a Run, of points, on a machine; outdated ones too; none under way or failed."""
    self.study()
    b = self.collect()
    a, c, d = self.ran(files={"out.json": "1"}, batch=b), self.ran("n=2", 2, files={"out.json": "2"}), self.ran("n=2", 3, rep=2, files={"out.json": "3"})
    bad, busy = self.ran("n=2", 4, rep=3, state="failed"), self.att("step=a_n=2", 4, state="running", queued=5)
    self.study(tail=OUT.format("out.json"), step="echo more\n" + STEP)
    self.assertEqual({self.states()[x]["current"] for x in (a, c, d)}, {"outdated"})
    self.assertEqual(self.fetch(batch=b)["runs"], [a])
    self.assertEqual(self.fetch(points=["step=a_n=2"], on=["elsewhere"])["runs"], [])
    self.assertEqual(self.fetch(c, d, points=["step=a_n=2"], on=["local"])["runs"], [c, d])
    for aid, said in ((bad, "is failed"), (busy, "is running")):
      with self.assertRaisesRegex(ValueError, f"attempt {aid} {said}: Fetch is for completed attempts"):
        self.fetch(aid)
    with self.assertRaisesRegex(ValueError, "has no attempt 99999"):
      self.fetch(99999)

  def test_not_reached(self):
    """Said at the attempt, what came stays; the next one goes on. A machine disconnected: not asked."""
    self.study()
    a = self.ran(files={"a.txt": "a", "out.json": "1"})
    self.study(tail=OUT.format("out.json"))
    m = type(self.y.machine("local"))
    with mock.patch.object(m, "sh", side_effect=NoAnswer("local: no answer")):
      self.fetch(a)
    self.assertEqual(self.why(a), {"o": "not copied (local: no answer)"})
    self.y.points_summary(self.y.study(self.name))
    self.assertEqual(self.y._summary[self.name][2]["fetchable"], [a])  # (Needs attention's Fetch)
    self.y.set_setting("disconnected:local", "1")
    self.assertEqual(self.fetch(a), {"runs": [], "machines": [{"machine": "local", "error": "disconnected: connect it first"}]})
    self.y.set_setting("disconnected:local", "0")
    self.fetch(a)
    self.assertEqual(self.why(a), {})

  def test_goes_on_after_a_restart(self):
    self.study()
    a = self.ran(files={"out.json": "1"}, fetching=NOW - 50)
    self.study(tail=OUT.format("out.json"))
    left = self.local(a).parent / f".{a}.copying-x"
    left.mkdir()
    (left / "lock").touch()
    (left / "file").write_text("half")  # (what the one killed was unpacking)
    with self.y.fetch_lock("local"):  # (another shipyard is at it)
      self.y.fetch_left()
      self.assertEqual(self.row(a)["fetching"], NOW - 50)
    self.y.fetch_left()
    for t in self.y.starting:
      t.join(60)
    self.assertEqual((self.row(a)["fetching"], self.why(a), self.here(a)["out.json"]), (None, {}, "1"))  # (here: nothing left beside it)

  def test_an_attempt_deleted_meanwhile(self):
    self.study()
    a = self.ran(files={"out.json": "1"})
    self.study(tail=OUT.format("out.json"))
    look, d = self.y.fetch_look, self.local(a)

    def gone(*args):
      look(*args)
      self.y.delete_attempts(self.name, {"attempts": [a]})
    with mock.patch.object(self.y, "fetch_look", gone):
      self.fetch(a)
    self.assertFalse(d.exists())

  def test_its_copy_back_failed(self):
    """Nothing of it is here: its output is missing too, and comes with the rest."""
    self.study(tail=OUT.format("out.json"))
    a = self.ran(files={"out.json": "1"}, problems='["collect: local: no answer"]')
    self.y.x("UPDATE attempts SET copied=NULL, asked=NULL WHERE id=?", (a,))
    self.y.remove_local(self.local(a))
    self.assertEqual(self.why(a), dict.fromkeys(("stdout", "o"), "its copy back failed"))
    self.fetch(a)
    self.assertEqual((set(self.here(a)), self.why(a)), ({*OWN, "out.json"}, {}))
    self.assertEqual((json.loads(self.row(a)["problems"]), set(json.loads(self.row(a)["copied"]))), ([], {*OWN, "out.json"}))

  def test_its_study_was_away(self):
    """Its job ended while the study was not there (not mounted, its study.toml broken): nothing of it was copied back, its
    stdout too; Fetch brings it all once the study is there."""
    tail = OUT.format("out.json") + "\n[[extract]]\nname = \"t\"\nregex = 'time: (.*)'"
    self.study(tail=tail)
    d = self.sb.root / "studies" / self.name / "r1"
    d.mkdir(parents=True)
    for n, text in (("stdout", "time: 7\n"), ("step.sh", "#!/bin/bash\n"), ("out.json", "1")):
      (d / n).write_text(text)
    a = self.att(dir=str(d), started=NOW - 1000, finished=NOW - 900)
    f = self.sb.studies / self.name / "study.toml"
    for away in (lambda: f.rename(f.with_suffix(".away")), lambda: f.write_text("= broken")):
      away()
      self.y.x("UPDATE attempts SET copying=? WHERE id=?", (NOW, a))
      self.y.copy_attempts("local", [a])
      self.study(tail=tail)
      self.assertEqual(self.why(a), dict.fromkeys(("stdout", "o"), "its copy back failed"))
    self.fetch(a)
    self.assertEqual((set(self.here(a)), json.loads(self.row(a)["metrics"]), self.row(a)["problems"]), ({*OWN, "out.json"}, {"t": 7}, "[]"))

  def test_many_files_in_parts(self):
    """More names than one command may have; nothing is left out."""
    self.study()
    a = self.ran(files={f"t/{'long name ' * 8}{k}": str(k) for k in range(1500)})
    self.study(tail=OUT.format("t/*"))
    self.fetch(a)
    self.assertEqual(sum(k.startswith("t/") for k in self.here(a)), 1500)


class WhenTest(FetchCase):
  """An output copied back only of the points where its condition holds (when): not copied, not missing, not fetched, no
  problem of its value elsewhere; one changed afterwards outdates nothing, and what is here stays."""

  def res(self, aid, nodes):
    """The attempt submitted with so many nodes (its run_env's res)."""
    self.y.x("UPDATE attempts SET run_env=json_set(run_env, '$.res', json_object('nodes', ?)) WHERE id=?", (nodes, aid))

  def ended(self, slug="n=1", k=1, files=None, res=None, **cols):
    """An attempt that ended now, with these files in its directory on the machine: copied back (res: of so many nodes)."""
    d = self.sb.root / "studies" / self.name / "runs" / "local" / slug / str(k)
    for n, text in {**OWN, **(files or {})}.items():
      (d / n).parent.mkdir(parents=True, exist_ok=True)
      (d / n).write_text(text)
    aid = self.att(f"step=a_{slug}", queued=k, dir=str(d), started=NOW - 1000, finished=NOW - 900, copying=NOW, **cols)
    if res is not None:
      self.res(aid, res)
    self.y.copy_attempts("local", [aid])
    return aid

  def when(self, cond, path="out.json", **kw):
    return self.study(tail=OUT.format(path) + f"\nwhen = {json.dumps(cond)}" + VALUE, **kw)

  def test_copied_back_only_where_it_holds(self):
    self.when("n == 2")
    a, b = self.ended("n=1", 1, {"out.json": '{"t": 1}'}), self.ended("n=2", 2, {"out.json": '{"t": 2}'})
    self.assertEqual((set(self.here(a)), set(self.here(b))), (set(OWN), {*OWN, "out.json"}))
    self.assertEqual([(json.loads(self.row(x)["metrics"]), json.loads(self.row(x)["problems"])) for x in (a, b)], [({}, []), ({"t": 2}, [])])
    self.assertEqual([("out.json" in json.loads(self.row(x)["asked"])) for x in (a, b)], [False, True])
    e = self.states()
    self.assertEqual([(e[x]["current"], e[x]["missing"]) for x in (a, b)], [("yes", []), ("yes", [])])
    self.assertEqual(self.fetch(), {"runs": [], "machines": []})
    self.assertEqual([("t" in r["metrics"]) for r in self.y.results_of(self.y.study(self.name), {"use": "current"}, again=True)], [False, True])
    self.assertEqual(json.loads(self.row(a)["problems"]), [])

  def test_changed_afterwards(self):
    self.when("n == 2")
    a = self.ended("n=1", 1, {"out.json": '{"t": 1}'})
    self.when("n == 1")
    e = self.states()[a]
    self.assertEqual((e["current"], e["why"], e["missing"]), ("files missing", [], [{"what": "o", "why": "not asked for then"}]))
    self.fetch(a)
    self.assertEqual((self.here(a)["out.json"], json.loads(self.row(a)["metrics"]), self.states()[a]["current"]), ('{"t": 1}', {"t": 1}, "yes"))
    self.when("n == 2")  # (not expected now: what came stays, not missing)
    self.assertEqual((self.here(a)["out.json"], self.states()[a]["current"], self.states()[a]["missing"]), ('{"t": 1}', "yes", []))
    self.when("n < 2 and nodes > 4")  # (an attempt's nodes: of its job)
    self.assertEqual(self.states()[a]["missing"], [])

  def test_nodes_as_it_was_submitted(self):
    """Its nodes as it was submitted (run_env: res); none known: expected, but never missing; copied back as of them."""
    self.study()
    a, b, c = (self.ran(f"n={n}", k, rep=k) for n, k in ((1, 1), (2, 2), (1, 3)))
    for aid, n in ((a, 2), (b, 1)):
      self.res(aid, n)
    self.when("nodes > 1")
    self.assertEqual([self.why(x) for x in (a, b, c)], [{"o": "not asked for then"}, {}, {}])
    self.assertEqual([self.states()[x]["current"] for x in (a, b, c)], ["files missing", "yes", "yes"])
    d, e = (self.ended(f"n={n}", 3 + n, {"out.json": '{"t": 1}'}, res=n) for n in (1, 2))
    self.assertEqual(["out.json" in self.here(x) for x in (d, e)], [False, True])


class ElsewhereTest(FetchCase):
  """An output written elsewhere, not copied into the attempt's directory then: at its path, if it is the attempt's."""

  def setUp(self):
    self.scratch.mkdir(exist_ok=True)
    (self.sb.home / ".bash_profile").write_text(f"echo hello\nexport SCRATCH={self.scratch}\n")  # (as a login has it)

  def missing(self, path, *ids, **kw):
    self.study(tail=OUT.format(path), **kw)
    self.fetch(*ids)
    return [self.why(i).get("o") for i in ids]

  def test_taken_if_written_while_it_ran(self):
    self.study()
    a, b, c, d = (self.ran(f"n={n}", k, rep=k) for n, k in ((1, 1), (2, 2), (1, 3), (2, 4)))
    self.y.x("UPDATE attempts SET started=?, finished=? WHERE id IN (?, ?)", (NOW - 500, NOW - 400, c, d))
    self.put("o_1.json", '{"t": 1}')
    self.put("o_2.json", at=NOW - 2000)
    older = "not there (the one there is older than this attempt)"
    self.assertEqual(self.missing("$SCRATCH/o_{n}.json", a, b, d), [None, older, older])
    self.assertEqual(self.here(a)["o_1.json"], '{"t": 1}')
    self.assertEqual(self.missing("$SCRATCH/o_{n}.json", c), [older])
    self.put("o_2.json", at=NOW - 100)
    self.assertEqual(self.missing("$SCRATCH/o_{n}.json", b), ["changed after this attempt"])
    self.put("o_2.json", at=NOW - 350)  # (a little after it ended: its own still)
    self.assertEqual(self.missing("$SCRATCH/o_{n}.json", d), [None])

  def test_another_attempts(self):
    """Another attempt that writes there ran then, or began after this one: whose the file is."""
    self.study("repeats = 3")
    a, b = self.ran(), self.ran(k=2, rep=2, began=NOW - 960, ended=NOW - 940)
    self.put("o.json")  # (while both ran)
    why = "may be another attempt's (#{} writes it too, and ran then)"
    self.assertEqual(self.missing("$SCRATCH/o.json", a, b), [why.format(b), why.format(a)])
    c, d = self.ran("n=2", 3, began=NOW - 800, ended=NOW - 790), self.ran("n=2", 4, rep=2, began=NOW - 780, ended=NOW - 770)
    self.put("p_2.json", at=NOW - 769)  # (within 120 s of both: of the later one)
    self.assertEqual(self.missing("$SCRATCH/p_{n}.json", c, d), [why.format(d), None])
    e = self.ran("n=2", 5, rep=3, began=NOW - 600, ended=NOW - 590)
    self.put("q_2_5", at=NOW - 595)
    self.assertEqual(self.missing("$SCRATCH/q_{n}_*", e), [None])

  def test_wildcards_and_directories(self):
    """Each file by itself."""
    self.study()
    a = self.ran()
    for n, at in (("w/1.txt", NOW - 950), ("w/2.txt", NOW - 10), ("w/sub/3.txt", NOW - 950), ("v/4.txt", NOW - 950)):
      self.put(n, at=at)
    self.missing("$SCRATCH/w/*", a)
    self.assertEqual({k for k in self.here(a)} - set(OWN), {"1.txt", "sub/3.txt"})
    self.assertEqual(self.missing("$SCRATCH/v", a), [None])
    self.assertIn("v/4.txt", self.here(a))

  def test_as_its_step_script_has_it(self):
    """A variable its own step script (step.sh) set; one it set in a way not known, or that is not set there: said."""
    self.study()
    a = self.ran()
    (self.local(a) / "step.sh").write_text('#!/bin/bash\nOUT="$SCRATCH/x/1"\nT=$(mktemp -d)\nHERE=res\n')
    self.put("x/1/o.json", "1")
    self.assertEqual(self.missing("$OUT/o.json", a), [None])
    self.assertEqual(self.missing("$T/a.json", a), ["not there (how its job script sets T is not known here)"])
    self.assertEqual(self.missing("$NO_SUCH/b.json", a), ["not there (NO_SUCH is not set there)"])
    self.assertEqual(self.missing("$SCRATCH/c_$SLURM_ARRAY_JOB_ID.json", a), ["not there (SLURM_ARRAY_JOB_ID is not set there)"])
    self.set_job(a, job="77_3")
    self.put("c_77.json")
    self.assertEqual(self.missing("$SCRATCH/c_$SLURM_ARRAY_JOB_ID.json", a), [None])
    (d := self.sb.root / "studies" / self.name / "runs/local/n=1/1/res").mkdir()
    (d / "h.txt").write_text("h")
    os.utime(d / "h.txt", (NOW - 950,) * 2)
    self.assertEqual(self.missing("$HERE/h.txt", a), [None])

  def test_its_directory_first(self):
    """The copy in the attempt's directory, if it has one; its directory gone: still looked for at its path."""
    self.study()
    a, b = self.ran(files={"o_1.json": "copied then"}), self.ran("n=2", 2, dir_gone=1)
    self.put("o_1.json", "there", at=NOW - 10)
    self.put("o_2.json", "there")
    self.assertEqual(self.missing("$SCRATCH/o_{n}.json", a, b), [None, None])
    self.assertEqual((self.here(a)["o_1.json"], self.here(b)["o_2.json"]), ("copied then", "there"))


class LookTest(FetchCase):
  """Fetch's dialog first looks (fetch_missing): what each attempt misses, whether it is there, what it would copy; nothing
  changes by looking, no file, no row."""

  def setUp(self):
    self.scratch.mkdir(exist_ok=True)
    (self.sb.home / ".bash_profile").write_text(f"export SCRATCH={self.scratch}\n")

  def kept(self):
    """All that looking must not change: the rows of attempts, the files here (with their times), Fetch's locks."""
    here = self.sb.root / "studies" / self.name
    return (self.y.q("SELECT * FROM attempts ORDER BY id"), sorted((str(f), f.stat().st_mtime_ns) for f in here.rglob("*") if "/runs/local/" not in str(f) or f.is_file()),
            sorted(str(f) for f in self.y.dir.glob("fetch/*")))

  def look(self, *ids, machine="local"):
    before = self.kept()
    got = self.y.fetch_missing(self.name, machine, ids)
    self.assertEqual(self.kept(), before)
    return got

  def said(self, got):
    return {x["id"]: {e["what"]: (e["state"], e["said"], [f["path"] for f in e["files"]], e["kept"]) for e in x["missing"]} for x in got["runs"]}

  maxDiff = None

  def test_each_said(self):
    """there (its files, size, time), here (another of that name: it stays), not there, its directory gone, another
    attempt's, changed after it; what is in each directory; the files and bytes Fetch would copy."""
    self.study("repeats = 3")
    a = self.ran(files={"out.json": '{"t": 3}', "d/1.txt": "12345", "d/2.txt": "1"})
    (self.local(a) / "d/1.txt").mkdir(parents=True)  # (made here: no file, but in the way)
    b = self.ran("n=2", 2)
    c = self.ran("n=2", 3, rep=2, files={"out.json": "1"}, dir_gone=1)
    e = self.ran(k=4, rep=2, began=NOW - 960, ended=NOW - 940)
    self.put("w_1.json")  # (while a and e ran)
    self.put("w_2.json", at=NOW - 10)  # (after b ran)
    self.study("repeats = 3", tail=OUT.format("out.json") + '\n[[output]]\nname = "d"\npath = "d/*.txt"\n[[output]]\nname = "w"\npath = "$SCRATCH/w_{n}.json"')
    got = self.look(a, b, c, e, 99999)
    another = "may be another attempt's"
    self.assertEqual(self.said(got), {
      a: {"o": ("there", None, ["out.json"], []), "d": ("there", None, ["d/2.txt"], ["d/1.txt"]), "w": (another, f"#{e} writes it too, and ran then", [], [])},
      b: {"o": ("not there", None, [], []), "d": ("not there", None, [], []), "w": ("changed after this attempt", None, [], [])},
      c: {"o": ("directory gone", None, [], []), "d": ("directory gone", None, [], []), "w": ("changed after this attempt", None, [], [])},
      e: {"o": ("not there", None, [], []), "d": ("not there", None, [], []), "w": (another, f"#{a} writes it too, and ran then", [], [])}})
    x = got["runs"][0]
    self.assertEqual((x["id"], x["gone"], got["runs"][2]["gone"], x["missing"][0]["why"]), (a, False, True, "not asked for then"))
    f = x["missing"][0]["files"][0]
    self.assertEqual((f["there"], f["size"], int(f["mtime"])), (f"{self.row(a)['dir']}/out.json", 8, NOW - 900))
    self.assertEqual([(y["path"], y["dir"]) for y in x["list"]], [("d", True), ("d/1.txt", False), ("d/2.txt", False), ("out.json", False), ("stdout", False), ("step.sh", False)])
    self.assertEqual((x["more"], got["runs"][2]["list"]), (False, []))
    self.assertEqual((got["files"], got["bytes"]), (2, 9))
    self.assertEqual([r["id"] for r in got["runs"]], [a, b, c, e])  # (one deleted meanwhile: left out)
    self.fetch(a)
    self.assertEqual(self.why(a), {"w": "may be another attempt's (#{} writes it too, and ran then)".format(e)})  # (Fetch took what was said)

  def test_the_bars_fetch_looks_first(self):
    """Data points' Fetch (points_act, look): the attempts it would fetch of the repeats chosen, each with what it misses;
    nothing fetched, nothing changed."""
    self.study()
    a, b = self.ran(files={"out.json": "1"}), self.ran("n=2", 2)
    self.study(tail=OUT.format("out.json"))
    self.local(b, **{"out.json": "1"})
    before = self.kept()
    got = self.y.points_act(self.name, "fetch", {"slots": [["local%default", "step=a_n=1", 1], ["local%default", "step=a_n=2", 1]]}, look=True)
    self.assertEqual(self.kept(), before)
    self.assertEqual([(r["id"], r["slug"], r["rep"], r["run_dir"], [m["what"] for m in r["missing"]]) for r in got["rows"]],
                     [(a, "step=a_n=1", 1, self.row(a)["dir"], ["o"])])
    self.assertEqual(self.y.points_act(self.name, "fetch", {"attempts": [b]}, look=True)["rows"], [])

  def test_not_asked(self):
    """A machine disconnected, one not known: said at once; an attempt another Fetch is at: not looked at; one missing nothing."""
    self.study()
    a, b, c = self.ran(files={"out.json": "1"}), self.ran(k=2, rep=2, fetching=NOW), self.ran(k=3, rep=3, files={"out.json": "1"})
    self.study(tail=OUT.format("out.json"))
    self.local(c, **{"out.json": "1"})
    m = type(self.y.machine("local"))
    with mock.patch.object(m, "sh", side_effect=AssertionError("asked")):
      self.y.set_setting("disconnected:local", "1")
      self.assertEqual(self.look(a), {"offline": "disconnected: connect it first"})
      self.y.set_setting("disconnected:local", "0")
      self.assertIn("offline", self.look(a, machine="nowhere"))
      got = self.look(b, c)
    self.assertEqual([(x["id"], x["fetching"], [(e["what"], e["state"]) for e in x["missing"]]) for x in got["runs"]], [(b, True, [("o", None)]), (c, False, [])])
    self.assertEqual((got["files"], got["bytes"]), (0, 0))

  def test_a_long_listing(self):
    self.study()
    a = self.ran(files={f"f{k:03}": "" for k in range(230)})
    self.study(tail=OUT.format("out.json"))
    x = self.look(a)["runs"][0]
    self.assertEqual((len(x["list"]), x["more"], x["list"][0]["path"]), (200, True, "f000"))

  def test_slow(self):
    """Looking gives a machine 60 s, not Fetch's 600."""
    self.study()
    a = self.ran(files={"out.json": "1"})
    self.study(tail=OUT.format("out.json"))
    m, sh = type(self.y.machine("local")), type(self.y.machine("local")).sh
    with mock.patch.object(m, "sh", autospec=True, side_effect=lambda *a, **kw: sh(*a, **kw)) as asked:
      self.look(a)
    self.assertEqual(asked.call_args.kwargs["timeout"], 60)


class CliTest(FetchCase):
  def test_study_fetch(self):
    self.study()
    b = self.collect()
    a, c = self.ran(files={"out.json": "1"}, batch=b), self.ran("n=2", 2)
    self.study(tail=OUT.format("out.json"))
    out = self.sb.cli("study", "fetch", self.name, "--batch", b).stdout
    self.assertRegex(out, rf"#{a} .*step=a_n=1  1 copied\n1 of 1 attempt with files missing has them all now")
    r = self.sb.cli("study", "fetch", self.name, "--attempt", c, "--point", "step=a_n=2", "--on", "local", check=False)
    self.assertEqual(r.returncode, 1)
    self.assertRegex(r.stdout, rf"#{c} .*step=a_n=2  1 missing \(o: not there\)\n0 of 1 attempt with")
    self.assertIn("No files missing.", self.sb.cli("study", "fetch", self.name, "--batch", b).stdout)

  def test_look(self):
    """--look: what each attempt misses, whether it is there, what Fetch would copy; nothing copied."""
    self.study()
    a, c = self.ran(files={"out.json": "1"}), self.ran("n=2", 2)
    self.study(tail=OUT.format("out.json"))
    out = self.sb.cli("study", "fetch", self.name, "--look").stdout
    self.assertRegex(out, rf"#{a} .*step=a_n=1\n  o: not asked for then → there: \S+/out.json \(1 B, .*\): copied by Fetch\n#{c} .*step=a_n=2\n  o: not asked for then → not there\n")
    self.assertEqual(self.why(a), {"o": "not asked for then"})


class ReportsTest(FetchCase):
  def test_a_profilers_reports(self):
    """One of the names its versions give them will do; every attempt profiled has them, as it ran: of one not profiled none;
    its machine's profiler ([[machine]]), not the study's (whose reports it need not have)."""
    step = "{launcher} {profile} {prefix}/bin/demo --n {n}\n"
    self.study(tail='[profile]\ntool = "nsys"\nruns = "first"', step=step)
    a, b = self.ran(), self.ran(k=2, rep=2)
    for aid, yes in ((a, True), (b, False)):
      self.y.x("UPDATE attempts SET run_env=json_set(run_env, '$.profiled', json(?)) WHERE id=?", ("true" if yes else "false", aid))
    nsys = {"*.nsys-rep or *.qdrep": "not asked for then"}
    self.assertEqual([self.why(x) for x in (a, b)], [nsys, {}])
    (self.local(a) / "p.1.nsys-rep").write_text("")
    self.assertEqual(self.why(a), {})
    self.study(tail='[profile]\ntool = "nsys"\nruns = "first"\n[[machine]]\nmachines = ["local%default"]\nprofile = {tool = "rocprofv3"}', step=step)
    self.assertEqual([self.why(x) for x in (a, b)], [{"rocprof": "not asked for then"}, {}])
