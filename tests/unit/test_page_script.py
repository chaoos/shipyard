"""The page's JavaScript parses (node --check), and the package imports."""

import importlib
import pkgutil
import shutil
import subprocess
import unittest

from tests.support import SRC

PAGE = SRC / "shipyard" / "static" / "js" / "page.js"


class PageScriptTest(unittest.TestCase):
  @unittest.skipIf(not shutil.which("node"), "node is not installed")
  def test_script_parses(self):
    r = subprocess.run(["node", "--check", str(PAGE)], capture_output=True, text=True)
    self.assertEqual(r.returncode, 0, r.stderr)

  def test_modules_import(self):
    import shipyard
    for m in [m for m in pkgutil.walk_packages(shipyard.__path__, "shipyard.") if not m.name.endswith(".__main__")]:
      with self.subTest(module=m.name):
        importlib.import_module(m.name)


if __name__ == "__main__":
  unittest.main()
