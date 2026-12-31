"""What a job script launches (Verify): the script of a run as its job gets it, read as the shell reads it (nothing of it
is run): of each command with {launcher} the program, and every further one: what it is launched through (env, bash -c
'…; exec "$@"' --, numactl, a profiler, a wrapper script) and the words that are a path (one that is an executable file
on the machine is a program too: launched checks that there)."""

from __future__ import annotations
import bisect
import functools
import itertools
import posixpath
import re
from typing import NamedTuple

from ..studies import script_header_end
from ..studies.keys import ANY_PH

# A marked script: {launcher} is LAUNCH, the launch command, WRAP, the rank wrapper (resolve_run(mark=True)); before each
# word of the job script as written its line and which word of the line it is (mark_words)
LAUNCH, WRAP = "\x11", "\x12"
AT = re.compile("\x13(\\d+)[.](\\d+)\x14")
WRITTEN = re.compile(rf"(?:{ANY_PH.pattern}|\S)+")  # (a word as written: the spaces in {a * b} do not end it)
BARE = re.compile(r"(?:[A-Za-z_]\w*=)?(?:\$\(|[(\"'`])*(.*?)[;)&|\"'`]*", re.S)  # (that without the shell's signs around it: ( ) ; quotes)
ANY_VAR = re.compile(rf"{ANY_PH.pattern}|\$\w+|\$\{{\w+\}}")  # ({NAME}, $NAME: the word is written with it)
ENV_MARK = "\x00shipyard-env"  # (env_token's: {env}, {CODE.env})

PLAIN = re.compile(r"[^\s\\'\"`$;|&()<>]+")
OPS = re.compile(r";;&?|;&|&&|\|\||\|&|[;|&()]")
REDIR = re.compile(r"(?:\d+|\{\w+\})?(?:<<<|<<-?|<>|<&|>&|>>|>\||<|>)|&>>?")
DQ_PLAIN = re.compile(r'[^"\\`$]+')
ASSIGN = re.compile(r"([A-Za-z_]\w*)(?:\[[^\]]*\])?(\+?)=")
VAR = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)(\[[@*]\])?\})")
TILDE = re.compile(r"~[\w.-]*(?=/|$)")
BRACES = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")
PARAM = re.compile(r"\$(?:(\d)|\{(\w+)(?:\[(\d+)\])?(?:(:?[-=])(.*))?\})", re.S)  # ($1, ${NAME:-what it is if not set}, ${NAME[0]})
ARGS = re.compile(r"\$(?:([@*])|\{([@*])(?::([1-9]))?\})")  # ($@, ${@:2})
NAME = re.compile(r"[A-Za-z_]\w*")
FUNCTION = re.compile(r"[A-Za-z_][\w.:-]*")
MANY = 64  # (what a variable may be: more are not followed)

KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "}", "fi", "done", "time", "coproc"}
OPENS, CLOSES = {"if", "while", "until", "for", "select", "case"}, {"fi", "done", "esac"}
DECLARES = {"export", "declare", "typeset", "local", "readonly"}
SAYS = {"echo", "printf", ":", "true", "false", "logger", "cat", "test", "[", "[["}  # (a {launcher} in their words runs nothing)
THROUGH = {"exec", "command", "builtin", "eval", "time"}  # (of the shell: what follows is run)
BUILTINS = {*DECLARES, *SAYS, "cd", "source", ".", "ulimit", "umask", "set", "unset", "trap", "wait", "exit", "return", "shift",
            "read", "pwd", "type", "hash", "let", "shopt", "alias", "break", "continue", "kill", "jobs", "pushd", "popd",
            "module", "ml", "shipyard_capture"}
SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}

# Launch options: (with a value of their own, that may be a path, after a space), (with two), (without any); of the
# others a word that is no path is taken as the value
SRUN = (set("-n -N -c -t -p -A -J -o -e -i -w -x -m -G -q -D -C -d -B -F -L -M -r -S -T -W -b --output --error --input --chdir --nodelist "
            "--exclude --nodefile --export --export-file --prolog --epilog --task-prolog --task-epilog --bcast --container-image "
            "--container-mounts --container-workdir --environment --uenv --view --cpu-bind --gpu-bind --mem-bind --mpi --ntasks --nodes".split()),
        set(), set("-l --label -u --unbuffered -v --verbose -Q --quiet -k --no-kill -K -O --overcommit -s --oversubscribe -H --hold -I -X -Z "
                   "--disable-status -E --preserve-env --exclusive --overlap --exact --pty --contiguous --interactive --spread-job "
                   "--use-min-nodes --kill-on-bad-exit --multi-prog".split()))
MPIRUN = (set("-n -np --np -c -N -H -host --host -hosts -hostfile --hostfile -machinefile --machinefile -f -rf --rankfile -rankfile -wd -wdir "
              "--wdir -x -ppn -perhost --prefix --output-filename --bind-to -bind-to --map-by -map-by --rank-by -rank-by --npernode "
              "-npernode --cpus-per-proc --path -path --timeout --personality --launch-agent".split()),
          set("--mca -mca --gmca -gmca --prtemca --pmixmca -genv -env".split()),
          set("-q --quiet -v --verbose --oversubscribe -oversubscribe --nooversubscribe --allow-run-as-root --report-bindings --tag-output "
              "-tag-output --display-map --display-allocation --nolocal --use-hwthread-cpus --merge-stderr-to-stdout --bynode --byslot "
              "-genvall -l -prepend-rank --continuous --enable-recovery".split()))


class Through(NamedTuple):
  """How a program launches what follows it: valued: its options with a value after a space, flags: those without any,
  pos: the words of its own before it, sub: its first word is a command of its own (perf record), dash: -- before it."""
  valued: str = ""
  flags: str = ""
  pos: int = 0
  sub: bool = False
  dash: bool = False


