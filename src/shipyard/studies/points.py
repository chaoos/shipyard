"""The study's points: their values, derived values, and the job scripts filled for them."""

from __future__ import annotations
import hashlib
import itertools
import json
import re

from ..config import not_a_code
from ..params import instance_name, value_text
from .keys import REF_RE, ANY_PH, EXPR_NAME, ENV_TOKEN
from .values import parts_of, number, size_value, grid_parts, counts_of, time_hours_or_none
from .exprs import UnknownName, Unmet, grid_text, calc, calc_names, is_calc, expr_value, unknown_ph
from .script import (script_blocks, SKIP_LINE, drop_skipped, script_header_end, sbatch_options, sbatch_templates, option_values,
                     resources_of, OWN_NAME, ph_names, ph_tokens)
from .envs import env_token


# what the number of tasks is counted from (resources_of)
FUNCTION = re.compile(r"[A-Za-z_]\w*\s*\(")  # (in an expression: min(…))
LATE = frozenset(("args", "profile", "launcher"))  # (known once the job script's #SBATCH lines and tasks per run are)
TASK_OPTIONS = {"--nodes", "--ntasks", "--ntasks-per-node", "--gpus", "--gpus-per-node", "--gpus-per-task"}
long_name = lambda k: "--" + k[7:].replace("_", "-")  # noqa: E731  (sbatch:ntasks_per_node: --ntasks-per-node)
names_of = lambda opts: {o.split("=", 1)[0] for o in opts}  # noqa: E731
by_gpus = lambda names: {"--gpus", "--gpus-per-task"} <= names and not {"--nodes", "--ntasks"} & names  # noqa: E731  (the tasks: one per so many GPUs)


class Settings(dict):
  """What the configuration gives a run, as written ({name: text}: {sbatch:NAME}, run vars), to be worked out. own: the names
  each point of the run has its own value of (in one run): a run var that uses one is each point's."""
  own = frozenset()


