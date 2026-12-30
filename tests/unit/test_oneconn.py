"""One ssh connection per machine (oneconn.py): every command is a session in it, none logs in by itself; the line of those that
wait. With a real sshd of this user's on 127.0.0.1 that lets three sessions into a connection."""

import contextlib
import getpass
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.support import SRC, free_port, git
from shipyard import oneconn
from shipyard.hub import SshTarget
from shipyard.oneconn import Busy, Cancelled, Disconnected, Line, NoAnswer, NotIn, check_in

SSHD = shutil.which("sshd") or "/usr/sbin/sshd"
REFUSED = "mux_client_request_session: session request failed: Session open refused by peer"


class Hub:
  def __init__(self):
    self.failed, self.ok = [], 0

  def contact_failed(self, name, error):
    self.failed.append(error)

  def contact_ok(self, name):
    self.ok += 1


def together(n, fn) -> list:
  """fn(i) of n threads at once: what each gave, or its error."""
  out = [None] * n

  def run(i):
    try:
      out[i] = fn(i)
    except Exception as e:
      out[i] = e
  ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
  for t in ts:
    t.start()
  for t in ts:
    t.join(60)
  return out


class LineTest(unittest.TestCase):
  def setUp(self):
    self.line, self.order, self.threads = Line(), [], []

  def ask(self, name, **kw):
    """A thread that takes a place and keeps it until its event is set; back once it waits or is in."""
    go, n = threading.Event(), self.line.busy + len(self.line.waiting)

    def run():
      with self.line.place(**kw):
        self.order.append(name)
        go.wait(10)
    self.threads.append(threading.Thread(target=run, daemon=True))
    self.threads[-1].start()
    self.until(lambda: self.line.busy + len(self.line.waiting) > n)
    return go

  def until(self, there):
    end = time.time() + 5
    while not there() and time.time() < end:
      time.sleep(0.005)
    self.assertTrue(there())

  def test_so_many_at_a_time_what_submits_first(self):
    held = [self.ask(i) for i in range(oneconn.AT_ONCE)]
    more = [self.ask("poll"), self.ask("look"), self.ask("submit", first=True)]
    self.assertEqual((self.line.busy, len(self.order)), (oneconn.AT_ONCE, oneconn.AT_ONCE))
    for i, name in enumerate(("submit", "poll", "look")):
      held[i].set()
      self.until(lambda n=i + 1: len(self.order) == oneconn.AT_ONCE + n)
      self.assertEqual(self.order[-1], name)
    for go in held + more:
      go.set()
    self.until(lambda: self.line.busy == 0)
    self.assertEqual((self.line.long, self.line.waiting), (0, []))

  def test_long_ones_leave_places(self):
    held = [self.ask(f"long{i}", long=True) for i in range(oneconn.LONG + 2)]
    self.assertEqual((self.line.busy, self.line.long), (oneconn.LONG, oneconn.LONG))
    held.append(self.ask("quick"))  # (those that wait before it are long: it goes past them)
    self.until(lambda: self.order[-1] == "quick")
    held[0].set()
    self.until(lambda: self.order[-1] == f"long{oneconn.LONG}")
    self.assertEqual(self.line.long, oneconn.LONG)
    for go in held:
      go.set()
    self.until(lambda: self.line.busy == 0)

  def test_not_for_ever(self):
    held = [self.ask(i) for i in range(oneconn.AT_ONCE)]
    with self.assertRaisesRegex(Busy, "6 other commands"), self.line.place(until=time.monotonic() + 0.1):
      self.fail("in")
    with self.assertRaises(Cancelled), self.line.place(cancelled=lambda: True):
      self.fail("in")
    self.assertEqual(self.line.waiting, [])
    for go in held:
      go.set()


