"""Studies (shipyard.studies): reading study.toml (values, paired values, scaling, computed values, targets, job scripts,
[[job]], profile), what is wrong with one, the points and their names, and the plan (runs, builds, node-hours,
problems) the Yard works out of it. Nothing is submitted here."""

import itertools
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from tests.support import Sandbox

from shipyard.config import Config
from shipyard.hub import NotFound
from shipyard.runs import program_paths, view_of
from shipyard.studies import (ONE_BUILD_PH, Study, axis_values, calc, check_plots, computed_order, counts_of, kept_of, merge_options,
                              option_values, parse_list, ph_tokens, plot_names, plots_from_form, profile_command, profile_form, profile_from_form,
                              range_values, resources_of, runs_dropped, sbatch_options, shell_runner, split_key, study_toml, time_hours,
                              zip_groups)

HEAD = 'code = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n'
# a job script with its environment and launch (no problem of its own), {n} the value, {extra} more of it
JOB = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=00:05:00\n{env}\n{launcher} {prefix}/bin/demo --n {n}\n"


def configure(sb: Sandbox):
  """The sandbox's machine with two environments (default, other) and its code with a second variant (dbg)."""
  sb.write("machines/local.toml", f"""\
    [machines.local]
    root = "{sb.root}"
    jobs = 2
    run = {{ scheduler = "slurm", launch = "srun" }}
    [machines.local.envs.default]
    [machines.local.envs.other]
    """)
  sb.write("codes/demo.toml", f"""\
    [codes.demo]
    path = "{sb.code}"
    machines = ["local"]
    build_system = "cmake"
    build_type = "Release"
    [codes.demo.variants.dbg]
    build_type = "Debug"
    """)


# --- helpers of their own -----------------------------------------------------------------------------

class HelperTest(unittest.TestCase):
  def test_time_hours_reads_slurm_time_limits(self):
    for text, hours in [("90", 1.5), ("1:30", 1.5 / 60), ("2:00:00", 2.0), ("1-12", 36.0), ("1-0:30", 24.5),
                        ("1-1:1:1", 25 + 1 / 60 + 1 / 3600), (" 00:05:00 ", 5 / 60)]:
      with self.subTest(text=text):
        self.assertAlmostEqual(time_hours(text), hours)
    self.assertIsNone(time_hours(""))
    self.assertIsNone(time_hours(None))

  def test_range_values_include_stop_and_go_down(self):
    self.assertEqual(range_values("4:16:4"), [4, 8, 12, 16])
    self.assertEqual(range_values("1:3"), [1, 2, 3])
    self.assertEqual(range_values("16:4:-4"), [16, 12, 8, 4])
    self.assertIsNone(range_values("abc"))
    for bad in ("1:4:0", "4:1", "1:4:-1", "0:100000"):
      with self.subTest(bad=bad), self.assertRaises(ValueError):
        range_values(bad)

  def test_parse_list_numbers_ranges_and_quoted_texts(self):
    self.assertEqual(parse_list("1, 2, 8:32:8"), [1, 2, 8, 16, 24, 32])
    self.assertEqual(parse_list("cg gmres"), ["cg", "gmres"])
    self.assertEqual(parse_list("0.5\n1e3\n-2"), [0.5, 1000.0, -2])
    self.assertEqual(parse_list('"4:16", 3'), ["4:16", 3])  # (in quotes: a text, not a range)
    self.assertEqual(axis_values([4, 8], "w"), [4, 8])  # (a list as it is)
    self.assertEqual(axis_values("2:6:2", "w"), [2, 4, 6])
    with self.assertRaisesRegex(ValueError, r"^w: "):
      axis_values("1:2:0", "w")

  def test_zip_groups_plain_lists_one_group_tables_their_own(self):
    self.assertEqual(zip_groups({"a": [1], "b": [2]}), {"": {"a": [1], "b": [2]}})
    self.assertEqual(zip_groups({"A": {"a": [1]}, "B": {"b": [2]}}), {"A": {"a": [1]}, "B": {"b": [2]}})
    self.assertEqual(zip_groups({}), {})
    with self.assertRaises(ValueError):
      zip_groups({"no good": {"a": [1]}})

  def test_sbatch_options_long_names_and_shipyards_own_left_out(self):
    opts, dropped = sbatch_options("#!/bin/bash\n#SBATCH -N 2 -t 10 # two nodes\n#SBATCH --array=1-3 --job-name x\n"
                                   "#SBATCH --gpus a100:4\n#SBATCH --exclusive\necho hi\n")
    self.assertEqual(opts, ["--nodes=2", "--time=10", "--gpus=a100:4", "--exclusive"])
    self.assertEqual(dropped, ["--array=1-3", "--job-name=x"])

  def test_merge_options_later_replaces_earlier(self):
    self.assertEqual(merge_options(["--nodes=1", "--time=5", "--nodes=3"]), ["--time=5", "--nodes=3"])
    self.assertEqual(merge_options(["--nodes=1", "-N=3"]), ["-N=3"])  # (a short name is its long one)
    self.assertEqual(merge_options(["--gpus=2", "--exclusive", "--gpus-per-task=1"]), ["--gpus=2", "--exclusive", "--gpus-per-task=1"])

  def test_resources_of_where_the_tasks_come_from(self):
    cases = [
      (["--nodes=2", "--ntasks=6"], 2, 6, "--ntasks"),
      (["--nodes=2", "--ntasks-per-node=4"], 2, 8, "--nodes × --ntasks-per-node"),
      (["--ntasks=9", "--ntasks-per-node=4"], 3, 9, "--ntasks"),  # (no --nodes: those the tasks need)
      (["--nodes=4", "--ntasks=8", "--ntasks-per-node=4"], 4, 8, "--ntasks"),
      (["--gpus=8", "--gpus-per-task=2"], 1, 4, "--gpus / --gpus-per-task"),
      (["--gpus=8", "--gpus-per-task=1", "--ntasks-per-node=4"], 2, 8, "--gpus / --gpus-per-task"),
      (["--nodes=2", "--gpus-per-node=4", "--gpus-per-task=1"], 2, 8, "--nodes × --gpus-per-node / --gpus-per-task"),
      (["--nodes=3"], 3, 3, "--nodes (one task per node)"),
      (["--nodes=3", "--gpus=4"], 3, 3, None),  # (GPUs but nothing per task: a guess)
      ([], 1, 1, None)]
    for opts, nodes, ntasks, src in cases:
      with self.subTest(opts=opts):
        r = resources_of(opts)
        self.assertEqual((r["nodes"], r["ntasks"], r["ntasks_from"]), (nodes, ntasks, src))
    self.assertEqual(resources_of(["--time=1:00:00"])["time"], "1:00:00")

  def test_calc_grids_part_by_part_and_exact_division(self):
    self.assertEqual(calc("L / g", {"L": "8x8x4", "g": "2x2x1"}), [4, 4, 4])
    self.assertEqual(calc("prod(L)", {"L": "8x8x4"}), 256)
    self.assertEqual(calc("L[1] * 2", {"L": "4x6"}), 12)
    self.assertEqual(calc("max(L)", {"L": "3x9x2"}), 9)
    self.assertEqual(calc("2x2 * n", {"n": 3}), [6, 6])
    self.assertEqual(calc("5 / 2", {}, exact=False), 2.5)
    with self.assertRaisesRegex(ValueError, "does not divide"):
      calc("5 / 2", {})
    with self.assertRaisesRegex(ValueError, "grids of"):
      calc("a + b", {"a": "2x2", "b": "2x2x2"})
    with self.assertRaisesRegex(ValueError, "nosuch"):
      calc("nosuch + 1", {})
    with self.assertRaises(ValueError):
      calc("__import__('os')", {})

  def test_computed_order_dependencies_first_and_cycles_refused(self):
    self.assertEqual(list(computed_order({"b": "a * 2", "a": "n + 1", "c": "b - a"}, {"n"}, "s")), ["a", "b", "c"])
    with self.assertRaisesRegex(ValueError, "cycle"):
      computed_order({"a": "b", "b": "a"}, set(), "s")
    with self.assertRaisesRegex(ValueError, "uses itself"):
      computed_order({"a": "a + 1"}, set(), "s")
    with self.assertRaisesRegex(ValueError, "rename"):
      computed_order({"n": "2"}, {"n"}, "s")
    with self.assertRaises(ValueError):
      computed_order({"a": ""}, set(), "s")

  def test_slug_names_a_point_safely_and_briefly(self):
    self.assertEqual(Study.slug({"n": 1, "L": [4, 4]}), "n=1_L=4x4")
    self.assertEqual(Study.slug({"s": "a b/c"}), "s=a-b-c")
    self.assertEqual(Study.slug({}), "point")
    long = {f"k{i}": "v" * 10 for i in range(10)}
    s = Study.slug(long)
    self.assertLessEqual(len(s), 80)
    self.assertNotEqual(s, Study.slug({**long, "k9": "w" * 10}))  # (cut short: a hash of the whole keeps them apart)
    self.assertRegex(s, r"^[\w.=+-]+$")

  def test_fill_placeholders_parts_arithmetic_and_escapes(self):
    vals = {"n": 3, "L": "4x8"}
    self.assertEqual(Study.fill("--n {n} {{n}} ${n} ${HOME} {L[1]} {L[0] * 2} {x-y}", vals, "w"),
                     "--n 3 {n} ${n} ${HOME} 8 8 {x-y}")
    with self.assertRaisesRegex(ValueError, r"unknown placeholder \{zz\}"):
      Study.fill("{zz}", vals, "w")
    with self.assertRaisesRegex(ValueError, "2 part"):
      Study.fill("{L[3]}", vals, "w")
    self.assertEqual(Study.fill("{zz} {n}", vals, "w", lenient=True), "{zz} 3")
    # a code by a numbered id: {7.prefix} when code 7 is in the run; else digits are no code, as written ('{0.real}')
    self.assertEqual(Study.fill("{7.prefix}/bin/x '{0.real}'", {**vals, "7.prefix": "/p7"}, "w"), "/p7/bin/x '{0.real}'")
    with self.assertRaisesRegex(ValueError, r"unknown placeholder \{7\.prefx\}"):
      Study.fill("{7.prefx}", {**vals, "7.prefix": "/p7"}, "w")
    # (a build of code 7 alone: its {7.prefix} … are {prefix} … (unit_script), so {7.prefx} is unknown there too)
    self.assertEqual(Study.fill("'{0.real}'", {**vals, "code": "7"}, "w"), "'{0.real}'")
    with self.assertRaisesRegex(ValueError, r"unknown placeholder \{7\.prefx\}"):
      Study.fill("{7.prefx}/bin/x", {**vals, "code": "7"}, "w")
    m = ONE_BUILD_PH.search("{launcher} {7:default.prefix}/bin/x")
    self.assertEqual((m[1], m[2], m[3]), ("7", "default", "prefix"))

  def test_keys_of_trials_and_kept_trials(self):
    self.assertEqual(split_key("demo"), ("demo", False))
    self.assertEqual(split_key("demo#trial"), ("demo", True))
    self.assertEqual(split_key("demo#kept:3"), ("demo", "kept:3"))
    self.assertEqual(kept_of("kept:3"), 3)
    self.assertIsNone(kept_of(True))
    self.assertIsNone(kept_of(False))

  def test_profile_command_defaults_and_overrides(self):
    self.assertTrue(profile_command("nsys", {}).startswith("nsys profile "))
    self.assertEqual(profile_command("nsys", {"options": "-o x"}), "nsys -o x")
    self.assertEqual(profile_command("nsys", {"command": "nsys stats"}), "nsys stats")
    self.assertEqual(profile_command("custom", {"options": "perf record --"}), "perf record --")

  def test_counts_of_whole_numbers_and_grids(self):
    self.assertEqual(counts_of(4, "w"), [4])
    self.assertEqual(counts_of("2x2x1", "w"), [2, 2, 1])
    for bad in (0, "x2", "2xx2", "a"):
      with self.subTest(bad=bad), self.assertRaises(ValueError):
        counts_of(bad, "w")


