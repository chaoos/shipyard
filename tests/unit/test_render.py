"""Rendering a build (render.py: env.sh, configure.sh, build.sh, … of code@machine%env:variant from the layers of the
configuration; explain) and what is up to date or stale (status.py: cell, stale_detail, the CLI's status)."""

import json
import os
import shlex
import subprocess
import tempfile
import threading
import unittest
from unittest import mock
from contextlib import closing, contextmanager

from tests.support import GIT_ENV, Sandbox, git

from shipyard import render as R  # (tests.support puts src/ on the path)
from shipyard.common import ACTIVE
from shipyard.runs.helpers import run_layer_name

RECIPE = "abcdef012345"  # (a study's changes to a build, kept in the recipes table: +RECIPE)
PATCHED = "0123456789ab"  # (one with a patch)


class HelpersTest(unittest.TestCase):
  """The pure helpers of render.py."""

  def test_template_dest(self):
    self.assertEqual(R.template_dest("conf/input.in"), "conf/input")
    self.assertEqual(R.template_dest("a.tmpl"), "a")
    self.assertEqual(R.template_dest("b.template"), "b")
    self.assertEqual(R.template_dest("params.txt"), "params.txt")  # (no template suffix: written over it)
    self.assertEqual(R.template_dest("x.inc"), "x.inc")  # (.in only as the whole suffix)

  def test_shell_commands(self):
    body = "a 1 && b 2; c | d\n# a comment; e\nf 'x; y' \"p && q\" \\\n  g # end\n"
    cmds = [body[a:b].strip() for a, b in R.shell_commands(body)]
    self.assertEqual(cmds, ["a 1", "b 2", "c", "d", "f 'x; y' \"p && q\" \\\n  g"])

  def test_add_cmake_args_only_configuring_calls(self):
    body = "cmake -S . -B b\ncmake --build b -j 4\ncmake -E echo hi\ncmake --install b\necho cmake is great"
    out, n = R.add_cmake_args(body, "-DX=1")
    self.assertEqual(n, 1)
    self.assertEqual(out.splitlines(), ["cmake -S . -B b -DX=1", "cmake --build b -j 4", "cmake -E echo hi",
                                        "cmake --install b", "echo cmake is great"])

  def test_add_cmake_args_forms_of_a_call(self):
    cases = {
      "(CC=gcc cmake -S . \\\n  -B b)": "(CC=gcc cmake -S . \\\n  -B b -DX=1)",  # (a subshell; vars in front; continued)
      "cd b && /opt/bin/cmake .. -G Ninja && make": "cd b && /opt/bin/cmake .. -G Ninja -DX=1 && make",
      "{ cmake ..; }": "{ cmake .. -DX=1; }",
    }
    for body, want in cases.items():
      with self.subTest(body=body):
        self.assertEqual(R.add_cmake_args(body, "-DX=1"), (want, 1))
    for body in ("cmake-format x", "make cmake", "./configure"):
      with self.subTest(body=body):
        self.assertEqual(R.add_cmake_args(body, "-DX=1"), (body, 0))

  def test_build_paths(self):
    self.assertEqual(R.build_paths("/r", "m%gnu", "c", "v"),
                     {"src": "/r/envs/gnu/src/c/v", "build": "/r/envs/gnu/build/c/v", "prefix": "/r/envs/gnu/install/c/v"})
    self.assertEqual(R.build_paths("/r", "m", "c", "default")["build"], "/r/build/c/default")  # (no environment)
    inst = R.build_paths("/r", "m%gnu", "c", f"debug[+{RECIPE}]")
    for k, top in (("src", "src"), ("build", "build"), ("prefix", "install")):
      self.assertRegex(inst[k], rf"^/r/envs/gnu/params/{top}/c/debug/p-[0-9a-f]{{12}}$")
    self.assertNotEqual(inst["build"], R.build_paths("/r", "m%gnu", "c", "debug[+123456789abc]")["build"])

  def test_prepare_body_templates_and_scripts(self):
    rec = [{"as": "template", "file": "in.txt.in", "marker": "@N@", "value": "4"},
           {"as": "template", "file": "in.txt.in", "marker": "@M@", "value": "a b"},
           {"as": "script", "lang": "bash", "name": "n", "value": "4", "text": "echo $n"},
           {"as": "cmake", "arg": "-DX=1"}]  # (not a change of the source: not in it)
    body = R.prepare_body(rec)
    calls = [ln for ln in body.splitlines() if ln.startswith("python3 - ")]
    self.assertEqual([shlex.split(c)[2:6] for c in calls],
                     [["in.txt.in", "in.txt", "@N@", "4"], ["in.txt", "in.txt", "@M@", "a b"]])  # (the second: in what the first wrote)
    self.assertIn("export VALUE=4 n=4\necho $n", body)
    self.assertNotIn("-DX=1", body)
    self.assertEqual(R.prepare_body([{"as": "cmake", "arg": "-DX=1"}]), "")

  def test_fill_script_fills_the_template(self):
    with tempfile.TemporaryDirectory() as d:
      with open(os.path.join(d, "in.txt.in"), "w") as f:
        f.write("n = @N@\n")
      body = R.prepare_body([{"as": "template", "file": "in.txt.in", "marker": "@N@", "value": "16"}])
      r = subprocess.run(["bash", "-c", body], cwd=d, capture_output=True, text=True)
      self.assertEqual(r.returncode, 0, r.stderr)
      with open(os.path.join(d, "in.txt")) as f:
        self.assertEqual(f.read(), "n = 16\n")
      body = R.prepare_body([{"as": "template", "file": "in.txt.in", "marker": "@NOPE@", "value": "1"}])
      self.assertNotEqual(subprocess.run(["bash", "-c", body], cwd=d, capture_output=True).returncode, 0)

  def test_recipe_text(self):
    rec = [{"as": "build_target", "targets": ["a", "b"]}, {"as": "cmake", "arg": "-DX=1"}, {"as": "make", "arg": "V=1"},
           {"as": "template", "file": "f.in", "marker": "@N@", "value": "2"},
           {"as": "script", "lang": "python", "name": "n", "value": "2", "more": {"m": "3"}, "text": "pass"}]
    self.assertEqual(R.recipe_text(rec).split("; "),
                     ["only a b", "cmake -DX=1", "make V=1", "f.in: @N@=2", "python script (n=2, m=3)"])


MACHINE = """\
  [machines.local]
  root = "{root}"
  jobs = 2
  run = {{ scheduler = "slurm", launch = "srun" }}
  vars = {{ site = "lab" }}
  flags = {{ cxx = ["-march=native"] }}
  [machines.local.envs.default]
  env = ["export MACH=1"]
  [machines.local.envs.gnu]
  env = ["module load gcc", "export MACH=1"]
  jobs = 7
  wrapper = "uenv run gnu --"
  vars = {{ gpu = "nvidia", site = "lab-gnu" }}
  flags = {{ cxx = ["-Wall"] }}
  [machines.local.envs.amd]
  vars = {{ gpu = "amd" }}
  wrapper = "amd-wrap --"
  """

