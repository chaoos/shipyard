"""Writing the configuration: TOML text, and the forms of the page."""

from __future__ import annotations
import json
import re
import tomllib

from .common import FieldError
from .config import BY_DEFAULT, BY_UNSET, TARGET_NAME, TUNNEL_HOST, as_lines
from .names import VARIANT_RE, VARIANT_RULE


# --- Writing the configuration -------------------------------------------------------------------------

def toml_key(k: str) -> str:
  return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k)


def toml_value(v, multiline=False) -> str:
  if isinstance(v, bool):
    return "true" if v else "false"
  if isinstance(v, (int, float)):
    return repr(v)
  if isinstance(v, str):
    if multiline and "\n" in v.strip("\n") and "'''" not in v and "\r" not in v:
      return "'''\n" + v.strip("\n") + "\n'''"  # (literal: backslashes stay, a shell's line continuations too)
    return json.dumps(v, ensure_ascii=False)  # (a JSON string is a TOML basic string)
  if isinstance(v, list):
    one = "[" + ", ".join(toml_value(x) for x in v) + "]"
    if multiline and len(one) > 80:  # (one element per line; not inside an inline table, which TOML keeps on one line)
      return "[\n" + "".join(f"  {toml_value(x)},\n" for x in v) + "]"
    return one
  if isinstance(v, dict):
    return "{ " + ", ".join(f"{toml_key(k)} = {toml_value(x)}" for k, x in v.items()) + " }" if v else "{}"
  raise ValueError(f"Cannot write {v!r} as TOML")


ORDER = ["title", "description", "host", "path", "branch", "current", "root", "wrapper", "jobs", "max_builds", "untracked", "machines", "needs", "tunnel", "build_type",
         "requires_env", "env", "pre_configure", "configure", "pre_build", "build", "pre_install", "install", "targets", "build_target", "install_target", "pre_test", "test", "test_target", "test_targets", "list_targets", "list_tests", "test_wrapper",
         "test_on_build"]


def toml_table(path: list[str], data: dict) -> str:
  """[path] with its keys, then its tables ([path.vars], [path.on.M], [path.variants.V], ...)."""
  head = "[" + ".".join(toml_key(p) for p in path) + "]"
  short = lambda k, v: (k not in ("on", "variants", "by", "envs", "dirs") and not (isinstance(v, dict) and "dirs" in v)  # noqa: E731
                        and len(toml_value(v)) <= 90)  # ([… .make.dirs.DIR]: a table each, in their order: the order of the make calls)
  plain = {k: v for k, v in data.items() if not isinstance(v, dict) or k == "needs" or short(k, v)}
  tables = {k: v for k, v in data.items() if k not in plain}
  lines = [f"{toml_key(k)} = {toml_value(plain[k], multiline=True)}"
           for k in sorted(plain, key=lambda k: (ORDER.index(k) if k in ORDER else len(ORDER), k))]
  # ([a.b.c] makes [a.b] too; a by table is written even if empty: it matches)
  out = ("\n".join([head] + lines) + "\n" if lines or len(path) == 2 or (len(path) == 5 and path[2] == "by")
         or (len(path) == 4 and path[2] in ("envs", "variants")) or (len(path) > 2 and path[-2] == "dirs")
         else "")  # (an environment or variant is there even if it adds nothing; a directory of make too: a make call)
  for k, v in tables.items():
    if k == "by":
      for var, t in v.items():
        for val, layer in t.items():
          out += ("\n" if out else "") + toml_table(path + ["by", var, val], layer)
    elif k in ("on", "variants", "envs", "dirs"):
      for sub, layer in v.items():
        out += ("\n" if out else "") + toml_table(path + [k, sub], layer)
    elif v:
      out += ("\n" if out else "") + toml_table(path + [k], v)
  return out


def entity_toml(kind: str, name: str, data: dict) -> str:
  return toml_table([kind, name], data)


