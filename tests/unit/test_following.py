"""Each machine followed and its runs' files copied back by itself (jobs/polling.py, runs/collect.py), its connection looked at
beside the answers (looks.py): one that hangs holds up its own only; who asks for it (⟳, the command line) waits for all."""

import csv
import threading
import time
from unittest import mock

from tests.unit.test_states import T, Case

from shipyard.hub import SshTarget
from shipyard.machines import Machine

OTHER = "other%default"
SLURM = 'run = { scheduler = "slurm", launch = "srun" }\n'


class FollowCase(Case):
  """Two machines that are this one, a run and a build of each ended by what is in their directories."""
  def setUp(self):
    y, sb = self.y, self.sb
    sb.write("machines/other.toml", f'[machines.other]\nroot = "{sb.root}"\n{SLURM}[machines.other.envs.default]\n')
    sb.write("codes/demo.toml", f'[codes.demo]\npath = "{sb.code}"\nmachines = ["local", "other"]\nbuild_system = "cmake"\n')
    for t in ("runs", "builds", "arrays"):
      y.x(f"DELETE FROM {t}")
    y._run_poll_at = {}
    self.study(axes="n = [1, 2, 3]", tail='[[extract]]\nname = "time"\nregex = "time: (.*)"')
    toml = y.study(self.name).path
    toml.write_text(toml.read_text().replace(f'["{T}"]', f'["{T}", "{OTHER}"]'))

  def under_way(self, slug="n=1", target=T, ended=True, **cols):
    """A run of the study that runs, as far as is known here."""
    array = self.y.x("INSERT INTO arrays (study, target, launcher) VALUES (?, ?, 'slurm')", (self.name, target))[0]
    rid = self.run_(slug, "running", target=target, array=array, submitted=time.time(), finished=None, **cols)
    d = self.sb.root / "runs" / str(rid)
    d.mkdir(parents=True)
    (d / "stdout").write_text(f"time: {rid}\n")
    self.y.x("UPDATE runs SET run_dir=? WHERE id=?", (str(d), rid))
    if ended:
      self.ends(rid)
    return rid

  def ends(self, rid):
    (self.sb.root / "runs" / str(rid) / "shipyard.exit").write_text(f"0 {int(time.time())}\n")

  def building(self, target=T):
    bid = self.y.x("INSERT INTO builds (code, machine, variant, state, kind) VALUES ('demo', ?, 'default', 'running', 'test')", (target,))[0]
    d = self.sb.root / "jobs" / str(bid)
    d.mkdir(parents=True)
    (d / "exit").write_text("0\n")
    (d / "log").write_text("done\n")
    self.y.x("UPDATE builds SET jobdir=? WHERE id=?", (str(d), bid))
    return bid

  def held(self, name, *of):
    """What these functions of a machine do waits until the event given is set; {function: threads that came}."""
    go, came = threading.Event(), []
    self.addCleanup(go.set)
    for fn in of:
      real = getattr(Machine, fn)

      def waits(m, *a, real=real, fn=fn, **kw):
        if m.name == name:
          came.append(fn)
          go.wait(60)
        return real(m, *a, **kw)
      self.enterContext(mock.patch.object(Machine, fn, waits))
    return go, came

  def row(self, rid):
    r = self.y.one("SELECT * FROM runs WHERE id=?", (rid,))
    return r["state"], r["copying"] is not None, r["metrics"]

  def once(self):
    """What the poller does each time."""
    self.y.poll(wait=False)
    self.y.poll_runs(wait=False)

  def until(self, what, msg=""):
    self.sb.wait_for(what, 20, every=0.02, msg=msg)

  def results(self):
    with open(self.y.study(self.name).results, newline="") as f:
      return {int(r["run"]): float(r["time"]) for r in csv.DictReader(f)}


