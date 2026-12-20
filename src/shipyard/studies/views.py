"""The study's jobs, run groups and views (of a code, a run group, a unit), and the values of a Try."""

from __future__ import annotations
import copy
import json
import re
from collections import Counter
from contextlib import contextmanager
from typing import TYPE_CHECKING

from ..capture import capture_problem
from ..params import value_text
from .keys import JOB_KEYS, ANY_PH
from .exprs import check_calc
from .envs import build_id, codes_env_problem

if TYPE_CHECKING:
  from .model import Study


# the job script of a problem, or its tasks per run, where the text names it first (job_said); said of which already
JOB_WORDS = re.compile(r"the job script's (#SBATCH lines)|\bjob script\b(?!'s| \d)|\*tasks per run\*|(?<=: )tasks per run(?= uses\b)")
JOB_SAID = re.compile(r"\b(?:job script|tasks per run\*?) for ")
# the job script of a problem, whose it is (one per code and run group); said already
UNIT_WORDS = r"the job script's (#SBATCH lines)|\b(job script{who})(?!'s| \d)"
UNIT_SAID = r"\bjob script(?:{who})? of "


class StudyViews:
  """Study: its jobs ([[job]]), run groups, the views of a code, a run group or a unit."""

  # job scripts of some machines ([[job]] machines = […], script, tasks, [job.profile]): their runs see the study
  # with that job script, tasks per run and profiler; the study's own (script, tasks, [profile]): the other machines'
  def check_jobs(self, rows) -> list[dict]:
    """[[job]]: [{machines (of the study's targets: a machine, or MACHINE%ENV), script (a file), tasks, profile}]."""
    if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
      raise ValueError(f"{self.name}: [[job]] tables: machines = [the machines of this job script], script = \"file\"")
    out, seen = [], {}
    for n, x in enumerate(rows, 1):
      w = f"{self.name}: job script {n + 1}"
      if set(x) - JOB_KEYS:
        raise ValueError(f"{w}: {', '.join(sorted(set(x) - JOB_KEYS))}: not a key of it ({', '.join(sorted(JOB_KEYS))})")
      ms = x.get("machines")
      if not isinstance(ms, list) or not ms or not all(isinstance(m, str) and m for m in ms):
        raise ValueError(f"{w}: machines = [the machines it is of, of the study's: {', '.join(self.target_list)}]")
      for m in ms:
        if m not in self.target_list:
          raise ValueError(f"{w}: {m} is not one of the study's machines ({', '.join(self.target_list)})")
        if m in seen:
          raise ValueError(f"{w}: {m} has a job script already (job script {seen[m] + 1})")
        seen[m] = n
      if not isinstance(x.get("script"), str) or not x["script"].strip():
        raise ValueError(f"{w}: script = \"the file of the job script\"")
      t = x.get("tasks", "")
      if not isinstance(t, (str, int)) or isinstance(t, bool):
        raise ValueError(f"{w}: tasks = the number of tasks of a run (MPI ranks), e.g. \"{{gpus}}\"")
      t = str(t).strip()
      if t:
        try:
          check_calc(ANY_PH.sub("1", t), "tasks")
        except ValueError as e:
          raise ValueError(f"{w}: {e}") from None
      out.append({"machines": list(dict.fromkeys(ms)), "script": x["script"].strip(), "tasks": t, "profile": x.get("profile")})
    return out

  def job_label(self, k: int) -> str:
    """The machines of job script k (0: the study's own: the other machines)."""
    root = self.job_root()
    if k:
      return ", ".join(root.jobs[k - 1]["machines"])
    rest = [t for t in root.target_list if root.job_of(t) == 0]
    return ", ".join(rest) if rest else "no machine"

  def unit_said(self, unit=None) -> str:
    """ of CODE,  of run group 1 (A:a1 + A:a2): whose job script it is, of a study with one per code and run group; else
    ''. unit: a code or a group's index (None: this view's)."""
    if not self.own_scripts:
      return ""
    if unit is None:
      unit = self.group if self.group is not None else self.view_code or (None if self.multi else self.code)
    if unit is not None and not isinstance(unit, int) and unit not in self.solo:  # (every build of it in a group: that one's)
      unit = next((k for k, g in enumerate(self.groups) if any(c == unit for c, _ in g["builds"])), None)
    return "" if unit is None else f" of {self.group_name(unit) if isinstance(unit, int) else unit}"

  def job_said(self, text: str, always=False, unit=None) -> str:
    """A problem of this job script's runs, said of which where the study has several, once: the job script for MACHINES,
    line N: …; *tasks per run* for MACHINES …; with one per code and run group: the job script of CODE, line N: … (unit:
    unit_said's). always: one that names neither begins with its machines."""
    text, of = self.machines_said(text, always), self.unit_said(unit)
    who = re.escape(f" for {self.job_label(self.job)}") if self.job_root().jobs else ""
    if not of or re.search(UNIT_SAID.format(who=who), text):
      return text
    return re.sub(UNIT_WORDS.format(who=who), lambda m: f"the {m[1]} of the job script{of}" if m[1] else m[2] + of, text, count=1)

  def machines_said(self, text: str, always=False) -> str:
    """job_said: its machines."""
    root = self.job_root()
    if not root.jobs or JOB_SAID.search(text):
      return text
    who = f" for {self.job_label(self.job)}"
    out, n = JOB_WORDS.subn(lambda m: f"the {m[1]} of the job script{who}" if m[1] else m[0] + who, text, count=1)
    if n or not always:
      return out
    name = f"{root.name}: " if text.startswith(f"{root.name}: ") else ""
    return f"{name}the job script{who}: {text[len(name):]}"

  @contextmanager
  def job_named(self, always=False, unit=None):
    """What is raised in it said of which job script (job_said)."""
    try:
      yield
    except ValueError as e:
      text = self.job_said(str(e), always, unit)
      if text == str(e):
        raise
      raise ValueError(text) from None

  def job_root(self) -> Study:
    b = self.base or self
    return b.root or b

  def job_of(self, target: str) -> int:
    """The job script a run on target has: k of [[job]] k (its machine, or MACHINE%ENV, named there), 0: the study's own."""
    jobs = self.job_root().jobs
    for k, x in enumerate(jobs, 1):
      if target in x["machines"]:
        return k
    for k, x in enumerate(jobs, 1):
      if target.partition("%")[0] in x["machines"]:
        return k
    return 0

  def job_study(self, k: int) -> Study:
    """The study as the runs of job script k see it: that job script, tasks per run and profiler (0: the study itself)."""
    root = self.job_root()
    if not k:
      return root
    if k in root._jobs:
      return root._jobs[k]
    card = root.jobs[k - 1]
    j = copy.copy(root)
    j.root, j.job, j.views, j._jobs, j.script_file = root, k, {}, {}, card["script"]
    j.groups = [dict(g, file=None) for g in root.groups]
    with j.job_named(True):
      j.read_scripts(card["script"], f" for {root.job_label(k)}")
      j.tasks = card["tasks"]
      j.check_args(j.run_uses)
      j.profile = j.check_profile(card["profile"])
      for pat in (j.profile or {}).get("collect", []):  # (its reports: copied back from every run, as the study's own)
        if pat not in root.collect:
          root.collect.append(pat)
      j.check_scripts()
    root._jobs[k] = j
    return j

  def for_target(self, target: str) -> Study:
    """The study (or this view of it: a code's, a run group's) as the runs on target see it: with their job script."""
    b = self.base or self
    root = b.root or b
    k = root.job_of(target)
    if k == b.job:
      return self
    j = root.job_study(k)
    if self.group is not None:
      return j.group_view(self.group)
    if self.base is not None and self.view_code is not None:
      return j.view(self.view_code)
    return j

  def all_jobs(self) -> list[Study]:
    """The study as each of its job scripts' runs see it: its own, then each [[job]]'s."""
    root = self.job_root()
    return [root, *[root.job_study(k) for k in range(1, len(root.jobs) + 1)]]

  def group_name(self, k: int) -> str:
    """A group of builds that share runs, as named to the user: run group 1 (A:a1 + A:a2)."""
    return f"run group {k + 1} ({' + '.join(build_id(*b) for b in self.groups[k]['builds'])})"

  def check_together(self, tg) -> list[dict]:
    """run_groups = [[CODE:VARIANT, …], …] (or [{builds = […], script = "file"}]): the builds that share runs, a run
    with a build of each; [{builds: [(code, variant)], file}]. A code of one variant: CODE alone too."""
    eg = f"run_groups = [[{', '.join(repr(build_id(*b)) for b in self.builds[:2])}]]"
    if not isinstance(tg, list):
      raise ValueError(f"{self.name}: run_groups = [the builds that share runs, each a list: {eg}]")
    ids = {build_id(c, v): (c, v) for c, v in self.builds}
    out, seen = [], {}
    for k, g in enumerate(tg):
      file = None
      if isinstance(g, dict):
        if set(g) - {"builds", "script"} or not isinstance(g.get("builds"), list) or not isinstance(g.get("script", ""), str):
          raise ValueError(f"{self.name}: run_groups: {{builds = [CODE:VARIANT, …], script = \"file\" (its job script)}}")
        file, g = g.get("script") or None, g["builds"]
      if not isinstance(g, list) or not all(isinstance(x, str) for x in g):
        raise ValueError(f"{self.name}: run_groups = [the builds that share runs, each a list: {eg}]")
      bs = []
      for x in g:
        b = ids.get(x) or ((x, self.variants_of[x][0]) if x in self.codes and len(self.variants_of[x]) == 1 else None)
        if b is None:
          raise ValueError(f"{self.name}: run_groups: {x!r} is not a build of the study ({', '.join(ids)})")
        if b in seen or b in bs:
          raise ValueError(f"{self.name}: run_groups: {build_id(*b)} twice (a build is in one run group)")
        seen[b] = k
        bs.append(b)
      if len(bs) < 2:
        raise ValueError(f"{self.name}: run_groups: {', '.join(g) or 'an empty group'}: a run group has two builds or more")
      out.append({"builds": bs, "file": file})
    return out

  def code_key(self, d: dict, what: str) -> str | None:
    """code = the code a [[use]], [[patch]], file or value taken is of (a study of several codes); None: of all."""
    c = d.get("code")
    if c in (None, ""):
      return None
    if c not in self.codes:
      raise ValueError(f"{self.name}: {what}: code = {c!r} is not a code of the study ({', '.join(self.codes)})")
    return str(c)

  def view(self, code: str | None) -> Study:
    """The study as one of its codes sees it (a study of several codes): its variants, targets, job script, and the
    uses, patches, files and values taken of it (or of all). The study itself: of one code, or code None."""
    if code is None or (code == self.view_code and self.group is None):
      return self
    base = self.base or self
    if not base.multi:
      return base
    if code not in base.codes:
      raise ValueError(f"{base.name}: {code} is not a code of the study ({', '.join(base.codes)})")
    if code not in base.views:
      v = copy.copy(base)
      mine = lambda xs: [x for x in xs if x.get("code") in (None, code)]  # noqa: E731
      v.base, v.code, v.view_code, v.variants, v.targets = base, code, code, base.variants_of[code], base.targets_of[code]
      v.script_text, v.build = base.scripts[code], {c: b for c, b in base.build.items() if c == code}
      v.script_raw = v.script_text
      with v.job_named():
        v.set_unit_script()
      v.run_uses, v.patches, v.extract, v.files = mine(base.run_uses), mine(base.patches), mine(base.extract), mine(base.files)
      v.script_problem = getattr(base, "script_problems", {}).get(code)
      base.views[code] = v
    return base.views[code]

  def group_view(self, k: int) -> Study:
    """The study as a run group sees it (run_groups): its builds (unit), their codes, its job
    script (each code's {CODE.env}, {CODE.prefix} …; several builds of a code: in a # shipyard: for CODE block, once
    per build), the uses, patches, files and values taken of its codes (or of all); the code and variant are in
    one run (each run: a point of each build)."""
    base = self.base or self
    key = ("together", k)
    if key not in base.views:
      g = base.groups[k]
      v = copy.copy(base)
      gc = list(dict.fromkeys(c for c, _ in g["builds"]))
      n = Counter(c for c, _ in g["builds"])
      mine = lambda xs: [x for x in xs if x.get("code") in (None, *gc)]  # noqa: E731
      v.base, v.view_code, v.group, v.unit, v.group_codes = base, None, k, list(g["builds"]), gc
      v.several = {c for c in gc if n[c] > 1}
      v.code, v.variants = gc[0], [x for c, x in g["builds"] if c == gc[0]]
      v.script_text = v.script_raw = g["script"]
      v.run_uses, v.patches, v.extract, v.files = mine(base.run_uses), mine(base.patches), mine(base.extract), mine(base.files)
      v.build = {c: b for c, b in base.build.items() if c in gc}
      base.views[key] = v
      try:
        v.check_one_run(base.one_run_names)
      except ValueError as e:
        del base.views[key]
        text = v.job_said(str(e))
        raise ValueError(text if v.unit_said() and v.unit_said() in text else
                         text.replace(f"{base.name}: ", f"{base.name}: {base.group_name(k)}: ", 1)) from None
      v.script_problem = codes_env_problem(v.script_text, gc, v.several, v.unit, base.codes) or capture_problem(v.script_text) or v.one_run_problem()
    return base.views[key]

  def unit_view(self, unit) -> Study:
    """The study as a unit of its runs sees it: a build that runs alone (code, variant): its code's view; a group's
    index: the group's."""
    return self.group_view(unit) if isinstance(unit, int) else self.view(unit[0])

  def group_of_builds(self, builds) -> int | None:
    """The group whose builds these are ([(code, variant)]), or None. A run of some of its points only (a Try's):
    some of its builds too."""
    want, base = set(builds), self.base or self
    k = next((k for k, g in enumerate(base.groups) if set(g["builds"]) == want), None)
    if k is None and want:  # (a run of some of its points only: of a Try, or a run that adds a code's points)
      k = next((k for k, g in enumerate(base.groups) if want <= set(g["builds"])), None)
    return k

  def lead_values(self) -> dict:
    """The code and variant as values of the points (code: of several codes; variant: of several variants):
    {code: [codes]} and {variant: [variants]} (the pairs: lead_pairs)."""
    out = {}
    if self.multi:
      out["code"] = list(self.codes)
    if any(len(vs) > 1 for vs in self.variants_of.values()):
      out["variant"] = list(dict.fromkeys(v for c in self.codes for v in self.variants_of[c]))
    if getattr(self, "steps", None):  # (a study of data points: each step script's, of its code)
      out["step"] = [s["name"] for s in self.steps]
    return out

  def lead_pairs(self) -> list[dict]:
    """[{code?, variant?, step?}]: each code with each of its variants (and, of a study of data points, each step script of
    the code), as values of the points."""
    lead, steps = self.lead_values(), getattr(self, "steps", None)
    out = []
    for c in self.codes:
      for v in self.variants_of[c]:
        cv = {k: x for k, x in (("code", c), ("variant", v)) if k in lead}
        out += [cv | {"step": s["name"]} for s in steps if s["code"] in (None, c)] if steps else [cv]
    return out or [{}]

  def all_values(self) -> dict:
    """{name: its values}: those the points go through (the code and variant of several, the scaling's, the study's
    own, its paired values)."""
    return {**self.lead_values(), **self.lead_axes(), **self.axes, **self.zip}

  def check_try_values(self, raw) -> dict | None:
    """The values a Try is of ({name: [values]}; a value as it is, or as written), checked: {name: [its values,
    in order]} of the names not all of whose values are tried; None: all. Paired values ("kind,w": [[strong, 0]], names of
    one [zip]): {(kind, w): [(strong, 0)]}, the rows tried of theirs."""
    if not raw:
      return None
    if not isinstance(raw, dict):
      raise ValueError("Try: the values tried, {name: [values]}")
    axes, out = self.all_values(), {}
    same = lambda a, b: a == b or value_text(a) == str(b) if isinstance(b, str) else a == b  # noqa: E731
    for n, vs in raw.items():
      if "," in n:
        given = [x.strip() for x in n.split(",")]
        group = next((g for g in self.zip_groups.values() if set(given) <= set(g)), None)
        if len(set(given)) < 2 or len(set(given)) < len(given) or not group:
          raise ValueError(f"Try: {', '.join(given)} are not paired values ([zip]: {'; '.join(', '.join(g) for g in self.zip_groups.values()) or 'none'})")
        names = tuple(x for x in group if x in given)  # (in the file's order)
        at, rows = [given.index(x) for x in names], []
        for i in range(len(group[names[0]])):  # (its rows, each once)
          if (r := tuple(group[x][i] for x in names)) not in rows:
            rows.append(r)
        said = lambda r: ", ".join(value_text(x) for x in r)  # noqa: E731
        vs = vs if isinstance(vs, list) else [vs]
        if not all(isinstance(v, list) and len(v) == len(names) for v in vs):
          raise ValueError(f"Try: {n}: a row of {len(names)} values each")
        vs = [tuple(v[i] for i in at) for v in vs]
        bad = [v for v in vs if not any(all(same(a, b) for a, b in zip(r, v)) for r in rows)]
        if bad:
          raise ValueError(f"Try: {', '.join(names)} = {said(bad[0])} do not go together ({'; '.join(said(r) for r in rows)})")
        keep = [r for r in rows if any(all(same(a, b) for a, b in zip(r, v)) for v in vs)]
        if not keep:
          raise ValueError(f"Try: {', '.join(names)}: none of their values (at least one)")
        if len(keep) < len(rows):
          out[names] = keep
        continue
      if n not in axes:
        raise ValueError(f"Try: {n} is not a value the points go through ({', '.join(axes) or 'none'})")
      vs = vs if isinstance(vs, list) else [vs]
      bad = [v for v in vs if not any(same(a, v) for a in axes[n])]
      if bad:
        raise ValueError(f"Try: {n} = {value_text(bad[0])} is not one of its values ({', '.join(value_text(a) for a in axes[n])})")
      keep = [a for a in axes[n] if any(same(a, v) for v in vs)]
      if not keep:
        raise ValueError(f"Try: {n}: none of its values (at least one)")
      if len(keep) < len(axes[n]):
        out[n] = keep
    return out or None

  def value_names(self) -> list[str]:
    """Every value a point has by name: the code and variant (of several), the scaling's (with what it works out)
    and the study's own."""
    sc = self.scaling
    lead = [sc["over"], f"{sc['over']}_grid", *(["global_size"] if getattr(self, "size_alias", False) else []), "size", "local_size"] if sc else []
    return list(self.lead_values()) + lead + list(self.axes) + list(self.zip)

  def run_groups(self) -> tuple[list[dict], list[str]]:
    """The runs' points: as points(), each with subs (None: one point; values in one run: the points it has,
    [{values, slug, key}]) and only the values not in one run (its slug and key: of those)."""
    points, problems = self.points()
    if not self.one_run and not self.groups:
      return [dict(p, subs=None, unit=self.build_of(p["values"])) for p in points], problems
    groups = {}
    for p in points:
      b = self.build_of(p["values"])
      k = self.group_of.get(b)
      drop = self.one_run | ({"code", "variant"} if k is not None else set())
      if not drop:
        groups[p["key"]] = dict(p, subs=None, unit=b)
        continue
      ax = {k2: v for k2, v in p["axes"].items() if k2 not in drop}
      if k is not None and len(self.units) > 1:  # (the group: in its runs' key and name)
        ax = {"run_group": "+".join(build_id(*x) for x in self.groups[k]["builds"]), **ax}
      key = json.dumps({k2: ax[k2] for k2 in sorted(ax)}, sort_keys=True)
      g = groups.get(key)
      if g is None:
        g = groups[key] = {"values": {k2: v for k2, v in p["values"].items() if k2 not in drop}, "axes": ax, "key": key,
                           "slug": self.slug(ax), "problem": None, "subs": [], "unit": b if k is None else k}
      g["subs"].append({"values": p["values"], "axes": p["axes"], "slug": p["slug"], "key": p["key"]})
      if p["problem"] and not g["problem"]:
        g["problem"] = f"{p['slug']}: {p['problem']}"
    return list(groups.values()), problems

  def build_of(self, values: dict) -> tuple[str, str]:
    """The build (code, variant) a point is of."""
    c = values.get("code", self.code)
    return c, values.get("variant", self.variants_of[c][0])

  # the points
  def lead_axes(self) -> dict:
    """The values the scaling goes through: {OVER: counts, size (strong) or local_size (weak): sizes}."""
    sc = self.scaling
    if not sc:
      return {}
    return {sc["over"]: sc["counts"], ("size" if sc["kind"] == "strong" else "local_size"): sc["size"]}

  def axis_names(self) -> list[str]:
    return list(self.lead_values()) + list(self.lead_axes()) + list(self.axes) + list(self.zip)
