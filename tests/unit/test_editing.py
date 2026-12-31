"""editing.py: saving machines and codes (each into a file of its own, checked as a whole first, a draft of it shown; a new one numbered, its
title checked; renames of variants and environments taking their builds along, and of a machine or code by hand
theirs and its history), deleting them, build types, and the hosts of ~/.ssh/config (a fake one under the sandbox's
HOME); cleanup.py: the clean-up of a machine (orphans, prune, in the background)."""

import contextlib
import gc
import json
import os
import subprocess
import time
import threading
import tomllib
import unittest
import warnings
from pathlib import Path
from unittest import mock

from tests.support import GIT_ENV, Sandbox

from shipyard.buildsys import SCAN_AGE, SCANNED
from shipyard.common import FieldError
from shipyard.editing import ssh_hosts
from shipyard.forms import to_form
from shipyard.hub import Conflict, NotFound
from shipyard.machines import Machine
from shipyard.params import instance_dir

INSTANCE = "default[+0123456789ab]"  # (a study build of variant default)


def enter_sandbox(case, sb):
  """HOME, PATH of the sandbox in this process until the test ends; fails (before anything is written) if HOME
  is not the sandbox's (the Yard makes ~/.ssh, ssh_hosts reads ~/.ssh/config: never the real ones)."""
  stack = contextlib.ExitStack()
  stack.enter_context(sb.patched_env())
  case.addCleanup(stack.close)
  if Path.home().resolve() != sb.home.resolve():
    raise AssertionError(f"HOME is {Path.home()}, not the sandbox's {sb.home}")


