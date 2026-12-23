"""The local clones of the codes: snapshots, and their remotes."""

from __future__ import annotations
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from stat import S_ISDIR

from .hub import git


# --- Local clones -------------------------------------------------------------------------------------

def resolve_branch(root: Path, branch: str) -> tuple[str, str]:
  """(commit, name) of a branch, tag or commit (hash, also abbreviated) in a local clone; a branch that
  is not there locally is taken from origin (origin/B, as of the last fetch)."""
  for name in (branch, f"origin/{branch}"):
    try:
      sha = git("rev-parse", "--verify", "--quiet", f"{name}^{{commit}}", cwd=root)
    except Exception:
      continue
    return sha, (sha[:10] if re.fullmatch(r"[0-9a-f]{4,40}", name) and sha.startswith(name) else name)
  what = "commit" if re.fullmatch(r"[0-9a-f]{4,40}", branch) else "branch"
  raise RuntimeError(f"no {what} {branch} in {root}" + (f" (nor origin/{branch}: git fetch?)" if what == "branch" else " (git fetch?)"))


def snapshot(path: str, untracked=False, branch=None) -> dict:
  """The code to build from a local clone: HEAD, or a commit of the working tree on top of it
  (the same changes give the same commit). Only tracked files unless untracked (git add -A: the current
  state, new files too, except those .gitignore leaves out). With a branch (or tag, or commit): that
  commit, nothing of the working tree."""
  root = Path(path).expanduser()
  if not (root / ".git").exists():
    raise RuntimeError(f"{root} is not a git clone")
  if branch:
    sha, name = resolve_branch(root, branch)
    return {"sha": sha, "base": sha, "branch": name, "dirty": False, "checked_out": False,
            "subject": git("log", "-1", "--format=%s", sha, cwd=root)}
  head = git("rev-parse", "HEAD", cwd=root)
  branch = git("rev-parse", "--abbrev-ref", "HEAD", cwd=root)
  index = Path(git("rev-parse", "--git-path", "index", cwd=root))
  index = index if index.is_absolute() else root / index
  with tempfile.TemporaryDirectory(prefix="shipyard-") as tmp:
    tmp_index = Path(tmp) / "index"
    if index.exists():
      shutil.copy2(index, tmp_index)  # (its mtime too: else git trusts the stat of entries racily clean, a change missed)
    env = {"GIT_INDEX_FILE": str(tmp_index)}
    git("add", "-A" if untracked else "-u", cwd=root, env=env, timeout=600)
    tree = git("write-tree", cwd=root, env=env)
  subject = git("log", "-1", "--format=%s", head, cwd=root)
  if tree == git("rev-parse", "HEAD^{tree}", cwd=root):
    return {"sha": head, "base": head, "branch": branch, "dirty": False, "checked_out": True, "current": untracked, "subject": subject}
  date = git("log", "-1", "--format=%cI", head, cwd=root)
  who = {"GIT_AUTHOR_NAME": "shipyard", "GIT_AUTHOR_EMAIL": "shipyard@localhost", "GIT_AUTHOR_DATE": date,
         "GIT_COMMITTER_NAME": "shipyard", "GIT_COMMITTER_EMAIL": "shipyard@localhost", "GIT_COMMITTER_DATE": date}
  sha = git("commit-tree", tree, "-p", head, "-m", f"shipyard: uncommitted changes on {branch}", cwd=root, env=who)
  git("update-ref", f"refs/shipyard/snapshots/{sha}", sha, cwd=root)  # keeps it (for diffs later)
  return {"sha": sha, "base": head, "branch": branch, "dirty": True, "checked_out": True, "current": untracked, "subject": subject}


def clone_root(path) -> str:
  """Where a code's clone is (~ filled in; one of nobody's stays as written: not there)."""
  return str(Path(os.path.expanduser(str(path))))


def snapshot_look(path: str, source: tuple) -> dict:
  """snapshot of a source, or {error}: (a branch or None, whether with its untracked files), ("pin", a commit) or ("ref", a
  branch, tag or commit)."""
  kind = source[0] if isinstance(source[1], str) else None
  try:
    return pinned_snapshot(path, source[1]) if kind == "pin" else snapshot(path, False, source[1]) if kind == "ref" else snapshot(path, source[1], source[0])
  except Exception as e:
    return {"error": str(e)}