CODES = """\
  [codes.demo]
  path = "{code}"
  machines = ["local"]
  build_system = "cmake"
  build_type = "Release"
  [codes.demo.cmake]
  options = {{ FOO = true, BAR = "x" }}
  [codes.demo.variants.dbg]
  build_type = "Debug"
  [codes.demo.variants.dbg.cmake]
  options = {{ FOO = false }}
  unset = ["BAR"]

  [codes.tool]
  path = "{code}"
  machines = ["local"]
  env = ["export TOOL_HOME=/opt/tool", "export MACH=1"]
  vars = {{ arch = ["sm_80", "sm_90"], opt = "-O2", none = [], on = true, derived = "{{root}}/data/{{opt}}" }}
  configure = "./configure --prefix={{prefix}} {{arch|--arch=*}}{{none|-X*}}"
  build = "make -C {{build}} -j {{jobs}} OPT='{{opt}}' CXXFLAGS='{{cxxflags}}' ON={{on}} A='{{arch}}' D={{derived}} G={{gpu_line}} H=${{HOME}}"
  install = "make install"
  test = "make check"
  pre_build = "echo before-build"
  [codes.tool.by.gpu.nvidia]
  vars = {{ gpu_line = "cuda" }}
  [codes.tool.by.gpu.unset]
  vars = {{ gpu_line = "none" }}
  [codes.tool.on.local]
  vars = {{ opt = "-O1" }}
  [codes.tool.on."local%gnu"]
  env = "module load extra"
  vars = {{ opt = "-O3" }}
  [codes.tool.variants.debug]
  vars = {{ opt = "-O0 -g" }}
  build = "make debug -j {{jobs}}"

  [codes.app]
  path = "{code}"
  machines = ["local"]
  needs = ["tool"]
  env = ["export APP=1", "export APP_TOOL={{tool.prefix}}"]
  build = "make TOOL={{tool.prefix}} TSRC={{tool.src}} TB={{tool.build}} TV={{tool.variant}}"
  [codes.app.variants.debug]
  [codes.app.variants.fast]

  [codes.top]
  path = "{code}"
  machines = ["local"]
  needs = ["app"]
  build = "make L={{tool.prefix}} A={{app.prefix}}"

  [codes.tg]
  path = "{code}"
  build = "make all"
  install = "make install"
  build_target = "make -j {{jobs}} {{build_target}}"
  test = "make test"
  test_target = "run-test {{test_target}}"
  [codes.tg.variants.some]
  targets = ["lib"]

  [codes.bt]
  path = "{code}"
  build_type = "Debug"
  configure = "./configure"
  build = "make"
  [codes.bt2]
  path = "{code}"
  build_type = "Debug"
  configure = "cmake -S {{src}} -B {{build}} {{cmake_build_type}}"
  build = "make"

  [codes.cm]
  path = "{code}"
  configure = "cd {{build}} && cmake {{src}} -G Ninja"
  build = "cmake --build {{build}}"
  [codes.cm.variants.mk]
  configure = "true"
  build = "make -j 3"

  [codes.unk]
  path = "{code}"
  build = "make {{nope}}"
  [codes.hide]
  path = "{code}"
  vars = {{ src = "x" }}
  build = "make"
  [codes.cyc1]
  path = "{code}"
  needs = ["cyc2"]
  build = "make"
  [codes.cyc2]
  path = "{code}"
  needs = ["cyc1"]
  build = "make"
  [codes.nostar]
  path = "{code}"
  vars = {{ a = ["1"] }}
  build = "make {{a|-D}}"
  [codes.prei]
  path = "{code}"
  build = "make"
  pre_install = "echo x"
  [codes.nob]
  path = "{code}"
  configure = "true"
  [codes.tgt]
  path = "{code}"
  build = "make all"
  targets = ["a", "b"]

  [codes.lib]
  path = "{code}"
  machines = ["local"]
  vars = {{ libopt = "-O2", libs = ["m", "z"] }}
  env = ["export LIB_OPT={{libopt}}", "export LIB_HOME={{prefix}}", "export OF={{code}}:{{variant}}", "export MACH=1",
         "export LIBS='{{libs|-l*}}' P=${{PATH}}"]
  build = "make"
  [codes.lib.variants.debug]
  vars = {{ libopt = "-O0" }}
  [codes.uselib]
  path = "{code}"
  machines = ["local"]
  needs = ["lib"]
  env = "export OF={{code}}:{{variant}}"
  build = "make L={{lib.prefix}}"
  [codes.uselib.variants.debug]
  [codes.uselib2]
  path = "{code}"
  machines = ["local"]
  needs = ["uselib"]
  build = "make"
  [codes.plainlib]
  path = "{code}"
  machines = ["local"]
  envs = ["default"]
  env = "export PATH=/opt/plain/bin:${{PATH}}"
  build = "make"
  [codes.useplain]
  path = "{code}"
  machines = ["local"]
  needs = ["plainlib"]
  build = "make"

  [codes.7]
  path = "{code}"
  machines = ["local"]
  build = "make"
  [codes.num]
  path = "{code}"
  machines = ["local"]
  needs = ["7"]
  configure = "./configure -DX={{7.prefix}} -DF='{{0.real}}'"
  build = "make"
  [codes.numbad]
  path = "{code}"
  needs = ["7"]
  build = "make {{7.prefx}}"

  [codes.pin]
  path = "{code}"
  machines = ["local"]
  needs = {{ tool = "debug" }}
  build = "make T={{tool.prefix}}"
  [codes.pin.variants.x]

  [codes.byc]
  path = "{code}"
  machines = ["local"]
  vars = {{ off = false, nums = [1, 2] }}
  pre_configure = "echo pre-conf"
  configure = "true"
  build = "make G={{g}} OFF={{off}} U='{{undefined|-U*}}' N='{{nums|-n*}}'"
  [codes.byc.by.gpu.nvidia]
  vars = {{ g = "cuda" }}
  [codes.byc.by.gpu.default]
  vars = {{ g = "other" }}
  [codes.byc.by.gpu.unset]
  vars = {{ g = "cpu" }}
  [codes.byc.on."local%gnu"]
  wrapper = "code-wrap --"
  """


