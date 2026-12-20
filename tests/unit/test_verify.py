"""runs/verify.py: every program a study's runs launch looked for on the machine (this one, real executables), what ldd says
of one, machines and codes by title, and what was verified kept: over a title changed, as a shipyard of before wrote it, not
over an environment renamed or the study deleted."""

import json
import os
import shutil
import sqlite3
import subprocess
import textwrap
import time
import unittest
from pathlib import Path

from tests.support import Sandbox  # (src on sys.path)
from shipyard.hub import NotFound
from shipyard.names import sh_path
from shipyard.runs.verify import Verifying, guide_of, ldd_result

class LddTest(unittest.TestCase):
  def test_missing_and_node_only(self):
    r = ldd_result("\tlinux-vdso.so.1 (0x7)\n\tlibcuda.so.1 => not found\n\tlibfoo.so.2 => not found\n"
                   "\tlibc.so.6 => /lib/libc.so.6 (0x1)\n", 0)
    self.assertEqual((r["ok"], r["missing"], r["node_only"]), (False, ["libfoo.so.2"], ["libcuda.so.1"]))

  def test_node_only_alone_is_ok(self):
    self.assertTrue(ldd_result("\tlibcuda.so.1 => not found\n", 0)["ok"])

  def test_version_not_found(self):
    r = ldd_result("./x: /lib/libstdc++.so.6: version `GLIBCXX_3.4.32' not found (required by ./x)\n", 0)
    self.assertFalse(r["ok"])

  def test_static(self):
    r = ldd_result("\tnot a dynamic executable\n", 1)
    self.assertTrue(r["ok"] and r["static"])

  def test_ldd_fails(self):
    r = ldd_result("ldd: ./x: No such file\n", 1)
    self.assertFalse(r["ok"])
    self.assertIn("No such file", r["error"])


class NotConnectedTest(unittest.TestCase):
  """A machine shipyard cannot reach now: said so (nothing is checked), before any ssh call."""

  def machine(self, **kw):
    return type("M", (), {"name": "daint", "host": "daint.example", "local": False, "disconnected": False,
                          "connected": lambda self: 1234, **kw})()

  def why(self, title="daint", **kw):
    cfg = type("C", (), {"title": lambda self, kind, id: title})()
    return Verifying.not_connected(type("Y", (), {"config": lambda self: cfg})(), self.machine(**kw))

  def test_disconnected(self):
    self.assertRegex(self.why(disconnected=True), r"^not connected: daint is disconnected .*, or shipyard connect daint\)$")

  def test_no_connection_open(self):
    self.assertRegex(self.why(connected=lambda self: None), r"^not connected: no connection to daint \(daint.example\) is open")

  def test_by_title(self):
    """The machine by its title; in the command only a title that is one word (else it would not paste)."""
    self.assertRegex(self.why("Alps", disconnected=True), r"^not connected: Alps is disconnected .*, or shipyard connect Alps\)$")
    self.assertRegex(self.why("Daint GPU", disconnected=True), r"^not connected: Daint GPU is disconnected .*, or shipyard connect daint\)$")

  def test_connected_and_local(self):
    self.assertIsNone(self.why())
    self.assertIsNone(self.why(local=True, disconnected=True))


class OfflineTest(unittest.TestCase):
  """The state column's disconnected: from the page's connections (no ssh)."""

  def test_offline_of(self):
    conns = {"daint": {"state": "error", "error": "Permission denied (publickey)", "hint": "ssh … daint", "host": "daint"},
             "gpu7": {"state": "open", "error": "", "hint": "", "host": "gpu7"},
             "new": {"state": "checking", "error": "", "hint": "", "host": "new"}}
    self.assertEqual(Verifying.offline_of(conns, "daint%gnu"),
                     {"state": "error", "error": "Permission denied (publickey)", "hint": "ssh … daint", "host": "daint"})
    self.assertIsNone(Verifying.offline_of(conns, "gpu7%default"))
    self.assertIsNone(Verifying.offline_of(conns, "new%default"))  # (not looked at yet: not said to be off)
    self.assertIsNone(Verifying.offline_of(conns, "local%default"))  # (this machine: always there)


