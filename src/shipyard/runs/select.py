"""The results of a selection of a study's runs (studies/selection.py: current, latest, all, batches:…, versions:…, with
where …): which runs it takes, their rows as in results.csv, the files kept whole; selections saved under a name."""

from __future__ import annotations
import hashlib
import json
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

from ..hub import NotFound
from ..names import base_of
from ..params import value_text
from ..studies import (CURRENT, FINAL, by_names, by_rows, clean_selection, col_of, derive_values, extract_metrics, file_pattern, is_spec, listing_cache, parse_selection,
                       ph_names, point_dir_of, point_metrics, point_rows, results_csv, row_env, run_dir_name, run_files, selection_text, summary_csv)
from ..studies.values import point_values
from .helpers import ran_profiled
from .states import run_order

if TYPE_CHECKING:
  from ..studies import Study

# what where can name beside the values of the runs: these columns of results.csv; machine: target without its environment, too
WHERE_COLUMNS = ("target", "machine", "repeat", "warmup", "state", "run", "batch", "submitted_as", "version", "at", "current", "attempt", "collect")


def current_of(e, p):
  """What a run (run_states: e) is now, of one of its points (p): one the study has not now is not in the study."""
  return e["current"] and ("not in the study" if p["key"] is None else e["current"])


def number(x) -> float | None:
  """A value, or a text of one, as a number (None: it is none)."""
  try:
    return None if isinstance(x, bool) else float(x)
  except (TypeError, ValueError):
    return None


