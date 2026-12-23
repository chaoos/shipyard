"""Rendering a build: the env.sh and build.sh it runs."""

from __future__ import annotations
import json
import re
import shlex

from .buildsys import (FLAGS as CMAKE_FLAGS, FLAG_PLACEHOLDERS, MACHINE_FLAGS, env_notes, machine_flags_table, SPEC, scan_cmake, scan_project, visible_presets, PH, cmake_commands, decided_by, merge_cmake, merge_system,
                       system_commands)
from .clones import clone_root
from .config import PATTERN, PLACEHOLDER, PRE_KEYS, toml_name, as_lines, elements_of, expand_patterns, not_a_code, recipe_hash, substitute, text_of
from .logs import detect_build_type
from .names import base_of, env_of, variant_dir
from .params import instance_dir, recipe_id, split_instance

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
                 f"does not apply to this commit: edit the file again (study: Build)\"; exit 1; }}\n{x['diff']}SHIPYARD_EOF")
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
            "list_targets", "list_tests", "test_on_build", "pre_configure", "pre_build", "pre_install", "pre_test")
EXPLAINED = ("pre_configure", "configure", "pre_build", "build", "pre_install", "install", "pre_test", "test", "build_target", "test_target",
             "list_targets", "list_tests")
BUILTIN = {"src": "shipyard's checkout of the code for this build", "build": "the build directory of this build",
           "prefix": "the install directory of this build", "root": "the machine's root directory (root)",
           "jobs": "jobs of the machine or environment (default: $(nproc))", "machine": "the machine", "env": "the environment",
           "code": "the code", "variant": "the variant", "build_type": "build_type (below)",
           "cmake_build_type": "-DCMAKE_BUILD_TYPE= of build_type", "study_cmake_args": "a study's CMake flags (its build)",
           "study_make_args": "a study's make variables (its build)", "build_target": "the targets of a Build of some targets",
           "test_target": "the test (name or regex) of a test run of some tests",
           **{p: f"the {MACHINE_FLAGS[k]} flags of the machine and environment (flags.{k})" for k, p in FLAG_PLACEHOLDERS.items()}}


def flag_events(ev: dict, kind_of: dict, mflags: dict, system: str, info: list):
  """The events of the machine's flags (layer 0 of a merge): why they are there; kinds the build system has no list for."""
  for key, evs in ev.items():
    k = key.rsplit(": ", 1)[-1]  # (make with directories: "DIR: cxxflags")
    for e in evs:
      if e["layer"] == 0 and e["action"] == "append" and k in kind_of:
        e["why"] = (f"flags.{kind_of[k]} of {info[0]['name']}: before the code's (a layer drops them with reset = [\"{k}\"])")
  for kind, xs in mflags.items():
    if xs and kind not in FLAGS_INTO_OF(system):
      ev[f"flags.{kind}"] = [{"layer": 0, "action": "note", "value": None, "before": None,
                              "why": f"not used: {system} has no setting for {MACHINE_FLAGS[kind]} flags (put them where the build takes them, e.g. "
                                     f"a variable of the code's [{system}])"}]


def FLAGS_INTO_OF(system):  # noqa: N802
  from .buildsys import FLAGS_INTO
  return FLAGS_INTO.get(system, {})


def explain_env(env_src, bodies, values, lists, where, build_system, cmd, cmd_src, mflags, info) -> dict:
  """The environment of a build (render(explain=True)): {lines [{text, template, layer, of}], notes [{line, var, level,
  note}]}: its env lines, each with its layer (of: a code it needs), and what the compilers and build tools read of them."""
  lines = [{"template": t, "text": txt, "layer": n, "of": of} for t, n, of, txt in env_src]  # (filled in: render())
  notes = env_notes([x["text"] for x in lines], bodies)
  carrier = "build" if build_system == "make" else "configure"  # (the command the flags go into)
  tpl = str(cmd.get(carrier) or "")
  all_tpl = "".join(str(cmd.get(k) or "") for k in ("configure", "build", "install", "test"))
  lost = [k for k, xs in mflags.items() if xs and f"{{{FLAG_PLACEHOLDERS[k]}}}" not in all_tpl
          and (build_system == "custom" or (cmd_src.get(carrier) != "generated" and k in FLAGS_INTO_OF(build_system)))]
  if lost:
    how = ("the commands are written by hand" if build_system == "custom" else
           f"the {carrier} command is written by hand ({info[cmd_src[carrier]]['table']}.{carrier})" if isinstance(cmd_src.get(carrier), int) else "")
    eg = [f'-D{CMAKE_FLAGS[ck]}="{{{FLAG_PLACEHOLDERS[k]}}} …"' for k in lost if (ck := {"ld": "linker_flags"}.get(k, k + "_flags")) in CMAKE_FLAGS]
    notes.append({"line": None, "var": "flags", "level": "warn",
                  "note": f"the machine's flags ({'; '.join(f'{k}: ' + ' '.join(mflags[k]) for k in lost)}) are not used: {how}. Put "
                          + " ".join(f"{{{FLAG_PLACEHOLDERS[k]}}}" for k in lost) + " where they go" + (f" (e.g. {eg[0]})" if eg and "cmake" in tpl else "")})
  return {"lines": lines, "notes": notes}