WRAPPERS = {
  "env": Through("-u --unset -C --chdir", "-i - -v --ignore-environment"),
  "numactl": Through("-m --membind -N --cpunodebind -C --physcpubind -i --interleave -p --preferred -P", "-l --localalloc -b --balancing -a --all"),
  "taskset": Through("", "-c --cpu-list -a --all-tasks", pos=1), "chrt": Through("-T -P -D", "-b -f -i -o -r -d -R -a -v", pos=1),
  "nice": Through("-n --adjustment"), "ionice": Through("-c --class -n --classdata", "-t"),
  "stdbuf": Through("-i -o -e --input --output --error"), "timeout": Through("-k --kill-after -s --signal", "-v --verbose --foreground --preserve-status", pos=1),
  "time": Through("-f --format -o --output", "-p -v -a --verbose --append"), "nohup": Through(), "setsid": Through("", "-w -f -c"),
  "catchsegv": Through(), "unbuffer": Through("", "-p"), "strace": Through("-o -e -p -s -a -u -E -P -S -I -b", "-f -ff -c -C -t -tt -T -v -y -q -r"),
  "ltrace": Through("-o -e -p -s -a -u -n -l -x", "-f -c -C -t -S -r -i"),
  "perf": Through("-e --event -o --output -F --freq -c --count --call-graph -C --cpu -D -m -j -p -t -r --repeat -I -x -G", "-g -a -d -v -q -s -T -R -i", sub=True, dash=True),
  "valgrind": Through("", "-v -q -d"), "lldb": Through("-o -O -s -S -k -K", "-b --batch -Q", dash=True),
  **dict.fromkeys(("gdb", "cuda-gdb", "rocgdb", "gdb-oneapi"),
                  Through("-ex -x -iex -ix -d -eval-command -command --command --ex -cd --cd", "--args -args -batch --batch -q -quiet --quiet -nx --nx -n -return-child-result")),
  "nsys": Through("-b -c -d -e -f -k -m -n -o -p -q -s -t -w -x -y --output --trace --session --duration --delay --env-var --gpu-metrics-devices "
                  "--capture-range --mpi-impl --sample --cudabacktrace --cuda-graph-trace --export --stats --wait --kill", sub=True),
  "ncu": Through("-o --export --log-file -i --import --set --sections --section-folder --section-folder-recursive --metrics -k --kernel-name "
                 "--kernel-id -c --launch-count -s --launch-skip --mode --target-processes --config-file-path --filter-mode --csv-sep --replay-mode",
                 "-f --force-overwrite --csv --apply-rules --quiet"),
  **dict.fromkeys(("rocprofv3", "rocprof"), Through("-i --input -o --output-file -d --output-directory -m --timestamp --basenames --output-format "
                                                    "--pmc --kernel-include-regex --kernel-exclude-regex", "-r -s --sys-trace --runtime-trace --stats "
                                                    "--hip-trace --hsa-trace --kernel-trace --marker-trace --memory-copy-trace", dash=True)),
  **dict.fromkeys(("rocprof-sys-run", "rocprof-sys-sample", "rocprof-sys-instrument", "rocprof-sys-causal", "omnitrace", "omnitrace-run",
                   "omnitrace-sample", "omnitrace-instrument"), Through("-o --output -c --config -I -E -M -H -C -G -f -d -w", "-T -P -D -S", dash=True)),
  **dict.fromkeys(("rocprof-compute", "omniperf"), Through("-n --name -p --path -k -b -d --subpath", sub=True, dash=True)),
  **dict.fromkeys(("vtune", "advisor", "advixe-cl"), Through("-collect --collect -r -result-dir --result-dir -knob -k -data-limit", "-q -quiet -trace-mpi", dash=True)),
  **dict.fromkeys(("likwid-perfctr", "likwid-pin"), Through("-C -c -g -t -T -o -s -S -V", "-m -f -q -a")),
  "hpcrun": Through("-e --event -o --output -c -d", "-t --trace", dash=True), "tau_exec": Through("-T", "-io -memory -ebs -cuda", dash=True)}


def mark_words(text: str) -> str:
  """A job script with the mark of each word of its commands (its line, which of its words) before it."""
  lines = text.splitlines(keepends=True)
  for n in range(script_header_end(lines), len(lines)):
    if not lines[n].lstrip().startswith("#"):
      k = itertools.count()
      lines[n] = WRITTEN.sub(lambda m, n=n: f"\x13{n + 1}.{next(k)}\x14{m[0]}", lines[n])
  return "".join(lines)


def unmarked(text: str) -> str:
  """A marked text as it is without the marks."""
  return re.sub(f"{LAUNCH} ?", "", re.sub(f" {WRAP}|{WRAP} ?", "", AT.sub("", text)))


def written(lines: list[str], at, path: str) -> str:
  """A program (path: as the run has it) as the user wrote it: the word of the job script (its lines) its mark is of, or, in
  a text given to a shell, the one after it that becomes path; none: path."""
  ws = [BARE.fullmatch(m[0])[1] for m in WRITTEN.finditer(lines[at[0] - 1])] if 0 < at[0] <= len(lines) else []
  own = ws[at[1]] if at[1] < len(ws) else ""
  for w in sorted(ws[at[1]:], key=lambda w: w == "{launcher}" or w is not own and bool(VAR.fullmatch(w))):  # (that the launch command itself last)
    last, rx = 0, ""
    for m in ANY_VAR.finditer(w):
      rx, last = rx + re.escape(w[last:m.start()]) + ".+", m.end()
    if w and re.fullmatch(rx + re.escape(w[last:]), path, re.S):
      return w
  return own if own.startswith("$") and not own.startswith("$(") or not path or "{launcher}" in own else path


# the shell's words: where each ends
def closed(t: str, i: int) -> int:
  if i < 0:
    raise ValueError("a quote or bracket without its end")
  return i + 1


def dq_end(t: str, i: int) -> int:
  """The end of the "…" that begins at i."""
  i += 1
  while i < len(t):
    if m := DQ_PLAIN.match(t, i):
      i = m.end()
    elif t[i] == '"':
      return i + 1
    elif t[i] == "\\":
      i += 2
    else:
      i = dollar_end(t, i)
  return closed(t, -1)


