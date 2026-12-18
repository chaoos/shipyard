"""The clean-up of all machines (the page Clean up, shipyard prune --all): cleanups gives every machine's at once, with
whether it is connected; cleanup_look_all looks at the connected ones side by side, one not connected is not looked at
(what was found there before stays); prune --all lists each with the name to give and removes only what is named."""

import argparse
import contextlib
import io
import time
from unittest import mock

from tests.unit.test_editing import YardCase

from shipyard.cli.builds import cmd_prune, prune_name


def snap(root, name, files=("prefix/bin/demo", "manifest.json")):
  """A snapshot directory under root (complete: of a build no run used)."""
  d = root / "snapshots" / name
  for f in files:
    (d / f).parent.mkdir(parents=True, exist_ok=True)
    (d / f).write_text("x" * 100)
  return d


class CleanupsTest(YardCase):
  def prepare(self, sb):
    sb.write("machines/m2.toml", f'[machines.m2]\nroot = "{sb.tmp / "m2"}"\n[machines.m2.envs.a]\n')
    sb.write("machines/far.toml", '[machines.far]\nhost = "far.invalid"\nroot = "/x"\n[machines.far.envs.a]\n')
    self.a = snap(sb.root, "b4242")
    self.b = snap(sb.tmp / "m2", "b55")
    self.c = snap(sb.root, "b7.tmp.Ab12Cd", ("prefix/bin/demo",))

  def setUp(self):
    super().setUp()
    self.y.set_setting("disconnected:far", "1")

  def wait(self, *names):
    for _ in range(600):
      a = self.y.cleanups()
      if all(a[n]["state"] not in ("looking", "removing") for n in names):
        return a
      time.sleep(0.05)
    self.fail(f"still busy: {a}")

  def test_every_machine_at_once(self):
    a = self.y.cleanups()
    self.assertEqual(sorted(a), ["far", "local", "m2"])
    self.assertEqual({n: (x["state"], x["offline"], x["skipped"]) for n, x in a.items()},
                     {"far": ("none", "disconnected", None), "local": ("none", None, None), "m2": ("none", None, None)})

  def test_look_all_not_the_ones_not_connected(self):
    self.y._cleanup_set("far", state="found", items=[{"code": None, "dir": "snapshots/b1", "env": None}], looked=1)
    looked, real = [], type(self.y).orphans
    with mock.patch.object(type(self.y), "orphans", lambda y, n, *a, **kw: looked.append(n) or real(y, n, *a, **kw)):
      a = self.y.cleanup_look_all()
      self.assertIn("far is disconnected", a["far"]["skipped"])
      a = self.wait("local", "m2")
    self.assertEqual(sorted(looked), ["local", "m2"])
    self.assertEqual(a["far"]["state"], "found", "what was found before stays")
    self.assertEqual([i["dir"] for i in a["far"]["items"]], ["snapshots/b1"])
    self.assertEqual({i["dir"] for i in a["local"]["items"]}, {"snapshots/b4242", "snapshots/b7.tmp.Ab12Cd"})
    self.assertEqual([i["dir"] for i in a["m2"]["items"]], ["snapshots/b55"])
    self.assertIsNone(a["m2"]["skipped"])
    self.assertTrue(self.a.is_dir() and self.b.is_dir() and self.c.is_dir(), "only looked at")

  def test_named_ones_only(self):
    with self.assertRaises(ValueError):
      self.y.cleanup_look_all(["nope"])
    self.y.cleanup_look_all(["m2", "m2"])
    a = self.wait("m2")
    self.assertEqual({n: x["state"] for n, x in a.items()}, {"far": "none", "local": "none", "m2": "found"})

  def test_remove_refused_where_builds_are_queued(self):
    self.build_row("demo", "m2%a", "default", "queued")
    self.y.cleanup_look_all(["local", "m2"])
    a = self.wait("local", "m2")
    with self.assertRaisesRegex(ValueError, "Builds are queued or running on m2"):
      self.y.cleanup_remove("m2", a["m2"]["items"])
    self.y.cleanup_remove("local", [i for i in a["local"]["items"] if i["dir"] == "snapshots/b4242"])
    a = self.wait("local")
    self.assertEqual(a["local"]["state"], "removed")
    self.assertFalse(self.a.exists())
    self.assertTrue(self.b.is_dir() and self.c.is_dir())
    self.assertEqual(a["m2"]["state"], "found")

  # shipyard prune
  def prune(self, machine=None, all_=False, only=None, yes=False, tty=False, typed=""):
    args = argparse.Namespace(machine=machine, all=all_, only=only, yes=yes, days=30)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), mock.patch("sys.stdin") as stdin, mock.patch("builtins.input", return_value=typed) as asked:
      stdin.isatty.return_value = tty
      code = cmd_prune(self.y, args)
    return code, out.getvalue(), [c.args[0] for c in asked.call_args_list]

  def test_names(self):
    self.assertEqual(prune_name("bev", {"kind": "snapshot", "dir": "snapshots/b312", "code": None, "env": None}), "bev:b312")
    self.assertEqual(prune_name("bev", {"kind": "code", "code": "kronos", "dir": None, "variant": None, "env": None, "whole": True}), "bev:kronos")
    self.assertEqual(prune_name("bev", {"kind": "variant", "code": "kronos", "dir": "v12", "variant": "v12", "env": "gpu", "whole": False}),
                     "bev%gpu:kronos:v12")
    self.assertEqual(prune_name("bev", {"kind": "params", "code": "kronos", "dir": "v12/p-ab12", "variant": "v12[n=2]", "env": None, "whole": False}),
                     "bev:kronos:v12/p-ab12")

  def test_all_lists_and_removes_nothing_unnamed(self):
    code, out, asked = self.prune(all_=True)
    self.assertEqual(code, 1, "far was not looked at")
    self.assertRegex(out, r"far.*not looked at: not connected")
    for name in ("local:b4242", "local:b7.tmp.Ab12Cd", "m2:b55"):
      self.assertRegex(out, rf"(?m)^  {name} +snapshot of build")
    self.assertIn("Nothing removed: name what goes with --only", out)
    self.assertEqual(asked, [])
    self.assertTrue(self.a.is_dir() and self.b.is_dir() and self.c.is_dir())

  def test_refused(self):
    for kw, said in (({}, "Which machine?"), ({"machine": "local", "all_": True}, "Which machine?"),
                     ({"all_": True, "yes": True}, "only what --only names")):
      with self.subTest(kw=kw), self.assertRaisesRegex(ValueError, said):
        self.prune(**kw)
    with self.assertRaisesRegex(ValueError, "Not listed: local:b9"):
      self.prune(all_=True, only=["local:b4242", "local:b9"], yes=True)
    self.assertTrue(self.a.is_dir(), "nothing removed")

  def test_only_named_and_one_refused(self):
    self.build_row("demo", "m2%a", "default", "queued")
    code, out, _ = self.prune(all_=True, only=["local:b4242", "m2:b55"], yes=True)
    self.assertEqual(code, 1)
    self.assertIn("Removed 1 on local.", out)
    self.assertRegex(out, r"m2: nothing removed: Builds are queued or running on m2")
    self.assertFalse(self.a.exists())
    self.assertTrue(self.b.is_dir() and self.c.is_dir())

  def test_typed_at_the_question(self):
    code, out, asked = self.prune(all_=True, tty=True, typed="local:b7.tmp.Ab12Cd m2:b55")
    self.assertEqual(code, 1)  # (far)
    self.assertEqual(len(asked), 1)
    self.assertIn("Remove which?", asked[0])
    self.assertIn("Removed 1 on local.", out)
    self.assertIn("Removed 1 on m2.", out)
    self.assertFalse(self.c.exists() or self.b.exists())
    self.assertTrue(self.a.is_dir())
    code, out, asked = self.prune(all_=True, tty=True, typed="")
    self.assertIn("Nothing removed.", out)
    self.assertTrue(self.a.is_dir())

  def test_only_asks_without_yes(self):
    code, out, asked = self.prune("local", only=["local:b4242"], tty=True, typed="n")
    self.assertEqual((code, asked), (0, ["Remove local:b4242? [y/N] "]))
    self.assertIn("Nothing removed.", out)
    self.assertTrue(self.a.is_dir())
    code, out, asked = self.prune("local", only=["local:b4242"])
    self.assertIn("Nothing removed. (-y: without asking)", out)
    code, out, asked = self.prune("local", only=["local:b4242"], tty=True, typed="y")
    self.assertIn("Removed 1.", out)
    self.assertFalse(self.a.exists())
    self.assertTrue(self.c.is_dir(), "not named")