def toml_blocks(text: str) -> list[tuple]:
  """The tables of a TOML text: [(key path or None for the part before the first table, first line,
  line after the last)], skipping lines inside multi-line strings."""
  lines, blocks, start, path, quote = text.splitlines(keepends=True), [], 0, None, None
  for i, line in enumerate(lines):
    if quote is None:
      m = re.match(r"\s*\[\[?\s*(.+?)\s*\]\]?\s*(#.*)?$", line)
      if m:
        blocks.append((path, start, i))
        start, path = i, split_key(m[1])
    # (multi-line strings: count the delimiters outside of other strings, roughly)
    for d in re.findall(r"\"\"\"|'''", line):
      if quote is None:
        quote = d
      elif quote == d:
        quote = None
  blocks.append((path, start, len(lines)))
  return blocks


def split_key(key: str) -> list[str]:
  parts, cur, q = [], "", None
  for ch in key:
    if q:
      if ch == q:
        q = None
      else:
        cur += ch
    elif ch in "\"'":
      q = ch
    elif ch == ".":
      parts.append(cur.strip())
      cur = ""
    else:
      cur += ch
  return parts + [cur.strip()]


def entity_text(text: str, kind: str, name: str) -> tuple[str, str]:
  """(the tables of the machine or code in text, the text without them)."""
  lines = text.splitlines(keepends=True)
  mine, rest = [], []
  for path, a, b in toml_blocks(text):
    (mine if path and path[:2] == [kind, name] else rest).extend(lines[a:b])
  return "".join(mine).strip("\n") + "\n", re.sub(r"\n{3,}", "\n\n", "".join(rest))


def set_toml_key(text: str, path: list[str], key: str, value: str | None) -> str:
    """text with key = "value" in table [path] (the line replaced, or added under the table's header;
    the table added at the end if missing); without the line if value is empty. Single-line values only."""
    lines = text.splitlines(keepends=True)
    line = f"{toml_key(key)} = {toml_value(value)}\n" if value else ""
    for p, a, b in toml_blocks(text):
      if p == path:
        for i in range(a + 1, b):
          if re.match(rf"\s*{re.escape(key)}\s*=", lines[i]):
            indent = re.match(r"\s*", lines[i])[0]
            lines[i] = indent + line if line else ""
            if not line and len(path) == 4 and path[2] == "on" and not "".join(lines[a + 1:b]).strip():
              lines[a:b] = []  # (a table of a machine with nothing left; a variant or by table stays: it is one still)
            return re.sub(r"\n{3,}", "\n\n", "".join(lines))
        if line:
          lines.insert(a + 1, line)
        return "".join(lines)
    if not line:
      return text
    head = "[" + ".".join(toml_key(x) for x in path) + "]"
    return text.rstrip("\n") + f"\n\n{head}\n{line}"


def is_number(text: str) -> bool:
  return bool(re.fullmatch(r"-?\d+", text.strip()))


def vars_text(d: dict) -> str:
  """vars as lines key = value: plain strings without quotes (unless they would read as something else)."""
  out = []
  for k, v in d.items():
    if isinstance(v, str) and v == v.strip() and v and "\n" not in v:
      try:
        tomllib.loads(f"x = {v}")
        plain = False  # (a TOML value: a number, true, a date …)
      except tomllib.TOMLDecodeError:
        plain = not v.startswith(("[", "{")) and bracket_depth(v) <= 0  # ({root}/x, a[: quoted, or it reads as a table or a list that goes on)
      out.append(f"{k} = {v}" if plain else f"{k} = {toml_value(v)}")
    else:
      out.append(f"{k} = {toml_value(v, multiline=isinstance(v, list))}")  # (a long list: one element per line)
  return "\n".join(out)


