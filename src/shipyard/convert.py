"""Converting a code whose commands are written by hand (cmake …) to build_system = "cmake" with [cmake] tables on its
layers, verified: the new configuration must give every build of the code the same commands as before (the configure
command the same options, compilers, flags, generator and arguments; the others the same text). What cannot be
expressed stays written by hand.

How: each build's configure command (the most specific layer's), with the vars of the code's own layers that are
whole words in it expanded (e.g. {backend}: a list of -D…), is read into options, compilers, flags, generator and
arguments. Then, layer by layer from the least specific (code, by, on M, on M%E, variant), each layer gets what all the
builds it applies to still need, in common: options (set or unset), compilers, flags appended (or reset), generator.
Every build is checked to come out as it was, first as written (placeholders kept), then rendered."""

from __future__ import annotations
import copy
import re
import shlex
import tomllib

from .buildsys import COMPILERS, FLAGS, LISTS, NAME_TMPL, RESERVED, scan_cmake

GENERATED = {"build": "cmake --build {build} -j {jobs}",
             "build_target": "cmake --build {build} -j {jobs} --target {build_target}",
             "install": "cmake --install {build}",
             "test": "ctest --test-dir {build} -j {jobs} --output-on-failure",
             "test_target": "ctest --test-dir {build} -j {jobs} --output-on-failure -R {test_target}",
             "list_targets": "cmake --build {build} --target help",
             "list_tests": "ctest --test-dir {build} -N"}
OTHER = tuple(GENERATED)
FLAG_OF = {v: k for k, v in FLAGS.items()}
WORD_VAR = re.compile(r"^\{([A-Za-z_]\w*)\}$")
PATTERN = re.compile(r"^\{([A-Za-z_]\w*)\|-D([^*=]*)\*([^=]*)=(.*)\}$")


def empty_state() -> dict:
  return {"options": {"CMAKE_INSTALL_PREFIX": "{prefix}"}, "compilers": {}, "lists": {k: [] for k in LISTS}, "generator": None}


def words_of(template: str) -> list[str] | None:
  """The words of a one-command template (None: several commands, or not shell words)."""
  text = template.replace("\\\n", " ").strip()
  if not text or "\n" in text or re.search(r"(&&|\|\||;|\|)", text):
    return None
  try:
    return shlex.split(text)
  except ValueError:
    return None


def parse_configure(words: list[str], tags: list | None = None) -> tuple[dict | None, str | None, list[str]]:
  """(state, build type: None | "{build_type}" | a literal, notes) of the words of a cmake call; state None: not one.
  tags: where each word comes from (a layer): state["prov"] {("opt", name) | ("comp", LANG) | ("gen",): tag,
  ("list", k): [tag of each element]}."""
  if not words or words[0] != "cmake":
    return None, None, ["not a cmake call"]
  st, bt, notes, i = empty_state(), None, [], 1
  st["options"] = {}  # (CMAKE_INSTALL_PREFIX only if the command has it)
  tags = tags or [None] * len(words)
  prov = {("list", k): [] for k in LISTS}

  def arg(w, flag):  # (-S X or -SX)
    nonlocal i
    if w == flag:
      i += 1
      return words[i] if i < len(words) else ""
    return w[len(flag):]
  while i < len(words):
    w = words[i]
    if w.startswith("-S"):
      if arg(w, "-S") != "{src}":
        return None, None, [f"-S {w}: not {{src}}"]
    elif w.startswith("-B"):
      if arg(w, "-B") != "{build}":
        return None, None, [f"-B {w}: not {{build}}"]
    elif w.startswith("-G"):
      st["generator"], prov[("gen",)] = arg(w, "-G"), tags[i]
    elif w == "{cmake_build_type}":
      bt = "{build_type}"
    elif w.startswith("-D"):
      tag = tags[i]
      d = arg(w, "-D")
      m = re.match(r"^([^:=]+)(?::(\w+))?=(.*)$", d, re.S)
      if not m:
        st["lists"]["args"].append("-D" + d)
        prov[("list", "args")].append(tag)
      else:
        name, typ, val = m[1], m[2], m[3]
        if typ:
          notes.append(f"-D{name}:{typ}: the type is dropped (-D{name}=…)")
        if name == "CMAKE_BUILD_TYPE":
          bt = "{build_type}" if val == "{build_type}" else val
        elif name in FLAG_OF:
          st["lists"][FLAG_OF[name]] += val.split()
          prov[("list", FLAG_OF[name])] += [tag] * len(val.split())
        elif re.fullmatch(r"CMAKE_(\w+)_COMPILER", name) and name[6:-9] in COMPILERS:
          st["compilers"][name[6:-9]], prov[("comp", name[6:-9])] = val, tag
        elif NAME_TMPL.fullmatch(name) and (name not in RESERVED):
          st["options"][name], prov[("opt", name)] = (True if val == "ON" else False if val == "OFF" else val), tag
        else:
          st["lists"]["args"].append(w if w != "-D" else "-D" + d)
          prov[("list", "args")].append(tag)
    elif PATTERN.match(w):
      m = PATTERN.match(w)
      val = m[4]
      st["options"][f"{m[2]}{{{m[1]}}}{m[3]}"] = True if val == "ON" else False if val == "OFF" else val
      prov[("opt", f"{m[2]}{{{m[1]}}}{m[3]}")] = tags[i]
    else:
      st["lists"]["args"].append(w)
      prov[("list", "args")].append(tags[i])
    i += 1
  st["prov"] = prov
  return st, bt, notes


