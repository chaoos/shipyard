"""Logs of builds: fingerprints, progress, phases, build types, compiler diagnostics, tests."""

from __future__ import annotations
import re
from pathlib import Path

from .hub import git


FINGERPRINT = r"""
echo "host $(hostname)"
if type module > /dev/null 2>&1; then echo "modules $(module -t list 2>&1 | grep -v ':$' | sort | tr '\n' ' ')"; fi
for t in cc c++ CC ftn gcc g++ gfortran clang icx nvc nvc++ mpicc mpicxx mpif90 nvcc hipcc amdclang cmake ninja make python3; do
  p=$(command -v "$t" 2> /dev/null) || continue
  echo "tool $t $p $("$t" --version 2>&1 < /dev/null | grep -m1 -E '[0-9]+\.[0-9]+')"
done
for v in PATH LD_LIBRARY_PATH CPATH LIBRARY_PATH PKG_CONFIG_PATH CMAKE_PREFIX_PATH CUDA_HOME CUDA_PATH ROCM_PATH \
         MPI_HOME MPICH_DIR CRAY_MPICH_DIR CRAY_CUDATOOLKIT_DIR UENV_MOUNT_LIST UENV_VIEW SPACK_ENV; do
  [ -n "${!v}" ] && echo "env $v=${!v}"
done
true
"""



def fingerprint_sh(requires=()) -> str:
  """Prints the fingerprint of the environment that env.sh ($1) loads, and of each required variable
  whether it is set (required NAME=value, or missing NAME). With $2: each of env.sh's own lines that fails (not
  those of the scripts it sources) into $2 (line N: its text (exit code)), what env.sh prints on stderr into $2.stderr."""
  req = "".join(f'if [ -n "${{{v}}}" ]; then echo "required {v}=${{{v}}}"; else echo "missing {v}"; fi\n' for v in requires)
  return (ENV_CHECK + 'source "$1" > /dev/null 2> "${2:-/dev/null}${2:+.stderr}"\n'
          'shipyard_rc=$?\ntrap - ERR\n'
          '[ "$shipyard_rc" = 0 ] || echo "env: loading failed (exit code $shipyard_rc)"\n'
          f'{FINGERPRINT}{req}')


# (fingerprint.sh, before it sources env.sh: a line of env.sh itself that fails, not one of a script it sources, into
# $2: the line it begins on and the whole command (bash numbers a command over several lines by its first line or by
# its last: joined from where it begins to its end, whichever))
ENV_CHECK = r"""shipyard_env=$1 shipyard_errs=$2
shipyard_line() { awk -v n="$1" '{ if (p ~ /\\$/) c = c " " $0; else { c = $0; s = NR } p = $0 } NR >= n && !/\\$/ { print s ": " c; d = 1; exit } END { if (!d) print s ": " c }' "$shipyard_env" | sed 's/\\ / /g; s/[[:space:]][[:space:]]*/ /g; s/ $//'; }
trap 'shipyard_rc=$?; if [ -n "$shipyard_errs" ] && [ "${BASH_SOURCE[0]}" = "$shipyard_env" ]; then echo "line $(shipyard_line $LINENO) (exit code $shipyard_rc$([ "$shipyard_rc" = 127 ] && echo ": command not found"))" >> "$shipyard_errs"; fi' ERR
"""


ANSI_RE = re.compile(r"\x1b\[[0-9;:?]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[()][A-Za-z0-9]")
# on the machine: the last line of a log that says where the build is (a phase or a progress line)
PROGRESS_GREP = r"grep -aE '\[shipyard\] (configure \(|build$|install$|test$)|\[ *[0-9]{1,3}%\]|\[[0-9]+/[0-9]+\]| [0-9]+/[0-9]+ Test +#'"
CTEST_RE = re.compile(r"^\s*(\d+)/(\d+) Test\s+#\d+:\s*(\S+)")  # ctest: "12/42 Test #12: name ....   Passed"
PROGRESS_RE = re.compile(r"\[\s*(\d{1,3})%\]|\[(\d+)/(\d+)\]")  # cmake (makefiles): [ 48%]; ninja: [123/456]
STAMP_RE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ")


