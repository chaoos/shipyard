"""A study's changes to the build ([build]: the branch, markers in files, scripts on the source, CMake and make
arguments, the targets built; the values filled into its patches): what a build of a point changes (its recipe)."""

from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path

from ..common import FieldError
from ..config import TARGET_NAME
from ..params import value_text
from .keys import BUILD_KEYS, MARKER_KEYS, SCRIPT_KEYS, BUILD_ORDER, REF_RE
from .exprs import calc_names
from .patches import source_path, fill_patch, patch_names
from .script import ph_names

# the kinds of [build] as their recipe entries name them (markers: template), and as build_names says where a value is
KIND_KEY = {"marker": "markers", "script": "scripts", "cmake": "cmake_args", "make": "make_args"}
NOT_BUILT = {"code": "code", "variant": "variant", "repeat": "repeat"}  # (what is built is the same for each of them)


def empty_build() -> dict:
  return {"ref": None, "markers": [], "scripts": [], "cmake_args": [], "make_args": [], "targets": [], "order": []}


def split_targets(x) -> list | None:
  """The targets of a text ("a b", "a, b") or list; None: neither."""
  x = re.split(r"[,\s]+", x) if isinstance(x, str) else x
  if not isinstance(x, list) or not all(isinstance(y, str) for y in x):
    return None
  return list(dict.fromkeys(y.strip() for y in x if y.strip()))


