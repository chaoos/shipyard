"""runs/launched.py: what a job script launches, read as the shell reads it: of each command with {launcher} the program and
what it goes through; what is no command left out; what cannot be known said."""

import re
import unittest

import tests.support  # noqa: F401  (src on sys.path)
from shipyard.runs.launched import launched, mark_words, shown, unmarked, written
from shipyard.runs.verify import quoted

RELATIVE = "a path relative to the run's directory (it does not exist before the run)"
ONE_GPU = "bash -c 'g=(4 5); export CUDA_VISIBLE_DEVICES=${g[$SLURM_LOCALID]}; exec \"$@\"' --"


def programs(body, launch="srun -n 2", wrap="", **names):
  """[(as written, path, kind)] of a job script with this body, its {NAME}s filled; a program with a problem: (as written,
  line, why)."""
  raw = "#!/bin/bash\n\x00shipyard-env\x00\n" + body
  text = mark_words(raw).replace("{launcher}", f"\x11 {launch} \x12 {wrap}")
  for k, v in {"prefix": "/b/prefix", "build": "/b/build", "one_gpu": ONE_GPU, **names}.items():
    text = text.replace("{%s}" % k, v)
  found, _ = launched(text, ("/b/prefix", "/b/build"))
  word = lambda x: written(raw.splitlines(), x["at"], shown(x["word"].segs))  # noqa: E731
  return [(word(x), x["at"][0], x["why"]) if x["why"] else (word(x), shown(x["word"].segs), x["kind"]) for x in found]


