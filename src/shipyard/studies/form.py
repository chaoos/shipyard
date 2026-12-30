"""study.toml to the page's form and back."""

from __future__ import annotations
import re
from pathlib import Path

from ..common import FieldError
from ..config import as_lines
from .keys import STD_FILES, EXTRACT_FILES, COMBINE, profile_command, SCALING_KINDS, SHARED_SCOPES, ANY_PH, PROFILE_RUNS
from .values import zip_groups, list_text, has_range, axis_values, values_text, parse_list, counts_of, grid_parts, number
from .exprs import check_calc, computed_order
from .patches import source_path, patch_file
from .plots import SHOW_REPEATS, plot_form, plots_from_form
from .by import by_names
from .envs import build_id
from .extract import glob_re, path_matches, where_text
from .old import convert, args_left
from .never import never_rows
from .stepform import steps_form, steps_from_form


def derive_from_form(rows: list) -> list[dict]:
  """The [[derive]] tables of the form's derived columns (empty rows left out)."""
  out = []
  for x in rows or []:
    if not isinstance(x, dict):
      continue
    n, e = str(x.get("name") or "").strip(), str(x.get("expr") or "").strip()
    if not n and not e:
      continue
    if not n or not e:
      raise ValueError(f"derived column {n or e!r}: " + ("an expression (e.g. flops / elapsed / 1e9)" if n else "a name"))
    unit, show, code, step = (str(x.get(k) or "").strip() for k in ("unit", "show", "code", "step"))
    out.append({"name": n, "expr": e, **({"unit": unit} if unit else {}), **({"show": show} if show and show != unit else {}),
                **({"code": code} if code else {}), **({"step": step} if step else {})})
  return out


# --- The page's form of a study (study.toml and its files are what it writes) ----------------------------

STUDY_ORDER = ["name", "title", "description", "code", "variant", "targets", "commit", "repeats", "warmup", "scheduler", "tasks", "setup", "job_time", "core_dumps", "sbatch", "script", "run_groups", "collect",
               "hooks", "results", "keep", "combine", "only", "show_repeats", "one_run", "array_limit"]
TOML_TABLES = {"scaling", "axes", "zip", "computed", "about", "profile", "shared", "job", "step", "machine", "build", "patch", "files", "output",
               "extract", "derive", "plot", "never"}  # (what study_toml writes as tables)
SCRIPT_FILE = "job.sbatch"  # (the job script, in the study's directory)


def split_words(x) -> list[str]:
  """The words of a text ("a b", "a, b") or list, each once."""
  return list(dict.fromkeys(y for y in (re.split(r"[,\s]+", x) if isinstance(x, str) else [str(z) for z in x or []]) if y))


def build_form(data: dict, codes: list[str]) -> dict:
  """The form of [build] (several codes: [build.CODE]): {code: {ref, markers, scripts, cmake_args, make_args, target (its
  text), order}} of the codes it has a table of."""
  b = data.get("build") if isinstance(data.get("build"), dict) else {}
  raw = ({c: b[c] for c in codes if isinstance(b.get(c), dict)} if isinstance(data.get("code"), list) and len(data["code"]) > 1
         else {codes[0]: b} if b else {})
  rows = lambda x, k: [r for r in x.get(k) or [] if isinstance(r, dict)]  # noqa: E731
  args = lambda x, k: [str(a) for a in ([x[k]] if isinstance(x.get(k), str) else x.get(k) or [])]  # noqa: E731
  return {c: {"ref": str(x.get("ref") or ""),
              "markers": [{"file": str(m.get("file", "")), "marker": str(m.get("marker", "")), "text": str(m.get("text", ""))} for m in rows(x, "marker")],
              "scripts": [{"src": "repo" if r.get("file") else "here", "lang": str(r.get("lang") or ("python" if str(r.get("file", "")).endswith(".py") else "shell")),
                           "text": str(r.get("text") or ""), "file": str(r.get("file") or ""), "args": str(r.get("args") or ""),
                           "values": [str(v) for v in ([r["values"]] if isinstance(r.get("values"), str) else r.get("values") or [])]} for r in rows(x, "script")],
              "cmake_args": args(x, "cmake_args"), "make_args": args(x, "make_args"), "target": " ".join(split_words(x.get("target"))),
              **({"order": [str(k) for k in x["order"]]} if isinstance(x.get("order"), list) and x["order"] else {})} for c, x in raw.items()}


def build_from_form(f: dict, old: dict, codes: list[str]) -> dict:
  """{code: its [build] table} of the form's build (a form without it, of a page of before: study.toml's, as it is)."""
  if isinstance(f.get("build"), dict):
    form = f["build"]
  else:
    form = build_form(old, [str(c) for c in old["code"]] if isinstance(old.get("code"), list) else codes)
  out = {}
  for c in codes:
    x = form.get(c) if isinstance(form.get(c), dict) else {}
    t = lambda k, src=x: str(src.get(k) or "").strip()  # noqa: E731
    at = ["build", c]
    item = {"ref": t("ref")} if t("ref") else {}
    for k in ("cmake_args", "make_args"):
      xs = [str(a).strip() for a in x.get(k) or [] if str(a).strip()]
      if xs:
        item[k] = xs
    ts = split_words(x.get("target") or "")
    if ts:
      item["target"] = ts
    if x.get("order"):
      item["order"] = list(x["order"])
    markers = []
    for i, m in enumerate(x.get("markers") or []):
      if not any(t(k, m) for k in ("file", "marker", "text")):
        continue
      for k, what in (("file", "the file of the source it is in (e.g. include/config.h.in)"), ("marker", "the marker the file has (e.g. @BLOCK@)")):
        if not t(k, m):
          raise FieldError(f"marker in a file: {what}", [*at, "markers", i, k], "build")
      markers.append({"file": t("file", m), "marker": t("marker", m), "text": str(m.get("text") or "").strip()})
    if markers:
      item["marker"] = markers
    scripts = []
    for i, r in enumerate(x.get("scripts") or []):
      repo, vals = t("src", r) == "repo", list(dict.fromkeys(str(v).strip() for v in r.get("values") or [] if str(v).strip()))
      text = str(r.get("text") or "").replace("\r\n", "\n")
      if not (t("file", r) if repo else text.strip()):
        if vals or t("args", r):
          raise FieldError("a script on the source: " + ("its path in the code's repository (e.g. tools/set_size.py)" if repo else "its text"),
                           [*at, "scripts", i, "file" if repo else "text"], "build")
        continue
      lang = t("lang", r) or ("python" if repo and t("file", r).endswith(".py") else "shell")
      row = {"file": t("file", r), **({"args": t("args", r)} if t("args", r) else {})} if repo else {"text": text}
      scripts.append(({"lang": lang} if lang != ("python" if repo and t("file", r).endswith(".py") else "shell") else {}) | row | ({"values": vals} if vals else {}))
    if scripts:
      item["script"] = scripts
    out[c] = item
  return {c: x for c, x in out.items() if x}


