"""The tunnel: downloads of a build go out through shipyard (this computer) instead of from the machine, for
servers that answer this computer but not the machines (e.g. a gitlab that blocks the machines' addresses).

shipyard runs a small HTTP proxy on 127.0.0.1 of this computer. A build with a tunnel gets a port on 127.0.0.1 of
the machine that leads to it: a remote forward on the shared ssh connection (ssh -O forward -R), which must allow it
(AllowTcpForwarding of the machine's sshd; it does by default). The proxy only lets through what the build's tunnel
names (hosts, or all), and only with the build's token (a random password in the proxy URL, in the build's
environment only: other users of the machine reach 127.0.0.1 too). The build's environment points to it:
  hosts: git's http.<url>.proxy for those hosts (GIT_CONFIG_COUNT, git 2.31 or newer): git only;
  all: http_proxy, https_proxy (and upper case; no_proxy localhost): every program that heeds them (curl, wget,
       git, cmake's downloads, pip …).
The tunnel lasts as long as shipyard runs (and the ssh connection), on the node the build starts on (the login node:
a wrapper that runs the build elsewhere, srun …, leaves it behind)."""

from __future__ import annotations
import atexit
import base64
import re
import secrets
import select
import shlex
import socket
import socketserver
import subprocess
import threading

from .common import log
from .oneconn import SSH_BASE

HEALTH = "/shipyard-tunnel"  # (GET it: "shipyard-tunnel ID", whether the port leads to this shipyard)
HEAD_MAX = 65536
IDLE = 600  # (seconds without data: a connection is closed)
# (a build's job, before anything else: whether the tunnel answers where it runs; SHIPYARD_TUNNEL from start_job)
PREFLIGHT = r"""if [ -n "$SHIPYARD_TUNNEL" ]; then
  if (exec 3<>"/dev/tcp/${SHIPYARD_TUNNEL%:*}/${SHIPYARD_TUNNEL##*:}" && printf 'GET /shipyard-tunnel HTTP/1.0\r\n\r\n' >&3 && timeout 10 cat <&3) 2> /dev/null | grep -q shipyard-tunnel; then
    echo "[shipyard] tunnel: $SHIPYARD_TUNNEL_WHAT through shipyard (the proxy on $SHIPYARD_TUNNEL here)"
    if [ "$SHIPYARD_TUNNEL_WHAT" != "all downloads" ]; then
      gv=$(git version 2> /dev/null | awk '{print $3}')
      [ -z "$gv" ] || [ "$(printf '%s\n' 2.31 "$gv" | sort -V | head -n 1)" = 2.31 ] \
        || echo "[shipyard] warning: git $gv here: the tunnel needs git 2.31 or newer (GIT_CONFIG_COUNT); older ones go out directly"
    fi
  else
    echo "[shipyard] warning: the tunnel does not answer on $(hostname) ($SHIPYARD_TUNNEL): the downloads go out directly. It is on the node the build started on; a wrapper that runs the build on another node (srun …) leaves it behind"
  fi
fi
"""


def allowed(allow, host: str, port: int) -> bool:
  """Whether the tunnel lets a connection to host:port through: "all", or a list of hosts (host, *.domain:
  its subdomains; ports 443 and 80, or host:port that one)."""
  if allow == "all":
    return True
  host = host.lower().rstrip(".")
  for a in allow:
    h, _, p = a.lower().partition(":")
    if (port == int(p)) if p else port in (443, 80):
      if host == h or h.startswith("*.") and host.endswith(h[1:]):
        return True
  return False


def env_lines(allow, port: int) -> str:
  """Shell lines that point a build's environment to the tunnel ($t: the token)."""
  url = f"http://shipyard:$t@127.0.0.1:{port}"
  out = [f"export SHIPYARD_TUNNEL=127.0.0.1:{port}"]
  git = []
  if allow == "all":
    out += [f'export http_proxy="{url}" https_proxy="{url}" HTTP_PROXY="{url}" HTTPS_PROXY="{url}"',
            'export no_proxy="localhost,127.0.0.1,::1${no_proxy:+,$no_proxy}" NO_PROXY="localhost,127.0.0.1,::1${NO_PROXY:+,$NO_PROXY}"',
            "export SHIPYARD_TUNNEL_WHAT='all downloads'"]
    git.append(("http.proxyAuthMethod", "basic"))  # (git asks without the password first otherwise)
  else:
    for a in allow:
      for scheme in ("https", "http"):
        git += [(f"http.{scheme}://{a}/.proxy", url), (f"http.{scheme}://{a}/.proxyAuthMethod", "basic")]
    out.append(f"export SHIPYARD_TUNNEL_WHAT={shlex.quote('git to ' + ', '.join(allow))}")
  if git:
    out.append("n=${GIT_CONFIG_COUNT:-0}")
    for k, v in git:
      val = f'"{v}"' if v == url else shlex.quote(v)
      out.append(f'export "GIT_CONFIG_KEY_$n="{shlex.quote(k)} "GIT_CONFIG_VALUE_$n="{val}; n=$((n + 1))')
    out.append("export GIT_CONFIG_COUNT=$n")
  return "\n".join(out) + "\n"


