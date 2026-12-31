"""Notifications on a phone (push.py, web_push.py): the key and the signature a push service checks, the empty signal as it is sent
and where it may go, what is new since a phone switched them on, told once, also over a restart and by two servers; a signal that
does not go out, a phone that takes none any more. Nothing here leaves the computer."""

import base64
import contextlib
import json
import re
import subprocess
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from tests.support import Sandbox
from tests.unit.test_phones import sign_in
from shipyard import news, push
from shipyard.phones import Phones

APPLE = "https://web.push.apple.com/QK-abc_1"


def unb64(s):
  return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class SignatureTest(unittest.TestCase):
  def setUp(self):
    self.sb = Sandbox(study=False)
    self.addCleanup(self.sb.close)
    self.keys = push.Keys(self.sb.state)

  def test_raw(self):
    """Two integers of any length as 32 bytes each: small ones filled up, a sign's zero left out."""
    def der(*ns):
      parts = b"".join(bytes([2, len(b)]) + b for n in ns for b in [n.to_bytes(n.bit_length() // 8 + 1, "big")])
      return bytes([0x30, len(parts)]) + parts
    for r, s in ((1, 2**256 - 1), (2**255, 2**247), (2**255 - 1, 2**240 - 1)):
      self.assertEqual(push.raw_signature(der(r, s)), r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    for bad in (b"", b"\x30\x00", b"\x31\x06\x02\x01\x01\x02\x01\x01", der(1, 2)[:-1], der(1, 2) + b"\0"):
      with self.assertRaises((ValueError, IndexError)):
        push.raw_signature(bad)

  def test_signed(self):
    """What a push service checks: signed by the key given to the phones, for that service, a day at most; the key only the user's."""
    self.assertEqual(self.keys.public(), push.Keys(self.sb.state).public())  # (another server's: the same)
    self.assertEqual(((self.sb.state / "push.pem").stat().st_mode & 0o777, list(self.sb.state.glob("push.*.new"))), (0o600, []))
    point = unb64(self.keys.public())
    self.assertEqual((len(point), point[0]), (65, 4))
    head = self.keys.authorization(APPLE)
    self.assertEqual(head, self.keys.authorization(APPLE + "2"))  # (not signed anew each time)
    self.assertNotEqual(head, self.keys.authorization("https://fcm.googleapis.com/fcm/send/x"))
    token, key = re.fullmatch(r"vapid t=([\w.-]+), k=([\w-]+)", head).groups()
    self.assertEqual(key, self.keys.public())
    said, _, sig = token.rpartition(".")
    a, b = (json.loads(unb64(x)) for x in said.split("."))
    self.assertEqual((a, b["aud"], b["sub"]), ({"typ": "JWT", "alg": "ES256"}, "https://web.push.apple.com", "https://example.com"))
    self.assertTrue(3600 < b["exp"] - time.time() <= 86400)
    raw = unb64(sig)
    self.assertEqual(len(raw), 64)
    ints = b"".join(bytes([2, len(v)]) + v for v in ((lambda n: n.to_bytes(n.bit_length() // 8 + 1, "big"))(int.from_bytes(x, "big")) for x in (raw[:32], raw[32:])))
    (self.sb.tmp / "sig").write_bytes(bytes([0x30, len(ints)]) + ints)
    pub = subprocess.run(["openssl", "ec", "-in", self.sb.state / "push.pem", "-pubout"], capture_output=True, check=True).stdout
    (self.sb.tmp / "pub.pem").write_bytes(pub)
    r = subprocess.run(["openssl", "dgst", "-sha256", "-verify", self.sb.tmp / "pub.pem", "-signature", self.sb.tmp / "sig"], input=said.encode(), capture_output=True)
    self.assertEqual((r.returncode, r.stdout.strip()), (0, b"Verified OK"))

  def test_signed_anew(self):
    head, now = self.keys.authorization(APPLE), time.time()
    with mock.patch.object(push.time, "time", lambda: now + push.TOKEN_FOR * .4):
      self.assertEqual(self.keys.authorization(APPLE), head)
    with mock.patch.object(push.time, "time", lambda: now + push.TOKEN_FOR * .6):
      self.assertNotEqual(self.keys.authorization(APPLE), head)

  def test_no_openssl(self):
    with mock.patch.dict("os.environ", PATH="/nowhere"), self.assertRaisesRegex(push.NoPush, "openssl is not installed"):
      self.keys.public()
    (self.sb.state / "push.pem").write_text("no key")
    with self.assertRaisesRegex(push.NoPush, "openssl: "):
      self.keys.public()

  def test_where_it_may_go(self):
    """A push service by its name, https, its own port: a page cannot have this computer ask another address."""
    for ok in (APPLE, "https://api.push.apple.com/x", "https://fcm.googleapis.com/fcm/send/a:b-c", "https://updates.push.services.mozilla.com/wpush/v2/x",
               "https://wns2-par02p.notify.windows.com/w/?token=a%2b", "https://web.push.apple.com:443/x"):
      self.assertEqual(push.checked(ok), ok)
    for bad in (None, "", 7, "x", "http://web.push.apple.com/x", "https://web.push.apple.com:8443/x", "https://web.push.apple.com.evil.org/x", "https://evilpush.apple.com/x",
                "https://127.0.0.1/x", "https://u@web.push.apple.com/x", "https://evil.org#@web.push.apple.com/", "https://evil.org/?web.push.apple.com", "https://web.push.apple.com:x/",
                "https://web.push.apple.com/" + "x" * 2000, "https://web.push.apple.com/\nHost: x", "https://web.push.apple.com/é", "file:///etc/passwd", "https://storage.googleapis.com/x"):
      with self.subTest(bad=str(bad)[:60]), self.assertRaisesRegex(ValueError, "does not know"):
        push.checked(bad)


class Service(BaseHTTPRequestHandler):
  """A push service: what it got, what it answers next."""
  def do_POST(self):
    s = self.server
    s.got.append((self.path, dict(self.headers.items()), self.rfile.read(int(self.headers.get("Content-Length") or 0))))
    code, body, head = s.says
    self.send_response(code)
    for k, v in head.items():
      self.send_header(k, v)
    self.send_header("Content-Length", str(len(body)))
    self.end_headers()
    self.wfile.write(body)

  def log_message(self, *a):
    pass


class Garbage(Service):
  def do_POST(self):
    self.wfile.write(b"garbage\r\n\r\n")


class SendTest(unittest.TestCase):
  def setUp(self):
    self.sb = Sandbox(study=False)
    self.addCleanup(self.sb.close)
    self.keys = push.Keys(self.sb.state)
    s = self.s = HTTPServer(("127.0.0.1", 0), Service)
    s.got, s.says = [], (201, b"", {})
    threading.Thread(target=s.serve_forever, daemon=True).start()
    self.addCleanup(lambda: (s.shutdown(), s.server_close()))
    p = mock.patch.object(push, "checked", str)
    p.start()
    self.addCleanup(p.stop)
    self.to = f"http://127.0.0.1:{s.server_port}/send/abc?token=a%2b"

  def test_as_sent(self):
    """Empty: nothing in it says what it is about; no header of a content there is not."""
    push.send(self.keys, self.to)
    (path, head, body), = self.s.got
    self.assertEqual((path, body), ("/send/abc?token=a%2b", b""))
    head = {k.lower(): v for k, v in head.items()}
    self.assertRegex(head.pop("authorization"), r"^vapid t=[\w-]+\.[\w-]+\.[\w-]+, k=[\w-]{87}$")
    self.assertNotEqual(len(head["topic"]) % 4, 1)
    self.assertEqual({k: head.pop(k) for k in ("ttl", "urgency", "topic", "content-length", "user-agent")},
                     {"ttl": "172800", "urgency": "high", "topic": "shipyard", "content-length": "0", "user-agent": "shipyard"})
    self.assertEqual(set(head) - {"host", "connection", "accept-encoding"}, set())

  def test_not_taken(self):
    for says, why, gone, later in [((410, b'{"reason":"Unregistered"}', {}), "answered 410: .*Unregistered", True, 0), ((404, b"", {}), "answered 404$", True, 0),
                                   ((429, b"", {"Retry-After": "120"}), "answered 429", False, 120), ((503, b"", {"Retry-After": "soon"}), "answered 503", False, 0),
                                   ((403, b'{"reason":"BadJwtToken"}', {}), "BadJwtToken", False, 0), ((302, b"", {"Location": "/elsewhere"}), "answered 302", False, 0)]:
      self.s.says = says
      with self.subTest(says=says), self.assertRaisesRegex(push.Refused, why) as e:
        push.send(self.keys, self.to)
      self.assertEqual((e.exception.gone, e.exception.later), (gone, later))
    self.assertEqual(len(self.s.got), 6)  # (no redirect followed)
    self.s.RequestHandlerClass = Garbage
    for to in ("http://127.0.0.1:9/x", self.to):
      with self.assertRaisesRegex(push.Refused, "cannot be reached from this computer") as e:
        push.send(self.keys, to)
      self.assertEqual((e.exception.gone, e.exception.away), (False, True))


class NewsTest(unittest.TestCase):
  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)
    stack = contextlib.ExitStack()
    stack.enter_context(self.sb.patched_env())
    self.addCleanup(stack.close)
    self.y = self.yard()
    self.sent, self.fails = [], []
    p = mock.patch.object(push, "send", self.send)
    p.start()
    self.addCleanup(p.stop)
    self.p = Phones(self.y, 8766)
    self.push = self.p.push

  def yard(self):
    y = self.sb.yard()
    self.addCleanup(y.db.close)
    return y

  def send(self, keys, endpoint):
    self.sent.append(endpoint)
    if self.fails:
      raise self.fails.pop(0)

  def phone(self, endpoint=APPLE, say=False, p=None):
    p = p or self.p
    who = p.who(sign_in(p))
    p.push.on(who, endpoint, say=say)
    return who

  def batch(self, y=None, who="shipyard", what="batch_done", text="#1 done: 2 ✓", study="demo"):
    y = y or self.y
    b = y.x("INSERT INTO batches (study, kind, created) VALUES (?, 'try', 1)", (study,))[0]
    return y.event(what, "study", study, text, {"batch": b}, who=who)

  def items(self, *items):
    """Needs attention, as it is now."""
    out = {"unknown": [], "items": [{"item": k, "kind": k.split(":")[0], "title": "Demo", "text": f"{k} now", "href": "#/runs/demo", "of": {"study": ["demo"], "machine": [], "code": []}} for k in items]}
    self.see(self.y, self.push, out)

  @staticmethod
  def see(y, p, out):
    y.attention = lambda dismissed=False, ask=True: out
    y.attention_brief = lambda: {"n": len(out["items"]), "stamp": " ".join(x["item"] for x in out["items"])}
    p.new.looked = -1e9

  def shown(self, who):
    a = self.push.news(who)
    self.push.told(who, a["upto"])
    return [(n["title"], n["body"], n["href"]) for n in a["notes"]] if not a["quiet"] else "quiet"

  def test_switched_on(self):
    """The first signal at once, for that phone alone; what was there before is no news."""
    self.batch()
    a = self.phone(say=True)
    self.assertEqual((self.sent, self.push.state(a, APPLE)["on"], self.push.state(a, APPLE + "x")["on"]), ([APPLE], True, False))
    b = self.phone("https://fcm.googleapis.com/fcm/send/b")
    self.push.tick()
    self.assertEqual((len(self.sent), self.shown(a), self.shown(b)), (1, [("shipyard", push.TRY["body"], "#/activity")], "quiet"))
    self.assertEqual([p["told"] for p in self.p.listed()], [True, True])
    self.push.off(a)
    self.assertEqual((self.push.state(a)["on"], self.push.news(a), len(self.push.new.phones())), (False, {"off": True, "notes": []}, 1))

  def test_an_outcome(self):
    """A Run done, a build done or failed: once, to each phone; what you did, and an event of another kind: not."""
    a, b = self.phone(), self.phone("https://fcm.googleapis.com/fcm/send/b")
    self.push.tick()
    self.assertEqual(self.sent, [])
    self.batch(who="you", what="run")
    self.batch(what="build_skipped")
    self.push.tick()
    self.assertEqual(self.sent, [])
    self.batch()
    self.y.event("build_failed", "code", "demo", "build 7 on local failed", {"builds": [7]}, who="shipyard")
    for _ in range(3):
      self.push.tick()
    self.assertEqual(sorted(self.sent), ["https://fcm.googleapis.com/fcm/send/b", APPLE])
    want = [("study demo", "#1 done: 2 ✓", "#/runs/demo/jobs?run=3"), ("code demo", "build 7 on local failed", "#/build/7")]
    self.assertEqual((self.shown(a), self.shown(a)), (want, "quiet"))
    self.assertEqual(self.shown(b), want)  # (off till now: still)
    self.batch(text="#2 done: 1 ✓")
    self.push.tick()
    self.assertEqual((len(self.sent), [t[1] for t in self.shown(a)]), (4, ["#2 done: 1 ✓"]))

  def test_many_as_one(self):
    a = self.phone()
    for i in range(3):
      self.batch(what="build_done")
    self.batch(what="build_failed")
    self.batch()
    self.push.tick()
    self.assertEqual((len(self.sent), self.shown(a)), (1, [("shipyard", "1 Run done, 3 builds done, 1 build failed", "#/runs/demo/jobs")]))

  def test_where_it_leads(self):
    """To the very thing: a Run, a build, a machine, an attempt; several as one: to what they are all about."""
    one = lambda kind, name, refs: self.push.new.of_event({"id": 1, "kind": kind, "subject": name, "summary": "s", "refs": refs}, "x")["href"]
    self.assertEqual([one("study", "demo", {"batch": 7}), one("code", "demo", {"builds": [4]}), one("study", "demo", {"runs": [9]}), one("study", "demo", {"runs": [9, 10]}),
                      one("machine", "far", {}), one("", "", {})],
                     ["#/runs/demo/jobs?run=7", "#/build/4", "#/run/9", "#/runs/demo", "#/config/machines/far", "#/activity"])
    for hrefs, to in ((("#/build/4",) * 4, "#/build/4"), (("#/build/4", "#/build/5"), "#/activity"), (("#/runs/a/jobs?job=1", "#/runs/a/jobs?job=2", "#/runs/a/jobs?run=1"), "#/runs/a/jobs"),
                      (("#/runs/a/jobs?job=1", "#/runs/a/points"), "#/runs/a"), (("#/runs/a/jobs?job=1", "#/runs/ab/jobs?job=2"), "#/activity"), (("#/runs/a", "#/activity"), "#/activity")):
      self.assertEqual(news.where_all(list(hrefs)), to, hrefs)
    self.phone()
    y = self.y
    y.set_setting("push_items", "{}")
    item = {"item": "stuck:5", "kind": "stuck", "title": "x", "text": "t", "study": "demo", "batch": 5, "href": "#/runs/demo/points", "of": {}}
    with mock.patch.object(y, "attention", lambda **k: {"items": [item]}):
      self.push.new.new_items()
    self.assertEqual(y.q("SELECT href FROM news"), [{"href": "#/runs/demo/jobs?run=5"}])  # (pending for long: that Run)

  def test_not_shown_is_asked_again(self):
    """The phone was woken but did not say that it showed it (no network): with the next signal, both."""
    a = self.phone()
    self.batch()
    self.push.tick()
    self.assertEqual(len(self.push.news(a)["notes"]), 1)
    self.batch(text="#2 done: 1 ✓")
    self.push.tick()
    self.assertEqual((len(self.sent), len(self.push.news(a)["notes"])), (2, 2))
    self.push.told(a)  # (shipyard opened there)
    self.assertTrue(self.push.news(a)["quiet"])
    self.push.told(a, 1)  # (an answer late: not back)
    self.assertTrue(self.push.news(a)["quiet"])

  def test_needs_attention(self):
    """Something new there; not what an event said, not of what you just did, not what was there."""
    self.items("stuck:1")
    a = self.phone()
    self.push.tick()
    self.items("stuck:1", "verify:demo", "failed:9")
    self.push.tick()
    self.assertEqual((len(self.sent), self.shown(a)), (1, [("Demo", "verify:demo now", "#/runs/demo")]))
    self.y.event("save", "study", "demo", "saved (v2)", {}, who="you")
    self.items("stuck:1", "verify:demo", "outdated:demo")
    self.push.tick()
    self.assertEqual(len(self.sent), 1)
    self.y.x("UPDATE events SET at=at-600")
    self.items("stuck:1", "outdated:demo", "fetch:demo")
    self.push.tick()
    self.assertEqual((len(self.sent), self.shown(a)), (2, [("Demo", "fetch:demo now", "#/runs/demo")]))

  def test_over_a_restart(self):
    """What ended while shipyard was off is said after it; what was said is not again."""
    a = self.phone()
    self.batch()
    self.push.tick()
    self.assertEqual(len(self.shown(a)), 1)
    y = self.yard()
    self.batch(y, text="#2 done: 1 ✓")
    p = Phones(y, 8766)
    p.push.tick()
    self.assertEqual((len(self.sent), [n["body"] for n in p.push.news(a)["notes"]]), (2, ["#2 done: 1 ✓"]))

  def test_what_is_not_known_for_a_while(self):
    """An item that is off the list for a while (after a start no study is worked out, no machine asked) is no news when it is back; one
    away for long is; nor what a study turns out to have that was not worked out when the phone was the first to switch them on."""
    self.items()
    self.y.attention()["unknown"].append("late")
    a = self.phone()
    self.items("outdated:late", "outdated:demo", "machine:m")
    self.push.tick()
    self.assertEqual([t[1] for t in self.shown(a)], ["outdated:demo now", "machine:m now"])
    known = self.y.attention()
    for _ in range(2):  # (two starts)
      self.y.x("UPDATE settings SET value=replace(value, 'null', '1') WHERE key='push_items'")  # (off for a night, maybe just after a look without them)
      y = self.yard()
      p = Phones(y, 8766).push
      for out in ({"items": []}, {"items": []}, known):
        self.see(y, p, out)
        p.tick()
      self.assertTrue(p.news(a)["quiet"])
    self.assertEqual(len(self.sent), 1)
    self.see(y, p, {"items": []})
    p.tick()
    now = time.time()
    with mock.patch.object(push.time, "time", lambda: now + news.GONE + 5):
      self.see(y, p, known)
      p.tick()
    self.assertEqual(len(p.news(a)["notes"]), 3)

  def test_a_start_with_a_real_list(self):
    """The same with Needs attention as it is worked out: a study's summary, made anew after each start."""
    def summary(y, s):
      y.__dict__.setdefault("_summary", {})[s.name] = (0, {"counts": {"outdated": 3}}, {"outdated": [1, 2, 3], "fetchable": [], "verify": []})
      return {"counts": {"outdated": 3}}
    a = self.phone()
    self.assertIn("outdated:demo", self.y.setting("push_items"))  # (not worked out yet: what it will have is no news)
    self.y.set_setting("push_items", "{}")
    for start in range(3):
      y = self.yard()
      y.study_summary = lambda s, y=y: summary(y, s)
      p = Phones(y, 8766).push
      p.tick()  # (not known yet)
      self.assertEqual(y.attention(ask=False)["items"], [])
      end = time.time() + 20
      while not y.attention(ask=False)["items"] and time.time() < end:
        y.sweep_attention()
        time.sleep(.05)
        y.attention_anew()
      p.new.looked = -1e9
      p.tick()
      got = p.news(a)
      self.assertEqual((got["quiet"], "3 outdated" in got["notes"][0]["body"]), (start > 0, True))
      p.told(a)
    self.assertEqual(len(self.sent), 1)

  def test_jobs_and_builds(self):
    """What starts, and a job's end: only told to a phone that wants it; one cancelled, or its start seen with its end: not said."""
    a = self.phone()
    y, kinds = self.y, {k: True for k in ("job_started", "job_ok", "job_failed", "build_started")}
    self.assertEqual(self.push.choose(a, {**kinds, "build_done": True, "nothing": True})["kinds"], kinds)
    job = lambda n: y.x("INSERT INTO jobs (study, target, batch, job, state) VALUES ('demo', 'local', 3, ?, 'queued')", (str(n),))[0]
    att = lambda j, state: y.x("INSERT INTO attempts (study, target, pkey, rep, job, state) VALUES ('demo', 'local', 'p', 1, ?, ?)", (j, state))
    ids = [job(n) for n in range(5)]
    self.push.tick()
    self.assertEqual(self.sent, [])
    y.x("UPDATE jobs SET state='running', started=1 WHERE id=?", (ids[0],))
    y.x("UPDATE jobs SET reason='step 2' WHERE id=?", (ids[0],))
    b = y.x("INSERT INTO builds (code, machine, variant, state, kind) VALUES ('demo', 'local', 'debug', 'running', 'compile')")[0]
    self.push.tick()
    self.push.tick()
    self.assertEqual((len(self.sent), self.shown(a)), (1, [("code demo", f"build {b} of debug on local started", f"#/build/{b}"),
                                                           ("study demo", "job 0 of #3 on local started", f"#/runs/demo/jobs?job={ids[0]}")]))
    for state in ("completed", "completed", "failed"):
      att(ids[1], state)
    att(ids[0], "completed")
    y.x("UPDATE jobs SET state='completed', started=1 WHERE id IN (?, ?)", (ids[0], ids[1]))
    y.x("UPDATE jobs SET state='node_fail' WHERE id=?", (ids[2],))
    y.x("UPDATE jobs SET state='cancelled' WHERE id=?", (ids[3],))
    y.x("UPDATE builds SET state='done' WHERE id=?", (b,))
    self.push.tick()
    self.assertEqual([x[1] for x in self.shown(a)], ["job 0 of #3 on local done: 1 ✓", "job 1 of #3 on local ended: 2 ✓, 1 failed", "job 2 of #3 on local node fail"])
    self.assertEqual(y.q("SELECT what FROM news ORDER BY id DESC LIMIT 3"), [{"what": "job_failed"}, {"what": "job_failed"}, {"what": "job_ok"}])
    self.push.told(a)
    att(ids[4], "submission failed")
    y.x("UPDATE jobs SET state='submission failed' WHERE id=?", (ids[4],))  # (sbatch refused it)
    self.push.tick()
    self.assertEqual([x[1] for x in self.shown(a)], ["job 4 of #3 on local submission failed: 1 failed"])

  def test_ids_given_again(self):
    """Jobs deleted take their events along, whose ids the next get: what these jobs do is said all the same, what was said is not again."""
    a, y = self.phone(), self.y
    self.push.choose(a, {"job_failed": True})
    made = lambda: y.x("INSERT INTO jobs (study, target, batch, job, state) VALUES ('demo', 'local', 3, '1', 'queued')")[0]
    failed = lambda j: y.x("UPDATE jobs SET state='failed' WHERE id=?", (j,))
    kept, gone = made(), made()
    failed(kept)
    y.x("UPDATE jobs SET state='running' WHERE id=?", (gone,))
    failed(gone)
    self.push.tick()
    was = self.push.new.last_job_event()[0]
    self.assertEqual(len(self.shown(a)), 2)
    self.push.told(a)
    y.x("DELETE FROM jobs WHERE id=?", (gone,))
    failed(made())
    self.assertLessEqual(self.push.new.last_job_event()[0], was)
    self.push.tick()
    self.assertEqual(len(self.shown(a)), 1)
    self.push.told(a)
    y.x("DELETE FROM jobs")
    self.push.tick()
    self.assertEqual(self.y.q("SELECT COUNT(*) AS n FROM news")[0]["n"], 3)

  def test_longer(self):
    """After how many hours pending is long, changed in Settings: what is long by that is no news; nor of what a shipyard of before wrote, all counted."""
    self.phone()
    y = self.y
    y.set_setting("pending_hours_at", str(time.time()))
    y.set_setting("push_items", "{}")
    item = {"item": "stuck:1", "kind": "stuck", "title": "x", "text": "t", "href": "#/", "of": {}}
    with mock.patch.object(y, "attention", lambda **k: {"items": [item, {**item, "item": "test:m", "kind": "test"}]}):
      self.push.new.new_items()
    self.assertEqual(y.q("SELECT what FROM news"), [{"what": "test"}])
    self.assertIn("stuck:1", y.setting("push_items"))
    row = lambda what: {"id": 1, "what": what, "href": "#/"}
    self.assertEqual(news.grouped([row("batch_done"), row("batch_done"), row("build_done"), row("test"), row("")])["body"], "1 build done, 1 new in Needs attention, 3 more")

  def test_which(self):
    """No signal for what a phone does not want; what came meanwhile is not said once it does."""
    a, b = self.phone(), self.phone("https://fcm.googleapis.com/fcm/send/b")
    self.push.choose(a, {"batch_ok": False})
    self.batch()
    self.push.tick()
    self.assertEqual((self.sent, len(self.shown(b)), self.push.news(a)["quiet"]), (["https://fcm.googleapis.com/fcm/send/b"], 1, True))
    self.assertEqual(self.push.choose(a, {})["kinds"], {})
    self.push.tick()
    self.assertEqual((len(self.sent), self.push.news(a)["quiet"]), (1, True))
    self.push.choose(a, {"batch_ok": False})
    self.y.event("batch_done", "study", "demo", "#2 done: 1 failed", {"batch": 2}, who="shipyard", attention=True)
    self.push.tick()
    self.assertEqual((len(self.sent), [t[1] for t in self.shown(a)]), (3, ["#2 done: 1 failed"]))
    self.assertEqual(self.push.show_one(a)["kinds"], {"batch_ok": False})
    self.assertEqual((len(self.sent), self.shown(a)[0][1]), (4, push.TRY["body"]))

  def test_a_page(self):
    """No phone: looked at only while a page asks; the first: what is there is no news; one that asked before the server started: what came since is."""
    new, y = self.push.new, self.y
    self.batch()
    self.push.tick()
    self.assertIsNone(y.setting("push_event"))
    self.assertIsNone(new.hear(True))
    self.push.tick()
    self.assertEqual((new.hear(True), y.q("SELECT * FROM news")), (0, []))
    self.batch(text="#2 done: 1 ✓")
    self.push.tick()
    self.assertEqual((new.hear(), [x["body"] for x in new.since(0, {})], new.since(0, {"batch_ok": False})), (1, ["#2 done: 1 ✓"], []))
    new.heard = -1e9  # (nobody asks any more)
    self.batch(text="#3 done: 1 ✓")
    self.push.tick()
    self.assertEqual(new.newest(), 1)
    p = Phones(self.yard(), 8766).push
    self.assertEqual(p.new.hear(), 1)
    p.tick()
    self.assertEqual([x["body"] for x in p.new.since(1, {})], ["#3 done: 1 ✓"])
    p.new.heard = -1e9
    self.batch(text="#4 done: 1 ✓")
    self.assertIsNone(p.new.hear(True))
    p.tick()  # (written down first, for a page another server tells: to this one it is no news)
    self.assertEqual((p.new.hear(True), new.hear(), [x["body"] for x in new.since(2, {})]), (3, 3, ["#4 done: 1 ✓"]))

  def test_a_page_after_a_start(self):
    """A page opened anew on a server started anew: what was told of before, not on the list for a while after a start, is not told again."""
    y = self.y
    y.set_setting("push_items", "{}")
    item = {"item": "machine:far", "kind": "machine", "title": "far", "text": "not connected", "href": "#/", "of": {}}
    there = []
    brief = lambda **k: {"items": list(there), "unknown": ["demo"], "stamp": str(there)}
    ph = Phones(self.yard(), 8766)
    p = ph.push
    with mock.patch.object(p.new.y, "attention", brief), mock.patch.object(p.new.y, "attention_brief", brief):
      for k in ("push_event", "push_jobs", "push_builds"):
        y.x("DELETE FROM settings WHERE key=?", (k,))
      y.set_setting("push_items", json.dumps({"machine:far": None}))
      p.new.hear(True)
      p.tick()
      self.assertEqual(set(json.loads(p.new.y.setting("push_items"))), {"machine:far", "outdated:demo", "fetch:demo", "verify:demo"})
      there.append(item)
      p.new.looked = -1e9
      p.tick()
    self.assertEqual(y.q("SELECT * FROM news"), [])
    self.batch()  # (a phone switched on before the page's beginning: what was before is none to it)
    p.new.heard = -1e9
    p.new.hear(True)
    a = self.phone(p=ph)
    p.tick()
    self.assertEqual(p.news(a)["quiet"], True)

  def test_by_a_shipyard_of_before(self):
    """Phones told already, no mark for jobs and builds yet: those from now on."""
    a = self.phone()
    self.y.x("DELETE FROM settings WHERE key IN ('push_jobs', 'push_builds')")
    self.y.x("INSERT INTO builds (code, machine, variant, state) VALUES ('demo', 'local', 'default', 'running')")
    self.batch()
    self.push.tick()
    self.assertEqual(self.y.q("SELECT what FROM news"), [{"what": "batch_ok"}])
    self.assertEqual(len(self.shown(a)), 1)

  def test_two_servers(self):
    """On one database, at once: each news once, one signal."""
    a = self.phone()
    all_ = [self.push, Phones(self.yard(), 8767).push, Phones(self.yard(), 8768).push]
    for i in range(5):
      self.batch(text=f"#{i} done")
      go = threading.Barrier(3)
      ts = [threading.Thread(target=lambda p=p: (go.wait(), p.tick())) for p in all_]
      [t.start() for t in ts], [t.join() for t in ts]
    for p in all_:
      p.tick()
    self.assertEqual(self.y.q("SELECT body FROM news ORDER BY id"), [{"body": f"#{i} done"} for i in range(5)])
    self.assertEqual((len(self.sent), len(self.shown(a))), (5, 1))

  def test_a_signal_that_fails(self):
    """Tried again later, said where the switch is; then as if nothing had been."""
    a = self.phone()
    self.fails = [push.Refused("no network"), push.Refused("answered 429", later=100)]
    self.batch()
    with mock.patch.object(push.time, "monotonic", lambda: self.now):
      self.now = 1000.0
      self.push.tick()
      self.push.tick()
      self.assertEqual((len(self.sent), self.push.state(a)["error"]), (1, "no network"))
      self.now += push.AGAIN[0] + 1
      self.push.tick()
      self.now += push.AGAIN[1] + 1  # (it asked for more)
      self.push.tick()
      self.assertEqual(len(self.sent), 2)
      self.now += 60
      self.push.tick()
      self.push.tick()
    self.assertEqual((len(self.sent), self.push.state(a)["error"], len(self.shown(a))), (3, None, 1))

  def test_refused_again_and_again(self):
    """Less and less often: 30 s, 1, 5, 15 min, then each hour."""
    self.phone()
    self.fails = [push.Refused("answered 403") for _ in range(50)]
    self.batch()
    at = []
    with mock.patch.object(push.time, "monotonic", lambda: self.now):
      for s in range(0, 12000, 10):
        self.now, n = 1000.0 + s, len(self.sent)
        self.push.tick()
        at += [s] * (len(self.sent) - n)
    self.assertEqual([b - a for a, b in zip(at, at[1:])], [*push.AGAIN, 3600])

  def test_amid_a_submit(self):
    """The phone waits 4 s for what is new: it is told while another thread holds the lock."""
    a = self.phone()
    self.batch()
    self.push.tick()
    got = []
    with self.y.lock:
      t = threading.Thread(target=lambda: got.append(self.push.news(a)), daemon=True)
      t.start()
      t.join(5)
      self.assertEqual([len(x["notes"]) for x in got], [1])

  def test_no_network(self):
    """Tried each minute, however long it lasts: the news are not late once it is back. An error nobody thought of: tried again too."""
    a = self.phone()
    self.fails = [push.Refused("cannot be reached", away=True) for _ in range(30)] + [RuntimeError("odd")]
    self.batch()
    with mock.patch.object(push.time, "monotonic", lambda: self.now):
      for i in range(31):
        self.now = 1000.0 + i * (push.AWAY + 1)
        self.push.tick()
        self.assertEqual(len(self.sent), i + 1)
      self.assertEqual(self.push.state(a)["error"], "odd")
      self.now += push.AGAIN[1] + 1
      self.push.tick()
    self.assertEqual((len(self.sent), self.push.state(a)["error"]), (32, None))

  def test_stopped_while_it_is_sent(self):
    """Marked as sent, and the server stopped: sent after the next start; one that was shown is not."""
    a = self.phone()
    self.batch()
    self.fails = [KeyboardInterrupt()]
    with self.assertRaises(KeyboardInterrupt):
      self.push.tick()
    for n in (2, 2):
      p = Phones(self.yard(), 8766).push
      with mock.patch.object(p.wake, "wait", side_effect=SystemExit), contextlib.suppress(SystemExit):
        p.run()
      self.assertEqual(len(self.sent), n)
      p.told(a)

  def test_a_phone_that_is_gone(self):
    """The push service knows it no more: none sent again; a phone signed out: none either, nor one signed in anew by its old name."""
    a = self.phone()
    self.fails = [push.Refused("answered 410", gone=True)]
    self.batch()
    for _ in range(2):
      self.push.tick()
    self.assertEqual((len(self.sent), self.push.state(a)["on"]), (1, False))
    self.push.on(a, APPLE, say=False)
    self.p.remove(a["id"])
    self.assertEqual(self.y.q("SELECT * FROM phone_push"), [])
    b = self.phone()
    c = self.phone()  # (the same phone, signed in twice: by its last key)
    self.assertEqual([r["phone"] for r in self.push.new.phones()], [c["id"]])
    self.p.remove_all()
    self.batch()
    self.push.tick()
    self.assertEqual((len(self.sent), self.push.state(b)["on"], self.y.q("SELECT * FROM phone_push")), (1, False, []))

  def test_its_address_changes(self):
    """What it was not told yet still is, by the new one; said that they are on: not again."""
    a = self.phone()
    self.batch()
    self.fails = [push.Refused("x")]
    self.push.tick()
    self.push.on(a, APPLE + "new", say=False)
    self.assertEqual((self.sent, len(self.shown(a))), ([APPLE, APPLE + "new"], 1))

  def test_nobody_asked(self):
    """No phone: nothing written, Needs attention not looked at; old news goes."""
    self.batch()
    with mock.patch.object(self.y, "attention_brief", side_effect=AssertionError):
      self.push.tick()
    self.assertEqual(self.y.q("SELECT * FROM news"), [])
    self.phone()
    self.batch()
    self.push.tick()
    self.y.x("UPDATE news SET at=at-?", (push.KEPT + 1,))
    self.batch()
    self.push.tick()
    self.assertEqual(len(self.y.q("SELECT * FROM news")), 1)

  def test_by_the_token(self):
    self.assertIn("by the token", self.push.state(None)["why"])
    self.assertTrue(self.push.state(None)["number"])
    with mock.patch.dict("os.environ", PATH="/nowhere"):
      self.assertIn("openssl is not installed", self.push.state({"id": 1, "name": "x"})["why"])


if __name__ == "__main__":
  unittest.main()
