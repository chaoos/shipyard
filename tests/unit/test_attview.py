"""A data point's tab and an attempt's view (runs/attview.py): its repeats, each with its attempts (the one that counts first,
then the newest), and of an attempt: its Run and job, the step it is, its history, errors, and its files here and on the
machine (browse.py's listing and slices)."""

from pathlib import Path
from unittest import mock

from shipyard.runs.jobsview import job_limit
from tests.unit.test_attcopy import AttemptCase


class AttemptViewTest(AttemptCase):
  def test_a_data_points_repeats_and_their_attempts(self):
    self.run_all(bad=True)
    (self.sb.root / "studies" / self.name / "bad").unlink()
    self.y.rerun(self.name, {"points": ["step=a_n=2"], "states": ["failed", "not run"]})
    d = self.y.point_detail(self.name, "local%default", "step=a_n=2")
    self.assertEqual((d["slug"], d["step"], d["values"]["n"]), ("step=a_n=2", "a", 2))
    first = d["slots"][0]
    self.assertEqual((first["rep"], first["warm"], first["state"]), (1, True, "queued"))
    self.assertEqual([a["state"] for a in first["attempts"]], ["waiting", "failed"])  # (the newest first: none counts)
    old = first["attempts"][1]
    self.assertEqual((old["exit"], old["step"], old["counts"], old["warm"]), ("exit 3", f"sy{old['id']}", False, True))
    self.assertTrue(old["job"])
    self.assertEqual(set(d["collects"]), {a["collect"] for x in d["slots"] for a in x["attempts"]})
    good = self.y.point_detail(self.name, "local%default", "step=a_n=1")
    x = good["slots"][1]
    self.assertEqual((x["state"], x["attempts"][0]["id"], x["attempts"][0]["counts"]), ("collected", x["attempt"], True))
    with self.assertRaises(Exception):
      self.y.point_detail(self.name, "local%default", "nope")

  def test_an_attempts_view_and_its_files(self):
    s = self.run_all(bad=True)
    bad = self.y.q("SELECT id FROM attempts WHERE study=? AND state='failed'", (self.name,))[0]["id"]
    v = self.y.attempt_info(bad)
    self.assertEqual((v["study"], v["slug"], v["state"], v["exit"], v["where"]), (self.name, "step=a_n=2", "failed", "exit 3", "local"))
    self.assertEqual(v["collect"]["id"], v["job"] and self.y.one("SELECT batch FROM jobs WHERE id=?", (v["job"]["id"],))["batch"])
    self.assertIn("local", v["wheres"])
    self.assertEqual(v["errors"]["state"], "failed")
    self.assertIsInstance(v["history"], list)
    ls = self.y.attempt_ls(bad)
    names = [e["name"] for e in ls["entries"]]
    self.assertIn("stdout", names)
    f = self.y.attempt_file(bad, "local", "stdout")
    self.assertEqual(f["path"], "stdout")
    self.assertIn("text", f)
    with self.assertRaises(ValueError):
      self.y.attempt_file(bad, "local", "../x")
    d = self.y.attempt_local(s, self.y.attempt_row(bad))
    (d / "long.log").write_text("".join(f"line {i}\n" for i in range(1, 20001)))  # (a long file: its end, its start, more, around a byte)
    end, start = self.y.attempt_file(bad, "local", "long.log"), self.y.attempt_file(bad, "local", "long.log", start=True)
    self.assertTrue(end["cut"] and start["cut"] and start["start"])
    self.assertTrue(end["text"].endswith("line 20000\n") and start["text"].startswith("line 1\n"))
    self.assertGreater(len(self.y.attempt_file(bad, "local", "long.log", True, 80000)["text"]), 3 * len(start["text"]))
    at = (d / "long.log").read_text().index("line 10000\n")
    around = self.y.attempt_file(bad, "local", "long.log", at=at)
    self.assertEqual(around["text"].split("\n")[around["at_line"] - around["from_line"]], "line 10000")
    self.assertIsNone(self.y.attempt_asks(bad, None))  # (its files here: asked of no machine)
    self.assertEqual(self.y.attempt_asks(bad, "machine"), "local")
    self.assertTrue(self.y.attempt_local(s, self.y.attempt_row(bad)).is_dir())

  def test_a_file_of_shipyard_capture(self):
    """What it put before its lines (marks) and when its seconds began (t0), here and on the machine; not of another file;
    its end begins at a line."""
    s = self.run_all()
    a = self.y.q("SELECT * FROM attempts WHERE study=? AND state='completed'", (self.name,))[0]
    aid, here, there = a["id"], self.y.attempt_local(s, a), self.sb.home / "there it is"
    there.mkdir()
    self.y.x("UPDATE attempts SET dir=?, dir_gone=0 WHERE id=?", (str(there), aid))
    text = "".join(f"{i}.000 out| line {i}\n" for i in range(1, 3001))
    for where, d in (("local", here), ("machine", there)):
      with self.subTest(where):
        (d / "run.out").write_text(text)
        (d / "plain.out").write_text(text)
        (d / "shipyard.capture").write_text("start\t1\t0.003\tb\tt\tperl\trun.out\nend\t1\t9.0\t0\n")
        (d / "shipyard.step").write_text("0 1766000000.250000000 1766000100.5\n")
        read = lambda f="run.out", **kw: self.y.attempt_file(aid, where, f, **kw)
        f = read(start=True)
        self.assertEqual((f["marks"], f["t0"], f["text"][:18], f["size"]), ({"time": True, "stream": True}, 1766000000.25, "1.000 out| line 1\n", len(text)))
        self.assertNotIn("beside", f)
        self.assertRegex(read()["text"], r"^\d{4}\.000 out\| line \d{4}\n")  # (not within one)
        self.assertTrue(read()["text"].endswith("line 3000\n"))
        at = read(at=text.index("1500.000"))
        self.assertEqual((at["text"].split("\n")[at["at_line"] - at["from_line"]], at["t0"]), ("1500.000 out| line 1500", 1766000000.25))
        f = read("plain.out")
        self.assertEqual((f["marks"], f["t0"], f["lost"]), (None, None, False))
        (d / "shipyard.step").unlink()  # (under way: since it was started; else as the attempt has it)
        (d / "shipyard.started").write_text("1766000001.5 nid1\n")
        self.assertEqual(read()["t0"], 1766000001.5)
        (d / "shipyard.started").unlink()
        self.assertEqual(read()["t0"], a["started"])
        (d / "shipyard.capture").write_text("start\t1\t0.003\tb\tt\tnoperl\trun.out\n")  # (its times asked for, no perl there)
        self.assertEqual((read()["marks"], read()["t0"], read()["lost"]), (None, None, True))
        (d / "shipyard.capture").unlink()
        self.assertEqual((read()["marks"], read()["lost"]), (None, False))

  def test_an_attempts_shared_directory(self):
    """Its shared directory ({shared_dir}, when its job used one): browsed on the machine, never where its files are
    shown first."""
    self.run_all()
    aid = self.y.q("SELECT id FROM attempts WHERE study=? AND state='completed'", (self.name,))[0]["id"]
    self.assertNotIn("shared", self.y.attempt_info(aid)["wheres"])  # (none used)
    row = self.y.attempt_row(aid)
    m = self.y.machine(row["target"].split("%")[0])
    sd = Path(self.y.root(m)) / "studies" / self.name / "shared" / "t"  # (where the study's shared directories are)
    (sd / "sub").mkdir(parents=True)
    (sd / "sub" / "ktune_cache.dat").write_text("tuned\n")
    self.y.db.execute("UPDATE attempts SET run_env=json_set(COALESCE(run_env, '{}'), '$.shared_dir', ?) WHERE id=?", (str(sd), aid))
    self.y.db.commit()
    v = self.y.attempt_info(aid)
    self.assertEqual((v["wheres"][-1], v["where"]), ("shared", "local"))
    ls = self.y.attempt_ls(aid, "shared")
    self.assertEqual((ls["root"], [e["name"] for e in ls["entries"]]), (str(sd), ["sub"]))
    self.assertEqual([e["name"] for e in self.y.attempt_ls(aid, "shared", "sub")["entries"]], ["ktune_cache.dat"])
    self.assertEqual(self.y.attempt_file(aid, "shared", "sub/ktune_cache.dat")["text"], "tuned\n")
    self.assertEqual(self.y.attempt_asks(aid, "shared"), "local")  # (on the machine: asked of it)
    with self.assertRaises(ValueError):
      self.y.attempt_ls(aid, "shared", "../..")
    self.assertEqual(ls["shared_del"], {"machine": m.name, "rel": "t"})  # (Delete… of it, or of a directory of it)
    other = self.y.q("SELECT id FROM attempts WHERE study=? AND id<>?", (self.name, aid))[0]["id"]
    self.y.db.execute("UPDATE attempts SET state='running' WHERE id=?", (other,))
    with self.assertRaisesRegex(ValueError, "1 attempt under way"):  # (they may use it)
      self.y.study_shared(self.name, {"machine": m.name, "paths": ["t/sub"]})
    self.y.db.execute("UPDATE attempts SET state='failed' WHERE id=?", (other,))
    left = self.y.study_shared(self.name, {"machine": m.name, "paths": ["t/sub"]})
    self.assertFalse((sd / "sub").exists())
    self.assertEqual([x["path"] for x in left["machines"][0]["dirs"]], ["t"])
    self.assertEqual(self.y.attempt_ls(aid, "shared")["entries"], [])  # (not the listing kept)

  def test_the_commands_of_one_attempt(self):
    self.run_all()
    a = self.y.q("SELECT id FROM attempts WHERE study=? AND slug='step=a_n=1' AND rep=2", (self.name,))[0]["id"]
    self.assertEqual(self.y.points_act(self.name, "dont_count", {"attempts": [a]})["done"], 1)
    self.assertFalse(self.y.attempt_info(a)["counts"])
    self.assertEqual(self.y.points_act(self.name, "dont_count", {"attempts": [a]})["done"], 0)  # (it counts no more)
    self.assertEqual(self.y.points_act(self.name, "fetch", {"attempts": [a]})["done"], 0)  # (nothing missing)
    self.assertEqual(self.y.points_act(self.name, "count", {"attempts": [a]})["done"], 1)
    self.assertTrue(self.y.attempt_info(a)["counts"])


