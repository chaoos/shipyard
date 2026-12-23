"""Environments of runs (of one build or several): env placeholders and env blocks."""

from __future__ import annotations
import re
import shlex
from collections import Counter

from ..params import split_instance
from .keys import ENV_TOKEN, ENV_PH, CODE_ENV_PH, BUILD_PH, SLOT_ENV_PH, ONE_BUILD_PH, CODE_NAME
from .script import BLOCK_FOR, BLOCK_END, SKIP_LINE, script_header_end


def multi_inst(insts) -> str:
  """The instance of a run of several builds (a run group): each build's, CODE:INSTANCE|CODE:INSTANCE (a code
  twice: two of its variants). insts: {code: instance} or [(code, instance)]."""
  return "|".join(f"{c}:{i}" for c, i in (insts.items() if isinstance(insts, dict) else insts))


def split_multi(inst) -> list[tuple[str, str]] | None:
  """[(code, instance)] of a run of several builds (a run group; of one of them: CODE:INSTANCE|, a run of
  some of its points only); None: a run of one."""
  if not inst or "|" not in inst:
    return None
  return [tuple(x.split(":", 1)) for x in inst.split("|") if x]


def build_slots(pairs, several=()) -> list[tuple[str, str, str]]:
  """[(slot, code, instance)] of a run of several builds: the slot names each build, its code (one build of the
  code in the run) or CODE:VARIANT (several: each a variant of it; or its run group has several, several: those
  codes, a run of some of them only)."""
  n = Counter(c for c, _ in pairs)
  return [(c if n[c] == 1 and c not in several else f"{c}:{split_instance(i)[0]}", c, i) for c, i in pairs]


def build_id(code: str, variant: str) -> str:
  """A build of a study by name (run groups): CODE:VARIANT."""
  return f"{code}:{variant}"


def env_token(code: str | None = None) -> str:
  """What {env} ({CODE.env}: of that code, in a run of several codes) is until put_env puts its lines in."""
  return ENV_TOKEN if code is None else f"\x00shipyard-env:{code}\x00"


def block_lines(lines: list[str], at: int = 0) -> list[list[str]]:
  """The names of the # shipyard: for blocks each line is in (innermost last)."""
  out, stack = [], []
  for x in lines[at:]:
    m = BLOCK_FOR.match(x.rstrip("\r\n"))
    if m:
      stack.append([y for y in re.split(r"[,\s]+", m[1]) if y])
    elif BLOCK_END.match(x.rstrip("\r\n")) and stack:
      stack.pop()
    out.append([n for names in stack for n in names])
  return out


