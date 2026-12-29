"""A run's files copied back as a stream (hub.py sh_stream, runs/collect.py collect_run): what comes is unpacked beside
the run's directory and put in its place when all is there; a copy that fails keeps what was there and leaves nothing
behind; the memory it takes does not grow with the files. And the readers of a run's files that take only a part of one
(read_end, big_binary)."""

import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.support import SRC, Sandbox
from shipyard import oneconn
from shipyard.common import read_end
from shipyard.hub import Disconnected, SshTarget
from shipyard.runs.collect import Collecting
from shipyard.studies import extract as extract_mod
from shipyard.studies import extract_metrics, failure_reason

TAR = shutil.which("tar")

# ssh of the tests: HOST "bash -s", here; $CUT: only its first bytes, then the connection is gone
FAKE_SSH = """\
#!/bin/bash
if [ -n "$CUT" ]; then
  bash -c "$2" | head -c "$CUT"
  echo "client_loop: send disconnect: Broken pipe" >&2
  exit 255
fi
exec bash -c "$2"
"""


class Contact:
  """The hub of a target: what it was told of the connection."""

  def __init__(self):
    self.said = []

  def contact_ok(self, name):
    self.said.append("ok")

  def contact_failed(self, name, error):
    self.said.append(error)


class Target(SshTarget):
  def __init__(self, local=True):
    self.hub, self.name, self.host, self.local = Contact(), "m", None if local else "there", local


class Yard(Collecting):
  """As much of a Yard as collect_run needs."""

  def __init__(self):
    self.copied = self.times = None

  def x(self, sql, args):
    self.copied, self.times = json.loads(args[0]), json.loads(args[3])


class Case(unittest.TestCase):
  def setUp(self):
    t = tempfile.TemporaryDirectory()
    self.addCleanup(t.cleanup)
    self.tmp = Path(t.name)
    ssh = self.tmp / "ssh"
    ssh.write_text(FAKE_SSH)
    ssh.chmod(0o755)
    for p in (mock.patch.object(SshTarget, "through", lambda m, path: [str(ssh)]), mock.patch.object(SshTarget, "socket_path", lambda m: str(self.tmp / "none"))):
      p.start()
      self.addCleanup(p.stop)

  def cut(self, n):
    p = mock.patch.dict(os.environ, {"CUT": str(n)})
    p.start()
    self.addCleanup(p.stop)

  def gone(self, pid_file):
    """The process that wrote its pid there has ended."""
    pid, end = int(Path(pid_file).read_text()), time.time() + 5
    while time.time() < end:
      try:
        if Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z":
          return True
      except OSError:
        return True
      time.sleep(0.05)
    return False


class ConnectTest(Case):
  def test_login_banner(self):
    """A login refused by a machine that greets with a long banner: the error says why (its end), all it said is kept."""
    ssh = self.tmp / "refused"
    ssh.write_text("#!/bin/bash\n[[ \" $* \" == *' -O check '* ]] && exit 1\n"
                   "for i in $(seq 40); do printf 'greeting line %d\\r\\n' $i >&2; done; echo 'x@there: Permission denied (publickey).' >&2; exit 255\n")
    ssh.chmod(0o755)
    m, said = Target(False), {}
    m.hub.contact_failed = lambda name, error: said.update({name: error})
    with mock.patch.object(oneconn, "SSH_BASE", [str(ssh)]), self.assertRaises(RuntimeError) as e:
      m.connect()
    self.assertRegex(str(e.exception), r"^Connecting to there failed: x@there: Permission denied \(publickey\)\. If it needs a password or MFA, ")
    self.assertNotIn("greeting", str(e.exception))
    self.assertEqual([len(said["m"].splitlines()), said["m"].splitlines()[-1]], [41, "x@there: Permission denied (publickey)."])