def dollar_end(t: str, i: int) -> int:
  """The end of the $NAME, ${…}, $(…), `…` (or the $ alone) at i."""
  if t[i] == "`":
    j = i + 1
    while j < len(t) and t[j] != "`":
      j += 2 if t[j] == "\\" else 1
    return closed(t, j if j < len(t) else -1)
  if t.startswith("$(", i):
    return paren_end(t, i + 1)
  if t.startswith("${", i):
    j = i + 2
    while j < len(t) and t[j] != "}":
      j = t.find("'", j + 1) + 1 or len(t) if t[j] == "'" else dq_end(t, j) if t[j] == '"' else j + 2 if t[j] == "\\" else dollar_end(t, j) if t[j] in "$`" else j + 1
    return closed(t, j if j < len(t) else -1)
  m = VAR.match(t, i)
  return m.end() if m else i + 1


def paren_end(t: str, i: int) -> int:
  """The end of the ( … ) that begins at i."""
  depth = 0
  if t.startswith("((", i):  # ($(( … )): arithmetic, its << no here-document)
    for m in re.compile(r"[()]").finditer(t, i):
      depth += 1 if m[0] == "(" else -1
      if not depth:
        return m.end()
  for word, x, at in tokens(t, i, False) if not depth else ():
    depth += 0 if word else {"(": 1, ")": -1}.get(x, 0)
    if not depth and not word:
      return at + 1
  return closed(t, -1)


def word_end(t: str, i: int) -> int:
  """The end of the word that begins at i (i: none does)."""
  start = i
  while i < len(t):
    if m := PLAIN.match(t, i):
      i = m.end()
      continue
    c = t[i]
    if c == "\\":
      i += 2
    elif c == "'":
      i = closed(t, t.find("'", i + 1))
    elif c == '"':
      i = dq_end(t, i)
    elif c == "$" and t.startswith("$'", i):
      i += 2
      while i < len(t) and t[i] != "'":
        i += 2 if t[i] == "\\" else 1
      i = closed(t, i if i < len(t) else -1)
    elif c in "$`":
      i = dollar_end(t, i)
    elif c in "<>" and t.startswith("(", i + 1):  # (<(…): a file of what it prints)
      i = paren_end(t, i + 1)
    elif c == "(" and i > start and t[i - 1] in "=@?*+!":  # (NAME=( … ), a pattern)
      i = paren_end(t, i)
    else:
      break
  return min(i, len(t))


def tokens(t: str, i=0, begins=True):
  """The words and operators of a script from i on, (word?, text, where it begins): comments, redirections and here-documents left
  out, lines continued (a \\ at their end) one."""
  here = []  # (begins: a command does)
  while i < len(t):
    c = t[i]
    if c in " \t\r" or c == "\\" and t.startswith("\\\n", i):
      i += 1 if c != "\\" else 2
    elif c == "#":
      i = t.find("\n", i)
      i = len(t) if i < 0 else i
    elif c == "\n":
      i += 1
      for end, tabs in here:
        while i < len(t):
          j = t.find("\n", i)
          line, i = t[i:] if j < 0 else t[i:j], len(t) if j < 0 else j + 1
          if (line.lstrip("\t") if tabs else line) == end:
            break
      here, begins = [], True
      yield False, "\n", i - 1
    elif begins and t.startswith("((", i) and LAUNCH not in t[i:(j := paren_end(t, i))]:  # ((( … )): arithmetic, one word)
      yield True, t[i:j], i
      i, begins = j, False
    elif c in "<>" and t.startswith("(", i + 1):
      j = word_end(t, i)
      yield True, t[i:j], i
      i, begins = j, False
    elif m := REDIR.match(t, i):
      i = m.end()
      while t.startswith((" ", "\t", "\\\n"), i):
        i += 2 if t[i] == "\\" else 1
      j = word_end(t, i)
      if m[0].lstrip("0123456789") in ("<<", "<<-"):
        here.append(("".join(str(x[1]) for x in segments(t[i:j])), m[0].endswith("-")))
      i = max(j, i)
    elif m := OPS.match(t, i):
      i, begins = m.end(), True
      yield False, m[0], m.start()
    else:
      j = max(word_end(t, i), i + 1)
      yield True, t[i:j], i
      begins = begins and t[i:j] in KEYWORDS | {"for"}
      i = j


# A word in parts: ("t", text, quoted), ("v", NAME, quoted, as written, all of an array), ("~", "~user"), ("a", [the parts it
# may be: a variable with several values]), ("x", as written, quoted: known only when it runs); a "v" of ${NAME:-…}: also the
# parts it is if not set
def segments(raw: str) -> tuple:
  out, i, dq = [], 0, False

  def text(x, quoted):
    if x and out and out[-1][0] == "t" and out[-1][2] == quoted:
      out[-1] = ("t", out[-1][1] + x, quoted)
    elif x:
      out.append(("t", x, quoted))
  if m := TILDE.match(raw):
    out.append(("~", m[0]))
    i = m.end()
  while i < len(raw):
    c = raw[i]
    if c == '"':
      dq, i = not dq, i + 1
      if not out:  # ("": a word, if empty)
        out.append(("t", "", True))
    elif c == "'" and not dq:
      j = raw.index("'", i + 1)
      out.append(("t", raw[i + 1:j], True))
      i = j + 1
    elif c == "\\" and i + 1 < len(raw):
      if raw[i + 1] != "\n":
        text(raw[i + 1] if not dq or raw[i + 1] in '"\\$`' else raw[i:i + 2], True)
      i += 2
    elif c in "$`" and not (c == "$" and raw.startswith("$'", i)):
      m, j = VAR.match(raw, i), dollar_end(raw, i)
      if m:
        out.append(("v", m[1] or m[2], dq, m[0], bool(m[3])))
      elif j == i + 1 and (j == len(raw) or not re.match(r"[\d@*#?$!-]", raw[j])):  # (a $ alone)
        text("$", True)
      else:
        j = max(j, i + 2)
        out.append(("x", raw[i:j], dq))
      i = j
    elif c == "$" and not dq or c in "<>(" and not dq:  # ($'…', <(…), NAME=(…))
      j = word_end(raw, i) if c != "(" else paren_end(raw, i)
      if j == i:  # (a < in a ${NAME:-…})
        j = i + 1
      out.append(("x", raw[i:j], dq))
      i = j
    else:
      j = i + 1
      while j < len(raw) and raw[j] not in "\\\"'$`<>(":
        j += 1
      if not dq and BRACES.search(raw[i:j]):  # ({a,b}: several words)
        out.append(("x", raw[i:j]))
      else:
        text(raw[i:j], dq)
      i = j
  return tuple(out)


