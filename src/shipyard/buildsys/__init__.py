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
CMAKE_KEYS = {"generator", "preset", "options", "unset", "compilers", "reset", "install", "tests", *LISTS}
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
  if "preset" in t and not (isinstance(t["preset"], str) and t["preset"].strip()):
    raise ValueError(f"{where}.preset: the name of a configure preset of the project's CMakePresets.json")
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


def merge_cmake(tables: list[tuple[int, dict]], values: dict, lists: dict, table_of, project: dict | None = None) -> tuple[dict, dict]:
  """(state, events) of the [cmake] tables of a build's layers, least specific first: tables [(layer number, table)],
  table_of(n): its TOML table. events: {key: [{layer, action, value, before, why}]}, key "option NAME", "compiler
  LANG", a list (cxx_flags, args), generator, install, tests; action default, set, same, change, unset, append, reset,
  expand (an option of a list var with no elements), preset (set by the configure preset). project: scan_cmake of the
  code's clone (install and tests by default if it has such rules; its presets)."""
  st = {"options": {"CMAKE_INSTALL_PREFIX": "{prefix}"}, "compilers": {}, "lists": {k: [] for k in LISTS},
        "generator": None, "install": True, "tests": True, "preset": None, "from_preset": set(), "generator_preset": False}
  ev: dict[str, list] = {}

  def note(key, n, action, value=None, before=None, why=None):
    ev.setdefault(key, []).append({"layer": n, "action": action, "value": value, "before": before, "why": why})
  note("option CMAKE_INSTALL_PREFIX", None, "default", "{prefix}", why="build system cmake: the install directory shipyard keeps for this build")
  scanned = bool(project and project.get("found"))
  if scanned:
    st["install"], st["tests"] = bool(project["install"]), bool(project["tests"])
    note("install", None, "default", st["install"], why=(f"the project has install() rules ({', '.join(project['install'][:2])})" if st["install"]
                                                         else "the project has no install() rules (in its local clone): no install step") + "; install = true/false decides")
    note("tests", None, "default", st["tests"], why=(f"the project has tests ({', '.join(project['tests'][:2])})" if st["tests"]
                                                     else "the project has no tests (no enable_testing, include(CTest) or add_test in its local clone)") + "; tests = true/false decides")
  else:
    note("install", None, "default", True, why="build system cmake: an install step (cmake --install), unless install = false")
    note("tests", None, "default", True, why="build system cmake: a test step (ctest), unless tests = false")
  chosen = [(n, t["preset"]) for n, t in tables if "preset" in t]
  for i, (n, name) in enumerate(chosen):
    before = chosen[i - 1][1] if i else None
    note("preset", n, "set" if before is None else "same" if before == name else "change", name, before)
  if chosen:
    n, name = chosen[-1]
    w = f"{table_of(n)}.cmake.preset"
    ps = (project or {}).get("presets") or {}
    if name not in ps:
      user = name in ((project or {}).get("user_presets") or [])
      raise ValueError(f"{w}: {name}: " + ("only in CMakeUserPresets.json, which is not in shipyard's checkout (it is not committed): move it to CMakePresets.json" if user
                       else f"not a configure preset of {(project or {}).get('path', 'the project')}/CMakePresets.json" + (f" (it has: {', '.join(visible_presets(ps))})" if visible_presets(ps) else " (it has none)")))
    if ps[name].get("hidden"):
      raise ValueError(f"{w}: {name} is a hidden preset (only for others to inherit from): choose one of {', '.join(visible_presets(ps)) or '(none)'}")
    pr = resolve_preset(ps, name)
    st["preset"] = name
    via = f"preset {name}" + (f" (from {', '.join(pr['from'][1:])})" if len(pr["from"]) > 1 else "") + " in CMakePresets.json"
    for k, v in pr["cacheVariables"].items():
      if k == "CMAKE_INSTALL_PREFIX":  # (before the default: shipyard's install directory wins)
        ev[f"option {k}"].insert(0, {"layer": None, "action": "preset", "value": v, "before": None,
                                     "why": f"{via}; shipyard's install directory wins over it"})
        continue
      st["options"][k] = v
      st["from_preset"].add(k)
      note(f"option {k}", None, "preset", v, why=via)
    if pr["generator"]:
      st["generator"], st["generator_preset"] = pr["generator"], True
      note("generator", None, "preset", pr["generator"], why=via)
    if pr["environment"]:
      note("preset environment", None, "preset", [f"{k}={v}" for k, v in pr["environment"].items()], why=f"{via}: set while configuring")
  for n, t in tables:
    w = f"{table_of(n)}.cmake"
    for k in t.get("reset", []):
      note(k, n, "reset", [], [x for x, _ in st["lists"][k]], "reset: what the layers before added is dropped")
      st["lists"][k] = []
    for tmpl in t.get("unset", []):
      names, _ = expand_name(tmpl, values, lists, f"{w}.unset")
      for name, how in names:
        if name in st["from_preset"]:
          raise ValueError(f"{w}.unset: {name} is set by the preset {st['preset']}: unset cannot remove it (set it to another value instead)")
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
        was_preset = name in st["from_preset"]
        st["options"][name] = val
        st["from_preset"].discard(name)
        note(f"option {name}", n, action, val, before, (how and f"from {tmpl}: {how}") or ("-D on the command line wins over the preset" if was_preset else None))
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
      st["generator"], st["generator_preset"] = t["generator"], False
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
    if e["action"] in ("set", "change", "same", "unset", "reset", "default", "preset"):
      return e["layer"]
  return events[-1]["layer"] if events else None


def cmake_commands(st: dict, build_type: bool, study_args: bool) -> dict:
  """{command: {text, tokens [(text, key)]} or None} of build system cmake: configure, build, build_target, install,
  test, test_target, list_targets, list_tests (with placeholders: render fills them in)."""
  conf = [("cmake -S {src} -B {build}", None)]
  if st.get("preset"):
    conf.append((f"--preset {dq(st['preset'])}", "preset"))
  if st["generator"] and not st.get("generator_preset"):
    conf.append((f"-G {dq(st['generator'])}", "generator"))
  if build_type:
    conf.append(("{cmake_build_type}", "build_type"))
  for lang, c in st["compilers"].items():
    conf.append((f"-DCMAKE_{lang}_COMPILER={dq(c)}", f"compiler {lang}"))
  for name, v in st["options"].items():
    if name in st.get("from_preset", ()):  # (the preset sets it)
      continue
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


# What the project says (its local clone, the working tree): the options it declares, whether it has install()
# rules and tests, its configure presets (CMakePresets.json); and what CMake ended up with (CMakeCache.txt).
OPTION = re.compile(r'^\s*(?:option|cmake_dependent_option)\s*\(\s*([A-Za-z_][\w.+-]*)\s+"((?:[^"\\]|\\.)*)"\s*([^\s)]*)', re.I | re.M)
CACHE_SET = re.compile(r'^\s*set\s*\(\s*([A-Za-z_][\w.+-]*)\s+("(?:[^"\\]|\\.)*"|[^\s)]*)\s+CACHE\s+(\w+)\s+"((?:[^"\\]|\\.)*)"', re.I | re.M)
INSTALL = re.compile(r"^\s*install\s*\(", re.I | re.M)
TESTS = re.compile(r"^\s*(?:enable_testing\s*\(|include\s*\(\s*CTest\s*\)|add_test\s*\()", re.I | re.M)
SCANNED: dict = {}