# shipyard's lines that start a part of a log (as the page splits it): the others belong to the part before
SECTION_RE = re.compile(rb"^(?:\d{4}-\d\d-\d\d \d\d:\d\d:\d\d )?\[shipyard\] (configure \(|build$|install$|test$)", re.M)


LOG_PARTS = ("prep", "configure", "build", "install", "test")


def log_sections(data: bytes) -> dict:
  """{part: [start, end]} of a log: prep from the start, then configure, build, install, test from their marker
  to the next one (a part that did not run is not there)."""
  marks = [(m.start(), m.group(1).decode().split(" ")[0]) for m in SECTION_RE.finditer(data)]
  out, starts = {}, [(0, "prep"), *marks]
  for i, (start, part) in enumerate(starts):
    end = starts[i + 1][0] if i + 1 < len(starts) else len(data)
    out[part] = [out[part][0], end] if part in out else [start, end]
  return out


def parse_progress(tail: str) -> dict | None:
  """Where a running build is, from the end of its log: {phase, pct, done, total, step}, or None."""
  text = ANSI_RE.sub("", tail)
  lines = [STAMP_RE.sub("", l) for l in text.replace("\r", "\n").splitlines()]
  for k in range(len(lines) - 1, -1, -1):
    l = lines[k]
    if l.startswith("[shipyard] configure ("):
      return {"phase": "configure"}
    if l in ("[shipyard] build", "[shipyard] install", "[shipyard] test"):
      return {"phase": l.split()[1]}  # (no progress line since)
    t = CTEST_RE.match(l)
    if t:
      done, total = int(t[1]), int(t[2])
      return {"phase": "test", "pct": 100 * done / max(total, 1), "done": done, "total": total, "step": t[3][:200]}
    m = PROGRESS_RE.search(l)
    if m and not l.startswith("[shipyard]"):
      if m[1] is not None:
        pct, done, total = min(100, int(m[1])), None, None
      else:
        done, total = int(m[2]), int(m[3])
        if not total or done > total:
          continue
        pct = 100 * done / total
      return {"phase": "build", "pct": pct, "done": done, "total": total, "step": l[m.end():].strip()[:200]}
  return None


STANDARD_BUILD_TYPES = ["Debug", "Release", "RelWithDebInfo", "MinSizeRel"]
BUILD_TYPE_RE = re.compile(r"""-DCMAKE_BUILD_TYPE(?::[A-Z]+)?=(?:"([^"]*)"|'([^']*)'|([^\s;|&)]+))""")


def detect_build_type(*texts) -> str | None:
  """The CMAKE_BUILD_TYPE the commands configure with (the last one given), or None."""
  found = None
  for t in texts:
    for m in BUILD_TYPE_RE.finditer(t or ""):
      found = next(g for g in m.groups() if g is not None)
  return found