class RenderTest(unittest.TestCase):
  """render() of builds of a configuration with layers: a machine with two environments (vars, flags, jobs, a
  wrapper), codes with by, on and variant layers, needs, targets, a CMake code; nothing is built."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox(study=False)
    cls.addClassCleanup(sb.close)  # (also if the rest of setUpClass fails)
    sb.write("machines/local.toml", MACHINE.format(root=sb.root))
    sb.write("codes/demo.toml", CODES.format(code=sb.code))
    with sb.patched_env():
      cls.y = sb.yard()
      cls.y.x("INSERT INTO recipes (hash, data, created) VALUES (?, ?, 0)", (RECIPE, json.dumps(
        [{"as": "cmake", "arg": "-DSTUDY=1"}, {"as": "make", "arg": "V=1"},
         {"as": "template", "file": "in.txt.in", "marker": "@N@", "value": "4"}])))
      cls.y.x("INSERT INTO recipes (hash, data, created) VALUES (?, ?, 0)", (PATCHED, json.dumps(
        [{"as": "patch", "file": "a.c", "diff": "--- a/a.c\n+++ b/a.c\n@@ -1 +1 @@\n-int n = 1;\n+int n = 2;\n"}])))

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()

  def render(self, code, target="local%default", variant="default", **kw):
    with self.sb.patched_env():
      return self.y.render(code, target, variant, **kw)

  def last_line(self, script):
    return script.rstrip("\n").splitlines()[-1]

  def dirs(self, env, code, variant):
    return {k: f"{self.sb.root}/envs/{env}/{d}/{code}/{variant}" for k, d in (("src", "src"), ("build", "build"), ("prefix", "install"))}

  # placeholders, paths, environments
  def test_paths_and_builtin_placeholders(self):
    r = self.render("tool")
    d = self.dirs("default", "tool", "default")
    self.assertEqual({k: r["values"][k] for k in d}, d)
    self.assertEqual({k: r["values"][k] for k in ("machine", "env", "code", "variant", "root", "jobs")},
                     {"machine": "local", "env": "default", "code": "tool", "variant": "default", "root": str(self.sb.root), "jobs": "2"})
    lines = r["build_sh"].splitlines()
    self.assertEqual(lines[0], "#!/bin/bash")
    self.assertIn(f"source {d['build']}/env.sh", lines)
    self.assertIn(f"cd {d['src']}", lines)
    self.assertIn("set -eo pipefail", lines)
    build = self.last_line(r["build_sh"])
    self.assertTrue(build.startswith(f"make -C {d['build']} -j 2 "), build)
    self.assertTrue(build.endswith(" H=${HOME}"), build)  # (${VAR}: a shell variable, left alone)
    self.assertEqual(self.last_line(r["configure_sh"]), f"./configure --prefix={d['prefix']} --arch=sm_80 --arch=sm_90")
    self.assertIn(f"export SHIPYARD_SRC={d['src']} SHIPYARD_BUILD={d['build']} SHIPYARD_PREFIX={d['prefix']}", r["env_sh"])
    self.assertEqual(self.last_line(r["install_sh"]), "make install")
    self.assertEqual(self.last_line(r["test_sh"]), "make check")

  def test_environment_has_its_own_dirs_jobs_wrapper_and_flags(self):
    dflt, gnu = self.render("tool"), self.render("tool", "local%gnu")
    self.assertEqual(gnu["values"]["build"], self.dirs("gnu", "tool", "default")["build"])
    self.assertIn(" -j 7 ", self.last_line(gnu["build_sh"]))
    self.assertEqual(gnu["wrapper"], "uenv run gnu --")
    self.assertEqual(dflt["wrapper"], "")
    for k in ("env_sh", "build_sh", "configure_sh", "install_sh", "test_sh"):
      self.assertIn("run inside: uenv run gnu --", gnu[k].splitlines()[1], k)  # (in the header)
      self.assertNotIn("run inside", dflt[k])
    # flags: the machine's, then the environment's
    self.assertIn("CXXFLAGS='-march=native' ", self.last_line(dflt["build_sh"]))
    self.assertIn("CXXFLAGS='-march=native -Wall' ", self.last_line(gnu["build_sh"]))
    self.assertEqual(gnu["values"]["cxxflags"], "-march=native -Wall")
    self.assertEqual(gnu["values"]["cflags"], "")

  def test_vars_most_specific_layer_wins(self):
    cases = {("local%default", "default"): ("-O1", "code tool, on local"),
             ("local%gnu", "default"): ("-O3", "code tool, on local%gnu"),
             ("local%default", "debug"): ("-O0 -g", "code tool, variant debug"),
             ("local%gnu", "debug"): ("-O0 -g", "code tool, variant debug")}
    for (t, v), (opt, src) in cases.items():
      with self.subTest(target=t, variant=v):
        r = self.render("tool", t, v)
        self.assertEqual(r["values"]["opt"], opt)
        self.assertEqual(r["var_src"]["opt"], src)
    gnu = self.render("tool", "local%gnu")
    self.assertEqual(gnu["values"]["site"], "lab-gnu")  # (the environment's var over the machine's)
    self.assertEqual(gnu["var_src"]["site"], "environment gnu of machine local")
    self.assertEqual(self.render("tool")["var_src"]["site"], "machine local")
    self.assertIn("site", gnu["machine_keys"])
    self.assertNotIn("opt", gnu["machine_keys"])

  def test_var_values_lists_bools_patterns_and_other_placeholders(self):
    build = self.last_line(self.render("tool")["build_sh"])
    self.assertIn(" ON=ON ", build)  # (true: ON)
    self.assertIn(" A='sm_80 sm_90' ", build)  # (a list: its elements separated by spaces)
    self.assertIn(f" D={self.sb.root}/data/-O1 ", build)  # (a var with placeholders: {root}, and the layered {opt})
    configure = self.last_line(self.render("tool")["configure_sh"])
    self.assertTrue(configure.endswith("--arch=sm_80 --arch=sm_90"), configure)  # ({none|-X*}: nothing)
    self.assertNotIn("-X", configure)
    self.assertIn(f" D={self.sb.root}/data/-O3 ", self.last_line(self.render("tool", "local%gnu")["build_sh"]))

  def test_by_tables_chosen_by_the_machine_var(self):
    dflt, gnu = self.render("tool"), self.render("tool", "local%gnu")
    self.assertIn(" G=none ", self.last_line(dflt["build_sh"]))  # (gpu not set: the unset table)
    self.assertIn(" G=cuda ", self.last_line(gnu["build_sh"]))
    self.assertEqual(dflt["layers"], ["code", "by gpu unset", "on local"])
    self.assertEqual(gnu["layers"], ["code", "by gpu=nvidia", "on local", "on local%gnu"])
    self.assertEqual(self.render("tool", "local%gnu", "debug")["layers"], ["code", "by gpu=nvidia", "on local", "on local%gnu", "variant debug"])

  def test_by_default_table_for_a_value_without_its_own(self):
    cases = {"local%default": ("cpu", "by gpu unset"), "local%gnu": ("cuda", "by gpu=nvidia"), "local%amd": ("other", "by gpu=amd (default)")}
    for t, (g, layer) in cases.items():
      with self.subTest(target=t):
        r = self.render("byc", t)
        self.assertIn(f" G={g} ", self.last_line(r["build_sh"]))
        self.assertEqual([l for l in r["layers"] if l.startswith("by ")], [layer])

  def test_false_unset_pattern_and_numbers(self):
    build = self.last_line(self.render("byc")["build_sh"])
    self.assertIn(" OFF=OFF ", build)  # (false: OFF)
    self.assertIn(" U='' ", build)  # ({name|pattern} of a var not set: nothing)
    self.assertTrue(build.endswith(" N='-n1 -n2'"), build)

  def test_wrapper_of_a_layer_replaces_the_environments(self):
    self.assertEqual(self.render("byc", "local%amd")["wrapper"], "amd-wrap --")
    self.assertEqual(self.render("byc", "local%gnu")["wrapper"], "code-wrap --")  # (on local%gnu: over uenv run gnu --)
    self.assertEqual(self.render("tool", "local%gnu")["wrapper"], "uenv run gnu --")

  def test_pre_configure_runs_before_the_configure_step(self):
    r = self.render("byc")
    conf = r["configure_sh"].splitlines()
    self.assertEqual(conf[-1], "true")
    self.assertLess(conf.index("echo pre-conf"), len(conf) - 1)
    self.assertNotIn("pre-conf", r["build_sh"])

  def test_root_given(self):
    r = self.render("tool", root="/elsewhere")  # (a root on the machine, e.g. as resolved there)
    self.assertEqual((r["values"]["src"], r["values"]["prefix"]),
                     ("/elsewhere/envs/default/src/tool/default", "/elsewhere/envs/default/install/tool/default"))
    self.assertIn(" D=/elsewhere/data/-O1 ", self.last_line(r["build_sh"]))  # ({root} in a var)

  def test_env_lines_add_up_in_order_each_once(self):
    env = self.render("tool", "local%gnu")["env_sh"].splitlines()
    body = [ln for ln in env if not ln.startswith(("#", "export SHIPYARD_"))]
    self.assertEqual(body, ["module load gcc", "export MACH=1", "export TOOL_HOME=/opt/tool", "module load extra"])
    body = [ln for ln in self.render("tool")["env_sh"].splitlines() if not ln.startswith(("#", "export SHIPYARD_"))]
    self.assertEqual(body, ["export MACH=1", "export TOOL_HOME=/opt/tool"])

  def test_variant_replaces_the_command_and_pre_step_runs_before_it(self):
    dbg = self.render("tool", variant="debug")
    lines = dbg["build_sh"].splitlines()
    self.assertEqual(lines[-1], "make debug -j 2")
    self.assertLess(lines.index("echo before-build"), len(lines) - 1)  # (pre_build: in build.sh, before the build)
    self.assertEqual(dbg["values"]["build"], self.dirs("default", "tool", "debug")["build"])
    # the configure step: the code's (not replaced by the variant), with the variant's prefix
    self.assertEqual(self.last_line(dbg["configure_sh"]),
                     f"./configure --prefix={self.dirs('default', 'tool', 'debug')['prefix']} --arch=sm_80 --arch=sm_90")
    self.assertNotIn("before-build", dbg["configure_sh"] + dbg["install_sh"])

  def test_needs_paths_variant_and_env_of_the_codes_needed(self):
    r = self.render("app", "local%gnu", "debug")
    self.assertEqual(r["needs"], {"tool": "debug"})  # (the same variant: tool has one)
    tool = self.dirs("gnu", "tool", "debug")
    self.assertEqual(self.last_line(r["build_sh"]), f"make TOOL={tool['prefix']} TSRC={tool['src']} TB={tool['build']} TV=debug")
    env = [ln for ln in r["env_sh"].splitlines() if not ln.startswith(("#", "export SHIPYARD_"))]
    self.assertEqual(env, ["module load gcc", "export MACH=1", "export TOOL_HOME=/opt/tool", "module load extra", "export APP=1",
                           f"export APP_TOOL={tool['prefix']}"])
    self.assertEqual(self.render("app")["needs"], {"tool": "default"})
    self.assertEqual(self.render("app", variant="fast")["needs"], {"tool": "default"})  # (tool has no variant fast)
    top = self.render("top")
    self.assertEqual(top["needs"], {"app": "default"})
    self.assertEqual(top["order"], [("tool", "default"), ("app", "default")])  # (all levels, the ones needed first)
    self.assertEqual(self.last_line(top["build_sh"]),
                     f"make L={self.dirs('default', 'tool', 'default')['prefix']} A={self.dirs('default', 'app', 'default')['prefix']}")
    # the env lines of every level, an env line naming a code it needs filled with that code's build
    env = [ln for ln in top["env_sh"].splitlines() if not ln.startswith(("#", "export SHIPYARD_"))]
    self.assertEqual(env, ["export MACH=1", "export TOOL_HOME=/opt/tool", "export APP=1",
                           f"export APP_TOOL={self.dirs('default', 'tool', 'default')['prefix']}"])

  def test_env_lines_of_a_code_needed_filled_in_as_its_own(self):
    # (its {prefix}, {code}, {variant}, its vars: its own build's, not those of the code that needs it)
    for v in ("default", "debug"):
      lib, d = self.render("lib", variant=v), self.dirs("default", "lib", v)
      own = ["export MACH=1", f"export LIB_OPT={'-O2' if v == 'default' else '-O0'}", f"export LIB_HOME={d['prefix']}",
             f"export OF=lib:{v}", "export LIBS='-lm -lz' P=${PATH}"]  # (its lists too)
      self.assertEqual([ln for ln in lib["env_sh"].splitlines() if not ln.startswith(("#", "export SHIPYARD_"))], own)
      r = self.render("uselib", variant=v)
      self.assertEqual([ln for ln in r["env_sh"].splitlines() if not ln.startswith(("#", "export SHIPYARD_"))],
                       own + [f"export OF=uselib:{v}"])  # (the same template, another line: both)
      self.assertEqual(self.last_line(r["build_sh"]), f"make L={d['prefix']}")
      self.assertIn(f"SHIPYARD_PREFIX={self.dirs('default', 'uselib', v)['prefix']}", r["env_sh"])
    # all levels, each filled in as its own; explain: each with the code it is of
    env = self.render("uselib2", explain=True)["explain"]["environment"]["lines"]
    d = self.dirs("default", "lib", "default")
    self.assertEqual([(l["template"], l["text"], l["layer"], l["of"]) for l in env],
                     [("export MACH=1", "export MACH=1", 0, None),
                      ("export LIB_OPT={libopt}", "export LIB_OPT=-O2", None, "lib"),
                      ("export LIB_HOME={prefix}", f"export LIB_HOME={d['prefix']}", None, "lib"),
                      ("export OF={code}:{variant}", "export OF=lib:default", None, "lib"),
                      ("export LIBS='{libs|-l*}' P=${PATH}", "export LIBS='-lm -lz' P=${PATH}", None, "lib"),
                      ("export OF={code}:{variant}", "export OF=uselib:default", None, "uselib")])
    # a root given: the codes needed in it too
    r = self.render("uselib", root="/elsewhere")
    self.assertIn("export LIB_HOME=/elsewhere/envs/default/install/lib/default", r["env_sh"].splitlines())
    # lines without placeholders (${VAR} a shell variable): as they are, the code needed not rendered for them
    self.assertIn("export PATH=/opt/plain/bin:${PATH}", self.render("useplain", target="local%gnu")["env_sh"].splitlines())

  def test_needs_with_a_variant_given(self):
    r = self.render("pin", variant="x")
    self.assertEqual(r["needs"], {"tool": "debug"})  # (needs = {tool = "debug"}: that one, whatever the variant)
    self.assertEqual(self.last_line(r["build_sh"]), f"make T={self.dirs('default', 'tool', 'debug')['prefix']}")
    self.assertEqual(self.render("pin")["needs"], {"tool": "debug"})

  def test_a_code_needed_by_a_numbered_id(self):
    r = self.render("num", explain=True)
    self.assertEqual(r["needs"], {"7": "default"})
    # {7.prefix}: code 7's (needed); '{0.real}': no code 0 needed, as written (a Python format, not a placeholder)
    self.assertEqual(self.last_line(r["configure_sh"]), f"./configure -DX={self.dirs('default', '7', 'default')['prefix']} -DF='{{0.real}}'")
    ph = r["explain"]["placeholders"]
    self.assertEqual(ph["7.prefix"]["source"], "of a code it needs")
    self.assertNotIn("0.real", ph)

  def test_errors(self):
    cases = [("unk", {}, "unknown placeholder {nope}"), ("hide", {}, "vars.src would hide the built-in {src}"),
             ("cyc1", {}, "circular needs"), ("nostar", {}, "needs a *"), ("numbad", {}, "unknown placeholder {7.prefx}"),
             ("prei", {}, "pre_install, but no install step"), ("nob", {}, "no build command"),
             ("tgt", {}, "codes.tgt.build_target"),  # (targets, but no command to build only some)
             ("tool", {"test": "t1"}, "codes.tool.test_target"),
             ("demo", {"variant": "default[+000000000000]"}, "does not know"),
             ("cm", {"variant": f"mk[+{RECIPE}]"}, "{study_cmake_args}"),  # (CMake flags of a study, no cmake call)
             ("tool", {"variant": "nosuch"}, "no variant 'nosuch'"),
             ("tool", {"target": "local"}, "builds in its environments")]
    for code, kw, msg in cases:
      with self.subTest(code=code, **kw):
        with self.assertRaises(ValueError) as e:
          self.render(code, **kw)
        self.assertIn(msg, str(e.exception))

  def test_targets(self):
    r = self.render("tg")
    self.assertEqual(self.last_line(r["build_sh"]), "make all")
    self.assertIsNone(r["targets"])
    self.assertIsNotNone(r["install_sh"])
    r = self.render("tg", targets=["x", "y"])  # (a Build of some targets)
    self.assertEqual(self.last_line(r["build_sh"]), "make -j 2 x y")
    self.assertEqual((r["targets"], r["targets_from"]), (["x", "y"], "build"))
    self.assertIsNone(r["install_sh"])  # (no install_target: no install step)
    r = self.render("tg", variant="some")  # (targets of a layer)
    self.assertEqual(self.last_line(r["build_sh"]), "make -j 2 lib")
    self.assertEqual((r["targets_from"], r["targets_table"]), ("layer", "codes.tg.variants.some"))
    r = self.render("tg", test="my test")  # (a test run of one test: shell-quoted)
    self.assertEqual(self.last_line(r["test_sh"]), "run-test 'my test'")
    self.assertEqual(self.last_line(self.render("tg")["test_sh"]), "make test")

  def test_build_type(self):
    r = self.render("bt")
    self.assertEqual(r["build_type"], "Debug")
    self.assertTrue(r["build_type_unused"])  # (set, but no command uses it)
    r = self.render("bt2")
    self.assertFalse(r["build_type_unused"])
    self.assertEqual(r["build_type_detected"], "Debug")
    self.assertTrue(self.last_line(r["configure_sh"]).endswith(" -DCMAKE_BUILD_TYPE=Debug"))
    self.assertIsNone(self.render("tool")["build_type"])
    self.assertEqual(self.render("tool")["values"]["cmake_build_type"], "")

  def test_cmake_generated_commands(self):
    r = self.render("demo", "local%gnu")
    d = self.dirs("gnu", "demo", "default")
    conf = r["configure_sh"].split(f"cd {d['src']}\n", 1)[1]
    words = shlex.split(conf.replace("\\\n", " "))
    self.assertEqual(words[:5], ["cmake", "-S", d["src"], "-B", d["build"]])
    for w in ("-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_INSTALL_PREFIX={d['prefix']}", "-DFOO=ON", "-DBAR=x",
              "-DCMAKE_CXX_FLAGS=-march=native -Wall"):
      self.assertIn(w, words)
    self.assertEqual(self.last_line(r["build_sh"]), f"cmake --build {d['build']} -j 7")
    self.assertEqual(self.last_line(r["install_sh"]), f"cmake --install {d['build']}")  # (the project has install() rules)
    self.assertIsNone(r["test_sh"])  # (and no tests)
    words = shlex.split(self.render("demo", variant="dbg")["configure_sh"].split("\ncmake ", 1)[1].replace("\\\n", " "))
    self.assertIn("-DCMAKE_BUILD_TYPE=Debug", words)
    self.assertIn("-DFOO=OFF", words)
    self.assertFalse([w for w in words if w.startswith("-DBAR")], words)  # (unset by the variant)
    self.assertIn("-DCMAKE_CXX_FLAGS=-march=native", words)  # (the machine's flags only: not the environment gnu's)

  def test_study_recipe(self):
    v = f"default[+{RECIPE}]"
    r = self.render("demo", variant=v)
    self.assertRegex(r["values"]["build"], rf"^{self.sb.root}/envs/default/params/build/demo/default/p-[0-9a-f]{{12}}$")
    self.assertEqual(r["values"]["variant"], "default")
    conf = r["configure_sh"].rstrip().replace("\\\n", " ")
    self.assertTrue(conf.endswith(" -DSTUDY=1"), conf)  # (the study's CMake flags: at the end of the cmake call)
    self.assertIn("export MAKEFLAGS=\"${MAKEFLAGS:+$MAKEFLAGS }\"V=1", r["build_sh"])
    self.assertIn("python3 - in.txt.in in.txt @N@ 4 <<'SHIPYARD_EOF'", r["prepare_sh"])
    self.assertIsNone(self.render("demo")["prepare_sh"])
    self.assertNotEqual(r["recipe"], self.render("demo")["recipe"])
    r = self.render("cm", variant=v)  # (configure written by hand: the flags at its cmake call)
    self.assertTrue(self.last_line(r["configure_sh"]).endswith(" -G Ninja -DSTUDY=1"))

  def test_patch_recipe_as_before(self):
    """The text of a build's patch says where to edit it now (study: Build); its recipe and configure key are those of
    before, when it said Patch: the builds there are stay as they are, not made anew."""
    r = self.render("demo", variant=f"default[+{PATCHED}]")
    self.assertIn("edit the file again (study: Build)", r["prepare_sh"])
    old = R.prepare_body
    with mock.patch.object(R, "prepare_body", lambda rec: old(rec).replace("(study: Build)", "(study: Patch)")):
      was = self.render("demo", variant=f"default[+{PATCHED}]")
    self.assertIn("(study: Patch)", was["prepare_sh"])
    self.assertEqual((r["recipe"], r["configure_key"]), (was["recipe"], was["configure_key"]))

  def test_recipe_hash(self):
    a = self.render("tool", build_id=7)
    self.assertIn("(build 7)", a["build_sh"].splitlines()[1])
    b = self.render("tool")
    self.assertEqual(a["recipe"], b["recipe"])  # (the build's id in the header: not part of it)
    self.assertEqual(a["configure_key"], b["configure_key"])
    self.assertNotEqual(self.render("tool", "local%gnu")["recipe"], b["recipe"])
    self.assertIsNone(self.render("app")["configure_key"])  # (no configure step)

  # explain
  def test_explain_layers_and_commands(self):
    x = self.render("tool", "local%gnu", "debug", explain=True)["explain"]
    self.assertEqual(x["build_system"], "custom")
    names = [l["name"] for l in x["layers"]]
    self.assertEqual(names, ["machine local, environment gnu", "code tool", "by gpu=nvidia", "on local", "on local%gnu", "variant debug"])
    self.assertEqual([l["n"] for l in x["layers"]], list(range(6)))
    self.assertFalse(any(l["empty"] for l in x["layers"]))
    self.assertIn("vars.gpu = nvidia", x["layers"][2]["why"])
    self.assertEqual({l["name"] for l in x["inactive"]}, {"by gpu unset"})
    self.assertIn("build (written by hand)", x["layers"][5]["decides"])
    self.assertIn("configure (written by hand)", x["layers"][1]["decides"])
    self.assertEqual((x["commands"]["build"]["source"], x["commands"]["build"]["layer"]), ("layer", 5))
    self.assertEqual(x["commands"]["build"]["text"], "make debug -j 7")
    self.assertEqual(x["commands"]["configure"]["layer"], 1)
    self.assertIsNone(x["commands"]["list_tests"]["text"])
    x = self.render("tool", explain=True)["explain"]
    self.assertEqual({l["name"] for l in x["inactive"]}, {"by gpu=nvidia", "on local%gnu", "variant debug"})
    self.assertTrue(next(l for l in x["layers"] if l["name"] == "variant default")["empty"])

  def test_explain_placeholders(self):
    x = self.render("tool", "local%gnu", explain=True)["explain"]
    ph = x["placeholders"]
    self.assertEqual((ph["opt"]["value"], ph["opt"]["layer"]), ("-O3", 4))
    self.assertIn("codes.tool.on.\"local%gnu\".vars", ph["opt"]["source"])
    self.assertEqual(ph["jobs"]["value"], "7")
    self.assertIsNone(ph["jobs"]["layer"])
    self.assertIn("gpu_line", ph)
    self.assertNotIn("site", ph)  # (used by no command)
    av = x["available"]
    self.assertEqual((av["site"]["group"], av["site"]["layer"]), ("var", 0))
    self.assertIn("machines.local.envs.gnu.vars", av["site"]["source"])
    self.assertEqual(av["cxxflags"]["group"], "flags")
    self.assertEqual(av["src"]["group"], "build")
    x = self.render("app", explain=True)["explain"]
    self.assertEqual(x["available"]["tool.prefix"]["group"], "needs")

  def test_explain_environment(self):
    env = self.render("app", "local%gnu", explain=True)["explain"]["environment"]
    self.assertEqual([(l["text"], l["layer"], l["of"]) for l in env["lines"]],
                     [("module load gcc", 0, None), ("export MACH=1", 0, None), ("export TOOL_HOME=/opt/tool", None, "tool"),
                      ("module load extra", None, "tool"), ("export APP=1", 1, None),
                      (f"export APP_TOOL={self.dirs('gnu', 'tool', 'default')['prefix']}", 1, None)])
    self.assertEqual(env["lines"][-1]["template"], "export APP_TOOL={tool.prefix}")
    # the machine's flags: tool uses {cxxflags}, app's command (written by hand) does not
    self.assertFalse([n for n in self.render("tool", explain=True)["explain"]["environment"]["notes"] if n["var"] == "flags"])
    warn = [n for n in env["notes"] if n["var"] == "flags"]
    self.assertEqual(len(warn), 1)
    self.assertEqual(warn[0]["level"], "warn")
    self.assertIn("{cxxflags}", warn[0]["note"])

  def test_explain_cmake_values(self):
    x = self.render("demo", variant="dbg", explain=True)["explain"]
    self.assertEqual(x["build_system"], "cmake")
    vals = {v["key"]: v for v in x["values"]}
    foo = vals["option FOO"]
    variant = next(l["n"] for l in x["layers"] if l["name"] == "variant dbg")
    self.assertEqual([(e["layer"], e["action"], e["value"]) for e in foo["events"]], [(1, "set", "ON"), (variant, "change", "OFF")])
    self.assertEqual((foo["final"], foo["layer"], foo["changed"]), ("OFF", variant, True))
    self.assertIsNone(vals["option BAR"]["final"])
    self.assertEqual(vals["option BAR"]["events"][-1]["action"], "unset")
    self.assertEqual((vals["build_type"]["final"], vals["build_type"]["layer"]), ("Debug", variant))
    self.assertEqual(vals["cxx_flags"]["final"], ["-march=native"])  # (the machine's flags: layer 0)
    self.assertEqual(vals["cxx_flags"]["layer"], 0)
    conf = x["commands"]["configure"]
    self.assertEqual(conf["source"], "generated")
    bt = next(t for t in conf["tokens"] if t["key"] == "build_type")
    self.assertEqual((bt["text"], bt["layer"]), ("-DCMAKE_BUILD_TYPE=Debug", variant))
    self.assertTrue(x["project"]["found"])
    self.assertEqual(x["project"]["tests"], [])

  def test_cli_show_and_explain(self):
    out = self.sb.cli("show", "tool@local%gnu", "tool@local%gnu:debug").stdout  # (no variant: default)
    self.assertEqual(out.count("\n### "), 1)
    for v in ("default", "debug"):
      r = self.render("tool", "local%gnu", v)
      part = out.split(f"### tool@local%gnu:{v}", 1)[1].split("\n### ", 1)[0]
      self.assertIn(f"# env.sh\n{r['env_sh']}", part)
      self.assertIn(f"# configure.sh\n{r['configure_sh']}", part)
      self.assertIn(f"# build.sh\n{r['build_sh']}", part)
    def section(out, name):  # (the lines of a command's part: from "NAME:" to the next empty line)
      return out.split(f"\n{name}:", 1)[1].split("\n\n", 1)[0]
    out = self.sb.cli("explain", "tool@local%gnu:debug", "-c", "build").stdout
    build = section(out, "build")
    self.assertIn("codes.tool.variants.debug.build", build)  # (where it is written: the variant)
    self.assertIn("make debug -j 7", [ln.strip() for ln in build.splitlines()[1:]])  # (and what it runs, filled in)
    self.assertNotIn("\nconfigure:", out)  # (-c: that command only)
    out = self.sb.cli("explain", "tool@local%gnu:debug").stdout
    self.assertIn("codes.tool.configure", section(out, "configure"))
    self.assertIn("[codes.tool.by.gpu.nvidia]", out)
    r = self.sb.cli("show", "nosuch@local%default", check=False)
    self.assertNotEqual(r.returncode, 0)
    self.assertIn("nosuch", r.stdout + r.stderr)


class TitlesTest(unittest.TestCase):
  """The configuration of RenderTest with local titled Box and tool titled Toolkit: what is shown of a build (its
  layers, where its vars come from) names them by title; tables and errors by id."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox(study=False)
    cls.addClassCleanup(sb.close)
    sb.write("machines/local.toml", MACHINE.format(root=sb.root))
    sb.write("codes/demo.toml", CODES.format(code=sb.code))
    sb.set_title("machines", "local", "Box")
    p = sb.cfg_dir / "codes" / "demo.toml"
    p.write_text(p.read_text().replace("[codes.tool]\n", '[codes.tool]\ntitle = "Toolkit"\n', 1))
    with sb.patched_env():
      cls.y = sb.yard()
    cls.addClassCleanup(cls.y.db.close)

  def render(self, code, target="local%default", variant="default", **kw):
    with self.sb.patched_env():
      return self.y.render(code, target, variant, **kw)

  def test_layers_and_var_sources_by_title(self):
    cfg = self.y.config()
    info, inactive = cfg.layer_info("tool", "local%gnu", "debug")
    self.assertEqual([l["name"] for l in info], ["machine Box, environment gnu", "code Toolkit", "by gpu=nvidia", "on Box", "on Box%gnu", "variant debug"])
    self.assertEqual([l["table"] for l in info][:2], ["machines.local.envs.gnu", "codes.tool"])  # (tables and refs: by id)
    self.assertEqual(info[3]["ref"], ["on", "local"])
    self.assertIn("environment gnu has vars.gpu", info[2]["why"])
    _, inactive = cfg.layer_info("tool", "local%default", "default")
    self.assertEqual(next(l["why"] for l in inactive if l["name"] == "on Box%gnu"), "another machine than Box%default")
    self.assertEqual(cfg.layer_names("tool", "local%gnu", "default"), ["code", "by gpu=nvidia", "on Box", "on Box%gnu"])
    r = self.render("tool", "local%gnu", explain=True)
    self.assertEqual(r["var_src"]["site"], "environment gnu of machine Box")
    self.assertEqual(r["var_src"]["opt"], "code Toolkit, on Box%gnu")
    self.assertEqual(self.render("tool")["var_src"]["site"], "machine Box")
    self.assertEqual(r["layers"], ["code", "by gpu=nvidia", "on Box", "on Box%gnu"])
    self.assertIn("var site of environment gnu of machine Box (machines.local.envs.gnu.vars)", r["explain"]["available"]["site"]["source"])
    self.assertIn("of the build of Toolkit", self.render("app", explain=True)["explain"]["available"]["tool.prefix"]["source"])
    # a render error: by id (check_renders compares them as text)
    with self.assertRaises(ValueError) as e:
      self.render("nob", "local%gnu")
    self.assertIn("nob@local%gnu:default: no build command", str(e.exception))

  def test_run_layers_by_title(self):
    """The run layers as the Preview names them (where a run var comes from): by title."""
    cfg = self.y.config()
    self.assertEqual([run_layer_name(cfg, w) for w in ("machines.local.run", "machines.local.envs.gnu.run", "codes.tool.run", "codes.demo.run")],
                     ["machine Box", "environment gnu of machine Box", "code Toolkit", "code demo"])


