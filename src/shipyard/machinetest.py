"""Testing a machine (the page's Test): ssh, the root, git and each environment there, as saved or as edited."""

from __future__ import annotations

from .common import MARK
from .config import PLACEHOLDER, Config, as_lines, elements_of, expand_patterns, text_of
from .hub import EOF
from .logs import FINGERPRINT, fingerprint_sh
from .machines import Machine
from .names import env_of


class MachineTest:
  """Yard: the Test of a machine."""

  def test_machine(self, name=None, form=None, raw=None, renames=None) -> dict:
    """Whether shipyard can work there: ssh, the root, git, and each environment (with its wrapper) loading; the
    variables the codes built there require. With form or raw: the machine as the editor has it, not saved (a new one:
    name None), checked as Save checks it first. {output, root, of {host, root} (the settings root is of),
    as_edited, envs [{env, ok, problem}], requires [{what, ok, missing, lines}]}."""
    as_edited = form is not None or raw is not None
    with self.lock:
      if as_edited:
        plan = self.entity_plan("machines", name, form=form, raw=raw, create=not name, renames=renames)
        cfg, new = Config(plan["cfg"].path, plan["overrides"]), plan["new"]
        m = Machine(self, new, cfg.machines[new], bool(name) and self.setting(f"disconnected:{name}") == "1")
      else:
        cfg, m = self.config(), self.machine(name)
      keeps = bool(name) and self.machine(name).host == m.host
    root = m.resolve_root()
    if keeps:  # (not of a host not saved, nor a new one's: a setting of its id would take that id: new_entity_id)
      self.set_setting(f"root:{m.name}:{m.root_expr}", root)
    targets = cfg.target_names(m.name)  # (each environment of it: loaded, and what it has)
    blocks = []
    for t in targets:
      mc = cfg.targets[t]
      values = {**{k: text_of(v) for k, v in mc.get("vars", {}).items()}, "root": root, "machine": m.name, "env": env_of(t) or ""}
      lists = {k: elements_of(v) for k, v in mc.get("vars", {}).items()}
      env = PLACEHOLDER.sub(lambda x: values.get(x[1], x[0]), expand_patterns("\n".join(as_lines(mc.get("env"))), lists, t))
      wrapper = text_of(mc.get("wrapper", ""))
      blocks.append(f'''echo "{MARK} env {env_of(t)}"
d=$(mktemp -d)
cat > "$d/env.sh" <<'{EOF}'
{env}
{EOF}
cat > "$d/fp.sh" <<'{EOF}'
source "$1" > /dev/null 2>&1 || echo "env: loading failed (exit code $?)"
{FINGERPRINT}{EOF}
{wrapper} bash -l "$d/fp.sh" "$d/env.sh" 2>&1 < /dev/null | grep -v '^env '
rm -rf "$d"
''')
    res = m.sh(f'''echo "root: {root}"
echo "git: $(git --version 2>&1)"
''' + "".join(blocks), timeout=60 + 180 * len(blocks)).decode("utf-8", "replace").strip()  # (60: none, still ssh, root and git)
    head, *chunks = res.split(MARK + " env ")
    out, envs = head.strip(), []
    for chunk in chunks:  # (each environment's: the line that says it did not load, if it did not)
      e, _, body = chunk.partition("\n")
      lines = [l.strip() for l in body.splitlines() if l.strip()]
      bad = next((l for l in lines if l.startswith("env: loading failed")), None)
      if not bad and not any(l.startswith("host ") for l in lines):  # (no fingerprint: it did not run, its wrapper, say)
        bad = "did not run" + (f": {lines[-1]}" if lines else "")
      envs.append({"env": e, "ok": not bad, "problem": bad})
      out += f"\n\n--- environment {e}\n" + body.strip()
    if not targets:
      out += f"\n\n{m.name} has no environment yet: nothing is built there until it has one (with the env lines that load it)"
    requires = self.test_requires(m, cfg, targets, root, as_edited)
    if requires:
      out += "\n\nrequires_env of the codes built here:\n" + "\n".join(
        f"{r['what']}: {r['lines'][0]}" if not r["ok"] and not r["missing"]  # (it does not render)
        else f"{r['what']}: " + (f"NOT SET: {', '.join(r['missing'])}" if r["missing"] else "required variables set")
        + "".join("\n  " + l for l in r["lines"]) for r in requires)
    return {"output": out, "root": root, "of": {"host": m.host, "root": m.root_expr}, "as_edited": as_edited, "envs": envs, "requires": requires}

  def test_requires(self, m: Machine, cfg: Config, targets, root, draft) -> list[dict]:
    """The environment variables the codes built there require (with the environment of each): [{what, ok, missing,
    lines}] (a build that does not render: its error the line). draft: cfg is not the saved configuration (rendered
    with it, under the lock; the ssh outside)."""
    parts, out = [], []
    with self.lock:
      keep = self._config
      if draft:
        self._config = cfg  # (render reads the configuration from here)
      try:
        for code in cfg.codes:
          for v, t in [(v, t) for v in cfg.variants(code) for t in cfg.machines_of(code, v) if t in targets]:
            what = f"{code}@{t}:{v}"
            try:
              r = self.render(code, t, v, root)
            except ValueError as e:
              out.append({"what": what, "ok": False, "missing": [], "lines": [str(e)]})
              continue
            if r["requires_env"]:
              parts.append((what, f'''d=$(mktemp -d)
cat > "$d/env.sh" <<'{EOF}'
{r["env_sh"]}{EOF}
cat > "$d/fp.sh" <<'{EOF}'
{fingerprint_sh(r["requires_env"])}{EOF}
echo "{MARK} {what}"
{r["wrapper"]} bash -l "$d/fp.sh" "$d/env.sh" 2> /dev/null < /dev/null | grep -E '^(required|missing) '
rm -rf "$d"
'''))
      finally:
        self._config = keep
    if parts:
      res = m.sh("\n".join(p for _, p in parts), timeout=60 + 60 * len(parts)).decode("utf-8", "replace")
      for chunk in res.split(MARK + " ")[1:]:
        what, _, body = chunk.partition("\n")
        missing = [l.split()[1] for l in body.splitlines() if l.startswith("missing ")]
        out.append({"what": what, "ok": not missing, "missing": missing,
                    "lines": [l.split(" ", 1)[1] for l in body.splitlines() if l.startswith("required ")]})
    return out