class StreamTest(Case):
  def test_whole_output_as_it_comes(self):
    for local in (True, False):
      m, got = Target(local), []
      said = m.sh_stream("head -c 300000 /dev/zero; echo end; echo a word >&2", lambda out: got.extend(iter(out.read, b"")))
      self.assertEqual(b"".join(got), bytes(300000) + b"end\n")
      self.assertLessEqual(max(map(len, got)), 65536)
      self.assertEqual(said, "a word")
      self.assertEqual(m.hub.said, [] if local else ["ok"])

  def test_errors(self):
    for local in (True, False):
      m = Target(local)
      with self.assertRaisesRegex(RuntimeError, "^m: no such thing$"):
        m.sh_stream("echo part; echo no such thing >&2; exit 3", lambda out: None)
      with self.assertRaisesRegex(RuntimeError, "^m: exit code 4$"):
        m.sh_stream("exit 4", lambda out: None)
      self.assertEqual(m.hub.said, [], "a command that fails: no connection problem")
    self.cut(3)
    with self.assertRaisesRegex(RuntimeError, "^m: client_loop"):
      m.sh_stream("echo whole", lambda out: out.read())
    self.assertEqual(m.hub.said, ["client_loop: send disconnect: Broken pipe"])

  def test_disconnected(self):
    m = Target(False)
    m.disconnected = True
    with self.assertRaises(Disconnected):
      m.sh_stream("true", lambda out: None)

  def test_much_on_stderr(self):
    """More than a pipe holds, before anything on stdout: no deadlock; the end of it kept."""
    got = []
    said = Target().sh_stream("head -c 500000 /dev/zero | tr '\\0' x >&2; echo last >&2; echo out", lambda out: got.append(out.read()), timeout=20)
    self.assertEqual(got, [b"out\n"])
    self.assertTrue(said.endswith("xlast"))
    self.assertLessEqual(len(said), 65536)

  def test_timeout_is_without_a_byte(self):
    m, got = Target(False), []
    m.sh_stream("for i in 1 2 3 4 5 6; do echo $i; sleep 0.3; done", lambda out: got.extend(iter(out.read, b"")), timeout=1)
    self.assertEqual(b"".join(got), b"1\n2\n3\n4\n5\n6\n", "1.8 s in all, never 1 s without one")
    with self.assertRaises(subprocess.TimeoutExpired):
      m.sh_stream("echo 1; sleep 30", lambda out: got.extend(iter(out.read, b"")), timeout=0.5)
    self.assertEqual(m.hub.said, ["ok", "no answer within 0.5 s"])

  def test_error_here_ends_the_script(self):
    """Its children too (its process group)."""
    f = self.tmp / "pid"

    def read(out):
      out.read()
      raise OSError(28, "No space left on device")
    with self.assertRaisesRegex(OSError, "No space left"):
      Target().sh_stream(f"sleep 60 & echo $! > {f}; echo part; wait", read)
    self.assertTrue(self.gone(f))


