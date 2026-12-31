"""Test support: a sandbox with its own HOME, configuration, state, machine and code.

Nothing here touches the real ~/.shipyard, ~/.config/shipyard or ~/.ssh: every path is under a
temporary directory, HOME included, and the one machine ("local") has no host, so it runs here.
Slurm is faked (tests/fakeslurm): sbatch runs the array's tasks at once in the background.

  sb = Sandbox()                     # config, a git repo of the demo code, a study "demo"
  sb.cli("status")                   # shipyard -c … --state-dir … status (a CompletedProcess)
  y = sb.yard()                      # the Yard in this process (for unit tests)
  with sb.server() as url: ...       # shipyard serve on a free port (no token)
  sb.close()                         # removes it all
"""

from __future__ import annotations
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"
FAKESLURM = Path(__file__).resolve().parent / "fakeslurm"
if str(SRC) not in sys.path:
  sys.path.insert(0, str(SRC))

GIT_ENV = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_NAME": "Test",
           "GIT_COMMITTER_EMAIL": "test@example.invalid", "GIT_CONFIG_NOSYSTEM": "1"}

DEMO_CMAKE = """\
cmake_minimum_required(VERSION 3.16)
project(demo CXX)
add_executable(demo main.cpp)
install(TARGETS demo)
"""

# demo --n N: prints a line the study captures (time: …), and writes out.txt
DEMO_MAIN = """\
#include <cstdio>
#include <cstdlib>
#include <cstring>
int main(int argc, char **argv) {
  int n = 1;
  for (int i = 1; i + 1 < argc; ++i) if (!std::strcmp(argv[i], "--n")) n = std::atoi(argv[i + 1]);
  std::printf("demo n=%d\\n", n);
  std::printf("time: %.3f\\n", 0.5 * n);
  if (FILE *f = std::fopen("out.txt", "w")) { std::fprintf(f, "%d\\n", n); std::fclose(f); }
  return 0;
}
"""

DEMO_JOB = """\
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --time=00:05:00
{env}
{launcher} {prefix}/bin/demo --n {n}
"""


# ssh of a machine that does not answer (slow_ssh): the shared connection asked about (-O) is not there; a login waits until
# the file go is there, then fails as ssh does; with a file answer, that is what the machine prints (file: of what asks for a
# file of a run). Each login is a line of calls
SLOW_SSH = """\
#!/bin/sh
d=$(dirname "$0")
for a in "$@"; do [ "$a" = "-G" ] && { echo "controlpath $d/none"; exit 0; }; [ "$a" = "-O" ] && { echo "Control socket connect(x): No such file or directory" >&2; exit 255; }; done
echo login >> "$d/calls"
case "$(cat)" in *NOFILE*) a="$d/file";; *) a="$d/answer";; esac  # (a run's file; the rest)
[ -e "$a" ] && { cat "$a"; exit 0; }
while [ ! -e "$d/go" ]; do sleep 0.05; done
echo "ssh: connect to host far.invalid port 22: Connection timed out" >&2
exit 255
"""


def free_port() -> int:
  with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    return s.getsockname()[1]


def git(*args, cwd):
  subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env={**os.environ, **GIT_ENV})


