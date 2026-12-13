"""Job scripts: # shipyard: for blocks, #SBATCH options, run layers, the wrapper script of a run."""

from __future__ import annotations
import re
import shlex
from typing import TYPE_CHECKING

from ..config import as_lines, run_table
from ..names import variant_dir
from ..params import value_text
from .keys import ANY_PH, EXPR_NAME, ENV_FILE, OWN_OPTIONS, SHORT_OPTIONS
from .values import parts_of
from .exprs import expr_value

if TYPE_CHECKING:
  from ..config import Config
  from .model import Study


# A block of the job script that shipyard writes once per value of values in one run (one_run): its lines with that
# value's placeholders; outside such a block such a value is all of them, separated by spaces (for a loop of one's own)
BLOCK_FOR = re.compile(r"^[ \t]*#[ \t]*shipyard:[ \t]*for[ \t]+(.*?)[ \t]*$")
BLOCK_END = re.compile(r"^[ \t]*#[ \t]*shipyard:[ \t]*end[ \t]*$")


def outside_blocks_of(text: str, code: str) -> bool:
  """Whether a job script uses the code's placeholders ({CODE.env}, {CODE.prefix} …) outside its # shipyard: for
  CODE blocks (a run without a build of the code could not leave them out)."""
  def uses(nodes):
    for x in nodes:
      if isinstance(x, str):
        if re.search(r"(?<!\{)\{" + re.escape(code) + r"[.:]", x):
          return True
      elif code not in x["names"] and uses(x["body"]):
        return True
    return False
  return uses(script_blocks(text.splitlines(keepends=True)))


def script_blocks(lines: list[str], at: int = 0) -> list:
  """The body of a job script as blocks: [line | {names, body, line, n, end}] (n: its line number, from at; end: that
  of its # shipyard: end)."""
  root, stack, open_ = [], [], []
  cur = root
  for k, line in enumerate(lines):
    bare = line.rstrip("\r\n")
    m = BLOCK_FOR.match(bare)
    if m:
      names = [x for x in re.split(r"[,\s]+", m[1]) if x]
      if not names:
        raise ValueError(f"the job script, line {at + k + 1}: # shipyard: for NAME (a value in one run)")
      node = {"names": names, "body": [], "line": line, "n": at + k + 1}
      cur.append(node)
      stack.append(cur)
      open_.append(node)
      cur = node["body"]
    elif BLOCK_END.match(bare):
      if not stack:
        raise ValueError(f"the job script, line {at + k + 1}: # shipyard: end without a # shipyard: for before it")
      open_.pop()["end"] = at + k + 1
      cur = stack.pop()
    else:
      cur.append(line)
  if open_:
    raise ValueError(f"the job script, line {open_[-1]['n']}: # shipyard: for {' '.join(open_[-1]['names'])} without its # shipyard: end")
  return root


def block_names(nodes: list) -> set[str]:
  return {n for x in nodes if isinstance(x, dict) for n in x["names"] + sorted(block_names(x["body"]))}


# A line of the job script not written into these runs (a block of a code they have not, the head and end of a
# block written once as it is): kept as a comment of its own while the script is checked and filled (the line
# numbers stay those of the file), then dropped.
SKIP_LINE = "#\x01shipyard-skip"


def drop_skipped(text: str) -> str:
  return re.sub(r"(?m)^[ \t]*" + re.escape(SKIP_LINE) + r"[^\n]*\n?", "", text)


def ph_names(text: str) -> set[str]:
  """The names a text's placeholders use ({a}, {a[0]}, {a * b})."""
  out = set()
  for m in ANY_PH.finditer(str(text)):
    if m[2] is not None:
      out |= {n for n, _ in EXPR_NAME.findall(m[2])}
    elif m[4] is not None:
      out.add(m[4])
  return out


def script_header_end(lines: list[str]) -> int:
  """The index of a script's first command (or # shipyard: for/end, a block of the body): sbatch reads #SBATCH lines
  up to there."""
  for i, line in enumerate(lines):
    if line.strip() and not line.lstrip().startswith("#") or BLOCK_FOR.match(line.rstrip("\r\n")) or BLOCK_END.match(line.rstrip("\r\n")):
      return i
  return len(lines)


