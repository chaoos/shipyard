"""shipyard_capture: a command of a job script with its stdout and/or stderr in a file, each line marked as one or
the other (out| err|) and, if asked, timed (seconds since the run started).

    shipyard_capture -f FILE [-o | -e | -b] [-a] [-t] [-u] -- COMMAND [ARGS…]

A shell function shipyard adds to a run's job script when the script uses it (else the script is as written). A
small perl program reads the command's streams (named pipes) and writes the file: -o or -e alone without -t, exactly
as > FILE or 2> FILE would; -b (the default): both, each line marked; -t: each line begins with its time. Without
perl on the node: plain redirects (> FILE, 2> FILE, > FILE 2>&1; >> with -a), no marks, no times.
Each call is recorded in the run's shipyard.capture (start, end, exit code, the file, how): the run view shows a
capture file without these marks: its times beside its lines, stderr's lines red; Post-process reads it as any file."""

from __future__ import annotations
import posixpath
import re
import shlex

MANIFEST = "shipyard.capture"  # (in the run's directory: a line per start and end of each call)
SYNOPSIS = "shipyard_capture -f FILE [-o | -e | -b] [-a] [-t] [-u] -- COMMAND [ARGS…]"
FLAGS = {"o": "out", "e": "err", "b": "both", "a": "append", "t": "timestamp", "u": "unbuffered"}
# what the reader puts before a line of the file (-t: its time; -b: its stream, out+| err+| the rest of one broken), as
# the attempt's view (lib/logline.js) takes it off
CAPTURE_RE = re.compile(r"^(?:(\d+\.\d+) )?(?:(out|err)(\+?)\| )?")

# the name where a command begins: at the start of a line, after ; & | ( ) { } !, or then, do, else, time
CALL_RE = re.compile(r"(?:^|[;&|(){}!]|\b(?:then|do|else|time)\b)\s*shipyard_capture(?=\s|$)")
DEFINE_RE = re.compile(r"(?:^|[;&|(){}\s])(?:function\s+shipyard_capture\b|shipyard_capture\s*\(\s*\))")

# The reader: args FILE MODE (o, e, b) TIMES (1 or "") T0 (the run's start, s) DIR (its pipes o and e; DIR/done: the
# command has ended). -o or -e without times: what arrives, as it is (the same bytes as a plain redirect); else a line
# at a time, each with its time (of its first byte) and its stream: another stream's output writes a line begun so far
# as a line of its own, its rest continuing on the next (out+| err+|), as 2>&1 would have it in between. It ignores TERM,
# HUP and INT (a time limit: it writes what still comes), ends at the end of the streams, or 2 s after the command
# ended without more (something it started still holds them). A write that fails: said once, the rest read and dropped
# (the command never waits on it). Both streams in one read (written within the same moment): out first, err
# then (two pipes have no common order). The time: Time::HiRes's; without it (Red Hat's perl has it in a package of its own, not
# installed on jureca) the kernel's gettimeofday, by its number there. Without args: whether it can run here (its exit code).
READER_PL = r'''use strict; use warnings; use IO::Select;
my $hires = eval { require Time::HiRes; 1 };
my $call = $hires ? 0 : {x86_64 => 96, aarch64 => 169, ppc64le => 78}->{(split " ", `uname -m`)[0] // ""};
sub now { return Time::HiRes::time() if $hires; my $t = "\0" x 16; syscall($call, $t, 0) == 0 or die "shipyard_capture: no time: $!\n"; my ($s, $us) = unpack("q2", $t); return $s + $us / 1e6; }
if (!@ARGV) { exit(defined $call && abs(now() - time) < 5 ? 0 : 1); }
$SIG{TERM} = $SIG{HUP} = $SIG{INT} = "IGNORE";
my ($file, $mode, $ts, $t0, $dir) = @ARGV;
my @ss = $mode eq "o" ? ("o") : $mode eq "e" ? ("e") : ("o", "e");
my (%fh, %of, %buf, %at, %cont);
for my $s (@ss) { open($fh{$s}, "<", "$dir/$s") or die "shipyard_capture: $dir/$s: $!\n"; binmode $fh{$s}; $of{fileno $fh{$s}} = $s; $buf{$s} = ""; $cont{$s} = 0; }
open(my $out, ">>", $file) or die "shipyard_capture: $file: $!\n"; binmode $out;
my $plain = !$ts && $mode ne "b"; my %name = (o => "out", e => "err"); my $bad = 0;
sub put { my $w = shift; return if $bad; while (length $w) { my $n = syswrite($out, $w); if (!defined $n) { print STDERR "shipyard_capture: $file: $!\n"; $bad = 1; return; } substr($w, 0, $n, ""); } }
sub head { my ($s, $t) = @_; my $h = $ts ? sprintf("%.3f ", $t - $t0) : ""; $h .= $name{$s} . ($cont{$s} ? "+" : "") . "| " if $mode eq "b"; return $h; }
sub part { my ($s, $more) = @_; return "" unless length $buf{$s}; my $w = head($s, $at{$s}) . $buf{$s} . "\n"; $buf{$s} = ""; $cont{$s} = $more; return $w; }
my $sel = IO::Select->new(values %fh); my ($done, $last) = (0, now());
while ($sel->count) {
  my @r = $sel->can_read(0.5); my $now = now(); my $w = "";
  for my $h (@r) {
    my $s = $of{fileno $h}; my $n = sysread($h, my $data, 65536);
    if (!$n) { $sel->remove($h); $w .= part($s, 0) unless $plain; next; }
    $last = $now;
    if ($plain) { $w .= $data; next; }
    for my $o (@ss) { $w .= part($o, 1) if $o ne $s && length $buf{$o}; }
    $at{$s} = $now unless length $buf{$s};
    $buf{$s} .= $data;
    while ((my $i = index($buf{$s}, "\n")) >= 0) { $w .= head($s, $at{$s}) . substr($buf{$s}, 0, $i + 1, ""); $cont{$s} = 0; $at{$s} = $now; }
  }
  put($w) if length $w;
  $done ||= -e "$dir/done" ? $now : 0;
  last if $done && $now - $last > 2 && $now - $done > 2;
}
unless ($plain) { my $w = ""; $w .= part($_, 0) for @ss; put($w) if length $w; }
'''