def diff(prev: dict, want: dict) -> dict | None:
  """What a layer must add to prev to give want ({options, unset, compilers, lists {k: (reset, [..])}, generator}); None:
  it cannot (a compiler or the generator would have to be removed)."""
  if any(k not in want["compilers"] for k in prev["compilers"]) or (prev["generator"] and not want["generator"]):
    return None
  d = {"options": {k: v for k, v in want["options"].items() if prev["options"].get(k, object()) != v},
       "unset": [k for k in prev["options"] if k not in want["options"]],
       "compilers": {k: v for k, v in want["compilers"].items() if prev["compilers"].get(k) != v}, "lists": {},
       "generator": want["generator"] if want["generator"] != prev["generator"] else None}
  for k in LISTS:
    p, w = prev["lists"][k], want["lists"][k]
    if w[:len(p)] == p:
      if w[len(p):]:
        d["lists"][k] = (False, w[len(p):])
    else:
      d["lists"][k] = (True, w)
  return d


def common(ds: list[dict], ok: list) -> dict:
  """What the deltas of several builds have in common (the part one layer can say for all of them): ok[i](key, n of
  elements): whether that part of build i's delta may be said in this layer (it does not come from a later one)."""
  first = ds[0]
  every = lambda f: all(f(d, o) for d, o in zip(ds, ok))  # noqa: E731
  return {"options": {k: v for k, v in first["options"].items() if every(lambda d, o: d["options"].get(k, object()) == v and o(("opt", k)))},
          "unset": [k for k in first["unset"] if every(lambda d, o: k in d["unset"])],
          "compilers": {k: v for k, v in first["compilers"].items() if every(lambda d, o: d["compilers"].get(k) == v and o(("comp", k)))},
          "lists": {k: v for k, v in first["lists"].items() if every(lambda d, o: d["lists"].get(k) == v and o(("list", k), len(v[1])))},
          "generator": first["generator"] if first["generator"] and every(lambda d, o: d["generator"] == first["generator"] and o(("gen",))) else None}


def apply(st: dict, t: dict) -> dict:
  """A state with a layer's [cmake] table merged in (as merge_cmake does, names not expanded)."""
  st = copy.deepcopy(st)
  for k in t.get("reset", []):
    st["lists"][k] = []
  for k in t.get("unset", []):
    st["options"].pop(k, None)
  for k, v in t.get("options", {}).items():
    st["options"][k] = v
  st["compilers"].update(t.get("compilers", {}))
  for k in LISTS:
    st["lists"][k] = st["lists"][k] + list(t.get(k, []))
  if t.get("generator"):
    st["generator"] = t["generator"]
  return st


def as_table(d: dict) -> dict:
  t = {}
  if d["unset"]:
    t["unset"] = d["unset"]
  if d["options"]:
    t["options"] = d["options"]
  if d["compilers"]:
    t["compilers"] = d["compilers"]
  resets = [k for k, (r, _) in d["lists"].items() if r]
  if resets:
    t["reset"] = resets
  for k, (_, v) in d["lists"].items():
    if v:
      t[k] = v
  if d["generator"]:
    t["generator"] = d["generator"]
  return t


def layer_at(data: dict, ref) -> dict | None:
  """The table of a layer (ref of layer_info) in a code's data."""
  if ref is None:
    return None
  if ref[0] == "code":
    return data
  if ref[0] == "by":
    return ((data.get("by") or {}).get(ref[1]) or {}).get(ref[2])
  return (data.get(ref[0]) or {}).get(ref[1])


