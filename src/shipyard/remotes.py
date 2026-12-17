"""The remote of a code's variant, and what is only local."""

from __future__ import annotations
import json
import time
from collections import defaultdict
from pathlib import Path

from .clones import LOCAL_TTL, commits_between, git_ok, git_run, local_state, ls_remote, remote_call, remote_source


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
      rows = self.q("SELECT * FROM remote_checks WHERE path=? AND remote=? AND ref=?", (str(root), st["remote"], st["ref"]))
      if rows:
        r = json.loads(rows[0]["data"])
        out.update(checked=rows[0]["at"], remote_sha=r.get("sha"), absent=bool(not r.get("error") and not r.get("sha")),
                   **{k: r[k] for k in ("error", "need", "missing", "login", "via", "host") if k in r})
    tip, rs = st.get("tip"), out.get("remote_sha")
    if tip and rs:
      ck = (str(root), tip, rs)
      if ck not in self.compared:
        have = git_ok(root, "cat-file", "-e", rs + "^{commit}") is not None
        self.compared[ck] = {"in_clone": have, "behind": int(git_ok(root, "rev-list", "--count", f"{tip}..{rs}") or 0) if have else None,
                             "ahead": int(git_ok(root, "rev-list", "--count", f"{rs}..{tip}") or 0) if have else None}
      cmp_ = self.compared[ck]
      out["in_clone"] = cmp_["in_clone"]
      if cmp_["in_clone"]:
        out["behind"] = cmp_["behind"]
        if st.get("local"):
          out["ahead"] = cmp_["ahead"]  # (against the remote as it is now)
      else:
        out["moved"] = rs != tip
    if detail:
      if tip and rs and out.get("in_clone") and out.get("behind"):
        out["on_remote"] = commits_between(root, tip, rs)
      base = rs if out.get("in_clone") else st.get("tracking_sha")
      if st.get("local") and tip and out.get("ahead"):
        out["not_pushed"] = commits_between(root, base, tip) if base else commits_between(root, None, tip, n=out["ahead"])
      out["changed_files"], out["untracked_files"] = st.get("changed", [])[:40], st.get("untracked", [])[:40]
    return out

  def local_of(self, path: str, branch, current) -> dict:
    """local_state of a clone, kept a few seconds."""
    key, root = (path, branch, current), Path(path)
    t, st = self.locals.get(key, (0, None))
    if st is None or time.time() - t > LOCAL_TTL:
      try:
        st = local_state(root, remote_source(root, branch, current)) if (root / ".git").exists() else {"kind": "none", "why": "not a git clone"}
      except Exception as e:
        st = {"kind": "none", "why": str(e)}
      self.locals[key] = (time.time(), st)
    self.saw("local", key, st)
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
    root = Path(self.config().codes[code]["path"]).expanduser()
    ck = (str(root), "ancestor", rs, base)
    if ck not in self.compared:
      have = git_ok(root, "cat-file", "-e", rs + "^{commit}") is not None
      self.compared[ck] = not have or git_run(root, "merge-base", "--is-ancestor", rs, base)[0] != 0
    return self.compared[ck]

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
    self.check_remotes([code])
    return self.remote_info(code, variant, detail=True)