class CollectTest(Case):
  def setUp(self):
    super().setUp()
    self.y = Yard()
    self.there = self.tmp / "there"
    self.there.mkdir()
    self.s = SimpleNamespace(runs_dir=self.tmp / "runs", collect=["*"])
    self.r = {"id": 1, "target": "m", "slug": "n=1", "rep": 1, "run_dir": str(self.there)}
    self.local = self.tmp / "runs/m/n=1/1"

  def collect(self, m=None, problems=None):
    return self.y.collect_run(m or Target(), self.s, self.r, problems)

  def files(self, d=None):
    d = d or self.local
    return sorted(f.relative_to(d).as_posix() for f in d.rglob("*") if not f.is_dir())

  def old(self):
    """The run's files as copied back before."""
    self.local.mkdir(parents=True)
    (self.local / "before").write_text("old\n")

  def assertKept(self):
    self.assertEqual(self.files(), ["before"])
    self.assertEqual([p.name for p in self.local.parent.iterdir()], ["1"], "nothing left beside it")

  def test_contents_modes_times_names(self):
    for k, (name, text, mode) in enumerate([("stdout", "out\n", 0o644), ("a file", "a\n", 0o640), ("-dash", "d\n", 0o600),
                                            ("sub dir/é x", "é\n", 0o755), ("job.sh", "#!\n", 0o755), ("env.sh", "e\n", 0o644)]):
      f = self.there / name
      f.parent.mkdir(exist_ok=True)
      f.write_text(text)
      f.chmod(mode)
      os.utime(f, (1.6e9 + k, 1.6e9 + k))
    (self.there / "latest").symlink_to("a file")
    os.link(self.there / "a file", self.there / "zlink")
    (self.there / "shipyard.started").write_text("1\n")
    for local in (True, False):
      problems = []
      self.assertEqual(self.collect(Target(local), problems), self.local)
      want = sorted(set(self.files(self.there)) - {"shipyard.started"})
      self.assertEqual(self.files(), want)
      for f in want:
        a, b = self.there / f, self.local / f
        self.assertEqual((b.read_text(), b.stat().st_mode, b.stat().st_mtime), (a.read_text(), a.stat().st_mode, a.stat().st_mtime), f)
      self.assertEqual(os.readlink(self.local / "latest"), "a file")
      self.assertEqual(problems, [])
      self.assertEqual(self.y.copied, {f: [(self.there / f).stat().st_size, int((self.there / f).stat().st_mtime)] for f in want if f != "latest"})
      self.assertEqual([p.name for p in self.local.parent.iterdir()], ["1"])

  def test_times_to_the_ns(self):
    """The modification time as it was there, to the ns (tar has whole seconds); the original's change and creation times
    kept (Linux sets neither); names with a newline, quotes. Without a temporary file there (TMPDIR not writable): the
    files all the same, to the second, no times."""
    names = ["a", "new\nline", "it's \"q\"", "d/-x"]
    for n in names:
      (self.there / n).parent.mkdir(exist_ok=True)
      (self.there / n).write_text(n)
      os.utime(self.there / n, ns=(1, 1700000000_123456789))
    for local in (True, False):
      self.collect(Target(local))
      self.assertEqual(sorted(self.y.times), sorted(names))
      for n in names:
        a, b = (self.there / n).stat(), (self.local / n).stat()
        self.assertEqual(b.st_mtime_ns, 1700000000_123456789, n)
        mtime, ctime, btime = self.y.times[n]
        self.assertAlmostEqual(mtime, 1700000000.123456789, places=5)
        self.assertAlmostEqual(ctime, a.st_ctime, places=5)
        self.assertTrue(btime is None or 1.6e9 < btime <= a.st_ctime + 1, btime)
        self.assertEqual(self.y.copied[n], [len(n), 1700000000])
    tmp = self.tmp / "t"  # (its file of the times: none left there, also when the copy is cut short)
    tmp.mkdir()
    for n in (0, 3, 700):
      with mock.patch.dict(os.environ, {"TMPDIR": str(tmp), "CUT": str(n)}), self.assertRaises(RuntimeError):
        self.collect(Target(False))
    self.assertEqual(list(tmp.iterdir()), [])
    closed = self.tmp / "closed"
    closed.mkdir(mode=0o500)
    with mock.patch.dict(os.environ, {"TMPDIR": str(closed)}):
      self.collect()
    self.assertEqual((self.files(), self.y.times), (sorted(names), {}))
    self.assertEqual((self.local / "a").stat().st_mtime_ns, 1700000000_000000000)

  def test_nothing_to_copy(self):
    self.old()
    self.assertEqual(list(self.collect().iterdir()), [])

  def test_directory_gone(self):
    """Nothing to copy is not a directory that is not there (a scratch emptied, not mounted): said, what is here stays."""
    self.r["run_dir"] = str(self.tmp / "not there")
    for local in (True, False):
      with self.assertRaisesRegex(RuntimeError, r"its directory is not there: .*/not\\ there"):  # (escaped as in a shell)
        self.collect(Target(local))
    self.assertFalse((self.tmp / "runs/m").exists())
    self.old()
    with self.assertRaisesRegex(RuntimeError, "its directory is not there"):
      self.collect()
    self.assertKept()
    self.assertIsNone(self.y.copied)

  def test_cut_short(self):
    """In the middle of a file, and between two (which tarfile takes for the end): an error, what was there stays."""
    (self.there / "a").write_bytes(b"x" * 1000)
    (self.there / "b").write_bytes(b"x" * 100000)
    self.old()
    for n in (50000, 1536, 1600, 0):
      self.cut(n)
      m = Target(False)
      with self.assertRaisesRegex(RuntimeError, "Broken pipe"):
        self.collect(m)
      self.assertKept()
      self.assertIn("Broken pipe", m.hub.said[0])
    self.assertIsNone(self.y.copied)

  def test_nothing_left_behind_the_first_time(self):
    (self.there / "a").write_bytes(b"x" * 100000)
    self.cut(5000)
    with self.assertRaises(RuntimeError):
      self.collect(Target(False))
    self.assertEqual(list((self.tmp / "runs").iterdir()), [])

  def fake_tar(self, script):
    """tar of the machine: script."""
    d = self.tmp / "bin"
    d.mkdir(exist_ok=True)
    (d / "tar").write_text("#!/bin/bash\n" + script)
    (d / "tar").chmod(0o755)
    p = mock.patch.dict(os.environ, {"PATH": f"{d}:{os.environ['PATH']}"})
    p.start()
    self.addCleanup(p.stop)

  def test_tar_fails_midway(self):
    (self.there / "a").write_text("a\n")
    self.old()
    self.fake_tar(f'{TAR} "$@" | head -c 1024\necho "tar: a: Cannot allocate memory" >&2\nexit 2\n')
    with self.assertRaisesRegex(RuntimeError, "m: tar: a: Cannot allocate memory"):
      self.collect()
    self.assertKept()
    self.fake_tar("echo no archive at all, whatever the machine says before it\nexit 0\n")
    with self.assertRaises(tarfile.TarError):
      self.collect()
    self.assertKept()

  def test_files_gone_or_changed_while_read(self):
    """One gone meanwhile, tar's exit 1 (one that changed): the others all the same, no problem of it."""
    (self.there / "a").write_text("a\n")
    (self.there / "gone").write_text("g\n")
    (self.there / "z").write_text("z\n")
    self.fake_tar(f'rm -f gone\n{TAR} "$@" || exit\necho "tar: ./z: file changed as we read it" >&2\nexit 1\n')
    problems = []
    self.collect(problems=problems)
    self.assertEqual((self.files(), problems), (["a", "z"], []))

  @unittest.skipIf(os.geteuid() == 0, "root reads any file")
  def test_file_not_readable_and_link_out_of_it(self):
    """The others all the same; those named (a directory too; a link as it is there, not as beside the run's here)."""
    for n in ("a", "secret", "z"):
      (self.there / n).write_text(n)
    (self.there / "secret").chmod(0)
    (self.there / "m").symlink_to(self.tmp / "ssh")
    (self.there / "n").symlink_to("../ssh")
    (self.there / "d/closed").mkdir(parents=True)
    (self.there / "d/closed").chmod(0)
    self.addCleanup((self.there / "d/closed").chmod, 0o755)
    self.s.collect = ["*", "d"]
    problems = []
    self.collect(problems=problems)
    self.assertEqual(self.files(), ["a", "z"])
    self.assertEqual(len(problems), 1)
    only = "(only relative ones within the run's directory are)"
    self.assertEqual(problems[0], f"collect: not copied back: m: a link to {self.tmp / 'ssh'} {only}; n: a link to ../ssh {only}; "
                                  "d/closed: Permission denied; secret: Cannot open: Permission denied")

  def test_no_room_here(self):
    (self.there / "a").write_text("a\n")
    self.old()
    with mock.patch("tarfile.TarFile.extract", side_effect=OSError(28, "No space left on device")):
      with self.assertRaisesRegex(OSError, "No space left"):
        self.collect()
    self.assertKept()

  def test_leftovers(self):
    """Of a shipyard killed while it copied: away at the next copy; those of another one that copies now, or of another
    run, stay. Killed between taking the old files away and putting the new ones there: the old ones are back."""
    (self.there / "a").write_text("a\n")
    top = self.local.parent
    for n in (".1.copying-dead", ".1.copying-live", ".11.copying-x"):
      (top / n / "files").mkdir(parents=True)
      (top / n / "files/part").write_text("p")
      (top / n / "lock").touch()
    (top / ".1.copying-dead/was").mkdir()
    (top / ".1.copying-dead/was/before").write_text("old\n")
    with open(top / ".1.copying-live/lock", "w") as f:
      fcntl.flock(f, fcntl.LOCK_EX)
      self.y.copy_leftovers(self.local)
      self.assertEqual(self.files(), ["before"])
      self.collect()
      self.assertEqual(self.files(), ["a"])
      self.assertEqual(sorted(p.name for p in top.iterdir()), [".1.copying-live", ".11.copying-x", "1"])
    self.y.remove_local(self.local)  # (the run reset)
    self.assertEqual([p.name for p in top.iterdir()], [".11.copying-x"])

  def test_seen_by_nobody(self):
    """While it copies: no name a glob over the runs takes for one."""
    seen = []

    class M(Target):
      def sh_stream(m, *a, **kw):
        seen.extend(p.name for p in self.local.parent.glob("*") if not p.name.startswith("."))
        seen.extend(self.local.parent.glob("1*"))
        return super().sh_stream(*a, **kw)
    self.collect(M())
    self.assertEqual(seen, [])

  @unittest.skipUnless(Path("/proc/self/status").exists(), "no /proc")
  def test_memory(self):
    """A run of 200 MB (no blocks of its own there: sparse): the process takes no more for it."""
    for n in ("a.bin", "b.bin"):
      with open(self.there / n, "wb") as f:
        f.truncate(100_000_000)
    code = textwrap.dedent("""\
      import re, sys
      from pathlib import Path
      from types import SimpleNamespace
      sys.path[:0] = sys.argv[1:3]
      from tests.unit.test_collect import Target, Yard
      from shipyard.common import read_end
      peak = lambda: int(re.search(r"VmHWM:\\s+(\\d+)", Path("/proc/self/status").read_text())[1])
      before = peak()
      d = Yard().collect_run(Target(), SimpleNamespace(runs_dir=Path(sys.argv[4]), collect=["*"]),
                             {"id": 1, "target": "m", "slug": "n=1", "rep": 1, "run_dir": sys.argv[3]})
      assert sum(f.stat().st_size for f in d.iterdir()) == 200_000_000
      assert read_end(d / "a.bin", 1000) == (bytes(1000), 100_000_000)
      print((peak() - before) // 1024)
      """)
    r = subprocess.run([sys.executable, "-c", code, str(SRC), str(SRC.parent), str(self.there), str(self.tmp / "runs")],
                       capture_output=True, text=True, timeout=120)
    self.assertEqual(r.returncode, 0, r.stderr)
    self.assertLess(int(r.stdout), 50, "MB")