class KeptTest(unittest.TestCase):
  """What was verified, in the state (the demo study, its build as if done, verified as it is now)."""

  def setUp(self):
    self.sb = Sandbox()
    self.addCleanup(self.sb.close)
    env = self.sb.patched_env()
    env.__enter__()
    self.addCleanup(env.__exit__, None, None, None)
    self.y = self.sb.yard()
    self.addCleanup(self.y.db.close)
    self.y.x("INSERT INTO builds (code, machine, variant, state, kind, finished) VALUES ('demo', 'local%default', 'default', 'done', 'build', ?)", (time.time(),))
    u = self.y.verify_units(self.y.study("demo"))[0]
    self.y.x("INSERT INTO verifications (study, target, unit, fingerprint, ok, at, result) VALUES ('demo', ?, ?, ?, 1, 1, '{}')",
             (u["target"], u["instance"], u["fingerprint"]))
    self.assertEqual(self.states(), [("local%default", "verified")])

  def states(self):
    return [(u["target"], u["state"]) for u in self.y.verify_state("demo")["units"]]

  def rows(self):
    return self.y.q("SELECT target FROM verifications")

  def test_a_title_changes_nothing(self):
    self.sb.set_title("machines", "local", "Box one")
    self.sb.set_title("codes", "demo", "Demo app")
    self.assertEqual(self.states(), [("local%default", "verified")])
    self.assertIsNone(self.y.verify_notice("demo"))

  def test_named_by_title(self):
    """The notice of study submit, and why nothing was checked: machines and codes by title."""
    self.sb.set_title("machines", "local", "Box one")
    self.sb.set_title("codes", "demo", "Demo app")
    self.y.x("DELETE FROM builds")
    self.assertTrue(self.y.verify_notice("demo").startswith("not verified: Box one%default (outdated) — verify first"), self.y.verify_notice("demo"))
    u = self.y.verify_study("demo")["units"][0]
    self.assertEqual((u["state"], u["not_built"]), ("failed", ["demo:default"]))  # (the API: ids)
    self.assertIn("not built yet: Demo app:default ", u["result"]["error"])

  def test_environment_renamed(self):
    """Its directories are others: not verified there (nor built), the old row no harm."""
    for f in (self.sb.cfg_dir / "machines" / "local.toml", self.sb.studies / "demo" / "study.toml"):
      f.write_text(f.read_text().replace("envs.default", "envs.gnu").replace("local%default", "local%gnu"))
    self.y.renamed_by_hand("machines", "local%default", "local%gnu")
    self.assertEqual(self.states(), [("local%gnu", "not verified")])
    self.assertEqual(self.rows(), [{"target": "local%default"}])

  def test_study_deleted(self):
    self.y.delete_study("demo")
    self.assertEqual(self.rows(), [])
    with self.assertRaises(NotFound):
      self.y.verify_state("demo")


MISSING = ["libq.so.6"]


class OnMachine(unittest.TestCase):
  """A study's job scripts with builds as if done, programs put into their prefix: a binary (a copy of /bin/true), one whose
  library is missing, scripts; checked on this machine."""

  def setUp(self):
    self.sb = Sandbox(study=False)
    self.addCleanup(self.sb.close)
    env = self.sb.patched_env()
    env.__enter__()
    self.addCleanup(env.__exit__, None, None, None)

  def yard(self):
    y = self.sb.yard()
    self.addCleanup(y.db.close)
    return y

  def study(self, script, toml="", head='code = "demo"\ntargets = ["local%default"]\n', builds=(("demo", "default"),), repeats=1):
    """A study t with this job script (below {env}); self.y."""
    script = textwrap.dedent(script)
    self.sb.add_study("t", head + f'script = "job.sh"\nrepeats = {repeats}\n' + textwrap.dedent(toml),
                      "#!/bin/bash\n#SBATCH --nodes=1\n" + ("" if ".env}" in script else "{env}\n") + script)
    self.y = self.yard()
    for c, v in builds:
      self.y.x("INSERT INTO builds (code, machine, variant, state, kind, finished) VALUES (?, 'local%default', ?, 'done', 'build', ?)", (c, v, time.time()))

  def put(self, name, what="binary", code="demo", variant="default"):
    """A program in the build's prefix (bin/NAME): binary, broken (a library missing), or the text of a script."""
    f = Path(self.y.render(code, "local%default", variant, str(self.sb.root))["values"]["prefix"]) / "bin" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    true = Path("/bin/true").resolve().read_bytes()
    f.write_bytes({"binary": true, "broken": true.replace(b"libc.so.6\0", b"libq.so.6\0")}.get(what) or what.encode())
    f.chmod(0o755)
    return f

  def verify(self, **how):
    st = self.y.verify_study("t", **how)
    return st["units"]

  def check(self, state, *want):
    """The one unit verified: its state, its programs [(as written, ok)]."""
    us = self.verify()
    self.assertEqual(len(us), 1, us)
    got = us[0]
    self.assertEqual((got["state"], [(p["word"], p["ok"]) for p in got["result"]["programs"]]), (state, list(want)), got["result"])
    return {p["word"]: p for p in got["result"]["programs"]}



