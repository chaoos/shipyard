"""Build systems: a code's configure, build, install and test commands generated from data on its layers
([codes.C.cmake], [codes.C.by.VAR.VALUE.cmake], [codes.C.on.M.cmake], [codes.C.variants.V.cmake]; build_system =
"cmake"), with a record of every decision on the way: which layer set, changed, appended or removed what, and why
(render(explain=True), shipyard explain, the page's command view).

Merging, least specific layer first (code, by, on the machine, on the environment, variant): options and compilers
per name (the later layer wins), the flag lists and args appended (reset = [...] empties one first), generator,
install and tests replaced; unset = [...] removes options. An option's name may name a var: one option per element
of a list ("Kokkos_ARCH_{kokkos_arch}" = true), none for an empty one."""

from __future__ import annotations
import re

PH = re.compile(r"(?<!\$)\{([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)\}")
FLAGS = {"c_flags": "CMAKE_C_FLAGS", "cxx_flags": "CMAKE_CXX_FLAGS", "cuda_flags": "CMAKE_CUDA_FLAGS",
         "hip_flags": "CMAKE_HIP_FLAGS", "fortran_flags": "CMAKE_Fortran_FLAGS", "linker_flags": "CMAKE_EXE_LINKER_FLAGS"}
LISTS = (*FLAGS, "args")  # (appended; reset = [...] empties them)
COMPILERS = ("C", "CXX", "CUDA", "HIP", "Fortran")
CMAKE_KEYS = {"generator", "options", "unset", "compilers", "reset", "install", "tests", *LISTS}
NAME_TMPL = re.compile(r"(?:[A-Za-z0-9_.+-]|\{[A-Za-z_]\w*\})+")
NAME = re.compile(r"[A-Za-z0-9_.+-]+")
RESERVED = {"CMAKE_BUILD_TYPE": "build_type = \"Release\" (of the code, or of a layer)",
            **{v: f"{k} = [...] (appended layer by layer)" for k, v in FLAGS.items()},
            **{f"CMAKE_{c}_COMPILER": f"compilers = {{ {c} = \"...\" }}" for c in COMPILERS}}


def check_cmake(t, where: str):
  """A [cmake] table: its keys and their types (ValueError: what is wrong, where)."""
  if not isinstance(t, dict):
    raise ValueError(f"{where}: a table (options, unset, compilers, *_flags, reset, generator, args, install, tests)")
  bad = set(t) - CMAKE_KEYS
  if bad:
    raise ValueError(f"{where}: unknown key(s) {', '.join(sorted(bad))} (allowed: {', '.join(sorted(CMAKE_KEYS))})")
  if "generator" in t and not (isinstance(t["generator"], str) and t["generator"].strip()):
    raise ValueError(f"{where}.generator: the name of a CMake generator, e.g. \"Ninja\"")
  opts = t.get("options", {})
  if not isinstance(opts, dict):
    raise ValueError(f"{where}.options: a table NAME = value (true/false: ON/OFF)")
  for k, v in opts.items():
    if not NAME_TMPL.fullmatch(k):
      raise ValueError(f"{where}.options: {k!r}: a CMake variable name (letters, digits, _ . + -; {{var}} for a machine var)")
    if k in RESERVED:
      raise ValueError(f"{where}.options.{k}: set it as {RESERVED[k]}")
    if not isinstance(v, (bool, int, float, str)):
      raise ValueError(f"{where}.options.{k}: a value (true/false, a number or a string), not {v!r}")
  for k in ("unset", "reset", *LISTS):
    if k in t and not (isinstance(t[k], list) and all(isinstance(x, str) for x in t[k])):
      raise ValueError(f"{where}.{k}: a list of strings")
  for k in t.get("unset", []):
    if not NAME_TMPL.fullmatch(k):
      raise ValueError(f"{where}.unset: {k!r}: a CMake variable name")
  both = set(opts) & set(t.get("unset", []))
  if both:
    raise ValueError(f"{where}: {', '.join(sorted(both))} is set and unset in the same table")
  for k in t.get("reset", []):
    if k not in LISTS:
      raise ValueError(f"{where}.reset: {k!r}: one of {', '.join(LISTS)} (the lists that are appended)")
  comp = t.get("compilers", {})
  if not isinstance(comp, dict) or any(k not in COMPILERS or not isinstance(v, str) for k, v in comp.items()):
    raise ValueError(f"{where}.compilers: a table {{ {' | '.join(COMPILERS)} = \"compiler\" }}")
  for k in ("install", "tests"):
    if k in t and not isinstance(t[k], bool):
      raise ValueError(f"{where}.{k}: true or false")