class StudyPoints:
  """Study: the points, derived values, and the job scripts filled for them."""

  def points(self) -> tuple[list[dict], list[str]]:
    """([{"values", "key", "slug", "problem"}], problems): the scaling's counts and sizes, times the product of
    [axes], times the rows of each group of [zip]; then what the scaling works out, and the hooks."""
    lead = self.lead_axes()
    names = list(lead) + list(self.axes)
    groups = [[dict(zip(g, row)) for row in zip(*g.values())] for g in self.zip_groups.values() if g]
    rows = [{k: v for part in parts for k, v in part.items()} for parts in itertools.product(*groups)]  # (each group's rows, crossed)
    out, problems = [], []
    for cv, combo in itertools.product(self.lead_pairs(), itertools.product(*lead.values(), *self.axes.values())):
      for row in rows:
        axes = cv | dict(zip(names, combo)) | row
        p, problem = dict(axes), None
        try:
          self.derive(p)
          q = self.hook("point", dict(p))
          if q is False:
            continue
          if q is not None:
            p = self.same_size(p, dict(q))
          problem = self.hook("check", dict(p)) or None
        except ValueError as e:
          problem = str(e).removeprefix(f"{self.name}: ")
        key = json.dumps({k: axes[k] for k in sorted(axes)}, sort_keys=True)
        out.append({"values": p, "axes": axes, "key": key, "slug": self.slug(axes), "problem": problem})
        if problem:
          problems.append(f"{self.slug(axes)}: {problem}")
    return out, problems

  def derive(self, p: dict):
    """The scaling: {OVER} the count (a grid: its product, and {OVER_grid}); strong: {global_size} is the whole problem,
    {local_size} = global_size / count (per direction for a grid: it must divide); weak: {local_size} is the problem per
    one, {global_size} = local_size × count. {size} is {global_size} (its name of before: the points' keys have it)."""
    sc = self.scaling
    if not sc:
      return
    self.size_of(p)
    if getattr(self, "size_alias", False):
      p["global_size"] = p["size"]

  def same_size(self, p: dict, q: dict) -> dict:
    """A point (q) as the hook point gave it back (of p): {size} and {global_size} one value, the one it changed (both:
    global_size)."""
    if getattr(self, "size_alias", False) and "size" in p:
      if q.get("global_size", p["size"]) != p["size"]:
        q["size"] = q["global_size"]
      elif "size" in q:
        q["global_size"] = q["size"]
    return q

  def size_of(self, p: dict):
    sc = self.scaling
    over, strong = sc["over"], sc["kind"] == "strong"
    grid = counts_of(p[over], over)
    count = 1
    for g in grid:
      count *= g
    p[over] = count
    p[f"{over}_grid"] = "x".join(map(str, grid))  # (always: a count alone is a grid of one)
    given = "size" if strong else "local_size"
    said = "global_size" if strong and getattr(self, "size_alias", False) else given  # (as the page names it)
    s = [number(x, said) for x in grid_parts(p[given], said, "a number or a grid (256x256x256)")]
    p[given] = size_value(s)
    if len(s) == 1:
      n = s[0]
      if strong:
        p["local_size"] = n // count if isinstance(n, int) and n % count == 0 else number(round(n / count, 6), "local_size")
      else:
        p["size"] = number(n * count, "size")
      return
    if len(grid) == 1 and count == 1:
      grid = [1] * len(s)
      p[f"{over}_grid"] = "x".join(map(str, grid))
    if len(grid) != len(s):
      eg = "x".join(["2"] + ["1"] * (len(s) - 1))
      raise ValueError(f"{said} {size_value(s)} has {len(s)} dimensions: give {over} as grids of {len(s)} "
                       f"(e.g. {eg}): how the problem is split")
    if strong:
      if any(not isinstance(n, int) or n % g for n, g in zip(s, grid)):
        raise ValueError(f"{said} {size_value(s)} does not split evenly over {over} {'x'.join(map(str, grid))}")
      p["local_size"] = size_value([n // g for n, g in zip(s, grid)])
    else:
      p["size"] = size_value([number(n * g, "size") for n, g in zip(s, grid)])

  @staticmethod
  def slug(axes: dict) -> str:
    s = "_".join(f"{k}={value_text(v)}" for k, v in axes.items()) or "point"
    s = re.sub(r"[^\w.=+-]", "-", s)
    return s if len(s) <= 80 else s[:60] + "-" + hashlib.sha1(s.encode()).hexdigest()[:10]

  # what a point needs and how it runs
  def ref_of(self, values: dict) -> str | None:
    """The branch, tag or commit of the code a point's build is of (a value used as the branch), or None: the
    variant's."""
    u = next((u for u in self.uses if u["as"] == "branch"), None)
    if u is None or u["value"] not in values:
      return None
    ref = self.fill(u["text"].replace("{}", value_text(values[u["value"]])), values, f"{u['value']} used as the branch").strip()
    if not REF_RE.fullmatch(ref) or ".." in ref:
      raise ValueError(f"{u['value']} used as the branch: {ref!r} is not a branch, tag or commit")
    return ref

  def instance(self, variant: str, p: dict, commit: str | None) -> str:
    """The build a point runs: an instance of the variant (the study changes the build: +RECIPE, or a value is the
    branch: #COMMIT, always), else the variant."""
    rid, rec = self.recipe(p)
    ref = self.ref_of(p)
    if not rid and not ref:
      return variant
    if rid:
      self.recipes[rid] = rec
    return instance_name(variant, commit if self.commit == "pin" or ref else None, rid)

  @staticmethod
  def fill(text, values: dict, where: str, lenient=False) -> str:
    """The placeholders in text: {name}, {name[i]} (the i-th part of 4x4x2, from 0), {a[0] * b[0]} (arithmetic of
    them), {{name}} for {name} itself. lenient: unknown ones stay."""
    def one(m):
      if m[1] is not None:  # ({{a * b}}: as it is)
        return "{" + m[1] + "}"
      if m[2] is not None:
        v = expr_value(m[2], values, where, lenient)
        return m[0] if v is None else v
      if m[3] is not None:
        return "{" + m[3] + "}"
      name, idx = m[4], m[5]
      if not_a_code(name, values) and re.split(r"[.:]", name)[0] != str(values.get("code")):  # ({0.real}: as written; code 7 alone in the run: its {7.prefix} … are {prefix} …, {7.prefx} unknown)
        return m[0]
      if name not in values:
        if lenient:
          return m[0]
        if name.startswith("sbatch:"):
          raise ValueError(f"{where}: {unknown_ph(name, values)}")
        raise ValueError(f"{where}: unknown placeholder {{{name}}} (known: {', '.join(sorted(v for v in values if not OWN_NAME.match(v)))}; "
                         f"{{{{{name}}}}} writes {{{name}}} itself; a shell variable is ${{NAME}})")
      v = values[name]
      if isinstance(v, Unmet):
        if lenient:
          return m[0]
        raise ValueError(f"{where}: {v.why}")
      if idx is None:
        return value_text(v)
      ps = parts_of(v)
      if int(idx) >= len(ps):
        if lenient:
          return m[0]
        raise ValueError(f"{where}: {{{name}[{idx}]}}: {value_text(v)} has {len(ps)} part(s), counted from 0")
      return ps[int(idx)]
    return ANY_PH.sub(one, str(text))

  def env_tokens(self) -> dict:
    """{env} (its runs running several codes: {CODE.env} of each) as the job script is filled: put_env puts its lines."""
    if getattr(self, "codes_in_run", False):  # (several builds of a code: each block's, the points' own)
      return {**{f"{c}.env": env_token(c) for c in self.group_codes if c not in self.several},
              **{f"{c}:{x}.env": env_token(f"{c}:{x}") for c, x in self.unit if c in self.several}}  # ({CODE:VARIANT.env})
    return {"env": ENV_TOKEN}

  def later_vars(self, values: dict, runvars, options: dict, points=()) -> dict:
    """The run vars (names of values) with placeholders, to be worked out with the job script: those of the run, a point's
    values, {nodes}, {ntasks}, a computed value, an sbatch option ({sbatch:NAME}), arithmetic. A text in braces that is
    nothing of the run ({print}, {a-1,a-2}) is written as it is. points: the names each point of the run has its own."""
    known = set(values) | set(options) | set(self.computed) | set(points) | LATE | {"nodes", "ntasks"}

    def one(m):
      if m[2] is not None:
        names = {n for n, _ in EXPR_NAME.findall(m[2])}
        return m[0] if any(n in known or n.startswith("sbatch:") for n in names) and is_calc(m[2]) else "{{" + m[2] + "}}"
      return m[0] if m[4] is None or m[4] in known or m[4].startswith("sbatch:") else "{" + m[0] + "}"
    return {k: ANY_PH.sub(one, str(values[k])) for k in runvars if ANY_PH.search(str(values[k]))}

  def why_unmet(self, k: str, conf: dict, vals: dict, waiting: dict) -> tuple[str, str]:
    """(what is missing for k, an sbatch option or run var of the configuration (conf) or a computed value, through
    what it uses; the reason as text)."""
    need, seen = k, set()
    while need not in seen and (need in waiting or need in conf):
      seen.add(need)
      need = waiting.get(need) or next(iter(sorted((ph_names(conf[need]) - set(vals)) | self.own_names(need, conf))), need)
    if k not in conf:
      return need, unknown_ph(need, vals)
    if need in conf.own and not need.startswith("sbatch:"):
      why = f"{{{need}}} has several values in a run (in one run): only the lines of a # shipyard: for block have one, not an sbatch option or a computed value"
    elif need in conf and not ph_names(conf[need]) - set(vals):  # (all known: it does not work out)
      try:
        self.fill(conf[need], vals, conf[need])
        why = f"{', '.join('{' + n + '}' for n in sorted(ph_names(conf[need]) & LATE))} is not known yet there"
      except ValueError as e:
        why = str(e).removeprefix(f"{conf[need]}: ") if str(e).startswith(f"{conf[need]}: {conf[need]}: ") else str(e)
    elif need in conf:
      why = f"it needs itself ({{{need}}})"
    elif need == "ntasks" and self.tasks:
      why = "it needs {ntasks}, which *tasks per run* gives"
    elif need in LATE:
      why = f"{{{need}}} is not known yet there"
    else:
      why = unknown_ph(need, vals)
    return need, OWN_NAME.sub("", f"{{{k}}} is {conf[k]} in the configuration's {'sbatch options' if k.startswith('sbatch:') else 'run vars'}: {why}")

  @staticmethod
  def own_names(k: str, conf: dict) -> frozenset:
    """The names a run var k of conf uses that each point of the run has its own value of."""
    return frozenset() if k.startswith("sbatch:") else ph_names(conf[k]) & conf.own

  def config_options(self, conf: dict, vals: dict, wait=LATE) -> dict:
    """The values of the configuration's sbatch options ({sbatch:NAME}: option_values) and run vars (later_vars) in conf
    that are not in vals yet and whose own placeholders are all known (not those in wait)."""
    out = {}
    for k, text in conf.items():
      names = ph_names(text)
      if k in vals or names & wait or not names <= vals.keys() or self.own_names(k, conf):
        continue
      try:
        out[k] = self.fill(text, vals, k)
      except ValueError:  # (why_unmet says why)
        pass
    return out

  def settle(self, vals: dict, conf: dict, skip=(), wait=LATE) -> dict:
    """vals with the computed values and the configuration's (conf) that can be worked out of them, or of each other."""
    known = -1
    while len(vals) != known:
      known = len(vals)
      vals.update(self.computed_of({k: v for k, v in vals.items() if k not in self.computed}, partial=True, skip=skip)[0])
      vals.update(self.config_options(conf, vals, wait))
    return vals

  def mark_unmet(self, vals: dict, conf: dict, waiting: dict, lenient=False, wait=frozenset()):
    """What of conf does not work out with vals: an Unmet there (that says why); an sbatch option, which the job gets: an
    error (not lenient), unless it is no placeholder ({x-y} of no value: as written). wait: not yet what needs those."""
    left = [(k, *self.why_unmet(k, conf, vals, waiting)) for k in conf if k not in vals]
    for k, need, why in left:
      if need in wait or need in conf and ph_names(conf[need]) & wait:
        continue
      vals[k] = Unmet(conf[k])
      vals[k].why, vals[k].bad = why, need in conf or need in conf.own
      if lenient or not k.startswith("sbatch:"):
        continue
      try:
        text = self.fill(conf[k], {n: v for n, v in vals.items() if n != k}, k)
      except ValueError:
        raise ValueError(f"sbatch: {why}") from None
      if any(m[2] is not None and FUNCTION.search(m[2]) and not ph_names(m[0]) & set(vals) for m in ANY_PH.finditer(conf[k])):
        raise ValueError(f"sbatch: {why}")
      vals[k] = text

  def tasks_why(self, conf: dict, vals: dict, waiting: dict) -> str | None:
    """Why tasks per run does not work out with vals (None: it does)."""
    for n in sorted(self.tasks_names()):
      if n not in vals and (n in conf or n in waiting):
        need, why = self.why_unmet(n, conf, vals, waiting)
        if n in conf:
          return f"*tasks per run* ({self.tasks}): {why}"
        return (f"*tasks per run* ({self.tasks}): {{{n}}} is computed from {{{need}}}"
                + (", which *tasks per run* gives" if need == "ntasks" else f": {self.why_unmet(need, conf, vals, waiting)[1]}" if need in conf else f": {why}"))
    try:
      self.tasks_of(vals)
    except ValueError as e:
      return str(e)
    return None

  def counting(self, own: set[str], conf: list[str]) -> list[str]:
    """Which of the configuration's sbatch options (conf: sbatch:NAME) count for the nodes and tasks of a job, as Slurm
    has them: not those the #SBATCH lines (own: their names) or tasks per run give, nor those that say nothing beside
    the others (--ntasks-per-node with --ntasks and --nodes: only a maximum; GPUs without --gpus-per-task)."""
    of = {long_name(k): k for k in conf if long_name(k) in TASK_OPTIONS - own and not (self.tasks and k == "sbatch:ntasks")}
    have = own | set(of)
    tasks, gpus = bool(self.tasks) or "--ntasks" in have, {"--gpus", "--gpus-per-node"}
    no = {"--ntasks-per-node"} if tasks and "--nodes" in have else set()
    if tasks or "--ntasks-per-node" in have and not by_gpus(have) or "--gpus-per-task" not in have or not gpus & have:
      no |= gpus | {"--gpus-per-task"}
    elif "--gpus" in have:
      no.add("--gpus-per-node")
    return [k for o, k in of.items() if o not in no]

  def needs(self, names, conf: dict, values: dict) -> set[str]:
    """names and what they are worked out of (through the computed values and conf), but what values has."""
    out, todo = set(), set(names) - set(values)
    while todo:
      out |= todo
      todo = {n for k in todo for n in (calc_names(self.computed[k]) if k in self.computed else ph_names(conf[k]) if k in conf else ())} - out - set(values)
    return out

  def fill_head(self, text: str, values: dict, skip=(), lenient=False, conf: dict | None = None, slurm=False) -> tuple[str, dict, dict, list, list]:
    """The #SBATCH lines filled in, with (computed_of, and config_options of conf) the values worked out for them and the
    computed ones still waiting. {nodes} and {ntasks} in one of them, or a value computed from them: what the other lines,
    the configuration's options (slurm: the job gets them) and tasks per run give, in any order (tasks = 8:
    --ntasks-per-node={min(ntasks, prod(g))}); never a guess: nothing gives it, an error. Then the configuration's options
    that count (--name=value), and those that would but do not work out without the number itself, or not yet (sbatch:NAME)."""
    conf = conf or Settings()
    lines, known = text.splitlines(keepends=True), {}
    sb = [(i, x) for i, x in enumerate(lines) if x.startswith("#SBATCH")]
    every = [k for k in conf if slurm and k.startswith("sbatch:") and long_name(k) in TASK_OPTIONS]
    own = names_of(sbatch_templates("".join(x for _, x in sb))) if every else set()
    count, aside = self.counting(own, every), []
    while True:
      pre, waiting = self.computed_of({**known, **values}, partial=True, skip=skip)
      vals = {**known, **values, **pre}
      left = [(i, x) for i, x in sb if ph_names(x) - set(vals)]  # (lines that need a value not known yet)
      opts = sbatch_options("".join(self.fill(x, vals, "job script (#SBATCH lines)", lenient) for i, x in sb if (i, x) not in left))[0]
      of_conf = [f"{long_name(k)}={vals[k]}" for k in count if k in vals]
      late = [k for k in count if k not in vals]
      more = {k: v for k, v in self.given_by(opts, sbatch_templates("".join(x for _, x in left)), vals, of_conf, late, conf, values).items()
              if k not in known and k not in self.computed}
      more.update(self.config_options(conf, vals))
      if not more and not late:
        break
      if not more:  # (an option of the configuration waits)
        have = own | {long_name(k) for k in count}
        one = "--nodes" not in have and ("--ntasks-per-node" not in have or not (self.tasks or "--ntasks" in have or by_gpus(have)))  # (one node, whatever it is)
        if one and "nodes" not in known and not any("nodes" in self.needs(ph_names(x), conf, vals) for _, x in left):
          more = {"nodes": 1}
        else:  # (for the number itself, or for what is not known here: what the others say, as if it were not set)
          aside += late
          count = self.counting(own, [k for k in every if k not in aside])
      known.update(more)
    if not left:  # (a comment there may name them too: as in the script's body)
      res = resources_of(of_conf + opts)
      vals = {"nodes": res["nodes"], "ntasks": res["ntasks"], **vals}
    elif not lenient:
      for i, x in left:
        for n in sorted(ph_names(x) - set(vals)):
          need, why = self.why_unmet(n, conf, vals, waiting)
          if need == "ntasks" and self.tasks:
            raise ValueError(f"the job script, line {i + 1}: {{{n}}}: {self.tasks_why(conf, vals, waiting)}")
          if need in ("nodes", "ntasks"):
            raise ValueError(f"the job script, line {i + 1}: {{{n}}}" + (f" is computed from {{{need}}}, and" if need != n else ":") + " nothing else gives "
                             + ("the number of nodes: #SBATCH --nodes in another line" if need == "nodes" else
                                "the number of tasks: set *tasks per run*, or #SBATCH --ntasks in another line")
                             + (", or the option in the configuration's sbatch options" if slurm else "") + self.aside_text(aside, conf, values))
          if n in conf:  # (set there, but not worked out)
            raise ValueError(f"the job script, line {i + 1}: {why}")
          if need.startswith("sbatch:") or need in conf:
            raise ValueError(f"the job script, line {i + 1}: " + (f"{{{n}}} is computed from {{{need}}}: " if need != n else "")
                             + (self.why_unmet(need, conf, vals, waiting)[1] if need in conf else why))
          m = next((m for m in ANY_PH.finditer(x) if m[2] is not None and FUNCTION.search(m[2]) and n in ph_names(m[0])), None)
          if m:  # (a function of no value of the run: else it went to Slurm as written)
            raise ValueError(f"the job script, line {i + 1}: {m[0]}: unknown placeholder {{{n}}}")
    return self.fill("".join(lines), vals, "job script (#SBATCH lines)", lenient), {**pre, **{k: vals[k] for k in conf if k in vals}}, waiting, of_conf, aside

  def aside_text(self, aside: list[str], conf: dict, values: dict) -> str:
    """The options of the configuration (sbatch:NAME) that do not count though they would decide, and why."""
    out = []
    for k in aside:
      need = [n for n in ("ntasks", "nodes") if n in self.needs(ph_names(conf[k]), conf, values)]
      out.append(f"{long_name(k)}={conf[k]} ({f'it needs {{{need[0]}}} itself' if need else 'not known yet'})")
    return OWN_NAME.sub("", f"; not counted: the configuration's {', '.join(out)}") if out else ""

  def head_why(self, head: str, vals: dict, options, skip=()) -> str | None:
    """Why the #SBATCH lines, the configuration's options, or the computed values (but skip) do not work out though all they need is known (the plan:
    what it does not know, {run_dir} …, is no problem); None: they do."""
    for k, why in ((k, vals[k].why) for k in option_values(options) if isinstance(vals.get(k), Unmet) and vals[k].bad):
      return f"sbatch: {why}"
    for t in sbatch_templates(head):
      names = ph_names(t)
      if names and all(n in vals and not (isinstance(vals[n], Unmet) and not vals[n].bad) for n in names):
        try:
          self.fill(t, vals, "the job script (#SBATCH lines)")
        except ValueError as e:
          return str(e)
    late = self.computed_of({k: v for k, v in vals.items() if k not in self.computed}, partial=True, skip=skip)[1]
    return next((f"computed value {c} = {self.computed[c]}: {vals[n].why}" for c, n in late.items() if isinstance(vals.get(n), Unmet) and vals[n].bad), None)

  def given_by(self, opts: list[str], left: list[str], vals: dict, conf: list[str], late: list[str], settings: dict, given: dict) -> dict:
    """What some of the #SBATCH options (opts; left: those not known yet), the configuration's that count (conf; late:
    sbatch:NAME) and tasks per run say for sure: {nodes, ntasks}. settings, given: what the configuration and the point give."""
    own, rest, out = names_of(opts), names_of(left) | {long_name(k) for k in late}, {}
    have = own | names_of(conf)
    if self.tasks:
      n = self.tasks_of(vals if "--nodes" in have | rest else {"nodes": 1, **vals}, True)
      if n is None and (conf or late) and "--nodes" not in have | rest:  # (by {nodes}, through a computed value: for one)
        n = self.tasks_of(self.settle({"nodes": 1, **given}, settings), True)
      if n is not None and "--ntasks" in own and {"--nodes", "--ntasks-per-node"} & (names_of(conf) | {long_name(k) for k in late}):  # (the script's is the job's: script_of says whether they agree)
        n = resources_of(opts)["ntasks"]
      if n is not None:
        out["ntasks"] = n
        opts = opts + [f"--ntasks={n}"]
    res = resources_of(conf + opts)
    if "ntasks" not in out and ("--ntasks" in have or not self.tasks and res["ntasks_from"] and not rest & TASK_OPTIONS):  # (tasks per run not known yet: not what Slurm would take without it)
      out["ntasks"] = res["ntasks"]
    if "--nodes" in have or "--nodes" not in rest and "ntasks" in out and "--ntasks-per-node" in have and ("--ntasks" in have | names_of(opts) or by_gpus(have)):
      out["nodes"] = res["nodes"]
    return out

  def tasks_clash(self, n: int | None, opts: list[str], more=()) -> dict | None:
    """What the script's own #SBATCH lines (opts; more: --nodes of the configuration) say (resources_of) where tasks per
    run (n) is another number; None: they agree, or say none."""
    by_itself = "nodes" not in self.tasks_names() and not names_of(opts) & {"--nodes", "--ntasks"} and n is not None
    res = resources_of([*more, *opts, *([f"--ntasks={n}"] if by_itself else [])])
    src = res["ntasks_from"]
    if not src or src.startswith("--nodes (") or res["ntasks"] == n or more and src.startswith("--nodes ×") and n < res["ntasks"]:  # (on those nodes: a maximum)
      return None
    return res

  def script_of(self, values: dict, lenient=False, **how) -> dict:
    """The job script of a run (fill_script), what is wrong with it said of which one (job_said)."""
    with self.job_named():
      out = self.fill_script(values, lenient, **how)
    return {**out, "problem": out["problem"] and self.job_said(out["problem"])}

  def fill_script(self, values: dict, lenient=False, late: dict | None = None, subs: list | None = None, tree: list | None = None,
                  options=(), runvars=(), slurm=True, profiled=True) -> dict:
    """The job script of a run: {text (filled), sbatch (its options, without those shipyard sets), dropped (those),
    res {nodes, ntasks, time}, values (with {nodes} and {ntasks} of its #SBATCH lines, unless a point gives them,
    and {args}, the values used as flags), runtime (runtime_of), problem (lenient: what does not work out, though all it
    needs is known)}. late: {placeholder: [texts]} filled with those
    (e.g. {launcher}: mpirun -n {ntasks}), joined by spaces. tree: a list to put the body in as fill_blocks shows it
    (values in one run: each # shipyard: for block with its copies). options: the configuration's sbatch options (of the
    machine, its environment, the codes; as written), {sbatch:NAME} of each in the script and in values. runvars: the names in values
    that are run vars, which may use those, {ntasks} … themselves. slurm: the job gets the options (not without Slurm): those
    the #SBATCH lines do not give count for the nodes, tasks and time (counted: --name=value). profiled: no, without the
    profiler ({profile} empty, its setup left out: a run of before in repeats 2, 3, … ran so), else with it if one is set;
    in the answer: whether it is."""
    lines = self.script_text.splitlines(keepends=True)
    i = script_header_end(lines)
    head_text = "".join(lines[:i])
    per_point = (self.one_run_dep - self.one_run) if getattr(self, "one_run_dims", None) else set()  # (worked out per point)
    conf = Settings(option_values(options))
    own = set(self.one_run_dep if getattr(self, "one_run_dims", None) else ())
    own |= {k for x in subs or [] for k in x if k not in values or value_text(values[k]) != value_text(x[k])}
    for k, e in self.computed.items() if own else ():  # (in their order)
      own |= {k} if own & set(calc_names(e)) else set()
    if any(u["as"] == "flag" and u["value"] in own for u in self.uses):
      own.add("args")
    conf.own = frozenset(own)
    conf.update(self.later_vars(values, runvars, conf, own))
    for k in conf:
      if k in self.computed:
        raise ValueError(f"computed value {k}: the name of a value of the run ({{{k}}}): rename it")
    given = values = {k: v for k, v in values.items() if k not in conf}
    head, pre, waiting, count, aside = self.fill_head(head_text, values, per_point, lenient, conf, slurm)  # (waiting: computed from {nodes}, {ntasks}, not known in the #SBATCH lines)
    values = {**values, **pre}
    opts, dropped = sbatch_options(head)
    res = resources_of(count + opts)
    problem, added = None, []  # (options of the job script not in its #SBATCH lines: --ntasks of tasks per run)
    if self.tasks:  # (the study says how many: over the #SBATCH lines; Slurm is asked for them too)
      at = self.settle({"nodes": res["nodes"], **(given if count else values)}, conf, per_point)
      n = self.tasks_of(at, True)
      problem = self.tasks_why(conf, at, waiting) if n is None else None
      if problem and not lenient:
        raise ValueError(problem)
      if n is not None:
        clash = self.tasks_clash(n, opts)
        if clash and count:  # (the configuration's options give the nodes: not refused if the script's lines alone agree with it)
          clash = self.tasks_clash(n, opts, [o for o in count if o.startswith("--nodes=")])
          if clash:
            head1, pre1, *_ = self.fill_head(head_text, given, per_point, True, conf)
            alone = sbatch_options(head1)[0]
            n1 = self.tasks_of(self.settle({"nodes": resources_of(alone)["nodes"], **given, **pre1}, conf, per_point), True)
            clash = clash if self.tasks_clash(n1, alone) else None
        if clash:
          raise ValueError(f"*tasks per run* ({self.tasks}) gives {n} tasks, the job script's #SBATCH lines {clash['ntasks']} ({clash['ntasks_from']}): "
                           f"remove one of them, or make them agree")
        names = names_of(count + opts)
        if "--nodes" not in names and ("--ntasks-per-node" in names_of(count) or "nodes" not in self.tasks_names()):  # (--ntasks-per-node alone: the nodes those tasks need)
          res = resources_of(count + opts + ([] if "--ntasks" in names_of(opts) else [f"--ntasks={n}"]))
        if "--ntasks" not in names_of(opts):
          opts = opts + [f"--ntasks={n}"]
          added.append(f"--ntasks={n}")
        if n == res["ntasks"] or added or res["ntasks_from"] != "--ntasks":  # (else the script's --ntasks, which agrees but for the nodes the configuration gives)
          res.update(ntasks=n, ntasks_from=f"tasks = {self.tasks}")
    of_conf = [o for o in re.findall(r"--[a-z-]+", res["ntasks_from"] or "") if o in names_of(count)]
    if of_conf and not (self.tasks and res["ntasks_from"] == f"tasks = {self.tasks}"):
      res["ntasks_from"] += f" (the configuration's {', '.join(dict.fromkeys(of_conf))})"
    if aside:
      res["aside"] = self.aside_text(aside, conf, given)
      if res["ntasks_from"]:
        res["ntasks_from"] += res["aside"]
    vals = {"nodes": res["nodes"], "ntasks": res["ntasks"], **values}
    if self.tasks and n is None and "ntasks" not in values:  # (not a guess: what needs it does not work out)
      vals.pop("ntasks")
    self.settle(vals, conf, per_point)
    unknown = {c: n for c, n in waiting.items() if c not in vals}
    self.mark_unmet(vals, conf, unknown, lenient, LATE)
    if waiting and not lenient:  # (one not worked out: why)
      self.computed_of({k: v for k, v in vals.items() if k not in self.computed}, skip=per_point)
    early = dict(vals)  # (what needs {args} …: said so, in the launch command and the flags)
    self.mark_unmet(early, conf, unknown, True)
    for k, parts in (late or {}).items():
      early[k] = vals[k] = " ".join(x for x in (self.fill(p, early, k, lenient) for p in parts) if x.strip())
    rt = self.runtime_of(early, lenient)
    vals["args"] = rt["args"]
    on = profiled and self.profiled()
    vals["profile"] = self.profile["command"] if on else ""
    if on:
      rt["env"] += self.profile["setup"]
      rt["env_from"] += ["profile"] * len(self.profile["setup"])
    self.settle(vals, conf, per_point, frozenset())  # (with {args}, {profile}, {launcher})
    self.mark_unmet(vals, conf, unknown, lenient)
    if slurm and "sbatch:time" in vals and "--time" not in names_of(opts) and not isinstance(vals["sbatch:time"], Unmet):
      res["time"] = value_text(vals["sbatch:time"])
    problem = problem or (self.head_why(head_text, vals, options, per_point) if lenient else None)
    points = None
    if getattr(self, "one_run_dims", None):  # (values in one run: its points, subs; the blocks once per value)
      body, points = self.fill_blocks(lines[i:], i, {**vals, **self.env_tokens()}, subs or [], lenient, tree,
                                      Settings({k: x for k, x in conf.items() if isinstance(vals[k], Unmet) and not k.startswith("sbatch:")}))
      text = head + body
    else:
      text = head + self.fill("".join(lines[i:]), {**vals, **self.env_tokens()}, "job script", lenient)  # ({env}: put_env)
    text = drop_skipped(text)  # (the lines of blocks not written into these runs)
    return {"text": text if text.endswith("\n") else text + "\n", "sbatch": opts, "dropped": dropped, "res": res, "counted": count,
            "values": vals, "runtime": rt, "added": added, "problem": problem, "profiled": on,
            "points": [{k: x[k] for k in self.computed if k in x and k in per_point} for x in points] if points is not None else None}

  def fill_blocks(self, lines: list[str], at: int, vals: dict, subs: list[dict], lenient=False, tree: list | None = None,
                  runvars: dict | None = None) -> tuple[str, list[dict]]:
    """The body of a job script with values in one run: a # shipyard: for block once per value (its lines with that
    value's placeholders, after a comment naming it); outside one, such a value is all its values (of the points
    there), separated by spaces; so is a computed value worked out of them. {args} and {NAME[i]}, {a * b} of such a
    value only where it has one value. tree: a list to put the body in for the page (ph_tokens of each line; a block:
    {"block": {n, head, end, raw (its lines as written, ph_tokens), copies [{label, items}]}}). runvars: the run vars (as
    written) that are not the run's, worked out of each point's values."""
    runvars = runvars or Settings()
    base = {k: v for k, v in vals.items() if k not in self.computed and k not in runvars}
    points = []
    for sv in subs:
      x = {**base, **sv}
      if runvars:
        self.settle(x, runvars, wait=frozenset(("args",)))
        self.mark_unmet(x, runvars, {}, True)
      x.update(self.computed_of({k: v for k, v in x.items() if k not in self.computed}, partial=lenient)[0])
      x["args"] = self.runtime_of(x, lenient)["args"]
      if any(isinstance(x[k], Unmet) for k in runvars):  # (those of {args})
        x = {k: v for k, v in x.items() if k not in runvars or not isinstance(v, Unmet)}
        self.settle(x, runvars, wait=frozenset())
        self.mark_unmet(x, runvars, {}, True)
      points.append(x)
    vary = set(self.one_run) | set(runvars) | set().union(*subs) | {k for k in set().union(*points) if k not in vals or len({json.dumps(x.get(k), default=str) for x in points}) > 1} if points else set(self.one_run)  # (and the points' own: {point_dir}, {CODE.env} of its build …, also of one point: {point_dir} of the run is its directory, of a point the point's)
    groups = {n: dim for dim in self.one_run_dims for n in dim}

    def here(ctx):
      v, multi = dict(vals), set()
      for k in vary:
        xs = list(dict.fromkeys(value_text(x[k]) for x in ctx if k in x))
        if len(xs) == 1:
          v[k] = next(x[k] for x in ctx if k in x)
        elif xs and any(isinstance(x.get(k), Unmet) for x in ctx):  # (one that does not work out: why, where it is used)
          v[k] = next(x[k] for x in ctx if isinstance(x.get(k), Unmet))
        elif xs:
          v[k], multi = " ".join(xs), multi | {k}
        else:
          v.pop(k, None)
      return v, multi

    def one_line(line, ctx, n):
      v, multi = here(ctx)
      for m in ANY_PH.finditer(line):
        names = {x for x, _ in EXPR_NAME.findall(m[2])} if m[2] is not None else {m[4]} if m[4] is not None and (m[5] is not None or m[4] == "args") else set()
        bad = sorted(names & multi)
        if bad and not lenient:
          what = "{args} (the flags)" if bad == ["args"] else ", ".join("{" + b + "}" for b in bad)
          raise ValueError(f"the job script, line {n}: {m[0]}: {what} has several values here (in one run): only inside a "
                           f"# shipyard: for {next((b for b in bad if b in groups), sorted(self.one_run)[0])} block")
      return self.fill(line, v, f"job script, line {n}", lenient)

    def render(nodes, ctx, n0):
      out, n = [], n0
      for x in nodes:
        if isinstance(x, str):
          n += 1
          out.append(one_line(x, ctx, n))
          continue
        ind = x["line"][:len(x["line"]) - len(x["line"].lstrip())]
        code = next((nm for nm in x["names"] if nm in self.block_codes()), None)
        if code:  # (# shipyard: for CODE: once per build of the code, its {CODE.env}, {CODE.prefix} …)
          combos = {}
          for c in ctx:
            if (c.get("code") or self.code) == code:  # (one code: no value code)
              combos.setdefault(value_text(c.get("variant", "")), []).append(c)
          for val, part in combos.items():
            out.append(f"{ind}# {code}:{val}\n")
            out += render(x["body"], part, x["n"])
          n = x["end"]
          continue
        names = list(dict.fromkeys(m for nm in x["names"] for m in groups.get(nm, [nm])))
        combos = {}
        for c in ctx:
          combos.setdefault(tuple(value_text(c.get(k, "")) for k in names), []).append(c)
        for key, part in combos.items():
          out.append(f"{ind}# {', '.join(f'{k}={val}' for k, val in zip(names, key))}\n")
          out += render(x["body"], part, x["n"])
        n = x["end"]
      return out

    def as_written(nodes):
      return "".join(drop_skipped(x) if isinstance(x, str) else x["line"] + as_written(x["body"]) + x["line"][:len(x["line"]) - len(x["line"].lstrip())]
                     + "# shipyard: end\n" for x in nodes)

    def same(ctx):  # (the values the same in each copy: a block as written shows those, the others as written)
      v, multi = here(ctx)
      return {k: x for k, x in v.items() if k not in multi and not (isinstance(x, str) and "\x00shipyard-env" in x)}

    def items(nodes, ctx):  # (the page's view: as render, each block with its copies and as written)
      out = []
      for x in nodes:
        if isinstance(x, str):
          if SKIP_LINE not in x:
            out += ph_tokens(x, here(ctx)[0])
          continue
        ind = x["line"][:len(x["line"]) - len(x["line"].lstrip())]
        code = next((nm for nm in x["names"] if nm in self.block_codes()), None)
        combos = {}
        if code:
          for c in ctx:
            if (c.get("code") or self.code) == code:
              combos.setdefault(f"{code}:{value_text(c.get('variant', ''))}", []).append(c)
        else:
          names = list(dict.fromkeys(m for nm in x["names"] for m in groups.get(nm, [nm])))
          for c in ctx:
            combos.setdefault(", ".join(f"{k}={value_text(c.get(k, ''))}" for k in names), []).append(c)
        out.append({"block": {"n": x["n"], "head": x["line"], "end": f"{ind}# shipyard: end\n",
                              "raw": ph_tokens(as_written(x["body"]), same(ctx)),
                              "copies": [{"label": f"{ind}# {k}\n", "items": items(x["body"], part)} for k, part in combos.items()]}})
      return out
    nodes = script_blocks(lines, at)
    text = "".join(render(nodes, points, at))
    if tree is not None:
      tree += items(nodes, points)
    return text, points

  def computed_of(self, values: dict, partial=False, skip=()) -> tuple[dict, dict]:
    """The study's computed values of a run ({name: number or grid text}, in their order) and, partial, those not
    worked out for a value not there (yet): {name: the value it needs}. Not partial: that is an error too. skip:
    those not worked out here (of values in one run: per point)."""
    out, late = {}, {}
    for k, expr in self.computed.items():
      if k in skip:
        continue
      if k in values and k not in out:
        raise ValueError(f"computed value {k}: the name of a value of the run ({{{k}}}): rename it")
      try:
        out[k] = grid_text(calc(expr, {**values, **out}))
      except UnknownName as e:
        if not partial:
          raise ValueError(f"computed value {k} = {expr}: {e}" + (" (a computed value before it that is not worked out)" if e.name in self.computed else "")) from None
        late[k] = late.get(e.name, e.name)
      except ValueError as e:
        raise ValueError(f"computed value {k} = {expr}: {e}") from None
    return out, late

  def tasks_names(self) -> set[str]:
    """The values tasks per run uses ({gpus} * 2, or gpus * 2)."""
    return ph_names(self.tasks) | set(calc_names(ANY_PH.sub("1", self.tasks)))

  def tasks_of(self, values: dict, lenient=False) -> int | None:
    """The number of tasks of a run (tasks = "{gpus} * 2", "min({n}, prod({g}))": the arithmetic of placeholders, in
    the braces or around them); None if it cannot be worked out yet (lenient)."""
    text = self.fill(self.tasks, values, "*tasks per run*", lenient)
    try:
      if ANY_PH.search(text):
        raise ValueError(f"{text}: a value not known")
      v = calc(text, values)
      if not isinstance(v, (int, float)) or v != int(v) or v < 1:
        raise ValueError(f"{text} = {grid_text(v)}: not a whole number of 1 or more")
    except (ValueError, ZeroDivisionError, TypeError) as e:
      if lenient:
        return None
      raise ValueError(f"*tasks per run* ({self.tasks}): {e}") from None
    return int(v)

  @staticmethod
  def node_hours(res: dict) -> float | None:
    h = time_hours_or_none(res.get("time"))
    return None if h is None else int(res.get("nodes", 1)) * h