def scan_cmake(path, max_age=60) -> dict:
  """{found, path, files, options [{name, default, help, type, at}], install [file:line], tests [file:line], presets
  {name: {...}} (CMakePresets.json, its configure presets), user_presets [names] (CMakeUserPresets.json: not in a
  checkout), error} of a code's local clone (tracked CMake files; kept max_age seconds)."""
  import json
  import subprocess
  import time
  from pathlib import Path
  hit = SCANNED.get(str(path))
  if hit and time.time() - hit[0] < max_age:
    return hit[1]
  root = Path(str(path)).expanduser()
  out = {"found": False, "path": str(root), "files": 0, "options": [], "install": [], "tests": [], "presets": {},
         "user_presets": [], "error": None}
  if (root / "CMakeLists.txt").is_file():
    out["found"] = True
    try:
      names = subprocess.run(["git", "ls-files", "--", "CMakeLists.txt", "*/CMakeLists.txt", "*.cmake"], cwd=root,
                             capture_output=True, text=True, timeout=20).stdout.splitlines() or ["CMakeLists.txt"]
    except Exception:
      names = ["CMakeLists.txt"]
    seen = set()
    for n in names[:3000]:
      try:
        t = (root / n).read_text(errors="replace")
      except OSError:
        continue
      out["files"] += 1
      line = lambda pos: f"{n}:{t.count(chr(10), 0, pos) + 1}"
      for m in OPTION.finditer(t):
        if m[1] not in seen:
          seen.add(m[1])
          out["options"].append({"name": m[1], "default": m[3] or "OFF", "help": m[2], "type": "BOOL", "at": line(m.start(1))})
      for m in CACHE_SET.finditer(t):
        if m[1] not in seen and "${" not in m[1]:
          seen.add(m[1])
          out["options"].append({"name": m[1], "default": m[2].strip('"'), "help": m[4], "type": m[3].upper(), "at": line(m.start(1))})
      out["install"] += [line(m.start()) for m in INSTALL.finditer(t)][:3]
      out["tests"] += [line(m.start()) for m in TESTS.finditer(t)][:3]
    out["install"], out["tests"] = out["install"][:5], out["tests"][:5]
    for f, key in (("CMakePresets.json", "presets"), ("CMakeUserPresets.json", "user_presets")):
      try:
        ps = configure_presets(root, f)
      except (OSError, ValueError) as e:
        if (root / f).exists():
          out["error"] = f"{f}: {e}"
        continue
      out[key] = ps if key == "presets" else sorted(ps)
  SCANNED[str(path)] = (time.time(), out)
  return out


def configure_presets(root, name="CMakePresets.json", depth=0) -> dict:
  """{name: preset} of the configurePresets of a presets file (and of those it includes, relative to the file that
  includes them, as CMake), as written."""
  import json
  import os.path
  data = json.loads((root / name).read_text())
  out = {}
  for inc in data.get("include", []) if depth < 5 else []:
    out.update(configure_presets(root, os.path.join(os.path.dirname(name), inc), depth + 1))
  for p in data.get("configurePresets", []):
    if isinstance(p, dict) and p.get("name"):
      out[p["name"]] = p
  return out


def resolve_preset(presets: dict, name: str, depth=0) -> dict:
  """A configure preset with what it inherits: {cacheVariables {name: text}, generator, environment, from [names]}."""
  p = presets[name]
  out = {"cacheVariables": {}, "generator": None, "environment": {}, "from": [name]}
  inh = p.get("inherits", [])
  for parent in ([inh] if isinstance(inh, str) else inh) if depth < 10 else []:
    if parent in presets:
      r = resolve_preset(presets, parent, depth + 1)
      for k in ("cacheVariables", "environment"):
        out[k] = {**r[k], **out[k]}
      out["generator"] = out["generator"] or r["generator"]
      out["from"] += [x for x in r["from"] if x not in out["from"]]
  for k, v in (p.get("cacheVariables") or {}).items():
    if v is None:
      continue
    out["cacheVariables"][k] = option_text(v["value"] if isinstance(v, dict) else v)
  out["environment"].update(p.get("environment") or {})
  out["generator"] = p.get("generator") or out["generator"]
  return out


def parse_cache(text: str) -> list[dict]:
  """The entries of a CMakeCache.txt: [{name, type, value, help, advanced}] (not INTERNAL or STATIC ones)."""
  out, help_, adv = [], [], set()
  for line in text.splitlines():
    if line.startswith("//"):
      help_.append(line[2:].strip())
      continue
    m = re.match(r"^([^#:][^:]*):([A-Z]+)=(.*)$", line)
    if not m:
      help_ = []
      continue
    name, typ, val = m[1].strip('"'), m[2], m[3]
    if name.endswith("-ADVANCED") and typ == "INTERNAL":
      adv.add(name[:-9])
    elif typ not in ("INTERNAL", "STATIC"):
      out.append({"name": name, "type": typ, "value": val, "help": " ".join(help_)})
    help_ = []
  for e in out:
    e["advanced"] = e["name"] in adv
  return out


def cache_bool(v):
  """A CMake truth value as ON/OFF (else as it is)."""
  t = str(v).strip().upper()
  return "ON" if t in ("ON", "TRUE", "YES", "Y", "1") else "OFF" if t in ("OFF", "FALSE", "NO", "N", "0", "") else str(v)