class PlotNamesTest(unittest.TestCase):
  """A plot's series and plot series: one name a text (as before), several a list in the order ticked."""
  P = {"name": "p", "x": "n", "y": ["t"]}

  def test_checked(self):
    for k in ("series", "panels"):
      with self.subTest(k):
        self.assertEqual(check_plots([{**self.P, k: "code"}], "s")[0][k], "code")
        self.assertEqual(check_plots([{**self.P, k: ["code", "P"]}], "s")[0][k], ["code", "P"])
        each = "a line" if k == "series" else "a plot"
        for bad in (["code", "code"], ["code", ""], ["code", 1], 3, {"a": 1}):
          with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, rf"{k} = the value \(or \[values\]\) {each} each"):
            check_plots([{**self.P, k: bad}], "s")
    for p in ({"panels": ["code", "n"]}, {"panels": ["code", "P"], "series": ["m", "P"]}, {"panels": "P", "series": ["m", "P"]}):
      with self.subTest(p=p), self.assertRaisesRegex(ValueError, "panels = a value that is not x or series"):
        check_plots([{**self.P, **p}], "s")
    self.assertEqual(check_plots([{**self.P, "series": ["n", "code"]}], "s")[0]["series"], ["n", "code"])  # (x in the series: a line a point, as with one)
    self.assertEqual((plot_names("a"), plot_names(["a", "b"]), plot_names(""), plot_names(None)), (["a"], ["a", "b"], [], []))

  def test_from_the_page(self):
    got = plots_from_form([{**self.P, "series": [" code ", "P", "", "code"], "panels": ["machine"], "panel_title": "{machine}"},
                           {**self.P, "name": "q", "series": [], "panels": ["", " "], "columns": 2}])
    self.assertEqual((got[0]["series"], got[0]["panels"], got[0]["panel_title"]), (["code", "P"], "machine", "{machine}"))
    self.assertEqual({k for k in ("series", "panels", "columns") if k in got[1]}, set())  # (none: no key, nor what a plot series has)
    self.assertEqual(plots_from_form([{**self.P, "series": "code"}])[0]["series"], "code")
    with self.assertRaisesRegex(ValueError, "panels = a value that is not x or series"):
      plots_from_form([{**self.P, "series": ["code", "P"], "panels": ["P"]}])
    text = study_toml({"name": "s", "plot": got})
    self.assertIn('series = ["code", "P"]', text)
    self.assertIn('panels = "machine"', text)  # (one: a text, an older shipyard reads it)
    self.assertEqual(tomllib.loads(text)["plot"], got)

  def test_rows_under_x(self):
    """x_also: values under the x-axis, a list (a text: a list of one), none empty, twice or x; their rows' own names texts."""
    self.assertEqual(check_plots([{**self.P, "x_also": ["L", "P"], "x_also_labels": {"L": "lattice {L}"}}], "s")[0]["x_also"], ["L", "P"])
    self.assertEqual(check_plots([{**self.P, "x_also": "L"}], "s")[0]["x_also"], "L")
    for bad in (["L", "L"], ["L", ""], ["n"], "n", [1], 3, {"L": 1}, ""):
      with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, r"x_also = \[values shown under the x-axis, each once, not x\]"):
        check_plots([{**self.P, "x_also": bad}], "s")
    for bad in ({"L": 1}, ["L"], "L"):
      with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "x_also_labels = "):
        check_plots([{**self.P, "x_also": ["L"], "x_also_labels": bad}], "s")
    got = plots_from_form([{**self.P, "x_also": [" L ", "", "P", "L"], "x_also_labels": {"L": " lattice ", "P": "", "Q": "gone"}},
                           {**self.P, "name": "q", "x_also": [], "x_also_labels": {"L": "x"}}, {**self.P, "name": "r", "x_also": "L"}])
    self.assertEqual((got[0]["x_also"], got[0]["x_also_labels"]), (["L", "P"], {"L": "lattice"}))  # (a label of a name not in it, empty: gone)
    self.assertEqual({k for k in ("x_also", "x_also_labels") if k in got[1]}, set())  # (none: no key)
    self.assertEqual(got[2]["x_also"], ["L"])
    with self.assertRaisesRegex(ValueError, "not x"):
      plots_from_form([{**self.P, "x_also": ["n"]}])
    text = study_toml({"name": "s", "plot": got})
    self.assertIn('x_also = ["L", "P"]', text)
    self.assertEqual(tomllib.loads(text)["plot"], got)


# --- a study as its files define it ---------------------------------------------------------------------