class FollowTest(FollowCase):
  def test_one_machine_hangs(self):
    """The other's build and run are known and copied back; its own as last known, then too."""
    go, came = self.held("other", "sh")
    builds, runs = [self.building(x) for x in (OTHER, T)], [self.under_way(target=x) for x in (OTHER, T)]
    state = lambda i: self.y.one("SELECT state FROM builds WHERE id=?", (builds[i],))["state"]  # noqa: E731
    self.once()
    self.until(lambda: self.row(runs[1]) == ("completed", False, f'{{"time": {runs[1]}.0}}') and state(1) == "done")
    self.assertEqual(self.results(), {runs[1]: runs[1]})
    self.until(lambda: len(came) == 2)
    self.y._run_poll_at = {}
    self.once()  # (not asked again while it is)
    self.assertEqual((self.row(runs[0])[0], state(0), came), ("running", "running", ["sh"] * 2))
    go.set()
    self.until(lambda: self.row(runs[0])[:2] == ("completed", False) and state(0) == "done")
    self.assertEqual(self.results(), {i: i for i in runs})

  def test_a_copy_holds_up_no_state(self):
    """A run's files still on their way: the same machine is asked on, what ends meanwhile is copied behind it, one at a time."""
    go, came = self.held("local", "sh_stream")
    a, b = self.under_way(), self.under_way("n=2", ended=False)
    self.once()
    self.until(lambda: came)
    self.assertEqual((self.row(a)[:2], self.row(b)[:2]), (("completed", True), ("running", False)))
    self.ends(b)
    self.y._run_poll_at = {}
    self.once()
    self.until(lambda: self.row(b)[:2] == ("completed", True))
    self.once()
    self.assertEqual(came, ["sh_stream"])
    go.set()
    self.until(lambda: not self.row(a)[1] and not self.row(b)[1])
    self.assertEqual((self.results(), came), ({a: a, b: b}, ["sh_stream"] * 2))

  def test_who_asks_waits(self):
    """⟳, the command line: the states and the copies are there after it; another study's machine is not waited for."""
    go, came = self.held("local", "sh_stream")
    a, name = self.under_way(), self.name
    self.name = self.study(name="elsewhere", axes="n = [1]")
    other = self.under_way(target=OTHER)
    self.name = name
    self.held("other", "sh")
    t = threading.Thread(target=self.y.poll_runs, args=(name,), daemon=True)
    t.start()
    self.until(lambda: came)
    t.join(0.2)
    self.assertTrue(t.is_alive())
    go.set()
    t.join(20)
    self.assertFalse(t.is_alive())
    self.assertEqual((self.row(a), self.row(other)[0]), (("completed", False, f'{{"time": {a}.0}}'), "running"))

  def test_two_copies_at_once(self):
    """Two machines' runs of a study, both copied before either is in the results: they have both."""
    a, b, met = self.under_way(), self.under_way("n=2", OTHER), threading.Barrier(2, timeout=20)
    stream = Machine.sh_stream

    def both(m, *args, **kw):
      out = stream(m, *args, **kw)
      met.wait()
      return out
    with mock.patch.object(Machine, "sh_stream", both):
      self.y.poll_runs()
    self.assertEqual(self.results(), {a: a, b: b})

  def test_waiting_for_its_copy(self):
    """The machine disconnected while runs wait for their copy: they stay marked, and are copied once it is connected; one
    deleted meanwhile: nothing of it comes."""
    go, came = self.held("local", "sh_stream")
    a, b, c = (self.under_way(f"n={n}") for n in (1, 2, 3))
    self.once()
    self.until(lambda: came)
    self.addCleanup(self.y.set_setting, "disconnected:local", "0")
    self.y.set_setting("disconnected:local", "1")
    gone = self.y.local_run_dir(self.y.study(self.name), self.y.one("SELECT * FROM runs WHERE id=?", (c,)))
    self.y.x("DELETE FROM runs WHERE id=?", (c,))
    go.set()
    self.until(lambda: not self.y._copying)
    self.y.poll_runs()
    self.assertEqual((self.row(a)[:2], self.row(b)[:2]), (("completed", False), ("completed", True)))
    self.y.set_setting("disconnected:local", "0")
    self.y.poll_runs()
    self.assertEqual((self.row(b)[:2], self.results(), gone.exists()), (("completed", False), {a: a, b: b}, False))

  def test_a_machine_no_longer_there(self):
    """Said once, its run stays to be copied; the others' are."""
    a, b = self.under_way("n=2", OTHER), self.under_way()
    self.y.x("UPDATE runs SET state='completed', copying=1 WHERE id=?", (a,))
    (self.sb.cfg_dir / "machines/other.toml").rename(self.sb.tmp / "away")
    demo, toml = self.sb.cfg_dir / "codes/demo.toml", self.sb.studies / self.name / "study.toml"
    demo.write_text(demo.read_text().replace(', "other"', ""))
    toml.write_text(toml.read_text().replace(f', "{OTHER}"', ""))
    with self.assertLogs("shipyard", "WARNING") as logs:
      for _ in range(3):
        self.y.poll_runs()
    self.assertEqual([x for x in logs.output if "other" in x], ["WARNING:shipyard:runs on other: copying their files back: No machine 'other'"])
    self.assertEqual((self.row(a)[:2], self.row(b)[:2]), (("completed", True), ("completed", False)))