class Selecting:
  """Yard: the results of a selection of a study's runs."""

  RESULTS_KEPT = 60  # s the results of a selection are kept while nothing of the runs changes (the files here may, by hand)

  def selection(self, s: Study, data=None, fall=False) -> dict:
    """What a selection (its text, {use, …}, or the name of a saved one; none: current) is: {sel, data: its text, name: of
    a saved one, said: [what of it is not there]}. fall (a plot's): one that does not read, or a name not there, is
    current, said; else an error."""
    name, said = None, []
    try:
      if isinstance(data, dict):
        sel = clean_selection(data)
      elif is_spec(data or "") or not str(data or "").strip():
        sel = parse_selection(data)
      else:
        name = " ".join(str(data).split())
        rows = self.q("SELECT spec FROM selections WHERE study=? AND name=?", (s.name, name))
        if not rows:
          raise NotFound(f"{s.name}: no selection saved as {name!r}")
        sel = parse_selection(rows[0]["spec"])
      self.check_where(s, sel)
    except (ValueError, NotFound) as e:
      if not fall:
        raise
      return {"sel": dict(CURRENT), "data": CURRENT["use"], "name": None, "said": [f"{e}: the current runs instead"]}
    if sel["use"] in ("batches", "collects"):
      there = {b["id"] for b in self.q("SELECT id FROM batches WHERE study=?", (s.name,))}
      said += [f"no {'Run' if s.data_points else 'Try or Run'} #{b} (deleted?)" for b in sel[sel["use"]] if b not in there]
    if sel["use"] == "versions":
      ns = self.history_ids("studies", s.name)["ids"].values()
      said += [f"no version {a if a == b else f'{a}-{b}'}" for a, b in sel["versions"] if not any(a <= n <= b for n in ns)]
    return {"sel": sel, "data": selection_text(sel), "name": name, "said": said}

  def check_where(self, s: Study, sel: dict) -> None:
    """A ValueError if where names what no run has: no column, no value of the study nor of its runs."""
    names = set(sel.get("where") or ()) - set(WHERE_COLUMNS) - set(s.all_values()) - set(s.computed)
    for r in self.q(f"SELECT point, computed, {'NULL AS' if s.data_points else ''} points FROM {'attempts' if s.data_points else 'runs'} WHERE study=?", (s.name,)) if names else []:
      for x in point_rows(r):
        names -= {**point_values(x), **json.loads(x["computed"] or "{}")}.keys()
    if names:
      raise ValueError(f"where {', '.join(sorted(names))}: no column of the results, nor a value of the study ({', '.join([*s.all_values(), *WHERE_COLUMNS])})")

  def choose(self, s: Study, sel: dict, rows, states, off=False) -> dict[int, set]:
    """The runs (of rows: ended ones) a selection takes, of a run of several points those of them: {id: {their names}}.
    current: those that count, as results.csv has them (off: also those only their own tick keeps out); the others take
    any run, one that does not count too. where first, then the newest of each point (latest; of attempts (att_as_runs):
    of each repeat)."""
    out, newest, where = {}, {}, sel.get("where")
    vers, kinds = self.version_numbers(s), self.batch_kinds(s)
    ok = lambda r, e, x, p: not where or self.fits(where, self.where_values(s, r, e, x, p, vers, kinds))  # noqa: E731
    in_range = lambda n: n is not None and any(a <= n <= b for a, b in sel["versions"])  # noqa: E731
    takes = {"current": lambda r, e, p: p["use"] or off and p["off"] and p["key"] is not None and not p["aside"] and e["current"] in (None, "yes", "accepted", "files missing"),
             "latest": lambda r, e, p: r["state"] == "completed", "all": lambda r, e, p: True,
             "batches": lambda r, e, p: r["batch"] in sel["batches"], "collects": lambda r, e, p: r["batch"] in sel["collects"], "versions": lambda r, e, p: in_range(vers.get(r["settings"]))}[sel["use"]]
    for r in sorted(rows, key=run_order):
      e = states[r["id"]]
      for x in point_rows(self.row_now(r, e)) if r["state"] in FINAL else []:
        slug = x.get("point_slug") or r["slug"]
        p = e["points"].get(slug) or next(iter(e["points"].values()))
        if takes(r, e, p) and ok(r, e, x, p):
          if sel["use"] == "latest":
            newest[(r["target"], p["key"] or ("gone", slug), *((r["warm"], r["rep"]) if r.get("of_attempt") else ()))] = (r["id"], slug)
          else:
            out.setdefault(r["id"], set()).add(slug)
    for i, slug in newest.values():
      out.setdefault(i, set()).add(slug)
    return out

  def chosen_runs(self, s: Study, sel: dict) -> dict[int, set]:
    """choose of the study's runs (attempts) as they are now."""
    return self.choose(s, sel, *self.rows_states(s))

  def version_numbers(self, s: Study) -> dict:
    """{id of a version of the study: its number}."""
    return {int(i): n for i, n in self.history_ids("studies", s.name)["ids"].items()}

  def batch_kinds(self, s: Study) -> dict:
    return {b["id"]: b["kind"] for b in self.q("SELECT id, kind FROM batches WHERE study=?", (s.name,))}

  @staticmethod
  def run_columns(r, e, p, vers, kinds) -> dict:
    """Which run a row of the results is (RUN_COLUMNS): of a run (row; e: run_states of it) the point p."""
    at = r["queued"] or r["submitted"] or r["finished"]
    return {"run": r["id"], "batch": r["batch"], "submitted_as": kinds.get(r["batch"]), "version": vers.get(r["settings"]),
            "at": at and time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)), "current": current_of(e, p),
            **({"attempt": r["id"], "collect": r["batch"]} if r.get("of_attempt") else {})}  # (of an attempt: its names; batch=, run= read too)

  def where_values(self, s: Study, r, e, x, p, vers, kinds) -> dict:
    """What where reads of a row of the results (x: point_rows): its columns, then the values of the point, which win."""
    return {**self.run_columns(r, e, p, vers, kinds), "target": r["target"], "machine": r["target"], "repeat": p["rep"] or r["rep"], "warmup": "yes" if p["warm"] else "no",
            "state": r["state"], **point_values(x), **json.loads(x.get("computed") or "{}"), "_machine": r["target"]}

  def fits(self, where: dict, have: dict) -> bool:
    """Whether a row (where_values) has one of the values of each name: as text, or as a number; a machine or target by its id
    or title; the day or hour of at (2026-12-16); #12 and v3 of batch and version."""
    same = lambda v, w: value_text(v) == w or number(v) is not None and number(v) == number(w)  # noqa: E731

    def one(k, w):
      v = have.get(k)
      if v is None or v == "":
        return w == ""
      if k in ("machine", "target") and v == have["_machine"]:  # (not a value of the study of that name)
        t = self.config().find_target(w) or w
        return t == v or k == "machine" and t == base_of(v)
      if k == "at":
        return w != "" and str(v).startswith(w)
      w = w[1:] if k in ("batch", "run", "version", "attempt", "collect") and re.fullmatch(r"[#v]\d+", w) else w
      if isinstance(v, (list, tuple)):  # (4x8: each of its parts)
        return value_text(v) == w or len(v) == len(ws := w.split("x")) and all(same(a, b) for a, b in zip(v, ws))
      return same(v, w)
    return all(any(one(k, w) for w in ws) for k, ws in where.items())

  def results_of(self, s: Study, sel: dict, put=lambda src, path: None, again=False, anew=False) -> list[dict]:
    """The rows of the results (results.csv's) of a selection, by target, point and order (one of a run whose values
    have a result for each Nf: one per Nf); the runs the study's only leaves out are not among them. put(src, path): called with each file kept whole, path: its place in the results
    folder (files/TARGET/POINT/ID/…). again: the values taken anew from the runs' files copied back, and kept with the
    runs; anew: taken anew, the runs' left as they are (those of before have what the study took then). Each run's directory
    is listed once."""
    with listing_cache():
      return self._results_of(s, sel, put, again, anew)

  def _results_of(self, s: Study, sel, put, again, anew) -> list[dict]:
    rows, states = self.rows_states(s)
    chosen, vers, kinds = self.choose(s, sel, rows, states), self.version_numbers(s), self.batch_kinds(s)
    rows = [self.row_now(r, states[r["id"]]) for r in sorted(rows, key=lambda r: (r["target"], r["slug"], run_order(r))) if r["id"] in chosen]
    whole = [col_of(e) for e in s.extract if e.get("how") == "file"]
    builds = {}
    out, expanded = [], []
    for r in rows:  # (a run of several points: a row per point)
      if (again or anew) and r["points"] and self.local_run_dir(s, r).is_dir():
        pts = point_metrics(s, self.local_run_dir(s, r), r, self.not_expected(s, r))
        if again:
          ran = json.loads(self.one("SELECT points FROM runs WHERE id=?", (r["id"],))["points"])
          new = [{**x, "metrics": y["metrics"], "problems": y["problems"]} for x, y in zip(ran, pts)]  # (its values: as it ran)
          if new != ran:
            self.x("UPDATE runs SET points=? WHERE id=?", (json.dumps(new), r["id"]))
        r = {**r, "points": json.dumps(pts)}
      expanded += point_rows(r)
    for r in expanded:
      ps = r.get("point_slug") or r["slug"]
      e = states[r["id"]]
      now = e["points"].get(ps) or next(iter(e["points"].values()))
      rep = now["rep"] or r["rep"]  # (its place among those that count; a run that does not, a failed one: as submitted)
      if ps not in chosen[r["id"]] or not s.run_in(r["target"], ps, rep):  # (the runs selected: Post-process)
        continue
      local = self.local_run_dir(s, r)
      metrics = json.loads(r["metrics"] or "{}")
      values = {**point_values(r), **json.loads(r.get("computed") or "{}")}
      if (again or anew) and local.is_dir() and not r.get("point_slug"):
        off = self.attempt_off(s, r) if r.get("of_attempt") else self.not_expected(s, r).get(r["slug"], ())
        metrics, problems = extract_metrics(s, local, values if r.get("of_attempt") else point_values(r), off=off)
        problems = [x for x in json.loads(r["problems"] or "[]") if x.startswith("collect: ")] + problems  # (of its copy: still so)
        if again and (json.dumps(metrics) != (r["metrics"] or "{}") or json.dumps(problems) != (r["problems"] or "[]")):
          self.x(f"UPDATE {'attempts' if r.get('of_attempt') else 'runs'} SET metrics=?, problems=? WHERE id=?", (json.dumps(metrics), json.dumps(problems), r["id"]))
      under_point = f"files/{run_dir_name(r['target'])}/{ps}/{r['id']}"
      under_run = f"files/{run_dir_name(r['target'])}/{r['slug']}/{r['id']}"  # (a file all the points of a run share: once)
      rc = point_values(r).get("code")
      rst = point_values(r).get("step")
      ex_file = {col_of(x): x.get("file") or "stdout" for x in s.extract if x.get("code") in (None, rc) and x.get("step") in (None, rst)}
      dep = s.one_run_dep | ({"code", "variant"} if r.get("point_slug") and s.groups else set()) | ({"point_dir"} if r.get("point_slug") else set())  # (a run of several builds: each its code, variant)
      under = lambda name: under_point if ph_names(s.output_paths.get(name, name)) & dep else under_run  # noqa: E731

      def kept(name, rels):  # (a path in the run's directory, or a list: their place in the results folder; in the point's, if it is its)
        mine = under(name)
        pre = f"{r.get('point_slug')}/" if r.get("point_slug") and mine == under_point else None
        paths = []
        for rel in rels if isinstance(rels, list) else [rels]:
          paths.append(f"{mine}/{rel.removeprefix(pre) if pre else rel}")
          put(local / rel, paths[-1])
        return paths if isinstance(rels, list) else paths[0]
      for name in whole:
        if name in metrics and name in ex_file:
          metrics[name] = kept(ex_file[name], metrics[name])
      if local.is_dir():  # (the files kept: their column has their path in the folder)
        for name in s.keep:
          rels = [str(f.relative_to(local)) for f in run_files(local, file_pattern(s.output_paths.get(name, name), values, point_dir_of(r)))]
          if rels:
            metrics[name] = kept(name, rels[0] if len(rels) == 1 else rels)
      b = builds.get(r["build"])
      if r["build"] and b is None:
        b = builds[r["build"]] = (self.q("SELECT * FROM builds WHERE id=?", (r["build"],)) or [{}])[0]
      b = b or {}
      row = {"target": r["target"], "slug": ps, "values": values, "rep": rep, "ran_rep": r["rep"],
             "warm": now["warm"], "state": r["state"], "profiled": ran_profiled(s, r, self.blob_get),
             "build": r["build"], "commit": b.get("sha"),
             "fingerprint": hashlib.sha1(b["fingerprint"].encode()).hexdigest()[:12] if b.get("fingerprint") else None,
             "job": r["job"], "nnodes": r["nnodes"], "elapsed": r["elapsed"], "node_hours": r["node_hours"],
             "metrics": metrics, **self.run_columns(r, e, now, vers, kinds)}
      for by, mine, _ in by_rows(metrics):  # (a result for each Nf: a row each, Nf one of its values)
        if s.derive_cols:  # (the derived columns: of the values taken and the run's)
          mine = {**mine, **derive_values(s.derive_cols, row_env({**values, **by}, mine, dict(r, rep=rep)))[0]}
        out.append({**row, "values": {**values, **by}, "metrics": mine} if by else {**row, "metrics": mine})
    return out

  @staticmethod
  def by_of(s: Study) -> list[str]:
    """The columns the study's values taken have a result for each value of: values of its results beside its points'."""
    return list(dict.fromkeys(n for e in s.extract for n in by_names(e)))

  def selection_results(self, name, data=None) -> dict:
    """The results of a selection: {data: it as text, name, said (selection), rows (results_of, the values taken anew), by (by_of), warm:
    how many of them are warm-up runs, csv, summary (the repeats combined; None: the study does not), files: {its place
    in the results folder: the file here}, downloads: which of results.csv, summary.csv and results.zip there are}. Nothing is written. Kept while neither the study nor its runs change."""
    s = self.study(name)
    got = self.selection(s, data)
    rows = self.q(f"SELECT * FROM {'attempts' if s.data_points else 'runs'} WHERE study=?", (s.name,))
    sig = (s.mtime, tuple(t for _, t in getattr(s, "read_mtimes", [])), id(cfg := self.config()), cfg.mtime, hashlib.sha1(repr(rows).encode()).hexdigest(),
           repr(self.q("SELECT id, counts FROM batches WHERE study=?", (s.name,))), json.dumps(self.accepted_changes(s.name), sort_keys=True),
           repr(self.q("SELECT COUNT(*), MAX(id), MAX(finished) FROM builds")), json.dumps(self.pins(s.name), sort_keys=True) if s.commit == "pin" else None)
    memo = self.__dict__.setdefault("_selected", {})
    hit = memo.get((s.name, got["data"]))
    self.good_for(self.RESULTS_KEPT)
    if not hit or hit[0] != sig or time.time() - hit[1] > self.RESULTS_KEPT or self.recording():
      files = {}

      def put(src: Path, path):  # (of a run whose directory here is gone: the one in the results folder)
        f = next((f for f in (src, s.results_dir / path) if f.is_file()), None)
        if f:
          files[path] = f
      for r in rows:
        self.saw_dirs(self.attempt_local(s, r) if s.data_points else self.local_run_dir(s, r))
      out = self.results_of(s, got["sel"], put, anew=True)
      hit = (sig, time.time(), {"rows": out, "by": self.by_of(s), "warm": len({(r["run"], r["slug"]) for r in out if r["warm"]}), "csv": results_csv(s, out),
                                "summary": summary_csv(s, out, s.combine) if s.combine else None, "files": files,
                                "downloads": ["results.csv", *(["summary.csv"] if s.combine else []), *(["results.zip"] if files else [])]})
      for k in [*memo][:max(0, len(memo) - 7)]:  # (the last few)
        memo.pop(k, None)
      memo[(s.name, got["data"])] = hit
    return {**hit[2], **{k: got[k] for k in ("data", "name", "said")}}

  # saved ones (shipyard's state: they name batches, which only it has)
  def selections(self, s: Study) -> list[dict]:
    """The study's saved selections, by name: [{name, data: the selection as text}]."""
    return [{"name": r["name"], "data": r["spec"]} for r in self.q("SELECT name, spec FROM selections WHERE study=? ORDER BY name COLLATE NOCASE, name", (s.name,))]

  def save_selection(self, name, as_name, data) -> list[dict]:
    """A selection (data: as selection reads it) saved under a name, instead of one saved under it before: the study's."""
    s, as_name = self.study(name), " ".join(str(as_name or "").split())
    if not as_name or len(as_name) > 80:
      raise ValueError("a name for the selection, up to 80 characters")
    if is_spec(as_name):
      raise ValueError(f"{as_name}: that is a selection itself: another name")
    spec = self.selection(s, data)["data"]
    self.x("INSERT INTO selections (study, name, spec) VALUES (?, ?, ?) ON CONFLICT (study, name) DO UPDATE SET spec=excluded.spec", (s.name, as_name, spec))
    self.changed()
    return self.selections(s)

  def delete_selection(self, name, as_name) -> list[dict]:
    """A saved selection deleted (the runs stay; a plot that names it takes the current ones, and says so): the study's."""
    s = self.study(name)
    if not self.x("DELETE FROM selections WHERE study=? AND name=?", (s.name, " ".join(str(as_name or "").split())))[1]:
      raise NotFound(f"{s.name}: no selection saved as {as_name!r}")
    self.changed()
    return self.selections(s)

  def selections_follow(self, change, study=None) -> None:
    """The conditions of the saved selections (of a study, or all) as change({NAME: [values]}) has them: after a rename."""
    for r in self.q("SELECT study, name, spec FROM selections" + (" WHERE study=?" if study else ""), (study,) if study else ()):
      sel = parse_selection(r["spec"])
      if sel.get("where") and (new := change(sel["where"])) != sel["where"]:
        self.x("UPDATE selections SET spec=? WHERE study=? AND name=?", (selection_text(clean_selection({**sel, "where": new})), r["study"], r["name"]))