def codes_env_problem(text: str, codes: list[str], several=(), builds=(), all_codes=()) -> str | None:
  """What is wrong with the environments of a job script whose runs run several builds (None: nothing): each code
  its {CODE.env} on a line of its own, before the first line that runs its build ({CODE.build}, {CODE.prefix}),
  which some line does; no {env}, {prefix}, {build} or {src} without the code (which one's?). several: the codes
  with several builds in each run (several variants): their placeholders only in a # shipyard: for CODE block
  (written once per build), each block with its {CODE.env} before it runs the build; or each build by name,
  {CODE:VARIANT.env} before {CODE:VARIANT.prefix} (builds: [(code, variant)] of the runs)."""
  lines = text.splitlines()
  i0 = script_header_end(lines)
  inside = [[]] * i0 + block_lines(lines, i0)
  i = script_header_end(lines)
  if any(ENV_PH.search(x) or SLOT_ENV_PH.search(x) for x in lines[:i]):
    return "the job script: the environments ({CODE.env}) are not for the #SBATCH lines: each on a line of its own below them"
  body = [(n, lines[n]) for n in range(i, len(lines)) if not lines[n].lstrip().startswith("#")]
  for n, x in body:
    if ENV_PH.search(x):
      return (f"the job script, line {n + 1}: {{env}}: each run runs several builds (a run group: {', '.join(codes)}), each "
              f"with its own environment: {', '.join('{' + c + '.env}' for c in codes)} instead")
    m = BUILD_PH.search(x)
    if m:
      return (f"the job script, line {n + 1}: {{{m[1]}}}: each run has several builds (a run group: {', '.join(codes)}): which one's? "
              f"{' or '.join('{' + c + '.' + m[1] + '}' for c in codes)}")
    m = CODE_ENV_PH.search(x)
    if m and m[1] not in codes:
      return other_code_problem(n, m[0], m[1], f"the runs of {' + '.join(f'{c}:{v}' for c, v in builds) or ', '.join(codes)}") if m[1] in all_codes else \
        f"the job script, line {n + 1}: {{{m[1]}.env}}: {m[1]} is not a code of the study ({', '.join(codes)})"
    for m in ONE_BUILD_PH.finditer(x):  # ({CODE:VARIANT.…}: a build of these runs, of a code with several here)
      if m[1] not in codes and m[1] in all_codes:
        return other_code_problem(n, m[0], m[1], f"the runs of {' + '.join(f'{c}:{v}' for c, v in builds) or ', '.join(codes)}")
      if m[1] not in codes:
        return f"the job script, line {n + 1}: {m[0]}: {m[1]} is not a code of these runs ({', '.join(codes)})"
      if (m[1], m[2]) not in builds:
        return (f"the job script, line {n + 1}: {m[0]}: {m[1]}:{m[2]} is not a build of these runs (they run "
                f"{', '.join(f'{c}:{v}' for c, v in builds)})")
      if m[1] not in several:
        return f"the job script, line {n + 1}: {m[0]}: these runs have one build of {m[1]}: {{{m[1]}.{m[3]}}}"
  for c in several:
    named = [(n, m) for n in range(i0, len(lines)) if not lines[n].lstrip().startswith("#")
             for m in ONE_BUILD_PH.finditer(lines[n]) if m[1] == c]  # ({CODE:VARIANT.…}: each build by name)
    if named:
      if any(c in inside[n] for n, _ in named):
        n, m = next((n, m) for n, m in named if c in inside[n])
        return (f"the job script, line {n + 1}: {m[0]} inside a # shipyard: for {c} block (written once per build): there "
                f"{{{c}.{m[3]}}}, that build's")
      if any(BLOCK_FOR.match(x) and c in re.split(r"[,\s]+", BLOCK_FOR.match(x)[1]) for x in lines[i0:]):
        return (f"the job script: the builds of {c} either in a # shipyard: for {c} block (once per build) or each by name "
                f"({{{c}:VARIANT.env}} …), not both")
      for v in [v for x, v in builds if x == c]:
        b = f"{c}:{v}"
        at = [n for n, m in named if m[2] == v and m[3] == "env"]
        runs = [n for n, m in named if m[2] == v and m[3] in ("prefix", "build")]
        if not runs:
          return (f"the job script runs nothing of {b} (each build of {c} by name: a line {{{b}.env}}, then e.g. "
                  f"{{launcher}} {{{b}.prefix}}/bin/program)")
        if not at:
          return f"the job script loads no environment of {b}: a line {{{b}.env}} before its first launch (line {runs[0] + 1})"
        bad = next((n for n in at if lines[n].strip() != f"{{{b}.env}}"), None)
        if bad is not None:
          return f"the job script, line {bad + 1}: {{{b}.env}} stands on a line of its own (it is several lines)"
        if runs[0] < at[0]:
          return f"the job script, line {runs[0] + 1} runs {b} before its environment is loaded ({{{b}.env}} on line {at[0] + 1})"
    own = re.compile(rf"(?<![$\{{]){{{re.escape(c)}\.(env|prefix|build|src|variant)}}")
    blocks, cur = [], None
    for n in range(i0, len(lines)):
      if BLOCK_FOR.match(lines[n]) and c in inside[n] and c not in (inside[n - 1] if n else []):
        cur = {"start": n, "env": [], "runs": []}
        blocks.append(cur)
      m = own.search(lines[n])
      if not m or lines[n].lstrip().startswith("#"):
        continue
      if c not in inside[n]:
        return (f"the job script, line {n + 1}: {m[0]}: each run has several builds of {c} (several variants): which one's? "
                f"{' or '.join(f'{{{c}:{v}.{m[1]}}}' for x, v in builds if x == c) or f'{{{c}:VARIANT.{m[1]}}}'}, or inside a "
                f"# shipyard: for {c} block (written once per build, {m[0]} that build's)")
      if m[1] == "env":
        cur["env"].append(n)
      if re.search(rf"(?<![$\{{]){{{re.escape(c)}\.(?:prefix|build)}}", lines[n]):
        cur["runs"].append(n)
    if named:
      continue
    if not any(b["runs"] for b in blocks):
      ex = next((f"{c}:{v}" for x, v in builds if x == c), f"{c}:VARIANT")
      return (f"the job script runs nothing of {c}: each of its builds by name ({{{ex}.env}}, then e.g. {{launcher}} "
              f"{{{ex}.prefix}}/bin/program), or a # shipyard: for {c} block (once per build of {c}) with {{{c}.env}} and "
              f"e.g. {{launcher}} {{{c}.prefix}}/bin/program")
    for b in blocks:
      if b["runs"] and not b["env"]:
        return f"the job script, line {b['start'] + 1}: the # shipyard: for {c} block runs {c} but loads no environment: a line {{{c}.env}} before its first launch"
      bad = next((n for n in b["env"] if lines[n].strip() != f"{{{c}.env}}"), None)
      if bad is not None:
        return f"the job script, line {bad + 1}: {{{c}.env}} stands on a line of its own (it is several lines)"
      if b["runs"] and b["runs"][0] < b["env"][0]:
        return f"the job script, line {b['runs'][0] + 1} runs {c} before its environment is loaded ({{{c}.env}} on line {b['env'][0] + 1})"
  for c in [c for c in codes if c not in several]:
    at = [n for n, x in body if any(m[1] == c for m in CODE_ENV_PH.finditer(x))]
    runs = [n for n, x in body if re.search(rf"(?<![$\{{]){{{re.escape(c)}\.(?:prefix|build)}}", x)]
    if not runs:
      return f"the job script runs nothing of {c} (each run has its build: e.g. {{launcher}} {{{c}.prefix}}/bin/program)"
    if not at:
      return (f"the job script loads no environment of {c}: add a line {{{c}.env}} before its first launch (line {runs[0] + 1}; "
              f"it is the build's env.sh and the run settings of machine, environment, code and study); until then its runs are not submitted")
    bad = next((n for n in at if lines[n].strip() != f"{{{c}.env}}"), None)
    if bad is not None:
      return f"the job script, line {bad + 1}: {{{c}.env}} stands on a line of its own (it is several lines)"
    if runs[0] < at[0]:
      return (f"the job script, line {runs[0] + 1} runs {c} before its environment is loaded ({{{c}.env}} on line {at[0] + 1}): "
              f"move {{{c}.env}} above it")
  return None