class SaidTest(unittest.TestCase):
  def test_whether_it_got_in(self):
    for said, full in ((f"{REFUSED}\n{oneconn.NOT_SHARED}\nConnection closed by UNKNOWN port 65535", True), (oneconn.NOT_SHARED, False),
                       (f"Control socket connect(/x): Connection refused\n{oneconn.NOT_SHARED}", False)):
      with self.assertRaises(NotIn) as e:
        check_in(said)
      self.assertEqual(e.exception.full, full)
    check_in("Shared connection to x closed.")  # (it was in)
    check_in(f"mux_client_request_session: read from master failed: Broken pipe\n{oneconn.NOT_SHARED}")  # (not known)


@unittest.skipUnless(os.access(SSHD, os.X_OK) and shutil.which("ssh"), "no sshd")
class ServerTest(unittest.TestCase):
  """far: 127.0.0.1 through a jump host (the same sshd): two logins at the sshd are one connection. (A session ends at the sshd
  with its command, not with the ssh here: so what is killed here ends by its stdin.)"""
  SESSIONS = 3

  def setUp(self):
    self.tmp = Path(tempfile.mkdtemp(prefix="shipyard-ssh-"))
    self.addCleanup(shutil.rmtree, self.tmp, True)
    for k in ("host", "key"):
      subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.tmp / k], check=True)
    self.keys = self.tmp / "authorized"
    self.allow()
    port = free_port()
    (self.tmp / "sshd_config").write_text(f"""\
Port {port}
ListenAddress 127.0.0.1
HostKey {self.tmp}/host
AuthorizedKeysFile {self.keys}
StrictModes no
UsePAM no
PasswordAuthentication no
KbdInteractiveAuthentication no
PidFile none
MaxStartups 100
MaxSessions {self.SESSIONS}
SetEnv HOME={self.tmp}
""")
    (self.tmp / "config").write_text(f"""\
Host far jump
  HostName 127.0.0.1
  Port {port}
  User {getpass.getuser()}
  IdentityFile {self.tmp}/key
  IdentitiesOnly yes
  IdentityAgent none
  UserKnownHostsFile {self.tmp}/known
Host far
  ProxyJump jump
""")
    (self.tmp / "known").write_text(f"[127.0.0.1]:{port} {(self.tmp / 'host.pub').read_text()}")
    # (from OpenSSH 9.8 on an address whose logins failed is turned away for a while, after three of them: not wanted here; an older one does not know the option)
    run = [SSHD, "-f", self.tmp / "sshd_config"]
    if subprocess.run([*run, "-t", "-o", "PerSourcePenalties=no"], capture_output=True).returncode == 0:
      run += ["-o", "PerSourcePenalties=no"]
    self.log = self.tmp / "log"
    with self.log.open("w") as f:
      self.sshd = subprocess.Popen([*run, "-D", "-e"], stdin=subprocess.DEVNULL, stdout=f, stderr=f)
    self.addCleanup(self.sshd.wait, 10)
    self.addCleanup(self.sshd.terminate)
    end = time.time() + 10
    while "listening" not in self.log.read_text():
      if self.sshd.poll() is not None or time.time() > end:
        self.skipTest(f"sshd does not run here: {self.log.read_text()}")
      time.sleep(0.02)
    # (ssh: with this configuration, not the user's; each call a line of calls)
    real, b = shutil.which("ssh"), self.tmp / "bin"
    b.mkdir()
    (b / "ssh").write_text(f'#!/bin/sh\necho "$*" >> {self.tmp}/calls\nexec {real} -F {self.tmp}/config "$@"\n')
    (b / "ssh").chmod(0o755)
    base = [*oneconn.SSH_BASE[:-1], f"ControlPath={self.tmp}/cm-%C"]
    for p in (mock.patch.dict(os.environ, PATH=f"{b}:{os.environ['PATH']}"), mock.patch.object(oneconn, "SSH_BASE", base)):
      p.start()
      self.addCleanup(p.stop)
    self.addCleanup(subprocess.run, [*base, "-O", "exit", "far"], capture_output=True, timeout=10)
    self.hub = Hub()

  def allow(self, yes=True):
    self.keys.write_text((self.tmp / "key.pub").read_text() if yes else "")

  def far(self, **kw) -> SshTarget:
    m = SshTarget()
    m.hub, m.name, m.host = self.hub, "far", "far"
    for k, v in kw.items():
      setattr(m, k, v)
    return m

  def connections(self) -> int:
    """How often one was opened, as the sshd saw it."""
    n = self.log.read_text().count("Accepted publickey")
    self.assertEqual(n % 2, 0)
    return n // 2

  def tried(self) -> int:
    return sum("-fN" in ln for ln in (self.tmp / "calls").read_text().splitlines())

  @contextlib.contextmanager
  def full(self):
    """Its connection open, with as many sessions of another program as go in."""
    m = self.far()
    m.sh("true")
    ps = [subprocess.Popen([*m.through(m.socket_path()), "far", "echo in; exec cat"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) for _ in range(self.SESSIONS)]
    try:
      for p in ps:
        self.assertEqual(p.stdout.readline(), b"in\n")
      yield ps
    finally:
      for p in ps:
        p.kill()
        p.wait()
        p.stdin.close()
        p.stdout.close()

  def test_many_at_once_through_one(self):
    out = together(14, lambda i: self.far(first=i % 5 == 0).sh(f"sleep 0.2; echo {i}", timeout=30))
    self.assertEqual(out, [f"{i}\n".encode() for i in range(14)])
    self.assertEqual((self.connections(), self.tried(), self.hub.failed), (1, 1, []))

  def test_a_full_one_is_waited_for(self):
    with self.full() as ps:
      with self.assertLogs("shipyard", "INFO") as said:
        t = threading.Timer(1, ps[0].kill)
        t.start()
        self.assertEqual(self.far().sh("echo now", timeout=30), b"now\n")
        t.join()
      self.assertEqual(len(said.output), 1)
      self.assertIn("far: its connection has as many commands under way as it lets in", said.output[0])
    self.assertEqual((self.connections(), self.hub.failed), (1, []))

  def test_a_full_one_not_for_ever(self):
    m, ran = self.far(), []
    with self.full():
      with self.assertRaisesRegex(Busy, "^far: as many commands"):
        m.in_line(lambda ssh: m.sh_run([*ssh, "far", "bash -s"], b"echo in", 20), wait=0.5)
      with self.assertRaises(Cancelled):
        m.in_line(lambda ssh: m.sh_run([*ssh, "far", "bash -s"], b"echo in", 20), cancelled=lambda: bool(ran) or ran.append(1))
      self.assertFalse(m.sh_lines("echo in", ran.append, cancelled=lambda: True))
    self.assertEqual((self.connections(), self.hub.failed, ran), (1, [], [1]))

  def test_a_login_that_fails_is_one(self):
    self.allow(False)
    out = together(5, lambda i: self.far().sh("echo in", timeout=30))
    for e in out:
      self.assertIsInstance(e, NoAnswer)
      self.assertRegex(str(e), r"^far: \S+: Permission denied \(publickey\)\.$")  # (the jump host's: ssh by itself says only "Connection closed by UNKNOWN port 65535")
    self.assertEqual((self.tried(), len(self.hub.failed), self.connections()), (2, 1, 0))
    with self.assertRaisesRegex(RuntimeError, r"Connecting to far failed: \S+: Permission denied \(publickey\)\. If .*connect in a terminal: ssh "):
      self.far().connect()
    self.allow()  # (the key renewed)
    self.assertEqual(self.far().sh("echo in", timeout=30), b"in\n")
    self.assertEqual(self.connections(), 1)

  def test_a_mistake_in_its_configuration(self):
    with (self.tmp / "config").open("a") as f:
      f.write("Nonsense yes\n")
    for ask in (lambda: self.far().sh("true"), self.far().connect):
      with self.assertRaisesRegex(NoAnswer, r"^far: (?s:.*)Bad configuration option: nonsense"):
        ask()
      self.assertIn("nonsense", self.hub.failed.pop())

  def test_streams_lines_and_git(self):
    m, got, lines = self.far(), [], []
    repo, there = self.tmp / "repo", self.tmp / "there.git"
    repo.mkdir()
    git("init", "-q", "-b", "main", cwd=repo)
    git("commit", "-q", "--allow-empty", "-m", "one", cwd=repo)
    git("init", "-q", "--bare", there, cwd=self.tmp)
    for a_way in (lambda: self.assertEqual(m.sh_stream("echo part; echo said >&2", lambda out: got.append(out.read())), "said"),
                  lambda: self.assertTrue(m.sh_lines("echo one; echo two", lines.append)),
                  lambda: m.git("push", "-q", f"far:{there}", "+HEAD:refs/x/y", cwd=repo, timeout=60)):
      with self.full() as ps:  # (each of them waits for a full one, and does its work once)
        t = threading.Timer(0.6, ps[0].kill)
        t.start()
        a_way()
        t.join()
    self.assertEqual((got, lines), ([b"part\n"], ["one", "two"]))
    self.assertTrue(subprocess.run(["git", "rev-parse", "refs/x/y"], cwd=there, capture_output=True).stdout)
    self.assertEqual((self.connections(), self.hub.failed), (1, []))
    with self.assertRaisesRegex(RuntimeError, "far: nothing there"):
      m.sh_stream("echo nothing there >&2; exit 255", lambda out: out.read())

  def test_a_script_stopped(self):
    m, pid = self.far(), self.tmp / "pid"
    self.assertFalse(m.sh_lines(f"sleep 60 & echo $! > {pid}\nwait\n", lambda ln: None, lambda: pid.exists() and pid.read_text().endswith("\n")))
    self.assertFalse(Path(f"/proc/{pid.read_text().strip()}").exists())
    self.assertEqual(self.connections(), 1)

  def test_its_ssh_killed(self):
    m = self.far()
    m.sh("true")
    os.kill(m.connected(), signal.SIGKILL)  # (its socket stays, nobody there: ssh would log in each time, and share none of it)
    self.assertTrue(Path(m.socket_path()).exists())
    self.assertEqual(together(4, lambda i: self.far().sh("echo in", timeout=30)), [b"in\n"] * 4)
    self.assertEqual(self.connections(), 2)
    self.assertIsNotNone(m.connected())

  def test_disconnected_meanwhile(self):
    m, off = self.far(), []
    m.off = lambda: bool(off)
    m.sh("true")
    off.append(1)
    self.assertEqual(m.disconnect(), "Disconnected from far.")
    with self.assertRaises(Disconnected):  # (asked for before, its turn after)
      m.sh("true")
    self.assertEqual((self.tried(), m.disconnect(), self.hub.failed), (1, "Not connected.", []))
    off.clear()
    self.assertEqual((m.connect(), m.connect()), ("Connected to far.", "Already connected."))
    m.sh("true")
    self.assertEqual(self.connections(), 2)

  def test_two_shipyards_open_one(self):
    code = ("import sys; from shipyard import oneconn; from shipyard.hub import SshTarget\n"
            f"oneconn.SSH_BASE = {oneconn.SSH_BASE!r}; m = SshTarget(); m.name = m.host = 'far'; print(m.connect())")
    ps = [subprocess.Popen([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(SRC)}, stdout=subprocess.PIPE, text=True) for _ in range(3)]
    said = sorted(p.communicate(timeout=60)[0].strip() for p in ps)
    self.assertEqual(said, ["Already connected."] * 2 + ["Connected to far."])
    self.assertEqual(self.connections(), 1)


if __name__ == "__main__":
  unittest.main()