def study_to_form(data: dict, d: Path) -> dict:
  """The form of a study (its study.toml's data, its directory: the texts of its job script, files and hooks).
  A study written before the job script gets one made of its resources, run settings and command."""
  def read(rel):
    try:
      return (d / rel).read_text()
    except OSError:
      return ""
  codes = [str(c) for c in data["code"]] if isinstance(data.get("code"), list) else [str(data.get("code", ""))]
  variants = data.get("variant", "default")
  vo = {c: variants.get(c, "default") for c in codes} if isinstance(variants, dict) else {codes[0]: variants}
  variants_of = {c: [str(x) for x in v] if isinstance(v, list) else [str(v)] for c, v in vo.items()}
  for c in codes:
    variants_of.setdefault(c, ["default"])
  sd = data.get("script")
  # the run groups (run_groups; one_run = ["code"] of before: all): [{builds: [CODE:VARIANT]}], and the job
  # scripts: one per code (its builds that run alone) and per group (group:N), or one for all
  ids = [build_id(c, v) for c in codes for v in variants_of[c]]
  tg = data.get("run_groups") or ([ids] if "code" in (data.get("one_run") or []) else [])
  together, tg_files = [], []
  for g in tg if isinstance(tg, list) else []:
    xs = g.get("builds", []) if isinstance(g, dict) else g
    xs = [x if ":" in str(x) else build_id(str(x), variants_of.get(str(x), ["default"])[0]) for x in xs if isinstance(x, str)]
    together.append({"builds": xs})
    tg_files.append(g.get("script") if isinstance(g, dict) else None)
  grouped = {x for g in together for x in g["builds"]}
  solo = [c for c in codes if any(build_id(c, v) not in grouped for v in variants_of[c])]
  tabs = solo + [f"group:{k + 1}" for k in range(len(together))]
  shared = read(sd) if isinstance(sd, str) and sd else ""
  scripts = None
  one = len(tabs) > 1 and not isinstance(sd, dict) and not any(tg_files)  # (one job script for all runs: each code's lines in its block)
  if len(tabs) > 1 and not one:
    scripts = {c: (read(sd[c]) if sd.get(c) else "") if isinstance(sd, dict) else shared for c in solo}
    scripts.update({f"group:{k + 1}": read(tg_files[k]) if tg_files[k] else shared for k in range(len(together))})
  of = lambda x: {"code": str(x["code"])} if x.get("code") else {}  # noqa: E731  (a row of one code: a study of several)
  sc = data.get("scaling") or {}
  files = [{"name": f.get("name", ""), "source": f.get("source", ""), "text": read(f.get("source", "")),
             "fill": f.get("fill", True) is not False, **of(f), **({"step": str(f["step"])} if f.get("step") else {})} for f in data.get("files", [])]
  outputs = [{"name": str(o.get("name") or o.get("path", "")), "path": str(o.get("path", "")), "about": str(o.get("about", "")),
              **({"when": str(o["when"])} if o.get("when") else {})} for o in data.get("output", [])]
  known = set(STD_FILES) | {o["name"] for o in outputs}
  pats = [(glob_re(re.sub(r"\{[^{}]*\}", "*", o["path"])), o["path"]) for o in outputs]
  captured = lambda p: any(path_matches(rx, p, pat) for rx, pat in pats)  # noqa: E731  (a file an output's path captures)
  # (written before output files: collect, and a whole file taken: outputs. A file a value reads is copied back
  # anyway: not made an output (it came back each time it was removed); the Output tab names it: read_files)
  for p in list(data.get("collect", [])) + [e.get("file", "") for e in data.get("extract", []) if e.get("how") == "file"]:
    if p and p not in known and p not in {o["path"] for o in outputs} and not captured(p):
      outputs.append({"name": p, "path": p, "about": ""})
      known.add(p)
  read_files = {}
  for e in data.get("extract", []):
    p = str(e.get("file") or "stdout")
    if p not in known and p not in {o["path"] for o in outputs} and not captured(p):
      read_files.setdefault(p, []).append(str(e.get("name", "")))
  whole = [e for e in data.get("extract", []) if e.get("how") == "file"]  # (before: the whole file taken: now kept)
  keep = set(data.get("keep", list(STD_FILES) + [o["name"] for o in outputs]))
  by_path = {o["path"]: o["name"] for o in outputs}
  out_name = lambda p: p if p in known else by_path.get(p, p)  # noqa: E731  (a value's file stays as written, a path: not this)
  bt = data.get("build_target")  # (of before: [build] target, as convert puts it)
  targets = {c: " ".join(split_words(bt.get(c) if isinstance(bt, dict) else bt if c == codes[0] else "")) for c in codes}
  form = {
    "name": str(data.get("name", "")), "title": str(data.get("title", "")), "description": str(data.get("description", "")).strip(), "code": codes[0],
    "codes": codes, "variants_of": variants_of, "run_groups": together, "variants": variants_of[codes[0]], "targets": list(data.get("targets", [])),
    "commit": data.get("commit", "pin"), "repeats": str(data.get("repeats", 1)),
    "warmup": str(data.get("warmup", "") or ""),
    "shared": {"scope": str((data.get("shared") or {}).get("scope", "point")), "per_build": (data.get("shared") or {}).get("per_build", True) is not False},
    "build": build_form(data, codes),  # ([build], [build.CODE]: of the codes it has a table of)
    "build_target": targets.get(codes[0], ""),  # (of before: build_target)
    **({"build_targets": {c: x for c, x in targets.items() if x}} if len(codes) > 1 and targets else {}),
    "tasks": str(data.get("tasks", "")),
    "launcher": {"none": "shell"}.get(data.get("scheduler", ""), data.get("scheduler", "")),
    "outputs": [dict(o, keep=o["name"] in keep or any(out_name(e.get("file") or "stdout") == o["name"] for e in whole)) for o in outputs],
    "read_files": [{"path": p, "by": by} for p, by in read_files.items()],
    "keep_std": {k: k in keep or any((e.get("file") or "stdout") == k for e in whole) for k in STD_FILES},
    "results": str(data.get("results", "")).strip().removesuffix(".csv"),
    "array_limit": str(data.get("array_limit", "") or ""),
    "scaling": {"kind": sc.get("kind", ""), "over": sc.get("over", "nodes"), "counts": list_text(sc.get("counts", [])),
                "size": list_text(sc.get("size", []))},
    "axes": [{"name": k, "values": values_text(v), "zip": "", "about": str(data.get("about", {}).get(k, "")),
              "one_run": k in (data.get("one_run") or [])} for k, v in data.get("axes", {}).items()]
            + [{"name": k, "values": values_text(v), "zip": g or next(c for c in "ABCDEFGHIJ" if c not in zip_groups(data.get("zip", {}))),
                "about": str(data.get("about", {}).get(k, "")), "one_run": bool(set(vs) & set(data.get("one_run") or []))}
               for g, vs in zip_groups(data.get("zip", {})).items() for k, v in vs.items()],
    "computed": [{"name": str(k), "expr": str(v), "about": str(data.get("about", {}).get(k, ""))} for k, v in (data.get("computed") or {}).items()],
    "script": scripts[tabs[0]] if scripts else (read(tg_files[0]) if together and tg_files[0] else read(sd[tabs[0]]) if isinstance(sd, dict) and sd.get(tabs[0]) else shared),
    **({"scripts": scripts} if scripts else {}), **({"one_script": one} if len(tabs) > 1 else {}),
    "files": files,
    "profile": profile_form(data.get("profile")),
    "jobs": [{"machines": [str(m) for m in j.get("machines") or []], "script": read(j.get("script") or "") if j.get("script") else "",
              "tasks": str(j.get("tasks", "")), "profile": profile_form(j.get("profile"))} for j in data.get("job") or [] if isinstance(j, dict)],
    "uses": [{"value": str(u["value"][0] if isinstance(u.get("value"), list) and u["value"] else u.get("value", "")),
              "values": [str(x) for x in u["value"]] if isinstance(u.get("value"), list) else [str(u.get("value", ""))],
              "as": u.get("as", "flag"), "text": str(u.get("text", "")),
              "file": str(u.get("file", "")), "lang": u.get("lang", "python" if str(u.get("file", "")).endswith(".py") else "shell"),
              "src": "repo" if u.get("as") == "script" and u.get("file") else "here",
              "patches": [str(x) for x in u.get("patches") or []], **of(u)} for u in data.get("use", [])],
    "extract": [{"name": e.get("name", ""), "file": str(e.get("file", "")), "files": str(e.get("files", "all")), "how": e.get("how", "regex"),
                 "regex": e.get("regex", ""), "column": str(e.get("column", "")), "key": str(e.get("key", "")),
                 "type": e.get("type", "float"), "match": e.get("match", "last"), "group": str(e.get("group", "")),
                 "unit": str(e.get("unit", "")), "show": str(e.get("show", "")), "where": where_text(e.get("where")), "by": by_names(e), **of(e), "step": str(e.get("step") or "")}
                for e in data.get("extract", []) if e.get("how") != "file"],
    "derive": [{"name": str(x.get("name", "")), "expr": str(x.get("expr", "")), "unit": str(x.get("unit", "")), "show": str(x.get("show", "")),
                "code": str(x.get("code", "") or ""), "step": str(x.get("step") or "")} for x in data.get("derive", [])],
    "combine": str(data.get("combine", "") or ""),
    "plots": [plot_form(p) for p in data.get("plot", [])], "show_repeats": data.get("show_repeats", "repeats"),
    "only": " ".join(data.get("only", [])),
    "never": [{k: str(x.get(k) or "") for k in ("machine", "when", "why")} for x in data.get("never") or [] if isinstance(x, dict)],  # (points never run)
    "patches": [{"file": str(x.get("file", "")), "diff": read(x["diff"]) if x.get("diff") else "", **of(x),
                 **({"values": [str(v) for v in x["values"]]} if isinstance(x.get("values"), list) else {})} for x in data.get("patch", [])],
    "hooks": read(data["hooks"]) if data.get("hooks") else "", "hooks_file": data.get("hooks", ""),
  }
  if data.get("step"):  # (a study of data points: its step scripts, setup, job options, [[machine]])
    form.update(steps_form(data, read))
  form, form["converted"] = convert(form)  # ([[use]], build_target, {args} of before: where they go now; written on the next save)
  return form