class JobsViewTest(AttemptCase):
  """The tab Jobs (runs/jobsview.py): the study's jobs by Run, the newest first, each with its shape, state and attempts;
  a job's own files on the machine; what is last known of those of a machine not connected."""

  def test_jobs_by_collect_and_their_attempts(self):
    self.run_all(bad=True)
    v = self.y.points_jobs(self.name)
    self.assertEqual(len(v["collects"]), 1)
    c = v["collects"][0]
    self.assertTrue(c["jobs"])
    ids = sorted(a["id"] for j in c["jobs"] for a in j["attempts"])
    self.assertEqual(ids, sorted(r["id"] for r in self.y.q("SELECT id FROM attempts WHERE study=?", (self.name,))))
    j = c["jobs"][0]
    self.assertTrue(j["job"])  # (the scheduler's id)
    self.assertIsInstance(j["shape"], list)
    self.assertEqual(sum(c["states"].values()), len(c["jobs"]))
    self.assertEqual((v["offline"], v["under_way"]), ({}, 0))
    a, b = j["attempts"][0]["id"], next(a["id"] for a in j["attempts"][1:])  # (how long each took; since when one runs)
    self.y.x("UPDATE attempts SET elapsed=41, started=5 WHERE id=?", (a,))
    self.y.x("UPDATE attempts SET state='running', elapsed=NULL, started=7 WHERE id=?", (b,))
    by = {x["id"]: x for c in self.y.points_jobs(self.name)["collects"] for k in c["jobs"] for x in k["attempts"]}
    self.assertEqual([(by[i].get("took"), by[i].get("since")) for i in (a, b)], [(41, None), (None, 7)])
    self.assertEqual({(a["warm"], a["limit"]) for k in c["jobs"] for a in k["attempts"]}, {(True, 300), (False, 300)})  # (its step's: 00:05:00)
    self.y.x("UPDATE attempts SET limit_s=NULL WHERE id=?", (a,))  # (not known, of a run of before; none of its own)
    self.y.x("UPDATE attempts SET limit_s=0 WHERE id=?", (b,))
    by = {x["id"]: x for c in self.y.points_jobs(self.name)["collects"] for k in c["jobs"] for x in k["attempts"]}
    self.assertEqual([by[i].get("limit") for i in (a, b)], [None, 0])
    f = self.y.job_file(j["id"], "job.sh")
    self.assertTrue(f["text"])
    with self.assertRaises(ValueError):
      self.y.job_file(j["id"], "../etc")
    self.assertEqual(self.y.job_asks(j["id"]), "local")

  def test_a_jobs_time_limit(self):
    """Its --time, in seconds; none of a run of before, nor without Slurm (nothing holds it to it)."""
    for given, job, said in (("01:30:00", "9001_2", 5400), ("1-00:00:00", None, 86400), (None, "9001", None), ("01:30:00", "shell4711", None)):
      self.assertEqual(job_limit({"time_limit": given, "job": job}), said, (given, job))

  def test_a_collect_newer_first(self):
    self.run_all(bad=True)
    (self.sb.root / "studies" / self.name / "bad").unlink()
    self.y.rerun(self.name, {"points": ["step=a_n=2"], "states": ["failed", "not run"]})
    v = self.y.points_jobs(self.name)
    self.assertEqual(len(v["collects"]), 2)
    self.assertGreater(v["collects"][0]["id"], v["collects"][1]["id"])
    self.assertTrue(v["under_way"])

  def test_a_machine_not_connected_said_with_since_when(self):
    self.dp()
    self.collect()
    with mock.patch.object(type(self.y), "connections", return_value={"local": {"state": "disconnected", "ok_at": 99.0}}):
      v = self.y.points_jobs(self.name)
    self.assertEqual(v["offline"], {"local": {"state": "disconnected", "since": 99.0}})