class CopyBackTest(unittest.TestCase):
  """copy_back: why a copy failed, and the files it could not copy, in the run's problems, also once its values are
  taken anew."""

  @staticmethod
  def timed(sb):
    """Its study takes the value time."""
    with open(next(sb.tmp.rglob("demo/study.toml")), "a") as f:
      f.write("\n[[extract]]\nname = \"time\"\nregex = 'time: (.*)'\n")

  def test_problems(self):
    with contextlib.closing(Sandbox()) as sb, sb.patched_env():
      self.timed(sb)
      y = sb.yard()
      self.addCleanup(y.db.close)
      there = sb.tmp / "there"
      there.mkdir()
      (there / "stdout").write_text("time: 0.5\n")
      (there / "stderr").symlink_to(sb.tmp / "elsewhere")
      (sb.tmp / "elsewhere").write_text("")
      rid = y.x("INSERT INTO runs (study, target, pkey, rep, slug, point, state, run_dir) VALUES "
                "('demo', 'local%default', '{\"n\": 1}', 1, 'n=1', '{\"n\": 1}', 'completed', ?)", (str(there),))[0]
      m, s = y.machine("local%default"), y.study("demo")
      probs = lambda: json.loads(y.one("SELECT problems FROM runs WHERE id=?", (rid,))["problems"])  # noqa: E731
      y.run_finished(m, rid)
      copy = [p for p in probs() if p.startswith("collect: ")]
      self.assertEqual(copy, [f"collect: not copied back: stderr: a link to {sb.tmp / 'elsewhere'} (only relative ones within the run's directory are)"])
      y.write_results(s, again=True)
      self.assertEqual(probs()[0], copy[0])
      with mock.patch.object(m, "sh_stream", side_effect=RuntimeError("local: gone")):
        y.run_finished(m, rid)
      self.assertEqual(probs(), ["collect: local: gone"])
      self.assertEqual(json.loads(y.one("SELECT metrics FROM runs WHERE id=?", (rid,))["metrics"]), {"time": 0.5})  # (of the files here)

  def test_directory_gone_and_run_deleted(self):
    """The directory of a run that ended is not there: its copy back failed (not: it wrote nothing); one made again then
    (shipyard was stopped in between) leaves the files and values there are. A run deleted meanwhile: nothing of it left."""
    with contextlib.closing(Sandbox()) as sb, sb.patched_env():
      self.timed(sb)
      y = sb.yard()
      self.addCleanup(y.db.close)
      there, m, s = sb.tmp / "there", y.machine("local%default"), y.study("demo")
      rid = sb.add_run(y, "demo", "n=1", "completed", run_dir=str(there), copied=None, asked=None, metrics=None)
      row = lambda: y.one("SELECT * FROM runs WHERE id=?", (rid,))  # noqa: E731
      local = y.local_run_dir(s, row())
      shutil.rmtree(local, ignore_errors=True)
      y.run_finished(m, rid)
      self.assertEqual(json.loads(row()["problems"]), [f"collect: local: its directory is not there: {there}"])
      self.assertEqual({x["why"] for x in y.run_states(s)[rid]["missing"]}, {"its copy back failed"})
      there.mkdir()
      (there / "stdout").write_text("time: 0.5\n")
      y.run_finished(m, rid)
      shutil.rmtree(there)
      y.x("UPDATE runs SET copying=1 WHERE id=?", (rid,))
      y.poll_runs()
      self.assertEqual((json.loads(row()["metrics"]), (local / "stdout").read_text(), row()["copying"]), ({"time": 0.5}, "time: 0.5\n", None))
      there.mkdir()
      (there / "stdout").write_text("time: 0.5\n")
      collect = y.collect_run

      def deleted(*a):
        y.x("DELETE FROM runs WHERE id=?", (rid,))
        return collect(*a)
      with mock.patch.object(y, "collect_run", deleted):
        y.run_finished(m, rid)
      self.assertFalse(local.exists())

  def test_results_one_at_a_time(self):
    """Two threads writing a study's results (a run copied back, the results anew): the later one has what is there then
    and is written last; with the lock of the yard held (a machine renamed) it is not waited for."""
    with contextlib.closing(Sandbox()) as sb, sb.patched_env():
      y = sb.yard()
      self.addCleanup(y.db.close)
      s, order, begun, go = y.study("demo"), [], threading.Event(), threading.Event()
      def write(s, again):
        n = sum(x.endswith("begins") for x in order)
        order.append(f"{n} begins")
        if not n:
          begun.set()
          go.wait(10)
        order.append(f"{n} ends")
      with mock.patch.object(y, "_write_results", write):
        one, two = (threading.Thread(target=y.write_results, args=(s,), daemon=True) for _ in range(2))
        one.start()
        begun.wait(10)
        two.start()
        two.join(0.3)
        self.assertEqual(order, ["0 begins"])
        go.set()
        one.join(10), two.join(10)
        self.assertEqual(order, ["0 begins", "0 ends", "1 begins", "1 ends"])
        order.clear(), begun.clear(), go.clear()
        one = threading.Thread(target=y.write_results, args=(s,), daemon=True)
        one.start()
        begun.wait(10)
        with y.lock:
          y.write_results(s)
        self.assertEqual(order, ["0 begins", "1 begins", "1 ends"])
        go.set()
        one.join(10)

  def test_preview_of_a_long_file(self):
    """Post-process shows the start of a run's long output, said so; its values are of the whole."""
    with contextlib.closing(Sandbox()) as sb, sb.patched_env():
      y = sb.yard()
      self.addCleanup(y.db.close)
      there = sb.tmp / "there"
      there.mkdir()
      rid = y.x("INSERT INTO runs (study, target, pkey, rep, slug, point, state, run_dir) VALUES "
                "('demo', 'local%default', '{\"n\": 1}', 1, 'n=1', '{\"n\": 1}', 'completed', ?)", (str(there),))[0]
      post = {"extract": [{"name": "t", "regex": r"^t (\d+)"}]}
      for text, size in (("t 1\n" + "é" * 299990 + "\nt 2\n", 299999), ("t 1\n" + "é" * 300000 + "\nt 2\n", 600009), ("", 0)):
        (there / "stdout").write_text(text)
        y.run_finished(y.machine("local%default"), rid)
        out = y.process_preview("demo", post, run_id=rid)
        self.assertEqual((out["file"]["text"], out["file"]["size"]), (text[:300000], size))
        self.assertEqual(out["runs"][0]["metrics"], {"t": 2.0} if text else {})


