"""The sbatch options of the configuration (machine, environment, codes) count for the nodes, tasks and time of a run as
those of its job script do: the plan, the preview and the job submitted have the same numbers, those of the options the
job gets."""

import json
import unittest

from tests.support import Sandbox
from shipyard.studies.points import StudyPoints

# (what, the environment's sbatch options, #SBATCH lines, tasks per run, nodes, tasks)
COUNT = [
  # what only the configuration sets
  ("per node", ["--ntasks-per-node=4"], "--nodes=2", "", 2, 8),
  ("nodes", ["--nodes=3"], "", "", 3, 3),
  ("short", ["-N 3"], "--ntasks-per-node=2", "", 3, 6),
  ("tasks", ["--ntasks=6"], "--nodes=2", "", 2, 6),
  ("tasks over the script's per node", ["-n6"], "--nodes=2;--ntasks-per-node=4", "", 2, 6),
  ("all", ["--nodes=2", "--ntasks-per-node=4"], "", "", 2, 8),
  ("gpus", ["--gpus=8", "--gpus-per-task=2"], "", "", 1, 4),
  ("gpus per node", ["--gpus-per-node=a100:4", "--gpus-per-task=1"], "--nodes=2", "", 2, 8),
  ("gpus per task", ["--gpus-per-task=2"], "-N 2;--gpus-per-node=4", "", 2, 4),
  ("per node, tasks by the script's gpus", ["--ntasks-per-node=4"], "--gpus=8;--gpus-per-task=1", "", 2, 8),  # (8 GPUs, one each: not 4 tasks)
  ("the same in a line", ["--ntasks-per-node=4"], "--gpus=8;--gpus-per-task=1;--cpus-per-task={64 // nodes}", "", 2, 8),
  ("the same, with nodes", ["--ntasks-per-node=2"], "--gpus=8;--gpus-per-task=1;--nodes=4", "", 4, 8),
  # the script's own wins, also in its other form
  ("script's nodes", ["--nodes=5"], "-N 2", "", 2, 2),
  ("script's nodes, short there", ["-N 5"], "--nodes=2", "", 2, 2),
  ("script's per node", ["--ntasks-per-node=4"], "--nodes=2;--ntasks-per-node=1", "", 2, 2),
  ("script's tasks", ["--ntasks=9", "--ntasks-per-node=2"], "-n 4;--nodes=4", "", 4, 4),
  ("script's tasks, no nodes", ["--ntasks-per-node=2"], "--ntasks=4", "", 2, 4),
  ("given again", ["--nodes=5", "-N 2"], "", "", 2, 2),
  # tasks per run wins, without an error
  ("tasks per run, per node", ["--ntasks-per-node=4"], "", "8", 2, 8),
  ("tasks per run, per node and nodes", ["--ntasks-per-node=8"], "--nodes=2", "4", 2, 4),
  ("tasks per run, tasks", ["--ntasks=9"], "--nodes=2", "4", 2, 4),
  ("tasks per run by nodes", ["--nodes=2"], "", "{nodes} * 4", 2, 8),
  ("tasks per run by nodes, computed", ["--nodes=2"], "--ntasks-per-node=4", "four", 2, 8),
  ("tasks per run by nodes, a maximum", ["--nodes=2"], "--ntasks-per-node=8", "{nodes} * 8", 2, 16),
  ("tasks per run by nodes, not by two", ["--nodes=2"], "--ntasks-per-node=4", "nodes + 3", 2, 5),
  ("tasks per run and the script's", ["--ntasks-per-node=2"], "--ntasks=4", "{nodes} * 4", 2, 4),
  # GPUs alone say nothing of the tasks: one per node, as before
  ("gpus only", ["--gpus-per-node=4"], "--nodes=2", "", 2, 2),
  ("gpus only, all there", ["--gpus-per-node=4", "--nodes=2"], "", "", 2, 2),
  ("gpus of a number", ["--gpus={ntasks}"], "--nodes=2", "", 2, 2),
  # of other values, and of each other
  ("a value", ["--nodes={n}"], "", "", 3, 3),
  ("a build var", ["--ntasks-per-node={cv}"], "--nodes=2", "", 2, 4),
  ("of the number of tasks", ["--ntasks-per-node={min(ntasks, 4)}"], "", "8", 2, 8),
  ("of the number of nodes", ["--ntasks={nodes * 4}"], "--nodes=2", "", 2, 8),
  ("of one node", ["--ntasks-per-node={4 // nodes}"], "", "", 1, 4),
  ("of one of its own", ["--nodes=2", "--ntasks-per-node={nodes * 2}"], "", "", 2, 8),
  ("in a line", ["--ntasks-per-node=4"], "--nodes=2;--cpus-per-task={64 // ntasks}", "", 2, 8),
  ("nodes in a line", ["--nodes=2"], "--ntasks={nodes * 4}", "", 2, 8),
  ("the script's of the option", ["--ntasks-per-node=4"], "--ntasks-per-node={min(ntasks, sbatch:ntasks_per_node)}", "8", 2, 8),
  # one that needs the number itself: what the others say, no error
  ("cycle", ["--ntasks-per-node={min(ntasks, 4)}"], "--nodes=2", "", 2, 2),
  ("nodes, per node by itself", ["--ntasks-per-node={min(ntasks, 4)}", "--nodes=2"], "", "", 2, 2),
  ("cycle of nodes", ["--nodes={max(nodes, 2)}"], "--ntasks=2", "", 1, 2),
  ("cycle in a line", ["--ntasks-per-node={min(ntasks, 4)}"], "--nodes=2;--ntasks={nodes * 4}", "", 2, 8),
]


class ConfigOptionsTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox()
    envs = {f"c{i}": opts for i, (_, opts, *_) in enumerate(COUNT)}
    envs.update(plain=[], four=["--ntasks-per-node=4", "--cpus-per-task=16", "--gpus-per-node=4"], eight=["--ntasks-per-node=8", "--time=2:00:00"],
                timed=["-t 60"], late=["--ntasks-per-node={args}"], guess=["--ntasks-per-node={min(ntasks, 4)}"])
    for m, run in (("local", 'scheduler = "slurm", launch = "srun"'), ("bare", 'scheduler = "none", launch = "mpirun -n {ntasks}"')):
      sb.write(f"machines/{m}.toml", f'[machines.{m}]\nroot = "{sb.root}/{m}"\nrun = {{ {run} }}\n'
               + "".join(f"[machines.{m}.envs.{e}]\nrun = {{ sbatch = {json.dumps(o)} }}\n" for e, o in envs.items()))
    for c, opts in (("demo", []), ("per", ["--ntasks-per-node=4"]), ("wide", ["--nodes=2", "--time=30", "--ntasks-per-node={rv}"])):
      sb.write(f"codes/{c}.toml", f'[codes.{c}]\npath = "{sb.code}"\nmachines = ["local", "bare"]\nbuild_system = "cmake"\nvars = {{ cv = "2" }}\n'
               f"run = {{ sbatch = {json.dumps(opts)}, vars = {{ rv = \"{'3' if c == 'wide' else '5'}\" }} }}\n")
    with sb.patched_env():
      cls.y = sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.sb.close()

  def study(self, name, head="", tasks="", env="plain", machine="local", body="{nodes} {ntasks}", code='"demo"', top="", toml="", script=None):
    self.sb.add_study(name, f'code = {code}\ntargets = ["{machine}%{env}"]\nscript = "job.sh"\n' + (f"tasks = {json.dumps(tasks)}\n" if tasks else "") + top
                      + '[axes]\nn = [3]\n[computed]\nfour = "nodes * 4"\n' + toml,
                      script or "#!/bin/bash\n" + "".join(f"#SBATCH {x}\n" for x in head.split(";") if x) + "{env}\n{launcher} {prefix}/bin/demo " + body + "\n")

  def runs(self, name, *a, **kw):
    """(the run in the plan, as the page's preview has it, as it is submitted)."""
    self.study(name, *a, **kw)
    with self.sb.patched_env():
      plan = self.y.study_plan(name)["runs"][0]
      return plan, self.y.study_preview(name, self.y.study_form(name)["form"]), None if plan["problem"] else self.y.preview_run(self.y.study(name), None)[1]

  def agree(self, nodes, ntasks, name, *a, **kw):
    plan, prev, rr = self.runs(name, *a, **kw)
    self.assertIsNone(plan["problem"])
    self.assertNotIn("error", prev)
    for res in (plan["res"], prev["res"], rr["res"]):
      self.assertEqual((res["nodes"], res["ntasks"], res), (nodes, ntasks, plan["res"]))
    self.assertEqual((plan["node_hours"], str(rr["values"]["nodes"]), str(rr["values"]["ntasks"])), (prev["node_hours"], str(nodes), str(ntasks)))
    return rr

  def test_what_counts(self):
    for i, (what, opts, head, tasks, nodes, ntasks) in enumerate(COUNT):
      with self.subTest(what):
        rr = self.agree(nodes, ntasks, f"c{i}", head, tasks, env=f"c{i}")
        self.assertIn(f"/bin/demo {nodes} {ntasks}\n", rr["script"])

  def test_not_without_slurm(self):
    """The options of a machine without Slurm are not the run's: they do not count; the script's lines as before."""
    for i, (what, opts, head, tasks, *_) in enumerate(COUNT[:9]):
      with self.subTest(what):
        plain, there = (self.runs(f"b{i}", head, tasks, env=e, machine="bare")[0] for e in ("plain", f"c{i}"))
        self.assertEqual((there["res"], (there["problem"] or "").replace(f"%c{i}", "%plain")), (plain["res"], plain["problem"] or ""))
    rr = self.agree(2, 8, "bare", "--nodes=2", "8", env="four", machine="bare")
    self.assertIn("mpirun -n 8 ", rr["script"])

  def test_the_same_options_for_the_job(self):
    """Their order and text do not change: only the numbers."""
    rr = self.agree(2, 8, "order", "--nodes=2;--cpus-per-task={64 // ntasks}", env="four")
    self.assertEqual(rr["sbatch"], ["--ntasks-per-node=4", "--gpus-per-node=4", "--nodes=2", "--cpus-per-task=8"])

  def test_the_error_of_the_scripts_own_lines_stays(self):
    for head, tasks in (("--nodes=2;--ntasks-per-node=2", "8"), ("--ntasks=4", "8"), ("--ntasks-per-node=2", "{nodes} * 4")):
      for env in ("plain", "eight"):
        with self.subTest(head=head, env=env):
          self.assertIn("remove one of them, or make them agree", self.runs("clash", head, tasks, env=env)[0]["problem"] or "")

  def test_nothing_gives_the_tasks(self):
    """Said as before, with the option of the configuration that would but needs the number itself."""
    p = self.runs("none", "--gpus=4", env="plain")[0]["problem"]
    self.assertIn("needs the number of tasks, and nothing gives it: set *tasks per run*", p)
    self.assertIn("or with Slurm in the configuration's sbatch options", p)
    self.assertNotIn("not counted", p)
    self.assertIn("not counted: the configuration's --ntasks-per-node={min(ntasks, 4)} (it needs {ntasks} itself)", self.runs("none2", "--gpus=4", env="guess")[0]["problem"])
    plan, *_ = self.runs("none3", "--nodes=2", env="guess")  # (no problem before: none now)
    self.assertIsNone(plan["problem"])
    self.assertIn("not counted: the configuration's --ntasks-per-node={min(ntasks, 4)}", plan["res"]["ntasks_from"])
    rr = self.agree(1, 2, "none4", "--ntasks=2", env=f"c{next(i for i, c in enumerate(COUNT) if c[0] == 'cycle of nodes')}")
    self.assertIn("not counted: the configuration's --nodes={max(nodes, 2)} (it needs {nodes} itself)", rr["explain"]["placeholders"]["nodes"]["source"])

  def test_an_option_of_the_flags(self):
    """Known only once the numbers are: it does not count, and that is said."""
    rr = self.agree(2, 2, "late", "--nodes=2", env="late", body="{args} {nodes} {ntasks}", toml='[[use]]\nvalue = "n"\nas = "flag"\ntext = "{}"\n')
    self.assertEqual(rr["sbatch"], ["--ntasks-per-node=3", "--nodes=2"])
    self.assertIn("not counted: the configuration's --ntasks-per-node={args} (not known yet)", rr["res"]["ntasks_from"])

  def test_where_the_numbers_come_from(self):
    rr = self.agree(2, 8, "from", "--nodes=2", env="four")
    self.assertEqual(rr["res"]["ntasks_from"], "--nodes × --ntasks-per-node (the configuration's --ntasks-per-node)")
    ph = rr["explain"]["placeholders"]
    self.assertIn("--ntasks-per-node of environment four of machine local (machines.local.envs.four.run.sbatch)", ph["ntasks"]["source"])
    self.assertIn("--nodes of the job script's #SBATCH lines", ph["nodes"]["source"])
    env = f"c{next(i for i, c in enumerate(COUNT) if c[0] == 'nodes, per node by itself')}"
    self.assertRegex(self.agree(2, 2, "from4", env=env)["explain"]["placeholders"]["ntasks"]["source"],
                     r"^the job: --nodes \(one task per node\); --nodes of environment \S+ .*; not counted: the configuration's --ntasks-per-node=\S+ 4\)\} \(it needs")
    ex = self.agree(2, 6, "from2", code='"wide"', body="{nodes} {ntasks}")["explain"]
    self.assertIn("--nodes of code wide (codes.wide.run.sbatch)", ex["placeholders"]["nodes"]["source"])
    self.assertEqual(ex["layers"][ex["placeholders"]["nodes"]["layer"]]["table"], "codes.wide.run")
    ph = self.agree(2, 8, "from3", "", "8", env="four")["explain"]["placeholders"]
    self.assertIn("the nodes the run's tasks need, by --ntasks-per-node of environment four", ph["nodes"]["source"])

  def test_time(self):
    """--time of the configuration: the node-hours, in the plan (the CLI's too) and the preview."""
    for name, head, kw, hours in (("time", "--nodes=2", {"env": "timed"}, 2.0), ("time2", "--nodes=2;--time=30", {"env": "timed"}, 1.0),
                                  ("time3", "", {"code": '"wide"'}, 1.0), ("time4", "--nodes=2", {"env": "timed", "machine": "bare"}, None)):
      with self.subTest(name):
        plan, prev, _ = self.runs(name, head, "2" if "machine" in kw else "", **kw)
        self.assertEqual((plan["node_hours"], prev["node_hours"]), (hours, hours))
    with self.sb.patched_env():
      self.assertEqual(self.y.study_plan("time")["node_hours"], {"local": 2.0})
    self.assertRegex(self.sb.cli("study", "plan", "time").stdout, r"node-hours: \S+ 2\.0")

  def test_run_group(self):
    """The options of all its codes, each with its own run vars, whichever comes first."""
    for a, b in (("per", "wide"), ("wide", "per")):
      script = "#!/bin/bash\n" + "".join(f"(\n  {{{c}.env}}\n  {{launcher}} {{{c}.prefix}}/bin/demo {{nodes}} {{ntasks}}\n)\n" for c in (a, b))
      last = 8 if b == "per" else 6  # (an option of both: the later code's)
      with self.subTest(first=a):
        rr = self.agree(2, last, f"group{a}", code=f'["{a}", "{b}"]', top=f'run_groups = [["{a}:default", "{b}:default"]]\n', script=script)
        self.assertEqual(rr["script"].count(f"/bin/demo 2 {last}\n"), 2)
        self.assertEqual(rr["res"]["time"], "30")

  def test_as_used(self):
    """Environments with their tasks and GPUs per node, a script that asks for at most the parts of a value."""
    self.sb.add_study("used", 'code = "demo"\ntargets = ["local%four", "local%eight", "bare%four"]\nscript = "job.sh"\ntasks = "prod(g)"\n'
                              '[axes]\ng = ["2x2x2x1"]\n[computed]\nnn = "max(1, ntasks // sbatch:ntasks_per_node)"\n',
                      "#!/bin/bash\n#SBATCH --nodes={nn}\n#SBATCH --ntasks-per-node={min(ntasks,prod(g))}\n{env}\n{launcher} {prefix}/bin/demo\n")
    with self.sb.patched_env():
      runs = {r["target"]: r for r in self.y.study_plan("used")["runs"]}
    self.assertIn("remove one of them", runs["local%four"]["problem"])  # (2 nodes × 8: the script's own, as before)
    self.assertEqual([(runs[t]["problem"], runs[t]["res"]["nodes"], runs[t]["res"]["ntasks"]) for t in ("local%eight",)], [(None, 1, 8)])

  def test_runs_are_outdated_only_by_another_number(self):
    """A finished run of a study that uses neither {nodes} nor {ntasks} is as it was; one that does, if the number differs."""
    counting = StudyPoints.counting
    names = ("old1", "old2", "old3")
    with self.sb.patched_env():
      for name, kw in zip(names, ({"body": ""}, {}, {"env": "plain"})):
        self.study(name, "--nodes=2", **{"env": "four", **kw})
      try:
        StudyPoints.counting = lambda *a: []  # (as it was submitted when they did not count)
        for name in names:
          self.sb.add_run(self.y, name, "n=3")
      finally:
        StudyPoints.counting = counting
        self.y._fp_now = {}
      out = {n: self.y.study_plan(n)["runs"][0]["run"]["outdated"] for n in names}
    self.assertEqual((out["old1"], out["old3"]), ([], []))
    self.assertIn("job script", " ".join(out["old2"]))


if __name__ == "__main__":
  unittest.main()
