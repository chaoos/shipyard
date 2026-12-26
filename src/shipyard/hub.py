"""
Shared parts of the hubs (shipyard, and plot_hub.py in the scripts repository, which has its own copy): ssh to the machines over one shared
connection, detached jobs that report through files, and the local web server with its access
token. Standard library only.

ssh runs non-interactively (BatchMode) over a shared connection (ControlMaster) whose socket
all hubs use, so a host connected once (by hand for a password or MFA: MASTER_HINT) serves them all.
"""

from __future__ import annotations
import gzip
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import selectors
import shlex
import subprocess
import sys
import tempfile
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlencode, urlparse

LOOPBACK = ("localhost", "127.0.0.1", "::1")
CONTROL_PATH = "~/.ssh/plot_hub-%C"  # (the name from before there were several hubs: open connections stay valid)
SSH_BASE = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=30",
            "-o", f"ControlPath={CONTROL_PATH}"]
SSH = [*SSH_BASE, "-o", "ControlMaster=auto", "-o", "ControlPersist=30m"]  # shares (or opens) one connection
ARG_MAX = 131072  # bytes of one argument of a command (Linux): a longer script goes to bash's stdin here too, as over ssh
MASTER_HINT = f"ssh -o ControlMaster=yes -o ControlPath={CONTROL_PATH} -o ControlPersist=yes -fN"
EOF = "PLOT_HUB_EOF"  # here-document delimiter in the scripts sent to the machines
HEARTBEAT_STALE = 90  # s without a heartbeat: the job is lost (killed, machine rebooted)

# Prefixes every line (and every \r segment, e.g. of a progress bar) of a job's output with the time,
# passing it on at once. Runs on the target with its system python3.
TIMESTAMPER = r"""import os, re, sys, time
start = True
while True:
  data = os.read(0, 65536)
  if not data:
    break
  out = bytearray()
  for part in re.split(rb"([\r\n])", data):
    if part in (b"\r", b"\n"):
      out += part
      start = True
    elif part:
      if start:
        out += time.strftime("%Y-%m-%d %H:%M:%S ").encode()
        start = False
      out += part
  os.write(1, out)
"""


def job_script(wrapper: str = "") -> str:
  """job.sh of a detached job, run in its job directory next to cmd.sh and ts.py (TIMESTAMPER)."""
  return f"""# Runs the command in its own process group and reports through files here, so that any
# login node of the target can follow it: heartbeat (touched while running), exit (the exit
# code at the end); a file cancel stops it (TERM, KILL after 15 s). Its output goes to log,
# each line with the time (without python3: as it is).
if command -v python3 > /dev/null 2>&1; then exec 3> >(python3 -I -u ts.py >> log); ts=$!; else exec 3>> log; ts=; fi
setsid {wrapper} bash -l cmd.sh >&3 2>&3 < /dev/null &
job=$!
echo "$job" > session  # (the command leads a session of its own: its processes, e.g. for their memory)
n=0
while kill -0 "$job" 2>/dev/null; do
  touch heartbeat
  if [ -e cancel ]; then
    [ $n = 0 ] && kill -TERM -- -"$job" 2>/dev/null
    n=$((n + 1))
    [ $n = 8 ] && kill -KILL -- -"$job" 2>/dev/null
  fi
  sleep 2
done
wait "$job"
rc=$?
exec 3>&-  # the timestamper ends once it has written everything
[ -n "$ts" ] && for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$ts" 2>/dev/null || break; sleep 0.2; done
echo $rc > exit.tmp && mv exit.tmp exit
"""


def job_state_sh(d: str) -> str:
  """Shell that prints the state of the job in directory d (quoted): its exit code, running or lost."""
  fresh = f'[ $(( $(date +%s) - $(stat -c %Y {d}/heartbeat) )) -lt {HEARTBEAT_STALE} ]'
  return (f'$(if [ -s {d}/exit ]; then cat {d}/exit; elif [ -e {d}/heartbeat ]; then {fresh} && echo running '
          f'|| echo lost; else echo lost; fi)')


