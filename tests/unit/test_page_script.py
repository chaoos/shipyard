"""The page's JavaScript parses as ES modules (node --input-type=module --check), and the package imports."""

import importlib
import os
import pkgutil
import shutil
import subprocess
import unittest

from tests.support import SRC

JS = SRC / "shipyard" / "static" / "js"


class PageScriptTest(unittest.TestCase):
  def test_modules_parse(self):
    """Each static/js file as an ES module (from stdin: node --check alone reads a .js file as CommonJS); without
    node skipped, unless SHIPYARD_REQUIRE_NODE=1 (CI)."""
    if not shutil.which("node"):
      if os.environ.get("SHIPYARD_REQUIRE_NODE") == "1":
        self.fail("node is not installed (SHIPYARD_REQUIRE_NODE=1)")
      self.skipTest("node is not installed")
    files = sorted(JS.rglob("*.js"))
    self.assertTrue(files, f"no .js under {JS}")
    for p in files:
      with self.subTest(file=p.relative_to(JS).as_posix()):
        r = subprocess.run(["node", "--input-type=module", "--check"], input=p.read_text(encoding="utf-8"),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"{p.relative_to(JS)}:\n{r.stderr}")

  def test_modules_import(self):
    import shipyard
    for m in [m for m in pkgutil.walk_packages(shipyard.__path__, "shipyard.") if not m.name.endswith(".__main__")]:
      with self.subTest(module=m.name):
        importlib.import_module(m.name)


if __name__ == "__main__":
  unittest.main()