def cache_compare(configure: str, entries: list[dict], preset: dict | None = None) -> list[dict]:
  """[{name, asked, cached, type, state, why}] of each -DNAME[:TYPE]=VALUE of a configure command (its text, filled in)
  against CMake's cache: same, differs, undeclared (UNINITIALIZED: the project does not declare it) or missing. A
  compiler by its name is the same as the full path CMake found for it; CMake's own variables (CMAKE_*) need no
  declaration."""
  import shlex
  try:
    words = shlex.split(configure.replace("\\\n", " "), comments=False)
  except ValueError:
    words = configure.split()
  asked = {}
  for i, w in enumerate(words):
    if w == "-D" and i + 1 < len(words):
      w = "-D" + words[i + 1]
    m = re.match(r"^-D([^:=]+)(?::\w+)?=(.*)$", w, re.S)
    if m:
      asked[m[1]] = m[2]
  for n, v in (preset or {}).items():  # (what the configure preset sets, unless a -D does)
    asked.setdefault(n, v)
  by = {e["name"]: e for e in entries}
  out = []
  for n, v in asked.items():
    e = by.get(n)
    if not e:
      out.append({"name": n, "asked": v, "cached": None, "type": None, "state": "missing",
                  "why": "not in the cache: it was written before this option was asked for (configure again)"})
      continue
    if "$" in v:
      out.append({"name": n, "asked": v, "cached": e["value"], "type": e["type"], "state": "shell",
                  "why": "a shell variable in the command: CMake got what the shell made of it"})
      continue
    boolish = e["type"] == "BOOL" or cache_bool(v) in ("ON", "OFF") and cache_bool(e["value"]) in ("ON", "OFF")
    same = cache_bool(v) == cache_bool(e["value"]) if boolish else v == e["value"]
    if not same and n.endswith("_COMPILER") and "/" not in v and e["value"].rsplit("/", 1)[-1] == v:
      out.append({"name": n, "asked": v, "cached": e["value"], "type": e["type"], "state": "same",
                  "why": "CMake keeps the full path of the compiler it found in the PATH"})
    elif e["type"] == "UNINITIALIZED" and n.startswith("CMAKE_"):
      out.append({"name": n, "asked": v, "cached": e["value"], "type": e["type"], "state": "same",
                  "why": "a variable of CMake's own: CMake reads it, the project need not declare it"})
    elif e["type"] == "UNINITIALIZED":
      out.append({"name": n, "asked": v, "cached": e["value"], "type": e["type"], "state": "undeclared",
                  "why": "the project does not declare it (no option() or set(… CACHE …)): misspelt, not used, or only read with if()"})
    elif same:
      out.append({"name": n, "asked": v, "cached": e["value"], "type": e["type"], "state": "same", "why": None})
    else:
      out.append({"name": n, "asked": v, "cached": e["value"], "type": e["type"], "state": "differs",
                  "why": "CMake has another value: the project sets it itself (FORCE), or the cache is older than the command (configure again)"})
  return out


def visible_presets(presets: dict) -> list[str]:
  """The configure presets one can choose (not the hidden ones)."""
  return sorted(n for n, p in presets.items() if not p.get("hidden"))


# ---- make, autotools, meson: the same idea as cmake, one table per layer ([codes.C.make], [… .autotools], [… .meson])
# maps: merged per name (the later layer wins; unset = [...] removes a name from any of them); lists: appended (reset);
# scalars: replaced. {var} in a map's names: one entry per element of a list var.
SPEC = {
  "make": {
    "maps": {"variables": "variable", "environment": "environment"},
    "lists": {"cflags": "CFLAGS", "cxxflags": "CXXFLAGS", "fflags": "FFLAGS", "cppflags": "CPPFLAGS", "ldflags": "LDFLAGS",
              "programs": None, "libraries": None, "headers": None},
    "scalars": {"dir": str, "file": str, "targets": list, "install_target": str, "test_target": str, "prefix_var": str,
                "install": bool, "tests": bool},
  },
  "autotools": {
    "maps": {"enable": "enable", "with": "with", "variables": "variable"},
    "lists": {"cflags": "CFLAGS", "cxxflags": "CXXFLAGS", "fflags": "FCFLAGS", "cppflags": "CPPFLAGS", "ldflags": "LDFLAGS", "args": None},
    "scalars": {"bootstrap": bool, "install": bool, "tests": bool},
  },
  "meson": {
    "maps": {"options": "option"},
    "lists": {"c_args": "c_args", "cpp_args": "cpp_args", "fortran_args": "fortran_args", "c_link_args": "c_link_args",
              "cpp_link_args": "cpp_link_args", "args": None},
    "scalars": {"backend": str, "install": bool, "tests": bool},
  },
}
# make with several Makefiles: [codes.C.make.dirs.DIR] (DIR: the -C directory, relative to the source), one make call
# each, in the order they are first written; the top of [make] holds what every directory gets. A layer's directory
# table wins over the top of that layer's [make]; a later (more specific) layer wins over an earlier one.
MAKE_COPIES = {"programs": "bin", "libraries": "lib", "headers": "include"}  # (installed: copied into {prefix}/…)
MAKE_DIR_KEYS = {"file", "targets", "variables", "environment", "unset", "reset", "install", "install_target", "prefix_var",
                 "tests", "test_target", "skip", *SPEC["make"]["lists"]}
MESON_BUILD_TYPES = {"Debug": "debug", "Release": "release", "RelWithDebInfo": "debugoptimized", "MinSizeRel": "minsize"}


def check_system(system: str, t, where: str):
  """A [make], [autotools] or [meson] table: its keys and their types (ValueError: what is wrong, where)."""
  sp = SPEC[system]
  keys = {*sp["maps"], *sp["lists"], *sp["scalars"], "unset", "reset"} | ({"dirs"} if system == "make" else set())
  if system == "make" and isinstance(t, dict) and "dirs" in t:
    if not isinstance(t["dirs"], dict) or not all(isinstance(x, dict) for x in t["dirs"].values()):
      raise ValueError(f"{where}.dirs: tables [… .make.dirs.DIR], DIR the directory of a Makefile (make -C DIR)")
    top = [k for k in ("dir", "file", "targets", *MAKE_COPIES) if k in t]
    if top:
      raise ValueError(f"{where}: {', '.join(top)} and dirs: with several directories, each says its own (in [… .make.dirs.DIR])")
    for d, dt in t["dirs"].items():
      if not d.strip() or d.startswith(("/", "~")) or ".." in d.split("/"):
        raise ValueError(f"{where}.dirs: {d!r}: a directory in the source (e.g. main, devel/quda)")
      bad = set(dt) - MAKE_DIR_KEYS
      if bad:
        raise ValueError(f"{where}.dirs.{d}: unknown key(s) {', '.join(sorted(bad))} (allowed: {', '.join(sorted(MAKE_DIR_KEYS))})")
      if "skip" in dt and not isinstance(dt["skip"], bool):
        raise ValueError(f"{where}.dirs.{d}.skip: true or false")
      check_system("make", {k: v for k, v in dt.items() if k != "skip"}, f"{where}.dirs.{d}")
    t = {k: v for k, v in t.items() if k != "dirs"}
  if not isinstance(t, dict):
    raise ValueError(f"{where}: a table ({', '.join(sorted(keys))})")
  bad = set(t) - keys
  if bad:
    raise ValueError(f"{where}: unknown key(s) {', '.join(sorted(bad))} (allowed: {', '.join(sorted(keys))})")
  for m in sp["maps"]:
    v = t.get(m, {})
    if not isinstance(v, dict):
      raise ValueError(f"{where}.{m}: a table NAME = value")
    for k, x in v.items():
      if not NAME_TMPL.fullmatch(k):
        raise ValueError(f"{where}.{m}: {k!r}: a name (letters, digits, _ . + -; {{var}} for a machine var)")
      if not isinstance(x, (bool, int, float, str)):
        raise ValueError(f"{where}.{m}.{k}: a value (true/false, a number or a string), not {x!r}")
  for k in ("unset", "reset", *sp["lists"]):
    if k in t and not (isinstance(t[k], list) and all(isinstance(x, str) for x in t[k])):
      raise ValueError(f"{where}.{k}: a list of strings")
  for k in t.get("reset", []):
    if k not in sp["lists"]:
      raise ValueError(f"{where}.reset: {k!r}: one of {', '.join(sp['lists'])} (the lists that are appended)")
  for k, typ in sp["scalars"].items():
    if k in t and not (isinstance(t[k], typ) and (typ is not list or all(isinstance(x, str) for x in t[k]))
                       and (typ is not str or t[k].strip())):
      raise ValueError(f"{where}.{k}: " + {bool: "true or false", str: "a name", list: "a list of names"}[typ])
  for k in MAKE_COPIES if system == "make" else ():
    for x in t.get(k, []):
      if x.startswith(("/", "~")) or ".." in x.split("/"):
        raise ValueError(f"{where}.{k}: {x!r}: a file the build makes, relative to its directory")
  if system == "make" and "variables" in t and "environment" in t:
    both = set(t["variables"]) & set(t["environment"])
    if both:
      raise ValueError(f"{where}: {', '.join(sorted(both))} both in variables and environment")