def clone_stamp(root: Path, untracked=False) -> str:
  """What a look at a clone depends on, hashed: what is checked out, its branches and tags (not shipyard's own refs), its settings
  and last fetch, what git status says and when the files it names last changed. The same again: so are the looks. Writes
  nothing. untracked: with each untracked file (one is built with them), else a directory of them as one."""
  if not (root / ".git").exists():
    return f"no clone {root.is_dir()}"

  def ask(*args, may_fail=False) -> bytes:
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=120, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    if r.returncode and not may_fail:
      raise RuntimeError(f"git {args[0]}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout

  def when(p) -> tuple | None:
    try:
      st = os.lstat(os.path.join(os.fsencode(root), p))
      return st.st_mtime_ns, st.st_size, st.st_mode
    except OSError:
      return None
  head = ask("rev-parse", "--git-path", "config", "--git-path", "FETCH_HEAD", "HEAD", may_fail=True)  # (no commit yet: fails)
  h = hashlib.sha1(repr([head, *map(when, head.split(b"\n")[:2])]).encode())
  for ref in ask("for-each-ref", "--format=%(refname) %(objectname) %(HEAD) %(symref)").splitlines():
    if not ref.startswith(b"refs/shipyard/"):
      h.update(ref + b"\n")
  for x in ask("status", "--porcelain=v1", "-z", "--no-renames", f"--untracked-files={'all' if untracked else 'normal'}").split(b"\0"):
    f = x[3:]
    if f:
      h.update(repr((x, at := when(f))).encode())
      if at and S_ISDIR(at[2]) and (sub := root / os.fsdecode(f) / ".git").exists():  # (a submodule: its commit)
        h.update(subprocess.run(["git", "rev-parse", "HEAD"], cwd=sub.parent, capture_output=True, timeout=30).stdout)
  return h.hexdigest()


def clone_refs(path: str, limit=300, kinds=False) -> list:
  """The branches (local, then those only on origin) and tags of a local clone, newest first: what a study can
  compare. [] if it is no clone. kinds: [name, "branch" | "origin" | "tag"] each."""
  root = Path(path).expanduser()
  if not (root / ".git").exists():
    return []
  out = []
  for pattern in ("refs/heads/", "refs/remotes/origin/", "refs/tags/"):
    try:
      names = git("for-each-ref", "--sort=-committerdate", "--format=%(refname:lstrip=" + str(pattern.count("/")) + ")",
                  pattern, cwd=root, timeout=30).split("\n")
    except Exception:
      continue
    kind = {"refs/heads/": "branch", "refs/remotes/origin/": "origin", "refs/tags/": "tag"}[pattern]
    out += [(n, kind) for n in names if n and n != "HEAD" and n not in [x for x, _ in out]]
  out = out[:limit]
  return [list(x) for x in out] if kinds else [n for n, _ in out]


def pinned_snapshot(path: str, commit: str) -> dict:
  """A commit as it is (a study build pinned to it): also one of shipyard's own commits of uncommitted
  changes (kept under refs/shipyard/snapshots/)."""
  root = Path(path).expanduser()
  try:
    sha = git("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}", cwd=root)
  except Exception:
    raise RuntimeError(f"no commit {commit} in {root} (the commit the study pinned)") from None
  subject = git("log", "-1", "--format=%s", sha, cwd=root)
  dirty = subject.startswith("shipyard: uncommitted changes")
  base = git("rev-parse", f"{sha}^", cwd=root) if dirty else sha
  return {"sha": sha, "base": base, "branch": sha[:10], "dirty": dirty, "checked_out": False, "pinned": True,
          "subject": git("log", "-1", "--format=%s", base, cwd=root) if dirty else subject}


# --- Remotes of the local clones ----------------------------------------------------------------------
# What a code's variant builds from, compared with its remote (git ls-remote: read-only) and with what is only
# local (commits not pushed, changes not committed). A remote that asks for a login over https: gh (GitHub)
# or glab (GitLab) as the credential helper of that one call, if installed and logged in.

FORGES = {"github.com": "gh", "gitlab.com": "glab"}  # host -> its CLI ([forges] in the configuration adds more)
FORGE_URL = {"gh": "https://cli.github.com", "glab": "https://gitlab.com/gitlab-org/cli"}
LOCAL_TTL = 15  # s the local state of a clone (ahead, changes) counts as current
AUTH_RE = re.compile(r"Authentication failed|could not read (Username|Password)|terminal prompts disabled|"
                     r"HTTP Basic: Access denied|returned error: 40[13]|Invalid username or password|"
                     r"Repository not found|The requested URL returned error: 404", re.I)


def git_run(root, *args, timeout=60, helper=None) -> tuple[int, str, str]:
  """git without prompts (ssh: BatchMode); helper: a credential helper for this call only."""
  env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
  ssh = subprocess.run(["git", "config", "core.sshCommand"], cwd=root, capture_output=True, text=True).stdout.strip()
  env["GIT_SSH_COMMAND"] = (ssh or os.environ.get("GIT_SSH_COMMAND") or "ssh") + " -o BatchMode=yes -o ConnectTimeout=15"
  pre = ["-c", "credential.helper=", "-c", f"credential.helper={helper}"] if helper else []
  try:
    r = subprocess.run(["git", *pre, *args], cwd=root, capture_output=True, text=True, timeout=timeout, env=env)
  except subprocess.TimeoutExpired:
    return 124, "", f"no answer within {timeout} s"
  return r.returncode, r.stdout, r.stderr.strip()


def git_ok(root, *args) -> str | None:
  rc, out, _ = git_run(root, *args, timeout=30)
  return out.strip() if rc == 0 else None


def remote_source(root: Path, branch, current) -> dict:
  """What to compare with a remote: {kind: branch | tag | pinned | detached | none, branch, local (the branch
  in the clone, if there), remote, ref (on the remote), tracking (its remote-tracking ref)}."""
  if branch:
    if git_ok(root, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}") is not None:
      local = branch
    elif git_ok(root, "show-ref", "--verify", "--quiet", f"refs/tags/{branch}") is not None:
      remote = git_ok(root, "config", f"branch.{branch}.remote") or ("origin" if git_ok(root, "remote", "get-url", "origin") else None)
      return {"kind": "tag", "branch": branch, "remote": remote, "ref": branch}
    elif git_ok(root, "show-ref", "--verify", "--quiet", f"refs/remotes/origin/{branch}") is not None:
      local = None  # (built from origin/BRANCH)
    elif re.fullmatch(r"[0-9a-f]{4,40}", branch):
      return {"kind": "pinned", "branch": branch}
    else:
      return {"kind": "none", "branch": branch, "why": f"no branch {branch}"}
    name = branch
  else:
    name = git_ok(root, "symbolic-ref", "--short", "-q", "HEAD")
    if not name:
      return {"kind": "detached", "branch": None}
    local = name
  remote = git_ok(root, "config", f"branch.{name}.remote")
  merge = git_ok(root, "config", f"branch.{name}.merge")
  if not remote or remote == ".":
    remotes = (git_ok(root, "remote") or "").split()
    remote = "origin" if "origin" in remotes else remotes[0] if remotes else None
  if not remote:
    return {"kind": "none", "branch": name, "local": local, "why": "the clone has no remote"}
  ref = merge[len("refs/heads/"):] if merge and merge.startswith("refs/heads/") else name
  return {"kind": "branch", "branch": name, "local": local, "remote": remote, "ref": ref,
          "tracking": f"refs/remotes/{remote}/{ref}", "current": current}


def local_look(path: str, branch, current) -> dict:
  """local_state of what a source builds, or why there is none."""
  root = Path(path)
  try:
    return local_state(root, remote_source(root, branch, current)) if (root / ".git").exists() else {"kind": "none", "why": "not a git clone"}
  except Exception as e:
    return {"kind": "none", "why": str(e)}


def local_state(root: Path, src: dict) -> dict:
  """The clone's side: tip (what the variant builds), tracking (as of the last fetch), ahead (commits not pushed,
  as far as the clone knows), changed and untracked files (of the working tree)."""
  out = dict(src)
  if src["kind"] == "branch":
    out["tracking_sha"] = git_ok(root, "rev-parse", "--verify", "-q", src["tracking"] + "^{commit}")
    out["tip"] = git_ok(root, "rev-parse", "--verify", "-q", (src["local"] or src["tracking"]) + "^{commit}")
    if src["local"] and out["tip"]:
      if out["tracking_sha"]:
        out["ahead"] = int(git_ok(root, "rev-list", "--count", f"{out['tracking_sha']}..{out['tip']}") or 0)
      else:  # (a branch only here)
        out["ahead"] = int(git_ok(root, "rev-list", "--count", out["tip"], "--not", "--remotes") or 0)
        out["no_remote_branch"] = True
  elif src["kind"] == "tag":
    out["tip"] = git_ok(root, "rev-parse", "--verify", "-q", f"refs/tags/{src['branch']}^{{commit}}")
  rc, status, _ = git_run(root, "status", "--porcelain", "--untracked-files=normal", timeout=30)  # (not stripped: " M x")
  status = status if rc == 0 else ""
  lines = [l for l in status.splitlines() if l.strip()]
  out["changed"] = [l[3:] for l in lines if not l.startswith("??")]
  out["untracked"] = [l[3:] for l in lines if l.startswith("??")]
  return out


def forge_of(host: str, forges: dict) -> str | None:
  return forges.get(host) or FORGES.get(host) or ("glab" if "gitlab" in host else "gh" if "github" in host else None)


def remote_call(root: Path, remote: str, args: list, forges: dict, timeout=60) -> tuple[str, dict]:
  """git ARGS (ls-remote, fetch) against a remote: git's own credentials first; an https remote that asks for a
  login: again with gh or glab. (stdout, {error, need, missing, login, via})."""
  rc, out, err = git_run(root, *args, timeout=timeout)
  if rc == 0:
    return out, {}
  url = git_ok(root, "remote", "get-url", remote) or ""
  if not url.startswith(("https://", "http://")) or not AUTH_RE.search(err):
    short = err.splitlines()[-1] if err else f"exit code {rc}"
    return "", {"error": f"{url or remote}: {short}" + (" (an ssh remote: your ssh agent and keys; gh or glab do not help here)"
                                                         if "Permission denied" in err or "publickey" in err else "")}
  from urllib.parse import urlparse
  host = urlparse(url).hostname or ""
  tool = forge_of(host, forges)
  if not tool:
    return "", {"error": f"{host} asks for a login, and shipyard knows no CLI for it: add {host} = \"gh\" or \"glab\" to [forges]",
                "host": host}
  if not shutil.which(tool):
    return "", {"error": f"{host} asks for a login: shipyard uses {tool} for it, which is not installed ({FORGE_URL[tool]}); "
                         f"then {tool} auth login", "need": tool, "missing": True, "host": host}
  st = subprocess.run([tool, "auth", "status", "--hostname", host], capture_output=True, text=True, timeout=30)
  if st.returncode:
    return "", {"error": f"{host} asks for a login: {tool} is installed, but not logged in to {host}: run {tool} auth login"
                         + (f" --hostname {host}" if host not in ("github.com", "gitlab.com") else "") + " in a terminal",
                "need": tool, "login": True, "host": host}
  rc, out, err = git_run(root, *args, timeout=timeout, helper=f"!{tool} auth git-credential")
  if rc == 0:
    return out, {"via": tool}
  return "", {"error": f"{host}: even with {tool}: {err.splitlines()[-1] if err else rc}"
                       + (" (glab's credential helper needs a recent glab)" if tool == "glab" else ""), "need": tool, "host": host}


def ls_remote(root: Path, src: dict, forges: dict) -> dict:
  """The remote's commit of the ref: {sha (None: no such ref there), via} or {error, ...}."""
  ref = f"refs/tags/{src['ref']}" if src["kind"] == "tag" else f"refs/heads/{src['ref']}"
  out, info = remote_call(root, src["remote"], ["ls-remote", src["remote"], ref, ref + "^{}"], forges)
  if info.get("error"):
    return info
  shas = dict(reversed(l.split("\t", 1)) for l in out.splitlines() if "\t" in l)
  return {"sha": shas.get(ref + "^{}") or shas.get(ref), **info}


def compare_commits(path: str, tip: str, remote: str) -> dict:
  """{in_clone: whether the clone has the remote's commit; then behind (how many of its commits tip does not have), ahead (the
  other way)}."""
  if git_ok(path, "cat-file", "-e", remote + "^{commit}") is None:
    return {"in_clone": False, "behind": None, "ahead": None}
  return {"in_clone": True, "behind": int(git_ok(path, "rev-list", "--count", f"{tip}..{remote}") or 0),
          "ahead": int(git_ok(path, "rev-list", "--count", f"{remote}..{tip}") or 0)}


def build_behind(path: str, remote: str, built: str) -> dict:
  """{in_clone, behind: whether the remote's commit is not in what was built (one the clone does not have is not)}."""
  have = git_ok(path, "cat-file", "-e", remote + "^{commit}") is not None
  return {"in_clone": have, "behind": not have or git_run(path, "merge-base", "--is-ancestor", remote, built)[0] != 0}


def commits_between(root: Path, a: str | None, b: str, n=30) -> list[dict]:
  """The commits of b not in a (newest first): [{sha, subject, author, time}]."""
  out = git_ok(root, "log", "--format=%h%x1f%s%x1f%an%x1f%ct", f"-n{n}", *([f"{a}..{b}"] if a else [b])) or ""
  return [{"sha": h, "subject": sub, "author": au, "time": int(t)}
          for h, sub, au, t in (l.split("\x1f") for l in out.splitlines() if l.count("\x1f") == 3)]
