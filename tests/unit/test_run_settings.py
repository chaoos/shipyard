"""What the configuration gives a study's runs (its run settings), in the plan and as submitted: the two agree; the sbatch
options of a run group's codes; the number of tasks never guessed, also through a computed value or an option."""

import unittest

from tests.support import Sandbox


class RunSettingsTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox()
    sb.write("machines/local.toml", f"""\
      [machines.local]
      title = "My Local"
      root = "{sb.root}"
      run = {{ scheduler = "slurm", launch = "srun", sbatch = ["--cpus-per-task=8"], vars = {{ over = "{{o}}" }} }}
      [machines.local.envs.default]
      [machines.local.envs.opt]
      run = {{ sbatch = ["--ntasks-per-node={{cv}}"], vars = {{ rv = "{{cv}}", threads = "{{sbatch:cpus_per_task}}" }} }}
      [machines.local.envs.vars]
      run = {{ sbatch = ["--wckey={{args}}", "--comment=x{{profile}}"], vars = {{ half = "{{64 / n}}", same = "{{n}} {{n * 2}}", val = "<{{t}}>", braces = "{{point-1,point-2}} {{{{n}}}}", loop = "{{ntasks * 2}}", per = "{{128 // ntasks}}", flags = "{{args}}", more = "{{extra * 2}}" }} }}
      [machines.local.envs.guess]
      run = {{ sbatch = ["--ntasks-per-node={{min(ntasks, 4)}}"] }}
      [machines.local.envs.uses]
      run = {{ env = ["export A={{n * 2}}"], sbatch = ["--time={{t}}", "--wckey={{w}}"], launch = "srun -n {{l}}", vars = {{ used = "<{{via}}>", via = "{{c}}", idle = "{{i}}", over = "fixed" }} }}
      """)
    code = """\
      [codes.{id}]
      title = "{title}"
      path = "{path}"
      machines = ["local"]
      build_system = "cmake"
      vars = {{ cv = "2" }}
      run = {{ sbatch = [{opts}] }}
      """
    sb.write("codes/demo.toml", code.format(id="demo", title="Demo", path=sb.code, opts='"--cpus-per-task=16"'))
    sb.write("codes/7.toml", code.format(id="7", title="Seven", path=sb.code, opts='"--qos=seven"'))
    for c, v, o in (("aa", "qa", "--qos={rv}"), ("bb", "ab", "--account={rv}-{cv}")):  # (a run group's, each with vars of its own)
      sb.write(f"codes/{c}.toml", f"""\
        [codes.{c}]
        path = "{sb.code}"
        machines = ["local"]
        build_system = "cmake"
        vars = {{ cv = "{c}", repeat = "9{c}", m = "8{c}" }}
        run = {{ sbatch = ["{o}"], env = ["export RV={{rv}} {{both}}", "export R={{repeat}}"], vars = {{ rv = "{v}", both = "{{rv}}{{n}}" }} }}
        """)
    sb.write("codes/plain.toml", f"""\
      [codes.plain]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      """)
    sb.write("codes/short.toml", f"""\
      [codes.short]
      path = "{sb.code}"
      machines = ["local"]
      build_system = "cmake"
      run = {{ sbatch = ["-c 4"] }}
      """)
    with sb.patched_env():
      cls.y = sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.sb.close()

  def both(self, name, head="", body="", toml="", env="default", code='"demo"', script=None, axes="n = [3]"):
    """A study of one point (n = 3; axes) with these #SBATCH lines: (its run in the plan, its run as submitted, or None)."""
    self.sb.add_study(name, f'code = {code}\ntargets = ["local%{env}"]\nscript = "job.sh"\n' + toml.split("|")[0] + f"[axes]\n{axes}\n" + "".join(toml.split("|")[1:]),
                      script or "#!/bin/bash\n" + "".join(f"#SBATCH {x}\n" for x in head.split(";") if x) + "{env}\n{launcher} {prefix}/bin/demo " + body + "\n")
    with self.sb.patched_env():
      plan = self.y.study_plan(name)["runs"][0]
      rr = None if plan["problem"] else self.y.preview_run(self.y.study(name), None)[1]
    return plan, rr

  def agree(self, name, nodes, ntasks, *a, **kw):
    plan, rr = self.both(name, *a, **kw)
    self.assertIsNone(plan["problem"])
    for res in (plan["res"], rr["res"]):
      self.assertEqual((res["nodes"], res["ntasks"]), (nodes, ntasks))
    return rr

  def test_the_plan_knows_the_vars_of_the_build(self):
    self.agree("tasks", 1, 4, "", "{ntasks}", 'tasks = "{cv} * 2"\n|')
    self.agree("head", 1, 2, "--ntasks={cv}", "{ntasks}")
    self.agree("option", 2, 4, "--ntasks-per-node={sbatch:ntasks_per_node}", "{ntasks}", 'tasks = "sbatch:ntasks_per_node * 2"\n|', env="opt")
    self.agree("pernode", 4, 8, "--ntasks-per-node={min(ntasks, sbatch:ntasks_per_node)}", "", "tasks = 8\n|", env="opt")
    rr = self.agree("runvar", 2, 4, "--nodes={rv}", "{threads}", env="opt")
    self.assertIn("/bin/demo 16\n", rr["script"])  # (the run var of the sbatch option: the code's, over the machine's)

  def test_tasks_are_never_guessed(self):
    for name, kw, what in (("plain", {"body": "{ntasks}"}, "the job script"),
                           ("computed", {"body": "{x}", "toml": '|[computed]\nx = "ntasks * 2"\n'}, "the job script"),
                           ("through", {"body": "{sbatch:ntasks_per_node}", "env": "guess"}, "the job script"),
                           ("alone", {"env": "guess"}, r"the sbatch option --ntasks-per-node=\{min\(ntasks, 4\)\}")):
      with self.subTest(name):
        self.assertRegex(self.both(name, "--gpus=4", **kw)[0]["problem"] or "", what + ".* needs the number of tasks, and nothing gives it")
    self.agree("given", 2, 8, "", "{sbatch:ntasks_per_node}", "tasks = 8\n|", env="guess")
    plan, rr = self.both("value", "--gpus=4", "{x}", toml='|ntasks = [5]\n[computed]\nx = "ntasks * 2"\n')  # (a value of the name: no guess)
    self.assertIsNone(plan["problem"])
    self.assertIn("/bin/demo 10\n", rr["script"])

  def test_tasks_guessed_nowhere_else(self):
    """What the run gets besides the script: a run env line, an input file. An option the script sets itself is not the job's."""
    self.sb.add_study("infile")
    for name, kw, what in (("infile", {"toml": '|[[files]]\nname = "in.txt"\nsource = "in.txt"\nfill = true\n'}, "the file in.txt"),):
      (self.sb.studies / name / "in.txt").write_text("n = {ntasks}\n")
      with self.subTest(name):
        self.assertRegex(self.both(name, "--gpus=4", "", **kw)[0]["problem"] or "", what + " needs the number of tasks, and nothing gives it")
    self.agree("replaced", 1, 4, "--ntasks-per-node=4", "{ntasks}", env="guess")

  def test_tasks_per_run_of_nodes_and_settings(self):
    """{ntasks} is the same number everywhere, also where tasks per run needs {nodes} or an option (never one a node)."""
    rr = self.agree("nodes4", 2, 8, "--nodes=2;--cpus-per-task={128 // ntasks}", "{ntasks} {c} {per}", 'tasks = "{nodes} * 4"\n|[computed]\nc = "128 // ntasks"\n', env="vars")
    self.assertIn("/bin/demo 8 16 16\n", rr["script"])
    self.assertIn("--cpus-per-task=16", rr["sbatch"])
    plan, _ = self.both("itself", "", "{ntasks}", 'tasks = "loop"\n|', env="vars")
    self.assertIn("{loop} is {ntasks * 2} in the configuration's run vars: it needs {ntasks}, which *tasks per run* gives", plan["problem"])

  def test_run_vars_are_filled_once(self):
    """A point's value is text, also through a run var; a shell's {a-1,a-2} stays, {{n}} is {n}."""
    rr = self.agree("once", 1, 1, "--nodes=1", "{val} {t} {braces} {same}", '|t = ["{n}-{nodes}"]\n', env="vars")
    self.assertIn("/bin/demo <{n}-{nodes}> {n}-{nodes} {point-1,point-2} {n} 3 6\n", rr["script"])

  def test_options_with_the_flags_and_the_profiler(self):
    rr = self.agree("late", 1, 1, "--nodes=1", "{args} {sbatch:wckey}", '|[[use]]\nvalue = "n"\nas = "flag"\ntext = "--n={}"\n', env="vars")
    self.assertEqual(rr["sbatch"], ["--wckey=--n=3", "--comment=x", "--cpus-per-task=16", "--nodes=1"])
    self.assertIn("/bin/demo --n=3 --n=3\n", rr["script"])

  def test_the_plan_says_what_does_not_work_out(self):
    """64 / 3: the point's problem in the plan, not only once submitted (that failed its other points with it)."""
    for name, head in (("div", "--nodes={64 / n}"), ("divvar", "--nodes={half}")):
      with self.subTest(head):
        self.assertIn("64 / 3 does not divide", self.both(name, head, env="vars")[0]["problem"] or "")

  def test_a_run_var_global_size_wins_over_the_scaling_s(self):
    """{global_size} of a scaling is {size} too, unless the configuration has a run var of that name: then that (no error, as
    before {global_size} was the scaling's)."""
    sc = '|[scaling]\nkind = "strong"\nover = "nodes"\ncounts = [2]\nsize = [12]\n'
    rr = self.agree("gsize", 2, 2, "--nodes={nodes}", "{global_size} {size} {local_size}", sc, axes="")
    self.assertIn("/bin/demo 12 12 6\n", rr["script"])
    self.sb.write("codes/gsz.toml", f'[codes.gsz]\npath = "{self.sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\nrun = {{ vars = {{ global_size = "mine" }} }}\n')
    rr = self.agree("gsize2", 2, 2, "--nodes={nodes}", "{global_size} {size} {local_size}", sc, code='"gsz"', axes="")
    self.assertIn("/bin/demo mine 12 6\n", rr["script"])

  def test_run_vars_of_values_in_one_run(self):
    """In a block the value's own; an option cannot have it: a problem."""
    script = "#!/bin/bash\n#SBATCH --nodes=1\n{env}\n# shipyard: for n\n{launcher} {prefix}/bin/demo {n} {same}\n# shipyard: end\n"
    rr = self.agree("onerun", 1, 1, toml='one_run = ["n"]\n|', env="vars", script=script)
    self.assertIn("/bin/demo 3 3 6\n", rr["script"])
    plan, _ = self.both("onehead", toml='one_run = ["n"]\n|', env="vars", script=script.replace("--nodes=1", "--nodes={same}"))
    self.assertIn("{n} has several values in a run", plan["problem"])

  def test_run_vars_of_each_point_of_a_run(self):
    """In one run, a run var of what each point has its own of (its flags, a hook's value) is the point's; one that does
    not work out for a point is refused where it is used, never written as it is."""
    script = "#!/bin/bash\n#SBATCH --nodes=1\n{env}\n# shipyard: for n\n{launcher} {prefix}/bin/demo %s\n# shipyard: end\necho %s\n"
    self.sb.add_study("points")
    (self.sb.studies / "points" / "h.py").write_text('def point(p):\n  p["extra"] = p["n"] * 10\n  return p\n')
    top = 'one_run = ["n"]\nhooks = "h.py"\n|'
    flag = '[[use]]\nvalue = "n"\nas = "flag"\ntext = "--n={}"\n'
    _, rr = self.both("points", toml=top + flag, env="vars", script=script % ("{args} {flags} {extra} {more}", "{flags}"), axes="n = [3, 4]")
    self.assertIn("/bin/demo --n=3 --n=3 30 60\n", rr["script"])
    self.assertIn("/bin/demo --n=4 --n=4 40 80\n", rr["script"])
    self.assertIn("\necho --n=3 --n=4\n", rr["script"])
    plan, _ = self.both("partly", toml='one_run = ["n"]\n|', env="vars", script=script % ("{n}", "{half}"), axes="n = [4, 3]")
    self.assertIn("{half} is {64 / n} in the configuration's run vars: {64 / n}: 64 / 3 does not divide", plan["problem"])

  def test_the_plan_says_which_point_a_computed_value_fails_for(self):
    with self.sb.patched_env():
      self.both("comp", "--nodes=1", "{c}", toml='|[computed]\nc = "half * 2"\n', env="vars", axes="n = [4, 3]")
      runs = {r["slug"]: r["problem"] for r in self.y.study_plan("comp")["runs"]}
    self.assertIsNone(runs["n=4"])
    self.assertIn("computed value c = half * 2: {half} is {64 / n} in the configuration's run vars: {64 / n}: 64 / 3 does not divide", runs["n=3"])

  def test_each_code_of_a_run_group_has_its_own_vars(self):
    """What a code sets is filled with its own run and build vars, whichever code comes first."""
    for i, (a, b) in enumerate((("aa", "bb"), ("bb", "aa"))):
      with self.subTest(first=a):
        body = "#!/bin/bash\n#SBATCH --nodes=1\n" + "".join(f"(\n  {{{c}.env}}\n  {{launcher}} {{{c}.prefix}}/bin/demo {{sbatch:account}}\n)\n" for c in (a, b))
        plan, rr = self.both(f"own{i}", code=f'["{a}", "{b}"]', toml=f'run_groups = [["{a}:default", "{b}:default"]]\n|', script=body)
        self.assertIsNone(plan["problem"])
        self.assertEqual(sorted(rr["sbatch"]), ["--account=ab-bb", "--cpus-per-task=8", "--nodes=1", "--qos=qa"])
        for c, v in (("aa", "qa"), ("bb", "ab")):
          self.assertIn(f"export RV={v} {v}3\nexport R=1\n", rr["values"][f"{c}.env"])  # ({repeat}: the run's, whatever build var has the name)
        self.assertEqual([x["text"] for x in rr["explain"]["env"]], rr["run_env"])  # (the preview's: of each code)
        self.assertEqual(rr["script"].count("/bin/demo ab-bb\n"), 2)
        self.assertNotIn("_b1_", str({k: rr[k] for k in ("script", "values", "groups", "explain")}))

  def uses(self, name):
    with self.sb.patched_env():
      return {k: [(x["label"], x["line"], x["kind"], x["id"], x["step"]) for x in xs]
              for k, xs in self.y.study_preview(name, self.y.study_form(name)["form"])["config_uses"].items()}

  def test_where_the_configuration_uses_the_values(self):
    """(The form's Summary.) In what the runs get: not an option the script sets too, a run var nothing uses or one set
    again, the launch command of a script without it; said also while the runs do not work out."""
    axes, names = "n = [3]\nt = [5]\nw = [1]\nl = [2]\nu = [1]\ni = [1]\no = [1]", "environment uses of machine My Local"
    at = ("machines", "local", "runenvs")
    toml = '|[computed]\nc = "u * 2"\n'
    _, rr = self.both("cuses", "--wckey=mine", "{used} {over}", toml, env="uses", code='"plain"', axes=axes)
    self.assertIn("/bin/demo <2> fixed\n", rr["script"])
    want = {"n": [(f"run env of {names}", "export A={n * 2}", *at)], "t": [(f"sbatch option of {names}", "--time={t}", *at)],
            "l": [(f"launch command of {names}", "srun -n {l}", *at)], "c": [(f"run var of {names}", "via = {c}", *at)]}
    self.assertEqual(self.uses("cuses"), want)
    self.both("cuses2", toml=toml, env="uses", code='"plain"', axes=axes,
              script="#!/bin/bash\n#SBATCH --wckey=mine\n#SBATCH --time=5\n{env}\n{prefix}/bin/demo\n")
    self.assertEqual(self.uses("cuses2"), {"n": want["n"]})
    self.both("cuses3", "--wckey=mine", "{used} {nope}", toml, env="uses", code='"plain"', axes=axes)
    self.assertEqual(self.uses("cuses3"), want)

  def test_where_the_codes_of_a_run_group_use_the_values(self):
    self.both("cgroup", code='["aa", "bb"]', toml='run_groups = [["aa:default", "bb:default"]]\n|', script="#!/bin/bash\n#SBATCH --nodes=1\n"
              + "".join(f"(\n  {{{c}.env}}\n  {{launcher}} {{{c}.prefix}}/bin/demo\n)\n" for c in ("aa", "bb")))
    self.assertEqual(self.uses("cgroup"), {"n": [(f"run var of code {c}", "both = {rv}{n}", "codes", c, "run") for c in ("aa", "bb")]})

  def test_the_options_of_a_run_group_keep_their_order(self):
    """As the runs so far were submitted: the order is in what says whether a run is outdated."""
    body = "#!/bin/bash\n#SBATCH --nodes=1\n" + "".join(f"(\n  {{{c}.env}}\n  {{launcher}} {{{c}.prefix}}/bin/demo\n)\n" for c in ("7", "plain"))
    _, rr = self.both("order", code='["7", "plain"]', toml='run_groups = [["7:default", "plain:default"]]\n|', script=body)
    self.assertEqual(rr["sbatch"], ["--qos=seven", "--cpus-per-task=8", "--nodes=1"])
    _, rr = self.both("order2", code='["7", "short"]', toml='run_groups = [["7:default", "short:default"]]\n|', script=body.replace("plain", "short"))
    self.assertEqual(rr["sbatch"], ["--qos=seven", "--cpus-per-task=8", "-c 4", "--nodes=1"])  # (one option in two forms: the last wins)

  def test_options_of_the_codes_of_a_run_group(self):
    """The codes' over the machine's, whichever code comes first; each with where it is set."""
    for i, (a, b) in enumerate((("demo", "7"), ("7", "demo"))):
      with self.subTest(first=a):
        body = "#!/bin/bash\n#SBATCH --nodes=1\n" + "".join(
          f"(\n  {{{c}.env}}\n  {{launcher}} {{{c}.prefix}}/bin/demo {{sbatch:cpus_per_task}} {{sbatch:qos}} {{n}}\n)\n" for c in (a, b))
        plan, rr = self.both(f"group{i}", code=f'["{a}", "{b}"]', toml=f'run_groups = [["{a}:default", "{b}:default"]]\n|', script=body)
        self.assertIsNone(plan["problem"])
        self.assertEqual(sorted(rr["sbatch"]), ["--cpus-per-task=16", "--nodes=1", "--qos=seven"])
        self.assertEqual(rr["script"].count("/bin/demo 16 seven 3\n"), 2)
        ex = rr["explain"]
        self.assertEqual({o["text"]: ex["layers"][o["layer"]]["name"] for o in ex["sbatch"] if o["text"] != "--nodes=1"},
                         {"--cpus-per-task=16": "code Demo", "--qos=seven": "code Seven"})
        self.assertEqual(ex["layers"][ex["placeholders"]["sbatch:cpus_per_task"]["layer"]]["name"], "code Demo")
        self.assertEqual(rr["groups"]["options"], {"sbatch:cpus_per_task": "code Demo", "sbatch:qos": "code Seven"})


if __name__ == "__main__":
  unittest.main()