class StudyDefinitionTest(unittest.TestCase):
  """Study(path, cfg) of study.toml files outside the configuration's studies (nothing else sees them)."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox(study=False)
    configure(cls.sb)
    cls.sb.write("codes/mini.toml", (cls.sb.cfg_dir / "codes/demo.toml").read_text().replace("codes.demo", "codes.mini"))
    with cls.sb.patched_env():
      cls.cfg = cls.sb.yard().config()
    cls.count = itertools.count()

  @classmethod
  def tearDownClass(cls):
    cls.sb.close()

  def load(self, toml, script=JOB, files=None) -> Study:
    """A Study of this study.toml (and job.sh, other files) in a directory of its own."""
    d = self.last = self.sb.tmp / "loose" / f"s{next(self.count)}"
    d.mkdir(parents=True)
    (d / "job.sh").write_text(script)
    for k, v in (files or {}).items():
      (d / k).write_text(v)
    (d / "study.toml").write_text(textwrap.dedent(toml))
    return Study(d / "study.toml", self.cfg)

  def points(self, s):
    pts, problems = s.points()
    return [(p["slug"], p["values"], p["problem"]) for p in pts], problems

  # what varies: the points
  def test_axes_cross_in_order_with_keys_and_slugs(self):
    s = self.load(HEAD + '[axes]\nn = [1, 2]\nsolver = ["cg", "gmres"]\n', JOB.replace("{n}", "{n} {solver}"))
    self.assertEqual(s.name, s.dir.name)  # (no name: its directory's)
    pts, problems = s.points()
    self.assertEqual(problems, [])
    self.assertEqual([p["slug"] for p in pts], ["n=1_solver=cg", "n=1_solver=gmres", "n=2_solver=cg", "n=2_solver=gmres"])
    self.assertEqual(pts[1]["values"], {"n": 1, "solver": "gmres"})
    self.assertEqual(json.loads(pts[1]["key"]), {"n": 1, "solver": "gmres"})
    self.assertEqual(len({p["key"] for p in pts}), 4)
    self.assertEqual(s.value_names(), ["n", "solver"])

  def test_axis_as_text_is_its_ranges(self):
    s = self.load(HEAD + '[axes]\nn = "1, 4:8:2"\n')
    self.assertEqual(s.axes["n"], [1, 4, 6, 8])
    self.assertEqual([p["values"]["n"] for p in s.points()[0]], [1, 4, 6, 8])

  def test_paired_values_go_together(self):
    s = self.load(HEAD + '[axes]\nn = [1, 2]\n[zip]\na = [1, 2, 3]\nb = ["x", "y", "z"]\n')
    pts, _ = self.points(s)
    self.assertEqual(len(pts), 6)  # (2 × 3 pairs, not 2 × 3 × 3)
    self.assertEqual({(v["n"], v["a"], v["b"]) for _, v, _ in pts},
                     {(n, a, b) for n in (1, 2) for a, b in ((1, "x"), (2, "y"), (3, "z"))})

  def test_groups_of_paired_values_cross_each_other(self):
    s = self.load(HEAD + '[axes]\nn = "1:3"\n[zip.A]\na = [1, 2]\nb = [3, 4]\n[zip.B]\nc = [5, 6]\n')
    self.assertEqual(set(s.zip_groups), {"A", "B"})
    pts, _ = self.points(s)
    self.assertEqual(len(pts), 3 * 2 * 2)
    self.assertTrue(all(v["b"] == v["a"] + 2 for _, v, _ in pts))
    self.assertEqual({(v["a"], v["c"]) for _, v, _ in pts}, {(1, 5), (1, 6), (2, 5), (2, 6)})

  def test_strong_scaling_splits_the_size(self):
    s = self.load(HEAD + '[scaling]\nkind = "strong"\nover = "nodes"\ncounts = [1, 2, 4]\nsize = [12]\n')
    pts, problems = self.points(s)
    self.assertEqual(problems, [])
    self.assertEqual([(v["nodes"], v["size"], v["local_size"], v["nodes_grid"]) for _, v, _ in pts],
                     [(1, 12, 12, "1"), (2, 12, 6, "2"), (4, 12, 3, "4")])
    self.assertEqual(list(s.all_values()), ["nodes", "size"])

  def test_strong_scaling_of_a_grid_each_direction(self):
    s = self.load(HEAD + '[scaling]\nkind = "strong"\nover = "nodes"\ncounts = ["2x2", "3x1", 2]\nsize = ["8x8"]\n')
    pts, problems = self.points(s)
    by = {slug: (v, p) for slug, v, p in pts}
    v, p = by["nodes=2x2_size=8x8"]
    self.assertIsNone(p)
    self.assertEqual((v["nodes"], v["nodes_grid"], v["local_size"]), (4, "2x2", "4x4"))
    # 8 over 3: it does not split; a count alone for a size of 2 dimensions: which way is not said; problems of those points
    self.assertIsNotNone(by["nodes=3x1_size=8x8"][1])
    self.assertIsNotNone(by["nodes=2_size=8x8"][1])
    self.assertEqual(sorted(x.split(":")[0] for x in problems), ["nodes=2_size=8x8", "nodes=3x1_size=8x8"])

  def test_weak_scaling_grows_the_size(self):
    s = self.load(HEAD + '[scaling]\nkind = "weak"\nover = "gpus"\ncounts = [1, 4]\nsize = [100]\n')
    pts, _ = self.points(s)
    self.assertEqual([(v["gpus"], v["local_size"], v["size"]) for _, v, _ in pts], [(1, 100, 100), (4, 100, 400)])
    self.assertIn("local_size", s.all_values())

  def test_global_size_is_the_whole_problem_and_size_its_other_name(self):
    for kind, given, whole, local in (("strong", 12, 12, [12, 6]), ("weak", 12, [12, 24], 12)):
      with self.subTest(kind=kind):
        s = self.load(HEAD + f'[scaling]\nkind = "{kind}"\nover = "nodes"\ncounts = [1, 2]\nsize = [{given}]\n',
                      JOB.replace("--n {n}", "--g {global_size} --s {size} --l {local_size}"))
        self.assertTrue(s.size_alias)
        pts = s.points()[0]
        self.assertEqual([p["values"]["global_size"] for p in pts], [p["values"]["size"] for p in pts])
        self.assertEqual([p["values"]["global_size"] for p in pts], whole if isinstance(whole, list) else [whole] * 2)
        self.assertEqual([p["values"]["local_size"] for p in pts], local if isinstance(local, list) else [local] * 2)
        # (the keys, names and what varies as before: size, never global_size)
        lead = "size" if kind == "strong" else "local_size"
        self.assertEqual([p["slug"] for p in pts], [f"nodes=1_{lead}=12", f"nodes=2_{lead}=12"])
        self.assertEqual([json.loads(p["key"]) for p in pts], [{"nodes": 1, lead: 12}, {"nodes": 2, lead: 12}])
        self.assertEqual(list(s.all_values()), ["nodes", lead])
        self.assertIn("global_size", s.value_names())
    s = self.load(HEAD + '[scaling]\nkind = "strong"\nover = "nodes"\ncounts = [2]\nsize = [12]\n[computed]\ngs2 = "global_size * 2"\nsz2 = "size * 2"\n',
                  JOB.replace("--n {n}", "--g {global_size} --s {size} --l {local_size} --c {gs2} {sz2} {global_size[0]} {prod(global_size)}"))
    v = s.points()[0][0]["values"]
    self.assertIn("--g 12 --s 12 --l 6 --c 24 24 12 12\n", s.script_of({**v, "launcher": "srun", "prefix": "/p"})["text"])

  def test_a_value_named_global_size_wins_over_the_alias(self):
    s = self.load(HEAD + '[axes]\nglobal_size = [99]\n[scaling]\nkind = "strong"\nover = "nodes"\ncounts = [2]\nsize = [12]\n',
                  JOB.replace("--n {n}", "--n {global_size} {size}"))
    self.assertFalse(s.size_alias)
    v = s.points()[0][0]["values"]
    self.assertEqual((v["global_size"], v["size"]), (99, 12))
    s = self.load(HEAD + '[axes]\nsize = [1]\n', JOB.replace("{n}", "{size}"))  # (no scaling, a value size: no alias)
    self.assertFalse(s.size_alias)
    self.assertNotIn("global_size", s.points()[0][0]["values"])

  def test_a_hook_that_changes_one_of_the_two_sizes_changes_both(self):
    for hook, want in (("p['size'] = 20", 20), ("p['global_size'] = 30", 30), ("p['size'] = 20\n  p['global_size'] = 30", 30)):
      with self.subTest(hook=hook):
        s = self.load(HEAD + 'hooks = "h.py"\n[scaling]\nkind = "strong"\nover = "nodes"\ncounts = [2]\nsize = [12]\n',
                      JOB.replace("{n}", "{size}"), files={"h.py": f"def point(p):\n  {hook}\n  return p\n"})
        v = s.points()[0][0]["values"]
        self.assertEqual((v["size"], v["global_size"]), (want, want))

  def test_scaling_name_taken_by_a_value_is_an_error(self):
    with self.assertRaisesRegex(ValueError, "size"):
      self.load(HEAD + '[axes]\nsize = [1]\n[scaling]\nkind = "strong"\nover = "nodes"\ncounts = [1]\nsize = [8]\n')
    with self.assertRaisesRegex(ValueError, "strong"):
      self.load(HEAD + '[scaling]\nkind = "sideways"\nover = "nodes"\ncounts = [1]\nsize = [8]\n')

  def test_computed_values_in_the_job_script(self):
    s = self.load(HEAD + '[axes]\nn = [2, 4]\nL = ["8x8"]\n[computed]\nb = "a * 2"\na = "n + 1"\nv = "prod(L)"\nloc = "L / n"\n',
                  JOB.replace("--n {n}", "--n {n} {a} {b} {v} {loc}"))
    self.assertEqual(list(s.computed), ["a", "v", "loc", "b"])  # (b after a, which it needs)
    sc = s.script_of({"n": 4, "L": "8x8", "launcher": "srun", "prefix": "/p"})
    self.assertIn("/p/bin/demo --n 4 5 10 64 2x2\n", sc["text"])
    with self.assertRaisesRegex(ValueError, "does not divide"):
      s.computed_of({"n": 3, "L": "8x8"})

  def test_hooks_skip_change_and_check_points(self):
    hooks = ("def point(p):\n  if p['n'] == 2:\n    return False\n  p['m'] = p['n'] * 10\n  return p\n"
             "def check(p):\n  return 'too big' if p['n'] == 3 else None\n")
    s = self.load(HEAD + 'hooks = "h.py"\n[axes]\nn = [1, 2, 3]\n', files={"h.py": hooks})
    pts, problems = self.points(s)
    self.assertEqual(pts, [("n=1", {"n": 1, "m": 10}, None), ("n=3", {"n": 3, "m": 30}, "too big")])
    self.assertEqual(problems, ["n=3: too big"])

  def test_a_hook_that_fails_is_the_points_problem(self):
    hooks = "def check(p):\n  if p['n'] == 2:\n    raise RuntimeError('no good')\n"
    s = self.load(HEAD + 'hooks = "h.py"\n[axes]\nn = [1, 2]\n', files={"h.py": hooks})
    pts, problems = self.points(s)
    self.assertIsNone(pts[0][2])
    self.assertIn("RuntimeError: no good", pts[1][2])
    self.assertEqual(len(problems), 1)
    with self.assertRaisesRegex(ValueError, "missing.py"):
      self.load(HEAD + 'hooks = "missing.py"\n')

  def test_variants_and_targets(self):
    s = self.load('code = "demo"\nvariant = ["default", "dbg"]\ntargets = ["local"]\nscript = "job.sh"\n[axes]\nn = [1]\n')
    self.assertEqual(s.targets, {"default": ["local%default", "local%other"], "dbg": ["local%default", "local%other"]})
    self.assertEqual([p["slug"] for p in s.points()[0]], ["variant=default_n=1", "variant=dbg_n=1"])
    self.assertEqual(s.build_of({"variant": "dbg"}), ("demo", "dbg"))
    s = self.load('code = "demo"\ntargets = ["local%other", "local%other"]\nscript = "job.sh"\n')
    self.assertEqual(s.targets, {"default": ["local%other"]})

  def test_what_is_wrong_with_a_study(self):
    """Each wrong study.toml: a ValueError that names what is wrong."""
    cases = {
      "unknown key": (HEAD + "colour = 1\n", "colour"),
      "[on] of before": (HEAD + '[on."local"]\nx = 1\n', "no longer read"),
      "[params] of before": (HEAD + "[params]\nx = 1\n", "params"),
      "no such code": ('code = "nope"\ntargets = ["local%default"]\nscript = "job.sh"\n', "'nope'"),
      "no targets": ('code = "demo"\nscript = "job.sh"\n', "targets"),
      "targets empty": ('code = "demo"\ntargets = []\nscript = "job.sh"\n', "targets"),
      "no such machine": ('code = "demo"\ntargets = ["mars"]\nscript = "job.sh"\n', "'mars'"),
      "no such variant": ('code = "demo"\nvariant = "fast"\ntargets = ["local"]\nscript = "job.sh"\n', "'fast'"),
      "a bad name": ('name = "a b"\n' + HEAD, "'a b'"),
      "title not a text": (HEAD + "title = 3\n", "title"),
      "repeats 0": (HEAD + "repeats = 0\n", "repeats"),
      "repeats true": (HEAD + "repeats = true\n", "repeats"),
      "warmup = repeats": (HEAD + "repeats = 2\nwarmup = 2\n", "warmup"),
      "commit": (HEAD + 'commit = "latest"\n', "commit"),
      "scheduler": (HEAD + 'scheduler = "pbs"\n', "scheduler"),
      "shared scope": (HEAD + '[shared]\nscope = "world"\n', "shared"),
      "results folder": (HEAD + 'results = "runs"\n', "results"),
      "results outside": (HEAD + 'results = "../x"\n', "results"),
      "axes not a table": (HEAD + "axes = 3\n", "axes"),
      "a value's name": (HEAD + '[axes]\n"1n" = [1]\n', "'1n'"),
      "no values": (HEAD + "[axes]\nn = []\n", r"(^|\s)n: "),
      "a range of step 0": (HEAD + '[axes]\nn = "1:4:0"\n', "step of 0"),
      "a value twice": (HEAD + "[axes]\na = [1]\n[zip]\na = [1, 2]\n", "twice"),
      "pairs not paired": (HEAD + '[zip]\na = [1, 2, 3]\nb = ["x", "y"]\n', "as many"),
      "computed cycle": (HEAD + '[axes]\nn = [2]\n[computed]\na = "b"\nb = "a"\n', "cycle"),
      "tasks not arithmetic": (HEAD + 'tasks = "{n} +* ("\n', "tasks"),
      "no script file": ('code = "demo"\ntargets = ["local%default"]\nscript = "nope.sh"\n', "nope.sh"),
      "a use of no value": (HEAD + '[axes]\nn = [1]\n[[use]]\nvalue = "m"\nas = "flag"\n', "'m'"),
      "a use as what": (HEAD + '[axes]\nn = [1]\n[[use]]\nvalue = "n"\nas = "telepathy"\n', "as ="),
      "env use not a name": (HEAD + '[axes]\nn = [1]\n[[use]]\nvalue = "n"\nas = "env"\ntext = "1 X"\n', "environment variable"),
      "cmake use of another value": (HEAD + '[axes]\nn = [1]\nm = [2]\n[[use]]\nvalue = "n"\nas = "cmake"\ntext = "-DN={m}"\n',
                                     "only its own"),
      "file use into shipyard's": (HEAD + '[axes]\nn = [1]\n[[use]]\nvalue = "n"\nas = "file"\nfile = "stdout"\n', "shipyard's"),
      "profile tool": (HEAD + '[profile]\ntool = "gprof"\n', "tool"),
      "file of shipyard's": (HEAD + '[[files]]\nname = "stdout"\nsource = "job.sh"\n', "shipyard writes"),
      "file outside the run": (HEAD + '[[files]]\nname = "../x"\nsource = "job.sh"\n', "../x"),
      "one_run of no value": (HEAD + 'one_run = ["m"]\n[axes]\nn = [1, 2]\n', "'m'"),
      "run group of no build": (HEAD + 'run_groups = [["demo:default", "demo:nope"]]\n', "demo:nope"),
      "run group of one build": ('code = "demo"\nvariant = ["default", "dbg"]\ntargets = ["local"]\nscript = "job.sh"\n'
                                 'run_groups = [["demo:default"]]\n', "two builds or more"),
      "a build in two run groups": ('code = "demo"\nvariant = ["default", "dbg"]\ntargets = ["local"]\nscript = "job.sh"\n'
                                    'run_groups = [["demo:default", "demo:dbg"], ["demo:dbg", "demo:default"]]\n', "twice"),
      "keep a file it has not": (HEAD + 'keep = ["out.txt"]\n', "keep"),
      "combine": (HEAD + 'combine = "sum"\n', "combine"),
    }
    for what, (toml, says) in cases.items():
      with self.subTest(what):
        with self.assertRaises(ValueError) as e:
          self.load(toml)
        self.assertRegex(str(e.exception), says)
        self.assertRegex(str(e.exception), rf"^(\S*/)?{self.last.name}\b")  # (which study)

  def test_a_title_where_the_study_needs_the_id(self):
    """A machine or code named by its title: the error says whose title it is and the id to write."""
    keep = self.cfg
    try:
      self.cfg = Config(keep.path, overrides={keep.dir / "machines" / "3.toml": '[machines.3]\ntitle = "Daint GPU"\n[machines.3.envs.gnu]\n',
                                              keep.dir / "codes" / "7.toml": f'[codes.7]\ntitle = "Kokkos"\npath = "{self.sb.code}"\n'})
      with self.assertRaisesRegex(ValueError, "no machine 'Daint GPU%gnu' .*that is the title of machine 3: files name it by its id, \"3\""):
        self.load('code = "demo"\ntargets = ["Daint GPU%gnu"]\nscript = "job.sh"\n')
      with self.assertRaisesRegex(ValueError, "code = 'kokkos' is not a code .*that is the title of code 7"):
        self.load('code = "kokkos"\ntargets = ["local"]\nscript = "job.sh"\n')
    finally:
      self.cfg = keep

  def test_a_job_script_that_runs_nothing(self):
    with self.assertRaisesRegex(ValueError, "runs nothing"):
      self.load(HEAD, "#!/bin/bash\n#SBATCH --nodes=1\n# just comments\n")

  def test_flags_need_args_and_a_profiler_needs_profile(self):
    with self.assertRaisesRegex(ValueError, r"\{args\}"):
      self.load(HEAD + '[axes]\nn = [1]\n[[use]]\nvalue = "n"\nas = "flag"\n')
    with self.assertRaisesRegex(ValueError, r"\{profile\}"):
      self.load(HEAD + '[axes]\nn = [1]\n[profile]\ntool = "nsys"\n')

  def test_a_job_script_without_its_environment_is_a_problem_not_an_error(self):
    s = self.load(HEAD + "[axes]\nn = [1]\n", "#!/bin/bash\n#SBATCH --nodes=1\n{launcher} {prefix}/bin/demo --n {n}\n")
    self.assertIn("{env}", s.script_problem)
    self.assertIsNone(self.load(HEAD + "[axes]\nn = [1]\n").script_problem)

  # the job script filled in
  def test_script_of_fills_values_and_reads_resources(self):
    s = self.load(HEAD + '[axes]\nn = [3]\n[[use]]\nvalue = "n"\nas = "flag"\n[[use]]\nvalue = "n"\nas = "env"\ntext = "N_VAL"\n',
                  "#!/bin/bash\n#SBATCH --nodes={n}\n#SBATCH --time=1:00:00\n#SBATCH --job-name=mine\n{env}\n"
                  "echo {{n}} ${HOME}\n{launcher} {prefix}/bin/demo {args} # {nodes} {ntasks}\n")
    sc = s.script_of({"n": 3, "launcher": "srun", "prefix": "/p"})
    self.assertEqual(sc["res"], {"nodes": 3, "ntasks": 3, "ntasks_from": "--nodes (one task per node)", "time": "1:00:00"})
    self.assertEqual(sc["sbatch"], ["--nodes=3", "--time=1:00:00"])
    self.assertEqual(sc["dropped"], ["--job-name=mine"])
    self.assertIn("echo {n} ${HOME}\n", sc["text"])
    self.assertIn("srun /p/bin/demo --n 3 # 3 3\n", sc["text"])
    self.assertEqual(sc["runtime"]["env"], ["export N_VAL=3"])
    self.assertEqual(Study.node_hours(sc["res"]), 3.0)

  def head_of(self, sbatch, toml="", lenient=False, **values):
    """The job script of a run of grids g, k with these #SBATCH lines: (its options, nodes, ntasks)."""
    s = self.load(HEAD + toml + '[axes]\nn = [8]\ng = ["2x2x2x2"]\nk = ["1x1x2x2"]\n'
                  + ('[computed]\nppn = "min(ntasks, prod(k))"\n' if "{ppn}" in sbatch else ""),
                  "#!/bin/bash\n" + "".join(f"#SBATCH {x}\n" for x in sbatch.split(";")) + "{env}\n{launcher} {prefix}/bin/demo\n")
    sc = s.script_of({"n": 8, "g": "2x2x2x2", "k": "1x1x2x2", "launcher": "srun", "prefix": "/p", **values}, lenient=lenient)
    return sc["sbatch"], sc["res"]["nodes"], sc["res"]["ntasks"]

  def test_sbatch_lines_with_nodes_and_ntasks_of_the_others(self):
    """{ntasks}, {nodes} in an #SBATCH line: of tasks per run or another line (before or after it); nested arithmetic."""
    t8 = "tasks = 8\n"
    cases = [
      ("--ntasks-per-node={min(ntasks,prod(g))}", t8, ["--ntasks-per-node=8", "--ntasks=8"], 1, 8),
      ("--ntasks-per-node={min(ntasks, prod(k))}", t8, ["--ntasks-per-node=4", "--ntasks=8"], 2, 8),
      ("--ntasks-per-node={min(ntasks, 4)}", t8, ["--ntasks-per-node=4", "--ntasks=8"], 2, 8),  # (no other value in it)
      ("--ntasks-per-node={ntasks}", t8, ["--ntasks-per-node=8", "--ntasks=8"], 1, 8),
      ("--ntasks-per-node={ppn}", t8, ["--ntasks-per-node=4", "--ntasks=8"], 2, 8),  # (a computed value of {ntasks})
      ("--ntasks-per-node={min(ntasks, prod(k))};--ntasks={n}", "", ["--ntasks-per-node=4", "--ntasks=8"], 2, 8),
      ("--nodes={ntasks // prod(k)};--ntasks-per-node={prod(k)}", t8, ["--nodes=2", "--ntasks-per-node=4", "--ntasks=8"], 2, 8),
      ("--ntasks={nodes * prod(k)};--nodes=2", "", ["--ntasks=8", "--nodes=2"], 2, 8),
      ("--nodes=2;--ntasks-per-node=4;--cpus-per-task={64 // (ntasks // nodes)}", "",
       ["--nodes=2", "--ntasks-per-node=4", "--cpus-per-task=16"], 2, 8),
      ("--nodes={max(1, (n + prod(g)) // (2 * (min(n, 3) + 1)))}", "", ["--nodes=3"], 3, 3),
    ]
    for sbatch, toml, opts, nodes, ntasks in cases:
      for lenient in (False, True):  # (the run as submitted; the plan's count of nodes)
        with self.subTest(sbatch=sbatch, lenient=lenient):
          self.assertEqual(self.head_of(sbatch, toml, lenient), (opts, nodes, ntasks))
    self.assertEqual(self.head_of("--ntasks-per-node={min(ntasks, prod(g))}", t8, ntasks=2)[0][0], "--ntasks-per-node=2")  # (a value of the name: it)

  def test_sbatch_lines_that_nothing_gives_the_tasks_of(self):
    for sbatch, why in (("--ntasks-per-node={min(ntasks, prod(g))}", r"line 2: \{ntasks\}: nothing else gives the number of tasks"),
                        ("--time=5;--ntasks={nodes * 4}", r"line 3: \{nodes\}: nothing else gives the number of nodes"),
                        ("--nodes={ntasks // 4};--ntasks={nodes * 4}", "nothing else gives"),
                        ("--ntasks-per-node={ppn}", r"\{ppn\} is computed from \{ntasks\}, and nothing else gives"),
                        ("--nodes={max(nosuch, 4)}", r"unknown placeholder \{nosuch\}")):
      with self.subTest(sbatch=sbatch), self.assertRaisesRegex(ValueError, why):
        self.head_of(sbatch)

  def with_options(self, options, head="", body="", toml="", lenient=False):
    """script_of a run (n = 8, g = 2x2x2x2) with these sbatch options of the configuration."""
    s = self.load(HEAD + toml.split("|")[0] + '[axes]\nn = [8]\ng = ["2x2x2x2"]\n' + "".join(toml.split("|")[1:]),
                  "#!/bin/bash\n" + "".join(f"#SBATCH {x}\n" for x in head.split(";") if x) + "{env}\n{launcher} {prefix}/bin/demo " + body + "\n")
    return s.script_of({"n": 8, "g": "2x2x2x2", "prefix": "/p"}, late={"launcher": ["srun -c {sbatch:cpus_per_task}"]} if "-c 6" in options else {"launcher": ["srun"]},
                       options=options, lenient=lenient)

  def test_sbatch_options_of_the_configuration_as_placeholders(self):
    self.assertEqual(option_values(["--ntasks-per-node=4", "-c 8", "--account s1", "--mem={min(a, 2)}G", "--comment=x", "--exclusive",
                                    "--constraint='a b'", "--gpus=1", "-G 2", "--qos=q", "--qos"]),
                     {"sbatch:ntasks_per_node": "4", "sbatch:cpus_per_task": "8", "sbatch:account": "s1", "sbatch:mem": "{min(a, 2)}G",
                      "sbatch:constraint": "a b", "sbatch:gpus": "2"})
    opts = ["--ntasks-per-node=4", "-c 6", "--account=s1234"]
    sc = self.with_options(opts, "--ntasks-per-node={min(ntasks, sbatch:ntasks_per_node)}",
                           "{sbatch:account} {sbatch:cpus_per_task * 2} {prod(g) // sbatch:ntasks_per_node} {twice} {{sbatch:account}} {{sbatch:a * 2}} ${sbatch:x}",
                           'tasks = "2 * {sbatch:ntasks_per_node}"\n|[computed]\ntwice = "max(sbatch:ntasks_per_node, 1) * 2"\n')
    self.assertEqual((sc["sbatch"], sc["res"]["nodes"]), (["--ntasks-per-node=4", "--ntasks=8"], 2))
    self.assertIn("srun -c 6 /p/bin/demo s1234 12 4 8 {sbatch:account} {sbatch:a * 2} ${sbatch:x}\n", sc["text"])
    self.assertEqual(sc["values"]["sbatch:account"], "s1234")
    for tasks in ("sbatch:ntasks_per_node * 2", "{sbatch:ntasks_per_node * 2}"):  # (in braces or not)
      self.assertEqual(self.with_options(opts, "", "", f'tasks = "{tasks}"\n|')["res"]["ntasks"], 8)
    # the script's own option: another value; the placeholder stays the configuration's
    sc = self.with_options(["--cpus-per-task=4"], "--nodes=1;--cpus-per-task=2", "{sbatch:cpus_per_task}")
    self.assertIn("/bin/demo 4\n", sc["text"])
    self.assertEqual(ph_tokens("a {n * sbatch:x} {sbatch:x}", {"n": 2, "sbatch:x": "3"})[1:],
                     [{"ph": "n", "names": ["n", "sbatch:x"], "raw": "{n * sbatch:x}", "value": "6"}, {"t": " "}, {"ph": "sbatch:x", "raw": "{sbatch:x}", "value": "3"}])

  def test_sbatch_options_that_use_placeholders_themselves(self):
    opts = ["--mem={sbatch:ntasks_per_node * per}G", "--ntasks-per-node={min(ntasks, prod(g), 4)}"]  # (one of another, of a computed value of {nodes})
    sc = self.with_options(opts, "--ntasks-per-node={sbatch:ntasks_per_node}", "{sbatch:mem} {x}",
                           'tasks = 8\n|[computed]\nper = "nodes * 3"\nx = "sbatch:ntasks_per_node + per"\n')
    self.assertEqual((sc["res"]["nodes"], sc["res"]["ntasks"]), (2, 8))
    self.assertIn("/bin/demo 24G 10\n", sc["text"])
    sc = self.with_options(["--mem={nosuch}G"], "--nodes=1", "", lenient=True)  # (the plan: not known there, none of it used)
    self.assertEqual(sc["res"]["nodes"], 1)

  def test_sbatch_options_that_are_not_set(self):
    for opts, head, body, why in (
        (["--account=s1"], "", "{sbatch:qos}", r"unknown placeholder \{sbatch:qos\}: no --qos .*set there: \{sbatch:account\} "),
        (["--exclusive"], "", "{sbatch:exclusive}", r"no --exclusive with a value .*set there: none"),
        ([], "--ntasks-per-node={min(4, sbatch:ntasks_per_node)}", "", r"line 2: unknown placeholder \{sbatch:ntasks_per_node\}"),
        ([], "", "{min(4, sbatch:ntasks_per_node)}", r"unknown placeholder \{sbatch:ntasks_per_node\}"),
        (["--ntasks-per-node=4"], "", "{sbatch:ntasks-per-node}", r"unknown placeholder \{sbatch:ntasks\}.*a - in an option is a _"),
        (["--ntasks-per-node={min(ntasks, 4)}"], "--ntasks-per-node={sbatch:ntasks_per_node}", "", r"computed from \{ntasks\}, and nothing else gives"),
        (["--mem={nosuch}"], "--mem={sbatch:mem}", "", r"is \{nosuch\} in the configuration's sbatch options: unknown placeholder \{nosuch\}"),
        (["--mem={sbatch:mem}"], "--mem={sbatch:mem}", "", "it needs itself"),
        (["--mem={n / 3}"], "--nodes=1", "", "does not divide")):
      with self.subTest(opts=opts, head=head, body=body), self.assertRaisesRegex(ValueError, why):
        self.with_options(opts, head, body)

  def test_sbatch_options_not_worked_out_say_why(self):
    """Set, but with a placeholder that is nothing of the run: that is said, not that the option is not set."""
    for opts, body, why in ((["--mem={nosuch}G"], "{sbatch:mem}", r"\{sbatch:mem\} is \{nosuch\}G in the configuration's sbatch options: unknown placeholder \{nosuch\}"),
                            (["--mem={max(nosuch, 4)}"], "", r"unknown placeholder \{nosuch\}"),  # (else it went to Slurm as written)
                            (["--mem={sbatch:qos}G"], "", r"\{sbatch:mem\} is .*: unknown placeholder \{sbatch:qos\}: no --qos")):
      with self.subTest(opts=opts), self.assertRaisesRegex(ValueError, why):
        self.with_options(opts, "--nodes=1", body)
    with self.assertRaisesRegex(ValueError, r"\{sbatch:mem\}: an sbatch option of the configuration goes in the job script"):
      self.load(HEAD + '[axes]\nn = [1]\n[[output]]\nname = "o"\npath = "o_{sbatch:mem}.txt"\n')

  def test_run_vars_worked_out_with_the_job_script(self):
    """A run var may use an sbatch option, {ntasks}, a computed value, arithmetic; one that does not work out: an error
    where it is used, none where it is not; a text in braces that is nothing of the run stays."""
    s = self.load(HEAD + 'tasks = 8\n[axes]\nn = [8]\n[computed]\nhalf = "ntasks / 2"\n',
                  JOB.replace("--nodes=1", "--cpus-per-task={threads}").replace("--n {n}", "{threads} {per} {two} {awk}"))
    vals = {"n": 8, "prefix": "/p", "launcher": "srun", "threads": "{sbatch:cpus_per_task}", "per": "{half * 2}", "two": "{n * 2}-{per}",
            "awk": "{print}", "bad": "{sbatch:qos}"}
    sc = s.script_of(vals, options=["-c 6"], runvars=["threads", "per", "two", "awk", "bad"])
    self.assertIn("--cpus-per-task=6", sc["sbatch"])
    self.assertIn("/bin/demo 6 8 16-8 {print}\n", sc["text"])
    s = self.load(HEAD + "[axes]\nn = [8]\n", JOB.replace("--n {n}", "{bad}"))
    with self.assertRaisesRegex(ValueError, r"\{bad\} is \{sbatch:qos\} in the configuration's run vars: unknown placeholder \{sbatch:qos\}: no --qos"):
      s.script_of(vals, options=["-c 6"], runvars=["bad"])

  def test_tasks_per_run_is_the_arithmetic_of_placeholders(self):
    for tasks, want in (("{min(n, prod(g))}", 8), ("min({n}, prod({g}))", 8), ("min(n, prod(g)) * 2", 16), ("prod({k}) * {n} / 2", 16),
                        ("max(1, min({n}, prod({k})) // ({n} - (3 + 1)))", 1)):
      with self.subTest(tasks=tasks):
        self.assertEqual(self.head_of("--time=5", f'tasks = "{tasks}"\n')[2], want)
    for tasks, why in (("{g}", "not a whole number"), ("{n} - 8", "not a whole number"), ("{n} * m", "m")):
      with self.subTest(tasks=tasks), self.assertRaisesRegex(ValueError, why):
        self.head_of("--time=5", f'tasks = "{tasks}"\n')

  def test_nested_arithmetic_in_the_script_computed_values_and_paths(self):
    s = self.load(HEAD + '[axes]\nn = [8]\ng = ["2x3x4x5"]\n[computed]\na = "g[n - 7]"\nb = "max(min(n, prod(g)), 2 * (a + 1))"\n'
                  '[[output]]\nname = "o"\npath = "o_{g[n - 7]}_{max(1, min(n, prod(g)))}.txt"\n',
                  JOB.replace("--n {n}", "--n {b} {g[min(n, 3)]} {prod(g * g) // (n - (3 + 1))} {(g * 2)[len(g) - 1]}"))
    sc = s.script_of({"n": 8, "g": "2x3x4x5", "launcher": "srun", "prefix": "/p"})
    self.assertIn("--n 8 5 3600 10", sc["text"])
    with self.assertRaisesRegex(ValueError, "nosuch"):  # (a name after a part that cannot be checked yet)
      self.load(HEAD + '[axes]\ng = ["2x3"]\nn = [1]\n[[output]]\nname = "o"\npath = "o_{g[n - 1]}_{nosuch}.txt"\n')

  def test_tasks_per_run_over_the_sbatch_lines(self):
    s = self.load(HEAD + 'tasks = "{n} * 2"\n[axes]\nn = [1, 2]\n')
    sc = s.script_of({"n": 2, "launcher": "srun", "prefix": "/p"})
    self.assertEqual((sc["res"]["ntasks"], sc["added"]), (4, ["--ntasks=4"]))
    self.assertIn("--ntasks=4", sc["sbatch"])
    s = self.load(HEAD + 'tasks = "{n} * 2"\n[axes]\nn = [1, 2]\n', JOB.replace("--nodes=1", "--ntasks=2"))
    self.assertEqual(s.script_of({"n": 1, "launcher": "srun", "prefix": "/p"})["res"]["ntasks"], 2)  # (they agree)
    with self.assertRaisesRegex(ValueError, "make them agree"):
      s.script_of({"n": 2, "launcher": "srun", "prefix": "/p"})

  def test_shell_runner_without_its_directories(self):
    """Waiting for a slot: the slots' directory deleted, it is made again and the tasks run; its job directory too: it ends."""
    if not shutil.which("flock"):
      self.skipTest("no flock")
    top = Path(tempfile.mkdtemp(prefix="shipyard-test-"))
    self.addCleanup(shutil.rmtree, top)
    job, slots = top / "a1", top / ".slots"
    job.mkdir()
    (job / "job.sh").write_text(f'echo "$SHIPYARD_TASK" >> {top}/ran\nrm -rf {slots}\n')
    run = lambda: subprocess.run(["bash", "-c", shell_runner(str(job), 2, str(slots), 1)], timeout=20, capture_output=True)  # noqa: E731
    run()
    self.assertEqual((top / "ran").read_text(), "0\n1\n")
    (job / "job.sh").write_text(f"echo x >> {top}/ran\nrm -rf {slots} {job}\n")
    run()
    self.assertEqual(((top / "ran").read_text(), slots.exists()), ("0\n1\nx\n", False))

  def test_profiler_in_every_run(self):
    """A profiler set: {profile} and its setup in every repeat; without it only where asked (a run of before in repeat 2 …)."""
    script = JOB.replace("{launcher}", "{launcher} {profile}")
    s = self.load(HEAD + 'repeats = 2\n[axes]\nn = [1]\n[profile]\ntool = "nsys"\nsetup = "module load nsight"\n', script)
    self.assertIn("*.nsys-rep", s.collect)  # (its reports: copied back)
    self.assertTrue(s.profiled())
    for rep in (1, 2):
      sc = s.script_of({"n": 1, "repeat": rep, "launcher": "srun", "prefix": "/p"})
      self.assertIn("srun nsys profile ", sc["text"])
      self.assertIn("module load nsight", sc["runtime"]["env"])
      self.assertTrue(sc["profiled"])
    off = s.script_of({"n": 1, "repeat": 2, "launcher": "srun", "prefix": "/p"}, profiled=False)
    self.assertRegex(off["text"], r"\nsrun\s+/p/bin/demo --n 1\n")
    self.assertNotIn("nsys", off["text"])
    self.assertNotIn("module load nsight", off["runtime"]["env"])
    self.assertFalse(off["profiled"])
    s = self.load(HEAD + 'repeats = 2\n[axes]\nn = [1]\n', JOB)
    self.assertEqual((s.profiled(), s.script_of({"n": 1, "repeat": 1, "launcher": "srun", "prefix": "/p"})["profiled"]), (False, False))

  def test_profile_runs_of_before(self):
    """[profile] runs (first, all, anything): no error, every run profiled, a note; the form leaves it out."""
    script = JOB.replace("{launcher}", "{launcher} {profile}")
    for runs in ("first", "all", "x"):
      s = self.load(HEAD + f'[axes]\nn = [1]\n[profile]\ntool = "nsys"\nruns = "{runs}"\n', script)
      self.assertEqual(s.profile_notes(), ["profile: runs is no longer used: every run is profiled (it is dropped when the study is saved)"])
      self.assertIn("srun nsys profile ", s.script_of({"n": 1, "repeat": 2, "launcher": "srun", "prefix": "/p"})["text"])
      self.assertNotIn("runs", profile_form(s.data["profile"]))
    self.assertEqual(profile_from_form({"tool": "nsys", "command": "", "setup": "", "runs": "all"}), {"tool": "nsys"})  # (a page of before)
    note = [s.profile_notes()[0]]  # (the form's Summary: of study.toml as saved)
    self.assertEqual([runs_dropped({"profile": {"tool": "nsys", "runs": "all"}}), runs_dropped({"job": [{"profile": {"tool": "nsys", "runs": "first"}}]}),
                      runs_dropped({"profile": {"tool": "nsys"}}), runs_dropped({})], [note, note, [], []])

  def test_profile_notes_of_times(self):
    """Profiling where times are measured: repeats, a plot of times; a note, never without a profiler."""
    script = JOB.replace("{launcher}", "{launcher} {profile}")
    note = ["every run is profiled: its times include the profiler's overhead"]
    plot = '[[plot]]\nname = "p"\nx = "n"\ny = ["elapsed_s"]\n'
    for more, want in [("", []), ("repeats = 3\n", note), (plot, []), (plot + 'template = "strong"\n', note),
                       (plot + 'template = "throughput"\n', note), (plot + 'as = "efficiency"\n', note), (plot + 'as = "per_x"\n', [])]:
      head, tail = (more, "") if more.startswith("repeats") else ("", more)
      s = self.load(HEAD + head + '[axes]\nn = [1]\n[profile]\ntool = "nsys"\n' + tail, script)
      self.assertEqual(s.profile_notes(), want, more)
      self.assertEqual(s.profile_warnings([], {}), want, more)
    s = self.load(HEAD + 'repeats = 3\n[axes]\nn = [1]\n' + plot + 'template = "strong"\n')
    self.assertEqual(s.profile_warnings([], {}), [])

  # values in one run
  def test_values_in_one_run_make_runs_of_several_points(self):
    script = "#!/bin/bash\n#SBATCH --nodes=1\n{env}\n# shipyard: for n\n{launcher} {prefix}/bin/demo --n {n} --m {m}\n# shipyard: end\n"
    s = self.load(HEAD + 'one_run = ["n"]\n[axes]\nn = [1, 2]\nm = [5, 6]\n', script)
    self.assertIsNone(s.script_problem)
    runs, problems = s.run_groups()
    self.assertEqual(problems, [])
    self.assertEqual([r["slug"] for r in runs], ["m=5", "m=6"])
    self.assertEqual([x["slug"] for x in runs[0]["subs"]], ["n=1_m=5", "n=2_m=5"])
    sc = s.script_of({"m": 5, "launcher": "srun", "prefix": "/p"}, subs=[x["values"] for x in runs[0]["subs"]])
    self.assertIn("# n=1\nsrun /p/bin/demo --n 1 --m 5\n# n=2\nsrun /p/bin/demo --n 2 --m 5\n", sc["text"])

  def test_job_script_line_numbers_after_blocks(self):
    def error_of(body):  # (the error of a run's script: its body after line 3)
      s = self.load(HEAD + 'one_run = ["n", "m"]\n[axes]\nn = [1, 2]\nm = [3, 4]\n', "#!/bin/bash\n#SBATCH --nodes=1\n{env}\n" + body)
      runs = s.run_groups()[0]
      with self.assertRaises(ValueError) as e:
        s.script_of({"launcher": "srun", "prefix": "/p"}, subs=[x["values"] for x in runs[0]["subs"]])
      return str(e.exception)
    nested = "# shipyard: for n\n# shipyard: for m\necho {n} {m}\n# shipyard: end\necho {n}\n# shipyard: end\n"
    self.assertRegex(error_of(nested + "echo {nodse}\n"), r"line 10\b")
    two = "# shipyard: for n\necho {n}\n# shipyard: end\n# shipyard: for m\necho {m}\n# shipyard: end\n"
    self.assertRegex(error_of(two + "echo {nodse}\n"), r"line 10\b")
    self.assertRegex(error_of(nested.replace("echo {n} {m}", "echo {n} {nodse}")), r"line 6\b")

  def test_values_in_one_run_the_job_script_must_go_through(self):
    s = self.load(HEAD + 'one_run = ["n"]\n[axes]\nn = [1, 2]\n', JOB.replace("--n {n}", ""))
    self.assertIn("goes through none", s.script_problem)
    with self.assertRaisesRegex(ValueError, "compile time"):
      self.load(HEAD + 'one_run = ["n"]\n[axes]\nn = [1, 2]\n[[use]]\nvalue = "n"\nas = "cmake"\n')
    with self.assertRaisesRegex(ValueError, "#SBATCH"):
      self.load(HEAD + 'one_run = ["n"]\n[axes]\nn = [1, 2]\n', JOB.replace("--nodes=1", "--nodes={n}"))
    with self.assertRaisesRegex(ValueError, "scaling"):
      self.load(HEAD + 'one_run = ["nodes"]\n[scaling]\nkind = "strong"\nover = "nodes"\ncounts = [1, 2]\nsize = [8]\n')

  # job scripts of some machines
  def test_job_scripts_of_some_machines(self):
    toml = ('code = "demo"\ntargets = ["local%default", "local%other"]\nscript = "job.sh"\ntasks = "1"\n[axes]\nn = [1]\n'
            '[[job]]\nmachines = ["local%other"]\nscript = "job2.sh"\ntasks = "{nodes} * 4"\n')
    job2 = JOB.replace("--nodes=1", "--nodes=2").replace("{launcher}", "{launcher} {profile}")
    s = self.load(toml + '[job.profile]\ntool = "ncu"\n', files={"job2.sh": job2})
    self.assertEqual((s.job_of("local%default"), s.job_of("local%other")), (0, 1))
    self.assertEqual((s.job_label(0), s.job_label(1)), ("local%default", "local%other"))
    other = s.for_target("local%other")
    self.assertIs(s.for_target("local%default"), s)
    self.assertEqual(other.script_file, "job2.sh")
    self.assertEqual(other.profile["tool"], "ncu")
    self.assertIsNone(s.profile)
    self.assertEqual(len(s.all_jobs()), 2)
    self.assertEqual(other.script_of({"n": 1, "launcher": "srun", "prefix": "/p"})["res"]["ntasks"], 8)
    self.assertEqual(s.script_of({"n": 1, "launcher": "srun", "prefix": "/p"})["res"]["ntasks"], 1)
    self.assertIn("*.ncu-rep", s.collect)  # (its reports: copied back from every run)

  def test_job_script_of_a_machine_covers_its_environments(self):
    s = self.load('code = "demo"\ntargets = ["local"]\nscript = "job.sh"\n[axes]\nn = [1]\n'
                  '[[job]]\nmachines = ["local"]\nscript = "job2.sh"\n', files={"job2.sh": JOB})
    self.assertEqual((s.job_of("local%default"), s.job_of("local%other")), (1, 1))
    self.assertEqual(s.job_label(1), "local")
    self.assertNotIn("local", s.job_label(0))  # (the study's own job script: of no machine left)

  def test_what_is_wrong_with_a_job_script_of_some_machines(self):
    two = 'code = "demo"\ntargets = ["local%default", "local%other"]\nscript = "job.sh"\n[axes]\nn = [1]\n'
    cases = {
      "not a machine of the study": (two + '[[job]]\nmachines = ["mars"]\nscript = "job.sh"\n', "mars"),
      "a machine twice": (two + '[[job]]\nmachines = ["local%other"]\nscript = "job.sh"\n'
                          '[[job]]\nmachines = ["local%other"]\nscript = "job.sh"\n', "has a job script already"),
      "no machines": (two + '[[job]]\nmachines = []\nscript = "job.sh"\n', "machines"),
      "no script": (two + '[[job]]\nmachines = ["local%other"]\n', "script"),
      "an unknown key": (two + '[[job]]\nmachines = ["local%other"]\nscript = "job.sh"\nqueue = "x"\n', "queue"),
      "no such file": (two + '[[job]]\nmachines = ["local%other"]\nscript = "nope.sh"\n', r"local%other.*nope\.sh"),
      "tasks not arithmetic": (two + '[[job]]\nmachines = ["local%other"]\nscript = "job.sh"\ntasks = "{n} +* ("\n', "tasks"),
    }
    for what, (toml, says) in cases.items():
      with self.subTest(what):
        with self.assertRaises(ValueError) as e:
          self.load(toml)
        self.assertRegex(str(e.exception), says)
        self.assertRegex(str(e.exception), rf"^(\S*/)?{self.last.name}\b")
        self.assertLessEqual(str(e.exception).count("the job script for"), 1, str(e.exception))  # (said once)
    # its job script's problem is the study's, said of which
    s = self.load(two + '[[job]]\nmachines = ["local%other"]\nscript = "job2.sh"\n',
                  files={"job2.sh": "#!/bin/bash\n#SBATCH --nodes=1\n{launcher} {prefix}/bin/demo --n {n}\n"})
    self.assertTrue(s.script_problem.startswith("the job script for local%other loads no environment"), s.script_problem)

  def test_a_problem_names_its_job_script(self):
    """Of several job scripts the one it is of, the study's own too; of one: as ever."""
    one = 'code = "demo"\ntargets = ["local%default", "local%other"]\nscript = "job.sh"\n[axes]\nn = [1]\n'
    two = one + '[[job]]\nmachines = ["local%other"]\nscript = "job2.sh"\n'
    def said(toml, script=JOB, other=JOB, target="local%other"):
      try:
        s = self.load(toml, script, {"job2.sh": other})
        return s.script_problem or s.for_target(target).script_of({"n": 1, "launcher": "srun", "prefix": "/p"}, lenient="tasks" in toml)["problem"] or ""
      except ValueError as e:
        return str(e).removeprefix(f"{self.last.name}: ")
    bad = {"a line": (JOB.replace("--nodes=1", "--nodes={nodes}"), "the job script", ", line 2: {nodes}: nothing else gives the number of nodes"),
           "a line, unknown": (JOB.replace("--nodes=1", "--nodes={max(2, nosuch)}"), "the job script", ", line 2: {max(2, nosuch)}: unknown placeholder {nosuch}"),
           "its text": (JOB.replace("--n {n}", "--n {nosuch}"), "job script", ": unknown placeholder {nosuch} "),
           "no {env}": (JOB.replace("{env}\n", ""), "the job script", " loads no environment"),
           "{env} in a line": (JOB.replace("{env}", "true && {env}"), "the job script", ", line 4: {env} stands on a line of its own"),
           "capture": (JOB + "shipyard_capture true\n", "the job script", ", line 6: shipyard_capture"),
           "nothing run": ("#!/bin/bash\n#SBATCH --nodes=1\n", "the job script", " runs nothing")}
    for what, (text, pre, post) in bad.items():
      with self.subTest(what):
        self.assertTrue(said(one, text).startswith(pre + post), said(one, text))
        self.assertTrue(said(two, other=text).startswith(f"{pre} for local%other{post}"), said(two, other=text))
        self.assertTrue(said(two, text, target="local%default").startswith(f"{pre} for local%default{post}"), said(two, text, target="local%default"))
    self.assertTrue(said(one.replace("[axes]", 'tasks = "{n} / 2"\n[axes]')).startswith("*tasks per run* ({n} / 2): "))
    self.assertTrue(said(two + 'tasks = "{n} / 2"\n').startswith("*tasks per run* for local%other ({n} / 2): "))
    self.assertTrue(said(two + 'tasks = "{n}"\n', other=JOB.replace("--nodes=1", "--ntasks=2")).startswith("*tasks per run* for local%other ({n}) gives 1 tasks, the job script's "))
    self.assertIn("but the job script for local%other has no {args}", said(two + '[[use]]\nvalue = "n"\nas = "flag"\ntext = "-n {}"\n', JOB.replace("--n {n}", "{args}")))
    self.assertIn("but the job script for local%default has no {args}", said(two + '[[use]]\nvalue = "n"\nas = "flag"\ntext = "-n {}"\n', other=JOB.replace("--n {n}", "{args}")))
    self.assertIn("the #SBATCH lines of the job script for local%other use {n}", said(two.replace("[axes]", 'one_run = ["n"]\n[axes]'), other=JOB.replace("--nodes=1", "--nodes={n}")))
    both = one + '[[job]]\nmachines = ["local%default", "local%other"]\nscript = "job2.sh"\n'  # (none left for the study's own)
    self.assertTrue(said(both, JOB.replace("{env}\n", "")).startswith("the job script for no machine loads no environment"))

  # values that change nothing in the runs of a job script (Study.unused_values; the configuration's: StudyPlanTest)
  def test_a_value_not_used_in_one_of_the_job_scripts_is_said_of_each(self):
    two = ('code = "demo"\ntargets = ["local%default", "local%other"]\nscript = "job.sh"\n[axes]\nn = [1, 2]\nP = [1, 2, 4]\n'
           '[[job]]\nmachines = ["local%other"]\nscript = "job2.sh"\n')
    withP = JOB.replace("--n {n}", "--n {n} -P {P}")
    def unused(toml, script=JOB, other=JOB, **files):
      return [(x["name"], x["job"], x["machines"], x["text"]) for x in self.load(toml, script, {"job2.sh": other, **files}).unused_values()]
    second = ("P", 1, ["local%other"], "{P} is not used in the job script for local%other: its runs with P = 1, 2, 4 are all the same (nothing else they get uses it either)")
    self.assertEqual(unused(two, withP), [second])  # (missing in the second)
    self.assertEqual(unused(two, JOB, withP), [("P", 0, ["local%default"], second[3].replace("local%other", "local%default"))])  # (in the first)
    self.assertEqual(unused(two), [("P", None, ["local%default", "local%other"], "{P} is not used anywhere: its runs with P = 1, 2, 4 are all the same")])  # (in both: once)
    self.assertEqual(unused(two, withP, withP), [])
    prof = two + '[job.profile]\ntool = "custom"\ncommand = "perf record -F {P} --"\n'
    self.assertEqual(unused(prof, withP, JOB.replace("{launcher}", "{launcher} {profile}")), [])  # (only in its profiler)
    self.assertEqual(unused(two + 'tasks = "{P}"\n', withP), [])  # (its tasks per run)
    calc = two.replace("[[job]]", '[computed]\nQ = "P * 2"\n[[job]]')
    self.assertEqual(unused(calc, withP, JOB.replace("--n {n}", "--n {n} -Q {Q}")), [])  # (through a computed value)
    self.assertEqual([x[0] for x in unused(calc, withP)], ["P"])  # (Q is not a value of its own)
    files = two + '[[files]]\nname = "in.txt"\nsource = "in.txt"\n'
    self.assertEqual(unused(files, **{"in.txt": "P = {P}\n"}), [])  # (in an input file: every job script's)
    self.assertEqual([x[1] for x in unused(files.replace('source = "in.txt"', 'source = "in.txt"\nfill = false'), **{"in.txt": "P = {P}\n"})], [None])
    self.assertEqual(unused(two + '[[use]]\nvalue = "P"\nas = "env"\n'), [])  # (a use: every job script's)
    self.assertEqual(unused(two.replace("P = [1, 2, 4]", "P = [3]")), [])  # (one value: nothing to tell apart)
    self.assertEqual(unused(two.replace("P = [1, 2, 4]", "P = [3, 3]")), [])
    sc = ('code = "demo"\ntargets = ["local%default", "local%other"]\nscript = "job.sh"\n[scaling]\nkind = "strong"\nover = "nodes"\n'
          'counts = [1, 2]\nsize = [8, 16]\n[[job]]\nmachines = ["local%other"]\nscript = "job2.sh"\n')
    nodes = JOB.replace("--nodes=1", "--nodes={nodes}").replace(" --n {n}", "")
    self.assertEqual([x[3] for x in unused(sc, nodes.replace("{prefix}", "{size} {prefix}"), JOB.replace("--nodes=1", "--nodes={nodes_grid}").replace(" --n {n}", " {local_size}"))], [])
    self.assertEqual([x[3] for x in unused(sc, nodes, nodes.replace("{prefix}", "{global_size} {prefix}"))],
                     ["{global_size} and {local_size} are not used in the job script for local%default: its runs with global_size = 8, 16 are all the same (nothing else they get uses them either)"])

  def test_a_value_not_used_in_a_job_script_of_a_code_or_run_group(self):
    """Two codes: a value compiled into one only; a run group's job script that goes through a value in one run."""
    two = 'code = ["demo", "mini"]\ntargets = ["local%default"]\nscript = "job.sh"\n[axes]\nn = [1, 2]\nP = [1, 2]\n'
    use = '[[use]]\nvalue = "P"\nas = "cmake"\ncode = "mini"\n'
    s = self.load(two + use)
    self.assertEqual([(x["name"], x["unit"], x["text"]) for x in s.unused_values()],
                     [("P", "demo", "demo: {P} is not used in the job script: its runs with P = 1, 2 are all the same (nothing else they get uses it either)")])
    s = self.load(two.replace('script = "job.sh"', 'script = { demo = "job.sh", mini = "job2.sh" }') + use, files={"job2.sh": JOB})
    self.assertEqual([x["text"] for x in s.unused_values()], ["{P} is not used in the job script of demo: its runs with P = 1, 2 are all the same (nothing else they get uses it either)"])
    group = ('code = "demo"\nvariant = ["default", "dbg"]\ntargets = ["local%default"]\nscript = "job.sh"\none_run = ["P"]\n'
             'run_groups = [["demo:default", "demo:dbg"]]\n[axes]\nn = [1, 2]\nP = [1, 2]\n')
    body = "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=10\n# shipyard: for demo\n{demo.env}\n{launcher} {demo.prefix}/bin/demo --n {n}\n# shipyard: end\n"
    self.assertEqual(self.load(group, body.replace("# shipyard: for demo\n", "# shipyard: for P\n# shipyard: for demo\n").replace("end\n", "end\n# shipyard: end\n")).unused_values(), [])
    self.assertEqual(self.load(group, body.replace("--n {n}", "--n {n} {P}")).unused_values(), [])

  def test_a_problem_names_the_code_or_run_group_of_its_job_script(self):
    """One per code and run group (here demo:dbg alone, demo:default + mini:default): whose it is, once; one for all: as ever."""
    head = ('code = ["demo", "mini"]\nvariant = { demo = ["default", "dbg"], mini = "default" }\ntargets = ["local%%default", "local%%other"]\n'
            'run_groups = [{ builds = ["demo:default", "mini:default"]%s }]\nscript = %s\n[axes]\nn = [1]\n')
    each, one = head % (', script = "group.sh"', '{ demo = "job.sh" }'), head % ("", '"job.sh"')
    group, name = "#!/bin/bash\n#SBATCH --nodes=1\n(\n{demo.env}\n{launcher} {demo.prefix}/bin/demo)\n(\n{mini.env}\n{launcher} {mini.prefix}/bin/demo)\n", "run group 1 (demo:default + mini:default)"
    vals = {"n": 1, "launcher": "srun", "prefix": "/p", "demo.prefix": "/p", "mini.prefix": "/p"}

    def said(toml, unit, script=JOB, group=group, target="local%default"):
      try:
        s = self.load(toml, script, {"group.sh": group, "other.sh": JOB})
        return s.script_problem or s.unit_view(unit).for_target(target).script_of(vals)["problem"] or ""
      except ValueError as e:
        return str(e).removeprefix(f"{self.last.name}: ")
    alone = ("demo", "dbg")
    self.assertEqual((said(each, alone), said(each, 0)), ("", ""))
    for what, (a, b, pre, post) in {"a line": ("--nodes=1", "--nodes={nodes}", "the job script", ", line 2: {nodes}: nothing else gives the number of nodes"),
                                    "its text": ("bin/demo", "bin/demo {nosuch}", "job script", ": unknown placeholder {nosuch} ")}.items():
      with self.subTest(what):
        self.assertTrue(said(each, alone, JOB.replace(a, b)).startswith(f"{pre} of demo{post}"), said(each, alone, JOB.replace(a, b)))
        self.assertTrue(said(each, 0, group=group.replace(a, b)).startswith(f"{pre} of {name}{', line 5' * (what == 'its text')}{post}"), said(each, 0, group=group.replace(a, b)))
    self.assertTrue(said(each, alone, JOB.replace("{env}\n", "")).startswith("the job script of demo loads no environment"), said(each, alone, JOB.replace("{env}\n", "")))
    self.assertTrue(said(each, 0, group=group.replace("{mini.env}\n", "")).startswith(f"the job script of {name} loads no environment of mini"))
    # in one run: what the script does not go through, or its #SBATCH lines use
    inrun = each.replace("script = {", 'one_run = ["n"]\nscript = {')
    self.assertTrue(said(inrun, 0).startswith(f"n is in one run, but the job script of {name} goes through none"), said(inrun, 0))
    self.assertTrue(said(inrun, alone, JOB.replace("--nodes=1", "--nodes={n}")).startswith("the #SBATCH lines of the job script of demo use {n}"))
    self.assertTrue(said(inrun, 0, group=group.replace("--nodes=1", "--nodes={n}")).startswith(f"the #SBATCH lines of the job script of {name} use {{n}}"))
    # {args}, {profile}: the first without
    flag = '[[use]]\nvalue = "n"\nas = "flag"\ntext = "-n {}"\n'
    self.assertIn("but the job script of demo has no {args}", said(each + flag, 0))
    self.assertIn(f"but the job script of {name} has no {{args}}", said(each + flag, 0, JOB + "# {args}\n"))
    self.assertIn(f"but the job script of {name} has no {{profile}}", said(each + '[profile]\ntool = "ncu"\n', 0, JOB + "# {profile}\n"))
    # with one of some machines: both; that one is of every code
    two = ('code = ["demo", "mini"]\ntargets = ["local%default", "local%other"]\nscript = { demo = "job.sh", mini = "group.sh" }\n[axes]\nn = [1]\n'
           '[[job]]\nmachines = ["local%other"]\nscript = "other.sh"\n')
    bad = JOB.replace("--nodes=1", "--nodes={nodes}")
    self.assertTrue(said(two, ("mini", "default"), group=bad).startswith("the job script for local%default of mini, line 2: "), said(two, ("mini", "default"), group=bad))
    self.assertEqual(said(two, ("mini", "default"), group=bad, target="local%other"), "")
    self.assertTrue(said(two, 0, group=JOB.replace("{env}\n", "")).startswith("the job script for local%default of mini loads no environment"))
    # one for all: as ever
    self.assertTrue(said(one, alone).startswith(f"{name}: the job script, line 4: {{env}}: each run runs several builds"), said(one, alone))
    both = "#!/bin/bash\n#SBATCH --nodes={nodes}\n# shipyard: for demo\n{demo.env}\n{launcher} {demo.prefix}/bin/demo\n# shipyard: end\n# shipyard: for mini\n(\n{mini.env}\n{launcher} {mini.prefix}/bin/demo)\n# shipyard: end\n"
    for u in (alone, 0):
      self.assertTrue(said(one, u, both).startswith("the job script, line 2: {nodes}: nothing else gives"), said(one, u, both))

  def test_try_values(self):
    s = self.load(HEAD + "repeats = 3\n[axes]\nn = [1, 2]\nm = [5]\n")
    self.assertEqual(s.check_try_values({"n": [2]}), {"n": [2]})
    self.assertEqual(s.check_try_values({"n": ["2"]}), {"n": [2]})  # (as written)
    self.assertIsNone(s.check_try_values({"n": [1, 2]}))  # (all of them)
    self.assertIsNone(s.check_try_values(None))
    for bad, says in (({"q": [1]}, "q"), ({"n": [7]}, "7"), ({"n": []}, "none"), ([1], "values")):
      with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, says):
        s.check_try_values(bad)

  def test_try_paired_values(self):
    """Names of one [zip] (in any order) with rows of theirs: {(names in the file's order): [rows]}; all rows: left out."""
    s = self.load(HEAD + '[axes]\nn = [1, 2]\n[zip]\nkind = ["strong", "weak"]\nw = [0, 1]\n')
    self.assertEqual(s.check_try_values({"kind,w": [["weak", 1]]}), {("kind", "w"): [("weak", 1)]})
    self.assertEqual(s.check_try_values({"w, kind": [["0", "strong"]], "n": [1]}), {("kind", "w"): [("strong", 0)], "n": [1]})  # (as written)
    self.assertIsNone(s.check_try_values({"kind,w": [["weak", 1], ["strong", 0]]}))
    self.assertEqual(s.check_try_values({"kind": ["weak"]}), {"kind": ["weak"]})  # (a page of before)
    for bad, says in (({"kind,w": [["strong", 1]]}, r"kind, w = strong, 1 do not go together \(strong, 0; weak, 1\)"), ({"kind,n": [["weak", 1]]}, "not paired"),
                      ({"kind,kind": [["weak", "weak"]]}, "not paired"), ({"kind,w": [["weak"]]}, "a row of 2"), ({"kind,w": []}, "none")):
      with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, says):
        s.check_try_values(bad)