# The function (bash), put into the job script below its #SBATCH lines. The run's directory and start: when the job
# script starts (shipyard_t0, seconds; times are since then). Each call: start and end into shipyard.capture (id, the
# time, how, the file relative to the run's directory, perl or noperl; the exit code), the file opened first as the
# redirect would (a directory not there: it fails as one, the command not run); the command's exit code returned.
CAPTURE_SH = r"""# shipyard_capture (added by shipyard: the job script uses it): a command's stdout and/or stderr into a file
#   SYNOPSIS
#   -o, -e: that stream only, as > FILE / 2> FILE; -b (default): both, each line marked out| or err|; -a: append (>>);
#   -t: each line begins with its time (s since the run started); -u: ask the program to write line by line
shipyard_capture_dir=$(pwd -P)
shipyard_t0=${shipyard_t0:-$(date +%s.%N)}
shipyard_capture_n=0
shipyard_capture_now() { awk -v a="$(date +%s.%N)" -v b="$shipyard_t0" 'BEGIN { printf "%.3f", a - b }'; }
shipyard_capture() {
  local f="" m="" a="" t="" u="" x rc=0 id rel d="" pid="" how=noperl usage="usage: SYNOPSIS"
  while [ $# -gt 0 ]; do
    case $1 in
      --) shift; break ;;
      -f|--file) [ $# -ge 2 ] || { echo "shipyard_capture: $1: the file? ($usage)" >&2; return 2; }; f=$2; shift ;;
      --file=*) f=${1#*=} ;;
      --out) m=${m}o ;; --err) m=${m}e ;; --both) m=${m}b ;; --append) a=a ;; --timestamp) t=t ;; --unbuffered) u=u ;;
      -[oebatu]*) x=${1#-}
        while [ -n "$x" ]; do
          case ${x:0:1} in o|e|b) m=$m${x:0:1} ;; a) a=a ;; t) t=t ;; u) u=u ;; *) echo "shipyard_capture: $1? ($usage)" >&2; return 2 ;; esac
          x=${x:1}
        done ;;
      *) echo "shipyard_capture: $1? ($usage)" >&2; return 2 ;;
    esac
    shift
  done
  case $m in "") m=b ;; *o*e*|*e*o*|*b*[oe]*|*[oe]*b*) echo "shipyard_capture: one of -o, -e, -b ($usage)" >&2; return 2 ;; *) m=${m:0:1} ;; esac
  if [ -z "$f" ] || [ $# -eq 0 ]; then echo "shipyard_capture: $usage" >&2; return 2; fi
  if [ -n "$a" ]; then : >> "$f" || return 1; else : > "$f" || return 1; fi
  rel=$(cd "$(dirname -- "$f")" && pwd -P)/$(basename -- "$f"); rel=${rel#"$shipyard_capture_dir"/}
  shipyard_capture_n=$((shipyard_capture_n + 1)); id=${BASHPID:-$$}.$shipyard_capture_n
  if [ -n "$u" ]; then
    local -x PYTHONUNBUFFERED=1 GFORTRAN_UNBUFFERED_PRECONNECTED=y
    if command -v stdbuf > /dev/null 2>&1 && [ "$(type -t "$1")" = file ]; then set -- stdbuf -oL -eL "$@"; fi
  fi
  if command -v perl > /dev/null 2>&1 && perl -e "$shipyard_capture_pl" 2> /dev/null \
     && d=$(mktemp -d "${TMPDIR:-/tmp}/shipyard_capture.XXXXXX" 2> /dev/null) && mkfifo "$d/o" "$d/e" 2> /dev/null; then how=perl; fi
  printf 'start\t%s\t%s\t%s\t%s\t%s\t%s\n' "$id" "$(shipyard_capture_now)" "$m" "$a$t$u" "$how" "$rel" >> "$shipyard_capture_dir/shipyard.capture"
  if [ "$how" = perl ]; then
    perl -e "$shipyard_capture_pl" "$f" "$m" "$t" "$shipyard_t0" "$d" & pid=$!
    case $m in
      o) "$@" > "$d/o" || rc=$? ;;
      e) "$@" 2> "$d/e" || rc=$? ;;
      *) "$@" > "$d/o" 2> "$d/e" || rc=$? ;;
    esac
    : > "$d/done"; wait "$pid" || :; rm -rf "${d:?}"
  elif [ -n "$a" ]; then
    case $m in o) "$@" >> "$f" || rc=$? ;; e) "$@" 2>> "$f" || rc=$? ;; *) "$@" >> "$f" 2>&1 || rc=$? ;; esac
  else
    case $m in o) "$@" > "$f" || rc=$? ;; e) "$@" 2> "$f" || rc=$? ;; *) "$@" > "$f" 2>&1 || rc=$? ;; esac
  fi
  printf 'end\t%s\t%s\t%s\n' "$id" "$(shipyard_capture_now)" "$rc" >> "$shipyard_capture_dir/shipyard.capture"
  return $rc
}
""".replace("SYNOPSIS", SYNOPSIS) + "shipyard_capture_pl=$(cat <<'SHIPYARD_CAPTURE_PL'\n" + READER_PL + "SHIPYARD_CAPTURE_PL\n)\n"


