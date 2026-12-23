"""Studies of before: [[use]] (how a value got into the runs) and build_target are still read, as they ran: the
compile-time rows of [[use]] become the study's [build] (the same recipe), as patch the values of its [[patch]]; its
run-time rows (a flag in {args}, an environment variable, a line of an input file) stay the study's run_uses.
convert: such a study's form as it is written now (each value by its placeholder where it goes), on the next save."""

from __future__ import annotations
import copy
import re
import shlex
from pathlib import Path

from ..common import FieldError
from ..params import value_text
from .keys import ENV_NAME, RESERVED_FILES, BUILD_ORDER, ANY_PH
from .build import empty_build, split_targets
from .envs import build_id
from .patches import patch_names
from .script import ph_names, set_lines, script_header_end, BLOCK_FOR, BLOCK_END
from .values import parse_list

# How a value got into the runs ([[use]], of before): at run time (the same build for every value), or at compile time (a
# build per value: the study's recipe). {} in a text is the value.
RUNTIME_USES = ("flag", "file", "env")
COMPILE_USES = ("cmake", "make", "template", "script", "branch", "patch")  # (branch: the code's branch, tag or commit;
# patch: the value filled into the study's patches named, [[patch]]; a value without such a use: into every patch)
USE_KEYS = {"value", "as", "text", "file", "lang", "patches", "code"}
USE_DEFAULT_TEXT = {"flag": "--{name} {}", "file": "{name} = {}", "env": "{name}", "cmake": "-D{name}={}", "make": "{name}={}",
                    "template": "@{name}@", "branch": "{}", "patch": "{{name}}"}
USE_KIND = {"template": "marker", "script": "script", "cmake": "cmake", "make": "make"}  # (a [[use]] as: its kind of [build])
ARGS = re.compile(r"(?<![{$])\{args\}(?!\})")  # ({args}: the flags of the values used as flags, of before)