# --- the plan: what submitting would do ------------------------------------------------------------------

class StudyPlanTest(unittest.TestCase):
  """Yard.study_plan of studies in the configuration (nothing submitted)."""

  @classmethod
  def setUpClass(cls):
    cls.sb = sb = Sandbox()
    configure(sb)
    sb.add_study("jobs", 'code = "demo"\ntargets = ["local%default", "local%other"]\nscript = "job.sh"\nrepeats = 2\nwarmup = 1\n'
                         '[axes]\nn = [1, 2, 3]\n[[job]]\nmachines = ["local%other"]\nscript = "job2.sh"\n', JOB)
    (sb.studies / "jobs" / "job2.sh").write_text(JOB.replace("--nodes=1", "--nodes=4").replace("00:05:00", "2:00:00"))
    sb.add_study("variants", 'code = "demo"\nvariant = ["default", "dbg"]\ntargets = ["local%default"]\nscript = "job.sh"\n'
                             '[axes]\nn = [1, 2]\n', JOB)
    sb.add_study("cmake", 'code = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n[axes]\nn = [1, 2]\n'
                          '[[use]]\nvalue = "n"\nas = "cmake"\n', JOB)
    sb.add_study("group", 'code = "demo"\nvariant = ["default", "dbg"]\ntargets = ["local%default"]\nscript = "job.sh"\n'
                          'run_groups = [["demo:default", "demo:dbg"]]\n[axes]\nn = [1, 2]\n',
                 "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=10\n# shipyard: for demo\n{demo.env}\n"
                 "{launcher} {demo.prefix}/bin/demo --n {n}\n# shipyard: end\n")
    sb.add_study("computed", 'code = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\n[axes]\nn = [1, 2, 5]\nL = [12]\n'
                             '[computed]\nloc = "L / n"\n', JOB.replace("--n {n}", "--n {n} --loc {loc}"))
    sb.add_study("table", 'code = "demo"\ntargets = ["local%r2", "local%r4"]\nscript = "job.sh"\n[scaling]\nkind = "strong"\nover = "nodes"\n'
                          'counts = [1, 2]\nsize = [64]\n[axes]\nn = [1]\n[computed]\nhalf = "local_size / 2"\nranks = "nodes * node_ranks"\nlate = "repeat * half"\n', JOB)
    sb.add_study("tableone", 'code = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\none_run = ["n"]\n[axes]\nn = [1, 2]\nm = [3]\n'
                             '[computed]\nk = "n * m"\nj = "m * 2"\n',
                 "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=10\n{env}\n# shipyard: for n\n{launcher} {prefix}/bin/demo --n {n} --k {k}\n# shipyard: end\n")
    sb.add_study("tasks", 'code = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\ntasks = "{n} * 2"\n[axes]\nn = [1, 2]\n',
                 JOB.replace("--nodes=1", "--ntasks=2").replace("00:05:00", "30"))
    sb.add_study("pernode", 'code = "demo"\ntargets = ["local%default"]\nscript = "job.sh"\ntasks = 8\n[axes]\nk = ["1x1x2x2"]\n',
                 JOB.replace("--nodes=1", "--ntasks-per-node={min(ntasks, prod(k))}").replace("--n {n}", "").replace("00:05:00", "30"))
    with open(sb.config.parent / "machines/local.toml", "a") as f:  # (an environment with sbatch options)
      f.write('[machines.local.envs.big]\nrun = { sbatch = ["--ntasks-per-node=4", "-c 8", "--mem={ntasks * 2}G", "--exclusive"], '
              'launch = "srun -c {sbatch:cpus_per_task}" }\n')
      f.write('[machines.local.envs.r2]\nrun = { vars = { node_ranks = "2" } }\n[machines.local.envs.r4]\nrun = { vars = { node_ranks = "4" } }\n')
      f.write('[machines.local.envs.pe]\nrun = { env = ["export OMP_NUM_THREADS={P}"] }\n')
    sb.add_study("options", 'code = "demo"\ntargets = ["local%big"]\nscript = "job.sh"\ntasks = 8\n[axes]\nn = [1]\n',
                 JOB.replace("--nodes=1", "--ntasks-per-node={min(ntasks, sbatch:ntasks_per_node)}").replace("--n {n}", "--mem {sbatch:mem}"))
    sb.add_study("optgroup", 'code = "demo"\nvariant = ["default", "dbg"]\ntargets = ["local%big"]\nscript = "job.sh"\n'
                             'run_groups = [["demo:default", "demo:dbg"]]\n[axes]\nn = [1, 2]\n',
                 "#!/bin/bash\n#SBATCH --nodes={sbatch:ntasks_per_node // 2}\n#SBATCH --time=10\n# shipyard: for demo\n{demo.env}\n"
                 "{launcher} {demo.prefix}/bin/demo --n {n * sbatch:cpus_per_task}\n# shipyard: end\n")
    sb.add_study("unused", 'code = "demo"\ntargets = ["local%default", "local%pe"]\nscript = "job.sh"\n[axes]\nn = [1, 2]\nP = [1, 2]\n'
                           '[[job]]\nmachines = ["local%pe"]\nscript = "job2.sh"\n', JOB)
    (sb.studies / "unused" / "job2.sh").write_text(JOB)
    sb.add_study("notasks", HEAD + "[axes]\nn = [1, 2]\n",
                 "#!/bin/bash\n#SBATCH --gpus=4\n{env}\nmpirun -n {ntasks} {prefix}/bin/demo --n {n}\n")
    sb.add_study("notasks2", 'code = "demo"\ntargets = ["local%default", "local%other"]\nscript = "job.sh"\n[axes]\nn = [1]\n'
                             '[[job]]\nmachines = ["local%other"]\nscript = "job2.sh"\n', JOB)
    (sb.studies / "notasks2" / "job2.sh").write_text("#!/bin/bash\n#SBATCH --gpus=4\n{env}\nmpirun -n {ntasks} {prefix}/bin/demo --n {n}\n")
    sb.add_study("noenv", HEAD + "[axes]\nn = [1, 2]\n", "#!/bin/bash\n#SBATCH --nodes=1\n{launcher} {prefix}/bin/demo --n {n}\n")
    sb.add_study("placeholder", HEAD + "[axes]\nn = [1, 2]\n", JOB.replace("--n {n}", "--n {n} {nosuch}"))
    sb.add_study("reread", HEAD + "[axes]\nn = [1]\n", JOB)
    sb.add_study("broken", HEAD + "repeats = 0\n", JOB)
    sb.add_study("twin1", 'name = "twin"\n' + HEAD, JOB)
    sb.add_study("twin2", 'name = "twin"\n' + HEAD, JOB)
    sb.write("codes/7.toml", f'[codes.7]\npath = "{sb.code}"\nmachines = ["local"]\nbuild_system = "cmake"\n')  # (a numbered id)
    sb.add_study("numbered", 'code = ["7", "demo"]\ntargets = ["local%default"]\nscript = "job.sh"\n'
                             'run_groups = [["7:default", "demo:default"]]\n[axes]\nn = [1, 2]\n',
                 "#!/bin/bash\n#SBATCH --nodes=1\n#SBATCH --time=10\n{7.env}\n{demo.env}\n"
                 "{launcher} {7.prefix}/bin/seven --n {n} | python3 -c \"print('{0.real}'.format(2))\"\n{launcher} {demo.prefix}/bin/demo\n")
    sb.add_study("apart", 'code = ["7", "demo"]\ntargets = ["local%default"]\nscript = "job.sh"\n[axes]\nn = [1, 2]\n', JOB)
    with sb.patched_env():
      cls.y = sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.sb.close()

  def plan(self, name):
    with self.sb.patched_env():
      return self.y.study_plan(name)

  def test_plan_of_the_demo_study(self):
    p = self.plan("demo")
    self.assertEqual((p["name"], p["code"], p["variants"], p["targets"]), ("demo", "demo", ["default"], {"default": ["local%default"]}))
    self.assertEqual(p["axes"], {"n": [1, 2]})
    self.assertEqual([(r["target"], r["slug"], r["rep"], r["instance"], r["problem"], r["run"]) for r in p["runs"]],
                     [("local%default", "n=1", 1, "default", None, None), ("local%default", "n=2", 1, "default", None, None)])
    self.assertEqual(p["runs"][0]["res"], {"nodes": 1, "ntasks": 1, "ntasks_from": "--nodes (one task per node)", "time": "00:05:00"})
    self.assertAlmostEqual(p["runs"][0]["node_hours"], 5 / 60)
    self.assertEqual(list(p["node_hours"]), ["local"])  # (per machine)
    self.assertAlmostEqual(p["node_hours"]["local"], 2 * 5 / 60)
    self.assertEqual([(b["code"], b["target"], b["variant"], b["runs"]) for b in p["builds"]], [("demo", "local%default", "default", 2)])
    self.assertEqual(p["builds"][0]["state"], "never built")
    self.assertEqual((p["arrays"], p["problems"], p["warnings"]), (1, [], []))
    self.assertEqual([x["slug"] for x in p["points"]], ["n=1", "n=2"])
    self.assertEqual(p["pins"]["default"]["pinned"], False)  # (pinned at the first submit)
    self.assertRegex(p["pins"]["default"]["sha"], r"^[0-9a-f]{40}$")

  def test_repeats_warmup_and_a_job_script_of_one_environment(self):
    p = self.plan("jobs")
    runs = p["runs"]
    self.assertEqual(len(runs), 3 * 2 * 2)  # (points × targets × repeats)
    self.assertEqual({(r["rep"], r["warm"]) for r in runs}, {(1, True), (2, False)})
    by_target = {t: [r for r in runs if r["target"] == t] for t in ("local%default", "local%other")}
    self.assertTrue(all(r["res"]["nodes"] == 1 and r["res"]["time"] == "00:05:00" for r in by_target["local%default"]))
    self.assertTrue(all(r["res"]["nodes"] == 4 and r["res"]["time"] == "2:00:00" for r in by_target["local%other"]))
    self.assertAlmostEqual(p["node_hours"]["local"], 6 * 5 / 60 + 6 * 4 * 2.0)
    self.assertEqual(p["arrays"], 4)  # (warm-up repeats: an array per repeat, per target)
    self.assertEqual(sorted((b["target"], b["runs"]) for b in p["builds"]), [("local%default", 6), ("local%other", 6)])
    self.assertEqual(p["problems"], [])

  def test_variants_each_a_build_of_their_own(self):
    p = self.plan("variants")
    self.assertEqual(p["axes"], {"variant": ["default", "dbg"], "n": [1, 2]})
    self.assertEqual([(r["variant"], r["slug"], r["instance"]) for r in p["runs"]],
                     [("default", "variant=default_n=1", "default"), ("default", "variant=default_n=2", "default"),
                      ("dbg", "variant=dbg_n=1", "dbg"), ("dbg", "variant=dbg_n=2", "dbg")])
    self.assertEqual(sorted((b["variant"], b["runs"]) for b in p["builds"]), [("dbg", 2), ("default", 2)])

  def test_a_value_compiled_in_makes_a_build_per_value(self):
    p = self.plan("cmake")
    insts = [r["instance"] for r in p["runs"]]
    self.assertEqual(len(set(insts)), 2)
    sha = p["pins"]["default"]["sha"]
    for i in insts:
      self.assertRegex(i, r"^default\[\+[0-9a-f]{12}\]#" + sha[:12] + "$")  # (its changes to the build, its commit pinned)
    self.assertEqual(sorted(b["variant"] for b in p["builds"]), sorted(insts))
    self.assertEqual(insts, [r["instance"] for r in self.plan("cmake")["runs"]])  # (the same changes: the same build)

  def test_a_run_group_runs_each_build_in_one_run(self):
    p = self.plan("group")
    self.assertEqual(p["run_groups"], [["demo:default", "demo:dbg"]])
    self.assertEqual([(r["slug"], r["npoints"], r["subs"]) for r in p["runs"]],
                     [("n=1", 2, ["variant=default_n=1", "variant=dbg_n=1"]), ("n=2", 2, ["variant=default_n=2", "variant=dbg_n=2"])])
    self.assertEqual(sorted((b["variant"], b["runs"]) for b in p["builds"]), [("dbg", 2), ("default", 2)])
    self.assertEqual(p["problems"], [])

  def test_a_code_by_a_numbered_id_in_the_job_script(self):
    p = self.plan("numbered")
    self.assertEqual(p["problems"], [])
    self.assertEqual([(r["slug"], r["instance"], r["problem"]) for r in p["runs"]],
                     [("n=1", "7:default|demo:default", None), ("n=2", "7:default|demo:default", None)])
    with self.sb.patched_env():
      s = self.y.study("numbered")
      run = self.y.runs_of(s)[0][0]
      rr = self.y.resolve_run(s, run, "/R", None)
    script = rr["script"]
    self.assertIn(("{7.prefix}/bin/seven", "/R/envs/default/install/7/default/bin/seven"),
                  program_paths(view_of(s, run), rr["values"]))  # (the programs it runs: code 7's too)
    self.assertIn("# {7.env}: the build's environment", script)  # ({7.env}, {7.prefix}: code 7's; '{0.real}' as written)
    self.assertIn("\nsrun /R/envs/default/install/7/default/bin/seven --n 1 | python3 -c \"print('{0.real}'.format(2))\"\n", script)

  def test_a_computed_value_that_does_not_divide_is_a_problem_of_its_point(self):
    p = self.plan("computed")
    by = {r["slug"]: r for r in p["runs"]}
    self.assertIsNone(by["n=1_L=12"]["problem"])
    self.assertIsNone(by["n=2_L=12"]["problem"])
    self.assertIn("does not divide", by["n=5_L=12"]["problem"])
    self.assertTrue(any("n=5" in x and "does not divide" in x for x in p["problems"]), p["problems"])
    self.assertFalse(any("n=1_" in x or "n=2_" in x for x in p["problems"]))
    self.assertAlmostEqual(p["node_hours"]["local"], 2 * 5 / 60)  # (not of the run that cannot be submitted)
    self.assertEqual(sum(b["runs"] for b in p["builds"]), 2)

  def test_tasks_per_run_and_the_sbatch_lines_must_agree(self):
    p = self.plan("tasks")
    by = {r["slug"]: r for r in p["runs"]}
    self.assertIsNone(by["n=1"]["problem"])
    self.assertEqual((by["n=1"]["res"]["ntasks"], by["n=1"]["res"]["ntasks_from"]), (2, "tasks = {n} * 2"))
    self.assertIn("make them agree", by["n=2"]["problem"])
    self.assertIsNone(by["n=2"]["instance"])
    self.assertAlmostEqual(p["node_hours"]["local"], 0.5)  # (#SBATCH --time=30: minutes)

  def test_tasks_per_node_worked_out_of_the_tasks(self):
    p = self.plan("pernode")
    self.assertEqual((p["problems"], p["runs"][0]["problem"]), ([], None))
    self.assertEqual((p["runs"][0]["res"]["nodes"], p["runs"][0]["res"]["ntasks"]), (2, 8))
    self.assertAlmostEqual(p["node_hours"]["local"], 1.0)
    with self.sb.patched_env():
      _, rr, *_ = self.y.preview_run(self.y.study("pernode"), None)
    self.assertIn("--ntasks-per-node=4", rr["sbatch"])
    self.assertIn("{min(ntasks, prod(k))}", str(rr["explain"]), "the option as written, the spaces in it too")

  def test_sbatch_options_of_the_machine_in_the_script(self):
    p = self.plan("options")
    self.assertEqual((p["problems"], p["runs"][0]["problem"], p["runs"][0]["res"]["nodes"]), ([], None, 2))
    with self.sb.patched_env():
      _, rr, *_ = self.y.preview_run(self.y.study("options"), None)
      prev = self.y.study_preview("options", self.y.study_form("options")["form"])
    self.assertEqual(rr["sbatch"], ["-c 8", "--mem=16G", "--exclusive", "--ntasks-per-node=4", "--time=00:05:00", "--ntasks=8"])
    self.assertIn("srun -c 8 ", rr["script"])
    self.assertIn("--mem 16G", rr["script"])
    ph = rr["explain"]["placeholders"]["sbatch:ntasks_per_node"]
    self.assertEqual((ph["value"], ph["used"]), ("4", True))
    self.assertIn("--ntasks-per-node of environment big of machine local", ph["source"])
    self.assertEqual([(x["name"], x["value"], x["where"]) for x in prev["placeholders"] if x["group"] == "machine" and x["name"].startswith("sbatch:")],
                     [(f"sbatch:{k}", v, "environment big of machine local") for k, v in (("cpus_per_task", "8"), ("mem", "16G"), ("ntasks_per_node", "4"))])

  def test_sbatch_options_in_a_run_group(self):
    p = self.plan("optgroup")
    self.assertEqual((p["problems"], [r["res"]["nodes"] for r in p["runs"]]), ([], [2, 2]))
    with self.sb.patched_env():
      _, rr, *_ = self.y.preview_run(self.y.study("optgroup"), None)
    self.assertEqual(rr["script"].count("--n 8\n"), 2)  # (a copy of the block for each build)
    self.assertEqual(rr["groups"]["options"]["sbatch:mem"], "environment big of machine local")

  def test_the_points_table_has_the_computed_values(self):
    """The preview's runs of the first repeat: each point's computed values, by machine (a run var of each: they differ),
    one not known here with why; values in one run: each point of the run with its own; a point with a problem: none."""
    with self.sb.patched_env():
      runs = self.y.study_preview("table", self.y.study_form("table")["form"])["runs"]
      one = self.y.study_preview("tableone", self.y.study_form("tableone")["form"])["runs"]
      bad = self.y.study_preview("computed", self.y.study_form("computed")["form"])["runs"]
    late = {"why": "needs {repeat}: the run's own, known in its job script"}
    self.assertEqual([(r["target"], r["slug"], r["computed"]) for r in runs], [
      ("local%r2", "nodes=1_size=64_n=1", {"half": "32", "ranks": "2", "late": late}), ("local%r2", "nodes=2_size=64_n=1", {"half": "16", "ranks": "4", "late": late}),
      ("local%r4", "nodes=1_size=64_n=1", {"half": "32", "ranks": "4", "late": late}), ("local%r4", "nodes=2_size=64_n=1", {"half": "16", "ranks": "8", "late": late})])
    self.assertEqual(runs[1]["values"], {"nodes": 2, "size": 64, "nodes_grid": "2", "local_size": 32, "global_size": 64, "n": 1})
    self.assertEqual([(x["slug"], x["values"], x["computed"]) for x in one[0]["subs"]],
                     [("n=1_m=3", {"n": 1, "m": 3}, {"k": "3", "j": "6"}), ("n=2_m=3", {"n": 2, "m": 3}, {"k": "6", "j": "6"})])
    self.assertEqual([(r["slug"], r.get("computed"), bool(r["problem"])) for r in bad],
                     [("n=1_L=12", {"loc": "12"}, False), ("n=2_L=12", {"loc": "6"}, False), ("n=5_L=12", None, True)])
    d = self.sb.add_study("tablebad", (self.sb.studies / "tableone/study.toml").read_text().replace('one_run', 'hooks = "h.py"\none_run').replace("m = [3]", "m = [3, 4]"),
                          (self.sb.studies / "tableone/job.sh").read_text())
    (d / "h.py").write_text('def check(p):\n  if p["n"] == 2 and p["m"] == 4:\n    return "no"\n')
    with self.sb.patched_env():  # (values in one run, one of them with a problem: the run's, each of its points a row)
      one = self.y.study_preview("tablebad", self.y.study_form("tablebad")["form"])["runs"]
    self.assertEqual([(r["slug"], bool(r["problem"])) for r in one], [("m=3", False), ("m=4", True)])
    self.assertEqual([(x["slug"], x["values"], x["computed"]) for x in one[1]["subs"]], [("n=1_m=4", {"n": 1, "m": 4}, None), ("n=2_m=4", {"n": 2, "m": 4}, None)])
    runs_of = type(self.y).runs_of  # (of the runs of repeat 2: none, the answer stays small)
    with self.sb.patched_env(), mock.patch.object(type(self.y), "runs_of", lambda y, s: ([dict(r, rep=2) for r in runs_of(y, s)[0]], [])):
      self.assertFalse(any("computed" in r for r in self.y.study_preview("table", self.y.study_form("table")["form"])["runs"]))

  def test_computed_shown_when_the_preview_fails(self):
    """No run to preview (an error): the points as they are, each with its computed values; one that does not divide, said."""
    with self.sb.patched_env():
      form = self.y.study_form("computed")["form"]
      with mock.patch.object(type(self.y), "preview_run", side_effect=ValueError("no runs: choose targets")):
        runs = self.y.study_preview("computed", form)["runs"]
    self.assertEqual([r.get("computed") for r in runs[:2]], [{"loc": "12"}, {"loc": "6"}])

  def test_preview_runs_name_their_builds(self):
    """Whose job script a run of the preview has: its build, a run group's each."""
    for name, builds in (("variants", [["demo:default"]] * 2 + [["demo:dbg"]] * 2), ("group", [["demo:default", "demo:dbg"]] * 2)):
      with self.subTest(name=name), self.sb.patched_env():
        self.assertEqual([r["builds"] for r in self.y.study_preview(name, self.y.study_form(name)["form"])["runs"]], builds)

  def test_preview_of_a_picked_run_with_a_problem(self):
    """Picked, then it got a problem: another run of its job script; none without one: said, not a run of another's."""
    with self.sb.patched_env():
      s = self.y.study("apart")
      runs, problems = self.y.runs_of(s)
      pick = lambda r: {"target": r["target"], "slug": r["point"]["slug"], "rep": r["rep"]}
      def shown(*bad):
        rs = [{**r, "problem": "no" if i in bad else None} for i, r in enumerate(runs)]
        with mock.patch.object(self.y, "runs_of", return_value=(rs, problems)):
          run = self.y.preview_run(s, pick(runs[2]))[0]
        return run["code"], run["point"]["values"]["n"]
      self.assertEqual([r["code"] for r in runs], ["7", "7", "demo", "demo"])
      self.assertEqual((shown(), shown(2), shown(0, 2)), (("demo", 1), ("demo", 2), ("demo", 2)))
      with self.assertRaisesRegex(ValueError, "no$"):
        shown(2, 3)

  def test_tasks_nothing_gives_is_a_problem(self):
    p = self.plan("notasks")
    self.assertTrue(all("needs the number of tasks" in r["problem"] for r in p["runs"]))
    self.assertEqual((p["builds"], p["node_hours"], p["arrays"]), ([], {}, 0))
    self.assertEqual(len(p["problems"]), 2)

  def test_nothing_gives_the_tasks_of_one_job_script(self):
    """Two job scripts: the problem says whose number of tasks is missing."""
    ps = {r["target"]: r["problem"] for r in self.plan("notasks2")["runs"]}
    self.assertIsNone(ps["local%default"])
    self.assertIn("the job script for local%other ({ntasks}) needs the number of tasks, and nothing gives it: set *tasks per run* ", ps["local%other"])

  def test_a_job_script_problem_is_in_the_plans_problems(self):
    p = self.plan("noenv")
    self.assertEqual(len(p["runs"]), 2)
    self.assertTrue(any("{env}" in x for x in p["problems"]), p["problems"])

  def test_studies_wrong_or_twice_and_unknown(self):
    with self.sb.patched_env():
      ss = self.y.studies()
      self.assertIn("repeats", ss["broken"]["error"])
      self.assertIn("twin", ss["twin"]["error"])
      self.assertIn(str(self.sb.studies / "twin1"), ss["twin"]["error"])  # (both, where they are)
      self.assertIn(str(self.sb.studies / "twin2"), ss["twin"]["error"])
      self.assertNotIn("twin", {k for k, v in ss.items() if isinstance(v, Study)})
      self.assertIsInstance(ss["demo"], Study)
      with self.assertRaisesRegex(ValueError, "repeats"):
        self.y.study("broken")
      with self.assertRaises(NotFound):
        self.y.study("nosuch")
      with self.assertRaises(NotFound):  # (a trial of before one pool of runs)
        self.y.study("demo#trial")

  def test_a_changed_job_script_is_read_again(self):
    self.assertEqual(self.plan("reread")["runs"][0]["res"]["time"], "00:05:00")
    f = self.sb.studies / "reread" / "job.sh"
    f.write_text(JOB.replace("00:05:00", "1:00:00"))
    st = f.stat()
    os.utime(f, (st.st_atime, st.st_mtime + 5))  # (another time, however coarse the file system's)
    p = self.plan("reread")
    self.assertEqual(p["runs"][0]["res"]["time"], "1:00:00")
    self.assertAlmostEqual(p["node_hours"]["local"], 1.0)

  def test_a_plan_submits_and_builds_nothing(self):
    self.plan("demo")
    self.plan("cmake")
    with self.sb.patched_env():
      self.assertEqual(self.y.q("SELECT count(*) AS c FROM builds")[0]["c"], 0)
      self.assertEqual(self.y.q("SELECT count(*) AS c FROM runs")[0]["c"], 0)
    self.assertEqual(list(self.sb.slurm.iterdir()), [])  # (no sbatch)
    self.assertEqual(list(self.sb.root.iterdir()), [])  # (no snapshot, nothing shipped)

  def test_an_unknown_placeholder_is_a_problem_of_the_plan(self):
    p = self.plan("placeholder")
    self.assertTrue(all("{nosuch}" in (r["problem"] or "") for r in p["runs"]), p["runs"])  # (every point: the same)
    for slug in ("n=1", "n=2"):
      self.assertTrue(any(slug in x and "{nosuch}" in x for x in p["problems"]), p["problems"])
    self.assertEqual((p["node_hours"], p["arrays"]), ({}, 0))  # (none of its runs can be submitted)

  def test_a_study_added_later_is_found(self):
    with self.sb.patched_env():
      with self.assertRaises(NotFound):
        self.y.study("late")
      self.sb.add_study("late", HEAD + "[axes]\nm = [7]\n", JOB.replace("{n}", "{m}"))
      p = self.y.study_plan("late")
    self.assertEqual([r["slug"] for r in p["runs"]], ["m=7"])
    self.assertEqual(p["problems"], [])

  def test_a_value_not_used_in_a_job_script_is_a_warning_of_the_plan(self):
    """The configuration's run settings of its machines count: {P} in the run env of local%pe, not of local%default."""
    said = "the job script for local%default: its runs with P = 1, 2 are all the same (nothing else they get uses it either)"
    self.assertEqual(self.plan("unused")["warnings"], ["{P} is not used in " + said])
    r = self.sb.cli("study", "plan", "unused")
    self.assertIn("warning: {P} is not used in " + said, r.stdout)

  def test_cli_study_plan(self):
    r = self.sb.cli("study", "plan", "demo")
    self.assertIn("2 runs", r.stdout)
    self.assertIn("n=1", r.stdout)
    self.assertIn("never built", r.stdout)
    r = self.sb.cli("study", "plan", "group")  # (two builds on one target: it once)
    self.assertRegex(r.stdout, r"^group: demo:default, dbg on [^,]*, 2 runs \(variant 2 × n 2\)\n")
    r = self.sb.cli("study", "plan", "broken", check=False)
    self.assertNotEqual(r.returncode, 0)
    self.assertIn("repeats", r.stderr + r.stdout)


