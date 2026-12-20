"""Collecting an attempt's files (../../docs/plan/40-data-points.md §3): once its job ended (failed attempts too), its
directory's stdout, stderr, step.sh, shipyard.step and the outputs of its step copied back into the study's
runs/TARGET/POINT/ID (as runs' are), its values taken (extract of its step), why it failed from its files; then the results:
results.csv a row per attempt that counts (repeat_states), its warm-ups as today. Files missing: an output of its step whose
condition holds that is not here (Fetch)."""

from __future__ import annotations
import hashlib
import json
import time
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from ..hub import NotFound
from ..common import log
from ..names import base_of
from ..studies import (col_of, derive_values, extract_metrics, failure_reason, file_pattern, results_csv, row_env, run_dir_name, run_files,
                       summary_csv, write_if_changed)
from ..studies.when import when_env
from .follow import ATT_FINAL
from .helpers import ran_profiled
from .jobscript import STEP_FILE, STEP_SCRIPT

if TYPE_CHECKING:
  from ..studies import Study

FAILED_STATES = ("failed", "timeout", "oom", "node_fail", "preempted", "lost")


def attempt_values(a) -> dict:
  """An attempt's data point's values (as it ran), with its computed values."""
  try:
    v = json.loads(a["point"] or "{}")
  except (TypeError, ValueError):
    v = {}
  try:
    v.update(json.loads(a.get("computed") or "{}"))
  except (TypeError, ValueError):
    pass
  return v


