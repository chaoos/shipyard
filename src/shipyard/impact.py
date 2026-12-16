"""What saving a machine changes besides its file."""

from __future__ import annotations
import copy
import difflib
import json
import re
import shutil
import tomllib
from pathlib import Path

from .config import Config, run_table
from .forms import entity_toml
from .names import base_of
from .studies import study_files


def study_data(cfg: Config) -> dict[str, tuple[Path, dict]]:
  """{study id: (its file, its data)}, read as TOML only (a study that is wrong otherwise is still there; one that does
  not parse: not)."""
  out = {}
  for f in study_files(cfg):
    try:
      d = tomllib.loads(f.read_text())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
      continue
    out.setdefault(str(d.get("name") or f.parent.name), (f, d))  # (its id as Study has it)
  return out


def study_targets(cfg: Config, sd=None) -> dict[str, tuple[Path, set[str], str]]:
  """{study id: (its file, where it runs: its targets and every [[job]]'s machines, its title)} (sd: study_data read
  already)."""
  out = {}
  for name, (f, d) in (study_data(cfg) if sd is None else sd).items():
    where = {t for t in d.get("targets", []) if isinstance(t, str)} if isinstance(d.get("targets"), list) else set()
    for j in d.get("job", []) if isinstance(d.get("job"), list) else []:
      if isinstance(j, dict) and isinstance(j.get("machines"), list):
        where |= {m for m in j["machines"] if isinstance(m, str)}
    out[name] = (f, where, study_title(name, d))
  return out


def study_title(name, d) -> str:
  t = d.get("title")
  return t.strip() if isinstance(t, str) and t.strip() else name


def studies_on(cfg: Config, machine, st=None) -> list[tuple[str, Path]]:
  """The studies that run on the machine (it, or an environment of it: MACHINE%ENV): [(id, file)]. st: study_targets
  read already."""
  st = study_targets(cfg) if st is None else st
  return [(n, f) for n, (f, where, _) in st.items() if any(base_of(t) == machine for t in where)]


# Environments renamed (M%o → M%n): what names them in the codes and studies, rewritten along (text-level edits: the
# comments stay). A code that names the machine itself (machines = ["M"], on.M) is never rewritten.
def target_map(machine, renames) -> dict[str, str]:
  """{old target: new target} of environments renamed on the machine (renames {old: new}; "": adopt, maps nothing)."""
  return {f"{machine}%{o}": f"{machine}%{n}" for o, n in (renames or {}).items() if o and n}


def env_map(renames, after_env_names) -> dict[str, tuple[str, bool]]:
  """{o: (n, keep_o)} for a code's envs lists (they name environments across machines): keep_o when another machine
  still has o (after_env_names: the environments of the other machines)."""
  return {o: (n, o in after_env_names) for o, n in (renames or {}).items() if o and n}


def _strs(xs) -> bool:
  return isinstance(xs, list) and all(isinstance(x, str) for x in xs)


def _mapped(xs, tmap) -> list:
  """xs renamed by tmap, each once (xs as it is if tmap names none of them)."""
  return list(dict.fromkeys(tmap.get(x, x) for x in xs)) if _strs(xs) and any(x in tmap for x in xs) else xs