def outputs_from_form(rows: list, old=()) -> list[dict]:
  """The [[output]] tables of the form's output files (a name only if it is not the path). A row without when (a page of
  before): the condition of old's output of its name, kept."""
  out, was = [], {str(o.get("name") or o.get("path") or ""): o.get("when") for o in old if isinstance(o, dict) and o.get("when")}
  for n, o in enumerate(rows):
    if not isinstance(o, dict):
      continue
    name, path, about = (str(o.get(k) or "").strip() for k in ("name", "path", "about"))
    if not path:
      if name or about:
        raise FieldError(f"output file {name or about!r}: its path in the run's directory (e.g. out/timings.json)",
                         ["outputs", n, "path"], "outputs")
      continue
    item = {"name": name} if name and name != path else {}
    item["path"] = path
    when = str(o["when"]).strip() if "when" in o else str(was.get(name or path) or "").strip()
    if when:
      item["when"] = when
    if about:
      item["about"] = about
    out.append(item)
  return out


def when_field(e: Exception, rows) -> Exception:
  """An error of the study of a form whose output file's condition is wrong (… output file NAME: when = …): a FieldError at
  its field (["outputs", i, "when"], i: the form's row of that name, else of that path); another: as it is."""
  m = re.search(r"(?:^|: )output file '?([^\s:']+)'?: when = ", str(e))
  if not m or getattr(e, "path", None) is not None:
    return e
  key = lambda o, k: str(o.get(k) or "").strip() if isinstance(o, dict) else ""  # noqa: E731
  rows = list(rows or [])
  i = next((i for k in ("name", "path") for i, o in enumerate(rows) if key(o, k) == m[1]), None)
  return e if i is None else FieldError(str(e), ["outputs", i, "when"], "outputs")


