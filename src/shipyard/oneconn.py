"""One ssh connection per machine: the shared one (ControlMaster), and everything goes through it, each command a session in it.

ssh by itself logs in anew wherever the shared connection does not take a command: there is none, or as many sessions are in it
as the machine's sshd lets one have (MaxSessions, 10 by default). The ssh of a command cannot here (through): a connection is
opened in one place only (login), by one at a time, of all shipyards here (opening); a full one is waited for (in_line). And
this process has at most AT_ONCE sessions in it, the others wait in line (Line): what submits jobs goes first, and what may
take long (a copy, a Fetch, a push) never has more than LONG of the places. Standard library only."""

from __future__ import annotations
import contextlib
import errno
import hashlib
import itertools
import logging
import os
import re
import socket
import subprocess
import tempfile
import threading
import time

CONTROL_PATH = "~/.ssh/plot_hub-%C"  # (the name from before there were several hubs: open connections stay valid)
SSH_BASE = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=30",
            "-o", f"ControlPath={CONTROL_PATH}"]
MASTER_HINT = f"ssh -o ControlMaster=yes -o ControlPath={CONTROL_PATH} -o ControlPersist=yes -fN"
AT_ONCE = 6  # commands of this process at a time in a machine's connection (sshd lets 10 in; another shipyard, plot_hub have theirs)
LONG = 3  # of these, what may take long: the others always get through
OPENING = 45  # s to wait for another shipyard here that is opening the connection
WAIT_FIRST = 600  # s in line, at most, of what goes first: a submit fails its attempts if it gives up
# What a command's ssh runs instead of a login (its ProxyCommand), and says so
NOT_SHARED = "shipyard: not in the shared connection"
NO_LOGIN = f"sh -c 'echo \"{NOT_SHARED}\" >&2; exit 1'"
# What ssh says besides when its jump host's ssh ended: the reason is what that said
JUMP_ENDED = re.compile(r"(?:kex_exchange_identification: .*|(?:Connection|banner exchange: Connection).* UNKNOWN port 65535.*)\s*")
log = logging.getLogger("shipyard")


class Disconnected(RuntimeError):
  """The target was disconnected in the hub: no ssh calls until it is connected again."""


class NoAnswer(RuntimeError):
  """ssh itself failed (no connection, or it broke): what the script did is not known."""


class Busy(NoAnswer):
  """No place in the machine's connection within the time there was: nothing ran there. The connection is fine."""


class Cancelled(Exception):
  """No longer wanted while it waited for a place: nothing ran."""


class NotIn(Exception):
  """The ssh of a command did not get into the shared connection, nothing ran on the machine: it is full, or there is none."""

  def __init__(self, full: bool):
    super().__init__("full" if full else "closed")
    self.full = full


def check_in(err: str) -> None:
  """What the ssh of a command said as it failed: NotIn, if it did not get in. (The connection lost just as it asked: whether it
  was in is not known: no NotIn.)"""
  if NOT_SHARED in err and not re.search(r"mux_client_request_session: read from master failed", err):
    raise NotIn("Session open refused by peer" in err)


class Line:
  """The places in one connection, for the commands of this process."""

  def __init__(self):
    self.cond, self.count = threading.Condition(), itertools.count()
    self.lock = threading.Lock()  # (opening or closing the connection: opening)
    self.failed = (float("-inf"), "")  # (the last login that did not work: when, why)
    self.busy = self.long = 0
    self.waiting: list[tuple] = []  # (0: goes first, else 1; its number; whether it may take long), in this order

  def may(self, me) -> bool:
    """Whether me's turn has come: a place is free, and nobody before it could take it."""
    return self.busy < AT_ONCE and next((w for w in self.waiting if not w[2] or self.long < LONG), None) == me

  @contextlib.contextmanager
  def place(self, first=False, long=False, until=None, cancelled=None):
    """One of the places, held; waited for until then (time.monotonic(); None: as long as it takes): else Busy."""
    me = (0 if first else 1, next(self.count), long)
    with self.cond:
      self.waiting = sorted([*self.waiting, me])
      try:
        while not self.may(me):
          if cancelled and cancelled():
            raise Cancelled
          left = None if until is None else until - time.monotonic()
          if left is not None and left <= 0:
            raise Busy(f"{self.busy} other commands of shipyard's are under way there, and this one waited for its turn too long")
          self.cond.wait(min(left or 60, 0.5 if cancelled else 60))
        self.busy += 1
        self.long += long
      finally:
        self.waiting.remove(me)
        self.cond.notify_all()
    try:
      yield
    finally:
      with self.cond:
        self.busy -= 1
        self.long -= long
        self.cond.notify_all()