class NotFound(Exception):
  """A 404; its message is the whole error ('No build 12')."""


class Conflict(Exception):
  """A 409: what was asked for no longer fits what is there (extra: sent along, e.g. what is there now)."""

  def __init__(self, msg, **extra):
    super().__init__(msg)
    self.extra = extra


class Disconnected(RuntimeError):
  """The target was disconnected in the hub: no ssh calls until it is connected again."""


class NoAnswer(RuntimeError):
  """ssh itself failed (no connection, or it broke): what the script did is not known."""


def git(*args, cwd=None, timeout=120, env=None) -> str:
  env = dict(os.environ, GIT_TERMINAL_PROMPT="0", **(env or {}))
  r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
  if r.returncode:
    raise RuntimeError(f"git {args[0]}: {(r.stderr or r.stdout).strip()}")
  return r.stdout.strip()


# --- Machines over ssh ----------------------------------------------------------------------------

class Output:
  """What a command writes, for a reader (read, as a file's), as it comes: nothing of it kept. No byte for timeout s:
  TimeoutExpired."""

  def __init__(self, p, timeout):
    self.p, self.timeout = p, timeout
    self.buf, self.ended = b"", False

  def fill(self) -> bool:
    """Whether there is more (waits for it)."""
    if not self.buf and not self.ended:
      with selectors.DefaultSelector() as sel:
        sel.register(self.p.stdout, selectors.EVENT_READ)
        if not sel.select(self.timeout):
          raise subprocess.TimeoutExpired(self.p.args, self.timeout)
      self.buf = os.read(self.p.stdout.fileno(), 65536)
      self.ended = not self.buf
    return not self.ended

  def read(self, n=65536) -> bytes:
    self.fill()
    out, self.buf = self.buf[:n], self.buf[n:]
    return out