class SubmitChoiceTest(unittest.TestCase):
  """Yard.submit_study of the points and machines named (--point, --on): one not of the study is an error that names
  it, not nothing submitted. A sandbox of its own: what is submitted here is queued (nothing runs)."""

  @classmethod
  def setUpClass(cls):
    cls.sb = Sandbox()
    with cls.sb.patched_env():
      cls.y = cls.sb.yard()

  @classmethod
  def tearDownClass(cls):
    cls.y.db.close()
    cls.sb.close()

  def submit(self, *args, **kw):
    with self.sb.patched_env():
      return self.y.submit_study("demo", *args, **kw)

  def test_a_point_or_machine_not_of_the_study_is_an_error(self):
    with self.sb.patched_env():
      counted = lambda: [self.y.q(f"SELECT count(*) AS c FROM {t}")[0]["c"] for t in ("runs", "batches")]  # noqa: E731
      before = counted()
    for what, args, kw, says in [
        ("a point", ("fill",), {"only": ["n=7"]}, "n=7"),
        ("a machine", ("fill",), {"on": ["nowhere"]}, "nowhere"),
        ("a point and one of it", ("again",), {"only": ["n=1", "n=9"]}, "n=9"),
        ("a point tried", ("try",), {"only": ["n=7"], "on": ["local%default"]}, "n=7"),
        ("a machine tried", ("try",), {"only": ["n=1"], "on": ["nowhere"]}, "nowhere"),
        ("an environment tried", ("try",), {"only": ["n=1"], "on": ["local%nope"]}, "local%nope")]:
      with self.subTest(what), self.assertRaisesRegex(ValueError, says):
        self.submit(*args, **kw)
    with self.sb.patched_env():
      self.assertEqual(counted(), before)  # (nothing submitted, no batch of nothing)

  def test_the_points_and_machines_of_the_study_are_submitted(self):
    r = self.submit("try", only=["n=1"], on=["local%default"])
    self.assertEqual((r["runs"], r["skipped"]), (1, 0))
    r = self.submit("fill", only=["n=2"], on=["local"])  # (a machine: its environments)
    self.assertEqual((r["runs"], r["skipped"]), (1, 0))

  def test_cli_names_what_is_not_of_the_study(self):
    for args, says in [(("study", "try", "demo", "--point", "n=7", "--on", "local%default"), "n=7"),
                       (("study", "try", "demo", "--point", "n=1", "--on", "nowhere"), "nowhere"),
                       (("study", "submit", "demo", "--point", "n=7", "--detach"), "n=7")]:
      with self.subTest(args=args):
        r = self.sb.cli(*args, check=False)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertRegex(r.stderr, rf"^shipyard: .*{says}")


if __name__ == "__main__":
  unittest.main()