_lines: dict[str, Line] = {}
_lines_lock = threading.Lock()


def line_of(path) -> Line:
  """The line of a connection (its socket): two machines on one host share it."""
  with _lines_lock:
    return _lines.setdefault(path, Line())


class OneConnection:
  """The connection to an ssh host. Needs name, host, disconnected and a hub, as SshTarget (hub.py)."""

  hub = name = host = None
  disconnected = False
  first = False  # (set by what submits jobs: its commands go before others')

  def off(self) -> bool:
    """Whether it is disconnected in the hub by now (this one may be from before)."""
    return self.disconnected

  def socket_path(self) -> str:
    """The shared connection's socket: CONTROL_PATH as ssh fills it in. (%C has the jump host in it, which through does without:
    asked of ssh as it would log in. Some ms, nothing goes out.)"""
    r = subprocess.run([*SSH_BASE, "-G", self.host], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=30)
    m = re.search(r"^controlpath (.+)$", r.stdout, re.M)
    if r.returncode or not m:  # (e.g. a mistake in ~/.ssh/config)
      err = r.stderr.strip() or "ssh -G says no controlpath"
      self.hub.contact_failed(self.name, err)
      raise NoAnswer(f"{self.name}: {err}")
    return m[1]

  @staticmethod
  def through(path) -> list[str]:
    """ssh, up to its host, for a command: by the shared connection, or not at all (NO_LOGIN; ControlPersist=no: else ssh
    keeps to itself what that says)."""
    return ["ssh", "-o", "BatchMode=yes", "-o", f"ControlPath={path.replace('%', '%%')}", "-o", "ControlMaster=no",
            "-o", "ControlPersist=no", "-o", f"ProxyCommand={NO_LOGIN}"]

  def in_line(self, run, long=False, wait=None, cancelled=None):
    """run(ssh), what a command does, with a place in the machine's line; ssh: up to the host (through). It raises NotIn
    (check_in) when that did not get in: a full connection is waited for, one not there opened, and run is called again.
    wait: s for all of this, at most, before it runs (None: as long as it takes); then Busy."""
    path = self.socket_path()
    if self.first:
      long, wait = False, None if wait is None else max(wait, WAIT_FIRST)
    until = None if wait is None else time.monotonic() + wait
    try:
      with line_of(path).place(self.first, long, until, cancelled):
        pause, opened = 0.25, 0
        while True:
          try:
            return run(self.through(path))
          except NotIn as e:
            if e.full:
              if until is not None and time.monotonic() + pause > until:
                raise Busy("as many commands are under way there as it lets into one connection, and none ended in time") from None
              if cancelled and cancelled():
                raise Cancelled from None
              if pause == 0.25:
                log.info(f"{self.name}: its connection has as many commands under way as it lets in: this one waits")
              time.sleep(pause)
              pause = min(pause * 1.6, 1 if self.first else 5)
            elif opened == 2:
              raise NoAnswer("the shared connection closes again at once") from None
            else:
              self.open_shared(path)
              opened += 1
    except (Busy, NoAnswer) as e:
      raise type(e)(e if str(e).startswith(f"{self.name}: ") else f"{self.name}: {e}") from None

  # opening and closing it
  @contextlib.contextmanager
  def opening(self, path=None):
    """Held while the connection is opened or closed, by one at a time: of the threads here, and of all shipyards here (who has
    the name: an abstract socket, no file, gone with its process; Linux has them). Two logins at once: one of them would stay
    open, used by nobody."""
    path = path or self.socket_path()
    name = f"\0shipyard-{os.getuid()}-{hashlib.sha256(path.encode()).hexdigest()[:32]}"
    with line_of(path).lock, socket.socket(socket.AF_UNIX) as mine:
      until = time.monotonic() + OPENING
      while True:
        try:
          mine.bind(name)
        except OSError as e:
          if e.errno == errno.EADDRINUSE:
            if time.monotonic() > until:
              raise NoAnswer(f"{self.name}: another shipyard here is connecting to it") from None
            time.sleep(0.2)
            continue
        break
      yield path

  def connected(self) -> int | None:
    """The pid of the shared ssh connection if it is open (asks the local master, never logs in)."""
    try:
      r = subprocess.run([*SSH_BASE, "-O", "check", self.host], capture_output=True, timeout=5)
    except subprocess.TimeoutExpired:
      return None
    m = re.search(rb"pid=(\d+)", r.stderr)
    return (int(m[1]) if m else 0) if r.returncode == 0 else None

  @staticmethod
  def clear_socket(path) -> str:
    """(opening, not connected) A socket nobody listens at any more (its ssh was killed) removed: ssh would log in, but not
    share it. Why it cannot be, else ""."""
    with socket.socket(socket.AF_UNIX) as s:
      s.settimeout(5)
      try:
        s.connect(path)
      except ConnectionRefusedError:
        with contextlib.suppress(FileNotFoundError):
          os.unlink(path)
      except FileNotFoundError:
        pass
      except OSError as e:
        return f"its shared connection ({path}) does not answer: {e}"
      else:
        return f"its shared connection ({path}) does not answer"
    return ""

  def login(self, path, persist) -> str:
    """(opening, not connected) The one login there is: the shared connection, kept (persist: ControlPersist) in the background.
    Without prompts (BatchMode). Why it did not work, else "". (With ControlPersist ssh keeps to itself what the ssh to a jump
    host says, e.g. that it does not take the key: tried once more without; -fN keeps that one too.)"""
    msg = ""
    for keep in (persist, "no"):
      if stuck := self.clear_socket(path):
        return stuck
      with tempfile.TemporaryFile() as err:  # ssh -f keeps running: no pipes it would hold open
        r = subprocess.run([*SSH_BASE, "-o", "ControlMaster=yes", "-o", f"ControlPersist={keep}", "-fN", self.host],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, timeout=30)
        err.seek(0)
        msg = err.read().decode(errors="replace").strip()
        msg = "\n".join(ln for ln in msg.splitlines() if not JUMP_ENDED.fullmatch(ln)).strip() or msg
      # (ssh may complain and be connected: what counts is whether a connection is open now)
      for _ in range(1 if r.returncode else 10):
        if self.connected() is not None:
          return ""
        time.sleep(0.3)
      if any(x in msg for x in ("Permission denied", "Could not resolve", "disabling multiplexing")):
        break
    return msg or f"exit code {r.returncode}"

  def open_shared(self, path) -> None:
    """A command found no shared connection: opened (30 minutes after the last command it ends by itself), unless another did
    meanwhile. One that failed while this one waited: its error, not a login each."""
    line, began = line_of(path), time.monotonic()
    with self.opening(path):
      if self.connected() is not None:
        return
      if self.off():
        raise Disconnected(f"{self.name} is disconnected (connect it in the connection overlay)")
      if line.failed[0] > began:
        raise NoAnswer(line.failed[1])
      try:
        err = self.login(path, "30m")
      except subprocess.TimeoutExpired as e:
        err = f"no answer within {e.timeout} s"
      if err:
        line.failed = time.monotonic(), err
        self.hub.contact_failed(self.name, err)
        raise NoAnswer(err)

  def connect(self) -> str:
    """Open the shared connection, kept until disconnected. Without prompts (BatchMode): a host
    that needs a password or MFA must be connected in a terminal (MASTER_HINT)."""
    with self.opening() as path:
      if self.connected() is not None:
        return "Already connected."
      err = self.login(path, "yes")
    if not err:
      return f"Connected to {self.host}."
    self.hub.contact_failed(self.name, err)
    why = err.splitlines()[-1].strip().rstrip(".")  # (before it: the login banner, all of it in contact)
    raise RuntimeError(f"Connecting to {self.host} failed: {why}. If it needs a password "
                       f"or MFA, connect in a terminal: {MASTER_HINT} {self.host}")

  def disconnect(self) -> str:
    """Close the shared connection and wait until it is gone (a new one must not meet the old one)."""
    with self.opening():
      if self.connected() is None:
        return "Not connected."
      r = subprocess.run([*SSH_BASE, "-O", "exit", self.host], capture_output=True, timeout=15)
      if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or f"exit code {r.returncode}")
      for _ in range(20):
        if self.connected() is None:
          break
        time.sleep(0.25)
      time.sleep(0.5)  # it removes its socket when it is done
      return f"Disconnected from {self.host}."
