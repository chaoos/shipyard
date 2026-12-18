"""machinetest.py: the Test of a machine (here: the sandbox's local one, no host), as saved or as the editor has it
(a new one too): each environment ✓ or with the line that says it did not load; nothing written. In the background:
its state followed, its steps; its result kept as the machine's when it is of the saved settings."""

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.support import Sandbox
from tests.unit.test_editing import YardCase

from shipyard.common import FieldError
from shipyard.forms import to_form
from shipyard.hub import Disconnected
from shipyard.machines import Machine
from shipyard.machinetest import HEAD, REQUIRES, machine_fingerprint


class MachineTestTest(YardCase):
  def test_saved(self):
    r = self.y.test_machine("local")
    self.assertEqual(r["envs"], [{"env": "default", "ok": True, "problem": None}])
    self.assertEqual(r["root"], str(self.sb.root))
    self.assertEqual(r["of"], {"host": "", "root": str(self.sb.root)})
    self.assertFalse(r["as_edited"])
    self.assertIn("git version", r["output"])
    self.assertEqual(self.y.setting(f"root:local:{self.sb.root}"), str(self.sb.root))

  def test_as_edited(self):
    f = self.sb.cfg_dir / "machines/local.toml"
    before = f.read_text()
    form = to_form("machines", self.y.config().machines["local"])
    form["envs"]["default"]["env"] = "return 3"
    r = self.y.test_machine("local", form=form)
    self.assertTrue(r["as_edited"])
    self.assertFalse(r["envs"][0]["ok"])
    self.assertIn("loading failed", r["envs"][0]["problem"])
    self.assertEqual(f.read_text(), before)
    self.assertTrue(self.y.test_machine("local")["envs"][0]["ok"])  # (saved: as it was)

  def test_another_host_not_saved(self):
    """The root of a Test of another host than the saved one: said, not kept as the machine's."""
    key = f"root:local:{self.sb.root}"
    self.y.set_setting(key, "/as/saved")
    form = {**to_form("machines", self.y.config().machines["local"]), "host": "elsewhere"}
    with mock.patch.object(Machine, "sh", return_value=b"/there/root\n"), mock.patch.object(Machine, "sh_lines", return_value=True):
      r = self.y.test_machine("local", form=form)
    self.assertEqual((r["root"], r["of"]["host"]), ("/there/root", "elsewhere"))
    self.assertEqual(self.y.setting(key), "/as/saved")

  def test_new_one(self):
    nid = self.y.config_view()["next_id"]["machines"]
    root = self.sb.tmp / "probe-root"
    r = self.y.test_machine(None, form={"title": "probe", "root": str(root), "envs": {"default": {}}})
    self.assertEqual(r["envs"], [{"env": "default", "ok": True, "problem": None}])
    self.assertEqual(r["root"], str(root))
    self.assertEqual(r["of"], {"host": "", "root": str(root)})
    self.assertFalse((self.sb.cfg_dir / f"machines/{nid}.toml").exists())
    self.assertEqual(self.y.config_view()["next_id"]["machines"], nid)  # (its id not taken by testing it)

  def test_refused_as_save_refuses(self):
    with self.assertRaises(FieldError) as c:
      self.y.test_machine(None, form={"title": "local", "envs": {"default": {}}})
    self.assertEqual(c.exception.path, ["title"])

  def test_wrapper_missing(self):
    """An environment whose wrapper does not run: ✗ (no fingerprint), with what it said."""
    form = to_form("machines", self.y.config().machines["local"])
    form["envs"]["default"]["wrapper"] = "no-such-wrapper --"
    e = self.y.test_machine("local", form=form)["envs"][0]
    self.assertFalse(e["ok"])
    self.assertIn("did not run", e["problem"])
    self.assertIn("no-such-wrapper", e["problem"])

  def test_no_environment(self):
    """A machine without environments: ssh, the root and git (not a timeout of 0 s), and that it has none."""
    r = self.y.test_machine(None, raw='[machines.noenv]\ntitle = "No env"\n')
    self.assertEqual(r["envs"], [])
    self.assertIn("git version", r["output"])
    self.assertIn("has no environment yet", r["output"])
    self.assertFalse((self.sb.cfg_dir / "machines/noenv.toml").exists())