def project_build_types(path, rev=None) -> list[str]:
  """The build types a cmake project offers (set_property(CACHE CMAKE_BUILD_TYPE PROPERTY STRINGS ...)
  in its top CMakeLists.txt or cmake/*.cmake), from the local clone (its working tree, or commit rev)."""
  root = Path(path).expanduser()
  out = []
  if rev:
    try:
      names = git("ls-tree", "--name-only", f"{rev}:cmake", cwd=root).splitlines()
    except Exception:
      names = []
    files = ["CMakeLists.txt", *[f"cmake/{n}" for n in sorted(names) if n.endswith(".cmake")][:200]]
  else:
    files = [root / "CMakeLists.txt", *sorted((root / "cmake").glob("*.cmake"))[:200]]
  for f in files:
    try:
      text = git("show", f"{rev}:{f}", cwd=root) if rev else f.read_text(errors="replace")
    except Exception:
      continue
    sets = {m[1]: m[2] for m in re.finditer(r"\bset\s*\(\s*(\w+)\s+([^)]*)\)", text, re.I) if "CACHE" not in m[2]}
    for m in re.finditer(r"CMAKE_BUILD_TYPE\s+PROPERTY\s+STRINGS\s+([^)]*)\)", text, re.I):
      items = m[1]
      for _ in range(3):  # (${VALID_BUILD_TYPES} -> set(VALID_BUILD_TYPES DEVEL RELEASE ...))
        items = re.sub(r"\$\{(\w+)\}", lambda v: sets.get(v[1], ""), items)
      for tok in re.split(r"[\s;]+", items):
        tok = tok.strip("\"'")
        if tok and re.fullmatch(r"[\w-]+", tok):
          out.append(tok)
  return list(dict.fromkeys(out))


MAKE_DIR = re.compile(r"\bmake\b[^\n]*?(?:-C\s*|--directory[= ])(\S+)")  # (make -C DIR in a build command)
MAKE_FILE = re.compile(r"\bmake\b[^\n]*?(?:-f\s*|--file[= ]|--makefile[= ])(\S+)")
CMAKE_TEST = re.compile(r"\badd_test\s*\(\s*(?:NAME\s+)?([\w.+-]+)(?=[\s)])", re.I)
CMAKE_TARGET = re.compile(r"\badd_(executable|library|custom_target)\s*\(\s*([\w.+-]+)([^)]*)", re.I)
TARGETS_SEEN: dict = {}  # (path, commands) -> (when, result): read again after a while


def project_targets(path, commands: list[str], max_age=60) -> dict:
  """The targets a code's build can build, from its local clone (working tree): {"make": [...], "cmake": [...],
  "files": [...], "tests": [...]} (tests: the CTest tests, add_test, whose names are not made of variables). Make: the rules of the Makefiles its build commands run (make -C DIR, make -f FILE, else the
  top Makefile), their $(VARS) expanded, without pattern rules, special targets and object files. CMake: the
  executables, libraries and custom targets its CMakeLists.txt and *.cmake files declare (not imported ones)."""
  import time
  key = (str(path), tuple(commands))
  hit = TARGETS_SEEN.get(key)
  if hit and time.time() - hit[0] < max_age:
    return hit[1]
  root = Path(path).expanduser()
  text = "\n".join(commands).replace("\\\n", " ")
  files = []
  for m in MAKE_DIR.finditer(text):
    files.append(Path(re.sub(r"^\{src\}/?", "", m[1].strip("'\"")) or ".") / "Makefile")
  for m in MAKE_FILE.finditer(text):
    files.append(Path(re.sub(r"^\{src\}/?", "", m[1].strip("'\""))))
  if re.search(r"\bmake\b", text) and not files:
    files = [Path("Makefile")]
  make, seen = [], []
  for f in dict.fromkeys(files):
    if "{" in str(f) or f.is_absolute():
      continue
    for name in ("GNUmakefile", "makefile", "Makefile") if f.name == "Makefile" else (f.name,):
      p = root / f.parent / name
      if p.is_file():
        seen.append(str(f.parent / name))
        make += make_targets(p.read_text(errors="replace"))
        break
  cmake, tests = [], []
  if (root / "CMakeLists.txt").is_file():
    try:
      names = git("ls-files", "--", "CMakeLists.txt", "*/CMakeLists.txt", "*.cmake", cwd=root).splitlines()
    except Exception:
      names = ["CMakeLists.txt"]
    for n in names[:2000]:
      try:
        t = (root / n).read_text(errors="replace")
      except OSError:
        continue
      for m in CMAKE_TARGET.finditer(t):
        if not re.search(r"\b(IMPORTED|ALIAS|INTERFACE)\b", m[3]):
          cmake.append(m[2])
      tests += [m[1] for m in CMAKE_TEST.finditer(t) if m[1] != "NAME"]
    seen.append(f"{len(names)} CMake files" if len(names) > 1 else "CMakeLists.txt")
  out = {"make": list(dict.fromkeys(make))[:1000], "cmake": sorted(set(cmake), key=str.lower)[:1000], "files": seen,
         "tests": sorted(set(tests), key=str.lower)[:1000]}
  TARGETS_SEEN[key] = (time.time(), out)
  return out