class SshTarget:
  """This machine (no host) or an ssh host. Needs name, host, local and disconnected, and a hub
  with contact_ok(name) and contact_failed(name, error)."""

  hub = name = host = None
  local = disconnected = False

  def sh(self, script, data: bytes | None = None, timeout=60, env: dict | None = None) -> bytes:
    """Run a bash script on the target (data goes to stdin, then the script must be one line). env: variables
    for the script (not in any command line: over ssh, in the script on stdin; not with data)."""
    if self.disconnected and not self.local:
      raise Disconnected(f"{self.name} is disconnected (connect it in the connection overlay)")
    if env and not self.local:
      assert data is None
      script = "".join(f"export {k}={shlex.quote(v)}\n" for k, v in env.items()) + script
    if self.local:
      cmd, inp = ["bash", "-c", script], data
      if data is None and len(script) * 4 >= ARG_MAX and len(script.encode()) >= ARG_MAX:
        cmd, inp = ["bash", "-s"], script.encode()
    elif data is None:
      cmd, inp = [*SSH, self.host, "bash -s"], script.encode()
    else:
      cmd, inp = [*SSH, self.host, "bash -c " + shlex.quote(script)], data
    kw = {"input": inp} if inp is not None else {"stdin": subprocess.DEVNULL}
    try:
      r = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=Path.home(),
                         env={**os.environ, **env} if env and self.local else None, **kw)
    except subprocess.TimeoutExpired:
      if not self.local:
        self.hub.contact_failed(self.name, f"no answer within {timeout} s")
      raise
    if r.returncode:
      err = r.stderr.decode(errors="replace").strip() or f"exit code {r.returncode}"
      if not self.local and r.returncode == 255:  # ssh itself failed (a command failing is no connection problem)
        self.hub.contact_failed(self.name, err)
        raise NoAnswer(f"{self.name}: {err}")
      raise RuntimeError(f"{self.name}: {err}")
    if not self.local:
      self.hub.contact_ok(self.name)
    return r.stdout

  def sh_stream(self, script, read, timeout=60) -> str:
    """Run a bash script on the target, what it prints passed on as it comes, whatever its size: read(out: Output)
    reads it. Errors as sh's, also when it failed midway (read may have had a part of it then); an error of read's
    ends the script. timeout: s without a byte from it (not of the whole: one that still comes is not cut off).
    What it wrote to stderr (the end of it)."""
    if self.disconnected and not self.local:
      raise Disconnected(f"{self.name} is disconnected (connect it in the connection overlay)")
    # (stderr and the script in files: no pipe that fills while the other is read)
    with tempfile.TemporaryFile() as err, tempfile.TemporaryFile() as inp:
      if not self.local:
        inp.write(script.encode())
        inp.seek(0)
      p = subprocess.Popen(["bash", "-c", script] if self.local else [*SSH, self.host, "bash -s"], stdin=inp, bufsize=0,
                           stdout=subprocess.PIPE, stderr=err, cwd=Path.home(), start_new_session=self.local)
      out, failed = Output(p, timeout), None
      try:
        try:
          read(out)
          while out.fill():  # (what it did not read: the padding of an archive)
            out.buf = b""
        except subprocess.TimeoutExpired:
          raise
        except Exception as e:
          if not out.ended:
            raise
          failed = e  # (it had all there was: the command's own error first, if it has one)
        rc = p.wait(timeout)
      except subprocess.TimeoutExpired:
        if not self.local:
          self.hub.contact_failed(self.name, f"no answer within {timeout} s")
        raise
      finally:
        p.stdout.close()  # (one on a machine ends by it: nobody reads what it writes)
        if p.returncode is None:
          try:
            os.killpg(p.pid, 9) if self.local else p.kill()
          except OSError:
            pass
          p.wait()
      err.seek(max(0, err.seek(0, 2) - 65536))
      said = err.read().decode(errors="replace").strip()
    if rc:
      msg = said[-4000:] or f"exit code {rc}"
      if not self.local and rc == 255:
        self.hub.contact_failed(self.name, msg)
      raise RuntimeError(f"{self.name}: {msg}")
    if not self.local:
      self.hub.contact_ok(self.name)
    if failed:
      raise failed
    return said

  def sh_lines(self, script, on_line, cancelled=lambda: False, timeout=86400) -> bool:
    """Run a bash script on the target, each line it prints passed to on_line as it comes. cancelled(): checked
    while it runs; true: the script is stopped (its process group, there too) and this returns False."""
    if self.disconnected and not self.local:
      raise Disconnected(f"{self.name} is disconnected (connect it in the connection overlay)")
    # (the script's process group, to stop it: its first line, pgid N)
    script = "echo pgid $(ps -o pgid= $$ | tr -d ' ')\n" + script
    cmd = ["bash", "-s"] if self.local else [*SSH, self.host, "bash -s"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=Path.home(),
                         start_new_session=self.local)
    p.stdin.write(script.encode()); p.stdin.close()
    sel, buf, pgid, err, start = selectors.DefaultSelector(), b"", None, b"", time.time()
    sel.register(p.stdout, selectors.EVENT_READ); sel.register(p.stderr, selectors.EVENT_READ)
    stop = False
    try:
      while sel.get_map():
        if cancelled() or time.time() - start > timeout:
          stop = True
          break
        for k, _ in sel.select(0.5):
          data = os.read(k.fd, 65536)
          if not data:
            sel.unregister(k.fileobj)
            continue
          if k.fileobj is p.stderr:
            err = (err + data)[-4000:]
            continue
          buf += data
          *lines, buf = buf.split(b"\n")
          for line in lines:
            text = line.decode(errors="replace")
            if pgid is None and text.startswith("pgid "):
              pgid = text[5:].strip()
            else:
              on_line(text)
    finally:
      sel.close(); p.stdout.close(); p.stderr.close()
    if stop:
      try:
        if self.local:  # (a session of its own: its process group is its pid, the pgid line read or not yet)
          os.killpg(p.pid, 15)
        elif pgid and pgid.isdigit():
          subprocess.run([*SSH, self.host, f"kill -TERM -- -{pgid} 2>/dev/null; true"], capture_output=True, timeout=30)
      except (OSError, subprocess.TimeoutExpired):
        pass
      try:
        p.wait(5)  # (its traps: what it made there removed)
      except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
      return False
    if buf:
      on_line(buf.decode(errors="replace"))
    rc = p.wait()
    if rc:
      msg = err.decode(errors="replace").strip() or f"exit code {rc}"
      if not self.local and rc == 255:
        self.hub.contact_failed(self.name, msg)
      raise RuntimeError(f"{self.name}: {msg}")
    if not self.local:
      self.hub.contact_ok(self.name)
    return True

  def connected(self) -> int | None:
    """The pid of the shared ssh connection if it is open (asks the local master, never logs in)."""
    try:
      r = subprocess.run([*SSH, "-O", "check", self.host], capture_output=True, timeout=5)
    except subprocess.TimeoutExpired:
      return None
    m = re.search(rb"pid=(\d+)", r.stderr)
    return (int(m[1]) if m else 0) if r.returncode == 0 else None

  def connect(self) -> str:
    """Open the shared connection, kept until disconnected. Without prompts (BatchMode): a host
    that needs a password or MFA must be connected in a terminal (MASTER_HINT)."""
    if self.connected() is not None:
      return "Already connected."
    msg = ""
    for attempt in range(2):
      with tempfile.TemporaryFile() as err:  # ssh -f keeps running: no pipes it would hold open
        r = subprocess.run([*SSH_BASE, "-o", "ControlMaster=yes", "-o", "ControlPersist=yes", "-fN", self.host],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, timeout=30)
        err.seek(0)
        msg = err.read().decode(errors="replace").strip()
      # ssh may complain about the new master (e.g. another call opened one at the same time, or
      # an old one was still closing): what counts is whether a connection is open now.
      for _ in range(10):
        if self.connected() is not None:
          return f"Connected to {self.host}."
        if r.returncode and "Permission denied" in msg:
          break
        time.sleep(0.3)
      if "Permission denied" in msg or "Could not resolve" in msg:
        break
    self.hub.contact_failed(self.name, msg or f"exit code {r.returncode}")
    why = (msg.splitlines() or [""])[-1].strip().rstrip(".")  # (before it: the login banner, all of it in contact)
    raise RuntimeError(f"Connecting to {self.host} failed: {why or r.returncode}. If it needs a password "
                       f"or MFA, connect in a terminal: {MASTER_HINT} {self.host}")

  def disconnect(self) -> str:
    """Close the shared connection and wait until it is gone (a new one must not meet the old one)."""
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


