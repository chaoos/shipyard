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
from .exprs import UnknownName, grid_text, calc, calc_names, expr_value, unknown_ph
from .script import (script_blocks, SKIP_LINE, drop_skipped, script_header_end, sbatch_options, sbatch_templates, option_values,
                     resources_of, ph_names, ph_tokens)
from .envs import env_token


# what the number of tasks is counted from (resources_of)
TASK_OPTIONS = {"--nodes", "--ntasks", "--ntasks-per-node", "--gpus", "--gpus-per-node", "--gpus-per-task"}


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
    tv = getattr(self, "try_values", None) or {}  # (a trial of some values only: the points of those)
    for cv, combo in itertools.product(self.lead_pairs(), itertools.product(*lead.values(), *self.axes.values())):
      for row in rows:
        axes = cv | dict(zip(names, combo)) | row
        if tv and any(n in axes and axes[n] not in vs for n, vs in tv.items()):
          continue
        p, problem = dict(axes), None
        try:
          self.derive(p)
          q = self.hook("point", dict(p))
          if q is False:
            continue
          if q is not None:
            p = dict(q)
          problem = self.hook("check", dict(p)) or None
        except ValueError as e:
          problem = str(e).removeprefix(f"{self.name}: ")
        key = json.dumps({k: axes[k] for k in sorted(axes)}, sort_keys=True)
        out.append({"values": p, "axes": axes, "key": key, "slug": self.slug(axes), "problem": problem})
        if problem:
          problems.append(f"{self.slug(axes)}: {problem}")
    return out, problems

  def derive(self, p: dict):
    """The scaling: {OVER} the count (a grid: its product, and {OVER_grid}); strong: {size} is the whole problem,
    {local_size} = size / count (per direction for a grid: it must divide); weak: {local_size} is the problem per
    one, {size} = local_size × count."""
    sc = self.scaling
    if not sc:
      return
    over, strong = sc["over"], sc["kind"] == "strong"
    grid = counts_of(p[over], over)
    count = 1
    for g in grid:
      count *= g
    p[over] = count
    p[f"{over}_grid"] = "x".join(map(str, grid))  # (always: a count alone is a grid of one)
    given = "size" if strong else "local_size"
    s = [number(x, given) for x in grid_parts(p[given], given, "a number or a grid (256x256x256)")]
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
      raise ValueError(f"{given} {size_value(s)} has {len(s)} dimensions: give {over} as grids of {len(s)} "
                       f"(e.g. {eg}): how the problem is split")
    if strong:
      if any(not isinstance(n, int) or n % g for n, g in zip(s, grid)):
        raise ValueError(f"size {size_value(s)} does not split evenly over {over} {'x'.join(map(str, grid))}")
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
        raise ValueError(f"{where}: unknown placeholder {{{name}}} (known: {', '.join(sorted(values))}; "
                         f"{{{{{name}}}}} writes {{{name}}} itself; a shell variable is ${{NAME}})")
      v = values[name]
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

  def config_options(self, conf: dict, vals: dict, lenient=False) -> dict:
    """{sbatch:NAME: value} of the configuration's sbatch options (conf: option_values) not in vals yet whose own
    placeholders are all known."""
    out = {}
    for k, text in conf.items():
      if k in vals or ph_names(text) - set(vals):
        continue
      try:
        out[k] = self.fill(text, vals, "sbatch")
      except ValueError:
        if not lenient:
          raise
    return out

  def fill_head(self, text: str, values: dict, skip=(), lenient=False, conf: dict | None = None) -> tuple[str, dict, dict]:
    """The #SBATCH lines filled in, with (computed_of, and config_options of conf) the values worked out for them and the
    computed ones still waiting. {nodes} and {ntasks} in one of them, or a value computed from them: what the other lines
    and tasks per run give, in any order (tasks = 8: --ntasks-per-node={min(ntasks, prod(g))}); never a guess: nothing
    gives it, an error."""
    conf = conf or {}
    lines, known = text.splitlines(keepends=True), {}
    sb = [(i, x) for i, x in enumerate(lines) if x.startswith("#SBATCH")]
    while True:
      pre, waiting = self.computed_of({**known, **values}, partial=True, skip=skip)
      vals = {**known, **values, **pre}
      left = [(i, x) for i, x in sb if ph_names(x) - set(vals)]  # (lines that need a value not known yet)
      opts = sbatch_options("".join(self.fill(x, vals, "job script (#SBATCH lines)", lenient) for i, x in sb if (i, x) not in left))[0]
      more = {k: v for k, v in self.given_by(opts, sbatch_templates("".join(x for _, x in left)), vals).items()
              if k not in known and k not in self.computed}
      more.update(self.config_options(conf, vals, lenient))
      if not more:
        break
      known.update(more)
    if not left:  # (a comment there may name them too: as in the script's body)
      res = resources_of(opts)
      vals = {"nodes": res["nodes"], "ntasks": res["ntasks"], **vals}
    elif not lenient:
      for i, x in left:
        for n in sorted(ph_names(x) - set(vals)):
          need, seen = n, set()  # (through computed values and options of the configuration, to what is missing)
          while need not in seen and (need in waiting or need in conf):
            seen.add(need)
            need = waiting.get(need) or next(iter(sorted(ph_names(conf[need]) - set(vals))), need)
          if need in ("nodes", "ntasks"):
            raise ValueError(f"the job script, line {i + 1}: {{{n}}}" + (f" is computed from {{{need}}}, and" if need != n else ":") + " nothing else gives "
                             + ("the number of nodes: #SBATCH --nodes in another line" if need == "nodes" else
                                "the number of tasks: set *tasks per run*, or #SBATCH --ntasks in another line"))
          if n in conf:  # (set there, but not worked out)
            raise ValueError(f"the job script, line {i + 1}: {{{n}}} is {conf[n]} in the configuration's sbatch options: "
                             + (f"it needs itself ({{{need}}})" if need in conf else unknown_ph(need, vals)))
          if need.startswith("sbatch:"):
            raise ValueError(f"the job script, line {i + 1}: " + (f"{{{n}}} is computed from {{{need}}}: " if need != n else "") + unknown_ph(need, vals))
          m = next((m for m in ANY_PH.finditer(x) if m[2] is not None and re.search(r"[A-Za-z_]\w*\s*\(", m[2]) and n in ph_names(m[0])), None)
          if m:  # (a function of no value of the run: else it went to Slurm as written)
            raise ValueError(f"the job script, line {i + 1}: {m[0]}: unknown placeholder {{{n}}}")
    return self.fill("".join(lines), vals, "job script (#SBATCH lines)", lenient), {**pre, **{k: vals[k] for k in conf if k in vals}}, waiting

  def given_by(self, opts: list[str], left: list[str], vals: dict) -> dict:
    """What some of the #SBATCH options (opts; left: those not known yet) and tasks per run say for sure: {nodes, ntasks}."""
    names = lambda os: {o.split("=", 1)[0] for o in os}  # noqa: E731
    have, rest, out = names(opts), names(left), {}
    if self.tasks:
      n = self.tasks_of(vals if "--nodes" in have | rest else {"nodes": 1, **vals}, True)
      if n is not None:
        out["ntasks"] = n
        opts = opts + [f"--ntasks={n}"]
    res = resources_of(opts)
    if "ntasks" not in out and ("--ntasks" in have or res["ntasks_from"] and not rest & TASK_OPTIONS):
      out["ntasks"] = res["ntasks"]
    if "--nodes" in have or "--nodes" not in rest and "ntasks" in out and "--ntasks-per-node" in have and "--ntasks" in names(opts):
      out["nodes"] = res["nodes"]
    return out

  def script_of(self, values: dict, lenient=False, late: dict | None = None, subs: list | None = None, tree: list | None = None,
                options=()) -> dict:
    """The job script of a run: {text (filled), sbatch (its options, without those shipyard sets), dropped (those),
    res {nodes, ntasks, time}, values (with {nodes} and {ntasks} of its #SBATCH lines, unless a point gives them,
    and {args}, the values used as flags), runtime (runtime_of)}. late: {placeholder: [texts]} filled with those
    (e.g. {launcher}: mpirun -n {ntasks}), joined by spaces. tree: a list to put the body in as fill_blocks shows it
    (values in one run: each # shipyard: for block with its copies). options: the configuration's sbatch options (of the
    machine, its environment, the codes; as written), {sbatch:NAME} of each in the script and in values."""
    conf = option_values(options)
    lines = self.script_text.splitlines(keepends=True)
    i = script_header_end(lines)
    head_text = "".join(lines[:i])
    per_point = (self.one_run_dep - self.one_run) if getattr(self, "one_run_dims", None) else set()  # (worked out per point)
    head, pre, waiting = self.fill_head(head_text, values, per_point, lenient, conf)  # (waiting: computed from {nodes}, {ntasks}, not known in the #SBATCH lines)
    values = {**values, **pre}
    opts, dropped = sbatch_options(head)
    res = resources_of(opts)
    added = []  # (options of the job script not in its #SBATCH lines: --ntasks of tasks per run)
    if self.tasks:  # (the study says how many: over the #SBATCH lines; Slurm is asked for them too)
      at = {"nodes": res["nodes"], **values}
      n = self.tasks_of({**at, **self.config_options(conf, at, True)}, lenient)
      if n is not None and "nodes" not in self.tasks_names() and not any(o.startswith("--nodes=") for o in opts):
        res = resources_of(opts + ([] if any(o.startswith("--ntasks=") for o in opts) else [f"--ntasks={n}"]))  # (--ntasks-per-node alone: the nodes those tasks need)
      src = res["ntasks_from"]
      if n is not None and src and not src.startswith("--nodes (") and res["ntasks"] != n:
        raise ValueError(f"*tasks per run* ({self.tasks}) gives {n} tasks, the job script's #SBATCH lines {res['ntasks']} ({src}): "
                         f"remove one of them, or make them agree")
      if n is not None:
        res.update(ntasks=n, ntasks_from=f"tasks = {self.tasks}")
        if not any(o.split("=", 1)[0] == "--ntasks" for o in opts):
          opts = opts + [f"--ntasks={n}"]
          added.append(f"--ntasks={n}")
    vals = {"nodes": res["nodes"], "ntasks": res["ntasks"], **values}
    known = -1
    while (waiting or conf) and len(vals) != known:  # (the computed values and the configuration's options that need {nodes}, {ntasks}, or each other)
      known = len(vals)
      vals.update(self.computed_of({k: v for k, v in vals.items() if k not in self.computed}, partial=True, skip=per_point)[0])
      vals.update(self.config_options(conf, vals, lenient))
    if waiting and not lenient:  # (one not worked out: why)
      self.computed_of({k: v for k, v in vals.items() if k not in self.computed}, skip=per_point)
    for k, parts in (late or {}).items():
      vals[k] = " ".join(x for x in (self.fill(p, vals, k, lenient) for p in parts) if x.strip())
    rt = self.runtime_of(vals, lenient)
    vals["args"] = rt["args"]
    on = self.profiled(values.get("repeat", 1))
    vals["profile"] = self.profile["command"] if on else ""
    if on:
      rt["env"] += self.profile["setup"]
      rt["env_from"] += ["profile"] * len(self.profile["setup"])
    points = None
    if getattr(self, "one_run_dims", None):  # (values in one run: its points, subs; the blocks once per value)
      body, points = self.fill_blocks(lines[i:], i, {**vals, **self.env_tokens()}, subs or [], lenient, tree)
      text = head + body
    else:
      text = head + self.fill("".join(lines[i:]), {**vals, **self.env_tokens()}, "job script", lenient)  # ({env}: put_env)
    text = drop_skipped(text)  # (the lines of blocks not written into these runs)
    return {"text": text if text.endswith("\n") else text + "\n", "sbatch": opts, "dropped": dropped, "res": res,
            "values": vals, "runtime": rt, "added": added,
            "points": [{k: x[k] for k in self.computed if k in x and k in per_point} for x in points] if points is not None else None}

  def fill_blocks(self, lines: list[str], at: int, vals: dict, subs: list[dict], lenient=False, tree: list | None = None) -> tuple[str, list[dict]]:
    """The body of a job script with values in one run: a # shipyard: for block once per value (its lines with that
    value's placeholders, after a comment naming it); outside one, such a value is all its values (of the points
    there), separated by spaces; so is a computed value worked out of them. {args} and {NAME[i]}, {a * b} of such a
    value only where it has one value. tree: a list to put the body in for the page (ph_tokens of each line; a block:
    {"block": {n, head, end, raw (its lines as written, ph_tokens), copies [{label, items}]}})."""
    base = {k: v for k, v in vals.items() if k not in self.computed}
    points = []
    for sv in subs:
      x = {**base, **sv}
      x.update(self.computed_of({k: v for k, v in x.items() if k not in self.computed}, partial=lenient)[0])
      x["args"] = self.runtime_of(x, lenient)["args"]
      points.append(x)
    vary = set(self.one_run) | set().union(*subs) | {k for k in set().union(*points) if k not in vals or len({json.dumps(x.get(k), default=str) for x in points}) > 1} if points else set(self.one_run)  # (and the points' own: {point_dir}, {CODE.env} of its build …, also of one point: {point_dir} of the run is its directory, of a point the point's)
    groups = {n: dim for dim in self.one_run_dims for n in dim}

    def here(ctx):
      v, multi = dict(vals), set()
      for k in vary:
        xs = list(dict.fromkeys(value_text(x[k]) for x in ctx if k in x))
        if len(xs) == 1:
          v[k] = next(x[k] for x in ctx if k in x)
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
          n = x["n"] + sum(1 for _ in x["body"])
          continue
        names = list(dict.fromkeys(m for nm in x["names"] for m in groups.get(nm, [nm])))
        combos = {}
        for c in ctx:
          combos.setdefault(tuple(value_text(c.get(k, "")) for k in names), []).append(c)
        for key, part in combos.items():
          out.append(f"{ind}# {', '.join(f'{k}={val}' for k, val in zip(names, key))}\n")
          out += render(x["body"], part, x["n"])
        n = x["n"] + sum(1 for _ in x["body"])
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