LISTED_SKIP = re.compile(r"CMakeFiles|\.(o|obj|d|a|so|lib|i|ii|s|cubin|ptx|fatbin|gch|pch)$|^(The following|Total|Test project)\b")


DASHBOARD = re.compile(r"(Continuous|Experimental|Nightly)\w*\b|(edit_cache|rebuild_cache|list_install_components)\b")


def parse_listing(text: str, kind: str) -> list[str]:
  """The names a list_targets or list_tests command printed, one per line: ctest -N's "Test #3: name", cmake
  --target help's "... name" (make) or "name: phony" (ninja), or a name per line; object files and the like left out."""
  lines = [ANSI_RE.sub("", line).strip() for line in text.splitlines()]
  ctest = [m[1] for line in lines for m in [re.match(r"Test\s*#\d+:\s*(\S+)", line)] if m]
  if kind == "tests" and ctest:  # (ctest -N: only its test lines)
    return list(dict.fromkeys(ctest))[:5000]
  out = []
  for line in lines:
    if DASHBOARD.match(line.removeprefix("... ")):  # (CTest's dashboard targets: Experimental, Nightly...)
      continue
    line = re.sub(r"^\.\.\.\s*", "", line)
    m = re.match(r"([^\s:]+)(?::|\s|$)", line)
    if not m or LISTED_SKIP.search(m[1]) or LISTED_SKIP.search(line) or not re.fullmatch(r"[\w.+/-]+", m[1]):
      continue
    out.append(m[1])
  return list(dict.fromkeys(out))[:5000]


def make_targets(text: str) -> list[str]:
  """The explicit targets of a Makefile's rules (variables expanded as far as the file sets them)."""
  text = re.sub(r"\\\n", " ", text)
  sets = {}
  for m in re.finditer(r"^(\w+)\s*(\?|\+|:|::)?=\s*(.*)$", text, re.M):
    sets[m[1]] = (sets.get(m[1], "") + " " + m[3]) if m[2] == "+" else sets.get(m[1], m[3]) if m[2] == "?" else m[3]

  def expand(s, depth=0):
    if depth > 5:
      return s
    return re.sub(r"\$[({](\w+)[)}]", lambda v: expand(sets.get(v[1], ""), depth + 1), s)
  out = []
  for m in re.finditer(r"^([^\t#\s=:][^#=:\n]*?)\s*::?(?![=])", text, re.M):
    if re.search(r"\$[({]\w+[\s,]", m[1]):  # (a function: $(addsuffix .o,...), its own names are no targets)
      continue
    for t in expand(m[1]).split():
      if t.startswith(".") or "%" in t or "$" in t or re.search(r"\.(o|d|a|so|mod)$", t):
        continue
      if re.fullmatch(r"[\w.+/-]+", t):
        out.append(t)
  return out