def layer_name(ref) -> str:
  return {"code": "the code", "by": "by {1}={2}", "on": "on {1}", "variants": "variant {1}"}[ref[0]].format(*ref)


def plan(cfg, code: str) -> dict:
  """The new data of a code (build_system = "cmake", [cmake] tables, the commands it no longer needs removed) and what
  was decided: {data, notes, kept, removed_vars, added, error}."""
  data = copy.deepcopy(tomllib.loads(cfg.read(cfg.origin[("codes", code)]))["codes"][code])
  out = {"data": None, "notes": [], "kept": [], "removed_vars": [], "added": [], "error": None}
  if data.get("build_system", "custom") != "custom":
    out["error"] = f"{code} has build_system = {data['build_system']!r} already"
    return out
  targets = [(m, v) for v in cfg.variants(code) for m in cfg.machines_of(code, v)]
  if not targets:
    out["error"] = f"{code} is built nowhere"
    return out
  # every build's chain of layers (refs of layer_info, least specific first) and the layers' tables
  chains, layer_of, want, bts, expanded = {}, {}, {}, {}, set()
  for t in targets:
    info, _ = cfg.layer_info(code, *t)
    layers = cfg.layers(code, *t)
    chain = [(tuple(info[i + 1]["ref"]), l) for i, l in enumerate(layers) if info[i + 1].get("ref")]
    chains[t] = [r for r, _ in chain]
    layer_of.update(chain)
  order = [("code",)]
  for var, vals in (data.get("by") or {}).items():
    order += [("by", var, k) for k in vals]
  ons = list(data.get("on") or {})
  order += [("on", k) for k in ons if "%" not in k] + [("on", k) for k in ons if "%" in k]
  order += [("variants", k) for k in (data.get("variants") or {})]
  raw = cfg.codes[code]
  # a layer no build has (e.g. by gpu=default when every machine has a gpu): as if a build had the code and it only
  for ref in order[1:]:
    if not any(ref in c for c in chains.values()):
      layer = layer_at(raw, ref)
      if layer is not None and (layer.get("configure") or layer.get("vars")):
        chains[("(none)", ref)] = [("code",), ref]
        layer_of.setdefault(("code",), raw)
        layer_of[ref] = layer
        out["notes"].append(f"{layer_name(ref)} applies to no build now: converted as if it came right after the code")
  for t, chain in chains.items():
    where = f"{code}@{t[0]}:{t[1]}" if t[0] != "(none)" else layer_name(t[1])
    tmpl_ref = next((r for r in reversed(chain) if str(layer_of[r].get("configure") or "").strip()), None)
    if tmpl_ref is None:
      out["error"] = f"{where} has no configure command: not a CMake code (nothing to convert)"
      return out
    words = words_of(str(layer_of[tmpl_ref]["configure"]))
    if words is None:
      out["error"] = f"the configure command of {where} is not one cmake call (several lines or commands): it stays as it is"
      return out
    flat, tags = [], []
    for w in words:  # (the code's own vars, whole words: expanded; each word: the layer it comes from)
      m = WORD_VAR.match(w)
      src = next((r for r in reversed(chain) if m and m[1] in (layer_of[r].get("vars") or {})), None)
      v = layer_of[src]["vars"][m[1]] if src else None
      if src and isinstance(v, (list, str)):
        items = [str(x) for x in v] if isinstance(v, list) else shlex.split(v)
        flat += items
        tags += [src] * len(items)
        expanded.add(m[1])
      else:
        flat.append(w)
        tags.append(tmpl_ref)
    st, bt, notes = parse_configure(flat, tags)
    if st is None:
      out["error"] = f"{where}: {notes[0]}: it stays as it is"
      return out
    out["notes"] += [n for n in notes if n not in out["notes"]]
    want[t], bts[t] = st, bt
  # the build type: {cmake_build_type} comes with build_type; a literal -DCMAKE_BUILD_TYPE=X needs build_type = X
  for t in targets:
    if bts[t] not in (None, "{build_type}") and not any(l.get("build_type") for l in cfg.layers(code, *t)):
      if len({bts[x] for x in targets}) == 1:
        data["build_type"] = bts[t]
        out["notes"].append(f"build_type = {bts[t]!r} (the command had -DCMAKE_BUILD_TYPE={bts[t]})")
        break
  # the tables, least specific layer first: what all the builds of a layer need still, in common, as long as it does
  # not come from a later layer of theirs
  tables = {}

  def state_before(t, ref):
    st = empty_state()
    for r in chains[t]:
      if r == ref:
        break
      if r in tables:
        st = apply(st, tables[r])
    return st

  def allowed(t, ref):
    rank = chains[t].index(ref)
    prov = want[t]["prov"]

    def ok(key, n=None):
      tags = prov.get(key) if key[0] != "list" else (prov.get(key) or [])[-n:] if n else []
      tags = tags if isinstance(tags, list) else [tags]
      return all(x is None or chains[t].index(x) <= rank for x in tags)
    return ok
  for ref in order:
    group = [t for t in chains if ref in chains[t]]
    if not group:
      continue
    ds = [diff(state_before(t, ref), want[t]) for t in group]
    if any(d is None for d in ds):
      out["error"] = "a compiler or the generator would have to be removed in a more specific layer: it stays as it is"
      return out
    tb = as_table(common(ds, [allowed(t, ref) for t in group]))
    if tb:
      tables[ref] = tb
  for t in chains:
    got = empty_state()
    for r in chains[t]:
      if r in tables:
        got = apply(got, tables[r])
    if got != {k: v for k, v in want[t].items() if k != "prov"}:
      out["error"] = (f"{code}@{t[0]}:{t[1]}" if t[0] != "(none)" else layer_name(t[1])) + ": its configure command cannot be said with tables per layer (the layers it shares with other builds differ): it stays as it is"
      return out
  # the new data: [cmake] tables, no configure; the vars only the configure command used, removed
  data["build_system"] = "cmake"
  for ref in order:
    l = layer_at(data, ref)
    if l is None:
      continue
    l.pop("configure", None)
    if ref in tables:
      l["cmake"] = tables[ref]
  every = [layer_at(data, r) for r in order if layer_at(data, r) is not None]
  for v in sorted(expanded):
    used = any(re.search(r"\{" + re.escape(v) + r"(\||\})", str(x)) for l in every for k, x in l.items() if k not in ("vars", "cmake"))
    used = used or any(re.search(r"\{" + re.escape(v) + r"(\||\})", str(x)) for l in every for x in (l.get("vars") or {}).values())
    if not used:
      for l in every:
        if v in (l.get("vars") or {}):
          del l["vars"][v]
          if not l["vars"]:
            del l["vars"]
      out["removed_vars"].append(v)
  # the other commands: dropped where the generated ones are the same; install and tests as before
  scan = scan_cmake(cfg.codes[code]["path"])
  norm = lambda s: " ".join(str(s).split()) if s is not None and str(s).strip() else None  # noqa: E731
  old = {k: {t: norm(next((l[k] for l in reversed(cfg.layers(code, *t)) if str(l.get(k) or "").strip()), None))
             for t in targets} for k in OTHER}
  cm = data.setdefault("cmake", {})
  for k, flag in (("install", "install"), ("test", "tests")):
    same = all(old[k][t] == GENERATED[k] for t in targets)
    none = all(old[k][t] is None for t in targets)
    cm[flag] = bool(same)
    if not same and not none:
      out["kept"].append(f"{k} (not the generated one everywhere: written by hand where it was)")
    if same and bool(scan.get(flag if flag == "install" else "tests")) is False and scan.get("found"):
      out["notes"].append(f"{flag} = true: the project's clone has no {'install() rules' if flag == 'install' else 'tests'} we found, but the builds had a {k} step")
  for k in OTHER:
    gen_on = cm["tests"] if k in ("test", "test_target", "list_tests") else cm["install"] if k == "install" else True
    same = all(old[k][t] == (GENERATED[k] if gen_on else None) for t in targets)
    if same:
      for l in every:
        l.pop(k, None)
    elif k not in ("install", "test"):
      if gen_on and any(old[k][t] is None for t in targets):
        out["added"].append(f"{k} (generated; it had none{' on some builds' if any(old[k][t] for t in targets) else ''})")
      if any(old[k][t] is not None for t in targets) and not all(old[k][t] in (None, GENERATED[k]) for t in targets):
        out["kept"].append(f"{k} (written by hand, not the generated one)")
      elif any(old[k][t] is not None for t in targets):
        for l in every:
          l.pop(k, None)
  if not cm:
    del data["cmake"]
  first = [k for k in data if not isinstance(data[k], dict)] + (["cmake"] if "cmake" in data else [])
  out["data"] = {**{k: data[k] for k in first}, **{k: v for k, v in data.items() if k not in first}}
  return out