class Word(NamedTuple):
  segs: tuple
  at: tuple  # (its line, which word of it)


def text_of_word(w: Word) -> str | None:
  """What a word is, if the script alone says it."""
  return "".join(x[1] for x in w.segs) if all(x[0] == "t" for x in w.segs) else None


def shown(segs) -> str:
  """A word as a text (its quotes left out)."""
  return "".join(x[3] if x[0] == "v" else shown(x[1][0]) if x[0] == "a" else x[1] for x in segs)


def pathlike(w: Word) -> bool:
  s = shown(w.segs)
  return "/" in s and not s.startswith("-") and "://" not in s and "=" not in s.split("/")[0]


def alternatives(segs, most=256):
  """The words one may be (its variables with several values); None: more than most."""
  alts = [list(x[1]) if x[0] == "a" else [(x,)] for x in segs]
  out = [tuple(x for p in parts for x in p) for parts in itertools.islice(itertools.product(*alts), most + 1)]
  return out if len(out) <= most else None


def inner_scripts(raw: str) -> list[str]:
  """The scripts in a word's $(…), `…` and <(…)."""
  out, i, sq = [], 0, False
  while i < len(raw):
    if raw[i] == "'" and not sq and raw.count('"', 0, i) % 2 == 0:
      i = raw.find("'", i + 1) + 1 or len(raw)
    elif raw[i] == "\\":
      i += 2
    elif raw.startswith(("$(", "<(", ">("), i) or raw[i] == "`":
      j = dollar_end(raw, i) if raw[i] in "$`" else paren_end(raw, i + 1)
      out.append(raw[i + (2 if raw[i] != "`" else 1):j - 1])
      i = j
    else:
      i += 1
  return out


class Shell:
  """Where a command runs: the environments loaded before it ({CODE.env}), the variables the script set ({NAME: [what it may
  be: ([words], an array?)]; None: not known), those exported, how deep in if, for, after && … it is (what is set there may
  not be), cwd: the build's directory it went to (as parts; None: the run's), args: "$0" "$@" of a bash -c '…', of a
  function (None: not known), inner: in a bash -c '…' launched."""

  def __init__(self, envs=(), names=None, depth=0, args=None, inner=False, cwd=None, exported=()):
    self.envs, self.names, self.depth, self.args, self.inner, self.cwd = tuple(envs), dict(names or {}), depth, args, inner, cwd
    self.exported, self.groups = set(exported), []  # (groups: of each { open, if what is in it may not be run)

  def copy(self) -> Shell:
    sh = Shell(self.envs, self.names, self.depth, self.args, self.inner, self.cwd, self.exported)
    sh.groups = list(self.groups)
    return sh

  def set(self, name, values, more=False):
    """values: [([words], an array?)], or None. more: added to what it is (+=). In an if, a loop: it may be what it was before too."""
    was = self.names.get(name, [])
    if more and values is not None and was is not None:
      values = [added(w, v) for w in was or [((), v[1]) for v in values[:1]] for v in values]
    if values is None or self.depth and was is None:
      self.names[name] = None
    else:
      values = [*was, *(v for v in values if v not in was)] if self.depth else values
      self.names[name] = values if len(values) <= MANY else None


def added(was, value):
  """NAME+=…: an array's words, or text."""
  (a, array), (b, more) = was, value
  return ((*a, *b), True) if array or more else ((Word(sum((w.segs for w in (*a, *b)), ()), b[0].at if b else (0, 0)),), False)


def one_word(value) -> bool:
  """A variable's value that is one word and launches nothing by itself (a name, a number, a program's path)."""
  ws, array = value
  text = shown(ws[0].segs) if len(ws) == 1 and not array else ""
  return bool(text) and not re.search(rf"\s|^-|{LAUNCH}", text) and posixpath.basename(text) not in {*WRAPPERS, *SHELLS, *THROUGH}


def function(toks: list, j: int):
  """The function the tokens from j on define: (its name, the tokens its body begins and ends with, the one after it); None: none."""
  word = lambda k, *x: k < len(toks) and toks[k][0] and (not x or toks[k][1] in x)  # noqa: E731
  op = lambda k, x: k < len(toks) and not toks[k][0] and toks[k][1] == x  # noqa: E731
  named = word(j, "function")
  k = j + named
  if not word(k) or not FUNCTION.fullmatch(toks[k][1]):
    return None
  parens = op(k + 1, "(") and op(k + 2, ")")
  if not named and not parens:
    return None
  name, k = toks[k][1], k + (3 if parens else 1)
  while op(k, "\n"):
    k += 1
  if not word(k, "{") and not op(k, "("):
    return None
  first, depth, opens, closes = k, 0, *("{}" if word(k, "{") else "()")
  for k in range(first, len(toks)):
    w, x, _ = toks[k]
    if opens == "{" and not (w and (k == first or not toks[k - 1][0] or toks[k - 1][1] in KEYWORDS | CLOSES)):
      continue  # (a brace is one only where a command begins)
    depth += (x == opens) - (x == closes)
    if not depth:
      return name, first, k, k + 1
  return None