class ConnectionsTest(Case):
  """The thread that looks, as serve has it, at two machines over ssh (what the ssh here would say: made up)."""
  def setUp(self):
    y, t = self.y, self
    for n in ("a", "b"):
      self.sb.write(f"machines/{n}.toml", f'[machines.{n}]\nhost = "{n}.invalid"\n{SLURM}[machines.{n}.envs.default]\n')
    self.open, self.let, self.asked = {"a.invalid": 7, "b.invalid": None}, {"b.invalid": threading.Event()}, []

    def connected(m):
      t.asked.append((m.host, threading.current_thread().name))
      if m.host in t.let:
        t.let[m.host].wait(60)
      return t.open[m.host]
    self.enterContext(mock.patch.object(SshTarget, "connected", connected))
    self.addCleanup(lambda: [e.set() for e in self.let.values()])
    y._hosts.clear(), y._hosts_asked.clear(), y.contact.clear(), y.poll_errors.clear()
    if y._hosts_looker is None and self.id().rpartition(".")[2] != "test_without_the_thread":
      y.start_looks()
    self.addCleanup(y._hosts_asked.clear)

  def said(self):
    return {n: c["state"] for n, c in self.y.connections().items()}

  def test_one_that_hangs(self):
    """Not looked at yet: said so; the other's is there, and the pages are told; an answer asks no ssh."""
    y = self.y
    y.config()
    v = y.version
    self.assertEqual(self.said(), {"a": "checking", "b": "checking"})
    self.assertGreater(y.wait_change(v, 20), v)
    self.assertEqual(self.said(), {"a": "open", "b": "checking"})
    self.assertIsNone(y.offline_of(y.connections(), "b%default"))
    v = y.version
    self.let["b.invalid"].set()
    self.assertGreater(y.wait_change(v, 20), v)
    self.assertEqual(self.said(), {"a": "open", "b": "closed"})
    self.assertEqual({n for _, n in self.asked}, {"connection:a.invalid", "connection:b.invalid"})

  def test_what_is_known_at_once(self):
    """A call that failed, one that works again, disconnected: no look is waited for; after Connect, as it is then."""
    y = self.y
    y.look_hosts(["a.invalid"])
    y.contact_failed("a", "no answer within 60 s")
    self.assertEqual((self.said()["a"], y.connections()["a"]["error"]), ("error", "no answer within 60 s"))
    y.contact_ok("a")
    self.assertEqual(self.said()["a"], "open")
    with mock.patch.object(Machine, "disconnect", lambda m: "Disconnected."), mock.patch.object(Machine, "connect", lambda m: self.open.update({m.host: 8}) or "Connected."):
      self.open["a.invalid"] = None
      y.connection("a", "disconnect")
      self.assertEqual(self.said()["a"], "disconnected")
      y.connection("a", "connect")
      self.assertEqual(self.said()["a"], "open")

  def test_looked_at_while_asked_for(self):
    y = self.y
    self.let["b.invalid"].set()
    self.enterContext(mock.patch.multiple(type(y), EVERY=0.02, LATELY=0.3))
    y._hosts_wake.set()
    self.said()
    self.sb.wait_for(lambda: len(self.asked) > 6, 20, every=0.02)
    time.sleep(0.6)  # (nobody asks: no page is there)
    n = len(self.asked)
    time.sleep(0.2)
    self.assertEqual(len(self.asked), n)

  def test_without_the_thread(self):
    """The command line: looked at here, once in a while."""
    self.let["b.invalid"].set()
    with mock.patch.object(self.y, "_hosts_looker", None):
      self.y._hosts.clear()
      self.assertEqual((self.said(), self.said()), ({"a": "open", "b": "closed"},) * 2)
      self.assertEqual(len(self.asked), 2)
