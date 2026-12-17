"""Studies of before: [[use]] (how a value got into the runs) is still read. Its compile-time rows become the study's
[build] (the same recipe), as patch the values of its [[patch]]; its run-time rows (a flag in {args}, an environment
variable, a line of an input file) stay the study's run_uses."""

from __future__ import annotations
import shlex
from pathlib import Path

from ..params import value_text
from .keys import RUNTIME_USES, COMPILE_USES, USE_KEYS, USE_DEFAULT_TEXT, ENV_NAME, RESERVED_FILES, BUILD_ORDER
from .build import empty_build
from .patches import patch_names
from .script import ph_names

USE_KIND = {"template": "marker", "script": "script", "cmake": "cmake", "make": "make"}  # (a [[use]] as: its kind of [build])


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
    for k, what in (("args", "the flags of the values used as flags"), ("profile", "the profiler")):
      if k in names:
        raise ValueError(f"{self.name}: {k}: {{{k}}} is {what} (rename the value)")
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