def merge_system(system: str, tables: list[tuple[int, dict]], values: dict, lists: dict, table_of, scan) -> tuple[dict, dict, dict]:
  """(state, events, project) of the [make] / [autotools] / [meson] tables of a build's layers, least specific first.
  scan(state's scalars so far): what the project says (defaults: install, tests, make's prefix variable and targets).
  events as merge_cmake's: keys "variable NAME", "environment NAME", "enable NAME", "with NAME", "option NAME", a list
  (cflags), a scalar (dir, install)."""
  if system == "make" and any("dirs" in t for _, t in tables):
    return merge_make_dirs(tables, values, lists, table_of, scan)
  sp = SPEC[system]
  st = {"maps": {m: {} for m in sp["maps"]}, "lists": {k: [] for k in sp["lists"]}, "scalars": {}}
  ev: dict[str, list] = {}

  def note(key, n, action, value=None, before=None, why=None):
    ev.setdefault(key, []).append({"layer": n, "action": action, "value": value, "before": before, "why": why})
  given = {}
  for _, t in tables:  # (the scalars as the layers set them: where the project's files are)
    given.update({k: t[k] for k in sp["scalars"] if k in t})
  project = scan(given)
  for k, (v, why) in project.get("defaults", {}).items():
    st["scalars"][k] = v
    note(k, None, "default", v, why=why)
  for n, t in tables:
    w = f"{table_of(n)}.{system}"
    for k in t.get("reset", []):
      note(k, n, "reset", [], [x for x, _ in st["lists"][k]], "reset: what the layers before added is dropped")
      st["lists"][k] = []
    for tmpl in t.get("unset", []):
      names, _ = expand_name(tmpl, values, lists, f"{w}.unset")
      for name, how in names:
        hit = [m for m in sp["maps"] if name in st["maps"][m]]
        for m in hit:
          note(f"{sp['maps'][m]} {name}", n, "unset", None, st["maps"][m].pop(name), how and f"{tmpl}: {how}")
        if not hit:
          note(f"{next(iter(sp['maps'].values()))} {name}", n, "unset", None, None, "was not set before")
    for m, label in sp["maps"].items():
      for tmpl, v in t.get(m, {}).items():
        names, var = expand_name(tmpl, values, lists, f"{w}.{m}")
        if not names:
          note(f"{label} {tmpl}", n, "expand", None, None, f"none: {{{var}}} has no values here")
        for name, how in names:
          for other, ol in sp["maps"].items():  # (make: a name is a variable or in the environment, not both)
            if other != m and name in st["maps"][other]:
              note(f"{ol} {name}", n, "unset", None, st["maps"][other].pop(name), f"now in {m}")
          before = st["maps"][m].get(name)
          action = "set" if before is None else "same" if before == v else "change"
          st["maps"][m][name] = v
          note(f"{label} {name}", n, action, v, before, how and f"from {tmpl}: {how}")
    for k in sp["lists"]:
      if k in t:
        st["lists"][k] += [(x, n) for x in t[k]]
        note(k, n, "append", list(t[k]), None)
    for k in sp["scalars"]:
      if k in t:
        before = st["scalars"].get(k)
        st["scalars"][k] = t[k]
        note(k, n, "set" if before is None else "same" if before == t[k] else "change", t[k], before)
  for k, why in project.get("warnings", {}).items():  # (e.g. a Makefile that sets CFLAGS = … itself: the environment's is lost)
    if k in ev or st["lists"].get(k) or any(k.split(" ", 1)[-1] in st["maps"][m] for m in sp["maps"]):
      note(k, None, "note", None, None, why)
  return st, ev, project


def merge_make_dirs(tables: list[tuple[int, dict]], values: dict, lists: dict, table_of, scan) -> tuple[dict, dict, dict]:
  """merge_system of make with [… .make.dirs.DIR]: each directory merged on its own (per layer: the top of [make],
  then the directory's table), its events under "DIR: …"; state {"dirs": [(DIR, state)]}, in the order they are
  first written (skip = true leaves one out)."""
  top = sorted({k for _, t in tables for k in ("dir", "file", "targets", *MAKE_COPIES) if k in t})
  if top:
    raise ValueError(f"make: {', '.join(top)} at the top of [make], and dirs: with several directories, each says its own "
                     "([… .make.dirs.DIR])")
  order = list(dict.fromkeys(d for _, t in tables for d in t.get("dirs", {})))
  out, ev, facts, names, found = [], {}, [], [], False
  for d in order:
    sub, skip = [], []
    for n, t in tables:
      head = {k: v for k, v in t.items() if k != "dirs"}
      if head:
        sub.append((n, head))
      dt = t.get("dirs", {}).get(d)
      if dt is not None:
        if "skip" in dt:
          skip.append((n, dt["skip"]))
        sub.append((n, {k: v for k, v in dt.items() if k != "skip"}))
    for n, on in skip:
      ev.setdefault(f"{d}: skip", []).append({"layer": n, "action": "set", "value": on, "before": None,
                                               "why": "left out: no make call in it" if on else "in again"})
    if skip and skip[-1][1]:
      continue
    st, e, pj = merge_system("make", sub, values, lists, table_of, lambda given, d=d: scan({**given, "dir": d}))
    st["scalars"]["dir"] = d
    out.append((d, st))
    ev.update({f"{d}: {k}": x for k, x in e.items()})
    found = found or pj.get("found", False)
    facts += [[f"{d}: {a}", b] for a, b in pj.get("facts", [])]
    names += [dict(x, dir=d) for x in pj.get("names", [])]
  if len(out) == 1:  # (one make call: its keys as those of a single Makefile)
    p = f"{out[0][0]}: "
    ev = {(k[len(p):] if k.startswith(p) else k): x for k, x in ev.items()}
    facts = [[a[len(p):] if a.startswith(p) else a, b] for a, b in facts]
  return {"dirs": out}, ev, {"found": found, "path": scan({}).get("path", ""), "facts": facts, "defaults": {}, "warnings": {},
                             "names": names, "dirs": order}


def configured_targets(code: dict) -> list:
  """The targets a code's configuration names: its targets (in any layer: what it builds only) and those of its [make]
  tables (at the top or per directory): what a Build of some targets and a study offer first."""
  layers = [code, *code.get("variants", {}).values(), *code.get("on", {}).values(),
            *[l for t in code.get("by", {}).values() for l in t.values()]]
  return list(dict.fromkeys([x for l in layers for x in l.get("targets", [])] + make_declared_targets(code)))