# --- Web server -----------------------------------------------------------------------------------

LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<link rel="icon" type="image/svg+xml" href="/icon.svg"><link rel="icon" type="image/png" href="/icon.png"><link rel="apple-touch-icon" href="/app-icon-180.png"><link rel="manifest" href="/manifest.webmanifest">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Shipyard"><meta name="apple-mobile-web-app-status-bar-style" content="default"><style>
:root { color-scheme: light dark; --bg: #f7f7f5; --panel: #fff; --fg: #1d1d1f; --muted: #6b6b70; --line: #e2e2de; --accent: #2f5fd0; --err: #b42318; }
@media (prefers-color-scheme: dark) { :root { --bg: #161618; --panel: #1f1f22; --fg: #e8e8ea; --muted: #9a9aa2; --line: #333338; --accent: #6f95f0; --err: #ff8a7a; } }
body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: var(--bg); color: var(--fg); font: 14px/1.45 system-ui, sans-serif; }
form { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 22px; width: min(420px, calc(100vw - 32px)); }
h1 { font-size: 18px; margin: 0 0 6px; } p { color: var(--muted); margin: 0 0 14px; } .err { color: var(--err); }
input, button { font: inherit; padding: 7px 10px; border-radius: 6px; border: 1px solid var(--line); background: var(--panel); color: var(--fg); }
input { width: 100%; box-sizing: border-box; margin-bottom: 10px; font-family: ui-monospace, Menlo, monospace; }
button { background: var(--accent); border-color: var(--accent); color: #fff; cursor: pointer; }
.ph { display: none; }
@media (max-width: 700px), (max-height: 500px) and (pointer: coarse) { input, button { font-size: 16px; min-height: 40px; } form { box-sizing: border-box; } .ph { display: block; } }
@media (pointer: coarse) { .ph { display: block; } }
</style></head><body><form method="get" action="/">
<h1>{title}</h1>{phone}<p>Enter the token that <code>{script}</code> printed in its terminal.</p>{error}
<input name="token" type="password" autocomplete="current-password" placeholder="token" autofocus required>
<button>Open</button></form></body></html>"""


# Types worth compressing (not text/event-stream: written as it comes, never gzipped)
ZIPPABLE = ("application/json", "application/javascript", "image/svg+xml")


def zippable(ctype: str) -> bool:
  t = ctype.split(";")[0].strip().lower()
  return (t.startswith("text/") and t != "text/event-stream") or t in ZIPPABLE


def accepts_gzip(header: str | None) -> bool:
  """Whether an Accept-Encoding takes gzip ('gzip, br', 'gzip;q=0.5'; not 'gzip;q=0')."""
  for part in (header or "").split(","):
    coding, *params = (x.strip() for x in part.split(";"))
    if coding.lower() != "gzip":
      continue
    q = next((x.split("=", 1)[1] for x in params if x.lower().startswith("q=")), "1")
    try:
      return float(q) > 0
    except ValueError:
      return False
  return False


def etag_matches(if_none_match: str | None, etag: str) -> bool:
  """Whether an If-None-Match names etag, in either encoding (its '-gz' one too): '*' names any."""
  plain = lambda t: t.strip().removeprefix("W/").replace('-gz"', '"')
  return any(t.strip() == "*" or plain(t) == plain(etag) for t in (if_none_match or "").split(",") if t.strip())


def body_etag(data: bytes) -> str:
  return '"' + hashlib.sha1(data).hexdigest()[:16] + '"'


class BaseHandler(BaseHTTPRequestHandler):
  """Routes (ROUTES: [(method, regex, function(handler, arg, *groups))]), the access token, and
  the protections of a server that runs commands: Host header, JSON posts only. HTTP/1.1: a connection kept
  for the next request (the page's files: one ssh -L channel, not one each)."""

  protocol_version = "HTTP/1.1"
  timeout = 300  # (s: an idle connection closed)
  disable_nagle_algorithm = True  # (else the body, written after the headers, waits ~40 ms for their ACK)
  ROUTES: list = []
  PUBLIC: list = []  # routes like ROUTES answered without the token: files of the page, no data in them; a phone's sign-in
  PUBLIC_MAX = 4096  # bytes a POST to one of them may have
  ICONS: dict = {}  # {"svg"|"png": (path, content type)}
  TITLE = SCRIPT = ""
  PHONE_HINT = ""  # (HTML of the token prompt, on a phone)
  phone: dict | None = None  # {id, name}: the request is a phone's, signed in by its own key (phones.py), not the token

  @property
  def hub(self):
    return self.server.hub

  @property
  def phones(self):  # (phones.py Phones; None: a server without)
    return getattr(self.server, "phones", None)

  def log_message(self, fmt, *args):
    logging.getLogger(self.server_version).debug(fmt % args)

  def send_json(self, obj, code=200, headers=None):
    data = json.dumps(obj).encode()
    etag = body_etag(data) if code == 200 and self.command == "GET" else None
    self.send_body(data, "application/json", "no-store", etag=etag, code=code, headers=headers)

  def send_body(self, data: bytes, ctype, cache, etag=None, gz=None, code=200, name=None, headers=None):
    """An answer in memory: gzipped (gz if given) when its type compresses, it is over 1 KB and the browser takes
    gzip; with an etag, 304 without a body to a request that has it already (in either encoding). name: its file's.
    headers: {name: value}, further ones."""
    vary = zippable(ctype)
    zipped = vary and len(data) > 1024 and accepts_gzip(self.headers.get("Accept-Encoding"))
    tag = etag and (etag[:-1] + '-gz"' if zipped else etag)
    if etag and etag_matches(self.headers.get("If-None-Match"), etag):
      code, data = 304, b""
    elif zipped:
      data = gz if gz is not None else gzip.compress(data, 6)
    self.send_response(code)
    if code != 304:
      self.send_header("Content-Type", ctype)
      self.send_header("Content-Length", str(len(data)))
      if zipped:
        self.send_header("Content-Encoding", "gzip")
    if name:
      self.disposition(name)
    self.send_header("Cache-Control", cache)
    if vary:
      self.send_header("Vary", "Accept-Encoding")
    if tag:
      self.send_header("ETag", tag)
    for k, v in (headers or {}).items():
      self.send_header(k, v)
    self.end_headers()
    self.wfile.write(data)

  def disposition(self, name, attachment=False):
    ascii_name = re.sub(r'[^\w.+-]', "_", name, flags=re.A)
    self.send_header("Content-Disposition", f'{"attachment" if attachment else "inline"}; filename="{ascii_name}"; '
                                            f"filename*=UTF-8''{quote(name)}")

  def send_path(self, path, ctype, name=None, immutable=False, attachment=False):
    with open(path, "rb") as f:  # (before the headers: a file gone meanwhile is an error, not half an answer)
      name, size = name or Path(path).name, os.fstat(f.fileno()).st_size
      self.send_response(200)
      self.send_header("Content-Type", ctype)
      self.send_header("Content-Length", str(size))
      self.disposition(name, attachment)
      # A versioned URL (?v=mtime&s=size) never changes: the browser keeps it.
      self.send_header("Cache-Control", "max-age=31536000, immutable" if immutable else "no-cache")
      self.end_headers()
      # The length sent, no more: a file still written to must not spill into the next answer.
      while size and (chunk := f.read(min(size, 1 << 20))):
        self.wfile.write(chunk)
        size -= len(chunk)
    if size:
      self.close_connection = True  # (it shrank: the end of the answer is where the connection ends)

  def host_ok(self) -> bool:
    # Against DNS rebinding: a page elsewhere must not drive this server, which runs commands.
    if self.headers.get("Tailscale-Funnel-Request"):  # (set by Tailscale: it came in from the internet, whatever Host it names)
      return False
    if self.server.public:
      return True
    host = self.headers.get("Host", "")
    host = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    host, phones = host.strip("[]").lower(), self.phones
    return host in (*LOOPBACK, *self.server.allowed_hosts) or bool(self.server.token and phones and phones.takes(host))  # (without a token: only a name asked for by --allow-host)

  def do_GET(self):
    self.dispatch("GET")

  def do_POST(self):
    self.dispatch("POST")

  def cookie(self) -> str | None:
    """What this server's cookie holds: the token, or a phone's key."""
    try:
      c = SimpleCookie(self.headers.get("Cookie", "")).get(self.server.cookie)
    except CookieError:
      return None
    return c and c.value

  def own_post(self) -> bool:
    """Whether a POST is one a page elsewhere cannot send: a JSON type is not sent to another origin without a preflight,
    which we never allow (the type itself: 'text/plain; x=application/json' is sent); and what the browser says of its page:
    one of another name in your tailnet, or of another port here, has the cookie with it (the same site)."""
    return self.headers.get_content_type() == "application/json" and self.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none")

  def json_body(self, keep: bool, most: int | None = None) -> dict:
    """The JSON object of a POST (keep: the connection is kept once it is read); most: bytes it may have. ValueError: none, too long."""
    n = int(self.headers.get("Content-Length") or 0)
    if n < 0 or most is not None and n > most:
      raise ValueError("Too long")
    data = self.rfile.read(n)
    self.close_connection = keep
    arg = json.loads(data or b"{}")
    if not isinstance(arg, dict):
      raise ValueError("Expected a JSON object")
    return arg

  def authorized(self, method, url) -> bool:
    """Whether the request carries the token (cookie, or ?token= which then sets the cookie), or a phone's key
    (cookie); otherwise it is answered here: the token prompt for pages, 401 for the API."""
    token, self.phone = self.server.token, None
    if not token:
      self.phone = self.phones.who(self.cookie() or "") if self.phones else None  # (one signed in before: its notifications)
      return True
    given = parse_qs(url.query).get("token", [None])[0] if method == "GET" else None
    if given is not None and hmac.compare_digest(given.encode(), token.encode()):
      rest = urlencode([(k, v) for k, v in parse_qsl(url.query) if k != "token"])
      self.send_response(303)  # drop the token from the address bar
      self.send_header("Location", url.path + ("?" + rest if rest else ""))
      self.send_header("Set-Cookie", f"{self.server.cookie}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000")
      self.send_header("Content-Length", "0")
      self.end_headers()
      return False
    cookie = self.cookie()
    if given is None and cookie and hmac.compare_digest(cookie.encode(), token.encode()):
      return True
    if given is None and cookie and self.phones:
      self.phone = self.phones.who(cookie)
      if self.phone:
        return True
    if method == "GET" and (given is not None or url.path == "/"):
      page = LOGIN_PAGE.replace("{title}", self.TITLE).replace("{script}", self.SCRIPT).replace("{phone}", self.PHONE_HINT)
      data = page.replace("{error}", '<p class="err">Wrong token.</p>' if given is not None else "").encode()
      self.send_response(401 if given is not None else 200)
      self.send_header("Content-Type", "text/html; charset=utf-8")
      self.send_header("Content-Length", str(len(data)))
      self.send_header("Cache-Control", "no-store")
      self.end_headers()
      self.wfile.write(data)
    else:
      self.send_json({"error": "Token required"}, 401)
    return False

  def dispatch(self, method):
    url = urlparse(self.path)
    keep = self.close_connection
    if method == "POST":
      self.close_connection = True  # (until its body is read: what is left of it is no next request)
    try:
      if not self.host_ok():
        return self.send_json({"error": "Forbidden host"}, 403)
      if method == "GET" and (m := re.fullmatch(r"/(?:icon\.(svg|png)|favicon\.ico)", url.path)):  # also on the login page
        icon = self.ICONS.get(m.group(1) or "png")
        if not icon:
          raise NotFound(f"No icon {url.path}")
        return self.send_path(*icon)
      for m, pattern, fn in self.PUBLIC:  # (before the token check)
        if m == method and (match := re.fullmatch(pattern, url.path)):
          if m == "POST" and not self.own_post():
            return self.send_json({"error": "Expected JSON, of shipyard's own page"}, 415)
          arg = self.json_body(keep, self.PUBLIC_MAX) if m == "POST" else {}
          return fn(self, arg, *map(unquote, match.groups()))
      if not self.authorized(method, url):
        return
      if method == "POST":
        if not self.own_post():
          return self.send_json({"error": "Expected JSON, of shipyard's own page"}, 415)
        arg = self.json_body(keep)
      else:
        arg = {k: v[0] for k, v in parse_qs(url.query).items() if k != "token"}
      for m, pattern, fn in self.ROUTES:
        if m == method and (match := re.fullmatch(pattern, url.path)):
          return fn(self, arg, *map(unquote, match.groups()))
      raise NotFound(f"No such address: {url.path}")
    except (BrokenPipeError, ConnectionResetError):
      pass
    except Exception as e:
      self.send_json(*self.error_answer(e))

  def error_answer(self, e: Exception, where=None) -> tuple[dict, int]:
    """What an error of a route is answered with: (its JSON, its status); one not foreseen logged (a 500), where: of what."""
    if isinstance(e, NotFound):
      return {"error": str(e)}, 404
    if isinstance(e, Conflict):
      return {"error": str(e), "conflict": True, **e.extra}, 409
    if isinstance(e, (ValueError, RuntimeError, subprocess.TimeoutExpired)):  # (a FieldError: where, too)
      return {"error": str(e), **{k: v for k in ("path", "step") if (v := getattr(e, k, None)) is not None}}, 400
    logging.getLogger(self.server_version).error(where or f"{self.command} {self.path}", exc_info=e)
    return {"error": f"{type(e).__name__}: {e}"}, 500


def access_token(state_dir: Path, new=False) -> str:
  """The access token, kept in the state directory (only the user may read it) across restarts."""
  f = state_dir / "token"
  if not new and f.exists() and f.read_text().strip():
    return f.read_text().strip()
  token = secrets.token_urlsafe(24)
  f.touch(mode=0o600)
  f.chmod(0o600)
  f.write_text(token + "\n")
  return token


def add_server_args(parser, port: int, state_dir: str | None, what: str = ""):
  """The options of the web server: --port, --host, --allow-host, --state-dir, --new-token, --no-token, -v."""
  parser.add_argument("-p", "--port", type=int, default=port, help=f"Port to listen on (default: {port}).")
  parser.add_argument("--host", default="127.0.0.1",
                      help="Address to listen on (default: 127.0.0.1). Anything else exposes a command runner!")
  parser.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                      help="Also accept requests for this host name, e.g. behind a reverse proxy such as "
                           "tailscale serve (repeatable).")
  if state_dir:  # (None: the program has its own)
    parser.add_argument("--state-dir", type=Path, default=Path(state_dir).expanduser(),
                        help=f"{what} (default: {state_dir}).")
  parser.add_argument("--new-token", action="store_true",
                      help="Replace the access token (kept in the state directory), which logs out every browser and every phone.")
  parser.add_argument("--no-token", action="store_true", help="No access token (anyone who can connect may run commands).")
  parser.add_argument("-v", "--verbose", action="store_true", help="Log every HTTP request.")


def serve(handler, hub, args, name: str, cookie: str, phones=None):
  """Run the web server for hub (with hub.dir) until Ctrl-C, with the options of add_server_args; phones: those signed in
  by a key of their own (phones.py)."""
  sys.setswitchinterval(0.0002)  # (a thread that computes lets one that answers in sooner: 5 ms each time it waited for something)
  log = logging.getLogger(handler.server_version)
  server = ThreadingHTTPServer((args.host, args.port), handler)
  server.daemon_threads = True
  server.hub, server.public, server.phones = hub, args.host not in LOOPBACK, phones
  if phones and args.new_token:  # (every browser logged out: theirs too)
    phones.remove_all()
  server.allowed_hosts = tuple(h.lower() for h in args.allow_host)
  server.token, server.cookie = None if args.no_token else access_token(hub.dir, args.new_token), f"{cookie}_{args.port}"
  if server.token:
    log.info(f"{name} on http://localhost:{args.port}/?token={server.token} (state in {hub.dir})")
  else:
    log.warning(f"{name} on http://localhost:{args.port} WITHOUT a token: anyone who can connect may run commands")
  try:
    server.serve_forever()
  except KeyboardInterrupt:
    pass
