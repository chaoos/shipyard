"""Following builds: polling them, finishing them, their logs, listings and CMake cache."""

from __future__ import annotations
import json
import re
import shlex
import threading
import time
from functools import partial
from typing import TYPE_CHECKING

from ..hub import EOF, job_state_sh
from ..common import ACTIVE, BAD, CONFIG_LOG_MAX, KIND_LABEL, LOG_CHUNK, LOG_TXT_MAX, MARK, POLL_SECONDS, log
from ..logs import (ANSI_RE, COUNT_SH, parse_listing, PROGRESS_GREP, fingerprint_diff, fingerprint_sh, log_sections, missing_of,
                    parse_progress, parse_tests, scan_diagnostics, tests_text)
from ..buildsys import cache_compare, parse_cache
from ..names import base_of

if TYPE_CHECKING:
  from ..machines import Machine


class Polling:
  """Yard: following builds, their logs, listings and CMake cache."""

  def poller(self):
    """The thread that follows the builds and runs: it waits for no machine (poll)."""
    while True:
      try:
        self.config()  # (a file of it changed on disk: read again, the pages told: an open editor loaded again)
      except ValueError:
        pass
      try:
        self.poll(wait=False)
        self.poll_runs(wait=False)
      except Exception:
        log.exception("poller")
      self.events_sweep()  # (what came of it, in the log: never raises)
      time.sleep(POLL_SECONDS)

  @staticmethod
  def memory_sh(b) -> str:
    """Shell on the machine: the resident memory (kB) and number of the build's processes (its session),
    and the machine's total and available memory (kB); nothing if it runs on another node (it cannot be seen)."""
    d = shlex.quote(b["jobdir"])
    return (f's=$(cat {d}/session 2>/dev/null); if [ -n "$s" ] && [ "$(hostname)" = {shlex.quote(b["node"] or "")} ]; then '
            f'echo "$(ps -o rss= -s "$s" 2>/dev/null | awk \'{{t+=$1; n++}} END {{print t+0, n+0}}\') '
            f'$(awk \'/^MemTotal:/ {{t=$2}} /^MemAvailable:/ {{a=$2}} END {{print t+0, a+0}}\' /proc/meminfo)"; fi')

  def poll(self, wait=True):
    """(poller) The builds that run, one call per machine, each on a thread of its own: one that hangs holds up its own only.
    wait: until all have answered; else one still asked is left."""
    names = dict.fromkeys(base_of(b["machine"]) for b in self.q("SELECT machine FROM builds WHERE state='running' ORDER BY id"))
    ts = [self.apart(("builds", name), partial(self.poll_machine, name), after=wait) for name in names]
    for t in ts if wait else ():
      t.join()

  def poll_machine(self, name):
    builds = [b for b in self.q("SELECT * FROM builds WHERE state='running' ORDER BY id") if base_of(b["machine"]) == name]
    try:
      m = self.machine(name)
      if m.disconnected or not builds:
        return
      # its state, the end of its log, and the last line that says where it is (from the whole log:
      # the end may be all warnings)
      parts = [f'echo "{MARK} {b["id"]} {job_state_sh(shlex.quote(b["jobdir"]))}"; '
               f'tail -c 6000 {shlex.quote(b["jobdir"])}/log 2>/dev/null; echo; echo "{MARK}P"; '
               f'{PROGRESS_GREP} {shlex.quote(b["jobdir"])}/log 2>/dev/null | tail -n 1; echo "{MARK}M"; '
               f'{self.memory_sh(b)}; echo "{MARK}W"; {COUNT_SH.replace("{log}", shlex.quote(b["jobdir"]) + "/log")}'
               for b in builds]
      out = m.sh("\n".join(parts) + "\ntrue", timeout=60).decode("utf-8", "replace")
      self.poll_errors.pop(name, None)
    except Exception as e:
      self.poll_errors[name] = str(e)
      return
    for chunk in out.split(MARK + " ")[1:]:
      head, _, rest = chunk.partition("\n")
      rest, _, counts = rest.rpartition(MARK + "W\n")
      rest, _, mem = rest.rpartition(MARK + "M\n")
      tail, _, where = rest.rpartition(MARK + "P\n")
      bid, state = (head.split() + ["lost"])[:2]
      bid = int(bid)
      self.track_memory(bid, mem)
      self.track_counts(bid, counts)
      if self.tails.get(bid) != tail:
        self.tails[bid] = tail
        self.track_progress(bid, where or tail)
        self.changed()
      if state != "running":
        self.finish(m, bid, int(state) if state.lstrip("-").isdigit() else None)

  def track_progress(self, bid, tail):
    """The progress of a running build and the time it needs still, at the pace since its first
    progress line (a configure step in between starts over)."""
    p = parse_progress(tail)
    old = self.progress.get(bid) or {}
    if p is None:
      return
    if "pct" not in p:
      if old.get("phase") == p["phase"] and p["phase"] == "build" and "pct" in old:
        return  # (warnings after the last progress line, or the log tail is all diagnostics)
      self.progress[bid] = p
      self.save_progress(bid)
      return
    now = time.time()
    if old.get("phase") != "build" or "t0" not in old or p["pct"] < old.get("p0", 0):
      p["t0"], p["p0"] = now, p["pct"]
    else:
      p["t0"], p["p0"] = old["t0"], old["p0"]
    gained, spent = p["pct"] - p["p0"], now - p["t0"]
    p["eta"] = spent * (100 - p["pct"]) / gained if gained > 0 and spent > 5 else None
    self.progress[bid] = p
    self.save_progress(bid)

  def track_counts(self, bid, text):
    nums = [int(x) for x in text.split() if x.isdigit()]
    if len(nums) == 2 and self.live_counts.get(bid) != nums:
      self.live_counts[bid] = nums
      self.x("UPDATE builds SET live_counts=? WHERE id=?", (json.dumps({"warnings": nums[0], "errors": nums[1]}), bid))

  def track_memory(self, bid, text):
    nums = text.split()
    if len(nums) != 4 or not all(n.isdigit() for n in nums):
      return
    rss, procs, total, avail = map(int, nums)
    if not procs:
      return
    old = self.memory.get(bid) or {}
    m = {"rss": rss, "procs": procs, "total": total, "avail": avail, "peak": max(rss, old.get("peak", 0))}
    if m != old:
      self.memory[bid] = m
      self.x("UPDATE builds SET memory=?, peak_mem=? WHERE id=?", (json.dumps(m), m["peak"], bid))

  def save_progress(self, bid):
    """(in the database: other shipyard processes, e.g. status, show it too)"""
    p = self.progress.get(bid)
    self.x("UPDATE builds SET progress=? WHERE id=?", (json.dumps(dict(p, at=time.time())) if p else None, bid))

  def progress_of(self, b) -> dict | None:
    if not b or b["state"] != "running":
      return None
    self.saw("progress", b["id"], lambda: self.progress_now(b["id"]))
    p = self.progress.get(b["id"])
    if p is None:  # (followed by another shipyard process)
      p = json.loads(self.one("SELECT progress FROM builds WHERE id=?", (b["id"],))["progress"] or "null")
      if p and p.get("eta") is not None:
        p["eta"] = max(0, p["eta"] - (time.time() - p["at"]))
    p = {k: v for k, v in p.items() if k not in ("t0", "p0", "at")} if p else {}
    mem = self.memory.get(b["id"])
    if mem is None:
      mem = json.loads(self.one("SELECT memory FROM builds WHERE id=?", (b["id"],))["memory"] or "null")
    if mem:
      p["mem"] = mem
    counts = json.loads(self.one("SELECT live_counts FROM builds WHERE id=?", (b["id"],))["live_counts"] or "null")
    if counts:
      p["counts"] = counts
    return p or None

  def finish(self, m: Machine, build_id, rc):
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,), f"No build {build_id}")
    d = shlex.quote(b["jobdir"])
    try:
      out = m.sh(f'cat {d}/phase {d}/configured 2>/dev/null; echo "test_exit=$(cat {d}/test_exit 2>/dev/null)"; '
                 f'echo "config_state=$(cat {d}/config_state 2>/dev/null || echo "?")"; '
                 f'echo "{MARK}"; cat {d}/missing 2>/dev/null; echo "{MARK}"; head -n 1 {d}/env_errors 2>/dev/null; echo "{MARK}"; '
                 f'cat {d}/fingerprint 2>/dev/null; echo "{MARK}"; cat {d}/log 2>/dev/null; true', timeout=300)
      head, missing, env_err, fp, text = out.split(MARK.encode() + b"\n", 4)
      missing = missing.decode().split()
      env_err = env_err.decode("utf-8", "replace").strip()
      (self.logs / f"{build_id}.log").write_bytes(text)  # (as it is: offsets stay those of the log on the machine)
      self.x("UPDATE builds SET sections=? WHERE id=?", (json.dumps(log_sections(text)), build_id))
      fp = fp.decode("utf-8", "replace")
      words = head.decode().split()
      phase = next((w for w in words if w in ("env", "configure", "unconfigured", "build", "install", "test")), None)
      config_state = next((w[13:] for w in words if w.startswith("config_state=")), "?")
      config_state = None if config_state == "?" else config_state
      configured = next((w for w in words if w in ("ran", "skipped")), None)
      test_exit = next((int(w[10:]) for w in words if w.startswith("test_exit=") and w[10:].lstrip("-").isdigit()), None)
    except Exception as e:
      log.warning(f"build {build_id}: could not fetch its log: {e}")
      fp, phase, configured, missing, text, test_exit, config_state, env_err = "", None, None, [], b"", None, None, ""
    try:  # (the config.log of its configure step, if it wrote one: autotools)
      cl = m.sh(f'[ -f {d}/config.log ] && tail -c {CONFIG_LOG_MAX} {d}/config.log; true', timeout=300)
      if cl:
        (self.logs / f"{build_id}.config.log").write_bytes(cl)
    except Exception as e:
      log.warning(f"build {build_id}: could not fetch its config.log: {e}")
    tests = parse_tests(text, test_exit) if test_exit is not None else None
    cancelled = b["error"] == "cancelling"
    state = "lost" if rc is None else "done" if rc == 0 else "cancelled" if cancelled else "failed"
    error = (f"No heartbeat for a while (killed? the machine rebooted?): see {b['jobdir']}" if rc is None
             else None if rc == 0 else "cancelled" if cancelled
             else f"the environment (env.sh) failed on {b['machine']}: {env_err}" if phase == "env" and env_err
             else f"environment variables not set on {b['machine']}: {', '.join(missing)}" if phase == "env"
             else f"configure step failed: exit code {rc}" if phase == "configure"
             else "not configured: Configure first (or Update)" if phase == "unconfigured"
             else f"install step failed: exit code {rc}" if phase == "install"
             else tests_text(tests) if b["kind"] == "test" and tests else f"exit code {rc}")
    if b["kind"] == "test" and b["target"] and tests and tests.get("total") == 0 and state == "done":
      state, error = "failed", f"no test matches {b['target']}"
    if error and rc and re.search(rb"Does not match the generator used previously|CMakeCache\.txt directory .* is different", text or b""):
      error += "; the build directory was configured differently before: Clean, then Update starts it anew"
    self.x("UPDATE builds SET state=?, exit_code=?, finished=?, error=?, fingerprint=?, phase=?, configured=?, tests=?, "
           "config_state=? WHERE id=? AND state='running'", (state, rc, time.time(), error, fp or None, phase, configured,
                                                             json.dumps(tests) if tests else None, config_state, build_id))
    self.tails.pop(build_id, None)
    self.progress.pop(build_id, None)
    self.memory.pop(build_id, None)
    self.live_counts.pop(build_id, None)
    self.x("UPDATE builds SET progress=NULL, memory=NULL, live_counts=NULL WHERE id=?", (build_id,))
    self.diagnostics(build_id)
    log.info(f"build {build_id}: {b['code']}@{b['machine']}:{b['variant']} {state}")
    if state == "done" and (b["kind"] or "build") in ("build", "compile", "configure"):  # (its targets and tests now)
      threading.Thread(target=self.list_after_build, args=(b["code"], b["machine"], b["variant"]), daemon=True).start()
    if state in ("done", "failed") and (b["kind"] or "build") in ("build", "configure") and configured == "ran":  # (what CMake made of it)
      threading.Thread(target=self.cache_after_build, args=(b["code"], b["machine"], b["variant"], build_id), daemon=True).start()
    self.wake.set()

  def diagnostics(self, build_id) -> dict | None:
    """The warnings and errors of a finished job (scanned from its log once, then kept), by part of the log;
    new: the warnings of a part that the last successful job before it that ran that part did not have."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,), f"No build {build_id}")
    if b["state"] in ACTIVE:
      return None
    f = self.logs / f"{build_id}.log"
    if b["warnings"] is None or (b["diag_parts"] is None and f.exists()):  # (also: scanned before it had parts)
      if not f.exists():
        return None
      d = scan_diagnostics(f.read_bytes())
      earlier = self.q("SELECT * FROM builds WHERE code=? AND machine=? AND variant=? AND state='done' AND id<? "
                       "ORDER BY id DESC LIMIT 30", (b["code"], b["machine"], b["variant"], build_id))
      new, compared = 0, False
      for part in {x["phase"] for x in d["items"]}:
        prev = next((e for e in earlier if part == "prep" or part in (self.sections_of(e) or {})), None)
        before = self.diagnostics(prev["id"]) if prev else None
        if before is None:
          continue
        compared = True
        # new: not in that part before, by file and message (a warning that only moved a few lines is old)
        old = {(x["kind"], x["file"], x["msg"]) for x in before["items"] if x.get("phase", "build") == part}
        for x in d["items"]:
          if x["phase"] == part and x["kind"] == "warning" and (x["kind"], x["file"], x["msg"]) not in old:
            x["new"] = True
            new += 1
      new = new if compared else None
      self.x("UPDATE builds SET warnings=?, warnings_total=?, warnings_new=?, errors=?, cmake_warnings=?, diagnostics=?, "
             "diag_parts=? WHERE id=?", (d["warnings"], d["warnings_total"], new, d["errors"], d["cmake_warnings"],
                                         json.dumps(d["items"]), json.dumps(d["parts"]), build_id))
      return dict(d, warnings_new=new)
    items = json.loads(b["diagnostics"] or "[]")
    if items and "at" not in items[0] and f.exists():  # (scanned before they had their line in the log: only that added)
      def key(x):
        return x["kind"], x["file"], x["line"], x["msg"], x.get("phase", "build")
      at = {}
      for x in scan_diagnostics(f.read_bytes())["items"]:
        at.setdefault(key(x), x["at"])
      items = [dict(x, at=at.get(key(x))) for x in items]
      self.x("UPDATE builds SET diagnostics=? WHERE id=?", (json.dumps(items), build_id))
    return {"warnings": b["warnings"], "warnings_total": b["warnings_total"], "warnings_new": b["warnings_new"],
            "errors": b["errors"], "cmake_warnings": b["cmake_warnings"], "items": items,
            "parts": json.loads(b["diag_parts"] or "{}")}

  def cancel(self, build_id):
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,), f"No build {build_id}")
    if b["state"] in ("queued", "starting"):
      self.x("UPDATE builds SET state='cancelled', finished=?, error='cancelled' WHERE id=? AND state IN ('queued', 'starting')",
             (time.time(), build_id))
    elif b["state"] == "running":
      self.x("UPDATE builds SET error='cancelling' WHERE id=?", (build_id,))
      self.machine(b["machine"]).sh(f"touch {shlex.quote(b['jobdir'])}/cancel", timeout=30)
    else:
      raise ValueError(f"Build {build_id} is {b['state']}")
    self.wake.set()
    self.event("cancel", "code", b["code"], f"cancelled {KIND_LABEL.get(b['kind'] or 'build', 'build')} {build_id}", {"builds": [build_id]},
               of=[("machine", b["machine"])])

  def config_log(self, build_id) -> dict:
    """The config.log of a build's configure step (autotools), or of the last one before it that has one (its
    configure skipped: the build directory as that one configured it): {build (whose), text, size, cut (only its
    end: a long one)}; build None: none."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,), f"No build {build_id}")
    for x in [b] + self.q("SELECT id FROM builds WHERE code=? AND machine=? AND variant=? AND id<? ORDER BY id DESC LIMIT 200",
                          (b["code"], b["machine"], b["variant"], build_id)):
      f = self.logs / f"{x['id']}.config.log"
      if f.exists():
        data = f.read_bytes()
        return {"build": x["id"], "text": data.decode("utf-8", "replace"), "size": len(data), "cut": len(data) >= CONFIG_LOG_MAX}
    return {"build": None, "text": "", "size": 0, "cut": False}

  def read_log(self, build_id, offset=0, part=None) -> tuple[str, int, str, int]:
    """(log text from byte offset, at most LOG_CHUNK bytes, the new offset, state, the size of the whole log).
    A running build is read on its machine. part: only that part of a finished job's log (offsets within it)."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,), f"No build {build_id}")
    f = self.logs / f"{build_id}.log"
    if part:
      rng = (self.sections_of(b) or {}).get(part)
      if not rng or not f.exists():
        return "", 0, b["state"], 0
      start, end = rng
      with open(f, "rb") as fh:
        fh.seek(start + int(offset))
        data = fh.read(max(0, min(LOG_CHUNK, end - start - int(offset))))
      cut = len(data)
      while cut and (data[cut - 1] & 0xC0) == 0x80:
        cut -= 1
      if cut and data[cut - 1] >= 0xC0:
        cut -= 1
      cut = cut if cut else len(data)
      return data[:cut].decode("utf-8", "replace"), int(offset) + cut, b["state"], end - start
    if b["state"] == "running" and b["jobdir"]:
      log_ = shlex.quote(b["jobdir"]) + "/log"
      out = self.machine(b["machine"]).sh(f'echo "$(wc -c < {log_} 2>/dev/null || echo 0)"; '
                                          f"tail -c +{int(offset) + 1} {log_} 2>/dev/null | head -c {LOG_CHUNK}; true", timeout=20)
      head, _, data = out.partition(b"\n")
      size = int(head) if head.strip().isdigit() else 0
    elif f.exists():
      size = f.stat().st_size
      with open(f, "rb") as fh:
        fh.seek(int(offset))
        data = fh.read(LOG_CHUNK)
    else:
      data, size = b"", 0
    if b["error"] and b["state"] in BAD and not f.exists() and offset == 0:
      data += f"[shipyard] {b['error']}\n".encode()
    cut = len(data)
    while cut and (data[cut - 1] & 0xC0) == 0x80:  # (not in the middle of a character)
      cut -= 1
    if cut and data[cut - 1] >= 0xC0:
      cut -= 1
    cut = cut if cut else len(data)
    return data[:cut].decode("utf-8", "replace"), int(offset) + cut, b["state"], max(size, int(offset) + cut)

  def log_bytes(self, build_id, part=None) -> bytes:
    """The whole log as text (UTF-8), its colours taken off; part: only that part of it (b"": it has none). Of a
    job under way: what its machine has of it now, at most LOG_TXT_MAX bytes (a last line says so)."""
    b = self.one("SELECT * FROM builds WHERE id=?", (build_id,), f"No build {build_id}")
    f, data, cut = self.logs / f"{build_id}.log", b"", b""
    if b["state"] == "running" and b["jobdir"]:
      data = self.machine(b["machine"]).sh(f'head -c {LOG_TXT_MAX + 1} {shlex.quote(b["jobdir"])}/log 2>/dev/null; true', timeout=300)
      if len(data) > LOG_TXT_MAX:
        cut = f"\n[shipyard] cut at {LOG_TXT_MAX >> 20} MiB: shipyard log {build_id}\n".encode()
        data = data[:LOG_TXT_MAX].rsplit(b"\n", 1)[0] + cut  # (whole lines)
    elif f.exists():
      data = f.read_bytes()
    elif b["error"] and b["state"] in BAD:  # (as read_log)
      data = f"[shipyard] {b['error']}\n".encode()
    if part:
      rng = log_sections(data).get(part)
      data = data[slice(*rng)] if rng else cut.lstrip()  # (cut before it: says so)
    return ANSI_RE.sub("", data.decode("utf-8", "replace")).encode()

  def list_names(self, code, machine, variant) -> dict:
    """Run the code's list_targets and list_tests in its build directory on the machine (in its environment and
    wrapper) and keep what they print (listings): {at, targets, tests, error}."""
    m = self.machine(machine)
    r = self.render(code, machine, variant, self.root(m))
    if not r["lists_sh"]:
      raise ValueError(f"{code} has no list_targets or list_tests command (Configuration → {code})")
    build = shlex.quote(r["values"]["build"])
    script = [f'd=$(mktemp -d)\nif [ ! -f {build}/env.sh ]; then echo "{MARK}nobuild"; rm -rf "$d"; exit 0; fi']
    for k, sh in r["lists_sh"].items():
      script.append(f'cat > "$d/{k}.sh" <<\'{EOF}\'\n{sh}{EOF}\n'
                    f'{r["wrapper"]} bash -l "$d/{k}.sh" > "$d/{k}.out" 2> "$d/{k}.err" < /dev/null; rc=$?\n'
                    f'echo "{MARK}{k} $rc"; head -c 4000000 "$d/{k}.out"; echo "{MARK}err"; tail -c 2000 "$d/{k}.err"')
    script.append('rm -rf "$d"')
    out = m.sh("\n".join(script) + "\n", timeout=300).decode("utf-8", "replace")
    if f"{MARK}nobuild" in out:
      raise ValueError(f"{code}@{machine}:{variant} is not built there yet (no build directory): build it first")
    got, errors = {}, []
    for part in out.split(MARK)[1:]:
      head, _, body = part.partition("\n")
      w = head.split()
      if len(w) == 2 and w[0] in ("targets", "tests"):
        k, rc = w[0], w[1]
        got[k] = parse_listing(body, k)
        last = k
      elif w and w[0] == "err" and got:
        if rc != "0" or not got[last]:
          errors.append(f"list_{last}: exit code {rc}" + (f": {body.strip()[-300:]}" if body.strip() else "")
                        + ("" if got[last] else " (no names in its output)"))
    row = {"at": time.time(), "targets": got.get("targets"), "tests": got.get("tests"), "error": "; ".join(errors) or None}
    self.x("INSERT OR REPLACE INTO listings VALUES (?, ?, ?, ?, ?, ?, ?)",
           (code, machine, variant, row["at"], json.dumps(row["targets"]) if row["targets"] is not None else None,
            json.dumps(row["tests"]) if row["tests"] is not None else None, row["error"]))
    return row

  def list_after_build(self, code, machine, variant):
    try:
      if self.render(code, machine, variant)["lists_sh"]:
        self.list_names(code, machine, variant)
    except Exception as e:
      log.info(f"listing the targets of {code}@{machine}:{variant}: {e}")

  def read_cmake_cache(self, code, machine, variant, build_id=None) -> dict:
    """Read CMakeCache.txt in the build directory on the machine and keep its entries: {at, build, entries} (build: the
    job whose configure wrote it, if known: else the last one that configured)."""
    m = self.machine(machine)
    r = self.render(code, machine, variant, self.root(m))
    f = shlex.quote(r["values"]["build"] + "/CMakeCache.txt")
    out = m.sh(f'if [ -f {f} ]; then head -c 20000000 {f}; else echo "{MARK}none"; fi\n', timeout=120).decode("utf-8", "replace")
    if out.startswith(f"{MARK}none"):
      raise ValueError(f"{code}@{machine}:{variant}: no CMakeCache.txt in its build directory (not configured with CMake yet)")
    if build_id is None:
      last = self.q("SELECT id FROM builds WHERE code=? AND machine=? AND variant=? AND configured='ran' ORDER BY id DESC LIMIT 1",
                    (code, machine, variant))
      build_id = last[0]["id"] if last else None
    entries = parse_cache(out)
    row = {"at": time.time(), "build": build_id, "entries": entries}
    self.x("INSERT OR REPLACE INTO cmake_cache VALUES (?, ?, ?, ?, ?, ?)", (code, machine, variant, row["at"], build_id, json.dumps(entries)))
    return row

  def cache_after_build(self, code, machine, variant, build_id):
    try:
      self.read_cmake_cache(code, machine, variant, build_id)
    except Exception as e:
      log.info(f"reading the CMake cache of {code}@{machine}:{variant}: {e}")

  def cmake_cache(self, code, machine, variant) -> dict | None:
    rows = self.q("SELECT * FROM cmake_cache WHERE code=? AND machine=? AND variant=?", (code, machine, variant))
    return {"at": rows[0]["at"], "build": rows[0]["build"], "entries": json.loads(rows[0]["entries"])} if rows else None

  def explain_cache(self, x: dict, code, machine, variant, cache=None) -> dict:
    """x (an explain) with "cache": what CMake's cache in the build directory says of the -D of its configure command."""
    c = cache if cache is not None else self.cmake_cache(code, machine, variant)
    conf = (x.get("commands") or {}).get("configure") or {}
    if c and conf.get("text"):
      preset = {v["key"][7:]: v["final"] for v in x.get("values", []) if v["key"].startswith("option ") and v["events"]
                and v["events"][-1]["action"] == "preset"}
      x["cache"] = {"at": c["at"], "build": c["build"], "compare": cache_compare(conf["text"], c["entries"], preset),
                    "entries": c["entries"]}
    return x

  def listing(self, code, machine, variant) -> dict | None:
    rows = self.q("SELECT * FROM listings WHERE code=? AND machine=? AND variant=?", (code, machine, variant))
    if not rows:
      return None
    x = rows[0]
    return {"at": x["at"], "error": x["error"], **{k: json.loads(x[k]) if x[k] else None for k in ("targets", "tests")}}

  def check(self, code, machine, variant) -> dict:
    """The environment on the machine now, compared with the fingerprint of the last build."""
    ok = self.built(code, machine, variant)
    m = self.machine(machine)
    root = self.root(m)
    r = self.render(code, machine, variant, root)
    script = (f'd=$(mktemp -d)\ncat > "$d/env.sh" <<\'{EOF}\'\n{r["env_sh"]}{EOF}\n'
              f'cat > "$d/fp.sh" <<\'{EOF}\'\n{fingerprint_sh(r["requires_env"])}{EOF}\n'
              f'{r["wrapper"]} bash -l "$d/fp.sh" "$d/env.sh" 2> /dev/null < /dev/null\nrm -rf "$d"\n')
    now = m.sh(script, timeout=180).decode("utf-8", "replace")
    then = (ok or {}).get("fingerprint") or ""
    diff = fingerprint_diff(then, now) if ok else []
    self.x("INSERT OR REPLACE INTO checks VALUES (?, ?, ?, ?, ?, ?, ?)",
           (code, machine, variant, ok["id"] if ok else None, time.time(), now, "\n".join(diff)))
    return {"build": ok["id"] if ok else None, "fingerprint": now, "diff": diff, "missing": missing_of(now),
            "requires_env": r["requires_env"]}
