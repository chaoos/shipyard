"""The API's errors: a 404's error is the whole sentence ('No build 12', no 'Not found: not found'); a FieldError's
400 says where (path, a JSON list; step); a Conflict is a 409 with conflict: true and what it sends along. The page's
api() throws them as an ApiError with status and data (status 0: no answer)."""

import json
import re
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from tests.e2e.base import PageTest, ServerTest, page_modules
from shipyard.common import FieldError
from shipyard.hub import BaseHandler, Conflict


def fetch(url, data=None):
  """(status, JSON) of a GET (data: a POST of it), also for an HTTP error."""
  req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(),
                               headers={"Content-Type": "application/json"}, method="GET" if data is None else "POST")
  try:
    with urllib.request.urlopen(req, timeout=60) as r:
      return r.status, json.loads(r.read())
  except urllib.error.HTTPError as e:
    return e.code, json.loads(e.read())


class ApiErrorsTest(ServerTest):

  def test_unknown_build_run_and_attempt(self):
    self.assertEqual(fetch(self.url + "/api/build/999999"), (404, {"error": "No build 999999"}))
    for part in ("log", "log.txt", "config_log", "diagnostics"):
      with self.subTest(part=part):
        self.assertEqual(fetch(f"{self.url}/api/build/999999/{part}"), (404, {"error": "No build 999999"}))
    self.assertEqual(fetch(self.url + "/api/build/999999/cancel", {}), (404, {"error": "No build 999999"}))
    self.assertEqual(fetch(self.url + "/api/run/999999"), (404, {"error": "No run 999999"}))
    self.assertEqual(fetch(self.url + "/api/attempt/999999"), (404, {"error": "No attempt 999999"}))
    for part in ("ls", "file?path=x"):
      with self.subTest(part=part):
        self.assertEqual(fetch(f"{self.url}/api/attempt/999999/{part}"), (404, {"error": "No attempt 999999"}))

  def test_unknown_address(self):
    status, body = fetch(self.url + "/api/nosuch")
    self.assertEqual(status, 404)
    self.assertTrue(body["error"].startswith("No such address"), body)
    self.assertIn("/api/nosuch", body["error"])
    status, body = fetch(self.url + "/api/nosuch", {})
    self.assertEqual((status, body["error"]), (404, "No such address: /api/nosuch"))

  def test_unknown_machine(self):
    status, body = fetch(self.url + "/api/config/machines/nosuch", {"form": {"root": "/x"}})
    self.assertEqual(status, 404)
    self.assertIn("machine nosuch", body["error"])
    self.assertNotIn("Not found", body["error"])
    self.assertEqual(fetch(self.url + "/api/history/machines/nosuch"), (404, {"error": "No machine nosuch"}))
    for part in ("cell", "stale"):  # (a cell deleted since)
      with self.subTest(part=part):
        status, body = fetch(f"{self.url}/api/{part}?code=nosuch&machine=local")
        self.assertEqual((status, body["error"][:16]), (404, "No code 'nosuch'"))

  def test_field_error_says_where(self):
    status, body = fetch(self.url + "/api/config/machines", {"form": {"root": "/x"}})  # (a new one: no title)
    self.assertEqual(status, 400)
    self.assertEqual((body["path"], body["step"]), (["title"], "machine"))
    self.assertIn("a title: the name shown", body["error"])
    status, body = fetch(self.url + "/api/config/machines", {"raw": "x = ["})  # (a plain ValueError: no path)
    self.assertEqual(status, 400)
    self.assertEqual(set(body), {"error"})
    status, body = fetch(self.url + "/api/config/machines", {"form": {"title": "x", "max_builds": "0"}})  # (a value of the form)
    self.assertEqual((status, body["path"], body["step"]), (400, ["max_builds"], "builds"))
    status, body = fetch(self.url + "/api/config-draft/machines", {"form": {"title": "x", "max_builds": "0"}})  # (the draft: said, no 400)
    self.assertEqual((status, [(e["path"], e["step"]) for e in body["errors"]]), (200, [(["max_builds"], "builds")]))