def code_lines(text: str) -> list[tuple[int, str]]:
  """(index of its first line, the command line) of a script's lines, a line ending with \\ joined with the next;
  comment lines left out."""
  out, lines, i = [], text.splitlines(), 0
  while i < len(lines):
    start, line = i, lines[i]
    while line.endswith("\\") and i + 1 < len(lines):
      i += 1
      line = line[:-1] + " " + lines[i]
    i += 1
    if not line.lstrip().startswith("#"):
      out.append((start, line))
  return out


def uses_capture(text: str) -> bool:
  """Whether a job script calls shipyard_capture (then shipyard adds the function)."""
  return any(CALL_RE.search(x) for _, x in code_lines(text))


def capture_problem(text: str) -> str | None:
  """What is wrong with the shipyard_capture calls of a job script (None: nothing): each -f FILE, at most one of -o
  -e -b, known options only, -- and a command after them; no function of its own of that name."""
  for n, line in code_lines(text):
    where = f"the job script, line {n + 1}: shipyard_capture"
    if DEFINE_RE.search(line):
      return f"{where} is shipyard's (it adds it to the job script): name your function otherwise"
    for m in CALL_RE.finditer(line):
      rest = line[m.end():]
      try:
        lex = shlex.shlex(rest, posix=True, punctuation_chars=";&|()<>")
        lex.whitespace_split = True
        toks = list(lex)
      except ValueError as e:
        return f"{where}: {e} ({SYNOPSIS})"
      f, modes, i, cmd = None, [], 0, None
      while i < len(toks):
        x = toks[i]
        if x == "--":
          cmd = [y for y in toks[i + 1:]]
          break
        if x[:1] in ";&|()<>":
          break
        if x in ("-f", "--file"):
          if i + 1 >= len(toks) or toks[i + 1] == "--" or toks[i + 1][:1] in ";&|()<>":
            return f"{where}: {x}: the file? ({SYNOPSIS})"
          f, i = toks[i + 1], i + 2
          continue
        if x.startswith("--file="):
          f = x.split("=", 1)[1]
        elif x.startswith("--") and x[2:] in FLAGS.values():
          modes += [x[2]] if x[2:] in ("out", "err", "both") else []
        elif re.fullmatch(r"-[oebatu]+", x):
          modes += [c for c in x[1:] if c in "oeb"]
        elif not x.startswith("-"):
          return f"{where}: {x}: -- before the command ({SYNOPSIS})"
        else:
          return f"{where}: {x}? ({SYNOPSIS})"
        i += 1
      if cmd is None:
        return f"{where}: -- and the command after the options ({SYNOPSIS})"
      if not cmd or cmd[0][:1] in ";&|()<>":
        return f"{where}: the command after -- ? ({SYNOPSIS})"
      if not f:
        return f"{where}: -f FILE (the file it writes) ({SYNOPSIS})"
      if len(set(modes)) > 1:
        return f"{where}: one of -o (stdout), -e (stderr), -b (both, the default) ({SYNOPSIS})"
  return None


