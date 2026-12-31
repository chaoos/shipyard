"""A machine, over ssh."""

from __future__ import annotations

from .hub import SshTarget


# --- Machines -----------------------------------------------------------------------------------------

class Machine(SshTarget):
  def __init__(self, yard, name, cfg: dict, disconnected=False):
    self.hub, self.name = yard, name
    self.host = str(cfg.get("host", "")).strip()
    self.local = not self.host
    self.root_expr = str(cfg.get("root") or "~/shipyard")
    self.max_builds = int(cfg.get("max_builds", 1))
    self.disconnected = disconnected

  def off(self) -> bool:
    return self.disconnected or self.hub.setting(f"disconnected:{self.name}") == "1"

  def root_sh(self) -> str:
    """The root as a shell word: ~ is $HOME, $VARIABLES are expanded on the machine (` and $( ) are text)."""
    r = self.root_expr
    for a in ("\\", '"', "`", "$("):
      r = r.replace(a, "\\" + a)
    if r == "~" or r.startswith("~/"):
      r = "$HOME" + r[1:]
    return '"' + r + '"'

  def resolve_root(self) -> str:
    out = self.sh(f'cd; printf "%s\\n" {self.root_sh()}', timeout=30).decode().strip()
    if not out.startswith("/"):
      out = self.sh('printf "%s\\n" "$HOME"', timeout=30).decode().strip() + "/" + out
    return out.rstrip("/")
