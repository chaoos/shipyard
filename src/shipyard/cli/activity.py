"""The log and Needs attention from a terminal (../docs/activity.md §4): shipyard activity, shipyard attention."""

from __future__ import annotations
import json
import re
import time
from datetime import datetime
from typing import TYPE_CHECKING

from ..common import log
from .text import day_time, label, paint

if TYPE_CHECKING:
  from ..yard import Yard

AGO = {"m": 60, "min": 60, "h": 3600, "d": 86400, "w": 7 * 86400}
DATES = ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")
SINCE_HELP = "last (where you left off), 2h, 1d, 30m, 1w, 2026-12-16 or \"2026-12-16 14:00\""


def since_of(text, left_off: int, now: float | None = None) -> float | int:
  """--since as events_of takes it: last: the event where you left off (an id); 2h, 1d, 30m, 1w: a time that long ago; a
  date, with a time or not: then (local time)."""
  text = str(text).strip()
  if text == "last":
    return int(left_off)
  if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m|min|h|d|w)", text):
    return (time.time() if now is None else now) - float(m[1]) * AGO[m[2]]
  for f in DATES:
    try:
      return datetime.strptime(text, f).timestamp()
    except ValueError:
      pass
  raise ValueError(f"--since {text!r}: {SINCE_HELP}")


def subject_of(y: Yard, args) -> tuple[str | None, str | None]:
  """--study, --machine, --code: (kind, its id) by id or title; one gone since: as written, if the log has it."""
  for kind in ("study", "machine", "code"):
    word = getattr(args, kind, None)
    if word is None:
      continue
    if kind == "study":
      ss = y.studies()
      hits = [word] if word in ss else [n for n, s in ss.items() if getattr(s, "title", None) == word]
      if len(hits) == 1:
        return kind, hits[0]
    elif (i := y.config().find(f"{kind}s", word.partition("%")[0] if kind == "machine" else word)) is not None:
      return kind, i
    if y.q("SELECT 1 FROM event_of WHERE kind=? AND name=? LIMIT 1", (kind, word)):
      return kind, word
    if kind == "study":
      raise ValueError(f"No study {word!r} (known: {', '.join(sorted(y.studies()))})")
    y.config().resolve(f"{kind}s", word)  # (its error: the known ones)
  return None, None


def about_text(e, titles, studies) -> str:
  """What an event is about, before its line: 'study Scaling [2]', 'machine Beverin [beverin]' ('' of none)."""
  k, s = e["kind"], e["subject"]
  if not s or k not in ("study", "machine", "code"):
    return ""
  if k == "study":
    t = studies.get(s) or s
    return f"study {t}" + ("" if t == s else f" [{s}]")
  return f"{k} {label(titles, f'{k}s', s)}"


def noted_here(y: Yard):
  """What ended and no shipyard noted yet (none serving): batches and builds, as the server's sweep does (once of all)."""
  for part in (y.sweep_batches, y.sweep_builds):
    try:
      part()
    except Exception as e:  # (the log is read all the same)
      log.warning(f"events: {e}")


def cmd_activity(y: Yard, args):
  """The log, newest last: time, who, what it is about, its line; --seen: where you left off moved to its newest."""
  groups = [g for g, on in (("change", args.changes), ("action", args.actions), ("outcome", args.outcomes)) if on]
  kind, subject = subject_of(y, args)
  if args.seen and args.since is None and kind is None and not groups:
    got = y.events_mark()
    print(f"Where you left off: now (event {got['left_off']}).")
    return 0
  noted_here(y)
  left_off = int(y.setting("events_seen") or 0)
  since = since_of(args.since, left_off) if args.since is not None else None
  got = y.events_of(since=since, kind=kind, subject=subject, group=groups or None, limit=args.n)
  titles = y.config().titles()
  studies = {n: getattr(s, "title", None) or n for n, s in y.studies().items()}
  events = got["events"][::-1]
  if got["more"]:
    print(paint(f"(older ones before these: -n {args.n * 2}, or --since)", "cancelled"))
  if not events:
    print("Nothing in the log" + (" of this" if kind or groups else "") + (" since then" if since is not None else "") + ".")
  line = events and events[0]["id"] <= left_off < events[-1]["id"]
  for e in events:
    if line and e["id"] > left_off:
      print(paint("--- where you left off ---", "cancelled"))
      line = False
    about = "" if (e["kind"], e["subject"]) == (kind, subject) else about_text(e, titles, studies)
    text = (f"{about}: " if about else "") + e["summary"]
    new = e["id"] > left_off and e["who"] != "you"
    print(f"{day_time(e['at']):>12}  {e['who']:<8}  " + (paint(text, "failed") if e["attention"] else text) + (" (new)" if new else ""))
  if args.seen:
    got = y.events_mark(got["newest"])
    print(f"Where you left off: now (event {got['left_off']}).")
  return 0