class PartsTest(Case):
  def test_read_end(self):
    f = self.tmp / "f"
    f.write_bytes(b"0123456789")
    self.assertEqual([read_end(f, n) for n in (3, 10, 99, 0)], [(b"789", 10), (b"0123456789", 10), (b"0123456789", 10), (b"", 10)])

  def test_failure_reason_of_a_long_output(self):
    (self.tmp / "stderr").write_text("Error: early\n" + "x\n" * 150000 + "Error: late\n")
    self.assertEqual(failure_reason(self.tmp, "1"), "exit 1: Error: late")

  def test_big_binary_a_wildcard_matches(self):
    """Not read for a text pattern; one the value names, and text, are."""
    (self.tmp / "p.sqlite").write_bytes(b"SQLite format 3\0" + b"t = 1\n" * 100)
    (self.tmp / "p.txt").write_text("x\n" * 100 + "t = 2\n")

    def take(pat):
      e = {"name": "t", "file": pat, "how": "regex", "regex": r"^t = (\d+)", "match": "all"}
      return extract_metrics(SimpleNamespace(extract=[e], hook=lambda *a: None), self.tmp, {})
    self.assertEqual(take("p.*")[0]["t"][-1], 2)
    self.assertGreater(len(take("p.*")[0]["t"]), 1)
    with mock.patch.object(extract_mod, "BIG_FILE", 150):
      self.assertEqual(take("p.*"), ({"t": [2.0]}, []))
      self.assertGreater(len(take("p.sqlite")[0]["t"]), 1)
      out, problems = take("*.sqlite")
      self.assertEqual(out, {})
      self.assertIn("p.sqlite: not text", problems[0])


if __name__ == "__main__":
  unittest.main()