def rewrite_code(d: dict, tmap: dict, emap: dict, code="") -> dict:
  """A code's table with the targets of tmap renamed: its machines lists (of the code, its variants), its on keys (M%E);
  the renamed environments in its envs lists (of the code, its on tables, its variants): n after o, o dropped unless
  another machine keeps it (then n is added only where the machine is built). by and needs: untouched."""
  new, ms = copy.deepcopy(d), {base_of(t) for t in tmap}
  on_it = lambda xs: not xs or any(base_of(m) in ms for m in xs if isinstance(m, str))  # noqa: E731 (none: every machine)

  def envs(layer, mine):
    if not _strs(layer.get("envs")):
      return
    out = []
    for e in layer["envs"]:
      n, keep = emap.get(e, (None, True))
      out += [e] if n is None else [e, n] if keep and mine else [e] if keep else [n]
    layer["envs"] = list(dict.fromkeys(out))
  variants = new.get("variants") if isinstance(new.get("variants"), dict) else {}
  code_ms = new.get("machines") or []
  envs(new, on_it(code_ms) or any(isinstance(v, dict) and v.get("machines") and on_it(v["machines"]) for v in variants.values()))
  for v in variants.values():
    if isinstance(v, dict):
      envs(v, on_it(v.get("machines") or code_ms))
      if "machines" in v:
        v["machines"] = _mapped(v["machines"], tmap)
  if "machines" in new:
    new["machines"] = _mapped(new["machines"], tmap)
  if isinstance(new.get("on"), dict):
    on = {}
    for k, layer in new["on"].items():
      if isinstance(layer, dict):
        envs(layer, base_of(k) in ms)
      t = tmap.get(k, k)
      if t in on:
        a, b = sorted((k, next(x for x in d["on"] if tmap.get(x, x) == t and x != k)))
        raise ValueError(f"codes.{code}.on: both {a} and {b}")
      on[t] = layer
    new["on"] = on
  return new


def rewrite_study(d: dict, tmap: dict) -> dict:
  """A study's data with the targets of tmap renamed: its targets, the machines of each [[job]], the runs it leaves out
  (TARGET/POINT/rN)."""
  new = copy.deepcopy(d)
  if "targets" in new:
    new["targets"] = _mapped(new["targets"], tmap)
  for j in new.get("job") if isinstance(new.get("job"), list) else []:
    if isinstance(j, dict) and "machines" in j:
      j["machines"] = _mapped(j["machines"], tmap)
  if _strs(new.get("leave_out")) and any(x.partition("/")[0] in tmap for x in new["leave_out"]):
    out = []
    for x in new["leave_out"]:
      t, sep, rest = x.partition("/")
      out.append(tmap[t] + sep + rest if sep and t in tmap else x)
    new["leave_out"] = list(dict.fromkeys(out))
  return new


def only_naming(d: dict, tmap: dict) -> list[str]:
  """The old targets a study's only patterns name (they are not rewritten)."""
  only = d.get("only") if isinstance(d.get("only"), list) else []
  return [o for o in tmap if any(isinstance(p, str) and o in p for p in only)]


def data_naming(d: dict, tmap: dict) -> list[str]:
  """The plots whose data (a selection: where machine=…) names one of the old targets (not rewritten)."""
  plots = d.get("plot") if isinstance(d.get("plot"), list) else []
  return [str(p.get("name")) for p in plots if isinstance(p, dict) and isinstance(p.get("data"), str)
          and any(re.search(rf'[=|"]{re.escape(o)}(?=[\s|"]|$)', p["data"]) for o in tmap)]


def rewrite_code_text(text: str, code: str, expected: dict, tmap: dict) -> str | None:
  """text (a file with code) with the code's on keys of tmap renamed (in its table headers and dotted keys) and its
  machines and envs arrays as expected (the whole file's data after the rewrite) has them; the comments stay. None:
  that is not expected (e.g. an inline on = {…} table)."""
  def key(p):
    return tmap.get(p[3]) if len(p) == 4 and p[:3] == ["codes", code, "on"] else None

  def array(p):
    return _at(expected, p) if len(p) >= 3 and p[:2] == ["codes", code] and p[-1] in ("machines", "envs") else None
  return _verified(text, array, key, expected)


def rewrite_study_text(text: str, tmap: dict) -> str | None:
  """A study.toml with its targets, its [[job]] machines and leave_out as rewrite_study has them; the comments stay.
  None: it cannot be (verified against rewrite_study)."""
  try:
    expected = rewrite_study(tomllib.loads(text), tmap)
  except tomllib.TOMLDecodeError:
    return None

  def array(p):
    return _at(expected, p) if p in (["targets"], ["leave_out"]) or (len(p) == 3 and p[0] == "job" and p[2] == "machines") else None
  return _verified(text, array, lambda p: None, expected)


