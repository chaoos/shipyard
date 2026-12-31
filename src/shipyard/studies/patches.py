"""Source files and patches of a study."""

from __future__ import annotations
import re
from pathlib import Path

from ..params import value_text
from .values import parts_of


def source_path(path, where: str) -> str:
  """A file of the code's source (relative to its top), not outside it."""
  p = str(path or "").strip().removeprefix("./")
  if not p or p.startswith(("/", "~")) or ".." in Path(p).parts:
    raise ValueError(f"{where}: {path!r}: a file of the source, relative to its top (e.g. src/main.c)")
  return p


PATCH_PH = re.compile(r"\{([A-Za-z_]\w*)(?:\[(\d+)\])?\}")  # ({NAME}, {NAME[i]} in a patch's added lines)


def patch_lines(diff: str) -> list[str]:
  """The lines a patch adds (without their +)."""
  return [ln[1:] for ln in str(diff).split("\n") if ln.startswith("+") and not ln.startswith("+++ ")]


def patch_names(diff: str) -> list[str]:
  """The names in {NAME} and {NAME[i]} of the lines a patch adds (values of the study or not), in order."""
  return list(dict.fromkeys(m[1] for ln in patch_lines(diff) for m in PATCH_PH.finditer(ln)))


def fill_patch(diff: str, values: dict, where: str) -> tuple[str, dict]:
  """(the patch, {placeholder: what it became}): {NAME} and {NAME[i]} of a point's values filled in, in the lines it
  adds only (the others are the file as it is); other braces stay as they are."""
  used = {}

  def one(m):
    name, idx = m[1], m[2]
    if name not in values:
      return m[0]
    v = values[name]
    if idx is None:
      used[m[0]] = value_text(v)
    else:
      ps = parts_of(v)
      if int(idx) >= len(ps):
        raise ValueError(f"{where}: {m[0]}: {value_text(v)} has {len(ps)} part(s), counted from 0")
      used[m[0]] = ps[int(idx)]
    return used[m[0]]
  out = [PATCH_PH.sub(one, ln) if ln.startswith("+") and not ln.startswith("+++ ") else ln for ln in str(diff).split("\n")]
  return "\n".join(out), used


def patch_file(path: str, code: str = "") -> str:
  """Where the study keeps its patch of a file of the source (of a code: a study of several)."""
  return f"patches/{code + '/' if code else ''}{path}.diff"


def study_sources(data: dict) -> set[str]:
  """The files of a study's directory that its study.toml names (job script, files, hooks, patches)."""
  out = set(data.get("inputs", {}).values()) | {x.get("source") for x in data.get("files", []) if x.get("source")}
  out |= {x.get("diff") for x in data.get("patch", []) if x.get("diff")}
  sc = data.get("script")
  out |= {g["script"] for g in data.get("run_groups") or [] if isinstance(g, dict) and g.get("script")}  # (a group's job script)
  out |= {j["script"] for j in data.get("job") or [] if isinstance(j, dict) and isinstance(j.get("script"), str)}  # (of some machines)
  return out | {data[k] for k in ("hooks",) if data.get(k)} | (set(sc.values()) if isinstance(sc, dict) else {sc} if sc else set())
