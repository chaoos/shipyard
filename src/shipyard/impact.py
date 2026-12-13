"""What saving a machine changes besides its file."""

from __future__ import annotations
import tomllib
from pathlib import Path

from .config import Config
from .names import base_of
from .studies import study_files


def study_targets(cfg: Config) -> dict[str, tuple[Path, set[str], str]]:
  """{study id: (its file, where it runs: its targets and every [[job]]'s machines, its title)}, read as TOML only (a
  study that is wrong otherwise is still named; one that does not parse: not)."""
  out = {}
  for f in study_files(cfg):
    try:
      d = tomllib.loads(f.read_text())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
      continue
    name = str(d.get("name") or f.parent.name)  # (as Study has it)
    where = {t for t in d.get("targets", []) if isinstance(t, str)} if isinstance(d.get("targets"), list) else set()
    for j in d.get("job", []) if isinstance(d.get("job"), list) else []:
      if isinstance(j, dict) and isinstance(j.get("machines"), list):
        where |= {m for m in j["machines"] if isinstance(m, str)}
    title = d.get("title")
    out.setdefault(name, (f, where, title.strip() if isinstance(title, str) and title.strip() else name))
  return out


def studies_on(cfg: Config, machine, st=None) -> list[tuple[str, Path]]:
  """The studies that run on the machine (it, or an environment of it: MACHINE%ENV): [(id, file)]. st: study_targets
  read already."""
  st = study_targets(cfg) if st is None else st
  return [(n, f) for n, (f, where, _) in st.items() if any(base_of(t) == machine for t in where)]
