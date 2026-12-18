"""Testing a machine (the page's Test): ssh, the root, git and each environment there, as saved or as edited; in the
background on the server (followed by its state), its result kept as the machine's when it is of the saved settings."""

from __future__ import annotations
import hashlib
import json
import re
import subprocess
import threading
import time

from .common import MARK, log
from .config import PLACEHOLDER, Config, as_lines, elements_of, expand_patterns, text_of
from .hub import EOF, Disconnected
from .logs import FINGERPRINT, fingerprint_sh
from .machines import Machine
from .names import env_of

HEAD, REQUIRES = "ssh, the root and git", "variables the codes require"  # (the steps of a test: HEAD, each environment, REQUIRES)
NEW_KEY = re.compile(r"_new~[\w-]{1,64}")  # (a new machine's test: its key, TOKEN the page's)
TESTS_AT_ONCE = 4  # (Test all: so many machines tested at a time)


class TestCancelled(Exception):
  """A test cancelled (test_cancel): nothing kept."""


def machine_fingerprint(data: dict) -> str:
  """What a Test of a machine depends on: its table as a Config reads it (the same settings, the same text, typed in the
  form, the TOML or on disk), without its title and description nor those of its environments (they change nothing there),
  each text without what the form drops: the empty lines around it, the spaces at its end (env = '''\nX\n''' on disk, "X" from the form);
  the first 16 hex digits of a sha256."""
  t = {k: v for k, v in data.items() if k not in ("title", "description")}
  if isinstance(t.get("envs"), dict):
    t["envs"] = {e: {k: v for k, v in ec.items() if k != "description"} if isinstance(ec, dict) else ec for e, ec in t["envs"].items()}

  def bare(x):
    return (x.strip("\n").rstrip() if isinstance(x, str) else {k: bare(v) for k, v in x.items()} if isinstance(x, dict)
            else [bare(v) for v in x] if isinstance(x, list) else x)
  return hashlib.sha256(json.dumps(bare(t), sort_keys=True, default=str).encode()).hexdigest()[:16]


def env_result(e, body: str) -> dict:
  """An environment's part of a test's output: {env, ok, problem} (the line that says it did not load, if it did not)."""
  lines = [l.strip() for l in body.splitlines() if l.strip()]
  bad = next((l for l in lines if l.startswith("env: loading failed")), None)
  if not bad and not any(l.startswith("host ") for l in lines):  # (no fingerprint: it did not run, its wrapper, say)
    bad = "did not run" + (f": {lines[-1]}" if lines else "")
  return {"env": e, "ok": not bad, "problem": bad}


def test_ok(result: dict) -> bool:
  """A test's result is ✓: every environment loaded, every variable the codes require set (an error: not)."""
  return "error" not in result and all(e["ok"] for e in result["envs"]) and all(r["ok"] for r in result["requires"])


def test_problem(result: dict) -> str | None:
  """The first thing a test's result found wrong (None: none): its error, an environment that did not load, a variable
  the codes require not set."""
  if result.get("error"):
    return result["error"]
  e = next((e for e in result.get("envs", []) if not e["ok"]), None)
  if e:
    return f"environment {e['env']}: {e['problem']}"
  r = next((r for r in result.get("requires", []) if not r["ok"]), None)
  return r and f"{r['what']}: " + (f"NOT SET: {', '.join(r['missing'])}" if r["missing"] else (r["lines"] or ["does not render"])[0])


def copied(st):
  """A test's state as said (without what only its thread reads)."""
  return json.loads(json.dumps({k: v for k, v in st.items() if k != "cancel"})) if st else None