def make_declared_targets(code: dict) -> list:
  """The targets a code's [make] tables name (at the top or per directory, in any layer): what a study can build alone."""
  layers = [code, *code.get("variants", {}).values(), *code.get("on", {}).values(),
            *[l for t in code.get("by", {}).values() for l in t.values()]]
  out = []
  for l in layers:
    m = l.get("make") or {}
    out += m.get("targets", []) + [x for dt in (m.get("dirs") or {}).values() for x in dt.get("targets", [])]
  return list(dict.fromkeys(out))


def value_word(v) -> str:
  return ("ON" if v else "OFF") if isinstance(v, bool) else str(v)


def make_commands(st: dict) -> dict:
  """The commands of build system make: one make call ({"dirs": [(DIR, state)]}: one per directory, in order), each
  token's key under "DIR: " then; install: make install where the Makefile has it, then the programs, libraries and
  headers copied into {prefix}/bin, lib, include."""
  out = {k: None for k in ("configure", "build", "build_target", "install", "test", "test_target", "list_targets", "list_tests")}
  dirs = st["dirs"] if "dirs" in st else [(st["scalars"].get("dir") or "", st)]
  multi = len(dirs) > 1  # (several make calls; one directory: as a single Makefile)
  dirs = [("" if d == "." else d, s) for d, s in dirs]  # (".": the source itself)

  def parts(d, s):  # (the environment, make and its options, the variables)
    P = f"{d or '.'}: " if multi else ""
    sc, maps = s["scalars"], s["maps"]
    env = [(f"{var}={dq(' '.join(x for x, _ in s['lists'][k]))}", P + k) for k, var in SPEC["make"]["lists"].items()
           if var and s["lists"][k]]
    env += [(f"{k}={dq(value_word(v))}", f"{P}environment {k}") for k, v in maps["environment"].items()]
    base = [("make", None)] + ([(f"-C {dq(d)}", None if multi else "dir")] if d else []) \
        + ([(f"-f {dq(sc['file'])}", P + "file")] if sc.get("file") else [])
    var = [(f"{k}={dq(value_word(v))}", f"{P}variable {k}") for k, v in maps["variables"].items()]
    return P, env, base, var

  def lines(cmds):  # (several commands, one after the other: the first that fails stops the step)
    cmds = [c for c in cmds if c]
    if not cmds:
      return None
    return {"text": "\n".join(c["text"] for c in cmds), "tokens": [t for c in cmds for t in c["tokens"]]}
  jobs = [("-j {jobs}", None)]
  build, inst, test, cases = [], [], [], []
  copies = {k: [] for k in MAKE_COPIES}
  for d, s in dirs:
    P, env, base, var = parts(d, s)
    sc = s["scalars"]
    tg = sc.get("targets") or []
    build.append(wrapped(env, base + jobs, var + [(" ".join(dq(x) for x in tg), P + "targets")] * bool(tg)))
    if tg:
      cases.append((d, tg, wrapped(env, base + jobs, var + [('"$t"', None)])))
    if sc.get("install"):
      pv = [(f"{sc['prefix_var']}={{prefix}}", P + "prefix_var")] if sc.get("prefix_var") else []
      inst.append(wrapped(env, base, var + pv + [(dq(sc.get("install_target") or "install"), P + "install_target")]))
    for k in MAKE_COPIES:
      copies[k] += [(dq(f"{d}/{x}" if d else x), P + k) for x, _ in s["lists"][k]]
    if sc.get("tests"):
      test.append(wrapped(env, base, var + [(dq(sc.get("test_target") or "test"), P + "test_target")]))
  for k, sub in MAKE_COPIES.items():
    if copies[k]:
      inst.append(wrapped([], [(f"mkdir -p {{prefix}}/{sub} && cp -v", None)], copies[k] + [(f"{{prefix}}/{sub}/", None)]))
  out["build"], out["install"], out["test"] = lines(build), lines(inst), lines(test)
  if not multi and dirs:
    P, env, base, var = parts(*dirs[0])
    out["build_target"] = wrapped(env, base + jobs, var + [("{build_target}", "build_target")])
  elif cases:  # (a Build of some targets: each in the directory that names it)
    known = ", ".join(x for _, tg, _ in cases for x in tg)
    toks = [('for t in {build_target}; do\n  case "$t" in', None)]
    for d, tg, c in cases:
      toks += [("\n    " + "|".join(dq(x) for x in tg) + ")", f"{d or '.'}: targets"), ("\n      " + c["text"].replace("\n", "\n      ") + " || exit $? ;;", None)]
    toks += [(f'\n    *) echo "[shipyard] $t: not a target of the directories of [make] ({known})" >&2; exit 1 ;;\n  esac\ndone', None)]
    out["build_target"] = {"text": "".join(t for t, _ in toks), "tokens": toks}
  return out


def wrapped(env, head, rest, width=80):  # (make: one line if it fits, else a part per line after make and its options)
  tokens = env + head + rest
  flat = " ".join(t for t, _ in tokens)
  if len(flat) <= width or not rest:
    return {"text": flat, "tokens": tokens}
  first = " ".join(t for t, _ in env + head)
  ls = [first] if len(first) <= width else [t for t, _ in env] + [" ".join(t for t, _ in head)]
  return {"text": " \\\n  ".join(ls + [t for t, _ in rest]), "tokens": tokens}