def sbatch_options(head: str) -> tuple[list[str], list[str]]:
  """(options, left out) of the #SBATCH lines of a script's header, each as --name=value (or --flag); left out: what
  shipyard sets itself (OWN_OPTIONS)."""
  out, dropped = [], []
  for m in re.finditer(r"^#SBATCH\s+(.*)$", head, re.M):
    try:
      toks = shlex.split(m[1], comments=True)
    except ValueError:
      toks = m[1].split()
    i = 0
    while i < len(toks):
      t = toks[i]
      i += 1
      if t.startswith("--"):
        name, eq, val = t.partition("=")
      elif t.startswith("-") and len(t) >= 2:
        name, val = SHORT_OPTIONS.get(t[:2], t[:2]), t[2:].lstrip("=")
        eq = "=" if val else ""
      else:
        continue
      if not eq and i < len(toks) and not toks[i].startswith("-"):
        val, eq = toks[i], "="
        i += 1
      if eq and re.search(r'[\s\"\'$]', val):
        val = shlex.quote(val)
      o = f"{name}={val}" if eq else name
      (dropped if name in OWN_OPTIONS else out).append(o)
  return out, dropped


def sbatch_templates(head: str) -> list[str]:
  """The options of a script's #SBATCH lines as written, their placeholders whole ({min(a, b)}: the spaces in it do not
  end the option)."""
  phs = []

  def keep(m):
    phs.append(m[0])
    return f"\x02{len(phs) - 1}\x02"
  return [re.sub(r"\x02(\d+)\x02", lambda m: phs[int(m[1])], o) for o in sbatch_options(ANY_PH.sub(keep, head))[0]]


def option_values(opts: list[str]) -> dict[str, str]:
  """{sbatch:NAME: value} of sbatch options (as written: with placeholders), NAME the long option's, its - as _
  (-c 8: {sbatch:cpus_per_task}); of an option given again the last; one without a value (--exclusive) is none."""
  out = {}
  for t in (t for o in opts for t in sbatch_templates(f"#SBATCH {o}")):
    name, eq, val = t.partition("=")
    k = "sbatch:" + name.lstrip("-").replace("-", "_")
    out.pop(k, None)
    if eq:
      out[k] = val[1:-1].replace("'\"'\"'", "'") if len(val) > 1 and val[0] == val[-1] == "'" else val  # (sbatch_options quotes it)
  return out


def merge_options(opts: list[str]) -> list[str]:
  """sbatch options in order: an option given again replaces the earlier one."""
  out = {}
  for o in opts:
    name = o.split("=", 1)[0].strip()
    name = SHORT_OPTIONS.get(name, name)
    out.pop(name, None)
    out[name] = o
  return list(out.values())


