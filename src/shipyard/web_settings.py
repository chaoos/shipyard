"""The web server: Settings (a part of Handler; js/config/settings.js), and what is new for the notifications of a page (news.py)."""

from __future__ import annotations

import time

from .news import KINDS, as_shown, choice_of

PENDING_MOST = 720  # h


class SettingsRoutes:
  """Handler: shipyard's settings."""

  def hear_news(self, arg) -> dict:
    """What the state (and a hidden page's counts) says to a page that tells what is new (news: new, it did not till now; on): {news: the newest}."""
    if not arg.get("news") or not self.phones:
      return {}
    push = self.phones.push
    newest = push.new.hear(arg["news"] == "new")
    if newest is None:  # (the page asks again with its next state)
      push.wake.set()
      return {}
    return {"news": newest}

  def get_news(self, arg):
    """What is new since that one (since: its id), of the kinds chosen (kinds: JSON {kind: whether}, where it is not as they are anyway):
    {notes: [{title, body, tag, href}] (many: one), upto}."""
    new = self.phones.push.new
    upto = new.newest()  # (first: what comes meanwhile is asked for the next time)
    rows = [x for x in new.since(int(arg.get("since") or 0), choice_of(arg.get("kinds"))) if x["id"] <= upto]
    self.send_json({"notes": as_shown(rows), "upto": upto})

  def get_settings(self, arg):
    y = self.hub
    self.send_json({"kinds": [{"kind": k, "group": group, "label": label, "on": on} for k, group, label, on, *_ in KINDS],
                    "pending_hours": y.pending_hours(), "pending_default": y.STUCK_AFTER, "config": str(y.config_path), "state": str(y.dir)})

  def post_settings(self, arg):
    """{pending_hours}: after how many hours attempts are pending for long."""
    y = self.hub
    if "pending_hours" in arg:
      try:
        h = int(str(arg["pending_hours"]).strip())
      except ValueError:
        h = 0
      if not 1 <= h <= PENDING_MOST:
        raise ValueError(f"A whole number of hours, 1 to {PENDING_MOST}")
      if h != y.pending_hours():
        y.set_setting("pending_hours_at", str(time.time()))  # (first: what is long by that only is no news)
        y.set_setting("pending_hours", str(h))
      y.attention_anew()
      y.changed()
    self.get_settings({})


SETTINGS_ROUTES = [
  ("GET", r"/api/news", SettingsRoutes.get_news),
  ("GET", r"/api/settings", SettingsRoutes.get_settings),
  ("POST", r"/api/settings", SettingsRoutes.post_settings),
]