def system_commands(system: str, st: dict, build_type: str | None) -> dict:
  """{command: {text, tokens [(text, key)]} or None} of build system make, autotools or meson (placeholders kept)."""
  if system == "make":
    return make_commands(st)
  sp, sc, maps = SPEC[system], st["scalars"], st["maps"]

  def one(tokens, sep=" "):
    return {"text": sep.join(t for t, _ in tokens), "tokens": tokens}

  flags = [(f"{var}={dq(' '.join(x for x, _ in st['lists'][k]))}", k) for k, var in sp["lists"].items()
           if var and st["lists"][k]]
  out = {k: None for k in ("configure", "build", "build_target", "install", "test", "test_target", "list_targets", "list_tests")}
  if system == "autotools":
    conf = []
    if sc.get("bootstrap"):
      conf.append(("[ -x {src}/configure ] || autoreconf -fi {src}\n", "bootstrap"))
    conf += [("mkdir -p {build} && cd {build} && {src}/configure --prefix={prefix}", None)]
    for k, v in maps["enable"].items():
      conf.append((f"--{'enable' if v not in (False, 'no') else 'disable'}-{k}" + (f"={dq(str(v))}" if not isinstance(v, bool) and v not in ("yes", "no") else ""), f"enable {k}"))
    for k, v in maps["with"].items():
      conf.append((f"--{'with' if v is not False else 'without'}-{k}" + (f"={dq(value_word(v))}" if not isinstance(v, bool) else ""), f"with {k}"))
    conf += [(dq(a), "args") for a, _ in st["lists"]["args"]]
    conf += [(f"{k}={dq(value_word(v))}", f"variable {k}") for k, v in maps["variables"].items()] + flags
    out["configure"] = {"text": " \\\n  ".join(t for t, _ in conf).replace("\n \\\n  ", "\n"), "tokens": conf}
    out["build"] = one([("make -C {build} -j {jobs}", None)])
    out["build_target"] = one([("make -C {build} -j {jobs}", None), ("{build_target}", "build_target")])
    if sc.get("install"):
      out["install"] = one([("make -C {build} install", "install")])
    if sc.get("tests"):
      out["test"] = one([("make -C {build} -j {jobs} check", "tests")])
      out["test_target"] = one([("make -C {build} -j {jobs} check", "tests"), ("TESTS={test_target}", "test_target")])
  elif system == "meson":
    conf = [("meson setup $([ -f {build}/meson-private/coredata.dat ] && echo --reconfigure) {build} {src} --prefix={prefix}", None)]
    if build_type:
      conf.append((f"--buildtype={dq(MESON_BUILD_TYPES.get(build_type, build_type))}", "build_type"))
    if sc.get("backend"):
      conf.append((f"--backend={dq(sc['backend'])}", "backend"))
    conf += [(f"-D{k}={dq(str(v).lower() if isinstance(v, bool) else str(v))}", f"option {k}") for k, v in maps["options"].items()]
    conf += [(f"-D{var}={dq(' '.join(x for x, _ in st['lists'][k]))}", k) for k, var in sp["lists"].items() if var and st["lists"][k]]
    conf += [(dq(a), "args") for a, _ in st["lists"]["args"]]
    out["configure"] = one(conf, " \\\n  ")
    out["build"] = one([("meson compile -C {build} -j {jobs}", None)])
    out["build_target"] = one([("meson compile -C {build} -j {jobs}", None), ("{build_target}", "build_target")])
    if sc.get("install"):
      out["install"] = one([("meson install -C {build}", "install")])
    if sc.get("tests"):
      out["test"] = one([("meson test -C {build} --print-errorlogs", "tests")])
      out["test_target"] = one([("meson test -C {build} --print-errorlogs", "tests"), ("{test_target}", "test_target")])
      out["list_tests"] = one([("meson test -C {build} --list", "tests")])
  return out


# ---- what the project says (its local clone, the working tree), per build system
MAKE_ASSIGN = re.compile(r"^\s*(?:override\s+|export\s+)?([A-Za-z_]\w*)\s*(\?=|::?=|\+=|!=|=)", re.M)


def scan_make(path, given: dict) -> dict:
  """{found, path, facts [[label, text]], defaults {key: (value, why)}, warnings {event key: why}, names [{name, ...}]}
  of a Makefile (dir, file as the layers give them)."""
  from pathlib import Path
  from ..logs import make_targets
  root = Path(str(path)).expanduser() / (given.get("dir") or ".")
  names = [given["file"]] if given.get("file") else ["GNUmakefile", "makefile", "Makefile"]
  f = next((root / n for n in names if (root / n).is_file()), None)
  out = {"found": bool(f), "path": str(root), "facts": [], "defaults": {}, "warnings": {}, "names": []}
  if not f:
    out["facts"].append(["Makefile", f"none in {root}"])
    out["defaults"] = {"install": (True, "build system make: an install step (no Makefile found to read)"),
                       "tests": (False, "build system make: no test step (no Makefile found to read)"),
                       "prefix_var": ("PREFIX", "build system make: PREFIX={prefix} for make install (no Makefile found to read)")}
    return out
  text = f.read_text(errors="replace")
  targets = make_targets(text)
  ops = {}
  for m in MAKE_ASSIGN.finditer(text):
    ops.setdefault(m[1], set()).add(m[2])
  rel = f.relative_to(Path(str(path)).expanduser()) if str(f).startswith(str(Path(str(path)).expanduser())) else f
  prefix = "PREFIX" if re.search(r"\$[({]PREFIX[)}]", text) else "prefix" if re.search(r"\$[({]prefix[)}]", text) else None
  has_install = "install" in targets
  test = "test" if "test" in targets else "check" if "check" in targets else None
  d = out["defaults"]
  d["install"] = (has_install, f"{rel} has {'an' if has_install else 'no'} install target")
  d["tests"] = (bool(test), f"{rel} has a {test} target" if test else f"{rel} has no test or check target")
  if test:
    d["test_target"] = (test, f"{rel} has a {test} target")
  if prefix:
    d["prefix_var"] = (prefix, f"{rel} installs to $({prefix}): {prefix}={{prefix}} for make install")
  elif has_install:
    out["warnings"]["install"] = f"{rel} uses neither $(PREFIX) nor $(prefix): make install may not go to shipyard's install directory (set prefix_var)"
  for k, var in SPEC["make"]["lists"].items():
    o = ops.get(var, set())
    if o & {"=", ":=", "::="} and not o & {"?="}:
      out["warnings"][k] = (f"{rel} sets {var} itself ({'/'.join(sorted(o))}): the environment's {var} is lost; "
                            f"put it in variables ({var} = \"…\" on the command line) instead")
  for name, o in sorted(ops.items()):
    out["names"].append({"name": name, "help": f"{'/'.join(sorted(o))} in {rel}", "map": "environment" if o == {"?="} else "variables"})
  out["facts"] = [["Makefile", str(rel)], ["targets", ", ".join(targets[:20]) + (" …" if len(targets) > 20 else "") or "none found"],
                  ["install", f"$({prefix})" if prefix else ("an install target, without $(PREFIX)" if has_install else "no install target")],
                  ["tests", f"make {test}" if test else "none"],
                  ["set with ?= (the environment may set them)", ", ".join(n for n, o in sorted(ops.items()) if "?=" in o) or "none"]]
  return out


def make_dirs(path, limit=80) -> list:
  """The directories of a clone with a Makefile (tracked; else found), each {name, targets, variables}: what the form
  offers for [… .make.dirs.DIR]."""
  import subprocess
  from pathlib import Path
  from ..logs import make_targets
  root = Path(str(path)).expanduser()
  try:
    files = subprocess.run(["git", "ls-files", "--", "Makefile", "*/Makefile", "makefile", "*/makefile", "GNUmakefile", "*/GNUmakefile"],
                           cwd=root, capture_output=True, text=True, timeout=10).stdout.split()
  except (OSError, subprocess.SubprocessError):
    files = []
  if not files and root.is_dir():
    files = [str(f.relative_to(root)) for f in root.rglob("[Mm]akefile") if ".git" not in f.parts][:limit * 2]
  out = {}
  for f in sorted(files, key=lambda x: (x.count("/"), x)):
    d = str(Path(f).parent)
    if d in out or len(out) >= limit:
      continue
    try:
      text = (root / f).read_text(errors="replace")
    except OSError:
      continue
    out[d] = {"name": d, "file": Path(f).name,  # (".": the source itself)
              "targets": [t for t in make_targets(text) if t not in ("all", "clean", "install", ".PHONY")][:40],
              "variables": sorted({m[1] for m in MAKE_ASSIGN.finditer(text)})[:80]}
  return list(out.values())