def explain_build(cfg, code, machine, build_system, info, inactive, cm_events, bt_events, gen, cmd, cmd_src, bodies,
                  values, lists, raw_src, where, study_cmake, study_make) -> dict:
  """How a build's commands came about (render(explain=True)): {build_system, layers [{n, name, table, file, why,
  empty, decides}], inactive, values [{key, final, layer, events}], commands {name: {source, layer, template, text,
  generated, tokens, why}}, placeholders {name: {value, source}}}."""
  m, e = cfg.targets[machine]["_machine"], cfg.targets[machine]["_env"]
  mt = cfg.title("machines", m)  # (in what is shown; tables by id)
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
        toks, gt, at = gen[k]["tokens"], gen[k]["text"], []  # (sep: what follows a part in the generated text, e.g. " \\\n  ")
        for t, _ in toks:
          i = gt.find(t, max([e for _, e in at if e >= 0], default=0))
          at.append((i, i + len(t)) if i >= 0 else (-1, -1))
        seps = [gt[e:at[n + 1][0]] if n + 1 < len(at) and e >= 0 and at[n + 1][0] >= e else ("" if n + 1 == len(at) else " ")
                for n, (_, e) in enumerate(at)]
        c["tokens"] = [{"template": t, "text": fill(t), "key": key, "sep": sep,
                        "layer": next((v["layer"] for v in vals if v["key"] == key), None) if key else None} for (t, key), sep in zip(toks, seps)]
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
  for n in sorted(n for n in used if not not_a_code(n, values)):  # ({0.real}: as written)
    if n in raw_src:
      i = raw_src[n]
      table = (f"machines.{m}.envs.{toml_name(e)}.vars" if n in evars else f"machines.{m}.vars") if i == 0 else f"{info[i]['table']}.vars"
      ph[n] = {"value": values.get(n, ""), "source": f"var {n} of {info[i]['name']} ({table})", "layer": i}
    else:
      ph[n] = {"value": values.get(n, ""), "source": BUILTIN.get(n) or ("of a code it needs" if "." in n else "shipyard"), "layer": None}
  # every placeholder the build has (the codes form lists them): its value, where it is from, and what kind it is
  flag_names = set(FLAG_PLACEHOLDERS.values())
  available = {}
  for n in values:
    if n in raw_src:
      i = raw_src[n]
      table = (f"machines.{m}.envs.{toml_name(e)}.vars" if n in evars else f"machines.{m}.vars") if i == 0 else f"{info[i]['table']}.vars"
      name = (f"environment {e} of machine {mt}" if n in evars else f"machine {mt}") if i == 0 else info[i]["name"]
      available[n] = {"value": str(values[n]), "source": f"var {n} of {name} ({table})", "layer": i, "group": "var", "table": table}
    elif "." in n:
      d, k = n.split(".", 1)
      available[n] = {"value": str(values[n]), "source": f"the {k} of the build of {cfg.title('codes', d)} this one is built against (needs)", "layer": None, "group": "needs"}
    else:
      available[n] = {"value": str(values[n]), "source": BUILTIN.get(n) or "shipyard", "layer": None,
                      "group": "flags" if n in flag_names else "build"}
  return {"build_system": build_system, "layers": layers, "inactive": inactive, "values": vals, "commands": commands,
          "placeholders": ph, "available": available}


