"""Instances of a variant: a study's own builds of it (a pinned commit, and its changes to the build).

An instance is addressed like a variant, with brackets and, if its commit is pinned, the commit after a #:
default[]#0123456789ab. A study's own changes to the build (patches, CMake flags, make variables, files of the code
filled in, scripts on the source: a recipe, kept in the database by its hash) are a +HASH in the brackets:
default[+0123456789ab], default[+0123456789ab]#0123456789ab. The name is canonical, so the same changes and commit
always give the same instance, whichever study asks for it."""

from __future__ import annotations
import hashlib
import re

RECIPE_RE = re.compile(r"\+([0-9a-f]{12})")
INSTANCE_RE = re.compile(r"(?P<base>[^\[\]#]+)\[(?P<params>[^\[\]]*)\](?:#(?P<commit>[0-9a-f]{7,40}))?")


def is_instance(variant: str) -> bool:
  return "[" in (variant or "")


def split_instance(variant: str) -> tuple[str, dict | None, str | None]:
  """(base variant, {} or None (not an instance), pinned commit or None) of a variant or an instance."""
  if not is_instance(variant):
    return variant, None, None
  m = INSTANCE_RE.fullmatch(variant)
  if not m:
    raise ValueError(f"Not an instance of a variant: {variant!r} (VARIANT[+HASH]#COMMIT)")
  for part in filter(None, m["params"].split(",")):
    if not RECIPE_RE.fullmatch(part):
      raise ValueError(f"{variant}: {part!r} is not +HASH (a study's changes to the build)")
  return m["base"], {}, m["commit"]


def recipe_id(variant: str) -> str | None:
  """The hash of the study's changes to the build an instance has (+HASH), or None."""
  if not is_instance(variant):
    return None
  m = INSTANCE_RE.fullmatch(variant)
  hit = [p[1:] for p in (m["params"].split(",") if m else []) if p.startswith("+")]
  return hit[0] if hit else None


def base_variant(variant: str) -> str:
  return split_instance(variant)[0]


def value_text(v) -> str:
  """A study's value as text: lists joined with x (4x4x4x4)."""
  if isinstance(v, bool):
    return "1" if v else "0"
  if isinstance(v, (list, tuple)):
    return "x".join(value_text(x) for x in v)
  return str(v)


def instance_name(variant: str, commit: str | None = None, recipe: str | None = None) -> str:
  """The canonical name of an instance: +RECIPE in brackets; the commit shortened to 12."""
  return f"{variant}[{f'+{recipe}' if recipe else ''}]" + (f"#{commit[:12]}" if commit else "")


def instance_dir(variant: str) -> str:
  """The directory of an instance on the machines (under params/{src,build,install}/CODE/VARIANT/)."""
  return "p-" + hashlib.sha1(variant.encode()).hexdigest()[:12]
