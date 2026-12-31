"""The page's modules in node (no browser, no DOM): run_js('lib/names.js', "m.titleOf('machines', 'x')") imports the
module (static/js/<module>) as m, evaluates the expression (it may await) and gives back its value, through JSON.
Tests that use it are skipped without node, unless SHIPYARD_REQUIRE_NODE=1 (CI): need_node(case)."""

import json
import os
import shutil
import subprocess
import urllib.parse

from tests.support import SRC

JS = SRC / "shipyard" / "static" / "js"
# (node takes a .js file for CommonJS unless a package.json says otherwise; the page has none: its modules as ES
# modules, by a loader)
LOADER = "data:text/javascript," + urllib.parse.quote(
  "export async function resolve(s, c, next) { const r = await next(s, c); "
  f"return r.url.startsWith({json.dumps(JS.as_uri() + '/')}) ? {{...r, format: 'module'}} : r; }}")


def need_node(case):
  """Skips the test without node (fails instead with SHIPYARD_REQUIRE_NODE=1)."""
  if not shutil.which("node"):
    if os.environ.get("SHIPYARD_REQUIRE_NODE") == "1":
      case.fail("node is not installed (SHIPYARD_REQUIRE_NODE=1)")
    case.skipTest("node is not installed")


def run_js(module, expr):
  """The value of expr (JavaScript; m: the module's exports) as JSON gives it back."""
  url = (JS / module).as_uri()
  code = (f"import * as m from {json.dumps(url)};\n"
          f"const r = await (async () => ({expr}))();\n"
          "console.log(JSON.stringify(r === undefined ? null : r));\n")
  p = subprocess.run(["node", "--no-warnings", "--experimental-loader", LOADER, "--input-type=module", "-e", code],
                     capture_output=True, text=True, timeout=60)
  if p.returncode:
    raise AssertionError(f"node: {module}: {expr}\n{p.stderr}")
  return json.loads(p.stdout.strip().splitlines()[-1])
