"""A job's script of a study of data points (../../docs/plan/40-data-points.md §3; shipyard writes it, the user never edits
it): its attempts one after another, each a job step named sy<ID> ({launcher}: srun --job-name=sy<ID> --time=<its limit>)
in its own directory (its step.sh: environment, setup, step script; shipyard.env.sh to source by hand), stdout and stderr
there, its exit and times recorded in shipyard.step. An r1 runs only after its warm-up exited 0, a repeat of an array only
if its warm-up did (the skip check reads the warm-up's shipyard.step); a step cancelled (shipyard.cancel) is skipped. An
array's tasks are one script: task k runs the steps of case k. The batch script ends 0: a step's failure is the step's."""

from __future__ import annotations
import shlex

from ..studies import ENV_FILE, RUN_SCRIPT, env_file
from ..studies.keys import STEP_SCRIPT
DONE_FILE = "shipyard.done"  # in a job's directory, when its script ended (.TASK of an array's task): the shell launcher's order
TIMEOUT_EXIT = "124"  # (timeout's: a step of the shell launcher past its limit)

STEP_FN = r'''sy_step() {  # ATTEMPT DIR LIMIT_S (0: none) [WARM-UP DIR: only if that exited 0]
  local d=$2 r start
  if [ -e "$d/shipyard.cancel" ]; then echo "cancelled $(date +%s.%N)" > "$d/shipyard.step"; return 0; fi
  if [ -n "${4:-}" ]; then
    r=$(cut -d' ' -f1 "$4/shipyard.step" 2>/dev/null)
    [ "$r" = 0 ] || { echo "skipped ${r:-none}" > "$d/shipyard.step"; return 0; }
  fi
  start=$(date +%s.%N)
  echo "$start $(hostname)" > "$d/shipyard.started"
  if [ -z "${SLURM_JOB_ID:-}" ] && command -v timeout >/dev/null 2>&1; then  # (without Slurm: its limit by timeout)
    (cd "$d" && exec timeout "$3" bash step.sh) > "$d/stdout" 2> "$d/stderr"
  else
    (cd "$d" && exec bash step.sh) > "$d/stdout" 2> "$d/stderr"
  fi
  echo "$? $start $(date +%s.%N)" > "$d/shipyard.step"
}'''


def job_options(study: str, j: dict) -> list[str]:
  """The #SBATCH options shipyard sets of a job: its name, comment (how it is found again), output, time, array."""
  out = [f"--job-name=shipyard:{study}", f"--comment=study:{study}/{j['target']}/j{j['id']}", *([f"--time={j['time']}"] if j.get("time") else [])]  # (none: the machine's)
  if j.get("ntasks"):
    out += [f"--array=0-{j['ntasks'] - 1}", f"--output={j['jobdir']}/stdout-%a", f"--error={j['jobdir']}/stderr-%a"]
  else:
    out += [f"--output={j['jobdir']}/stdout", f"--error={j['jobdir']}/stderr"]
  return out


def step_label(p: dict, aid, rep: int, warm: bool, warmup: int, after: bool) -> str:
  """# attempt 8812: code=kronos step=WilsonDirac L=4 P=2, warm-up (a comment in the job script)."""
  vals = " ".join(f"{k}={v}" for k, v in {"code": p.get("code"), **p["values"]}.items() if v is not None)
  what = f"warm-up {rep}" if warm and warmup > 1 else "warm-up" if warm else f"r{rep - warmup}"
  return f"attempt {aid}: {vals}, {what}" + (", only after its warm-up exited 0" if after else "")


def job_text(study: str, j: dict, tasks: list[list[dict]], launcher: str) -> str:
  """The job script: j {id, target, jobdir, sbatch (its shape), time, ntasks (an array: its tasks; else None), cores (core
  dumps: "all" as the machine has them; else none, ulimit -c 0 before its steps, srun gives its tasks the same)}, tasks:
  [[{id, dir, label, limit (s), after: the warm-up's directory or None}]] (one list: a job of its own)."""
  q = shlex.quote
  jd = j["jobdir"]
  lines = ["#!/bin/bash",
           f"# shipyard: study {study}, {j['target']}, job j{j['id']}" + (f" (an array of {len(tasks)})" if j.get("ntasks") else "")
           + f": {sum(len(t) for t in tasks)} steps"]
  if launcher == "slurm":
    lines += [f"#SBATCH {o}" for o in [*job_options(study, j), *j["sbatch"]]]
  lines += ["",
            "# (its submission was cut off and given up, its attempts went in again as another job: nothing to do)",
            f'[ -s {q(jd)}/job ] || ln -s "${{SLURM_JOB_ID:-shell0}}" {q(jd)}/claim 2>/dev/null',
            f'[ "$(readlink {q(jd)}/claim 2>/dev/null)" != again ] || exit 0',
            *([] if j.get("cores") == "all" else ["ulimit -c 0  # (no core dumps: Settings → Job → core dumps)"]),
            STEP_FN,
            "task=${SLURM_ARRAY_TASK_ID:-${SHIPYARD_TASK:-0}}",
            'case "$task" in']
  for k, steps in enumerate(tasks):
    lines.append(f"{k})")
    for x in steps:
      lines.append(f"  # {x['label']}")
      lines.append(f"  sy_step {x['id']} {q(x['dir'])} {max(1, int(x['limit'])) if x['limit'] else 0}" + (f" {q(x['after'])}" if x.get("after") else ""))
    lines.append("  ;;")
  lines += ["esac", f'date +%s.%N > {q(jd)}/{DONE_FILE}${{SLURM_ARRAY_TASK_ID:+.$SLURM_ARRAY_TASK_ID}}${{SHIPYARD_TASK:+.$SHIPYARD_TASK}}', "exit 0", ""]
  return "\n".join(lines)


def attempt_files(study: str, aid, p: dict, rep: int, rr: dict, env_sh: str) -> dict[str, str]:
  """{name: text} of an attempt's directory: its step.sh (environment, setup, step script, filled), its input files,
  shipyard.env.sh (its environment, to source by hand)."""
  files = {k: v for k, v in rr["files"].items() if k != RUN_SCRIPT}
  files[STEP_SCRIPT] = rr["files"][RUN_SCRIPT]
  files[ENV_FILE] = env_file(aid, study, p["target"], p["slug"], rep, {**rr, "launch": f"bash {STEP_SCRIPT}"}, env_sh)
  return files


def read_step(text: str | None) -> dict | None:
  """shipyard.step as said: {state (completed, failed, timeout, skipped, cancelled), exit, started, finished, why}; None:
  not written (not run yet, or not reached)."""
  f = (text or "").split()
  if not f:
    return None

  def num(i):
    try:
      return float(f[i])
    except (IndexError, ValueError):
      return None
  if f[0] == "cancelled":
    return {"state": "cancelled", "exit": None, "started": None, "finished": num(1), "why": "cancelled"}
  if f[0] == "skipped":
    why = "the warm-up did not run" if len(f) < 2 or f[1] == "none" else f"the warm-up failed (exit {f[1]})"
    return {"state": "skipped", "exit": None, "started": None, "finished": None, "why": why}
  ex = f[0]
  state = "completed" if ex == "0" else "timeout" if ex == TIMEOUT_EXIT else "failed"
  return {"state": state, "exit": ex, "started": num(1), "finished": num(2), "why": None if ex == "0" else f"exit {ex}"}
