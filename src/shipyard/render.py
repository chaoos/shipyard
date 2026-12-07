"""Rendering a build: the env.sh and build.sh it runs."""

from __future__ import annotations
import hashlib
import json
import re
import shlex
from pathlib import Path

from .buildsys import (SPEC, scan_cmake, scan_project, visible_presets, PH, cmake_commands, decided_by, merge_cmake, merge_system,
                       system_commands)
from .config import PLACEHOLDER, toml_name, as_lines, elements_of, expand_patterns, recipe_hash, substitute, text_of
from .logs import detect_build_type
from .names import base_of, env_of, variant_dir
from .params import instance_dir, param_values, recipe_id, resolve_params, split_instance

# fills a file of the code (a study's value used as a template): python3 - SRC DEST MARKER VALUE
FILL_PY = """import sys
src, dest, marker, value = sys.argv[1:5]
text = open(src).read()
if marker not in text:
    sys.exit(f"[shipyard] {src}: {marker} is not in it (the marker the study replaces by the value)")
open(dest, "w").write(text.replace(marker, value))
print(f"[shipyard] {dest}: {marker} -> {value}" + (f" (from {src})" if src != dest else ""))
"""
CMAKE_CALL = re.compile(r"^\s*(?:[A-Za-z_]\w*=\S*\s+)*(?:\S*/)?cmake(?=\s|$)")
CMAKE_NOT_CONFIGURE = re.compile(r"\s(--build|--install|-E|-P|--version|--help|--find-package)(\s|$)")


def template_dest(path: str) -> str:
  """Where a template of the code is written: next to it without .in (.tmpl, .template), else over it."""
  return re.sub(r"\.(in|tmpl|template)$", "", path) or path


def shell_commands(body: str) -> list[tuple[int, int]]:
  """[(start, end)] of the simple commands of shell text: split at new lines (not continued with a backslash), ;, &,
  &&, ||, | and comments, outside quotes."""
  out, start, i, quote, n = [], 0, 0, None, len(body)
  while i < n:
    c = body[i]
    if quote:
      if c == "\\" and quote == '"':
        i += 2
        continue
      quote = None if c == quote else quote
    elif c == "\\":
      i += 2
      continue
    elif c in "'\"":
      quote = c
    elif c == "#" and (i == 0 or body[i - 1].isspace()):
      out.append((start, i))
      while i < n and body[i] != "\n":
        i += 1
      start = i + 1
    elif c in ";&|\n":
      out.append((start, i))
      while i + 1 < n and body[i + 1] in "&|" and c in "&|":
        i += 1
      start = i + 1
    i += 1
  out.append((start, n))
  return [(a, b) for a, b in out if body[a:b].strip()]


def add_cmake_args(body: str, args: str) -> tuple[str, int]:
  """(body, how many cmake calls got them): the arguments at the end of each cmake call that configures (not
  cmake --build, --install, -E, -P)."""
  hits = []
  for a, b in shell_commands(body):
    cmd = body[a:b].replace("\\\n", " ").strip().lstrip("({ ")
    if CMAKE_CALL.match(cmd) and not CMAKE_NOT_CONFIGURE.search(" " + cmd):
      t = body[a:b].rstrip()
      while t.endswith((")", "}")):  # (a subshell or group that ends with it)
        t = t[:-1].rstrip()
      hits.append(a + len(t))
  for end in reversed(hits):
    body = body[:end] + f" {args}" + body[end:]
  return body, len(hits)


def recipe_text(rec: list) -> str:
  """A study's changes to a build, in a line."""
  out = []
  for x in rec:
    if x["as"] == "build_target":
      out.append(f"only {' '.join(x['targets'])}")
    elif x["as"] == "cmake":
      out.append(f"cmake {x['arg']}")
    elif x["as"] == "make":
      out.append(f"make {x['arg']}")
    elif x["as"] == "template":
      out.append(f"{x['file']}: {x['marker']}={x['value']}")
    elif x["as"] == "patch":
      out.append(f"patch of {x['file']}" + (f" ({', '.join(f'{k}={v}' for k, v in x['values'].items())})" if x.get("values") else ""))
    elif x.get("file"):
      out.append(f"{x['file']} {x['args']}".strip())
    else:
      out.append(f"{x['lang']} script ({script_label(x)})")
  return "; ".join(out)


