"""The remote of a code's variant, and what is only local."""

from __future__ import annotations
import json
import time
from collections import defaultdict
from pathlib import Path

from .clones import LOCAL_TTL, build_behind, commits_between, compare_commits, local_look, ls_remote, remote_call, remote_source


class Remotes:
  """Yard: the remotes of the codes."""

  # the remote of a code's variant, and what is only local
  def remote_info(self, code, variant="default", detail=False) -> dict:
    """The clone's side (local_state, cached a few seconds) with the last look at the remote: remote_sha,
    checked, error (and need, missing, login: gh or glab); behind (commits on the remote not in what is built
    from, if the clone has them; else moved), ahead (not on the remote). detail: the commits and files too."""
    cfg = self.config()
    branch, current = self.source_of(code, variant, cfg)
    root = Path(cfg.codes[code]["path"]).expanduser()
    st = self.local_of(str(root), branch, current)
    out = {k: v for k, v in st.items() if k not in ("changed", "untracked")}
    out.update(changed=len(st.get("changed", [])), untracked=len(st.get("untracked", [])),
               builds_changes="all" if current else "tracked" if not branch else "none")
    if st.get("remote") and st.get("ref"):
      rows = [x for x in self.q("SELECT * FROM remote_checks") if (x["path"], x["remote"], x["ref"]) == (str(root), st["remote"], st["ref"])]
      if rows:
        r = json.loads(rows[0]["data"])
        out.update(checked=rows[0]["at"], remote_sha=r.get("sha"), absent=bool(not r.get("error") and not r.get("sha")),
                   **{k: r[k] for k in ("error", "need", "missing", "login", "via", "host") if k in r})
    tip, rs = st.get("tip"), out.get("remote_sha")
    if tip and rs:
      cmp_ = self.comparison("compared", (str(root), tip, rs))
      out["in_clone"] = cmp_["in_clone"]
      if cmp_["in_clone"]:
        out["behind"] = cmp_["behind"]
        if st.get("local"):
          out["ahead"] = cmp_["ahead"]  # (against the remote as it is now)
      elif cmp_["in_clone"] is not None:  # (None: being looked at)
        out["moved"] = rs != tip
    if detail:
      if tip and rs and out.get("in_clone") and out.get("behind"):
        out["on_remote"] = commits_between(root, tip, rs)
      base = rs if out.get("in_clone") else st.get("tracking_sha")
      if st.get("local") and tip and out.get("ahead"):
        out["not_pushed"] = commits_between(root, base, tip) if base else commits_between(root, None, tip, n=out["ahead"])
      out["changed_files"], out["untracked_files"] = st.get("changed", [])[:40], st.get("untracked", [])[:40]
    return out

  def comparison(self, kind, key) -> dict:
    """What git says of two commits of a clone (compared: compare_commits, behind: build_behind): once, if it has both."""
    if self.recording():
      return self.clone_look(kind, key)
    if (kind, key) in self.compared:
      return self.compared[(kind, key)]
    out = (compare_commits if kind == "compared" else build_behind)(*key)
    if out["in_clone"]:
      self.compared[(kind, key)] = out
    return out

  def local_of(self, path: str, branch, current) -> dict:
    """local_state of a clone, kept a few seconds; for an answer of the page that is kept the last look there is (looks.py)."""
    key = (path, branch, current)
    if self.recording():
      return self.clone_look("local", key)
    t, st = self.locals.get(key, (0, None))
    if st is None or time.time() - t > LOCAL_TTL:
      at = self.kept_clock()
      st = self.looked("local", key, at, local_look(*key), known=True)
      self.locals[key] = (time.time(), st)
    return st

  def remote_behind(self, code, variant, built) -> bool | None:
    """Whether the remote's branch has commits a build does not (None: not known)."""
    if not built or not (built.get("base") or built.get("sha")):
      return None
    info = self.remote_info(code, variant)
    rs = info.get("remote_sha")
    if not rs or info.get("kind") != "branch":
      return None
    base = built.get("base") or built["sha"]
    if rs == base:
      return False
    return self.comparison("behind", (self.clone_path(code), rs, base))["behind"]

  def check_remotes(self, codes=None) -> list[dict]:
    """Ask the remotes (git ls-remote: changes nothing) for the branches and tags the codes' variants build
    from, each once; kept in remote_checks. [{code, variant, ref, ...result}]."""
    from concurrent.futures import ThreadPoolExecutor
    cfg = self.config()
    jobs, names = {}, defaultdict(list)
    for code in codes or cfg.codes:
      if code not in cfg.codes:
        raise ValueError(f"No code {code!r}")
      root = Path(cfg.codes[code]["path"]).expanduser()
      for v in cfg.variants(code):
        branch, current = self.source_of(code, v, cfg)
        try:
          src = remote_source(root, branch, current)
        except Exception:
          continue
        if src["kind"] in ("branch", "tag") and src.get("remote"):
          k = (str(root), src["remote"], src["ref"])
          jobs[k] = (root, src)
          names[k].append(code + ("" if v == "default" else f":{v}"))
    with ThreadPoolExecutor(8) as ex:
      results = list(ex.map(lambda kv: (kv[0], ls_remote(kv[1][0], kv[1][1], cfg.forges)), jobs.items()))
    now = time.time()
    for k, r in results:
      self.x("INSERT OR REPLACE INTO remote_checks (path, remote, ref, at, data) VALUES (?, ?, ?, ?, ?)", (*k, now, json.dumps(r)))
    self.locals.clear()
    self.changed()
    return [{"codes": names[k], "remote": k[1], "ref": k[2], **r} for k, r in results]

  def fetch_remote(self, code, variant="default") -> dict:
    """git fetch of the branch a variant builds from, into the clone's remote-tracking ref (nothing else:
    no pull, no merge), then a look at the remote."""
    cfg = self.config()
    root = Path(cfg.codes[code]["path"]).expanduser()
    src = remote_source(root, *self.source_of(code, variant, cfg))
    if src["kind"] != "branch":
      raise ValueError(f"{code}:{variant} builds {'a tag' if src['kind'] == 'tag' else 'a fixed commit' if src['kind'] == 'pinned' else 'nothing on a remote'}: nothing to fetch")
    _, info = remote_call(root, src["remote"], ["fetch", "--no-tags", src["remote"],
                                                f"+refs/heads/{src['ref']}:refs/remotes/{src['remote']}/{src['ref']}"], cfg.forges, timeout=600)
    if info.get("error"):
      raise ValueError(info["error"])
    self.snapshots.clear()  # (a variant built from origin/BRANCH: that moved)
    self.forget_looks(root)
    self.check_remotes([code])
    self.event("fetch_clone", "code", code, f"fetched {src['ref']} of {cfg.title('codes', code)}'s clone", detail={"remote": src["remote"], "variant": variant})
    return self.remote_info(code, variant, detail=True)