def bracket_depth(text: str) -> int:
  """How many [ ] and { } are open at the end of text (outside of strings)."""
  depth, q, comment = 0, None, False
  for ch in text:
    if comment:
      comment = ch != "\n"
    elif q:
      if ch == q:
        q = None
    elif ch in "\"'":
      q = ch
    elif ch in "[{":
      depth += 1
    elif ch in "]}":
      depth -= 1
    elif ch == "#":
      comment = True  # (to the end of the line)
  return depth


def parse_vars(text: str, where: str, path=None) -> dict:
  """name = value lines; a value is TOML ("text", 42, true, a list over several lines) or else plain text. A bad
  one: a FieldError at path (the form's keys down to the field)."""
  out, first, entries, cur = {}, {}, [], None
  for n, line in enumerate((text or "").splitlines(), 1):
    if cur and bracket_depth(cur[1]) > 0:  # (a list or table that goes on)
      cur[1] += "\n" + line
      continue
    if cur:
      entries.append(cur)
      cur = None
    if not line.strip() or line.strip().startswith("#"):
      continue
    cur = [n, line]
  if cur:
    entries.append(cur)
  for n, line in entries:
    if "=" not in line:
      raise FieldError(f"{where}, line {n}: expected name = value", path)
    k, v = (x.strip() for x in line.split("=", 1))
    if not re.fullmatch(r"[A-Za-z_]\w*", k):
      raise FieldError(f"{where}, line {n}: {k!r} is no name (letters, digits, _)", path)
    if k in first:
      raise FieldError(f"{where}, line {n}: {k} again (first on line {first[k]})", path)
    first[k] = n
    try:
      out[k] = tomllib.loads(f"x = {v}")["x"]  # a TOML value: "text", 42, true, ["a", "b"]
      if not isinstance(out[k], (str, bool, int, float, list, dict)):
        out[k] = v  # (a date or time: the text as it is)
    except tomllib.TOMLDecodeError as e:
      if v.startswith(("[", "{")) or "\n" in v:
        raise FieldError(f"{where}, line {n} ({k}): {e}", path) from None
      out[k] = v  # else the text as it is
  return out


def needs_text(n) -> str:
  if isinstance(n, dict):
    return ", ".join(f"{d}:{v}" if v else d for d, v in n.items())
  return ", ".join(n or [])


def parse_needs(text: str):
  items = [x.strip() for x in re.split(r"[,\s]+", text or "") if x.strip()]
  pairs = [tuple(x.split(":", 1)) if ":" in x else (x, "") for x in items]
  return {d: v for d, v in pairs} if any(v for _, v in pairs) else [d for d, _ in pairs]


RUN_FORM = ("run_env", "run_srun", "run_rank_wrapper", "run_sbatch", "run_requires_run_env", "run_launcher", "run_parallel", "run_vars")


def run_form(r: dict) -> dict:
  """A run table ([... .run]: how the binaries run, for studies) as the form's fields run_*."""
  r = r or {}
  r = {**r, **({"srun": r["launch"]} if "launch" in r else {}), **({"launcher": "shell" if r["scheduler"] == "none" else r["scheduler"]} if "scheduler" in r else {})}
  return {"run_env": "\n".join(as_lines(r.get("env"))), "run_srun": str(r.get("srun", "")),
          "run_rank_wrapper": str(r.get("rank_wrapper", "")), "run_sbatch": "\n".join(r.get("sbatch", [])),
          "run_requires_run_env": ", ".join(r.get("requires_run_env", [])), "run_launcher": str(r.get("launcher", "")),
          "run_parallel": str(r.get("parallel", "")), "run_vars": vars_text(r.get("vars", {}))}