def add_capture(text: str, header_end) -> str:
  """The job script with the function (CAPTURE_SH) below its #SBATCH lines, if it uses it; else as it is.
  header_end: of its lines, the index of the first command (studies.script_header_end)."""
  if not uses_capture(text):
    return text
  lines = text.splitlines(keepends=True)
  i = header_end([x.rstrip("\r\n") for x in lines])
  return "".join(lines[:i]) + CAPTURE_SH + "".join(lines[i:])


STRIP_RE = re.compile(r"^# shipyard_capture \(added by shipyard.*?^SHIPYARD_CAPTURE_PL\n\)\n", re.S | re.M)


def strip_capture(text: str) -> str:
  """A job script as written: without the function shipyard added (of any version of it: a run's fingerprint and how
  its job script changed leave it out)."""
  return STRIP_RE.sub("", text)


def parse_captures(text: str) -> list[dict]:
  """The calls in a run's shipyard.capture: [{id, file (relative to the run's directory, or absolute), mode (o, e,
  b), append, timestamp, unbuffered, perl, start, end, exit (None: under way)}], in the order they started."""
  out, by = [], {}
  for ln in (text or "").splitlines():
    p = ln.split("\t")
    if p[0] == "start" and len(p) >= 7:
      e = {"id": p[1], "file": "\t".join(p[6:]), "mode": p[3], "append": "a" in p[4], "timestamp": "t" in p[4],
           "unbuffered": "u" in p[4], "perl": p[5] == "perl", "start": num(p[2]), "end": None, "exit": None}
      by[p[1]] = e
      out.append(e)
    elif p[0] == "end" and len(p) >= 4 and p[1] in by:
      by[p[1]].update(end=num(p[2]), exit=int(p[3]) if p[3].lstrip("-").isdigit() else p[3])
  return out


def capture_marks(manifest: str, rel: str) -> dict | None:
  """What is before each line of a file (rel: its path below the run's directory), of its calls in shipyard.capture: {time,
  stream: whether}; None: nothing, it is as the command wrote it (-o or -e without -t, no perl there, none of its files)."""
  cs = [c for c in calls_of(manifest, rel) if c["perl"]]
  marks = {"time": any(c["timestamp"] for c in cs), "stream": any(c["mode"] == "b" for c in cs)}
  return marks if any(marks.values()) else None


def times_lost(manifest: str, rel: str) -> bool:
  """Whether the times of a file's lines were asked for (-t) and never written: no perl that could, where it ran."""
  cs = [c for c in calls_of(manifest, rel) if c["timestamp"]]
  return bool(cs) and not any(c["perl"] for c in cs)


def calls_of(manifest: str, rel: str) -> list[dict]:
  return [c for c in parse_captures(manifest) if posixpath.normpath(c["file"]) == posixpath.normpath(rel)]


def num(x):
  try:
    return float(x)
  except ValueError:
    return None
