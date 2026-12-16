"""machinetest.py: the Test of a machine (here: the sandbox's local one, no host), as saved or as the editor has it
(a new one too): each environment ✓ or with the line that says it did not load; nothing written."""

from unittest import mock

from tests.unit.test_editing import YardCase

from shipyard.common import FieldError
from shipyard.forms import to_form
from shipyard.machines import Machine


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
    with mock.patch.object(Machine, "sh", return_value=b"/there/root\n"):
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