def step_field(e: Exception, rows) -> Exception:
  """An error of the study of a form whose step's condition is wrong (… step NAME: when = …): a FieldError at its field
  (["steps", i, "when"], i: the form's step of that name); another: as it is."""
  m = re.search(r"(?:^|: )step ([^\s:]+): when = ", str(e))
  if not m or getattr(e, "path", None) is not None:
    return e
  i = next((i for i, s in enumerate(rows or []) if isinstance(s, dict) and str(s.get("name") or "").strip() == m[1]), None)
  return e if i is None else FieldError(str(e), ["steps", i, "when"], "steps")


def never_field(e: Exception) -> Exception:
  """An error of the study of a form whose rule of points never run is wrong (… never run N: …): a FieldError at its field
  (["never", N - 1, "when"], tab What runs where); another: as it is."""
  m = re.search(r"(?:^|: )never run (\d+): (when)?", str(e))
  if not m or getattr(e, "path", None) is not None:
    return e
  return FieldError(str(e), ["never", int(m[1]) - 1, "when" if m[2] else "machine"], "where")


def extract_from_form(rows: list) -> list[dict]:
  """The [[extract]] tables of the form's values taken."""
  t = lambda k, src: str(src.get(k) or "").strip()  # noqa: E731
  ex = []
  for e in rows:
    if not isinstance(e, dict):
      continue
    how = t("how", e) or "regex"
    what = {"regex": "regex", "csv": "column", "json": "key", "file": None}.get(how, "regex")
    if not t("name", e) and what and not t(what, e):
      continue
    if not t("name", e) or (what and not t(what, e)):
      raise ValueError("each value taken needs a name" + (" and " + {"regex": "a pattern", "column": "a column", "key": "a key"}[what] if what else ""))
    item = {"name": t("name", e)}
    if t("file", e) and t("file", e) != "stdout":
      item["file"] = t("file", e)
    if how != "regex":
      item["how"] = how
    if what:
      item[what] = str(e.get("regex")) if what == "regex" else t(what, e)
    if what and t("type", e) and t("type", e) != "float":
      item["type"] = t("type", e)
    if what and t("match", e) and t("match", e) != "last":
      m = t("match", e).strip()
      if not (m in ("first", "all") or m.isdigit()):
        raise ValueError(f"{item['name']}: which one: first, last, all, or a number (from 0), not {m!r}")
      item["match"] = int(m) if m.isdigit() else m
    fs = str(e.get("files") if e.get("files") is not None else "").strip()  # (0: the first file; not empty)
    if fs and fs != "all":
      if fs not in EXTRACT_FILES and not fs.isdigit():
        raise ValueError(f"{item['name']}: which file: {', '.join(EXTRACT_FILES)} or a number (from 0), not {fs!r}")
      item["files"] = int(fs) if fs.isdigit() else fs
    if what and t("unit", e):
      item["unit"] = t("unit", e)
    if what and t("show", e) and t("show", e) != t("unit", e):  # (the unit in the results: default its unit)
      item["show"] = t("show", e)
    if what == "regex" and t("group", e):
      item["group"] = int(t("group", e)) if t("group", e).isdigit() else t("group", e)
    if how == "csv" and where_text(e.get("where")):
      item["where"] = where_text(e.get("where"))
    if how == "csv" and by_names(e):  # (the columns a result is for each value of)
      item["by"] = list(dict.fromkeys(n.strip() for n in by_names(e) if n.strip()))
    if t("code", e):
      item["code"] = t("code", e)
    if t("step", e):  # (of a study of data points: of one step script's rows)
      item["step"] = t("step", e)
    ex.append(item)
  both = lambda x, y, k: not x.get(k) or y.get(k) in (None, x[k])  # noqa: E731  (of the same runs: code, step)
  for k, x in enumerate(ex):  # (the same name of each code, each step: one column)
    if any(y["name"] == x["name"] and both(x, y, "code") and both(x, y, "step") for y in ex[:k]):
      raise ValueError(f"two values taken are called {x['name']}: each needs its own name (its column)")
  return ex


POST_KEYS = ("derive", "combine", "only", "extract", "plot", "show_repeats")  # (of study.toml: what Post-process and Plot write)


def post_data(f: dict) -> dict:
  """The keys of study.toml Post-process and Plot write (POST_KEYS, those set) of the page's form."""
  data, t = {}, lambda k: str(f.get(k) or "").strip()  # noqa: E731
  dv = derive_from_form(f.get("derive") or [])
  if dv:
    data["derive"] = dv
  if t("combine"):
    if t("combine") not in COMBINE:
      raise ValueError(f"repeats combined: {', '.join(COMBINE)}")
    data["combine"] = t("combine")
  only = str(f.get("only") or "").split()
  if only:
    data["only"] = only
  ex = extract_from_form(f.get("extract") or [])
  if ex:
    data["extract"] = ex
  plots = plots_from_form(f.get("plots") or [])
  if plots:
    data["plot"] = plots
  shown = str(f.get("show_repeats") or "repeats")
  if shown not in SHOW_REPEATS:
    raise ValueError(f"the runs shown: {', '.join(SHOW_REPEATS)}")
  if shown != "repeats":
    data["show_repeats"] = shown
  return data


def post_into(old: dict, f: dict) -> dict:
  """A study's data (study.toml read) with what Post-process and Plot write of the page's form instead of its own (a study
  of data points: the rest as it is; Settings writes it)."""
  out = {k: v for k, v in old.items() if k not in POST_KEYS}
  out.update(post_data(f))
  whole = [e for e in old.get("extract") or [] if isinstance(e, dict) and e.get("how") == "file"]  # (of before: as they are)
  if whole:
    out["extract"] = [*out.get("extract", []), *whole]
  return out


