"""The page's JavaScript parses (node --check), and the package imports."""

import importlib
import pkgutil
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.support import SRC

PAGE = SRC / "shipyard" / "shipyard.html"


class PageScriptTest(unittest.TestCase):
  @unittest.skipIf(not shutil.which("node"), "node is not installed")
  def test_script_parses(self):
    scripts = re.findall(r"<script>(.*?)</script>", PAGE.read_text(), re.S)
    self.assertTrue(scripts, "no <script> in shipyard.html")
    with tempfile.TemporaryDirectory() as d:
      js = Path(d) / "page.js"
      js.write_text("\n".join(scripts))
      r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
    self.assertEqual(r.returncode, 0, r.stderr)

  def test_modules_import(self):
    import shipyard
    for m in [m for m in pkgutil.walk_packages(shipyard.__path__, "shipyard.") if not m.name.endswith(".__main__")]:
      with self.subTest(module=m.name):
        importlib.import_module(m.name)


if __name__ == "__main__":
  unittest.main()