def script_values(x: dict) -> dict:
  """{name: value} a script of a recipe sets: its value, and the others it sets in one go (more)."""
  return {x["name"]: x["value"], **x.get("more", {})}


def script_label(x: dict) -> str:
  return ", ".join(f"{k}={v}" for k, v in script_values(x).items())


def prepare_body(rec: list) -> str:
  """The shell of a recipe's changes to the source (in the checkout, after it is checked out). A script gets its
  values as VALUE (the first) and by their names."""
  q, out, written = shlex.quote, [], set()
  for x in rec:
    if x["as"] == "patch":  # (the study's edit of a file: its git diff, on the checkout as it is)
      out.append(f'echo "[shipyard] patch of {x["file"]}"\n'
                 f"git apply --whitespace=nowarn - <<'SHIPYARD_EOF' || {{ echo \"[shipyard] the study's patch of {x['file']} "
                 f"does not apply to this commit: edit the file again (study: Patch)\"; exit 1; }}\n{x['diff']}SHIPYARD_EOF")
      continue
    if x["as"] == "template":
      dest = template_dest(x["file"])
      src = dest if dest in written else x["file"]  # (more markers in a file already written: in what it has)
      written.add(dest)
      out.append(f"python3 - {q(src)} {q(dest)} {q(x['marker'])} {q(x['value'])} <<'SHIPYARD_EOF'\n"
                 f"{FILL_PY}SHIPYARD_EOF")
      continue
    if x["as"] != "script":
      continue
    env = " ".join([f"VALUE={q(x['value'])}"] + [f"{k}={q(v)}" for k, v in script_values(x).items()])
    if x.get("file"):  # (a script of the code: in the checkout)
      f = q(x["file"])
      out.append(f'[ -f {f} ] || {{ echo "[shipyard] {x["file"]}: not in the source (the study runs it)"; exit 1; }}\n'
                 f'echo "[shipyard] {x["file"]} {x["args"]} ({script_label(x)})"\n'
                 f"{env} {'python3' if x['lang'] == 'python' else 'bash'} {f} {x['args']}")
    else:
      out.append(f'echo "[shipyard] {x["lang"]} script of the study ({script_label(x)})"')
      if x["lang"] == "python":
        out.append(f"{env} python3 - <<'SHIPYARD_EOF'\n{x['text'].rstrip()}\nSHIPYARD_EOF")
      else:
        out.append(f"(\nexport {env}\n{x['text'].rstrip()}\n)")
  return "\n".join(out)


CMD_KEYS = ("configure", "build", "install", "test", "test_wrapper", "build_target", "install_target", "test_target",
            "list_targets", "list_tests", "test_on_build")
EXPLAINED = ("configure", "build", "install", "test", "build_target", "test_target", "list_targets", "list_tests")
BUILTIN = {"src": "shipyard's checkout of the code for this build", "build": "the build directory of this build",
           "prefix": "the install directory of this build", "root": "the machine's root directory (root)",
           "jobs": "jobs of the machine or environment (default: $(nproc))", "machine": "the machine", "env": "the environment",
           "code": "the code", "variant": "the variant", "build_type": "build_type (below)",
           "cmake_build_type": "-DCMAKE_BUILD_TYPE= of build_type", "study_cmake_args": "a study's CMake flags (its parameter build)",
           "study_make_args": "a study's make variables (its parameter build)", "build_target": "the targets of a Build of some targets",
           "test_target": "the test (name or regex) of a test run of some tests"}