def study_from_form(f: dict, old: dict | None = None) -> tuple[dict, dict]:
  """(the data of study.toml, {file in the study's directory: text}) of the page's form; old: the data so far (its
  file names stay)."""
  old = old or {}
  codes0 = [str(c) for c in old["code"]] if isinstance(old.get("code"), list) else [str(f.get("code") or "")]
  if not isinstance(f.get("build"), dict):  # (a page of before: [build] as study.toml has it, with its build_target, which
    # such a page was sent empty: not shown there, so not cleared by it)
    bt = old.get("build_target")
    targets = {c: " ".join(split_words(bt.get(c) if isinstance(bt, dict) else bt if c == codes0[0] else "")) for c in codes0}
    f = {**f, "build": convert({"code": codes0[0], "codes": codes0, "build": build_form(old, codes0), "build_target": targets[codes0[0]],
                                "build_targets": targets})[0]["build"]}
  if f.get("uses") or f.get("build_target") or f.get("build_targets"):  # (a page of before: where they go now)
    f = convert(f, strip_args=False)[0]
  args_left(f, old)
  t = lambda k, src=f: str(src.get(k) or "").strip()  # noqa: E731
  data = {}
  if old.get("name"):  # (its id, if study.toml gives one: else its directory's name; it never changes)
    data["name"] = old["name"]
  if t("title"):
    data["title"] = t("title")
  if t("description"):
    data["description"] = t("description")
  codes = list(dict.fromkeys(str(c).strip() for c in f.get("codes") or [] if str(c).strip())) or [t("code")]
  multi = len(codes) > 1
  data["code"] = codes if multi else codes[0]
  vo = f.get("variants_of") if isinstance(f.get("variants_of"), dict) else {}
  vs_of = {c: [v for v in (vo.get(c) if c in vo else f.get("variants") if c == codes[0] else None) or [] if v] or ["default"] for c in codes}
  if multi:  # (a code's variants: { CODE = "variant" | [variants] }, the default ones left out)
    vd = {c: vs[0] if len(vs) == 1 else vs for c, vs in vs_of.items() if vs != ["default"]}
    if vd:
      data["variant"] = vd
  elif vs_of[codes[0]] != ["default"]:
    vs = vs_of[codes[0]]
    data["variant"] = vs[0] if len(vs) == 1 else vs
  data["targets"] = [x for x in f.get("targets") or [] if x]
  if t("commit") and t("commit") != "pin":
    data["commit"] = t("commit")
  if t("repeats"):
    if not t("repeats").isdigit() or int(t("repeats")) < 1:
      raise FieldError("repeats: a number (1 or more)", ["repeats"], "repeats")
    if int(t("repeats")) != 1:
      data["repeats"] = int(t("repeats"))
  if t("warmup") and t("warmup") != "0":
    reps = int(t("repeats")) if t("repeats").isdigit() else 1
    if not t("warmup").isdigit() or int(t("warmup")) >= reps:
      raise FieldError(f"warm-up repeats: a number below the repeats ({reps}): those run first, the others after them",
                       ["warmup"], "repeats")
    data["warmup"] = int(t("warmup"))
  sh = f.get("shared") if isinstance(f.get("shared"), dict) else {}
  shared = {}
  if str(sh.get("scope") or "point") != "point":
    if sh["scope"] not in SHARED_SCOPES:
      raise FieldError(f"shared directory: who shares it: {', '.join(SHARED_SCOPES)}", ["shared", "scope"], "repeats")
    shared["scope"] = sh["scope"]
  if sh.get("per_build", True) is False:
    shared["per_build"] = False
  if shared:
    data["shared"] = shared
  if t("tasks"):
    try:
      check_calc(ANY_PH.sub("1", t("tasks")), f"tasks per run{own_machines(f)}")  # (as the study checks it: placeholders and arithmetic)
    except ValueError as e:
      raise FieldError(str(e), ["tasks"], "job" if f.get("points") else "script") from None
    data["tasks"] = int(t("tasks")) if t("tasks").isdigit() else t("tasks")
  build = build_from_form(f, old, codes)
  if build:  # ([build.CODE] of each code that has changes)
    data["build"] = build if multi else build[codes[0]]
  if t("launcher"):  # (the page's launcher: slurm, shell; written as scheduler = slurm, none)
    data["scheduler"] = "none" if t("launcher") == "shell" else t("launcher")
  files = {}
  step_outs, step_kept = [], []
  if f.get("points"):  # (a study of data points: its step scripts, setup, job options, [[machine]])
    part, step_outs, step_kept = steps_from_form(f, codes, files)
    data.update(part)
  else:
    # the run groups (each two builds or more), and the job scripts: one per code with builds that run
    # alone and one per group (job.CODE.sbatch, job.groupN.sbatch), or one for all
    ids = [build_id(c, v) for c in codes for v in vs_of[c]]
    together, form_key = [], []  # (form_key: the form's tab of each group, group:N by its place in the form's list)
    for n, g in enumerate(f.get("run_groups") or [], 1):
      xs = [str(x) for x in (g.get("builds") if isinstance(g, dict) else g) or [] if str(x) in ids]
      if len(xs) == 1:
        continue  # (a group of one: it runs alone)
      if any(x in y for y in together for x in xs):
        raise FieldError(f"run groups: {', '.join(x for x in xs if any(x in y for y in together))} in two groups", ["run_groups"], "where")
      if xs:
        together.append(xs)
        form_key.append(f"group:{n}")
    if f.get("codes_one_run") and multi and not together:  # (the page of before: each run runs every code)
      together, form_key = [ids], ["group:1"]
    grouped = {x for g in together for x in g}
    solo = [c for c in codes if any(build_id(c, v) not in grouped for v in vs_of[c])]
    tabs = solo + form_key
    scripts = f.get("scripts") if isinstance(f.get("scripts"), dict) and len(tabs) > 1 and not f.get("one_script") else None
    if together and not scripts:
      data["run_groups"] = together
    if scripts:  # (a job script per code and per group: job.CODE.sbatch, job.groupN.sbatch)
      old_sc = old.get("script") if isinstance(old.get("script"), dict) else {}
      old_tg = [g.get("script") if isinstance(g, dict) else None for g in old.get("run_groups") or []]
      data["script"] = {}
      tg_rows = []
      for tab in tabs:
        text = str(scripts.get(tab) or "").replace("\r\n", "\n")
        k = form_key.index(tab) if tab in form_key else None
        what = f"run group {k + 1} ({' + '.join(together[k])})" if k is not None else tab
        if not text.strip():
          raise FieldError(f"the job script{own_machines(f)} of {what}: what each of its runs runs (e.g. {{launcher}} {{prefix}}/bin/program)",
                           ["scripts", tab], "script")
        if k is None:
          file = data["script"][tab] = old_sc.get(tab) or f"job.{tab}.sbatch"
        else:
          file = (old_tg[k] if k < len(old_tg) and old_tg[k] else None) or f"job.group{k + 1}.sbatch"
          tg_rows.append({"builds": together[k], "script": file})
        files[file] = text if text.endswith("\n") else text + "\n"
      if not data["script"]:
        del data["script"]
      if tg_rows:
        data["run_groups"] = tg_rows
    else:
      script = str((f.get("scripts") or {}).get(tabs[0]) if isinstance(f.get("scripts"), dict) and not f.get("one_script") and (f.get("scripts") or {}).get(tabs[0])
                   else f.get("script") or "").replace("\r\n", "\n")
      if not script.strip():
        raise FieldError(f"the job script{own_machines(f)}: what each run runs (e.g. {{launcher}} {{prefix}}/bin/program)", ["script"], "script")
      old_tg = [g.get("script") if isinstance(g, dict) else None for g in old.get("run_groups") or []]
      old_sc = old.get("script") if isinstance(old.get("script"), dict) else {}
      was = old_sc.get(tabs[0]) if not together else old_tg[0] if len(together) == 1 and old_tg and old_tg[0] else None
      data["script"] = old.get("script") if isinstance(old.get("script"), str) and old.get("script") else was or SCRIPT_FILE  # (one now: its file of before)
      files[data["script"]] = script if script.endswith("\n") else script + "\n"
    jobs = jobs_from_form(f.get("jobs") or [], old, files)  # (the job scripts of some machines)
    if jobs:
      data["job"] = jobs
  outputs = outputs_from_form(f.get("outputs") or [], old.get("output") or [])
  if outputs:
    data["output"] = outputs
  std = f.get("keep_std") or {}
  keep = [k for k in STD_FILES if std.get(k, True) is not False]
  keep += [(str(o.get("name") or "").strip() or str(o.get("path") or "").strip()) for o in f.get("outputs") or []
           if isinstance(o, dict) and str(o.get("path") or "").strip() and o.get("keep", True) is not False] + step_kept
  if set(keep) != set(STD_FILES) | {o.get("name", o["path"]) for o in outputs} | set(step_outs):
    data["keep"] = keep
  if t("collect"):  # (a form of before output files)
    for p in (x.strip() for x in re.split(r"[,\n]+", t("collect"))):
      if p and p not in [o["path"] for o in outputs]:
        outputs.append({"name": p, "path": p})
    data["output"] = outputs
  if t("results"):
    data["results"] = t("results")
  if t("array_limit"):
    if not t("array_limit").isdigit():
      raise FieldError("array limit: a number (empty: none)", ["array_limit"], "where")
    data["array_limit"] = int(t("array_limit"))
  sc = f.get("scaling") or {}
  if t("kind", sc) in SCALING_KINDS:
    over = t("over", sc) or "nodes"
    if not re.fullmatch(r"[A-Za-z_]\w*", over):
      raise FieldError(f"scaling: {over!r}: a name (letters, digits, _), e.g. nodes", ["scaling", "over"], "varies")
    try:
      counts, size = parse_list(sc.get("counts")), None
      if not counts:
        raise ValueError(f"scaling: how many {over} the runs have (e.g. 1, 2, 4, 8)")
      for c in counts:  # (as the study checks them: a whole number or a grid)
        counts_of(c, f"scaling: {over}")
    except ValueError as e:
      raise FieldError(str(e), ["scaling", "counts"], "varies") from None
    try:
      size = parse_list(sc.get("size"))
      if not size:
        raise ValueError("scaling: the problem size" + (" (of the whole problem)" if t("kind", sc) == "strong" else f" per one of {over}"))
      for x in size:
        [number(y, "scaling: size") for y in grid_parts(x, "scaling: size", "a number or a grid (256x256x256)")]
    except ValueError as e:
      raise FieldError(str(e), ["scaling", "size"], "varies") from None
    data["scaling"] = {"kind": t("kind", sc), "over": over, "counts": counts, "size": size}
  axes, zipped, about, one_run = {}, {}, {}, []
  first = {}  # (a value's row in the form: its marks)
  for i, a in enumerate(f.get("axes") or []):
    n = t("name", a)
    if not n:
      if t("values", a) or t("about", a):
        raise FieldError("values without a name", ["axes", i, "name"], "varies")
      continue
    if a.get("one_run") and not f.get("points"):  # (its values all in one run: one_run; a group of paired values: by any of its names)
      one_run.append(n)
    if t("about", a):
      about[n] = t("about", a)
    if not re.fullmatch(r"[A-Za-z_]\w*", n):
      raise FieldError(f"{n!r}: a name (letters, digits, _; not first a digit)", ["axes", i, "name"], "varies")
    if n in axes or n in zipped:
      raise FieldError(f"{n} twice", ["axes", i, "name"], "varies")
    first.setdefault(n, i)
    try:
      vals = parse_list(a.get("values"))
    except ValueError as e:
      raise FieldError(f"{n}: {e}", ["axes", i, "values"], "varies") from None
    if not vals:
      raise FieldError(f"{n}: its values", ["axes", i, "values"], "varies")
    if has_range(a.get("values")):  # (in study.toml as typed, 4:16:4; its values each time it is read)
      v = str(a["values"]).strip()
      vals = re.sub(r"\s*[,\n]+\s*", ", ", v).strip(", ") if re.search(r"[,\n]", v) else " ".join(v.split())
    g = a.get("zip")
    g = "A" if g is True else str(g or "").strip()  # (paired: the name of its group; true: the one group of old)
    if g and not re.fullmatch(r"[\w-]+", g):
      raise FieldError(f"{n}: paired in group {g!r}: a group's name is letters, digits, _ and -", ["axes", i, "zip"], "varies")
    if g:
      zipped.setdefault(g, {})[n] = vals
    else:
      axes[n] = vals
  for g, vs in zipped.items():
    if len({len(axis_values(v, k)) for k, v in vs.items()}) > 1:
      raise FieldError(f"the paired values{f' {g}' if len(zipped) > 1 else ''} go together: they need as many values each "
                       f"({', '.join(f'{k}: {len(axis_values(v, k))}' for k, v in vs.items())})", ["axes", first[list(vs)[-1]], "values"], "varies")
  computed = {}
  for i, c in enumerate(f.get("computed") or []):  # (computed values: NAME = expression, in the form's order)
    n, e = t("name", c), t("expr", c)
    if not n and not e:
      continue
    if not n:
      raise FieldError(f"computed value {e!r}: its name", ["computed", i, "name"], "varies")
    if n in computed or n in axes or any(n in g for g in zipped.values()):
      raise FieldError(f"{n} twice (a value and a computed value)", ["computed", i, "name"], "varies")
    if not e:
      raise FieldError(f"computed value {n}: its expression (e.g. nodes_grid * node_ranks)", ["computed", i, "expr"], "varies")
    computed[n] = e
    if t("about", c):
      about[n] = t("about", c)
  if computed:
    try:
      computed_order(computed, set(), "What varies")  # (names, expressions, no cycle)
    except ValueError as e:  # (the row of the computed value it names, if one)
      m = re.search(r"computed value ([^\s:=]+)", str(e))
      k = next((i for i, c in enumerate(f.get("computed") or []) if m and t("name", c) == m.group(1)), None)
      field = "name" if re.search(r": (a name|the name of)", str(e)) else "expr"
      raise FieldError(str(e), ["computed", k, field] if k is not None else ["computed"], "varies") from None
    data["computed"] = computed
  if about:
    data["about"] = about
  if axes:
    data["axes"] = axes
  if one_run:
    groups = {n: g for g, vs in zipped.items() for n in vs}
    data["one_run"] = [n for k, n in enumerate(one_run) if n not in groups or groups[n] not in {groups.get(m) for m in one_run[:k]}]
  if zipped:  # (one group: [zip] as before; several: [zip.A], [zip.B])
    data["zip"] = next(iter(zipped.values())) if len(zipped) == 1 else zipped
  rows, old_src = [], {x.get("name"): x.get("source") for x in old.get("files", [])} | dict(old.get("inputs", {}))
  for i, row in enumerate(f.get("files") or []):
    n = t("name", row)
    if not n:
      if t("text", row):
        raise FieldError("a file without a name", ["files", i, "name"], "files")
      continue
    if n.startswith(("/", "~")) or ".." in Path(n).parts:
      raise FieldError(f"file {n!r}: a name in the run's directory (e.g. input.txt)", ["files", i, "name"], "files")
    if any(r["name"] == n and r.get("code") in (None, t("code", row) or None) and r.get("step") in (None, t("step", row) or None) for r in rows):
      raise FieldError(f"file {n} twice", ["files", i, "name"], "files")
    src = t("source", row) or old_src.get(n) or f"files/{n}"
    if src in files:
      src = f"files/{t('code', row)}/{n}" if t("code", row) else f"files/{n}"
    item = {"name": n, "source": src}
    if t("code", row):
      item["code"] = t("code", row)
    if t("step", row):  # (a study of data points: the data points of one step script get it)
      item["step"] = t("step", row)
    if row.get("fill") is False:
      item["fill"] = False
    rows.append(item)
    files[src] = str(row.get("text") or "")
  if rows:
    data["files"] = rows
  pr = profile_from_form(f.get("profile") or {})
  if pr:
    data["profile"] = pr
  data.update(post_data(f))
  nv = never_rows(f["never"] if isinstance(f.get("never"), list) else old.get("never"))  # (a page of before: as they were)
  if nv:
    data["never"] = nv
  patches = []
  for i, x in enumerate(f.get("patches") or []):
    if not isinstance(x, dict) or not str(x.get("diff") or "").strip():
      continue
    src = source_path(x.get("file"), "patch")
    pc = str(x.get("code") or "").strip()
    if any(p["file"] == src and p.get("code", "") == pc for p in patches):
      raise FieldError(f"patch: {src} twice", ["patches", i], "patch")
    pf = patch_file(src, pc)
    was = next((p for p in old.get("patch") or [] if isinstance(p, dict) and str(p.get("file") or "").removeprefix("./") == src
                and str(p.get("code") or "") == pc), {})
    vals = x["values"] if isinstance(x.get("values"), list) else was.get("values")  # (a page that does not show them: as they were)
    patches.append({"file": src, "diff": pf} | ({"code": pc} if pc else {})
                   | ({"values": list(dict.fromkeys(str(v).strip() for v in vals if str(v).strip()))} if isinstance(vals, list) else {}))
    files[pf] = str(x["diff"]) if str(x["diff"]).endswith("\n") else str(x["diff"]) + "\n"
  if patches:
    data["patch"] = patches
  if str(f.get("hooks") or "").strip():
    src = t("hooks_file") or old.get("hooks") or "hooks.py"
    data["hooks"] = src
    files[src] = str(f["hooks"]).rstrip() + "\n"
  return data, files