def compare_configure(a: str | None, b: str | None) -> str:
  """same (word for word), order (the same options, compilers, flags and arguments in another order or form) or
  differs."""
  if (a or "").strip() == (b or "").strip():
    return "same"
  if not a or not b:
    return "differs"

  def norm(text):
    try:
      w = shlex.split(text.replace("\\\n", " "))
    except ValueError:
      return None
    d, rest, i = {}, [], 0
    while i < len(w):
      x = w[i]
      if x in ("-S", "-B", "-G", "-D") and i + 1 < len(w):
        x, i = x + w[i + 1], i + 1
      m = re.match(r"^-D([^:=]+)(?::\w+)?=(.*)$", x, re.S)
      if m:
        v = m[2]
        d[m[1]] = " ".join(v.split()) if m[1] in FLAG_OF else v
      else:
        rest.append(x)
      i += 1
    return d, sorted(rest)
  return "order" if norm(a) is not None and norm(a) == norm(b) else "differs"


def verify(hub, code: str, cfg_old, cfg_new) -> list[dict]:
  """[{machine, variant, commands {k: same | order | differs | added | removed}, reconfigure}] of every build of the
  code, rendered with the configuration as it is and as it would be."""
  from .render import EXPLAINED
  keep = hub._config
  out = []
  try:
    res = {}
    for name, c in (("old", cfg_old), ("new", cfg_new)):
      hub._config = c
      for v in c.variants(code):
        for m in c.machines_of(code, v):
          try:
            r = hub.render(code, m, v, explain=True)
            res.setdefault((m, v), {})[name] = r
          except ValueError as e:
            res.setdefault((m, v), {})[name] = {"error": str(e)}
  finally:
    hub._config = keep
  for (m, v), r in res.items():
    o, n = r.get("old"), r.get("new")
    row = {"machine": m, "variant": v, "commands": {}, "reconfigure": False, "error": None}
    if not o or not n or "error" in o or "error" in n:
      row["error"] = (n or {}).get("error") or (o or {}).get("error") or "not built in both"
      out.append(row)
      continue
    for k in EXPLAINED:
      a, b = o["explain"]["commands"][k]["text"], n["explain"]["commands"][k]["text"]
      if k == "configure":
        row["commands"][k] = compare_configure(a, b)
      elif (a or None) == (b or None) or " ".join(str(a).split()) == " ".join(str(b).split()):
        row["commands"][k] = "same"
      else:
        row["commands"][k] = "added" if not a else "removed" if not b else "differs"
    for k in ("env_sh", "wrapper"):
      if o[k] != n[k]:
        row["commands"][k] = "differs"
    row["reconfigure"] = o["configure_sh"] != n["configure_sh"]
    out.append(row)
  return out