def _at(d, path):
  for k in path:
    try:
      d = d[k]
    except (KeyError, IndexError, TypeError):
      return None
  return d


def _verified(text, array, key, expected) -> str | None:
  try:
    out = _rewrite_text(text, array, key)
    return out if tomllib.loads(out) == expected else None
  except (ValueError, tomllib.TOMLDecodeError):
    return None


_BARE = re.compile(r"[A-Za-z0-9_-]+")


def _str_end(text, i) -> int:
  """The index after the TOML string that starts at i."""
  for q in ('"""', "'''"):
    if text.startswith(q, i):
      j = i + 3
      while True:
        k = text.find(q, j)
        if k < 0:
          raise ValueError("an unclosed string")
        b = 0
        while q[0] == '"' and k - 1 - b >= i + 3 and text[k - 1 - b] == "\\":
          b += 1
        if b % 2:
          j = k + 1
          continue
        for _ in range(2):  # ("""a"""": up to two quotes before the end)
          k += text.startswith(q[0], k + 3)
        return k + 3
  q, j = text[i], i + 1
  while j < len(text) and text[j] != "\n":
    if text[j] == "\\" and q == '"':
      j += 2
      continue
    if text[j] == q:
      return j + 1
    j += 1
  raise ValueError("an unclosed string")


def _lit(text, s, e):
  return tomllib.loads(f"x = {text[s:e]}")["x"]


def _keys(text, i) -> tuple[list[tuple], int]:
  """The dotted key at i: ([(key, start, end, quote)], the index after it)."""
  out = []
  while True:
    while i < len(text) and text[i] in " \t":
      i += 1
    if i < len(text) and text[i] in "\"'":
      e = _str_end(text, i)
      out.append((_lit(text, i, e), i, e, text[i]))
    else:
      m = _BARE.match(text, i)
      if not m:
        raise ValueError(f"a key at {i}")
      e = m.end()
      out.append((m[0], i, e, ""))
    i = e
    while i < len(text) and text[i] in " \t":
      i += 1
    if i < len(text) and text[i] == ".":
      i += 1
      continue
    return out, i


def _value(text, i) -> tuple[int, list | None]:
  """The value at i: (the index after it, its elements if it is an array of strings only: [(start, end, value)])."""
  if text[i] in "\"'":
    return _str_end(text, i), None
  if text[i] not in "[{":
    e = text.find("\n", i)
    return (len(text) if e < 0 else e), None
  depth, j, items, other = 0, i, [], False
  while j < len(text):
    c = text[j]
    if c in "\"'":
      e = _str_end(text, j)
      if depth == 1 and text[i] == "[":
        items.append((j, e, _lit(text, j, e)))
      j = e
      continue
    if c == "#":
      e = text.find("\n", j)
      j = len(text) if e < 0 else e
      continue
    if c in "[{":
      depth += 1
      other |= depth > 1 and text[i] == "["
    elif c in "]}":
      depth -= 1
      if depth == 0:
        return j + 1, (None if other or text[i] != "[" else items)
    elif depth == 1 and c not in " \t\r\n,":
      other = True
    j += 1
  raise ValueError("an unclosed array or table")


def _quoted(v, like) -> str:
  if like == "'" and "'" not in v and not any(ord(c) < 32 for c in v):
    return f"'{v}'"
  return json.dumps(v, ensure_ascii=False)