def env_levels(text: str, several=()) -> list[str]:
  """Warnings: two environments ({CODE.env}) loaded in the same shell (one after the other: the second over the
  first, its modules and variables mixed in); each in a subshell of its own, ( … ), keeps them apart. several: the
  codes with several builds in a run: their # shipyard: for CODE block is written once per build, so its {CODE.env}
  needs a subshell inside the block."""
  stack, seen, out, k, opened = [0], {}, [], 0, {}
  for n, line in enumerate(text.splitlines()):
    x = line.strip()
    m = BLOCK_FOR.match(line)
    if m:
      for c in re.split(r"[,\s]+", m[1]):
        if c in several:
          opened[c] = len(stack)
    elif BLOCK_END.match(line):
      opened = {c: d for c, d in opened.items() if d != len(stack)} if opened else opened
    if x.startswith("#"):
      continue
    for e in SLOT_ENV_PH.finditer(line):
      if e[1] in opened and len(stack) == opened[e[1]]:
        out.append(f"the job script, line {n + 1}: {{{e[1]}.env}} is loaded once per build of {e[1]} (# shipyard: for {e[1]}), each in "
                   f"the same shell as the one before: inside the block, a subshell around it and its launch (a line ( before, ) after)")
    if x.startswith(")"):
      if len(stack) > 1:
        stack.pop()
      x = x[1:].strip()
    for m in SLOT_ENV_PH.finditer(line):
      where = tuple(stack)
      for c, (other, ln) in seen.items():
        if other == where and c != m[1]:
          out.append(f"the job script, line {n + 1}: {{{m[1]}.env}} is loaded in the same shell as {{{c}.env}} (line {ln}): "
                     f"the environment of {c} is still there (modules, variables); give each a subshell of its own: ( … )")
      seen[m[1]] = (where, n + 1)
    if x == "(" or x.endswith("(") and not x.endswith("$(") or x.startswith("( "):
      k += 1
      stack.append(k)
      if x.endswith(")"):
        stack.pop()
  return out