def run_from_form(f: dict, where: str, path=()) -> dict:
  """The run table of the form's fields run_* (empty ones left out); a bad one: a FieldError at [*path, its key]."""
  t = lambda k: str(f.get(k) or "").strip("\n").rstrip()  # noqa: E731
  out = {}
  if t("run_env").strip():
    out["env"] = t("run_env").strip("\n")
  for k, key in (("srun", "launch"), ("rank_wrapper", "rank_wrapper")):  # (written by their new names: launch, scheduler)
    if t(f"run_{k}").strip():
      out[key] = t(f"run_{k}").strip()
  sb = []
  for i, x in enumerate(str(f.get("run_sbatch") or "").splitlines(), 1):  # (line i as the field shows it)
    x = re.sub(r"^#SBATCH\s*", "", x.strip()).strip()  # (as in a job script)
    if not x:
      continue
    if not x.startswith(("-", "{")):  # ({gpu_opts}: a placeholder)
      raise FieldError(f"{where} run: sbatch options, line {i}: {x!r} is no option (--name=value, -p name)", [*path, "run_sbatch"])
    sb.append(x)
  if sb:
    out["sbatch"] = sb
  req = [x for x in re.split(r"[,\s]+", t("run_requires_run_env")) if x]
  if req:
    bad = [x for x in req if not re.fullmatch(r"[A-Za-z_]\w*", x)]
    if bad:
      raise FieldError(f"{where} run: requires_run_env: {', '.join(bad)} is no name of an environment variable", [*path, "run_requires_run_env"])
    out["requires_run_env"] = list(dict.fromkeys(req))
  if t("run_launcher").strip():
    if t("run_launcher").strip() not in ("slurm", "shell"):
      raise FieldError(f"{where} run: scheduler is slurm or none", [*path, "run_launcher"])
    out["scheduler"] = "none" if t("run_launcher").strip() == "shell" else "slurm"
  if t("run_parallel").strip():
    if not t("run_parallel").strip().isdigit() or int(t("run_parallel")) < 1:
      raise FieldError(f"{where} run: runs at once: a number, 1 or more", [*path, "run_parallel"])
    out["parallel"] = int(t("run_parallel"))
  v = parse_vars(f.get("run_vars", ""), f"{where} run vars", [*path, "run_vars"])
  if v:
    out["vars"] = v
  return out


def flags_text(t: dict) -> str:
  """A flags table of a machine or environment as the form's lines: cxx = -O3 -march=native."""
  import shlex
  return "\n".join(f"{k} = {' '.join(shlex.quote(x) for x in v)}" for k, v in (t or {}).items())


def parse_flags(text: str, where: str, path=None) -> dict:
  """The form's flags lines (KIND = -flag -flag …; KIND c, cxx, fortran, cuda, hip, ld) as a flags table; a bad
  line: a FieldError at path."""
  import shlex
  from .buildsys import MACHINE_FLAGS
  out = {}
  for i, line in enumerate(str(text or "").splitlines(), 1):
    if not line.strip() or line.strip().startswith("#"):
      continue
    m = re.match(r"^\s*([A-Za-z]+)\s*=\s*(.*)$", line)
    if not m or m[1] not in MACHINE_FLAGS:
      raise FieldError(f"{where} flags, line {i}: KIND = -flag -flag …, KIND one of {', '.join(MACHINE_FLAGS)}", path)
    rest = m[2].strip()
    try:
      if rest.startswith("[") and rest.endswith("]"):  # (as a list: ["-a", "-b"], or [-a, -b])
        try:
          xs = tomllib.loads(f"x = {rest}")["x"]
          if not all(isinstance(x, str) for x in xs):
            raise ValueError("flags are strings")
        except (tomllib.TOMLDecodeError, ValueError):
          xs = [x.strip().strip("'\"") for x in rest[1:-1].split(",") if x.strip()]
      else:
        xs = shlex.split(rest)
    except ValueError as e:
      raise FieldError(f"{where} flags, line {i}: {e}", path) from None
    out[m[1]] = out.get(m[1], []) + xs
  return {k: v for k, v in out.items() if v}


MAKE_OWN = ("file", "targets", "programs", "libraries", "headers")  # (what each Makefile says of its own)