AC_ARG = re.compile(r"AC_ARG_(ENABLE|WITH)\(\s*\[?([\w-]+)\]?\s*,\s*(?:\[?\s*AS_HELP_STRING\(\s*\[?[^],]*\]?\s*,\s*\[([^\]]*)\])?", re.S)


def scan_autotools(path, given: dict) -> dict:
  from pathlib import Path
  root = Path(str(path)).expanduser()
  ac = next((root / n for n in ("configure.ac", "configure.in") if (root / n).is_file()), None)
  has_conf = (root / "configure").is_file()
  out = {"found": bool(ac or has_conf), "path": str(root), "facts": [], "defaults": {}, "warnings": {}, "names": []}
  text = ac.read_text(errors="replace") if ac else ""
  for m in AC_ARG.finditer(text):
    out["names"].append({"name": m[2], "help": (m[3] or "").strip(), "map": m[1].lower()})
  am = "\n".join(p.read_text(errors="replace") for p in root.rglob("Makefile.am") if ".git" not in p.parts) if ac else ""
  tests = bool(re.search(r"^\s*(TESTS|check_PROGRAMS|check_SCRIPTS)\s*\+?=", am, re.M))
  out["defaults"] = {"bootstrap": (not has_conf, "the project has no configure script: autoreconf -fi makes it" if not has_conf
                                   else "the project has its configure script"),
                     "install": (True, "build system autotools: make install"),
                     "tests": (tests, "Makefile.am has TESTS or check_PROGRAMS: make check" if tests else "no TESTS or check_PROGRAMS in Makefile.am")}
  out["facts"] = [["configure.ac", str(ac.relative_to(root)) if ac else "none"], ["configure", "in the repository" if has_conf else "not there (made by autoreconf -fi)"],
                  ["options", ", ".join(("--enable-" if x["map"] == "enable" else "--with-") + x["name"] for x in out["names"][:30]) or "none found"],
                  ["tests", "make check" if tests else "none found"]]
  return out


MESON_OPT = re.compile(r"option\(\s*'([\w-]+)'\s*,([^)]*)\)", re.S)


def scan_meson(path, given: dict) -> dict:
  from pathlib import Path
  root = Path(str(path)).expanduser()
  out = {"found": (root / "meson.build").is_file(), "path": str(root), "facts": [], "defaults": {}, "warnings": {}, "names": []}
  of = next((root / n for n in ("meson.options", "meson_options.txt") if (root / n).is_file()), None)
  for m in MESON_OPT.finditer(of.read_text(errors="replace") if of else ""):
    typ = re.search(r"type\s*:\s*'(\w+)'", m[2])
    val = re.search(r"value\s*:\s*('[^']*'|\w+|\[[^\]]*\])", m[2])
    desc = re.search(r"description\s*:\s*'([^']*)'", m[2])
    out["names"].append({"name": m[1], "help": desc[1] if desc else "", "map": "options", "type": typ[1] if typ else "",
                         "default": val[1].strip("'") if val and not val[1].startswith("[") else None})
  builds = "\n".join(p.read_text(errors="replace") for p in root.rglob("meson.build") if ".git" not in p.parts) if out["found"] else ""
  inst, tests = bool(re.search(r"install\s*:\s*true", builds)), bool(re.search(r"\btest\s*\(", builds))
  out["defaults"] = {"install": (inst, "meson.build installs something (install : true)" if inst else "nothing in meson.build has install : true"),
                     "tests": (tests, "meson.build has test()" if tests else "no test() in meson.build")}
  out["facts"] = [["meson.build", "found" if out["found"] else "none"], ["options", ", ".join(x["name"] for x in out["names"][:30]) or "none"],
                  ["install", "yes" if inst else "nothing installed"], ["tests", "test()" if tests else "none"]]
  return out


SCANS = {"make": scan_make, "autotools": scan_autotools, "meson": scan_meson}


def scan_project(system: str, path, given: dict, max_age=60) -> dict:
  """SCANS[system] of a code's clone (kept max_age seconds)."""
  import json
  import time
  key = (system, str(path), json.dumps({k: given.get(k) for k in ("dir", "file")}))
  hit = SCANNED.get(key)
  if hit and time.time() - hit[0] < max_age:
    return hit[1]
  out = SCANS[system](path, given)
  SCANNED[key] = (time.time(), out)
  return out


# ---- the flags of a machine and its environment ([machines.M.flags], [machines.M.envs.E.flags]): for every code
# built there, the first layer of the flag lists of a generated build system (the code's add to them; reset = […]
# in a layer drops them), and {cflags}, {cxxflags}, … for commands written by hand.
MACHINE_FLAGS = {"c": "C", "cxx": "C++", "fortran": "Fortran", "cuda": "CUDA", "hip": "HIP", "ld": "linker"}
FLAG_PLACEHOLDERS = {"c": "cflags", "cxx": "cxxflags", "fortran": "fflags", "cuda": "cudaflags", "hip": "hipflags", "ld": "ldflags"}
FLAGS_INTO = {  # (kind: the lists of each build system it goes into)
  "cmake": {"c": ["c_flags"], "cxx": ["cxx_flags"], "fortran": ["fortran_flags"], "cuda": ["cuda_flags"], "hip": ["hip_flags"], "ld": ["linker_flags"]},
  "make": {"c": ["cflags"], "cxx": ["cxxflags"], "fortran": ["fflags"], "ld": ["ldflags"]},
  "autotools": {"c": ["cflags"], "cxx": ["cxxflags"], "fortran": ["fflags"], "ld": ["ldflags"]},
  "meson": {"c": ["c_args"], "cxx": ["cpp_args"], "fortran": ["fortran_args"], "ld": ["c_link_args", "cpp_link_args"]},
}


def check_flags(t, where: str):
  """A flags table of a machine or environment: kind = ["-flag", …]."""
  if not isinstance(t, dict):
    raise ValueError(f"{where}: a table ({', '.join(MACHINE_FLAGS)}) = [\"-flag\", …]")
  for k, v in t.items():
    if k not in MACHINE_FLAGS:
      raise ValueError(f"{where}: {k!r}: one of {', '.join(MACHINE_FLAGS)}")
    if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
      raise ValueError(f"{where}.{k}: a list of flags, e.g. [\"-O3\", \"-march=native\"]")


def machine_flags_table(system: str, flags: dict) -> tuple[dict, dict]:
  """(the table of the machine's flags for a build system's merge, {list key: kind}); kinds it has no list for are left out."""
  into, table, kind_of = FLAGS_INTO.get(system, {}), {}, {}
  for kind, xs in (flags or {}).items():
    for key in into.get(kind, []):
      if xs:
        table[key], kind_of[key] = list(xs), kind
  return table, kind_of