class YardCase(unittest.TestCase):
  """A sandbox and a Yard in this process (HOME, PATH of the sandbox) per test."""

  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)
    enter_sandbox(self, self.sb)
    self.prepare(self.sb)
    self.y = self.sb.yard()
    self.addCleanup(self.y.db.close)

  def prepare(self, sb):
    """Before the Yard is made: files of the configuration."""

  def build_row(self, code, machine, variant, state="done", deps=None, age=5.0, **cols):
    now = time.time()
    cols = {"code": code, "machine": machine, "variant": variant, "state": state, "queued": now - age - 5,
            "finished": now - age if state not in ("queued", "running") else None, "deps": json.dumps(deps) if deps else None,
            **cols}
    return self.y.x(f"INSERT INTO builds ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values()))[0]

  def builds(self, **where):
    sql = " AND ".join(f"{k}=?" for k in where) or "1"
    return self.y.q(f"SELECT * FROM builds WHERE {sql} ORDER BY id", list(where.values()))

  def reload(self):
    """The configuration read anew (a file written by the test after the Yard read it: its mtime may not tell)."""
    self.y._config = None

  def toml(self, rel):
    return tomllib.loads((self.sb.cfg_dir / rel).read_text())

  def versions(self, kind, name):
    return self.y.q("SELECT n, origin, note FROM versions WHERE kind=? AND name=? ORDER BY n", (kind, name))


class SaveEntityTest(YardCase):
  def prepare(self, sb):
    # a machine in the main file, among other things (with a comment that must stay)
    sb.write("shipyard.toml", """\
      studies = ["studies/*/study.toml"]
      # a comment of the main file

      [machines.shared]
      root = "/nowhere/shared"
      [machines.shared.envs.a]
      """)

  def test_create_machine_goes_into_a_file_of_its_own(self):
    n = self.y.config_view()["next_id"]["machines"]
    self.assertEqual(n, "1")
    r = self.y.save_entity("machines", None, form={"title": "spare", "root": "/nowhere/spare", "jobs": "4", "envs": {"e1": {"env": ""}}},
                           create=True)
    f = self.sb.cfg_dir / "machines" / f"{n}.toml"
    self.assertEqual((r["id"], r["title"], r["file"]), (n, "spare", str(f)))
    self.assertEqual(self.toml(f"machines/{n}.toml"),
                     {"machines": {n: {"title": "spare", "root": "/nowhere/spare", "jobs": 4, "envs": {"e1": {}}}}})
    cfg = self.y.config()
    self.assertIn(f"{n}%e1", cfg.targets)
    self.assertEqual(cfg.origin[("machines", n)], f)
    self.assertEqual(cfg.find("machines", "spare"), n)
    self.assertEqual([v["origin"] for v in self.versions("machines", n)], ["created"])
    r = self.y.save_entity("machines", None, form={"title": "spare two", "root": "/nowhere/s2"}, create=True)
    self.assertEqual(r["id"], str(int(n) + 1))

  def test_new_ids_skip_what_is_taken(self):
    self.sb.write("machines/3.toml", '[machines.other]\nroot = "/x"\n')  # (a file of that name, holding another)
    self.reload()
    self.y.config()
    self.y.history_record("machines", "4", {}, "deleted")  # (a removed one)
    self.build_row("demo", "5%x", "default")
    self.y.x("INSERT INTO runs (study, target, pkey, rep) VALUES ('s', '6%y', 'k', 1)")
    self.y.set_setting("disconnected:7", "0")
    self.y.save_entity("machines", "local", form={**self.y.config_view()["machines"]["local"]["form"], "title": "8"})
    self.assertEqual(self.y.new_entity_id("machines", self.y.config()), "9")
    # codes: a build's, a listing's, a study's pin
    self.build_row("2", "local%default", "default")
    self.y.x("INSERT INTO listings (code, machine, variant) VALUES ('3', 'local%default', 'default')")
    self.y.x("INSERT INTO studies (name, pins) VALUES ('s', ?)", (json.dumps({"4:default": "abc"}),))
    self.assertEqual(self.y.new_entity_id("codes", self.y.config()), "5")

  def test_create_refuses_bad_titles(self):
    self.y.save_entity("machines", "shared", form={"title": "Shared box", "root": "/nowhere/shared", "envs": {"a": {}}})
    for title, msg in [("shared box", "also the title of machine shared"), ("LOCAL", "is the id of machine local"),
                       ("", "a title: the name shown"), ("a\nb", "one line of text"), ("a\tb", "one line of text")]:
      with self.subTest(title=title), self.assertRaisesRegex(FieldError, msg) as e:
        self.y.save_entity("machines", None, form={"title": title, "root": "/x"}, create=True)
      self.assertEqual((e.exception.path, e.exception.step), (["title"], "machine"))
    self.assertEqual(sorted(p.name for p in (self.sb.cfg_dir / "machines").iterdir()), ["local.toml", "shared.toml"])

  def test_create_refuses_a_file_of_that_name_holding_another_machine(self):
    self.sb.write("machines/new.toml", "[machines.other]\nroot = \"/x\"\n")
    with self.assertRaisesRegex(ValueError, "exists already"):
      self.y.save_entity("machines", None, raw='[machines.new]\nroot = "/y"\n', create=True)
    self.assertIn("machines.other", (self.sb.cfg_dir / "machines" / "new.toml").read_text())

  def test_raw_create_takes_its_own_id(self):
    r = self.y.save_entity("machines", None, raw='[machines.mybox]\nroot = "/y"\n', create=True)
    self.assertEqual((r["id"], r["title"]), ("mybox", "mybox"))
    self.assertTrue((self.sb.cfg_dir / "machines" / "mybox.toml").exists())
    with self.assertRaisesRegex(ValueError, "already"):
      self.y.save_entity("machines", None, raw='[machines.local]\nroot = "/y"\n', create=True)
    self.y.save_entity("machines", "local", form={**self.y.config_view()["machines"]["local"]["form"], "title": "Box"})
    with self.assertRaisesRegex(ValueError, "is the title of machine local"):
      self.y.save_entity("machines", None, raw='[machines.box]\nroot = "/y"\n', create=True)
    for bad in ("a b", "x/y", "a.b"):
      with self.subTest(id=bad), self.assertRaisesRegex(ValueError, "letters, digits"):
        self.y.save_entity("machines", None, raw=f'[machines."{bad}"]\nroot = "/y"\n', create=True)
    self.assertFalse((self.sb.cfg_dir / "machines" / "box.toml").exists())

  def test_id_does_not_change(self):
    self.sb.write("machines/spare.toml", '[machines.spare]\nroot = "/nowhere/spare"\n')
    self.reload()
    files = {p.name: p.read_text() for p in (self.sb.cfg_dir / "machines").iterdir()}
    with self.assertRaisesRegex(FieldError, "does not change") as e:
      self.y.save_entity("machines", "spare", raw='[machines.spare9]\nroot = "/nowhere/spare"\n')
    self.assertEqual(e.exception.path, ["id"])
    self.assertEqual({p.name: p.read_text() for p in (self.sb.cfg_dir / "machines").iterdir()}, files)

  def test_change_moves_it_out_of_the_main_file(self):
    self.y.save_entity("machines", "shared", form={"root": "/nowhere/changed", "envs": {"a": {}}})
    main = self.sb.config.read_text()
    self.assertNotIn("machines.shared", main)
    self.assertIn("# a comment of the main file", main)
    self.assertEqual(tomllib.loads(main), {"studies": ["studies/*/study.toml"]})
    self.assertEqual(self.toml("machines/shared.toml"),
                     {"machines": {"shared": {"root": "/nowhere/changed", "envs": {"a": {}}}}})
    cfg = self.y.config()
    self.assertEqual(cfg.origin[("machines", "shared")], self.sb.cfg_dir / "machines" / "shared.toml")
    self.assertTrue(cfg.alone("machines", "shared"))
    # (its history: as found before the change, then the form's save)
    self.assertEqual([v["origin"] for v in self.versions("machines", "shared")], ["found", "form"])

  def test_change_of_one_alone_in_an_included_file_stays_there(self):
    self.sb.write("shipyard.toml", 'studies = ["studies/*/study.toml"]\ninclude = ["more/*.toml"]\n')
    self.sb.write("more/x.toml", "[machines.x]\nroot = \"/nowhere/x\"\n")
    self.y.save_entity("machines", "x", form={"root": "/nowhere/x2"})
    self.assertEqual(self.toml("more/x.toml"), {"machines": {"x": {"root": "/nowhere/x2"}}})
    self.assertFalse((self.sb.cfg_dir / "machines" / "x.toml").exists())

  def test_form_keeps_what_it_does_not_show(self):
    # (local has run = {scheduler, launch}: a form without the run fields keeps it)
    self.y.save_entity("machines", "local", form={"root": str(self.sb.root), "jobs": "3", "envs": {"default": {}}})
    m = self.toml("machines/local.toml")["machines"]["local"]
    self.assertEqual(m["jobs"], 3)
    self.assertEqual(m["run"], {"scheduler": "slurm", "launch": "srun"})

  def test_form_keeps_flags_and_the_run_of_an_environment(self):
    self.sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{self.sb.root}"
      flags = {{ cxx = ["-O1"] }}
      [machines.local.envs.default]
      run = {{ scheduler = "slurm", launch = "srun" }}
      flags = {{ c = ["-g"] }}
      """)
    self.reload()
    self.y.save_entity("machines", "local", form={"root": str(self.sb.root), "jobs": "2", "envs": {"default": {"env": ""}}})
    m = self.toml("machines/local.toml")["machines"]["local"]
    self.assertEqual(m["jobs"], 2)
    self.assertEqual(m["flags"], {"cxx": ["-O1"]})
    self.assertEqual(m["envs"]["default"]["run"], {"scheduler": "slurm", "launch": "srun"})
    self.assertEqual(m["envs"]["default"]["flags"], {"c": ["-g"]})
    # flags in the form: those win
    self.y.save_entity("machines", "local", form={"root": str(self.sb.root), "flags": "cxx = -O3",
                                                  "envs": {"default": {"env": ""}}})
    self.assertEqual(self.toml("machines/local.toml")["machines"]["local"]["flags"], {"cxx": ["-O3"]})

  def test_raw_toml_keeps_comments_and_must_be_one_entity(self):
    raw = f'# why this root\n[machines.local]\nroot = "{self.sb.root}"  # here\njobs = 1\n[machines.local.envs.default]\n'
    self.y.save_entity("machines", "local", raw=raw)
    text = (self.sb.cfg_dir / "machines" / "local.toml").read_text()
    self.assertIn("# why this root", text)
    self.assertIn("# here", text)
    self.assertEqual([v["origin"] for v in self.versions("machines", "local")], ["found", "TOML"])
    for bad, msg in [("[machines.local\nroot = 1", "TOML"),
                     ('[machines.a]\nroot = "/x"\n[machines.b]\nroot = "/y"\n', "one machine"),
                     ('[codes.local]\npath = "/x"\n', "one machine"),
                     ('studies = []\n[machines.local]\nroot = "/x"\n', "one machine")]:
      with self.subTest(raw=bad), self.assertRaisesRegex(ValueError, msg):
        self.y.save_entity("machines", "local", raw=bad)
    self.assertEqual((self.sb.cfg_dir / "machines" / "local.toml").read_text(), raw)

  def test_save_with_a_note(self):
    """The note given with a save, its first line, with the version it makes (beside shipyard's own); none made: none."""
    raw = (self.sb.cfg_dir / "codes" / "demo.toml").read_text()
    r = self.y.save_entity("codes", "demo", raw=raw + "# 1\n", note="  Kokkos 4.5\nmore of it")
    v = self.versions("codes", "demo")[-1]
    self.assertEqual((r["version"], v["n"], v["note"]), (2, 2, "Kokkos 4.5"))
    self.assertIsNone(self.y.save_entity("codes", "demo", raw=raw + "# 1\n", note="nothing new")["version"])
    self.assertEqual(len(self.versions("codes", "demo")), 2)
    self.y.save_entity("codes", "demo", raw=raw, restore=1, note="x" * 300)
    self.assertEqual(self.versions("codes", "demo")[-1]["note"], "restored version 1; " + "x" * 200)
    for note in (None, "", " \n "):
      raw += "# 2\n"
      self.y.save_entity("codes", "demo", raw=raw, note=note)
      self.assertIsNone(self.versions("codes", "demo")[-1]["note"])

  def test_whole_configuration_checked_before_writing(self):
    before = (self.sb.cfg_dir / "codes" / "demo.toml").read_text()
    bad = f'[codes.demo]\npath = "{self.sb.code}"\nmachines = ["nope"]\nbuild_system = "cmake"\n'
    with self.assertRaisesRegex(ValueError, "nope"):
      self.y.save_entity("codes", "demo", raw=bad)
    self.assertEqual((self.sb.cfg_dir / "codes" / "demo.toml").read_text(), before)
    # a draft: nothing written, the error said
    r = self.y.config_draft("codes", "demo", raw=bad)
    self.assertIn("nope", r["error"])
    self.assertEqual(r["file"], str(self.sb.cfg_dir / "codes" / "demo.toml"))
    self.assertEqual((self.sb.cfg_dir / "codes" / "demo.toml").read_text(), before)

  def test_draft_returns_the_toml_and_where_without_writing(self):
    r = self.y.config_draft("machines", "shared", form={"root": "/nowhere/dry", "envs": {"a": {}}})
    self.assertIsNone(r["error"])
    self.assertEqual(r["file"], str(self.sb.cfg_dir / "machines" / "shared.toml"))
    self.assertEqual(tomllib.loads(r["toml"]), {"machines": {"shared": {"root": "/nowhere/dry", "envs": {"a": {}}}}})
    self.assertFalse((self.sb.cfg_dir / "machines" / "shared.toml").exists())
    self.assertIn("machines.shared", self.sb.config.read_text())
    self.assertEqual([v["origin"] for v in self.versions("machines", "shared")], ["found"])

  def test_unknown_kind_and_missing_entity(self):
    with self.assertRaises(NotFound):
      self.y.save_entity("studies", "demo", form={})
    with self.assertRaises(NotFound) as e:
      self.y.save_entity("machines", "nosuch", form={"root": "/x"})
    self.assertEqual(str(e.exception), "No machine nosuch")  # (the whole message: the page shows it as it is)

  def test_bad_title_is_a_field_error(self):
    """A FieldError: still a ValueError (every except ValueError catches it), with the field's path and step."""
    with self.assertRaises(ValueError) as e:
      self.y.save_entity("codes", None, form={"title": "demo", "path": "/x"}, create=True)
    self.assertIsInstance(e.exception, FieldError)
    self.assertEqual((e.exception.path, e.exception.step), (["title"], "code"))
    self.assertIn("is the id of code demo", str(e.exception))
    with self.assertRaises(FieldError) as e:  # (a machine's: on the step Machine)
      self.y.save_entity("machines", None, form={"title": "local", "root": "/x"}, create=True)
    self.assertEqual((e.exception.path, e.exception.step), (["title"], "machine"))

  def test_bad_value_is_a_field_error(self):
    """A value of the form Save refuses: its field's path and step, in Save's error and in the draft's."""
    form = {**self.y.config_view()["machines"]["local"]["form"], "max_builds": "0"}
    with self.assertRaises(FieldError) as e:
      self.y.save_entity("machines", "local", form=form)
    self.assertEqual((e.exception.path, e.exception.step), (["max_builds"], "builds"))
    r = self.y.config_draft("machines", "local", form=form)
    self.assertEqual([(x["path"], x["step"]) for x in r["errors"]], [(["max_builds"], "builds")])
    self.assertIn("max_builds", r["error"])
    form["envs"] = {**form["envs"], "default": {**form["envs"]["default"], "run_env": "", "run_parallel": "0"}}
    form["max_builds"] = ""
    r = self.y.config_draft("machines", "local", form=form)
    self.assertEqual([(x["path"], x["step"]) for x in r["errors"]], [(["envs", "default", "run_parallel"], "runenvs")])

  def test_needs_by_title_saved_as_id(self):
    """needs typed in the form by a code's title (or its id in other case): saved as its id, in every layer; as TOML not."""
    p = self.sb.set_title("codes", "demo", "Demoapp")
    p.write_text(p.read_text() + "[codes.demo.variants.x]\n")
    self.reload()
    form = {"title": "user", "path": str(self.sb.code), "build": "make", "needs": "Demoapp",
            "on": {"local": {"needs": "DEMO"}}, "variants": {"x": {"needs": "Demoapp:x"}}}
    r = self.y.save_entity("codes", None, form=form, create=True)
    c = self.toml(f"codes/{r['id']}.toml")["codes"][r["id"]]
    self.assertEqual((c["needs"], c["on"]["local"]["needs"], c["variants"]["x"]["needs"]), (["demo"], ["demo"], {"demo": "x"}))
    self.assertEqual(self.y.config().needs(r["id"], "local%default", "x"), {"demo": "x"})
    # a raw TOML is as written: the title is no code (the error says whose title it is)
    with self.assertRaisesRegex(ValueError, 'that is the title of code demo: files name it by its id, "demo"'):
      self.y.save_entity("codes", None, raw=f'[codes.raw]\npath = "{self.sb.code}"\nbuild = "make"\nneeds = ["Demoapp"]\n', create=True)

  def test_dotted_keys_in_a_shared_file_are_refused(self):
    self.sb.write("shipyard.toml", 'studies = ["studies/*/study.toml"]\nmachines.dotted = { root = "/x" }\n')
    self.reload()
    with self.assertRaisesRegex(ValueError, "cannot be taken out"):
      self.y.save_entity("machines", "dotted", form={"root": "/y"})
    self.assertIn("machines.dotted", self.sb.config.read_text())
    self.assertFalse((self.sb.cfg_dir / "machines" / "dotted.toml").exists())


class RenameTest(YardCase):
  def prepare(self, sb):
    sb.write("machines/spare.toml", '[machines.spare]\nroot = "/nowhere/spare"\n[machines.spare.envs.e1]\n')
    sb.write("codes/other.toml", f'[codes.other]\npath = "{sb.code}"\nmachines = ["local"]\nneeds = ["demo"]\nbuild_system = "cmake"\n')

  def test_title_change_is_an_edit(self):
    """A machine's title changed (local is named by demo: no matter): the same file, its builds where they were, one
    version of the form."""
    a = self.build_row("demo", "spare%e1", "default")
    r = self.y.save_entity("machines", "spare", form={"title": "Spare two", "root": "/nowhere/spare", "envs": {"e1": {}}})
    self.assertEqual((r["id"], r["title"], r["moved"]), ("spare", "Spare two", []))
    self.assertEqual(self.toml("machines/spare.toml")["machines"]["spare"]["title"], "Spare two")
    self.assertEqual(sorted(p.name for p in (self.sb.cfg_dir / "machines").iterdir()), ["local.toml", "spare.toml"])
    self.assertEqual([(x["machine"], x["renamed_from"]) for x in self.builds(id=a)], [("spare%e1", None)])
    self.assertEqual([v["origin"] for v in self.versions("machines", "spare")], ["found", "form"])
    self.assertEqual(self.y.history("machines", "spare")["versions"][0]["changes"], ['title = "Spare two"'])
    r = self.y.save_entity("machines", "local", form={**self.y.config_view()["machines"]["local"]["form"], "title": "Box"})
    self.assertEqual(r["title"], "Box")
    self.assertEqual(self.y.config_view()["titles"]["machines"], {"local": "Box", "spare": "Spare two"})

  def test_title_of_another_refused(self):
    for title, msg in [("local", "is the id of machine local"), ("LOCAL", "is the id of machine local")]:
      with self.subTest(title=title), self.assertRaisesRegex(FieldError, msg):
        self.y.save_entity("machines", "spare", form={"title": title, "root": "/x", "envs": {"e1": {}}})
    self.y.save_entity("machines", "local", form={**self.y.config_view()["machines"]["local"]["form"], "title": "Here"})
    with self.assertRaisesRegex(FieldError, "also the title of machine local"):
      self.y.save_entity("machines", "spare", form={"title": "here", "root": "/x", "envs": {"e1": {}}})
    self.assertNotIn("title", self.toml("machines/spare.toml")["machines"]["spare"])
    self.y.save_entity("machines", "spare", form={"title": "spare", "root": "/x", "envs": {"e1": {}}})  # (its own id: fine)

  def test_renamed_by_hand_code(self):
    """codes/other.toml renamed by hand (file and key), then shipyard renamed: its builds and history go along."""
    self.sb.write("codes/other.toml", f'[codes.other]\npath = "{self.sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\n')
    self.reload()
    self.y.config()  # (as found)
    d = self.build_row("other", "local%default", "default")
    a = self.build_row("other", "local%default", "default")
    c = self.build_row("demo", "local%default", "default", deps={"other": d})
    (self.sb.cfg_dir / "codes" / "other.toml").unlink()
    self.sb.write("codes/renamed.toml", f'[codes.renamed]\npath = "{self.sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\n')
    self.reload()
    self.assertEqual(self.y.renamed_by_hand("codes", "other", "renamed"), 2)
    moved = self.builds(code="renamed")
    self.assertEqual([x["id"] for x in moved], [d, a])
    self.assertTrue(all(x["renamed_from"] == "other:default" for x in moved))  # (stale: in the old directories)
    self.assertEqual(json.loads(self.builds(id=c)[0]["deps"]), {"renamed": d})
    vs = self.y.q("SELECT origin, as_name FROM versions WHERE kind='codes' AND name='renamed' ORDER BY n")
    self.assertEqual([(v["origin"], v["as_name"]) for v in vs], [("found", "other"), ("outside", "renamed")])
    self.assertEqual(self.y.history("codes", "renamed")["versions"][0]["changes"][0], "renamed other → renamed")
    self.assertEqual(self.versions("codes", "other"), [])  # (no removal left)
    self.assertEqual(self.y.history_deleted(("codes",)), [])
    # renamed back: no longer stale
    self.y.rename_history("codes", "renamed", "other")
    self.assertTrue(all(x["renamed_from"] is None for x in self.builds(code="other")))

  def test_renamed_outside_hint(self):
    """machines/spare.toml renamed by hand (file and key), its builds still under spare: config_view says so (the
    banner), until shipyard renamed takes them along; not with other settings, nor once dismissed."""
    machine = '[machines.{}]\nroot = "/nowhere/spare"\n[machines.{}.envs.e1]\n'
    self.y.config()  # (as found)
    self.assertEqual(self.y.config_view()["renamed_outside"], [])
    self.build_row("demo", "spare%e1", "default")
    (self.sb.cfg_dir / "machines" / "spare.toml").unlink()
    self.sb.write("machines/spare9.toml", machine.format("spare9", "spare9"))
    self.reload()
    hint = {"kind": "machines", "old": "spare", "new": "spare9", "old_title": "spare", "new_title": "spare9"}
    self.assertEqual(self.y.config_view()["renamed_outside"], [hint])
    self.y.set_setting("renamed_hint:machines:spare", "1")  # (dismissed)
    self.assertEqual(self.y.config_view()["renamed_outside"], [])
    self.y.x("DELETE FROM settings WHERE key='renamed_hint:machines:spare'")
    self.assertEqual(self.y.config_view()["renamed_outside"], [hint])
    self.assertEqual(self.y.renamed_by_hand("machines", "spare", "spare9"), 1)
    self.assertEqual(self.y.config_view()["renamed_outside"], [])
    # with other settings (or no builds left under the old id): not taken for a rename
    self.build_row("other", "local%default", "default")
    (self.sb.cfg_dir / "codes" / "other.toml").unlink()
    self.sb.write("codes/other2.toml", f'[codes.other2]\npath = "{self.sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\n')
    self.reload()
    self.assertEqual(self.y.config_view()["renamed_outside"], [])
    (self.sb.cfg_dir / "codes" / "other2.toml").unlink()
    self.sb.write("codes/other3.toml", f'[codes.other3]\npath = "{self.sb.code}"\nmachines = ["local"]\nneeds = ["demo"]\nbuild_system = "cmake"\n')
    self.reload()
    self.assertEqual([(h["kind"], h["old"], h["new"]) for h in self.y.config_view()["renamed_outside"]], [("codes", "other", "other3")])

  def test_renamed_outside_while_the_configuration_is_read_again(self):
    """A page asking while another thread reads the configuration anew (its changes not in the history yet): it waits
    for them, the banner there (it was not: the page asks once; the CI's test_renamed_by_hand_banner, now and then)."""
    machine = '[machines.{}]\nroot = "/nowhere/spare"\n[machines.{}.envs.e1]\n'
    self.y.config()  # (as found)
    self.build_row("demo", "spare%e1", "default")
    (self.sb.cfg_dir / "machines" / "spare.toml").unlink()
    self.sb.write("machines/spare9.toml", machine.format("spare9", "spare9"))
    self.reload()
    inside, go, real, got = threading.Event(), threading.Event(), type(self.y).history_scan_config, {}

    def slow(y, cfg):  # (the new configuration there, its history not written yet)
      inside.set()
      go.wait(10)
      return real(y, cfg)

    def page():
      with self.y.showing():
        got["view"] = self.y.config_view()
    with mock.patch.object(type(self.y), "history_scan_config", slow):
      reader = threading.Thread(target=self.y.config)
      reader.start()
      self.assertTrue(inside.wait(10))
      asking = threading.Thread(target=page)
      asking.start()
      asking.join(0.5)
      go.set()
      reader.join(10)
      asking.join(10)
    self.assertEqual([(h["old"], h["new"]) for h in got["view"]["renamed_outside"]], [("spare", "spare9")])

  def test_rename_variant_takes_its_study_builds_along(self):
    code = f'[codes.other]\npath = "{self.sb.code}"\nmachines = ["local"]\nneeds = ["demo"]\nbuild_system = "cmake"\n'
    self.sb.write("codes/other.toml", code + "[codes.other.variants.a]\n")
    self.reload()
    v = self.build_row("other", "local%default", "a")
    i = self.build_row("other", "local%default", "a[+0123456789ab]")
    keep = self.build_row("demo", "local%default", "a")  # (another code's variant of that name)
    r = self.y.save_entity("codes", "other", raw=code + "[codes.other.variants.b]\n", renames={"a": "b"})
    self.assertEqual(len(r["moved"]), 1)
    self.assertEqual(self.builds(id=v)[0]["variant"], "b")
    self.assertEqual(self.builds(id=i)[0]["variant"], "b[+0123456789ab]")
    self.assertEqual({self.builds(id=x)[0]["renamed_from"] for x in (v, i)}, {"other:a", "other:a[+0123456789ab]"})
    self.assertEqual(self.builds(id=keep)[0]["variant"], "a")

  def test_rename_environment_moves_the_builds_of_that_target(self):
    self.build_row("demo", "spare%e1", "default")
    x = self.build_row("demo", "spare%e1", "default")
    r = self.y.save_entity("machines", "spare", raw='[machines.spare]\nroot = "/nowhere/spare"\n[machines.spare.envs.e2]\n',
                           renames={"e1": "e2"})
    self.assertEqual(len(r["moved"]), 1)
    self.assertEqual({b["machine"] for b in self.builds(code="demo")}, {"spare%e2"})
    self.assertEqual(self.builds(id=x)[0]["renamed_from"], "demo:default@spare%e1")  # (other directories: stale)

  def test_machine_without_environments_gets_one(self):
    self.sb.write("machines/bare.toml", '[machines.bare]\nroot = "/nowhere/bare"\n')
    self.reload()
    a = self.build_row("demo", "bare", "default")
    r = self.y.save_entity("machines", "bare", raw='[machines.bare]\nroot = "/nowhere/bare"\n[machines.bare.envs.e1]\n',
                           renames={"": "e1"})
    self.assertEqual(len(r["moved"]), 1)
    self.assertEqual(self.builds(id=a)[0]["machine"], "bare%e1")
    self.assertEqual(self.builds(id=a)[0]["renamed_from"], "demo:default@bare")  # (built elsewhere: stale)

  def test_delete_code(self):
    with self.assertRaisesRegex(ValueError, r"codes\.other\.needs"):
      self.y.delete_entity("codes", "demo")
    self.assertTrue((self.sb.cfg_dir / "codes" / "demo.toml").exists())
    r = self.y.delete_entity("codes", "other")
    self.assertEqual(r["file"], str(self.sb.cfg_dir / "codes" / "other.toml"))
    self.assertFalse((self.sb.cfg_dir / "codes" / "other.toml").exists())
    self.assertEqual(set(self.y.config().codes), {"demo"})
    self.assertEqual(self.versions("codes", "other")[-1]["origin"], "deleted")

  def test_rename_machine_into_an_environment(self):
    a = self.build_row("demo", "spare", "default")
    other = self.build_row("demo", "spare%e1", "default")
    self.assertEqual(self.y.rename_history("machines", "spare", "spare%e1"), 1)
    self.assertEqual(self.builds(id=a)[0]["machine"], "spare%e1")
    self.assertEqual(self.builds(id=a)[0]["renamed_from"], "demo:default@spare")
    self.assertIsNone(self.builds(id=other)[0]["renamed_from"])
    # and back: the moved build is where it was built again; the one built in e1 is stale now
    self.y.rename_history("machines", "spare%e1", "spare")
    self.assertEqual({b["machine"] for b in self.builds()}, {"spare"})
    self.assertIsNone(self.builds(id=a)[0]["renamed_from"])
    self.assertEqual(self.builds(id=other)[0]["renamed_from"], "demo:default@spare%e1")


class EnvRenameTest(YardCase):
  """An environment renamed: the codes and studies that name it rewritten in the same write (their comments stay), each
  a version of its own; its runs go along; the draft lists every file and writes nothing."""

  def prepare(self, sb):
    sb.write("codes/oncode.toml", f"""\
      # keeps this
      [codes.oncode]
      path = "{sb.code}"
      machines = ["local"]
      envs = ["default"]  # only this one
      build_system = "cmake"
      [codes.oncode.on."local%default"]  # here
      build_type = "Debug"
      """)

  def local_gnu(self):
    form = to_form("machines", self.y.config().machines["local"])
    form["envs"] = {"gnu": form["envs"]["default"]}
    return form

  def run_row(self, study, target="local%default", state="completed"):
    return self.y.x("INSERT INTO runs (study, target, pkey, rep, slug, state) VALUES (?, ?, 'n=1', 1, 'n=1', ?)",
                    (study, target, state))[0]

  def test_rename_environment_rewrites_codes_and_studies(self):
    demo, study = self.sb.cfg_dir / "codes" / "demo.toml", self.sb.studies / "demo" / "study.toml"
    study.write_text(study.read_text().replace('targets = ["local%default"]', 'targets = ["local%default"]  # where'))
    files = [self.sb.cfg_dir / "codes" / "oncode.toml", study, demo, self.sb.cfg_dir / "machines" / "local.toml"]
    run, again = self.run_row("demo"), self.run_row("demo")
    d = self.sb.studies / "demo" / "runs"
    for r in (run, again):
      (d / "local@default" / "n=1" / str(r)).mkdir(parents=True)
      (d / "local@default" / "n=1" / str(r) / "stdout").write_text(f"ok {r}\n")
    # the draft: every file, with what changes in it; nothing written
    before = [(f.read_text(), f.stat().st_mtime_ns) for f in files]
    r = self.y.config_draft("machines", "local", form=self.local_gnu(), renames={"default": "gnu"})
    self.assertIsNone(r["error"])
    why = {x["file"]: x.get("why") for x in r["files"]}
    self.assertEqual(list(why), [str(f) for f in (files[3], files[0], study)])
    self.assertEqual(why[str(files[0])], "envs, on.local%default → local%gnu")
    self.assertEqual(why[str(study)], "targets")
    self.assertIn('-targets = ["local%default"]  # where', r["files"][2]["diff"])
    self.assertEqual([(f.read_text(), f.stat().st_mtime_ns) for f in files], before)
    self.assertEqual(self.y.q("SELECT target FROM runs WHERE id=?", (run,))[0]["target"], "local%default")
    # saved
    r = self.y.save_entity("machines", "local", form=self.local_gnu(), renames={"default": "gnu"})
    self.assertEqual(r["moved"], ["environment default → gnu: 0 builds, 2 runs"])
    self.assertEqual([a["file"] for a in r["also"]], [str(files[0]), str(study)])
    self.assertEqual(demo.read_text(), before[2][0])  # (machines = ["local"]: the machine itself)
    text = files[0].read_text()
    self.assertEqual(tomllib.loads(text)["codes"]["oncode"]["envs"], ["gnu"])
    self.assertEqual(list(tomllib.loads(text)["codes"]["oncode"]["on"]), ["local%gnu"])
    for line in ("# keeps this", 'envs = ["gnu"]  # only this one', '[codes.oncode.on."local%gnu"]  # here'):
      self.assertIn(line, text)
    self.assertIn('targets = ["local%gnu"]  # where', study.read_text())
    for kind, name in (("codes", "oncode"), ("studies", "demo")):
      self.assertEqual(dict(self.versions(kind, name)[-1]),
                       {"n": 2, "origin": "rename", "note": "environment default of local renamed to gnu"})
    self.assertEqual(self.versions("codes", "demo")[-1]["origin"], "found")
    self.assertEqual(self.y.history("codes", "oncode")["versions"][0]["how"], "rename")
    # its runs: the rows, the directories copied back
    self.assertEqual([x["target"] for x in self.y.q("SELECT target FROM runs WHERE id IN (?, ?)", (run, again))], ["local%gnu"] * 2)
    for r in (run, again):
      self.assertEqual((d / "local@gnu" / "n=1" / str(r) / "stdout").read_text(), f"ok {r}\n")
    self.assertFalse((d / "local@default").exists())
    self.assertEqual(self.y.study("demo").target_list, ["local%gnu"])
    self.assertEqual(self.y.config_view()["machines"]["local"]["env_named"],
                     {"gnu": {"codes": ["oncode"], "studies": [{"id": "demo", "title": "demo"}]}})

  def test_rename_environment_rewrites_codes(self):
    """spare's e1 → e2: a code with on."spare%e1" and envs = ["e1"] (inline: written anew, without its comments); it has
    no build command, so its build there fails to resolve, before as after: not refused."""
    self.sb.write("machines/spare.toml", '[machines.spare]\nroot = "/nowhere/spare"\n[machines.spare.envs.e1]\n')
    self.sb.write("codes/q.toml", f'# gone\n[codes.q]\npath = "{self.sb.code}"\nenvs = ["e1"]\n'
                  'on = { "spare%e1" = { build_type = "Debug" } }\n')
    self.reload()
    r = self.y.save_entity("machines", "spare", raw='[machines.spare]\nroot = "/nowhere/spare"\n[machines.spare.envs.e2]\n',
                           renames={"e1": "e2"})
    self.assertEqual(r["also"], [{"file": str(self.sb.cfg_dir / "codes" / "q.toml"), "kind": "codes", "name": "q", "title": "q",
                                  "why": "envs, on.spare%e1 → spare%e2 (without its comments)"}])
    q = self.toml("codes/q.toml")["codes"]["q"]
    self.assertEqual((q["envs"], q["on"]), (["e2"], {"spare%e2": {"build_type": "Debug"}}))

  def test_rename_refused_when_a_shared_file_cannot_be_rewritten(self):
    """A code in shipyard.toml beside another, with an inline on table: refused, naming it; nothing written."""
    self.sb.write("shipyard.toml", f"""\
      studies = ["studies/*/study.toml"]
      [codes.a]
      path = "{self.sb.code}"
      on = {{ "local%default" = {{ build_type = "Debug" }} }}
      [codes.b]
      path = "{self.sb.code}"
      """)
    self.reload()
    files = sorted(self.sb.cfg_dir.rglob("*.toml"))
    before = [f.read_text() for f in files]
    with self.assertRaisesRegex(ValueError, r"codes\.a \(.*shipyard\.toml, with others\): its references to local%default"):
      self.y.save_entity("machines", "local", form=self.local_gnu(), renames={"default": "gnu"})
    self.assertEqual([f.read_text() for f in files], before)
    r = self.y.config_draft("machines", "local", form=self.local_gnu(), renames={"default": "gnu"})
    self.assertIn("codes.a", r["error"])

  def test_rename_refused_while_under_way(self):
    for state in ("running", "pending", "queued"):
      with self.subTest(state=state):
        if state == "running":
          x = self.build_row("demo", "local%default", "default", state="running")
        elif state == "pending":
          self.y.x("DELETE FROM builds WHERE id=?", (x,))
          r = self.run_row("demo", state="pending")
        else:
          self.y.x("DELETE FROM runs WHERE id=?", (r,))
          self.y.x("INSERT INTO attempts (study, target, pkey, slug, rep, state) VALUES ('demo', 'local%default', 'n=1', 'n=1', 1, 'queued')")
        what = {"running": "builds", "pending": "runs", "queued": "attempts"}[state]
        with self.assertRaisesRegex(ValueError, f"environment default of local: 1 {what} under way"):
          self.y.save_entity("machines", "local", form=self.local_gnu(), renames={"default": "gnu"})
        self.assertEqual(list(self.y.config().machines["local"]["envs"]), ["default"])

  def test_the_new_target_has_runs_of_the_point(self):
    """They go along all the same, into the directories the new target has; files still to move: to the new one's."""
    a, b = self.run_row("demo"), self.run_row("demo", "local%gnu")
    d = self.sb.studies / "demo" / "runs"
    for t, r in (("local@default", a), ("local@gnu", b)):
      (d / t / "n=1" / str(r)).mkdir(parents=True)
      (d / t / "n=1" / str(r) / "stdout").write_text(f"{r}\n")
    self.y.x("INSERT INTO moves (run, old_run, old_study, old_rep, src, dest, done) VALUES (?, ?, 'demo', 1, 'x', ?, 0)", (a, a, f"runs/local@default/n=1/{a}"))
    runs = {}
    self.y.rename_machine("local%default", "local%gnu", runs)
    self.assertEqual(runs, {"moved": 1, "attempts": 0})
    self.assertEqual([x["target"] for x in self.y.q("SELECT target FROM runs WHERE id IN (?, ?)", (a, b))], ["local%gnu"] * 2)
    self.assertEqual([(d / "local@gnu" / "n=1" / str(r) / "stdout").read_text() for r in (a, b)], [f"{a}\n", f"{b}\n"])
    self.assertFalse((d / "local@default").exists())
    self.assertEqual(self.y.q("SELECT dest FROM moves WHERE run=?", (a,))[0]["dest"], f"runs/local@gnu/n=1/{a}")


  def test_attempts_go_along(self):
    """Attempts and their jobs: the rows, the directories copied back (an attempt's own; a converted one's, which its local
    names: after it)."""
    j = self.y.x("INSERT INTO jobs (study, target, kind, state) VALUES ('demo', 'local%default', 'repeat', 'completed')")[0]
    add = lambda slug, local=None: self.y.x(  # noqa: E731
      "INSERT INTO attempts (study, target, pkey, slug, rep, state, job, local) VALUES ('demo', 'local%default', ?, ?, 1, 'completed', ?, ?)",
      (slug, slug, j, local))[0]
    own, conv = add("step=a_n=1"), add("step=a_n=2", "runs/local@default/n=2/77/a")
    d = self.sb.studies / "demo" / "runs"
    for p in (d / "local@default" / "step=a_n=1" / str(own), d / "local@default" / "n=2" / "77" / "a"):
      p.mkdir(parents=True)
      (p / "stdout").write_text("ok\n")
    r = self.y.save_entity("machines", "local", form=self.local_gnu(), renames={"default": "gnu"})
    self.assertEqual(r["moved"], ["environment default → gnu: 0 builds, 0 runs, 2 attempts"])
    self.assertEqual({x["target"] for x in self.y.q("SELECT target FROM attempts UNION ALL SELECT target FROM jobs")}, {"local%gnu"})
    self.assertEqual((d / "local@gnu" / "step=a_n=1" / str(own) / "stdout").read_text(), "ok\n")
    self.assertEqual(self.y.one("SELECT local FROM attempts WHERE id=?", (conv,))["local"], "runs/local@gnu/n=2/77/a")
    s = self.y.study("demo")
    self.assertEqual((self.y.attempt_local(s, self.y.one("SELECT * FROM attempts WHERE id=?", (conv,))) / "stdout").read_text(), "ok\n")
    self.assertFalse((d / "local@default").exists())


class ConfigDraftTest(YardCase):
  """config_draft: the Summary's reply (each build with the draft and as saved, the stale ones, every file's diff, the
  form of a TOML, the base); it never raises for a problem of the draft, and renders the saved configuration once."""

  def prepare(self, sb):
    sb.write("machines/local.toml", f"""\
      [machines.local]
      root = "{sb.root}"
      jobs = 2
      run = {{ scheduler = "slurm", launch = "srun" }}
      [machines.local.envs.default]
      [machines.local.envs.gnu]
      """)

  def demo(self, **changes):
    return to_form("codes", {**self.y.config().codes["demo"], **changes})

  def target(self, r, machine, variant="default", code="demo"):
    return next(t for t in r["targets"] if (t["code"], t["machine"], t["variant"]) == (code, machine, variant))

  def test_a_variant_that_does_not_render_is_named(self):
    r = self.y.config_draft("codes", "demo", form=self.demo(variants={"mine": {"cmake": {"preset": "nosuch"}}}))
    self.assertEqual(r["errors"], [])
    bad = self.target(r, "local%default", "mine")
    self.assertIn("nosuch", bad["error"])
    self.assertEqual((bad["was"], bad["new"]), (None, True))
    self.assertIn("nosuch", r["error"])
    ok = self.target(r, "local%gnu")
    self.assertEqual((ok["error"], ok["was"], ok["new"], ok["stale"]), (None, None, False, False))
    self.assertEqual(len(r["targets"]), 4)  # (its builds: 2 variants on 2 targets)

  def test_another_build_that_fails_anew_is_named(self):
    self.sb.write("codes/user.toml", '[codes.user]\npath = "/nowhere/user"\nmachines = ["local"]\nbuild = "make"\nneeds = ["demo"]\n')
    self.sb.write("codes/other.toml", '[codes.other]\npath = "/nowhere/other"\nmachines = ["local"]\n')  # (no build command)
    self.reload()
    self.assertIn(("other", "local%default", "default"), self.y.render_errors(self.y.config()))
    r = self.y.config_draft("codes", "demo", form=self.demo(needs=["user"]))
    t = self.target(r, "local%default", code="user")
    self.assertIn("circular needs", t["error"])
    self.assertEqual((t["was"], t["new"]), (None, False))
    self.assertEqual(r["error"], self.target(r, "local%default")["error"] + " (and 3 more)")
    self.assertNotIn("other", {t["code"] for t in r["targets"]})  # (it fails as it did)

  def test_unchanged_form_changes_nothing(self):
    self.y.save_entity("codes", "demo", form=self.demo())  # (its file in the form's layout)
    v = self.y.config_view()["codes"]["demo"]
    r = self.y.config_draft("codes", "demo", form=v["form"], base=v["base"])
    self.assertEqual((r["changed"], r["error"], r["stale"], r["dropped"]), (False, None, [], []))
    self.assertEqual(r["files"], [{"file": str(self.sb.cfg_dir / "codes" / "demo.toml"), "action": "write", "diff": [], "same": True}])
    self.assertEqual((r["base"], r["stale_base"]), (v["base"], False))
    self.assertEqual(r["name"], "demo")

  def test_a_configure_flag_makes_the_built_ones_stale(self):
    self.build_row("demo", "local%gnu", "default")
    r = self.y.config_draft("codes", "demo", form=self.demo(cmake={"options": {"FAST": "ON"}}))
    self.assertEqual(r["stale"], [{"code": "demo", "machine": "local%gnu", "variant": "default"}])  # (not local%default: never built)
    self.assertEqual((self.target(r, "local%gnu")["stale"], self.target(r, "local%default")["stale"]), (True, False))
    self.assertEqual((self.target(r, "local%gnu")["changes"], self.target(r, "local%default")["changes"]), (True, True))
    self.assertFalse(self.y.config_draft("codes", "demo", form=self.demo())["targets"][0]["changes"])
    self.assertTrue(r["changed"])
    f = r["files"][0]
    self.assertEqual((f["action"], f["same"]), ("write", False))
    self.assertEqual([x for x in f["diff"] if x.startswith("+cmake")], ['+cmake = { options = { FAST = "ON" } }'])
    self.assertEqual(f["diff"][0][:3], "@@ ")  # (the lines from the first hunk on: as history_diff's)

  def test_a_machine_as_it_is_is_the_same(self):
    """A machine's form as it is: its file the same (its layout aside); with another description: not, and the line
    in its diff."""
    form = to_form("machines", self.y.config().machines["local"])
    own = self.y.config_draft("machines", "local", form=form)["files"][0]
    self.assertEqual((own["file"], own["same"]), (str(self.sb.cfg_dir / "machines" / "local.toml"), True))
    own = self.y.config_draft("machines", "local", form=dict(form, description="Z"))["files"][0]
    self.assertFalse(own["same"])
    self.assertIn('+description = "Z"', own["diff"])

  def test_bad_toml_is_said_not_raised(self):
    r = self.y.config_draft("codes", "demo", raw="[codes.demo")
    self.assertTrue(r["errors"][0]["msg"].startswith("TOML:"), r["errors"])
    self.assertEqual((r["toml"], r["error"], r["files"]), (None, r["errors"][0]["msg"], []))
    r = self.y.config_draft("codes", "demo", raw=f'[codes.demo2]\npath = "{self.sb.code}"\n')
    self.assertEqual(r["errors"][0]["path"], ["id"])
    with self.assertRaises(NotFound):
      self.y.config_draft("codes", "nosuch", form={})
    with self.assertRaises(NotFound):
      self.y.config_draft("studies", "demo", form={})

  def test_a_new_one_is_created_under_the_next_id(self):
    n = self.y.config_view()["next_id"]["codes"]
    r = self.y.config_draft("codes", None, form={"title": "Fresh", "path": str(self.sb.code), "build_system": "cmake"})
    f = self.sb.cfg_dir / "codes" / f"{n}.toml"
    self.assertEqual((r["name"], r["id"], r["file"], r["base"]), (n, n, str(f), None))
    self.assertEqual([(x["file"], x["action"], x["same"]) for x in r["files"]], [(str(f), "create", False)])
    self.assertEqual({t["new"] for t in r["targets"]}, {True})
    self.assertEqual({(t["code"], t["machine"]) for t in r["targets"]}, {(n, "local%default"), (n, "local%gnu")})
    self.assertFalse(f.exists())

  def test_a_path_that_is_no_clone_is_a_warning(self):
    """A new code whose path is not there: a warning (not refused: the clone may come later); a clone's: none."""
    r = self.y.config_draft("codes", None, form={"title": "Far", "path": "/nonexistent/x", "build_system": "cmake"})
    self.assertIsNone(r["error"])
    self.assertEqual(r["warnings"], ["path: /nonexistent/x is not a directory here"])
    self.assertEqual(self.y.config_draft("codes", "demo", form=self.demo())["warnings"], [])
    plain = self.sb.tmp / "plain"
    plain.mkdir()
    r = self.y.config_draft("codes", "demo", form=self.demo(path=str(plain)))
    self.assertEqual(r["warnings"], [f"path: {plain} is not a git clone (no .git)"])

  def test_project_names_of_a_path(self):
    """What the form offers for a code not saved yet: of the clone at the path typed."""
    pc = self.sb.tmp / "pc"
    pc.mkdir()
    (pc / "CMakeLists.txt").write_text('project(pc)\noption(PC_FAST "fast" OFF)\n')
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "pc"]):
      subprocess.run(["git", "-C", str(pc), *args], check=True, capture_output=True, env={**os.environ, **GIT_ENV})
    r = self.y.project_names(path=str(pc), system="cmake")
    self.assertEqual((r["system"], r["found"]), ("cmake", True))
    self.assertIn("PC_FAST", [o["name"] for o in r["maps"]["options"]])
    self.assertEqual(self.y.project_names("nosuch", "cmake", str(pc))["maps"]["options"][0]["name"], "PC_FAST")  # (not saved: its path's)

  def test_raw_gives_its_form(self):
    raw = f'[codes.demo]\npath = "{self.sb.code}"  # the clone\nmachines = ["local"]\nbuild = "make"\n'
    r = self.y.config_draft("codes", "demo", raw=raw)
    self.assertEqual(r["form"], to_form("codes", tomllib.loads(raw)["codes"]["demo"]))
    self.assertEqual(r["toml"], raw)
    self.assertNotIn("form", self.y.config_draft("codes", "demo", form=self.demo()))

  def test_moving_out_of_a_shared_file_lists_both(self):
    self.sb.write("shipyard.toml", 'studies = ["studies/*/study.toml"]\n\n[machines.shared]\nroot = "/nowhere/shared"\n')
    self.reload()
    r = self.y.config_draft("machines", "shared", form={"root": "/nowhere/shared"})
    own, main = r["files"]
    self.assertEqual((own["file"], own["action"], own["same"]), (str(self.sb.cfg_dir / "machines" / "shared.toml"), "create", True))
    self.assertEqual((main["file"], main["action"]), (str(self.sb.config), "write"))
    self.assertIn("-[machines.shared]", main["diff"])
    self.assertTrue(r["changed"])

  def test_renamed_environment_is_the_same_build(self):
    self.build_row("demo", "local%gnu", "default")
    form = to_form("machines", self.y.config().machines["local"])
    form["envs"] = {"default": form["envs"]["default"], "gcc": form["envs"]["gnu"]}
    r = self.y.config_draft("machines", "local", form=form, renames={"gnu": "gcc"})
    t = self.target(r, "local%gcc")
    self.assertEqual((t["new"], t["stale"]), (False, True))  # (its builds go along, built in other directories)
    self.assertIn({"code": "demo", "machine": "local%gcc", "variant": "default"}, r["stale"])
    self.assertEqual(r["dropped"], [])
    r = self.y.config_draft("machines", "local", form=form)  # (not renamed: gnu's builds no longer built, gcc's new)
    self.assertEqual(r["dropped"], [{"code": "demo", "machine": "local%gnu", "variant": "default"}])
    self.assertTrue(self.target(r, "local%gcc")["new"])

  def test_base_tells_a_stale_page(self):
    v = self.y.config_view()["machines"]["local"]
    self.assertEqual(len(v["base"]), 16)
    p = self.sb.cfg_dir / "machines" / "local.toml"
    p.write_text(p.read_text() + "# changed by hand\n")
    self.reload()
    r = self.y.config_draft("machines", "local", form=v["form"], base=v["base"])
    self.assertNotEqual(r["base"], v["base"])
    self.assertTrue(r["stale_base"])
    self.assertEqual(r["files"][0]["same"], True)  # (the comment goes: the same table)

  def test_save_with_a_stale_base_is_a_conflict(self):
    """Save with the base of the page that opened it: refused (409, nothing written) once the file changed since,
    unless forced; with the base as it is now, saved."""
    v = self.y.config_view()["machines"]["local"]
    p = self.sb.cfg_dir / "machines" / "local.toml"
    p.write_text(p.read_text() + "# changed by hand\n")
    self.reload()
    edited = p.read_text()
    form = dict(v["form"], description="mine")
    with self.assertRaises(Conflict) as c:
      self.y.save_entity("machines", "local", form=form, base=v["base"])
    self.assertIn("machine local changed since you opened it", str(c.exception))
    self.assertEqual(c.exception.extra["current"], edited)
    self.assertEqual(p.read_text(), edited)
    now = self.y.config_view()["machines"]["local"]["base"]
    self.y.save_entity("machines", "local", form=form, base=now)  # (the base as it is now)
    self.assertEqual(self.y.config().machines["local"]["description"], "mine")
    self.y.save_entity("machines", "local", form=dict(form, description="forced"), base=v["base"], force=True)
    self.assertEqual(self.y.config().machines["local"]["description"], "forced")
    with self.assertRaises(Conflict):  # (TOML too)
      self.y.save_entity("machines", "local", raw=self.y.config_view()["machines"]["local"]["raw"], base=v["base"])

  def test_the_saved_configuration_is_rendered_once(self):
    saved, calls, render = self.y.config(), [], self.y.render

    def counted(*a, **kw):
      calls.append(self.y.config() is saved)
      return render(*a, **kw)
    with mock.patch.object(self.y, "render", counted):
      self.y.config_draft("codes", "demo", form=self.demo(build_type="Debug"))
      first = calls.count(True)
      self.y.config_draft("codes", "demo", form=self.demo(build_type="RelWithDebInfo"))
    self.assertEqual((first, calls.count(True)), (2, 2))  # (demo on local%default and local%gnu)
    self.assertEqual(calls.count(False), 4)  # (each draft rendered)
    self.y.set_setting(f"root:local:{self.sb.root}", str(self.sb.root))  # (a root resolved: rendered anew)
    with mock.patch.object(self.y, "render", counted):
      self.y.config_draft("codes", "demo", form=self.demo())
    self.assertEqual(calls.count(True), 4)

  def test_a_clone_scanned_anew_is_rendered_anew(self):
    """The saved configuration is not kept past a scan of the clone: a preset gone from it is not the draft's fault."""
    presets = self.sb.code / "CMakePresets.json"

    def commit(ps):
      presets.write_text(json.dumps({"version": 3, "configurePresets": ps}))
      for args in (["add", "-A"], ["commit", "-qm", "presets"]):
        subprocess.run(["git", "-C", str(self.sb.code), *args], check=True, capture_output=True, env={**os.environ, **GIT_ENV})
      for k, (t, scan) in list(SCANNED.items()):  # (as a minute later: scanned anew)
        SCANNED[k] = (t - SCAN_AGE, scan)
    commit([{"name": "p1", "generator": "Ninja"}])
    self.y.save_entity("codes", "demo", form=self.demo(variants={"mine": {"cmake": {"preset": "p1"}}}))
    self.assertIsNone(self.y.config_draft("codes", "demo", form=self.demo())["error"])
    commit([])
    r = self.y.config_draft("codes", "demo", form=self.demo())
    self.assertEqual((r["error"], self.target(r, "local%gnu", "mine")["was"] is not None), (None, True))
    form = to_form("machines", self.y.config().machines["local"])
    self.y.save_entity("machines", "local", form={**form, "jobs": "3"})  # (demo:mine fails as it did: not refused)