class StudyOld:
  """Study: [[use]] of before, read; its compile-time rows put into [build]; the run-time ones (run_uses) filled."""

  def read_uses(self, rows, tables: set):
    """[[use]]: run_uses (flag, env, file), and the compile-time rows into self.build (tables: the codes [build] has a
    table of: [[use]] at compile time there too is an error) and the patches' values."""
    uses = self.check_uses(rows)
    self.run_uses = [u for u in uses if u["as"] in RUNTIME_USES]
    into = {}  # (a value used as patch: only into the patches named)
    for u in uses:
      if u["as"] == "patch":
        for x in u.get("patches", []):
          if x not in [p["file"] for p in self.patches]:
            raise ValueError(f"{self.name}: {u['value']} used as patch: no patch of {x} ({', '.join(p['file'] for p in self.patches) or 'none yet'}: tab Patch)")
          if not any(p["file"] == x and p.get("code") == u.get("code") for p in self.patches):
            raise ValueError(f"{self.name}: {u['value']} used as patch of {x}: that patch is of another code")
        into.setdefault(u["value"], set()).update(u["patches"])
    for x in self.patches:  # (the names in its lines not filled into it: values = the others)
      names = patch_names(x["diff"])
      off = {n for n in names if n in into and x["file"] not in into[n]}
      if off and "values" in x:
        raise ValueError(f"{self.name}: patch of {x['file']}: values, and [[use]] as patch: the one or the other (values)")
      if off:
        x["values"] = [n for n in names if n not in off]
    kinds = {}
    for u in uses:
      if u["as"] not in COMPILE_USES or u["as"] == "patch":
        continue
      c = u.get("code") or self.code
      if c in tables:
        raise ValueError(f"{self.name}: {u['value']} used as {u['as']} ([[use]], of before) and [build]{f'.{c}' if self.multi else ''}: "
                         "the one or the other ([build])")
      b = self.build.setdefault(c, empty_build())
      n, ph = u["value"], "{" + u["value"] + "}"
      if u["as"] == "branch":
        b["ref"] = u["text"].replace("{}", ph)
        continue
      kind = USE_KIND[u["as"]]
      kinds.setdefault(c, []).append(kind)
      if kind == "marker":
        b["markers"].append({"file": u["file"], "marker": u["text"], "text": ph})
      elif kind == "script":
        s = {"lang": u["lang"], "values": u.get("values") or [n]}
        b["scripts"].append(s | ({"file": u["file"], "args": u["text"].replace("{}", ph)} if u.get("file") else {"text": u["text"]}))
      else:
        b[f"{kind}_args"].append(u["text"].replace("{}", ph))
    for c, ks in kinds.items():  # (written in another order than build's own: kept, so the builds stay the same)
      if ks != sorted(ks, key=BUILD_ORDER.index):
        self.build[c]["order"] = ks

  def check_uses(self, rows) -> list[dict]:
    """[[use]]: how values get into the runs. Each: value (its name), as (flag, file, env: at run time; cmake, make,
    template, script, branch: at compile time), text (what is written, {} the value), file (file, template), lang
    (script). branch: the value (or text, e.g. release/{}) is the branch, tag or commit of the code a build is of."""
    if not isinstance(rows, list):
      raise ValueError(f"{self.name}: [[use]] tables (value, as, text, file, lang)")
    names, out = self.value_names(), []
    if "profile" in names:  # (a value named args: it wins over {args}, which is empty without flags)
      raise ValueError(f"{self.name}: profile: {{profile}} is the profiler (rename the value)")
    for u in rows:
      if not isinstance(u, dict) or set(u) - USE_KEYS:
        raise ValueError(f"{self.name}: [[use]]: value, as, text, file, lang, patches: {u}")
      kind, raw = u.get("as"), u.get("value", "")
      vals = list(dict.fromkeys(str(x) for x in raw)) if isinstance(raw, list) else [str(raw)]
      n = vals[0] if vals else ""
      where = f"{self.name}: {', '.join(vals)} used as {kind}"
      for x in vals or [""]:
        if x not in names:
          raise ValueError(f"{self.name}: [[use]] value = {x!r}: not a value of the study ({', '.join(names) or 'none yet'})")
      if len(vals) > 1 and kind != "script":
        raise ValueError(f"{where}: only a script on the source takes several values (it sets them in one go)")
      if kind not in RUNTIME_USES + COMPILE_USES:
        raise ValueError(f"{self.name}: {n}: as = {', '.join(RUNTIME_USES + COMPILE_USES)}")
      text = str(u.get("text") if u.get("text") is not None else "")
      repo_file = str(u.get("file", "")).strip().removeprefix("./") if kind == "script" else ""
      if not text.strip():
        if kind == "script" and not repo_file:
          raise ValueError(f"{where}: the script (written here, or file = its path in the code's repository)")
        text = "{}" if kind == "script" else USE_DEFAULT_TEXT[kind].replace("{name}", n)
      item = {"value": n, "as": kind, "text": text}
      uc = self.code_key(u, f"{', '.join(vals)} used as {kind}")
      if uc:
        item["code"] = uc
      elif self.multi and kind in COMPILE_USES:
        raise ValueError(f"{where}: code = the code it is compiled into (the study has several: {', '.join(self.codes)})")
      if n in ("code", "variant") and kind in COMPILE_USES:
        raise ValueError(f"{where}: the {n} is what is built, not a value compiled in")
      if kind == "patch":  # (the files of the study's patches it is filled into: checked with the patches)
        ps = u.get("patches")
        if not isinstance(ps, list) or not ps or not all(isinstance(x, str) and x.strip() for x in ps):
          raise ValueError(f"{where}: patches = [the files of the study's patches it is filled into, one or more]")
        item["patches"] = list(dict.fromkeys(x.strip().removeprefix("./") for x in ps))
      if kind in ("file", "template"):
        f = str(u.get("file", "")).strip()
        if not f or f.startswith(("/", "~")) or ".." in Path(f).parts:
          raise ValueError(f"{where}: the file (a path in the {'run' if kind == 'file' else 'source'}'s directory)")
        if kind == "file" and f in RESERVED_FILES:
          raise ValueError(f"{where}: {f} is shipyard's ({', '.join(sorted(RESERVED_FILES))})")
        item["file"] = f
      if kind == "env" and not ENV_NAME.fullmatch(text.strip()):
        raise ValueError(f"{where}: {text!r} is not the name of an environment variable")
      if kind == "script":
        item["lang"] = u.get("lang") or ("python" if repo_file.endswith(".py") else "shell")
        if item["lang"] not in ("shell", "python"):
          raise ValueError(f"{where}: lang = shell or python")
        if repo_file:  # (a script of the code itself: file is its path in the repository, text its arguments)
          if repo_file.startswith(("/", "~")) or ".." in Path(repo_file).parts:
            raise ValueError(f"{where}: file = {repo_file!r}: a path in the code's repository (e.g. tools/set_size.py)")
          item["file"] = repo_file
      if kind in ("cmake", "make", "branch") or repo_file:  # (a compile-time use knows only its own value: else every point is a build)
        try:
          self.fill(text.replace("{}", "1"), {x: "1x1x1x1x1x1x1x1" for x in vals}, where, lenient=False)
        except ValueError:
          own = ", ".join(f"{{{x}}}" for x in vals)
          raise ValueError(f"{where}: {text!r}: it takes only its own value{'s' if len(vals) > 1 else ''} ({{}}, {own}, "
                           f"{{{n}[0]}} …): another value would make a build of every point") from None
      if len(vals) > 1:
        item["values"] = vals
      out.append(item)
    for c in self.codes:
      if sum(u["as"] == "branch" and u.get("code") in (None, c) for u in out) > 1:
        raise ValueError(f"{self.name}: only one value can be {c}'s branch (a build is of one commit)")
    self.check_args(out)
    return out

  def check_args(self, uses):
    """Values used as flags: each job script with {args} (where they go)."""
    for c in self.codes:
      if any(u["as"] == "flag" and u.get("code") in (None, c) for u in uses) and "{args}" not in self.scripts[c]:
        raise ValueError(self.job_said(f"{self.name}: values are used as flags, but the job script{self.unit_said(c) or (' of ' + c if self.multi else '')} has no "
                                       f"{{args}} (where they go: e.g. {{launcher}} {{prefix}}/bin/program {{args}})"))

  @staticmethod
  def use_refs(u: dict) -> set[str]:
    """The values a run-time [[use]] puts into the runs (form/summary.js useRefs): env: its value; else {NAME},
    {NAME[i]} ({}: the first) in its text, and any other value there."""
    if u["as"] == "env":
      return {u["value"]}
    names = ph_names(u.get("text") or "")
    return set(names) | ({u["value"]} if "{}" in (u.get("text") or "") else set())

  def runtime_of(self, values: dict, lenient=False) -> dict:
    """What a run's values give at run time: {args (the flags, for {args}), env [export lines], lines {file: [(start,
    line)]}}: a line replaces the file's lines that begin with its start (its text up to the value), else is added."""
    args, env, lines, env_from = [], [], {}, []
    for u in self.run_uses:
      if u["value"] not in values:
        continue
      vt = value_text(values[u["value"]])
      if u["as"] == "env":
        env.append(f"export {u['text'].strip()}={shlex.quote(vt)}")
        env_from.append(u["value"])
        continue
      t = self.fill(u["text"].replace("{}", vt), values, f"{u['value']} used as {u['as']}", lenient)
      if u["as"] == "flag":
        args.append(t)
      else:
        start = self.fill(u["text"].split("{}")[0], values, f"{u['value']} used as a line", lenient).strip() if "{}" in u["text"] else ""
        lines.setdefault(u["file"], []).append((start, t))
    return {"args": " ".join(args), "env": env, "lines": lines, "env_from": env_from}

  def flag_values(self) -> set:
    """The values used as flags ({args})."""
    return {u["value"] for u in self.run_uses if u["as"] == "flag"}

  def args_warnings(self) -> list[str]:
    """{args} written in a job script or profiler's command of a study without values used as flags: empty."""
    if self.flag_values():
      return []
    root = self.job_root()
    texts = [("the job script" + (f" of {c}" if len(root.scripts) > 1 else ""), t) for c, t in root.scripts.items()]
    texts += [(f"the job script of run group {k + 1}", g["script"]) for k, g in enumerate(root.groups)]
    texts += [(f"job script {j.job + 1}", j.script_text) for j in root.all_jobs() if j.job]
    texts += [(f"the profiler's command{f' of job script {j.job + 1}' if j.job else ''}", (j.profile or {}).get("command", "")) for j in root.all_jobs()]
    return [f"{where}: {{args}} is no longer used: write the values ({{NAME}}) there" for where, t in dict(texts).items()
            if isinstance(t, str) and ARGS.search(t)]