def make_as_dirs(d: dict) -> dict:
  """A code's [make] tables as the form shows them: every Makefile a directory ([… .make.dirs.DIR], "." the source
  itself), also a single one written at the top of [make] (dir, targets, variables …: all of the code's [make] into
  its directory) and a layer's settings of its own of it (file, targets, programs …). As it is if it has
  directories already, or a layer moves the Makefile elsewhere (dir)."""
  import copy
  def all_layers(x):
    return [x, *x.get("variants", {}).values(), *x.get("on", {}).values(), *[l for t in x.get("by", {}).values() for l in t.values()]]
  makes = [l["make"] for l in all_layers(d) if isinstance(l.get("make"), dict)]
  top = d.get("make") if isinstance(d.get("make"), dict) else {}
  if any("dirs" in m for m in makes) or not (top or any(k in m for m in makes for k in ("dir", *MAKE_OWN))):
    return d
  name = str(top.get("dir") or ".").rstrip("/") or "."
  if any(str(m.get("dir", name)).rstrip("/") != name for m in makes):
    return d
  d = copy.deepcopy(d)
  for i, l in enumerate(all_layers(d)):
    m = l.get("make")
    if i == 0:
      l["make"] = {"dirs": {name: {k: v for k, v in (m or {}).items() if k != "dir"}}}
    elif isinstance(m, dict) and any(k in m for k in ("dir", *MAKE_OWN)):
      m.pop("dir", None)
      m["dirs"] = {name: {k: m.pop(k) for k in MAKE_OWN if k in m}}
  return d


def tunnel_text(t) -> str:
  """The tunnel as the form writes it: all, none ([]: none, over a less specific layer's), or the hosts."""
  return "all" if t == "all" else " ".join(t) if t else "none"


def parse_tunnel(text: str, where: str):
  items = [x for x in re.split(r"[,\s]+", text.strip()) if x]
  if items in (["all"], ["none"]):
    return "all" if items == ["all"] else []
  bad = [x for x in items if x in ("all", "none") or not re.fullmatch(TUNNEL_HOST, x)]
  if bad:
    raise ValueError(f"{where}: tunnel: {', '.join(bad)}: no host (all or none alone, or hosts: gitlab.example.org, *.example.org, host:8443)")
  return list(dict.fromkeys(items))