def option_text(v) -> str:
  return ("ON" if v else "OFF") if isinstance(v, bool) else str(v)


def dq(text: str) -> str:
  """A shell word: as it is if plain, else in double quotes ($ and the placeholders still expand)."""
  if re.fullmatch(r"[\w@%+=:,./{}-]+", text):
    return text
  return '"' + re.sub(r'(["\\`])', r"\\\1", text) + '"'


def expand_name(tmpl: str, values: dict, lists: dict, where: str) -> tuple[list[tuple[str, str | None]], str | None]:
  """([(name, how: the placeholders it was filled with)], the list var it was expanded over) of an option's name."""
  phs = list(dict.fromkeys(PH.findall(tmpl)))
  if not phs:
    return [(tmpl, None)], None
  multi = [p for p in phs if p in lists and len(lists[p]) != 1]
  if len(multi) > 1:
    raise ValueError(f"{where}: {tmpl}: one var with several values at most ({', '.join(multi)})")

  def fill(el):
    def one(m):
      if multi and m[1] == multi[0]:
        return el
      if m[1] in values:
        return values[m[1]]
      raise ValueError(f"{where}: {tmpl}: unknown placeholder {{{m[1]}}} (known: the vars, {{prefix}}, {{src}}, …)")
    name = PH.sub(one, tmpl)
    if not NAME.fullmatch(name):
      raise ValueError(f"{where}: {tmpl} gives {name!r}: not a CMake variable name")
    return name
  if multi:
    return [(fill(e), f"{{{multi[0]}}} = {e}") for e in lists[multi[0]]], multi[0]
  return [(fill(None), ", ".join(f"{{{p}}} = {values.get(p, '')}" for p in phs))], None


