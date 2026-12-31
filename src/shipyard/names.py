"""Names of targets and variants, directories, and specs (code@machine%env:variant)."""

from __future__ import annotations
import re



VARIANT_RE = re.compile(r"[\w-][\w.:-]*(?:/[\w-][\w.:-]*)*")  # (e.g. feature/new-dslash, gnu:12)
VARIANT_RULE = "letters, digits, _, -, . and : (not first), parts separated by /"


def ref_name(target: str, variant: str) -> str:
  """The ref on the machine that keeps what a build checked out: VARIANT (VARIANT%ENV); a study build
  (git refuses its brackets): params/VARIANT/p-HASH (%ENV)."""
  from .params import instance_dir, split_instance  # (params needs nothing of this module)
  base, params, _ = split_instance(variant)
  name = f"params/{variant_dir(base)}/{instance_dir(variant)}" if params is not None else variant_dir(variant)
  return name + (f"%{variant_dir(env_of(target))}" if env_of(target) else "")


def base_of(target: str) -> str:
  """The machine of a target: daint of daint%gnu (and of daint)."""
  return target.partition("%")[0]


def env_of(target: str) -> str | None:
  """The environment of a target: gnu of daint%gnu, None for a machine without environments."""
  return target.partition("%")[2] or None


def variant_dir(v: str) -> str:
  """The variant in names of directories and refs on the machines: / becomes + (feature/x: feature+x,
  so that variants a and a/b do not nest, nor their refs), : becomes = (git refuses : in refs, and PATH
  would split a prefix at it). The same for environments (gnu/12: envs/gnu+12)."""
  return v.replace("/", "+").replace(":", "=")


def dir_name(d: str) -> str:
  """The variant or environment of a name made by variant_dir."""
  return d.replace("+", "/").replace("=", ":")


def as_word(title: str, id: str) -> str:
  """A machine or code as a command or spec takes it: its title if it is one word (letters, digits, . _ -), else its id."""
  return title if re.fullmatch(r"[\w.-]+", title) else id


def spec_splits(spec: str) -> list[tuple]:
  """The readings of code@machine:variant (or code:variant@machine; each part may be left out): a variant
  or environment may have a colon itself, so code@daint%gnu:12:debug is (daint%gnu, 12:debug) or
  (daint%gnu:12, debug). code:variant@machine has one reading."""
  s = spec.strip()
  left, at, right = s.partition("@")
  code, colon, variant = left.partition(":")
  if colon or not at:
    return [(code or None, right or None, variant or None)]
  cuts = [i for i, ch in enumerate(right) if ch == ":"]
  return [(code or None, right or None, None)] + [(code or None, right[:i] or None, right[i + 1:] or None) for i in cuts]


def parse_spec(spec: str, cfg=None) -> tuple:
  """code@machine:variant (or code:variant@machine), each part may be left out (any); machine: also
  machine%env. With cfg, a code or machine by its id or its title (as ids; a part that names none stays as
  written). Of several readings (colons in names), the one whose machine (and variant) cfg knows."""
  alts = []
  for c, m, v in spec_splits(spec):
    ic = cfg.find("codes", c) if cfg is not None and c else None
    im = cfg.find_target(m) if cfg is not None and m else None
    if ((ic or re.fullmatch(r"[\w.-]*", c or "")) and (im or re.fullmatch(r"[\w.%/:-]*", m or ""))
        and re.fullmatch(r"[\w./:-]*", v or "")):  # (each part a name, or one cfg knows: a title)
      alts.append((ic or c, im or m, v))
  if not alts:
    raise ValueError(f"Not code@machine:variant: {spec!r}")
  if len(alts) > 1 and cfg is not None:
    known = [a for a in alts if not a[1] or a[1] in cfg.machines or a[1] in cfg.targets]
    if len(known) > 1:  # (then the variant decides)
      known = [a for a in known if not a[2] or any(a[2] in cfg.variants(c) for c in ([a[0]] if a[0] in cfg.codes else cfg.codes))]
    if len(known) > 1:
      raise ValueError(f"{spec}: " + " or ".join(f"{a[1]} (variant {a[2] or 'default'})" for a in known)
                       + "? Write code:variant@machine")
    alts = known or alts
  return alts[0]


# what Tab in bash puts a backslash before (measured: bash 5.2), ~ and # only as the first character
SH_RE = re.compile(r"""[ \t!"$&'()*:;<=>?@\[\\`{|]|^[~#]""")


def sh_path(p: str) -> str:
  """A path as Tab in bash types it (to paste into a shell: shown and copied): a backslash before space, tab and
  ! " $ & ' ( ) * : ; < = > ? @ [ \\ ` { |, before ~ and # if first; one with a newline (a backslash would lose it)
  $'…' whole. Not before + , - . / % ] ^ _ } (Tab does not either)."""
  if "\n" in p:
    return "$'" + re.sub(r"[\\']", r"\\\g<0>", p).replace("\n", "\\n") + "'"
  return SH_RE.sub(r"\\\g<0>", p)


def on_branch(b) -> str:
  """ on BRANCH of a build or snapshot (nothing for one of a commit hash: its branch is the hash)."""
  br = b.get("branch") or ""
  return "" if not br or (b.get("sha") or "").startswith(br) else f" on {br}"