DEMO = """\
  [codes.demo]
  path = "{code}"
  machines = ["local"]
  build_system = "cmake"
  build_type = "{bt}"
  {extra}
  [codes.demo.variants.dbg]
  build_type = "Debug"
  [codes.demo.variants.bad]
  build = "false"
  [codes.lib]
  path = "{code}"
  machines = ["local"]
  build = "true"
  """

# (a second sandbox: codes built against another, built in parallel with the first's)
DEPS = """\
  [codes.base]
  path = "{code}"
  machines = ["local"]
  env = "export BASE={base_env}"
  build = "{base_build}"
  [codes.uses]
  path = "{code}"
  machines = ["local"]
  needs = ["base"]
  build = "true"
  """


def demo_toml(code, extra="", bt="Release"):
  return DEMO.format(code=code, extra=extra, bt=bt)


def deps_toml(code, base_env="1", base_build="true"):
  return DEPS.format(code=code, base_env=base_env, base_build=base_build)


class StatusTest(unittest.TestCase):
  """What is built where: demo:default built (up to date), demo:bad failed, demo:dbg never built; then what makes
  demo:default stale (each change undone after its test). In a second sandbox (sb2, built at the same time): uses built
  against base."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox(study=False)
    cls.addClassCleanup(sb.close)
    cls.sb2 = sb2 = Sandbox(study=False)
    cls.addClassCleanup(sb2.close)
    sb.write("codes/demo.toml", demo_toml(sb.code))
    sb2.write("codes/demo.toml", deps_toml(sb2.code))
    errors = []

    def deps():  # (CLI processes of a sandbox of their own: nothing shared with the other one's)
      try:
        sb2.cli("update", "uses@local%default")
      except BaseException as e:  # noqa: BLE001  (reported below)
        errors.append(e)
    t = threading.Thread(target=deps)
    t.start()
    try:
      cls.update = sb.cli("update", "demo@local%default:default", "demo@local%default:bad", check=False)
    finally:
      t.join()
    if errors:
      raise errors[0]
    cls.head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=sb.code, capture_output=True, text=True, check=True).stdout.strip()

  @contextmanager
  def yard(self, sb=None):
    sb = sb or self.sb
    with sb.patched_env():
      y = sb.yard()  # (a new one: the clone's snapshot and the configuration read now)
      try:
        yield y
      finally:
        y.db.close()

  def deps_with(self, **kw):
    """sb2's configuration with base's env line or build command changed (until the end of the test)."""
    self.sb2.write("codes/demo.toml", deps_toml(self.sb2.code, **kw))
    self.addCleanup(self.sb2.write, "codes/demo.toml", deps_toml(self.sb2.code))

  def cell(self, variant="default"):
    with self.yard() as y:
      return y.cell("demo", "local%default", variant)

  def detail(self, variant="default"):
    with self.yard() as y:
      return y.stale_detail("demo", "local%default", variant)

  def demo_with(self, extra="", bt="Release"):
    """demo's configuration with lines more in [codes.demo], or another build_type (until the end of the test)."""
    self.sb.write("codes/demo.toml", demo_toml(self.sb.code, extra, bt))
    self.addCleanup(self.sb.write, "codes/demo.toml", demo_toml(self.sb.code))

  def test_up_to_date_after_a_build(self):
    self.assertEqual(self.update.returncode, 1, self.update.stdout)  # (bad failed)
    c = self.cell()
    self.assertEqual(c["state"], "up to date", c)
    self.assertEqual(c["reasons"], [])
    self.assertEqual(c["ok"]["state"], "done")
    self.assertEqual(c["ok"]["sha"], self.head)
    self.assertEqual(c["build_type"]["built"], "Release")
    self.assertEqual(c["stages"], {"configure": None, "compile": None, "install": None, "test": "no test step", "clean": None,
                                   "update": None})
    self.assertEqual(c["plan"].split(" → "), ["configure only if needed", "build", "install"])
    self.assertEqual(self.detail()["items"], [])

  def test_never_built(self):
    c = self.cell("dbg")
    self.assertEqual(c["state"], "never built")
    self.assertIsNone(c["ok"])
    self.assertIsNone(c["last"])
    self.assertEqual(c["reasons"], [])
    self.assertIsNone(c["stages"]["configure"])
    self.assertIsNotNone(c["stages"]["compile"])  # (not configured)
    self.assertIsNotNone(c["stages"]["install"])  # (nothing built)
    self.assertIsNotNone(c["stages"]["clean"])  # (nothing to remove)
    self.assertEqual(c["build_type"]["next"], "Debug")

  def test_failed(self):
    c = self.cell("bad")
    self.assertEqual(c["state"], "failed")
    self.assertIsNone(c["ok"])
    self.assertEqual(c["last"]["state"], "failed")
    self.assertIsNone(c["stages"]["configure"])
    self.assertIsNotNone(c["stages"]["install"])  # (nothing built)

  def test_recipe_changed(self):
    ok = self.cell()["ok"]["id"]
    self.demo_with(bt="Debug")
    c = self.cell()
    self.assertEqual(c["state"], "stale")
    self.assertEqual(c["reasons"], ["recipe changed"])
    self.assertEqual(c["ok"]["id"], ok)
    self.assertEqual((c["build_type"]["built"], c["build_type"]["next"]), ("Release", "Debug"))
    self.assertEqual(c["plan"].split(" → ")[0], "configure (changed)")
    d = self.detail()
    self.assertEqual(d["build"]["id"], ok)
    [item] = d["items"]
    self.assertEqual((item["why"], item["kind"], item["build"]), ("recipe changed", "scripts", ok))
    self.assertEqual([(f["name"], f["status"]) for f in item["files"]], [("configure.sh", "changed")])
    diff = item["files"][0]["diff"]
    self.assertIn("-  -DCMAKE_BUILD_TYPE=Release \\", diff)
    self.assertIn("+  -DCMAKE_BUILD_TYPE=Debug \\", diff)

  def test_host_changed(self):
    """A machine whose host was changed: its root forgotten, not asked again yet. What is built is stale by what else
    changed only, and that is what is said."""
    f = self.sb.cfg_dir / "machines/local.toml"
    text = f.read_text()
    with self.yard() as y:
      key = f"root:local:{y.machine('local').root_expr}"
      root = y.setting(key)
      y.set_setting(key, "/as/resolved")
      self.assertEqual(y.cell("demo", "local%default", "default")["reasons"], ["recipe changed"])
      y.set_setting(key, root)
      f.write_text(text.replace("[machines.local]\n", '[machines.local]\nhost = "box.invalid"\nroot = "${SCRATCH}"\n').replace(f'root = "{root}"\n', ""))
      y.set_setting("root:local:${SCRATCH}", root)
      try:
        y._config = None
        y.config()
        self.assertIsNone(y.root(y.machine("local"), resolve=False))
        c = y.cell("demo", "local%default", "default")
        self.assertEqual((c["state"], c["reasons"], c["plan"].split(" → ")[0]), ("up to date", [], "configure only if needed"))
        self.demo_with(bt="Debug")
        self.assertEqual(y.cell("demo", "local%default", "default")["reasons"], ["recipe changed"])
        [item] = y.stale_detail("demo", "local%default", "default")["items"]
        self.assertEqual([f["name"] for f in item["files"]], ["configure.sh"])  # (not env.sh, by its root)
        self.assertFalse([x for x in item["files"][0]["diff"] if "SCRATCH" in x])
        y.set_setting("root:local:${SCRATCH}", "/elsewhere")  # (asked again: another one there)
        self.assertEqual(len(y.stale_detail("demo", "local%default", "default")["items"][0]["files"]), 4)
      finally:
        f.write_text(text)
        y._config = None
        y.config()
        y.set_setting(key, root)

  def test_env_line_changed(self):
    self.demo_with('env = "export DEMO_X=1"')
    c = self.cell()
    self.assertEqual(c["reasons"], ["recipe changed"])
    [item] = self.detail()["items"]
    self.assertEqual([(f["name"], f["status"]) for f in item["files"]], [("env.sh", "changed")])
    self.assertIn("+export DEMO_X=1", item["files"][0]["diff"])

  def test_reverted_change_is_up_to_date_again(self):
    self.demo_with(bt="Debug")
    self.assertEqual(self.cell()["state"], "stale")
    self.sb.write("codes/demo.toml", demo_toml(self.sb.code))
    self.assertEqual(self.cell()["state"], "up to date")  # (the same scripts as built: the same recipe)

  def test_test_step_is_not_part_of_the_recipe(self):
    self.demo_with('test = "echo ok"')
    c = self.cell()
    self.assertEqual((c["state"], c["reasons"]), ("up to date", []))
    self.assertIsNone(c["stages"]["test"])  # (a test step now, and something built to test)

  def test_code_changed(self):
    new = subprocess.run(["git", "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "second change"], cwd=self.sb.code,
                         capture_output=True, text=True, check=True,
                         env={**os.environ, **GIT_ENV, "HOME": str(self.sb.home)}).stdout.strip()
    git("update-ref", "refs/heads/feature", new, cwd=self.sb.code)  # (a commit on a branch: the clone's checkout stays)
    self.demo_with('branch = "feature"')
    c = self.cell()
    self.assertEqual((c["state"], c["reasons"]), ("stale", ["code changed"]))
    self.assertEqual(c["local"]["sha"], new)
    [item] = self.detail()["items"]
    self.assertEqual(item["kind"], "code")
    self.assertEqual((item["then"]["sha"], item["now"]["sha"]), (self.head, new))
    self.assertEqual([x["subject"] for x in item["between"]["commits"]], ["second change"])
    self.assertFalse(item["dirty"])

  def test_code_needed_not_built(self):
    self.demo_with('needs = ["lib"]')
    c = self.cell()
    self.assertEqual((c["state"], c["reasons"]), ("stale", ["lib not built"]))
    self.assertEqual(c["plan"].split(" → ")[0], "lib first (never built)")
    [item] = self.detail()["items"]
    self.assertEqual((item["kind"], item["code"], item["variant"], item["now"]), ("dep", "lib", "default", None))

  # codes built against others (sb2)
  def cells2(self, *codes):
    with self.yard(self.sb2) as y:
      return [y.cell(c, "local%default", "default") for c in codes] + [y.stale_detail(codes[0], "local%default", "default")]

  def test_needs_built_first(self):
    c, base, d = self.cells2("uses", "base")
    self.assertEqual((c["state"], c["reasons"]), ("up to date", []))
    self.assertEqual((base["state"], base["reasons"]), ("up to date", []))
    self.assertLess(base["ok"]["id"], c["ok"]["id"])  # (the code it needs: built first)
    self.assertEqual(c["plan"], "build")  # (nothing first; no configure or install step)
    self.assertEqual(d["items"], [])

  def test_needs_stale(self):
    self.deps_with(base_build="true # changed")  # (base's recipe; not uses' own scripts)
    c, base, d = self.cells2("uses", "base")
    self.assertEqual((base["state"], base["reasons"]), ("stale", ["recipe changed"]))
    self.assertEqual((c["state"], c["reasons"]), ("stale", ["base stale"]))
    self.assertEqual(c["plan"].split(" → "), ["base first (stale)", "build"])
    [item] = d["items"]
    self.assertEqual((item["kind"], item["code"], item["variant"], item["reasons"]), ("dep", "base", "default", ["recipe changed"]))
    self.assertEqual(item["then"]["id"], base["ok"]["id"])  # (the same build of base: stale itself)
    self.assertEqual(item["now"]["id"], base["ok"]["id"])

  def test_needs_env_line_changed(self):
    self.deps_with(base_env="2")
    c, d = self.cells2("uses")
    self.assertIn("recipe changed", c["reasons"])  # (its env.sh has base's env lines)
    files = next(it for it in d["items"] if it["why"] == "recipe changed")["files"]
    self.assertEqual([f["name"] for f in files], ["env.sh"])
    self.assertIn("+export BASE=2", files[0]["diff"])

  def test_matrix(self):
    with self.yard() as y:
      mx = y.matrix()
    states = {(r["code"], r["variant"]): {m: c["state"] for m, c in r["cells"].items()} for r in mx["rows"]}
    self.assertEqual(states, {("demo", "default"): {"local%default": "up to date"}, ("demo", "dbg"): {"local%default": "never built"},
                              ("demo", "bad"): {"local%default": "failed"}, ("lib", "default"): {"local%default": "never built"}})
    self.assertEqual([m["name"] for m in mx["machines"]], ["local%default"])

  def test_matrix_code_and_machine_deleted_meanwhile(self):
    """A code and a machine deleted while the matrix is made: there in all of this answer, gone in the next one."""
    self.sb.write("machines/going.toml", f"""\
      [machines.going]
      root = "{self.sb.tmp / 'going-root'}"
      [machines.going.envs.default]
      """)
    self.sb.write("codes/going.toml", f"""\
      [codes.going]
      path = "{self.sb.code}"
      build = "true"
      machines = ["going"]
      """)
    files = [self.sb.cfg_dir / d / "going.toml" for d in ("codes", "machines")]
    self.addCleanup(lambda: [f.unlink(missing_ok=True) for f in files])
    with self.yard() as y:
      remote_info = y.remote_info

      def deleted(code, *a, **kw):
        for f in files:
          f.unlink(missing_ok=True)
        return remote_info(code, *a, **kw)
      y.remote_info = deleted
      mx = y.matrix()
      cell = next(r for r in mx["rows"] if r["code"] == "going")["cells"]["going%default"]
      self.assertEqual((cell["state"], cell["error"]), ("never built", None))
      self.assertIn("going", mx["titles"]["codes"])
      mx = y.matrix()
      self.assertNotIn("going", [r["code"] for r in mx["rows"]])
      self.assertNotIn("going", mx["titles"]["codes"])
      self.assertRaisesRegex(ValueError, "No machine 'going'", y.machine, "going")

  def test_cli_status_filters(self):
    def rows(*args):
      out = self.sb.cli("status", *args).stdout
      return {ln.split()[0]: next(s for s in ("up to date", "never built", "failed", "stale") if s in nxt)
              for ln, nxt in zip(out.splitlines(), out.splitlines()[1:]) if ln and not ln.startswith(" ")}
    self.assertEqual(rows(), {"demo": "up to date", "demo:dbg": "never built", "demo:bad": "failed", "lib": "never built"})
    self.assertEqual(rows("--never"), {"demo:dbg": "never built", "lib": "never built"})
    self.assertEqual(rows("--failed"), {"demo:bad": "failed"})
    self.assertEqual(rows("demo:dbg"), {"demo:dbg": "never built"})
    self.assertIn("Nothing matches.", self.sb.cli("status", "--stale").stdout)
    self.demo_with(bt="Debug")
    self.assertEqual(rows("--stale"), {"demo": "stale"})


class EndedTest(unittest.TestCase):
  def test_as_the_matrix(self):
    """Each cell's newest finished job (the counts of a hidden page) as the page takes it of the matrix's cells."""
    with closing(Sandbox(study=False)) as sb, sb.patched_env():
      y = sb.yard()
      self.addCleanup(y.db.close)
      add = lambda state, kind="build", target=None: y.x(  # noqa: E731
        "INSERT INTO builds (code, machine, variant, state, kind, target, finished) VALUES ('demo', 'local%default', 'default', ?, ?, ?, ?)",
        (state, kind, target, None if state in ACTIVE else 5))[0]

      def check(*want):
        got = y.ended()
        self.assertEqual(got["demo@local%default:default"], list(want))
        for r in y.matrix()["rows"]:
          for m, c in r["cells"].items():
            jobs = [b for b in (c["ok"], c["last"], c["partial"]) if b and b["finished"]]
            b = max(jobs, key=lambda b: b["id"], default={"id": 0, "state": None})
            self.assertEqual(got.pop(f"{r['code']}@{m}:{r['variant']}"), [b["id"], b["state"]])
        self.assertEqual(got, {})
      check(0, None)
      run = add("running")
      check(0, None)
      y.x("UPDATE builds SET state='done', finished=5 WHERE id=?", (run,))
      check(run, "done")
      add("queued")  # (what is built, while the last one is under way)
      check(run, "done")
      some = add("done", "compile", "one")
      check(some, "done")
      bad = add("cancelled", "configure")
      check(bad, "cancelled")
      add("done", "test")  # (a test run: no build)
      check(bad, "cancelled")
      add("done", "clean")
      add("running")  # (cleaned: nothing built)
      check(0, None)
      sb.config.write_text(sb.config.read_text() + "\nnot toml")
      self.assertEqual(y.ended(), {})


if __name__ == "__main__":
  unittest.main()