def explain_build(cfg, code, machine, build_system, info, inactive, cm_events, bt_events, gen, cmd, cmd_src, bodies,
                  values, lists, raw_src, where, study_cmake, study_make) -> dict:
  """How a build's commands came about (render(explain=True)): {build_system, layers [{n, name, table, file, why,
  empty, decides}], inactive, values [{key, final, layer, events}], commands {name: {source, layer, template, text,
  generated, tokens, why}}, placeholders {name: {value, source}}}."""
  m, e = cfg.targets[machine]["_machine"], cfg.targets[machine]["_env"]
  evars = (cfg.machines[m].get("envs") or {}).get(e, {}).get("vars", {}) if e else {}
  vals = []
  for key, evs in cm_events.items():
    real = [x for x in evs if x["action"] not in ("expand", "note")]
    final = real[-1]["value"] if real else None
    if real and real[-1]["action"] == "unset":
      final = None
    elif any(x["action"] in ("append", "reset") for x in evs):  # (a list: what is in it now)
      acc = []
      for x in evs:
        acc = [] if x["action"] == "reset" else acc + list(x["value"] or [])
      final = acc
    vals.append({"key": key, "final": final, "layer": decided_by(evs), "events": evs,
                 "changed": sum(1 for x in evs if x["action"] in ("change", "unset", "reset")) > 0})
  if bt_events:
    vals.append({"key": "build_type", "final": bt_events[-1]["value"], "layer": bt_events[-1]["layer"], "events": bt_events,
                 "changed": any(x["action"] == "change" for x in bt_events)})
  decides = {}
  for v in vals:
    for x in v["events"]:
      if x["layer"] is not None:
        decides.setdefault(x["layer"], []).append(v["key"])
  for k, src in cmd_src.items():
    if isinstance(src, int):
      decides.setdefault(src, []).append(f"{k} (written by hand)")
  layers = [dict(x, n=i, decides=list(dict.fromkeys(decides.get(i, [])))) for i, x in enumerate(info)]

  def fill(t):
    from .config import substitute
    return substitute(t, values, where, lists)
  commands, used = {}, set()
  for k in EXPLAINED:
    tpl, src = cmd.get(k), cmd_src.get(k)
    c = {"source": None, "layer": None, "template": tpl, "text": None, "generated": None, "tokens": None, "why": None}
    if tpl is not None and str(tpl).strip():
      used |= set(PH.findall(str(tpl)))
      c["text"] = bodies[k] if k in bodies else fill(str(tpl).strip("\n"))
      if src == "generated":
        c["source"] = "generated"
        c["tokens"] = [{"template": t, "text": fill(t), "key": key,
                        "layer": next((v["layer"] for v in vals if v["key"] == key), None) if key else None} for t, key in gen[k]["tokens"]]
      else:
        c["source"], c["layer"] = "layer", src
        c["why"] = f"written in {info[src]['table']}.{k}"
        if gen and gen.get(k):
          c["generated"] = gen[k]["text"]
      if k == "configure" and study_cmake and "{study_cmake_args}" not in str(tpl):
        c["why"] = (c["why"] + "; " if c["why"] else "") + "the study's CMake flags added at the end of its cmake call"
      if k in ("build", "install", "test") and study_make and "{study_make_args}" not in str(tpl):
        c["why"] = (c["why"] + "; " if c["why"] else "") + "the study's make variables in MAKEFLAGS"
    elif build_system != "custom" and k in ("install", "install_target", "test", "test_target", "list_tests") and gen is not None and gen.get(k) is None \
        and any(v["key"] == ("install" if k == "install" else "tests") and not v["final"] for v in vals):
      key = "install" if k == "install" else "tests"
      ev = next((v for v in vals if v["key"] == key), None)
      n = ev["layer"] if ev else None
      last = [x for x in ev["events"] if x["action"] != "note"][-1] if ev else None
      c["why"] = f"{key} = false in {info[n]['table']}.{build_system}" if n is not None else (last["why"] if last else f"no {k}")
    else:
      c["why"] = (f"no {k} command in any layer" + (" (codes." + code + "." + k + ")" if build_system == "custom" else "")
                  if build_system in ("custom", "cmake") else f"build system {build_system} has no {k} step (written in a layer: it runs)")
    commands[k] = c
  for t in (gen or {}).values():
    if t:
      used |= set(PH.findall(t["text"]))
  ph = {}
  for n in sorted(used):
    if n in raw_src:
      i = raw_src[n]
      table = (f"machines.{m}.envs.{toml_name(e)}.vars" if n in evars else f"machines.{m}.vars") if i == 0 else f"{info[i]['table']}.vars"
      ph[n] = {"value": values.get(n, ""), "source": f"var {n} of {info[i]['name']} ({table})", "layer": i}
    else:
      ph[n] = {"value": values.get(n, ""), "source": BUILTIN.get(n) or ("of a code it needs" if "." in n else "shipyard"), "layer": None}
  return {"build_system": build_system, "layers": layers, "inactive": inactive, "values": vals, "commands": commands,
          "placeholders": ph}


