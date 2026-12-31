"""Copying a study (runs/copying.py): its settings as saved (study.toml, its title changed, comments kept; the files it
names, as bytes) and its pinned commits, nothing else; its history one version, copied from the original's; the id checked
as a new study's; nothing written when the copy does not read."""

import contextlib
import json
import shutil
import unittest
from unittest import mock

from tests.support import Sandbox

from shipyard.hub import NotFound

STUDY = """\
# the comparison
name = "{0}"
title = "Wilson Dirac comparison"  # shown
code = "demo"
targets = ["local%default"]
script = "job.sh"
{1}
[axes]
n = [1, 2]  # two points

[[files]]
name = "in"
source = "input.dat"

[[extract]]
name = "t"
file = "stdout"
regex = "time: ([0-9.]+)"
"""
INPUT = b"in \xc3\xa9\r\nline 2\r\n"  # (as bytes: the carriage returns stay)


class StudyCopyTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    cls.stack = contextlib.ExitStack()
    cls.stack.enter_context(cls.sb.patched_env())
    cls.y = cls.sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.stack.close()
    cls.sb.close()

  def tearDown(self):  # (each test its own studies)
    for d in self.sb.studies.iterdir():
      shutil.rmtree(d)
    for t in ("runs", "batches", "studies", "selections", "version_names", "verifications", "accepted", "versions"):
      self.y.x(f"DELETE FROM {t}")

  def original(self, name="orig", head='commit = "pin"', toml=None):
    d = self.sb.add_study(name, toml or STUDY.format(name, head))
    (d / "input.dat").write_bytes(INPUT)
    return d

  def dirs(self):
    return sorted(p.name for p in self.sb.studies.iterdir())

  def test_settings_only(self):
    """The same study.toml but the title (no name: the directory is the id), comments kept; its files as bytes in the same
    places; nothing of the original's runs, Tries, selections, accepted, version names, verifications."""
    d = self.original()
    self.y.pin_study(self.y.study("orig"))
    rid = self.sb.add_run(self.y, "orig", "n=1")
    self.y.x("INSERT INTO batches (study, kind, created, counts) VALUES ('orig', 'run', 1, 1)")
    self.y.x("INSERT INTO accepted (run, fp_then, fp_now, at) VALUES (?, 'a', 'b', 1)", (rid,))
    self.y.x("INSERT INTO selections (study, name, spec) VALUES ('orig', 'mine', 'latest')")
    self.y.x("INSERT INTO verifications (study, target, unit, fingerprint, ok, at, result) VALUES ('orig', 'local%default', 'u', 'f', 1, 1, '{}')")
    look = self.y.copy_look("orig")
    self.assertEqual((look["title"], look["files"], look["version"], look["location"], look["error"]),
                     ("Wilson Dirac comparison (copy)", ["study.toml", "input.dat", "job.sh"], 1, look["locations"][0]["pattern"], None))
    new = look["locations"][0]["id"]
    r = self.y.copy_study("orig")
    self.assertEqual((r["name"], r["title"], r["notes"]), (new, "Wilson Dirac comparison (copy)", []))
    c = self.sb.studies / new
    want = (d / "study.toml").read_text().replace('name = "orig"\n', "").replace("Wilson Dirac comparison", "Wilson Dirac comparison (copy)")
    self.assertEqual((c / "study.toml").read_text(), want)
    self.assertIn("# the comparison\n", want)
    self.assertEqual(((c / "input.dat").read_bytes(), (c / "job.sh").read_text()), (INPUT, (d / "job.sh").read_text()))
    self.assertEqual(sorted(p.name for p in c.iterdir()), ["input.dat", "job.sh", "study.toml"])
    s = self.y.study(new)
    self.assertEqual((s.name, s.title), (new, "Wilson Dirac comparison (copy)"))
    for t in ("runs", "batches", "selections", "version_names", "verifications"):
      self.assertEqual(self.y.q(f"SELECT * FROM {t} WHERE study=?", (new,)), [], t)
    self.assertEqual(self.y.q("SELECT * FROM accepted JOIN runs ON runs.id=accepted.run WHERE runs.study=?", (new,)), [])
    self.assertEqual(self.y.copy_look("orig")["title"], "Wilson Dirac comparison (copy 2)")
    self.assertEqual(self.dirs(), sorted(["orig", new]))  # (no scratch directory left)

  def test_history_starts_anew(self):
    """One version, origin copied, its note and the original's version it came of; the original's own history untouched."""
    d = self.original()
    self.y.history_sync("studies", "orig")
    (d / "job.sh").write_text((d / "job.sh").read_text() + "echo v2\n")  # (changed by hand: v2 kept first, the copy is of it)
    r = self.y.copy_study("orig", id="7", title="Mine")
    self.assertEqual((r["from"]["n"], r["name"]), (2, "7"))
    h = self.y.history("studies", "7")
    v = h["versions"]
    self.assertEqual([(x["n"], x["origin"], x["how"], x["note"]) for x in v], [(1, "copied", "copied", "copied from orig (v2)")])
    self.assertEqual((v[0]["source"]["key"], v[0]["source"]["n"], h["title"]), ("orig", 2, "Mine"))
    self.assertEqual(v[0]["files"], ["study.toml", "input.dat", "job.sh"])
    self.assertEqual([x["origin"] for x in self.y.history("studies", "orig")["versions"]], ["outside", "found"])
    self.y.studies()  # (read again: the same files, no version "as found")
    self.assertEqual(len(self.y.history("studies", "7")["versions"]), 1)

  def test_pins_copied(self):
    """The original's pins are the copy's; its builds those of the original (none new); a variant the copy adds pinned at
    its first submit, the copied ones kept; the clone moved on: offered, not taken."""
    self.original()
    o = self.y.study("orig")
    self.y.pin_study(o)
    old = {"demo:default": "a" * 40}  # (pinned once, the clone moved on since)
    self.y.x("UPDATE studies SET pins=? WHERE name='orig'", (json.dumps(old),))
    r = self.y.copy_study("orig", id="c")
    self.assertEqual((r["pins"], self.y.pins("c")), (old, old))
    c = self.y.study("c")
    cells = lambda s: sorted((x["code"], x["target"], x["instance"]) for x in self.y.runs_of(s)[0])  # noqa: E731
    self.assertEqual(cells(c), cells(o))
    self.assertEqual(self.y.pin_of(c, "default"), ("a" * 40, True))
    asked = []
    with mock.patch.object(type(self.y), "cell", lambda y, *k, **kw: asked.append(k[:3]) or {"state": "up to date"}), \
         mock.patch.object(type(self.y), "request", lambda y, todo: self.fail(f"built anew: {todo}")):
      self.assertEqual(self.y.build_runs("c")["builds"], [])
    self.assertTrue(asked and all(k[2] == "default" for k in asked), asked)
    self.assertEqual(self.y.pins("c"), old)  # (kept, though the clone is elsewhere)
    pin = self.y.study_plan("c")["pins"]
    self.assertEqual([(x["sha"], x["pinned"], x["now"]) for x in pin.values()], [("a" * 40, True, self.y.snapshot("demo", "default")["sha"])])
    code = self.sb.cfg_dir / "codes" / "demo.toml"
    self.addCleanup(code.write_text, code.read_text())
    code.write_text(code.read_text() + "[codes.demo.variants.dbg]\nbuild_type = \"Debug\"\n")
    (self.sb.studies / "c" / "study.toml").write_text((self.sb.studies / "c" / "study.toml").read_text().replace(
      'commit = "pin"', 'commit = "pin"\nvariant = ["default", "dbg"]'))
    self.y.pin_study(self.y.study("c"))
    head = self.y.snapshot("demo", "dbg")["sha"]
    self.assertEqual(self.y.pins("c"), {**old, "demo:dbg": head})
    self.assertEqual(self.y.pins("orig"), old)

  def test_follow_has_no_pins(self):
    self.original(head='commit = "follow"')
    self.assertEqual((self.y.copy_look("orig")["pins"], self.y.copy_study("orig", id="f")["pins"], self.y.pins("f")), ({}, {}, {}))

  def test_absolute_path_not_copied(self):
    out = self.sb.tmp / "shared-job.sh"
    shutil.copy(self.original() / "job.sh", out)
    (self.sb.studies / "orig" / "study.toml").write_text(STUDY.format("orig", "").replace('"job.sh"', json.dumps(str(out))))
    look = self.y.copy_look("orig")
    self.assertEqual((look["files"], [x["name"] for x in look["absent"]]), (["study.toml", "input.dat"], [str(out)]))
    r = self.y.copy_study("orig", id="a")
    self.assertIn(f"{out}: not copied", r["notes"][0])
    self.assertEqual(self.y.study("a").data["script"], str(out))
    self.assertFalse((self.sb.studies / "a" / "shared-job.sh").exists())

  def test_nothing_written_when_it_does_not_read(self):
    """A file missing, a hook that fails where the copy is: nothing written, no scratch directory left."""
    d = self.original()
    (d / "input.dat").unlink()
    with self.assertRaisesRegex(ValueError, "input.dat: not there"):
      self.y.copy_study("orig", id="m")
    self.assertEqual(self.dirs(), ["orig"])
    (d / "input.dat").write_bytes(INPUT)
    (d / "hooks.py").write_text("import os\nif os.path.basename(os.path.dirname(__file__)) != 'orig':\n  raise RuntimeError('not here')\n")
    (d / "study.toml").write_text(STUDY.format("orig", 'hooks = "hooks.py"'))
    self.y.study("orig")  # (reads where it is)
    with self.assertRaisesRegex(ValueError, "not here"):
      self.y.copy_study("orig", id="m")
    self.assertEqual(self.dirs(), ["orig"])
    self.assertEqual((self.y.q("SELECT * FROM versions WHERE name='m'"), self.y.pins("m")), ([], {}))

  def test_id_checked(self):
    self.original()
    self.sb.add_study("taken")
    (self.sb.studies / "dir").mkdir()
    self.sb.add_run(self.y, "taken", "n=1")
    self.y.x("UPDATE runs SET study='gone' WHERE study='taken'")  # (runs of a study removed by hand)
    for new, why in (("taken", "a study has it"), ("dir", "is there"), ("gone", "runs of a study"), ("../x", "letters"), ("a~b", "letters")):
      with self.subTest(id=new), self.assertRaisesRegex(ValueError, why):
        self.y.copy_study("orig", id=new)
    self.assertEqual(self.dirs(), ["dir", "orig", "taken"])
    with self.assertRaises(NotFound):
      self.y.copy_study("nope")

  def test_removed_study_id(self):
    """A removed study's id may be taken: its history kept apart, the copy's starts anew."""
    self.original()
    self.sb.add_study("old")
    self.y.history_sync("studies", "old")
    self.y.delete_study("old")
    self.y.copy_study("orig", id="old")
    self.assertEqual([x["origin"] for x in self.y.history("studies", "old")["versions"]], ["copied"])
    kept = self.y.history_deleted(("studies",))
    self.assertEqual([(x["name"], x["key"] != "old") for x in kept], [("old", True)])

  def test_title_over_several_lines(self):
    """One whose title cannot be changed in its lines: written anew from its data (said so); a key it has kept."""
    toml = STUDY.format("orig", "").replace('title = "Wilson Dirac comparison"  # shown', 'title = """Wilson\nDirac"""')
    self.original(toml=toml)
    r = self.y.copy_study("orig", id="t", title="  New\n title ")
    self.assertEqual((r["title"], len(r["notes"])), ("New title", 1))
    self.assertIn("written anew", r["notes"][0])
    s = self.y.study("t")
    self.assertEqual((s.title, s.data["files"], s.data["axes"]), ("New title", [{"name": "in", "source": "input.dat"}], {"n": [1, 2]}))

  def test_saved_selection_said(self):
    self.original(toml=STUDY.format("orig", "") + '\n[[plot]]\nname = "time"\nx = "n"\ny = ["time"]\ndata = "mine"\n')
    self.assertEqual(self.y.copy_look("orig")["selections"], [{"name": "mine", "plots": ["time"]}])

  def test_another_location(self):
    """Into another studies glob (by its directory); a location not there refused."""
    self.original()
    other = self.sb.tmp / "more"
    self.sb.config.write_text(f'studies = ["studies/*/study.toml", "{other}/*/def/study.toml"]\n')
    self.addCleanup(self.sb.config.write_text, 'studies = ["studies/*/study.toml"]\n')
    self.addCleanup(shutil.rmtree, other, True)
    with self.assertRaisesRegex(ValueError, "location"):
      self.y.copy_study("orig", location=str(self.sb.tmp / "nowhere"))
    r = self.y.copy_study("orig", location=str(other))
    self.assertEqual(r["path"], str(other / r["name"] / "def" / "study.toml"))
    self.assertEqual(self.y.study(r["name"]).dir, other / r["name"] / "def")  # (name = "ID": its directory is def)
    self.assertTrue((other / r["name"] / "def" / "input.dat").exists())


class StudyCopyRouteTest(unittest.TestCase):
  """GET /api/study/NAME/copy: what would be copied; POST: the copy; an id taken: 400, said."""

  def test_routes(self):
    sb = Sandbox()
    self.addCleanup(sb.close)
    with sb.server():
      look = sb.get("/api/study/demo/copy")
      self.assertEqual((look["title"], look["files"], look["locations"][0]["id"], look["error"]), ("demo (copy)", ["study.toml"], "1", None))  # (converted when it started: its job script no longer named)
      r = sb.post("/api/study/demo/copy", {"title": "Mine", "location": look["location"]})
      self.assertEqual((r["name"], r["title"], r["from"]), ("1", "Mine", {"name": "demo", "title": "demo", "n": 2}))  # (its version 2: the conversion)
      self.assertEqual(sb.post("/api/study/demo/copy", {"id": "1"}, ok=False), (400, {"error": "id 1 is taken: a study has it"}))
      self.assertIn("1", [x["name"] for x in sb.get("/api/studies")["studies"]])


if __name__ == "__main__":
  unittest.main()
