"""Post-processing: previews of what extract picks, saving extract and plots."""

from __future__ import annotations
import contextlib
import csv
import io
import itertools
import json
import os
import re
import shlex
import tomllib
from pathlib import Path

from ..studies import (by_names, by_rows, check_by_names, csv_facts, pins_dropped, plots_fixed, plots_freed, point_rows, csv_cells, csv_columns, BIG_FILE, glob_re, path_matches,
                       pick_files, regex_group, run_name, run_selected, check_derive, check_columns, derive_from_form,
                       derive_values, file_pattern, listing_cache, row_env, run_files, summary_csv, FINAL, check_extract, run_path,
                       extract_from_form, extract_metrics, point_dir_of, post_into, study_toml)
from ..studies.by import BY_RESERVED
from ..studies.values import point_values
from .helpers import run_limited
from .select import current_of
from .states import run_order
EVERY = 20000  # (the most runs, and rows of them, of a study the tab Plot gets; more: said there, the first of them)
ROWS = 1000  # (the most rows of the runs tried in Post-process: a run with a result for each Nf has several)


class PostProcessing:
  """Yard: post-processing previews; saving extract and plots."""

  @staticmethod
  def preview_pick(rows, run_id=None, code=None, step=None):
    """The row of the runs whose file the preview shows: of the run asked for (run_id: ID, or ID.SUB a point of a run
    of several: that one), else the first copied back; a point of code and step (the value being written: its file is
    that code's, that step script's) before the others."""
    rid, _, sub = str(run_id if run_id is not None else "").partition(".")
    mine = [r for r in rows if rid.isdigit() and r["id"] == int(rid)] or [r for r in rows if Path(r["local"]).is_dir()]
    fits = lambda r: all(not x or point_values(r).get(k, x) == x for k, x in (("code", code), ("step", step)))  # noqa: E731
    return next((r for r in mine if sub.isdigit() and r.get("sub") == int(sub)), None) or next(
      (r for r in mine if fits(r)), None) or next(iter(mine), None)

  def process_preview(self, name, post, run_id=None, file=None, every=False, rel=None, heads=None,
                      target=None, reps=None, code=None, outdated=False, data=None, sets=None, step=None) -> dict:
    """The study's post-processing as on the page (post: extract, derive, combine), tried on its finished runs' copied-
    back files (the first 200): {runs: [{id, target, slug, rep (its place among
    those of its point that count; None: it does not), ran_rep, state, batch, submitted_as, current, values, metrics, derived, problems, in: it is one
    of the results (of data), off: it is not to count (dont_count)}], total, shown: how many of these are in runs, file: the file of a run, with where each text pattern matches, summary, axes,
    columns: {each file of heads (those CSV values read): {rel, run, cols: [[name, first value]]}}}. A run whose values have a
    result for each Nf (by): a row each, one after another, with by: {Nf: its value} (among its values too), nth: which of them,
    fewer (by_rows); by: these names (in axes too), csv: [{name, code, step, run, rel, csv_facts of the value's file}]. every:
    all the runs (up to EVERY), no file (tab Plot). In a process of its own, stopped after a while (a pattern that takes
    too long). target: those of one target only (targets: the finished runs of each).
    outdated: those not as they would run now too, and those of a Try or Run that is not to count (default: only those
    that are, and those of them a selection of sets takes; each run's why: outdated, aside). data: the runs of this selection instead (selection; current: also those
    that only their own tick leaves out, to tick them again); in the answer data: {data, name, said}. sets: the selections
    the plots name (one not there: current, said), each with the runs it takes: {as named: {data, name, said, runs: {id: [its points]}}}. reps
    (a study with warm-up repeats): "repeats" (default: without the warm-up ones, as summary.csv), "warmup" (those
    only) or "both"; the summary of the page combines those."""
    s = self.study(name)
    targets = {}
    extract = check_extract(extract_from_form(post.get("extract") or []), "values taken", s.output_paths)
    derive = check_derive(derive_from_form(post.get("derive") or []), "derived columns")
    check_columns(extract, derive, s.codes, "Post-process")
    check_by_names(extract, derive, {*s.value_names(), *s.computed}, "Post-process")
    by_all = list(dict.fromkeys(n for e in extract for n in by_names(e)))
    combine = str(post.get("combine") or "")
    only = str(post.get("only") or "").split()
    stub = type("Post", (), {"extract": extract, "derive_cols": derive, "warmup": s.warmup, "output_paths": s.output_paths, "hook": s.hook,
                             "axis_names": s.axis_names, "extract_stale": s.stale_extract(extract)})()
    name_of = str(file or "stdout")
    rows, states = self.rows_states(s)  # (of a study of data points: its attempts)
    rows = [r for r in rows if r["state"] in FINAL]
    ended = rows  # (of runs, not a row per point: the data points Current leaves out)
    picked = self.selection(s, data) if data else None
    shown = self.choose(s, picked["sel"], rows, states, off=True) if picked else {}
    taken = self.choose(s, picked["sel"], rows, states) if picked else {}
    kinds, sets = self.batch_kinds(s), {k: self.selection(s, k, fall=True) for k in dict.fromkeys(map(str, sets or []))}
    for x in sets.values():
      x["runs"] = {str(i): sorted(ps) for i, ps in self.choose(s, x.pop("sel"), rows, states).items()}

    def row_of(r, x):  # (why it is not one of the results, whatever its tick: not as it would run now; of a Try or Run that does not count)
      e = states[r["id"]]
      p = e["points"].get(x.get("point_slug") or r["slug"]) or next(iter(e["points"].values()))
      why = e["why"] or ([f"{x['point_slug']} is no longer one of the study's points"] if x.get("point_slug") and p["key"] is None else [])
      return dict(x, local=str(self.local_run_dir(s, r)), outdated=why, accepted=e["accepted"], aside=p["aside"],
                  place=p["rep"], warm=p["warm"], off=p["off"], use=p["use"], current=current_of(e, p))
    rows = [row_of(r, x) for r in sorted(rows, key=lambda r: (r["target"], r["slug"], run_order(r)))
            for x in point_rows(self.row_now(r, states[r["id"]]))]  # (a run of several points: a row per point)
    n_old, warm_any = len({r["id"] for r in rows if r["outdated"] or r["aside"]}), any(r["warm"] for r in rows)  # (runs: not a row per point)
    at = lambda of, r: (r.get("point_slug") or r["slug"]) in of.get(r["id"], ())  # noqa: E731
    if picked:
      rows = [dict(r, use=at(taken, r)) for r in rows if at(shown, r)]
    elif not outdated:  # (those a plot's data takes stay: sets)
      wanted = {(i, p) for x in sets.values() for i, ps in x["runs"].items() for p in ps}
      rows = [r for r in rows if not r["outdated"] and not r["aside"] or (str(r["id"]), r.get("point_slug") or r["slug"]) in wanted]
    if reps in ("warmup", "both") and any(r["warm"] for r in rows):  # (the warm-up runs too, or only: combined like the others)
      rows = [r for r in rows if reps == "both" or r["warm"]]
    elif not every:
      rows = [r for r in rows if not r["warm"]]
    for r in rows:
      targets[r["target"]] = targets.get(r["target"], 0) + 1
    if target in targets:
      rows = [r for r in rows if r["target"] == target]
    left = self.left_out([r for r in ended if target not in targets or r["target"] == target], states)
    total, rows = len(rows), rows[:EVERY if every else 200]
    pick = None if every else self.preview_pick(rows, run_id, code or next(
      (e.get("code") for e in extract if (e.get("file") or "stdout") == name_of and e.get("code")), None), step or next(
      (e.get("step") for e in extract if (e.get("file") or "stdout") == name_of and e.get("step")), None))

    shas, vers = {}, self.history_ids("studies", s.name)["ids"]

    def commit_of(r):  # (the commit its build is of; of a run of several builds: CODE:SHA of each)
      ids = [(c, b) for c, b in json.loads(r.get("builds") or "{}").items() if b] or ([("", r["build"])] if r.get("build") else [])
      for _, b in ids:
        if b not in shas:
          shas[b] = (self.q("SELECT sha FROM builds WHERE id=?", (b,)) or [{"sha": None}])[0]["sha"]
      return " ".join((f"{c}:" if len(ids) > 1 else "") + shas[b][:10] for c, b in ids if shas[b]) or None
    rows = [dict(r, commit=commit_of(r), version=vers.get(str(r.get("settings"))) if r.get("settings") is not None else None) for r in rows]

    values_of = lambda r: {**point_values(r), **json.loads(r.get("computed") or "{}")}  # noqa: E731  (and the computed values)

    def text_of(e, head):  # (the file a CSV value reads: of the run shown if it is of its code, step script, and has it; else of the first such)
      fits = lambda r: Path(r["local"]).is_dir() and all(not e.get(k) or point_values(r).get(k, e[k]) == e[k] for k in ("code", "step"))  # noqa: E731
      for r in itertools.islice(filter(fits, [pick, *(r for r in rows if r is not pick)]), 40):
        local, name = Path(r["local"]), str(e.get("file") or "stdout")
        found = run_files(local, file_pattern(s.output_paths.get(name, name), values_of(r), point_dir_of(r)))
        for f in (pick_files(found, e.get("files", "all")) or found)[:1]:
          with contextlib.suppress(OSError), open(f, errors="replace") as fh:
            text = fh.read(head)
            return r, str(f.relative_to(local)), text if len(text) < head else text.rpartition("\n")[0]  # (its last line whole)
      return None

    def work():
      out, shown_runs = [], 0
      for r in rows:
        if len(out) >= (EVERY if every else ROWS):
          break
        shown_runs += 1
        values, local = values_of(r), Path(r["local"])
        taken, problems = extract_metrics(stub, local, values, point_dir_of(r)) if local.is_dir() else ({}, ["its files are not copied back"])
        mine = [x for x in derive if all(not x.get(k) or values.get(k, x[k]) == x[k] for k in ("code", "step"))]
        for nth, (by, metrics, fewer) in enumerate(by_rows(taken, mine)):  # (a result for each Nf: a row each)
          out.append(row_shown(r, {**values, **by}, metrics, problems, {"by": by, "nth": nth, "fewer": fewer} if by else {}))
      return out, shown_runs

    def row_shown(r, values, metrics, problems, by):
      rep = r["place"] or r["rep"]  # (one that does not count: as submitted)
      derived, more = derive_values(derive, row_env(values, metrics, dict(r, rep=rep)))
      ps = r.get("point_slug") or r["slug"]  # (a point of a run of several: its own; the run's in run_slug)
      return {"id": r["id"], "target": r["target"], "slug": ps, "rep": r["place"], "ran_rep": r["rep"], "state": r["state"], "warm": r["warm"],
                  "batch": r["batch"], "submitted_as": kinds.get(r["batch"]), "current": r["current"],
                  "outdated": r["outdated"], "accepted": r["accepted"], "aside": r["aside"], "commit": r["commit"], "version": r["version"],
                  "values": values, "metrics": metrics, "derived": derived, "problems": problems + more,
                  "elapsed": r["elapsed"], "node_hours": r["node_hours"], "nnodes": r["nnodes"], "name": run_name(r["target"], ps, rep), "off": r["off"],
                  **({"run_slug": r["slug"], "sub": r["sub"]} if r.get("point_slug") else {}), **by,
                  "in": (r["use"] if picked else not r["off"] and (r["use"] or bool(r["outdated"] or r["aside"]))) and run_selected(only, r["target"], ps, rep)}

    def tried():
      out, shown_runs = work()
      shown = None
      if pick:
        local, values = Path(pick["local"]), {**point_values(pick), **json.loads(pick.get("computed") or "{}")}
        pat = file_pattern(s.output_paths.get(name_of, name_of), values, point_dir_of(pick))
        found = run_files(local, pat)
        shown = {"run": pick["id"], "sub": pick.get("sub"), "name": name_of, "pattern": pat, "files": [str(f.relative_to(local)) for f in found][:200]}
        if found:  # (the one asked for; else the one the first value of the file reads, or the first)
          ex1 = next((e for e in extract if (e.get("file") or "stdout") == name_of), {})
          f0 = next((f for f in found if str(f.relative_to(local)) == rel), None) or (pick_files(found, ex1.get("files", "all")) or found)[0]
          shown["used"] = [str(f.relative_to(local)) for f in pick_files(found, ex1.get("files", "all"))] if ex1 else []
          with open(f0, errors="replace") as fh:  # (what is shown of it, no more: it can be some GB; longer: its size)
            text = fh.read(300000)
            size = max(os.fstat(fh.fileno()).st_size, len(text) + 1) if fh.read(1) else len(text)
          shown.update(rel=str(f0.relative_to(local)), size=size, text=text, spans=[], reads={})
          for e in extract:
            if (e.get("file") or "stdout") != name_of:
              continue
            mine = pick_files(found, e.get("files", "all"))
            shown["reads"][e["name"]] = [str(f.relative_to(local)) for f in mine]
            reads = f0 in mine  # (a file of the pattern it does not read: all faint)
            if e.get("how") == "csv":  # (its column: the header cell, and each value; those used)
              keys = []
              hspan, cells = csv_cells(e, shown["text"], values, keys)
              mt, each = e.get("match", "last"), {}
              for k, key in enumerate(keys):  # (with a result for each Nf: the first, last … of each)
                each.setdefault(key, []).append(k)
              used = {k for ks in each.values() for k in ({"first": ks[:1], "last": ks[-1:]}.get(mt, ks) if not isinstance(mt, int) else ks[mt:mt + 1])}
              used = used if reads else set()
              if hspan:
                shown["spans"].append({"name": e["name"], "s": hspan[0], "e": hspan[1], "used": False, "g": None, "head": True})
              for k, (a, b) in enumerate(cells[:5000]):  # (the column faint, the value(s) taken strong)
                shown["spans"].append({"name": e["name"], "s": a, "e": b, "used": k in used, "g": [a, b] if k in used else None})
              continue
            if e.get("how", "regex") != "regex":
              continue
            rx = re.compile(e["regex"], re.M)
            g = regex_group(e, rx)
            ms = [m for m in itertools.islice(rx.finditer(shown["text"]), 500) if m.group(g) is not None]
            mt = e.get("match", "last")
            used = {mt} if isinstance(mt, int) else {"first": {0}, "last": {len(ms) - 1}}.get(mt, set(range(len(ms))))
            used = used if reads else set()
            for i, m in enumerate(ms):
              shown["spans"].append({"name": e["name"], "s": m.start(), "e": m.end(), "used": i in used,
                                     "g": list(m.span(g)) if g else None})
      columns = {}
      for h in (heads or [])[:20] if pick else []:  # (the columns a CSV value can read: of the file it reads)
        got = text_of(next((e for e in extract if e.get("how") == "csv" and (e.get("file") or "stdout") == str(h)), {"file": str(h)}), 65536)
        if got:
          columns[str(h)] = {"rel": got[1], "run": got[0]["id"], "cols": csv_columns(got[2])[:500]}
      facts = []
      for e in [e for e in extract if e.get("how") == "csv"][:50] if pick else []:  # (what its rows could be a result for each of)
        got = text_of(e, 300000)
        have = got and csv_facts(e, got[2], values_of(got[0]), {*values_of(got[0]), *BY_RESERVED})
        if have:
          facts.append({"name": e["name"], "code": e.get("code") or "", "step": e.get("step") or "", "run": got[0]["id"], "rel": got[1], **have})
      summary = None
      if combine and out and not every:
        summary = list(csv.reader(io.StringIO(summary_csv(stub, [dict(x, metrics={**x["metrics"], **x["derived"]}, warm=False) for x in out if x["in"]], combine))))
      return {"runs": out, "total": total, "shown": shown_runs, "file": shown, "summary": summary, "axes": [*s.axis_names(), *by_all], "by": by_all, "csv": facts,
              "warmup": s.warmup or int(warm_any),
              "outdated": n_old, "left": left, "sets": sets, "data": picked and {k: picked[k] for k in ("data", "name", "said")},
              "same_file": [{k: x[k] for k in ("name", "code", "pattern", "why")} for x in s.same_file_values(extract)],
              "columns": columns, "targets": targets, "target": target if target in targets else None}

    def listed():
      with listing_cache():  # (each run's directory once, not for every point and value of it)
        return tried()
    return run_limited(listed, 6 + len(rows) / 500)  # (each run's files read: some more time for many; 5000 runs about 2 s)

  def output_matches(self, name, outputs, remote=False, run_id=None) -> dict:
    """What the output files' paths (as typed: [{name, path}]) match in a run of the study (run_id; default: the last
    finished; of a study of data points: an attempt): in its files copied back, or (remote) in its directory on the machine (what a path copies back once it
    is saved; a running run's too). {run: {id, name, state}, runs: those that can be picked (the last 200), where,
    matches: {name: [{name, size}]}, errors: {name: why}, big: the size warned about}."""
    s = self.study(name)
    states = ("completed", "failed", "timeout", "cancelled") + (("running",) if remote else ())
    if s.data_points:  # (its attempts, as runs)
      rows, places = self.att_as_runs(s)
      rows = sorted((r for r in rows if r["state"] in states), key=lambda r: (-(r["finished"] or r["started"] or 0), -r["id"]))[:200]
    else:
      rows = [r for r in self.q(f"SELECT * FROM runs WHERE study=? AND state IN ({','.join('?' * len(states))}) "
                                "ORDER BY COALESCE(finished, started, 0) DESC, id DESC LIMIT 200", (s.name, *states))]
    rows = [r for r in rows if remote and r["run_dir"] and not r["dir_gone"] or not remote and self.local_run_dir(s, r).is_dir()]
    if not s.data_points:
      places = self.run_states(s) if rows else {}
    nm = lambda r: (run_name(r["target"], r["slug"], places[r["id"]]["rep"]) if places[r["id"]]["rep"]  # noqa: E731
                    else f"{r['target']}/{r['slug']}/#{r['id']}")
    out = {"run": None, "runs": [{"id": r["id"], "name": nm(r), "state": r["state"]} for r in rows],
           "where": "on the machine" if remote else "copied back", "matches": {}, "errors": {}, "big": BIG_FILE}
    if not rows:
      return out
    r = next((x for x in rows if run_id is not None and str(x["id"]) == str(run_id)), rows[0])
    out["run"] = {"id": r["id"], "name": nm(r), "state": r["state"], "last": r is rows[0]}
    lists = {}

    def have_of(r):  # (its files: on the machine, or copied back; each run's once)
      if r["id"] in lists:
        return lists[r["id"]]
      if remote:
        text = self.machine(r["target"]).sh(f"cd {shlex.quote(r['run_dir'])} 2>/dev/null && find . -type f -printf '%s\\t%P\\n' 2>/dev/null | head -20000; true",
                                            timeout=60).decode("utf-8", "replace")
        have = [(n, int(z)) for z, _, n in (ln.partition("\t") for ln in text.splitlines()) if z.isdigit() and n]
      else:
        local = self.local_run_dir(s, r)
        have = [(f.relative_to(local).as_posix(), f.stat().st_size) for f in local.rglob("*") if f.is_file()]
      return lists.setdefault(r["id"], have)
    for o in outputs or []:
      n, path = str(o.get("name") or "").strip() or str(o.get("path") or "").strip(), str(o.get("path") or "").strip()
      if not path:
        continue
      at = r
      try:
        path = run_path(path, "the path")
        w = s.make_when(o["when"]) if str(o.get("when") or "").strip() else s.whens.get(n) if "when" not in o else None
        if w is not None:  # (a condition: looked for in the run picked if it fits it, else in the newest that does)
          fits = lambda x: any(v is not False for v in self.expected(s, self.row_now(x, places.get(x["id"])), w).values())  # noqa: E731
          at = r if fits(r) else next((x for x in rows if x is not r and fits(x)), None)
          if at is None:
            out["errors"][n] = f"no run of these fits its condition ({w.text})"
            continue
          if at is not r:
            out.setdefault("in", {})[n] = {"id": at["id"], "name": nm(at)}
        rx = glob_re(file_pattern(path, {**point_values(at), **json.loads(at.get("computed") or "{}")}, point_dir_of(at)))
      except ValueError as e:
        out["errors"][n] = str(e)
        continue
      out["matches"][n] = sorted(({"name": f, "size": z} for f, z in have_of(at) if path_matches(rx, f, path)),
                                 key=lambda x: x["name"])[:500]
    return out

  def captured_files(self, name) -> dict:
    """The files each output file's path captured in the study's finished runs (copied back): {files: {output: [{name,
    runs: in how many}]}, runs: how many runs (attempts) were looked at}. For Post-process: a value is read from one of them."""
    s = self.study(name)
    if s.data_points:  # (its attempts, as runs)
      rows = sorted((r for r in self.att_as_runs(s)[0] if r["state"] in FINAL), key=lambda r: (-(r["queued"] or 0), -r["id"]))[:1000]
    else:
      rows = self.q(f"SELECT * FROM runs WHERE study=? AND state IN ({','.join('?' * len(FINAL))}) ORDER BY COALESCE(queued, 0) DESC, id DESC LIMIT 1000",
                    (s.name, *FINAL))
    seen = {o["name"]: {} for o in s.outputs}
    n = 0
    for r in rows:
      self.saw_dirs(local := self.local_run_dir(s, r))
      if not local.is_dir():
        continue
      n += 1
      values = {**point_values(r), **json.loads(r.get("computed") or "{}")}
      have = [f.relative_to(local).as_posix() for f in local.rglob("*") if f.is_file()]
      for o in s.outputs:
        pat = file_pattern(o["path"], values, point_dir_of(r))
        rx = glob_re(pat)
        for f in have:
          if path_matches(rx, f, pat):
            seen[o["name"]][f] = seen[o["name"]].get(f, 0) + 1
    return {"runs": n, "files": {k: [{"name": f, "runs": c} for f, c in sorted(v.items())][:300] for k, v in seen.items()}}

  def dont_count(self, name, runs, off=True) -> int:
    """Runs of the study ([[id, a point of it or None: all of its points]]) not to count any more (no repeats of the
    study, not in its results: Run submits others), or (off False) to count again, also where its Try or Run does not
    (do_count): at once, the results anew. How many changed."""
    s, want = self.study(name), {}
    if s.data_points:  # (its attempts: Count, Don't count)
      return self.count_attempts(name, [x[0] if isinstance(x, (list, tuple)) else x for x in runs or []], off=off)
    for x in runs or []:
      rid, slug = x if isinstance(x, (list, tuple)) and len(x) == 2 else (x, None)
      want.setdefault(int(rid), set()).add(str(slug) if slug else None)
    n, changed = 0, []
    with self.lock:
      rows = {r["id"]: r for r in self.q(f"SELECT r.id, r.slug, r.points, r.dont_count, r.do_count, b.counts FROM runs r LEFT JOIN batches b ON b.id=r.batch "
                                         f"WHERE r.study=? AND r.id IN ({','.join('?' * len(want))})", (s.name, *want))}
      if len(rows) < len(want) or not want:
        raise ValueError(f"{s.name}: no run {', '.join(str(x) for x in sorted(set(want) - set(rows))) or 'named'}")
      for rid, slugs in want.items():
        r = rows[rid]
        mine = [x["slug"] for x in json.loads(r["points"] or "[]")] or [r["slug"]]
        bad = slugs - {None, *mine}
        if bad:
          raise ValueError(f"run {rid}: no point {', '.join(sorted(bad))}")
        these, no, yes = set(mine if None in slugs else slugs), *(points_in(r[k], mine) for k in ("dont_count", "do_count"))
        # (on: set to count by itself where its Try or Run does not)
        no, yes = (no | these, yes - these) if off else (no - these, yes | these if r["counts"] == 0 else yes - these)
        v, w = points_value(no, mine), points_value(yes, mine)
        k = self.x("UPDATE runs SET dont_count=?, do_count=? WHERE id=? AND (dont_count IS NOT ? OR do_count IS NOT ?)", (v, w, rid, v, w))[1]
        n += k
        changed += [rid] if k else []
    if n:
      self.write_results(s)
      self.changed()
      one = len(changed) == 1
      who = f"run {changed[0]}" if one else f"{len(changed)} runs"
      self.event("dont_count" if off else "count", "study", s.name,
                 f"{who} {('does' if one else 'do') + ' not count' if off else ('counts' if one else 'count') + ' again'}",
                 {"runs": changed}, of=self.runs_about(changed, s.code))
    return n

  def form_to_change(self, name) -> dict:
    """The study's form, to change a part of it and save it: not one whose study.toml does not read (its form is empty:
    saving it would lose the rest)."""
    sf = self.study_form(name)
    if sf["toml_error"]:
      raise ValueError(f"{sf['toml_error']}: put it right first (Settings → TOML)")
    return sf["form"]

  def save_post(self, name, post) -> dict:
    """The study's post-processing (values taken, derived columns, repeats combined) saved; the results anew. A value
    that has a result for each Nf now, and whose condition had Nf == 8 before: its plots stay as they were, Nf fixed to 8
    in those that do not use it; one that has none any more: no longer fixed (in the answer plots_fixed: [{plot, fixed: {Nf:
    8, None: no longer}}])."""
    form, new = self.form_to_change(name), extract_from_form(post.get("extract") or [])
    was, plots = form.get("extract") or [], form.get("plots") or []
    kept = [*plots_fixed(plots, pins_dropped(was, new, derive_from_form(post.get("derive") or []))), *plots_freed(plots, {n for e in was for n in by_names(e)} - {n for e in new for n in by_names(e)})]
    form.update(extract=post.get("extract") or [], derive=post.get("derive") or [], combine=str(post.get("combine") or ""),
                only=str(post.get("only") or ""))
    out = self.save_post_part(name, form, "post-process") or self.save_study(name, form, origin="post-process")
    return {**out, "plots_fixed": kept} if kept else out

  def save_post_part(self, name, form, origin) -> dict | None:
    """Of a study of data points: Post-process's and Plot's keys of the form saved into its study.toml as it is (its
    step scripts, jobs and the rest: Settings), checked as a whole; None: a study of runs (save_study, the whole form)."""
    if not self.study(name).data_points:
      return None
    f, _ = self.study_entry(name)
    return self.save_study_raw(name, study_toml(post_into(tomllib.loads(f.read_text()), form)), origin=origin)

  def save_plots(self, name, plots, show_repeats=None) -> dict:
    """The study's plots (tab Plot) saved into its study.toml, with show_repeats if given (the runs the plots, results and
    Post-process use; the results stay as they are)."""
    form = self.form_to_change(name)
    form["plots"] = list(plots or [])
    if show_repeats is not None:
      form["show_repeats"] = show_repeats
    return self.save_post_part(name, form, "plots") or self.save_study(name, form, results=False, origin="plots")


def points_in(v, mine) -> set:
  """The points (slugs) of a run (mine: all of them) a column of it says (dont_count, do_count: 1, or a JSON list)."""
  was = json.loads(str(v)) if v else []
  return set(mine if was == 1 else was) & set(mine)


def points_value(now: set, mine) -> int | str | None:
  """What such a column holds for those points: None, 1 (all), or a JSON list."""
  return None if not now else 1 if len(now) == len(set(mine)) else json.dumps([x for x in mine if x in now])