class Sandbox:
  """A configuration of one machine (local, environment default, fake Slurm) and one code (demo, CMake),
  with a study demo (axis n = [1, 2]), all under a temporary directory."""

  def __init__(self, study=True):
    self.tmp = Path(tempfile.mkdtemp(prefix="shipyard-test-")).resolve()
    self.home, self.state, self.cfg_dir = self.tmp / "home", self.tmp / "state", self.tmp / "cfg"
    self.root, self.code, self.slurm = self.tmp / "root", self.tmp / "demo", self.tmp / "slurm"
    self.studies = self.cfg_dir / "studies"
    self.path_first: list[str] = []  # (directories before the fake Slurm in PATH: slow_ssh)
    for d in (self.home, self.state, self.cfg_dir / "machines", self.cfg_dir / "codes", self.root, self.slurm,
              self.studies):
      d.mkdir(parents=True)
    self.config = self.cfg_dir / "shipyard.toml"
    self.config.write_text('studies = ["studies/*/study.toml"]\n')
    self.write("machines/local.toml", f"""\
      [machines.local]
      root = "{self.root}"
      jobs = 2
      run = {{ scheduler = "slurm", launch = "srun" }}
      [machines.local.envs.default]
      """)
    self.write("codes/demo.toml", f"""\
      [codes.demo]
      path = "{self.code}"
      machines = ["local"]
      build_system = "cmake"
      build_type = "Release"
      """)
    self.code.mkdir()
    (self.code / "CMakeLists.txt").write_text(DEMO_CMAKE)
    (self.code / "main.cpp").write_text(DEMO_MAIN)
    git("init", "-q", "-b", "main", cwd=self.code)
    git("add", "-A", cwd=self.code)
    git("commit", "-q", "-m", "demo", cwd=self.code)
    if study:
      self.add_study("demo")

  # files
  def write(self, rel: str, text: str) -> Path:
    """A file under the configuration directory (text dedented)."""
    p = self.cfg_dir / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text))
    return p

  def set_title(self, kind: str, id_: str, title: str) -> Path:
    """title = "TITLE" under the [KIND.ID] header of KIND/ID.toml (the rest of the file as it is)."""
    p, head = self.cfg_dir / kind / f"{id_}.toml", f"[{kind}.{id_}]\n"
    text = p.read_text()
    assert head in text, f"no {head.strip()} in {p}"
    p.write_text(text.replace(head, head + f"title = {json.dumps(title)}\n", 1))
    return p

  def add_study(self, name: str, toml: str | None = None, script: str = DEMO_JOB) -> Path:
    """A study in studies/NAME (default: code demo on local%default, axis n = [1, 2], job.sh)."""
    d = self.studies / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.sh").write_text(script)
    (d / "study.toml").write_text(textwrap.dedent(toml) if toml else textwrap.dedent(f"""\
      name = "{name}"
      code = "demo"
      targets = ["local%default"]
      script = "job.sh"

      [axes]
      n = [1, 2]
      """))
    return d

  @staticmethod
  def add_run(y, study: str, slug: str, state="completed", **cols) -> int:
    """A run of the study's point slug (repeat 1) in the Yard y's state, as it would be submitted now (its
    fingerprint the one now): its id. Changing the job script after makes it outdated. cols: further columns of its row."""
    s = y.study(study)
    r = next(x for x in y.runs_of(s)[0] if x["point"]["slug"] == slug)
    from shipyard.runs.helpers import run_fp
    from shipyard.studies import own_point
    m = y.machine(r["target"])
    root = y.root(m, resolve=False) or m.root_expr
    fp = run_fp(y.resolve_run(s, {"id": "new", "target": r["target"], "instance": r["instance"], "rep": 1, "res": {}, "point": r["point"]}, root, None), root)
    p, own = r["point"], (own_point if s.size_alias else lambda v: v)  # (as submit writes it: no {global_size})
    row = {"study": s.name, "target": r["target"], "pkey": p["key"], "rep": 1, "slug": slug, "point": json.dumps(own(p["values"])),
           "points": json.dumps([{"slug": x["slug"], "values": own(x["values"])} for x in p["subs"]]) if p.get("subs") else None,
           "variant": r["instance"], "state": state, "run_env": json.dumps({"fp": fp}), "finished": 1, **cols}
    return y.x(f"INSERT INTO runs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))[0]

  @staticmethod
  def add_attempt(y, study: str, slug: str, rep=1, state="completed", target=None, batch=None, job=None, **cols) -> int:
    """An attempt of the data point slug (on target; default its first) in the slot rep, in the Yard y's state, as it would run
    now (its fingerprint the one now): its id. batch: its Run (none: a new one); job: its job (none: a new one of that
    Run, Slurm's id 9000+its id). cols: further columns of its row. What it ran kept as a submitted one keeps it (keep_what)."""
    s = y.study(study)
    p = next(x for x in y.data_points(s)[0] if x["slug"] == slug and target in (None, x["target"]))
    if batch is None:
      batch = y.x("INSERT INTO batches (study, kind, created) VALUES (?, 'collect', ?)", (s.name, 1.0))[0]
    if job is None:
      job = y.x("INSERT INTO jobs (study, target, batch, kind, state) VALUES (?, ?, ?, 'repeat', ?)", (s.name, p["target"], batch, "completed"))[0]
      y.x("UPDATE jobs SET job=? WHERE id=?", (str(9000 + job), job))
    row = {"study": s.name, "target": p["target"], "pkey": p["key"], "slug": slug, "point": json.dumps(p["values"]), "rep": rep, "warm": int(rep <= s.warmup),
           "job": job, "variant": p["instance"], "state": state, "run_env": json.dumps({"fp": p["fp"], "parts": p["parts"] and y.keep_what(s, p)}), "finished": 1, **cols}
    return y.x(f"INSERT INTO attempts ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))[0]

  # running shipyard
  def env(self, **extra) -> dict:
    """The environment for shipyard in this sandbox: its HOME, the fake Slurm first in PATH."""
    return {**os.environ, **GIT_ENV, "HOME": str(self.home), "FAKESLURM_STATE": str(self.slurm),
            "PATH": ":".join([*self.path_first, str(FAKESLURM), os.environ.get("PATH", "/usr/bin:/bin")]), "SHIPYARD_CONFIG": str(self.config),
            "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1", "https_proxy": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": "", **extra}  # (nothing goes out: push.py)

  def slow_ssh(self) -> Path:
    """An ssh first in PATH of a machine that does not answer (SLOW_SSH): its directory (go, answer, calls)."""
    d = self.tmp / "slowssh"
    d.mkdir(exist_ok=True)
    (d / "ssh").write_text(SLOW_SSH)
    (d / "ssh").chmod(0o755)
    self.path_first.insert(0, str(d))
    return d

  def logins(self) -> int:
    """How many times slow_ssh's machine was logged into."""
    f = self.tmp / "slowssh" / "calls"
    return len(f.read_text().splitlines()) if f.exists() else 0

  def argv(self, *args) -> list[str]:
    return [sys.executable, "-m", "shipyard", "-c", str(self.config), "--state-dir", str(self.state), *map(str, args)]

  def cli(self, *args, check=True, timeout=300, **env) -> subprocess.CompletedProcess:
    """shipyard ARGS in this sandbox; check: fail on a nonzero exit (with its output)."""
    r = subprocess.run(self.argv(*args), env=self.env(**env), capture_output=True, text=True, timeout=timeout,
                       cwd=self.tmp)
    if check and r.returncode:
      raise AssertionError(f"shipyard {' '.join(map(str, args))}: exit {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r

  @contextmanager
  def patched_env(self):
    """HOME, PATH and FAKESLURM_STATE of this sandbox in this process (for a Yard here)."""
    keys = ("HOME", "PATH", "FAKESLURM_STATE")
    old = {k: os.environ.get(k) for k in keys}
    os.environ.update({k: v for k, v in self.env().items() if k in keys})
    try:
      yield
    finally:
      for k, v in old.items():
        if v is None:
          os.environ.pop(k, None)
        else:
          os.environ[k] = v

  def yard(self):
    """A Yard on this sandbox, in this process. Use it inside `with sb.patched_env():` when it runs
    anything (Path.home(), the fake Slurm)."""
    from shipyard.yard import Yard
    return Yard(self.state, self.config)

  def tailscale(self, says: str, code=0) -> Path:
    """A tailscale first in PATH that says this (a JSON: `serve status --json`'s; {PORT}: the server's) and exits so: its file."""
    d = self.tmp / "faketailscale"
    d.mkdir(exist_ok=True)
    (d / "says").write_text(says)
    (d / "tailscale").write_text(f'#!/bin/sh\necho "$*" >> {d}/calls\nsed "s/{{PORT}}/$(cat {d}/port 2>/dev/null)/g" {d}/says\nexit {code}\n')
    (d / "tailscale").chmod(0o755)
    if str(d) not in self.path_first:
      self.path_first.insert(0, str(d))
    return d / "says"

  @contextmanager
  def server(self, timeout=30, token=False, args=()):
    """shipyard serve on a free port (no access token, unless token); yields its URL. Stopped (only it) at the end."""
    port = free_port()
    if (d := self.tmp / "faketailscale").is_dir():
      (d / "port").write_text(str(port))
    log = open(self.tmp / f"serve-{port}.log", "w")
    p = subprocess.Popen(self.argv("serve", "-p", port, *([] if token else ["--no-token"]), *args), env=self.env(), stdout=log,
                         stderr=subprocess.STDOUT, cwd=self.tmp)
    url = f"http://127.0.0.1:{port}"
    try:
      end = time.time() + timeout
      while True:
        try:
          urllib.request.urlopen(url + "/api/state", timeout=5).read()
          break
        except (urllib.error.URLError, ConnectionError, OSError) as e:
          if token and getattr(e, "code", None) == 401:  # (up; it wants the token)
            break
          if p.poll() is not None or time.time() > end:
            raise AssertionError(f"shipyard serve did not start:\n{(self.tmp / f'serve-{port}.log').read_text()}")
          time.sleep(0.2)
      self.url = url
      yield url
    finally:
      p.terminate()
      try:
        p.wait(timeout=10)
      except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
      log.close()

  def server_log(self) -> str:
    return "\n".join(f.read_text() for f in sorted(self.tmp.glob("serve-*.log")))

  # the HTTP API of a running server (sb.server())
  def get(self, path: str, url: str | None = None):
    with urllib.request.urlopen((url or self.url) + path, timeout=60) as r:
      body = r.read()
      return json.loads(body) if r.headers.get_content_type() == "application/json" else body.decode()

  def post(self, path: str, data=None, url: str | None = None, ok=True):
    """POST JSON; the reply's JSON. ok: raise on an HTTP error (with its body), else return (status, body)."""
    req = urllib.request.Request((url or self.url) + path, data=json.dumps(data or {}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
      with urllib.request.urlopen(req, timeout=120) as r:
        body = json.loads(r.read() or b"null")
        return body if ok else (r.status, body)
    except urllib.error.HTTPError as e:
      text = e.read().decode()
      if ok:
        raise AssertionError(f"POST {path}: {e.code} {text}") from None
      try:
        return e.code, json.loads(text)
      except ValueError:
        return e.code, text

  def wait_for(self, what, timeout=120, every=0.5, msg=""):
    """Call what() until it returns something true (returned); fail after timeout seconds."""
    end, last = time.time() + timeout, None
    while time.time() < end:
      last = what()
      if last:
        return last
      time.sleep(every)
    raise AssertionError(f"timed out after {timeout}s{': ' + msg if msg else ''} (last: {last!r})")

  def wait_jobs(self, timeout=60):
    """Until the fake Slurm has no task running (pending ones, with pend, stay)."""
    self.wait_for(lambda: not [f for f in self.slurm.glob("run_*") if "RUNNING" in f.read_text()], timeout,
                  msg="fake Slurm tasks still running")

  def at_work(self) -> bool:
    """Whether a process still works in the directory or on something in it (Linux; else not known: False)."""
    here = str(self.tmp)
    for p in Path("/proc").glob("[0-9]*"):
      try:
        if os.readlink(p / "cwd").startswith(here) or here in (p / "cmdline").read_bytes().decode(errors="replace"):
          return True
      except OSError:  # (ended, or another user's)
        pass
    return False

  def close(self):
    end = time.time() + 10
    while self.at_work() and time.time() < end:  # (a build a test left running: it would make its directory again)
      time.sleep(0.1)
    shutil.rmtree(self.tmp, ignore_errors=True)