# --- A form of before ([[use]] in uses, build_target, {args}) as the study is written now -----------------------

def form_build() -> dict:
  return {"ref": "", "markers": [], "scripts": [], "cmake_args": [], "make_args": [], "target": ""}


def unescaped(text: str) -> str:
  """A text as filled with no value known ({{x}} → {x}; the others stay)."""
  return ANY_PH.sub(lambda m: "{" + m[1] + "}" if m[1] is not None else "{" + m[3] + "}" if m[3] is not None else m[0], text)


def shell_value(name: str, f: dict) -> str:
  """{NAME} as an export takes it: in "…" if a value of it has what the shell reads (as shlex quoted it)."""
  a = next((a for a in f.get("axes") or [] if str(a.get("name") or "").strip() == name), None)
  try:
    vals = [value_text(v) for v in parse_list(a.get("values"))] if a else []
  except ValueError:
    vals = []
  return f'"{{{name}}}"' if any(shlex.quote(v) != v for v in vals) else f"{{{name}}}"


def units_of(f: dict) -> tuple[list[str], dict[str, list[str]]]:
  """(the codes, {tab of a job script: its codes}) of a form: a code's builds that run alone, a run group (group:N)."""
  codes = [str(c) for c in f.get("codes") or [f.get("code", "")] if str(c)]
  vo = f.get("variants_of") if isinstance(f.get("variants_of"), dict) else {}
  vs = {c: [str(v) for v in (vo.get(c) or (f.get("variants") if c == codes[0] else None) or ["default"])] for c in codes}
  groups = [[str(x) for x in (g.get("builds") if isinstance(g, dict) else g) or []] for g in f.get("run_groups") or []]
  grouped = {x for g in groups for x in g}
  tabs = {c: [c] for c in codes if any(build_id(c, v) not in grouped for v in vs[c])}
  tabs.update({f"group:{k + 1}": list(dict.fromkeys(x.split(":")[0] for x in g)) for k, g in enumerate(groups)})
  return codes, tabs


