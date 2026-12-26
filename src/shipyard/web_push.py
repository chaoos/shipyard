"""The web server: the notifications of a phone (a part of Handler; push.py). Each for the phone that asks, known by its key."""

from __future__ import annotations


class PushRoutes:
  """Handler: a phone's notifications."""

  def the_phone(self) -> dict:
    if not self.phone:
      raise ValueError("Only for a phone signed in by the number it shows")
    return self.phone

  def post_push(self, arg):
    """What the switch shows: {key, on, error} or {why}; endpoint: the address the phone's browser has now (on: by that one)."""
    if not self.phone and not self.server.token:
      return self.send_json({"why": "shipyard runs without a token (--no-token), and knows no phone by itself."})
    self.send_json(self.phones.push.state(self.phone, arg.get("endpoint")))

  def post_push_on(self, arg):
    """{endpoint}; again: it was on, the browser's address is new or was not known here (no news says that it is on)."""
    self.send_json(self.phones.push.on(self.the_phone(), arg.get("endpoint"), say=not arg.get("again")))

  def post_push_off(self, arg):
    self.phones.push.off(self.the_phone())
    self.send_json({"on": False})

  def post_push_kinds(self, arg):
    """{kinds: {kind: whether}}: what this phone is told of."""
    self.send_json(self.phones.push.choose(self.the_phone(), arg.get("kinds")))

  def post_push_show(self, arg):
    """One to see that they come."""
    self.send_json(self.phones.push.show_one(self.the_phone()))

  def post_push_news(self, arg):
    """Asked by a phone that was woken: what it shows."""
    self.send_json(self.phones.push.news(self.the_phone()))

  def post_push_told(self, arg):
    """{upto}: it showed the news up to this one; none: all (shipyard is open on it)."""
    self.phones.push.told(self.the_phone(), arg.get("upto"))
    self.send_json({"ok": True})


PUSH_ROUTES = [
  ("POST", r"/api/push", PushRoutes.post_push),
  ("POST", r"/api/push/on", PushRoutes.post_push_on),
  ("POST", r"/api/push/off", PushRoutes.post_push_off),
  ("POST", r"/api/push/kinds", PushRoutes.post_push_kinds),
  ("POST", r"/api/push/show", PushRoutes.post_push_show),
  ("POST", r"/api/push/news", PushRoutes.post_push_news),
  ("POST", r"/api/push/told", PushRoutes.post_push_told),
]