class DeleteAndViewTest(YardCase):
  def prepare(self, sb):
    sb.write("shipyard.toml", """\
      studies = ["studies/*/study.toml"]
      # keep this

      [machines.shared]
      root = "/nowhere/shared"
      [machines.shared.envs.a]
      """)
    sb.write("machines/spare.toml", '[machines.spare]\nroot = "/nowhere/spare"\n')

  def test_delete_removes_its_file_and_ends_its_history(self):
    r = self.y.delete_entity("machines", "spare")
    self.assertEqual(r["file"], str(self.sb.cfg_dir / "machines" / "spare.toml"))
    self.assertFalse((self.sb.cfg_dir / "machines" / "spare.toml").exists())
    self.assertNotIn("spare", self.y.config().machines)
    self.assertEqual(self.versions("machines", "spare")[-1]["origin"], "deleted")
    self.assertIn("spare", [d["name"] for d in self.y.config_view()["deleted"]])

  def test_delete_from_a_shared_file_keeps_the_rest(self):
    self.y.delete_entity("machines", "shared")
    main = self.sb.config.read_text()
    self.assertIn("# keep this", main)
    self.assertEqual(tomllib.loads(main), {"studies": ["studies/*/study.toml"]})
    self.assertNotIn("shared", self.y.config().machines)

  def test_delete_refused_while_named_and_unknown(self):
    with self.assertRaisesRegex(ValueError, r"codes\.demo\.machines"):
      self.y.delete_entity("machines", "local")
    self.assertTrue((self.sb.cfg_dir / "machines" / "local.toml").exists())
    with self.assertRaises(NotFound):
      self.y.delete_entity("machines", "nosuch")
    with self.assertRaises(NotFound):
      self.y.delete_entity("studies", "demo")

  def test_config_view(self):
    v = self.y.config_view()
    self.assertIsNone(v["error"])
    self.assertEqual(set(v["machines"]), {"local", "shared", "spare"})
    local, shared = v["machines"]["local"], v["machines"]["shared"]
    self.assertTrue(local["alone"])
    self.assertEqual(local["raw"], (self.sb.cfg_dir / "machines" / "local.toml").read_text())
    self.assertFalse(shared["alone"])
    self.assertEqual(shared["file"], str(self.sb.config))
    self.assertEqual(tomllib.loads(shared["raw"]), {"machines": {"shared": {"root": "/nowhere/shared", "envs": {"a": {}}}}})
    self.assertNotIn("studies", shared["raw"])
    self.assertEqual(shared["form"]["root"], "/nowhere/shared")
    self.assertEqual(list(shared["form"]["envs"]), ["a"])
    self.assertEqual(v["codes"]["demo"]["form"]["path"], str(self.sb.code))
    self.assertEqual(v["ssh_hosts"], [])
    # ids and titles: none set, the id; the order of the configuration; the ids a new one gets
    self.assertEqual((local["id"], local["title"], local["form"]["title"]), ("local", "local", ""))
    self.assertEqual(v["titles"], {"machines": {"local": "local", "shared": "shared", "spare": "spare"}, "codes": {"demo": "demo"}})
    self.assertEqual(v["order"], {"machines": ["shared", "local", "spare"], "codes": ["demo"]})
    self.assertEqual(v["next_id"], {"machines": "1", "codes": "1"})
    self.y.save_entity("machines", "spare", raw='[machines.spare]\ntitle = "Spare box"\nroot = "/nowhere/spare"\n')
    v = self.y.config_view()
    self.assertEqual((v["machines"]["spare"]["title"], v["machines"]["spare"]["form"]["title"]), ("Spare box", "Spare box"))
    self.assertEqual(v["titles"]["machines"]["spare"], "Spare box")
    self.assertEqual(self.y.matrix()["titles"], v["titles"])  # (/api/state)
    # where it is named (Delete: refused, not asked first), and the studies that run there (named in the question)
    self.assertIn({"code": "demo", "where": ".machines"}, local["named_in"])
    self.assertEqual(v["machines"]["spare"]["named_in"], [])
    self.assertEqual([s["id"] for s in local["studies"]], ["demo"])
    self.assertEqual(v["machines"]["spare"]["studies"], [])
    self.sb.write("codes/other.toml", f"""\
      [codes.other]
      path = "{self.sb.code}"
      machines = ["local"]
      needs = ["demo"]
      [codes.other.on."local%default"]
      [codes.other.variants.v]
      machines = ["local%default"]
      """)
    self.reload()
    v = self.y.config_view()
    self.assertIn({"code": "other", "where": ".needs"}, v["codes"]["demo"]["named_in"])
    self.assertEqual([r for r in v["machines"]["local"]["named_in"] if r["code"] == "other"],
                     [{"code": "other", "where": ".machines"}, {"code": "other", "where": ".variants.v.machines"},
                      {"code": "other", "where": ".on.local%default"}])
    self.assertIn("codes.other.needs", self.y.references(self.y.config(), "codes", "demo"))

  def test_config_view_root_resolved(self):
    """The root as last resolved there (None: not asked yet), of the root as it is set now; not asked for it."""
    root = lambda: self.y.config_view()["machines"]["local"]["root_resolved"]
    with mock.patch.object(Machine, "resolve_root", side_effect=AssertionError("asked")):
      self.assertIsNone(root())
      self.y.set_setting(f"root:local:{self.sb.root}", "/x/y")
      self.assertEqual(root(), "/x/y")
      self.assertIsNone(self.y.config_view()["machines"]["spare"]["root_resolved"])
      self.y.save_entity("machines", "local", form={**self.y.config_view()["machines"]["local"]["form"], "root": ""})
      self.assertIsNone(root())  # (another root: not asked yet)
      self.y.set_setting("root:local:~/shipyard", "/home/me/shipyard")  # (none set: the default's)
      self.assertEqual(root(), "/home/me/shipyard")

  def test_root_forgotten_with_another_host(self):
    """The root as resolved on the machine's host: not that of another one (saved, changed in its file, made again)."""
    f, key = self.sb.cfg_dir / "machines/spare.toml", "root:spare:~/shipyard"
    form = {**self.y.config_view()["machines"]["spare"]["form"], "root": "", "host": ""}
    save = lambda **kw: self.y.save_entity("machines", "spare", form={**form, **kw})
    root = lambda: self.y.config_view()["machines"]["spare"]["root_resolved"]
    save()
    self.y.set_setting(key, "/here/shipyard")
    self.y.set_setting("root:spare2:~/shipyard", "/other")
    save(description="a box")
    self.assertEqual(root(), "/here/shipyard")  # (the same host: kept)
    save(host="box.invalid")
    self.assertIsNone(root())
    self.y.set_setting(key, "/box/shipyard")
    f.write_text(f.read_text().replace("box.invalid", "box2.invalid"))  # (by hand)
    self.reload()
    self.assertIsNone(root())
    self.y.set_setting(key, "/box2/shipyard")
    raw = f.read_text()
    self.y.delete_entity("machines", "spare")
    self.y.save_entity("machines", "spare", raw=raw.replace("box2.invalid", "box3.invalid"), create=True)
    self.assertIsNone(root())
    self.assertEqual(self.y.setting("root:spare2:~/shipyard"), "/other")

  def test_config_view_lists_a_file_removed_on_disk_as_deleted_at_once(self):
    self.assertIn("spare", self.y.config_view()["machines"])
    (self.sb.cfg_dir / "machines" / "spare.toml").unlink()
    v = self.y.config_view()  # (the first view after: not configured, deleted)
    self.assertNotIn("spare", v["machines"])
    self.assertIn(("machines", "spare"), [(d["kind"], d["name"]) for d in v["deleted"]])

  def test_config_view_of_a_broken_configuration(self):
    self.sb.write("machines/spare.toml", "[machines.spare\n")
    self.reload()
    v = self.y.config_view()
    self.assertTrue(v["error"])
    self.assertEqual(v["machines"], {})

  def test_a_broken_configuration_read_again_is_news_once(self):
    """A file that does not read: one change for the pages (its error), not one at each read again (a page's state
    reads it: it would ask for its state again and again); put right, news again."""
    self.sb.write("machines/spare.toml", "[machines.spare\n")
    self.reload()
    v = self.y.version
    for _ in range(3):
      with self.assertRaises(ValueError):
        self.y.config()
    self.assertEqual(self.y.version, v + 1)
    (self.sb.cfg_dir / "machines" / "spare.toml").unlink()
    self.y.config()
    self.assertGreater(self.y.version, v + 1)