class BackgroundTest(YardCase):
  """test_start, test_state, test_cancel; machine_tests: the last test of the saved settings."""

  def wait(self, name="local", key=None, part="now"):
    for _ in range(600):
      st = self.y.test_state(name, key)[part]
      if st and st["state"] != "testing":
        return st
      time.sleep(0.05)
    self.fail(f"still testing: {st}")

  def form(self, **kw):
    return {**to_form("machines", self.y.config().machines["local"]), **kw}

  def test_started_followed_steps_in_order(self):
    st = self.y.test_start("local")
    self.assertEqual((st["state"], st["as_edited"], st["id"]), ("testing", False, "local"))
    st = self.wait()
    self.assertEqual(st["state"], "done")
    self.assertEqual([s["what"] for s in st["steps"]], [HEAD, "environment default", REQUIRES])
    self.assertEqual([s["state"] for s in st["steps"]], ["ok", "ok", "ok"])
    self.assertIn("git version", st["steps"][0]["output"])
    self.assertTrue(all(s["started"] <= s["ended"] for s in st["steps"]))
    self.assertEqual(st["result"]["envs"], [{"env": "default", "ok": True, "problem": None}])
    self.assertIsNone(self.y.test_state("local")["edited"])
    kept = self.y.test_state("local")["kept"]
    self.assertEqual((kept["ok"], kept["current"]), (True, True))
    self.assertEqual(kept["result"]["envs"], st["result"]["envs"])

  def test_failed_environment_said_at_its_step(self):
    st = self.y.test_start("local", form=self.form(envs={"default": {"env": "return 3"}}))
    self.assertEqual(st["as_edited"], True)
    st = self.wait(part="edited")
    self.assertEqual([s["state"] for s in st["steps"]], ["ok", "failed", "ok"])
    self.assertIn("loading failed", st["steps"][1]["output"])
    self.assertIsNone(self.y.test_state("local")["now"])

  def test_kept_only_of_the_saved_settings(self):
    self.y.test_machine("local", form=self.form(envs={"default": {"env": "return 3"}}))
    self.assertIsNone(self.y.test_state("local")["kept"])  # (as edited: the editor's only)
    self.y.test_machine("local", form=self.form())  # (no real edit: the saved settings)
    self.assertTrue(self.y.test_state("local")["kept"]["ok"])
    self.y.test_machine("local", form=self.form(envs={"default": {"env": "return 3"}}))
    self.assertTrue(self.y.test_state("local")["kept"]["ok"])  # (still the one of the saved settings)

  def test_title_changed_still_current_root_changed_not(self):
    self.y.test_machine("local")
    fp = self.y.test_state("local")["fingerprint"]
    self.y.save_entity("machines", "local", form=self.form(title="Here", description="the desktop"))
    st = self.y.test_state("local")
    self.assertEqual((st["fingerprint"], st["kept"]["current"]), (fp, True))
    self.y.save_entity("machines", "local", form=self.form(root=str(self.sb.tmp / "elsewhere")))
    st = self.y.test_state("local")
    self.assertNotEqual(st["fingerprint"], fp)
    self.assertFalse(st["kept"]["current"])
    self.assertTrue(st["kept"]["ok"])  # (kept, from older settings)

  def test_fingerprint_the_same_in_the_form_the_toml_and_saved(self):
    fp = self.y.test_state("local")["fingerprint"]
    self.assertEqual(fp, machine_fingerprint(self.y.config().machines["local"]))
    self.assertEqual(self.y.config_draft("machines", "local", form=self.form())["fingerprint"], fp)
    self.assertEqual(self.y.config_draft("machines", "local", form=self.form(title="Here"))["fingerprint"], fp)
    raw = self.y.entity_now(self.y.config(), "machines", "local").replace("[machines.local]\n", '[machines.local]\ntitle = "Here"\n')
    self.assertEqual(self.y.config_draft("machines", "local", raw=raw)["fingerprint"], fp)
    self.assertNotEqual(self.y.config_draft("machines", "local", form=self.form(jobs="3"))["fingerprint"], fp)
    self.assertIsNone(self.y.config_draft("codes", "demo", form=to_form("codes", self.y.config().codes["demo"]))["fingerprint"])

  def test_edited_and_saved_meanwhile_kept(self):
    edited = self.form(jobs="3")

    def step(ended, what):
      if what == HEAD:
        self.y.save_entity("machines", "local", form=edited)
    self.y.test_machine("local", form=edited, step=step)
    st = self.y.test_state("local")
    self.assertEqual((st["kept"]["ok"], st["kept"]["current"]), (True, True))

  def test_failure_kept_disconnected_not(self):
    with mock.patch.object(Machine, "sh_lines", side_effect=RuntimeError("local: Connection closed")):
      self.y.test_start("local")
      st = self.wait()
    self.assertEqual((st["state"], st["error"]), ("error", "local: Connection closed"))
    self.assertEqual([s["state"] for s in st["steps"]], ["failed"])
    kept = self.y.test_state("local")["kept"]
    self.assertEqual((kept["ok"], kept["result"]), (False, {"error": "local: Connection closed"}))
    self.y.x("DELETE FROM machine_tests")
    with mock.patch.object(Machine, "resolve_root", side_effect=Disconnected("local is disconnected (connect it in the connection overlay)")):
      self.y.test_start("local")
      st = self.wait()
    self.assertEqual(st["error"], "local is disconnected: connect it first")
    self.assertIsNone(self.y.test_state("local")["kept"])

  def test_renamed_and_deleted(self):
    self.sb.write("machines/spare.toml", f'[machines.spare]\nroot = "{self.sb.tmp / "spare"}"\n[machines.spare.envs.a]\n')
    self.reload()
    self.y.test_machine("spare")
    self.assertIsNotNone(self.y.test_state("spare")["kept"])
    self.y.rename_machine("spare", "extra")
    self.assertEqual([r["machine"] for r in self.y.q("SELECT machine FROM machine_tests")], ["extra"])
    self.y.rename_machine("extra", "spare")
    self.y.delete_entity("machines", "spare")
    self.assertEqual(self.y.q("SELECT machine FROM machine_tests"), [])

  def test_two_starts_are_one(self):
    go, calls = threading.Event(), []
    real = Machine.sh_lines

    def held(m, *a, **kw):
      calls.append(1)
      go.wait(20)
      return real(m, *a, **kw)
    with mock.patch.object(Machine, "sh_lines", held):
      a = self.y.test_start("local")
      b = self.y.test_start("local")
      self.assertEqual(a["started"], b["started"])
      go.set()
      self.wait()
    self.assertEqual(len(calls), 1)

  def test_cancel(self):
    tmp = Path(tempfile.gettempdir())
    before = set(tmp.iterdir())
    st = self.y.test_start("local", form=self.form(envs={"default": {"env": "sleep 30"}}))
    for _ in range(200):
      if [s["what"] for s in self.y.test_state("local")["edited"]["steps"]][-1:] == ["environment default"]:
        break
      time.sleep(0.05)
    t0 = time.time()
    self.y.test_cancel("local")
    st = self.wait(part="edited")
    self.assertLess(time.time() - t0, 10)
    self.assertEqual(st["state"], "cancelled")
    self.assertEqual(st["steps"][-1]["state"], "cancelled")
    self.assertIsNone(self.y.test_state("local")["kept"])
    self.assertEqual([p for p in set(tmp.iterdir()) - before if p.is_dir() and p.name.startswith("tmp.")], [])  # (its files there gone)

  def test_new_one_by_its_key(self):
    with self.assertRaises(ValueError):
      self.y.test_start("_new", form={"title": "probe", "envs": {"default": {}}})
    nid = self.y.config_view()["next_id"]["machines"]
    form = {"title": "probe", "root": str(self.sb.tmp / "probe"), "envs": {"default": {}}}
    self.y.test_start("_new", form=form, key="_new~a1")
    st = self.wait("_new", "_new~a1", "edited")
    self.assertEqual((st["state"], st["id"]), ("done", nid))
    self.assertIsNone(self.y.test_state("_new", "_new~b2")["edited"])  # (another tab's)
    self.assertEqual(self.y.q("SELECT * FROM machine_tests"), [])  # (not added: no status)

  def test_synchronous_answer_as_before(self):
    r = self.y.test_machine("local")
    self.assertEqual(set(r), {"output", "root", "of", "as_edited", "envs", "requires"})