def _rewrite_text(text, array, key) -> str:
  """text with the keys key(path) renames (a table header's or dotted key's segment at path) and the arrays of strings
  array(path) gives (their elements: those that stay keep their text and what follows them)."""
  edits, table, aot, i = [], [], {}, 0

  def path_of(keys, base, aot_head=False):
    out = list(base)
    for n, (k, s, e, q) in enumerate(keys):
      new = key(out + [k])
      if new is not None and new != k:
        edits.append((s, e, new if not q and _BARE.fullmatch(new) else _quoted(new, q or '"')))
        k = new
      out.append(k)
      if tuple(out) in aot and not (aot_head and n == len(keys) - 1):
        out.append(aot[tuple(out)])
    return out
  while i < len(text):
    c = text[i]
    if c in " \t\r\n":
      i += 1
    elif c == "#":
      e = text.find("\n", i)
      i = len(text) if e < 0 else e
    elif c == "[":
      two = text.startswith("[[", i)
      keys, i = _keys(text, i + (2 if two else 1))
      if not text.startswith("]]" if two else "]", i):
        raise ValueError(f"a table header at {i}")
      i += 2 if two else 1
      table = path_of(keys, [], aot_head=two)
      if two:
        k = tuple(table)
        aot[k] = aot.get(k, -1) + 1
        table.append(aot[k])
    else:
      keys, i = _keys(text, i)
      if not text.startswith("=", i):
        raise ValueError(f"no = at {i}")
      i += 1
      while i < len(text) and text[i] in " \t":
        i += 1
      p = path_of(keys, table)
      start = i
      i, items = _value(text, i)
      want = array(p) if items is not None else None
      if _strs(want) and want != [v for _, _, v in items]:
        edits.append(_array_edit(text, start, i, items, want))
  for s, e, new in sorted(edits, reverse=True):
    text = text[:s] + new + text[e:]
  return text


def _array_edit(text, start, end, items, want) -> tuple[int, int, str]:
  """(start, end, text) of an array of strings [start, end) with the elements want; an element that stays keeps its
  text and what follows it (a comma, a comment)."""
  if not items:
    return start + 1, start + 1, ", ".join(_quoted(v, '"') for v in want)
  seps = [text[items[k][1]:items[k + 1][0]] for k in range(len(items) - 1)]
  sep = next((s for s in seps if "#" not in s), ", ")
  like = text[items[0][0]]
  old = [v for _, _, v in items]
  out = []  # [(literal, sep after it or None)]
  for op, a, b, c, d in difflib.SequenceMatcher(None, old, want, autojunk=False).get_opcodes():
    if op == "equal":
      out += [(text[items[k][0]:items[k][1]], seps[k] if k < len(seps) else None) for k in range(a, b)]
    elif op in ("replace", "insert"):
      for n, v in enumerate(want[c:d]):
        k = a + n if a + n < b else None
        out.append((_quoted(v, text[items[k][0]] if k is not None else like), seps[k] if k is not None and k < len(seps) else None))
  last = lambda s: s if s and "#" in s else ""  # noqa: E731 (a comment after it stays, after a trailing comma)
  body = "".join(lit + (last(s) if n == len(out) - 1 else s if s is not None else sep) for n, (lit, s) in enumerate(out))
  return items[0][0], items[-1][1], body


def code_why(d: dict, new: dict, tmap: dict) -> str:
  """What rewrite_code changed in a code: machines, on.M%o → M%n, variants.V.envs, …."""
  out = [k for k in ("machines", "envs") if d.get(k) != new.get(k)]
  for v, l in (d.get("variants") or {}).items():
    out += [f"variants.{v}.{k}" for k in ("machines", "envs") if l.get(k) != new["variants"][v].get(k)]
  for k, l in (d.get("on") or {}).items():
    t = tmap.get(k, k)
    out += [f"on.{k} → {t}"] if t != k else []
    out += [f"on.{t}.envs"] if l.get("envs") != new["on"][t].get("envs") else []
  return ", ".join(out)


def study_why(d: dict, new: dict, tmap: dict) -> str:
  """What rewrite_study changed in a study (targets, [[job]] machines, leave_out), and the only patterns to check."""
  out = [k for k in ("targets", "leave_out") if d.get(k) != new.get(k)]
  out += ["[[job]] machines"] if d.get("job") != new.get("job") else []
  out += [f"only: check the patterns naming {o}" for o in only_naming(d, tmap)]
  out += [f"plot {n}: check its data" for n in data_naming(d, tmap)]
  return ", ".join(out)