class BuildTypeTest(YardCase):
  def prepare(self, sb):
    sb.write("codes/demo.toml", f"""\
      # the demo code
      [codes.demo]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      build_type = "Release"  # fast
      """)

  def test_set_at_code_scope_keeps_comments(self):
    r = self.y.set_build_type("demo", "local%default", "default", "Debug")
    self.assertEqual(r["scope"], "code")
    self.assertTrue(r["kept_comments"])
    text = (self.sb.cfg_dir / "codes" / "demo.toml").read_text()
    self.assertIn("# the demo code", text)
    self.assertEqual(tomllib.loads(text)["codes"]["demo"]["build_type"], "Debug")

  def test_set_and_remove_on_a_machine(self):
    self.y.set_build_type("demo", "local%default", "default", "Debug", scope="machine")
    c = self.toml("codes/demo.toml")["codes"]["demo"]
    self.assertEqual(c["on"]["local%default"]["build_type"], "Debug")
    self.assertEqual(c["build_type"], "Release")
    self.assertEqual(self.y.build_type_layer(self.y.config(), "demo", "local%default", "default"), "machine")
    self.y.set_build_type("demo", "local%default", "default", "", scope="machine")
    c = self.toml("codes/demo.toml")["codes"]["demo"]
    self.assertNotIn("on", c)  # (its table, empty now, gone)
    self.assertEqual(self.y.build_type_layer(self.y.config(), "demo", "local%default", "default"), "code")

  def test_set_for_a_variant(self):
    (self.sb.cfg_dir / "codes" / "demo.toml").write_text(
      (self.sb.cfg_dir / "codes" / "demo.toml").read_text() + '[codes.demo.variants.dbg]\ndescription = "for gdb"\n')
    self.reload()
    self.assertEqual(self.y.build_type_layer(self.y.config(), "demo", "local%default", "dbg"), "code")
    r = self.y.set_build_type("demo", "local%default", "dbg", "Debug", scope="variant")
    self.assertEqual(r["scope"], "variant")
    c = self.toml("codes/demo.toml")["codes"]["demo"]
    self.assertEqual(c["variants"]["dbg"], {"description": "for gdb", "build_type": "Debug"})
    self.assertEqual(c["build_type"], "Release")
    cfg = self.y.config()
    self.assertEqual(self.y.build_type_layer(cfg, "demo", "local%default", "dbg"), "variant")
    self.assertEqual(self.y.build_type_layer(cfg, "demo", "local%default", "default"), "code")
    # without a scope: where it is set now (the variant), removed there
    self.assertEqual(self.y.set_build_type("demo", "local%default", "dbg", "")["scope"], "variant")
    self.assertEqual(self.toml("codes/demo.toml")["codes"]["demo"]["variants"]["dbg"], {"description": "for gdb"})
    self.assertEqual(self.y.build_type_layer(self.y.config(), "demo", "local%default", "dbg"), "code")

  def test_variant_with_only_a_build_type_stays(self):
    """A variant whose build type was its only key: removing it leaves the variant declared (an empty table)."""
    (self.sb.cfg_dir / "codes" / "demo.toml").write_text(
      (self.sb.cfg_dir / "codes" / "demo.toml").read_text() + '[codes.demo.variants.bare]\n')
    self.reload()
    self.y.set_build_type("demo", "local%default", "bare", "Debug", scope="variant")
    self.assertEqual(self.toml("codes/demo.toml")["codes"]["demo"]["variants"]["bare"], {"build_type": "Debug"})
    self.y.set_build_type("demo", "local%default", "bare", "", scope="variant")
    self.assertEqual(self.toml("codes/demo.toml")["codes"]["demo"]["variants"]["bare"], {})
    self.reload()
    self.assertIn("bare", self.y.config().variants("demo"))

  def test_refused(self):
    before = (self.sb.cfg_dir / "codes" / "demo.toml").read_text()
    with self.assertRaisesRegex(ValueError, "Build type"):
      self.y.set_build_type("demo", "local%default", "default", "Rel ease")
    with self.assertRaisesRegex(ValueError, "default variant"):
      self.y.set_build_type("demo", "local%default", "default", "Debug", scope="variant")
    with self.assertRaisesRegex(ValueError, "scope"):
      self.y.set_build_type("demo", "local%default", "default", "Debug", scope="galaxy")
    self.assertEqual((self.sb.cfg_dir / "codes" / "demo.toml").read_text(), before)