# Compiler diagnostics (after timestamps and colors are taken off): gcc, clang, gfortran, icx, nvc (file:line[:col]:),
# nvcc and other EDG front ends (file(line):), and the linker or the driver (ld: warning:, warning:).
DIAG_RES = [
  re.compile(r"^(?P<file>[^\s:][^:]*?):(?P<line>\d+)(?::(?P<col>\d+))?:\s+(?P<kind>warning|error|fatal error)(?:\s*#\S+)?:\s*(?P<msg>.*)$", re.I),
  re.compile(r"^(?P<file>\S[^(]*?)\((?P<line>\d+)\):\s+(?P<kind>warning|error)(?:\s*#(?P<code>[\w-]+))?:?\s*(?P<msg>.*)$", re.I),
  re.compile(r"^(?:(?P<file>[^\s:]+):\s+)?(?P<kind>warning|error):\s+(?P<msg>.*)$"),
]
PREP_FATAL_RE = re.compile(r"^(?P<kind>fatal):\s+(?P<msg>.*)$")  # (git, in the preparation: checkout, worktree, submodules)
CMAKE_WARNING_RE = re.compile(r"^CMake (?:Deprecation |Dev )?Warning\b")
FLAG_RE = re.compile(r"\[(-W[\w=+-]+|#[\w-]+-D)\]\s*$")
# on the machine, while a build runs: how many warning and error lines its log has so far
COUNT_SH = (r"""awk '{gsub(/\033\[[0-9;]*[A-Za-z]/, ""); if ($0 ~ /[^ ]: [Ww]arning[: #]/) w++; """
            r"""else if ($0 ~ /[^ ]: (fatal )?error[: #]/) e++} END {print w+0, e+0}' {log} 2>/dev/null""")
MAX_DIAGNOSTICS = 2000  # distinct ones kept per build


def part_begun(plain: str) -> str | None:
  """The part of a log that a line (no colors, no timestamp) begins, if any: as the page splits it (pollLog)."""
  if plain.startswith("[shipyard] configure ("):
    return "configure"
  return plain.split()[1] if plain in ("[shipyard] build", "[shipyard] install", "[shipyard] test") else None


def part_lines(data: bytes):
  """(part, number of the line in its part from 0, text) of a log, the lines numbered as the page shows them: from \\n to
  \\n; a line with a \\r in it (progress) gives its pieces, each with the number of the line."""
  lines, phase, count = data.decode("utf-8", "replace").split("\n"), "prep", {}
  if lines[-1] == "":
    lines.pop()  # (the end of the last line, not a line)
  for line in lines:
    phase = part_begun(STAMP_RE.sub("", ANSI_RE.sub("", line))) or phase
    at = count.get(phase, 0)
    count[phase] = at + 1
    for piece in line.splitlines():
      yield phase, at, piece


def scan_diagnostics(data: bytes) -> dict:
  """Warnings and errors in a build log: {warnings (distinct), warnings_total, errors (distinct),
  cmake_warnings, items: [{kind, file, line, col, msg, flag, n, phase, at}]} (distinct: file, line, message, part of the
  log; phase: the part, prep, configure, build, install or test; at: the line of its first one in that part, from 0)."""
  items, total, cmake = {}, 0, 0
  for phase, at, raw in part_lines(data):
    line = STAMP_RE.sub("", ANSI_RE.sub("", raw)).strip()
    if line.startswith("[shipyard]"):
      continue
    if CMAKE_WARNING_RE.match(line):
      cmake += 1
      continue
    for rx in DIAG_RES + ([PREP_FATAL_RE] if phase == "prep" else []):
      m = rx.match(line)
      if m:
        kind = "error" if "error" in m["kind"].lower() or m["kind"] == "fatal" else "warning"
        msg = m["msg"].strip()
        flag = FLAG_RE.search(msg)
        code = m.groupdict().get("code")
        file = m.groupdict().get("file") or ""
        key = (kind, file, m.groupdict().get("line") or "", msg, phase)
        if kind == "warning":
          total += 1
        if key in items:
          items[key]["n"] += 1
        elif len(items) < MAX_DIAGNOSTICS:
          items[key] = {"kind": kind, "file": file, "line": int(m.groupdict().get("line") or 0) or None,
                        "col": int(m.groupdict().get("col") or 0) or None, "msg": msg[:500],
                        "flag": flag[1] if flag else (f"#{code}" if code else None), "n": 1, "phase": phase,
                        "at": at}
        break
  vals = list(items.values())
  parts = {}
  for d in vals:
    parts.setdefault(d["phase"], [0, 0])[d["kind"] == "error"] += 1
  return {"warnings": sum(1 for d in vals if d["kind"] == "warning"), "warnings_total": total, "parts": parts,
          "errors": sum(1 for d in vals if d["kind"] == "error"), "cmake_warnings": cmake, "items": vals}