def convert(f: dict, strip_args=True) -> tuple[dict, list[dict]]:
  """A study's form in the form of now: [[use]] (uses), build_target(s) and {args} of before each where it goes (the
  same runs and builds: an environment variable alone outdates them). The new form (uses [], build_target ""), and what
  went where: [{what, to, tab, outdates}]. strip_args: {args} without flags taken out (a study opened; not what a page sends)."""
  f = copy.deepcopy(f)
  uses = [u for u in f.get("uses") or [] if isinstance(u, dict) and str(u.get("value") or "").strip()]
  codes, tabs = units_of(f)
  out, build = [], {c: dict(form_build(), **x) for c, x in (f.get("build") or {}).items() if isinstance(x, dict)}
  f["build"] = build
  t = lambda u, k: str(u.get(k) or "").strip()  # noqa: E731
  # at compile time: [build] of each code (as Study.read_uses), the patches' values
  kinds, into = {}, {}
  for u in uses:
    kind, n, c = t(u, "as") or "flag", t(u, "value"), t(u, "code") or codes[0]
    ph, text = "{" + n + "}", t(u, "text") or USE_DEFAULT_TEXT.get(t(u, "as") or "flag", "").replace("{name}", n)
    if kind == "patch":
      into.setdefault(n, set()).update(str(x).strip() for x in u.get("patches") or [])
      out.append({"what": n, "to": f"Build: filled only into the patch{'es' if len(into[n]) > 1 else ''} of {', '.join(sorted(into[n]))}", "tab": "build"})
      continue
    if kind not in COMPILE_USES:
      continue
    b, who = build.setdefault(c, form_build()), f" ({c})" if len(codes) > 1 else ""
    if kind == "branch":
      b["ref"] = text.replace("{}", ph)
      out.append({"what": n, "to": f"Build: Source {b['ref']}{who}", "tab": "build"})
      continue
    kinds.setdefault(c, []).append(USE_KIND[kind])
    if kind == "template":
      b["markers"].append({"file": t(u, "file"), "marker": text, "text": ph})
      out.append({"what": n, "to": f"Build: marker {text} in {t(u, 'file')} → {ph}{who}", "tab": "build"})
    elif kind == "script":
      names = list(dict.fromkeys(str(x).strip() for x in u.get("values") or [] if str(x).strip())) or [n]
      repo = t(u, "src") == "repo" or (bool(t(u, "file")) and u.get("src") is None)
      text = str(u.get("text") or "") if not repo else (t(u, "text") or "{}").replace("{}", "{" + names[0] + "}")
      b["scripts"].append({"src": "repo" if repo else "here", "lang": t(u, "lang") or ("python" if repo and t(u, "file").endswith(".py") else "shell"),
                           "file": t(u, "file") if repo else "", "args": text if repo else "", "text": "" if repo else text, "values": names})
      what = f"{t(u, 'file')} {text}" if repo else "on the source"
      out.append({"what": ", ".join(names), "to": f"Build: script {what}{who}", "tab": "build"})
    else:
      b[f"{kind}_args"].append(text.replace("{}", ph))
      out.append({"what": n, "to": f"Build: {'CMake' if kind == 'cmake' else 'make'} argument {b[f'{kind}_args'][-1]}{who}", "tab": "build"})
  for c, ks in kinds.items():  # (written in another order than build's own: kept, so the builds stay the same)
    if ks != sorted(ks, key=BUILD_ORDER.index):
      build[c]["order"] = ks
  for x in f.get("patches") or [] if into else ():  # (the names in its lines not filled into it: values = the others)
    names = patch_names(str(x.get("diff") or ""))
    off = {n for n in names if n in into and str(x.get("file") or "").removeprefix("./") not in into[n]}
    if off:
      x["values"] = [n for n in names if n not in off]
  bts = f.get("build_targets") if isinstance(f.get("build_targets"), dict) else {}
  for c in codes:  # (the targets built: [build] target)
    ts = " ".join(split_targets(str((bts.get(c) if len(codes) > 1 else f.get("build_target")) or "")) or [])
    if ts and ts != build.get(c, {}).get("target"):
      build.setdefault(c, form_build())["target"] = ts
      out.append({"what": "build target", "to": f"Build: Build target {ts}{f' ({c})' if len(codes) > 1 else ''}", "tab": "build"})
  f["uses"], f["build_target"] = [], ""
  f.pop("build_targets", None)
  # at run time: the flags where {args} was, an export in the job scripts, a line of an input file
  out += convert_args(f, uses, codes, tabs, strip_args)
  out += convert_env(f, [u for u in uses if t(u, "as") == "env"], codes, tabs)
  out += convert_lines(f, [u for u in uses if t(u, "as") == "file"], codes)
  return f, out


