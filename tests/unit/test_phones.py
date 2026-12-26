"""A phone signed in by a QR code (phones.py, web_phones.py, cli/phone.py): the address Tailscale passes the server on by, never one
open to the internet; a code good once and for a time; a key per phone, removed at once; what an unknown name, an old code, a
page elsewhere gets."""

import contextlib
import http.client
import json
import re
import socket
import sqlite3
import subprocess
import threading
import time
import unittest
from unittest import mock

from tests.support import Sandbox
from shipyard import phones
from shipyard.cli import phone as cli_phone
from shipyard.hub import NotFound
from shipyard.phones import Phones, device_name, served

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
NAME = "shipyard.tail0000ff.ts.net"


def web(at, to, https=True, **more):
  p = at.rpartition(":")[2]
  return {"TCP": {p: {"HTTPS": True} if https else {"HTTP": True}}, "Web": {at: {"Handlers": {"/": {"Proxy": to}}}}, **more}


SERVICE = {"Services": {"svc:shipyard": web(f"{NAME}:443", "http://127.0.0.1:{PORT}")}}


class ServedTest(unittest.TestCase):
  """What `tailscale serve status --json` says → the addresses of this server."""

  def test_addresses(self):
    here = "http://127.0.0.1:8766"
    for said, want in [
        ({}, ([], [])),
        (web("pc.t.ts.net:443", here), (["https://pc.t.ts.net"], [])),
        (web("pc.t.ts.net:8443", "http://localhost:8766/"), (["https://pc.t.ts.net:8443"], [])),
        (web("pc:80", here, https=False), (["http://pc"], [])),
        (web("pc.t.ts.net:443", "http://127.0.0.1:87660"), ([], [])),
        (web("pc.t.ts.net:443", "http://10.0.0.1:8766"), ([], [])),
        (web("pc.t.ts.net:443", "http://127.0.0.1:x"), ([], [])),
        (web("pc.t.ts.net:443", here + "/other"), ([], [])),
        ({"Web": {"pc.t.ts.net:443": {"Handlers": {"/ship": {"Proxy": here}}}}}, ([], [])),
        ({"Web": {"pc.t.ts.net:443": {"Handlers": {"/": {"Text": "hi"}}}}}, ([], [])),
        ({"Services": {"svc:s": web("s.t.ts.net:443", here)}, **web("pc.t.ts.net:443", here)}, (["https://s.t.ts.net", "https://pc.t.ts.net"], [])),
        ({"Foreground": {"1f": web("pc.t.ts.net:443", here)}}, (["https://pc.t.ts.net"], [])),
        (web("pc.t.ts.net:443", here, AllowFunnel={"pc.t.ts.net:443": True}), ([], {"https://pc.t.ts.net": True})),
        (web("pc.t.ts.net:443", here, AllowFunnel={"pc.t.ts.net:443": False}), (["https://pc.t.ts.net"], [])),
        ({"Foreground": {"1f": web("pc.t.ts.net:443", here, AllowFunnel={"pc.t.ts.net:443": True})}}, ([], {"https://pc.t.ts.net": True})),
        ({"TCP": {"443": {"HTTPS": True}, "8443": {"HTTPS": True}}, "AllowFunnel": {"pc.t.ts.net:8443": True},  # (by a path, beside a private one)
          "Web": {"pc.t.ts.net:443": {"Handlers": {"/": {"Proxy": here}}}, "pc.t.ts.net:8443": {"Handlers": {"/ship": {"Proxy": here}}}}},
         (["https://pc.t.ts.net"], {"https://pc.t.ts.net:8443": False})),
        ({**web("pc.t.ts.net:443", here), "TCP": {"443": {"HTTPS": True}, "8443": {"TCPForward": "127.0.0.1:8766", "TerminateTLS": "pc.t.ts.net"}},
          "AllowFunnel": {"pc.t.ts.net:8443": True}}, (["https://pc.t.ts.net"], {"https://pc.t.ts.net:8443": False})),
        (web("pc.t.ts.net:443", "http://127.0.0.1:1", AllowFunnel={"pc.t.ts.net:443": True}), ([], []))]:  # (another program's)
      with self.subTest(said=said):
        self.assertEqual(served(said, 8766)[:2], (want[0], want[1] or {}))

  def test_command_on_a_free_port(self):
    for said, want in [({}, "tailscale serve --bg 8766"), (web("pc.t.ts.net:443", "http://127.0.0.1:1"), "tailscale serve --bg --https=8443 8766"),
                       ({"Foreground": {"1f": {"TCP": {"443": {}, "8443": {}}}}}, "tailscale serve --bg --https=10000 8766"),
                       ({"Services": {"svc:s": web("s.t.ts.net:443", "http://127.0.0.1:1")}}, "tailscale serve --bg 8766")]:  # (a Service has a name of its own)
      self.assertEqual(phones.serve_command(8766, served(said, 8766)[2]), want)

  def test_device_name(self):
    for agent, want in [(IPHONE, "iPhone, Safari"), ("", "Unknown device"),
                        ("Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36", "Android phone, Chrome"),
                        ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605 (KHTML, like Gecko) FxiOS/131 Mobile/15E148 Safari/605", "iPhone, Firefox")]:
      self.assertEqual(device_name(agent), want)
    ipad = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15"
    self.assertEqual((device_name(ipad, True), device_name(ipad)), ("iPad, Safari", "Mac, Safari"))


class PhonesCase(unittest.TestCase):
  def setUp(self):
    self.sb = Sandbox(study=False)
    self.addCleanup(self.sb.close)
    stack = contextlib.ExitStack()
    stack.enter_context(self.sb.patched_env())
    self.addCleanup(stack.close)
    self.y = self.sb.yard()
    self.addCleanup(self.y.db.close)
    self.p = Phones(self.y, 8766)


def sign_in(p, code=None, had=None):
  """A phone let in: it asks, its number is typed, it fetches its key."""
  w = p.ask_in(code, IPHONE, had)
  p.let_in(w["number"])
  return p.fetch(w["secret"])[1]


class CodesTest(PhonesCase):
  def test_once(self):
    c = self.p.new_code()
    self.assertEqual(self.p.code_state(c["id"]), {"state": "waiting"})
    w = self.p.ask_in(c["code"], IPHONE)
    self.assertRegex(w["number"], r"^\d{4}$")
    self.assertEqual(self.p.code_state(c["id"]), {"state": "waiting", "scanned": "iPhone, Safari"})
    self.assertEqual((self.p.fetch(w["secret"]), self.p.listed()), (("waiting", None), []))  # (scanned alone: nobody is in)
    with self.assertRaisesRegex(ValueError, "used already"):
      self.p.ask_in(c["code"], IPHONE)
    self.assertEqual(self.p.let_in(w["number"]), "iPhone, Safari")
    state, key = self.p.fetch(w["secret"])
    self.assertEqual((state, self.p.who(key)["name"]), ("in", "iPhone, Safari"))
    self.assertEqual(self.p.fetch(w["secret"]), ("in", key))  # (its answer lost: again)
    self.assertEqual(self.p.code_state(c["id"]), {"state": "used", "phone": "iPhone, Safari"})
    self.assertEqual((len(self.p.listed()), self.p.waiting()), (1, []))

  def test_once_of_many_at_once(self):
    code, got, go = self.p.new_code()["code"], [], threading.Barrier(8)

    def one():
      go.wait()
      with contextlib.suppress(ValueError):
        got.append(self.p.ask_in(code, IPHONE))
    ts = [threading.Thread(target=one) for _ in range(8)]
    [t.start() for t in ts], [t.join() for t in ts]
    self.assertEqual((len(got), len(self.p.waiting())), (1, 1))

  def test_typed_twice_at_once(self):
    number, got, go = self.p.ask_in(None, IPHONE)["number"], [], threading.Barrier(8)

    def one():
      go.wait()
      with contextlib.suppress(ValueError):
        got.append(self.p.let_in(number))
    ts = [threading.Thread(target=one) for _ in range(8)]
    [t.start() for t in ts], [t.join() for t in ts]
    self.assertEqual((got, len(self.p.listed())), (["iPhone, Safari"], 1))

  def test_its_time(self):
    with mock.patch.object(phones, "CODE_FOR", 0):
      c = self.p.new_code()
      self.assertEqual(self.p.code_state(c["id"]), {"state": "gone"})
      with self.assertRaisesRegex(ValueError, "too old"):
        self.p.ask_in(c["code"], IPHONE)
    for wrong in ("", "x", c["id"]):
      with self.assertRaises(ValueError):
        self.p.ask_in(wrong, IPHONE)
    self.assertEqual((self.p.listed(), self.p.waiting()), ([], []))

  def test_a_number_s_time(self):
    c = self.p.new_code()
    w = self.p.ask_in(c["code"], IPHONE)
    with mock.patch.object(phones.time, "monotonic", return_value=phones.time.monotonic() + phones.CODE_FOR + 1):
      self.assertEqual((self.p.fetch(w["secret"]), self.p.waiting(), self.p.code_state(c["id"])["state"]), (("gone", None), [], "gone"))
      with self.assertRaisesRegex(ValueError, "No phone waits"):
        self.p.let_in(w["number"])
    self.assertEqual(self.p.listed(), [])

  def test_who_looked_over_the_shoulder(self):
    """Another phone scans the code first: the user's gets no number of it; the other one is never in, whatever it asks."""
    c = self.p.new_code()
    other = self.p.ask_in(c["code"], IPHONE)
    with self.assertRaisesRegex(ValueError, "used already"):
      self.p.ask_in(c["code"], IPHONE)
    mine = self.p.ask_in(self.p.new_code()["code"], IPHONE)
    self.assertNotEqual(mine["number"], other["number"])
    self.p.let_in(mine["number"])
    self.assertEqual((self.p.fetch(other["secret"]), self.p.fetch(mine["secret"])[0], len(self.p.listed())), (("waiting", None), "in", 1))
    for no in ("", "x", other["number"], mine["number"], c["code"]):
      self.assertEqual(self.p.fetch(no), ("gone", None))

  def test_wrong_numbers(self):
    """Three wrong ones: all that wait begin again; one that comes after them has its three."""
    c = self.p.new_code()
    a, b = self.p.ask_in(c["code"], IPHONE), self.p.ask_in(None, IPHONE)
    wrong = next(n for n in ("0000", "1111", "2222") if n not in (a["number"], b["number"]))
    for left in ("2 tries", "1 try"):
      with self.assertRaisesRegex(ValueError, left):
        self.p.let_in(wrong)
    with self.assertRaisesRegex(ValueError, "begin again"):
      self.p.let_in("")
    for w in (a, b):
      self.assertEqual(self.p.fetch(w["secret"]), ("wrong", None))
      with self.assertRaisesRegex(ValueError, "No phone waits"):
        self.p.let_in(w["number"])
    self.assertEqual((self.p.code_state(c["id"])["state"], self.p.listed()), ("wrong", []))
    n = self.p.ask_in(None, IPHONE)["number"]
    self.assertEqual(self.p.let_in(f" {n[:2]} {n[2:]} "), "iPhone, Safari")

  def test_without_a_code(self):
    """So many at once; one whose page is closed makes room; those by a code are not counted."""
    ws = [self.p.ask_in(None, IPHONE) for _ in range(phones.BARE_MOST)]
    self.assertEqual(len({w["number"] for w in ws}), phones.BARE_MOST)
    with self.assertRaisesRegex(ValueError, "Too many"):
      self.p.ask_in(None, IPHONE)
    self.p.ask_in(self.p.new_code()["code"], IPHONE)
    now = phones.time.monotonic()
    with mock.patch.object(phones.time, "monotonic", return_value=now + 20):
      for w in ws[1:]:
        self.p.fetch(w["secret"])
      self.p.ask_in(None, IPHONE)
      self.assertEqual([self.p.fetch(w["secret"])[0] for w in ws], ["gone", *["waiting"] * (len(ws) - 1)])

  def test_not_written(self):
    """The database busy as the number is typed: said, and the same number is taken the next time."""
    w = self.p.ask_in(None, IPHONE)
    with mock.patch.object(self.y, "x", side_effect=sqlite3.OperationalError("database is locked")), self.assertRaises(sqlite3.Error):
      self.p.let_in(w["number"])
    self.assertEqual(self.p.fetch(w["secret"]), ("waiting", None))
    self.p.let_in(w["number"])
    self.assertEqual(self.p.fetch(w["secret"])[0], "in")

  def test_removed_before_it_fetched(self):
    w = self.p.ask_in(None, IPHONE)
    self.p.let_in(w["number"])
    self.p.remove(self.p.listed()[0]["id"])
    self.assertEqual(self.p.fetch(w["secret"]), ("gone", None))

  def test_a_new_code_leaves_the_last(self):
    a, b = self.p.new_code(), self.p.new_code()
    self.assertNotEqual(sign_in(self.p, a["code"]), sign_in(self.p, b["code"]))

  def test_again_the_same_phone(self):
    """A phone signed in is let in again: the same phone, its key as it was, whether it fetches it or not; one removed: a new one."""
    old = sign_in(self.p, self.p.new_code()["code"])
    w = self.p.ask_in(None, IPHONE, old)
    self.p.let_in(w["number"])
    self.assertTrue(self.p.who(old))
    self.assertEqual((self.p.fetch(w["secret"]), len(self.p.listed())), (("in", old), 1))
    self.p.remove(self.p.who(old)["id"])
    new = sign_in(self.p, None, old)
    self.assertEqual((self.p.who(old), self.p.who(new)["name"], len(self.p.listed())), (None, "iPhone, Safari", 1))

  def test_typed_at_the_last_moment(self):
    """The database is waited for past the end of its time: in all the same, on both sides."""
    c = self.p.new_code()
    w, x, seen = self.p.ask_in(c["code"], IPHONE), self.y.x, []

    def slow(*a):
      with mock.patch.object(phones.time, "monotonic", return_value=phones.time.monotonic() + phones.CODE_FOR + 1):
        seen.extend((self.p.fetch(w["secret"])[0], self.p.code_state(c["id"])["state"]))
      return x(*a)
    with mock.patch.object(self.y, "x", slow):
      self.p.let_in(w["number"])
    self.assertEqual((seen, self.p.fetch(w["secret"])[0]), (["waiting", "waiting"], "in"))


class KeysTest(PhonesCase):
  def key(self):
    return sign_in(self.p, self.p.new_code()["code"])

  def test_only_its_hash_is_kept(self):
    key = self.key()
    self.assertNotIn(key, json.dumps(self.y.q("SELECT * FROM phones")))
    self.assertIsNone(self.p.who(self.y.q("SELECT key FROM phones")[0]["key"]))

  def test_none(self):
    self.key()
    for k in ("", None, "x", "x" * 43, "' OR 1=1"):
      self.assertIsNone(self.p.who(k))

  def test_remove(self):
    a, b = self.key(), self.key()
    self.assertEqual(self.p.remove(self.p.who(a)["id"]), "iPhone, Safari")
    self.assertIsNone(self.p.who(a))
    self.assertTrue(self.p.who(b))
    with self.assertRaises(NotFound):
      self.p.remove(99)

  def test_removed_with_its_codes(self):
    """A code a phone asked for is none once it is removed; another's stays."""
    pid = self.p.who(self.key())["id"]
    its, other = self.p.new_code(pid), self.p.new_code()
    self.p.remove(pid)
    with self.assertRaises(ValueError):
      self.p.ask_in(its["code"], IPHONE)
    self.p.ask_in(other["code"], IPHONE)

  def test_seen_cannot_be_written(self):
    """No room, or another process writes: the phone is let in, it is not tried with each request, nothing is left open."""
    key, tried = self.key(), []
    self.y.x("UPDATE phones SET seen=0")

    class Db:  # (the database, that cannot be written)
      def __getattr__(s, k):
        return getattr(db, k)

      def execute(s, sql, args=()):
        r = db.execute(sql, args)
        if sql.startswith("UPDATE"):
          tried.append(sql)
          raise sqlite3.OperationalError("disk I/O error")
        return r
    db, self.y.db = self.y.db, Db()
    try:
      self.assertTrue(self.p.who(key) and self.p.who(key))
    finally:
      self.y.db = db
    self.assertEqual((len(tried), db.in_transaction, self.p.listed()[0]["seen"]), (1, False, 0))

  def test_no_transaction_left_open(self):
    """A value the database cannot take: said, and the next write goes on."""
    self.key()
    for v in ("\ud83d", 1 << 70):
      with self.assertRaises((UnicodeError, OverflowError)):
        self.y.x("UPDATE phones SET name=?", (v,))
      self.assertFalse(self.y.db.in_transaction)

  def test_after_years(self):
    """No end but Remove."""
    key = self.key()
    self.y.x("UPDATE phones SET at=at-?, seen=seen-?", (3e8, 3e8))
    self.assertTrue(self.p.who(key))
    self.assertEqual(len(self.p.listed()), 1)
    self.p.remove(self.p.who(key)["id"])
    self.assertIsNone(self.p.who(key))

  def test_seen(self):
    key = self.key()
    seen = lambda: self.p.listed()[0]["seen"]
    self.p.who(key)
    self.y.x("UPDATE phones SET seen=seen-60")
    was = seen()
    self.p.who(key)
    self.assertEqual(seen(), was)  # (a minute ago: not written again)
    self.y.x("UPDATE phones SET seen=seen-?", (phones.SEEN_EVERY,))
    self.p.who(key)
    self.assertGreater(seen(), was)

  def test_waits_for_no_submit(self):
    """Another thread has the lock (a Submit): a phone's request is let in all the same."""
    key, done, out = self.key(), threading.Event(), []
    self.y.x("UPDATE phones SET seen=0")
    with self.y.lock:
      t = threading.Thread(target=lambda: (out.append(self.p.who(key)), done.set()), daemon=True)
      t.start()
      self.assertTrue(done.wait(10))
    self.assertTrue(out[0])


class AddressTest(PhonesCase):
  def test_reasons(self):
    here = web("pc.t.ts.net:443", "http://127.0.0.1:8766")
    for says, code, why, command in [
        ("{}", 0, "does not pass shipyard on", "tailscale serve --bg 8766"),
        (json.dumps({**here, "AllowFunnel": {"pc.t.ts.net:443": True}}), 0, "whole internet", "tailscale funnel --https=443 off"),
        ("Logged out.", 1, "Logged out", "tailscale up"), ("no json", 0, "not understood", None), ("[1]", 0, "not understood", None)]:
      with self.subTest(says=says):
        self.sb.tailscale(says, code)
        with mock.patch.dict("os.environ", {"PATH": self.sb.env()["PATH"]}), self.assertRaisesRegex(phones.NoAddress, why) as e:
          self.p.address()
        self.assertTrue((e.exception.command or "").startswith(command) if command else e.exception.command is None)
        self.assertFalse(self.p.takes("pc.t.ts.net"))

  def test_no_answer_once(self):
    """Tailscale does not answer for once: the names it said last are taken still; no code, but why."""
    says = self.sb.tailscale(json.dumps(web("pc.t.ts.net:443", "http://127.0.0.1:8766")))
    with mock.patch.dict("os.environ", {"PATH": self.sb.env()["PATH"]}), mock.patch.object(phones, "LOOK_AGAIN", -1):
      self.assertTrue(self.p.takes("pc.t.ts.net"))
      self.sb.tailscale("busy", 1)
      self.assertTrue(self.p.takes("pc.t.ts.net"))
      with self.assertRaisesRegex(phones.NoAddress, "busy"):
        self.p.address()
      says.write_text("{}")
      self.sb.tailscale("{}")
      self.assertFalse(self.p.takes("pc.t.ts.net"))

  def test_not_installed(self):
    with mock.patch.dict("os.environ", {"PATH": "/nowhere"}), self.assertRaisesRegex(phones.NoAddress, "not installed"):
      self.p.address()

  def test_open_to_the_internet_later(self):
    """A name taken, then opened to the internet: no longer taken, once Tailscale was asked again."""
    here = web("pc.t.ts.net:443", "http://127.0.0.1:8766")
    says = self.sb.tailscale(json.dumps(here))
    with mock.patch.dict("os.environ", {"PATH": self.sb.env()["PATH"]}):
      self.assertEqual(self.p.address(), "https://pc.t.ts.net")
      self.assertTrue(self.p.takes("pc.t.ts.net"))
      self.assertFalse(self.p.takes("evil.example"))
      says.write_text(json.dumps({**here, "AllowFunnel": {"pc.t.ts.net:443": True}}))
      with mock.patch.object(phones, "LOOK_AGAIN", -1):
        self.assertFalse(self.p.takes("pc.t.ts.net"))


class ServerTest(unittest.TestCase):
  """The routes, of a server with a token behind (a fake) Tailscale; shipyard phone."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    cls.addClassCleanup(cls.sb.close)
    cls.sb.tailscale(json.dumps(SERVICE))
    url = cls.enterClassContext(cls.sb.server(token=True))
    cls.port = int(url.rpartition(":")[2])
    cls.token = (cls.sb.state / "token").read_text().strip()

  def ask(self, method, path, body=None, cookie=None, host=NAME, **headers):
    """(status, headers, its JSON or text)"""
    c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
    try:
      h = {"Host": host, **({"Content-Type": "application/json"} if body is not None else {}), **({"Cookie": f"shipyard_{self.port}={cookie}"} if cookie else {}),
           **{k.replace("_", "-"): v for k, v in headers.items()}}
      c.request(method, path, None if body is None else json.dumps(body), h)
      r = c.getresponse()
      data = r.read().decode()
      return r.status, r.headers, json.loads(data) if r.headers.get_content_type() == "application/json" else data
    finally:
      c.close()

  def code(self):
    return self.ask("POST", "/api/phone/code", {}, self.token)[2]

  def sign_in(self, **headers):
    st, h, w = self.ask("POST", "/api/phone/in", {"code": self.code()["url"].partition("#")[2]}, User_Agent=IPHONE)
    self.assertEqual((st, h["Set-Cookie"]), (200, None))
    st, h, a = self.ask("POST", "/api/phone/wait", {"secret": w["secret"]})
    self.assertEqual((st, h["Set-Cookie"], a), (200, None, {"state": "waiting"}))
    self.assertIn({"name": "iPhone, Safari"}, self.ask("GET", "/api/phones", cookie=self.token)[2]["waiting"])
    self.assertEqual(self.ask("POST", "/api/phone/number", {"number": w["number"]}, self.token)[2], {"name": "iPhone, Safari"})
    st, h, a = self.ask("POST", "/api/phone/wait", {"secret": w["secret"]}, **headers)
    self.assertEqual((st, a), (200, {"state": "in"}))
    return re.match(rf"shipyard_{self.port}=([\w-]+);", h["Set-Cookie"])[1], h["Set-Cookie"]

  def test_the_way_in(self):
    c = self.code()
    self.assertRegex(c["url"], rf"^https://{re.escape(NAME)}/phone#[\w-]{{22}}$")
    self.assertTrue(c["svg"].startswith("<svg "))
    self.assertNotIn(self.token, json.dumps(c))
    st, h, page = self.ask("GET", "/phone")
    self.assertEqual((st, h["Cache-Control"]), (200, "no-store"))
    self.assertIn("Open shipyard on this phone?", page)
    self.assertEqual(self.ask("GET", f"/api/phones?code={c['id']}", cookie=self.token)[2]["code"], {"state": "waiting"})  # (the page alone uses nothing up)
    key, cookie = self.sign_in(X_Forwarded_Proto="https")
    self.assertNotEqual(key, self.token)
    for part in ("HttpOnly", "SameSite=Strict", "Secure"):
      self.assertIn(part, cookie)
    self.assertNotIn("Secure", self.sign_in()[1])  # (plain http: the browser would not keep it)
    self.assertEqual(self.ask("GET", "/api/state", cookie=key)[0], 200)
    self.assertIn(f"Max-Age={phones.COOKIE_FOR}", cookie)
    for etag in ({}, {"If_None_Match": "*"}):  # (opened again: its cookie anew, the same key; not the token's)
      st, h, _ = self.ask("GET", "/", cookie=key, X_Forwarded_Proto="https", **etag)
      self.assertEqual((st, h["Set-Cookie"]), (200, cookie))
    self.assertIsNone(self.ask("GET", "/", cookie=self.token)[1]["Set-Cookie"])
    mine = [p for p in self.ask("GET", "/api/phones", cookie=key)[2]["phones"] if p["here"]]
    self.assertEqual([p["name"] for p in mine], ["iPhone, Safari"])
    self.assertEqual(self.ask("POST", f"/api/phone/{mine[0]['id']}/remove", {}, self.token)[2], {"name": "iPhone, Safari"})
    self.assertEqual(self.ask("GET", "/api/state", cookie=key)[0], 401)
    self.assertEqual(self.ask("POST", "/api/build", {"builds": []}, key)[0], 401)
    self.assertIn('name="token"', self.ask("GET", "/", cookie=key)[2])

  def test_no_way_in(self):
    self.assertEqual(self.ask("POST", "/api/phone/in", {"code": "x" * 22})[0], 400)
    self.assertEqual(self.ask("POST", "/api/phone/in", {"code": ""})[0], 400)
    self.assertEqual(self.ask("POST", "/api/phone/in", {"code": None})[0], 400)
    for no in ({}, {"secret": "x"}, {"secret": None}, {"number": "0000"}):
      self.assertEqual(self.ask("POST", "/api/phone/wait", no)[::2], (200, {"state": "gone"}))
    self.assertEqual(self.ask("POST", "/api/phone/in", {"code": "x" * 5000})[0], 400)
    for t in ("text/plain", "text/plain; x=application/json", "application/jsonp"):  # (a page elsewhere can send that)
      self.assertEqual(self.ask("POST", "/api/phone/in", {"code": "x"}, Content_Type=t)[0], 415, t)
    for odd in ([1], 1, "x"):
      self.assertEqual(self.ask("POST", "/api/phone/in", odd)[0], 400, odd)
    self.assertEqual(self.ask("GET", f"/?token={self.sign_in()[0]}")[0], 401)  # (a phone's key is no token)
    for method, path in (("POST", "/api/phone/code"), ("POST", "/api/phone/number"), ("GET", "/api/phones"), ("POST", "/api/phone/1/remove")):
      self.assertEqual(self.ask(method, path, {} if method == "POST" else None)[0], 401, path)

  def test_no_page_elsewhere(self):
    """A page of another name in the tailnet, of another port here (the same site: the cookie comes with it): no command of its."""
    key = self.sign_in()[0]
    for t in ("text/plain; x=application/json", "application/x-www-form-urlencoded"):
      self.assertEqual(self.ask("POST", "/api/phone/code", {}, key, Content_Type=t)[0], 415)
    for site, want in (("same-site", 415), ("cross-site", 415), ("same-origin", 200), ("none", 200)):
      self.assertEqual(self.ask("POST", "/api/phone/code", {}, key, Sec_Fetch_Site=site)[0], want, site)

  def test_from_the_internet(self):
    """What Tailscale's Funnel brings is refused, whatever name it gives."""
    for host in (NAME, "localhost", "127.0.0.1"):
      self.assertEqual(self.ask("GET", "/", host=host, Tailscale_Funnel_Request="?1")[0], 403, host)

  def test_names(self):
    self.assertEqual(self.ask("GET", "/phone")[0], 200)
    self.assertEqual(self.ask("GET", "/phone", host="evil.example")[0], 403)
    self.assertEqual(self.ask("GET", "/phone", host=f"{NAME}.evil.example")[0], 403)
    self.assertEqual(self.ask("GET", "/phone", host=f"localhost:{self.port}")[0], 200)

  def test_events_end_with_it(self):
    """A phone removed while it listens: told nothing more."""
    key = self.sign_in()[0]
    pid = next(p["id"] for p in self.ask("GET", "/api/phones", cookie=key)[2]["phones"] if p["here"])
    c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
    self.addCleanup(c.close)
    c.request("GET", "/api/events", headers={"Host": NAME, "Cookie": f"shipyard_{self.port}={key}"})
    r = c.getresponse()
    self.assertTrue(r.readline().startswith(b"data:"))
    self.ask("POST", f"/api/phone/{pid}/remove", {}, self.token)
    r.read()  # (its end; one that goes on: a timeout)

  def test_cli(self):
    key = self.sign_in()[0]
    pid = next(p["id"] for p in self.ask("GET", "/api/phones", cookie=key)[2]["phones"] if p["here"])
    self.assertRegex(self.sb.cli("phone", "-p", self.port, "--list").stdout, rf"(?m)^ *{pid}  iPhone, Safari +signed in \d+s ago")
    self.assertEqual(self.sb.cli("phone", "-p", self.port, "--remove", pid).stdout, "Signed out: iPhone, Safari\n")
    self.assertEqual(self.ask("GET", "/api/state", cookie=key)[0], 401)
    r = self.sb.cli("phone", "-p", self.port, "--remove", pid, check=False)
    self.assertEqual((r.returncode, "removed already" in r.stderr), (2, True))
    r = self.sb.cli("phone", "-p", 1, check=False)
    self.assertEqual((r.returncode, "No shipyard serve answers on port 1" in r.stderr), (2, True))

  def test_cli_no_proxy(self):
    """The token goes to no $http_proxy; a port that speaks no HTTP: said so."""
    s = socket.create_server(("127.0.0.1", 0))
    self.addCleanup(s.close)
    got = []

    def answer():
      with contextlib.suppress(OSError):
        while True:
          c = s.accept()[0]
          got.append(c.recv(4096))
          c.sendall(b"SSH-2.0-OpenSSH_9.6\r\n")
          c.close()
    threading.Thread(target=answer, daemon=True).start()
    port = s.getsockname()[1]
    self.sb.cli("phone", "-p", self.port, "--list", http_proxy=f"http://127.0.0.1:{port}", no_proxy="", NO_PROXY="")
    self.assertEqual(got, [])
    r = self.sb.cli("phone", "-p", port, check=False)
    self.assertEqual((r.returncode, "No shipyard serve answers" in r.stderr), (2, True))

  def scanned(self, **kw):
    """shipyard phone, its code scanned: the process, what the phone was told."""
    p = subprocess.Popen(self.sb.argv("phone", "-p", self.port), env=self.sb.env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
    self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
    m = next(m for line in p.stdout if (m := re.match(rf"https://{re.escape(NAME)}/phone#([\w-]+)$", line.strip())))
    return p, self.ask("POST", "/api/phone/in", {"code": m[1]}, User_Agent=IPHONE)[2]

  def test_cli_typed_in_the_page(self):
    """The number typed in the page while the command asks for it, or where it has nobody to ask: it sees that, and ends."""
    for stdin in (subprocess.PIPE, subprocess.DEVNULL):
      with self.subTest(stdin=stdin):
        p, w = self.scanned(stdin=stdin)
        if stdin == subprocess.PIPE:
          self.addCleanup(p.stdin.close)
        time.sleep(1.5)
        self.assertIsNone(p.poll())
        self.ask("POST", "/api/phone/number", {"number": w["number"]}, self.token)
        self.assertEqual(p.wait(10), 0)
        out = p.stdout.read()
        self.assertIn("Signed in: iPhone, Safari", out)
        self.assertEqual("is to be typed in shipyard, under Open on a phone" in out, stdin == subprocess.DEVNULL, out)

  def test_cli_a_server_of_before(self):
    """One that asks for no number: who signed in by the code."""
    says = iter([{"code": {"state": "waiting"}}, {"code": {"state": "used", "phone": "iPhone, Safari"}}])
    with mock.patch.object(cli_phone, "ask", lambda *a: next(says)), mock.patch("builtins.print") as said:
      self.assertEqual(cli_phone.wait_for(None, 1, "x"), 0)
    said.assert_called_once_with("Signed in: iPhone, Safari")

  def test_cli_code(self):
    """shipyard phone: the code, the number asked for (a wrong one: again), then who signed in."""
    p, w = self.scanned(stdin=subprocess.PIPE)
    out = p.communicate(f"{(int(w['number']) + 1) % 10000:04}\n\n{w['number']}\n", timeout=20)[0]
    self.assertEqual(p.returncode, 0, out)
    self.assertIn("iPhone, Safari waits. The number it shows: ", out)
    self.assertIn("look again (2 tries left)", out)
    self.assertTrue(out.strip().endswith("Signed in: iPhone, Safari"), out)
    self.assertEqual(self.ask("POST", "/api/phone/wait", {"secret": w["secret"]})[2], {"state": "in"})


class NoTokenTest(unittest.TestCase):
  def test_only_a_name_asked_for(self):
    """--no-token: the name Tailscale passes it on by is not taken by itself, and gets no code; by --allow-host it is."""
    sb = Sandbox(study=False)
    self.addCleanup(sb.close)
    sb.tailscale(json.dumps(SERVICE))
    for args, status in (((), 403), (("--allow-host", NAME), 200)):
      with sb.server(args=args) as url:
        c = http.client.HTTPConnection(url.removeprefix("http://"), timeout=30)
        c.request("GET", "/api/phones", headers={"Host": NAME})
        self.assertEqual(c.getresponse().status, status)
        c.close()
        r = sb.post("/api/phone/code")
        self.assertEqual((r.get("url"), "without a token" in r.get("why", "")), (None, True) if status == 403 else (f"https://{NAME}", False))


class RestartTest(unittest.TestCase):
  def test_kept_until_a_new_token(self):
    """A phone stays signed in over a restart; --new-token signs it out."""
    sb = Sandbox(study=False)
    self.addCleanup(sb.close)
    y = sb.yard()
    p = Phones(y, 1)
    key = sign_in(p)
    for args, left in (((), 1), (("--new-token",), 0)):
      with sb.server(token=True, args=args) as url:
        c = http.client.HTTPConnection(url.removeprefix("http://"), timeout=30)
        c.request("GET", "/api/phones", headers={"Cookie": f"shipyard_{url.rpartition(':')[2]}={key}"})
        self.assertEqual(c.getresponse().status, 200 if left else 401)
        c.close()
      self.assertEqual(len(p.listed()), left)
    y.db.close()


if __name__ == "__main__":
  unittest.main()