# ---- the environment of a build (its env lines): what the compilers and build tools read of it, and whether it
# reaches them in this build (the page's Environment section, shipyard explain)
ASSIGN = re.compile(r"(?:^|[\s;&|(])(?:export\s+|declare\s+-x\s+)?([A-Za-z_][A-Za-z0-9_]*)\+?=")
FLAG_VARS = {"CFLAGS": ("c", "C", "c_args"), "CXXFLAGS": ("cxx", "CXX", "cpp_args"), "FFLAGS": ("fortran", "Fortran", "fortran_args"),
             "FCFLAGS": ("fortran", "Fortran", "fortran_args"), "CUDAFLAGS": ("cuda", "CUDA", None), "HIPFLAGS": ("hip", "HIP", None),
             "LDFLAGS": ("ld", "EXE_LINKER", "c?(?:pp)?_link_args")}
COMPILER_VARS = {"CC": "C", "CXX": "CXX", "FC": "Fortran", "CUDACXX": "CUDA", "HIPCXX": "HIP"}
READ_ALWAYS = {
  "HIPCC_COMPILE_FLAGS_APPEND": "read by hipcc on every compile, whatever the build system",
  "HIPCC_LINK_FLAGS_APPEND": "read by hipcc on every link, whatever the build system",
  "NVCC_APPEND_FLAGS": "read by nvcc on every call, whatever the build system",
  "NVCC_PREPEND_FLAGS": "read by nvcc on every call, whatever the build system",
  "CPATH": "read by gcc and clang on every compile: more include directories",
  "LIBRARY_PATH": "read by gcc and clang on every link: more library directories",
  "LD_LIBRARY_PATH": "where programs find shared libraries when they run (also the tests)",
  "CMAKE_PREFIX_PATH": "where CMake's find_package looks, at configure",
  "PKG_CONFIG_PATH": "where pkg-config looks (configure, CMake's and meson's pkg-config checks)",
  "MAKEFLAGS": "read by make on every call",
  "CMAKE_GENERATOR": "CMake's generator for a new build directory (unless -G)",
  "CMAKE_BUILD_PARALLEL_LEVEL": "cmake --build's parallel jobs (unless -j)",
}
RUNS = {"cmake": re.compile(r"(?:^|[\s;&|(])cmake\s+(?!--build|--install|-E\b|--version)"), "make": re.compile(r"(?:^|[\s;&|(])make\b"),
        "configure": re.compile(r"(?:^|[\s;&|(/])configure\b(?!\s*=)"), "meson": re.compile(r"\bmeson\s+setup\b")}


def env_notes(lines: list[str], commands: dict) -> list[dict]:
  """What becomes of the variables the env lines set that compilers and build tools read: [{line (its index), var,
  level (info, warn), note}]. commands: the final text of configure, build, install, test (what runs)."""
  text = "\n".join(str(commands.get(k) or "") for k in ("configure", "build", "install", "test"))
  runs = {k: bool(r.search(text)) for k, r in RUNS.items()}
  make_cmd = "\n".join(l for l in text.splitlines() if RUNS["make"].search(l))  # (make's own command lines: VAR=… there)
  out, seen = [], set()
  for i, line in enumerate(lines):
    if line.lstrip().startswith("#"):
      continue
    for var in dict.fromkeys(ASSIGN.findall(line)):
      if var in seen:
        continue
      notes = []  # (level, text)
      if re.search(rf"\$\{{?{var}\b", text) and (var in FLAG_VARS or var in COMPILER_VARS or var == "CPPFLAGS"):
        cl = next((l.strip() for l in text.splitlines() if re.search(rf"\$\{{?{var}\b", l)), "")
        notes.append(("info", f"the commands use it: {cl[:120]}"))
      elif var in FLAG_VARS:
        kind, lang, meson = FLAG_VARS[var]
        if runs["cmake"]:
          if re.search(rf"-DCMAKE_{lang}_FLAGS(?::\w+)?=", text):
            notes.append(("warn", f"ignored by CMake: the configure command sets -DCMAKE_{lang}_FLAGS, and CMake takes {var} only when nothing "
                                  f"sets them, as their initial value. Put them in flags.{kind} of the machine or environment: they go into "
                                  f"-DCMAKE_{lang}_FLAGS before the code's"))
          else:
            notes.append(("info", f"CMake takes it as the initial CMAKE_{lang}_FLAGS, at the first configure of a build directory only: a "
                                  f"change later does not reach a build configured before (Clean). flags.{kind} of the machine reaches every configure"))
        if runs["make"]:
          if re.search(rf"(?:^|\s){var}=", make_cmd):
            notes.append(("warn", f"replaced: the make command sets {var}=… itself (the code's flags), and that wins over the exported one. "
                                  f"Put them in flags.{kind} of the machine or environment: they go into {var} with the code's"))
          elif var != "CUDAFLAGS" and var != "HIPFLAGS":
            notes.append(("info", f"make: a Makefile's {var} += … adds to it; one that sets {var} = … itself drops it (then: the code's variables)"))
        if runs["configure"]:
          if re.search(rf"(?:^|\s){var}=", text) and not runs["make"]:
            notes.append(("warn", f"replaced: configure is given {var}=… (the code's flags), which wins over the exported one. Put them in "
                                  f"flags.{kind} of the machine or environment"))
          else:
            notes.append(("info", "configure takes it when it runs (a change later: Configure again)"))
        if runs["meson"] and meson:
          if re.search(rf"-D{meson}=", text):
            notes.append(("warn", f"ignored by meson: the setup command sets -D{meson if '?' not in meson else 'c(pp)_link_args'}, and meson takes {var} "
                                  f"only as its initial value. Put them in flags.{kind} of the machine or environment"))
          else:
            notes.append(("info", "meson takes it at the first setup of a build directory only (a change later: Clean)"))
      elif var == "CPPFLAGS":
        if runs["cmake"]:
          notes.append(("info", "CMake does not read CPPFLAGS"))
        if runs["make"] or runs["configure"]:
          notes.append(("info", "make and configure read it (a Makefile that sets CPPFLAGS = … itself drops it)"))
      elif var in COMPILER_VARS:
        lang = COMPILER_VARS[var]
        if runs["cmake"]:
          if re.search(rf"-DCMAKE_{lang}_COMPILER(?::\w+)?=", text):
            notes.append(("warn", f"ignored by CMake: the configure command sets -DCMAKE_{lang}_COMPILER"))
          else:
            notes.append(("info", f"CMake takes it as the {lang} compiler at the first configure of a build directory only (a change later: Clean)"))
        if runs["make"]:
          if re.search(rf"(?:^|\s){var}=", make_cmd):
            notes.append(("warn", f"replaced: the make command sets {var}=… itself"))
          else:
            notes.append(("info", f"make takes it for $({var}), unless the Makefile sets {var} itself"))
        if runs["configure"]:
          notes.append(("info", "configure takes it when it runs"))
        if runs["meson"]:
          notes.append(("info", "meson takes it at the first setup of a build directory only"))
      elif var in READ_ALWAYS:
        notes.append(("info", READ_ALWAYS[var]))
      if notes:
        seen.add(var)
        out.append({"line": i, "var": var, "level": "warn" if any(l == "warn" for l, _ in notes) else "info",
                    "note": "; ".join(n for _, n in notes)})
  return out