def env_changes(cfg: Config, new_data: dict, machine, renames) -> tuple[dict, list[str]]:
  """Of the machine's environments with new_data (its table as saved; renames {o: n}): those renamed ({o: n}: o gone,
  n new) and those removed (gone, not renamed). envs not tables: none (Config's check says what is wrong)."""
  was = (cfg.machines.get(machine) or {}).get("envs") or {}
  now = new_data.get("envs") or {}
  if not isinstance(now, dict):
    return {}, []
  real = {o: n for o, n in (renames or {}).items() if o in was and o not in now and n in now and n not in was}
  return real, [e for e in was if e not in now and e not in real]


def removed_refs(cfg: Config, new_data: dict, machine, renames) -> list[str]:
  """Where codes name an environment of the machine that new_data removes (TOML paths): an on key M%E, a machines
  list with M%E; an envs list with E when no machine has E any more (the others, and new_data)."""
  _, gone = env_changes(cfg, new_data, machine, renames)
  if not gone:
    return []
  targets = {f"{machine}%{e}" for e in gone}
  have = {e for m, d in cfg.machines.items() if m != machine for e in (d.get("envs") or {})} | set(new_data.get("envs") or {})
  lost, out = {e for e in gone if e not in have}, []
  for c, d in cfg.codes.items():
    on = d.get("on") if isinstance(d.get("on"), dict) else {}
    variants = d.get("variants") if isinstance(d.get("variants"), dict) else {}
    for where, l in [(f"codes.{c}", d), *[(f"codes.{c}.on.{m}", l) for m, l in on.items()],
                     *[(f"codes.{c}.variants.{v}", l) for v, l in variants.items()]]:
      if not isinstance(l, dict):
        continue
      out += [f"{where}.machines"] if _strs(l.get("machines")) and targets & set(l["machines"]) else []
      out += [f"{where}.envs"] if _strs(l.get("envs")) and lost & set(l["envs"]) else []
    out += [f"codes.{c}.on.{m}" for m in on if m in targets]
  return out


def _n(k, one, more) -> str:
  return f"{k} {one if k == 1 else more}"