class RoutesTest(unittest.TestCase):
  """Over HTTP: POST …/test with background, GET …/test, POST …/test/cancel; without background: answered as before."""

  def test_routes(self):
    sb = Sandbox()
    self.addCleanup(sb.close)
    with sb.server():
      st = sb.post("/api/machine/local/test", {"background": True})
      self.assertEqual((st["state"], st["as_edited"]), ("testing", False))
      got = sb.wait_for(lambda: (g := sb.get("/api/machine/local/test"))["now"]["state"] != "testing" and g, timeout=60)
      self.assertEqual((got["now"]["state"], got["kept"]["ok"], got["kept"]["current"]), ("done", True, True))
      self.assertEqual(sb.post("/api/machine/_new/test", {"background": True, "form": {"title": "x"}}, ok=False)[0], 400)  # (no key)
      sb.post("/api/machine/local/test", {"background": True, "raw": '[machines.local]\nroot = "/tmp"\n[machines.local.envs.default]\nenv = "sleep 30"\n'})
      sb.post("/api/machine/local/test/cancel")
      got = sb.wait_for(lambda: (g := sb.get("/api/machine/local/test"))["edited"]["state"] != "testing" and g, timeout=20)
      self.assertEqual(got["edited"]["state"], "cancelled")
      self.assertEqual(set(sb.post("/api/machine/local/test")), {"output", "root", "of", "as_edited", "envs", "requires"})