def resources_of(opts: list[str]) -> dict:
  """{nodes, ntasks, ntasks_from, time} of sbatch options (what the node-hours are estimated from, and {nodes},
  {ntasks}). ntasks_from: what gives the number of tasks, as Slurm counts them; None: nothing does (then ntasks is
  the nodes, a guess: with GPUs but no tasks per GPU, or no #SBATCH lines at all). --ntasks and --ntasks-per-node
  without --nodes: as many nodes as those tasks need."""
  d = {}
  for o in opts:
    k, _, v = o.partition("=")
    d[k] = v.strip("\"'")
  whole = lambda x: int(re.match(r"\d+", x)[0]) if x and re.match(r"\d+", x) else None  # noqa: E731
  count = lambda x: int(re.search(r"(\d+)$", x)[1]) if x and re.search(r"(\d+)$", x) else None  # noqa: E731  (--gpus=a100:4)
  nodes = whole(d.get("--nodes")) or 1
  tpn, gpus, gpn, gpt = whole(d.get("--ntasks-per-node")), count(d.get("--gpus")), count(d.get("--gpus-per-node")), whole(d.get("--gpus-per-task"))
  if whole(d.get("--ntasks")):
    ntasks, src = whole(d["--ntasks"]), "--ntasks"
    if tpn and "--nodes" not in d:
      nodes = -(-ntasks // tpn)
  elif tpn:
    ntasks, src = nodes * tpn, "--nodes × --ntasks-per-node"
  elif gpt and gpus:
    ntasks, src = max(1, gpus // gpt), "--gpus / --gpus-per-task"
  elif gpt and gpn:
    ntasks, src = max(1, nodes * gpn // gpt), "--nodes × --gpus-per-node / --gpus-per-task"
  elif "--nodes" in d and not (gpus or gpn):
    ntasks, src = nodes, "--nodes (one task per node)"
  else:
    ntasks, src = nodes, None
  return {"nodes": nodes, "ntasks": ntasks, "ntasks_from": src, "time": d.get("--time")}


def run_layers(cfg: Config, code: str, target: str, variant: str, needs_order: list[tuple]) -> list[tuple[str, dict]]:
  """[(where, run table)] of a build, least specific first: machine, environment, the codes it needs (all levels,
  the ones needed first), the code."""
  t = cfg.targets[target]
  out = [(f"machines.{t['_machine']}.run", cfg.machines[t["_machine"]].get("run", {})),
         (f"machines.{t['_machine']}.envs.{t['_env']}.run", t.get("_env_run", {}))]
  out += [(f"codes.{d}.run", cfg.codes[d].get("run", {})) for d, _ in needs_order]
  out.append((f"codes.{code}.run", cfg.codes[code].get("run", {})))
  return out


def merge_run(layers: list[tuple[str, dict]]) -> dict:
  """The run settings of the layers: env lines and sbatch options add up, srun, rank_wrapper and launcher are
  replaced, requires_run_env adds up; vars: the more specific layer's win (vars_src: the layer each is from)."""
  out = {"env": [], "sbatch": [], "srun": None, "rank_wrapper": "", "launcher": None, "parallel": None, "requires_run_env": [],
         "vars": {}, "vars_src": {}}
  for where, layer in layers:
    layer = run_table(layer, where or "run")  # (scheduler, launch: as launcher, srun)
    out["vars"].update(layer.get("vars", {}))
    out["vars_src"].update({k: where for k in layer.get("vars", {})})
    out["env"] += as_lines(layer.get("env"))
    out["sbatch"] += list(layer.get("sbatch", []))
    out["requires_run_env"] += [v for v in layer.get("requires_run_env", []) if v not in out["requires_run_env"]]
    for k in ("srun", "rank_wrapper", "launcher", "parallel"):
      if k in layer:
        out[k] = layer[k]
  out["env"] = list(dict.fromkeys(out["env"]))
  return out


def run_dir_name(target: str) -> str:
  """A target as a directory name: daint%gnu: daint@gnu (no % in paths that sbatch reads)."""
  base, _, env = target.partition("%")
  return base + (f"@{variant_dir(env)}" if env else "")


def own_options(study: Study, a: dict) -> list[tuple[str, str]]:
  """[(option, why)] that shipyard sets in the job script of an array."""
  limit = f"%{study.array_limit}" if study.array_limit else ""
  return [(f"--job-name=shipyard:{study.name}", "its name in the queue (squeue): shipyard and the study"),
          (f"--comment=study:{study.name}/{a['target']}/a{a['id']}", "how shipyard finds its jobs again: the study, the machine, the array"),
          (f"--array=0-{a['ntasks'] - 1}{limit}", f"one task per run of the array ({a['ntasks']}: the runs on this machine with this build and these options)"
           + (f"; at most {study.array_limit} at once (array limit)" if limit else "")),
          (f"--output={a['jobdir']}/slurm-%a.out", "Slurm's own output of each task (what a run prints goes to its stdout and stderr)")]


def ph_tokens(text: str, values: dict) -> list[dict]:
  """A text in parts, for showing where each placeholder's value comes from: [{"t": text} | {"ph": name, "raw":
  "{name[0]}", "value": its value}] ({{name}}: text)."""
  out, at = [], 0
  for m in ANY_PH.finditer(str(text)):
    if m.start() > at:
      out.append({"t": text[at:m.start()]})
    if m[1] is not None or m[3] is not None:
      out.append({"t": "{" + (m[1] if m[1] is not None else m[3]) + "}"})
    elif m[2] is not None:
      try:
        v = expr_value(m[2], values, "", True)
      except ValueError:
        v = None
      names = [n for n, _ in EXPR_NAME.findall(m[2]) if n in values]
      out.append({"ph": names[0], "names": list(dict.fromkeys(names)), "raw": m[0], "value": v} if v is not None and names else {"t": m[0]})
    else:
      name, idx = m[4], m[5]
      v = values.get(name)
      if v is None:
        out.append({"t": m[0]})
      else:
        ps = parts_of(v) if idx is not None else None
        out.append({"ph": name, "raw": m[0], "value": value_text(v) if idx is None else (ps[int(idx)] if int(idx) < len(ps) else m[0])})
    at = m.end()
  if at < len(text):
    out.append({"t": text[at:]})
  return out


def job_script(study: Study, a: dict) -> str:
  """The job script of an array (Slurm, or the shell launcher: then the #SBATCH lines are comments and it runs once
  per task). a: {id, jobdir, ntasks, target, sbatch: [options], env_sh, requires_run_env, launcher}."""
  q = shlex.quote
  jd = a["jobdir"]
  lines = ["#!/bin/bash", f"# shipyard: study {study.name}, {a['target']}, array {a['id']} ({a['ntasks']} runs)"]
  if a["launcher"] == "slurm":
    lines += [f"#SBATCH {o}" for o, _ in own_options(study, a)]
    lines += [f"#SBATCH {o}" for o in a["sbatch"]]
  lines.append(f"""
# 1. the run's own settings (task table: tasks/INDEX.sh, sourced by the array index)
task=${{SLURM_ARRAY_TASK_ID:-${{SHIPYARD_TASK:-0}}}}
source {q(jd)}/tasks/$task.sh
mkdir -p "$RUN_DIR" && cd "$RUN_DIR" || exit 2
[ -z "${{SHIPYARD_SHARED_DIR:-}}" ] || mkdir -p "$SHIPYARD_SHARED_DIR" || exit 2
[ -e shipyard.cancel ] && {{ echo "cancelled $(date +%s)" > shipyard.exit; exit 0; }}
rm -f shipyard.exit
echo "$(date +%s) $(hostname)" > shipyard.started
exec > stdout 2> stderr
# 2. the run's script (job.sh in its directory): its {{env}} loads the environment (the build's env.sh, the run settings)
eval "$SHIPYARD_LAUNCH"
rc=$?
echo "$rc $(date +%s)" > shipyard.exit
exit $rc
""")
  return "\n".join(lines)


def uenv_start(sbatch) -> str | None:
  """The uenv a job runs in (#SBATCH --uenv, --view), as the command that starts it by hand; None: none."""
  u, view = uenv_of(sbatch)
  return None if not u else f"uenv start {shlex.quote(u)}" + (f" --view={shlex.quote(view)}" if view else "")


def uenv_run(sbatch) -> str | None:
  """The uenv a job runs in, as the command that runs a command in it (… -- COMMAND); None: none."""
  u, view = uenv_of(sbatch)
  return None if not u else "uenv run" + (f" --view={shlex.quote(view)}" if view else "") + f" {shlex.quote(u)} --"


def uenv_of(sbatch) -> tuple[str | None, str | None]:
  """(the uenv, its view) of a job's sbatch options (--uenv, --view)."""
  opts, i, sb = {}, 0, list(sbatch or [])
  while i < len(sb):  # (--uenv=X, or --uenv X)
    k, eq, v = str(sb[i]).partition("=")
    if not eq and i + 1 < len(sb) and not str(sb[i + 1]).startswith("-"):
      v, i = sb[i + 1], i + 1
    opts[k] = v
    i += 1
  return opts.get("--uenv") or None, opts.get("--view") or None


def env_file(run_id, study: str, target: str, slug: str, rep, rr: dict, env_sh: str) -> str:
  """shipyard.env.sh: the environment a run's job had before its launch (the build's env.sh, then the run
  environment), to source by hand on the machine (a login node, an allocation of one's own): it runs nothing and
  stays in the directory it is sourced in. A uenv the job ran in (#SBATCH --uenv, --view): named, to start first."""
  q, sb, start = shlex.quote, list(rr.get("sbatch") or []), uenv_start(rr.get("sbatch"))
  lines = [f"# shipyard: the environment of run {run_id} (study {study}, {target}, {slug}, r{rep}) as its job had it,",
           "# before the launch. Source it (bash) on the machine, on a login node or in an allocation of your own:",
           "# it runs nothing and stays in the directory you are in.",
           f"# The job's options: {' '.join(sb) or '(none)'}"]
  if start:
    lines += [f"# The job ran in a uenv (#SBATCH --uenv): start it first: {start}",
              f'[ -n "${{UENV_MOUNT_LIST:-}}${{UENV_VIEW:-}}" ] || echo "{ENV_FILE}: not in a uenv; the job ran in one: {start}" >&2']
  lines += ["", "# 1. the build's environment (of its snapshot, as the job had it)", f"source {q(env_sh)}",
            "# 2. the run environment: the machine's, its environment's, the codes', the study's (this point's)"]
  lines += list(rr.get("run_env") or []) or [":"]
  if rr.get("shared_used"):
    lines += ["# the directory the study's runs share ({shared_dir})", f"export SHIPYARD_SHARED_DIR={q(rr['shared_dir'])}"]
  lines += ["# 3. what the job ran (not run here): in its directory, its job script", f"SHIPYARD_RUN_DIR={q(rr['run_dir'])}",
            f"SHIPYARD_LAUNCH={q(rr['launch'])}", ""]
  return "\n".join(lines)


def task_file(run: dict) -> str:
  """tasks/INDEX.sh: what a run of an array has of its own: its directory, its run environment (the run tables
  and the study's, with its values), the launch."""
  env = "\n".join("  " + l for l in run["run_env"]) or "  :"
  shared = f"export SHIPYARD_SHARED_DIR={shlex.quote(run['shared_dir'])}\n" if run.get("shared_used") else ""
  return (f"RUN_DIR={shlex.quote(run['run_dir'])}\n{shared}"
          f"shipyard_run_env() {{\n{env}\n}}\n"
          f"SHIPYARD_LAUNCH={shlex.quote(run['launch'])}\n")


def shell_runner(jobdir: str, n: int, slots: str | None = None, parallel: int = 1) -> str:
  """The shell launcher: the tasks of an array one after another (in a detached job of its own), each once it has
  one of the machine's slots (slots: their directory; parallel: how many there are), which every array of every
  study on the machine shares: no more runs at once than that (with flock; without it, an array's alone)."""
  q = shlex.quote
  take = (f"  if command -v flock >/dev/null 2>&1; then  # (a slot of the machine: wait for one)\n"
          f"    while :; do for s in $(seq 1 {parallel}); do exec 9>{q(slots)}/slot$s; flock -n 9 && break 2; exec 9>&-; done; sleep 2; done\n"
          f"  fi\n") if slots else ""
  return ((f"mkdir -p {q(slots)}\n" if slots else "") + f"for i in $(seq 0 {n - 1}); do\n{take}"
          f"  SHIPYARD_TASK=$i bash {q(jobdir)}/job.sh\n  exec 9>&-\ndone\nexit 0\n")


def set_lines(text: str, lines: list[tuple[str, str]]) -> str:
  """A file with the values used as its lines: each replaces the lines that begin with its start (steps = …), or
  is added at the end."""
  out = text.split("\n") if text else []
  if out and out[-1] == "":
    out.pop()
  for start, line in lines:
    hit = False
    if start:
      for i, old in enumerate(out):
        rest = old.lstrip()
        if rest.startswith(start) and (len(rest) == len(start) or not (start[-1].isalnum() or start[-1] == "_")
                                       or not (rest[len(start)].isalnum() or rest[len(start)] == "_")):
          out[i] = old[:len(old) - len(rest)] + line
          hit = True
    if not hit:
      out.append(line)
  return "\n".join(out) + "\n"
