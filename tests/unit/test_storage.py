"""What a study takes on disk (runs/storage.py) with the fake Slurm: here by target as du says it, a file with several links
once, what was made here told from what was copied back; on a machine asked when wanted, kept with when; gone with it."""

import os
import subprocess
from pathlib import Path

from shipyard.runs.storage import STORED
from tests.unit.test_attcopy import AttemptCase

T = "local%default"


def du(d) -> int:
  return int(subprocess.run(["du", "-sk", str(d)], capture_output=True, text=True, check=True).stdout.split()[0])


class StorageTest(AttemptCase):
  def test_here_by_target_what_was_copied_back_and_what_was_made(self):
    s = self.run_all()
    here, mine = self.y.study_storage(self.name)["here"], s.runs_dir / "local@default"
    self.assertEqual(here["targets"], {T: du(mine)})
    self.assertEqual((here["kb"], here["made"], here["made_of"]), (du(s.dir), 0, []))
    self.assertEqual(here["copied"], du(s.runs_dir))
    self.assertIn("results", here["other"])
    a = self.y.q("SELECT * FROM attempts WHERE study=? AND state='completed' ORDER BY id", (self.name,))[0]
    local = self.y.attempt_local(s, a)
    (local / "out.sqlite").write_bytes(os.urandom(200_000))  # (a script's: made of what was copied back)
    (local / "sub").mkdir()
    (local / "sub" / "x.csv").write_bytes(os.urandom(20_000))
    os.link(local / "out.sqlite", s.results_dir / "kept.sqlite")  # (kept whole: the same file)
    now = self.y.study_storage(self.name)["here"]
    self.assertEqual(now["made_of"], [".sqlite", ".csv"])
    self.assertEqual(now["made"], (os.stat(local / "out.sqlite").st_blocks + os.stat(local / "sub" / "x.csv").st_blocks) // 2)
    self.assertEqual((now["targets"][T], now["kb"]), (du(mine), du(s.dir)))
    self.assertEqual(now["other"]["results"], here["other"]["results"])  # (not counted twice)

  def test_a_directory_of_a_target_no_longer_known(self):
    s = self.run_all()
    d = s.runs_dir / "far@gpu" / "p" / "7"
    d.mkdir(parents=True)
    (d / "log").write_bytes(b"x" * 9000)
    here = self.y.study_storage(self.name)["here"]
    self.assertEqual(here["targets"]["far@gpu"], du(s.runs_dir / "far@gpu"))
    self.assertEqual(here["made"], 0)  # (not known what was copied back: not said to be made here)

  def test_on_a_machine_when_asked_and_kept(self):
    s = self.run_all()
    self.assertEqual(self.y.study_storage(self.name)["there"], {"local": None})
    top = Path(self.y.root(self.y.machine("local"))) / "studies" / self.name
    (top / "shared" / "tune").mkdir(parents=True)
    (top / "shared" / "tune" / "cache").write_bytes(b"x" * 50_000)
    e = self.y.storage_there(self.name, "local")
    self.assertEqual(e["targets"], {T: du(next((top / "runs").iterdir()))})
    self.assertEqual(e["other"]["shared"], du(top / "shared"))
    self.assertEqual(e["kb"], du(top))
    self.assertNotIn("runs", e["other"])
    self.assertEqual(self.y.study_storage(self.name)["there"], {"local": e})  # (as last measured)
    with self.assertRaisesRegex(ValueError, "nowhere: not a machine of the study"):
      self.y.storage_there(self.name, "nowhere")
    self.assertGreater(self.y.points_summary(s)["files_at"], 0)
    self.y.delete_study(self.name)
    self.assertIsNone(self.y.setting(STORED + self.name))

  def test_nothing_there_yet(self):
    self.dp()
    self.assertEqual(self.y.study_storage(self.name)["here"]["targets"], {})
    e = self.y.storage_there(self.name, "local")
    self.assertEqual((e["targets"], e["other"], e["kb"]), ({}, {}, 0))