class Reader:
  """A marked script read: found: what it launches, in order ({at, word (a Word), kind: program, script (given to a shell),
  inner (a command of a bash -c '…'), arg (a word that is a path), envs, sets (PATH, LD_LIBRARY_PATH as the script sets
  them: (NAME, parts)), why (it cannot be looked for), bad (no program found: an error)}), launchers: the programs of the
  launch commands. builds: the directories of the run's builds."""

  def __init__(self, builds):
    self.builds, self.found, self.launchers, self.unused = tuple(b.rstrip("/") + "/" for b in builds), [], [], {}
    self.functions, self.called, self.calling, self.calls = {}, set(), [], 0  # ({NAME: (its text, where a place of it is)})
    self.launches, self.lost = 0, False  # (commands with {launcher}; a command whose program is not known)

  def read(self, t: str, at, sh: Shell):
    """Its commands, in order. at: where in the job script a place of t is."""
    toks = [*tokens(t), (False, "\n", len(t))]
    words, stack, ran, j, cond = [], [], False, 0, False  # (stack: the shells around a ( … ), None: a case; cond: after && or ||)
    pattern = False  # (of a case: its a|b) )
    while j < len(toks):
      if not words and (f := function(toks, j)):
        name, first, last, j = f
        start = toks[first][2] + 1
        self.functions[name] = t[start:toks[last][2]], lambda i, start=start, at=at: at(i + start)
        continue
      word, x, i = toks[j]
      j += 1
      if word:
        words.append((x, at(i)))
        continue
      first = next((w for w, _ in words if w not in KEYWORDS), "")
      if pattern and first != "esac":
        pattern, words = x != ")", []
        continue
      if words:
        sh.depth += cond
        ran = self.command(words, sh, cond) or ran
        sh.depth -= cond
      if words or x != "\n":
        cond = x in ("&&", "||")
      words = []
      if first == "case":
        stack.append(None)
        pattern = x != ")"
        continue
      if first == "esac" and stack and stack[-1] is None:
        stack.pop()
      pattern = x in (";;", ";&", ";;&") and bool(stack) and stack[-1] is None
      if x == "(":
        stack.append(sh)
        sh = sh.copy()
      elif x == ")" and stack and stack[-1] is not None:
        sh = stack.pop()
    return ran

  def command(self, raws: list, sh: Shell, cond=False) -> bool:
    """One command; whether it launches something (of a bash -c '…': runs a program). cond: only if the one before did, or did not."""
    while raws and raws[0][0] in KEYWORDS | CLOSES:
      w = raws[0][0]
      sh.depth = max(0, sh.depth + (w in OPENS) - (w in CLOSES))
      if w == "{":
        sh.groups.append(cond)
        sh.depth += cond
      elif w == "}" and sh.groups:
        sh.depth -= sh.groups.pop()
      raws = raws[2 if w == "time" and raws[1:] and raws[1][0] == "-p" else 1:]
    if not raws:
      return False
    first = raws[0][0]
    if ENV_MARK in first:
      sh.envs += (first,)
      return False
    if sums := [x for x, _ in raws[:2] if x.startswith("((")]:  # ((( i = 0 )), for (( i = 0; … )))
      sh.names.update(dict.fromkeys(re.findall(r"([A-Za-z_]\w*)\s*(?:[-+*/%]?=(?!=)|\+\+|--)", sums[0])))
      sh.depth += first == "for"
      return False
    if first in ("for", "select", "case"):
      sh.depth += 1
      if first != "case" and len(raws) > 1:
        ws = raws[3:] if len(raws) > 2 and raws[2][0] == "in" else [('"$@"', raws[0][1])]
        vs = [Word(s, w.at) for x in self.each(ws, sh) for w in self.words(ws, x) for s in alternatives(w.segs) or [(("x", "", False),)]]
        known = all(x[0] != "x" and not (x[0] == "t" and not x[2] and re.search(r"[*?\[]", x[1])) for w in vs for x in w.segs)  # (a pattern: of what is there then)
        sh.names[raws[1][0]] = [((w,), False) for w in dict.fromkeys(vs)] if known else None
      return False
    for raw, at in raws:  # (a {launcher}, or a function called, in a $(…), a <(…), `…`)
      for inner in inner_scripts(raw) if "(" in raw or "`" in raw else []:
        if LAUNCH in inner or any(re.search(rf"(?<![\w.-]){re.escape(f)}(?![\w.-])", inner) for f in self.functions):
          self.read(inner, lambda _, at=at: at, sh.copy())
    own, k = {}, 0  # (NAME=value before the command)
    declares = first in DECLARES
    if first in ("export", "declare", "typeset") and (first == "export" or any(re.match(r"-\w*x", x) for x, _ in raws)):
      sh.exported |= {m[0] for x, _ in raws[1:] if (m := NAME.match(x))}
    for k, (raw, at) in enumerate(raws):
      m = ASSIGN.match(raw)
      if not m and not (declares and (k == 0 or raw.startswith("-"))):
        break
      if m:
        own[m[1]] = (self.values(raw[m.end():], at, sh) if "[" not in m[0] else None, bool(m[2]), at,
                     LAUNCH in raw and not any(LAUNCH in x for x in inner_scripts(raw)))
      k += 1
    if k >= len(raws) or declares:  # (nothing but those)
      for n, (v, more, at, has) in own.items():
        sh.set(n, v, more)
        if has:
          self.unused[n] = at
      return False
    raws, first = raws[k:], raws[k][0]
    if first in ("read", "mapfile", "readarray", "getopts") or first == "printf" and raws[1:] and raws[1][0] == "-v":
      sh.names.update({raw: None for raw, _ in raws[1:] if NAME.fullmatch(raw)})
      return False
    if first == "unset":
      sh.names.update({raw: [((), False)] for raw, _ in raws[1:] if NAME.fullmatch(raw)})
      return False
    if first in ("shift", "set") and (first == "shift" or any(x == "--" for x, _ in raws)):
      ws = self.words(raws[1:], sh) if all(len(sh.names.get(n) or "") < 2 for n in sh.names) or first == "shift" else None
      if sh.depth or ws is None or first == "shift" and (sh.args is None or ws and not re.fullmatch(r"\d+", text_of_word(ws[0]) or "")):
        sh.args = None
      elif first == "shift":
        sh.args = [*sh.args[:1], *sh.args[1 + int(text_of_word(ws[0]) if ws else 1):]]
      else:
        sh.args = [Word((("t", "bash", True),), raws[0][1]), *ws[next(k for k, w in enumerate(ws) if text_of_word(w) == "--") + 1:]]
      return False
    ran = False
    for one in self.each(raws, sh):
      ran = self.simple(raws, own, one) or ran
    return ran

  def simple(self, raws, own: dict, sh: Shell) -> bool:
    """A command without what it sets (own), each of its variables one value."""
    ws = self.words(raws, sh)
    sets = {n: v for n, v in [*((n, sh.names.get(n)) for n in ("PATH", "LD_LIBRARY_PATH")),
                              *((n, v) for n, (v, *_) in own.items() if n in ("PATH", "LD_LIBRARY_PATH"))] if v and len(v) == 1 and len(v[0][0]) == 1}
    sets = tuple((n, v[0][0][0].segs) for n, v in sets.items() if all(x[0] in "tv~" for x in v[0][0][0].segs))
    here, ws = (sh, sets), after_capture(ws)
    if not ws:
      return False
    marked = next((w for w in ws if LAUNCH in shown(w.segs)), None)
    name = posixpath.basename(text_of_word(ws[0]) or "")
    self.lost = self.lost or ws[0].segs[:1] and ws[0].segs[0][0] == "x"
    if name in self.functions:
      return self.call(name, ws, sh, marked)
    if name == "cd":
      to = ws[1].segs if len(ws) == 2 else ()
      sh.cwd = to if (shown(to) + "/").startswith(self.builds) and all(x[0] == "t" for x in to) else None
      return False
    if name == "eval":
      return self.read(" ".join(shown(w.segs) for w in ws[1:]), lambda _: ws[0].at if not marked else marked.at, sh)
    if name == "trap" and marked:
      return self.read(shown(ws[1].segs), lambda _: marked.at, sh.copy())
    if any(text_of_word(w) == LAUNCH for w in ws):
      return self.launch(ws, here)
    if marked:  # (in a text: one the shell runs, else not launched)
      if name in SHELLS:
        return self.through(ws, here)
      if name not in SAYS and not any(LAUNCH in x for raw, _ in raws for x in inner_scripts(raw)):
        self.none(marked, here)
      return False
    if sh.inner:
      return self.through(ws, here, "inner")
    n, bad = len(self.found), dict(self.unused)  # (the shell launcher: a line that begins with a program of a build)
    if shown(ws[0].segs).startswith(self.builds) or sh.cwd and shown(ws[0].segs).startswith("./") or name in WRAPPERS or name in SHELLS:
      self.through(ws, here)
      if not any(x["kind"] in ("program", "inner") and not x["why"] and shown(x["word"].segs).startswith(self.builds) for x in self.found[n:]):
        del self.found[n:]
        self.unused = bad
    return len(self.found) > n

  def call(self, name, ws: list[Word], sh: Shell, marked) -> bool:
    """A function of the script called: what it launches with these words."""
    self.called.add(name)
    self.calls += 1
    if name in self.calling:
      return False
    if self.calls > 1000:
      raise ValueError("its functions are called too often to follow")
    args, n, lost, self.lost = sh.args, self.launches, self.lost, False
    sh.args = ws
    self.calling.append(name)
    ran = self.read(*self.functions[name], sh)
    self.calling.pop()
    sh.args = args
    if marked and self.launches == n and self.lost:
      self.none(marked, (sh, ()))
    self.lost = self.lost or lost
    return ran

  def each(self, raws, sh: Shell) -> list[Shell]:
    """The shell once for each of what the variables in these words may be together (where it matters: one that is no word of its own)."""
    used = {n: sh.names[n] for raw, _ in raws for n in re.findall(r"\$\{?([A-Za-z_]\w*)", raw) if len(sh.names.get(n) or ()) > 1}
    used = {n: vs for n, vs in used.items() if not all(map(one_word, vs)) or any(re.search(rf"\$\{{{n}[^}}]", raw) for raw, _ in raws)}
    out = []
    for vs in itertools.islice(itertools.product(*used.values()), MANY + 1) if used else ():
      out.append(sh.copy())
      out[-1].names.update(zip(used, ([v] for v in vs)))
    if len(out) > MANY:
      out = [sh.copy()]
      out[0].names.update(dict.fromkeys(used))
    return out or [sh]

  def values(self, raw: str, at, sh: Shell):
    """What a variable is as the script sets it: [([words], an array?)]; None: not known before it runs."""
    out = []
    for one in self.each([(raw, at)], sh):
      if raw.startswith("("):
        ws = self.words([(x, at) for word, x, _ in tokens(raw[1:-1]) if word], one)
      else:
        ws = self.words([(raw, at)], one, split=False) or [Word((), at)]
      alts = [alternatives(w.segs, MANY) for w in ws]
      if any(x[0] == "x" for w in ws for x in w.segs) or None in alts:
        return None
      out += [(tuple(Word(s, w.at) for s, w in zip(parts, ws)), raw.startswith("(")) for parts in itertools.islice(itertools.product(*alts), MANY + 1)]
    return list(dict.fromkeys(out)) if len(out) <= MANY else None

  def words(self, raws, sh: Shell, split=True) -> list[Word]:
    """Words with the variables the script set in them, and "$0" "$@"."""
    out = []
    for raw, at in raws:
      if sh.args is not None and (m := ARGS.fullmatch(raw.strip('"'))):
        mine = sh.args[int(m[3] or 1):]
        if split and not (raw[0] == '"' and (m[1] or m[2]) == "*"):
          out += mine
        elif mine:
          out.append(Word(tuple(x for k, w in enumerate(mine) for x in ([("t", " ", True)] if k else []) + list(w.segs)), at))
        continue
      cur = []
      if sh.args and (m := PARAM.fullmatch(raw.strip('"'))) and (m[1] or m[2]).isdigit() and 0 < int(m[1] or m[2]) < len(sh.args):  # ($1: where it is given)
        at = sh.args[int(m[1] or m[2])].at
      for x in segments(raw):
        part = self.variable(x, sh, at)
        if isinstance(part, list):
          cur += part
          continue
        ws, array, quoted = part
        if array and (x[0] == "v" and x[4]):
          for w in ws[:-1]:
            out.append(Word(tuple([*cur, *w.segs]), at))
            cur = []
          cur += ws[-1].segs if ws else ()
        elif quoted or not split:  # ("$NAME")
          cur += [(s[0], s[1], True, *s[3:]) if s[0] in "tv" else s for s in (ws[0].segs if ws else ())]
        else:
          for n, w in enumerate(ws if not array else ws[:1]):
            if n and cur:
              out.append(Word(tuple(cur), at))
              cur = []
            for s in w.segs:  # ($NAME: at its spaces several words)
              parts = re.split(r"\s+", s[1]) if s[0] == "t" else [None]
              for j, p in enumerate(parts):
                if j and cur:
                  out.append(Word(tuple(cur), at))
                  cur = []
                if p is None:
                  cur.append(s)
                elif p:
                  cur.append(("t", p, True))
      if cur:
        out.append(Word(tuple(cur), at))
    return out

  def variable(self, x: tuple, sh: Shell, at):
    """What a part of a word is: [the part it is], or what it stands for: (words, an array?, quoted: not to be split)."""
    m = PARAM.fullmatch(x[1]) if x[0] == "x" else None
    if x[0] != "v" and not m:
      return [x]
    name, dq, unknown = m[1] or m[2] if m else x[1], x[2], [("x", x[1] if m else x[3], x[2])]
    index, op, default = (m[3], m[4], m[5]) if m else (None, None, None)
    if name.isdigit():
      if sh.args is None:
        return unknown
      ws, array = tuple(sh.args[int(name):int(name) + 1]), False
    elif name in sh.names:
      self.unused.pop(name, None)
      opts = sh.names[name]
      if not opts or len(opts) > 1 and not all(map(one_word, opts)):
        return unknown
      if len(opts) > 1:
        return [("a", tuple(ws[0].segs for ws, _ in opts))]
      ws, array = opts[0]
      if index:
        ws, array = ws[int(index):int(index) + 1], False
    elif not op or index:
      return unknown if m else [x]
    else:  # (of the environment: what it is there, or what is written)
      ds = self.words([(default, at)], sh, split=not dq)
      if any(y[0] in "xa" for w in ds for y in w.segs):
        return unknown
      if len(ds) > 1:
        return ds, False, False
      return [("v", name, dq, x[1], False, ds[0].segs if ds else ())]
    if op and not "".join(shown(w.segs) for w in ws):
      return self.words([(default, at)], sh, split=not dq), False, dq
    return ws, array, dq

  def launch(self, ws: list[Word], here) -> bool:
    """A command with {launcher}: what it runs the launcher through, the launcher, the programs launched."""
    self.launches += 1
    k = next(k for k, w in enumerate(ws) if text_of_word(w) == LAUNCH)
    mark, pre, ws = ws[k], after_capture(ws[:k]), ws[k + 1:]
    if pre and text_of_word(pre[0]) in SAYS:
      return False
    while pre and (text_of_word(pre[0]) in THROUGH or [x[0] for x in pre[0].segs] == ["v"]):  # ($TIMER {launcher} …: no word if not set)
      pre = pre[1:]
    if pre:  # (run by the job's shell: may be a function of the environment's)
      self.through(pre, here, "inner")
    k = next((k for k, w in enumerate(ws) if text_of_word(w) == WRAP), 0)
    cmd, ws, name = ws[:k], ws[k + 1:], ""
    while cmd and ASSIGN.match(shown(cmd[0].segs)):
      cmd = cmd[1:]
    if cmd:
      n = len(self.found)
      self.through(cmd, here, args=False)
      mine, self.found[n:] = self.found[n:n + 1], self.found[n + 1:]  # (the first: the launcher, shown of its own)
      self.launchers += [x for x in mine if not any(y["word"].segs == x["word"].segs and y["envs"] == x["envs"] for y in self.launchers)]
      name = posixpath.basename(shown((self.found[n:] or mine)[-1]["word"].segs)) if mine else ""
    segs = [list(seg) for colon, seg in itertools.groupby(ws, lambda w: text_of_word(w) == ":") if not colon]  # (srun … a : … b)
    for seg in segs or [[]]:
      if any(text_of_word(w) == "--multi-prog" for w in seg):
        self.none(mark, here, "the programs are in a file (--multi-prog): not looked for")
      elif not self.through(skip(seg, *(MPIRUN if re.search("mpi|prte", name) else SRUN)), here):
        self.none(mark, here)
    return True

  def none(self, w: Word, here, why="no program found after {launcher}"):
    self.found.append({"at": w.at, "word": Word((), w.at), "kind": "program", "envs": here[0].envs, "sets": (), "why": why, "bad": True})

  def through(self, ws: list[Word], here, kind="program", args=True) -> bool:
    """The program a command begins with, and what it launches; whether there is one."""
    while ws and ASSIGN.match(shown(ws[0].segs)):
      ws = ws[1:]
    while ws and text_of_word(ws[0]) in THROUGH - {"time", "eval"}:
      ws = skip(ws[1:], {"-a"}, (), {"-p", "-v", "-c", "-l"})
    if not ws:
      return False
    first = text_of_word(ws[0])
    if kind == "inner" and first in BUILTINS | {"eval"}:
      return False
    if [x[0] for x in ws[0].segs] == ["v"] and not ws[0].segs[0][2] and ws[1:] and shown(ws[1].segs).startswith(self.builds):  # ($OPTS {prefix}/…)
      self.add(ws[0], "arg", here)
      return self.through(ws[1:], here, kind, args)
    name, rest = posixpath.basename(first or ""), ws[1:]
    self.add(ws[0], kind, here)
    if name in SHELLS:
      return self.shell(ws, here, args)
    if how := WRAPPERS.get(name):
      rest = skip(rest, set(how.valued.split()), (), set(how.flags.split()), how.dash)
      if how.sub and rest and not (how.dash and any(text_of_word(w) == "--" for w in ws)):
        rest = skip(rest[1:], set(how.valued.split()), (), set(how.flags.split()))
      if rest[how.pos:]:
        return self.through(rest[how.pos:], here, kind, args)
    for w in rest if args else ():
      if pathlike(w):
        self.add(w, "arg", here)
    return True

  def shell(self, ws: list[Word], here, args) -> bool:
    """bash and the like: the programs of its -c '…' (its "$@": the words after it), or the script it is given."""
    rest, run = ws[1:], False
    while rest and (o := text_of_word(rest[0])) and o.startswith(("-", "+")):
      rest = rest[1:]
      if o == "--":
        break
      run = run or bool(re.fullmatch(r"-\w*c\w*", o))
      if re.fullmatch(r"[-+]\w*[oO]|--rcfile|--init-file", o):  # (-euo pipefail)
        rest = rest[1:]
    if run and rest:
      script, sh = shown(rest[0].segs), here[0]
      try:
        ran = self.read(script, lambda _: rest[0].at, Shell(sh.envs, {n: v for n, v in sh.names.items() if n in sh.exported}, cwd=sh.cwd, inner=True,
                                                            args=rest[1:] or [Word((("t", "bash", True),), rest[0].at)]))
      except ValueError:
        return False
      return ran or not re.search(r"\$\{?[@*]", script)
    if rest:
      self.add(rest[0], "script", here)
      for w in rest[1:] if args else ():
        if pathlike(w):
          self.add(w, "arg", here)
    elif args and not run:  # (bash <<EOF, … | bash)
      self.none(ws[0], here, "what it runs is given on its input: not looked for")
    return True

  def add(self, w: Word, kind: str, here):
    """A word launched, or (kind arg) one that is a path: each it may be."""
    for segs in alternatives(w.segs) or [(("x", shown(w.segs), False),)]:
      s, why = shown(segs), None
      if not s:
        continue
      if any(x[0] == "x" for x in segs):
        why = "known only when it runs: it cannot be checked"
      elif ("/" in s or kind == "script") and next(x[0] for x in segs if x[1]) == "t" and not s.startswith(("/", "\x00")):
        if here[0].cwd:  # (after a cd into a build's directory)
          segs = (*here[0].cwd, ("t", "/" + s.removeprefix("./"), True))
        else:
          why = "a path relative to the run's directory (it does not exist before the run)"
      if why and kind == "arg":
        continue
      self.found.append({"at": w.at, "word": Word(segs, w.at), "kind": kind, "envs": here[0].envs, "sets": here[1], "why": why,
                         "bad": why is not None and why.startswith("known")})