def profile_form(d) -> dict:
  """[profile] (of the study, or of a job script's [job.profile]) as the form has it."""
  d = d if isinstance(d, dict) else {}
  return {"tool": d.get("tool", ""), "command": profile_command(d.get("tool", ""), d), "setup": "\n".join(as_lines(d.get("setup")))}


def profile_from_form(pr: dict) -> dict | None:
  """The form's profiler as [profile] (none: None); runs (of a page of before) is no longer: every run is profiled."""
  t = lambda k: str(pr.get(k) or "")  # noqa: E731
  if not t("tool"):
    return None
  item = {"tool": t("tool")}
  if t("command"):
    item["command"] = t("command").strip()
  setup = [x for x in t("setup").replace("\r\n", "\n").split("\n") if x.strip()]
  if setup:
    item["setup"] = setup
  return item


def runs_dropped(old: dict) -> list[str]:
  """The note of a profiler's runs (of before) in study.toml as saved (old), for its form: which never has it."""
  profiles = [old.get("profile"), *(j.get("profile") for j in old.get("job") or [] if isinstance(j, dict))]
  return [PROFILE_RUNS] if any(isinstance(p, dict) and "runs" in p for p in profiles) else []


def own_machines(f: dict) -> str:
  """' for MACHINES' of the form's own job script where others are of some machines (as Study.job_said), else ''."""
  theirs = {str(m).strip() for j in f.get("jobs") or [] for m in j.get("machines") or []}
  mine = [x for x in f.get("targets") or [] if x and x not in theirs and x.partition("%")[0] not in theirs]
  return f" for {', '.join(mine) or 'no machine'}" if f.get("jobs") else ""