class Impact:
  """Yard (through Editing): what saving a machine changes besides its file."""

  def machine_notes(self, cfg: Config, new_data: dict, name, renames, create) -> list[dict]:
    """What the Summary says besides the files of saving the machine (new_data: its table as saved; renames {o: n}):
    [{msg, step, level (info, warn, err)}]: the builds of an environment renamed (they move along) or removed (no
    longer shown), the studies that run on one removed; no sbatch here while it runs with Slurm."""
    out, title = [], new_data.get("title") if isinstance(new_data.get("title"), str) and new_data["title"] else cfg.title("machines", name)

    def note(msg, step, level="info"):
      out.append({"msg": msg, "step": step, "level": level})

    def built(t):
      return self.one("SELECT COUNT(*) AS n FROM builds WHERE machine=?", (t,))["n"]
    if not create:
      real, gone = env_changes(cfg, new_data, name, renames)
      now = new_data.get("envs") if isinstance(new_data.get("envs"), dict) else {}
      adopt = (renames or {}).get("")
      if adopt and name in cfg.no_envs and adopt in now:  # (its builds without environment: into this one)
        real = {"": adopt, **real}
      for o, n in real.items():
        k = built(f"{name}%{o}" if o else name)
        if k:
          note(f"{'environment ' + o if o else 'the builds without environment'} → {n}: {_n(k, 'build moves', 'builds move')} along "
               "(stale until built again in it)", "envs")
      st = study_targets(cfg) if gone else {}
      for e in gone:
        k = built(f"{name}%{e}")
        if k:
          note(f"environment {e} removed: its {_n(k, 'build is', 'builds are')} no longer shown (kept in the history)", "envs")
        on = [t for _, where, t in st.values() if f"{name}%{e}" in where]
        if on:
          one = len(on) == 1
          note(f"{'study' if one else 'studies'} {', '.join(on)} {'runs' if one else 'run'} on {title}%{e}: "
               f"{'it no longer plans' if one else 'they no longer plan'} without it", "envs", "warn")
    envs = new_data.get("envs") if isinstance(new_data.get("envs"), dict) else {}
    if not str(new_data.get("host") or "").strip() and shutil.which("sbatch") is None:
      sched = lambda l, d: run_table(l["run"]).get("launcher") or d if isinstance(l, dict) and isinstance(l.get("run"), dict) else d  # noqa: E731
      mine = sched(new_data, "slurm")
      if any(sched(l, mine) == "slurm" for l in envs.values()):
        note("no sbatch on this computer: runs need scheduler none (Runs)", "run", "warn")
    return out

  def rename_overrides(self, cfg: Config, machine, renames, overrides: dict) -> list[dict]:
    """Environments of the machine renamed (renames {o: n}: those that happen): the codes and studies that name them
    rewritten, into overrides ({file: text}; the machine's own shared file may be there already, without it):
    [{file, kind, name, title, why, note (of its version), rewritten (False: a note only)}], the codes first."""
    tmap = target_map(machine, renames)
    if not tmap:
      return []
    others = {e for m, d in cfg.machines.items() if m != machine for e in (d.get("envs") or {})}
    emap, title, out = env_map(renames, others), cfg.title("machines", machine), []
    note = "; ".join(f"environment {o} of {title} renamed to {n}" for o, n in renames.items() if o and n)
    for c in cfg.codes:
      if rewrite_code(cfg.codes[c], tmap, emap, c) == cfg.codes[c]:
        continue
      f = cfg.origin[("codes", c)]
      base = overrides.get(f, cfg.read(f))
      data = tomllib.loads(base)
      d = data["codes"][c]
      new = rewrite_code(d, tmap, emap, c)
      data["codes"][c] = new
      text, why = rewrite_code_text(base, c, data, tmap), code_why(d, new, tmap)
      if text is None:
        if not cfg.alone("codes", c):
          raise ValueError(f"codes.{c} ({f}, with others): its references to {', '.join(tmap)} cannot be rewritten by "
                           "themselves: change them by hand")
        text, why = entity_toml("codes", c, new), why + " (without its comments)"
      overrides[f] = text
      out.append({"file": str(f), "kind": "codes", "name": c, "title": cfg.title("codes", c), "why": why, "note": note,
                  "rewritten": True})
    for s, (f, d) in study_data(cfg).items():
      new = rewrite_study(d, tmap)
      if new == d and not only_naming(d, tmap) and not data_naming(d, tmap):
        continue
      x = {"file": str(f), "kind": "studies", "name": s, "title": study_title(s, d), "why": study_why(d, new, tmap),
           "note": note, "rewritten": new != d}
      if new != d:
        text = rewrite_study_text(f.read_text(), tmap)
        if text is None:
          raise ValueError(f"study {s} ({f}): its references to {', '.join(tmap)} cannot be rewritten by themselves: "
                           "change them by hand")
        overrides[f] = text
      out.append(x)
    return out

  @staticmethod
  def env_named(cfg: Config, machine, sd) -> dict[str, dict]:
    """{environment of the machine: {codes [ids], studies [{id, title}]}} that renaming it rewrites (sd: study_data);
    only those named somewhere."""
    others = {e for m, d in cfg.machines.items() if m != machine for e in (d.get("envs") or {})}
    out = {}
    for e in cfg.machines[machine].get("envs") or {}:
      renames = {e: f"{e}~new"}  # (any new name)
      tmap, emap = target_map(machine, renames), env_map(renames, others)
      codes = [c for c, d in cfg.codes.items() if rewrite_code(d, tmap, emap, c) != d]
      studies = [{"id": s, "title": study_title(s, d)} for s, (_, d) in sd.items()
                 if rewrite_study(d, tmap) != d or only_naming(d, tmap) or data_naming(d, tmap)]
      if codes or studies:
        out[e] = {"codes": codes, "studies": studies}
    return out