def build_paths(root: str, target: str, code: str, variant: str) -> dict:
  """{src, build, prefix} of a build on the machine: <root>[/envs/ENV]/{src,build,install}/CODE/VARIANT, an
  instance (a study's build) under params/ (CODE/VARIANT/p-HASH)."""
  top = f"{root}/envs/{variant_dir(env_of(target))}" if env_of(target) else root  # (each environment: directories of its own)
  b, ps, _ = split_instance(variant)
  if ps is not None:
    d = f"{variant_dir(b)}/{instance_dir(variant)}"
    return {"src": f"{top}/params/src/{code}/{d}", "build": f"{top}/params/build/{code}/{d}",
            "prefix": f"{top}/params/install/{code}/{d}"}
  d = variant_dir(variant)
  return {"src": f"{top}/src/{code}/{d}", "build": f"{top}/build/{code}/{d}", "prefix": f"{top}/install/{code}/{d}"}


def var_sources(cfg, code, machine, variant, raw_src: dict) -> dict:
  """{var: where it is set} of a build's vars: the machine, its environment, or a layer of the code (code, by …,
  on …, variant …): the most specific that sets it. Machines and codes by title."""
  t = cfg.targets[machine]
  m, e = t["_machine"], t["_env"]
  mt = cfg.title("machines", m)
  evars = ((cfg.machines[m].get("envs") or {}).get(e) or {}).get("vars", {}) if e else {}
  base = split_instance(variant)[0]
  names = ["", *[f"by {var} unset" if key == "unset" else f"by {var}={key}" for var, _, key, _ in cfg.by_layers(code, machine)], f"on {mt}", f"on {cfg.target_title(machine)}",
           f"variant {base}"]  # (as cfg.layers(): code, by …, on M, on M%E, variant)
  out = {}
  for k, i in raw_src.items():
    if i == 0:
      out[k] = f"environment {e} of machine {mt}" if k in evars else f"machine {mt}"
    else:
      n = names[i - 1] if i - 1 < len(names) else ""
      out[k] = f"code {cfg.title('codes', code)}" + (f", {n}" if n else "")
  return out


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

    base = split_instance(variant)[0]  # (a study's build: an instance of its base variant)

    def paths(c, v):
      return build_paths(root, machine, c, v)
    values = {"machine": base_of(machine), "env": env_of(machine) or "", "code": code, "variant": base, "root": root,
              "jobs": text_of(mc.get("jobs", "$(nproc)")), **paths(code, variant)}
    rid = recipe_id(variant)
    rec = self.recipe_data(rid) if rid else []  # (a study's changes to the build)
    cmake_args = " ".join(x["arg"] for x in rec if x["as"] == "cmake")
    make_args = " ".join(x["arg"] for x in rec if x["as"] == "make")
    values["study_cmake_args"], values["study_make_args"] = cmake_args, make_args
    mflags = mc.get("flags") or {}  # (the machine's and the environment's: {cflags}, {cxxflags}, …; generated: the first layer)
    values.update({p: " ".join(mflags.get(k, [])) for k, p in FLAG_PLACEHOLDERS.items()})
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
    # build_type (the most specific layer that sets it): {build_type}, and {cmake_build_type}, -DCMAKE_BUILD_TYPE=...
    # or nothing
    build_type, bt_events = None, []
    for i, layer in enumerate(layers):
      v = layer.get("build_type") if layer is not mc else None
      if v is not None:
        bt_events.append({"layer": i, "action": "set" if build_type is None else "same" if build_type == text_of(v) else "change",
                          "value": text_of(v), "before": build_type, "why": "build_type"})
        build_type = text_of(v)
    lists = {}  # (for {name|pattern}: the elements of each var, the most specific layer's)
    for layer in layers:
      lists.update({k: elements_of(v) for k, v in layer.get("vars", {}).items()})
    values["build_type"] = build_type or ""
    values["cmake_build_type"] = f"-DCMAKE_BUILD_TYPE={shlex.quote(build_type)}" if build_type else ""
    # (only some targets: a study's build_target, else a Build of some targets, else the code's targets, its most specific
    # layer's; [] there: all again)
    layer_t, layer_t_at = None, None
    for i, layer in enumerate(layers):
      if layer is not mc and "targets" in layer:
        layer_t, layer_t_at = list(layer["targets"]), i
    study_t = next((x["targets"] for x in rec if x["as"] == "build_target"), None)
    targets_from = "study" if study_t else "build" if targets else "layer" if layer_t else None
    targets = study_t or targets or layer_t or None
    values["build_target"] = " ".join(targets or [])
    test_only = test  # (test is the test command below)
    values["test_target"] = shlex.quote(test_only) if test_only else ""
    for k in raw:
      if k in values:
        raise ValueError(f"{code}: vars.{k} would hide the built-in {{{k}}}")
    for _ in range(5):  # vars may use other placeholders (also other vars)
      raw = {k: PLACEHOLDER.sub(lambda m: {**values, **raw}.get(m[1], m[0]), expand_patterns(v, lists, f"{code} vars.{k}"))
             for k, v in raw.items()}
    values.update(raw)
    where = f"{code}@{machine}:{variant}"
    requires = list(dict.fromkeys(v for layer in layers[1:] for v in layer.get("requires_env", [])))  # (they add up)
    build_system = cfg.codes[code].get("build_system", "custom")
    info = inactive = None
    gen, cm_events, project = None, {}, None
    if build_system == "cmake":  # (the commands generated from the [cmake] tables of its layers: the defaults)
      info, inactive = cfg.layer_info(code, machine, variant)
      project = self.scan_of("cmake", cfg.codes[code]["path"], {})
      pre, kind_of = machine_flags_table("cmake", mflags)
      cm_state, cm_events = merge_cmake([(0, pre)] * bool(pre) + [(i, l["cmake"]) for i, l in enumerate(layers) if l is not mc and l.get("cmake")],
                                        values, lists, lambda n: info[n]["table"], project)
      flag_events(cm_events, kind_of, mflags, "cmake", info)
      gen = cmake_commands(cm_state, bool(build_type), bool(cmake_args))
    elif build_system in SPEC:  # (make, autotools, meson: likewise, from [make], [autotools], [meson])
      info, inactive = cfg.layer_info(code, machine, variant)
      path = cfg.codes[code]["path"]
      pre, kind_of = machine_flags_table(build_system, mflags)
      st, cm_events, project = merge_system(build_system, [(0, pre)] * bool(pre) + [(i, l[build_system]) for i, l in enumerate(layers) if l is not mc and l.get(build_system)],
                                            values, lists, lambda n: info[n]["table"], lambda given: self.scan_of(build_system, path, given))
      flag_events(cm_events, kind_of, mflags, build_system, info)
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
    targets_table = None
    if targets_from == "layer":
      targets_table = (info or cfg.layer_info(code, machine, variant)[0])[layer_t_at]["table"]
    if targets:  # (a build of some targets: build_target, and install_target if there is one, else no install step)
      if not build_t:
        why = {"study": "the study builds", "build": "to build", "layer": f"{targets_table}.targets builds"}[targets_from]
        raise ValueError(f"{where}: {why} only {' '.join(targets)}, {code} needs a command for that "
                         f"(codes.{code}.build_target, with {{build_target}}: e.g. make -j {{jobs}} {{build_target}})")
      build = build_t
      install = install_t
    def filled(x):
      return substitute(x, values, f"{where} env", lists)
    # (line, its layer, the code it needs it is of, the line filled in)
    env_src = [(x, 0, None, filled(x)) for x in as_lines(mc.get("env"))]
    for d, dv in order:  # the environment of the codes it is built against, too: filled in as that code's own build
      own = [(x, x) for layer in cfg.layers(d, machine, dv) for x in as_lines(layer.get("env"))]
      if any(PLACEHOLDER.search(x) or PATTERN.search(x) for x, _ in own):  # (its {prefix}, {src}, its vars: its own, not this build's; ${VAR} as it is)
        own = self.render(d, machine, dv, root=root)["env_own"]
      env_src += [(x, None, d, t) for x, t in own]
    env_own = [(x, i, filled(x)) for i, layer in enumerate(layers[1:], 1) for x in as_lines(layer.get("env"))]
    env_src += [(x, i, None, t) for x, i, t in env_own]
    seen_l = set()
    env_src = [x for x in env_src if not (x[3] in seen_l or seen_l.add(x[3]))]  # the same line once (where it is first)
    env_body = "\n".join(t for _, _, _, t in env_src)
    templates = str(build) + str(configure or "") + str(install or "") + str(test or "") + "".join(str(cmd[k] or "") for k in PRE_KEYS) + "".join(text_of(v) for layer in layers for v in layer.get("vars", {}).values())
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
    main = {"configure": configure_body, "build": build_body, "install": install_body, "test": test_body}  # (the commands: Commands)
    pre = {k: substitute(str(cmd["pre_" + k] or "").strip("\n"), values, f"{where} pre_{k}", lists) for k in main}
    for k, p in pre.items():  # (pre_configure …: before the step's commands, in its script; any build system)
      if p.strip() and not main[k].strip():
        raise ValueError(f"{where}: pre_{k}, but no {k} step to run it before ({'codes.' + code + '.' + k + ', or ' if k != 'build' else ''}"
                         f"the build system's): leave pre_{k} out, or give it a {k} step")
    with_pre = {k: f"# before the {k} step (pre_{k})\n{pre[k]}\n# the {k} step\n{main[k]}" if pre[k].strip() else main[k] for k in main}
    configure_body, build_body, install_body, test_body = (with_pre[k] for k in ("configure", "build", "install", "test"))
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
    # (the recipe and configure key count its text of before, "(study: Patch)": the same builds, not made anew)
    was = prep.replace("(study: Build)", "(study: Patch)")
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
                                  {**main, **{f"pre_{k}": p for k, p in pre.items()}}, values, lists, raw_src, where, bool(cmake_args), bool(make_args))
      out_explain["environment"] = explain_env(env_src, bodies, values, lists, where, build_system, cmd, cmd_src, mflags, info)
      if project and build_system == "cmake":
        out_explain["project"] = {k: project[k] for k in ("found", "path", "files", "install", "tests", "error")} | {
          "options": len(project["options"]), "presets": visible_presets(project["presets"]), "user_presets": project["user_presets"]}
      elif project:
        out_explain["project"] = {"found": project["found"], "path": project["path"], "facts": project["facts"], "error": None}
    return {"explain": out_explain, "env_sh": env_sh, "build_sh": build_sh, "configure_sh": configure_sh, "wrapper": wrapper, "needs": needs,
            "env_own": [(x, t) for x, _, t in env_own],  # (its own layers' env lines, filled in: in the env.sh of a code needing it)
            "values": values, "requires_env": requires, "build_type": build_type or None,
            "machine_keys": ["machine", "env", "root", "jobs", *FLAG_PLACEHOLDERS.values(), *(k for k, i in raw_src.items() if i == 0)],
            "var_src": var_sources(cfg, code, machine, variant, raw_src),
            "layers": cfg.layer_names(code, machine, variant),
            "build_target": bool(build_t), "targets": targets or None, "commands": commands, "test_target": bool(test_t),
            "targets_from": targets_from, "targets_table": targets_table, "install_target": install_t is not None,
            "lists_sh": lists_sh,
            "build_type_detected": detect_build_type(configure_body, build_body),
            # build_type is set but no command uses it ({build_type}, {cmake_build_type}, or the same value literally)
            "build_type_unused": bool(build_type) and not uses_build_type
                                 and detect_build_type(configure_body, build_body) != build_type,
            "install_sh": install_sh, "test_sh": test_sh, "test_wrapper": test_wrapper, "test_on_build": bool(test_on_build),
            "order": order, "variant": variant, "tunnel": cfg.tunnel(code, machine, variant),
            "prepare_sh": prepare_sh, "study_recipe": rec,
            # (the recipe: what the build runs, its test step not: tests change nothing)
            "recipe": recipe_hash(env_body, (configure_body + "\0" if configure_sh else "") + build_body
                                  + ("\0install\0" + install_body if install_sh else "")
                                  + (f"\0prepare\0{was}" if prep else ""),  # (its body: the script's header names the build)
                                  wrapper),
            "configure_key": recipe_hash(env_body, configure_body
                                         + (f"\0prepare\0{was}" if prep else ""),
                                         wrapper) if configure_sh else None}

  def scan_of(self, system, path, given) -> dict:
    """scan_cmake, scan_project; for an answer of the page that is kept the last look there is (looks.py)."""
    if self.recording():
      return self.clone_look("scan", (clone_root(path), system, json.dumps({k: given.get(k) for k in ("dir", "file")})))
    return scan_cmake(path) if system == "cmake" else scan_project(system, path, given)

  def recipe_data(self, rid: str) -> list:
    """A study's changes to a build (+HASH of an instance), as the study that asked for it kept them."""
    rows = self.q("SELECT data FROM recipes WHERE hash=?", (rid,))
    if not rows:
      raise ValueError(f"+{rid}: changes to the build of a study this shipyard does not know (open or plan the study)")
    return json.loads(rows[0]["data"])