def flags_text(uses: list, codes) -> str:
  """{args} of runs of these codes: the flags' texts joined by a space, {} their value's placeholder."""
  t = lambda u, k: str(u.get(k) or "").strip()  # noqa: E731
  return " ".join((t(u, "text") or "--{name} {}".replace("{name}", t(u, "value"))).replace("{}", "{" + t(u, "value") + "}")
                  for u in uses if (t(u, "as") or "flag") == "flag" and (t(u, "code") or None) in (None, *codes))


def put_args(text: str, uses: list, codes: list, outside: str | None) -> tuple[str, bool]:
  """A job script with {args} filled in: in a # shipyard: for CODE block that code's flags, elsewhere outside (None: they
  differ by code, left). (the text, whether one is left)."""
  lines, stack, left = text.split("\n"), [], False
  for i, line in enumerate(lines):
    m = BLOCK_FOR.match(line)
    if m:
      stack.append([x for x in re.split(r"[,\s]+", m[1]) if x in codes])
      continue
    if BLOCK_END.match(line):
      stack = stack[:-1]
      continue
    if not ARGS.search(line):
      continue
    c = next((x[0] for x in reversed(stack) if len(x) == 1), None)
    t = flags_text(uses, [c]) if c else outside
    if t is None:
      left = True
    else:
      lines[i] = ARGS.sub(lambda _: t, line)
  return "\n".join(lines), left