class OrphansTest(YardCase):
  """What is left under the root of machine local (made here by hand, with rows in the database)."""

  def mk(self, rel, files=1):
    d = self.sb.root / rel
    d.mkdir(parents=True, exist_ok=True)
    for i in range(files):
      (d / f"f{i}").write_text("x" * 5000)
    return d

  def git(self, *args):
    subprocess.run(["git", *map(str, args)], check=True, capture_output=True, env={**os.environ, **GIT_ENV})

  def prepare(self, sb):
    for p in ("src", "build", "install"):  # (what local%default builds: stays)
      self.mk(f"envs/default/{p}/demo/default")

  def by(self, items):
    return {(i["kind"], i["code"], i["dir"], i["env"]): i for i in items}

  def test_nothing_when_everything_is_built_there(self):
    self.assertEqual(self.y.orphans("local"), [])
    self.assertEqual(self.y.prune("local"), [])
    self.assertTrue((self.sb.root / "envs/default/src/demo/default").is_dir())

  def test_variants_environments_and_codes_no_longer_built(self):
    self.mk("src/demo/default", 3)  # (builds without an environment: local has one now)
    self.mk("envs/default/build/demo/oldvar", 2)  # (a variant no longer configured)
    self.mk("envs/olde/install/demo/default")  # (an environment local no longer has)
    self.mk("build/gone/default")  # (a code not built there at all: and its repository)
    self.mk("envs/default/src/gone/x")
    self.git("init", "-q", "--bare", self.sb.root / "repos" / "gone.git")
    self.mk("src/demo/bad name")  # (not a name shipyard makes: left alone)
    last = self.build_row("demo", "local%default", "oldvar")
    items = self.by(self.y.orphans("local"))
    self.assertEqual(set(items), {("variant", "demo", "default", None), ("variant", "demo", "oldvar", "default"),
                                  ("variant", "demo", "default", "olde"), ("code", "gone", None, None)})
    noenv = items[("variant", "demo", "default", None)]
    self.assertEqual(noenv["paths"], ["src/demo/default"])
    self.assertEqual(noenv["files"], 4)  # (the directory and its 3 files)
    self.assertGreater(noenv["kb"], 0)  # (du: how much depends on the file system)
    old = items[("variant", "demo", "oldvar", "default")]
    self.assertEqual((old["variant"], old["whole"]), ("oldvar", False))
    self.assertEqual(old["last"]["id"], last)
    gone = items[("code", "gone", None, None)]
    self.assertTrue(gone["whole"])
    self.assertEqual(gone["paths"], ["build/gone/default", "envs/default/src/gone/x", "repos/gone.git"])
    # sizes=False: the same, quicker
    quick = self.by(self.y.orphans("local", sizes=False))
    self.assertEqual(set(quick), set(items))
    self.assertEqual({i["kb"] for i in quick.values()}, {0})

  def test_variant_only_pushed(self):
    repo = self.sb.root / "repos" / "demo.git"
    self.git("clone", "-q", "--bare", self.sb.code, repo)
    self.git("--git-dir", repo, "update-ref", "refs/shipyard/pushed%default", "HEAD")
    self.git("--git-dir", repo, "update-ref", "refs/shipyard/default%default", "HEAD")
    items = self.y.orphans("local")
    self.assertEqual([(i["code"], i["variant"], i["env"], i["paths"]) for i in items], [("demo", "pushed", "default", [])])

  def attempt(self, slug, build, state, queued=None, finished=None):
    """An attempt of build (its job queued then)."""
    j = self.y.x("INSERT INTO jobs (study, target, kind, state, queued) VALUES ('demo', 'local%default', 'repeat', ?, ?)", (state, queued))[0]
    return self.y.x("INSERT INTO attempts (study, target, pkey, slug, rep, build, state, finished, job) VALUES ('demo', 'local%default', ?, ?, 1, ?, ?, ?, ?)",
                    (slug, slug, build, state, finished, j))[0]

  def test_snapshots(self):
    now = time.time()
    for s in ("b5", "b6", "b7", "b8.tmp.Ab12", "b9.old", "b11.old.x1", "b10.tmp", "bfoo"):
      self.mk(f"snapshots/{s}")
    self.build_row("demo", "local%default", "default", id=5)
    for slug, build, state, queued, finished in (("n=1", 6, "running", now, None),  # (under way: its snapshot stays)
                                                 ("n=2", 7, "completed", now - 100, now - 50),  # (used lately)
                                                 ("n=3", 5, "completed", now - 90 * 86400, now - 89 * 86400)):  # (long ago)
      self.attempt(slug, build, state, queued, finished)
    with self.y.snap_lock("local", 10):  # (b10.tmp: being made now)
      items = self.y.orphans("local", days=30)
    snaps = {i["dir"]: i for i in items if i["kind"] == "snapshot"}
    self.assertEqual(set(snaps), {"snapshots/b5", "snapshots/b8.tmp.Ab12", "snapshots/b9.old", "snapshots/b11.old.x1"})
    self.assertEqual({d for d, i in snaps.items() if i.get("partial")}, {"snapshots/b8.tmp.Ab12", "snapshots/b9.old",
                                                                      "snapshots/b11.old.x1"})
    self.assertEqual(snaps["snapshots/b8.tmp.Ab12"]["build"], 8)
    self.assertEqual(snaps["snapshots/b5"]["last"]["id"], 5)
    self.assertIsNone(snaps["snapshots/b9.old"]["last"])
    # without the lock, b10.tmp is left over too; with days=0, b7 is old enough (b6 stays: its run is under way)
    snaps = {i["dir"] for i in self.y.orphans("local", days=0, sizes=False) if i["kind"] == "snapshot"}
    self.assertIn("snapshots/b10.tmp", snaps)
    self.assertIn("snapshots/b7", snaps)
    self.assertNotIn("snapshots/b6", snaps)

  def test_snapshot_kept_while_a_build_against_it_runs(self):
    self.mk("snapshots/b3")
    self.build_row("demo", "local%default", "default", id=3)
    self.build_row("other", "local%default", "default", id=4, deps={"demo": 3})
    self.attempt("n=1", 4, "queued")
    self.assertEqual([i for i in self.y.orphans("local") if i["kind"] == "snapshot"], [])
    self.y.x("UPDATE attempts SET state='completed', finished=0")
    self.assertEqual([i["dir"] for i in self.y.orphans("local") if i["kind"] == "snapshot"], ["snapshots/b3"])

  def test_builds_of_a_run_group(self):
    """Each of the builds a run group runs is used by its runs, not only the first; and what they were built against."""
    inst = "default[+aaaaaaaaaaaa]"
    for k in (3, 4, 5, 6):
      self.mk(f"snapshots/b{k}")
    self.mk(f"envs/default/params/build/demo/default/{instance_dir(inst)}")
    for k, deps in ((3, {}), (4, {"a": 3}), (5, {"b": 4})):
      self.build_row("demo", "local%default", inst, id=k, deps=deps, age=60 * 86400)
    now = time.time()
    self.y.x("INSERT INTO runs (study, target, pkey, rep, variant, build, builds, state, queued) VALUES ('demo', 'local%default', 'x', 1, ?, 6, ?, 'running', ?)",
             (f"other:default|demo:{inst}", json.dumps({"other": 6, "demo": 5}), now))
    self.assertEqual(self.y.orphans("local"), [])
    self.y.x("UPDATE runs SET state='completed', finished=?", (now,))
    self.assertEqual(self.y.orphans("local"), [])  # (used a moment ago)
    self.y.x("UPDATE runs SET queued=1, finished=2")
    self.assertEqual({i["dir"] for i in self.y.orphans("local")}, {*(f"snapshots/b{k}" for k in (3, 4, 5, 6)), f"default/{instance_dir(inst)}"})

  def test_study_builds(self):
    p = "envs/default/params/build/demo"
    self.mk(f"{p}/default/{instance_dir(INSTANCE)}")  # (known, used lately: stays)
    self.mk(f"{p}/default/p-000000000000")  # (no build the database knows)
    stale = "default[+aaaaaaaaaaaa]"
    self.mk(f"{p}/default/{instance_dir(stale)}")  # (not used for long)
    gone = "oldvar[+0123456789ab]"
    self.mk(f"{p}/oldvar/{instance_dir(gone)}")  # (of a variant no longer configured)
    self.build_row("demo", "local%default", INSTANCE)
    self.build_row("demo", "local%default", stale, age=60 * 86400)
    last = self.build_row("demo", "local%default", gone)
    items = {i["dir"]: i for i in self.y.orphans("local", days=30) if i["kind"] == "params"}
    self.assertEqual(set(items), {"default/p-000000000000", f"default/{instance_dir(stale)}", f"oldvar/{instance_dir(gone)}"})
    self.assertIsNone(items["default/p-000000000000"]["variant"])
    self.assertEqual(items[f"default/{instance_dir(stale)}"]["variant"], stale)
    self.assertEqual(items[f"oldvar/{instance_dir(gone)}"]["last"]["id"], last)
    self.assertEqual(items[f"oldvar/{instance_dir(gone)}"]["env"], "default")
    # pruned: its directories go and its build is no longer done (built again when a study needs it)
    removed = self.y.prune("local", [{"code": "demo", "dir": f"oldvar/{instance_dir(gone)}", "env": "default"}])
    self.assertEqual([i["variant"] for i in removed], [gone])
    self.assertFalse((self.sb.root / p / "oldvar" / instance_dir(gone)).exists())
    self.assertEqual(self.builds(id=last)[0]["state"], "pruned")
    self.assertTrue((self.sb.root / p / "default" / instance_dir(stale)).exists())

  def test_prune_removes_only_what_is_chosen(self):
    self.mk("envs/default/build/demo/oldvar", 2)
    self.mk("envs/default/src/demo/oldvar")
    self.mk("src/demo/default")
    self.mk("build/gone/default")
    self.git("init", "-q", "--bare", self.sb.root / "repos" / "gone.git")
    self.mk("snapshots/b8.tmp.Ab12")
    removed = self.y.prune("local", [{"code": "demo", "dir": "oldvar", "env": "default"},
                                     {"code": "gone", "dir": None, "env": None},
                                     {"code": None, "dir": "snapshots/b8.tmp.Ab12", "env": None}])
    self.assertEqual({(i["code"], i["dir"]) for i in removed}, {("demo", "oldvar"), ("gone", None), (None, "snapshots/b8.tmp.Ab12")})
    for gone in ("envs/default/build/demo/oldvar", "envs/default/src/demo/oldvar", "build/gone", "repos/gone.git",
                 "snapshots/b8.tmp.Ab12"):
      self.assertFalse((self.sb.root / gone).exists(), gone)
    for kept in ("src/demo/default", "envs/default/src/demo/default", "envs/default/build/demo/default",
                 "envs/default/install/demo/default"):
      self.assertTrue((self.sb.root / kept).is_dir(), kept)
    self.assertEqual([(i["code"], i["dir"], i["env"]) for i in self.y.orphans("local")], [("demo", "default", None)])

  def test_prune_cut_off_on_its_way(self):
    """Its scripts are all there or do nothing: bash runs a last line that is cut off, a variant's path then its code's."""
    self.mk("envs/default/build/demo/oldvar")
    with mock.patch.object(Machine, "sh", autospec=True, side_effect=Machine.sh) as sh, \
         mock.patch.object(Machine, "sh_lines", autospec=True, side_effect=Machine.sh_lines) as lines:
      self.y.prune("local")
      sent = [c.args[1] for c in [*sh.call_args_list, *lines.call_args_list] if "rm -rf" in c.args[1]]
    self.assertFalse((self.sb.root / "envs/default/build/demo/oldvar").exists())
    self.assertEqual(len(sent), 2)
    for x in sent:
      for n in range(1, len(x.rstrip()), 5):
        self.assertTrue(subprocess.run(["bash", "-n"], input=x[:n].encode(), capture_output=True).returncode, x[:n])

  def test_prune_counts_progress_and_can_be_cancelled(self):
    self.mk("envs/default/build/demo/oldvar", 450)
    seen = []
    self.y.prune("local", None, progress=lambda n, path: seen.append((n, path)))
    self.assertFalse((self.sb.root / "envs/default/build/demo/oldvar").exists())
    self.assertEqual(seen[-1][0], 451)  # (every file and the directory, the last count at the end)
    self.assertIn(200, [n for n, _ in seen])
    self.assertTrue(any(p.startswith("envs/default/build/demo/oldvar") for _, p in seen))

  def test_cancelled_prune_leaves_the_builds_alone(self):
    gone = "oldvar[+0123456789ab]"
    self.mk(f"envs/default/params/build/demo/oldvar/{instance_dir(gone)}")
    b = self.build_row("demo", "local%default", gone)
    self.assertIsNone(self.y.prune("local", None, cancelled=lambda: True))
    self.assertEqual(self.builds(id=b)[0]["state"], "done")  # (not pruned: it may well be there still)

  def test_no_clean_up_while_a_build_is_under_way(self):
    self.mk("envs/default/build/demo/oldvar")
    self.build_row("demo", "local%default", "default", state="running")
    with self.assertRaisesRegex(ValueError, "queued or running"):
      self.y.prune("local")
    self.assertTrue((self.sb.root / "envs/default/build/demo/oldvar").exists())
    self.assertEqual(len(self.y.orphans("local")), 1)

  def test_prune_leaves_no_file_open(self):
    self.mk("envs/default/build/demo/oldvar", 3)
    self.mk("envs/default/build/demo/other", 3)
    gc.collect()  # (what earlier tests left: not counted here)
    with warnings.catch_warnings(record=True) as w:
      warnings.simplefilter("always", ResourceWarning)
      self.y.prune("local", [{"code": "demo", "dir": "oldvar", "env": "default"}])
      self.assertIsNone(self.y.prune("local", None, cancelled=lambda: True))
      gc.collect()
    self.assertEqual([str(x.message) for x in w if issubclass(x.category, ResourceWarning) and "unclosed file" in str(x.message)], [])

  def test_cancel_stops_the_script_before_its_first_line_is_read(self):
    # (cancelled at its first look, before the script's pgid line is read: its whole process group stopped anyway)
    pidfile = self.sb.home / "child.pid"
    m = self.y.machine("local")

    def cancelled():
      for _ in range(500):
        if pidfile.exists() and pidfile.read_text().strip():
          return True
        time.sleep(0.01)
      raise AssertionError("the script did not start")
    self.assertFalse(m.sh_lines(f"sleep 60 & echo $! > {pidfile}\nwait\n", lambda line: None, cancelled))
    pid = int(pidfile.read_text())
    for _ in range(200):  # (gone, or a zombie not yet reaped)
      try:
        if Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z":
          break
      except (FileNotFoundError, ProcessLookupError):  # (gone while read)
        break
      time.sleep(0.02)
    else:
      os.kill(pid, 9)
      self.fail("the script's sleep was left running")

  def test_unknown_machine(self):
    with self.assertRaisesRegex(ValueError, "No machine"):
      self.y.orphans("nosuch")
    with self.assertRaisesRegex(ValueError, "No machine"):
      self.y.cleanup_look("nosuch")