def to_form(kind: str, d: dict) -> dict:
  """A machine or code as the page's form shows it (texts)."""
  def layer(l):
    return {"env": "\n".join(as_lines(l.get("env"))), "configure": str(l.get("configure", "")).strip("\n"),
            **{k: str(l.get(k, "")).strip("\n") for k in ("pre_configure", "pre_build", "pre_install", "pre_test")},
            "build": str(l.get("build", "")).strip("\n"), "install": str(l.get("install", "")).strip("\n"),
            "build_target": str(l.get("build_target", "")).strip("\n"), "install_target": str(l.get("install_target", "")).strip("\n"),
            "targets": ("*" if not l["targets"] else " ".join(l["targets"])) if isinstance(l.get("targets"), list) else "",  # (*: [], all again)
            "test": str(l.get("test", "")).strip("\n"), "test_target": str(l.get("test_target", "")).strip("\n"),
            "list_targets": str(l.get("list_targets", "")).strip("\n"), "list_tests": str(l.get("list_tests", "")).strip("\n"), "test_wrapper": str(l.get("test_wrapper", "")),
            "test_on_build": bool(l.get("test_on_build")),
            "wrapper": str(l.get("wrapper", "")), "vars": vars_text(l.get("vars", {})),
            "needs": needs_text(l.get("needs")) if "needs" in l else "",
            "tunnel": tunnel_text(l["tunnel"]) if "tunnel" in l else "",
            "requires_env": ", ".join(l.get("requires_env", [])), "build_type": str(l.get("build_type", "")),
            **{k: json.dumps(l[k]) if l.get(k) else "" for k in ("cmake", "make", "autotools", "meson")}}  # (the page's fields of a build system)
  if kind == "machines":  # (title: the name shown; empty: its id)
    return {"title": d.get("title", ""), "host": d.get("host", ""), "root": d.get("root", ""), "description": d.get("description", "").strip(),
            "wrapper": d.get("wrapper", ""),
            "jobs": str(d.get("jobs", "")), "max_builds": str(d.get("max_builds", "")), "vars": vars_text(d.get("vars", {})),
            "flags": flags_text(d.get("flags")), **run_form(d.get("run")),
            "envs": {e: {"description": l.get("description", ""), "env": "\n".join(as_lines(l.get("env"))),
                         "wrapper": l.get("wrapper", ""), "jobs": str(l.get("jobs", "")), "vars": vars_text(l.get("vars", {})),
                         "flags": flags_text(l.get("flags")), **run_form(l.get("run"))}
                     for e, l in (d.get("envs") or {}).items()}}
  if d.get("build_system") == "make":
    d = make_as_dirs(d)
  out = layer(d)
  out.update(run_form(d.get("run")), test_targets="\n".join(d.get("test_targets", [])))
  out.update(title=d.get("title", ""), build_system=d.get("build_system", ""), path=d.get("path", ""), branch=d.get("branch", ""), description=d.get("description", "").strip(),
             current=bool(d.get("current") or d.get("untracked")), machines=list(d.get("machines", [])),
             envs=list(d["envs"]) if "envs" in d else None,
             on={m: layer(l) for m, l in d.get("on", {}).items()},
             by={var: {val: layer(l) for val, l in t.items()} for var, t in d.get("by", {}).items()},
             variants={v: dict(layer(l), machines=list(l.get("machines", [])), envs=list(l["envs"]) if "envs" in l else None,
                           branch=l.get("branch", ""), description=l.get("description", ""),
                           current=bool(l.get("current")))
                       for v, l in d.get("variants", {}).items()})
  return out


# The editor's step of a field of a machine's or code's form (a FieldError's path): its tab, marked '!'
MACHINE_STEP = {"title": "machine", "description": "machine", "host": "machine", "root": "machine"}
CODE_STEP = {"title": "code", "description": "code", "path": "code", "branch": "code", "current": "code", "build_system": "code",
             "machines": "where", "envs": "where", "env": "env", "wrapper": "env", "vars": "env", "needs": "env",
             "requires_env": "env", "tunnel": "tunnel"}


def form_step(kind: str, path: list) -> str | None:
  if not path:
    return None
  k = str(path[-1])
  if kind == "machines":
    if path[0] == "envs":
      return "runenvs" if k.startswith("run_") else "envs"
    return "run" if k.startswith("run_") else MACHINE_STEP.get(k, "builds")
  if path[0] in ("on", "variants", "by"):
    return path[0]
  return "run" if k.startswith("run_") else CODE_STEP.get(k, "build")


def from_form(kind: str, f: dict, name: str) -> dict:
  """The table of a machine or code from the page's form (empty fields left out). A bad value: a FieldError at its
  field (path: [key], [envs, E, key], [on, M, key], [variants, V, key], [by, VAR, VALUE, key]; a block's name: key
  name) and its step."""
  try:
    return entity_from_form(kind, f, name)
  except FieldError as e:
    if e.step is None:
      e.step = form_step(kind, e.path)
    raise