def convert_args(f: dict, uses: list, codes: list, tabs: dict, strip_args: bool) -> list[dict]:
  """{args} in the job scripts and profilers' commands: the flags of the runs there (none: taken out, if strip_args).
  One job script for several codes that differ in their flags, {args} outside their blocks: a job script per code."""
  flags = [u for u in uses if str(u.get("as") or "flag").strip() == "flag"]
  if not flags and not strip_args:
    return []
  per = {k: flags_text(flags, cs) for k, cs in tabs.items()}
  common = next(iter(per.values())) if len(set(per.values())) == 1 else None
  scripts = f.get("scripts") if isinstance(f.get("scripts"), dict) and len(tabs) > 1 and not f.get("one_script") else None
  had = [k for k, x in [("script", f.get("script")), *((k, x) for k, x in (scripts or {}).items()), *((j, j.get("script")) for j in f.get("jobs") or [])]
         if isinstance(x, str) and ARGS.search(x)]
  if scripts is None and len(tabs) > 1 and isinstance(f.get("script"), str) and put_args(f["script"], flags, codes, common)[1]:
    f["one_script"], f["scripts"] = False, {k: f["script"] for k in tabs}  # (its codes' flags differ: a job script each)
    scripts = f["scripts"]
  left = []
  if scripts is not None:
    for k in scripts:
      scripts[k], bad = put_args(str(scripts[k] or ""), flags, codes, per.get(k, common))
      left += [f"the job script of {k}"] if bad else []
    f["script"] = scripts.get(next(iter(tabs), ""), f.get("script"))
  elif isinstance(f.get("script"), str):
    f["script"], bad = put_args(f["script"], flags, codes, per.get(next(iter(tabs), ""), common) if len(tabs) == 1 else common)
  for n, j in enumerate(f.get("jobs") or [], 2):
    j["script"], bad = put_args(str(j.get("script") or ""), flags, codes, common)
    left += [f"job script {n}"] if bad else []
  for n, pr in enumerate([f.get("profile"), *(j.get("profile") for j in f.get("jobs") or [])]):
    if isinstance(pr, dict) and isinstance(pr.get("command"), str) and ARGS.search(pr["command"]):
      pr["command"], bad = put_args(pr["command"], flags, codes, common)
      left += [f"the profiler's command{f' of job script {n + 1}' if n else ''}"] if bad else []
  if not had and not left:
    return []
  if not flags:
    return [{"what": "{args}", "to": "taken out of the job script (it was empty: no value was used as a flag)", "tab": "script"}]
  where = "job scripts" if len(had) > 1 or scripts is not None and len(tabs) > 1 else "job script"
  each = "; ".join(f"{c}: {flags_text(flags, [c]) or 'none'}" for c in codes)
  of = lambda u: f" for {str(u['code']).strip()}" if str(u.get("code") or "").strip() and len(codes) > 1 else ""  # noqa: E731
  return [{"what": str(u.get("value")).strip(), "to": f"{flags_text([u], codes)}{of(u)} in the {where}, where {{args}} was", "tab": "script"} for u in flags] + [
    {"what": "{args}", "to": f"not in {w}: its codes' flags differ; write them there yourself ({each})", "tab": "script", "left": True} for w in left]


def args_left(f: dict, old: dict):
  """A form whose job script still has {args} where the study (old) used values as flags: refused, at that job script,
  with the flags to write there."""
  flags = [u for u in old.get("use") or [] if isinstance(u, dict) and (u.get("as") or "flag") == "flag"]
  if not flags:
    return
  rows = [{"value": u.get("value"), "as": "flag", "text": u.get("text") or "", "code": u.get("code") or ""} for u in flags]
  codes, tabs = units_of(f)
  scripts = f.get("scripts") if isinstance(f.get("scripts"), dict) and len(tabs) > 1 and not f.get("one_script") else {}
  for path, text, cs in [*((["scripts", k], x, tabs.get(k, codes)) for k, x in scripts.items()), (["script"], f.get("script"), codes),
                         *((["jobs", n, "script"], j.get("script"), codes) for n, j in enumerate(f.get("jobs") or []))]:
    if isinstance(text, str) and ARGS.search(text):
      each = "; ".join(f"{c}: {flags_text(rows, [c]) or 'none'}" for c in cs) if len(cs) > 1 else flags_text(rows, cs)
      raise FieldError(f"the job script: {{args}} is no longer filled with the values used as flags: write them there ({each})", path, "script")