class CleanupInBackgroundTest(YardCase):
  def prepare(self, sb):
    for p in ("src", "build", "install"):
      d = sb.root / "envs/default" / p / "demo/default"
      d.mkdir(parents=True)
    for rel in ("envs/default/build/demo/oldvar", "envs/default/build/demo/older"):
      d = sb.root / rel
      d.mkdir(parents=True)
      (d / "f").write_text("x" * 3000)

  def wait_state(self, *states):
    return self.sb.wait_for(lambda: (s := self.y.cleanup_state("local"))["state"] in states and s, timeout=30, every=0.05)

  def test_look_remove_close(self):
    self.assertEqual(self.y.cleanup_state("local"), {"state": "none"})
    with self.assertRaisesRegex(ValueError, "Nothing chosen"):
      self.y.cleanup_remove("local", [{"code": "demo", "dir": "oldvar", "env": "default"}])
    self.assertIn(self.y.cleanup_look("local")["state"], ("looking", "found"))
    st = self.wait_state("found", "error")
    self.assertEqual(st["state"], "found", st.get("error"))
    self.assertEqual(sorted(i["dir"] for i in st["items"]), ["older", "oldvar"])
    with self.assertRaisesRegex(ValueError, "Nothing chosen"):
      self.y.cleanup_remove("local", [{"code": "demo", "dir": "elsewhere", "env": "default"}])
    self.y.cleanup_remove("local", [{"code": "demo", "dir": "oldvar", "env": "default"}])
    st = self.wait_state("removed", "error")
    self.assertEqual(st["state"], "removed", st.get("error"))
    self.assertEqual([i["dir"] for i in st["removed"]], ["oldvar"])
    self.assertEqual([i["dir"] for i in st["items"]], ["older"])  # (what was found and stays)
    self.assertEqual(st["progress"]["files"], 2)
    self.assertFalse((self.sb.root / "envs/default/build/demo/oldvar").exists())
    self.assertTrue((self.sb.root / "envs/default/build/demo/older").exists())
    self.assertEqual(self.y.cleanup_close("local"), {"state": "none"})
    self.assertEqual(self.y.cleanup_state("local"), {"state": "none"})

  def test_remove_refused_while_a_build_runs(self):
    self.y.cleanup_look("local")
    self.wait_state("found", "error")
    self.build_row("demo", "local%default", "default", state="queued")
    with self.assertRaisesRegex(ValueError, "queued or running"):
      self.y.cleanup_remove("local", [{"code": "demo", "dir": "oldvar", "env": "default"}])
    st = self.y.cleanup_state("local")
    self.assertEqual(st["state"], "found")
    self.assertEqual(len(st["items"]), 2)
    self.assertTrue((self.sb.root / "envs/default/build/demo/oldvar").exists())


  def test_busy_then_cancelled(self):
    import threading
    self.y.cleanup_look("local")
    self.assertEqual(self.wait_state("found", "error")["state"], "found")
    calls = []

    def prune(name, chosen, days, progress, cancelled):  # (one that goes on until cancelled: removes nothing)
      calls.append((name, [(c["code"], c["dir"], c["env"]) for c in chosen]))
      progress(1, "envs/default/build/demo/oldvar/f")
      self.sb.wait_for(cancelled, timeout=30, every=0.02)
      return None  # (as prune does once cancelled)
    self.y.prune = prune
    self.assertEqual(self.y.cleanup_remove("local", [{"code": "demo", "dir": "oldvar", "env": "default"}])["state"], "removing")
    st = self.wait_state("removing")
    self.sb.wait_for(lambda: self.y.cleanup_state("local")["progress"]["done"] == 1, timeout=30, every=0.02)
    self.assertEqual(st["progress"]["files"], 2)  # (of what was chosen: the directory and its file)
    with self.assertRaisesRegex(ValueError, "busy"):
      self.y.cleanup_close("local")
    with self.assertRaisesRegex(ValueError, "busy"):
      self.y.cleanup_remove("local", [{"code": "demo", "dir": "older", "env": "default"}])
    self.assertEqual(self.y.cleanup_look("local")["state"], "removing")  # (not looked at anew meanwhile)
    self.y.cleanup_cancel("local")
    st = self.wait_state("cancelled", "removed", "error")
    self.assertEqual(st["state"], "cancelled", st.get("error"))
    self.assertEqual(calls, [("local", [("demo", "oldvar", "default")])])
    self.assertEqual(self.y.cleanup_close("local"), {"state": "none"})
    # (its thread ends: nothing left running after the test)
    self.sb.wait_for(lambda: not [t for t in threading.enumerate() if t.name == "cleanup-remove-local"], timeout=10, every=0.02)