class AttemptCopying:
  """Yard: an attempt's files copied back, its values, the results of a study of data points."""

  def attempt_local(self, s: Study, a) -> Path:
    """An attempt's files here: its own directory, by its id (a run's of before converted: where it links them)."""
    if a.get("local"):
      p = Path(a["local"])
      return p if p.is_absolute() else s.dir / p
    return s.runs_dir / run_dir_name(a["target"]) / a["slug"] / str(a["id"])

  def attempts_ended(self, name, job_ids) -> None:
    """The attempts of jobs that ended: copied back on a thread of the machine's."""
    if not job_ids:
      return
    ids = [r["id"] for r in self.q(f"SELECT id FROM attempts WHERE copying IS NOT NULL AND job IN ({','.join('?' * len(job_ids))}) ORDER BY id", job_ids)]
    self.copy_attempts_apart(name, ids)

  def copy_attempts_apart(self, name, ids) -> None:
    ids = [i for i in ids if self.to_copy(("attempt", i))]
    if ids:
      self.apart(("acopies", name), partial(self.copy_attempts, name, ids), after=True)

  def copy_attempts_left(self, force_study=None) -> None:
    """(poller) Attempts whose copy was cut short (shipyard stopped), or whose job ended unseen: copied now."""
    mine, args = (" AND t.study=?", (force_study,)) if force_study else ("", ())
    by = {}
    for r in self.q("SELECT t.id, t.target FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.copying IS NOT NULL "
                    f"AND (j.state IS NULL OR j.state NOT IN ('queued', 'running', 'waiting', 'submitting')){mine} ORDER BY t.id", args):
      by.setdefault(base_of(r["target"]), []).append(r["id"])
    for name, ids in by.items():
      try:
        if self.machine(name).disconnected:
          continue
      except ValueError:
        continue
      self.copy_attempts_apart(name, ids)

  def copy_attempts(self, name, ids) -> None:
    studies = set()
    for i in ids:
      try:
        m = self.machine(name)
        if not m.disconnected and self.q("SELECT 1 FROM attempts WHERE id=? AND copying IS NOT NULL", (i,)):
          s = self.copy_attempt(m, i)
          if s:
            studies.add(s)
      except Exception as e:
        log.warning(f"attempt {i}: copying its files back: {e}")
      finally:
        self._copying.discard(("attempt", i))
    for name_ in studies:
      try:
        self.write_results(self.study(name_))
      except Exception as e:
        log.warning(f"study {name_}: its results: {e}")

  def copy_attempt(self, m, aid) -> str | None:
    """An attempt's files copied back, its values taken; then it is no longer copying. Its study's name (None: gone)."""
    a = self.one("SELECT * FROM attempts WHERE id=?", (aid,))
    try:
      try:
        s = self.study(a["study"])
      except (ValueError, NotFound) as e:
        self.x("UPDATE attempts SET problems=? WHERE id=?", (json.dumps([f"collect: {e}"]), aid))
        return None
      problems, metrics = [], {}
      values = attempt_values(a)
      local = self.attempt_local(s, a)
      off = self.attempt_off(s, a)
      more = [g for w, path, globs in getattr(s, "collect_if", []) if self.holds_for(s, w, a, values) is not False for g in globs]
      try:
        if a["dir"]:
          self.collect_run(m, s, {**a, "run_dir": a["dir"], "points": None}, problems, table="attempts", extra=([STEP_SCRIPT, STEP_FILE, *more], more))
      except Exception as e:
        problems.append(f"collect: {e}")
      if not self.q("SELECT 1 FROM attempts WHERE id=?", (aid,)):  # (deleted meanwhile)
        self.remove_local(local)
        return None
      try:
        if local.is_dir():
          metrics, more_p = extract_metrics(s, local, values, off=off)
          problems += more_p
        if a["state"] in FAILED_STATES and not a["error"]:
          self.x("UPDATE attempts SET error=? WHERE id=?", (failure_reason(local, a["exit_code"]) or None, aid))
      except Exception as e:
        problems.append(f"collect: {e}")
      self.x("UPDATE attempts SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), aid))
      return s.name
    finally:
      self.x("UPDATE attempts SET copying=NULL WHERE id=?", (aid,))

  @staticmethod
  def holds_for(s: Study, w, a, values) -> bool | None:
    """An output's condition of an attempt (None: not known)."""
    try:
      return s.holds(w, when_env(values, values.get("code") or s.code, a.get("variant"), None, a["target"], None, a["rep"]))
    except Exception:
      return None

  def attempt_off(self, s: Study, a) -> set:
    """The output files not expected of an attempt (their condition False of it): names and paths."""
    values, out = attempt_values(a), set()
    for o in s.outputs:
      w = s.whens.get(o["name"])
      if w is not None and self.holds_for(s, w, a, values) is False:
        out |= {o["name"], s.output_paths.get(o["name"], o["name"])}
    return out

  def attempt_missing(self, s: Study, a) -> list[str]:
    """The outputs of a completed attempt's step (their condition not False of it) not here: their names."""
    if a["state"] != "completed":
      return []
    local = self.attempt_local(s, a)
    try:
      stamp = local.stat().st_mtime_ns
    except OSError:
      stamp = None
    memo = self.__dict__.setdefault("_att_missing", {})
    sig = (s.mtime, a.get("copied_at"), a.get("fetched"), a["point"], stamp)
    hit = memo.get(a["id"])
    if hit and hit[0] == sig:
      return hit[1]
    values, off = attempt_values(a), self.attempt_off(s, a)
    out = []
    for o in s.outputs:
      if o["name"] in off or (o.get("step") and o["step"] != values.get("step")) or (o.get("code") and o["code"] != values.get("code", o["code"])):
        continue
      pat = file_pattern(s.output_paths.get(o["name"], o["name"]), values, "")
      if not local.is_dir() or not run_files(local, pat):
        out.append(o["name"])
    memo[a["id"]] = (sig, out)
    return out

  def attempts_missing(self, s: Study, rows=None) -> dict:
    """{attempt: [outputs it misses]} of the study's completed attempts (repeat_states' missing)."""
    rows = rows if rows is not None else self.q("SELECT * FROM attempts WHERE study=? AND state='completed'", (s.name,))
    return {a["id"]: m for a in rows if a["state"] == "completed" and not a.get("copying") and (m := self.attempt_missing(s, a))}

  def attempt_results(self, s: Study, put=lambda src, path: None, which=None) -> list[dict]:
    """The rows of the results of a study of data points: of each repeat its attempt that counts (which: these attempts
    instead, ended ones), as results_of's rows."""
    rows = self.q("SELECT t.*, j.batch AS batch, j.job AS slurm_job, j.nnodes AS job_nnodes FROM attempts t LEFT JOIN jobs j ON j.id = t.job "
                  "WHERE t.study=? ORDER BY t.target, t.slug, t.id", (s.name,))
    rs = self.repeat_states(s, rows=rows, missing=self.attempts_missing(s, rows))
    slot_of = {x["attempt"]: (k, x) for k, o in rs["points"].items() for x in o["slots"] if x["attempt"]}
    want = set(which) if which is not None else set(slot_of)
    vers, kinds = self.version_numbers(s), self.batch_kinds(s)
    whole = [col_of(e) for e in s.extract if e.get("how") == "file"]
    builds, out = {}, []
    for a in rows:
      if a["id"] not in want or a["state"] not in ATT_FINAL:
        continue
      k, x = slot_of.get(a["id"], (None, None))
      rep = x["rep"] if x else a["rep"]
      warm = x["warm"] if x else bool(a["warm"])
      if not s.run_in(a["target"], a["slug"], rep):
        continue
      local, values = self.attempt_local(s, a), attempt_values(a)
      metrics = json.loads(a["metrics"] or "{}")
      under = f"files/{run_dir_name(a['target'])}/{a['slug']}/{a['id']}"

      def kept(rels):
        paths = []
        for rel in rels if isinstance(rels, list) else [rels]:
          paths.append(f"{under}/{rel}")
          put(local / rel, paths[-1])
        return paths if isinstance(rels, list) else paths[0]
      ex_file = {col_of(e): e.get("file") or "stdout" for e in s.extract if e.get("code") in (None, values.get("code")) and e.get("step") in (None, values.get("step"))}
      for name in whole:
        if name in metrics and name in ex_file:
          metrics[name] = kept(metrics[name])
      if local.is_dir():
        for name in s.keep:
          rels = [str(f.relative_to(local)) for f in run_files(local, file_pattern(s.output_paths.get(name, name), values, ""))]
          if rels:
            metrics[name] = kept(rels[0] if len(rels) == 1 else rels)
      if s.derive_cols:
        metrics.update(derive_values(s.derive_cols, row_env(values, metrics, dict(a, rep=rep)))[0])
      b = builds.get(a["build"])
      if a["build"] and b is None:
        b = builds[a["build"]] = (self.q("SELECT * FROM builds WHERE id=?", (a["build"],)) or [{}])[0]
      b = b or {}
      at = a["started"] or a["finished"]
      e = rs["attempts"].get(a["id"]) or {}
      out.append({"target": a["target"], "slug": a["slug"], "values": values, "rep": rep, "ran_rep": a["rep"], "warm": warm, "state": a["state"],
                  "profiled": ran_profiled(s, a, self.blob_get), "build": a["build"], "commit": b.get("sha"),
                  "fingerprint": hashlib.sha1(b["fingerprint"].encode()).hexdigest()[:12] if b.get("fingerprint") else None,
                  "job": a["slurm_job"], "nnodes": a["job_nnodes"], "elapsed": a["elapsed"], "node_hours": a["node_hours"], "metrics": metrics,
                  "run": a["id"], "batch": a["batch"], "submitted_as": kinds.get(a["batch"]), "version": vers.get(a["settings"]),
                  "at": at and time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)), "current": e.get("current"), "point_key": k[1] if k else a["pkey"]})
    return out

  def write_attempt_results(self, s: Study) -> bool:
    """results.csv (and summary.csv, files/) of a study of data points."""
    keep = set()

    def put(src: Path, path: str):
      keep.add(s.results_dir / path)
      self.keep_file(s, src, s.results_dir / path)
    out = self.attempt_results(s, put)
    files = s.results_dir / "files"
    if files.is_dir():
      for p in sorted(files.rglob("*"), key=lambda p: -len(p.parts)):
        try:
          if p.is_file() and p not in keep and (s.runs_dir / p.relative_to(files)).exists():  # (a file whose attempt's is gone here: stays)
            p.unlink()
          elif p.is_dir() and not any(p.iterdir()):
            p.rmdir()
        except FileNotFoundError:
          pass
    summary = s.results_dir / "summary.csv"
    if s.combine:
      write_if_changed(summary, summary_csv(s, out, s.combine))
    elif summary.exists():
      summary.unlink()
    return write_if_changed(s.results, results_csv(s, out))

  def fetch_attempts(self, name, ids) -> int:
    """Fetch: the files of these attempts copied back again (those whose job ended), on the machine's thread. How many."""
    s = self.study(name)
    rows = self.q(f"SELECT t.id, t.target FROM attempts t LEFT JOIN jobs j ON j.id = t.job WHERE t.study=? AND t.id IN ({','.join('?' * len(ids))}) "
                  "AND t.dir IS NOT NULL AND (j.state IS NULL OR j.state NOT IN ('queued', 'running', 'waiting', 'submitting'))", (s.name, *ids)) if ids else []
    now = time.time()
    for r in rows:
      self.x("UPDATE attempts SET copying=? WHERE id=?", (now, r["id"]))
    by = {}
    for r in rows:
      by.setdefault(base_of(r["target"]), []).append(r["id"])
    for m, xs in by.items():
      self.copy_attempts_apart(m, xs)
    return len(rows)
