"""What a build of a code takes from before the code's own settings (the code form shows it, for the build its 'Values
of' names): the env lines of its environment and of the codes it needs, the wrapper, the run settings, and which of the
variables it requires those lines set."""

from __future__ import annotations
import re

from .config import Config, as_lines, run_table, text_of
from .studies import merge_options, run_layers


def inherited(cfg: Config, code: str, target: str, variant: str, explain: dict, needs=()) -> dict:
  """{env [{text, from, of}], wrapper {value, from} | None, run {launcher, srun, rank_wrapper, parallel: {value, from} |
  None, sbatch [{text, from}], env [{text, from}]}, requires {VAR: from}} of code@target:variant. explain: its render's
  (its env lines, filled in; of: the code it needs a line is from, None: the environment's); needs: the codes it needs,
  all levels, the ones needed first (the render's order). The run's from is the table (machines.M.run), the others' a
  text."""
  t = cfg.targets[target]
  m, e = t["_machine"], t["_env"]
  mt = cfg.title("machines", m)
  env_from = f"environment {e} of {mt}"
  env = [{"text": x["text"], "from": f"code {cfg.title('codes', x['of'])} (needs)" if x["of"] else env_from, "of": x["of"]}
         for x in explain["environment"]["lines"] if x["layer"] == 0 or x["of"]]
  layers = cfg.layers(code, target, variant)
  wrapper = None
  if "wrapper" in t and not any("wrapper" in l for l in layers):
    wrapper = {"value": text_of(t["wrapper"]), "from": env_from if "wrapper" in cfg.machines[m]["envs"][e] else f"machine {mt}"}
  run = {"launcher": None, "srun": None, "rank_wrapper": None, "parallel": None, "sbatch": [], "env": []}
  lines, opts = {}, []  # (the run's env lines, the same one once: where it is first)
  for where, layer in run_layers(cfg, code, target, variant, list(needs))[:-1]:  # (as merge_run, without the code's own)
    layer = run_table(layer, where)
    run.update({k: {"value": layer[k], "from": where} for k in ("launcher", "srun", "rank_wrapper", "parallel") if k in layer})
    opts += [(str(x), where) for x in layer.get("sbatch", [])]
    for x in as_lines(layer.get("env")):
      lines.setdefault(x, where)
  at = dict(opts)  # (as group_run: an option given again replaces the one before; the same one: the last)
  run["sbatch"] = [{"text": o, "from": at[o]} for o in merge_options([o for o, _ in opts])]
  run["env"] = [{"text": x, "from": where} for x, where in lines.items()]
  requires = {}
  for name in dict.fromkeys(v for l in layers for v in l.get("requires_env", [])):
    hit = next((x for x in reversed(env) if re.match(rf"\s*(export\s+)?{name}=", x["text"])), None)  # (the last one counts)
    if hit:
      requires[name] = hit["from"]
  return {"env": env, "wrapper": wrapper, "run": run, "requires": requires}