def env_at(text: str) -> int:
  """Where an export goes in a job script: after its #SBATCH lines and its {env} line (the line's index)."""
  lines = text.split("\n")
  at = script_header_end(lines)
  env = next((i for i, x in enumerate(lines) if re.search(r"(?<![{$])\{env\}", x)), None)
  return env + 1 if env is not None and env >= at else at


def convert_env(f: dict, uses: list, codes: list, tabs: dict) -> list[dict]:
  """Values used as environment variables: export NAME={NAME} in each job script whose runs had it (of one code in a
  job script of several: in that code's block). The line moves from the runs' environment into the job script: outdated."""
  if not uses:
    return []
  scripts = f.get("scripts") if isinstance(f.get("scripts"), dict) and len(tabs) > 1 and not f.get("one_script") else None

  def put(text, cs, shared):
    lines = []
    for u in uses:
      c, n = str(u.get("code") or "").strip(), str(u.get("value")).strip()
      if c and c not in cs:
        continue
      line = f"export {str(u.get('text') or '').strip() or n}={shell_value(n, f)}"
      lines += [f"# shipyard: for {c}", line, "# shipyard: end"] if c and shared else [line]
    if not lines:
      return text
    ls = str(text or "").split("\n")
    i = env_at(str(text or ""))
    return "\n".join(ls[:i] + lines + ls[i:])
  if scripts is not None:
    for k in scripts:
      scripts[k] = put(scripts[k], tabs.get(k, codes), False)
    f["script"] = scripts.get(next(iter(tabs), ""), f.get("script"))
  else:
    f["script"] = put(f.get("script") or "", codes, len(tabs) > 1)
  for j in f.get("jobs") or []:
    j["script"] = put(j.get("script") or "", codes, len(codes) > 1)
  return [{"what": str(u.get("value")).strip(), "to": f"export {str(u.get('text') or '').strip() or str(u.get('value')).strip()}={{{str(u.get('value')).strip()}}} "
           "in the job script: its runs become outdated (the variable moves from their environment into the job script; Accept as current takes them)",
           "tab": "script", "outdates": True} for u in uses]


def convert_lines(f: dict, uses: list, codes: list) -> list[dict]:
  """Values used as a line of an input file: the line with its placeholder in the file (the lines that begin as it does,
  else at its end; no such file: a new one). A file written as it is: filled in from now, its braces doubled."""
  out = []
  files = f["files"] = [dict(x) for x in f.get("files") or [] if isinstance(x, dict)]
  for u in uses:
    n, name, c = str(u.get("value")).strip(), str(u.get("file") or "").strip(), str(u.get("code") or "").strip()
    text = str(u.get("text") or "").strip() or f"{n} = {{}}"
    start, line = (text.split("{}")[0].strip() if "{}" in text else ""), text.replace("{}", "{" + n + "}")
    mine = [x for x in files if str(x.get("name") or "").strip() == name]
    if c and len(codes) > 1 and any(not x.get("code") for x in mine):  # (one file of all codes, a line of one code's: a file each)
      at = files.index(next(x for x in mine if not x.get("code")))
      files[at:at + 1] = [dict(files[at], code=k, source="") for k in codes]
      mine = [x for x in files if str(x.get("name") or "").strip() == name]
    mine = [x for x in mine if not c or x.get("code") in (c, None, "")]
    if not mine:
      files.append({"name": name, "source": "", "text": "", "fill": True, **({"code": c} if c and len(codes) > 1 else {})})
      mine = [files[-1]]
    outdates = False
    for x in mine:
      if x.get("fill") is False:  # (as it is so far: its placeholders written as they are)
        was = str(x.get("text") or "")
        x["text"] = ANY_PH.sub(lambda m: "{" + m[0] + "}", was)
        outdates = outdates or unescaped(x["text"]) != was
        x["fill"] = True
      x["text"] = set_lines(str(x.get("text") or ""), [(start, line)])
    out.append({"what": n, "to": f"{line} in the input file {name}", "tab": "files", **({"outdates": True} if outdates else {})})
  return out