LAUNCH_PH = re.compile(rf"(?<![$\{{])\{{(?:launcher|srun|prefix|build|{CODE_NAME}(?::[\w-]+)?\.(?:prefix|build))\}}")


def other_code_problem(n: int, ph: str, code: str, runs: str) -> str:
  return (f"the job script, line {n + 1}: {ph}: {runs} have no build of {code}: {code}'s lines in a # shipyard: for {code} block "
          f"(… # shipyard: end), written only into the runs that have a build of {code}")


def env_problem(text: str, codes=(), own: str | None = None) -> str | None:
  """What is wrong with the {env} of a job script (None: nothing): none at all, in the #SBATCH lines, not on a line
  of its own, or after a line that launches ({launcher}, a program of a build). codes: the study's; own: the code
  of the build that runs alone: another's environment outside its block ({CODE.env}: these runs have none)."""
  lines = text.splitlines()
  i = script_header_end(lines)
  for n in range(i, len(lines)):
    if lines[n].lstrip().startswith("#"):
      continue
    m = next((m for m in SLOT_ENV_PH.finditer(lines[n]) if m[1].split(":")[0] in codes and m[1].split(":")[0] != own), None)
    if m:
      return other_code_problem(n, m[0], m[1].split(":")[0], f"the runs of {own} alone" if own else "these runs")
  if any(ENV_PH.search(x) for x in lines[:i]):
    return "the job script: {env} (the environment of the run) is not for the #SBATCH lines: put it on a line of its own below them"
  at = [n for n in range(i, len(lines)) if ENV_PH.search(lines[n])]
  if not at:
    return ("the job script loads no environment: add a line {env} before the first launch (it is the build's env.sh and the "
            "run settings of machine, environment, code and study); until then its runs are not submitted")
  bad = next((n for n in at if lines[n].strip() != "{env}"), None)
  if bad is not None:
    return f"the job script, line {bad + 1}: {{env}} stands on a line of its own (it is several lines)"
  first = next((n for n in range(i, len(lines)) if LAUNCH_PH.search(lines[n]) and not lines[n].lstrip().startswith("#")), None)
  if first is not None and first < at[0]:
    return (f"the job script, line {first + 1} launches before the environment is loaded ({{env}} on line {at[0] + 1}): "
            "move {env} above it")
  return None