def cmd_attention(y: Yard, args):
  """Needs attention, numbered, each with the command that deals with it; --dismiss N…: of the list printed last (its items kept
  in the setting attention_listed: a list changed since dismisses no other one), then the list anew."""
  noted_here(y)
  if args.dismiss:
    listed = json.loads(y.setting("attention_listed") or "[]")
    if not listed:
      raise ValueError("--dismiss: no list printed yet (shipyard attention first)")
    bad = [n for n in args.dismiss if not 1 <= n <= len(listed)]
    if bad:
      raise ValueError(f"--dismiss {', '.join(map(str, bad))}: the list printed last has 1 to {len(listed)}")
    for n in dict.fromkeys(args.dismiss):
      item, sig, text = listed[n - 1]
      y.dismiss(item, sig, answer=False)
      print(f"dismissed {n}: {text}")
    print()
  a = y.attention_here()
  items = a["items"]
  if not items:
    print("Nothing needs you.")
  for i, x in enumerate(items, 1):
    head = (f"{x['title']}: " if x["title"] else "") + x["text"]
    print(f"{i:>2}. " + (paint(head, "failed") if x["red"] else head))
    for b in x["builds"] if x["kind"] == "builds" else ():
      print(f"      {b['text']}")
    print(f"      {x['cmd']}")
  for name in a["unknown"]:
    print(paint(f"study {name}: not worked out", "cancelled"))
  if a["dismissed"]:
    print(paint(f"{a['dismissed']} dismissed (the page's Needs attention shows them again)", "cancelled"))
  y.set_setting("attention_listed", json.dumps([[x["item"], x["sig"], (f"{x['title']}: " if x["title"] else "") + x["text"]] for x in items]))
  return 0


def add_activity_parser(sub):
  p = sub.add_parser("activity", help="What happened: the log of every study, machine and code (what you did, what came of it, "
                     "what was changed outside shipyard), newest last; the page's Activity.")
  p.add_argument("--since", help=f"Only after: {SINCE_HELP}.")
  g = p.add_mutually_exclusive_group()
  g.add_argument("--study", help="Only of this study (its id or title).")
  g.add_argument("--machine", help="Only of this machine (its id or title).")
  g.add_argument("--code", help="Only of this code (its id or title).")
  p.add_argument("--changes", action="store_true", help="The changes of the settings (several of these three: any; none: all).")
  p.add_argument("--actions", action="store_true", help="What you did.")
  p.add_argument("--outcomes", action="store_true", help="What came of it: batches and builds that ended, Fetch, Verify, the connection.")
  p.add_argument("--seen", action="store_true", help="Where you left off moved to now (alone: nothing shown; else after showing).")
  p.add_argument("-n", type=int, default=50, help="The newest so many (default 50, at most 1000).")
  p.set_defaults(fn=cmd_activity)
  p = sub.add_parser("attention", help="What needs you: the page's Needs attention, numbered, each with the command that deals with it.")
  p.add_argument("--dismiss", nargs="+", type=int, metavar="N", help="Hide these (numbers of the list printed last) until they change.")
  p.set_defaults(fn=cmd_attention)