class MachineTest(OnMachine):
  """The check itself, on this machine."""

  def test_continued_lines_and_wrapper(self):
    """(a, e) Study 3: the program below the launcher's line, through bash -c '…' --, the profiler in the runs that have it."""
    self.study("""\
      {launcher} {one_gpu} \\
        {profile} \\
          {prefix}/bin/prog -m \\
            --nx 64
      """, '[profile]\ntool = "custom"\ncommand = "myprof -o x --"\n')
    f = self.sb.cfg_dir / "machines" / "local.toml"
    f.write_text(f.read_text() + """[machines.local.envs.default.run.vars]\none_gpu = "bash -c 'export X=$SLURM_LOCALID; exec \\"$@\\"' --"\n""")
    self.put("prog")
    ps = self.check("failed", ("{one_gpu}", True), ("{profile}", False), ("{prefix}/bin/prog", True))
    self.assertEqual((ps["{profile}"]["why"], ps["{profile}"]["line"], ps["{profile}"]["text"]), ("not found: myprof", 5, "{profile} \\"))
    self.put("prog", "broken")
    ps = self.check("failed", ("{one_gpu}", True), ("{profile}", False), ("{prefix}/bin/prog", False))
    self.assertEqual(ps["{prefix}/bin/prog"]["missing"], MISSING)

  def test_checks_of_before_with_a_profiler(self):
    """Every run profiled: the programs of runs with the profiler only; a check stored when it was in repeat 1 only (those
    of a run with it and of one without, runs = "first") is still verified; the job script changed: outdated."""
    toml = '[profile]\ntool = "custom"\ncommand = "myprof -o x --"\n'
    self.study("{launcher} {profile} {prefix}/bin/prog{repeat}\n", toml, repeats=2)  # (a program of each repeat: after the profiler an argument)
    u = self.y.verify_units(self.y.study("t"))[0]
    self.assertEqual([(p["word"], p["kind"]) for p in u["programs"]], [("{profile}", "program"), ("{prefix}/bin/prog{repeat}", "arg"), ("{prefix}/bin/prog{repeat}", "arg")])
    was = dict(u, programs=[], problem=None, rr=None, launch=None)
    self.y.unit_checked(self.y.study("t"), was, was=True)  # (as a shipyard of before looked: repeat 2 without it, its program the program)
    self.assertEqual([p["kind"] for p in was["programs"]], ["program", "arg", "program"])
    self.y.x("INSERT INTO verifications (study, target, unit, fingerprint, ok, at, result) VALUES ('t', ?, ?, ?, 1, 1, '{}')",
             (u["target"], u["unit"], was["fingerprint"]))
    states = lambda: [x["state"] for x in self.y.verify_state("t")["units"]]  # noqa: E731
    self.assertEqual(states(), ["verified"])
    self.assertIsNone(self.y.verify_notice("t"))
    self.study("{launcher} {profile} {prefix}/bin/prog{repeat}.x\n", toml, repeats=2)
    self.assertEqual(states(), ["outdated"])

  def two_codes(self):
    self.sb.write("codes/mini.toml", (self.sb.cfg_dir / "codes" / "demo.toml").read_text().replace("codes.demo", "codes.mini"))
    self.study("{launcher} {prefix}/bin/prog\n", head='code = ["demo", "mini"]\ntargets = ["local%default"]\n', builds=(("demo", "default"), ("mini", "default")))

  def test_two_codes_alone(self):
    """(b) Two codes, the same variant on the machine: each its own."""
    self.two_codes()
    self.put("prog")
    self.put("prog", "broken", code="mini")
    states = lambda us: [(u["code"], u["instance"], u["state"]) for u in us]  # noqa: E731
    self.assertEqual(states(self.verify(units=[["local%default", "default", "demo"]])), [("demo", "default", "verified"), ("mini", "default", "not verified")])
    self.assertEqual(self.y.verify_notice("t").split(" — ")[0], "not verified: local%default mini:default (not verified)")
    self.assertEqual(states(self.verify(units=[["local%default", "default"]])), [("demo", "default", "verified"), ("mini", "default", "failed")])  # (an older page)
    self.put("prog", code="mini")
    self.assertEqual(states(self.verify()), [("demo", "default", "verified"), ("mini", "default", "verified")])

  def test_rows_of_before(self):
    """A row a shipyard of before wrote (no code in its key): still verified, the first of two codes; that shipyard writes its
    own beside ours, as if none were there."""
    self.two_codes()
    us = self.y.verify_units(self.y.study("t"))
    old = ("INSERT INTO verifications (study, target, unit, fingerprint, ok, at, result) VALUES ('t', 'local%default', 'default', ?, ?, ?, '{}') "
           "ON CONFLICT(study, target, unit) DO UPDATE SET fingerprint=excluded.fingerprint, ok=excluded.ok, at=excluded.at")
    states = lambda: [u["state"] for u in self.y.verify_state("t")["units"]]  # noqa: E731
    self.y.x(old, (us[0]["before"], 1, 5))
    self.assertEqual(states(), ["verified", "not verified"])
    self.y.x(old, (us[1]["before"], 1, 5))  # (of the second, were it the one it looked at)
    self.assertEqual(states(), ["not verified", "verified"])
    self.y.x(old, ("another", 1, 5))
    self.assertEqual(states(), ["outdated", "not verified"])
    self.put("prog")
    self.put("prog", "broken", code="mini")
    self.verify()
    self.assertEqual(states(), ["verified", "failed"])
    self.y.x(old, (us[0]["before"], 0, time.time() + 9))  # (that one started again: what it found since)
    self.assertEqual(states(), ["failed", "failed"])
    self.assertEqual(sorted(r["unit"] for r in self.y.q("SELECT unit FROM verifications")), ["default", "demo:default", "mini:default"])
    db = sqlite3.connect(self.sb.state / "shipyard.sqlite")
    self.addCleanup(db.close)
    self.assertEqual([r[1] for r in db.execute("PRAGMA table_info(verifications)") if r[5]], ["study", "target", "unit"])

  def test_every_point(self):
    """(c) A program by a value of the point: each looked for, one row."""
    self.study("{launcher} {prefix}/bin/{prog} --n {n}\n", '[axes]\nprog = ["a", "b", "c"]\nn = [1, 2]\n', repeats=2)
    for x in "ab":
      self.put(x)
    ps = self.check("failed", ("{prefix}/bin/{prog}", False))["{prefix}/bin/{prog}"]
    self.assertEqual((ps["n"], len(ps["failed"])), (3, 1))
    self.assertRegex(ps["failed"][0]["why"], "not found: .*/bin/c$")
    self.assertEqual([(p["word"], p["n"]) for p in self.y.verify_state("t")["units"][0]["programs"]], [("{prefix}/bin/{prog}", 3)])
    self.put("c")
    ps = self.check("verified", ("{prefix}/bin/{prog}", True))["{prefix}/bin/{prog}"]
    self.assertEqual(ps["failed"], [])

  def test_values_in_one_run(self):
    """(c) The same in a # shipyard: for block: written out for each value."""
    self.study("# shipyard: for prog\n{launcher} {prefix}/bin/{prog}\n# shipyard: end\n", 'one_run = ["prog"]\n[axes]\nprog = ["a", "b"]\n')
    self.put("a")
    self.put("b", "broken")
    ps = self.check("failed", ("{prefix}/bin/{prog}", False))["{prefix}/bin/{prog}"]
    self.assertEqual((ps["n"], ps["failed"][0]["missing"], ps["line"]), (2, MISSING, 5))
    self.put("b")
    self.check("verified", ("{prefix}/bin/{prog}", True))

  def test_builds_of_a_code_in_a_group(self):
    """(d) A run group with two builds of a code, its # shipyard: for CODE block: each build's, in its own environment."""
    f = self.sb.cfg_dir / "codes" / "demo.toml"
    f.write_text(f.read_text() + '[codes.demo.variants.two]\nenv = "export WHICH=two"\n')
    self.study("""\
      # shipyard: for demo
      (
        {demo.env}
        {launcher} {demo.prefix}/bin/prog
        {launcher} {demo.prefix}/bin/$WHICH
      )
      # shipyard: end
      """, '', head='code = "demo"\nvariant = ["default", "two"]\ntargets = ["local%default"]\nrun_groups = [["demo:default", "demo:two"]]\n',
      builds=(("demo", "default"), ("demo", "two")))
    self.put("prog")
    self.put("two", variant="two")
    ps = self.check("failed", ("{demo.prefix}/bin/prog", False), ("{demo.prefix}/bin/$WHICH", False))
    self.assertEqual((ps["{demo.prefix}/bin/prog"]["n"], len(ps["{demo.prefix}/bin/prog"]["failed"])), (2, 1))  # (two has none)
    self.assertEqual(len(ps["{demo.prefix}/bin/$WHICH"]["failed"]), 1)  # (WHICH is set for the build two alone)
    self.put("prog", variant="two")
    (self.sb.studies / "t" / "job.sh").write_text((self.sb.studies / "t" / "job.sh").read_text().replace("{demo.prefix}/bin/$WHICH", "true"))
    self.check("verified", ("{demo.prefix}/bin/prog", True), ("true", True))

  def test_every_program_of_a_line(self):
    """(e) Through another program, a script, several in a line, a path that is a program or an input."""
    self.study("""\
      {launcher} env A=1 nice -n 1 {prefix}/bin/wrap {prefix}/bin/prog {prefix}/bin/in.txt {prefix}/bin/none.txt
      {launcher} {prefix}/bin/one && {launcher} -n 1 {prefix}/bin/two : -n 1 {prefix}/bin/three | cat
      echo "{launcher} {prefix}/bin/echoed"
      cat > x <<EOF
      {launcher} {prefix}/bin/here
      EOF
      """)
    self.put("wrap", "#!/usr/bin/env bash\nexec \"$@\"\n")
    self.put("in.txt", "n = 1\n").chmod(0o644)
    for x in ("prog", "one", "two", "three"):
      self.put(x)
    b = "{prefix}/bin/"
    want = [("env", True), ("nice", True), (b + "wrap", True), (b + "prog", True), (b + "one", True), (b + "two", True), (b + "three", True)]
    ps = self.check("verified", *want)
    self.assertEqual((ps[b + "wrap"]["script"], ps[b + "wrap"]["ldd"]), ("bash", ""))
    self.put("wrap", "#!/no/such/shell\n")
    self.put("prog", "broken")
    self.put("three", "x").chmod(0o644)
    ps = self.check("failed", *[(w, w not in (b + "wrap", b + "prog", b + "three")) for w, _ in want])
    self.assertEqual(ps[b + "wrap"]["why"], "a script whose interpreter is not found: /no/such/shell")
    self.assertEqual(ps[b + "prog"]["missing"], MISSING)
    self.assertIn("not executable: ", ps[b + "three"]["why"])

  def test_nothing_run(self):
    """(f) A word with spaces, a $(…), a ; in quotes: looked for, never run; $VAR and ~ as the shell has them."""
    out = self.sb.tmp / "ran"
    self.study(f"""\
      {{launcher}} "{{prefix}}/bin/a b" x
      {{launcher}} '{{prefix}}/bin/x;touch {out}'
      {{launcher}} {{prefix}}/bin/y "$(touch {out})" `touch {out}`
      {{launcher}} $(touch {out}) {{prefix}}/bin/y
      {{launcher}} ~/mine/prog
      {{launcher}} $HOME/mine/prog
      """)
    prog = self.put("a b", f"#!/bin/sh\ntouch {out}\n")
    self.put("y")
    (self.sb.home / "mine").mkdir()
    shutil.copy(prog, self.sb.home / "mine" / "prog")
    us = self.verify()
    self.assertFalse(out.exists())
    got = [(p["word"], p["ok"], p["why"]) for p in us[0]["result"]["programs"]]
    self.assertEqual([x[1] for x in got], [True, False, True, False, True, True], got)
    self.assertIn("not found: ", got[1][2])
    self.assertEqual(got[3][0::2], (f"$(touch {out})", "known only when it runs: it cannot be checked"))

  def test_what_a_script_may_launch(self):
    """A path of the environment's, a wrapper in some of the runs, the program by a condition, through a function: each looked for."""
    self.study("""\
      wrap=""
      if [ -n "$X" ]; then wrap="nice -n 1"; fi
      exe=one; [ -n "$X" ] && exe=two
      run() { {launcher} $wrap "$@"; }
      run {prefix}/bin/$exe x
      {launcher} "$HOME/mine/three"
      """)
    self.put("one")
    self.put("two")
    (self.sb.home / "mine").mkdir()
    shutil.copy("/bin/true", self.sb.home / "mine" / "three")
    self.check("verified", ("$wrap", True), ("{prefix}/bin/$exe", True), ("$HOME/mine/three", True))
    self.put("one", "broken")
    self.check("failed", ("$wrap", True), ("{prefix}/bin/$exe", False), ("$HOME/mine/three", True))
    self.put("one")
    (self.sb.home / "mine" / "three").unlink()
    self.check("failed", ("$wrap", True), ("{prefix}/bin/$exe", True), ("$HOME/mine/three", False))

  def test_line_without_a_program(self):
    """A {launcher} with no program to be found: said with its line, never verified; a relative path: said, verified."""
    self.study("{launcher} {prefix}/bin/prog\n{launcher} ./gen/x\n{launcher} -n 2\n")
    self.put("prog")
    ps = self.check("failed", ("{prefix}/bin/prog", True), ("./gen/x", None), ("{launcher}", False))
    self.assertEqual((ps["{launcher}"]["line"], ps["{launcher}"]["why"]), (6, "no program found after {launcher}"))
    self.assertIn("a path relative to the run's directory", ps["./gen/x"]["why"])
    u = self.y.verify_state("t")["units"][0]
    self.assertEqual([(p["word"], p["bad"]) for p in u["programs"]], [("{prefix}/bin/prog", False), ("./gen/x", False), ("{launcher}", True)])
    f = self.sb.studies / "t" / "job.sh"
    f.write_text(f.read_text().replace("{launcher} -n 2\n", ""))
    self.assertEqual(self.y.verify_state("t")["units"][0]["state"], "outdated")
    self.check("verified", ("{prefix}/bin/prog", True), ("./gen/x", None))

  def test_environment_of_a_point(self):
    """A path with a variable that a value of the point sets: in each point's environment."""
    self.study("{launcher} {prefix}/bin/$TOOL\n", '[axes]\ntool = ["a", "b"]\n[[use]]\nvalue = "tool"\nas = "env"\ntext = "TOOL"\n')
    self.put("a")
    self.assertEqual(self.check("failed", ("{prefix}/bin/$TOOL", False))["{prefix}/bin/$TOOL"]["failed"][0]["why"].rsplit("/", 1)[1], "b")
    self.put("b")
    self.check("verified", ("{prefix}/bin/$TOOL", True))

  def test_changed(self):
    """Another argument: still verified; another program, or wrapper: outdated."""
    self.study("{launcher} {prefix}/bin/prog --n 1\n")
    self.put("prog")
    self.check("verified", ("{prefix}/bin/prog", True))
    f = self.sb.studies / "t" / "job.sh"
    for new, state in (("prog --n 2", "verified"), ("prog --n {repeat}", "verified"), ("prog2", "outdated"), ("prog {prefix}/bin/prog2", "outdated")):
      f.write_text("#!/bin/bash\n#SBATCH --nodes=1\n{env}\n{launcher} {prefix}/bin/%s\n" % new)
      self.assertEqual(self.y.verify_state("t")["units"][0]["state"], state, new)
    f.write_text("#!/bin/bash\n#SBATCH --nodes=1\n{env}\n{launcher} nice {prefix}/bin/prog\n")
    self.assertEqual(self.y.verify_state("t")["units"][0]["state"], "outdated")