class SshHostsTest(unittest.TestCase):
  """~/.ssh/config of the sandbox's HOME (never the real one)."""

  def setUp(self):
    self.sb = Sandbox(study=False)
    self.addCleanup(self.sb.close)
    enter_sandbox(self, self.sb)
    self.ssh = self.sb.home / ".ssh"
    self.ssh.mkdir()

  def test_no_config(self):
    self.assertEqual(ssh_hosts(), [])

  def test_hosts_without_patterns_and_includes(self):
    (self.ssh / "conf.d").mkdir()
    (self.ssh / "config").write_text("""\
# Host commented
Host daint daint-ln *.cscs.ch !bad
  HostName daint.cscs.ch
host lumi
Include conf.d/*.conf
Include ~/extra_ssh
Include config
Host daint
Match host foo
Host
""")
    (self.ssh / "conf.d" / "b.conf").write_text("Host beta\n")
    (self.ssh / "conf.d" / "a.conf").write_text("Host alpha gpu?\n")
    (self.ssh / "conf.d" / "ignored.txt").write_text("Host nope\n")
    (self.sb.home / "extra_ssh").write_text("  Host   extra  \n")
    self.assertEqual(ssh_hosts(), ["daint", "daint-ln", "lumi", "alpha", "beta", "extra"])

  def test_config_view_offers_them(self):
    (self.ssh / "config").write_text("Host somewhere\n")
    y = self.sb.yard()
    self.addCleanup(y.db.close)
    self.assertEqual(y.config_view()["ssh_hosts"], ["somewhere"])


if __name__ == "__main__":
  unittest.main()