def jobs_from_form(rows: list, old: dict, files: dict) -> list[dict]:
  """The form's job scripts of some machines as [[job]] (machines, script: a file of the study, tasks, profile), their
  texts into files: each the file it had (by its place), else job.MACHINE.sh."""
  was = [j.get("script") for j in old.get("job") or [] if isinstance(j, dict)]
  out = []
  for n, j in enumerate(rows):
    ms = [str(m).strip() for m in j.get("machines") or [] if str(m).strip()]
    text = str(j.get("script") or "").replace("\r\n", "\n")
    if not ms:
      raise FieldError(f"job script {n + 2}: tick the machines it is of (or remove it)", ["jobs", n, "machines"], "script")
    if not text.strip():
      raise FieldError(f"the job script for {', '.join(ms)}: what each run runs (e.g. {{launcher}} {{prefix}}/bin/program)",
                       ["jobs", n, "script"], "script")
    file = was[n] if n < len(was) and isinstance(was[n], str) and was[n] else None
    if not file or file in files:
      base = "job." + re.sub(r"[^\w.-]+", "_", ms[0]) + ".sh"
      file, i = base, 2
      while file in files:
        file, i = base.replace(".sh", f".{i}.sh"), i + 1
    files[file] = text if text.endswith("\n") else text + "\n"
    item = {"machines": ms, "script": file}
    if str(j.get("tasks") or "").strip():
      item["tasks"] = str(j["tasks"]).strip()
    pr = profile_from_form(j.get("profile") or {})
    if pr:
      item["profile"] = pr
    out.append(item)
  return out