class GuideTest(OnMachine):
  """In a shell there: the check by hand. Its env.sh and job.sh left on the machine, what to type to do it, each program by its
  path as Tab types it; nothing of it in the fingerprint."""

  def run_env(self, *lines, req=()):
    f = self.sb.cfg_dir / "machines" / "local.toml"
    f.write_text(f.read_text() + "[machines.local.envs.default.run]\n" + f"env = {json.dumps(list(lines))}\nrequires_run_env = {json.dumps(list(req))}\n"
                 + 'sbatch = ["--account=abc", "-J mine", "--time=10"]\n')

  def vdir(self, unit="demo.default"):
    return self.sb.root / "studies" / "t" / "verify" / "local@default" / unit

  def test_files_and_commands(self):
    """Its env.sh sourced in bash sets what the check had (a variable not set: said, nothing exits); its job.sh the array's;
    the commands, the failed program first, the launch with it; salloc without the array's own options."""
    self.study("{launcher} {prefix}/bin/prog --n 1\n{launcher} {prefix}/bin/gone\n")
    self.run_env("export FOO=bar", req=["FOO", "NOPE"])
    self.put("prog")
    u = self.verify()[0]
    self.assertEqual(u["state"], "failed")
    env = self.vdir() / "env.sh"
    got = subprocess.run(["bash", "-c", f"source {env}; echo \"FOO=$FOO\"; echo end"], capture_output=True, text=True)
    self.assertEqual((got.stdout, got.returncode), ("FOO=bar\nend\n", 0))
    self.assertIn("NOPE is not set (requires_run_env)", got.stderr)
    self.assertIn("#SBATCH --array=", (self.vdir() / "job.sh").read_text())
    self.assertEqual(sorted(p.name for p in self.vdir().iterdir()), ["env.sh", "job.sh"])  # (no temporary one left)
    g = u["result"]["guide"]
    raw = str(self.put("prog").parent)
    v, prefix = sh_path(str(self.vdir())), sh_path(raw)
    self.assertEqual([(x["what"], x["text"]) for x in g], [
      ("source", f"source {v}/env.sh"), ("launcher", "command -v srun"), ("program", f"ldd {prefix}/gone"), ("program", f"ldd {prefix}/prog"),
      ("sbatch", f"sbatch --test-only {v}/job.sh"), ("salloc", "salloc --account=abc --time=10 --nodes=1"), ("source", f"source {v}/env.sh"),
      ("launch", f"srun {prefix}/gone")])
    self.assertEqual([(x["failed"], x["path"], x["why"]) for x in g if x["what"] == "program"],
                     [(True, f"{raw}/gone", "line 5: {prefix}/bin/gone"), (False, f"{raw}/prog", "line 4: {prefix}/bin/prog")])
    self.put("gone")
    self.assertEqual(self.verify()[0]["result"]["guide"][-1]["text"], f"srun {prefix}/prog")  # (none failed: the first)

  def test_path_escaped(self):
    """A path with = and @ as Tab types it; the directory of a machine's environment by its name there."""
    self.study("{launcher} {prefix}/bin/a=b@c\n")
    p = self.put("a=b@c")
    g = {x["what"]: x for x in self.check("verified", ("{prefix}/bin/a=b@c", True)) and self.verify()[0]["result"]["guide"]}
    self.assertEqual((g["program"]["text"], g["program"]["path"]), (f"ldd {str(p.parent)}/a\\=b\\@c", str(p)))
    self.assertTrue(g["source"]["text"].endswith("/studies/t/verify/local\\@default/demo.default/env.sh"), g["source"])

  def test_two_environments(self):
    """A run group with two builds of a code: an env.sh each, each sourced before its programs."""
    f = self.sb.cfg_dir / "codes" / "demo.toml"
    f.write_text(f.read_text() + '[codes.demo.variants.two]\nenv = "export WHICH=two"\n')
    self.study("# shipyard: for demo\n(\n  {demo.env}\n  {launcher} {demo.prefix}/bin/prog\n)\n# shipyard: end\n", "",
               head='code = "demo"\nvariant = ["default", "two"]\ntargets = ["local%default"]\nrun_groups = [["demo:default", "demo:two"]]\n',
               builds=(("demo", "default"), ("demo", "two")))
    self.put("prog")
    self.put("prog", variant="two")
    u = self.verify()[0]
    self.assertEqual(u["state"], "verified", u["result"])
    d = self.vdir("demo.default,demo.two")
    self.assertEqual(sorted(p.name for p in d.iterdir()), ["env-demo=default.sh", "env-demo=two.sh", "job.sh"])
    got = subprocess.run(["bash", "-c", f"source {d}/env-demo=two.sh; echo \"$WHICH\""], capture_output=True, text=True)
    self.assertEqual(got.stdout, "two\n")
    g = [(x["what"], x["text"].rsplit("/", 1)[-1]) for x in u["result"]["guide"]]
    self.assertEqual(g[:5], [("source", "env-demo\\=default.sh"), ("launcher", "command -v srun"), ("program", "prog"), ("source", "env-demo\\=two.sh"),
                             ("program", "prog")])

  def test_read_only_root(self):
    """Its files not written: the check as before, verified; no line for them."""
    self.study("{launcher} {prefix}/bin/prog\n")
    self.put("prog")
    d = self.sb.root / "studies" / "t"
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o555)
    self.addCleanup(d.chmod, 0o755)
    if os.access(d, os.W_OK):
      self.skipTest("written anyway (root)")
    u = self.verify()[0]
    self.assertEqual(u["state"], "verified", u["result"])
    self.assertEqual([x["what"] for x in u["result"]["guide"]], ["launcher", "program", "salloc", "launch"])
    self.assertFalse((d / "verify").exists())

  def test_fingerprint_as_before(self):
    """The guide is not in the fingerprint: a check stored without it (a shipyard of before) stays verified, and one with it is as one
    without."""
    self.study("{launcher} {prefix}/bin/prog\n")
    self.put("prog")
    before = self.y.verify_units(self.y.study("t"))[0]["fingerprint"]
    self.assertEqual(self.verify()[0]["state"], "verified")
    row = self.y.q("SELECT * FROM verifications WHERE study='t'")[0]
    self.assertEqual(row["fingerprint"], before)
    res = json.loads(row["result"])
    self.assertTrue(res["guide"])
    del res["guide"]
    self.y.x("UPDATE verifications SET result=? WHERE study='t'", (json.dumps(res),))
    u = self.y.verify_state("t")["units"][0]
    self.assertEqual((u["state"], "guide" in u["result"]), ("verified", False))