CTEST_SUMMARY_RE = re.compile(r"(\d+)% tests passed, (\d+) tests? failed out of (\d+)")
CTEST_FAILED_RE = re.compile(r"^\s*(\d+) - (\S+) \(([^)]*)\)")


def parse_tests(log: bytes, exit_code) -> dict:
  """The result of a test step from its part of the log: {exit, total, passed, failed, failed_tests: [{name, why}],
  ctest} (without ctest's summary only the exit code counts)."""
  only = PhaseFilter("test")
  lines = [STAMP_RE.sub("", ANSI_RE.sub("", l)) for l in only(log.decode("utf-8", "replace"), final=True).splitlines()]
  out = {"exit": exit_code, "total": None, "passed": None, "failed": None, "failed_tests": [], "ctest": False}
  failing = False
  for l in lines:
    m = CTEST_SUMMARY_RE.search(l)
    if m:
      total, failed = int(m[3]), int(m[2])
      out.update(total=total, failed=failed, passed=total - failed, ctest=True)
    elif "No tests were found" in l:
      out.update(total=0, failed=0, passed=0, ctest=True)
    if l.strip().startswith("The following tests FAILED"):
      failing = True
      continue
    if failing:
      m = CTEST_FAILED_RE.match(l)
      if m:
        out["failed_tests"].append({"name": m[2], "why": m[3]})
      elif l.strip():
        failing = False
  return out


def tests_text(t) -> str:
  if not t:
    return ""
  if t.get("total") is not None:
    return (f"{t['total']} tests passed" if not t["failed"] and t["exit"] == 0
            else f"{t['failed']} of {t['total']} tests failed" + (f" (exit code {t['exit']})" if not t["failed"] else ""))
  return "tests passed" if t["exit"] == 0 else f"tests failed (exit code {t['exit']})"


def missing_of(fingerprint: str | None) -> list[str]:
  return [l.split()[1] for l in (fingerprint or "").splitlines() if l.startswith("missing ")]


def fingerprint_lines(text: str) -> list[str]:
  """The lines of a fingerprint that count: not the host (login nodes differ), a path list without an entry twice."""
  out = []
  for l in text.splitlines():
    if l.strip() and not l.startswith("host "):
      if l.startswith("env ") and "=" in l:
        k, v = l.split("=", 1)
        l = k + "=" + ":".join(dict.fromkeys(v.split(":")))
      out.append(l)
  return out


def fingerprint_diff(then: str, now: str) -> list[str]:
  """Lines that differ (fingerprint_lines), - then, + now."""
  a, b = fingerprint_lines(then), fingerprint_lines(now)
  return [f"- {l}" for l in a if l not in b] + [f"+ {l}" for l in b if l not in a]


class PhaseFilter:
  """Lines of a log (in chunks) that belong to one phase: prep (checkout, clean, environment),
  configure (from [shipyard] configure (…)), build, install or test (from [shipyard] build, ...); None: all."""

  def __init__(self, phase=None):
    self.want, self.phase, self.pending = phase, "prep", ""

  def __call__(self, text: str, final=False) -> str:
    if not self.want:
      return text
    lines = (self.pending + text).split("\n")
    self.pending = "" if final else lines.pop()
    if final and lines and lines[-1] == "":
      lines.pop()  # (the end of the last line, not a line)
    out = []
    for line in lines:
      plain = STAMP_RE.sub("", ANSI_RE.sub("", line))
      self.phase = part_begun(plain) or self.phase
      if self.phase == self.want or (self.want == "configure" and re.match(r"\[shipyard\] configure: (skipped|none)", plain)):
        out.append(line + "\n")
    return "".join(out)