def study_toml(data: dict) -> str:
  from ..forms import toml_key, toml_value
  lines = [f"{toml_key(k)} = {toml_value(data[k], multiline=True)}" for k in STUDY_ORDER if k in data]
  lines += [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in data.items()  # (of before, kept: build_target …)
            if k not in STUDY_ORDER and k not in TOML_TABLES and not isinstance(v, dict) and not (isinstance(v, list) and v and all(isinstance(x, dict) for x in v))]
  for t in ("scaling", "axes", "zip", "computed", "about", "profile", "shared") + tuple(k for k, v in data.items() if k not in TOML_TABLES and k not in STUDY_ORDER and isinstance(v, dict)):
    if data.get(t):
      plain = {k: v for k, v in data[t].items() if not (t == "zip" and isinstance(v, dict))}
      if plain:
        lines += ["", f"[{t}]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in plain.items()]
      for g, vs in data[t].items() if t == "zip" else ():  # ([zip.A]: a group of paired values)
        if isinstance(vs, dict):
          lines += ["", f"[zip.{toml_key(g)}]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in vs.items()]
  for j in data.get("job") or []:  # (the job scripts of some machines: [[job]], its profiler [job.profile])
    lines += ["", "[[job]]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in j.items() if k != "profile"]
    if j.get("profile"):
      lines += ["", "[job.profile]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in j["profile"].items()]
  for st in data.get("step") or []:  # (a study of data points: its step scripts, their outputs and versions; [[machine]])
    lines += ["", "[[step]]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in st.items() if k not in ("output", "machines")]
    for k in ("output", "machines"):
      for e in st.get(k) or []:
        lines += ["", f"[[step.{k}]]"] + [f"{toml_key(a)} = {toml_value(v, multiline=True)}" for a, v in e.items()]
  for m in data.get("machine") or []:
    lines += ["", "[[machine]]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in m.items() if k != "profile"]
    if m.get("profile"):
      lines += ["", "[machine.profile]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in m["profile"].items()]
  b = data.get("build") or {}
  for c, x in (b.items() if isinstance(data.get("code"), list) else [(None, b)] if b else []):  # ([build], [build.CODE])
    head = "build" + (f".{toml_key(c)}" if c is not None else "")
    plain = {k: v for k, v in x.items() if k not in ("marker", "script")}
    if plain or not any(x.get(k) for k in ("marker", "script")):
      lines += ["", f"[{head}]"] + [f"{toml_key(k)} = {toml_value(v, multiline=True)}" for k, v in plain.items()]
    for k in ("marker", "script"):
      for e in x.get(k) or []:
        lines += ["", f"[[{head}.{k}]]"] + [f"{toml_key(a)} = {toml_value(v, multiline=True)}" for a, v in e.items()]
  for t in ("patch", "files", "output", "extract", "derive", "plot", "never") + tuple(k for k, v in data.items() if k not in TOML_TABLES and k not in STUDY_ORDER
                                                                                 and isinstance(v, list) and v and all(isinstance(x, dict) for x in v)):
    for e in data.get(t, []):
      subs = {k: v for k, v in e.items() if t == "plot" and k == "functions" and isinstance(v, list) and all(isinstance(x, dict) for x in v)}
      lines += ["", f"[[{t}]]"] + [f"{toml_key(k)} = {toml_value(v)}" for k, v in e.items() if k not in subs]
      for k, v in subs.items():  # (a plot's functions: [[plot.functions]], each a table)
        for x in v:
          lines += ["", f"[[{t}.{k}]]"] + [f"{toml_key(a)} = {toml_value(b)}" for a, b in x.items()]
  return "\n".join(lines) + "\n"