class MachineTest:
  """Yard: the Test of a machine."""

  def test_machine(self, name=None, form=None, raw=None, renames=None, step=None, cancelled=lambda: False) -> dict:
    """Whether shipyard can work there: ssh, the root, git, and each environment (with its wrapper) loading; the
    variables the codes built there require. With form or raw: the machine as the editor has it, not saved (a new one:
    name None), checked as Save checks it first. {output, root, of {host, root} (the settings root is of),
    as_edited, envs [{env, ok, problem}], requires [{what, ok, missing, lines}]}. Kept as the machine's when it is of
    its saved settings as it ends (test_keep). step(ended, what): at each step (test_run); cancelled(): true: stopped."""
    t = self.test_setup(name, form, raw, renames)
    return self.test_kept(t, lambda: self.test_run(t, step, cancelled))

  def test_setup(self, name=None, form=None, raw=None, renames=None) -> dict:
    """What a test tests: {cfg, m (its Machine; a new one's: the id it gets), keeps (its root is the saved one's),
    as_edited, fingerprint (machine_fingerprint of its settings)}; a draft Save refuses: its error."""
    as_edited = form is not None or raw is not None
    with self.lock:
      if as_edited:
        plan = self.entity_plan("machines", name, form=form, raw=raw, create=not name, renames=renames)
        cfg, new = Config(plan["cfg"].path, plan["overrides"]), plan["new"]
        m = Machine(self, new, cfg.machines[new], bool(name) and self.setting(f"disconnected:{name}") == "1")
      else:
        cfg, m = self.config(), self.machine(name)
      keeps = bool(name) and self.machine(name).host == m.host
    return {"cfg": cfg, "m": m, "keeps": keeps, "as_edited": as_edited, "fingerprint": machine_fingerprint(cfg.machines[m.name])}

  def test_run(self, t, step=None, cancelled=lambda: False) -> dict:
    """The test of test_setup's t (test_machine's answer). step(ended, what): the step before ended ({state: ok | failed,
    output}; None: the first), what starts (None: it was the last): HEAD, "environment E" at each as it comes, REQUIRES."""
    step = step or (lambda ended, what: None)
    cfg, m, as_edited = t["cfg"], t["m"], t["as_edited"]
    step(None, HEAD)
    root = m.resolve_root()
    if t["keeps"]:  # (not of a host not saved, nor a new one's: a setting of its id would take that id: new_entity_id)
      self.set_setting(f"root:{m.name}:{m.root_expr}", root)
    targets = cfg.target_names(m.name)  # (each environment of it: loaded, and what it has)
    blocks = []
    for x in targets:
      mc = cfg.targets[x]
      values = {**{k: text_of(v) for k, v in mc.get("vars", {}).items()}, "root": root, "machine": m.name, "env": env_of(x) or ""}
      lists = {k: elements_of(v) for k, v in mc.get("vars", {}).items()}
      env = PLACEHOLDER.sub(lambda p: values.get(p[1], p[0]), expand_patterns("\n".join(as_lines(mc.get("env"))), lists, x))
      wrapper = text_of(mc.get("wrapper", ""))
      blocks.append(f'''echo "{MARK} env {env_of(x)}"
d=$(mktemp -d -p "$T")
cat > "$d/env.sh" <<'{EOF}'
{env}
{EOF}
cat > "$d/fp.sh" <<'{EOF}'
source "$1" > /dev/null 2>&1 || echo "env: loading failed (exit code $?)"
{FINGERPRINT}{EOF}
{wrapper} bash -l "$d/fp.sh" "$d/env.sh" 2>&1 < /dev/null | grep -v '^env '
rm -rf "$d"
''')
    lines, part = [], {"env": None, "at": 0}  # (the part under way: HEAD (env None), or an environment's, from its line at)

    def ended():
      body = "\n".join(lines[part["at"]:]).strip()
      return {"state": "ok" if part["env"] is None or env_result(part["env"], body)["ok"] else "failed", "output": body}

    def line(text):
      if text.startswith(MARK + " env "):
        step(ended(), f"environment {text[len(MARK) + 5:]}")
        part.update(env=text[len(MARK) + 5:], at=len(lines) + 1)
      lines.append(text)
    limit = 60 + 180 * len(blocks)  # (60: none, still ssh, root and git)
    if cancelled():
      raise TestCancelled()
    # (T: the environments' files there, removed also when it is cancelled or runs too long)
    if not m.sh_lines(f'''T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; trap 'exit 143' TERM HUP
echo "root: {root}"
echo "git: $(git --version 2>&1)"
''' + "".join(blocks), line, cancelled, timeout=limit):
      if cancelled():
        raise TestCancelled()
      raise RuntimeError(f"{m.name}: no answer after {round(limit / 60)} min")
    res = "\n".join(lines).strip()
    head, *chunks = res.split(MARK + " env ")
    out, envs = head.strip(), []
    for chunk in chunks:  # (each environment's: the line that says it did not load, if it did not)
      e, _, body = chunk.partition("\n")
      envs.append(env_result(e, body))
      out += f"\n\n--- environment {e}\n" + body.strip()
    if not targets:
      out += f"\n\n{m.name} has no environment yet: nothing is built there until it has one (with the env lines that load it)"
    built = any(x in targets for c in cfg.codes for v in cfg.variants(c) for x in cfg.machines_of(c, v))
    step(ended(), REQUIRES if built else None)
    requires = self.test_requires(m, cfg, targets, root) if built else []
    if cancelled():
      raise TestCancelled()
    if requires:
      req = "\n".join(
        f"{r['what']}: {r['lines'][0]}" if not r["ok"] and not r["missing"]  # (it does not render)
        else f"{r['what']}: " + (f"NOT SET: {', '.join(r['missing'])}" if r["missing"] else "required variables set")
        + "".join("\n  " + l for l in r["lines"]) for r in requires)
      out += "\n\nrequires_env of the codes built here:\n" + req
    if built:
      step({"state": "ok" if all(r["ok"] for r in requires) else "failed", "output": req if requires else ""}, None)
    return {"output": out, "root": root, "of": {"host": m.host, "root": m.root_expr}, "as_edited": as_edited, "envs": envs, "requires": requires}

  def test_requires(self, m: Machine, cfg: Config, targets, root) -> list[dict]:
    """The environment variables the codes built there require (with the environment of each): [{what, ok, missing,
    lines}] (a build that does not render: its error the line), rendered with cfg (as edited, maybe)."""
    parts, out = [], []
    with self.as_config(cfg):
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
    if parts:
      res = m.sh("\n".join(p for _, p in parts), timeout=60 + 60 * len(parts)).decode("utf-8", "replace")
      for chunk in res.split(MARK + " ")[1:]:
        what, _, body = chunk.partition("\n")
        missing = [l.split()[1] for l in body.splitlines() if l.startswith("missing ")]
        out.append({"what": what, "ok": not missing, "missing": missing,
                    "lines": [l.split(" ", 1)[1] for l in body.splitlines() if l.startswith("required ")]})
    return out

  # the result kept: the machine's status
  def test_kept(self, t, fn) -> dict:
    """fn's result (test_run), kept by test_keep; a failure of the machine (ssh, a time limit) too, as {error}, and raised.
    Not a disconnected machine's (not tested), nor one cancelled."""
    try:
      res = fn()
    except Disconnected:
      raise
    except (RuntimeError, subprocess.TimeoutExpired) as e:  # (NoAnswer too)
      self.test_keep(t, {"error": str(e)})
      raise
    self.test_keep(t, res)
    return res

  def test_keep(self, t, result) -> bool:
    """Keeps a test's result as its machine's status (machine_tests) when its settings are those saved now, as it ends
    (a test as edited too, saved meanwhile or no real edit; a new one added meanwhile); any other is only its editor's."""
    try:
      saved = self.config().machines.get(t["m"].name)
    except ValueError:  # (the configuration does not read now)
      return False
    if saved is None or machine_fingerprint(saved) != t["fingerprint"]:
      return False
    self.x("INSERT OR REPLACE INTO machine_tests (machine, at, ok, fingerprint, result) VALUES (?, ?, ?, ?, ?)",
           (t["m"].name, time.time(), int(test_ok(result)), t["fingerprint"], json.dumps(result)))
    return True

  # in the background (the page: it goes on while the page shows something else, or none)
  def test_start(self, name, form=None, raw=None, renames=None, key=None) -> dict:
    """Starts the Test of machine name (_new: a new one, as edited) in the background, as saved or as edited (form or
    raw); its state (test_state's now or edited) kept under its key: NAME, NAME~edited, or _new~TOKEN (key, the page's
    TOKEN: a new one in two tabs, two tests). One under way for the key: its state (no second one)."""
    new = name == "_new"
    if new and not (key and NEW_KEY.fullmatch(key)):
      raise ValueError("A new machine's test needs a key: _new~TOKEN")
    if new and form is None and raw is None:
      raise ValueError("A new machine is tested as edited: form or raw")
    as_edited = form is not None or raw is not None
    key = key if new else f"{name}~edited" if as_edited else name
    with self.tests_lock:
      for k in [k for k, s in self._tests.items() if k.startswith("_new~") and s["state"] != "testing" and time.time() - s["started"] > 86400]:
        del self._tests[k]
    st, work = self.test_job(key, lambda: self.test_setup(None if new else name, form, raw, renames), said=not new)
    if work:
      threading.Thread(target=work, daemon=True, name=f"test-{key}").start()
    return copied(st)

  def test_job(self, key, setup, gate=None, said=True, group=None):
    """A test under key (test_start's): (its state, the work that tests: None, one under way for the key, its state).
    setup(): test_setup's t (a draft Save refuses: its error, at once). gate: the work waits for it (Test all's 4 at a
    time: waiting meanwhile). said: its end in the log (not a new machine's); group: Test all's (test_said)."""
    with self.tests_lock:
      if (st := self._tests.get(key)) and st["state"] == "testing":
        return st, None
    t = setup()
    with self.tests_lock:
      if (st := self._tests.get(key)) and st["state"] == "testing":
        return st, None
      st = self._tests[key] = {"state": "testing", "started": time.time(), "ended": None, "as_edited": t["as_edited"], "id": t["m"].name,
                               "steps": [], "fingerprint": t["fingerprint"], "result": None, "error": None, "waiting": gate is not None}

    def step(ended, what):
      with self.tests_lock:
        if ended and st["steps"]:
          st["steps"][-1].update(ended, ended=time.time())
        if what:
          st["steps"].append({"what": what, "state": "testing", "started": time.time()})

    def end(state, **kw):
      if said or group is not None:  # (before its state: who waits for it, the CLI, finds it in the log)
        self.test_said(t, state, kw, group)
      with self.tests_lock:
        for s in st["steps"]:
          if s["state"] == "testing":
            s.update(state="cancelled" if state == "cancelled" else "failed", ended=time.time())
        st.update(state=state, ended=time.time(), **kw)
      self.changed()

    def work():
      while gate is not None and not gate.acquire(timeout=0.25):  # (its turn; cancelled while it waits: at once)
        if st.get("cancel"):
          return end("cancelled")
      try:
        with self.tests_lock:
          st.update(waiting=False, started=time.time())
        if st.get("cancel"):
          raise TestCancelled()
        end("done", result=self.test_kept(t, lambda: self.test_run(t, step, lambda: st.get("cancel"))))
      except TestCancelled:
        end("cancelled")
      except Disconnected:
        end("error", error=f"{t['cfg'].title('machines', t['m'].name)} is disconnected: connect it first")
      except Exception as e:  # noqa: BLE001
        end("error", error=str(e))
      finally:
        if gate is not None:
          gate.release()
    return st, work

  def test_said(self, t, state, kw, group=None):
    """The event of a test that ended: 'tested ✓', 'tested as edited ✗: …'; of Test all's (group: {names, ended, skipped,
    all}) one when its last one ended: 'Tested all machines: 4 ✓, 1 ✗ (jureca: …)'. A cancelled one: none."""
    try:
      name, cfg = t["m"].name, t["cfg"]
      ok = state == "done" and test_ok(kw.get("result") or {})
      problem = None if ok else kw.get("error") or test_problem(kw.get("result") or {}) or "failed"
      problem = problem and (problem.strip().splitlines() or [""])[0][:200]  # (in a line)
      if group is not None and not group["all"] and len(group["names"]) == 1 and not group["skipped"]:  # (one named: as its own Test)
        group = None
      if group is None:
        if state != "cancelled":
          self.event("test_machine", "machine", name, f"tested{' as edited' if t['as_edited'] else ''} " + ("✓" if ok else f"✗: {problem}"),
                     detail={"ok": ok, **({"problem": problem} if problem else {})})
        return
      with self.tests_lock:
        group["ended"][name] = (state, ok, problem)
        if len(group["ended"]) < len(group["names"]):
          return
        ended = dict(group["ended"])
      if all(x[0] == "cancelled" for x in ended.values()):
        return
      good = sum(x[1] for x in ended.values())
      bad = {n: x[2] for n, x in ended.items() if x[0] != "cancelled" and not x[1]}
      off = sum(x[0] == "cancelled" for x in ended.values())
      parts = [f"{good} ✓"] if good else []
      parts += [f"{len(bad)} ✗ (" + "; ".join(f"{cfg.title('machines', n)}: {why}" for n, why in list(bad.items())[:2]) + (", …" if len(bad) > 2 else "") + ")"] if bad else []
      parts += [f"{off} cancelled"] if off else []
      parts += [f"{len(group['skipped'])} not connected"] if group["skipped"] else []
      head = "Tested all machines" if group["all"] else f"Tested {len(group['names']) + len(group['skipped'])} machine{'s' if len(group['names']) + len(group['skipped']) > 1 else ''}"
      self.event("test_machine", "machine", None, f"{head}: {', '.join(parts)}", detail={"ok": good, "failed": bad, "cancelled": off, "skipped": group["skipped"]},
                 of=[("machine", n) for n in ended])
    except Exception as e:  # noqa: BLE001  (the log never stands in the way of a test)
      log.warning(f"events: test: {e}")

  def test_state(self, name, key=None) -> dict:
    """The Test of machine name: {now: the test of its saved settings under way or ended (test_start's state; none since
    shipyard was started: null), edited: as edited (key: a new one's _new~TOKEN), kept: {at, ok, current (of its saved
    settings now), result} (its last of saved settings: its status; null: never), fingerprint (of its saved settings now)}."""
    new = name == "_new"
    with self.tests_lock:
      now = None if new else copied(self._tests.get(name))
      edited = copied(self._tests.get(key if new else f"{name}~edited")) if key or not new else None
    fp, kept = None, None
    if not new:
      try:
        saved = self.config().machines.get(name)
      except ValueError:
        saved = None
      fp = machine_fingerprint(saved) if saved is not None else None
      for r in self.q("SELECT at, ok, fingerprint, result FROM machine_tests WHERE machine=?", (name,)):
        kept = {"at": r["at"], "ok": bool(r["ok"]), "current": r["fingerprint"] == fp, "result": json.loads(r["result"] or "{}")}
    return {"now": now, "edited": edited, "kept": kept, "fingerprint": fp}

  def test_cancel(self, name, key=None) -> dict:
    """Cancels the Test of machine name under way: key's, or (none) as saved and as edited."""
    with self.tests_lock:
      for k in [key] if key else [name, f"{name}~edited"]:
        if (st := self._tests.get(k)) and st["state"] == "testing":
          st["cancel"] = True
    return self.test_state(name, key)

  # Test all (the machines' list, shipyard machine test)
  def test_all(self, names=None) -> dict:
    """Tests machines with their saved settings (names; None: all), TESTS_AT_ONCE at a time in the background, each under
    its key as test_start's (one under way: that one). One not connected now is not tested, nor connected: skipped,
    its kept result stays. tests_all's answer."""
    cfg = self.config()
    names_given = bool(names)
    names = list(dict.fromkeys(names)) if names else list(cfg.machines)
    if missing := [n for n in names if n not in cfg.machines]:
      raise ValueError(f"No machine {', '.join(missing)}")
    skipped, works = {}, []
    group = {"names": set(), "ended": {}, "skipped": skipped, "all": not names_given}  # (its one event: test_said)
    for n in names:
      if why := self.not_connected(self.machine(n)):
        skipped[n] = why
        continue
      _, work = self.test_job(n, lambda n=n: self.test_setup(n), self.tests_gate, group=group)
      if work:
        group["names"].add(n)
        works.append((n, work))
    for n, work in works:  # (each started once the group knows them all)
      threading.Thread(target=work, daemon=True, name=f"test-{n}").start()
    with self.tests_lock:
      self._tests_all = {"since": time.time(), "names": names, "skipped": skipped}
    self.changed()
    return self.tests_all()

  def tests_all(self) -> dict:
    """Each machine's test as the list shows it: {machines: {NAME: {state (testing, done, error, cancelled: its test of the
    saved settings since shipyard was started; offline: skipped by the last Test all and not tested since; null), waiting
    (for its turn), started, ok, at, current, problem (of its kept test: its status; ok null: never tested), offline (not
    connected now: disconnected or closed, as last looked at; null: connected), hint}}, since, n, done (of the last Test
    all: when, how many it tests, how many of them ended), skipped {NAME: why}}. No machine is asked."""
    try:
      machines = self.config().machines
    except ValueError:
      machines = {}
    conns = self.connections()
    kept = {r["machine"]: r for r in self.q("SELECT machine, at, ok, fingerprint, result FROM machine_tests")}
    with self.tests_lock:
      now = {n: copied(self._tests.get(n)) for n in machines}
      last = dict(self._tests_all or {})
    out = {}
    for n, mc in machines.items():
      st, k, c = now[n], kept.get(n), conns.get(n) or {}
      if not st and n in last.get("skipped", {}) or st and n in last.get("skipped", {}) and st["started"] < last["since"]:
        st = {"state": "offline", "started": None}
      out[n] = {"state": st and st["state"], "waiting": bool(st and st.get("waiting")), "started": st and st["started"],
                "ok": bool(k["ok"]) if k else None, "at": k and k["at"], "current": k["fingerprint"] == machine_fingerprint(mc) if k else None,
                "problem": test_problem(json.loads(k["result"] or "{}")) if k else None,
                "offline": c["state"] if c.get("state") in ("disconnected", "closed") else None, "hint": c.get("hint")}
    tested = [n for n in last.get("names", []) if n not in last.get("skipped", {}) and n in out]
    return {"machines": out, "since": last.get("since"), "n": len(tested), "skipped": last.get("skipped", {}),
            "done": sum(out[n]["state"] != "testing" for n in tested)}