def after_capture(ws: list[Word]) -> list[Word]:
  """The words after shipyard_capture's own."""
  if not ws or text_of_word(ws[0]) != "shipyard_capture":
    return ws
  ws = skip(ws[1:], {"-f"}, (), {"-o", "-e", "-b", "-a", "-t", "-u"})
  return ws


def skip(ws: list[Word], valued, two, flags, dash=False) -> list[Word]:
  """The words after the options (and NAME=value) at the beginning: valued: those with a value, two: with two, flags:
  without any; of the others the next word is the value unless it is a path, or nothing is left. dash: after a --."""
  if dash:
    k = next((k for k, w in enumerate(ws) if text_of_word(w) == "--"), None)
    if k is not None:
      return ws[k + 1:]
  guess = None
  while ws:
    o = text_of_word(ws[0])
    if ASSIGN.match(shown(ws[0].segs)):
      ws = ws[1:]
      continue
    if o == "--":
      return ws[1:]
    if not shown(ws[0].segs).startswith("-") or o == "-" and o not in flags:
      return ws
    ws, o = ws[1:], o or ""
    if not ws or "=" in o or o in flags:
      continue
    if o in two:
      ws = ws[2:]
    elif o in valued:
      ws = ws[1:]
    elif re.match(r"-(\d|[A-Za-z]\d)", o) or o[:2] in valued and not o.startswith("--"):  # (-n4, -oL)
      continue
    elif not shown(ws[0].segs).startswith("-") and not pathlike(ws[0]):
      guess = ws
      ws = ws[1:]
  return guess if guess and not re.fullmatch(r"[\d.,:x-]+", shown(guess[0].segs)) else []  # (--an-option prog: prog)


