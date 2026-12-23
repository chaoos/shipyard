"""make, autotools, meson: the same idea as cmake, one table per layer; their commands; scanning a project."""

from __future__ import annotations
import re

from .cmake import NAME_TMPL, SCAN_AGE, SCANNED, dq, expand_name, scan_cmake, visible_presets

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


def scan_project(system: str, path, given: dict, max_age=SCAN_AGE) -> dict:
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


DETECT = [("cmake", ["CMakeLists.txt"]), ("meson", ["meson.build"]), ("autotools", ["configure.ac", "configure"]),
          ("make", ["GNUmakefile", "makefile", "Makefile"])]  # (the first whose file is there)


def path_check(path) -> dict:
  """What a code's path is on this computer: {path (expanded), shown (as given: ~ kept), exists, dir, git (a .git
  there), system (the build system its files say: cmake, meson, autotools, make; None), why (the file, and a CMake
  project's presets: 'CMakeLists.txt, 2 presets')}. Reads only."""
  import os
  from pathlib import Path
  shown = str(path or "").strip()
  root = Path(os.path.expanduser(shown)) if shown else None  # (~nosuchuser stays as typed: not there)
  out = {"path": str(root) if root else "", "shown": shown, "exists": bool(root and root.exists()), "dir": bool(root and root.is_dir()),
         "git": False, "system": None, "why": None}
  if not out["dir"]:
    return out
  out["git"] = (root / ".git").exists()
  for system, files in DETECT:
    f = next((n for n in files if (root / n).is_file()), None)
    if f:
      n = len(visible_presets(scan_cmake(root)["presets"])) if system == "cmake" else 0
      out["system"], out["why"] = system, f + (f", {n} preset{'s' if n != 1 else ''}" if n else "")
      break
  return out


def path_problem(path) -> str | None:
  """What is wrong with a code's path here, as a warning (None: a git clone, or no path)."""
  c = path_check(path)
  if not c["shown"]:
    return None
  return (f"path: {c['shown']} is not a directory here" if not c["dir"]
          else None if c["git"] else f"path: {c['shown']} is not a git clone (no .git)")
