"""The web page on a phone, from a terminal: shipyard phone (a QR code, then the number the phone shows; the server makes them: it must be running)."""

from __future__ import annotations
import http.client
import json
import os
import select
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
      print(f"{p['id']:>4}  {p['name']:<28} signed in {ago(p['at'])}, last seen {ago(p['seen'])}" + (", notifications on" if p.get("told") else ""))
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
    return wait_for(y, args.port, c["id"])
  except KeyboardInterrupt:
    print()
    return 0


def typed(before: bytes, wait: float) -> tuple[bytes, bool]:
  """What was typed since, after before; whether there is more to come (no: stdin is closed, or there is none)."""
  try:
    if not select.select([sys.stdin], [], [], wait)[0]:
      return before, True
    more = os.read(sys.stdin.fileno(), 4096)
  except (OSError, ValueError, TypeError, AttributeError):
    more = b""
  return before + more, bool(more)


def wait_for(y: Yard, port: int, code: str) -> int:
  """Until the phone that scans this code is in: its number asked for once one waits, and looked meanwhile whether it was typed in the
  page. 0: one is in."""
  asked, line, listens = None, b"", True
  while True:
    a = ask(y, port, f"/api/phones?code={code}")
    state, them = a["code"]["state"], [w["name"] for w in a.get("waiting") or []]  # (none said: by a server of before, which asks for no number)
    if state != "waiting" and (state == "used" or not them):
      print(("\n" if asked else "") + (f"Signed in: {a['code']['phone']}" if state == "used" else "Its time is over: shipyard phone shows a new one" if state == "gone"
                                      else "Too many wrong numbers: shipyard phone shows a new code"))
      return 0 if state == "used" else 1
    if them and them != asked:
      print(("\n" if asked else "") + (f"{them[0]} waits. The number it shows" if len(them) == 1 else f"{len(them)} devices wait ({'; '.join(them)}). The number yours shows")
            + (": " if listens else " is to be typed in shipyard, under Open on a phone"), end="" if listens else "\n", flush=True)
      asked = them
    elif not them and asked:
      print("\nNo phone waits any more")
      asked = None
    if not listens or not asked:
      time.sleep(1)
      continue
    if b"\n" not in line:
      line, listens = typed(line, 1)
      if not listens and not line:
        asked = None  # (nobody to type it here: where to is said)
      if b"\n" not in line and listens:
        continue
    number, _, line = line.partition(b"\n")
    asked = None
    if number.strip():
      try:
        print(f"Signed in: {ask(y, port, '/api/phone/number', {'number': number.decode(errors='replace').strip()})['name']}")
        return 0
      except RuntimeError as e:
        print(e, flush=True)


def add_phone_parser(sub):
  p = sub.add_parser("phone", help="Open the web page on your phone: a QR code to scan, then the number the phone shows (shipyard serve running, Tailscale on both).")
  p.add_argument("-p", "--port", type=int, default=8766, help="The port shipyard serve listens on (default: 8766).")
  p.add_argument("--list", action="store_true", help="The phones signed in.")
  p.add_argument("--remove", type=int, metavar="ID", help="Sign a phone out (its number in --list).")
  p.set_defaults(fn=cmd_phone)