@functools.lru_cache(maxsize=256)  # (the same script of many runs, and each time the page asks)
def launched(text: str, builds: tuple) -> tuple[list[dict], list[dict]]:
  """What a marked script of a run launches: (Reader.found, each once; Reader.launchers). builds: the directories of its
  builds ({prefix}, {build}, {src}, of each code)."""
  out, offs, ats, n, last = [], [0], [(1, 0)], 0, 0
  for m in AT.finditer(text):
    out.append(text[last:m.start()])
    n += m.start() - last
    last = m.end()
    offs.append(n)
    ats.append((int(m[1]), int(m[2])))
  out.append(text[last:])
  text = "".join(out)
  lines = text.splitlines(keepends=True)
  head = len("".join(lines[:script_header_end(lines)]))
  at = lambda i: ats[bisect.bisect_right(offs, i + head) - 1]  # noqa: E731
  r = Reader(builds)
  try:
    sh = Shell()
    r.read(text[head:], at, sh)
    for name, (body, where) in list(r.functions.items()):  # (one called in a way not seen: trap, xargs …)
      if name not in r.called and LAUNCH in body and len(re.findall(rf"(?<![\w.-]){re.escape(name)}(?![\w.-])", text)) > 1:
        r.read(body, where, sh)
  except ValueError as e:
    raise ValueError(f"the job script cannot be read as the shell does: {e}") from None
  for a in r.unused.values():  # (NAME="{launcher}" that no command uses)
    r.none(Word((), a), (Shell(), ()))
  seen, found = set(), []
  for x in sorted(r.found, key=lambda x: x["kind"] == "arg"):  # (a program given as a word too: once)
    key = (x["word"].segs if not x["bad"] else x["at"], x["envs"], x["sets"], x["why"])
    if key not in seen:
      seen.add(key)
      found.append(x)
  return found, r.launchers