def env_block(env_sh: str, run_env: list[str], requires: list[str], code: str | None = None) -> list[str]:
  """The lines {env} is: the build's env.sh, the run settings, a stop if a variable they must set is not set, and a
  record of the environment as it then is (shipyard-run.txt, in the directory it runs in). code: {CODE.env}, of a
  run of several codes: added to the record (put_env: the first in the job script begins it)."""
  name = f"{{{code}.env}}" if code else "{env}"  # ({CODE:VARIANT.env}: of that build, also written by a # shipyard: for CODE block)
  out = [f"# {name}: the build's environment (its env.sh), then the run settings (machine, environment, codes, study)",
         f"source {shlex.quote(env_sh)}", *run_env]
  out += [f'[ -n "${{{v}+x}}" ] || {{ echo "[shipyard] run environment: {v} is not set (requires_run_env)" >&2; exit 3; }}'
          for v in requires]
  out.append('{ echo "nodes: ${SLURM_JOB_NODELIST:-$(hostname)}"; [ -z "${SLURM_JOB_ID:-}" ] || echo "job: ${SLURM_ARRAY_JOB_ID:-$SLURM_JOB_ID}'
             '${SLURM_ARRAY_TASK_ID:+_$SLURM_ARRAY_TASK_ID}"; echo "modules: $(module -t list 2>&1 | tr \'\\n\' \' \')"; '
             'echo "--- environment"; env | sort; } > shipyard-run.txt 2>/dev/null || :')
  if code:  # (each code's environment in the record, after the others')
    out[-1] = out[-1].replace("{ echo \"nodes:", f"{{ echo \"=== {code}\"; echo \"nodes:").replace("> shipyard-run.txt", ">> shipyard-run.txt")
  return out


def put_env(text: str, block) -> str:
  """A job script filled with ENV_TOKEN for {env} (env_token(CODE) for {CODE.env}): each such line becomes the block
  (block: its lines, or {token: lines}), indented as the line was."""
  blocks = block if isinstance(block, dict) else {ENV_TOKEN: block}
  out, begun = [], False  # (the record of the environment: the first block in the script begins it, the others add to it)
  for line in text.splitlines(keepends=True):
    tok = next((k for k in blocks if k in line), None)
    if tok is None:
      out.append(line)
      continue
    pre, _, rest = line.partition(tok)
    if pre.strip() or rest.strip():
      raise ValueError("the job script: {env} stands on a line of its own (it is several lines)")
    for x in blocks[tok]:
      if x.endswith("shipyard-run.txt 2>/dev/null || :"):
        x = x.replace(">> shipyard-run.txt", "> shipyard-run.txt") if not begun else x
        begun = True
      out.append(pre + x + "\n")
  return "".join(out)


def unit_script(text: str, codes, unit, several=(), inrun=(), known=(), own: str | None = None) -> str:
  """The job script as the runs of a unit see it (a build alone, a run group): a # shipyard: for block is written once
  per value of its runs. A block of a code (# shipyard: for CODE): left out where the runs have no build of the code,
  written once as it is where they have one, kept (once per build) where they have several. A block of values
  not in one run (known: the study's values): written once as it is, with the run's. own: the code of a build that
  runs alone, whose {CODE.env}, {CODE.prefix}, {CODE.build}, {CODE.src}, {CODE.variant} are {env}, {prefix} …"""
  out, stack = [], []  # (each open block: keep, open (written once, as it is) or drop)
  for k, line in enumerate(text.splitlines(keepends=True)):
    bare = line.rstrip("\r\n")
    ind = bare[:len(bare) - len(bare.lstrip())]
    dropped = "drop" in stack
    m = BLOCK_FOR.match(bare)
    if m:
      names = [x for x in re.split(r"[,\s]+", m[1]) if x]
      cs = [n for n in names if n in codes]
      if cs and len(names) > 1 and not dropped:
        raise ValueError(f"the job script, line {k + 1}: # shipyard: for {', '.join(names)}: a block of a code names the code alone "
                         f"(# shipyard: for {cs[0]}; values in one run: a block of their own inside it)")
      act = ("drop" if dropped else "drop" if cs[0] not in unit else "keep" if cs[0] in several else "open") if cs else \
            "open" if not dropped and names and all(n in known and n not in inrun for n in names) else "drop" if dropped else "keep"
      stack.append(act)
      out.append(line if act == "keep" else ind + SKIP_LINE + "\n")
    elif BLOCK_END.match(bare) and stack:
      act = stack.pop()
      out.append(line if act == "keep" else ind + SKIP_LINE + "\n")
    else:
      out.append(ind + SKIP_LINE + "\n" if dropped else line)
  res = "".join(out)
  if own:
    res = re.sub(r"(?<![$\{])\{" + re.escape(own) + r"\.(env|prefix|build|src|variant)\}(?!\})", r"{\1}", res)
  return res