def merge_cmake(tables: list[tuple[int, dict]], values: dict, lists: dict, table_of) -> tuple[dict, dict]:
  """(state, events) of the [cmake] tables of a build's layers, least specific first: tables [(layer number, table)],
  table_of(n): its TOML table. events: {key: [{layer, action, value, before, why}]}, key "option NAME", "compiler
  LANG", a list (cxx_flags, args), generator, install, tests; action default, set, same, change, unset, append, reset,
  expand (an option of a list var with no elements)."""
  st = {"options": {"CMAKE_INSTALL_PREFIX": "{prefix}"}, "compilers": {}, "lists": {k: [] for k in LISTS},
        "generator": None, "install": True, "tests": True}
  ev: dict[str, list] = {}

  def note(key, n, action, value=None, before=None, why=None):
    ev.setdefault(key, []).append({"layer": n, "action": action, "value": value, "before": before, "why": why})
  note("option CMAKE_INSTALL_PREFIX", None, "default", "{prefix}", why="the cmake preset: the install directory shipyard keeps for this build")
  note("install", None, "default", True, why="the cmake preset: an install step (cmake --install), unless install = false")
  note("tests", None, "default", True, why="the cmake preset: a test step (ctest), unless tests = false")
  for n, t in tables:
    w = f"{table_of(n)}.cmake"
    for k in t.get("reset", []):
      note(k, n, "reset", [], [x for x, _ in st["lists"][k]], "reset: what the layers before added is dropped")
      st["lists"][k] = []
    for tmpl in t.get("unset", []):
      names, _ = expand_name(tmpl, values, lists, f"{w}.unset")
      for name, how in names:
        if name in st["options"]:
          note(f"option {name}", n, "unset", None, st["options"].pop(name), how and f"{tmpl}: {how}")
        else:
          note(f"option {name}", n, "unset", None, None, "was not set before" + (f" ({tmpl}: {how})" if how else ""))
    for tmpl, v in t.get("options", {}).items():
      names, var = expand_name(tmpl, values, lists, f"{w}.options")
      if not names:
        note(f"option {tmpl}", n, "expand", None, None, f"no option: {{{var}}} has no values here")
      for name, how in names:
        val, before = option_text(v), st["options"].get(name)
        action = "set" if name not in st["options"] else "same" if before == val else "change"
        st["options"][name] = val
        note(f"option {name}", n, action, val, before, how and f"from {tmpl}: {how}")
    for lang, comp in t.get("compilers", {}).items():
      before = st["compilers"].get(lang)
      st["compilers"][lang] = comp
      note(f"compiler {lang}", n, "set" if before is None else "same" if before == comp else "change", comp, before)
    for k in LISTS:
      if k in t:
        st["lists"][k] += [(x, n) for x in t[k]]
        note(k, n, "append", list(t[k]), None)
    if "generator" in t:
      before = st["generator"]
      st["generator"] = t["generator"]
      note("generator", n, "set" if before is None else "same" if before == t["generator"] else "change", t["generator"], before)
    for k in ("install", "tests"):
      if k in t:
        before = st[k]
        st[k] = t[k]
        note(k, n, "same" if before == t[k] else "change", t[k], before)
  return st, ev


def decided_by(events: list) -> int | None:
  """The layer whose event made the value what it is (None: the preset's default)."""
  for e in reversed(events):
    if e["action"] in ("set", "change", "same", "unset", "reset", "default"):
      return e["layer"]
  return events[-1]["layer"] if events else None


def cmake_commands(st: dict, build_type: bool, study_args: bool) -> dict:
  """{command: {text, tokens [(text, key)]} or None} of the cmake preset: configure, build, build_target, install,
  test, test_target, list_targets, list_tests (with placeholders: render fills them in)."""
  conf = [("cmake -S {src} -B {build}", None)]
  if st["generator"]:
    conf.append((f"-G {dq(st['generator'])}", "generator"))
  if build_type:
    conf.append(("{cmake_build_type}", "build_type"))
  for lang, c in st["compilers"].items():
    conf.append((f"-DCMAKE_{lang}_COMPILER={dq(c)}", f"compiler {lang}"))
  for name, v in st["options"].items():
    conf.append((f"-D{name}={dq(v)}", f"option {name}"))
  for k, var in FLAGS.items():
    if st["lists"][k]:
      conf.append((f"-D{var}={dq(' '.join(x for x, _ in st['lists'][k]))}", k))
  conf += [(a, "args") for a, _ in st["lists"]["args"]]
  if study_args:
    conf.append(("{study_cmake_args}", "study"))

  def one(tokens, lines=False):  # (configure: a part per line)
    return {"text": (" \\\n  " if lines else " ").join(t for t, _ in tokens), "tokens": tokens}
  build = [("cmake --build {build} -j {jobs}", None)]
  test = [("ctest --test-dir {build} -j {jobs} --output-on-failure", None)]
  return {"configure": one(conf, True), "build": one(build),
          "build_target": one(build + [("--target {build_target}", "build_target")]),
          "install": one([("cmake --install {build}", "install")]) if st["install"] else None,
          "test": one(test) if st["tests"] else None,
          "test_target": one(test + [("-R {test_target}", "test_target")]) if st["tests"] else None,
          "list_targets": one([("cmake --build {build} --target help", None)]),
          "list_tests": one([("ctest --test-dir {build} -N", None)]) if st["tests"] else None}