class Proxy(socketserver.ThreadingTCPServer):
  """The proxy: CONNECT host:port (https) and plain http requests, for the holders of a token, to what it allows."""
  daemon_threads = True
  allow_reuse_address = True

  def __init__(self):
    super().__init__(("127.0.0.1", 0), ProxyHandler)
    self.port = self.server_address[1]
    self.id = secrets.token_hex(8)  # (which proxy answers: one of an earlier shipyard is another)
    self.grants: dict[str, tuple] = {}  # token -> (allow, label)
    self.glock = threading.Lock()
    threading.Thread(target=self.serve_forever, daemon=True, name="tunnel").start()

  def grant(self, allow, label) -> str:
    token = secrets.token_hex(16)
    with self.glock:
      self.grants[token] = (allow, label)
    return token

  def holder(self, headers: dict):
    m = re.fullmatch(r"(?i)basic\s+(\S+)", headers.get("proxy-authorization", "").strip())
    if not m:
      return None
    try:
      token = base64.b64decode(m[1]).decode().partition(":")[2]
    except ValueError:
      return None
    with self.glock:
      return self.grants.get(token)


class ProxyHandler(socketserver.BaseRequestHandler):
  def reply(self, status, text="", close=True):
    body = text.encode()
    head = [f"HTTP/1.1 {status}", f"Content-Length: {len(body)}", "Content-Type: text/plain"]
    head += ["Connection: close"] * close + ['Proxy-Authenticate: Basic realm="shipyard"'] * status.startswith("407")
    self.request.sendall("\r\n".join([*head, "", ""]).encode() + body)

  def read_head(self, buf: bytes):
    while b"\r\n\r\n" not in buf:
      if len(buf) > HEAD_MAX:
        return None, b""
      data = self.request.recv(65536)
      if not data:
        return None, b""
      buf += data
    head, rest = buf.split(b"\r\n\r\n", 1)
    return head.decode("latin-1"), rest

  def handle(self):
    self.request.settimeout(60)
    buf = b""
    try:
      for _ in range(5):  # (a 407 first: the client asks again on the same connection)
        head, buf = self.read_head(buf)
        if head is None:
          return
        line, *hl = head.split("\r\n")
        headers = {}
        for h in hl:
          k, _, v = h.partition(":")
          headers[k.strip().lower()] = v.strip()
        parts = line.split()
        if len(parts) != 3:
          return self.reply("400 Bad Request", "bad request line")
        method, target, version = parts
        if method == "GET" and target == HEALTH:
          return self.reply("200 OK", f"shipyard-tunnel {self.server.id}\n")
        grant = self.server.holder(headers)
        if not grant:
          n = int(headers.get("content-length") or 0)
          if n:  # (a body: read past it, or the next request is lost)
            while len(buf) < n:
              data = self.request.recv(65536)
              if not data:
                return
              buf += data
            buf = buf[n:]
          self.reply("407 Proxy Authentication Required", "shipyard tunnel: the build's token is needed\n", close=False)
          continue
        allow, label = grant
        if method == "CONNECT":
          host, _, port = target.rpartition(":")
          host = host.strip("[]")
        else:
          m = re.fullmatch(r"(?i)http://([^/:?#]+|\[[^\]]+\])(?::(\d+))?([^#]*)", target)
          if not m:
            return self.reply("400 Bad Request", "shipyard tunnel: an absolute http:// URL is needed\n")
          host, port, path = m[1].strip("[]"), m[2] or "80", m[3] or "/"
        if not port.isdigit():
          return self.reply("400 Bad Request", "bad port\n")
        port = int(port)
        if not allowed(allow, host, port):
          log.warning(f"tunnel: {label}: {host}:{port} refused (not in its tunnel)")
          return self.reply("403 Forbidden", f"shipyard tunnel: {host}:{port} is not in the tunnel of {label} (the code's tunnel)\n")
        try:
          up = socket.create_connection((host, port), timeout=30)
        except OSError as e:
          log.warning(f"tunnel: {label}: {host}:{port}: {e}")
          return self.reply("502 Bad Gateway", f"shipyard tunnel: {host}:{port}: {e}\n")
        log.info(f"tunnel: {label}: {method} {host}:{port}")
        with up:
          if method == "CONNECT":
            self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
          else:  # (the request as the server expects it: its path, without the proxy's headers, one request only)
            keep = [h for h in hl if h.partition(":")[0].strip().lower() not in ("proxy-authorization", "proxy-connection", "connection", "keep-alive")]
            up.sendall("\r\n".join([f"{method} {path} {version}", *keep, "Connection: close", "", ""]).encode("latin-1"))
          if buf:
            up.sendall(buf)
          self.relay(up)
        return
    except OSError:
      return

  def relay(self, up):
    a, b = self.request, up
    a.settimeout(None); b.settimeout(None)
    peers = {a: b, b: a}
    while peers:
      r, _, _ = select.select(list(peers), [], [], IDLE)
      if not r:
        return
      for s in r:
        try:
          data = s.recv(65536)
        except OSError:
          return
        if not data:  # (one side is done sending: the other may still answer)
          try:
            peers[s].shutdown(socket.SHUT_WR)
          except OSError:
            pass
          del peers[s]
          continue
        try:
          peers[s].sendall(data)
        except OSError:
          return