class LaunchedTest(unittest.TestCase):
  def paths(self, body, **how):
    return [x[1] for x in programs(body, **how) if x[2] != "arg"]

  def test_continued_lines(self):
    """Study 3's: the line goes on, {profile} may be empty; each program by the word and the line it is written in."""
    body = "{launcher} {one_gpu} \\\n  {profile} \\\n    {build}/bench/W -m \\\n      --nx 64\n"
    self.assertEqual(programs(body, profile=""), [("{one_gpu}", "bash", "program"), ("{build}/bench/W", "/b/build/bench/W", "inner")])
    self.assertEqual(self.paths(body, profile="nsys profile --trace=cuda --output=p.%p"), ["bash", "nsys", "/b/build/bench/W"])

  def test_what_launches(self):
    a = "/b/prefix/a"
    for through, want in {
        "": [], "env X=1 Y=/z": ["env"], "numactl -m 0 --cpunodebind 1": ["numactl"], "taskset -c 0-3": ["taskset"], "taskset 0x3": ["taskset"],
        "nice -n 5 stdbuf -oL": ["nice", "stdbuf"], "timeout -k 5 60": ["timeout"], "nsys profile --trace=cuda -o out/p.%p": ["nsys"],
        "ncu --set full --export profile.%p --force-overwrite": ["ncu"], "rocprof-sys-run --": ["rocprof-sys-run"],
        "rocprof-sys-sample -o rocprof-sys --": ["rocprof-sys-sample"], "rocprof-compute profile -n profile --": ["rocprof-compute"],
        "rocprofv3 --runtime-trace --stats --output-format csv pftrace -d rocprof/%h.%p --": ["rocprofv3"],
        "perf record -o x.data -g --call-graph dwarf": ["perf"], "valgrind --tool=memcheck": ["valgrind"], "gdb -batch -ex run --args": ["gdb"],
        "sh -c 'exec \"$0\" \"$@\"'": ["sh"], "-n 4 --cpu-bind=socket -c 2": [], "--exclusive -l": [], "-o out/log.txt -D /scratch": []}.items():
      with self.subTest(through=through):
        self.assertEqual(self.paths("{launcher} %s {prefix}/a --n 4 in.txt\n" % through), [*want, a])
    self.assertEqual(self.paths("{launcher} --mca btl self,x --hostfile ./hosts {prefix}/a\n", launch="mpirun -np 4"), [a])
    self.assertEqual(self.paths("{launcher} {prefix}/a\n", launch=""), [a])  # (no launch command)
    self.assertEqual(self.paths("{launcher} {prefix}/a\n", wrap="/w/rank.sh"), ["/w/rank.sh"])  # (the rank wrapper, then)
    self.assertEqual(programs("{launcher} {prefix}/a\n", wrap="/w/rank.sh")[1], ("{prefix}/a", a, "arg"))

  def test_paths_after_the_program(self):
    """An executable on the machine is a program too, an input no error: looked for there. A relative one: not."""
    self.assertEqual(programs("{launcher} wrap.sh {prefix}/a /data/in.txt ./rel --out=/x/y\n"),
                     [("wrap.sh", "wrap.sh", "program"), ("{prefix}/a", "/b/prefix/a", "arg"), ("/data/in.txt", "/data/in.txt", "arg")])
    self.assertEqual(programs("{launcher} bash ./wrap.sh {prefix}/a\n"),
                     [("bash", "bash", "program"), ("./wrap.sh", 3, RELATIVE), ("{prefix}/a", "/b/prefix/a", "arg")])

  def test_several_in_a_line(self):
    body = "{launcher} {prefix}/a x && {launcher} {prefix}/b | tee y; ( {launcher} -n 1 {prefix}/c : -n 2 {prefix}/d ) &\n"
    self.assertEqual(self.paths(body), [f"/b/prefix/{x}" for x in "abcd"])
    self.assertEqual(self.paths("case $x in\n  a) {launcher} {prefix}/a ;;\n  *) {launcher} {prefix}/b;;\nesac\n"), ["/b/prefix/a", "/b/prefix/b"])
    self.assertEqual(self.paths("{launcher} bash -c 'cd x && {prefix}/a --n $N | sort > y'\n"), ["bash", "/b/prefix/a", "sort"])

  def test_no_command(self):
    for body in ('echo "{launcher} {prefix}/a"\n', "echo {launcher} {prefix}/a\n", "# {launcher} {prefix}/a\n", "cat > x <<'EOF'\n{launcher} {prefix}/a\nEOF\n",
                 "x=$(cat <<EOF\ndon't {launcher} {prefix}/a\nEOF\n)\n", "n=$((1 << 2))\n", "printf '%s' '{launcher} {prefix}/a'\n", "cp {prefix}/a b\n", "true # {launcher} {prefix}/a\n"):
      with self.subTest(body=body):
        self.assertEqual(programs(body), [])

  def test_in_other_words(self):
    """A variable of the script, a $(…), eval, shipyard_capture."""
    for body in ('L="{launcher} -c 4"\n$L {prefix}/a\n', "exe={prefix}/a\n{launcher} $exe\n", 'cmd=({launcher} {prefix}/a)\n"${cmd[@]}" -x\n',
                 "out=$({launcher} {prefix}/a | grep x)\n", 'eval "{launcher} {prefix}/a"\n', "shipyard_capture -f X -t -- {launcher} {prefix}/a\n",
                 "time -p {launcher} {prefix}/a 2> err\n", "if ! {launcher} {prefix}/a; then exit 1; fi\n"):
      with self.subTest(body=body):
        self.assertEqual(self.paths(body), ["/b/prefix/a"])
    self.assertEqual(self.paths("for p in a b; do {launcher} {prefix}/$p; done\n"), ["/b/prefix/a", "/b/prefix/b"])
    self.assertEqual(self.paths("if x; then e={prefix}/a; else e={prefix}/b; fi\n{launcher} $e\n"), ["/b/prefix/a", "/b/prefix/b"])

  def test_line_of_a_build(self):
    """The shell launcher: a line that begins with a program of a build."""
    for body in ("{prefix}/a --n 1\n", "OMP=1 {prefix}/a\n", "shipyard_capture -f X -- {prefix}/a\n", "[ -x x ] && {prefix}/a\n"):
      with self.subTest(body=body):
        self.assertEqual(self.paths(body), ["/b/prefix/a"])

  def test_not_known(self):
    """A {launcher} with no program to find: said, with its line."""
    none, when = "no program found after {launcher}", "known only when it runs: it cannot be checked"
    for body, want in {"true\n{launcher} -n 4\n": ("{launcher}", 4, none), "{launcher} $(which prog) x\n": ("$(which prog)", 3, when),
                       'L="{launcher}"\n': ("{launcher}", 3, none), 'run_it "{launcher}" {prefix}/a\n': ("{launcher}", 3, none),
                       "while read p; do {launcher} {prefix}/$p; done < l\n": ("{prefix}/$p", 3, when),
                       "{launcher} --multi-prog conf\n": ("{launcher}", 3, "the programs are in a file (--multi-prog): not looked for")}.items():
      with self.subTest(body=body):
        self.assertEqual(programs(body), [want])
    with self.assertRaisesRegex(ValueError, "cannot be read as the shell does"):
      programs("x='no end\n{launcher} {prefix}/a\n")

  def test_marks_leave_no_trace(self):
    body = "#!/bin/bash\n{launcher} a \\\n  'b  c' {x * y}\n"
    self.assertEqual(re.sub("\x13[^\x14]*\x14", "", mark_words(body)), body)
    self.assertEqual(unmarked(mark_words(body).replace("{launcher}", "\x11 srun \x12 wrap")), body.replace("{launcher}", "srun wrap"))

  def test_quoted(self):
    """A word in shipyard's script: $VAR and ~ the shell's, nothing run."""
    word = lambda body: next(quoted(x["word"].segs) for x in launched(mark_words("true\n" + body).replace("{launcher}", "\x11 \x12"), ())[0])  # noqa: E731
    self.assertEqual(word("{launcher} \"$A/b c;touch x\"/d\n"), "\"${A-}\"'/b c;touch x'/d")
    self.assertEqual(word("{launcher} ~/bin/x\n"), "~/bin/x")
    self.assertEqual(word("{launcher} a\\ b\n"), "a' 'b")


if __name__ == "__main__":
  unittest.main()