def entity_from_form(kind: str, f: dict, name: str) -> dict:
  def text(k, src=None):
    return str((src if src is not None else f).get(k) or "").strip("\n").rstrip()  # (an empty layer: nothing of the form's)

  def layer(l, where, p):
    out = {}
    if text("env", l).strip():
      out["env"] = text("env", l).strip("\n")
    if text("configure", l).strip():
      out["configure"] = text("configure", l)
    if text("build", l).strip():
      out["build"] = text("build", l)
    for k in ("install", "build_target", "install_target", "test", "test_target", "list_targets", "list_tests",
              "pre_configure", "pre_build", "pre_install", "pre_test"):
      if text(k, l).strip():
        out[k] = text(k, l)
    tg = [x for x in re.split(r"[,\s]+", text("targets", l)) if x]
    if tg == ["*"]:  # (all of them again: over a less specific layer's)
      out["targets"] = []
    elif tg:
      bad = [x for x in tg if not re.fullmatch(TARGET_NAME, x)]
      if bad:
        raise FieldError(f"{where}: build only these targets: {', '.join(bad)} is no target name (letters, digits and . _ + / : -; * alone: all of them)", [*p, "targets"])
      out["targets"] = list(dict.fromkeys(tg))
    if "build_target" in out and "{build_target}" not in out["build_target"]:
      raise FieldError(f"{where}: build target: {{build_target}} where the targets go (e.g. make -j {{jobs}} {{build_target}})", [*p, "build_target"])
    if "test_target" in out and "{test_target}" not in out["test_target"]:
      raise FieldError(f"{where}: test target: {{test_target}} where the test goes (e.g. ctest --test-dir {{build}} -R {{test_target}})", [*p, "test_target"])
    if text("test_wrapper", l).strip():
      out["test_wrapper"] = text("test_wrapper", l).strip()
    if l.get("test_on_build"):
      out["test_on_build"] = True
    if text("wrapper", l).strip():
      out["wrapper"] = text("wrapper", l).strip()
    if text("needs", l).strip():
      out["needs"] = parse_needs(l["needs"])
    if text("tunnel", l).strip():
      try:
        out["tunnel"] = parse_tunnel(text("tunnel", l), where)
      except ValueError as e:
        raise FieldError(str(e), [*p, "tunnel"]) from None
    if text("build_type", l).strip():
      out["build_type"] = text("build_type", l).strip()
    for sysk in ("cmake", "make", "autotools", "meson"):  # (the page's fields of a build system, as JSON)
      if text(sysk, l).strip():
        try:
          cm = json.loads(text(sysk, l))
        except ValueError:
          raise FieldError(f"{where}: {sysk}: not a table", [*p, sysk]) from None
        if cm:
          out[sysk] = cm
    req = [x for x in re.split(r"[,\s]+", text("requires_env", l)) if x]
    if req:
      bad = [x for x in req if not re.fullmatch(r"[A-Za-z_]\w*", x)]
      if bad:
        raise FieldError(f"{where} requires_env: {', '.join(bad)} is no name of an environment variable", [*p, "requires_env"])
      out["requires_env"] = list(dict.fromkeys(req))
    v = parse_vars(l.get("vars", ""), f"{where} vars", [*p, "vars"])
    if v:
      out["vars"] = v
    return out
  where = f"{kind}.{name}"
  if kind == "machines":
    out = {}
    for k in ("title", "description", "host", "root", "wrapper"):
      if text(k).strip():
        out[k] = text(k).strip()
    if text("jobs").strip():
      out["jobs"] = int(text("jobs")) if is_number(text("jobs")) else text("jobs").strip()
    if text("max_builds").strip():
      if not is_number(text("max_builds")) or int(text("max_builds")) < 1:
        raise FieldError(f"{where}: max_builds must be a number of builds (1 or more)", ["max_builds"])
      out["max_builds"] = int(text("max_builds"))
    v = parse_vars(f.get("vars", ""), f"{where} vars", ["vars"])
    if v:
      out["vars"] = v
    fl = parse_flags(f.get("flags", ""), where, ["flags"])
    if fl:
      out["flags"] = fl
    if "run_env" in f:  # (a form without them: kept as they were, save_entity)
      r = run_from_form(f, where, [])
      if r:
        out["run"] = r
    envs = {}
    for e, l in (f.get("envs") or {}).items():
      e = str(e).strip()
      if not VARIANT_RE.fullmatch(e):
        raise FieldError(f"{where}: environment name {e!r}: {VARIANT_RULE}", ["envs", e, "name"])
      if e in envs:
        raise FieldError(f"{where}: environment {e} twice", ["envs", e, "name"])
      el = {}
      for k in ("description", "wrapper"):
        if text(k, l).strip():
          el[k] = text(k, l).strip()
      if text("env", l).strip():
        el["env"] = text("env", l).strip("\n")
      if text("jobs", l).strip():
        el["jobs"] = int(text("jobs", l)) if is_number(text("jobs", l)) else text("jobs", l).strip()
      ev = parse_vars(l.get("vars", ""), f"{where}.envs.{e} vars", ["envs", e, "vars"])
      if ev:
        el["vars"] = ev
      efl = parse_flags(l.get("flags", ""), f"{where}.envs.{e}", ["envs", e, "flags"])
      if efl:
        el["flags"] = efl
      if "run_env" in l:
        r = run_from_form(l, f"{where}.envs.{e}", ["envs", e])
        if r:
          el["run"] = r
      envs[e] = el
    if envs:
      out["envs"] = envs
    return out
  out = {}
  for k in ("title", "description", "path"):
    if text(k).strip():
      out[k] = text(k).strip()
  if text("build_system").strip() and text("build_system").strip() != "custom":
    out["build_system"] = text("build_system").strip()
  if f.get("current"):  # (also what untracked = true was)
    out["current"] = True
  elif text("branch").strip():
    out["branch"] = text("branch").strip()
  if f.get("machines"):
    out["machines"] = list(f["machines"])
  if f.get("envs"):  # (none: all of them)
    out["envs"] = list(f["envs"])
  out.update(layer(f, where, []))
  tt = [x.strip() for x in text("test_targets").splitlines() if x.strip()]
  if tt:  # (the tests offered to run alone: names or regexes, one per line)
    out["test_targets"] = list(dict.fromkeys(tt))
  if "run_env" in f:
    r = run_from_form(f, where, [])
    if r:
      out["run"] = r
  by = {}
  for var, t in (f.get("by") or {}).items():
    if not re.fullmatch(r"[A-Za-z_]\w*", var or ""):
      raise FieldError(f"{where}: by {var!r}: the name of a machine var (letters, digits, _)", ["by", var, next(iter(t or {}), ""), "name"])
    for val, l in t.items():
      if not str(val).strip():
        raise FieldError(f"{where}: by {var}: a value (or {BY_UNSET}: not set, or {BY_DEFAULT}: the others) for each table", ["by", var, val, "name"])
      by.setdefault(var, {})[str(val).strip()] = layer(l, f"{where}.by.{var}.{val}", ["by", var, val])  # (an empty one counts: it matches)
  if by:
    out["by"] = by
  on = {m: layer(l, f"{where}.on.{m}", ["on", m]) for m, l in (f.get("on") or {}).items()}
  on = {m: l for m, l in on.items() if l}
  if on:
    out["on"] = on
  variants = {}
  for v, l in (f.get("variants") or {}).items():
    if not VARIANT_RE.fullmatch(v or ""):
      raise FieldError(f"{where}: variant name {v!r}: use {VARIANT_RULE}", ["variants", v, "name"])
    variants[v] = layer(l, f"{where}.variants.{v}", ["variants", v])
    if l.get("machines"):
      variants[v]["machines"] = list(l["machines"])
    if l.get("envs"):
      variants[v]["envs"] = list(l["envs"])
    if text("description", l).strip():
      variants[v]["description"] = text("description", l).strip()
    if l.get("current"):
      variants[v]["current"] = True
    elif text("branch", l).strip():
      variants[v]["branch"] = text("branch", l).strip()
  if variants:
    out["variants"] = variants
  return out