class Tunnels:
  """Yard: the tunnel of builds (the proxy, and the forwards to it on the machines)."""
  _proxy: Proxy | None = None
  _forwards: dict | None = None  # host -> port on the machine
  _flocks: dict | None = None  # host -> lock (of opening its forward)
  _tlock = threading.Lock()

  def tunnel_proxy(self) -> Proxy:
    with self._tlock:
      if not self._proxy:
        Tunnels._proxy = Proxy()
        Tunnels._forwards, Tunnels._flocks = {}, {}
        atexit.register(self.tunnel_close)
        log.info(f"tunnel: the proxy listens on 127.0.0.1:{self._proxy.port}")
      return self._proxy

  def tunnel_answers(self, m, port) -> bool:
    try:
      out = m.sh(f"(exec 3<>/dev/tcp/127.0.0.1/{port} && printf 'GET {HEALTH} HTTP/1.0\\r\\n\\r\\n' >&3 && timeout 10 cat <&3) 2> /dev/null; true",
                 timeout=30).decode(errors="replace")
    except RuntimeError:
      return False
    return f"shipyard-tunnel {self._proxy.id}" in out

  def tunnel_port(self, m) -> int:
    """The port on the machine that leads to the proxy (opened if needed: a remote forward on the shared
    connection)."""
    p = self.tunnel_proxy()
    if m.local:
      return p.port
    with self._tlock:
      lock = self._flocks.setdefault(m.host, threading.Lock())
    with lock:  # (builds starting at once: one forward)
      return self.tunnel_forward(m, p)

  def tunnel_forward(self, m, p) -> int:
    port = self._forwards.get(m.host)
    if port and self.tunnel_answers(m, port):
      return port
    m.sh("true", timeout=60)  # (the shared connection: open)
    r = subprocess.run([*SSH_BASE, "-O", "forward", "-R", f"127.0.0.1:0:127.0.0.1:{p.port}", m.host], capture_output=True, text=True, timeout=60)
    got = re.findall(r"\d+", r.stdout)
    if r.returncode or not got:
      err = " ".join((r.stderr or r.stdout).split()) or f"exit code {r.returncode}"
      raise RuntimeError(f"tunnel: {m.name} lets shipyard forward no port (its ssh server must allow it: AllowTcpForwarding): {err}")
    port = int(got[-1])
    self._forwards[m.host] = port
    if not self.tunnel_answers(m, port):
      raise RuntimeError(f"tunnel: the forward to shipyard on {m.name} (127.0.0.1:{port}) does not answer")
    log.info(f"tunnel: {m.name}: 127.0.0.1:{port} there leads to the proxy")
    return port

  def tunnel_job(self, m, tunnel, label) -> tuple[str, dict]:
    """Shell lines (and their environment: the token) that point a job's environment to the tunnel."""
    port = self.tunnel_port(m)
    token = self._proxy.grant(tunnel, label)
    return 't="$SHIPYARD_TUNNEL_TOKEN"; unset SHIPYARD_TUNNEL_TOKEN\n' + env_lines(tunnel, port), {"SHIPYARD_TUNNEL_TOKEN": token}

  def tunnel_close(self):
    for host, port in list((self._forwards or {}).items()):
      try:
        subprocess.run([*SSH_BASE, "-O", "cancel", "-R", f"127.0.0.1:{port}:127.0.0.1:{self._proxy.port}", host],
                       capture_output=True, timeout=10)
      except (OSError, subprocess.TimeoutExpired):
        pass
