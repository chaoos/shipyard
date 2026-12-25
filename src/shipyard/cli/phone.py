"""The web page on a phone, from a terminal: shipyard phone (a QR code; the server makes it: it must be running)."""

from __future__ import annotations
import http.client
import json
import sys
import time
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

from .. import qr
from .text import ago

if TYPE_CHECKING:
  from ..yard import Yard


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # (this computer: never by $http_proxy, which would get the token)


def ask(y: Yard, port: int, path: str, body=None):
  """The answer of the shipyard serve on this port, asked with the access token."""
  f = y.dir / "token"
  req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(),
                               headers={"Content-Type": "application/json", "Cookie": f"shipyard_{port}={f.read_text().strip() if f.exists() else ''}"})
  try:
    with OPENER.open(req, timeout=20) as r:
      return json.loads(r.read())
  except urllib.error.HTTPError as e:
    try:
      said = json.loads(e.read()).get("error")
    except (ValueError, AttributeError):
      said = None
    if e.code == 401:
      raise RuntimeError(f"The server on port {port} does not take the token in {f}: is it one with another --state-dir?") from None
    if e.code == 404 and str(said).startswith("No such address"):
      raise RuntimeError(f"The shipyard serve on port {port} is one of before: stop it and start it again") from None
    raise RuntimeError(said or f"HTTP {e.code}") from None
  except (OSError, ValueError, http.client.HTTPException):
    raise RuntimeError(f"No shipyard serve answers on port {port}: start it (shipyard serve), or name its port (shipyard phone -p PORT)") from None


def cmd_phone(y: Yard, args):
  if args.remove is not None:
    print(f"Signed out: {ask(y, args.port, f'/api/phone/{args.remove}/remove', {})['name']}")
    return 0
  if args.list:
    phones = ask(y, args.port, "/api/phones")["phones"]
    for p in phones:
      print(f"{p['id']:>4}  {p['name']:<28} signed in {ago(p['at'])}, last seen {ago(p['seen'])}")
    if not phones:
      print("No phone is signed in (shipyard phone: a QR code for one)")
    return 0
  c = ask(y, args.port, "/api/phone/code", {})
  if "why" in c:
    print(f"shipyard: {c['why']}" + (f"\n\n  {c['command']}" if c["command"] else ""), file=sys.stderr)
    return 2
  print(qr.terminal(c["url"]))
  print(f"\n{c['url']}\n\nScan it with the phone's camera (Tailscale on the phone must be on).")
  if not c["id"]:  # (no token: nothing to wait for)
    return 0
  print(f"Good for one phone and {c['for'] // 60} minutes. Waiting for it (Ctrl-C: do not wait) …", flush=True)
  try:
    while (s := ask(y, args.port, f"/api/phones?code={c['id']}")["code"])["state"] == "waiting":
      time.sleep(1)
  except KeyboardInterrupt:
    print()
    return 0
  print(f"Signed in: {s['phone']}" if s["state"] == "used" else "Its time is over: shipyard phone shows a new one")
  return 0 if s["state"] == "used" else 1


def add_phone_parser(sub):
  p = sub.add_parser("phone", help="Open the web page on your phone: a QR code to scan (shipyard serve running, Tailscale on both).")
  p.add_argument("-p", "--port", type=int, default=8766, help="The port shipyard serve listens on (default: 8766).")
  p.add_argument("--list", action="store_true", help="The phones signed in.")
  p.add_argument("--remove", type=int, metavar="ID", help="Sign a phone out (its number in --list).")
  p.set_defaults(fn=cmd_phone)
