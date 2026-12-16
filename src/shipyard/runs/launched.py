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
ENV_MARK = "\x00shipyard-env"  # (env_token's: {env}, {CODE.env})

PLAIN = re.compile(r"[^\s\\'\"`$;|&()<>]+")
OPS = re.compile(r";;&?|;&|&&|\|\||\|&|[;|&()]")
REDIR = re.compile(r"(?:\d+|\{\w+\})?(?:<<<|<<-?|<>|<&|>&|>>|>\||<|>)|&>>?")
DQ_PLAIN = re.compile(r'[^"\\`$]+')
ASSIGN = re.compile(r"([A-Za-z_]\w*)(?:\[[^\]]*\])?(\+?)=")
VAR = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)(\[[@*]\])?\})")
TILDE = re.compile(r"~[\w.-]*(?=/|$)")
BRACES = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")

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
  for w in sorted(ws[at[1]:], key=lambda w: w == "{launcher}"):  # (that the launch command itself last)
    last, rx = 0, ""
    for m in ANY_PH.finditer(w):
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
# may be: a variable with several values]), ("x", as written: known only when it runs)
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
        out.append(("x", raw[i:j]))
      i = j
    elif c == "$" and not dq or c in "<>(" and not dq:  # ($'…', <(…), NAME=(…))
      j = word_end(raw, i) if c != "(" else paren_end(raw, i)
      out.append(("x", raw[i:j]))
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


def inner_scripts(raw: str) -> list[str]:
  """The scripts in a word's $(…) and `…`."""
  out, i, sq = [], 0, False
  while i < len(raw):
    if raw[i] == "'" and not sq and raw.count('"', 0, i) % 2 == 0:
      i = raw.find("'", i + 1) + 1 or len(raw)
    elif raw[i] == "\\":
      i += 2
    elif raw.startswith("$(", i) or raw[i] == "`":
      j = dollar_end(raw, i)
      out.append(raw[i + (2 if raw[i] == "$" else 1):j - 1])
      i = j
    else:
      i += 1
  return out


class Shell:
  """Where a command runs: the environments loaded before it ({CODE.env}), the variables the script set ({NAME: [what it may
  be: ([words], an array?)]; None: not known}), how deep in if, for … it is."""

  def __init__(self, envs=(), names=None, depth=0):
    self.envs, self.names, self.depth = tuple(envs), dict(names or {}), depth

  def copy(self) -> Shell:
    return Shell(self.envs, self.names, self.depth)

  def set(self, name, value, more=False):
    """value: ([words], an array?), or None. In an if, a loop: it may be what it was before too."""
    was = self.names.get(name, [])
    if value is None or more:
      self.names[name] = None
    elif self.depth and was:
      self.names[name] = was if value in was or len(was) > 63 else [*was, value]
    elif name not in self.names or not self.depth:
      self.names[name] = [value]


