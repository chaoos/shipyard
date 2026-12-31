"""The history of machines, codes and studies (history.py), and the database schema a Yard opens (common.py)."""

import hashlib
import json
import os
import shutil
import sqlite3
import time
import unittest
from unittest import mock

from tests.support import Sandbox

from shipyard import history as H
from shipyard.common import COLUMNS, SCHEMA
from shipyard.hub import Conflict, NotFound

EXTRA = """\
[codes.extra]
path = "{path}"
machines = ["local"]
build_system = "cmake"
"""


def bump(p, step=[0]):
  """p's modification time moved on (a change seen even within the file system's time resolution)."""
  step[0] += 10
  t = time.time() + step[0]
  os.utime(p, (t, t))


def columns(db, table):
  return [r[1] for r in db.execute(f"PRAGMA table_info({table})")]


class PureHelpersTest(unittest.TestCase):
  def test_blob_hash_is_sha1_of_text(self):
    self.assertEqual(H.blob_hash("abc"), hashlib.sha1(b"abc").hexdigest())
    self.assertNotEqual(H.blob_hash("abc"), H.blob_hash("abd"))

  def test_flat_dotted_keys_and_lists_of_tables(self):
    d = {"a": {"b": 1, "c": {"d": "x"}}, "t": [{"k": 1}, {"k": 2, "m": [1, 2]}], "l": [1, 2], "e": {}}
    self.assertEqual(H.flat(d), {"a.b": 1, "a.c.d": "x", "t[0].k": 1, "t[1].k": 2, "t[1].m": [1, 2], "l": [1, 2],
                                 "e": {}})

  def test_value_text(self):
    self.assertEqual(H.value_text("x"), '"x"')
    self.assertEqual(H.value_text(3), "3")
    self.assertEqual(H.value_text("a\nb\nc\n"), "(3 lines)")
    long = H.value_text("y" * 100)
    self.assertEqual(len(long), 38)
    self.assertTrue(long.endswith("…"))

  def test_toml_changes_key_by_key(self):
    a = 'x = 1\ny = "a"\nl = [1, 2]\ngone = true\n[t]\nk = 1\n'
    b = 'x = 2\ny = "a"\nl = [2, 3]\nnew = "n"\n[t]\nk = 1\n'
    # (in b's order, then what only a has; y and t.k unchanged: not listed)
    self.assertEqual(H.toml_changes(a, b, "studies"), ["x: 1 → 2", "l: + 3 − 1", 'new = "n"', "gone removed"])

  def test_toml_changes_list_order_and_unreadable(self):
    self.assertEqual(H.toml_changes("l = [1, 2]", "l = [2, 1]", "studies"), ["l: order"])
    self.assertIsNone(H.toml_changes("x = ", "x = 1", "studies"))

  def test_toml_changes_of_a_machine_ignore_its_table_name(self):
    a = '[machines.old]\nroot = "/a"\n[machines.old.envs.e]\n'
    b = '[machines.new]\nroot = "/b"\n[machines.new.envs.e]\n'
    self.assertEqual(H.toml_changes(a, b, "machines"), ['root: "/a" → "/b"'])

  def test_changes_of_files(self):
    a = {"study.toml": 'x = 1\n', "job.sh": "a\nb\n", "old.txt": "o"}
    b = {"study.toml": 'x = 1\n# a comment\n', "job.sh": "a\nB\nc\n", "new.txt": "n"}
    self.assertEqual(H.changes("studies", a, b),
                     ["only comments or layout", "job.sh: +2 −1 lines", "new.txt added", "old.txt removed"])
    self.assertEqual(H.changes("studies", a, dict(a)), [])  # (nothing changed: nothing listed)

  def test_changes_of_a_rename(self):
    a = {"TOML": '[codes.a]\npath = "/p"\n'}
    b = {"TOML": '[codes.b]\npath = "/p"\n'}
    self.assertEqual(H.changes("codes", a, b, "a → b"), ["renamed a → b"])  # (not "only comments or layout")
    b2 = {"TOML": '[codes.b]\npath = "/q"\n'}
    self.assertEqual(H.changes("codes", a, b2, "a → b"), ["renamed a → b", 'path: "/p" → "/q"'])


