"""Output files a run writes elsewhere (a path such as $SCRATCH/out_{N}.json): the lines shipyard adds to its job script,
which copy them into the run's directory when it ends, however it ends. They are shipyard's, not the study's: a run's
fingerprint, and how its job script changed, leave them out (strip_outputs).

The copy is made by an EXIT trap of the script; its own trap on EXIT runs after it (trap: a function that keeps both),
its exit code stays. Only what the run wrote is taken (not older than shipyard.started), and nothing in its directory
is replaced, but by a run started again what its start before copied."""

from __future__ import annotations
import re
import shlex

from .capture import code_lines

HEAD = ("# shipyard: outputs (added by shipyard: the output files the run writes elsewhere, copied into its directory when the "
        "script ends)\n")
TAIL = "# shipyard: end\n"
OUTPUTS_SH = r"""shipyard_outputs_dir=$(pwd -P)
shipyard_output_file() {  # FILE TO: one file, as TO in the run's directory
  local y t
  for y in OWN; do [ "$2" != "./$y" ] || { echo "shipyard: output file $1: not copied, $y is the run's own"; return; }; done
  if [ shipyard.started -nt "$1" ]; then  # (a file system may keep whole seconds)
    t=$(stat -L -c %.9Y -- "$1"); case $t in *.000000000) t=${t%.*} ;; *) t=0 ;; esac
    [ "$t" -ge "$(stat -c %Y shipyard.started)" ] || { old=$((old + 1)); return; }
  fi
  if [ -e "$2" ]; then
    ! cmp -s -- "$1" "$2" || return
    [ shipyard.started -nt "$2" ] || { echo "shipyard: output file $1: not copied, the run's directory has another ${2#./}"; return; }
  fi
  t=${2%/*}/.${2##*/}.shipyard
  mkdir -p -- "${2%/*}" && cp --preserve=timestamps -- "$1" "$t" && mv -f -- "$t" "$2" || { rm -f -- "$t"; echo "shipyard: output file $1: not copied"; }
}
shipyard_output() {  # PATTERN DIR: what it matches, by name into DIR of the run's directory (a directory: the files in it)
  local x y n= old=0
  for x in $1; do
    x=${x%/}
    if [ -f "$x" ]; then shipyard_output_file "$x" "$2/${x##*/}"
    elif [ -d "$x" ]; then
      case $shipyard_outputs_dir/ in "$(cd -- "$x" && pwd -P)"/*) echo "shipyard: output file $x: not copied, the run's directory is in it"; n=1; continue ;; esac
      while IFS= read -r -d '' y; do shipyard_output_file "$y" "$2/${x##*/}${y#"$x"}"; done < <(find "$x/" -type f -print0)
    else continue; fi
    n=1
  done
  [ -n "$n" ] || echo "shipyard: output file $1: not there"
  [ "$old" = 0 ] || echo "shipyard: output file $1: not copied, older than this run$([ "$old" = 1 ] || echo " ($old files)")"
}
shipyard_outputs() {  # EXIT CODE: returned
  (
    set +euxf; shopt -s nullglob globstar; shopt -u failglob; IFS=; exec >&2; cd -- "$shipyard_outputs_dir" || exit
COPIES
  )
  return "$1"
}
trap() {  # (the script's own trap on EXIT: after the copy; a subshell's is its own)
  local a s
  if [ "$BASH_SUBSHELL" = 0 ] && [ $# -gt 0 ] && [ "$1" != -p ] && [ "$1" != -l ]; then
    [ "$1" != -- ] || shift
    [ $# -gt 1 ] || set -- - "$1"
    a=$1; shift
    for s; do
      case $s in
        0|EXIT|exit|SIGEXIT) builtin trap -- 'shipyard_outputs $? && :'$'\n'"${a#-}" EXIT ;;
        *) builtin trap -- "$a" "$s" ;;
      esac || return
    done
  else builtin trap "$@"; fi
}
builtin trap 'shipyard_outputs $? && :' EXIT
"""
STRIP_RE = re.compile(r"^# shipyard: outputs \(added by shipyard.*?^# shipyard: end\n", re.S | re.M)
EXEC_RE = re.compile(r"(?:^|[;&|{]|\b(?:then|do|else)\b)\s*exec\s+(?!\d*[<>&]|\{\w+\}[<>])\S")  # (exec PROGRAM; not exec > FILE)


def add_outputs(text: str, header_end, copies: list[tuple[str, str]], own) -> str:
  """The job script with the lines that copy its outputs written elsewhere (copies: [(shell_path of it, the directory in
  the run's they go to: "" itself)]) below its #SBATCH lines; none: as it is. own: the files of the run none may replace.
  header_end: of its lines, the index of the first command (studies.script_header_end)."""
  if not copies:
    return text
  lines = text.splitlines(keepends=True)
  i = header_end([x.rstrip("\r\n") for x in lines])
  # (each in a subshell: a variable that is not set ends only it)
  each = "\n".join(f"    ( shipyard_output \"{p}\" {shlex.quote('./' + d if d else '.')} )" for p, d in dict.fromkeys(copies))
  sh = OUTPUTS_SH.replace("OWN", " ".join(shlex.quote(x) for x in own), 1).replace("COPIES", each, 1)
  return "".join(lines[:i]) + HEAD + sh + TAIL + "".join(lines[i:])


def strip_outputs(text: str) -> str:
  """A job script without the lines add_outputs added (of any version of them)."""
  return STRIP_RE.sub("", text)


def ends_in_exec(text: str) -> bool:
  """Whether a job script's last command is exec PROGRAM: the shell is gone then, no trap of it runs."""
  last = next((x for _, x in reversed(code_lines(text)) if x.strip()), "")
  return bool(EXEC_RE.search(last))