class StudyBuild:
  """Study: [build] (and build_target, of before) read and checked; where a value is compiled in; the recipe of a
  point's build and the branch it is of."""

  def read_build(self, d: dict) -> dict:
    """{code: {ref, markers, scripts, cmake_args, make_args, targets, order}} of [build] (several codes: [build.CODE],
    by whether the study has several, not by the key's name) and build_target (of before); only the codes it changes."""
    b = d.get("build", {})
    if not isinstance(b, dict):
      raise ValueError(f"{self.name}: [build] must be a table")
    if self.multi:
      bad = sorted(set(b) - set(self.codes))
      if bad:
        raise ValueError(f"{self.name}: [build.CODE] of each code (the study has several: {', '.join(self.codes)}): "
                         f"{', '.join(bad)} is not one of them")
      raw = {c: b[c] for c in self.codes if c in b}
      for c, x in raw.items():
        if not isinstance(x, dict):
          raise ValueError(f"{self.name}: [build.{c}] must be a table")
    else:
      raw = {self.code: b} if b else {}
    self.build_own = self.own_computed()
    out = {c: self.check_build(x, c) for c, x in raw.items()}
    for c, ts in self.read_build_target(d.get("build_target", [])).items():
      x = out.setdefault(c, empty_build())
      if x["targets"]:
        raise ValueError(f"{self.name}: build_target and [build] target{' of ' + c if self.multi else ''}: the one or the other ([build] target)")
      x["targets"] = ts
    return out

  def read_build_target(self, bt) -> dict:
    """build_target (of before; [build] target now): {code: [targets]}."""
    if isinstance(bt, dict):
      bad = sorted(set(bt) - set(self.codes))
      if bad:
        raise ValueError(f"{self.name}: build_target: {', '.join(bad)} is not a code of the study ({', '.join(self.codes)})")
    elif self.multi and bt:
      raise ValueError(f"{self.name}: build_target: the study has several codes ({', '.join(self.codes)}), each with its own targets: "
                       f"build_target = {{ {self.codes[0]} = [\"…\"] }}")
    out = {}
    for c, x in (bt.items() if isinstance(bt, dict) else [(self.code, bt)]):
      x = split_targets(x)
      if x is None:
        raise ValueError(f"{self.name}: build_target = [the targets of the code it builds, e.g. \"check2\"]")
      bad = [y for y in x if not re.fullmatch(TARGET_NAME, y)]
      if bad:
        raise ValueError(f"{self.name}: build_target{' of ' + c if self.multi else ''}: {', '.join(bad)} is no target name")
      if x:
        out[c] = x
    return out

  def own_computed(self) -> set:
    """The computed values worked out of the study's own values only (a build may take them): not of the code, the
    variant, a run's {nodes} …"""
    known, out = set(self.value_names()) - set(NOT_BUILT), set()
    for k, e in self.computed.items():
      if set(calc_names(e)) | set(ph_names(e)) <= known | out:
        out.add(k)
    return out

  def check_build(self, x: dict, c: str) -> dict:
    """[build] (or [build.CODE]) of code c, checked: {ref, markers, scripts, cmake_args, make_args, targets, order}."""
    at = ["build", c]
    of = f"[build.{c}]" if self.multi else "[build]"

    def bad(msg, *path):
      return FieldError(f"{self.name}: {of} {msg}", [*at, *path], "build")
    if set(x) - BUILD_KEYS:
      raise bad(f"{', '.join(sorted(set(x) - BUILD_KEYS))}: unknown (allowed: {', '.join(sorted(BUILD_KEYS))})")
    out = empty_build()
    ref = x.get("ref", "")
    if not isinstance(ref, str):
      raise bad("ref = the branch, tag or commit its builds are of (e.g. \"release/{V}\")", "ref")
    if ref.strip():
      out["ref"] = ref.strip()
      self.check_build_text(out["ref"], f"{of} ref", [*at, "ref"])
      if not ph_names(out["ref"]) and (not REF_RE.fullmatch(out["ref"]) or ".." in out["ref"]):
        raise bad(f"ref = {out['ref']!r}: not a branch, tag or commit", "ref")
    for k, kind in (("marker", "markers"), ("script", "scripts")):
      rows = x.get(k, [])
      if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise bad(f"[[{k}]]: tables" + (" (file, marker, text)" if k == "marker" else " (lang, text or file, args, values)"), kind)
    for i, r in enumerate(x.get("marker", [])):
      if set(r) - MARKER_KEYS:
        raise bad(f"marker: {', '.join(sorted(set(r) - MARKER_KEYS))}: unknown (file, marker, text)", "markers", i)
      try:
        f = source_path(r.get("file"), f"{self.name}: {of} marker")
      except ValueError as e:
        raise FieldError(str(e), [*at, "markers", i, "file"], "build") from None
      m, text = r.get("marker"), r.get("text", "")
      if not isinstance(m, str) or not m.strip():
        raise bad(f"marker in {f}: the marker the file has (e.g. @BLOCK@)", "markers", i, "marker")
      if not isinstance(text, str):
        raise bad(f"marker {m} in {f}: text = what it becomes (e.g. \"{{block}}\")", "markers", i, "text")
      self.check_build_text(text, f"{of} marker {m} in {f}", [*at, "markers", i, "text"])
      out["markers"].append({"file": f, "marker": m, "text": text})
    for i, r in enumerate(x.get("script", [])):
      out["scripts"].append(self.check_build_script(r, [*at, "scripts", i], f"{of} script"))
    for k in ("cmake_args", "make_args"):
      xs = x.get(k, [])
      xs = [xs] if isinstance(xs, str) else xs
      if not isinstance(xs, list) or not all(isinstance(a, str) for a in xs):
        raise bad(f"{k} = [the arguments, e.g. \"{'-DPROBLEM_SIZE={size}' if k == 'cmake_args' else 'BLOCK={block}'}\"]", k)
      for i, a in enumerate(xs):
        if a.strip():
          self.check_build_text(a.strip(), f"{of} {'CMake' if k == 'cmake_args' else 'make'} argument {a.strip()!r}", [*at, k, i])
          out[k].append(a.strip())
    ts = split_targets(x.get("target", []))
    if ts is None or any(not re.fullmatch(TARGET_NAME, y) for y in ts):
      raise bad("target = [the targets of the code it builds, e.g. \"check2\"]", "target")
    out["targets"] = ts
    order = x.get("order", [])
    if not isinstance(order, list) or any(k not in BUILD_ORDER for k in order):
      raise bad(f"order = [the kinds in the order their entries are taken: {', '.join(BUILD_ORDER)}]", "order")
    out["order"] = list(order)
    return out

  def check_build_script(self, r: dict, path: list, of: str) -> dict:
    """A script on the source ([[build.script]]): written here (text, lang) or a file of the code (file, args); values:
    those it is given ($NAME; the first also $VALUE)."""
    def bad(msg, *more):
      return FieldError(f"{self.name}: {of}: {msg}", [*path, *more], "build")
    if set(r) - SCRIPT_KEYS:
      raise bad(f"{', '.join(sorted(set(r) - SCRIPT_KEYS))}: unknown (lang, text or file, args, values)")
    text, file = r.get("text"), str(r.get("file") or "").strip().removeprefix("./")
    if not isinstance(text, (str, type(None))) or bool(file) == bool(str(text or "").strip()):
      raise bad("the script: written here (text) or a file of the code (file = its path in the repository)", "text")
    vals = r.get("values", [])
    vals = [vals] if isinstance(vals, str) else vals
    names = set(self.value_names()) - set(NOT_BUILT) | self.build_own
    if not isinstance(vals, list) or not all(isinstance(v, str) for v in vals):
      raise bad("values = [the values it is given, e.g. \"size\"]", "values")
    for v in vals:
      if v not in names:
        raise bad(f"values: {v!r} is not a value of the study ({', '.join(sorted(names)) or 'none yet'})", "values")
    item = {"lang": r.get("lang") or ("python" if file.endswith(".py") else "shell")}
    if item["lang"] not in ("shell", "python"):
      raise bad("lang = shell or python", "lang")
    if file:
      if file.startswith(("/", "~")) or ".." in Path(file).parts:
        raise bad(f"file = {file!r}: a path in the code's repository (e.g. tools/set_size.py)", "file")
      args = r.get("args", "")
      if not isinstance(args, str):
        raise bad("args = its arguments (e.g. \"--n {size}\")", "args")
      self.check_build_text(args.strip(), f"{of} {file}", [*path, "args"])
      item.update(file=file, args=args.strip())
    else:
      if r.get("args"):
        raise bad("args: of a file of the code only (a script written here has its values as $NAME)", "args")
      item["text"] = text
    return item | {"values": list(dict.fromkeys(vals))}

  def check_build_text(self, text: str, where: str, path: list):
    """A field of [build]: its placeholders the study's values (or computed ones worked out of them only); not the code,
    variant, repeat, nor a run's own (what is built is the same for each)."""
    names = self.build_own | set(self.value_names())
    for n in sorted(ph_names(text)):
      if n in NOT_BUILT or n not in names:
        what = NOT_BUILT.get(n) or ("computed value of more than the study's values" if n in self.computed else "run")
        raise FieldError(f"{self.name}: {where}: {{{n}}}: what is built is the same for every {what} (here: the study's values"
                         f"{' and computed ones of them' if self.build_own else ''})", path, "build")
    try:
      self.check_ph(text, where, tuple(self.build_own))
    except ValueError as e:
      raise FieldError(f"{self.name}: {e}", path, "build") from None

  def build_names(self, code: str | None = None, patches=True) -> dict[str, list[str]]:
    """{name: [where it is compiled in]}: the values in [build]'s fields (a computed one: also what it is made of) and
    in the patches' lines (those filled into them; patches: whether these count). The one answer to "is it compiled in".
    code: of that code's (None: of all the view has)."""
    out = {}

    def put(names, label, deep=True):  # (in order: a set's sorted; the builds' columns are in this order)
      todo = sorted(names) if isinstance(names, (set, frozenset)) else list(names)
      while todo:
        n = todo.pop(0)
        if label in out.setdefault(n, []):
          continue
        out[n].append(label)
        if deep and n in self.computed:
          todo += [*calc_names(self.computed[n]), *sorted(ph_names(self.computed[n]))]
    for c, b in self.build.items():
      if code not in (None, c):
        continue
      who = f" ({c})" if self.base_multi() else ""
      put(ph_names(b["ref"] or ""), "the branch" + who)
      for m in b["markers"]:
        put(ph_names(m["text"]), f"marker {m['marker']} in {m['file']}{who}")
      for s in b["scripts"]:
        put([*s["values"], *sorted(ph_names(s.get("args") or ""))], f"script {s.get('file') or 'on the source'}{who}")
      for k, label in (("cmake_args", "CMake arguments"), ("make_args", "make arguments")):
        put({n for a in b[k] for n in ph_names(a)}, label + who)
    for x in self.patches if patches else ():
      if code not in (None, x.get("code") or code):
        continue
      names = patch_names(x["diff"])
      put([n for n in names if "values" not in x or n in x["values"]], f"patch of {x['file']}", False)
    return out

  def base_multi(self) -> bool:
    return (self.base or self).multi

  def build_texts(self) -> list[str]:
    """The texts of [build]'s fields of the view's codes (what uses the study's values there)."""
    return [t for b in self.build.values() for t in [b["ref"] or "", *(m["text"] for m in b["markers"]),
                                                     *(s.get("args") or "" for s in b["scripts"]), *b["cmake_args"], *b["make_args"]]]

  def build_of_code(self, values: dict | None = None) -> dict:
    """[build] of the code of this view (values: of a point, whose code it is in a study of several)."""
    c = (values or {}).get("code")
    return self.build.get(c if c in self.build and c in self.codes else self.code) or empty_build()

  def has_ref(self) -> bool:
    """Whether its builds are of a branch, tag or commit of their own (ref), not the variant's."""
    return bool(self.build_of_code()["ref"])

  def repo_scripts(self) -> list[str]:
    """The scripts of the code a build runs (their paths in its repository)."""
    return [s["file"] for s in self.build_of_code()["scripts"] if s.get("file")]

  def build_values(self, p: dict, b: dict) -> dict:
    """A point's values as [build]'s fields take them: with the computed ones they use (worked out of its own)."""
    want = {n for t in [b["ref"] or "", *(m["text"] for m in b["markers"]), *(s.get("args") or "" for s in b["scripts"]),
                        *b["cmake_args"], *b["make_args"]] for n in ph_names(t)} | {v for s in b["scripts"] for v in s["values"]}
    if not want & set(self.computed) - set(p):
      return p
    return {**p, **self.computed_of({k: v for k, v in p.items() if k not in self.computed}, partial=True)[0]}

  def ref_of(self, values: dict) -> str | None:
    """The branch, tag or commit of the code a point's build is of ([build] ref), or None: the variant's (also when
    a value it names is not known here)."""
    b = self.build_of_code(values)
    if not b["ref"]:
      return None
    vals = self.build_values(values, b)
    if any(n not in vals for n in ph_names(b["ref"])):
      return None
    ref = self.fill(b["ref"], vals, "the branch ([build] ref)").strip()
    if not REF_RE.fullmatch(ref) or ".." in ref:
      raise ValueError(f"the branch ([build] ref = {b['ref']}): {ref!r} is not a branch, tag or commit")
    return ref

  def recipe(self, p: dict) -> tuple[str | None, list]:
    """(hash, recipe) of what a point's build changes (none: (None, [])): the study's patches first (every point: they
    were made on the source as it is; the point's values filled in, of a patch with values only those), then [build]'s
    markers, scripts, CMake and make arguments (in order, else in BUILD_ORDER), then the targets built. Each entry as
    [[use]] made it before: the same changes, the same hash (the same builds)."""
    rec = []
    for x in self.patches:  # (a point's values in the lines they add: {NAME}, {NAME[i]}; a build per value)
      own = p if "values" not in x else {k: v for k, v in p.items() if k in x["values"]}
      diff, used = fill_patch(x["diff"], own, f"patch of {x['file']}")
      rec.append({"as": "patch", "file": x["file"], "diff": diff} | ({"values": used} if used else {}))
    b = self.build.get(self.code) or empty_build()
    vals = self.build_values(p, b)
    kinds = {"marker": [{"as": "template", "file": m["file"], "marker": m["marker"],
                         "value": self.fill(m["text"], vals, f"marker {m['marker']} in {m['file']}")} for m in b["markers"]],
             "script": [self.script_entry(s, vals) for s in b["scripts"]],
             "cmake": [{"as": "cmake", "arg": self.fill(a, vals, f"CMake argument {a}")} for a in b["cmake_args"]],
             "make": [{"as": "make", "arg": self.fill(a, vals, f"make argument {a}")} for a in b["make_args"]]}
    for k in b["order"]:  # (a study converted from [[use]]: its entries in the order they were written)
      if kinds[k]:
        rec.append(kinds[k].pop(0))
    rec += [e for k in BUILD_ORDER for e in kinds[k]]
    if b["targets"]:  # (only these targets: a build of its own)
      rec.append({"as": "build_target", "targets": b["targets"]})
    if not rec:
      return None, []
    return hashlib.sha1(json.dumps(rec, sort_keys=True).encode()).hexdigest()[:12], rec

  def script_entry(self, s: dict, vals: dict) -> dict:
    """The recipe's entry of a script on the source: its first value as name and value (none: VALUE, empty), the
    others in more; a file of the code with its arguments filled in."""
    for m in s["values"]:
      if vals.get(m) is None:
        raise ValueError(f"{m} (given to the script {s.get('file') or 'on the source'}): this point has no value {m}")
    n = s["values"][0] if s["values"] else "VALUE"
    more = {m: value_text(vals[m]) for m in s["values"][1:]}
    out = {"as": "script", "lang": s["lang"], "name": n, "value": value_text(vals[n]) if s["values"] else ""}
    if s.get("file"):
      out.update(file=s["file"], args=self.fill(s["args"], vals, f"the script {s['file']}"))
    else:
      out["text"] = s["text"]
    return out | ({"more": more} if more else {})