class ResultTest(unittest.TestCase):
  """verify_result: what the check printed on the machine."""
  PREP = {"wrap": None, "commands": "…", "programs": [{"word": "{prefix}/bin/x", "path": "/r/bin/x"}], "unchecked": [],
          "launcher": "mpirun", "slurm": True}
  OK = "@@env\n@@env-ok\n@@launcher /usr/bin/mpirun\n@@prog 0\n@@path /r/bin/x\n\tlibc.so.6 => /lib/libc.so.6\n@@rc 0\n"
  ACCEPT = "@@sbatch\nsbatch: Job 1 to start at 2026-12-14T10:00:00 using 1 processors\n@@sbatch-rc 0\n"

  def test_all_ok(self):
    r = Verifying.verify_result(self.OK + self.ACCEPT, self.PREP)
    self.assertTrue(r["ok"], r)
    self.assertEqual(r["launcher"], {"command": "mpirun", "path": "/usr/bin/mpirun", "ok": True})
    self.assertEqual(r["slurm"]["summary"], "Slurm accepts it; it would start at 2026-12-14 10:00:00")

  def test_launcher_not_found(self):
    r = Verifying.verify_result(self.OK.replace("@@launcher /usr/bin/mpirun", "@@nolauncher mpirun") + self.ACCEPT, self.PREP)
    self.assertFalse(r["ok"])
    self.assertIs(r["launcher"]["ok"], False)

  def test_slurm_rejects(self):
    r = Verifying.verify_result(self.OK + "@@sbatch\nsbatch: error: Invalid qos specification\n@@sbatch-rc 1\n", self.PREP)
    self.assertFalse(r["ok"])
    self.assertEqual(r["slurm"]["summary"], "Slurm rejects it")
    self.assertIn("Invalid qos", r["slurm"]["text"])

  def test_shell_launcher_no_slurm(self):
    r = Verifying.verify_result(self.OK, {**self.PREP, "slurm": False})
    self.assertTrue(r["ok"])
    self.assertIsNone(r["slurm"])

  def test_guide(self):
    """The guide as it went: a line of a file not written left out; a program by the path found, one not found as written."""
    guide = [{"what": "source", "text": "source /v/env.sh", "files": ["env.sh"], "why": "env"},
             {"what": "program", "k": 0, "pre": [], "word": "{prefix}/bin/x", "why": "line 3"},
             {"what": "sbatch", "text": "sbatch --test-only /v/job.sh", "files": ["job.sh"], "why": "Slurm"},
             {"what": "launch", "launch": "srun -n 2", "why": "on a node"}]
    r = Verifying.verify_result("@@wrote env.sh\n" + self.OK.replace("/r/bin/x", "/r/a=b/x") + self.ACCEPT, {**self.PREP, "guide": guide})
    self.assertEqual([(g["what"], g["text"]) for g in r["guide"]], [("source", "source /v/env.sh"), ("program", "ldd /r/a\\=b/x"),
                                                                   ("launch", "srun -n 2 /r/a\\=b/x")])
    self.assertEqual(guide_of(guide, set(), {0: {"path": "x", "found": False, "ok": False}})[0]["text"], "command -v {prefix}/bin/x")
    self.assertNotIn("guide", Verifying.verify_result(self.OK, self.PREP))  # (no guide asked: none)

  def test_environment_changed_a_warning(self):
    env = [{"build": "x:default", "id": 3, "diff": ["module cray-mpich: 8.1.28 -> 8.1.30"], "missing": [], "error": None},
           {"build": "y:default", "id": 4, "diff": [], "missing": [], "error": None}]
    r = Verifying.verify_result(self.OK + self.ACCEPT, self.PREP, env)
    self.assertTrue(r["ok"])
    self.assertEqual([e["build"] for e in r["changed"]], ["x:default"])
    self.assertEqual(r["warnings"], 1)