class StaleBaseTest(ServerTest):

  def test_save_with_a_stale_base_is_409(self):
    """Save of a machine, code or study the page opened before it changed (its base): 409, with conflict: true and the
    text now (current); nothing written."""
    f = self.sb.cfg_dir / "codes" / "demo.toml"
    was = f.read_text()
    status, body = fetch(self.url + "/api/config/codes/demo", {"raw": was + "# mine\n", "base": "0123456789abcdef"})
    self.assertEqual(status, 409)
    self.assertIs(body["conflict"], True)
    self.assertIn("changed since you opened it", body["error"])
    self.assertEqual(body["current"], fetch(self.url + "/api/config")[1]["codes"]["demo"]["raw"])
    self.assertEqual(f.read_text(), was)
    s = self.sb.studies / "demo" / "study.toml"
    was = s.read_text()
    for part, data in (("form", {"form": fetch(self.url + "/api/study/demo/form")[1]["form"]}), ("toml", {"raw": was})):
      with self.subTest(part=part):
        status, body = fetch(f"{self.url}/api/study/demo/{part}", {**data, "base": "0123456789abcdef"})
        self.assertEqual((status, body["conflict"], body["current"]), (409, True, was))
    self.assertEqual(s.read_text(), was)


class ConflictTest(unittest.TestCase):
  """Conflict and FieldError as dispatch answers them (no route raises a Conflict yet)."""

  @classmethod
  def setUpClass(cls):
    def conflict(h, arg):
      raise Conflict("Changed since: load it again", current={"n": 2})

    def field(h, arg):
      raise FieldError("Runs at once: a number", ("envs", "a.b", 0, "run_parallel"), "run")

    class Handler(BaseHandler):
      ROUTES = [("POST", r"/conflict", conflict), ("POST", r"/field", field)]

    cls.server = s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    s.hub, s.public, s.allowed_hosts, s.token, s.cookie = None, False, (), None, "shipyard_test"
    threading.Thread(target=s.serve_forever, daemon=True).start()
    cls.url = f"http://127.0.0.1:{s.server_address[1]}"

  @classmethod
  def tearDownClass(cls):
    cls.server.shutdown()
    cls.server.server_close()

  def test_conflict_is_409(self):
    self.assertEqual(fetch(self.url + "/conflict", {}),
                     (409, {"error": "Changed since: load it again", "conflict": True, "current": {"n": 2}}))

  def test_field_error_path_is_a_list(self):
    self.assertEqual(fetch(self.url + "/field", {}),
                     (400, {"error": "Runs at once: a number", "path": ["envs", "a.b", 0, "run_parallel"], "step": "run"}))
    self.assertIsInstance(FieldError("x"), ValueError)
    self.assertEqual((FieldError("x").path, FieldError("x").step), (None, None))


class ApiErrorPageTest(PageTest):
  study = False

  def test_api_throws_status_and_data(self):
    pg = self.open("#/")
    page_modules(pg)
    r = pg.evaluate("""async () => {
      const out = {}, api = shipyard.api, ApiError = shipyard.ApiError;
      try { await api('/api/build/999999'); } catch (e) { out.miss = [e instanceof ApiError, e instanceof Error, e.status, e.message, e.data]; }
      try { await api('/api/config/machines', {form: {root: '/x', title: 'local'}}); } catch (e) { out.field = [e.status, e.data.path, e.data.step]; }
      try { await api('http://127.0.0.1:9/api/state'); } catch (e) { out.none = [e instanceof ApiError, e.status, e.message]; }
      const ac = new AbortController(); ac.abort();
      try { await api('/api/state', undefined, {signal: ac.signal}); } catch (e) { out.abort = [e.name, e instanceof ApiError]; }
      out.ok = 'config_path' in await api('/api/state');
      return out; }""")
    self.assertEqual(r["miss"], [True, True, 404, "No build 999999", {"error": "No build 999999"}])
    self.assertEqual(r["field"], [400, ["title"], "machine"])
    self.assertEqual(r["none"], [True, 0, "No answer from shipyard serve"])
    self.assertEqual(r["abort"], ["AbortError", False])
    self.assertTrue(r["ok"])
    # (the failed requests, logged by the browser, are the ones asked for: nothing else)
    pg.errors[:] = [e for e in pg.errors if not re.match(r"console: Failed to load resource: (.*\b(400|404)\b|net::ERR_UNSAFE_PORT)", e)]

  def test_no_answer_banner(self):
    """No answer: the connection's banner says so once ('No answer from shipyard serve', not '… — is shipyard serve
    running?'); the Builds banner not."""
    pg = self.open("#/")
    page_modules(pg)
    pg.route("**/api/state*", lambda r: r.abort())
    pg.evaluate("shipyard.refresh()")
    self.assertEqual(pg.locator("#conn-banner").inner_text().strip(), "No answer from shipyard serve: trying again… Retry now")
    self.assertEqual(pg.locator("#banner").inner_text().strip(), "")
    pg.unroute("**/api/state*")
    pg.errors[:] = [e for e in pg.errors if "net::ERR_FAILED" not in e]


if __name__ == "__main__":
  unittest.main()