class Reader:
  """A marked script read: found: what it launches, in order ({at, word (a Word), kind: program, script (given to a shell),
  inner (a command of a bash -c '…'), arg (a word that is a path), envs, sets (PATH, LD_LIBRARY_PATH as the script sets
  them: (NAME, parts)), why (it cannot be looked for), bad (no program found: an error)}), launchers: the programs of the
  launch commands. builds: the directories of the run's builds."""

  def __init__(self, builds):
    self.builds, self.found, self.launchers, self.unused = tuple(b.rstrip("/") + "/" for b in builds), [], [], {}

  def read(self, t: str, at, sh: Shell, args=None):
    """Its commands, in order. at: where in the job script a place of t is. args: of a bash -c '…': its "$0" "$@"."""
    words, stack, ran = [], [], False
    for word, x, i in itertools.chain(tokens(t), [(False, "\n", len(t))]):
      if word:
        words.append((x, at(i)))
        continue
      first = next((w for w, _ in words if w not in KEYWORDS), "")
      ran = self.command(words, sh, args) or ran
      words = []
      if first == "case":
        stack.append(None)
      elif first == "esac" and stack and stack[-1] is None:
        stack.pop()
      if x == "(":
        stack.append(sh)
        sh = sh.copy()
      elif x == ")" and stack and stack[-1] is not None:
        sh = stack.pop()
    return ran

  def command(self, raws: list, sh: Shell, args) -> bool:
    """One command; whether it launches something (of a bash -c '…': runs a program)."""
    while raws and raws[0][0] in KEYWORDS | CLOSES:
      sh.depth = max(0, sh.depth + (raws[0][0] in OPENS) - (raws[0][0] in CLOSES))
      raws = raws[2 if raws[0][0] == "time" and raws[1:] and raws[1][0] == "-p" else 1:]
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
      if first != "case" and len(raws) > 3 and raws[2][0] == "in":
        vs = [w for w in self.words(raws[3:], sh, args)]
        sh.names[raws[1][0]] = [((w,), False) for w in vs] if all(x[0] not in "xa" for w in vs for x in w.segs) else None
      elif first != "case" and len(raws) > 1:
        sh.names[raws[1][0]] = None
      return False
    for raw, at in raws:  # (a {launcher} in a $(…), and in a text: of a variable, of a shell)
      for inner in inner_scripts(raw) if LAUNCH in raw and "$(" in raw or "`" in raw else []:
        if LAUNCH in inner:
          self.read(inner, lambda _, at=at: at, sh.copy())
    own, k = {}, 0  # (NAME=value before the command)
    declares = first in DECLARES
    for k, (raw, at) in enumerate(raws):
      m = ASSIGN.match(raw)
      if not m and not (declares and (k == 0 or raw.startswith("-"))):
        break
      if m:
        own[m[1]] = (self.value(raw[m.end():], at, sh, args), bool(m[2] or "[" in m[0]), at, LAUNCH in raw and not any(LAUNCH in x for x in inner_scripts(raw)))
      k += 1
    if k >= len(raws) or declares:  # (nothing but those)
      for n, (v, more, at, has) in own.items():
        sh.set(n, v, more)
        if has:
          self.unused[n] = at
      return False
    if first == "read":
      sh.names.update({raw: None for raw, _ in raws[1:] if re.fullmatch(r"[A-Za-z_]\w*", raw)})
      return False
    ws = self.words(raws[k:], sh, args)
    sets = {n: v for n, v in [*((n, (sh.names.get(n) or [None])[0] if len(sh.names.get(n) or ()) == 1 else None) for n in ("PATH", "LD_LIBRARY_PATH")),
                              *((n, v) for n, (v, *_) in own.items() if n in ("PATH", "LD_LIBRARY_PATH"))] if v and len(v[0]) == 1}
    sets = tuple((n, v[0][0].segs) for n, v in sets.items() if all(x[0] in "tv~" for x in v[0][0].segs))
    here = (sh, sets)
    if any(text_of_word(w) == LAUNCH for w in ws):
      return self.launch(ws, here)
    if marked := next((w for w in ws if LAUNCH in shown(w.segs)), None):  # (in a text: one the shell runs, else not launched)
      name = posixpath.basename(text_of_word(ws[0]) or "")
      if name == "eval":
        return self.read(" ".join(shown(w.segs) for w in ws[1:]), lambda _: marked.at, sh)
      if name in SHELLS:
        return self.through(ws, here)
      if name not in SAYS and not any(LAUNCH in x for raw, _ in raws for x in inner_scripts(raw)):
        self.none(marked, here)
      return False
    if args is not None:
      return self.through(ws, here, "inner")
    n, bad = len(self.found), dict(self.unused)  # (the shell launcher: a line that begins with a program of a build)
    ws = after_capture(ws)
    name = posixpath.basename(text_of_word(ws[0]) or "") if ws else ""
    if ws and shown(ws[0].segs).startswith(self.builds) or name in WRAPPERS or name in SHELLS:
      self.through(ws, here)
      if not any(x["kind"] in ("program", "inner") and not x["why"] and shown(x["word"].segs).startswith(self.builds) for x in self.found[n:]):
        del self.found[n:]
        self.unused = bad
    return len(self.found) > n

  def value(self, raw: str, at, sh: Shell, args):
    """A variable's value as the script sets it: ([words], an array?); None: not known before it runs."""
    if raw.startswith("("):
      ws = self.words([(x, at) for word, x, _ in tokens(raw[1:-1]) if word], sh, args)
    else:
      ws = self.words([(raw, at)], sh, args, split=False) or [Word((), at)]
    return None if any(x[0] in "xa" for w in ws for x in w.segs) else (tuple(ws), raw.startswith("("))

  def words(self, raws, sh: Shell, args=None, split=True) -> list[Word]:
    """Words with the variables the script set in them; "$0" "$@" of a bash -c '…': args."""
    out = []
    for raw, at in raws:
      if args is not None and raw.strip('"') in ("$@", "$*", "${@}", "${*}"):
        out += args[1:]
        continue
      cur = []
      for x in segments(raw):
        if x[0] == "x" and x[1] in ("$0", "${0}") and args:
          cur += args[0].segs
        elif x[0] != "v" or x[1] not in sh.names:
          cur.append(x)
        elif not sh.names[x[1]]:
          cur.append(("x", x[3]))
        else:
          self.unused.pop(x[1], None)
          opts = sh.names[x[1]]
          if len(opts) > 1:
            cur.append(("a", tuple(ws[0].segs for ws, _ in opts if ws)))
            continue
          ws, array = opts[0]
          if array and x[4]:
            for w in ws[:-1]:
              out.append(Word(tuple([*cur, *w.segs]), at))
              cur = []
            cur += ws[-1].segs if ws else ()
          elif x[2] or not split:  # ("$NAME")
            cur += [(s[0], s[1], True, *s[3:]) if s[0] in "tv" else s for s in (ws[0].segs if ws else ())]
          else:
            for s in ws[0].segs if ws else ():  # ($NAME: at its spaces several words)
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

  def launch(self, ws: list[Word], here) -> bool:
    """A command with {launcher}: what it runs the launcher through, the launcher, the programs launched."""
    k = next(k for k, w in enumerate(ws) if text_of_word(w) == LAUNCH)
    mark, pre, ws = ws[k], after_capture(ws[:k]), ws[k + 1:]
    if pre and text_of_word(pre[0]) in SAYS:
      return False
    while pre and (text_of_word(pre[0]) in THROUGH or [x[0] for x in pre[0].segs] == ["v"]):  # ($TIMER {launcher} …: no word if not set)
      pre = pre[1:]
    if pre:
      self.through(pre, here)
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
      if o in ("-o", "-O", "+o", "+O", "--rcfile", "--init-file"):
        rest = rest[1:]
    if run and rest:
      script = shown(rest[0].segs)
      try:
        ran = self.read(script, lambda _: rest[0].at, Shell(here[0].envs), rest[1:] or [Word((("t", "bash", True),), rest[0].at)])
      except ValueError:
        return False
      return ran or not re.search(r"\$\{?[@*]", script)
    if rest:
      self.add(rest[0], "script", here)
      for w in rest[1:] if args else ():
        if pathlike(w):
          self.add(w, "arg", here)
    return True

  def add(self, w: Word, kind: str, here):
    """A word launched, or (kind arg) one that is a path: each it may be."""
    alts = [list(x[1]) if x[0] == "a" else [(x,)] for x in w.segs]
    if len(list(itertools.islice(itertools.product(*alts), 257))) > 256:
      alts = [[(("x", shown(w.segs)),)]]
    for parts in itertools.product(*alts):
      segs = tuple(x for p in parts for x in p)
      s, why = shown(segs), None
      if not s:
        continue
      if any(x[0] == "x" for x in segs):
        why = "known only when it runs: it cannot be checked"
      elif "/" in s and segs[0][0] == "t" and not s.startswith(("/", "\x00")):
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
    r.read(text[head:], at, Shell())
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
