"""How long the page's answers take (no test: what a test can count is in unit/test_speed_work.py):

  python3 tests/speed.py -c COPY/cfg/shipyard.toml --state-dir COPY/st [STUDY ...]

On a copy of the configuration, the database and the studies only (a plan may write: results anew, the history): each answer
is asked of a server in this process, nothing beside it, no poller: first, made anew (the answers kept dropped: kept.py;
the quickest of three), how many queries of it the database got then, and again (nothing changed).
"""

from __future__ import annotations
import argparse
import http.client
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from shipyard.web import Handler  # noqa: E402
from shipyard.yard import Yard  # noqa: E402

asked: list[str] = []  # the queries since the last answer


def main():
  p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  p.add_argument("-c", "--config", type=Path, required=True)
  p.add_argument("--state-dir", type=Path, required=True)
  p.add_argument("studies", nargs="*", help="These only (default: all that read).")
  args = p.parse_args()
  if args.state_dir.resolve() == (Path.home() / ".shipyard").resolve():
    p.error("--state-dir: a copy, not the one in use")
  y = Yard(args.state_dir, args.config)
  rows_now = y.rows_now
  y.rows_now = lambda sql, args=(): asked.append(sql) or rows_now(sql, args)
  y.start_looks()
  server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
  server.daemon_threads = True
  server.hub, server.public, server.allowed_hosts, server.token, server.cookie = y, False, (), None, "speed"
  threading.Thread(target=server.serve_forever, daemon=True).start()
  print(f"{'':<44}{'first':>9}{'anew':>9}{'queries':>9}{'again':>9}{'kB':>8}")
  names = args.studies or [n for n, s in y.studies().items() if not isinstance(s, dict)]
  for path in ["state?light=1", "state", "matrix", "studies", "config",
               *(f"study/{n}{x}" for n in names for x in ("/head", "", "/results", "/results?data=all", "/captured", "/batches", "/verify",
                                                          *(("/points", "/jobs") if y.study(n).data_points else ())))]:
    took = []
    for k in range(5):
      if k < 4:
        asked.clear()
        y._kept.clear()
      t = time.perf_counter()
      size, error = ask(server.server_port, f"/api/{path}")
      took.append(time.perf_counter() - t)
      n = len(asked) if k < 4 else n
    print(f"/api/{path:<39}{took[0]:>8.3f}s{min(took[1:4]):>8.3f}s{n:>9}{took[4]:>8.3f}s{size // 1000:>8}{error}", flush=True)


def ask(port, path) -> tuple[int, str]:
  c = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
  c.request("GET", path)
  r = c.getresponse()
  n = len(r.read())
  c.close()
  return n, "" if r.status == 200 else f"  ({r.status})"


if __name__ == "__main__":
  main()