class SchemaTest(unittest.TestCase):
  def setUp(self):
    self.sb = Sandbox(study=False)
    self.addCleanup(self.sb.close)
    env = self.sb.patched_env()
    env.__enter__()
    self.addCleanup(env.__exit__, None, None, None)

  def open(self):
    y = self.sb.yard()
    self.addCleanup(y.db.close)
    return y

  def test_fresh_database_has_tables_and_all_columns(self):
    y = self.open()
    tables = {r[0] for r in y.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    self.assertLessEqual({"settings", "builds", "runs", "versions", "blobs", "arrays", "studies", "recipes"}, tables)
    for table, col, _ in COLUMNS:
      self.assertIn(col, columns(y.db, table), f"{table}.{col}")

  def test_old_database_gets_missing_columns_and_keeps_rows(self):
    self.sb.state.mkdir(exist_ok=True)
    db = sqlite3.connect(self.sb.state / "shipyard.sqlite")
    db.executescript(SCHEMA)  # (as before COLUMNS: none of them)
    db.execute("INSERT INTO builds (id, code, machine, variant, state) VALUES (7, 'demo', 'local', 'default', 'done')")
    db.execute("INSERT INTO versions (kind, name, n, at, origin, files) VALUES ('codes', 'demo', 1, 1.0, 'found', '{}')")
    db.commit()
    self.assertNotIn("settings", columns(db, "builds"))
    self.assertNotIn("path", columns(db, "versions"))
    db.close()
    y = self.open()
    for table, col, _ in COLUMNS:
      self.assertIn(col, columns(y.db, table), f"{table}.{col}")
    b = y.one("SELECT * FROM builds WHERE id=7")
    self.assertEqual((b["code"], b["state"]), ("demo", "done"))
    self.assertIsNone(b["settings"])
    v = y.one("SELECT * FROM versions WHERE kind='codes' AND name='demo'")
    self.assertEqual((v["n"], v["origin"]), (1, "found"))
    self.assertIsNone(v["path"])

  def test_old_database_gets_missing_tables(self):
    db = sqlite3.connect(self.sb.state / "shipyard.sqlite")
    db.executescript(SCHEMA)
    db.executescript("DROP TABLE blobs; DROP TABLE versions;")  # (as before the history)
    db.execute("INSERT INTO settings VALUES ('k', 'v')")
    db.commit()
    db.close()
    y = self.open()
    self.assertIn("path", columns(y.db, "versions"))
    self.assertEqual(y.setting("k"), "v")
    self.assertEqual(y.history_record("codes", "x", {"TOML": "a"}, "form", path="/p"), 1)  # (usable at once)

  def test_opening_twice_is_idempotent(self):
    y = self.open()
    y.x("INSERT INTO settings VALUES ('k', 'v')")
    before = {t: columns(y.db, t) for t in ("builds", "runs", "versions")}
    y2 = self.open()
    after = {t: columns(y2.db, t) for t in ("builds", "runs", "versions")}
    self.assertEqual(before, after)
    for t, cols in after.items():
      self.assertEqual(len(cols), len(set(cols)), t)
    self.assertEqual(y2.setting("k"), "v")

  def test_history_init_renames_kept_apart_hash_names(self):
    y = self.open()
    y.x("INSERT INTO versions (kind, name, n, at, origin, as_name, files) VALUES ('studies', 'old#12', 1, 1.0, 'found', 'old', '{}')")
    y.db.close()
    y2 = self.open()
    self.assertEqual([r["name"] for r in y2.q("SELECT name FROM versions WHERE kind='studies'")], ["old~12"])


class HistoryTest(unittest.TestCase):
  """A fresh sandbox (machine local, code demo, study demo) and Yard per test."""

  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)
    env = self.sb.patched_env()
    env.__enter__()
    self.addCleanup(env.__exit__, None, None, None)
    self.y = self.sb.yard()
    self.addCleanup(self.y.db.close)

  def versions(self, kind, name):
    return self.y.q("SELECT * FROM versions WHERE kind=? AND name=? ORDER BY n", (kind, name))

  def origins(self, kind, name):
    return [v["origin"] for v in self.versions(kind, name)]

  def edit(self, rel, old, new):
    """A file of the configuration changed outside shipyard."""
    p = self.sb.cfg_dir / rel
    text = p.read_text()
    self.assertIn(old, text)
    p.write_text(text.replace(old, new))
    bump(p)
    return p

  def create_extra(self, name="extra"):
    return self.y.save_entity("codes", None, raw=EXTRA.format(path=self.sb.code).replace("extra", name), create=True)

  def rename_by_hand(self, old, new):
    """codes/OLD.toml moved to NEW.toml, its key renamed (as shipyard renamed expects it)."""
    p = self.sb.cfg_dir / "codes" / f"{old}.toml"
    text = p.read_text()
    p.unlink()
    bump(self.sb.write(f"codes/{new}.toml", text.replace(f"[codes.{old}]", f"[codes.{new}]")))
    self.y._config = None

  # recording
  def test_first_read_keeps_each_as_found(self):
    self.y.config()
    cfg = self.sb.cfg_dir
    for kind, name, f in (("machines", "local", cfg / "machines/local.toml"), ("codes", "demo", cfg / "codes/demo.toml")):
      v = self.versions(kind, name)
      self.assertEqual(len(v), 1, (kind, name))
      self.assertEqual((v[0]["n"], v[0]["origin"], v[0]["as_name"], v[0]["path"]), (1, "found", name, str(f)))
      self.assertEqual(self.y.history_files(v[0]), {"TOML": f.read_text()})
    self.y.studies()
    v = self.versions("studies", "demo")
    self.assertEqual([x["origin"] for x in v], ["found"])
    self.assertEqual(set(self.y.history_files(v[0])), {"study.toml", "job.sh"})
    self.y._config = None  # (read again, unchanged: no new version)
    self.y.config()
    self.assertEqual(self.origins("codes", "demo"), ["found"])

  def test_change_outside_shipyard_is_kept(self):
    self.y.config()
    self.edit("codes/demo.toml", '"Release"', '"Debug"')
    self.y.config()
    self.assertEqual(self.origins("codes", "demo"), ["found", "outside"])
    h = self.y.history("codes", "demo")
    self.assertEqual(h["versions"][0]["how"], "changed outside shipyard")
    self.assertEqual(h["versions"][0]["changes"], ['build_type: "Release" → "Debug"'])
    self.assertEqual(h["versions"][1]["changes"], [])  # (the first: nothing before it)
    self.assertFalse(h["deleted"])

  def test_machine_changed_outside(self):
    self.y.config()
    self.edit("machines/local.toml", "jobs = 2", "jobs = 3")
    self.y.config()
    self.assertEqual(self.origins("machines", "local"), ["found", "outside"])
    self.assertEqual(self.origins("codes", "demo"), ["found"])  # (its file unchanged: no version)
    self.assertEqual(self.y.history("machines", "local")["versions"][0]["changes"], ["jobs: 2 → 3"])

  def test_another_shipyard_on_the_same_database_adds_nothing(self):
    self.y.config()
    self.edit("codes/demo.toml", '"Release"', '"Debug"')
    self.y.config()
    y2 = self.sb.yard()  # (e.g. the CLI while the server runs: it reads the same files)
    self.addCleanup(y2.db.close)
    y2.config()
    y2.studies()
    self.assertEqual(self.origins("codes", "demo"), ["found", "outside"])
    self.assertEqual(self.origins("machines", "local"), ["found"])

  def test_history_never_stands_in_the_way_of_the_configuration(self):
    with mock.patch.object(self.y, "history_sync", side_effect=RuntimeError("broken")), \
         self.assertLogs("shipyard", "WARNING") as logs:
      cfg = self.y.config()
    self.assertIn("demo", cfg.codes)
    self.assertTrue(any("broken" in line for line in logs.output), logs.output)
    self.assertEqual(self.versions("codes", "demo"), [])

  def test_save_is_one_version_and_not_taken_for_outside(self):
    raw = self.y.history_now("codes", "demo")["TOML"].replace('"Release"', '"Debug"')
    self.y.save_entity("codes", "demo", raw=raw)
    self.assertEqual(self.origins("codes", "demo"), ["found", "TOML"])
    self.y.config()  # (the file it wrote: read again)
    self.assertEqual(self.origins("codes", "demo"), ["found", "TOML"])
    self.y.save_entity("codes", "demo", raw=raw)  # (the same again: no version)
    self.assertEqual(self.origins("codes", "demo"), ["found", "TOML"])
    self.assertEqual(self.y.history_files(self.versions("codes", "demo")[-1]), {"TOML": raw})

  def test_history_hold(self):
    self.assertFalse(self.y.history_held("codes", "demo"))
    with self.y.history_hold("codes", "demo"):
      self.assertTrue(self.y.history_held("codes", "demo"))
      self.assertFalse(self.y.history_held("codes", "other"))
      self.assertFalse(self.y.history_held("machines", "demo"))
    self.assertFalse(self.y.history_held("codes", "demo"))
    with self.assertRaises(RuntimeError), self.y.history_hold("codes", "demo"):
      raise RuntimeError
    self.assertFalse(self.y.history_held("codes", "demo"))

  def test_code_in_a_shared_file_keeps_its_own_table(self):
    self.sb.write("codes/pair.toml", f"""\
      [codes.a]
      path = "{self.sb.code}"
      machines = ["local"]
      build_system = "cmake"
      [codes.b]
      path = "{self.sb.code}"
      machines = ["local"]
      build_system = "make"
      """)
    self.y.config()
    text = self.y.history_files(self.versions("codes", "a")[0])["TOML"]
    self.assertIn("[codes.a]", text)
    self.assertNotIn("codes.b", text)
    self.assertNotIn('"make"', text)
    self.assertEqual(self.versions("codes", "b")[0]["path"], str(self.sb.cfg_dir / "codes/pair.toml"))
    # b changed in that file: a version of b only
    self.edit("codes/pair.toml", 'build_system = "make"', 'build_system = "cmake"')
    self.y.config()
    self.assertEqual(self.origins("codes", "a"), ["found"])
    self.assertEqual(self.origins("codes", "b"), ["found", "outside"])
    self.assertEqual(self.y.history("codes", "b")["versions"][0]["changes"], ['build_system: "make" → "cmake"'])

  def test_record_skips_same_files_and_fills_a_missing_path(self):
    y = self.y
    self.assertEqual(y.history_record("codes", "x", {"TOML": "a"}, "form", path=None), 1)
    y.x("UPDATE versions SET path=NULL WHERE kind='codes' AND name='x'")
    self.assertIsNone(y.history_record("codes", "x", {"TOML": "a"}, "form", path="/p/x.toml"))
    self.assertEqual([(v["n"], v["path"]) for v in self.versions("codes", "x")], [(1, "/p/x.toml")])
    self.assertEqual(y.history_record("codes", "x", {"TOML": "b"}, "form", path="/p/x.toml"), 2)
    self.assertEqual(y.history_record("codes", "x", {}, "deleted"), 3)
    self.assertIsNone(y.history_record("codes", "x", {}, "deleted"))  # (removed once)
    self.assertEqual(self.versions("codes", "x")[-1]["path"], "/p/x.toml")  # (a removal: where it was)
    self.assertEqual(y.history_record("codes", "x", {"TOML": "b"}, "created"), 4)  # (the same files after a removal)

  def test_blobs_kept_once(self):
    y = self.y
    y.history_record("codes", "x", {"TOML": "same text"}, "form", path="/p")
    y.history_record("codes", "y", {"TOML": "same text"}, "form", path="/p")
    self.assertEqual(y.one("SELECT COUNT(*) AS n FROM blobs WHERE text='same text'")["n"], 1)
    h = y.blob_put("same text")
    self.assertEqual(h, H.blob_hash("same text"))
    self.assertEqual(y.blob_get(h), "same text")
    self.assertIsNone(y.blob_get("0" * 40))
    self.assertEqual(y.history_files({"files": None}), {})

  # removed, made again, renamed, restored
  def test_create_and_delete_a_code(self):
    self.create_extra()
    self.assertEqual(self.origins("codes", "extra"), ["created"])
    self.y.delete_entity("codes", "extra")
    v = self.versions("codes", "extra")
    self.assertEqual([x["origin"] for x in v], ["created", "deleted"])
    self.assertEqual(json.loads(v[-1]["files"]), {})
    self.assertEqual(v[-1]["path"], str(self.sb.cfg_dir / "codes/extra.toml"))
    self.assertNotIn("extra", self.y.history_live("codes"))
    self.assertIn("demo", self.y.history_live("codes"))
    d = self.y.history_deleted(("codes",))
    self.assertEqual([(x["kind"], x["key"], x["name"], x["n"]) for x in d], [("codes", "extra", "extra", 2)])
    h = self.y.history("codes", "extra")
    self.assertTrue(h["deleted"])
    self.assertEqual(h["versions"][0]["how"], "deleted")
    self.assertEqual(h["versions"][0]["changes"], [])
    # made again: its history goes on (a fresh start after the removal: no changes listed)
    self.create_extra()
    self.assertEqual(self.origins("codes", "extra"), ["created", "deleted", "created"])
    h = self.y.history("codes", "extra")
    self.assertFalse(h["deleted"])
    self.assertEqual(h["versions"][0]["changes"], [])
    self.assertEqual(self.y.history_deleted(("codes",)), [])

  def test_diff_of_a_removal(self):
    self.create_extra()
    self.y.delete_entity("codes", "extra")
    d = self.y.history_diff("codes", "extra", 2)
    self.assertEqual((d["a"], d["b"]), ("version 1", "version 2"))
    f, = d["files"]
    self.assertEqual((f["name"], f["status"], f["text"]), ("TOML", "removed", EXTRA.format(path=self.sb.code)))
    self.assertTrue(f["diff"] and all(not x.startswith("+") for x in f["diff"]), f["diff"])

  def test_deleted_listed_last_removed_first(self):
    for name in ("one", "two"):
      self.create_extra(name)
    self.y.delete_entity("codes", "one")
    self.y.delete_entity("codes", "two")
    self.assertEqual([x["name"] for x in self.y.history_deleted(("codes",))], ["two", "one"])
    self.assertEqual(self.y.history_deleted(("machines",)), [])

  def test_removed_outside_shipyard(self):
    self.create_extra()
    self.y.config()
    (self.sb.cfg_dir / "codes/extra.toml").unlink()
    bump(self.sb.cfg_dir / "codes/demo.toml")
    self.y.config()
    v = self.versions("codes", "extra")
    self.assertEqual([(x["origin"], x["note"]) for x in v], [("created", None), ("deleted", "outside shipyard")])
    self.y._config = None  # (read again: removed once)
    self.y.config()
    self.assertEqual(len(self.versions("codes", "extra")), 2)
    # made again outside shipyard: found again, the same history
    self.sb.write("codes/extra.toml", EXTRA.format(path=self.sb.code))
    self.y.config()
    v = self.versions("codes", "extra")
    self.assertEqual([(x["n"], x["origin"], x["note"]) for x in v][-1], (3, "found", "again"))

  def test_rename_takes_history_along(self):
    """Renamed by hand, then shipyard renamed (renamed_by_hand): its history goes along."""
    self.create_extra()
    raw = self.y.history_now("codes", "extra")["TOML"]
    self.y.save_entity("codes", "extra", raw=raw.replace('"cmake"', '"make"'))
    self.rename_by_hand("extra", "moved")
    self.y.renamed_by_hand("codes", "extra", "moved")
    self.assertEqual(self.versions("codes", "extra"), [])
    v = self.versions("codes", "moved")
    self.assertEqual([(x["origin"], x["as_name"]) for x in v], [("created", "extra"), ("TOML", "extra"), ("outside", "moved")])
    h = self.y.history("codes", "moved")
    self.assertEqual(h["versions"][0]["changes"][0], "renamed extra → moved")
    self.assertEqual(h["versions"][1]["changes"], ['build_system: "cmake" → "make"'])
    # a version from before the rename restores under the name it has now
    raw1 = self.y.history_restore("codes", "moved", 1)["raw"]
    self.assertIn("[codes.moved]", raw1)
    self.assertNotIn("codes.extra", raw1)
    self.assertIn('"cmake"', raw1)

  def test_rename_onto_a_removed_name_keeps_that_history_apart(self):
    self.create_extra("gone")
    self.y.delete_entity("codes", "gone")
    gone_id = self.versions("codes", "gone")[-1]["id"]
    self.create_extra()
    self.rename_by_hand("extra", "gone")
    self.y.renamed_by_hand("codes", "extra", "gone")
    self.assertEqual([x["as_name"] for x in self.versions("codes", "gone")], ["extra", "gone"])
    key = f"gone~{gone_id}"
    self.assertEqual(self.origins("codes", key), ["created", "deleted"])
    d = self.y.history_deleted(("codes",))
    self.assertEqual([(x["key"], x["name"]) for x in d], [(key, "gone")])
    h = self.y.history("codes", key)
    self.assertTrue(h["deleted"])
    self.assertEqual(h["shown"], "gone")
    self.assertNotIn(key, self.y.history_live("codes"))  # (kept apart: never live)

  def test_restore_of_a_removed_code(self):
    self.create_extra()
    self.y.delete_entity("codes", "extra")
    with self.assertRaises(ValueError):
      self.y.history_restore("codes", "extra", 2)  # (the removal itself)
    raw = self.y.history_restore("codes", "extra", 1)["raw"]
    self.assertEqual(raw, EXTRA.format(path=self.sb.code))
    with self.assertRaises(ValueError):
      self.y.history_check_restore_of("codes", "demo")  # (not removed)
    with self.assertRaises(ValueError):
      self.y.history_check_restore_of("codes", "nothing")
    self.y.save_entity("codes", None, raw=raw.replace("extra", "back"), create=True, restore=1, restore_of="extra")
    self.assertEqual(self.versions("codes", "extra"), [])
    v = self.versions("codes", "back")
    self.assertEqual([(x["origin"], x["as_name"]) for x in v], [("created", "extra"), ("deleted", "extra"), ("restore", "back")])
    self.assertEqual(v[-1]["note"], "restored version 1 of removed code extra")
    self.assertEqual(self.y.history_deleted(("codes",)), [])

  def test_restore_of_a_removed_code_from_the_form_keeps_its_id(self):
    """Its TOML carried into the form (the page), then Add: its own id again, not the next number; taken: the next."""
    self.create_extra()
    self.y.delete_entity("codes", "extra")
    raw = self.y.history_restore("codes", "extra", 1)["raw"]
    form = {**self.y.config_draft("codes", None, raw=raw)["form"], "title": "Extra"}  # (the form asks for one)
    d = self.y.config_draft("codes", None, form=form, restore_of="extra")
    self.assertEqual(d["name"], "extra")
    self.assertIn("[codes.extra]", d["toml"])
    self.assertNotEqual(self.y.config_draft("codes", None, form=form)["name"], "extra")  # (a new one: the next number)
    r = self.y.save_entity("codes", None, form=form, create=True, restore=1, restore_of="extra")
    self.assertEqual(r["name"], "extra")
    self.assertEqual([x["origin"] for x in self.versions("codes", "extra")], ["created", "deleted", "restore"])
    self.y.delete_entity("codes", "extra")
    self.y.save_entity("codes", None, raw=EXTRA.format(path=self.sb.code).replace("[codes.extra]", '[codes.other]\ntitle = "extra"'), create=True)
    self.assertNotEqual(self.y.config_draft("codes", None, form=form, restore_of="extra")["name"], "extra")

  # diffs
  def test_diff_against_prev_number_and_now(self):
    self.y.config()
    raw = self.y.history_now("codes", "demo")["TOML"]
    self.y.save_entity("codes", "demo", raw=raw.replace('"Release"', '"Debug"'))
    d = self.y.history_diff("codes", "demo", 1)
    self.assertEqual((d["a"], d["b"]), ("nothing", "version 1"))
    self.assertEqual([(f["name"], f["status"]) for f in d["files"]], [("TOML", "added")])
    d = self.y.history_diff("codes", "demo", 2)
    self.assertEqual((d["a"], d["b"]), ("version 1", "version 2"))
    f = d["files"][0]
    self.assertEqual(f["status"], "changed")
    self.assertIn('-build_type = "Release"', f["diff"])
    self.assertIn('+build_type = "Debug"', f["diff"])
    self.assertIn('build_type = "Debug"', f["text"])
    d = self.y.history_diff("codes", "demo", 1, "now")
    self.assertEqual((d["a"], d["b"]), ("version 1", "now"))
    self.assertEqual(d["files"][0]["status"], "changed")
    d = self.y.history_diff("codes", "demo", 2, "now")
    self.assertEqual((d["files"][0]["status"], d["files"][0]["diff"]), ("same", []))
    d = self.y.history_diff("codes", "demo", 1, "2")  # (version 1 against version 2)
    self.assertEqual((d["a"], d["b"]), ("version 2", "version 1"))
    self.assertIn('+build_type = "Release"', d["files"][0]["diff"])
    with self.assertRaises(NotFound):
      self.y.history_diff("codes", "demo", 9)

  def test_history_not_found(self):
    with self.assertRaises(NotFound):
      self.y.history("builds", "demo")
    with self.assertRaises(NotFound):
      self.y.history("codes", "nothing")
    with self.assertRaises(NotFound):
      self.y.history_version("codes", "demo", 5)

  # studies
  def test_study_job_script_changed_outside(self):
    self.y.studies()
    job = self.sb.studies / "demo/job.sh"
    job.write_text(job.read_text().replace("--time=00:05:00", "--time=00:10:00"))
    bump(job)
    self.y.studies()
    self.assertEqual(self.origins("studies", "demo"), ["found", "outside"])
    h = self.y.history("studies", "demo")
    self.assertEqual(h["versions"][0]["changes"], ["job.sh: +1 −1 lines"])
    d = self.y.history_diff("studies", "demo", 2)
    self.assertEqual({f["name"]: f["status"] for f in d["files"]}, {"study.toml": "same", "job.sh": "changed"})

  def test_study_toml_saved_and_restored(self):
    self.y.studies()
    f = self.sb.studies / "demo/study.toml"
    old = f.read_text()
    raw = old.replace("n = [1, 2]", "n = [1, 2, 3]")
    self.y.save_study_raw("demo", raw)
    self.assertEqual(self.origins("studies", "demo"), ["found", "TOML"])
    self.assertEqual(self.y.history("studies", "demo")["versions"][0]["changes"], ["axes.n: + 3"])
    r = self.y.history_restore("studies", "demo", 1)  # (its job script as now: its TOML is enough)
    self.assertEqual(r, {"raw": old, "toml_only": True})
    self.y.save_study_raw("demo", r["raw"], restore=1)
    v = self.versions("studies", "demo")
    self.assertEqual([(x["origin"], x["note"]) for x in v][-1], ("restore", "restored version 1"))
    self.assertEqual(f.read_text(), old)

  def test_study_save_with_a_stale_base_is_a_conflict(self):
    """The form's and the TOML's Save with the base the form was loaded with: refused (409, nothing written) once
    study.toml or its job script changed since, unless forced; the base after a save (Post-process, Plot too) in
    the reply, as the form has it then (no 409 after them)."""
    f, job = self.sb.studies / "demo/study.toml", self.sb.studies / "demo/job.sh"
    sf = self.y.study_form("demo")
    self.assertEqual(len(sf["base"]), 16)
    self.assertEqual(next(x for x in self.y.study_list() if x["name"] == "demo")["mtime"], sf["mtime"])  # (the list's: its live reload)
    job.write_text(job.read_text() + "echo more\n")
    bump(job)
    edited = (f.read_text(), job.read_text())
    form = dict(sf["form"], description="mine")
    with self.assertRaises(Conflict) as c:
      self.y.save_study("demo", form, base=sf["base"])
    self.assertIn("study demo changed since you opened it", str(c.exception))
    self.assertEqual(c.exception.extra["current"], edited[0])
    with self.assertRaises(Conflict):
      self.y.save_study_raw("demo", sf["raw"], base=sf["base"])
    self.assertEqual((f.read_text(), job.read_text()), edited)
    now = self.y.study_form("demo")
    self.assertNotEqual(now["base"], sf["base"])
    self.assertGreater(now["mtime"], sf["mtime"])
    r = self.y.save_study("demo", dict(now["form"], description="mine"), base=now["base"])
    self.assertEqual(r["base"], self.y.study_form("demo")["base"])
    r = self.y.save_study_raw("demo", sf["raw"], base=sf["base"], force=True)
    self.assertEqual(f.read_text(), sf["raw"])
    r = self.y.save_post("demo", {"extract": [], "derive": []})
    self.assertEqual(r["base"], self.y.study_form("demo")["base"])
    self.y.save_study("demo", self.y.study_form("demo")["form"], base=r["base"])  # (no 409 after Post-process)

  def test_study_mtime_of_each_file_its_base_is_of(self):
    """The study's time in the list (the page's live reload of its form) moves on with each file its base is of, its
    hooks and files too (the form shows their texts), not only study.toml and the job script."""
    d = self.sb.studies / "demo"
    (d / "h.py").write_text("def check(p):\n  pass\n")
    (d / "in.txt").write_text("a\n")
    (d / "study.toml").write_text((d / "study.toml").read_text().replace(
      'script = "job.sh"', 'script = "job.sh"\nhooks = "h.py"\nfiles = [{name = "in.txt", source = "in.txt"}]'))
    mtime = lambda: next(x for x in self.y.study_list() if x["name"] == "demo")["mtime"]
    sf = self.y.study_form("demo")
    self.assertIsNone(sf["error"])
    self.assertEqual(mtime(), sf["mtime"])
    for rel in ("h.py", "in.txt"):
      with self.subTest(rel=rel):
        was = mtime()
        bump(d / rel)
        self.assertGreater(mtime(), was)
        self.assertGreater(self.y.study_form("demo")["mtime"], was)

  def test_study_restore_with_other_files_gives_the_form(self):
    self.y.studies()
    job = self.sb.studies / "demo/job.sh"
    was = job.read_text()
    job.write_text(was + "echo more\n")
    bump(job)
    self.y.studies()
    r = self.y.history_restore("studies", "demo", 1)
    self.assertFalse(r["toml_only"])
    self.assertFalse(r["deleted"])
    self.assertEqual(r["form"]["name"], "demo")
    self.assertEqual(r["form"]["script"], was)  # (the job script of version 1 in its form)
    self.assertEqual(r["form"]["axes"][0]["name"], "n")

  def test_study_restore_of_a_toml_that_does_not_read(self):
    self.y.studies()
    f = self.sb.studies / "demo/study.toml"
    good = f.read_text()
    f.write_text("name = \n")  # (version 2: only its study.toml, which does not read: its job script differs from now)
    bump(f)
    self.y.studies()
    f.write_text(good)
    bump(f)
    self.y.studies()
    self.assertEqual(self.origins("studies", "demo"), ["found", "outside", "outside"])
    with self.assertRaisesRegex(ValueError, r"^its study\.toml does not read as TOML .*other files are not those of now"):
      self.y.history_restore("studies", "demo", 2)

  def test_study_deleted_and_made_again_starts_its_own_history(self):
    self.y.studies()
    self.y.delete_study("demo")
    v = self.versions("studies", "demo")
    self.assertEqual([x["origin"] for x in v], ["found", "deleted"])
    last_id = v[-1]["id"]
    d = self.y.history_deleted(("studies",))
    self.assertEqual([(x["key"], x["name"]) for x in d], [("demo", "demo")])
    r = self.y.history_restore("studies", "demo", 1)  # (a new study made of it: its id the next one)
    self.assertTrue(r["deleted"])
    self.assertFalse(r["toml_only"])
    self.assertNotIn("name", r["form"])
    self.assertEqual(r["form"]["axes"][0]["values"], "1, 2")
    self.sb.add_study("demo", """\
      name = "demo"
      title = "Again"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"
      [axes]
      n = [4]
      """)
    self.y.studies()
    self.assertEqual(self.origins("studies", "demo"), ["found"])
    key = f"demo~{last_id}"
    self.assertEqual(self.origins("studies", key), ["found", "deleted"])
    h = self.y.history("studies", key)
    self.assertTrue(h["deleted"])
    self.assertEqual(h["shown"], "demo")
    self.assertFalse(self.y.history("studies", "demo")["deleted"])

  def test_what_ran_with_each_version(self):
    """A study's versions each say what ran with it: its batches and runs (by the version's id: a study removed and made
    again under that id counts its own); one without runs says nothing; a machine's has none."""
    self.y.studies()
    v1 = self.versions("studies", "demo")[0]["id"]
    self.y.x("INSERT INTO batches (id, study, kind, created) VALUES (7, 'demo', 'try', 1), (8, 'demo', 'run', 2)")
    for b in (7, 7, 8):
      self.sb.add_run(self.y, "demo", "n=1", settings=v1, batch=b)
    self.sb.add_run(self.y, "demo", "n=2", settings=v1)  # (one of before batches: counted, no batch)
    p = self.sb.studies / "demo" / "job.sh"
    p.write_text(p.read_text() + "# again\n")
    bump(p)
    self.y.studies()
    vs = self.y.history("studies", "demo")["versions"]
    self.assertEqual([(v["n"], v.get("ran")) for v in vs], [(2, None), (1, {"batches": 2, "runs": 4})])
    self.assertEqual(vs[1]["id"], v1)
    self.assertNotIn("ran", self.y.history("machines", "local")["versions"][0])
    self.y.delete_study("demo")
    self.sb.add_study("demo")
    self.y.studies()
    again = self.versions("studies", "demo")[0]["id"]
    self.sb.add_run(self.y, "demo", "n=1", settings=again)
    key = self.y.history_deleted(("studies",))[0]["key"]
    self.assertEqual([v.get("ran") for v in self.y.history("studies", key)["versions"]], [None, None, None])  # (its runs went with it)
    self.assertEqual([v.get("ran") for v in self.y.history("studies", "demo")["versions"]], [{"batches": 0, "runs": 1}])
    j = self.y.x("INSERT INTO jobs (study, target, batch) VALUES ('demo', 'local%default', 9)")[0]
    for rep in (1, 2):  # (attempts: their batch is their job's)
      self.y.x("INSERT INTO attempts (study, target, pkey, slug, rep, state, job, settings) VALUES ('demo', 'local%default', 'n=1', 'n=1', ?, 'completed', ?, ?)",
               (rep, j, again))
    self.assertEqual([v.get("ran") for v in self.y.history("studies", "demo")["versions"]], [{"batches": 1, "runs": 1, "attempts": 2}])
    self.y.x("DELETE FROM runs WHERE study='demo'")
    self.assertEqual([v.get("ran") for v in self.y.history("studies", "demo")["versions"]], [{"batches": 1, "attempts": 2}])

  def test_study_removed_outside_only_when_its_file_is_gone(self):
    self.y.studies()
    self.sb.config.write_text('studies = ["elsewhere/*/study.toml"]\n')  # (no longer in the globs)
    bump(self.sb.config)
    self.assertNotIn("demo", self.y.studies())
    self.assertEqual(self.origins("studies", "demo"), ["found"])
    self.sb.config.write_text('studies = ["studies/*/study.toml"]\n')
    bump(self.sb.config)
    self.assertIn("demo", self.y.studies())
    shutil.rmtree(self.sb.studies / "demo")
    self.assertNotIn("demo", self.y.studies())
    v = self.versions("studies", "demo")
    self.assertEqual([(x["origin"], x["note"]) for x in v], [("found", None), ("deleted", "outside shipyard")])
    d = self.y.history_deleted(("studies",))
    self.assertEqual([x["name"] for x in d], ["demo"])

  def test_deleted_study_lists_its_title(self):
    self.sb.add_study("titled", """\
      name = "titled"
      title = "A title"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"
      [axes]
      n = [1]
      """)
    self.y.studies()
    self.y.delete_study("titled")
    d = {x["name"]: x for x in self.y.history_deleted(("studies",))}
    self.assertEqual(d["titled"]["title"], "A title")

  # what builds and runs were made from
  def test_build_settings_and_refs(self):
    s = json.loads(self.y.build_settings("demo", "local%default", {}))
    code_v, machine_v = self.versions("codes", "demo")[0], self.versions("machines", "local")[0]
    self.assertEqual(s, {"code": code_v["id"], "machine": machine_v["id"], "needs": {}})
    ref = self.y.history_ref(s["code"])
    self.assertEqual(ref, {"kind": "codes", "key": "demo", "shown": "demo", "title": "demo", "n": 1, "now": 1, "deleted": False})
    self.assertIsNone(self.y.history_ref(None))
    self.assertIsNone(self.y.history_ref(999999))
    raw = self.y.history_now("codes", "demo")["TOML"]
    self.y.save_entity("codes", "demo", raw=raw.replace('"Release"', '"Debug"'))
    self.assertEqual(self.y.history_ref(s["code"])["now"], 2)
    s2 = json.loads(self.y.build_settings("demo", "local%default", {}))
    self.assertNotEqual(s2["code"], s["code"])
    self.assertEqual(s2["machine"], s["machine"])
    ids = self.y.history_ids("codes", "demo")
    self.assertEqual(ids, {"ids": {str(s["code"]): 1, str(s2["code"]): 2}, "now": 2})
    view = self.y.build_settings_view({"settings": json.dumps(s2)})
    self.assertEqual([(x["role"], x["key"], x["n"]) for x in view], [("code", "demo", 2), ("machine", "local", 1)])
    self.assertEqual(self.y.build_settings_view({"settings": "not json"}), [])
    self.assertEqual(self.y.history_ids("codes", "nothing"), {"ids": {}, "now": None})

  def test_titles(self):
    """A title change: one version of the form; the history, a build's settings and the removed ones by title."""
    self.y.config()
    form = self.y.config_view()["machines"]["local"]["form"]
    self.y.save_entity("machines", "local", form=dict(form, title="a"))
    s = json.loads(self.y.build_settings("demo", "local%default", {}))
    self.y.save_entity("machines", "local", form=dict(form, title="b"))
    vs = self.y.history("machines", "local")
    self.assertEqual([(v["origin"], v["changes"]) for v in vs["versions"][:2]], [("form", ['title: "a" → "b"']), ("form", ['title = "a"'])])
    self.assertEqual((vs["shown"], vs["title"]), ("local", "b"))
    self.assertEqual({v["as_name"] for v in vs["versions"]}, {"local"})  # (no rename)
    ref = self.y.history_ref(s["machine"])
    self.assertEqual((ref["shown"], ref["title"], ref["now"]), ("local", "a", ref["n"] + 1))  # (as that version had it)
    self.create_extra()
    raw = self.y.history_now("codes", "extra")["TOML"]
    self.y.save_entity("codes", "extra", raw=raw.replace("[codes.extra]\n", '[codes.extra]\ntitle = "Extra code"\n'))
    self.y.delete_entity("codes", "extra")
    d, = self.y.history_deleted(("codes",))
    self.assertEqual((d["name"], d["title"]), ("extra", "Extra code"))
    self.assertEqual(self.y.history("codes", "extra")["title"], "Extra code")

  def test_current_id_of_a_removed_one_is_none(self):
    self.create_extra()
    self.assertIsNotNone(self.y.history_current_id("codes", "extra"))
    self.y.delete_entity("codes", "extra")
    self.assertIsNone(self.y.history_current_id("codes", "extra"))
    v1 = self.versions("codes", "extra")[0]["id"]
    self.assertTrue(self.y.history_ref(v1)["deleted"])


if __name__ == "__main__":
  unittest.main()
