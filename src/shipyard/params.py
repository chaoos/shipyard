"""Parameter builds: instances of a variant with compile-time parameters (and a pinned commit).

An instance is addressed like a variant, with its parameters in brackets and, if its commit is pinned, the commit
after a #: default[L=8x8x8x8,NPROC=2x1x1x1]#0123456789ab. Values of list parameters are written with x between the
elements. The name is canonical (parameters sorted, values as the code declares them), so the same parameters and
commit always give the same instance, whichever study asks for it."""

from __future__ import annotations
import hashlib
import re

INSTANCE_RE = re.compile(r"(?P<base>[^\[\]#]+)\[(?P<params>[^\[\]]*)\](?:#(?P<commit>[0-9a-f]{7,40}))?")
PARAM_NAME = re.compile(r"[A-Za-z_]\w*")


def is_instance(variant: str) -> bool:
  return "[" in (variant or "")


def split_instance(variant: str) -> tuple[str, dict | None, str | None]:
  """(base variant, {name: value text} or None, pinned commit or None) of a variant or an instance."""
  if not is_instance(variant):
    return variant, None, None
  m = INSTANCE_RE.fullmatch(variant)
  if not m:
    raise ValueError(f"Not a parameter build: {variant!r} (VARIANT[NAME=VALUE,...]#COMMIT)")
  params = {}
  for part in filter(None, m["params"].split(",")):
    k, eq, v = part.partition("=")
    if not eq or not PARAM_NAME.fullmatch(k):
      raise ValueError(f"{variant}: {part!r} is not NAME=VALUE")
    params[k] = v
  return m["base"], params, m["commit"]


def base_variant(variant: str) -> str:
  return split_instance(variant)[0]


def value_text(v) -> str:
  """A parameter's value as written in an instance's name: lists joined with x (4x4x4x4)."""
  if isinstance(v, bool):
    return "1" if v else "0"
  if isinstance(v, (list, tuple)):
    return "x".join(value_text(x) for x in v)
  return str(v)


def parse_value(text, default, where: str):
  """A value (text, number or list) shaped like the parameter's default: a list of the same length (from 4x4x4x4,
  "4 4 4 4", or a list), else one value. Numbers stay numbers."""
  def one(x, like):
    if isinstance(like, bool):
      return str(x).lower() in ("1", "true", "on", "yes")
    if isinstance(like, int) and not isinstance(x, bool):
      try:
        return int(x)
      except (TypeError, ValueError):
        raise ValueError(f"{where}: {x!r} is not a whole number") from None
    if isinstance(like, float):
      try:
        return float(x)
      except (TypeError, ValueError):
        raise ValueError(f"{where}: {x!r} is not a number") from None
    return str(x)
  if isinstance(default, list):
    items = text if isinstance(text, list) else [x for x in re.split(r"[x\s,]+", str(text).strip()) if x]
    if len(items) != len(default):
      raise ValueError(f"{where}: {value_text(text)} has {len(items)} element(s), the parameter {len(default)}")
    return [one(x, d) for x, d in zip(items, default)]
  if isinstance(text, list):
    raise ValueError(f"{where}: a single value, not {text!r}")
  return one(text, default)


def resolve_params(declared: dict, given: dict, where: str) -> dict:
  """The values of all declared parameters: the defaults, with the given ones (checked: known names, shapes)."""
  unknown = set(given) - set(declared)
  if unknown:
    raise ValueError(f"{where}: unknown parameter(s) {', '.join(sorted(unknown))} (declared: "
                     f"{', '.join(declared) or 'none: [codes.CODE.params]'})")
  return {k: parse_value(given[k], d, f"{where} {k}") if k in given else d for k, d in declared.items()}


def instance_name(variant: str, values: dict, declared: dict, commit: str | None = None) -> str:
  """The canonical name of an instance: the parameters that differ from the defaults are not left out (a study's
  points name all of them), sorted; the commit shortened to 12."""
  vals = resolve_params(declared, values, f"{variant}")
  body = ",".join(f"{k}={value_text(vals[k])}" for k in sorted(vals))
  return f"{variant}[{body}]" + (f"#{commit[:12]}" if commit else "")


def instance_dir(variant: str) -> str:
  """The directory of an instance on the machines (under params/{src,build,install}/CODE/VARIANT/)."""
  return "p-" + hashlib.sha1(variant.encode()).hexdigest()[:12]


def param_values(values: dict) -> dict:
  """The placeholders of parameters: {NAME} (a list: its elements separated by spaces) and, for a list,
  {NAME0}, {NAME1}, ... per element."""
  out = {}
  for k, v in values.items():
    if isinstance(v, list):
      out[k] = " ".join(value_text(x) for x in v)
      for i, x in enumerate(v):
        out[f"{k}{i}"] = value_text(x)
    else:
      out[k] = value_text(v)
  return out
