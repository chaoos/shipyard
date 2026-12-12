"""Shipyard's tests: python -m unittest discover -s tests -t . (see tests/README.md)."""

import atexit
import os
import shutil
import tempfile

# Never the real home: whatever a test runs in this process (Path.home(), ~) lands in a directory of its own.
# (Playwright's browsers stay where they were installed.)
if not os.environ.get("SHIPYARD_TEST_HOME"):
  os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.expanduser("~/.cache/ms-playwright"))
  os.environ["SHIPYARD_TEST_HOME"] = os.environ["HOME"] = _home = tempfile.mkdtemp(prefix="shipyard-test-home-")
  atexit.register(shutil.rmtree, _home, True)