def build_paths(root: str, target: str, code: str, variant: str) -> dict:
  """{src, build, prefix} of a build on the machine: <root>[/envs/ENV]/{src,build,install}/CODE/VARIANT, a
  parameter build under params/ (CODE/VARIANT/p-HASH)."""
  top = f"{root}/envs/{variant_dir(env_of(target))}" if env_of(target) else root  # (each environment: directories of its own)
  b, ps, _ = split_instance(variant)
  if ps is not None:
    d = f"{variant_dir(b)}/{instance_dir(variant)}"
    return {"src": f"{top}/params/src/{code}/{d}", "build": f"{top}/params/build/{code}/{d}",
            "prefix": f"{top}/params/install/{code}/{d}"}
  d = variant_dir(variant)
  return {"src": f"{top}/src/{code}/{d}", "build": f"{top}/build/{code}/{d}", "prefix": f"{top}/install/{code}/{d}"}


class Render:
  """Yard: rendering a build."""

  # rendering a build
  def render(self, code, machine, variant, root=None, build_id=None, targets=None, test=None, explain=False) -> dict:
    """env.sh, build.sh, wrapper, paths and needs of a build, resolved (root: on the machine). targets: a Build of
    only these (the code's build_target command; a study's build_target in its recipe does the same). test: a
    test run of only this test, a name or regex (the code's test_target command, {test_target} it shell-quoted).
    explain: also how each command came about ("explain": the layers and why they apply, every value's history,
    each command's source and parts, the placeholders it uses)."""
    cfg = self.config()
    cfg.check_cell(code, machine, variant)
    mc = cfg.targets[machine]
    root = root or self.root(self.machine(machine), resolve=False) or self.machine(machine).root_expr

    base, given, _ = split_instance(variant)  # (a parameter build: an instance of its base variant)

    def paths(c, v):
      return build_paths(root, machine, c, v)
    values = {"machine": base_of(machine), "env": env_of(machine) or "", "code": code, "variant": base, "root": root,
              "jobs": text_of(mc.get("jobs", "$(nproc)")), **paths(code, variant)}
    params = resolve_params(cfg.codes[code].get("params", {}), given, f"{code}:{variant}") if given is not None else {}
    pvals = param_values(params)
    rid = recipe_id(variant)
    rec = self.recipe_data(rid) if rid else []  # (a study's changes to the build)
    cmake_args = " ".join(x["arg"] for x in rec if x["as"] == "cmake")
    make_args = " ".join(x["arg"] for x in rec if x["as"] == "make")
    values["study_cmake_args"], values["study_make_args"] = cmake_args, make_args
    for k in pvals:
      if k in values:
        raise ValueError(f"codes.{code}.params: {k} would hide the built-in {{{k}}}")
    needs = cfg.needs(code, machine, variant)
    order, seen = [], set()

    def walk(c, v, stack):  # the codes it needs, all levels, the ones needed first
      for d, dv in cfg.needs(c, machine, v).items():
        if (d, dv) in stack:
          raise ValueError(f"{code}: circular needs ({' -> '.join(x for x, _ in stack)} -> {d})")
        if (d, dv) not in seen:
          seen.add((d, dv))
          walk(d, dv, stack + [(d, dv)])
          order.append((d, dv))
    walk(code, variant, [(code, variant)])
    for d, dv in reversed(order):  # every code below it (their env lines may name the codes they need)
      for k, val in {**paths(d, dv), "variant": dv}.items():
        values[f"{d}.{k}"] = val
    layers = [mc] + cfg.layers(code, machine, variant)
    raw, raw_src = {}, {}  # (raw_src: the layer each var comes from)
    for i, layer in enumerate(layers):
      raw.update({k: text_of(v) for k, v in layer.get("vars", {}).items()})
      raw_src.update({k: i for k in layer.get("vars", {})})
    # build_type (the most specific layer that sets it; formerly a var of that name): {build_type},
    # and {cmake_build_type}, -DCMAKE_BUILD_TYPE=... or nothing
    build_type, bt_events = None, []
    for i, layer in enumerate(layers):  # (the most specific layer wins, whichever way it sets it)
      lv = layer.get("vars", {})
      if "build_type" in layer and "build_type" in lv:
        raise ValueError(f"{code}: build_type is set, and also as vars.build_type in the same table: keep build_type")
      for how, v in (("vars.build_type", lv.get("build_type")), ("build_type", layer.get("build_type") if layer is not mc else None)):
        if v is not None:
          bt_events.append({"layer": i, "action": "set" if build_type is None else "same" if build_type == text_of(v) else "change",
                            "value": text_of(v), "before": build_type, "why": how})
          build_type = text_of(v)
    raw.pop("build_type", None)
    lists = {}  # (for {name|pattern}: the elements of each var, the most specific layer's)
    for layer in layers:
      lists.update({k: elements_of(v) for k, v in layer.get("vars", {}).items()})
    values["build_type"] = build_type or ""
    values["cmake_build_type"] = f"-DCMAKE_BUILD_TYPE={shlex.quote(build_type)}" if build_type else ""
    targets = next((x["targets"] for x in rec if x["as"] == "build_target"), None) or targets  # (a study builds only these)
    values["build_target"] = " ".join(targets or [])
    test_only = test  # (test is the test command below)
    values["test_target"] = shlex.quote(test_only) if test_only else ""
    for k in raw:
      if k in values or k in pvals:
        raise ValueError(f"{code}: vars.{k} would hide the built-in {{{k}}}" if k in values
                         else f"{code}: vars.{k} has the name of a parameter (codes.{code}.params)")
    for _ in range(5):  # vars may use other placeholders (also other vars)
      raw = {k: PLACEHOLDER.sub(lambda m: {**values, **raw}.get(m[1], m[0]), expand_patterns(v, lists, f"{code} vars.{k}"))
             for k, v in raw.items()}
    values.update(raw)
    values.update(pvals)
    where = f"{code}@{machine}:{variant}"
    requires = list(dict.fromkeys(v for layer in layers[1:] for v in layer.get("requires_env", [])))  # (they add up)
    build_system = cfg.codes[code].get("build_system", "custom")
    info = inactive = None
    gen, cm_events, project = None, {}, None
    if build_system == "cmake":  # (the commands generated from the [cmake] tables of its layers: the defaults)
      info, inactive = cfg.layer_info(code, machine, variant)
      project = scan_cmake(cfg.codes[code]["path"])
      cm_state, cm_events = merge_cmake([(i, l["cmake"]) for i, l in enumerate(layers) if l is not mc and l.get("cmake")],
                                        values, lists, lambda n: info[n]["table"], project)
      gen = cmake_commands(cm_state, bool(build_type), bool(cmake_args))
    elif build_system in SPEC:  # (make, autotools, meson: likewise, from [make], [autotools], [meson])
      info, inactive = cfg.layer_info(code, machine, variant)
      path = cfg.codes[code]["path"]
      st, cm_events, project = merge_system(build_system, [(i, l[build_system]) for i, l in enumerate(layers) if l is not mc and l.get(build_system)],
                                            values, lists, lambda n: info[n]["table"], lambda given: scan_project(build_system, path, given))
      gen = system_commands(build_system, st, build_type or None)
    cmd = {k: None for k in CMD_KEYS}
    cmd["test_on_build"], cmd_src, wrapper = False, {}, ""
    for k, g in (gen or {}).items():
      cmd[k], cmd_src[k] = (g["text"] if g else None), "generated"
    for i, layer in enumerate(layers):  # (a command written in a layer: over the generated one, and the layers before)
      wrapper = text_of(layer.get("wrapper", wrapper))
      if layer is not mc:
        for k in CMD_KEYS:
          if k in layer:
            cmd[k], cmd_src[k] = layer[k], i
    configure, build, install, test, test_wrapper = (cmd[k] for k in ("configure", "build", "install", "test", "test_wrapper"))
    build_t, install_t, test_t = cmd["build_target"], cmd["install_target"], cmd["test_target"]
    list_t, list_ts, test_on_build = cmd["list_targets"], cmd["list_tests"], cmd["test_on_build"]
    if not build:
      raise ValueError(f"{where}: no build command (codes.{code}.build)")
    if test_only:  # (a test run of some tests)
      if not test_t:
        raise ValueError(f"{where}: to run only the test {test_only}, {code} needs a command for that "
                         f"(codes.{code}.test_target, with {{test_target}}: e.g. ctest --test-dir {{build}} -R {{test_target}})")
      test = test_t
    commands = [str(build_t or build)]  # (raw: where the targets are found, project_targets)
    if targets:  # (a study's build of some targets: build_target, and install_target if there is one)
      if not build_t:
        raise ValueError(f"{where}: {'the study builds' if rid else 'to build'} only {' '.join(targets)}, {code} needs a command for that "
                         f"(codes.{code}.build_target, with {{build_target}}: e.g. make -j {{jobs}} {{build_target}})")
      build = build_t
      if install_t is not None:
        install = install_t
    env_lines = as_lines(mc.get("env"))
    for d, dv in order:  # the environment of the codes it is built against, too
      for layer in cfg.layers(d, machine, dv):
        env_lines += as_lines(layer.get("env"))
    for layer in layers[1:]:
      env_lines += as_lines(layer.get("env"))
    env_lines = list(dict.fromkeys(env_lines))  # the same line once
    env_body = substitute("\n".join(env_lines), values, f"{where} env", lists)
    templates = str(build) + str(configure or "") + str(install or "") + str(test or "") + "".join(text_of(v) for layer in layers for v in layer.get("vars", {}).values())
    uses_build_type = ("{build_type}" in templates or "{cmake_build_type}" in templates
                       or any(cmd_src.get(k) == "generated" and any(key == "build_type" for _, key in g["tokens"]) for k, g in (gen or {}).items() if g))
    build_body = substitute(str(build).strip("\n"), values, f"{where} build", lists)
    configure_body = substitute(str(configure or "").strip("\n"), values, f"{where} configure", lists)
    install_body = substitute(str(install or "").strip("\n"), values, f"{where} install", lists)
    test_body = substitute(str(test or "").strip("\n"), values, f"{where} test", lists)
    test_wrapper = substitute(str(test_wrapper or ""), values, f"{where} test_wrapper", lists).strip()
    wrapper = substitute(wrapper, values, f"{where} wrapper", lists).strip()
    if cmake_args and "{study_cmake_args}" not in templates:
      configure_body, n = add_cmake_args(configure_body, cmake_args)
      if not n:
        build_body, n = add_cmake_args(build_body, cmake_args)
      if not n:
        raise ValueError(f"{where}: the study sets CMake flags ({cmake_args}), but no configure or build command runs cmake "
                         f"to configure: put {{study_cmake_args}} where they go (codes.{code}.configure)")
    if make_args and "{study_make_args}" not in templates:  # (GNU make takes NAME=VALUE of MAKEFLAGS as given to it)
      line = f'export MAKEFLAGS="${{MAKEFLAGS:+$MAKEFLAGS }}"{shlex.quote(make_args)}\n'
      build_body = line + build_body
      install_body = line + install_body if install_body.strip() else install_body
      test_body = line + test_body if test_body.strip() else test_body
    files = {}  # (a parameter build: files rendered into its checkout; placeholders it does not know stay as they are)
    if given is not None:
      here = cfg.dir  # (not the code's own file: the page moves codes into codes/)
      for dest, tmpl in cfg.codes[code].get("files", {}).items():
        f = (here / Path(tmpl).expanduser())
        if Path(dest).is_absolute() or ".." in Path(dest).parts:
          raise ValueError(f"codes.{code}.files: {dest!r}: a path inside the checkout")
        try:
          text = f.read_text()
        except OSError as e:
          raise ValueError(f"codes.{code}.files.{dest}: {e}") from None
        files[dest] = PLACEHOLDER.sub(lambda m: values.get(m[1], m[0]), text)
    label = f"{where}" + (f" (build {build_id})" if build_id else "")
    env_sh = (f"# shipyard: environment of {label}\n# source it to use or rebuild the build by hand"
              + (f"; run inside: {wrapper}" if wrapper else "") + f"\n{env_body}\n"
              f"export SHIPYARD_SRC={shlex.quote(values['src'])} SHIPYARD_BUILD={shlex.quote(values['build'])} "
              f"SHIPYARD_PREFIX={shlex.quote(values['prefix'])}\n")
    def script(what, body):
      return (f"#!/bin/bash\n# shipyard: {what} of {label}" + (f"; run inside: {wrapper}" if wrapper else "") +
              f"\nsource {shlex.quote(values['build'] + '/env.sh')}\nset -eo pipefail\n"
              f"cd {shlex.quote(values['src'])}\n{body}\n")
    build_sh = script("build", build_body)
    prep = prepare_body(rec)
    prepare_sh = (f"#!/bin/bash\n# shipyard: the study's changes to the source of {label}, in its environment (env.sh: $1)\n"
                  f'source "$1"\nset -eo pipefail\ncd {shlex.quote(values["src"])}\n{prep}\n') if prep else None
    configure_sh = script("configure step", configure_body) if configure_body.strip() else None
    install_sh = script("install step", install_body) if install_body.strip() else None
    test_sh = script("tests", test_body) if test_body.strip() else None
    lists_sh = {k: script(f"list of the {k}", substitute(str(t).strip("\n"), values, f"{where} list_{k}", lists))
                for k, t in (("targets", list_t), ("tests", list_ts)) if t and str(t).strip()}
    out_explain = None
    if explain:
      if info is None:
        info, inactive = cfg.layer_info(code, machine, variant)
      bodies = {"configure": configure_body, "build": build_body, "install": install_body, "test": test_body}
      out_explain = explain_build(cfg, code, machine, build_system, info, inactive, cm_events, bt_events, gen, cmd, cmd_src,
                                  bodies, values, lists, raw_src, where, bool(cmake_args), bool(make_args))
      if project and build_system == "cmake":
        out_explain["project"] = {k: project[k] for k in ("found", "path", "files", "install", "tests", "error")} | {
          "options": len(project["options"]), "presets": visible_presets(project["presets"]), "user_presets": project["user_presets"]}
      elif project:
        out_explain["project"] = {"found": project["found"], "path": project["path"], "facts": project["facts"], "error": None}
    return {"explain": out_explain, "env_sh": env_sh, "build_sh": build_sh, "configure_sh": configure_sh, "wrapper": wrapper, "needs": needs,
            "values": values, "requires_env": requires, "build_type": build_type or None,
            "layers": cfg.layer_names(code, machine, variant),
            "build_target": bool(build_t), "targets": targets or None, "commands": commands, "test_target": bool(test_t),
            "lists_sh": lists_sh,
            "build_type_detected": detect_build_type(configure_body, build_body),
            # build_type is set but no command uses it ({build_type}, {cmake_build_type}, or the same value literally)
            "build_type_unused": bool(build_type) and not uses_build_type
                                 and detect_build_type(configure_body, build_body) != build_type,
            # (without a configure step as before, so that existing builds stay up to date)
            "install_sh": install_sh, "test_sh": test_sh, "test_wrapper": test_wrapper, "test_on_build": bool(test_on_build),
            # (without a configure or install step as before, so that existing builds stay up to date; tests change nothing)
            "files": files, "params": params, "order": order, "variant": variant,
            "prepare_sh": prepare_sh, "study_recipe": rec,
            "recipe": recipe_hash(env_body, (configure_body + "\0" if configure_sh else "") + build_body
                                  + ("\0install\0" + install_body if install_sh else "")
                                  + "".join(f"\0file\0{k}\0{hashlib.sha1(v.encode()).hexdigest()}" for k, v in sorted(files.items()))
                                  + (f"\0prepare\0{prep}" if prep else ""),  # (its body: the script's header names the build)
                                  wrapper),
            "configure_key": recipe_hash(env_body, configure_body + "".join(f"\0{k}\0{v}" for k, v in sorted(files.items()))
                                         + (f"\0prepare\0{prep}" if prep else ""),
                                         wrapper) if configure_sh else None}

  def recipe_data(self, rid: str) -> list:
    """A study's changes to a build (+HASH of an instance), as the study that asked for it kept them."""
    rows = self.q("SELECT data FROM recipes WHERE hash=?", (rid,))
    if not rows:
      raise ValueError(f"+{rid}: changes to the build of a study this shipyard does not know (open or plan the study)")
    return json.loads(rows[0]["data"])