class PointsVerifyTest(OnMachine):
  """A study of data points (docs/plan/40-data-points.md §5): each step script verified (per machine, build and step: what an
  attempt of it launches, its setup before it); a version for other machines its own; the state per step; remembered."""

  def points(self, b_script="{launcher} {prefix}/bin/two --n {n}\n", more=""):
    self.sb.add_study("t", textwrap.dedent(f"""\
      code = "demo"
      targets = ["local%default"]
      sbatch = ["--nodes=1"]
      setup = "export A=1\\n"
      [axes]
      n = [1, 2]
      [[step]]
      name = "a"
      time = "00:05:00"
      script = "{{launcher}} {{prefix}}/bin/one --n {{n}}"
      [[step]]
      name = "b"
      time = "00:05:00"
      script = \'\'\'{b_script}\'\'\'
      """) + more)
    self.y = getattr(self, "y", None) or self.yard()
    if not self.y.q("SELECT 1 FROM builds"):
      self.y.x("INSERT INTO builds (code, machine, variant, state, kind, finished) VALUES ('demo', 'local%default', 'default', 'done', 'build', ?)", (time.time(),))

  def test_each_step_script(self):
    self.points()
    self.put("one")
    self.put("two", "broken")
    us = self.verify()
    self.assertEqual([(u["step"], u["label"], u["state"]) for u in us], [("a", "a", "verified"), ("b", "b", "failed")])
    self.assertEqual([(p["word"], p["ok"]) for p in us[0]["result"]["programs"]], [("{prefix}/bin/one", True)])
    self.assertEqual([(p["line"], p["in"], p["text"]) for p in us[0]["programs"]], [(1, "step", "{launcher} {prefix}/bin/one --n {n}")])  # (its line of the step script)
    self.assertEqual(us[1]["result"]["programs"][0]["missing"], MISSING)
    self.assertEqual(self.y.verify_notice("t").split(" — ")[0], "not verified: local%default (failed)")
    self.put("two")
    self.assertEqual([u["state"] for u in self.verify(units=[["local%default", "default", "demo", "b"]])], ["verified", "verified"])
    self.assertIsNone(self.y.verify_notice("t"))
    self.points("{launcher} {prefix}/bin/three --n {n}\n")  # (its step script changed: that step's check outdated)
    self.assertEqual([u["state"] for u in self.y.verify_state("t")["units"]], ["verified", "outdated"])


if __name__ == "__main__":
  unittest.main()