def convert(hub, code: str, write=False) -> dict:
  """{toml, notes, kept, removed_vars, added, builds (verify), ok, written, backup, error} of converting a code; with
  write (and ok): written (the code in its own file, its old file kept as .bak)."""
  from .config import Config
  from .forms import entity_toml
  cfg = hub.config()
  if code not in cfg.codes:
    raise ValueError(f"no code {code}")
  p = plan(cfg, code)
  res = {k: p[k] for k in ("notes", "kept", "removed_vars", "added", "error")}
  res.update(toml=None, builds=[], ok=False, written=None, backup=None)
  if p["error"]:
    return res
  res["toml"] = entity_toml("codes", code, p["data"])

  def check(cfg0, overrides):
    try:
      new = Config(cfg0.path, overrides)
    except ValueError as e:
      return {"error": str(e)}
    return {"builds": verify(hub, code, cfg0, new)}
  r = hub.save_entity("codes", code, data=p["data"], dry=check)
  if "error" in r:
    res["error"] = r["error"]
    return res
  res["builds"] = r["builds"]
  res["ok"] = all(not b["error"] and all(s in ("same", "order", "added") for s in b["commands"].values()) for b in res["builds"])
  if write and res["ok"]:
    from pathlib import Path
    import shutil
    src = Path(cfg.origin[("codes", code)])
    bak = src.with_name(src.name + ".bak")
    n = 1
    while bak.exists():
      bak, n = src.with_name(f"{src.name}.bak{n}"), n + 1
    shutil.copy2(src, bak)
    w = hub.save_entity("codes", code, data=p["data"])
    res["written"], res["backup"] = str(w.get("file") or ""), str(bak)
  return res
